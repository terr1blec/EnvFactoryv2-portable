"""KeystoneMilkLab — Keystone Milk Laboratory laboratory-manager console.

Imports versioned Conestoga Creamery sample orders, accessions raw-milk samples,
records SCC / butterfat / protein / antibiotic-residue measurements and publishes
versioned FINAL, CORRECTED and VOID lab results to Conestoga Creamery (PLANT-CON-01)
and Pequea Milk Cooperative (COOP-PEQ-01).
"""

import re
from datetime import datetime
from decimal import Decimal, InvalidOperation
from typing import Annotated, Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool


Analyte = Literal["SCC", "BUTTERFAT", "PROTEIN", "ANTIBIOTIC"]
ANALYTES: List[str] = ["SCC", "BUTTERFAT", "PROTEIN", "ANTIBIOTIC"]
ANTIBIOTIC_TOKENS: List[str] = ["NEGATIVE", "POSITIVE", "INCONCLUSIVE"]

DateTimeStr = Annotated[str, Field(json_schema_extra={"format": "date-time"})]

_PCT_RE = re.compile(r"^\d+(\.\d{1,2})?$")
_SCC_RE = re.compile(r"^\d+$")


# ---------------------------------------------------------------------------
# reference-data factories (seeded at opening)
# ---------------------------------------------------------------------------
def _default_facilities() -> Dict[str, "ReferenceFacility"]:
    rows = [
        ReferenceFacility(facility_id="FARM-0142", kind="FARM", name="Pequea Valley Farm"),
        ReferenceFacility(facility_id="PLANT-CON-01", kind="PLANT", name="Conestoga Creamery"),
        ReferenceFacility(facility_id="COOP-PEQ-01", kind="COOP", name="Pequea Milk Cooperative"),
        ReferenceFacility(facility_id="LAB-KEY-01", kind="LAB", name="Keystone Milk Laboratory"),
    ]
    return {row.facility_id: row for row in rows}


def _default_methods() -> Dict[str, "TestMethod"]:
    rows = [
        TestMethod(
            method_code="SCC-ESM-01",
            name="Electronic somatic cell enumeration",
            analyte="SCC",
            unit="cells/mL",
        ),
        TestMethod(
            method_code="FAT-MIR-01",
            name="Mid-infrared butterfat determination",
            analyte="BUTTERFAT",
            unit="percent",
        ),
        TestMethod(
            method_code="PRO-MIR-01",
            name="Mid-infrared protein determination",
            analyte="PROTEIN",
            unit="percent",
        ),
        TestMethod(
            method_code="AB-BLACTAM-01",
            name="Beta-lactam receptor screening assay",
            analyte="ANTIBIOTIC",
            unit="residue token",
        ),
    ]
    return {row.method_code: row for row in rows}


def _default_instruments() -> Dict[str, "Instrument"]:
    rows = [
        Instrument(instrument_id="INST-SCC-01", name="Electronic somatic cell counter", analyte="SCC"),
        Instrument(instrument_id="INST-FAT-01", name="Mid-infrared composition analyser", analyte="BUTTERFAT"),
        Instrument(instrument_id="INST-PRO-01", name="Kjeldahl protein analyser", analyte="PROTEIN"),
        Instrument(instrument_id="INST-AB-01", name="Residue kit incubator/reader", analyte="ANTIBIOTIC"),
    ]
    return {row.instrument_id: row for row in rows}


def _default_analysts() -> Dict[str, "Analyst"]:
    rows = [
        Analyst(
            analyst_id="AN-01",
            name="Ruth Harnish",
            authorised_analytes=["SCC", "BUTTERFAT", "PROTEIN", "ANTIBIOTIC"],
        ),
        Analyst(
            analyst_id="AN-02",
            name="Caleb Stoltzfus",
            authorised_analytes=["SCC", "BUTTERFAT", "PROTEIN"],
        ),
        Analyst(
            analyst_id="AN-03",
            name="Miriam Esh",
            authorised_analytes=["ANTIBIOTIC", "SCC"],
        ),
    ]
    return {row.analyst_id: row for row in rows}


# ---------------------------------------------------------------------------
# state models
# ---------------------------------------------------------------------------
class ReferenceFacility(BaseModel):
    facility_id: str = Field(description="Exact shared facility identifier, e.g. FARM-0142.")
    kind: Literal["FARM", "PLANT", "COOP", "LAB"] = Field(
        description="FARM | PLANT | COOP | LAB - decides which wire field the row may validate."
    )
    name: str = Field(description="Facility name exactly as shared.")


class TestMethod(BaseModel):
    method_code: str = Field(description="Exact method code a measurement must cite, e.g. SCC-ESM-01.")
    name: str = Field(description="Method name, e.g. electronic somatic cell enumeration.")
    analyte: Analyte = Field(description="The single analyte the method reports.")
    unit: str = Field(description="Reporting unit the method yields: cells/mL, percent or residue token.")


class Instrument(BaseModel):
    instrument_id: str = Field(description="Exact instrument identifier, e.g. INST-SCC-01.")
    name: str = Field(description="Instrument description.")
    analyte: Analyte = Field(description="Analyte this instrument is used for.")


class Analyst(BaseModel):
    analyst_id: str = Field(description="Exact analyst identifier, e.g. AN-01.")
    name: str = Field(description="Analyst full name.")
    authorised_analytes: List[Analyte] = Field(
        min_length=1,
        description="Non-empty list of analytes this analyst may report.",
    )


class SampleOrder(BaseModel):
    sample_order_id: str = Field(description="Creamery business ID, stored verbatim.")
    version: int = Field(ge=1, description="Producer version of this order version row.")
    creamery_id: str = Field(description="Sampling plant that issued the order.")
    lab_id: str = Field(description="Addressed laboratory.")
    delivery_receipt_id: str = Field(description="Hauler receipt cited by the order, echoed verbatim.")
    delivery_receipt_version: int = Field(description="Version of the cited receipt, echoed verbatim.")
    farm_id: str = Field(description="Farm that produced the milk.")
    sample_type: Literal["RAW_MILK", "SILO_COMPOSITE"] = Field(description="RAW_MILK | SILO_COMPOSITE.")
    sample_count: int = Field(ge=1, description="Number of physical samples ordered.")
    collected_at: str = Field(description="Timezone-aware instant the creamery collected the sample.")
    requested_tests: List[Analyte] = Field(
        min_length=1, description="Non-empty unique list of requested analytes."
    )
    priority: Literal["ROUTINE", "PRIORITY"] = Field(description="ROUTINE | PRIORITY; queue ordering only.")
    order_status: Literal["SUBMITTED", "CANCELLED", "CORRECTED"] = Field(
        description="SUBMITTED | CANCELLED | CORRECTED as supplied by the creamery."
    )


class SampleAccession(BaseModel):
    accession_id: str = Field(description="Lab-assigned accession identifier.")
    sample_order_id: str = Field(description="Received order this physical sample belongs to.")
    sample_order_version: int = Field(description="Order version copied into this accession.")
    sample_id: str = Field(description="Physical sample label emitted on every result wire.")
    farm_id: str = Field(description="Copied from the accessioned order version.")
    sample_type: Literal["RAW_MILK", "SILO_COMPOSITE"] = Field(
        description="Copied from the accessioned order version."
    )
    delivery_receipt_id: str = Field(description="Copied from the accessioned order version.")
    delivery_receipt_version: int = Field(description="Copied from the accessioned order version.")
    accession_at: str = Field(description="Timezone-aware instant the lab booked the sample in.")
    received_temperature_f: float = Field(
        ge=-20.0, le=120.0, description="Sample temperature on receipt, degrees Fahrenheit, one decimal."
    )
    container_intact: bool = Field(description="Receiving observation: container undamaged.")
    seal_intact: bool = Field(description="Receiving observation: sample seal unbroken.")
    sufficient_volume: bool = Field(description="Receiving observation: enough milk for the ordered panel.")
    status: Literal["ACCEPTED_FOR_TESTING", "REJECTED", "VOIDED"] = Field(
        description="ACCEPTED_FOR_TESTING | REJECTED | VOIDED."
    )


class TestMeasurement(BaseModel):
    measurement_id: str = Field(description="Lab-assigned measurement identifier.")
    accession_id: str = Field(description="Accession the reading belongs to.")
    analyte: Analyte = Field(description="SCC | BUTTERFAT | PROTEIN | ANTIBIOTIC.")
    method_code: str = Field(description="Method catalogue code whose analyte matches this measurement.")
    instrument_id: str = Field(description="Instrument whose analyte matches this measurement.")
    analyst_id: str = Field(description="Analyst authorised for this analyte.")
    run_started_at: str = Field(description="Timezone-aware instant the run started.")
    run_completed_at: str = Field(description="Timezone-aware instant the run finished.")
    reported_value: str = Field(description="Reading in contract units exactly as entered.")
    status: Literal["CURRENT", "SUPERSEDED", "VOID"] = Field(
        description="CURRENT | SUPERSEDED | VOID; only CURRENT measurements feed a lab result."
    )


class ExportRecord(BaseModel):
    recipient_id: Literal["PLANT-CON-01", "COOP-PEQ-01"] = Field(
        description="Member that received this lab result version."
    )
    exported_at: str = Field(description="Timezone-aware instant of publication.")


class LabResult(BaseModel):
    lab_result_id: str = Field(description="Lab-assigned business ID.")
    version: int = Field(ge=1, description="Version of this row within the lab_result_id.")
    sample_order_id: str = Field(description="Order the tested sample was ordered under.")
    sample_order_version: int = Field(description="Exact order version cited; never rewritten by a correction.")
    sample_id: str = Field(description="Accessioned physical sample label.")
    farm_id: str = Field(description="Farm of the accessioned sample.")
    creamery_id: str = Field(description="Sampling plant, taken from the cited order version.")
    delivery_receipt_id: str = Field(description="Receipt echoed from the order and accession.")
    delivery_receipt_version: int = Field(description="Receipt version echoed from the order and accession.")
    lab_id: str = Field(description="LAB-KEY-01.")
    tested_at: str = Field(description="Timezone-aware instant of analysis; preserved by corrections and voids.")
    somatic_cell_count: int = Field(ge=0, description="Whole cells/mL.")
    butterfat_pct: float = Field(ge=0.0, le=100.0, description="Butterfat percent 0-100.")
    protein_pct: float = Field(ge=0.0, le=100.0, description="Protein percent 0-100.")
    antibiotic_residue: Literal["NEGATIVE", "POSITIVE", "INCONCLUSIVE"] = Field(
        description="NEGATIVE | POSITIVE | INCONCLUSIVE."
    )
    result_status: Literal["FINAL", "CORRECTED", "VOID"] = Field(description="FINAL | CORRECTED | VOID.")
    accession_id: str = Field(description="Local link to the accession the values came from.")
    exports: List[ExportRecord] = Field(
        default_factory=list, description="One row per publication to a recipient."
    )


class KeystoneMilkLabState(BaseModel):
    current_time: str = Field(
        default="2026-07-20T13:00:00+00:00",
        description="Current timezone-aware instant of the console.",
    )
    facilities: Dict[str, ReferenceFacility] = Field(
        default_factory=_default_facilities, description="Shared facility reference rows, keyed by facility_id."
    )
    methods: Dict[str, TestMethod] = Field(
        default_factory=_default_methods, description="Local method catalogue, keyed by method_code."
    )
    instruments: Dict[str, Instrument] = Field(
        default_factory=_default_instruments, description="Instrument registry, keyed by instrument_id."
    )
    analysts: Dict[str, Analyst] = Field(
        default_factory=_default_analysts, description="Analyst roster, keyed by analyst_id."
    )
    sample_orders: Dict[str, SampleOrder] = Field(
        default_factory=dict,
        description="Received sample-order versions, keyed by '<sample_order_id>@<version>'.",
    )
    accessions: Dict[str, SampleAccession] = Field(
        default_factory=dict, description="Sample accessions, keyed by accession_id."
    )
    measurements: Dict[str, TestMeasurement] = Field(
        default_factory=dict, description="Test measurements, keyed by measurement_id."
    )
    lab_results: Dict[str, LabResult] = Field(
        default_factory=dict,
        description="Lab-result versions, keyed by '<lab_result_id>@<version>'.",
    )


DATABASE_SCHEMA = [
    ReferenceFacility,
    TestMethod,
    Instrument,
    Analyst,
    SampleOrder,
    SampleAccession,
    TestMeasurement,
    ExportRecord,
    LabResult,
    KeystoneMilkLabState,
]


AUTHORING_POLICY = {
    "seed": ["/sample_orders", "/accessions", "/measurements", "/lab_results"],
    "advance": ["/sample_orders"],
    "protected": ["/facilities", "/methods", "/instruments", "/analysts"],
    "collections": {
        "/accessions": {"key": "accession_id"},
        "/measurements": {"key": "measurement_id"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Validate links and copies across a seeded/advanced state. Pure; never mutates."""
    for field_name in ("facilities", "methods", "instruments", "analysts"):
        seeded = before.get(field_name)
        if seeded is not None and seeded != after.get(field_name):
            raise ValueError(
                f"{field_name} hold shared reference rows and cannot be edited; "
                f"restore {field_name} to its seeded value."
            )

    orders = after.get("sample_orders") or {}
    accessions = after.get("accessions") or {}
    measurements = after.get("measurements") or {}
    results = after.get("lab_results") or {}

    for acc in accessions.values():
        okey = f"{acc.get('sample_order_id')}@{acc.get('sample_order_version')}"
        order = orders.get(okey)
        if order is None:
            raise ValueError(
                f"Accession {acc.get('accession_id')} cites sample order "
                f"{acc.get('sample_order_id')} version {acc.get('sample_order_version')}, which is not held; "
                f"add that sample-order version before the accession."
            )
        for fname in ("farm_id", "sample_type", "delivery_receipt_id", "delivery_receipt_version"):
            if acc.get(fname) != order.get(fname):
                raise ValueError(
                    f"Accession {acc.get('accession_id')} field {fname} is {acc.get(fname)!r} but cited "
                    f"sample order {order.get('sample_order_id')} version {order.get('version')} has "
                    f"{order.get(fname)!r}; an accession must copy farm_id, sample_type, "
                    f"delivery_receipt_id and delivery_receipt_version from its order version."
                )

    seen_sample_ids: Dict[str, str] = {}
    for acc in accessions.values():
        if acc.get("status") == "VOIDED":
            continue
        sid = acc.get("sample_id")
        if sid in seen_sample_ids:
            raise ValueError(
                f"Accessions {seen_sample_ids[sid]} and {acc.get('accession_id')} both use sample_id "
                f"{sid!r}; a non-voided sample_id must be unique."
            )
        seen_sample_ids[sid] = acc.get("accession_id")

    for m in measurements.values():
        if m.get("accession_id") not in accessions:
            raise ValueError(
                f"Measurement {m.get('measurement_id')} cites accession {m.get('accession_id')}, which is "
                f"not held; record measurements only against a held accession."
            )

    versions: Dict[str, List[int]] = {}
    for res in results.values():
        acc = accessions.get(res.get("accession_id"))
        rid = res.get("lab_result_id")
        if acc is None:
            raise ValueError(
                f"Lab result {rid} version {res.get('version')} cites accession {res.get('accession_id')}, "
                f"which is not held; a lab result must keep its accession."
            )
        for fname in ("sample_order_id", "sample_id", "farm_id", "delivery_receipt_id", "delivery_receipt_version"):
            if res.get(fname) != acc.get(fname):
                raise ValueError(
                    f"Lab result {rid} version {res.get('version')} field {fname} is {res.get(fname)!r} but "
                    f"accession {acc.get('accession_id')} has {acc.get(fname)!r}; corrections must re-emit "
                    f"identity fields unchanged."
                )
        okey = f"{res.get('sample_order_id')}@{res.get('sample_order_version')}"
        if okey not in orders:
            raise ValueError(
                f"Lab result {rid} version {res.get('version')} cites sample order "
                f"{res.get('sample_order_id')} version {res.get('sample_order_version')}, which is not held."
            )
        versions.setdefault(rid, []).append(res.get("version"))

    for rid, nums in versions.items():
        if sorted(nums) != list(range(1, len(nums) + 1)):
            raise ValueError(
                f"Lab result {rid} holds versions {sorted(nums)}; versions must be consecutive integers "
                f"starting at 1, so accepted values are 1..{len(nums)}."
            )


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------
def _err(code: str, message: str, field: Optional[str] = None) -> dict:
    payload = {"code": code, "message": message}
    if field is not None:
        payload["field"] = field
    return {"success": False, "error": payload}


def _parse_instant(value) -> Optional[datetime]:
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text:
        return None
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        return None
    return parsed


def _is_int(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _dec_places(value) -> int:
    text = str(value)
    if "e" in text or "E" in text:
        try:
            dec = Decimal(text)
        except InvalidOperation:
            return 99
        exp = dec.as_tuple().exponent
        return 0 if exp >= 0 else -int(exp)
    if "." in text:
        return len(text.split(".", 1)[1])
    return 0


# ---------------------------------------------------------------------------
# environment
# ---------------------------------------------------------------------------
class KeystoneMilkLab:
    """Keystone Milk Laboratory's laboratory-manager console."""

    def __init__(self, config: dict):
        self.config = KeystoneMilkLabState(**config)

    # ---------------- internal helpers ----------------
    def _now(self) -> Optional[datetime]:
        return _parse_instant(self.config.current_time)

    def _order_rows(self, sample_order_id: str) -> List[SampleOrder]:
        rows = [o for o in self.config.sample_orders.values() if o.sample_order_id == sample_order_id]
        rows.sort(key=lambda o: o.version)
        return rows

    def _order_by_key(self, sample_order_id: str, version: int) -> Optional[SampleOrder]:
        return self.config.sample_orders.get(f"{sample_order_id}@{version}")

    def _is_current_order(self, order: SampleOrder) -> bool:
        rows = self._order_rows(order.sample_order_id)
        return bool(rows) and rows[-1].version == order.version

    def _next_id(self, mapping, prefix: str) -> str:
        taken = set()
        for key in mapping:
            taken.add(key.split("@", 1)[0])
        n = 1
        for base in taken:
            if base.startswith(prefix):
                suffix = base[len(prefix):]
                if suffix.isdigit():
                    n = max(n, int(suffix) + 1)
        while f"{prefix}{n:06d}" in taken:
            n += 1
        return f"{prefix}{n:06d}"

    def _order_out(self, order: SampleOrder) -> dict:
        return {
            "sample_order_id": order.sample_order_id,
            "version": order.version,
            "creamery_id": order.creamery_id,
            "lab_id": order.lab_id,
            "delivery_receipt_id": order.delivery_receipt_id,
            "delivery_receipt_version": order.delivery_receipt_version,
            "farm_id": order.farm_id,
            "sample_type": order.sample_type,
            "sample_count": order.sample_count,
            "collected_at": order.collected_at,
            "requested_tests": list(order.requested_tests),
            "priority": order.priority,
            "order_status": order.order_status,
            "is_current": self._is_current_order(order),
        }

    def _accession_out(self, acc: SampleAccession) -> dict:
        return {
            "accession_id": acc.accession_id,
            "sample_order_id": acc.sample_order_id,
            "sample_order_version": acc.sample_order_version,
            "sample_id": acc.sample_id,
            "farm_id": acc.farm_id,
            "sample_type": acc.sample_type,
            "delivery_receipt_id": acc.delivery_receipt_id,
            "delivery_receipt_version": acc.delivery_receipt_version,
            "accession_at": acc.accession_at,
            "received_temperature_f": acc.received_temperature_f,
            "container_intact": acc.container_intact,
            "seal_intact": acc.seal_intact,
            "sufficient_volume": acc.sufficient_volume,
            "status": acc.status,
        }

    def _measurement_out(self, m: TestMeasurement) -> dict:
        return {
            "measurement_id": m.measurement_id,
            "accession_id": m.accession_id,
            "analyte": m.analyte,
            "method_code": m.method_code,
            "instrument_id": m.instrument_id,
            "analyst_id": m.analyst_id,
            "run_started_at": m.run_started_at,
            "run_completed_at": m.run_completed_at,
            "reported_value": m.reported_value,
            "status": m.status,
        }

    def _result_rows(self, lab_result_id: str) -> List[LabResult]:
        rows = [r for r in self.config.lab_results.values() if r.lab_result_id == lab_result_id]
        rows.sort(key=lambda r: r.version)
        return rows

    def _highest_result(self, lab_result_id: str) -> Optional[LabResult]:
        rows = self._result_rows(lab_result_id)
        return rows[-1] if rows else None

    def _result_is_current(self, result: LabResult) -> bool:
        highest = self._highest_result(result.lab_result_id)
        return highest is not None and highest.version == result.version and highest.result_status != "VOID"

    def _wire_payload(self, result: LabResult) -> dict:
        return {
            "lab_result_id": result.lab_result_id,
            "version": result.version,
            "sample_order_id": result.sample_order_id,
            "sample_order_version": result.sample_order_version,
            "sample_id": result.sample_id,
            "farm_id": result.farm_id,
            "creamery_id": result.creamery_id,
            "delivery_receipt_id": result.delivery_receipt_id,
            "delivery_receipt_version": result.delivery_receipt_version,
            "lab_id": result.lab_id,
            "tested_at": result.tested_at,
            "somatic_cell_count": result.somatic_cell_count,
            "butterfat_pct": result.butterfat_pct,
            "protein_pct": result.protein_pct,
            "antibiotic_residue": result.antibiotic_residue,
            "result_status": result.result_status,
        }

    def _current_measurement(self, accession_id: str, analyte: str) -> Optional[TestMeasurement]:
        rows = [
            m
            for m in self.config.measurements.values()
            if m.accession_id == accession_id and m.analyte == analyte and m.status == "CURRENT"
        ]
        rows.sort(key=lambda m: m.measurement_id)
        return rows[-1] if rows else None

    def _panel(self, accession_id: str):
        values: Dict[str, str] = {}
        missing: List[str] = []
        for analyte in ANALYTES:
            row = self._current_measurement(accession_id, analyte)
            if row is None:
                missing.append(analyte)
            else:
                values[analyte] = row.reported_value
        return values, missing

    def _panel_fields(self, values: Dict[str, str]) -> dict:
        return {
            "somatic_cell_count": int(values["SCC"]),
            "butterfat_pct": float(Decimal(values["BUTTERFAT"])),
            "protein_pct": float(Decimal(values["PROTEIN"])),
            "antibiotic_residue": values["ANTIBIOTIC"],
        }

    def _panel_matches(self, result: LabResult, accession_id: str) -> bool:
        values, missing = self._panel(accession_id)
        if missing:
            return False
        try:
            if result.somatic_cell_count != int(values["SCC"]):
                return False
            if Decimal(str(result.butterfat_pct)) != Decimal(values["BUTTERFAT"]):
                return False
            if Decimal(str(result.protein_pct)) != Decimal(values["PROTEIN"]):
                return False
        except (InvalidOperation, ValueError):
            return False
        return result.antibiotic_residue == values["ANTIBIOTIC"]

    def _result_stale(self, result: LabResult) -> bool:
        if result.result_status == "VOID":
            return False
        return not self._panel_matches(result, result.accession_id)

    def _result_out(self, result: LabResult) -> dict:
        out = self._wire_payload(result)
        out["accession_id"] = result.accession_id
        out["exports"] = [
            {"recipient_id": e.recipient_id, "exported_at": e.exported_at} for e in result.exports
        ]
        out["is_current"] = self._result_is_current(result)
        out["stale"] = self._result_stale(result)
        return out

    def _paging(self, limit, offset):
        if limit is None:
            limit = 50
        if offset is None:
            offset = 0
        if not _is_int(limit) or limit < 1 or limit > 200:
            return None, None, _err("INVALID_ARGUMENT", "limit must be an integer between 1 and 200.", "limit")
        if not _is_int(offset) or offset < 0:
            return None, None, _err("INVALID_ARGUMENT", "offset must be a non-negative integer.", "offset")
        return limit, offset, None

    def _facility_of_kind(self, facility_id, kind: str) -> Optional[ReferenceFacility]:
        row = self.config.facilities.get(facility_id) if isinstance(facility_id, str) else None
        if row is None or row.kind != kind:
            return None
        return row

    # ---------------- inbound: sample orders ----------------
    @tool
    def import_sample_order(
        self,
        sample_order_id: str,
        version: int,
        creamery_id: str,
        lab_id: str,
        delivery_receipt_id: str,
        delivery_receipt_version: int,
        farm_id: str,
        sample_type: Literal["RAW_MILK", "SILO_COMPOSITE"],
        sample_count: int,
        collected_at: DateTimeStr,
        requested_tests: List[Literal["SCC", "BUTTERFAT", "PROTEIN", "ANTIBIOTIC"]],
        priority: Literal["ROUTINE", "PRIORITY"],
        order_status: Literal["SUBMITTED", "CANCELLED", "CORRECTED"],
    ) -> dict:
        """Receive one version of a Conestoga Creamery sample order exactly as exported.

        Stores the version immutably and verbatim; the stored order is read back by
        list_sample_orders and consumed by accession_sample and create_lab_result. Refuses
        an exact duplicate (sample_order_id, version) and any version of an order that already
        holds a CANCELLED version, which is terminal. A lower version arriving late is kept as
        history without becoming current.

        Args:
            sample_order_id: Creamery business ID, stored verbatim.
            version: Producer version, starting at 1 and incremented by the creamery.
            creamery_id: Sampling plant that issued the order; must be a known PLANT facility (PLANT-CON-01).
            lab_id: Laboratory addressed; must be LAB-KEY-01.
            delivery_receipt_id: Hauler receipt the order cites; stored and echoed to the result wire.
            delivery_receipt_version: Version of the cited receipt; stored and echoed unchanged.
            farm_id: Farm that produced the milk; must be a known FARM facility (FARM-0142).
            sample_type: RAW_MILK or SILO_COMPOSITE.
            sample_count: Number of physical samples ordered, at least 1.
            collected_at: Timezone-aware instant the creamery collected the sample.
            requested_tests: Non-empty unique list drawn from SCC, BUTTERFAT, PROTEIN, ANTIBIOTIC.
            priority: ROUTINE or PRIORITY; queue ordering only.
            order_status: SUBMITTED, CANCELLED or CORRECTED; CANCELLED is terminal.

        Returns:
            The stored order version with every wire value, plus is_current (true only for the
            highest version held for that sample_order_id).
        """
        if not isinstance(sample_order_id, str) or not sample_order_id.strip():
            return _err("INVALID_ARGUMENT", "sample_order_id must be a non-empty string.", "sample_order_id")
        if not _is_int(version) or version < 1:
            return _err("INVALID_ARGUMENT", "version must be an integer of at least 1.", "version")
        if not isinstance(creamery_id, str) or not creamery_id.strip():
            return _err("INVALID_ARGUMENT", "creamery_id must be a non-empty string.", "creamery_id")
        if not isinstance(lab_id, str) or not lab_id.strip():
            return _err("INVALID_ARGUMENT", "lab_id must be a non-empty string.", "lab_id")
        if not isinstance(delivery_receipt_id, str) or not delivery_receipt_id.strip():
            return _err(
                "INVALID_ARGUMENT", "delivery_receipt_id must be a non-empty string.", "delivery_receipt_id"
            )
        if not _is_int(delivery_receipt_version):
            return _err(
                "INVALID_ARGUMENT",
                "delivery_receipt_version must be an integer.",
                "delivery_receipt_version",
            )
        if not isinstance(farm_id, str) or not farm_id.strip():
            return _err("INVALID_ARGUMENT", "farm_id must be a non-empty string.", "farm_id")
        if sample_type not in ("RAW_MILK", "SILO_COMPOSITE"):
            return _err(
                "INVALID_ARGUMENT", "sample_type must be RAW_MILK or SILO_COMPOSITE.", "sample_type"
            )
        if not _is_int(sample_count) or sample_count < 1:
            return _err("INVALID_ARGUMENT", "sample_count must be an integer of at least 1.", "sample_count")
        if _parse_instant(collected_at) is None:
            return _err(
                "INVALID_ARGUMENT",
                "collected_at must be a timezone-aware ISO 8601 instant such as 2026-07-21T07:45:00-04:00.",
                "collected_at",
            )
        if not isinstance(requested_tests, list) or not requested_tests:
            return _err(
                "INVALID_ARGUMENT",
                "requested_tests must be a non-empty array drawn from SCC, BUTTERFAT, PROTEIN, ANTIBIOTIC.",
                "requested_tests",
            )
        seen_tests: List[str] = []
        for token in requested_tests:
            if not isinstance(token, str) or token not in ANALYTES:
                return _err(
                    "INVALID_ARGUMENT",
                    "requested_tests entries must be one of SCC, BUTTERFAT, PROTEIN, ANTIBIOTIC.",
                    "requested_tests",
                )
            if token in seen_tests:
                return _err(
                    "INVALID_ARGUMENT", f"requested_tests repeats {token}.", "requested_tests"
                )
            seen_tests.append(token)
        if priority not in ("ROUTINE", "PRIORITY"):
            return _err("INVALID_ARGUMENT", "priority must be ROUTINE or PRIORITY.", "priority")
        if order_status not in ("SUBMITTED", "CANCELLED", "CORRECTED"):
            return _err(
                "INVALID_ARGUMENT", "order_status must be SUBMITTED, CANCELLED or CORRECTED.", "order_status"
            )

        lab = self._facility_of_kind(lab_id, "LAB")
        if lab is None or lab_id != "LAB-KEY-01":
            return _err(
                "UNKNOWN_LAB",
                f"lab_id {lab_id!r} is not the addressed laboratory; accepted value is LAB-KEY-01.",
                "lab_id",
            )
        if self._facility_of_kind(farm_id, "FARM") is None:
            return _err(
                "UNKNOWN_FARM", f"farm_id {farm_id!r} is not a known FARM facility (FARM-0142).", "farm_id"
            )
        if self._facility_of_kind(creamery_id, "PLANT") is None:
            return _err(
                "UNKNOWN_CREAMERY",
                f"creamery_id {creamery_id!r} is not a known PLANT facility (PLANT-CON-01).",
                "creamery_id",
            )

        key = f"{sample_order_id}@{version}"
        if key in self.config.sample_orders:
            return _err(
                "DUPLICATE_VERSION",
                f"Sample order {sample_order_id} version {version} is already held.",
                "version",
            )
        for row in self._order_rows(sample_order_id):
            if row.order_status == "CANCELLED":
                return _err(
                    "ORDER_CANCELLED",
                    f"Sample order {sample_order_id} version {row.version} is CANCELLED, which is terminal; "
                    f"no later version is accepted for this sample_order_id.",
                    "sample_order_id",
                )

        order = SampleOrder(
            sample_order_id=sample_order_id,
            version=version,
            creamery_id=creamery_id,
            lab_id=lab_id,
            delivery_receipt_id=delivery_receipt_id,
            delivery_receipt_version=delivery_receipt_version,
            farm_id=farm_id,
            sample_type=sample_type,
            sample_count=sample_count,
            collected_at=collected_at,
            requested_tests=seen_tests,
            priority=priority,
            order_status=order_status,
        )
        self.config.sample_orders[key] = order
        return self._order_out(order)

    @tool
    def list_sample_orders(
        self,
        sample_order_id: Optional[str] = None,
        limit: Optional[int] = 50,
        offset: Optional[int] = 0,
    ) -> dict:
        """Read back every received sample-order version with all wire values preserved.

        Results are ordered by sample_order_id then version ascending, exactly one row per
        business ID marked is_current (the highest version held). Naming one sample_order_id
        returns all of its versions, lowest first.

        Args:
            sample_order_id: Optional creamery business ID; omit to list every order.
            limit: Maximum rows returned; default 50, maximum 200.
            offset: Rows to skip before returning results; default 0.

        Returns:
            items (order versions with is_current), total matching versions before paging, and
            the limit and offset applied.
        """
        limit, offset, error = self._paging(limit, offset)
        if error is not None:
            return error
        if sample_order_id is not None and (
            not isinstance(sample_order_id, str) or not sample_order_id.strip()
        ):
            return _err(
                "INVALID_ARGUMENT", "sample_order_id must be a non-empty string.", "sample_order_id"
            )
        rows = list(self.config.sample_orders.values())
        if sample_order_id is not None:
            rows = [o for o in rows if o.sample_order_id == sample_order_id]
        rows.sort(key=lambda o: (o.sample_order_id, o.version))
        page = rows[offset: offset + limit]
        return {
            "items": [self._order_out(o) for o in page],
            "total": len(rows),
            "limit": limit,
            "offset": offset,
        }

    # ---------------- accessions ----------------
    @tool
    def accession_sample(
        self,
        sample_order_id: str,
        sample_order_version: int,
        sample_id: str,
        accession_at: DateTimeStr,
        received_temperature_f: float,
        container_intact: bool,
        seal_intact: bool,
        sufficient_volume: bool,
    ) -> dict:
        """Book one physical sample from a received order version into the laboratory.

        The cited order version must be the current version with order_status SUBMITTED, the
        order must not be CANCELLED, and the order's sample_count must not yet be used up by
        non-voided accessions. farm_id, sample_type, delivery_receipt_id and
        delivery_receipt_version are copied from that order version, never supplied here.

        Args:
            sample_order_id: Received order the physical sample came with; from list_sample_orders.
            sample_order_version: Order version being accessioned; must be the current SUBMITTED version.
            sample_id: Physical sample label, unique among all non-voided accessions lab-wide whatever
                their order; emitted on the result wire.
            accession_at: Timezone-aware instant the lab booked the sample in; at or after collected_at
                and not after the current time.
            received_temperature_f: Sample temperature on receipt in degrees Fahrenheit, one decimal,
                between -20.0 and 120.0.
            container_intact: Receiving observation: container undamaged.
            seal_intact: Receiving observation: sample seal unbroken.
            sufficient_volume: Receiving observation: enough milk for the ordered panel.

        Returns:
            The created accession with status ACCEPTED_FOR_TESTING when all three condition flags
            are true, otherwise REJECTED (which blocks measurement and produces no result wire).
        """
        if not isinstance(sample_order_id, str) or not sample_order_id.strip():
            return _err("INVALID_ARGUMENT", "sample_order_id must be a non-empty string.", "sample_order_id")
        if not _is_int(sample_order_version) or sample_order_version < 1:
            return _err(
                "INVALID_ARGUMENT",
                "sample_order_version must be an integer of at least 1.",
                "sample_order_version",
            )
        if not isinstance(sample_id, str) or not sample_id.strip():
            return _err("INVALID_ARGUMENT", "sample_id must be a non-empty string.", "sample_id")
        if _parse_instant(accession_at) is None:
            return _err(
                "INVALID_ARGUMENT",
                "accession_at must be a timezone-aware ISO 8601 instant such as 2026-07-21T07:52:00-04:00.",
                "accession_at",
            )
        if not _is_number(received_temperature_f) or _dec_places(received_temperature_f) > 1:
            return _err(
                "INVALID_ARGUMENT",
                "received_temperature_f must be a number with at most one decimal place.",
                "received_temperature_f",
            )
        temperature = float(received_temperature_f)
        if not (-20.0 <= temperature <= 120.0):
            return _err(
                "INVALID_ARGUMENT",
                "received_temperature_f must lie between -20.0 and 120.0 degrees Fahrenheit.",
                "received_temperature_f",
            )
        for field_name, flag in (
            ("container_intact", container_intact),
            ("seal_intact", seal_intact),
            ("sufficient_volume", sufficient_volume),
        ):
            if not isinstance(flag, bool):
                return _err("INVALID_ARGUMENT", f"{field_name} must be a boolean.", field_name)

        order = self._order_by_key(sample_order_id, sample_order_version)
        if order is None:
            return _err(
                "ORDER_NOT_FOUND",
                f"Sample order {sample_order_id} version {sample_order_version} is not held; "
                f"import it with import_sample_order first.",
                "sample_order_version",
            )
        if order.order_status == "CANCELLED":
            return _err(
                "ORDER_CANCELLED",
                f"Sample order {sample_order_id} version {sample_order_version} is CANCELLED and cannot be "
                f"accessioned or tested.",
                "sample_order_id",
            )
        if not self._is_current_order(order) or order.order_status != "SUBMITTED":
            return _err(
                "ORDER_NOT_CURRENT",
                f"Sample order {sample_order_id} version {sample_order_version} is not the current "
                f"SUBMITTED version.",
                "sample_order_version",
            )

        now = self._now()
        if now is None:
            return _err("INVALID_STATE", "current_time is not a valid instant.", "current_time")
        collected = _parse_instant(order.collected_at)
        booked = _parse_instant(accession_at)
        if collected is not None and booked < collected:
            return _err(
                "INVALID_TIMESTAMP",
                f"accession_at {accession_at} precedes the order's collected_at {order.collected_at}.",
                "accession_at",
            )
        if booked > now:
            return _err(
                "INVALID_TIMESTAMP",
                f"accession_at {accession_at} is later than the current time {self.config.current_time}.",
                "accession_at",
            )

        active = [
            a
            for a in self.config.accessions.values()
            if a.sample_order_id == sample_order_id and a.status != "VOIDED"
        ]
        if len(active) >= order.sample_count:
            return _err(
                "SAMPLE_COUNT_EXCEEDED",
                f"Sample order {sample_order_id} orders {order.sample_count} sample(s) and already holds "
                f"{len(active)} non-voided accession(s).",
                "sample_order_id",
            )
        for existing in self.config.accessions.values():
            if existing.status != "VOIDED" and existing.sample_id == sample_id:
                return _err(
                    "DUPLICATE_SAMPLE_ID",
                    f"sample_id {sample_id} is already used by non-voided accession "
                    f"{existing.accession_id}, whatever its order; a label is unique lab-wide and is "
                    f"freed only by void_accession.",
                    "sample_id",
                )

        status = "ACCEPTED_FOR_TESTING"
        if not (container_intact and seal_intact and sufficient_volume):
            status = "REJECTED"

        accession_id = self._next_id(self.config.accessions, "ACC-")
        accession = SampleAccession(
            accession_id=accession_id,
            sample_order_id=sample_order_id,
            sample_order_version=sample_order_version,
            sample_id=sample_id,
            farm_id=order.farm_id,
            sample_type=order.sample_type,
            delivery_receipt_id=order.delivery_receipt_id,
            delivery_receipt_version=order.delivery_receipt_version,
            accession_at=accession_at,
            received_temperature_f=temperature,
            container_intact=container_intact,
            seal_intact=seal_intact,
            sufficient_volume=sufficient_volume,
            status=status,
        )
        self.config.accessions[accession_id] = accession
        return self._accession_out(accession)

    @tool
    def list_accessions(
        self,
        accession_id: Optional[str] = None,
        sample_order_id: Optional[str] = None,
        limit: Optional[int] = 50,
        offset: Optional[int] = 0,
    ) -> dict:
        """Read back accessions with their receipt condition and every nested measurement.

        Results are ordered by accession_id. Each item carries every measurement ever recorded on
        the accession (CURRENT, SUPERSEDED and VOID, newest last) plus lab_result_ids listing every
        result assembled from it. Filters combine.

        Args:
            accession_id: Optional exact accession identifier.
            sample_order_id: Optional creamery order ID to list all of its accessions.
            limit: Maximum rows returned; default 50, maximum 200.
            offset: Rows to skip; default 0.

        Returns:
            items (accession records with measurements and lab_result_ids), total matching accessions
            before paging, and the limit and offset applied.
        """
        limit, offset, error = self._paging(limit, offset)
        if error is not None:
            return error
        for field_name, value in (("accession_id", accession_id), ("sample_order_id", sample_order_id)):
            if value is not None and (not isinstance(value, str) or not value.strip()):
                return _err("INVALID_ARGUMENT", f"{field_name} must be a non-empty string.", field_name)

        rows = list(self.config.accessions.values())
        if accession_id is not None:
            rows = [a for a in rows if a.accession_id == accession_id]
        if sample_order_id is not None:
            rows = [a for a in rows if a.sample_order_id == sample_order_id]
        rows.sort(key=lambda a: a.accession_id)
        page = rows[offset: offset + limit]

        items = []
        for acc in page:
            item = self._accession_out(acc)
            measurements = [
                m for m in self.config.measurements.values() if m.accession_id == acc.accession_id
            ]
            measurements.sort(key=lambda m: m.measurement_id)
            item["measurements"] = [self._measurement_out(m) for m in measurements]
            result_ids: List[str] = []
            for res in self.config.lab_results.values():
                if res.accession_id == acc.accession_id and res.lab_result_id not in result_ids:
                    result_ids.append(res.lab_result_id)
            result_ids.sort()
            item["lab_result_ids"] = result_ids
            items.append(item)
        return {"items": items, "total": len(rows), "limit": limit, "offset": offset}

    @tool
    def void_accession(self, accession_id: str) -> dict:
        """Retire a sample booked in by mistake or under a wrong label.

        Retirement is judged per lab_result_id by its highest version: every lab_result_id assembled
        from this accession must have reached VOID (an unsent FINAL or CORRECTED version is discarded
        with discard_lab_result_version, a published one is retired with prepare_lab_result_void). A
        VOID version may still be pending export — it stays publishable with export_lab_result even
        after the accession is VOIDED. Current measurements do not block retirement; they become
        inert history. The sample_id is freed lab-wide for re-accession and nothing is exported, so
        the corrected label can be accessioned again against the still-current SUBMITTED order
        version and resulted under a new lab_result_id.

        Args:
            accession_id: Accession to retire; from list_accessions.

        Returns:
            The accession record with status VOIDED.
        """
        if not isinstance(accession_id, str) or not accession_id.strip():
            return _err("INVALID_ARGUMENT", "accession_id must be a non-empty string.", "accession_id")
        acc = self.config.accessions.get(accession_id)
        if acc is None:
            return _err("NOT_FOUND", f"Accession {accession_id} is not held.", "accession_id")
        if acc.status == "VOIDED":
            return _err("INVALID_STATE", f"Accession {accession_id} is already VOIDED.", "accession_id")
        outstanding: List[str] = []
        for rid in sorted({r.lab_result_id for r in self.config.lab_results.values()}):
            rows = self._result_rows(rid)
            if not rows or all(row.accession_id != accession_id for row in rows):
                continue
            if rows[-1].result_status != "VOID":
                outstanding.append(rid)
        if outstanding:
            return _err(
                "RESULTS_OUTSTANDING",
                f"Accession {accession_id} still has an open lab result ({', '.join(outstanding)}); "
                f"every lab_result_id of this accession must reach a VOID version "
                f"(prepare_lab_result_void) before the accession is retired. Accepted values for "
                f"accession_id are accessions with no open result.",
                "accession_id",
            )
        acc.status = "VOIDED"
        return self._accession_out(acc)

    # ---------------- measurements ----------------
    @tool
    def record_measurement(
        self,
        accession_id: str,
        analyte: Literal["SCC", "BUTTERFAT", "PROTEIN", "ANTIBIOTIC"],
        method_code: str,
        instrument_id: str,
        analyst_id: str,
        run_started_at: DateTimeStr,
        run_completed_at: DateTimeStr,
        reported_value: str,
    ) -> dict:
        """Record one analyte reading on an accepted accession.

        The method code and instrument must both belong to the measurement's analyte, the analyst
        must be authorised for it, and run_started_at must be at or after accession_at with
        run_completed_at at or after run_started_at and not after the current time. An existing
        CURRENT measurement for the same analyte is marked SUPERSEDED. Nothing is exported.

        Args:
            accession_id: Accepted accession the reading belongs to; from list_accessions.
            analyte: SCC, BUTTERFAT, PROTEIN or ANTIBIOTIC.
            method_code: Method catalogue code whose analyte matches; from list_lab_reference.
            instrument_id: Instrument whose analyte matches; from list_lab_reference.
            analyst_id: Analyst authorised for this analyte; from list_lab_reference.
            run_started_at: Timezone-aware instant the run started; at or after accession_at.
            run_completed_at: Timezone-aware instant the run finished; at or after run_started_at and
                not after the current time.
            reported_value: SCC whole cells/mL as digits (e.g. 182000); BUTTERFAT and PROTEIN percent
                0-100 with at most two decimals (e.g. 3.82); ANTIBIOTIC one of NEGATIVE, POSITIVE,
                INCONCLUSIVE. Values needing rounding are refused, never rounded.

        Returns:
            The new measurement record with status CURRENT.
        """
        if not isinstance(accession_id, str) or not accession_id.strip():
            return _err("INVALID_ARGUMENT", "accession_id must be a non-empty string.", "accession_id")
        if analyte not in ANALYTES:
            return _err(
                "INVALID_ARGUMENT",
                "analyte must be one of SCC, BUTTERFAT, PROTEIN, ANTIBIOTIC.",
                "analyte",
            )
        for field_name, value in (
            ("method_code", method_code),
            ("instrument_id", instrument_id),
            ("analyst_id", analyst_id),
        ):
            if not isinstance(value, str) or not value.strip():
                return _err("INVALID_ARGUMENT", f"{field_name} must be a non-empty string.", field_name)
        if _parse_instant(run_started_at) is None:
            return _err(
                "INVALID_ARGUMENT",
                "run_started_at must be a timezone-aware ISO 8601 instant.",
                "run_started_at",
            )
        if _parse_instant(run_completed_at) is None:
            return _err(
                "INVALID_ARGUMENT",
                "run_completed_at must be a timezone-aware ISO 8601 instant.",
                "run_completed_at",
            )
        if not isinstance(reported_value, str):
            return _err(
                "INVALID_ARGUMENT",
                "reported_value must be a string in contract units.",
                "reported_value",
            )

        acc = self.config.accessions.get(accession_id)
        if acc is None:
            return _err("NOT_FOUND", f"Accession {accession_id} is not held.", "accession_id")
        if acc.status != "ACCEPTED_FOR_TESTING":
            return _err(
                "INVALID_STATE",
                f"Accession {accession_id} has status {acc.status}; only an ACCEPTED_FOR_TESTING "
                f"accession can carry measurements.",
                "accession_id",
            )

        method = self.config.methods.get(method_code)
        if method is None:
            return _err(
                "UNKNOWN_METHOD",
                f"method_code {method_code!r} is not in the method catalogue; use list_lab_reference.",
                "method_code",
            )
        if method.analyte != analyte:
            return _err(
                "METHOD_MISMATCH",
                f"Method {method_code} reports {method.analyte}, not {analyte}.",
                "method_code",
            )
        instrument = self.config.instruments.get(instrument_id)
        if instrument is None:
            return _err(
                "UNKNOWN_INSTRUMENT",
                f"instrument_id {instrument_id!r} is not in the instrument registry; use list_lab_reference.",
                "instrument_id",
            )
        if instrument.analyte != analyte:
            return _err(
                "INSTRUMENT_MISMATCH",
                f"Instrument {instrument_id} is registered for {instrument.analyte}, not {analyte}.",
                "instrument_id",
            )
        analyst = self.config.analysts.get(analyst_id)
        if analyst is None:
            return _err(
                "UNKNOWN_ANALYST",
                f"analyst_id {analyst_id!r} is not on the roster; use list_lab_reference.",
                "analyst_id",
            )
        if analyte not in list(analyst.authorised_analytes):
            return _err(
                "UNAUTHORISED_ANALYTE",
                f"Analyst {analyst_id} is not authorised for {analyte}.",
                "analyst_id",
            )

        started = _parse_instant(run_started_at)
        completed = _parse_instant(run_completed_at)
        now = self._now()
        if now is None:
            return _err("INVALID_STATE", "current_time is not a valid instant.", "current_time")
        booked = _parse_instant(acc.accession_at)
        if booked is not None and started < booked:
            return _err(
                "INVALID_TIMESTAMP",
                f"run_started_at {run_started_at} precedes the accession time {acc.accession_at}.",
                "run_started_at",
            )
        if completed < started:
            return _err(
                "INVALID_TIMESTAMP",
                f"run_completed_at {run_completed_at} precedes run_started_at {run_started_at}.",
                "run_completed_at",
            )
        if completed > now:
            return _err(
                "INVALID_TIMESTAMP",
                f"run_completed_at {run_completed_at} is later than the current time "
                f"{self.config.current_time}.",
                "run_completed_at",
            )

        if analyte == "SCC":
            if not _SCC_RE.match(reported_value):
                return _err(
                    "INVALID_VALUE",
                    f"reported_value {reported_value!r} for SCC must be whole cells/mL written as digits.",
                    "reported_value",
                )
        elif analyte in ("BUTTERFAT", "PROTEIN"):
            if not _PCT_RE.match(reported_value):
                return _err(
                    "INVALID_VALUE",
                    f"reported_value {reported_value!r} for {analyte} must be a percent 0-100 with at most "
                    f"two decimals.",
                    "reported_value",
                )
            try:
                percent = Decimal(reported_value)
            except InvalidOperation:
                return _err(
                    "INVALID_VALUE",
                    f"reported_value {reported_value!r} is not a decimal percent.",
                    "reported_value",
                )
            if percent < 0 or percent > 100:
                return _err(
                    "INVALID_VALUE",
                    f"reported_value {reported_value!r} for {analyte} must lie between 0 and 100 percent.",
                    "reported_value",
                )
        else:
            if reported_value not in ANTIBIOTIC_TOKENS:
                return _err(
                    "INVALID_VALUE",
                    f"reported_value {reported_value!r} for ANTIBIOTIC must be NEGATIVE, POSITIVE or "
                    f"INCONCLUSIVE.",
                    "reported_value",
                )

        for existing in self.config.measurements.values():
            if (
                existing.accession_id == accession_id
                and existing.analyte == analyte
                and existing.status == "CURRENT"
            ):
                existing.status = "SUPERSEDED"

        measurement_id = self._next_id(self.config.measurements, "MS-")
        measurement = TestMeasurement(
            measurement_id=measurement_id,
            accession_id=accession_id,
            analyte=analyte,
            method_code=method_code,
            instrument_id=instrument_id,
            analyst_id=analyst_id,
            run_started_at=run_started_at,
            run_completed_at=run_completed_at,
            reported_value=reported_value,
            status="CURRENT",
        )
        self.config.measurements[measurement_id] = measurement
        return self._measurement_out(measurement)

    @tool
    def void_measurement(self, measurement_id: str) -> dict:
        """Retire a mis-entered reading before anything based on it has been published.

        The measurement must be CURRENT and no lab result version of its accession may have been
        exported to any recipient; once evidence is published, supersede the value with
        record_measurement and publish a CORRECTED version instead.

        Args:
            measurement_id: Measurement to retire; from list_accessions.

        Returns:
            The measurement record with status VOID; the row stays visible in list_accessions.
        """
        if not isinstance(measurement_id, str) or not measurement_id.strip():
            return _err("INVALID_ARGUMENT", "measurement_id must be a non-empty string.", "measurement_id")
        measurement = self.config.measurements.get(measurement_id)
        if measurement is None:
            return _err("NOT_FOUND", f"Measurement {measurement_id} is not held.", "measurement_id")
        if measurement.status != "CURRENT":
            return _err(
                "INVALID_STATE",
                f"Measurement {measurement_id} has status {measurement.status}; only a CURRENT "
                f"measurement can be voided.",
                "measurement_id",
            )
        exported = any(
            res.accession_id == measurement.accession_id and len(res.exports) > 0
            for res in self.config.lab_results.values()
        )
        if exported:
            return _err(
                "INVALID_STATE",
                f"Measurement {measurement_id} belongs to an accession whose result has already been exported.",
                "measurement_id",
            )
        measurement.status = "VOID"
        return self._measurement_out(measurement)

    # ---------------- lab results ----------------
    @tool
    def create_lab_result(
        self,
        accession_id: str,
        sample_order_version: int,
        tested_at: DateTimeStr,
    ) -> dict:
        """Assemble a new unsent FINAL version 1 lab result from an accession's current measurements.

        The accession must be ACCEPTED_FOR_TESTING and not already the subject of a current
        (non-VOID) result; the cited order version must be held, current and SUBMITTED with the same
        farm, sample type and receipt identity the accession copied. All four analytes need a
        CURRENT measurement, and tested_at must not precede collected_at, accession_at or any
        current run_completed_at, nor exceed the current time. Nothing is sent.

        Args:
            accession_id: Accepted accession whose current measurements become the result;
                from list_accessions.
            sample_order_version: Order version the result cites; must be the current SUBMITTED
                version of the accession's sample_order_id.
            tested_at: Timezone-aware instant of analysis; at or after collected_at, accession_at and
                every current run_completed_at, and not after the current time.

        Returns:
            The pending FINAL version 1 record with an empty exports list; export it with
            export_lab_result to PLANT-CON-01 and COOP-PEQ-01.
        """
        if not isinstance(accession_id, str) or not accession_id.strip():
            return _err("INVALID_ARGUMENT", "accession_id must be a non-empty string.", "accession_id")
        if not _is_int(sample_order_version) or sample_order_version < 1:
            return _err(
                "INVALID_ARGUMENT",
                "sample_order_version must be an integer of at least 1.",
                "sample_order_version",
            )
        if _parse_instant(tested_at) is None:
            return _err(
                "INVALID_ARGUMENT",
                "tested_at must be a timezone-aware ISO 8601 instant such as 2026-07-21T10:12:00-04:00.",
                "tested_at",
            )

        acc = self.config.accessions.get(accession_id)
        if acc is None:
            return _err("NOT_FOUND", f"Accession {accession_id} is not held.", "accession_id")
        if acc.status != "ACCEPTED_FOR_TESTING":
            return _err(
                "INVALID_STATE",
                f"Accession {accession_id} has status {acc.status}; no result can be assembled from it.",
                "accession_id",
            )

        for rid in sorted({r.lab_result_id for r in self.config.lab_results.values()}):
            rows = self._result_rows(rid)
            if not rows or rows[0].accession_id != accession_id:
                continue
            if rows[-1].result_status != "VOID":
                return _err(
                    "RESULT_EXISTS",
                    f"Accession {accession_id} is already the subject of open lab result {rid}; record new "
                    f"measurements and prepare a CORRECTED version, or void that result first.",
                    "accession_id",
                )

        order = self._order_by_key(acc.sample_order_id, sample_order_version)
        if order is None:
            return _err(
                "ORDER_NOT_FOUND",
                f"Sample order {acc.sample_order_id} version {sample_order_version} is not held.",
                "sample_order_version",
            )
        if order.order_status == "CANCELLED":
            return _err(
                "ORDER_CANCELLED",
                f"Sample order {acc.sample_order_id} version {sample_order_version} is CANCELLED and cannot "
                f"authorise a result.",
                "sample_order_version",
            )
        if not self._is_current_order(order) or order.order_status != "SUBMITTED":
            return _err(
                "ORDER_NOT_CURRENT",
                f"Sample order {acc.sample_order_id} version {sample_order_version} is not the current "
                f"SUBMITTED version.",
                "sample_order_version",
            )
        for field_name in (
            "farm_id",
            "sample_type",
            "delivery_receipt_id",
            "delivery_receipt_version",
        ):
            if getattr(order, field_name) != getattr(acc, field_name):
                return _err(
                    "IDENTITY_MISMATCH",
                    f"Order version {sample_order_version} has {field_name} "
                    f"{getattr(order, field_name)!r} but accession {accession_id} copied "
                    f"{getattr(acc, field_name)!r}; the creamery must issue a new sample_order_id for a "
                    f"changed sample identity.",
                    "sample_order_version",
                )

        values, missing = self._panel(accession_id)
        if missing:
            return _err(
                "INCOMPLETE_PANEL",
                f"Accession {accession_id} has no current measurement for {', '.join(missing)}.",
                "accession_id",
            )

        now = self._now()
        if now is None:
            return _err("INVALID_STATE", "current_time is not a valid instant.", "current_time")
        tested = _parse_instant(tested_at)
        if tested > now:
            return _err(
                "INVALID_TIMESTAMP",
                f"tested_at {tested_at} is later than the current time {self.config.current_time}.",
                "tested_at",
            )
        collected = _parse_instant(order.collected_at)
        if collected is not None and tested < collected:
            return _err(
                "INVALID_TIMESTAMP",
                f"tested_at {tested_at} precedes the order's collected_at {order.collected_at}.",
                "tested_at",
            )
        booked = _parse_instant(acc.accession_at)
        if booked is not None and tested < booked:
            return _err(
                "INVALID_TIMESTAMP",
                f"tested_at {tested_at} precedes the accession time {acc.accession_at}.",
                "tested_at",
            )
        for analyte in ANALYTES:
            row = self._current_measurement(accession_id, analyte)
            completed = _parse_instant(row.run_completed_at)
            if completed is not None and tested < completed:
                return _err(
                    "INVALID_TIMESTAMP",
                    f"tested_at {tested_at} precedes the {analyte} run_completed_at {row.run_completed_at}.",
                    "tested_at",
                )

        fields = self._panel_fields(values)
        lab_result_id = self._next_id(self.config.lab_results, "LR-")
        result = LabResult(
            lab_result_id=lab_result_id,
            version=1,
            sample_order_id=acc.sample_order_id,
            sample_order_version=sample_order_version,
            sample_id=acc.sample_id,
            farm_id=order.farm_id,
            creamery_id=order.creamery_id,
            delivery_receipt_id=order.delivery_receipt_id,
            delivery_receipt_version=order.delivery_receipt_version,
            lab_id="LAB-KEY-01",
            tested_at=tested_at,
            somatic_cell_count=fields["somatic_cell_count"],
            butterfat_pct=fields["butterfat_pct"],
            protein_pct=fields["protein_pct"],
            antibiotic_residue=fields["antibiotic_residue"],
            result_status="FINAL",
            accession_id=accession_id,
            exports=[],
        )
        self.config.lab_results[f"{lab_result_id}@1"] = result
        return self._result_out(result)

    @tool
    def prepare_lab_result_correction(self, lab_result_id: str) -> dict:
        """Assemble the next version of a published result as CORRECTED from current measurements.

        The highest version of the lab_result_id must not be VOID and must have been exported to at
        least one recipient; the accession must not be VOIDED, every analyte needs a CURRENT
        measurement, and at least one of the four values must differ from the predecessor. Identity
        fields and tested_at are re-emitted unchanged. Nothing is sent.

        Args:
            lab_result_id: Published result to correct; from list_lab_results.

        Returns:
            The pending CORRECTED version with an empty exports list; publish it to each recipient
            with export_lab_result.
        """
        if not isinstance(lab_result_id, str) or not lab_result_id.strip():
            return _err("INVALID_ARGUMENT", "lab_result_id must be a non-empty string.", "lab_result_id")
        rows = self._result_rows(lab_result_id)
        if not rows:
            return _err("NOT_FOUND", f"Lab result {lab_result_id} is not held.", "lab_result_id")
        predecessor = rows[-1]
        if predecessor.result_status == "VOID":
            return _err(
                "TERMINAL_RESULT",
                f"Lab result {lab_result_id} is already void at version {predecessor.version}; later evidence "
                f"needs a new lab_result_id from create_lab_result.",
                "lab_result_id",
            )
        if not predecessor.exports:
            return _err(
                "UNSENT_VERSION",
                f"Version {predecessor.version} of {lab_result_id} has not been exported to any recipient; "
                f"discard it with discard_lab_result_version and assemble again instead of correcting.",
                "lab_result_id",
            )
        acc = self.config.accessions.get(predecessor.accession_id)
        if acc is None:
            return _err(
                "NOT_FOUND",
                f"Accession {predecessor.accession_id} of lab result {lab_result_id} is not held.",
                "lab_result_id",
            )
        if acc.status == "VOIDED":
            return _err(
                "INVALID_STATE",
                f"Accession {acc.accession_id} is VOIDED; no correction can be assembled from it.",
                "lab_result_id",
            )
        values, missing = self._panel(acc.accession_id)
        if missing:
            return _err(
                "INCOMPLETE_PANEL",
                f"Accession {acc.accession_id} has no current measurement for {', '.join(missing)}.",
                "lab_result_id",
            )
        if self._panel_matches(predecessor, acc.accession_id):
            return _err(
                "NO_CHANGE",
                f"Current measurements equal lab result {lab_result_id} version {predecessor.version}; "
                f"record a new measurement before correcting.",
                "lab_result_id",
            )

        fields = self._panel_fields(values)
        version = predecessor.version + 1
        result = LabResult(
            lab_result_id=lab_result_id,
            version=version,
            sample_order_id=predecessor.sample_order_id,
            sample_order_version=predecessor.sample_order_version,
            sample_id=predecessor.sample_id,
            farm_id=predecessor.farm_id,
            creamery_id=predecessor.creamery_id,
            delivery_receipt_id=predecessor.delivery_receipt_id,
            delivery_receipt_version=predecessor.delivery_receipt_version,
            lab_id=predecessor.lab_id,
            tested_at=predecessor.tested_at,
            somatic_cell_count=fields["somatic_cell_count"],
            butterfat_pct=fields["butterfat_pct"],
            protein_pct=fields["protein_pct"],
            antibiotic_residue=fields["antibiotic_residue"],
            result_status="CORRECTED",
            accession_id=predecessor.accession_id,
            exports=[],
        )
        self.config.lab_results[f"{lab_result_id}@{version}"] = result
        return self._result_out(result)

    @tool
    def prepare_lab_result_void(self, lab_result_id: str) -> dict:
        """Assemble the next version of a published result as VOID, retracting its reported values.

        The highest version of the lab_result_id must not already be VOID and must have been
        exported to at least one recipient; an unsent version is discarded instead of voided. The
        new version repeats every wire value, including the four reported analyte values and
        tested_at, unchanged, because a VOID retracts values rather than inventing them. From then on
        the lab_result_id is terminal and later evidence needs a new lab_result_id from
        create_lab_result. Nothing is sent until export_lab_result.

        Args:
            lab_result_id: Published result to retire; from list_lab_results.

        Returns:
            The pending VOID version with is_current false and an empty exports list; publish it to
            each recipient with export_lab_result.
        """
        if not isinstance(lab_result_id, str) or not lab_result_id.strip():
            return _err("INVALID_ARGUMENT", "lab_result_id must be a non-empty string.", "lab_result_id")
        rows = self._result_rows(lab_result_id)
        if not rows:
            return _err("NOT_FOUND", f"Lab result {lab_result_id} is not held.", "lab_result_id")
        predecessor = rows[-1]
        if predecessor.result_status == "VOID":
            return _err(
                "TERMINAL_RESULT",
                f"Lab result {lab_result_id} is already void at version {predecessor.version}.",
                "lab_result_id",
            )
        if not predecessor.exports:
            return _err(
                "UNSENT_VERSION",
                f"Version {predecessor.version} of {lab_result_id} has not been exported to any recipient; "
                f"discard it with discard_lab_result_version instead of voiding.",
                "lab_result_id",
            )
        version = predecessor.version + 1
        result = LabResult(
            lab_result_id=lab_result_id,
            version=version,
            sample_order_id=predecessor.sample_order_id,
            sample_order_version=predecessor.sample_order_version,
            sample_id=predecessor.sample_id,
            farm_id=predecessor.farm_id,
            creamery_id=predecessor.creamery_id,
            delivery_receipt_id=predecessor.delivery_receipt_id,
            delivery_receipt_version=predecessor.delivery_receipt_version,
            lab_id=predecessor.lab_id,
            tested_at=predecessor.tested_at,
            somatic_cell_count=predecessor.somatic_cell_count,
            butterfat_pct=predecessor.butterfat_pct,
            protein_pct=predecessor.protein_pct,
            antibiotic_residue=predecessor.antibiotic_residue,
            result_status="VOID",
            accession_id=predecessor.accession_id,
            exports=[],
        )
        self.config.lab_results[f"{lab_result_id}@{version}"] = result
        return self._result_out(result)

    @tool
    def discard_lab_result_version(self, lab_result_id: str, version: int) -> dict:
        """Throw away an assembled version that no recipient has received.

        The version must exist for the lab_result_id, have an empty exports list and be the highest
        version of that business ID. Versions already exported to any recipient cannot be discarded;
        supersede them with a CORRECTED version or retire them with a VOID version.

        Args:
            lab_result_id: Result whose unsent version is discarded; from list_lab_results.
            version: Version to delete; must be the highest version and must have no exports.

        Returns:
            lab_result_id, discarded_version and current_version (the highest remaining version, or
            null when no version of the business ID remains).
        """
        if not isinstance(lab_result_id, str) or not lab_result_id.strip():
            return _err("INVALID_ARGUMENT", "lab_result_id must be a non-empty string.", "lab_result_id")
        if not _is_int(version) or version < 1:
            return _err("INVALID_ARGUMENT", "version must be an integer of at least 1.", "version")
        rows = self._result_rows(lab_result_id)
        if not rows:
            return _err("NOT_FOUND", f"Lab result {lab_result_id} is not held.", "lab_result_id")
        result = self.config.lab_results.get(f"{lab_result_id}@{version}")
        if result is None:
            return _err(
                "NOT_FOUND", f"Lab result {lab_result_id} version {version} is not held.", "version"
            )
        if rows[-1].version != version:
            return _err(
                "INVALID_STATE",
                f"Version {version} of {lab_result_id} is not the highest version "
                f"({rows[-1].version}); only the highest version can be discarded.",
                "version",
            )
        if result.exports:
            recipients = ", ".join(e.recipient_id for e in result.exports)
            return _err(
                "INVALID_STATE",
                f"Version {version} of {lab_result_id} has already been exported to {recipients} and cannot be "
                f"discarded.",
                "version",
            )
        del self.config.lab_results[f"{lab_result_id}@{version}"]
        remaining = self._result_rows(lab_result_id)
        return {
            "lab_result_id": lab_result_id,
            "discarded_version": version,
            "current_version": remaining[-1].version if remaining else None,
        }

    @tool
    def export_lab_result(self, lab_result_id: str, version: int, recipient_id: str) -> dict:
        """Publish one assembled version of a lab result to Conestoga Creamery or Pequea Milk Cooperative.

        Each recipient receives versions in order: a version above 1 is refused until the immediately
        preceding version has reached that recipient. Exporting the highest FINAL or CORRECTED version
        re-validates it — its four values must still equal the accession's current measurements
        (STALE_RESULT otherwise) and the cited order must not be CANCELLED. A VOID version is exempt
        from both checks and is always publishable, because it retracts already-reported values. A
        repeat export of the same version to the same recipient is refused without writing.

        Args:
            lab_result_id: Result to publish; from create_lab_result, prepare_lab_result_correction,
                prepare_lab_result_void or list_lab_results.
            version: Exact version to publish; predecessors must already have gone to that recipient.
            recipient_id: PLANT-CON-01 for Conestoga Creamery or COOP-PEQ-01 for Pequea Milk
                Cooperative; routing only and never part of the payload.

        Returns:
            The sixteen-key lab-result wire payload, byte-identical for both recipients; export time
            and recipient stay outside it.
        """
        if not isinstance(lab_result_id, str) or not lab_result_id.strip():
            return _err("INVALID_ARGUMENT", "lab_result_id must be a non-empty string.", "lab_result_id")
        if not _is_int(version) or version < 1:
            return _err("INVALID_ARGUMENT", "version must be an integer of at least 1.", "version")
        if not isinstance(recipient_id, str) or recipient_id not in ("PLANT-CON-01", "COOP-PEQ-01"):
            return _err(
                "INVALID_RECIPIENT",
                f"recipient_id {recipient_id!r} is not a lab-result recipient; accepted values are "
                f"PLANT-CON-01 and COOP-PEQ-01.",
                "recipient_id",
            )
        rows = self._result_rows(lab_result_id)
        if not rows:
            return _err("NOT_FOUND", f"Lab result {lab_result_id} is not held.", "lab_result_id")
        result = self.config.lab_results.get(f"{lab_result_id}@{version}")
        if result is None:
            return _err(
                "NOT_FOUND", f"Lab result {lab_result_id} version {version} is not held.", "version"
            )
        for export in result.exports:
            if export.recipient_id == recipient_id:
                return _err(
                    "DUPLICATE_EXPORT",
                    f"Version {version} of {lab_result_id} has already been exported to {recipient_id}.",
                    "version",
                )
        if version > 1:
            predecessor = self.config.lab_results.get(f"{lab_result_id}@{version - 1}")
            if predecessor is None or not any(
                e.recipient_id == recipient_id for e in predecessor.exports
            ):
                return _err(
                    "PREDECESSOR_NOT_EXPORTED",
                    f"Version {version} of {lab_result_id} cannot go to {recipient_id} before version "
                    f"{version - 1} has.",
                    "version",
                )
        if rows[-1].version == version and result.result_status != "VOID":
            order_rows = self._order_rows(result.sample_order_id)
            if order_rows and order_rows[-1].order_status == "CANCELLED":
                return _err(
                    "ORDER_CANCELLED",
                    f"Sample order {result.sample_order_id} version {order_rows[-1].version} is CANCELLED; "
                    f"version {version} of {lab_result_id} cannot be published.",
                    "lab_result_id",
                )
            if not self._panel_matches(result, result.accession_id):
                return _err(
                    "STALE_RESULT",
                    f"Version {version} of {lab_result_id} no longer matches the accession's current "
                    f"measurements; discard it with discard_lab_result_version and assemble again.",
                    "lab_result_id",
                )
        result.exports.append(
            ExportRecord(recipient_id=recipient_id, exported_at=self.config.current_time)
        )
        return self._wire_payload(result)

    @tool
    def list_lab_results(
        self,
        lab_result_id: Optional[str] = None,
        accession_id: Optional[str] = None,
        limit: Optional[int] = 50,
        offset: Optional[int] = 0,
    ) -> dict:
        """Read back every lab-result version with all wire values and each recipient's export state.

        Results are ordered by lab_result_id then version ascending and carry is_current (highest
        version and not VOID) and stale (a FINAL or CORRECTED version whose four values no longer
        equal the accession's current measurements). Filters combine. Pure read.

        Args:
            lab_result_id: Optional result business ID; omit to list all results.
            accession_id: Optional accession ID to list every result assembled from that sample.
            limit: Maximum rows returned; default 50, maximum 200.
            offset: Rows to skip; default 0.

        Returns:
            items (wire values plus accession_id, exports, is_current and stale), total matching
            versions before paging, and the limit and offset applied.
        """
        limit, offset, error = self._paging(limit, offset)
        if error is not None:
            return error
        for field_name, value in (("lab_result_id", lab_result_id), ("accession_id", accession_id)):
            if value is not None and (not isinstance(value, str) or not value.strip()):
                return _err("INVALID_ARGUMENT", f"{field_name} must be a non-empty string.", field_name)
        rows = list(self.config.lab_results.values())
        if lab_result_id is not None:
            rows = [r for r in rows if r.lab_result_id == lab_result_id]
        if accession_id is not None:
            rows = [r for r in rows if r.accession_id == accession_id]
        rows.sort(key=lambda r: (r.lab_result_id, r.version))
        page = rows[offset: offset + limit]
        return {
            "items": [self._result_out(r) for r in page],
            "total": len(rows),
            "limit": limit,
            "offset": offset,
        }

    @tool
    def list_lab_reference(self) -> dict:
        """Return the seeded reference rows needed before any wire can be handled.

        Pure read of static data: shared facility IDs (valid values for farm_id, creamery_id, lab_id
        and recipient_id), the four-analyte panel with the wire field and unit each feeds, the method
        catalogue, and the instruments and analysts whose registrations gate record_measurement.

        Returns:
            facilities, analytes, methods, instruments and analysts arrays; no paging.
        """
        analytes = [
            {
                "analyte": "SCC",
                "wire_field": "somatic_cell_count",
                "unit": "cells/mL",
                "value_format": "whole-number digits",
            },
            {
                "analyte": "BUTTERFAT",
                "wire_field": "butterfat_pct",
                "unit": "percent",
                "value_format": "0-100 with at most two decimals",
            },
            {
                "analyte": "PROTEIN",
                "wire_field": "protein_pct",
                "unit": "percent",
                "value_format": "0-100 with at most two decimals",
            },
            {
                "analyte": "ANTIBIOTIC",
                "wire_field": "antibiotic_residue",
                "unit": "token",
                "value_format": "NEGATIVE | POSITIVE | INCONCLUSIVE",
            },
        ]
        facilities = sorted(self.config.facilities.values(), key=lambda f: f.facility_id)
        methods = sorted(self.config.methods.values(), key=lambda m: m.method_code)
        instruments = sorted(self.config.instruments.values(), key=lambda i: i.instrument_id)
        analysts = sorted(self.config.analysts.values(), key=lambda a: a.analyst_id)
        return {
            "facilities": [
                {"facility_id": f.facility_id, "kind": f.kind, "name": f.name} for f in facilities
            ],
            "analytes": analytes,
            "methods": [
                {
                    "method_code": m.method_code,
                    "name": m.name,
                    "analyte": m.analyte,
                    "unit": m.unit,
                }
                for m in methods
            ],
            "instruments": [
                {"instrument_id": i.instrument_id, "name": i.name, "analyte": i.analyte}
                for i in instruments
            ],
            "analysts": [
                {
                    "analyst_id": a.analyst_id,
                    "name": a.name,
                    "authorised_analytes": list(a.authorised_analytes),
                }
                for a in analysts
            ],
        }


TOOL_CLASS = KeystoneMilkLab
