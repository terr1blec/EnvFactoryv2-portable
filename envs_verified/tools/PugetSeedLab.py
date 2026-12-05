"""PugetSeedLab — the AOSA-2026 seed laboratory console for the SkagitSeed network.

The laboratory manager imports versioned official sample orders from
ValleySeedConditioning, accessions physical samples, records purity, germination and
noxious-weed bench evidence, and issues versioned analysis reports as evidence only.
The lab never certifies seed, never takes custody of a lot and never adjudicates a
pass/fail threshold.
"""

import math
from datetime import datetime, timezone
from typing import Annotated, Dict, List, Literal, Optional

from pydantic import BaseModel, Field, ValidationError, model_validator

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Reference vocabularies (closed sets)
# ---------------------------------------------------------------------------

PROGRAM_ID = "SKAGIT-SEED-2026"
METHOD_CODE = "AOSA-2026"

TEST_CODES = ("PURITY", "GERMINATION", "NOXIOUS_WEED")
TEST_MEASUREMENT = {
    "PURITY": "purity_percent",
    "GERMINATION": "germination_percent",
    "NOXIOUS_WEED": "noxious_weed_seeds_per_lb",
}
SAMPLE_TYPES = ("OFFICIAL", "CHECK", "RETEST")
CONTAINER_CONDITIONS = ("SEALED", "OPENED", "DAMAGED")
EXAM_SCOPES = ("WA_STATE", "ALL_STATES")
SAMPLE_ORDER_STATUSES = ("SUBMITTED", "WITHDRAWN")
ACCESSION_STATUSES = ("ACCESSIONED", "VOIDED")
EVIDENCE_STATUSES = ("RECORDED", "VOIDED")
REPORT_STATUSES = ("FINAL", "CORRECTED", "VOID")
DRAFT_PURPOSES = ("NEW", "CORRECT", "VOID")
DRAFT_STATUSES = ("DRAFT", "DISCARDED", "EXPORTED")

TestCode = Literal["PURITY", "GERMINATION", "NOXIOUS_WEED"]
SampleType = Literal["OFFICIAL", "CHECK", "RETEST"]
SampleOrderStatus = Literal["SUBMITTED", "WITHDRAWN"]
AccessionStatus = Literal["ACCESSIONED", "VOIDED"]
ContainerCondition = Literal["SEALED", "OPENED", "DAMAGED"]
ExamScope = Literal["WA_STATE", "ALL_STATES"]
EvidenceStatus = Literal["RECORDED", "VOIDED"]
ReportStatus = Literal["FINAL", "CORRECTED", "VOID"]
DraftPurpose = Literal["NEW", "CORRECT", "VOID"]
DraftStatus = Literal["DRAFT", "DISCARDED", "EXPORTED"]


# ---------------------------------------------------------------------------
# Refusals
# ---------------------------------------------------------------------------


class Refusal(Exception):
    """A controlled, non-writing refusal carrying the native error envelope."""

    def __init__(self, code: str, message: str, field: Optional[str] = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field

    def to_dict(self) -> dict:
        error = {"code": self.code, "message": self.message}
        if self.field:
            error["field"] = self.field
        return {"success": False, "error": error}


def _validation_error(exc: ValidationError) -> dict:
    errors = exc.errors()
    first = errors[0] if errors else {}
    location = ".".join(str(part) for part in first.get("loc", ())) or "state"
    message = first.get("msg", "invalid value")
    return {"success": False, "error": {"code": "VALIDATION_ERROR", "message": f"{location}: {message}", "field": location}}


# ---------------------------------------------------------------------------
# Input guards and instant helpers
# ---------------------------------------------------------------------------


def _require_str(value, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise Refusal("INVALID_INPUT", f"{field} must be a non-empty string.", field)
    return value


def _require_int(value, field: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise Refusal("INVALID_INPUT", f"{field} must be a JSON integer.", field)
    return value


def _require_number(value, field: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise Refusal("INVALID_INPUT", f"{field} must be a JSON number.", field)
    number = float(value)
    if not math.isfinite(number):
        raise Refusal("INVALID_INPUT", f"{field} must be a finite number.", field)
    return number


def _require_option(value, allowed, field: str) -> str:
    if not isinstance(value, str) or value not in allowed:
        raise Refusal("INVALID_INPUT", f"{field} must be one of {', '.join(allowed)}.", field)
    return value


def _parse_instant(value, field: str) -> datetime:
    if not isinstance(value, str):
        raise Refusal("INVALID_TIMESTAMP", f"{field} must be a timezone-aware ISO 8601 string.", field)
    text = value.strip()
    if not text:
        raise Refusal("INVALID_TIMESTAMP", f"{field} must be a timezone-aware ISO 8601 string.", field)
    normalised = text[:-1] + "+00:00" if text.endswith(("Z", "z")) else text
    try:
        parsed = datetime.fromisoformat(normalised)
    except ValueError:
        raise Refusal(
            "INVALID_TIMESTAMP",
            f"{field} is not a valid ISO 8601 instant; use a form such as 2026-08-13T15:00:00Z.",
            field,
        )
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise Refusal("INVALID_TIMESTAMP", f"{field} must include a timezone offset such as Z or -07:00.", field)
    return parsed


def _fmt_instant(value: datetime) -> str:
    return value.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _order_key(order_id: str, version: int) -> str:
    return f"{order_id}#v{version}"


def _report_key(report_id: str, version: int) -> str:
    return f"{report_id}#v{version}"


# ---------------------------------------------------------------------------
# State models
# ---------------------------------------------------------------------------


class Analyst(BaseModel):
    analyst_id: str
    display_name: str


class SampleOrder(BaseModel):
    sample_order_id: str
    sample_order_version: int = Field(ge=1)
    program_id: Literal["SKAGIT-SEED-2026"]
    lot_id: str
    delivery_id: str
    delivery_version: int = Field(ge=1)
    sample_type: SampleType
    tests: List[TestCode]
    sample_weight_g: float = Field(gt=0, allow_inf_nan=False)
    sampled_at: str
    status: SampleOrderStatus
    supersedes_sample_order_version: Optional[int] = None

    @model_validator(mode="after")
    def _version_and_tests(self):
        if not self.tests:
            raise ValueError("tests must contain at least one test code")
        if len(set(self.tests)) != len(self.tests):
            raise ValueError("tests must not repeat a test code")
        if self.sample_order_version == 1:
            if self.supersedes_sample_order_version is not None:
                raise ValueError("supersedes_sample_order_version must be null on version 1")
        elif self.supersedes_sample_order_version != self.sample_order_version - 1:
            raise ValueError(
                "supersedes_sample_order_version must be exactly the immediately preceding version"
            )
        return self


class SampleAccession(BaseModel):
    accession_id: str
    sample_order_id: str
    sample_order_version: int = Field(ge=1)
    lot_id: str
    received_at: str
    sample_weight_g: float = Field(gt=0, allow_inf_nan=False)
    container_condition: ContainerCondition
    analyst_id: str
    status: AccessionStatus
    voided_at: Optional[str] = None

    @model_validator(mode="after")
    def _void_pairing(self):
        if self.status == "ACCESSIONED" and self.voided_at is not None:
            raise ValueError("voided_at must be null while status is ACCESSIONED")
        if self.status == "VOIDED" and self.voided_at is None:
            raise ValueError("voided_at is required once status is VOIDED")
        return self


class TestEvidence(BaseModel):
    evidence_id: str
    accession_id: str
    test_code: TestCode
    purity_percent: Optional[float] = Field(default=None, ge=0, le=100, allow_inf_nan=False)
    germination_percent: Optional[float] = Field(default=None, ge=0, le=100, allow_inf_nan=False)
    noxious_weed_seeds_per_lb: Optional[int] = Field(default=None, ge=0)
    exam_scope: Optional[ExamScope] = None
    method_code: Literal["AOSA-2026"] = "AOSA-2026"
    analyst_id: str
    observed_at: str
    status: EvidenceStatus
    voided_at: Optional[str] = None

    @model_validator(mode="after")
    def _measurement_shape(self):
        values = {
            "PURITY": self.purity_percent,
            "GERMINATION": self.germination_percent,
            "NOXIOUS_WEED": self.noxious_weed_seeds_per_lb,
        }
        if values[self.test_code] is None:
            raise ValueError(f"{TEST_MEASUREMENT[self.test_code]} is required for {self.test_code} evidence")
        for code, value in values.items():
            if code != self.test_code and value is not None:
                raise ValueError(f"{TEST_MEASUREMENT[code]} must be null for {self.test_code} evidence")
        if self.test_code == "NOXIOUS_WEED":
            if self.exam_scope is None:
                raise ValueError("exam_scope is required for NOXIOUS_WEED evidence")
        elif self.exam_scope is not None:
            raise ValueError("exam_scope must be null for non-NOXIOUS_WEED evidence")
        if self.status == "RECORDED" and self.voided_at is not None:
            raise ValueError("voided_at must be null while status is RECORDED")
        if self.status == "VOIDED" and self.voided_at is None:
            raise ValueError("voided_at is required once status is VOIDED")
        return self


class AnalysisReport(BaseModel):
    report_id: str
    report_version: int = Field(ge=1)
    sample_order_id: str
    sample_order_version: int = Field(ge=1)
    program_id: Literal["SKAGIT-SEED-2026"]
    lot_id: str
    purity_percent: Optional[float] = Field(default=None, ge=0, le=100, allow_inf_nan=False)
    germination_percent: Optional[float] = Field(default=None, ge=0, le=100, allow_inf_nan=False)
    noxious_weed_seeds_per_lb: Optional[int] = Field(default=None, ge=0)
    method_code: Literal["AOSA-2026"] = "AOSA-2026"
    status: ReportStatus
    issued_at: str
    supersedes_report_version: Optional[int] = None
    accession_id: Optional[str] = None

    @model_validator(mode="after")
    def _versioning(self):
        if self.report_version == 1:
            if self.supersedes_report_version is not None:
                raise ValueError("supersedes_report_version must be null on version 1")
        elif self.supersedes_report_version != self.report_version - 1:
            raise ValueError("supersedes_report_version must be exactly the immediately preceding version")
        if self.status == "VOID":
            if (
                self.purity_percent is not None
                or self.germination_percent is not None
                or self.noxious_weed_seeds_per_lb is not None
            ):
                raise ValueError("a VOID report version carries no measurements")
        return self


class ReportDraft(BaseModel):
    draft_id: str
    purpose: DraftPurpose
    accession_id: Optional[str] = None
    predecessor_report_id: Optional[str] = None
    predecessor_report_version: Optional[int] = None
    status: DraftStatus

    @model_validator(mode="after")
    def _shape(self):
        if self.purpose == "NEW":
            if not self.accession_id:
                raise ValueError("a NEW draft requires accession_id")
            if self.predecessor_report_id is not None or self.predecessor_report_version is not None:
                raise ValueError("a NEW draft must not name a predecessor report")
        else:
            if not self.predecessor_report_id or self.predecessor_report_version is None:
                raise ValueError(f"a {self.purpose} draft requires predecessor_report_id and predecessor_report_version")
        return self


def _default_analysts() -> Dict[str, Analyst]:
    rows = [
        Analyst(analyst_id="PSL-AN-001", display_name="Avery Morgan"),
        Analyst(analyst_id="PSL-AN-002", display_name="Jordan Lee"),
    ]
    return {row.analyst_id: row for row in rows}


class PugetSeedLabState(BaseModel):
    current_time: str = "2026-07-01T15:00:00+00:00"
    analysts: Dict[str, Analyst] = Field(default_factory=_default_analysts)
    sample_orders: Dict[str, SampleOrder] = Field(default_factory=dict)
    accessions: Dict[str, SampleAccession] = Field(default_factory=dict)
    test_evidence: Dict[str, TestEvidence] = Field(default_factory=dict)
    report_drafts: Dict[str, ReportDraft] = Field(default_factory=dict)
    reports: Dict[str, AnalysisReport] = Field(default_factory=dict)
    accession_seq: int = Field(default=0, ge=0)
    evidence_seq: int = Field(default=0, ge=0)
    draft_seq: int = Field(default=0, ge=0)
    report_seq: int = Field(default=0, ge=0)

    @model_validator(mode="after")
    def _keyed_records(self):
        for key, order in self.sample_orders.items():
            expected = _order_key(order.sample_order_id, order.sample_order_version)
            if key != expected:
                raise ValueError(f"sample_orders key {key!r} must be {expected!r}")
        for key, accession in self.accessions.items():
            if key != accession.accession_id:
                raise ValueError(f"accessions key {key!r} must be the accession_id {accession.accession_id!r}")
        for key, evidence in self.test_evidence.items():
            if key != evidence.evidence_id:
                raise ValueError(f"test_evidence key {key!r} must be the evidence_id {evidence.evidence_id!r}")
        for key, draft in self.report_drafts.items():
            if key != draft.draft_id:
                raise ValueError(f"report_drafts key {key!r} must be the draft_id {draft.draft_id!r}")
        for key, report in self.reports.items():
            expected = _report_key(report.report_id, report.report_version)
            if key != expected:
                raise ValueError(f"reports key {key!r} must be {expected!r}")
        return self


# ---------------------------------------------------------------------------
# Public serializers (wire shapes only)
# ---------------------------------------------------------------------------


def _order_wire(order: SampleOrder) -> dict:
    ordered = set(order.tests)
    return {
        "sample_order_id": order.sample_order_id,
        "sample_order_version": order.sample_order_version,
        "program_id": order.program_id,
        "lot_id": order.lot_id,
        "delivery_id": order.delivery_id,
        "delivery_version": order.delivery_version,
        "sample_type": order.sample_type,
        "tests": [code for code in TEST_CODES if code in ordered],
        "sample_weight_g": order.sample_weight_g,
        "sampled_at": order.sampled_at,
        "status": order.status,
        "supersedes_sample_order_version": order.supersedes_sample_order_version,
    }


def _accession_view(accession: SampleAccession) -> dict:
    return {
        "accession_id": accession.accession_id,
        "sample_order_id": accession.sample_order_id,
        "sample_order_version": accession.sample_order_version,
        "lot_id": accession.lot_id,
        "received_at": accession.received_at,
        "sample_weight_g": accession.sample_weight_g,
        "container_condition": accession.container_condition,
        "analyst_id": accession.analyst_id,
        "status": accession.status,
        "voided_at": accession.voided_at,
    }


def _evidence_view(evidence: TestEvidence) -> dict:
    return {
        "evidence_id": evidence.evidence_id,
        "accession_id": evidence.accession_id,
        "test_code": evidence.test_code,
        "purity_percent": evidence.purity_percent,
        "germination_percent": evidence.germination_percent,
        "noxious_weed_seeds_per_lb": evidence.noxious_weed_seeds_per_lb,
        "exam_scope": evidence.exam_scope,
        "method_code": evidence.method_code,
        "analyst_id": evidence.analyst_id,
        "observed_at": evidence.observed_at,
        "status": evidence.status,
        "voided_at": evidence.voided_at,
    }


def _report_wire(report: AnalysisReport) -> dict:
    return {
        "report_id": report.report_id,
        "report_version": report.report_version,
        "sample_order_id": report.sample_order_id,
        "sample_order_version": report.sample_order_version,
        "program_id": report.program_id,
        "lot_id": report.lot_id,
        "purity_percent": report.purity_percent,
        "germination_percent": report.germination_percent,
        "noxious_weed_seeds_per_lb": report.noxious_weed_seeds_per_lb,
        "method_code": report.method_code,
        "status": report.status,
        "issued_at": report.issued_at,
        "supersedes_report_version": report.supersedes_report_version,
    }


def _draft_view(draft: ReportDraft) -> dict:
    return {
        "draft_id": draft.draft_id,
        "purpose": draft.purpose,
        "accession_id": draft.accession_id,
        "predecessor_report_id": draft.predecessor_report_id,
        "predecessor_report_version": draft.predecessor_report_version,
        "status": draft.status,
    }


# ---------------------------------------------------------------------------
# Authoring policy and domain invariants
# ---------------------------------------------------------------------------

AUTHORING_POLICY = {
    "seed": [
        "/analysts",
        "/sample_orders",
        "/accessions",
        "/test_evidence",
        "/report_drafts",
        "/reports",
    ],
    "advance": [],
    "protected": [
        "/current_time",
        "/analysts/*/analyst_id",
        "/sample_orders/*/sample_order_id",
        "/sample_orders/*/sample_order_version",
        "/accessions/*/accession_id",
        "/test_evidence/*/evidence_id",
        "/report_drafts/*/draft_id",
        "/reports/*/report_id",
        "/reports/*/report_version",
    ],
    "collections": {
        "/accessions": {"key": "accession_id", "counter": "/accession_seq"},
        "/test_evidence": {"key": "evidence_id", "counter": "/evidence_seq"},
        "/report_drafts": {"key": "draft_id", "counter": "/draft_seq"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Check referential and completeness invariants for authored lab state."""
    if mode == "advance":
        for pointer, label in (("reports", "analysis report"), ("sample_orders", "sample order")):
            prior = before.get(pointer) or {}
            current = after.get(pointer) or {}
            for key, row in prior.items():
                if key not in current:
                    raise ValueError(f"advance cannot remove {label} {key}")
                if current[key] != row:
                    raise ValueError(
                        f"advance cannot rewrite committed {label} {key}; issue a CORRECTED or VOID version instead"
                    )

    orders = after.get("sample_orders") or {}
    accessions = after.get("accessions") or {}
    evidence = after.get("test_evidence") or {}
    reports = after.get("reports") or {}
    drafts = after.get("report_drafts") or {}

    order_index = {(o["sample_order_id"], o["sample_order_version"]): o for o in orders.values()}

    for accession in accessions.values():
        order = order_index.get((accession["sample_order_id"], accession["sample_order_version"]))
        if order is None:
            raise ValueError(
                f"accession {accession['accession_id']} names sample order {accession['sample_order_id']} "
                f"version {accession['sample_order_version']}, which is not stored; import that version first"
            )
        if accession["lot_id"] != order["lot_id"]:
            raise ValueError(
                f"accession {accession['accession_id']} field lot_id is {accession['lot_id']!r} but its sample "
                f"order carries {order['lot_id']!r}"
            )

    for row in evidence.values():
        accession = accessions.get(row["accession_id"])
        if accession is None:
            raise ValueError(
                f"evidence {row['evidence_id']} names accession {row['accession_id']}, which is not stored"
            )
        order = order_index.get((accession["sample_order_id"], accession["sample_order_version"]))
        if order is not None and row["test_code"] not in order["tests"]:
            raise ValueError(
                f"evidence {row['evidence_id']} field test_code is {row['test_code']!r} but sample order "
                f"{order['sample_order_id']} version {order['sample_order_version']} ordered only {order['tests']}"
            )

    for report in reports.values():
        order = order_index.get((report["sample_order_id"], report["sample_order_version"]))
        if order is None:
            raise ValueError(
                f"report {report['report_id']} version {report['report_version']} names sample order "
                f"{report['sample_order_id']} version {report['sample_order_version']}, which is not stored"
            )
        if report["lot_id"] != order["lot_id"]:
            raise ValueError(
                f"report {report['report_id']} version {report['report_version']} field lot_id is "
                f"{report['lot_id']!r} but its sample order carries {order['lot_id']!r}"
            )
        if report.get("accession_id") and report["accession_id"] not in accessions:
            raise ValueError(
                f"report {report['report_id']} names accession {report['accession_id']}, which is not stored"
            )
        if report["status"] in ("FINAL", "CORRECTED"):
            for code in TEST_CODES:
                field = TEST_MEASUREMENT[code]
                value = report[field]
                if code in order["tests"] and value is None:
                    raise ValueError(
                        f"report {report['report_id']} version {report['report_version']} field {field} must hold a "
                        f"number because the sample order ordered {code}"
                    )
                if code not in order["tests"] and value is not None:
                    raise ValueError(
                        f"report {report['report_id']} version {report['report_version']} field {field} must be null "
                        f"because the sample order did not order {code}"
                    )

    for draft in drafts.values():
        if draft["purpose"] == "NEW":
            if draft.get("accession_id") not in accessions:
                raise ValueError(
                    f"draft {draft['draft_id']} names accession {draft.get('accession_id')!r}, which is not stored"
                )
        else:
            wanted = (draft.get("predecessor_report_id"), draft.get("predecessor_report_version"))
            if not any((r["report_id"], r["report_version"]) == wanted for r in reports.values()):
                raise ValueError(
                    f"draft {draft['draft_id']} names report {wanted[0]} version {wanted[1]}, which is not stored"
                )


# ---------------------------------------------------------------------------
# Environment
# ---------------------------------------------------------------------------


class PugetSeedLab:
    """AOSA-2026 seed laboratory console for the 2026 Skagit Valley program."""

    def __init__(self, config: dict):
        self.config = PugetSeedLabState(**config)

    # -- internal helpers ---------------------------------------------------

    def _now(self) -> datetime:
        return _parse_instant(self.config.current_time, "current_time")

    def _highest_version(self, order_id: str) -> Optional[int]:
        versions = [
            order.sample_order_version
            for order in self.config.sample_orders.values()
            if order.sample_order_id == order_id
        ]
        return max(versions) if versions else None

    def _order(self, order_id: str, version: int) -> SampleOrder:
        order = self.config.sample_orders.get(_order_key(order_id, version))
        if order is None:
            raise Refusal(
                "ORDER_NOT_FOUND",
                f"No sample order {order_id} version {version} has been received; import it first.",
                "sample_order_version",
            )
        return order

    def _require_current_submitted(self, order: SampleOrder) -> None:
        highest = self._highest_version(order.sample_order_id)
        if order.status == "WITHDRAWN":
            raise Refusal(
                "ORDER_WITHDRAWN",
                f"Sample order {order.sample_order_id} version {order.sample_order_version} is WITHDRAWN; "
                f"wait for a later SUBMITTED version.",
                "sample_order_version",
            )
        if highest != order.sample_order_version:
            raise Refusal(
                "ORDER_VERSION_NOT_CURRENT",
                f"Sample order {order.sample_order_id} version {order.sample_order_version} is not the highest "
                f"stored version ({highest}); only the highest stored SUBMITTED version can be used.",
                "sample_order_version",
            )

    def _current_order_for(self, accession: SampleAccession) -> SampleOrder:
        order = self._order(accession.sample_order_id, accession.sample_order_version)
        self._require_current_submitted(order)
        return order

    def _live_accession_for(self, order_id: str, version: int) -> Optional[SampleAccession]:
        for accession in self.config.accessions.values():
            if (
                accession.sample_order_id == order_id
                and accession.sample_order_version == version
                and accession.status == "ACCESSIONED"
            ):
                return accession
        return None

    def _report_exists_for(self, order_id: str, version: int) -> bool:
        return any(
            report.sample_order_id == order_id and report.sample_order_version == version
            for report in self.config.reports.values()
        )

    def _require_live_accession(self, accession_id: Optional[str]) -> SampleAccession:
        if not accession_id:
            raise Refusal(
                "ACCESSION_REQUIRED",
                "accession_id is required for this action; choose a live accession from list_sample_accessions.",
                "accession_id",
            )
        accession = self.config.accessions.get(accession_id)
        if accession is None:
            raise Refusal("ACCESSION_NOT_FOUND", f"No accession {accession_id} exists.", "accession_id")
        if accession.status != "ACCESSIONED":
            raise Refusal(
                "ACCESSION_VOIDED",
                f"Accession {accession_id} is VOIDED; a voided accession cannot be used.",
                "accession_id",
            )
        return accession

    def _require_analyst(self, analyst_id) -> str:
        if not isinstance(analyst_id, str) or analyst_id not in self.config.analysts:
            raise Refusal(
                "UNKNOWN_ANALYST",
                "analyst_id must be one of the local analyst IDs returned by list_analysts.",
                "analyst_id",
            )
        return analyst_id

    def _require_latest_predecessor(
        self, report_id: Optional[str], version: Optional[int]
    ) -> AnalysisReport:
        if not report_id:
            raise Refusal(
                "MISSING_PREDECESSOR",
                "predecessor_report_id is required for a CORRECT or VOID draft.",
                "predecessor_report_id",
            )
        if version is None:
            raise Refusal(
                "MISSING_PREDECESSOR",
                "predecessor_report_version is required together with predecessor_report_id.",
                "predecessor_report_version",
            )
        versions = [r for r in self.config.reports.values() if r.report_id == report_id]
        if not versions:
            raise Refusal("REPORT_NOT_FOUND", f"No analysis report {report_id} has been issued.", "predecessor_report_id")
        latest = max(r.report_version for r in versions)
        predecessor = next((r for r in versions if r.report_version == version), None)
        if predecessor is None:
            raise Refusal(
                "REPORT_VERSION_NOT_FOUND",
                f"Analysis report {report_id} has no version {version}; stored versions are "
                f"{sorted(r.report_version for r in versions)}.",
                "predecessor_report_version",
            )
        if predecessor.report_version != latest:
            raise Refusal(
                "DRAFT_PREDECESSOR_STALE",
                f"Analysis report {report_id} version {version} is not the latest version ({latest}); "
                f"only the latest version can be corrected or voided.",
                "predecessor_report_version",
            )
        if predecessor.status not in ("FINAL", "CORRECTED"):
            raise Refusal(
                "PREDECESSOR_VOID",
                f"Analysis report {report_id} version {version} is {predecessor.status}; a VOID version is "
                f"terminal and cannot be followed by another version.",
                "predecessor_report_version",
            )
        return predecessor

    def _taken_accession_ids(self) -> set:
        taken = set(self.config.accessions.keys())
        for report in self.config.reports.values():
            if report.accession_id:
                taken.add(report.accession_id)
        for draft in self.config.report_drafts.values():
            if draft.accession_id:
                taken.add(draft.accession_id)
        return taken

    def _taken_report_ids(self) -> set:
        taken = {report.report_id for report in self.config.reports.values()}
        for draft in self.config.report_drafts.values():
            if draft.predecessor_report_id:
                taken.add(draft.predecessor_report_id)
        return taken

    def _alloc(self, seq_field: str, prefix: str, taken: set):
        sequence = getattr(self.config, seq_field)
        while True:
            sequence += 1
            candidate = f"{prefix}{sequence:04d}"
            if candidate not in taken:
                return candidate, sequence

    def _install(self, candidate: dict) -> None:
        self.config = PugetSeedLabState(**candidate)

    def _report_values(self, order: SampleOrder, accession: SampleAccession) -> dict:
        """Copy the live bench evidence for every ordered test, leaving the rest null."""
        ordered = list(order.tests)
        live = [
            row
            for row in self.config.test_evidence.values()
            if row.accession_id == accession.accession_id and row.status == "RECORDED"
        ]
        by_code: Dict[str, List[TestEvidence]] = {}
        for row in live:
            by_code.setdefault(row.test_code, []).append(row)
        for code, rows in by_code.items():
            if code not in ordered:
                raise Refusal(
                    "UNEXPECTED_EVIDENCE",
                    f"Accession {accession.accession_id} holds live {code} evidence ({rows[0].evidence_id}) but "
                    f"sample order {order.sample_order_id} version {order.sample_order_version} did not order that test.",
                    "test_code",
                )
        values = {"purity_percent": None, "germination_percent": None, "noxious_weed_seeds_per_lb": None}
        for code in TEST_CODES:
            measure = TEST_MEASUREMENT[code]
            if code not in ordered:
                continue
            rows = by_code.get(code, [])
            if not rows:
                raise Refusal(
                    "MISSING_ORDERED_TEST",
                    f"A FINAL or CORRECTED report requires one live RECORDED {code} evidence row for accession "
                    f"{accession.accession_id}; record it with record_test_evidence.",
                    measure,
                )
            if len(rows) > 1:
                raise Refusal(
                    "DUPLICATE_EVIDENCE",
                    f"Accession {accession.accession_id} holds {len(rows)} live {code} evidence rows; void all but "
                    f"one with void_test_evidence before exporting.",
                    measure,
                )
            values[measure] = getattr(rows[0], measure)
        return values

    # -- handoff receipt ----------------------------------------------------

    @tool
    def import_sample_order(
        self,
        sample_order_id: str,
        sample_order_version: int,
        program_id: str,
        lot_id: str,
        delivery_id: str,
        delivery_version: int,
        sample_type: str,
        tests: List[Literal["PURITY", "GERMINATION", "NOXIOUS_WEED"]],
        sample_weight_g: float,
        sampled_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        status: str,
        supersedes_sample_order_version: Optional[int],
    ) -> dict:
        """Receive one versioned official sample order wire from ValleySeedConditioning.

        Args:
            sample_order_id: Exact producer business ID; later versions reuse it.
            sample_order_version: Version at least 1; a later version must be the highest stored version plus 1.
            program_id: Must be SKAGIT-SEED-2026.
            lot_id: Exact lot identifier from the wire; the lab keeps no lot master.
            delivery_id: Exact conditioning-plant delivery identifier.
            delivery_version: Named delivery version, at least 1.
            sample_type: OFFICIAL, CHECK or RETEST; preserved exactly and never upgraded.
            tests: Non-empty distinct subset of PURITY, GERMINATION, NOXIOUS_WEED.
            sample_weight_g: Declared sample mass in grams, greater than 0.
            sampled_at: Timezone-aware ISO 8601 instant of physical sampling, not after current_time.
            status: SUBMITTED or WITHDRAWN; a later version may carry either.
            supersedes_sample_order_version: Null on version 1; otherwise the immediately preceding version.

        Returns:
            {"success": true, "sample_order": {...}} with the twelve received wire fields, or {"success": false,
            "error": {"code", "message", "field"}} with no write.
        """
        try:
            order_id = _require_str(sample_order_id, "sample_order_id")
            version = _require_int(sample_order_version, "sample_order_version")
            if version < 1:
                raise Refusal("INVALID_INPUT", "sample_order_version must be at least 1.", "sample_order_version")
            program = _require_str(program_id, "program_id")
            if program != PROGRAM_ID:
                raise Refusal("INVALID_PROGRAM", f"program_id must be {PROGRAM_ID}.", "program_id")
            lot = _require_str(lot_id, "lot_id")
            delivery = _require_str(delivery_id, "delivery_id")
            delivery_ver = _require_int(delivery_version, "delivery_version")
            if delivery_ver < 1:
                raise Refusal("INVALID_INPUT", "delivery_version must be at least 1.", "delivery_version")
            sample_kind = _require_option(sample_type, SAMPLE_TYPES, "sample_type")
            if not isinstance(tests, (list, tuple)) or not tests:
                raise Refusal(
                    "INVALID_TESTS",
                    "tests must be a non-empty array of PURITY, GERMINATION and/or NOXIOUS_WEED.",
                    "tests",
                )
            requested: List[str] = []
            for code in tests:
                if not isinstance(code, str) or code not in TEST_CODES:
                    raise Refusal(
                        "INVALID_TESTS",
                        f"Unknown test code {code!r}; accepted codes are PURITY, GERMINATION, NOXIOUS_WEED.",
                        "tests",
                    )
                if code in requested:
                    raise Refusal("INVALID_TESTS", f"Test code {code} is repeated; tests is an unordered set.", "tests")
                requested.append(code)
            weight = _require_number(sample_weight_g, "sample_weight_g")
            if weight <= 0:
                raise Refusal("INVALID_WEIGHT", "sample_weight_g must be greater than 0.", "sample_weight_g")
            sampled = _parse_instant(sampled_at, "sampled_at")
            if sampled > self._now():
                raise Refusal(
                    "INVALID_TIMESTAMP",
                    f"sampled_at {sampled_at} is after current_time {self.config.current_time}; a sample cannot be "
                    f"sampled in the future.",
                    "sampled_at",
                )
            order_status = _require_option(status, SAMPLE_ORDER_STATUSES, "status")
            if supersedes_sample_order_version is not None:
                supersedes = _require_int(supersedes_sample_order_version, "supersedes_sample_order_version")
                if supersedes < 1:
                    raise Refusal(
                        "INVALID_INPUT",
                        "supersedes_sample_order_version must be null or an integer at least 1.",
                        "supersedes_sample_order_version",
                    )
            else:
                supersedes = None

            key = _order_key(order_id, version)
            existing = self.config.sample_orders.get(key)
            if existing is not None:
                identical = (
                    existing.lot_id == lot
                    and existing.delivery_id == delivery
                    and existing.delivery_version == delivery_ver
                    and existing.sample_type == sample_kind
                    and set(existing.tests) == set(requested)
                    and existing.sample_weight_g == weight
                    and existing.sampled_at == _fmt_instant(sampled)
                    and existing.status == order_status
                    and existing.supersedes_sample_order_version == supersedes
                )
                if identical:
                    raise Refusal(
                        "DUPLICATE_IMPORT",
                        f"Sample order {order_id} version {version} is already stored with identical values.",
                        "sample_order_version",
                    )
                raise Refusal(
                    "VERSION_CONFLICT",
                    f"Sample order {order_id} version {version} is already stored with different values; a "
                    f"version is immutable once received.",
                    "sample_order_version",
                )

            highest = self._highest_version(order_id)
            if version == 1:
                if supersedes is not None:
                    raise Refusal(
                        "INVALID_SUPERSESSION",
                        "supersedes_sample_order_version must be null on version 1.",
                        "supersedes_sample_order_version",
                    )
                if highest is not None:
                    raise Refusal(
                        "VERSION_CONFLICT",
                        f"Sample order {order_id} already has version {highest}; version 1 cannot be received again.",
                        "sample_order_version",
                    )
            else:
                if highest is None:
                    raise Refusal(
                        "PREDECESSOR_MISSING",
                        f"Sample order {order_id} has no stored version; version {version} cannot be received "
                        f"before its predecessors.",
                        "sample_order_version",
                    )
                if version != highest + 1:
                    raise Refusal(
                        "VERSION_CONFLICT",
                        f"Version {version} is not the highest stored version ({highest}) plus 1.",
                        "sample_order_version",
                    )
                if supersedes != highest:
                    raise Refusal(
                        "INVALID_SUPERSESSION",
                        f"supersedes_sample_order_version must name the immediately preceding version {highest}.",
                        "supersedes_sample_order_version",
                    )

            order = SampleOrder(
                sample_order_id=order_id,
                sample_order_version=version,
                program_id=program,
                lot_id=lot,
                delivery_id=delivery,
                delivery_version=delivery_ver,
                sample_type=sample_kind,
                tests=[code for code in TEST_CODES if code in set(requested)],
                sample_weight_g=weight,
                sampled_at=_fmt_instant(sampled),
                status=order_status,
                supersedes_sample_order_version=supersedes,
            )
            candidate = self.config.model_dump()
            candidate["sample_orders"][key] = order.model_dump()
            self._install(candidate)
            return {"success": True, "sample_order": _order_wire(order)}
        except Refusal as exc:
            return exc.to_dict()
        except ValidationError as exc:
            return _validation_error(exc)

    @tool
    def list_sample_orders(
        self,
        sample_order_id: Optional[str] = None,
        lot_id: Optional[str] = None,
        status: Optional[Literal["SUBMITTED", "WITHDRAWN"]] = None,
    ) -> dict:
        """List every received sample-order version, including withdrawn and superseded ones.

        Args:
            sample_order_id: Return all versions of this exact business ID; omit for every ID.
            lot_id: Return sample orders carrying this exact lot ID; omit for every lot.
            status: SUBMITTED or WITHDRAWN; omit for both.

        Returns:
            {"success": true, "sample_orders": [{"sample_order": {...twelve wire fields}, "is_current": bool}]}
            sorted by sample_order_id then version; is_current marks the highest stored version while SUBMITTED.
        """
        try:
            if sample_order_id is not None:
                wanted_id = _require_str(sample_order_id, "sample_order_id")
            else:
                wanted_id = None
            if lot_id is not None:
                wanted_lot = _require_str(lot_id, "lot_id")
            else:
                wanted_lot = None
            if status is not None:
                wanted_status = _require_option(status, SAMPLE_ORDER_STATUSES, "status")
            else:
                wanted_status = None

            highest: Dict[str, int] = {}
            for order in self.config.sample_orders.values():
                current = highest.get(order.sample_order_id)
                if current is None or order.sample_order_version > current:
                    highest[order.sample_order_id] = order.sample_order_version

            rows = []
            for order in sorted(
                self.config.sample_orders.values(),
                key=lambda o: (o.sample_order_id, o.sample_order_version),
            ):
                if wanted_id is not None and order.sample_order_id != wanted_id:
                    continue
                if wanted_lot is not None and order.lot_id != wanted_lot:
                    continue
                if wanted_status is not None and order.status != wanted_status:
                    continue
                rows.append(
                    {
                        "sample_order": _order_wire(order),
                        "is_current": order.sample_order_version == highest[order.sample_order_id]
                        and order.status == "SUBMITTED",
                    }
                )
            return {"success": True, "sample_orders": rows}
        except Refusal as exc:
            return exc.to_dict()
        except ValidationError as exc:
            return _validation_error(exc)

    # -- accessions ---------------------------------------------------------

    @tool
    def create_sample_accession(
        self,
        sample_order_id: str,
        sample_order_version: int,
        received_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        sample_weight_g: float,
        container_condition: Literal["SEALED", "OPENED", "DAMAGED"],
        analyst_id: str,
    ) -> dict:
        """Record the lab's receipt of a physical sample against the exact current sample-order version.

        Args:
            sample_order_id: Received sample-order business ID from list_sample_orders.
            sample_order_version: Exact version to accession; it must be the highest stored version and SUBMITTED.
            received_at: Timezone-aware instant of receipt, not before the order's sampled_at and not after current_time.
            sample_weight_g: Observed sample mass in grams, greater than 0; no adequacy threshold is applied.
            container_condition: SEALED, OPENED or DAMAGED.
            analyst_id: Receiving analyst from list_analysts.

        Returns:
            {"success": true, "accession": {...}} with a new ACC-2026-NNNN accession, or {"success": false,
            "error": {...}} with no write when the order version, weight, condition, analyst or timing is invalid.
        """
        try:
            order_id = _require_str(sample_order_id, "sample_order_id")
            version = _require_int(sample_order_version, "sample_order_version")
            order = self._order(order_id, version)
            self._require_current_submitted(order)
            live = self._live_accession_for(order_id, version)
            if live is not None:
                raise Refusal(
                    "ACCESSION_EXISTS",
                    f"Sample order {order_id} version {version} already has live accession {live.accession_id}.",
                    "sample_order_version",
                )
            if self._report_exists_for(order_id, version):
                raise Refusal(
                    "REPORT_ALREADY_EXISTS",
                    f"A report already exists for sample order {order_id} version {version}; no new accession is "
                    f"allowed for that order version.",
                    "sample_order_version",
                )
            analyst = self._require_analyst(analyst_id)
            received = _parse_instant(received_at, "received_at")
            sampled = _parse_instant(order.sampled_at, "sampled_at")
            if received < sampled:
                raise Refusal(
                    "INVALID_TIMESTAMP",
                    f"received_at {received_at} is before the order's sampled_at {order.sampled_at}.",
                    "received_at",
                )
            if received > self._now():
                raise Refusal(
                    "INVALID_TIMESTAMP",
                    f"received_at {received_at} is after current_time {self.config.current_time}.",
                    "received_at",
                )
            weight = _require_number(sample_weight_g, "sample_weight_g")
            if weight <= 0:
                raise Refusal("INVALID_WEIGHT", "sample_weight_g must be greater than 0.", "sample_weight_g")
            condition = _require_option(container_condition, CONTAINER_CONDITIONS, "container_condition")

            accession_id, sequence = self._alloc("accession_seq", "ACC-2026-", self._taken_accession_ids())
            accession = SampleAccession(
                accession_id=accession_id,
                sample_order_id=order.sample_order_id,
                sample_order_version=order.sample_order_version,
                lot_id=order.lot_id,
                received_at=_fmt_instant(received),
                sample_weight_g=weight,
                container_condition=condition,
                analyst_id=analyst,
                status="ACCESSIONED",
                voided_at=None,
            )
            candidate = self.config.model_dump()
            candidate["accessions"][accession_id] = accession.model_dump()
            candidate["accession_seq"] = sequence
            self._install(candidate)
            return {"success": True, "accession": _accession_view(accession)}
        except Refusal as exc:
            return exc.to_dict()
        except ValidationError as exc:
            return _validation_error(exc)

    @tool
    def void_sample_accession(self, accession_id: str) -> dict:
        """Retire a wrong or unusable accession while preserving its record.

        Args:
            accession_id: ACC-2026-NNNN accession from list_sample_accessions with status ACCESSIONED.

        Returns:
            {"success": true, "accession": {...status VOIDED, voided_at current_time}}; the sample order, its
            evidence and any issued report are unchanged. Refusals write nothing.
        """
        try:
            key = _require_str(accession_id, "accession_id")
            accession = self.config.accessions.get(key)
            if accession is None:
                raise Refusal("ACCESSION_NOT_FOUND", f"No accession {key} exists.", "accession_id")
            if accession.status == "VOIDED":
                raise Refusal("ACCESSION_ALREADY_VOIDED", f"Accession {key} is already voided.", "accession_id")
            updated = accession.model_copy(update={"status": "VOIDED", "voided_at": self.config.current_time})
            candidate = self.config.model_dump()
            candidate["accessions"][key] = updated.model_dump()
            self._install(candidate)
            return {"success": True, "accession": _accession_view(updated)}
        except Refusal as exc:
            return exc.to_dict()
        except ValidationError as exc:
            return _validation_error(exc)

    @tool
    def list_sample_accessions(
        self,
        accession_id: Optional[str] = None,
        sample_order_id: Optional[str] = None,
        sample_order_version: Optional[int] = None,
        status: Optional[Literal["ACCESSIONED", "VOIDED"]] = None,
    ) -> dict:
        """List live and voided accessions for evidence entry, reporting and audit.

        Args:
            accession_id: Return this exact accession; omit for all.
            sample_order_id: Return accessions for this exact sample-order ID; omit for all orders.
            sample_order_version: Return accessions for this exact order version; omit for all versions.
            status: ACCESSIONED or VOIDED; omit for both.

        Returns:
            {"success": true, "accessions": [...]} sorted by accession_id, each with accession_id, sample order
            link, lot_id, received_at, sample_weight_g, container_condition, analyst_id, status and voided_at.
        """
        try:
            wanted_accession = _require_str(accession_id, "accession_id") if accession_id is not None else None
            wanted_order = _require_str(sample_order_id, "sample_order_id") if sample_order_id is not None else None
            wanted_version = _require_int(sample_order_version, "sample_order_version") if sample_order_version is not None else None
            wanted_status = _require_option(status, ACCESSION_STATUSES, "status") if status is not None else None

            rows = []
            for accession in sorted(self.config.accessions.values(), key=lambda a: a.accession_id):
                if wanted_accession is not None and accession.accession_id != wanted_accession:
                    continue
                if wanted_order is not None and accession.sample_order_id != wanted_order:
                    continue
                if wanted_version is not None and accession.sample_order_version != wanted_version:
                    continue
                if wanted_status is not None and accession.status != wanted_status:
                    continue
                rows.append(_accession_view(accession))
            return {"success": True, "accessions": rows}
        except Refusal as exc:
            return exc.to_dict()
        except ValidationError as exc:
            return _validation_error(exc)

    # -- bench evidence -----------------------------------------------------

    @tool
    def record_test_evidence(
        self,
        accession_id: str,
        test_code: Literal["PURITY", "GERMINATION", "NOXIOUS_WEED"],
        analyst_id: str,
        observed_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        purity_percent: Optional[float] = None,
        germination_percent: Optional[float] = None,
        noxious_weed_seeds_per_lb: Optional[int] = None,
        exam_scope: Optional[Literal["WA_STATE", "ALL_STATES"]] = None,
    ) -> dict:
        """Record one bench observation for an ordered test on a live accession.

        Args:
            accession_id: ACCESSIONED accession from list_sample_accessions.
            test_code: PURITY, GERMINATION or NOXIOUS_WEED; it must be in the accessioned order's tests.
            analyst_id: Analyst making the observation, from list_analysts.
            observed_at: Timezone-aware instant of the observation, not before the accession received_at and not after current_time.
            purity_percent: For PURITY only: JSON number 0-100, percent pure seed by weight.
            germination_percent: For GERMINATION only: JSON number 0-100, percent normal seedlings.
            noxious_weed_seeds_per_lb: For NOXIOUS_WEED only: integer seeds per pound, at least 0; 0 means none found.
            exam_scope: For NOXIOUS_WEED only: WA_STATE or ALL_STATES; local audit only, never on the report wire.

        Returns:
            {"success": true, "evidence": {...EV-2026-NNNN, one measurement, method_code AOSA-2026, status
            RECORDED}}; no pass/fail or tolerance verdict is computed. Refusals write nothing.
        """
        try:
            accession = self._require_live_accession(_require_str(accession_id, "accession_id"))
            order = self._current_order_for(accession)
            code = _require_option(test_code, TEST_CODES, "test_code")
            if code not in order.tests:
                raise Refusal(
                    "TEST_NOT_ORDERED",
                    f"Sample order {order.sample_order_id} version {order.sample_order_version} ordered only "
                    f"{', '.join(order.tests)}; {code} was not ordered.",
                    "test_code",
                )
            for row in self.config.test_evidence.values():
                if row.accession_id == accession.accession_id and row.test_code == code and row.status == "RECORDED":
                    raise Refusal(
                        "EVIDENCE_EXISTS",
                        f"Accession {accession.accession_id} already has live {code} evidence {row.evidence_id}; "
                        f"void it with void_test_evidence before recording a replacement.",
                        "test_code",
                    )
            analyst = self._require_analyst(analyst_id)
            observed = _parse_instant(observed_at, "observed_at")
            received = _parse_instant(accession.received_at, "received_at")
            if observed < received:
                raise Refusal(
                    "INVALID_TIMESTAMP",
                    f"observed_at {observed_at} is before the accession received_at {accession.received_at}.",
                    "observed_at",
                )
            if observed > self._now():
                raise Refusal(
                    "INVALID_TIMESTAMP",
                    f"observed_at {observed_at} is after current_time {self.config.current_time}.",
                    "observed_at",
                )

            purity = None
            germination = None
            noxious = None
            scope = None
            if code == "PURITY":
                if purity_percent is None:
                    raise Refusal("MISSING_MEASUREMENT", "purity_percent is required for a PURITY observation.", "purity_percent")
                if germination_percent is not None or noxious_weed_seeds_per_lb is not None or exam_scope is not None:
                    raise Refusal(
                        "UNEXPECTED_MEASUREMENT",
                        "A PURITY observation takes purity_percent only; omit germination_percent, "
                        "noxious_weed_seeds_per_lb and exam_scope.",
                        "test_code",
                    )
                purity = _require_number(purity_percent, "purity_percent")
                if purity < 0 or purity > 100:
                    raise Refusal("INVALID_MEASUREMENT", "purity_percent must be between 0 and 100 inclusive.", "purity_percent")
            elif code == "GERMINATION":
                if germination_percent is None:
                    raise Refusal(
                        "MISSING_MEASUREMENT",
                        "germination_percent is required for a GERMINATION observation.",
                        "germination_percent",
                    )
                if purity_percent is not None or noxious_weed_seeds_per_lb is not None or exam_scope is not None:
                    raise Refusal(
                        "UNEXPECTED_MEASUREMENT",
                        "A GERMINATION observation takes germination_percent only; omit purity_percent, "
                        "noxious_weed_seeds_per_lb and exam_scope.",
                        "test_code",
                    )
                germination = _require_number(germination_percent, "germination_percent")
                if germination < 0 or germination > 100:
                    raise Refusal(
                        "INVALID_MEASUREMENT",
                        "germination_percent must be between 0 and 100 inclusive.",
                        "germination_percent",
                    )
            else:
                if noxious_weed_seeds_per_lb is None:
                    raise Refusal(
                        "MISSING_MEASUREMENT",
                        "noxious_weed_seeds_per_lb is required for a NOXIOUS_WEED observation; use 0 when the exam found none.",
                        "noxious_weed_seeds_per_lb",
                    )
                if purity_percent is not None or germination_percent is not None:
                    raise Refusal(
                        "UNEXPECTED_MEASUREMENT",
                        "A NOXIOUS_WEED observation takes noxious_weed_seeds_per_lb and exam_scope only; omit "
                        "purity_percent and germination_percent.",
                        "test_code",
                    )
                noxious = _require_int(noxious_weed_seeds_per_lb, "noxious_weed_seeds_per_lb")
                if noxious < 0:
                    raise Refusal(
                        "INVALID_MEASUREMENT",
                        "noxious_weed_seeds_per_lb must be an integer at least 0.",
                        "noxious_weed_seeds_per_lb",
                    )
                scope = _require_option(exam_scope, EXAM_SCOPES, "exam_scope")

            evidence_id, sequence = self._alloc(
                "evidence_seq", "EV-2026-", set(self.config.test_evidence.keys())
            )
            evidence = TestEvidence(
                evidence_id=evidence_id,
                accession_id=accession.accession_id,
                test_code=code,
                purity_percent=purity,
                germination_percent=germination,
                noxious_weed_seeds_per_lb=noxious,
                exam_scope=scope,
                method_code=METHOD_CODE,
                analyst_id=analyst,
                observed_at=_fmt_instant(observed),
                status="RECORDED",
                voided_at=None,
            )
            candidate = self.config.model_dump()
            candidate["test_evidence"][evidence_id] = evidence.model_dump()
            candidate["evidence_seq"] = sequence
            self._install(candidate)
            return {"success": True, "evidence": _evidence_view(evidence)}
        except Refusal as exc:
            return exc.to_dict()
        except ValidationError as exc:
            return _validation_error(exc)

    @tool
    def void_test_evidence(self, evidence_id: str) -> dict:
        """Retire a live bench observation so a corrected observation can be recorded.

        Args:
            evidence_id: EV-2026-NNNN record from list_test_evidence with status RECORDED.

        Returns:
            {"success": true, "evidence": {...status VOIDED, voided_at current_time}}; the accession, sample order
            and any issued report are unchanged and must be corrected through the report edge.
        """
        try:
            key = _require_str(evidence_id, "evidence_id")
            evidence = self.config.test_evidence.get(key)
            if evidence is None:
                raise Refusal("EVIDENCE_NOT_FOUND", f"No evidence record {key} exists.", "evidence_id")
            if evidence.status == "VOIDED":
                raise Refusal("EVIDENCE_ALREADY_VOIDED", f"Evidence record {key} is already voided.", "evidence_id")
            updated = evidence.model_copy(update={"status": "VOIDED", "voided_at": self.config.current_time})
            candidate = self.config.model_dump()
            candidate["test_evidence"][key] = updated.model_dump()
            self._install(candidate)
            return {"success": True, "evidence": _evidence_view(updated)}
        except Refusal as exc:
            return exc.to_dict()
        except ValidationError as exc:
            return _validation_error(exc)

    @tool
    def list_test_evidence(
        self,
        evidence_id: Optional[str] = None,
        accession_id: Optional[str] = None,
        test_code: Optional[Literal["PURITY", "GERMINATION", "NOXIOUS_WEED"]] = None,
        status: Optional[Literal["RECORDED", "VOIDED"]] = None,
    ) -> dict:
        """List live and voided bench evidence for report preparation and audit.

        Args:
            evidence_id: Return this exact evidence record; omit for all.
            accession_id: Return evidence for this exact accession; omit for all accessions.
            test_code: PURITY, GERMINATION or NOXIOUS_WEED; omit for all tests.
            status: RECORDED or VOIDED; omit for both.

        Returns:
            {"success": true, "evidence": [...]} sorted by evidence_id, each with the test code, the single
            measurement for that test (0 preserved for a noxious-weed scan), method, analyst and status.
        """
        try:
            wanted_evidence = _require_str(evidence_id, "evidence_id") if evidence_id is not None else None
            wanted_accession = _require_str(accession_id, "accession_id") if accession_id is not None else None
            wanted_code = _require_option(test_code, TEST_CODES, "test_code") if test_code is not None else None
            wanted_status = _require_option(status, EVIDENCE_STATUSES, "status") if status is not None else None

            rows = []
            for evidence in sorted(self.config.test_evidence.values(), key=lambda e: e.evidence_id):
                if wanted_evidence is not None and evidence.evidence_id != wanted_evidence:
                    continue
                if wanted_accession is not None and evidence.accession_id != wanted_accession:
                    continue
                if wanted_code is not None and evidence.test_code != wanted_code:
                    continue
                if wanted_status is not None and evidence.status != wanted_status:
                    continue
                rows.append(_evidence_view(evidence))
            return {"success": True, "evidence": rows}
        except Refusal as exc:
            return exc.to_dict()
        except ValidationError as exc:
            return _validation_error(exc)

    # -- report drafts ------------------------------------------------------

    @tool
    def create_report_draft(
        self,
        purpose: Literal["NEW", "CORRECT", "VOID"],
        accession_id: Optional[str] = None,
        predecessor_report_id: Optional[str] = None,
        predecessor_report_version: Optional[int] = None,
    ) -> dict:
        """Prepare an unsent report action; no report_id is consumed until export.

        Args:
            purpose: NEW for a first report, CORRECT for a replacement measurement report, VOID for terminal retirement.
            accession_id: Required for NEW: live ACCESSIONED accession on the highest SUBMITTED order version with no report yet.
            predecessor_report_id: Required for CORRECT and VOID: report_id from list_analysis_reports.
            predecessor_report_version: Required with predecessor_report_id: the exact latest FINAL or CORRECTED version.

        Returns:
            {"success": true, "draft": {...DRF-2026-NNNN, purpose, accession_id, predecessor pair, status DRAFT}};
            drafts are local only and evidence completeness is not checked until export. Refusals write nothing.
        """
        try:
            kind = _require_option(purpose, DRAFT_PURPOSES, "purpose")
            if kind == "NEW":
                if predecessor_report_id is not None or predecessor_report_version is not None:
                    raise Refusal(
                        "INVALID_DRAFT_PARAMETERS",
                        "A NEW draft takes accession_id only; omit predecessor_report_id and predecessor_report_version.",
                        "purpose",
                    )
                accession = self._require_live_accession(
                    _require_str(accession_id, "accession_id") if accession_id is not None else None
                )
                self._current_order_for(accession)
                if self._report_exists_for(accession.sample_order_id, accession.sample_order_version):
                    raise Refusal(
                        "REPORT_ALREADY_EXISTS",
                        f"A report already exists for sample order {accession.sample_order_id} version "
                        f"{accession.sample_order_version}; create a CORRECT or VOID draft instead.",
                        "accession_id",
                    )
                draft = ReportDraft(
                    draft_id="",
                    purpose="NEW",
                    accession_id=accession.accession_id,
                    predecessor_report_id=None,
                    predecessor_report_version=None,
                    status="DRAFT",
                )
            elif kind == "CORRECT":
                if accession_id is not None:
                    raise Refusal(
                        "INVALID_DRAFT_PARAMETERS",
                        "A CORRECT draft takes predecessor_report_id and predecessor_report_version only; omit accession_id.",
                        "purpose",
                    )
                predecessor = self._require_latest_predecessor(predecessor_report_id, predecessor_report_version)
                accession = self._require_live_accession(predecessor.accession_id)
                self._current_order_for(accession)
                draft = ReportDraft(
                    draft_id="",
                    purpose="CORRECT",
                    accession_id=accession.accession_id,
                    predecessor_report_id=predecessor.report_id,
                    predecessor_report_version=predecessor.report_version,
                    status="DRAFT",
                )
            else:
                if accession_id is not None:
                    raise Refusal(
                        "INVALID_DRAFT_PARAMETERS",
                        "A VOID draft takes predecessor_report_id and predecessor_report_version only; omit accession_id.",
                        "purpose",
                    )
                predecessor = self._require_latest_predecessor(predecessor_report_id, predecessor_report_version)
                draft = ReportDraft(
                    draft_id="",
                    purpose="VOID",
                    accession_id=predecessor.accession_id,
                    predecessor_report_id=predecessor.report_id,
                    predecessor_report_version=predecessor.report_version,
                    status="DRAFT",
                )

            draft_id, sequence = self._alloc(
                "draft_seq", "DRF-2026-", set(self.config.report_drafts.keys())
            )
            draft = draft.model_copy(update={"draft_id": draft_id})
            draft = ReportDraft(**draft.model_dump())
            candidate = self.config.model_dump()
            candidate["report_drafts"][draft_id] = draft.model_dump()
            candidate["draft_seq"] = sequence
            self._install(candidate)
            return {"success": True, "draft": _draft_view(draft)}
        except Refusal as exc:
            return exc.to_dict()
        except ValidationError as exc:
            return _validation_error(exc)

    @tool
    def update_report_draft(
        self,
        draft_id: str,
        accession_id: Optional[str] = None,
        predecessor_report_id: Optional[str] = None,
        predecessor_report_version: Optional[int] = None,
    ) -> dict:
        """Edit an unsent draft's accession or predecessor without sending it or consuming a report ID.

        Args:
            draft_id: DRAFT record from list_report_drafts.
            accession_id: For a NEW draft only: replacement live accession on the current SUBMITTED order version.
            predecessor_report_id: For CORRECT or VOID drafts: replacement report_id; supply with its version.
            predecessor_report_version: For CORRECT or VOID drafts: replacement exact latest FINAL or CORRECTED version.

        Returns:
            {"success": true, "draft": {...updated draft}}; wrong parameter sets, stale predecessors and non-DRAFT
            records are refused and write nothing.
        """
        try:
            key = _require_str(draft_id, "draft_id")
            draft = self.config.report_drafts.get(key)
            if draft is None:
                raise Refusal("DRAFT_NOT_FOUND", f"No report draft {key} exists.", "draft_id")
            if draft.status != "DRAFT":
                raise Refusal("DRAFT_NOT_EDITABLE", f"Draft {key} is {draft.status}; only a DRAFT can be updated.", "draft_id")

            if draft.purpose == "NEW":
                if predecessor_report_id is not None or predecessor_report_version is not None:
                    raise Refusal(
                        "INVALID_DRAFT_PARAMETERS",
                        "A NEW draft is edited with accession_id only; omit the predecessor pair.",
                        "purpose",
                    )
                if accession_id is None:
                    raise Refusal(
                        "NOTHING_TO_UPDATE",
                        "Supply accession_id to replace the accession of a NEW draft.",
                        "accession_id",
                    )
                accession = self._require_live_accession(_require_str(accession_id, "accession_id"))
                self._current_order_for(accession)
                if self._report_exists_for(accession.sample_order_id, accession.sample_order_version):
                    raise Refusal(
                        "REPORT_ALREADY_EXISTS",
                        f"A report already exists for sample order {accession.sample_order_id} version "
                        f"{accession.sample_order_version}; create a CORRECT or VOID draft instead.",
                        "accession_id",
                    )
                updated = draft.model_copy(update={"accession_id": accession.accession_id})
            else:
                if accession_id is not None:
                    raise Refusal(
                        "INVALID_DRAFT_PARAMETERS",
                        f"A {draft.purpose} draft is edited with the predecessor pair only; omit accession_id.",
                        "purpose",
                    )
                if predecessor_report_id is None and predecessor_report_version is None:
                    raise Refusal(
                        "NOTHING_TO_UPDATE",
                        "Supply predecessor_report_id and predecessor_report_version to replace the predecessor.",
                        "predecessor_report_id",
                    )
                predecessor = self._require_latest_predecessor(predecessor_report_id, predecessor_report_version)
                if draft.purpose == "CORRECT":
                    accession = self._require_live_accession(predecessor.accession_id)
                    self._current_order_for(accession)
                updated = draft.model_copy(
                    update={
                        "accession_id": predecessor.accession_id,
                        "predecessor_report_id": predecessor.report_id,
                        "predecessor_report_version": predecessor.report_version,
                    }
                )
            updated = ReportDraft(**updated.model_dump())
            candidate = self.config.model_dump()
            candidate["report_drafts"][key] = updated.model_dump()
            self._install(candidate)
            return {"success": True, "draft": _draft_view(updated)}
        except Refusal as exc:
            return exc.to_dict()
        except ValidationError as exc:
            return _validation_error(exc)

    @tool
    def discard_report_draft(self, draft_id: str) -> dict:
        """Discard an unsent draft so no report version is created and no report_id is consumed.

        Args:
            draft_id: DRAFT record from list_report_drafts.

        Returns:
            {"success": true, "draft": {...status DISCARDED}}; no peer effect occurs and no report ID is allocated.
        """
        try:
            key = _require_str(draft_id, "draft_id")
            draft = self.config.report_drafts.get(key)
            if draft is None:
                raise Refusal("DRAFT_NOT_FOUND", f"No report draft {key} exists.", "draft_id")
            if draft.status != "DRAFT":
                raise Refusal(
                    "DRAFT_NOT_DISCARDABLE",
                    f"Draft {key} is {draft.status}; only a DRAFT can be discarded.",
                    "draft_id",
                )
            updated = draft.model_copy(update={"status": "DISCARDED"})
            candidate = self.config.model_dump()
            candidate["report_drafts"][key] = updated.model_dump()
            self._install(candidate)
            return {"success": True, "draft": _draft_view(updated)}
        except Refusal as exc:
            return exc.to_dict()
        except ValidationError as exc:
            return _validation_error(exc)

    @tool
    def list_report_drafts(
        self,
        draft_id: Optional[str] = None,
        status: Optional[Literal["DRAFT", "DISCARDED", "EXPORTED"]] = None,
    ) -> dict:
        """List local report drafts, including discarded and exported ones.

        Args:
            draft_id: Return this exact draft; omit for all drafts.
            status: DRAFT, DISCARDED or EXPORTED; omit for all statuses.

        Returns:
            {"success": true, "drafts": [...]} sorted by draft_id, each with purpose, accession_id, predecessor
            pair and status; peers cannot see drafts.
        """
        try:
            wanted_draft = _require_str(draft_id, "draft_id") if draft_id is not None else None
            wanted_status = _require_option(status, DRAFT_STATUSES, "status") if status is not None else None

            rows = []
            for draft in sorted(self.config.report_drafts.values(), key=lambda d: d.draft_id):
                if wanted_draft is not None and draft.draft_id != wanted_draft:
                    continue
                if wanted_status is not None and draft.status != wanted_status:
                    continue
                rows.append(_draft_view(draft))
            return {"success": True, "drafts": rows}
        except Refusal as exc:
            return exc.to_dict()
        except ValidationError as exc:
            return _validation_error(exc)

    # -- analysis report handoff -------------------------------------------

    @tool
    def export_analysis_report(self, draft_id: str) -> dict:
        """Issue one analysis-report version and dispatch the identical flat wire to both recipients.

        The wire goes unchanged to WashingtonSeedCertification and ValleySeedConditioning. The report is
        evidence only: it never certifies seed, assigns a class, issues tags or grants shipment authority.

        Args:
            draft_id: DRAFT record from list_report_drafts; its purpose selects FINAL, CORRECTED or VOID.

        Returns:
            The flat thirteen-field analysis_report wire (report_id, report_version, sample_order_id,
            sample_order_version, program_id, lot_id, purity_percent, germination_percent,
            noxious_weed_seeds_per_lb, method_code, status, issued_at, supersedes_report_version), or a refusal
            that writes nothing.
        """
        try:
            key = _require_str(draft_id, "draft_id")
            draft = self.config.report_drafts.get(key)
            if draft is None:
                raise Refusal("DRAFT_NOT_FOUND", f"No report draft {key} exists.", "draft_id")
            if draft.status != "DRAFT":
                raise Refusal(
                    "DRAFT_NOT_EXPORTABLE",
                    f"Draft {key} is {draft.status}; only a DRAFT can be exported.",
                    "draft_id",
                )

            sequence: Optional[int] = None
            if draft.purpose == "NEW":
                accession = self._require_live_accession(draft.accession_id)
                order = self._current_order_for(accession)
                if self._report_exists_for(order.sample_order_id, order.sample_order_version):
                    raise Refusal(
                        "REPORT_ALREADY_EXISTS",
                        f"A report already exists for sample order {order.sample_order_id} version "
                        f"{order.sample_order_version}; issue a CORRECTED or VOID version instead.",
                        "sample_order_version",
                    )
                values = self._report_values(order, accession)
                report_id, sequence = self._alloc("report_seq", "SAR-2026-", self._taken_report_ids())
                report_version = 1
                status = "FINAL"
                supersedes = None
                accession_id = accession.accession_id
                order_id = order.sample_order_id
                order_version = order.sample_order_version
                program = order.program_id
                lot = order.lot_id
            else:
                predecessor = self._require_latest_predecessor(
                    draft.predecessor_report_id, draft.predecessor_report_version
                )
                report_id = predecessor.report_id
                report_version = predecessor.report_version + 1
                supersedes = predecessor.report_version
                accession_id = predecessor.accession_id
                order_id = predecessor.sample_order_id
                order_version = predecessor.sample_order_version
                program = predecessor.program_id
                lot = predecessor.lot_id
                if draft.purpose == "CORRECT":
                    accession = self._require_live_accession(predecessor.accession_id)
                    order = self._current_order_for(accession)
                    if (order.sample_order_id, order.sample_order_version) != (order_id, order_version):
                        raise Refusal(
                            "REPORT_ORDER_MISMATCH",
                            f"Accession {accession.accession_id} is not on sample order {order_id} version "
                            f"{order_version}.",
                            "accession_id",
                        )
                    values = self._report_values(order, accession)
                    status = "CORRECTED"
                else:
                    values = {
                        "purity_percent": None,
                        "germination_percent": None,
                        "noxious_weed_seeds_per_lb": None,
                    }
                    status = "VOID"

            report = AnalysisReport(
                report_id=report_id,
                report_version=report_version,
                sample_order_id=order_id,
                sample_order_version=order_version,
                program_id=program,
                lot_id=lot,
                purity_percent=values["purity_percent"],
                germination_percent=values["germination_percent"],
                noxious_weed_seeds_per_lb=values["noxious_weed_seeds_per_lb"],
                method_code=METHOD_CODE,
                status=status,
                issued_at=self.config.current_time,
                supersedes_report_version=supersedes,
                accession_id=accession_id,
            )
            candidate = self.config.model_dump()
            candidate["reports"][_report_key(report_id, report_version)] = report.model_dump()
            candidate["report_drafts"][key]["status"] = "EXPORTED"
            if sequence is not None:
                candidate["report_seq"] = sequence
            self._install(candidate)
            return _report_wire(report)
        except Refusal as exc:
            return exc.to_dict()
        except ValidationError as exc:
            return _validation_error(exc)

    @tool
    def list_analysis_reports(
        self,
        report_id: Optional[str] = None,
        lot_id: Optional[str] = None,
        sample_order_id: Optional[str] = None,
        status: Optional[Literal["FINAL", "CORRECTED", "VOID"]] = None,
    ) -> dict:
        """List every issued report version, including superseded and VOID ones.

        Args:
            report_id: Return all versions of this exact report ID; omit for all reports.
            lot_id: Return reports for this exact lot; omit for all lots.
            sample_order_id: Return reports naming this exact sample-order ID; omit for all orders.
            status: FINAL, CORRECTED or VOID; omit for all statuses.

        Returns:
            {"success": true, "reports": [{"report": {...thirteen wire fields}, "accession_id": ..., "is_current":
            bool}]} sorted by report_id then version; is_current marks the highest version while FINAL or CORRECTED.
        """
        try:
            wanted_report = _require_str(report_id, "report_id") if report_id is not None else None
            wanted_lot = _require_str(lot_id, "lot_id") if lot_id is not None else None
            wanted_order = _require_str(sample_order_id, "sample_order_id") if sample_order_id is not None else None
            wanted_status = _require_option(status, REPORT_STATUSES, "status") if status is not None else None

            highest: Dict[str, int] = {}
            for report in self.config.reports.values():
                current = highest.get(report.report_id)
                if current is None or report.report_version > current:
                    highest[report.report_id] = report.report_version

            rows = []
            for report in sorted(
                self.config.reports.values(), key=lambda r: (r.report_id, r.report_version)
            ):
                if wanted_report is not None and report.report_id != wanted_report:
                    continue
                if wanted_lot is not None and report.lot_id != wanted_lot:
                    continue
                if wanted_order is not None and report.sample_order_id != wanted_order:
                    continue
                if wanted_status is not None and report.status != wanted_status:
                    continue
                rows.append(
                    {
                        "report": _report_wire(report),
                        "accession_id": report.accession_id,
                        "is_current": report.report_version == highest[report.report_id]
                        and report.status in ("FINAL", "CORRECTED"),
                    }
                )
            return {"success": True, "reports": rows}
        except Refusal as exc:
            return exc.to_dict()
        except ValidationError as exc:
            return _validation_error(exc)

    # -- reference read -----------------------------------------------------

    @tool
    def list_analysts(self) -> dict:
        """List the local laboratory analysts and technologists used to attribute receipts and bench work.

        Returns:
            {"success": true, "analysts": [{"analyst_id", "display_name"}]} sorted by analyst_id; these IDs are
            data attribution for create_sample_accession and record_test_evidence, not permission roles.
        """
        try:
            rows = [
                {"analyst_id": analyst.analyst_id, "display_name": analyst.display_name}
                for analyst in sorted(self.config.analysts.values(), key=lambda a: a.analyst_id)
            ]
            return {"success": True, "analysts": rows}
        except Refusal as exc:
            return exc.to_dict()
        except ValidationError as exc:
            return _validation_error(exc)


DATABASE_SCHEMA = [
    Analyst,
    SampleOrder,
    SampleAccession,
    TestEvidence,
    AnalysisReport,
    ReportDraft,
    PugetSeedLabState,
]

TOOL_CLASS = PugetSeedLab
