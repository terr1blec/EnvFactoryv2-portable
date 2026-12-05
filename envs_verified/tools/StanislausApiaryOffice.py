"""StanislausApiaryOffice — Stanislaus County apiary inspector console (2026 almond bloom).

The office imports versioned placement confirmations, schedules and records physical
colony-strength and pest inspections, orders laboratory samples from Central Valley Bee Lab,
imports that laboratory's versioned reports, and issues versioned inspection certificates to
Golden Valley Apiaries and Stanislaus Orchard Coop. Hives stay in the beekeeper's custody;
the office inspects and samples only.
"""

from __future__ import annotations

import math
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

# --------------------------------------------------------------------------- constants

OPENING_TIME = "2026-02-18T16:00:00+00:00"

FINDING_CODES = (
    "VARROA_ABOVE_THRESHOLD",
    "NOSEMA_ABOVE_THRESHOLD",
    "PESTICIDE_RESIDUE_DETECTED",
    "AMERICAN_FOULBROOD_SUSPECTED",
)
TEST_CODES = ("VARROA", "NOSEMA", "PESTICIDE_RESIDUE")
SAMPLE_TYPES = ("ADULT_BEES", "BROOD", "HONEY", "POLLEN")

BLOOM_MINIMUM_FRAMES = 8.0
SERVICEABLE_FLOOR_FRAMES = 5.0
CERTIFICATE_VALIDITY_MAX_DAYS = 30

VARROA_THRESHOLD = Decimal("3.0")
NOSEMA_THRESHOLD = Decimal("1.0")
RESIDUE_THRESHOLD = Decimal("0.0")

CERTIFICATE_RECIPIENTS = ("GoldenValleyApiaries", "StanislausOrchardCoop")

try:  # pragma: no cover - depends on host tz database
    from zoneinfo import ZoneInfo

    _PACIFIC_TZ = ZoneInfo("America/Los_Angeles")
except Exception:  # pragma: no cover
    _PACIFIC_TZ = None


class _Refused(Exception):
    """Internal control-flow signal carrying a native error envelope."""

    def __init__(self, code: str, message: str, field: Optional[str] = None) -> None:
        super().__init__(message)
        self.payload = {"error": {"code": code, "message": message, "field": field}}


# --------------------------------------------------------------------------- time helpers


def _pacific_offset_hours(dt_utc: datetime) -> int:
    """US Pacific offset for a UTC instant (fallback when tzdata is unavailable)."""
    year = dt_utc.year
    march = date(year, 3, 8)
    while march.weekday() != 6:
        march += timedelta(days=1)
    november = date(year, 11, 1)
    while november.weekday() != 6:
        november += timedelta(days=1)
    start = datetime(march.year, march.month, march.day, 10, 0, tzinfo=timezone.utc)
    end = datetime(november.year, november.month, november.day, 9, 0, tzinfo=timezone.utc)
    return -7 if start <= dt_utc < end else -8


def _local_datetime(dt_utc: datetime) -> datetime:
    if _PACIFIC_TZ is not None:
        return dt_utc.astimezone(_PACIFIC_TZ)
    return dt_utc.astimezone(timezone(timedelta(hours=_pacific_offset_hours(dt_utc))))


def _local_date(dt_utc: datetime) -> date:
    return _local_datetime(dt_utc).date()


def _parse_instant(value, field_name: str) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise _Refused(
            "INVALID_ARGUMENT",
            f"{field_name} must be an ISO 8601 UTC timestamp such as 2026-02-20T17:45:00Z",
            field_name,
        )
    text = value.strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        raise _Refused(
            "INVALID_ARGUMENT",
            f"{field_name} {value!r} is not an ISO 8601 timestamp; expected a UTC instant such as 2026-02-20T17:45:00Z",
            field_name,
        )
    if parsed.tzinfo is None:
        raise _Refused(
            "INVALID_ARGUMENT",
            f"{field_name} {value!r} has no UTC offset; expected an explicit UTC instant such as 2026-02-20T17:45:00Z",
            field_name,
        )
    return parsed.astimezone(timezone.utc)


def _parse_local_date(value, field_name: str) -> date:
    if not isinstance(value, str) or not value.strip():
        raise _Refused(
            "INVALID_ARGUMENT",
            f"{field_name} must be a local calendar date such as 2026-02-24",
            field_name,
        )
    try:
        return date.fromisoformat(value.strip())
    except ValueError:
        raise _Refused(
            "INVALID_ARGUMENT",
            f"{field_name} {value!r} is not a calendar date; expected YYYY-MM-DD in America/Los_Angeles",
            field_name,
        )


# --------------------------------------------------------------------------- schema


class ApiaryRegistration(BaseModel):
    apiary_registration_id: str = Field(description="County registration business ID, e.g. API-SC-2026-0148.")
    display_name: str = Field(description="Registration display name.")
    county: str = Field(default="Stanislaus", description="County where the apiary is located.")
    registration_year: int = Field(default=2026, description="Registration year.")


class Inspector(BaseModel):
    inspector_id: str = Field(description="County inspector ID used when scheduling inspections.")
    display_name: str = Field(description="Inspector display name.")
    active: bool = Field(default=True, description="Whether the inspector may be selected for inspections.")


class PlacementConfirmation(BaseModel):
    placement_id: str = Field(description="Placement business ID carried on the beekeeper wire.")
    version: int = Field(ge=1, description="Positive version starting at 1; currentness is the highest version.")
    supersedes_version: Optional[int] = Field(default=None, ge=1, description="Immediately prior version, or null for version 1.")
    order_id: str = Field(description="Pollination order business ID carried on the wire.")
    order_version: int = Field(ge=1, description="Exact order version consumed by this placement.")
    grower_id: str = Field(description="Grower business ID carried on the wire.")
    block_id: str = Field(description="Orchard block business ID carried on the wire.")
    apiary_registration_id: str = Field(description="Apiary registration ID cited by the placement.")
    apiary_lot_id: str = Field(description="Beekeeper apiary lot ID cited by the placement.")
    hives_placed: int = Field(ge=1, description="Hives placed; greater than zero.")
    placed_at: str = Field(description="ISO 8601 UTC instant when the hives were placed.")
    placement_status: Literal["ACTIVE", "WITHDRAWN"] = Field(description="ACTIVE authorizes inspection; WITHDRAWN does not.")
    received_at: str = Field(description="ISO 8601 UTC local receipt timestamp; never part of the wire.")
    apiary_registration_known: bool = Field(description="Whether the cited registration is held by this office.")


class Inspection(BaseModel):
    inspection_id: str = Field(description="Local inspection ID.")
    placement_id: str = Field(description="Placement business ID inspected.")
    placement_version: int = Field(ge=1, description="Exact placement version consumed by the inspection.")
    order_id: str = Field(description="Order ID copied from the inspected placement wire.")
    order_version: int = Field(ge=1, description="Order version copied from the inspected placement wire.")
    grower_id: str = Field(description="Grower ID copied from the inspected placement wire.")
    block_id: str = Field(description="Block ID copied from the inspected placement wire.")
    apiary_registration_id: str = Field(description="Registration ID copied from the inspected placement.")
    apiary_lot_id: str = Field(description="Apiary lot ID copied from the inspected placement.")
    inspection_date: str = Field(description="Local date in America/Los_Angeles; intended while SCHEDULED, actual once recorded.")
    inspector_id: str = Field(description="Inspector from the county roster.")
    colony_strength_avg: Optional[float] = Field(
        default=None, ge=0, allow_inf_nan=False, description="Decimal frames of adult bees; null until recorded."
    )
    field_pest_observations: List[Literal["AMERICAN_FOULBROOD_SUSPECTED"]] = Field(
        default_factory=list, description="Field finding codes; empty means no field finding."
    )
    status: Literal["SCHEDULED", "RECORDED", "CERTIFIED", "CANCELLED"] = Field(
        default="SCHEDULED", description="SCHEDULED, RECORDED, CERTIFIED or CANCELLED."
    )


class SampleOrder(BaseModel):
    draft_id: Optional[str] = Field(default=None, description="Local unsent-draft ID; null on exported versions.")
    draft_status: Optional[Literal["SUBMITTED", "VOIDED"]] = Field(
        default=None, description="Intended export status while unsent; null on exported versions."
    )
    sample_order_id: Optional[str] = Field(default=None, description="Business ID assigned on first export.")
    version: Optional[int] = Field(default=None, ge=1, description="Positive version; proposed on a draft, final after export.")
    supersedes_version: Optional[int] = Field(default=None, ge=1, description="Immediately prior version, or null for version 1.")
    placement_id: str = Field(description="Placement business ID consumed by the sample order.")
    placement_version: int = Field(ge=1, description="Exact placement version consumed by the sample order.")
    apiary_registration_id: str = Field(description="Registration ID copied from the inspected placement.")
    apiary_lot_id: str = Field(description="Apiary lot ID copied from the inspected placement.")
    sample_type: Literal["ADULT_BEES", "BROOD", "HONEY", "POLLEN"] = Field(description="Sample matrix.")
    collected_at: str = Field(description="ISO 8601 UTC sample collection instant.")
    tests_requested: List[Literal["VARROA", "NOSEMA", "PESTICIDE_RESIDUE"]] = Field(
        min_length=1, description="Non-empty subset of the three laboratory test codes."
    )
    sample_status: Optional[Literal["SUBMITTED", "VOIDED"]] = Field(
        default=None, description="SUBMITTED or VOIDED on exported versions; null on unsent drafts."
    )
    inspection_id: str = Field(description="Local inspection the record was built from.")
    exported_at: Optional[str] = Field(default=None, description="ISO 8601 UTC export timestamp; null for drafts.")


class LabReport(BaseModel):
    lab_report_id: str = Field(description="Laboratory report business ID carried on the wire.")
    version: int = Field(ge=1, description="Positive version; currentness is the highest version.")
    supersedes_version: Optional[int] = Field(default=None, ge=1, description="Immediately prior version, or null for version 1.")
    sample_order_id: str = Field(description="Sample order business ID cited by the report.")
    sample_order_version: int = Field(ge=1, description="Exact sample order version consumed by the report.")
    apiary_registration_id: str = Field(description="Registration ID copied from the sample order.")
    apiary_lot_id: str = Field(description="Apiary lot ID copied from the sample order.")
    varroa_mites_per_100_bees: Optional[float] = Field(
        default=None, ge=0, allow_inf_nan=False, description="Mites per 100 bees, or null when not requested."
    )
    nosema_spores_million: Optional[float] = Field(
        default=None, ge=0, allow_inf_nan=False, description="Million spores per bee, or null when not requested."
    )
    pesticide_residue_ppm: Optional[float] = Field(
        default=None, ge=0, allow_inf_nan=False, description="Residue in ppm; 0.0 means tested non-detect; null when not requested."
    )
    report_status: Literal["FINAL", "CORRECTED", "VOID"] = Field(description="Laboratory report status as received.")
    reported_at: str = Field(description="ISO 8601 UTC report instant.")
    received_at: str = Field(description="ISO 8601 UTC local receipt timestamp; never part of the wire.")


class InspectionCertificate(BaseModel):
    draft_id: Optional[str] = Field(default=None, description="Local unsent-draft ID; null on issued versions.")
    record_state: Literal["DRAFT", "ISSUED"] = Field(default="DRAFT", description="DRAFT for an unsent draft, ISSUED once exported.")
    certificate_id: Optional[str] = Field(default=None, description="Business ID assigned on first export.")
    version: int = Field(ge=1, description="Positive version; proposed on a draft, final after export.")
    supersedes_version: Optional[int] = Field(default=None, ge=1, description="Immediately prior version, or null for version 1.")
    placement_id: str = Field(description="Placement business ID cited by the certificate.")
    placement_version: int = Field(ge=1, description="Exact placement version consumed by the inspection.")
    order_id: str = Field(description="Order ID copied from the inspected placement wire.")
    order_version: int = Field(ge=1, description="Order version copied from the inspected placement wire.")
    apiary_registration_id: str = Field(description="Registration ID copied from the inspected placement.")
    apiary_lot_id: str = Field(description="Apiary lot ID copied from the inspected placement.")
    inspection_id: str = Field(description="Local inspection that supplies strength and field evidence.")
    inspection_date: str = Field(description="Local inspection date in America/Los_Angeles.")
    colony_strength_avg: float = Field(ge=0, allow_inf_nan=False, description="Decimal frames of adult bees.")
    pest_findings: List[
        Literal[
            "VARROA_ABOVE_THRESHOLD",
            "NOSEMA_ABOVE_THRESHOLD",
            "PESTICIDE_RESIDUE_DETECTED",
            "AMERICAN_FOULBROOD_SUSPECTED",
        ]
    ] = Field(default_factory=list, description="Unique catalog finding codes; empty means no finding.")
    certificate_status: Literal["PASS", "CONDITIONAL", "FAIL", "VOIDED"] = Field(description="Certificate status.")
    valid_until: str = Field(description="Local validity end date, between inspection_date and 30 days after it.")
    next_action: Literal["NONE", "TREAT_AND_REINSPECT", "REPLACE_HIVES", "REMOVE_HIVES"] = Field(
        description="Follow-up signal derived from the rule table."
    )
    lab_report_id: Optional[str] = Field(default=None, description="Laboratory report business ID when cited; null otherwise.")
    issued_at: Optional[str] = Field(default=None, description="ISO 8601 UTC export timestamp; null on drafts.")


def _default_registrations() -> Dict[str, ApiaryRegistration]:
    return {
        "API-SC-2026-0148": ApiaryRegistration(
            apiary_registration_id="API-SC-2026-0148",
            display_name="Golden Valley Apiaries Stanislaus apiary registration",
            county="Stanislaus",
            registration_year=2026,
        )
    }


def _default_inspectors() -> Dict[str, Inspector]:
    return {
        "INS-SC-01": Inspector(inspector_id="INS-SC-01", display_name="Alicia Ramos", active=True),
        "INS-SC-02": Inspector(inspector_id="INS-SC-02", display_name="Marcus Delgado", active=True),
        "INS-SC-03": Inspector(inspector_id="INS-SC-03", display_name="Priya Nandakumar", active=False),
    }


class StanislausApiaryOfficeState(BaseModel):
    current_time: str = Field(default=OPENING_TIME, description="ISO 8601 UTC instant the console reads as now.")
    registrations: Dict[str, ApiaryRegistration] = Field(
        default_factory=_default_registrations, description="Office-held apiary registration reference rows by registration ID."
    )
    inspectors: Dict[str, Inspector] = Field(
        default_factory=_default_inspectors, description="County inspector roster by inspector ID."
    )
    placements: Dict[str, PlacementConfirmation] = Field(
        default_factory=dict, description="Received placement confirmation versions keyed by '<placement_id>#v<version>'."
    )
    inspections: Dict[str, Inspection] = Field(
        default_factory=dict, description="Office-owned inspection records keyed by inspection_id."
    )
    sample_orders: Dict[str, SampleOrder] = Field(
        default_factory=dict, description="Sample order drafts (keyed by draft_id) and exported versions (keyed by '<sample_order_id>#v<version>')."
    )
    lab_reports: Dict[str, LabReport] = Field(
        default_factory=dict, description="Received laboratory report versions keyed by '<lab_report_id>#v<version>'."
    )
    inspection_certificates: Dict[str, InspectionCertificate] = Field(
        default_factory=dict, description="Certificate drafts (keyed by draft_id) and issued versions (keyed by '<certificate_id>#v<version>')."
    )
    inspection_seq: int = Field(default=0, ge=0, description="Last issued local inspection number.")
    sample_order_seq: int = Field(default=0, ge=0, description="Last issued sample order number.")
    certificate_seq: int = Field(default=0, ge=0, description="Last issued certificate number.")
    sample_draft_seq: int = Field(default=0, ge=0, description="Last issued sample order draft number.")
    certificate_draft_seq: int = Field(default=0, ge=0, description="Last issued certificate draft number.")


DATABASE_SCHEMA = [
    ApiaryRegistration,
    Inspector,
    PlacementConfirmation,
    Inspection,
    SampleOrder,
    LabReport,
    InspectionCertificate,
    StanislausApiaryOfficeState,
]


AUTHORING_POLICY = {
    "seed": [
        "/registrations",
        "/inspectors",
        "/placements",
        "/inspections",
        "/sample_orders",
        "/lab_reports",
        "/inspection_certificates",
    ],
    "advance": [
        "/placements",
        "/lab_reports",
    ],
    "protected": [
        "/placements/*/placement_id",
        "/placements/*/version",
        "/placements/*/supersedes_version",
        "/lab_reports/*/lab_report_id",
        "/lab_reports/*/version",
        "/lab_reports/*/supersedes_version",
        "/registrations/*/apiary_registration_id",
        "/inspectors/*/inspector_id",
    ],
    "collections": {
        "/inspections": {"key": "inspection_id", "counter": "/inspection_seq"},
    },
}


# --------------------------------------------------------------------------- authoring hook


def _committed_record(collection_name: str, row: dict) -> bool:
    if collection_name in ("placements", "lab_reports"):
        return True
    if collection_name == "sample_orders":
        return row.get("exported_at") is not None
    if collection_name == "inspection_certificates":
        return row.get("record_state") == "ISSUED"
    return False


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Validate cross-record invariants for Seed/Advance authored state (pure, no mutation)."""
    if not isinstance(after, dict):
        raise ValueError("authored state must be a JSON object")

    placements = after.get("placements") or {}
    inspections = after.get("inspections") or {}
    sample_orders = after.get("sample_orders") or {}
    lab_reports = after.get("lab_reports") or {}
    certificates = after.get("inspection_certificates") or {}

    # 1. record keys are derived from committed identity
    for key, row in placements.items():
        expected = f"{row.get('placement_id')}#v{row.get('version')}"
        if key != expected:
            raise ValueError(f"placement record {key!r} must be stored under key {expected!r}")
    for key, row in lab_reports.items():
        expected = f"{row.get('lab_report_id')}#v{row.get('version')}"
        if key != expected:
            raise ValueError(f"laboratory report record {key!r} must be stored under key {expected!r}")
    for key, row in sample_orders.items():
        if row.get("draft_id") is not None:
            if key != row.get("draft_id"):
                raise ValueError(f"sample order draft {key!r} must be stored under key {row.get('draft_id')!r}")
        else:
            expected = f"{row.get('sample_order_id')}#v{row.get('version')}"
            if key != expected:
                raise ValueError(f"sample order version {key!r} must be stored under key {expected!r}")
    for key, row in certificates.items():
        if row.get("draft_id") is not None:
            if key != row.get("draft_id"):
                raise ValueError(f"certificate draft {key!r} must be stored under key {row.get('draft_id')!r}")
        else:
            expected = f"{row.get('certificate_id')}#v{row.get('version')}"
            if key != expected:
                raise ValueError(f"certificate version {key!r} must be stored under key {expected!r}")

    # 2. version chains for received wires
    for placement_id in sorted({row.get("placement_id") for row in placements.values()}):
        rows = sorted(
            [row for row in placements.values() if row.get("placement_id") == placement_id],
            key=lambda row: row.get("version") or 0,
        )
        versions = [row.get("version") for row in rows]
        if versions != list(range(1, len(versions) + 1)):
            raise ValueError(
                f"placement {placement_id}: versions {versions} must be consecutive starting at 1"
            )
        for row in rows[1:]:
            if row.get("supersedes_version") != row.get("version") - 1:
                raise ValueError(
                    f"placement {placement_id} version {row.get('version')}: supersedes_version must be "
                    f"{row.get('version') - 1}, got {row.get('supersedes_version')!r}"
                )

    # 3. references between records
    for key, row in sample_orders.items():
        placement = placements.get(f"{row.get('placement_id')}#v{row.get('placement_version')}")
        if placement is None:
            raise ValueError(
                f"sample order {key!r}: placement {row.get('placement_id')} version "
                f"{row.get('placement_version')} has not been received"
            )
        if row.get("apiary_registration_id") != placement.get("apiary_registration_id"):
            raise ValueError(
                f"sample order {key!r}: apiary_registration_id {row.get('apiary_registration_id')!r} does not match "
                f"placement {placement.get('placement_id')!r} value {placement.get('apiary_registration_id')!r}"
            )
        inspection = inspections.get(row.get("inspection_id"))
        if inspection is None:
            raise ValueError(
                f"sample order {key!r}: inspection_id {row.get('inspection_id')!r} does not exist; "
                "expected an inspection_id created by schedule_inspection"
            )

    for key, row in lab_reports.items():
        matches = [
            order
            for order in sample_orders.values()
            if order.get("sample_order_id") == row.get("sample_order_id")
            and order.get("version") == row.get("sample_order_version")
        ]
        if not matches:
            raise ValueError(
                f"laboratory report {key!r}: sample order {row.get('sample_order_id')} version "
                f"{row.get('sample_order_version')} has not been exported"
            )
        if matches[0].get("apiary_lot_id") != row.get("apiary_lot_id"):
            raise ValueError(
                f"laboratory report {key!r}: apiary_lot_id {row.get('apiary_lot_id')!r} does not match sample order "
                f"{row.get('sample_order_id')!r} value {matches[0].get('apiary_lot_id')!r}"
            )

    # highest issued version per certificate_id: a certificate_id whose current version is
    # VOIDED is terminal, so its historical copies stay frozen while the inspection is corrected
    current_certificate: Dict[str, dict] = {}
    for row in certificates.values():
        certificate_id = row.get("certificate_id")
        if certificate_id is None or row.get("record_state") != "ISSUED":
            continue
        kept = current_certificate.get(certificate_id)
        if kept is None or (row.get("version") or 0) > (kept.get("version") or 0):
            current_certificate[certificate_id] = row

    for key, row in certificates.items():
        inspection = inspections.get(row.get("inspection_id"))
        if inspection is None:
            raise ValueError(
                f"certificate {key!r}: inspection_id {row.get('inspection_id')!r} does not exist; "
                "expected an inspection_id created by schedule_inspection"
            )
        certificate_id = row.get("certificate_id")
        retired = row.get("certificate_status") == "VOIDED"
        if not retired and certificate_id is not None:
            current = current_certificate.get(certificate_id)
            retired = current is not None and current.get("certificate_status") == "VOIDED"
        if not retired:
            for field in (
                "placement_id",
                "placement_version",
                "order_id",
                "order_version",
                "apiary_registration_id",
                "apiary_lot_id",
                "inspection_date",
                "colony_strength_avg",
            ):
                if row.get(field) != inspection.get(field):
                    raise ValueError(
                        f"certificate {key!r}: {field} {row.get(field)!r} does not match inspection "
                        f"{inspection.get('inspection_id')!r} value {inspection.get(field)!r}"
                    )
        if row.get("lab_report_id") is not None and not any(
            report.get("lab_report_id") == row.get("lab_report_id") for report in lab_reports.values()
        ):
            raise ValueError(
                f"certificate {key!r}: lab_report_id {row.get('lab_report_id')!r} has not been received; "
                "cite a received lab report id or null"
            )

    # 4. committed history is immutable
    for collection_name in ("placements", "lab_reports", "sample_orders", "inspection_certificates"):
        before_rows = before.get(collection_name) or {}
        after_rows = after.get(collection_name) or {}
        for key in sorted(before_rows):
            old = before_rows[key]
            if not _committed_record(collection_name, old):
                continue
            new = after_rows.get(key)
            if new is None:
                raise ValueError(f"{collection_name} record {key!r} is committed and cannot be removed")
            for field in sorted(old):
                if new.get(field) != old.get(field):
                    raise ValueError(
                        f"{collection_name} record {key!r}: committed field {field!r} changed from "
                        f"{old.get(field)!r} to {new.get(field)!r}; committed versions are immutable"
                    )


# --------------------------------------------------------------------------- environment


class StanislausApiaryOffice:
    """Stanislaus County agricultural commissioner apiary inspector console."""

    def __init__(self, config: dict):
        self.config = StanislausApiaryOfficeState(**config)

    # ------------------------------------------------------------------ internals

    @staticmethod
    def _require_str(value, name: str) -> str:
        if not isinstance(value, str) or not value.strip():
            raise _Refused("INVALID_ARGUMENT", f"{name} must be a non-empty string, got {value!r}", name)
        return value

    @staticmethod
    def _require_int(value, name: str, minimum: Optional[int] = None) -> int:
        if isinstance(value, bool) or not isinstance(value, int):
            raise _Refused("INVALID_ARGUMENT", f"{name} must be an integer, got {value!r}", name)
        if minimum is not None and value < minimum:
            raise _Refused("INVALID_ARGUMENT", f"{name} must be >= {minimum}, got {value}", name)
        return value

    @staticmethod
    def _require_number(value, name: str, minimum: Optional[float] = None) -> float:
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise _Refused("INVALID_ARGUMENT", f"{name} must be a number, got {value!r}", name)
        number = float(value)
        if not math.isfinite(number):
            raise _Refused("INVALID_ARGUMENT", f"{name} must be a finite number, got {value!r}", name)
        if minimum is not None and number < minimum:
            raise _Refused("INVALID_ARGUMENT", f"{name} must be >= {minimum}, got {number}", name)
        return number

    @staticmethod
    def _require_bool(value, name: str, code: str = "INVALID_FILTER") -> bool:
        if not isinstance(value, bool):
            raise _Refused(code, f"{name} must be a boolean, got {value!r}", name)
        return value

    def _require_tests(self, value) -> List[str]:
        if not isinstance(value, list):
            raise _Refused(
                "INVALID_ARGUMENT",
                "tests_requested must be a list of test codes from VARROA, NOSEMA, PESTICIDE_RESIDUE",
                "tests_requested",
            )
        chosen: List[str] = []
        for item in value:
            if not isinstance(item, str) or item not in TEST_CODES:
                raise _Refused(
                    "INVALID_ARGUMENT",
                    f"tests_requested contains {item!r}; allowed codes are VARROA, NOSEMA, PESTICIDE_RESIDUE",
                    "tests_requested",
                )
            if item not in chosen:
                chosen.append(item)
        if not chosen:
            raise _Refused(
                "INVALID_ARGUMENT",
                "tests_requested must be a non-empty subset of VARROA, NOSEMA, PESTICIDE_RESIDUE",
                "tests_requested",
            )
        return chosen

    def _require_field_observations(self, value) -> List[str]:
        if not isinstance(value, list):
            raise _Refused(
                "INVALID_ARGUMENT",
                "field_pest_observations must be a list; the only field finding code is AMERICAN_FOULBROOD_SUSPECTED",
                "field_pest_observations",
            )
        chosen: List[str] = []
        for item in value:
            if not isinstance(item, str) or item != "AMERICAN_FOULBROOD_SUSPECTED":
                raise _Refused(
                    "INVALID_ARGUMENT",
                    f"field_pest_observations contains {item!r}; the only field finding code is "
                    "AMERICAN_FOULBROOD_SUSPECTED (laboratory findings come from the lab report)",
                    "field_pest_observations",
                )
            if item not in chosen:
                chosen.append(item)
        return chosen

    @staticmethod
    def _find(collection, **criteria):
        for row in collection.values():
            if all(getattr(row, field) == value for field, value in criteria.items()):
                return row
        return None

    @staticmethod
    def _key_of(collection, target) -> Optional[str]:
        for key, row in collection.items():
            if row is target:
                return key
        return None

    def _now(self) -> datetime:
        return _parse_instant(self.config.current_time, "current_time")

    def _today(self) -> date:
        return _local_date(self._now())

    def _placement(self, placement_id: str, version: int):
        return self._find(self.config.placements, placement_id=placement_id, version=version)

    def _placement_rows(self, placement_id: str):
        rows = [row for row in self.config.placements.values() if row.placement_id == placement_id]
        return sorted(rows, key=lambda row: row.version)

    def _current_placement(self, placement_id: str):
        rows = self._placement_rows(placement_id)
        return rows[-1] if rows else None

    def _sample_order_rows(self, sample_order_id: str):
        rows = [
            row
            for row in self.config.sample_orders.values()
            if row.draft_id is None and row.sample_order_id == sample_order_id
        ]
        return sorted(rows, key=lambda row: row.version or 0)

    def _current_sample_order(self, sample_order_id: str):
        rows = self._sample_order_rows(sample_order_id)
        return rows[-1] if rows else None

    def _lab_report_rows(self, lab_report_id: str):
        rows = [row for row in self.config.lab_reports.values() if row.lab_report_id == lab_report_id]
        return sorted(rows, key=lambda row: row.version)

    def _current_lab_report(self, lab_report_id: str):
        rows = self._lab_report_rows(lab_report_id)
        return rows[-1] if rows else None

    def _certificate_rows(self, certificate_id: str):
        rows = [
            row
            for row in self.config.inspection_certificates.values()
            if row.draft_id is None and row.certificate_id == certificate_id
        ]
        return sorted(rows, key=lambda row: row.version)

    def _current_certificate(self, certificate_id: str):
        rows = self._certificate_rows(certificate_id)
        return rows[-1] if rows else None

    def _live_citation_blocker(self, inspection_id: str, exclude_draft_id: Optional[str] = None) -> Optional[str]:
        """Describe the live certificate record citing an inspection, or None when it is free.

        Citation is judged on the current (highest) version per certificate_id: a
        certificate_id whose highest version is VOIDED no longer blocks, while any unsent
        non-VOIDED draft and any non-VOIDED current version still do.
        """
        drafts = sorted(
            (row for row in self.config.inspection_certificates.values() if row.draft_id is not None),
            key=lambda row: row.draft_id or "",
        )
        for row in drafts:
            if row.inspection_id != inspection_id:
                continue
            if row.draft_id == exclude_draft_id:
                continue
            if row.certificate_status == "VOIDED":
                continue
            return f"unsent certificate draft {row.draft_id}"
        certificate_ids = sorted(
            {
                row.certificate_id
                for row in self.config.inspection_certificates.values()
                if row.certificate_id is not None
            }
        )
        for certificate_id in certificate_ids:
            current = self._current_certificate(certificate_id)
            if current is None or current.inspection_id != inspection_id:
                continue
            if current.certificate_status == "VOIDED":
                continue
            return f"certificate {certificate_id} version {current.version}"
        return None

    def _evidence_retired_for_inspection(self, inspection_id: str) -> bool:
        """True when a certificate_id citing this inspection has a current VOIDED version."""
        certificate_ids = sorted(
            {
                row.certificate_id
                for row in self.config.inspection_certificates.values()
                if row.certificate_id is not None
            }
        )
        for certificate_id in certificate_ids:
            current = self._current_certificate(certificate_id)
            if current is None:
                continue
            if current.inspection_id == inspection_id and current.certificate_status == "VOIDED":
                return True
        return False

    def _current_active_placement(self, placement_id: str, placement_version: int, field: str):
        current = self._current_placement(placement_id)
        if current is None:
            raise _Refused(
                "PLACEMENT_NOT_ELIGIBLE",
                f"No placement confirmation {placement_id} version {placement_version} has been received",
                field,
            )
        if current.version != placement_version:
            raise _Refused(
                "PLACEMENT_NOT_ELIGIBLE",
                f"Placement {placement_id} version {placement_version} is superseded by version {current.version}; "
                "only the current version authorizes an inspection",
                field,
            )
        if current.placement_status != "ACTIVE":
            raise _Refused(
                "PLACEMENT_NOT_ELIGIBLE",
                f"Placement {placement_id} version {placement_version} is WITHDRAWN; the beekeeper has withdrawn "
                "those hives and they cannot be inspected",
                field,
            )
        return current

    def _eligible_lab_reports(self, placement_id: str, placement_version: int) -> List[LabReport]:
        eligible_orders: Dict[str, int] = {}
        for order in self.config.sample_orders.values():
            if order.sample_order_id is None or order.version is None:
                continue
            current = self._current_sample_order(order.sample_order_id)
            if current is None or current.version != order.version:
                continue
            if current.sample_status != "SUBMITTED":
                continue
            if current.placement_id != placement_id or current.placement_version != placement_version:
                continue
            eligible_orders[current.sample_order_id] = current.version
        eligible: List[LabReport] = []
        for report in self.config.lab_reports.values():
            current = self._current_lab_report(report.lab_report_id)
            if current is None or current.version != report.version:
                continue
            if current.report_status not in ("FINAL", "CORRECTED"):
                continue
            if current.sample_order_id not in eligible_orders:
                continue
            if current.sample_order_version != eligible_orders[current.sample_order_id]:
                continue
            eligible.append(current)
        return sorted(eligible, key=lambda row: row.lab_report_id)

    @staticmethod
    def _derive_certificate_values(inspection: Inspection, lab_report: Optional[LabReport]):
        if inspection.colony_strength_avg is None:
            raise _Refused(
                "INSPECTION_INCOMPLETE",
                f"Inspection {inspection.inspection_id} has no recorded colony_strength_avg; record the inspection first",
                "inspection_id",
            )
        findings: List[str] = []
        if lab_report is not None:
            if lab_report.varroa_mites_per_100_bees is not None and (
                Decimal(str(lab_report.varroa_mites_per_100_bees)) > VARROA_THRESHOLD
            ):
                findings.append("VARROA_ABOVE_THRESHOLD")
            if lab_report.nosema_spores_million is not None and (
                Decimal(str(lab_report.nosema_spores_million)) > NOSEMA_THRESHOLD
            ):
                findings.append("NOSEMA_ABOVE_THRESHOLD")
            if lab_report.pesticide_residue_ppm is not None and (
                Decimal(str(lab_report.pesticide_residue_ppm)) > RESIDUE_THRESHOLD
            ):
                findings.append("PESTICIDE_RESIDUE_DETECTED")
        if "AMERICAN_FOULBROOD_SUSPECTED" in inspection.field_pest_observations:
            findings.append("AMERICAN_FOULBROOD_SUSPECTED")
        strength = Decimal(str(inspection.colony_strength_avg))
        if "AMERICAN_FOULBROOD_SUSPECTED" in findings:
            status, next_action = "FAIL", "REMOVE_HIVES"
        elif strength >= Decimal(str(BLOOM_MINIMUM_FRAMES)):
            if findings:
                status, next_action = "CONDITIONAL", "TREAT_AND_REINSPECT"
            else:
                status, next_action = "PASS", "NONE"
        elif strength >= Decimal(str(SERVICEABLE_FLOOR_FRAMES)):
            status, next_action = "CONDITIONAL", "REPLACE_HIVES"
        else:
            status, next_action = "FAIL", "REMOVE_HIVES"
        return findings, status, next_action

    def _staleness(self, row: InspectionCertificate):
        if row.certificate_status == "VOIDED":
            return False, None
        inspection = self._find(self.config.inspections, inspection_id=row.inspection_id)
        if inspection is None:
            return True, "INSPECTION_UNAVAILABLE"
        if inspection.colony_strength_avg is None:
            return True, "INSPECTION_INCOMPLETE"
        report: Optional[LabReport] = None
        if row.lab_report_id is not None:
            current = self._current_lab_report(row.lab_report_id)
            if current is None:
                return True, "LAB_REPORT_UNAVAILABLE"
            eligible = {
                report_row.lab_report_id
                for report_row in self._eligible_lab_reports(row.placement_id, row.placement_version)
            }
            if row.lab_report_id not in eligible:
                if current.report_status == "VOID":
                    return True, "LAB_REPORT_VOID"
                return True, "LAB_REPORT_NOT_CURRENT_ELIGIBLE"
            report = current
        findings, status, next_action = self._derive_certificate_values(inspection, report)
        if set(findings) != set(row.pest_findings):
            return True, "FINDINGS_CHANGED"
        if status != row.certificate_status:
            return True, "STATUS_CHANGED"
        if next_action != row.next_action:
            return True, "NEXT_ACTION_CHANGED"
        return False, None

    def _next_sequence_id(self, counter_name: str, prefix: str, taken):
        number = getattr(self.config, counter_name)
        while True:
            number += 1
            candidate = f"{prefix}{number:04d}"
            if candidate not in taken:
                return candidate, number

    def _next_inspection_id(self):
        return self._next_sequence_id("inspection_seq", "INS-2026-", set(self.config.inspections.keys()))

    def _next_sample_order_id(self):
        taken = {row.sample_order_id for row in self.config.sample_orders.values() if row.sample_order_id}
        return self._next_sequence_id("sample_order_seq", "SMP-2026-", taken)

    def _next_certificate_id(self):
        taken = {row.certificate_id for row in self.config.inspection_certificates.values() if row.certificate_id}
        return self._next_sequence_id("certificate_seq", "CERT-2026-", taken)

    def _next_sample_draft_id(self):
        taken = {row.draft_id for row in self.config.sample_orders.values() if row.draft_id}
        return self._next_sequence_id("sample_draft_seq", "DRF-SMP-", taken)

    def _next_certificate_draft_id(self):
        taken = {row.draft_id for row in self.config.inspection_certificates.values() if row.draft_id}
        return self._next_sequence_id("certificate_draft_seq", "DRF-CERT-", taken)

    # ------------------------------------------------------------------ serializers

    @staticmethod
    def _placement_view(row: PlacementConfirmation) -> dict:
        return {
            "placement_id": row.placement_id,
            "version": row.version,
            "supersedes_version": row.supersedes_version,
            "order_id": row.order_id,
            "order_version": row.order_version,
            "grower_id": row.grower_id,
            "block_id": row.block_id,
            "apiary_registration_id": row.apiary_registration_id,
            "apiary_lot_id": row.apiary_lot_id,
            "hives_placed": row.hives_placed,
            "placed_at": row.placed_at,
            "placement_status": row.placement_status,
            "received_at": row.received_at,
            "apiary_registration_known": row.apiary_registration_known,
        }

    @staticmethod
    def _inspection_view(row: Inspection) -> dict:
        return {
            "inspection_id": row.inspection_id,
            "placement_id": row.placement_id,
            "placement_version": row.placement_version,
            "order_id": row.order_id,
            "order_version": row.order_version,
            "grower_id": row.grower_id,
            "block_id": row.block_id,
            "apiary_registration_id": row.apiary_registration_id,
            "apiary_lot_id": row.apiary_lot_id,
            "inspection_date": row.inspection_date,
            "inspector_id": row.inspector_id,
            "colony_strength_avg": row.colony_strength_avg,
            "field_pest_observations": list(row.field_pest_observations),
            "status": row.status,
        }

    @staticmethod
    def _sample_order_wire(row: SampleOrder) -> dict:
        return {
            "sample_order_id": row.sample_order_id,
            "version": row.version,
            "supersedes_version": row.supersedes_version,
            "placement_id": row.placement_id,
            "placement_version": row.placement_version,
            "apiary_registration_id": row.apiary_registration_id,
            "apiary_lot_id": row.apiary_lot_id,
            "sample_type": row.sample_type,
            "collected_at": row.collected_at,
            "tests_requested": list(row.tests_requested),
            "sample_status": row.sample_status,
        }

    @staticmethod
    def _sample_order_draft_view(row: SampleOrder) -> dict:
        return {
            "draft_id": row.draft_id,
            "inspection_id": row.inspection_id,
            "sample_order_id": row.sample_order_id,
            "version": row.version,
            "supersedes_version": row.supersedes_version,
            "placement_id": row.placement_id,
            "placement_version": row.placement_version,
            "apiary_registration_id": row.apiary_registration_id,
            "apiary_lot_id": row.apiary_lot_id,
            "sample_type": row.sample_type,
            "collected_at": row.collected_at,
            "tests_requested": list(row.tests_requested),
            "sample_status": row.sample_status,
            "draft_status": row.draft_status,
        }

    @staticmethod
    def _lab_report_view(row: LabReport) -> dict:
        return {
            "lab_report_id": row.lab_report_id,
            "version": row.version,
            "supersedes_version": row.supersedes_version,
            "sample_order_id": row.sample_order_id,
            "sample_order_version": row.sample_order_version,
            "apiary_registration_id": row.apiary_registration_id,
            "apiary_lot_id": row.apiary_lot_id,
            "varroa_mites_per_100_bees": row.varroa_mites_per_100_bees,
            "nosema_spores_million": row.nosema_spores_million,
            "pesticide_residue_ppm": row.pesticide_residue_ppm,
            "report_status": row.report_status,
            "reported_at": row.reported_at,
            "received_at": row.received_at,
        }

    @staticmethod
    def _certificate_wire(row: InspectionCertificate) -> dict:
        return {
            "certificate_id": row.certificate_id,
            "version": row.version,
            "supersedes_version": row.supersedes_version,
            "placement_id": row.placement_id,
            "placement_version": row.placement_version,
            "order_id": row.order_id,
            "order_version": row.order_version,
            "apiary_registration_id": row.apiary_registration_id,
            "apiary_lot_id": row.apiary_lot_id,
            "inspection_date": row.inspection_date,
            "colony_strength_avg": row.colony_strength_avg,
            "pest_findings": list(row.pest_findings),
            "certificate_status": row.certificate_status,
            "valid_until": row.valid_until,
            "next_action": row.next_action,
            "lab_report_id": row.lab_report_id,
            "issued_at": row.issued_at,
        }

    def _certificate_draft_view(self, row: InspectionCertificate) -> dict:
        view = {
            "draft_id": row.draft_id,
            "record_state": row.record_state,
            "certificate_id": row.certificate_id,
            "version": row.version,
            "supersedes_version": row.supersedes_version,
            "placement_id": row.placement_id,
            "placement_version": row.placement_version,
            "order_id": row.order_id,
            "order_version": row.order_version,
            "apiary_registration_id": row.apiary_registration_id,
            "apiary_lot_id": row.apiary_lot_id,
            "inspection_id": row.inspection_id,
            "inspection_date": row.inspection_date,
            "colony_strength_avg": row.colony_strength_avg,
            "pest_findings": list(row.pest_findings),
            "certificate_status": row.certificate_status,
            "valid_until": row.valid_until,
            "next_action": row.next_action,
            "lab_report_id": row.lab_report_id,
            "issued_at": row.issued_at,
        }
        return view

    # ------------------------------------------------------------------ placement intake

    @tool
    def import_placement_confirmation(
        self,
        placement_id: str,
        version: int,
        supersedes_version: Optional[int],
        order_id: str,
        order_version: int,
        grower_id: str,
        block_id: str,
        apiary_registration_id: str,
        apiary_lot_id: str,
        hives_placed: int,
        placed_at: str,
        placement_status: Literal["ACTIVE", "WITHDRAWN"],
    ) -> dict:
        """Receive Golden Valley Apiaries' flat placement confirmation wire verbatim.

        Stores the exact wire values for inspection eligibility. Version 1 requires
        supersedes_version null; a later version must be the current highest + 1 and
        supersede the current highest. An exact duplicate is refused without a write. An
        apiary_registration_id this office does not hold is still accepted and flagged
        apiary_registration_known=false. Creates no order, registration or hive custody.

        Args:
            placement_id: Placement business ID from the beekeeper wire.
            version: Positive version starting at 1.
            supersedes_version: Immediately prior version, or null for version 1.
            order_id: Pollination order business ID carried on the wire.
            order_version: Exact order version consumed by the placement.
            grower_id: Grower business ID carried on the wire.
            block_id: Orchard block business ID carried on the wire.
            apiary_registration_id: Apiary registration ID cited by the placement.
            apiary_lot_id: Beekeeper apiary lot ID cited by the placement.
            hives_placed: Hives placed; must be greater than zero.
            placed_at: ISO 8601 UTC placement instant, e.g. 2026-02-20T17:45:00Z.
            placement_status: ACTIVE or WITHDRAWN.

        Returns:
            dict of the stored wire fields plus received_at and apiary_registration_known.
        """
        try:
            self._require_str(placement_id, "placement_id")
            self._require_int(version, "version", minimum=1)
            if supersedes_version is not None:
                self._require_int(supersedes_version, "supersedes_version", minimum=1)
            self._require_str(order_id, "order_id")
            self._require_int(order_version, "order_version", minimum=1)
            self._require_str(grower_id, "grower_id")
            self._require_str(block_id, "block_id")
            self._require_str(apiary_registration_id, "apiary_registration_id")
            self._require_str(apiary_lot_id, "apiary_lot_id")
            self._require_int(hives_placed, "hives_placed", minimum=1)
            _parse_instant(placed_at, "placed_at")
            if placement_status not in ("ACTIVE", "WITHDRAWN"):
                raise _Refused(
                    "INVALID_ARGUMENT",
                    f"placement_status must be ACTIVE or WITHDRAWN, got {placement_status!r}",
                    "placement_status",
                )

            existing = self._placement(placement_id, version)
            if existing is not None:
                identical = (
                    existing.supersedes_version == supersedes_version
                    and existing.order_id == order_id
                    and existing.order_version == order_version
                    and existing.grower_id == grower_id
                    and existing.block_id == block_id
                    and existing.apiary_registration_id == apiary_registration_id
                    and existing.apiary_lot_id == apiary_lot_id
                    and existing.hives_placed == hives_placed
                    and existing.placed_at == placed_at
                    and existing.placement_status == placement_status
                )
                if identical:
                    raise _Refused(
                        "DUPLICATE_IMPORT",
                        f"Placement confirmation {placement_id} version {version} has already been received with "
                        "identical values; re-send only a new version",
                        "placement_id",
                    )
                raise _Refused(
                    "VERSION_CONFLICT",
                    f"Placement confirmation {placement_id} version {version} already exists with different values; "
                    "corrections must be sent as a new version superseding the current highest",
                    "version",
                )

            rows = self._placement_rows(placement_id)
            if not rows:
                if version != 1:
                    raise _Refused(
                        "VERSION_SEQUENCE_INVALID",
                        f"Placement {placement_id} has no received version; the first import must be version 1 with "
                        "supersedes_version null",
                        "version",
                    )
                if supersedes_version is not None:
                    raise _Refused(
                        "VERSION_SEQUENCE_INVALID",
                        f"Placement {placement_id} version 1 must have supersedes_version null, got "
                        f"{supersedes_version}",
                        "supersedes_version",
                    )
            else:
                highest = rows[-1].version
                if version != highest + 1:
                    raise _Refused(
                        "VERSION_SEQUENCE_INVALID",
                        f"Placement {placement_id} current version is {highest}; the next acceptable version is "
                        f"{highest + 1}, got {version}",
                        "version",
                    )
                if supersedes_version != highest:
                    raise _Refused(
                        "VERSION_SEQUENCE_INVALID",
                        f"Placement {placement_id} version {version} must have supersedes_version {highest}, got "
                        f"{supersedes_version!r}",
                        "supersedes_version",
                    )

            row = PlacementConfirmation(
                placement_id=placement_id,
                version=version,
                supersedes_version=supersedes_version,
                order_id=order_id,
                order_version=order_version,
                grower_id=grower_id,
                block_id=block_id,
                apiary_registration_id=apiary_registration_id,
                apiary_lot_id=apiary_lot_id,
                hives_placed=hives_placed,
                placed_at=placed_at,
                placement_status=placement_status,
                received_at=self.config.current_time,
                apiary_registration_known=apiary_registration_id in self.config.registrations,
            )
            new_state = self.config.model_copy(deep=True)
            new_state.placements[f"{placement_id}#v{version}"] = row
            self.config = new_state
            return self._placement_view(row)
        except _Refused as refusal:
            return refusal.payload

    @tool
    def list_placement_confirmations(self, placement_id: Optional[str] = None, current_only: bool = True) -> dict:
        """Read received placement confirmation versions with their receipt metadata.

        Args:
            placement_id: Optional placement business ID filter; omit to list every placement.
            current_only: When true (default) return only the highest version per placement_id; when
                false return every received version.

        Returns:
            dict with items (each carries every placement wire field plus received_at and
            apiary_registration_known) and total.
        """
        try:
            if placement_id is not None:
                self._require_str(placement_id, "placement_id")
            self._require_bool(current_only, "current_only")
            rows = list(self.config.placements.values())
            if placement_id is not None:
                rows = [row for row in rows if row.placement_id == placement_id]
            if current_only:
                kept = []
                for row in rows:
                    current = self._current_placement(row.placement_id)
                    if current is not None and current.version == row.version:
                        kept.append(row)
                rows = kept
            rows = sorted(rows, key=lambda row: (row.placement_id, row.version))
            items = [self._placement_view(row) for row in rows]
            return {"items": items, "total": len(items)}
        except _Refused as refusal:
            return refusal.payload

    # ------------------------------------------------------------------ inspections

    @tool
    def schedule_inspection(
        self,
        placement_id: str,
        placement_version: int,
        inspection_date: str,
        inspector_id: str,
        inspection_id: Optional[str] = None,
    ) -> dict:
        """Create or re-point a scheduled inspection against a current ACTIVE placement.

        The placement version must be the current highest version, ACTIVE, and cite an
        apiary registration this office holds. The intended local date must be on or after
        the placement's local placed_at date; a future date is allowed for scheduling.
        Copies order, grower, block, registration and lot values from the placement wire.

        Args:
            placement_id: Placement business ID to inspect.
            placement_version: Exact current placement version to consume.
            inspection_date: Intended local date (YYYY-MM-DD) in America/Los_Angeles.
            inspector_id: Active inspector ID from list_reference_data.
            inspection_id: Optional existing SCHEDULED inspection to update or re-point.

        Returns:
            dict of the inspection record with inspection_id, copied placement identity,
            inspection_date, inspector_id, colony_strength_avg null and status SCHEDULED.
        """
        try:
            self._require_str(placement_id, "placement_id")
            self._require_int(placement_version, "placement_version", minimum=1)
            self._require_str(inspector_id, "inspector_id")
            intended = _parse_local_date(inspection_date, "inspection_date")

            existing = None
            if inspection_id is not None:
                self._require_str(inspection_id, "inspection_id")
                existing = self.config.inspections.get(inspection_id)
                if existing is None:
                    raise _Refused(
                        "INSPECTION_NOT_FOUND",
                        f"No inspection with inspection_id {inspection_id}; omit inspection_id to schedule a new one",
                        "inspection_id",
                    )
                if existing.status != "SCHEDULED":
                    raise _Refused(
                        "INSPECTION_NOT_EDITABLE",
                        f"Inspection {inspection_id} has status {existing.status}; only a SCHEDULED inspection can be "
                        "re-pointed (use correct_inspection for a recorded one)",
                        "inspection_id",
                    )

            placement = self._current_active_placement(placement_id, placement_version, "placement_version")
            if placement.apiary_registration_id not in self.config.registrations:
                known = ", ".join(sorted(self.config.registrations)) or "none"
                raise _Refused(
                    "REGISTRATION_NOT_HELD",
                    f"Placement {placement_id} cites apiary registration {placement.apiary_registration_id}, which this "
                    f"office does not hold; registrations held: {known}",
                    "apiary_registration_id",
                )
            inspector = self.config.inspectors.get(inspector_id)
            if inspector is None:
                active = sorted(key for key, row in self.config.inspectors.items() if row.active)
                raise _Refused(
                    "INSPECTOR_NOT_AVAILABLE",
                    f"No inspector with inspector_id {inspector_id}; active inspectors: {', '.join(active) or 'none'}",
                    "inspector_id",
                )
            if not inspector.active:
                raise _Refused(
                    "INSPECTOR_NOT_AVAILABLE",
                    f"Inspector {inspector_id} is inactive; choose an active inspector from list_reference_data",
                    "inspector_id",
                )
            placed_local = _local_date(_parse_instant(placement.placed_at, "placed_at"))
            if intended < placed_local:
                raise _Refused(
                    "INSPECTION_DATE_INVALID",
                    f"inspection_date {intended.isoformat()} is before the placement's local placement date "
                    f"{placed_local.isoformat()}; choose {placed_local.isoformat()} or later",
                    "inspection_date",
                )

            new_state = self.config.model_copy(deep=True)
            if existing is None:
                new_id, next_seq = self._next_inspection_id()
                row = Inspection(
                    inspection_id=new_id,
                    placement_id=placement.placement_id,
                    placement_version=placement.version,
                    order_id=placement.order_id,
                    order_version=placement.order_version,
                    grower_id=placement.grower_id,
                    block_id=placement.block_id,
                    apiary_registration_id=placement.apiary_registration_id,
                    apiary_lot_id=placement.apiary_lot_id,
                    inspection_date=intended.isoformat(),
                    inspector_id=inspector_id,
                    colony_strength_avg=None,
                    field_pest_observations=[],
                    status="SCHEDULED",
                )
                new_state.inspection_seq = next_seq
                new_state.inspections[row.inspection_id] = row
            else:
                row = new_state.inspections[existing.inspection_id]
                row.placement_id = placement.placement_id
                row.placement_version = placement.version
                row.order_id = placement.order_id
                row.order_version = placement.order_version
                row.grower_id = placement.grower_id
                row.block_id = placement.block_id
                row.apiary_registration_id = placement.apiary_registration_id
                row.apiary_lot_id = placement.apiary_lot_id
                row.inspection_date = intended.isoformat()
                row.inspector_id = inspector_id
                row.colony_strength_avg = None
                row.field_pest_observations = []
                row.status = "SCHEDULED"
            self.config = new_state
            return self._inspection_view(row)
        except _Refused as refusal:
            return refusal.payload

    @tool
    def record_inspection(
        self,
        inspection_id: str,
        inspection_date: str,
        colony_strength_avg: float,
        field_pest_observations: list,
    ) -> dict:
        """Record the physical colony-strength measurement and field pest observations.

        The inspection must be SCHEDULED and its placement version must still be the current
        ACTIVE version. The performed local date must be on or after the placement's local
        placed_at date and not later than current_time's local date. Strength is a positive
        decimal average of active frames of adult bees.

        Args:
            inspection_id: Scheduled local inspection ID.
            inspection_date: Actual local date (YYYY-MM-DD) in America/Los_Angeles.
            colony_strength_avg: Decimal average frames of adult bees; greater than zero.
            field_pest_observations: List of field finding codes; the only allowed item is
                AMERICAN_FOULBROOD_SUSPECTED, and an empty list means no field finding.

        Returns:
            dict of the updated inspection with colony_strength_avg, field_pest_observations
            and status RECORDED.
        """
        try:
            self._require_str(inspection_id, "inspection_id")
            performed = _parse_local_date(inspection_date, "inspection_date")
            strength = self._require_number(colony_strength_avg, "colony_strength_avg", minimum=0.0)
            if strength <= 0.0:
                raise _Refused(
                    "INSPECTION_NOT_RECORDABLE",
                    f"colony_strength_avg must be greater than zero frames of adult bees, got {strength}",
                    "colony_strength_avg",
                )
            observations = self._require_field_observations(field_pest_observations)

            inspection = self.config.inspections.get(inspection_id)
            if inspection is None:
                raise _Refused(
                    "INSPECTION_NOT_FOUND",
                    f"No inspection with inspection_id {inspection_id}; schedule one first",
                    "inspection_id",
                )
            if inspection.status != "SCHEDULED":
                raise _Refused(
                    "INSPECTION_NOT_RECORDABLE",
                    f"Inspection {inspection_id} has status {inspection.status}; only a SCHEDULED inspection can be "
                    "recorded",
                    "inspection_id",
                )
            placement = None
            try:
                placement = self._current_active_placement(
                    inspection.placement_id, inspection.placement_version, "inspection_id"
                )
            except _Refused as placement_refusal:
                raise _Refused(
                    "INSPECTION_NOT_RECORDABLE",
                    f"Inspection {inspection_id} cannot be recorded because its placement version is no longer current "
                    f"ACTIVE ({placement_refusal.payload['error']['message']}); re-point it with schedule_inspection or "
                    "cancel it",
                    "inspection_id",
                )
            placed_local = _local_date(_parse_instant(placement.placed_at, "placed_at"))
            if performed < placed_local:
                raise _Refused(
                    "INSPECTION_NOT_RECORDABLE",
                    f"inspection_date {performed.isoformat()} is before the placement's local placement date "
                    f"{placed_local.isoformat()}",
                    "inspection_date",
                )
            today = self._today()
            if performed > today:
                raise _Refused(
                    "INSPECTION_NOT_RECORDABLE",
                    f"inspection_date {performed.isoformat()} is later than the current local date "
                    f"{today.isoformat()}; a future inspection cannot be recorded",
                    "inspection_date",
                )

            new_state = self.config.model_copy(deep=True)
            row = new_state.inspections[inspection_id]
            row.inspection_date = performed.isoformat()
            row.colony_strength_avg = strength
            row.field_pest_observations = observations
            row.status = "RECORDED"
            self.config = new_state
            return self._inspection_view(row)
        except _Refused as refusal:
            return refusal.payload

    @tool
    def correct_inspection(
        self,
        inspection_id: str,
        colony_strength_avg: Optional[float] = None,
        inspection_date: Optional[str] = None,
        field_pest_observations: Optional[list] = None,
        placement_id: Optional[str] = None,
        placement_version: Optional[int] = None,
    ) -> dict:
        """Correct a recorded or void-retired certified inspection.

        Supplies only the fields to replace: strength, date, field observations, or a
        re-point to a different current ACTIVE placement version (supply placement_id and
        placement_version together). Citation is judged on the current highest version per
        certificate_id: while a non-VOIDED current certificate version or a non-VOIDED unsent
        draft cites the inspection, the certificate correction or VOID path is the only route;
        once the citing certificate's current version is VOIDED the inspection is correctable
        again and returns to RECORDED, so a replacement certificate can be staged under a new
        certificate_id.

        Args:
            inspection_id: Recorded local inspection ID to correct.
            colony_strength_avg: Optional replacement positive decimal frames of adult bees.
            inspection_date: Optional replacement local date (YYYY-MM-DD); must not be in the future.
            field_pest_observations: Optional replacement list; only AMERICAN_FOULBROOD_SUSPECTED allowed.
            placement_id: Optional replacement placement business ID, with placement_version.
            placement_version: Optional replacement exact current placement version, with placement_id.

        Returns:
            dict of the corrected inspection record with its placement identity, evidence and
            status RECORDED.
        """
        try:
            self._require_str(inspection_id, "inspection_id")
            if (
                colony_strength_avg is None
                and inspection_date is None
                and field_pest_observations is None
                and placement_id is None
                and placement_version is None
            ):
                raise _Refused(
                    "INSPECTION_CORRECTION_EMPTY",
                    "Supply at least one of colony_strength_avg, inspection_date, field_pest_observations or "
                    "placement_id with placement_version",
                    "inspection_id",
                )
            if (placement_id is None) != (placement_version is None):
                raise _Refused(
                    "INSPECTION_CORRECTION_INVALID",
                    "placement_id and placement_version must be supplied together to re-point an inspection",
                    "placement_id" if placement_id is None else "placement_version",
                )
            new_strength = None
            if colony_strength_avg is not None:
                new_strength = self._require_number(colony_strength_avg, "colony_strength_avg", minimum=0.0)
                if new_strength <= 0.0:
                    raise _Refused(
                        "INSPECTION_CORRECTION_INVALID",
                        f"colony_strength_avg must be greater than zero frames of adult bees, got {new_strength}",
                        "colony_strength_avg",
                    )
            new_date = None
            if inspection_date is not None:
                new_date = _parse_local_date(inspection_date, "inspection_date")
            new_observations = None
            if field_pest_observations is not None:
                new_observations = self._require_field_observations(field_pest_observations)

            inspection = self.config.inspections.get(inspection_id)
            if inspection is None:
                raise _Refused(
                    "INSPECTION_NOT_FOUND",
                    f"No inspection with inspection_id {inspection_id}",
                    "inspection_id",
                )
            if inspection.status not in ("RECORDED", "CERTIFIED"):
                raise _Refused(
                    "INSPECTION_NOT_CORRECTABLE",
                    f"Inspection {inspection_id} has status {inspection.status}; only a RECORDED or CERTIFIED "
                    "inspection can be corrected locally",
                    "inspection_id",
                )
            blocker = self._live_citation_blocker(inspection_id)
            if blocker is not None:
                raise _Refused(
                    "INSPECTION_CITED",
                    f"Inspection {inspection_id} is cited by live certificate record {blocker}; VOID that "
                    "certificate, or use the certificate correction path, before correcting the inspection",
                    "inspection_id",
                )

            if placement_id is not None:
                self._require_str(placement_id, "placement_id")
                self._require_int(placement_version, "placement_version", minimum=1)
                placement = self._current_active_placement(placement_id, placement_version, "placement_version")
                if placement.apiary_registration_id not in self.config.registrations:
                    known = ", ".join(sorted(self.config.registrations)) or "none"
                    raise _Refused(
                        "REGISTRATION_NOT_HELD",
                        f"Placement {placement_id} cites apiary registration "
                        f"{placement.apiary_registration_id}, which this office does not hold; registrations held: {known}",
                        "apiary_registration_id",
                    )
            else:
                placement = self._placement(inspection.placement_id, inspection.placement_version)
                if placement is None:
                    raise _Refused(
                        "PLACEMENT_NOT_ELIGIBLE",
                        f"Inspection {inspection_id} cites placement {inspection.placement_id} version "
                        f"{inspection.placement_version}, which is no longer stored",
                        "placement_id",
                    )

            final_date = new_date if new_date is not None else _parse_local_date(
                inspection.inspection_date, "inspection_date"
            )
            placed_local = _local_date(_parse_instant(placement.placed_at, "placed_at"))
            if final_date < placed_local:
                raise _Refused(
                    "INSPECTION_DATE_INVALID",
                    f"inspection_date {final_date.isoformat()} is before the placement's local placement date "
                    f"{placed_local.isoformat()}",
                    "inspection_date",
                )
            today = self._today()
            if final_date > today:
                raise _Refused(
                    "INSPECTION_DATE_INVALID",
                    f"inspection_date {final_date.isoformat()} is later than the current local date "
                    f"{today.isoformat()}; a future inspection cannot be recorded",
                    "inspection_date",
                )

            new_state = self.config.model_copy(deep=True)
            row = new_state.inspections[inspection_id]
            row.placement_id = placement.placement_id
            row.placement_version = placement.version
            row.order_id = placement.order_id
            row.order_version = placement.order_version
            row.grower_id = placement.grower_id
            row.block_id = placement.block_id
            row.apiary_registration_id = placement.apiary_registration_id
            row.apiary_lot_id = placement.apiary_lot_id
            row.inspection_date = final_date.isoformat()
            if new_strength is not None:
                row.colony_strength_avg = new_strength
            if new_observations is not None:
                row.field_pest_observations = new_observations
            if row.status == "CERTIFIED":
                row.status = "RECORDED"
            self.config = new_state
            return self._inspection_view(row)
        except _Refused as refusal:
            return refusal.payload

    @tool
    def cancel_inspection(self, inspection_id: str) -> dict:
        """Cancel a scheduled inspection that cannot proceed.

        Args:
            inspection_id: Scheduled local inspection ID to cancel.

        Returns:
            dict of the inspection record with status CANCELLED.
        """
        try:
            self._require_str(inspection_id, "inspection_id")
            inspection = self.config.inspections.get(inspection_id)
            if inspection is None:
                raise _Refused(
                    "INSPECTION_NOT_FOUND",
                    f"No inspection with inspection_id {inspection_id}",
                    "inspection_id",
                )
            if inspection.status != "SCHEDULED":
                raise _Refused(
                    "INSPECTION_NOT_CANCELLABLE",
                    f"Inspection {inspection_id} has status {inspection.status}; only a SCHEDULED inspection can be "
                    "cancelled",
                    "inspection_id",
                )
            new_state = self.config.model_copy(deep=True)
            row = new_state.inspections[inspection_id]
            row.status = "CANCELLED"
            self.config = new_state
            return self._inspection_view(row)
        except _Refused as refusal:
            return refusal.payload

    @tool
    def list_inspections(
        self,
        inspection_id: Optional[str] = None,
        placement_id: Optional[str] = None,
        status: Optional[Literal["SCHEDULED", "RECORDED", "CERTIFIED", "CANCELLED"]] = None,
    ) -> dict:
        """Read inspections with their complete local evidence.

        Args:
            inspection_id: Optional local inspection ID filter.
            placement_id: Optional placement business ID filter.
            status: Optional status filter: SCHEDULED, RECORDED, CERTIFIED or CANCELLED.

        Returns:
            dict with items (every inspection field) sorted by inspection_id, and total.
        """
        try:
            if inspection_id is not None:
                self._require_str(inspection_id, "inspection_id")
            if placement_id is not None:
                self._require_str(placement_id, "placement_id")
            if status is not None and status not in ("SCHEDULED", "RECORDED", "CERTIFIED", "CANCELLED"):
                raise _Refused(
                    "INVALID_FILTER",
                    f"status {status!r} is not a valid inspection status; allowed values are SCHEDULED, RECORDED, "
                    "CERTIFIED, CANCELLED",
                    "status",
                )
            rows = list(self.config.inspections.values())
            if inspection_id is not None:
                rows = [row for row in rows if row.inspection_id == inspection_id]
            if placement_id is not None:
                rows = [row for row in rows if row.placement_id == placement_id]
            if status is not None:
                rows = [row for row in rows if row.status == status]
            rows = sorted(rows, key=lambda row: row.inspection_id)
            items = [self._inspection_view(row) for row in rows]
            return {"items": items, "total": len(items)}
        except _Refused as refusal:
            return refusal.payload

    # ------------------------------------------------------------------ sample orders

    @tool
    def save_sample_order_draft(
        self,
        inspection_id: str,
        sample_type: Literal["ADULT_BEES", "BROOD", "HONEY", "POLLEN"],
        collected_at: str,
        tests_requested: list,
        draft_id: Optional[str] = None,
    ) -> dict:
        """Create or update an unsent sample order draft for a recorded inspection.

        The inspection must be RECORDED or CERTIFIED. collected_at must fall on the
        inspection's local date in America/Los_Angeles and must not be later than
        current_time. No wire is sent; export_sample_order publishes it.

        Args:
            inspection_id: Recorded or certified inspection supplying placement and date context.
            sample_type: ADULT_BEES, BROOD, HONEY or POLLEN.
            collected_at: ISO 8601 UTC collection instant, e.g. 2026-02-24T19:10:00Z.
            tests_requested: Non-empty subset of VARROA, NOSEMA, PESTICIDE_RESIDUE.
            draft_id: Optional unsent draft ID to update; omit to create a new draft.

        Returns:
            dict of the draft with draft_id, copied placement identity, sample_type,
            collected_at, tests_requested, draft_status SUBMITTED and null wire IDs.
        """
        try:
            self._require_str(inspection_id, "inspection_id")
            if sample_type not in SAMPLE_TYPES:
                raise _Refused(
                    "SAMPLE_ORDER_DRAFT_INVALID",
                    f"sample_type must be one of ADULT_BEES, BROOD, HONEY, POLLEN; got {sample_type!r}",
                    "sample_type",
                )
            collected = _parse_instant(collected_at, "collected_at")
            chosen_tests = self._require_tests(tests_requested)

            existing = None
            draft_key = None
            if draft_id is not None:
                self._require_str(draft_id, "draft_id")
                existing = self._find(self.config.sample_orders, draft_id=draft_id)
                if existing is None:
                    raise _Refused(
                        "SAMPLE_ORDER_DRAFT_INVALID",
                        f"No unsent sample order draft with draft_id {draft_id}",
                        "draft_id",
                    )
                if existing.draft_status == "VOIDED":
                    raise _Refused(
                        "SAMPLE_ORDER_DRAFT_INVALID",
                        f"Sample order draft {draft_id} is a VOIDED retirement draft; discard it instead of editing it",
                        "draft_id",
                    )
                draft_key = self._key_of(self.config.sample_orders, existing)

            inspection = self.config.inspections.get(inspection_id)
            if inspection is None:
                raise _Refused(
                    "SAMPLE_ORDER_DRAFT_INVALID",
                    f"No inspection with inspection_id {inspection_id}",
                    "inspection_id",
                )
            if inspection.status not in ("RECORDED", "CERTIFIED"):
                raise _Refused(
                    "SAMPLE_ORDER_DRAFT_INVALID",
                    f"Inspection {inspection_id} has status {inspection.status}; a sample order requires a RECORDED or "
                    "CERTIFIED inspection",
                    "inspection_id",
                )
            if collected > self._now():
                raise _Refused(
                    "SAMPLE_ORDER_DRAFT_INVALID",
                    f"collected_at {collected_at} is later than current_time {self.config.current_time}",
                    "collected_at",
                )
            inspection_local = _parse_local_date(inspection.inspection_date, "inspection_date")
            collected_local = _local_date(collected)
            if collected_local != inspection_local:
                raise _Refused(
                    "SAMPLE_ORDER_DRAFT_INVALID",
                    f"collected_at {collected_at} falls on local date {collected_local.isoformat()} but the inspection "
                    f"local date is {inspection_local.isoformat()}; the sample must be collected on the inspection date",
                    "collected_at",
                )

            new_state = self.config.model_copy(deep=True)
            if existing is None:
                new_draft_id, next_seq = self._next_sample_draft_id()
                draft_key = new_draft_id
                new_state.sample_draft_seq = next_seq
                row = SampleOrder(
                    draft_id=new_draft_id,
                    draft_status="SUBMITTED",
                    sample_order_id=None,
                    version=None,
                    supersedes_version=None,
                    placement_id=inspection.placement_id,
                    placement_version=inspection.placement_version,
                    apiary_registration_id=inspection.apiary_registration_id,
                    apiary_lot_id=inspection.apiary_lot_id,
                    sample_type=sample_type,
                    collected_at=collected_at,
                    tests_requested=chosen_tests,
                    sample_status=None,
                    inspection_id=inspection.inspection_id,
                    exported_at=None,
                )
            else:
                row = new_state.sample_orders[draft_key]
                row.placement_id = inspection.placement_id
                row.placement_version = inspection.placement_version
                row.apiary_registration_id = inspection.apiary_registration_id
                row.apiary_lot_id = inspection.apiary_lot_id
                row.sample_type = sample_type
                row.collected_at = collected_at
                row.tests_requested = chosen_tests
                row.inspection_id = inspection.inspection_id
            new_state.sample_orders[draft_key] = row
            self.config = new_state
            return self._sample_order_draft_view(row)
        except _Refused as refusal:
            return refusal.payload

    @tool
    def discard_sample_order_draft(self, draft_id: str) -> dict:
        """Remove an unsent sample order draft with no wire and no business-ID consumption.

        Args:
            draft_id: Unsent sample order draft ID.

        Returns:
            dict with draft_id and discarded true.
        """
        try:
            self._require_str(draft_id, "draft_id")
            draft = self._find(self.config.sample_orders, draft_id=draft_id)
            if draft is None:
                raise _Refused(
                    "DRAFT_NOT_DISCARDABLE",
                    f"No unsent sample order draft with draft_id {draft_id}; exported versions cannot be discarded",
                    "draft_id",
                )
            key = self._key_of(self.config.sample_orders, draft)
            new_state = self.config.model_copy(deep=True)
            del new_state.sample_orders[key]
            self.config = new_state
            return {"draft_id": draft_id, "discarded": True}
        except _Refused as refusal:
            return refusal.payload

    @tool
    def prepare_sample_order_void(self, sample_order_id: str) -> dict:
        """Stage a VOIDED next sample-order version to withdraw a sent sample order.

        Use when the sent sample order cites a wrong placement, lot, sample type or
        collection time. A changed test panel for the same physical sample is a new order.
        The staged draft must be published with export_sample_order.

        Args:
            sample_order_id: Sent sample order business ID to withdraw.

        Returns:
            dict of the staged void draft with draft_id, proposed version and supersedes_version,
            preserved wire values, sample_status VOIDED and draft_status VOIDED.
        """
        try:
            self._require_str(sample_order_id, "sample_order_id")
            current = self._current_sample_order(sample_order_id)
            if current is None:
                raise _Refused(
                    "SAMPLE_ORDER_NOT_VOIDABLE",
                    f"No exported sample order with sample_order_id {sample_order_id}",
                    "sample_order_id",
                )
            if current.sample_status == "VOIDED":
                raise _Refused(
                    "SAMPLE_ORDER_NOT_VOIDABLE",
                    f"Sample order {sample_order_id} is already VOIDED at version {current.version}",
                    "sample_order_id",
                )
            for row in self.config.sample_orders.values():
                if row.draft_id is not None and row.sample_order_id == sample_order_id:
                    raise _Refused(
                        "SAMPLE_ORDER_NOT_VOIDABLE",
                        f"Sample order {sample_order_id} already has pending draft {row.draft_id}; discard or export it "
                        "first",
                        "sample_order_id",
                    )
            new_state = self.config.model_copy(deep=True)
            new_draft_id, next_seq = self._next_sample_draft_id()
            new_state.sample_draft_seq = next_seq
            row = SampleOrder(
                draft_id=new_draft_id,
                draft_status="VOIDED",
                sample_order_id=sample_order_id,
                version=current.version + 1,
                supersedes_version=current.version,
                placement_id=current.placement_id,
                placement_version=current.placement_version,
                apiary_registration_id=current.apiary_registration_id,
                apiary_lot_id=current.apiary_lot_id,
                sample_type=current.sample_type,
                collected_at=current.collected_at,
                tests_requested=list(current.tests_requested),
                sample_status="VOIDED",
                inspection_id=current.inspection_id,
                exported_at=None,
            )
            new_state.sample_orders[new_draft_id] = row
            self.config = new_state
            return self._sample_order_draft_view(row)
        except _Refused as refusal:
            return refusal.payload

    @tool
    def export_sample_order(self, draft_id: str) -> dict:
        """Publish a sample order draft to Central Valley Bee Lab.

        A normal draft becomes version 1 SUBMITTED under a newly assigned sample_order_id;
        it requires a RECORDED or CERTIFIED inspection, a still-current ACTIVE placement
        version, collected_at on the inspection's local date and not in the future, and a
        non-empty test panel. A void draft staged by prepare_sample_order_void becomes the
        next VOIDED version. The draft is removed and the wire values are returned.

        Args:
            draft_id: Unsent sample order draft ID to publish.

        Returns:
            dict of the exported sample order wire: sample_order_id, version, supersedes_version,
            placement identity, sample_type, collected_at, tests_requested and sample_status.
        """
        try:
            self._require_str(draft_id, "draft_id")
            draft = self._find(self.config.sample_orders, draft_id=draft_id)
            if draft is None:
                raise _Refused(
                    "SAMPLE_ORDER_EXPORT_REFUSED",
                    f"No unsent sample order draft with draft_id {draft_id}; export is refused",
                    "draft_id",
                )
            draft_key = self._key_of(self.config.sample_orders, draft)

            if draft.draft_status == "VOIDED":
                current = self._current_sample_order(draft.sample_order_id or "")
                if current is None:
                    raise _Refused(
                        "SAMPLE_ORDER_EXPORT_REFUSED",
                        f"Sample order {draft.sample_order_id} no longer exists; the void draft cannot be published",
                        "draft_id",
                    )
                if current.version != draft.supersedes_version:
                    raise _Refused(
                        "SAMPLE_ORDER_EXPORT_REFUSED",
                        f"Sample order {draft.sample_order_id} current version is {current.version} but the void draft "
                        f"supersedes version {draft.supersedes_version}; prepare the void again",
                        "sample_order_id",
                    )
                if current.sample_status != "SUBMITTED":
                    raise _Refused(
                        "SAMPLE_ORDER_EXPORT_REFUSED",
                        f"Sample order {draft.sample_order_id} current version {current.version} is "
                        f"{current.sample_status}; only a SUBMITTED version can be voided",
                        "sample_order_id",
                    )
                version = current.version + 1
                supersedes = current.version
                sample_order_id = draft.sample_order_id
                counter_update = None
            else:
                inspection = self.config.inspections.get(draft.inspection_id)
                if inspection is None:
                    raise _Refused(
                        "SAMPLE_ORDER_EXPORT_REFUSED",
                        f"Draft {draft_id} cites inspection {draft.inspection_id}, which no longer exists",
                        "draft_id",
                    )
                if inspection.status not in ("RECORDED", "CERTIFIED"):
                    raise _Refused(
                        "SAMPLE_ORDER_EXPORT_REFUSED",
                        f"Inspection {inspection.inspection_id} has status {inspection.status}; a sample order "
                        "requires a RECORDED or CERTIFIED inspection",
                        "draft_id",
                    )
                self._current_active_placement(draft.placement_id, draft.placement_version, "draft_id")
                collected = _parse_instant(draft.collected_at, "collected_at")
                if collected > self._now():
                    raise _Refused(
                        "SAMPLE_ORDER_EXPORT_REFUSED",
                        f"collected_at {draft.collected_at} is later than current_time {self.config.current_time}",
                        "collected_at",
                    )
                inspection_local = _parse_local_date(inspection.inspection_date, "inspection_date")
                if _local_date(collected) != inspection_local:
                    raise _Refused(
                        "SAMPLE_ORDER_EXPORT_REFUSED",
                        f"collected_at {draft.collected_at} is not on the inspection local date "
                        f"{inspection_local.isoformat()}",
                        "collected_at",
                    )
                self._require_tests(list(draft.tests_requested))
                sample_order_id, next_seq = self._next_sample_order_id()
                version = 1
                supersedes = None
                counter_update = next_seq

            new_state = self.config.model_copy(deep=True)
            if counter_update is not None:
                new_state.sample_order_seq = counter_update
            row = SampleOrder(
                draft_id=None,
                draft_status=None,
                sample_order_id=sample_order_id,
                version=version,
                supersedes_version=supersedes,
                placement_id=draft.placement_id,
                placement_version=draft.placement_version,
                apiary_registration_id=draft.apiary_registration_id,
                apiary_lot_id=draft.apiary_lot_id,
                sample_type=draft.sample_type,
                collected_at=draft.collected_at,
                tests_requested=list(draft.tests_requested),
                sample_status="VOIDED" if draft.draft_status == "VOIDED" else "SUBMITTED",
                inspection_id=draft.inspection_id,
                exported_at=self.config.current_time,
            )
            new_state.sample_orders[f"{sample_order_id}#v{version}"] = row
            del new_state.sample_orders[draft_key]
            self.config = new_state
            return self._sample_order_wire(row)
        except _Refused as refusal:
            return refusal.payload

    @tool
    def list_sample_orders(
        self,
        sample_order_id: Optional[str] = None,
        placement_id: Optional[str] = None,
        current_only: bool = True,
        include_drafts: bool = False,
    ) -> dict:
        """Read exported sample order versions and optionally unsent drafts.

        Args:
            sample_order_id: Optional sample order business ID filter.
            placement_id: Optional placement business ID filter.
            current_only: When true (default) return only the highest version per sample_order_id.
            include_drafts: When true also return unsent drafts with record_type DRAFT.

        Returns:
            dict with items (exported wires with record_type SAMPLE_ORDER, inspection_id and
            exported_at; drafts carry draft_id) and total.
        """
        try:
            if sample_order_id is not None:
                self._require_str(sample_order_id, "sample_order_id")
            if placement_id is not None:
                self._require_str(placement_id, "placement_id")
            self._require_bool(current_only, "current_only")
            self._require_bool(include_drafts, "include_drafts")

            exported = [row for row in self.config.sample_orders.values() if row.draft_id is None]
            if sample_order_id is not None:
                exported = [row for row in exported if row.sample_order_id == sample_order_id]
            if placement_id is not None:
                exported = [row for row in exported if row.placement_id == placement_id]
            if current_only:
                kept = []
                for row in exported:
                    current = self._current_sample_order(row.sample_order_id or "")
                    if current is not None and current.version == row.version:
                        kept.append(row)
                exported = kept
            exported = sorted(exported, key=lambda row: (row.sample_order_id or "", row.version or 0))
            items = []
            for row in exported:
                item = {"record_type": "SAMPLE_ORDER"}
                item.update(self._sample_order_wire(row))
                item["inspection_id"] = row.inspection_id
                item["exported_at"] = row.exported_at
                items.append(item)
            if include_drafts:
                drafts = [row for row in self.config.sample_orders.values() if row.draft_id is not None]
                if sample_order_id is not None:
                    drafts = [row for row in drafts if row.sample_order_id == sample_order_id]
                if placement_id is not None:
                    drafts = [row for row in drafts if row.placement_id == placement_id]
                drafts = sorted(drafts, key=lambda row: row.draft_id or "")
                for row in drafts:
                    item = {"record_type": "DRAFT"}
                    item.update(self._sample_order_draft_view(row))
                    items.append(item)
            return {"items": items, "total": len(items)}
        except _Refused as refusal:
            return refusal.payload

    # ------------------------------------------------------------------ laboratory intake

    @tool
    def import_lab_report(
        self,
        lab_report_id: str,
        version: int,
        supersedes_version: Optional[int],
        sample_order_id: str,
        sample_order_version: int,
        apiary_registration_id: str,
        apiary_lot_id: str,
        varroa_mites_per_100_bees: Optional[float],
        nosema_spores_million: Optional[float],
        pesticide_residue_ppm: Optional[float],
        report_status: Literal["FINAL", "CORRECTED", "VOID"],
        reported_at: str,
    ) -> dict:
        """Receive Central Valley Bee Lab's flat laboratory report wire verbatim.

        Version 1 requires supersedes_version null and report_status FINAL; a later version
        must be the current highest + 1 and supersede the current highest. The cited sample
        order version must be its current SUBMITTED version, with the same registration and
        lot. reported_at must be no earlier than that sample order's collected_at and no
        later than current_time. A non-null value for a test that version did not request is
        refused; null means not requested or not performed, and residue 0.0 means tested
        non-detect. Laboratory values are stored exactly as received and never recomputed.

        Args:
            lab_report_id: Laboratory report business ID from the lab wire.
            version: Positive version starting at 1.
            supersedes_version: Immediately prior version, or null for version 1.
            sample_order_id: Sample order business ID cited by the report.
            sample_order_version: Exact current sample order version consumed by the report.
            apiary_registration_id: Registration ID copied from the sample order.
            apiary_lot_id: Apiary lot ID copied from the sample order.
            varroa_mites_per_100_bees: Decimal mites per 100 bees, or null.
            nosema_spores_million: Decimal million spores per bee, or null.
            pesticide_residue_ppm: Decimal ppm, or null; 0.0 means tested non-detect.
            report_status: FINAL, CORRECTED or VOID.
            reported_at: ISO 8601 UTC report instant.

        Returns:
            dict of the stored wire values plus received_at.
        """
        try:
            self._require_str(lab_report_id, "lab_report_id")
            self._require_int(version, "version", minimum=1)
            if supersedes_version is not None:
                self._require_int(supersedes_version, "supersedes_version", minimum=1)
            self._require_str(sample_order_id, "sample_order_id")
            self._require_int(sample_order_version, "sample_order_version", minimum=1)
            self._require_str(apiary_registration_id, "apiary_registration_id")
            self._require_str(apiary_lot_id, "apiary_lot_id")
            varroa = None
            if varroa_mites_per_100_bees is not None:
                varroa = self._require_number(varroa_mites_per_100_bees, "varroa_mites_per_100_bees", minimum=0.0)
            nosema = None
            if nosema_spores_million is not None:
                nosema = self._require_number(nosema_spores_million, "nosema_spores_million", minimum=0.0)
            residue = None
            if pesticide_residue_ppm is not None:
                residue = self._require_number(pesticide_residue_ppm, "pesticide_residue_ppm", minimum=0.0)
            if report_status not in ("FINAL", "CORRECTED", "VOID"):
                raise _Refused(
                    "INVALID_ARGUMENT",
                    f"report_status must be FINAL, CORRECTED or VOID, got {report_status!r}",
                    "report_status",
                )
            reported = _parse_instant(reported_at, "reported_at")
            if reported > self._now():
                raise _Refused(
                    "LAB_REPORT_CITATION_INVALID",
                    f"reported_at {reported_at} is later than current_time {self.config.current_time}",
                    "reported_at",
                )

            existing = self._find(self.config.lab_reports, lab_report_id=lab_report_id, version=version)
            if existing is not None:
                identical = (
                    existing.supersedes_version == supersedes_version
                    and existing.sample_order_id == sample_order_id
                    and existing.sample_order_version == sample_order_version
                    and existing.apiary_registration_id == apiary_registration_id
                    and existing.apiary_lot_id == apiary_lot_id
                    and existing.varroa_mites_per_100_bees == varroa
                    and existing.nosema_spores_million == nosema
                    and existing.pesticide_residue_ppm == residue
                    and existing.report_status == report_status
                    and existing.reported_at == reported_at
                )
                if identical:
                    raise _Refused(
                        "DUPLICATE_IMPORT",
                        f"Laboratory report {lab_report_id} version {version} has already been received with identical "
                        "values; re-send only a new version",
                        "lab_report_id",
                    )
                raise _Refused(
                    "VERSION_CONFLICT",
                    f"Laboratory report {lab_report_id} version {version} already exists with different values; "
                    "corrections must be sent as a new version superseding the current highest",
                    "version",
                )

            rows = self._lab_report_rows(lab_report_id)
            if not rows:
                if version != 1:
                    raise _Refused(
                        "VERSION_SEQUENCE_INVALID",
                        f"Laboratory report {lab_report_id} has no received version; the first import must be version 1 "
                        "with supersedes_version null",
                        "version",
                    )
                if supersedes_version is not None:
                    raise _Refused(
                        "VERSION_SEQUENCE_INVALID",
                        f"Laboratory report {lab_report_id} version 1 must have supersedes_version null, got "
                        f"{supersedes_version}",
                        "supersedes_version",
                    )
                if report_status != "FINAL":
                    raise _Refused(
                        "VERSION_SEQUENCE_INVALID",
                        f"Laboratory report {lab_report_id} version 1 must be report_status FINAL, got {report_status}",
                        "report_status",
                    )
            else:
                highest = rows[-1].version
                if version != highest + 1:
                    raise _Refused(
                        "VERSION_SEQUENCE_INVALID",
                        f"Laboratory report {lab_report_id} current version is {highest}; the next acceptable version "
                        f"is {highest + 1}, got {version}",
                        "version",
                    )
                if supersedes_version != highest:
                    raise _Refused(
                        "VERSION_SEQUENCE_INVALID",
                        f"Laboratory report {lab_report_id} version {version} must have supersedes_version {highest}, "
                        f"got {supersedes_version!r}",
                        "supersedes_version",
                    )

            order = self._current_sample_order(sample_order_id)
            if order is None or order.version != sample_order_version:
                current_version = order.version if order is not None else "none"
                raise _Refused(
                    "LAB_REPORT_CITATION_INVALID",
                    f"Sample order {sample_order_id} current exported version is {current_version}; the report must cite "
                    f"that exact version, got {sample_order_version}",
                    "sample_order_version",
                )
            if order.sample_status != "SUBMITTED":
                raise _Refused(
                    "LAB_REPORT_CITATION_INVALID",
                    f"Sample order {sample_order_id} version {sample_order_version} is {order.sample_status}; a VOIDED "
                    "sample order cannot be reported",
                    "sample_order_version",
                )
            if apiary_registration_id != order.apiary_registration_id:
                raise _Refused(
                    "LAB_REPORT_CITATION_INVALID",
                    f"apiary_registration_id {apiary_registration_id!r} does not match sample order {sample_order_id} "
                    f"version {sample_order_version} value {order.apiary_registration_id!r}",
                    "apiary_registration_id",
                )
            if apiary_lot_id != order.apiary_lot_id:
                raise _Refused(
                    "LAB_REPORT_CITATION_INVALID",
                    f"apiary_lot_id {apiary_lot_id!r} does not match sample order {sample_order_id} version "
                    f"{sample_order_version} value {order.apiary_lot_id!r}",
                    "apiary_lot_id",
                )
            collected = _parse_instant(order.collected_at, "collected_at")
            if reported < collected:
                raise _Refused(
                    "LAB_REPORT_CITATION_INVALID",
                    f"reported_at {reported_at} is earlier than the sample order collection instant "
                    f"{order.collected_at}",
                    "reported_at",
                )
            requested = set(order.tests_requested)
            not_requested = []
            if varroa is not None and "VARROA" not in requested:
                not_requested.append("varroa_mites_per_100_bees (VARROA not requested)")
            if nosema is not None and "NOSEMA" not in requested:
                not_requested.append("nosema_spores_million (NOSEMA not requested)")
            if residue is not None and "PESTICIDE_RESIDUE" not in requested:
                not_requested.append("pesticide_residue_ppm (PESTICIDE_RESIDUE not requested)")
            if not_requested:
                raise _Refused(
                    "LAB_REPORT_CITATION_INVALID",
                    "Sample order {} version {} requested {}; these values must be null: {}".format(
                        sample_order_id,
                        sample_order_version,
                        ", ".join(order.tests_requested),
                        ", ".join(not_requested),
                    ),
                    not_requested[0].split(" ")[0],
                )

            row = LabReport(
                lab_report_id=lab_report_id,
                version=version,
                supersedes_version=supersedes_version,
                sample_order_id=sample_order_id,
                sample_order_version=sample_order_version,
                apiary_registration_id=apiary_registration_id,
                apiary_lot_id=apiary_lot_id,
                varroa_mites_per_100_bees=varroa,
                nosema_spores_million=nosema,
                pesticide_residue_ppm=residue,
                report_status=report_status,
                reported_at=reported_at,
                received_at=self.config.current_time,
            )
            new_state = self.config.model_copy(deep=True)
            new_state.lab_reports[f"{lab_report_id}#v{version}"] = row
            self.config = new_state
            return self._lab_report_view(row)
        except _Refused as refusal:
            return refusal.payload

    @tool
    def list_lab_reports(
        self,
        lab_report_id: Optional[str] = None,
        sample_order_id: Optional[str] = None,
        current_only: bool = True,
    ) -> dict:
        """Read imported laboratory report versions with their receipt metadata.

        Args:
            lab_report_id: Optional laboratory report business ID filter.
            sample_order_id: Optional sample order business ID filter.
            current_only: When true (default) return only the highest version per lab_report_id.

        Returns:
            dict with items (every laboratory wire value plus received_at) and total.
        """
        try:
            if lab_report_id is not None:
                self._require_str(lab_report_id, "lab_report_id")
            if sample_order_id is not None:
                self._require_str(sample_order_id, "sample_order_id")
            self._require_bool(current_only, "current_only")
            rows = list(self.config.lab_reports.values())
            if lab_report_id is not None:
                rows = [row for row in rows if row.lab_report_id == lab_report_id]
            if sample_order_id is not None:
                rows = [row for row in rows if row.sample_order_id == sample_order_id]
            if current_only:
                kept = []
                for row in rows:
                    current = self._current_lab_report(row.lab_report_id)
                    if current is not None and current.version == row.version:
                        kept.append(row)
                rows = kept
            rows = sorted(rows, key=lambda row: (row.lab_report_id, row.version))
            items = [self._lab_report_view(row) for row in rows]
            return {"items": items, "total": len(items)}
        except _Refused as refusal:
            return refusal.payload

    # ------------------------------------------------------------------ certification

    @tool
    def save_certificate_draft(
        self,
        inspection_id: str,
        valid_until: str,
        draft_id: Optional[str] = None,
        certificate_id: Optional[str] = None,
        lab_report_id: Optional[str] = None,
    ) -> dict:
        """Stage a new inspection certificate draft or a correction draft under the same ID.

        Findings and status are derived from the recorded inspection plus the current
        eligible laboratory report: an eligible report is the current FINAL or CORRECTED
        version whose sample_order_version is the current SUBMITTED sample order version for
        the same placement and placement version. Omit lab_report_id to auto-select the sole
        eligible report; none yields null and several without an explicit ID is refused.
        A correction version requires the current certificate not be VOIDED and the same
        inspection, and may keep citing the historical placement version that certificate
        consumed; the consumed placement version must still be the current ACTIVE one only
        for a first issue with no VOIDED predecessor. valid_until must be between
        inspection_date and 30 days after it.

        Args:
            inspection_id: Recorded or certified inspection supplying strength and placement identity.
            valid_until: Local validity end date (YYYY-MM-DD); inspection_date through +30 days.
            draft_id: Optional unsent certificate draft ID to update.
            certificate_id: Optional existing certificate business ID to correct.
            lab_report_id: Optional eligible laboratory report business ID to cite.

        Returns:
            dict of the staged draft with draft_id, record_state DRAFT, proposed version,
            derived pest_findings, certificate_status, next_action, valid_until and issued_at null.
        """
        try:
            self._require_str(inspection_id, "inspection_id")
            end_date = _parse_local_date(valid_until, "valid_until")

            existing_draft = None
            draft_key = None
            if draft_id is not None:
                self._require_str(draft_id, "draft_id")
                existing_draft = self._find(self.config.inspection_certificates, draft_id=draft_id)
                if existing_draft is None:
                    raise _Refused(
                        "CERTIFICATE_DRAFT_INVALID",
                        f"No unsent certificate draft with draft_id {draft_id}",
                        "draft_id",
                    )
                if existing_draft.certificate_status == "VOIDED":
                    raise _Refused(
                        "CERTIFICATE_DRAFT_INVALID",
                        f"Certificate draft {draft_id} is a VOIDED retirement draft; discard it rather than editing it",
                        "draft_id",
                    )
                draft_key = self._key_of(self.config.inspection_certificates, existing_draft)

            inspection = self.config.inspections.get(inspection_id)
            if inspection is None:
                raise _Refused(
                    "CERTIFICATE_DRAFT_INVALID",
                    f"No inspection with inspection_id {inspection_id}",
                    "inspection_id",
                )
            if inspection.status not in ("RECORDED", "CERTIFIED"):
                raise _Refused(
                    "CERTIFICATE_DRAFT_INVALID",
                    f"Inspection {inspection_id} has status {inspection.status}; a certificate requires a RECORDED or "
                    "CERTIFIED inspection",
                    "inspection_id",
                )
            if inspection.colony_strength_avg is None:
                raise _Refused(
                    "CERTIFICATE_DRAFT_INVALID",
                    f"Inspection {inspection_id} has no recorded colony_strength_avg",
                    "inspection_id",
                )
            is_correction = certificate_id is not None or (
                existing_draft is not None and existing_draft.certificate_id is not None
            )
            if not is_correction and not self._evidence_retired_for_inspection(inspection_id):
                self._current_active_placement(inspection.placement_id, inspection.placement_version, "inspection_id")

            target_certificate_id = existing_draft.certificate_id if existing_draft is not None else None
            if certificate_id is not None:
                self._require_str(certificate_id, "certificate_id")
                if existing_draft is not None and existing_draft.certificate_id != certificate_id:
                    raise _Refused(
                        "CERTIFICATE_DRAFT_INVALID",
                        f"Draft {draft_id} is staged for certificate_id {existing_draft.certificate_id!r}; it cannot be "
                        f"reassigned to {certificate_id!r}",
                        "certificate_id",
                    )
                target_certificate_id = certificate_id

            exclude_draft = existing_draft.draft_id if existing_draft is not None else None
            if target_certificate_id is not None:
                current_cert = self._current_certificate(target_certificate_id)
                if current_cert is None:
                    raise _Refused(
                        "CERTIFICATE_NOT_FOUND",
                        f"No issued certificate with certificate_id {target_certificate_id}",
                        "certificate_id",
                    )
                if current_cert.certificate_status == "VOIDED":
                    raise _Refused(
                        "CERTIFICATE_NOT_CORRECTABLE",
                        f"Certificate {target_certificate_id} version {current_cert.version} is VOIDED and terminal; "
                        "issue a new certificate_id instead",
                        "certificate_id",
                    )
                if current_cert.inspection_id != inspection_id:
                    raise _Refused(
                        "CERTIFICATE_DRAFT_INVALID",
                        f"Certificate {target_certificate_id} cites inspection {current_cert.inspection_id}; a correction "
                        "version must cite the same inspection (a wrong placement or inspection date requires "
                        "prepare_certificate_void and a new certificate_id)",
                        "inspection_id",
                    )
                for other in self.config.inspection_certificates.values():
                    if (
                        other.draft_id is not None
                        and other.certificate_id == target_certificate_id
                        and other.draft_id != exclude_draft
                    ):
                        raise _Refused(
                            "CERTIFICATE_DRAFT_INVALID",
                            f"Certificate {target_certificate_id} already has pending draft {other.draft_id}; export or "
                            "discard it first",
                            "certificate_id",
                        )
                version = current_cert.version + 1
                supersedes = current_cert.version
            else:
                version = 1
                supersedes = None
                blocker = self._live_citation_blocker(inspection_id, exclude_draft_id=exclude_draft)
                if blocker is not None:
                    raise _Refused(
                        "CERTIFICATE_DRAFT_INVALID",
                        f"Inspection {inspection_id} is already cited by live certificate record {blocker}; a further "
                        "certificate for it must be a correction version of that certificate_id, or that certificate "
                        "must first be voided",
                        "inspection_id",
                    )

            eligible = self._eligible_lab_reports(inspection.placement_id, inspection.placement_version)
            eligible_ids = [row.lab_report_id for row in eligible]
            if lab_report_id is not None:
                self._require_str(lab_report_id, "lab_report_id")
                if lab_report_id not in eligible_ids:
                    raise _Refused(
                        "CERTIFICATE_DRAFT_INVALID",
                        f"Laboratory report {lab_report_id} is not a current eligible report for placement "
                        f"{inspection.placement_id} version {inspection.placement_version}; eligible reports: "
                        f"{', '.join(eligible_ids) or 'none'}",
                        "lab_report_id",
                    )
                chosen_report = self._current_lab_report(lab_report_id)
            else:
                if len(eligible_ids) > 1:
                    raise _Refused(
                        "CERTIFICATE_DRAFT_INVALID",
                        "Several current eligible laboratory reports exist for this placement version ("
                        + ", ".join(eligible_ids)
                        + "); supply lab_report_id to choose one",
                        "lab_report_id",
                    )
                chosen_report = eligible[0] if eligible_ids else None
            chosen_id = chosen_report.lab_report_id if chosen_report is not None else None

            findings, status, next_action = self._derive_certificate_values(inspection, chosen_report)
            inspection_local = _parse_local_date(inspection.inspection_date, "inspection_date")
            if end_date < inspection_local:
                raise _Refused(
                    "CERTIFICATE_DRAFT_INVALID",
                    f"valid_until {end_date.isoformat()} is before the inspection date {inspection_local.isoformat()}; "
                    f"choose {inspection_local.isoformat()} or later",
                    "valid_until",
                )
            latest = inspection_local + timedelta(days=CERTIFICATE_VALIDITY_MAX_DAYS)
            if end_date > latest:
                raise _Refused(
                    "CERTIFICATE_DRAFT_INVALID",
                    f"valid_until {end_date.isoformat()} is more than {CERTIFICATE_VALIDITY_MAX_DAYS} days after the "
                    f"inspection date {inspection_local.isoformat()}; choose a date on or before {latest.isoformat()}",
                    "valid_until",
                )

            new_state = self.config.model_copy(deep=True)
            if existing_draft is None:
                new_draft_id, next_seq = self._next_certificate_draft_id()
                draft_key = new_draft_id
                new_state.certificate_draft_seq = next_seq
            else:
                new_draft_id = existing_draft.draft_id
            row = InspectionCertificate(
                draft_id=new_draft_id,
                record_state="DRAFT",
                certificate_id=target_certificate_id,
                version=version,
                supersedes_version=supersedes,
                placement_id=inspection.placement_id,
                placement_version=inspection.placement_version,
                order_id=inspection.order_id,
                order_version=inspection.order_version,
                apiary_registration_id=inspection.apiary_registration_id,
                apiary_lot_id=inspection.apiary_lot_id,
                inspection_id=inspection.inspection_id,
                inspection_date=inspection.inspection_date,
                colony_strength_avg=float(inspection.colony_strength_avg),
                pest_findings=findings,
                certificate_status=status,
                valid_until=end_date.isoformat(),
                next_action=next_action,
                lab_report_id=chosen_id,
                issued_at=None,
            )
            new_state.inspection_certificates[draft_key] = row
            self.config = new_state
            return self._certificate_draft_view(row)
        except _Refused as refusal:
            return refusal.payload

    @tool
    def discard_certificate_draft(self, draft_id: str) -> dict:
        """Remove an unsent certificate draft with no wire and no business-ID consumption.

        Args:
            draft_id: Unsent certificate draft ID.

        Returns:
            dict with draft_id and discarded true.
        """
        try:
            self._require_str(draft_id, "draft_id")
            draft = self._find(self.config.inspection_certificates, draft_id=draft_id)
            if draft is None:
                raise _Refused(
                    "DRAFT_NOT_DISCARDABLE",
                    f"No unsent certificate draft with draft_id {draft_id}; issued versions cannot be discarded",
                    "draft_id",
                )
            key = self._key_of(self.config.inspection_certificates, draft)
            new_state = self.config.model_copy(deep=True)
            del new_state.inspection_certificates[key]
            self.config = new_state
            return {"draft_id": draft_id, "discarded": True}
        except _Refused as refusal:
            return refusal.payload

    @tool
    def prepare_certificate_void(self, certificate_id: str) -> dict:
        """Stage a VOIDED next certificate version for a wrong placement or inspection date.

        Preserves the prior wire values, sets certificate_status VOIDED, proposes the next
        version superseding the current highest, and leaves issued_at null. Publish it with
        export_inspection_certificate; an exported VOIDED version is terminal for that
        certificate_id, so the replacement needs a new certificate_id.

        Args:
            certificate_id: Issued certificate business ID to retire.

        Returns:
            dict of the staged void draft with draft_id, record_state DRAFT, proposed version,
            supersedes_version, preserved values and certificate_status VOIDED.
        """
        try:
            self._require_str(certificate_id, "certificate_id")
            current = self._current_certificate(certificate_id)
            if current is None:
                raise _Refused(
                    "CERTIFICATE_NOT_VOIDABLE",
                    f"No issued certificate with certificate_id {certificate_id}",
                    "certificate_id",
                )
            if current.certificate_status == "VOIDED":
                raise _Refused(
                    "CERTIFICATE_NOT_VOIDABLE",
                    f"Certificate {certificate_id} is already VOIDED at version {current.version} and is terminal; issue "
                    "a new certificate_id instead",
                    "certificate_id",
                )
            for row in self.config.inspection_certificates.values():
                if row.draft_id is not None and row.certificate_id == certificate_id:
                    raise _Refused(
                        "CERTIFICATE_NOT_VOIDABLE",
                        f"Certificate {certificate_id} already has pending draft {row.draft_id}; discard or export it "
                        "first",
                        "certificate_id",
                    )
            new_state = self.config.model_copy(deep=True)
            new_draft_id, next_seq = self._next_certificate_draft_id()
            new_state.certificate_draft_seq = next_seq
            row = InspectionCertificate(
                draft_id=new_draft_id,
                record_state="DRAFT",
                certificate_id=certificate_id,
                version=current.version + 1,
                supersedes_version=current.version,
                placement_id=current.placement_id,
                placement_version=current.placement_version,
                order_id=current.order_id,
                order_version=current.order_version,
                apiary_registration_id=current.apiary_registration_id,
                apiary_lot_id=current.apiary_lot_id,
                inspection_id=current.inspection_id,
                inspection_date=current.inspection_date,
                colony_strength_avg=current.colony_strength_avg,
                pest_findings=list(current.pest_findings),
                certificate_status="VOIDED",
                valid_until=current.valid_until,
                next_action=current.next_action,
                lab_report_id=current.lab_report_id,
                issued_at=None,
            )
            new_state.inspection_certificates[new_draft_id] = row
            self.config = new_state
            return self._certificate_draft_view(row)
        except _Refused as refusal:
            return refusal.payload

    @tool
    def export_inspection_certificate(self, draft_id: str) -> dict:
        """Publish a pending certificate draft to both recipients with identical payloads.

        A non-VOID draft is re-derived from the stored inspection and the current eligible
        laboratory report; export is refused when the cited report is no longer current
        eligible or the re-derived findings, status or next_action differ from the draft, or
        when valid_until has left the inspection_date to +30 day window. A first issue
        assigns a new certificate_id at version 1 and marks the inspection CERTIFIED; a
        correction advances the version under the same certificate_id. The consumed
        placement version must still be current ACTIVE only for a first issue with no VOIDED
        predecessor. A void draft requires supersedes_version to equal the current
        certificate version. The same wire goes to Golden Valley Apiaries and Stanislaus
        Orchard Coop.

        Args:
            draft_id: Unsent certificate draft ID to publish.

        Returns:
            dict of the exported certificate wire: certificate_id, version, supersedes_version,
            placement and order identity, colony_strength_avg, pest_findings,
            certificate_status, valid_until, next_action, lab_report_id and issued_at.
        """
        try:
            self._require_str(draft_id, "draft_id")
            draft = self._find(self.config.inspection_certificates, draft_id=draft_id)
            if draft is None:
                raise _Refused(
                    "CERTIFICATE_EXPORT_REFUSED",
                    f"No unsent certificate draft with draft_id {draft_id}; export is refused",
                    "draft_id",
                )
            draft_key = self._key_of(self.config.inspection_certificates, draft)

            if draft.certificate_status == "VOIDED":
                current = self._current_certificate(draft.certificate_id or "")
                if current is None:
                    raise _Refused(
                        "CERTIFICATE_EXPORT_REFUSED",
                        f"Certificate {draft.certificate_id} no longer exists; the void draft cannot be published",
                        "draft_id",
                    )
                if current.certificate_status == "VOIDED":
                    raise _Refused(
                        "CERTIFICATE_EXPORT_REFUSED",
                        f"Certificate {draft.certificate_id} is already VOIDED at version {current.version} and is "
                        "terminal",
                        "certificate_id",
                    )
                if current.version != draft.supersedes_version:
                    raise _Refused(
                        "CERTIFICATE_EXPORT_REFUSED",
                        f"Certificate {draft.certificate_id} current version is {current.version} but the void draft "
                        f"supersedes version {draft.supersedes_version}; prepare the void again",
                        "certificate_id",
                    )
                certificate_id = draft.certificate_id
                version = current.version + 1
                supersedes = current.version
                row = InspectionCertificate(
                    draft_id=None,
                    record_state="ISSUED",
                    certificate_id=certificate_id,
                    version=version,
                    supersedes_version=supersedes,
                    placement_id=draft.placement_id,
                    placement_version=draft.placement_version,
                    order_id=draft.order_id,
                    order_version=draft.order_version,
                    apiary_registration_id=draft.apiary_registration_id,
                    apiary_lot_id=draft.apiary_lot_id,
                    inspection_id=draft.inspection_id,
                    inspection_date=draft.inspection_date,
                    colony_strength_avg=draft.colony_strength_avg,
                    pest_findings=list(draft.pest_findings),
                    certificate_status="VOIDED",
                    valid_until=draft.valid_until,
                    next_action=draft.next_action,
                    lab_report_id=draft.lab_report_id,
                    issued_at=self.config.current_time,
                )
                new_state = self.config.model_copy(deep=True)
                new_state.inspection_certificates[f"{certificate_id}#v{version}"] = row
                inspection_row = new_state.inspections.get(draft.inspection_id)
                if inspection_row is not None and inspection_row.status == "CERTIFIED":
                    inspection_row.status = "RECORDED"
                del new_state.inspection_certificates[draft_key]
                self.config = new_state
                return self._certificate_wire(row)

            inspection = self.config.inspections.get(draft.inspection_id)
            if inspection is None:
                raise _Refused(
                    "STALE_EVIDENCE",
                    f"Draft {draft_id} cites inspection {draft.inspection_id}, which no longer exists",
                    "inspection_id",
                )
            if inspection.status not in ("RECORDED", "CERTIFIED"):
                raise _Refused(
                    "STALE_EVIDENCE",
                    f"Inspection {inspection.inspection_id} has status {inspection.status}; a certificate requires a "
                    "RECORDED or CERTIFIED inspection",
                    "inspection_id",
                )
            if draft.certificate_id is None and not self._evidence_retired_for_inspection(draft.inspection_id):
                self._current_active_placement(draft.placement_id, draft.placement_version, "placement_id")

            report = None
            if draft.lab_report_id is not None:
                eligible_ids = {
                    row.lab_report_id
                    for row in self._eligible_lab_reports(draft.placement_id, draft.placement_version)
                }
                current_report = self._current_lab_report(draft.lab_report_id)
                if current_report is None:
                    raise _Refused(
                        "STALE_EVIDENCE",
                        f"Laboratory report {draft.lab_report_id} is no longer stored; re-derive the certificate draft",
                        "lab_report_id",
                    )
                if draft.lab_report_id not in eligible_ids:
                    reason = (
                        "has current status VOID"
                        if current_report.report_status == "VOID"
                        else "is no longer the current eligible report for this placement version"
                    )
                    raise _Refused(
                        "STALE_EVIDENCE",
                        f"Laboratory report {draft.lab_report_id} {reason}; stage a correction draft citing a current "
                        "eligible report or null",
                        "lab_report_id",
                    )
                report = current_report

            findings, status, next_action = self._derive_certificate_values(inspection, report)
            if set(findings) != set(draft.pest_findings) or status != draft.certificate_status or (
                next_action != draft.next_action
            ):
                raise _Refused(
                    "STALE_EVIDENCE",
                    f"Draft {draft_id} no longer matches current evidence: stored findings "
                    f"{list(draft.pest_findings)} / {draft.certificate_status} / {draft.next_action}, derived "
                    f"{findings} / {status} / {next_action}; stage a fresh draft",
                    "lab_report_id",
                )
            if (
                draft.inspection_date != inspection.inspection_date
                or float(inspection.colony_strength_avg) != float(draft.colony_strength_avg)
                or draft.placement_id != inspection.placement_id
                or draft.placement_version != inspection.placement_version
            ):
                raise _Refused(
                    "STALE_EVIDENCE",
                    f"Draft {draft_id} no longer matches inspection {inspection.inspection_id}; stage a fresh draft",
                    "inspection_id",
                )
            inspection_local = _parse_local_date(inspection.inspection_date, "inspection_date")
            end_date = _parse_local_date(draft.valid_until, "valid_until")
            latest = inspection_local + timedelta(days=CERTIFICATE_VALIDITY_MAX_DAYS)
            if end_date < inspection_local or end_date > latest:
                raise _Refused(
                    "STALE_EVIDENCE",
                    f"valid_until {end_date.isoformat()} is outside the window {inspection_local.isoformat()} to "
                    f"{latest.isoformat()}",
                    "valid_until",
                )

            if draft.certificate_id is None:
                blocker = self._live_citation_blocker(
                    inspection.inspection_id, exclude_draft_id=draft_id
                )
                if blocker is not None:
                    raise _Refused(
                        "STALE_EVIDENCE",
                        f"Inspection {inspection.inspection_id} is already cited by live certificate record "
                        f"{blocker}; a further certificate for it must be a correction version of that "
                        "certificate_id, or that certificate must first be voided",
                        "inspection_id",
                    )
                certificate_id, next_seq = self._next_certificate_id()
                version = 1
                supersedes = None
                counter_update = next_seq
            else:
                current_cert = self._current_certificate(draft.certificate_id)
                if current_cert is None:
                    raise _Refused(
                        "CERTIFICATE_EXPORT_REFUSED",
                        f"Certificate {draft.certificate_id} no longer exists",
                        "certificate_id",
                    )
                if current_cert.certificate_status == "VOIDED":
                    raise _Refused(
                        "CERTIFICATE_EXPORT_REFUSED",
                        f"Certificate {draft.certificate_id} is VOIDED and terminal; issue a new certificate_id",
                        "certificate_id",
                    )
                if current_cert.version != draft.supersedes_version:
                    raise _Refused(
                        "CERTIFICATE_EXPORT_REFUSED",
                        f"Certificate {draft.certificate_id} current version is {current_cert.version} but the draft "
                        f"supersedes version {draft.supersedes_version}; stage the correction again",
                        "certificate_id",
                    )
                certificate_id = draft.certificate_id
                version = current_cert.version + 1
                supersedes = current_cert.version
                counter_update = None

            row = InspectionCertificate(
                draft_id=None,
                record_state="ISSUED",
                certificate_id=certificate_id,
                version=version,
                supersedes_version=supersedes,
                placement_id=inspection.placement_id,
                placement_version=inspection.placement_version,
                order_id=inspection.order_id,
                order_version=inspection.order_version,
                apiary_registration_id=inspection.apiary_registration_id,
                apiary_lot_id=inspection.apiary_lot_id,
                inspection_id=inspection.inspection_id,
                inspection_date=inspection.inspection_date,
                colony_strength_avg=float(inspection.colony_strength_avg),
                pest_findings=findings,
                certificate_status=status,
                valid_until=end_date.isoformat(),
                next_action=next_action,
                lab_report_id=draft.lab_report_id,
                issued_at=self.config.current_time,
            )
            new_state = self.config.model_copy(deep=True)
            if counter_update is not None:
                new_state.certificate_seq = counter_update
            new_state.inspection_certificates[f"{certificate_id}#v{version}"] = row
            inspection_row = new_state.inspections[inspection.inspection_id]
            if inspection_row.status == "RECORDED":
                inspection_row.status = "CERTIFIED"
            del new_state.inspection_certificates[draft_key]
            self.config = new_state
            return self._certificate_wire(row)
        except _Refused as refusal:
            return refusal.payload

    @tool
    def list_inspection_certificates(
        self,
        certificate_id: Optional[str] = None,
        current_only: bool = True,
        include_drafts: bool = False,
    ) -> dict:
        """Read issued certificate versions and optionally unsent drafts.

        Issued versions carry every certificate wire field plus inspection_id and a computed
        is_stale flag with stale_reason, which is set when the cited laboratory report is no
        longer current eligible for the placement (including a current VOID report) or the
        re-derived findings, status or next_action differ from the stored values. Lower
        versions remain readable for audit.

        Args:
            certificate_id: Optional certificate business ID filter.
            current_only: When true (default) return only the highest version per certificate_id.
            include_drafts: When true also return unsent drafts with record_type DRAFT.

        Returns:
            dict with items (record_type CERTIFICATE or DRAFT) sorted by business ID and version,
            and total.
        """
        try:
            if certificate_id is not None:
                self._require_str(certificate_id, "certificate_id")
            self._require_bool(current_only, "current_only")
            self._require_bool(include_drafts, "include_drafts")

            issued = [row for row in self.config.inspection_certificates.values() if row.record_state == "ISSUED"]
            if certificate_id is not None:
                issued = [row for row in issued if row.certificate_id == certificate_id]
            if current_only:
                kept = []
                for row in issued:
                    current = self._current_certificate(row.certificate_id or "")
                    if current is not None and current.version == row.version:
                        kept.append(row)
                issued = kept
            issued = sorted(issued, key=lambda row: (row.certificate_id or "", row.version))
            items = []
            for row in issued:
                stale, reason = self._staleness(row)
                item = {"record_type": "CERTIFICATE"}
                item.update(self._certificate_wire(row))
                item["inspection_id"] = row.inspection_id
                item["is_stale"] = stale
                item["stale_reason"] = reason
                items.append(item)
            if include_drafts:
                drafts = [
                    row for row in self.config.inspection_certificates.values() if row.draft_id is not None
                ]
                if certificate_id is not None:
                    drafts = [row for row in drafts if row.certificate_id == certificate_id]
                drafts = sorted(drafts, key=lambda row: row.draft_id or "")
                for row in drafts:
                    stale, reason = self._staleness(row)
                    item = {"record_type": "DRAFT"}
                    item.update(self._certificate_draft_view(row))
                    item["is_stale"] = stale
                    item["stale_reason"] = reason
                    items.append(item)
            return {"items": items, "total": len(items)}
        except _Refused as refusal:
            return refusal.payload

    # ------------------------------------------------------------------ reference data

    @tool
    def list_reference_data(self) -> dict:
        """Read the office reference data used by the inspection and certification workflows.

        Returns:
            dict with held registrations, the inspector roster, finding_codes (code, source,
            threshold, unit), test_codes, sample_types, strength_minimums in frames of adult
            bees and certificate_validity_max_days.
        """
        registrations = [
            {
                "apiary_registration_id": row.apiary_registration_id,
                "display_name": row.display_name,
                "county": row.county,
                "registration_year": row.registration_year,
            }
            for row in sorted(self.config.registrations.values(), key=lambda row: row.apiary_registration_id)
        ]
        inspectors = [
            {
                "inspector_id": row.inspector_id,
                "display_name": row.display_name,
                "active": row.active,
            }
            for row in sorted(self.config.inspectors.values(), key=lambda row: row.inspector_id)
        ]
        return {
            "registrations": registrations,
            "inspectors": inspectors,
            "finding_codes": [
                {
                    "code": "VARROA_ABOVE_THRESHOLD",
                    "source": "LAB_VARROA",
                    "threshold": 3.0,
                    "unit": "mites_per_100_bees",
                },
                {
                    "code": "NOSEMA_ABOVE_THRESHOLD",
                    "source": "LAB_NOSEMA",
                    "threshold": 1.0,
                    "unit": "million_spores_per_bee",
                },
                {
                    "code": "PESTICIDE_RESIDUE_DETECTED",
                    "source": "LAB_PESTICIDE",
                    "threshold": 0.0,
                    "unit": "ppm_above_zero",
                },
                {
                    "code": "AMERICAN_FOULBROOD_SUSPECTED",
                    "source": "FIELD_OBSERVATION",
                    "threshold": None,
                    "unit": None,
                },
            ],
            "test_codes": list(TEST_CODES),
            "sample_types": list(SAMPLE_TYPES),
            "strength_minimums": {
                "bloom_minimum_frames": BLOOM_MINIMUM_FRAMES,
                "serviceable_floor_frames": SERVICEABLE_FLOOR_FRAMES,
            },
            "certificate_validity_max_days": CERTIFICATE_VALIDITY_MAX_DAYS,
        }


TOOL_CLASS = StanislausApiaryOffice
