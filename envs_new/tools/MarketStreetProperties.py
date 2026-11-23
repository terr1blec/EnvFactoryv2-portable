"""MarketStreetProperties - facilities-compliance desk for the BWD-CC-2026 backflow cycle.

Imports City of Brookhaven Water Department compliance notices, issues versioned repair
work orders to Summit Plumbing, receives repair completions and exports versioned repair
evidence back to BrookhavenWaterCC.
"""

from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Dict, List, Literal, Optional
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field

from src.utils.decorator import tool

NY = ZoneInfo("America/New_York")
INITIAL_TIME = "2026-09-14T13:00:00+00:00"

NOTICE_TYPES = ("TEST_OVERDUE", "TEST_FAILED", "REPAIR_REQUIRED")
REPAIR_BASIS_TYPES = ("TEST_FAILED", "REPAIR_REQUIRED")
REPAIR_SCOPES = ("REPLACE_RELIEF_VALVE", "REPLACE_CHECK_VALVE", "REPLACE_ASSEMBLY")


# --------------------------------------------------------------------------------------
# Refusal envelope
# --------------------------------------------------------------------------------------
class _Refusal(Exception):
    """A controlled refusal that leaves state unchanged."""

    def __init__(self, code: str, message: str, field: Optional[str] = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field

    def payload(self) -> dict:
        error = {"code": self.code, "message": self.message}
        if self.field is not None:
            error["field"] = self.field
        return {"error": error}


# --------------------------------------------------------------------------------------
# Small value helpers (pure, deterministic)
# --------------------------------------------------------------------------------------
def _need_str(value: object, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise _Refusal("INVALID_ARGUMENT", f"{field} must be a non-empty string", field)
    return value


def _need_int(value: object, field: str, minimum: Optional[int] = None) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise _Refusal("INVALID_ARGUMENT", f"{field} must be an integer", field)
    if minimum is not None and value < minimum:
        raise _Refusal("INVALID_ARGUMENT", f"{field} must be {minimum} or greater", field)
    return value


def _need_bool(value: object, field: str) -> bool:
    if not isinstance(value, bool):
        raise _Refusal("INVALID_ARGUMENT", f"{field} must be true or false", field)
    return value


def _parse_date(value: object, field: str) -> date:
    if not isinstance(value, str) or len(value) != 10:
        raise _Refusal("INVALID_DATE", f"{field} must be a YYYY-MM-DD calendar date; got {value!r}", field)
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise _Refusal("INVALID_DATE", f"{field} must be a real YYYY-MM-DD calendar date; got {value!r}", field) from None


def _parse_instant(value: object, field: str) -> datetime:
    if not isinstance(value, str):
        raise _Refusal("INVALID_TIMESTAMP", f"{field} must be an ISO 8601 UTC timestamp string; got {value!r}", field)
    text = value.strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        raise _Refusal("INVALID_TIMESTAMP", f"{field} must be an ISO 8601 timestamp; got {value!r}", field) from None
    if parsed.tzinfo is None:
        raise _Refusal(
            "INVALID_TIMESTAMP",
            f"{field} must carry a UTC offset, e.g. 2026-09-14T13:00:00Z; got {value!r}",
            field,
        )
    return parsed.astimezone(timezone.utc)


def _instant_key(value: object) -> object:
    try:
        return _parse_instant(value, "timestamp")
    except _Refusal:
        return value


def _local_date(moment: datetime) -> date:
    return moment.astimezone(NY).date()


def _canon_notice(value: dict, with_status: bool = True) -> tuple:
    parts = (
        value.get("notice_id"),
        value.get("assembly_id"),
        value.get("service_address_id"),
        value.get("service_address"),
        value.get("notice_type"),
        value.get("test_report_id"),
        value.get("test_report_version"),
        value.get("due_date"),
        _instant_key(value.get("issued_at")),
    )
    if with_status:
        parts = parts + (value.get("status"),)
    return parts


def _canon_completion(value: dict, with_status: bool = True) -> tuple:
    parts = (
        value.get("repair_completion_id"),
        value.get("repair_work_order_id"),
        value.get("repair_work_order_version"),
        value.get("assembly_id"),
        _instant_key(value.get("work_completed_at")),
        value.get("part_number"),
        value.get("part_quantity"),
        value.get("part_unit"),
        value.get("repair_result"),
    )
    if with_status:
        parts = parts + (value.get("status"),)
    return parts


# --------------------------------------------------------------------------------------
# Models
# --------------------------------------------------------------------------------------
class ServiceAddress(BaseModel):
    """Stable reference row for a commercial premises."""

    service_address_id: str = Field(default="", description="Shared city service-address key, e.g. SA-4001.")
    street: str = Field(default="", description="Street line of the premises.")
    city: str = Field(default="", description="City name.")
    state: str = Field(default="", description="Two-letter state code.")
    postal_code: str = Field(default="", description="Postal code.")
    formatted: str = Field(default="", description="Local display label for the address.")


class BackflowAssembly(BaseModel):
    """Local read-only copy of the city-owned backflow assembly registry row."""

    assembly_id: str = Field(default="", description="Shared city assembly key, e.g. BF-1042.")
    service_address_id: str = Field(default="", description="Service address where the assembly is registered.")
    assembly_type: Literal["RPZ", "DCVA", "DCDA", "PVB"] = Field(
        default="RPZ", description="Nominal assembly type: RPZ, DCVA, DCDA or PVB."
    )
    assembly_size_in: float = Field(default=0.0, ge=0, description="Nominal assembly size in inches, decimal.")


class Contractor(BaseModel):
    """Local reference of plumbing contractors eligible for repair work orders."""

    contractor_id: str = Field(default="", description="Local recipient key, e.g. SUM-01.")
    name: str = Field(default="", description="Contractor legal name.")
    trade: Literal["PLUMBING"] = Field(default="PLUMBING", description="Trade category.")
    license_status: Literal["LICENSED", "UNLICENSED"] = Field(
        default="LICENSED", description="Local license verification result; LICENSED may receive work orders."
    )


class ComplianceNotice(BaseModel):
    """Verbatim city-issued compliance notice version received from BrookhavenWaterCC."""

    notice_id: str = Field(default="", description="City notice business key.")
    notice_version: int = Field(default=1, ge=1, description="Sequential notice version starting at 1.")
    assembly_id: str = Field(default="", description="City assembly key cited by the notice.")
    service_address_id: str = Field(default="", description="City service-address key cited by the notice.")
    service_address: str = Field(default="", description="City address string, preserved verbatim.")
    notice_type: Literal["TEST_OVERDUE", "TEST_FAILED", "REPAIR_REQUIRED"] = Field(
        default="TEST_FAILED", description="Closed set: TEST_OVERDUE, TEST_FAILED or REPAIR_REQUIRED."
    )
    test_report_id: Optional[str] = Field(default=None, description="Cited test report key; only for TEST_FAILED.")
    test_report_version: Optional[int] = Field(default=None, description="Cited test report version; only for TEST_FAILED.")
    due_date: str = Field(default="", description="YYYY-MM-DD due date in America/New_York.")
    issued_at: str = Field(default="", description="ISO 8601 UTC city issue time.")
    status: Literal["ISSUED", "SUPERSEDED", "VOID"] = Field(
        default="ISSUED", description="ISSUED, SUPERSEDED (history) or VOID (retirement)."
    )
    replaces_version: Optional[int] = Field(default=None, description="Local audit: prior version replaced or retired.")


class RepairWorkOrder(BaseModel):
    """Versioned repair authorization exported to Summit Plumbing."""

    repair_work_order_id: str = Field(default="", description="Business key, e.g. RW-2026-0071.")
    repair_work_order_version: int = Field(default=1, ge=1, description="Sequential version starting at 1.")
    notice_id: str = Field(default="", description="Compliance notice business key authorizing the repair.")
    notice_version: int = Field(default=1, ge=1, description="Exact cited notice version.")
    assembly_id: str = Field(default="", description="Assembly key derived from the cited notice.")
    service_address_id: str = Field(default="", description="Service-address key derived from the cited notice.")
    repair_scope: Literal["REPLACE_RELIEF_VALVE", "REPLACE_CHECK_VALVE", "REPLACE_ASSEMBLY"] = Field(
        default="REPLACE_RELIEF_VALVE", description="Repair scope sent to the plumber."
    )
    requested_by_date: str = Field(default="", description="YYYY-MM-DD requested completion date in America/New_York.")
    status: Literal["ISSUED", "SUPERSEDED", "VOID"] = Field(
        default="ISSUED", description="ISSUED, SUPERSEDED (history) or VOID (retirement)."
    )
    exported_at: str = Field(default="", description="ISO 8601 UTC local send time of this version.")
    replaces_version: Optional[int] = Field(default=None, description="Local audit: prior version replaced or retired.")


class RepairCompletion(BaseModel):
    """Verbatim repair completion received from Summit Plumbing."""

    repair_completion_id: str = Field(default="", description="Summit business key, e.g. RC-2026-0071.")
    repair_completion_version: int = Field(default=1, ge=1, description="Sequential version starting at 1.")
    repair_work_order_id: str = Field(default="", description="Cited repair work-order business key.")
    repair_work_order_version: int = Field(default=1, ge=1, description="Exact cited repair work-order version.")
    assembly_id: str = Field(default="", description="Assembly key; must match the cited work order.")
    work_completed_at: str = Field(default="", description="ISO 8601 UTC completion instant.")
    part_number: str = Field(default="", description="Part identifier used, e.g. RV-2-RPZ.")
    part_quantity: int = Field(default=1, ge=1, description="Positive whole-each quantity.")
    part_unit: Literal["each"] = Field(default="each", description="Unit of measure; always each.")
    repair_result: Literal["REPAIRED", "REPLACED"] = Field(default="REPAIRED", description="REPAIRED or REPLACED.")
    status: Literal["COMPLETE", "SUPERSEDED", "VOID"] = Field(
        default="COMPLETE", description="COMPLETE, SUPERSEDED (history) or VOID (retirement)."
    )
    replaces_version: Optional[int] = Field(default=None, description="Local audit: prior version replaced or retired.")


class RepairEvidence(BaseModel):
    """Versioned repair evidence submitted to BrookhavenWaterCC."""

    evidence_id: str = Field(default="", description="Business key, e.g. RE-2026-0071.")
    evidence_version: int = Field(default=1, ge=1, description="Sequential version starting at 1.")
    repair_completion_id: str = Field(default="", description="Completion business key used as evidence.")
    repair_completion_version: int = Field(default=1, ge=1, description="Exact completion version used as evidence.")
    assembly_id: str = Field(default="", description="Assembly key derived from the completion chain.")
    service_address_id: str = Field(default="", description="Service-address key derived from the completion chain.")
    repair_result: Literal["REPAIRED", "REPLACED"] = Field(default="REPAIRED", description="Must equal the completion result.")
    retest_requested: bool = Field(default=False, description="Whether a city retest is requested.")
    requested_retest_date: Optional[str] = Field(default=None, description="YYYY-MM-DD retest date, or null.")
    status: Literal["SUBMITTED", "SUPERSEDED", "VOID"] = Field(
        default="SUBMITTED", description="SUBMITTED, SUPERSEDED (history) or VOID (retirement)."
    )
    notice_id: str = Field(default="", description="Local audit only: notice key derived through the chain.")
    notice_version: int = Field(default=1, ge=1, description="Local audit only: derived notice version.")
    repair_work_order_id: str = Field(default="", description="Local audit only: work-order key derived through the chain.")
    repair_work_order_version: int = Field(default=1, ge=1, description="Local audit only: derived work-order version.")
    replaces_version: Optional[int] = Field(default=None, description="Local audit: prior version replaced or retired.")


class RepairWorkOrderDraft(BaseModel):
    """Local unsent work-order draft pinned to an exact notice version."""

    draft_id: str = Field(default="", description="Local draft key, e.g. RWD-0001.")
    repair_work_order_id: Optional[str] = Field(default=None, description="Target work-order business ID, or null for a new one.")
    notice_id: str = Field(default="", description="Pinned compliance notice business key.")
    notice_version: int = Field(default=1, ge=1, description="Pinned exact notice version.")
    repair_scope: Literal["REPLACE_RELIEF_VALVE", "REPLACE_CHECK_VALVE", "REPLACE_ASSEMBLY"] = Field(
        default="REPLACE_RELIEF_VALVE", description="Planned repair scope."
    )
    requested_by_date: str = Field(default="", description="YYYY-MM-DD requested completion date in America/New_York.")
    contractor_id: str = Field(default="", description="Licensed plumber recipient key.")


class RepairEvidenceDraft(BaseModel):
    """Local unsent evidence draft pinned to an exact completion version."""

    draft_id: str = Field(default="", description="Local draft key, e.g. RED-0001.")
    evidence_id: Optional[str] = Field(default=None, description="Target evidence business ID, or null for new evidence.")
    repair_completion_id: str = Field(default="", description="Selected completion business key.")
    repair_completion_version: int = Field(default=1, ge=1, description="Selected exact completion version.")
    retest_requested: bool = Field(default=False, description="Whether a city retest is requested.")
    requested_retest_date: Optional[str] = Field(default=None, description="YYYY-MM-DD retest date, or null.")


# --------------------------------------------------------------------------------------
# Seed factories (shared reference records only)
# --------------------------------------------------------------------------------------
def _seed_service_addresses() -> Dict[str, ServiceAddress]:
    row = ServiceAddress(
        service_address_id="SA-4001",
        street="400 Market Street",
        city="Brookhaven",
        state="OH",
        postal_code="44122",
        formatted="400 Market Street, Brookhaven, OH 44122",
    )
    return {row.service_address_id: row}


def _seed_assemblies() -> Dict[str, BackflowAssembly]:
    row = BackflowAssembly(
        assembly_id="BF-1042",
        service_address_id="SA-4001",
        assembly_type="RPZ",
        assembly_size_in=2.0,
    )
    return {row.assembly_id: row}


def _seed_contractors() -> Dict[str, Contractor]:
    row = Contractor(contractor_id="SUM-01", name="Summit Plumbing", trade="PLUMBING", license_status="LICENSED")
    return {row.contractor_id: row}


class MainModel(BaseModel):
    """Complete MarketStreetProperties state."""

    current_time: str = Field(default=INITIAL_TIME, description="Current simulation instant, ISO 8601 UTC.")
    service_addresses: Dict[str, ServiceAddress] = Field(
        default_factory=_seed_service_addresses, description="Reference service addresses keyed by service_address_id."
    )
    assemblies: Dict[str, BackflowAssembly] = Field(
        default_factory=_seed_assemblies, description="Reference assemblies keyed by assembly_id."
    )
    contractors: Dict[str, Contractor] = Field(
        default_factory=_seed_contractors, description="Eligible plumbing contractors keyed by contractor_id."
    )
    compliance_notices: Dict[str, ComplianceNotice] = Field(
        default_factory=dict, description="Received notice versions keyed by notice_id#version."
    )
    repair_work_orders: Dict[str, RepairWorkOrder] = Field(
        default_factory=dict, description="Exported work-order versions keyed by repair_work_order_id#version."
    )
    repair_completions: Dict[str, RepairCompletion] = Field(
        default_factory=dict, description="Received completion versions keyed by repair_completion_id#version."
    )
    repair_evidence: Dict[str, RepairEvidence] = Field(
        default_factory=dict, description="Exported evidence versions keyed by evidence_id#version."
    )
    repair_work_order_drafts: Dict[str, RepairWorkOrderDraft] = Field(
        default_factory=dict, description="Local unsent work-order drafts keyed by draft_id."
    )
    repair_evidence_drafts: Dict[str, RepairEvidenceDraft] = Field(
        default_factory=dict, description="Local unsent evidence drafts keyed by draft_id."
    )
    work_order_seq: int = Field(default=70, ge=0, description="Last issued repair work-order number; next is RW-2026-0071.")
    evidence_seq: int = Field(default=70, ge=0, description="Last issued repair evidence number; next is RE-2026-0071.")
    work_order_draft_seq: int = Field(default=0, ge=0, description="Last issued work-order draft number.")
    evidence_draft_seq: int = Field(default=0, ge=0, description="Last issued evidence draft number.")


# --------------------------------------------------------------------------------------
# Authoring policy
# --------------------------------------------------------------------------------------
AUTHORING_POLICY = {
    "seed": ["/service_addresses", "/assemblies", "/contractors", "/compliance_notices", "/repair_completions"],
    "advance": ["/compliance_notices", "/repair_completions"],
    "protected": ["/current_time"],
    "collections": {
        "/service_addresses": {"key": "service_address_id"},
        "/assemblies": {"key": "assembly_id"},
        "/contractors": {"key": "contractor_id"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for authored state: reference links and version chains only."""
    addresses = after.get("service_addresses") or {}
    assemblies = after.get("assemblies") or {}
    notices = after.get("compliance_notices") or {}
    work_orders = after.get("repair_work_orders") or {}
    completions = after.get("repair_completions") or {}
    evidence = after.get("repair_evidence") or {}

    notice_index = {(n["notice_id"], n["notice_version"]): n for n in notices.values()}
    for notice in notices.values():
        assembly = assemblies.get(notice["assembly_id"])
        if assembly is None:
            raise ValueError(
                f"compliance notice {notice['notice_id']} v{notice['notice_version']} cites assembly "
                f"{notice['assembly_id']}, which is not in /assemblies; author that reference row or cite an existing assembly"
            )
        if assembly["service_address_id"] != notice["service_address_id"]:
            raise ValueError(
                f"compliance notice {notice['notice_id']} v{notice['notice_version']} pairs assembly "
                f"{notice['assembly_id']} (registered at {assembly['service_address_id']}) with service_address_id "
                f"{notice['service_address_id']}; use {assembly['service_address_id']}"
            )
        if notice["service_address_id"] not in addresses:
            raise ValueError(
                f"compliance notice {notice['notice_id']} v{notice['notice_version']} cites service_address_id "
                f"{notice['service_address_id']}, which is not in /service_addresses"
            )

    work_order_index = {}
    for work_order in work_orders.values():
        key = (work_order["repair_work_order_id"], work_order["repair_work_order_version"])
        work_order_index[key] = work_order
        if (work_order["notice_id"], work_order["notice_version"]) not in notice_index:
            raise ValueError(
                f"repair work order {work_order['repair_work_order_id']} v{work_order['repair_work_order_version']} "
                f"cites notice {work_order['notice_id']} v{work_order['notice_version']}, which does not exist"
            )
        if work_order["assembly_id"] not in assemblies:
            raise ValueError(
                f"repair work order {work_order['repair_work_order_id']} v{work_order['repair_work_order_version']} "
                f"cites assembly {work_order['assembly_id']}, which is not in /assemblies"
            )

    completion_index = {}
    for completion in completions.values():
        key = (completion["repair_completion_id"], completion["repair_completion_version"])
        completion_index[key] = completion
        if (completion["repair_work_order_id"], completion["repair_work_order_version"]) not in work_order_index:
            raise ValueError(
                f"repair completion {completion['repair_completion_id']} v{completion['repair_completion_version']} "
                f"cites repair work order {completion['repair_work_order_id']} "
                f"v{completion['repair_work_order_version']}, which does not exist"
            )

    for item in evidence.values():
        if (item["repair_completion_id"], item["repair_completion_version"]) not in completion_index:
            raise ValueError(
                f"repair evidence {item['evidence_id']} v{item['evidence_version']} cites repair completion "
                f"{item['repair_completion_id']} v{item['repair_completion_version']}, which does not exist"
            )


# --------------------------------------------------------------------------------------
# Environment
# --------------------------------------------------------------------------------------
class MarketStreetProperties:
    """Facilities-compliance desk for MarketStreetProperties in Brookhaven, Ohio."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # ---------------------------------------------------------------- infrastructure
    def _commit(self, cfg: MainModel) -> None:
        self.config = MainModel.model_validate(cfg.model_dump())

    def _now(self) -> datetime:
        return _parse_instant(self.config.current_time, "current_time")

    @staticmethod
    def _versions(cfg: MainModel, collection: str, id_field: str, version_field: str, biz_id: str) -> List:
        rows = [r for r in getattr(cfg, collection).values() if getattr(r, id_field) == biz_id]
        rows.sort(key=lambda r: getattr(r, version_field))
        return rows

    @staticmethod
    def _current(rows: List):
        for row in reversed(rows):
            if row.status == "VOID":
                return None
            if row.status == "SUPERSEDED":
                continue
            return row
        return None

    @staticmethod
    def _at(rows: List, version_field: str, version: int):
        for row in rows:
            if getattr(row, version_field) == version:
                return row
        return None

    @staticmethod
    def _next_seq_id(cfg: MainModel, seq_field: str, prefix: str, taken) -> str:
        number = getattr(cfg, seq_field)
        while True:
            number += 1
            candidate = f"{prefix}{number:04d}"
            if candidate not in taken:
                break
        setattr(cfg, seq_field, number)
        return candidate

    @staticmethod
    def _next_draft_id(cfg: MainModel, collection: str, seq_field: str, prefix: str) -> str:
        number = getattr(cfg, seq_field)
        existing = set(getattr(cfg, collection).keys())
        while True:
            number += 1
            candidate = f"{prefix}-{number:04d}"
            if candidate not in existing:
                break
        setattr(cfg, seq_field, number)
        return candidate

    # ---------------------------------------------------------------- serializers
    @staticmethod
    def _notice_row(rec: ComplianceNotice, is_current: bool) -> dict:
        return {
            "notice_id": rec.notice_id,
            "notice_version": rec.notice_version,
            "assembly_id": rec.assembly_id,
            "service_address_id": rec.service_address_id,
            "service_address": rec.service_address,
            "notice_type": rec.notice_type,
            "test_report_id": rec.test_report_id,
            "test_report_version": rec.test_report_version,
            "due_date": rec.due_date,
            "issued_at": rec.issued_at,
            "status": rec.status,
            "replaces_version": rec.replaces_version,
            "is_current": is_current,
        }

    @staticmethod
    def _wo_wire(rec: RepairWorkOrder) -> dict:
        return {
            "repair_work_order_id": rec.repair_work_order_id,
            "repair_work_order_version": rec.repair_work_order_version,
            "notice_id": rec.notice_id,
            "notice_version": rec.notice_version,
            "assembly_id": rec.assembly_id,
            "service_address_id": rec.service_address_id,
            "repair_scope": rec.repair_scope,
            "requested_by_date": rec.requested_by_date,
            "status": rec.status,
        }

    @staticmethod
    def _completion_wire(rec: RepairCompletion) -> dict:
        return {
            "repair_completion_id": rec.repair_completion_id,
            "repair_completion_version": rec.repair_completion_version,
            "repair_work_order_id": rec.repair_work_order_id,
            "repair_work_order_version": rec.repair_work_order_version,
            "assembly_id": rec.assembly_id,
            "work_completed_at": rec.work_completed_at,
            "part_number": rec.part_number,
            "part_quantity": rec.part_quantity,
            "part_unit": rec.part_unit,
            "repair_result": rec.repair_result,
            "status": rec.status,
        }

    @staticmethod
    def _evidence_wire(rec: RepairEvidence) -> dict:
        return {
            "evidence_id": rec.evidence_id,
            "evidence_version": rec.evidence_version,
            "repair_completion_id": rec.repair_completion_id,
            "repair_completion_version": rec.repair_completion_version,
            "assembly_id": rec.assembly_id,
            "service_address_id": rec.service_address_id,
            "repair_result": rec.repair_result,
            "retest_requested": rec.retest_requested,
            "requested_retest_date": rec.requested_retest_date,
            "status": rec.status,
        }

    # ---------------------------------------------------------------- work-order helpers
    def _validate_work_order_inputs(
        self,
        cfg: MainModel,
        notice_id: str,
        notice_version: int,
        repair_scope: str,
        requested_by_date: str,
        contractor_id: str,
    ) -> ComplianceNotice:
        _need_str(notice_id, "notice_id")
        _need_int(notice_version, "notice_version", 1)
        if repair_scope not in REPAIR_SCOPES:
            raise _Refusal(
                "INVALID_REPAIR_SCOPE",
                "repair_scope must be REPLACE_RELIEF_VALVE, REPLACE_CHECK_VALVE or REPLACE_ASSEMBLY",
                "repair_scope",
            )
        requested = _parse_date(requested_by_date, "requested_by_date")
        _need_str(contractor_id, "contractor_id")
        contractor = cfg.contractors.get(contractor_id)
        if contractor is None:
            raise _Refusal(
                "UNKNOWN_CONTRACTOR",
                f"contractor_id {contractor_id} is not in the local contractor reference; call list_contractors",
                "contractor_id",
            )
        if contractor.license_status != "LICENSED":
            raise _Refusal(
                "CONTRACTOR_NOT_LICENSED",
                f"contractor {contractor_id} license_status is {contractor.license_status}; only LICENSED contractors may receive work orders",
                "contractor_id",
            )
        rows = self._versions(cfg, "compliance_notices", "notice_id", "notice_version", notice_id)
        notice = self._at(rows, "notice_version", notice_version)
        if notice is None:
            raise _Refusal(
                "NOTICE_NOT_FOUND",
                f"notice {notice_id} version {notice_version} has not been imported",
                "notice_version",
            )
        current = self._current(rows)
        if current is None or current.notice_version != notice_version or notice.status != "ISSUED":
            current_text = "none (retired)" if current is None else f"version {current.notice_version}"
            raise _Refusal(
                "NOTICE_VERSION_NOT_CURRENT",
                f"notice {notice_id} version {notice_version} is not the current ISSUED version (current: {current_text})",
                "notice_version",
            )
        if notice.notice_type not in REPAIR_BASIS_TYPES:
            raise _Refusal(
                "NO_REPAIR_BASIS",
                f"notice {notice_id} is {notice.notice_type}; only TEST_FAILED or REPAIR_REQUIRED notices support a repair work order",
                "notice_id",
            )
        due = _parse_date(notice.due_date, "due_date")
        if requested > due:
            raise _Refusal(
                "REQUESTED_BY_AFTER_DUE_DATE",
                f"requested_by_date {requested_by_date} is after the notice due_date {notice.due_date}",
                "requested_by_date",
            )
        return notice

    def _wo_draft_status(self, cfg: MainModel, draft: RepairWorkOrderDraft):
        context = {
            "assembly_id": None,
            "assembly_type": None,
            "assembly_size_in": None,
            "service_address_id": None,
            "service_address": None,
        }
        rows = self._versions(cfg, "compliance_notices", "notice_id", "notice_version", draft.notice_id)
        notice = self._at(rows, "notice_version", draft.notice_version)
        if notice is not None:
            assembly = cfg.assemblies.get(notice.assembly_id)
            context.update(
                {
                    "assembly_id": notice.assembly_id,
                    "assembly_type": assembly.assembly_type if assembly is not None else None,
                    "assembly_size_in": assembly.assembly_size_in if assembly is not None else None,
                    "service_address_id": notice.service_address_id,
                    "service_address": notice.service_address,
                }
            )
        elif draft.repair_work_order_id is not None:
            wo_rows = self._versions(
                cfg, "repair_work_orders", "repair_work_order_id", "repair_work_order_version", draft.repair_work_order_id
            )
            work_order = self._current(wo_rows)
            if work_order is not None:
                assembly = cfg.assemblies.get(work_order.assembly_id)
                context.update(
                    {
                        "assembly_id": work_order.assembly_id,
                        "assembly_type": assembly.assembly_type if assembly is not None else None,
                        "assembly_size_in": assembly.assembly_size_in if assembly is not None else None,
                        "service_address_id": work_order.service_address_id,
                        "service_address": None,
                    }
                )

        if draft.repair_work_order_id is not None:
            wo_rows = self._versions(
                cfg, "repair_work_orders", "repair_work_order_id", "repair_work_order_version", draft.repair_work_order_id
            )
            if wo_rows and self._current(wo_rows) is None:
                return context, True, "WORK_ORDER_RETIRED"
        if notice is None:
            return context, True, "NOTICE_NOT_FOUND"
        current = self._current(rows)
        if current is None or current.notice_version != notice.notice_version or notice.status != "ISSUED":
            return context, True, "NOTICE_VERSION_NOT_CURRENT"
        if notice.notice_type not in REPAIR_BASIS_TYPES:
            return context, True, "NO_REPAIR_BASIS"
        try:
            requested = _parse_date(draft.requested_by_date, "requested_by_date")
            due = _parse_date(notice.due_date, "due_date")
        except _Refusal:
            return context, True, "REQUESTED_BY_AFTER_DUE_DATE"
        if requested > due:
            return context, True, "REQUESTED_BY_AFTER_DUE_DATE"
        contractor = cfg.contractors.get(draft.contractor_id)
        if contractor is None:
            return context, True, "CONTRACTOR_NOT_FOUND"
        if contractor.license_status != "LICENSED":
            return context, True, "CONTRACTOR_NOT_LICENSED"
        return context, False, None

    def _wo_draft_row(self, cfg: MainModel, draft: RepairWorkOrderDraft) -> dict:
        context, is_stale, reason = self._wo_draft_status(cfg, draft)
        return {
            "draft_id": draft.draft_id,
            "repair_work_order_id": draft.repair_work_order_id,
            "notice_id": draft.notice_id,
            "notice_version": draft.notice_version,
            "repair_scope": draft.repair_scope,
            "requested_by_date": draft.requested_by_date,
            "contractor_id": draft.contractor_id,
            "assembly_id": context["assembly_id"],
            "assembly_type": context["assembly_type"],
            "assembly_size_in": context["assembly_size_in"],
            "service_address_id": context["service_address_id"],
            "service_address": context["service_address"],
            "is_stale": is_stale,
            "stale_reason": reason,
        }

    def _wo_matches(self, rec: RepairWorkOrder, notice: ComplianceNotice, scope: str, requested_by_date: str) -> bool:
        return (
            rec.notice_id == notice.notice_id
            and rec.notice_version == notice.notice_version
            and rec.assembly_id == notice.assembly_id
            and rec.service_address_id == notice.service_address_id
            and rec.repair_scope == scope
            and rec.requested_by_date == requested_by_date
        )

    def _wo_stale_reason(self, cfg: MainModel, rec: RepairWorkOrder):
        rows = self._versions(cfg, "repair_work_orders", "repair_work_order_id", "repair_work_order_version", rec.repair_work_order_id)
        if rows and rows[-1].status == "VOID":
            return "WORK_ORDER_RETIRED"
        notice_rows = self._versions(cfg, "compliance_notices", "notice_id", "notice_version", rec.notice_id)
        notice = self._current(notice_rows)
        if notice is None or notice.notice_version != rec.notice_version or notice.status != "ISSUED":
            return "NOTICE_VERSION_NOT_CURRENT"
        return None

    def _wo_row(self, cfg: MainModel, rec: RepairWorkOrder) -> dict:
        rows = self._versions(cfg, "repair_work_orders", "repair_work_order_id", "repair_work_order_version", rec.repair_work_order_id)
        current = self._current(rows)
        stale = self._wo_stale_reason(cfg, rec)
        row = self._wo_wire(rec)
        row["exported_at"] = rec.exported_at
        row["replaces_version"] = rec.replaces_version
        row["is_current"] = (
            current is not None and current.repair_work_order_version == rec.repair_work_order_version and stale is None
        )
        row["stale_reason"] = stale
        return row

    def _validate_completion_against_work_order(
        self,
        cfg: MainModel,
        repair_work_order_id: str,
        repair_work_order_version: int,
        assembly_id: str,
        completed: datetime,
    ) -> None:
        rows = self._versions(cfg, "repair_work_orders", "repair_work_order_id", "repair_work_order_version", repair_work_order_id)
        if not rows:
            raise _Refusal(
                "WORK_ORDER_NOT_FOUND",
                f"repair work order {repair_work_order_id} has not been exported",
                "repair_work_order_id",
            )
        current = self._current(rows)
        target = self._at(rows, "repair_work_order_version", repair_work_order_version)
        if current is None:
            raise _Refusal(
                "WORK_ORDER_RETIRED",
                f"repair work order {repair_work_order_id} is retired by a latest VOID version; a completion cannot cite it",
                "repair_work_order_version",
            )
        if target is None:
            raise _Refusal(
                "WORK_ORDER_VERSION_NOT_FOUND",
                f"repair work order {repair_work_order_id} version {repair_work_order_version} does not exist",
                "repair_work_order_version",
            )
        if current.repair_work_order_version != repair_work_order_version or target.status != "ISSUED":
            raise _Refusal(
                "WORK_ORDER_VERSION_NOT_CURRENT",
                f"repair work order {repair_work_order_id} version {repair_work_order_version} is not the current ISSUED "
                f"version {current.repair_work_order_version}",
                "repair_work_order_version",
            )
        if target.assembly_id != assembly_id:
            raise _Refusal(
                "ASSEMBLY_MISMATCH",
                f"completion assembly {assembly_id} does not match repair work order {repair_work_order_id} "
                f"v{repair_work_order_version} assembly {target.assembly_id}",
                "assembly_id",
            )
        exported = _parse_instant(target.exported_at, "exported_at")
        if completed < exported:
            raise _Refusal(
                "COMPLETION_BEFORE_AUTHORIZATION",
                f"work_completed_at is before repair work order {repair_work_order_id} v{repair_work_order_version} "
                f"was exported at {target.exported_at}",
                "work_completed_at",
            )

    # ---------------------------------------------------------------- evidence helpers
    def _evidence_chain(self, cfg: MainModel, completion_id: str, completion_version: int) -> dict:
        comp_rows = self._versions(cfg, "repair_completions", "repair_completion_id", "repair_completion_version", completion_id)
        comp = self._at(comp_rows, "repair_completion_version", completion_version)
        if comp is None:
            raise _Refusal(
                "COMPLETION_NOT_FOUND",
                f"repair completion {completion_id} version {completion_version} has not been imported",
                "repair_completion_version",
            )
        current_comp = self._current(comp_rows)
        if current_comp is None:
            raise _Refusal(
                "COMPLETION_RETIRED",
                f"repair completion {completion_id} is retired by a latest VOID version",
                "repair_completion_version",
            )
        if current_comp.repair_completion_version != completion_version or comp.status != "COMPLETE":
            raise _Refusal(
                "COMPLETION_NOT_CURRENT",
                f"repair completion {completion_id} version {completion_version} is not the current COMPLETE version "
                f"{current_comp.repair_completion_version}",
                "repair_completion_version",
            )
        wo_rows = self._versions(
            cfg, "repair_work_orders", "repair_work_order_id", "repair_work_order_version", comp.repair_work_order_id
        )
        work_order = self._at(wo_rows, "repair_work_order_version", comp.repair_work_order_version)
        if work_order is None:
            raise _Refusal(
                "WORK_ORDER_NOT_FOUND",
                f"repair work order {comp.repair_work_order_id} version {comp.repair_work_order_version} does not exist",
                "repair_work_order_id",
            )
        current_wo = self._current(wo_rows)
        if current_wo is None:
            raise _Refusal(
                "WORK_ORDER_RETIRED",
                f"repair work order {work_order.repair_work_order_id} is retired by a latest VOID version",
                "repair_work_order_id",
            )
        if current_wo.repair_work_order_version != work_order.repair_work_order_version or work_order.status != "ISSUED":
            raise _Refusal(
                "WORK_ORDER_NOT_CURRENT",
                f"repair work order {work_order.repair_work_order_id} version {work_order.repair_work_order_version} is not "
                f"the current ISSUED version {current_wo.repair_work_order_version}",
                "repair_work_order_id",
            )
        if work_order.assembly_id != comp.assembly_id:
            raise _Refusal(
                "ASSEMBLY_MISMATCH",
                f"completion assembly {comp.assembly_id} does not match repair work order {work_order.repair_work_order_id} "
                f"v{work_order.repair_work_order_version} assembly {work_order.assembly_id}",
                "assembly_id",
            )
        notice_rows = self._versions(cfg, "compliance_notices", "notice_id", "notice_version", work_order.notice_id)
        notice = self._at(notice_rows, "notice_version", work_order.notice_version)
        if notice is None:
            raise _Refusal(
                "NOTICE_NOT_FOUND",
                f"notice {work_order.notice_id} version {work_order.notice_version} has not been imported",
                "notice_id",
            )
        current_notice = self._current(notice_rows)
        if current_notice is None:
            raise _Refusal("NOTICE_RETIRED", f"notice {notice.notice_id} is retired by a latest VOID version", "notice_id")
        if current_notice.notice_version != work_order.notice_version or notice.status != "ISSUED":
            raise _Refusal(
                "NOTICE_NOT_CURRENT",
                f"notice {notice.notice_id} version {work_order.notice_version} is not the current ISSUED version "
                f"{current_notice.notice_version}",
                "notice_id",
            )
        if notice.assembly_id != work_order.assembly_id:
            raise _Refusal(
                "ASSEMBLY_MISMATCH",
                f"repair work order {work_order.repair_work_order_id} v{work_order.repair_work_order_version} assembly "
                f"{work_order.assembly_id} does not match notice {notice.notice_id} v{notice.notice_version} assembly "
                f"{notice.assembly_id}",
                "assembly_id",
            )
        if notice.service_address_id != work_order.service_address_id:
            raise _Refusal(
                "SERVICE_ADDRESS_MISMATCH",
                f"repair work order {work_order.repair_work_order_id} v{work_order.repair_work_order_version} address "
                f"{work_order.service_address_id} does not match notice {notice.notice_id} v{notice.notice_version} "
                f"address {notice.service_address_id}",
                "service_address_id",
            )
        return {"completion": comp, "work_order": work_order, "notice": notice}

    def _validate_retest(self, completion: RepairCompletion, retest_requested: bool, requested_retest_date: Optional[str]) -> None:
        _need_bool(retest_requested, "retest_requested")
        if retest_requested:
            if requested_retest_date is None:
                raise _Refusal(
                    "RETEST_DATE_REQUIRED",
                    "requested_retest_date is required when retest_requested is true",
                    "requested_retest_date",
                )
            retest = _parse_date(requested_retest_date, "requested_retest_date")
            completed = _local_date(_parse_instant(completion.work_completed_at, "work_completed_at"))
            if retest < completed:
                raise _Refusal(
                    "RETEST_DATE_TOO_EARLY",
                    f"requested_retest_date {requested_retest_date} is earlier than the completion date "
                    f"{completed.isoformat()} in America/New_York",
                    "requested_retest_date",
                )
        elif requested_retest_date is not None:
            raise _Refusal(
                "RETEST_DATE_NOT_APPLICABLE",
                "requested_retest_date must be null when retest_requested is false",
                "requested_retest_date",
            )

    def _evidence_context(self, cfg: MainModel, completion_id: str, completion_version: int) -> dict:
        context = {"assembly_id": None, "service_address_id": None, "repair_result": None}
        comp_rows = self._versions(cfg, "repair_completions", "repair_completion_id", "repair_completion_version", completion_id)
        comp = self._at(comp_rows, "repair_completion_version", completion_version)
        if comp is None:
            return context
        context["assembly_id"] = comp.assembly_id
        context["repair_result"] = comp.repair_result
        wo_rows = self._versions(
            cfg, "repair_work_orders", "repair_work_order_id", "repair_work_order_version", comp.repair_work_order_id
        )
        work_order = self._at(wo_rows, "repair_work_order_version", comp.repair_work_order_version)
        if work_order is not None:
            context["service_address_id"] = work_order.service_address_id
        return context

    def _evidence_gate_issues(self, cfg: MainModel, draft: RepairEvidenceDraft) -> List[dict]:
        issues: List[dict] = []
        if draft.evidence_id is not None:
            rows = self._versions(cfg, "repair_evidence", "evidence_id", "evidence_version", draft.evidence_id)
            current = self._current(rows)
            if not rows:
                issues.append(
                    {
                        "code": "EVIDENCE_NOT_FOUND",
                        "message": f"repair evidence {draft.evidence_id} does not exist; omit evidence_id to submit new evidence",
                        "field": "evidence_id",
                    }
                )
            elif current is None:
                issues.append(
                    {
                        "code": "EVIDENCE_RETIRED",
                        "message": f"repair evidence {draft.evidence_id} is retired by a latest VOID version",
                        "field": "evidence_id",
                    }
                )
            elif current.status != "SUBMITTED":
                issues.append(
                    {
                        "code": "EVIDENCE_NOT_CURRENT",
                        "message": f"repair evidence {draft.evidence_id} current version {current.evidence_version} is "
                        f"{current.status}, not SUBMITTED",
                        "field": "evidence_id",
                    }
                )
        try:
            chain = self._evidence_chain(cfg, draft.repair_completion_id, draft.repair_completion_version)
        except _Refusal as exc:
            issues.append({"code": exc.code, "message": exc.message, "field": exc.field})
            return issues
        try:
            self._validate_retest(chain["completion"], draft.retest_requested, draft.requested_retest_date)
        except _Refusal as exc:
            issues.append({"code": exc.code, "message": exc.message, "field": exc.field})
        return issues

    def _evidence_draft_row(self, cfg: MainModel, draft: RepairEvidenceDraft) -> dict:
        context = self._evidence_context(cfg, draft.repair_completion_id, draft.repair_completion_version)
        reason = None
        try:
            chain = self._evidence_chain(cfg, draft.repair_completion_id, draft.repair_completion_version)
        except _Refusal as exc:
            reason = exc.code
        else:
            try:
                self._validate_retest(chain["completion"], draft.retest_requested, draft.requested_retest_date)
            except _Refusal as exc:
                reason = exc.code
        if reason is None and draft.evidence_id is not None:
            rows = self._versions(cfg, "repair_evidence", "evidence_id", "evidence_version", draft.evidence_id)
            if not rows:
                reason = "EVIDENCE_NOT_FOUND"
            elif self._current(rows) is None:
                reason = "EVIDENCE_RETIRED"
        return {
            "draft_id": draft.draft_id,
            "evidence_id": draft.evidence_id,
            "repair_completion_id": draft.repair_completion_id,
            "repair_completion_version": draft.repair_completion_version,
            "retest_requested": draft.retest_requested,
            "requested_retest_date": draft.requested_retest_date,
            "assembly_id": context["assembly_id"],
            "service_address_id": context["service_address_id"],
            "repair_result": context["repair_result"],
            "is_stale": reason is not None,
            "stale_reason": reason,
        }

    def _evidence_stale_reason(self, cfg: MainModel, rec: RepairEvidence):
        rows = self._versions(cfg, "repair_evidence", "evidence_id", "evidence_version", rec.evidence_id)
        if rows and rows[-1].status == "VOID":
            return "EVIDENCE_RETIRED"
        comp_rows = self._versions(cfg, "repair_completions", "repair_completion_id", "repair_completion_version", rec.repair_completion_id)
        comp = self._at(comp_rows, "repair_completion_version", rec.repair_completion_version)
        current_comp = self._current(comp_rows)
        if (
            comp is None
            or current_comp is None
            or current_comp.repair_completion_version != rec.repair_completion_version
            or comp.status != "COMPLETE"
        ):
            return "COMPLETION_NOT_CURRENT"
        if comp.assembly_id != rec.assembly_id:
            return "ASSEMBLY_MISMATCH"
        if comp.repair_result != rec.repair_result:
            return "RESULT_MISMATCH"
        wo_rows = self._versions(
            cfg, "repair_work_orders", "repair_work_order_id", "repair_work_order_version", comp.repair_work_order_id
        )
        work_order = self._at(wo_rows, "repair_work_order_version", comp.repair_work_order_version)
        current_wo = self._current(wo_rows)
        if (
            work_order is None
            or current_wo is None
            or current_wo.repair_work_order_version != work_order.repair_work_order_version
            or work_order.status != "ISSUED"
        ):
            return "WORK_ORDER_NOT_CURRENT"
        if work_order.service_address_id != rec.service_address_id:
            return "ASSEMBLY_MISMATCH"
        notice_rows = self._versions(cfg, "compliance_notices", "notice_id", "notice_version", work_order.notice_id)
        notice = self._at(notice_rows, "notice_version", work_order.notice_version)
        current_notice = self._current(notice_rows)
        if (
            notice is None
            or current_notice is None
            or current_notice.notice_version != work_order.notice_version
            or notice.status != "ISSUED"
        ):
            return "NOTICE_NOT_CURRENT"
        return None

    def _evidence_row(self, cfg: MainModel, rec: RepairEvidence) -> dict:
        rows = self._versions(cfg, "repair_evidence", "evidence_id", "evidence_version", rec.evidence_id)
        current = self._current(rows)
        stale = self._evidence_stale_reason(cfg, rec)
        row = self._evidence_wire(rec)
        row["notice_id"] = rec.notice_id
        row["notice_version"] = rec.notice_version
        row["repair_work_order_id"] = rec.repair_work_order_id
        row["repair_work_order_version"] = rec.repair_work_order_version
        row["replaces_version"] = rec.replaces_version
        row["is_current"] = (
            current is not None and current.evidence_version == rec.evidence_version and stale is None
        )
        row["stale_reason"] = stale
        return row

    # ---------------------------------------------------------------- notice tools
    @tool
    def import_compliance_notice(
        self,
        notice_id: str,
        notice_version: int,
        assembly_id: str,
        service_address_id: str,
        service_address: str,
        notice_type: Literal["TEST_OVERDUE", "TEST_FAILED", "REPAIR_REQUIRED"],
        test_report_id: Optional[str],
        test_report_version: Optional[int],
        due_date: str,
        issued_at: str,
        status: Literal["ISSUED", "VOID"],
    ) -> dict:
        """Import one city compliance-notice wire version from BrookhavenWaterCC.

        Accepts only the exact city wire, stores every value verbatim, and makes a current
        ISSUED TEST_FAILED or REPAIR_REQUIRED notice available for work-order drafting. A later
        ISSUED version supersedes the prior version, or voids it when the assembly, service
        address or issue time changes; a VOID version retires the notice.

        Args:
            notice_id: City notice business key, e.g. CN-2026-0033.
            notice_version: Sequential integer starting at 1; must be the next expected version.
            assembly_id: City assembly key; must belong to service_address_id in local reference data.
            service_address_id: City service-address key of the local reference pair.
            service_address: City-formatted address string, stored verbatim.
            notice_type: TEST_OVERDUE, TEST_FAILED or REPAIR_REQUIRED.
            test_report_id: Test report key for TEST_FAILED; null for other notice types.
            test_report_version: Positive report version for TEST_FAILED; null for other notice types.
            due_date: YYYY-MM-DD due date in America/New_York.
            issued_at: ISO 8601 UTC issue instant, not later than the current time.
            status: ISSUED for a new notice version, or VOID to retire the current version.

        Returns:
            The stored notice wire object with all eleven city fields; a refusal returns an error object carrying code, message and field.
        """
        try:
            _need_str(notice_id, "notice_id")
            _need_int(notice_version, "notice_version", 1)
            _need_str(assembly_id, "assembly_id")
            _need_str(service_address_id, "service_address_id")
            _need_str(service_address, "service_address")
            if notice_type not in NOTICE_TYPES:
                raise _Refusal(
                    "INVALID_NOTICE_TYPE",
                    "notice_type must be TEST_OVERDUE, TEST_FAILED or REPAIR_REQUIRED",
                    "notice_type",
                )
            if status not in ("ISSUED", "VOID"):
                raise _Refusal(
                    "INVALID_STATUS",
                    "status must be ISSUED or VOID; SUPERSEDED is local history and is never accepted",
                    "status",
                )
            _parse_date(due_date, "due_date")
            issued = _parse_instant(issued_at, "issued_at")
            if issued > self._now():
                raise _Refusal(
                    "FUTURE_ISSUED_AT",
                    f"issued_at {issued_at} is later than the current time {self.config.current_time}",
                    "issued_at",
                )
            if notice_type == "TEST_FAILED":
                if not isinstance(test_report_id, str) or not test_report_id.strip():
                    raise _Refusal(
                        "INVALID_TEST_REPORT_CITATION",
                        "a TEST_FAILED notice must cite a non-empty test_report_id",
                        "test_report_id",
                    )
                _need_int(test_report_version, "test_report_version", 1)
            elif test_report_id is not None or test_report_version is not None:
                raise _Refusal(
                    "INVALID_TEST_REPORT_CITATION",
                    f"notice_type {notice_type} must carry null test_report_id and null test_report_version",
                    "test_report_id",
                )
            assembly = self.config.assemblies.get(assembly_id)
            if assembly is None:
                raise _Refusal(
                    "UNKNOWN_ASSEMBLY",
                    f"assembly_id {assembly_id} is not in the local assembly reference",
                    "assembly_id",
                )
            if service_address_id not in self.config.service_addresses:
                raise _Refusal(
                    "UNKNOWN_SERVICE_ADDRESS",
                    f"service_address_id {service_address_id} is not in the local service-address reference",
                    "service_address_id",
                )
            if assembly.service_address_id != service_address_id:
                raise _Refusal(
                    "ASSEMBLY_ADDRESS_MISMATCH",
                    f"assembly {assembly_id} is registered at {assembly.service_address_id}, not {service_address_id}",
                    "service_address_id",
                )

            payload = {
                "notice_id": notice_id,
                "notice_version": notice_version,
                "assembly_id": assembly_id,
                "service_address_id": service_address_id,
                "service_address": service_address,
                "notice_type": notice_type,
                "test_report_id": test_report_id,
                "test_report_version": test_report_version,
                "due_date": due_date,
                "issued_at": issued_at,
                "status": status,
            }

            cfg = self.config.model_copy(deep=True)
            rows = self._versions(cfg, "compliance_notices", "notice_id", "notice_version", notice_id)
            prior: Optional[int] = None
            current = None
            if not rows:
                if notice_version != 1:
                    raise _Refusal(
                        "MISSING_VERSION",
                        f"notice {notice_id} has no imported versions; the next accepted version is 1, not {notice_version}",
                        "notice_version",
                    )
                if status != "ISSUED":
                    raise _Refusal(
                        "INVALID_STATUS",
                        f"the first version of notice {notice_id} must be ISSUED; a VOID version can only retire an existing current version",
                        "status",
                    )
            else:
                latest = rows[-1]
                if notice_version == latest.notice_version:
                    if _canon_notice(latest.model_dump()) == _canon_notice(payload):
                        raise _Refusal(
                            "DUPLICATE_IMPORT", "Exact compliance notice version already imported", "notice_version"
                        )
                    raise _Refusal(
                        "CONFLICTING_VERSION",
                        f"notice {notice_id} version {notice_version} already exists with different values; a correction needs the next version",
                        "notice_version",
                    )
                if notice_version < latest.notice_version:
                    raise _Refusal(
                        "STALE_VERSION",
                        f"notice {notice_id} version {notice_version} is older than the latest imported version {latest.notice_version}",
                        "notice_version",
                    )
                if latest.status == "VOID":
                    raise _Refusal(
                        "RECORD_RETIRED",
                        f"notice {notice_id} was retired by VOID version {latest.notice_version}; no later version is accepted",
                        "notice_version",
                    )
                if notice_version != latest.notice_version + 1:
                    raise _Refusal(
                        "MISSING_VERSION",
                        f"notice {notice_id} version {notice_version} is not sequential; the next accepted version is {latest.notice_version + 1}",
                        "notice_version",
                    )
                prior = latest.notice_version
                current = self._current(rows)
                if status == "VOID":
                    if current is None:
                        raise _Refusal(
                            "RECORD_RETIRED",
                            f"notice {notice_id} has no current version to retire",
                            "status",
                        )
                    if _canon_notice(current.model_dump(), with_status=False) != _canon_notice(payload, with_status=False):
                        raise _Refusal(
                            "VOID_VERSION_MISMATCH",
                            f"a VOID version of notice {notice_id} must copy the current version {current.notice_version} values",
                            "status",
                        )
                    current.status = "SUPERSEDED"
                elif current is not None:
                    identity_changed = (
                        current.assembly_id != assembly_id
                        or current.service_address_id != service_address_id
                        or _instant_key(current.issued_at) != _instant_key(issued_at)
                    )
                    current.status = "VOID" if identity_changed else "SUPERSEDED"

            record = ComplianceNotice(
                notice_id=notice_id,
                notice_version=notice_version,
                assembly_id=assembly_id,
                service_address_id=service_address_id,
                service_address=service_address,
                notice_type=notice_type,
                test_report_id=test_report_id,
                test_report_version=test_report_version,
                due_date=due_date,
                issued_at=issued_at,
                status=status,
                replaces_version=prior,
            )
            cfg.compliance_notices[f"{notice_id}#{notice_version}"] = record
            self._commit(cfg)
            return payload
        except _Refusal as exc:
            return exc.payload()

    @tool
    def list_compliance_notices(
        self,
        notice_id: Optional[str] = None,
        version: Optional[int] = None,
        include_history: bool = False,
    ) -> dict:
        """List imported compliance notices, current or with full version history.

        Args:
            notice_id: Optional exact notice business key filter.
            version: Optional exact version filter; requires notice_id and returns that exact version even if history.
            include_history: When true, include SUPERSEDED and VOID versions; when false, return current ISSUED notices unless an exact version is supplied.

        Returns:
            Object with a notices array sorted by notice_id then notice_version; each row carries all received wire values plus replaces_version and is_current. No match yields an empty array.
        """
        try:
            _need_bool(include_history, "include_history")
            if version is not None:
                _need_int(version, "version", 1)
                if notice_id is None:
                    raise _Refusal("VERSION_REQUIRES_ID", "version requires notice_id", "notice_id")
            if notice_id is not None:
                _need_str(notice_id, "notice_id")
            cfg = self.config
            selected: List[tuple] = []
            if version is not None:
                rows = self._versions(cfg, "compliance_notices", "notice_id", "notice_version", notice_id)
                record = self._at(rows, "notice_version", version)
                if record is not None:
                    selected.append((record, rows))
            elif notice_id is not None:
                rows = self._versions(cfg, "compliance_notices", "notice_id", "notice_version", notice_id)
                if include_history:
                    selected.extend((row, rows) for row in rows)
                else:
                    current = self._current(rows)
                    if current is not None and current.status == "ISSUED":
                        selected.append((current, rows))
            else:
                ids = sorted({row.notice_id for row in cfg.compliance_notices.values()})
                for identifier in ids:
                    rows = self._versions(cfg, "compliance_notices", "notice_id", "notice_version", identifier)
                    if include_history:
                        selected.extend((row, rows) for row in rows)
                    else:
                        current = self._current(rows)
                        if current is not None and current.status == "ISSUED":
                            selected.append((current, rows))
            notices = [self._notice_row(record, self._current(rows) is record) for record, rows in selected]
            notices.sort(key=lambda row: (row["notice_id"], row["notice_version"]))
            return {"notices": notices}
        except _Refusal as exc:
            return exc.payload()

    # ---------------------------------------------------------------- work-order draft tools
    @tool
    def create_repair_work_order_draft(
        self,
        notice_id: str,
        notice_version: int,
        repair_scope: Literal["REPLACE_RELIEF_VALVE", "REPLACE_CHECK_VALVE", "REPLACE_ASSEMBLY"],
        requested_by_date: str,
        contractor_id: str,
        repair_work_order_id: Optional[str] = None,
    ) -> dict:
        """Create a local unsent repair-work-order draft pinned to a current imported notice.

        The notice must be the current ISSUED version of type TEST_FAILED or REPAIR_REQUIRED,
        requested_by_date must be on or before that notice due_date, and contractor_id must be
        LICENSED. Nothing is sent to the plumber until export_repair_work_order runs.

        Args:
            notice_id: Imported current notice business key.
            notice_version: Exact current notice version to pin.
            repair_scope: REPLACE_RELIEF_VALVE, REPLACE_CHECK_VALVE or REPLACE_ASSEMBLY.
            requested_by_date: YYYY-MM-DD requested date in America/New_York, not after the notice due_date.
            contractor_id: Licensed plumber recipient key from list_contractors, e.g. SUM-01.
            repair_work_order_id: Optional existing work-order business ID to correct; omit for a new work order.

        Returns:
            The stored draft with draft_id for later export, plus derived assembly_id, assembly_type, assembly_size_in, service_address_id, service_address, is_stale and stale_reason.
        """
        try:
            cfg = self.config.model_copy(deep=True)
            if repair_work_order_id is not None:
                _need_str(repair_work_order_id, "repair_work_order_id")
                rows = self._versions(
                    cfg, "repair_work_orders", "repair_work_order_id", "repair_work_order_version", repair_work_order_id
                )
                if not rows:
                    raise _Refusal(
                        "WORK_ORDER_NOT_FOUND",
                        f"repair work order {repair_work_order_id} does not exist; omit repair_work_order_id for a new work order",
                        "repair_work_order_id",
                    )
                if self._current(rows) is None:
                    raise _Refusal(
                        "WORK_ORDER_RETIRED",
                        f"repair work order {repair_work_order_id} is retired by a latest VOID version",
                        "repair_work_order_id",
                    )
            self._validate_work_order_inputs(cfg, notice_id, notice_version, repair_scope, requested_by_date, contractor_id)
            draft_id = self._next_draft_id(cfg, "repair_work_order_drafts", "work_order_draft_seq", "RWD")
            cfg.repair_work_order_drafts[draft_id] = RepairWorkOrderDraft(
                draft_id=draft_id,
                repair_work_order_id=repair_work_order_id,
                notice_id=notice_id,
                notice_version=notice_version,
                repair_scope=repair_scope,
                requested_by_date=requested_by_date,
                contractor_id=contractor_id,
            )
            self._commit(cfg)
            return self._wo_draft_row(self.config, self.config.repair_work_order_drafts[draft_id])
        except _Refusal as exc:
            return exc.payload()

    @tool
    def update_repair_work_order_draft(
        self,
        draft_id: str,
        notice_id: str,
        notice_version: int,
        repair_scope: Literal["REPLACE_RELIEF_VALVE", "REPLACE_CHECK_VALVE", "REPLACE_ASSEMBLY"],
        requested_by_date: str,
        contractor_id: str,
    ) -> dict:
        """Replace every value on an existing local work-order draft without sending anything.

        The draft is revalidated exactly like a new draft: current ISSUED TEST_FAILED or
        REPAIR_REQUIRED notice, requested_by_date on or before the notice due_date and a LICENSED
        contractor. Use this after a prior export to prepare a corrected version.

        Args:
            draft_id: Local draft key returned by create_repair_work_order_draft.
            notice_id: Imported current notice business key.
            notice_version: Exact current notice version to pin.
            repair_scope: REPLACE_RELIEF_VALVE, REPLACE_CHECK_VALVE or REPLACE_ASSEMBLY.
            requested_by_date: YYYY-MM-DD requested date in America/New_York, not after the notice due_date.
            contractor_id: Licensed plumber recipient key from list_contractors.

        Returns:
            The updated draft with derived assembly and address context, is_stale and stale_reason; a refusal returns an error object and leaves state unchanged.
        """
        try:
            cfg = self.config.model_copy(deep=True)
            key = _need_str(draft_id, "draft_id")
            draft = cfg.repair_work_order_drafts.get(key)
            if draft is None:
                raise _Refusal("DRAFT_NOT_FOUND", "Repair work-order draft does not exist", "draft_id")
            if draft.repair_work_order_id is not None:
                rows = self._versions(
                    cfg, "repair_work_orders", "repair_work_order_id", "repair_work_order_version", draft.repair_work_order_id
                )
                if not rows:
                    raise _Refusal(
                        "WORK_ORDER_NOT_FOUND",
                        f"repair work order {draft.repair_work_order_id} does not exist",
                        "draft_id",
                    )
                if self._current(rows) is None:
                    raise _Refusal(
                        "WORK_ORDER_RETIRED",
                        f"repair work order {draft.repair_work_order_id} is retired by a latest VOID version",
                        "draft_id",
                    )
            self._validate_work_order_inputs(cfg, notice_id, notice_version, repair_scope, requested_by_date, contractor_id)
            draft.notice_id = notice_id
            draft.notice_version = notice_version
            draft.repair_scope = repair_scope
            draft.requested_by_date = requested_by_date
            draft.contractor_id = contractor_id
            self._commit(cfg)
            return self._wo_draft_row(self.config, self.config.repair_work_order_drafts[key])
        except _Refusal as exc:
            return exc.payload()

    @tool
    def discard_repair_work_order_draft(self, draft_id: str) -> dict:
        """Delete a local unsent work-order draft without touching any exported work order.

        Args:
            draft_id: Local draft key to remove.

        Returns:
            Object with draft_id and discarded true; a missing draft returns DRAFT_NOT_FOUND and leaves state unchanged.
        """
        try:
            cfg = self.config.model_copy(deep=True)
            key = _need_str(draft_id, "draft_id")
            if key not in cfg.repair_work_order_drafts:
                raise _Refusal("DRAFT_NOT_FOUND", "Repair work-order draft does not exist", "draft_id")
            del cfg.repair_work_order_drafts[key]
            self._commit(cfg)
            return {"draft_id": key, "discarded": True}
        except _Refusal as exc:
            return exc.payload()

    @tool
    def list_repair_work_order_drafts(self, draft_id: Optional[str] = None) -> dict:
        """List local work-order drafts with derived context and pre-export staleness.

        Args:
            draft_id: Optional exact local draft key filter; a missing key returns an empty array.

        Returns:
            Object with a drafts array sorted by draft_id; each row carries the stored draft fields plus assembly_id, assembly_type, assembly_size_in, service_address_id, service_address, is_stale and stale_reason.
        """
        try:
            if draft_id is not None:
                _need_str(draft_id, "draft_id")
            cfg = self.config
            if draft_id is not None:
                drafts = [cfg.repair_work_order_drafts[draft_id]] if draft_id in cfg.repair_work_order_drafts else []
            else:
                drafts = [cfg.repair_work_order_drafts[key] for key in sorted(cfg.repair_work_order_drafts)]
            return {"drafts": [self._wo_draft_row(cfg, draft) for draft in drafts]}
        except _Refusal as exc:
            return exc.payload()

    # ---------------------------------------------------------------- work-order tools
    @tool
    def export_repair_work_order(self, draft_id: str, withdraw: bool = False) -> dict:
        """Send the repair-work-order wire to Summit Plumbing from a local draft.

        Withdraw false issues a new work order (version 1 with a fresh RW-2026-#### ID) or, for an
        existing target, re-sends the identical current version or issues the next version,
        superseding it for value corrections and voiding it when the notice, assembly or address
        changes. Withdraw true issues the next version as VOID and retires the business ID.

        Args:
            draft_id: Local draft key to export.
            withdraw: When true, create a terminal VOID version retiring the targeted work order; when false, issue or re-send.

        Returns:
            The exact wire object: repair_work_order_id and version, notice_id and version, assembly_id, service_address_id, repair_scope, requested_by_date and status. Local audit fields stay out of the wire.
        """
        try:
            _need_bool(withdraw, "withdraw")
            cfg = self.config.model_copy(deep=True)
            key = _need_str(draft_id, "draft_id")
            draft = cfg.repair_work_order_drafts.get(key)
            if draft is None:
                raise _Refusal("DRAFT_NOT_FOUND", "Repair work-order draft does not exist", "draft_id")
            if withdraw:
                return self._withdraw_work_order(cfg, draft)
            notice = self._validate_work_order_inputs(
                cfg, draft.notice_id, draft.notice_version, draft.repair_scope, draft.requested_by_date, draft.contractor_id
            )
            if draft.repair_work_order_id is None:
                taken = {row.repair_work_order_id for row in cfg.repair_work_orders.values()}
                work_order_id = self._next_seq_id(cfg, "work_order_seq", "RW-2026-", taken)
                record = RepairWorkOrder(
                    repair_work_order_id=work_order_id,
                    repair_work_order_version=1,
                    notice_id=notice.notice_id,
                    notice_version=notice.notice_version,
                    assembly_id=notice.assembly_id,
                    service_address_id=notice.service_address_id,
                    repair_scope=draft.repair_scope,
                    requested_by_date=draft.requested_by_date,
                    status="ISSUED",
                    exported_at=cfg.current_time,
                    replaces_version=None,
                )
                cfg.repair_work_orders[f"{work_order_id}#1"] = record
                draft.repair_work_order_id = work_order_id
                self._commit(cfg)
                return self._wo_wire(record)
            rows = self._versions(
                cfg, "repair_work_orders", "repair_work_order_id", "repair_work_order_version", draft.repair_work_order_id
            )
            if not rows:
                raise _Refusal(
                    "WORK_ORDER_NOT_FOUND",
                    f"repair work order {draft.repair_work_order_id} does not exist",
                    "draft_id",
                )
            current = self._current(rows)
            if current is None:
                raise _Refusal(
                    "WORK_ORDER_RETIRED",
                    f"repair work order {draft.repair_work_order_id} is retired by a latest VOID version",
                    "draft_id",
                )
            if self._wo_matches(current, notice, draft.repair_scope, draft.requested_by_date):
                return self._wo_wire(current)
            identity_changed = (
                current.notice_id != notice.notice_id
                or current.notice_version != notice.notice_version
                or current.assembly_id != notice.assembly_id
                or current.service_address_id != notice.service_address_id
            )
            current.status = "VOID" if identity_changed else "SUPERSEDED"
            version = rows[-1].repair_work_order_version + 1
            record = RepairWorkOrder(
                repair_work_order_id=current.repair_work_order_id,
                repair_work_order_version=version,
                notice_id=notice.notice_id,
                notice_version=notice.notice_version,
                assembly_id=notice.assembly_id,
                service_address_id=notice.service_address_id,
                repair_scope=draft.repair_scope,
                requested_by_date=draft.requested_by_date,
                status="ISSUED",
                exported_at=cfg.current_time,
                replaces_version=current.repair_work_order_version,
            )
            cfg.repair_work_orders[f"{record.repair_work_order_id}#{version}"] = record
            self._commit(cfg)
            return self._wo_wire(record)
        except _Refusal as exc:
            return exc.payload()

    def _withdraw_work_order(self, cfg: MainModel, draft: RepairWorkOrderDraft) -> dict:
        if draft.repair_work_order_id is None:
            raise _Refusal(
                "WORK_ORDER_NOT_FOUND",
                "the draft does not target an exported repair work order to withdraw",
                "draft_id",
            )
        rows = self._versions(
            cfg, "repair_work_orders", "repair_work_order_id", "repair_work_order_version", draft.repair_work_order_id
        )
        if not rows:
            raise _Refusal(
                "WORK_ORDER_NOT_FOUND", f"repair work order {draft.repair_work_order_id} does not exist", "draft_id"
            )
        current = self._current(rows)
        if current is None:
            raise _Refusal(
                "WORK_ORDER_RETIRED",
                f"repair work order {draft.repair_work_order_id} is already retired by a VOID version",
                "draft_id",
            )
        current.status = "SUPERSEDED"
        version = rows[-1].repair_work_order_version + 1
        record = RepairWorkOrder(
            repair_work_order_id=current.repair_work_order_id,
            repair_work_order_version=version,
            notice_id=current.notice_id,
            notice_version=current.notice_version,
            assembly_id=current.assembly_id,
            service_address_id=current.service_address_id,
            repair_scope=current.repair_scope,
            requested_by_date=current.requested_by_date,
            status="VOID",
            exported_at=cfg.current_time,
            replaces_version=current.repair_work_order_version,
        )
        cfg.repair_work_orders[f"{record.repair_work_order_id}#{version}"] = record
        self._commit(cfg)
        return self._wo_wire(record)

    @tool
    def list_repair_work_orders(
        self,
        repair_work_order_id: Optional[str] = None,
        version: Optional[int] = None,
        include_history: bool = False,
    ) -> dict:
        """List issued repair work orders with wire values, local chain and staleness.

        Args:
            repair_work_order_id: Optional exact work-order business key filter.
            version: Optional exact version filter; requires repair_work_order_id and returns that version even if history.
            include_history: When true, include SUPERSEDED and VOID versions; when false, return current versions unless an exact version is supplied.

        Returns:
            Object with a repair_work_orders array sorted by id then version; each row adds exported_at, replaces_version, is_current and stale_reason (null, NOTICE_VERSION_NOT_CURRENT or WORK_ORDER_RETIRED).
        """
        try:
            _need_bool(include_history, "include_history")
            if version is not None:
                _need_int(version, "version", 1)
                if repair_work_order_id is None:
                    raise _Refusal("VERSION_REQUIRES_ID", "version requires repair_work_order_id", "repair_work_order_id")
            if repair_work_order_id is not None:
                _need_str(repair_work_order_id, "repair_work_order_id")
            cfg = self.config
            selected: List[RepairWorkOrder] = []
            if version is not None:
                rows = self._versions(
                    cfg, "repair_work_orders", "repair_work_order_id", "repair_work_order_version", repair_work_order_id
                )
                record = self._at(rows, "repair_work_order_version", version)
                if record is not None:
                    selected.append(record)
            elif repair_work_order_id is not None:
                rows = self._versions(
                    cfg, "repair_work_orders", "repair_work_order_id", "repair_work_order_version", repair_work_order_id
                )
                if include_history:
                    selected.extend(rows)
                else:
                    current = self._current(rows)
                    if current is not None:
                        selected.append(current)
            else:
                ids = sorted({row.repair_work_order_id for row in cfg.repair_work_orders.values()})
                for identifier in ids:
                    rows = self._versions(
                        cfg, "repair_work_orders", "repair_work_order_id", "repair_work_order_version", identifier
                    )
                    if include_history:
                        selected.extend(rows)
                    else:
                        current = self._current(rows)
                        if current is not None:
                            selected.append(current)
            rows_out = [self._wo_row(cfg, record) for record in selected]
            rows_out.sort(key=lambda row: (row["repair_work_order_id"], row["repair_work_order_version"]))
            return {"repair_work_orders": rows_out}
        except _Refusal as exc:
            return exc.payload()

    # ---------------------------------------------------------------- completion tools
    @tool
    def import_repair_completion(
        self,
        repair_completion_id: str,
        repair_completion_version: int,
        repair_work_order_id: str,
        repair_work_order_version: int,
        assembly_id: str,
        work_completed_at: str,
        part_number: str,
        part_quantity: int,
        part_unit: Literal["each"],
        repair_result: Literal["REPAIRED", "REPLACED"],
        status: Literal["COMPLETE", "VOID"],
    ) -> dict:
        """Import one repair-completion wire version from Summit Plumbing.

        A new COMPLETE version must cite the current ISSUED repair work order and its exact
        version, name the same assembly, use a whole-each positive quantity and carry a
        work_completed_at that is not before that work-order version was exported and not after
        the current time. A COMPLETE correction voids the prior version when it changes the work
        order, assembly or completion time; a VOID version retires the completion.

        Args:
            repair_completion_id: Summit completion business key, e.g. RC-2026-0071.
            repair_completion_version: Sequential integer starting at 1.
            repair_work_order_id: Cited repair work-order business key.
            repair_work_order_version: Exact cited work-order version.
            assembly_id: Assembly key that must match the cited work order.
            work_completed_at: ISO 8601 UTC completion instant.
            part_number: Part identifier used, e.g. RV-2-RPZ.
            part_quantity: Positive whole-each quantity; fractions are invalid.
            part_unit: Must be each.
            repair_result: REPAIRED or REPLACED.
            status: COMPLETE for a new completion version, or VOID to retire the current version.

        Returns:
            The stored completion wire object with all eleven Summit fields; a refusal returns an error object with code, message and field and leaves state unchanged.
        """
        try:
            _need_str(repair_completion_id, "repair_completion_id")
            _need_int(repair_completion_version, "repair_completion_version", 1)
            _need_str(repair_work_order_id, "repair_work_order_id")
            _need_int(repair_work_order_version, "repair_work_order_version", 1)
            _need_str(assembly_id, "assembly_id")
            completed = _parse_instant(work_completed_at, "work_completed_at")
            _need_str(part_number, "part_number")
            _need_int(part_quantity, "part_quantity", 1)
            if part_unit != "each":
                raise _Refusal("INVALID_UNIT", f"part_unit must be each; got {part_unit!r}", "part_unit")
            if repair_result not in ("REPAIRED", "REPLACED"):
                raise _Refusal("INVALID_REPAIR_RESULT", "repair_result must be REPAIRED or REPLACED", "repair_result")
            if status not in ("COMPLETE", "VOID"):
                raise _Refusal(
                    "INVALID_STATUS",
                    "status must be COMPLETE or VOID; SUPERSEDED is local history and is never accepted",
                    "status",
                )
            if completed > self._now():
                raise _Refusal(
                    "FUTURE_COMPLETION",
                    f"work_completed_at {work_completed_at} is later than the current time {self.config.current_time}",
                    "work_completed_at",
                )

            payload = {
                "repair_completion_id": repair_completion_id,
                "repair_completion_version": repair_completion_version,
                "repair_work_order_id": repair_work_order_id,
                "repair_work_order_version": repair_work_order_version,
                "assembly_id": assembly_id,
                "work_completed_at": work_completed_at,
                "part_number": part_number,
                "part_quantity": part_quantity,
                "part_unit": part_unit,
                "repair_result": repair_result,
                "status": status,
            }

            cfg = self.config.model_copy(deep=True)
            rows = self._versions(
                cfg, "repair_completions", "repair_completion_id", "repair_completion_version", repair_completion_id
            )
            prior: Optional[int] = None
            current = None
            if not rows:
                if repair_completion_version != 1:
                    raise _Refusal(
                        "MISSING_VERSION",
                        f"repair completion {repair_completion_id} has no imported versions; the next accepted version is 1",
                        "repair_completion_version",
                    )
                if status != "COMPLETE":
                    raise _Refusal(
                        "INVALID_STATUS",
                        f"the first version of repair completion {repair_completion_id} must be COMPLETE",
                        "status",
                    )
            else:
                latest = rows[-1]
                if repair_completion_version == latest.repair_completion_version:
                    if _canon_completion(latest.model_dump()) == _canon_completion(payload):
                        raise _Refusal(
                            "DUPLICATE_IMPORT", "Exact repair completion version already imported", "repair_completion_version"
                        )
                    raise _Refusal(
                        "CONFLICTING_VERSION",
                        f"repair completion {repair_completion_id} version {repair_completion_version} already exists with different values",
                        "repair_completion_version",
                    )
                if repair_completion_version < latest.repair_completion_version:
                    raise _Refusal(
                        "STALE_VERSION",
                        f"repair completion {repair_completion_id} version {repair_completion_version} is older than the latest imported version {latest.repair_completion_version}",
                        "repair_completion_version",
                    )
                if latest.status == "VOID":
                    raise _Refusal(
                        "RECORD_RETIRED",
                        f"repair completion {repair_completion_id} was retired by VOID version {latest.repair_completion_version}",
                        "repair_completion_version",
                    )
                if repair_completion_version != latest.repair_completion_version + 1:
                    raise _Refusal(
                        "MISSING_VERSION",
                        f"repair completion {repair_completion_id} version {repair_completion_version} is not sequential; "
                        f"the next accepted version is {latest.repair_completion_version + 1}",
                        "repair_completion_version",
                    )
                prior = latest.repair_completion_version
                current = self._current(rows)
                if status == "VOID":
                    if current is None:
                        raise _Refusal(
                            "RECORD_RETIRED",
                            f"repair completion {repair_completion_id} has no current version to retire",
                            "status",
                        )
                    if _canon_completion(current.model_dump(), with_status=False) != _canon_completion(
                        payload, with_status=False
                    ):
                        raise _Refusal(
                            "VOID_VERSION_MISMATCH",
                            f"a VOID version of repair completion {repair_completion_id} must copy the current version "
                            f"{current.repair_completion_version} values",
                            "status",
                        )
                    current.status = "SUPERSEDED"
                elif current is not None:
                    identity_changed = (
                        current.repair_work_order_id != repair_work_order_id
                        or current.repair_work_order_version != repair_work_order_version
                        or current.assembly_id != assembly_id
                        or _instant_key(current.work_completed_at) != _instant_key(work_completed_at)
                    )
                    current.status = "VOID" if identity_changed else "SUPERSEDED"

            if status == "COMPLETE":
                self._validate_completion_against_work_order(
                    cfg, repair_work_order_id, repair_work_order_version, assembly_id, completed
                )

            record = RepairCompletion(
                repair_completion_id=repair_completion_id,
                repair_completion_version=repair_completion_version,
                repair_work_order_id=repair_work_order_id,
                repair_work_order_version=repair_work_order_version,
                assembly_id=assembly_id,
                work_completed_at=work_completed_at,
                part_number=part_number,
                part_quantity=part_quantity,
                part_unit=part_unit,
                repair_result=repair_result,
                status=status,
                replaces_version=prior,
            )
            cfg.repair_completions[f"{repair_completion_id}#{repair_completion_version}"] = record
            self._commit(cfg)
            return payload
        except _Refusal as exc:
            return exc.payload()

    @tool
    def list_repair_completions(
        self,
        repair_completion_id: Optional[str] = None,
        version: Optional[int] = None,
        include_history: bool = False,
    ) -> dict:
        """List imported repair completions with wire values, local chain and staleness.

        Args:
            repair_completion_id: Optional exact completion business key filter.
            version: Optional exact version filter; requires repair_completion_id and returns that version even if history.
            include_history: When true, include SUPERSEDED and VOID versions; when false, return current versions unless an exact version is supplied.

        Returns:
            Object with a repair_completions array sorted by id then version; each row adds replaces_version, is_current and stale_reason (null, WORK_ORDER_VERSION_NOT_CURRENT or ASSEMBLY_MISMATCH); a completion retired by a terminal VOID version reports is_current false.
        """
        try:
            _need_bool(include_history, "include_history")
            if version is not None:
                _need_int(version, "version", 1)
                if repair_completion_id is None:
                    raise _Refusal("VERSION_REQUIRES_ID", "version requires repair_completion_id", "repair_completion_id")
            if repair_completion_id is not None:
                _need_str(repair_completion_id, "repair_completion_id")
            cfg = self.config
            selected: List[RepairCompletion] = []
            if version is not None:
                rows = self._versions(
                    cfg, "repair_completions", "repair_completion_id", "repair_completion_version", repair_completion_id
                )
                record = self._at(rows, "repair_completion_version", version)
                if record is not None:
                    selected.append(record)
            elif repair_completion_id is not None:
                rows = self._versions(
                    cfg, "repair_completions", "repair_completion_id", "repair_completion_version", repair_completion_id
                )
                if include_history:
                    selected.extend(rows)
                else:
                    current = self._current(rows)
                    if current is not None:
                        selected.append(current)
            else:
                ids = sorted({row.repair_completion_id for row in cfg.repair_completions.values()})
                for identifier in ids:
                    rows = self._versions(
                        cfg, "repair_completions", "repair_completion_id", "repair_completion_version", identifier
                    )
                    if include_history:
                        selected.extend(rows)
                    else:
                        current = self._current(rows)
                        if current is not None:
                            selected.append(current)

            rows_out = []
            for record in selected:
                row = self._completion_wire(record)
                row["replaces_version"] = record.replaces_version
                row["is_current"] = False
                row["stale_reason"] = None
                rows_out.append(row)
            for row, record in zip(rows_out, selected):
                rows = self._versions(
                    cfg, "repair_completions", "repair_completion_id", "repair_completion_version", record.repair_completion_id
                )
                current = self._current(rows)
                reason = None
                if not (rows and rows[-1].status == "VOID"):
                    wo_rows = self._versions(
                        cfg, "repair_work_orders", "repair_work_order_id", "repair_work_order_version", record.repair_work_order_id
                    )
                    work_order = self._at(wo_rows, "repair_work_order_version", record.repair_work_order_version)
                    current_wo = self._current(wo_rows)
                    if (
                        work_order is None
                        or current_wo is None
                        or current_wo.repair_work_order_version != record.repair_work_order_version
                        or work_order.status != "ISSUED"
                    ):
                        reason = "WORK_ORDER_VERSION_NOT_CURRENT"
                    elif work_order.assembly_id != record.assembly_id:
                        reason = "ASSEMBLY_MISMATCH"
                row["stale_reason"] = reason
                row["is_current"] = (
                    current is not None
                    and current.repair_completion_version == record.repair_completion_version
                    and reason is None
                )
            rows_out.sort(key=lambda row: (row["repair_completion_id"], row["repair_completion_version"]))
            return {"repair_completions": rows_out}
        except _Refusal as exc:
            return exc.payload()

    # ---------------------------------------------------------------- evidence draft tools
    @tool
    def create_repair_evidence_draft(
        self,
        repair_completion_id: str,
        repair_completion_version: int,
        retest_requested: bool,
        requested_retest_date: Optional[str],
        evidence_id: Optional[str] = None,
    ) -> dict:
        """Create a local unsent repair-evidence draft from a selected current completion.

        The selected completion must be the current COMPLETE version whose cited work order is
        the current ISSUED version and whose notice is the current ISSUED version, with matching
        assembly, service address and repair result. Nothing is sent until export_repair_evidence.

        Args:
            repair_completion_id: Selected current completion business key.
            repair_completion_version: Selected exact current completion version.
            retest_requested: Whether a city retest is requested.
            requested_retest_date: YYYY-MM-DD retest date in America/New_York, required when retest_requested is true and null when false, never before the completion local date.
            evidence_id: Optional existing evidence business ID to correct; omit for new evidence.

        Returns:
            The stored draft with draft_id for later export, plus derived assembly_id, service_address_id, repair_result, is_stale and stale_reason.
        """
        try:
            cfg = self.config.model_copy(deep=True)
            _need_bool(retest_requested, "retest_requested")
            if evidence_id is not None:
                _need_str(evidence_id, "evidence_id")
                rows = self._versions(cfg, "repair_evidence", "evidence_id", "evidence_version", evidence_id)
                if not rows:
                    raise _Refusal(
                        "EVIDENCE_NOT_FOUND",
                        f"repair evidence {evidence_id} does not exist; omit evidence_id for new evidence",
                        "evidence_id",
                    )
                if self._current(rows) is None:
                    raise _Refusal(
                        "EVIDENCE_RETIRED", f"repair evidence {evidence_id} is retired by a latest VOID version", "evidence_id"
                    )
            chain = self._evidence_chain(cfg, repair_completion_id, repair_completion_version)
            self._validate_retest(chain["completion"], retest_requested, requested_retest_date)
            draft_id = self._next_draft_id(cfg, "repair_evidence_drafts", "evidence_draft_seq", "RED")
            cfg.repair_evidence_drafts[draft_id] = RepairEvidenceDraft(
                draft_id=draft_id,
                evidence_id=evidence_id,
                repair_completion_id=repair_completion_id,
                repair_completion_version=repair_completion_version,
                retest_requested=retest_requested,
                requested_retest_date=requested_retest_date,
            )
            self._commit(cfg)
            return self._evidence_draft_row(self.config, self.config.repair_evidence_drafts[draft_id])
        except _Refusal as exc:
            return exc.payload()

    @tool
    def update_repair_evidence_draft(
        self,
        draft_id: str,
        repair_completion_id: str,
        repair_completion_version: int,
        retest_requested: bool,
        requested_retest_date: Optional[str],
    ) -> dict:
        """Replace every value on an existing local evidence draft without sending anything.

        The current completion chain, assembly and service-address matching and the retest-date
        conditional are revalidated exactly as for a new draft. Use this after a prior export to
        prepare a corrected evidence version.

        Args:
            draft_id: Local evidence draft key returned by create_repair_evidence_draft.
            repair_completion_id: Selected current completion business key.
            repair_completion_version: Selected exact current completion version.
            retest_requested: Whether a city retest is requested.
            requested_retest_date: YYYY-MM-DD retest date, required when retest_requested is true and null when false.

        Returns:
            The updated draft with derived assembly_id, service_address_id, repair_result, is_stale and stale_reason; a refusal returns an error object and leaves state unchanged.
        """
        try:
            cfg = self.config.model_copy(deep=True)
            key = _need_str(draft_id, "draft_id")
            draft = cfg.repair_evidence_drafts.get(key)
            if draft is None:
                raise _Refusal("DRAFT_NOT_FOUND", "Repair evidence draft does not exist", "draft_id")
            _need_bool(retest_requested, "retest_requested")
            if draft.evidence_id is not None:
                rows = self._versions(cfg, "repair_evidence", "evidence_id", "evidence_version", draft.evidence_id)
                if not rows:
                    raise _Refusal("EVIDENCE_NOT_FOUND", f"repair evidence {draft.evidence_id} does not exist", "draft_id")
                if self._current(rows) is None:
                    raise _Refusal(
                        "EVIDENCE_RETIRED",
                        f"repair evidence {draft.evidence_id} is retired by a latest VOID version",
                        "draft_id",
                    )
            chain = self._evidence_chain(cfg, repair_completion_id, repair_completion_version)
            self._validate_retest(chain["completion"], retest_requested, requested_retest_date)
            draft.repair_completion_id = repair_completion_id
            draft.repair_completion_version = repair_completion_version
            draft.retest_requested = retest_requested
            draft.requested_retest_date = requested_retest_date
            self._commit(cfg)
            return self._evidence_draft_row(self.config, self.config.repair_evidence_drafts[key])
        except _Refusal as exc:
            return exc.payload()

    @tool
    def discard_repair_evidence_draft(self, draft_id: str) -> dict:
        """Delete a local unsent evidence draft without touching any exported evidence.

        Args:
            draft_id: Local evidence draft key to remove.

        Returns:
            Object with draft_id and discarded true; a missing draft returns DRAFT_NOT_FOUND and leaves state unchanged.
        """
        try:
            cfg = self.config.model_copy(deep=True)
            key = _need_str(draft_id, "draft_id")
            if key not in cfg.repair_evidence_drafts:
                raise _Refusal("DRAFT_NOT_FOUND", "Repair evidence draft does not exist", "draft_id")
            del cfg.repair_evidence_drafts[key]
            self._commit(cfg)
            return {"draft_id": key, "discarded": True}
        except _Refusal as exc:
            return exc.payload()

    @tool
    def list_repair_evidence_drafts(self, draft_id: Optional[str] = None) -> dict:
        """List local evidence drafts with derived chain context and pre-export staleness.

        Args:
            draft_id: Optional exact local evidence draft key filter; a missing key returns an empty array.

        Returns:
            Object with a drafts array sorted by draft_id; each row carries the stored draft fields plus assembly_id, service_address_id, repair_result, is_stale and stale_reason naming the failing prerequisite.
        """
        try:
            if draft_id is not None:
                _need_str(draft_id, "draft_id")
            cfg = self.config
            if draft_id is not None:
                drafts = [cfg.repair_evidence_drafts[draft_id]] if draft_id in cfg.repair_evidence_drafts else []
            else:
                drafts = [cfg.repair_evidence_drafts[key] for key in sorted(cfg.repair_evidence_drafts)]
            return {"drafts": [self._evidence_draft_row(cfg, draft) for draft in drafts]}
        except _Refusal as exc:
            return exc.payload()

    @tool
    def preview_repair_evidence_export(self, draft_id: str) -> dict:
        """Check, without writing, whether an evidence draft may be submitted to BrookhavenWaterCC.

        Args:
            draft_id: Local evidence draft key to check.

        Returns:
            Object with ready true and an empty issues array when every gate passes, otherwise ready false and every applicable issue as code, message and field. A missing draft returns DRAFT_NOT_FOUND.
        """
        try:
            key = _need_str(draft_id, "draft_id")
            draft = self.config.repair_evidence_drafts.get(key)
            if draft is None:
                raise _Refusal("DRAFT_NOT_FOUND", "Repair evidence draft does not exist", "draft_id")
            issues = self._evidence_gate_issues(self.config, draft)
            return {"ready": not issues, "issues": issues}
        except _Refusal as exc:
            return exc.payload()

    # ---------------------------------------------------------------- evidence tools
    @tool
    def export_repair_evidence(self, draft_id: str, withdraw: bool = False) -> dict:
        """Send the repair-evidence wire to BrookhavenWaterCC from a local draft.

        Withdraw false submits the next evidence version (version 1 with a fresh RE-2026-#### ID),
        re-sends the identical current version, or issues the next version, superseding it for
        value corrections and voiding it when the completion, assembly or address changes; every
        gate must pass first. Withdraw true issues the next version as VOID and retires the
        business ID. Submitted evidence never clears compliance.

        Args:
            draft_id: Local evidence draft key to export.
            withdraw: When true, create a terminal VOID version retiring the targeted evidence; when false, submit or re-send.

        Returns:
            The exact wire object: evidence_id and version, repair_completion_id and version, assembly_id, service_address_id, repair_result, retest_requested, requested_retest_date and status. Notice and work-order links stay local.
        """
        try:
            _need_bool(withdraw, "withdraw")
            cfg = self.config.model_copy(deep=True)
            key = _need_str(draft_id, "draft_id")
            draft = cfg.repair_evidence_drafts.get(key)
            if draft is None:
                raise _Refusal("DRAFT_NOT_FOUND", "Repair evidence draft does not exist", "draft_id")
            if withdraw:
                return self._withdraw_evidence(cfg, draft)
            issues = self._evidence_gate_issues(cfg, draft)
            if issues:
                detail = "; ".join(f"{issue['code']} ({issue['field']}): {issue['message']}" for issue in issues)
                raise _Refusal(
                    "EVIDENCE_NOT_READY",
                    f"repair evidence draft does not satisfy every current-chain gate: {detail}",
                    "draft_id",
                )
            chain = self._evidence_chain(cfg, draft.repair_completion_id, draft.repair_completion_version)
            completion = chain["completion"]
            work_order = chain["work_order"]
            notice = chain["notice"]
            if draft.evidence_id is None:
                taken = {row.evidence_id for row in cfg.repair_evidence.values()}
                evidence_id = self._next_seq_id(cfg, "evidence_seq", "RE-2026-", taken)
                record = RepairEvidence(
                    evidence_id=evidence_id,
                    evidence_version=1,
                    repair_completion_id=completion.repair_completion_id,
                    repair_completion_version=completion.repair_completion_version,
                    assembly_id=completion.assembly_id,
                    service_address_id=work_order.service_address_id,
                    repair_result=completion.repair_result,
                    retest_requested=draft.retest_requested,
                    requested_retest_date=draft.requested_retest_date,
                    status="SUBMITTED",
                    notice_id=notice.notice_id,
                    notice_version=notice.notice_version,
                    repair_work_order_id=work_order.repair_work_order_id,
                    repair_work_order_version=work_order.repair_work_order_version,
                    replaces_version=None,
                )
                cfg.repair_evidence[f"{evidence_id}#1"] = record
                draft.evidence_id = evidence_id
                self._commit(cfg)
                return self._evidence_wire(record)
            rows = self._versions(cfg, "repair_evidence", "evidence_id", "evidence_version", draft.evidence_id)
            if not rows:
                raise _Refusal("EVIDENCE_NOT_FOUND", f"repair evidence {draft.evidence_id} does not exist", "draft_id")
            current = self._current(rows)
            if current is None:
                raise _Refusal(
                    "EVIDENCE_RETIRED", f"repair evidence {draft.evidence_id} is retired by a latest VOID version", "draft_id"
                )
            unchanged = (
                current.repair_completion_id == completion.repair_completion_id
                and current.repair_completion_version == completion.repair_completion_version
                and current.assembly_id == completion.assembly_id
                and current.service_address_id == work_order.service_address_id
                and current.repair_result == completion.repair_result
                and current.retest_requested == draft.retest_requested
                and current.requested_retest_date == draft.requested_retest_date
            )
            if unchanged:
                return self._evidence_wire(current)
            identity_changed = (
                current.repair_completion_id != completion.repair_completion_id
                or current.repair_completion_version != completion.repair_completion_version
                or current.assembly_id != completion.assembly_id
                or current.service_address_id != work_order.service_address_id
            )
            current.status = "VOID" if identity_changed else "SUPERSEDED"
            version = rows[-1].evidence_version + 1
            record = RepairEvidence(
                evidence_id=current.evidence_id,
                evidence_version=version,
                repair_completion_id=completion.repair_completion_id,
                repair_completion_version=completion.repair_completion_version,
                assembly_id=completion.assembly_id,
                service_address_id=work_order.service_address_id,
                repair_result=completion.repair_result,
                retest_requested=draft.retest_requested,
                requested_retest_date=draft.requested_retest_date,
                status="SUBMITTED",
                notice_id=notice.notice_id,
                notice_version=notice.notice_version,
                repair_work_order_id=work_order.repair_work_order_id,
                repair_work_order_version=work_order.repair_work_order_version,
                replaces_version=current.evidence_version,
            )
            cfg.repair_evidence[f"{record.evidence_id}#{version}"] = record
            self._commit(cfg)
            return self._evidence_wire(record)
        except _Refusal as exc:
            return exc.payload()

    def _withdraw_evidence(self, cfg: MainModel, draft: RepairEvidenceDraft) -> dict:
        if draft.evidence_id is None:
            raise _Refusal(
                "EVIDENCE_NOT_FOUND",
                "the draft does not target an exported evidence record to withdraw",
                "draft_id",
            )
        rows = self._versions(cfg, "repair_evidence", "evidence_id", "evidence_version", draft.evidence_id)
        if not rows:
            raise _Refusal("EVIDENCE_NOT_FOUND", f"repair evidence {draft.evidence_id} does not exist", "draft_id")
        current = self._current(rows)
        if current is None:
            raise _Refusal(
                "EVIDENCE_RETIRED", f"repair evidence {draft.evidence_id} is already retired by a VOID version", "draft_id"
            )
        current.status = "SUPERSEDED"
        version = rows[-1].evidence_version + 1
        record = RepairEvidence(
            evidence_id=current.evidence_id,
            evidence_version=version,
            repair_completion_id=current.repair_completion_id,
            repair_completion_version=current.repair_completion_version,
            assembly_id=current.assembly_id,
            service_address_id=current.service_address_id,
            repair_result=current.repair_result,
            retest_requested=current.retest_requested,
            requested_retest_date=current.requested_retest_date,
            status="VOID",
            notice_id=current.notice_id,
            notice_version=current.notice_version,
            repair_work_order_id=current.repair_work_order_id,
            repair_work_order_version=current.repair_work_order_version,
            replaces_version=current.evidence_version,
        )
        cfg.repair_evidence[f"{record.evidence_id}#{version}"] = record
        self._commit(cfg)
        return self._evidence_wire(record)

    @tool
    def list_repair_evidence(
        self,
        evidence_id: Optional[str] = None,
        version: Optional[int] = None,
        include_history: bool = False,
    ) -> dict:
        """List exported repair evidence with wire values, derived local chain and staleness.

        Args:
            evidence_id: Optional exact evidence business key filter.
            version: Optional exact version filter; requires evidence_id and returns that version even if history.
            include_history: When true, include SUPERSEDED and VOID versions; when false, return current versions unless an exact version is supplied.

        Returns:
            Object with a repair_evidence array sorted by id then version; each row adds local notice_id, notice_version, repair_work_order_id, repair_work_order_version, replaces_version, is_current and stale_reason.
        """
        try:
            _need_bool(include_history, "include_history")
            if version is not None:
                _need_int(version, "version", 1)
                if evidence_id is None:
                    raise _Refusal("VERSION_REQUIRES_ID", "version requires evidence_id", "evidence_id")
            if evidence_id is not None:
                _need_str(evidence_id, "evidence_id")
            cfg = self.config
            selected: List[RepairEvidence] = []
            if version is not None:
                rows = self._versions(cfg, "repair_evidence", "evidence_id", "evidence_version", evidence_id)
                record = self._at(rows, "evidence_version", version)
                if record is not None:
                    selected.append(record)
            elif evidence_id is not None:
                rows = self._versions(cfg, "repair_evidence", "evidence_id", "evidence_version", evidence_id)
                if include_history:
                    selected.extend(rows)
                else:
                    current = self._current(rows)
                    if current is not None:
                        selected.append(current)
            else:
                ids = sorted({row.evidence_id for row in cfg.repair_evidence.values()})
                for identifier in ids:
                    rows = self._versions(cfg, "repair_evidence", "evidence_id", "evidence_version", identifier)
                    if include_history:
                        selected.extend(rows)
                    else:
                        current = self._current(rows)
                        if current is not None:
                            selected.append(current)
            rows_out = [self._evidence_row(cfg, record) for record in selected]
            rows_out.sort(key=lambda row: (row["evidence_id"], row["evidence_version"]))
            return {"repair_evidence": rows_out}
        except _Refusal as exc:
            return exc.payload()

    # ---------------------------------------------------------------- reference tools
    @tool
    def list_contractors(self) -> dict:
        """List the local plumbing contractor reference rows eligible to receive work orders.

        Returns:
            Object with a contractors array sorted by contractor_id; each row carries contractor_id, name, trade and license_status. Only LICENSED contractors may be used on a work-order draft.
        """
        try:
            cfg = self.config
            rows = [cfg.contractors[key] for key in sorted(cfg.contractors)]
            return {
                "contractors": [
                    {
                        "contractor_id": row.contractor_id,
                        "name": row.name,
                        "trade": row.trade,
                        "license_status": row.license_status,
                    }
                    for row in rows
                ]
            }
        except _Refusal as exc:
            return exc.payload()


DATABASE_SCHEMA = [
    ServiceAddress,
    BackflowAssembly,
    Contractor,
    ComplianceNotice,
    RepairWorkOrder,
    RepairCompletion,
    RepairEvidence,
    RepairWorkOrderDraft,
    RepairEvidenceDraft,
    MainModel,
]

TOOL_CLASS = MarketStreetProperties
