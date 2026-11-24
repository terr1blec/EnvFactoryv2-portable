"""Broad River Soils compost procurement desk (buyer BRS-01) — 2026-27 Greenville organics cycle."""

from datetime import date, datetime, time as dtime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from typing import Annotated, Dict, List, Literal, Optional, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool

BUYER_ID = "BRS-01"
DEFAULT_SPEC_ID = "BRS-SPEC-2026-02"
QUALIFIED_SUPPLIER_ID = "FAC-BCC-01"
PROGRAM_START = date(2026, 7, 1)
PROGRAM_END = date(2027, 6, 30)
MAX_VOLUME = Decimal("1000000.0")
MAX_PRICE = Decimal("1000000.00")
PARTICLE_SIZE_LIMIT = "100 percent passing 1-inch; 3/4 inch preferred"


class _Refusal(Exception):
    """Internal control-flow error carrying the native refusal envelope."""

    def __init__(self, code: str, message: str, field: Optional[str] = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field

    def envelope(self) -> dict:
        body: Dict[str, str] = {"code": self.code, "message": self.message}
        if self.field:
            body["field"] = self.field
        return {"error": body}


# --------------------------------------------------------------------------- models


class ProductSpec(BaseModel):
    """Buyer-owned BRS-SPEC-2026-02 product specification row."""

    spec_id: str = Field(description="Specification identity; the only accepted value is BRS-SPEC-2026-02.")
    display_name: str = Field(description="Human-readable name of the buyer specification.")
    effective_start: str = Field(description="First program-year calendar date, 2026-07-01, America/New_York.")
    effective_end: str = Field(description="Last program-year calendar date, 2027-06-30, America/New_York.")
    ph_min: float = Field(description="Minimum pH; not evidenced by the received quality-report wire.")
    ph_max: float = Field(description="Maximum pH; not evidenced by the received quality-report wire.")
    soluble_salts_max_ds_m: float = Field(description="Maximum soluble salts in dS/m (mmhos/cm, 1:1); not wire-evidenced.")
    organic_matter_min_pct: float = Field(description="Minimum organic matter, percent dry weight; not wire-evidenced.")
    organic_matter_max_pct: float = Field(description="Maximum organic matter, percent dry weight; not wire-evidenced.")
    maturity_index_min: float = Field(description="Minimum normalised maturity index 0.00-1.00; below this is a MATURITY finding.")
    inert_pct_max: float = Field(description="Maximum inerts, percent dry weight to one decimal; above this is FOREIGN_MATTER.")
    fecal_coliform_max_mpn_per_g: int = Field(description="Strict upper limit of 1000 MPN/g total solids dry weight.")
    salmonella_required: str = Field(description="Required salmonella state ABSENT.")
    particle_size_note: str = Field(description="Report-only particle-size expectation.")
    price_basis: str = Field(description="Commercial basis: USD per cubic yard.")
    volume_unit: str = Field(description="Commercial volume basis: cubic yard to one decimal.")
    custody_basis: str = Field(description="Product custody begins only at the FAC-BCC-01 facility gate.")
    time_zone: str = Field(description="America/New_York governs every program date and window boundary.")


class SupplierReference(BaseModel):
    """Qualified supplier row used to validate imported reports and purchase orders."""

    supplier_id: str = Field(description="Supplier identity; the qualified facility is FAC-BCC-01.")
    display_name: str = Field(description="Display name Brushy Creek Compost Facility.")
    qualified_spec_id: str = Field(description="The specification the supplier is qualified against.")
    dock_note: str = Field(description="Loading note; purchase orders carry no delivery address.")


class SpecFinding(BaseModel):
    """One parameter checked by a buyer spec-and-volume review."""

    parameter: str = Field(description="Checked specification parameter.")
    observed_value: Optional[Union[bool, int, float]] = Field(
        description="Value taken verbatim from the received report; null when the wire does not evidence the parameter."
    )
    limit: str = Field(description="Specification limit expressed as text.")
    result: Literal["PASS", "FAIL", "NOT_EVIDENCED"] = Field(description="Review result for the parameter.")
    nonconformance_code: Optional[Literal["PATHOGEN", "FOREIGN_MATTER", "MATURITY"]] = Field(
        description="Wire nonconformance code implied by a failure; null otherwise."
    )


class ReceivedBatchQualityReport(BaseModel):
    """One received verbatim batch quality report version."""

    report_key: str = Field(description="Local key, batch_id#version.")
    batch_id: str = Field(description="Supplier batch identity carried verbatim.")
    version: int = Field(ge=1, description="Received report version starting at 1.")
    supersedes_version: Optional[int] = Field(description="Null at version 1, otherwise the immediately preceding version.")
    facility_id: str = Field(description="Supplier facility identity.")
    spec_id: str = Field(description="Specification named by the supplier.")
    screened_on: str = Field(description="Screening calendar date in America/New_York, YYYY-MM-DD.")
    volume_cu_yd: float = Field(gt=0, description="Evidenced available product volume in cubic yards to one decimal.")
    maturity_index: float = Field(ge=0.0, le=1.0, description="Unitless maturity index, higher is more stable.")
    inert_pct: float = Field(ge=0.0, le=100.0, description="Inert content percentage to one decimal.")
    fecal_coliform_mpn_per_g: int = Field(ge=0, description="Fecal coliform MPN per gram total solids dry weight.")
    salmonella_present: bool = Field(description="True when salmonella is present.")
    report_result: Literal["COMPLIANT", "NONCOMPLIANT"] = Field(description="Supplier-derived result; never rewritten by the buyer.")
    nonconformance_code: Optional[Literal["PATHOGEN", "FOREIGN_MATTER", "MATURITY"]] = Field(
        description="Null when compliant, otherwise the supplier's nonconformance code."
    )
    received_at: str = Field(description="Instant this environment stored the version; taken from current_time.")


class SpecVolumeReview(BaseModel):
    """Buyer-owned review of one exact received report version."""

    review_id: str = Field(description="Local review identity.")
    batch_id: str = Field(description="Batch whose report version was reviewed.")
    quality_report_version: int = Field(description="The exact received report version this review acts on.")
    spec_id: str = Field(description="Specification used for the findings.")
    reviewed_at: str = Field(description="Instant the review was recorded.")
    findings: List[SpecFinding] = Field(description="One finding per checked parameter.")
    spec_conclusion: Literal["WITHIN_SPEC", "OUT_OF_SPEC", "EVIDENCE_CONFLICT"] = Field(
        description="Conclusion from the supplier result and the wire-visible findings."
    )
    available_volume_cu_yd: float = Field(description="The reviewed report version's volume, copied unchanged.")
    committed_volume_cu_yd: Optional[float] = Field(description="Volume the buyer is willing to commit; null when declining.")
    outcome: Literal["ORDER_AS_REPORTED", "ORDER_REDUCED", "DECLINE"] = Field(description="Review outcome.")
    supersedes_review_id: Optional[str] = Field(description="Prior current review for the same batch, if any.")
    is_current: bool = Field(description="True while no later review has superseded this review for its batch.")


class PurchaseOrderDraft(BaseModel):
    """Unsent, editable purchase-order values held only in this console."""

    draft_id: str = Field(description="Local draft identity.")
    purchase_order_id: Optional[str] = Field(description="Null for a new order, otherwise the order this draft will supersede.")
    facility_id: str = Field(description="Intended facility; export accepts only FAC-BCC-01.")
    batch_id: str = Field(description="Intended batch identity from a received quality report.")
    quality_report_version: int = Field(description="Exact received report version intended to be cited.")
    volume_cu_yd: float = Field(gt=0, description="Intended order volume in cubic yards to one decimal.")
    price_per_cu_yd_usd: float = Field(gt=0, description="Buyer rate in USD per cubic yard.")
    pickup_window_start: str = Field(description="Facility-gate pickup window start instant.")
    pickup_window_end: str = Field(description="Facility-gate pickup window end instant.")
    order_status: Literal["PLACED", "REDUCED", "CANCELLED"] = Field(description="Intended order status.")
    created_at: str = Field(description="Instant the draft was created.")
    updated_at: str = Field(description="Instant the draft was last saved.")


class PurchaseOrderVersion(BaseModel):
    """One exported purchase-order wire version."""

    order_key: str = Field(description="Local key, purchase_order_id#version.")
    purchase_order_id: str = Field(description="Business identity for one purchase order.")
    version: int = Field(ge=1, description="Exported version starting at 1.")
    supersedes_version: Optional[int] = Field(description="Null at version 1, otherwise the immediately preceding version.")
    buyer_id: str = Field(description="Buyer identity, always BRS-01.")
    facility_id: str = Field(description="Facility identity, always FAC-BCC-01.")
    batch_id: str = Field(description="The batch authorised by this order version.")
    quality_report_version: int = Field(description="The exact received report version cited.")
    volume_cu_yd: float = Field(gt=0, description="Ordered volume in cubic yards to one decimal.")
    price_per_cu_yd_usd: float = Field(gt=0, description="Buyer rate in USD per cubic yard.")
    pickup_window_start: str = Field(description="Facility-gate pickup window start instant.")
    pickup_window_end: str = Field(description="Facility-gate pickup window end instant.")
    order_status: Literal["PLACED", "REDUCED", "CANCELLED"] = Field(description="Closed order status.")
    exported_at: str = Field(description="Instant this version was exported; local audit value.")


def _default_product_specs() -> Dict[str, ProductSpec]:
    spec = ProductSpec(
        spec_id=DEFAULT_SPEC_ID,
        display_name="Broad River Soils Compost Product Specification 2026-02",
        effective_start="2026-07-01",
        effective_end="2027-06-30",
        ph_min=5.5,
        ph_max=8.5,
        soluble_salts_max_ds_m=10.0,
        organic_matter_min_pct=30.0,
        organic_matter_max_pct=65.0,
        maturity_index_min=0.7,
        inert_pct_max=1.0,
        fecal_coliform_max_mpn_per_g=1000,
        salmonella_required="ABSENT",
        particle_size_note="100 percent passing a 1-inch screen; 3/4 inch preferred; report-only",
        price_basis="USD per cubic yard",
        volume_unit="cubic yard, one decimal",
        custody_basis="product taken at FAC-BCC-01 facility gate",
        time_zone="America/New_York",
    )
    return {spec.spec_id: spec}


def _default_suppliers() -> Dict[str, SupplierReference]:
    supplier = SupplierReference(
        supplier_id=QUALIFIED_SUPPLIER_ID,
        display_name="Brushy Creek Compost Facility",
        qualified_spec_id=DEFAULT_SPEC_ID,
        dock_note="Buyer takes custody at the facility gate; purchase orders carry no delivery address.",
    )
    return {supplier.supplier_id: supplier}


class MainModel(BaseModel):
    """Complete Broad River Soils procurement state."""

    buyer_id: str = Field(default=BUYER_ID, description="Buyer identity, BRS-01.")
    current_time: str = Field(default="2026-07-20T14:00:00+00:00", description="Current instant, ISO-8601.")
    product_specs: Dict[str, ProductSpec] = Field(default_factory=_default_product_specs)
    suppliers: Dict[str, SupplierReference] = Field(default_factory=_default_suppliers)
    quality_reports: Dict[str, ReceivedBatchQualityReport] = Field(default_factory=dict)
    reviews: Dict[str, SpecVolumeReview] = Field(default_factory=dict)
    purchase_order_drafts: Dict[str, PurchaseOrderDraft] = Field(default_factory=dict)
    purchase_orders: Dict[str, PurchaseOrderVersion] = Field(default_factory=dict)
    review_seq: int = Field(default=0, description="Last issued spec-and-volume review sequence number.")
    draft_seq: int = Field(default=0, description="Last issued purchase-order draft sequence number.")
    purchase_order_seq: int = Field(default=0, description="Last issued purchase-order business ID sequence number.")


DATABASE_SCHEMA = [
    ProductSpec,
    SupplierReference,
    SpecFinding,
    ReceivedBatchQualityReport,
    SpecVolumeReview,
    PurchaseOrderDraft,
    PurchaseOrderVersion,
    MainModel,
]


# ------------------------------------------------------------------------ helpers


def _text(value, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise _Refusal("validation_error", f"{field} must be a non-empty string", field)
    return value


def _integer(value, field: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise _Refusal("validation_error", f"{field} must be an integer", field)
    return value


def _boolean(value, field: str) -> bool:
    if not isinstance(value, bool):
        raise _Refusal("validation_error", f"{field} must be true or false", field)
    return value


def _number(value, field: str) -> Decimal:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise _Refusal("validation_error", f"{field} must be a number", field)
    parsed = Decimal(str(value))
    if not parsed.is_finite():
        raise _Refusal("validation_error", f"{field} must be a finite number", field)
    return parsed


def _one_decimal(value: Decimal, field: str) -> None:
    try:
        rounded = value.quantize(Decimal("0.1"))
    except InvalidOperation:
        raise _Refusal("validation_error", f"{field} is out of the supported numeric range", field)
    if value != rounded:
        raise _Refusal("validation_error", f"{field} must be given to one decimal place", field)


def _parse_instant(value, field: str) -> datetime:
    if not isinstance(value, str):
        raise _Refusal("validation_error", f"{field} must be an ISO-8601 date-time string", field)
    text = value.strip()
    if text.endswith(("Z", "z")):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        raise _Refusal("validation_error", f"{field} must be an ISO-8601 date-time with a timezone offset", field)
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise _Refusal("validation_error", f"{field} must include a timezone offset", field)
    return parsed.astimezone(timezone.utc)


def _fmt(instant: datetime) -> str:
    utc = instant.astimezone(timezone.utc)
    if utc.microsecond:
        return utc.strftime("%Y-%m-%dT%H:%M:%S.%fZ")
    return utc.strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse_calendar_date(value, field: str) -> date:
    if not isinstance(value, str):
        raise _Refusal("validation_error", f"{field} must be a calendar date string in YYYY-MM-DD format", field)
    text = value.strip()
    if len(text) != 10:
        raise _Refusal("validation_error", f"{field} must be a calendar date in YYYY-MM-DD format", field)
    try:
        return date.fromisoformat(text)
    except ValueError:
        raise _Refusal("validation_error", f"{field} must be a calendar date in YYYY-MM-DD format", field)


def _nth_sunday(year: int, month: int, n: int) -> date:
    first = date(year, month, 1)
    offset = (6 - first.weekday()) % 7
    return first + timedelta(days=offset + 7 * (n - 1))


def _ny_date(instant: datetime) -> date:
    """America/New_York calendar date for a timezone-aware instant, without external tz data."""
    utc = instant.astimezone(timezone.utc)
    dst_start = datetime.combine(_nth_sunday(utc.year, 3, 2), dtime(7, 0), tzinfo=timezone.utc)
    dst_end = datetime.combine(_nth_sunday(utc.year, 11, 1), dtime(6, 0), tzinfo=timezone.utc)
    offset_hours = -4 if dst_start <= utc < dst_end else -5
    return (utc + timedelta(hours=offset_hours)).date()


def _report_key(batch_id: str, version: int) -> str:
    return f"{batch_id}#{version}"


def _report_wire(report: ReceivedBatchQualityReport) -> dict:
    return {
        "batch_id": report.batch_id,
        "version": report.version,
        "supersedes_version": report.supersedes_version,
        "facility_id": report.facility_id,
        "spec_id": report.spec_id,
        "screened_on": report.screened_on,
        "volume_cu_yd": report.volume_cu_yd,
        "maturity_index": report.maturity_index,
        "inert_pct": report.inert_pct,
        "fecal_coliform_mpn_per_g": report.fecal_coliform_mpn_per_g,
        "salmonella_present": report.salmonella_present,
        "report_result": report.report_result,
        "nonconformance_code": report.nonconformance_code,
    }


def _order_wire(order: PurchaseOrderVersion) -> dict:
    return {
        "purchase_order_id": order.purchase_order_id,
        "version": order.version,
        "supersedes_version": order.supersedes_version,
        "buyer_id": order.buyer_id,
        "facility_id": order.facility_id,
        "batch_id": order.batch_id,
        "quality_report_version": order.quality_report_version,
        "volume_cu_yd": order.volume_cu_yd,
        "price_per_cu_yd_usd": order.price_per_cu_yd_usd,
        "pickup_window_start": order.pickup_window_start,
        "pickup_window_end": order.pickup_window_end,
        "order_status": order.order_status,
    }


def _derive_findings(report: ReceivedBatchQualityReport, spec: ProductSpec) -> tuple:
    """Derive the eight spec findings from stored wire values; returns (findings, all_wire_pass)."""
    findings: List[SpecFinding] = []
    all_pass = True

    maturity = Decimal(str(report.maturity_index))
    maturity_min = Decimal(str(spec.maturity_index_min))
    if maturity < maturity_min:
        all_pass = False
        findings.append(SpecFinding(parameter="maturity_index", observed_value=report.maturity_index,
                                    limit=f">={maturity_min:.2f}", result="FAIL", nonconformance_code="MATURITY"))
    else:
        findings.append(SpecFinding(parameter="maturity_index", observed_value=report.maturity_index,
                                    limit=f">={maturity_min:.2f}", result="PASS", nonconformance_code=None))

    inert = Decimal(str(report.inert_pct))
    inert_max = Decimal(str(spec.inert_pct_max))
    if inert > inert_max:
        all_pass = False
        findings.append(SpecFinding(parameter="inert_pct", observed_value=report.inert_pct,
                                    limit=f"<={inert_max:.1f}", result="FAIL", nonconformance_code="FOREIGN_MATTER"))
    else:
        findings.append(SpecFinding(parameter="inert_pct", observed_value=report.inert_pct,
                                    limit=f"<={inert_max:.1f}", result="PASS", nonconformance_code=None))

    coliform_max = int(spec.fecal_coliform_max_mpn_per_g)
    if report.fecal_coliform_mpn_per_g >= coliform_max:
        all_pass = False
        findings.append(SpecFinding(parameter="fecal_coliform_mpn_per_g",
                                    observed_value=report.fecal_coliform_mpn_per_g,
                                    limit=f"<{coliform_max}", result="FAIL", nonconformance_code="PATHOGEN"))
    else:
        findings.append(SpecFinding(parameter="fecal_coliform_mpn_per_g",
                                    observed_value=report.fecal_coliform_mpn_per_g,
                                    limit=f"<{coliform_max}", result="PASS", nonconformance_code=None))

    if report.salmonella_present:
        all_pass = False
        findings.append(SpecFinding(parameter="salmonella_present", observed_value=True,
                                    limit="false", result="FAIL", nonconformance_code="PATHOGEN"))
    else:
        findings.append(SpecFinding(parameter="salmonella_present", observed_value=False,
                                    limit="false", result="PASS", nonconformance_code=None))

    ph_min = spec.ph_min if spec.ph_min != int(spec.ph_min) else int(spec.ph_min)
    ph_max = spec.ph_max if spec.ph_max != int(spec.ph_max) else int(spec.ph_max)
    findings.append(SpecFinding(parameter="ph", observed_value=None,
                                limit=f"{ph_min}-{ph_max}", result="NOT_EVIDENCED", nonconformance_code=None))
    findings.append(SpecFinding(parameter="soluble_salts_ds_m", observed_value=None,
                                limit=f"<={Decimal(str(spec.soluble_salts_max_ds_m)):.1f}", result="NOT_EVIDENCED",
                                nonconformance_code=None))
    om_min = spec.organic_matter_min_pct
    om_max = spec.organic_matter_max_pct
    findings.append(SpecFinding(parameter="organic_matter_pct", observed_value=None,
                                limit=f"{om_min:g}-{om_max:g}", result="NOT_EVIDENCED", nonconformance_code=None))
    findings.append(SpecFinding(parameter="particle_size", observed_value=None,
                                limit=PARTICLE_SIZE_LIMIT, result="NOT_EVIDENCED", nonconformance_code=None))
    return findings, all_pass


# ------------------------------------------------------------- authoring policy


AUTHORING_POLICY = {
    "seed": ["/product_specs", "/suppliers"],
    "advance": ["/quality_reports", "/purchase_orders"],
    "protected": [
        "/buyer_id",
        "/product_specs/*/spec_id",
        "/suppliers/*/supplier_id",
        "/quality_reports/*/batch_id",
        "/quality_reports/*/version",
        "/quality_reports/*/supersedes_version",
        "/quality_reports/*/facility_id",
        "/quality_reports/*/screened_on",
        "/purchase_orders/*/purchase_order_id",
        "/purchase_orders/*/version",
        "/purchase_orders/*/supersedes_version",
    ],
    "collections": {
        "/product_specs": {"key": "spec_id"},
        "/suppliers": {"key": "supplier_id"},
        "/quality_reports": {"key": "report_key"},
        "/reviews": {"key": "review_id", "counter": "/review_seq", "counter_prefix": "SVR-2026-", "counter_offset": 0},
        "/purchase_order_drafts": {"key": "draft_id", "counter": "/draft_seq", "counter_prefix": "POD-2026-", "counter_offset": 0},
        "/purchase_orders": {"key": "order_key"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for authored state: links, batch identity, committed history."""
    specs = set((after.get("product_specs") or {}).keys())
    suppliers = set((after.get("suppliers") or {}).keys())
    reports = after.get("quality_reports") or {}
    orders = after.get("purchase_orders") or {}
    reviews = after.get("reviews") or {}

    for key, row in reports.items():
        batch = row.get("batch_id")
        version = row.get("version")
        if key != _report_key(batch, version):
            raise ValueError(f"quality report {key}: report_key must be '{batch}#{version}'")
        if not isinstance(version, int) or isinstance(version, bool) or version < 1:
            raise ValueError(f"quality report {key}: version must be an integer of at least 1, got {version!r}")
        supersedes = row.get("supersedes_version")
        if version == 1:
            if supersedes is not None:
                raise ValueError(f"quality report {key}: supersedes_version must be null at version 1, got {supersedes!r}")
        else:
            if supersedes != version - 1:
                raise ValueError(f"quality report {key}: supersedes_version must be {version - 1}, got {supersedes!r}")
            if _report_key(batch, version - 1) not in reports:
                raise ValueError(f"quality report {key}: superseded version {version - 1} of batch {batch} is missing")
        if row.get("facility_id") not in suppliers:
            raise ValueError(
                f"quality report {key}: facility_id {row.get('facility_id')!r} is not a qualified supplier; accepted: {sorted(suppliers)}"
            )
        if row.get("spec_id") not in specs:
            raise ValueError(
                f"quality report {key}: spec_id {row.get('spec_id')!r} is unknown; accepted: {sorted(specs)}"
            )
        result = row.get("report_result")
        code = row.get("nonconformance_code")
        if result == "COMPLIANT" and code is not None:
            raise ValueError(f"quality report {key}: nonconformance_code must be null when COMPLIANT, got {code!r}")
        if result == "NONCOMPLIANT" and code not in ("PATHOGEN", "FOREIGN_MATTER", "MATURITY"):
            raise ValueError(
                f"quality report {key}: nonconformance_code must be PATHOGEN, FOREIGN_MATTER or MATURITY when NONCOMPLIANT, got {code!r}"
            )
        for other_key, other in reports.items():
            if other_key == key or other.get("batch_id") != batch:
                continue
            if other.get("facility_id") != row.get("facility_id"):
                raise ValueError(
                    f"quality report {key}: facility_id {row.get('facility_id')!r} conflicts with {other_key} "
                    f"({other.get('facility_id')!r}); a batch keeps one facility"
                )
            if other.get("screened_on") != row.get("screened_on"):
                raise ValueError(
                    f"quality report {key}: screened_on {row.get('screened_on')!r} must stay {other.get('screened_on')!r} "
                    f"as recorded on {other_key}"
                )

    for key, row in orders.items():
        order_id = row.get("purchase_order_id")
        version = row.get("version")
        if key != f"{order_id}#{version}":
            raise ValueError(f"purchase order {key}: order_key must be '{order_id}#{version}'")
        if not isinstance(version, int) or isinstance(version, bool) or version < 1:
            raise ValueError(f"purchase order {key}: version must be an integer of at least 1, got {version!r}")
        supersedes = row.get("supersedes_version")
        if version == 1:
            if supersedes is not None:
                raise ValueError(f"purchase order {key}: supersedes_version must be null at version 1, got {supersedes!r}")
        else:
            if supersedes != version - 1:
                raise ValueError(f"purchase order {key}: supersedes_version must be {version - 1}, got {supersedes!r}")
            if f"{order_id}#{version - 1}" not in orders:
                raise ValueError(f"purchase order {key}: superseded version {version - 1} is missing")
        if row.get("buyer_id") != after.get("buyer_id"):
            raise ValueError(
                f"purchase order {key}: buyer_id must be {after.get('buyer_id')!r}, got {row.get('buyer_id')!r}"
            )
        if row.get("facility_id") not in suppliers:
            raise ValueError(
                f"purchase order {key}: facility_id {row.get('facility_id')!r} is not a qualified supplier; accepted: {sorted(suppliers)}"
            )

    for key, row in reviews.items():
        if row.get("review_id") != key:
            raise ValueError(f"reviews/{key}: review_id must be '{key}'")
        batch = row.get("batch_id")
        version = row.get("quality_report_version")
        if _report_key(batch, version) not in reports:
            raise ValueError(
                f"reviews/{key}: reviewed quality report version {version} of batch {batch} is not on file"
            )

    for collection in ("quality_reports", "purchase_orders"):
        previous = before.get(collection) or {}
        current = after.get(collection) or {}
        for key, row in previous.items():
            if key not in current:
                raise ValueError(f"{collection}/{key}: a committed record cannot be removed")
            if dict(current[key]) != dict(row):
                raise ValueError(f"{collection}/{key}: a committed record cannot be modified after it is stored")


# ------------------------------------------------------------------ environment


class BroadRiverSoils:
    """Compost procurement desk for Broad River Soils, buyer BRS-01."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # -- internal helpers ---------------------------------------------------

    def _now(self) -> datetime:
        try:
            return _parse_instant(self.config.current_time, "current_time")
        except _Refusal:
            return datetime(2026, 7, 20, 14, 0, tzinfo=timezone.utc)

    def _stamp(self) -> str:
        return _fmt(self._now())

    def _current_report(self, batch_id: str) -> Optional[ReceivedBatchQualityReport]:
        rows = [r for r in self.config.quality_reports.values() if r.batch_id == batch_id]
        if not rows:
            return None
        return max(rows, key=lambda r: r.version)

    def _current_review(self, batch_id: str) -> Optional[SpecVolumeReview]:
        rows = [r for r in self.config.reviews.values() if r.batch_id == batch_id and r.is_current]
        if not rows:
            return None
        return max(rows, key=lambda r: r.review_id)

    def _current_orders(self) -> List[PurchaseOrderVersion]:
        latest: Dict[str, PurchaseOrderVersion] = {}
        for row in self.config.purchase_orders.values():
            best = latest.get(row.purchase_order_id)
            if best is None or row.version > best.version:
                latest[row.purchase_order_id] = row
        return [latest[key] for key in sorted(latest)]

    def _next_review_id(self) -> tuple:
        seq = self.config.review_seq
        while True:
            seq += 1
            candidate = f"SVR-2026-{seq:04d}"
            if candidate not in self.config.reviews:
                return candidate, seq

    def _next_draft_id(self) -> tuple:
        seq = self.config.draft_seq
        while True:
            seq += 1
            candidate = f"POD-2026-{seq:04d}"
            if candidate not in self.config.purchase_order_drafts:
                return candidate, seq

    def _next_order_id(self) -> tuple:
        taken = {row.purchase_order_id for row in self.config.purchase_orders.values()}
        seq = self.config.purchase_order_seq
        while True:
            seq += 1
            candidate = f"PO-2026-{seq:04d}"
            if candidate not in taken:
                return candidate, seq

    # -- tools --------------------------------------------------------------

    @tool
    def get_procurement_references(self) -> dict:
        """Read the buyer's product specification limits and qualified supplier rows.

        Returns the spec ids, parameter limits and units used by every spec-and-volume review, plus the
        supplier rows accepted by imports and purchase orders. No state is written.

        Returns:
            An object with buyer_id, the product_spec (limits and units) and the qualified suppliers list.
        """
        spec_ids = sorted(self.config.product_specs)
        product_spec = self.config.product_specs[spec_ids[0]].model_dump() if spec_ids else None
        suppliers = [self.config.suppliers[key].model_dump() for key in sorted(self.config.suppliers)]
        return {"buyer_id": self.config.buyer_id, "product_spec": product_spec, "suppliers": suppliers}

    @tool
    def import_batch_quality_report(
        self,
        batch_id: str,
        version: int,
        supersedes_version: Optional[int],
        facility_id: str,
        spec_id: str,
        screened_on: Annotated[str, Field(json_schema_extra={"format": "date"})],
        volume_cu_yd: float,
        maturity_index: float,
        inert_pct: float,
        fecal_coliform_mpn_per_g: int,
        salmonella_present: bool,
        report_result: Literal["COMPLIANT", "NONCOMPLIANT"],
        nonconformance_code: Optional[Literal["PATHOGEN", "FOREIGN_MATTER", "MATURITY"]],
    ) -> dict:
        """Import one verbatim Brushy Creek batch quality report version over the declared quality-report edge.

        Every received version is retained verbatim and the highest version per batch becomes current. A
        correction must supersede the immediately preceding version and keep the batch's facility and
        screening date. A duplicate, a same-version mismatch, an unknown facility or spec, or a screening
        date after the current America/New_York date is refused without writing.

        Args:
            batch_id: Supplier batch identity; with version it identifies one received report version.
            version: Report version starting at 1, increasing by one per correction.
            supersedes_version: Null at version 1; otherwise the immediately preceding version of this batch_id.
            facility_id: Supplier facility; only the qualified supplier FAC-BCC-01 is accepted.
            spec_id: Specification named by the supplier; only BRS-SPEC-2026-02 is accepted.
            screened_on: Screening calendar date in America/New_York as YYYY-MM-DD; a correction keeps the original date.
            volume_cu_yd: Evidenced available volume in cubic yards to one decimal; greater than 0 and at most 1000000.0.
            maturity_index: Unitless maturity index from 0.00 to 1.00; higher is more stable.
            inert_pct: Inert content from 0.0 to 100.0 to one decimal.
            fecal_coliform_mpn_per_g: Fecal coliform MPN per gram total solids dry weight, zero or greater.
            salmonella_present: True when salmonella is present.
            report_result: Supplier-derived closed value COMPLIANT or NONCOMPLIANT.
            nonconformance_code: Null when COMPLIANT, otherwise PATHOGEN, FOREIGN_MATTER or MATURITY.

        Returns:
            The stored wire values with received_at and is_current, or an error envelope with no write.
        """
        try:
            _text(batch_id, "batch_id")
            parsed_version = _integer(version, "version")
            if parsed_version < 1:
                raise _Refusal("validation_error", "version must be at least 1", "version")
            if supersedes_version is None:
                supersedes = None
            else:
                supersedes = _integer(supersedes_version, "supersedes_version")
                if supersedes < 1:
                    raise _Refusal("validation_error", "supersedes_version must be at least 1 or null", "supersedes_version")
            _text(facility_id, "facility_id")
            supplier = self.config.suppliers.get(facility_id)
            if supplier is None:
                accepted = ", ".join(sorted(self.config.suppliers))
                raise _Refusal("validation_error", f"facility_id {facility_id} is not a qualified supplier; accepted value is {accepted}", "facility_id")
            _text(spec_id, "spec_id")
            if spec_id not in self.config.product_specs:
                accepted = ", ".join(sorted(self.config.product_specs))
                raise _Refusal("validation_error", f"spec_id {spec_id} is unknown; accepted value is {accepted}", "spec_id")
            screened = _parse_calendar_date(screened_on, "screened_on")
            if screened > _ny_date(self._now()):
                raise _Refusal("validation_error", "screened_on cannot be later than the current America/New_York date", "screened_on")
            volume = _number(volume_cu_yd, "volume_cu_yd")
            if volume <= 0:
                raise _Refusal("validation_error", "volume_cu_yd must be greater than zero", "volume_cu_yd")
            if volume > MAX_VOLUME:
                raise _Refusal("validation_error", "volume_cu_yd must not exceed 1000000.0", "volume_cu_yd")
            _one_decimal(volume, "volume_cu_yd")
            maturity = _number(maturity_index, "maturity_index")
            if maturity < 0 or maturity > 1:
                raise _Refusal("validation_error", "maturity_index must be between 0.00 and 1.00", "maturity_index")
            inert = _number(inert_pct, "inert_pct")
            if inert < 0 or inert > 100:
                raise _Refusal("validation_error", "inert_pct must be between 0.0 and 100.0", "inert_pct")
            _one_decimal(inert, "inert_pct")
            coliform = _integer(fecal_coliform_mpn_per_g, "fecal_coliform_mpn_per_g")
            if coliform < 0:
                raise _Refusal("validation_error", "fecal_coliform_mpn_per_g must be zero or greater", "fecal_coliform_mpn_per_g")
            _boolean(salmonella_present, "salmonella_present")
            if report_result not in ("COMPLIANT", "NONCOMPLIANT"):
                raise _Refusal("validation_error", "report_result must be COMPLIANT or NONCOMPLIANT", "report_result")
            if nonconformance_code is not None and nonconformance_code not in ("PATHOGEN", "FOREIGN_MATTER", "MATURITY"):
                raise _Refusal("validation_error", "nonconformance_code must be PATHOGEN, FOREIGN_MATTER, MATURITY or null", "nonconformance_code")
            if report_result == "COMPLIANT" and nonconformance_code is not None:
                raise _Refusal("validation_error", "nonconformance_code must be null when report_result is COMPLIANT", "nonconformance_code")
            if report_result == "NONCOMPLIANT" and nonconformance_code is None:
                raise _Refusal("validation_error", "nonconformance_code is required when report_result is NONCOMPLIANT", "nonconformance_code")

            incoming = {
                "batch_id": batch_id,
                "version": parsed_version,
                "supersedes_version": supersedes,
                "facility_id": facility_id,
                "spec_id": spec_id,
                "screened_on": screened.isoformat(),
                "volume_cu_yd": float(volume),
                "maturity_index": float(maturity),
                "inert_pct": float(inert),
                "fecal_coliform_mpn_per_g": coliform,
                "salmonella_present": salmonella_present,
                "report_result": report_result,
                "nonconformance_code": nonconformance_code,
            }

            key = _report_key(batch_id, parsed_version)
            existing = self.config.quality_reports.get(key)
            if existing is not None:
                if _report_wire(existing) == incoming:
                    raise _Refusal("validation_error", "batch quality report version already exists for this batch", "version")
                raise _Refusal(
                    "validation_error",
                    f"batch quality report version {parsed_version} for batch {batch_id} was already received with different values; received versions are immutable",
                    "version",
                )

            batch_rows = sorted(
                [r for r in self.config.quality_reports.values() if r.batch_id == batch_id], key=lambda r: r.version
            )
            if parsed_version == 1:
                if supersedes is not None:
                    raise _Refusal("validation_error", "supersedes_version must be null for version 1", "supersedes_version")
                if batch_rows:
                    raise _Refusal(
                        "validation_error",
                        f"batch {batch_id} already holds version {batch_rows[-1].version}; a new report must supersede that version",
                        "version",
                    )
            else:
                if not batch_rows:
                    raise _Refusal(
                        "validation_error",
                        f"batch {batch_id} has no received version to supersede",
                        "supersedes_version",
                    )
                latest = batch_rows[-1]
                if supersedes != latest.version:
                    raise _Refusal(
                        "validation_error",
                        f"supersedes_version must be the current version {latest.version} of batch {batch_id}",
                        "supersedes_version",
                    )
                if parsed_version != latest.version + 1:
                    raise _Refusal(
                        "validation_error",
                        f"version must be the next integer after the current version {latest.version}",
                        "version",
                    )
                if latest.facility_id != facility_id:
                    raise _Refusal(
                        "validation_error",
                        f"facility_id must stay {latest.facility_id} within a correction of batch {batch_id}",
                        "facility_id",
                    )
                if latest.screened_on != incoming["screened_on"]:
                    raise _Refusal(
                        "validation_error",
                        f"screened_on must stay {latest.screened_on} within a correction of batch {batch_id}",
                        "screened_on",
                    )

            record = ReceivedBatchQualityReport(
                report_key=key,
                batch_id=batch_id,
                version=parsed_version,
                supersedes_version=supersedes,
                facility_id=facility_id,
                spec_id=spec_id,
                screened_on=incoming["screened_on"],
                volume_cu_yd=float(volume),
                maturity_index=float(maturity),
                inert_pct=float(inert),
                fecal_coliform_mpn_per_g=coliform,
                salmonella_present=salmonella_present,
                report_result=report_result,
                nonconformance_code=nonconformance_code,
                received_at=self._stamp(),
            )
            self.config.quality_reports[key] = record
            payload = _report_wire(record)
            payload["received_at"] = record.received_at
            payload["is_current"] = True
            return payload
        except _Refusal as refusal:
            return refusal.envelope()

    @tool
    def list_quality_reports(
        self,
        batch_id: Optional[str] = None,
        version: Optional[int] = None,
        current_only: bool = False,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """Read imported batch quality report versions and which version is current for each batch.

        Args:
            batch_id: Optional exact batch identity filter.
            version: Optional exact report version filter.
            current_only: When true, return only the highest version per batch; default false.
            limit: Maximum rows to return; default 50.
            offset: Zero-based result offset; default 0.

        Returns:
            An object with reports (each full wire row plus received_at and is_current) and total matched rows.
        """
        try:
            page_limit = _integer(limit, "limit")
            if page_limit < 1:
                raise _Refusal("validation_error", "limit must be at least 1", "limit")
            page_offset = _integer(offset, "offset")
            if page_offset < 0:
                raise _Refusal("validation_error", "offset must be zero or greater", "offset")
            if batch_id is not None:
                _text(batch_id, "batch_id")
            if version is not None and _integer(version, "version") < 1:
                raise _Refusal("validation_error", "version must be at least 1", "version")
            _boolean(current_only, "current_only")

            rows = sorted(self.config.quality_reports.values(), key=lambda r: (r.batch_id, r.version))
            if batch_id is not None:
                rows = [r for r in rows if r.batch_id == batch_id]
            if version is not None:
                rows = [r for r in rows if r.version == version]
            current_versions: Dict[str, int] = {}
            for row in self.config.quality_reports.values():
                best = current_versions.get(row.batch_id)
                if best is None or row.version > best:
                    current_versions[row.batch_id] = row.version
            if current_only:
                rows = [r for r in rows if current_versions.get(r.batch_id) == r.version]

            total = len(rows)
            page = rows[page_offset: page_offset + page_limit]
            output = []
            for row in page:
                payload = _report_wire(row)
                payload["received_at"] = row.received_at
                payload["is_current"] = current_versions.get(row.batch_id) == row.version
                output.append(payload)
            return {"reports": output, "total": total}
        except _Refusal as refusal:
            return refusal.envelope()

    @tool
    def record_spec_volume_review(
        self,
        batch_id: str,
        quality_report_version: int,
        committed_volume_cu_yd: Optional[float],
    ) -> dict:
        """Record the buyer's spec-and-volume review of the current report version for a batch.

        Findings are derived from the stored wire values without altering report_result. Committed volume
        must be null unless the spec conclusion is WITHIN_SPEC; null means DECLINE. The new review supersedes
        and retains the prior current review for the same batch.

        Args:
            batch_id: Batch whose current report version is being reviewed.
            quality_report_version: Exact current received report version being reviewed.
            committed_volume_cu_yd: Volume willing to be committed, one decimal and greater than 0, at most the reviewed available volume; null only when declining.

        Returns:
            The stored review with findings, spec_conclusion, available and committed volume, and outcome.
        """
        try:
            _text(batch_id, "batch_id")
            report_version = _integer(quality_report_version, "quality_report_version")
            if report_version < 1:
                raise _Refusal("validation_error", "quality_report_version must be at least 1", "quality_report_version")
            report = self.config.quality_reports.get(_report_key(batch_id, report_version))
            current_report = self._current_report(batch_id)
            if report is None:
                raise _Refusal(
                    "not_found",
                    f"no received batch quality report version {report_version} for batch {batch_id}",
                    "quality_report_version",
                )
            if current_report is not None and current_report.version != report_version:
                raise _Refusal(
                    "validation_error",
                    f"quality report version {report_version} is not current for batch {batch_id}; current version is {current_report.version}",
                    "quality_report_version",
                )
            spec = self.config.product_specs.get(report.spec_id)
            if spec is None:
                raise _Refusal(
                    "validation_error",
                    f"the received report names spec_id {report.spec_id}, which is not on file",
                    "quality_report_version",
                )

            available = Decimal(str(report.volume_cu_yd))
            if committed_volume_cu_yd is None:
                committed: Optional[Decimal] = None
            else:
                committed = _number(committed_volume_cu_yd, "committed_volume_cu_yd")
                if committed <= 0:
                    raise _Refusal("validation_error", "committed_volume_cu_yd must be greater than zero or null", "committed_volume_cu_yd")
                _one_decimal(committed, "committed_volume_cu_yd")
                if committed > available:
                    raise _Refusal(
                        "validation_error",
                        f"committed_volume_cu_yd must not exceed the reviewed available volume {report.volume_cu_yd}",
                        "committed_volume_cu_yd",
                    )

            findings, all_wire_pass = _derive_findings(report, spec)
            if report.report_result == "COMPLIANT" and all_wire_pass:
                conclusion = "WITHIN_SPEC"
            elif report.report_result == "NONCOMPLIANT" and not all_wire_pass:
                conclusion = "OUT_OF_SPEC"
            else:
                conclusion = "EVIDENCE_CONFLICT"

            if conclusion != "WITHIN_SPEC" and committed is not None:
                raise _Refusal(
                    "validation_error",
                    f"spec_conclusion is {conclusion} for batch {batch_id} version {report_version}; committed_volume_cu_yd must be null unless the conclusion is WITHIN_SPEC",
                    "committed_volume_cu_yd",
                )

            if committed is None:
                outcome = "DECLINE"
            elif committed == available:
                outcome = "ORDER_AS_REPORTED"
            else:
                outcome = "ORDER_REDUCED"

            prior = self._current_review(batch_id)
            review_id, seq = self._next_review_id()
            review = SpecVolumeReview(
                review_id=review_id,
                batch_id=batch_id,
                quality_report_version=report_version,
                spec_id=report.spec_id,
                reviewed_at=self._stamp(),
                findings=findings,
                spec_conclusion=conclusion,
                available_volume_cu_yd=report.volume_cu_yd,
                committed_volume_cu_yd=float(committed) if committed is not None else None,
                outcome=outcome,
                supersedes_review_id=prior.review_id if prior is not None else None,
                is_current=True,
            )
            if prior is not None:
                prior.is_current = False
            self.config.reviews[review_id] = review
            self.config.review_seq = seq
            return review.model_dump()
        except _Refusal as refusal:
            return refusal.envelope()

    @tool
    def list_spec_volume_reviews(
        self,
        batch_id: Optional[str] = None,
        quality_report_version: Optional[int] = None,
        current_only: bool = False,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """Read buyer spec-and-volume reviews, including superseded ones, with evidence currency.

        Args:
            batch_id: Optional exact batch identity filter.
            quality_report_version: Optional exact reviewed report version filter.
            current_only: When true, return only the current review per batch; default false.
            limit: Maximum rows to return; default 50.
            offset: Zero-based result offset; default 0.

        Returns:
            An object with reviews (all review fields plus evidence_current) and total matched rows.
        """
        try:
            page_limit = _integer(limit, "limit")
            if page_limit < 1:
                raise _Refusal("validation_error", "limit must be at least 1", "limit")
            page_offset = _integer(offset, "offset")
            if page_offset < 0:
                raise _Refusal("validation_error", "offset must be zero or greater", "offset")
            if batch_id is not None:
                _text(batch_id, "batch_id")
            if quality_report_version is not None:
                if _integer(quality_report_version, "quality_report_version") < 1:
                    raise _Refusal("validation_error", "quality_report_version must be at least 1", "quality_report_version")
            _boolean(current_only, "current_only")

            rows = sorted(self.config.reviews.values(), key=lambda r: (r.batch_id, r.review_id))
            if batch_id is not None:
                rows = [r for r in rows if r.batch_id == batch_id]
            if quality_report_version is not None:
                rows = [r for r in rows if r.quality_report_version == quality_report_version]
            if current_only:
                rows = [r for r in rows if r.is_current]

            total = len(rows)
            page = rows[page_offset: page_offset + page_limit]
            output = []
            for row in page:
                payload = row.model_dump()
                current_report = self._current_report(row.batch_id)
                payload["evidence_current"] = current_report is not None and current_report.version == row.quality_report_version
                output.append(payload)
            return {"reviews": output, "total": total}
        except _Refusal as refusal:
            return refusal.envelope()

    @tool
    def save_purchase_order_draft(
        self,
        purchase_order_id: Optional[str],
        facility_id: str,
        batch_id: str,
        quality_report_version: int,
        volume_cu_yd: float,
        price_per_cu_yd_usd: float,
        pickup_window_start: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        pickup_window_end: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        order_status: Literal["PLACED", "REDUCED", "CANCELLED"],
        draft_id: Optional[str] = None,
    ) -> dict:
        """Create or edit an unsent purchase-order draft; nothing is transmitted to the supplier.

        Validates facility, volume, price, pickup window ordering and program-year dates only; report
        currentness, review requirements and status transitions are checked by export_purchase_order.

        Args:
            purchase_order_id: Null for a new purchase order, otherwise the existing purchase_order_id this draft will supersede.
            facility_id: Intended facility; export accepts only FAC-BCC-01.
            batch_id: Intended batch identity from a received quality report.
            quality_report_version: Exact received report version intended to be cited.
            volume_cu_yd: Intended order volume in cubic yards, one decimal, greater than 0 and at most 1000000.0.
            price_per_cu_yd_usd: Buyer rate in USD per cubic yard, greater than 0 and at most 1000000.00.
            pickup_window_start: Facility-gate pickup window start instant with a timezone offset.
            pickup_window_end: Facility-gate pickup window end instant with a timezone offset.
            order_status: Intended status, PLACED, REDUCED or CANCELLED.
            draft_id: Existing draft to update; omit to create a new draft.

        Returns:
            The stored draft with every draft field and its created_at and updated_at instants.
        """
        try:
            existing = None
            if draft_id is not None:
                _text(draft_id, "draft_id")
                existing = self.config.purchase_order_drafts.get(draft_id)
                if existing is None:
                    raise _Refusal("not_found", f"purchase order draft {draft_id} was not found", "draft_id")
            _text(facility_id, "facility_id")
            if facility_id not in self.config.suppliers:
                accepted = ", ".join(sorted(self.config.suppliers))
                raise _Refusal("validation_error", f"facility_id {facility_id} is not a qualified supplier; accepted value is {accepted}", "facility_id")
            _text(batch_id, "batch_id")
            report_version = _integer(quality_report_version, "quality_report_version")
            if report_version < 1:
                raise _Refusal("validation_error", "quality_report_version must be at least 1", "quality_report_version")
            volume = _number(volume_cu_yd, "volume_cu_yd")
            if volume <= 0:
                raise _Refusal("validation_error", "volume_cu_yd must be greater than zero", "volume_cu_yd")
            if volume > MAX_VOLUME:
                raise _Refusal("validation_error", "volume_cu_yd must not exceed 1000000.0", "volume_cu_yd")
            _one_decimal(volume, "volume_cu_yd")
            price = _number(price_per_cu_yd_usd, "price_per_cu_yd_usd")
            if price <= 0:
                raise _Refusal("validation_error", "price_per_cu_yd_usd must be greater than zero", "price_per_cu_yd_usd")
            if price > MAX_PRICE:
                raise _Refusal("validation_error", "price_per_cu_yd_usd must not exceed 1000000.00", "price_per_cu_yd_usd")
            if order_status not in ("PLACED", "REDUCED", "CANCELLED"):
                raise _Refusal("validation_error", "order_status must be PLACED, REDUCED or CANCELLED", "order_status")
            order_id: Optional[str] = None
            if purchase_order_id is not None:
                _text(purchase_order_id, "purchase_order_id")
                if not any(row.purchase_order_id == purchase_order_id for row in self.config.purchase_orders.values()):
                    raise _Refusal(
                        "not_found",
                        f"purchase order {purchase_order_id} was not found; use null to draft a new purchase order",
                        "purchase_order_id",
                    )
                order_id = purchase_order_id

            start_dt = _parse_instant(pickup_window_start, "pickup_window_start")
            end_dt = _parse_instant(pickup_window_end, "pickup_window_end")
            if start_dt >= end_dt:
                raise _Refusal("validation_error", "pickup_window_start must be before pickup_window_end", "pickup_window_start")
            for label, instant in (("pickup_window_start", start_dt), ("pickup_window_end", end_dt)):
                local_date = _ny_date(instant)
                if local_date < PROGRAM_START or local_date > PROGRAM_END:
                    raise _Refusal(
                        "validation_error",
                        f"{label} must fall on a calendar date between 2026-07-01 and 2027-06-30 in America/New_York",
                        label,
                    )

            now_stamp = self._stamp()
            if existing is None:
                new_id, seq = self._next_draft_id()
                draft = PurchaseOrderDraft(
                    draft_id=new_id,
                    purchase_order_id=order_id,
                    facility_id=facility_id,
                    batch_id=batch_id,
                    quality_report_version=report_version,
                    volume_cu_yd=float(volume),
                    price_per_cu_yd_usd=float(price),
                    pickup_window_start=_fmt(start_dt),
                    pickup_window_end=_fmt(end_dt),
                    order_status=order_status,
                    created_at=now_stamp,
                    updated_at=now_stamp,
                )
                self.config.purchase_order_drafts[new_id] = draft
                self.config.draft_seq = seq
            else:
                draft = PurchaseOrderDraft(
                    draft_id=existing.draft_id,
                    purchase_order_id=order_id,
                    facility_id=facility_id,
                    batch_id=batch_id,
                    quality_report_version=report_version,
                    volume_cu_yd=float(volume),
                    price_per_cu_yd_usd=float(price),
                    pickup_window_start=_fmt(start_dt),
                    pickup_window_end=_fmt(end_dt),
                    order_status=order_status,
                    created_at=existing.created_at,
                    updated_at=now_stamp,
                )
                self.config.purchase_order_drafts[draft.draft_id] = draft
            return draft.model_dump()
        except _Refusal as refusal:
            return refusal.envelope()

    @tool
    def list_purchase_order_drafts(
        self,
        draft_id: Optional[str] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """Read unsent purchase-order drafts so an operator can resume, verify or discard them.

        Args:
            draft_id: Optional exact draft identity filter.
            limit: Maximum rows to return; default 50.
            offset: Zero-based result offset; default 0.

        Returns:
            An object with drafts (every draft field) and total matched rows.
        """
        try:
            page_limit = _integer(limit, "limit")
            if page_limit < 1:
                raise _Refusal("validation_error", "limit must be at least 1", "limit")
            page_offset = _integer(offset, "offset")
            if page_offset < 0:
                raise _Refusal("validation_error", "offset must be zero or greater", "offset")
            rows = [self.config.purchase_order_drafts[key] for key in sorted(self.config.purchase_order_drafts)]
            if draft_id is not None:
                _text(draft_id, "draft_id")
                rows = [row for row in rows if row.draft_id == draft_id]
            total = len(rows)
            page = rows[page_offset: page_offset + page_limit]
            return {"drafts": [row.model_dump() for row in page], "total": total}
        except _Refusal as refusal:
            return refusal.envelope()

    @tool
    def discard_purchase_order_draft(self, draft_id: str) -> dict:
        """Delete an unsent purchase-order draft without exporting or changing any purchase-order wire.

        Args:
            draft_id: Draft to delete; obtained from save_purchase_order_draft or list_purchase_order_drafts.

        Returns:
            The discarded draft_id with discarded true, or a not_found error envelope with no write.
        """
        try:
            _text(draft_id, "draft_id")
            if draft_id not in self.config.purchase_order_drafts:
                raise _Refusal("not_found", f"purchase order draft {draft_id} was not found", "draft_id")
            del self.config.purchase_order_drafts[draft_id]
            return {"draft_id": draft_id, "discarded": True}
        except _Refusal as refusal:
            return refusal.envelope()

    @tool
    def export_purchase_order(self, draft_id: str) -> dict:
        """Export an unsent draft as a versioned purchase-order wire to Brushy Creek Compost.

        A new order must be PLACED with a pickup window starting at or after current_time. Superseding an
        existing order requires it not to be CANCELLED and its pickup window not to have closed; a PLACED
        re-export keeps the preceding volume, a REDUCED version must be lower and keep the rate, and a
        CANCELLED version keeps the preceding volume, price and window and is terminal. PLACED and REDUCED
        versions require the cited report version to be current with a current WITHIN_SPEC review, and the
        new volume may not exceed the report volume or the reviewed committed volume, each net of the
        buyer's other current orders on the batch. On success the draft is consumed.

        Args:
            draft_id: Unsent draft to export; obtained from save_purchase_order_draft or list_purchase_order_drafts.

        Returns:
            The flat purchase-order wire that was exported, or an error envelope that leaves all state unchanged.
        """
        try:
            _text(draft_id, "draft_id")
            draft = self.config.purchase_order_drafts.get(draft_id)
            if draft is None:
                raise _Refusal("not_found", f"purchase order draft {draft_id} was not found", "draft_id")
            now = self._now()
            supplier = self.config.suppliers.get(draft.facility_id)
            if supplier is None:
                accepted = ", ".join(sorted(self.config.suppliers))
                raise _Refusal("validation_error", f"facility_id {draft.facility_id} is not a qualified supplier; accepted value is {accepted}", "facility_id")
            status = draft.order_status
            if status not in ("PLACED", "REDUCED", "CANCELLED"):
                raise _Refusal("validation_error", "order_status must be PLACED, REDUCED or CANCELLED", "order_status")
            report = self.config.quality_reports.get(_report_key(draft.batch_id, draft.quality_report_version))
            if report is None:
                raise _Refusal(
                    "not_found",
                    f"no received batch quality report version {draft.quality_report_version} for batch {draft.batch_id}",
                    "quality_report_version",
                )

            current: Optional[PurchaseOrderVersion] = None
            version = 1
            supersedes: Optional[int] = None
            if draft.purchase_order_id is None:
                if status != "PLACED":
                    raise _Refusal("validation_error", "a new purchase order must be exported with order_status PLACED", "order_status")
            else:
                versions = [o for o in self.config.purchase_orders.values() if o.purchase_order_id == draft.purchase_order_id]
                if not versions:
                    raise _Refusal("not_found", f"purchase order {draft.purchase_order_id} was not found", "purchase_order_id")
                current = max(versions, key=lambda o: o.version)
                if current.facility_id != draft.facility_id:
                    raise _Refusal(
                        "validation_error",
                        f"facility_id cannot change within purchase order {current.purchase_order_id}; it stays {current.facility_id}",
                        "facility_id",
                    )
                if current.batch_id != draft.batch_id:
                    raise _Refusal(
                        "validation_error",
                        f"batch_id cannot change within purchase order {current.purchase_order_id}; it stays {current.batch_id}",
                        "batch_id",
                    )
                if current.order_status == "CANCELLED":
                    raise _Refusal(
                        "validation_error",
                        f"purchase order {current.purchase_order_id} was cancelled at version {current.version} and is terminal; place a new purchase order instead",
                        "purchase_order_id",
                    )
                if now >= _parse_instant(current.pickup_window_end, "pickup_window_end"):
                    raise _Refusal(
                        "validation_error",
                        f"the pickup window of purchase order {current.purchase_order_id} closed at {current.pickup_window_end}; no further version may be exported",
                        "pickup_window_end",
                    )
                version = current.version + 1
                supersedes = current.version

            if status == "CANCELLED":
                if current is None:
                    raise _Refusal("validation_error", "a new purchase order must be exported with order_status PLACED", "order_status")
                volume = Decimal(str(current.volume_cu_yd))
                price_value = current.price_per_cu_yd_usd
                window_start = current.pickup_window_start
                window_end = current.pickup_window_end
            else:
                current_report = self._current_report(draft.batch_id)
                if current_report is None:
                    raise _Refusal("not_found", f"batch {draft.batch_id} has no received quality report", "batch_id")
                if current_report.version != draft.quality_report_version:
                    raise _Refusal(
                        "validation_error",
                        f"cited quality report version {draft.quality_report_version} is not current for batch {draft.batch_id}; current version is {current_report.version}",
                        "quality_report_version",
                    )
                if report.spec_id != supplier.qualified_spec_id:
                    raise _Refusal(
                        "validation_error",
                        f"the cited report names spec_id {report.spec_id} but supplier {supplier.supplier_id} is qualified against {supplier.qualified_spec_id}",
                        "quality_report_version",
                    )
                review = self._current_review(draft.batch_id)
                if review is None or review.quality_report_version != draft.quality_report_version:
                    raise _Refusal(
                        "validation_error",
                        f"no current spec and volume review exists for batch {draft.batch_id} version {draft.quality_report_version}; record_spec_volume_review is required first",
                        "quality_report_version",
                    )
                if review.spec_conclusion != "WITHIN_SPEC" or review.committed_volume_cu_yd is None:
                    raise _Refusal(
                        "validation_error",
                        f"the review of batch {draft.batch_id} version {draft.quality_report_version} concluded {review.spec_conclusion} with committed volume {review.committed_volume_cu_yd}; only a WITHIN_SPEC review with a committed volume supports a PLACED or REDUCED order",
                        "order_status",
                    )
                start_dt = _parse_instant(draft.pickup_window_start, "pickup_window_start")
                end_dt = _parse_instant(draft.pickup_window_end, "pickup_window_end")
                if start_dt >= end_dt:
                    raise _Refusal("validation_error", "pickup_window_start must be before pickup_window_end", "pickup_window_start")
                for label, instant in (("pickup_window_start", start_dt), ("pickup_window_end", end_dt)):
                    local_date = _ny_date(instant)
                    if local_date < PROGRAM_START or local_date > PROGRAM_END:
                        raise _Refusal(
                            "validation_error",
                            f"{label} must fall on a calendar date between 2026-07-01 and 2027-06-30 in America/New_York",
                            label,
                        )
                if current is None and start_dt < now:
                    raise _Refusal(
                        "validation_error",
                        "pickup_window_start must be at or after current_time for a first purchase-order version",
                        "pickup_window_start",
                    )
                window_start = _fmt(start_dt)
                window_end = _fmt(end_dt)
                volume = Decimal(str(draft.volume_cu_yd))
                if volume <= 0:
                    raise _Refusal("validation_error", "volume_cu_yd must be greater than zero", "volume_cu_yd")
                _one_decimal(volume, "volume_cu_yd")
                price_value = draft.price_per_cu_yd_usd
                if current is not None:
                    previous_volume = Decimal(str(current.volume_cu_yd))
                    if status == "PLACED":
                        if volume != previous_volume:
                            raise _Refusal(
                                "validation_error",
                                f"a PLACED re-export keeps the preceding volume {current.volume_cu_yd}; export order_status REDUCED to lower it",
                                "volume_cu_yd",
                            )
                    else:
                        if volume >= previous_volume:
                            raise _Refusal(
                                "validation_error",
                                f"a REDUCED version must order less than the preceding volume {current.volume_cu_yd}",
                                "volume_cu_yd",
                            )
                        if Decimal(str(price_value)) != Decimal(str(current.price_per_cu_yd_usd)):
                            raise _Refusal(
                                "validation_error",
                                f"a REDUCED version keeps the preceding price rate {current.price_per_cu_yd_usd} USD per cubic yard",
                                "price_per_cu_yd_usd",
                            )

                other_volume = Decimal("0")
                for row in self._current_orders():
                    if row.batch_id != draft.batch_id:
                        continue
                    if current is not None and row.purchase_order_id == current.purchase_order_id:
                        continue
                    if row.order_status in ("PLACED", "REDUCED"):
                        other_volume += Decimal(str(row.volume_cu_yd))
                report_cap = Decimal(str(report.volume_cu_yd)) - other_volume
                if volume > report_cap:
                    raise _Refusal(
                        "validation_error",
                        f"ordered volume {volume} exceeds the report volume {report.volume_cu_yd} net of other current orders on batch {draft.batch_id} (available {report_cap})",
                        "volume_cu_yd",
                    )
                review_cap = Decimal(str(review.committed_volume_cu_yd)) - other_volume
                if volume > review_cap:
                    raise _Refusal(
                        "validation_error",
                        f"ordered volume {volume} exceeds the reviewed committed volume {review.committed_volume_cu_yd} net of other current orders on batch {draft.batch_id} (available {review_cap})",
                        "volume_cu_yd",
                    )

            if current is None:
                order_id, order_seq = self._next_order_id()
            else:
                order_id = current.purchase_order_id
                order_seq = None
            record = PurchaseOrderVersion(
                order_key=f"{order_id}#{version}",
                purchase_order_id=order_id,
                version=version,
                supersedes_version=supersedes,
                buyer_id=self.config.buyer_id,
                facility_id=draft.facility_id,
                batch_id=draft.batch_id,
                quality_report_version=draft.quality_report_version,
                volume_cu_yd=float(volume),
                price_per_cu_yd_usd=float(price_value),
                pickup_window_start=window_start,
                pickup_window_end=window_end,
                order_status=status,
                exported_at=self._stamp(),
            )
            self.config.purchase_orders[record.order_key] = record
            if order_seq is not None:
                self.config.purchase_order_seq = order_seq
            del self.config.purchase_order_drafts[draft_id]
            return _order_wire(record)
        except _Refusal as refusal:
            return refusal.envelope()

    @tool
    def list_purchase_orders(
        self,
        purchase_order_id: Optional[str] = None,
        batch_id: Optional[str] = None,
        current_only: bool = False,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """Read exported purchase-order versions with currentness, evidence currency and authorization state.

        authorization_status is CANCELLED for a current cancelled order, otherwise STALE_EVIDENCE when the
        cited report version is no longer current, otherwise WINDOW_CLOSED once the pickup window end has
        passed, otherwise ACTIVE. actionable is true only for a current PLACED or REDUCED version with
        current evidence and an open window.

        Args:
            purchase_order_id: Optional exact purchase-order identity filter.
            batch_id: Optional batch identity filter.
            current_only: When true, return only the highest version per purchase_order_id; default false.
            limit: Maximum rows to return; default 50.
            offset: Zero-based result offset; default 0.

        Returns:
            An object with purchase_orders (wire fields plus exported_at, is_current, evidence_current, actionable, authorization_status) and total matched rows.
        """
        try:
            page_limit = _integer(limit, "limit")
            if page_limit < 1:
                raise _Refusal("validation_error", "limit must be at least 1", "limit")
            page_offset = _integer(offset, "offset")
            if page_offset < 0:
                raise _Refusal("validation_error", "offset must be zero or greater", "offset")
            if purchase_order_id is not None:
                _text(purchase_order_id, "purchase_order_id")
            if batch_id is not None:
                _text(batch_id, "batch_id")
            _boolean(current_only, "current_only")

            latest: Dict[str, int] = {}
            for row in self.config.purchase_orders.values():
                best = latest.get(row.purchase_order_id)
                if best is None or row.version > best:
                    latest[row.purchase_order_id] = row.version

            rows = sorted(self.config.purchase_orders.values(), key=lambda r: (r.purchase_order_id, r.version))
            if purchase_order_id is not None:
                rows = [r for r in rows if r.purchase_order_id == purchase_order_id]
            if batch_id is not None:
                rows = [r for r in rows if r.batch_id == batch_id]
            if current_only:
                rows = [r for r in rows if latest.get(r.purchase_order_id) == r.version]

            now = self._now()
            total = len(rows)
            page = rows[page_offset: page_offset + page_limit]
            output = []
            for row in page:
                is_current = latest.get(row.purchase_order_id) == row.version
                current_report = self._current_report(row.batch_id)
                evidence_current = current_report is not None and current_report.version == row.quality_report_version
                end_dt = _parse_instant(row.pickup_window_end, "pickup_window_end")
                actionable = bool(
                    is_current
                    and row.order_status in ("PLACED", "REDUCED")
                    and evidence_current
                    and now < end_dt
                )
                if is_current and row.order_status == "CANCELLED":
                    authorization = "CANCELLED"
                elif not evidence_current:
                    authorization = "STALE_EVIDENCE"
                elif now >= end_dt:
                    authorization = "WINDOW_CLOSED"
                else:
                    authorization = "ACTIVE"
                payload = _order_wire(row)
                payload["exported_at"] = row.exported_at
                payload["is_current"] = is_current
                payload["evidence_current"] = evidence_current
                payload["actionable"] = actionable
                payload["authorization_status"] = authorization
                output.append(payload)
            return {"purchase_orders": output, "total": total}
        except _Refusal as refusal:
            return refusal.envelope()


TOOL_CLASS = BroadRiverSoils
