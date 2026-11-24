"""NorthRiver Central Laboratory (CLB-RB-01) laboratory manager console.

One signed-in operator receives site-produced lab requisitions, accessions specimens
into laboratory custody, drafts results and exports versioned FINAL / CORRECTED /
VOID lab result wires. Every earlier requisition and result version stays readable.
"""

import math
from datetime import date, datetime, timedelta, timezone
from typing import Dict, List, Literal, Optional, Tuple

from pydantic import BaseModel, Field

from src.utils.decorator import tool


# --------------------------------------------------------------- vocabularies

SpecimenType = Literal["SERUM", "PLASMA", "WHOLE_BLOOD", "URINE", "TISSUE"]
TestCode = Literal["CBC", "CMP", "CA125"]
RequisitionStatus = Literal["SUBMITTED", "CANCELLED"]
AccessionStatus = Literal["ACCEPTED", "REJECTED", "VOID"]
ResultStatus = Literal["FINAL", "CORRECTED", "VOID"]
DraftKind = Literal["FIRST_RELEASE", "CORRECTION"]
RejectionReason = Literal[
    "HEMOLYZED",
    "CLOTTED",
    "INSUFFICIENT_VOLUME",
    "UNLABELED",
    "MISLABELED",
    "BROKEN_CONTAINER",
    "IMPROPER_TEMPERATURE",
    "STABILITY_EXCEEDED",
]
RejectionReasonOrEmpty = Literal[
    "",
    "HEMOLYZED",
    "CLOTTED",
    "INSUFFICIENT_VOLUME",
    "UNLABELED",
    "MISLABELED",
    "BROKEN_CONTAINER",
    "IMPROPER_TEMPERATURE",
    "STABILITY_EXCEEDED",
]

SPECIMEN_TYPES: Tuple[str, ...] = ("SERUM", "PLASMA", "WHOLE_BLOOD", "URINE", "TISSUE")
TEST_CODES: Tuple[str, ...] = ("CBC", "CMP", "CA125")
REJECTION_CODES: Tuple[str, ...] = (
    "HEMOLYZED",
    "CLOTTED",
    "INSUFFICIENT_VOLUME",
    "UNLABELED",
    "MISLABELED",
    "BROKEN_CONTAINER",
    "IMPROPER_TEMPERATURE",
    "STABILITY_EXCEEDED",
)
RESULT_STATUSES: Tuple[str, ...] = ("FINAL", "CORRECTED", "VOID")
REQUISITION_STATUSES: Tuple[str, ...] = ("SUBMITTED", "CANCELLED")
ACCESSION_STATUSES: Tuple[str, ...] = ("ACCEPTED", "REJECTED", "VOID")
DRAFT_KINDS: Tuple[str, ...] = ("FIRST_RELEASE", "CORRECTION")


# ------------------------------------------------------------------- refusals


class _Refusal(Exception):
    """A controlled refusal carrying the shared error envelope."""

    def __init__(self, code: str, message: str, field: Optional[str] = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field

    def envelope(self) -> dict:
        error: Dict[str, str] = {"code": self.code, "message": self.message}
        if self.field:
            error["field"] = self.field
        return {"error": error}


# -------------------------------------------------------------------- helpers


def _version_key(business_id: str, version: int) -> str:
    return "{}#{}".format(business_id, version)


def _parse_instant(text: object, field: str) -> datetime:
    if not isinstance(text, str):
        raise _Refusal(
            "INVALID_TIMESTAMP",
            "{} must be an ISO 8601 UTC timestamp string such as 2026-10-12T13:05:00Z.".format(field),
            field,
        )
    raw = text.strip()
    if not raw:
        raise _Refusal(
            "INVALID_TIMESTAMP",
            "{} must be a non-empty ISO 8601 UTC timestamp string.".format(field),
            field,
        )
    try:
        parsed = datetime.fromisoformat(raw.replace("Z", "+00:00").replace("z", "+00:00"))
    except ValueError:
        raise _Refusal(
            "INVALID_TIMESTAMP",
            "{} value '{}' is not an ISO 8601 timestamp; use UTC such as 2026-10-12T13:05:00Z.".format(field, raw),
            field,
        )
    if parsed.tzinfo is None:
        raise _Refusal(
            "INVALID_TIMESTAMP",
            "{} value '{}' has no UTC designator; use a UTC instant such as 2026-10-12T13:05:00Z.".format(field, raw),
            field,
        )
    return parsed.astimezone(timezone.utc)


def _parse_calendar_date(text: object, field: str) -> date:
    if not isinstance(text, str):
        raise _Refusal(
            "INVALID_DATE",
            "{} must be a string formatted YYYY-MM-DD, e.g. 2026-10-12.".format(field),
            field,
        )
    raw = text.strip()
    if len(raw) != 10:
        raise _Refusal(
            "INVALID_DATE",
            "{} value '{}' must be formatted YYYY-MM-DD, e.g. 2026-10-12.".format(field, raw),
            field,
        )
    try:
        return datetime.strptime(raw, "%Y-%m-%d").date()
    except ValueError:
        raise _Refusal(
            "INVALID_DATE",
            "{} value '{}' is not a real calendar date; use YYYY-MM-DD, e.g. 2026-10-12.".format(field, raw),
            field,
        )


def _nth_weekday(year: int, month: int, weekday: int, n: int) -> date:
    first = date(year, month, 1)
    lead = (weekday - first.weekday()) % 7
    return first + timedelta(days=lead + 7 * (n - 1))


def _ny_date(instant: datetime) -> date:
    """America/New_York calendar date of a UTC instant (US DST rules)."""
    year = instant.year
    dst_start = datetime(year, 3, _nth_weekday(year, 3, 6, 2).day, 7, 0, tzinfo=timezone.utc)
    dst_end = datetime(year, 11, _nth_weekday(year, 11, 6, 1).day, 6, 0, tzinfo=timezone.utc)
    offset = -4 if dst_start <= instant < dst_end else -5
    return (instant + timedelta(hours=offset)).date()


def _next_serial(sequence: int, prefix: str, year: int, taken) -> Tuple[str, int]:
    candidate_sequence = sequence
    while True:
        candidate_sequence += 1
        candidate = "{}-{}-{:04d}".format(prefix, year, candidate_sequence)
        if candidate not in taken:
            return candidate, candidate_sequence


def _require_text(value: object, field: str, non_empty: bool = False) -> str:
    if not isinstance(value, str):
        raise _Refusal("INVALID_ARGUMENT", "{} must be a string.".format(field), field)
    if non_empty and not value.strip():
        raise _Refusal("INVALID_ARGUMENT", "{} must be a non-empty string.".format(field), field)
    return value


def _require_int(value: object, field: str, minimum: Optional[int] = None) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise _Refusal("INVALID_ARGUMENT", "{} must be an integer.".format(field), field)
    if minimum is not None and value < minimum:
        raise _Refusal("INVALID_ARGUMENT", "{} must be an integer >= {}.".format(field, minimum), field)
    return value


def _require_number(value: object, field: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise _Refusal("INVALID_ARGUMENT", "{} must be a finite number.".format(field), field)
    number = float(value)
    if not math.isfinite(number):
        raise _Refusal("INVALID_ARGUMENT", "{} must be a finite number.".format(field), field)
    if abs(number) > 1_000_000_000:
        raise _Refusal(
            "INVALID_ARGUMENT",
            "{} must be between -1000000000 and 1000000000.".format(field),
            field,
        )
    return number


# --------------------------------------------------------------------- models


class RequisitionVersion(BaseModel):
    """One received version of a peer-owned lab requisition, held verbatim."""

    requisition_id: str = Field(
        description="Peer-owned requisition business ID shared by all versions, e.g. LAB-2026-0091."
    )
    requisition_version: int = Field(
        ge=1,
        description="Positive integer version; the highest value for a requisition_id is current.",
    )
    protocol_id: str = Field(description="Protocol business ID as received, e.g. ONC-2026-014.")
    protocol_version: int = Field(ge=1, description="Positive protocol version cited by this requisition.")
    site_id: str = Field(description="Site business ID as received, e.g. SITE-RB-03.")
    subject_id: str = Field(description="Subject business ID as received, e.g. SUB-0007.")
    visit_code: str = Field(description="Visit code as received, e.g. V2.")
    collection_date: str = Field(description="Collection date in America/New_York, formatted YYYY-MM-DD.")
    specimen_type: SpecimenType = Field(
        description="Specimen type as received: SERUM, PLASMA, WHOLE_BLOOD, URINE or TISSUE."
    )
    test_codes: List[TestCode] = Field(
        default_factory=list,
        description="Ordered test codes as received (CBC, CMP, CA125); may be empty.",
    )
    status: RequisitionStatus = Field(
        description="SUBMITTED means actionable; CANCELLED blocks new FINAL/CORRECTED exports."
    )


class SpecimenAccession(BaseModel):
    """Laboratory custody record for one physical specimen and its disposition."""

    accession_id: str = Field(description="Lab-local accession number, ACC-<year>-<4-digit sequence>.")
    requisition_id: str = Field(description="Received requisition business ID this specimen serves.")
    requisition_version: int = Field(ge=1, description="Requisition version accessioned (local only).")
    specimen_type: SpecimenType = Field(description="Specimen type copied from the accessioned requisition.")
    collection_date: str = Field(description="Collection date copied from the accessioned requisition.")
    received_at: str = Field(description="ISO 8601 UTC instant the laboratory took custody.")
    accessioned_at: str = Field(description="ISO 8601 UTC instant the accession record was created.")
    status: AccessionStatus = Field(default="ACCEPTED", description="ACCEPTED, REJECTED or VOID.")
    rejection_reason: RejectionReasonOrEmpty = Field(
        default="", description="Rejection reason code; empty unless REJECTED."
    )
    disposition_note: str = Field(default="", description="Rejection disposition text; empty unless REJECTED.")
    void_reason: str = Field(default="", description="Reason the accession was entered in error; empty unless VOID.")
    specimen_type_deviations: List[TestCode] = Field(
        default_factory=list,
        description="Ordered test codes whose catalog accepted specimen types exclude this specimen type.",
    )


class ResultDraft(BaseModel):
    """Unsent staging record for a first release or a correction; never exported."""

    draft_id: str = Field(description="Lab-local draft ID, DRF-<year>-<4-digit sequence>.")
    result_id: str = Field(
        default="", description="Empty for a FIRST_RELEASE draft; the target result_id for a CORRECTION draft."
    )
    accession_id: str = Field(description="Accepted accession supplying the specimen and requisition facts.")
    test_code: TestCode = Field(description="Ordered test code: CBC, CMP or CA125.")
    value: float = Field(description="Result value as entered; stored and exported without rounding.")
    unit: str = Field(description="Reporting unit.")
    reference_range: str = Field(description="Reporting reference interval as a string.")
    collected_at: str = Field(description="ISO 8601 UTC specimen collection event.")
    draft_kind: DraftKind = Field(description="FIRST_RELEASE or CORRECTION; selects the legal export transition.")


class LabResultVersion(BaseModel):
    """One released version of a laboratory result; the outbound result wire shape."""

    result_id: str = Field(description="Lab-owned result business ID, e.g. LR-2026-0001.")
    result_version: int = Field(ge=1, description="Positive integer version; the highest value is current.")
    requisition_id: str = Field(description="Requisition business ID from the accessioned requisition version.")
    protocol_id: str = Field(description="Protocol business ID from the accessioned requisition version.")
    protocol_version: int = Field(ge=1, description="Protocol version from the accessioned requisition version.")
    subject_id: str = Field(description="Subject business ID from the accessioned requisition version.")
    test_code: TestCode = Field(description="Reported test code: CBC, CMP or CA125.")
    value: float = Field(description="Reported numeric value, exact and unrounded.")
    unit: str = Field(description="Reporting unit, e.g. U/mL.")
    reference_range: str = Field(description="Reporting reference interval, e.g. 0-35.")
    collected_at: str = Field(description="ISO 8601 UTC collection event time.")
    resulted_at: str = Field(description="ISO 8601 UTC report time.")
    status: ResultStatus = Field(description="FINAL, CORRECTED or terminal VOID.")
    accession_id: str = Field(description="Lab-local source accession; not part of the wire.")
    reason: str = Field(default="", description="Local correction or void reason; empty for FINAL.")


class TestCatalogEntry(BaseModel):
    """Laboratory reporting reference for one ordered test code."""

    test_code: TestCode = Field(description="CBC, CMP or CA125.")
    measurand: str = Field(description="Reporting measurand reported for this code.")
    unit: str = Field(description="Default reporting unit.")
    reference_range: str = Field(description="Default reporting reference interval.")
    accepted_specimen_types: List[SpecimenType] = Field(
        default_factory=list, description="Advisory accepted specimen types used only to flag deviations."
    )
    is_panel: bool = Field(description="True when the code is a multi-analyte panel reporting one measurand.")


class LabIdentity(BaseModel):
    """The laboratory's own reporting identity; reference only, never on the wire."""

    lab_id: str = Field(default="CLB-RB-01", description="Laboratory business ID.")
    name: str = Field(default="NorthRiver Central Laboratory", description="Laboratory name.")
    address: str = Field(default="Riverbend, Virginia, United States", description="Laboratory location.")
    clia_certificate: str = Field(default="CLIA-PLACEHOLDER", description="CLIA certificate value for local reference.")


def _seed_catalog() -> Dict[str, TestCatalogEntry]:
    rows = [
        TestCatalogEntry(
            test_code="CBC",
            measurand="hemoglobin",
            unit="g/dL",
            reference_range="12.0-16.0",
            accepted_specimen_types=["WHOLE_BLOOD"],
            is_panel=True,
        ),
        TestCatalogEntry(
            test_code="CMP",
            measurand="creatinine",
            unit="mg/dL",
            reference_range="0.6-1.2",
            accepted_specimen_types=["SERUM", "PLASMA"],
            is_panel=True,
        ),
        TestCatalogEntry(
            test_code="CA125",
            measurand="CA-125",
            unit="U/mL",
            reference_range="0-35",
            accepted_specimen_types=["SERUM", "PLASMA"],
            is_panel=False,
        ),
    ]
    return {row.test_code: row for row in rows}


class NorthRiverCentralLabModel(BaseModel):
    """Complete state of the NorthRiver Central Laboratory console."""

    current_time: str = Field(
        default="2026-09-14T13:00:00+00:00",
        description="Current ISO 8601 UTC instant; the runtime advances it and tools read it.",
    )
    requisitions: Dict[str, RequisitionVersion] = Field(
        default_factory=dict,
        description="Received requisition versions keyed by '<requisition_id>#<requisition_version>'.",
    )
    accessions: Dict[str, SpecimenAccession] = Field(
        default_factory=dict, description="Specimen accessions keyed by accession_id."
    )
    drafts: Dict[str, ResultDraft] = Field(
        default_factory=dict, description="Unsent result drafts keyed by draft_id."
    )
    results: Dict[str, LabResultVersion] = Field(
        default_factory=dict,
        description="Released result versions keyed by '<result_id>#<result_version>'.",
    )
    test_catalog: Dict[str, TestCatalogEntry] = Field(
        default_factory=_seed_catalog, description="Reporting reference per test code, keyed by test_code."
    )
    lab_identity: LabIdentity = Field(
        default_factory=LabIdentity, description="The laboratory's own reporting identity."
    )
    specimen_types: List[SpecimenType] = Field(
        default_factory=lambda: list(SPECIMEN_TYPES),
        description="Closed specimen type vocabulary from the shared contract.",
    )
    rejection_reason_codes: List[RejectionReason] = Field(
        default_factory=lambda: list(REJECTION_CODES),
        description="Local specimen rejection reason codes.",
    )
    accession_seq: int = Field(default=0, ge=0, description="Last issued accession serial.")
    draft_seq: int = Field(default=0, ge=0, description="Last issued draft serial.")
    result_seq: int = Field(default=0, ge=0, description="Last issued result serial.")


# ------------------------------------------------------------ authoring policy

AUTHORING_POLICY = {
    "seed": [
        "/test_catalog",
        "/lab_identity",
        "/specimen_types",
        "/rejection_reason_codes",
    ],
    "advance": [],
    "protected": [
        "/current_time",
        "/accession_seq",
        "/draft_seq",
        "/result_seq",
        "/requisitions",
        "/results",
    ],
    "collections": {
        "/accessions": {"key": "accession_id", "counter": "/accession_seq"},
        "/drafts": {"key": "draft_id", "counter": "/draft_seq"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Reject authored state that would break requisition, accession, draft or result links."""
    requisitions = after.get("requisitions") or {}
    accessions = after.get("accessions") or {}
    drafts = after.get("drafts") or {}
    results = after.get("results") or {}

    def _source_requisition(requisition_id, requisition_version):
        return requisitions.get(_version_key(requisition_id, requisition_version))

    accepted_seen: Dict[Tuple[str, int], str] = {}
    for key, accession in accessions.items():
        if key != accession.get("accession_id"):
            raise ValueError(
                "accessions['{}'] is keyed by '{}'; key each accession by its accession_id.".format(
                    key, accession.get("accession_id")
                )
            )
        source = _source_requisition(accession.get("requisition_id"), accession.get("requisition_version"))
        if source is None:
            raise ValueError(
                "accession {} cites requisition {} version {} which is not stored; import that "
                "requisition version first.".format(
                    key, accession.get("requisition_id"), accession.get("requisition_version")
                )
            )
        if accession.get("specimen_type") != source.get("specimen_type"):
            raise ValueError(
                "accession {} specimen_type '{}' must equal requisition {} version {} specimen_type '{}'.".format(
                    key,
                    accession.get("specimen_type"),
                    accession.get("requisition_id"),
                    accession.get("requisition_version"),
                    source.get("specimen_type"),
                )
            )
        if accession.get("collection_date") != source.get("collection_date"):
            raise ValueError(
                "accession {} collection_date '{}' must equal requisition {} version {} collection_date '{}'.".format(
                    key,
                    accession.get("collection_date"),
                    accession.get("requisition_id"),
                    accession.get("requisition_version"),
                    source.get("collection_date"),
                )
            )
        if accession.get("status") == "ACCEPTED":
            slot = (accession.get("requisition_id"), accession.get("requisition_version"))
            if slot in accepted_seen:
                raise ValueError(
                    "accession {} is a second ACCEPTED accession for requisition {} version {}; keep {} "
                    "accepted, reject or void the duplicate, or accession a different requisition version.".format(
                        key, slot[0], slot[1], accepted_seen[slot]
                    )
                )
            accepted_seen[slot] = key

    for key, draft in drafts.items():
        if key != draft.get("draft_id"):
            raise ValueError(
                "drafts['{}'] is keyed by '{}'; key each draft by its draft_id.".format(key, draft.get("draft_id"))
            )
        accession = accessions.get(draft.get("accession_id"))
        if accession is None:
            raise ValueError(
                "draft {} cites accession {} which is not stored; drafts require an existing accession.".format(
                    key, draft.get("accession_id")
                )
            )
        if accession.get("status") != "ACCEPTED":
            raise ValueError(
                "draft {} cites accession {} with status '{}'; drafts require an ACCEPTED accession.".format(
                    key, draft.get("accession_id"), accession.get("status")
                )
            )
        kind = draft.get("draft_kind")
        if kind == "FIRST_RELEASE" and draft.get("result_id"):
            raise ValueError(
                "draft {} is FIRST_RELEASE so result_id must be '', not '{}'.".format(key, draft.get("result_id"))
            )
        if kind == "CORRECTION":
            target = draft.get("result_id")
            versions = sorted(
                [row for row in results.values() if row.get("result_id") == target],
                key=lambda row: row.get("result_version") or 0,
            )
            if not versions:
                raise ValueError(
                    "draft {} is CORRECTION so result_id '{}' must name a released result; release it with "
                    "export_lab_result first.".format(key, target)
                )
            if versions[-1].get("status") == "VOID":
                raise ValueError(
                    "draft {} targets result {} whose current version is VOID; a voided result is terminal.".format(
                        key, target
                    )
                )

    chains: Dict[str, List[dict]] = {}
    for key, result in results.items():
        expected_key = _version_key(result.get("result_id"), result.get("result_version"))
        if key != expected_key:
            raise ValueError(
                "results['{}'] must be keyed as '{}' (result_id#result_version).".format(key, expected_key)
            )
        accession = accessions.get(result.get("accession_id"))
        if accession is None:
            raise ValueError(
                "result {} cites accession {} which is not stored.".format(key, result.get("accession_id"))
            )
        if result.get("requisition_id") != accession.get("requisition_id"):
            raise ValueError(
                "result {} requisition_id '{}' must equal accession {} requisition_id '{}'.".format(
                    key, result.get("requisition_id"), accession.get("accession_id"), accession.get("requisition_id")
                )
            )
        source = _source_requisition(accession.get("requisition_id"), accession.get("requisition_version"))
        if source is None:
            raise ValueError(
                "result {} cites accession {} whose requisition {} version {} is not stored.".format(
                    key,
                    accession.get("accession_id"),
                    accession.get("requisition_id"),
                    accession.get("requisition_version"),
                )
            )
        for field in ("protocol_id", "protocol_version", "subject_id"):
            if result.get(field) != source.get(field):
                raise ValueError(
                    "result {} {} '{}' must equal the accessioned requisition value '{}'.".format(
                        key, field, result.get(field), source.get(field)
                    )
                )
        chains.setdefault(result.get("result_id"), []).append(result)

    for result_id, rows in chains.items():
        rows.sort(key=lambda row: row.get("result_version") or 0)
        versions = [row.get("result_version") for row in rows]
        if versions != list(range(1, len(rows) + 1)):
            raise ValueError(
                "result {} versions {} must be contiguous from 1; store each version exactly once.".format(
                    result_id, versions
                )
            )
        if rows[0].get("status") != "FINAL":
            raise ValueError(
                "result {} version 1 status '{}' must be FINAL.".format(result_id, rows[0].get("status"))
            )
        for previous, current in zip(rows, rows[1:]):
            if previous.get("status") == "VOID":
                raise ValueError(
                    "result {} version {} is VOID and terminal; version {} may not follow it.".format(
                        result_id, previous.get("result_version"), current.get("result_version")
                    )
                )
            if current.get("status") not in ("CORRECTED", "VOID"):
                raise ValueError(
                    "result {} version {} status '{}' must be CORRECTED or VOID.".format(
                        result_id, current.get("result_version"), current.get("status")
                    )
                )


DATABASE_SCHEMA = [
    RequisitionVersion,
    SpecimenAccession,
    ResultDraft,
    LabResultVersion,
    TestCatalogEntry,
    LabIdentity,
    NorthRiverCentralLabModel,
]


# ---------------------------------------------------------------- serializers


def _wire_requisition(row: RequisitionVersion) -> dict:
    return {
        "requisition_id": row.requisition_id,
        "requisition_version": row.requisition_version,
        "protocol_id": row.protocol_id,
        "protocol_version": row.protocol_version,
        "site_id": row.site_id,
        "subject_id": row.subject_id,
        "visit_code": row.visit_code,
        "collection_date": row.collection_date,
        "specimen_type": row.specimen_type,
        "test_codes": list(row.test_codes),
        "status": row.status,
    }


def _accession_view(row: SpecimenAccession) -> dict:
    return {
        "accession_id": row.accession_id,
        "requisition_id": row.requisition_id,
        "requisition_version": row.requisition_version,
        "specimen_type": row.specimen_type,
        "collection_date": row.collection_date,
        "received_at": row.received_at,
        "accessioned_at": row.accessioned_at,
        "status": row.status,
        "rejection_reason": row.rejection_reason,
        "disposition_note": row.disposition_note,
        "void_reason": row.void_reason,
        "specimen_type_deviations": list(row.specimen_type_deviations),
    }


def _draft_view(row: ResultDraft) -> dict:
    return {
        "draft_id": row.draft_id,
        "result_id": row.result_id,
        "accession_id": row.accession_id,
        "test_code": row.test_code,
        "value": row.value,
        "unit": row.unit,
        "reference_range": row.reference_range,
        "collected_at": row.collected_at,
        "draft_kind": row.draft_kind,
    }


def _wire_result(row: LabResultVersion) -> dict:
    return {
        "result_id": row.result_id,
        "result_version": row.result_version,
        "requisition_id": row.requisition_id,
        "protocol_id": row.protocol_id,
        "protocol_version": row.protocol_version,
        "subject_id": row.subject_id,
        "test_code": row.test_code,
        "value": row.value,
        "unit": row.unit,
        "reference_range": row.reference_range,
        "collected_at": row.collected_at,
        "resulted_at": row.resulted_at,
        "status": row.status,
    }


def _result_view(row: LabResultVersion) -> dict:
    view = _wire_result(row)
    view["accession_id"] = row.accession_id
    view["reason"] = row.reason
    return view


# ---------------------------------------------------------------- environment


class NorthRiverCentralLab:
    """Laboratory manager console for NorthRiver Central Laboratory (CLB-RB-01)."""

    def __init__(self, config: dict):
        self.config = NorthRiverCentralLabModel(**config)

    # ------------------------------------------------------------- internals

    def _now(self) -> datetime:
        return _parse_instant(self.config.current_time, "current_time")

    def _requisition_versions(self, requisition_id: str) -> List[RequisitionVersion]:
        rows = [row for row in self.config.requisitions.values() if row.requisition_id == requisition_id]
        rows.sort(key=lambda row: row.requisition_version)
        return rows

    def _current_requisition(self, requisition_id: str) -> RequisitionVersion:
        rows = self._requisition_versions(requisition_id)
        if not rows:
            raise _Refusal(
                "REQUISITION_NOT_FOUND",
                "Requisition {} has not been received; import it with import_lab_requisition first.".format(
                    requisition_id
                ),
                "requisition_id",
            )
        return rows[-1]

    def _accessioned_requisition(self, accession: SpecimenAccession) -> RequisitionVersion:
        source = self.config.requisitions.get(
            _version_key(accession.requisition_id, accession.requisition_version)
        )
        if source is None:
            raise _Refusal(
                "REQUISITION_NOT_FOUND",
                "Accession {} cites requisition {} version {} which is no longer stored.".format(
                    accession.accession_id, accession.requisition_id, accession.requisition_version
                ),
                "accession_id",
            )
        return source

    def _result_versions(self, result_id: str) -> List[LabResultVersion]:
        rows = [row for row in self.config.results.values() if row.result_id == result_id]
        rows.sort(key=lambda row: row.result_version)
        return rows

    def _current_result(self, result_id: str) -> LabResultVersion:
        rows = self._result_versions(result_id)
        if not rows:
            raise _Refusal(
                "RESULT_NOT_FOUND",
                "Result {} has not been released; use list_results to find a released result_id.".format(result_id),
                "result_id",
            )
        return rows[-1]

    def _accession(self, accession_id: str) -> SpecimenAccession:
        accession = self.config.accessions.get(accession_id)
        if accession is None:
            raise _Refusal(
                "ACCESSION_NOT_FOUND",
                "Accession {} does not exist; use list_accessions to find an accession_id.".format(accession_id),
                "accession_id",
            )
        return accession

    def _collected_instant(self, collected_at: object, accession: SpecimenAccession) -> Tuple[str, datetime]:
        text = collected_at.strip() if isinstance(collected_at, str) else collected_at
        instant = _parse_instant(text, "collected_at")
        if instant > self._now():
            raise _Refusal(
                "INVALID_COLLECTED_AT",
                "collected_at '{}' is later than the current instant {}.".format(text, self.config.current_time),
                "collected_at",
            )
        collection_date = _parse_calendar_date(accession.collection_date, "collection_date")
        if _ny_date(instant) != collection_date:
            raise _Refusal(
                "INVALID_COLLECTED_AT",
                "collected_at '{}' falls on {} in America/New_York but accession {} collection_date is {}; "
                "supply a UTC instant on that local date.".format(
                    text, _ny_date(instant).isoformat(), accession.accession_id, collection_date.isoformat()
                ),
                "collected_at",
            )
        return text, instant

    def _resolve_resulted_at(self, resulted_at: Optional[str], lower_bounds: List[Tuple[str, str]]) -> str:
        now = self._now()
        if resulted_at is None:
            text = self.config.current_time
            instant = now
        else:
            text = _require_text(resulted_at, "resulted_at").strip()
            instant = _parse_instant(text, "resulted_at")
        if instant > now:
            raise _Refusal(
                "INVALID_RESULTED_AT",
                "resulted_at '{}' is later than the current instant {}.".format(text, self.config.current_time),
                "resulted_at",
            )
        for label, bound_text in lower_bounds:
            bound = _parse_instant(bound_text, label)
            if instant < bound:
                raise _Refusal(
                    "INVALID_RESULTED_AT",
                    "resulted_at '{}' precedes {} '{}'; report at or after that instant.".format(text, label, bound_text),
                    "resulted_at",
                )
        return text

    # --------------------------------------------------------------- imports

    @tool
    def import_lab_requisition(
        self,
        requisition_id: str,
        requisition_version: int,
        protocol_id: str,
        protocol_version: int,
        site_id: str,
        subject_id: str,
        visit_code: str,
        collection_date: str,
        specimen_type: str,
        test_codes: List[str],
        status: str,
    ) -> dict:
        """Receive one version of a site-produced lab requisition into laboratory custody.

        Args:
            requisition_id: Peer-owned requisition business ID shared by all versions, e.g. "LAB-2026-0091".
            requisition_version: Positive integer version; the highest stored version becomes current.
            protocol_id: Protocol business ID, e.g. "ONC-2026-014".
            protocol_version: Positive protocol version cited by this requisition version.
            site_id: Site business ID, e.g. "SITE-RB-03".
            subject_id: Subject business ID, e.g. "SUB-0007".
            visit_code: Visit code, e.g. "V2".
            collection_date: Collection date in America/New_York as "YYYY-MM-DD".
            specimen_type: One of SERUM, PLASMA, WHOLE_BLOOD, URINE, TISSUE.
            test_codes: Ordered test codes, each CBC, CMP or CA125; an empty list is allowed.
            status: SUBMITTED (actionable) or CANCELLED.

        Returns:
            The stored record with the same 11 wire keys and values. Re-importing an identical version returns
            DUPLICATE_IMPORT; re-importing the same version with different values returns VERSION_CONFLICT; both
            write nothing.
        """
        try:
            _require_text(requisition_id, "requisition_id")
            _require_int(requisition_version, "requisition_version", 1)
            _require_text(protocol_id, "protocol_id")
            _require_int(protocol_version, "protocol_version", 1)
            _require_text(site_id, "site_id")
            _require_text(subject_id, "subject_id")
            _require_text(visit_code, "visit_code")
            parsed_date = _parse_calendar_date(collection_date, "collection_date")
            if not isinstance(specimen_type, str) or specimen_type not in SPECIMEN_TYPES:
                raise _Refusal(
                    "INVALID_SPECIMEN_TYPE",
                    "specimen_type '{}' is not one of SERUM, PLASMA, WHOLE_BLOOD, URINE, TISSUE.".format(specimen_type),
                    "specimen_type",
                )
            if not isinstance(test_codes, list):
                raise _Refusal(
                    "INVALID_ARGUMENT",
                    "test_codes must be a list of test codes drawn from CBC, CMP, CA125; an empty list is allowed.",
                    "test_codes",
                )
            codes: List[str] = []
            for item in test_codes:
                if not isinstance(item, str) or item not in TEST_CODES:
                    raise _Refusal(
                        "INVALID_TEST_CODE",
                        "test_codes item '{}' is not one of CBC, CMP, CA125.".format(item),
                        "test_codes",
                    )
                codes.append(item)
            if not isinstance(status, str) or status not in REQUISITION_STATUSES:
                raise _Refusal(
                    "INVALID_ARGUMENT",
                    "status '{}' is not SUBMITTED or CANCELLED.".format(status),
                    "status",
                )

            incoming = RequisitionVersion(
                requisition_id=requisition_id,
                requisition_version=requisition_version,
                protocol_id=protocol_id,
                protocol_version=protocol_version,
                site_id=site_id,
                subject_id=subject_id,
                visit_code=visit_code,
                collection_date=parsed_date.strftime("%Y-%m-%d"),
                specimen_type=specimen_type,
                test_codes=codes,
                status=status,
            )
            key = _version_key(requisition_id, requisition_version)
            existing = self.config.requisitions.get(key)
            if existing is not None:
                if existing == incoming:
                    raise _Refusal(
                        "DUPLICATE_IMPORT",
                        "Requisition {} version {} has already been imported with identical values.".format(
                            requisition_id, requisition_version
                        ),
                        "requisition_version",
                    )
                raise _Refusal(
                    "VERSION_CONFLICT",
                    "Requisition {} version {} is already stored with different values; import a new higher "
                    "requisition_version instead of overwriting version {}.".format(
                        requisition_id, requisition_version, requisition_version
                    ),
                    "requisition_version",
                )
            self.config.requisitions[key] = incoming
            return _wire_requisition(incoming)
        except _Refusal as refusal:
            return refusal.envelope()

    # ------------------------------------------------------------ requisition reads

    @tool
    def list_requisitions(
        self,
        protocol_id: Optional[str] = None,
        site_id: Optional[str] = None,
        subject_id: Optional[str] = None,
        status: Optional[str] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List the current requisition record for each received requisition business ID.

        Args:
            protocol_id: Optional protocol business ID filter, e.g. "ONC-2026-014".
            site_id: Optional site business ID filter, e.g. "SITE-RB-03".
            subject_id: Optional subject business ID filter, e.g. "SUB-0007".
            status: Optional current-version status filter: SUBMITTED or CANCELLED.
            limit: Maximum number of items to return (default 50).
            offset: Number of matching items to skip (default 0).

        Returns:
            An object with items (each carrying all 11 wire requisition keys of its current version), total
            matching current records, limit and offset; items are sorted by requisition_id and unknown filter
            values simply yield an empty page.
        """
        try:
            for field, value in (
                ("protocol_id", protocol_id),
                ("site_id", site_id),
                ("subject_id", subject_id),
                ("status", status),
            ):
                if value is not None:
                    _require_text(value, field)
            page_limit = _require_int(limit, "limit", 0)
            page_offset = _require_int(offset, "offset", 0)

            current: Dict[str, RequisitionVersion] = {}
            for row in self.config.requisitions.values():
                previous = current.get(row.requisition_id)
                if previous is None or row.requisition_version > previous.requisition_version:
                    current[row.requisition_id] = row
            rows = sorted(current.values(), key=lambda row: row.requisition_id)
            if protocol_id is not None:
                rows = [row for row in rows if row.protocol_id == protocol_id]
            if site_id is not None:
                rows = [row for row in rows if row.site_id == site_id]
            if subject_id is not None:
                rows = [row for row in rows if row.subject_id == subject_id]
            if status is not None:
                rows = [row for row in rows if row.status == status]
            page = rows[page_offset: page_offset + page_limit]
            return {
                "items": [_wire_requisition(row) for row in page],
                "total": len(rows),
                "limit": page_limit,
                "offset": page_offset,
            }
        except _Refusal as refusal:
            return refusal.envelope()

    @tool
    def get_requisition(self, requisition_id: str) -> dict:
        """Read one received requisition with every stored version and its current version.

        Args:
            requisition_id: Requisition business ID shared by all versions, e.g. "LAB-2026-0091".

        Returns:
            An object with requisition_id, current_version (the highest requisition_version record) and versions
            (all wire values of every version ascending by requisition_version, each flagged with is_current).
        """
        try:
            _require_text(requisition_id, "requisition_id")
            rows = self._requisition_versions(requisition_id)
            if not rows:
                raise _Refusal(
                    "REQUISITION_NOT_FOUND",
                    "Requisition {} has not been received; import it with import_lab_requisition first.".format(
                        requisition_id
                    ),
                    "requisition_id",
                )
            current = rows[-1]
            versions = []
            for row in rows:
                view = _wire_requisition(row)
                view["is_current"] = row.requisition_version == current.requisition_version
                versions.append(view)
            current_view = _wire_requisition(current)
            current_view["is_current"] = True
            return {
                "requisition_id": requisition_id,
                "current_version": current_view,
                "versions": versions,
            }
        except _Refusal as refusal:
            return refusal.envelope()

    # -------------------------------------------------------------- accessions

    @tool
    def create_accession(self, requisition_id: str, received_at: Optional[str] = None) -> dict:
        """Take specimen custody against the current actionable requisition version.

        Args:
            requisition_id: Received requisition business ID whose current version is accessioned.
            received_at: Optional ISO 8601 UTC custody instant; defaults to the current instant and must not be
                later than it, and its America/New_York date must not precede the requisition collection_date.

        Returns:
            The new accession with accession_id, requisition version, copied specimen facts, received_at,
            accessioned_at, status ACCEPTED, empty rejection/void fields and specimen_type_deviations; refusals
            write nothing.
        """
        try:
            _require_text(requisition_id, "requisition_id")
            current = self._current_requisition(requisition_id)
            if current.status != "SUBMITTED":
                raise _Refusal(
                    "REQUISITION_CANCELLED",
                    "Requisition {} current version {} is CANCELLED; only a SUBMITTED version can be "
                    "accessioned.".format(requisition_id, current.requisition_version),
                    "requisition_id",
                )
            if not current.test_codes:
                raise _Refusal(
                    "NO_TESTS_ORDERED",
                    "Requisition {} version {} orders no test_codes, so no specimen can be accessioned.".format(
                        requisition_id, current.requisition_version
                    ),
                    "requisition_id",
                )
            now = self._now()
            collection_date = _parse_calendar_date(current.collection_date, "collection_date")
            today = _ny_date(now)
            if collection_date > today:
                raise _Refusal(
                    "COLLECTION_DATE_IN_FUTURE",
                    "Requisition {} version {} collection_date {} is later than the current America/New_York date "
                    "{}; accession only after collection.".format(
                        requisition_id, current.requisition_version, collection_date.isoformat(), today.isoformat()
                    ),
                    "collection_date",
                )
            for accession in self.config.accessions.values():
                if (
                    accession.requisition_id == requisition_id
                    and accession.requisition_version == current.requisition_version
                    and accession.status == "ACCEPTED"
                ):
                    raise _Refusal(
                        "ACCESSION_EXISTS",
                        "Accession {} is already ACCEPTED for requisition {} version {}; reject or void it before "
                        "accessioning again.".format(
                            accession.accession_id, requisition_id, current.requisition_version
                        ),
                        "requisition_id",
                    )
            if received_at is None:
                received_text = self.config.current_time
            else:
                received_text = _require_text(received_at, "received_at").strip()
                received_instant = _parse_instant(received_text, "received_at")
                if received_instant > now:
                    raise _Refusal(
                        "INVALID_RECEIVED_AT",
                        "received_at '{}' is later than the current instant {}.".format(
                            received_text, self.config.current_time
                        ),
                        "received_at",
                    )
                if _ny_date(received_instant) < collection_date:
                    raise _Refusal(
                        "INVALID_RECEIVED_AT",
                        "received_at '{}' falls on {} in America/New_York, before collection_date {}.".format(
                            received_text, _ny_date(received_instant).isoformat(), collection_date.isoformat()
                        ),
                        "received_at",
                    )

            deviations: List[str] = []
            for code in current.test_codes:
                if code in deviations:
                    continue
                entry = self.config.test_catalog.get(code)
                if entry is not None and current.specimen_type not in entry.accepted_specimen_types:
                    deviations.append(code)

            accession_id, sequence = _next_serial(
                self.config.accession_seq,
                "ACC",
                _ny_date(now).year,
                set(self.config.accessions.keys()),
            )
            accession = SpecimenAccession(
                accession_id=accession_id,
                requisition_id=current.requisition_id,
                requisition_version=current.requisition_version,
                specimen_type=current.specimen_type,
                collection_date=current.collection_date,
                received_at=received_text,
                accessioned_at=self.config.current_time,
                status="ACCEPTED",
                rejection_reason="",
                disposition_note="",
                void_reason="",
                specimen_type_deviations=deviations,
            )
            self.config.accession_seq = sequence
            self.config.accessions[accession_id] = accession
            return _accession_view(accession)
        except _Refusal as refusal:
            return refusal.envelope()

    @tool
    def reject_accession(self, accession_id: str, reason_code: str, disposition_note: str) -> dict:
        """Reject an accepted specimen for a documented acceptability failure before any testing.

        Args:
            accession_id: Accession to reject, as returned by create_accession.
            reason_code: One of HEMOLYZED, CLOTTED, INSUFFICIENT_VOLUME, UNLABELED, MISLABELED,
                BROKEN_CONTAINER, IMPROPER_TEMPERATURE, STABILITY_EXCEEDED.
            disposition_note: Mandatory text describing the rejection disposition.

        Returns:
            The accession with status REJECTED and its rejection reason and disposition note; the peer
            requisition is unchanged and no result wire is produced. Refusals write nothing.
        """
        try:
            _require_text(accession_id, "accession_id")
            accession = self._accession(accession_id)
            if accession.status != "ACCEPTED":
                raise _Refusal(
                    "INVALID_ACCESSION_STATE",
                    "Accession {} status is {}; only an ACCEPTED accession can be rejected.".format(
                        accession_id, accession.status
                    ),
                    "accession_id",
                )
            if not isinstance(reason_code, str) or reason_code not in REJECTION_CODES:
                raise _Refusal(
                    "INVALID_REASON_CODE",
                    "reason_code '{}' is not one of {}.".format(reason_code, ", ".join(REJECTION_CODES)),
                    "reason_code",
                )
            note = _require_text(disposition_note, "disposition_note", non_empty=True)
            for draft in self.config.drafts.values():
                if draft.accession_id == accession_id:
                    raise _Refusal(
                        "ACCESSION_IN_USE",
                        "Draft {} exists for accession {}; discard or export it before rejecting the "
                        "specimen.".format(draft.draft_id, accession_id),
                        "accession_id",
                    )
            for result in self.config.results.values():
                if result.accession_id == accession_id:
                    raise _Refusal(
                        "ACCESSION_IN_USE",
                        "Result {} is already reported for accession {}; document the problem through the result "
                        "report, not by rejecting the specimen.".format(result.result_id, accession_id),
                        "accession_id",
                    )
            updated = accession.model_copy(
                update={"status": "REJECTED", "rejection_reason": reason_code, "disposition_note": note}
            )
            updated = SpecimenAccession(**updated.model_dump())
            self.config.accessions[accession_id] = updated
            return _accession_view(updated)
        except _Refusal as refusal:
            return refusal.envelope()

    @tool
    def void_accession(self, accession_id: str, reason: str) -> dict:
        """Nullify an accession entered in error while keeping any rejection evidence.

        Args:
            accession_id: Accession to void.
            reason: Mandatory text stating why the accession was entered in error.

        Returns:
            The accession with status VOID and its void_reason, prior rejection fields preserved; open drafts are
            discarded. Refused only while the current highest version of a result_id released for the accession is
            FINAL or CORRECTED; once every such result_id is currently VOID the accession may be voided.
        """
        try:
            _require_text(accession_id, "accession_id")
            accession = self._accession(accession_id)
            if accession.status == "VOID":
                raise _Refusal(
                    "INVALID_ACCESSION_STATE",
                    "Accession {} is already VOID and terminal.".format(accession_id),
                    "accession_id",
                )
            void_reason = _require_text(reason, "reason", non_empty=True)
            current_results: Dict[str, LabResultVersion] = {}
            for result in self.config.results.values():
                if result.accession_id != accession_id:
                    continue
                previous = current_results.get(result.result_id)
                if previous is None or result.result_version > previous.result_version:
                    current_results[result.result_id] = result
            for result_id in sorted(current_results):
                latest = current_results[result_id]
                if latest.status in ("FINAL", "CORRECTED"):
                    raise _Refusal(
                        "ACCESSION_IN_USE",
                        "Result {} current version {} is {} for accession {}; void that result before voiding the "
                        "accession. Voiding the accession is allowed once every result_id for it is currently "
                        "VOID.".format(result_id, latest.result_version, latest.status, accession_id),
                        "accession_id",
                    )
            updated = accession.model_copy(update={"status": "VOID", "void_reason": void_reason})
            updated = SpecimenAccession(**updated.model_dump())
            for draft_id in [
                draft.draft_id for draft in self.config.drafts.values() if draft.accession_id == accession_id
            ]:
                del self.config.drafts[draft_id]
            self.config.accessions[accession_id] = updated
            return _accession_view(updated)
        except _Refusal as refusal:
            return refusal.envelope()

    @tool
    def list_accessions(
        self,
        accession_id: Optional[str] = None,
        requisition_id: Optional[str] = None,
        status: Optional[str] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List specimen accessions with custody, status and pre-analytic deviation details.

        Args:
            accession_id: Optional accession ID filter.
            requisition_id: Optional requisition business ID filter.
            status: Optional accession status filter: ACCEPTED, REJECTED or VOID.
            limit: Maximum number of items to return (default 50).
            offset: Number of matching items to skip (default 0).

        Returns:
            An object with items (accession_id, requisition_id and version, specimen facts, received_at,
            accessioned_at, status, rejection/void detail and specimen_type_deviations), total, limit and offset;
            items are sorted by accession_id.
        """
        try:
            for field, value in (
                ("accession_id", accession_id),
                ("requisition_id", requisition_id),
                ("status", status),
            ):
                if value is not None:
                    _require_text(value, field)
            page_limit = _require_int(limit, "limit", 0)
            page_offset = _require_int(offset, "offset", 0)
            rows = sorted(self.config.accessions.values(), key=lambda row: row.accession_id)
            if accession_id is not None:
                rows = [row for row in rows if row.accession_id == accession_id]
            if requisition_id is not None:
                rows = [row for row in rows if row.requisition_id == requisition_id]
            if status is not None:
                rows = [row for row in rows if row.status == status]
            page = rows[page_offset: page_offset + page_limit]
            return {
                "items": [_accession_view(row) for row in page],
                "total": len(rows),
                "limit": page_limit,
                "offset": page_offset,
            }
        except _Refusal as refusal:
            return refusal.envelope()

    # ------------------------------------------------------------------ drafts

    @tool
    def draft_lab_result(
        self,
        accession_id: str,
        test_code: str,
        value: float,
        collected_at: str,
        unit: Optional[str] = None,
        reference_range: Optional[str] = None,
    ) -> dict:
        """Stage an unsent first-release result for one ordered test code on an accepted accession.

        Args:
            accession_id: ACCEPTED accession supplying the specimen and requisition facts.
            test_code: One of CBC, CMP, CA125; must be ordered on the current requisition version.
            value: Result value as entered; stored without rounding or unit conversion.
            collected_at: ISO 8601 UTC collection event; its America/New_York date must equal the accession
                collection_date and it may not be later than the current instant.
            unit: Optional reporting unit; defaults to the catalog unit for the test code.
            reference_range: Optional reporting interval; defaults to the catalog reference_range.

        Returns:
            The draft with draft_id, empty result_id, accession_id, test_code, value, unit, reference_range,
            collected_at and draft_kind FIRST_RELEASE; nothing is exported until export_lab_result is called.
        """
        try:
            _require_text(accession_id, "accession_id")
            accession = self._accession(accession_id)
            if accession.status != "ACCEPTED":
                raise _Refusal(
                    "ACCESSION_NOT_ACCEPTED",
                    "Accession {} status is {}; results can only be drafted from an ACCEPTED accession.".format(
                        accession_id, accession.status
                    ),
                    "accession_id",
                )
            if not isinstance(test_code, str) or test_code not in TEST_CODES:
                raise _Refusal(
                    "INVALID_TEST_CODE",
                    "test_code '{}' is not one of CBC, CMP, CA125.".format(test_code),
                    "test_code",
                )
            current = self._current_requisition(accession.requisition_id)
            if test_code not in current.test_codes:
                raise _Refusal(
                    "TEST_NOT_ORDERED",
                    "Requisition {} current version {} orders {}; {} cannot be reported.".format(
                        accession.requisition_id,
                        current.requisition_version,
                        ", ".join(current.test_codes) if current.test_codes else "no test_codes",
                        test_code,
                    ),
                    "test_code",
                )
            for result in self.config.results.values():
                if result.accession_id == accession_id and result.test_code == test_code:
                    raise _Refusal(
                        "RESULT_EXISTS",
                        "Result {} already exists for accession {} test_code {}; use draft_result_correction "
                        "for a correction.".format(result.result_id, accession_id, test_code),
                        "test_code",
                    )
            for draft in self.config.drafts.values():
                if draft.accession_id == accession_id and draft.test_code == test_code:
                    raise _Refusal(
                        "DRAFT_EXISTS",
                        "Draft {} is already open for accession {} test_code {}; update or discard it "
                        "first.".format(draft.draft_id, accession_id, test_code),
                        "test_code",
                    )
            number = _require_number(value, "value")
            collected_text, _ = self._collected_instant(collected_at, accession)
            catalog = self.config.test_catalog[test_code]
            if unit is None:
                unit_text = catalog.unit
            else:
                unit_text = _require_text(unit, "unit", non_empty=True)
            if reference_range is None:
                range_text = catalog.reference_range
            else:
                range_text = _require_text(reference_range, "reference_range", non_empty=True)

            draft_id, sequence = _next_serial(
                self.config.draft_seq,
                "DRF",
                _ny_date(self._now()).year,
                set(self.config.drafts.keys()),
            )
            draft = ResultDraft(
                draft_id=draft_id,
                result_id="",
                accession_id=accession_id,
                test_code=test_code,
                value=number,
                unit=unit_text,
                reference_range=range_text,
                collected_at=collected_text,
                draft_kind="FIRST_RELEASE",
            )
            self.config.draft_seq = sequence
            self.config.drafts[draft_id] = draft
            return _draft_view(draft)
        except _Refusal as refusal:
            return refusal.envelope()

    @tool
    def draft_result_correction(
        self,
        result_id: str,
        value: float,
        unit: Optional[str] = None,
        reference_range: Optional[str] = None,
        collected_at: Optional[str] = None,
    ) -> dict:
        """Stage an unsent correction for a released result, preserving its collection event by default.

        Args:
            result_id: Released result whose current version is FINAL or CORRECTED.
            value: Corrected result value; stored without rounding.
            unit: Optional corrected unit; defaults to the current version's unit.
            reference_range: Optional corrected interval; defaults to the current version's reference_range.
            collected_at: Optional corrected collection event for a wrong event time; defaults to the current
                version's collected_at and must keep the accession collection_date in America/New_York.

        Returns:
            The correction draft with its draft_id, the target result_id, accession_id, test_code, corrected
            values and draft_kind CORRECTION; no result version changes until export_lab_result is called.
        """
        try:
            _require_text(result_id, "result_id")
            latest = self._current_result(result_id)
            if latest.status == "VOID":
                raise _Refusal(
                    "RESULT_ALREADY_VOID",
                    "Result {} current version {} is VOID and terminal; a voided result cannot be "
                    "corrected.".format(result_id, latest.result_version),
                    "result_id",
                )
            if latest.status not in ("FINAL", "CORRECTED"):
                raise _Refusal(
                    "INVALID_RESULT_STATE",
                    "Result {} current version status is {}; corrections require FINAL or CORRECTED.".format(
                        result_id, latest.status
                    ),
                    "result_id",
                )
            accession = self._accession(latest.accession_id)
            if accession.status != "ACCEPTED":
                raise _Refusal(
                    "ACCESSION_NOT_ACCEPTED",
                    "Accession {} status is {}; corrections require an ACCEPTED accession.".format(
                        accession.accession_id, accession.status
                    ),
                    "result_id",
                )
            for draft in self.config.drafts.values():
                if draft.result_id == result_id:
                    raise _Refusal(
                        "DRAFT_EXISTS",
                        "Draft {} is already open for result {}; update, export or discard it first.".format(
                            draft.draft_id, result_id
                        ),
                        "result_id",
                    )
            number = _require_number(value, "value")
            if unit is None:
                unit_text = latest.unit
            else:
                unit_text = _require_text(unit, "unit", non_empty=True)
            if reference_range is None:
                range_text = latest.reference_range
            else:
                range_text = _require_text(reference_range, "reference_range", non_empty=True)
            if collected_at is None:
                collected_text = latest.collected_at
            else:
                collected_text, _ = self._collected_instant(collected_at, accession)

            draft_id, sequence = _next_serial(
                self.config.draft_seq,
                "DRF",
                _ny_date(self._now()).year,
                set(self.config.drafts.keys()),
            )
            draft = ResultDraft(
                draft_id=draft_id,
                result_id=result_id,
                accession_id=accession.accession_id,
                test_code=latest.test_code,
                value=number,
                unit=unit_text,
                reference_range=range_text,
                collected_at=collected_text,
                draft_kind="CORRECTION",
            )
            self.config.draft_seq = sequence
            self.config.drafts[draft_id] = draft
            return _draft_view(draft)
        except _Refusal as refusal:
            return refusal.envelope()

    @tool
    def update_result_draft(
        self,
        draft_id: str,
        value: Optional[float] = None,
        unit: Optional[str] = None,
        reference_range: Optional[str] = None,
        collected_at: Optional[str] = None,
    ) -> dict:
        """Edit an unsent draft before export; no recipient sees the change.

        Args:
            draft_id: Open draft to update, as returned by draft_lab_result or draft_result_correction.
            value: Optional replacement result value; stored without rounding.
            unit: Optional replacement reporting unit; must be non-empty.
            reference_range: Optional replacement reporting interval; must be non-empty.
            collected_at: Optional replacement collection event; must stay at or before the current instant and
                keep the accession collection_date in America/New_York.

        Returns:
            The updated draft with draft_id, result_id, accession_id, test_code, value, unit, reference_range,
            collected_at and draft_kind. Refusals for unknown drafts, stale targets or invalid values write nothing.
        """
        try:
            _require_text(draft_id, "draft_id")
            draft = self.config.drafts.get(draft_id)
            if draft is None:
                raise _Refusal(
                    "DRAFT_NOT_FOUND",
                    "Draft {} does not exist; use list_result_drafts to find an open draft_id.".format(draft_id),
                    "draft_id",
                )
            if value is None and unit is None and reference_range is None and collected_at is None:
                raise _Refusal(
                    "INVALID_ARGUMENT",
                    "Supplying no change; pass at least one of value, unit, reference_range or collected_at.",
                    "draft_id",
                )
            accession = self._accession(draft.accession_id)
            if accession.status != "ACCEPTED":
                raise _Refusal(
                    "ACCESSION_NOT_ACCEPTED",
                    "Accession {} status is {}; drafts require an ACCEPTED accession.".format(
                        accession.accession_id, accession.status
                    ),
                    "draft_id",
                )
            if draft.draft_kind == "FIRST_RELEASE":
                for result in self.config.results.values():
                    if result.accession_id == draft.accession_id and result.test_code == draft.test_code:
                        raise _Refusal(
                            "RESULT_EXISTS",
                            "Result {} already exists for accession {} test_code {}, so draft {} is stale; discard "
                            "it.".format(result.result_id, draft.accession_id, draft.test_code, draft_id),
                            "draft_id",
                        )
            else:
                latest = self._current_result(draft.result_id)
                if latest.status == "VOID":
                    raise _Refusal(
                        "RESULT_ALREADY_VOID",
                        "Result {} current version is VOID, so correction draft {} is stale; discard it.".format(
                            draft.result_id, draft_id
                        ),
                        "draft_id",
                    )
            updates = {}
            if value is not None:
                updates["value"] = _require_number(value, "value")
            if unit is not None:
                updates["unit"] = _require_text(unit, "unit", non_empty=True)
            if reference_range is not None:
                updates["reference_range"] = _require_text(reference_range, "reference_range", non_empty=True)
            if collected_at is not None:
                collected_text, _ = self._collected_instant(collected_at, accession)
                updates["collected_at"] = collected_text
            updated = draft.model_copy(update=updates)
            updated = ResultDraft(**updated.model_dump())
            self.config.drafts[draft_id] = updated
            return _draft_view(updated)
        except _Refusal as refusal:
            return refusal.envelope()

    @tool
    def discard_result_draft(self, draft_id: str) -> dict:
        """Discard an unsent draft without creating a result version or a wire record.

        Args:
            draft_id: Open draft to discard.

        Returns:
            An object with the discarded draft_id and discarded true. Unknown draft_ids are refused and nothing
            changes; discarding never consumes a result_id.
        """
        try:
            _require_text(draft_id, "draft_id")
            if draft_id not in self.config.drafts:
                raise _Refusal(
                    "DRAFT_NOT_FOUND",
                    "Draft {} does not exist; use list_result_drafts to find an open draft_id.".format(draft_id),
                    "draft_id",
                )
            del self.config.drafts[draft_id]
            return {"draft_id": draft_id, "discarded": True}
        except _Refusal as refusal:
            return refusal.envelope()

    @tool
    def list_result_drafts(
        self,
        accession_id: Optional[str] = None,
        result_id: Optional[str] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List open unsent result drafts so they can be edited, discarded or exported.

        Args:
            accession_id: Optional accession ID filter.
            result_id: Optional target result ID filter; pass "" to match first-release drafts.
            limit: Maximum number of items to return (default 50).
            offset: Number of matching items to skip (default 0).

        Returns:
            An object with items (draft_id, result_id, accession_id, test_code, value, unit, reference_range,
            collected_at, draft_kind), total, limit and offset; items are sorted by draft_id.
        """
        try:
            for field, value in (("accession_id", accession_id), ("result_id", result_id)):
                if value is not None:
                    _require_text(value, field)
            page_limit = _require_int(limit, "limit", 0)
            page_offset = _require_int(offset, "offset", 0)
            rows = sorted(self.config.drafts.values(), key=lambda row: row.draft_id)
            if accession_id is not None:
                rows = [row for row in rows if row.accession_id == accession_id]
            if result_id is not None:
                rows = [row for row in rows if row.result_id == result_id]
            page = rows[page_offset: page_offset + page_limit]
            return {
                "items": [_draft_view(row) for row in page],
                "total": len(rows),
                "limit": page_limit,
                "offset": page_offset,
            }
        except _Refusal as refusal:
            return refusal.envelope()

    # ----------------------------------------------------------------- exports

    @tool
    def export_lab_result(
        self,
        status: Literal["FINAL", "CORRECTED", "VOID"],
        draft_id: Optional[str] = None,
        result_id: Optional[str] = None,
        reason: Optional[str] = None,
        resulted_at: Optional[str] = None,
    ) -> dict:
        """Release or amend a lab result through the result wire as FINAL, CORRECTED or VOID.

        Args:
            status: Requested transition: FINAL (from a FIRST_RELEASE draft), CORRECTED (from a CORRECTION
                draft naming an existing result_id) or VOID (terminal, naming an existing result_id).
            draft_id: Required for FINAL and CORRECTED; must be omitted for VOID.
            result_id: Required for CORRECTED and VOID; must be omitted for FINAL, which allocates a new one.
            reason: Required non-empty local reason for CORRECTED and VOID; must be omitted for FINAL.
            resulted_at: Optional ISO 8601 UTC report time; defaults to the current instant and may not precede
                collected_at, the accession receipt, or the prior version's resulted_at.

        Returns:
            The released wire record with exactly the 13 keys result_id, result_version, requisition_id,
            protocol_id, protocol_version, subject_id, test_code, value, unit, reference_range, collected_at,
            resulted_at and status. A FINAL or CORRECTED export consumes its draft; a VOID discards any open
            correction draft for that result because a voided result is terminal. Refusals write no version and
            delete no draft.
        """
        try:
            if not isinstance(status, str) or status not in RESULT_STATUSES:
                raise _Refusal(
                    "INVALID_ARGUMENT",
                    "status '{}' is not FINAL, CORRECTED or VOID.".format(status),
                    "status",
                )

            if status == "FINAL":
                if draft_id is None:
                    raise _Refusal(
                        "INVALID_ARGUMENT",
                        "draft_id is required for a FINAL export; create one with draft_lab_result.",
                        "draft_id",
                    )
                _require_text(draft_id, "draft_id")
                if result_id is not None:
                    raise _Refusal(
                        "INVALID_ARGUMENT",
                        "result_id must be omitted for a FINAL export; the first release allocates a new result_id.",
                        "result_id",
                    )
                if reason is not None:
                    raise _Refusal(
                        "INVALID_ARGUMENT",
                        "reason must be omitted for a FINAL export; reasons apply to CORRECTED and VOID.",
                        "reason",
                    )
                draft = self.config.drafts.get(draft_id)
                if draft is None:
                    raise _Refusal(
                        "DRAFT_NOT_FOUND",
                        "Draft {} does not exist; use list_result_drafts to find an open draft_id.".format(draft_id),
                        "draft_id",
                    )
                if draft.draft_kind != "FIRST_RELEASE":
                    raise _Refusal(
                        "INVALID_DRAFT_KIND",
                        "Draft {} is a CORRECTION draft; export it with status CORRECTED and its result_id.".format(
                            draft_id
                        ),
                        "draft_id",
                    )
                accession = self._accession(draft.accession_id)
                if accession.status != "ACCEPTED":
                    raise _Refusal(
                        "ACCESSION_NOT_ACCEPTED",
                        "Accession {} status is {}; a FINAL result requires an ACCEPTED accession.".format(
                            accession.accession_id, accession.status
                        ),
                        "accession_id",
                    )
                for result in self.config.results.values():
                    if result.accession_id == accession.accession_id and result.test_code == draft.test_code:
                        raise _Refusal(
                            "RESULT_EXISTS",
                            "Result {} already exists for accession {} test_code {}; correct or void it instead of "
                            "releasing another FINAL.".format(
                                result.result_id, accession.accession_id, draft.test_code
                            ),
                            "draft_id",
                        )
                current = self._current_requisition(accession.requisition_id)
                if current.status != "SUBMITTED":
                    raise _Refusal(
                        "REQUISITION_CANCELLED",
                        "Requisition {} current version {} is CANCELLED; no new FINAL result may be exported.".format(
                            accession.requisition_id, current.requisition_version
                        ),
                        "requisition_id",
                    )
                if draft.test_code not in current.test_codes:
                    raise _Refusal(
                        "TEST_NOT_ORDERED",
                        "Requisition {} current version {} no longer orders {}; a FINAL result cannot be "
                        "exported.".format(accession.requisition_id, current.requisition_version, draft.test_code),
                        "test_code",
                    )
                source = self._accessioned_requisition(accession)
                resulted_text = self._resolve_resulted_at(
                    resulted_at,
                    [
                        ("collected_at", draft.collected_at),
                        ("accession received_at", accession.received_at),
                        ("accession accessioned_at", accession.accessioned_at),
                    ],
                )
                new_result_id, sequence = _next_serial(
                    self.config.result_seq,
                    "LR",
                    _ny_date(self._now()).year,
                    {row.result_id for row in self.config.results.values()},
                )
                released = LabResultVersion(
                    result_id=new_result_id,
                    result_version=1,
                    requisition_id=source.requisition_id,
                    protocol_id=source.protocol_id,
                    protocol_version=source.protocol_version,
                    subject_id=source.subject_id,
                    test_code=draft.test_code,
                    value=draft.value,
                    unit=draft.unit,
                    reference_range=draft.reference_range,
                    collected_at=draft.collected_at,
                    resulted_at=resulted_text,
                    status="FINAL",
                    accession_id=accession.accession_id,
                    reason="",
                )
                self.config.result_seq = sequence
                self.config.results[_version_key(new_result_id, 1)] = released
                del self.config.drafts[draft_id]
                return _wire_result(released)

            if status == "CORRECTED":
                if draft_id is None or not isinstance(draft_id, str):
                    raise _Refusal(
                        "INVALID_ARGUMENT",
                        "draft_id is required for a CORRECTED export; create one with draft_result_correction.",
                        "draft_id",
                    )
                if result_id is None or not isinstance(result_id, str):
                    raise _Refusal(
                        "INVALID_ARGUMENT",
                        "result_id is required for a CORRECTED export and must match the correction draft.",
                        "result_id",
                    )
                if reason is None:
                    raise _Refusal(
                        "INVALID_ARGUMENT",
                        "reason is required for a CORRECTED export and must be non-empty.",
                        "reason",
                    )
                reason_text = _require_text(reason, "reason", non_empty=True)
                draft = self.config.drafts.get(draft_id)
                if draft is None:
                    raise _Refusal(
                        "DRAFT_NOT_FOUND",
                        "Draft {} does not exist; use list_result_drafts to find an open draft_id.".format(draft_id),
                        "draft_id",
                    )
                if draft.draft_kind != "CORRECTION":
                    raise _Refusal(
                        "INVALID_DRAFT_KIND",
                        "Draft {} is a FIRST_RELEASE draft; export it with status FINAL.".format(draft_id),
                        "draft_id",
                    )
                if draft.result_id != result_id:
                    raise _Refusal(
                        "INVALID_DRAFT_KIND",
                        "Draft {} corrects result {} but result_id {} was supplied; pass the draft's result_id.".format(
                            draft_id, draft.result_id, result_id
                        ),
                        "result_id",
                    )
                latest = self._current_result(result_id)
                if latest.status == "VOID":
                    raise _Refusal(
                        "RESULT_ALREADY_VOID",
                        "Result {} current version {} is VOID and terminal; no correction may follow.".format(
                            result_id, latest.result_version
                        ),
                        "result_id",
                    )
                if latest.status not in ("FINAL", "CORRECTED"):
                    raise _Refusal(
                        "INVALID_RESULT_STATE",
                        "Result {} current version status is {}; corrections require FINAL or CORRECTED.".format(
                            result_id, latest.status
                        ),
                        "result_id",
                    )
                if latest.test_code != draft.test_code:
                    raise _Refusal(
                        "INVALID_DRAFT_KIND",
                        "Draft {} reports test_code {} but result {} reports {}; a wrong test code is corrected by "
                        "voiding and releasing a new result.".format(
                            draft_id, draft.test_code, result_id, latest.test_code
                        ),
                        "test_code",
                    )
                accession = self._accession(latest.accession_id)
                if accession.status != "ACCEPTED":
                    raise _Refusal(
                        "ACCESSION_NOT_ACCEPTED",
                        "Accession {} status is {}; a CORRECTED result requires an ACCEPTED accession.".format(
                            accession.accession_id, accession.status
                        ),
                        "accession_id",
                    )
                current = self._current_requisition(accession.requisition_id)
                if current.status != "SUBMITTED":
                    raise _Refusal(
                        "REQUISITION_CANCELLED",
                        "Requisition {} current version {} is CANCELLED; no new CORRECTED result may be "
                        "exported.".format(accession.requisition_id, current.requisition_version),
                        "requisition_id",
                    )
                if draft.test_code not in current.test_codes:
                    raise _Refusal(
                        "TEST_NOT_ORDERED",
                        "Requisition {} current version {} no longer orders {}; a CORRECTED result cannot be "
                        "exported.".format(accession.requisition_id, current.requisition_version, draft.test_code),
                        "test_code",
                    )
                source = self._accessioned_requisition(accession)
                resulted_text = self._resolve_resulted_at(
                    resulted_at,
                    [
                        ("collected_at", draft.collected_at),
                        ("accession received_at", accession.received_at),
                        ("accession accessioned_at", accession.accessioned_at),
                        ("result version {} resulted_at".format(latest.result_version), latest.resulted_at),
                    ],
                )
                version = latest.result_version + 1
                released = LabResultVersion(
                    result_id=result_id,
                    result_version=version,
                    requisition_id=source.requisition_id,
                    protocol_id=source.protocol_id,
                    protocol_version=source.protocol_version,
                    subject_id=source.subject_id,
                    test_code=draft.test_code,
                    value=draft.value,
                    unit=draft.unit,
                    reference_range=draft.reference_range,
                    collected_at=draft.collected_at,
                    resulted_at=resulted_text,
                    status="CORRECTED",
                    accession_id=accession.accession_id,
                    reason=reason_text,
                )
                self.config.results[_version_key(result_id, version)] = released
                del self.config.drafts[draft_id]
                return _wire_result(released)

            if draft_id is not None:
                raise _Refusal(
                    "INVALID_ARGUMENT",
                    "draft_id must be omitted for a VOID export; a void adds a terminal version to an existing "
                    "result_id.",
                    "draft_id",
                )
            if result_id is None or not isinstance(result_id, str):
                raise _Refusal(
                    "INVALID_ARGUMENT",
                    "result_id is required for a VOID export.",
                    "result_id",
                )
            if reason is None:
                raise _Refusal(
                    "INVALID_ARGUMENT",
                    "reason is required for a VOID export and must be non-empty.",
                    "reason",
                )
            reason_text = _require_text(reason, "reason", non_empty=True)
            latest = self._current_result(result_id)
            if latest.status == "VOID":
                raise _Refusal(
                    "RESULT_ALREADY_VOID",
                    "Result {} current version {} is VOID and terminal; it cannot be voided again.".format(
                        result_id, latest.result_version
                    ),
                    "result_id",
                )
            if latest.status not in ("FINAL", "CORRECTED"):
                raise _Refusal(
                    "INVALID_RESULT_STATE",
                    "Result {} current version status is {}; a VOID version requires a prior FINAL or CORRECTED "
                    "release.".format(result_id, latest.status),
                    "result_id",
                )
            accession = self._accession(latest.accession_id)
            resulted_text = self._resolve_resulted_at(
                resulted_at,
                [
                    ("collected_at", latest.collected_at),
                    ("accession received_at", accession.received_at),
                    ("accession accessioned_at", accession.accessioned_at),
                    ("result version {} resulted_at".format(latest.result_version), latest.resulted_at),
                ],
            )
            version = latest.result_version + 1
            voided = LabResultVersion(
                result_id=latest.result_id,
                result_version=version,
                requisition_id=latest.requisition_id,
                protocol_id=latest.protocol_id,
                protocol_version=latest.protocol_version,
                subject_id=latest.subject_id,
                test_code=latest.test_code,
                value=latest.value,
                unit=latest.unit,
                reference_range=latest.reference_range,
                collected_at=latest.collected_at,
                resulted_at=resulted_text,
                status="VOID",
                accession_id=latest.accession_id,
                reason=reason_text,
            )
            self.config.results[_version_key(latest.result_id, version)] = voided
            for stale_draft_id in [
                draft.draft_id for draft in self.config.drafts.values() if draft.result_id == latest.result_id
            ]:
                del self.config.drafts[stale_draft_id]
            return _wire_result(voided)
        except _Refusal as refusal:
            return refusal.envelope()

    # ------------------------------------------------------------ result reads

    @tool
    def list_results(
        self,
        requisition_id: Optional[str] = None,
        subject_id: Optional[str] = None,
        test_code: Optional[str] = None,
        status: Optional[str] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List the current released version of each result matching the supplied filters.

        Args:
            requisition_id: Optional requisition business ID filter.
            subject_id: Optional subject business ID filter.
            test_code: Optional test code filter: CBC, CMP or CA125.
            status: Optional current-version status filter: FINAL, CORRECTED or VOID.
            limit: Maximum number of items to return (default 50).
            offset: Number of matching items to skip (default 0).

        Returns:
            An object with items (the 13 wire fields plus local accession_id and reason), total matching current
            results, limit and offset; items are sorted by result_id.
        """
        try:
            for field, value in (
                ("requisition_id", requisition_id),
                ("subject_id", subject_id),
                ("test_code", test_code),
                ("status", status),
            ):
                if value is not None:
                    _require_text(value, field)
            page_limit = _require_int(limit, "limit", 0)
            page_offset = _require_int(offset, "offset", 0)
            current: Dict[str, LabResultVersion] = {}
            for row in self.config.results.values():
                previous = current.get(row.result_id)
                if previous is None or row.result_version > previous.result_version:
                    current[row.result_id] = row
            rows = sorted(current.values(), key=lambda row: row.result_id)
            if requisition_id is not None:
                rows = [row for row in rows if row.requisition_id == requisition_id]
            if subject_id is not None:
                rows = [row for row in rows if row.subject_id == subject_id]
            if test_code is not None:
                rows = [row for row in rows if row.test_code == test_code]
            if status is not None:
                rows = [row for row in rows if row.status == status]
            page = rows[page_offset: page_offset + page_limit]
            return {
                "items": [_result_view(row) for row in page],
                "total": len(rows),
                "limit": page_limit,
                "offset": page_offset,
            }
        except _Refusal as refusal:
            return refusal.envelope()

    @tool
    def get_result(self, result_id: str) -> dict:
        """Read one result with every version, its local reasons and its current version.

        Args:
            result_id: Result business ID shared by all versions, e.g. "LR-2026-0158".

        Returns:
            An object with result_id, current_version (the highest result_version record) and versions (all wire
            fields of every version plus accession_id, reason and is_current, ascending by result_version).
        """
        try:
            _require_text(result_id, "result_id")
            rows = self._result_versions(result_id)
            if not rows:
                raise _Refusal(
                    "RESULT_NOT_FOUND",
                    "Result {} has not been released; use list_results to find a released result_id.".format(
                        result_id
                    ),
                    "result_id",
                )
            current = rows[-1]
            versions = []
            for row in rows:
                view = _result_view(row)
                view["is_current"] = row.result_version == current.result_version
                versions.append(view)
            current_view = _result_view(current)
            current_view["is_current"] = True
            return {"result_id": result_id, "current_version": current_view, "versions": versions}
        except _Refusal as refusal:
            return refusal.envelope()

    @tool
    def get_reference_data(self) -> dict:
        """Read the laboratory identity, specimen types, test catalog and rejection reason codes.

        Returns:
            An object with lab_identity (lab_id, name, address, clia_certificate), specimen_types, test_catalog
            entries (test_code, measurand, unit, reference_range, accepted_specimen_types, is_panel) sorted by
            test_code, and rejection_reason_codes. Nothing is written.
        """
        catalog = [
            {
                "test_code": entry.test_code,
                "measurand": entry.measurand,
                "unit": entry.unit,
                "reference_range": entry.reference_range,
                "accepted_specimen_types": list(entry.accepted_specimen_types),
                "is_panel": entry.is_panel,
            }
            for entry in sorted(self.config.test_catalog.values(), key=lambda row: row.test_code)
        ]
        return {
            "lab_identity": {
                "lab_id": self.config.lab_identity.lab_id,
                "name": self.config.lab_identity.name,
                "address": self.config.lab_identity.address,
                "clia_certificate": self.config.lab_identity.clia_certificate,
            },
            "specimen_types": list(self.config.specimen_types),
            "test_catalog": catalog,
            "rejection_reason_codes": list(self.config.rejection_reason_codes),
        }


TOOL_CLASS = NorthRiverCentralLab
