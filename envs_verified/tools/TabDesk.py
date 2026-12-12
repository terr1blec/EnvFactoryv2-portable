"""TabDesk: analyst tabulation desk for Tilden Survey study case CVT-2026-07.

Joins a cited FieldDesk response-set version to a cited SiteIndex reference-table
version on the shared site code, reports unmatched sites instead of dropping them,
and saves numbered SHA-256-checksummed zone counts, question frequencies and 1-5
rating means, each with the base count of respondents who actually answered.
"""

from __future__ import annotations

import base64
import hashlib
import json
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
from typing import Annotated, Dict, List, Literal, Optional, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool

STUDY_CASE_ID = "CVT-2026-07"
MAX_PAGE_SIZE = 200
DEFAULT_PAGE_SIZE = 50
ZONE_CODES = [("Z1", "North"), ("Z2", "Central"), ("Z3", "South")]
VALID_ZONE_CODES = ["Z1", "Z2", "Z3"]
TABULATION_KINDS = ["zone_grouped", "question_frequency", "rating_summary"]
RESULT_STATUSES = ["current", "superseded", "voided"]
VOID_REASON_CODES = [
    "wrong_response_set_version",
    "wrong_reference_table_version",
    "wrong_question_code",
    "mistaken_filter",
]
CHECKSUM_ALGORITHM = "SHA-256"
CANONICAL_RENDERING = (
    "UTF-8 JSON of study_case, tabulation_reference, version_number, tabulation_kind, "
    "question_code, response_set_version, reference_table_version, form_version, spec, "
    "column_names, base_counts, unmatched, rows, overall; separators ',' and ':' with no "
    "whitespace, rows in stored order, numbers at stored precision"
)

AnswersWire = Dict[str, Optional[Union[str, int]]]
UsableResponseWire = Dict[str, Union[str, int, None, AnswersWire]]
QuestionWire = Dict[str, Union[str, int, None, List[Dict[str, str]]]]
CountsWire = Dict[str, int]
ColumnWire = Dict[str, str]
ReferenceRowWire = Dict[str, str]


def _tz_for(name: str):
    try:
        from zoneinfo import ZoneInfo

        return ZoneInfo(name)
    except Exception:  # pragma: no cover - July 2026 is PDT
        return timezone(timedelta(hours=-7), "PDT")


def _parse_ts(value: str) -> datetime:
    dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    if dt.tzinfo is None:
        raise ValueError("timestamp must carry an offset")
    return dt


def _parse_date_strict(value: str) -> Optional[date]:
    if not isinstance(value, str):
        return None
    try:
        parsed = date.fromisoformat(value)
    except ValueError:
        return None
    if parsed.isoformat() != value:
        return None
    return parsed


def _error(code: str, message: str, field: Optional[str] = None) -> dict:
    err: Dict[str, str] = {"code": code, "message": message}
    if field:
        err["field"] = field
    return {"success": False, "error": err}


def _is_int(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _round_half_up(value: Decimal, precision: int) -> float:
    quant = Decimal(1).scaleb(-precision)
    return float(value.quantize(quant, rounding=ROUND_HALF_UP))


def _percent(count: int, base: int, precision: int) -> Optional[float]:
    if base <= 0:
        return None
    return _round_half_up(Decimal(count) * Decimal(100) / Decimal(base), precision)


def _encode_token(kind: str, key: str, offset: int) -> str:
    raw = f"{kind}|{key}|{offset}".encode("utf-8")
    return base64.urlsafe_b64encode(raw).decode("ascii")


def _decode_token(token: str, kind: str, key: str) -> Optional[int]:
    if not isinstance(token, str) or not token:
        return None
    try:
        raw = base64.urlsafe_b64decode(token.encode("ascii")).decode("utf-8")
    except Exception:
        return None
    parts = raw.split("|")
    if len(parts) != 3 or parts[0] != kind or parts[1] != key:
        return None
    try:
        offset = int(parts[2])
    except ValueError:
        return None
    if offset < 0:
        return None
    return offset


# ---------------------------------------------------------------------------
# Schema
# ---------------------------------------------------------------------------


class ZoneCode(BaseModel):
    code: str
    label: str


class AnswerOption(BaseModel):
    code: str
    label: str


class Question(BaseModel):
    question_code: str
    question_type: Literal["categorical", "rating_1_5", "text"]
    answer_options: List[AnswerOption] = Field(default_factory=list)
    scale_min: Optional[int] = None
    scale_max: Optional[int] = None
    max_length: Optional[int] = Field(default=None, ge=1, strict=True)


class ResponseCounts(BaseModel):
    usable: int = Field(ge=0)
    withdrawn: int = Field(ge=0)
    excluded: int = Field(ge=0)
    total: int = Field(ge=0)


class UsableResponse(BaseModel):
    response_id: str
    site_code: str
    captured_at: str
    answers: Dict[str, Optional[Union[str, int]]] = Field(default_factory=dict)


class StudyCase(BaseModel):
    study_case: str
    client_organization: str
    brief_version: int
    brief_issued_at: str
    fieldwork_start: str
    fieldwork_end: str
    form_version: int
    question_codes: List[str]
    site_scope: List[str]
    zone_codes: List[ZoneCode]


class ResponseSetVersion(BaseModel):
    study_case: str
    set_version: int = Field(ge=1)
    brief_version: int
    form_version: int
    window_start: str
    window_end: str
    issued_at: str
    counts: ResponseCounts
    questions: List[Question]
    usable_responses: List[UsableResponse]
    withdrawn_response_ids: List[str] = Field(default_factory=list)
    excluded_response_ids: List[str] = Field(default_factory=list)
    status: Literal["current", "superseded"] = "current"
    superseded_by_set_version: Optional[int] = None
    content_digest: str
    recorded_at: str


class ReferenceColumn(BaseModel):
    name: str
    type: str
    description: str = ""


class ReferenceRow(BaseModel):
    site_code: str
    zone_code: Literal["Z1", "Z2", "Z3"]
    site_type: str = ""
    boarding_band: str = ""


class ReferenceTableVersion(BaseModel):
    study_case: str
    reference_table_version: int = Field(ge=1)
    published_at: str
    status: Literal["current", "superseded"] = "current"
    superseded_by_reference_table_version: Optional[int] = None
    columns: List[ReferenceColumn]
    rows: List[ReferenceRow]
    recorded_at: str


class ResultColumn(BaseModel):
    name: str
    type: str
    unit: str


class ResultSpec(BaseModel):
    group_dimension: Literal["zone_code", "none"]
    site_codes: Optional[List[str]] = None
    captured_from: Optional[str] = None
    captured_to: Optional[str] = None
    sort: str
    percent_precision: Optional[int] = None
    mean_precision: Optional[int] = None
    percentage_direction: Literal["valid_answers"] = "valid_answers"


class GroupBase(BaseModel):
    group_label: str
    base: int


class BaseCounts(BaseModel):
    question_base: int
    by_group: List[GroupBase] = Field(default_factory=list)


class UnmatchedReport(BaseModel):
    response_count: int = 0
    site_codes: List[str] = Field(default_factory=list)
    response_ids: List[str] = Field(default_factory=list)


class DistributionEntry(BaseModel):
    value: int
    count: int


class RatingSummary(BaseModel):
    response_count: int
    base: int
    mean: Optional[float] = None
    min: Optional[int] = None
    max: Optional[int] = None
    distribution: List[DistributionEntry] = Field(default_factory=list)
    no_answers: bool = False


class ResultRow(BaseModel):
    group_label: str
    answer_code: Optional[str] = None
    answer_label: Optional[str] = None
    count: Optional[int] = None
    base: int = 0
    percent: Optional[float] = None
    missing_count: Optional[int] = None
    response_count: Optional[int] = None
    mean: Optional[float] = None
    min: Optional[int] = None
    max: Optional[int] = None
    distribution: Optional[List[DistributionEntry]] = None
    no_answers: bool = False


class ResultSetVersion(BaseModel):
    result_set_id: str
    study_case: str
    tabulation_reference: str
    tabulation_kind: Literal["zone_grouped", "question_frequency", "rating_summary"]
    question_code: str
    version_number: int = Field(ge=1)
    response_set_version: int
    reference_table_version: int
    form_version: int
    spec: ResultSpec
    status: Literal["current", "superseded", "voided"] = "current"
    superseded_by_version_number: Optional[int] = None
    superseded_reason: Optional[str] = None
    revision_reason: Optional[str] = None
    void_reason_code: Optional[
        Literal[
            "wrong_response_set_version",
            "wrong_reference_table_version",
            "wrong_question_code",
            "mistaken_filter",
        ]
    ] = None
    voided_at: Optional[str] = None
    executed_at: str
    row_count: int
    columns: List[ResultColumn]
    base_counts: BaseCounts
    unmatched: UnmatchedReport
    overall: Optional[RatingSummary] = None
    rows: List[ResultRow]
    checksum_algorithm: Literal["SHA-256"] = "SHA-256"
    checksum_value: str


# ---------------------------------------------------------------------------
# Opening fixtures (deterministic, derived only from fixed constants)
# ---------------------------------------------------------------------------

_SITE_ROWS = [
    ("S01", "Z1", "TRANSIT_CENTER", "HIGH"),
    ("S02", "Z1", "PARK_AND_RIDE", "MEDIUM"),
    ("S03", "Z2", "CURBSIDE_STOP", "LOW"),
    ("S04", "Z2", "INTERMODAL_HUB", "HIGH"),
    ("S05", "Z2", "SHELTERED_STOP", "MEDIUM"),
    ("S06", "Z3", "SHELTERED_STOP", "MEDIUM"),
    ("S07", "Z1", "CURBSIDE_STOP", "LOW"),
    ("S08", "Z2", "TRANSIT_CENTER", "HIGH"),
    ("S09", "Z3", "CURBSIDE_STOP", "LOW"),
    ("S10", "Z3", "PARK_AND_RIDE", "MEDIUM"),
    ("S11", "Z2", "SHELTERED_STOP", "MEDIUM"),
    ("S12", "Z3", "TRANSIT_CENTER", "HIGH"),
]

# Frozen FieldDesk owner snapshot: get_form_version(4) and
# get_response_set(2, usable_page_size=500), captured 2026-12-08.
# Owner source SHA-256: 08a8cb20d003ce99522c9dbb23b2b77eb7ef3a69558571e89c81679b09098f35.
# Keep this module self-contained for single-file workflow exports. The constructor
# below copies the owner's deterministic opening allocation, not an independent survey.
# Refresh from those public reads and compare every row, question and digest in tests;
# never rewrite a serialized response-set version when loading an existing world.
_OPENING_FIELD_DIGEST = "sha256:8326012353d9f708cc001df623e9d469b41b3462b35ac563c745e45aeb37aa75"

_QUESTION_SPECS = [
    ("Q1", "categorical", [(c, c) for c in ["COMMUTE", "SCHOOL", "SHOPPING", "MEDICAL", "LEISURE", "OTHER"]]),
    ("Q2", "categorical", [(c, c) for c in ["DAILY", "WEEKLY", "MONTHLY", "RARELY", "FIRST_TIME"]]),
    ("Q3", "categorical", [(c, c) for c in ["CASH", "DAY_PASS", "MONTHLY_PASS", "STUDENT_PASS", "EMPLOYER_PASS", "REDUCED_FARE", "OTHER"]]),
    ("Q4", "categorical", [(c, c) for c in ["NONE", "ONE", "TWO_OR_MORE"]]),
    ("Q5", "rating_1_5", []),
    ("Q6", "rating_1_5", []),
    ("Q7", "categorical", [(c, c) for c in ["YES", "NO", "UNSURE"]]),
    ("Q8", "text", []),
]


def _build_questions() -> List[Question]:
    out: List[Question] = []
    for code, qtype, options in _QUESTION_SPECS:
        if qtype == "rating_1_5":
            out.append(
                Question(
                    question_code=code,
                    question_type=qtype,
                    answer_options=[],
                    scale_min=1,
                    scale_max=5,
                )
            )
        elif qtype == "text":
            out.append(Question(question_code=code, question_type=qtype, max_length=500))
        else:
            out.append(
                Question(
                    question_code=code,
                    question_type=qtype,
                    answer_options=[AnswerOption(code=c, label=l) for c, l in options],
                )
            )
    return out


def _build_usable_responses() -> List[UsableResponse]:
    """Reproduce the frozen owner's 412 published v2 rows, in its response-ID order."""
    options = {code: [value for value, _ in values] for code, _, values in _QUESTION_SPECS}
    sites = [site for site, _, _, _ in _SITE_ROWS]
    out: List[UsableResponse] = []
    for index in range(412):
        response_id = "R-%d" % (2201 + index)
        day = min(17, 6 + index * 11 // 412)
        hour = 7 + (index * 7) % 11
        minute = (index * 13) % 60
        captured = "2026-07-%02dT%02d:%02d:00-07:00" % (day, hour, minute)
        answers = {
            "Q1": options["Q1"][index % len(options["Q1"])],
            "Q2": options["Q2"][(index // 2) % len(options["Q2"])],
            "Q3": options["Q3"][(index * 3) % len(options["Q3"])],
            "Q4": options["Q4"][index % len(options["Q4"])],
            "Q5": 2 if response_id == "R-2214" else 1 + (index * 3) % 5,
            "Q6": 1 + (index * 2) % 5,
            "Q7": options["Q7"][index % len(options["Q7"])],
        }
        if index % 3 == 0:
            answers["Q8"] = "Route kept to schedule."
        site_code = sites[index % 12]
        # These two owner-established site/capture exceptions identify the revision case.
        if response_id == "R-2214":
            site_code = "S04"
        elif response_id == "R-2308":
            site_code = "S09"
            captured = "2026-07-13T07:48:00-07:00"
        out.append(UsableResponse(
            response_id=response_id, site_code=site_code, captured_at=captured, answers=answers,
        ))
    return out


def _build_response_sets() -> Dict[str, ResponseSetVersion]:
    responses = _build_usable_responses()
    version = ResponseSetVersion(
        study_case=STUDY_CASE_ID,
        set_version=2,
        brief_version=2,
        form_version=4,
        window_start="2026-07-06",
        window_end="2026-07-17",
        issued_at="2026-07-18T16:20:00-07:00",
        counts=ResponseCounts(usable=412, withdrawn=6, excluded=0, total=418),
        questions=_build_questions(),
        usable_responses=responses,
        withdrawn_response_ids=["R-2613", "R-2614", "R-2615", "R-2616", "R-2617", "R-2618"],
        excluded_response_ids=[],
        status="current",
        superseded_by_set_version=None,
        content_digest=_OPENING_FIELD_DIGEST,
        recorded_at="2026-07-20T09:00:00-07:00",
    )
    return {"2": version}


def _build_reference_tables() -> Dict[str, ReferenceTableVersion]:
    columns = [
        ReferenceColumn(name="site_code", type="string", description="Shared site code S01-S12; the only join key."),
        ReferenceColumn(name="zone_code", type="string", description="Zone code Z1, Z2 or Z3; the only downstream grouping label."),
        ReferenceColumn(name="site_type", type="string", description="Site type attribute."),
        ReferenceColumn(name="boarding_band", type="string", description="Boarding band attribute."),
    ]
    rows = [
        ReferenceRow(site_code=s, zone_code=z, site_type=t, boarding_band=b) for s, z, t, b in _SITE_ROWS
    ]
    version = ReferenceTableVersion(
        study_case=STUDY_CASE_ID,
        reference_table_version=3,
        published_at="2026-07-15T11:20:00-07:00",
        status="current",
        superseded_by_reference_table_version=None,
        columns=columns,
        rows=rows,
        recorded_at="2026-07-20T09:00:00-07:00",
    )
    return {"3": version}


def _default_study() -> StudyCase:
    return StudyCase(
        study_case=STUDY_CASE_ID,
        client_organization="Crescent Valley Transit",
        brief_version=2,
        brief_issued_at="2026-07-02",
        fieldwork_start="2026-07-06",
        fieldwork_end="2026-07-17",
        form_version=4,
        question_codes=[code for code, _, _ in _QUESTION_SPECS],
        site_scope=[site for site, _, _, _ in _SITE_ROWS],
        zone_codes=[ZoneCode(code=c, label=l) for c, l in ZONE_CODES],
    )


class TabDeskState(BaseModel):
    current_time: str = "2026-07-20T16:00:00+00:00"
    timezone_name: str = "America/Los_Angeles"
    study: StudyCase = Field(default_factory=_default_study)
    response_sets: Dict[str, ResponseSetVersion] = Field(default_factory=_build_response_sets)
    reference_tables: Dict[str, ReferenceTableVersion] = Field(default_factory=_build_reference_tables)
    result_sets: Dict[str, ResultSetVersion] = Field(default_factory=dict)


AUTHORING_POLICY = {
    "seed": ["/response_sets", "/reference_tables"],
    "advance": [],
    "protected": [
        "/study",
        "/current_time",
        "/timezone_name",
        "/result_sets/*/rows",
        "/result_sets/*/checksum_value",
        "/result_sets/*/response_set_version",
        "/result_sets/*/reference_table_version",
    ],
    "collections": {
        "/response_sets": {"key": "set_version"},
        "/reference_tables": {"key": "reference_table_version"},
        "/result_sets": {"key": "result_set_id"},
    },
}


class _Refusal(Exception):
    """Internal refusal carrying a public error envelope."""

    def __init__(self, payload: dict):
        super().__init__(payload.get("error", {}).get("message", "refused"))
        self.payload = payload


def _question_dump(question: Question) -> dict:
    out: Dict[str, object] = {
        "question_code": question.question_code,
        "question_type": question.question_type,
    }
    if question.question_type == "categorical":
        out["answer_options"] = [
            {"code": option.code, "label": option.label} for option in question.answer_options
        ]
    elif question.question_type == "rating_1_5":
        out["scale_min"] = question.scale_min
        out["scale_max"] = question.scale_max
    else:
        out["max_length"] = question.max_length
    return out


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants a Seed or Advance edit must keep for TabDesk."""
    response_sets = after.get("response_sets") or {}
    tables = after.get("reference_tables") or {}
    result_sets = after.get("result_sets") or {}
    study = after.get("study") or {}
    question_codes = list(study.get("question_codes") or [])

    for key, rs in response_sets.items():
        label = "response set %s" % key
        counts = rs.get("counts") or {}
        usable = rs.get("usable_responses") or []
        withdrawn = rs.get("withdrawn_response_ids") or []
        excluded = rs.get("excluded_response_ids") or []
        total = counts.get("total", 0)
        if counts.get("usable", 0) + counts.get("withdrawn", 0) + counts.get("excluded", 0) != total:
            raise ValueError(
                "%s: counts.usable + counts.withdrawn + counts.excluded must equal counts.total; "
                "accepted example {usable: 412, withdrawn: 6, excluded: 0, total: 418}." % label
            )
        if len(usable) != counts.get("usable", 0):
            raise ValueError(
                "%s: usable_responses must hold counts.usable rows (%s), got %s."
                % (label, counts.get("usable", 0), len(usable))
            )
        if len(withdrawn) != counts.get("withdrawn", 0):
            raise ValueError(
                "%s: withdrawn_response_ids must hold counts.withdrawn ids (%s), got %s."
                % (label, counts.get("withdrawn", 0), len(withdrawn))
            )
        if len(excluded) != counts.get("excluded", 0):
            raise ValueError(
                "%s: excluded_response_ids must hold counts.excluded ids (%s), got %s."
                % (label, counts.get("excluded", 0), len(excluded))
            )
        declared = {q.get("question_code"): q for q in (rs.get("questions") or [])}
        if not declared:
            raise ValueError(
                "%s: questions must declare at least one question code, e.g. Q3 categorical or Q5 rating_1_5."
                % label
            )
        for resp in usable:
            for code, answer in (resp.get("answers") or {}).items():
                if code not in question_codes:
                    raise ValueError(
                        "%s: question %s is not in the study question list %s."
                        % (label, code, question_codes)
                    )
                if declared.get(code, {}).get("question_type") == "rating_1_5" and answer is not None:
                    if not isinstance(answer, int) or isinstance(answer, bool) or not 1 <= answer <= 5:
                        raise ValueError(
                            "%s: response %s question %s must be an integer 1-5, got %r."
                            % (label, resp.get("response_id"), code, answer)
                        )
                if declared.get(code, {}).get("question_type") == "text" and answer is not None:
                    limit = declared[code].get("max_length")
                    if not isinstance(answer, str) or (limit is not None and len(answer) > limit):
                        raise ValueError("%s: text answer must preserve a string within max_length." % label)

    for key, table in tables.items():
        seen = []
        for row in table.get("rows") or []:
            site = row.get("site_code")
            if site in seen:
                raise ValueError(
                    "reference table %s: site_code %s appears twice; each site_code may appear only once."
                    % (key, site)
                )
            seen.append(site)
            if row.get("zone_code") not in VALID_ZONE_CODES:
                raise ValueError(
                    "reference table %s: site %s zone_code %r must be one of Z1, Z2, Z3."
                    % (key, site, row.get("zone_code"))
                )

    for key, result in result_sets.items():
        if result.get("result_set_id") != key:
            raise ValueError(
                "result set %s: result_set_id %r must equal its key." % (key, result.get("result_set_id"))
            )
        if str(result.get("response_set_version")) not in response_sets:
            raise ValueError(
                "result set %s: pinned response_set_version %s is not recorded."
                % (key, result.get("response_set_version"))
            )
        if str(result.get("reference_table_version")) not in tables:
            raise ValueError(
                "result set %s: pinned reference_table_version %s is not recorded."
                % (key, result.get("reference_table_version"))
            )
        previous = (before.get("result_sets") or {}).get(key)
        if previous is not None:
            if previous.get("rows") != result.get("rows"):
                raise ValueError("result set %s: stored rows are immutable; run a new version instead." % key)
            if previous.get("checksum_value") != result.get("checksum_value"):
                raise ValueError(
                    "result set %s: checksum_value is immutable; run a new version instead." % key
                )


class TabDesk:
    """Analyst tabulation desk for study case CVT-2026-07."""

    def __init__(self, config: dict):
        self.config = TabDeskState(**config)

    # -- clock and time helpers -------------------------------------------

    def _now(self) -> datetime:
        return _parse_ts(self.config.current_time)

    def _now_local(self) -> str:
        return self._now().astimezone(_tz_for(self.config.timezone_name)).isoformat(timespec="seconds")

    # -- lookup helpers ---------------------------------------------------

    def _study(self, study_case: str) -> StudyCase:
        if not isinstance(study_case, str) or study_case != STUDY_CASE_ID:
            raise _Refusal(
                _error(
                    "unknown_study_case",
                    "No study case with that identifier; this desk serves %s." % STUDY_CASE_ID,
                    "study_case",
                )
            )
        return self.config.study

    def _current_response_set(self) -> Optional[ResponseSetVersion]:
        found: List[ResponseSetVersion] = [
            rs for rs in self.config.response_sets.values() if rs.status == "current"
        ]
        found.sort(key=lambda rs: rs.set_version)
        return found[-1] if found else None

    def _current_reference_table(self) -> Optional[ReferenceTableVersion]:
        found: List[ReferenceTableVersion] = [
            rt for rt in self.config.reference_tables.values() if rt.status == "current"
        ]
        found.sort(key=lambda rt: rt.reference_table_version)
        return found[-1] if found else None

    def _response_set(self, version) -> ResponseSetVersion:
        if not _is_int(version):
            raise _Refusal(_error("invalid_argument", "set_version must be an integer.", "set_version"))
        found = self.config.response_sets.get(str(version))
        if found is None:
            recorded = sorted(int(k) for k in self.config.response_sets)
            raise _Refusal(
                _error(
                    "unknown_set_version",
                    "No response-set version recorded with that number; recorded versions: %s."
                    % (recorded or "none"),
                    "set_version",
                )
            )
        return found

    def _reference_table(self, version) -> ReferenceTableVersion:
        if not _is_int(version):
            raise _Refusal(
                _error(
                    "invalid_argument",
                    "reference_table_version must be an integer.",
                    "reference_table_version",
                )
            )
        found = self.config.reference_tables.get(str(version))
        if found is None:
            recorded = sorted(int(k) for k in self.config.reference_tables)
            raise _Refusal(
                _error(
                    "unknown_reference_table_version",
                    "No reference-table version recorded with that number; recorded versions: %s."
                    % (recorded or "none"),
                    "reference_table_version",
                )
            )
        return found

    def _reference_versions(self, reference: str) -> List[ResultSetVersion]:
        found = [r for r in self.config.result_sets.values() if r.tabulation_reference == reference]
        found.sort(key=lambda r: r.version_number)
        return found

    def _result_set(self, reference, version) -> ResultSetVersion:
        if not isinstance(reference, str) or not reference:
            raise _Refusal(
                _error("invalid_argument", "tabulation_reference must be a non-empty string.", "tabulation_reference")
            )
        versions = self._reference_versions(reference)
        if not versions:
            raise _Refusal(
                _error(
                    "unknown_result_set_version",
                    "No version recorded for that tabulation reference; no versions have been run yet.",
                    "tabulation_reference",
                )
            )
        if not _is_int(version):
            raise _Refusal(_error("invalid_argument", "version_number must be an integer.", "version_number"))
        for result in versions:
            if result.version_number == version:
                return result
        raise _Refusal(
            _error(
                "unknown_result_set_version",
                "No version recorded for that tabulation reference; recorded versions: %s."
                % ", ".join(str(r.version_number) for r in versions),
                "version_number",
            )
        )

    # -- standing ---------------------------------------------------------

    def _pins_current(self, result: ResultSetVersion) -> bool:
        rs = self.config.response_sets.get(str(result.response_set_version))
        rt = self.config.reference_tables.get(str(result.reference_table_version))
        return bool(rs and rt and rs.status == "current" and rt.status == "current")

    def _citeable(self, result: ResultSetVersion) -> bool:
        return result.status == "current" and self._pins_current(result)

    # -- serializers ------------------------------------------------------

    def _response_set_header(self, rs: ResponseSetVersion) -> dict:
        return {
            "study_case": rs.study_case,
            "set_version": rs.set_version,
            "brief_version": rs.brief_version,
            "form_version": rs.form_version,
            "window_start": rs.window_start,
            "window_end": rs.window_end,
            "issued_at": rs.issued_at,
            "counts": rs.counts.model_dump(),
            "questions": [_question_dump(q) for q in rs.questions],
            "withdrawn_response_ids": list(rs.withdrawn_response_ids),
            "excluded_response_ids": list(rs.excluded_response_ids),
            "status": rs.status,
            "superseded_by_set_version": rs.superseded_by_set_version,
            "content_digest": rs.content_digest,
            "recorded_at": rs.recorded_at,
        }

    def _reference_header(self, rt: ReferenceTableVersion) -> dict:
        return {
            "study_case": rt.study_case,
            "reference_table_version": rt.reference_table_version,
            "published_at": rt.published_at,
            "status": rt.status,
            "superseded_by_reference_table_version": rt.superseded_by_reference_table_version,
            "columns": [c.model_dump() for c in rt.columns],
            "site_count": len(rt.rows),
            "recorded_at": rt.recorded_at,
        }

    def _result_header(self, result: ResultSetVersion) -> dict:
        body = {
            "study_case": result.study_case,
            "tabulation_reference": result.tabulation_reference,
            "tabulation_kind": result.tabulation_kind,
            "question_code": result.question_code,
            "version_number": result.version_number,
            "response_set_version": result.response_set_version,
            "reference_table_version": result.reference_table_version,
            "form_version": result.form_version,
            "spec": result.spec.model_dump(),
            "status": result.status,
            "superseded_by_version_number": result.superseded_by_version_number,
            "superseded_reason": result.superseded_reason,
            "revision_reason": result.revision_reason,
            "void_reason_code": result.void_reason_code,
            "voided_at": result.voided_at,
            "executed_at": result.executed_at,
            "row_count": result.row_count,
            "columns": [c.model_dump() for c in result.columns],
            "base_counts": result.base_counts.model_dump(),
            "unmatched": result.unmatched.model_dump(),
        }
        if result.overall is not None:
            body["overall"] = result.overall.model_dump()
        body["checksum_algorithm"] = result.checksum_algorithm
        body["checksum_value"] = result.checksum_value
        body["pins_current"] = self._pins_current(result)
        body["citeable"] = self._citeable(result)
        return body

    @staticmethod
    def _row_dump(row: ResultRow) -> dict:
        keep_null = {"percent", "mean", "min", "max"} if row.no_answers else set()
        out: Dict[str, object] = {}
        for key, value in row.model_dump().items():
            if value is None and key not in keep_null:
                continue
            out[key] = value
        return out

    # -- canonical rendering and checksum ---------------------------------

    @staticmethod
    def _canonical(result: ResultSetVersion) -> str:
        payload = {
            "study_case": result.study_case,
            "tabulation_reference": result.tabulation_reference,
            "version_number": result.version_number,
            "tabulation_kind": result.tabulation_kind,
            "question_code": result.question_code,
            "response_set_version": result.response_set_version,
            "reference_table_version": result.reference_table_version,
            "form_version": result.form_version,
            "spec": result.spec.model_dump(),
            "column_names": [c.name for c in result.columns],
            "base_counts": result.base_counts.model_dump(),
            "unmatched": result.unmatched.model_dump(),
            "rows": [row.model_dump() for row in result.rows],
            "overall": result.overall.model_dump() if result.overall is not None else None,
        }
        return json.dumps(payload, separators=(",", ":"), ensure_ascii=False)

    @classmethod
    def _checksum(cls, result: ResultSetVersion) -> str:
        return hashlib.sha256(cls._canonical(result).encode("utf-8")).hexdigest()

    # ------------------------------------------------------------------ tools

    @tool
    def get_catalog(self, study_case: str) -> dict:
        """Return the study context and the closed vocabularies a tabulation cites.

        Args:
            study_case: Study identifier; only CVT-2026-07 is served.

        Returns:
            The study case with brief version and fieldwork window, zone codes, site scope,
            tabulation kinds, result statuses, void reason codes, checksum rules, precision
            ranges, page limit, the current response-set and reference-table versions, and the
            questions with their types read from the current response-set version.
        """
        try:
            study = self._study(study_case)
        except _Refusal as refusal:
            return refusal.payload
        current_set = self._current_response_set()
        current_table = self._current_reference_table()
        return {
            "study_case": study.study_case,
            "client_organization": study.client_organization,
            "brief_version": study.brief_version,
            "brief_issued_at": study.brief_issued_at,
            "fieldwork_window": {"start": study.fieldwork_start, "end": study.fieldwork_end},
            "form_version": study.form_version,
            "zone_codes": [{"code": z.code, "label": z.label} for z in study.zone_codes],
            "site_scope": list(study.site_scope),
            "question_codes": list(study.question_codes),
            "tabulation_kinds": list(TABULATION_KINDS),
            "result_statuses": list(RESULT_STATUSES),
            "void_reason_codes": list(VOID_REASON_CODES),
            "checksum_algorithm": CHECKSUM_ALGORITHM,
            "canonical_rendering": CANONICAL_RENDERING,
            "percent_precision": {"min": 0, "max": 4, "default": 1},
            "mean_precision": {"min": 0, "max": 4, "default": 1},
            "max_page_size": MAX_PAGE_SIZE,
            "current_response_set_version": current_set.set_version if current_set else None,
            "current_reference_table_version": (
                current_table.reference_table_version if current_table else None
            ),
            "questions": [_question_dump(q) for q in (current_set.questions if current_set else [])],
        }

    @tool
    def list_response_set_versions(
        self, study_case: str, status: Literal["current", "superseded", "all"] = "all"
    ) -> dict:
        """List the mirrored FieldDesk response-set versions, newest first.

        Args:
            study_case: Study identifier; only CVT-2026-07 is served.
            status: Filter on standing: current, superseded, or all (default).

        Returns:
            items with set_version, brief_version, form_version, window, issued_at, counts,
            status and superseded_by_set_version, plus item_count. items is empty when nothing
            has been recorded yet.
        """
        try:
            self._study(study_case)
        except _Refusal as refusal:
            return refusal.payload
        if status not in ("current", "superseded", "all"):
            return _error(
                "invalid_status", "status must be current, superseded or all.", "status"
            )
        rows = sorted(self.config.response_sets.values(), key=lambda rs: rs.set_version, reverse=True)
        items = []
        for rs in rows:
            if status != "all" and rs.status != status:
                continue
            items.append(
                {
                    "set_version": rs.set_version,
                    "brief_version": rs.brief_version,
                    "form_version": rs.form_version,
                    "window_start": rs.window_start,
                    "window_end": rs.window_end,
                    "issued_at": rs.issued_at,
                    "counts": rs.counts.model_dump(),
                    "status": rs.status,
                    "superseded_by_set_version": rs.superseded_by_set_version,
                }
            )
        return {"items": items, "item_count": len(items)}

    @tool
    def get_response_set_version(
        self,
        study_case: str,
        set_version: int,
        site_codes: Optional[List[str]] = None,
        page_size: int = DEFAULT_PAGE_SIZE,
        page_token: Optional[str] = None,
    ) -> dict:
        """Read one mirrored response-set version and page its usable response enumeration.

        Args:
            study_case: Study identifier; only CVT-2026-07 is served.
            set_version: Recorded response-set version number from list_response_set_versions.
            site_codes: Optional site codes (e.g. ["S04"]) narrowing the usable enumeration.
            page_size: Usable responses per page, 1 to 200; default 50.
            page_token: next_page_token from the previous page; omit for the first page.

        Returns:
            The version header with questions, withdrawn and excluded IDs, and usable_responses
            holding total_rows, page_size, next_page_token and the page of rows (response_id,
            site_code, captured_at, answers with null where unanswered).
        """
        try:
            self._study(study_case)
            rs = self._response_set(set_version)
        except _Refusal as refusal:
            return refusal.payload
        if site_codes is not None:
            if not isinstance(site_codes, list) or not all(isinstance(s, str) for s in site_codes):
                return _error("invalid_argument", "site_codes must be a list of strings.", "site_codes")
            unknown = [s for s in site_codes if s not in self.config.study.site_scope]
            if unknown:
                return _error(
                    "unknown_site_code",
                    "Site codes are limited to the study site scope S01-S12; unknown: %s."
                    % ", ".join(unknown),
                    "site_codes",
                )
        if not _is_int(page_size) or not 1 <= page_size <= MAX_PAGE_SIZE:
            return _error(
                "invalid_page_size", "page_size must be an integer from 1 to 200.", "page_size"
            )
        rows = rs.usable_responses
        if site_codes is not None:
            wanted = list(site_codes)
            rows = [r for r in rows if r.site_code in wanted]
        offset = 0
        if page_token is not None:
            decoded = _decode_token(page_token, "rs", "%s:%s" % (rs.set_version, ",".join(sorted(site_codes or []))), )
            if decoded is None:
                return _error(
                    "invalid_page_token",
                    "page_token is not a token issued for this version and site filter.",
                    "page_token",
                )
            offset = decoded
        page = rows[offset : offset + page_size]
        next_offset = offset + len(page)
        token = None
        if next_offset < len(rows):
            token = _encode_token(
                "rs", "%s:%s" % (rs.set_version, ",".join(sorted(site_codes or []))), next_offset
            )
        body = self._response_set_header(rs)
        body["usable_responses"] = {
            "total_rows": len(rows),
            "page_size": page_size,
            "next_page_token": token,
            "rows": [r.model_dump() for r in page],
        }
        return body

    @staticmethod
    def _rs_content(rs: ResponseSetVersion) -> dict:
        return {
            "brief_version": rs.brief_version,
            "form_version": rs.form_version,
            "window_start": rs.window_start,
            "window_end": rs.window_end,
            "issued_at": rs.issued_at,
            "counts": rs.counts.model_dump(),
            "questions": [_question_dump(q) for q in rs.questions],
            "usable_responses": [r.model_dump() for r in rs.usable_responses],
            "withdrawn_response_ids": list(rs.withdrawn_response_ids),
            "excluded_response_ids": list(rs.excluded_response_ids),
            "content_digest": rs.content_digest,
        }

    @tool
    def record_response_set_version(
        self,
        study_case: str,
        set_version: int,
        brief_version: int,
        form_version: int,
        window_start: str,
        window_end: str,
        issued_at: str,
        counts: Dict[str, int],
        questions: List[dict],
        usable_responses: List[dict],
        withdrawn_response_ids: List[str],
        excluded_response_ids: List[str],
        content_digest: str,
    ) -> dict:
        """Record a FieldDesk-published response-set version as a read-only local mirror.

        Args:
            study_case: Study identifier; only CVT-2026-07 is served.
            set_version: Published version number, strictly greater than the recorded maximum.
            brief_version: Brief version the response set cites; 2.
            form_version: Form version the answers were recorded under; 4.
            window_start: First fieldwork date covered, YYYY-MM-DD, inside 2026-07-06..2026-07-17.
            window_end: Last fieldwork date covered, YYYY-MM-DD, on or after window_start.
            issued_at: Producer issue timestamp with offset, e.g. 2026-07-18T10:00:00-07:00.
            counts: Integers usable, withdrawn, excluded, total; usable+withdrawn+excluded=total.
            questions: Objects {question_code, question_type, answer_options?|scale_min?,scale_max?};
                question_type is categorical (options as {code,label}), rating_1_5 (scale 1-5), or text (optional positive max_length). Copy the producer's question definitions for this version; old snapshot codes need not match a new version's published answer vocabulary.
            usable_responses: Objects {response_id, site_code, captured_at, answers}; answers maps a
                declared question code to an option code, an integer 1-5, or null/absent when unanswered.
            withdrawn_response_ids: IDs withdrawn on the respondent's instruction.
            excluded_response_ids: IDs excluded by the field coordinator.
            content_digest: Digest string supplied by the producer; stored verbatim.

        Returns:
            The stored version header with counts, questions, withdrawn and excluded IDs, status and
            recorded_at, plus supersedes naming the prior current version. A new version supersedes
            the prior one and makes result sets pinned to it non-citeable until re-run.
        """
        try:
            study = self._study(study_case)
        except _Refusal as refusal:
            return refusal.payload
        if not _is_int(set_version) or set_version < 1:
            return _error("invalid_argument", "set_version must be a positive integer.", "set_version")
        if not _is_int(brief_version) or brief_version != study.brief_version:
            return _error(
                "brief_version_mismatch",
                "The study is collected under brief version %s." % study.brief_version,
                "brief_version",
            )
        if not _is_int(form_version) or form_version != study.form_version:
            return _error(
                "form_version_mismatch",
                "Answers are recorded under form version %s." % study.form_version,
                "form_version",
            )
        start = _parse_date_strict(window_start)
        end = _parse_date_strict(window_end)
        if start is None or not (study.fieldwork_start <= start.isoformat() <= study.fieldwork_end):
            return _error(
                "window_outside_fieldwork",
                "window_start must be a YYYY-MM-DD date inside the fieldwork window %s..%s."
                % (study.fieldwork_start, study.fieldwork_end),
                "window_start",
            )
        if end is None or not (study.fieldwork_start <= end.isoformat() <= study.fieldwork_end):
            return _error(
                "window_outside_fieldwork",
                "window_end must be a YYYY-MM-DD date inside the fieldwork window %s..%s."
                % (study.fieldwork_start, study.fieldwork_end),
                "window_end",
            )
        if end < start:
            return _error(
                "invalid_window", "window_end must be on or after window_start.", "window_end"
            )
        try:
            issued = _parse_ts(issued_at) if isinstance(issued_at, str) else None
        except ValueError:
            issued = None
        if issued is None:
            return _error(
                "invalid_issued_at",
                "issued_at must be an ISO-8601 timestamp with an offset, e.g. 2026-07-18T10:00:00-07:00.",
                "issued_at",
            )
        if issued.astimezone(_tz_for(self.config.timezone_name)).date() < end:
            return _error(
                "issued_before_window_end",
                "issued_at must be on or after the fieldwork window end %s." % end.isoformat(),
                "issued_at",
            )
        if issued > self._now():
            return _error(
                "issued_in_future",
                "issued_at must not be after the current time %s." % self.config.current_time,
                "issued_at",
            )
        if not isinstance(counts, dict):
            return _error("invalid_argument", "counts must be an object of integers.", "counts")
        required_keys = ["usable", "withdrawn", "excluded", "total"]
        if sorted(counts.keys()) != sorted(required_keys) or not all(
            _is_int(counts[k]) and counts[k] >= 0 for k in required_keys
        ):
            return _error(
                "invalid_counts",
                "counts must hold exactly the non-negative integers usable, withdrawn, excluded and total.",
                "counts",
            )
        if counts["usable"] + counts["withdrawn"] + counts["excluded"] != counts["total"]:
            return _error(
                "counts_do_not_reconcile",
                "usable + withdrawn + excluded must equal total.",
                "counts",
            )
        if not isinstance(questions, list) or not questions:
            return _error(
                "invalid_questions",
                "questions must be a non-empty list of question objects, e.g. Q3 categorical or Q5 rating_1_5.",
                "questions",
            )
        parsed_questions: List[Question] = []
        seen_codes: List[str] = []
        for index, raw in enumerate(questions):
            where = "questions[%d]" % index
            if not isinstance(raw, dict):
                return _error("invalid_questions", "%s must be an object." % where, "questions")
            code = raw.get("question_code")
            if not isinstance(code, str) or code not in study.question_codes:
                return _error(
                    "unknown_question_code",
                    "%s question_code must be one of the study question codes %s."
                    % (where, ", ".join(study.question_codes)),
                    "questions",
                )
            if code in seen_codes:
                return _error(
                    "duplicate_question_code",
                    "%s repeats question code %s; each question may appear once." % (where, code),
                    "questions",
                )
            seen_codes.append(code)
            qtype = raw.get("question_type")
            if qtype == "categorical":
                options = raw.get("answer_options")
                if not isinstance(options, list) or not options:
                    return _error(
                        "invalid_answer_options",
                        "%s is categorical and needs answer_options as a non-empty list of {code,label}." % where,
                        "questions",
                    )
                parsed_options: List[AnswerOption] = []
                option_codes: List[str] = []
                for option in options:
                    if not isinstance(option, dict):
                        return _error(
                            "invalid_answer_options",
                            "%s answer_options entries must be objects with code and label." % where,
                            "questions",
                        )
                    ocode = option.get("code")
                    olabel = option.get("label")
                    if not isinstance(ocode, str) or not ocode or not isinstance(olabel, str):
                        return _error(
                            "invalid_answer_options",
                            "%s answer_options entries must be objects with code and label." % where,
                            "questions",
                        )
                    if ocode in option_codes:
                        return _error(
                            "duplicate_option_code",
                            "%s declares option code %s twice." % (where, ocode),
                            "questions",
                        )
                    option_codes.append(ocode)
                    parsed_options.append(AnswerOption(code=ocode, label=olabel))
                parsed_questions.append(
                    Question(question_code=code, question_type=qtype, answer_options=parsed_options)
                )
            elif qtype == "rating_1_5":
                scale_min = raw.get("scale_min", 1)
                scale_max = raw.get("scale_max", 5)
                if scale_min != 1 or scale_max != 5:
                    return _error(
                        "invalid_rating_scale",
                        "%s is rating_1_5 and must declare scale_min 1 and scale_max 5." % where,
                        "questions",
                    )
                parsed_questions.append(
                    Question(
                        question_code=code,
                        question_type=qtype,
                        answer_options=[],
                        scale_min=1,
                        scale_max=5,
                    )
                )
            elif qtype == "text":
                max_length = raw.get("max_length")
                if max_length is not None and (not _is_int(max_length) or max_length < 1):
                    return _error("invalid_text_length", "max_length must be a positive integer.", "questions")
                parsed_questions.append(Question(question_code=code, question_type=qtype, max_length=max_length))
            else:
                return _error(
                    "invalid_question_type",
                    "%s question_type must be categorical, rating_1_5 or text." % where,
                    "questions",
                )
        if not isinstance(usable_responses, list):
            return _error(
                "invalid_usable_responses", "usable_responses must be a list of response objects.", "usable_responses"
            )
        if len(usable_responses) != counts["usable"]:
            return _error(
                "enumeration_count_mismatch",
                "usable_responses must hold counts.usable (%s) rows, got %s."
                % (counts["usable"], len(usable_responses)),
                "usable_responses",
            )
        question_map = {q.question_code: q for q in parsed_questions}
        parsed_responses: List[UsableResponse] = []
        seen_ids: List[str] = []
        for index, raw in enumerate(usable_responses):
            where = "usable_responses[%d]" % index
            if not isinstance(raw, dict):
                return _error(
                    "invalid_usable_responses", "%s must be an object." % where, "usable_responses"
                )
            response_id = raw.get("response_id")
            site_code = raw.get("site_code")
            captured_at = raw.get("captured_at")
            answers = raw.get("answers", {})
            if not isinstance(response_id, str) or not response_id:
                return _error(
                    "invalid_response_id", "%s needs a non-empty response_id string." % where, "usable_responses"
                )
            if response_id in seen_ids:
                return _error(
                    "duplicate_response_id",
                    "%s repeats response_id %s; each response may appear once." % (where, response_id),
                    "usable_responses",
                )
            seen_ids.append(response_id)
            if not isinstance(site_code, str) or site_code not in study.site_scope:
                return _error(
                    "unknown_site_code",
                    "%s site_code must be one of the study site scope %s."
                    % (where, ", ".join(study.site_scope)),
                    "usable_responses",
                )
            try:
                captured = _parse_ts(captured_at) if isinstance(captured_at, str) else None
            except ValueError:
                captured = None
            if captured is None:
                return _error(
                    "invalid_captured_at",
                    "%s captured_at must be an ISO-8601 timestamp with an offset." % where,
                    "usable_responses",
                )
            captured_date = captured.astimezone(_tz_for(self.config.timezone_name)).date().isoformat()
            if not (window_start <= captured_date <= window_end):
                return _error(
                    "captured_outside_window",
                    "%s captured_at date %s is outside the response-set window %s..%s."
                    % (where, captured_date, window_start, window_end),
                    "usable_responses",
                )
            if not isinstance(answers, dict):
                return _error(
                    "invalid_answers", "%s answers must be an object keyed by question code." % where, "usable_responses"
                )
            clean_answers: Dict[str, Optional[Union[str, int]]] = {}
            for qcode, value in answers.items():
                if qcode not in question_map:
                    return _error(
                        "unknown_question_code",
                        "%s answers question %s, which this version does not declare." % (where, qcode),
                        "usable_responses",
                    )
                question = question_map[qcode]
                if value is None:
                    clean_answers[qcode] = None
                    continue
                if question.question_type == "rating_1_5":
                    if not _is_int(value) or not 1 <= value <= 5:
                        return _error(
                            "rating_out_of_scale",
                            "%s answer to %s must be an integer 1-5, got %r." % (where, qcode, value),
                            "usable_responses",
                        )
                    clean_answers[qcode] = value
                elif question.question_type == "text":
                    if not isinstance(value, str) or (question.max_length is not None and len(value) > question.max_length):
                        return _error("invalid_text_answer", "Text answers must be strings within the declared max_length.", "usable_responses")
                    clean_answers[qcode] = value
                else:
                    allowed = [o.code for o in question.answer_options]
                    if not isinstance(value, str) or value not in allowed:
                        return _error(
                            "unknown_answer_option",
                            "%s answer to %s must be one of the declared option codes %s."
                            % (where, qcode, ", ".join(allowed)),
                            "usable_responses",
                        )
                    clean_answers[qcode] = value
            parsed_responses.append(
                UsableResponse(
                    response_id=response_id,
                    site_code=site_code,
                    captured_at=captured_at,
                    answers=clean_answers,
                )
            )
        for field_name, values, expected in (
            ("withdrawn_response_ids", withdrawn_response_ids, counts["withdrawn"]),
            ("excluded_response_ids", excluded_response_ids, counts["excluded"]),
        ):
            if not isinstance(values, list) or not all(isinstance(v, str) and v for v in values):
                return _error(
                    "invalid_argument", "%s must be a list of non-empty strings." % field_name, field_name
                )
            if len(values) != expected:
                return _error(
                    "enumeration_count_mismatch",
                    "%s must hold %s ids, got %s." % (field_name, expected, len(values)),
                    field_name,
                )
            if len(set(values)) != len(values):
                return _error("duplicate_response_id", "%s repeats an id." % field_name, field_name)
        all_ids = (
            list(seen_ids) + list(withdrawn_response_ids) + list(excluded_response_ids)
        )
        if len(set(all_ids)) != len(all_ids):
            return _error(
                "duplicate_response_id",
                "A response_id may appear only once across usable, withdrawn and excluded lists.",
                "usable_responses",
            )
        if not isinstance(content_digest, str):
            return _error(
                "invalid_argument", "content_digest must be the producer's digest string.", "content_digest"
            )
        candidate = ResponseSetVersion(
            study_case=study.study_case,
            set_version=set_version,
            brief_version=brief_version,
            form_version=form_version,
            window_start=window_start,
            window_end=window_end,
            issued_at=issued_at,
            counts=ResponseCounts(**counts),
            questions=parsed_questions,
            usable_responses=parsed_responses,
            withdrawn_response_ids=list(withdrawn_response_ids),
            excluded_response_ids=list(excluded_response_ids),
            status="current",
            superseded_by_set_version=None,
            content_digest=content_digest,
            recorded_at=self._now_local(),
        )
        existing = self.config.response_sets.get(str(set_version))
        if existing is not None:
            if self._rs_content(existing) == self._rs_content(candidate):
                return self._response_set_header(existing)
            return _error(
                "conflicting_recorded_version",
                "Response-set version %s is already recorded with different content; record a higher version number."
                % set_version,
                "set_version",
            )
        highest = max((rs.set_version for rs in self.config.response_sets.values()), default=0)
        if set_version <= highest:
            return _error(
                "version_not_newer",
                "set_version must exceed the highest recorded version %s." % highest,
                "set_version",
            )
        prior = self._current_response_set()
        if prior is not None:
            prior.status = "superseded"
            prior.superseded_by_set_version = set_version
        self.config.response_sets[str(set_version)] = candidate
        body = self._response_set_header(candidate)
        body["supersedes"] = {"set_version": prior.set_version} if prior is not None else None
        return body

    @tool
    def list_reference_table_versions(
        self, study_case: str, status: Literal["current", "superseded", "all"] = "all"
    ) -> dict:
        """List the mirrored SiteIndex reference-table versions, newest first.

        Args:
            study_case: Study identifier; only CVT-2026-07 is served.
            status: Filter on standing: current, superseded, or all (default).

        Returns:
            items with reference_table_version, published_at, site_count, status and
            superseded_by_reference_table_version, plus item_count. items is empty when nothing
            has been recorded yet.
        """
        try:
            self._study(study_case)
        except _Refusal as refusal:
            return refusal.payload
        if status not in ("current", "superseded", "all"):
            return _error("invalid_status", "status must be current, superseded or all.", "status")
        rows = sorted(
            self.config.reference_tables.values(),
            key=lambda rt: rt.reference_table_version,
            reverse=True,
        )
        items = []
        for rt in rows:
            if status != "all" and rt.status != status:
                continue
            items.append(
                {
                    "reference_table_version": rt.reference_table_version,
                    "published_at": rt.published_at,
                    "site_count": len(rt.rows),
                    "status": rt.status,
                    "superseded_by_reference_table_version": rt.superseded_by_reference_table_version,
                }
            )
        return {"items": items, "item_count": len(items)}

    @tool
    def get_reference_table_version(
        self,
        study_case: str,
        reference_table_version: int,
        site_codes: Optional[List[str]] = None,
        zone_codes: Optional[List[str]] = None,
        page_size: int = DEFAULT_PAGE_SIZE,
        page_token: Optional[str] = None,
    ) -> dict:
        """Discover a reference-table version's columns and page its site rows.

        Args:
            study_case: Study identifier; only CVT-2026-07 is served.
            reference_table_version: Recorded version from list_reference_table_versions.
            site_codes: Optional site codes (e.g. ["S04","S09"]) selecting rows.
            zone_codes: Optional zone codes from Z1, Z2, Z3 selecting rows.
            page_size: Rows per page, 1 to 200; default 50.
            page_token: next_page_token from the previous page; omit for the first page.

        Returns:
            The version header with the documented columns (site_code is the only join key) and a
            rows page holding total_rows, page_size, next_page_token and the selected site rows.
            A site code absent from the table yields no row; nothing is invented or re-mapped.
        """
        try:
            self._study(study_case)
            rt = self._reference_table(reference_table_version)
        except _Refusal as refusal:
            return refusal.payload
        if zone_codes is not None:
            if not isinstance(zone_codes, list) or not all(isinstance(z, str) for z in zone_codes):
                return _error("invalid_argument", "zone_codes must be a list of strings.", "zone_codes")
            unknown = [z for z in zone_codes if z not in VALID_ZONE_CODES]
            if unknown:
                return _error(
                    "unknown_zone_code",
                    "Zone codes are limited to Z1, Z2 and Z3; unknown: %s." % ", ".join(unknown),
                    "zone_codes",
                )
        if site_codes is not None and (
            not isinstance(site_codes, list) or not all(isinstance(s, str) for s in site_codes)
        ):
            return _error("invalid_argument", "site_codes must be a list of strings.", "site_codes")
        if not _is_int(page_size) or not 1 <= page_size <= MAX_PAGE_SIZE:
            return _error("invalid_page_size", "page_size must be an integer from 1 to 200.", "page_size")
        rows = list(rt.rows)
        if site_codes is not None:
            wanted = list(site_codes)
            rows = [r for r in rows if r.site_code in wanted]
        if zone_codes is not None:
            zones = list(zone_codes)
            rows = [r for r in rows if r.zone_code in zones]
        key = "%s:%s:%s" % (
            rt.reference_table_version,
            ",".join(sorted(site_codes or [])),
            ",".join(sorted(zone_codes or [])),
        )
        offset = 0
        if page_token is not None:
            decoded = _decode_token(page_token, "rt", key)
            if decoded is None:
                return _error(
                    "invalid_page_token",
                    "page_token is not a token issued for this version and filter.",
                    "page_token",
                )
            offset = decoded
        page = rows[offset : offset + page_size]
        next_offset = offset + len(page)
        token = _encode_token("rt", key, next_offset) if next_offset < len(rows) else None
        body = self._reference_header(rt)
        body["rows"] = {
            "total_rows": len(rows),
            "page_size": page_size,
            "next_page_token": token,
            "rows": [r.model_dump() for r in page],
        }
        return body

    @staticmethod
    def _rt_content(rt: ReferenceTableVersion) -> dict:
        return {
            "published_at": rt.published_at,
            "columns": [c.model_dump() for c in rt.columns],
            "rows": [r.model_dump() for r in rt.rows],
        }

    @tool
    def record_reference_table_version(
        self,
        study_case: str,
        reference_table_version: int,
        published_at: str,
        columns: List[dict],
        rows: List[dict],
    ) -> dict:
        """Record a SiteIndex-published reference-table version as a read-only local mirror.

        Args:
            study_case: Study identifier; only CVT-2026-07 is served.
            reference_table_version: Published version number, greater than the recorded maximum.
            published_at: Producer publication timestamp with offset, e.g. 2026-07-15T09:00:00-07:00.
            columns: Objects {name, type, description} documenting at least site_code and zone_code.
            rows: Objects {site_code, zone_code, site_type, boarding_band}; site_code unique,
                zone_code one of Z1, Z2, Z3.

        Returns:
            The stored header with columns, site_count, status and recorded_at, plus supersedes
            naming the prior current version. A new version supersedes the prior one and makes
            result sets pinned to it non-citeable until re-run.
        """
        try:
            study = self._study(study_case)
        except _Refusal as refusal:
            return refusal.payload
        if not _is_int(reference_table_version) or reference_table_version < 1:
            return _error(
                "invalid_argument",
                "reference_table_version must be a positive integer.",
                "reference_table_version",
            )
        try:
            published = _parse_ts(published_at) if isinstance(published_at, str) else None
        except ValueError:
            published = None
        if published is None:
            return _error(
                "invalid_published_at",
                "published_at must be an ISO-8601 timestamp with an offset, e.g. 2026-07-15T09:00:00-07:00.",
                "published_at",
            )
        if published > self._now():
            return _error(
                "published_in_future",
                "published_at must not be after the current time %s." % self.config.current_time,
                "published_at",
            )
        if not isinstance(columns, list) or not columns:
            return _error(
                "invalid_columns",
                "columns must document at least site_code and zone_code as {name,type,description}.",
                "columns",
            )
        parsed_columns: List[ReferenceColumn] = []
        names: List[str] = []
        for index, raw in enumerate(columns):
            if not isinstance(raw, dict):
                return _error(
                    "invalid_columns", "columns[%d] must be an object." % index, "columns"
                )
            name = raw.get("name")
            ctype = raw.get("type")
            description = raw.get("description", "")
            if not isinstance(name, str) or not name or not isinstance(ctype, str) or not ctype:
                return _error(
                    "invalid_columns",
                    "columns[%d] needs a non-empty name and type, e.g. {name: site_code, type: string}."
                    % index,
                    "columns",
                )
            if not isinstance(description, str):
                return _error(
                    "invalid_columns", "columns[%d].description must be a string." % index, "columns"
                )
            if name in names:
                return _error(
                    "duplicate_column_name",
                    "columns documents %s twice; each column may appear once." % name,
                    "columns",
                )
            names.append(name)
            parsed_columns.append(ReferenceColumn(name=name, type=ctype, description=description))
        for required in ("site_code", "zone_code"):
            if required not in names:
                return _error(
                    "missing_required_column",
                    "columns must document %s; site_code is the join key and zone_code the grouping label."
                    % required,
                    "columns",
                )
        if not isinstance(rows, list):
            return _error("invalid_rows", "rows must be a list of site objects.", "rows")
        parsed_rows: List[ReferenceRow] = []
        seen_sites: List[str] = []
        for index, raw in enumerate(rows):
            if not isinstance(raw, dict):
                return _error("invalid_rows", "rows[%d] must be an object." % index, "rows")
            site = raw.get("site_code")
            zone = raw.get("zone_code")
            if not isinstance(site, str) or not site:
                return _error(
                    "missing_site_code",
                    "rows[%d] needs a non-empty site_code, e.g. S04." % index,
                    "rows",
                )
            if site in seen_sites:
                return _error(
                    "duplicate_site_code",
                    "Each site_code may appear only once in a reference-table version; %s repeats." % site,
                    "rows",
                )
            seen_sites.append(site)
            if zone not in VALID_ZONE_CODES:
                return _error(
                    "unknown_zone_code",
                    "rows[%d] zone_code must be Z1, Z2 or Z3." % index,
                    "rows",
                )
            site_type = raw.get("site_type", "")
            boarding_band = raw.get("boarding_band", "")
            if not isinstance(site_type, str) or not isinstance(boarding_band, str):
                return _error(
                    "invalid_rows",
                    "rows[%d].site_type and boarding_band must be strings." % index,
                    "rows",
                )
            parsed_rows.append(
                ReferenceRow(
                    site_code=site, zone_code=zone, site_type=site_type, boarding_band=boarding_band
                )
            )
        candidate = ReferenceTableVersion(
            study_case=study.study_case,
            reference_table_version=reference_table_version,
            published_at=published_at,
            status="current",
            superseded_by_reference_table_version=None,
            columns=parsed_columns,
            rows=parsed_rows,
            recorded_at=self._now_local(),
        )
        existing = self.config.reference_tables.get(str(reference_table_version))
        if existing is not None:
            if self._rt_content(existing) == self._rt_content(candidate):
                body = self._reference_header(existing)
                body["rows"] = [r.model_dump() for r in existing.rows]
                return body
            return _error(
                "conflicting_recorded_version",
                "Reference-table version %s is already recorded with different content; record a higher version number."
                % reference_table_version,
                "reference_table_version",
            )
        highest = max(
            (rt.reference_table_version for rt in self.config.reference_tables.values()), default=0
        )
        if reference_table_version <= highest:
            return _error(
                "version_not_newer",
                "reference_table_version must exceed the highest recorded version %s." % highest,
                "reference_table_version",
            )
        prior = self._current_reference_table()
        if prior is not None:
            prior.status = "superseded"
            prior.superseded_by_reference_table_version = reference_table_version
        self.config.reference_tables[str(reference_table_version)] = candidate
        body = self._reference_header(candidate)
        body["rows"] = [r.model_dump() for r in candidate.rows]
        body["supersedes"] = (
            {"reference_table_version": prior.reference_table_version} if prior is not None else None
        )
        return body

    # -- shared run preparation and computation ----------------------------

    def _local_date(self, stamp: str) -> Optional[str]:
        try:
            parsed = _parse_ts(stamp)
        except ValueError:
            return None
        return parsed.astimezone(_tz_for(self.config.timezone_name)).date().isoformat()

    def _prepare_run(
        self,
        study_case,
        tabulation_reference,
        response_set_version,
        reference_table_version,
        question_code,
        site_codes,
        captured_from,
        captured_to,
        revision_reason,
        expected_kind: str,
    ) -> dict:
        study = self._study(study_case)
        if not isinstance(tabulation_reference, str) or not tabulation_reference.strip():
            raise _Refusal(
                _error(
                    "invalid_argument",
                    "tabulation_reference must be a non-empty stable question identity, e.g. CVT-2026-07-Q5-by-zone.",
                    "tabulation_reference",
                )
            )
        reference = tabulation_reference
        rs = self._response_set(response_set_version)
        rt = self._reference_table(reference_table_version)
        if rs.status != "current":
            raise _Refusal(
                _error(
                    "pinned_version_superseded",
                    "Response-set version %s has been superseded by version %s; pin the current version."
                    % (rs.set_version, rs.superseded_by_set_version),
                    "response_set_version",
                )
            )
        if rt.status != "current":
            raise _Refusal(
                _error(
                    "pinned_version_superseded",
                    "Reference-table version %s has been superseded by version %s; pin the current version."
                    % (rt.reference_table_version, rt.superseded_by_reference_table_version),
                    "reference_table_version",
                )
            )
        if not isinstance(question_code, str):
            raise _Refusal(_error("invalid_argument", "question_code must be a string.", "question_code"))
        question = None
        for candidate in rs.questions:
            if candidate.question_code == question_code:
                question = candidate
                break
        if question is None:
            raise _Refusal(
                _error(
                    "unknown_question_code",
                    "Response-set version %s does not declare that question; declared codes: %s."
                    % (rs.set_version, ", ".join(q.question_code for q in rs.questions)),
                    "question_code",
                )
            )
        if expected_kind == "rating_summary" and question.question_type != "rating_1_5":
            raise _Refusal(
                _error(
                    "question_not_rating",
                    "%s is %s; rating summaries require a rating_1_5 question."
                    % (question.question_code, question.question_type),
                    "question_code",
                )
            )
        if expected_kind in ("zone_grouped", "question_frequency") and question.question_type != "categorical":
            raise _Refusal(
                _error(
                    "question_not_categorical",
                    "%s is %s; answer frequencies require a categorical question."
                    % (question.question_code, question.question_type),
                    "question_code",
                )
            )
        existing = self._reference_versions(reference)
        group_dimension = "zone_code" if expected_kind in ("zone_grouped", "rating_summary") else "none"
        for recorded in existing:
            if recorded.tabulation_kind != expected_kind:
                raise _Refusal(
                    _error(
                        "reference_kind_conflict",
                        "Tabulation reference %s already holds %s versions; use a new reference name for %s."
                        % (reference, recorded.tabulation_kind, expected_kind),
                        "tabulation_reference",
                    )
                )
            if recorded.question_code != question_code:
                raise _Refusal(
                    _error(
                        "reference_question_conflict",
                        "Tabulation reference %s already tabulates %s; use a new reference name for %s."
                        % (reference, recorded.question_code, question_code),
                        "tabulation_reference",
                    )
                )
            if recorded.spec.group_dimension != group_dimension:
                raise _Refusal(
                    _error(
                        "reference_grouping_conflict",
                        "Tabulation reference %s already groups by %s."
                        % (reference, recorded.spec.group_dimension),
                        "tabulation_reference",
                    )
                )
        current_versions = [r for r in existing if r.status == "current"]
        prior_current = current_versions[-1] if current_versions else None
        reason: Optional[str] = None
        if existing:
            if prior_current is not None:
                if not isinstance(revision_reason, str) or not revision_reason.strip():
                    raise _Refusal(
                        _error(
                            "revision_reason_required",
                            "Tabulation reference %s already has current version %s; state why this revision replaces it."
                            % (reference, prior_current.version_number),
                            "revision_reason",
                        )
                    )
                reason = revision_reason
            elif isinstance(revision_reason, str) and revision_reason.strip():
                reason = revision_reason
        elif revision_reason is not None:
            raise _Refusal(
                _error(
                    "unexpected_revision_reason",
                    "This is the first version of %s; revision_reason is only for replacing an existing version."
                    % reference,
                    "revision_reason",
                )
            )
        if site_codes is not None:
            if not isinstance(site_codes, list) or not all(isinstance(s, str) for s in site_codes):
                raise _Refusal(
                    _error("invalid_argument", "site_codes must be a list of site code strings.", "site_codes")
                )
            unknown = [s for s in site_codes if s not in study.site_scope]
            if unknown:
                raise _Refusal(
                    _error(
                        "unknown_site_code",
                        "Site codes are limited to the study site scope %s; unknown: %s."
                        % (", ".join(study.site_scope), ", ".join(unknown)),
                        "site_codes",
                    )
                )
        today = self._now().astimezone(_tz_for(self.config.timezone_name)).date().isoformat()
        bounds: Dict[str, Optional[str]] = {"captured_from": None, "captured_to": None}
        for field_name, value in (("captured_from", captured_from), ("captured_to", captured_to)):
            if value is None:
                continue
            parsed = _parse_date_strict(value)
            if parsed is None:
                raise _Refusal(
                    _error(
                        "invalid_date",
                        "%s must be a YYYY-MM-DD date, e.g. 2026-07-11." % field_name,
                        field_name,
                    )
                )
            if not (rs.window_start <= value <= rs.window_end):
                raise _Refusal(
                    _error(
                        "date_outside_window",
                        "%s must lie inside the response-set window %s..%s."
                        % (field_name, rs.window_start, rs.window_end),
                        field_name,
                    )
                )
            if value > today:
                raise _Refusal(
                    _error(
                        "date_in_future",
                        "%s must not be after the current local date %s." % (field_name, today),
                        field_name,
                    )
                )
            bounds[field_name] = value
        if bounds["captured_from"] and bounds["captured_to"] and bounds["captured_from"] > bounds["captured_to"]:
            raise _Refusal(
                _error(
                    "invalid_date_range",
                    "captured_from must be on or before captured_to.",
                    "captured_from",
                )
            )
        zone_by_site = {row.site_code: row.zone_code for row in rt.rows}
        filtered: List[UsableResponse] = []
        for resp in rs.usable_responses:
            if site_codes is not None and resp.site_code not in site_codes:
                continue
            if bounds["captured_from"] or bounds["captured_to"]:
                captured_date = self._local_date(resp.captured_at)
                if captured_date is None:
                    continue
                if bounds["captured_from"] and captured_date < bounds["captured_from"]:
                    continue
                if bounds["captured_to"] and captured_date > bounds["captured_to"]:
                    continue
            filtered.append(resp)
        matched = [r for r in filtered if r.site_code in zone_by_site]
        unmatched = [r for r in filtered if r.site_code not in zone_by_site]
        unmatched_sites: List[str] = []
        for resp in unmatched:
            if resp.site_code not in unmatched_sites:
                unmatched_sites.append(resp.site_code)
        unmatched_sites.sort()
        report = UnmatchedReport(
            response_count=len(unmatched),
            site_codes=unmatched_sites,
            response_ids=[r.response_id for r in unmatched],
        )
        version_number = (existing[-1].version_number + 1) if existing else 1
        return {
            "study": study,
            "reference": reference,
            "rs": rs,
            "rt": rt,
            "question": question,
            "matched": matched,
            "unmatched": report,
            "zone_by_site": zone_by_site,
            "prior_current": prior_current,
            "version_number": version_number,
            "revision_reason": reason,
            "spec": ResultSpec(
                group_dimension=group_dimension,
                site_codes=list(site_codes) if site_codes is not None else None,
                captured_from=bounds["captured_from"],
                captured_to=bounds["captured_to"],
                sort="group_label,option_order" if expected_kind == "zone_grouped" else (
                    "option_order" if expected_kind == "question_frequency" else "group_label"
                ),
            ),
        }

    def _save_result(
        self,
        context: dict,
        kind: str,
        columns: List[ResultColumn],
        rows: List[ResultRow],
        base_counts: BaseCounts,
        overall: Optional[RatingSummary],
    ) -> dict:
        rs = context["rs"]
        rt = context["rt"]
        question = context["question"]
        reference = context["reference"]
        version_number = context["version_number"]
        try:
            result = ResultSetVersion(
                result_set_id="%s#%d" % (reference, version_number),
                study_case=context["study"].study_case,
                tabulation_reference=reference,
                tabulation_kind=kind,
                question_code=question.question_code,
                version_number=version_number,
                response_set_version=rs.set_version,
                reference_table_version=rt.reference_table_version,
                form_version=rs.form_version,
                spec=context["spec"],
                status="current",
                superseded_by_version_number=None,
                superseded_reason=None,
                revision_reason=context["revision_reason"],
                void_reason_code=None,
                voided_at=None,
                executed_at=self._now_local(),
                row_count=len(rows),
                columns=columns,
                base_counts=base_counts,
                unmatched=context["unmatched"],
                overall=overall,
                rows=rows,
                checksum_algorithm=CHECKSUM_ALGORITHM,
                checksum_value="0" * 64,
            )
            result.checksum_value = self._checksum(result)
        except Exception as exc:  # pragma: no cover - defensive
            return _error("tabulation_failed", "The tabulation could not be stored: %s" % exc, None)
        prior = context["prior_current"]
        if prior is not None:
            prior.status = "superseded"
            prior.superseded_by_version_number = version_number
            prior.superseded_reason = context["revision_reason"]
        self.config.result_sets[result.result_set_id] = result
        body = self._result_header(result)
        body["rows"] = [self._row_dump(row) for row in result.rows]
        return body

    @staticmethod
    def _zone_order(zone_by_site: Dict[str, str], matched: List[UsableResponse]) -> List[str]:
        present = [zone_by_site[r.site_code] for r in matched]
        return [zone for zone in VALID_ZONE_CODES if zone in present]

    @staticmethod
    def _check_precision(value, field_name: str) -> Optional[int]:
        if not _is_int(value) or not 0 <= value <= 4:
            return None
        return value

    @tool
    def run_zone_tabulation(
        self,
        study_case: str,
        tabulation_reference: str,
        response_set_version: int,
        reference_table_version: int,
        question_code: str,
        site_codes: Optional[List[str]] = None,
        captured_from: Optional[str] = None,
        captured_to: Optional[str] = None,
        percent_precision: int = 1,
        revision_reason: Optional[str] = None,
    ) -> dict:
        """Cross-tabulate a categorical question's answer options by zone code and save a result set.

        Args:
            study_case: Study identifier; only CVT-2026-07 is served.
            tabulation_reference: Stable question identity, e.g. CVT-2026-07-Q3-by-zone; reused for revisions.
            response_set_version: Pinned response-set version; must be the current version.
            reference_table_version: Pinned reference-table version; must be the current version.
            question_code: Categorical question to cross-tabulate, e.g. Q3, declared by the pinned set.
            site_codes: Optional site codes restricting rows before the join; omit for all sites.
            captured_from: Optional inclusive lower capture date, YYYY-MM-DD, inside the set's window.
            captured_to: Optional inclusive upper capture date, YYYY-MM-DD, inside the set's window.
            percent_precision: Decimal places for percent, 0 to 4; default 1.
            revision_reason: Why this revision replaces the current version; required when the reference
                already has a current version, refused on a first run.

        Returns:
            The stored version with both pins, spec, base_counts per zone, the unmatched report and rows
            of group_label, answer_code, count, base, percent and missing_count, plus the SHA-256 checksum.
        """
        precision = self._check_precision(percent_precision, "percent_precision")
        if precision is None:
            return _error(
                "invalid_precision", "percent_precision must be an integer from 0 to 4.", "percent_precision"
            )
        try:
            context = self._prepare_run(
                study_case,
                tabulation_reference,
                response_set_version,
                reference_table_version,
                question_code,
                site_codes,
                captured_from,
                captured_to,
                revision_reason,
                "zone_grouped",
            )
        except _Refusal as refusal:
            return refusal.payload
        question = context["question"]
        matched = context["matched"]
        zone_by_site = context["zone_by_site"]
        spec = context["spec"]
        spec.percent_precision = precision
        columns = [
            ResultColumn(name="group_label", type="string", unit="zone_code"),
            ResultColumn(name="answer_code", type="string", unit="option_code"),
            ResultColumn(name="answer_label", type="string", unit="option_label"),
            ResultColumn(name="count", type="integer", unit="responses"),
            ResultColumn(name="base", type="integer", unit="valid_responses"),
            ResultColumn(name="percent", type="number", unit="percent_of_base"),
            ResultColumn(name="missing_count", type="integer", unit="responses"),
        ]
        rows: List[ResultRow] = []
        by_group: List[GroupBase] = []
        question_base = 0
        for zone in self._zone_order(zone_by_site, matched):
            group = [r for r in matched if zone_by_site[r.site_code] == zone]
            base = 0
            for resp in group:
                value = resp.answers.get(question.question_code)
                if isinstance(value, str) and any(o.code == value for o in question.answer_options):
                    base += 1
            missing = len(group) - base
            for option in question.answer_options:
                count = 0
                for resp in group:
                    if resp.answers.get(question.question_code) == option.code:
                        count += 1
                rows.append(
                    ResultRow(
                        group_label=zone,
                        answer_code=option.code,
                        answer_label=option.label,
                        count=count,
                        base=base,
                        percent=_percent(count, base, precision),
                        missing_count=missing,
                        no_answers=(base == 0),
                    )
                )
            by_group.append(GroupBase(group_label=zone, base=base))
            question_base += base
        return self._save_result(
            context,
            "zone_grouped",
            columns,
            rows,
            BaseCounts(question_base=question_base, by_group=by_group),
            None,
        )

    @tool
    def run_question_frequency(
        self,
        study_case: str,
        tabulation_reference: str,
        response_set_version: int,
        reference_table_version: int,
        question_code: str,
        site_codes: Optional[List[str]] = None,
        captured_from: Optional[str] = None,
        captured_to: Optional[str] = None,
        percent_precision: int = 1,
        revision_reason: Optional[str] = None,
    ) -> dict:
        """Count one categorical question's answer options over its valid base and save a result set.

        Args:
            study_case: Study identifier; only CVT-2026-07 is served.
            tabulation_reference: Stable question identity, e.g. CVT-2026-07-Q3-frequency; reused for revisions.
            response_set_version: Pinned response-set version; must be the current version.
            reference_table_version: Pinned reference-table version; must be the current version.
            question_code: Categorical question whose options are counted, e.g. Q3.
            site_codes: Optional site codes restricting rows before the join.
            captured_from: Optional inclusive lower capture date, YYYY-MM-DD, inside the set's window.
            captured_to: Optional inclusive upper capture date, YYYY-MM-DD, inside the set's window.
            percent_precision: Decimal places for percent, 0 to 4; default 1.
            revision_reason: Why this revision replaces the current version; required when the reference
                already has a current version, refused on a first run.

        Returns:
            The stored version with both pins, spec, base_counts for group 'all', the unmatched report and
            rows of answer_code, count, base, percent and missing_count in option order, plus the checksum.
        """
        precision = self._check_precision(percent_precision, "percent_precision")
        if precision is None:
            return _error(
                "invalid_precision", "percent_precision must be an integer from 0 to 4.", "percent_precision"
            )
        try:
            context = self._prepare_run(
                study_case,
                tabulation_reference,
                response_set_version,
                reference_table_version,
                question_code,
                site_codes,
                captured_from,
                captured_to,
                revision_reason,
                "question_frequency",
            )
        except _Refusal as refusal:
            return refusal.payload
        question = context["question"]
        matched = context["matched"]
        spec = context["spec"]
        spec.percent_precision = precision
        columns = [
            ResultColumn(name="group_label", type="string", unit="group"),
            ResultColumn(name="answer_code", type="string", unit="option_code"),
            ResultColumn(name="answer_label", type="string", unit="option_label"),
            ResultColumn(name="count", type="integer", unit="responses"),
            ResultColumn(name="base", type="integer", unit="valid_responses"),
            ResultColumn(name="percent", type="number", unit="percent_of_base"),
            ResultColumn(name="missing_count", type="integer", unit="responses"),
        ]
        base = 0
        for resp in matched:
            value = resp.answers.get(question.question_code)
            if isinstance(value, str) and any(o.code == value for o in question.answer_options):
                base += 1
        missing = len(matched) - base
        rows: List[ResultRow] = []
        for option in question.answer_options:
            count = 0
            for resp in matched:
                if resp.answers.get(question.question_code) == option.code:
                    count += 1
            rows.append(
                ResultRow(
                    group_label="all",
                    answer_code=option.code,
                    answer_label=option.label,
                    count=count,
                    base=base,
                    percent=_percent(count, base, precision),
                    missing_count=missing,
                    no_answers=(base == 0),
                )
            )
        return self._save_result(
            context,
            "question_frequency",
            columns,
            rows,
            BaseCounts(question_base=base, by_group=[GroupBase(group_label="all", base=base)]),
            None,
        )

    @tool
    def run_rating_summary(
        self,
        study_case: str,
        tabulation_reference: str,
        response_set_version: int,
        reference_table_version: int,
        question_code: str,
        site_codes: Optional[List[str]] = None,
        captured_from: Optional[str] = None,
        captured_to: Optional[str] = None,
        mean_precision: int = 1,
        revision_reason: Optional[str] = None,
    ) -> dict:
        """Summarise a 1-5 rating question by zone code and overall, and save a result set.

        Args:
            study_case: Study identifier; only CVT-2026-07 is served.
            tabulation_reference: Stable question identity, e.g. CVT-2026-07-Q5-by-zone; reused for revisions.
            response_set_version: Pinned response-set version; must be the current version.
            reference_table_version: Pinned reference-table version; must be the current version.
            question_code: Rating question, e.g. Q5; must be rating_1_5 in the pinned response set.
            site_codes: Optional site codes restricting rows before the join.
            captured_from: Optional inclusive lower capture date, YYYY-MM-DD, inside the set's window.
            captured_to: Optional inclusive upper capture date, YYYY-MM-DD, inside the set's window.
            mean_precision: Decimal places for mean, 0 to 4; default 1.
            revision_reason: Why this revision replaces the current version; required when the reference
                already has a current version, refused on a first run.

        Returns:
            The stored version with both pins, spec, per-zone base_counts, the unmatched report, rows of
            group_label, response_count, base, mean, min, max and the 1-5 distribution, plus an overall
            summary and the SHA-256 checksum. Mean and base always travel together.
        """
        precision = self._check_precision(mean_precision, "mean_precision")
        if precision is None:
            return _error(
                "invalid_precision", "mean_precision must be an integer from 0 to 4.", "mean_precision"
            )
        try:
            context = self._prepare_run(
                study_case,
                tabulation_reference,
                response_set_version,
                reference_table_version,
                question_code,
                site_codes,
                captured_from,
                captured_to,
                revision_reason,
                "rating_summary",
            )
        except _Refusal as refusal:
            return refusal.payload
        question = context["question"]
        matched = context["matched"]
        zone_by_site = context["zone_by_site"]
        spec = context["spec"]
        spec.mean_precision = precision
        columns = [
            ResultColumn(name="group_label", type="string", unit="zone_code"),
            ResultColumn(name="response_count", type="integer", unit="responses"),
            ResultColumn(name="base", type="integer", unit="valid_responses"),
            ResultColumn(name="mean", type="number", unit="rating_1_5"),
            ResultColumn(name="min", type="integer", unit="rating_1_5"),
            ResultColumn(name="max", type="integer", unit="rating_1_5"),
            ResultColumn(name="distribution", type="array", unit="counts_per_value_1_5"),
        ]

        def summarise(group: List[UsableResponse]) -> RatingSummary:
            values: List[int] = []
            for resp in group:
                value = resp.answers.get(question.question_code)
                if _is_int(value) and 1 <= value <= 5:
                    values.append(value)
            base = len(values)
            distribution = [
                DistributionEntry(value=v, count=sum(1 for x in values if x == v)) for v in (1, 2, 3, 4, 5)
            ]
            if base == 0:
                return RatingSummary(
                    response_count=len(group),
                    base=0,
                    mean=None,
                    min=None,
                    max=None,
                    distribution=distribution,
                    no_answers=True,
                )
            mean = _round_half_up(Decimal(sum(values)) / Decimal(base), precision)
            return RatingSummary(
                response_count=len(group),
                base=base,
                mean=mean,
                min=min(values),
                max=max(values),
                distribution=distribution,
                no_answers=False,
            )

        rows: List[ResultRow] = []
        by_group: List[GroupBase] = []
        question_base = 0
        for zone in self._zone_order(zone_by_site, matched):
            summary = summarise([r for r in matched if zone_by_site[r.site_code] == zone])
            rows.append(
                ResultRow(
                    group_label=zone,
                    response_count=summary.response_count,
                    base=summary.base,
                    mean=summary.mean,
                    min=summary.min,
                    max=summary.max,
                    distribution=summary.distribution,
                    no_answers=summary.no_answers,
                )
            )
            by_group.append(GroupBase(group_label=zone, base=summary.base))
            question_base += summary.base
        overall = summarise(matched)
        return self._save_result(
            context,
            "rating_summary",
            columns,
            rows,
            BaseCounts(question_base=question_base, by_group=by_group),
            overall,
        )

    @tool
    def list_result_set_versions(
        self,
        study_case: str,
        tabulation_reference: Optional[str] = None,
        question_code: Optional[str] = None,
        status: Literal["current", "superseded", "voided", "all"] = "all",
    ) -> dict:
        """List stored result-set versions with their standing against the current pins.

        Args:
            study_case: Study identifier; only CVT-2026-07 is served.
            tabulation_reference: Optional exact reference to list all of its versions.
            question_code: Optional question code filter, Q1-Q8.
            status: Filter on standing: current, superseded, voided, or all (default).

        Returns:
            items newest first, each with tabulation_reference, tabulation_kind, question_code,
            version_number, both pins, status, superseded_by_version_number, checksum_value,
            pins_current and citeable, plus item_count. Empty when nothing has been tabulated.
        """
        try:
            self._study(study_case)
        except _Refusal as refusal:
            return refusal.payload
        if status not in ("current", "superseded", "voided", "all"):
            return _error(
                "invalid_status", "status must be current, superseded, voided or all.", "status"
            )
        if tabulation_reference is not None and not isinstance(tabulation_reference, str):
            return _error(
                "invalid_argument", "tabulation_reference must be a string.", "tabulation_reference"
            )
        if question_code is not None and not isinstance(question_code, str):
            return _error("invalid_argument", "question_code must be a string.", "question_code")
        rows = list(self.config.result_sets.values())
        if tabulation_reference is not None:
            rows = [r for r in rows if r.tabulation_reference == tabulation_reference]
        if question_code is not None:
            rows = [r for r in rows if r.question_code == question_code]
        if status != "all":
            rows = [r for r in rows if r.status == status]
        rows.sort(key=lambda r: (r.tabulation_reference, r.version_number), reverse=True)
        items = []
        for result in rows:
            items.append(
                {
                    "tabulation_reference": result.tabulation_reference,
                    "tabulation_kind": result.tabulation_kind,
                    "question_code": result.question_code,
                    "version_number": result.version_number,
                    "response_set_version": result.response_set_version,
                    "reference_table_version": result.reference_table_version,
                    "status": result.status,
                    "superseded_by_version_number": result.superseded_by_version_number,
                    "checksum_value": result.checksum_value,
                    "pins_current": self._pins_current(result),
                    "citeable": self._citeable(result),
                    "executed_at": result.executed_at,
                }
            )
        return {"items": items, "item_count": len(items)}

    @tool
    def get_result_set_version(self, study_case: str, tabulation_reference: str, version_number: int) -> dict:
        """Read one result-set version's metadata, bases, unmatched report and standing.

        Args:
            study_case: Study identifier; only CVT-2026-07 is served.
            tabulation_reference: Exact reference, discovered from list_result_set_versions.
            version_number: Version number within that reference.

        Returns:
            The stored metadata with both pins, spec, columns, base_counts, the full unmatched report,
            overall rating figures when present, status and supersession or void details, the checksum,
            and pins_current and citeable computed against the currently recorded upstream versions.
            Row bodies are paged by read_result_set_rows.
        """
        try:
            self._study(study_case)
            result = self._result_set(tabulation_reference, version_number)
        except _Refusal as refusal:
            return refusal.payload
        return self._result_header(result)

    @tool
    def read_result_set_rows(
        self,
        study_case: str,
        tabulation_reference: str,
        version_number: int,
        group_labels: Optional[List[str]] = None,
        page_size: int = DEFAULT_PAGE_SIZE,
        page_token: Optional[str] = None,
    ) -> dict:
        """Page the stored result rows of one exact result-set version.

        Args:
            study_case: Study identifier; only CVT-2026-07 is served.
            tabulation_reference: Exact tabulation reference.
            version_number: Version number within that reference.
            group_labels: Optional group labels to return, e.g. ["Z2"] or ["all"].
            page_size: Rows per page, 1 to 200; default 50.
            page_token: next_page_token from the previous page; omit for the first page.

        Returns:
            columns with units and a rows page holding total_rows, page_size, next_page_token and the
            stored rows in stored order, including null percent or mean with no_answers true when the
            base is 0. Voided and superseded versions still page their rows unchanged.
        """
        try:
            self._study(study_case)
            result = self._result_set(tabulation_reference, version_number)
        except _Refusal as refusal:
            return refusal.payload
        if not _is_int(page_size) or not 1 <= page_size <= MAX_PAGE_SIZE:
            return _error("invalid_page_size", "page_size must be an integer from 1 to 200.", "page_size")
        rows = list(result.rows)
        if group_labels is not None:
            if not isinstance(group_labels, list) or not all(isinstance(g, str) for g in group_labels):
                return _error(
                    "invalid_argument", "group_labels must be a list of strings.", "group_labels"
                )
            stored = [r.group_label for r in rows]
            unknown = [g for g in group_labels if g not in stored]
            if unknown:
                return _error(
                    "unknown_group_label",
                    "No stored row carries that group label; stored labels: %s."
                    % ", ".join(sorted(set(stored))),
                    "group_labels",
                )
            wanted = list(group_labels)
            rows = [r for r in rows if r.group_label in wanted]
        key = "%s#%d:%s" % (
            result.tabulation_reference, result.version_number, ",".join(sorted(group_labels or []))
        )
        offset = 0
        if page_token is not None:
            decoded = _decode_token(page_token, "rows", key)
            if decoded is None:
                return _error(
                    "invalid_page_token",
                    "page_token is not a token issued for this version and filter.",
                    "page_token",
                )
            offset = decoded
        page = rows[offset : offset + page_size]
        next_offset = offset + len(page)
        token = _encode_token("rows", key, next_offset) if next_offset < len(rows) else None
        return {
            "tabulation_reference": result.tabulation_reference,
            "version_number": result.version_number,
            "columns": [c.model_dump() for c in result.columns],
            "rows": {
                "total_rows": len(rows),
                "page_size": page_size,
                "next_page_token": token,
                "rows": [self._row_dump(r) for r in page],
            },
        }

    @tool
    def verify_result_checksum(self, study_case: str, tabulation_reference: str, version_number: int) -> dict:
        """Recompute the SHA-256 digest of a stored result set and compare it with the recorded value.

        Args:
            study_case: Study identifier; only CVT-2026-07 is served.
            tabulation_reference: Exact tabulation reference.
            version_number: Version number within that reference.

        Returns:
            matched true with stored_checksum_value and recomputed_checksum_value when the digests agree;
            matched false with both digests when they differ, leaving the record untouched. Works for
            current, superseded and voided versions.
        """
        try:
            self._study(study_case)
            result = self._result_set(tabulation_reference, version_number)
        except _Refusal as refusal:
            return refusal.payload
        recomputed = self._checksum(result)
        return {
            "tabulation_reference": result.tabulation_reference,
            "version_number": result.version_number,
            "checksum_algorithm": result.checksum_algorithm,
            "stored_checksum_value": result.checksum_value,
            "recomputed_checksum_value": recomputed,
            "matched": recomputed == result.checksum_value,
            "status": result.status,
            "verified_at": self._now_local(),
        }

    @tool
    def void_result_set_version(
        self,
        study_case: str,
        tabulation_reference: str,
        version_number: int,
        void_reason_code: Literal[
            "wrong_response_set_version",
            "wrong_reference_table_version",
            "wrong_question_code",
            "mistaken_filter",
        ],
    ) -> dict:
        """Retire a result-set version computed against the wrong pins, question or filter.

        Args:
            study_case: Study identifier; only CVT-2026-07 is served.
            tabulation_reference: Exact tabulation reference of the version to retire.
            version_number: Version number within that reference.
            void_reason_code: One of wrong_response_set_version, wrong_reference_table_version,
                wrong_question_code, mistaken_filter.

        Returns:
            The voided header with status, void_reason_code, voided_at, both pins, checksum_value,
            citeable false and next_version_number. Spec, pins, rows and checksum stay readable, and the
            next run of the reference becomes current.
        """
        try:
            self._study(study_case)
            result = self._result_set(tabulation_reference, version_number)
        except _Refusal as refusal:
            return refusal.payload
        if void_reason_code not in VOID_REASON_CODES:
            return _error(
                "unknown_void_reason_code",
                "void_reason_code must be one of %s." % ", ".join(VOID_REASON_CODES),
                "void_reason_code",
            )
        if result.status == "voided":
            return _error(
                "version_already_voided", "That result-set version is already voided.", "version_number"
            )
        result.status = "voided"
        result.void_reason_code = void_reason_code
        result.voided_at = self._now_local()
        versions = self._reference_versions(result.tabulation_reference)
        return {
            "tabulation_reference": result.tabulation_reference,
            "version_number": result.version_number,
            "status": result.status,
            "void_reason_code": result.void_reason_code,
            "voided_at": result.voided_at,
            "response_set_version": result.response_set_version,
            "reference_table_version": result.reference_table_version,
            "checksum_value": result.checksum_value,
            "citeable": self._citeable(result),
            "next_version_number": (versions[-1].version_number + 1) if versions else 1,
        }


DATABASE_SCHEMA = [
    ZoneCode,
    AnswerOption,
    Question,
    ResponseCounts,
    UsableResponse,
    StudyCase,
    ResponseSetVersion,
    ReferenceColumn,
    ReferenceRow,
    ReferenceTableVersion,
    ResultColumn,
    ResultSpec,
    GroupBase,
    BaseCounts,
    UnmatchedReport,
    DistributionEntry,
    RatingSummary,
    ResultRow,
    ResultSetVersion,
    TabDeskState,
]

TOOL_CLASS = TabDesk

