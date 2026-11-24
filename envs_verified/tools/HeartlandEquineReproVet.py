"""HeartlandEquineReproVet — veterinarian console for the 2026 Bluegrass sport-horse breeding season.

The signed-in veterinarian at Heartland Equine Reproduction Veterinary Practice (VET-012) imports
the farm's versioned breeding service orders, the stallion station's versioned semen shipment
notices and Pegasus Embryo Lab's versioned embryo reports; records local semen receipt, mare exams
and AI inseminations; and exports its own versioned breeding reports and embryo flush requests.
"""

from __future__ import annotations

import datetime as dt
import math
from typing import Annotated, Dict, Literal, Optional
from zoneinfo import ZoneInfo

from pydantic import AfterValidator, BaseModel, Field, ValidationError

from src.utils.decorator import tool

PRACTICE_ID = "VET-012"
SEASON_ID = "BRD-2026-KY"
DOSE_UNIT = "dose"
LOCAL_TIME_ZONE = "America/New_York"
OPENING_TIME = "2026-03-02T13:00:00+00:00"

REPORT_WIRE_KEYS = (
    "breeding_report_id",
    "version",
    "predecessor_version",
    "breeding_order_id",
    "breeding_order_version",
    "farm_id",
    "mare_id",
    "exam_date",
    "follicle_size_mm",
    "insemination_datetime",
    "semen_shipment_id",
    "semen_shipment_version",
    "doses_used",
    "dose_unit",
    "breeding_result",
    "pregnancy_status",
    "embryo_report_id",
    "embryo_report_version",
    "next_exam_date",
    "status",
)


# ---------------------------------------------------------------------------
# string/format validators used by the schema
# ---------------------------------------------------------------------------


def _valid_date(value: str) -> str:
    dt.date.fromisoformat(value)
    return value


def _valid_timestamp(value: str) -> str:
    parsed = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        raise ValueError("timestamp must carry a UTC offset, for example 2026-03-04T15:10:00Z")
    return value


def _one_decimal(value: float) -> float:
    if not math.isfinite(value):
        raise ValueError("must be a finite number")
    scaled = float(value) * 10.0
    if abs(scaled - round(scaled)) > 1e-6:
        raise ValueError("must be recorded to one decimal place")
    return float(value)


LocalDate = Annotated[str, AfterValidator(_valid_date)]
UtcTimestamp = Annotated[str, AfterValidator(_valid_timestamp)]
OneDecimal = Annotated[float, AfterValidator(_one_decimal)]


def _version_key(business_id: str, version: int) -> str:
    return f"{business_id}@{version}"


# ---------------------------------------------------------------------------
# schema
# ---------------------------------------------------------------------------


class Season(BaseModel):
    season_id: str = Field(description="Season business identifier, for example BRD-2026-KY.")
    start_date: LocalDate = Field(description="First calendar date of the season in the season time zone.")
    end_date: LocalDate = Field(description="Last calendar date of the season in the season time zone.")
    time_zone: str = Field(
        default=LOCAL_TIME_ZONE,
        description="IANA time zone used for every calendar date and local deadline of the season.",
    )


class ReferenceEntry(BaseModel):
    ref_id: str = Field(description="Shared reference business ID, for example FRM-001 or VET-012.")
    ref_type: Literal["FARM", "MARE", "STALLION", "PRACTICE", "LAB", "REGISTRY"] = Field(
        description="Reference row category held locally by this practice."
    )
    name: str = Field(description="Display name of the referenced party or animal.")


class ReceivedBreedingOrder(BaseModel):
    breeding_order_id: str = Field(description="Stable farm-assigned business ID preserved across versions.")
    version: int = Field(ge=1, description="Positive version; the highest version for an ID is current.")
    predecessor_version: Optional[int] = Field(
        default=None, description="Null for version 1, otherwise the immediately prior version."
    )
    season_id: str = Field(description="Breeding season reference; BRD-2026-KY is the only actionable season here.")
    farm_id: str = Field(description="Farm business ID, normally FRM-001.")
    mare_id: str = Field(description="Mare business ID; the clinical subject.")
    stallion_id: str = Field(description="Stallion business ID; the intended sire.")
    breeding_method: Literal["AI_FRESH_COOLED", "AI_FROZEN", "LIVE_COVER"] = Field(
        description="Breeding method requested by the farm."
    )
    planned_insemination_date: LocalDate = Field(
        description="America/New_York calendar date planned by the farm; a plan, not evidence of insemination."
    )
    semen_order_id: str = Field(
        description="Station semen order reference carried by the breeding order; the vet never receives the order itself."
    )
    status: Literal["REQUESTED", "ACCEPTED", "CANCELLED", "WITHDRAWN"] = Field(
        description="Order status; CANCELLED and WITHDRAWN are terminal and non-actionable."
    )
    priority: Literal["ROUTINE", "URGENT"] = Field(description="Scheduling flag; not clinical authorization.")
    requested_vet_id: str = Field(description="Requested veterinarian; VET-012 is this practice.")


class ReceivedSemenShipment(BaseModel):
    semen_shipment_id: str = Field(description="Stable station-assigned business ID preserved across versions.")
    version: int = Field(ge=1, description="Positive version; the highest version for an ID is current.")
    predecessor_version: Optional[int] = Field(
        default=None, description="Null for version 1, otherwise the immediately prior version."
    )
    semen_order_id: str = Field(description="Station semen order reference; matched to the breeding order.")
    semen_order_version: int = Field(ge=1, description="Version of the station semen order cited by the shipment wire.")
    stallion_id: str = Field(description="Stallion business ID; must match the breeding order for AI.")
    mare_id: str = Field(description="Mare business ID; must match the breeding order for AI.")
    collection_date: LocalDate = Field(description="America/New_York calendar date of collection.")
    doses_shipped: int = Field(ge=0, description="Integer number of doses released by the station.")
    dose_unit: str = Field(default=DOSE_UNIT, description="Fixed value 'dose'.")
    shipped_at: UtcTimestamp = Field(description="ISO 8601 UTC timestamp of shipment.")
    shipping_method: Literal["COOLED_OVERNIGHT", "FROZEN_OVERNIGHT"] = Field(
        description="Shipping method used to check AI method compatibility."
    )
    container_id: str = Field(description="Container identity reported by the station.")
    temperature_c: OneDecimal = Field(description="One-decimal Celsius container temperature at release.")
    receiving_vet_id: str = Field(description="Receiving veterinarian; VET-012 is this practice.")
    status: Literal["SHIPPED", "DELIVERED", "EXCEPTION", "CANCELLED"] = Field(
        description="Shipment status; CANCELLED is not receivable."
    )


class SemenReceipt(BaseModel):
    receipt_id: str = Field(description="Local receipt identifier generated by record_semen_receipt.")
    semen_shipment_id: str = Field(description="Shipment business ID whose physical arrival was verified.")
    semen_shipment_version: int = Field(ge=1, description="Exact shipment version physically verified at arrival.")
    received_at: UtcTimestamp = Field(description="ISO 8601 UTC timestamp of physical arrival.")
    doses_received: int = Field(ge=1, description="Integer doses physically counted at receipt.")
    container_id: str = Field(description="Container identity copied from the cited shipment version.")
    arrival_temperature_c: OneDecimal = Field(description="One-decimal Celsius temperature measured at arrival.")
    status: Literal["ACTIVE", "VOID"] = Field(description="Only ACTIVE and current receipts authorize new AI.")


class MareExam(BaseModel):
    exam_id: str = Field(description="Local exam identifier generated by record_breeding_exam.")
    breeding_order_id: str = Field(description="Breeding order business ID under which the exam was performed.")
    breeding_order_version: int = Field(ge=1, description="Exact breeding order version cited by this exam.")
    mare_id: str = Field(description="Mare business ID derived from the cited breeding order.")
    exam_date: LocalDate = Field(description="America/New_York calendar date of the exam.")
    follicle_size_mm: int = Field(ge=1, description="Integer follicle size in millimetres.")
    ovulation_observed: bool = Field(description="True when ovulation was observed on this exam.")
    ovulation_date: Optional[LocalDate] = Field(
        default=None,
        description="America/New_York calendar date of observed ovulation; required when ovulation_observed is true.",
    )
    pregnancy_status: Literal["PENDING", "PREGNANT", "NOT_PREGNANT", "UNKNOWN"] = Field(
        description="Pregnancy finding recorded at this exam."
    )
    status: Literal["ACTIVE", "VOID"] = Field(description="Voided exams cannot support new reports or flush requests.")


class InseminationRecord(BaseModel):
    insemination_id: str = Field(description="Local insemination identifier generated by record_insemination.")
    breeding_order_id: str = Field(description="Breeding order business ID under which insemination occurred.")
    breeding_order_version: int = Field(ge=1, description="Exact breeding order version cited by this insemination.")
    mare_id: str = Field(description="Mare business ID derived from the breeding order.")
    stallion_id: str = Field(description="Stallion business ID derived from the breeding order.")
    breeding_method: Literal["AI_FRESH_COOLED", "AI_FROZEN"] = Field(
        description="AI method actually used; LIVE_COVER is never recorded here."
    )
    semen_shipment_id: str = Field(description="Shipment business ID used for the insemination.")
    semen_shipment_version: int = Field(ge=1, description="Exact shipment version used and verified at receipt.")
    semen_receipt_id: str = Field(description="Local receipt that made the doses usable.")
    insemination_datetime: UtcTimestamp = Field(description="ISO 8601 UTC timestamp of the insemination event.")
    doses_used: int = Field(ge=1, description="Integer doses consumed; cannot exceed the receipt balance.")
    dose_unit: str = Field(default=DOSE_UNIT, description="Fixed value 'dose'.")
    status: Literal["ACTIVE", "VOID"] = Field(
        description="Only ACTIVE records count toward dose use and report evidence."
    )


class BreedingReportDraft(BaseModel):
    draft_id: str = Field(description="Local draft identifier generated when the draft is created.")
    state: Literal["DRAFT", "DISCARDED", "EXPORTED"] = Field(description="Only DRAFT is editable and exportable.")
    breeding_report_id: str = Field(
        description="Business ID to assign on first export, or the existing report ID for a correction."
    )
    predecessor_version: Optional[int] = Field(
        default=None, description="Null for a first export; the current report version being corrected otherwise."
    )
    breeding_order_id: str = Field(description="Breeding order business ID cited by the future report.")
    breeding_order_version: int = Field(ge=1, description="Exact breeding order version cited by the future report.")
    exam_id: str = Field(description="Local MareExam supplying exam_date and follicle_size_mm.")
    insemination_id: Optional[str] = Field(
        default=None, description="Local InseminationRecord supplying the event; required for INSEMINATED."
    )
    breeding_result: Literal["INSEMINATED", "OVULATED", "NOT_BREED"] = Field(
        description="Clinical breeding result the report will carry."
    )
    next_exam_date: LocalDate = Field(description="America/New_York calendar date of the next planned exam.")
    embryo_report_id: Optional[str] = Field(
        default=None, description="Optional ReceivedEmbryoReport business ID to cite."
    )
    embryo_report_version: Optional[int] = Field(
        default=None, description="Exact embryo report version to cite; null when no report is cited."
    )


class BreedingReport(BaseModel):
    breeding_report_id: str = Field(description="Stable business ID assigned by the vet; corrections reuse it.")
    version: int = Field(ge=1, description="Positive version; the highest version is current.")
    predecessor_version: Optional[int] = Field(
        default=None, description="Null for version 1, otherwise the immediately prior version."
    )
    breeding_order_id: str = Field(description="Breeding order business ID cited by the report.")
    breeding_order_version: int = Field(ge=1, description="Exact breeding order version the report evaluates.")
    farm_id: str = Field(description="Farm business ID derived from the breeding order.")
    mare_id: str = Field(description="Mare business ID derived from the breeding order.")
    exam_date: LocalDate = Field(description="America/New_York calendar date of the cited pre-insemination exam.")
    follicle_size_mm: int = Field(ge=1, description="Integer follicle size from the cited exam.")
    insemination_datetime: Optional[UtcTimestamp] = Field(
        default=None, description="ISO 8601 UTC insemination timestamp; null when no insemination occurred."
    )
    semen_shipment_id: Optional[str] = Field(
        default=None, description="Shipment business ID from the cited insemination; null when none."
    )
    semen_shipment_version: Optional[int] = Field(
        default=None, description="Exact shipment version from the cited insemination; null when none."
    )
    doses_used: Optional[int] = Field(default=None, description="Integer doses used; null when none.")
    dose_unit: Optional[str] = Field(default=None, description="Fixed value 'dose' when doses were used.")
    breeding_result: Literal["INSEMINATED", "OVULATED", "NOT_BREED"] = Field(
        description="INSEMINATED, OVULATED, or NOT_BREED."
    )
    pregnancy_status: Literal["PENDING", "PREGNANT", "NOT_PREGNANT", "UNKNOWN"] = Field(
        description="Latest ACTIVE exam finding for the cited order version."
    )
    embryo_report_id: Optional[str] = Field(default=None, description="Cited lab embryo report business ID, or null.")
    embryo_report_version: Optional[int] = Field(default=None, description="Exact cited embryo report version, or null.")
    next_exam_date: LocalDate = Field(description="America/New_York calendar date for the next planned exam.")
    status: Literal["FINAL", "CORRECTED", "VOID"] = Field(
        description="FINAL on first export, CORRECTED for measured-value corrections, VOID to retire."
    )
    source_exam_id: Optional[str] = Field(
        default=None, description="Local-only link to the cited MareExam used to compute evidence_stale."
    )
    source_insemination_id: Optional[str] = Field(
        default=None, description="Local-only link to the cited InseminationRecord used to compute evidence_stale."
    )


class FlushRequestDraft(BaseModel):
    draft_id: str = Field(description="Local draft identifier generated when the draft is created.")
    state: Literal["DRAFT", "DISCARDED", "EXPORTED"] = Field(description="Only DRAFT is editable and exportable.")
    flush_request_id: str = Field(description="Business ID to assign on export; a later flush uses a new ID.")
    breeding_order_id: str = Field(description="Breeding order business ID authorizing the breeding.")
    breeding_order_version: int = Field(ge=1, description="Exact breeding order version cited.")
    flush_date: LocalDate = Field(description="America/New_York calendar date requested for recovery.")
    requested_service: Literal["EMBRYO_RECOVERY_AND_TRANSFER", "EMBRYO_RECOVERY_ONLY"] = Field(
        description="EMBRYO_RECOVERY_AND_TRANSFER or EMBRYO_RECOVERY_ONLY."
    )
    recipient_required: bool = Field(
        description="True when a recipient mare is assigned before recovery; false when none is assigned."
    )
    recipient_mare_id: Optional[str] = Field(
        default=None, description="Recipient mare business ID; null when recipient_required is false."
    )


class EmbryoFlushRequest(BaseModel):
    flush_request_id: str = Field(description="Stable business ID assigned by the vet.")
    version: int = Field(ge=1, description="Positive version; the highest version is current.")
    predecessor_version: Optional[int] = Field(
        default=None, description="Null for version 1, otherwise the immediately prior version."
    )
    breeding_order_id: str = Field(description="Breeding order business ID authorizing the breeding.")
    breeding_order_version: int = Field(ge=1, description="Exact breeding order version cited by the request.")
    farm_id: str = Field(description="Farm business ID derived from the breeding order.")
    mare_id: str = Field(description="Mare business ID derived from the breeding order.")
    stallion_id: str = Field(description="Stallion business ID derived from the breeding order.")
    flush_date: LocalDate = Field(description="America/New_York calendar date requested for recovery.")
    requested_service: Literal["EMBRYO_RECOVERY_AND_TRANSFER", "EMBRYO_RECOVERY_ONLY"] = Field(
        description="EMBRYO_RECOVERY_AND_TRANSFER or EMBRYO_RECOVERY_ONLY."
    )
    recipient_required: bool = Field(description="True when a recipient mare is assigned before recovery.")
    recipient_mare_id: Optional[str] = Field(
        default=None, description="Recipient mare business ID; null when recipient_required is false."
    )
    status: Literal["REQUESTED", "ACCEPTED", "CANCELLED", "WITHDRAWN"] = Field(
        description="REQUESTED on export; CANCELLED and WITHDRAWN are terminal. ACCEPTED is not produced here."
    )


class ReceivedEmbryoReport(BaseModel):
    embryo_report_id: str = Field(description="Stable lab-assigned business ID preserved across versions.")
    version: int = Field(ge=1, description="Positive version; the highest version is current.")
    predecessor_version: Optional[int] = Field(
        default=None, description="Null for version 1, otherwise the immediately prior version."
    )
    flush_request_id: str = Field(description="Flush request business ID cited by the lab report.")
    flush_request_version: int = Field(ge=1, description="Exact flush request version cited.")
    mare_id: str = Field(description="Mare business ID; must match the cited flush request.")
    collection_date: LocalDate = Field(description="America/New_York calendar date of embryo collection.")
    embryos_recovered: int = Field(ge=0, description="Integer number of embryos recovered.")
    embryo_grade: Literal["GRADE_1", "GRADE_2", "GRADE_3", "UNGRADABLE"] = Field(
        description="Laboratory embryo grade as reported."
    )
    embryo_stage: Literal["BLASTOCYST", "MORULA"] = Field(description="Laboratory embryo stage as reported.")
    transfer_status: Literal["TRANSFERRED", "CRYOPRESERVED", "DISCARDED"] = Field(
        description="Laboratory transfer or cryopreservation outcome as reported."
    )
    recipient_mare_id: Optional[str] = Field(
        default=None, description="Recipient mare business ID where applicable, otherwise null."
    )
    pregnancy_check_date: Optional[LocalDate] = Field(
        default=None, description="Recipient/transfer pregnancy check date, or null when not scheduled."
    )
    status: Literal["FINAL", "CORRECTED", "VOID"] = Field(
        description="VOID and superseded versions remain readable but are not citable."
    )


def _seed_seasons() -> Dict[str, Season]:
    season = Season(
        season_id=SEASON_ID,
        start_date="2026-02-15",
        end_date="2026-06-30",
        time_zone=LOCAL_TIME_ZONE,
    )
    return {season.season_id: season}


def _seed_references() -> Dict[str, ReferenceEntry]:
    rows = [
        ReferenceEntry(ref_id="VET-012", ref_type="PRACTICE", name="Heartland Equine Reproduction Veterinary Practice"),
        ReferenceEntry(ref_id="FRM-001", ref_type="FARM", name="Bluegrass Broodmare Farm"),
        ReferenceEntry(ref_id="MARE-2026-0147", ref_type="MARE", name="Rosewood Bell"),
        ReferenceEntry(ref_id="STL-2026-0021", ref_type="STALLION", name="Cedar's Comet"),
        ReferenceEntry(ref_id="LAB-003", ref_type="LAB", name="Pegasus Embryo Lab"),
        ReferenceEntry(ref_id="REG-ASH", ref_type="REGISTRY", name="American Sport Horse Registry"),
    ]
    return {row.ref_id: row for row in rows}


def _seed_breeding_orders() -> Dict[str, ReceivedBreedingOrder]:
    order = ReceivedBreedingOrder(
        breeding_order_id="BRD-2026-0017",
        version=1,
        predecessor_version=None,
        season_id=SEASON_ID,
        farm_id="FRM-001",
        mare_id="MARE-2026-0147",
        stallion_id="STL-2026-0021",
        breeding_method="AI_FRESH_COOLED",
        planned_insemination_date="2026-03-04",
        semen_order_id="SEM-2026-0034",
        status="REQUESTED",
        priority="ROUTINE",
        requested_vet_id=PRACTICE_ID,
    )
    return {_version_key(order.breeding_order_id, order.version): order}


class MainModel(BaseModel):
    current_time: str = Field(
        default=OPENING_TIME,
        description="ISO 8601 UTC instant owned by the runtime; tools stamp and compare against it.",
    )
    seasons: Dict[str, Season] = Field(
        default_factory=_seed_seasons, description="Local copies of the breeding season rows keyed by season_id."
    )
    reference_entries: Dict[str, ReferenceEntry] = Field(
        default_factory=_seed_references, description="Local copies of shared reference rows keyed by ref_id."
    )
    received_breeding_orders: Dict[str, ReceivedBreedingOrder] = Field(
        default_factory=_seed_breeding_orders,
        description="Imported farm breeding orders keyed by 'business_id@version'; every version is retained.",
    )
    received_semen_shipments: Dict[str, ReceivedSemenShipment] = Field(
        default_factory=dict,
        description="Imported station semen shipment notices keyed by 'business_id@version'.",
    )
    received_embryo_reports: Dict[str, ReceivedEmbryoReport] = Field(
        default_factory=dict,
        description="Imported lab embryo reports keyed by 'business_id@version'.",
    )
    semen_receipts: Dict[str, SemenReceipt] = Field(
        default_factory=dict, description="Local semen receipts keyed by receipt_id."
    )
    mare_exams: Dict[str, MareExam] = Field(default_factory=dict, description="Local mare exams keyed by exam_id.")
    inseminations: Dict[str, InseminationRecord] = Field(
        default_factory=dict, description="Local AI insemination records keyed by insemination_id."
    )
    breeding_report_drafts: Dict[str, BreedingReportDraft] = Field(
        default_factory=dict, description="Unsent breeding-report drafts keyed by draft_id."
    )
    flush_request_drafts: Dict[str, FlushRequestDraft] = Field(
        default_factory=dict, description="Unsent flush-request drafts keyed by draft_id."
    )
    breeding_reports: Dict[str, BreedingReport] = Field(
        default_factory=dict,
        description="Exported breeding report versions keyed by 'business_id@version'; every version is retained.",
    )
    embryo_flush_requests: Dict[str, EmbryoFlushRequest] = Field(
        default_factory=dict,
        description="Exported flush request versions keyed by 'business_id@version'.",
    )
    receipt_seq: int = Field(default=0, ge=0, description="Last issued semen receipt number.")
    exam_seq: int = Field(default=0, ge=0, description="Last issued mare exam number.")
    insemination_seq: int = Field(default=0, ge=0, description="Last issued insemination number.")
    breeding_report_draft_seq: int = Field(default=0, ge=0, description="Last issued breeding-report draft number.")
    flush_request_draft_seq: int = Field(default=0, ge=0, description="Last issued flush-request draft number.")


AUTHORING_POLICY = {
    "seed": [
        "/seasons",
        "/reference_entries",
        "/received_breeding_orders",
        "/received_semen_shipments",
        "/received_embryo_reports",
        "/semen_receipts",
        "/mare_exams",
        "/inseminations",
        "/breeding_report_drafts",
        "/flush_request_drafts",
        "/breeding_reports",
        "/embryo_flush_requests",
    ],
    "advance": [
        "/received_breeding_orders",
        "/received_semen_shipments",
        "/received_embryo_reports",
    ],
    "protected": [
        "/current_time",
        "/received_breeding_orders/*/breeding_order_id",
        "/received_semen_shipments/*/semen_shipment_id",
        "/received_embryo_reports/*/embryo_report_id",
        "/breeding_reports/*/breeding_report_id",
        "/embryo_flush_requests/*/flush_request_id",
    ],
    "collections": {
        "/semen_receipts": {
            "key": "receipt_id",
            "counter": "/receipt_seq",
            "counter_prefix": "RCPT-2026-",
            "counter_offset": 0,
        },
        "/mare_exams": {
            "key": "exam_id",
            "counter": "/exam_seq",
            "counter_prefix": "EXAM-2026-",
            "counter_offset": 0,
        },
        "/inseminations": {
            "key": "insemination_id",
            "counter": "/insemination_seq",
            "counter_prefix": "INS-2026-",
            "counter_offset": 0,
        },
        "/breeding_report_drafts": {
            "key": "draft_id",
            "counter": "/breeding_report_draft_seq",
            "counter_prefix": "BRDRAFT-2026-",
            "counter_offset": 0,
        },
        "/flush_request_drafts": {
            "key": "draft_id",
            "counter": "/flush_request_draft_seq",
            "counter_prefix": "FLSDRAFT-2026-",
            "counter_offset": 0,
        },
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Reject authored states whose local records cite records that are not stored."""
    del before, mode  # the host owns path permissions and clock/counter maintenance
    orders = after.get("received_breeding_orders") or {}
    shipments = after.get("received_semen_shipments") or {}
    receipts = after.get("semen_receipts") or {}
    exams = after.get("mare_exams") or {}
    inseminations = after.get("inseminations") or {}
    report_drafts = after.get("breeding_report_drafts") or {}
    flush_drafts = after.get("flush_request_drafts") or {}
    reports = after.get("breeding_reports") or {}
    flush_requests = after.get("embryo_flush_requests") or {}
    embryo_reports = after.get("received_embryo_reports") or {}

    for key, receipt in receipts.items():
        shipment_key = _version_key(receipt.get("semen_shipment_id"), receipt.get("semen_shipment_version"))
        if shipment_key not in shipments:
            raise ValueError(
                f"semen receipt {key} cites semen shipment {shipment_key}, which is not stored; "
                f"store the station wire for {receipt.get('semen_shipment_id')} first"
            )

    for key, exam in exams.items():
        order_key = _version_key(exam.get("breeding_order_id"), exam.get("breeding_order_version"))
        if order_key not in orders:
            raise ValueError(
                f"mare exam {key} cites breeding order {order_key}, which is not stored; "
                f"import that breeding order version first"
            )

    for key, insemination in inseminations.items():
        order_key = _version_key(insemination.get("breeding_order_id"), insemination.get("breeding_order_version"))
        if order_key not in orders:
            raise ValueError(
                f"insemination {key} cites breeding order {order_key}, which is not stored; "
                f"import that breeding order version first"
            )
        if insemination.get("semen_receipt_id") not in receipts:
            raise ValueError(
                f"insemination {key} cites semen receipt {insemination.get('semen_receipt_id')}, which is not stored"
            )

    for key, draft in report_drafts.items():
        if draft.get("exam_id") not in exams:
            raise ValueError(
                f"breeding report draft {key} cites mare exam {draft.get('exam_id')}, which is not stored"
            )
        insemination_id = draft.get("insemination_id")
        if insemination_id is not None and insemination_id not in inseminations:
            raise ValueError(f"breeding report draft {key} cites insemination {insemination_id}, which is not stored")

    for key, draft in flush_drafts.items():
        order_key = _version_key(draft.get("breeding_order_id"), draft.get("breeding_order_version"))
        if order_key not in orders:
            raise ValueError(
                f"flush request draft {key} cites breeding order {order_key}, which is not stored"
            )

    for key, report in reports.items():
        order_key = _version_key(report.get("breeding_order_id"), report.get("breeding_order_version"))
        order = orders.get(order_key)
        if order is None:
            raise ValueError(
                f"breeding report {key} cites breeding order {order_key}, which is not stored"
            )
        if report.get("mare_id") != order.get("mare_id"):
            raise ValueError(
                f"breeding report {key} has mare_id {report.get('mare_id')} but breeding order {order_key} "
                f"is for mare {order.get('mare_id')}; a wrong mare identity needs a new breeding_report_id"
            )
        if report.get("source_exam_id") not in exams:
            raise ValueError(
                f"breeding report {key} cites mare exam {report.get('source_exam_id')}, which is not stored"
            )
        source_insemination = report.get("source_insemination_id")
        if source_insemination is not None and source_insemination not in inseminations:
            raise ValueError(
                f"breeding report {key} cites insemination {source_insemination}, which is not stored"
            )

    for key, request in flush_requests.items():
        order_key = _version_key(request.get("breeding_order_id"), request.get("breeding_order_version"))
        if order_key not in orders:
            raise ValueError(f"flush request {key} cites breeding order {order_key}, which is not stored")

    for key, report in embryo_reports.items():
        request_key = _version_key(report.get("flush_request_id"), report.get("flush_request_version"))
        request = flush_requests.get(request_key)
        if request is None:
            raise ValueError(
                f"embryo report {key} cites flush request {request_key}, which this practice never exported"
            )
        if str(report.get("collection_date")) < str(request.get("flush_date")):
            raise ValueError(
                f"embryo report {key} has collection_date {report.get('collection_date')} before the flush_date "
                f"{request.get('flush_date')} of flush request {request_key}"
            )
        check_date = report.get("pregnancy_check_date")
        if check_date is not None and str(check_date) < str(report.get("collection_date")):
            raise ValueError(
                f"embryo report {key} has pregnancy_check_date {check_date} before its collection_date "
                f"{report.get('collection_date')}"
            )


# ---------------------------------------------------------------------------
# local refusal helper
# ---------------------------------------------------------------------------


class _Refusal(Exception):
    """A controlled refusal that never mutates state."""

    def __init__(self, code: str, message: str, field: str):
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field

    def envelope(self) -> dict:
        return {"success": False, "error": {"code": self.code, "message": self.message, "field": self.field}}


def _as_date(value, field: str) -> dt.date:
    if not isinstance(value, str):
        raise _Refusal("INVALID_DATE", f"{field} must be a YYYY-MM-DD calendar date.", field)
    try:
        return dt.date.fromisoformat(value)
    except ValueError:
        raise _Refusal(
            "INVALID_DATE", f"{field} must be a YYYY-MM-DD calendar date; received {value!r}.", field
        ) from None


def _as_ts(value, field: str) -> dt.datetime:
    if not isinstance(value, str):
        raise _Refusal(
            "INVALID_TIMESTAMP",
            f"{field} must be an ISO 8601 UTC timestamp such as 2026-03-04T15:10:00Z.",
            field,
        )
    try:
        parsed = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        raise _Refusal(
            "INVALID_TIMESTAMP",
            f"{field} must be an ISO 8601 UTC timestamp such as 2026-03-04T15:10:00Z; received {value!r}.",
            field,
        ) from None
    if parsed.tzinfo is None:
        raise _Refusal(
            "INVALID_TIMESTAMP", f"{field} must carry a UTC offset, for example {value}Z.", field
        )
    return parsed.astimezone(dt.timezone.utc)


def _as_int(value, field: str, minimum: Optional[int] = None) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise _Refusal("INVALID_VALUE", f"{field} must be an integer.", field)
    if minimum is not None and value < minimum:
        raise _Refusal("INVALID_VALUE", f"{field} must be at least {minimum}.", field)
    return value


def _as_temperature(value, field: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise _Refusal("INVALID_VALUE", f"{field} must be a number of degrees Celsius to one decimal place.", field)
    number = float(value)
    if not math.isfinite(number):
        raise _Refusal("INVALID_VALUE", f"{field} must be a finite number of degrees Celsius.", field)
    scaled = number * 10.0
    if abs(scaled - round(scaled)) > 1e-6:
        raise _Refusal(
            "INVALID_VALUE", f"{field} must be recorded to one decimal place, for example 5.0.", field
        )
    return round(number, 1)


def _local_date(moment: dt.datetime, time_zone: str = LOCAL_TIME_ZONE) -> dt.date:
    return moment.astimezone(ZoneInfo(time_zone)).date()


def _validation_message(exc: ValidationError) -> str:
    errors = exc.errors()
    if not errors:
        return "The payload is not valid."
    first = errors[0]
    location = ".".join(str(part) for part in first.get("loc", ())) or "payload"
    return f"{location}: {first.get('msg', 'invalid value')}"


def _first_field(exc: ValidationError) -> str:
    errors = exc.errors()
    if not errors:
        return "payload"
    location = errors[0].get("loc") or ()
    return str(location[0]) if location else "payload"


def _report_wire(record: BreedingReport) -> dict:
    return {key: getattr(record, key) for key in REPORT_WIRE_KEYS}


# ---------------------------------------------------------------------------
# environment
# ---------------------------------------------------------------------------


class HeartlandEquineReproVet:
    """Veterinarian console for Heartland Equine Reproduction Veterinary Practice (VET-012)."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # -- internals ---------------------------------------------------------

    def _candidate(self) -> MainModel:
        return MainModel(**self.config.model_dump())

    def _alloc(self, state: MainModel, prefix: str, counter_attr: str, existing: dict) -> str:
        number = getattr(state, counter_attr)
        if isinstance(number, bool) or not isinstance(number, int) or number < 0:
            number = 0
        while True:
            number += 1
            candidate = f"{prefix}-{number:04d}"
            if candidate not in existing:
                setattr(state, counter_attr, number)
                return candidate

    def _current_order(self, state: MainModel, breeding_order_id: str) -> Optional[ReceivedBreedingOrder]:
        rows = [o for o in state.received_breeding_orders.values() if o.breeding_order_id == breeding_order_id]
        return max(rows, key=lambda o: o.version) if rows else None

    def _current_shipment(self, state: MainModel, shipment_id: str) -> Optional[ReceivedSemenShipment]:
        rows = [s for s in state.received_semen_shipments.values() if s.semen_shipment_id == shipment_id]
        return max(rows, key=lambda s: s.version) if rows else None

    def _current_report(self, state: MainModel, report_id: str) -> Optional[BreedingReport]:
        rows = [r for r in state.breeding_reports.values() if r.breeding_report_id == report_id]
        return max(rows, key=lambda r: r.version) if rows else None

    def _current_flush(self, state: MainModel, flush_request_id: str) -> Optional[EmbryoFlushRequest]:
        rows = [f for f in state.embryo_flush_requests.values() if f.flush_request_id == flush_request_id]
        return max(rows, key=lambda f: f.version) if rows else None

    def _current_embryo_report(self, state: MainModel, report_id: str) -> Optional[ReceivedEmbryoReport]:
        rows = [r for r in state.received_embryo_reports.values() if r.embryo_report_id == report_id]
        return max(rows, key=lambda r: r.version) if rows else None

    def _season(self, state: MainModel, season_id: str) -> Season:
        season = state.seasons.get(season_id)
        if season is None:
            raise _Refusal(
                "UNKNOWN_SEASON",
                f"Season {season_id} is not held by this practice; only {SEASON_ID} is actionable here.",
                "season_id",
            )
        return season

    def _require_in_season(self, state: MainModel, season_id: str, value: dt.date, field: str) -> None:
        season = self._season(state, season_id)
        if not (dt.date.fromisoformat(season.start_date) <= value <= dt.date.fromisoformat(season.end_date)):
            raise _Refusal(
                "DATE_OUTSIDE_SEASON",
                f"{field} {value.isoformat()} is outside {season.season_id} "
                f"({season.start_date} through {season.end_date}).",
                field,
            )

    def _order_is_actionable(self, state: MainModel, order: ReceivedBreedingOrder) -> bool:
        current = self._current_order(state, order.breeding_order_id)
        return bool(
            current is not None
            and current.version == order.version
            and order.requested_vet_id == PRACTICE_ID
            and order.season_id == SEASON_ID
            and SEASON_ID in state.seasons
            and order.status in ("REQUESTED", "ACCEPTED")
        )

    def _actionable_order(self, state: MainModel, breeding_order_id: str, version: int) -> ReceivedBreedingOrder:
        order = state.received_breeding_orders.get(_version_key(breeding_order_id, version))
        if order is None:
            raise _Refusal(
                "UNKNOWN_BREEDING_ORDER",
                f"No received breeding order {breeding_order_id} version {version} is stored; "
                f"import the farm wire first.",
                "breeding_order_version",
            )
        current = self._current_order(state, breeding_order_id)
        if current is None or current.version != order.version:
            raise _Refusal(
                "ORDER_NOT_ACTIONABLE",
                f"Breeding order {breeding_order_id} version {order.version} is superseded by version "
                f"{current.version if current else 'none'}; clinical work must cite the current version.",
                "breeding_order_version",
            )
        if order.requested_vet_id != PRACTICE_ID:
            raise _Refusal(
                "ORDER_NOT_ACTIONABLE",
                f"Breeding order {breeding_order_id} version {order.version} is addressed to "
                f"{order.requested_vet_id}, not {PRACTICE_ID}.",
                "breeding_order_id",
            )
        if order.season_id != SEASON_ID or SEASON_ID not in state.seasons:
            raise _Refusal(
                "ORDER_NOT_ACTIONABLE",
                f"Breeding order {breeding_order_id} version {order.version} cites season {order.season_id}; "
                f"only {SEASON_ID} is actionable here.",
                "breeding_order_id",
            )
        if order.status not in ("REQUESTED", "ACCEPTED"):
            raise _Refusal(
                "ORDER_NOT_ACTIONABLE",
                f"Breeding order {breeding_order_id} version {order.version} is {order.status}, which is "
                f"terminal; a later need requires a new breeding order.",
                "status",
            )
        return order

    def _require_flush_request(self, state: MainModel, flush_request_id: str, version: int) -> EmbryoFlushRequest:
        request = state.embryo_flush_requests.get(_version_key(flush_request_id, version))
        if request is None:
            raise _Refusal(
                "UNKNOWN_FLUSH_REQUEST",
                f"No flush request {flush_request_id} version {version} was exported by this practice.",
                "flush_request_version",
            )
        current = self._current_flush(state, flush_request_id)
        if current is None or current.version != request.version:
            raise _Refusal(
                "STALE_FLUSH_REQUEST",
                f"Flush request {flush_request_id} version {request.version} is superseded by version "
                f"{current.version if current else 'none'}.",
                "flush_request_version",
            )
        if request.status != "REQUESTED":
            raise _Refusal(
                "FLUSH_REQUEST_TERMINAL",
                f"Flush request {flush_request_id} version {request.version} is {request.status} and cannot "
                f"receive a laboratory report.",
                "flush_request_id",
            )
        return request

    def _latest_exam(self, state: MainModel, order_id: str, version: int) -> Optional[MareExam]:
        rows = [
            e
            for e in state.mare_exams.values()
            if e.breeding_order_id == order_id and e.breeding_order_version == version and e.status == "ACTIVE"
        ]
        return max(rows, key=lambda e: (e.exam_date, e.exam_id)) if rows else None

    def _latest_ovulation_exam(self, state: MainModel, order_id: str, version: int) -> Optional[MareExam]:
        rows = [
            e
            for e in state.mare_exams.values()
            if e.breeding_order_id == order_id
            and e.breeding_order_version == version
            and e.status == "ACTIVE"
            and e.ovulation_observed
            and e.ovulation_date is not None
        ]
        return max(rows, key=lambda e: (e.ovulation_date, e.exam_id)) if rows else None

    def _consumed_doses(self, state: MainModel, receipt_id: str) -> int:
        return sum(
            record.doses_used
            for record in state.inseminations.values()
            if record.semen_receipt_id == receipt_id and record.status == "ACTIVE"
        )

    def _receipt_is_current(self, state: MainModel, receipt: SemenReceipt) -> bool:
        if receipt.status != "ACTIVE":
            return False
        shipment = self._current_shipment(state, receipt.semen_shipment_id)
        return bool(shipment is not None and shipment.version == receipt.semen_shipment_version)

    def _report_is_stale(self, state: MainModel, report: BreedingReport) -> bool:
        if report.status == "VOID":
            return False
        exam = state.mare_exams.get(report.source_exam_id or "")
        if exam is None or exam.status != "ACTIVE":
            return True
        if report.source_insemination_id is not None:
            insemination = state.inseminations.get(report.source_insemination_id)
            if insemination is None or insemination.status != "ACTIVE":
                return True
            receipt = state.semen_receipts.get(insemination.semen_receipt_id)
            if receipt is None or receipt.status != "ACTIVE":
                return True
            shipment = self._current_shipment(state, insemination.semen_shipment_id)
            if shipment is None or shipment.version != insemination.semen_shipment_version:
                return True
        if report.embryo_report_id is not None:
            current = self._current_embryo_report(state, report.embryo_report_id)
            if current is None or current.version != report.embryo_report_version:
                return True
            if current.status == "VOID":
                return True
        return False

    def _versioned_rows(
        self,
        rows: list,
        id_attr: str,
        version_attr: str,
        business_id: Optional[str],
        version: Optional[int],
        include_superseded: bool,
    ) -> list:
        if business_id is not None:
            rows = [row for row in rows if getattr(row, id_attr) == business_id]
        if version is not None:
            rows = [row for row in rows if getattr(row, version_attr) == version]
        elif not include_superseded:
            current: Dict[str, object] = {}
            for row in rows:
                key = getattr(row, id_attr)
                if key not in current or getattr(row, version_attr) > getattr(current[key], version_attr):
                    current[key] = row
            rows = list(current.values())
        return sorted(rows, key=lambda row: (getattr(row, id_attr), getattr(row, version_attr)))

    # -- inbound wires -----------------------------------------------------

    @tool
    def import_breeding_service_order(
        self,
        breeding_order_id: str,
        version: int,
        predecessor_version: Optional[int],
        season_id: str,
        farm_id: str,
        mare_id: str,
        stallion_id: str,
        breeding_method: Literal["AI_FRESH_COOLED", "AI_FROZEN", "LIVE_COVER"],
        planned_insemination_date: str,
        semen_order_id: str,
        status: Literal["REQUESTED", "ACCEPTED", "CANCELLED", "WITHDRAWN"],
        priority: Literal["ROUTINE", "URGENT"],
        requested_vet_id: str,
    ) -> dict:
        """Import the farm's versioned breeding service order wire.

        Every version is retained; the highest version becomes current and superseded versions stay
        readable. A version is actionable for clinical work only when it is current, addressed to
        VET-012, on season BRD-2026-KY and in status REQUESTED or ACCEPTED.

        Args:
            breeding_order_id: Stable farm-assigned business ID, for example BRD-2026-0017.
            version: Positive integer version, starting at 1.
            predecessor_version: Null for version 1, otherwise the immediately prior version.
            season_id: Season reference, normally BRD-2026-KY.
            farm_id: Farm business ID, normally FRM-001.
            mare_id: Mare business ID, for example MARE-2026-0147.
            stallion_id: Stallion business ID, for example STL-2026-0021.
            breeding_method: AI_FRESH_COOLED, AI_FROZEN, or LIVE_COVER.
            planned_insemination_date: America/New_York calendar date in YYYY-MM-DD form.
            semen_order_id: Station semen order reference carried by the order.
            status: REQUESTED, ACCEPTED, CANCELLED, or WITHDRAWN.
            priority: ROUTINE or URGENT scheduling flag.
            requested_vet_id: Requested veterinarian; VET-012 is this practice.

        Returns:
            The stored 13-key wire record with every received value preserved unchanged.
        """
        candidate = self._candidate()
        try:
            _as_int(version, "version", 1)
            if predecessor_version is not None:
                _as_int(predecessor_version, "predecessor_version", 1)
                if version == 1 or predecessor_version != version - 1:
                    raise _Refusal(
                        "INVALID_VERSION_CHAIN",
                        f"predecessor_version must be null for version 1 and {version - 1} for version {version}.",
                        "predecessor_version",
                    )
            elif version != 1:
                raise _Refusal(
                    "INVALID_VERSION_CHAIN",
                    f"version {version} must set predecessor_version to {version - 1}.",
                    "predecessor_version",
                )
            _as_date(planned_insemination_date, "planned_insemination_date")
            try:
                record = ReceivedBreedingOrder(
                    breeding_order_id=breeding_order_id,
                    version=version,
                    predecessor_version=predecessor_version,
                    season_id=season_id,
                    farm_id=farm_id,
                    mare_id=mare_id,
                    stallion_id=stallion_id,
                    breeding_method=breeding_method,
                    planned_insemination_date=planned_insemination_date,
                    semen_order_id=semen_order_id,
                    status=status,
                    priority=priority,
                    requested_vet_id=requested_vet_id,
                )
            except ValidationError as exc:
                raise _Refusal("INVALID_WIRE_PAYLOAD", _validation_message(exc), _first_field(exc)) from None
            key = _version_key(record.breeding_order_id, record.version)
            stored = candidate.received_breeding_orders.get(key)
            if stored is not None:
                if stored.model_dump() == record.model_dump():
                    raise _Refusal(
                        "DUPLICATE_IMPORT",
                        f"Breeding order {record.breeding_order_id} version {record.version} is already stored "
                        f"with identical values.",
                        "version",
                    )
                raise _Refusal(
                    "VERSION_CONFLICT",
                    f"Breeding order {record.breeding_order_id} version {record.version} is already stored with "
                    f"different values; the producer must send a new version.",
                    "version",
                )
            candidate.received_breeding_orders[key] = record
        except _Refusal as refusal:
            return refusal.envelope()
        self.config = candidate
        return record.model_dump()

    @tool
    def import_semen_shipment(
        self,
        semen_shipment_id: str,
        version: int,
        predecessor_version: Optional[int],
        semen_order_id: str,
        semen_order_version: int,
        stallion_id: str,
        mare_id: str,
        collection_date: str,
        doses_shipped: int,
        dose_unit: str,
        shipped_at: str,
        shipping_method: Literal["COOLED_OVERNIGHT", "FROZEN_OVERNIGHT"],
        container_id: str,
        temperature_c: float,
        receiving_vet_id: str,
        status: Literal["SHIPPED", "DELIVERED", "EXCEPTION", "CANCELLED"],
    ) -> dict:
        """Import the stallion station's versioned semen shipment notice.

        The notice is not proof of receipt: a local receipt must cite the exact current shipment
        version before doses can be used for AI. Every version is retained and the highest version
        is current.

        Args:
            semen_shipment_id: Stable station-assigned business ID, for example SHP-2026-0088.
            version: Positive integer version, starting at 1.
            predecessor_version: Null for version 1, otherwise the immediately prior version.
            semen_order_id: Station semen order reference, for example SEM-2026-0034.
            semen_order_version: Version of the station semen order cited by the wire.
            stallion_id: Stallion business ID, for example STL-2026-0021.
            mare_id: Mare business ID, for example MARE-2026-0147.
            collection_date: America/New_York collection date in YYYY-MM-DD form.
            doses_shipped: Integer doses released by the station.
            dose_unit: Fixed value 'dose'.
            shipped_at: ISO 8601 UTC timestamp, for example 2026-03-03T14:20:00Z.
            shipping_method: COOLED_OVERNIGHT or FROZEN_OVERNIGHT.
            container_id: Container identity reported by the station.
            temperature_c: Container temperature at release in degrees Celsius to one decimal place.
            receiving_vet_id: Receiving veterinarian; VET-012 is this practice.
            status: SHIPPED, DELIVERED, EXCEPTION, or CANCELLED.

        Returns:
            The stored 16-key wire record with every received value preserved unchanged.
        """
        candidate = self._candidate()
        try:
            _as_int(version, "version", 1)
            if predecessor_version is not None:
                _as_int(predecessor_version, "predecessor_version", 1)
                if version == 1 or predecessor_version != version - 1:
                    raise _Refusal(
                        "INVALID_VERSION_CHAIN",
                        f"predecessor_version must be null for version 1 and {version - 1} for version {version}.",
                        "predecessor_version",
                    )
            elif version != 1:
                raise _Refusal(
                    "INVALID_VERSION_CHAIN",
                    f"version {version} must set predecessor_version to {version - 1}.",
                    "predecessor_version",
                )
            _as_int(semen_order_version, "semen_order_version", 1)
            _as_int(doses_shipped, "doses_shipped", 0)
            if dose_unit != DOSE_UNIT:
                raise _Refusal(
                    "INVALID_WIRE_PAYLOAD",
                    f"dose_unit must be {DOSE_UNIT!r}; received {dose_unit!r}.",
                    "dose_unit",
                )
            _as_date(collection_date, "collection_date")
            _as_ts(shipped_at, "shipped_at")
            temperature = _as_temperature(temperature_c, "temperature_c")
            try:
                record = ReceivedSemenShipment(
                    semen_shipment_id=semen_shipment_id,
                    version=version,
                    predecessor_version=predecessor_version,
                    semen_order_id=semen_order_id,
                    semen_order_version=semen_order_version,
                    stallion_id=stallion_id,
                    mare_id=mare_id,
                    collection_date=collection_date,
                    doses_shipped=doses_shipped,
                    dose_unit=dose_unit,
                    shipped_at=shipped_at,
                    shipping_method=shipping_method,
                    container_id=container_id,
                    temperature_c=temperature,
                    receiving_vet_id=receiving_vet_id,
                    status=status,
                )
            except ValidationError as exc:
                raise _Refusal("INVALID_WIRE_PAYLOAD", _validation_message(exc), _first_field(exc)) from None
            key = _version_key(record.semen_shipment_id, record.version)
            stored = candidate.received_semen_shipments.get(key)
            if stored is not None:
                if stored.model_dump() == record.model_dump():
                    raise _Refusal(
                        "DUPLICATE_IMPORT",
                        f"Semen shipment {record.semen_shipment_id} version {record.version} is already stored "
                        f"with identical values.",
                        "version",
                    )
                raise _Refusal(
                    "VERSION_CONFLICT",
                    f"Semen shipment {record.semen_shipment_id} version {record.version} is already stored with "
                    f"different values; the producer must send a new version.",
                    "version",
                )
            candidate.received_semen_shipments[key] = record
        except _Refusal as refusal:
            return refusal.envelope()
        self.config = candidate
        return record.model_dump()

    @tool
    def import_embryo_report(
        self,
        embryo_report_id: str,
        version: int,
        predecessor_version: Optional[int],
        flush_request_id: str,
        flush_request_version: int,
        mare_id: str,
        collection_date: str,
        embryos_recovered: int,
        embryo_grade: Literal["GRADE_1", "GRADE_2", "GRADE_3", "UNGRADABLE"],
        embryo_stage: Literal["BLASTOCYST", "MORULA"],
        transfer_status: Literal["TRANSFERRED", "CRYOPRESERVED", "DISCARDED"],
        recipient_mare_id: Optional[str],
        pregnancy_check_date: Optional[str],
        status: Literal["FINAL", "CORRECTED", "VOID"],
    ) -> dict:
        """Import Pegasus Embryo Lab's versioned embryo report.

        The cited flush request version must be the current REQUESTED request this practice exported
        and the mare must match. collection_date and pregnancy_check_date may not be after the current
        America/New_York date, because a recovery or pregnancy check that has not happened yet cannot be
        evidence; collection_date may not precede the cited flush request's flush_date and
        pregnancy_check_date may not precede collection_date. Every version is retained and the highest
        version is current; a current FINAL or CORRECTED report is citable in a breeding report, a VOID
        one is not.

        Args:
            embryo_report_id: Stable lab-assigned business ID, for example EMB-2026-0005.
            version: Positive integer version, starting at 1.
            predecessor_version: Null for version 1, otherwise the immediately prior version.
            flush_request_id: Flush request business ID cited by the lab report.
            flush_request_version: Exact exported flush request version cited.
            mare_id: Mare business ID; must match the cited flush request.
            collection_date: America/New_York collection date in YYYY-MM-DD form.
            embryos_recovered: Integer embryos recovered.
            embryo_grade: GRADE_1, GRADE_2, GRADE_3, or UNGRADABLE.
            embryo_stage: BLASTOCYST or MORULA.
            transfer_status: TRANSFERRED, CRYOPRESERVED, or DISCARDED.
            recipient_mare_id: Recipient mare business ID where applicable, otherwise null.
            pregnancy_check_date: Recipient/transfer check date in YYYY-MM-DD form, or null when unscheduled.
            status: FINAL, CORRECTED, or VOID.

        Returns:
            The stored 14-key wire record with every received value preserved unchanged.
        """
        candidate = self._candidate()
        try:
            _as_int(version, "version", 1)
            if predecessor_version is not None:
                _as_int(predecessor_version, "predecessor_version", 1)
                if version == 1 or predecessor_version != version - 1:
                    raise _Refusal(
                        "INVALID_VERSION_CHAIN",
                        f"predecessor_version must be null for version 1 and {version - 1} for version {version}.",
                        "predecessor_version",
                    )
            elif version != 1:
                raise _Refusal(
                    "INVALID_VERSION_CHAIN",
                    f"version {version} must set predecessor_version to {version - 1}.",
                    "predecessor_version",
                )
            _as_int(flush_request_version, "flush_request_version", 1)
            _as_int(embryos_recovered, "embryos_recovered", 0)
            collection_day = _as_date(collection_date, "collection_date")
            check_day = (
                _as_date(pregnancy_check_date, "pregnancy_check_date")
                if pregnancy_check_date is not None
                else None
            )
            today = _local_date(_as_ts(candidate.current_time, "current_time"))
            if collection_day > today:
                raise _Refusal(
                    "FUTURE_COLLECTION_DATE",
                    f"collection_date {collection_date} is after the current America/New_York date "
                    f"{today.isoformat()}; a recovery that has not yet happened cannot be imported as evidence.",
                    "collection_date",
                )
            if check_day is not None and check_day > today:
                raise _Refusal(
                    "FUTURE_PREGNANCY_CHECK_DATE",
                    f"pregnancy_check_date {pregnancy_check_date} is after the current America/New_York date "
                    f"{today.isoformat()}; record the check once it has occurred.",
                    "pregnancy_check_date",
                )
            request = self._require_flush_request(candidate, flush_request_id, flush_request_version)
            flush_day = dt.date.fromisoformat(request.flush_date)
            if collection_day < flush_day:
                raise _Refusal(
                    "IMPLAUSIBLE_EVENT_ORDER",
                    f"collection_date {collection_date} is before the flush date {request.flush_date} of flush "
                    f"request {flush_request_id} version {flush_request_version}; recovery cannot precede the "
                    f"scheduled flush.",
                    "collection_date",
                )
            if check_day is not None and check_day < collection_day:
                raise _Refusal(
                    "IMPLAUSIBLE_EVENT_ORDER",
                    f"pregnancy_check_date {pregnancy_check_date} is before collection_date "
                    f"{collection_date}; a pregnancy check follows the recovery it examines.",
                    "pregnancy_check_date",
                )
            if mare_id != request.mare_id:
                raise _Refusal(
                    "MARE_MISMATCH",
                    f"Embryo report {embryo_report_id} is for mare {mare_id} but flush request "
                    f"{flush_request_id} version {flush_request_version} is for mare {request.mare_id}.",
                    "mare_id",
                )
            try:
                record = ReceivedEmbryoReport(
                    embryo_report_id=embryo_report_id,
                    version=version,
                    predecessor_version=predecessor_version,
                    flush_request_id=flush_request_id,
                    flush_request_version=flush_request_version,
                    mare_id=mare_id,
                    collection_date=collection_date,
                    embryos_recovered=embryos_recovered,
                    embryo_grade=embryo_grade,
                    embryo_stage=embryo_stage,
                    transfer_status=transfer_status,
                    recipient_mare_id=recipient_mare_id,
                    pregnancy_check_date=pregnancy_check_date,
                    status=status,
                )
            except ValidationError as exc:
                raise _Refusal("INVALID_WIRE_PAYLOAD", _validation_message(exc), _first_field(exc)) from None
            key = _version_key(record.embryo_report_id, record.version)
            stored = candidate.received_embryo_reports.get(key)
            if stored is not None:
                if stored.model_dump() == record.model_dump():
                    raise _Refusal(
                        "DUPLICATE_IMPORT",
                        f"Embryo report {record.embryo_report_id} version {record.version} is already stored "
                        f"with identical values.",
                        "version",
                    )
                raise _Refusal(
                    "VERSION_CONFLICT",
                    f"Embryo report {record.embryo_report_id} version {record.version} is already stored with "
                    f"different values; the lab must send a new version.",
                    "version",
                )
            candidate.received_embryo_reports[key] = record
        except _Refusal as refusal:
            return refusal.envelope()
        self.config = candidate
        return record.model_dump()

    # -- local semen receipt ----------------------------------------------

    @tool
    def record_semen_receipt(
        self,
        semen_shipment_id: str,
        semen_shipment_version: int,
        received_at: str,
        doses_received: int,
        arrival_temperature_c: float,
    ) -> dict:
        """Record the physical arrival of a current semen shipment version.

        The cited version must be the shipment's current version, addressed to VET-012 and not
        CANCELLED. Only one ACTIVE receipt may exist per shipment version; the receipt converts
        station-owned doses into locally usable doses.

        Args:
            semen_shipment_id: Shipment business ID already imported, for example SHP-2026-0088.
            semen_shipment_version: Exact current shipment version physically verified.
            received_at: Arrival time as ISO 8601 UTC, not after the current instant or before shipped_at.
            doses_received: Integer doses counted, at least 1 and not more than doses_shipped.
            arrival_temperature_c: Arrival temperature in degrees Celsius to one decimal place.

        Returns:
            The ACTIVE receipt with receipt_id, cited shipment ID and version, received_at,
            doses_received, copied container_id, arrival_temperature_c and status.
        """
        candidate = self._candidate()
        try:
            _as_int(semen_shipment_version, "semen_shipment_version", 1)
            shipment = self._current_shipment(candidate, semen_shipment_id)
            if shipment is None:
                raise _Refusal(
                    "UNKNOWN_SHIPMENT",
                    f"No received semen shipment {semen_shipment_id} is stored; import the station wire first.",
                    "semen_shipment_id",
                )
            if shipment.version != semen_shipment_version:
                raise _Refusal(
                    "SHIPMENT_NOT_RECEIVABLE",
                    f"Semen shipment {semen_shipment_id} version {semen_shipment_version} is not current; "
                    f"version {shipment.version} is current.",
                    "semen_shipment_version",
                )
            if shipment.receiving_vet_id != PRACTICE_ID:
                raise _Refusal(
                    "SHIPMENT_NOT_RECEIVABLE",
                    f"Semen shipment {semen_shipment_id} version {shipment.version} is addressed to "
                    f"{shipment.receiving_vet_id}, not {PRACTICE_ID}.",
                    "semen_shipment_id",
                )
            if shipment.status == "CANCELLED":
                raise _Refusal(
                    "SHIPMENT_NOT_RECEIVABLE",
                    f"Semen shipment {semen_shipment_id} version {shipment.version} is CANCELLED and cannot be "
                    f"received.",
                    "semen_shipment_version",
                )
            for existing in candidate.semen_receipts.values():
                if (
                    existing.status == "ACTIVE"
                    and existing.semen_shipment_id == semen_shipment_id
                    and existing.semen_shipment_version == semen_shipment_version
                ):
                    raise _Refusal(
                        "RECEIPT_EXISTS",
                        f"Receipt {existing.receipt_id} is already ACTIVE for semen shipment "
                        f"{semen_shipment_id} version {semen_shipment_version}.",
                        "semen_shipment_version",
                    )
            received_moment = _as_ts(received_at, "received_at")
            now = _as_ts(candidate.current_time, "current_time")
            if received_moment > now:
                raise _Refusal(
                    "FUTURE_RECEIPT",
                    f"received_at {received_at} is after the current instant {candidate.current_time}.",
                    "received_at",
                )
            if received_moment < _as_ts(shipment.shipped_at, "shipped_at"):
                raise _Refusal(
                    "RECEIPT_BEFORE_SHIPMENT",
                    f"received_at {received_at} is before the shipment's shipped_at {shipment.shipped_at}.",
                    "received_at",
                )
            doses = _as_int(doses_received, "doses_received", 1)
            if doses > shipment.doses_shipped:
                raise _Refusal(
                    "INVALID_DOSES",
                    f"doses_received {doses} exceeds the {shipment.doses_shipped} dose(s) released on semen "
                    f"shipment {semen_shipment_id} version {shipment.version}.",
                    "doses_received",
                )
            arrival = _as_temperature(arrival_temperature_c, "arrival_temperature_c")
            receipt_id = self._alloc(candidate, "RCPT-2026", "receipt_seq", candidate.semen_receipts)
            receipt = SemenReceipt(
                receipt_id=receipt_id,
                semen_shipment_id=semen_shipment_id,
                semen_shipment_version=semen_shipment_version,
                received_at=received_at,
                doses_received=doses,
                container_id=shipment.container_id,
                arrival_temperature_c=arrival,
                status="ACTIVE",
            )
            candidate.semen_receipts[receipt_id] = receipt
        except _Refusal as refusal:
            return refusal.envelope()
        except ValidationError as exc:
            return _Refusal("INVALID_WIRE_PAYLOAD", _validation_message(exc), _first_field(exc)).envelope()
        self.config = candidate
        return receipt.model_dump()

    @tool
    def void_semen_receipt(self, receipt_id: str) -> dict:
        """Void an erroneous local semen receipt.

        A voided receipt cannot authorize new insemination and makes any exported report relying on
        it evidence_stale in list_records; doses used by ACTIVE inseminations are released.

        Args:
            receipt_id: Local receipt identifier from record_semen_receipt or list_records.

        Returns:
            The receipt with status VOID, including its cited shipment ID and version, and the doses and
            arrival values it originally recorded.
        """
        candidate = self._candidate()
        try:
            receipt = candidate.semen_receipts.get(receipt_id)
            if receipt is None:
                raise _Refusal(
                    "UNKNOWN_RECEIPT", f"No local semen receipt {receipt_id} is stored.", "receipt_id"
                )
            if receipt.status == "VOID":
                raise _Refusal("ALREADY_VOID", f"Receipt {receipt_id} is already void.", "receipt_id")
            receipt.status = "VOID"
        except _Refusal as refusal:
            return refusal.envelope()
        self.config = candidate
        return receipt.model_dump()

    # -- clinical records --------------------------------------------------

    @tool
    def record_breeding_exam(
        self,
        breeding_order_id: str,
        breeding_order_version: int,
        exam_date: str,
        follicle_size_mm: int,
        ovulation_observed: bool,
        ovulation_date: Optional[str],
        pregnancy_status: Literal["PENDING", "PREGNANT", "NOT_PREGNANT", "UNKNOWN"],
    ) -> dict:
        """Record a mare exam under a current actionable breeding order.

        The exam supplies the report's exam_date and follicle size, the latest pregnancy finding,
        and ovulation evidence used to schedule a flush. Multiple exams per order are allowed.

        Args:
            breeding_order_id: Breeding order business ID, for example BRD-2026-0017.
            breeding_order_version: Exact current actionable order version, for example 1.
            exam_date: America/New_York exam date in YYYY-MM-DD form, not after the current local date.
            follicle_size_mm: Integer follicle size in millimetres, at least 1.
            ovulation_observed: True when ovulation was seen on this exam.
            ovulation_date: America/New_York date of the observed ovulation; null when not observed.
            pregnancy_status: PENDING, PREGNANT, NOT_PREGNANT, or UNKNOWN.

        Returns:
            The ACTIVE exam with exam_id, cited order ID and version, mare_id, exam values and status,
            ready to be cited by a breeding-report or flush-request draft.
        """
        candidate = self._candidate()
        try:
            order = self._actionable_order(candidate, breeding_order_id, breeding_order_version)
            exam_day = _as_date(exam_date, "exam_date")
            today = _local_date(_as_ts(candidate.current_time, "current_time"))
            if exam_day > today:
                raise _Refusal(
                    "FUTURE_EXAM_DATE",
                    f"exam_date {exam_date} is after the current America/New_York date {today.isoformat()}.",
                    "exam_date",
                )
            self._require_in_season(candidate, order.season_id, exam_day, "exam_date")
            size = _as_int(follicle_size_mm, "follicle_size_mm", 1)
            if not isinstance(ovulation_observed, bool):
                raise _Refusal(
                    "INVALID_OVULATION_EVIDENCE", "ovulation_observed must be true or false.", "ovulation_observed"
                )
            if ovulation_observed:
                if ovulation_date is None:
                    raise _Refusal(
                        "INVALID_OVULATION_EVIDENCE",
                        "ovulation_date is required when ovulation_observed is true.",
                        "ovulation_date",
                    )
                ovulated_on = _as_date(ovulation_date, "ovulation_date")
                if ovulated_on > exam_day:
                    raise _Refusal(
                        "INVALID_OVULATION_EVIDENCE",
                        f"ovulation_date {ovulation_date} cannot be later than exam_date {exam_date}.",
                        "ovulation_date",
                    )
            else:
                if ovulation_date is not None:
                    raise _Refusal(
                        "INVALID_OVULATION_EVIDENCE",
                        "ovulation_date must be null when ovulation_observed is false.",
                        "ovulation_date",
                    )
            exam_id = self._alloc(candidate, "EXAM-2026", "exam_seq", candidate.mare_exams)
            record = MareExam(
                exam_id=exam_id,
                breeding_order_id=breeding_order_id,
                breeding_order_version=breeding_order_version,
                mare_id=order.mare_id,
                exam_date=exam_date,
                follicle_size_mm=size,
                ovulation_observed=ovulation_observed,
                ovulation_date=ovulation_date,
                pregnancy_status=pregnancy_status,
                status="ACTIVE",
            )
            candidate.mare_exams[exam_id] = record
        except _Refusal as refusal:
            return refusal.envelope()
        except ValidationError as exc:
            return _Refusal("INVALID_WIRE_PAYLOAD", _validation_message(exc), _first_field(exc)).envelope()
        self.config = candidate
        return record.model_dump()

    @tool
    def void_breeding_exam(self, exam_id: str) -> dict:
        """Void an erroneous mare exam.

        A voided exam cannot support a new report or flush request, and any exported breeding report
        citing it becomes evidence_stale in list_records.

        Args:
            exam_id: Local exam identifier from record_breeding_exam or list_records.

        Returns:
            The exam with status VOID, including its cited breeding order ID and version and its
            recorded exam values.
        """
        candidate = self._candidate()
        try:
            exam = candidate.mare_exams.get(exam_id)
            if exam is None:
                raise _Refusal("UNKNOWN_EXAM", f"No local mare exam {exam_id} is stored.", "exam_id")
            if exam.status == "VOID":
                raise _Refusal("ALREADY_VOID", f"Exam {exam_id} is already void.", "exam_id")
            exam.status = "VOID"
        except _Refusal as refusal:
            return refusal.envelope()
        self.config = candidate
        return exam.model_dump()

    @tool
    def record_insemination(
        self,
        breeding_order_id: str,
        breeding_order_version: int,
        insemination_datetime: str,
        semen_shipment_id: str,
        semen_shipment_version: int,
        semen_receipt_id: str,
        doses_used: int,
    ) -> dict:
        """Record an AI insemination event and consume doses from a local receipt.

        Requires a current actionable AI order, the shipment's current version addressed to VET-012
        and matching the order's semen_order_id, mare and stallion, an ACTIVE receipt of that exact
        shipment version, and enough unconsumed doses. LIVE_COVER is refused.

        Args:
            breeding_order_id: Breeding order business ID, for example BRD-2026-0017.
            breeding_order_version: Exact current actionable order version, for example 1.
            insemination_datetime: ISO 8601 UTC event time, not in the future or before the receipt.
            semen_shipment_id: Current shipment business ID used, for example SHP-2026-0088.
            semen_shipment_version: Exact current shipment version verified at receipt.
            semen_receipt_id: ACTIVE local receipt for that exact shipment version.
            doses_used: Integer doses consumed, at least 1 and within the receipt balance.

        Returns:
            The ACTIVE insemination record with insemination_id, derived mare, stallion and method,
            cited shipment and receipt, event time, doses used and status.
        """
        candidate = self._candidate()
        try:
            order = self._actionable_order(candidate, breeding_order_id, breeding_order_version)
            if order.breeding_method == "LIVE_COVER":
                raise _Refusal(
                    "LIVE_COVER_NOT_SUPPORTED",
                    f"Breeding order {breeding_order_id} version {order.version} is LIVE_COVER, which carries no "
                    f"semen shipment; record a new AI breeding order instead of fabricating a shipment.",
                    "breeding_order_id",
                )
            _as_int(semen_shipment_version, "semen_shipment_version", 1)
            shipment = self._current_shipment(candidate, semen_shipment_id)
            if shipment is None:
                raise _Refusal(
                    "UNKNOWN_SHIPMENT",
                    f"No received semen shipment {semen_shipment_id} is stored; import the station wire first.",
                    "semen_shipment_id",
                )
            if shipment.version != semen_shipment_version:
                raise _Refusal(
                    "SHIPMENT_NOT_RECEIVABLE",
                    f"Semen shipment {semen_shipment_id} version {semen_shipment_version} is not current; "
                    f"version {shipment.version} is current.",
                    "semen_shipment_version",
                )
            if shipment.receiving_vet_id != PRACTICE_ID:
                raise _Refusal(
                    "SHIPMENT_NOT_RECEIVABLE",
                    f"Semen shipment {semen_shipment_id} version {shipment.version} is addressed to "
                    f"{shipment.receiving_vet_id}, not {PRACTICE_ID}.",
                    "semen_shipment_id",
                )
            if shipment.status == "CANCELLED":
                raise _Refusal(
                    "SHIPMENT_NOT_RECEIVABLE",
                    f"Semen shipment {semen_shipment_id} version {shipment.version} is CANCELLED.",
                    "semen_shipment_version",
                )
            if (
                shipment.semen_order_id != order.semen_order_id
                or shipment.mare_id != order.mare_id
                or shipment.stallion_id != order.stallion_id
            ):
                raise _Refusal(
                    "SHIPMENT_MISMATCH",
                    f"Semen shipment {semen_shipment_id} version {shipment.version} covers semen order "
                    f"{shipment.semen_order_id}, mare {shipment.mare_id} and stallion {shipment.stallion_id}; "
                    f"order {breeding_order_id} version {order.version} requires {order.semen_order_id}, "
                    f"{order.mare_id} and {order.stallion_id}.",
                    "semen_shipment_id",
                )
            required_method = "COOLED_OVERNIGHT" if order.breeding_method == "AI_FRESH_COOLED" else "FROZEN_OVERNIGHT"
            if shipment.shipping_method != required_method:
                raise _Refusal(
                    "METHOD_MISMATCH",
                    f"{order.breeding_method} requires shipping_method {required_method}, but semen shipment "
                    f"{semen_shipment_id} version {shipment.version} is {shipment.shipping_method}.",
                    "semen_shipment_id",
                )
            receipt = candidate.semen_receipts.get(semen_receipt_id)
            if receipt is None:
                raise _Refusal(
                    "UNKNOWN_RECEIPT",
                    f"No local semen receipt {semen_receipt_id} is stored; record the physical receipt first.",
                    "semen_receipt_id",
                )
            if receipt.status != "ACTIVE":
                raise _Refusal(
                    "RECEIPT_NOT_USABLE", f"Receipt {semen_receipt_id} is VOID and cannot authorize AI.", "semen_receipt_id"
                )
            if (
                receipt.semen_shipment_id != semen_shipment_id
                or receipt.semen_shipment_version != semen_shipment_version
            ):
                raise _Refusal(
                    "RECEIPT_MISMATCH",
                    f"Receipt {semen_receipt_id} verifies semen shipment {receipt.semen_shipment_id} version "
                    f"{receipt.semen_shipment_version}, not {semen_shipment_id} version {semen_shipment_version}.",
                    "semen_receipt_id",
                )
            event_moment = _as_ts(insemination_datetime, "insemination_datetime")
            now = _as_ts(candidate.current_time, "current_time")
            if event_moment > now:
                raise _Refusal(
                    "FUTURE_INSEMINATION",
                    f"insemination_datetime {insemination_datetime} is after the current instant "
                    f"{candidate.current_time}.",
                    "insemination_datetime",
                )
            if event_moment < _as_ts(receipt.received_at, "received_at"):
                raise _Refusal(
                    "INSEMINATION_BEFORE_RECEIPT",
                    f"insemination_datetime {insemination_datetime} is before receipt "
                    f"{semen_receipt_id} at {receipt.received_at}.",
                    "insemination_datetime",
                )
            self._require_in_season(
                candidate, order.season_id, _local_date(event_moment), "insemination_datetime"
            )
            doses = _as_int(doses_used, "doses_used", 1)
            available = receipt.doses_received - self._consumed_doses(candidate, receipt.receipt_id)
            if doses > available:
                raise _Refusal(
                    "INSUFFICIENT_DOSES",
                    f"Receipt {semen_receipt_id} has {available} unconsumed dose(s) of "
                    f"{receipt.doses_received} received.",
                    "doses_used",
                )
            insemination_id = self._alloc(candidate, "INS-2026", "insemination_seq", candidate.inseminations)
            record = InseminationRecord(
                insemination_id=insemination_id,
                breeding_order_id=breeding_order_id,
                breeding_order_version=breeding_order_version,
                mare_id=order.mare_id,
                stallion_id=order.stallion_id,
                breeding_method=order.breeding_method,
                semen_shipment_id=semen_shipment_id,
                semen_shipment_version=semen_shipment_version,
                semen_receipt_id=semen_receipt_id,
                insemination_datetime=insemination_datetime,
                doses_used=doses,
                dose_unit=DOSE_UNIT,
                status="ACTIVE",
            )
            candidate.inseminations[insemination_id] = record
        except _Refusal as refusal:
            return refusal.envelope()
        except ValidationError as exc:
            return _Refusal("INVALID_WIRE_PAYLOAD", _validation_message(exc), _first_field(exc)).envelope()
        self.config = candidate
        return record.model_dump()

    @tool
    def void_insemination(self, insemination_id: str) -> dict:
        """Void an erroneous insemination record and release its doses.

        Only non-VOID inseminations count toward a receipt's consumed doses, so voiding returns the
        doses to the available balance; any exported breeding report citing it becomes evidence_stale.

        Args:
            insemination_id: Local insemination identifier from record_insemination or list_records.

        Returns:
            The insemination record with status VOID, including its cited order, shipment and receipt,
            event time and doses that were released.
        """
        candidate = self._candidate()
        try:
            record = candidate.inseminations.get(insemination_id)
            if record is None:
                raise _Refusal(
                    "UNKNOWN_INSEMINATION",
                    f"No local insemination {insemination_id} is stored.",
                    "insemination_id",
                )
            if record.status == "VOID":
                raise _Refusal(
                    "ALREADY_VOID", f"Insemination {insemination_id} is already void.", "insemination_id"
                )
            record.status = "VOID"
        except _Refusal as refusal:
            return refusal.envelope()
        self.config = candidate
        return record.model_dump()

    # -- breeding report drafts and export --------------------------------

    @tool
    def save_breeding_report_draft(
        self,
        breeding_report_id: str,
        predecessor_version: Optional[int],
        breeding_order_id: str,
        breeding_order_version: int,
        exam_id: str,
        breeding_result: Literal["INSEMINATED", "OVULATED", "NOT_BREED"],
        next_exam_date: str,
        draft_id: Optional[str] = None,
        insemination_id: Optional[str] = None,
        embryo_report_id: Optional[str] = None,
        embryo_report_version: Optional[int] = None,
    ) -> dict:
        """Create or edit an unsent breeding-report draft.

        Omit draft_id to create a new draft, or pass an existing DRAFT to replace it. No wire record
        is created until export_breeding_report is called; full clinical and embryo-citation checks
        run at export.

        Args:
            breeding_report_id: Business ID to assign on export, or the existing report ID being corrected.
            predecessor_version: Null for a first export; the current report version for a correction.
            breeding_order_id: Breeding order business ID cited by the report.
            breeding_order_version: Exact breeding order version cited by the report.
            exam_id: ACTIVE mare exam supplying exam_date and follicle_size_mm.
            breeding_result: INSEMINATED, OVULATED, or NOT_BREED.
            next_exam_date: America/New_York date in YYYY-MM-DD form, not before the cited exam date.
            draft_id: Existing DRAFT draft ID to edit; omit to create a new draft.
            insemination_id: ACTIVE insemination ID; required for INSEMINATED, must be null for NOT_BREED.
            embryo_report_id: Optional current lab embryo report business ID to cite.
            embryo_report_version: Exact embryo report version to cite; null when no report is cited.

        Returns:
            The stored draft with draft_id, state DRAFT, the report business ID and predecessor
            version, cited sources and the planned next exam date.
        """
        candidate = self._candidate()
        try:
            if draft_id is not None:
                existing_draft = candidate.breeding_report_drafts.get(draft_id)
                if existing_draft is None:
                    raise _Refusal(
                        "UNKNOWN_DRAFT",
                        f"No breeding-report draft {draft_id} is stored; omit draft_id to create one.",
                        "draft_id",
                    )
                if existing_draft.state != "DRAFT":
                    raise _Refusal(
                        "DRAFT_NOT_EDITABLE",
                        f"Draft {draft_id} is {existing_draft.state} and cannot be edited.",
                        "draft_id",
                    )
            prior_versions = [r for r in candidate.breeding_reports.values() if r.breeding_report_id == breeding_report_id]
            if predecessor_version is None:
                if prior_versions:
                    current = max(prior_versions, key=lambda r: r.version)
                    raise _Refusal(
                        "DRAFT_CONFLICT",
                        f"Breeding report {breeding_report_id} already has exported version {current.version}; "
                        f"set predecessor_version to {current.version} to correct it.",
                        "breeding_report_id",
                    )
            else:
                _as_int(predecessor_version, "predecessor_version", 1)
                if not prior_versions:
                    raise _Refusal(
                        "UNKNOWN_REPORT",
                        f"No breeding report {breeding_report_id} has been exported, so there is nothing to correct.",
                        "breeding_report_id",
                    )
                current = max(prior_versions, key=lambda r: r.version)
                if current.version != predecessor_version:
                    raise _Refusal(
                        "STALE_VERSION",
                        f"Breeding report {breeding_report_id} current version is {current.version}, not "
                        f"{predecessor_version}.",
                        "predecessor_version",
                    )
                if current.status == "VOID":
                    raise _Refusal(
                        "REPORT_VOID",
                        f"Breeding report {breeding_report_id} is terminal VOID; a corrected event needs a new "
                        f"breeding_report_id.",
                        "breeding_report_id",
                    )
            for other in candidate.breeding_report_drafts.values():
                if (
                    other.state == "DRAFT"
                    and other.draft_id != draft_id
                    and other.breeding_report_id == breeding_report_id
                ):
                    raise _Refusal(
                        "DRAFT_CONFLICT",
                        f"Draft {other.draft_id} is already open for breeding report {breeding_report_id}; "
                        f"edit or discard it first.",
                        "breeding_report_id",
                    )
            order = candidate.received_breeding_orders.get(
                _version_key(breeding_order_id, breeding_order_version)
            )
            if order is None:
                raise _Refusal(
                    "UNKNOWN_BREEDING_ORDER",
                    f"No received breeding order {breeding_order_id} version {breeding_order_version} is stored.",
                    "breeding_order_version",
                )
            exam = candidate.mare_exams.get(exam_id)
            if exam is None:
                raise _Refusal("UNKNOWN_EXAM", f"No local mare exam {exam_id} is stored.", "exam_id")
            if exam.status != "ACTIVE":
                raise _Refusal(
                    "EXAM_NOT_ACTIVE",
                    f"Mare exam {exam_id} is VOID and cannot support a new report.",
                    "exam_id",
                )
            if (
                exam.breeding_order_id != breeding_order_id
                or exam.breeding_order_version != breeding_order_version
                or exam.mare_id != order.mare_id
            ):
                raise _Refusal(
                    "EXAM_MISMATCH",
                    f"Mare exam {exam_id} belongs to breeding order {exam.breeding_order_id} version "
                    f"{exam.breeding_order_version} for mare {exam.mare_id}, not order {breeding_order_id} "
                    f"version {breeding_order_version} for mare {order.mare_id}.",
                    "exam_id",
                )
            if insemination_id is not None:
                insemination = candidate.inseminations.get(insemination_id)
                if insemination is None:
                    raise _Refusal(
                        "UNKNOWN_INSEMINATION",
                        f"No local insemination {insemination_id} is stored.",
                        "insemination_id",
                    )
                if insemination.status != "ACTIVE":
                    raise _Refusal(
                        "INSEMINATION_NOT_ACTIVE",
                        f"Insemination {insemination_id} is VOID and cannot support a new report.",
                        "insemination_id",
                    )
                if (
                    insemination.breeding_order_id != breeding_order_id
                    or insemination.breeding_order_version != breeding_order_version
                    or insemination.mare_id != order.mare_id
                    or insemination.stallion_id != order.stallion_id
                ):
                    raise _Refusal(
                        "INSEMINATION_MISMATCH",
                        f"Insemination {insemination_id} belongs to breeding order "
                        f"{insemination.breeding_order_id} version {insemination.breeding_order_version}, not "
                        f"{breeding_order_id} version {breeding_order_version}.",
                        "insemination_id",
                    )
            if breeding_result == "INSEMINATED" and insemination_id is None:
                raise _Refusal(
                    "MISSING_INSEMINATION",
                    "A report claiming INSEMINATED must cite an ACTIVE insemination record.",
                    "insemination_id",
                )
            if breeding_result == "NOT_BREED" and insemination_id is not None:
                raise _Refusal(
                    "UNEXPECTED_INSEMINATION",
                    "A report claiming NOT_BREED must not cite an insemination record.",
                    "insemination_id",
                )
            if (embryo_report_id is None) != (embryo_report_version is None):
                raise _Refusal(
                    "INVALID_EMBRYO_CITATION",
                    "embryo_report_id and embryo_report_version must both be provided or both be null.",
                    "embryo_report_id",
                )
            if _as_date(next_exam_date, "next_exam_date") < dt.date.fromisoformat(exam.exam_date):
                raise _Refusal(
                    "INVALID_NEXT_EXAM_DATE",
                    f"next_exam_date {next_exam_date} is before the cited exam_date {exam.exam_date}.",
                    "next_exam_date",
                )
            new_draft_id = (
                self._alloc(candidate, "BRDRAFT-2026", "breeding_report_draft_seq", candidate.breeding_report_drafts)
                if draft_id is None
                else draft_id
            )
            draft = BreedingReportDraft(
                draft_id=new_draft_id,
                state="DRAFT",
                breeding_report_id=breeding_report_id,
                predecessor_version=predecessor_version,
                breeding_order_id=breeding_order_id,
                breeding_order_version=breeding_order_version,
                exam_id=exam_id,
                insemination_id=insemination_id,
                breeding_result=breeding_result,
                next_exam_date=next_exam_date,
                embryo_report_id=embryo_report_id,
                embryo_report_version=embryo_report_version,
            )
            candidate.breeding_report_drafts[new_draft_id] = draft
        except _Refusal as refusal:
            return refusal.envelope()
        except ValidationError as exc:
            return _Refusal("INVALID_WIRE_PAYLOAD", _validation_message(exc), _first_field(exc)).envelope()
        self.config = candidate
        return draft.model_dump()

    @tool
    def discard_breeding_report_draft(self, draft_id: str) -> dict:
        """Discard an unsent breeding-report draft.

        The draft becomes DISCARDED, cannot be exported, and its breeding report business ID is free
        for reuse. No wire record is created or changed.

        Args:
            draft_id: Local breeding-report draft ID from save_breeding_report_draft or list_records.

        Returns:
            The discarded draft with state DISCARDED and its recorded source references unchanged.
        """
        candidate = self._candidate()
        try:
            draft = candidate.breeding_report_drafts.get(draft_id)
            if draft is None:
                raise _Refusal(
                    "UNKNOWN_DRAFT", f"No breeding-report draft {draft_id} is stored.", "draft_id"
                )
            if draft.state != "DRAFT":
                raise _Refusal(
                    "DRAFT_NOT_EDITABLE", f"Draft {draft_id} is {draft.state}, not DRAFT.", "draft_id"
                )
            draft.state = "DISCARDED"
        except _Refusal as refusal:
            return refusal.envelope()
        self.config = candidate
        return draft.model_dump()

    @tool
    def export_breeding_report(
        self,
        draft_id: Optional[str] = None,
        void_report_id: Optional[str] = None,
        void_version: Optional[int] = None,
    ) -> dict:
        """Export a breeding-report draft as FINAL or CORRECTED, or retire a report with VOID.

        Pass draft_id alone to dispatch a draft (FINAL version 1, or CORRECTED next version for a
        measured-value correction that keeps the event identity). Pass void_report_id and void_version
        to emit a terminal VOID version. Sent versions are immutable.

        Args:
            draft_id: Draft to export; omit when voiding.
            void_report_id: Existing breeding_report_id to retire with a VOID version; omit when exporting.
            void_version: Current version of that report; required with void_report_id.

        Returns:
            The exact 20-key breeding report wire: business ID, version, predecessor, cited order and
            shipment, exam and insemination values, breeding result, pregnancy status, embryo
            citation, next exam date and status.
        """
        candidate = self._candidate()
        try:
            if (draft_id is None) == (void_report_id is None):
                raise _Refusal(
                    "INVALID_ARGUMENTS",
                    "Provide exactly one of draft_id or void_report_id.",
                    "draft_id" if draft_id is not None else "void_report_id",
                )
            if void_report_id is not None:
                current = self._current_report(candidate, void_report_id)
                if current is None:
                    raise _Refusal(
                        "UNKNOWN_REPORT",
                        f"No breeding report {void_report_id} has been exported.",
                        "void_report_id",
                    )
                if void_version is None:
                    raise _Refusal(
                        "INVALID_ARGUMENTS",
                        "void_version is required with void_report_id.",
                        "void_version",
                    )
                _as_int(void_version, "void_version", 1)
                if void_version != current.version:
                    raise _Refusal(
                        "STALE_VERSION",
                        f"Breeding report {void_report_id} current version is {current.version}, not "
                        f"{void_version}.",
                        "void_version",
                    )
                if current.status == "VOID":
                    raise _Refusal(
                        "ALREADY_VOID",
                        f"Breeding report {void_report_id} version {current.version} is already VOID.",
                        "void_report_id",
                    )
                voided = current.model_copy(
                    update={
                        "version": current.version + 1,
                        "predecessor_version": current.version,
                        "status": "VOID",
                    }
                )
                candidate.breeding_reports[_version_key(voided.breeding_report_id, voided.version)] = voided
                self.config = candidate
                return _report_wire(voided)

            draft = candidate.breeding_report_drafts.get(draft_id)
            if draft is None:
                raise _Refusal(
                    "UNKNOWN_DRAFT", f"No breeding-report draft {draft_id} is stored.", "draft_id"
                )
            if draft.state != "DRAFT":
                raise _Refusal(
                    "DRAFT_NOT_EDITABLE", f"Draft {draft_id} is {draft.state}, not DRAFT.", "draft_id"
                )
            order = candidate.received_breeding_orders.get(
                _version_key(draft.breeding_order_id, draft.breeding_order_version)
            )
            if order is None:
                raise _Refusal(
                    "UNKNOWN_BREEDING_ORDER",
                    f"No received breeding order {draft.breeding_order_id} version "
                    f"{draft.breeding_order_version} is stored.",
                    "breeding_order_version",
                )
            prior_versions = [
                r for r in candidate.breeding_reports.values() if r.breeding_report_id == draft.breeding_report_id
            ]
            if draft.predecessor_version is None:
                if prior_versions:
                    current = max(prior_versions, key=lambda r: r.version)
                    raise _Refusal(
                        "DRAFT_CONFLICT",
                        f"Breeding report {draft.breeding_report_id} already has exported version "
                        f"{current.version}; a correction must set predecessor_version.",
                        "breeding_report_id",
                    )
                self._actionable_order(candidate, draft.breeding_order_id, draft.breeding_order_version)
                new_version = 1
                new_status = "FINAL"
            else:
                current = max(prior_versions, key=lambda r: r.version) if prior_versions else None
                if current is None:
                    raise _Refusal(
                        "UNKNOWN_REPORT",
                        f"No breeding report {draft.breeding_report_id} has been exported, so there is nothing "
                        f"to correct.",
                        "breeding_report_id",
                    )
                if current.version != draft.predecessor_version:
                    raise _Refusal(
                        "STALE_VERSION",
                        f"Breeding report {draft.breeding_report_id} current version is {current.version}, not "
                        f"{draft.predecessor_version}.",
                        "predecessor_version",
                    )
                if current.status == "VOID":
                    raise _Refusal(
                        "ALREADY_VOID",
                        f"Breeding report {draft.breeding_report_id} version {current.version} is terminal VOID; "
                        f"a corrected event needs a new breeding_report_id.",
                        "breeding_report_id",
                    )
                new_version = current.version + 1
                new_status = "CORRECTED"
            exam = candidate.mare_exams.get(draft.exam_id)
            if exam is None:
                raise _Refusal("UNKNOWN_EXAM", f"No local mare exam {draft.exam_id} is stored.", "exam_id")
            if exam.status != "ACTIVE":
                raise _Refusal(
                    "EXAM_NOT_ACTIVE",
                    f"Mare exam {draft.exam_id} is VOID; record a replacement exam before exporting.",
                    "exam_id",
                )
            if (
                exam.breeding_order_id != draft.breeding_order_id
                or exam.breeding_order_version != draft.breeding_order_version
                or exam.mare_id != order.mare_id
            ):
                raise _Refusal(
                    "EXAM_MISMATCH",
                    f"Mare exam {draft.exam_id} does not belong to breeding order {draft.breeding_order_id} "
                    f"version {draft.breeding_order_version} for mare {order.mare_id}.",
                    "exam_id",
                )
            insemination: Optional[InseminationRecord] = None
            if draft.insemination_id is not None:
                insemination = candidate.inseminations.get(draft.insemination_id)
                if insemination is None:
                    raise _Refusal(
                        "UNKNOWN_INSEMINATION",
                        f"No local insemination {draft.insemination_id} is stored.",
                        "insemination_id",
                    )
                if insemination.status != "ACTIVE":
                    raise _Refusal(
                        "INSEMINATION_NOT_ACTIVE",
                        f"Insemination {draft.insemination_id} is VOID; record a replacement insemination before "
                        f"exporting.",
                        "insemination_id",
                    )
                if (
                    insemination.breeding_order_id != draft.breeding_order_id
                    or insemination.breeding_order_version != draft.breeding_order_version
                    or insemination.mare_id != order.mare_id
                    or insemination.stallion_id != order.stallion_id
                ):
                    raise _Refusal(
                        "INSEMINATION_MISMATCH",
                        f"Insemination {draft.insemination_id} does not match breeding order "
                        f"{draft.breeding_order_id} version {draft.breeding_order_version} for mare "
                        f"{order.mare_id} and stallion {order.stallion_id}.",
                        "insemination_id",
                    )
                receipt = candidate.semen_receipts.get(insemination.semen_receipt_id)
                if receipt is None or receipt.status != "ACTIVE":
                    raise _Refusal(
                        "RECEIPT_NOT_ACTIVE",
                        f"Receipt {insemination.semen_receipt_id} cited by insemination "
                        f"{draft.insemination_id} is not ACTIVE; the shipment must be receipted again.",
                        "insemination_id",
                    )
            elif draft.breeding_result == "INSEMINATED":
                raise _Refusal(
                    "MISSING_INSEMINATION",
                    "A report claiming INSEMINATED must cite an ACTIVE insemination record.",
                    "insemination_id",
                )
            if draft.embryo_report_id is not None:
                if draft.embryo_report_version is None:
                    raise _Refusal(
                        "INVALID_EMBRYO_CITATION",
                        "embryo_report_version is required when embryo_report_id is cited.",
                        "embryo_report_version",
                    )
                embryo = candidate.received_embryo_reports.get(
                    _version_key(draft.embryo_report_id, draft.embryo_report_version)
                )
                if embryo is None:
                    raise _Refusal(
                        "UNKNOWN_EMBRYO_REPORT",
                        f"No received embryo report {draft.embryo_report_id} version "
                        f"{draft.embryo_report_version} is stored.",
                        "embryo_report_id",
                    )
                current_embryo = self._current_embryo_report(candidate, draft.embryo_report_id)
                if current_embryo is None or current_embryo.version != embryo.version:
                    raise _Refusal(
                        "EMBRYO_REPORT_NOT_CITABLE",
                        f"Embryo report {draft.embryo_report_id} version {embryo.version} is superseded by "
                        f"version {current_embryo.version if current_embryo else 'none'}.",
                        "embryo_report_version",
                    )
                if embryo.status == "VOID":
                    raise _Refusal(
                        "EMBRYO_REPORT_NOT_CITABLE",
                        f"Embryo report {draft.embryo_report_id} version {embryo.version} is VOID and cannot be "
                        f"cited.",
                        "embryo_report_version",
                    )
                today = _local_date(_as_ts(candidate.current_time, "current_time"))
                if dt.date.fromisoformat(embryo.collection_date) > today:
                    raise _Refusal(
                        "EMBRYO_REPORT_NOT_CITABLE",
                        f"Embryo report {draft.embryo_report_id} version {embryo.version} reports a collection on "
                        f"{embryo.collection_date}, after the current America/New_York date {today.isoformat()}; "
                        f"it is not effective evidence yet.",
                        "embryo_report_version",
                    )
                request = candidate.embryo_flush_requests.get(
                    _version_key(embryo.flush_request_id, embryo.flush_request_version)
                )
                if request is None:
                    raise _Refusal(
                        "EMBRYO_REPORT_NOT_CITABLE",
                        f"Embryo report {draft.embryo_report_id} cites flush request {embryo.flush_request_id} "
                        f"version {embryo.flush_request_version}, which this practice never exported.",
                        "embryo_report_id",
                    )
                if (
                    request.breeding_order_id != draft.breeding_order_id
                    or request.breeding_order_version != draft.breeding_order_version
                ):
                    raise _Refusal(
                        "EMBRYO_REPORT_NOT_CITABLE",
                        f"Flush request {request.flush_request_id} version {request.version} was exported against "
                        f"breeding order {request.breeding_order_id} version {request.breeding_order_version}, "
                        f"not {draft.breeding_order_id} version {draft.breeding_order_version}.",
                        "embryo_report_id",
                    )
                if embryo.mare_id != order.mare_id or request.mare_id != order.mare_id:
                    raise _Refusal(
                        "EMBRYO_REPORT_NOT_CITABLE",
                        f"Embryo report {draft.embryo_report_id} is for mare {embryo.mare_id}, not "
                        f"{order.mare_id}.",
                        "mare_id",
                    )
                if dt.date.fromisoformat(embryo.collection_date) < dt.date.fromisoformat(request.flush_date):
                    raise _Refusal(
                        "IMPLAUSIBLE_EVENT_ORDER",
                        f"Embryo report {draft.embryo_report_id} version {embryo.version} reports a collection on "
                        f"{embryo.collection_date}, before the flush date {request.flush_date} of flush request "
                        f"{request.flush_request_id} version {request.version}.",
                        "embryo_report_version",
                    )
                if embryo.pregnancy_check_date is not None and dt.date.fromisoformat(
                    embryo.pregnancy_check_date
                ) < dt.date.fromisoformat(embryo.collection_date):
                    raise _Refusal(
                        "IMPLAUSIBLE_EVENT_ORDER",
                        f"Embryo report {draft.embryo_report_id} version {embryo.version} has pregnancy_check_date "
                        f"{embryo.pregnancy_check_date} before its collection_date {embryo.collection_date}.",
                        "embryo_report_version",
                    )
            if _as_date(draft.next_exam_date, "next_exam_date") < dt.date.fromisoformat(exam.exam_date):
                raise _Refusal(
                    "INVALID_NEXT_EXAM_DATE",
                    f"next_exam_date {draft.next_exam_date} is before the cited exam_date {exam.exam_date}.",
                    "next_exam_date",
                )
            latest_exam = self._latest_exam(candidate, draft.breeding_order_id, draft.breeding_order_version)
            pregnancy_status = latest_exam.pregnancy_status if latest_exam is not None else exam.pregnancy_status
            record = BreedingReport(
                breeding_report_id=draft.breeding_report_id,
                version=new_version,
                predecessor_version=draft.predecessor_version,
                breeding_order_id=draft.breeding_order_id,
                breeding_order_version=draft.breeding_order_version,
                farm_id=order.farm_id,
                mare_id=order.mare_id,
                exam_date=exam.exam_date,
                follicle_size_mm=exam.follicle_size_mm,
                insemination_datetime=insemination.insemination_datetime if insemination else None,
                semen_shipment_id=insemination.semen_shipment_id if insemination else None,
                semen_shipment_version=insemination.semen_shipment_version if insemination else None,
                doses_used=insemination.doses_used if insemination else None,
                dose_unit=insemination.dose_unit if insemination else None,
                breeding_result=draft.breeding_result,
                pregnancy_status=pregnancy_status,
                embryo_report_id=draft.embryo_report_id,
                embryo_report_version=draft.embryo_report_version,
                next_exam_date=draft.next_exam_date,
                status=new_status,
                source_exam_id=exam.exam_id,
                source_insemination_id=insemination.insemination_id if insemination else None,
            )
            if new_status == "CORRECTED":
                current_report = self._current_report(candidate, draft.breeding_report_id)
                if current_report is None:
                    raise _Refusal(
                        "UNKNOWN_REPORT",
                        f"No breeding report {draft.breeding_report_id} has been exported.",
                        "breeding_report_id",
                    )
                if (
                    current_report.breeding_order_id != record.breeding_order_id
                    or current_report.breeding_order_version != record.breeding_order_version
                    or current_report.mare_id != record.mare_id
                    or current_report.exam_date != record.exam_date
                    or current_report.insemination_datetime != record.insemination_datetime
                ):
                    raise _Refusal(
                        "EVENT_IDENTITY_CHANGED",
                        f"A CORRECTED version must keep breeding order {current_report.breeding_order_id} "
                        f"version {current_report.breeding_order_version}, mare {current_report.mare_id}, exam "
                        f"date {current_report.exam_date} and insemination time "
                        f"{current_report.insemination_datetime}; a wrong event time or identity requires a VOID "
                        f"version and a new breeding_report_id.",
                        "predecessor_version",
                    )
            candidate.breeding_reports[_version_key(record.breeding_report_id, record.version)] = record
            draft.state = "EXPORTED"
        except _Refusal as refusal:
            return refusal.envelope()
        except ValidationError as exc:
            return _Refusal("INVALID_WIRE_PAYLOAD", _validation_message(exc), _first_field(exc)).envelope()
        self.config = candidate
        return _report_wire(record)

    # -- flush request drafts and export ----------------------------------

    def _validate_flush_inputs(
        self,
        state: MainModel,
        breeding_order_id: str,
        breeding_order_version: int,
        flush_date: str,
        requested_service: str,
        recipient_required: bool,
        recipient_mare_id: Optional[str],
    ) -> None:
        order = self._actionable_order(state, breeding_order_id, breeding_order_version)
        exam = self._latest_ovulation_exam(state, breeding_order_id, breeding_order_version)
        if exam is None:
            raise _Refusal(
                "NO_OVULATION_EVIDENCE",
                f"No ACTIVE exam for breeding order {breeding_order_id} version {breeding_order_version} records "
                f"an observed ovulation, which the flush date is scheduled from.",
                "breeding_order_id",
            )
        day = _as_date(flush_date, "flush_date")
        self._require_in_season(state, order.season_id, day, "flush_date")
        ovulation_day = dt.date.fromisoformat(exam.ovulation_date or "")
        interval = (day - ovulation_day).days
        if interval not in (7, 8):
            raise _Refusal(
                "FLUSH_DATE_OUTSIDE_WINDOW",
                f"flush_date {flush_date} is {interval} day(s) after the latest recorded ovulation date "
                f"{exam.ovulation_date}; recovery is scheduled 7 or 8 days after ovulation.",
                "flush_date",
            )
        if not isinstance(recipient_required, bool):
            raise _Refusal(
                "INCONSISTENT_RECIPIENT", "recipient_required must be true or false.", "recipient_required"
            )
        if recipient_required and recipient_mare_id is None:
            raise _Refusal(
                "INCONSISTENT_RECIPIENT",
                "recipient_mare_id is required when recipient_required is true.",
                "recipient_mare_id",
            )
        if not recipient_required and recipient_mare_id is not None:
            raise _Refusal(
                "INCONSISTENT_RECIPIENT",
                "recipient_mare_id must be null when recipient_required is false.",
                "recipient_mare_id",
            )
        if requested_service == "EMBRYO_RECOVERY_AND_TRANSFER" and not recipient_required:
            raise _Refusal(
                "INCONSISTENT_RECIPIENT",
                "EMBRYO_RECOVERY_AND_TRANSFER requires recipient_required true and an assigned recipient mare.",
                "recipient_required",
            )

    @tool
    def save_flush_request_draft(
        self,
        flush_request_id: str,
        breeding_order_id: str,
        breeding_order_version: int,
        flush_date: str,
        requested_service: Literal["EMBRYO_RECOVERY_AND_TRANSFER", "EMBRYO_RECOVERY_ONLY"],
        recipient_required: bool,
        recipient_mare_id: Optional[str],
        draft_id: Optional[str] = None,
    ) -> dict:
        """Create or edit an unsent embryo flush request draft.

        The cited breeding order version must be current and actionable, an ACTIVE exam on it must
        record an observed ovulation, the flush date must fall exactly 7 or 8 days after the latest
        ovulation date and inside the season, and the recipient fields must agree. No wire record is
        created until export_embryo_flush_request runs.

        Args:
            flush_request_id: Business ID to assign on export; a later flush uses a new ID.
            breeding_order_id: Breeding order business ID authorizing the breeding.
            breeding_order_version: Exact current actionable order version.
            flush_date: America/New_York date in YYYY-MM-DD form, 7 or 8 days after the ovulation date.
            requested_service: EMBRYO_RECOVERY_AND_TRANSFER or EMBRYO_RECOVERY_ONLY.
            recipient_required: True when a recipient mare is assigned before recovery.
            recipient_mare_id: Recipient mare business ID; null when recipient_required is false.
            draft_id: Existing DRAFT draft ID to edit; omit to create a new draft.

        Returns:
            The stored draft with draft_id, state DRAFT, flush request business ID, cited order version,
            flush date, requested service and consistent recipient fields.
        """
        candidate = self._candidate()
        try:
            if draft_id is not None:
                existing_draft = candidate.flush_request_drafts.get(draft_id)
                if existing_draft is None:
                    raise _Refusal(
                        "UNKNOWN_DRAFT",
                        f"No flush-request draft {draft_id} is stored; omit draft_id to create one.",
                        "draft_id",
                    )
                if existing_draft.state != "DRAFT":
                    raise _Refusal(
                        "DRAFT_NOT_EDITABLE",
                        f"Draft {draft_id} is {existing_draft.state} and cannot be edited.",
                        "draft_id",
                    )
            exported = [
                f for f in candidate.embryo_flush_requests.values() if f.flush_request_id == flush_request_id
            ]
            if exported:
                current = max(exported, key=lambda f: f.version)
                raise _Refusal(
                    "FLUSH_REQUEST_EXISTS",
                    f"Flush request {flush_request_id} already has exported version {current.version}; a later "
                    f"flush uses a new flush_request_id.",
                    "flush_request_id",
                )
            for other in candidate.flush_request_drafts.values():
                if (
                    other.state == "DRAFT"
                    and other.draft_id != draft_id
                    and other.flush_request_id == flush_request_id
                ):
                    raise _Refusal(
                        "DRAFT_CONFLICT",
                        f"Draft {other.draft_id} is already open for flush request {flush_request_id}; edit or "
                        f"discard it first.",
                        "flush_request_id",
                    )
            self._validate_flush_inputs(
                candidate,
                breeding_order_id,
                breeding_order_version,
                flush_date,
                requested_service,
                recipient_required,
                recipient_mare_id,
            )
            new_draft_id = (
                self._alloc(candidate, "FLSDRAFT-2026", "flush_request_draft_seq", candidate.flush_request_drafts)
                if draft_id is None
                else draft_id
            )
            draft = FlushRequestDraft(
                draft_id=new_draft_id,
                state="DRAFT",
                flush_request_id=flush_request_id,
                breeding_order_id=breeding_order_id,
                breeding_order_version=breeding_order_version,
                flush_date=flush_date,
                requested_service=requested_service,
                recipient_required=recipient_required,
                recipient_mare_id=recipient_mare_id,
            )
            candidate.flush_request_drafts[new_draft_id] = draft
        except _Refusal as refusal:
            return refusal.envelope()
        except ValidationError as exc:
            return _Refusal("INVALID_WIRE_PAYLOAD", _validation_message(exc), _first_field(exc)).envelope()
        self.config = candidate
        return draft.model_dump()

    @tool
    def discard_flush_request_draft(self, draft_id: str) -> dict:
        """Discard an unsent flush request draft.

        The draft becomes DISCARDED, cannot be exported, and its flush request business ID is free
        for reuse. No wire record is created or changed.

        Args:
            draft_id: Local flush-request draft ID from save_flush_request_draft or list_records.

        Returns:
            The discarded draft with state DISCARDED and its recorded flush inputs unchanged.
        """
        candidate = self._candidate()
        try:
            draft = candidate.flush_request_drafts.get(draft_id)
            if draft is None:
                raise _Refusal("UNKNOWN_DRAFT", f"No flush-request draft {draft_id} is stored.", "draft_id")
            if draft.state != "DRAFT":
                raise _Refusal(
                    "DRAFT_NOT_EDITABLE", f"Draft {draft_id} is {draft.state}, not DRAFT.", "draft_id"
                )
            draft.state = "DISCARDED"
        except _Refusal as refusal:
            return refusal.envelope()
        self.config = candidate
        return draft.model_dump()

    @tool
    def export_embryo_flush_request(
        self,
        draft_id: Optional[str] = None,
        cancel_request_id: Optional[str] = None,
        cancel_version: Optional[int] = None,
        terminal_status: Optional[Literal["CANCELLED", "WITHDRAWN"]] = None,
    ) -> dict:
        """Export a flush request draft as REQUESTED, or emit a terminal CANCELLED or WITHDRAWN version.

        Pass draft_id alone to dispatch a first version as REQUESTED. Pass cancel_request_id,
        cancel_version and terminal_status to terminate the current version; that is refused once any
        embryo report cites the request, and a later flush uses a new flush_request_id.

        Args:
            draft_id: Draft to export; omit when cancelling or withdrawing.
            cancel_request_id: Existing flush request business ID to terminate; omit when exporting.
            cancel_version: Current version to terminate; required with cancel_request_id.
            terminal_status: CANCELLED or WITHDRAWN; required with cancel_request_id.

        Returns:
            The exact 13-key flush request wire: business ID, version, predecessor, cited order version,
            derived farm, mare and stallion, flush date, service, recipient fields and status.
        """
        candidate = self._candidate()
        try:
            if (draft_id is None) == (cancel_request_id is None):
                raise _Refusal(
                    "INVALID_ARGUMENTS",
                    "Provide exactly one of draft_id or cancel_request_id.",
                    "draft_id" if draft_id is not None else "cancel_request_id",
                )
            if terminal_status is not None and terminal_status not in ("CANCELLED", "WITHDRAWN"):
                raise _Refusal(
                    "INVALID_ARGUMENTS",
                    f"terminal_status must be CANCELLED or WITHDRAWN; received {terminal_status!r}.",
                    "terminal_status",
                )
            if terminal_status is not None and cancel_request_id is None:
                raise _Refusal(
                    "INVALID_ARGUMENTS",
                    "terminal_status applies only together with cancel_request_id and cancel_version.",
                    "terminal_status",
                )
            if cancel_version is not None and cancel_request_id is None:
                raise _Refusal(
                    "INVALID_ARGUMENTS",
                    "cancel_version applies only together with cancel_request_id.",
                    "cancel_version",
                )
            if cancel_request_id is not None:
                current = self._current_flush(candidate, cancel_request_id)
                if current is None:
                    raise _Refusal(
                        "UNKNOWN_FLUSH_REQUEST",
                        f"No flush request {cancel_request_id} was exported by this practice.",
                        "cancel_request_id",
                    )
                if cancel_version is None:
                    raise _Refusal(
                        "INVALID_ARGUMENTS",
                        "cancel_version is required with cancel_request_id.",
                        "cancel_version",
                    )
                if terminal_status is None:
                    raise _Refusal(
                        "INVALID_ARGUMENTS",
                        "terminal_status CANCELLED or WITHDRAWN is required with cancel_request_id.",
                        "terminal_status",
                    )
                if terminal_status not in ("CANCELLED", "WITHDRAWN"):
                    raise _Refusal(
                        "INVALID_ARGUMENTS",
                        "terminal_status must be CANCELLED or WITHDRAWN.",
                        "terminal_status",
                    )
                _as_int(cancel_version, "cancel_version", 1)
                if cancel_version != current.version:
                    raise _Refusal(
                        "STALE_VERSION",
                        f"Flush request {cancel_request_id} current version is {current.version}, not "
                        f"{cancel_version}.",
                        "cancel_version",
                    )
                if current.status != "REQUESTED":
                    raise _Refusal(
                        "FLUSH_REQUEST_TERMINAL",
                        f"Flush request {cancel_request_id} version {current.version} is {current.status} and "
                        f"cannot be terminated again.",
                        "cancel_request_id",
                    )
                for report in candidate.received_embryo_reports.values():
                    if report.flush_request_id == cancel_request_id:
                        raise _Refusal(
                            "EMBRYO_REPORT_EXISTS",
                            f"Embryo report {report.embryo_report_id} version {report.version} already cites flush "
                            f"request {cancel_request_id}, so it cannot be cancelled or withdrawn.",
                            "cancel_request_id",
                        )
                terminated = current.model_copy(
                    update={
                        "version": current.version + 1,
                        "predecessor_version": current.version,
                        "status": terminal_status,
                    }
                )
                candidate.embryo_flush_requests[
                    _version_key(terminated.flush_request_id, terminated.version)
                ] = terminated
                self.config = candidate
                return terminated.model_dump()

            draft = candidate.flush_request_drafts.get(draft_id)
            if draft is None:
                raise _Refusal("UNKNOWN_DRAFT", f"No flush-request draft {draft_id} is stored.", "draft_id")
            if draft.state != "DRAFT":
                raise _Refusal(
                    "DRAFT_NOT_EDITABLE", f"Draft {draft_id} is {draft.state}, not DRAFT.", "draft_id"
                )
            exported = [
                f for f in candidate.embryo_flush_requests.values() if f.flush_request_id == draft.flush_request_id
            ]
            if exported:
                current = max(exported, key=lambda f: f.version)
                raise _Refusal(
                    "FLUSH_REQUEST_EXISTS",
                    f"Flush request {draft.flush_request_id} already has exported version {current.version}; a "
                    f"later flush uses a new flush_request_id.",
                    "flush_request_id",
                )
            self._validate_flush_inputs(
                candidate,
                draft.breeding_order_id,
                draft.breeding_order_version,
                draft.flush_date,
                draft.requested_service,
                draft.recipient_required,
                draft.recipient_mare_id,
            )
            order = self._actionable_order(candidate, draft.breeding_order_id, draft.breeding_order_version)
            record = EmbryoFlushRequest(
                flush_request_id=draft.flush_request_id,
                version=1,
                predecessor_version=None,
                breeding_order_id=draft.breeding_order_id,
                breeding_order_version=draft.breeding_order_version,
                farm_id=order.farm_id,
                mare_id=order.mare_id,
                stallion_id=order.stallion_id,
                flush_date=draft.flush_date,
                requested_service=draft.requested_service,
                recipient_required=draft.recipient_required,
                recipient_mare_id=draft.recipient_mare_id,
                status="REQUESTED",
            )
            candidate.embryo_flush_requests[
                _version_key(record.flush_request_id, record.version)
            ] = record
            draft.state = "EXPORTED"
        except _Refusal as refusal:
            return refusal.envelope()
        except ValidationError as exc:
            return _Refusal("INVALID_WIRE_PAYLOAD", _validation_message(exc), _first_field(exc)).envelope()
        self.config = candidate
        return record.model_dump()

    # -- readback ----------------------------------------------------------

    @tool
    def list_records(
        self,
        record_type: Literal[
            "breeding_order",
            "semen_shipment",
            "embryo_report",
            "breeding_report",
            "flush_request",
            "semen_receipt",
            "mare_exam",
            "insemination",
            "breeding_report_draft",
            "flush_request_draft",
        ],
        business_id: Optional[str] = None,
        version: Optional[int] = None,
        mare_id: Optional[str] = None,
        breeding_order_id: Optional[str] = None,
        include_superseded: bool = False,
        include_discarded: bool = False,
    ) -> dict:
        """Read imported wires, exported wires, drafts and local clinical records.

        Versioned wires return the current highest version by default and every version when
        include_superseded is true or a specific version is requested. Imported and exported wires
        retain every wire field; breeding reports additionally report is_current and evidence_stale,
        and semen receipts report is_current.

        Args:
            record_type: breeding_order, semen_shipment, embryo_report, breeding_report, flush_request,
                semen_receipt, mare_exam, insemination, breeding_report_draft, or flush_request_draft.
            business_id: Wire business ID, draft_id for drafts, or local ID for receipts, exams and
                inseminations.
            version: Specific wire version to return.
            mare_id: Filter by mare business ID.
            breeding_order_id: Filter exams, inseminations, reports and flush requests by breeding order.
            include_superseded: When true, return all wire versions instead of only the current one.
            include_discarded: When true, include DISCARDED drafts.

        Returns:
            An object with record_type, count and records; records is empty when nothing matches and
            each entry carries the record's own identifiers for a follow-up call.
        """
        state = self.config
        rows: list = []

        if record_type == "breeding_order":
            source = list(state.received_breeding_orders.values())
            if mare_id is not None:
                source = [r for r in source if r.mare_id == mare_id]
            if version is not None and (isinstance(version, bool) or not isinstance(version, int)):
                return _Refusal("INVALID_VALUE", "version must be an integer.", "version").envelope()
            records = []
            for row in self._versioned_rows(source, "breeding_order_id", "version", business_id, version, include_superseded):
                entry = row.model_dump()
                current = self._current_order(state, row.breeding_order_id)
                entry["is_current"] = bool(current is not None and current.version == row.version)
                entry["is_actionable"] = self._order_is_actionable(state, row)
                records.append(entry)
        elif record_type == "semen_shipment":
            source = list(state.received_semen_shipments.values())
            if mare_id is not None:
                source = [r for r in source if r.mare_id == mare_id]
            records = []
            for row in self._versioned_rows(source, "semen_shipment_id", "version", business_id, version, include_superseded):
                entry = row.model_dump()
                current = self._current_shipment(state, row.semen_shipment_id)
                entry["is_current"] = bool(current is not None and current.version == row.version)
                records.append(entry)
        elif record_type == "embryo_report":
            source = list(state.received_embryo_reports.values())
            if mare_id is not None:
                source = [r for r in source if r.mare_id == mare_id]
            today = _local_date(_as_ts(state.current_time, "current_time"))
            records = []
            for row in self._versioned_rows(source, "embryo_report_id", "version", business_id, version, include_superseded):
                entry = row.model_dump()
                current = self._current_embryo_report(state, row.embryo_report_id)
                entry["is_current"] = bool(current is not None and current.version == row.version)
                request = state.embryo_flush_requests.get(
                    _version_key(row.flush_request_id, row.flush_request_version)
                )
                plausible_events = bool(
                    request is not None
                    and dt.date.fromisoformat(row.collection_date)
                    >= dt.date.fromisoformat(request.flush_date)
                    and (
                        row.pregnancy_check_date is None
                        or dt.date.fromisoformat(row.pregnancy_check_date)
                        >= dt.date.fromisoformat(row.collection_date)
                    )
                )
                entry["is_citable"] = bool(
                    entry["is_current"]
                    and row.status in ("FINAL", "CORRECTED")
                    and dt.date.fromisoformat(row.collection_date) <= today
                    and plausible_events
                )
                records.append(entry)
        elif record_type == "breeding_report":
            source = list(state.breeding_reports.values())
            if mare_id is not None:
                source = [r for r in source if r.mare_id == mare_id]
            if breeding_order_id is not None:
                source = [r for r in source if r.breeding_order_id == breeding_order_id]
            records = []
            for row in self._versioned_rows(source, "breeding_report_id", "version", business_id, version, include_superseded):
                entry = row.model_dump()
                current = self._current_report(state, row.breeding_report_id)
                entry["is_current"] = bool(current is not None and current.version == row.version)
                entry["evidence_stale"] = self._report_is_stale(state, row)
                records.append(entry)
        elif record_type == "flush_request":
            source = list(state.embryo_flush_requests.values())
            if mare_id is not None:
                source = [r for r in source if r.mare_id == mare_id]
            if breeding_order_id is not None:
                source = [r for r in source if r.breeding_order_id == breeding_order_id]
            records = []
            for row in self._versioned_rows(source, "flush_request_id", "version", business_id, version, include_superseded):
                entry = row.model_dump()
                current = self._current_flush(state, row.flush_request_id)
                entry["is_current"] = bool(current is not None and current.version == row.version)
                records.append(entry)
        elif record_type == "semen_receipt":
            source = list(state.semen_receipts.values())
            if business_id is not None:
                source = [r for r in source if r.receipt_id == business_id]
            if mare_id is not None:
                allowed = {
                    s.semen_shipment_id
                    for s in state.received_semen_shipments.values()
                    if s.mare_id == mare_id
                }
                source = [r for r in source if r.semen_shipment_id in allowed]
            records = []
            for row in sorted(source, key=lambda r: r.receipt_id):
                entry = row.model_dump()
                entry["is_current"] = self._receipt_is_current(state, row)
                records.append(entry)
        elif record_type == "mare_exam":
            source = list(state.mare_exams.values())
            if business_id is not None:
                source = [r for r in source if r.exam_id == business_id]
            if mare_id is not None:
                source = [r for r in source if r.mare_id == mare_id]
            if breeding_order_id is not None:
                source = [r for r in source if r.breeding_order_id == breeding_order_id]
            records = [row.model_dump() for row in sorted(source, key=lambda r: r.exam_id)]
        elif record_type == "insemination":
            source = list(state.inseminations.values())
            if business_id is not None:
                source = [r for r in source if r.insemination_id == business_id]
            if mare_id is not None:
                source = [r for r in source if r.mare_id == mare_id]
            if breeding_order_id is not None:
                source = [r for r in source if r.breeding_order_id == breeding_order_id]
            records = [row.model_dump() for row in sorted(source, key=lambda r: r.insemination_id)]
        elif record_type == "breeding_report_draft":
            source = list(state.breeding_report_drafts.values())
            if business_id is not None:
                source = [r for r in source if r.draft_id == business_id]
            if breeding_order_id is not None:
                source = [r for r in source if r.breeding_order_id == breeding_order_id]
            if not include_discarded:
                source = [r for r in source if r.state != "DISCARDED"]
            records = [row.model_dump() for row in sorted(source, key=lambda r: r.draft_id)]
        elif record_type == "flush_request_draft":
            source = list(state.flush_request_drafts.values())
            if business_id is not None:
                source = [r for r in source if r.draft_id == business_id]
            if breeding_order_id is not None:
                source = [r for r in source if r.breeding_order_id == breeding_order_id]
            if not include_discarded:
                source = [r for r in source if r.state != "DISCARDED"]
            records = [row.model_dump() for row in sorted(source, key=lambda r: r.draft_id)]
        else:
            return _Refusal(
                "INVALID_RECORD_TYPE", f"Record type {record_type!r} is not supported by this console.", "record_type"
            ).envelope()

        return {"record_type": record_type, "count": len(records), "records": records}


DATABASE_SCHEMA = [
    Season,
    ReferenceEntry,
    ReceivedBreedingOrder,
    ReceivedSemenShipment,
    SemenReceipt,
    MareExam,
    InseminationRecord,
    BreedingReportDraft,
    BreedingReport,
    FlushRequestDraft,
    EmbryoFlushRequest,
    ReceivedEmbryoReport,
    MainModel,
]

TOOL_CLASS = HeartlandEquineReproVet
