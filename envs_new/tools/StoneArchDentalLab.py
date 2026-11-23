"""StoneArchDentalLab: StoneArch Dental Lab's case-manager production workspace.

LAB-003 (Minneapolis, Minnesota) imports versioned case work orders from Riverview
Dental (PRAC-014), releases them to design, exports versioned design orders to
NorthLoop Dental Studio (STUDIO-007), imports versioned digital design files, records
in-house milling / finishing / quality release, and exports versioned shipment
requests to Metro Dental Courier (COURIER-004).  The lab owns no claim or coverage
decision, never edits a peer's wire, and never infers custody.
"""

import re
from datetime import date, datetime, time as dtime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

try:  # pragma: no cover - zoneinfo ships with supported runtimes
    from zoneinfo import ZoneInfo

    _CHICAGO_TZ = ZoneInfo("America/Chicago")
except Exception:  # pragma: no cover - fallback to the US DST rule
    _CHICAGO_TZ = None


# --------------------------------------------------------------------------------------
# Constants / closed vocabularies
# --------------------------------------------------------------------------------------

LAB_ID = "LAB-003"
STUDIO_ID = "STUDIO-007"

CASE_STATUSES = ("SUBMITTED", "CORRECTED", "WITHDRAWN")
DESIGN_ORDER_STATUSES = ("ORDERED", "CORRECTED", "CANCELLED")
DESIGN_FILE_STATUSES = ("DESIGNED", "REVISED")
SHIPMENT_STATUSES = ("READY", "CORRECTED", "CANCELLED")
REVISION_REASONS = ("INITIAL", "FIT", "MARGIN", "SHADE", "OTHER")
REVISION_REASONS_LATER = ("FIT", "MARGIN", "SHADE", "OTHER")
FILE_FORMATS = ("STL", "PLY")
REVIEW_OUTCOMES = ("ACCEPTED", "REVISION_REQUIRED")
STAGE_SEQUENCE = ("MILLING", "FINISHING", "QUALITY_RELEASE")

RestorationType = Literal["CROWN", "BRIDGE", "VENEER", "ONLAY"]
MaterialType = Literal["ZIRCONIA", "LITHIUM_DISILICATE", "PFM", "HYBRID_CERAMIC"]
ShadeType = Literal["A1", "A2", "A3", "A3_5", "B1", "B2", "C1", "C2", "D2"]
CaseStatus = Literal["SUBMITTED", "CORRECTED", "WITHDRAWN"]
DesignOrderStatus = Literal["ORDERED", "CORRECTED", "CANCELLED"]
DesignFileStatus = Literal["DESIGNED", "REVISED"]
ShipmentStatus = Literal["READY", "CORRECTED", "CANCELLED"]
RevisionReason = Literal["INITIAL", "FIT", "MARGIN", "SHADE", "OTHER"]
FileFormat = Literal["STL", "PLY"]
StageName = Literal["MILLING", "FINISHING", "QUALITY_RELEASE"]
ReviewOutcome = Literal["ACCEPTED", "REVISION_REQUIRED"]


# --------------------------------------------------------------------------------------
# Small helpers
# --------------------------------------------------------------------------------------


class _Refusal(Exception):
    """A controlled refusal carrying the native error envelope."""

    def __init__(self, code: str, message: str, field: Optional[str] = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field

    def as_response(self) -> dict:
        error: Dict[str, str] = {"code": self.code, "message": self.message}
        if self.field is not None:
            error["field"] = self.field
        return {"error": error}


def _as_text(value, field: str) -> str:
    if not isinstance(value, str) or value.strip() == "":
        raise _Refusal("INVALID_FIELD", f"{field} must be a non-empty string", field)
    return value


def _as_int(value, field: str, minimum: Optional[int] = None) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise _Refusal("INVALID_FIELD", f"{field} must be an integer", field)
    if minimum is not None and value < minimum:
        raise _Refusal("INVALID_FIELD", f"{field} must be at least {minimum}", field)
    return value


def _as_enum(value, field: str, allowed) -> str:
    if not isinstance(value, str) or value not in allowed:
        raise _Refusal(
            "INVALID_FIELD",
            f"{field} must be one of {', '.join(allowed)}",
            field,
        )
    return value


def _as_optional_int(value, field: str, minimum: Optional[int] = None) -> Optional[int]:
    if value is None:
        return None
    return _as_int(value, field, minimum)


_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _parse_date(value, field: str) -> date:
    if not isinstance(value, str) or not _DATE_RE.match(value):
        raise _Refusal(
            "INVALID_FIELD", f"{field} must be a calendar date formatted YYYY-MM-DD", field
        )
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise _Refusal(
            "INVALID_FIELD", f"{field} must be a real calendar date formatted YYYY-MM-DD", field
        )


def _parse_ts(value, field: str) -> datetime:
    if not isinstance(value, str) or value.strip() == "":
        raise _Refusal(
            "INVALID_FIELD",
            f"{field} must be an ISO 8601 UTC timestamp such as 2026-07-20T14:00:00Z",
            field,
        )
    text = value.strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        raise _Refusal(
            "INVALID_FIELD",
            f"{field} must be an ISO 8601 UTC timestamp such as 2026-07-20T14:00:00Z",
            field,
        )
    if parsed.tzinfo is None:
        raise _Refusal("INVALID_FIELD", f"{field} must carry a UTC designator or offset", field)
    return parsed.astimezone(timezone.utc)


def _fmt_utc(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _nth_sunday(year: int, month: int, n: int) -> date:
    first = date(year, month, 1)
    offset = (6 - first.weekday()) % 7  # Monday=0 ... Sunday=6
    return date(year, month, 1 + offset + 7 * (n - 1))


def _chicago_local_date(moment: datetime) -> date:
    """America/Chicago calendar date of a UTC instant."""
    utc = moment.astimezone(timezone.utc)
    if _CHICAGO_TZ is not None:
        return utc.astimezone(_CHICAGO_TZ).date()
    start = datetime.combine(_nth_sunday(utc.year, 3, 2), dtime(8, 0), tzinfo=timezone.utc)
    end = datetime.combine(_nth_sunday(utc.year, 11, 1), dtime(7, 0), tzinfo=timezone.utc)
    offset = timedelta(hours=-5) if start <= utc < end else timedelta(hours=-6)
    return (utc + offset).date()


def _case_key(case_id: str, case_version: int) -> str:
    return f"{case_id}|{case_version}"


def _order_key(design_order_id: str, version: int) -> str:
    return f"{design_order_id}|{version}"


def _file_key(design_file_id: str, version: int) -> str:
    return f"{design_file_id}|{version}"


def _shipment_key(shipment_request_id: str, version: int) -> str:
    return f"{shipment_request_id}|{version}"


def _production_key(case_id: str, case_version: int, design_file_id: str, df_version: int) -> str:
    return f"{case_id}|{case_version}|{design_file_id}|{df_version}"


# --------------------------------------------------------------------------------------
# Entities
# --------------------------------------------------------------------------------------


class NetworkParty(BaseModel):
    """Static reference row for a network party, site, lab, studio or courier."""

    party_id: str = Field(
        default="", description="PRAC-014, SITE-02, LAB-003, STUDIO-007 or COURIER-004."
    )
    display_name: str = Field(default="", description="Human-readable network party name.")
    kind: Literal["PRACTICE", "SITE", "LAB", "STUDIO", "COURIER"] = Field(
        default="LAB",
        description="Role of the party; determines which wire field the identifier may occupy.",
    )


class CaseWorkOrder(BaseModel):
    """A received, practice-owned case work order version plus the lab's design release."""

    case_id: str = Field(default="", description="Practice-assigned case identifier.")
    case_version: int = Field(default=1, ge=1, description="Positive case version; highest is current.")
    supersedes_version: Optional[int] = Field(
        default=None, description="Immediately preceding case_version of the same case_id; null for v1."
    )
    replaces_case_id: Optional[str] = Field(
        default=None, description="Withdrawn case_id this reissue replaces; null unless a reissue."
    )
    status: CaseStatus = Field(default="SUBMITTED", description="SUBMITTED, CORRECTED or WITHDRAWN.")
    practice_id: str = Field(default="", description="Prescribing practice; PRAC-014.")
    site_id: str = Field(default="", description="Practice delivery site; SITE-02.")
    patient_ref: str = Field(default="", description="Pseudonymous practice patient reference.")
    tooth_number: int = Field(default=1, ge=1, le=32, description="Universal tooth number 1-32.")
    restoration_type: RestorationType = Field(default="CROWN", description="CROWN, BRIDGE, VENEER or ONLAY.")
    material: MaterialType = Field(default="ZIRCONIA", description="Prescribed restoration material.")
    shade: ShadeType = Field(default="A2", description="Prescribed shade.")
    units: int = Field(default=1, ge=1, description="Restoration-unit count, positive.")
    due_date: str = Field(default="2026-08-10", description="Practice due date, YYYY-MM-DD in America/Chicago.")
    submitted_at: str = Field(default="", description="Practice submission instant, ISO 8601 UTC.")
    received_at: str = Field(default="", description="Lab-local UTC instant this version was imported.")
    accepted_for_design: bool = Field(default=False, description="True only when this exact version was released to design.")
    accepted_at: Optional[str] = Field(default=None, description="Lab-local UTC instant of that release.")


class DesignOrder(BaseModel):
    """The lab's versioned production instruction to the design studio."""

    design_order_id: str = Field(default="", description="Lab-assigned design order identifier.")
    design_order_version: int = Field(default=1, ge=1, description="Positive version; highest is current.")
    supersedes_version: Optional[int] = Field(default=None, description="Immediately prior version of the same id; null for v1.")
    status: DesignOrderStatus = Field(default="ORDERED", description="ORDERED, CORRECTED or CANCELLED.")
    revision_reason: RevisionReason = Field(default="INITIAL", description="INITIAL on v1; FIT, MARGIN, SHADE or OTHER later.")
    case_id: str = Field(default="", description="Case served; fixed for the whole design_order_id.")
    case_version: int = Field(default=1, ge=1, description="Case version served; fixed for the whole design_order_id.")
    lab_id: str = Field(default=LAB_ID, description="Always LAB-003.")
    material: MaterialType = Field(default="ZIRCONIA", description="Derived from the referenced case version.")
    shade: ShadeType = Field(default="A2", description="Derived from the referenced case version.")
    units: int = Field(default=1, ge=1, description="Derived from the referenced case version.")
    design_due_date: str = Field(default="2026-07-23", description="Studio due date, YYYY-MM-DD in America/Chicago.")
    requested_at: str = Field(default="", description="ISO 8601 UTC instant v1 was exported; preserved on later versions.")


class DesignFile(BaseModel):
    """A received, studio-owned design file version plus the lab's version-specific review."""

    design_file_id: str = Field(default="", description="Studio-assigned design file identifier.")
    design_file_version: int = Field(default=1, ge=1, description="Positive version; highest is current.")
    supersedes_version: Optional[int] = Field(default=None, description="Immediately prior file version; null for v1.")
    status: DesignFileStatus = Field(default="DESIGNED", description="DESIGNED (v1) or REVISED (later version).")
    design_order_id: str = Field(default="", description="Design order this file answers; fixed across revisions.")
    design_order_version: int = Field(default=1, ge=1, description="Design-order version answered; never goes backwards.")
    case_id: str = Field(default="", description="Case the file was designed for.")
    case_version: int = Field(default=1, ge=1, description="Case version the file was designed for.")
    studio_id: str = Field(default=STUDIO_ID, description="Always STUDIO-007.")
    file_format: FileFormat = Field(default="STL", description="STL or PLY mesh exchange format.")
    design_units: int = Field(default=1, ge=1, description="Unit count designed; must equal the order's units to be usable.")
    designed_at: str = Field(default="", description="ISO 8601 UTC instant of the design event.")
    received_at: str = Field(default="", description="Lab-local UTC instant this version was imported.")
    review_outcome: Optional[ReviewOutcome] = Field(default=None, description="null, ACCEPTED or REVISION_REQUIRED for this exact version.")
    reviewed_at: Optional[str] = Field(default=None, description="Lab-local UTC instant of that review.")


class ProductionStage(BaseModel):
    """One append-only fabrication stage entry."""

    stage: StageName = Field(default="MILLING", description="MILLING, FINISHING or QUALITY_RELEASE.")
    stage_at: str = Field(default="", description="ISO 8601 UTC instant the stage occurred.")
    operator_ref: str = Field(default="", description="Lab technician or operator identifier.")
    equipment_id: Optional[str] = Field(default=None, description="Milling machine or equipment identifier.")
    material_lot: Optional[str] = Field(default=None, description="Material batch/lot identifier.")
    recorded_at: str = Field(default="", description="Lab-local UTC instant the entry was recorded.")
    voided: bool = Field(default=False, description="True when the entry was voided; retained for audit.")
    void_reason: Optional[str] = Field(default=None, description="Why the entry was voided.")
    voided_at: Optional[str] = Field(default=None, description="Lab-local UTC instant the entry was voided.")


class ProductionRecord(BaseModel):
    """Lab-local fabrication traceability for one case version plus one design-file version."""

    production_id: str = Field(default="", description="Lab-local production record identifier.")
    case_id: str = Field(default="", description="Case being fabricated; fixed for the record.")
    case_version: int = Field(default=1, ge=1, description="Case version being fabricated.")
    design_file_id: str = Field(default="", description="Design file actually produced.")
    design_file_version: int = Field(default=1, ge=1, description="Design-file version actually produced.")
    material: MaterialType = Field(default="ZIRCONIA", description="Snapshot of the case material at milling time.")
    shade: ShadeType = Field(default="A2", description="Snapshot of the case shade at milling time.")
    units: int = Field(default=1, ge=1, description="Snapshot of the case unit count at milling time.")
    stages: List[ProductionStage] = Field(default_factory=list, description="Ordered stage entries, append-only.")
    released_at: Optional[str] = Field(default=None, description="stage_at of the active QUALITY_RELEASE, null otherwise.")


class ShipmentRequest(BaseModel):
    """The lab's versioned custody instruction to the courier; never proves pickup or delivery."""

    shipment_request_id: str = Field(default="", description="Lab-assigned shipment request identifier.")
    shipment_request_version: int = Field(default=1, ge=1, description="Positive version; highest is current.")
    supersedes_version: Optional[int] = Field(default=None, description="Immediately prior version of the same id; null for v1.")
    status: ShipmentStatus = Field(default="READY", description="READY, CORRECTED or CANCELLED.")
    case_id: str = Field(default="", description="Case being shipped; fixed for the whole request id.")
    case_version: int = Field(default=1, ge=1, description="Case version being shipped; fixed for the whole request id.")
    lab_id: str = Field(default=LAB_ID, description="Always LAB-003.")
    practice_id: str = Field(default="", description="Derived from the case version; PRAC-014.")
    site_id: str = Field(default="", description="Derived from the case version; SITE-02.")
    package_count: int = Field(default=1, ge=1, description="Number of physical packages, not restoration units.")
    declared_value_usd: float = Field(default=0.0, ge=0.0, description="Declared custody value in USD.")
    custody_seal: str = Field(default="", description="Lab-applied tamper-evident seal identifier.")
    ready_at: str = Field(default="", description="ISO 8601 UTC instant the package is ready for pickup.")
    delivery_due_date: str = Field(default="", description="Delivery due date, YYYY-MM-DD in America/Chicago.")


# --------------------------------------------------------------------------------------
# Opening fixtures and reference data (defaults, so TOOL_CLASS({}) is fully populated)
# --------------------------------------------------------------------------------------

_REFERENCE_PARTIES = (
    ("PRAC-014", "Riverview Dental Group", "PRACTICE"),
    ("SITE-02", "Riverview Dental - Edina", "SITE"),
    ("LAB-003", "StoneArch Dental Lab", "LAB"),
    ("STUDIO-007", "NorthLoop Dental Studio", "STUDIO"),
    ("COURIER-004", "Metro Dental Courier", "COURIER"),
)


def _default_network_parties() -> Dict[str, NetworkParty]:
    return {
        party_id: NetworkParty(party_id=party_id, display_name=name, kind=kind)
        for party_id, name, kind in _REFERENCE_PARTIES
    }


def _default_case_work_orders() -> Dict[str, CaseWorkOrder]:
    row = CaseWorkOrder(
        case_id="CASE-2026-0412",
        case_version=1,
        supersedes_version=None,
        replaces_case_id=None,
        status="SUBMITTED",
        practice_id="PRAC-014",
        site_id="SITE-02",
        patient_ref="PAT-88213",
        tooth_number=14,
        restoration_type="CROWN",
        material="ZIRCONIA",
        shade="A2",
        units=1,
        due_date="2026-08-10",
        submitted_at="2026-07-18T15:20:00Z",
        received_at="2026-07-19T13:05:00Z",
        accepted_for_design=True,
        accepted_at="2026-07-20T13:15:00Z",
    )
    return {_case_key(row.case_id, row.case_version): row}


def _default_design_orders() -> Dict[str, DesignOrder]:
    row = DesignOrder(
        design_order_id="DES-2026-0033",
        design_order_version=1,
        supersedes_version=None,
        status="ORDERED",
        revision_reason="INITIAL",
        case_id="CASE-2026-0412",
        case_version=1,
        lab_id=LAB_ID,
        material="ZIRCONIA",
        shade="A2",
        units=1,
        design_due_date="2026-07-23",
        requested_at="2026-07-20T13:40:00Z",
    )
    return {_order_key(row.design_order_id, row.design_order_version): row}


class StoneArchDentalLabModel(BaseModel):
    """Complete lab state."""

    current_time: str = Field(
        default="2026-07-20T14:00:00+00:00",
        description="Runtime-owned ISO 8601 instant the environment currently stands at.",
    )
    case_work_orders: Dict[str, CaseWorkOrder] = Field(
        default_factory=_default_case_work_orders,
        description="Received case work order versions keyed by '<case_id>|<case_version>'.",
    )
    design_orders: Dict[str, DesignOrder] = Field(
        default_factory=_default_design_orders,
        description="Exported design order versions keyed by '<design_order_id>|<version>'.",
    )
    design_files: Dict[str, DesignFile] = Field(
        default_factory=dict,
        description="Received design file versions keyed by '<design_file_id>|<version>'.",
    )
    production_records: Dict[str, ProductionRecord] = Field(
        default_factory=dict,
        description="Lab-local production records keyed by case and design-file version.",
    )
    shipment_requests: Dict[str, ShipmentRequest] = Field(
        default_factory=dict,
        description="Exported shipment request versions keyed by '<shipment_request_id>|<version>'.",
    )
    network_parties: Dict[str, NetworkParty] = Field(
        default_factory=_default_network_parties,
        description="Static reference rows for the network parties this lab exchanges wires with.",
    )
    design_order_seq: int = Field(default=0, ge=0, description="Last design order numeric suffix issued by this lab.")
    shipment_request_seq: int = Field(default=0, ge=0, description="Last shipment request numeric suffix issued by this lab.")
    production_seq: int = Field(default=0, ge=0, description="Last production record numeric suffix issued by this lab.")


# --------------------------------------------------------------------------------------
# Authoring policy
# --------------------------------------------------------------------------------------

AUTHORING_POLICY = {
    "seed": [
        "/case_work_orders",
        "/design_orders",
        "/design_files",
        "/production_records",
        "/shipment_requests",
        "/network_parties",
    ],
    "advance": [],
    "protected": [
        "/current_time",
        "/design_order_seq",
        "/shipment_request_seq",
        "/production_seq",
    ],
    "collections": {},
}


def _chain_versions(rows: List[dict], version_field: str, supersedes_field: str, label: str) -> None:
    versions = sorted(int(r.get(version_field) or 0) for r in rows)
    if versions != list(range(1, len(versions) + 1)):
        raise ValueError(
            f"{label} versions must run 1..N without gaps; found {versions}"
        )
    for row in rows:
        version = int(row.get(version_field) or 0)
        supersedes = row.get(supersedes_field)
        expected = None if version == 1 else version - 1
        if supersedes != expected:
            raise ValueError(
                f"{label} version {version} must carry {supersedes_field}={expected}, "
                f"not {supersedes!r}"
            )


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants the host cannot check: record identity, version chains and copies."""
    cases = after.get("case_work_orders") or {}
    orders = after.get("design_orders") or {}
    files = after.get("design_files") or {}
    prods = after.get("production_records") or {}
    ships = after.get("shipment_requests") or {}

    cases_by_id: Dict[str, List[dict]] = {}
    for key, row in cases.items():
        expected = _case_key(row.get("case_id"), row.get("case_version"))
        if key != expected:
            raise ValueError(
                f"case_work_orders['{key}'] is stored under the wrong key; it must be '{expected}'"
            )
        cases_by_id.setdefault(row.get("case_id"), []).append(row)

    for case_id, rows in cases_by_id.items():
        _chain_versions(rows, "case_version", "supersedes_version", f"case {case_id}")
        ordered = sorted(rows, key=lambda r: r.get("case_version") or 0)
        first = ordered[0]
        if first.get("status") != "SUBMITTED":
            raise ValueError(
                f"case {case_id} version 1 must carry status 'SUBMITTED', not {first.get('status')!r}"
            )
        anchor = (first.get("practice_id"), first.get("site_id"), first.get("patient_ref"),
                  first.get("tooth_number"), first.get("submitted_at"))
        for row in ordered[1:]:
            seen = (row.get("practice_id"), row.get("site_id"), row.get("patient_ref"),
                    row.get("tooth_number"), row.get("submitted_at"))
            if seen != anchor:
                raise ValueError(
                    f"case {case_id} version {row.get('case_version')} changes practice_id, site_id, "
                    "patient_ref, tooth_number or submitted_at; a wrong patient/tooth needs a WITHDRAWN "
                    "version plus a new case_id naming this one in replaces_case_id"
                )
        replaces = first.get("replaces_case_id")
        if replaces is not None:
            prior = cases_by_id.get(replaces)
            if not prior:
                raise ValueError(
                    f"case {case_id} claims replaces_case_id '{replaces}' but no such case exists"
                )
            prior_current = max(prior, key=lambda r: r.get("case_version") or 0)
            if prior_current.get("status") != "WITHDRAWN":
                raise ValueError(
                    f"case {case_id} claims replaces_case_id '{replaces}' but that case's current "
                    f"version {prior_current.get('case_version')} is "
                    f"{prior_current.get('status')!r}; it must be 'WITHDRAWN'"
                )

    orders_by_id: Dict[str, List[dict]] = {}
    for key, row in orders.items():
        expected = _order_key(row.get("design_order_id"), row.get("design_order_version"))
        if key != expected:
            raise ValueError(
                f"design_orders['{key}'] is stored under the wrong key; it must be '{expected}'"
            )
        orders_by_id.setdefault(row.get("design_order_id"), []).append(row)

    for order_id, rows in orders_by_id.items():
        _chain_versions(rows, "design_order_version", "supersedes_version", f"design order {order_id}")
        ordered = sorted(rows, key=lambda r: r.get("design_order_version") or 0)
        first = ordered[0]
        if first.get("status") != "ORDERED" or first.get("revision_reason") != "INITIAL":
            raise ValueError(
                f"design order {order_id} version 1 must be ORDERED with revision_reason 'INITIAL', "
                f"not {first.get('status')!r}/{first.get('revision_reason')!r}"
            )
        reference = (
            first.get("case_id"),
            first.get("case_version"),
            first.get("material"),
            first.get("shade"),
            first.get("units"),
            first.get("requested_at"),
        )
        for row in ordered:
            case_row = cases.get(_case_key(row.get("case_id"), row.get("case_version")))
            if case_row is None:
                raise ValueError(
                    f"design order {order_id} version {row.get('design_order_version')} references "
                    f"case {row.get('case_id')} version {row.get('case_version')} which was never imported"
                )
            if (row.get("material"), row.get("shade"), row.get("units")) != (
                case_row.get("material"), case_row.get("shade"), case_row.get("units")
            ):
                raise ValueError(
                    f"design order {order_id} version {row.get('design_order_version')} copies "
                    f"{row.get('material')!r}/{row.get('shade')!r}/{row.get('units')!r} but case "
                    f"{case_row.get('case_id')} version {case_row.get('case_version')} prescribes "
                    f"{case_row.get('material')!r}/{case_row.get('shade')!r}/{case_row.get('units')!r}"
                )
            if row.get("lab_id") != LAB_ID:
                raise ValueError(
                    f"design order {order_id} version {row.get('design_order_version')} must carry "
                    f"lab_id '{LAB_ID}', not {row.get('lab_id')!r}"
                )
            if row.get("design_order_version", 0) > 1 and row.get("revision_reason") not in REVISION_REASONS_LATER:
                raise ValueError(
                    f"design order {order_id} version {row.get('design_order_version')} must carry "
                    f"revision_reason one of {', '.join(REVISION_REASONS_LATER)}, "
                    f"not {row.get('revision_reason')!r}"
                )
        for row in ordered[1:]:
            seen = (row.get("case_id"), row.get("case_version"), row.get("material"),
                    row.get("shade"), row.get("units"), row.get("requested_at"))
            if seen != reference:
                raise ValueError(
                    f"design order {order_id} version {row.get('design_order_version')} changes the "
                    "case reference or the prescription copies; a case version change needs a "
                    "CANCELLED version and a new design_order_id"
                )

    files_by_id: Dict[str, List[dict]] = {}
    for key, row in files.items():
        expected = _file_key(row.get("design_file_id"), row.get("design_file_version"))
        if key != expected:
            raise ValueError(
                f"design_files['{key}'] is stored under the wrong key; it must be '{expected}'"
            )
        files_by_id.setdefault(row.get("design_file_id"), []).append(row)

    for file_id, rows in files_by_id.items():
        _chain_versions(rows, "design_file_version", "supersedes_version", f"design file {file_id}")
        ordered = sorted(rows, key=lambda r: r.get("design_file_version") or 0)
        if ordered[0].get("status") != "DESIGNED":
            raise ValueError(
                f"design file {file_id} version 1 must carry status 'DESIGNED', "
                f"not {ordered[0].get('status')!r}"
            )
        for row in ordered:
            order_row = orders.get(_order_key(row.get("design_order_id"), row.get("design_order_version")))
            if order_row is None:
                raise ValueError(
                    f"design file {file_id} version {row.get('design_file_version')} references design "
                    f"order {row.get('design_order_id')} version {row.get('design_order_version')} "
                    "which was never exported"
                )
            if (row.get("case_id"), row.get("case_version")) != (
                order_row.get("case_id"), order_row.get("case_version")
            ):
                raise ValueError(
                    f"design file {file_id} version {row.get('design_file_version')} references case "
                    f"{row.get('case_id')} version {row.get('case_version')} but design order "
                    f"{order_row.get('design_order_id')} version {order_row.get('design_order_version')} "
                    f"serves case {order_row.get('case_id')} version {order_row.get('case_version')}"
                )
        for row in ordered[1:]:
            if row.get("status") != "REVISED":
                raise ValueError(
                    f"design file {file_id} version {row.get('design_file_version')} must carry status "
                    f"'REVISED', not {row.get('status')!r}"
                )

    for key, row in prods.items():
        expected = _production_key(
            row.get("case_id"), row.get("case_version"),
            row.get("design_file_id"), row.get("design_file_version"),
        )
        if key != expected:
            raise ValueError(
                f"production_records['{key}'] is stored under the wrong key; it must be '{expected}'"
            )
        if cases.get(_case_key(row.get("case_id"), row.get("case_version"))) is None:
            raise ValueError(
                f"production record {row.get('production_id')} references case {row.get('case_id')} "
                f"version {row.get('case_version')} which was never imported"
            )
        if files.get(_file_key(row.get("design_file_id"), row.get("design_file_version"))) is None:
            raise ValueError(
                f"production record {row.get('production_id')} references design file "
                f"{row.get('design_file_id')} version {row.get('design_file_version')} which was never imported"
            )
        active = [s.get("stage") for s in (row.get("stages") or []) if not s.get("voided")]
        if active != list(STAGE_SEQUENCE[: len(active)]) or len(active) > 3:
            raise ValueError(
                f"production record {row.get('production_id')} has active stages {active}; accepted "
                f"order is {', '.join(STAGE_SEQUENCE)} with no repeats"
            )
        expected_release = None
        if active and active[-1] == "QUALITY_RELEASE":
            releases = [
                s.get("stage_at") for s in (row.get("stages") or [])
                if s.get("stage") == "QUALITY_RELEASE" and not s.get("voided")
            ]
            expected_release = releases[-1]
        if row.get("released_at") != expected_release:
            raise ValueError(
                f"production record {row.get('production_id')} must report released_at="
                f"{expected_release!r} for its active stages, not {row.get('released_at')!r}"
            )

    ships_by_id: Dict[str, List[dict]] = {}
    for key, row in ships.items():
        expected = _shipment_key(row.get("shipment_request_id"), row.get("shipment_request_version"))
        if key != expected:
            raise ValueError(
                f"shipment_requests['{key}'] is stored under the wrong key; it must be '{expected}'"
            )
        ships_by_id.setdefault(row.get("shipment_request_id"), []).append(row)

    order_ids = set(ships_by_id)
    seals: Dict[str, str] = {}
    for request_id in sorted(order_ids):
        rows = ships_by_id[request_id]
        _chain_versions(rows, "shipment_request_version", "supersedes_version", f"shipment request {request_id}")
        ordered = sorted(rows, key=lambda r: r.get("shipment_request_version") or 0)
        first = ordered[0]
        if first.get("status") != "READY":
            raise ValueError(
                f"shipment request {request_id} version 1 must carry status 'READY', "
                f"not {first.get('status')!r}"
            )
        reference = (
            first.get("case_id"), first.get("case_version"),
            first.get("practice_id"), first.get("site_id"), first.get("lab_id"),
        )
        for row in ordered:
            case_row = cases.get(_case_key(row.get("case_id"), row.get("case_version")))
            if case_row is None:
                raise ValueError(
                    f"shipment request {request_id} version {row.get('shipment_request_version')} "
                    f"references case {row.get('case_id')} version {row.get('case_version')} "
                    "which was never imported"
                )
            if (row.get("practice_id"), row.get("site_id")) != (
                case_row.get("practice_id"), case_row.get("site_id")
            ):
                raise ValueError(
                    f"shipment request {request_id} version {row.get('shipment_request_version')} copies "
                    f"{row.get('practice_id')!r}/{row.get('site_id')!r} but case {case_row.get('case_id')} "
                    f"version {case_row.get('case_version')} names "
                    f"{case_row.get('practice_id')!r}/{case_row.get('site_id')!r}"
                )
        for row in ordered[1:]:
            seen = (row.get("case_id"), row.get("case_version"),
                    row.get("practice_id"), row.get("site_id"), row.get("lab_id"))
            if seen != reference:
                raise ValueError(
                    f"shipment request {request_id} version {row.get('shipment_request_version')} "
                    "changes case_id, case_version or site_id; cancel it and issue a new "
                    "shipment_request_id instead"
                )
        current = ordered[-1]
        if current.get("status") != "CANCELLED":
            seal = current.get("custody_seal")
            if seal in seals:
                raise ValueError(
                    f"custody_seal '{seal}' is used by non-cancelled shipment request "
                    f"'{seals[seal]}' and cannot be reused by '{request_id}'"
                )
            seals[seal] = request_id


# --------------------------------------------------------------------------------------
# Wire serialisation helpers
# --------------------------------------------------------------------------------------

_CASE_WIRE_FIELDS = (
    "case_id", "case_version", "supersedes_version", "replaces_case_id", "status",
    "practice_id", "site_id", "patient_ref", "tooth_number", "restoration_type",
    "material", "shade", "units", "due_date", "submitted_at",
)

_ORDER_WIRE_FIELDS = (
    "design_order_id", "design_order_version", "supersedes_version", "status",
    "revision_reason", "case_id", "case_version", "lab_id", "material", "shade",
    "units", "design_due_date", "requested_at",
)

_FILE_WIRE_FIELDS = (
    "design_file_id", "design_file_version", "supersedes_version", "status",
    "design_order_id", "design_order_version", "case_id", "case_version", "studio_id",
    "file_format", "design_units", "designed_at",
)

_SHIPMENT_WIRE_FIELDS = (
    "shipment_request_id", "shipment_request_version", "supersedes_version", "status",
    "case_id", "case_version", "lab_id", "practice_id", "site_id", "package_count",
    "declared_value_usd", "custody_seal", "ready_at", "delivery_due_date",
)


def _wire(row, fields) -> dict:
    return {name: getattr(row, name) for name in fields}


def _stage_view(stage: ProductionStage) -> dict:
    return {
        "stage": stage.stage,
        "stage_at": stage.stage_at,
        "operator_ref": stage.operator_ref,
        "equipment_id": stage.equipment_id,
        "material_lot": stage.material_lot,
        "recorded_at": stage.recorded_at,
        "voided": stage.voided,
        "void_reason": stage.void_reason,
        "voided_at": stage.voided_at,
    }


def _production_view(record: ProductionRecord) -> dict:
    return {
        "production_id": record.production_id,
        "case_id": record.case_id,
        "case_version": record.case_version,
        "design_file_id": record.design_file_id,
        "design_file_version": record.design_file_version,
        "material": record.material,
        "shade": record.shade,
        "units": record.units,
        "released_at": record.released_at,
        "stages": [_stage_view(s) for s in record.stages],
    }


# --------------------------------------------------------------------------------------
# Environment
# --------------------------------------------------------------------------------------


class StoneArchDentalLab:
    """StoneArch Dental Lab (LAB-003) case-manager production workspace."""

    def __init__(self, config: dict):
        self.config = StoneArchDentalLabModel(**config)

    # ---------------------------------------------------------------- infrastructure

    def _now_dt(self) -> datetime:
        return _parse_ts(self.config.current_time, "current_time")

    def _now(self) -> str:
        return _fmt_utc(self._now_dt())

    def _install(self, candidate: StoneArchDentalLabModel) -> None:
        dumped = candidate.model_dump()
        self.config = StoneArchDentalLabModel(**dumped)

    # ---------------------------------------------------------------- lookups

    def _case_rows(self, case_id: str) -> List[CaseWorkOrder]:
        return [r for r in self.config.case_work_orders.values() if r.case_id == case_id]

    def _get_case(self, case_id: str, case_version: int) -> Optional[CaseWorkOrder]:
        return self.config.case_work_orders.get(_case_key(case_id, case_version))

    def _current_case(self, case_id: str) -> Optional[CaseWorkOrder]:
        rows = self._case_rows(case_id)
        if not rows:
            return None
        return max(rows, key=lambda r: r.case_version)

    def _order_rows(self, design_order_id: str) -> List[DesignOrder]:
        return [r for r in self.config.design_orders.values() if r.design_order_id == design_order_id]

    def _get_order(self, design_order_id: str, version: int) -> Optional[DesignOrder]:
        return self.config.design_orders.get(_order_key(design_order_id, version))

    def _current_order(self, design_order_id: str) -> Optional[DesignOrder]:
        rows = self._order_rows(design_order_id)
        if not rows:
            return None
        return max(rows, key=lambda r: r.design_order_version)

    def _file_rows(self, design_file_id: str) -> List[DesignFile]:
        return [r for r in self.config.design_files.values() if r.design_file_id == design_file_id]

    def _get_file(self, design_file_id: str, version: int) -> Optional[DesignFile]:
        return self.config.design_files.get(_file_key(design_file_id, version))

    def _current_file(self, design_file_id: str) -> Optional[DesignFile]:
        rows = self._file_rows(design_file_id)
        if not rows:
            return None
        return max(rows, key=lambda r: r.design_file_version)

    def _shipment_rows(self, shipment_request_id: str) -> List[ShipmentRequest]:
        return [r for r in self.config.shipment_requests.values()
                if r.shipment_request_id == shipment_request_id]

    def _current_shipment(self, shipment_request_id: str) -> Optional[ShipmentRequest]:
        rows = self._shipment_rows(shipment_request_id)
        if not rows:
            return None
        return max(rows, key=lambda r: r.shipment_request_version)

    def _open_order_for(self, case_id: str, case_version: int) -> Optional[DesignOrder]:
        for order_id in sorted({r.design_order_id for r in self.config.design_orders.values()}):
            current = self._current_order(order_id)
            if current is None or current.status == "CANCELLED":
                continue
            if current.case_id == case_id and current.case_version == case_version:
                return current
        return None

    def _open_shipment_for(self, case_id: str, case_version: int) -> Optional[ShipmentRequest]:
        for request_id in sorted({r.shipment_request_id for r in self.config.shipment_requests.values()}):
            current = self._current_shipment(request_id)
            if current is None or current.status == "CANCELLED":
                continue
            if current.case_id == case_id and current.case_version == case_version:
                return current
        return None

    def _seal_in_use(self, seal: str, exclude_request_id: Optional[str]) -> Optional[str]:
        for request_id in sorted({r.shipment_request_id for r in self.config.shipment_requests.values()}):
            if request_id == exclude_request_id:
                continue
            current = self._current_shipment(request_id)
            if current is None or current.status == "CANCELLED":
                continue
            if current.custody_seal == seal:
                return request_id
        return None

    def _next_identifier(self, kind: str) -> tuple:
        year = self._now_dt().year
        if kind == "design_order":
            prefix, seq, existing = "DES", self.config.design_order_seq, {
                r.design_order_id for r in self.config.design_orders.values()}
        elif kind == "shipment_request":
            prefix, seq, existing = "SHPREQ", self.config.shipment_request_seq, {
                r.shipment_request_id for r in self.config.shipment_requests.values()}
        else:
            prefix, seq, existing = "PROD", self.config.production_seq, {
                r.production_id for r in self.config.production_records.values()}
        while True:
            seq += 1
            candidate = f"{prefix}-{year}-{seq:04d}"
            if candidate not in existing:
                return candidate, seq

    # ---------------------------------------------------------------- gates

    def _require_current_case(self, case_id: str, case_version: int) -> CaseWorkOrder:
        row = self._get_case(case_id, case_version)
        if row is None:
            raise _Refusal(
                "UNKNOWN_REFERENCE",
                f"case {case_id} version {case_version} was never imported; "
                "use list_case_work_orders to find a stored case version",
                "case_id",
            )
        current = self._current_case(case_id)
        if current is None or current.case_version != case_version:
            raise _Refusal(
                "CASE_NOT_CURRENT",
                f"case {case_id} version {case_version} is not current; the current version is "
                f"{current.case_version if current else 'unknown'}",
                "case_version",
            )
        if row.status == "WITHDRAWN":
            raise _Refusal(
                "CASE_WITHDRAWN",
                f"case {case_id} version {case_version} is WITHDRAWN; the practice must reissue "
                f"under a new case_id naming {case_id} in replaces_case_id",
                "case_id",
            )
        return row

    def _release_for_case(self, case_id: str, case_version: int) -> Optional[tuple]:
        """Latest standing quality release for a case version, as (datetime, record)."""
        best: Optional[tuple] = None
        for record in self.config.production_records.values():
            if record.case_id != case_id or record.case_version != case_version:
                continue
            active = [s for s in record.stages if s.stage == "QUALITY_RELEASE" and not s.voided]
            if not active or record.released_at is None:
                continue
            design_file = self._get_file(record.design_file_id, record.design_file_version)
            if design_file is None:
                continue
            current_file = self._current_file(design_file.design_file_id)
            if current_file is None or current_file.design_file_version != design_file.design_file_version:
                continue
            if design_file.review_outcome != "ACCEPTED":
                continue
            order = self._get_order(design_file.design_order_id, design_file.design_order_version)
            if order is None:
                continue
            current_order = self._current_order(order.design_order_id)
            if current_order is None or current_order.status == "CANCELLED":
                continue
            if current_order.design_order_version != order.design_order_version:
                continue
            if design_file.case_id != case_id or design_file.case_version != case_version:
                continue
            if design_file.design_units != order.units:
                continue
            release_dt = _parse_ts(record.released_at, "released_at")
            if best is None or release_dt > best[0]:
                best = (release_dt, record)
        return best

    # ================================================================== tools

    @tool
    def import_case_work_order(
        self,
        case_id: str,
        case_version: int,
        supersedes_version: Optional[int],
        replaces_case_id: Optional[str],
        status: CaseStatus,
        practice_id: str,
        site_id: str,
        patient_ref: str,
        tooth_number: int,
        restoration_type: RestorationType,
        material: MaterialType,
        shade: ShadeType,
        units: int,
        due_date: str,
        submitted_at: str,
    ) -> dict:
        """Import one complete case work order wire version from Riverview Dental.

        Stores the payload exactly as received under (case_id, case_version); the highest
        stored version of a case_id becomes current and a WITHDRAWN version is terminal.
        Nothing is written when the version chain, the immutable patient/tooth fields or
        any wire value is invalid, and an exact repeat is refused.

        Args:
            case_id: Practice-assigned case identifier from the wire, e.g. CASE-2026-0412.
            case_version: Version counter; 1 for a first issue or reissue, +1 per correction.
            supersedes_version: Immediately prior case_version of the same case_id; null only for version 1.
            replaces_case_id: Withdrawn case_id this record reissues; null unless a reissue.
            status: SUBMITTED, CORRECTED or WITHDRAWN.
            practice_id: Prescribing practice; must be PRAC-014.
            site_id: Practice delivery site; must be SITE-02.
            patient_ref: Pseudonymous practice patient reference, e.g. PAT-88213; immutable under a case_id.
            tooth_number: Universal tooth number 1-32; immutable under a case_id.
            restoration_type: CROWN, BRIDGE, VENEER or ONLAY.
            material: ZIRCONIA, LITHIUM_DISILICATE, PFM or HYBRID_CERAMIC.
            shade: One of A1, A2, A3, A3_5, B1, B2, C1, C2, D2.
            units: Restoration-unit count, positive.
            due_date: Practice due date as YYYY-MM-DD in America/Chicago.
            submitted_at: Practice submission instant, ISO 8601 UTC; unchanged across corrections.

        Returns:
            The stored wire record with exactly the received keys, or an error envelope
            carrying code, message and field when the version is refused.
        """
        try:
            _as_text(case_id, "case_id")
            _as_int(case_version, "case_version", 1)
            if _get_key_duplicate := self.config.case_work_orders.get(_case_key(case_id, case_version)):
                stored = _wire(_get_key_duplicate, _CASE_WIRE_FIELDS)
                delivered = {
                    "case_id": case_id,
                    "case_version": case_version,
                    "supersedes_version": supersedes_version,
                    "replaces_case_id": replaces_case_id,
                    "status": status,
                    "practice_id": practice_id,
                    "site_id": site_id,
                    "patient_ref": patient_ref,
                    "tooth_number": tooth_number,
                    "restoration_type": restoration_type,
                    "material": material,
                    "shade": shade,
                    "units": units,
                    "due_date": due_date,
                    "submitted_at": submitted_at,
                }
                if stored == delivered:
                    raise _Refusal(
                        "DUPLICATE_RECORD",
                        f"case {case_id} version {case_version} is already imported; no write occurred",
                        "case_version",
                    )
                differing = sorted(k for k in delivered if stored.get(k) != delivered.get(k))
                raise _Refusal(
                    "VERSION_CONFLICT",
                    f"case {case_id} version {case_version} is already imported with different "
                    f"values for {', '.join(differing)}; a correction needs a new case_version",
                    differing[0] if differing else "case_version",
                )

            _as_enum(status, "status", CASE_STATUSES)
            _as_enum(restoration_type, "restoration_type",
                     ("CROWN", "BRIDGE", "VENEER", "ONLAY"))
            _as_enum(material, "material",
                     ("ZIRCONIA", "LITHIUM_DISILICATE", "PFM", "HYBRID_CERAMIC"))
            _as_enum(shade, "shade", ("A1", "A2", "A3", "A3_5", "B1", "B2", "C1", "C2", "D2"))
            _as_text(practice_id, "practice_id")
            _as_text(site_id, "site_id")
            _as_text(patient_ref, "patient_ref")
            _as_int(tooth_number, "tooth_number", 1)
            if tooth_number > 32:
                raise _Refusal("INVALID_FIELD", "tooth_number must be a Universal number 1-32", "tooth_number")
            _as_int(units, "units", 1)
            _parse_date(due_date, "due_date")
            submitted_dt = _parse_ts(submitted_at, "submitted_at")
            if submitted_dt > self._now_dt():
                raise _Refusal(
                    "INVALID_FIELD",
                    "submitted_at cannot be later than the current time in the lab workspace",
                    "submitted_at",
                )
            supersedes = _as_optional_int(supersedes_version, "supersedes_version", 1)
            if replaces_case_id is not None:
                _as_text(replaces_case_id, "replaces_case_id")

            _require_party = self.config.network_parties.get(practice_id)
            if _require_party is None or _require_party.kind != "PRACTICE":
                raise _Refusal(
                    "UNKNOWN_REFERENCE",
                    f"practice_id '{practice_id}' is not a known practice; accepted value is PRAC-014",
                    "practice_id",
                )
            _require_site = self.config.network_parties.get(site_id)
            if _require_site is None or _require_site.kind != "SITE":
                raise _Refusal(
                    "UNKNOWN_REFERENCE",
                    f"site_id '{site_id}' is not a known delivery site; accepted value is SITE-02",
                    "site_id",
                )

            existing = self._case_rows(case_id)
            if any(r.status == "WITHDRAWN" for r in existing):
                raise _Refusal(
                    "CASE_WITHDRAWN",
                    f"case {case_id} already has a WITHDRAWN version, which is terminal; the practice "
                    f"must reissue under a new case_id naming {case_id} in replaces_case_id",
                    "case_id",
                )

            current = max(existing, key=lambda r: r.case_version) if existing else None
            current_version = current.case_version if current else 0
            if case_version > current_version + 1:
                raise _Refusal(
                    "MISSING_PREDECESSOR",
                    f"case {case_id} version {case_version} skips versions; the next accepted version "
                    f"is {current_version + 1}",
                    "case_version",
                )
            predecessor = self._get_case(case_id, case_version - 1) if case_version > 1 else None
            if case_version > 1 and predecessor is None:
                raise _Refusal(
                    "MISSING_PREDECESSOR",
                    f"case {case_id} version {case_version} requires version {case_version - 1} to be "
                    "imported first",
                    "case_version",
                )

            if case_version == 1:
                if status != "SUBMITTED":
                    raise _Refusal(
                        "INVALID_VERSION_CHAIN",
                        f"case {case_id} version 1 must carry status SUBMITTED, not {status}",
                        "status",
                    )
                if supersedes is not None:
                    raise _Refusal(
                        "INVALID_VERSION_CHAIN",
                        f"case {case_id} version 1 must carry supersedes_version null",
                        "supersedes_version",
                    )
                if replaces_case_id is not None:
                    replaced = self._case_rows(replaces_case_id)
                    replaced_current = (
                        max(replaced, key=lambda r: r.case_version) if replaced else None
                    )
                    if replaced_current is None or replaced_current.status != "WITHDRAWN":
                        raise _Refusal(
                            "INVALID_VERSION_CHAIN",
                            f"replaces_case_id '{replaces_case_id}' must name an existing case whose "
                            "current version is WITHDRAWN",
                            "replaces_case_id",
                        )
            else:
                if supersedes != case_version - 1:
                    raise _Refusal(
                        "INVALID_VERSION_CHAIN",
                        f"case {case_id} version {case_version} must carry supersedes_version "
                        f"{case_version - 1}",
                        "supersedes_version",
                    )
                if status not in ("CORRECTED", "WITHDRAWN"):
                    raise _Refusal(
                        "INVALID_VERSION_CHAIN",
                        f"case {case_id} version {case_version} must carry status CORRECTED or "
                        f"WITHDRAWN, not {status}",
                        "status",
                    )
                if predecessor is not None and predecessor.status == "WITHDRAWN":
                    raise _Refusal(
                        "INVALID_VERSION_CHAIN",
                        f"case {case_id} version {case_version} follows a WITHDRAWN version; that case "
                        "is terminal and must be reissued under a new case_id",
                        "case_version",
                    )
                for field_name, delivered in (
                    ("practice_id", practice_id),
                    ("site_id", site_id),
                    ("patient_ref", patient_ref),
                    ("tooth_number", tooth_number),
                    ("submitted_at", submitted_at),
                ):
                    stored_value = getattr(predecessor, field_name)
                    if stored_value != delivered:
                        raise _Refusal(
                            "IMMUTABLE_FIELD_CHANGE",
                            f"case {case_id} version {case_version} changes {field_name} from "
                            f"{stored_value!r} to {delivered!r}; a wrong patient_ref or tooth_number "
                            f"needs a WITHDRAWN version of {case_id} plus a new case_id naming it in "
                            "replaces_case_id",
                            field_name,
                        )

            row = CaseWorkOrder(
                case_id=case_id,
                case_version=case_version,
                supersedes_version=supersedes,
                replaces_case_id=replaces_case_id,
                status=status,
                practice_id=practice_id,
                site_id=site_id,
                patient_ref=patient_ref,
                tooth_number=tooth_number,
                restoration_type=restoration_type,
                material=material,
                shade=shade,
                units=units,
                due_date=due_date,
                submitted_at=submitted_at,
                received_at=self._now(),
                accepted_for_design=False,
                accepted_at=None,
            )
            candidate = self.config.model_copy(deep=True)
            candidate.case_work_orders[_case_key(case_id, case_version)] = row
            self._install(candidate)
            return _wire(row, _CASE_WIRE_FIELDS)
        except _Refusal as refusal:
            return refusal.as_response()

    @tool
    def accept_case_for_design(self, case_id: str, case_version: int) -> dict:
        """Release one exact current case version to design work.

        Only the current version of a stored, non-WITHDRAWN case may be released, and the
        release is recorded on that version alone so every new case_version must be
        accepted again. Re-accepting an already accepted version returns the existing
        acceptance without writing.

        Args:
            case_id: Case identifier, from list_case_work_orders or an import result.
            case_version: Exact case version to release; must be the current version.

        Returns:
            The acceptance view with case_id, case_version, status, accepted_for_design,
            accepted_at and is_current.
        """
        try:
            _as_text(case_id, "case_id")
            _as_int(case_version, "case_version", 1)
            case = self._get_case(case_id, case_version)
            if case is None:
                raise _Refusal(
                    "UNKNOWN_REFERENCE",
                    f"case {case_id} version {case_version} was never imported; "
                    "use list_case_work_orders to find a stored case version",
                    "case_id",
                )
            current = self._current_case(case_id)
            if current is None or current.case_version != case_version:
                raise _Refusal(
                    "STALE_CASE_VERSION",
                    f"case {case_id} version {case_version} is not current; the current version is "
                    f"{current.case_version if current else 'unknown'}",
                    "case_version",
                )
            if case.status == "WITHDRAWN":
                raise _Refusal(
                    "CASE_WITHDRAWN",
                    f"case {case_id} version {case_version} is WITHDRAWN and cannot be released to design",
                    "case_id",
                )
            if not case.accepted_for_design:
                candidate = self.config.model_copy(deep=True)
                stored = candidate.case_work_orders[_case_key(case_id, case_version)]
                stored.accepted_for_design = True
                stored.accepted_at = self._now()
                self._install(candidate)
                case = self.config.case_work_orders[_case_key(case_id, case_version)]
            return {
                "case_id": case.case_id,
                "case_version": case.case_version,
                "status": case.status,
                "accepted_for_design": case.accepted_for_design,
                "accepted_at": case.accepted_at,
                "is_current": True,
            }
        except _Refusal as refusal:
            return refusal.as_response()

    @tool
    def export_design_order(
        self,
        status: DesignOrderStatus,
        case_id: str,
        case_version: int,
        design_due_date: str,
        revision_reason: RevisionReason,
        design_order_id: Optional[str] = None,
    ) -> dict:
        """Create, correct or cancel a versioned design order wire to NorthLoop Dental Studio.

        Omit design_order_id to create a new ORDERED v1 for a current, accepted case
        version; supply it to emit a CORRECTED or terminal CANCELLED version. Material,
        shade and units are always copied from the referenced case version, and case_id /
        case_version can never change under one design_order_id — a case version change
        means cancelling this order and exporting a new design_order_id.

        Args:
            status: ORDERED (new order only), CORRECTED or CANCELLED.
            case_id: Case the design work is for; must equal the stored case_id when correcting or cancelling.
            case_version: Case version the design work is for; must equal the stored case_version when correcting or cancelling.
            design_due_date: Design due date as YYYY-MM-DD in America/Chicago; retransmitted on every version.
            revision_reason: INITIAL only on a new order; FIT, MARGIN, SHADE or OTHER on every later version.
            design_order_id: Existing order to correct or cancel, from list_design_orders; omit to create.

        Returns:
            The emitted design-order wire record with exactly the wire keys, or an error
            envelope carrying code, message and field.
        """
        try:
            _as_text(case_id, "case_id")
            _as_int(case_version, "case_version", 1)
            _parse_date(design_due_date, "design_due_date")

            if design_order_id is None:
                if status != "ORDERED":
                    raise _Refusal(
                        "INVALID_FIELD",
                        "a new design order must be exported with status ORDERED",
                        "status",
                    )
                if revision_reason != "INITIAL":
                    raise _Refusal(
                        "INVALID_FIELD",
                        "a new design order must carry revision_reason INITIAL",
                        "revision_reason",
                    )
                case = self._get_case(case_id, case_version)
                if case is None:
                    raise _Refusal(
                        "UNKNOWN_REFERENCE",
                        f"case {case_id} version {case_version} was never imported",
                        "case_id",
                    )
                self._require_current_case(case_id, case_version)
                if not case.accepted_for_design:
                    raise _Refusal(
                        "CASE_NOT_ACCEPTED",
                        f"case {case_id} version {case_version} has not been released to design; call "
                        "accept_case_for_design first",
                        "case_version",
                    )
                existing = self._open_order_for(case_id, case_version)
                if existing is not None:
                    raise _Refusal(
                        "ORDER_ALREADY_EXISTS",
                        f"design order {existing.design_order_id} version "
                        f"{existing.design_order_version} already serves case {case_id} version "
                        f"{case_version}; cancel it before exporting a replacement",
                        "case_id",
                    )
                new_id, seq = self._next_identifier("design_order")
                row = DesignOrder(
                    design_order_id=new_id,
                    design_order_version=1,
                    supersedes_version=None,
                    status="ORDERED",
                    revision_reason="INITIAL",
                    case_id=case.case_id,
                    case_version=case.case_version,
                    lab_id=LAB_ID,
                    material=case.material,
                    shade=case.shade,
                    units=case.units,
                    design_due_date=design_due_date,
                    requested_at=self._now(),
                )
                candidate = self.config.model_copy(deep=True)
                candidate.design_orders[_order_key(new_id, 1)] = row
                candidate.design_order_seq = seq
                self._install(candidate)
                return _wire(row, _ORDER_WIRE_FIELDS)

            _as_text(design_order_id, "design_order_id")
            current = self._current_order(design_order_id)
            if current is None:
                raise _Refusal(
                    "UNKNOWN_REFERENCE",
                    f"design order '{design_order_id}' was never exported; use list_design_orders",
                    "design_order_id",
                )
            if current.status == "CANCELLED":
                raise _Refusal(
                    "DESIGN_ORDER_TERMINAL",
                    f"design order {design_order_id} is CANCELLED at version "
                    f"{current.design_order_version}; issue a new design_order_id instead",
                    "design_order_id",
                )
            if case_id != current.case_id or case_version != current.case_version:
                raise _Refusal(
                    "CASE_REFERENCE_CHANGE",
                    f"design order {design_order_id} serves case {current.case_id} version "
                    f"{current.case_version}; cancel it and export a new design_order_id for case "
                    f"{case_id} version {case_version}",
                    "case_version",
                )
            if status not in ("CORRECTED", "CANCELLED"):
                raise _Refusal(
                    "INVALID_FIELD",
                    "an existing design order can only be exported with status CORRECTED or CANCELLED",
                    "status",
                )
            if revision_reason not in REVISION_REASONS_LATER:
                raise _Refusal(
                    "INVALID_FIELD",
                    "a later design-order version must carry revision_reason FIT, MARGIN, SHADE or OTHER",
                    "revision_reason",
                )
            if status == "CORRECTED":
                self._require_current_case(case_id, case_version)
                case = self._get_case(case_id, case_version)
                if case is None or not case.accepted_for_design:
                    raise _Refusal(
                        "CASE_NOT_ACCEPTED",
                        f"case {case_id} version {case_version} has not been released to design; call "
                        "accept_case_for_design first",
                        "case_version",
                    )
            row = DesignOrder(
                design_order_id=current.design_order_id,
                design_order_version=current.design_order_version + 1,
                supersedes_version=current.design_order_version,
                status=status,
                revision_reason=revision_reason,
                case_id=current.case_id,
                case_version=current.case_version,
                lab_id=current.lab_id,
                material=current.material,
                shade=current.shade,
                units=current.units,
                design_due_date=design_due_date,
                requested_at=current.requested_at,
            )
            candidate = self.config.model_copy(deep=True)
            candidate.design_orders[_order_key(row.design_order_id, row.design_order_version)] = row
            self._install(candidate)
            return _wire(row, _ORDER_WIRE_FIELDS)
        except _Refusal as refusal:
            return refusal.as_response()

    @tool
    def import_design_file(
        self,
        design_file_id: str,
        design_file_version: int,
        supersedes_version: Optional[int],
        status: DesignFileStatus,
        design_order_id: str,
        design_order_version: int,
        case_id: str,
        case_version: int,
        studio_id: str,
        file_format: FileFormat,
        design_units: int,
        designed_at: str,
    ) -> dict:
        """Import one complete digital design file wire version from NorthLoop Dental Studio.

        The payload is stored exactly as received; the highest design_file_version of an id
        becomes current and a new version carries no review, which clears any earlier
        acceptance. A file referencing a stale or cancelled design-order version is still
        retained for audit; usability is decided by review_design_file.

        Args:
            design_file_id: Studio-assigned design file identifier, e.g. DF-2026-0171; the same ID carries every revision.
            design_file_version: Version counter; 1 for the first design, +1 per revision.
            supersedes_version: Immediately prior design_file_version of the same id; null only for version 1.
            status: DESIGNED for version 1, REVISED for every later version.
            design_order_id: Design order this file answers; must be a stored order.
            design_order_version: Design-order version answered; must be a stored version of that order.
            case_id: Case the file was designed for; must match the referenced design-order version.
            case_version: Case version the file was designed for; must match the referenced design-order version.
            studio_id: Producing studio; must be STUDIO-007.
            file_format: STL or PLY.
            design_units: Units the studio designed, positive; must equal the order's units to be usable.
            designed_at: Design event instant, ISO 8601 UTC.

        Returns:
            The stored wire record with exactly the received keys, or an error envelope
            carrying code, message and field.
        """
        try:
            _as_text(design_file_id, "design_file_id")
            _as_int(design_file_version, "design_file_version", 1)
            stored_row = self.config.design_files.get(_file_key(design_file_id, design_file_version))
            if stored_row is not None:
                stored = _wire(stored_row, _FILE_WIRE_FIELDS)
                delivered = {
                    "design_file_id": design_file_id,
                    "design_file_version": design_file_version,
                    "supersedes_version": supersedes_version,
                    "status": status,
                    "design_order_id": design_order_id,
                    "design_order_version": design_order_version,
                    "case_id": case_id,
                    "case_version": case_version,
                    "studio_id": studio_id,
                    "file_format": file_format,
                    "design_units": design_units,
                    "designed_at": designed_at,
                }
                if stored == delivered:
                    raise _Refusal(
                        "DUPLICATE_RECORD",
                        f"design file {design_file_id} version {design_file_version} is already "
                        "imported; no write occurred",
                        "design_file_version",
                    )
                differing = sorted(k for k in delivered if stored.get(k) != delivered.get(k))
                raise _Refusal(
                    "VERSION_CONFLICT",
                    f"design file {design_file_id} version {design_file_version} is already imported "
                    f"with different values for {', '.join(differing)}; a revision needs a new "
                    "design_file_version",
                    differing[0] if differing else "design_file_version",
                )

            _as_enum(status, "status", DESIGN_FILE_STATUSES)
            _as_enum(file_format, "file_format", FILE_FORMATS)
            _as_text(design_order_id, "design_order_id")
            _as_int(design_order_version, "design_order_version", 1)
            _as_text(case_id, "case_id")
            _as_int(case_version, "case_version", 1)
            _as_text(studio_id, "studio_id")
            if studio_id != STUDIO_ID:
                raise _Refusal(
                    "INVALID_FIELD",
                    f"studio_id must be {STUDIO_ID}, not '{studio_id}'",
                    "studio_id",
                )
            _as_int(design_units, "design_units", 1)
            designed_dt = _parse_ts(designed_at, "designed_at")
            supersedes = _as_optional_int(supersedes_version, "supersedes_version", 1)

            order = self._get_order(design_order_id, design_order_version)
            if order is None:
                raise _Refusal(
                    "UNKNOWN_REFERENCE",
                    f"design order {design_order_id} version {design_order_version} was never exported; "
                    "use list_design_orders",
                    "design_order_id",
                )
            if order.case_id != case_id or order.case_version != case_version:
                raise _Refusal(
                    "INVALID_FIELD",
                    f"design order {design_order_id} version {design_order_version} serves case "
                    f"{order.case_id} version {order.case_version}, not case {case_id} version {case_version}",
                    "case_id",
                )

            predecessor = (
                self._get_file(design_file_id, design_file_version - 1)
                if design_file_version > 1 else None
            )
            if design_file_version == 1:
                if supersedes is not None:
                    raise _Refusal(
                        "INVALID_VERSION_CHAIN",
                        f"design file {design_file_id} version 1 must carry supersedes_version null",
                        "supersedes_version",
                    )
                if status != "DESIGNED":
                    raise _Refusal(
                        "INVALID_VERSION_CHAIN",
                        f"design file {design_file_id} version 1 must carry status DESIGNED, not {status}",
                        "status",
                    )
            else:
                if predecessor is None:
                    raise _Refusal(
                        "INVALID_VERSION_CHAIN",
                        f"design file {design_file_id} version {design_file_version} requires version "
                        f"{design_file_version - 1} to be imported first",
                        "design_file_version",
                    )
                if supersedes != design_file_version - 1:
                    raise _Refusal(
                        "INVALID_VERSION_CHAIN",
                        f"design file {design_file_id} version {design_file_version} must carry "
                        f"supersedes_version {design_file_version - 1}",
                        "supersedes_version",
                    )
                if status != "REVISED":
                    raise _Refusal(
                        "INVALID_VERSION_CHAIN",
                        f"design file {design_file_id} version {design_file_version} must carry status "
                        f"REVISED, not {status}",
                        "status",
                    )
                if predecessor.design_order_id != design_order_id:
                    raise _Refusal(
                        "INVALID_FIELD",
                        f"design file {design_file_id} version {design_file_version} answers design "
                        f"order {design_order_id} but its predecessor answers "
                        f"{predecessor.design_order_id}; a revision keeps the same design order",
                        "design_order_id",
                    )
                if design_order_version < predecessor.design_order_version:
                    raise _Refusal(
                        "INVALID_FIELD",
                        f"design file {design_file_id} version {design_file_version} answers design "
                        f"order version {design_order_version} which is earlier than its predecessor's "
                        f"{predecessor.design_order_version}",
                        "design_order_version",
                    )
                if designed_dt < _parse_ts(predecessor.designed_at, "designed_at"):
                    raise _Refusal(
                        "INVALID_TIME_ORDER",
                        f"designed_at {designed_at} is earlier than the predecessor design event "
                        f"{predecessor.designed_at}",
                        "designed_at",
                    )

            if designed_dt > self._now_dt():
                raise _Refusal(
                    "INVALID_TIME_ORDER",
                    "designed_at cannot be later than the current time in the lab workspace",
                    "designed_at",
                )
            if designed_dt < _parse_ts(order.requested_at, "requested_at"):
                raise _Refusal(
                    "INVALID_TIME_ORDER",
                    f"designed_at {designed_at} is earlier than design order {design_order_id} version "
                    f"{design_order_version} was requested at {order.requested_at}",
                    "designed_at",
                )

            row = DesignFile(
                design_file_id=design_file_id,
                design_file_version=design_file_version,
                supersedes_version=supersedes,
                status=status,
                design_order_id=design_order_id,
                design_order_version=design_order_version,
                case_id=case_id,
                case_version=case_version,
                studio_id=studio_id,
                file_format=file_format,
                design_units=design_units,
                designed_at=designed_at,
                received_at=self._now(),
                review_outcome=None,
                reviewed_at=None,
            )
            candidate = self.config.model_copy(deep=True)
            candidate.design_files[_file_key(design_file_id, design_file_version)] = row
            self._install(candidate)
            return _wire(row, _FILE_WIRE_FIELDS)
        except _Refusal as refusal:
            return refusal.as_response()

    @tool
    def review_design_file(
        self,
        design_file_id: str,
        design_file_version: int,
        outcome: ReviewOutcome,
    ) -> dict:
        """Record the lab's review of one exact design-file version.

        The file must be the current version of its id, answer the current non-cancelled
        design order and the current accepted case version, and be unreviewed. ACCEPTED
        additionally requires the designed unit count to equal the order's units and is
        the only verdict that unlocks milling; REVISION_REQUIRED blocks production until a
        corrected design order and a revised file arrive.

        Args:
            design_file_id: Design file identifier, from list_design_files.
            design_file_version: Exact file version being reviewed; must be the current version.
            outcome: ACCEPTED (releases to production) or REVISION_REQUIRED (blocks production).

        Returns:
            The reviewed design-file view with its wire identifiers, design_units, is_current
            and a review object holding outcome and reviewed_at.
        """
        try:
            _as_text(design_file_id, "design_file_id")
            _as_int(design_file_version, "design_file_version", 1)
            _as_enum(outcome, "outcome", REVIEW_OUTCOMES)
            design_file = self._get_file(design_file_id, design_file_version)
            if design_file is None:
                raise _Refusal(
                    "UNKNOWN_REFERENCE",
                    f"design file {design_file_id} version {design_file_version} was never imported; "
                    "use list_design_files",
                    "design_file_id",
                )
            current_file = self._current_file(design_file_id)
            if current_file is None or current_file.design_file_version != design_file_version:
                raise _Refusal(
                    "STALE_DESIGN_FILE",
                    f"design file {design_file_id} version {design_file_version} is not current; the "
                    f"current version is {current_file.design_file_version if current_file else 'unknown'}",
                    "design_file_version",
                )
            order = self._get_order(design_file.design_order_id, design_file.design_order_version)
            current_order = self._current_order(design_file.design_order_id)
            if order is None or current_order is None:
                raise _Refusal(
                    "STALE_DESIGN_ORDER",
                    f"design file {design_file_id} version {design_file_version} answers a design order "
                    "that was never exported",
                    "design_file_id",
                )
            if current_order.status == "CANCELLED" or (
                current_order.design_order_version != design_file.design_order_version
            ):
                raise _Refusal(
                    "STALE_DESIGN_ORDER",
                    f"design file {design_file_id} version {design_file_version} answers design order "
                    f"{design_file.design_order_id} version {design_file.design_order_version}, but the "
                    f"current order version is {current_order.design_order_version} with status "
                    f"{current_order.status}",
                    "design_order_version",
                )
            self._require_current_case(design_file.case_id, design_file.case_version)
            case = self._get_case(design_file.case_id, design_file.case_version)
            if case is None or not case.accepted_for_design:
                raise _Refusal(
                    "CASE_NOT_ACCEPTED",
                    f"case {design_file.case_id} version {design_file.case_version} has not been "
                    "released to design; call accept_case_for_design first",
                    "case_version",
                )
            if design_file.review_outcome is not None:
                raise _Refusal(
                    "REVIEW_EXISTS",
                    f"design file {design_file_id} version {design_file_version} was already reviewed "
                    f"as {design_file.review_outcome}; a new design_file_version is required to change "
                    "the verdict",
                    "design_file_version",
                )
            if outcome == "ACCEPTED" and design_file.design_units != order.units:
                raise _Refusal(
                    "DESIGN_UNITS_MISMATCH",
                    f"design file {design_file_id} version {design_file_version} designs "
                    f"{design_file.design_units} unit(s) but design order {order.design_order_id} "
                    f"version {order.design_order_version} calls for {order.units}; export a corrected "
                    "design order and import a revised design file",
                    "design_units",
                )
            candidate = self.config.model_copy(deep=True)
            stored = candidate.design_files[_file_key(design_file_id, design_file_version)]
            stored.review_outcome = outcome
            stored.reviewed_at = self._now()
            self._install(candidate)
            reviewed = self.config.design_files[_file_key(design_file_id, design_file_version)]
            return {
                "design_file_id": reviewed.design_file_id,
                "design_file_version": reviewed.design_file_version,
                "design_order_id": reviewed.design_order_id,
                "design_order_version": reviewed.design_order_version,
                "case_id": reviewed.case_id,
                "case_version": reviewed.case_version,
                "design_units": reviewed.design_units,
                "is_current": True,
                "review": {
                    "outcome": reviewed.review_outcome,
                    "reviewed_at": reviewed.reviewed_at,
                },
            }
        except _Refusal as refusal:
            return refusal.as_response()

    @tool
    def record_fabrication_stage(
        self,
        case_id: str,
        case_version: int,
        design_file_id: str,
        design_file_version: int,
        stage: StageName,
        stage_at: str,
        operator_ref: str,
        material_lot: Optional[str] = None,
        equipment_id: Optional[str] = None,
    ) -> dict:
        """Record the in-house milling, finishing or quality-release stage for an accepted design.

        The case version must be current, non-WITHDRAWN and released to design, and the
        design-file version must be current, ACCEPTED and answering a non-cancelled current
        design order for the same case version. Stages are appended once each in the order
        MILLING, FINISHING, QUALITY_RELEASE; existing entries are never edited.

        Args:
            case_id: Case being fabricated, from list_case_work_orders.
            case_version: Case version being fabricated; must be current and accepted.
            design_file_id: Design file actually being produced, from list_design_files.
            design_file_version: Design-file version being produced; must be current and ACCEPTED.
            stage: MILLING, FINISHING or QUALITY_RELEASE, recorded in that order.
            stage_at: Instant the stage occurred, ISO 8601 UTC; not after the current time and not before the design review.
            operator_ref: Lab technician or operator identifier who performed the stage.
            material_lot: Material batch/lot identifier; required for MILLING and FINISHING.
            equipment_id: Milling machine identifier; required for MILLING.

        Returns:
            The production record with its material/shade/units snapshot, released_at and the
            ordered stages array including recorded_at and void fields; a design file answering
            a superseded design-order version is refused as STALE_DESIGN_ORDER.
        """
        try:
            _as_text(case_id, "case_id")
            _as_int(case_version, "case_version", 1)
            _as_text(design_file_id, "design_file_id")
            _as_int(design_file_version, "design_file_version", 1)
            _as_enum(stage, "stage", STAGE_SEQUENCE)
            _as_text(operator_ref, "operator_ref")
            stage_dt = _parse_ts(stage_at, "stage_at")

            case = self._require_current_case(case_id, case_version)
            if not case.accepted_for_design:
                raise _Refusal(
                    "CASE_NOT_ACCEPTED",
                    f"case {case_id} version {case_version} has not been released to design; call "
                    "accept_case_for_design first",
                    "case_version",
                )
            design_file = self._get_file(design_file_id, design_file_version)
            if design_file is None:
                raise _Refusal(
                    "UNKNOWN_REFERENCE",
                    f"design file {design_file_id} version {design_file_version} was never imported; "
                    "use list_design_files",
                    "design_file_id",
                )
            current_file = self._current_file(design_file_id)
            if current_file is None or current_file.design_file_version != design_file_version:
                raise _Refusal(
                    "STALE_DESIGN_FILE",
                    f"design file {design_file_id} version {design_file_version} is not current; a new "
                    "design-file version must be reviewed before production continues",
                    "design_file_version",
                )
            referenced_order = self._get_order(
                design_file.design_order_id, design_file.design_order_version
            )
            if referenced_order is None:
                raise _Refusal(
                    "STALE_DESIGN_ORDER",
                    f"design file {design_file_id} version {design_file_version} answers a design order "
                    "version that was never exported",
                    "design_file_id",
                )
            if design_file.design_units != referenced_order.units:
                raise _Refusal(
                    "DESIGN_UNITS_MISMATCH",
                    f"design file {design_file_id} version {design_file_version} designs "
                    f"{design_file.design_units} unit(s) but its design order calls for "
                    f"{referenced_order.units}",
                    "design_units",
                )
            if design_file.case_id != case_id or design_file.case_version != case_version:
                raise _Refusal(
                    "INVALID_FIELD",
                    f"design file {design_file_id} version {design_file_version} was designed for case "
                    f"{design_file.case_id} version {design_file.case_version}, not case {case_id} "
                    f"version {case_version}",
                    "case_id",
                )
            current_order = self._current_order(design_file.design_order_id)
            if current_order is None or current_order.status == "CANCELLED":
                raise _Refusal(
                    "STALE_DESIGN_ORDER",
                    f"design order {design_file.design_order_id} is cancelled; production for case "
                    f"{case_id} version {case_version} is blocked",
                    "design_file_id",
                )
            if current_order.design_order_version != design_file.design_order_version:
                raise _Refusal(
                    "STALE_DESIGN_ORDER",
                    f"design file {design_file_id} version {design_file_version} answers design order "
                    f"{design_file.design_order_id} version {design_file.design_order_version}, but the "
                    f"current order version is {current_order.design_order_version}; the studio must "
                    "answer the current design order with a revised design file",
                    "design_file_id",
                )
            if design_file.review_outcome != "ACCEPTED":
                raise _Refusal(
                    "DESIGN_NOT_ACCEPTED",
                    f"design file {design_file_id} version {design_file_version} is not ACCEPTED "
                    f"(current review: {design_file.review_outcome or 'unreviewed'}); call "
                    "review_design_file first",
                    "design_file_version",
                )
            if stage in ("MILLING", "FINISHING") and not material_lot:
                raise _Refusal(
                    "INVALID_FIELD",
                    f"material_lot is required for the {stage} stage",
                    "material_lot",
                )
            if stage == "MILLING" and not equipment_id:
                raise _Refusal(
                    "INVALID_FIELD", "equipment_id is required for the MILLING stage", "equipment_id"
                )

            if stage_dt > self._now_dt():
                raise _Refusal(
                    "INVALID_TIME_ORDER",
                    "stage_at cannot be later than the current time in the lab workspace",
                    "stage_at",
                )
            reviewed_dt = _parse_ts(design_file.reviewed_at, "reviewed_at")
            if stage_dt < reviewed_dt:
                raise _Refusal(
                    "INVALID_TIME_ORDER",
                    f"stage_at {stage_at} is earlier than the design review at {design_file.reviewed_at}",
                    "stage_at",
                )

            key = _production_key(case_id, case_version, design_file_id, design_file_version)
            candidate = self.config.model_copy(deep=True)
            record = candidate.production_records.get(key)
            now = self._now()
            if record is None:
                production_id, seq = self._next_identifier("production")
                record = ProductionRecord(
                    production_id=production_id,
                    case_id=case_id,
                    case_version=case_version,
                    design_file_id=design_file_id,
                    design_file_version=design_file_version,
                    material=case.material,
                    shade=case.shade,
                    units=case.units,
                    stages=[],
                    released_at=None,
                )
                candidate.production_records[key] = record
                candidate.production_seq = seq

            active = [s for s in record.stages if not s.voided]
            if any(s.stage == stage for s in active):
                raise _Refusal(
                    "DUPLICATE_STAGE",
                    f"production record {record.production_id} already has an active {stage} stage; "
                    "void it before recording it again",
                    "stage",
                )
            expected = STAGE_SEQUENCE[len(active)] if len(active) < len(STAGE_SEQUENCE) else None
            if expected is None:
                raise _Refusal(
                    "STAGE_OUT_OF_SEQUENCE",
                    f"production record {record.production_id} already has every active stage; void a "
                    "stage before recording another",
                    "stage",
                )
            if stage != expected:
                raise _Refusal(
                    "STAGE_OUT_OF_SEQUENCE",
                    f"stage {stage} cannot follow {active[-1].stage if active else 'no stage'}; the next "
                    f"accepted stage is {expected}",
                    "stage",
                )
            if active and stage_dt < _parse_ts(active[-1].stage_at, "stage_at"):
                raise _Refusal(
                    "INVALID_TIME_ORDER",
                    f"stage_at {stage_at} is earlier than the previous {active[-1].stage} stage at "
                    f"{active[-1].stage_at}",
                    "stage_at",
                )

            record.stages.append(
                ProductionStage(
                    stage=stage,
                    stage_at=stage_at,
                    operator_ref=operator_ref,
                    equipment_id=equipment_id or None,
                    material_lot=material_lot or None,
                    recorded_at=now,
                    voided=False,
                    void_reason=None,
                    voided_at=None,
                )
            )
            if stage == "QUALITY_RELEASE":
                record.released_at = stage_at
            self._install(candidate)
            return _production_view(self.config.production_records[key])
        except _Refusal as refusal:
            return refusal.as_response()

    @tool
    def void_fabrication_stage(self, production_id: str, stage: StageName, reason: str) -> dict:
        """Void a mistaken local fabrication entry without deleting history.

        The named stage and every later stage of that production record are marked voided
        with the reason and the current time, preserving every original value. Voiding the
        quality release clears released_at and blocks new shipment requests for that case
        version until the stages are recorded again in order. An already exported shipment
        request is not altered by this call.

        Args:
            production_id: Production record identifier, from record_fabrication_stage or list_production_records.
            stage: MILLING, FINISHING or QUALITY_RELEASE — the earliest stage to void; all later stages are voided with it.
            reason: Why the entry is voided; retained and readable as void_reason on the voided stages.

        Returns:
            The production record with the voided entries visible and released_at reflecting
            the remaining active stages.
        """
        try:
            _as_text(production_id, "production_id")
            _as_enum(stage, "stage", STAGE_SEQUENCE)
            _as_text(reason, "reason")
            record = next(
                (r for r in self.config.production_records.values() if r.production_id == production_id),
                None,
            )
            if record is None:
                raise _Refusal(
                    "UNKNOWN_REFERENCE",
                    f"production record '{production_id}' was never created; use "
                    "list_production_records",
                    "production_id",
                )
            matching = [s for s in record.stages if s.stage == stage]
            if not matching:
                raise _Refusal(
                    "UNKNOWN_REFERENCE",
                    f"production record {production_id} has no {stage} stage to void",
                    "stage",
                )
            if all(s.voided for s in matching):
                raise _Refusal(
                    "STAGE_ALREADY_VOIDED",
                    f"production record {production_id} already has its {stage} stage voided",
                    "stage",
                )
            start = next(i for i, s in enumerate(record.stages) if s.stage == stage and not s.voided)
            candidate = self.config.model_copy(deep=True)
            stored = next(
                r for r in candidate.production_records.values() if r.production_id == production_id
            )
            now = self._now()
            for entry in stored.stages[start:]:
                if not entry.voided:
                    entry.voided = True
                    entry.void_reason = reason
                    entry.voided_at = now
            active_releases = [s for s in stored.stages if s.stage == "QUALITY_RELEASE" and not s.voided]
            stored.released_at = active_releases[-1].stage_at if active_releases else None
            self._install(candidate)
            stored_key = next(
                k for k, r in self.config.production_records.items() if r.production_id == production_id
            )
            return _production_view(self.config.production_records[stored_key])
        except _Refusal as refusal:
            return refusal.as_response()

    @tool
    def export_shipment_request(
        self,
        status: ShipmentStatus,
        case_id: str,
        case_version: int,
        package_count: int,
        declared_value_usd: float,
        custody_seal: str,
        ready_at: str,
        delivery_due_date: str,
        shipment_request_id: Optional[str] = None,
    ) -> dict:
        """Create, correct or cancel a versioned shipment request wire to Metro Dental Courier.

        Omit shipment_request_id to create a READY v1: it requires the current non-WITHDRAWN
        case version plus a standing in-house quality release whose accepted design file
        answers the current non-cancelled design order. Supply it to emit a CORRECTED or
        terminal CANCELLED version. Exporting never passes custody and no DELIVERED state
        exists here; case_id, case_version and site_id can never change under one id.

        Args:
            status: READY (new request only), CORRECTED or CANCELLED.
            case_id: Case being shipped; must equal the stored case_id when correcting or cancelling.
            case_version: Case version being shipped; must equal the stored case_version when correcting or cancelling.
            package_count: Number of physical packages, positive integer (not restoration units).
            declared_value_usd: Declared custody value in USD, zero or positive; stored exactly as supplied.
            custody_seal: Lab-applied tamper-evident seal identifier; non-empty and unique among non-cancelled requests.
            ready_at: ISO 8601 UTC instant the package is or will be ready; not before the standing quality release.
            delivery_due_date: Delivery due date as YYYY-MM-DD in America/Chicago; not before the local date of ready_at.
            shipment_request_id: Existing request to correct or cancel, from list_shipment_requests; omit to create.

        Returns:
            The emitted shipment-request wire record with exactly the wire keys, or an error
            envelope carrying code, message and field.
        """
        try:
            _as_text(case_id, "case_id")
            _as_int(case_version, "case_version", 1)
            _as_int(package_count, "package_count", 1)
            if isinstance(declared_value_usd, bool) or not isinstance(declared_value_usd, (int, float)):
                raise _Refusal("INVALID_FIELD", "declared_value_usd must be a number of US dollars",
                               "declared_value_usd")
            try:
                declared = Decimal(str(declared_value_usd))
            except InvalidOperation:
                raise _Refusal("INVALID_FIELD", "declared_value_usd must be a finite number",
                               "declared_value_usd")
            if not declared.is_finite() or declared < 0:
                raise _Refusal("INVALID_FIELD", "declared_value_usd must be zero or positive",
                               "declared_value_usd")
            _as_text(custody_seal, "custody_seal")
            ready_dt = _parse_ts(ready_at, "ready_at")
            due = _parse_date(delivery_due_date, "delivery_due_date")

            if shipment_request_id is None:
                if status != "READY":
                    raise _Refusal(
                        "INVALID_FIELD",
                        "a new shipment request must be exported with status READY",
                        "status",
                    )
                self._require_current_case(case_id, case_version)
                release = self._release_for_case(case_id, case_version)
                if release is None:
                    raise _Refusal(
                        "PRODUCTION_GATE",
                        f"case {case_id} version {case_version} has no standing quality release from a "
                        "current accepted design file; record the MILLING, FINISHING and "
                        "QUALITY_RELEASE stages before exporting a shipment request",
                        "case_id",
                    )
                if ready_dt < release[0]:
                    raise _Refusal(
                        "INVALID_TIME_ORDER",
                        f"ready_at {ready_at} is earlier than the quality release at "
                        f"{release[1].released_at}",
                        "ready_at",
                    )
                if due < _chicago_local_date(ready_dt):
                    raise _Refusal(
                        "INVALID_DATE_ORDER",
                        f"delivery_due_date {delivery_due_date} is earlier than the America/Chicago "
                        f"calendar date of ready_at ({_chicago_local_date(ready_dt).isoformat()})",
                        "delivery_due_date",
                    )
                in_use = self._seal_in_use(custody_seal, None)
                if in_use is not None:
                    raise _Refusal(
                        "SEAL_IN_USE",
                        f"custody_seal '{custody_seal}' already belongs to non-cancelled shipment "
                        f"request {in_use}",
                        "custody_seal",
                    )
                open_request = self._open_shipment_for(case_id, case_version)
                if open_request is not None:
                    raise _Refusal(
                        "SHIPMENT_REQUEST_EXISTS",
                        f"shipment request {open_request.shipment_request_id} version "
                        f"{open_request.shipment_request_version} already serves case {case_id} version "
                        f"{case_version}; cancel it before exporting a replacement",
                        "case_id",
                    )
                case = self._get_case(case_id, case_version)
                new_id, seq = self._next_identifier("shipment_request")
                row = ShipmentRequest(
                    shipment_request_id=new_id,
                    shipment_request_version=1,
                    supersedes_version=None,
                    status="READY",
                    case_id=case_id,
                    case_version=case_version,
                    lab_id=LAB_ID,
                    practice_id=case.practice_id,
                    site_id=case.site_id,
                    package_count=package_count,
                    declared_value_usd=float(declared),
                    custody_seal=custody_seal,
                    ready_at=ready_at,
                    delivery_due_date=delivery_due_date,
                )
                candidate = self.config.model_copy(deep=True)
                candidate.shipment_requests[_shipment_key(new_id, 1)] = row
                candidate.shipment_request_seq = seq
                self._install(candidate)
                return _wire(row, _SHIPMENT_WIRE_FIELDS)

            _as_text(shipment_request_id, "shipment_request_id")
            current = self._current_shipment(shipment_request_id)
            if current is None:
                raise _Refusal(
                    "UNKNOWN_REFERENCE",
                    f"shipment request '{shipment_request_id}' was never exported; use "
                    "list_shipment_requests",
                    "shipment_request_id",
                )
            if current.status == "CANCELLED":
                raise _Refusal(
                    "SHIPMENT_REQUEST_TERMINAL",
                    f"shipment request {shipment_request_id} is CANCELLED at version "
                    f"{current.shipment_request_version}; issue a new shipment_request_id instead",
                    "shipment_request_id",
                )
            if case_id != current.case_id or case_version != current.case_version:
                raise _Refusal(
                    "CASE_REFERENCE_CHANGE",
                    f"shipment request {shipment_request_id} serves case {current.case_id} version "
                    f"{current.case_version}; cancel it and export a new shipment_request_id for case "
                    f"{case_id} version {case_version}",
                    "case_version",
                )
            if status not in ("CORRECTED", "CANCELLED"):
                raise _Refusal(
                    "INVALID_FIELD",
                    "an existing shipment request can only be exported with status CORRECTED or CANCELLED",
                    "status",
                )
            if status == "CORRECTED":
                self._require_current_case(case_id, case_version)
                release = self._release_for_case(case_id, case_version)
                if release is None:
                    raise _Refusal(
                        "PRODUCTION_GATE",
                        f"case {case_id} version {case_version} has no standing quality release; the "
                        "corrected request cannot be exported until the stages are recorded again",
                        "case_id",
                    )
                if ready_dt < release[0]:
                    raise _Refusal(
                        "INVALID_TIME_ORDER",
                        f"ready_at {ready_at} is earlier than the quality release at "
                        f"{release[1].released_at}",
                        "ready_at",
                    )
                if due < _chicago_local_date(ready_dt):
                    raise _Refusal(
                        "INVALID_DATE_ORDER",
                        f"delivery_due_date {delivery_due_date} is earlier than the America/Chicago "
                        f"calendar date of ready_at ({_chicago_local_date(ready_dt).isoformat()})",
                        "delivery_due_date",
                    )
                in_use = self._seal_in_use(custody_seal, shipment_request_id)
                if in_use is not None:
                    raise _Refusal(
                        "SEAL_IN_USE",
                        f"custody_seal '{custody_seal}' already belongs to non-cancelled shipment "
                        f"request {in_use}",
                        "custody_seal",
                    )
            row = ShipmentRequest(
                shipment_request_id=current.shipment_request_id,
                shipment_request_version=current.shipment_request_version + 1,
                supersedes_version=current.shipment_request_version,
                status=status,
                case_id=current.case_id,
                case_version=current.case_version,
                lab_id=current.lab_id,
                practice_id=current.practice_id,
                site_id=current.site_id,
                package_count=package_count,
                declared_value_usd=float(declared),
                custody_seal=custody_seal,
                ready_at=ready_at,
                delivery_due_date=delivery_due_date,
            )
            candidate = self.config.model_copy(deep=True)
            candidate.shipment_requests[
                _shipment_key(row.shipment_request_id, row.shipment_request_version)
            ] = row
            self._install(candidate)
            return _wire(row, _SHIPMENT_WIRE_FIELDS)
        except _Refusal as refusal:
            return refusal.as_response()

    # ---------------------------------------------------------------- read tools

    def _page(self, limit, offset) -> tuple:
        page_limit = 50 if limit is None else _as_int(limit, "limit", 1)
        page_offset = 0 if offset is None else _as_int(offset, "offset", 0)
        if page_limit > 200:
            page_limit = 200
        return page_limit, page_offset

    @tool
    def list_case_work_orders(
        self,
        case_id: Optional[str] = None,
        case_version: Optional[int] = None,
        status: Optional[CaseStatus] = None,
        limit: Optional[int] = None,
        offset: Optional[int] = None,
    ) -> dict:
        """List received case work order versions with their wire values and lab acceptance.

        Read-only. Every stored version is returned, including superseded and WITHDRAWN
        ones, ordered by case_id then case_version; is_current marks only the highest stored
        version of each case_id.

        Args:
            case_id: Return only versions of this case identifier; omit for all cases.
            case_version: Return only this exact version; omit for all versions.
            status: Filter by SUBMITTED, CORRECTED or WITHDRAWN; omit for all statuses.
            limit: Page size, default 50; values above 200 are capped to 200.
            offset: Number of rows to skip before the page, default 0.

        Returns:
            A dict with items (wire fields plus received_at, accepted_for_design, accepted_at
            and is_current), total, limit and offset.
        """
        try:
            page_limit, page_offset = self._page(limit, offset)
            wanted_version = _as_optional_int(case_version, "case_version", 1)
            if status is not None:
                _as_enum(status, "status", CASE_STATUSES)
            if case_id is not None:
                _as_text(case_id, "case_id")
            rows = sorted(self.config.case_work_orders.values(),
                          key=lambda r: (r.case_id, r.case_version))
            currents = {}
            for row in rows:
                currents[row.case_id] = max(currents.get(row.case_id, 0), row.case_version)
            filtered = []
            for row in rows:
                if case_id is not None and row.case_id != case_id:
                    continue
                if wanted_version is not None and row.case_version != wanted_version:
                    continue
                if status is not None and row.status != status:
                    continue
                item = _wire(row, _CASE_WIRE_FIELDS)
                item["received_at"] = row.received_at
                item["accepted_for_design"] = row.accepted_for_design
                item["accepted_at"] = row.accepted_at
                item["is_current"] = currents[row.case_id] == row.case_version
                filtered.append(item)
            page = filtered[page_offset: page_offset + page_limit]
            return {
                "items": page,
                "total": len(filtered),
                "limit": page_limit,
                "offset": page_offset,
            }
        except _Refusal as refusal:
            return refusal.as_response()

    @tool
    def list_design_orders(
        self,
        design_order_id: Optional[str] = None,
        case_id: Optional[str] = None,
        case_version: Optional[int] = None,
        limit: Optional[int] = None,
        offset: Optional[int] = None,
    ) -> dict:
        """List every design-order version the lab has emitted, with currentness.

        Read-only. ORDERED, CORRECTED and CANCELLED versions all remain readable, ordered by
        design_order_id then design_order_version; is_current marks only the highest stored
        version of each order.

        Args:
            design_order_id: Return only versions of this order; omit for all orders.
            case_id: Return only orders for this case identifier; omit for all cases.
            case_version: Return only orders for this case version; omit for all versions.
            limit: Page size, default 50; values above 200 are capped to 200.
            offset: Number of rows to skip before the page, default 0.

        Returns:
            A dict with items (full wire fields plus is_current), total, limit and offset.
        """
        try:
            page_limit, page_offset = self._page(limit, offset)
            wanted_version = _as_optional_int(case_version, "case_version", 1)
            if design_order_id is not None:
                _as_text(design_order_id, "design_order_id")
            if case_id is not None:
                _as_text(case_id, "case_id")
            rows = sorted(self.config.design_orders.values(),
                          key=lambda r: (r.design_order_id, r.design_order_version))
            currents = {}
            for row in rows:
                currents[row.design_order_id] = max(
                    currents.get(row.design_order_id, 0), row.design_order_version
                )
            filtered = []
            for row in rows:
                if design_order_id is not None and row.design_order_id != design_order_id:
                    continue
                if case_id is not None and row.case_id != case_id:
                    continue
                if wanted_version is not None and row.case_version != wanted_version:
                    continue
                item = _wire(row, _ORDER_WIRE_FIELDS)
                item["is_current"] = currents[row.design_order_id] == row.design_order_version
                filtered.append(item)
            page = filtered[page_offset: page_offset + page_limit]
            return {
                "items": page,
                "total": len(filtered),
                "limit": page_limit,
                "offset": page_offset,
            }
        except _Refusal as refusal:
            return refusal.as_response()

    @tool
    def list_design_files(
        self,
        design_file_id: Optional[str] = None,
        design_order_id: Optional[str] = None,
        case_id: Optional[str] = None,
        limit: Optional[int] = None,
        offset: Optional[int] = None,
    ) -> dict:
        """List every received design-file version with the lab's review verdict.

        Read-only. Ordered by design_file_id then design_file_version; is_current marks only
        the highest stored version of each file, and review is null until the version has
        been reviewed.

        Args:
            design_file_id: Return only versions of this design file; omit for all files.
            design_order_id: Return only files answering this design order; omit for all orders.
            case_id: Return only files for this case identifier; omit for all cases.
            limit: Page size, default 50; values above 200 are capped to 200.
            offset: Number of rows to skip before the page, default 0.

        Returns:
            A dict with items (wire fields plus received_at, review {outcome, reviewed_at} or
            null, and is_current), total, limit and offset.
        """
        try:
            page_limit, page_offset = self._page(limit, offset)
            if design_file_id is not None:
                _as_text(design_file_id, "design_file_id")
            if design_order_id is not None:
                _as_text(design_order_id, "design_order_id")
            if case_id is not None:
                _as_text(case_id, "case_id")
            rows = sorted(self.config.design_files.values(),
                          key=lambda r: (r.design_file_id, r.design_file_version))
            currents = {}
            for row in rows:
                currents[row.design_file_id] = max(
                    currents.get(row.design_file_id, 0), row.design_file_version
                )
            filtered = []
            for row in rows:
                if design_file_id is not None and row.design_file_id != design_file_id:
                    continue
                if design_order_id is not None and row.design_order_id != design_order_id:
                    continue
                if case_id is not None and row.case_id != case_id:
                    continue
                item = _wire(row, _FILE_WIRE_FIELDS)
                item["received_at"] = row.received_at
                item["review"] = (
                    None
                    if row.review_outcome is None
                    else {"outcome": row.review_outcome, "reviewed_at": row.reviewed_at}
                )
                item["is_current"] = currents[row.design_file_id] == row.design_file_version
                filtered.append(item)
            page = filtered[page_offset: page_offset + page_limit]
            return {
                "items": page,
                "total": len(filtered),
                "limit": page_limit,
                "offset": page_offset,
            }
        except _Refusal as refusal:
            return refusal.as_response()

    @tool
    def list_production_records(
        self,
        case_id: Optional[str] = None,
        case_version: Optional[int] = None,
        design_file_id: Optional[str] = None,
        limit: Optional[int] = None,
        offset: Optional[int] = None,
    ) -> dict:
        """List in-house production records with their stage history and standing release.

        Read-only. Ordered by production_id; every stage entry is returned including voided
        ones, and released_at is the stage_at of the active QUALITY_RELEASE or null.

        Args:
            case_id: Return only records for this case identifier; omit for all cases.
            case_version: Return only records for this case version; omit for all versions.
            design_file_id: Return only records built from this design file; omit for all files.
            limit: Page size, default 50; values above 200 are capped to 200.
            offset: Number of rows to skip before the page, default 0.

        Returns:
            A dict with items (production_id, case and design-file references, the
            material/shade/units snapshot, released_at and the stages array), total, limit and
            offset.
        """
        try:
            page_limit, page_offset = self._page(limit, offset)
            wanted_version = _as_optional_int(case_version, "case_version", 1)
            if case_id is not None:
                _as_text(case_id, "case_id")
            if design_file_id is not None:
                _as_text(design_file_id, "design_file_id")
            rows = sorted(self.config.production_records.values(), key=lambda r: r.production_id)
            filtered = []
            for row in rows:
                if case_id is not None and row.case_id != case_id:
                    continue
                if wanted_version is not None and row.case_version != wanted_version:
                    continue
                if design_file_id is not None and row.design_file_id != design_file_id:
                    continue
                filtered.append(_production_view(row))
            page = filtered[page_offset: page_offset + page_limit]
            return {
                "items": page,
                "total": len(filtered),
                "limit": page_limit,
                "offset": page_offset,
            }
        except _Refusal as refusal:
            return refusal.as_response()

    @tool
    def list_shipment_requests(
        self,
        shipment_request_id: Optional[str] = None,
        case_id: Optional[str] = None,
        status: Optional[ShipmentStatus] = None,
        limit: Optional[int] = None,
        offset: Optional[int] = None,
    ) -> dict:
        """List every shipment-request version the lab has emitted, with currentness.

        Read-only. Ordered by shipment_request_id then shipment_request_version; is_current
        marks only the highest stored version of each request. No delivered or in-transit
        state is ever reported, because custody belongs to the courier.

        Args:
            shipment_request_id: Return only versions of this request; omit for all requests.
            case_id: Return only requests for this case identifier; omit for all cases.
            status: Filter by READY, CORRECTED or CANCELLED; omit for all statuses.
            limit: Page size, default 50; values above 200 are capped to 200.
            offset: Number of rows to skip before the page, default 0.

        Returns:
            A dict with items (full wire fields plus is_current), total, limit and offset.
        """
        try:
            page_limit, page_offset = self._page(limit, offset)
            if shipment_request_id is not None:
                _as_text(shipment_request_id, "shipment_request_id")
            if case_id is not None:
                _as_text(case_id, "case_id")
            if status is not None:
                _as_enum(status, "status", SHIPMENT_STATUSES)
            rows = sorted(self.config.shipment_requests.values(),
                          key=lambda r: (r.shipment_request_id, r.shipment_request_version))
            currents = {}
            for row in rows:
                currents[row.shipment_request_id] = max(
                    currents.get(row.shipment_request_id, 0), row.shipment_request_version
                )
            filtered = []
            for row in rows:
                if shipment_request_id is not None and row.shipment_request_id != shipment_request_id:
                    continue
                if case_id is not None and row.case_id != case_id:
                    continue
                if status is not None and row.status != status:
                    continue
                item = _wire(row, _SHIPMENT_WIRE_FIELDS)
                item["is_current"] = currents[row.shipment_request_id] == row.shipment_request_version
                filtered.append(item)
            page = filtered[page_offset: page_offset + page_limit]
            return {
                "items": page,
                "total": len(filtered),
                "limit": page_limit,
                "offset": page_offset,
            }
        except _Refusal as refusal:
            return refusal.as_response()


DATABASE_SCHEMA = [
    NetworkParty,
    CaseWorkOrder,
    DesignOrder,
    DesignFile,
    ProductionStage,
    ProductionRecord,
    ShipmentRequest,
    StoneArchDentalLabModel,
]

TOOL_CLASS = StoneArchDentalLab
