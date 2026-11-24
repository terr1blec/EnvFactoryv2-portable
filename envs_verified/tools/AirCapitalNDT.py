"""Air Capital NDT — NAS 410 Level III NDT laboratory desk in Wichita, Kansas.

One environment, one signed-in operator: the NDT Level III examiner at Air Capital NDT
(NDT-118). The lab receives Stearman Aero's versioned C-check inspection requests,
records method evidence (fluorescent penetrant, eddy current, magnetic particle) against
its own calibration, procedure and examiner-certification rows, and exports one versioned
result report per requested method, including corrections and terminal voids.
"""

from __future__ import annotations

import math
from datetime import date, datetime, time as _dtime, timedelta, timezone
from typing import Annotated, Dict, List, Literal, Optional, Tuple, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool

try:  # pragma: no cover - tz database availability differs per runtime
    from zoneinfo import ZoneInfo as _ZoneInfo
except Exception:  # pragma: no cover
    _ZoneInfo = None  # type: ignore[assignment]


METHOD_VALUES = ("FLUORESCENT_PENETRANT", "EDDY_CURRENT", "MAGNETIC_PARTICLE")
SUBJECT_VALUES = ("AIRCRAFT_STRUCTURE", "SERIALIZED_COMPONENT")
RESULT_VALUES = ("ACCEPTED", "REJECTED", "INCONCLUSIVE", "VOID")
EQUIPMENT_TYPE_VALUES = (
    "UV_A_BLACK_LIGHT",
    "UV_A_RADIOMETER",
    "PENETRANT_TEST_PANEL",
    "PENETRANT_LOT",
    "EDDY_CURRENT_INSTRUMENT",
    "PROBE",
    "REFERENCE_STANDARD",
    "MAGNETIC_PARTICLE_UNIT",
)
REQUIRED_EQUIPMENT_TYPE = {
    "FLUORESCENT_PENETRANT": "PENETRANT_LOT",
    "EDDY_CURRENT": "REFERENCE_STANDARD",
    "MAGNETIC_PARTICLE": "MAGNETIC_PARTICLE_UNIT",
}

Method = Literal["FLUORESCENT_PENETRANT", "EDDY_CURRENT", "MAGNETIC_PARTICLE"]
SubjectType = Literal["AIRCRAFT_STRUCTURE", "SERIALIZED_COMPONENT"]
ReportResult = Literal["ACCEPTED", "REJECTED", "INCONCLUSIVE", "VOID"]
NUMBER = Union[int, float]


# --------------------------------------------------------------------------------------
# small pure helpers
# --------------------------------------------------------------------------------------


def _err(code: str, message: str, field: Optional[str] = None) -> dict:
    body: Dict[str, object] = {"code": code, "message": message}
    if field is not None:
        body["field"] = field
    return {"error": body}


def _is_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_num(value: object) -> bool:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    return math.isfinite(float(value))


def _parse_instant(value: object) -> Optional[datetime]:
    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except Exception:
        return None
    if parsed.tzinfo is None:
        return None
    return parsed


def _parse_date(value: object) -> Optional[date]:
    if not isinstance(value, str):
        return None
    text = value.strip()
    if len(text) != 10 or text[4] != "-" or text[7] != "-":
        return None
    if not (text[:4].isdigit() and text[5:7].isdigit() and text[8:].isdigit()):
        return None
    try:
        return date(int(text[:4]), int(text[5:7]), int(text[8:]))
    except ValueError:
        return None


def _nth_sunday(year: int, month: int, n: int) -> date:
    first = date(year, month, 1)
    offset = (6 - first.weekday()) % 7
    return first + timedelta(days=offset + 7 * (n - 1))


def _chicago_offset_hours(utc_dt: datetime) -> int:
    year = utc_dt.year
    dst_start = datetime.combine(_nth_sunday(year, 3, 2), _dtime(2, 0)) + timedelta(hours=6)
    dst_end = datetime.combine(_nth_sunday(year, 11, 1), _dtime(2, 0)) + timedelta(hours=5)
    naive = utc_dt.replace(tzinfo=None)
    return -5 if dst_start <= naive < dst_end else -6


def _load_chicago():
    if _ZoneInfo is None:  # pragma: no cover
        return None
    try:
        return _ZoneInfo("America/Chicago")
    except Exception:  # pragma: no cover
        return None


_CHICAGO = _load_chicago()


def _chicago_date_dt(instant: datetime) -> date:
    if _CHICAGO is not None:
        return instant.astimezone(_CHICAGO).date()
    utc_dt = instant.astimezone(timezone.utc)
    return (utc_dt + timedelta(hours=_chicago_offset_hours(utc_dt))).date()


def _chicago_date(value: object) -> Optional[date]:
    parsed = _parse_instant(value)
    if parsed is None:
        return None
    return _chicago_date_dt(parsed)


_EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)


def _instant_key(value: object) -> datetime:
    parsed = _parse_instant(value)
    return parsed if parsed is not None else _EPOCH


def _month_end(value: date) -> date:
    if value.month == 12:
        return date(value.year, 12, 31)
    return date(value.year, value.month + 1, 1) - timedelta(days=1)


def _add_years(value: date, years: int) -> date:
    try:
        return value.replace(year=value.year + years)
    except ValueError:  # 29 February
        return value.replace(year=value.year + years, day=28)


def _ordered_unique(values: List[str]) -> List[str]:
    out: List[str] = []
    for item in values:
        if item not in out:
            out.append(item)
    return out


def _fmt_number(value: object) -> str:
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value)


def _cert_blocker(cert: "ExaminerCertification", on_date: date) -> Optional[str]:
    if cert.status != "ACTIVE":
        return f"{cert.status}: {cert.status_reason or 'no reason recorded'}"
    expires = _parse_date(cert.expires_on)
    if expires is None:
        return f"expiry date {cert.expires_on!r} is unreadable"
    if on_date > _month_end(expires):
        return f"certification expired after {_month_end(expires).isoformat()}"
    vision = _parse_date(cert.vision_exam_due)
    if vision is None:
        return f"vision examination due date {cert.vision_exam_due!r} is unreadable"
    if on_date > vision:
        return f"vision examination overdue since {vision.isoformat()}"
    proficiency = _parse_date(cert.proficiency_review_due)
    if proficiency is None:
        return f"proficiency review due date {cert.proficiency_review_due!r} is unreadable"
    if on_date > proficiency:
        return f"annual proficiency review overdue since {proficiency.isoformat()}"
    last_worked = _parse_date(cert.last_worked_in_method)
    if last_worked is not None and on_date > _add_years(last_worked, 1):
        return f"no documented work in the method since {last_worked.isoformat()}"
    return None


def _build_penetrant(raw: object) -> Tuple[Optional["PenetrantEvidence"], Optional[dict]]:
    if not isinstance(raw, dict):
        return None, _err(
            "PENETRANT_EVIDENCE_REQUIRED",
            "penetrant_evidence must be an object of the fluorescent-penetrant parameters.",
            "penetrant_evidence",
        )
    ptype = raw.get("penetrant_type")
    if not _is_num(ptype) or not float(ptype).is_integer() or not 1 <= float(ptype) <= 4:
        return None, _err(
            "INVALID_PENETRANT_PARAMETER",
            "penetrant_evidence.penetrant_type must be an integer from 1 to 4 per AMS 2644.",
            "penetrant_evidence",
        )
    sensitivity = raw.get("penetrant_sensitivity_level")
    if not _is_num(sensitivity) or not 0.5 <= float(sensitivity) <= 4.0:
        return None, _err(
            "INVALID_PENETRANT_PARAMETER",
            "penetrant_evidence.penetrant_sensitivity_level must be within 0.5 to 4 per AMS 2644.",
            "penetrant_evidence",
        )
    uva = raw.get("uva_irradiance_uw_cm2")
    if not _is_num(uva):
        return None, _err(
            "INVALID_PENETRANT_PARAMETER",
            "penetrant_evidence.uva_irradiance_uw_cm2 must be a finite number.",
            "penetrant_evidence",
        )
    if float(uva) < 1000.0:
        return None, _err(
            "UVA_IRRADIANCE_BELOW_MINIMUM",
            f"uva_irradiance_uw_cm2 is {uva}; ASTM E1417 requires at least 1000 uW/cm2 on the examination surface.",
            "penetrant_evidence",
        )
    developer = raw.get("developer_batch")
    if not isinstance(developer, str) or not developer.strip():
        return None, _err(
            "INVALID_PENETRANT_PARAMETER",
            "penetrant_evidence.developer_batch must be a non-empty string.",
            "penetrant_evidence",
        )
    emulsifier = raw.get("emulsifier_batch")
    if emulsifier is not None and (not isinstance(emulsifier, str) or not emulsifier.strip()):
        return None, _err(
            "INVALID_PENETRANT_PARAMETER",
            "penetrant_evidence.emulsifier_batch must be null or a non-empty string.",
            "penetrant_evidence",
        )
    dwell = raw.get("dwell_time_minutes")
    if not _is_num(dwell) or float(dwell) <= 0:
        return None, _err(
            "INVALID_PENETRANT_PARAMETER",
            "penetrant_evidence.dwell_time_minutes must be a finite number greater than 0.",
            "penetrant_evidence",
        )
    temperature = raw.get("surface_temperature_c")
    if not _is_num(temperature):
        return None, _err(
            "INVALID_PENETRANT_PARAMETER",
            "penetrant_evidence.surface_temperature_c must be a finite number.",
            "penetrant_evidence",
        )
    model = PenetrantEvidence(
        penetrant_type=int(ptype),
        penetrant_sensitivity_level=sensitivity,
        emulsifier_batch=emulsifier,
        developer_batch=developer,
        dwell_time_minutes=dwell,
        surface_temperature_c=temperature,
        uva_irradiance_uw_cm2=uva,
    )
    return model, None


def _build_eddy(raw: object) -> Tuple[Optional["EddyCurrentEvidence"], Optional[dict]]:
    if not isinstance(raw, dict):
        return None, _err(
            "EDDY_CURRENT_EVIDENCE_REQUIRED",
            "eddy_current_evidence must be an object of the eddy-current parameters.",
            "eddy_current_evidence",
        )
    probe = raw.get("probe_type")
    if not isinstance(probe, str) or not probe.strip():
        return None, _err(
            "INVALID_EDDY_CURRENT_PARAMETER",
            "eddy_current_evidence.probe_type must be a non-empty string.",
            "eddy_current_evidence",
        )
    frequency = raw.get("test_frequency_khz")
    if not _is_num(frequency) or float(frequency) <= 0:
        return None, _err(
            "INVALID_TEST_FREQUENCY",
            "eddy_current_evidence.test_frequency_khz must be a finite number greater than 0.",
            "eddy_current_evidence",
        )
    model = EddyCurrentEvidence(probe_type=probe, test_frequency_khz=frequency)
    return model, None


# --------------------------------------------------------------------------------------
# state models
# --------------------------------------------------------------------------------------


class SharedReference(BaseModel):
    """Static cluster identity row; never a business document."""

    reference_id: str = Field(description="NDT-118 Air Capital NDT or CRS-145-2214 Stearman Aero.")
    display_name: str = Field(description="Air Capital NDT or Stearman Aero.")


class ReceivedInspectionRequest(BaseModel):
    """Immutable local copy of one imported Stearman Aero inspection-request version."""

    row_id: str = Field(description="Local storage row for this wire version, e.g. RR-0001; never on a wire.")
    inspection_request_id: str = Field(description="Stearman Aero business ID, e.g. NDT-2026-0088.")
    version: int = Field(ge=1, description="Producer version; the highest version held is current.")
    request_status: Literal["OPEN", "CANCELLED"] = Field(description="OPEN or CANCELLED; CANCELLED blocks new work.")
    work_order_id: str = Field(description="Carried verbatim, e.g. WO-2026-0142; never validated here.")
    work_order_version: int = Field(description="Carried verbatim; never validated here.")
    tail_number: str = Field(description="Exact aircraft string, e.g. N742PC; no aircraft record is held.")
    subject_type: SubjectType = Field(description="AIRCRAFT_STRUCTURE or SERIALIZED_COMPONENT.")
    subject_serial_number: Optional[str] = Field(default=None, description="Null for AIRCRAFT_STRUCTURE; a serial only for SERIALIZED_COMPONENT.")
    zone: str = Field(description="Exact zone string, e.g. LEFT_WING_TO_BODY_FAIRING.")
    inspection_area: str = Field(description="Exact inspection area, e.g. MLG_TRUNNION_BORE.")
    methods: List[str] = Field(description="Requested methods; one report per requested method.")
    requested_by_date: str = Field(description="Calendar date YYYY-MM-DD in America/Chicago.")
    requested_at: str = Field(description="Aware ISO 8601 instant the producer issued the request.")
    received_at: str = Field(description="Instant the version was imported (current_time at import).")


class InspectionDiscrepancy(BaseModel):
    """Local flag that an imported request version is internally inconsistent."""

    discrepancy_id: str = Field(description="Local row ID, e.g. DISC-0001.")
    code: str = Field(description="SUBJECT_SERIAL_MISMATCH, METHOD_NOT_IN_ENUM, METHODS_EMPTY or DUPLICATE_METHOD.")
    message: str = Field(description="Explanation naming the offending value.")
    inspection_request_id: str = Field(description="Business ID of the flagged request.")
    version: int = Field(description="Flagged request version.")
    recorded_at: str = Field(description="Instant the discrepancy was raised.")


class Indication(BaseModel):
    """One recorded indication on an examination."""

    classification: Literal["LINEAR", "ROUNDED"] = Field(description="ASTM E1316 classification.")
    length_mm: NUMBER = Field(description="Indication length in millimetres, greater than 0.")
    location: str = Field(description="Where on the inspection area the indication was found.")


class PenetrantEvidence(BaseModel):
    """Fluorescent-penetrant parameters captured with a PT examination."""

    penetrant_type: int = Field(description="AMS 2644 penetrant type, 1 to 4.")
    penetrant_sensitivity_level: NUMBER = Field(description="AMS 2644 sensitivity level, 0.5 to 4.")
    emulsifier_batch: Optional[str] = Field(default=None, description="Emulsifier batch, null when the technique uses none.")
    developer_batch: str = Field(description="Developer batch number.")
    dwell_time_minutes: NUMBER = Field(description="Penetrant dwell time in minutes.")
    surface_temperature_c: NUMBER = Field(description="Examination surface temperature in degrees Celsius.")
    uva_irradiance_uw_cm2: NUMBER = Field(description="Measured UV-A irradiance on the examination surface, at least 1000.")


class EddyCurrentEvidence(BaseModel):
    """Eddy-current parameters captured with an ET examination."""

    probe_type: str = Field(description="Probe type, e.g. SURFACE_PENCIL or SLIDING.")
    test_frequency_khz: NUMBER = Field(description="Test frequency in kHz, greater than 0.")


class ExaminationRecord(BaseModel):
    """The laboratory's own method evidence for one request version and method."""

    examination_id: str = Field(description="Local identifier, e.g. EX-2026-0001; never on a wire.")
    inspection_request_id: str = Field(description="Pinned request business ID.")
    inspection_request_version: int = Field(ge=1, description="Pinned request version.")
    method: Method = Field(description="Method this evidence covers.")
    procedure_id: str = Field(description="ProcedureAcceptanceReference applied.")
    procedure_revision: str = Field(description="Exact revision string of that procedure.")
    technique: str = Field(description="Exact technique wording applied.")
    performed_by_certification_id: str = Field(description="Certification row of the examiner who performed the test.")
    certified_by_certification_id: str = Field(description="Level III certification row that dispositions the result.")
    equipment_ids: List[str] = Field(description="Equipment rows cited as used.")
    indication_count: int = Field(ge=0, description="Integer indication count, equal to the number of indications.")
    indications: List[Indication] = Field(default_factory=list, description="Exactly indication_count entries.")
    penetrant_evidence: Optional[PenetrantEvidence] = Field(default=None, description="Required for FLUORESCENT_PENETRANT, null otherwise.")
    eddy_current_evidence: Optional[EddyCurrentEvidence] = Field(default=None, description="Required for EDDY_CURRENT, null otherwise.")
    completed_at: str = Field(description="Aware ISO 8601 instant the examination finished.")
    status: Literal["RECORDED", "VOID"] = Field(default="RECORDED", description="RECORDED or VOID; a VOID record grounds nothing.")
    void_reason: Optional[str] = Field(default=None, description="Null while RECORDED; the retained reason once voided.")
    voided_at: Optional[str] = Field(default=None, description="Null while RECORDED; current_time at the void.")


class NdtReport(BaseModel):
    """One stored version of an exported NDT result report (exactly the agreed wire)."""

    row_id: str = Field(description="Local storage row for this version, e.g. RP-0001; never on a wire.")
    inspection_report_id: str = Field(description="Business ID of the report, one per request and method.")
    version: int = Field(ge=1, description="Version assigned by export_ndt_report; highest held is current.")
    inspection_request_id: str = Field(description="Request business ID this report answers.")
    inspection_request_version: int = Field(ge=1, description="Request version the version was built against.")
    subject_type: SubjectType = Field(description="Derived from the cited request version.")
    subject_serial_number: Optional[str] = Field(default=None, description="Null for AIRCRAFT_STRUCTURE.")
    method: Method = Field(description="Fixed for the report ID's life.")
    result: ReportResult = Field(description="ACCEPTED, REJECTED, INCONCLUSIVE or terminal VOID.")
    indication_count: int = Field(ge=0, description="Copied from the examination.")
    finding_note: Optional[str] = Field(default=None, description="Null exactly when indication_count is 0; otherwise indications plus acceptance limit.")
    level_iii_certification: str = Field(description="Exact certification_number of the effective Level III row.")
    equipment_calibration_due: str = Field(description="Calendar date: earliest calibration_due among the cited equipment.")
    completed_at: str = Field(description="Instant copied from the examination.")
    examination_id: str = Field(description="Local link to the examination that produced the version.")


class ExaminerCertification(BaseModel):
    """Per-examiner, per-method, per-level NAS 410 certification and its clocks."""

    certification_id: str = Field(description="Local row ID, e.g. CERT-PT-L3-2214.")
    examiner_name: str = Field(description="Name of the certified examiner.")
    method: Method = Field(description="Method the certification covers.")
    level: Literal["I", "II", "III"] = Field(description="Certification level; only a Level III signs reports.")
    certification_number: str = Field(description="Exact wire string, e.g. NAS410-PT-L3-2214.")
    written_practice_reference: str = Field(description="The laboratory written-practice edition invoked.")
    certified_on: str = Field(description="Calendar date the certification was granted.")
    expires_on: str = Field(description="Calendar date of expiry; effective through the last day of that month.")
    vision_exam_due: str = Field(description="Calendar date the next near-vision acuity examination is due.")
    proficiency_review_due: str = Field(description="Calendar date the next annual proficiency review is due.")
    last_worked_in_method: str = Field(description="Calendar date the examiner last worked in the method.")
    status: Literal["ACTIVE", "SUSPENDED", "REVOKED"] = Field(description="Stored status; lapsed clocks still overrule ACTIVE.")
    status_reason: Optional[str] = Field(default=None, description="Null for ACTIVE; otherwise why it was suspended or revoked.")


class EquipmentRecord(BaseModel):
    """Calibration and material evidence for one citable item."""

    equipment_id: str = Field(description="Local ID, e.g. TAM-07 or ECR-4471-01.")
    equipment_type: Literal[
        "UV_A_BLACK_LIGHT",
        "UV_A_RADIOMETER",
        "PENETRANT_TEST_PANEL",
        "PENETRANT_LOT",
        "EDDY_CURRENT_INSTRUMENT",
        "PROBE",
        "REFERENCE_STANDARD",
        "MAGNETIC_PARTICLE_UNIT",
    ] = Field(description="Item type.")
    method: Method = Field(description="Method the item serves.")
    make_model: str = Field(description="Make and model or material description.")
    serial_or_batch_number: str = Field(description="Serial number, or batch/lot number for consumables.")
    ams_2644_qpl_listed: Optional[bool] = Field(default=None, description="True for AMS 2644 QPL penetrant lots, null otherwise.")
    reference_feature_size: Optional[str] = Field(default=None, description="Reference-standard calibration feature, null otherwise.")
    calibration_performed_on: str = Field(description="Calendar date of the last calibration or material qualification.")
    calibration_due: str = Field(description="Calendar date calibration or shelf life ends; usable through that date.")
    calibration_provider: str = Field(description="Organisation that performed the calibration.")
    status: Literal["IN_SERVICE", "RETIRED"] = Field(default="IN_SERVICE", description="IN_SERVICE or RETIRED; RETIRED items cannot be newly cited.")


class ProcedureAcceptanceReference(BaseModel):
    """The laboratory's written procedure for a method, subject type and inspection area."""

    procedure_id: str = Field(description="Procedure ID, e.g. NDT118-PT-101.")
    revision: str = Field(description="Exact revision string, e.g. C.")
    method: Method = Field(description="Method the procedure covers.")
    subject_type: SubjectType = Field(description="Subject type the procedure applies to.")
    inspection_area: str = Field(description="Exact inspection area the procedure covers.")
    approved_data_reference: str = Field(description="Approved data the procedure invokes.")
    acceptance_limit_text: str = Field(description="Acceptance wording applied to indications and quoted in finding_note.")


# --------------------------------------------------------------------------------------
# seed reference data (static rows only; no business documents exist at opening)
# --------------------------------------------------------------------------------------

_SEED_REFERENCES = {
    "NDT-118": {"reference_id": "NDT-118", "display_name": "Air Capital NDT"},
    "CRS-145-2214": {"reference_id": "CRS-145-2214", "display_name": "Stearman Aero"},
}

_WP = "NDT-118 WP-2026 Rev C"

_SEED_CERTIFICATIONS = {
    "CERT-PT-L3-2214": {
        "certification_id": "CERT-PT-L3-2214",
        "examiner_name": "D. Alvarez",
        "method": "FLUORESCENT_PENETRANT",
        "level": "III",
        "certification_number": "NAS410-PT-L3-2214",
        "written_practice_reference": _WP,
        "certified_on": "2022-05-01",
        "expires_on": "2027-04-30",
        "vision_exam_due": "2027-02-15",
        "proficiency_review_due": "2026-12-05",
        "last_worked_in_method": "2026-09-10",
        "status": "ACTIVE",
        "status_reason": None,
    },
    "CERT-ET-L3-2214": {
        "certification_id": "CERT-ET-L3-2214",
        "examiner_name": "D. Alvarez",
        "method": "EDDY_CURRENT",
        "level": "III",
        "certification_number": "NAS410-ET-L3-2214",
        "written_practice_reference": _WP,
        "certified_on": "2022-05-01",
        "expires_on": "2027-04-30",
        "vision_exam_due": "2027-02-15",
        "proficiency_review_due": "2026-12-05",
        "last_worked_in_method": "2026-09-08",
        "status": "ACTIVE",
        "status_reason": None,
    },
    "CERT-MT-L3-2214": {
        "certification_id": "CERT-MT-L3-2214",
        "examiner_name": "D. Alvarez",
        "method": "MAGNETIC_PARTICLE",
        "level": "III",
        "certification_number": "NAS410-MT-L3-2214",
        "written_practice_reference": _WP,
        "certified_on": "2022-05-01",
        "expires_on": "2027-04-30",
        "vision_exam_due": "2027-02-15",
        "proficiency_review_due": "2026-12-05",
        "last_worked_in_method": "2026-08-27",
        "status": "ACTIVE",
        "status_reason": None,
    },
    "CERT-PT-L2-3388": {
        "certification_id": "CERT-PT-L2-3388",
        "examiner_name": "M. Okafor",
        "method": "FLUORESCENT_PENETRANT",
        "level": "II",
        "certification_number": "NAS410-PT-L2-3388",
        "written_practice_reference": _WP,
        "certified_on": "2023-06-12",
        "expires_on": "2028-06-30",
        "vision_exam_due": "2027-01-20",
        "proficiency_review_due": "2026-11-14",
        "last_worked_in_method": "2026-09-12",
        "status": "ACTIVE",
        "status_reason": None,
    },
    "CERT-ET-L2-3390": {
        "certification_id": "CERT-ET-L2-3390",
        "examiner_name": "M. Okafor",
        "method": "EDDY_CURRENT",
        "level": "II",
        "certification_number": "NAS410-ET-L2-3390",
        "written_practice_reference": _WP,
        "certified_on": "2023-06-12",
        "expires_on": "2028-06-30",
        "vision_exam_due": "2027-01-20",
        "proficiency_review_due": "2026-11-14",
        "last_worked_in_method": "2026-09-12",
        "status": "ACTIVE",
        "status_reason": None,
    },
    "CERT-MT-L2-3391": {
        "certification_id": "CERT-MT-L2-3391",
        "examiner_name": "J. Reyes",
        "method": "MAGNETIC_PARTICLE",
        "level": "II",
        "certification_number": "NAS410-MT-L2-3391",
        "written_practice_reference": _WP,
        "certified_on": "2023-06-12",
        "expires_on": "2028-06-30",
        "vision_exam_due": "2027-01-20",
        "proficiency_review_due": "2026-11-14",
        "last_worked_in_method": "2026-09-05",
        "status": "ACTIVE",
        "status_reason": None,
    },
}

_INTERNAL = "Air Capital NDT (internal)"

_SEED_EQUIPMENT = {
    "UV-01": {
        "equipment_id": "UV-01",
        "equipment_type": "UV_A_BLACK_LIGHT",
        "method": "FLUORESCENT_PENETRANT",
        "make_model": "Spectronics Spectroline HCL-1500 UV-A black light",
        "serial_or_batch_number": "UV-88120",
        "ams_2644_qpl_listed": None,
        "reference_feature_size": None,
        "calibration_performed_on": "2026-01-31",
        "calibration_due": "2027-01-31",
        "calibration_provider": _INTERNAL,
        "status": "IN_SERVICE",
    },
    "UVM-02": {
        "equipment_id": "UVM-02",
        "equipment_type": "UV_A_RADIOMETER",
        "method": "FLUORESCENT_PENETRANT",
        "make_model": "Spectronics Spectroline DCS-3 UV-A radiometer",
        "serial_or_batch_number": "UVM-3391",
        "ams_2644_qpl_listed": None,
        "reference_feature_size": None,
        "calibration_performed_on": "2026-01-31",
        "calibration_due": "2027-01-31",
        "calibration_provider": _INTERNAL,
        "status": "IN_SERVICE",
    },
    "TAM-07": {
        "equipment_id": "TAM-07",
        "equipment_type": "PENETRANT_TEST_PANEL",
        "method": "FLUORESCENT_PENETRANT",
        "make_model": "TAM Panels IIW-2 reference panel",
        "serial_or_batch_number": "TP-7741",
        "ams_2644_qpl_listed": None,
        "reference_feature_size": None,
        "calibration_performed_on": "2026-03-31",
        "calibration_due": "2027-03-31",
        "calibration_provider": _INTERNAL,
        "status": "IN_SERVICE",
    },
    "PTLOT-26-0518": {
        "equipment_id": "PTLOT-26-0518",
        "equipment_type": "PENETRANT_LOT",
        "method": "FLUORESCENT_PENETRANT",
        "make_model": "Magnaflux ZL-37 fluorescent penetrant, Type 1 Method C, sensitivity 3",
        "serial_or_batch_number": "PT-26-0518",
        "ams_2644_qpl_listed": True,
        "reference_feature_size": None,
        "calibration_performed_on": "2026-05-18",
        "calibration_due": "2027-05-31",
        "calibration_provider": "Magnaflux (AMS 2644 QPL)",
        "status": "IN_SERVICE",
    },
    "EC-03": {
        "equipment_id": "EC-03",
        "equipment_type": "EDDY_CURRENT_INSTRUMENT",
        "method": "EDDY_CURRENT",
        "make_model": "Olympus NORTEC 600 eddy-current instrument",
        "serial_or_batch_number": "EC-600-4471",
        "ams_2644_qpl_listed": None,
        "reference_feature_size": None,
        "calibration_performed_on": "2026-03-31",
        "calibration_due": "2027-03-31",
        "calibration_provider": _INTERNAL,
        "status": "IN_SERVICE",
    },
    "ECP-PEN-12": {
        "equipment_id": "ECP-PEN-12",
        "equipment_type": "PROBE",
        "method": "EDDY_CURRENT",
        "make_model": "Olympus surface pencil probe SPO-5045, 100-500 kHz",
        "serial_or_batch_number": "ECP-12-77",
        "ams_2644_qpl_listed": None,
        "reference_feature_size": None,
        "calibration_performed_on": "2026-03-31",
        "calibration_due": "2027-03-31",
        "calibration_provider": _INTERNAL,
        "status": "IN_SERVICE",
    },
    "ECR-4471-01": {
        "equipment_id": "ECR-4471-01",
        "equipment_type": "REFERENCE_STANDARD",
        "method": "EDDY_CURRENT",
        "make_model": "Inconel 718 stepped eddy-current reference standard",
        "serial_or_batch_number": "ECR-4471-01",
        "ams_2644_qpl_listed": None,
        "reference_feature_size": "0.040 in EDM notch",
        "calibration_performed_on": "2026-03-31",
        "calibration_due": "2027-03-31",
        "calibration_provider": _INTERNAL,
        "status": "IN_SERVICE",
    },
    "MP-05": {
        "equipment_id": "MP-05",
        "equipment_type": "MAGNETIC_PARTICLE_UNIT",
        "method": "MAGNETIC_PARTICLE",
        "make_model": "Magnaflux Z-90 stationary magnetic-particle unit",
        "serial_or_batch_number": "MP-05-2214",
        "ams_2644_qpl_listed": None,
        "reference_feature_size": None,
        "calibration_performed_on": "2026-03-31",
        "calibration_due": "2027-03-31",
        "calibration_provider": _INTERNAL,
        "status": "IN_SERVICE",
    },
    "MTR-01": {
        "equipment_id": "MTR-01",
        "equipment_type": "MAGNETIC_PARTICLE_UNIT",
        "method": "MAGNETIC_PARTICLE",
        "make_model": "Magnaflux field indicator and gauss meter",
        "serial_or_batch_number": "MTR-01-5512",
        "ams_2644_qpl_listed": None,
        "reference_feature_size": None,
        "calibration_performed_on": "2026-03-31",
        "calibration_due": "2027-03-31",
        "calibration_provider": _INTERNAL,
        "status": "IN_SERVICE",
    },
}

_SEED_PROCEDURES = {
    "NDT118-PT-101": {
        "procedure_id": "NDT118-PT-101",
        "revision": "C",
        "method": "FLUORESCENT_PENETRANT",
        "subject_type": "AIRCRAFT_STRUCTURE",
        "inspection_area": "MLG_TRUNNION_BORE",
        "approved_data_reference": "Boeing 737-800 AMM 51-71-00 Rev 61 (operator-provided excerpt); ASTM E1417; AMS 2647",
        "acceptance_limit_text": "ACCEPTED when no linear indication and no rounded indication greater than 3.0 mm in the trunnion bore; any linear indication is rejected.",
    },
    "NDT118-ET-201": {
        "procedure_id": "NDT118-ET-201",
        "revision": "B",
        "method": "EDDY_CURRENT",
        "subject_type": "AIRCRAFT_STRUCTURE",
        "inspection_area": "MLG_TRUNNION_BORE",
        "approved_data_reference": "Boeing 737-800 AMM 51-71-00 Rev 61 (operator-provided excerpt); ASTM E1316 terminology; reference standard ECR-4471-01",
        "acceptance_limit_text": "ACCEPTED when no indication exceeds the 0.040 in EDM notch reference response of standard ECR-4471-01 in the trunnion bore; any indication exceeding that response is rejected.",
    },
    "NDT118-MT-301": {
        "procedure_id": "NDT118-MT-301",
        "revision": "A",
        "method": "MAGNETIC_PARTICLE",
        "subject_type": "AIRCRAFT_STRUCTURE",
        "inspection_area": "MLG_TRUNNION_BORE",
        "approved_data_reference": "Boeing 737-800 AMM 51-71-00 Rev 61 (operator-provided excerpt); ASTM E1444; AMS 2647",
        "acceptance_limit_text": "ACCEPTED when no linear indication and no rounded indication greater than 3.0 mm in the trunnion bore; any linear indication is rejected.",
    },
    "NDT118-PT-111": {
        "procedure_id": "NDT118-PT-111",
        "revision": "B",
        "method": "FLUORESCENT_PENETRANT",
        "subject_type": "SERIALIZED_COMPONENT",
        "inspection_area": "MAIN_LANDING_GEAR_AXLE",
        "approved_data_reference": "Boeing CMM 32-21-11 Rev 42 (operator-provided excerpt); ASTM E1417; AMS 2647",
        "acceptance_limit_text": "ACCEPTED when no linear indication and no rounded indication greater than 2.0 mm on the axle bore; any linear indication is rejected.",
    },
    "NDT118-ET-202": {
        "procedure_id": "NDT118-ET-202",
        "revision": "B",
        "method": "EDDY_CURRENT",
        "subject_type": "SERIALIZED_COMPONENT",
        "inspection_area": "MAIN_LANDING_GEAR_AXLE",
        "approved_data_reference": "Boeing CMM 32-21-11 Rev 42 (operator-provided excerpt); ASTM E1316 terminology; reference standard ECR-4471-01",
        "acceptance_limit_text": "ACCEPTED when no indication exceeds the 0.040 in EDM notch reference response of standard ECR-4471-01 on the axle bore; any indication exceeding that response is rejected.",
    },
    "NDT118-MT-311": {
        "procedure_id": "NDT118-MT-311",
        "revision": "A",
        "method": "MAGNETIC_PARTICLE",
        "subject_type": "SERIALIZED_COMPONENT",
        "inspection_area": "MAIN_LANDING_GEAR_AXLE",
        "approved_data_reference": "Boeing CMM 32-21-11 Rev 42 (operator-provided excerpt); ASTM E1444; AMS 2647",
        "acceptance_limit_text": "ACCEPTED when no linear indication and no rounded indication greater than 2.0 mm on the axle bore; any linear indication is rejected.",
    },
}


class MainModel(BaseModel):
    """Complete Air Capital NDT laboratory state."""

    current_time: str = Field(
        default="2026-09-14T14:00:00+00:00",
        description="Current instant, ISO 8601 with offset; owned and advanced by the runtime.",
    )
    shared_references: Dict[str, SharedReference] = Field(
        default_factory=lambda: {key: SharedReference(**row) for key, row in _SEED_REFERENCES.items()},
        description="Static cluster identity rows held by this laboratory.",
    )
    certifications: Dict[str, ExaminerCertification] = Field(
        default_factory=lambda: {key: ExaminerCertification(**row) for key, row in _SEED_CERTIFICATIONS.items()},
        description="Examiner certification rows and their NAS 410 clocks.",
    )
    equipment: Dict[str, EquipmentRecord] = Field(
        default_factory=lambda: {key: EquipmentRecord(**row) for key, row in _SEED_EQUIPMENT.items()},
        description="Calibration and material rows citable on an examination.",
    )
    procedures: Dict[str, ProcedureAcceptanceReference] = Field(
        default_factory=lambda: {key: ProcedureAcceptanceReference(**row) for key, row in _SEED_PROCEDURES.items()},
        description="Written procedures with their acceptance-limit wording.",
    )
    inspection_requests: Dict[str, ReceivedInspectionRequest] = Field(
        default_factory=dict,
        description="Imported request versions keyed by local row ID.",
    )
    discrepancies: Dict[str, InspectionDiscrepancy] = Field(
        default_factory=dict,
        description="Local discrepancy records keyed by local ID.",
    )
    examinations: Dict[str, ExaminationRecord] = Field(
        default_factory=dict,
        description="Method evidence keyed by examination ID.",
    )
    reports: Dict[str, NdtReport] = Field(
        default_factory=dict,
        description="Stored report versions keyed by local row ID.",
    )


AUTHORING_POLICY = {
    "seed": [
        "/shared_references",
        "/certifications",
        "/equipment",
        "/procedures",
        "/inspection_requests",
        "/discrepancies",
        "/examinations",
        "/reports",
    ],
    "advance": ["/inspection_requests", "/discrepancies"],
    "protected": [
        "/shared_references/*/reference_id",
        "/certifications/*/certification_id",
        "/equipment/*/equipment_id",
        "/procedures/*/procedure_id",
        "/inspection_requests/*/inspection_request_id",
        "/inspection_requests/*/version",
        "/reports/*/inspection_report_id",
        "/reports/*/version",
    ],
    "collections": {
        "/shared_references": {"key": "reference_id"},
        "/certifications": {"key": "certification_id"},
        "/equipment": {"key": "equipment_id"},
        "/procedures": {"key": "procedure_id"},
        "/inspection_requests": {"key": "row_id"},
        "/discrepancies": {"key": "discrepancy_id"},
        "/examinations": {"key": "examination_id"},
        "/reports": {"key": "row_id"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Check the domain links and copies a Seed or Advance author could break."""
    requests = after.get("inspection_requests") or {}
    discrepancies = after.get("discrepancies") or {}
    examinations = after.get("examinations") or {}
    reports = after.get("reports") or {}
    procedures = after.get("procedures") or {}
    certifications = after.get("certifications") or {}
    equipment = after.get("equipment") or {}

    versions = set()
    for key, row in requests.items():
        if row.get("row_id") != key:
            raise ValueError(
                f"inspection_requests[{key}].row_id is {row.get('row_id')!r}; a request version row must be stored under its own row_id"
            )
        ident = (row.get("inspection_request_id"), row.get("version"))
        if ident in versions:
            raise ValueError(
                f"inspection_requests[{key}] repeats request {ident[0]} version {ident[1]}; one row per wire version is accepted"
            )
        versions.add(ident)

    for key, row in discrepancies.items():
        ident = (row.get("inspection_request_id"), row.get("version"))
        if ident not in versions:
            raise ValueError(
                f"discrepancies[{key}] cites request {ident[0]} version {ident[1]} which is not stored; store that request version or drop the discrepancy"
            )

    for key, exam in examinations.items():
        if exam.get("examination_id") != key:
            raise ValueError(
                f"examinations[{key}].examination_id is {exam.get('examination_id')!r}; the row must be stored under its own examination_id"
            )
        procedure = procedures.get(exam.get("procedure_id"))
        if procedure is None:
            raise ValueError(
                f"examinations[{key}].procedure_id {exam.get('procedure_id')!r} is not a held procedure; cite one of {sorted(procedures)}"
            )
        if procedure.get("method") != exam.get("method") or procedure.get("revision") != exam.get("procedure_revision"):
            raise ValueError(
                f"examinations[{key}] cites procedure {exam.get('procedure_id')} revision {exam.get('procedure_revision')!r} for method {exam.get('method')}; the held row is {procedure.get('method')} revision {procedure.get('revision')!r}"
            )
        for field in ("performed_by_certification_id", "certified_by_certification_id"):
            if exam.get(field) not in certifications:
                raise ValueError(
                    f"examinations[{key}].{field} {exam.get(field)!r} is not a held certification; cite one of {sorted(certifications)}"
                )
        for equipment_id in exam.get("equipment_ids") or []:
            if equipment_id not in equipment:
                raise ValueError(
                    f"examinations[{key}].equipment_ids cites {equipment_id!r} which is not a held equipment row; cite one of {sorted(equipment)}"
                )
        if len(exam.get("indications") or []) != exam.get("indication_count"):
            raise ValueError(
                f"examinations[{key}].indications has {len(exam.get('indications') or [])} entries but indication_count is {exam.get('indication_count')}; they must be equal"
            )
        ident = (exam.get("inspection_request_id"), exam.get("inspection_request_version"))
        if ident not in versions:
            raise ValueError(
                f"examinations[{key}] is pinned to request {ident[0]} version {ident[1]} which is not stored; store that request version first"
            )

    chains: Dict[str, List[dict]] = {}
    for key, report in reports.items():
        if report.get("row_id") != key:
            raise ValueError(
                f"reports[{key}].row_id is {report.get('row_id')!r}; a report version row must be stored under its own row_id"
            )
        count = report.get("indication_count")
        note = report.get("finding_note")
        if (count == 0) != (note is None):
            raise ValueError(
                f"reports[{key}].finding_note must be null exactly when indication_count is 0; got indication_count={count} and finding_note={note!r}"
            )
        exam = examinations.get(report.get("examination_id"))
        if exam is None:
            raise ValueError(
                f"reports[{key}].examination_id {report.get('examination_id')!r} is not a held examination; cite one of {sorted(examinations)}"
            )
        if (
            exam.get("method") != report.get("method")
            or exam.get("inspection_request_id") != report.get("inspection_request_id")
            or exam.get("inspection_request_version") != report.get("inspection_request_version")
        ):
            raise ValueError(
                f"reports[{key}] cites examination {report.get('examination_id')} for {exam.get('method')} request {exam.get('inspection_request_id')} v{exam.get('inspection_request_version')}, which does not match method {report.get('method')} request {report.get('inspection_request_id')} v{report.get('inspection_request_version')}"
            )
        chains.setdefault(report.get("inspection_report_id"), []).append(report)

    for report_id, rows in chains.items():
        numbers = sorted(row.get("version") for row in rows)
        if numbers != list(range(1, len(numbers) + 1)):
            raise ValueError(
                f"report {report_id} holds versions {numbers}; a report chain must run 1..N without gaps"
            )
        highest = max(numbers)
        for row in rows:
            if row.get("result") == "VOID" and row.get("version") != highest:
                raise ValueError(
                    f"report {report_id} version {row.get('version')} is VOID but version {highest} exists; VOID is terminal, so the replacement must use a new inspection_report_id"
                )


DATABASE_SCHEMA = [
    SharedReference,
    ReceivedInspectionRequest,
    InspectionDiscrepancy,
    Indication,
    PenetrantEvidence,
    EddyCurrentEvidence,
    ExaminationRecord,
    NdtReport,
    ExaminerCertification,
    EquipmentRecord,
    ProcedureAcceptanceReference,
    MainModel,
]


# --------------------------------------------------------------------------------------
# environment
# --------------------------------------------------------------------------------------


class AirCapitalNDT:
    """Air Capital NDT's NAS 410 Level III desk."""

    def __init__(self, config: dict) -> None:
        self.config = MainModel(**config)

    # ---------------------------------------------------------------- internals

    def _requests_by_id(self, request_id: str) -> List[ReceivedInspectionRequest]:
        rows = [r for r in self.config.inspection_requests.values() if r.inspection_request_id == request_id]
        rows.sort(key=lambda r: r.version)
        return rows

    def _current_request(self, request_id: object) -> Optional[ReceivedInspectionRequest]:
        if not isinstance(request_id, str) or not request_id:
            return None
        rows = self._requests_by_id(request_id)
        return rows[-1] if rows else None

    def _request_version(self, request_id: str, version: int) -> Optional[ReceivedInspectionRequest]:
        for row in self.config.inspection_requests.values():
            if row.inspection_request_id == request_id and row.version == version:
                return row
        return None

    def _discrepancies_for(self, request_id: str, version: int) -> List[InspectionDiscrepancy]:
        rows = [
            d
            for d in self.config.discrepancies.values()
            if d.inspection_request_id == request_id and d.version == version
        ]
        rows.sort(key=lambda d: d.discrepancy_id)
        return rows

    def _exams_for(self, request_id: str, version: int, method: Optional[str] = None) -> List[ExaminationRecord]:
        rows = [
            e
            for e in self.config.examinations.values()
            if e.inspection_request_id == request_id
            and e.inspection_request_version == version
            and (method is None or e.method == method)
        ]
        rows.sort(key=lambda e: e.examination_id)
        return rows

    def _recorded_exam(self, request_id: str, version: int, method: str) -> Optional[ExaminationRecord]:
        for exam in self._exams_for(request_id, version, method):
            if exam.status == "RECORDED":
                return exam
        return None

    def _reports_for_id(self, report_id: object) -> List[NdtReport]:
        if not isinstance(report_id, str) or not report_id:
            return []
        rows = [r for r in self.config.reports.values() if r.inspection_report_id == report_id]
        rows.sort(key=lambda r: r.version)
        return rows

    def _current_report(self, report_id: str) -> Optional[NdtReport]:
        rows = self._reports_for_id(report_id)
        return rows[-1] if rows else None

    def _report_ids_for_method(self, request_id: str, method: str) -> List[str]:
        found: List[str] = []
        for row in self.config.reports.values():
            if row.inspection_request_id == request_id and row.method == method:
                if row.inspection_report_id not in found:
                    found.append(row.inspection_report_id)
        return sorted(found)

    def _report_ids_for_examination(self, exam: ExaminationRecord) -> List[str]:
        found: List[str] = []
        for row in self.config.reports.values():
            if row.inspection_report_id in found:
                continue
            same_exam = row.examination_id == exam.examination_id
            same_slot = (
                row.inspection_request_id == exam.inspection_request_id
                and row.inspection_request_version == exam.inspection_request_version
                and row.method == exam.method
            )
            if same_exam or same_slot:
                found.append(row.inspection_report_id)
        return sorted(found)

    def _alloc(self, prefix: str, taken: List[str]) -> str:
        existing = set(taken)
        best = 0
        for value in existing:
            if value.startswith(prefix):
                tail = value[len(prefix):]
                if tail.isdigit():
                    best = max(best, int(tail))
        number = best + 1
        while f"{prefix}{number:04d}" in existing:
            number += 1
        return f"{prefix}{number:04d}"

    def _today(self) -> Optional[date]:
        return _chicago_date(self.config.current_time)

    def _level3(self, method: str, on_date: date) -> Optional[ExaminerCertification]:
        candidates = [
            c
            for c in self.config.certifications.values()
            if c.method == method and c.level == "III"
        ]
        candidates.sort(key=lambda c: c.certification_id)
        for cert in candidates:
            if _cert_blocker(cert, on_date) is None:
                return cert
        return None

    def _earliest_due(self, equipment_ids: List[str]) -> Optional[str]:
        due: Optional[date] = None
        for equipment_id in equipment_ids:
            row = self.config.equipment.get(equipment_id)
            if row is None:
                continue
            parsed = _parse_date(row.calibration_due)
            if parsed is None:
                continue
            due = parsed if due is None or parsed < due else due
        return due.isoformat() if due is not None else None

    def _request_wire(self, row: ReceivedInspectionRequest) -> dict:
        current = self._current_request(row.inspection_request_id)
        return {
            "inspection_request_id": row.inspection_request_id,
            "version": row.version,
            "request_status": row.request_status,
            "work_order_id": row.work_order_id,
            "work_order_version": row.work_order_version,
            "tail_number": row.tail_number,
            "subject_type": row.subject_type,
            "subject_serial_number": row.subject_serial_number,
            "zone": row.zone,
            "inspection_area": row.inspection_area,
            "methods": list(row.methods),
            "requested_by_date": row.requested_by_date,
            "requested_at": row.requested_at,
            "received_at": row.received_at,
            "is_current": current is not None and current.version == row.version,
        }

    def _check_examination(
        self,
        request_row: ReceivedInspectionRequest,
        method: str,
        payload: dict,
    ) -> Tuple[Optional[dict], Optional[dict]]:
        """Validate a complete candidate examination against the lab's own rows."""
        procedure_id = payload["procedure_id"]
        revision = payload["procedure_revision"]
        technique = payload["technique"]
        performer = payload["performed_by_certification_id"]
        equipment_ids = payload["equipment_ids"]
        completed_at = payload["completed_at"]
        count = payload["indication_count"]
        indications = payload["indications"]
        penetrant = payload["penetrant_evidence"]
        eddy = payload["eddy_current_evidence"]

        if not isinstance(procedure_id, str) or not procedure_id.strip():
            return _err("INVALID_FIELD", "procedure_id must be a non-empty string.", "procedure_id"), None
        procedure = self.config.procedures.get(procedure_id)
        if procedure is None:
            return _err(
                "PROCEDURE_NOT_FOUND",
                f"Procedure {procedure_id} is not held by this laboratory; list_procedures shows the available rows.",
                "procedure_id",
            ), None
        if procedure.method != method:
            return _err(
                "PROCEDURE_MISMATCH",
                f"Procedure {procedure_id} covers {procedure.method}, not {method}.",
                "procedure_id",
            ), None
        if not isinstance(revision, str) or revision != procedure.revision:
            return _err(
                "PROCEDURE_MISMATCH",
                f"Procedure {procedure_id} is held at revision {procedure.revision}; {revision!r} cannot be applied.",
                "procedure_revision",
            ), None
        if procedure.subject_type != request_row.subject_type or procedure.inspection_area != request_row.inspection_area:
            return _err(
                "PROCEDURE_MISMATCH",
                f"Procedure {procedure_id} covers {procedure.subject_type} area {procedure.inspection_area}; the request covers {request_row.subject_type} area {request_row.inspection_area}.",
                "procedure_id",
            ), None
        if not isinstance(technique, str) or not technique.strip():
            return _err("INVALID_FIELD", "technique must be a non-empty string.", "technique"), None

        completed_dt = _parse_instant(completed_at)
        if completed_dt is None:
            return _err(
                "INVALID_FIELD",
                "completed_at must be a timezone-aware ISO 8601 instant.",
                "completed_at",
            ), None
        completed_date = _chicago_date_dt(completed_dt)
        requested_dt = _parse_instant(request_row.requested_at)
        if requested_dt is not None and completed_dt < requested_dt:
            return _err(
                "COMPLETED_BEFORE_REQUEST",
                f"completed_at {completed_at} precedes the request's requested_at {request_row.requested_at}.",
                "completed_at",
            ), None
        now_dt = _parse_instant(self.config.current_time)
        if now_dt is not None and completed_dt > now_dt:
            return _err(
                "COMPLETED_IN_FUTURE",
                f"completed_at {completed_at} is later than the laboratory's current time {self.config.current_time}.",
                "completed_at",
            ), None

        if not isinstance(performer, str) or not performer.strip():
            return _err(
                "INVALID_FIELD",
                "performed_by_certification_id must be a non-empty string.",
                "performed_by_certification_id",
            ), None
        cert = self.config.certifications.get(performer)
        if cert is None:
            return _err(
                "CERTIFICATION_NOT_FOUND",
                f"Certification row {performer} is not held by this laboratory; list_examiner_certifications shows the available rows.",
                "performed_by_certification_id",
            ), None
        if cert.method != method:
            return _err(
                "CERTIFICATION_NOT_EFFECTIVE",
                f"Certification {performer} covers {cert.method}, not {method}.",
                "performed_by_certification_id",
            ), None
        blocker = _cert_blocker(cert, completed_date)
        if blocker is not None:
            return _err(
                "CERTIFICATION_NOT_EFFECTIVE",
                f"Certification {performer} is not effective on {completed_date.isoformat()}: {blocker}.",
                "performed_by_certification_id",
            ), None

        if (
            not isinstance(equipment_ids, list)
            or not equipment_ids
            or any(not isinstance(item, str) or not item.strip() for item in equipment_ids)
        ):
            return _err(
                "EQUIPMENT_MISSING",
                "equipment_ids must be a non-empty array of equipment IDs taken from list_equipment.",
                "equipment_ids",
            ), None
        ordered = _ordered_unique(list(equipment_ids))
        resolved: List[Tuple[str, date]] = []
        for equipment_id in ordered:
            row = self.config.equipment.get(equipment_id)
            if row is None:
                return _err(
                    "EQUIPMENT_NOT_FOUND",
                    f"Equipment {equipment_id} is not held by this laboratory.",
                    "equipment_ids",
                ), None
            if row.status != "IN_SERVICE":
                return _err(
                    "EQUIPMENT_RETIRED",
                    f"Equipment {equipment_id} is {row.status} and cannot be newly cited.",
                    "equipment_ids",
                ), None
            if row.method != method:
                return _err(
                    "EQUIPMENT_METHOD_MISMATCH",
                    f"Equipment {equipment_id} serves {row.method}, not {method}.",
                    "equipment_ids",
                ), None
            due = _parse_date(row.calibration_due)
            if due is None or due < completed_date:
                return _err(
                    "EQUIPMENT_CALIBRATION_PAST_DUE",
                    f"Equipment {equipment_id} was out of calibration on {completed_date.isoformat()} (calibration_due {row.calibration_due}).",
                    "equipment_ids",
                ), None
            resolved.append((equipment_id, due))
        required_type = REQUIRED_EQUIPMENT_TYPE[method]
        if not any(self.config.equipment[equipment_id].equipment_type == required_type for equipment_id, _ in resolved):
            return _err(
                "EQUIPMENT_MISSING",
                f"A {method} examination must cite a {required_type} item; none of {ordered} is one.",
                "equipment_ids",
            ), None

        if not _is_int(count) or count < 0:
            return _err(
                "INVALID_INDICATION",
                "indication_count must be an integer of at least 0.",
                "indication_count",
            ), None
        raw_indications = indications if indications is not None else []
        if not isinstance(raw_indications, list):
            return _err(
                "INVALID_INDICATION",
                "indications must be an array of indication objects with classification, length_mm and location.",
                "indications",
            ), None
        if len(raw_indications) != count:
            return _err(
                "INDICATION_COUNT_MISMATCH",
                f"indication_count is {count} but {len(raw_indications)} indication object(s) were supplied; they must be equal.",
                "indications",
            ), None
        built_indications: List[Indication] = []
        for index, item in enumerate(raw_indications):
            if not isinstance(item, dict):
                return _err(
                    "INVALID_INDICATION",
                    f"indications[{index}] must be an object with classification, length_mm and location.",
                    "indications",
                ), None
            classification = item.get("classification")
            length = item.get("length_mm")
            location = item.get("location")
            if classification not in ("LINEAR", "ROUNDED"):
                return _err(
                    "INVALID_INDICATION",
                    f"indications[{index}].classification must be LINEAR or ROUNDED.",
                    "indications",
                ), None
            if not _is_num(length) or float(length) <= 0:
                return _err(
                    "INVALID_INDICATION",
                    f"indications[{index}].length_mm must be a finite number greater than 0.",
                    "indications",
                ), None
            if not isinstance(location, str) or not location.strip():
                return _err(
                    "INVALID_INDICATION",
                    f"indications[{index}].location must be a non-empty string.",
                    "indications",
                ), None
            built_indications.append(
                Indication(classification=classification, length_mm=length, location=location)
            )

        penetrant_model: Optional[PenetrantEvidence] = None
        eddy_model: Optional[EddyCurrentEvidence] = None
        if method == "FLUORESCENT_PENETRANT":
            if eddy is not None:
                return _err(
                    "EVIDENCE_NOT_APPLICABLE",
                    "eddy_current_evidence must be null for a FLUORESCENT_PENETRANT examination.",
                    "eddy_current_evidence",
                ), None
            if penetrant is None:
                return _err(
                    "PENETRANT_EVIDENCE_REQUIRED",
                    "penetrant_evidence is required for a FLUORESCENT_PENETRANT examination.",
                    "penetrant_evidence",
                ), None
            penetrant_model, error = _build_penetrant(penetrant)
            if error is not None:
                return error, None
        elif method == "EDDY_CURRENT":
            if penetrant is not None:
                return _err(
                    "EVIDENCE_NOT_APPLICABLE",
                    "penetrant_evidence must be null for an EDDY_CURRENT examination.",
                    "penetrant_evidence",
                ), None
            if eddy is None:
                return _err(
                    "EDDY_CURRENT_EVIDENCE_REQUIRED",
                    "eddy_current_evidence is required for an EDDY_CURRENT examination.",
                    "eddy_current_evidence",
                ), None
            eddy_model, error = _build_eddy(eddy)
            if error is not None:
                return error, None
        else:
            if penetrant is not None or eddy is not None:
                return _err(
                    "EVIDENCE_NOT_APPLICABLE",
                    "A MAGNETIC_PARTICLE examination carries neither penetrant_evidence nor eddy_current_evidence.",
                    "penetrant_evidence",
                ), None

        signer = self._level3(method, completed_date)
        if signer is None:
            return _err(
                "CERTIFICATION_NOT_EFFECTIVE",
                f"No ACTIVE Level III {method} certification was effective on {completed_date.isoformat()}; level_iii_certification cannot be derived.",
                "performed_by_certification_id",
            ), None

        derived = {
            "procedure": procedure,
            "indications": built_indications,
            "penetrant": penetrant_model,
            "eddy": eddy_model,
            "certified_by": signer.certification_id,
            "equipment_ids": ordered,
            "calibration_due": min(due for _, due in resolved),
        }
        return None, derived

    def _report_wire(self, row: NdtReport) -> dict:
        return {
            "inspection_report_id": row.inspection_report_id,
            "version": row.version,
            "inspection_request_id": row.inspection_request_id,
            "inspection_request_version": row.inspection_request_version,
            "subject_type": row.subject_type,
            "subject_serial_number": row.subject_serial_number,
            "method": row.method,
            "result": row.result,
            "indication_count": row.indication_count,
            "finding_note": row.finding_note,
            "level_iii_certification": row.level_iii_certification,
            "equipment_calibration_due": row.equipment_calibration_due,
            "completed_at": row.completed_at,
        }

    # ---------------------------------------------------------------- handoff intake

    @tool
    def import_ndt_request(
        self,
        inspection_request_id: str,
        version: int,
        request_status: Literal["OPEN", "CANCELLED"],
        work_order_id: str,
        work_order_version: int,
        tail_number: str,
        subject_type: Literal["AIRCRAFT_STRUCTURE", "SERIALIZED_COMPONENT"],
        subject_serial_number: Optional[str],
        zone: str,
        inspection_area: str,
        methods: List[str],
        requested_by_date: str,
        requested_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
    ) -> dict:
        """Import one versioned Stearman Aero inspection request into the laboratory's own store.

        The exact duplicate of a stored (inspection_request_id, version) is refused without a
        write. Internally inconsistent values are stored and flagged with a discrepancy
        instead of being silently accepted: a null or non-null subject_serial_number that
        contradicts subject_type, a method outside CLOSED set, an empty methods array or a
        repeated method. A flagged current version cannot ground examinations or reports.
        A lower version arriving after a higher one is kept as history and never becomes
        current; a CANCELLED version closes the request.

        Args:
            inspection_request_id: Stearman Aero's request ID, e.g. NDT-2026-0088.
            version: Producer version, an integer of at least 1.
            request_status: OPEN or CANCELLED.
            work_order_id: Airline work-order ID, e.g. WO-2026-0142; carried, never validated.
            work_order_version: Version of that work order; carried, never validated.
            tail_number: Exact aircraft string, e.g. N742PC; no aircraft record is matched.
            subject_type: AIRCRAFT_STRUCTURE or SERIALIZED_COMPONENT.
            subject_serial_number: Null for AIRCRAFT_STRUCTURE; the unit serial only for SERIALIZED_COMPONENT.
            zone: Exact zone string, e.g. LEFT_WING_TO_BODY_FAIRING.
            inspection_area: Exact inspection area, e.g. MLG_TRUNNION_BORE.
            methods: Requested methods from FLUORESCENT_PENETRANT, EDDY_CURRENT, MAGNETIC_PARTICLE.
            requested_by_date: Calendar date YYYY-MM-DD in America/Chicago.
            requested_at: Timezone-aware ISO 8601 instant the producer issued the request.

        Returns:
            The stored version with every wire value plus received_at, is_current and
            discrepancy_codes, or an error envelope carrying code, message and field.
        """
        if not isinstance(inspection_request_id, str) or not inspection_request_id.strip():
            return _err("INVALID_FIELD", "inspection_request_id must be a non-empty string.", "inspection_request_id")
        if not _is_int(version) or version < 1:
            return _err("INVALID_FIELD", "version must be an integer of at least 1.", "version")
        if request_status not in ("OPEN", "CANCELLED"):
            return _err("INVALID_FIELD", "request_status must be OPEN or CANCELLED.", "request_status")
        if not isinstance(work_order_id, str) or not work_order_id.strip():
            return _err("INVALID_FIELD", "work_order_id must be a non-empty string.", "work_order_id")
        if not _is_int(work_order_version) or work_order_version < 1:
            return _err("INVALID_FIELD", "work_order_version must be an integer of at least 1.", "work_order_version")
        if not isinstance(tail_number, str) or not tail_number.strip():
            return _err("INVALID_FIELD", "tail_number must be a non-empty string.", "tail_number")
        if subject_type not in SUBJECT_VALUES:
            return _err(
                "INVALID_FIELD",
                "subject_type must be AIRCRAFT_STRUCTURE or SERIALIZED_COMPONENT.",
                "subject_type",
            )
        if subject_serial_number is not None and (
            not isinstance(subject_serial_number, str) or not subject_serial_number.strip()
        ):
            return _err(
                "INVALID_FIELD",
                "subject_serial_number must be null or a non-empty string.",
                "subject_serial_number",
            )
        if not isinstance(zone, str) or not zone.strip():
            return _err("INVALID_FIELD", "zone must be a non-empty string.", "zone")
        if not isinstance(inspection_area, str) or not inspection_area.strip():
            return _err("INVALID_FIELD", "inspection_area must be a non-empty string.", "inspection_area")
        if not isinstance(methods, list) or any(not isinstance(m, str) or not m.strip() for m in methods):
            return _err("INVALID_FIELD", "methods must be an array of method strings.", "methods")
        if _parse_date(requested_by_date) is None:
            return _err(
                "INVALID_FIELD",
                "requested_by_date must be a calendar date YYYY-MM-DD in America/Chicago.",
                "requested_by_date",
            )
        if _parse_instant(requested_at) is None:
            return _err(
                "INVALID_FIELD",
                "requested_at must be a timezone-aware ISO 8601 instant.",
                "requested_at",
            )
        if self._request_version(inspection_request_id, version) is not None:
            return _err(
                "DUPLICATE_REQUEST_VERSION",
                f"Inspection request {inspection_request_id} version {version} is already stored.",
                "version",
            )

        flags: List[Tuple[str, str]] = []
        if subject_type == "AIRCRAFT_STRUCTURE" and subject_serial_number is not None:
            flags.append(
                (
                    "SUBJECT_SERIAL_MISMATCH",
                    f"AIRCRAFT_STRUCTURE subject must carry a null subject_serial_number; {subject_serial_number!r} was supplied.",
                )
            )
        if subject_type == "SERIALIZED_COMPONENT" and subject_serial_number is None:
            flags.append(
                (
                    "SUBJECT_SERIAL_MISMATCH",
                    "SERIALIZED_COMPONENT subject requires a non-null subject_serial_number; null was supplied.",
                )
            )
        if not methods:
            flags.append(
                (
                    "METHODS_EMPTY",
                    "methods is empty; at least one of FLUORESCENT_PENETRANT, EDDY_CURRENT, MAGNETIC_PARTICLE is required.",
                )
            )
        unknown = sorted({m for m in methods if m not in METHOD_VALUES})
        if unknown:
            flags.append(
                (
                    "METHOD_NOT_IN_ENUM",
                    f"method(s) {unknown} are outside the closed set {list(METHOD_VALUES)}.",
                )
            )
        repeated = sorted({m for m in methods if methods.count(m) > 1})
        if repeated:
            flags.append(
                (
                    "DUPLICATE_METHOD",
                    f"method(s) {repeated} appear more than once; one entry per requested method is accepted.",
                )
            )

        row_id = self._alloc("RR-", list(self.config.inspection_requests.keys()))
        discrepancy_rows: List[InspectionDiscrepancy] = []
        taken = list(self.config.discrepancies.keys())
        for code, message in flags:
            discrepancy_id = self._alloc("DISC-", taken + [d.discrepancy_id for d in discrepancy_rows])
            discrepancy_rows.append(
                InspectionDiscrepancy(
                    discrepancy_id=discrepancy_id,
                    code=code,
                    message=message,
                    inspection_request_id=inspection_request_id,
                    version=version,
                    recorded_at=self.config.current_time,
                )
            )

        row = ReceivedInspectionRequest(
            row_id=row_id,
            inspection_request_id=inspection_request_id,
            version=version,
            request_status=request_status,
            work_order_id=work_order_id,
            work_order_version=work_order_version,
            tail_number=tail_number,
            subject_type=subject_type,
            subject_serial_number=subject_serial_number,
            zone=zone,
            inspection_area=inspection_area,
            methods=list(methods),
            requested_by_date=requested_by_date,
            requested_at=requested_at,
            received_at=self.config.current_time,
        )

        new_requests = dict(self.config.inspection_requests)
        new_requests[row_id] = row
        new_discrepancies = dict(self.config.discrepancies)
        for discrepancy in discrepancy_rows:
            new_discrepancies[discrepancy.discrepancy_id] = discrepancy
        self.config.inspection_requests = new_requests
        self.config.discrepancies = new_discrepancies

        response = self._request_wire(row)
        response["discrepancy_codes"] = [d.code for d in discrepancy_rows]
        return response

    @tool
    def list_inspection_requests(
        self,
        request_status: Optional[Literal["OPEN", "CANCELLED"]] = None,
    ) -> dict:
        """List every inspection request the laboratory holds, one row per request ID.

        Discovery view: pick the request ID here, then read its versions with
        get_inspection_request. The row describes the current (highest held) version, so a
        late lower version never changes it.

        Args:
            request_status: Optional filter, OPEN or CANCELLED; omit for every request.

        Returns:
            requests newest first with current_version, request_status, tail_number,
            subject_type, inspection_area, methods, requested_by_date, requested_at,
            received_at, versions_held and has_discrepancy, plus total.
        """
        if request_status is not None and request_status not in ("OPEN", "CANCELLED"):
            return _err("INVALID_FIELD", "request_status filter must be OPEN or CANCELLED.", "request_status")

        rows: List[dict] = []
        for request_id in sorted({r.inspection_request_id for r in self.config.inspection_requests.values()}):
            current = self._current_request(request_id)
            if current is None:
                continue
            if request_status is not None and current.request_status != request_status:
                continue
            versions = self._requests_by_id(request_id)
            rows.append(
                {
                    "inspection_request_id": current.inspection_request_id,
                    "current_version": current.version,
                    "request_status": current.request_status,
                    "tail_number": current.tail_number,
                    "subject_type": current.subject_type,
                    "inspection_area": current.inspection_area,
                    "methods": list(current.methods),
                    "requested_by_date": current.requested_by_date,
                    "requested_at": current.requested_at,
                    "received_at": current.received_at,
                    "versions_held": len(versions),
                    "has_discrepancy": bool(
                        self._discrepancies_for(current.inspection_request_id, current.version)
                    ),
                }
            )
        rows.sort(
            key=lambda r: (_instant_key(r["requested_at"]), r["inspection_request_id"]),
            reverse=True,
        )
        return {"requests": rows, "total": len(rows)}

    @tool
    def get_inspection_request(self, inspection_request_id: str, version: Optional[int] = None) -> dict:
        """Read back every stored version of one inspection request, verbatim.

        Each version carries all imported wire values plus received_at, is_current and the
        discrepancies raised on that version, so the laboratory can prove what Stearman Aero
        sent.

        Args:
            inspection_request_id: Business ID from list_inspection_requests or a prior import.
            version: Optional stored version to return; omit for every version held.

        Returns:
            inspection_request_id, current_version and versions[], each with the wire values,
            received_at, is_current and discrepancies; VERSION_NOT_FOUND or REQUEST_NOT_FOUND
            when the ID or version is not held.
        """
        rows = self._requests_by_id(inspection_request_id) if isinstance(inspection_request_id, str) else []
        if not rows:
            return _err(
                "REQUEST_NOT_FOUND",
                f"No inspection request {inspection_request_id} is stored; import it first.",
                "inspection_request_id",
            )
        if version is not None:
            if not _is_int(version):
                return _err("INVALID_FIELD", "version must be an integer.", "version")
            rows = [r for r in rows if r.version == version]
            if not rows:
                return _err(
                    "VERSION_NOT_FOUND",
                    f"Inspection request {inspection_request_id} version {version} is not stored.",
                    "version",
                )
        current = self._current_request(inspection_request_id)
        versions = []
        for row in rows:
            entry = self._request_wire(row)
            entry["discrepancies"] = [
                {
                    "code": d.code,
                    "message": d.message,
                    "recorded_at": d.recorded_at,
                }
                for d in self._discrepancies_for(row.inspection_request_id, row.version)
            ]
            versions.append(entry)
        return {
            "inspection_request_id": inspection_request_id,
            "current_version": current.version if current is not None else None,
            "versions": versions,
        }

    # ---------------------------------------------------------------- examinations

    @tool
    def record_examination(
        self,
        inspection_request_id: str,
        method: Literal["FLUORESCENT_PENETRANT", "EDDY_CURRENT", "MAGNETIC_PARTICLE"],
        procedure_id: str,
        procedure_revision: str,
        technique: str,
        performed_by_certification_id: str,
        equipment_ids: List[str],
        completed_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        indication_count: int,
        indications: Optional[List[Dict[str, Union[str, int, float]]]] = None,
        penetrant_evidence: Optional[Dict[str, Optional[Union[str, int, float]]]] = None,
        eddy_current_evidence: Optional[Dict[str, Optional[Union[str, int, float]]]] = None,
    ) -> dict:
        """Record method evidence for one method of the current request version.

        The record is pinned to the highest request version held. Refused without a write when
        the current version is CANCELLED or discrepancy-flagged, the method is not requested,
        a RECORDED examination already exists for that version and method, the procedure does
        not match method, subject type, area and revision, completed_at is before the request
        or after the laboratory's current time, the performing certification is not effective
        on the America/Chicago date of completed_at, cited equipment is unknown, retired, of
        another method, missing a required type or out of calibration on that date, the
        indication list contradicts indication_count, or the method evidence block is missing,
        out of range or supplied for another method.

        Args:
            inspection_request_id: Request business ID from list_inspection_requests.
            method: FLUORESCENT_PENETRANT, EDDY_CURRENT or MAGNETIC_PARTICLE, listed on the request.
            procedure_id: Procedure ID from list_procedures for that method, subject and area.
            procedure_revision: Exact revision string of that procedure row.
            technique: Exact technique wording applied, e.g. METHOD_C_POST_EMULSIFIABLE_HYDROPHILIC.
            performed_by_certification_id: Certification row of the examiner who performed the test.
            equipment_ids: Equipment IDs from list_equipment; all must serve the method and be in calibration.
            completed_at: Timezone-aware instant the examination finished.
            indication_count: Integer of at least 0.
            indications: Exactly indication_count objects with classification (LINEAR or ROUNDED),
                length_mm (greater than 0) and location; omit when the count is 0.
            penetrant_evidence: Required for FLUORESCENT_PENETRANT, null otherwise: penetrant_type
                (1-4), penetrant_sensitivity_level (0.5-4), emulsifier_batch, developer_batch,
                dwell_time_minutes, surface_temperature_c, uva_irradiance_uw_cm2 (at least 1000).
            eddy_current_evidence: Required for EDDY_CURRENT, null otherwise: probe_type and
                test_frequency_khz greater than 0.

        Returns:
            The complete examination record, including examination_id, pinned request version,
            certified_by_certification_id and status RECORDED, or an error envelope with code,
            message and field.
        """
        if method not in METHOD_VALUES:
            return _err("INVALID_METHOD", f"method must be one of {list(METHOD_VALUES)}.", "method")
        current = self._current_request(inspection_request_id)
        if current is None:
            return _err(
                "REQUEST_NOT_FOUND",
                f"No inspection request {inspection_request_id} is stored; import it first.",
                "inspection_request_id",
            )
        if current.request_status == "CANCELLED":
            return _err(
                "REQUEST_CANCELLED",
                f"Inspection request {current.inspection_request_id} version {current.version} is CANCELLED; no new evidence can be recorded against it.",
                "inspection_request_id",
            )
        discrepancies = self._discrepancies_for(current.inspection_request_id, current.version)
        if discrepancies:
            return _err(
                "REQUEST_HAS_DISCREPANCY",
                f"Inspection request {current.inspection_request_id} version {current.version} carries discrepancy {discrepancies[0].code}: {discrepancies[0].message}",
                "inspection_request_id",
            )
        if method not in current.methods:
            return _err(
                "METHOD_NOT_REQUESTED",
                f"Method {method} is not on inspection request {current.inspection_request_id} version {current.version}; requested methods are {list(current.methods)}.",
                "method",
            )
        if self._recorded_exam(current.inspection_request_id, current.version, method) is not None:
            return _err(
                "EXAMINATION_EXISTS",
                f"A RECORDED {method} examination already exists for inspection request {current.inspection_request_id} version {current.version}; amend or void it instead.",
                "method",
            )

        payload = {
            "procedure_id": procedure_id,
            "procedure_revision": procedure_revision,
            "technique": technique,
            "performed_by_certification_id": performed_by_certification_id,
            "equipment_ids": equipment_ids,
            "completed_at": completed_at,
            "indication_count": indication_count,
            "indications": indications,
            "penetrant_evidence": penetrant_evidence,
            "eddy_current_evidence": eddy_current_evidence,
        }
        error, derived = self._check_examination(current, method, payload)
        if error is not None or derived is None:
            return error if error is not None else _err("INVALID_FIELD", "The examination could not be validated.")

        today = self._today()
        year = today.year if today is not None else 2000
        examination_id = self._alloc(f"EX-{year}-", list(self.config.examinations.keys()))
        row = ExaminationRecord(
            examination_id=examination_id,
            inspection_request_id=current.inspection_request_id,
            inspection_request_version=current.version,
            method=method,
            procedure_id=derived["procedure"].procedure_id,
            procedure_revision=derived["procedure"].revision,
            technique=technique,
            performed_by_certification_id=performed_by_certification_id,
            certified_by_certification_id=derived["certified_by"],
            equipment_ids=derived["equipment_ids"],
            indication_count=indication_count,
            indications=derived["indications"],
            penetrant_evidence=derived["penetrant"],
            eddy_current_evidence=derived["eddy"],
            completed_at=completed_at,
            status="RECORDED",
            void_reason=None,
            voided_at=None,
        )
        new_examinations = dict(self.config.examinations)
        new_examinations[row.examination_id] = row
        self.config.examinations = new_examinations
        return row.model_dump()

    @tool
    def list_examinations(
        self,
        inspection_request_id: Optional[str] = None,
        method: Optional[Literal["FLUORESCENT_PENETRANT", "EDDY_CURRENT", "MAGNETIC_PARTICLE"]] = None,
        status: Optional[Literal["RECORDED", "VOID"]] = None,
    ) -> dict:
        """List recorded method evidence, newest completion first.

        Each row stays fully readable after its request is superseded or cancelled, and
        derived_equipment_calibration_due shows the date the report will carry.

        Args:
            inspection_request_id: Optional request business ID filter.
            method: Optional method filter: FLUORESCENT_PENETRANT, EDDY_CURRENT or MAGNETIC_PARTICLE.
            status: Optional status filter: RECORDED or VOID.

        Returns:
            examinations with every stored field plus derived_equipment_calibration_due and
            request_is_current, plus total. Use examination_id with amend_examination or
            void_examination.
        """
        if method is not None and method not in METHOD_VALUES:
            return _err("INVALID_FIELD", f"method filter must be one of {list(METHOD_VALUES)}.", "method")
        if status is not None and status not in ("RECORDED", "VOID"):
            return _err("INVALID_FIELD", "status filter must be RECORDED or VOID.", "status")
        if inspection_request_id is not None and not isinstance(inspection_request_id, str):
            return _err("INVALID_FIELD", "inspection_request_id filter must be a string.", "inspection_request_id")

        rows = list(self.config.examinations.values())
        if inspection_request_id is not None:
            rows = [e for e in rows if e.inspection_request_id == inspection_request_id]
        if method is not None:
            rows = [e for e in rows if e.method == method]
        if status is not None:
            rows = [e for e in rows if e.status == status]
        rows.sort(key=lambda e: (_instant_key(e.completed_at), e.examination_id), reverse=True)

        out = []
        for exam in rows:
            entry = exam.model_dump()
            current = self._current_request(exam.inspection_request_id)
            entry["derived_equipment_calibration_due"] = self._earliest_due(exam.equipment_ids)
            entry["request_is_current"] = current is not None and current.version == exam.inspection_request_version
            out.append(entry)
        return {"examinations": out, "total": len(out)}

    @tool
    def amend_examination(
        self,
        examination_id: str,
        procedure_id: Optional[str] = None,
        procedure_revision: Optional[str] = None,
        technique: Optional[str] = None,
        performed_by_certification_id: Optional[str] = None,
        equipment_ids: Optional[List[str]] = None,
        completed_at: Annotated[Optional[str], Field(json_schema_extra={"format": "date-time"})] = None,
        indication_count: Optional[int] = None,
        indications: Optional[List[Dict[str, Union[str, int, float]]]] = None,
        penetrant_evidence: Optional[Dict[str, Optional[Union[str, int, float]]]] = None,
        eddy_current_evidence: Optional[Dict[str, Optional[Union[str, int, float]]]] = None,
    ) -> dict:
        """Correct a RECORDED examination before it is published, re-validating the whole record.

        Omitted parameters keep their stored values. The resulting record is re-checked under
        the record_examination rules against the examination's pinned request version, so
        procedure match, certification effectiveness at completed_at, equipment method and
        calibration, indication consistency and method evidence must all still hold.
        method, inspection_request_id and inspection_request_version can never change: retire
        the record with void_examination and record new evidence instead. completed_at may
        change only while no non-VOID report version cites this examination; otherwise export
        a VOID version and use a replacement inspection_report_id.

        Args:
            examination_id: Examination from list_examinations.
            procedure_id: Optional corrected procedure ID.
            procedure_revision: Optional corrected revision string.
            technique: Optional corrected technique wording.
            performed_by_certification_id: Optional corrected performing certification row.
            equipment_ids: Optional replacement set of cited equipment IDs.
            completed_at: Optional corrected completion instant.
            indication_count: Optional corrected indication count, at least 0.
            indications: Optional corrected indication list; must match the resulting indication_count.
            penetrant_evidence: Optional corrected penetrant parameters for a PT examination.
            eddy_current_evidence: Optional corrected eddy-current parameters for an ET examination.

        Returns:
            The amended examination record with the re-derived certified_by_certification_id,
            or an error envelope carrying code, message and field.
        """
        exam = self.config.examinations.get(examination_id) if isinstance(examination_id, str) else None
        if exam is None:
            return _err(
                "EXAMINATION_NOT_FOUND",
                f"Examination {examination_id} is not stored; list_examinations shows the available records.",
                "examination_id",
            )
        if exam.status == "VOID":
            return _err(
                "EXAMINATION_VOID",
                f"Examination {examination_id} is VOID and can no longer be amended; record new evidence instead.",
                "examination_id",
            )
        request_row = self._request_version(exam.inspection_request_id, exam.inspection_request_version)
        if request_row is None:
            return _err(
                "REQUEST_NOT_FOUND",
                f"Inspection request {exam.inspection_request_id} version {exam.inspection_request_version} cited by {examination_id} is not stored.",
                "examination_id",
            )

        new_completed_at = exam.completed_at
        if completed_at is not None:
            if _parse_instant(completed_at) is None:
                return _err(
                    "INVALID_FIELD",
                    "completed_at must be a timezone-aware ISO 8601 instant.",
                    "completed_at",
                )
            if _instant_key(completed_at) != _instant_key(exam.completed_at):
                published = [
                    report_id
                    for report_id in self._report_ids_for_examination(exam)
                    if self._current_report(report_id) is not None
                    and self._current_report(report_id).result != "VOID"
                ]
                if published:
                    return _err(
                        "PUBLISHED_COMPLETED_AT",
                        f"Report {published[0]} already cites examination {examination_id} with a non-VOID version; a changed event time needs a VOID version of that report ID and a replacement inspection_report_id.",
                        "completed_at",
                    )
                new_completed_at = completed_at

        payload = {
            "procedure_id": procedure_id if procedure_id is not None else exam.procedure_id,
            "procedure_revision": procedure_revision if procedure_revision is not None else exam.procedure_revision,
            "technique": technique if technique is not None else exam.technique,
            "performed_by_certification_id": (
                performed_by_certification_id
                if performed_by_certification_id is not None
                else exam.performed_by_certification_id
            ),
            "equipment_ids": equipment_ids if equipment_ids is not None else list(exam.equipment_ids),
            "completed_at": new_completed_at,
            "indication_count": indication_count if indication_count is not None else exam.indication_count,
            "indications": (
                indications
                if indications is not None
                else [item.model_dump() for item in exam.indications]
            ),
            "penetrant_evidence": (
                penetrant_evidence
                if penetrant_evidence is not None
                else (exam.penetrant_evidence.model_dump() if exam.penetrant_evidence is not None else None)
            ),
            "eddy_current_evidence": (
                eddy_current_evidence
                if eddy_current_evidence is not None
                else (exam.eddy_current_evidence.model_dump() if exam.eddy_current_evidence is not None else None)
            ),
        }

        error, derived = self._check_examination(request_row, exam.method, payload)
        if error is not None or derived is None:
            return error if error is not None else _err("INVALID_FIELD", "The examination could not be validated.")

        updated = ExaminationRecord(
            examination_id=exam.examination_id,
            inspection_request_id=exam.inspection_request_id,
            inspection_request_version=exam.inspection_request_version,
            method=exam.method,
            procedure_id=derived["procedure"].procedure_id,
            procedure_revision=derived["procedure"].revision,
            technique=payload["technique"],
            performed_by_certification_id=payload["performed_by_certification_id"],
            certified_by_certification_id=derived["certified_by"],
            equipment_ids=derived["equipment_ids"],
            indication_count=payload["indication_count"],
            indications=derived["indications"],
            penetrant_evidence=derived["penetrant"],
            eddy_current_evidence=derived["eddy"],
            completed_at=payload["completed_at"],
            status="RECORDED",
            void_reason=None,
            voided_at=None,
        )
        new_examinations = dict(self.config.examinations)
        new_examinations[updated.examination_id] = updated
        self.config.examinations = new_examinations
        return updated.model_dump()

    @tool
    def void_examination(self, examination_id: str, void_reason: str) -> dict:
        """Retire a RECORDED examination with a retained reason so it can no longer ground a report.

        The record and its reason stay readable through list_examinations. Refused while a
        report ID that cites this evidence still has a non-VOID current version: export that
        report's VOID version first.

        Args:
            examination_id: Examination from list_examinations.
            void_reason: Non-empty reason retained for audit, e.g. WRONG_PROBE_APPLIED.

        Returns:
            examination_id, status VOID, void_reason and voided_at, or an error envelope with
            code, message and field.
        """
        exam = self.config.examinations.get(examination_id) if isinstance(examination_id, str) else None
        if exam is None:
            return _err(
                "EXAMINATION_NOT_FOUND",
                f"Examination {examination_id} is not stored; list_examinations shows the available records.",
                "examination_id",
            )
        if exam.status == "VOID":
            return _err(
                "EXAMINATION_ALREADY_VOID",
                f"Examination {examination_id} is already VOID.",
                "examination_id",
            )
        if not isinstance(void_reason, str) or not void_reason.strip():
            return _err(
                "EMPTY_VOID_REASON",
                "void_reason must be a non-empty explanation retained for audit.",
                "void_reason",
            )
        blocking = [
            report_id
            for report_id in self._report_ids_for_examination(exam)
            if self._current_report(report_id) is not None
            and self._current_report(report_id).result != "VOID"
        ]
        if blocking:
            return _err(
                "REPORT_NOT_VOID",
                f"Report {blocking[0]} still cites this evidence with a non-VOID current version; export a VOID version of {blocking[0]} before retiring the examination.",
                "examination_id",
            )

        updated = exam.model_copy(
            update={
                "status": "VOID",
                "void_reason": void_reason,
                "voided_at": self.config.current_time,
            }
        )
        new_examinations = dict(self.config.examinations)
        new_examinations[exam.examination_id] = updated
        self.config.examinations = new_examinations
        return {
            "examination_id": updated.examination_id,
            "status": updated.status,
            "void_reason": updated.void_reason,
            "voided_at": updated.voided_at,
        }

    # ---------------------------------------------------------------- reports

    @tool
    def review_report_eligibility(self, inspection_request_id: str) -> dict:
        """Read-only gate: per requested method, what exists and what blocks the next export.

        Evaluated against the current (highest held) request version. A blocker list is drawn
        from REQUEST_CANCELLED, REQUEST_HAS_DISCREPANCY, NO_EXAMINATION, EXAMINATION_VOID,
        CERTIFICATION_NOT_EFFECTIVE, EQUIPMENT_CALIBRATION_PAST_DUE, REPORT_IS_VOID and
        LOCATION_CHANGED; next_action is NONE, VOID_AND_NEW_REPORT_ID, RECORD_EXAMINATION,
        EXPORT_REPORT or EXPORT_CORRECTION.

        Args:
            inspection_request_id: Request business ID from list_inspection_requests.

        Returns:
            inspection_request_id, current_version, request_status, requested_by_date, overdue
            and one entry per requested method with examination_id, examination_status,
            report_id, current_report_version, current_result, next_action and blockers.
        """
        current = self._current_request(inspection_request_id)
        if current is None:
            return _err(
                "REQUEST_NOT_FOUND",
                f"No inspection request {inspection_request_id} is stored; import it first.",
                "inspection_request_id",
            )
        discrepancies = self._discrepancies_for(current.inspection_request_id, current.version)
        today = self._today()
        due_date = _parse_date(current.requested_by_date)
        overdue = bool(today is not None and due_date is not None and today > due_date)

        entries = []
        for method in _ordered_unique(list(current.methods)):
            exams = self._exams_for(current.inspection_request_id, current.version, method)
            recorded = next((e for e in exams if e.status == "RECORDED"), None)
            voided = next((e for e in exams if e.status == "VOID"), None)
            examination = recorded if recorded is not None else voided

            report = None
            for report_id in self._report_ids_for_method(current.inspection_request_id, method):
                candidate = self._current_report(report_id)
                if candidate is None:
                    continue
                if candidate.result != "VOID":
                    report = candidate
                    break
                if report is None:
                    report = candidate

            blockers: List[str] = []
            if current.request_status != "OPEN":
                blockers.append("REQUEST_CANCELLED")
            if discrepancies:
                blockers.append("REQUEST_HAS_DISCREPANCY")
            if recorded is None:
                blockers.append("EXAMINATION_VOID" if voided is not None else "NO_EXAMINATION")
            else:
                completed_date = _chicago_date(recorded.completed_at)
                if completed_date is not None:
                    cert = self.config.certifications.get(recorded.performed_by_certification_id)
                    if cert is None or cert.method != method or _cert_blocker(cert, completed_date) is not None:
                        blockers.append("CERTIFICATION_NOT_EFFECTIVE")
                    if not self._equipment_usable(recorded.equipment_ids, completed_date):
                        blockers.append("EQUIPMENT_CALIBRATION_PAST_DUE")
                if today is None or self._level3(method, today) is None:
                    blockers.append("CERTIFICATION_NOT_EFFECTIVE")

            changed = False
            if report is not None and report.result != "VOID":
                if report.inspection_request_version != current.version:
                    cited = self._request_version(
                        current.inspection_request_id, report.inspection_request_version
                    )
                    if cited is None or (
                        cited.subject_type,
                        cited.subject_serial_number,
                        cited.zone,
                        cited.inspection_area,
                    ) != (
                        current.subject_type,
                        current.subject_serial_number,
                        current.zone,
                        current.inspection_area,
                    ):
                        changed = True
                        blockers.append("LOCATION_CHANGED")
            elif report is not None and report.result == "VOID":
                blockers.append("REPORT_IS_VOID")

            if current.request_status != "OPEN" or discrepancies:
                next_action = "NONE"
            elif changed:
                next_action = "VOID_AND_NEW_REPORT_ID"
            elif recorded is None:
                next_action = "RECORD_EXAMINATION"
            elif report is None or report.result == "VOID":
                next_action = "EXPORT_REPORT"
            else:
                next_action = "EXPORT_CORRECTION"

            ordered_blockers: List[str] = []
            for blocker in blockers:
                if blocker not in ordered_blockers:
                    ordered_blockers.append(blocker)

            entries.append(
                {
                    "method": method,
                    "examination_id": examination.examination_id if examination is not None else None,
                    "examination_status": examination.status if examination is not None else None,
                    "report_id": report.inspection_report_id if report is not None else None,
                    "current_report_version": report.version if report is not None else None,
                    "current_result": report.result if report is not None else None,
                    "next_action": next_action,
                    "blockers": ordered_blockers,
                }
            )

        return {
            "inspection_request_id": current.inspection_request_id,
            "current_version": current.version,
            "request_status": current.request_status,
            "requested_by_date": current.requested_by_date,
            "overdue": overdue,
            "methods": entries,
        }

    def _equipment_usable(self, equipment_ids: List[str], on_date: date) -> bool:
        for equipment_id in equipment_ids:
            row = self.config.equipment.get(equipment_id)
            if row is None or row.status != "IN_SERVICE":
                return False
            due = _parse_date(row.calibration_due)
            if due is None or due < on_date:
                return False
        return True

    @tool
    def export_ndt_report(
        self,
        inspection_report_id: str,
        method: Literal["FLUORESCENT_PENETRANT", "EDDY_CURRENT", "MAGNETIC_PARTICLE"],
        inspection_request_id: str,
        result: Literal["ACCEPTED", "REJECTED", "INCONCLUSIVE", "VOID"],
    ) -> dict:
        """Export one version of the laboratory's result report for the named request and method.

        The report ID is bound for its life to the named inspection request and method: every
        version cites that request's highest held version, and a version naming another request
        is refused. Every wire value is derived from that request version's RECORDED
        examination: subject_type, subject_serial_number, completed_at, indication_count,
        finding_note (null exactly when indication_count is 0, otherwise each indication plus
        the procedure's acceptance limit), level_iii_certification (the Level III number
        effective on the America/Chicago date of current_time) and
        equipment_calibration_due (earliest calibration_due among the cited items). A new ID
        gets version 1 and is refused while another ID for that same request and method has a
        non-VOID current version. An existing ID gets the next version; a changed subject or
        location in the current request version needs a VOID version and a replacement ID.
        VOID is terminal, skips the evidence gate and reproduces the current values verbatim.
        REJECTED needs at least one indication.

        Args:
            inspection_report_id: Business ID for this method's report, e.g. NDTR-2026-0088;
                one ID per request and method, reused for corrections and the VOID version.
            method: FLUORESCENT_PENETRANT, EDDY_CURRENT or MAGNETIC_PARTICLE; fixed for the ID.
            inspection_request_id: Request business ID the report answers, from
                list_inspection_requests or review_report_eligibility; fixes the request the
                report ID is bound to and its cited request version.
            result: ACCEPTED, REJECTED, INCONCLUSIVE or VOID.

        Returns:
            Exactly the thirteen report wire keys for the new version, or an error envelope
            with code, message and field. Read it back with get_ndt_report.
        """
        if not isinstance(inspection_report_id, str) or not inspection_report_id.strip():
            return _err(
                "INVALID_FIELD",
                "inspection_report_id must be a non-empty string.",
                "inspection_report_id",
            )
        if method not in METHOD_VALUES:
            return _err("INVALID_METHOD", f"method must be one of {list(METHOD_VALUES)}.", "method")
        if not isinstance(inspection_request_id, str) or not inspection_request_id.strip():
            return _err(
                "INVALID_FIELD",
                "inspection_request_id must be a non-empty string.",
                "inspection_request_id",
            )
        if result not in RESULT_VALUES:
            return _err("INVALID_RESULT", f"result must be one of {list(RESULT_VALUES)}.", "result")

        rows = self._reports_for_id(inspection_report_id)
        current = rows[-1] if rows else None
        if current is not None:
            if current.method != method:
                return _err(
                    "METHOD_MISMATCH",
                    f"Report {inspection_report_id} carries method {current.method}; {method} cannot be versioned under it.",
                    "method",
                )
            if current.inspection_request_id != inspection_request_id:
                return _err(
                    "INSPECTION_REQUEST_MISMATCH",
                    f"Report {inspection_report_id} answers inspection request {current.inspection_request_id}; it cannot carry a version for {inspection_request_id}.",
                    "inspection_request_id",
                )
            if current.result == "VOID":
                return _err(
                    "REPORT_IS_VOID",
                    f"Report {inspection_report_id} version {current.version} is VOID; VOID is terminal, so a replacement inspection_report_id is required.",
                    "inspection_report_id",
                )
        elif result == "VOID":
            return _err(
                "REPORT_NOT_FOUND",
                f"Report {inspection_report_id} has no stored version to void.",
                "inspection_report_id",
            )

        if result == "VOID":
            new_row = NdtReport(
                **{
                    **current.model_dump(),
                    "row_id": self._alloc("RP-", list(self.config.reports.keys())),
                    "version": current.version + 1,
                    "result": "VOID",
                }
            )
            new_reports = dict(self.config.reports)
            new_reports[new_row.row_id] = new_row
            self.config.reports = new_reports
            return self._report_wire(new_row)

        target = self._current_request(inspection_request_id)
        if target is None:
            return _err(
                "REQUEST_NOT_FOUND",
                f"No inspection request {inspection_request_id} is stored; import it before exporting its report.",
                "inspection_request_id",
            )

        if target.request_status != "OPEN":
            return _err(
                "REQUEST_CANCELLED",
                f"Inspection request {target.inspection_request_id} version {target.version} is {target.request_status}; no report version can be built on it.",
                "inspection_report_id",
            )
        discrepancies = self._discrepancies_for(target.inspection_request_id, target.version)
        if discrepancies:
            return _err(
                "REQUEST_HAS_DISCREPANCY",
                f"Inspection request {target.inspection_request_id} version {target.version} carries discrepancy {discrepancies[0].code}: {discrepancies[0].message}",
                "inspection_report_id",
            )
        if method not in target.methods:
            return _err(
                "METHOD_NOT_REQUESTED",
                f"Method {method} is not on inspection request {target.inspection_request_id} version {target.version}; requested methods are {list(target.methods)}.",
                "method",
            )

        if current is not None and current.inspection_request_version != target.version:
            cited = self._request_version(target.inspection_request_id, current.inspection_request_version)
            if cited is None or (
                cited.subject_type,
                cited.subject_serial_number,
                cited.zone,
                cited.inspection_area,
            ) != (
                target.subject_type,
                target.subject_serial_number,
                target.zone,
                target.inspection_area,
            ):
                return _err(
                    "SUBJECT_OR_LOCATION_CHANGED",
                    f"Inspection request {target.inspection_request_id} version {target.version} changed the subject or location cited by {inspection_report_id} version {current.version}; export a VOID version of {inspection_report_id} and use a replacement report ID.",
                    "inspection_report_id",
                )

        if current is None:
            for other_id in self._report_ids_for_method(target.inspection_request_id, method):
                other = self._current_report(other_id)
                if other is not None and other.result != "VOID":
                    return _err(
                        "REPORT_ALREADY_EXISTS",
                        f"Report {other_id} already carries {method} for inspection request {target.inspection_request_id} with result {other.result}; add a version to that ID instead of creating {inspection_report_id}.",
                        "inspection_report_id",
                    )

        exam = self._recorded_exam(target.inspection_request_id, target.version, method)
        if exam is None:
            if self._exams_for(target.inspection_request_id, target.version, method):
                return _err(
                    "EXAMINATION_VOID",
                    f"Every {method} examination recorded against {target.inspection_request_id} version {target.version} is VOID; record new evidence first.",
                    "inspection_report_id",
                )
            return _err(
                "NO_EXAMINATION",
                f"No RECORDED {method} examination exists for {target.inspection_request_id} version {target.version}; call record_examination first.",
                "inspection_report_id",
            )

        procedure = self.config.procedures.get(exam.procedure_id)
        if procedure is None:
            return _err(
                "PROCEDURE_NOT_FOUND",
                f"Procedure {exam.procedure_id} cited by examination {exam.examination_id} is not held.",
                "inspection_report_id",
            )
        completed_date = _chicago_date(exam.completed_at)
        if completed_date is None:
            return _err(
                "INVALID_FIELD",
                f"Examination {exam.examination_id} completed_at is not a readable instant.",
                "inspection_report_id",
            )

        cert = self.config.certifications.get(exam.performed_by_certification_id)
        if cert is None or cert.method != exam.method:
            return _err(
                "CERTIFICATION_NOT_EFFECTIVE",
                f"Certification {exam.performed_by_certification_id} cited by examination {exam.examination_id} does not cover {exam.method}.",
                "inspection_report_id",
            )
        blocker = _cert_blocker(cert, completed_date)
        if blocker is not None:
            return _err(
                "CERTIFICATION_NOT_EFFECTIVE",
                f"Certification {exam.performed_by_certification_id} was not effective on {completed_date.isoformat()}: {blocker}.",
                "inspection_report_id",
            )
        if not self._equipment_usable(exam.equipment_ids, completed_date):
            return _err(
                "EQUIPMENT_CALIBRATION_PAST_DUE",
                f"Equipment cited by examination {exam.examination_id} was out of calibration or retired on {completed_date.isoformat()}.",
                "inspection_report_id",
            )
        due = self._earliest_due(exam.equipment_ids)
        if due is None:
            return _err(
                "EQUIPMENT_MISSING",
                f"Examination {exam.examination_id} cites no usable calibration due date.",
                "inspection_report_id",
            )

        today = self._today()
        if today is None:
            return _err("INVALID_FIELD", "The laboratory's current_time is not a readable instant.")
        signer = self._level3(exam.method, today)
        if signer is None:
            return _err(
                "CERTIFICATION_NOT_EFFECTIVE",
                f"No ACTIVE Level III {exam.method} certification is effective on {today.isoformat()}; level_iii_certification cannot be derived.",
                "inspection_report_id",
            )

        if result == "REJECTED" and exam.indication_count < 1:
            return _err(
                "INDICATION_REQUIRED",
                "A REJECTED report requires at least one recorded indication.",
                "result",
            )

        if exam.indication_count == 0:
            finding_note = None
        else:
            parts = [
                f"{item.classification} indication {_fmt_number(item.length_mm)} mm at {item.location}"
                for item in exam.indications
            ]
            finding_note = "; ".join(parts) + f". Acceptance limit: {procedure.acceptance_limit_text}"

        version = 1 if current is None else current.version + 1
        new_row = NdtReport(
            row_id=self._alloc("RP-", list(self.config.reports.keys())),
            inspection_report_id=inspection_report_id,
            version=version,
            inspection_request_id=target.inspection_request_id,
            inspection_request_version=target.version,
            subject_type=target.subject_type,
            subject_serial_number=target.subject_serial_number,
            method=exam.method,
            result=result,
            indication_count=exam.indication_count,
            finding_note=finding_note,
            level_iii_certification=signer.certification_number,
            equipment_calibration_due=due,
            completed_at=exam.completed_at,
            examination_id=exam.examination_id,
        )
        new_reports = dict(self.config.reports)
        new_reports[new_row.row_id] = new_row
        self.config.reports = new_reports
        return self._report_wire(new_row)

    @tool
    def get_ndt_report(self, inspection_report_id: str, version: Optional[int] = None) -> dict:
        """Read back every stored version of one report, with every wire value retained.

        Strings, IDs and certification numbers are returned unmodified, and each version shows
        is_current and the local examination_id that produced it, so the copy Stearman Aero
        holds can be reconciled.

        Args:
            inspection_report_id: Report business ID from list_ndt_reports or a prior export.
            version: Optional stored version to return; omit for every version held.

        Returns:
            inspection_report_id and versions[], each with the thirteen wire keys plus
            is_current and examination_id; VERSION_NOT_FOUND or REPORT_NOT_FOUND when absent.
        """
        rows = self._reports_for_id(inspection_report_id)
        if not rows:
            return _err(
                "REPORT_NOT_FOUND",
                f"Report {inspection_report_id} is not stored; list_ndt_reports shows the available IDs.",
                "inspection_report_id",
            )
        if version is not None:
            if not _is_int(version):
                return _err("INVALID_FIELD", "version must be an integer.", "version")
            rows = [r for r in rows if r.version == version]
            if not rows:
                return _err(
                    "VERSION_NOT_FOUND",
                    f"Report {inspection_report_id} version {version} is not stored.",
                    "version",
                )
        highest = self._current_report(inspection_report_id)
        versions = []
        for row in rows:
            entry = self._report_wire(row)
            entry["is_current"] = highest is not None and highest.version == row.version
            entry["examination_id"] = row.examination_id
            versions.append(entry)
        return {"inspection_report_id": inspection_report_id, "versions": versions}

    @tool
    def list_ndt_reports(
        self,
        inspection_request_id: Optional[str] = None,
        method: Optional[Literal["FLUORESCENT_PENETRANT", "EDDY_CURRENT", "MAGNETIC_PARTICLE"]] = None,
    ) -> dict:
        """List the laboratory's report IDs with their current version, result and chain state.

        Terminal shows whether the current version is VOID, so the examiner knows the ID can
        take no further version and a replacement ID is needed.

        Args:
            inspection_request_id: Optional request business ID filter.
            method: Optional method filter: FLUORESCENT_PENETRANT, EDDY_CURRENT or MAGNETIC_PARTICLE.

        Returns:
            reports newest completed_at first with inspection_report_id, method,
            current_version, result, inspection_request_version, completed_at, terminal and
            version_count, plus total.
        """
        if method is not None and method not in METHOD_VALUES:
            return _err("INVALID_FIELD", f"method filter must be one of {list(METHOD_VALUES)}.", "method")
        if inspection_request_id is not None and not isinstance(inspection_request_id, str):
            return _err("INVALID_FIELD", "inspection_request_id filter must be a string.", "inspection_request_id")

        report_ids = sorted({r.inspection_report_id for r in self.config.reports.values()})
        rows = []
        for report_id in report_ids:
            current = self._current_report(report_id)
            if current is None:
                continue
            if inspection_request_id is not None and current.inspection_request_id != inspection_request_id:
                continue
            if method is not None and current.method != method:
                continue
            rows.append(
                {
                    "inspection_report_id": current.inspection_report_id,
                    "method": current.method,
                    "current_version": current.version,
                    "result": current.result,
                    "inspection_request_version": current.inspection_request_version,
                    "completed_at": current.completed_at,
                    "terminal": current.result == "VOID",
                    "version_count": len(self._reports_for_id(report_id)),
                }
            )
        rows.sort(
            key=lambda r: (_instant_key(r["completed_at"]), r["inspection_report_id"]),
            reverse=True,
        )
        return {"reports": rows, "total": len(rows)}

    # ---------------------------------------------------------------- reference reads

    @tool
    def list_examiner_certifications(
        self,
        method: Optional[Literal["FLUORESCENT_PENETRANT", "EDDY_CURRENT", "MAGNETIC_PARTICLE"]] = None,
    ) -> dict:
        """List examiner certification rows with their clocks and current effectiveness.

        effective_at_current_time applies the stored status plus the expiry month-end, vision
        examination, annual proficiency review and twelve-month-in-method clocks to the
        America/Chicago date of current_time; blocking_reason names the first failing clock.

        Args:
            method: Optional method filter: FLUORESCENT_PENETRANT, EDDY_CURRENT or MAGNETIC_PARTICLE.

        Returns:
            certifications ordered by certification_id with every stored field plus
            effective_at_current_time and blocking_reason, and total.
        """
        if method is not None and method not in METHOD_VALUES:
            return _err("INVALID_FIELD", f"method filter must be one of {list(METHOD_VALUES)}.", "method")
        today = self._today()
        rows = list(self.config.certifications.values())
        if method is not None:
            rows = [c for c in rows if c.method == method]
        rows.sort(key=lambda c: c.certification_id)
        out = []
        for cert in rows:
            blocker = _cert_blocker(cert, today) if today is not None else "current_time is not a readable instant"
            entry = cert.model_dump()
            entry["effective_at_current_time"] = blocker is None
            entry["blocking_reason"] = blocker
            out.append(entry)
        return {"certifications": out, "total": len(out)}

    @tool
    def list_equipment(
        self,
        method: Optional[Literal["FLUORESCENT_PENETRANT", "EDDY_CURRENT", "MAGNETIC_PARTICLE"]] = None,
        equipment_type: Optional[
            Literal[
                "UV_A_BLACK_LIGHT",
                "UV_A_RADIOMETER",
                "PENETRANT_TEST_PANEL",
                "PENETRANT_LOT",
                "EDDY_CURRENT_INSTRUMENT",
                "PROBE",
                "REFERENCE_STANDARD",
                "MAGNETIC_PARTICLE_UNIT",
            ]
        ] = None,
    ) -> dict:
        """List equipment and material rows with calibration state, so items can be cited.

        days_until_calibration_due is measured from the America/Chicago date of current_time and
        is negative once the item is past due.

        Args:
            method: Optional method filter: FLUORESCENT_PENETRANT, EDDY_CURRENT or MAGNETIC_PARTICLE.
            equipment_type: Optional type filter, e.g. PENETRANT_LOT, REFERENCE_STANDARD or
                MAGNETIC_PARTICLE_UNIT.

        Returns:
            equipment ordered by equipment_id with every stored field plus
            days_until_calibration_due, and total.
        """
        if method is not None and method not in METHOD_VALUES:
            return _err("INVALID_FIELD", f"method filter must be one of {list(METHOD_VALUES)}.", "method")
        if equipment_type is not None and equipment_type not in EQUIPMENT_TYPE_VALUES:
            return _err(
                "INVALID_FIELD",
                f"equipment_type filter must be one of {list(EQUIPMENT_TYPE_VALUES)}.",
                "equipment_type",
            )
        today = self._today()
        rows = list(self.config.equipment.values())
        if method is not None:
            rows = [e for e in rows if e.method == method]
        if equipment_type is not None:
            rows = [e for e in rows if e.equipment_type == equipment_type]
        rows.sort(key=lambda e: e.equipment_id)
        out = []
        for row in rows:
            entry = row.model_dump()
            due = _parse_date(row.calibration_due)
            entry["days_until_calibration_due"] = (due - today).days if due is not None and today is not None else None
            out.append(entry)
        return {"equipment": out, "total": len(out)}

    @tool
    def list_procedures(
        self,
        method: Optional[Literal["FLUORESCENT_PENETRANT", "EDDY_CURRENT", "MAGNETIC_PARTICLE"]] = None,
        subject_type: Optional[Literal["AIRCRAFT_STRUCTURE", "SERIALIZED_COMPONENT"]] = None,
    ) -> dict:
        """List the laboratory's written procedures and the acceptance wording they apply.

        The acceptance_limit_text of the procedure an examination cites becomes the tail of the
        exported finding_note.

        Args:
            method: Optional method filter: FLUORESCENT_PENETRANT, EDDY_CURRENT or MAGNETIC_PARTICLE.
            subject_type: Optional subject filter: AIRCRAFT_STRUCTURE or SERIALIZED_COMPONENT.

        Returns:
            procedures ordered by procedure_id with procedure_id, revision, method,
            subject_type, inspection_area, approved_data_reference and acceptance_limit_text,
            plus total.
        """
        if method is not None and method not in METHOD_VALUES:
            return _err("INVALID_FIELD", f"method filter must be one of {list(METHOD_VALUES)}.", "method")
        if subject_type is not None and subject_type not in SUBJECT_VALUES:
            return _err(
                "INVALID_FIELD",
                f"subject_type filter must be one of {list(SUBJECT_VALUES)}.",
                "subject_type",
            )
        rows = list(self.config.procedures.values())
        if method is not None:
            rows = [p for p in rows if p.method == method]
        if subject_type is not None:
            rows = [p for p in rows if p.subject_type == subject_type]
        rows.sort(key=lambda p: p.procedure_id)
        out = [
            {
                "procedure_id": row.procedure_id,
                "revision": row.revision,
                "method": row.method,
                "subject_type": row.subject_type,
                "inspection_area": row.inspection_area,
                "approved_data_reference": row.approved_data_reference,
                "acceptance_limit_text": row.acceptance_limit_text,
            }
            for row in rows
        ]
        return {"procedures": out, "total": len(out)}

    @tool
    def list_shared_references(self) -> dict:
        """List the two cluster identity rows this laboratory holds.

        Takes no parameters. The rows are stable display identifiers only: no order, report or
        release number is a reference row.

        Returns:
            references, each with reference_id and display_name: NDT-118 Air Capital NDT and
            CRS-145-2214 Stearman Aero.
        """
        rows = [self.config.shared_references[key] for key in sorted(self.config.shared_references)]
        return {
            "references": [
                {"reference_id": row.reference_id, "display_name": row.display_name} for row in rows
            ]
        }


TOOL_CLASS = AirCapitalNDT
