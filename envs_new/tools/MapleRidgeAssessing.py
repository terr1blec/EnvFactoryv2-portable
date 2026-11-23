"""MapleRidgeAssessing — municipal intent-to-cut desk for the Town of Maple Ridge, NH."""

from __future__ import annotations

import math
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal
from typing import Dict, List, Literal, Optional, Tuple

from pydantic import BaseModel, Field, field_validator

from src.utils.decorator import tool

TOWN_ID = "TOWN-MAPLE-RIDGE"

# --------------------------------------------------------------------------- #
# Time zone handling (America/New_York; zoneinfo with a US-Eastern fallback)
# --------------------------------------------------------------------------- #

try:  # pragma: no cover - environment dependent
    from zoneinfo import ZoneInfo

    _EASTERN: Optional["ZoneInfo"] = ZoneInfo("America/New_York")
except Exception:  # pragma: no cover - environment dependent
    _EASTERN = None


def _nth_sunday(year: int, month: int, nth: int) -> date:
    first = date(year, month, 1)
    offset = (6 - first.weekday()) % 7
    return first + timedelta(days=offset + 7 * (nth - 1))


def _eastern(moment: datetime) -> datetime:
    """Convert an aware UTC instant to America/New_York local time."""
    if _EASTERN is not None:
        return moment.astimezone(_EASTERN)
    start = datetime.combine(_nth_sunday(moment.year, 3, 2), time(7, 0), tzinfo=timezone.utc)
    end = datetime.combine(_nth_sunday(moment.year, 11, 1), time(6, 0), tzinfo=timezone.utc)
    offset = -4 if start <= moment < end else -5
    return (moment + timedelta(hours=offset)).replace(tzinfo=timezone.utc)


def _parse_ts(value: object) -> datetime:
    """Parse an ISO 8601 UTC timestamp into an aware UTC datetime."""
    if not isinstance(value, str):
        raise ValueError("timestamp must be an ISO 8601 UTC string")
    text = value.strip()
    if not text:
        raise ValueError("timestamp must not be empty")
    if text.endswith(("Z", "z")):
        text = text[:-1] + "+00:00"
    try:
        moment = datetime.fromisoformat(text)
    except ValueError:
        raise ValueError("timestamp must be ISO 8601, for example 2026-06-15T11:00:00Z")
    if moment.tzinfo is None:
        raise ValueError("timestamp must carry a UTC offset, for example 2026-06-15T11:00:00Z")
    if moment.utcoffset() != timedelta(0):
        raise ValueError("timestamp must be UTC (offset +00:00 or a trailing Z)")
    return moment.astimezone(timezone.utc)


def _format_ts(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse_date(value: object) -> date:
    """Parse a YYYY-MM-DD calendar date."""
    if not isinstance(value, str):
        raise ValueError("calendar date must be a YYYY-MM-DD string")
    text = value.strip()
    if len(text) != 10:
        raise ValueError("calendar date must be formatted YYYY-MM-DD")
    try:
        return datetime.strptime(text, "%Y-%m-%d").date()
    except ValueError:
        raise ValueError("calendar date must be a real date formatted YYYY-MM-DD")


def _validate_date_text(value: str) -> str:
    _parse_date(value)
    return value


def _validate_ts_text(value: str) -> str:
    _parse_ts(value)
    return value


def _is_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_number(value: object) -> bool:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    return math.isfinite(float(value))


def _err(code: str, message: str, field: Optional[str] = None) -> dict:
    error: Dict[str, str] = {"code": code, "message": message}
    if field is not None:
        error["field"] = field
    return {"error": error}


def _app_key(intent_id: str, version: int) -> str:
    return f"{intent_id}#v{version}"


def _dec_key(decision_id: str, version: int) -> str:
    return f"{decision_id}#v{version}"


def _post_key(intent_id: str, intent_version: int, posting_version: int) -> str:
    return f"{intent_id}#v{intent_version}#p{posting_version}"


def _family_ordinal(decision_id: str, intent_id: str) -> int:
    prefix = f"{intent_id}-D"
    if decision_id.startswith(prefix):
        suffix = decision_id[len(prefix):]
        if suffix.isdigit():
            return int(suffix)
    return 0


ApplicationStatus = Literal["SUBMITTED", "WITHDRAWN"]
DecisionKind = Literal["APPROVED", "CONDITIONAL", "DENIED", "WITHDRAWN"]
SigningRoute = Literal["PUBLIC_MEETING", "OUTSIDE_PUBLIC_MEETING"]
WithholdingGround = Literal[
    "IMPROPERLY_FILLED_OUT",
    "UNPRODUCTIVE_CURRENT_USE",
    "TIMBER_TAX_BOND_NOT_POSTED",
    "OWNERS_NOT_ALL_SIGNED",
]

# --------------------------------------------------------------------------- #
# Database schema
# --------------------------------------------------------------------------- #


class IntentToCutApplicationVersion(BaseModel):
    """One received, immutable version of a forester's intent-to-cut filing."""

    intent_id: str = Field(description="Business identifier of the intent-to-cut application, shared across all versions.")
    version: int = Field(ge=1, description="Received application version; the highest version for an intent_id is current.")
    sale_id: str = Field(description="Timber sale identifier carried verbatim from the received wire.")
    tract_id: str = Field(description="Tract identifier carried verbatim from the received wire.")
    landowner_id: str = Field(description="Landowner identifier carried verbatim from the received wire.")
    logger_id: str = Field(description="Logger identifier carried verbatim from the received wire.")
    town_id: str = Field(description="Receiving town jurisdiction; must be TOWN-MAPLE-RIDGE.")
    application_status: ApplicationStatus = Field(description="SUBMITTED or WITHDRAWN.")
    acres: float = Field(gt=0, description="Decimal acres to one decimal place, as received.")
    planned_start_date: str = Field(description="Planned harvest start calendar date, evaluated in America/New_York.")
    planned_end_date: str = Field(description="Planned harvest end calendar date, evaluated in America/New_York.")
    waterbody_buffer_ft: int = Field(ge=0, description="Proposed stream-buffer width in whole feet.")
    submitted_at: str = Field(description="Producer submission instant as an ISO 8601 UTC timestamp, verbatim.")
    received_at: str = Field(description="Town receipt instant as an ISO 8601 UTC timestamp; local audit metadata.")

    @field_validator("intent_id", "sale_id", "tract_id", "landowner_id", "logger_id", "town_id")
    @classmethod
    def _check_ids(cls, value: str) -> str:
        if not isinstance(value, str) or not value.strip():
            raise ValueError("must be a non-empty identifier")
        return value

    @field_validator("planned_start_date", "planned_end_date")
    @classmethod
    def _check_dates(cls, value: str) -> str:
        return _validate_date_text(value)

    @field_validator("submitted_at", "received_at")
    @classmethod
    def _check_timestamps(cls, value: str) -> str:
        return _validate_ts_text(value)

    @field_validator("acres")
    @classmethod
    def _check_acres(cls, value: float) -> float:
        if not math.isfinite(value) or value <= 0:
            raise ValueError("acres must be a positive finite number")
        if Decimal(str(value)).as_tuple().exponent < -1:
            raise ValueError("acres carries decimal acres to one decimal place")
        return float(value)


class IntentToCutDecisionVersion(BaseModel):
    """One version of the town's decision on one exact application version."""

    decision_id: str = Field(description="Business decision identifier, such as ITC-2026-0031-D1.")
    decision_version: int = Field(ge=1, description="Decision version; the highest version for a decision_id is current.")
    intent_id: str = Field(description="Application identifier cited by the decision.")
    intent_version: int = Field(ge=1, description="Exact application version cited by the decision.")
    sale_id: str = Field(description="Sale identifier carried into the decision wire.")
    tract_id: str = Field(description="Tract identifier carried into the decision wire.")
    landowner_id: str = Field(description="Landowner identifier carried into the decision wire.")
    logger_id: str = Field(description="Logger identifier carried into the decision wire.")
    town_id: str = Field(description="Issuing town jurisdiction, TOWN-MAPLE-RIDGE.")
    decision: DecisionKind = Field(description="APPROVED, CONDITIONAL, DENIED, or WITHDRAWN.")
    conditions: List[str] = Field(default_factory=list, description="Condition or explanation strings; may be empty.")
    valid_from: str = Field(description="First authorized calendar date, evaluated in America/New_York.")
    valid_through: str = Field(description="Last authorized calendar date, inclusive.")
    issued_at: str = Field(description="Decision issuance instant as ISO 8601 UTC.")
    signing_route: SigningRoute = Field(
        default="PUBLIC_MEETING",
        description="Local audit field PUBLIC_MEETING or OUTSIDE_PUBLIC_MEETING; not part of the wire.",
    )

    @field_validator("decision_id", "intent_id", "sale_id", "tract_id", "landowner_id", "logger_id", "town_id")
    @classmethod
    def _check_ids(cls, value: str) -> str:
        if not isinstance(value, str) or not value.strip():
            raise ValueError("must be a non-empty identifier")
        return value

    @field_validator("valid_from", "valid_through")
    @classmethod
    def _check_dates(cls, value: str) -> str:
        return _validate_date_text(value)

    @field_validator("issued_at")
    @classmethod
    def _check_issued_at(cls, value: str) -> str:
        return _validate_ts_text(value)

    @field_validator("conditions")
    @classmethod
    def _check_conditions(cls, value: List[str]) -> List[str]:
        for item in value:
            if not isinstance(item, str) or not item.strip():
                raise ValueError("each condition must be a non-empty string")
        return list(value)


class PostingEvidence(BaseModel):
    """Versioned local record of the public posting supporting an outside-meeting signing."""

    intent_id: str = Field(description="Application identifier to which the posting applies.")
    intent_version: int = Field(ge=1, description="Exact application version to which the posting applies.")
    posting_version: int = Field(ge=1, description="Posting evidence version; the highest version is current.")
    posted_at: str = Field(description="Instant the notice was posted, as ISO 8601 UTC.")
    posted_place: str = Field(description="Public location where the notice was posted.")
    recorded_at: str = Field(description="Instant the town recorded this evidence, as ISO 8601 UTC.")

    @field_validator("intent_id", "posted_place")
    @classmethod
    def _check_ids(cls, value: str) -> str:
        if not isinstance(value, str) or not value.strip():
            raise ValueError("must be a non-empty string")
        return value

    @field_validator("posted_at", "recorded_at")
    @classmethod
    def _check_timestamps(cls, value: str) -> str:
        return _validate_ts_text(value)


class TownReference(BaseModel):
    """Single town reference row used by import, review and issuance."""

    town_id: str = Field(default=TOWN_ID, description="TOWN-MAPLE-RIDGE.")
    office_name: str = Field(default="Town of Maple Ridge Assessing Office", description="Assessing office display name.")
    county: str = Field(default="Merrimack County", description="County of the jurisdiction.")
    state: str = Field(default="NH", description="State of the jurisdiction.")
    time_zone: str = Field(default="America/New_York", description="Zone used for all calendar-date and deadline evaluation.")
    tax_year_start: str = Field(default="2026-04-01", description="First day of the 2026 tax year.")
    tax_year_end: str = Field(default="2027-03-31", description="Last day of the 2026 tax year.")
    season_start: str = Field(default="2026-06-15", description="Opening of the 2026 summer harvest window.")
    season_end: str = Field(default="2026-08-31", description="Closing of the 2026 summer harvest window.")
    buffer_minimum_ft: int = Field(default=50, ge=0, description="Scenario buffer minimum in feet.")
    waterbody_name: str = Field(default="Cold Brook", description="Appurtenant waterbody used in condition text.")
    withholding_grounds: List[WithholdingGround] = Field(
        default_factory=lambda: [
            "IMPROPERLY_FILLED_OUT",
            "UNPRODUCTIVE_CURRENT_USE",
            "TIMBER_TAX_BOND_NOT_POSTED",
            "OWNERS_NOT_ALL_SIGNED",
        ],
        description="Statutory grounds for withholding signature; only wire-grounded defects are actionable here.",
    )
    condition_templates: List[str] = Field(
        default_factory=lambda: [
            "Maintain a 50-foot uncut buffer along Cold Brook.",
            "Suspend operations when soils are saturated.",
        ],
        description="Default condition strings offered at issuance.",
    )
    holiday_dates: List[str] = Field(
        default_factory=lambda: ["2026-06-19", "2026-07-03", "2026-09-07"],
        description="Town-observed legal holidays used when counting posting hours.",
    )
    registered_sale_id: str = Field(default="TS-2026-014", description="Registered timber sale identifier.")
    registered_tract_id: str = Field(default="MR-07", description="Registered tract identifier.")
    registered_landowner_id: str = Field(default="OWN-0042", description="Registered landowner identifier.")
    registered_logger_id: str = Field(default="LOG-0018", description="Registered logger identifier.")
    registered_acres: float = Field(default=42.5, description="Registered tract size in decimal acres.")

    @field_validator("tax_year_start", "tax_year_end", "season_start", "season_end")
    @classmethod
    def _check_dates(cls, value: str) -> str:
        return _validate_date_text(value)

    @field_validator("holiday_dates")
    @classmethod
    def _check_holidays(cls, value: List[str]) -> List[str]:
        for item in value:
            _validate_date_text(item)
        return list(value)


def _opening_applications() -> Dict[str, IntentToCutApplicationVersion]:
    """The intent-to-cut application version already received at the opening instant."""
    record = IntentToCutApplicationVersion(
        intent_id="ITC-2026-0031",
        version=1,
        sale_id="TS-2026-014",
        tract_id="MR-07",
        landowner_id="OWN-0042",
        logger_id="LOG-0018",
        town_id=TOWN_ID,
        application_status="SUBMITTED",
        acres=42.5,
        planned_start_date="2026-06-15",
        planned_end_date="2026-08-31",
        waterbody_buffer_ft=50,
        submitted_at="2026-06-11T14:00:00Z",
        received_at="2026-06-11T14:00:00Z",
    )
    return {_app_key(record.intent_id, record.version): record}


def _opening_decisions() -> Dict[str, IntentToCutDecisionVersion]:
    """The decision version already issued at the opening instant."""
    record = IntentToCutDecisionVersion(
        decision_id="ITC-2026-0031-D1",
        decision_version=1,
        intent_id="ITC-2026-0031",
        intent_version=1,
        sale_id="TS-2026-014",
        tract_id="MR-07",
        landowner_id="OWN-0042",
        logger_id="LOG-0018",
        town_id=TOWN_ID,
        decision="APPROVED",
        conditions=[
            "Maintain a 50-foot uncut buffer along Cold Brook.",
            "Suspend operations when soils are saturated.",
        ],
        valid_from="2026-06-15",
        valid_through="2026-08-31",
        issued_at="2026-06-12T15:00:00Z",
        signing_route="PUBLIC_MEETING",
    )
    return {_dec_key(record.decision_id, record.decision_version): record}


class MapleRidgeAssessingModel(BaseModel):
    """Complete state of the Town of Maple Ridge assessing desk."""

    current_time: str = Field(
        default="2026-06-15T11:00:00+00:00",
        description="Current instant of the simulation as an ISO 8601 UTC timestamp; runtime owned.",
    )
    town_reference: TownReference = Field(
        default_factory=TownReference, description="Single town reference row consumed by review and issuance."
    )
    applications: Dict[str, IntentToCutApplicationVersion] = Field(
        default_factory=_opening_applications,
        description="Received application versions keyed by '<intent_id>#v<version>'.",
    )
    decisions: Dict[str, IntentToCutDecisionVersion] = Field(
        default_factory=_opening_decisions,
        description="Decision versions keyed by '<decision_id>#v<decision_version>'.",
    )
    posting_evidence: Dict[str, PostingEvidence] = Field(
        default_factory=dict,
        description="Posting evidence versions keyed by '<intent_id>#v<intent_version>#p<posting_version>'.",
    )

    @field_validator("current_time")
    @classmethod
    def _check_current_time(cls, value: str) -> str:
        return _validate_ts_text(value)


DATABASE_SCHEMA = [
    IntentToCutApplicationVersion,
    IntentToCutDecisionVersion,
    PostingEvidence,
    TownReference,
    MapleRidgeAssessingModel,
]

# --------------------------------------------------------------------------- #
# Authoring policy and domain invariants
# --------------------------------------------------------------------------- #

AUTHORING_POLICY = {
    "seed": ["/town_reference", "/applications", "/decisions", "/posting_evidence"],
    "advance": [],
    "protected": [
        "/applications/*/intent_id",
        "/applications/*/version",
        "/decisions/*/decision_id",
        "/decisions/*/decision_version",
        "/posting_evidence/*/posting_version",
        "/town_reference/town_id",
    ],
    "collections": {},
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Raise ValueError when authored state breaks town record-identity or link invariants."""
    town_id = (after.get("town_reference") or {}).get("town_id", TOWN_ID)
    applications = after.get("applications") or {}
    decisions = after.get("decisions") or {}
    postings = after.get("posting_evidence") or {}

    versions_by_intent: Dict[str, List[int]] = {}
    received: Dict[Tuple[str, int], dict] = {}
    for key, row in applications.items():
        intent_id = row.get("intent_id")
        version = row.get("version")
        if _app_key(intent_id, version) != key:
            raise ValueError(
                f"application row '{key}' must be keyed '{_app_key(intent_id, version)}' "
                f"(intent_id#vversion); accepted keys mirror intent_id and version exactly"
            )
        if not _is_int(version) or version < 1:
            raise ValueError(f"application '{key}' has version {version!r}; accepted: an integer of 1 or greater")
        if row.get("town_id") != town_id:
            raise ValueError(
                f"application '{key}' has town_id {row.get('town_id')!r}; accepted: {town_id} for this office"
            )
        versions_by_intent.setdefault(intent_id, []).append(version)
        received[(intent_id, version)] = row

    for intent_id, versions in versions_by_intent.items():
        ordered = sorted(versions)
        if ordered != list(range(1, len(ordered) + 1)):
            raise ValueError(
                f"application versions for intent '{intent_id}' are {ordered}; accepted: consecutive versions starting at 1"
            )

    versions_by_decision: Dict[str, List[int]] = {}
    intent_by_decision: Dict[str, str] = {}
    for key, row in decisions.items():
        decision_id = row.get("decision_id")
        decision_version = row.get("decision_version")
        if _dec_key(decision_id, decision_version) != key:
            raise ValueError(
                f"decision row '{key}' must be keyed '{_dec_key(decision_id, decision_version)}' "
                f"(decision_id#vversion); accepted keys mirror decision_id and decision_version exactly"
            )
        if not _is_int(decision_version) or decision_version < 1:
            raise ValueError(
                f"decision '{key}' has decision_version {decision_version!r}; accepted: an integer of 1 or greater"
            )
        owner = intent_by_decision.setdefault(decision_id, row.get("intent_id"))
        if owner != row.get("intent_id"):
            raise ValueError(
                f"decision family '{decision_id}' mixes intent_id {owner!r} and {row.get('intent_id')!r}; "
                "accepted: one intent_id per decision_id"
            )
        if (row.get("intent_id"), row.get("intent_version")) not in received:
            raise ValueError(
                f"decision '{key}' cites intent {row.get('intent_id')!r} version {row.get('intent_version')!r} "
                f"that was never received; accepted: one of {sorted(received)}"
            )
        if row.get("town_id") != town_id:
            raise ValueError(
                f"decision '{key}' has town_id {row.get('town_id')!r}; accepted: {town_id} for this office"
            )
        versions_by_decision.setdefault(decision_id, []).append(decision_version)

    for decision_id, versions in versions_by_decision.items():
        ordered = sorted(versions)
        if ordered != list(range(1, len(ordered) + 1)):
            raise ValueError(
                f"decision versions for '{decision_id}' are {ordered}; accepted: consecutive versions starting at 1"
            )
        for version in ordered[:-1]:
            prior = decisions[_dec_key(decision_id, version)]
            if prior.get("decision") == "WITHDRAWN":
                raise ValueError(
                    f"decision '{decision_id}' v{version} is WITHDRAWN and terminal; accepted: no later versions - "
                    f"allocate a new {intent_by_decision[decision_id]}-Dn family instead"
                )

    versions_by_posting: Dict[Tuple[str, int], List[int]] = {}
    for key, row in postings.items():
        intent_id = row.get("intent_id")
        intent_version = row.get("intent_version")
        posting_version = row.get("posting_version")
        if _post_key(intent_id, intent_version, posting_version) != key:
            raise ValueError(
                f"posting row '{key}' must be keyed '{_post_key(intent_id, intent_version, posting_version)}' "
                "(intent_id#vintent_version#pposting_version)"
            )
        if (intent_id, intent_version) not in received:
            raise ValueError(
                f"posting evidence '{key}' refers to intent {intent_id!r} version {intent_version!r} "
                f"that was never received; accepted: one of {sorted(received)}"
            )
        versions_by_posting.setdefault((intent_id, intent_version), []).append(posting_version)

    for pair, versions in versions_by_posting.items():
        ordered = sorted(versions)
        if ordered != list(range(1, len(ordered) + 1)):
            raise ValueError(
                f"posting versions for intent {pair[0]!r} version {pair[1]} are {ordered}; "
                "accepted: consecutive versions starting at 1"
            )


# --------------------------------------------------------------------------- #
# Environment
# --------------------------------------------------------------------------- #


class MapleRidgeAssessing:
    """Town of Maple Ridge assessing desk: intent-to-cut intake, review, decision issuance."""

    def __init__(self, config: dict):
        self.config = MapleRidgeAssessingModel(**config)

    # -- internal helpers ---------------------------------------------------

    def _now(self) -> datetime:
        return _parse_ts(self.config.current_time)

    def _local_today(self) -> date:
        return _eastern(self._now()).date()

    def _current_intent_version(self, intent_id: str) -> Optional[int]:
        versions = [a.version for a in self.config.applications.values() if a.intent_id == intent_id]
        return max(versions) if versions else None

    def _current_posting(self, intent_id: str, intent_version: int) -> Optional[PostingEvidence]:
        rows = [
            p
            for p in self.config.posting_evidence.values()
            if p.intent_id == intent_id and p.intent_version == intent_version
        ]
        if not rows:
            return None
        return max(rows, key=lambda p: p.posting_version)

    def _posting_eligible_at(self, posted: datetime) -> datetime:
        holidays = set()
        for text in self.config.town_reference.holiday_dates:
            try:
                holidays.add(_parse_date(text))
            except ValueError:
                continue
        moment = posted
        counted = 0
        guard = 0
        while counted < 24 and guard < 24 * 120:
            local = _eastern(moment)
            if local.weekday() != 6 and local.date() not in holidays:
                counted += 1
            moment = moment + timedelta(hours=1)
            guard += 1
        return moment

    def _checks(self, app: IntentToCutApplicationVersion) -> List[dict]:
        reference = self.config.town_reference
        is_current = app.version == self._current_intent_version(app.intent_id)
        subject_ok = (
            app.town_id == reference.town_id
            and app.sale_id == reference.registered_sale_id
            and app.tract_id == reference.registered_tract_id
            and app.landowner_id == reference.registered_landowner_id
            and app.logger_id == reference.registered_logger_id
        )
        planned_start = _parse_date(app.planned_start_date)
        planned_end = _parse_date(app.planned_end_date)
        season_start = _parse_date(reference.season_start)
        season_end = _parse_date(reference.season_end)
        filed_local = _eastern(_parse_ts(app.submitted_at)).date()
        return [
            {
                "name": "APPLICATION_CURRENT_AND_SUBMITTED",
                "passed": bool(is_current and app.application_status == "SUBMITTED"),
            },
            {"name": "REGISTERED_SUBJECT", "passed": bool(subject_ok)},
            {"name": "PLANNED_DATES_ORDERED", "passed": bool(planned_start <= planned_end)},
            {
                "name": "PLANNED_WINDOW_IN_SEASON",
                "passed": bool(planned_start >= season_start and planned_end <= season_end),
            },
            {"name": "FILING_BEFORE_CUT", "passed": bool(filed_local <= planned_start)},
            {
                "name": "BUFFER_MINIMUM",
                "passed": bool(app.waterbody_buffer_ft >= reference.buffer_minimum_ft),
            },
        ]

    def _signing_deadline(self, app: IntentToCutApplicationVersion) -> dict:
        received_local = _eastern(_parse_ts(app.received_at)).date()
        deadline = received_local + timedelta(days=15)
        signed = False
        for dec in self.config.decisions.values():
            if (
                dec.intent_id == app.intent_id
                and dec.intent_version == app.version
                and dec.decision != "WITHDRAWN"
                and _eastern(_parse_ts(dec.issued_at)).date() <= deadline
            ):
                signed = True
                break
        if signed:
            status = "MET"
        elif self._local_today() > deadline:
            status = "LAPSED"
        else:
            status = "OPEN"
        return {"deadline_date_local": deadline.isoformat(), "status": status}

    def _withholding_grounds(self, checks: List[dict]) -> List[str]:
        failed = {c["name"] for c in checks if not c["passed"]}
        defects = failed & {
            "REGISTERED_SUBJECT",
            "PLANNED_DATES_ORDERED",
            "PLANNED_WINDOW_IN_SEASON",
            "FILING_BEFORE_CUT",
        }
        return ["IMPROPERLY_FILLED_OUT"] if defects else []

    def _controlling_family(self, intent_id: str) -> Optional[str]:
        families: Dict[str, int] = {}
        for dec in self.config.decisions.values():
            if dec.intent_id == intent_id:
                families[dec.decision_id] = _family_ordinal(dec.decision_id, intent_id)
        if not families:
            return None
        return sorted(families.items(), key=lambda item: (item[1], item[0]))[-1][0]

    def _decision_status(self, dec: IntentToCutDecisionVersion) -> Tuple[bool, bool, str]:
        family_versions = [
            d.decision_version for d in self.config.decisions.values() if d.decision_id == dec.decision_id
        ]
        is_current = dec.decision_version == max(family_versions)
        is_controlling = is_current and self._controlling_family(dec.intent_id) == dec.decision_id
        if dec.decision == "WITHDRAWN":
            state = "WITHDRAWN"
        elif not is_current or not is_controlling:
            state = "NOT_AUTHORIZING"
        elif dec.decision == "DENIED":
            state = "DENIED"
        else:
            app = self.config.applications.get(_app_key(dec.intent_id, dec.intent_version))
            current_version = self._current_intent_version(dec.intent_id)
            if app is None or app.version != current_version or app.application_status != "SUBMITTED":
                state = "NOT_AUTHORIZING"
            else:
                today = self._local_today()
                if today < _parse_date(dec.valid_from):
                    state = "NOT_AUTHORIZING"
                elif today > _parse_date(dec.valid_through):
                    state = "EXPIRED"
                elif dec.signing_route == "OUTSIDE_PUBLIC_MEETING":
                    posting = self._current_posting(dec.intent_id, dec.intent_version)
                    if posting is None or _parse_ts(dec.issued_at) < self._posting_eligible_at(_parse_ts(posting.posted_at)):
                        state = "NOT_AUTHORIZING"
                    else:
                        state = "AUTHORIZING"
                else:
                    state = "AUTHORIZING"
        return is_current, is_controlling, state

    def _app_item(self, app: IntentToCutApplicationVersion) -> dict:
        return {
            "intent_id": app.intent_id,
            "version": app.version,
            "sale_id": app.sale_id,
            "tract_id": app.tract_id,
            "landowner_id": app.landowner_id,
            "logger_id": app.logger_id,
            "town_id": app.town_id,
            "application_status": app.application_status,
            "acres": app.acres,
            "planned_start_date": app.planned_start_date,
            "planned_end_date": app.planned_end_date,
            "waterbody_buffer_ft": app.waterbody_buffer_ft,
            "submitted_at": app.submitted_at,
            "received_at": app.received_at,
            "is_current": app.version == self._current_intent_version(app.intent_id),
        }

    def _dec_wire(self, dec: IntentToCutDecisionVersion) -> dict:
        return {
            "decision_id": dec.decision_id,
            "decision_version": dec.decision_version,
            "intent_id": dec.intent_id,
            "intent_version": dec.intent_version,
            "sale_id": dec.sale_id,
            "tract_id": dec.tract_id,
            "landowner_id": dec.landowner_id,
            "logger_id": dec.logger_id,
            "town_id": dec.town_id,
            "decision": dec.decision,
            "conditions": list(dec.conditions),
            "valid_from": dec.valid_from,
            "valid_through": dec.valid_through,
            "issued_at": dec.issued_at,
        }

    def _dec_item(self, dec: IntentToCutDecisionVersion) -> dict:
        is_current, is_controlling, state = self._decision_status(dec)
        item = self._dec_wire(dec)
        item["signing_route"] = dec.signing_route
        item["is_current"] = is_current
        item["is_controlling"] = is_controlling
        item["authorization_state"] = state
        return item

    def _posting_payload(self, posting: PostingEvidence) -> dict:
        return {
            "intent_id": posting.intent_id,
            "intent_version": posting.intent_version,
            "posting_version": posting.posting_version,
            "posted_at": posting.posted_at,
            "posted_place": posting.posted_place,
            "recorded_at": posting.recorded_at,
            "posting_eligible_at": _format_ts(self._posting_eligible_at(_parse_ts(posting.posted_at))),
        }

    def _install(self, **collections: dict) -> bool:
        data = self.config.model_dump()
        for name, rows in collections.items():
            data[name] = {
                key: (row.model_dump() if isinstance(row, BaseModel) else row) for key, row in rows.items()
            }
        try:
            self.config = MapleRidgeAssessingModel(**data)
        except Exception:
            return False
        return True

    # -- tools --------------------------------------------------------------

    @tool
    def import_intent_to_cut_application(
        self,
        intent_id: str,
        version: int,
        sale_id: str,
        tract_id: str,
        landowner_id: str,
        logger_id: str,
        town_id: str,
        application_status: Literal["SUBMITTED", "WITHDRAWN"],
        acres: float,
        planned_start_date: str,
        planned_end_date: str,
        waterbody_buffer_ft: int,
        submitted_at: str,
    ) -> dict:
        """Receive one version of Cold Brook Forestry's intent-to-cut wire and make the highest version current.

        Stores every wire value verbatim and stamps received_at with the town clock. A new intent_id must start at
        version 1; an existing intent_id accepts only the next consecutive version. Prior versions are never edited.
        This office stores the record locally and does not synchronize any peer system.

        Args:
            intent_id: Application business identifier, shared across versions, such as ITC-2026-0032.
            version: Application version; 1 for a new intent_id, otherwise the highest received version plus one.
            sale_id: Timber sale identifier carried verbatim, such as TS-2026-014.
            tract_id: Tract identifier carried verbatim, such as MR-07.
            landowner_id: Landowner identifier carried verbatim, such as OWN-0042.
            logger_id: Logger identifier carried verbatim, such as LOG-0018.
            town_id: Receiving jurisdiction; must be TOWN-MAPLE-RIDGE.
            application_status: SUBMITTED or WITHDRAWN.
            acres: Decimal acres to one decimal place; must be positive.
            planned_start_date: Planned harvest start calendar date, YYYY-MM-DD.
            planned_end_date: Planned harvest end calendar date, YYYY-MM-DD.
            waterbody_buffer_ft: Proposed stream-buffer width in whole feet, 0 or greater; 50 or more is approvable.
            submitted_at: Producer submission instant as ISO 8601 UTC; must not be later than the town clock.

        Returns:
            The stored application with every wire key plus received_at and is_current, or an error envelope with code
            DUPLICATE_IMPORT, VERSION_CONFLICT, VERSION_GAP, UNKNOWN_JURISDICTION or a field validation code.
        """
        for name, value in (
            ("intent_id", intent_id),
            ("sale_id", sale_id),
            ("tract_id", tract_id),
            ("landowner_id", landowner_id),
            ("logger_id", logger_id),
            ("town_id", town_id),
        ):
            if not isinstance(value, str) or not value.strip():
                return _err("INVALID_FIELD", f"{name} must be a non-empty string.", name)
        if not _is_int(version) or version < 1:
            return _err("INVALID_VERSION", "version must be an integer of 1 or greater.", "version")
        if town_id != TOWN_ID:
            return _err(
                "UNKNOWN_JURISDICTION",
                f"town_id {town_id!r} is not this office's jurisdiction; accepted: {TOWN_ID}.",
                "town_id",
            )
        if application_status not in ("SUBMITTED", "WITHDRAWN"):
            return _err(
                "INVALID_APPLICATION_STATUS",
                "application_status must be SUBMITTED or WITHDRAWN.",
                "application_status",
            )
        if not _is_number(acres) or float(acres) <= 0:
            return _err("INVALID_ACRES", "acres must be a positive number of decimal acres, such as 42.5.", "acres")
        acres_value = float(acres)
        if Decimal(str(acres_value)).as_tuple().exponent < -1:
            return _err("INVALID_ACRES", "acres carries decimal acres to one decimal place, such as 42.5.", "acres")
        try:
            _parse_date(planned_start_date)
            _parse_date(planned_end_date)
        except ValueError as exc:
            return _err("INVALID_DATE", str(exc), "planned_start_date/planned_end_date")
        if not _is_int(waterbody_buffer_ft) or waterbody_buffer_ft < 0:
            return _err(
                "INVALID_BUFFER",
                "waterbody_buffer_ft must be a whole number of feet of 0 or greater.",
                "waterbody_buffer_ft",
            )
        try:
            submitted = _parse_ts(submitted_at)
        except ValueError as exc:
            return _err("INVALID_TIMESTAMP", str(exc), "submitted_at")
        if submitted > self._now():
            return _err(
                "SUBMISSION_IN_FUTURE",
                f"submitted_at must not be later than the current town instant {self.config.current_time}.",
                "submitted_at",
            )

        key = _app_key(intent_id, version)
        existing = self.config.applications.get(key)
        if existing is not None:
            same = (
                existing.sale_id == sale_id
                and existing.tract_id == tract_id
                and existing.landowner_id == landowner_id
                and existing.logger_id == logger_id
                and existing.town_id == town_id
                and existing.application_status == application_status
                and existing.acres == acres_value
                and existing.planned_start_date == planned_start_date
                and existing.planned_end_date == planned_end_date
                and existing.waterbody_buffer_ft == waterbody_buffer_ft
                and _parse_ts(existing.submitted_at) == submitted
            )
            if same:
                return _err(
                    "DUPLICATE_IMPORT",
                    f"intent {intent_id} version {version} was already received; accepted: a new version carrying any correction.",
                    "intent_id/version",
                )
            next_version = (self._current_intent_version(intent_id) or 0) + 1
            return _err(
                "VERSION_CONFLICT",
                f"intent {intent_id} version {version} was already received with different values and cannot be edited; "
                f"accepted: version {next_version} carrying the corrected filing.",
                "intent_id/version",
            )
        current_version = self._current_intent_version(intent_id)
        expected = 1 if current_version is None else current_version + 1
        if version != expected:
            return _err(
                "VERSION_GAP",
                f"intent {intent_id} accepts version {expected} next; received {version}.",
                "version",
            )

        record = IntentToCutApplicationVersion(
            intent_id=intent_id,
            version=version,
            sale_id=sale_id,
            tract_id=tract_id,
            landowner_id=landowner_id,
            logger_id=logger_id,
            town_id=town_id,
            application_status=application_status,
            acres=acres_value,
            planned_start_date=planned_start_date,
            planned_end_date=planned_end_date,
            waterbody_buffer_ft=waterbody_buffer_ft,
            submitted_at=submitted_at,
            received_at=self.config.current_time,
        )
        applications = dict(self.config.applications)
        applications[key] = record
        if not self._install(applications=applications):
            return _err("INVALID_STATE", "the received application could not be stored.", "applications")
        return self._app_item(record)

    @tool
    def get_intent_review(self, intent_id: str, version: Optional[int] = None) -> dict:
        """Read one application version with every retained wire value and the town's pre-signing review.

        Runs the completeness, subject, planned-date, season, filing-before-cut and stream-buffer checks without
        writing, and reports the RSA 79:10 signing deadline, the current posting evidence and the controlling decision
        with its derived authorization state. The deadline never creates authority by lapse.

        Args:
            intent_id: Application business identifier to review.
            version: Exact application version; omitted means the highest received version.

        Returns:
            The application, its six review checks, review_ready_for_approval, conditional_eligible, signing_deadline,
            current posting, controlling_decision (decision_id, decision_version, decision, signing_route,
            authorization_state) and available_withholding_grounds; or NOT_FOUND.
        """
        if not isinstance(intent_id, str) or not intent_id.strip():
            return _err("INVALID_FIELD", "intent_id must be a non-empty string.", "intent_id")
        if version is not None and (not _is_int(version) or version < 1):
            return _err("INVALID_VERSION", "version must be an integer of 1 or greater.", "version")
        current_version = self._current_intent_version(intent_id)
        if current_version is None:
            return _err("NOT_FOUND", f"no application was ever received for intent {intent_id}.", "intent_id")
        chosen = current_version if version is None else version
        app = self.config.applications.get(_app_key(intent_id, chosen))
        if app is None:
            received = sorted(
                a.version for a in self.config.applications.values() if a.intent_id == intent_id
            )
            return _err(
                "NOT_FOUND",
                f"intent {intent_id} version {chosen} was never received; received versions: {received}.",
                "version",
            )

        checks = self._checks(app)
        hard_pass = all(c["passed"] for c in checks if c["name"] != "BUFFER_MINIMUM")
        all_pass = all(c["passed"] for c in checks)
        posting = self._current_posting(app.intent_id, app.version)
        controlling = None
        family = self._controlling_family(app.intent_id)
        if family is not None:
            family_current = max(
                (d for d in self.config.decisions.values() if d.decision_id == family),
                key=lambda d: d.decision_version,
            )
            _, _, state = self._decision_status(family_current)
            controlling = {
                "decision_id": family_current.decision_id,
                "decision_version": family_current.decision_version,
                "decision": family_current.decision,
                "signing_route": family_current.signing_route,
                "authorization_state": state,
            }
        return {
            "application": self._app_item(app),
            "checks": checks,
            "review_ready_for_approval": bool(all_pass),
            "conditional_eligible": bool(hard_pass),
            "signing_deadline": self._signing_deadline(app),
            "posting": None if posting is None else self._posting_payload(posting),
            "controlling_decision": controlling,
            "available_withholding_grounds": self._withholding_grounds(checks),
        }

    @tool
    def list_intent_to_cut_applications(
        self,
        intent_id: Optional[str] = None,
        version: Optional[int] = None,
        current_only: bool = False,
        application_status: Optional[Literal["SUBMITTED", "WITHDRAWN"]] = None,
        limit: int = 20,
        offset: int = 0,
    ) -> dict:
        """List received intent-to-cut application versions with every wire value for discovery.

        Ordered by intent_id and version. An empty result is a success with an empty items array.

        Args:
            intent_id: Optional application identifier filter.
            version: Optional exact application version filter.
            current_only: When true, return only the highest version for each intent_id.
            application_status: Optional SUBMITTED or WITHDRAWN filter.
            limit: Page size, default 20, capped at 100.
            offset: Zero-based page offset, default 0.

        Returns:
            total, limit, offset and items; each item carries all application wire keys plus received_at and
            is_current. Invalid filters return INVALID_FILTER.
        """
        if intent_id is not None and (not isinstance(intent_id, str) or not intent_id.strip()):
            return _err("INVALID_FILTER", "intent_id must be a non-empty string when supplied.", "intent_id")
        if version is not None and (not _is_int(version) or version < 1):
            return _err("INVALID_FILTER", "version must be an integer of 1 or greater when supplied.", "version")
        if not isinstance(current_only, bool):
            return _err("INVALID_FILTER", "current_only must be a boolean.", "current_only")
        if application_status is not None and application_status not in ("SUBMITTED", "WITHDRAWN"):
            return _err("INVALID_FILTER", "application_status must be SUBMITTED or WITHDRAWN.", "application_status")
        if not _is_int(limit) or limit < 1:
            return _err("INVALID_FILTER", "limit must be an integer between 1 and 100.", "limit")
        if not _is_int(offset) or offset < 0:
            return _err("INVALID_FILTER", "offset must be an integer of 0 or greater.", "offset")
        page_limit = min(limit, 100)

        rows = sorted(self.config.applications.values(), key=lambda a: (a.intent_id, a.version))
        if intent_id is not None:
            rows = [a for a in rows if a.intent_id == intent_id]
        if version is not None:
            rows = [a for a in rows if a.version == version]
        if application_status is not None:
            rows = [a for a in rows if a.application_status == application_status]
        if current_only:
            rows = [a for a in rows if a.version == self._current_intent_version(a.intent_id)]
        total = len(rows)
        page = rows[offset: offset + page_limit]
        return {
            "total": total,
            "limit": page_limit,
            "offset": offset,
            "items": [self._app_item(a) for a in page],
        }

    @tool
    def export_intent_to_cut_decision(
        self,
        intent_id: str,
        intent_version: int,
        decision: Literal["APPROVED", "CONDITIONAL", "DENIED", "WITHDRAWN"],
        conditions: List[str],
        valid_from: str,
        valid_through: str,
        issued_at: str,
        signing_route: Literal["PUBLIC_MEETING", "OUTSIDE_PUBLIC_MEETING"],
        decision_id: Optional[str] = None,
        decision_version: Optional[int] = None,
    ) -> dict:
        """Issue, correct or withdraw one versioned decision in the fixed Maple Ridge Assessing to Cold Brook
        Forestry wire, citing one exact application version.

        A decision authorizes only the cited intent_id and intent_version, inside valid_from through valid_through.
        APPROVED needs every review check including the buffer minimum; CONDITIONAL needs the hard checks and at least
        one condition; DENIED needs at least one explanation condition; WITHDRAWN is terminal for its decision_id and
        later authority requires a new `<intent_id>-Dn` family. Signing outside a public meeting requires current
        posting evidence whose eligibility instant is at or before issued_at. Refusals leave state unchanged.

        Args:
            intent_id: Application identifier to cite, such as ITC-2026-0032.
            intent_version: Exact application version cited; must exist and, except for withdrawal, be current and
                SUBMITTED.
            decision: APPROVED, CONDITIONAL, DENIED, or WITHDRAWN.
            conditions: Array of non-empty strings; CONDITIONAL and DENIED require at least one.
            valid_from: First authorized calendar date, YYYY-MM-DD, inside the season and any planned window.
            valid_through: Last authorized calendar date, YYYY-MM-DD, inclusive.
            issued_at: Issuance instant as ISO 8601 UTC; not later than the town clock nor before submitted_at.
            signing_route: PUBLIC_MEETING or OUTSIDE_PUBLIC_MEETING.
            decision_id: Optional existing family for a correction; a new family must equal the allocated
                `<intent_id>-Dn` and is refused while another family is in force.
            decision_version: Optional next version of that family; must match the computed next version.

        Returns:
            Exactly the decision wire keys - decision_id, decision_version, intent_id, intent_version, sale_id,
            tract_id, landowner_id, logger_id, town_id, decision, conditions, valid_from, valid_through, issued_at.
        """
        if not isinstance(intent_id, str) or not intent_id.strip():
            return _err("INVALID_FIELD", "intent_id must be a non-empty string.", "intent_id")
        if not _is_int(intent_version) or intent_version < 1:
            return _err("INVALID_INTENT_VERSION", "intent_version must be an integer of 1 or greater.", "intent_version")
        if decision not in ("APPROVED", "CONDITIONAL", "DENIED", "WITHDRAWN"):
            return _err("INVALID_DECISION", "decision must be APPROVED, CONDITIONAL, DENIED or WITHDRAWN.", "decision")
        if signing_route not in ("PUBLIC_MEETING", "OUTSIDE_PUBLIC_MEETING"):
            return _err(
                "INVALID_SIGNING_ROUTE",
                "signing_route must be PUBLIC_MEETING or OUTSIDE_PUBLIC_MEETING.",
                "signing_route",
            )
        if not isinstance(conditions, list) or any(not isinstance(c, str) for c in conditions):
            return _err(
                "INVALID_CONDITIONS",
                "conditions must be an array of strings; accepted: [] or one or more non-empty strings.",
                "conditions",
            )
        if any(not c.strip() for c in conditions):
            return _err("INVALID_CONDITIONS", "each condition must be a non-empty string.", "conditions")
        if decision in ("CONDITIONAL", "DENIED") and not conditions:
            return _err(
                "CONDITIONS_REQUIRED",
                f"a {decision} decision must carry at least one condition or explanation string.",
                "conditions",
            )

        app = self.config.applications.get(_app_key(intent_id, intent_version))
        if app is None:
            received = sorted(a.version for a in self.config.applications.values() if a.intent_id == intent_id)
            if not received:
                return _err("NOT_FOUND", f"no application was ever received for intent {intent_id}.", "intent_id")
            return _err(
                "NOT_FOUND",
                f"intent {intent_id} version {intent_version} was never received; received versions: {received}.",
                "intent_version",
            )
        current_app_version = self._current_intent_version(intent_id)
        if intent_version != current_app_version:
            return _err(
                "STALE_INTENT_VERSION",
                f"intent {intent_id} version {intent_version} is superseded by version {current_app_version}; "
                f"accepted: cite version {current_app_version}.",
                "intent_version",
            )
        if app.application_status != "SUBMITTED" and decision != "WITHDRAWN":
            return _err(
                "INVALID_APPLICATION_STATE",
                f"intent {intent_id} version {intent_version} is WITHDRAWN; accepted: a WITHDRAWN decision, "
                "or a later received version whose application_status is SUBMITTED.",
                "application_status",
            )

        all_families: Dict[str, List[IntentToCutDecisionVersion]] = {}
        for dec in self.config.decisions.values():
            all_families.setdefault(dec.decision_id, []).append(dec)

        def _current_of(identifier: str) -> IntentToCutDecisionVersion:
            return max(all_families[identifier], key=lambda d: d.decision_version)

        families_here = {
            did: rows for did, rows in all_families.items() if all(r.intent_id == intent_id for r in rows)
        }
        open_families = [did for did in families_here if _current_of(did).decision != "WITHDRAWN"]
        ordinals = {did: _family_ordinal(did, intent_id) for did in families_here}
        next_n = (max(ordinals.values()) if ordinals else 0) + 1
        new_family_id = f"{intent_id}-D{next_n}"
        open_sorted = sorted(open_families, key=lambda d: (ordinals[d], d))

        if decision_id is not None:
            if not isinstance(decision_id, str) or not decision_id.strip():
                return _err("INVALID_DECISION_ID", "decision_id must be a non-empty string.", "decision_id")
            if decision_id in all_families and decision_id not in families_here:
                return _err(
                    "INVALID_DECISION_ID",
                    f"decision_id {decision_id!r} belongs to a different intent; "
                    f"accepted: {open_sorted[0] if open_sorted else new_family_id}.",
                    "decision_id",
                )
            if decision_id in families_here:
                if _current_of(decision_id).decision == "WITHDRAWN":
                    return _err(
                        "DECISION_WITHDRAWN",
                        f"decision {decision_id} was withdrawn and is terminal; accepted: a new family {new_family_id}.",
                        "decision_id",
                    )
                target = decision_id
            else:
                if open_sorted:
                    return _err(
                        "DECISION_FAMILY_OPEN",
                        f"decision family {open_sorted[0]} is still in force for intent {intent_id}; accepted: correct "
                        f"it here, or withdraw it and then allocate {new_family_id}.",
                        "decision_id",
                    )
                if decision_id != new_family_id:
                    return _err(
                        "INVALID_DECISION_ID",
                        f"decision_id must be {new_family_id} for a new family of intent {intent_id}.",
                        "decision_id",
                    )
                target = decision_id
        else:
            if decision == "WITHDRAWN":
                if not open_sorted:
                    return _err(
                        "DECISION_NOT_FOUND",
                        f"intent {intent_id} has no decision in force to withdraw; accepted: issue a decision first.",
                        "decision_id",
                    )
                target = open_sorted[-1]
            elif open_sorted:
                target = open_sorted[-1]
            else:
                target = new_family_id

        if decision == "WITHDRAWN" and target not in families_here:
            return _err(
                "DECISION_NOT_FOUND",
                f"decision_id {target} has no existing version to withdraw; accepted: an existing decision_id that is "
                "not withdrawn.",
                "decision_id",
            )

        computed_version = (
            max(r.decision_version for r in families_here[target]) + 1 if target in families_here else 1
        )
        if decision_version is not None:
            if not _is_int(decision_version) or decision_version < 1:
                return _err(
                    "INVALID_DECISION_VERSION",
                    "decision_version must be an integer of 1 or greater.",
                    "decision_version",
                )
            if decision_version != computed_version:
                return _err(
                    "INVALID_DECISION_VERSION",
                    f"decision {target} accepts version {computed_version} next; received {decision_version}.",
                    "decision_version",
                )

        try:
            issued = _parse_ts(issued_at)
        except ValueError as exc:
            return _err("INVALID_TIMESTAMP", str(exc), "issued_at")
        if issued > self._now():
            return _err(
                "ISSUANCE_IN_FUTURE",
                f"issued_at must not be later than the current town instant {self.config.current_time}.",
                "issued_at",
            )
        if issued < _parse_ts(app.submitted_at):
            return _err(
                "ISSUED_BEFORE_SUBMISSION",
                f"issued_at must not be earlier than the cited application's submitted_at {app.submitted_at}.",
                "issued_at",
            )

        try:
            window_start = _parse_date(valid_from)
            window_end = _parse_date(valid_through)
        except ValueError as exc:
            return _err("INVALID_DATE", str(exc), "valid_from/valid_through")
        if window_start > window_end:
            return _err(
                "INVALID_VALIDITY_WINDOW",
                f"valid_from {window_start.isoformat()} must not be after valid_through {window_end.isoformat()}.",
                "valid_from/valid_through",
            )
        reference = self.config.town_reference
        if window_start < _parse_date(reference.season_start) or window_end > _parse_date(reference.season_end):
            return _err(
                "OUTSIDE_SEASON_WINDOW",
                f"validity must lie inside the season {reference.season_start} through {reference.season_end}.",
                "valid_from/valid_through",
            )
        if decision in ("APPROVED", "CONDITIONAL"):
            if window_start < _parse_date(app.planned_start_date) or window_end > _parse_date(app.planned_end_date):
                return _err(
                    "OUTSIDE_PLANNED_WINDOW",
                    f"validity must lie inside the cited planned window {app.planned_start_date} through "
                    f"{app.planned_end_date}.",
                    "valid_from/valid_through",
                )

        checks = self._checks(app)
        failed = sorted(c["name"] for c in checks if not c["passed"])
        hard_failed = sorted(name for name in failed if name != "BUFFER_MINIMUM")
        if decision == "APPROVED" and failed:
            return _err(
                "REVIEW_NOT_MET",
                f"APPROVED requires every review check to pass; failing: {failed}. accepted: CONDITIONAL or DENIED.",
                "decision",
            )
        if decision == "CONDITIONAL" and hard_failed:
            return _err(
                "REVIEW_NOT_MET",
                f"CONDITIONAL requires the hard review checks to pass; failing: {hard_failed}. accepted: DENIED.",
                "decision",
            )

        if decision in ("APPROVED", "CONDITIONAL") and signing_route == "OUTSIDE_PUBLIC_MEETING":
            posting = self._current_posting(intent_id, intent_version)
            if posting is None:
                return _err(
                    "POSTING_REQUIRED",
                    f"signing outside a public meeting requires current posting evidence for intent {intent_id} "
                    f"version {intent_version}; accepted: record_posting_evidence first, or PUBLIC_MEETING.",
                    "signing_route",
                )
            eligible = self._posting_eligible_at(_parse_ts(posting.posted_at))
            if issued < eligible:
                return _err(
                    "POSTING_NOT_ELAPSED",
                    f"issued_at must be at or after the posting-eligibility instant {_format_ts(eligible)} "
                    f"computed from posted_at {posting.posted_at}.",
                    "issued_at",
                )

        record = IntentToCutDecisionVersion(
            decision_id=target,
            decision_version=computed_version,
            intent_id=app.intent_id,
            intent_version=app.version,
            sale_id=app.sale_id,
            tract_id=app.tract_id,
            landowner_id=app.landowner_id,
            logger_id=app.logger_id,
            town_id=app.town_id,
            decision=decision,
            conditions=list(conditions),
            valid_from=window_start.isoformat(),
            valid_through=window_end.isoformat(),
            issued_at=issued_at,
            signing_route=signing_route,
        )
        decisions = dict(self.config.decisions)
        decisions[_dec_key(record.decision_id, record.decision_version)] = record
        if not self._install(decisions=decisions):
            return _err("INVALID_STATE", "the decision could not be stored.", "decisions")
        return self._dec_wire(record)

    @tool
    def list_intent_to_cut_decisions(
        self,
        decision_id: Optional[str] = None,
        decision_version: Optional[int] = None,
        intent_id: Optional[str] = None,
        intent_version: Optional[int] = None,
        current_only: bool = False,
        decision: Optional[Literal["APPROVED", "CONDITIONAL", "DENIED", "WITHDRAWN"]] = None,
        limit: int = 20,
        offset: int = 0,
    ) -> dict:
        """List decision versions with every wire value plus the local signing route and derived authorization.

        Each item exposes the retained local audit field signing_route so the clerk can audit whether a version was
        signed at a public meeting or outside one, which controls whether posting evidence was a prerequisite.
        Ordered by decision_id and decision_version. An empty result is a success with an empty items array.

        Args:
            decision_id: Optional decision identifier filter.
            decision_version: Optional exact decision version filter.
            intent_id: Optional cited application identifier filter.
            intent_version: Optional cited application version filter.
            current_only: When true, return only the highest decision_version for each decision_id.
            decision: Optional APPROVED, CONDITIONAL, DENIED or WITHDRAWN filter.
            limit: Page size, default 20, capped at 100.
            offset: Zero-based page offset, default 0.

        Returns:
            total, limit, offset and items; each item carries all decision wire keys plus the local audit field
            signing_route (PUBLIC_MEETING or OUTSIDE_PUBLIC_MEETING), is_current, is_controlling and
            authorization_state (AUTHORIZING, NOT_AUTHORIZING, EXPIRED, DENIED or WITHDRAWN).
        """
        if decision_id is not None and (not isinstance(decision_id, str) or not decision_id.strip()):
            return _err("INVALID_FILTER", "decision_id must be a non-empty string when supplied.", "decision_id")
        if decision_version is not None and (not _is_int(decision_version) or decision_version < 1):
            return _err(
                "INVALID_FILTER",
                "decision_version must be an integer of 1 or greater when supplied.",
                "decision_version",
            )
        if intent_id is not None and (not isinstance(intent_id, str) or not intent_id.strip()):
            return _err("INVALID_FILTER", "intent_id must be a non-empty string when supplied.", "intent_id")
        if intent_version is not None and (not _is_int(intent_version) or intent_version < 1):
            return _err(
                "INVALID_FILTER",
                "intent_version must be an integer of 1 or greater when supplied.",
                "intent_version",
            )
        if not isinstance(current_only, bool):
            return _err("INVALID_FILTER", "current_only must be a boolean.", "current_only")
        if decision is not None and decision not in ("APPROVED", "CONDITIONAL", "DENIED", "WITHDRAWN"):
            return _err("INVALID_FILTER", "decision must be APPROVED, CONDITIONAL, DENIED or WITHDRAWN.", "decision")
        if not _is_int(limit) or limit < 1:
            return _err("INVALID_FILTER", "limit must be an integer between 1 and 100.", "limit")
        if not _is_int(offset) or offset < 0:
            return _err("INVALID_FILTER", "offset must be an integer of 0 or greater.", "offset")
        page_limit = min(limit, 100)

        rows = sorted(self.config.decisions.values(), key=lambda d: (d.decision_id, d.decision_version))
        if decision_id is not None:
            rows = [d for d in rows if d.decision_id == decision_id]
        if decision_version is not None:
            rows = [d for d in rows if d.decision_version == decision_version]
        if intent_id is not None:
            rows = [d for d in rows if d.intent_id == intent_id]
        if intent_version is not None:
            rows = [d for d in rows if d.intent_version == intent_version]
        if decision is not None:
            rows = [d for d in rows if d.decision == decision]
        if current_only:
            rows = [
                d
                for d in rows
                if d.decision_version
                == max(x.decision_version for x in self.config.decisions.values() if x.decision_id == d.decision_id)
            ]
        total = len(rows)
        page = rows[offset: offset + page_limit]
        return {
            "total": total,
            "limit": page_limit,
            "offset": offset,
            "items": [self._dec_item(d) for d in page],
        }

    @tool
    def record_posting_evidence(
        self, intent_id: str, intent_version: int, posted_at: str, posted_place: str
    ) -> dict:
        """Record or correct the town's public posting evidence for one exact intent version.

        Posting evidence supports signing outside a public meeting: issuance must be at or after the instant when 24
        counted hours have elapsed after posted_at in America/New_York, excluding hours on Sundays and town holidays.
        Re-posting or a correction appends the next posting_version and supersedes the lower one; an identical
        re-record returns the current evidence with created false and writes nothing. Reads re-evaluate eligibility.

        Args:
            intent_id: Application identifier the posting applies to.
            intent_version: Exact application version the posting applies to.
            posted_at: Instant the notice was posted, ISO 8601 UTC; not later than the town clock.
            posted_place: Public location where the notice was posted; must be non-empty.

        Returns:
            intent_id, intent_version, posting_version, posted_at, posted_place, recorded_at,
            posting_eligible_at and created.
        """
        if not isinstance(intent_id, str) or not intent_id.strip():
            return _err("INVALID_FIELD", "intent_id must be a non-empty string.", "intent_id")
        if not _is_int(intent_version) or intent_version < 1:
            return _err("INVALID_INTENT_VERSION", "intent_version must be an integer of 1 or greater.", "intent_version")
        if not isinstance(posted_place, str) or not posted_place.strip():
            return _err("INVALID_POSTED_PLACE", "posted_place must be a non-empty string.", "posted_place")
        try:
            posted = _parse_ts(posted_at)
        except ValueError as exc:
            return _err("INVALID_TIMESTAMP", str(exc), "posted_at")
        if posted > self._now():
            return _err(
                "POSTING_IN_FUTURE",
                f"posted_at must not be later than the current town instant {self.config.current_time}.",
                "posted_at",
            )
        if _app_key(intent_id, intent_version) not in self.config.applications:
            received = sorted(a.version for a in self.config.applications.values() if a.intent_id == intent_id)
            if not received:
                return _err("NOT_FOUND", f"no application was ever received for intent {intent_id}.", "intent_id")
            return _err(
                "NOT_FOUND",
                f"intent {intent_id} version {intent_version} was never received; received versions: {received}.",
                "intent_version",
            )

        current = self._current_posting(intent_id, intent_version)
        if current is not None and _parse_ts(current.posted_at) == posted and current.posted_place == posted_place:
            payload = self._posting_payload(current)
            payload["created"] = False
            return payload

        posting_version = 1 if current is None else current.posting_version + 1
        record = PostingEvidence(
            intent_id=intent_id,
            intent_version=intent_version,
            posting_version=posting_version,
            posted_at=posted_at,
            posted_place=posted_place,
            recorded_at=self.config.current_time,
        )
        postings = dict(self.config.posting_evidence)
        postings[_post_key(intent_id, intent_version, posting_version)] = record
        if not self._install(posting_evidence=postings):
            return _err("INVALID_STATE", "the posting evidence could not be stored.", "posting_evidence")
        payload = self._posting_payload(record)
        payload["created"] = True
        return payload

    @tool
    def get_town_reference(self) -> dict:
        """Read the town reference row used by import, review and issuance.

        Returns jurisdiction and time zone, the tax-year and season windows, the stream-buffer minimum, withholding
        grounds, condition templates, town holidays and the registered sale-party identifiers. No parameters; no
        writes.

        Returns:
            The TownReference row: jurisdiction and time_zone, tax-year and season windows, buffer_minimum_ft,
            withholding_grounds, condition_templates, holiday_dates and the registered sale, tract, landowner,
            logger identifiers and acres.
        """
        reference = self.config.town_reference
        return {
            "town_id": reference.town_id,
            "office_name": reference.office_name,
            "county": reference.county,
            "state": reference.state,
            "time_zone": reference.time_zone,
            "tax_year_start": reference.tax_year_start,
            "tax_year_end": reference.tax_year_end,
            "season_start": reference.season_start,
            "season_end": reference.season_end,
            "buffer_minimum_ft": reference.buffer_minimum_ft,
            "waterbody_name": reference.waterbody_name,
            "withholding_grounds": list(reference.withholding_grounds),
            "condition_templates": list(reference.condition_templates),
            "holiday_dates": list(reference.holiday_dates),
            "registered_sale_id": reference.registered_sale_id,
            "registered_tract_id": reference.registered_tract_id,
            "registered_landowner_id": reference.registered_landowner_id,
            "registered_logger_id": reference.registered_logger_id,
            "registered_acres": reference.registered_acres,
        }


TOOL_CLASS = MapleRidgeAssessing
