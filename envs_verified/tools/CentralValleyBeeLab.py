"""Central Valley Bee Lab — pollinator health laboratory manager console.

Imports versioned sample orders from the Stanislaus County apiary office, accessions and
tests adult-bee, brood, honey or pollen samples, and exports versioned FINAL, CORRECTED or
VOID laboratory reports back to the county office for the 2026 Stanislaus almond bloom.
"""

from __future__ import annotations

import math
import re
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Literal, Optional, Tuple

from pydantic import BaseModel, Field

from src.utils.decorator import tool


OPENING_INSTANT = "2026-02-18T16:00:00+00:00"
_OPENING_DT = datetime(2026, 2, 18, 16, 0, 0, tzinfo=timezone.utc)

TEST_CODES = ("VARROA", "NOSEMA", "PESTICIDE_RESIDUE")
SAMPLE_TYPES = ("ADULT_BEES", "BROOD", "HONEY", "POLLEN")
CONTAINER_CONDITIONS = ("ACCEPTABLE", "SEAL_BROKEN", "LEAKING", "DRY", "DECAYED", "MOLDY")

TEST_UNITS = {
    "VARROA": "mites per 100 adult bees",
    "NOSEMA": "million spores per bee",
    "PESTICIDE_RESIDUE": "ppm",
}
TEST_METHODS = {
    "VARROA": "ALCOHOL_WASH",
    "NOSEMA": "MICROSCOPY",
    "PESTICIDE_RESIDUE": "QuEChERS_LC_MS_MS",
}

_REPORT_ID_RE = re.compile(r"^LBR-2026-(\d+)$")


def _is_int(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_number(value) -> bool:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    if isinstance(value, int):
        return abs(value) <= 10**18
    return math.isfinite(value)


def _is_text(value) -> bool:
    return isinstance(value, str) and value.strip() != ""


def _parse_utc(value) -> Optional[datetime]:
    """Parse an ISO 8601 UTC instant; return None when absent, naive or non-UTC."""
    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return None
    if parsed.utcoffset() != timedelta(0):
        return None
    return parsed


# ---------------------------------------------------------------------------
# State models
# ---------------------------------------------------------------------------


class ReceivedSampleOrder(BaseModel):
    sample_order_id: str = Field(
        default="",
        description="Peer sample-order business ID from StanislausApiaryOffice; stable across versions.",
    )
    version: int = Field(
        default=1,
        ge=1,
        description="Positive version starting at 1; the highest version per sample_order_id is current.",
    )
    supersedes_version: Optional[int] = Field(
        default=None,
        description="Immediately prior version; null only for version 1.",
    )
    placement_id: str = Field(
        default="",
        description="Opaque beekeeper placement ID cited by the county office; never validated locally.",
    )
    placement_version: int = Field(
        default=1,
        ge=1,
        description="Positive placement version the sample order consumes.",
    )
    apiary_registration_id: str = Field(
        default="", description="County apiary registration ID, e.g. API-SC-2026-0148."
    )
    apiary_lot_id: str = Field(
        default="", description="Beekeeper apiary lot ID, e.g. LOT-GV-07."
    )
    sample_type: Literal["ADULT_BEES", "BROOD", "HONEY", "POLLEN"] = Field(
        default="ADULT_BEES", description="Sample type ordered by the county office."
    )
    collected_at: str = Field(
        default="", description="ISO 8601 UTC sample collection instant; may be future-scheduled."
    )
    tests_requested: List[Literal["VARROA", "NOSEMA", "PESTICIDE_RESIDUE"]] = Field(
        default_factory=list,
        description="Non-empty unique subset of VARROA, NOSEMA, PESTICIDE_RESIDUE.",
    )
    sample_status: Literal["SUBMITTED", "VOIDED"] = Field(
        default="SUBMITTED",
        description="Only a current SUBMITTED version authorizes accessioning and new reporting.",
    )


class SampleAccession(BaseModel):
    accession_id: str = Field(
        default="", description="Laboratory-allocated local accession identifier."
    )
    sample_order_id: str = Field(
        default="", description="Received sample_order_id consumed by this accession."
    )
    sample_order_version: int = Field(
        default=1, ge=1, description="Exact received sample-order version consumed."
    )
    apiary_registration_id: str = Field(
        default="", description="Copied unchanged from the cited sample-order version."
    )
    apiary_lot_id: str = Field(
        default="", description="Copied unchanged from the cited sample-order version."
    )
    sample_type_ordered: Literal["ADULT_BEES", "BROOD", "HONEY", "POLLEN"] = Field(
        default="ADULT_BEES", description="Sample type on the cited order version."
    )
    sample_type_received: Literal["ADULT_BEES", "BROOD", "HONEY", "POLLEN"] = Field(
        default="ADULT_BEES", description="Sample type actually received; must match the ordered type."
    )
    collected_at: str = Field(
        default="", description="ISO 8601 UTC collection instant copied from the cited order version."
    )
    received_at: str = Field(
        default="", description="ISO 8601 UTC laboratory physical-receipt instant."
    )
    container_condition: Literal[
        "ACCEPTABLE", "SEAL_BROKEN", "LEAKING", "DRY", "DECAYED", "MOLDY"
    ] = Field(default="ACCEPTABLE", description="Container and sample condition on receipt.")
    quantity_adequate: bool = Field(
        default=True,
        description="Whether the received quantity is adequate for testing; false blocks result recording.",
    )
    accession_status: Literal["ACTIVE", "VOIDED"] = Field(
        default="ACTIVE", description="VOIDED accessions cannot feed new tests or drafts."
    )


class TestResult(BaseModel):
    result_id: str = Field(
        default="", description="Laboratory-allocated local result identifier."
    )
    accession_id: str = Field(default="", description="Accession this result belongs to.")
    test_code: Literal["VARROA", "NOSEMA", "PESTICIDE_RESIDUE"] = Field(
        default="VARROA", description="Analyte measured on the accessioned sample."
    )
    value: float = Field(
        default=0.0, ge=0, description="Decimal >= 0 stored unrounded, in the test's unit."
    )
    unit: str = Field(default="", description="Unit implied by test_code.")
    method: str = Field(default="", description="Derived method label for test_code.")
    result_status: Literal["ACTIVE", "VOIDED"] = Field(
        default="ACTIVE", description="Only ACTIVE results feed report drafts."
    )
    entered_at: str = Field(
        default="", description="ISO 8601 UTC entry instant, set from current_time."
    )


class ReportDraft(BaseModel):
    draft_id: str = Field(default="", description="Laboratory-allocated local draft identifier.")
    accession_id: str = Field(
        default="", description="Accession supplying sample identity and test results."
    )
    sample_order_id: str = Field(
        default="", description="Sample-order business ID cited by the future report."
    )
    sample_order_version: int = Field(
        default=1, ge=1, description="Exact sample-order version the draft will cite."
    )
    base_lab_report_id: Optional[str] = Field(
        default=None,
        description="Existing lab_report_id for a CORRECTED or VOID draft; null for a first FINAL draft.",
    )
    base_report_version: Optional[int] = Field(
        default=None,
        description="Current version of base_lab_report_id captured when the draft was created; null for FINAL.",
    )
    intended_report_status: Literal["FINAL", "CORRECTED", "VOID"] = Field(
        default="FINAL", description="Report status the export will emit."
    )
    varroa_mites_per_100_bees: Optional[float] = Field(
        default=None, ge=0, description="Decimal >= 0, or null when VARROA was not requested or not performed."
    )
    nosema_spores_million: Optional[float] = Field(
        default=None, ge=0, description="Decimal >= 0, or null when NOSEMA was not requested or not performed."
    )
    pesticide_residue_ppm: Optional[float] = Field(
        default=None,
        ge=0,
        description="Decimal >= 0, or null when PESTICIDE_RESIDUE was not requested or not performed; 0.0 is a performed non-detect.",
    )
    draft_status: Literal["OPEN", "DISCARDED", "EXPORTED"] = Field(
        default="OPEN", description="OPEN drafts can be refreshed, discarded or exported."
    )
    exported_lab_report_id: Optional[str] = Field(
        default=None, description="Lab report business ID created or versioned by export; null before export."
    )
    exported_version: Optional[int] = Field(
        default=None, description="Report version created by export; null before export."
    )
    created_at: str = Field(default="", description="ISO 8601 UTC draft creation instant.")
    updated_at: str = Field(
        default="", description="ISO 8601 UTC last refresh or status-change instant."
    )


class LaboratoryReport(BaseModel):
    lab_report_id: str = Field(
        default="", description="Laboratory business ID: allocated on first FINAL export, reused for corrections and voids."
    )
    version: int = Field(
        default=1,
        ge=1,
        description="Positive version starting at 1; the highest version per lab_report_id is current.",
    )
    supersedes_version: Optional[int] = Field(
        default=None, description="Immediately prior version; null only for version 1."
    )
    sample_order_id: str = Field(
        default="", description="Sample-order business ID consumed by the report."
    )
    sample_order_version: int = Field(
        default=1, ge=1, description="Exact sample-order version consumed by the report."
    )
    apiary_registration_id: str = Field(
        default="", description="Copied from the cited sample-order version."
    )
    apiary_lot_id: str = Field(
        default="", description="Copied from the cited sample-order version."
    )
    varroa_mites_per_100_bees: Optional[float] = Field(
        default=None, ge=0, description="Decimal >= 0, or null when VARROA was not requested or not performed."
    )
    nosema_spores_million: Optional[float] = Field(
        default=None, ge=0, description="Decimal >= 0, or null when NOSEMA was not requested or not performed."
    )
    pesticide_residue_ppm: Optional[float] = Field(
        default=None,
        ge=0,
        description="Decimal >= 0, or null when PESTICIDE_RESIDUE was not requested or not performed; 0.0 is a performed non-detect.",
    )
    report_status: Literal["FINAL", "CORRECTED", "VOID"] = Field(
        default="FINAL", description="FINAL, CORRECTED or VOID wire status."
    )
    reported_at: str = Field(
        default="", description="ISO 8601 UTC export instant, never earlier than the accession received_at."
    )
    accession_id: str = Field(
        default="",
        description="Laboratory-local link to the accession that produced this report; not part of the wire payload.",
    )


class CentralValleyBeeLabState(BaseModel):
    current_time: str = Field(
        default=OPENING_INSTANT,
        description="ISO 8601 UTC clock; the opening instant of the 2026 almond bloom.",
    )
    received_sample_orders: Dict[str, ReceivedSampleOrder] = Field(
        default_factory=dict,
        description="Imported sample-order versions keyed by 'sample_order_id#v{version}'.",
    )
    accessions: Dict[str, SampleAccession] = Field(
        default_factory=dict, description="Laboratory accessions keyed by accession_id."
    )
    test_results: Dict[str, TestResult] = Field(
        default_factory=dict, description="Measured analytes keyed by result_id."
    )
    report_drafts: Dict[str, ReportDraft] = Field(
        default_factory=dict, description="Local report drafts keyed by draft_id."
    )
    lab_reports: Dict[str, LaboratoryReport] = Field(
        default_factory=dict,
        description="Exported report versions keyed by 'lab_report_id#v{version}'.",
    )
    accession_seq: int = Field(
        default=0, ge=0, description="Last accession number issued; runtime-owned."
    )
    result_seq: int = Field(
        default=0, ge=0, description="Last test-result number issued; runtime-owned."
    )
    draft_seq: int = Field(
        default=0, ge=0, description="Last report-draft number issued; runtime-owned."
    )


# ---------------------------------------------------------------------------
# Authoring policy
# ---------------------------------------------------------------------------

AUTHORING_POLICY = {
    "seed": [
        "/received_sample_orders",
        "/accessions",
        "/test_results",
        "/report_drafts",
        "/lab_reports",
    ],
    "advance": ["/received_sample_orders"],
    "protected": [
        "/received_sample_orders/*/sample_order_id",
        "/received_sample_orders/*/version",
        "/received_sample_orders/*/supersedes_version",
        "/accessions/*/accession_id",
        "/test_results/*/result_id",
        "/report_drafts/*/draft_id",
        "/lab_reports/*/lab_report_id",
        "/lab_reports/*/version",
        "/lab_reports/*/supersedes_version",
    ],
    "collections": {
        "/accessions": {
            "key": "accession_id",
            "counter": "/accession_seq",
            "counter_prefix": "ACN-2026-",
            "counter_offset": 0,
        },
        "/test_results": {
            "key": "result_id",
            "counter": "/result_seq",
            "counter_prefix": "RES-2026-",
            "counter_offset": 0,
        },
        "/report_drafts": {
            "key": "draft_id",
            "counter": "/draft_seq",
            "counter_prefix": "DRF-2026-",
            "counter_offset": 0,
        },
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Check laboratory links and copied identity; raises ValueError on broken state."""
    orders = after.get("received_sample_orders") or {}
    accessions = after.get("accessions") or {}
    results = after.get("test_results") or {}
    drafts = after.get("report_drafts") or {}
    reports = after.get("lab_reports") or {}

    for order in orders.values():
        version = order.get("version")
        prior = order.get("supersedes_version")
        sid = order.get("sample_order_id")
        if version == 1 and prior is not None:
            raise ValueError(
                f"received sample order {sid} version 1: supersedes_version must be null, got {prior}"
            )
        if version and version > 1 and prior != version - 1:
            raise ValueError(
                f"received sample order {sid} version {version}: supersedes_version must be {version - 1}, got {prior}"
            )
        if not order.get("tests_requested"):
            raise ValueError(
                f"received sample order {sid} version {version}: tests_requested must list at least one of "
                f"{list(TEST_CODES)}, got {order.get('tests_requested')!r}"
            )

    for accession in accessions.values():
        key = f"{accession.get('sample_order_id')}#v{accession.get('sample_order_version')}"
        order = orders.get(key)
        if order is None:
            raise ValueError(
                f"accession {accession.get('accession_id')}: cites sample-order version "
                f"{accession.get('sample_order_id')} v{accession.get('sample_order_version')} "
                f"which is not imported; accepted citations are existing keys such as {sorted(orders)[:3]}"
            )
        if (
            order.get("apiary_registration_id") != accession.get("apiary_registration_id")
            or order.get("apiary_lot_id") != accession.get("apiary_lot_id")
            or order.get("sample_type") != accession.get("sample_type_ordered")
        ):
            raise ValueError(
                f"accession {accession.get('accession_id')}: copied apiary_registration_id/apiary_lot_id/"
                f"sample_type_ordered must match cited order {key} "
                f"({order.get('apiary_registration_id')}/{order.get('apiary_lot_id')}/{order.get('sample_type')})"
            )

    for result in results.values():
        accession = accessions.get(result.get("accession_id"))
        if accession is None:
            raise ValueError(
                f"test result {result.get('result_id')}: accession {result.get('accession_id')} does not exist"
            )
        order = orders.get(
            f"{accession.get('sample_order_id')}#v{accession.get('sample_order_version')}"
        )
        requested = (order or {}).get("tests_requested") or []
        if result.get("test_code") not in requested:
            raise ValueError(
                f"test result {result.get('result_id')}: test_code {result.get('test_code')} is not requested "
                f"by the cited sample order (requested: {requested})"
            )
        if (result.get("value") or 0) < 0:
            raise ValueError(
                f"test result {result.get('result_id')}: value must be >= 0, got {result.get('value')}"
            )

    for draft in drafts.values():
        if draft.get("accession_id") not in accessions:
            raise ValueError(
                f"report draft {draft.get('draft_id')}: accession {draft.get('accession_id')} does not exist"
            )
        if draft.get("draft_status") == "EXPORTED" and not draft.get("exported_lab_report_id"):
            raise ValueError(
                f"report draft {draft.get('draft_id')}: EXPORTED drafts must record exported_lab_report_id"
            )

    versions_by_id: Dict[str, List[int]] = {}
    for report in reports.values():
        rid = report.get("lab_report_id") or ""
        versions_by_id.setdefault(rid, []).append(report.get("version"))
        key = f"{report.get('sample_order_id')}#v{report.get('sample_order_version')}"
        order = orders.get(key)
        if order is None:
            raise ValueError(
                f"lab report {rid} v{report.get('version')}: cites sample-order version {key} which is not imported"
            )
        requested = order.get("tests_requested") or []
        for field_name, code in (
            ("varroa_mites_per_100_bees", "VARROA"),
            ("nosema_spores_million", "NOSEMA"),
            ("pesticide_residue_ppm", "PESTICIDE_RESIDUE"),
        ):
            if report.get(field_name) is not None and code not in requested:
                raise ValueError(
                    f"lab report {rid} v{report.get('version')}: {field_name} is set but {code} is not in the "
                    f"cited order's tests_requested {requested}; use null for tests not requested or not performed"
                )

    for rid, versions in versions_by_id.items():
        ordered = sorted(v for v in versions if v is not None)
        if ordered != list(range(1, len(ordered) + 1)):
            raise ValueError(
                f"lab report {rid}: versions present are {ordered}; accepted versions are 1..{len(ordered)} contiguous"
            )
        for report in reports.values():
            if (report.get("lab_report_id") or "") != rid:
                continue
            version = report.get("version")
            prior = report.get("supersedes_version")
            if version == 1 and prior is not None:
                raise ValueError(
                    f"lab report {rid} version 1: supersedes_version must be null, got {prior}"
                )
            if version and version > 1 and prior != version - 1:
                raise ValueError(
                    f"lab report {rid} version {version}: supersedes_version must be {version - 1}, got {prior}"
                )


# ---------------------------------------------------------------------------
# Environment
# ---------------------------------------------------------------------------


class CentralValleyBeeLab:
    """Pollinator health laboratory manager console for the 2026 Stanislaus almond bloom."""

    def __init__(self, config: dict):
        self.config = CentralValleyBeeLabState(**config)

    # -------------------- internal helpers --------------------

    def _refusal(self, code: str, message: str, field: Optional[str] = None) -> dict:
        error: Dict[str, str] = {"code": code, "message": message}
        if field is not None:
            error["field"] = field
        return {"success": False, "error": error}

    def _wire_order(self, order: ReceivedSampleOrder) -> dict:
        return {
            "sample_order_id": order.sample_order_id,
            "version": order.version,
            "supersedes_version": order.supersedes_version,
            "placement_id": order.placement_id,
            "placement_version": order.placement_version,
            "apiary_registration_id": order.apiary_registration_id,
            "apiary_lot_id": order.apiary_lot_id,
            "sample_type": order.sample_type,
            "collected_at": order.collected_at,
            "tests_requested": list(order.tests_requested),
            "sample_status": order.sample_status,
        }

    def _wire_report(self, report: LaboratoryReport) -> dict:
        return {
            "lab_report_id": report.lab_report_id,
            "version": report.version,
            "supersedes_version": report.supersedes_version,
            "sample_order_id": report.sample_order_id,
            "sample_order_version": report.sample_order_version,
            "apiary_registration_id": report.apiary_registration_id,
            "apiary_lot_id": report.apiary_lot_id,
            "varroa_mites_per_100_bees": report.varroa_mites_per_100_bees,
            "nosema_spores_million": report.nosema_spores_million,
            "pesticide_residue_ppm": report.pesticide_residue_ppm,
            "report_status": report.report_status,
            "reported_at": report.reported_at,
        }

    def _result_payload(self, result: TestResult) -> dict:
        return {
            "result_id": result.result_id,
            "accession_id": result.accession_id,
            "test_code": result.test_code,
            "value": result.value,
            "unit": result.unit,
            "method": result.method,
            "result_status": result.result_status,
            "entered_at": result.entered_at,
        }

    def _results_for(self, accession_id: str) -> List[TestResult]:
        return sorted(
            [r for r in self.config.test_results.values() if r.accession_id == accession_id],
            key=lambda r: r.test_code,
        )

    def _accession_payload(self, accession: SampleAccession) -> dict:
        return {
            "accession_id": accession.accession_id,
            "sample_order_id": accession.sample_order_id,
            "sample_order_version": accession.sample_order_version,
            "apiary_registration_id": accession.apiary_registration_id,
            "apiary_lot_id": accession.apiary_lot_id,
            "sample_type_ordered": accession.sample_type_ordered,
            "sample_type_received": accession.sample_type_received,
            "collected_at": accession.collected_at,
            "received_at": accession.received_at,
            "container_condition": accession.container_condition,
            "quantity_adequate": accession.quantity_adequate,
            "accession_status": accession.accession_status,
            "test_results": [
                self._result_payload(r) for r in self._results_for(accession.accession_id)
            ],
        }

    def _draft_payload(self, draft: ReportDraft) -> dict:
        return {
            "draft_id": draft.draft_id,
            "accession_id": draft.accession_id,
            "sample_order_id": draft.sample_order_id,
            "sample_order_version": draft.sample_order_version,
            "base_lab_report_id": draft.base_lab_report_id,
            "base_report_version": draft.base_report_version,
            "intended_report_status": draft.intended_report_status,
            "varroa_mites_per_100_bees": draft.varroa_mites_per_100_bees,
            "nosema_spores_million": draft.nosema_spores_million,
            "pesticide_residue_ppm": draft.pesticide_residue_ppm,
            "draft_status": draft.draft_status,
            "exported_lab_report_id": draft.exported_lab_report_id,
            "exported_version": draft.exported_version,
            "created_at": draft.created_at,
            "updated_at": draft.updated_at,
        }

    def _current_order(self, sample_order_id: str) -> Optional[ReceivedSampleOrder]:
        best: Optional[ReceivedSampleOrder] = None
        for order in self.config.received_sample_orders.values():
            if order.sample_order_id != sample_order_id:
                continue
            if best is None or order.version > best.version:
                best = order
        return best

    def _current_report(self, lab_report_id: str) -> Optional[LaboratoryReport]:
        best: Optional[LaboratoryReport] = None
        for report in self.config.lab_reports.values():
            if report.lab_report_id != lab_report_id:
                continue
            if best is None or report.version > best.version:
                best = report
        return best

    def _identity_matches(self, order: ReceivedSampleOrder, accession: SampleAccession) -> bool:
        return (
            order.apiary_registration_id == accession.apiary_registration_id
            and order.apiary_lot_id == accession.apiary_lot_id
            and order.sample_type == accession.sample_type_ordered
            and order.collected_at == accession.collected_at
        )

    def _analyte_values(
        self, accession_id: str, order: ReceivedSampleOrder
    ) -> Dict[str, Optional[float]]:
        requested = set(order.tests_requested)
        found: Dict[str, float] = {}
        for result in self.config.test_results.values():
            if (
                result.accession_id == accession_id
                and result.result_status == "ACTIVE"
                and result.test_code in requested
            ):
                found[result.test_code] = result.value
        return {
            "varroa_mites_per_100_bees": found.get("VARROA") if "VARROA" in requested else None,
            "nosema_spores_million": found.get("NOSEMA") if "NOSEMA" in requested else None,
            "pesticide_residue_ppm": (
                found.get("PESTICIDE_RESIDUE") if "PESTICIDE_RESIDUE" in requested else None
            ),
        }

    def _resolve_cited_version(
        self, accession: SampleAccession, requested: Optional[int]
    ) -> Tuple[Optional[ReceivedSampleOrder], Optional[dict]]:
        current = self._current_order(accession.sample_order_id)
        if requested is not None:
            order = self.config.received_sample_orders.get(
                f"{accession.sample_order_id}#v{requested}"
            )
            if order is None:
                return None, self._refusal(
                    "SAMPLE_ORDER_VERSION_NOT_FOUND",
                    f"Sample order {accession.sample_order_id} version {requested} has not been imported",
                    "sample_order_version",
                )
            if current is None or current.version != order.version:
                current_version = current.version if current is not None else "none"
                return None, self._refusal(
                    "SAMPLE_ORDER_VERSION_NOT_CURRENT",
                    f"Sample order {accession.sample_order_id} version {requested} is not current "
                    f"(current version is {current_version}); refresh the draft against the current SUBMITTED version",
                    "sample_order_version",
                )
            if order.sample_status != "SUBMITTED":
                return None, self._refusal(
                    "SAMPLE_ORDER_VERSION_VOIDED",
                    f"Sample order {accession.sample_order_id} version {requested} is VOIDED and cannot be reported",
                    "sample_order_version",
                )
            if not self._identity_matches(order, accession):
                return None, self._refusal(
                    "SAMPLE_IDENTITY_CHANGED",
                    f"Sample order {accession.sample_order_id} version {requested} no longer matches accession "
                    f"{accession.accession_id} on apiary_registration_id/apiary_lot_id/sample_type/collected_at; "
                    f"a wrong sample identity needs a VOID report and a new accession",
                    "sample_order_version",
                )
            return order, None
        if current is None:
            return None, self._refusal(
                "SAMPLE_ORDER_NOT_FOUND",
                f"No sample order {accession.sample_order_id} has been imported",
                "sample_order_version",
            )
        if current.sample_status != "SUBMITTED":
            return None, self._refusal(
                "SAMPLE_ORDER_VERSION_VOIDED",
                f"Sample order {accession.sample_order_id} current version {current.version} is VOIDED and "
                f"cannot be reported; wait for a higher SUBMITTED version",
                "sample_order_version",
            )
        if not self._identity_matches(current, accession):
            return None, self._refusal(
                "SAMPLE_IDENTITY_CHANGED",
                f"Sample order {accession.sample_order_id} current version {current.version} changes the sample "
                f"identity of accession {accession.accession_id}; void the old report and access a new sample",
                "sample_order_version",
            )
        return current, None

    def _next_accession_id(self) -> str:
        number = self.config.accession_seq + 1
        accession_id = f"ACN-2026-{number:04d}"
        while accession_id in self.config.accessions:
            number += 1
            accession_id = f"ACN-2026-{number:04d}"
        self.config.accession_seq = number
        return accession_id

    def _next_result_id(self) -> str:
        number = self.config.result_seq + 1
        result_id = f"RES-2026-{number:04d}"
        while result_id in self.config.test_results:
            number += 1
            result_id = f"RES-2026-{number:04d}"
        self.config.result_seq = number
        return result_id

    def _next_draft_id(self) -> str:
        number = self.config.draft_seq + 1
        draft_id = f"DRF-2026-{number:04d}"
        while draft_id in self.config.report_drafts:
            number += 1
            draft_id = f"DRF-2026-{number:04d}"
        self.config.draft_seq = number
        return draft_id

    def _next_lab_report_id(self) -> str:
        highest = 0
        taken = set()
        for report in self.config.lab_reports.values():
            taken.add(report.lab_report_id)
            match = _REPORT_ID_RE.match(report.lab_report_id)
            if match:
                highest = max(highest, int(match.group(1)))
        number = highest + 1
        candidate = f"LBR-2026-{number:04d}"
        while candidate in taken:
            number += 1
            candidate = f"LBR-2026-{number:04d}"
        return candidate

    def _paginate(
        self, items: List[dict], page: int, page_size: int
    ) -> Tuple[Optional[dict], Optional[dict]]:
        if not _is_int(page) or page < 1:
            return None, self._refusal(
                "INVALID_PAGE", "page must be an integer >= 1", "page"
            )
        if not _is_int(page_size) or page_size < 1 or page_size > 100:
            return None, self._refusal(
                "INVALID_PAGE_SIZE",
                "page_size must be an integer between 1 and 100",
                "page_size",
            )
        start = (page - 1) * page_size
        return (
            {
                "items": items[start : start + page_size],
                "page": page,
                "page_size": page_size,
                "total": len(items),
            },
            None,
        )

    def _bad_filter(self, name: str, value) -> Optional[dict]:
        if value is not None and not _is_text(value):
            return self._refusal(
                "INVALID_ARGUMENT", f"{name} must be a non-empty string when supplied", name
            )
        return None

    # -------------------- inbound handoff --------------------

    @tool
    def import_sample_order(
        self,
        sample_order_id: str,
        version: int,
        supersedes_version: Optional[int],
        placement_id: str,
        placement_version: int,
        apiary_registration_id: str,
        apiary_lot_id: str,
        sample_type: Literal["ADULT_BEES", "BROOD", "HONEY", "POLLEN"],
        collected_at: str,
        tests_requested: List[Literal["VARROA", "NOSEMA", "PESTICIDE_RESIDUE"]],
        sample_status: Literal["SUBMITTED", "VOIDED"],
    ) -> dict:
        """Import one immutable versioned sample order from the Stanislaus County apiary office.

        Stores the wire values exactly as received and creates no accession, test result or
        report. The highest version per sample_order_id becomes current; a repeat import of an
        existing sample_order_id plus version is refused without any write.

        Args:
            sample_order_id: Peer sample-order business ID from the county office.
            version: Positive version starting at 1.
            supersedes_version: Immediately prior version; null only for version 1, otherwise version - 1.
            placement_id: Opaque beekeeper placement ID cited by the county office.
            placement_version: Positive placement version the sample order consumes.
            apiary_registration_id: County apiary registration ID, e.g. API-SC-2026-0148.
            apiary_lot_id: Beekeeper apiary lot ID, e.g. LOT-GV-07.
            sample_type: ADULT_BEES, BROOD, HONEY or POLLEN.
            collected_at: ISO 8601 UTC collection instant; future-scheduled collection is allowed.
            tests_requested: Non-empty unique subset of VARROA, NOSEMA, PESTICIDE_RESIDUE.
            sample_status: SUBMITTED or VOIDED.

        Returns:
            Dict with "sample_order" (the stored wire record) and "is_current", or a refusal
            envelope whose "error" object names the offending field and code.
        """
        if not _is_text(sample_order_id):
            return self._refusal(
                "INVALID_ARGUMENT", "sample_order_id must be a non-empty string", "sample_order_id"
            )
        if not _is_int(version) or version < 1:
            return self._refusal("INVALID_VERSION", "version must be an integer >= 1", "version")
        key = f"{sample_order_id}#v{version}"
        if key in self.config.received_sample_orders:
            return self._refusal(
                "SAMPLE_ORDER_VERSION_EXISTS",
                f"Sample order {sample_order_id} version {version} is already imported and immutable",
                "version",
            )
        if version == 1:
            if supersedes_version is not None:
                return self._refusal(
                    "INVALID_SUPERSEDES_VERSION",
                    "supersedes_version must be null for version 1",
                    "supersedes_version",
                )
        else:
            if not _is_int(supersedes_version) or supersedes_version != version - 1:
                return self._refusal(
                    "INVALID_SUPERSEDES_VERSION",
                    f"supersedes_version must be {version - 1} for version {version}",
                    "supersedes_version",
                )
        if not _is_text(placement_id):
            return self._refusal(
                "INVALID_ARGUMENT", "placement_id must be a non-empty string", "placement_id"
            )
        if not _is_int(placement_version) or placement_version < 1:
            return self._refusal(
                "INVALID_ARGUMENT", "placement_version must be an integer >= 1", "placement_version"
            )
        if not _is_text(apiary_registration_id):
            return self._refusal(
                "INVALID_ARGUMENT",
                "apiary_registration_id must be a non-empty string",
                "apiary_registration_id",
            )
        if not _is_text(apiary_lot_id):
            return self._refusal(
                "INVALID_ARGUMENT", "apiary_lot_id must be a non-empty string", "apiary_lot_id"
            )
        if not isinstance(sample_type, str) or sample_type not in SAMPLE_TYPES:
            return self._refusal(
                "INVALID_ARGUMENT",
                f"sample_type must be one of {list(SAMPLE_TYPES)}",
                "sample_type",
            )
        if _parse_utc(collected_at) is None:
            return self._refusal(
                "INVALID_TIMESTAMP",
                "collected_at must be an ISO 8601 UTC instant such as 2026-02-24T19:10:00Z",
                "collected_at",
            )
        if not isinstance(tests_requested, list) or not tests_requested:
            return self._refusal(
                "INVALID_TESTS_REQUESTED",
                "tests_requested must be a non-empty list drawn from "
                f"{list(TEST_CODES)}",
                "tests_requested",
            )
        cleaned: List[str] = []
        for code in tests_requested:
            if not isinstance(code, str) or code not in TEST_CODES:
                return self._refusal(
                    "INVALID_TESTS_REQUESTED",
                    f"tests_requested may only contain {list(TEST_CODES)}; got {code!r}",
                    "tests_requested",
                )
            if code in cleaned:
                return self._refusal(
                    "INVALID_TESTS_REQUESTED",
                    f"tests_requested must not repeat {code}",
                    "tests_requested",
                )
            cleaned.append(code)
        if not isinstance(sample_status, str) or sample_status not in ("SUBMITTED", "VOIDED"):
            return self._refusal(
                "INVALID_ARGUMENT",
                "sample_status must be SUBMITTED or VOIDED",
                "sample_status",
            )

        order = ReceivedSampleOrder(
            sample_order_id=sample_order_id,
            version=version,
            supersedes_version=supersedes_version,
            placement_id=placement_id,
            placement_version=placement_version,
            apiary_registration_id=apiary_registration_id,
            apiary_lot_id=apiary_lot_id,
            sample_type=sample_type,
            collected_at=collected_at,
            tests_requested=cleaned,
            sample_status=sample_status,
        )
        self.config.received_sample_orders[key] = order
        current = self._current_order(sample_order_id)
        return {
            "sample_order": self._wire_order(order),
            "is_current": current is not None and current.version == version,
        }

    @tool
    def list_sample_orders(
        self,
        sample_order_id: Optional[str] = None,
        version: Optional[int] = None,
        apiary_lot_id: Optional[str] = None,
        current_only: bool = False,
        page: int = 1,
        page_size: int = 20,
    ) -> dict:
        """List received sample-order versions with every wire value retained.

        Pure read: no state is written. Use it to find the exact current SUBMITTED version to
        cite when accessioning or reporting.

        Args:
            sample_order_id: Optional exact sample-order business ID filter.
            version: Optional exact version filter.
            apiary_lot_id: Optional apiary lot ID filter.
            current_only: When true, return only the highest version per sample_order_id.
            page: One-based page number, default 1.
            page_size: Page size between 1 and 100, default 20.

        Returns:
            Dict with "items" (wire records plus "is_current"), "page", "page_size" and "total",
            or a refusal envelope for an invalid page, page size or filter type.
        """
        for name, value in (
            ("sample_order_id", sample_order_id),
            ("apiary_lot_id", apiary_lot_id),
        ):
            refusal = self._bad_filter(name, value)
            if refusal is not None:
                return refusal
        if version is not None and (not _is_int(version) or version < 1):
            return self._refusal(
                "INVALID_ARGUMENT", "version must be an integer >= 1 when supplied", "version"
            )
        if not isinstance(current_only, bool):
            return self._refusal(
                "INVALID_ARGUMENT", "current_only must be a boolean", "current_only"
            )

        current_versions: Dict[str, int] = {}
        for order in self.config.received_sample_orders.values():
            current_versions[order.sample_order_id] = max(
                current_versions.get(order.sample_order_id, 0), order.version
            )
        items: List[dict] = []
        for order in self.config.received_sample_orders.values():
            if sample_order_id is not None and order.sample_order_id != sample_order_id:
                continue
            if version is not None and order.version != version:
                continue
            if apiary_lot_id is not None and order.apiary_lot_id != apiary_lot_id:
                continue
            is_current = current_versions.get(order.sample_order_id) == order.version
            if current_only and not is_current:
                continue
            item = self._wire_order(order)
            item["is_current"] = is_current
            items.append(item)
        items.sort(key=lambda item: (item["sample_order_id"], item["version"]))
        result, refusal = self._paginate(items, page, page_size)
        return refusal if refusal is not None else result

    # -------------------- accessioning --------------------

    @tool
    def record_sample_accession(
        self,
        sample_order_id: str,
        sample_order_version: int,
        received_sample_type: Literal["ADULT_BEES", "BROOD", "HONEY", "POLLEN"],
        received_at: str,
        container_condition: Literal[
            "ACCEPTABLE", "SEAL_BROKEN", "LEAKING", "DRY", "DECAYED", "MOLDY"
        ],
        quantity_adequate: bool,
    ) -> dict:
        """Record the laboratory's physical receipt of a sample against an exact sample-order version.

        The cited version must be the current SUBMITTED version of that sample_order_id and the
        received sample type must match the ordered type. Receipt must not precede collection or
        the opening instant, and not be later than current_time; an accession authorizes testing.

        Args:
            sample_order_id: Received sample-order business ID.
            sample_order_version: Exact received sample-order version to consume.
            received_sample_type: ADULT_BEES, BROOD, HONEY or POLLEN; must equal the ordered type.
            received_at: ISO 8601 UTC physical-receipt instant.
            container_condition: ACCEPTABLE, SEAL_BROKEN, LEAKING, DRY, DECAYED or MOLDY.
            quantity_adequate: False records receipt but blocks record_test_result.

        Returns:
            The accession object including "accession_id", copied identity fields, an empty
            "test_results" list and is status ACTIVE, or a refusal envelope.
        """
        if not _is_text(sample_order_id):
            return self._refusal(
                "INVALID_ARGUMENT", "sample_order_id must be a non-empty string", "sample_order_id"
            )
        if not _is_int(sample_order_version) or sample_order_version < 1:
            return self._refusal(
                "INVALID_ARGUMENT",
                "sample_order_version must be an integer >= 1",
                "sample_order_version",
            )
        if not isinstance(received_sample_type, str) or received_sample_type not in SAMPLE_TYPES:
            return self._refusal(
                "INVALID_ARGUMENT",
                f"received_sample_type must be one of {list(SAMPLE_TYPES)}",
                "received_sample_type",
            )
        if not isinstance(container_condition, str) or container_condition not in CONTAINER_CONDITIONS:
            return self._refusal(
                "INVALID_ARGUMENT",
                f"container_condition must be one of {list(CONTAINER_CONDITIONS)}",
                "container_condition",
            )
        if not isinstance(quantity_adequate, bool):
            return self._refusal(
                "INVALID_ARGUMENT", "quantity_adequate must be a boolean", "quantity_adequate"
            )
        received_dt = _parse_utc(received_at)
        if received_dt is None:
            return self._refusal(
                "INVALID_TIMESTAMP",
                "received_at must be an ISO 8601 UTC instant such as 2026-02-24T20:05:00Z",
                "received_at",
            )

        key = f"{sample_order_id}#v{sample_order_version}"
        order = self.config.received_sample_orders.get(key)
        if order is None:
            return self._refusal(
                "SAMPLE_ORDER_VERSION_NOT_FOUND",
                f"Sample order {sample_order_id} version {sample_order_version} has not been imported",
                "sample_order_version",
            )
        current = self._current_order(sample_order_id)
        if current is None or current.version != order.version:
            current_version = current.version if current is not None else "none"
            return self._refusal(
                "SAMPLE_ORDER_VERSION_NOT_CURRENT",
                f"Sample order {sample_order_id} version {sample_order_version} is not current "
                f"(current version is {current_version}); only the current version authorizes accessioning",
                "sample_order_version",
            )
        if order.sample_status != "SUBMITTED":
            return self._refusal(
                "SAMPLE_ORDER_VERSION_VOIDED",
                f"Sample order {sample_order_id} version {sample_order_version} is VOIDED and cannot be accessioned",
                "sample_order_version",
            )
        if received_sample_type != order.sample_type:
            return self._refusal(
                "SAMPLE_TYPE_MISMATCH",
                f"Received sample type {received_sample_type} does not match ordered sample type "
                f"{order.sample_type} on {key}",
                "received_sample_type",
            )
        for existing in self.config.accessions.values():
            if (
                existing.sample_order_id == sample_order_id
                and existing.sample_order_version == sample_order_version
                and existing.accession_status == "ACTIVE"
            ):
                return self._refusal(
                    "ACCESSION_EXISTS",
                    f"Accession {existing.accession_id} already records receipt of {key}; void it before "
                    f"recording a replacement accession",
                    "sample_order_version",
                )
        collected_dt = _parse_utc(order.collected_at)
        if collected_dt is None:
            return self._refusal(
                "INVALID_TIMESTAMP",
                f"Stored collected_at {order.collected_at} on {key} is not a valid UTC instant",
                "received_at",
            )
        if received_dt < collected_dt:
            return self._refusal(
                "RECEIVED_BEFORE_COLLECTED",
                f"received_at {received_at} precedes the collection instant {order.collected_at} of {key}",
                "received_at",
            )
        if received_dt < _OPENING_DT:
            return self._refusal(
                "RECEIVED_BEFORE_OPENING",
                f"received_at {received_at} precedes the opening instant {OPENING_INSTANT}",
                "received_at",
            )
        now_dt = _parse_utc(self.config.current_time)
        if now_dt is None:
            return self._refusal(
                "INVALID_CLOCK", "state current_time is not a valid UTC instant", "received_at"
            )
        if received_dt > now_dt:
            return self._refusal(
                "RECEIVED_AFTER_CURRENT_TIME",
                f"received_at {received_at} is later than current_time {self.config.current_time}",
                "received_at",
            )

        accession = SampleAccession(
            accession_id=self._next_accession_id(),
            sample_order_id=order.sample_order_id,
            sample_order_version=order.version,
            apiary_registration_id=order.apiary_registration_id,
            apiary_lot_id=order.apiary_lot_id,
            sample_type_ordered=order.sample_type,
            sample_type_received=received_sample_type,
            collected_at=order.collected_at,
            received_at=received_at,
            container_condition=container_condition,
            quantity_adequate=quantity_adequate,
            accession_status="ACTIVE",
        )
        self.config.accessions[accession.accession_id] = accession
        return self._accession_payload(accession)

    @tool
    def list_accessions(
        self,
        accession_id: Optional[str] = None,
        sample_order_id: Optional[str] = None,
        sample_order_version: Optional[int] = None,
        apiary_lot_id: Optional[str] = None,
        page: int = 1,
        page_size: int = 20,
    ) -> dict:
        """List accessions with their nested test results.

        Pure read: no state is written. Use it to confirm physical receipt, quantity adequacy
        and which analytes have been recorded before drafting or refreshing a report.

        Args:
            accession_id: Optional exact accession identifier filter.
            sample_order_id: Optional sample-order business ID filter.
            sample_order_version: Optional exact sample-order version filter.
            apiary_lot_id: Optional apiary lot ID filter.
            page: One-based page number, default 1.
            page_size: Page size between 1 and 100, default 20.

        Returns:
            Dict with "items" (each accession plus nested "test_results"), "page", "page_size"
            and "total", or a refusal envelope for an invalid page, page size or filter type.
        """
        for name, value in (
            ("accession_id", accession_id),
            ("sample_order_id", sample_order_id),
            ("apiary_lot_id", apiary_lot_id),
        ):
            refusal = self._bad_filter(name, value)
            if refusal is not None:
                return refusal
        if sample_order_version is not None and (
            not _is_int(sample_order_version) or sample_order_version < 1
        ):
            return self._refusal(
                "INVALID_ARGUMENT",
                "sample_order_version must be an integer >= 1 when supplied",
                "sample_order_version",
            )

        items: List[dict] = []
        for accession in self.config.accessions.values():
            if accession_id is not None and accession.accession_id != accession_id:
                continue
            if sample_order_id is not None and accession.sample_order_id != sample_order_id:
                continue
            if (
                sample_order_version is not None
                and accession.sample_order_version != sample_order_version
            ):
                continue
            if apiary_lot_id is not None and accession.apiary_lot_id != apiary_lot_id:
                continue
            items.append(self._accession_payload(accession))
        items.sort(key=lambda item: item["accession_id"])
        result, refusal = self._paginate(items, page, page_size)
        return refusal if refusal is not None else result

    @tool
    def void_sample_accession(self, accession_id: str) -> dict:
        """Void an accession before any report cites it, preserving it for audit.

        Refuses when an OPEN draft still references the accession (discard the draft first) or
        when an exported report already cites it (void the report instead). Existing test
        results stay readable but no longer feed new drafts.

        Args:
            accession_id: Accession to retire.

        Returns:
            The accession object with "accession_status" VOIDED and its nested test results, or
            a refusal envelope naming the blocking draft or report.
        """
        if not _is_text(accession_id):
            return self._refusal(
                "INVALID_ARGUMENT", "accession_id must be a non-empty string", "accession_id"
            )
        accession = self.config.accessions.get(accession_id)
        if accession is None:
            return self._refusal(
                "ACCESSION_NOT_FOUND", f"No accession {accession_id} exists", "accession_id"
            )
        if accession.accession_status != "ACTIVE":
            return self._refusal(
                "ACCESSION_ALREADY_VOIDED",
                f"Accession {accession_id} is already VOIDED",
                "accession_id",
            )
        for draft in self.config.report_drafts.values():
            if draft.accession_id != accession_id:
                continue
            if draft.draft_status == "OPEN":
                return self._refusal(
                    "ACCESSION_HAS_OPEN_DRAFT",
                    f"Accession {accession_id} is referenced by OPEN draft {draft.draft_id}; discard that draft first",
                    "accession_id",
                )
            if draft.draft_status == "EXPORTED":
                return self._refusal(
                    "ACCESSION_REFERENCED_BY_REPORT",
                    f"Accession {accession_id} already produced lab report {draft.exported_lab_report_id} "
                    f"v{draft.exported_version}; void that report (VOID version) instead of the accession",
                    "accession_id",
                )
        accession.accession_status = "VOIDED"
        return self._accession_payload(accession)

    # -------------------- test results --------------------

    @tool
    def record_test_result(
        self,
        accession_id: str,
        test_code: Literal["VARROA", "NOSEMA", "PESTICIDE_RESIDUE"],
        value: float,
    ) -> dict:
        """Record or replace one measured analyte on an ACTIVE, adequate accession.

        The test must appear in the tests_requested set of the sample-order version the
        accession cites. One result row exists per accession and test code: an existing row is
        replaced (and reactivated if VOIDED) with entered_at set to current_time. Recorded
        results never alter an already exported report.

        Args:
            accession_id: ACTIVE accession receiving the result.
            test_code: VARROA (mites per 100 adult bees), NOSEMA (million spores per bee) or
                PESTICIDE_RESIDUE (ppm, 0.0 means tested non-detect).
            value: Finite decimal >= 0 in the test's unit, stored unrounded.

        Returns:
            The stored result object with "result_id", unit, method, ACTIVE status and
            "entered_at", or a refusal envelope.
        """
        if not _is_text(accession_id):
            return self._refusal(
                "INVALID_ARGUMENT", "accession_id must be a non-empty string", "accession_id"
            )
        if not isinstance(test_code, str) or test_code not in TEST_CODES:
            return self._refusal(
                "INVALID_ARGUMENT", f"test_code must be one of {list(TEST_CODES)}", "test_code"
            )
        if not _is_number(value):
            return self._refusal(
                "INVALID_VALUE",
                "value must be a finite JSON number >= 0 for a performed test; leave the analyte null "
                "on the report when the test was not performed",
                "value",
            )
        if isinstance(value, int) and abs(value) > 2**53:
            return self._refusal(
                "INVALID_VALUE",
                "value is too large to store without losing precision; supply a decimal in the test's unit",
                "value",
            )
        if value < 0:
            return self._refusal("INVALID_VALUE", "value must be >= 0", "value")

        accession = self.config.accessions.get(accession_id)
        if accession is None:
            return self._refusal(
                "ACCESSION_NOT_FOUND", f"No accession {accession_id} exists", "accession_id"
            )
        if accession.accession_status != "ACTIVE":
            return self._refusal(
                "ACCESSION_VOIDED",
                f"Accession {accession_id} is VOIDED and cannot receive test results",
                "accession_id",
            )
        if not accession.quantity_adequate:
            return self._refusal(
                "QUANTITY_INADEQUATE",
                f"Accession {accession_id} records an inadequate sample quantity and cannot be tested",
                "accession_id",
            )
        order = self.config.received_sample_orders.get(
            f"{accession.sample_order_id}#v{accession.sample_order_version}"
        )
        if order is None:
            return self._refusal(
                "SAMPLE_ORDER_VERSION_NOT_FOUND",
                f"Accession {accession_id} cites sample-order version {accession.sample_order_id} "
                f"v{accession.sample_order_version} which is not imported",
                "accession_id",
            )
        if test_code not in order.tests_requested:
            return self._refusal(
                "TEST_NOT_REQUESTED",
                f"{test_code} is not in tests_requested {list(order.tests_requested)} of "
                f"{accession.sample_order_id} v{accession.sample_order_version}",
                "test_code",
            )

        existing: Optional[TestResult] = None
        for result in self.config.test_results.values():
            if result.accession_id == accession_id and result.test_code == test_code:
                existing = result
                break
        now = self.config.current_time
        if existing is not None:
            existing.value = float(value)
            existing.unit = TEST_UNITS[test_code]
            existing.method = TEST_METHODS[test_code]
            existing.result_status = "ACTIVE"
            existing.entered_at = now
            return self._result_payload(existing)

        result = TestResult(
            result_id=self._next_result_id(),
            accession_id=accession_id,
            test_code=test_code,
            value=float(value),
            unit=TEST_UNITS[test_code],
            method=TEST_METHODS[test_code],
            result_status="ACTIVE",
            entered_at=now,
        )
        self.config.test_results[result.result_id] = result
        return self._result_payload(result)

    @tool
    def void_test_result(self, result_id: str) -> dict:
        """Void one recorded analyte result so it stops feeding report drafts.

        Exported reports that already used the value are unchanged; refresh an OPEN draft or
        create a CORRECTED draft to report without it. Refuses an already VOIDED result.

        Args:
            result_id: Test result to retire.

        Returns:
            The result object with "result_status" VOIDED and its original "entered_at", or a
            refusal envelope.
        """
        if not _is_text(result_id):
            return self._refusal(
                "INVALID_ARGUMENT", "result_id must be a non-empty string", "result_id"
            )
        result = self.config.test_results.get(result_id)
        if result is None:
            return self._refusal(
                "RESULT_NOT_FOUND", f"No test result {result_id} exists", "result_id"
            )
        if result.result_status != "ACTIVE":
            return self._refusal(
                "RESULT_ALREADY_VOIDED", f"Test result {result_id} is already VOIDED", "result_id"
            )
        result.result_status = "VOIDED"
        return self._result_payload(result)

    # -------------------- report drafts --------------------

    @tool
    def create_report_draft(
        self,
        accession_id: str,
        sample_order_version: Optional[int] = None,
        base_lab_report_id: Optional[str] = None,
        intended_report_status: Literal["FINAL", "CORRECTED", "VOID"] = "FINAL",
    ) -> dict:
        """Assemble an editable report draft from an accession; no peer effect until export.

        A FINAL draft (no base) requires that the accession has not already produced a report
        and cites the current SUBMITTED sample-order version whose sample identity matches the
        accession. CORRECTED and VOID drafts require base_lab_report_id, capture its current
        version and copy its values; CORRECTED then recomputes from ACTIVE results, while VOID
        keeps the base's historical sample-order version.

        Args:
            accession_id: Accession supplying sample identity and test results.
            sample_order_version: Optional exact version to cite; must be current SUBMITTED and
                identity-match the accession. Omit to use the current version.
            base_lab_report_id: Existing lab_report_id for CORRECTED or VOID; omit for FINAL.
            intended_report_status: FINAL (default), CORRECTED or VOID.

        Returns:
            The OPEN draft object with its cited version, analyte values (null for tests not
            requested or not performed) and local identifiers, or a refusal envelope.
        """
        if not _is_text(accession_id):
            return self._refusal(
                "INVALID_ARGUMENT", "accession_id must be a non-empty string", "accession_id"
            )
        accession = self.config.accessions.get(accession_id)
        if accession is None:
            return self._refusal(
                "ACCESSION_NOT_FOUND", f"No accession {accession_id} exists", "accession_id"
            )
        if accession.accession_status != "ACTIVE":
            return self._refusal(
                "ACCESSION_VOIDED",
                f"Accession {accession_id} is VOIDED and cannot feed a report draft",
                "accession_id",
            )
        status = intended_report_status if intended_report_status is not None else "FINAL"
        if status not in ("FINAL", "CORRECTED", "VOID"):
            return self._refusal(
                "INVALID_ARGUMENT",
                "intended_report_status must be FINAL, CORRECTED or VOID",
                "intended_report_status",
            )
        if sample_order_version is not None and (
            not _is_int(sample_order_version) or sample_order_version < 1
        ):
            return self._refusal(
                "INVALID_ARGUMENT",
                "sample_order_version must be an integer >= 1 when supplied",
                "sample_order_version",
            )
        if base_lab_report_id is not None and not _is_text(base_lab_report_id):
            return self._refusal(
                "INVALID_ARGUMENT",
                "base_lab_report_id must be a non-empty string when supplied",
                "base_lab_report_id",
            )

        base_id: Optional[str] = None
        base_version: Optional[int] = None
        if status == "FINAL":
            if base_lab_report_id is not None:
                return self._refusal(
                    "BASE_REPORT_NOT_ALLOWED",
                    "A FINAL draft must not carry base_lab_report_id; use intended_report_status "
                    "CORRECTED or VOID to amend an existing lab_report_id",
                    "base_lab_report_id",
                )
            for report in self.config.lab_reports.values():
                if report.accession_id == accession.accession_id:
                    return self._refusal(
                        "FINAL_REPORT_EXISTS",
                        f"Accession {accession.accession_id} already produced lab report "
                        f"{report.lab_report_id} v{report.version}; amend it with a CORRECTED or VOID draft",
                        "accession_id",
                    )
            order, refusal = self._resolve_cited_version(accession, sample_order_version)
            if refusal is not None:
                return refusal
            values = self._analyte_values(accession.accession_id, order)
        else:
            if base_lab_report_id is None:
                return self._refusal(
                    "BASE_REPORT_REQUIRED",
                    f"A {status} draft must supply base_lab_report_id",
                    "base_lab_report_id",
                )
            current = self._current_report(base_lab_report_id)
            if current is None:
                return self._refusal(
                    "BASE_REPORT_NOT_FOUND",
                    f"No laboratory report {base_lab_report_id} has been exported",
                    "base_lab_report_id",
                )
            if current.report_status == "VOID":
                return self._refusal(
                    "BASE_REPORT_VOIDED",
                    f"Lab report {base_lab_report_id} v{current.version} is VOID and terminal; a wrong "
                    f"sample identity needs a new accession and a new lab_report_id",
                    "base_lab_report_id",
                )
            if (
                current.sample_order_id != accession.sample_order_id
                or current.apiary_registration_id != accession.apiary_registration_id
                or current.apiary_lot_id != accession.apiary_lot_id
            ):
                return self._refusal(
                    "SAMPLE_IDENTITY_CHANGED",
                    f"Lab report {base_lab_report_id} cites sample order {current.sample_order_id} "
                    f"({current.apiary_registration_id}/{current.apiary_lot_id}) but accession "
                    f"{accession.accession_id} cites {accession.sample_order_id} "
                    f"({accession.apiary_registration_id}/{accession.apiary_lot_id}); a wrong sample "
                    f"identity needs a VOID version of the old report",
                    "base_lab_report_id",
                )
            base_id = current.lab_report_id
            base_version = current.version
            if status == "VOID":
                historical = self.config.received_sample_orders.get(
                    f"{current.sample_order_id}#v{current.sample_order_version}"
                )
                if historical is None:
                    return self._refusal(
                        "SAMPLE_ORDER_VERSION_NOT_FOUND",
                        f"Lab report {base_lab_report_id} cites sample-order version "
                        f"{current.sample_order_id} v{current.sample_order_version} which is not imported",
                        "base_lab_report_id",
                    )
                order = historical
                values = {
                    "varroa_mites_per_100_bees": current.varroa_mites_per_100_bees,
                    "nosema_spores_million": current.nosema_spores_million,
                    "pesticide_residue_ppm": current.pesticide_residue_ppm,
                }
            else:
                order, refusal = self._resolve_cited_version(accession, sample_order_version)
                if refusal is not None:
                    return refusal
                values = self._analyte_values(accession.accession_id, order)

        now = self.config.current_time
        draft = ReportDraft(
            draft_id=self._next_draft_id(),
            accession_id=accession.accession_id,
            sample_order_id=accession.sample_order_id,
            sample_order_version=order.version,
            base_lab_report_id=base_id,
            base_report_version=base_version,
            intended_report_status=status,
            varroa_mites_per_100_bees=values["varroa_mites_per_100_bees"],
            nosema_spores_million=values["nosema_spores_million"],
            pesticide_residue_ppm=values["pesticide_residue_ppm"],
            draft_status="OPEN",
            exported_lab_report_id=None,
            exported_version=None,
            created_at=now,
            updated_at=now,
        )
        self.config.report_drafts[draft.draft_id] = draft
        return self._draft_payload(draft)

    @tool
    def refresh_report_draft(self, draft_id: str, sample_order_version: Optional[int] = None) -> dict:
        """Recompute an OPEN FINAL or CORRECTED draft from current ACTIVE test results.

        Optionally re-points the draft to a current SUBMITTED sample-order version whose sample
        identity matches the accession; a changed sample identity cannot be refreshed and needs
        the VOID plus new-lab_report_id path. VOID, DISCARDED and EXPORTED drafts cannot be
        refreshed.

        Args:
            draft_id: OPEN draft to refresh.
            sample_order_version: Optional current SUBMITTED version to cite; omit to keep the
                current version of the draft's sample order when its identity still matches.

        Returns:
            The updated OPEN draft with recomputed analyte values and a new "updated_at", or a
            refusal envelope.
        """
        if not _is_text(draft_id):
            return self._refusal(
                "INVALID_ARGUMENT", "draft_id must be a non-empty string", "draft_id"
            )
        if sample_order_version is not None and (
            not _is_int(sample_order_version) or sample_order_version < 1
        ):
            return self._refusal(
                "INVALID_ARGUMENT",
                "sample_order_version must be an integer >= 1 when supplied",
                "sample_order_version",
            )
        draft = self.config.report_drafts.get(draft_id)
        if draft is None:
            return self._refusal(
                "DRAFT_NOT_FOUND", f"No report draft {draft_id} exists", "draft_id"
            )
        if draft.draft_status != "OPEN":
            return self._refusal(
                "DRAFT_NOT_OPEN",
                f"Draft {draft_id} is {draft.draft_status}; only an OPEN draft can be refreshed",
                "draft_id",
            )
        if draft.intended_report_status == "VOID":
            return self._refusal(
                "DRAFT_NOT_REFRESHABLE",
                f"Draft {draft_id} is a VOID draft and keeps the base report's values",
                "draft_id",
            )
        accession = self.config.accessions.get(draft.accession_id)
        if accession is None:
            return self._refusal(
                "ACCESSION_NOT_FOUND",
                f"Draft {draft_id} cites accession {draft.accession_id} which does not exist",
                "draft_id",
            )
        order, refusal = self._resolve_cited_version(accession, sample_order_version)
        if refusal is not None:
            return refusal
        values = self._analyte_values(accession.accession_id, order)
        draft.sample_order_id = accession.sample_order_id
        draft.sample_order_version = order.version
        draft.varroa_mites_per_100_bees = values["varroa_mites_per_100_bees"]
        draft.nosema_spores_million = values["nosema_spores_million"]
        draft.pesticide_residue_ppm = values["pesticide_residue_ppm"]
        draft.updated_at = self.config.current_time
        return self._draft_payload(draft)

    @tool
    def discard_report_draft(self, draft_id: str) -> dict:
        """Discard an unexported draft so it can never reach the county office.

        No wire record is created or changed. Refuses a draft that is already EXPORTED or
        DISCARDED.

        Args:
            draft_id: OPEN draft to discard.

        Returns:
            The draft object with "draft_status" DISCARDED and a new "updated_at", or a refusal
            envelope.
        """
        if not _is_text(draft_id):
            return self._refusal(
                "INVALID_ARGUMENT", "draft_id must be a non-empty string", "draft_id"
            )
        draft = self.config.report_drafts.get(draft_id)
        if draft is None:
            return self._refusal(
                "DRAFT_NOT_FOUND", f"No report draft {draft_id} exists", "draft_id"
            )
        if draft.draft_status != "OPEN":
            return self._refusal(
                "DRAFT_NOT_OPEN",
                f"Draft {draft_id} is {draft.draft_status}; only an OPEN draft can be discarded",
                "draft_id",
            )
        draft.draft_status = "DISCARDED"
        draft.updated_at = self.config.current_time
        return self._draft_payload(draft)

    # -------------------- outbound handoff --------------------

    @tool
    def export_lab_report(self, draft_id: str) -> dict:
        """Export the OPEN draft as the next versioned laboratory report to the county office.

        FINAL and CORRECTED exports require the draft's cited sample-order version to still be
        current and SUBMITTED with an unchanged sample identity and values matching current
        ACTIVE test results, otherwise refresh the draft first. CORRECTED and VOID exports
        require the base report to still be the current, not-VOID version. A VOID export
        withdraws the lineage and is terminal for that lab_report_id.

        Args:
            draft_id: OPEN draft to export as the next report version.

        Returns:
            The exact 12-key wire report (lab_report_id, version, supersedes_version, sample
            order citation, copied apiary identity, three nullable analytes, report_status and
            reported_at), or a refusal envelope.
        """
        if not _is_text(draft_id):
            return self._refusal(
                "INVALID_ARGUMENT", "draft_id must be a non-empty string", "draft_id"
            )
        draft = self.config.report_drafts.get(draft_id)
        if draft is None:
            return self._refusal(
                "DRAFT_NOT_FOUND", f"No report draft {draft_id} exists", "draft_id"
            )
        if draft.draft_status != "OPEN":
            return self._refusal(
                "DRAFT_NOT_OPEN",
                f"Draft {draft_id} is {draft.draft_status}; only an OPEN draft can be exported",
                "draft_id",
            )
        accession = self.config.accessions.get(draft.accession_id)
        if accession is None:
            return self._refusal(
                "ACCESSION_NOT_FOUND",
                f"Draft {draft_id} cites accession {draft.accession_id} which does not exist",
                "draft_id",
            )
        now_dt = _parse_utc(self.config.current_time)
        received_dt = _parse_utc(accession.received_at)
        if now_dt is None or received_dt is None:
            return self._refusal(
                "INVALID_CLOCK",
                "current_time or the accession received_at is not a valid ISO 8601 UTC instant",
                "draft_id",
            )
        if received_dt > now_dt:
            return self._refusal(
                "REPORT_BEFORE_RECEIPT",
                f"Accession {accession.accession_id} was received at {accession.received_at}, which is "
                f"later than current_time {self.config.current_time}",
                "draft_id",
            )

        status = draft.intended_report_status
        order: Optional[ReceivedSampleOrder] = None
        if status in ("FINAL", "CORRECTED"):
            current_order = self._current_order(draft.sample_order_id)
            if current_order is None or current_order.version != draft.sample_order_version:
                current_version = current_order.version if current_order is not None else "none"
                return self._refusal(
                    "SAMPLE_ORDER_VERSION_NOT_CURRENT",
                    f"Draft {draft_id} cites {draft.sample_order_id} v{draft.sample_order_version} which is "
                    f"no longer current (current version is {current_version}); call refresh_report_draft "
                    f"before exporting",
                    "draft_id",
                )
            if current_order.sample_status != "SUBMITTED":
                return self._refusal(
                    "SAMPLE_ORDER_VERSION_VOIDED",
                    f"Draft {draft_id} cites {draft.sample_order_id} v{current_order.version} which is VOIDED; "
                    f"a VOIDED sample order cannot support a FINAL or CORRECTED report",
                    "draft_id",
                )
            if not self._identity_matches(current_order, accession):
                return self._refusal(
                    "SAMPLE_IDENTITY_CHANGED",
                    f"{draft.sample_order_id} v{current_order.version} no longer matches accession "
                    f"{accession.accession_id}; a wrong sample identity needs a VOID report and a new accession",
                    "draft_id",
                )
            recomputed = self._analyte_values(accession.accession_id, current_order)
            stored = {
                "varroa_mites_per_100_bees": draft.varroa_mites_per_100_bees,
                "nosema_spores_million": draft.nosema_spores_million,
                "pesticide_residue_ppm": draft.pesticide_residue_ppm,
            }
            if recomputed != stored:
                return self._refusal(
                    "DRAFT_OUT_OF_DATE",
                    f"Draft {draft_id} stores {stored} but current ACTIVE results on accession "
                    f"{accession.accession_id} give {recomputed}; call refresh_report_draft first",
                    "draft_id",
                )
            order = current_order
        else:
            order = self.config.received_sample_orders.get(
                f"{draft.sample_order_id}#v{draft.sample_order_version}"
            )
            if order is None:
                return self._refusal(
                    "SAMPLE_ORDER_VERSION_NOT_FOUND",
                    f"Draft {draft_id} cites {draft.sample_order_id} v{draft.sample_order_version} "
                    f"which is not imported",
                    "draft_id",
                )

        lab_report_id: str
        version: int
        supersedes_version: Optional[int]
        if status in ("CORRECTED", "VOID"):
            current_report = self._current_report(draft.base_lab_report_id or "")
            if current_report is None:
                return self._refusal(
                    "BASE_REPORT_NOT_FOUND",
                    f"Draft {draft_id} cites base report {draft.base_lab_report_id} which has not been exported",
                    "draft_id",
                )
            if draft.base_report_version != current_report.version:
                return self._refusal(
                    "BASE_REPORT_STALE",
                    f"Draft {draft_id} captured base report {current_report.lab_report_id} "
                    f"v{draft.base_report_version} but the current version is {current_report.version}; "
                    f"create a new {status} draft against the current version",
                    "draft_id",
                )
            if current_report.report_status == "VOID":
                return self._refusal(
                    "BASE_REPORT_VOIDED",
                    f"Lab report {current_report.lab_report_id} v{current_report.version} is VOID and "
                    f"terminal; a new sample identity needs a new accession and lab_report_id",
                    "draft_id",
                )
            lab_report_id = current_report.lab_report_id
            version = current_report.version + 1
            supersedes_version = current_report.version
        else:
            for report in self.config.lab_reports.values():
                if report.accession_id == accession.accession_id:
                    return self._refusal(
                        "FINAL_REPORT_EXISTS",
                        f"Accession {accession.accession_id} already produced lab report "
                        f"{report.lab_report_id}; use a CORRECTED or VOID draft to amend it",
                        "draft_id",
                    )
            lab_report_id = self._next_lab_report_id()
            version = 1
            supersedes_version = None

        report = LaboratoryReport(
            lab_report_id=lab_report_id,
            version=version,
            supersedes_version=supersedes_version,
            sample_order_id=draft.sample_order_id,
            sample_order_version=draft.sample_order_version,
            apiary_registration_id=order.apiary_registration_id,
            apiary_lot_id=order.apiary_lot_id,
            varroa_mites_per_100_bees=draft.varroa_mites_per_100_bees,
            nosema_spores_million=draft.nosema_spores_million,
            pesticide_residue_ppm=draft.pesticide_residue_ppm,
            report_status=status,
            reported_at=self.config.current_time,
            accession_id=accession.accession_id,
        )
        self.config.lab_reports[f"{lab_report_id}#v{version}"] = report
        draft.draft_status = "EXPORTED"
        draft.exported_lab_report_id = lab_report_id
        draft.exported_version = version
        draft.updated_at = self.config.current_time
        return self._wire_report(report)

    # -------------------- readback --------------------

    @tool
    def list_lab_reports(
        self,
        lab_report_id: Optional[str] = None,
        version: Optional[int] = None,
        sample_order_id: Optional[str] = None,
        apiary_lot_id: Optional[str] = None,
        current_only: bool = False,
        page: int = 1,
        page_size: int = 20,
    ) -> dict:
        """List exported laboratory report versions with every wire field retained.

        Pure read: no state is written. Lower versions remain readable audit; use it to
        reconstruct the exact report version the county office cites.

        Args:
            lab_report_id: Optional exact report business ID filter.
            version: Optional exact report version filter.
            sample_order_id: Optional sample-order business ID filter.
            apiary_lot_id: Optional apiary lot ID filter.
            current_only: When true, return only the highest version per lab_report_id.
            page: One-based page number, default 1.
            page_size: Page size between 1 and 100, default 20.

        Returns:
            Dict with "items" (the 12-key wire report plus "is_current"), "page", "page_size"
            and "total", or a refusal envelope for an invalid page, page size or filter type.
        """
        for name, value in (
            ("lab_report_id", lab_report_id),
            ("sample_order_id", sample_order_id),
            ("apiary_lot_id", apiary_lot_id),
        ):
            refusal = self._bad_filter(name, value)
            if refusal is not None:
                return refusal
        if version is not None and (not _is_int(version) or version < 1):
            return self._refusal(
                "INVALID_ARGUMENT", "version must be an integer >= 1 when supplied", "version"
            )
        if not isinstance(current_only, bool):
            return self._refusal(
                "INVALID_ARGUMENT", "current_only must be a boolean", "current_only"
            )

        current_versions: Dict[str, int] = {}
        for report in self.config.lab_reports.values():
            current_versions[report.lab_report_id] = max(
                current_versions.get(report.lab_report_id, 0), report.version
            )
        items: List[dict] = []
        for report in self.config.lab_reports.values():
            if lab_report_id is not None and report.lab_report_id != lab_report_id:
                continue
            if version is not None and report.version != version:
                continue
            if sample_order_id is not None and report.sample_order_id != sample_order_id:
                continue
            if apiary_lot_id is not None and report.apiary_lot_id != apiary_lot_id:
                continue
            is_current = current_versions.get(report.lab_report_id) == report.version
            if current_only and not is_current:
                continue
            item = self._wire_report(report)
            item["is_current"] = is_current
            items.append(item)
        items.sort(key=lambda item: (item["lab_report_id"], item["version"]))
        result, refusal = self._paginate(items, page, page_size)
        return refusal if refusal is not None else result

    @tool
    def list_report_drafts(
        self,
        draft_id: Optional[str] = None,
        accession_id: Optional[str] = None,
        sample_order_id: Optional[str] = None,
        draft_status: Optional[Literal["OPEN", "DISCARDED", "EXPORTED"]] = None,
        page: int = 1,
        page_size: int = 20,
    ) -> dict:
        """List local report drafts so the manager can find working copies before acting.

        Pure read: no state is written. Drafts are invisible to the county office until
        export_lab_report creates a numbered report version.

        Args:
            draft_id: Optional exact draft identifier filter.
            accession_id: Optional accession identifier filter.
            sample_order_id: Optional sample-order business ID filter.
            draft_status: Optional OPEN, DISCARDED or EXPORTED filter.
            page: One-based page number, default 1.
            page_size: Page size between 1 and 100, default 20.

        Returns:
            Dict with "items" (every local draft field), "page", "page_size" and "total", or a
            refusal envelope for an invalid page, page size or filter type.
        """
        for name, value in (
            ("draft_id", draft_id),
            ("accession_id", accession_id),
            ("sample_order_id", sample_order_id),
        ):
            refusal = self._bad_filter(name, value)
            if refusal is not None:
                return refusal
        if draft_status is not None and (
            not isinstance(draft_status, str)
            or draft_status not in ("OPEN", "DISCARDED", "EXPORTED")
        ):
            return self._refusal(
                "INVALID_ARGUMENT",
                "draft_status must be OPEN, DISCARDED or EXPORTED when supplied",
                "draft_status",
            )

        items: List[dict] = []
        for draft in self.config.report_drafts.values():
            if draft_id is not None and draft.draft_id != draft_id:
                continue
            if accession_id is not None and draft.accession_id != accession_id:
                continue
            if sample_order_id is not None and draft.sample_order_id != sample_order_id:
                continue
            if draft_status is not None and draft.draft_status != draft_status:
                continue
            items.append(self._draft_payload(draft))
        items.sort(key=lambda item: item["draft_id"])
        result, refusal = self._paginate(items, page, page_size)
        return refusal if refusal is not None else result


DATABASE_SCHEMA = [
    ReceivedSampleOrder,
    SampleAccession,
    TestResult,
    ReportDraft,
    LaboratoryReport,
    CentralValleyBeeLabState,
]

TOOL_CLASS = CentralValleyBeeLab
