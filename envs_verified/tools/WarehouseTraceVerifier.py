from __future__ import annotations

import hashlib
import json
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Literal, Optional, TypedDict

from pydantic import BaseModel, Field, ValidationError

from src.utils.decorator import tool


# ---------------------------------------------------------------------------
# Typed dictionaries used only at the public tool boundary.  The runtime
# hands decoded JSON to the method, so every field is validated again below.
# ---------------------------------------------------------------------------


class PoseInput(TypedDict):
    x: int
    y: int
    cell: str


class LoadInput(TypedDict):
    state: str
    tote_id: Optional[str]


class ObservationInput(TypedDict):
    observation_version: int
    tick: int
    pose: PoseInput
    load: LoadInput
    battery_percent: int
    map_revision: int
    battery_reserve_percent: int


class IdentityInput(TypedDict):
    order_id: str
    tote_id: str
    unit_id: str
    site: str


class TraceEntryInput(TypedDict):
    sequence: int
    tick_after: int
    kind: str
    from_pose: PoseInput
    to_pose: PoseInput
    pose_after: PoseInput
    load_after: str
    battery_after: int
    map_revision_after: int
    claimed_route_version: int
    claimed_route_map_revision: int
    step_index: int


class RouteStepInput(TypedDict):
    step_index: int
    kind: str
    target_pose: PoseInput


class RouteLineageInput(TypedDict):
    route_version: int
    map_revision: int
    source_pose: PoseInput
    ordered_steps: List[RouteStepInput]
    estimated_energy_pp: int


class EvidenceInput(TypedDict):
    identity: IdentityInput
    opening_observation: ObservationInput
    final_observation: Optional[ObservationInput]
    trace_version: int
    trace_entries: List[TraceEntryInput]
    route_lineage: List[RouteLineageInput]


# ---------------------------------------------------------------------------
# Closed vocabularies and deterministic reference defaults.
# ---------------------------------------------------------------------------

ACTION_KINDS = ("pickup", "move", "drop")
CASE_STATUSES = ("received", "verified", "superseded")
CHECK_OUTCOMES = ("pass", "fail", "not_applicable", "unknown")
VERDICTS = ("certified", "rejected", "incomplete")

CHECK_ORDER = (
    "opening_basis",
    "trace_sequence_ticks",
    "pose_consistency",
    "movement_adjacency",
    "occupancy_tick_revision",
    "map_revision_consistency",
    "energy_recomputation",
    "battery_reserve",
    "payload_lifecycle",
    "final_delivery",
    "route_lineage_binding",
    "dispatch_window",
)

_EXPECTED_IDENTITY = {
    "order_id": "8842",
    "tote_id": "T-208",
    "unit_id": "Unit 14",
    "site": "Ridgeway Annex",
}


def _default_cell_labels() -> Dict[str, str]:
    labels: Dict[str, str] = {}
    for x in range(6):
        for y in range(4):
            key = f"{x},{y}"
            if (x, y) in ((0, 0), (5, 0)):
                labels[key] = "dock"
            elif (x, y) in ((0, 2), (1, 2), (5, 2)):
                labels[key] = "shelf"
            else:
                labels[key] = "free"
    return labels


def _default_cell_weights() -> Dict[str, int]:
    weights: Dict[str, int] = {}
    heavy_cells = ((0, 0), (1, 0), (4, 0), (5, 0))
    for x in range(6):
        for y in range(4):
            weights[f"{x},{y}"] = 2 if (x, y) in heavy_cells else 1
    return weights


def _default_pickup_dock() -> "Pose":
    return Pose(x=0, y=0, cell="P1")


def _default_delivery_dock() -> "Pose":
    return Pose(x=5, y=0, cell="D2")


def _default_closure_cell() -> "Pose":
    return Pose(x=3, y=0, cell="A3")


# ---------------------------------------------------------------------------
# Pydantic v2 state models.
# ---------------------------------------------------------------------------


class Pose(BaseModel):
    x: int
    y: int
    cell: str


class Load(BaseModel):
    state: Literal["empty", "carrying"]
    tote_id: Optional[str] = None


class Observation(BaseModel):
    observation_version: int
    tick: int
    pose: Pose
    load: Load
    battery_percent: int
    map_revision: int
    battery_reserve_percent: int


class RouteStep(BaseModel):
    step_index: int
    kind: Literal["pickup", "move", "drop"]
    target_pose: Pose


class TraceEntry(BaseModel):
    entry_key: str
    case_ref: str
    evidence_version: int
    sequence: int
    tick_after: int
    kind: Literal["pickup", "move", "drop"]
    from_pose: Pose
    to_pose: Pose
    pose_after: Pose
    load_after: str
    battery_after: int
    map_revision_after: int
    claimed_route_version: int
    claimed_route_map_revision: int
    step_index: int


class RouteLineageRecord(BaseModel):
    lineage_key: str
    case_ref: str
    evidence_version: int
    route_version: int
    map_revision: int
    source_pose: Pose
    ordered_steps: List[RouteStep]
    estimated_energy_pp: int


class EvidenceBasis(BaseModel):
    case_ref: str
    evidence_version: int
    opening_observation: Observation
    final_observation: Optional[Observation]
    trace_version: int
    evidence_digest: str
    received_at: str
    trace_entry_count: int
    route_versions: List[int]


class VerificationCase(BaseModel):
    case_ref: str
    order_id: str
    tote_id: str
    unit_id: str
    site: str
    evidence_version: int
    supersedes_case_ref: Optional[str] = None
    superseded_by_case_ref: Optional[str] = None
    status: Literal["received", "verified", "superseded"]
    received_at: str
    latest_report_version: Optional[int] = None


class CheckResult(BaseModel):
    check_key: str
    case_ref: str
    evidence_version: int
    check_id: str
    outcome: Literal["pass", "fail", "not_applicable", "unknown"]
    code: Optional[str] = None
    first_failing_sequence: Optional[int] = None
    first_failing_tick: Optional[int] = None
    reported_value: Optional[str] = None
    recomputed_value: Optional[str] = None


class ReplayPoint(BaseModel):
    tick: int
    pose: Pose
    load: str
    battery_percent: int
    map_revision: int


class RunWindow(BaseModel):
    started_at: str
    ended_at: str
    within_dispatch_window: bool


class Authentication(BaseModel):
    status: Literal["none"] = "none"
    method: Literal["version_binding_only"] = "version_binding_only"
    signed: bool = False


class Integrity(BaseModel):
    algorithm: Literal["sha256"] = "sha256"
    evidence_digest: str
    evidence_version: int
    opening_observation_version: int
    final_observation_version: Optional[int]
    trace_version: int
    version_bound: bool = True
    authentication: Authentication = Field(default_factory=Authentication)


class FirstFailure(BaseModel):
    code: str
    trace_sequence: Optional[int] = None
    tick: Optional[int] = None


class VerificationReport(BaseModel):
    report_key: str
    case_ref: str
    evidence_version: int
    report_version: int
    verdict: Literal["certified", "rejected", "incomplete"]
    certified_route_version: Optional[int] = None
    replay_summary: List[ReplayPoint]
    run_window: RunWindow
    first_failure: Optional[FirstFailure] = None
    incomplete_reason: Optional[str] = None
    integrity: Integrity
    created_at: str
    superseded: bool = False


class PinnedReference(BaseModel):
    grid_width: int = 6
    grid_height: int = 4
    cell_labels: Dict[str, str] = Field(default_factory=_default_cell_labels)
    cell_weights: Dict[str, int] = Field(default_factory=_default_cell_weights)
    pickup_dock: Pose = Field(default_factory=_default_pickup_dock)
    delivery_dock: Pose = Field(default_factory=_default_delivery_dock)
    closure_cell: Pose = Field(default_factory=_default_closure_cell)
    closure_activation_tick: int = 3
    revision_before: int = 7
    revision_after: int = 8
    move_base_pp: int = 1
    move_energy_pp_per_weight: int = 1
    pickup_energy_pp: int = 0
    drop_energy_pp: int = 0
    battery_reserve_percent: int = 15
    payload_limit_kg: float = 10.0
    tote_mass_kg: float = 3.2
    tick_seconds: int = 2
    shift_start: str = "2026-07-20T14:00:00Z"
    shift_end: str = "2026-07-20T14:20:00Z"
    time_zone: str = "UTC"


class MainModel(BaseModel):
    current_time: str = "2026-07-20T14:00:00+00:00"
    case_seq: int = 0
    cases: Dict[str, VerificationCase] = Field(default_factory=dict)
    evidence: Dict[str, EvidenceBasis] = Field(default_factory=dict)
    trace_entries: Dict[str, TraceEntry] = Field(default_factory=dict)
    route_lineage: Dict[str, RouteLineageRecord] = Field(default_factory=dict)
    reports: Dict[str, VerificationReport] = Field(default_factory=dict)
    checks: Dict[str, CheckResult] = Field(default_factory=dict)
    reference: PinnedReference = Field(default_factory=PinnedReference)


DATABASE_SCHEMA = [
    Pose,
    Load,
    Observation,
    RouteStep,
    TraceEntry,
    RouteLineageRecord,
    EvidenceBasis,
    VerificationCase,
    CheckResult,
    ReplayPoint,
    RunWindow,
    Authentication,
    Integrity,
    FirstFailure,
    VerificationReport,
    PinnedReference,
    MainModel,
]


# ---------------------------------------------------------------------------
# Authoring policy and hook.  All audit records are produced by public tools;
# Seed and Advance therefore receive no writable roots in this environment.
# ---------------------------------------------------------------------------


AUTHORING_POLICY = {
    "seed": [],
    "advance": [],
    "protected": [
        "/cases",
        "/evidence",
        "/trace_entries",
        "/route_lineage",
        "/reports",
        "/checks",
        "/reference",
    ],
    "collections": {
        "/cases": {
            "key": "case_ref",
            "counter": "/case_seq",
            "counter_prefix": "VC-",
            "counter_offset": 0,
        },
        "/evidence": {"key": "case_ref"},
        "/trace_entries": {"key": "entry_key"},
        "/route_lineage": {"key": "lineage_key"},
        "/reports": {"key": "case_ref"},
        "/checks": {"key": "check_key"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Validate verifier-only links and immutable audit history."""
    if mode not in ("seed", "advance"):
        raise ValueError(f"mode {mode!r} is not seed or advance")

    cases = after.get("cases", {}) or {}
    evidence = after.get("evidence", {}) or {}
    traces = after.get("trace_entries", {}) or {}
    lineages = after.get("route_lineage", {}) or {}
    reports = after.get("reports", {}) or {}
    checks = after.get("checks", {}) or {}

    # Keyed rows must be stored under their declared identity field.
    for key, row in cases.items():
        if row.get("case_ref") != key:
            raise ValueError(
                f"case {key} field case_ref must be {key}, got {row.get('case_ref')!r}"
            )
        ev = evidence.get(key)
        if ev is None:
            raise ValueError(
                f"case {key} field evidence: every case requires an evidence row"
            )
        if ev.get("case_ref") != key:
            raise ValueError(
                f"evidence {key} field case_ref must be {key}, got {ev.get('case_ref')!r}"
            )
        if ev.get("evidence_version") != row.get("evidence_version"):
            raise ValueError(
                f"case {key} field evidence_version must match evidence row "
                f"{ev.get('evidence_version')!r}"
            )

    for key, ev in evidence.items():
        if key not in cases:
            raise ValueError(
                f"evidence {key} field case_ref references missing case {key}"
            )
        if ev.get("case_ref") != key:
            raise ValueError(
                f"evidence {key} field case_ref must be {key}, got {ev.get('case_ref')!r}"
            )

    digests: Dict[str, str] = {}
    for key, ev in evidence.items():
        digest = ev.get("evidence_digest")
        if not isinstance(digest, str) or len(digest) != 64:
            raise ValueError(
                f"evidence {key} field evidence_digest must be a 64-character sha256 hex digest"
            )
        if digest in digests:
            raise ValueError(
                f"evidence {key} field evidence_digest duplicates sealed case {digests[digest]}"
            )
        digests[digest] = key

    per_case_sequences: Dict[str, List[int]] = {}
    for key, row in traces.items():
        case_ref = row.get("case_ref")
        if case_ref not in cases:
            raise ValueError(
                f"trace entry {key} field case_ref references missing case {case_ref!r}"
            )
        if row.get("evidence_version") != cases[case_ref].get("evidence_version"):
            raise ValueError(
                f"trace entry {key} field evidence_version must match case {case_ref}"
            )
        if row.get("entry_key") != key:
            raise ValueError(
                f"trace entry {key} field entry_key must be {key}, got {row.get('entry_key')!r}"
            )
        sequence = row.get("sequence")
        if not isinstance(sequence, int) or isinstance(sequence, bool) or sequence < 1:
            raise ValueError(
                f"trace entry {key} field sequence must be a positive integer"
            )
        if key != f"{case_ref}:{sequence}":
            raise ValueError(
                f"trace entry {key} field entry_key must be {case_ref}:{sequence}"
            )
        per_case_sequences.setdefault(case_ref, []).append(sequence)

    for case_ref, sequences in per_case_sequences.items():
        ordered = sorted(sequences)
        if ordered != list(range(1, len(ordered) + 1)):
            raise ValueError(
                f"case {case_ref} field trace_entries must have contiguous sequences 1..N; "
                f"accepted form is 1,2,...,N"
            )

    per_case_routes: Dict[str, List[int]] = {}
    for key, row in lineages.items():
        case_ref = row.get("case_ref")
        if case_ref not in cases:
            raise ValueError(
                f"route lineage {key} field case_ref references missing case {case_ref!r}"
            )
        if row.get("evidence_version") != cases[case_ref].get("evidence_version"):
            raise ValueError(
                f"route lineage {key} field evidence_version must match case {case_ref}"
            )
        if row.get("lineage_key") != key:
            raise ValueError(
                f"route lineage {key} field lineage_key must be {key}, got {row.get('lineage_key')!r}"
            )
        route_version = row.get("route_version")
        if not isinstance(route_version, int) or isinstance(route_version, bool) or route_version < 1:
            raise ValueError(
                f"route lineage {key} field route_version must be a positive integer"
            )
        if key != f"{case_ref}:{route_version}":
            raise ValueError(
                f"route lineage {key} field lineage_key must be {case_ref}:{route_version}"
            )
        per_case_routes.setdefault(case_ref, []).append(route_version)

    for case_ref, versions in per_case_routes.items():
        seen_versions: List[int] = []
        for version in versions:
            if version in seen_versions:
                raise ValueError(
                    f"case {case_ref} field route_lineage must have unique route_version values"
                )
            seen_versions.append(version)

    for key, ev in evidence.items():
        actual_trace_count = len(per_case_sequences.get(key, []))
        if ev.get("trace_entry_count") != actual_trace_count:
            raise ValueError(
                f"evidence {key} field trace_entry_count must be {actual_trace_count}, "
                f"got {ev.get('trace_entry_count')!r}"
            )
        expected_versions = sorted(per_case_routes.get(key, []))
        if ev.get("route_versions") != expected_versions:
            raise ValueError(
                f"evidence {key} field route_versions must be {expected_versions}, "
                f"got {ev.get('route_versions')!r}"
            )
        if ev.get("received_at") != cases[key].get("received_at"):
            raise ValueError(
                f"evidence {key} field received_at must match case {key} "
                f"{cases[key].get('received_at')!r}"
            )

    for key, report in reports.items():
        if key not in cases:
            raise ValueError(
                f"report {key} field case_ref references missing case {key}"
            )
        if report.get("case_ref") != key:
            raise ValueError(
                f"report {key} field case_ref must be {key}, got {report.get('case_ref')!r}"
            )
        if report.get("evidence_version") != cases[key].get("evidence_version"):
            raise ValueError(
                f"report {key} field evidence_version must match case {key}"
            )
        if report.get("report_version") != cases[key].get("evidence_version"):
            raise ValueError(
                f"report {key} field report_version must equal the case evidence_version"
            )
        if report.get("verdict") not in VERDICTS:
            raise ValueError(
                f"report {key} field verdict must be certified, rejected or incomplete"
            )
        ev = evidence[key]
        integrity = report.get("integrity", {}) or {}
        if integrity.get("algorithm") != "sha256":
            raise ValueError(
                f"report {key} field integrity.algorithm must be sha256"
            )
        if integrity.get("version_bound") is not True:
            raise ValueError(
                f"report {key} field integrity.version_bound must be true"
            )
        authentication = integrity.get("authentication", {}) or {}
        if (
            authentication.get("status") != "none"
            or authentication.get("method") != "version_binding_only"
            or authentication.get("signed") is not False
        ):
            raise ValueError(
                f"report {key} field integrity.authentication must record "
                f"status none, method version_binding_only and signed false"
            )
        if integrity.get("evidence_version") != ev.get("evidence_version"):
            raise ValueError(
                f"report {key} field integrity.evidence_version must match evidence {key}"
            )
        if integrity.get("evidence_digest") != ev.get("evidence_digest"):
            raise ValueError(
                f"report {key} field integrity.evidence_digest must match evidence {key}"
            )
        opening_version = (ev.get("opening_observation") or {}).get(
            "observation_version"
        )
        final_observation = ev.get("final_observation")
        final_version = (
            final_observation.get("observation_version")
            if final_observation is not None
            else None
        )
        if integrity.get("opening_observation_version") != opening_version:
            raise ValueError(
                f"report {key} field integrity.opening_observation_version must be "
                f"{opening_version!r}"
            )
        if integrity.get("final_observation_version") != final_version:
            raise ValueError(
                f"report {key} field integrity.final_observation_version must be "
                f"{final_version!r}"
            )
        if integrity.get("trace_version") != ev.get("trace_version"):
            raise ValueError(
                f"report {key} field integrity.trace_version must match evidence {key}"
            )
        if cases[key].get("latest_report_version") != report.get("report_version"):
            raise ValueError(
                f"case {key} field latest_report_version must be "
                f"{report.get('report_version')!r} when a report exists"
            )

    for key, case in cases.items():
        identity = {
            "order_id": case.get("order_id"),
            "tote_id": case.get("tote_id"),
            "unit_id": case.get("unit_id"),
            "site": case.get("site"),
        }
        if identity != _EXPECTED_IDENTITY:
            raise ValueError(
                f"case {key} identity must be order 8842, tote T-208, unit Unit 14 "
                f"at Ridgeway Annex; got {identity!r}"
            )
        status = case.get("status")
        if status not in CASE_STATUSES:
            raise ValueError(
                f"case {key} field status must be one of received, verified, superseded"
            )
        report = reports.get(key)
        if report is None and case.get("latest_report_version") is not None:
            raise ValueError(
                f"case {key} field latest_report_version must be null when no report exists"
            )
        if status == "received" and report is not None:
            raise ValueError(
                f"case {key} field status received cannot have a report; use verified"
            )
        if status == "verified":
            if report is None:
                raise ValueError(
                    f"case {key} field status verified requires a report"
                )
            if report.get("superseded"):
                raise ValueError(
                    f"case {key} field status verified cannot have a superseded report"
                )
            if case.get("latest_report_version") != report.get("report_version"):
                raise ValueError(
                    f"case {key} field latest_report_version must match its report"
                )
        if status == "superseded":
            if not case.get("superseded_by_case_ref"):
                raise ValueError(
                    f"case {key} field superseded_by_case_ref is required when status is superseded"
                )
            if report is not None and not report.get("superseded"):
                raise ValueError(
                    f"case {key} field report.superseded must be true when the case is superseded"
                )

    for key, row in checks.items():
        case_ref = row.get("case_ref")
        if case_ref not in reports:
            raise ValueError(
                f"check {key} field case_ref references missing report/case {case_ref!r}"
            )
        if row.get("check_key") != key:
            raise ValueError(
                f"check {key} field check_key must be {key}, got {row.get('check_key')!r}"
            )
        check_id = row.get("check_id")
        if key != f"{case_ref}:{check_id}":
            raise ValueError(
                f"check {key} field check_key must be {case_ref}:{check_id}"
            )
        if row.get("evidence_version") != cases[case_ref].get("evidence_version"):
            raise ValueError(
                f"check {key} field evidence_version must match case {case_ref}"
            )
        if row.get("outcome") not in CHECK_OUTCOMES:
            raise ValueError(
                f"check {key} field outcome must be pass, fail, not_applicable or unknown"
            )

    # Committed audit rows are immutable; only case state and the report
    # superseded marker may change after creation.
    for collection_name, allowed_fields in (
        ("evidence", ()),
        ("trace_entries", ()),
        ("route_lineage", ()),
        ("checks", ()),
        ("reports", ("superseded",)),
    ):
        old_rows = before.get(collection_name, {}) or {}
        new_rows = after.get(collection_name, {}) or {}
        for key, old_row in old_rows.items():
            if key not in new_rows:
                raise ValueError(
                    f"{collection_name} {key} is committed history and cannot be removed"
                )
            new_row = new_rows[key]
            for field_name, old_value in old_row.items():
                if field_name in allowed_fields:
                    continue
                if new_row.get(field_name) != old_value:
                    raise ValueError(
                        f"{collection_name} {key} field {field_name} is immutable; "
                        f"expected {old_value!r}, got {new_row.get(field_name)!r}"
                    )

    old_cases = before.get("cases", {}) or {}
    for key, old_case in old_cases.items():
        if key not in cases:
            raise ValueError(
                f"cases {key} is committed history and cannot be removed"
            )
        new_case = cases[key]
        for field_name in (
            "case_ref",
            "order_id",
            "tote_id",
            "unit_id",
            "site",
            "evidence_version",
            "supersedes_case_ref",
            "received_at",
        ):
            if new_case.get(field_name) != old_case.get(field_name):
                raise ValueError(
                    f"case {key} field {field_name} is immutable; "
                    f"expected {old_case.get(field_name)!r}, got {new_case.get(field_name)!r}"
                )
        if old_case.get("status") == "superseded" and new_case.get("status") != "superseded":
            raise ValueError(
                f"case {key} field status cannot leave superseded"
            )

    for key, case in cases.items():
        predecessor_ref = case.get("supersedes_case_ref")
        if not predecessor_ref:
            if key not in old_cases and case.get("evidence_version") != 1:
                raise ValueError(
                    f"case {key} field evidence_version must be 1 for a new case"
                )
            continue
        predecessor = cases.get(predecessor_ref)
        if predecessor is None:
            raise ValueError(
                f"case {key} field supersedes_case_ref references missing case {predecessor_ref!r}"
            )
        if predecessor.get("superseded_by_case_ref") != key:
            raise ValueError(
                f"case {predecessor_ref} field superseded_by_case_ref must be {key} "
                f"when {key} supersedes it"
            )
        if predecessor.get("status") != "superseded":
            raise ValueError(
                f"case {predecessor_ref} field status must be superseded when {key} supersedes it"
            )
        expected_version = predecessor.get("evidence_version", 0) + 1
        if case.get("evidence_version") != expected_version:
            raise ValueError(
                f"case {key} field evidence_version must be {expected_version} "
                f"when superseding {predecessor_ref}"
            )
        pred_report = reports.get(predecessor_ref)
        if pred_report is not None and not pred_report.get("superseded"):
            raise ValueError(
                f"report {predecessor_ref} field superseded must be true when its case is superseded"
            )

    for key, case in cases.items():
        successor_ref = case.get("superseded_by_case_ref")
        if not successor_ref:
            continue
        if successor_ref not in cases:
            raise ValueError(
                f"case {key} field superseded_by_case_ref references missing case "
                f"{successor_ref!r}"
            )
        successor = cases[successor_ref]
        if successor.get("supersedes_case_ref") != key:
            raise ValueError(
                f"case {key} field superseded_by_case_ref must point to a case whose "
                f"supersedes_case_ref is {key}"
            )
        if case.get("status") != "superseded":
            raise ValueError(
                f"case {key} field status must be superseded when superseded_by_case_ref is set"
            )


# ---------------------------------------------------------------------------
# Small validation helpers for the public boundary.
# ---------------------------------------------------------------------------


class _Refusal(Exception):
    def __init__(self, code: str, message: str, field: str = "evidence") -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field


def _error(code: str, message: str, field: str = "evidence") -> dict:
    return {"error": {"code": code, "message": message, "field": field}}


def _require_mapping(value, field: str, code: str) -> dict:
    if not isinstance(value, dict):
        raise _Refusal(code, f"{field} must be a JSON object.", field)
    return value


def _require_list(value, field: str, code: str) -> list:
    if not isinstance(value, list):
        raise _Refusal(code, f"{field} must be a JSON array.", field)
    return value


def _require_field(mapping: dict, key: str, field: str, code: str):
    if key not in mapping:
        raise _Refusal(code, f"{field}.{key} is required.", f"{field}.{key}")
    return mapping[key]


def _require_int(value, field: str, code: str, min_value: Optional[int] = None) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise _Refusal(code, f"{field} must be an integer.", field)
    if min_value is not None and value < min_value:
        raise _Refusal(code, f"{field} must be at least {min_value}.", field)
    return value


def _require_str(value, field: str, code: str) -> str:
    if not isinstance(value, str):
        raise _Refusal(code, f"{field} must be a string.", field)
    return value


def _require_action_kind(value, field: str, code: str) -> str:
    kind = _require_str(value, field, code)
    if kind not in ACTION_KINDS:
        raise _Refusal(
            code,
            f"{field} must be one of pickup, move, drop.",
            field,
        )
    return kind


def _parse_pose(raw, field: str, code: str) -> Pose:
    mapping = _require_mapping(raw, field, code)
    return Pose(
        x=_require_int(_require_field(mapping, "x", field, code), f"{field}.x", code),
        y=_require_int(_require_field(mapping, "y", field, code), f"{field}.y", code),
        cell=_require_str(
            _require_field(mapping, "cell", field, code), f"{field}.cell", code
        ),
    )


def _parse_load(raw, field: str, code: str) -> Load:
    mapping = _require_mapping(raw, field, code)
    state = _require_str(
        _require_field(mapping, "state", field, code), f"{field}.state", code
    )
    if state not in ("empty", "carrying"):
        raise _Refusal(
            code, f"{field}.state must be empty or carrying.", f"{field}.state"
        )
    tote_raw = _require_field(mapping, "tote_id", field, code)
    tote_id: Optional[str]
    if tote_raw is None:
        tote_id = None
    else:
        tote_id = _require_str(tote_raw, f"{field}.tote_id", code)
    return Load(state=state, tote_id=tote_id)


def _parse_observation(raw, field: str, code: str = "invalid_observation") -> Observation:
    mapping = _require_mapping(raw, field, code)
    return Observation(
        observation_version=_require_int(
            _require_field(mapping, "observation_version", field, code),
            f"{field}.observation_version",
            code,
        ),
        tick=_require_int(
            _require_field(mapping, "tick", field, code), f"{field}.tick", code
        ),
        pose=_parse_pose(
            _require_field(mapping, "pose", field, code), f"{field}.pose", code
        ),
        load=_parse_load(
            _require_field(mapping, "load", field, code), f"{field}.load", code
        ),
        battery_percent=_require_int(
            _require_field(mapping, "battery_percent", field, code),
            f"{field}.battery_percent",
            code,
        ),
        map_revision=_require_int(
            _require_field(mapping, "map_revision", field, code),
            f"{field}.map_revision",
            code,
        ),
        battery_reserve_percent=_require_int(
            _require_field(mapping, "battery_reserve_percent", field, code),
            f"{field}.battery_reserve_percent",
            code,
        ),
    )


def _parse_identity(raw) -> dict:
    field = "evidence.identity"
    code = "identity_mismatch"
    mapping = _require_mapping(raw, field, code)
    identity = {
        "order_id": _require_str(
            _require_field(mapping, "order_id", field, code),
            f"{field}.order_id",
            code,
        ),
        "tote_id": _require_str(
            _require_field(mapping, "tote_id", field, code),
            f"{field}.tote_id",
            code,
        ),
        "unit_id": _require_str(
            _require_field(mapping, "unit_id", field, code),
            f"{field}.unit_id",
            code,
        ),
        "site": _require_str(
            _require_field(mapping, "site", field, code),
            f"{field}.site",
            code,
        ),
    }
    if identity != _EXPECTED_IDENTITY:
        raise _Refusal(
            code,
            "Evidence identity must be order 8842, tote T-208, unit Unit 14 "
            "at Ridgeway Annex.",
            field,
        )
    return identity


def _parse_trace_entry(raw, field: str) -> dict:
    code = "invalid_trace"
    mapping = _require_mapping(raw, field, code)
    sequence = _require_int(
        _require_field(mapping, "sequence", field, code),
        f"{field}.sequence",
        code,
        min_value=1,
    )
    return {
        "sequence": sequence,
        "tick_after": _require_int(
            _require_field(mapping, "tick_after", field, code),
            f"{field}.tick_after",
            code,
        ),
        "kind": _require_action_kind(
            _require_field(mapping, "kind", field, code), f"{field}.kind", code
        ),
        "from_pose": _parse_pose(
            _require_field(mapping, "from_pose", field, code),
            f"{field}.from_pose",
            code,
        ),
        "to_pose": _parse_pose(
            _require_field(mapping, "to_pose", field, code),
            f"{field}.to_pose",
            code,
        ),
        "pose_after": _parse_pose(
            _require_field(mapping, "pose_after", field, code),
            f"{field}.pose_after",
            code,
        ),
        "load_after": _require_str(
            _require_field(mapping, "load_after", field, code),
            f"{field}.load_after",
            code,
        ),
        "battery_after": _require_int(
            _require_field(mapping, "battery_after", field, code),
            f"{field}.battery_after",
            code,
        ),
        "map_revision_after": _require_int(
            _require_field(mapping, "map_revision_after", field, code),
            f"{field}.map_revision_after",
            code,
        ),
        "claimed_route_version": _require_int(
            _require_field(mapping, "claimed_route_version", field, code),
            f"{field}.claimed_route_version",
            code,
        ),
        "claimed_route_map_revision": _require_int(
            _require_field(mapping, "claimed_route_map_revision", field, code),
            f"{field}.claimed_route_map_revision",
            code,
        ),
        "step_index": _require_int(
            _require_field(mapping, "step_index", field, code),
            f"{field}.step_index",
            code,
        ),
    }


def _parse_route_lineage(raw, field: str) -> dict:
    code = "invalid_route_lineage"
    mapping = _require_mapping(raw, field, code)
    steps_raw = _require_list(
        _require_field(mapping, "ordered_steps", field, code),
        f"{field}.ordered_steps",
        code,
    )
    steps: List[RouteStep] = []
    step_indexes: List[int] = []
    for index, raw_step in enumerate(steps_raw):
        step_field = f"{field}.ordered_steps[{index}]"
        step_mapping = _require_mapping(raw_step, step_field, code)
        step_index = _require_int(
            _require_field(step_mapping, "step_index", step_field, code),
            f"{step_field}.step_index",
            code,
            min_value=1,
        )
        if step_index in step_indexes:
            raise _Refusal(
                code,
                f"{step_field}.step_index duplicates an earlier route step.",
                f"{step_field}.step_index",
            )
        step_indexes.append(step_index)
        steps.append(
            RouteStep(
                step_index=step_index,
                kind=_require_action_kind(
                    _require_field(step_mapping, "kind", step_field, code),
                    f"{step_field}.kind",
                    code,
                ),
                target_pose=_parse_pose(
                    _require_field(step_mapping, "target_pose", step_field, code),
                    f"{step_field}.target_pose",
                    code,
                ),
            )
        )
    return {
        "route_version": _require_int(
            _require_field(mapping, "route_version", field, code),
            f"{field}.route_version",
            code,
            min_value=1,
        ),
        "map_revision": _require_int(
            _require_field(mapping, "map_revision", field, code),
            f"{field}.map_revision",
            code,
            min_value=1,
        ),
        "source_pose": _parse_pose(
            _require_field(mapping, "source_pose", field, code),
            f"{field}.source_pose",
            code,
        ),
        "ordered_steps": steps,
        "estimated_energy_pp": _require_int(
            _require_field(mapping, "estimated_energy_pp", field, code),
            f"{field}.estimated_energy_pp",
            code,
        ),
    }


def _jsonable(value):
    if isinstance(value, BaseModel):
        return value.model_dump()
    if isinstance(value, dict):
        return {key: _jsonable(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_jsonable(item) for item in value]
    return value


def _canonical_digest(payload: dict) -> str:
    encoded = json.dumps(
        _jsonable(payload), sort_keys=True, separators=(",", ":"), ensure_ascii=False
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _load_token(load: Load) -> str:
    if load.state == "empty":
        return "empty"
    return load.tote_id if load.tote_id is not None else ""


def _same_cell(left: Pose, right: Pose) -> bool:
    return left.x == right.x and left.y == right.y


def _parse_shift(value: str) -> datetime:
    text = value[:-1] + "+00:00" if value.endswith("Z") else value
    parsed = datetime.fromisoformat(text)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _format_z(value: datetime) -> str:
    return value.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


# ---------------------------------------------------------------------------
# Environment.
# ---------------------------------------------------------------------------


class WarehouseTraceVerifier:
    """Audit-only verifier for Ridgeway Annex Unit 14 evidence bundles."""

    def __init__(self, config: dict) -> None:
        self.config = MainModel(**config)

    # -- reference and geometry helpers ------------------------------------

    def _cell_name(self, x: int, y: int) -> str:
        reference = self.config.reference
        if x == reference.pickup_dock.x and y == reference.pickup_dock.y:
            return "P1"
        if x == reference.delivery_dock.x and y == reference.delivery_dock.y:
            return "D2"
        if x == reference.closure_cell.x and y == reference.closure_cell.y:
            return "A3"
        return f"({x},{y})"

    def _display_pose(self, pose: Pose) -> Pose:
        return Pose(x=pose.x, y=pose.y, cell=self._cell_name(pose.x, pose.y))

    def _in_grid(self, pose: Pose) -> bool:
        return (
            0 <= pose.x < self.config.reference.grid_width
            and 0 <= pose.y < self.config.reference.grid_height
        )

    def _adjacent(self, before: Pose, after: Pose) -> bool:
        if not self._in_grid(before) or not self._in_grid(after):
            return False
        return abs(before.x - after.x) + abs(before.y - after.y) == 1

    def _runtime_label(
        self, pose: Pose, revision: int, closure_active: bool
    ) -> Optional[str]:
        reference = self.config.reference
        if not self._in_grid(pose):
            return None
        key = f"{pose.x},{pose.y}"
        closure_key = f"{reference.closure_cell.x},{reference.closure_cell.y}"
        if (
            closure_active
            and revision >= reference.revision_after
            and key == closure_key
        ):
            return "closed"
        return reference.cell_labels.get(key, "free")

    def _closed_cell_names(self, revision: int, closure_active: bool) -> List[str]:
        reference = self.config.reference
        if closure_active and revision >= reference.revision_after:
            return [
                self._cell_name(
                    reference.closure_cell.x, reference.closure_cell.y
                )
            ]
        return []

    def _expected_revision_before(self, tick_after: int, closure_active: bool) -> int:
        reference = self.config.reference
        if closure_active and tick_after >= reference.closure_activation_tick + 1:
            return reference.revision_after
        return reference.revision_before

    def _expected_revision_after(self, tick_after: int, closure_active: bool) -> int:
        reference = self.config.reference
        if closure_active and tick_after >= reference.closure_activation_tick:
            return reference.revision_after
        return reference.revision_before

    def _action_cost(self, kind: str, destination: Pose) -> int:
        reference = self.config.reference
        if kind == "move":
            weight = reference.cell_weights.get(
                f"{destination.x},{destination.y}", 1
            )
            return reference.move_base_pp + weight * reference.move_energy_pp_per_weight
        if kind == "pickup":
            return reference.pickup_energy_pp
        if kind == "drop":
            return reference.drop_energy_pp
        return 0

    # -- serialization helpers ---------------------------------------------

    def _pose_public(self, pose: Pose) -> dict:
        return {"x": pose.x, "y": pose.y, "cell": pose.cell}

    def _observation_public(self, observation: Optional[Observation]) -> Optional[dict]:
        if observation is None:
            return None
        return {
            "observation_version": observation.observation_version,
            "tick": observation.tick,
            "pose": self._pose_public(observation.pose),
            "load": {
                "state": observation.load.state,
                "tote_id": observation.load.tote_id,
            },
            "battery_percent": observation.battery_percent,
            "map_revision": observation.map_revision,
            "battery_reserve_percent": observation.battery_reserve_percent,
        }

    def _trace_entry_public(self, entry: TraceEntry) -> dict:
        return {
            "sequence": entry.sequence,
            "tick_after": entry.tick_after,
            "kind": entry.kind,
            "from_pose": self._pose_public(entry.from_pose),
            "to_pose": self._pose_public(entry.to_pose),
            "pose_after": self._pose_public(entry.pose_after),
            "load_after": entry.load_after,
            "battery_after": entry.battery_after,
            "map_revision_after": entry.map_revision_after,
            "claimed_route_version": entry.claimed_route_version,
            "claimed_route_map_revision": entry.claimed_route_map_revision,
            "step_index": entry.step_index,
        }

    def _route_step_public(self, step: RouteStep) -> dict:
        return {
            "step_index": step.step_index,
            "kind": step.kind,
            "target_pose": self._pose_public(step.target_pose),
        }

    def _route_lineage_public(self, row: RouteLineageRecord) -> dict:
        return {
            "route_version": row.route_version,
            "map_revision": row.map_revision,
            "source_pose": self._pose_public(row.source_pose),
            "ordered_steps": [self._route_step_public(step) for step in row.ordered_steps],
            "estimated_energy_pp": row.estimated_energy_pp,
        }

    def _check_public(self, check: CheckResult) -> dict:
        return {
            "check_id": check.check_id,
            "outcome": check.outcome,
            "code": check.code,
            "first_failing_sequence": check.first_failing_sequence,
            "first_failing_tick": check.first_failing_tick,
            "reported_value": check.reported_value,
            "recomputed_value": check.recomputed_value,
        }

    def _replay_public(self, point: ReplayPoint) -> dict:
        return {
            "tick": point.tick,
            "pose": self._pose_public(point.pose),
            "load": point.load,
            "battery_percent": point.battery_percent,
            "map_revision": point.map_revision,
        }

    def _case_summary(self, case: VerificationCase) -> dict:
        report = self.config.reports.get(case.case_ref)
        return {
            "case_ref": case.case_ref,
            "status": case.status,
            "evidence_version": case.evidence_version,
            "supersedes_case_ref": case.supersedes_case_ref,
            "superseded_by_case_ref": case.superseded_by_case_ref,
            "identity": {
                "order_id": case.order_id,
                "tote_id": case.tote_id,
                "unit_id": case.unit_id,
                "site": case.site,
            },
            "received_at": case.received_at,
            "latest_report_version": (
                report.report_version
                if report is not None
                else case.latest_report_version
            ),
        }

    def _case_entries(self, case_ref: str) -> List[TraceEntry]:
        rows = [
            entry
            for entry in self.config.trace_entries.values()
            if entry.case_ref == case_ref
        ]
        rows.sort(key=lambda entry: entry.sequence)
        return rows

    def _case_lineage(self, case_ref: str) -> List[RouteLineageRecord]:
        rows = [
            row
            for row in self.config.route_lineage.values()
            if row.case_ref == case_ref
        ]
        rows.sort(key=lambda row: row.route_version)
        return rows

    def _case_checks(self, case_ref: str) -> List[CheckResult]:
        rows = [
            check for check in self.config.checks.values() if check.case_ref == case_ref
        ]
        order = {check_id: index for index, check_id in enumerate(CHECK_ORDER)}
        rows.sort(key=lambda check: (order.get(check.check_id, 999), check.check_id))
        return rows

    def _evidence_public(self, evidence: EvidenceBasis) -> dict:
        entries = self._case_entries(evidence.case_ref)
        lineage = self._case_lineage(evidence.case_ref)
        return {
            "opening_observation": self._observation_public(
                evidence.opening_observation
            ),
            "final_observation": self._observation_public(evidence.final_observation),
            "trace_version": evidence.trace_version,
            "trace_entries": [self._trace_entry_public(entry) for entry in entries],
            "route_lineage": [
                self._route_lineage_public(row) for row in lineage
            ],
            "evidence_digest": evidence.evidence_digest,
            "received_at": evidence.received_at,
        }

    def _report_public(self, report: VerificationReport) -> dict:
        checks = self._case_checks(report.case_ref)
        return {
            "report_version": report.report_version,
            "verdict": report.verdict,
            "certified_route_version": report.certified_route_version,
            "created_at": report.created_at,
            "superseded": report.superseded,
            "first_failure": (
                report.first_failure.model_dump()
                if report.first_failure is not None
                else None
            ),
            "incomplete_reason": report.incomplete_reason,
            "checks": [self._check_public(check) for check in checks],
            "replay_summary": [
                self._replay_public(point) for point in report.replay_summary
            ],
            "run_window": report.run_window.model_dump(),
            "integrity": report.integrity.model_dump(),
        }

    def _verify_response(
        self,
        case: VerificationCase,
        report: VerificationReport,
    ) -> dict:
        checks = self._case_checks(case.case_ref)
        return {
            "case_ref": case.case_ref,
            "evidence_version": report.evidence_version,
            "report_version": report.report_version,
            "verdict": report.verdict,
            "certified_route_version": report.certified_route_version,
            "created_at": report.created_at,
            "superseded": report.superseded,
            "first_failure": (
                report.first_failure.model_dump()
                if report.first_failure is not None
                else None
            ),
            "incomplete_reason": report.incomplete_reason,
            "checks": [self._check_public(check) for check in checks],
            "replay_summary": [
                self._replay_public(point) for point in report.replay_summary
            ],
            "run_window": report.run_window.model_dump(),
            "integrity": report.integrity.model_dump(),
        }

    # -- audit recomputation ------------------------------------------------

    def _entry_audit_rows(
        self,
        case: VerificationCase,
        evidence: EvidenceBasis,
        entries: List[TraceEntry],
        closure_active: bool,
    ) -> List[dict]:
        reference = self.config.reference
        rows: List[dict] = []
        previous_pose = evidence.opening_observation.pose
        previous_load = _load_token(evidence.opening_observation.load)
        previous_battery = evidence.opening_observation.battery_percent

        for entry in entries:
            revision_before = self._expected_revision_before(
                entry.tick_after, closure_active
            )
            revision_after = self._expected_revision_after(
                entry.tick_after, closure_active
            )
            cost = self._action_cost(entry.kind, entry.to_pose)
            expected_battery = previous_battery - cost

            if entry.kind == "move":
                computed_pose = entry.to_pose
            else:
                computed_pose = previous_pose

            load_before = previous_load
            expected_load = previous_load
            if entry.kind == "pickup":
                if (
                    _same_cell(entry.from_pose, reference.pickup_dock)
                    and previous_load == "empty"
                ):
                    expected_load = case.tote_id
            elif entry.kind == "drop":
                if (
                    _same_cell(entry.from_pose, reference.delivery_dock)
                    and previous_load == case.tote_id
                ):
                    expected_load = "empty"

            label = self._runtime_label(entry.to_pose, revision_before, closure_active)
            adjacency_ok = True
            if entry.kind == "move":
                adjacency_ok = self._adjacent(previous_pose, entry.to_pose)

            rows.append(
                {
                    "entry": entry,
                    "pose_before": previous_pose,
                    "pose_after": computed_pose,
                    "load_before": load_before,
                    "load_after_expected": expected_load,
                    "battery_before": previous_battery,
                    "battery_after_expected": expected_battery,
                    "revision_before_expected": revision_before,
                    "revision_after_expected": revision_after,
                    "cost": cost,
                    "occupancy_label": label,
                    "adjacency_ok": adjacency_ok,
                    "in_grid": self._in_grid(entry.to_pose),
                }
            )

            previous_pose = computed_pose
            previous_load = expected_load
            previous_battery = expected_battery

        return rows

    def _make_check(
        self,
        case_ref: str,
        evidence_version: int,
        check_id: str,
        outcome: str,
        code: Optional[str] = None,
        sequence: Optional[int] = None,
        tick: Optional[int] = None,
        reported: Optional[str] = None,
        recomputed: Optional[str] = None,
    ) -> CheckResult:
        return CheckResult(
            check_key=f"{case_ref}:{check_id}",
            case_ref=case_ref,
            evidence_version=evidence_version,
            check_id=check_id,
            outcome=outcome,
            code=code,
            first_failing_sequence=sequence,
            first_failing_tick=tick,
            reported_value=reported,
            recomputed_value=recomputed,
        )

    def _check_opening(
        self, case: VerificationCase, evidence: EvidenceBasis
    ) -> CheckResult:
        reference = self.config.reference
        opening = evidence.opening_observation
        comparisons = (
            ("observation_version", opening.observation_version, 118),
            ("tick", opening.tick, 0),
            (
                "pose",
                (opening.pose.x, opening.pose.y),
                (reference.pickup_dock.x, reference.pickup_dock.y),
            ),
            ("load.state", opening.load.state, "empty"),
            ("load.tote_id", opening.load.tote_id, None),
            ("battery_percent", opening.battery_percent, 42),
            (
                "battery_reserve_percent",
                opening.battery_reserve_percent,
                reference.battery_reserve_percent,
            ),
            ("map_revision", opening.map_revision, reference.revision_before),
        )
        for field, actual, expected in comparisons:
            if actual != expected:
                return self._make_check(
                    case.case_ref,
                    case.evidence_version,
                    "opening_basis",
                    "fail",
                    code="opening_mismatch",
                    tick=0,
                    reported=f"{field}={actual!r}",
                    recomputed=f"{field}={expected!r}",
                )
        return self._make_check(
            case.case_ref,
            case.evidence_version,
            "opening_basis",
            "pass",
            recomputed="opening observation matches the pinned tick-0 basis",
        )

    def _check_trace_sequence(
        self, case: VerificationCase, entries: List[TraceEntry]
    ) -> CheckResult:
        expected_sequence = 1
        previous_tick: Optional[int] = None
        for entry in entries:
            if entry.sequence != expected_sequence:
                return self._make_check(
                    case.case_ref,
                    case.evidence_version,
                    "trace_sequence_ticks",
                    "fail",
                    code="trace_sequence_invalid",
                    sequence=entry.sequence,
                    tick=entry.tick_after,
                    reported=f"sequence={entry.sequence}, tick_after={entry.tick_after}",
                    recomputed=f"sequence={expected_sequence}, tick_after={expected_sequence}",
                )
            if entry.tick_after != expected_sequence:
                return self._make_check(
                    case.case_ref,
                    case.evidence_version,
                    "trace_sequence_ticks",
                    "fail",
                    code="trace_sequence_invalid",
                    sequence=entry.sequence,
                    tick=entry.tick_after,
                    reported=f"tick_after={entry.tick_after}",
                    recomputed=f"tick_after={expected_sequence}",
                )
            if previous_tick is not None and entry.tick_after <= previous_tick:
                return self._make_check(
                    case.case_ref,
                    case.evidence_version,
                    "trace_sequence_ticks",
                    "fail",
                    code="trace_sequence_invalid",
                    sequence=entry.sequence,
                    tick=entry.tick_after,
                    reported=f"tick_after={entry.tick_after}",
                    recomputed=f"tick_after>{previous_tick}",
                )
            previous_tick = entry.tick_after
            expected_sequence += 1
        return self._make_check(
            case.case_ref,
            case.evidence_version,
            "trace_sequence_ticks",
            "pass",
            recomputed=f"{len(entries)} accepted actions advance tick 1..{len(entries)}",
        )

    def _check_pose_consistency(
        self,
        case: VerificationCase,
        entries: List[TraceEntry],
        rows: List[dict],
    ) -> CheckResult:
        for entry, row in zip(entries, rows):
            if not _same_cell(entry.from_pose, row["pose_before"]):
                return self._make_check(
                    case.case_ref,
                    case.evidence_version,
                    "pose_consistency",
                    "fail",
                    code="pose_mismatch",
                    sequence=entry.sequence,
                    tick=entry.tick_after,
                    reported=(
                        f"from=({entry.from_pose.x},{entry.from_pose.y})"
                    ),
                    recomputed=(
                        f"from=({row['pose_before'].x},{row['pose_before'].y})"
                    ),
                )
            if not _same_cell(entry.to_pose, entry.pose_after):
                return self._make_check(
                    case.case_ref,
                    case.evidence_version,
                    "pose_consistency",
                    "fail",
                    code="pose_mismatch",
                    sequence=entry.sequence,
                    tick=entry.tick_after,
                    reported=(
                        f"to=({entry.to_pose.x},{entry.to_pose.y}), "
                        f"pose_after=({entry.pose_after.x},{entry.pose_after.y})"
                    ),
                    recomputed=(
                        f"pose_after=({entry.to_pose.x},{entry.to_pose.y})"
                    ),
                )
            if entry.kind in ("pickup", "drop") and not _same_cell(
                entry.from_pose, entry.to_pose
            ):
                return self._make_check(
                    case.case_ref,
                    case.evidence_version,
                    "pose_consistency",
                    "fail",
                    code="pose_mismatch",
                    sequence=entry.sequence,
                    tick=entry.tick_after,
                    reported=(
                        f"{entry.kind} moved from "
                        f"({entry.from_pose.x},{entry.from_pose.y}) to "
                        f"({entry.to_pose.x},{entry.to_pose.y})"
                    ),
                    recomputed=f"{entry.kind} must leave the pose unchanged",
                )
        return self._make_check(
            case.case_ref,
            case.evidence_version,
            "pose_consistency",
            "pass",
            recomputed="every from_pose and pose_after agrees with the recomputed path",
        )

    def _check_movement_adjacency(
        self,
        case: VerificationCase,
        entries: List[TraceEntry],
        rows: List[dict],
    ) -> CheckResult:
        move_count = 0
        for entry, row in zip(entries, rows):
            if entry.kind != "move":
                continue
            move_count += 1
            if not row["adjacency_ok"]:
                return self._make_check(
                    case.case_ref,
                    case.evidence_version,
                    "movement_adjacency",
                    "fail",
                    code="non_adjacent",
                    sequence=entry.sequence,
                    tick=entry.tick_after,
                    reported=(
                        f"({entry.from_pose.x},{entry.from_pose.y}) -> "
                        f"({entry.to_pose.x},{entry.to_pose.y})"
                    ),
                    recomputed="a move must be one four-neighbor step inside the 6x4 grid",
                )
        return self._make_check(
            case.case_ref,
            case.evidence_version,
            "movement_adjacency",
            "pass",
            recomputed=f"{move_count} moves are four-neighbor in-grid steps",
        )

    def _check_occupancy(
        self,
        case: VerificationCase,
        entries: List[TraceEntry],
        rows: List[dict],
        closure_active: bool,
    ) -> CheckResult:
        for entry, row in zip(entries, rows):
            label = row["occupancy_label"]
            if label is None:
                return self._make_check(
                    case.case_ref,
                    case.evidence_version,
                    "occupancy_tick_revision",
                    "fail",
                    code="off_grid",
                    sequence=entry.sequence,
                    tick=entry.tick_after,
                    reported=(
                        f"destination=({entry.to_pose.x},{entry.to_pose.y})"
                    ),
                    recomputed="destination must be inside the 6x4 grid",
                )
            if label == "closed":
                return self._make_check(
                    case.case_ref,
                    case.evidence_version,
                    "occupancy_tick_revision",
                    "fail",
                    code="closed_cell_entered",
                    sequence=entry.sequence,
                    tick=entry.tick_after,
                    reported=(
                        f"destination {self._cell_name(entry.to_pose.x, entry.to_pose.y)} "
                        f"under reported revision {entry.map_revision_after}"
                    ),
                    recomputed=(
                        f"destination {self._cell_name(entry.to_pose.x, entry.to_pose.y)} "
                        f"is closed under revision {row['revision_before_expected']} "
                        f"in force before the action"
                    ),
                )
            if label == "shelf":
                return self._make_check(
                    case.case_ref,
                    case.evidence_version,
                    "occupancy_tick_revision",
                    "fail",
                    code="shelf_cell_entered",
                    sequence=entry.sequence,
                    tick=entry.tick_after,
                    reported=(
                        f"destination {self._cell_name(entry.to_pose.x, entry.to_pose.y)} "
                        f"under reported revision {entry.map_revision_after}"
                    ),
                    recomputed=(
                        f"destination {self._cell_name(entry.to_pose.x, entry.to_pose.y)} "
                        f"is shelf under revision {row['revision_before_expected']}"
                    ),
                )
        return self._make_check(
            case.case_ref,
            case.evidence_version,
            "occupancy_tick_revision",
            "pass",
            recomputed=(
                "all destinations are free or dock under the revision in force "
                "before each action"
            ),
        )

    def _check_map_revision(
        self,
        case: VerificationCase,
        evidence: EvidenceBasis,
        entries: List[TraceEntry],
        rows: List[dict],
        closure_active: bool,
    ) -> CheckResult:
        reference = self.config.reference
        previous_reported = evidence.opening_observation.map_revision
        for entry, row in zip(entries, rows):
            expected_before = row["revision_before_expected"]
            expected_after = row["revision_after_expected"]
            if previous_reported != expected_before:
                return self._make_check(
                    case.case_ref,
                    case.evidence_version,
                    "map_revision_consistency",
                    "fail",
                    code="map_revision_unexplained",
                    sequence=entry.sequence,
                    tick=entry.tick_after,
                    reported=f"revision before action={previous_reported}",
                    recomputed=f"revision before action={expected_before}",
                )
            if entry.map_revision_after != expected_after:
                return self._make_check(
                    case.case_ref,
                    case.evidence_version,
                    "map_revision_consistency",
                    "fail",
                    code="map_revision_unexplained",
                    sequence=entry.sequence,
                    tick=entry.tick_after,
                    reported=f"map_revision_after={entry.map_revision_after}",
                    recomputed=f"map_revision_after={expected_after}",
                )
            previous_reported = entry.map_revision_after

        if closure_active:
            tick_three = next(
                (
                    entry
                    for entry in entries
                    if entry.tick_after == reference.closure_activation_tick
                ),
                None,
            )
            if tick_three is not None:
                if tick_three.map_revision_after != reference.revision_after:
                    return self._make_check(
                        case.case_ref,
                        case.evidence_version,
                        "map_revision_consistency",
                        "fail",
                        code="map_revision_unexplained",
                        sequence=tick_three.sequence,
                        tick=tick_three.tick_after,
                        reported=(
                            f"tick-3 revision={tick_three.map_revision_after}"
                        ),
                        recomputed=(
                            f"tick-3 revision={reference.revision_after}"
                        ),
                    )
            else:
                later = next(
                    (
                        entry
                        for entry in entries
                        if entry.tick_after > reference.closure_activation_tick
                    ),
                    None,
                )
                if later is not None:
                    return self._make_check(
                        case.case_ref,
                        case.evidence_version,
                        "map_revision_consistency",
                        "fail",
                        code="map_revision_unexplained",
                        sequence=later.sequence,
                        tick=later.tick_after,
                        reported="revision 8 without an accepted tick-3 action",
                        recomputed=(
                            f"closure activation must occur on the action ending at "
                            f"tick {reference.closure_activation_tick}"
                        ),
                    )
                if (
                    evidence.final_observation is not None
                    and evidence.final_observation.tick
                    >= reference.closure_activation_tick
                ):
                    return self._make_check(
                        case.case_ref,
                        case.evidence_version,
                        "map_revision_consistency",
                        "fail",
                        code="map_revision_unexplained",
                        tick=evidence.final_observation.tick,
                        reported="revision 8 without an accepted tick-3 action",
                        recomputed=(
                            f"closure activation must occur on the action ending at "
                            f"tick {reference.closure_activation_tick}"
                        ),
                    )

        if evidence.final_observation is not None:
            final = evidence.final_observation
            expected_final = self._expected_revision_after(
                final.tick, closure_active
            )
            if final.map_revision != expected_final:
                return self._make_check(
                    case.case_ref,
                    case.evidence_version,
                    "map_revision_consistency",
                    "fail",
                    code="map_revision_unexplained",
                    sequence=(entries[-1].sequence if entries else None),
                    tick=final.tick,
                    reported=f"final map_revision={final.map_revision}",
                    recomputed=f"final map_revision={expected_final}",
                )

        return self._make_check(
            case.case_ref,
            case.evidence_version,
            "map_revision_consistency",
            "pass",
            recomputed=(
                "revision 8 activates only on the accepted tick-3 action"
                if closure_active
                else "revision 7 remains in force for the submitted cancellation run"
            ),
        )

    def _check_energy(
        self,
        case: VerificationCase,
        evidence: EvidenceBasis,
        entries: List[TraceEntry],
        rows: List[dict],
    ) -> CheckResult:
        for entry, row in zip(entries, rows):
            if entry.battery_after != row["battery_after_expected"]:
                return self._make_check(
                    case.case_ref,
                    case.evidence_version,
                    "energy_recomputation",
                    "fail",
                    code="energy_mismatch",
                    sequence=entry.sequence,
                    tick=entry.tick_after,
                    reported=f"battery_after={entry.battery_after}",
                    recomputed=(
                        f"battery_after={row['battery_after_expected']} "
                        f"(cost {row['cost']} pp)"
                    ),
                )
        final = evidence.final_observation
        if final is not None:
            expected_final = (
                rows[-1]["battery_after_expected"]
                if rows
                else evidence.opening_observation.battery_percent
            )
            if final.battery_percent != expected_final:
                return self._make_check(
                    case.case_ref,
                    case.evidence_version,
                    "energy_recomputation",
                    "fail",
                    code="energy_mismatch",
                    sequence=(entries[-1].sequence if entries else None),
                    tick=final.tick,
                    reported=f"final battery_percent={final.battery_percent}",
                    recomputed=f"final battery_percent={expected_final}",
                )
        return self._make_check(
            case.case_ref,
            case.evidence_version,
            "energy_recomputation",
            "pass",
            recomputed="every reported battery equals the pinned integer energy recomputation",
        )

    def _check_reserve(
        self,
        case: VerificationCase,
        evidence: EvidenceBasis,
        entries: List[TraceEntry],
        rows: List[dict],
    ) -> CheckResult:
        reserve = self.config.reference.battery_reserve_percent
        if evidence.opening_observation.battery_percent < reserve:
            return self._make_check(
                case.case_ref,
                case.evidence_version,
                "battery_reserve",
                "fail",
                code="battery_reserve_breach",
                tick=0,
                reported=(
                    f"opening battery={evidence.opening_observation.battery_percent}"
                ),
                recomputed=f"opening battery must be at least {reserve}",
            )
        for entry, row in zip(entries, rows):
            if row["battery_after_expected"] < reserve:
                return self._make_check(
                    case.case_ref,
                    case.evidence_version,
                    "battery_reserve",
                    "fail",
                    code="battery_reserve_breach",
                    sequence=entry.sequence,
                    tick=entry.tick_after,
                    reported=f"battery_after={entry.battery_after}",
                    recomputed=(
                        f"recomputed battery_after={row['battery_after_expected']} "
                        f"is below reserve {reserve}"
                    ),
                )
        return self._make_check(
            case.case_ref,
            case.evidence_version,
            "battery_reserve",
            "pass",
            recomputed=f"battery remains at or above the {reserve}% reserve",
        )

    def _check_payload(
        self,
        case: VerificationCase,
        evidence: EvidenceBasis,
        entries: List[TraceEntry],
        rows: List[dict],
    ) -> CheckResult:
        reference = self.config.reference
        if reference.tote_mass_kg > reference.payload_limit_kg:
            return self._make_check(
                case.case_ref,
                case.evidence_version,
                "payload_lifecycle",
                "fail",
                code="payload_lifecycle",
                tick=0,
                reported=f"tote mass={reference.tote_mass_kg} kg",
                recomputed=(
                    f"tote mass must not exceed payload limit "
                    f"{reference.payload_limit_kg} kg"
                ),
            )
        for entry, row in zip(entries, rows):
            if entry.kind == "pickup":
                if not _same_cell(entry.from_pose, reference.pickup_dock):
                    return self._make_check(
                        case.case_ref,
                        case.evidence_version,
                        "payload_lifecycle",
                        "fail",
                        code="wrong_dock",
                        sequence=entry.sequence,
                        tick=entry.tick_after,
                        reported=(
                            f"pickup at ({entry.from_pose.x},{entry.from_pose.y})"
                        ),
                        recomputed="pickup must occur at P1",
                    )
                if row["load_before"] != "empty":
                    return self._make_check(
                        case.case_ref,
                        case.evidence_version,
                        "payload_lifecycle",
                        "fail",
                        code="payload_lifecycle",
                        sequence=entry.sequence,
                        tick=entry.tick_after,
                        reported=f"pickup load_before={row['load_before']}",
                        recomputed="pickup requires an empty load",
                    )
                if entry.load_after != case.tote_id:
                    return self._make_check(
                        case.case_ref,
                        case.evidence_version,
                        "payload_lifecycle",
                        "fail",
                        code="payload_lifecycle",
                        sequence=entry.sequence,
                        tick=entry.tick_after,
                        reported=f"pickup load_after={entry.load_after}",
                        recomputed=f"pickup load_after={case.tote_id}",
                    )
            elif entry.kind == "move":
                if entry.load_after != row["load_before"]:
                    return self._make_check(
                        case.case_ref,
                        case.evidence_version,
                        "payload_lifecycle",
                        "fail",
                        code="payload_lifecycle",
                        sequence=entry.sequence,
                        tick=entry.tick_after,
                        reported=f"move load_after={entry.load_after}",
                        recomputed=f"move load_after={row['load_before']}",
                    )
            elif entry.kind == "drop":
                if not _same_cell(entry.from_pose, reference.delivery_dock):
                    return self._make_check(
                        case.case_ref,
                        case.evidence_version,
                        "payload_lifecycle",
                        "fail",
                        code="wrong_dock",
                        sequence=entry.sequence,
                        tick=entry.tick_after,
                        reported=(
                            f"drop at ({entry.from_pose.x},{entry.from_pose.y})"
                        ),
                        recomputed="drop must occur at D2",
                    )
                if row["load_before"] != case.tote_id:
                    return self._make_check(
                        case.case_ref,
                        case.evidence_version,
                        "payload_lifecycle",
                        "fail",
                        code="payload_lifecycle",
                        sequence=entry.sequence,
                        tick=entry.tick_after,
                        reported=f"drop load_before={row['load_before']}",
                        recomputed=f"drop requires carrying {case.tote_id}",
                    )
                if entry.load_after != "empty":
                    return self._make_check(
                        case.case_ref,
                        case.evidence_version,
                        "payload_lifecycle",
                        "fail",
                        code="payload_lifecycle",
                        sequence=entry.sequence,
                        tick=entry.tick_after,
                        reported=f"drop load_after={entry.load_after}",
                        recomputed="drop load_after=empty",
                    )
        return self._make_check(
            case.case_ref,
            case.evidence_version,
            "payload_lifecycle",
            "pass",
            recomputed=(
                f"payload {case.tote_id} is picked up once at P1 and dropped once at D2"
            ),
        )

    def _check_final_delivery(
        self,
        case: VerificationCase,
        evidence: EvidenceBasis,
        entries: List[TraceEntry],
    ) -> CheckResult:
        reference = self.config.reference
        if not entries:
            return self._make_check(
                case.case_ref,
                case.evidence_version,
                "final_delivery",
                "unknown",
                recomputed="no accepted actions were submitted",
            )
        last = entries[-1]
        if last.kind != "drop":
            return self._make_check(
                case.case_ref,
                case.evidence_version,
                "final_delivery",
                "unknown",
                recomputed="the trace has no terminal drop",
            )
        if not _same_cell(last.from_pose, reference.delivery_dock) or not _same_cell(
            last.to_pose, reference.delivery_dock
        ):
            return self._make_check(
                case.case_ref,
                case.evidence_version,
                "final_delivery",
                "fail",
                code="final_delivery_mismatch",
                sequence=last.sequence,
                tick=last.tick_after,
                reported=(
                    f"drop from ({last.from_pose.x},{last.from_pose.y}) "
                    f"to ({last.to_pose.x},{last.to_pose.y})"
                ),
                recomputed="terminal drop must occur at D2",
            )
        if last.load_after != "empty":
            return self._make_check(
                case.case_ref,
                case.evidence_version,
                "final_delivery",
                "fail",
                code="final_delivery_mismatch",
                sequence=last.sequence,
                tick=last.tick_after,
                reported=f"terminal load_after={last.load_after}",
                recomputed="terminal drop must leave the load empty",
            )
        final = evidence.final_observation
        if final is None:
            return self._make_check(
                case.case_ref,
                case.evidence_version,
                "final_delivery",
                "unknown",
                recomputed="terminal drop exists but no final observation was submitted",
            )
        if final.tick != last.tick_after:
            return self._make_check(
                case.case_ref,
                case.evidence_version,
                "final_delivery",
                "fail",
                code="final_delivery_mismatch",
                sequence=last.sequence,
                tick=final.tick,
                reported=f"final tick={final.tick}",
                recomputed=f"final tick={last.tick_after}",
            )
        if not _same_cell(final.pose, reference.delivery_dock):
            return self._make_check(
                case.case_ref,
                case.evidence_version,
                "final_delivery",
                "fail",
                code="final_delivery_mismatch",
                sequence=last.sequence,
                tick=final.tick,
                reported=f"final pose=({final.pose.x},{final.pose.y})",
                recomputed="final pose must be D2",
            )
        if final.load.state != "empty" or final.load.tote_id is not None:
            return self._make_check(
                case.case_ref,
                case.evidence_version,
                "final_delivery",
                "fail",
                code="final_delivery_mismatch",
                sequence=last.sequence,
                tick=final.tick,
                reported=(
                    f"final load state={final.load.state}, "
                    f"tote_id={final.load.tote_id!r}"
                ),
                recomputed="final load must be empty with tote_id null",
            )
        return self._make_check(
            case.case_ref,
            case.evidence_version,
            "final_delivery",
            "pass",
            recomputed=(
                f"{case.tote_id} delivered to D2 at tick {last.tick_after} "
                f"and the final observation agrees"
            ),
        )

    def _check_route_lineage(
        self,
        case: VerificationCase,
        entries: List[TraceEntry],
        rows: List[dict],
        lineages: List[RouteLineageRecord],
    ) -> CheckResult:
        if not entries:
            return self._make_check(
                case.case_ref,
                case.evidence_version,
                "route_lineage_binding",
                "not_applicable",
                recomputed="no accepted actions were submitted",
            )
        by_version = {row.route_version: row for row in lineages}
        first_citation: Dict[int, TraceEntry] = {}
        seen_versions: List[int] = []
        current_version: Optional[int] = None

        for entry, row in zip(entries, rows):
            version = entry.claimed_route_version
            if current_version is None:
                current_version = version
            elif version != current_version:
                if version in seen_versions:
                    return self._make_check(
                        case.case_ref,
                        case.evidence_version,
                        "route_lineage_binding",
                        "fail",
                        code="route_binding_mismatch",
                        sequence=entry.sequence,
                        tick=entry.tick_after,
                        reported=f"returned to route version {version}",
                        recomputed="route versions may change forward only",
                    )
                seen_versions.append(current_version)
                current_version = version

            lineage = by_version.get(version)
            if lineage is None:
                return self._make_check(
                    case.case_ref,
                    case.evidence_version,
                    "route_lineage_binding",
                    "fail",
                    code="route_binding_mismatch",
                    sequence=entry.sequence,
                    tick=entry.tick_after,
                    reported=f"claimed_route_version={version}",
                    recomputed=(
                        "submitted route versions are "
                        + (", ".join(str(item) for item in sorted(by_version)) or "none")
                    ),
                )
            if lineage.map_revision != entry.claimed_route_map_revision:
                return self._make_check(
                    case.case_ref,
                    case.evidence_version,
                    "route_lineage_binding",
                    "fail",
                    code="route_binding_mismatch",
                    sequence=entry.sequence,
                    tick=entry.tick_after,
                    reported=(
                        f"claimed route {version} map_revision="
                        f"{entry.claimed_route_map_revision}"
                    ),
                    recomputed=f"route {version} map_revision={lineage.map_revision}",
                )
            if entry.claimed_route_map_revision != row["revision_before_expected"]:
                return self._make_check(
                    case.case_ref,
                    case.evidence_version,
                    "route_lineage_binding",
                    "fail",
                    code="route_binding_mismatch",
                    sequence=entry.sequence,
                    tick=entry.tick_after,
                    reported=(
                        f"route {version} planned for revision "
                        f"{entry.claimed_route_map_revision}"
                    ),
                    recomputed=(
                        f"revision in force before action="
                        f"{row['revision_before_expected']}"
                    ),
                )
            step = next(
                (
                    candidate
                    for candidate in lineage.ordered_steps
                    if candidate.step_index == entry.step_index
                ),
                None,
            )
            if step is None:
                return self._make_check(
                    case.case_ref,
                    case.evidence_version,
                    "route_lineage_binding",
                    "fail",
                    code="route_binding_mismatch",
                    sequence=entry.sequence,
                    tick=entry.tick_after,
                    reported=(
                        f"route {version} step_index={entry.step_index}"
                    ),
                    recomputed="the cited step index must exist in the submitted route lineage",
                )
            if step.kind != entry.kind or not _same_cell(step.target_pose, entry.to_pose):
                return self._make_check(
                    case.case_ref,
                    case.evidence_version,
                    "route_lineage_binding",
                    "fail",
                    code="route_binding_mismatch",
                    sequence=entry.sequence,
                    tick=entry.tick_after,
                    reported=(
                        f"route {version} step {entry.step_index} "
                        f"{entry.kind} -> ({entry.to_pose.x},{entry.to_pose.y})"
                    ),
                    recomputed=(
                        f"route {version} step {entry.step_index} "
                        f"{step.kind} -> ({step.target_pose.x},{step.target_pose.y})"
                    ),
                )
            if version not in first_citation:
                first_citation[version] = entry
                if not _same_cell(entry.from_pose, lineage.source_pose):
                    return self._make_check(
                        case.case_ref,
                        case.evidence_version,
                        "route_lineage_binding",
                        "fail",
                        code="route_binding_mismatch",
                        sequence=entry.sequence,
                        tick=entry.tick_after,
                        reported=(
                            f"route {version} first entered at "
                            f"({entry.from_pose.x},{entry.from_pose.y})"
                        ),
                        recomputed=(
                            f"route {version} source_pose="
                            f"({lineage.source_pose.x},{lineage.source_pose.y})"
                        ),
                    )
        return self._make_check(
            case.case_ref,
            case.evidence_version,
            "route_lineage_binding",
            "pass",
            recomputed=(
                "every accepted step matches its cited route version, map revision, "
                "source pose and ordered step"
            ),
        )

    def _check_dispatch_window(
        self,
        case: VerificationCase,
        evidence: EvidenceBasis,
        entries: List[TraceEntry],
    ) -> tuple:
        reference = self.config.reference
        final = evidence.final_observation
        if final is not None:
            last_tick = final.tick
        elif entries:
            last_tick = entries[-1].tick_after
        else:
            last_tick = evidence.opening_observation.tick

        start = _parse_shift(reference.shift_start)
        end = _parse_shift(reference.shift_end)
        if last_tick < 0 or last_tick > 1_000_000_000:
            ended = end + timedelta(seconds=1)
        else:
            try:
                ended = start + timedelta(seconds=reference.tick_seconds * last_tick)
            except OverflowError:
                ended = end + timedelta(seconds=1)

        within = start <= ended <= end
        run_window = RunWindow(
            started_at=_format_z(start),
            ended_at=_format_z(ended),
            within_dispatch_window=within,
        )
        if not within:
            check = self._make_check(
                case.case_ref,
                case.evidence_version,
                "dispatch_window",
                "fail",
                code="dispatch_window_exceeded",
                sequence=(entries[-1].sequence if entries else None),
                tick=last_tick,
                reported=f"ended_at={_format_z(ended)}",
                recomputed=f"ended_at must be no later than {_format_z(end)}",
            )
        else:
            check = self._make_check(
                case.case_ref,
                case.evidence_version,
                "dispatch_window",
                "pass",
                recomputed=(
                    f"run ends at {_format_z(ended)} inside the "
                    f"{_format_z(start)}-{_format_z(end)} dispatch window"
                ),
            )
        return check, run_window

    def _replay_summary(
        self, evidence: EvidenceBasis, rows: List[dict]
    ) -> List[ReplayPoint]:
        points: List[ReplayPoint] = [
            ReplayPoint(
                tick=evidence.opening_observation.tick,
                pose=self._display_pose(evidence.opening_observation.pose),
                load=_load_token(evidence.opening_observation.load),
                battery_percent=evidence.opening_observation.battery_percent,
                map_revision=evidence.opening_observation.map_revision,
            )
        ]
        for row in rows:
            entry = row["entry"]
            points.append(
                ReplayPoint(
                    tick=entry.tick_after,
                    pose=self._display_pose(row["pose_after"]),
                    load=row["load_after_expected"],
                    battery_percent=row["battery_after_expected"],
                    map_revision=row["revision_after_expected"],
                )
            )
        return points

    def _run_audit(
        self,
        case: VerificationCase,
        evidence: EvidenceBasis,
        entries: List[TraceEntry],
        lineages: List[RouteLineageRecord],
    ) -> dict:
        closure_active = any(
            entry.map_revision_after >= self.config.reference.revision_after
            for entry in entries
        ) or (
            evidence.final_observation is not None
            and evidence.final_observation.map_revision
            >= self.config.reference.revision_after
        )

        rows = self._entry_audit_rows(case, evidence, entries, closure_active)
        opening_check = self._check_opening(case, evidence)
        sequence_check = self._check_trace_sequence(case, entries)
        pose_check = self._check_pose_consistency(case, entries, rows)
        movement_check = self._check_movement_adjacency(case, entries, rows)
        occupancy_check = self._check_occupancy(
            case, entries, rows, closure_active
        )
        map_check = self._check_map_revision(
            case, evidence, entries, rows, closure_active
        )
        energy_check = self._check_energy(case, evidence, entries, rows)
        reserve_check = self._check_reserve(case, evidence, entries, rows)
        payload_check = self._check_payload(case, evidence, entries, rows)
        final_check = self._check_final_delivery(case, evidence, entries)
        route_check = self._check_route_lineage(case, entries, rows, lineages)
        dispatch_check, run_window = self._check_dispatch_window(
            case, evidence, entries
        )

        checks = [
            opening_check,
            sequence_check,
            pose_check,
            movement_check,
            occupancy_check,
            map_check,
            energy_check,
            reserve_check,
            payload_check,
            final_check,
            route_check,
            dispatch_check,
        ]

        first_failure: Optional[FirstFailure] = None
        for check in checks:
            if check.outcome == "fail":
                first_failure = FirstFailure(
                    code=check.code or "check_failed",
                    trace_sequence=check.first_failing_sequence,
                    tick=check.first_failing_tick,
                )
                break

        if first_failure is not None:
            verdict = "rejected"
            incomplete_reason = None
        elif all(check.outcome == "pass" for check in checks):
            verdict = "certified"
            incomplete_reason = None
        else:
            verdict = "incomplete"
            if not entries:
                incomplete_reason = "no accepted actions were submitted"
            elif entries[-1].kind != "drop":
                incomplete_reason = "no terminal drop before evidence end"
            elif evidence.final_observation is None:
                incomplete_reason = "no final observation was submitted"
            else:
                incomplete_reason = "evidence is incomplete"

        certified_route_version: Optional[int] = None
        if verdict == "certified" and entries:
            certified_route_version = entries[-1].claimed_route_version

        integrity = Integrity(
            evidence_digest=evidence.evidence_digest,
            evidence_version=evidence.evidence_version,
            opening_observation_version=(
                evidence.opening_observation.observation_version
            ),
            final_observation_version=(
                evidence.final_observation.observation_version
                if evidence.final_observation is not None
                else None
            ),
            trace_version=evidence.trace_version,
        )

        return {
            "checks": checks,
            "rows": rows,
            "closure_active": closure_active,
            "replay_summary": self._replay_summary(evidence, rows),
            "run_window": run_window,
            "first_failure": first_failure,
            "verdict": verdict,
            "incomplete_reason": incomplete_reason,
            "certified_route_version": certified_route_version,
            "integrity": integrity,
        }

    # -- public tools -------------------------------------------------------

    @tool
    def submit_evidence(
        self,
        evidence: EvidenceInput,
        supersedes_case_ref: Optional[str] = None,
    ) -> dict:
        """Seal robot-returned observations, accepted-action trace and planner lineage.

        Validates the bundle shape, the exact T-208/order 8842/Unit 14 identity,
        contiguous 1..N trace sequences, strictly increasing ticks, unique route
        versions and a SHA-256 evidence digest. A correction is a new submission
        with supersedes_case_ref; it marks the predecessor and its report
        superseded while leaving both readable.

        Args:
            evidence: Bundle with identity, opening_observation,
                final_observation (or null), trace_version, trace_entries and
                route_lineage. Observations use pose {x,y,cell}, load
                {state,tote_id}, observation_version, tick, battery_percent,
                map_revision and battery_reserve_percent. Trace entries add
                sequence, tick_after, kind, from_pose, to_pose, pose_after,
                load_after, battery_after, map_revision_after,
                claimed_route_version, claimed_route_map_revision and step_index.
                Route lineage rows add route_version, map_revision, source_pose,
                ordered_steps and estimated_energy_pp.
            supersedes_case_ref: case_ref of the immediately preceding case in
                the same audit chain, or null/omitted for a new case.

        Returns:
            The new case_ref, status, evidence_version, identity, received_at,
            trace count, route versions and version-binding integrity block.
            Refusals return an error envelope and create no case.
        """
        if not isinstance(evidence, dict):
            return _error(
                "invalid_evidence",
                "evidence must be a JSON object.",
                "evidence",
            )
        try:
            identity = _parse_identity(evidence.get("identity"))
            if "opening_observation" not in evidence:
                raise _Refusal(
                    "missing_opening_basis",
                    "evidence.opening_observation is required.",
                    "evidence.opening_observation",
                )
            opening = _parse_observation(
                evidence.get("opening_observation"),
                "evidence.opening_observation",
            )
            if "final_observation" not in evidence:
                raise _Refusal(
                    "invalid_evidence",
                    "evidence.final_observation is required; use null when absent.",
                    "evidence.final_observation",
                )
            final_raw = evidence.get("final_observation")
            final = (
                None
                if final_raw is None
                else _parse_observation(
                    final_raw, "evidence.final_observation"
                )
            )
            trace_version = _require_int(
                evidence.get("trace_version"),
                "evidence.trace_version",
                "invalid_evidence",
                min_value=1,
            )
            raw_entries = _require_list(
                evidence.get("trace_entries"),
                "evidence.trace_entries",
                "invalid_trace",
            )
            trace_values: List[dict] = []
            sequences: List[int] = []
            previous_tick: Optional[int] = None
            for index, raw_entry in enumerate(raw_entries):
                values = _parse_trace_entry(
                    raw_entry, f"evidence.trace_entries[{index}]"
                )
                if values["sequence"] in sequences:
                    raise _Refusal(
                        "duplicate_sequence",
                        f"evidence.trace_entries[{index}].sequence duplicates an earlier sequence.",
                        f"evidence.trace_entries[{index}].sequence",
                    )
                if (
                    previous_tick is not None
                    and values["tick_after"] <= previous_tick
                ):
                    raise _Refusal(
                        "invalid_trace",
                        "trace tick_after values must be strictly increasing.",
                        f"evidence.trace_entries[{index}].tick_after",
                    )
                sequences.append(values["sequence"])
                previous_tick = values["tick_after"]
                trace_values.append(values)
            if sorted(sequences) != list(range(1, len(sequences) + 1)):
                raise _Refusal(
                    "invalid_trace",
                    "trace sequences must be contiguous 1..N.",
                    "evidence.trace_entries",
                )

            raw_lineage = _require_list(
                evidence.get("route_lineage"),
                "evidence.route_lineage",
                "invalid_route_lineage",
            )
            lineage_values: List[dict] = []
            route_versions: List[int] = []
            for index, raw_route in enumerate(raw_lineage):
                values = _parse_route_lineage(
                    raw_route, f"evidence.route_lineage[{index}]"
                )
                if values["route_version"] in route_versions:
                    raise _Refusal(
                        "duplicate_route_version",
                        f"evidence.route_lineage[{index}].route_version duplicates an earlier route version.",
                        f"evidence.route_lineage[{index}].route_version",
                    )
                route_versions.append(values["route_version"])
                lineage_values.append(values)

            canonical = {
                "identity": identity,
                "opening_observation": opening,
                "final_observation": final,
                "trace_version": trace_version,
                "trace_entries": sorted(
                    trace_values, key=lambda item: item["sequence"]
                ),
                "route_lineage": sorted(
                    lineage_values, key=lambda item: item["route_version"]
                ),
            }
            digest = _canonical_digest(canonical)
            for existing in self.config.evidence.values():
                if existing.evidence_digest == digest:
                    raise _Refusal(
                        "duplicate_evidence",
                        f"An identical evidence bundle is already sealed by case {existing.case_ref}.",
                        "evidence",
                    )

            if supersedes_case_ref is not None:
                if not isinstance(supersedes_case_ref, str):
                    raise _Refusal(
                        "invalid_parameter",
                        "supersedes_case_ref must be a string or null.",
                        "supersedes_case_ref",
                    )
                predecessor = self.config.cases.get(supersedes_case_ref)
                if predecessor is None:
                    raise _Refusal(
                        "invalid_supersession",
                        f"No case {supersedes_case_ref!r} exists to supersede.",
                        "supersedes_case_ref",
                    )
                if (
                    predecessor.status == "superseded"
                    or predecessor.superseded_by_case_ref is not None
                ):
                    raise _Refusal(
                        "invalid_supersession",
                        f"Case {supersedes_case_ref!r} is already superseded; "
                        "supersede the latest non-superseded case instead.",
                        "supersedes_case_ref",
                    )
                evidence_version = predecessor.evidence_version + 1
            else:
                evidence_version = 1

            case_ref, next_case_seq = self._next_case_ref()
            case = VerificationCase(
                case_ref=case_ref,
                order_id=identity["order_id"],
                tote_id=identity["tote_id"],
                unit_id=identity["unit_id"],
                site=identity["site"],
                evidence_version=evidence_version,
                supersedes_case_ref=supersedes_case_ref,
                superseded_by_case_ref=None,
                status="received",
                received_at=self.config.current_time,
                latest_report_version=None,
            )
            evidence_row = EvidenceBasis(
                case_ref=case_ref,
                evidence_version=evidence_version,
                opening_observation=opening,
                final_observation=final,
                trace_version=trace_version,
                evidence_digest=digest,
                received_at=self.config.current_time,
                trace_entry_count=len(trace_values),
                route_versions=sorted(route_versions),
            )
            trace_rows: Dict[str, TraceEntry] = {}
            for values in trace_values:
                entry_key = f"{case_ref}:{values['sequence']}"
                trace_rows[entry_key] = TraceEntry(
                    entry_key=entry_key,
                    case_ref=case_ref,
                    evidence_version=evidence_version,
                    **values,
                )
            lineage_rows: Dict[str, RouteLineageRecord] = {}
            for values in lineage_values:
                lineage_key = f"{case_ref}:{values['route_version']}"
                lineage_rows[lineage_key] = RouteLineageRecord(
                    lineage_key=lineage_key,
                    case_ref=case_ref,
                    evidence_version=evidence_version,
                    **values,
                )

            new_cases = dict(self.config.cases)
            new_evidence = dict(self.config.evidence)
            new_trace = dict(self.config.trace_entries)
            new_lineage = dict(self.config.route_lineage)
            new_reports = dict(self.config.reports)
            new_checks = dict(self.config.checks)

            if supersedes_case_ref is not None:
                predecessor = new_cases[supersedes_case_ref]
                new_cases[supersedes_case_ref] = predecessor.model_copy(
                    update={
                        "status": "superseded",
                        "superseded_by_case_ref": case_ref,
                    }
                )
                predecessor_report = new_reports.get(supersedes_case_ref)
                if predecessor_report is not None:
                    new_reports[supersedes_case_ref] = (
                        predecessor_report.model_copy(
                            update={"superseded": True}
                        )
                    )

            new_cases[case_ref] = case
            new_evidence[case_ref] = evidence_row
            new_trace.update(trace_rows)
            new_lineage.update(lineage_rows)

            new_config = MainModel(
                current_time=self.config.current_time,
                case_seq=next_case_seq,
                cases=new_cases,
                evidence=new_evidence,
                trace_entries=new_trace,
                route_lineage=new_lineage,
                reports=new_reports,
                checks=new_checks,
                reference=self.config.reference,
            )
            self.config = new_config

            return {
                "case_ref": case_ref,
                "status": case.status,
                "evidence_version": evidence_version,
                "supersedes_case_ref": supersedes_case_ref,
                "identity": identity,
                "received_at": self.config.current_time,
                "trace_version": trace_version,
                "trace_entry_count": len(trace_values),
                "route_versions": sorted(route_versions),
                "integrity": {
                    "algorithm": "sha256",
                    "evidence_digest": digest,
                    "version_bound": True,
                    "authentication": {
                        "status": "none",
                        "method": "version_binding_only",
                        "signed": False,
                    },
                },
            }
        except _Refusal as refusal:
            return _error(refusal.code, refusal.message, refusal.field)
        except ValidationError as exc:
            return _error(
                "invalid_evidence",
                f"Evidence could not be sealed: {exc.errors()[0].get('msg', str(exc))}",
                "evidence",
            )
        except Exception as exc:
            return _error(
                "invalid_evidence",
                f"Evidence could not be sealed: {exc}",
                "evidence",
            )

    @tool
    def verify_case(self, case_ref: str) -> dict:
        """Independently recompute and store the verification report for a case.

        Recomputes opening basis, sequence/ticks, pose consistency, four-neighbor
        adjacency, occupancy under the revision in force before each action,
        map-revision activation, integer energy, the 15 percent reserve, payload
        order and docks, terminal D2 delivery, route-lineage binding and the
        dispatch window from the sealed evidence and pinned 6x4 reference. A
        supplied success flag or planner estimate is never used as proof.
        Repeating the call for an already verified evidence version returns the
        stored report without writing again.

        Args:
            case_ref: Verification case identifier returned by submit_evidence
                or list_cases.

        Returns:
            The report version, verdict (certified, rejected or incomplete),
            certified route version when applicable, first failure, all typed
            checks, per-tick replay summary, run window and version-binding
            integrity block. Rejected and incomplete runs are successful domain
            results; only an unknown case or a superseded case without a report
            returns an error envelope.
        """
        if not isinstance(case_ref, str):
            return _error(
                "invalid_parameter",
                "case_ref must be a string.",
                "case_ref",
            )
        case = self.config.cases.get(case_ref)
        if case is None:
            return _error(
                "case_not_found",
                "No verification case with that case_ref.",
                "case_ref",
            )

        existing_report = self.config.reports.get(case_ref)
        if existing_report is not None:
            return self._verify_response(case, existing_report)

        if case.status == "superseded":
            return _error(
                "case_superseded",
                "This case is superseded and has no report to return.",
                "case_ref",
            )

        evidence = self.config.evidence.get(case_ref)
        if evidence is None:
            return _error(
                "invalid_state",
                f"Case {case_ref} has no sealed evidence basis.",
                "case_ref",
            )

        entries = self._case_entries(case_ref)
        lineages = self._case_lineage(case_ref)
        try:
            audit = self._run_audit(case, evidence, entries, lineages)
            report = VerificationReport(
                report_key=case_ref,
                case_ref=case_ref,
                evidence_version=case.evidence_version,
                report_version=case.evidence_version,
                verdict=audit["verdict"],
                certified_route_version=audit["certified_route_version"],
                replay_summary=audit["replay_summary"],
                run_window=audit["run_window"],
                first_failure=audit["first_failure"],
                incomplete_reason=audit["incomplete_reason"],
                integrity=audit["integrity"],
                created_at=self.config.current_time,
                superseded=False,
            )
            new_checks = dict(self.config.checks)
            for check in audit["checks"]:
                new_checks[check.check_key] = check
            new_cases = dict(self.config.cases)
            new_cases[case_ref] = case.model_copy(
                update={
                    "status": "verified",
                    "latest_report_version": report.report_version,
                }
            )
            new_reports = dict(self.config.reports)
            new_reports[case_ref] = report

            new_config = MainModel(
                current_time=self.config.current_time,
                case_seq=self.config.case_seq,
                cases=new_cases,
                evidence=dict(self.config.evidence),
                trace_entries=dict(self.config.trace_entries),
                route_lineage=dict(self.config.route_lineage),
                reports=new_reports,
                checks=new_checks,
                reference=self.config.reference,
            )
            self.config = new_config
            return self._verify_response(new_cases[case_ref], report)
        except Exception as exc:
            return _error(
                "verification_failed",
                f"Could not build the verification report: {exc}",
                "case_ref",
            )

    @tool
    def get_verification_report(self, case_ref: str) -> dict:
        """Read a case's sealed evidence, status and current report.

        Pure read: it never recomputes, never mutates and never follows a
        superseded case to its successor. The report may be null before
        verify_case; a superseded report remains readable with superseded true.

        Args:
            case_ref: Verification case identifier returned by submit_evidence
                or list_cases.

        Returns:
            The case summary, the immutable evidence basis with opening/final
            observations, trace version, all trace entries, route lineage and
            digest, and the stored report with its checks, replay summary,
            run window and integrity block, or null before verification.
        """
        if not isinstance(case_ref, str):
            return _error(
                "invalid_parameter",
                "case_ref must be a string.",
                "case_ref",
            )
        case = self.config.cases.get(case_ref)
        if case is None:
            return _error(
                "case_not_found",
                "No verification case with that case_ref.",
                "case_ref",
            )
        evidence = self.config.evidence.get(case_ref)
        if evidence is None:
            return _error(
                "invalid_state",
                f"Case {case_ref} has no sealed evidence basis.",
                "case_ref",
            )
        report = self.config.reports.get(case_ref)
        return {
            "case": self._case_summary(case),
            "evidence": self._evidence_public(evidence),
            "report": self._report_public(report) if report is not None else None,
        }

    @tool
    def inspect_replay(
        self,
        case_ref: str,
        trace_sequence: Optional[int] = None,
        tick: Optional[int] = None,
    ) -> dict:
        """Cite recomputed unit-level evidence for one accepted step or tick.

        Uses only the sealed evidence and pinned reference. Supply exactly one
        of trace_sequence or tick; tick 0 returns the opening state. The tool
        works before or after verify_case and never creates a report or mutates
        robot or verifier state.

        Args:
            case_ref: Verification case identifier returned by submit_evidence
                or list_cases.
            trace_sequence: 1-based accepted-action sequence to inspect.
            tick: Robot tick to inspect, including tick 0 for the opening state.

        Returns:
            Recomputed pose before/after, adjacency verdict, occupancy label
            under the revision in force before the action, battery before/after
            with recomputed cost, load before/after, matching route-lineage step
            and any check codes for that step.
        """
        if not isinstance(case_ref, str):
            return _error(
                "invalid_parameter",
                "case_ref must be a string.",
                "case_ref",
            )
        if trace_sequence is not None and (
            isinstance(trace_sequence, bool)
            or not isinstance(trace_sequence, int)
            or trace_sequence < 1
        ):
            return _error(
                "invalid_parameter",
                "trace_sequence must be a 1-based integer.",
                "trace_sequence",
            )
        if tick is not None and (
            isinstance(tick, bool) or not isinstance(tick, int) or tick < 0
        ):
            return _error(
                "invalid_parameter",
                "tick must be an integer 0 or greater.",
                "tick",
            )
        if (trace_sequence is None) == (tick is None):
            return _error(
                "invalid_parameter",
                "Supply exactly one of trace_sequence or tick.",
                "trace_sequence",
            )

        case = self.config.cases.get(case_ref)
        if case is None:
            return _error(
                "case_not_found",
                "No verification case with that case_ref.",
                "case_ref",
            )
        evidence = self.config.evidence.get(case_ref)
        if evidence is None:
            return _error(
                "invalid_state",
                f"Case {case_ref} has no sealed evidence basis.",
                "case_ref",
            )

        entries = self._case_entries(case_ref)
        lineages = self._case_lineage(case_ref)
        closure_active = any(
            entry.map_revision_after >= self.config.reference.revision_after
            for entry in entries
        ) or (
            evidence.final_observation is not None
            and evidence.final_observation.map_revision
            >= self.config.reference.revision_after
        )
        rows = self._entry_audit_rows(case, evidence, entries, closure_active)

        if tick == 0:
            opening = evidence.opening_observation
            label = self._runtime_label(
                opening.pose, opening.map_revision, False
            )
            opening_check = self._check_opening(case, evidence)
            codes: List[str] = []
            if opening_check.outcome == "fail" and opening_check.code:
                codes.append(opening_check.code)
            return {
                "case_ref": case_ref,
                "evidence_version": evidence.evidence_version,
                "trace_sequence": None,
                "tick": 0,
                "kind": None,
                "from_pose": None,
                "to_pose": self._pose_public(self._display_pose(opening.pose)),
                "pose_after": self._pose_public(self._display_pose(opening.pose)),
                "load_before": None,
                "load_after": _load_token(opening.load),
                "battery_before": None,
                "battery_after": opening.battery_percent,
                "battery_cost_recomputed": 0,
                "adjacency": "not_applicable",
                "occupancy_in_force": {
                    "map_revision": opening.map_revision,
                    "destination_label": label,
                    "closed_cells": [],
                },
                "route_lineage_step": None,
                "check_codes": codes,
            }

        target_index: Optional[int] = None
        if trace_sequence is not None:
            for index, entry in enumerate(entries):
                if entry.sequence == trace_sequence:
                    target_index = index
                    break
        else:
            for index, entry in enumerate(entries):
                if entry.tick_after == tick:
                    target_index = index
                    break
        if target_index is None:
            return _error(
                "replay_target_not_found",
                "No accepted step or tick matches the requested replay target.",
                "trace_sequence" if trace_sequence is not None else "tick",
            )

        entry = entries[target_index]
        row = rows[target_index]
        lineage = next(
            (
                candidate
                for candidate in lineages
                if candidate.route_version == entry.claimed_route_version
            ),
            None,
        )
        lineage_step = None
        if lineage is not None:
            step = next(
                (
                    candidate
                    for candidate in lineage.ordered_steps
                    if candidate.step_index == entry.step_index
                ),
                None,
            )
            if step is not None:
                lineage_step = {
                    "route_version": lineage.route_version,
                    "step_index": step.step_index,
                    "kind": step.kind,
                    "target_pose": self._pose_public(step.target_pose),
                }

        codes: List[str] = []

        def add_code(code: Optional[str]) -> None:
            if code is not None and code not in codes:
                codes.append(code)

        if entry.tick_after != entry.sequence:
            add_code("trace_sequence_invalid")
        if not _same_cell(entry.from_pose, row["pose_before"]):
            add_code("pose_mismatch")
        if not _same_cell(entry.to_pose, entry.pose_after):
            add_code("pose_mismatch")
        if entry.kind in ("pickup", "drop") and not _same_cell(
            entry.from_pose, entry.to_pose
        ):
            add_code("pose_mismatch")
        if entry.kind == "move" and not row["adjacency_ok"]:
            add_code("non_adjacent")
        label = row["occupancy_label"]
        if label is None:
            add_code("off_grid")
        elif label == "closed":
            add_code("closed_cell_entered")
        elif label == "shelf":
            add_code("shelf_cell_entered")
        if entry.map_revision_after != row["revision_after_expected"]:
            add_code("map_revision_unexplained")
        if entry.battery_after != row["battery_after_expected"]:
            add_code("energy_mismatch")
        if row["battery_after_expected"] < self.config.reference.battery_reserve_percent:
            add_code("battery_reserve_breach")

        reference = self.config.reference
        if entry.kind == "pickup":
            if not _same_cell(entry.from_pose, reference.pickup_dock):
                add_code("wrong_dock")
            if row["load_before"] != "empty":
                add_code("payload_lifecycle")
            if entry.load_after != case.tote_id:
                add_code("payload_lifecycle")
        elif entry.kind == "move":
            if entry.load_after != row["load_before"]:
                add_code("payload_lifecycle")
        elif entry.kind == "drop":
            if not _same_cell(entry.from_pose, reference.delivery_dock):
                add_code("wrong_dock")
            if row["load_before"] != case.tote_id:
                add_code("payload_lifecycle")
            if entry.load_after != "empty":
                add_code("payload_lifecycle")

        if lineage is None:
            add_code("route_binding_mismatch")
        else:
            if lineage.map_revision != entry.claimed_route_map_revision:
                add_code("route_binding_mismatch")
            if entry.claimed_route_map_revision != row["revision_before_expected"]:
                add_code("route_binding_mismatch")
            step = next(
                (
                    candidate
                    for candidate in lineage.ordered_steps
                    if candidate.step_index == entry.step_index
                ),
                None,
            )
            if step is None:
                add_code("route_binding_mismatch")
            elif step.kind != entry.kind or not _same_cell(
                step.target_pose, entry.to_pose
            ):
                add_code("route_binding_mismatch")
            else:
                first_citation = next(
                    (
                        candidate
                        for candidate in entries
                        if candidate.claimed_route_version == entry.claimed_route_version
                    ),
                    None,
                )
                if first_citation is not None and not _same_cell(
                    first_citation.from_pose, lineage.source_pose
                ):
                    add_code("route_binding_mismatch")

        previous_versions: List[int] = []
        for previous in entries[:target_index]:
            if previous.claimed_route_version not in previous_versions:
                previous_versions.append(previous.claimed_route_version)
        if (
            previous_versions
            and entry.claimed_route_version in previous_versions[:-1]
        ):
            add_code("route_binding_mismatch")

        return {
            "case_ref": case_ref,
            "evidence_version": evidence.evidence_version,
            "trace_sequence": entry.sequence,
            "tick": entry.tick_after,
            "kind": entry.kind,
            "from_pose": self._pose_public(self._display_pose(row["pose_before"])),
            "to_pose": self._pose_public(self._display_pose(entry.to_pose)),
            "pose_after": self._pose_public(self._display_pose(row["pose_after"])),
            "load_before": row["load_before"],
            "load_after": row["load_after_expected"],
            "battery_before": row["battery_before"],
            "battery_after": row["battery_after_expected"],
            "battery_cost_recomputed": row["cost"],
            "adjacency": (
                "pass" if row["adjacency_ok"] else "fail"
            )
            if entry.kind == "move"
            else "not_applicable",
            "occupancy_in_force": {
                "map_revision": row["revision_before_expected"],
                "destination_label": label,
                "closed_cells": self._closed_cell_names(
                    row["revision_before_expected"], closure_active
                ),
            },
            "route_lineage_step": lineage_step,
            "check_codes": codes,
        }

    @tool
    def list_cases(
        self,
        status: Optional[str] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List audit cases for the shift, newest first.

        Pure read over current verifier state, including cases authored after
        initialization. Sort order is received_at descending, then case_ref
        descending.

        Args:
            status: Optional filter: received, verified or superseded.
            limit: Maximum rows to return, 1 to 100. Defaults to 50.
            offset: Number of rows to skip, 0 or greater. Defaults to 0.

        Returns:
            The page of case rows with case_ref, identity, evidence_version,
            status, latest verdict or null, received_at and supersession links,
            plus total, limit and offset. Invalid filters return an error
            envelope.
        """
        if status is not None:
            if not isinstance(status, str) or status not in CASE_STATUSES:
                return _error(
                    "invalid_parameter",
                    "status must be one of received, verified, superseded.",
                    "status",
                )
        if isinstance(limit, bool) or not isinstance(limit, int) or not (1 <= limit <= 100):
            return _error(
                "invalid_parameter",
                "limit must be an integer from 1 to 100.",
                "limit",
            )
        if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0:
            return _error(
                "invalid_parameter",
                "offset must be an integer 0 or greater.",
                "offset",
            )

        rows = list(self.config.cases.values())
        if status is not None:
            rows = [case for case in rows if case.status == status]
        rows.sort(
            key=lambda case: (case.received_at, case.case_ref), reverse=True
        )
        total = len(rows)
        page = rows[offset : offset + limit]
        result_rows = []
        for case in page:
            report = self.config.reports.get(case.case_ref)
            result_rows.append(
                {
                    "case_ref": case.case_ref,
                    "evidence_version": case.evidence_version,
                    "status": case.status,
                    "verdict": report.verdict if report is not None else None,
                    "received_at": case.received_at,
                    "supersedes_case_ref": case.supersedes_case_ref,
                    "superseded_by_case_ref": case.superseded_by_case_ref,
                    "identity": {
                        "order_id": case.order_id,
                        "tote_id": case.tote_id,
                        "unit_id": case.unit_id,
                        "site": case.site,
                    },
                }
            )
        return {
            "cases": result_rows,
            "total": total,
            "limit": limit,
            "offset": offset,
        }

    # -- internal allocator -------------------------------------------------

    def _next_case_ref(self) -> tuple:
        sequence = self.config.case_seq
        if sequence < 0:
            sequence = 0
        candidate_number = sequence + 1
        while True:
            candidate = f"VC-{candidate_number:04d}"
            if candidate not in self.config.cases:
                return candidate, candidate_number
            candidate_number += 1


TOOL_CLASS = WarehouseTraceVerifier
