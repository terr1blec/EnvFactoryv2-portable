"""ArgentaElevator: scale master and merchandiser console at the Argenta, Illinois country elevator."""

import math
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Annotated, Dict, List, Literal, Optional
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field

from src.utils.decorator import tool

COMMODITY = "YELLOW_CORN"
WINDOWS = ("AM", "PM")
APPOINTMENT_STATUSES = ("SCHEDULED", "WITHDRAWN")
TICKET_STATUSES = ("FINAL", "CORRECTED", "VOID")
GRADES = (
    "U.S. NO. 1 YELLOW CORN",
    "U.S. NO. 2 YELLOW CORN",
    "U.S. NO. 3 YELLOW CORN",
    "U.S. SAMPLE GRADE",
)
REQUESTED_TESTS = ("MOISTURE", "TEST_WEIGHT", "DAMAGED_KERNELS", "FOREIGN_MATERIAL")
ANALYTES = ("AFLATOXIN_PPB", "VOMITOXIN_PPM", "PROTEIN_PCT")
LAB_METHODS = ("HPLC", "ELISA", "NIR")
TRANSPORT_MODES = ("ELEVATOR_TRUCK", "GROWER_TRUCK", "COMMON_CARRIER")
RELEASE_STATUSES = ("ISSUED", "CORRECTED", "WITHDRAWN")
REASONS = ("MOISTURE", "AFLATOXIN", "DAMAGE", "WEIGHT_SHORT")
DECISIONS = ("ACCEPTED", "DOWNGRADED", "REJECTED")


# --------------------------------------------------------------------------- #
# Refusals and pure helpers
# --------------------------------------------------------------------------- #
class _Refusal(Exception):
    """A controlled refusal carrying the sketch's native error envelope."""

    def __init__(self, code: str, message: str, field: Optional[str] = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field

    def envelope(self) -> dict:
        error = {"code": self.code, "message": self.message}
        if self.field is not None:
            error["field"] = self.field
        return {"error": error}


def _decimal(value) -> Decimal:
    return Decimal(str(value))


def _numeric_arg(value, field: str) -> Decimal:
    """Return a finite, representable Decimal for a caller-supplied number.

    Bools, text (including numeric text such as 'NaN', 'inf' or '1e400'), NaN, infinities and values
    that overflow the representable numeric range are refused before any write or result.
    """
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise _Refusal(
            "VALIDATION_ERROR",
            f"{field} must be a finite number; received {value!r} of type {type(value).__name__}.",
            field,
        )
    try:
        number = Decimal(value) if isinstance(value, int) else Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError, OverflowError):
        raise _Refusal("VALIDATION_ERROR", f"{field} must be a finite number; received {value!r}.", field)
    if not number.is_finite():
        raise _Refusal(
            "VALIDATION_ERROR",
            f"{field} must be a finite number; NaN and infinity are not accepted (received {value!r}).",
            field,
        )
    try:
        as_float = float(number)
    except (OverflowError, ValueError):
        raise _Refusal(
            "VALIDATION_ERROR",
            f"{field} {value!r} is outside the representable numeric range.",
            field,
        )
    if not math.isfinite(as_float):
        raise _Refusal(
            "VALIDATION_ERROR",
            f"{field} {value!r} is outside the representable numeric range.",
            field,
        )
    return number


def _finite(value, field: str) -> float:
    number = _numeric_arg(value, field)
    try:
        as_float = float(number)
    except (OverflowError, ValueError):
        raise _Refusal(
            "VALIDATION_ERROR",
            f"{field} is outside the representable range; received {value!r}.",
            field,
        )
    if not math.isfinite(as_float):
        raise _Refusal(
            "VALIDATION_ERROR",
            f"{field} is outside the representable range; received {value!r}.",
            field,
        )
    return as_float


def _str_arg(value, field: str) -> str:
    if not isinstance(value, str) or not value:
        raise _Refusal("VALIDATION_ERROR", f"{field} must be a non-empty string.", field)
    return value


def _opt_str_arg(value, field: str) -> Optional[str]:
    if value is None:
        return None
    return _str_arg(value, field)


def _int_arg(value, field: str, minimum: Optional[int] = None) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise _Refusal("VALIDATION_ERROR", f"{field} must be an integer.", field)
    if minimum is not None and value < minimum:
        raise _Refusal("VALIDATION_ERROR", f"{field} must be at least {minimum}.", field)
    return value


def _opt_int_arg(value, field: str, minimum: int = 1) -> Optional[int]:
    if value is None:
        return None
    return _int_arg(value, field, minimum)


def _enum(value, field: str, allowed) -> str:
    if not isinstance(value, str) or value not in allowed:
        raise _Refusal(
            "VALIDATION_ERROR",
            f"{field} must be one of {', '.join(allowed)}; received {value!r}.",
            field,
        )
    return value


def _enum_list(value, field: str, allowed) -> List[str]:
    if not isinstance(value, list) or not value:
        raise _Refusal(
            "VALIDATION_ERROR",
            f"{field} must be a non-empty array drawn from {', '.join(allowed)}.",
            field,
        )
    collected: List[str] = []
    for item in value:
        if not isinstance(item, str) or item not in allowed:
            raise _Refusal(
                "VALIDATION_ERROR",
                f"{field} item {item!r} is not one of {', '.join(allowed)}.",
                field,
            )
        collected.append(item)
    return collected


def _parse_date(value, field: str) -> date:
    if not isinstance(value, str):
        raise _Refusal("VALIDATION_ERROR", f"{field} must be a calendar date string YYYY-MM-DD.", field)
    try:
        parsed = date.fromisoformat(value)
    except ValueError:
        raise _Refusal(
            "VALIDATION_ERROR",
            f"{field} {value!r} is not a real calendar date in YYYY-MM-DD form.",
            field,
        )
    if parsed.isoformat() != value:
        raise _Refusal(
            "VALIDATION_ERROR",
            f"{field} {value!r} is not a real calendar date in YYYY-MM-DD form.",
            field,
        )
    return parsed


def _parse_instant(value, field: str) -> datetime:
    if not isinstance(value, str) or not value:
        raise _Refusal(
            "VALIDATION_ERROR",
            f"{field} must be a timezone-aware ISO 8601 instant string.",
            field,
        )
    text = value[:-1] + "+00:00" if value[-1] in ("Z", "z") else value
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        raise _Refusal(
            "VALIDATION_ERROR",
            f"{field} {value!r} is not a timezone-aware ISO 8601 instant.",
            field,
        )
    if parsed.tzinfo is None:
        raise _Refusal(
            "VALIDATION_ERROR",
            f"{field} {value!r} must carry a timezone offset or Z.",
            field,
        )
    return parsed.astimezone(timezone.utc)


def _now_iso(cfg) -> str:
    return _parse_instant(cfg.current_time, "current_time").strftime("%Y-%m-%dT%H:%M:%SZ")


def _now_dt(cfg) -> datetime:
    return _parse_instant(cfg.current_time, "current_time")


def _round_half_up(value, places: str) -> float:
    return float(_decimal(value).quantize(Decimal(places), rounding=ROUND_HALF_UP))


def _one_decimal(value, field: str, minimum: float, maximum: float, strict_positive: bool = False) -> float:
    number = _finite(value, field)
    if number < minimum or number > maximum:
        raise _Refusal(
            "VALIDATION_ERROR",
            f"{field} must be between {minimum} and {maximum}; received {number}.",
            field,
        )
    if strict_positive and number <= 0:
        raise _Refusal("VALIDATION_ERROR", f"{field} must be greater than 0.", field)
    quantized = _decimal(number).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)
    if quantized != _decimal(number):
        raise _Refusal(
            "VALIDATION_ERROR",
            f"{field} must be stated with at most one decimal place; received {number}.",
            field,
        )
    return number


def _bushels_from_pounds(net_weight_lb: int) -> float:
    try:
        quantized = (Decimal(net_weight_lb) / Decimal(56)).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
        bushels = float(quantized)
    except (InvalidOperation, OverflowError, ValueError):
        raise _Refusal(
            "VALIDATION_ERROR",
            f"net_weight_lb {net_weight_lb} is outside the representable bushel range.",
            "gross_weight_lb",
        )
    if not math.isfinite(bushels):
        raise _Refusal(
            "VALIDATION_ERROR",
            f"net_weight_lb {net_weight_lb} is outside the representable bushel range.",
            "gross_weight_lb",
        )
    return bushels


def _group(rows, id_field: str, version_field: str, ident) -> list:
    return sorted(
        (row for row in rows.values() if getattr(row, id_field) == ident),
        key=lambda row: getattr(row, version_field),
    )


def _current(rows, id_field: str, version_field: str, ident):
    grouped = _group(rows, id_field, version_field, ident)
    return grouped[-1] if grouped else None


def _is_current(rows, id_field: str, version_field: str, row) -> bool:
    versions = [getattr(r, version_field) for r in rows.values() if getattr(r, id_field) == getattr(row, id_field)]
    return getattr(row, version_field) == max(versions)


def _version_key(ident: str, version: int) -> str:
    return f"{ident}#{version}"


def _assert_finite_tree(value, path: str) -> None:
    """Refuse a candidate state that would hold a non-finite number anywhere."""
    if isinstance(value, bool):
        return
    if isinstance(value, float):
        if not math.isfinite(value):
            raise _Refusal(
                "VALIDATION_ERROR",
                f"{path} would hold the non-finite number {value!r}; the write was refused.",
            )
    elif isinstance(value, dict):
        for key, item in value.items():
            _assert_finite_tree(item, f"{path}.{key}")
    elif isinstance(value, (list, tuple)):
        for index, item in enumerate(value):
            _assert_finite_tree(item, f"{path}[{index}]")


def _next_id(cfg, seq_attr: str, prefix: str, width: int, taken) -> str:
    while True:
        setattr(cfg, seq_attr, getattr(cfg, seq_attr) + 1)
        candidate = f"{prefix}{getattr(cfg, seq_attr):0{width}d}"
        if candidate not in taken:
            return candidate


def _taken(rows, id_field: str):
    return {getattr(row, id_field) for row in rows.values()}


def _current_certificate(cfg, lot_id: str):
    candidates = []
    for certificate_id in sorted({row.certificate_id for row in cfg.inspection_certificates.values()}):
        current = _current(cfg.inspection_certificates, "certificate_id", "certificate_version", certificate_id)
        if current is None or current.lot_id != lot_id or current.status == "VOID":
            continue
        candidates.append(current)
    if not candidates:
        return None
    candidates.sort(key=lambda row: (_parse_instant(row.received_at, "received_at"), row.certificate_id))
    return candidates[-1]


def _current_aflatoxin(cfg, lot_id: str):
    lot = cfg.lots.get(lot_id)
    if lot is None:
        return None
    candidates = []
    for result_id in sorted({row.result_id for row in cfg.lab_results.values()}):
        current = _current(cfg.lab_results, "result_id", "result_version", result_id)
        if current is None:
            continue
        if current.lot_id != lot_id or current.sample_id != lot.sample_id:
            continue
        if current.analyte != "AFLATOXIN_PPB" or current.status == "VOID":
            continue
        candidates.append(current)
    if not candidates:
        return None
    candidates.sort(key=lambda row: (_parse_instant(row.reported_at, "reported_at"), row.result_id))
    return candidates[-1]


def _lot_received(cfg, lot_id: str) -> Decimal:
    lot = cfg.lots.get(lot_id)
    if lot is None:
        return Decimal("0.00")
    ticket = _current(cfg.scale_tickets, "ticket_id", "ticket_version", lot.ticket_id)
    if ticket is None or ticket.status == "VOID":
        return Decimal("0.00")
    return _decimal(ticket.net_bushels)


def _lot_released(cfg, lot_id: str, exclude_release_id: Optional[str] = None) -> Decimal:
    total = Decimal("0.00")
    for release_id in sorted({row.release_id for row in cfg.lot_releases.values()}):
        if exclude_release_id is not None and release_id == exclude_release_id:
            continue
        current = _current(cfg.lot_releases, "release_id", "release_version", release_id)
        if current is None or current.lot_id != lot_id or current.status == "WITHDRAWN":
            continue
        total += _decimal(current.bushels)
    return total


def _lot_at_mill(cfg, lot_id: str) -> Decimal:
    total = Decimal("0.00")
    for release_id in sorted({row.release_id for row in cfg.lot_releases.values()}):
        current = _current(cfg.lot_releases, "release_id", "release_version", release_id)
        if current is None or current.lot_id != lot_id or current.status == "WITHDRAWN":
            continue
        named = []
        for acceptance_id in sorted({row.acceptance_id for row in cfg.receipt_acceptances.values()}):
            acceptance = _current(
                cfg.receipt_acceptances, "acceptance_id", "acceptance_version", acceptance_id
            )
            if acceptance is None:
                continue
            if acceptance.release_id != release_id or acceptance.release_version != current.release_version:
                continue
            named.append(acceptance)
        if not named:
            continue
        named.sort(key=lambda row: (_parse_instant(row.received_at, "received_at"), row.acceptance_id))
        total += _decimal(named[-1].received_bushels)
    return total


def _bin_occupancy(cfg, bin_id: str) -> Decimal:
    total = Decimal("0.00")
    for lot_id in sorted(cfg.lots):
        lot = cfg.lots[lot_id]
        if lot.bin_id != bin_id:
            continue
        remaining = _lot_received(cfg, lot_id) - _lot_released(cfg, lot_id)
        if remaining > 0:
            total += remaining
    return total


def _settlement_amounts(cfg, net_bushels: float, moisture_percent: float):
    bushels = _decimal(net_bushels)
    price = _decimal(cfg.posted_price_per_bushel)
    gross = (bushels * price).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    base = _decimal(cfg.drying_schedule.base_moisture_percent)
    points = _decimal(moisture_percent) - base
    if points < 0:
        points = Decimal("0")
    rate = _decimal(cfg.drying_schedule.charge_per_bushel_per_point)
    drying = (bushels * rate * points).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    net = gross - drying
    return float(price), float(gross), float(drying), float(net)


def _evidence_current(cfg, release) -> bool:
    certificate = cfg.inspection_certificates.get(
        _version_key(release.official_certificate_id, release.official_certificate_version)
    )
    if certificate is None:
        return False
    current_certificate = _current(
        cfg.inspection_certificates,
        "certificate_id",
        "certificate_version",
        release.official_certificate_id,
    )
    if current_certificate is None:
        return False
    if current_certificate.certificate_version != release.official_certificate_version:
        return False
    if current_certificate.status == "VOID":
        return False
    current_result = _current(cfg.lab_results, "result_id", "result_version", release.aflatoxin_result_id)
    if current_result is None or current_result.status == "VOID":
        return False
    if current_result.analyte != "AFLATOXIN_PPB":
        return False
    if _decimal(current_result.value) != _decimal(release.aflatoxin_ppb):
        return False
    return True


# --------------------------------------------------------------------------- #
# Reference-data models
# --------------------------------------------------------------------------- #
class Grower(BaseModel):
    grower_id: str = Field(description="Grower identity; the planted grower is GRW-0142.")
    name: str = Field(description="Grower business name.")


class ElevatorSite(BaseModel):
    site_id: str = Field(description="Elevator site identity, ELEV-IL-0142.")
    name: str = Field(description="Elevator business name.")
    county: str = Field(description="County the elevator operates in.")
    state: str = Field(description="State the elevator operates in.")
    time_zone: str = Field(description="IANA time zone used for every calendar date and delivery window.")


class MillRef(BaseModel):
    site_id: str = Field(description="Buyer site identity, MILL-SAN-03.")
    name: str = Field(description="Buyer business name.")
    receiving_window: str = Field(description="Buyer's stated receiving window (advisory display only).")
    aflatoxin_ppb_max: int = Field(ge=0, description="Buyer's advisory aflatoxin limit in ppb.")
    moisture_percent_max: float = Field(ge=0, le=100, description="Buyer's advisory moisture limit in percent.")


class AnalyteSpec(BaseModel):
    code: Literal["AFLATOXIN_PPB", "VOMITOXIN_PPM", "PROTEIN_PCT"] = Field(description="Analyte code.")
    unit: Literal["ppb", "ppm", "%"] = Field(description="Unit literal required with this analyte.")


class DryingSchedule(BaseModel):
    base_moisture_percent: float = Field(ge=0, le=100, description="Moisture percent above which drying is charged.")
    charge_per_bushel_per_point: float = Field(ge=0, description="USD per bushel per moisture point above the base.")


class BinSpec(BaseModel):
    bin_id: str = Field(description="Bin identifier, e.g. BIN-01.")
    capacity_bushels: float = Field(ge=0, description="Bin capacity in US bushels.")
    quality_band: str = Field(description="Quality band the bin is assigned to.")


# --------------------------------------------------------------------------- #
# Peer-record models (received, never edited)
# --------------------------------------------------------------------------- #
class DeliveryAppointment(BaseModel):
    version_key: str = Field(description="Local row key, '<appointment_id>#<appointment_version>'.")
    appointment_id: str = Field(description="Grower-minted appointment identity, echoed verbatim.")
    appointment_version: int = Field(ge=1, description="Version number; the highest received version is current.")
    grower_id: str = Field(description="Grower reference id.")
    commodity: Literal["YELLOW_CORN"] = Field(description="Commodity code.")
    estimated_bushels: float = Field(gt=0, description="Grower estimate in US bushels; not a gate on the weighed quantity.")
    unit: Literal["bu"] = Field(description="Bushel unit literal.")
    delivery_date: str = Field(description="America/Chicago calendar date YYYY-MM-DD.")
    window: Literal["AM", "PM"] = Field(description="Delivery window on delivery_date.")
    truck_id: str = Field(description="Grower truck identifier.")
    status: Literal["SCHEDULED", "WITHDRAWN"] = Field(description="Appointment status.")
    predecessor_appointment_version: Optional[int] = Field(
        default=None, description="Immediately prior version; null only on version 1."
    )
    received_at: str = Field(description="Local instant this version was imported (ISO 8601).")


class InspectionCertificate(BaseModel):
    version_key: str = Field(description="Local row key, '<certificate_id>#<certificate_version>'.")
    certificate_id: str = Field(description="Inspectorate-minted certificate identity.")
    certificate_version: int = Field(ge=1, description="Version number; the highest received version is current.")
    request_id: str = Field(description="Inspection request graded.")
    sample_id: str = Field(description="Sample graded; one certificate grades one sample.")
    lot_id: str = Field(description="Lot the sample came from.")
    commodity: Literal["YELLOW_CORN"] = Field(description="Commodity code.")
    official_grade: Literal[
        "U.S. NO. 1 YELLOW CORN",
        "U.S. NO. 2 YELLOW CORN",
        "U.S. NO. 3 YELLOW CORN",
        "U.S. SAMPLE GRADE",
    ] = Field(description="Official grade as concluded by the inspectorate; stored, never re-derived.")
    moisture_percent: float = Field(ge=0, le=100, description="Official moisture percent.")
    test_weight_lb_bu: float = Field(ge=0, le=100, description="Official test weight in lb/bu.")
    damaged_kernels_percent: float = Field(ge=0, le=100, description="Official damaged kernels percent.")
    foreign_material_percent: float = Field(ge=0, le=100, description="Official foreign material percent.")
    status: Literal["FINAL", "CORRECTED", "VOID"] = Field(description="Certificate status; VOID retires the grading.")
    predecessor_certificate_version: Optional[int] = Field(
        default=None, description="Immediately prior version; null only on version 1."
    )
    issued_at: str = Field(description="Instant grading was performed; identical on every version of this certificate.")
    received_at: str = Field(description="Local instant this version was imported (ISO 8601).")


class LabResult(BaseModel):
    version_key: str = Field(description="Local row key, '<result_id>#<result_version>'.")
    result_id: str = Field(description="Laboratory-minted result identity; one result covers exactly one analyte.")
    result_version: int = Field(ge=1, description="Version number; the highest received version is current.")
    sample_order_id: str = Field(description="Sample order analysed.")
    sample_id: str = Field(description="Sample analysed.")
    lot_id: str = Field(description="Lot the sample came from.")
    analyte: Literal["AFLATOXIN_PPB", "VOMITOXIN_PPM", "PROTEIN_PCT"] = Field(description="Analyte code.")
    value: float = Field(ge=0, description="Measured value in the analyte's own unit.")
    unit: Literal["ppb", "ppm", "%"] = Field(description="Unit literal; fixed by the analyte.")
    method: Literal["HPLC", "ELISA", "NIR"] = Field(description="Analytical method.")
    status: Literal["FINAL", "CORRECTED", "VOID"] = Field(description="Result status; VOID retires the result.")
    predecessor_result_version: Optional[int] = Field(
        default=None, description="Immediately prior version; null only on version 1."
    )
    reported_at: str = Field(description="Instant this version was reported (per version).")
    received_at: str = Field(description="Local instant this version was imported (ISO 8601).")


class ReceiptAcceptance(BaseModel):
    version_key: str = Field(description="Local row key, '<acceptance_id>#<acceptance_version>'.")
    acceptance_id: str = Field(description="Mill-minted acceptance identity.")
    acceptance_version: int = Field(ge=1, description="Version number; the highest received version is current.")
    release_id: str = Field(description="Release received against.")
    release_version: int = Field(ge=1, description="Exact release version authorized; another version does not apply.")
    lot_id: str = Field(description="Lot received; equals the named release version's lot.")
    received_bushels: float = Field(gt=0, description="Mill's own intake measure in US bushels.")
    unit: Literal["bu"] = Field(description="Bushel unit literal.")
    decision: Literal["ACCEPTED", "DOWNGRADED", "REJECTED"] = Field(description="Mill's inbound decision.")
    reason_code: Optional[Literal["MOISTURE", "AFLATOXIN", "DAMAGE", "WEIGHT_SHORT"]] = Field(
        default=None, description="Null exactly when the decision is ACCEPTED."
    )
    received_at: str = Field(description="Instant custody passed to the mill.")
    predecessor_acceptance_version: Optional[int] = Field(
        default=None, description="Immediately prior version; null only on version 1."
    )
    received_at_local: str = Field(description="Local instant this version was imported (ISO 8601).")


# --------------------------------------------------------------------------- #
# Elevator-owned record models
# --------------------------------------------------------------------------- #
class Lot(BaseModel):
    lot_id: str = Field(description="Elevator-minted lot identity, LOT-2026-####; no peer mints a lot id.")
    grower_id: str = Field(description="Owner of the grain.")
    commodity: Literal["YELLOW_CORN"] = Field(description="Commodity code.")
    bin_id: str = Field(description="Bin assigned at weighing.")
    sample_id: str = Field(description="Elevator-minted sample drawn from this lot.")
    appointment_id: str = Field(description="Delivery appointment this load was weighed against.")
    ticket_id: str = Field(description="Scale ticket that recorded this lot.")
    weighed_at: str = Field(description="Instant the load crossed the elevator scale; custody passed to the elevator then.")


class ScaleTicket(BaseModel):
    version_key: str = Field(description="Local row key, '<ticket_id>#<ticket_version>'.")
    ticket_id: str = Field(description="Elevator-minted ticket identity, TKT-2026-####; shared by all versions.")
    ticket_version: int = Field(ge=1, description="Version number; the highest version is current.")
    appointment_id: str = Field(description="Appointment the load was weighed against.")
    grower_id: str = Field(description="Grower reference id.")
    lot_id: str = Field(description="Lot minted at this weighing.")
    commodity: Literal["YELLOW_CORN"] = Field(description="Commodity code.")
    gross_weight_lb: int = Field(ge=0, description="Scale gross pounds; a scale fact a correction never rewrites.")
    tare_weight_lb: int = Field(ge=0, description="Scale tare pounds; a scale fact a correction never rewrites.")
    net_weight_lb: int = Field(ge=0, description="gross_weight_lb minus tare_weight_lb.")
    net_bushels: float = Field(ge=0, description="net_weight_lb / 56, half-up to two decimals.")
    moisture_percent: float = Field(ge=0, le=100, description="Receiving-meter moisture, or the certifying certificate's value on a CORRECTED version.")
    test_weight_lb_bu: float = Field(ge=0, le=100, description="Receiving-meter test weight, or the certifying certificate's value on a CORRECTED version.")
    status: Literal["FINAL", "CORRECTED", "VOID"] = Field(description="Ticket status; VOID retires the ticket.")
    predecessor_ticket_version: Optional[int] = Field(
        default=None, description="Immediately prior version; null only on version 1."
    )
    weighed_at: str = Field(description="Instant of weighing, preserved unchanged on every CORRECTED and VOID version.")
    sent_at: Optional[str] = Field(default=None, description="Local instant this version was exported; null while unsent.")
    correction_basis_certificate_id: Optional[str] = Field(
        default=None, description="Received certificate whose values a CORRECTED version copied."
    )
    correction_basis_certificate_version: Optional[int] = Field(
        default=None, description="Version of the basis certificate."
    )


class InspectionRequest(BaseModel):
    version_key: str = Field(description="Local row key, '<request_id>#<request_version>'.")
    request_id: str = Field(description="Elevator-minted request identity, GIR-2026-####.")
    request_version: int = Field(ge=1, description="Version number; the highest version is current.")
    lot_id: str = Field(description="Lot being graded.")
    sample_id: str = Field(description="The lot's sample sent for grading.")
    commodity: Literal["YELLOW_CORN"] = Field(description="Commodity code.")
    requested_tests: List[
        Literal["MOISTURE", "TEST_WEIGHT", "DAMAGED_KERNELS", "FOREIGN_MATERIAL"]
    ] = Field(min_length=1, description="Non-empty set of official factors wanted.")
    elevator_site_id: str = Field(description="Elevator site identity, ELEV-IL-0142.")
    submitted_at: str = Field(description="Instant the request was submitted; preserved across withdrawal versions.")
    status: Literal["SUBMITTED", "WITHDRAWN"] = Field(description="Request status.")
    predecessor_request_version: Optional[int] = Field(
        default=None, description="Immediately prior version; null only on version 1."
    )
    sent_at: Optional[str] = Field(default=None, description="Local instant this version was exported.")


class SampleOrder(BaseModel):
    version_key: str = Field(description="Local row key, '<sample_order_id>#<sample_order_version>'.")
    sample_order_id: str = Field(description="Elevator-minted order identity, LSO-2026-####.")
    sample_order_version: int = Field(ge=1, description="Version number; the highest version is current.")
    lot_id: str = Field(description="Lot the sample came from.")
    sample_id: str = Field(description="The lot's sample sent to the laboratory.")
    commodity: Literal["YELLOW_CORN"] = Field(description="Commodity code.")
    analyses: List[Literal["AFLATOXIN_PPB", "VOMITOXIN_PPM", "PROTEIN_PCT"]] = Field(
        min_length=1, description="Non-empty set of analytes ordered."
    )
    sampled_at: str = Field(description="Instant the sample was drawn.")
    status: Literal["SUBMITTED", "WITHDRAWN"] = Field(description="Order status.")
    predecessor_sample_order_version: Optional[int] = Field(
        default=None, description="Immediately prior version; null only on version 1."
    )
    sent_at: Optional[str] = Field(default=None, description="Local instant this version was exported.")


class LotRelease(BaseModel):
    version_key: str = Field(description="Local row key, '<release_id>#<release_version>'.")
    release_id: str = Field(description="Elevator-minted release identity, REL-2026-####.")
    release_version: int = Field(ge=1, description="Version number; the highest version is current.")
    lot_id: str = Field(description="Lot being shipped.")
    commodity: Literal["YELLOW_CORN"] = Field(description="Commodity code.")
    bushels: float = Field(gt=0, description="Bushels authorized for this release.")
    unit: Literal["bu"] = Field(description="Bushel unit literal.")
    moisture_percent: float = Field(ge=0, le=100, description="Echo of the cited certificate version's official moisture.")
    official_certificate_id: str = Field(description="Certificate relied on.")
    official_certificate_version: int = Field(ge=1, description="Exact certificate version relied on.")
    aflatoxin_result_id: str = Field(description="AFLATOXIN_PPB result relied on.")
    aflatoxin_ppb: float = Field(ge=0, description="Value of that aflatoxin result in ppb, echoed.")
    ship_date: str = Field(description="America/Chicago calendar date YYYY-MM-DD the lot ships.")
    transport_mode: Literal["ELEVATOR_TRUCK", "GROWER_TRUCK", "COMMON_CARRIER"] = Field(description="Transport mode.")
    status: Literal["ISSUED", "CORRECTED", "WITHDRAWN"] = Field(description="Release status.")
    predecessor_release_version: Optional[int] = Field(
        default=None, description="Immediately prior version; null only on version 1."
    )
    sent_at: Optional[str] = Field(default=None, description="Local instant this version was exported.")


class SettlementStatement(BaseModel):
    version_key: str = Field(description="Local row key, '<settlement_id>#<settlement_version>'.")
    settlement_id: str = Field(description="Elevator-minted settlement identity, SET-2026-####.")
    settlement_version: int = Field(ge=1, description="Version number; the highest version is current.")
    grower_id: str = Field(description="Grower paid, taken from the ticket.")
    ticket_id: str = Field(description="Scale ticket paid.")
    ticket_version: int = Field(ge=1, description="Exact ticket version relied on.")
    net_bushels: float = Field(ge=0, description="Copied from the cited ticket version.")
    unit: Literal["bu"] = Field(description="Bushel unit literal.")
    price_per_bushel: float = Field(ge=0, description="Posted USD price per bushel for YELLOW_CORN.")
    gross_amount: float = Field(ge=0, description="net_bushels times price_per_bushel, half-up to cents.")
    drying_charge: float = Field(ge=0, description="Drying charge from the elevator's schedule.")
    net_amount: float = Field(description="gross_amount minus drying_charge.")
    currency: Literal["USD"] = Field(description="Currency literal.")
    status: Literal["FINAL", "CORRECTED", "VOID"] = Field(description="Settlement status; VOID retires the payment.")
    predecessor_settlement_version: Optional[int] = Field(
        default=None, description="Immediately prior version; null only on version 1."
    )
    issued_at: str = Field(description="Instant this version was issued (per version).")
    sent_at: Optional[str] = Field(default=None, description="Local instant this version was exported.")


# --------------------------------------------------------------------------- #
# Main state model
# --------------------------------------------------------------------------- #
class MainModel(BaseModel):
    current_time: str = Field(
        default="2026-10-05T13:00:00+00:00",
        description="Runtime-owned current instant (timezone-aware ISO 8601).",
    )

    growers: Dict[str, Grower] = Field(
        default_factory=lambda: {"GRW-0142": Grower(grower_id="GRW-0142", name="Hollis Farm")},
        description="Grower reference rows.",
    )
    elevator_site: ElevatorSite = Field(
        default_factory=lambda: ElevatorSite(
            site_id="ELEV-IL-0142",
            name="Argenta Elevator",
            county="Piatt County",
            state="Illinois",
            time_zone="America/Chicago",
        ),
        description="The elevator's own site record.",
    )
    mill: MillRef = Field(
        default_factory=lambda: MillRef(
            site_id="MILL-SAN-03",
            name="Sangamon Feed Mill",
            receiving_window="06:00-18:00 America/Chicago",
            aflatoxin_ppb_max=20,
            moisture_percent_max=15.0,
        ),
        description="Buyer site record and advisory corn spec.",
    )
    analyte_catalogue: Dict[str, AnalyteSpec] = Field(
        default_factory=lambda: {
            "AFLATOXIN_PPB": AnalyteSpec(code="AFLATOXIN_PPB", unit="ppb"),
            "VOMITOXIN_PPM": AnalyteSpec(code="VOMITOXIN_PPM", unit="ppm"),
            "PROTEIN_PCT": AnalyteSpec(code="PROTEIN_PCT", unit="%"),
        },
        description="Laboratory analyte catalogue with the unit each analyte must carry.",
    )
    drying_schedule: DryingSchedule = Field(
        default_factory=lambda: DryingSchedule(base_moisture_percent=15.0, charge_per_bushel_per_point=0.075),
        description="The elevator's own drying-charge schedule.",
    )
    posted_price_per_bushel: float = Field(
        default=4.12, ge=0, description="Posted USD price per bushel of YELLOW_CORN."
    )
    bins: Dict[str, BinSpec] = Field(
        default_factory=lambda: {
            "BIN-01": BinSpec(bin_id="BIN-01", capacity_bushels=12000.0, quality_band="U.S. NO. 1"),
            "BIN-02": BinSpec(bin_id="BIN-02", capacity_bushels=12000.0, quality_band="U.S. NO. 2"),
            "BIN-03": BinSpec(bin_id="BIN-03", capacity_bushels=10000.0, quality_band="U.S. NO. 2"),
            "BIN-04": BinSpec(bin_id="BIN-04", capacity_bushels=10000.0, quality_band="U.S. NO. 3"),
            "BIN-05": BinSpec(bin_id="BIN-05", capacity_bushels=8000.0, quality_band="U.S. NO. 2"),
            "BIN-06": BinSpec(bin_id="BIN-06", capacity_bushels=8000.0, quality_band="U.S. SAMPLE GRADE"),
        },
        description="Bin map with capacity and assigned quality band.",
    )

    lot_seq: int = Field(default=0, ge=0, description="Last issued lot number.")
    sample_seq: int = Field(default=0, ge=0, description="Last issued sample number.")
    ticket_seq: int = Field(default=0, ge=0, description="Last issued scale-ticket number.")
    request_seq: int = Field(default=0, ge=0, description="Last issued inspection-request number.")
    sample_order_seq: int = Field(default=0, ge=0, description="Last issued sample-order number.")
    release_seq: int = Field(default=0, ge=0, description="Last issued lot-release number.")
    settlement_seq: int = Field(default=0, ge=0, description="Last issued settlement number.")

    delivery_appointments: Dict[str, DeliveryAppointment] = Field(
        default_factory=lambda: {
            "APT-2026-0087#1": DeliveryAppointment(
                version_key="APT-2026-0087#1",
                appointment_id="APT-2026-0087",
                appointment_version=1,
                grower_id="GRW-0142",
                commodity="YELLOW_CORN",
                estimated_bushels=980.0,
                unit="bu",
                delivery_date="2026-10-06",
                window="AM",
                truck_id="TRK-HF-04",
                status="SCHEDULED",
                predecessor_appointment_version=None,
                received_at="2026-10-05T12:40:00Z",
            )
        },
        description="Received Hollis Farm delivery appointments, one row per version.",
    )
    lots: Dict[str, Lot] = Field(default_factory=dict, description="Elevator lots, keyed by lot_id.")
    scale_tickets: Dict[str, ScaleTicket] = Field(
        default_factory=dict, description="Scale tickets, one row per version."
    )
    inspection_requests: Dict[str, InspectionRequest] = Field(
        default_factory=dict, description="Official-grading requests, one row per version."
    )
    inspection_certificates: Dict[str, InspectionCertificate] = Field(
        default_factory=dict, description="Received official certificates, one row per version."
    )
    sample_orders: Dict[str, SampleOrder] = Field(
        default_factory=dict, description="Laboratory sample orders, one row per version."
    )
    lab_results: Dict[str, LabResult] = Field(
        default_factory=dict, description="Received laboratory results, one row per version."
    )
    lot_releases: Dict[str, LotRelease] = Field(
        default_factory=dict, description="Lot releases to the feed mill, one row per version."
    )
    receipt_acceptances: Dict[str, ReceiptAcceptance] = Field(
        default_factory=dict, description="Received mill acceptances, one row per version."
    )
    settlements: Dict[str, SettlementStatement] = Field(
        default_factory=dict, description="Settlement statements, one row per version."
    )


DATABASE_SCHEMA = [
    Grower,
    ElevatorSite,
    MillRef,
    AnalyteSpec,
    DryingSchedule,
    BinSpec,
    DeliveryAppointment,
    InspectionCertificate,
    LabResult,
    ReceiptAcceptance,
    Lot,
    ScaleTicket,
    InspectionRequest,
    SampleOrder,
    LotRelease,
    SettlementStatement,
    MainModel,
]


# --------------------------------------------------------------------------- #
# Authoring policy
# --------------------------------------------------------------------------- #
AUTHORING_POLICY = {
    "seed": [
        "/growers",
        "/elevator_site",
        "/mill",
        "/analyte_catalogue",
        "/drying_schedule",
        "/posted_price_per_bushel",
        "/bins",
        "/delivery_appointments",
        "/lots",
        "/scale_tickets",
        "/inspection_requests",
        "/inspection_certificates",
        "/sample_orders",
        "/lab_results",
        "/lot_releases",
        "/receipt_acceptances",
        "/settlements",
    ],
    "advance": [
        "/delivery_appointments",
        "/inspection_certificates",
        "/lab_results",
        "/receipt_acceptances",
    ],
    "protected": [
        "/current_time",
        "/lot_seq",
        "/sample_seq",
        "/ticket_seq",
        "/request_seq",
        "/sample_order_seq",
        "/release_seq",
        "/settlement_seq",
    ],
    "collections": {
        "/delivery_appointments": {"key": "version_key"},
        "/lots": {"key": "lot_id", "counter": "/lot_seq", "counter_prefix": "LOT-2026-", "counter_offset": 0},
        "/scale_tickets": {"key": "version_key"},
        "/inspection_requests": {"key": "version_key"},
        "/inspection_certificates": {"key": "version_key"},
        "/sample_orders": {"key": "version_key"},
        "/lab_results": {"key": "version_key"},
        "/lot_releases": {"key": "version_key"},
        "/receipt_acceptances": {"key": "version_key"},
        "/settlements": {"key": "version_key"},
    },
}

_VERSIONED = {
    "delivery_appointments": ("appointment_id", "appointment_version"),
    "scale_tickets": ("ticket_id", "ticket_version"),
    "inspection_requests": ("request_id", "request_version"),
    "inspection_certificates": ("certificate_id", "certificate_version"),
    "sample_orders": ("sample_order_id", "sample_order_version"),
    "lab_results": ("result_id", "result_version"),
    "lot_releases": ("release_id", "release_version"),
    "receipt_acceptances": ("acceptance_id", "acceptance_version"),
    "settlements": ("settlement_id", "settlement_version"),
}


def _authoring_current(rows: dict, id_field: str, version_field: str, ident):
    candidates = [row for row in rows.values() if row.get(id_field) == ident]
    if not candidates:
        return None
    return max(candidates, key=lambda row: row.get(version_field))


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Check the version chains, record links and derived totals of an authored state."""
    before = before or {}
    after = after or {}
    for field, (id_field, version_field) in _VERSIONED.items():
        rows = after.get(field) or {}
        groups: Dict[str, List[int]] = {}
        for key, row in rows.items():
            ident = row.get(id_field)
            version = row.get(version_field)
            if key != f"{ident}#{version}":
                raise ValueError(f"{field}[{key}]: row key must equal '{ident}#{version}'.")
            groups.setdefault(ident, []).append(version)
        for ident, versions in groups.items():
            versions.sort()
            if versions != list(range(1, len(versions) + 1)):
                raise ValueError(
                    f"{field}[{ident}]: versions {versions} must be contiguous from 1; "
                    f"accepted next version is {len(versions) + 1}."
                )
            for version in versions:
                row = rows[f"{ident}#{version}"]
                predecessor = row.get("predecessor_" + version_field)
                expected = None if version == 1 else version - 1
                if predecessor != expected:
                    raise ValueError(
                        f"{field}[{ident}#{version}].predecessor_{version_field} must be {expected}; "
                        f"got {predecessor}."
                    )
        previous = before.get(field) or {}
        for key, row in previous.items():
            if rows.get(key) != row:
                raise ValueError(
                    f"{field}[{key}]: a written version is never edited or deleted; "
                    f"supersede it with version {int(row.get(version_field)) + 1} instead."
                )

    growers = after.get("growers") or {}
    bins = after.get("bins") or {}
    catalogue = after.get("analyte_catalogue") or {}
    lots = after.get("lots") or {}
    tickets = after.get("scale_tickets") or {}
    appointments = after.get("delivery_appointments") or {}
    requests = after.get("inspection_requests") or {}
    certificates = after.get("inspection_certificates") or {}
    orders = after.get("sample_orders") or {}
    results = after.get("lab_results") or {}
    releases = after.get("lot_releases") or {}
    acceptances = after.get("receipt_acceptances") or {}
    settlements = after.get("settlements") or {}

    for lot_id, lot in lots.items():
        if lot.get("lot_id") != lot_id:
            raise ValueError(f"lots[{lot_id}].lot_id must be {lot_id}.")
        if lot.get("grower_id") not in growers:
            raise ValueError(
                f"lots[{lot_id}].grower_id {lot.get('grower_id')!r} is not a held grower; "
                f"accepted values: {sorted(growers)}."
            )
        if lot.get("bin_id") not in bins:
            raise ValueError(
                f"lots[{lot_id}].bin_id {lot.get('bin_id')!r} is not on the bin map; "
                f"accepted values: {sorted(bins)}."
            )
        if lot.get("appointment_id") not in {row.get("appointment_id") for row in appointments.values()}:
            raise ValueError(f"lots[{lot_id}].appointment_id {lot.get('appointment_id')!r} is not a received appointment.")
        ticket = tickets.get(f"{lot.get('ticket_id')}#1")
        if ticket is None or ticket.get("lot_id") != lot_id:
            raise ValueError(
                f"lots[{lot_id}].ticket_id {lot.get('ticket_id')!r} does not name a scale ticket of this lot."
            )

    for key, ticket in tickets.items():
        gross = ticket.get("gross_weight_lb")
        tare = ticket.get("tare_weight_lb")
        net = ticket.get("net_weight_lb")
        if not isinstance(gross, int) or not isinstance(tare, int) or gross - tare != net:
            raise ValueError(
                f"scale_tickets[{key}].net_weight_lb must equal gross_weight_lb - tare_weight_lb "
                f"({gross} - {tare})."
            )
        expected = Decimal(net) / Decimal(56)
        expected = float(expected.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))
        if Decimal(str(ticket.get("net_bushels"))) != Decimal(str(expected)):
            raise ValueError(
                f"scale_tickets[{key}].net_bushels must be {expected} (net_weight_lb / 56, half-up to two decimals)."
            )
        if ticket.get("lot_id") not in lots:
            raise ValueError(f"scale_tickets[{key}].lot_id {ticket.get('lot_id')!r} is not a held lot.")
        if ticket.get("appointment_id") not in {row.get("appointment_id") for row in appointments.values()}:
            raise ValueError(
                f"scale_tickets[{key}].appointment_id {ticket.get('appointment_id')!r} is not a received appointment."
            )

    for key, certificate in certificates.items():
        request = _authoring_current(requests, "request_id", "request_version", certificate.get("request_id"))
        if request is None:
            raise ValueError(
                f"inspection_certificates[{key}].request_id {certificate.get('request_id')!r} is not a held inspection request."
            )
        if certificate.get("sample_id") != request.get("sample_id") or certificate.get("lot_id") != request.get("lot_id"):
            raise ValueError(
                f"inspection_certificates[{key}] sample_id/lot_id must equal request "
                f"{request.get('request_id')} ({request.get('sample_id')}/{request.get('lot_id')})."
            )

    for key, result in results.items():
        order = _authoring_current(orders, "sample_order_id", "sample_order_version", result.get("sample_order_id"))
        if order is None:
            raise ValueError(
                f"lab_results[{key}].sample_order_id {result.get('sample_order_id')!r} is not a held sample order."
            )
        spec = catalogue.get(result.get("analyte"))
        if spec is None or spec.get("unit") != result.get("unit"):
            raise ValueError(
                f"lab_results[{key}].unit must be the catalogue unit for analyte {result.get('analyte')!r}; "
                f"accepted value: {(spec or {}).get('unit')}."
            )

    received: Dict[str, Decimal] = {}
    for lot_id in lots:
        lot = lots[lot_id]
        ticket = _authoring_current(tickets, "ticket_id", "ticket_version", lot.get("ticket_id"))
        if ticket is None or ticket.get("status") == "VOID":
            received[lot_id] = Decimal("0.00")
        else:
            received[lot_id] = Decimal(str(ticket.get("net_bushels")))
    released: Dict[str, Decimal] = {lot_id: Decimal("0.00") for lot_id in lots}
    for release_id in sorted({row.get("release_id") for row in releases.values()}):
        current = _authoring_current(releases, "release_id", "release_version", release_id)
        if current is None or current.get("status") == "WITHDRAWN":
            continue
        lot_id = current.get("lot_id")
        if lot_id not in lots:
            raise ValueError(f"lot_releases[{release_id}].lot_id {lot_id!r} is not a held lot.")
        certificate = certificates.get(
            f"{current.get('official_certificate_id')}#{current.get('official_certificate_version')}"
        )
        if certificate is None:
            raise ValueError(
                f"lot_releases[{release_id}].official_certificate_id/version "
                f"{current.get('official_certificate_id')}#{current.get('official_certificate_version')} "
                f"is not a received certificate version."
            )
        if _authoring_current(results, "result_id", "result_version", current.get("aflatoxin_result_id")) is None:
            raise ValueError(
                f"lot_releases[{release_id}].aflatoxin_result_id {current.get('aflatoxin_result_id')!r} "
                f"is not a received lab result."
            )
        released[lot_id] += Decimal(str(current.get("bushels")))
    for lot_id, total in released.items():
        if total > received[lot_id]:
            raise ValueError(
                f"lots[{lot_id}]: non-withdrawn releases total {float(total)} bu but the current ticket "
                f"records {float(received[lot_id])} bu; accepted maximum is {float(received[lot_id])} bu."
            )

    for key, acceptance in acceptances.items():
        release = releases.get(f"{acceptance.get('release_id')}#{acceptance.get('release_version')}")
        if release is None:
            raise ValueError(
                f"receipt_acceptances[{key}].release_version must name a held release version; "
                f"{acceptance.get('release_id')}#{acceptance.get('release_version')} is not held."
            )
        if acceptance.get("lot_id") != release.get("lot_id"):
            raise ValueError(
                f"receipt_acceptances[{key}].lot_id must equal the release's lot {release.get('lot_id')!r}."
            )
        reason = acceptance.get("reason_code")
        if acceptance.get("decision") == "ACCEPTED" and reason is not None:
            raise ValueError(f"receipt_acceptances[{key}].reason_code must be null when decision is ACCEPTED.")
        if acceptance.get("decision") != "ACCEPTED" and reason is None:
            raise ValueError(
                f"receipt_acceptances[{key}].reason_code must be non-null when decision is "
                f"{acceptance.get('decision')}; accepted values: {sorted(REASONS)}."
            )

    price = Decimal(str(after.get("posted_price_per_bushel")))
    schedule = after.get("drying_schedule") or {}
    base = Decimal(str(schedule.get("base_moisture_percent")))
    rate = Decimal(str(schedule.get("charge_per_bushel_per_point")))
    settled: Dict[str, str] = {}
    for settlement_id in sorted({row.get("settlement_id") for row in settlements.values()}):
        current = _authoring_current(settlements, "settlement_id", "settlement_version", settlement_id)
        if current is None or current.get("status") == "VOID":
            continue
        ticket_id = current.get("ticket_id")
        if ticket_id in settled:
            raise ValueError(
                f"settlements[{settlement_id}] and settlements[{settled[ticket_id]}] both pay ticket "
                f"{ticket_id}; only one non-VOID settlement may exist per ticket."
            )
        settled[ticket_id] = settlement_id
        ticket = tickets.get(f"{ticket_id}#{current.get('ticket_version')}")
        if ticket is None:
            raise ValueError(
                f"settlements[{settlement_id}].ticket_version must name a held ticket version; "
                f"{ticket_id}#{current.get('ticket_version')} is not held."
            )
        if Decimal(str(current.get("net_bushels"))) != Decimal(str(ticket.get("net_bushels"))):
            raise ValueError(
                f"settlements[{settlement_id}].net_bushels must equal ticket {ticket_id} version "
                f"{current.get('ticket_version')} net_bushels {ticket.get('net_bushels')}."
            )
        bushels = Decimal(str(ticket.get("net_bushels")))
        points = Decimal(str(ticket.get("moisture_percent"))) - base
        if points < 0:
            points = Decimal("0")
        gross = (bushels * price).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        drying = (bushels * rate * points).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        if Decimal(str(current.get("gross_amount"))) != gross:
            raise ValueError(
                f"settlements[{settlement_id}].gross_amount must be {float(gross)} "
                f"(net_bushels x posted price, half-up to cents)."
            )
        if Decimal(str(current.get("drying_charge"))) != drying:
            raise ValueError(
                f"settlements[{settlement_id}].drying_charge must be {float(drying)} "
                f"(net_bushels x rate x points above the {float(base)} percent base)."
            )
        if Decimal(str(current.get("net_amount"))) != gross - drying:
            raise ValueError(
                f"settlements[{settlement_id}].net_amount must be {float(gross - drying)} "
                f"(gross_amount minus drying_charge)."
            )


# --------------------------------------------------------------------------- #
# Wire serializers
# --------------------------------------------------------------------------- #
def _appointment_wire(row: DeliveryAppointment) -> dict:
    return {
        "appointment_id": row.appointment_id,
        "appointment_version": row.appointment_version,
        "grower_id": row.grower_id,
        "commodity": row.commodity,
        "estimated_bushels": row.estimated_bushels,
        "unit": row.unit,
        "delivery_date": row.delivery_date,
        "window": row.window,
        "truck_id": row.truck_id,
        "status": row.status,
        "predecessor_appointment_version": row.predecessor_appointment_version,
    }


def _ticket_wire(row: ScaleTicket) -> dict:
    return {
        "ticket_id": row.ticket_id,
        "ticket_version": row.ticket_version,
        "appointment_id": row.appointment_id,
        "grower_id": row.grower_id,
        "lot_id": row.lot_id,
        "commodity": row.commodity,
        "gross_weight_lb": row.gross_weight_lb,
        "tare_weight_lb": row.tare_weight_lb,
        "net_weight_lb": row.net_weight_lb,
        "net_bushels": row.net_bushels,
        "moisture_percent": row.moisture_percent,
        "test_weight_lb_bu": row.test_weight_lb_bu,
        "status": row.status,
        "predecessor_ticket_version": row.predecessor_ticket_version,
        "weighed_at": row.weighed_at,
    }


def _request_wire(row: InspectionRequest) -> dict:
    return {
        "request_id": row.request_id,
        "request_version": row.request_version,
        "lot_id": row.lot_id,
        "sample_id": row.sample_id,
        "commodity": row.commodity,
        "requested_tests": list(row.requested_tests),
        "elevator_site_id": row.elevator_site_id,
        "submitted_at": row.submitted_at,
        "status": row.status,
        "predecessor_request_version": row.predecessor_request_version,
    }


def _certificate_wire(row: InspectionCertificate) -> dict:
    return {
        "certificate_id": row.certificate_id,
        "certificate_version": row.certificate_version,
        "request_id": row.request_id,
        "sample_id": row.sample_id,
        "lot_id": row.lot_id,
        "commodity": row.commodity,
        "official_grade": row.official_grade,
        "moisture_percent": row.moisture_percent,
        "test_weight_lb_bu": row.test_weight_lb_bu,
        "damaged_kernels_percent": row.damaged_kernels_percent,
        "foreign_material_percent": row.foreign_material_percent,
        "status": row.status,
        "predecessor_certificate_version": row.predecessor_certificate_version,
        "issued_at": row.issued_at,
    }


def _order_wire(row: SampleOrder) -> dict:
    return {
        "sample_order_id": row.sample_order_id,
        "sample_order_version": row.sample_order_version,
        "lot_id": row.lot_id,
        "sample_id": row.sample_id,
        "commodity": row.commodity,
        "analyses": list(row.analyses),
        "sampled_at": row.sampled_at,
        "status": row.status,
        "predecessor_sample_order_version": row.predecessor_sample_order_version,
    }


def _result_wire(row: LabResult) -> dict:
    return {
        "result_id": row.result_id,
        "result_version": row.result_version,
        "sample_order_id": row.sample_order_id,
        "sample_id": row.sample_id,
        "lot_id": row.lot_id,
        "analyte": row.analyte,
        "value": row.value,
        "unit": row.unit,
        "method": row.method,
        "status": row.status,
        "predecessor_result_version": row.predecessor_result_version,
        "reported_at": row.reported_at,
    }


def _release_wire(row: LotRelease) -> dict:
    return {
        "release_id": row.release_id,
        "release_version": row.release_version,
        "lot_id": row.lot_id,
        "commodity": row.commodity,
        "bushels": row.bushels,
        "unit": row.unit,
        "moisture_percent": row.moisture_percent,
        "official_certificate_id": row.official_certificate_id,
        "official_certificate_version": row.official_certificate_version,
        "aflatoxin_result_id": row.aflatoxin_result_id,
        "aflatoxin_ppb": row.aflatoxin_ppb,
        "ship_date": row.ship_date,
        "transport_mode": row.transport_mode,
        "status": row.status,
        "predecessor_release_version": row.predecessor_release_version,
    }


def _acceptance_wire(row: ReceiptAcceptance) -> dict:
    return {
        "acceptance_id": row.acceptance_id,
        "acceptance_version": row.acceptance_version,
        "release_id": row.release_id,
        "release_version": row.release_version,
        "lot_id": row.lot_id,
        "received_bushels": row.received_bushels,
        "unit": row.unit,
        "decision": row.decision,
        "reason_code": row.reason_code,
        "received_at": row.received_at,
        "predecessor_acceptance_version": row.predecessor_acceptance_version,
        "received_at_local": row.received_at_local,
    }


def _settlement_wire(row: SettlementStatement) -> dict:
    return {
        "settlement_id": row.settlement_id,
        "settlement_version": row.settlement_version,
        "grower_id": row.grower_id,
        "ticket_id": row.ticket_id,
        "ticket_version": row.ticket_version,
        "net_bushels": row.net_bushels,
        "unit": row.unit,
        "price_per_bushel": row.price_per_bushel,
        "gross_amount": row.gross_amount,
        "drying_charge": row.drying_charge,
        "net_amount": row.net_amount,
        "currency": row.currency,
        "status": row.status,
        "predecessor_settlement_version": row.predecessor_settlement_version,
        "issued_at": row.issued_at,
    }


# --------------------------------------------------------------------------- #
# Tools
# --------------------------------------------------------------------------- #
class ArgentaElevator:
    """Scale master and merchandiser console at Argenta Elevator (ELEV-IL-0142)."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # -- internal helpers --------------------------------------------------- #
    def _stage(self) -> MainModel:
        return self.config.model_copy(deep=True)

    def _commit(self, cfg: MainModel) -> None:
        _assert_finite_tree(cfg.model_dump(), "state")
        self.config = cfg

    # ------------------------------------------------------------------ #
    # Inbound peer records
    # ------------------------------------------------------------------ #
    @tool
    def import_delivery_appointment(
        self,
        appointment_id: str,
        appointment_version: int,
        grower_id: str,
        commodity: str,
        estimated_bushels: float,
        unit: str,
        delivery_date: str,
        window: str,
        truck_id: str,
        status: str,
        predecessor_appointment_version: Optional[int],
    ) -> dict:
        """Receive one version of a Hollis Farm delivery appointment exactly as the grower exported it.

        Appointments are versioned per appointment_id; the highest received version is current and a
        current WITHDRAWN version blocks weighing. A version that is already held is refused without a write.

        Args:
            appointment_id: Grower-minted appointment identity, e.g. 'APT-2026-0087'.
            appointment_version: Version being delivered; 1 for a new appointment_id, else highest held + 1.
            grower_id: Grower reference id; the held grower is 'GRW-0142'.
            commodity: Must be 'YELLOW_CORN'.
            estimated_bushels: Grower's estimate in US bushels, greater than 0; not a gate on the weighed quantity.
            unit: Must be 'bu'.
            delivery_date: America/Chicago calendar date the grower intends to deliver, YYYY-MM-DD.
            window: 'AM' or 'PM' delivery window on delivery_date.
            truck_id: Grower truck identifier, e.g. 'TRK-HF-04'.
            status: 'SCHEDULED' authorizes weighing; 'WITHDRAWN' removes the authorizing intent.
            predecessor_appointment_version: Immediately prior version; null only on version 1.

        Returns:
            The stored appointment version with every wire value, its local received_at and is_current.
        """
        try:
            return self._impl_import_delivery_appointment(
                appointment_id,
                appointment_version,
                grower_id,
                commodity,
                estimated_bushels,
                unit,
                delivery_date,
                window,
                truck_id,
                status,
                predecessor_appointment_version,
            )
        except _Refusal as refusal:
            return refusal.envelope()

    def _impl_import_delivery_appointment(
        self,
        appointment_id,
        appointment_version,
        grower_id,
        commodity,
        estimated_bushels,
        unit,
        delivery_date,
        window,
        truck_id,
        status,
        predecessor_appointment_version,
    ) -> dict:
        cfg = self._stage()
        appointment_id = _str_arg(appointment_id, "appointment_id")
        version = _int_arg(appointment_version, "appointment_version", 1)
        grower_id = _str_arg(grower_id, "grower_id")
        if grower_id not in cfg.growers:
            raise _Refusal(
                "VALIDATION_ERROR",
                f"grower_id {grower_id!r} is not a held grower reference; accepted values: {sorted(cfg.growers)}.",
                "grower_id",
            )
        _enum(commodity, "commodity", (COMMODITY,))
        estimate = _finite(estimated_bushels, "estimated_bushels")
        if estimate <= 0:
            raise _Refusal("VALIDATION_ERROR", "estimated_bushels must be greater than 0.", "estimated_bushels")
        _enum(unit, "unit", ("bu",))
        _parse_date(delivery_date, "delivery_date")
        _enum(window, "window", WINDOWS)
        truck_id = _str_arg(truck_id, "truck_id")
        _enum(status, "status", APPOINTMENT_STATUSES)
        predecessor = _opt_int_arg(predecessor_appointment_version, "predecessor_appointment_version")

        held = _group(cfg.delivery_appointments, "appointment_id", "appointment_version", appointment_id)
        if any(row.appointment_version == version for row in held):
            raise _Refusal(
                "DUPLICATE_IMPORT",
                f"appointment {appointment_id} version {version} is already held; no write was made.",
                "appointment_version",
            )
        if not held:
            if version != 1 or predecessor is not None:
                raise _Refusal(
                    "CONFLICT",
                    f"appointment {appointment_id} has no held version; appointment_version must be 1 and "
                    f"predecessor_appointment_version null.",
                    "appointment_version",
                )
        else:
            latest = held[-1].appointment_version
            if version != latest + 1 or predecessor != latest:
                raise _Refusal(
                    "CONFLICT",
                    f"appointment_version {version} does not follow held version {latest}; "
                    f"predecessor_appointment_version must be {latest}.",
                    "appointment_version",
                )

        row = DeliveryAppointment(
            version_key=_version_key(appointment_id, version),
            appointment_id=appointment_id,
            appointment_version=version,
            grower_id=grower_id,
            commodity=commodity,
            estimated_bushels=estimate,
            unit=unit,
            delivery_date=delivery_date,
            window=window,
            truck_id=truck_id,
            status=status,
            predecessor_appointment_version=predecessor,
            received_at=_now_iso(cfg),
        )
        cfg.delivery_appointments[row.version_key] = row
        self._commit(cfg)

        output = _appointment_wire(row)
        output["received_at"] = row.received_at
        output["is_current"] = True
        return output

    @tool
    def import_inspection_certificate(
        self,
        certificate_id: str,
        certificate_version: int,
        request_id: str,
        sample_id: str,
        lot_id: str,
        commodity: str,
        official_grade: str,
        moisture_percent: float,
        test_weight_lb_bu: float,
        damaged_kernels_percent: float,
        foreign_material_percent: float,
        status: str,
        predecessor_certificate_version: Optional[int],
        issued_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
    ) -> dict:
        """File one version of Prairie Grain Inspection's official grading of an elevator sample.

        The certificate must grade a sample of a request this elevator holds, and one certificate_id grades
        exactly one sample for its whole life. issued_at is the instant grading was performed and must equal
        the instant recorded on version 1 of the same certificate.

        Args:
            certificate_id: Inspectorate-minted certificate identity, e.g. 'OGC-2026-0219'.
            certificate_version: Version being delivered; 1 for a new certificate_id, else highest held + 1.
            request_id: The held inspection request graded.
            sample_id: Sample graded; must equal that request's sample.
            lot_id: Lot the sample came from; must equal that request's lot.
            commodity: Must be 'YELLOW_CORN'.
            official_grade: 'U.S. NO. 1 YELLOW CORN', 'U.S. NO. 2 YELLOW CORN', 'U.S. NO. 3 YELLOW CORN' or 'U.S. SAMPLE GRADE'.
            moisture_percent: Official moisture, 0-100 with one decimal.
            test_weight_lb_bu: Official test weight in lb/bu with one decimal.
            damaged_kernels_percent: Official damaged kernels, 0-100 with one decimal.
            foreign_material_percent: Official foreign material, 0-100 with one decimal.
            status: 'FINAL', 'CORRECTED' or 'VOID'; VOID retires the grading.
            predecessor_certificate_version: Immediately prior version; null only on version 1.
            issued_at: Timezone-aware ISO 8601 instant grading was performed; identical on every version.

        Returns:
            The stored certificate version with every wire value, its local received_at and is_current.
        """
        try:
            return self._impl_import_inspection_certificate(
                certificate_id,
                certificate_version,
                request_id,
                sample_id,
                lot_id,
                commodity,
                official_grade,
                moisture_percent,
                test_weight_lb_bu,
                damaged_kernels_percent,
                foreign_material_percent,
                status,
                predecessor_certificate_version,
                issued_at,
            )
        except _Refusal as refusal:
            return refusal.envelope()

    def _impl_import_inspection_certificate(
        self,
        certificate_id,
        certificate_version,
        request_id,
        sample_id,
        lot_id,
        commodity,
        official_grade,
        moisture_percent,
        test_weight_lb_bu,
        damaged_kernels_percent,
        foreign_material_percent,
        status,
        predecessor_certificate_version,
        issued_at,
    ) -> dict:
        cfg = self._stage()
        certificate_id = _str_arg(certificate_id, "certificate_id")
        version = _int_arg(certificate_version, "certificate_version", 1)
        request_id = _str_arg(request_id, "request_id")
        sample_id = _str_arg(sample_id, "sample_id")
        lot_id = _str_arg(lot_id, "lot_id")
        _enum(commodity, "commodity", (COMMODITY,))
        _enum(official_grade, "official_grade", GRADES)
        moisture = _one_decimal(moisture_percent, "moisture_percent", 0.0, 100.0)
        test_weight = _one_decimal(test_weight_lb_bu, "test_weight_lb_bu", 0.0, 100.0, strict_positive=True)
        damaged = _one_decimal(damaged_kernels_percent, "damaged_kernels_percent", 0.0, 100.0)
        foreign = _one_decimal(foreign_material_percent, "foreign_material_percent", 0.0, 100.0)
        _enum(status, "status", TICKET_STATUSES)
        predecessor = _opt_int_arg(predecessor_certificate_version, "predecessor_certificate_version")
        issued = _parse_instant(issued_at, "issued_at")

        request = _current(cfg.inspection_requests, "request_id", "request_version", request_id)
        if request is None:
            raise _Refusal(
                "NOT_FOUND",
                f"inspection request {request_id} is not held; the certificate must grade a request this elevator sent.",
                "request_id",
            )
        if sample_id != request.sample_id:
            raise _Refusal(
                "VALIDATION_ERROR",
                f"sample_id {sample_id!r} must equal request {request_id} sample {request.sample_id!r}.",
                "sample_id",
            )
        if lot_id != request.lot_id:
            raise _Refusal(
                "VALIDATION_ERROR",
                f"lot_id {lot_id!r} must equal request {request_id} lot {request.lot_id!r}.",
                "lot_id",
            )

        held = _group(cfg.inspection_certificates, "certificate_id", "certificate_version", certificate_id)
        if any(row.certificate_version == version for row in held):
            raise _Refusal(
                "DUPLICATE_IMPORT",
                f"certificate {certificate_id} version {version} is already held; no write was made.",
                "certificate_version",
            )
        if not held:
            if version != 1 or predecessor is not None:
                raise _Refusal(
                    "CONFLICT",
                    f"certificate {certificate_id} has no held version; certificate_version must be 1 and "
                    f"predecessor_certificate_version null.",
                    "certificate_version",
                )
        else:
            latest = held[-1].certificate_version
            if version != latest + 1 or predecessor != latest:
                raise _Refusal(
                    "CONFLICT",
                    f"certificate_version {version} does not follow held version {latest}; "
                    f"predecessor_certificate_version must be {latest}.",
                    "certificate_version",
                )
            if held[0].sample_id != sample_id:
                raise _Refusal(
                    "CONFLICT",
                    f"certificate {certificate_id} already grades sample {held[0].sample_id!r}; "
                    f"one certificate grades one sample, so sample_id must stay {held[0].sample_id!r}.",
                    "sample_id",
                )
            if _parse_instant(held[0].issued_at, "issued_at") != issued:
                raise _Refusal(
                    "VALIDATION_ERROR",
                    f"issued_at {issued_at!r} must equal the instant recorded on certificate version 1 "
                    f"({held[0].issued_at}).",
                    "issued_at",
                )
        submitted = _parse_instant(request.submitted_at, "submitted_at")
        if issued < submitted:
            raise _Refusal(
                "VALIDATION_ERROR",
                f"issued_at {issued_at!r} precedes request {request_id} submitted_at {request.submitted_at}.",
                "issued_at",
            )
        if issued > _now_dt(cfg):
            raise _Refusal(
                "VALIDATION_ERROR",
                f"issued_at {issued_at!r} is later than current_time {cfg.current_time}.",
                "issued_at",
            )

        row = InspectionCertificate(
            version_key=_version_key(certificate_id, version),
            certificate_id=certificate_id,
            certificate_version=version,
            request_id=request_id,
            sample_id=sample_id,
            lot_id=lot_id,
            commodity=commodity,
            official_grade=official_grade,
            moisture_percent=moisture,
            test_weight_lb_bu=test_weight,
            damaged_kernels_percent=damaged,
            foreign_material_percent=foreign,
            status=status,
            predecessor_certificate_version=predecessor,
            issued_at=issued_at,
            received_at=_now_iso(cfg),
        )
        cfg.inspection_certificates[row.version_key] = row
        self._commit(cfg)

        output = _certificate_wire(row)
        output["received_at"] = row.received_at
        output["is_current"] = True
        return output

    @tool
    def import_lab_result(
        self,
        result_id: str,
        result_version: int,
        sample_order_id: str,
        sample_id: str,
        lot_id: str,
        analyte: str,
        value: float,
        unit: str,
        method: str,
        status: str,
        predecessor_result_version: Optional[int],
        reported_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
    ) -> dict:
        """File one CornBelt Laboratory analyte result; each record covers exactly one analyte.

        A two-analyte order yields two result ids sharing sample_order_id. The unit is fixed by the analyte:
        'ppb' for AFLATOXIN_PPB, 'ppm' for VOMITOXIN_PPM and '%' for PROTEIN_PCT.

        Args:
            result_id: Laboratory-minted result identity, e.g. 'LAB-2026-0588'.
            result_version: Version being delivered; 1 for a new result_id, else highest held + 1.
            sample_order_id: The held sample order analysed.
            sample_id: Sample analysed; must equal the order's sample.
            lot_id: Lot the sample came from; must equal the order's lot.
            analyte: 'AFLATOXIN_PPB', 'VOMITOXIN_PPM' or 'PROTEIN_PCT'.
            value: Measured value in the analyte's unit, zero or greater.
            unit: 'ppb', 'ppm' or '%', fixed by the analyte.
            method: 'HPLC', 'ELISA' or 'NIR'.
            status: 'FINAL', 'CORRECTED' or 'VOID'; VOID retires the result.
            predecessor_result_version: Immediately prior version; null only on version 1.
            reported_at: Timezone-aware ISO 8601 instant this version was reported.

        Returns:
            The stored result version with every wire value, its local received_at and is_current.
        """
        try:
            return self._impl_import_lab_result(
                result_id,
                result_version,
                sample_order_id,
                sample_id,
                lot_id,
                analyte,
                value,
                unit,
                method,
                status,
                predecessor_result_version,
                reported_at,
            )
        except _Refusal as refusal:
            return refusal.envelope()

    def _impl_import_lab_result(
        self,
        result_id,
        result_version,
        sample_order_id,
        sample_id,
        lot_id,
        analyte,
        value,
        unit,
        method,
        status,
        predecessor_result_version,
        reported_at,
    ) -> dict:
        cfg = self._stage()
        result_id = _str_arg(result_id, "result_id")
        version = _int_arg(result_version, "result_version", 1)
        sample_order_id = _str_arg(sample_order_id, "sample_order_id")
        sample_id = _str_arg(sample_id, "sample_id")
        lot_id = _str_arg(lot_id, "lot_id")
        _enum(analyte, "analyte", ANALYTES)
        measured = _finite(value, "value")
        if measured < 0:
            raise _Refusal("VALIDATION_ERROR", "value must be zero or greater.", "value")
        spec = cfg.analyte_catalogue.get(analyte)
        if spec is None:
            raise _Refusal(
                "VALIDATION_ERROR",
                f"analyte {analyte!r} is not on the laboratory catalogue; accepted values: {sorted(cfg.analyte_catalogue)}.",
                "analyte",
            )
        if not isinstance(unit, str) or unit != spec.unit:
            raise _Refusal(
                "VALIDATION_ERROR",
                f"unit {unit!r} is not valid for analyte {analyte}; use {spec.unit!r}.",
                "unit",
            )
        _enum(method, "method", LAB_METHODS)
        _enum(status, "status", TICKET_STATUSES)
        predecessor = _opt_int_arg(predecessor_result_version, "predecessor_result_version")
        reported = _parse_instant(reported_at, "reported_at")

        order = _current(cfg.sample_orders, "sample_order_id", "sample_order_version", sample_order_id)
        if order is None:
            raise _Refusal(
                "NOT_FOUND",
                f"sample order {sample_order_id} is not held; the result must analyse an order this elevator sent.",
                "sample_order_id",
            )
        if sample_id != order.sample_id:
            raise _Refusal(
                "VALIDATION_ERROR",
                f"sample_id {sample_id!r} must equal order {sample_order_id} sample {order.sample_id!r}.",
                "sample_id",
            )
        if lot_id != order.lot_id:
            raise _Refusal(
                "VALIDATION_ERROR",
                f"lot_id {lot_id!r} must equal order {sample_order_id} lot {order.lot_id!r}.",
                "lot_id",
            )

        held = _group(cfg.lab_results, "result_id", "result_version", result_id)
        if any(row.result_version == version for row in held):
            raise _Refusal(
                "DUPLICATE_IMPORT",
                f"result {result_id} version {version} is already held; no write was made.",
                "result_version",
            )
        if not held:
            if version != 1 or predecessor is not None:
                raise _Refusal(
                    "CONFLICT",
                    f"result {result_id} has no held version; result_version must be 1 and "
                    f"predecessor_result_version null.",
                    "result_version",
                )
        else:
            latest = held[-1].result_version
            if version != latest + 1 or predecessor != latest:
                raise _Refusal(
                    "CONFLICT",
                    f"result_version {version} does not follow held version {latest}; "
                    f"predecessor_result_version must be {latest}.",
                    "result_version",
                )
            if held[0].analyte != analyte:
                raise _Refusal(
                    "CONFLICT",
                    f"result {result_id} already reports analyte {held[0].analyte}; result_id must keep its analyte.",
                    "analyte",
                )

        sampled = _parse_instant(order.sampled_at, "sampled_at")
        if reported < sampled:
            raise _Refusal(
                "VALIDATION_ERROR",
                f"reported_at {reported_at!r} precedes order {sample_order_id} sampled_at {order.sampled_at}.",
                "reported_at",
            )
        if reported > _now_dt(cfg):
            raise _Refusal(
                "VALIDATION_ERROR",
                f"reported_at {reported_at!r} is later than current_time {cfg.current_time}.",
                "reported_at",
            )

        row = LabResult(
            version_key=_version_key(result_id, version),
            result_id=result_id,
            result_version=version,
            sample_order_id=sample_order_id,
            sample_id=sample_id,
            lot_id=lot_id,
            analyte=analyte,
            value=measured,
            unit=unit,
            method=method,
            status=status,
            predecessor_result_version=predecessor,
            reported_at=reported_at,
            received_at=_now_iso(cfg),
        )
        cfg.lab_results[row.version_key] = row
        self._commit(cfg)

        output = _result_wire(row)
        output["received_at"] = row.received_at
        output["is_current"] = True
        return output

    @tool
    def import_receipt_acceptance(
        self,
        acceptance_id: str,
        acceptance_version: int,
        release_id: str,
        release_version: int,
        lot_id: str,
        received_bushels: float,
        unit: str,
        decision: str,
        reason_code: Optional[str],
        received_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        predecessor_acceptance_version: Optional[int],
    ) -> dict:
        """Record Sangamon Feed Mill's receipt decision for one exported release version.

        The named release version must already have been exported to the mill; an acceptance authorizes only
        that version, so a corrected release version needs a fresh acceptance. Custody passes to the mill at
        received_at. The mill's own received bushels are retained and never written back to the release.

        Args:
            acceptance_id: Mill-minted acceptance identity, e.g. 'ACC-2026-0064'.
            acceptance_version: Version being delivered; 1 for a new acceptance_id, else highest held + 1.
            release_id: Release received against.
            release_version: Exact exported release version authorized.
            lot_id: Lot received; must equal that release version's lot.
            received_bushels: Mill's intake bushels, greater than 0.
            unit: Must be 'bu'.
            decision: 'ACCEPTED', 'DOWNGRADED' or 'REJECTED'.
            reason_code: Null exactly when decision is 'ACCEPTED'; otherwise 'MOISTURE', 'AFLATOXIN', 'DAMAGE' or 'WEIGHT_SHORT'.
            received_at: Timezone-aware ISO 8601 instant custody passed to the mill.
            predecessor_acceptance_version: Immediately prior version; null only on version 1.

        Returns:
            The stored acceptance version with every wire value, its local received_at_local and is_current.
        """
        try:
            return self._impl_import_receipt_acceptance(
                acceptance_id,
                acceptance_version,
                release_id,
                release_version,
                lot_id,
                received_bushels,
                unit,
                decision,
                reason_code,
                received_at,
                predecessor_acceptance_version,
            )
        except _Refusal as refusal:
            return refusal.envelope()

    def _impl_import_receipt_acceptance(
        self,
        acceptance_id,
        acceptance_version,
        release_id,
        release_version,
        lot_id,
        received_bushels,
        unit,
        decision,
        reason_code,
        received_at,
        predecessor_acceptance_version,
    ) -> dict:
        cfg = self._stage()
        acceptance_id = _str_arg(acceptance_id, "acceptance_id")
        version = _int_arg(acceptance_version, "acceptance_version", 1)
        release_id = _str_arg(release_id, "release_id")
        named_version = _int_arg(release_version, "release_version", 1)
        lot_id = _str_arg(lot_id, "lot_id")
        received = _finite(received_bushels, "received_bushels")
        if received <= 0:
            raise _Refusal("VALIDATION_ERROR", "received_bushels must be greater than 0.", "received_bushels")
        _enum(unit, "unit", ("bu",))
        _enum(decision, "decision", DECISIONS)
        if decision == "ACCEPTED":
            if reason_code is not None:
                raise _Refusal(
                    "VALIDATION_ERROR", "reason_code must be null when decision is ACCEPTED.", "reason_code"
                )
            reason = None
        else:
            if reason_code is None:
                raise _Refusal(
                    "VALIDATION_ERROR",
                    f"reason_code must be non-null when decision is {decision}; accepted values: {sorted(REASONS)}.",
                    "reason_code",
                )
            reason = _enum(reason_code, "reason_code", REASONS)
        mill_instant = _parse_instant(received_at, "received_at")
        predecessor = _opt_int_arg(predecessor_acceptance_version, "predecessor_acceptance_version")

        release = cfg.lot_releases.get(_version_key(release_id, named_version))
        if release is None or release.sent_at is None:
            raise _Refusal(
                "VALIDATION_ERROR",
                f"release {release_id} version {named_version} has not been exported to the mill; an acceptance may "
                f"only name an exported release version.",
                "release_version",
            )
        if lot_id != release.lot_id:
            raise _Refusal(
                "VALIDATION_ERROR",
                f"lot_id {lot_id!r} must equal release {release_id} version {named_version} lot {release.lot_id!r}.",
                "lot_id",
            )

        held = _group(cfg.receipt_acceptances, "acceptance_id", "acceptance_version", acceptance_id)
        if any(row.acceptance_version == version for row in held):
            raise _Refusal(
                "DUPLICATE_IMPORT",
                f"acceptance {acceptance_id} version {version} is already held; no write was made.",
                "acceptance_version",
            )
        if not held:
            if version != 1 or predecessor is not None:
                raise _Refusal(
                    "CONFLICT",
                    f"acceptance {acceptance_id} has no held version; acceptance_version must be 1 and "
                    f"predecessor_acceptance_version null.",
                    "acceptance_version",
                )
        else:
            latest = held[-1].acceptance_version
            if version != latest + 1 or predecessor != latest:
                raise _Refusal(
                    "CONFLICT",
                    f"acceptance_version {version} does not follow held version {latest}; "
                    f"predecessor_acceptance_version must be {latest}.",
                    "acceptance_version",
                )

        if mill_instant < _parse_instant(release.sent_at, "sent_at"):
            raise _Refusal(
                "VALIDATION_ERROR",
                f"received_at {received_at!r} precedes the export of release {release_id} version "
                f"{named_version} at {release.sent_at}.",
                "received_at",
            )
        if mill_instant > _now_dt(cfg):
            raise _Refusal(
                "VALIDATION_ERROR",
                f"received_at {received_at!r} is later than current_time {cfg.current_time}.",
                "received_at",
            )

        row = ReceiptAcceptance(
            version_key=_version_key(acceptance_id, version),
            acceptance_id=acceptance_id,
            acceptance_version=version,
            release_id=release_id,
            release_version=named_version,
            lot_id=lot_id,
            received_bushels=received,
            unit=unit,
            decision=decision,
            reason_code=reason,
            received_at=received_at,
            predecessor_acceptance_version=predecessor,
            received_at_local=_now_iso(cfg),
        )
        cfg.receipt_acceptances[row.version_key] = row
        self._commit(cfg)

        output = _acceptance_wire(row)
        output["is_current"] = True
        return output

    # ------------------------------------------------------------------ #
    # Wheighing and scale tickets
    # ------------------------------------------------------------------ #
    @tool
    def weigh_inbound_load(
        self,
        appointment_id: str,
        weighed_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        gross_weight_lb: int,
        tare_weight_lb: int,
        moisture_percent: float,
        test_weight_lb_bu: float,
    ) -> dict:
        """Record the truck-scale readings for an inbound load against a currently SCHEDULED appointment.

        Mints the lot, the sample and scale-ticket version 1 (unsent). net_weight_lb is gross minus tare and
        net_bushels is net_weight_lb / 56 half-up to two decimals; the load is binned in the lowest-numbered bin
        with capacity. A WITHDRAWN current appointment or an appointment already weighed is refused.

        Args:
            appointment_id: Held appointment whose current version must be 'SCHEDULED', e.g. 'APT-2026-0087'.
            weighed_at: Timezone-aware ISO 8601 instant of weighing; not later than the current time and not before the appointment version was received.
            gross_weight_lb: Scale gross weight in whole pounds.
            tare_weight_lb: Scale tare weight in whole pounds; must not exceed gross.
            moisture_percent: Receiving-meter moisture, 0-100, stored at one decimal.
            test_weight_lb_bu: Receiving-meter test weight in lb/bu, greater than 0, stored at one decimal.

        Returns:
            The new ticket (wire values plus sent_at null), the minted lot, the assigned bin_id and window_match,
            an advisory flag that is false when weighed_at falls outside the appointment's date and window.
        """
        try:
            return self._impl_weigh_inbound_load(
                appointment_id, weighed_at, gross_weight_lb, tare_weight_lb, moisture_percent, test_weight_lb_bu
            )
        except _Refusal as refusal:
            return refusal.envelope()

    def _impl_weigh_inbound_load(
        self,
        appointment_id,
        weighed_at,
        gross_weight_lb,
        tare_weight_lb,
        moisture_percent,
        test_weight_lb_bu,
    ) -> dict:
        cfg = self._stage()
        appointment_id = _str_arg(appointment_id, "appointment_id")
        _str_arg(weighed_at, "weighed_at")
        weighed = _parse_instant(weighed_at, "weighed_at")
        gross = _int_arg(gross_weight_lb, "gross_weight_lb", 0)
        tare = _int_arg(tare_weight_lb, "tare_weight_lb", 0)
        if gross <= 0:
            raise _Refusal("VALIDATION_ERROR", "gross_weight_lb must be greater than 0.", "gross_weight_lb")
        if gross < tare:
            raise _Refusal(
                "VALIDATION_ERROR",
                f"tare_weight_lb {tare} must not exceed gross_weight_lb {gross}.",
                "tare_weight_lb",
            )
        moisture_raw = _finite(moisture_percent, "moisture_percent")
        if moisture_raw < 0 or moisture_raw > 100:
            raise _Refusal("VALIDATION_ERROR", "moisture_percent must be between 0 and 100.", "moisture_percent")
        test_weight_raw = _finite(test_weight_lb_bu, "test_weight_lb_bu")
        if test_weight_raw <= 0 or test_weight_raw > 100:
            raise _Refusal(
                "VALIDATION_ERROR", "test_weight_lb_bu must be greater than 0 and at most 100.", "test_weight_lb_bu"
            )
        moisture = _round_half_up(moisture_raw, "0.1")
        test_weight = _round_half_up(test_weight_raw, "0.1")

        appointment = _current(cfg.delivery_appointments, "appointment_id", "appointment_version", appointment_id)
        if appointment is None:
            raise _Refusal("NOT_FOUND", f"delivery appointment {appointment_id} is not held.", "appointment_id")
        if appointment.status == "WITHDRAWN":
            raise _Refusal(
                "CONFLICT",
                f"appointment {appointment_id} is WITHDRAWN at version {appointment.appointment_version} and "
                f"cannot be weighed.",
                "appointment_id",
            )
        for ticket_id in sorted({row.ticket_id for row in cfg.scale_tickets.values()}):
            current_ticket = _current(cfg.scale_tickets, "ticket_id", "ticket_version", ticket_id)
            if current_ticket is None:
                continue
            if current_ticket.appointment_id == appointment_id and current_ticket.status != "VOID":
                raise _Refusal(
                    "CONFLICT",
                    f"appointment {appointment_id} has already been weighed on ticket {ticket_id} version "
                    f"{current_ticket.ticket_version}; void that ticket before weighing the load again.",
                    "appointment_id",
                )
        received = _parse_instant(appointment.received_at, "received_at")
        if weighed < received:
            raise _Refusal(
                "VALIDATION_ERROR",
                f"weighed_at {weighed_at!r} precedes receipt of appointment {appointment_id} at "
                f"{appointment.received_at}.",
                "weighed_at",
            )
        if weighed > _now_dt(cfg):
            raise _Refusal(
                "VALIDATION_ERROR",
                f"weighed_at {weighed_at!r} is later than current_time {cfg.current_time}.",
                "weighed_at",
            )

        net_weight_lb = gross - tare
        net_bushels = _bushels_from_pounds(net_weight_lb)
        load = Decimal(str(net_bushels))

        bin_id = None
        for candidate in sorted(cfg.bins):
            room = Decimal(str(cfg.bins[candidate].capacity_bushels)) - _bin_occupancy(cfg, candidate)
            if room >= load:
                bin_id = candidate
                break
        if bin_id is None:
            raise _Refusal(
                "VALIDATION_ERROR",
                f"no bin in {', '.join(sorted(cfg.bins))} has capacity for {net_bushels} bu; release grain from a bin "
                f"to make room.",
                "bin_id",
            )

        lot_id = _next_id(cfg, "lot_seq", "LOT-2026-", 4, _taken(cfg.lots, "lot_id"))
        sample_id = _next_id(cfg, "sample_seq", "SMP-2026-", 5, {lot.sample_id for lot in cfg.lots.values()})
        ticket_id = _next_id(
            cfg, "ticket_seq", "TKT-2026-", 4, _taken(cfg.scale_tickets, "ticket_id")
        )

        ticket = ScaleTicket(
            version_key=_version_key(ticket_id, 1),
            ticket_id=ticket_id,
            ticket_version=1,
            appointment_id=appointment_id,
            grower_id=appointment.grower_id,
            lot_id=lot_id,
            commodity=COMMODITY,
            gross_weight_lb=gross,
            tare_weight_lb=tare,
            net_weight_lb=net_weight_lb,
            net_bushels=net_bushels,
            moisture_percent=moisture,
            test_weight_lb_bu=test_weight,
            status="FINAL",
            predecessor_ticket_version=None,
            weighed_at=weighed_at,
            sent_at=None,
            correction_basis_certificate_id=None,
            correction_basis_certificate_version=None,
        )
        lot = Lot(
            lot_id=lot_id,
            grower_id=appointment.grower_id,
            commodity=COMMODITY,
            bin_id=bin_id,
            sample_id=sample_id,
            appointment_id=appointment_id,
            ticket_id=ticket_id,
            weighed_at=weighed_at,
        )
        cfg.scale_tickets[ticket.version_key] = ticket
        cfg.lots[lot_id] = lot

        try:
            local = weighed.astimezone(ZoneInfo(cfg.elevator_site.time_zone))
        except Exception:
            raise _Refusal(
                "VALIDATION_ERROR",
                f"time zone {cfg.elevator_site.time_zone!r} is not available to compute the delivery window match.",
                "weighed_at",
            )
        window_match = local.date().isoformat() == appointment.delivery_date and (
            (appointment.window == "AM" and local.hour < 12) or (appointment.window == "PM" and local.hour >= 12)
        )

        self._commit(cfg)

        ticket_output = _ticket_wire(ticket)
        ticket_output["sent_at"] = ticket.sent_at
        lot_output = {
            "lot_id": lot.lot_id,
            "grower_id": lot.grower_id,
            "commodity": lot.commodity,
            "bin_id": lot.bin_id,
            "sample_id": lot.sample_id,
            "appointment_id": lot.appointment_id,
            "ticket_id": lot.ticket_id,
            "weighed_at": lot.weighed_at,
        }
        return {
            "ticket": ticket_output,
            "lot": lot_output,
            "bin_id": bin_id,
            "window_match": window_match,
        }

    @tool
    def revise_scale_ticket(
        self,
        ticket_id: str,
        status: Literal["CORRECTED", "VOID"],
    ) -> dict:
        """Retire or certificate-correct a scale ticket through its own version path.

        'VOID' rewrites the current version in place when it has not been exported, otherwise appends version N+1,
        and leaves the ticket retired so the appointment can be weighed again; because retirement zeroes the lot's
        received bushels it is refused while the lot still has bushels released, so withdraw those releases first.
        'CORRECTED' requires an already exported ticket and a current non-VOID inspection certificate for the lot;
        it appends version N+1 copying that certificate's moisture and test weight while preserving the original
        weights and weighed_at.

        Args:
            ticket_id: Held scale ticket, e.g. 'TKT-2026-0412'.
            status: 'CORRECTED' copies the current certificate's moisture and test weight; 'VOID' retires the ticket.

        Returns:
            The resulting version with its status, predecessor, preserved scale facts, the correction basis
            (certificate id and version) or null, and sent_at null because it must still be exported.
        """
        try:
            return self._impl_revise_scale_ticket(ticket_id, status)
        except _Refusal as refusal:
            return refusal.envelope()

    def _impl_revise_scale_ticket(self, ticket_id, status) -> dict:
        cfg = self._stage()
        ticket_id = _str_arg(ticket_id, "ticket_id")
        _enum(status, "status", ("CORRECTED", "VOID"))

        current = _current(cfg.scale_tickets, "ticket_id", "ticket_version", ticket_id)
        if current is None:
            raise _Refusal("NOT_FOUND", f"scale ticket {ticket_id} is not held.", "ticket_id")
        if current.status == "VOID":
            raise _Refusal(
                "CONFLICT",
                f"ticket {ticket_id} is already VOID at version {current.ticket_version}; it cannot be revised again.",
                "ticket_id",
            )

        if status == "VOID":
            released = _lot_released(cfg, current.lot_id)
            if released > 0:
                raise _Refusal(
                    "CONFLICT",
                    f"ticket {ticket_id} cannot be VOID: lot {current.lot_id} still has {float(released)} bu on "
                    f"non-withdrawn releases, and voiding the ticket would leave the lot with 0.0 bu received; "
                    f"withdraw those releases first.",
                    "ticket_id",
                )
            if current.sent_at is None:
                row = current.model_copy(update={"status": "VOID"})
            else:
                version = current.ticket_version + 1
                row = ScaleTicket(
                    version_key=_version_key(ticket_id, version),
                    ticket_id=ticket_id,
                    ticket_version=version,
                    appointment_id=current.appointment_id,
                    grower_id=current.grower_id,
                    lot_id=current.lot_id,
                    commodity=current.commodity,
                    gross_weight_lb=current.gross_weight_lb,
                    tare_weight_lb=current.tare_weight_lb,
                    net_weight_lb=current.net_weight_lb,
                    net_bushels=current.net_bushels,
                    moisture_percent=current.moisture_percent,
                    test_weight_lb_bu=current.test_weight_lb_bu,
                    status="VOID",
                    predecessor_ticket_version=current.ticket_version,
                    weighed_at=current.weighed_at,
                    sent_at=None,
                    correction_basis_certificate_id=current.correction_basis_certificate_id,
                    correction_basis_certificate_version=current.correction_basis_certificate_version,
                )
            cfg.scale_tickets[row.version_key] = row
            self._commit(cfg)
            return {
                "ticket_id": row.ticket_id,
                "ticket_version": row.ticket_version,
                "status": row.status,
                "predecessor_ticket_version": row.predecessor_ticket_version,
                "net_weight_lb": row.net_weight_lb,
                "net_bushels": row.net_bushels,
                "moisture_percent": row.moisture_percent,
                "test_weight_lb_bu": row.test_weight_lb_bu,
                "weighed_at": row.weighed_at,
                "correction_basis": None,
                "sent_at": row.sent_at,
            }

        if current.sent_at is None:
            raise _Refusal(
                "CONFLICT",
                f"ticket {ticket_id} version {current.ticket_version} has not been exported; export it before "
                f"asking for a certificate-grounded correction.",
                "ticket_id",
            )
        certificate = _current_certificate(cfg, current.lot_id)
        if certificate is None:
            raise _Refusal(
                "CONFLICT",
                f"No current certificate: lot {current.lot_id} has no received non-VOID inspection certificate.",
                "ticket_id",
            )
        if (
            _decimal(certificate.moisture_percent) == _decimal(current.moisture_percent)
            and _decimal(certificate.test_weight_lb_bu) == _decimal(current.test_weight_lb_bu)
        ):
            raise _Refusal(
                "CONFLICT",
                f"ticket {ticket_id} already carries certificate {certificate.certificate_id} version "
                f"{certificate.certificate_version} moisture and test weight; there is nothing to correct.",
                "ticket_id",
            )

        version = current.ticket_version + 1
        row = ScaleTicket(
            version_key=_version_key(ticket_id, version),
            ticket_id=ticket_id,
            ticket_version=version,
            appointment_id=current.appointment_id,
            grower_id=current.grower_id,
            lot_id=current.lot_id,
            commodity=current.commodity,
            gross_weight_lb=current.gross_weight_lb,
            tare_weight_lb=current.tare_weight_lb,
            net_weight_lb=current.net_weight_lb,
            net_bushels=current.net_bushels,
            moisture_percent=certificate.moisture_percent,
            test_weight_lb_bu=certificate.test_weight_lb_bu,
            status="CORRECTED",
            predecessor_ticket_version=current.ticket_version,
            weighed_at=current.weighed_at,
            sent_at=None,
            correction_basis_certificate_id=certificate.certificate_id,
            correction_basis_certificate_version=certificate.certificate_version,
        )
        cfg.scale_tickets[row.version_key] = row
        self._commit(cfg)
        return {
            "ticket_id": row.ticket_id,
            "ticket_version": row.ticket_version,
            "status": row.status,
            "predecessor_ticket_version": row.predecessor_ticket_version,
            "net_weight_lb": row.net_weight_lb,
            "net_bushels": row.net_bushels,
            "moisture_percent": row.moisture_percent,
            "test_weight_lb_bu": row.test_weight_lb_bu,
            "weighed_at": row.weighed_at,
            "correction_basis": {
                "certificate_id": row.correction_basis_certificate_id,
                "certificate_version": row.correction_basis_certificate_version,
            },
            "sent_at": row.sent_at,
        }

    @tool
    def export_scale_ticket(self, ticket_id: str) -> dict:
        """Send the pending version of a scale ticket to Hollis Farm on the declared scale_ticket handoff.

        The current version must not already have been exported. FINAL, CORRECTED and VOID versions all travel
        the same way. Sending stamps the local export instant.

        Args:
            ticket_id: Scale ticket whose current unsent version is to be sent, e.g. 'TKT-2026-0412'.

        Returns:
            Exactly the scale_ticket wire payload: identity and version, appointment, lot, weights, bushels,
            moisture, test weight, status, predecessor and weighed_at.
        """
        try:
            return self._impl_export_scale_ticket(ticket_id)
        except _Refusal as refusal:
            return refusal.envelope()

    def _impl_export_scale_ticket(self, ticket_id) -> dict:
        cfg = self._stage()
        ticket_id = _str_arg(ticket_id, "ticket_id")
        current = _current(cfg.scale_tickets, "ticket_id", "ticket_version", ticket_id)
        if current is None:
            raise _Refusal("NOT_FOUND", f"scale ticket {ticket_id} is not held.", "ticket_id")
        if current.sent_at is not None:
            raise _Refusal(
                "CONFLICT",
                f"Ticket {ticket_id} version {current.ticket_version} has already been exported; revise the ticket instead.",
                "ticket_id",
            )
        row = current.model_copy(update={"sent_at": _now_iso(cfg)})
        cfg.scale_tickets[row.version_key] = row
        self._commit(cfg)
        return _ticket_wire(row)

    # ------------------------------------------------------------------ #
    # Grading and laboratory orders
    # ------------------------------------------------------------------ #
    @tool
    def export_inspection_request(
        self,
        request_id: Optional[str] = None,
        lot_id: Optional[str] = None,
        requested_tests: Optional[List[str]] = None,
        status: Literal["SUBMITTED", "WITHDRAWN"] = "SUBMITTED",
    ) -> dict:
        """Open or withdraw the elevator's official-grading request and send it to Prairie Grain Inspection.

        Omit request_id to open version 1 for a lot's sample with a non-empty list of wanted factors; supply
        request_id with status 'WITHDRAWN' to append a withdrawal version. A withdrawal repeats the request's lot,
        sample, factors and submitted_at.

        Args:
            request_id: Omit to open a new request; supply a held request id such as 'GIR-2026-0219' to withdraw it.
            lot_id: Lot whose sample is graded; required when opening.
            requested_tests: Non-empty array of 'MOISTURE', 'TEST_WEIGHT', 'DAMAGED_KERNELS', 'FOREIGN_MATERIAL'; required when opening.
            status: 'SUBMITTED' for a new request (default); 'WITHDRAWN' to withdraw the named request.

        Returns:
            The inspection_request wire payload that was sent: identity, version, lot, sample, factors,
            elevator site, submitted_at, status and predecessor.
        """
        try:
            return self._impl_export_inspection_request(request_id, lot_id, requested_tests, status)
        except _Refusal as refusal:
            return refusal.envelope()

    def _impl_export_inspection_request(self, request_id, lot_id, requested_tests, status) -> dict:
        cfg = self._stage()
        _enum(status, "status", ("SUBMITTED", "WITHDRAWN"))

        if request_id is None:
            if status != "SUBMITTED":
                raise _Refusal(
                    "VALIDATION_ERROR",
                    "a new inspection request is opened with status SUBMITTED; supply request_id to withdraw one.",
                    "status",
                )
            lot_id = _str_arg(lot_id, "lot_id")
            tests = _enum_list(requested_tests, "requested_tests", REQUESTED_TESTS)
            lot = cfg.lots.get(lot_id)
            if lot is None:
                raise _Refusal("NOT_FOUND", f"lot {lot_id} is not held.", "lot_id")
            request_id = _next_id(
                cfg, "request_seq", "GIR-2026-", 4, _taken(cfg.inspection_requests, "request_id")
            )
            now = _now_iso(cfg)
            row = InspectionRequest(
                version_key=_version_key(request_id, 1),
                request_id=request_id,
                request_version=1,
                lot_id=lot.lot_id,
                sample_id=lot.sample_id,
                commodity=COMMODITY,
                requested_tests=tests,
                elevator_site_id=cfg.elevator_site.site_id,
                submitted_at=now,
                status="SUBMITTED",
                predecessor_request_version=None,
                sent_at=now,
            )
        else:
            if status != "WITHDRAWN":
                raise _Refusal(
                    "VALIDATION_ERROR",
                    f"request {request_id} cannot be re-sent as SUBMITTED; supply status WITHDRAWN to withdraw it.",
                    "status",
                )
            request_id = _str_arg(request_id, "request_id")
            current = _current(cfg.inspection_requests, "request_id", "request_version", request_id)
            if current is None:
                raise _Refusal("NOT_FOUND", f"inspection request {request_id} is not held.", "request_id")
            if current.status != "SUBMITTED":
                raise _Refusal(
                    "CONFLICT",
                    f"request {request_id} is already WITHDRAWN at version {current.request_version}.",
                    "request_id",
                )
            version = current.request_version + 1
            row = InspectionRequest(
                version_key=_version_key(request_id, version),
                request_id=request_id,
                request_version=version,
                lot_id=current.lot_id,
                sample_id=current.sample_id,
                commodity=current.commodity,
                requested_tests=list(current.requested_tests),
                elevator_site_id=current.elevator_site_id,
                submitted_at=current.submitted_at,
                status="WITHDRAWN",
                predecessor_request_version=current.request_version,
                sent_at=_now_iso(cfg),
            )

        cfg.inspection_requests[row.version_key] = row
        self._commit(cfg)
        return _request_wire(row)

    @tool
    def export_sample_order(
        self,
        sample_order_id: Optional[str] = None,
        lot_id: Optional[str] = None,
        analyses: Optional[List[str]] = None,
        sampled_at: Optional[Annotated[str, Field(json_schema_extra={"format": "date-time"})]] = None,
        status: Literal["SUBMITTED", "WITHDRAWN"] = "SUBMITTED",
    ) -> dict:
        """Open or withdraw the elevator's laboratory sample order and send it to CornBelt Laboratory.

        Omit sample_order_id to open version 1 for a lot's sample with a non-empty list of analytes; supply
        sample_order_id with status 'WITHDRAWN' to append a withdrawal version that repeats the order's lot,
        sample, analytes and sampled_at.

        Args:
            sample_order_id: Omit to open a new order; supply a held order id such as 'LSO-2026-0341' to withdraw it.
            lot_id: Lot whose sample is analysed; required when opening.
            analyses: Non-empty array of 'AFLATOXIN_PPB', 'VOMITOXIN_PPM', 'PROTEIN_PCT'; required when opening.
            sampled_at: Timezone-aware ISO 8601 instant the sample was drawn; required when opening and not before the lot's weighing.
            status: 'SUBMITTED' for a new order (default); 'WITHDRAWN' to withdraw the named order.

        Returns:
            The sample_order wire payload that was sent: identity, version, lot, sample, analytes, sampled_at,
            status and predecessor.
        """
        try:
            return self._impl_export_sample_order(sample_order_id, lot_id, analyses, sampled_at, status)
        except _Refusal as refusal:
            return refusal.envelope()

    def _impl_export_sample_order(self, sample_order_id, lot_id, analyses, sampled_at, status) -> dict:
        cfg = self._stage()
        _enum(status, "status", ("SUBMITTED", "WITHDRAWN"))

        if sample_order_id is None:
            if status != "SUBMITTED":
                raise _Refusal(
                    "VALIDATION_ERROR",
                    "a new sample order is opened with status SUBMITTED; supply sample_order_id to withdraw one.",
                    "status",
                )
            lot_id = _str_arg(lot_id, "lot_id")
            ordered = _enum_list(analyses, "analyses", ANALYTES)
            lot = cfg.lots.get(lot_id)
            if lot is None:
                raise _Refusal("NOT_FOUND", f"lot {lot_id} is not held.", "lot_id")
            _str_arg(sampled_at, "sampled_at")
            drawn = _parse_instant(sampled_at, "sampled_at")
            weighed = _parse_instant(lot.weighed_at, "weighed_at")
            if drawn < weighed:
                raise _Refusal(
                    "VALIDATION_ERROR",
                    f"sampled_at {sampled_at!r} precedes the lot's weighing at {lot.weighed_at}.",
                    "sampled_at",
                )
            if drawn > _now_dt(cfg):
                raise _Refusal(
                    "VALIDATION_ERROR",
                    f"sampled_at {sampled_at!r} is later than current_time {cfg.current_time}.",
                    "sampled_at",
                )
            sample_order_id = _next_id(
                cfg, "sample_order_seq", "LSO-2026-", 4, _taken(cfg.sample_orders, "sample_order_id")
            )
            row = SampleOrder(
                version_key=_version_key(sample_order_id, 1),
                sample_order_id=sample_order_id,
                sample_order_version=1,
                lot_id=lot.lot_id,
                sample_id=lot.sample_id,
                commodity=COMMODITY,
                analyses=ordered,
                sampled_at=sampled_at,
                status="SUBMITTED",
                predecessor_sample_order_version=None,
                sent_at=_now_iso(cfg),
            )
        else:
            if status != "WITHDRAWN":
                raise _Refusal(
                    "VALIDATION_ERROR",
                    f"sample order {sample_order_id} cannot be re-sent as SUBMITTED; supply status WITHDRAWN to withdraw it.",
                    "status",
                )
            sample_order_id = _str_arg(sample_order_id, "sample_order_id")
            current = _current(cfg.sample_orders, "sample_order_id", "sample_order_version", sample_order_id)
            if current is None:
                raise _Refusal("NOT_FOUND", f"sample order {sample_order_id} is not held.", "sample_order_id")
            if current.status != "SUBMITTED":
                raise _Refusal(
                    "CONFLICT",
                    f"sample order {sample_order_id} is already WITHDRAWN at version {current.sample_order_version}.",
                    "sample_order_id",
                )
            version = current.sample_order_version + 1
            row = SampleOrder(
                version_key=_version_key(sample_order_id, version),
                sample_order_id=sample_order_id,
                sample_order_version=version,
                lot_id=current.lot_id,
                sample_id=current.sample_id,
                commodity=current.commodity,
                analyses=list(current.analyses),
                sampled_at=current.sampled_at,
                status="WITHDRAWN",
                predecessor_sample_order_version=current.sample_order_version,
                sent_at=_now_iso(cfg),
            )

        cfg.sample_orders[row.version_key] = row
        self._commit(cfg)
        return _order_wire(row)

    # ------------------------------------------------------------------ #
    # Releases and settlement
    # ------------------------------------------------------------------ #
    @tool
    def export_lot_release(
        self,
        release_id: Optional[str] = None,
        lot_id: Optional[str] = None,
        bushels: Optional[float] = None,
        ship_date: Optional[str] = None,
        transport_mode: Optional[str] = None,
        status: Literal["ISSUED", "CORRECTED", "WITHDRAWN"] = "ISSUED",
    ) -> dict:
        """Issue, correct or withdraw the elevator's authorization to ship lot bushels to Sangamon Feed Mill.

        Issuing cites the lot's current non-VOID certificate version and current AFLATOXIN_PPB result, echoes the
        certificate's moisture and may not exceed the lot's remaining balance. Correcting appends a version that
        re-cites current evidence and needs a fresh mill acceptance; withdrawing returns its bushels to the balance.

        Args:
            release_id: Omit to issue a new release; supply a held release id such as 'REL-2026-0078' to correct or withdraw it.
            lot_id: Lot to ship; required when issuing.
            bushels: Bushels authorized, greater than 0 and no more than the lot's remaining balance; required when issuing, defaults to the prior value when correcting.
            ship_date: America/Chicago calendar date YYYY-MM-DD; required when issuing.
            transport_mode: 'ELEVATOR_TRUCK', 'GROWER_TRUCK' or 'COMMON_CARRIER'; required when issuing.
            status: 'ISSUED' for a new release (default), 'CORRECTED' or 'WITHDRAWN' for the named release_id.

        Returns:
            The lot_release wire payload that was sent: identity, version, lot, bushels, the cited certificate and
            aflatoxin evidence, ship date, transport mode, status and predecessor.
        """
        try:
            return self._impl_export_lot_release(release_id, lot_id, bushels, ship_date, transport_mode, status)
        except _Refusal as refusal:
            return refusal.envelope()

    def _impl_export_lot_release(self, release_id, lot_id, bushels, ship_date, transport_mode, status) -> dict:
        cfg = self._stage()
        _enum(status, "status", RELEASE_STATUSES)
        # Bushels are checked on every path, so a non-finite quantity is never written or echoed.
        supplied_bushels = None if bushels is None else _numeric_arg(bushels, "bushels")

        if release_id is None:
            if status != "ISSUED":
                raise _Refusal(
                    "VALIDATION_ERROR",
                    "a new lot release is issued with status ISSUED; supply release_id to correct or withdraw one.",
                    "status",
                )
            lot_id = _str_arg(lot_id, "lot_id")
            lot = cfg.lots.get(lot_id)
            if lot is None:
                raise _Refusal("NOT_FOUND", f"lot {lot_id} is not held.", "lot_id")
            if supplied_bushels is None:
                raise _Refusal("VALIDATION_ERROR", "bushels is required when issuing a new release.", "bushels")
            amount_dec = supplied_bushels
            amount = float(amount_dec)
            _parse_date(ship_date, "ship_date")
            _enum(transport_mode, "transport_mode", TRANSPORT_MODES)
            available = _lot_received(cfg, lot_id) - _lot_released(cfg, lot_id)
            if amount_dec <= 0:
                raise _Refusal("VALIDATION_ERROR", "bushels must be greater than 0.", "bushels")
            if amount_dec > available:
                raise _Refusal(
                    "VALIDATION_ERROR",
                    f"bushels {amount} exceeds the lot's remaining balance of {float(available)} bu.",
                    "bushels",
                )
            certificate = _current_certificate(cfg, lot_id)
            if certificate is None:
                raise _Refusal(
                    "CONFLICT",
                    f"No current certificate: lot {lot_id} has no received non-VOID inspection certificate.",
                    "lot_id",
                )
            aflatoxin = _current_aflatoxin(cfg, lot_id)
            if aflatoxin is None:
                raise _Refusal(
                    "CONFLICT",
                    f"No aflatoxin evidence: lot {lot_id} has no current non-VOID AFLATOXIN_PPB result.",
                    "lot_id",
                )
            release_id = _next_id(
                cfg, "release_seq", "REL-2026-", 4, _taken(cfg.lot_releases, "release_id")
            )
            row = LotRelease(
                version_key=_version_key(release_id, 1),
                release_id=release_id,
                release_version=1,
                lot_id=lot_id,
                commodity=COMMODITY,
                bushels=amount,
                unit="bu",
                moisture_percent=certificate.moisture_percent,
                official_certificate_id=certificate.certificate_id,
                official_certificate_version=certificate.certificate_version,
                aflatoxin_result_id=aflatoxin.result_id,
                aflatoxin_ppb=aflatoxin.value,
                ship_date=ship_date,
                transport_mode=transport_mode,
                status="ISSUED",
                predecessor_release_version=None,
                sent_at=_now_iso(cfg),
            )
        else:
            if status == "ISSUED":
                raise _Refusal(
                    "VALIDATION_ERROR",
                    f"release {release_id} already exists; supply status CORRECTED or WITHDRAWN to change it.",
                    "status",
                )
            release_id = _str_arg(release_id, "release_id")
            current = _current(cfg.lot_releases, "release_id", "release_version", release_id)
            if current is None:
                raise _Refusal("NOT_FOUND", f"lot release {release_id} is not held.", "release_id")
            if current.status == "WITHDRAWN":
                raise _Refusal(
                    "CONFLICT",
                    f"release {release_id} is already WITHDRAWN at version {current.release_version}.",
                    "release_id",
                )
            version = current.release_version + 1
            if status == "WITHDRAWN":
                row = LotRelease(
                    version_key=_version_key(release_id, version),
                    release_id=release_id,
                    release_version=version,
                    lot_id=current.lot_id,
                    commodity=current.commodity,
                    bushels=current.bushels,
                    unit=current.unit,
                    moisture_percent=current.moisture_percent,
                    official_certificate_id=current.official_certificate_id,
                    official_certificate_version=current.official_certificate_version,
                    aflatoxin_result_id=current.aflatoxin_result_id,
                    aflatoxin_ppb=current.aflatoxin_ppb,
                    ship_date=current.ship_date,
                    transport_mode=current.transport_mode,
                    status="WITHDRAWN",
                    predecessor_release_version=current.release_version,
                    sent_at=_now_iso(cfg),
                )
            else:
                amount_dec = _decimal(current.bushels) if supplied_bushels is None else supplied_bushels
                amount = float(amount_dec)
                date_value = current.ship_date if ship_date is None else ship_date
                mode_value = current.transport_mode if transport_mode is None else transport_mode
                _parse_date(date_value, "ship_date")
                _enum(mode_value, "transport_mode", TRANSPORT_MODES)
                if amount_dec <= 0:
                    raise _Refusal("VALIDATION_ERROR", "bushels must be greater than 0.", "bushels")
                available = _lot_received(cfg, current.lot_id) - _lot_released(
                    cfg, current.lot_id, exclude_release_id=release_id
                )
                if amount_dec > available:
                    raise _Refusal(
                        "VALIDATION_ERROR",
                        f"bushels {amount} exceeds the lot's remaining balance of {float(available)} bu.",
                        "bushels",
                    )
                certificate = _current_certificate(cfg, current.lot_id)
                if certificate is None:
                    raise _Refusal(
                        "CONFLICT",
                        f"No current certificate: lot {current.lot_id} has no received non-VOID inspection certificate.",
                        "release_id",
                    )
                aflatoxin = _current_aflatoxin(cfg, current.lot_id)
                if aflatoxin is None:
                    raise _Refusal(
                        "CONFLICT",
                        f"No aflatoxin evidence: lot {current.lot_id} has no current non-VOID AFLATOXIN_PPB result.",
                        "release_id",
                    )
                row = LotRelease(
                    version_key=_version_key(release_id, version),
                    release_id=release_id,
                    release_version=version,
                    lot_id=current.lot_id,
                    commodity=current.commodity,
                    bushels=amount,
                    unit="bu",
                    moisture_percent=certificate.moisture_percent,
                    official_certificate_id=certificate.certificate_id,
                    official_certificate_version=certificate.certificate_version,
                    aflatoxin_result_id=aflatoxin.result_id,
                    aflatoxin_ppb=aflatoxin.value,
                    ship_date=date_value,
                    transport_mode=mode_value,
                    status="CORRECTED",
                    predecessor_release_version=current.release_version,
                    sent_at=_now_iso(cfg),
                )

        cfg.lot_releases[row.version_key] = row
        self._commit(cfg)
        return _release_wire(row)

    @tool
    def export_settlement_statement(
        self,
        ticket_id: Optional[str] = None,
        settlement_id: Optional[str] = None,
        status: Literal["FINAL", "CORRECTED", "VOID"] = "FINAL",
    ) -> dict:
        """Issue, correct or void the elevator's payment statement for a scale ticket and send it to the grower.

        Amounts are always derived, never caller supplied: net_bushels comes from the cited ticket version, the
        price is the elevator's posted YELLOW_CORN price, drying is charged on delivered bushels above the
        schedule's base moisture, and net_amount is gross minus drying. Only one non-VOID statement exists per ticket.

        Args:
            ticket_id: Scale ticket to pay; required when issuing a new statement.
            settlement_id: Held statement to correct or void, e.g. 'SET-2026-0311'; omit when issuing.
            status: 'FINAL' for a new statement (default), 'CORRECTED' or 'VOID' for the named settlement_id.

        Returns:
            The settlement_statement wire payload that was sent: identity, version, grower, cited ticket version,
            bushels, posted price, gross amount, drying charge, net amount, currency, status and issued_at.
        """
        try:
            return self._impl_export_settlement_statement(ticket_id, settlement_id, status)
        except _Refusal as refusal:
            return refusal.envelope()

    def _impl_export_settlement_statement(self, ticket_id, settlement_id, status) -> dict:
        cfg = self._stage()
        _enum(status, "status", ("FINAL", "CORRECTED", "VOID"))

        if settlement_id is None:
            if status != "FINAL":
                raise _Refusal(
                    "VALIDATION_ERROR",
                    "a new settlement is issued with status FINAL; supply settlement_id to correct or void one.",
                    "status",
                )
            ticket_id = _str_arg(ticket_id, "ticket_id")
            ticket = _current(cfg.scale_tickets, "ticket_id", "ticket_version", ticket_id)
            if ticket is None:
                raise _Refusal("NOT_FOUND", f"scale ticket {ticket_id} is not held.", "ticket_id")
            if ticket.status == "VOID":
                raise _Refusal(
                    "CONFLICT",
                    f"Ticket {ticket_id} is VOID at version {ticket.ticket_version} and cannot be settled; "
                    f"void the existing statement instead.",
                    "ticket_id",
                )
            for existing_id in sorted({row.settlement_id for row in cfg.settlements.values()}):
                existing = _current(cfg.settlements, "settlement_id", "settlement_version", existing_id)
                if existing is None:
                    continue
                if existing.ticket_id == ticket_id and existing.status != "VOID":
                    raise _Refusal(
                        "CONFLICT",
                        f"ticket {ticket_id} is already settled by {existing_id} version "
                        f"{existing.settlement_version}; correct or void that statement instead.",
                        "ticket_id",
                    )
            price, gross, drying, net = _settlement_amounts(cfg, ticket.net_bushels, ticket.moisture_percent)
            settlement_id = _next_id(
                cfg, "settlement_seq", "SET-2026-", 4, _taken(cfg.settlements, "settlement_id")
            )
            now = _now_iso(cfg)
            row = SettlementStatement(
                version_key=_version_key(settlement_id, 1),
                settlement_id=settlement_id,
                settlement_version=1,
                grower_id=ticket.grower_id,
                ticket_id=ticket.ticket_id,
                ticket_version=ticket.ticket_version,
                net_bushels=ticket.net_bushels,
                unit="bu",
                price_per_bushel=price,
                gross_amount=gross,
                drying_charge=drying,
                net_amount=net,
                currency="USD",
                status="FINAL",
                predecessor_settlement_version=None,
                issued_at=now,
                sent_at=now,
            )
        else:
            if status == "FINAL":
                raise _Refusal(
                    "VALIDATION_ERROR",
                    f"settlement {settlement_id} already exists; supply status CORRECTED or VOID to change it.",
                    "status",
                )
            settlement_id = _str_arg(settlement_id, "settlement_id")
            current = _current(cfg.settlements, "settlement_id", "settlement_version", settlement_id)
            if current is None:
                raise _Refusal("NOT_FOUND", f"settlement {settlement_id} is not held.", "settlement_id")
            if current.status == "VOID":
                raise _Refusal(
                    "CONFLICT",
                    f"settlement {settlement_id} is already VOID at version {current.settlement_version}.",
                    "settlement_id",
                )
            version = current.settlement_version + 1
            if status == "VOID":
                row = SettlementStatement(
                    version_key=_version_key(settlement_id, version),
                    settlement_id=settlement_id,
                    settlement_version=version,
                    grower_id=current.grower_id,
                    ticket_id=current.ticket_id,
                    ticket_version=current.ticket_version,
                    net_bushels=current.net_bushels,
                    unit=current.unit,
                    price_per_bushel=current.price_per_bushel,
                    gross_amount=current.gross_amount,
                    drying_charge=current.drying_charge,
                    net_amount=current.net_amount,
                    currency=current.currency,
                    status="VOID",
                    predecessor_settlement_version=current.settlement_version,
                    issued_at=_now_iso(cfg),
                    sent_at=_now_iso(cfg),
                )
            else:
                ticket = _current(cfg.scale_tickets, "ticket_id", "ticket_version", current.ticket_id)
                if ticket is None:
                    raise _Refusal(
                        "NOT_FOUND",
                        f"scale ticket {current.ticket_id} cited by settlement {settlement_id} is not held.",
                        "settlement_id",
                    )
                if ticket.status == "VOID":
                    raise _Refusal(
                        "CONFLICT",
                        f"Ticket {current.ticket_id} is VOID at version {ticket.ticket_version} and cannot be settled; "
                        f"void the existing statement instead.",
                        "ticket_id",
                    )
                price, gross, drying, net = _settlement_amounts(
                    cfg, ticket.net_bushels, ticket.moisture_percent
                )
                row = SettlementStatement(
                    version_key=_version_key(settlement_id, version),
                    settlement_id=settlement_id,
                    settlement_version=version,
                    grower_id=ticket.grower_id,
                    ticket_id=ticket.ticket_id,
                    ticket_version=ticket.ticket_version,
                    net_bushels=ticket.net_bushels,
                    unit="bu",
                    price_per_bushel=price,
                    gross_amount=gross,
                    drying_charge=drying,
                    net_amount=net,
                    currency="USD",
                    status="CORRECTED",
                    predecessor_settlement_version=current.settlement_version,
                    issued_at=_now_iso(cfg),
                    sent_at=_now_iso(cfg),
                )

        cfg.settlements[row.version_key] = row
        self._commit(cfg)
        return _settlement_wire(row)

    # ------------------------------------------------------------------ #
    # Readbacks
    # ------------------------------------------------------------------ #
    @tool
    def list_delivery_appointments(
        self,
        appointment_id: Optional[str] = None,
        grower_id: Optional[str] = None,
        delivery_date: Optional[str] = None,
        status: Optional[str] = None,
    ) -> dict:
        """Read back every received delivery-appointment version with all wire values.

        Returns every stored version that matches the supplied filters, ordered by appointment_id then version,
        marking the highest version of each appointment as current so the operator can weigh against it.

        Args:
            appointment_id: Optional exact appointment identity filter, e.g. 'APT-2026-0087'.
            grower_id: Optional grower filter; the held grower is 'GRW-0142'.
            delivery_date: Optional America/Chicago delivery date filter, YYYY-MM-DD.
            status: Optional 'SCHEDULED' or 'WITHDRAWN' filter.

        Returns:
            An 'appointments' list; each row carries every wire value plus received_at and is_current.
        """
        cfg = self.config
        rows = []
        for row in cfg.delivery_appointments.values():
            if appointment_id is not None and row.appointment_id != appointment_id:
                continue
            if grower_id is not None and row.grower_id != grower_id:
                continue
            if delivery_date is not None and row.delivery_date != delivery_date:
                continue
            if status is not None and row.status != status:
                continue
            rows.append(row)
        rows.sort(key=lambda row: (row.appointment_id, row.appointment_version))
        output = []
        for row in rows:
            item = _appointment_wire(row)
            item["received_at"] = row.received_at
            item["is_current"] = _is_current(
                cfg.delivery_appointments, "appointment_id", "appointment_version", row
            )
            output.append(item)
        return {"appointments": output}

    @tool
    def list_lots(self, lot_id: Optional[str] = None, grower_id: Optional[str] = None) -> dict:
        """Show each lot's position, custody and current evidence.

        Reads every matching lot with received, released and remaining bushels derived from the current ticket and
        the current non-withdrawn releases, where custody stands, the current ticket, current certificate and
        current AFLATOXIN_PPB result (null when none), and the buyer's advisory corn spec.

        Args:
            lot_id: Optional exact lot filter, e.g. 'LOT-2026-0451'.
            grower_id: Optional grower filter.

        Returns:
            A 'lots' list ordered by lot_id; use remaining_bushels to size a release and custody to see what the
            mill has received. The mill spec is advisory only.
        """
        cfg = self.config
        output = []
        for identifier in sorted(cfg.lots):
            lot = cfg.lots[identifier]
            if lot_id is not None and lot.lot_id != lot_id:
                continue
            if grower_id is not None and lot.grower_id != grower_id:
                continue
            received = _lot_received(cfg, lot.lot_id)
            released = _lot_released(cfg, lot.lot_id)
            remaining = received - released
            at_mill = _lot_at_mill(cfg, lot.lot_id)
            at_elevator = received - at_mill
            if at_elevator < 0:
                at_elevator = Decimal("0.00")
            ticket = _current(cfg.scale_tickets, "ticket_id", "ticket_version", lot.ticket_id)
            certificate = _current_certificate(cfg, lot.lot_id)
            aflatoxin = _current_aflatoxin(cfg, lot.lot_id)
            item = {
                "lot_id": lot.lot_id,
                "grower_id": lot.grower_id,
                "commodity": lot.commodity,
                "bin_id": lot.bin_id,
                "sample_id": lot.sample_id,
                "appointment_id": lot.appointment_id,
                "ticket_id": lot.ticket_id,
                "weighed_at": lot.weighed_at,
                "received_bushels": float(received),
                "released_bushels": float(released),
                "remaining_bushels": float(remaining),
                "unit": "bu",
                "custody": {
                    "at_elevator_bushels": float(at_elevator),
                    "at_mill_bushels": float(at_mill),
                },
                "current_ticket": None if ticket is None else {
                    "ticket_version": ticket.ticket_version,
                    "status": ticket.status,
                    "net_bushels": ticket.net_bushels,
                    "moisture_percent": ticket.moisture_percent,
                    "test_weight_lb_bu": ticket.test_weight_lb_bu,
                    "weighed_at": ticket.weighed_at,
                },
                "current_certificate": None if certificate is None else {
                    "certificate_id": certificate.certificate_id,
                    "certificate_version": certificate.certificate_version,
                    "official_grade": certificate.official_grade,
                    "moisture_percent": certificate.moisture_percent,
                    "test_weight_lb_bu": certificate.test_weight_lb_bu,
                    "status": certificate.status,
                    "issued_at": certificate.issued_at,
                },
                "current_aflatoxin": None if aflatoxin is None else {
                    "result_id": aflatoxin.result_id,
                    "result_version": aflatoxin.result_version,
                    "value": aflatoxin.value,
                    "unit": aflatoxin.unit,
                    "status": aflatoxin.status,
                    "reported_at": aflatoxin.reported_at,
                },
                "mill_spec": {
                    "aflatoxin_ppb_max": cfg.mill.aflatoxin_ppb_max,
                    "moisture_percent_max": cfg.mill.moisture_percent_max,
                },
            }
            output.append(item)
        return {"lots": output}

    @tool
    def list_scale_tickets(
        self,
        ticket_id: Optional[str] = None,
        lot_id: Optional[str] = None,
        status: Optional[str] = None,
    ) -> dict:
        """Read back every scale-ticket version with its wire values, send state and correction basis.

        Returns every stored version matching the filters, ordered by ticket_id then version, so the operator can
        see which version is current, which version is still unsent and which certificate grounded a correction.

        Args:
            ticket_id: Optional exact ticket filter, e.g. 'TKT-2026-0412'.
            lot_id: Optional lot filter.
            status: Optional 'FINAL', 'CORRECTED' or 'VOID' filter.

        Returns:
            A 'tickets' list; each row carries every wire value plus sent_at (null while pending), is_current and
            correction_basis ({certificate_id, certificate_version} or null).
        """
        cfg = self.config
        rows = []
        for row in cfg.scale_tickets.values():
            if ticket_id is not None and row.ticket_id != ticket_id:
                continue
            if lot_id is not None and row.lot_id != lot_id:
                continue
            if status is not None and row.status != status:
                continue
            rows.append(row)
        rows.sort(key=lambda row: (row.ticket_id, row.ticket_version))
        output = []
        for row in rows:
            item = _ticket_wire(row)
            item["sent_at"] = row.sent_at
            item["is_current"] = _is_current(cfg.scale_tickets, "ticket_id", "ticket_version", row)
            if row.correction_basis_certificate_id is None:
                item["correction_basis"] = None
            else:
                item["correction_basis"] = {
                    "certificate_id": row.correction_basis_certificate_id,
                    "certificate_version": row.correction_basis_certificate_version,
                }
            output.append(item)
        return {"tickets": output}

    @tool
    def list_inspection_requests(
        self,
        request_id: Optional[str] = None,
        lot_id: Optional[str] = None,
        status: Optional[str] = None,
    ) -> dict:
        """Read back every official-grading request version.

        Returns every stored version matching the filters, ordered by request_id then version, so the operator can
        see which request is current, whether it was withdrawn and which sample and factors it names.

        Args:
            request_id: Optional exact request filter, e.g. 'GIR-2026-0219'.
            lot_id: Optional lot filter.
            status: Optional 'SUBMITTED' or 'WITHDRAWN' filter.

        Returns:
            A 'requests' list; each row carries every wire value plus sent_at and is_current.
        """
        cfg = self.config
        rows = []
        for row in cfg.inspection_requests.values():
            if request_id is not None and row.request_id != request_id:
                continue
            if lot_id is not None and row.lot_id != lot_id:
                continue
            if status is not None and row.status != status:
                continue
            rows.append(row)
        rows.sort(key=lambda row: (row.request_id, row.request_version))
        output = []
        for row in rows:
            item = _request_wire(row)
            item["sent_at"] = row.sent_at
            item["is_current"] = _is_current(cfg.inspection_requests, "request_id", "request_version", row)
            output.append(item)
        return {"requests": output}

    @tool
    def list_sample_orders(
        self,
        sample_order_id: Optional[str] = None,
        lot_id: Optional[str] = None,
        status: Optional[str] = None,
    ) -> dict:
        """Read back every laboratory sample-order version.

        Returns every stored version matching the filters, ordered by sample_order_id then version, so the operator
        can see which order is current, its analytes, when the sample was drawn and whether it was withdrawn.

        Args:
            sample_order_id: Optional exact order filter, e.g. 'LSO-2026-0341'.
            lot_id: Optional lot filter.
            status: Optional 'SUBMITTED' or 'WITHDRAWN' filter.

        Returns:
            A 'sample_orders' list; each row carries every wire value plus sent_at and is_current.
        """
        cfg = self.config
        rows = []
        for row in cfg.sample_orders.values():
            if sample_order_id is not None and row.sample_order_id != sample_order_id:
                continue
            if lot_id is not None and row.lot_id != lot_id:
                continue
            if status is not None and row.status != status:
                continue
            rows.append(row)
        rows.sort(key=lambda row: (row.sample_order_id, row.sample_order_version))
        output = []
        for row in rows:
            item = _order_wire(row)
            item["sent_at"] = row.sent_at
            item["is_current"] = _is_current(
                cfg.sample_orders, "sample_order_id", "sample_order_version", row
            )
            output.append(item)
        return {"sample_orders": output}

    @tool
    def list_inspection_certificates(
        self,
        certificate_id: Optional[str] = None,
        lot_id: Optional[str] = None,
        sample_id: Optional[str] = None,
    ) -> dict:
        """Read back every received official-grade certificate version.

        Returns every stored version matching the filters, ordered by certificate_id then version, so the operator
        can see current grade factors and superseded or voided gradings.

        Args:
            certificate_id: Optional exact certificate filter, e.g. 'OGC-2026-0219'.
            lot_id: Optional lot filter.
            sample_id: Optional sample filter.

        Returns:
            A 'certificates' list; each row carries every wire value plus received_at and is_current.
        """
        cfg = self.config
        rows = []
        for row in cfg.inspection_certificates.values():
            if certificate_id is not None and row.certificate_id != certificate_id:
                continue
            if lot_id is not None and row.lot_id != lot_id:
                continue
            if sample_id is not None and row.sample_id != sample_id:
                continue
            rows.append(row)
        rows.sort(key=lambda row: (row.certificate_id, row.certificate_version))
        output = []
        for row in rows:
            item = _certificate_wire(row)
            item["received_at"] = row.received_at
            item["is_current"] = _is_current(
                cfg.inspection_certificates, "certificate_id", "certificate_version", row
            )
            output.append(item)
        return {"certificates": output}

    @tool
    def list_lab_results(
        self,
        result_id: Optional[str] = None,
        lot_id: Optional[str] = None,
        sample_id: Optional[str] = None,
        analyte: Optional[str] = None,
    ) -> dict:
        """Read back every received laboratory result version with analyte, value, unit and method.

        Returns every stored version matching the filters, ordered by result_id then version, so the operator can
        see current aflatoxin evidence and superseded or voided results.

        Args:
            result_id: Optional exact result filter, e.g. 'LAB-2026-0588'.
            lot_id: Optional lot filter.
            sample_id: Optional sample filter.
            analyte: Optional 'AFLATOXIN_PPB', 'VOMITOXIN_PPM' or 'PROTEIN_PCT' filter.

        Returns:
            A 'results' list; each row carries every wire value plus received_at and is_current.
        """
        cfg = self.config
        rows = []
        for row in cfg.lab_results.values():
            if result_id is not None and row.result_id != result_id:
                continue
            if lot_id is not None and row.lot_id != lot_id:
                continue
            if sample_id is not None and row.sample_id != sample_id:
                continue
            if analyte is not None and row.analyte != analyte:
                continue
            rows.append(row)
        rows.sort(key=lambda row: (row.result_id, row.result_version))
        output = []
        for row in rows:
            item = _result_wire(row)
            item["received_at"] = row.received_at
            item["is_current"] = _is_current(cfg.lab_results, "result_id", "result_version", row)
            output.append(item)
        return {"results": output}

    @tool
    def list_lot_releases(self, release_id: Optional[str] = None, lot_id: Optional[str] = None) -> dict:
        """Read back every lot-release version together with the mill acceptances naming that exact version.

        Each row shows whether the cited certificate version and aflatoxin result are still current, and lists the
        acceptances received against that exact release version, so the operator can see where custody stands.

        Args:
            release_id: Optional exact release filter, e.g. 'REL-2026-0078'.
            lot_id: Optional lot filter.

        Returns:
            A 'releases' list ordered by release_id then version; each row carries every wire value plus sent_at,
            is_current, evidence_current and its acceptances (wire values plus received_at_local and is_current).
        """
        cfg = self.config
        rows = []
        for row in cfg.lot_releases.values():
            if release_id is not None and row.release_id != release_id:
                continue
            if lot_id is not None and row.lot_id != lot_id:
                continue
            rows.append(row)
        rows.sort(key=lambda row: (row.release_id, row.release_version))
        output = []
        for row in rows:
            item = _release_wire(row)
            item["sent_at"] = row.sent_at
            item["is_current"] = _is_current(cfg.lot_releases, "release_id", "release_version", row)
            item["evidence_current"] = _evidence_current(cfg, row)
            named = []
            for acceptance in cfg.receipt_acceptances.values():
                if acceptance.release_id != row.release_id:
                    continue
                if acceptance.release_version != row.release_version:
                    continue
                named.append(acceptance)
            named.sort(key=lambda row_: (row_.acceptance_id, row_.acceptance_version))
            acceptances = []
            for acceptance in named:
                entry = _acceptance_wire(acceptance)
                entry["is_current"] = _is_current(
                    cfg.receipt_acceptances, "acceptance_id", "acceptance_version", acceptance
                )
                acceptances.append(entry)
            item["acceptances"] = acceptances
            output.append(item)
        return {"releases": output}

    @tool
    def list_settlements(
        self, settlement_id: Optional[str] = None, ticket_id: Optional[str] = None
    ) -> dict:
        """Read back every settlement version with its derived amounts and whether it still rests on its ticket.

        Returns every stored version matching the filters, ordered by settlement_id then version. ticket_current is
        false when the cited ticket version is no longer the ticket's current version or is VOID, meaning a
        CORRECTED or VOID statement is required.

        Args:
            settlement_id: Optional exact settlement filter, e.g. 'SET-2026-0311'.
            ticket_id: Optional scale-ticket filter.

        Returns:
            A 'settlements' list; each row carries every wire value plus sent_at, is_current and ticket_current.
        """
        cfg = self.config
        rows = []
        for row in cfg.settlements.values():
            if settlement_id is not None and row.settlement_id != settlement_id:
                continue
            if ticket_id is not None and row.ticket_id != ticket_id:
                continue
            rows.append(row)
        rows.sort(key=lambda row: (row.settlement_id, row.settlement_version))
        output = []
        for row in rows:
            item = _settlement_wire(row)
            item["sent_at"] = row.sent_at
            item["is_current"] = _is_current(cfg.settlements, "settlement_id", "settlement_version", row)
            ticket = _current(cfg.scale_tickets, "ticket_id", "ticket_version", row.ticket_id)
            item["ticket_current"] = bool(
                ticket is not None
                and ticket.ticket_version == row.ticket_version
                and ticket.status != "VOID"
            )
            output.append(item)
        return {"settlements": output}


TOOL_CLASS = ArgentaElevator
