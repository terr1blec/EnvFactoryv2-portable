"""SupplyInspections - receiving-inspection lab desk of the SupplyChainTrace ecosystem."""

from __future__ import annotations

import re
from datetime import date, datetime
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

CLOCK_DEFAULT = "2026-07-20T14:00:00+00:00"

_ITEM_RE = re.compile(r"\A\d{4}-\d{4}-\d{2}\Z")
_LOT_RE = re.compile(r"\A[A-Z]{2}-\d{2}-\d{4}\Z")
_SITE_RE = re.compile(r"\AS-\d{5}\Z")
_DATE_RE = re.compile(r"\A\d{4}-\d{2}-\d{2}\Z")

_LIMITS = {
    "DIM-07": (12490, 12510),
    "DIM-02": (44320, 44580),
    "DIM-04": (3125, 3225),
}


# --------------------------------------------------------------------------- #
# State models
# --------------------------------------------------------------------------- #
class SiteReference(BaseModel):
    site_code: str = Field(description="S-NNNNN external site code or WIC-01 style receiving-site code.")
    site_name: str = Field(description="Legal name of the site.")
    city: str
    state: str
    site_role: Literal["supplier", "processor", "receiving_site"]


class InspectionRecord(BaseModel):
    inspection_id: str = Field(description="Public identifier RI-<year>-<4 digits>, server-assigned.")
    item_number: str
    revision: str
    lot_code: str
    supplier_site: str
    received_site: str
    received_on: str
    result_recorded_on: str
    quantity_declared: int = Field(ge=0)
    quantity_received: int = Field(ge=0)
    serials_declared: str
    serials_received: str
    gage_ids: List[str]
    overall_result: Literal["pass", "fail", "indeterminate"]
    disposition: Literal["accept", "quarantine"]
    dispositioned_on: str
    status: Literal["dispositioned"]
    reinspection_of: Optional[str]
    reason_code: Optional[
        Literal["transcription_error", "wrong_gage", "sample_not_representative", "wrong_lot_code"]
    ]
    reason_note: Optional[str]


class Characteristic(BaseModel):
    inspection_id: str
    dimension_code: str
    description: str
    unit: Literal["micrometre"] = "micrometre"
    nominal_um: int
    lower_limit_um: int
    upper_limit_um: int
    characteristic_class: Literal["critical", "major", "minor"]
    reading_count: int = Field(ge=0)


class DimensionReading(BaseModel):
    inspection_id: str
    dimension_code: str
    serial: int
    value_um: int = Field(ge=0)
    conformance: Literal["within", "below_lower_limit", "above_upper_limit"]
    gage_id: str


class ProcessCertification(BaseModel):
    inspection_id: str
    process_code: str
    process_name: str
    processor_site: str
    processor_name: str
    certificate_lot: str
    certificate_date: str
    certificate_status: Literal["current", "expired"]
    accreditation: Optional[str]


class SerialDisposition(BaseModel):
    inspection_id: str
    serial: Optional[int]
    status: Literal["accept", "quarantine", "superseded", "not_received"]
    reason_code: Optional[Literal["none", "dimension_nonconformance", "reinspected"]]
    reason_dimension: Optional[str]
    superseded_by: Optional[str]
    serial_from: Optional[int]
    serial_to: Optional[int]
    count: Optional[int]


class GageCalibrationRecord(BaseModel):
    gage_id: str
    description: str
    resolution_um: int = Field(gt=0)
    calibration_interval_months: int = Field(gt=0)
    last_calibrated_on: str
    next_due_on: str
    calibration_certificate: str
    calibration_provider: str


# --------------------------------------------------------------------------- #
# Helpers shared by fixtures and tools
# --------------------------------------------------------------------------- #
def _conformance(value_um: int, lower_um: int, upper_um: int) -> str:
    if value_um < lower_um:
        return "below_lower_limit"
    if value_um > upper_um:
        return "above_upper_limit"
    return "within"


def _in_ranges(serial: int, ranges: str) -> bool:
    for chunk in str(ranges).split(","):
        part = chunk.strip()
        if not part:
            continue
        if "-" in part:
            first, last = part.split("-", 1)
            if int(first) <= serial <= int(last):
                return True
        elif int(part) == serial:
            return True
    return False


def _compact_ranges(serials: List[int]) -> str:
    nums = sorted(set(serials))
    if not nums:
        return ""
    parts: List[str] = []
    start = prev = nums[0]
    for value in nums[1:]:
        if value == prev + 1:
            prev = value
            continue
        parts.append(f"{start}-{prev}" if start != prev else str(start))
        start = prev = value
    parts.append(f"{start}-{prev}" if start != prev else str(start))
    return ",".join(parts)


class _Refusal(Exception):
    def __init__(self, code: str, field: str, message: str):
        super().__init__(message)
        self.code = code
        self.field = field
        self.message = message

    def envelope(self) -> dict:
        return {
            "success": False,
            "error": {"code": self.code, "message": self.message, "field": self.field},
        }


_GENERIC_SEARCH = "Query rejected: no result is returned for this request."
_GENERIC_INSPECTION = "No inspection record matches this request."
_GENERIC_READING = "No dimension reading matches this request."
_GENERIC_GAGE = "No gage calibration record matches this request."
_GENERIC_REINSPECT = (
    "Re-inspection request rejected: the prior record, serial scope or gage is not valid for this correction."
)


# --------------------------------------------------------------------------- #
# Opening fixtures
# --------------------------------------------------------------------------- #
_SITE_FIXTURES = [
    {"site_code": "S-10392", "site_name": "Meridian Castings LLC", "city": "Wichita", "state": "KS", "site_role": "supplier"},
    {"site_code": "S-30418", "site_name": "Apex Heat Treat", "city": "Tulsa", "state": "OK", "site_role": "processor"},
    {"site_code": "S-20771", "site_name": "Calder Precision", "city": "Newton", "state": "KS", "site_role": "supplier"},
    {"site_code": "S-11902", "site_name": "Meridian Castings Ltd.", "city": "Springfield", "state": "MO", "site_role": "supplier"},
    {"site_code": "S-45011", "site_name": "Northline Plating", "city": "Wichita", "state": "KS", "site_role": "processor"},
    {"site_code": "WIC-01", "site_name": "Kestrel Aerostructures Wichita receiving inspection", "city": "Wichita", "state": "KS", "site_role": "receiving_site"},
]

_INSPECTION_FIXTURES = [
    {
        "inspection_id": "RI-2026-0781", "item_number": "2204-4412-03", "revision": "C",
        "lot_code": "MC-24-0618", "supplier_site": "S-10392", "received_site": "WIC-01",
        "received_on": "2026-07-14", "result_recorded_on": "2026-07-15",
        "quantity_declared": 38, "quantity_received": 16,
        "serials_declared": "1042-1079", "serials_received": "1042-1057",
        "gage_ids": ["GAGE-MIC-0117"], "overall_result": "fail", "disposition": "quarantine",
        "dispositioned_on": "2026-07-15", "status": "dispositioned",
        "reinspection_of": None, "reason_code": None, "reason_note": None,
    },
    {
        "inspection_id": "RI-2026-0802", "item_number": "2204-4412-03", "revision": "C",
        "lot_code": "CP-25-0314", "supplier_site": "S-20771", "received_site": "WIC-01",
        "received_on": "2026-07-08", "result_recorded_on": "2026-07-09",
        "quantity_declared": 16, "quantity_received": 16,
        "serials_declared": "2001-2016", "serials_received": "2001-2016",
        "gage_ids": ["GAGE-MIC-0129"], "overall_result": "pass", "disposition": "accept",
        "dispositioned_on": "2026-07-09", "status": "dispositioned",
        "reinspection_of": None, "reason_code": None, "reason_note": None,
    },
    {
        "inspection_id": "RI-2025-0644", "item_number": "2204-4412-01", "revision": "B",
        "lot_code": "MC-24-0577", "supplier_site": "S-10392", "received_site": "WIC-01",
        "received_on": "2025-09-08", "result_recorded_on": "2025-09-10",
        "quantity_declared": 16, "quantity_received": 16,
        "serials_declared": "0602-0617", "serials_received": "0602-0617",
        "gage_ids": ["GAGE-MIC-0042"], "overall_result": "pass", "disposition": "accept",
        "dispositioned_on": "2025-09-12", "status": "dispositioned",
        "reinspection_of": None, "reason_code": None, "reason_note": None,
    },
    {
        "inspection_id": "RI-2026-0789", "item_number": "1140-2201-01", "revision": "B",
        "lot_code": "MC-25-0311", "supplier_site": "S-11902", "received_site": "WIC-01",
        "received_on": "2026-07-15", "result_recorded_on": "2026-07-16",
        "quantity_declared": 12, "quantity_received": 12,
        "serials_declared": "5001-5012", "serials_received": "5001-5012",
        "gage_ids": ["GAGE-CALV-0301"], "overall_result": "pass", "disposition": "accept",
        "dispositioned_on": "2026-07-16", "status": "dispositioned",
        "reinspection_of": None, "reason_code": None, "reason_note": None,
    },
]

_CHARACTERISTIC_FIXTURES = [
    ("RI-2026-0781", "DIM-07", "pin shank diameter", 12500, 12490, 12510, "critical", 16),
    ("RI-2026-0781", "DIM-02", "overall pin length", 44450, 44320, 44580, "major", 16),
    ("RI-2026-0802", "DIM-07", "pin shank diameter", 12500, 12490, 12510, "critical", 16),
    ("RI-2025-0644", "DIM-07", "pin shank diameter (legacy record)", 12500, 12490, 12510, "critical", 16),
    ("RI-2026-0789", "DIM-04", "flange thickness", 3175, 3125, 3225, "major", 12),
]

_READING_FIXTURES = [
    ("RI-2026-0781", "DIM-07", 1042, "GAGE-MIC-0117",
     [12485, 12483, 12481, 12484, 12480, 12482, 12479, 12485, 12482, 12483, 12481, 12484, 12480, 12482, 12479, 12483]),
    ("RI-2026-0781", "DIM-02", 1042, "GAGE-MIC-0117",
     [44482, 44471, 44490, 44496, 44464, 44488, 44475, 44493, 44470, 44486, 44479, 44495, 44468, 44484, 44492, 44477]),
    ("RI-2026-0802", "DIM-07", 2001, "GAGE-MIC-0129",
     [12498, 12502, 12496, 12505, 12499, 12501, 12504, 12497, 12500, 12503, 12498, 12506, 12499, 12502, 12500, 12497]),
    ("RI-2025-0644", "DIM-07", 602, "GAGE-MIC-0042",
     [12499, 12501, 12497, 12503, 12500, 12502, 12498, 12504, 12499, 12501, 12500, 12503, 12497, 12502, 12498, 12501]),
    ("RI-2026-0789", "DIM-04", 5001, "GAGE-CALV-0301",
     [3170, 3178, 3166, 3182, 3174, 3180, 3168, 3176, 3172, 3184, 3170, 3178]),
]

_CERTIFICATION_FIXTURES = [
    ("RI-2026-0781", "HT", "heat treat", "S-30418", "Apex Heat Treat", "HT-26-0417", "2026-07-10", "current", "Nadcap HT"),
    ("RI-2026-0802", "HT", "heat treat", "S-20771", "Calder Precision", "CP-HT-26-0218", "2026-07-02", "current", None),
    ("RI-2025-0644", "HT", "heat treat", "S-10392", "Meridian Castings LLC", "MC-HT-25-0112", "2025-09-04", "current", None),
]

_GAGE_FIXTURES = [
    {"gage_id": "GAGE-MIC-0117", "description": "outside micrometer 0-25 mm", "resolution_um": 1,
     "calibration_interval_months": 12, "last_calibrated_on": "2026-02-11", "next_due_on": "2027-02-11",
     "calibration_certificate": "CAL-26-0033", "calibration_provider": "TraceLab Calibration"},
    {"gage_id": "GAGE-MIC-0129", "description": "outside micrometer 0-25 mm", "resolution_um": 1,
     "calibration_interval_months": 12, "last_calibrated_on": "2026-05-04", "next_due_on": "2027-05-04",
     "calibration_certificate": "CAL-26-0107", "calibration_provider": "TraceLab Calibration"},
    {"gage_id": "GAGE-MIC-0042", "description": "outside micrometer 0-25 mm", "resolution_um": 1,
     "calibration_interval_months": 12, "last_calibrated_on": "2025-06-30", "next_due_on": "2026-06-30",
     "calibration_certificate": "CAL-25-0118", "calibration_provider": "TraceLab Calibration"},
    {"gage_id": "GAGE-CALV-0301", "description": "digital caliper 0-150 mm", "resolution_um": 10,
     "calibration_interval_months": 12, "last_calibrated_on": "2026-04-22", "next_due_on": "2027-04-22",
     "calibration_certificate": "CAL-26-0091", "calibration_provider": "TraceLab Calibration"},
]


def _seed_sites() -> Dict[str, SiteReference]:
    return {row["site_code"]: SiteReference(**row) for row in _SITE_FIXTURES}


def _seed_gages() -> Dict[str, GageCalibrationRecord]:
    return {row["gage_id"]: GageCalibrationRecord(**row) for row in _GAGE_FIXTURES}


def _seed_inspections() -> Dict[str, InspectionRecord]:
    return {row["inspection_id"]: InspectionRecord(**row) for row in _INSPECTION_FIXTURES}


def _seed_characteristics() -> Dict[str, Characteristic]:
    out: Dict[str, Characteristic] = {}
    for (iid, dim, desc, nominal, lsl, usl, cls, count) in _CHARACTERISTIC_FIXTURES:
        out[f"{iid}|{dim}"] = Characteristic(
            inspection_id=iid, dimension_code=dim, description=desc, unit="micrometre",
            nominal_um=nominal, lower_limit_um=lsl, upper_limit_um=usl,
            characteristic_class=cls, reading_count=count,
        )
    return out


def _seed_readings() -> Dict[str, DimensionReading]:
    out: Dict[str, DimensionReading] = {}
    for (iid, dim, first, gage, values) in _READING_FIXTURES:
        lsl, usl = _LIMITS[dim]
        for offset, value in enumerate(values):
            serial = first + offset
            out[f"{iid}|{dim}|{serial}"] = DimensionReading(
                inspection_id=iid, dimension_code=dim, serial=serial, value_um=value,
                conformance=_conformance(value, lsl, usl), gage_id=gage,
            )
    return out


def _seed_certifications() -> Dict[str, ProcessCertification]:
    out: Dict[str, ProcessCertification] = {}
    for row in _CERTIFICATION_FIXTURES:
        iid, code, name, site, sname, cert_lot, cert_date, status, accred = row
        out[f"{iid}|{code}|{cert_lot}"] = ProcessCertification(
            inspection_id=iid, process_code=code, process_name=name, processor_site=site,
            processor_name=sname, certificate_lot=cert_lot, certificate_date=cert_date,
            certificate_status=status, accreditation=accred,
        )
    return out


def _seed_serial_dispositions() -> Dict[str, SerialDisposition]:
    out: Dict[str, SerialDisposition] = {}
    spec = [
        ("RI-2026-0781", 1042, 1057, "quarantine", "dimension_nonconformance", "DIM-07"),
        ("RI-2026-0802", 2001, 2016, "accept", "none", None),
        ("RI-2025-0644", 602, 617, "accept", "none", None),
        ("RI-2026-0789", 5001, 5012, "accept", "none", None),
    ]
    for iid, first, last, status, reason, dim in spec:
        for serial in range(first, last + 1):
            out[f"{iid}|{serial}"] = SerialDisposition(
                inspection_id=iid, serial=serial, status=status, reason_code=reason,
                reason_dimension=dim, superseded_by=None,
                serial_from=None, serial_to=None, count=None,
            )
    out["RI-2026-0781|1058-1079"] = SerialDisposition(
        inspection_id="RI-2026-0781", serial=None, status="not_received", reason_code=None,
        reason_dimension=None, superseded_by=None, serial_from=1058, serial_to=1079, count=22,
    )
    return out


# --------------------------------------------------------------------------- #
# Main state model
# --------------------------------------------------------------------------- #
class MainModel(BaseModel):
    current_time: str = Field(default=CLOCK_DEFAULT, description="Desk clock, ISO-8601 instant.")
    inspection_seq: int = Field(default=860, description="Last issued inspection identifier number.")
    inspections: Dict[str, InspectionRecord] = Field(default_factory=_seed_inspections)
    characteristics: Dict[str, Characteristic] = Field(default_factory=_seed_characteristics)
    readings: Dict[str, DimensionReading] = Field(default_factory=_seed_readings)
    certifications: Dict[str, ProcessCertification] = Field(default_factory=_seed_certifications)
    serial_dispositions: Dict[str, SerialDisposition] = Field(default_factory=_seed_serial_dispositions)
    gages: Dict[str, GageCalibrationRecord] = Field(default_factory=_seed_gages)
    sites: Dict[str, SiteReference] = Field(default_factory=_seed_sites)


DATABASE_SCHEMA = [
    SiteReference,
    Characteristic,
    DimensionReading,
    ProcessCertification,
    SerialDisposition,
    GageCalibrationRecord,
    InspectionRecord,
    MainModel,
]


AUTHORING_POLICY = {
    "seed": [
        "/inspections",
        "/characteristics",
        "/readings",
        "/certifications",
        "/serial_dispositions",
        "/gages",
        "/sites",
    ],
    "advance": [],
    "protected": [
        "/current_time",
        "/inspections/*/inspection_id",
        "/characteristics/*/inspection_id",
        "/readings/*/inspection_id",
        "/readings/*/dimension_code",
        "/readings/*/serial",
        "/readings/*/value_um",
        "/readings/*/conformance",
        "/readings/*/gage_id",
        "/certifications/*/inspection_id",
        "/serial_dispositions/*/inspection_id",
        "/gages/*/gage_id",
        "/sites/*/site_code",
    ],
    "collections": {
        "/inspections": {
            "key": "inspection_id",
            "counter": "/inspection_seq",
            "counter_prefix": "RI-2026-",
            "counter_offset": 1,
        }
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance edits of the inspection lab state."""
    insp = after.get("inspections", {})
    chars = after.get("characteristics", {})
    reads = after.get("readings", {})
    certs = after.get("certifications", {})
    sds = after.get("serial_dispositions", {})
    sites = after.get("sites", {})
    gages = after.get("gages", {})
    prev_insp = before.get("inspections", {})
    prev_reads = before.get("readings", {})

    for key, ch in chars.items():
        if ch["inspection_id"] not in insp:
            raise ValueError(
                f"characteristic /characteristics/{key}: inspection_id {ch['inspection_id']} "
                f"is not in /inspections; accepted values are the existing inspection identifiers"
            )
    for key, rd in reads.items():
        ckey = f"{rd['inspection_id']}|{rd['dimension_code']}"
        if ckey not in chars:
            raise ValueError(
                f"reading /readings/{key}: no characteristic {rd['dimension_code']} recorded on "
                f"inspection {rd['inspection_id']}; add the characteristic row first"
            )
        ch = chars[ckey]
        expect = _conformance(rd["value_um"], ch["lower_limit_um"], ch["upper_limit_um"])
        if rd["conformance"] != expect:
            raise ValueError(
                f"reading /readings/{key}/conformance: value_um {rd['value_um']} against limits "
                f"{ch['lower_limit_um']}..{ch['upper_limit_um']} must be {expect}"
            )
        if not _in_ranges(rd["serial"], insp[rd["inspection_id"]]["serials_received"]):
            raise ValueError(
                f"reading /readings/{key}/serial: {rd['serial']} is outside serials_received "
                f"{insp[rd['inspection_id']]['serials_received']}"
            )
        if rd["gage_id"] not in gages:
            raise ValueError(
                f"reading /readings/{key}/gage_id: {rd['gage_id']} is not a /gages record"
            )
    for key, cert in certs.items():
        if cert["inspection_id"] not in insp:
            raise ValueError(
                f"certification /certifications/{key}: inspection_id {cert['inspection_id']} is not in /inspections"
            )
        if cert["processor_site"] not in sites:
            raise ValueError(
                f"certification /certifications/{key}/processor_site: {cert['processor_site']} is not a /sites record"
            )
    for key, row in sds.items():
        rec = insp.get(row["inspection_id"])
        if rec is None:
            raise ValueError(
                f"serial disposition /serial_dispositions/{key}: inspection_id "
                f"{row['inspection_id']} is not in /inspections"
            )
        if row["status"] == "not_received":
            if row["serial"] is not None:
                raise ValueError(
                    f"serial disposition /serial_dispositions/{key}/serial: a not_received range row "
                    f"must leave serial null"
                )
        else:
            if row["serial"] is None:
                raise ValueError(
                    f"serial disposition /serial_dispositions/{key}/serial: a received-serial row "
                    f"needs the serial integer"
                )
            if not _in_ranges(row["serial"], rec["serials_received"]):
                raise ValueError(
                    f"serial disposition /serial_dispositions/{key}/serial: {row['serial']} is outside "
                    f"serials_received {rec['serials_received']}"
                )
            if row["superseded_by"] is not None and row["superseded_by"] not in insp:
                raise ValueError(
                    f"serial disposition /serial_dispositions/{key}/superseded_by: "
                    f"{row['superseded_by']} is not an /inspections record"
                )

    for iid, rec in insp.items():
        if rec["supplier_site"] not in sites:
            raise ValueError(
                f"inspection /inspections/{iid}/supplier_site: {rec['supplier_site']} is not a /sites record"
            )
        if rec["received_site"] not in sites:
            raise ValueError(
                f"inspection /inspections/{iid}/received_site: {rec['received_site']} is not a /sites record"
            )
        for gage in rec["gage_ids"]:
            if gage not in gages:
                raise ValueError(
                    f"inspection /inspections/{iid}/gage_ids: {gage} is not a /gages record"
                )
        own_chars = [c for c in chars.values() if c["inspection_id"] == iid]
        own_reads = [r for r in reads.values() if r["inspection_id"] == iid]
        for ch in own_chars:
            count = sum(1 for r in own_reads if r["dimension_code"] == ch["dimension_code"])
            if ch["reading_count"] != count:
                raise ValueError(
                    f"characteristic /characteristics/{iid}|{ch['dimension_code']}/reading_count: "
                    f"{ch['reading_count']} does not match {count} stored readings"
                )
        received_rows = [
            r for r in sds.values() if r["inspection_id"] == iid and r["status"] != "not_received"
        ]
        if len(received_rows) != rec["quantity_received"]:
            raise ValueError(
                f"inspection /inspections/{iid}/quantity_received: {rec['quantity_received']} but "
                f"{len(received_rows)} received-serial disposition rows are stored"
            )
        if not own_chars:
            expected = "indeterminate"
        else:
            expected = "fail" if any(r["conformance"] != "within" for r in own_reads) else "pass"
        if rec["overall_result"] != expected:
            raise ValueError(
                f"inspection /inspections/{iid}/overall_result: {rec['overall_result']} but the stored "
                f"readings give {expected}"
            )
        if expected == "fail" and rec["disposition"] != "quarantine":
            raise ValueError(
                f"inspection /inspections/{iid}/disposition: a failing record must keep quarantine"
            )
        if expected == "pass" and rec["disposition"] != "accept":
            raise ValueError(
                f"inspection /inspections/{iid}/disposition: a conforming record must keep accept"
            )

    immutable = (
        "inspection_id", "item_number", "revision", "lot_code", "supplier_site", "received_site",
        "received_on", "result_recorded_on", "quantity_declared", "serials_declared",
        "serials_received", "dispositioned_on", "reinspection_of",
    )
    for iid, prev in prev_insp.items():
        cur = insp.get(iid)
        if cur is None:
            raise ValueError(
                f"inspection /inspections/{iid}: a committed inspection record cannot be removed or renamed"
            )
        for name in immutable:
            if cur.get(name) != prev.get(name):
                raise ValueError(
                    f"inspection /inspections/{iid}/{name}: committed value {prev.get(name)!r} is immutable, "
                    f"got {cur.get(name)!r}"
                )
    for key, prev in prev_reads.items():
        cur = reads.get(key)
        if cur is None:
            raise ValueError(f"reading /readings/{key}: committed measurement evidence cannot be removed")
        for name in ("inspection_id", "dimension_code", "serial", "value_um", "conformance", "gage_id"):
            if cur.get(name) != prev.get(name):
                raise ValueError(
                    f"reading /readings/{key}/{name}: committed value {prev.get(name)!r} is immutable, "
                    f"got {cur.get(name)!r}"
                )


# --------------------------------------------------------------------------- #
# Environment
# --------------------------------------------------------------------------- #
class SupplyInspections:
    """Receiving-inspection lab desk at Kestrel Aerostructures, Wichita."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # ----------------------------- helpers ----------------------------- #
    def _clock(self) -> datetime:
        return datetime.fromisoformat(self.config.current_time)

    def _clock_date(self) -> date:
        return self._clock().date()

    def _install(self, candidate: MainModel) -> None:
        self.config = candidate

    def _known_receiving_site(self, value: str) -> None:
        site = self.config.sites.get(value)
        if site is None or site.site_role != "receiving_site":
            raise _Refusal("invalid_request", "received_site", _GENERIC_SEARCH)

    def _selector(self, value, field: str, pattern: re.Pattern) -> str:
        if not isinstance(value, str) or not value or value.strip() != value:
            raise _Refusal("invalid_request", field, _GENERIC_SEARCH)
        if "*" in value or "?" in value:
            raise _Refusal("invalid_request", field, _GENERIC_SEARCH)
        if not pattern.match(value):
            raise _Refusal("invalid_request", field, _GENERIC_SEARCH)
        return value

    def _record(self, inspection_id) -> InspectionRecord:
        if not isinstance(inspection_id, str):
            raise _Refusal("invalid_request", "inspection_id", _GENERIC_INSPECTION)
        record = self.config.inspections.get(inspection_id)
        if record is None:
            raise _Refusal("not_found", "inspection_id", _GENERIC_INSPECTION)
        return record

    def _characteristics_of(self, inspection_id: str) -> List[Characteristic]:
        return sorted(
            (c for c in self.config.characteristics.values() if c.inspection_id == inspection_id),
            key=lambda c: c.dimension_code,
        )

    def _header(self, record: InspectionRecord) -> dict:
        return {
            "inspection_id": record.inspection_id,
            "item_number": record.item_number,
            "revision": record.revision,
            "lot_code": record.lot_code,
            "supplier_site": record.supplier_site,
            "received_site": record.received_site,
            "received_on": record.received_on,
            "result_recorded_on": record.result_recorded_on,
            "quantity_declared": record.quantity_declared,
            "quantity_received": record.quantity_received,
            "serials_declared": record.serials_declared,
            "serials_received": record.serials_received,
            "gage_ids": list(record.gage_ids),
            "overall_result": record.overall_result,
            "disposition": record.disposition,
            "dispositioned_on": record.dispositioned_on,
            "status": record.status,
            "reinspection_of": record.reinspection_of,
            "reason_code": record.reason_code,
            "reason_note": record.reason_note,
        }

    def _summary(self, record: InspectionRecord) -> dict:
        return {
            "inspection_id": record.inspection_id,
            "item_number": record.item_number,
            "revision": record.revision,
            "lot_code": record.lot_code,
            "supplier_site": record.supplier_site,
            "received_site": record.received_site,
            "received_on": record.received_on,
            "quantity_declared": record.quantity_declared,
            "quantity_received": record.quantity_received,
            "serials_declared": record.serials_declared,
            "serials_received": record.serials_received,
            "overall_result": record.overall_result,
            "disposition": record.disposition,
            "status": record.status,
        }

    def _characteristic_json(self, ch: Characteristic) -> dict:
        return {
            "dimension_code": ch.dimension_code,
            "description": ch.description,
            "unit": ch.unit,
            "nominal_um": ch.nominal_um,
            "lower_limit_um": ch.lower_limit_um,
            "upper_limit_um": ch.upper_limit_um,
            "characteristic_class": ch.characteristic_class,
            "reading_count": ch.reading_count,
        }

    def _iso_date(self, value, field: str, generic: str) -> date:
        if not isinstance(value, str) or not _DATE_RE.match(value):
            raise _Refusal("invalid_request", field, generic)
        try:
            parsed = date.fromisoformat(value)
        except ValueError:
            raise _Refusal("invalid_request", field, generic)
        if parsed.isoformat() != value:
            raise _Refusal("invalid_request", field, generic)
        return parsed

    # ----------------------------- tools ----------------------------- #

    @tool
    def search_inspections(
        self,
        received_site: str,
        received_from: str,
        received_to: str,
        item_number: Optional[str] = None,
        lot_code: Optional[str] = None,
        supplier_site: Optional[str] = None,
    ) -> dict:
        """Find receiving-inspection records for one receiving site inside a short receipt-date window.

        Exact part, lot or supplier-site selectors narrow the window and are ANDed; at least one is
        required. Malformed, blank, wildcard, partial, unknown-site, inverted, over-14-day or
        future-window requests are refused by one generic error that discloses no count and no near
        key, while a well-formed query that matches nothing returns an empty list.

        Args:
            received_site: Receiving site that booked the lot, a known receiving-site code (for
                example WIC-01).
            received_from: Inclusive start of the receipt-date window, ISO date YYYY-MM-DD.
            received_to: Inclusive end of the window, ISO date YYYY-MM-DD, at most 14 days after
                received_from and never after today.
            item_number: Exact full part number, NNNN-NNNN-NN; no partial or wildcard form.
            lot_code: Exact supplier lot code, XX-NN-NNNN; the two-digit middle group is a supplier
                cell code, not a calendar year.
            supplier_site: Exact S-NNNNN code of the manufacturer that supplied the lot.

        Returns:
            {"success": true, "count": int, "inspections": [...]} of header summaries ordered by
            receipt date then identifier; readings, certifications and serial rows are excluded.
        """
        try:
            if not isinstance(received_site, str) or not received_site:
                raise _Refusal("invalid_request", "received_site", _GENERIC_SEARCH)
            self._known_receiving_site(received_site)
            start = self._iso_date(received_from, "received_from", _GENERIC_SEARCH)
            end = self._iso_date(received_to, "received_to", _GENERIC_SEARCH)
            if end < start or (end - start).days > 14 or end > self._clock_date():
                raise _Refusal("invalid_request", "received_to", _GENERIC_SEARCH)
            selectors: Dict[str, str] = {}
            if item_number is not None:
                selectors["item_number"] = self._selector(item_number, "item_number", _ITEM_RE)
            if lot_code is not None:
                selectors["lot_code"] = self._selector(lot_code, "lot_code", _LOT_RE)
            if supplier_site is not None:
                selectors["supplier_site"] = self._selector(supplier_site, "supplier_site", _SITE_RE)
            if not selectors:
                raise _Refusal("invalid_request", "item_number", _GENERIC_SEARCH)

            matched = []
            for record in self.config.inspections.values():
                if record.received_site != received_site:
                    continue
                if not (start.isoformat() <= record.received_on <= end.isoformat()):
                    continue
                if any(getattr(record, name) != want for name, want in selectors.items()):
                    continue
                matched.append(record)
            matched.sort(key=lambda r: (r.received_on, r.inspection_id))
            return {
                "success": True,
                "count": len(matched),
                "inspections": [self._summary(record) for record in matched],
            }
        except _Refusal as refusal:
            return refusal.envelope()

    @tool
    def get_inspection(self, inspection_id: str) -> dict:
        """Read one lot inspection record in full by its exact identifier.

        Returns the recorded lot identity (part number, revision letter, supplier site, receiving
        date), serial coverage, the gages used, the characteristic list with micrometre limits,
        overall result, lab disposition, status and any reinspection link. The part number,
        revision and supplier site are read exactly as stored for use as exact downstream keys.

        Args:
            inspection_id: Exact inspection identifier in RI-YYYY-NNNN form, as returned by
                search_inspections.

        Returns:
            {"success": true, ...header..., "characteristics": [...]} for the one record, or a
            generic not-found error; there is no listing or recent-records behaviour.
        """
        try:
            record = self._record(inspection_id)
        except _Refusal as refusal:
            return refusal.envelope()
        payload = {"success": True}
        payload.update(self._header(record))
        payload["characteristics"] = [
            self._characteristic_json(ch) for ch in self._characteristics_of(record.inspection_id)
        ]
        return payload

    @tool
    def get_dimension_readings(self, inspection_id: str, dimension_code: str) -> dict:
        """Read the per-serial measurements of one characteristic on one inspection record.

        Every value and limit is a whole micrometre integer; no millimetre field exists and no unit
        conversion is performed here. Conformance is the evaluation stored at record time.

        Args:
            inspection_id: Exact inspection identifier in RI-YYYY-NNNN form.
            dimension_code: Exact dimension code recorded on that record, for example DIM-07; the
                codes available on a record appear in the characteristics array of
                get_inspection.

        Returns:
            {"success": true, dimension definition in micrometres, min_value_um, max_value_um,
            readings_out_of_limits, reading_count, gage_ids, "readings": [one row per serial]}, or a
            generic error that lists no other dimension codes.
        """
        try:
            record = self._record(inspection_id)
            if not isinstance(dimension_code, str) or not dimension_code:
                raise _Refusal("invalid_request", "dimension_code", _GENERIC_READING)
            characteristic = self.config.characteristics.get(
                f"{record.inspection_id}|{dimension_code}"
            )
            if characteristic is None:
                raise _Refusal("not_found", "dimension_code", _GENERIC_READING)
        except _Refusal as refusal:
            return refusal.envelope()

        rows = sorted(
            (
                r
                for r in self.config.readings.values()
                if r.inspection_id == record.inspection_id and r.dimension_code == dimension_code
            ),
            key=lambda r: r.serial,
        )
        values = [r.value_um for r in rows]
        return {
            "success": True,
            "inspection_id": record.inspection_id,
            "dimension_code": characteristic.dimension_code,
            "description": characteristic.description,
            "unit": characteristic.unit,
            "nominal_um": characteristic.nominal_um,
            "lower_limit_um": characteristic.lower_limit_um,
            "upper_limit_um": characteristic.upper_limit_um,
            "characteristic_class": characteristic.characteristic_class,
            "gage_ids": sorted({r.gage_id for r in rows}),
            "reading_count": characteristic.reading_count,
            "min_value_um": min(values) if values else None,
            "max_value_um": max(values) if values else None,
            "readings_out_of_limits": sum(1 for r in rows if r.conformance != "within"),
            "readings": [
                {
                    "serial": r.serial,
                    "value_um": r.value_um,
                    "conformance": r.conformance,
                    "gage_id": r.gage_id,
                }
                for r in rows
            ],
        }

    def _gage_status(self, gage: GageCalibrationRecord, on: date) -> str:
        if gage.last_calibrated_on <= on.isoformat() <= gage.next_due_on:
            return "in_calibration"
        return "expired"

    @tool
    def get_process_certifications(self, inspection_id: str) -> dict:
        """Read the special-process certificates attached to one lot inspection record.

        Names the outside processor site and certificate lot that also contributed to the lot; each
        processor_site is an exact S-NNNNN string to carry verbatim to the mailbox desk together
        with a bounded date window. This desk never decides which sites are affected and returns no
        site list across records.

        Args:
            inspection_id: Exact inspection identifier in RI-YYYY-NNNN form.

        Returns:
            {"success": true, "count": int, "certifications": [{process_code, process_name,
            processor_site, processor_name, certificate_lot, certificate_date,
            certificate_status, accreditation}]}; a record without a special process returns
            count 0.
        """
        try:
            record = self._record(inspection_id)
        except _Refusal as refusal:
            return refusal.envelope()
        rows = sorted(
            (c for c in self.config.certifications.values() if c.inspection_id == record.inspection_id),
            key=lambda c: (c.process_code, c.certificate_lot),
        )
        return {
            "success": True,
            "inspection_id": record.inspection_id,
            "count": len(rows),
            "certifications": [
                {
                    "process_code": c.process_code,
                    "process_name": c.process_name,
                    "processor_site": c.processor_site,
                    "processor_name": c.processor_name,
                    "certificate_lot": c.certificate_lot,
                    "certificate_date": c.certificate_date,
                    "certificate_status": c.certificate_status,
                    "accreditation": c.accreditation,
                }
                for c in rows
            ],
        }

    @tool
    def get_serial_disposition(self, inspection_id: str) -> dict:
        """Read the serial-level outcome of one lot inspection.

        Shows which received serials are quarantined or accepted and for which dimension, and which
        declared serials never shipped. The received rows are the only scope a producer's written
        acknowledgment can match; a not_received range never changes.

        Args:
            inspection_id: Exact inspection identifier in RI-YYYY-NNNN form.

        Returns:
            {"success": true, "received_count": int, "not_received_count": int, "serial_rows":
            [{serial, status, reason_code, reason_dimension, superseded_by}],
            "not_received_ranges": [{serial_from, serial_to, count, status}]}.
        """
        try:
            record = self._record(inspection_id)
        except _Refusal as refusal:
            return refusal.envelope()
        rows = sorted(
            (
                r
                for r in self.config.serial_dispositions.values()
                if r.inspection_id == record.inspection_id and r.status != "not_received"
            ),
            key=lambda r: r.serial if r.serial is not None else 0,
        )
        ranges = sorted(
            (
                r
                for r in self.config.serial_dispositions.values()
                if r.inspection_id == record.inspection_id and r.status == "not_received"
            ),
            key=lambda r: r.serial_from if r.serial_from is not None else 0,
        )
        return {
            "success": True,
            "inspection_id": record.inspection_id,
            "received_count": len(rows),
            "not_received_count": sum(r.count or 0 for r in ranges),
            "serial_rows": [
                {
                    "serial": r.serial,
                    "status": r.status,
                    "reason_code": r.reason_code,
                    "reason_dimension": r.reason_dimension,
                    "superseded_by": r.superseded_by,
                }
                for r in rows
            ],
            "not_received_ranges": [
                {
                    "serial_from": r.serial_from,
                    "serial_to": r.serial_to,
                    "count": r.count,
                    "status": r.status,
                }
                for r in ranges
            ],
        }

    @tool
    def get_gage_calibration(self, gage_id: str, as_of_date: Optional[str] = None) -> dict:
        """Read one measuring device's calibration record and its status on a chosen date.

        Proves whether the readings on a lot were taken with a device that was in calibration then.
        status_as_of is computed for the response only and never stored; a future next_due_on is a
        normal attribute, not an expiry in itself.

        Args:
            gage_id: Exact device identifier in GAGE-<TYPE>-NNNN form, taken from an inspection
                record's gage_ids or from a reading row.
            as_of_date: ISO date YYYY-MM-DD the status is evaluated at, normally the lot's
                inspection date; defaults to the desk clock date and may not be later than it.

        Returns:
            {"success": true, gage_id, description, resolution_um, calibration_interval_months,
            last_calibrated_on, next_due_on, calibration_certificate, calibration_provider,
            as_of_date, status_as_of}.
        """
        try:
            if not isinstance(gage_id, str) or not gage_id:
                raise _Refusal("invalid_request", "gage_id", _GENERIC_GAGE)
            gage = self.config.gages.get(gage_id)
            if gage is None:
                raise _Refusal("not_found", "gage_id", _GENERIC_GAGE)
            if as_of_date is None:
                evaluated = self._clock_date()
            else:
                evaluated = self._iso_date(as_of_date, "as_of_date", _GENERIC_GAGE)
                if evaluated > self._clock_date():
                    raise _Refusal("invalid_request", "as_of_date", _GENERIC_GAGE)
        except _Refusal as refusal:
            return refusal.envelope()
        return {
            "success": True,
            "gage_id": gage.gage_id,
            "description": gage.description,
            "resolution_um": gage.resolution_um,
            "calibration_interval_months": gage.calibration_interval_months,
            "last_calibrated_on": gage.last_calibrated_on,
            "next_due_on": gage.next_due_on,
            "calibration_certificate": gage.calibration_certificate,
            "calibration_provider": gage.calibration_provider,
            "as_of_date": evaluated.isoformat(),
            "status_as_of": self._gage_status(gage, evaluated),
        }

    @tool
    def create_reinspection(
        self,
        prior_inspection_id: str,
        dimension_code: str,
        serials: List[int],
        readings_um: List[int],
        gage_id: str,
        reason_code: Literal[
            "transcription_error", "wrong_gage", "sample_not_representative", "wrong_lot_code"
        ],
        reason_note: str,
    ) -> dict:
        """File a corrected inspection record for named serials of a dispositioned lot record.

        This desk never edits stored measurements: it re-measures named received serials with an
        in-calibration gage and files a new record linked to the prior one, so the original evidence
        stays readable and the re-measured serials on the prior record become superseded. Serials
        declared but never received, a serial already re-measured, a mismatched array length, a
        fractional or out-of-range reading, an expired gage and a too-short note are all refused
        with no state change.

        Args:
            prior_inspection_id: Exact identifier of the dispositioned record whose readings are
                wrong, in RI-YYYY-NNNN form.
            dimension_code: Exact dimension code being re-measured; it must already be recorded on
                the prior record.
            serials: Integer serial numbers to re-measure, 1 to 20 unique entries, each inside the
                prior record's received serial range.
            readings_um: Whole-micrometre integer readings, one per entry of serials in the same
                order, each from 1 to 99999; no fractional or millimetre value is accepted.
            gage_id: Exact GAGE-<TYPE>-NNNN identifier of the device used; it must be in calibration
                on the desk clock date according to get_gage_calibration.
            reason_code: Cause of the correction: transcription_error, wrong_gage,
                sample_not_representative or wrong_lot_code.
            reason_note: Free-text explanation of the correction, 5 to 500 characters, retained on
                the new record and returned by get_inspection.

        Returns:
            {"success": true, new inspection header with reinspection_of, reason_code, reason_note,
            "characteristics": [...], "superseded_serials": [ints]}; read the new record back with
            get_inspection and get_serial_disposition, and the prior record keeps its readings.
        """
        try:
            if not isinstance(prior_inspection_id, str) or not prior_inspection_id:
                raise _Refusal("invalid_request", "prior_inspection_id", _GENERIC_REINSPECT)
            prior = self.config.inspections.get(prior_inspection_id)
            if prior is None or prior.status != "dispositioned":
                raise _Refusal("not_found", "prior_inspection_id", _GENERIC_REINSPECT)
            if not isinstance(dimension_code, str) or not dimension_code:
                raise _Refusal("invalid_request", "dimension_code", _GENERIC_REINSPECT)
            prior_characteristic = self.config.characteristics.get(
                f"{prior.inspection_id}|{dimension_code}"
            )
            if prior_characteristic is None:
                raise _Refusal("not_found", "dimension_code", _GENERIC_REINSPECT)

            if not isinstance(serials, list) or not 1 <= len(serials) <= 20:
                raise _Refusal("invalid_request", "serials", _GENERIC_REINSPECT)
            if not isinstance(readings_um, list) or len(readings_um) != len(serials):
                raise _Refusal("invalid_request", "readings_um", _GENERIC_REINSPECT)
            clean_serials: List[int] = []
            for value in serials:
                if isinstance(value, bool) or not isinstance(value, int):
                    raise _Refusal("invalid_request", "serials", _GENERIC_REINSPECT)
                clean_serials.append(value)
            if len(set(clean_serials)) != len(clean_serials):
                raise _Refusal("invalid_request", "serials", _GENERIC_REINSPECT)
            clean_readings: List[int] = []
            for value in readings_um:
                if isinstance(value, bool) or not isinstance(value, int):
                    raise _Refusal("invalid_request", "readings_um", _GENERIC_REINSPECT)
                if not 1 <= value <= 99999:
                    raise _Refusal("invalid_request", "readings_um", _GENERIC_REINSPECT)
                clean_readings.append(value)

            pairs = list(zip(clean_serials, clean_readings))
            for serial, _value in pairs:
                if not _in_ranges(serial, prior.serials_received):
                    raise _Refusal("invalid_request", "serials", _GENERIC_REINSPECT)
                row = self.config.serial_dispositions.get(f"{prior.inspection_id}|{serial}")
                if row is None or row.status == "not_received" or row.status == "superseded":
                    raise _Refusal("invalid_request", "serials", _GENERIC_REINSPECT)

            if not isinstance(gage_id, str) or not gage_id:
                raise _Refusal("invalid_request", "gage_id", _GENERIC_REINSPECT)
            gage = self.config.gages.get(gage_id)
            if gage is None:
                raise _Refusal("not_found", "gage_id", _GENERIC_REINSPECT)
            if self._gage_status(gage, self._clock_date()) != "in_calibration":
                raise _Refusal(
                    "invalid_request",
                    "gage_id",
                    f"Re-inspection request rejected: gage {gage.gage_id} calibration expired on "
                    f"{gage.next_due_on}; use a device in calibration on the report date.",
                )

            if reason_code not in (
                "transcription_error",
                "wrong_gage",
                "sample_not_representative",
                "wrong_lot_code",
            ):
                raise _Refusal("invalid_request", "reason_code", _GENERIC_REINSPECT)
            if not isinstance(reason_note, str) or not 5 <= len(reason_note) <= 500:
                raise _Refusal("invalid_request", "reason_note", _GENERIC_REINSPECT)
            if not reason_note.strip():
                raise _Refusal("invalid_request", "reason_note", _GENERIC_REINSPECT)
        except _Refusal as refusal:
            return refusal.envelope()

        clock_date = self._clock_date()
        candidate = self.config.model_copy(deep=True)
        number = max(candidate.inspection_seq, 860) + 1
        while f"RI-{clock_date.year}-{number:04d}" in candidate.inspections:
            number += 1
        new_id = f"RI-{clock_date.year}-{number:04d}"

        conformance = {
            serial: _conformance(
                value,
                prior_characteristic.lower_limit_um,
                prior_characteristic.upper_limit_um,
            )
            for serial, value in pairs
        }
        failed = any(state != "within" for state in conformance.values())
        new_record = InspectionRecord(
            inspection_id=new_id,
            item_number=prior.item_number,
            revision=prior.revision,
            lot_code=prior.lot_code,
            supplier_site=prior.supplier_site,
            received_site=prior.received_site,
            received_on=prior.received_on,
            result_recorded_on=clock_date.isoformat(),
            quantity_declared=prior.quantity_declared,
            quantity_received=len(pairs),
            serials_declared=prior.serials_declared,
            serials_received=_compact_ranges(clean_serials),
            gage_ids=[gage.gage_id],
            overall_result="fail" if failed else "pass",
            disposition="quarantine" if failed else "accept",
            dispositioned_on=clock_date.isoformat(),
            status="dispositioned",
            reinspection_of=prior.inspection_id,
            reason_code=reason_code,
            reason_note=reason_note,
        )
        candidate.inspections[new_id] = new_record
        candidate.characteristics[f"{new_id}|{dimension_code}"] = Characteristic(
            inspection_id=new_id,
            dimension_code=prior_characteristic.dimension_code,
            description=prior_characteristic.description,
            unit=prior_characteristic.unit,
            nominal_um=prior_characteristic.nominal_um,
            lower_limit_um=prior_characteristic.lower_limit_um,
            upper_limit_um=prior_characteristic.upper_limit_um,
            characteristic_class=prior_characteristic.characteristic_class,
            reading_count=len(pairs),
        )
        for serial, value in pairs:
            candidate.readings[f"{new_id}|{dimension_code}|{serial}"] = DimensionReading(
                inspection_id=new_id,
                dimension_code=dimension_code,
                serial=serial,
                value_um=value,
                conformance=conformance[serial],
                gage_id=gage.gage_id,
            )
            candidate.serial_dispositions[f"{new_id}|{serial}"] = SerialDisposition(
                inspection_id=new_id,
                serial=serial,
                status="accept" if conformance[serial] == "within" else "quarantine",
                reason_code="none" if conformance[serial] == "within" else "dimension_nonconformance",
                reason_dimension=None if conformance[serial] == "within" else dimension_code,
                superseded_by=None,
                serial_from=None,
                serial_to=None,
                count=None,
            )
            row = candidate.serial_dispositions[f"{prior.inspection_id}|{serial}"]
            row.status = "superseded"
            row.reason_code = "reinspected"
            row.reason_dimension = None
            row.superseded_by = new_id
        candidate.inspection_seq = number

        try:
            validate_authoring(self.config.model_dump(), candidate.model_dump(), "replace")
            validated = MainModel(**candidate.model_dump())
        except ValueError:
            return _Refusal("invalid_request", "serials", _GENERIC_REINSPECT).envelope()
        self._install(validated)

        stored = self.config.inspections[new_id]
        payload = {"success": True}
        payload.update(self._header(stored))
        payload["characteristics"] = [
            self._characteristic_json(ch) for ch in self._characteristics_of(new_id)
        ]
        payload["superseded_serials"] = sorted(clean_serials)
        return payload


TOOL_CLASS = SupplyInspections
