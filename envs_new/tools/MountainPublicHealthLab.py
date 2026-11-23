"""Mountain Public Health Laboratory rabies-testing desk (Buncombe County, North Carolina).

One operator console: import BCAC rabies test-order wires verbatim, accession the
delivered BRAIN specimen, record DFA results as drafts, and export immutable
versioned NEGATIVE/POSITIVE/UNSATISFACTORY result wires back to BCAC.
"""

import re
from datetime import datetime, timezone
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool


INITIAL_TIME = "2026-06-15T13:00:00+00:00"
OPENING_IMPORTED_AT = "2026-06-15T13:00:00Z"

SPECIES_VALUES = ("DOG", "CAT", "OTHER", "BAT")
PRIORITY_VALUES = ("ROUTINE", "PRIORITY")
STATUS_VALUES = ("ACTIVE", "VOID")
CONDITION_VALUES = (
    "ADEQUATE",
    "FORMALIN_FIXED",
    "DECOMPOSED",
    "MISSING_REQUIRED_TISSUE",
    "UNIDENTIFIABLE_TISSUE",
    "OTHER",
)
ASSESSMENT_VALUES = ("ADEQUATE", "LIMITED", "UNSUITABLE")
RESULT_VALUES = ("NEGATIVE", "POSITIVE", "UNSATISFACTORY")
MODE_VALUES = ("NEW", "CORRECTION", "VOID")
DRAFT_STATUS_VALUES = ("DRAFT", "EXPORTED", "DISCARDED")


class _Refuse(Exception):
    """Internal refusal carrying the native error envelope fields."""

    def __init__(self, code: str, message: str, field: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field

    def as_dict(self) -> dict:
        return {
            "success": False,
            "error": {"code": self.code, "message": self.message, "field": self.field},
        }


_TS_RE = re.compile(r"\A(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2}):(\d{2})(?:Z|\+00:00)\Z")


def _parse_utc(value: str, field: str) -> datetime:
    """Parse an ISO 8601 UTC timestamp with second precision."""
    if not isinstance(value, str) or not _TS_RE.match(value):
        raise _Refuse(
            "INVALID_TIMESTAMP",
            f"{field} must be an ISO 8601 UTC timestamp with second precision, "
            "for example 2026-06-15T12:30:00Z.",
            field,
        )
    try:
        return datetime.strptime(value[:19], "%Y-%m-%dT%H:%M:%S").replace(tzinfo=timezone.utc)
    except ValueError:
        raise _Refuse(
            "INVALID_TIMESTAMP",
            f"{field} {value!r} is not a real calendar date and time; supply an ISO 8601 UTC "
            "timestamp such as 2026-06-15T12:30:00Z.",
            field,
        )


def _fmt(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _allows(assessment: str, result: str) -> bool:
    """Specimen assessment gate for a reported DFA result."""
    if assessment == "ADEQUATE":
        return result in ("NEGATIVE", "POSITIVE", "UNSATISFACTORY")
    if assessment == "LIMITED":
        return result in ("POSITIVE", "UNSATISFACTORY")
    if assessment == "UNSUITABLE":
        return result == "UNSATISFACTORY"
    return False


def _order_key(test_order_id: str, version: int) -> str:
    return f"{test_order_id}#v{version}"


def _result_key(test_result_id: str, version: int) -> str:
    return f"{test_result_id}#v{version}"


SpeciesCode = Literal["DOG", "CAT", "OTHER", "BAT"]
PriorityCode = Literal["ROUTINE", "PRIORITY"]
StatusCode = Literal["ACTIVE", "VOID"]
ConditionCode = Literal[
    "ADEQUATE",
    "FORMALIN_FIXED",
    "DECOMPOSED",
    "MISSING_REQUIRED_TISSUE",
    "UNIDENTIFIABLE_TISSUE",
    "OTHER",
]
AssessmentCode = Literal["ADEQUATE", "LIMITED", "UNSUITABLE"]
ResultCode = Literal["NEGATIVE", "POSITIVE", "UNSATISFACTORY"]
ModeCode = Literal["NEW", "CORRECTION", "VOID"]
DraftStatusCode = Literal["DRAFT", "EXPORTED", "DISCARDED"]


class ReceivedRabiesTestOrderVersion(BaseModel):
    """Verbatim MPHL copy of one BCAC rabies test-order wire version."""

    test_order_id: str = Field(
        default="", description="BCAC test order business ID, e.g. RTO-2026-0005"
    )
    version: int = Field(
        default=1, ge=1, description="Wire version starting at 1; the highest version is current"
    )
    incident_id: str = Field(
        default="", description="BCAC bite-incident reference, immutable across versions"
    )
    animal_id: str = Field(
        default="", description="BCAC animal reference, immutable across versions"
    )
    species: SpeciesCode = Field(
        default="BAT", description="DOG, CAT, OTHER or BAT, stored verbatim"
    )
    specimen_type: Literal["BRAIN"] = Field(
        default="BRAIN", description="BRAIN is the only specimen type for the rabies DFA menu"
    )
    collected_at: str = Field(
        default="", description="ISO 8601 UTC specimen collection time, immutable across versions"
    )
    submitted_by: Literal["BCAC"] = Field(
        default="BCAC", description="BCAC is the only valid submitter of rabies test orders"
    )
    priority: PriorityCode = Field(default="ROUTINE", description="ROUTINE or PRIORITY")
    status: StatusCode = Field(
        default="ACTIVE", description="ACTIVE or VOID; VOID retires the order business ID"
    )
    imported_at: str = Field(default="", description="Local ISO 8601 UTC import audit time")
    is_current: bool = Field(
        default=True, description="True only for the highest stored version of this order"
    )


class SpecimenAccession(BaseModel):
    """MPHL receipt and adequacy record authorizing result entry for one order version."""

    accession_id: str = Field(default="", description="Local accession ID, e.g. ACC-2026-0001")
    test_order_id: str = Field(default="", description="BCAC test order ID accessioned")
    test_order_version: int = Field(
        default=1, ge=1, description="Exact received order version accessioned and tested"
    )
    animal_id: str = Field(default="", description="Animal reference copied from the order version")
    received_at: str = Field(
        default="", description="ISO 8601 UTC specimen receipt time, at or after collected_at"
    )
    condition_code: ConditionCode = Field(
        default="ADEQUATE", description="Local specimen condition input used to derive the assessment"
    )
    specimen_assessment: AssessmentCode = Field(
        default="ADEQUATE", description="Derived local eligibility: ADEQUATE, LIMITED or UNSUITABLE"
    )
    status: StatusCode = Field(
        default="ACTIVE", description="ACTIVE or VOID; VOID retires this accession"
    )


class RabiesResultDraft(BaseModel):
    """Editable unsent bench result; becomes an immutable wire version only on export."""

    draft_id: str = Field(default="", description="Local draft ID, e.g. DRF-2026-0001")
    mode: ModeCode = Field(default="NEW", description="NEW, CORRECTION or VOID")
    test_result_id: str = Field(
        default="", description="Lab-issued result ID, allocated for NEW and reused for amendments"
    )
    base_version: int = Field(
        default=0, ge=0, description="0 for NEW; the current exported version being amended otherwise"
    )
    test_order_id: str = Field(default="", description="Order ID copied from the accession")
    test_order_version: int = Field(
        default=1, ge=1, description="Order version actually accessioned and tested"
    )
    animal_id: str = Field(default="", description="Animal reference copied from the accession")
    accession_id: str = Field(default="", description="Local accession authorizing this result")
    result: ResultCode = Field(
        default="NEGATIVE", description="NEGATIVE, POSITIVE or UNSATISFACTORY"
    )
    completed_at: str = Field(
        default="", description="ISO 8601 UTC original result time; preserved on correction"
    )
    status: StatusCode = Field(default="ACTIVE", description="Target wire status of this draft")
    draft_status: DraftStatusCode = Field(
        default="DRAFT", description="DRAFT, EXPORTED or DISCARDED"
    )


class RabiesTestResultVersion(BaseModel):
    """Immutable outbound result wire version exported to BCAC."""

    test_result_id: str = Field(default="", description="Lab-issued result business ID")
    version: int = Field(
        default=1, ge=1, description="Wire version starting at 1; the highest version is current"
    )
    test_order_id: str = Field(default="", description="BCAC order ID named by this result")
    test_order_version: int = Field(
        default=1, ge=1, description="Order version actually accessioned and tested"
    )
    animal_id: str = Field(default="", description="Animal reference copied from the order version")
    result: ResultCode = Field(
        default="NEGATIVE", description="NEGATIVE, POSITIVE or UNSATISFACTORY"
    )
    completed_at: str = Field(
        default="", description="ISO 8601 UTC original result time; preserved on correction"
    )
    status: StatusCode = Field(default="ACTIVE", description="ACTIVE or VOID; VOID is terminal")
    exported_at: str = Field(default="", description="Local ISO 8601 UTC export audit time")
    accession_id: str = Field(default="", description="Local accession that authorized this result")
    is_current: bool = Field(
        default=True, description="True only for the highest version of this result ID"
    )


def _opening_test_orders() -> Dict[str, ReceivedRabiesTestOrderVersion]:
    """Opening inbound wire: RTO-2026-0005 v1, received by MPHL, not yet accessioned."""
    row = ReceivedRabiesTestOrderVersion(
        test_order_id="RTO-2026-0005",
        version=1,
        incident_id="BITE-2026-0021",
        animal_id="ANI-2026-0180",
        species="BAT",
        specimen_type="BRAIN",
        collected_at="2026-06-15T12:30:00Z",
        submitted_by="BCAC",
        priority="PRIORITY",
        status="ACTIVE",
        imported_at=OPENING_IMPORTED_AT,
        is_current=True,
    )
    return {_order_key(row.test_order_id, row.version): row}


class MainModel(BaseModel):
    """Complete Mountain Public Health Laboratory state."""

    current_time: str = Field(
        default=INITIAL_TIME,
        description="ISO 8601 UTC laboratory clock; every new audit timestamp is stamped from it",
    )
    test_orders: Dict[str, ReceivedRabiesTestOrderVersion] = Field(
        default_factory=_opening_test_orders,
        description="Received BCAC rabies test-order versions keyed by '<test_order_id>#v<n>'",
    )
    accessions: Dict[str, SpecimenAccession] = Field(
        default_factory=dict, description="Local specimen accessions keyed by accession_id"
    )
    result_drafts: Dict[str, RabiesResultDraft] = Field(
        default_factory=dict, description="Local result drafts keyed by draft_id"
    )
    results: Dict[str, RabiesTestResultVersion] = Field(
        default_factory=dict,
        description="Exported result versions keyed by '<test_result_id>#v<n>'",
    )
    accession_seq: int = Field(default=0, ge=0, description="Last issued ACC-2026- local sequence")
    draft_seq: int = Field(default=0, ge=0, description="Last issued DRF-2026- local sequence")
    result_seq: int = Field(default=0, ge=0, description="Last issued RTR-2026- result sequence")


DATABASE_SCHEMA = [
    ReceivedRabiesTestOrderVersion,
    SpecimenAccession,
    RabiesResultDraft,
    RabiesTestResultVersion,
    MainModel,
]


AUTHORING_POLICY = {
    "seed": [
        "/test_orders",
        "/accessions",
        "/result_drafts",
        "/results",
    ],
    "advance": [
        "/accessions",
        "/result_drafts",
        "/results",
    ],
    "protected": [
        "/test_orders/*/test_order_id",
        "/test_orders/*/version",
        "/test_orders/*/incident_id",
        "/test_orders/*/animal_id",
        "/test_orders/*/specimen_type",
        "/test_orders/*/collected_at",
        "/test_orders/*/submitted_by",
        "/accessions/*/accession_id",
        "/accessions/*/test_order_id",
        "/accessions/*/test_order_version",
        "/accessions/*/animal_id",
        "/results/*/test_result_id",
        "/results/*/version",
        "/results/*/test_order_id",
        "/results/*/test_order_version",
        "/results/*/animal_id",
        "/results/*/completed_at",
    ],
    "collections": {
        "/accessions": {"key": "accession_id", "counter": "/accession_seq"},
        "/result_drafts": {"key": "draft_id", "counter": "/draft_seq"},
    },
}


def _va_ts(value, label: str) -> datetime:
    try:
        return _parse_utc(value, label)
    except _Refuse as exc:
        raise ValueError(exc.message)


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Validate MPHL domain invariants for authored state edits (no mutation)."""
    if not isinstance(after, dict):
        raise ValueError("authoring state must be a JSON object")
    orders = after.get("test_orders") or {}
    accessions = after.get("accessions") or {}
    drafts = after.get("result_drafts") or {}
    results = after.get("results") or {}

    grouped_orders: Dict[str, List[dict]] = {}
    for key, row in orders.items():
        expected = _order_key(row.get("test_order_id"), row.get("version"))
        if key != expected:
            raise ValueError(
                f"test order record {key!r}: the record key must be '<test_order_id>#v<version>' "
                f"({expected!r})"
            )
        grouped_orders.setdefault(row.get("test_order_id"), []).append(row)

    for order_id, rows in grouped_orders.items():
        rows.sort(key=lambda row: row.get("version") or 0)
        highest = rows[-1]
        if not highest.get("is_current") or sum(1 for r in rows if r.get("is_current")) != 1:
            raise ValueError(
                f"test order {order_id}: only the highest version {highest.get('version')} may have "
                "is_current true; set is_current false on every other version"
            )
        first = rows[0]
        for row in rows:
            for field in (
                "incident_id",
                "animal_id",
                "species",
                "specimen_type",
                "collected_at",
                "submitted_by",
            ):
                if row.get(field) != first.get(field):
                    raise ValueError(
                        f"test order {order_id} version {row.get('version')}: {field} is immutable and "
                        f"must equal version {first.get('version')} value {first.get(field)!r}, "
                        f"got {row.get(field)!r}; void the order and submit a fresh test_order_id"
                    )
        void_versions = [
            r.get("version") or 0 for r in rows if r.get("status") == "VOID"
        ]
        if void_versions:
            first_void = min(void_versions)
            for row in rows:
                if (row.get("version") or 0) > first_void and row.get("status") == "ACTIVE":
                    raise ValueError(
                        f"test order {order_id} version {row.get('version')}: VOID at version "
                        f"{first_void} retires the order, so no later version may be ACTIVE; use "
                        "status VOID or leave the version out"
                    )
        for row in rows:
            collected = _va_ts(row.get("collected_at"), "collected_at")
            if collected > _va_ts(after.get("current_time"), "current_time"):
                raise ValueError(
                    f"test order {order_id} version {row.get('version')}: collected_at "
                    f"{row.get('collected_at')!r} is after current_time {after.get('current_time')!r}"
                )

    active_accession_by_order: Dict[str, str] = {}
    for key, acc in accessions.items():
        if key != acc.get("accession_id"):
            raise ValueError(
                f"accession record {key!r}: the record key must equal accession_id "
                f"{acc.get('accession_id')!r}"
            )
        order = orders.get(_order_key(acc.get("test_order_id"), acc.get("test_order_version")))
        if order is None:
            raise ValueError(
                f"accession {key}: references test order {acc.get('test_order_id')} version "
                f"{acc.get('test_order_version')} which is not stored; import that order version first"
            )
        if acc.get("animal_id") != order.get("animal_id"):
            raise ValueError(
                f"accession {key}: animal_id must be the accessioned order value "
                f"{order.get('animal_id')!r}, got {acc.get('animal_id')!r}"
            )
        if _va_ts(acc.get("received_at"), "received_at") < _va_ts(
            order.get("collected_at"), "collected_at"
        ):
            raise ValueError(
                f"accession {key}: received_at {acc.get('received_at')!r} precedes collected_at "
                f"{order.get('collected_at')!r}"
            )
        if acc.get("status") == "ACTIVE":
            okey = _order_key(acc.get("test_order_id"), acc.get("test_order_version"))
            if okey in active_accession_by_order:
                raise ValueError(
                    f"accession {key}: test order {acc.get('test_order_id')} version "
                    f"{acc.get('test_order_version')} already has ACTIVE accession "
                    f"{active_accession_by_order[okey]}; void it before recording another"
                )
            active_accession_by_order[okey] = key

    grouped_results: Dict[str, List[dict]] = {}
    current_active_by_order: Dict[str, str] = {}
    for key, row in results.items():
        expected = _result_key(row.get("test_result_id"), row.get("version"))
        if key != expected:
            raise ValueError(
                f"result record {key!r}: the record key must be '<test_result_id>#v<version>' "
                f"({expected!r})"
            )
        acc = accessions.get(row.get("accession_id"))
        if acc is None:
            raise ValueError(
                f"result {key}: accession_id {row.get('accession_id')!r} is not stored"
            )
        if (
            acc.get("test_order_id"),
            acc.get("test_order_version"),
            acc.get("animal_id"),
        ) != (
            row.get("test_order_id"),
            row.get("test_order_version"),
            row.get("animal_id"),
        ):
            raise ValueError(
                f"result {key}: test_order_id, test_order_version and animal_id must match accession "
                f"{acc.get('accession_id')} "
                f"({acc.get('test_order_id')} v{acc.get('test_order_version')} {acc.get('animal_id')})"
            )
        if row.get("status") == "ACTIVE" and not _allows(
            acc.get("specimen_assessment"), row.get("result")
        ):
            raise ValueError(
                f"result {key}: result {row.get('result')!r} is not allowed for accession "
                f"{acc.get('accession_id')} assessed {acc.get('specimen_assessment')!r}"
            )
        grouped_results.setdefault(row.get("test_result_id"), []).append(row)

    for result_id, rows in grouped_results.items():
        rows.sort(key=lambda row: row.get("version") or 0)
        highest = rows[-1]
        if not highest.get("is_current") or sum(1 for r in rows if r.get("is_current")) != 1:
            raise ValueError(
                f"result {result_id}: only the highest version {highest.get('version')} may have "
                "is_current true; set is_current false on every other version"
            )
        first = rows[0]
        for row in rows:
            for field in ("completed_at", "test_order_id", "test_order_version", "animal_id"):
                if row.get(field) != first.get(field):
                    raise ValueError(
                        f"result {result_id} version {row.get('version')}: {field} must be preserved "
                        f"across versions ({first.get(field)!r}), got {row.get(field)!r}"
                    )
        void_versions = [r.get("version") or 0 for r in rows if r.get("status") == "VOID"]
        if void_versions:
            first_void = min(void_versions)
            for row in rows:
                if (row.get("version") or 0) > first_void and row.get("status") == "ACTIVE":
                    raise ValueError(
                        f"result {result_id} version {row.get('version')}: VOID at version {first_void} "
                        "is terminal; a fresh result needs a new test_result_id at version 1"
                    )
        if highest.get("status") == "ACTIVE":
            okey = _order_key(highest.get("test_order_id"), highest.get("test_order_version"))
            if okey in current_active_by_order:
                raise ValueError(
                    f"result {result_id}: test order {highest.get('test_order_id')} version "
                    f"{highest.get('test_order_version')} already has current ACTIVE result "
                    f"{current_active_by_order[okey]}"
                )
            current_active_by_order[okey] = result_id

    for key, draft in drafts.items():
        if key != draft.get("draft_id"):
            raise ValueError(
                f"draft record {key!r}: the record key must equal draft_id {draft.get('draft_id')!r}"
            )
        acc = accessions.get(draft.get("accession_id"))
        if acc is None:
            raise ValueError(
                f"draft {key}: accession_id {draft.get('accession_id')!r} is not stored"
            )
        if (
            draft.get("test_order_id"),
            draft.get("test_order_version"),
            draft.get("animal_id"),
        ) != (
            acc.get("test_order_id"),
            acc.get("test_order_version"),
            acc.get("animal_id"),
        ):
            raise ValueError(
                f"draft {key}: test_order_id, test_order_version and animal_id must match accession "
                f"{acc.get('accession_id')}"
            )
        if draft.get("draft_status") == "DRAFT" and draft.get("mode") in ("NEW", "CORRECTION"):
            if not _allows(acc.get("specimen_assessment"), draft.get("result")):
                raise ValueError(
                    f"draft {key}: result {draft.get('result')!r} is not allowed for accession "
                    f"{acc.get('accession_id')} assessed {acc.get('specimen_assessment')!r}"
                )

    if mode == "seed":
        return

    before_orders = before.get("test_orders") or {}
    for key, row in before_orders.items():
        if orders.get(key) != row:
            raise ValueError(
                f"test order {key}: imported versions are immutable and must be preserved exactly; "
                "record a correction as a higher version instead"
            )
    before_results = before.get("results") or {}
    for key, row in before_results.items():
        if results.get(key) != row:
            raise ValueError(
                f"result {key}: exported versions are immutable and must be preserved exactly; "
                "amend with a higher version instead"
            )
    before_accessions = before.get("accessions") or {}
    for key, row in before_accessions.items():
        new = accessions.get(key)
        if new is None:
            raise ValueError(f"accession {key}: VOID the accession instead of deleting the record")
        if {k: v for k, v in row.items() if k != "status"} != {
            k: v for k, v in new.items() if k != "status"
        }:
            raise ValueError(
                f"accession {key}: only status may change; void the accession and record a new one "
                "for a different receipt, condition or assessment"
            )
        if row.get("status") == "VOID" and new.get("status") != "VOID":
            raise ValueError(f"accession {key}: status VOID is terminal and cannot be reopened")
    before_drafts = before.get("result_drafts") or {}
    for key, row in before_drafts.items():
        new = drafts.get(key)
        if new is None:
            raise ValueError(f"draft {key}: drafts are retained for readback and cannot be deleted")
        if row.get("draft_status") in ("EXPORTED", "DISCARDED") and new != row:
            raise ValueError(
                f"draft {key}: a {row.get('draft_status')} draft is closed and must be preserved "
                "exactly; create a new draft for further work"
            )
        for field in (
            "draft_id",
            "mode",
            "test_result_id",
            "base_version",
            "test_order_id",
            "test_order_version",
            "animal_id",
            "accession_id",
        ):
            if new.get(field) != row.get(field):
                raise ValueError(
                    f"draft {key}: {field} is fixed when the draft is created "
                    f"({row.get(field)!r}), got {new.get(field)!r}"
                )
        if new.get("draft_status") not in DRAFT_STATUS_VALUES:
            raise ValueError(
                f"draft {key}: draft_status must be one of {', '.join(DRAFT_STATUS_VALUES)}"
            )


class MountainPublicHealthLab:
    """Mountain Public Health Laboratory rabies-testing desk for Buncombe County."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # ------------------------------------------------------------------ helpers
    def _now(self) -> datetime:
        return _parse_utc(self.config.current_time, "current_time")

    def _now_text(self) -> str:
        return _fmt(self._now())

    def _order_versions(self, test_order_id: str) -> List[ReceivedRabiesTestOrderVersion]:
        rows = [
            row
            for row in self.config.test_orders.values()
            if row.test_order_id == test_order_id
        ]
        rows.sort(key=lambda row: row.version)
        return rows

    def _current_order(self, test_order_id: str) -> Optional[ReceivedRabiesTestOrderVersion]:
        rows = self._order_versions(test_order_id)
        return rows[-1] if rows else None

    def _result_versions(self, test_result_id: str) -> List[RabiesTestResultVersion]:
        rows = [
            row for row in self.config.results.values() if row.test_result_id == test_result_id
        ]
        rows.sort(key=lambda row: row.version)
        return rows

    def _current_result(self, test_result_id: str) -> Optional[RabiesTestResultVersion]:
        rows = self._result_versions(test_result_id)
        return rows[-1] if rows else None

    def _current_active_result_for_order(
        self, test_order_id: str, test_order_version: int
    ) -> Optional[RabiesTestResultVersion]:
        for row in self.config.results.values():
            if (
                row.is_current
                and row.status == "ACTIVE"
                and row.test_order_id == test_order_id
                and row.test_order_version == test_order_version
            ):
                return row
        return None

    def _current_active_results_for_accession(
        self, accession_id: str
    ) -> List[RabiesTestResultVersion]:
        rows = [
            row
            for row in self.config.results.values()
            if row.is_current and row.status == "ACTIVE" and row.accession_id == accession_id
        ]
        rows.sort(key=lambda row: row.test_result_id)
        return rows

    def _require_order_active_pair(self, test_order_id: str, test_order_version: int) -> None:
        named = self.config.test_orders.get(_order_key(test_order_id, test_order_version))
        if named is None:
            raise _Refuse(
                "ORDER_NOT_FOUND",
                f"No test order {test_order_id} version {test_order_version} has been imported; "
                "import the BCAC order wire first.",
                "test_order_id",
            )
        if named.status != "ACTIVE":
            raise _Refuse(
                "ORDER_RETIRED",
                f"Test order {test_order_id} version {test_order_version} is VOID; no ACTIVE result "
                "may be drafted or exported against it.",
                "test_order_id",
            )
        current = self._current_order(test_order_id)
        if current is None or current.status != "ACTIVE":
            raise _Refuse(
                "ORDER_RETIRED",
                f"The current version of test order {test_order_id} is VOID; an ACTIVE result cannot "
                "be created. Only a VOID result for an existing result may be exported.",
                "test_order_id",
            )

    def _require_accession(self, accession_id: str) -> SpecimenAccession:
        acc = self.config.accessions.get(accession_id)
        if acc is None:
            raise _Refuse(
                "ACCESSION_NOT_FOUND",
                f"No accession {accession_id} is recorded; use record_specimen_accession or "
                "list_specimen_accessions first.",
                "accession_id",
            )
        return acc

    def _require_open_draft(self, draft_id: str) -> RabiesResultDraft:
        draft = self.config.result_drafts.get(draft_id)
        if draft is None:
            raise _Refuse(
                "DRAFT_NOT_FOUND",
                f"No result draft {draft_id} exists; use create_result_draft or list_result_drafts.",
                "draft_id",
            )
        if draft.draft_status != "DRAFT":
            raise _Refuse(
                "DRAFT_NOT_OPEN",
                f"Draft {draft_id} is {draft.draft_status}; only a DRAFT draft can be changed or "
                "exported. Create a new draft instead.",
                "draft_id",
            )
        return draft

    def _alloc_accession_id(self) -> str:
        taken = set(self.config.accessions.keys())
        seq = self.config.accession_seq
        while True:
            seq += 1
            candidate = f"ACC-2026-{seq:04d}"
            if candidate not in taken:
                break
        self.config.accession_seq = seq
        return candidate

    def _alloc_draft_id(self) -> str:
        taken = set(self.config.result_drafts.keys())
        seq = self.config.draft_seq
        while True:
            seq += 1
            candidate = f"DRF-2026-{seq:04d}"
            if candidate not in taken:
                break
        self.config.draft_seq = seq
        return candidate

    def _alloc_result_id(self) -> str:
        taken = {row.test_result_id for row in self.config.results.values()}
        taken.update(draft.test_result_id for draft in self.config.result_drafts.values())
        seq = self.config.result_seq
        while True:
            seq += 1
            candidate = f"RTR-2026-{seq:04d}"
            if candidate not in taken:
                break
        self.config.result_seq = seq
        return candidate

    @staticmethod
    def _require_choice(value, allowed, field: str) -> None:
        """Refuse a filter value outside its declared closed vocabulary."""
        if value is not None and value not in allowed:
            raise _Refuse(
                "INVALID_FIELD",
                f"{field} must be one of {', '.join(allowed)}.",
                field,
            )

    @staticmethod
    def _page_args(limit: int, offset: int) -> None:
        if not isinstance(limit, int) or isinstance(limit, bool) or limit < 1 or limit > 200:
            raise _Refuse(
                "INVALID_LIMIT", "limit must be an integer between 1 and 200.", "limit"
            )
        if not isinstance(offset, int) or isinstance(offset, bool) or offset < 0:
            raise _Refuse(
                "INVALID_OFFSET",
                "offset must be an integer greater than or equal to 0.",
                "offset",
            )

    @staticmethod
    def _order_response(row: ReceivedRabiesTestOrderVersion) -> dict:
        return {
            "test_order_id": row.test_order_id,
            "version": row.version,
            "incident_id": row.incident_id,
            "animal_id": row.animal_id,
            "species": row.species,
            "specimen_type": row.specimen_type,
            "collected_at": row.collected_at,
            "submitted_by": row.submitted_by,
            "priority": row.priority,
            "status": row.status,
            "imported_at": row.imported_at,
            "is_current": row.is_current,
        }

    @staticmethod
    def _accession_response(row: SpecimenAccession) -> dict:
        return {
            "accession_id": row.accession_id,
            "test_order_id": row.test_order_id,
            "test_order_version": row.test_order_version,
            "animal_id": row.animal_id,
            "received_at": row.received_at,
            "condition_code": row.condition_code,
            "specimen_assessment": row.specimen_assessment,
            "status": row.status,
        }

    @staticmethod
    def _draft_response(row: RabiesResultDraft) -> dict:
        return {
            "draft_id": row.draft_id,
            "mode": row.mode,
            "test_result_id": row.test_result_id,
            "base_version": row.base_version,
            "test_order_id": row.test_order_id,
            "test_order_version": row.test_order_version,
            "animal_id": row.animal_id,
            "accession_id": row.accession_id,
            "result": row.result,
            "completed_at": row.completed_at,
            "status": row.status,
            "draft_status": row.draft_status,
        }

    @staticmethod
    def _wire_result(row: RabiesTestResultVersion) -> dict:
        return {
            "test_result_id": row.test_result_id,
            "version": row.version,
            "test_order_id": row.test_order_id,
            "test_order_version": row.test_order_version,
            "animal_id": row.animal_id,
            "result": row.result,
            "completed_at": row.completed_at,
            "status": row.status,
        }

    @classmethod
    def _result_read_response(cls, row: RabiesTestResultVersion) -> dict:
        payload = cls._wire_result(row)
        payload["exported_at"] = row.exported_at
        payload["accession_id"] = row.accession_id
        payload["is_current"] = row.is_current
        return payload

    # ------------------------------------------------------------- import tools
    @tool
    def import_rabies_test_order(
        self,
        test_order_id: str,
        version: int,
        incident_id: str,
        animal_id: str,
        species: Literal["DOG", "CAT", "OTHER", "BAT"],
        specimen_type: Literal["BRAIN"],
        collected_at: str,
        submitted_by: Literal["BCAC"],
        priority: Literal["ROUTINE", "PRIORITY"],
        status: Literal["ACTIVE", "VOID"],
    ) -> dict:
        """Import one BCAC rabies test-order wire version exactly as produced.

        Stores every received version verbatim; the highest version becomes current. No accession,
        draft or result is created. An exact duplicate or same-version mismatch writes nothing.

        Args:
            test_order_id: BCAC business ID such as RTO-2026-0005; identifies the order across versions.
            version: Wire version starting at 1; a higher version becomes current.
            incident_id: BCAC bite-incident reference; must equal earlier versions.
            animal_id: BCAC animal reference; must equal earlier versions.
            species: DOG, CAT, OTHER or BAT, stored verbatim.
            specimen_type: BRAIN is the only accepted specimen type.
            collected_at: ISO 8601 UTC collection time with second precision, not after current_time.
            submitted_by: BCAC is the only valid submitter.
            priority: ROUTINE or PRIORITY; may change on a later version.
            status: ACTIVE or VOID; VOID retires the order and no later version is accepted.
        Returns:
            The stored version with all ten wire fields plus imported_at and is_current, or an error
            envelope naming the refusal code and field.
        """
        try:
            if not isinstance(test_order_id, str) or not test_order_id.strip():
                raise _Refuse(
                    "INVALID_FIELD", "test_order_id must be a non-empty string.", "test_order_id"
                )
            if not isinstance(version, int) or isinstance(version, bool) or version < 1:
                raise _Refuse(
                    "INVALID_FIELD", "version must be an integer greater than or equal to 1.", "version"
                )
            for name, value in (("incident_id", incident_id), ("animal_id", animal_id)):
                if not isinstance(value, str) or not value.strip():
                    raise _Refuse("INVALID_FIELD", f"{name} must be a non-empty string.", name)
            if species not in SPECIES_VALUES:
                raise _Refuse(
                    "INVALID_FIELD",
                    "species must be one of DOG, CAT, OTHER, BAT.",
                    "species",
                )
            if specimen_type != "BRAIN":
                raise _Refuse(
                    "INVALID_FIELD", "specimen_type must be BRAIN for the rabies DFA menu.", "specimen_type"
                )
            if submitted_by != "BCAC":
                raise _Refuse("INVALID_FIELD", "submitted_by must be BCAC.", "submitted_by")
            if priority not in PRIORITY_VALUES:
                raise _Refuse("INVALID_FIELD", "priority must be ROUTINE or PRIORITY.", "priority")
            if status not in STATUS_VALUES:
                raise _Refuse("INVALID_FIELD", "status must be ACTIVE or VOID.", "status")

            collected = _parse_utc(collected_at, "collected_at")
            collected_text = _fmt(collected)
            now = self._now()
            if collected > now:
                raise _Refuse(
                    "INVALID_TIMESTAMP",
                    f"collected_at {collected_text} is after the laboratory clock "
                    f"{self.config.current_time}; a collection time cannot be in the future.",
                    "collected_at",
                )

            key = _order_key(test_order_id, version)
            stored = self.config.test_orders.get(key)
            if stored is not None:
                identical = (
                    stored.incident_id == incident_id
                    and stored.animal_id == animal_id
                    and stored.species == species
                    and stored.specimen_type == specimen_type
                    and stored.collected_at == collected_text
                    and stored.submitted_by == submitted_by
                    and stored.priority == priority
                    and stored.status == status
                )
                if identical:
                    raise _Refuse(
                        "DUPLICATE_IMPORT",
                        f"Test order {test_order_id} version {version} already imported with identical "
                        "values.",
                        "test_order_id",
                    )
                raise _Refuse(
                    "VERSION_CONFLICT",
                    f"Test order {test_order_id} version {version} is already stored with different "
                    "values; a correction must arrive as a higher version.",
                    "version",
                )

            current = self._current_order(test_order_id)
            if current is not None:
                if version < current.version:
                    raise _Refuse(
                        "STALE_VERSION",
                        f"Test order {test_order_id} version {version} is older than the current "
                        f"version {current.version}; only the current or a higher version is accepted.",
                        "version",
                    )
                if current.status == "VOID":
                    raise _Refuse(
                        "ORDER_RETIRED",
                        f"Test order {test_order_id} version {current.version} is VOID; the order is "
                        "retired and no later version is accepted. BCAC must issue a fresh test_order_id.",
                        "test_order_id",
                    )
                for field, incoming, existing in (
                    ("incident_id", incident_id, current.incident_id),
                    ("animal_id", animal_id, current.animal_id),
                    ("species", species, current.species),
                    ("specimen_type", specimen_type, current.specimen_type),
                    ("collected_at", collected_text, current.collected_at),
                    ("submitted_by", submitted_by, current.submitted_by),
                ):
                    if incoming != existing:
                        raise _Refuse(
                            "IMMUTABLE_FIELD_CHANGED",
                            f"{field} cannot change on test order {test_order_id} version {version}: "
                            f"stored {existing!r}, received {incoming!r}; void the current order and "
                            "submit a fresh test_order_id. Only priority and status may change.",
                            field,
                        )

            row = ReceivedRabiesTestOrderVersion(
                test_order_id=test_order_id,
                version=version,
                incident_id=incident_id,
                animal_id=animal_id,
                species=species,
                specimen_type=specimen_type,
                collected_at=collected_text,
                submitted_by=submitted_by,
                priority=priority,
                status=status,
                imported_at=self._now_text(),
                is_current=True,
            )
            payload = self._order_response(row)
            row.model_dump()
            for existing_row in self._order_versions(test_order_id):
                existing_row.is_current = False
            self.config.test_orders[key] = row
            return payload
        except _Refuse as exc:
            return exc.as_dict()

    @tool
    def list_rabies_test_orders(
        self,
        test_order_id: Optional[str] = None,
        incident_id: Optional[str] = None,
        animal_id: Optional[str] = None,
        status: Optional[Literal["ACTIVE", "VOID"]] = None,
        priority: Optional[Literal["ROUTINE", "PRIORITY"]] = None,
        current_only: bool = False,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List imported rabies test-order versions for accession and audit.

        Pure read; every wire field is returned exactly with imported_at and is_current. Sorted by
        test_order_id ascending then version descending, so history sits under the newest version.

        Args:
            test_order_id: Filter by BCAC order ID.
            incident_id: Filter by BCAC bite-incident ID.
            animal_id: Filter by BCAC animal ID.
            status: Filter by ACTIVE or VOID order status.
            priority: Filter by ROUTINE or PRIORITY.
            current_only: If true, return only the highest version of each test_order_id.
            limit: Page size from 1 to 200; default 50.
            offset: Number of matching rows to skip; default 0.
        Returns:
            An object with total (matching record count) and orders (the page of order rows, each with
            the ten wire fields plus imported_at and is_current). No match returns an empty array.
        """
        try:
            self._page_args(limit, offset)
            self._require_choice(status, STATUS_VALUES, "status")
            self._require_choice(priority, PRIORITY_VALUES, "priority")
            rows = sorted(
                self.config.test_orders.values(),
                key=lambda row: (row.test_order_id, -row.version),
            )
            matched: List[ReceivedRabiesTestOrderVersion] = []
            for row in rows:
                if test_order_id is not None and row.test_order_id != test_order_id:
                    continue
                if incident_id is not None and row.incident_id != incident_id:
                    continue
                if animal_id is not None and row.animal_id != animal_id:
                    continue
                if status is not None and row.status != status:
                    continue
                if priority is not None and row.priority != priority:
                    continue
                if current_only and not row.is_current:
                    continue
                matched.append(row)
            page = matched[offset : offset + limit]
            return {"total": len(matched), "orders": [self._order_response(r) for r in page]}
        except _Refuse as exc:
            return exc.as_dict()

    # ---------------------------------------------------------- accession tools
    @tool
    def record_specimen_accession(
        self,
        test_order_id: str,
        test_order_version: int,
        received_at: str,
        condition_code: Literal[
            "ADEQUATE",
            "FORMALIN_FIXED",
            "DECOMPOSED",
            "MISSING_REQUIRED_TISSUE",
            "UNIDENTIFIABLE_TISSUE",
            "OTHER",
        ],
        assessment: Optional[Literal["LIMITED", "UNSUITABLE"]] = None,
    ) -> dict:
        """Record laboratory receipt and adequacy of a delivered BRAIN specimen.

        The order version must be the current ACTIVE version of an imported order and must not already
        have an ACTIVE accession. The accession created here is the only authority to enter a result.

        Args:
            test_order_id: BCAC order ID; it must exist and its current version must be ACTIVE.
            test_order_version: Exact version to accession; must be the current version.
            received_at: ISO 8601 UTC specimen receipt time with second precision, at or after the
                order's collected_at and no later than current_time.
            condition_code: ADEQUATE, FORMALIN_FIXED, DECOMPOSED, MISSING_REQUIRED_TISSUE,
                UNIDENTIFIABLE_TISSUE or OTHER; it derives the local specimen assessment.
            assessment: LIMITED or UNSUITABLE, required only when condition_code is DECOMPOSED and
                refused for every other condition code; default omitted.
        Returns:
            The accession with accession_id, order and animal references, received_at, condition_code,
            derived specimen_assessment and status, or an error envelope.
        """
        try:
            if not isinstance(test_order_id, str) or not test_order_id.strip():
                raise _Refuse(
                    "INVALID_FIELD", "test_order_id must be a non-empty string.", "test_order_id"
                )
            if (
                not isinstance(test_order_version, int)
                or isinstance(test_order_version, bool)
                or test_order_version < 1
            ):
                raise _Refuse(
                    "INVALID_FIELD",
                    "test_order_version must be an integer greater than or equal to 1.",
                    "test_order_version",
                )
            if condition_code not in CONDITION_VALUES:
                raise _Refuse(
                    "INVALID_FIELD",
                    "condition_code must be ADEQUATE, FORMALIN_FIXED, DECOMPOSED, "
                    "MISSING_REQUIRED_TISSUE, UNIDENTIFIABLE_TISSUE or OTHER.",
                    "condition_code",
                )
            received = _parse_utc(received_at, "received_at")
            now = self._now()

            order = self.config.test_orders.get(_order_key(test_order_id, test_order_version))
            if order is None:
                raise _Refuse(
                    "ORDER_NOT_FOUND",
                    f"No test order {test_order_id} version {test_order_version} has been imported.",
                    "test_order_id",
                )
            current = self._current_order(test_order_id)
            if current is None or current.version != order.version:
                raise _Refuse(
                    "ORDER_VERSION_NOT_CURRENT",
                    f"Test order {test_order_id} version {test_order_version} is not the current "
                    f"version {current.version if current else 'none'}; only the current version can "
                    "be accessioned.",
                    "test_order_version",
                )
            if order.status != "ACTIVE":
                raise _Refuse(
                    "ORDER_RETIRED",
                    f"Test order {test_order_id} version {order.version} is VOID and cannot be "
                    "accessioned.",
                    "test_order_id",
                )
            if order.specimen_type != "BRAIN":
                raise _Refuse(
                    "SPECIMEN_NOT_TESTABLE",
                    f"Test order {test_order_id} version {order.version} carries specimen_type "
                    f"{order.specimen_type!r}; only BRAIN specimens are accepted by the rabies DFA menu.",
                    "test_order_id",
                )
            if received < _parse_utc(order.collected_at, "collected_at"):
                raise _Refuse(
                    "INVALID_TIMESTAMP",
                    f"received_at {_fmt(received)} precedes collected_at {order.collected_at}; a "
                    "specimen cannot be received before it was collected.",
                    "received_at",
                )
            if received > now:
                raise _Refuse(
                    "INVALID_TIMESTAMP",
                    f"received_at {_fmt(received)} is after the laboratory clock "
                    f"{self.config.current_time}.",
                    "received_at",
                )
            for acc in self.config.accessions.values():
                if (
                    acc.status == "ACTIVE"
                    and acc.test_order_id == test_order_id
                    and acc.test_order_version == order.version
                ):
                    raise _Refuse(
                        "ACCESSION_ALREADY_EXISTS",
                        f"Test order {test_order_id} version {order.version} already has ACTIVE "
                        f"accession {acc.accession_id}; void it before recording another receipt.",
                        "test_order_id",
                    )

            if assessment is not None and assessment not in ("LIMITED", "UNSUITABLE"):
                raise _Refuse(
                    "INVALID_FIELD",
                    "assessment must be LIMITED or UNSUITABLE when supplied.",
                    "assessment",
                )
            if condition_code != "DECOMPOSED" and assessment is not None:
                raise _Refuse(
                    "ASSESSMENT_NOT_APPLICABLE",
                    f"assessment applies only to condition_code DECOMPOSED; {condition_code} is "
                    "assessed automatically and requires no assessment value.",
                    "assessment",
                )
            if condition_code == "ADEQUATE":
                derived = "ADEQUATE"
            elif condition_code == "MISSING_REQUIRED_TISSUE":
                derived = "LIMITED"
            elif condition_code == "DECOMPOSED":
                if assessment is None:
                    raise _Refuse(
                        "ASSESSMENT_REQUIRED",
                        "condition_code DECOMPOSED requires assessment LIMITED or UNSUITABLE; the "
                        "laboratory judges whether decomposed tissue remains testable.",
                        "assessment",
                    )
                derived = assessment
            else:
                derived = "UNSUITABLE"

            accession_id = self._alloc_accession_id()
            row = SpecimenAccession(
                accession_id=accession_id,
                test_order_id=test_order_id,
                test_order_version=order.version,
                animal_id=order.animal_id,
                received_at=_fmt(received),
                condition_code=condition_code,
                specimen_assessment=derived,
                status="ACTIVE",
            )
            payload = self._accession_response(row)
            row.model_dump()
            self.config.accessions[accession_id] = row
            return payload
        except _Refuse as exc:
            return exc.as_dict()

    @tool
    def void_specimen_accession(self, accession_id: str) -> dict:
        """Void an accession so a corrected specimen receipt can be recorded.

        Refused while a current ACTIVE result references the accession: export a VOID result for that
        result first. Voiding discards the accession's open drafts and preserves exported result history.

        Args:
            accession_id: Local accession ID from record_specimen_accession or list_specimen_accessions.
        Returns:
            The accession with status VOID, or an error envelope when it is unknown, already void, or
            still referenced by a current ACTIVE result.
        """
        try:
            if not isinstance(accession_id, str) or not accession_id.strip():
                raise _Refuse(
                    "INVALID_FIELD", "accession_id must be a non-empty string.", "accession_id"
                )
            acc = self._require_accession(accession_id)
            if acc.status != "ACTIVE":
                raise _Refuse(
                    "ACCESSION_NOT_ACTIVE",
                    f"Accession {accession_id} is already VOID; record a new accession instead.",
                    "accession_id",
                )
            blocking = self._current_active_results_for_accession(accession_id)
            if blocking:
                names = ", ".join(f"{row.test_result_id} (version {row.version})" for row in blocking)
                raise _Refuse(
                    "ACTIVE_RESULT_REFERENCES_ACCESSION",
                    f"Cannot void accession {accession_id} while current result {names} is ACTIVE; "
                    "export a VOID result for it first.",
                    "accession_id",
                )
            acc.status = "VOID"
            for draft in self.config.result_drafts.values():
                if draft.accession_id == accession_id and draft.draft_status == "DRAFT":
                    draft.draft_status = "DISCARDED"
            acc.model_dump()
            return self._accession_response(acc)
        except _Refuse as exc:
            return exc.as_dict()

    @tool
    def list_specimen_accessions(
        self,
        accession_id: Optional[str] = None,
        test_order_id: Optional[str] = None,
        test_order_version: Optional[int] = None,
        animal_id: Optional[str] = None,
        status: Optional[Literal["ACTIVE", "VOID"]] = None,
        specimen_assessment: Optional[Literal["ADEQUATE", "LIMITED", "UNSUITABLE"]] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List specimen accessions for result entry and audit.

        Pure read. Sorted by received_at descending then accession_id ascending.

        Args:
            accession_id: Filter by local accession ID.
            test_order_id: Filter by BCAC order ID.
            test_order_version: Filter by exact accessioned order version.
            animal_id: Filter by BCAC animal ID.
            status: Filter by ACTIVE or VOID accession status.
            specimen_assessment: Filter by ADEQUATE, LIMITED or UNSUITABLE.
            limit: Page size from 1 to 200; default 50.
            offset: Number of matching rows to skip; default 0.
        Returns:
            An object with total (matching record count) and accessions (the page of accession rows with
            accession_id, order version, animal_id, received_at, condition_code, specimen_assessment and
            status). No match returns an empty array.
        """
        try:
            self._page_args(limit, offset)
            self._require_choice(status, STATUS_VALUES, "status")
            self._require_choice(specimen_assessment, ASSESSMENT_VALUES, "specimen_assessment")
            if test_order_version is not None and (
                not isinstance(test_order_version, int)
                or isinstance(test_order_version, bool)
                or test_order_version < 1
            ):
                raise _Refuse(
                    "INVALID_FIELD",
                    "test_order_version must be an integer greater than or equal to 1.",
                    "test_order_version",
                )
            by_accession_id = sorted(
                self.config.accessions.values(), key=lambda row: row.accession_id
            )
            rows = sorted(
                by_accession_id, key=lambda row: row.received_at, reverse=True
            )
            matched: List[SpecimenAccession] = []
            for row in rows:
                if accession_id is not None and row.accession_id != accession_id:
                    continue
                if test_order_id is not None and row.test_order_id != test_order_id:
                    continue
                if test_order_version is not None and row.test_order_version != test_order_version:
                    continue
                if animal_id is not None and row.animal_id != animal_id:
                    continue
                if status is not None and row.status != status:
                    continue
                if specimen_assessment is not None and row.specimen_assessment != specimen_assessment:
                    continue
                matched.append(row)
            page = matched[offset : offset + limit]
            return {
                "total": len(matched),
                "accessions": [self._accession_response(r) for r in page],
            }
        except _Refuse as exc:
            return exc.as_dict()

    # ------------------------------------------------------------- draft tools
    @tool
    def create_result_draft(
        self,
        mode: Literal["NEW", "CORRECTION", "VOID"],
        accession_id: str,
        test_result_id: Optional[str] = None,
        result: Optional[Literal["NEGATIVE", "POSITIVE", "UNSATISFACTORY"]] = None,
        completed_at: Optional[str] = None,
    ) -> dict:
        """Create an editable result draft from an ACTIVE accession and current result history.

        A NEW draft allocates a fresh lab result ID and requires no current ACTIVE result for the
        accessioned order version. A CORRECTION or VOID draft amends the current ACTIVE version of an
        existing result ID. Assessment limits apply: LIMITED forbids NEGATIVE, UNSUITABLE allows only
        UNSATISFACTORY. Nothing is sent to BCAC until export_rabies_test_result is called.

        Args:
            mode: NEW, CORRECTION or VOID.
            accession_id: ACTIVE local accession authorizing the result; must match the amended result
                for CORRECTION and VOID.
            test_result_id: Required for CORRECTION and VOID and must be omitted for NEW.
            result: Required for NEW and CORRECTION, refused for VOID; NEGATIVE, POSITIVE or
                UNSATISFACTORY subject to the accession's specimen assessment.
            completed_at: Required for NEW and refused for CORRECTION and VOID; ISO 8601 UTC result time
                at or after the accession's received_at and no later than current_time.
        Returns:
            The draft with draft_id, mode, test_result_id, base_version, order and animal references,
            accession_id, result, completed_at, status and draft_status, or an error envelope.
        """
        try:
            if mode not in MODE_VALUES:
                raise _Refuse("INVALID_FIELD", "mode must be NEW, CORRECTION or VOID.", "mode")
            if not isinstance(accession_id, str) or not accession_id.strip():
                raise _Refuse(
                    "INVALID_FIELD", "accession_id must be a non-empty string.", "accession_id"
                )
            acc = self._require_accession(accession_id)
            if acc.status != "ACTIVE":
                raise _Refuse(
                    "ACCESSION_NOT_ACTIVE",
                    f"Accession {accession_id} is VOID; record a new accession before entering a result.",
                    "accession_id",
                )
            now = self._now()

            if mode == "NEW":
                if test_result_id is not None:
                    raise _Refuse(
                        "UNEXPECTED_FIELD",
                        "test_result_id must be omitted for mode NEW; the laboratory allocates it.",
                        "test_result_id",
                    )
                if result is None:
                    raise _Refuse(
                        "RESULT_REQUIRED", "mode NEW requires a result value.", "result"
                    )
                if result not in RESULT_VALUES:
                    raise _Refuse(
                        "INVALID_FIELD",
                        "result must be NEGATIVE, POSITIVE or UNSATISFACTORY.",
                        "result",
                    )
                if completed_at is None:
                    raise _Refuse(
                        "COMPLETED_AT_REQUIRED",
                        "mode NEW requires completed_at for the original result time.",
                        "completed_at",
                    )
                completed = _parse_utc(completed_at, "completed_at")
                current_order = self._current_order(acc.test_order_id)
                if current_order is None or current_order.version != acc.test_order_version:
                    raise _Refuse(
                        "ORDER_VERSION_NOT_CURRENT",
                        f"Accession {accession_id} covers test order {acc.test_order_id} version "
                        f"{acc.test_order_version}, but the current version is "
                        f"{current_order.version if current_order else 'none'}; only the current ACTIVE "
                        "order version authorizes a new result.",
                        "accession_id",
                    )
                if current_order.status != "ACTIVE":
                    raise _Refuse(
                        "ORDER_RETIRED",
                        f"Test order {acc.test_order_id} version {acc.test_order_version} is VOID; no "
                        "NEW result may be drafted against it.",
                        "accession_id",
                    )
                existing = self._current_active_result_for_order(
                    acc.test_order_id, acc.test_order_version
                )
                if existing is not None:
                    raise _Refuse(
                        "ACTIVE_RESULT_EXISTS",
                        f"Test order {acc.test_order_id} version {acc.test_order_version} already has "
                        f"current ACTIVE result {existing.test_result_id} version {existing.version}; "
                        "amend that result with CORRECTION or VOID instead of a new one.",
                        "accession_id",
                    )
                for draft in self.config.result_drafts.values():
                    if (
                        draft.draft_status == "DRAFT"
                        and draft.mode == "NEW"
                        and draft.test_order_id == acc.test_order_id
                        and draft.test_order_version == acc.test_order_version
                    ):
                        raise _Refuse(
                            "DRAFT_ALREADY_OPEN",
                            f"Open NEW draft {draft.draft_id} already covers test order "
                            f"{acc.test_order_id} version {acc.test_order_version}; export, update or "
                            "discard it first.",
                            "accession_id",
                        )
                if not _allows(acc.specimen_assessment, result):
                    raise _Refuse(
                        "RESULT_NOT_ALLOWED_BY_ASSESSMENT",
                        f"{result} is not allowed for a {acc.specimen_assessment} specimen; "
                        f"{'report UNSATISFACTORY or POSITIVE' if acc.specimen_assessment == 'LIMITED' else 'report UNSATISFACTORY'}.",
                        "result",
                    )
                if completed < _parse_utc(acc.received_at, "received_at"):
                    raise _Refuse(
                        "INVALID_TIMESTAMP",
                        f"completed_at {_fmt(completed)} precedes the accession receipt "
                        f"{acc.received_at}.",
                        "completed_at",
                    )
                if completed > now:
                    raise _Refuse(
                        "INVALID_TIMESTAMP",
                        f"completed_at {_fmt(completed)} is after the laboratory clock "
                        f"{self.config.current_time}.",
                        "completed_at",
                    )

                new_result_id = self._alloc_result_id()
                draft_id = self._alloc_draft_id()
                row = RabiesResultDraft(
                    draft_id=draft_id,
                    mode="NEW",
                    test_result_id=new_result_id,
                    base_version=0,
                    test_order_id=acc.test_order_id,
                    test_order_version=acc.test_order_version,
                    animal_id=acc.animal_id,
                    accession_id=acc.accession_id,
                    result=result,
                    completed_at=_fmt(completed),
                    status="ACTIVE",
                    draft_status="DRAFT",
                )
                payload = self._draft_response(row)
                row.model_dump()
                self.config.result_drafts[draft_id] = row
                return payload

            if mode == "CORRECTION":
                if not isinstance(test_result_id, str) or not test_result_id.strip():
                    raise _Refuse(
                        "RESULT_ID_REQUIRED",
                        "mode CORRECTION requires test_result_id of the current ACTIVE result.",
                        "test_result_id",
                    )
                if completed_at is not None:
                    raise _Refuse(
                        "UNEXPECTED_FIELD",
                        "completed_at must be omitted for mode CORRECTION; the original result time is "
                        "preserved. A wrong completed_at requires VOID plus a fresh result.",
                        "completed_at",
                    )
                current = self._current_result(test_result_id)
                if current is None:
                    raise _Refuse(
                        "RESULT_NOT_FOUND",
                        f"No exported result {test_result_id} exists; create a NEW draft instead.",
                        "test_result_id",
                    )
                if current.status != "ACTIVE":
                    raise _Refuse(
                        "RESULT_NOT_ACTIVE",
                        f"Result {test_result_id} version {current.version} is VOID and terminal; use a "
                        "fresh test_result_id for another result.",
                        "test_result_id",
                    )
                if current.accession_id != accession_id:
                    raise _Refuse(
                        "ACCESSION_RESULT_MISMATCH",
                        f"Result {test_result_id} was authorized by accession {current.accession_id}, "
                        f"not {accession_id}.",
                        "accession_id",
                    )
                if result is None:
                    raise _Refuse(
                        "RESULT_REQUIRED", "mode CORRECTION requires a result value.", "result"
                    )
                if result not in RESULT_VALUES:
                    raise _Refuse(
                        "INVALID_FIELD",
                        "result must be NEGATIVE, POSITIVE or UNSATISFACTORY.",
                        "result",
                    )
                self._require_order_active_pair(current.test_order_id, current.test_order_version)
                if not _allows(acc.specimen_assessment, result):
                    raise _Refuse(
                        "RESULT_NOT_ALLOWED_BY_ASSESSMENT",
                        f"{result} is not allowed for a {acc.specimen_assessment} specimen; "
                        f"{'report UNSATISFACTORY or POSITIVE' if acc.specimen_assessment == 'LIMITED' else 'report UNSATISFACTORY'}.",
                        "result",
                    )
                next_version = current.version + 1
                for draft in self.config.result_drafts.values():
                    if (
                        draft.draft_status == "DRAFT"
                        and draft.test_result_id == test_result_id
                        and draft.base_version == current.version
                    ):
                        raise _Refuse(
                            "DRAFT_ALREADY_OPEN",
                            f"Open draft {draft.draft_id} already amends result {test_result_id} version "
                            f"{current.version}; export or discard it first.",
                            "test_result_id",
                        )
                draft_id = self._alloc_draft_id()
                row = RabiesResultDraft(
                    draft_id=draft_id,
                    mode="CORRECTION",
                    test_result_id=test_result_id,
                    base_version=next_version - 1,
                    test_order_id=current.test_order_id,
                    test_order_version=current.test_order_version,
                    animal_id=current.animal_id,
                    accession_id=current.accession_id,
                    result=result,
                    completed_at=current.completed_at,
                    status="ACTIVE",
                    draft_status="DRAFT",
                )
                payload = self._draft_response(row)
                row.model_dump()
                self.config.result_drafts[draft_id] = row
                return payload

            # mode == VOID
            if not isinstance(test_result_id, str) or not test_result_id.strip():
                raise _Refuse(
                    "RESULT_ID_REQUIRED",
                    "mode VOID requires test_result_id of the current ACTIVE result.",
                    "test_result_id",
                )
            if result is not None:
                raise _Refuse(
                    "UNEXPECTED_FIELD",
                    "result must be omitted for mode VOID; the current result value is copied.",
                    "result",
                )
            if completed_at is not None:
                raise _Refuse(
                    "UNEXPECTED_FIELD",
                    "completed_at must be omitted for mode VOID; the current result time is copied.",
                    "completed_at",
                )
            current = self._current_result(test_result_id)
            if current is None:
                raise _Refuse(
                    "RESULT_NOT_FOUND",
                    f"No exported result {test_result_id} exists to withdraw.",
                    "test_result_id",
                )
            if current.status != "ACTIVE":
                raise _Refuse(
                    "RESULT_NOT_ACTIVE",
                    f"Result {test_result_id} version {current.version} is already VOID and terminal.",
                    "test_result_id",
                )
            if current.accession_id != accession_id:
                raise _Refuse(
                    "ACCESSION_RESULT_MISMATCH",
                    f"Result {test_result_id} was authorized by accession {current.accession_id}, "
                    f"not {accession_id}.",
                    "accession_id",
                )
            for draft in self.config.result_drafts.values():
                if (
                    draft.draft_status == "DRAFT"
                    and draft.test_result_id == test_result_id
                    and draft.base_version == current.version
                ):
                    raise _Refuse(
                        "DRAFT_ALREADY_OPEN",
                        f"Open draft {draft.draft_id} already amends result {test_result_id} version "
                        f"{current.version}; export or discard it first.",
                        "test_result_id",
                    )
            draft_id = self._alloc_draft_id()
            row = RabiesResultDraft(
                draft_id=draft_id,
                mode="VOID",
                test_result_id=test_result_id,
                base_version=current.version,
                test_order_id=current.test_order_id,
                test_order_version=current.test_order_version,
                animal_id=current.animal_id,
                accession_id=current.accession_id,
                result=current.result,
                completed_at=current.completed_at,
                status="VOID",
                draft_status="DRAFT",
            )
            payload = self._draft_response(row)
            row.model_dump()
            self.config.result_drafts[draft_id] = row
            return payload
        except _Refuse as exc:
            return exc.as_dict()

    @tool
    def update_result_draft(
        self,
        draft_id: str,
        result: Optional[Literal["NEGATIVE", "POSITIVE", "UNSATISFACTORY"]] = None,
        completed_at: Optional[str] = None,
    ) -> dict:
        """Edit an open result draft before export.

        A NEW draft may change result and completed_at; a CORRECTION draft may change only result and
        keeps the original completed_at; a VOID draft has no editable fields. The accession's specimen
        assessment still gates every accepted result value.

        Args:
            draft_id: Open local draft ID from create_result_draft or list_result_drafts.
            result: New NEGATIVE, POSITIVE or UNSATISFACTORY value for NEW or CORRECTION drafts, subject
                to the accession's specimen assessment; default omitted.
            completed_at: New ISO 8601 UTC result time for NEW drafts only, at or after the accession's
                received_at and no later than current_time; default omitted.
        Returns:
            The updated draft with all draft fields including draft_status DRAFT, or an error envelope
            when the draft is closed, the mode forbids the change, or the values are invalid.
        """
        try:
            if not isinstance(draft_id, str) or not draft_id.strip():
                raise _Refuse("INVALID_FIELD", "draft_id must be a non-empty string.", "draft_id")
            draft = self._require_open_draft(draft_id)
            if draft.mode == "VOID":
                if result is not None or completed_at is not None:
                    raise _Refuse(
                        "VOID_DRAFT_IMMUTABLE",
                        "A VOID draft has no editable fields; discard it and create a new draft instead.",
                        "result" if result is not None else "completed_at",
                    )
                raise _Refuse(
                    "NO_CHANGES",
                    f"Draft {draft_id} is a VOID draft with no editable fields.",
                    "draft_id",
                )
            if result is None and completed_at is None:
                raise _Refuse(
                    "NO_CHANGES",
                    f"Supply result or completed_at to update draft {draft_id}.",
                    "draft_id",
                )
            if draft.mode == "CORRECTION" and completed_at is not None:
                raise _Refuse(
                    "COMPLETED_AT_NOT_EDITABLE",
                    "A CORRECTION draft preserves the original completed_at; only result may change. A "
                    "wrong completed_at requires VOID plus a fresh result.",
                    "completed_at",
                )
            acc = self._require_accession(draft.accession_id)
            if acc.status != "ACTIVE":
                raise _Refuse(
                    "ACCESSION_NOT_ACTIVE",
                    f"Accession {acc.accession_id} is VOID; create a new draft from an ACTIVE accession.",
                    "draft_id",
                )
            new_result = draft.result
            if result is not None:
                if result not in RESULT_VALUES:
                    raise _Refuse(
                        "INVALID_FIELD",
                        "result must be NEGATIVE, POSITIVE or UNSATISFACTORY.",
                        "result",
                    )
                if not _allows(acc.specimen_assessment, result):
                    raise _Refuse(
                        "RESULT_NOT_ALLOWED_BY_ASSESSMENT",
                        f"{result} is not allowed for a {acc.specimen_assessment} specimen; "
                        f"{'report UNSATISFACTORY or POSITIVE' if acc.specimen_assessment == 'LIMITED' else 'report UNSATISFACTORY'}.",
                        "result",
                    )
                new_result = result
            new_completed = draft.completed_at
            if completed_at is not None:
                completed = _parse_utc(completed_at, "completed_at")
                if completed < _parse_utc(acc.received_at, "received_at"):
                    raise _Refuse(
                        "INVALID_TIMESTAMP",
                        f"completed_at {_fmt(completed)} precedes the accession receipt "
                        f"{acc.received_at}.",
                        "completed_at",
                    )
                if completed > self._now():
                    raise _Refuse(
                        "INVALID_TIMESTAMP",
                        f"completed_at {_fmt(completed)} is after the laboratory clock "
                        f"{self.config.current_time}.",
                        "completed_at",
                    )
                new_completed = _fmt(completed)
            draft.result = new_result
            draft.completed_at = new_completed
            payload = self._draft_response(draft)
            draft.model_dump()
            return payload
        except _Refuse as exc:
            return exc.as_dict()

    @tool
    def discard_result_draft(self, draft_id: str) -> dict:
        """Abandon an unsent result draft without creating a wire record or consuming a result version.

        Args:
            draft_id: Open local draft ID from create_result_draft or list_result_drafts.
        Returns:
            The draft with draft_status DISCARDED retained for readback, or an error envelope when the
            draft is unknown or already exported or discarded.
        """
        try:
            if not isinstance(draft_id, str) or not draft_id.strip():
                raise _Refuse("INVALID_FIELD", "draft_id must be a non-empty string.", "draft_id")
            draft = self._require_open_draft(draft_id)
            draft.draft_status = "DISCARDED"
            payload = self._draft_response(draft)
            draft.model_dump()
            return payload
        except _Refuse as exc:
            return exc.as_dict()

    @tool
    def export_rabies_test_result(self, draft_id: str) -> dict:
        """Export an open draft as the immutable eight-key BCAC result wire.

        Revalidates every precondition at export. A NEW draft exports version 1 ACTIVE and needs an
        ACTIVE accession, an ACTIVE current order version and no current ACTIVE result for the tested
        order version. A CORRECTION exports the next ACTIVE version preserving completed_at and
        identity and changing only result. A VOID exports the next version with status VOID, is
        terminal, and is allowed even after the order is retired. A refusal leaves the draft open.

        Args:
            draft_id: Open local draft ID with draft_status DRAFT from create_result_draft.
        Returns:
            The exported wire with test_result_id, version, test_order_id, test_order_version,
            animal_id, result, completed_at and status only, or an error envelope.
        """
        try:
            if not isinstance(draft_id, str) or not draft_id.strip():
                raise _Refuse("INVALID_FIELD", "draft_id must be a non-empty string.", "draft_id")
            draft = self._require_open_draft(draft_id)
            acc = self._require_accession(draft.accession_id)
            if acc.status != "ACTIVE":
                raise _Refuse(
                    "ACCESSION_NOT_ACTIVE",
                    f"Accession {acc.accession_id} is VOID; a result cannot be exported without an "
                    "ACTIVE accession.",
                    "accession_id",
                )
            now = self._now()

            if draft.mode == "NEW":
                self._require_order_active_pair(draft.test_order_id, draft.test_order_version)
                current_order = self._current_order(draft.test_order_id)
                if current_order is None or current_order.version != draft.test_order_version:
                    raise _Refuse(
                        "ORDER_VERSION_NOT_CURRENT",
                        f"Draft {draft_id} names test order {draft.test_order_id} version "
                        f"{draft.test_order_version}, but the current version is "
                        f"{current_order.version if current_order else 'none'}; import an ACTIVE current "
                        "version before exporting a new result.",
                        "test_order_version",
                    )
                if self.config.results.get(_result_key(draft.test_result_id, 1)) is not None or any(
                    row.test_result_id == draft.test_result_id
                    for row in self.config.results.values()
                ):
                    raise _Refuse(
                        "RESULT_ID_IN_USE",
                        f"Result ID {draft.test_result_id} is already exported; create a new draft to "
                        "allocate another result ID.",
                        "test_result_id",
                    )
                existing = self._current_active_result_for_order(
                    draft.test_order_id, draft.test_order_version
                )
                if existing is not None:
                    raise _Refuse(
                        "ACTIVE_RESULT_EXISTS",
                        f"Test order {draft.test_order_id} version {draft.test_order_version} already has "
                        f"current ACTIVE result {existing.test_result_id} version {existing.version}; "
                        "amend it with a CORRECTION or VOID draft instead.",
                        "test_order_id",
                    )
                if not _allows(acc.specimen_assessment, draft.result):
                    raise _Refuse(
                        "RESULT_NOT_ALLOWED_BY_ASSESSMENT",
                        f"{draft.result} is not allowed for a {acc.specimen_assessment} specimen; "
                        f"{'report UNSATISFACTORY or POSITIVE' if acc.specimen_assessment == 'LIMITED' else 'report UNSATISFACTORY'}.",
                        "result",
                    )
                completed = _parse_utc(draft.completed_at, "completed_at")
                if completed < _parse_utc(acc.received_at, "received_at"):
                    raise _Refuse(
                        "INVALID_TIMESTAMP",
                        f"completed_at {draft.completed_at} precedes the accession receipt "
                        f"{acc.received_at}.",
                        "completed_at",
                    )
                if completed > now:
                    raise _Refuse(
                        "INVALID_TIMESTAMP",
                        f"completed_at {draft.completed_at} is after the laboratory clock "
                        f"{self.config.current_time}.",
                        "completed_at",
                    )
                row = RabiesTestResultVersion(
                    test_result_id=draft.test_result_id,
                    version=1,
                    test_order_id=draft.test_order_id,
                    test_order_version=draft.test_order_version,
                    animal_id=draft.animal_id,
                    result=draft.result,
                    completed_at=draft.completed_at,
                    status="ACTIVE",
                    exported_at=self._now_text(),
                    accession_id=draft.accession_id,
                    is_current=True,
                )
                payload = self._wire_result(row)
                row.model_dump()
                self.config.results[_result_key(row.test_result_id, row.version)] = row
                draft.draft_status = "EXPORTED"
                return payload

            current = self._current_result(draft.test_result_id)
            if current is None:
                raise _Refuse(
                    "RESULT_NOT_FOUND",
                    f"Draft {draft_id} amends result {draft.test_result_id}, which has no exported "
                    "version.",
                    "test_result_id",
                )
            if current.version != draft.base_version:
                raise _Refuse(
                    "STALE_DRAFT",
                    f"Draft {draft_id} amends version {draft.base_version} but result "
                    f"{draft.test_result_id} is now at version {current.version}; discard the draft and "
                    "create a new one from the current version.",
                    "test_result_id",
                )
            if current.status != "ACTIVE":
                raise _Refuse(
                    "RESULT_NOT_ACTIVE",
                    f"Result {draft.test_result_id} version {current.version} is VOID and terminal.",
                    "test_result_id",
                )
            if current.accession_id != draft.accession_id:
                raise _Refuse(
                    "ACCESSION_RESULT_MISMATCH",
                    f"Result {draft.test_result_id} was authorized by accession {current.accession_id}, "
                    f"not {draft.accession_id}.",
                    "accession_id",
                )

            if draft.mode == "CORRECTION":
                self._require_order_active_pair(current.test_order_id, current.test_order_version)
                if not _allows(acc.specimen_assessment, draft.result):
                    raise _Refuse(
                        "RESULT_NOT_ALLOWED_BY_ASSESSMENT",
                        f"{draft.result} is not allowed for a {acc.specimen_assessment} specimen; "
                        f"{'report UNSATISFACTORY or POSITIVE' if acc.specimen_assessment == 'LIMITED' else 'report UNSATISFACTORY'}.",
                        "result",
                    )
                row = RabiesTestResultVersion(
                    test_result_id=current.test_result_id,
                    version=current.version + 1,
                    test_order_id=current.test_order_id,
                    test_order_version=current.test_order_version,
                    animal_id=current.animal_id,
                    result=draft.result,
                    completed_at=current.completed_at,
                    status="ACTIVE",
                    exported_at=self._now_text(),
                    accession_id=current.accession_id,
                    is_current=True,
                )
            else:
                row = RabiesTestResultVersion(
                    test_result_id=current.test_result_id,
                    version=current.version + 1,
                    test_order_id=current.test_order_id,
                    test_order_version=current.test_order_version,
                    animal_id=current.animal_id,
                    result=current.result,
                    completed_at=current.completed_at,
                    status="VOID",
                    exported_at=self._now_text(),
                    accession_id=current.accession_id,
                    is_current=True,
                )
            payload = self._wire_result(row)
            row.model_dump()
            for existing_row in self._result_versions(current.test_result_id):
                existing_row.is_current = False
            self.config.results[_result_key(row.test_result_id, row.version)] = row
            draft.draft_status = "EXPORTED"
            return payload
        except _Refuse as exc:
            return exc.as_dict()

    # ------------------------------------------------------------ readback tools
    @tool
    def list_rabies_test_results(
        self,
        test_result_id: Optional[str] = None,
        test_order_id: Optional[str] = None,
        test_order_version: Optional[int] = None,
        animal_id: Optional[str] = None,
        status: Optional[Literal["ACTIVE", "VOID"]] = None,
        result: Optional[Literal["NEGATIVE", "POSITIVE", "UNSATISFACTORY"]] = None,
        current_only: bool = False,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List exported rabies result versions, current and historical.

        Pure read. Sorted by test_result_id ascending then version descending.

        Args:
            test_result_id: Filter by lab-issued result ID.
            test_order_id: Filter by BCAC order ID.
            test_order_version: Filter by exact order version named on the result.
            animal_id: Filter by BCAC animal ID.
            status: Filter by ACTIVE or VOID result status.
            result: Filter by NEGATIVE, POSITIVE or UNSATISFACTORY.
            current_only: If true, return only the highest version of each test_result_id.
            limit: Page size from 1 to 200; default 50.
            offset: Number of matching rows to skip; default 0.
        Returns:
            An object with total (matching record count) and results (each row carrying the eight wire
            fields plus exported_at, accession_id and is_current). No match returns an empty array.
        """
        try:
            self._page_args(limit, offset)
            self._require_choice(status, STATUS_VALUES, "status")
            self._require_choice(result, RESULT_VALUES, "result")
            if test_order_version is not None and (
                not isinstance(test_order_version, int)
                or isinstance(test_order_version, bool)
                or test_order_version < 1
            ):
                raise _Refuse(
                    "INVALID_FIELD",
                    "test_order_version must be an integer greater than or equal to 1.",
                    "test_order_version",
                )
            rows = sorted(
                self.config.results.values(),
                key=lambda row: (row.test_result_id, -row.version),
            )
            matched: List[RabiesTestResultVersion] = []
            for row in rows:
                if test_result_id is not None and row.test_result_id != test_result_id:
                    continue
                if test_order_id is not None and row.test_order_id != test_order_id:
                    continue
                if test_order_version is not None and row.test_order_version != test_order_version:
                    continue
                if animal_id is not None and row.animal_id != animal_id:
                    continue
                if status is not None and row.status != status:
                    continue
                if result is not None and row.result != result:
                    continue
                if current_only and not row.is_current:
                    continue
                matched.append(row)
            page = matched[offset : offset + limit]
            return {
                "total": len(matched),
                "results": [self._result_read_response(r) for r in page],
            }
        except _Refuse as exc:
            return exc.as_dict()

    @tool
    def list_result_drafts(
        self,
        draft_id: Optional[str] = None,
        test_result_id: Optional[str] = None,
        mode: Optional[Literal["NEW", "CORRECTION", "VOID"]] = None,
        draft_status: Optional[Literal["DRAFT", "EXPORTED", "DISCARDED"]] = None,
        test_order_id: Optional[str] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List local result drafts and their disposition before or after export.

        Pure read. Sorted by draft_id ascending.

        Args:
            draft_id: Filter by local draft ID.
            test_result_id: Filter by the lab-issued result ID the draft targets.
            mode: Filter by NEW, CORRECTION or VOID.
            draft_status: Filter by DRAFT, EXPORTED or DISCARDED.
            test_order_id: Filter by BCAC order ID.
            limit: Page size from 1 to 200; default 50.
            offset: Number of matching rows to skip; default 0.
        Returns:
            An object with total (matching record count) and drafts (each row carrying draft_id, mode,
            test_result_id, base_version, order and animal references, accession_id, result,
            completed_at, status and draft_status). No match returns an empty array.
        """
        try:
            self._page_args(limit, offset)
            self._require_choice(mode, MODE_VALUES, "mode")
            self._require_choice(draft_status, DRAFT_STATUS_VALUES, "draft_status")
            rows = sorted(self.config.result_drafts.values(), key=lambda row: row.draft_id)
            matched: List[RabiesResultDraft] = []
            for row in rows:
                if draft_id is not None and row.draft_id != draft_id:
                    continue
                if test_result_id is not None and row.test_result_id != test_result_id:
                    continue
                if mode is not None and row.mode != mode:
                    continue
                if draft_status is not None and row.draft_status != draft_status:
                    continue
                if test_order_id is not None and row.test_order_id != test_order_id:
                    continue
                matched.append(row)
            page = matched[offset : offset + limit]
            return {"total": len(matched), "drafts": [self._draft_response(r) for r in page]}
        except _Refuse as exc:
            return exc.as_dict()


TOOL_CLASS = MountainPublicHealthLab
