"""Bellwood Grocers — sustainability-and-facilities coordinator console.

Participant BG-0142 in the City of Greenville 2026-27 commercial organics program.
The store owns sites, container sets and diversion targets, versions and exports
collection requests to ReedyRiver Hauling, and holds verbatim copies of received
service confirmations and city participation determinations.
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal
from typing import Annotated, Dict, List, Literal, Optional
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field

from src.utils.decorator import tool

PARTICIPANT_ID = "BG-0142"
PROGRAM_YEAR_START = date(2026, 7, 1)
PROGRAM_YEAR_END = date(2027, 6, 30)
TIME_ZONE_NAME = "America/New_York"
LOCAL_TZ = ZoneInfo(TIME_ZONE_NAME)
CONTAINER_LIMITS: Dict[str, int] = {"64G_TOTER": 225}
REFERENCE_TYPE_VALUES = ("PARTICIPANT", "AGREEMENT", "HAULER", "FACILITY")
INTAKE_OUTCOMES = ("ACCEPTED", "DOWNGRADED", "REJECTED")
INTAKE_REASONS = (
    "CONTAMINATION_OVER_LIMIT",
    "PROHIBITED_MATERIAL",
    "OVER_CAPACITY",
    "WEIGHT_OUT_OF_TOLERANCE",
)
DETERMINATION_STATUSES = ("ELIGIBLE", "CREDIT_ADJUSTED", "SUSPENDED")
DETERMINATION_REASONS = ("CONTAMINATION_EXCESS", "TONNAGE_MISMATCH", "MISSING_REPORT")

_OMIT = "__omit__"


class Refusal(Exception):
    """A controlled refusal that leaves all state unchanged."""

    def __init__(self, code: str, message: str, field: Optional[str] = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field

    def envelope(self) -> dict:
        error: Dict[str, str] = {"code": self.code, "message": self.message}
        if self.field:
            error["field"] = self.field
        return {"error": error}


# ---------------------------------------------------------------------------
# validation helpers
# ---------------------------------------------------------------------------


def _parse_datetime(value: object, field: str) -> datetime:
    if not isinstance(value, str):
        raise Refusal(
            "invalid_argument",
            f"{field} must be a timezone-aware ISO-8601 date-time string.",
            field,
        )
    text = value.strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        raise Refusal(
            "invalid_argument",
            f"{field} must be a timezone-aware ISO-8601 date-time string.",
            field,
        )
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise Refusal("invalid_argument", f"{field} must include a timezone offset.", field)
    return parsed


def _parse_date(value: object, field: str) -> date:
    if not isinstance(value, str):
        raise Refusal("invalid_argument", f"{field} must be a YYYY-MM-DD calendar date.", field)
    text = value.strip()
    if len(text) != 10 or text[4] != "-" or text[7] != "-":
        raise Refusal("invalid_argument", f"{field} must be a YYYY-MM-DD calendar date.", field)
    try:
        return date.fromisoformat(text)
    except ValueError:
        raise Refusal("invalid_argument", f"{field} must be a YYYY-MM-DD calendar date.", field)


def _check_int(value: object, field: str, minimum: Optional[int] = None, maximum: Optional[int] = None) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise Refusal("invalid_argument", f"{field} must be an integer.", field)
    if minimum is not None and value < minimum:
        raise Refusal("invalid_argument", f"{field} must be at least {minimum}.", field)
    if maximum is not None and value > maximum:
        raise Refusal("invalid_argument", f"{field} must be at most {maximum}.", field)
    return value


def _check_pct(value: object, field: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise Refusal(
            "invalid_argument",
            f"{field} must be a number from 0.0 to 100.0 with at most one decimal place.",
            field,
        )
    try:
        dec = Decimal(str(value))
    except Exception:
        raise Refusal("invalid_argument", f"{field} must be a finite number from 0.0 to 100.0.", field)
    if not dec.is_finite():
        raise Refusal("invalid_argument", f"{field} must be a finite number from 0.0 to 100.0.", field)
    if dec < 0 or dec > 100:
        raise Refusal("invalid_argument", f"{field} must be from 0.0 to 100.0.", field)
    if dec.scaleb(1) != dec.scaleb(1).to_integral_value():
        raise Refusal(
            "invalid_argument",
            f"{field} must carry at most one decimal place (for example 0.4).",
            field,
        )
    return float(dec)


def _check_text(value: object, field: str, allow_none: bool = False, max_length: int = 2000) -> Optional[str]:
    if value is None:
        if allow_none:
            return None
        raise Refusal("invalid_argument", f"{field} is required.", field)
    if not isinstance(value, str):
        raise Refusal("invalid_argument", f"{field} must be a string.", field)
    if not value.strip():
        if allow_none:
            return None
        raise Refusal("invalid_argument", f"{field} must not be blank.", field)
    if len(value) > max_length:
        raise Refusal("invalid_argument", f"{field} must be at most {max_length} characters.", field)
    return value


def _check_bool(value: object, field: str, default: bool = False) -> bool:
    if value is None:
        return default
    if not isinstance(value, bool):
        raise Refusal("invalid_argument", f"{field} must be a boolean.", field)
    return value


def _check_page(limit: object, offset: object) -> "tuple[int, int]":
    if limit is None:
        checked_limit = 50
    else:
        checked_limit = _check_int(limit, "limit", minimum=0)
    if offset is None:
        checked_offset = 0
    else:
        checked_offset = _check_int(offset, "offset", minimum=0)
    return checked_limit, checked_offset


def _program_period_rows() -> List[Dict[str, str]]:
    rows: List[Dict[str, str]] = []
    for index in range(12):
        month_index = 6 + index
        year = 2026 + month_index // 12
        month = month_index % 12 + 1
        start = date(year, month, 1)
        if month == 12:
            end = date(year + 1, 1, 1) - timedelta(days=1)
        else:
            end = date(year, month + 1, 1) - timedelta(days=1)
        rows.append(
            {
                "period_start": start.isoformat(),
                "period_end": end.isoformat(),
                "label": f"{year:04d}-{month:02d}",
            }
        )
    return rows


# ---------------------------------------------------------------------------
# database schema
# ---------------------------------------------------------------------------


class ProgramReference(BaseModel):
    reference_type: Literal["PARTICIPANT", "AGREEMENT", "HAULER", "FACILITY"]
    reference_id: str
    display_name: str


class ProgramPeriod(BaseModel):
    period_start: str
    period_end: str
    label: str


class Site(BaseModel):
    site_id: str
    participant_id: str
    display_name: str
    street_address: str
    dock_note: Optional[str]
    active: bool


class ContainerSet(BaseModel):
    site_id: str
    container_type: Literal["64G_TOTER"]
    container_count: int = Field(ge=1)
    placement_note: Optional[str]
    effective_from: str


class DiversionTarget(BaseModel):
    site_id: str
    period_start: str
    period_end: str
    target_weight_lb: int = Field(ge=0)


class CollectionRequestDraft(BaseModel):
    draft_id: str
    target_collection_request_id: Optional[str]
    site_id: str
    requested_window_start: str
    requested_window_end: str
    container_type: Literal["64G_TOTER"]
    container_count: int = Field(ge=1)
    estimated_weight_lb: int = Field(ge=0)
    notes: Optional[str]
    created_at: str
    updated_at: str


class CollectionRequestVersion(BaseModel):
    collection_request_id: str
    version: int = Field(ge=1)
    supersedes_version: Optional[int]
    participant_id: str
    site_id: str
    requested_window_start: str
    requested_window_end: str
    container_type: Literal["64G_TOTER"]
    container_count: int = Field(ge=1)
    estimated_weight_lb: int = Field(ge=0)
    notes: Optional[str]
    request_status: Literal["REQUESTED", "RESCHEDULED", "CANCELLED"]
    sent_at: str


class ReceivedServiceConfirmation(BaseModel):
    service_confirmation_id: str
    version: int = Field(ge=1)
    supersedes_version: Optional[int]
    collection_request_id: str
    collection_request_version: int = Field(ge=1)
    site_id: str
    pickup_at: str
    containers_picked_up: int = Field(ge=0)
    net_weight_lb: int = Field(ge=0)
    contamination_pct: float = Field(ge=0.0, le=100.0)
    destination_facility_id: str
    intake_outcome: Optional[Literal["ACCEPTED", "DOWNGRADED", "REJECTED"]]
    intake_reason_code: Optional[
        Literal[
            "CONTAMINATION_OVER_LIMIT",
            "PROHIBITED_MATERIAL",
            "OVER_CAPACITY",
            "WEIGHT_OUT_OF_TOLERANCE",
        ]
    ]
    received_at: str


class SiteReSortRecord(BaseModel):
    re_sort_id: str
    site_id: str
    service_confirmation_id: str
    service_confirmation_version: int = Field(ge=1)
    contamination_pct: float = Field(ge=0.0, le=100.0)
    containers_re_sorted: int = Field(ge=1)
    corrective_action: str
    completed_at: str
    recorded_at: str
    voided_at: Optional[str]


class ReceivedParticipationDetermination(BaseModel):
    determination_id: str
    version: int = Field(ge=1)
    supersedes_version: Optional[int]
    participant_id: str
    site_id: str
    period_start: str
    period_end: str
    tonnage_report_version: int = Field(ge=1)
    throughput_report_version: int = Field(ge=1)
    credited_weight_lb: int = Field(ge=0)
    status: Literal["ELIGIBLE", "CREDIT_ADJUSTED", "SUSPENDED"]
    reason_code: Optional[Literal["CONTAMINATION_EXCESS", "TONNAGE_MISMATCH", "MISSING_REPORT"]]
    issued_at: str
    received_at: str


def _default_references() -> Dict[str, ProgramReference]:
    rows = [
        ProgramReference(
            reference_type="PARTICIPANT",
            reference_id="BG-0142",
            display_name="Bellwood Grocers",
        ),
        ProgramReference(
            reference_type="AGREEMENT",
            reference_id="FR-2026-0142",
            display_name="Participant agreement 2026",
        ),
        ProgramReference(
            reference_type="HAULER",
            reference_id="RRH-2026",
            display_name="ReedyRiver Hauling",
        ),
        ProgramReference(
            reference_type="FACILITY",
            reference_id="FAC-BCC-01",
            display_name="Brushy Creek Compost Facility",
        ),
    ]
    return {row.reference_id: row for row in rows}


def _default_periods() -> Dict[str, ProgramPeriod]:
    rows = [ProgramPeriod(**row) for row in _program_period_rows()]
    return {row.label: row for row in rows}


def _default_sites() -> Dict[str, Site]:
    rows = [
        Site(
            site_id="SITE-BG-0142",
            participant_id=PARTICIPANT_ID,
            display_name="Bellwood Haywood Road",
            street_address="Haywood Road, Greenville, SC",
            dock_note=None,
            active=True,
        ),
        Site(
            site_id="SITE-BG-0207",
            participant_id=PARTICIPANT_ID,
            display_name="Bellwood Wade Hampton",
            street_address="Wade Hampton Boulevard, Greenville, SC",
            dock_note="Use rear dock",
            active=True,
        ),
    ]
    return {row.site_id: row for row in rows}


def _default_container_sets() -> Dict[str, ContainerSet]:
    rows = [
        ContainerSet(
            site_id="SITE-BG-0142",
            container_type="64G_TOTER",
            container_count=6,
            placement_note=None,
            effective_from="2026-07-01",
        ),
        ContainerSet(
            site_id="SITE-BG-0207",
            container_type="64G_TOTER",
            container_count=4,
            placement_note="Behind receiving dock",
            effective_from="2026-07-01",
        ),
    ]
    return {f"{row.site_id}|{row.container_type}": row for row in rows}


def _default_diversion_targets() -> Dict[str, DiversionTarget]:
    row = DiversionTarget(
        site_id="SITE-BG-0142",
        period_start="2026-07-01",
        period_end="2026-07-31",
        target_weight_lb=5000,
    )
    return {f"{row.site_id}|{row.period_start}": row}


def _default_collection_requests() -> Dict[str, CollectionRequestVersion]:
    row = CollectionRequestVersion(
        collection_request_id="CR-2026-0031",
        version=1,
        supersedes_version=None,
        participant_id=PARTICIPANT_ID,
        site_id="SITE-BG-0142",
        requested_window_start="2026-07-22T13:00:00Z",
        requested_window_end="2026-07-22T17:00:00Z",
        container_type="64G_TOTER",
        container_count=6,
        estimated_weight_lb=940,
        notes=None,
        request_status="REQUESTED",
        sent_at="2026-07-20T12:40:00Z",
    )
    return {"CR-2026-0031|1": row}


class BellwoodGrocersState(BaseModel):
    current_time: str = "2026-07-20T14:00:00+00:00"
    time_zone: str = TIME_ZONE_NAME
    request_seq: int = 31
    draft_seq: int = 0
    re_sort_seq: int = 0
    program_references: Dict[str, ProgramReference] = Field(default_factory=_default_references)
    program_periods: Dict[str, ProgramPeriod] = Field(default_factory=_default_periods)
    sites: Dict[str, Site] = Field(default_factory=_default_sites)
    container_sets: Dict[str, ContainerSet] = Field(default_factory=_default_container_sets)
    diversion_targets: Dict[str, DiversionTarget] = Field(default_factory=_default_diversion_targets)
    collection_request_drafts: Dict[str, CollectionRequestDraft] = Field(default_factory=dict)
    collection_requests: Dict[str, CollectionRequestVersion] = Field(default_factory=_default_collection_requests)
    service_confirmations: Dict[str, ReceivedServiceConfirmation] = Field(default_factory=dict)
    site_re_sorts: Dict[str, SiteReSortRecord] = Field(default_factory=dict)
    participation_determinations: Dict[str, ReceivedParticipationDetermination] = Field(default_factory=dict)


DATABASE_SCHEMA = [
    ProgramReference,
    ProgramPeriod,
    Site,
    ContainerSet,
    DiversionTarget,
    CollectionRequestDraft,
    CollectionRequestVersion,
    ReceivedServiceConfirmation,
    SiteReSortRecord,
    ReceivedParticipationDetermination,
    BellwoodGrocersState,
]


# ---------------------------------------------------------------------------
# authoring policy
# ---------------------------------------------------------------------------

AUTHORING_POLICY = {
    "seed": [
        "/program_references",
        "/program_periods",
        "/sites",
        "/container_sets",
        "/diversion_targets",
        "/collection_request_drafts",
        "/collection_requests",
        "/service_confirmations",
        "/site_re_sorts",
        "/participation_determinations",
        "/request_seq",
        "/draft_seq",
        "/re_sort_seq",
    ],
    "advance": [
        "/service_confirmations",
        "/participation_determinations",
    ],
    "protected": [
        "/current_time",
        "/time_zone",
        "/sites/*/site_id",
        "/sites/*/participant_id",
        "/collection_requests/*/collection_request_id",
        "/collection_requests/*/version",
        "/collection_requests/*/supersedes_version",
        "/collection_requests/*/participant_id",
        "/collection_requests/*/sent_at",
        "/service_confirmations/*/service_confirmation_id",
        "/service_confirmations/*/version",
        "/service_confirmations/*/received_at",
        "/participation_determinations/*/determination_id",
        "/participation_determinations/*/version",
        "/participation_determinations/*/received_at",
        "/site_re_sorts/*/re_sort_id",
        "/site_re_sorts/*/recorded_at",
    ],
    "collections": {
        "/collection_request_drafts": {
            "key": "draft_id",
            "counter": "/draft_seq",
            "counter_prefix": "DR-2026-",
            "counter_offset": 0,
        },
        "/site_re_sorts": {
            "key": "re_sort_id",
            "counter": "/re_sort_seq",
            "counter_prefix": "RS-2026-",
            "counter_offset": 0,
        },
    },
}


def _request_key(row: dict) -> str:
    return f"{row.get('collection_request_id')}|{row.get('version')}"


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Check the domain invariants an authored change must not break."""

    if mode not in ("seed", "advance"):
        raise ValueError(f"unknown authoring mode {mode!r}; expected 'seed' or 'advance'.")

    before_sites = before.get("sites") or {}
    after_sites = after.get("sites") or {}
    before_requests = before.get("collection_requests") or {}
    after_requests = after.get("collection_requests") or {}
    before_confirmations = before.get("service_confirmations") or {}
    after_confirmations = after.get("service_confirmations") or {}
    before_determinations = before.get("participation_determinations") or {}
    after_determinations = after.get("participation_determinations") or {}

    # Exported request versions are committed history: append only.
    for key, row in before_requests.items():
        if key not in after_requests:
            raise ValueError(
                f"collection request {key}: an exported version cannot be deleted; "
                f"restore {key} unchanged and export version {int(row.get('version', 1)) + 1} instead."
            )
        if after_requests[key] != row:
            raise ValueError(
                f"collection request {key}: an exported version is immutable; "
                f"restore {key} unchanged and export version {int(row.get('version', 1)) + 1} instead."
            )

    # Received peer wires are append only.
    for label, before_rows, after_rows in (
        ("service confirmation", before_confirmations, after_confirmations),
        ("participation determination", before_determinations, after_determinations),
    ):
        for key, row in before_rows.items():
            if key not in after_rows:
                raise ValueError(f"{label} {key}: a received version cannot be deleted; restore {key} unchanged.")
            if after_rows[key] != row:
                raise ValueError(
                    f"{label} {key}: a received version is immutable; restore {key} unchanged "
                    f"and import the next version instead."
                )

    if mode == "advance":
        for pointer in (
            "sites",
            "container_sets",
            "diversion_targets",
            "collection_request_drafts",
            "collection_requests",
            "site_re_sorts",
        ):
            if (before.get(pointer) or {}) != (after.get(pointer) or {}):
                raise ValueError(
                    f"/{pointer}: advance mode may add received peer wires only; "
                    "store-owned records change through the console's own tools."
                )

    site_ids = set(after_sites.keys())
    program_periods = after.get("program_periods") or {}
    period_ends = {p.get("period_start"): p.get("period_end") for p in program_periods.values()}

    request_keys = set()
    for key, row in after_requests.items():
        request_id = row.get("collection_request_id")
        version = row.get("version")
        if key != f"{request_id}|{version}":
            raise ValueError(
                f"collection request row {key}: the storage key must be '<collection_request_id>|<version>' "
                f"such as {request_id}|{version}."
            )
        if row.get("participant_id") != PARTICIPANT_ID:
            raise ValueError(
                f"collection request {key}: participant_id must be {PARTICIPANT_ID} for every request this store exports."
            )
        if row.get("site_id") not in site_ids:
            raise ValueError(
                f"collection request {key}: site_id {row.get('site_id')!r} is not a held site; "
                f"accepted sites are {sorted(site_ids)}."
            )
        if row.get("container_type") not in CONTAINER_LIMITS:
            raise ValueError(
                f"collection request {key}: container_type {row.get('container_type')!r} is not in the agreed catalog "
                f"{sorted(CONTAINER_LIMITS)}."
            )
        if version == 1:
            if row.get("supersedes_version") is not None:
                raise ValueError(f"collection request {key}: version 1 must carry supersedes_version null.")
        else:
            previous = f"{request_id}|{int(version) - 1}"
            if previous not in after_requests:
                raise ValueError(
                    f"collection request {key}: version {version} requires the preceding version {previous} to exist."
                )
            if row.get("supersedes_version") != int(version) - 1:
                raise ValueError(
                    f"collection request {key}: supersedes_version must be {int(version) - 1} for version {version}."
                )
        request_keys.add(f"{request_id}|{version}")

    for key, site in after_sites.items():
        if site.get("participant_id") != PARTICIPANT_ID:
            raise ValueError(f"site {key}: participant_id must be {PARTICIPANT_ID}.")
        if key != site.get("site_id"):
            raise ValueError(f"site row {key}: site_id must equal its storage key {key}.")

    for key, container in (after.get("container_sets") or {}).items():
        if container.get("site_id") not in site_ids:
            raise ValueError(f"container set {key}: site_id {container.get('site_id')!r} is not a held site.")
        if container.get("container_type") not in CONTAINER_LIMITS:
            raise ValueError(
                f"container set {key}: container_type must be one of {sorted(CONTAINER_LIMITS)}."
            )

    for key, draft in (after.get("collection_request_drafts") or {}).items():
        if draft.get("site_id") not in site_ids:
            raise ValueError(f"request draft {key}: site_id {draft.get('site_id')!r} is not a held site.")

    for key, target in (after.get("diversion_targets") or {}).items():
        if target.get("site_id") not in site_ids:
            raise ValueError(f"diversion target {key}: site_id {target.get('site_id')!r} is not a held site.")
        if period_ends.get(target.get("period_start")) != target.get("period_end"):
            raise ValueError(
                f"diversion target {key}: period_start must be the first day of a program month "
                "and period_end its last day."
            )

    confirmation_versions: Dict[str, List[int]] = {}
    for key, row in after_confirmations.items():
        sc_id = row.get("service_confirmation_id")
        version = row.get("version")
        if key != f"{sc_id}|{version}":
            raise ValueError(f"service confirmation row {key}: the storage key must be '<id>|<version>'.")
        reference = f"{row.get('collection_request_id')}|{row.get('collection_request_version')}"
        if reference not in request_keys:
            raise ValueError(
                f"service confirmation {key}: collection_request_id/version {reference} is not an exported request "
                "version this store holds."
            )
        request_row = after_requests[reference]
        if row.get("site_id") != request_row.get("site_id"):
            raise ValueError(
                f"service confirmation {key}: site_id must match request version {reference} "
                f"site {request_row.get('site_id')}."
            )
        if row.get("intake_outcome") in ("DOWNGRADED", "REJECTED") and not row.get("intake_reason_code"):
            raise ValueError(
                f"service confirmation {key}: a DOWNGRADED or REJECTED outcome requires one of {list(INTAKE_REASONS)}."
            )
        confirmation_versions.setdefault(sc_id, []).append(int(version))

    for sc_id, versions in confirmation_versions.items():
        ordered = sorted(versions)
        if ordered != list(range(1, ordered[-1] + 1)):
            raise ValueError(
                f"service confirmation {sc_id}: received versions must be contiguous from 1; got {ordered}."
            )
        for version in ordered[1:]:
            row = after_confirmations[f"{sc_id}|{version}"]
            if row.get("supersedes_version") != version - 1:
                raise ValueError(
                    f"service confirmation {sc_id} version {version}: supersedes_version must be {version - 1}."
                )

    for key, row in after_confirmations.items():
        if row.get("version") == 1 and row.get("supersedes_version") is not None:
            raise ValueError(f"service confirmation {key}: version 1 must carry supersedes_version null.")

    confirmation_keys = set(after_confirmations.keys())
    for key, row in (after.get("site_re_sorts") or {}).items():
        reference = f"{row.get('service_confirmation_id')}|{row.get('service_confirmation_version')}"
        if reference not in confirmation_keys:
            raise ValueError(
                f"re-sort {key}: service_confirmation_id/version {reference} is not a received confirmation version."
            )
        if row.get("site_id") not in site_ids:
            raise ValueError(f"re-sort {key}: site_id {row.get('site_id')!r} is not a held site.")

    determination_versions: Dict[str, List[int]] = {}
    for key, row in after_determinations.items():
        det_id = row.get("determination_id")
        version = row.get("version")
        if key != f"{det_id}|{version}":
            raise ValueError(f"participation determination row {key}: the storage key must be '<id>|<version>'.")
        if row.get("participant_id") != PARTICIPANT_ID:
            raise ValueError(f"participation determination {key}: participant_id must be {PARTICIPANT_ID}.")
        if row.get("site_id") not in site_ids:
            raise ValueError(f"participation determination {key}: site_id {row.get('site_id')!r} is not a held site.")
        if period_ends.get(row.get("period_start")) != row.get("period_end"):
            raise ValueError(
                f"participation determination {key}: period_start must be the first day of a program month "
                "and period_end its last day."
            )
        status = row.get("status")
        reason = row.get("reason_code")
        if status == "ELIGIBLE" and reason is not None:
            raise ValueError(f"participation determination {key}: reason_code must be null for ELIGIBLE.")
        if status != "ELIGIBLE" and not reason:
            raise ValueError(
                f"participation determination {key}: status {status} requires one of {list(DETERMINATION_REASONS)}."
            )
        determination_versions.setdefault(det_id, []).append(int(version))

    for det_id, versions in determination_versions.items():
        ordered = sorted(versions)
        if ordered != list(range(1, ordered[-1] + 1)):
            raise ValueError(
                f"participation determination {det_id}: received versions must be contiguous from 1; got {ordered}."
            )
        for version in ordered[1:]:
            row = after_determinations[f"{det_id}|{version}"]
            if row.get("supersedes_version") != version - 1:
                raise ValueError(
                    f"participation determination {det_id} version {version}: supersedes_version must be {version - 1}."
                )

    for key, row in after_determinations.items():
        if row.get("version") == 1 and row.get("supersedes_version") is not None:
            raise ValueError(f"participation determination {key}: version 1 must carry supersedes_version null.")

    for name in ("request_seq", "draft_seq", "re_sort_seq"):
        value = after.get(name)
        if not isinstance(value, int) or isinstance(value, bool) or value < 0:
            raise ValueError(f"/{name}: must be a nonnegative integer id counter.")


# ---------------------------------------------------------------------------
# tool class
# ---------------------------------------------------------------------------


class BellwoodGrocers:
    """Sustainability-and-facilities coordinator console for Bellwood Grocers (BG-0142)."""

    def __init__(self, config: dict):
        self.config = BellwoodGrocersState(**config)

    # -- internal helpers ---------------------------------------------------

    def _now(self) -> datetime:
        return _parse_datetime(self.config.current_time, "current_time")

    def _local_today(self) -> date:
        return self._now().astimezone(LOCAL_TZ).date()

    def _request_versions(self, collection_request_id: str) -> List[CollectionRequestVersion]:
        return sorted(
            [r for r in self.config.collection_requests.values() if r.collection_request_id == collection_request_id],
            key=lambda r: r.version,
        )

    def _current_request(self, collection_request_id: str) -> Optional[CollectionRequestVersion]:
        versions = self._request_versions(collection_request_id)
        return versions[-1] if versions else None

    def _pickup_recorded(self, collection_request_id: str) -> bool:
        return any(
            c.collection_request_id == collection_request_id for c in self.config.service_confirmations.values()
        )

    def _current_confirmation(self, service_confirmation_id: str) -> Optional[ReceivedServiceConfirmation]:
        rows = [
            r
            for r in self.config.service_confirmations.values()
            if r.service_confirmation_id == service_confirmation_id
        ]
        if not rows:
            return None
        return max(rows, key=lambda r: r.version)

    def _container_set(self, site_id: str, container_type: str) -> Optional[ContainerSet]:
        return self.config.container_sets.get(f"{site_id}|{container_type}")

    def _next_request_id(self) -> "tuple[str, int]":
        taken = {r.collection_request_id for r in self.config.collection_requests.values()}
        counter = self.config.request_seq
        while True:
            counter += 1
            candidate = f"CR-2026-{counter:04d}"
            if candidate not in taken:
                return candidate, counter

    def _next_draft_id(self) -> "tuple[str, int]":
        counter = self.config.draft_seq
        while True:
            counter += 1
            candidate = f"DR-2026-{counter:04d}"
            if candidate not in self.config.collection_request_drafts:
                return candidate, counter

    def _next_re_sort_id(self) -> "tuple[str, int]":
        counter = self.config.re_sort_seq
        while True:
            counter += 1
            candidate = f"RS-2026-{counter:04d}"
            if candidate not in self.config.site_re_sorts:
                return candidate, counter

    def _validate_window(self, start_raw: str, end_raw: str) -> None:
        start = _parse_datetime(start_raw, "requested_window_start")
        end = _parse_datetime(end_raw, "requested_window_end")
        if start >= end:
            raise Refusal(
                "invalid_window",
                "requested_window_end must be after requested_window_start.",
                "requested_window_end",
            )
        if start <= self._now():
            raise Refusal(
                "window_in_past",
                "requested_window_start must be later than current_time.",
                "requested_window_start",
            )
        start_local = start.astimezone(LOCAL_TZ)
        end_local = end.astimezone(LOCAL_TZ)
        if start_local.date() != end_local.date():
            raise Refusal(
                "window_not_single_day",
                "The requested window must fall inside one America/New_York calendar day.",
                "requested_window_start",
            )
        if start_local.date() < PROGRAM_YEAR_START or end_local.date() > PROGRAM_YEAR_END:
            raise Refusal(
                "window_outside_program_year",
                "The requested window must fall inside the 2026-07-01 through 2027-06-30 program year.",
                "requested_window_start",
            )

    def _validate_request_values(
        self,
        site_id: str,
        container_type: str,
        container_count: int,
        estimated_weight_lb: int,
    ) -> Site:
        site = self.config.sites.get(site_id)
        if site is None or site.participant_id != PARTICIPANT_ID:
            raise Refusal("unknown_site", "The site_id does not exist under BG-0142.", "site_id")
        if not site.active:
            raise Refusal(
                "inactive_site",
                f"Site {site_id} is inactive and cannot be used for new drafts or exports.",
                "site_id",
            )
        limit = CONTAINER_LIMITS.get(container_type)
        if limit is None:
            raise Refusal(
                "unsupported_container_type",
                f"container_type must be one of {sorted(CONTAINER_LIMITS)}.",
                "container_type",
            )
        on_hand = self._container_set(site_id, container_type)
        if on_hand is None:
            raise Refusal(
                "no_container_set",
                f"Site {site_id} has no recorded {container_type} container set.",
                "site_id",
            )
        if container_count > on_hand.container_count:
            raise Refusal(
                "capacity_exceeded",
                f"container_count exceeds the site's on-hand {container_type} count of {on_hand.container_count}.",
                "container_count",
            )
        cap = container_count * limit
        if estimated_weight_lb > cap:
            raise Refusal(
                "weight_exceeded",
                f"estimated_weight_lb must be at most {cap} lb ({container_count} x {limit} lb).",
                "estimated_weight_lb",
            )
        return site

    def _gate_blocking_site(self, site_id: str) -> Optional[ReceivedServiceConfirmation]:
        currents: Dict[str, ReceivedServiceConfirmation] = {}
        for rec in self.config.service_confirmations.values():
            if rec.site_id != site_id:
                continue
            held = currents.get(rec.service_confirmation_id)
            if held is None or rec.version > held.version:
                currents[rec.service_confirmation_id] = rec
        if not currents:
            return None
        latest = max(
            currents.values(),
            key=lambda r: (_parse_datetime(r.pickup_at, "pickup_at"), r.service_confirmation_id),
        )
        if latest.intake_outcome not in ("DOWNGRADED", "REJECTED"):
            return None
        for re_sort in self.config.site_re_sorts.values():
            if (
                re_sort.service_confirmation_id == latest.service_confirmation_id
                and re_sort.service_confirmation_version == latest.version
                and re_sort.voided_at is None
            ):
                return None
        return latest

    def _check_version_chain(
        self,
        existing_versions: List[int],
        version: int,
        supersedes_version: Optional[int],
        label: str,
        business_id: str,
    ) -> None:
        if not existing_versions:
            if version != 1:
                raise Refusal(
                    "invalid_version",
                    f"{label} {business_id} has no received version; the first import must be version 1.",
                    "version",
                )
            if supersedes_version is not None:
                raise Refusal(
                    "invalid_supersedes_version",
                    f"{label} {business_id} version 1 must carry supersedes_version null.",
                    "supersedes_version",
                )
            return
        top = max(existing_versions)
        if version != top + 1:
            raise Refusal(
                "version_gap",
                f"{label} {business_id} is at received version {top}; the next accepted version is {top + 1}.",
                "version",
            )
        if supersedes_version != top:
            raise Refusal(
                "invalid_supersedes_version",
                f"{label} {business_id} version {version} must carry supersedes_version {top}.",
                "supersedes_version",
            )

    # -- payload serializers ------------------------------------------------

    def _reference_payload(self, rec: ProgramReference) -> dict:
        return {
            "reference_type": rec.reference_type,
            "reference_id": rec.reference_id,
            "display_name": rec.display_name,
        }

    def _container_set_payload(self, rec: ContainerSet) -> dict:
        return {
            "site_id": rec.site_id,
            "container_type": rec.container_type,
            "container_count": rec.container_count,
            "placement_note": rec.placement_note,
            "effective_from": rec.effective_from,
        }

    def _target_payload(self, rec: DiversionTarget) -> dict:
        return {
            "site_id": rec.site_id,
            "period_start": rec.period_start,
            "period_end": rec.period_end,
            "target_weight_lb": rec.target_weight_lb,
        }

    def _site_payload(self, site: Site) -> dict:
        container_sets = sorted(
            [c for c in self.config.container_sets.values() if c.site_id == site.site_id],
            key=lambda c: c.container_type,
        )
        targets = sorted(
            [t for t in self.config.diversion_targets.values() if t.site_id == site.site_id],
            key=lambda t: t.period_start,
        )
        return {
            "site_id": site.site_id,
            "participant_id": site.participant_id,
            "display_name": site.display_name,
            "street_address": site.street_address,
            "dock_note": site.dock_note,
            "active": site.active,
            "container_sets": [self._container_set_payload(c) for c in container_sets],
            "diversion_targets": [self._target_payload(t) for t in targets],
        }

    def _draft_payload(self, rec: CollectionRequestDraft) -> dict:
        return {
            "draft_id": rec.draft_id,
            "target_collection_request_id": rec.target_collection_request_id,
            "site_id": rec.site_id,
            "requested_window_start": rec.requested_window_start,
            "requested_window_end": rec.requested_window_end,
            "container_type": rec.container_type,
            "container_count": rec.container_count,
            "estimated_weight_lb": rec.estimated_weight_lb,
            "notes": rec.notes,
            "created_at": rec.created_at,
            "updated_at": rec.updated_at,
        }

    def _request_wire(self, rec: CollectionRequestVersion) -> dict:
        return {
            "collection_request_id": rec.collection_request_id,
            "version": rec.version,
            "supersedes_version": rec.supersedes_version,
            "participant_id": rec.participant_id,
            "site_id": rec.site_id,
            "requested_window_start": rec.requested_window_start,
            "requested_window_end": rec.requested_window_end,
            "container_type": rec.container_type,
            "container_count": rec.container_count,
            "estimated_weight_lb": rec.estimated_weight_lb,
            "notes": rec.notes,
            "request_status": rec.request_status,
        }

    def _confirmation_wire(self, rec: ReceivedServiceConfirmation) -> dict:
        payload = {
            "service_confirmation_id": rec.service_confirmation_id,
            "version": rec.version,
            "supersedes_version": rec.supersedes_version,
            "collection_request_id": rec.collection_request_id,
            "collection_request_version": rec.collection_request_version,
            "site_id": rec.site_id,
            "pickup_at": rec.pickup_at,
            "containers_picked_up": rec.containers_picked_up,
            "net_weight_lb": rec.net_weight_lb,
            "contamination_pct": rec.contamination_pct,
            "destination_facility_id": rec.destination_facility_id,
            "intake_outcome": rec.intake_outcome,
            "intake_reason_code": rec.intake_reason_code,
        }
        return payload

    def _confirmation_response(self, rec: ReceivedServiceConfirmation, discrepancy_flags=None) -> dict:
        payload = self._confirmation_wire(rec)
        payload["received_at"] = rec.received_at
        if discrepancy_flags is not None:
            payload["discrepancy_flags"] = discrepancy_flags
        return payload

    def _discrepancy_flags(self, rec: ReceivedServiceConfirmation) -> List[str]:
        request = self.config.collection_requests.get(
            f"{rec.collection_request_id}|{rec.collection_request_version}"
        )
        flags: List[str] = []
        if request is None:
            return flags
        pickup = _parse_datetime(rec.pickup_at, "pickup_at")
        start = _parse_datetime(request.requested_window_start, "requested_window_start")
        end = _parse_datetime(request.requested_window_end, "requested_window_end")
        if pickup < start or pickup > end:
            flags.append("OUTSIDE_REQUESTED_WINDOW")
        if rec.net_weight_lb != request.estimated_weight_lb:
            flags.append("WEIGHT_DIFFERS_FROM_ESTIMATE")
        if rec.containers_picked_up != request.container_count:
            flags.append("CONTAINER_COUNT_DIFFERS")
        return flags

    def _re_sort_payload(self, rec: SiteReSortRecord) -> dict:
        return {
            "re_sort_id": rec.re_sort_id,
            "site_id": rec.site_id,
            "service_confirmation_id": rec.service_confirmation_id,
            "service_confirmation_version": rec.service_confirmation_version,
            "contamination_pct": rec.contamination_pct,
            "containers_re_sorted": rec.containers_re_sorted,
            "corrective_action": rec.corrective_action,
            "completed_at": rec.completed_at,
            "recorded_at": rec.recorded_at,
            "voided_at": rec.voided_at,
        }

    def _determination_wire(self, rec: ReceivedParticipationDetermination) -> dict:
        return {
            "determination_id": rec.determination_id,
            "version": rec.version,
            "supersedes_version": rec.supersedes_version,
            "participant_id": rec.participant_id,
            "site_id": rec.site_id,
            "period_start": rec.period_start,
            "period_end": rec.period_end,
            "tonnage_report_version": rec.tonnage_report_version,
            "throughput_report_version": rec.throughput_report_version,
            "credited_weight_lb": rec.credited_weight_lb,
            "status": rec.status,
            "reason_code": rec.reason_code,
            "issued_at": rec.issued_at,
            "received_at": rec.received_at,
        }

    # -- reference reads ----------------------------------------------------

    @tool
    def list_program_references(self, reference_type: Optional[str] = None) -> dict:
        """List the shared participant, agreement, hauler and facility reference rows this store holds.

        Args:
            reference_type: Optional filter, one of PARTICIPANT, AGREEMENT, HAULER or FACILITY.
                Omit to return every row. Receiving a wire never creates or updates a reference row.

        Returns:
            A dict with a "references" list of rows carrying reference_type, reference_id and display_name;
            use those IDs when drafting a request or checking an imported wire.
        """
        try:
            if reference_type is not None:
                if not isinstance(reference_type, str) or reference_type not in REFERENCE_TYPE_VALUES:
                    raise Refusal(
                        "invalid_reference_type",
                        "reference_type must be PARTICIPANT, AGREEMENT, HAULER or FACILITY.",
                        "reference_type",
                    )
            rows = sorted(
                self.config.program_references.values(),
                key=lambda r: (REFERENCE_TYPE_VALUES.index(r.reference_type), r.reference_id),
            )
            return {
                "references": [
                    self._reference_payload(r)
                    for r in rows
                    if reference_type is None or r.reference_type == reference_type
                ]
            }
        except Refusal as exc:
            return exc.envelope()

    @tool
    def list_program_periods(self) -> dict:
        """List the twelve monthly periods of the 2026-07-01 through 2027-06-30 program year.

        Returns:
            A dict with a "periods" list ordered by month; each row has period_start and period_end as inclusive
            YYYY-MM-DD calendar dates in America/New_York plus a YYYY-MM label used for targets and determinations.
        """
        rows = sorted(self.config.program_periods.values(), key=lambda p: p.period_start)
        return {
            "periods": [
                {"period_start": p.period_start, "period_end": p.period_end, "label": p.label} for p in rows
            ]
        }

    # -- sites, container sets, targets -------------------------------------

    @tool
    def list_sites(self, site_id: Optional[str] = None, active_only: Optional[bool] = False) -> dict:
        """List BG-0142 sites with their nested container sets and per-month diversion targets.

        Args:
            site_id: Optional site business ID filter; an unknown ID returns an empty list.
            active_only: When true, return only active sites. Default false.

        Returns:
            A dict with a "sites" list; each site carries site_id, participant_id, display_name, street_address,
            dock_note, active, container_sets and diversion_targets.
        """
        try:
            active_filter = _check_bool(active_only, "active_only", default=False)
            if site_id is not None and not isinstance(site_id, str):
                raise Refusal("invalid_argument", "site_id must be a string.", "site_id")
            rows = sorted(self.config.sites.values(), key=lambda s: s.site_id)
            selected = [
                s
                for s in rows
                if (site_id is None or s.site_id == site_id) and (not active_filter or s.active)
            ]
            return {"sites": [self._site_payload(s) for s in selected]}
        except Refusal as exc:
            return exc.envelope()

    @tool
    def create_site(
        self,
        site_id: str,
        display_name: str,
        street_address: str,
        dock_note: Optional[str],
        active: Optional[bool] = True,
    ) -> dict:
        """Create a new Bellwood Grocers site under participant BG-0142.

        Args:
            site_id: New unique business ID beginning "SITE-BG-"; immutable once used on an exported request.
            display_name: Site display name, for example "Bellwood North Main".
            street_address: Greenville corridor address or descriptor used by facilities staff.
            dock_note: Service entrance or dock instruction; pass explicit null when none applies.
            active: Whether the new site may be used for requests. Default true.

        Returns:
            The created site row with site_id, participant_id BG-0142, display_name, street_address, dock_note
            and active. Add a container set before drafting a request for it.
        """
        try:
            new_id = _check_text(site_id, "site_id", max_length=64) or ""
            if not new_id.startswith("SITE-BG-") or len(new_id) <= len("SITE-BG-"):
                raise Refusal(
                    "invalid_site_id",
                    "site_id must begin with SITE-BG- and include a suffix, for example SITE-BG-0301.",
                    "site_id",
                )
            name = _check_text(display_name, "display_name", max_length=200)
            address = _check_text(street_address, "street_address", max_length=300)
            note = _check_text(dock_note, "dock_note", allow_none=True, max_length=500)
            is_active = _check_bool(active, "active", default=True)
            if new_id in self.config.sites:
                raise Refusal(
                    "duplicate_site_id",
                    "A site with this site_id already exists.",
                    "site_id",
                )
            site = Site(
                site_id=new_id,
                participant_id=PARTICIPANT_ID,
                display_name=name or "",
                street_address=address or "",
                dock_note=note,
                active=is_active,
            )
            self.config.sites[new_id] = site
            return {
                "site_id": site.site_id,
                "participant_id": site.participant_id,
                "display_name": site.display_name,
                "street_address": site.street_address,
                "dock_note": site.dock_note,
                "active": site.active,
            }
        except Refusal as exc:
            return exc.envelope()

    @tool
    def update_site(
        self,
        site_id: str,
        display_name: Optional[str] = None,
        street_address: Optional[str] = None,
        dock_note: Optional[str] = _OMIT,
        active: Optional[bool] = None,
    ) -> dict:
        """Update a site's display fields and active flag; site_id and participant_id never change.

        Args:
            site_id: Existing site business ID under BG-0142.
            display_name: New display name; omit to retain the current one.
            street_address: New address or descriptor; omit to retain the current one.
            dock_note: New dock note; pass explicit null to clear it, omit to retain the current one.
            active: New active flag; omit to retain. Setting false blocks new drafts and exports for the site
                but leaves sent requests, received confirmations and determinations unchanged.

        Returns:
            The updated site row with site_id, participant_id, display_name, street_address, dock_note and active.
        """
        try:
            target_id = _check_text(site_id, "site_id", max_length=64)
            site = self.config.sites.get(target_id or "")
            if site is None:
                raise Refusal("unknown_site", "The site_id does not exist under BG-0142.", "site_id")
            updates: Dict[str, object] = {}
            if display_name is not None:
                updates["display_name"] = _check_text(display_name, "display_name", max_length=200)
            if street_address is not None:
                updates["street_address"] = _check_text(street_address, "street_address", max_length=300)
            if dock_note is not _OMIT:
                updates["dock_note"] = _check_text(dock_note, "dock_note", allow_none=True, max_length=500)
            if active is not None:
                updates["active"] = _check_bool(active, "active", default=site.active)
            if not updates:
                raise Refusal(
                    "no_fields_to_update",
                    "Provide at least one of display_name, street_address, dock_note or active.",
                    "site_id",
                )
            payload = site.model_dump()
            payload.update(updates)
            updated = Site(**payload)
            self.config.sites[site.site_id] = updated
            return {
                "site_id": updated.site_id,
                "participant_id": updated.participant_id,
                "display_name": updated.display_name,
                "street_address": updated.street_address,
                "dock_note": updated.dock_note,
                "active": updated.active,
            }
        except Refusal as exc:
            return exc.envelope()

    @tool
    def set_container_set(
        self,
        site_id: str,
        container_type: str,
        container_count: int,
        placement_note: Optional[str],
        effective_from: Annotated[str, Field(json_schema_extra={"format": "date"})],
    ) -> dict:
        """Create or replace the on-site container set identified by site and container type.

        Args:
            site_id: Site under BG-0142 that owns the set.
            container_type: Container type; only 64G_TOTER is accepted, with a 225 lb per-container limit.
            container_count: On-hand count, an integer of at least 1.
            placement_note: Placement or sorting-guide note; pass explicit null when none applies.
            effective_from: YYYY-MM-DD calendar date in America/New_York when the set took effect; inside the
                2026-07-01 through 2027-06-30 program year and not later than the current local date.

        Returns:
            The stored container set with site_id, container_type, container_count, placement_note and
            effective_from. Exported request versions keep their original values.
        """
        try:
            target_id = _check_text(site_id, "site_id", max_length=64)
            if self.config.sites.get(target_id or "") is None:
                raise Refusal("unknown_site", "The site_id does not exist under BG-0142.", "site_id")
            if not isinstance(container_type, str) or container_type not in CONTAINER_LIMITS:
                raise Refusal(
                    "unsupported_container_type",
                    f"container_type must be one of {sorted(CONTAINER_LIMITS)}.",
                    "container_type",
                )
            count = _check_int(container_count, "container_count", minimum=1)
            note = _check_text(placement_note, "placement_note", allow_none=True, max_length=500)
            effective = _parse_date(effective_from, "effective_from")
            if effective < PROGRAM_YEAR_START or effective > PROGRAM_YEAR_END:
                raise Refusal(
                    "invalid_effective_from",
                    "effective_from must fall inside the 2026-07-01 through 2027-06-30 program year.",
                    "effective_from",
                )
            if effective > self._local_today():
                raise Refusal(
                    "invalid_effective_from",
                    "effective_from must not be later than the current date in America/New_York.",
                    "effective_from",
                )
            record = ContainerSet(
                site_id=target_id or "",
                container_type=container_type,
                container_count=count,
                placement_note=note,
                effective_from=(effective_from or "").strip(),
            )
            self.config.container_sets[f"{record.site_id}|{record.container_type}"] = record
            return self._container_set_payload(record)
        except Refusal as exc:
            return exc.envelope()

    @tool
    def set_diversion_target(
        self,
        site_id: str,
        period_start: Annotated[str, Field(json_schema_extra={"format": "date"})],
        target_weight_lb: int,
    ) -> dict:
        """Set the coordinator's internal per-site, per-program-month pounds goal.

        Args:
            site_id: Site under BG-0142 whose target is set.
            period_start: First day of a 2026-07 through 2027-06 program month, in YYYY-MM-01 form.
            target_weight_lb: Nonnegative integer pound goal, net of tare.

        Returns:
            The stored target with site_id, period_start, derived inclusive period_end and target_weight_lb.
            The target is local tracking only and never changes city credited pounds.
        """
        try:
            target_id = _check_text(site_id, "site_id", max_length=64)
            if self.config.sites.get(target_id or "") is None:
                raise Refusal("unknown_site", "The site_id does not exist under BG-0142.", "site_id")
            start = _parse_date(period_start, "period_start")
            period_end = None
            for period in self.config.program_periods.values():
                if period.period_start == start.isoformat():
                    period_end = period.period_end
                    break
            if period_end is None:
                raise Refusal(
                    "invalid_period",
                    "period_start must be the first day of a 2026-27 program month, for example 2026-07-01.",
                    "period_start",
                )
            weight = _check_int(target_weight_lb, "target_weight_lb", minimum=0)
            record = DiversionTarget(
                site_id=target_id or "",
                period_start=start.isoformat(),
                period_end=period_end,
                target_weight_lb=weight,
            )
            self.config.diversion_targets[f"{record.site_id}|{record.period_start}"] = record
            return self._target_payload(record)
        except Refusal as exc:
            return exc.envelope()

    # -- drafts -------------------------------------------------------------

    @tool
    def save_collection_request_draft(
        self,
        site_id: str,
        requested_window_start: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        requested_window_end: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        container_type: str,
        container_count: int,
        estimated_weight_lb: int,
        notes: Optional[str],
        draft_id: Optional[str] = None,
        target_collection_request_id: Optional[str] = None,
    ) -> dict:
        """Create or edit an unsent collection-request draft for a new pickup or a superseding version.

        Args:
            site_id: Active site under BG-0142 for the requested pickup.
            requested_window_start: Timezone-aware window start; later than current_time.
            requested_window_end: Timezone-aware window end; after the start and on the same America/New_York day.
            container_type: Container type; only 64G_TOTER is accepted.
            container_count: Containers to service, at least 1 and no more than the site's on-hand count.
            estimated_weight_lb: Store estimate in integer pounds net of tare, up to count x 225 lb.
            notes: Free-text remark; pass explicit null when none applies, blank is normalized to null.
            draft_id: Existing draft to update; omit to create a new draft.
            target_collection_request_id: Request whose current version the draft would supersede; null or
                omitted for a new request. Omitted on an update clears any stored target.

        Returns:
            The stored draft with draft_id, target_collection_request_id, site, window, container values, notes
            and created_at/updated_at. Drafts are local only and never visible to ReedyRiver Hauling.
        """
        try:
            site_key = _check_text(site_id, "site_id", max_length=64) or ""
            start_raw = _check_text(requested_window_start, "requested_window_start", max_length=64) or ""
            end_raw = _check_text(requested_window_end, "requested_window_end", max_length=64) or ""
            if not isinstance(container_type, str) or container_type not in CONTAINER_LIMITS:
                raise Refusal(
                    "unsupported_container_type",
                    f"container_type must be one of {sorted(CONTAINER_LIMITS)}.",
                    "container_type",
                )
            count = _check_int(container_count, "container_count", minimum=1)
            weight = _check_int(estimated_weight_lb, "estimated_weight_lb", minimum=0)
            note = _check_text(notes, "notes", allow_none=True, max_length=1000)
            self._validate_window(start_raw, end_raw)
            self._validate_request_values(site_key, container_type, count, weight)

            target: Optional[str] = None
            if target_collection_request_id is not None:
                target = _check_text(target_collection_request_id, "target_collection_request_id", max_length=64)
                current = self._current_request(target or "")
                if current is None:
                    raise Refusal(
                        "unknown_collection_request",
                        "target_collection_request_id must identify a request this store has already exported.",
                        "target_collection_request_id",
                    )
                if current.request_status == "CANCELLED":
                    raise Refusal(
                        "request_cancelled",
                        f"Collection request {target} is cancelled and cannot receive a further version.",
                        "target_collection_request_id",
                    )
                if self._pickup_recorded(target or ""):
                    raise Refusal(
                        "request_serviced",
                        f"Collection request {target} already has a received service confirmation; draft a new request instead.",
                        "target_collection_request_id",
                    )

            existing: Optional[CollectionRequestDraft] = None
            if draft_id is not None:
                draft_key = _check_text(draft_id, "draft_id", max_length=64) or ""
                existing = self.config.collection_request_drafts.get(draft_key)
                if existing is None:
                    raise Refusal("unknown_draft", "The draft_id does not identify an active draft.", "draft_id")

            if existing is None:
                new_id, new_seq = self._next_draft_id()
                record = CollectionRequestDraft(
                    draft_id=new_id,
                    target_collection_request_id=target,
                    site_id=site_key,
                    requested_window_start=start_raw.strip(),
                    requested_window_end=end_raw.strip(),
                    container_type=container_type,
                    container_count=count,
                    estimated_weight_lb=weight,
                    notes=note,
                    created_at=self.config.current_time,
                    updated_at=self.config.current_time,
                )
                self.config.draft_seq = new_seq
                self.config.collection_request_drafts[record.draft_id] = record
                return self._draft_payload(record)

            record = CollectionRequestDraft(
                draft_id=existing.draft_id,
                target_collection_request_id=target,
                site_id=site_key,
                requested_window_start=start_raw.strip(),
                requested_window_end=end_raw.strip(),
                container_type=container_type,
                container_count=count,
                estimated_weight_lb=weight,
                notes=note,
                created_at=existing.created_at,
                updated_at=self.config.current_time,
            )
            self.config.collection_request_drafts[record.draft_id] = record
            return self._draft_payload(record)
        except Refusal as exc:
            return exc.envelope()

    @tool
    def list_collection_request_drafts(
        self,
        draft_id: Optional[str] = None,
        site_id: Optional[str] = None,
    ) -> dict:
        """List active unsent collection-request drafts before exporting them.

        Args:
            draft_id: Optional draft ID filter.
            site_id: Optional site ID filter.

        Returns:
            A dict with a "drafts" list ordered by draft_id; each row carries draft_id, target_collection_request_id,
            site, requested window, container type and count, estimated pounds, notes and created_at/updated_at.
        """
        try:
            if draft_id is not None and not isinstance(draft_id, str):
                raise Refusal("invalid_argument", "draft_id must be a string.", "draft_id")
            if site_id is not None and not isinstance(site_id, str):
                raise Refusal("invalid_argument", "site_id must be a string.", "site_id")
            rows = sorted(self.config.collection_request_drafts.values(), key=lambda d: d.draft_id)
            return {
                "drafts": [
                    self._draft_payload(d)
                    for d in rows
                    if (draft_id is None or d.draft_id == draft_id) and (site_id is None or d.site_id == site_id)
                ]
            }
        except Refusal as exc:
            return exc.envelope()

    @tool
    def discard_collection_request_draft(self, draft_id: str) -> dict:
        """Delete an unsent draft that is no longer wanted; nothing is transmitted.

        Args:
            draft_id: Draft to delete, as returned by save_collection_request_draft.

        Returns:
            A dict with discarded true and the draft_id that was removed; the draft is not retained and no
            collection-request wire is sent.
        """
        try:
            key = _check_text(draft_id, "draft_id", max_length=64) or ""
            if key not in self.config.collection_request_drafts:
                raise Refusal("unknown_draft", "The draft_id does not identify an active draft.", "draft_id")
            del self.config.collection_request_drafts[key]
            return {"discarded": True, "draft_id": key}
        except Refusal as exc:
            return exc.envelope()

    # -- collection request export and readback -----------------------------

    @tool
    def export_collection_request(
        self,
        draft_id: Optional[str] = None,
        collection_request_id: Optional[str] = None,
        cancel: Optional[bool] = False,
    ) -> dict:
        """Export the next collection-request wire to ReedyRiver Hauling through the declared handoff.

        Args:
            draft_id: Draft to export, for a new request or a superseding correction or reschedule; omit when
                cancelling.
            collection_request_id: Existing request to cancel; omit when exporting a draft.
            cancel: When true, emit a CANCELLED version of collection_request_id copying its current values.
                Default false. Cancellation stays allowed while the site is blocked or the window has passed.

        Returns:
            The exported wire object with collection_request_id, version, supersedes_version, participant_id,
            site, requested window, container values, notes and request_status. A new object starts at version 1
            REQUESTED; a superseding version is RESCHEDULED; cancellation is terminal.
        """
        try:
            cancel_flag = _check_bool(cancel, "cancel", default=False)
            draft_key: Optional[str] = None
            request_key: Optional[str] = None
            if draft_id is not None:
                draft_key = _check_text(draft_id, "draft_id", max_length=64)
            if collection_request_id is not None:
                request_key = _check_text(collection_request_id, "collection_request_id", max_length=64)

            if cancel_flag:
                if draft_key is not None:
                    raise Refusal(
                        "invalid_arguments",
                        "Pass collection_request_id with cancel=true; draft_id is not used for cancellation.",
                        "draft_id",
                    )
                if request_key is None:
                    raise Refusal(
                        "invalid_arguments",
                        "collection_request_id is required when cancel=true.",
                        "collection_request_id",
                    )
                current = self._current_request(request_key)
                if current is None:
                    raise Refusal(
                        "unknown_collection_request",
                        "The collection_request_id has not been exported by this store.",
                        "collection_request_id",
                    )
                if current.request_status == "CANCELLED":
                    raise Refusal(
                        "already_cancelled",
                        f"Collection request {request_key} is already cancelled at version {current.version}.",
                        "collection_request_id",
                    )
                if self._pickup_recorded(request_key):
                    raise Refusal(
                        "request_serviced",
                        f"Collection request {request_key} already has a received service confirmation and cannot be cancelled.",
                        "collection_request_id",
                    )
                record = CollectionRequestVersion(
                    collection_request_id=current.collection_request_id,
                    version=current.version + 1,
                    supersedes_version=current.version,
                    participant_id=PARTICIPANT_ID,
                    site_id=current.site_id,
                    requested_window_start=current.requested_window_start,
                    requested_window_end=current.requested_window_end,
                    container_type=current.container_type,
                    container_count=current.container_count,
                    estimated_weight_lb=current.estimated_weight_lb,
                    notes=current.notes,
                    request_status="CANCELLED",
                    sent_at=self.config.current_time,
                )
                self.config.collection_requests[
                    f"{record.collection_request_id}|{record.version}"
                ] = record
                return self._request_wire(record)

            if draft_key is None:
                raise Refusal(
                    "invalid_arguments",
                    "draft_id is required unless cancel=true.",
                    "draft_id",
                )
            if request_key is not None:
                raise Refusal(
                    "invalid_arguments",
                    "Do not pass collection_request_id unless cancel=true.",
                    "collection_request_id",
                )
            draft = self.config.collection_request_drafts.get(draft_key)
            if draft is None:
                raise Refusal("unknown_draft", "The draft_id does not identify an active draft.", "draft_id")
            self._validate_window(draft.requested_window_start, draft.requested_window_end)
            self._validate_request_values(
                draft.site_id, draft.container_type, draft.container_count, draft.estimated_weight_lb
            )
            blocking = self._gate_blocking_site(draft.site_id)
            if blocking is not None:
                raise Refusal(
                    "re_sort_required",
                    f"Site {draft.site_id} has a current {blocking.intake_outcome} service confirmation "
                    f"{blocking.service_confirmation_id} version {blocking.version} without a matching re-sort record.",
                    "site_id",
                )

            if draft.target_collection_request_id is not None:
                target_id = draft.target_collection_request_id
                current = self._current_request(target_id)
                if current is None:
                    raise Refusal(
                        "unknown_collection_request",
                        "target_collection_request_id no longer identifies an exported request.",
                        "target_collection_request_id",
                    )
                if current.request_status == "CANCELLED":
                    raise Refusal(
                        "request_cancelled",
                        f"Collection request {target_id} is cancelled and cannot receive a further version.",
                        "target_collection_request_id",
                    )
                if self._pickup_recorded(target_id):
                    raise Refusal(
                        "request_serviced",
                        f"Collection request {target_id} already has a received service confirmation; export a new request instead.",
                        "target_collection_request_id",
                    )
                new_id = target_id
                new_version = current.version + 1
                new_supersedes: Optional[int] = current.version
                status = "RESCHEDULED"
                new_seq = self.config.request_seq
            else:
                new_id, new_seq = self._next_request_id()
                new_version = 1
                new_supersedes = None
                status = "REQUESTED"

            record = CollectionRequestVersion(
                collection_request_id=new_id,
                version=new_version,
                supersedes_version=new_supersedes,
                participant_id=PARTICIPANT_ID,
                site_id=draft.site_id,
                requested_window_start=draft.requested_window_start,
                requested_window_end=draft.requested_window_end,
                container_type=draft.container_type,
                container_count=draft.container_count,
                estimated_weight_lb=draft.estimated_weight_lb,
                notes=draft.notes,
                request_status=status,
                sent_at=self.config.current_time,
            )
            self.config.request_seq = new_seq
            self.config.collection_requests[f"{record.collection_request_id}|{record.version}"] = record
            del self.config.collection_request_drafts[draft.draft_id]
            return self._request_wire(record)
        except Refusal as exc:
            return exc.envelope()

    @tool
    def list_collection_requests(
        self,
        collection_request_id: Optional[str] = None,
        site_id: Optional[str] = None,
        current_only: Optional[bool] = False,
        limit: Optional[int] = 50,
        offset: Optional[int] = 0,
    ) -> dict:
        """List every sent collection-request version with all wire values and currentness.

        Args:
            collection_request_id: Optional request business ID filter.
            site_id: Optional site ID filter.
            current_only: When true, return only the highest version of each request ID. Default false.
            limit: Maximum rows to return. Default 50.
            offset: Rows to skip. Default 0.

        Returns:
            A dict with a "requests" list ordered by collection_request_id and version, each row carrying the full
            wire payload plus sent_at and is_current, and total/limit/offset for paging. All versions stay readable.
        """
        try:
            if collection_request_id is not None and not isinstance(collection_request_id, str):
                raise Refusal("invalid_argument", "collection_request_id must be a string.", "collection_request_id")
            if site_id is not None and not isinstance(site_id, str):
                raise Refusal("invalid_argument", "site_id must be a string.", "site_id")
            only_current = _check_bool(current_only, "current_only", default=False)
            page_limit, page_offset = _check_page(limit, offset)
            rows = sorted(
                self.config.collection_requests.values(),
                key=lambda r: (r.collection_request_id, r.version),
            )
            top: Dict[str, int] = {}
            for row in rows:
                top[row.collection_request_id] = max(top.get(row.collection_request_id, 0), row.version)
            selected = [
                r
                for r in rows
                if (collection_request_id is None or r.collection_request_id == collection_request_id)
                and (site_id is None or r.site_id == site_id)
                and (not only_current or r.version == top[r.collection_request_id])
            ]
            page = selected[page_offset : page_offset + page_limit]
            output = []
            for row in page:
                payload = self._request_wire(row)
                payload["sent_at"] = row.sent_at
                payload["is_current"] = row.version == top[row.collection_request_id]
                output.append(payload)
            return {
                "requests": output,
                "total": len(selected),
                "limit": page_limit,
                "offset": page_offset,
            }
        except Refusal as exc:
            return exc.envelope()

    # -- service confirmations ----------------------------------------------

    @tool
    def import_service_confirmation(
        self,
        service_confirmation_id: str,
        version: int,
        supersedes_version: Optional[int],
        collection_request_id: str,
        collection_request_version: int,
        site_id: str,
        pickup_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        containers_picked_up: int,
        net_weight_lb: int,
        contamination_pct: float,
        destination_facility_id: str,
        intake_outcome: Optional[Literal["ACCEPTED", "DOWNGRADED", "REJECTED"]],
        intake_reason_code: Optional[
            Literal[
                "CONTAMINATION_OVER_LIMIT",
                "PROHIBITED_MATERIAL",
                "OVER_CAPACITY",
                "WEIGHT_OUT_OF_TOLERANCE",
            ]
        ],
    ) -> dict:
        """Receive one hauler service-confirmation version verbatim from ReedyRiver Hauling.

        Args:
            service_confirmation_id: Confirmation business ID.
            version: Version starting at 1 and increasing by exactly 1 for each correction.
            supersedes_version: Null at version 1; otherwise the immediately preceding version.
            collection_request_id: Request business ID the hauler acted on; must already be exported here.
            collection_request_version: Exact sent request version the hauler acted on.
            site_id: Serviced site; must equal that request version's site.
            pickup_at: Timezone-aware pickup instant, on or after the request version's send instant and not
                later than current_time.
            containers_picked_up: Containers picked up; need not match the requested count.
            net_weight_lb: Hauler truck-scale integer pounds net of tare.
            contamination_pct: Hauler visual estimate, 0.0 to 100.0 with one decimal place.
            destination_facility_id: Held facility reference ID, such as FAC-BCC-01.
            intake_outcome: Null until the facility decision reaches the hauler; then ACCEPTED, DOWNGRADED
                or REJECTED.
            intake_reason_code: Null for ACCEPTED or when the outcome is null; otherwise
                CONTAMINATION_OVER_LIMIT, PROHIBITED_MATERIAL, OVER_CAPACITY or WEIGHT_OUT_OF_TOLERANCE.

        Returns:
            The stored flat confirmation with every wire key plus received_at. Use the ID and version to record a
            re-sort when the outcome is DOWNGRADED or REJECTED; the highest version is current.
        """
        try:
            sc_id = _check_text(service_confirmation_id, "service_confirmation_id", max_length=64) or ""
            ver = _check_int(version, "version", minimum=1)
            supersedes: Optional[int] = None
            if supersedes_version is not None:
                supersedes = _check_int(supersedes_version, "supersedes_version", minimum=1)
            req_id = _check_text(collection_request_id, "collection_request_id", max_length=64) or ""
            req_ver = _check_int(collection_request_version, "collection_request_version", minimum=1)
            site_key = _check_text(site_id, "site_id", max_length=64) or ""
            pickup = _parse_datetime(pickup_at, "pickup_at")
            containers = _check_int(containers_picked_up, "containers_picked_up", minimum=0)
            weight = _check_int(net_weight_lb, "net_weight_lb", minimum=0)
            pct = _check_pct(contamination_pct, "contamination_pct")
            facility = _check_text(destination_facility_id, "destination_facility_id", max_length=64) or ""
            outcome: Optional[str] = None
            if intake_outcome is not None:
                if not isinstance(intake_outcome, str) or intake_outcome not in INTAKE_OUTCOMES:
                    raise Refusal(
                        "invalid_intake_outcome",
                        f"intake_outcome must be null or one of {list(INTAKE_OUTCOMES)}.",
                        "intake_outcome",
                    )
                outcome = intake_outcome
            reason: Optional[str] = None
            if intake_reason_code is not None:
                if not isinstance(intake_reason_code, str) or intake_reason_code not in INTAKE_REASONS:
                    raise Refusal(
                        "invalid_intake_reason_code",
                        f"intake_reason_code must be null or one of {list(INTAKE_REASONS)}.",
                        "intake_reason_code",
                    )
                reason = intake_reason_code
            if outcome in ("DOWNGRADED", "REJECTED"):
                if reason is None:
                    raise Refusal(
                        "invalid_intake_reason_code",
                        "intake_reason_code is required when intake_outcome is DOWNGRADED or REJECTED.",
                        "intake_reason_code",
                    )
            elif reason is not None:
                raise Refusal(
                    "invalid_intake_reason_code",
                    "intake_reason_code must be null when intake_outcome is null or ACCEPTED.",
                    "intake_reason_code",
                )

            request = self.config.collection_requests.get(f"{req_id}|{req_ver}")
            if request is None:
                raise Refusal(
                    "unknown_collection_request",
                    f"Collection request {req_id} version {req_ver} has not been exported by this store.",
                    "collection_request_version",
                )
            if request.site_id != site_key:
                raise Refusal(
                    "site_mismatch",
                    f"Collection request {req_id} version {req_ver} is for site {request.site_id}.",
                    "site_id",
                )
            reference = self.config.program_references.get(facility)
            if reference is None or reference.reference_type != "FACILITY":
                raise Refusal(
                    "unknown_facility_reference",
                    "destination_facility_id must be a facility reference this store holds.",
                    "destination_facility_id",
                )
            sent_at = _parse_datetime(request.sent_at, "sent_at")
            if pickup < sent_at:
                raise Refusal(
                    "pickup_before_request",
                    f"pickup_at must be on or after the request version's send instant {request.sent_at}.",
                    "pickup_at",
                )
            if pickup > self._now():
                raise Refusal(
                    "pickup_in_future",
                    "pickup_at must not be later than current_time.",
                    "pickup_at",
                )

            existing = [
                r
                for r in self.config.service_confirmations.values()
                if r.service_confirmation_id == sc_id
            ]
            versions = sorted(r.version for r in existing)
            if ver in versions:
                stored = next(r for r in existing if r.version == ver)
                same = self._confirmation_wire(stored) == {
                    "service_confirmation_id": sc_id,
                    "version": ver,
                    "supersedes_version": supersedes,
                    "collection_request_id": req_id,
                    "collection_request_version": req_ver,
                    "site_id": site_key,
                    "pickup_at": (pickup_at or "").strip() if isinstance(pickup_at, str) else pickup_at,
                    "containers_picked_up": containers,
                    "net_weight_lb": weight,
                    "contamination_pct": pct,
                    "destination_facility_id": facility,
                    "intake_outcome": outcome,
                    "intake_reason_code": reason,
                }
                if same:
                    raise Refusal(
                        "duplicate_import",
                        f"Service confirmation {sc_id} version {ver} has already been received with identical values.",
                        "service_confirmation_id",
                    )
                raise Refusal(
                    "version_conflict",
                    f"Service confirmation {sc_id} version {ver} was already received with different values; "
                    "received wire values are never overwritten.",
                    "service_confirmation_id",
                )
            self._check_version_chain(versions, ver, supersedes, "Service confirmation", sc_id)

            record = ReceivedServiceConfirmation(
                service_confirmation_id=sc_id,
                version=ver,
                supersedes_version=supersedes,
                collection_request_id=req_id,
                collection_request_version=req_ver,
                site_id=site_key,
                pickup_at=(pickup_at or "").strip() if isinstance(pickup_at, str) else str(pickup_at),
                containers_picked_up=containers,
                net_weight_lb=weight,
                contamination_pct=pct,
                destination_facility_id=facility,
                intake_outcome=outcome,
                intake_reason_code=reason,
                received_at=self.config.current_time,
            )
            self.config.service_confirmations[f"{sc_id}|{ver}"] = record
            return self._confirmation_response(record)
        except Refusal as exc:
            return exc.envelope()

    @tool
    def list_service_confirmations(
        self,
        service_confirmation_id: Optional[str] = None,
        site_id: Optional[str] = None,
        collection_request_id: Optional[str] = None,
        current_only: Optional[bool] = False,
        limit: Optional[int] = 50,
        offset: Optional[int] = 0,
    ) -> dict:
        """List received service-confirmation versions with wire values, currentness and discrepancies.

        Args:
            service_confirmation_id: Optional confirmation business ID filter.
            site_id: Optional site ID filter.
            collection_request_id: Optional request ID filter.
            current_only: When true, return only the highest version of each confirmation ID. Default false.
            limit: Maximum rows to return. Default 50.
            offset: Rows to skip. Default 0.

        Returns:
            A dict with a "confirmations" list ordered by ID and version; rows carry every wire key plus
            received_at, is_current and discrepancy_flags, with total/limit/offset for paging.
        """
        try:
            for name, value in (
                ("service_confirmation_id", service_confirmation_id),
                ("site_id", site_id),
                ("collection_request_id", collection_request_id),
            ):
                if value is not None and not isinstance(value, str):
                    raise Refusal("invalid_argument", f"{name} must be a string.", name)
            only_current = _check_bool(current_only, "current_only", default=False)
            page_limit, page_offset = _check_page(limit, offset)
            rows = sorted(
                self.config.service_confirmations.values(),
                key=lambda r: (r.service_confirmation_id, r.version),
            )
            top: Dict[str, int] = {}
            for row in rows:
                top[row.service_confirmation_id] = max(top.get(row.service_confirmation_id, 0), row.version)
            selected = [
                r
                for r in rows
                if (service_confirmation_id is None or r.service_confirmation_id == service_confirmation_id)
                and (site_id is None or r.site_id == site_id)
                and (collection_request_id is None or r.collection_request_id == collection_request_id)
                and (not only_current or r.version == top[r.service_confirmation_id])
            ]
            page = selected[page_offset : page_offset + page_limit]
            output = []
            for row in page:
                payload = self._confirmation_response(row, self._discrepancy_flags(row))
                payload["is_current"] = row.version == top[row.service_confirmation_id]
                output.append(payload)
            return {
                "confirmations": output,
                "total": len(selected),
                "limit": page_limit,
                "offset": page_offset,
            }
        except Refusal as exc:
            return exc.envelope()

    # -- re-sort evidence ---------------------------------------------------

    @tool
    def record_site_re_sort(
        self,
        site_id: str,
        service_confirmation_id: str,
        service_confirmation_version: int,
        containers_re_sorted: int,
        corrective_action: str,
        completed_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
    ) -> dict:
        """Record the store's re-sort evidence after a DOWNGRADED or REJECTED intake outcome.

        Args:
            site_id: Site under BG-0142 where the re-sort occurred; must be the confirmation's site.
            service_confirmation_id: Triggering confirmation business ID.
            service_confirmation_version: Current received version of that confirmation.
            containers_re_sorted: Containers re-sorted, an integer of at least 1.
            corrective_action: Free-text action, such as signage, produce-sticker removal, staff briefing or a
                bagging change.
            completed_at: Timezone-aware completion instant, on or after the confirmation's pickup instant and
                not later than current_time.

        Returns:
            The stored re-sort record with re_sort_id, site, triggering confirmation ID and version, copied
            contamination_pct, containers, action and recorded_at/voided_at. It clears the site export gate
            while non-void.
        """
        try:
            site_key = _check_text(site_id, "site_id", max_length=64) or ""
            sc_id = _check_text(service_confirmation_id, "service_confirmation_id", max_length=64) or ""
            sc_ver = _check_int(service_confirmation_version, "service_confirmation_version", minimum=1)
            containers = _check_int(containers_re_sorted, "containers_re_sorted", minimum=1)
            action = _check_text(corrective_action, "corrective_action", max_length=1000) or ""
            completed = _parse_datetime(completed_at, "completed_at")
            if site_key not in self.config.sites:
                raise Refusal("unknown_site", "The site_id does not exist under BG-0142.", "site_id")
            confirmation = self.config.service_confirmations.get(f"{sc_id}|{sc_ver}")
            if confirmation is None:
                raise Refusal(
                    "unknown_service_confirmation",
                    f"Service confirmation {sc_id} version {sc_ver} has not been received.",
                    "service_confirmation_version",
                )
            current = self._current_confirmation(sc_id)
            if current is None or current.version != sc_ver:
                latest = current.version if current is not None else 0
                raise Refusal(
                    "stale_confirmation_version",
                    f"Service confirmation {sc_id} is current at version {latest}; answer the current version.",
                    "service_confirmation_version",
                )
            if confirmation.intake_outcome not in ("DOWNGRADED", "REJECTED") or confirmation.intake_reason_code is None:
                raise Refusal(
                    "confirmation_not_contaminated",
                    f"Service confirmation {sc_id} version {sc_ver} does not record a DOWNGRADED or REJECTED outcome.",
                    "service_confirmation_id",
                )
            if confirmation.site_id != site_key:
                raise Refusal(
                    "site_mismatch",
                    f"Service confirmation {sc_id} version {sc_ver} belongs to site {confirmation.site_id}.",
                    "site_id",
                )
            pickup = _parse_datetime(confirmation.pickup_at, "pickup_at")
            if completed < pickup:
                raise Refusal(
                    "invalid_completed_at",
                    f"completed_at must be on or after the confirmation pickup instant {confirmation.pickup_at}.",
                    "completed_at",
                )
            if completed > self._now():
                raise Refusal(
                    "invalid_completed_at",
                    "completed_at must not be later than current_time.",
                    "completed_at",
                )
            for existing in self.config.site_re_sorts.values():
                if (
                    existing.service_confirmation_id == sc_id
                    and existing.service_confirmation_version == sc_ver
                    and existing.voided_at is None
                ):
                    raise Refusal(
                        "re_sort_exists",
                        "A non-void re-sort already exists for this confirmation ID and version.",
                        "service_confirmation_id",
                    )
            new_id, new_seq = self._next_re_sort_id()
            record = SiteReSortRecord(
                re_sort_id=new_id,
                site_id=site_key,
                service_confirmation_id=sc_id,
                service_confirmation_version=sc_ver,
                contamination_pct=confirmation.contamination_pct,
                containers_re_sorted=containers,
                corrective_action=action,
                completed_at=(completed_at or "").strip() if isinstance(completed_at, str) else str(completed_at),
                recorded_at=self.config.current_time,
                voided_at=None,
            )
            self.config.re_sort_seq = new_seq
            self.config.site_re_sorts[record.re_sort_id] = record
            return self._re_sort_payload(record)
        except Refusal as exc:
            return exc.envelope()

    @tool
    def void_site_re_sort(self, re_sort_id: str) -> dict:
        """Void a mistakenly recorded re-sort without deleting it, reopening the site gate when applicable.

        Args:
            re_sort_id: Re-sort record to void, as returned by record_site_re_sort.

        Returns:
            The re-sort record with all fields and voided_at set to current_time; a voided record stays readable
            and no longer clears the site's contamination gate.
        """
        try:
            key = _check_text(re_sort_id, "re_sort_id", max_length=64) or ""
            record = self.config.site_re_sorts.get(key)
            if record is None:
                raise Refusal("unknown_re_sort", "The re_sort_id does not identify a re-sort record.", "re_sort_id")
            if record.voided_at is not None:
                raise Refusal("already_voided", "The re-sort record is already void.", "re_sort_id")
            payload = record.model_dump()
            payload["voided_at"] = self.config.current_time
            updated = SiteReSortRecord(**payload)
            self.config.site_re_sorts[key] = updated
            return self._re_sort_payload(updated)
        except Refusal as exc:
            return exc.envelope()

    @tool
    def list_site_re_sorts(
        self,
        re_sort_id: Optional[str] = None,
        site_id: Optional[str] = None,
        service_confirmation_id: Optional[str] = None,
        limit: Optional[int] = 50,
        offset: Optional[int] = 0,
    ) -> dict:
        """List re-sort records, including voided history, to verify the site contamination gate.

        Args:
            re_sort_id: Optional re-sort ID filter.
            site_id: Optional site ID filter.
            service_confirmation_id: Optional triggering confirmation ID filter.
            limit: Maximum rows to return. Default 50.
            offset: Rows to skip. Default 0.

        Returns:
            A dict with a "re_sorts" list ordered by recorded_at descending; rows carry the re_sort_id, site,
            triggering confirmation ID and version, copied contamination_pct, containers, action, completed_at,
            recorded_at and voided_at, with total/limit/offset.
        """
        try:
            for name, value in (
                ("re_sort_id", re_sort_id),
                ("site_id", site_id),
                ("service_confirmation_id", service_confirmation_id),
            ):
                if value is not None and not isinstance(value, str):
                    raise Refusal("invalid_argument", f"{name} must be a string.", name)
            page_limit, page_offset = _check_page(limit, offset)
            rows = sorted(
                self.config.site_re_sorts.values(),
                key=lambda r: (_parse_datetime(r.recorded_at, "recorded_at"), r.re_sort_id),
                reverse=True,
            )
            selected = [
                r
                for r in rows
                if (re_sort_id is None or r.re_sort_id == re_sort_id)
                and (site_id is None or r.site_id == site_id)
                and (service_confirmation_id is None or r.service_confirmation_id == service_confirmation_id)
            ]
            page = selected[page_offset : page_offset + page_limit]
            return {
                "re_sorts": [self._re_sort_payload(r) for r in page],
                "total": len(selected),
                "limit": page_limit,
                "offset": page_offset,
            }
        except Refusal as exc:
            return exc.envelope()

    # -- participation determinations ---------------------------------------

    @tool
    def import_participation_determination(
        self,
        determination_id: str,
        version: int,
        supersedes_version: Optional[int],
        participant_id: str,
        site_id: str,
        period_start: Annotated[str, Field(json_schema_extra={"format": "date"})],
        period_end: Annotated[str, Field(json_schema_extra={"format": "date"})],
        tonnage_report_version: int,
        throughput_report_version: int,
        credited_weight_lb: int,
        status: Literal["ELIGIBLE", "CREDIT_ADJUSTED", "SUSPENDED"],
        reason_code: Optional[Literal["CONTAMINATION_EXCESS", "TONNAGE_MISMATCH", "MISSING_REPORT"]],
        issued_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
    ) -> dict:
        """Receive one city participation-determination version verbatim from GreenvilleOrganics.

        Args:
            determination_id: Determination business ID.
            version: Version starting at 1 and increasing by exactly 1 for each correction.
            supersedes_version: Null at version 1; otherwise the immediately preceding version.
            participant_id: Participant business ID; must be BG-0142.
            site_id: Held site under BG-0142 covered by the determination.
            period_start: First date of the program month, inclusive, YYYY-MM-DD in America/New_York.
            period_end: Last date of the same program month, inclusive.
            tonnage_report_version: Exact report version the city acted on; it need not exist locally.
            throughput_report_version: Exact facility report version the city acted on; it need not exist locally.
            credited_weight_lb: City credited integer pounds, accepted as received.
            status: ELIGIBLE, CREDIT_ADJUSTED or SUSPENDED.
            reason_code: Null only for ELIGIBLE; otherwise CONTAMINATION_EXCESS, TONNAGE_MISMATCH or
                MISSING_REPORT.
            issued_at: Timezone-aware city issuance instant, after the period and not later than current_time.

        Returns:
            The stored flat determination with every wire key plus received_at; credited pounds, status, reason
            and named report versions are shown exactly as received. The highest version is current.
        """
        try:
            det_id = _check_text(determination_id, "determination_id", max_length=64) or ""
            ver = _check_int(version, "version", minimum=1)
            supersedes: Optional[int] = None
            if supersedes_version is not None:
                supersedes = _check_int(supersedes_version, "supersedes_version", minimum=1)
            participant = _check_text(participant_id, "participant_id", max_length=64) or ""
            if participant != PARTICIPANT_ID:
                raise Refusal(
                    "invalid_participant",
                    f"participant_id must be {PARTICIPANT_ID} for this console.",
                    "participant_id",
                )
            site_key = _check_text(site_id, "site_id", max_length=64) or ""
            if site_key not in self.config.sites:
                raise Refusal("unknown_site", "The site_id does not exist under BG-0142.", "site_id")
            start = _parse_date(period_start, "period_start")
            end = _parse_date(period_end, "period_end")
            expected_end = None
            for period in self.config.program_periods.values():
                if period.period_start == start.isoformat():
                    expected_end = period.period_end
                    break
            if expected_end is None or expected_end != end.isoformat():
                raise Refusal(
                    "invalid_period",
                    "period_start and period_end must be the inclusive first and last dates of one "
                    "2026-07 through 2027-06 program month.",
                    "period_start",
                )
            tonnage_version = _check_int(tonnage_report_version, "tonnage_report_version", minimum=1)
            throughput_version = _check_int(throughput_report_version, "throughput_report_version", minimum=1)
            credited = _check_int(credited_weight_lb, "credited_weight_lb", minimum=0)
            if not isinstance(status, str) or status not in DETERMINATION_STATUSES:
                raise Refusal(
                    "invalid_status",
                    f"status must be one of {list(DETERMINATION_STATUSES)}.",
                    "status",
                )
            reason: Optional[str] = None
            if reason_code is not None:
                if not isinstance(reason_code, str) or reason_code not in DETERMINATION_REASONS:
                    raise Refusal(
                        "invalid_reason_code",
                        f"reason_code must be null or one of {list(DETERMINATION_REASONS)}.",
                        "reason_code",
                    )
                reason = reason_code
            if status == "ELIGIBLE" and reason is not None:
                raise Refusal(
                    "invalid_reason_code",
                    "reason_code must be null when status is ELIGIBLE.",
                    "reason_code",
                )
            if status != "ELIGIBLE" and reason is None:
                raise Refusal(
                    "invalid_reason_code",
                    f"reason_code is required when status is {status}.",
                    "reason_code",
                )
            issued = _parse_datetime(issued_at, "issued_at")
            boundary_day = end + timedelta(days=1)
            boundary = datetime.combine(boundary_day, time(0, 0)).replace(tzinfo=LOCAL_TZ)
            if issued < boundary:
                raise Refusal(
                    "issued_too_early",
                    "issued_at must be at or after 00:00 America/New_York on the day after period_end.",
                    "issued_at",
                )
            if issued > self._now():
                raise Refusal(
                    "issued_in_future",
                    "issued_at must not be later than current_time.",
                    "issued_at",
                )

            existing = [
                r
                for r in self.config.participation_determinations.values()
                if r.determination_id == det_id
            ]
            versions = sorted(r.version for r in existing)
            candidate = {
                "determination_id": det_id,
                "version": ver,
                "supersedes_version": supersedes,
                "participant_id": participant,
                "site_id": site_key,
                "period_start": start.isoformat(),
                "period_end": end.isoformat(),
                "tonnage_report_version": tonnage_version,
                "throughput_report_version": throughput_version,
                "credited_weight_lb": credited,
                "status": status,
                "reason_code": reason,
                "issued_at": (issued_at or "").strip() if isinstance(issued_at, str) else str(issued_at),
            }
            if ver in versions:
                stored = next(r for r in existing if r.version == ver)
                wire = self._determination_wire(stored)
                wire.pop("received_at", None)
                if wire == candidate:
                    raise Refusal(
                        "duplicate_import",
                        f"Participation determination {det_id} version {ver} has already been received with identical values.",
                        "determination_id",
                    )
                raise Refusal(
                    "version_conflict",
                    f"Participation determination {det_id} version {ver} was already received with different values; "
                    "received wire values are never overwritten.",
                    "determination_id",
                )
            self._check_version_chain(versions, ver, supersedes, "Participation determination", det_id)

            record = ReceivedParticipationDetermination(
                determination_id=det_id,
                version=ver,
                supersedes_version=supersedes,
                participant_id=participant,
                site_id=site_key,
                period_start=start.isoformat(),
                period_end=end.isoformat(),
                tonnage_report_version=tonnage_version,
                throughput_report_version=throughput_version,
                credited_weight_lb=credited,
                status=status,
                reason_code=reason,
                issued_at=candidate["issued_at"],
                received_at=self.config.current_time,
            )
            self.config.participation_determinations[f"{det_id}|{ver}"] = record
            return self._determination_wire(record)
        except Refusal as exc:
            return exc.envelope()

    @tool
    def list_participation_determinations(
        self,
        determination_id: Optional[str] = None,
        site_id: Optional[str] = None,
        period_start: Optional[Annotated[str, Field(json_schema_extra={"format": "date"})]] = None,
        current_only: Optional[bool] = False,
        limit: Optional[int] = 50,
        offset: Optional[int] = 0,
    ) -> dict:
        """List received city participation determinations with credited pounds as received.

        Args:
            determination_id: Optional determination business ID filter.
            site_id: Optional site ID filter.
            period_start: Optional program-month first-day filter, YYYY-MM-DD.
            current_only: When true, return only the highest version of each determination ID. Default false.
            limit: Maximum rows to return. Default 50.
            offset: Rows to skip. Default 0.

        Returns:
            A dict with a "determinations" list ordered by ID and version; rows carry every wire key plus
            received_at and is_current, including the named report versions, with total/limit/offset for paging.
        """
        try:
            for name, value in (
                ("determination_id", determination_id),
                ("site_id", site_id),
            ):
                if value is not None and not isinstance(value, str):
                    raise Refusal("invalid_argument", f"{name} must be a string.", name)
            if period_start is not None:
                _parse_date(period_start, "period_start")
            only_current = _check_bool(current_only, "current_only", default=False)
            page_limit, page_offset = _check_page(limit, offset)
            rows = sorted(
                self.config.participation_determinations.values(),
                key=lambda r: (r.determination_id, r.version),
            )
            top: Dict[str, int] = {}
            for row in rows:
                top[row.determination_id] = max(top.get(row.determination_id, 0), row.version)
            selected = [
                r
                for r in rows
                if (determination_id is None or r.determination_id == determination_id)
                and (site_id is None or r.site_id == site_id)
                and (period_start is None or r.period_start == period_start.strip())
                and (not only_current or r.version == top[r.determination_id])
            ]
            page = selected[page_offset : page_offset + page_limit]
            output = []
            for row in page:
                payload = self._determination_wire(row)
                payload["is_current"] = row.version == top[row.determination_id]
                output.append(payload)
            return {
                "determinations": output,
                "total": len(selected),
                "limit": page_limit,
                "offset": page_offset,
            }
        except Refusal as exc:
            return exc.envelope()


TOOL_CLASS = BellwoodGrocers
