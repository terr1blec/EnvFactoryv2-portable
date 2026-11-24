"""Riverton Pet Pharmacy (PHM-118) — Boulder, Colorado retail veterinary pharmacy.

The pharmacist-in-charge receives versioned prescription wires from Cascade Animal
Hospital (SP-002), fills them against pharmacy-owned stock lots, and exports versioned
dispensing confirmations carrying lot number and expiration date back to the hospital.
"""

import copy
import re
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Dict, List, Literal, Optional
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field, model_validator

from src.utils.decorator import tool

DENVER = ZoneInfo("America/Denver")
CENT = Decimal("0.0001")
DOSE_PATTERN = re.compile(r"^\s*([0-9]+(?:\.[0-9]+)?)\s*mg\s*/\s*kg\s*$", re.IGNORECASE)

PRESCRIPTION_WIRE_KEYS = [
    "prescription_id",
    "revision",
    "supersedes_revision",
    "status",
    "patient_id",
    "patient_name",
    "species",
    "weight_kg",
    "owner_id",
    "prescriber_id",
    "prescriber_name",
    "drug_code",
    "drug_name",
    "dose",
    "route",
    "frequency",
    "quantity",
    "quantity_unit",
    "refills",
    "instructions",
    "prescribed_at",
]

DISPENSING_WIRE_KEYS = [
    "dispensing_id",
    "revision",
    "supersedes_revision",
    "status",
    "prescription_id",
    "prescription_revision",
    "patient_id",
    "drug_code",
    "quantity_dispensed",
    "quantity_unit",
    "lot_number",
    "expiration_date",
    "dispensed_at",
    "pharmacist",
]

TERMINAL_STATUSES = ("VOID", "WITHDRAWN", "CANCELLED")


# --------------------------------------------------------------------------- #
# helpers
# --------------------------------------------------------------------------- #
def _err(code: str, message: str, field: Optional[str] = None) -> dict:
    payload: Dict[str, str] = {"code": code, "message": message}
    if field is not None:
        payload["field"] = field
    return {"success": False, "error": payload}


def _dec(value) -> Decimal:
    if isinstance(value, bool):
        raise ValueError("boolean is not a number")
    if isinstance(value, Decimal):
        return value
    if isinstance(value, int):
        return Decimal(value)
    if isinstance(value, float):
        if value != value or value in (float("inf"), float("-inf")):
            raise ValueError("not finite")
        return Decimal(repr(value))
    if isinstance(value, str):
        return Decimal(value.strip())
    raise ValueError("not a number")


def _to_float(value: Decimal) -> float:
    return float(value.quantize(CENT, rounding=ROUND_HALF_UP))


def _req_str(value, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} must be a non-empty string")
    return value


def _req_int(value, field: str, minimum: Optional[int] = None) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{field} must be an integer")
    if minimum is not None and value < minimum:
        raise ValueError(f"{field} must be at least {minimum}")
    return value


def _req_number(value, field: str) -> Decimal:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{field} must be a number")
    try:
        parsed = _dec(value)
    except (ValueError, InvalidOperation):
        raise ValueError(f"{field} must be a finite number")
    if not parsed.is_finite():
        raise ValueError(f"{field} must be a finite number")
    return parsed


def _iso(value: str) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise ValueError("timestamp must be a non-empty ISO 8601 string")
    text = value.strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    parsed = datetime.fromisoformat(text)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _canon(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _denver_date(dt: datetime) -> date:
    return dt.astimezone(DENVER).date()


def _parse_date(value: str) -> date:
    if not isinstance(value, str):
        raise ValueError("date must be a string")
    return date.fromisoformat(value.strip())


def _add_year(value: date) -> date:
    try:
        return value.replace(year=value.year + 1)
    except ValueError:
        return value.replace(year=value.year + 1, month=2, day=28)


def _prescription_wire(row: dict) -> dict:
    return {key: row.get(key) for key in PRESCRIPTION_WIRE_KEYS}


def _dispensing_wire(row: dict) -> dict:
    return {key: row.get(key) for key in DISPENSING_WIRE_KEYS}


# --------------------------------------------------------------------------- #
# seed reference data
# --------------------------------------------------------------------------- #
def _default_drug_catalog() -> "Dict[str, DrugCatalog]":
    rows = [
        DrugCatalog(
            drug_code="CARPROFEN",
            display_name="Carprofen 50 mg/mL injectable",
            strength_mg_per_ml=50.0,
            dosage_form="injectable solution",
            unit="mL",
            routes=["SC", "IV", "oral"],
        ),
        DrugCatalog(
            drug_code="AMOXI",
            display_name="Amoxicillin 50 mg/mL oral suspension",
            strength_mg_per_ml=50.0,
            dosage_form="oral suspension",
            unit="mL",
            routes=["oral"],
        ),
    ]
    return {row.drug_code: row for row in rows}


def _default_drug_lots() -> "Dict[str, DrugLot]":
    rows = [
        DrugLot(
            lot_number="CP-260714",
            drug_code="CARPROFEN",
            drug_name="Carprofen 50 mg/mL injectable",
            strength_mg_per_ml=50.0,
            dosage_form="injectable solution",
            expiration_date="2027-06-30",
            quantity_on_hand=8.75,
            quantity_unit="mL",
        ),
        DrugLot(
            lot_number="CP-260615",
            drug_code="CARPROFEN",
            drug_name="Carprofen 50 mg/mL injectable",
            strength_mg_per_ml=50.0,
            dosage_form="injectable solution",
            expiration_date="2026-09-30",
            quantity_on_hand=12.0,
            quantity_unit="mL",
        ),
        DrugLot(
            lot_number="AM-260702",
            drug_code="AMOXI",
            drug_name="Amoxicillin 50 mg/mL oral suspension",
            strength_mg_per_ml=50.0,
            dosage_form="oral suspension",
            expiration_date="2027-03-31",
            quantity_on_hand=30.0,
            quantity_unit="mL",
        ),
    ]
    return {row.lot_number: row for row in rows}


def _default_pharmacists() -> "Dict[str, Pharmacist]":
    rows = [
        Pharmacist(
            name="Dr. Nia Okafor",
            license_number="CO-PH-10045",
            role="pharmacist-in-charge",
            active=True,
        ),
        Pharmacist(
            name="Dr. Samuel Reed",
            license_number="CO-PH-10046",
            role="staff pharmacist",
            active=True,
        ),
        Pharmacist(
            name="Dr. Iris Vance",
            license_number="CO-PH-10047",
            role="staff pharmacist",
            active=False,
        ),
    ]
    return {row.name: row for row in rows}


# --------------------------------------------------------------------------- #
# database schema
# --------------------------------------------------------------------------- #
class DrugCatalog(BaseModel):
    drug_code: str = Field(description="Shared drug code such as CARPROFEN or AMOXI.")
    display_name: str = Field(description="Pharmacy display name for the product.")
    strength_mg_per_ml: float = Field(
        description="Concentration in mg/mL used for liquid dose arithmetic.", gt=0
    )
    dosage_form: str = Field(description="Dosage form, e.g. injectable solution or oral suspension.")
    unit: str = Field(description="Dispensing unit, e.g. mL.")
    routes: List[str] = Field(description="Allowed administration routes, e.g. SC, IV, oral.")


class DrugLot(BaseModel):
    lot_number: str = Field(description="Lot identifier used on the dispensing confirmation.")
    drug_code: str = Field(description="Shared drug code this lot stocks.")
    drug_name: str = Field(description="Drug display name for the lot.")
    strength_mg_per_ml: float = Field(description="Concentration in mg/mL.", gt=0)
    dosage_form: str = Field(description="Dosage form of the lot.")
    expiration_date: str = Field(
        description="Plain calendar expiration date evaluated in America/Denver.",
        pattern=r"^\d{4}-\d{2}-\d{2}$",
    )
    quantity_on_hand: float = Field(
        description="Decimal available stock in quantity_unit, decremented by fills.", ge=0
    )
    quantity_unit: str = Field(description="Stock unit, e.g. mL; must match the catalog unit.")


class Pharmacist(BaseModel):
    name: str = Field(description="Exact name used in the wire pharmacist field.")
    license_number: str = Field(description="Colorado license identifier retained for audit.")
    role: str = Field(description="Role such as pharmacist-in-charge or staff pharmacist.")
    active: bool = Field(description="Only active pharmacists may be named on a fill.")


class ReceivedPrescription(BaseModel):
    prescription_id: str = Field(description="Business identifier fixed across revisions.")
    revision: int = Field(description="Starts at 1 for an original and increments by 1.", ge=1)
    supersedes_revision: Optional[int] = Field(
        default=None, description="Null for an original revision, otherwise the prior revision."
    )
    status: Literal["PRESCRIBED", "CANCELLED"] = Field(
        description="PRESCRIBED or CANCELLED; CANCELLED is terminal for the prescription."
    )
    patient_id: str = Field(description="Patient identifier carried on the wire.")
    patient_name: str = Field(description="Patient name carried on the wire.")
    species: str = Field(description="Species code such as DOG.")
    weight_kg: float = Field(description="Patient weight in decimal kilograms.", gt=0)
    owner_id: str = Field(description="Owner identifier carried on the wire.")
    prescriber_id: str = Field(description="Known shared prescriber organization.")
    prescriber_name: str = Field(description="Prescriber name carried on the wire.")
    drug_code: str = Field(description="Shared drug code; must exist in the drug catalog.")
    drug_name: str = Field(description="Drug display name carried on the wire.")
    dose: str = Field(description="Dose string such as 2.2 mg/kg, parsed for the quantity check.")
    route: str = Field(description="Administration route; must be a catalog route for the drug.")
    frequency: str = Field(description="Dosing frequency carried on the wire, e.g. once.")
    quantity: float = Field(description="Prescribed decimal quantity per fill in quantity_unit.", gt=0)
    quantity_unit: str = Field(description="Dispensing unit; must match the catalog unit.")
    refills: int = Field(description="Non-negative number of refills.", ge=0)
    instructions: str = Field(description="Prescriber instructions carried on the wire.")
    prescribed_at: str = Field(description="ISO 8601 UTC issue timestamp carried on the wire.")
    received_at: str = Field(description="Local receipt timestamp; not part of the wire.")


class DispensingRecord(BaseModel):
    dispensing_id: str = Field(description="Pharmacy business ID in the form DSP-<year>-<sequence>.")
    revision: int = Field(description="1 for the original wire revision, incremented per revision.", ge=1)
    supersedes_revision: Optional[int] = Field(
        default=None, description="Null for revision 1, otherwise the prior revision."
    )
    status: Literal["DISPENSED", "PARTIAL", "CANCELLED"] = Field(
        description="DISPENSED, PARTIAL, or CANCELLED (terminal for the remaining balance)."
    )
    prescription_id: str = Field(description="Received prescription business ID named by this record.")
    prescription_revision: int = Field(description="Exact received revision filled.", ge=1)
    patient_id: str = Field(description="Patient ID echoed from the named received revision.")
    drug_code: str = Field(description="Drug code echoed from the named received revision.")
    quantity_dispensed: float = Field(
        description="Cumulative decimal quantity dispensed for the named prescription revision.", gt=0
    )
    quantity_unit: str = Field(description="Unit echoed from the received revision, e.g. mL.")
    lot_number: str = Field(description="Lot used for the latest dispensing increment.")
    expiration_date: str = Field(
        description="Expiration date derived from lot_number.", pattern=r"^\d{4}-\d{2}-\d{2}$"
    )
    dispensed_at: str = Field(description="ISO 8601 UTC time of the latest dispensing increment.")
    pharmacist: str = Field(description="Final evaluating pharmacist; the wire pharmacist value.")
    interpreting_pharmacist: str = Field(
        description="Local initial-interpretation pharmacist; not part of the wire."
    )
    confirmation_sent_at: Optional[str] = Field(
        default=None, description="Local timestamp when this revision was exported; null when unsent."
    )
    counts_against_cap: bool = Field(
        default=True,
        description="True while this record's cumulative quantity consumes the prescription's "
        "authorized quantity; false only on a terminal CANCELLED revision that released a fill "
        "made under an already superseded prescription revision.",
    )
    stock_consumed: Dict[str, float] = Field(
        default_factory=dict,
        description="Local cumulative quantity taken from each stock lot by this record.",
    )


class MainModel(BaseModel):
    current_time: str = Field(
        default="2026-07-20T14:00:00+00:00",
        description="Current instant of this workspace as an ISO 8601 timestamp; runtime-owned.",
    )
    dispensing_seq: int = Field(
        default=0, description="Last issued dispensing sequence number for this pharmacy.", ge=0
    )
    drug_catalog: Dict[str, DrugCatalog] = Field(
        default_factory=_default_drug_catalog, description="Pharmacy product reference by drug code."
    )
    drug_lots: Dict[str, DrugLot] = Field(
        default_factory=_default_drug_lots, description="Pharmacy stock lots by lot number."
    )
    pharmacists: Dict[str, Pharmacist] = Field(
        default_factory=_default_pharmacists, description="Pharmacist roster keyed by exact name."
    )
    received_prescriptions: Dict[str, ReceivedPrescription] = Field(
        default_factory=dict,
        description="Received prescription wires keyed by 'prescription_id#revision'.",
    )
    dispensing_records: Dict[str, DispensingRecord] = Field(
        default_factory=dict,
        description="Dispensing records keyed by 'dispensing_id#revision'.",
    )

    @model_validator(mode="after")
    def check_integrity(self):
        for key, entry in self.drug_catalog.items():
            if key != entry.drug_code:
                raise ValueError(
                    f"drug_catalog[{key!r}] must be keyed by its drug_code, not {entry.drug_code!r}"
                )
        for key, lot in self.drug_lots.items():
            if key != lot.lot_number:
                raise ValueError(f"drug_lots[{key!r}] must be keyed by its lot_number")
            catalog = self.drug_catalog.get(lot.drug_code)
            if catalog is None:
                raise ValueError(
                    f"drug_lots[{key}] carries drug_code={lot.drug_code!r} which is not in the drug "
                    f"catalog; known codes are {sorted(self.drug_catalog)}"
                )
            if lot.quantity_unit != catalog.unit:
                raise ValueError(
                    f"drug_lots[{key}].quantity_unit={lot.quantity_unit!r} must equal the catalog "
                    f"unit {catalog.unit!r} for {lot.drug_code}"
                )
        for key, rx in self.received_prescriptions.items():
            if key != f"{rx.prescription_id}#{rx.revision}":
                raise ValueError(
                    f"received_prescriptions[{key!r}] must be keyed as "
                    f"'{rx.prescription_id}#{rx.revision}'"
                )
            catalog = self.drug_catalog.get(rx.drug_code)
            if catalog is None:
                raise ValueError(
                    f"received_prescriptions[{key}].drug_code={rx.drug_code!r} is not in the drug "
                    f"catalog; known codes are {sorted(self.drug_catalog)}"
                )
            if rx.quantity_unit != catalog.unit:
                raise ValueError(
                    f"received_prescriptions[{key}].quantity_unit={rx.quantity_unit!r} must equal "
                    f"the catalog unit {catalog.unit!r} for {rx.drug_code}"
                )
            if rx.route not in catalog.routes:
                raise ValueError(
                    f"received_prescriptions[{key}].route={rx.route!r} must be one of "
                    f"{catalog.routes} for {rx.drug_code}"
                )
        for key, record in self.dispensing_records.items():
            if key != f"{record.dispensing_id}#{record.revision}":
                raise ValueError(
                    f"dispensing_records[{key!r}] must be keyed as "
                    f"'{record.dispensing_id}#{record.revision}'"
                )
            rx = self.received_prescriptions.get(
                f"{record.prescription_id}#{record.prescription_revision}"
            )
            if rx is None:
                raise ValueError(
                    f"dispensing_records[{key}] names prescription "
                    f"{record.prescription_id} revision {record.prescription_revision}, which has "
                    f"not been received"
                )
            if record.patient_id != rx.patient_id:
                raise ValueError(
                    f"dispensing_records[{key}].patient_id={record.patient_id!r} must equal the "
                    f"named revision's patient_id {rx.patient_id!r}"
                )
            if record.drug_code != rx.drug_code:
                raise ValueError(
                    f"dispensing_records[{key}].drug_code={record.drug_code!r} must equal the "
                    f"named revision's drug_code {rx.drug_code!r}"
                )
            if record.quantity_unit != rx.quantity_unit:
                raise ValueError(
                    f"dispensing_records[{key}].quantity_unit={record.quantity_unit!r} must equal "
                    f"the named revision's unit {rx.quantity_unit!r}"
                )
            lot = self.drug_lots.get(record.lot_number)
            if lot is None:
                raise ValueError(
                    f"dispensing_records[{key}].lot_number={record.lot_number!r} is not a stock "
                    f"lot; known lots are {sorted(self.drug_lots)}"
                )
            if lot.drug_code != record.drug_code:
                raise ValueError(
                    f"dispensing_records[{key}].lot_number={record.lot_number!r} stocks "
                    f"{lot.drug_code}, not {record.drug_code}"
                )
            if lot.expiration_date != record.expiration_date:
                raise ValueError(
                    f"dispensing_records[{key}].expiration_date={record.expiration_date!r} must "
                    f"equal lot {record.lot_number} expiration {lot.expiration_date!r}"
                )
            if record.pharmacist not in self.pharmacists:
                raise ValueError(
                    f"dispensing_records[{key}].pharmacist={record.pharmacist!r} is not on the "
                    f"roster; known names are {sorted(self.pharmacists)}"
                )

        rx_chains: Dict[str, List[ReceivedPrescription]] = {}
        for rx in self.received_prescriptions.values():
            rx_chains.setdefault(rx.prescription_id, []).append(rx)
        for pid, chain in rx_chains.items():
            chain.sort(key=lambda row: row.revision)
            cancelled = False
            for row in chain:
                if row.status == "CANCELLED" and row.revision < 2:
                    raise ValueError(
                        f"received_prescriptions[{pid}#{row.revision}] carries status CANCELLED; "
                        f"an original cancellation is refused, so CANCELLED is accepted only as "
                        f"revision 2 or higher of a chain already held"
                    )
                if cancelled:
                    raise ValueError(
                        f"received_prescriptions[{pid}#{row.revision}] follows a CANCELLED "
                        f"revision; a prescription cancellation is terminal for {pid}"
                    )
                if row.status == "CANCELLED":
                    cancelled = True

        dispensing_chains: Dict[str, List[DispensingRecord]] = {}
        for record in self.dispensing_records.values():
            dispensing_chains.setdefault(record.dispensing_id, []).append(record)
        for did, chain in dispensing_chains.items():
            chain.sort(key=lambda row: row.revision)
            cancelled = False
            for row in chain:
                if cancelled:
                    raise ValueError(
                        f"dispensing_records[{did}#{row.revision}] follows a CANCELLED revision; "
                        f"a dispensing cancellation is terminal for the remaining balance"
                    )
                if row.status == "CANCELLED":
                    cancelled = True
        return self


DATABASE_SCHEMA = [DrugCatalog, DrugLot, Pharmacist, ReceivedPrescription, DispensingRecord, MainModel]


AUTHORING_POLICY = {
    "seed": [
        "/drug_catalog",
        "/drug_lots",
        "/pharmacists",
        "/received_prescriptions",
    ],
    "advance": [],
    "protected": [
        "/received_prescriptions/*/prescription_id",
        "/received_prescriptions/*/revision",
        "/received_prescriptions/*/supersedes_revision",
        "/dispensing_records/*/dispensing_id",
        "/dispensing_records/*/revision",
    ],
    "collections": {
        "/drug_catalog": {"key": "drug_code"},
        "/drug_lots": {"key": "lot_number"},
        "/pharmacists": {"key": "name"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for authored seed/advance edits. Pure; never mutates inputs."""
    catalog = after.get("drug_catalog") or {}
    lots = after.get("drug_lots") or {}
    rxs = after.get("received_prescriptions") or {}
    records = after.get("dispensing_records") or {}
    pharmacists = after.get("pharmacists") or {}

    for key, lot in lots.items():
        code = lot.get("drug_code")
        entry = catalog.get(code)
        if entry is None:
            raise ValueError(
                f"drug_lots[{key}].drug_code={code!r} is not in /drug_catalog; "
                f"use one of {sorted(catalog)}"
            )
        if lot.get("quantity_unit") != entry.get("unit"):
            raise ValueError(
                f"drug_lots[{key}].quantity_unit={lot.get('quantity_unit')!r} must equal the "
                f"catalog unit {entry.get('unit')!r} for {code}"
            )
        if (lot.get("quantity_on_hand") or 0) < 0:
            raise ValueError(
                f"drug_lots[{key}].quantity_on_hand={lot.get('quantity_on_hand')!r} must be >= 0"
            )

    by_pid: Dict[str, List[dict]] = {}
    for key, rx in rxs.items():
        pid, rev = rx.get("prescription_id"), rx.get("revision")
        if key != f"{pid}#{rev}":
            raise ValueError(
                f"received_prescriptions[{key}] must be keyed as '{pid}#{rev}'"
            )
        entry = catalog.get(rx.get("drug_code"))
        if entry is None:
            raise ValueError(
                f"received_prescriptions[{key}].drug_code={rx.get('drug_code')!r} is not in "
                f"/drug_catalog; use one of {sorted(catalog)}"
            )
        if rx.get("quantity_unit") != entry.get("unit"):
            raise ValueError(
                f"received_prescriptions[{key}].quantity_unit={rx.get('quantity_unit')!r} must "
                f"equal the catalog unit {entry.get('unit')!r}"
            )
        if rx.get("route") not in (entry.get("routes") or []):
            raise ValueError(
                f"received_prescriptions[{key}].route={rx.get('route')!r} must be one of "
                f"{entry.get('routes')}"
            )
        by_pid.setdefault(pid, []).append(rx)

    for pid, rows in by_pid.items():
        rows.sort(key=lambda row: row["revision"])
        cancelled = False
        expected = 1
        for row in rows:
            rev = row["revision"]
            if cancelled:
                raise ValueError(
                    f"received_prescriptions[{pid}#{rev}] follows a CANCELLED revision; a sent "
                    f"prescription cancellation is terminal and accepts no further revision"
                )
            if rev != expected:
                raise ValueError(
                    f"received_prescriptions[{pid}#{rev}] breaks the revision chain; "
                    f"expected {pid}#{expected}"
                )
            want = None if rev == 1 else rev - 1
            if row.get("supersedes_revision") != want:
                raise ValueError(
                    f"received_prescriptions[{pid}#{rev}].supersedes_revision="
                    f"{row.get('supersedes_revision')!r} must be {want!r}"
                )
            if row.get("status") == "CANCELLED":
                if rev < 2:
                    raise ValueError(
                        f"received_prescriptions[{pid}#{rev}] carries status CANCELLED; an "
                        f"original cancellation is refused, so CANCELLED requires revision 2 or "
                        f"higher of a chain already held"
                    )
                cancelled = True
            expected += 1

    groups: Dict[str, List[dict]] = {}
    for key, record in records.items():
        did, rev = record.get("dispensing_id"), record.get("revision")
        if key != f"{did}#{rev}":
            raise ValueError(f"dispensing_records[{key}] must be keyed as '{did}#{rev}'")
        rx = rxs.get(f"{record.get('prescription_id')}#{record.get('prescription_revision')}")
        if rx is None:
            raise ValueError(
                f"dispensing_records[{key}] names prescription "
                f"{record.get('prescription_id')} revision "
                f"{record.get('prescription_revision')}, which has not been received"
            )
        if record.get("patient_id") != rx.get("patient_id"):
            raise ValueError(
                f"dispensing_records[{key}].patient_id={record.get('patient_id')!r} must equal "
                f"the named revision's patient_id {rx.get('patient_id')!r}"
            )
        if record.get("drug_code") != rx.get("drug_code"):
            raise ValueError(
                f"dispensing_records[{key}].drug_code={record.get('drug_code')!r} must equal the "
                f"named revision's drug_code {rx.get('drug_code')!r}"
            )
        lot = lots.get(record.get("lot_number"))
        if lot is None:
            raise ValueError(
                f"dispensing_records[{key}].lot_number={record.get('lot_number')!r} is not a "
                f"stock lot; known lots are {sorted(lots)}"
            )
        if lot.get("expiration_date") != record.get("expiration_date"):
            raise ValueError(
                f"dispensing_records[{key}].expiration_date={record.get('expiration_date')!r} "
                f"must equal lot {record.get('lot_number')} expiration "
                f"{lot.get('expiration_date')!r}"
            )
        if record.get("pharmacist") not in pharmacists:
            raise ValueError(
                f"dispensing_records[{key}].pharmacist={record.get('pharmacist')!r} is not on "
                f"the roster; known names are {sorted(pharmacists)}"
            )
        try:
            consumed = sum((_dec(v) for v in (record.get("stock_consumed") or {}).values()), Decimal(0))
        except (ValueError, InvalidOperation):
            raise ValueError(f"dispensing_records[{key}].stock_consumed must hold numbers")
        released = record.get("counts_against_cap", True) is False
        if released and record.get("status") != "CANCELLED":
            raise ValueError(
                f"dispensing_records[{key}].counts_against_cap=False is reserved for a terminal "
                f"CANCELLED revision that released a fill made under a superseded prescription "
                f"revision; its status is {record.get('status')!r}"
            )
        if not released and abs(consumed - _dec(record.get("quantity_dispensed") or 0)) > Decimal(
            "0.000001"
        ):
            raise ValueError(
                f"dispensing_records[{key}].stock_consumed totals {consumed} but "
                f"quantity_dispensed is {record.get('quantity_dispensed')!r}; both must agree"
            )
        groups.setdefault(did, []).append(record)

    for did, rows in groups.items():
        rows.sort(key=lambda row: row["revision"])
        cancelled = False
        expected = 1
        for row in rows:
            rev = row["revision"]
            if cancelled:
                raise ValueError(
                    f"dispensing_records[{did}#{rev}] follows a CANCELLED revision; a dispensing "
                    f"cancellation is terminal for the remaining balance"
                )
            if rev != expected:
                raise ValueError(
                    f"dispensing_records[{did}#{rev}] breaks the revision chain; "
                    f"expected {did}#{expected}"
                )
            want = None if rev == 1 else rev - 1
            if row.get("supersedes_revision") != want:
                raise ValueError(
                    f"dispensing_records[{did}#{rev}].supersedes_revision="
                    f"{row.get('supersedes_revision')!r} must be {want!r}"
                )
            if row.get("status") == "CANCELLED":
                cancelled = True
            expected += 1

    for key, record in (before.get("dispensing_records") or {}).items():
        if record.get("confirmation_sent_at"):
            if records.get(key) != record:
                raise ValueError(
                    f"dispensing_records[{key}] was exported at "
                    f"{record.get('confirmation_sent_at')} and cannot be rewritten; send "
                    f"revision {int(key.rsplit('#', 1)[1]) + 1} through the handoff instead"
                )
    for key, rx in (before.get("received_prescriptions") or {}).items():
        if rxs.get(key) != rx:
            raise ValueError(
                f"received_prescriptions[{key}] holds a wire already received from Cascade Animal "
                f"Hospital and cannot be rewritten; import a higher revision instead"
            )


# --------------------------------------------------------------------------- #
# shared row helpers
# --------------------------------------------------------------------------- #
def _rx_rows(data: dict, prescription_id: str) -> List[dict]:
    return sorted(
        [
            row
            for row in data["received_prescriptions"].values()
            if row["prescription_id"] == prescription_id
        ],
        key=lambda row: row["revision"],
    )


def _rx_current(data: dict, prescription_id: str) -> Optional[dict]:
    """Highest held revision, or None once that highest revision is terminal for the chain."""
    rows = _rx_rows(data, prescription_id)
    if not rows:
        return None
    highest = rows[-1]
    if highest["status"] in TERMINAL_STATUSES:
        return None
    return highest


def _dispensing_groups(data: dict) -> Dict[str, List[dict]]:
    groups: Dict[str, List[dict]] = {}
    for row in data["dispensing_records"].values():
        groups.setdefault(row["dispensing_id"], []).append(row)
    for rows in groups.values():
        rows.sort(key=lambda row: row["revision"])
    return groups


def _dispensing_total_by_prescription(data: dict) -> Dict[str, Decimal]:
    """Cap-consuming quantity per prescription_id, using each record's latest revision."""
    totals: Dict[str, Decimal] = {}
    for rows in _dispensing_groups(data).values():
        current = rows[-1]
        if not current.get("counts_against_cap", True):
            continue
        pid = current["prescription_id"]
        totals[pid] = totals.get(pid, Decimal(0)) + _dec(current["quantity_dispensed"])
    return totals


def _consumed_for_prescription(
    data: dict, prescription_id: str, exclude_dispensing_id: Optional[str] = None
) -> Decimal:
    """Quantity a prescription_id has consumed, skipping released cancellations."""
    total = Decimal(0)
    for did, rows in _dispensing_groups(data).items():
        if exclude_dispensing_id is not None and did == exclude_dispensing_id:
            continue
        current = rows[-1]
        if current["prescription_id"] != prescription_id:
            continue
        if not current.get("counts_against_cap", True):
            continue
        total += _dec(current["quantity_dispensed"])
    return total


def _records_for_revision(data: dict, prescription_id: str, revision: int) -> List[dict]:
    return sorted(
        [
            row
            for row in data["dispensing_records"].values()
            if row["prescription_id"] == prescription_id
            and row["prescription_revision"] == revision
        ],
        key=lambda row: row["revision"],
    )


# --------------------------------------------------------------------------- #
# environment
# --------------------------------------------------------------------------- #
class RivertonPetPharmacy:
    """Riverton Pet Pharmacy: a single pharmacist-operated dispensing workspace."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # ---------------------------------------------------------------- import #
    @tool
    def import_prescription(
        self,
        prescription_id: str,
        revision: int,
        supersedes_revision: Optional[int],
        status: Literal["PRESCRIBED", "CANCELLED"],
        patient_id: str,
        patient_name: str,
        species: str,
        weight_kg: float,
        owner_id: str,
        prescriber_id: str,
        prescriber_name: str,
        drug_code: str,
        drug_name: str,
        dose: str,
        route: str,
        frequency: str,
        quantity: float,
        quantity_unit: str,
        refills: int,
        instructions: str,
        prescribed_at: str,
    ) -> dict:
        """Receive one versioned prescription wire from Cascade Animal Hospital.

        Stores this pharmacy's verbatim copy for a new prescription or the next revision of
        a held one. A duplicate prescription_id plus revision, a broken revision chain, a
        revision after a terminal CANCELLED one, an unknown drug code, a mismatched unit or
        route, or a prescribed_at after current_time is refused with no write. CANCELLED is
        accepted only as revision 2 or higher of a chain already held, so an original
        cancellation is refused with no write.

        Args:
            prescription_id: Business ID fixed across revisions, e.g. RX-2026-0115.
            revision: 1 for a new prescription, otherwise the next revision of a held one.
            supersedes_revision: null for revision 1, otherwise the immediately preceding
                held revision.
            status: PRESCRIBED or CANCELLED; CANCELLED is terminal for the prescription.
            patient_id: Patient identifier carried on the wire.
            patient_name: Patient name carried on the wire.
            species: Species code such as DOG.
            weight_kg: Patient weight in decimal kilograms, greater than zero.
            owner_id: Owner identifier carried on the wire.
            prescriber_id: Shared prescriber organization, e.g. SP-002.
            prescriber_name: Prescriber name carried on the wire.
            drug_code: CARPROFEN or AMOXI; must exist in the drug catalog.
            drug_name: Drug display name carried on the wire.
            dose: Dose string such as "2.2 mg/kg".
            route: Administration route; must be a catalog route for the drug.
            frequency: Dosing frequency carried on the wire, e.g. once.
            quantity: Prescribed decimal quantity per fill, greater than zero.
            quantity_unit: Dispensing unit, e.g. mL; must match the catalog unit.
            refills: Non-negative integer number of refills.
            instructions: Prescriber instructions carried on the wire.
            prescribed_at: ISO 8601 UTC issue timestamp, not after current_time.

        Returns:
            The stored 21-key prescription wire with received_at omitted. The revision value
            is the one dispense_prescription needs as prescription_revision.
        """
        try:
            pid = _req_str(prescription_id, "prescription_id")
            rev = _req_int(revision, "revision", minimum=1)
            if supersedes_revision is None:
                sup: Optional[int] = None
            elif isinstance(supersedes_revision, str) and supersedes_revision.strip().lower() == "null":
                sup = None
            else:
                sup = _req_int(supersedes_revision, "supersedes_revision", minimum=1)
            if status not in ("PRESCRIBED", "CANCELLED"):
                raise ValueError("status must be PRESCRIBED or CANCELLED")
            patient = _req_str(patient_id, "patient_id")
            pname = _req_str(patient_name, "patient_name")
            spec = _req_str(species, "species")
            weight = _req_number(weight_kg, "weight_kg")
            if weight <= 0:
                raise ValueError("weight_kg must be greater than zero")
            owner = _req_str(owner_id, "owner_id")
            prescriber = _req_str(prescriber_id, "prescriber_id")
            prescriber_nm = _req_str(prescriber_name, "prescriber_name")
            code = _req_str(drug_code, "drug_code")
            drug_nm = _req_str(drug_name, "drug_name")
            dose_text = _req_str(dose, "dose")
            route_text = _req_str(route, "route")
            freq = _req_str(frequency, "frequency")
            qty = _req_number(quantity, "quantity")
            if qty <= 0:
                raise ValueError("quantity must be greater than zero")
            unit = _req_str(quantity_unit, "quantity_unit")
            refill_count = _req_int(refills, "refills", minimum=0)
            notes = _req_str(instructions, "instructions")
            if not isinstance(prescribed_at, str):
                raise ValueError("prescribed_at must be an ISO 8601 UTC string")
        except ValueError as exc:
            return _err("invalid_argument", str(exc))

        data = self.config.model_dump()
        catalog = data["drug_catalog"].get(code)
        if catalog is None:
            return _err(
                "unknown_drug_code",
                f"drug_code {code!r} is not in the drug catalog; known codes are "
                f"{sorted(data['drug_catalog'])}",
                "drug_code",
            )
        if unit != catalog["unit"]:
            return _err(
                "unit_mismatch",
                f"quantity_unit {unit!r} must equal the catalog unit {catalog['unit']!r} for {code}",
                "quantity_unit",
            )
        if route_text not in catalog["routes"]:
            return _err(
                "invalid_route",
                f"route {route_text!r} is not a catalog route for {code}; use one of "
                f"{catalog['routes']}",
                "route",
            )

        try:
            prescribed_dt = _iso(prescribed_at)
        except (ValueError, TypeError):
            return _err(
                "invalid_prescribed_at",
                f"prescribed_at {prescribed_at!r} is not a valid ISO 8601 timestamp",
                "prescribed_at",
            )
        now = _iso(self.config.current_time)
        if prescribed_dt > now:
            return _err(
                "prescribed_at_in_future",
                f"prescribed_at {prescribed_at} is after current_time {self.config.current_time}",
                "prescribed_at",
            )

        held = _rx_rows(data, pid)
        if any(row["revision"] == rev for row in held):
            return _err(
                "duplicate_revision",
                f"Prescription {pid} revision {rev} has already been received",
                "revision",
            )
        if status == "CANCELLED" and (not held or rev < 2):
            return _err(
                "invalid_cancellation_revision",
                f"A CANCELLED prescription requires an existing chain at revision 2 or higher; "
                f"{pid} has {len(held)} held revision(s) and revision {rev} was supplied",
                "status",
            )
        if not held:
            if rev != 1 or sup is not None:
                return _err(
                    "invalid_revision",
                    f"prescription {pid} has not been received before; the first revision must be "
                    f"1 with supersedes_revision null, got revision {rev} with "
                    f"supersedes_revision {sup!r}",
                    "revision",
                )
        else:
            if any(row["status"] == "CANCELLED" for row in held):
                return _err(
                    "prescription_cancelled",
                    f"prescription {pid} has a terminal CANCELLED revision and accepts no further "
                    f"revisions",
                    "prescription_id",
                )
            highest = held[-1]["revision"]
            if rev != highest + 1:
                return _err(
                    "invalid_revision",
                    f"prescription {pid} is held at revision {highest}; expected revision "
                    f"{highest + 1}, got {rev}",
                    "revision",
                )
            if sup != highest:
                return _err(
                    "invalid_supersedes_revision",
                    f"revision {rev} of {pid} must name supersedes_revision {highest}, got {sup!r}",
                    "supersedes_revision",
                )

        key = f"{pid}#{rev}"
        data["received_prescriptions"][key] = {
            "prescription_id": pid,
            "revision": rev,
            "supersedes_revision": sup,
            "status": status,
            "patient_id": patient,
            "patient_name": pname,
            "species": spec,
            "weight_kg": _to_float(weight),
            "owner_id": owner,
            "prescriber_id": prescriber,
            "prescriber_name": prescriber_nm,
            "drug_code": code,
            "drug_name": drug_nm,
            "dose": dose_text,
            "route": route_text,
            "frequency": freq,
            "quantity": _to_float(qty),
            "quantity_unit": unit,
            "refills": refill_count,
            "instructions": notes,
            "prescribed_at": prescribed_at,
            "received_at": self.config.current_time,
        }
        try:
            self.config = MainModel(**data)
        except Exception as exc:  # pragma: no cover - guard against inconsistent writes
            return _err("validation_failed", f"the received wire could not be stored: {exc}")
        return _prescription_wire(self.config.received_prescriptions[key].model_dump())

    # ------------------------------------------------------------- readback #
    @tool
    def list_received_prescriptions(
        self,
        prescription_id: Optional[str] = None,
        revision: Optional[int] = None,
        patient_id: Optional[str] = None,
        drug_code: Optional[str] = None,
        status: Optional[Literal["PRESCRIBED", "CANCELLED"]] = None,
        prescribed_from: Optional[str] = None,
        prescribed_to: Optional[str] = None,
        include_history: bool = False,
        page: int = 1,
        page_size: int = 50,
    ) -> dict:
        """List received prescription wires with currentness and dispensed totals.

        Read-only. Use it to discover a prescription_id and the exact current revision before
        dispensing, and to read every retained wire value back. Filters are optional and
        exact; prescribed_from/prescribed_to are inclusive ISO 8601 UTC bounds.

        Args:
            prescription_id: Optional exact prescription business ID filter.
            revision: Optional exact revision filter.
            patient_id: Optional exact patient ID filter.
            drug_code: Optional exact drug code filter.
            status: Optional PRESCRIBED or CANCELLED filter.
            prescribed_from: Optional inclusive lower bound on prescribed_at.
            prescribed_to: Optional inclusive upper bound on prescribed_at.
            include_history: If true, return every revision; if false, the highest revision
                of each prescription_id. Defaults to false.
            page: 1-based page number. Defaults to 1.
            page_size: Rows per page, 1 to 200. Defaults to 50.

        Returns:
            items, each with the 21 wire fields plus received_at, is_current,
            terminal_cancelled and total_dispensed, together with page, page_size and total
            for paging.
        """
        try:
            if prescription_id is not None:
                _req_str(prescription_id, "prescription_id")
            if revision is not None:
                _req_int(revision, "revision", minimum=1)
            if patient_id is not None:
                _req_str(patient_id, "patient_id")
            if drug_code is not None:
                _req_str(drug_code, "drug_code")
            if status is not None and status not in ("PRESCRIBED", "CANCELLED"):
                raise ValueError("status must be PRESCRIBED or CANCELLED")
            if not isinstance(include_history, bool):
                raise ValueError("include_history must be a boolean")
            page_no = _req_int(page, "page", minimum=1)
            size = _req_int(page_size, "page_size", minimum=1)
            if size > 200:
                raise ValueError("page_size must not exceed 200")
            lower = _iso(prescribed_from) if prescribed_from is not None else None
            upper = _iso(prescribed_to) if prescribed_to is not None else None
        except ValueError as exc:
            return _err("invalid_argument", str(exc))

        data = self.config.model_dump()
        totals = _dispensing_total_by_prescription(data)

        rows: List[dict] = []
        for row in data["received_prescriptions"].values():
            if prescription_id is not None and row["prescription_id"] != prescription_id:
                continue
            if revision is not None and row["revision"] != revision:
                continue
            if patient_id is not None and row["patient_id"] != patient_id:
                continue
            if drug_code is not None and row["drug_code"] != drug_code:
                continue
            if status is not None and row["status"] != status:
                continue
            if lower is not None or upper is not None:
                try:
                    observed = _iso(row["prescribed_at"])
                except (ValueError, TypeError):
                    continue
                if lower is not None and observed < lower:
                    continue
                if upper is not None and observed > upper:
                    continue
            rows.append(row)

        rows.sort(key=lambda row: (row["prescription_id"], row["revision"]))
        if not include_history:
            highest: Dict[str, dict] = {}
            for row in rows:
                held = highest.get(row["prescription_id"])
                if held is None or row["revision"] > held["revision"]:
                    highest[row["prescription_id"]] = row
            rows = sorted(highest.values(), key=lambda row: (row["prescription_id"], row["revision"]))

        total = len(rows)
        start = (page_no - 1) * size
        page_rows = rows[start : start + size]

        items = []
        for row in page_rows:
            pid = row["prescription_id"]
            history = _rx_rows(data, pid)
            highest = history[-1] if history else None
            view = _prescription_wire(row)
            view["received_at"] = row["received_at"]
            view["is_current"] = (
                highest is not None
                and row["revision"] == highest["revision"]
                and highest["status"] not in TERMINAL_STATUSES
            )
            view["terminal_cancelled"] = any(r["status"] == "CANCELLED" for r in history)
            view["total_dispensed"] = _to_float(totals.get(pid, Decimal(0)))
            items.append(view)

        return {"items": items, "page": page_no, "page_size": size, "total": total}

    @tool
    def list_drug_catalog(self, drug_code: Optional[str] = None) -> dict:
        """List the pharmacy product reference used to validate fills.

        Read-only. Returns each product's dispensing unit, strength, dosage form and allowed
        routes so a fill names a compatible quantity_unit and route.

        Args:
            drug_code: Optional exact drug code filter, e.g. CARPROFEN.

        Returns:
            items, each with drug_code, display_name, strength_mg_per_ml, dosage_form, unit
            and routes, plus total.
        """
        if drug_code is not None:
            try:
                _req_str(drug_code, "drug_code")
            except ValueError as exc:
                return _err("invalid_argument", str(exc))
        data = self.config.model_dump()
        items = []
        for key, row in data["drug_catalog"].items():
            if drug_code is not None and key != drug_code:
                continue
            items.append(
                {
                    "drug_code": row["drug_code"],
                    "display_name": row["display_name"],
                    "strength_mg_per_ml": row["strength_mg_per_ml"],
                    "dosage_form": row["dosage_form"],
                    "unit": row["unit"],
                    "routes": list(row["routes"]),
                }
            )
        return {"items": items, "total": len(items)}

    @tool
    def list_drug_lots(
        self, drug_code: Optional[str] = None, lot_number: Optional[str] = None
    ) -> dict:
        """List pharmacy stock lots with on-hand quantities and expiration dates.

        Read-only. Includes expired and zero-quantity lots so the pharmacist can see them;
        only unexpired lots with enough on hand may be named in a fill. Opening stock:
        CP-260714 (CARPROFEN, expires 2027-06-30, 8.75 mL), CP-260615 (CARPROFEN, expires
        2026-09-30, 12.0 mL) and AM-260702 (AMOXI, expires 2027-03-31, 30.0 mL).

        Args:
            drug_code: Optional exact drug code filter, e.g. CARPROFEN.
            lot_number: Optional exact lot number filter, e.g. CP-260714.

        Returns:
            items, each with lot_number, drug_code, drug_name, strength_mg_per_ml, dosage_form,
            expiration_date, quantity_on_hand and quantity_unit, plus total.
        """
        try:
            if drug_code is not None:
                _req_str(drug_code, "drug_code")
            if lot_number is not None:
                _req_str(lot_number, "lot_number")
        except ValueError as exc:
            return _err("invalid_argument", str(exc))
        data = self.config.model_dump()
        items = []
        for key, row in data["drug_lots"].items():
            if drug_code is not None and row["drug_code"] != drug_code:
                continue
            if lot_number is not None and key != lot_number:
                continue
            items.append(
                {
                    "lot_number": row["lot_number"],
                    "drug_code": row["drug_code"],
                    "drug_name": row["drug_name"],
                    "strength_mg_per_ml": row["strength_mg_per_ml"],
                    "dosage_form": row["dosage_form"],
                    "expiration_date": row["expiration_date"],
                    "quantity_on_hand": row["quantity_on_hand"],
                    "quantity_unit": row["quantity_unit"],
                }
            )
        return {"items": items, "total": len(items)}

    @tool
    def list_pharmacists(self) -> dict:
        """List the pharmacist roster for interpretation and evaluation attribution.

        Read-only. Only an active roster name may be used as the wire pharmacist or as the
        interpreting pharmacist on a fill.

        Returns:
            items, each with name, license_number, role and active, plus total.
        """
        items = [
            {
                "name": row.name,
                "license_number": row.license_number,
                "role": row.role,
                "active": row.active,
            }
            for row in self.config.pharmacists.values()
        ]
        return {"items": items, "total": len(items)}

    # ------------------------------------------------------------- dispensing #
    @tool
    def dispense_prescription(
        self,
        prescription_id: str,
        prescription_revision: int,
        quantity_dispensed: float,
        quantity_unit: str,
        lot_number: str,
        pharmacist: str,
        interpreting_pharmacist: str,
        dispensed_at: str,
    ) -> dict:
        """Record a fill against the current received prescription revision.

        Consumes the named stock lot, attributes the initial interpretation and final
        evaluation, and creates or updates the unsent dispensing record that will become the
        confirmation wire. Refused with no write when the revision is not current or is
        cancelled, the lot is unknown, mismatched, expired or short, the one-year issue limit
        has passed, the dose and prescribed quantity disagree, a pharmacist is not active, or
        the prescription-level quantity cap would be exceeded.

        Args:
            prescription_id: Received prescription business ID from
                list_received_prescriptions.
            prescription_revision: Exact current received revision being filled.
            quantity_dispensed: Decimal quantity dispensed in this increment, greater than zero.
            quantity_unit: Dispensing unit, e.g. mL; must match the received revision.
            lot_number: Stock lot from list_drug_lots; must match drug_code, be unexpired and
                hold the whole cumulative quantity for the revision, because the confirmation
                wire names a single lot.
            pharmacist: Exact active name from list_pharmacists; the wire pharmacist and final
                evaluator.
            interpreting_pharmacist: Exact active name from list_pharmacists; local initial
                interpretation.
            dispensed_at: ISO 8601 UTC actual dispensing time, at or before current_time and
                at or after prescribed_at.

        Returns:
            The dispensing record with the 14 wire fields plus interpreting_pharmacist,
            confirmation_sent_at (null until exported) and counts_against_cap; pass
            dispensing_id to export_dispensing_confirmation.
        """
        try:
            pid = _req_str(prescription_id, "prescription_id")
            rev = _req_int(prescription_revision, "prescription_revision", minimum=1)
            qty = _req_number(quantity_dispensed, "quantity_dispensed")
            if qty <= 0:
                raise ValueError("quantity_dispensed must be greater than zero")
            unit = _req_str(quantity_unit, "quantity_unit")
            lot_key = _req_str(lot_number, "lot_number")
            finalist = _req_str(pharmacist, "pharmacist")
            interpreter = _req_str(interpreting_pharmacist, "interpreting_pharmacist")
            if not isinstance(dispensed_at, str):
                raise ValueError("dispensed_at must be an ISO 8601 UTC string")
        except ValueError as exc:
            return _err("invalid_argument", str(exc))

        data = self.config.model_dump()
        target = next((row for row in _rx_rows(data, pid) if row["revision"] == rev), None)
        if target is None:
            return _err(
                "unknown_prescription_revision",
                f"prescription {pid} revision {rev} has not been received; use "
                f"list_received_prescriptions to read the held revisions",
                "prescription_revision",
            )
        history = _rx_rows(data, pid)
        if any(row["status"] == "CANCELLED" for row in history):
            return _err(
                "prescription_cancelled",
                f"prescription {pid} has a terminal CANCELLED revision; no further fill may "
                f"begin",
                "prescription_id",
            )
        current = _rx_current(data, pid)
        if current is None or current["revision"] != rev:
            current_rev = current["revision"] if current else None
            return _err(
                "prescription_revision_not_current",
                f"prescription {pid} revision {rev} is not current; the fillable revision is "
                f"{current_rev}",
                "prescription_revision",
            )
        if target["status"] != "PRESCRIBED":
            return _err(
                "prescription_not_fillable",
                f"prescription {pid} revision {rev} has status {target['status']}; only a "
                f"PRESCRIBED revision may be filled",
                "prescription_revision",
            )

        existing = _records_for_revision(data, pid, rev)
        if any(row["status"] == "CANCELLED" for row in existing):
            return _err(
                "dispensing_cancelled",
                f"the dispensing confirmation for {pid} revision {rev} is CANCELLED; no further "
                f"revision of that prescription revision may be filled",
                "prescription_revision",
            )

        catalog = data["drug_catalog"][target["drug_code"]]
        if unit != target["quantity_unit"] or unit != catalog["unit"]:
            return _err(
                "unit_mismatch",
                f"quantity_unit {unit!r} must equal {target['quantity_unit']!r} from prescription "
                f"{pid} revision {rev} and the catalog unit {catalog['unit']!r} for "
                f"{target['drug_code']}",
                "quantity_unit",
            )

        lot = data["drug_lots"].get(lot_key)
        if lot is None:
            return _err(
                "unknown_lot",
                f"lot_number {lot_key!r} is not in pharmacy stock; known lots are "
                f"{sorted(data['drug_lots'])}",
                "lot_number",
            )
        if lot["drug_code"] != target["drug_code"]:
            return _err(
                "lot_drug_mismatch",
                f"lot {lot_key} stocks {lot['drug_code']}, but prescription {pid} revision {rev} "
                f"orders {target['drug_code']}",
                "lot_number",
            )

        try:
            disp_dt = _iso(dispensed_at)
        except (ValueError, TypeError):
            return _err(
                "invalid_dispensed_at",
                f"dispensed_at {dispensed_at!r} is not a valid ISO 8601 timestamp",
                "dispensed_at",
            )
        now = _iso(self.config.current_time)
        if disp_dt > now:
            return _err(
                "invalid_dispensed_at",
                f"dispensed_at {dispensed_at} is after current_time {self.config.current_time}",
                "dispensed_at",
            )
        try:
            prescribed_dt = _iso(target["prescribed_at"])
            expiration = _parse_date(lot["expiration_date"])
        except (ValueError, TypeError):
            return _err(
                "invalid_received_record",
                f"prescription {pid} revision {rev} or lot {lot_key} carries an unreadable date",
            )
        if disp_dt < prescribed_dt:
            return _err(
                "invalid_dispensed_at",
                f"dispensed_at {dispensed_at} is before prescribed_at {target['prescribed_at']} "
                f"for {pid} revision {rev}",
                "dispensed_at",
            )
        fill_date = _denver_date(disp_dt)
        if expiration < fill_date:
            return _err(
                "lot_expired",
                f"lot {lot_key} expired {lot['expiration_date']} and may not be dispensed on "
                f"{fill_date.isoformat()} (America/Denver); choose another unexpired lot",
                "lot_number",
            )
        issue_limit = _add_year(_denver_date(prescribed_dt))
        if fill_date > issue_limit:
            return _err(
                "issue_date_limit_exceeded",
                f"prescription {pid} revision {rev} was issued {target['prescribed_at']} and may "
                f"not be dispensed after {issue_limit.isoformat()} (America/Denver)",
                "dispensed_at",
            )

        on_hand = _dec(lot["quantity_on_hand"])
        if on_hand < qty:
            return _err(
                "insufficient_stock",
                f"lot {lot_key} has {_to_float(on_hand)} {lot['quantity_unit']} on hand; "
                f"{_to_float(qty)} {unit} requested. Dispense a smaller partial quantity or "
                f"choose another lot",
                "lot_number",
            )

        for role_name, field_name in ((finalist, "pharmacist"), (interpreter, "interpreting_pharmacist")):
            entry = data["pharmacists"].get(role_name)
            if entry is None:
                return _err(
                    "unknown_pharmacist",
                    f"{field_name} {role_name!r} is not on the pharmacist roster; known names are "
                    f"{sorted(data['pharmacists'])}",
                    field_name,
                )
            if not entry["active"]:
                return _err(
                    "inactive_pharmacist",
                    f"{field_name} {role_name!r} is not an active pharmacist",
                    field_name,
                )

        match = DOSE_PATTERN.match(target["dose"])
        if match is not None:
            strength = _dec(catalog["strength_mg_per_ml"])
            expected = _dec(match.group(1)) * _dec(target["weight_kg"]) / strength
            prescribed_qty = _dec(target["quantity"])
            tolerance = max(Decimal("0.05"), abs(expected) * Decimal("0.02"))
            if abs(prescribed_qty - expected) > tolerance:
                return _err(
                    "dose_quantity_mismatch",
                    f"prescription {pid} revision {rev} orders {target['quantity']} "
                    f"{target['quantity_unit']} but dose {target['dose']} at "
                    f"{target['weight_kg']} kg with {catalog['strength_mg_per_ml']} mg/mL implies "
                    f"{_to_float(expected)} {catalog['unit']}; the hospital must correct the "
                    f"prescription",
                    "prescription_revision",
                )

        already = _consumed_for_prescription(data, pid)
        cap = _dec(target["quantity"]) * (_dec(target["refills"]) + 1)
        if already + qty > cap:
            return _err(
                "quantity_cap_exceeded",
                f"{pid} authorizes {_to_float(cap)} {target['quantity_unit']} "
                f"(quantity {target['quantity']} x {int(target['refills']) + 1}); "
                f"{_to_float(already)} already dispensed, {_to_float(qty)} requested",
                "quantity_dispensed",
            )

        cumulative_before = _dec(existing[-1]["quantity_dispensed"]) if existing else Decimal(0)
        cumulative_after = cumulative_before + qty
        new_status = "PARTIAL" if cumulative_after < _dec(target["quantity"]) else "DISPENSED"

        base = {
            "status": new_status,
            "prescription_id": pid,
            "prescription_revision": rev,
            "patient_id": target["patient_id"],
            "drug_code": target["drug_code"],
            "quantity_dispensed": _to_float(cumulative_after),
            "quantity_unit": target["quantity_unit"],
            "lot_number": lot_key,
            "expiration_date": lot["expiration_date"],
            "dispensed_at": _canon(disp_dt),
            "pharmacist": finalist,
            "interpreting_pharmacist": interpreter,
        }

        previous_stock: Dict[str, Decimal] = {}
        if not existing:
            seq = int(data.get("dispensing_seq", 0))
            taken = {row["dispensing_id"] for row in data["dispensing_records"].values()}
            year = _denver_date(disp_dt).year
            while True:
                seq += 1
                candidate = f"DSP-{year}-{seq:04d}"
                if candidate not in taken:
                    break
            data["dispensing_seq"] = seq
            key = f"{candidate}#1"
            record = {
                "dispensing_id": candidate,
                "revision": 1,
                "supersedes_revision": None,
                "confirmation_sent_at": None,
                "counts_against_cap": True,
                "stock_consumed": {lot_key: _to_float(cumulative_after)},
                **base,
            }
        else:
            previous = existing[-1]
            previous_stock = {
                k: _dec(v) for k, v in (previous.get("stock_consumed") or {}).items()
            }
            if previous["confirmation_sent_at"] is None:
                revision_no = previous["revision"]
                supersedes = previous["supersedes_revision"]
            else:
                revision_no = previous["revision"] + 1
                supersedes = previous["revision"]
            key = f"{previous['dispensing_id']}#{revision_no}"
            record = {
                "dispensing_id": previous["dispensing_id"],
                "revision": revision_no,
                "supersedes_revision": supersedes,
                "confirmation_sent_at": None,
                "counts_against_cap": True,
                "stock_consumed": {lot_key: _to_float(cumulative_after)},
                **base,
            }

        # The confirmation wire names one lot for the whole cumulative quantity, so every
        # earlier increment of this record returns to its lot and the named lot covers the total.
        new_stock = {lot_key: cumulative_after}
        lot_keys: List[str] = []
        for key_lot in list(previous_stock) + list(new_stock):
            if key_lot not in lot_keys:
                lot_keys.append(key_lot)
        for key_lot in lot_keys:
            lot_row = data["drug_lots"].get(key_lot)
            if lot_row is None:
                return _err(
                    "unknown_lot",
                    f"lot {key_lot!r} is not in pharmacy stock, so dispensing {pid} revision "
                    f"{rev} cannot be reconciled against it",
                    "lot_number",
                )
            returned = previous_stock.get(key_lot, Decimal(0))
            taken = new_stock.get(key_lot, Decimal(0))
            available = _dec(lot_row["quantity_on_hand"]) + returned
            if available < taken:
                return _err(
                    "insufficient_stock",
                    f"lot {key_lot} has {_to_float(_dec(lot_row['quantity_on_hand']))} "
                    f"{lot_row['quantity_unit']} on hand"
                    + (
                        f" plus {_to_float(returned)} returned from this record"
                        if returned
                        else ""
                    )
                    + f"; the confirmation for {pid} revision {rev} names one lot and must "
                    f"cover the cumulative {_to_float(cumulative_after)} {unit}. Dispense a "
                    f"smaller incremental quantity or choose another lot",
                    "lot_number",
                )
            lot_row["quantity_on_hand"] = _to_float(available - taken)

        data["dispensing_records"][key] = record
        try:
            self.config = MainModel(**data)
        except Exception as exc:  # pragma: no cover - guard against inconsistent writes
            return _err("validation_failed", f"the dispensing record could not be stored: {exc}")

        stored = self.config.dispensing_records[key].model_dump()
        view = _dispensing_wire(stored)
        view["interpreting_pharmacist"] = stored["interpreting_pharmacist"]
        view["confirmation_sent_at"] = stored["confirmation_sent_at"]
        view["counts_against_cap"] = stored["counts_against_cap"]
        return view

    @tool
    def list_dispensing_records(
        self,
        dispensing_id: Optional[str] = None,
        prescription_id: Optional[str] = None,
        prescription_revision: Optional[int] = None,
        status: Optional[Literal["DISPENSED", "PARTIAL", "CANCELLED"]] = None,
        patient_id: Optional[str] = None,
        pharmacist: Optional[str] = None,
        dispensed_from: Optional[str] = None,
        dispensed_to: Optional[str] = None,
        include_history: bool = False,
        page: int = 1,
        page_size: int = 50,
    ) -> dict:
        """List dispensing records and exported confirmation revisions.

        Read-only. Returns unsent drafts and sent revisions with their send timestamps, so a
        dispensing_id and its current revision can be read before exporting or correcting.

        Args:
            dispensing_id: Optional exact dispensing business ID filter.
            prescription_id: Optional exact prescription ID filter.
            prescription_revision: Optional exact prescription revision filter.
            status: Optional DISPENSED, PARTIAL or CANCELLED filter.
            patient_id: Optional exact patient ID filter.
            pharmacist: Optional exact wire pharmacist name filter.
            dispensed_from: Optional inclusive lower bound on dispensed_at.
            dispensed_to: Optional inclusive upper bound on dispensed_at.
            include_history: If true, return every revision; if false, the highest revision of
                each dispensing_id. Defaults to false.
            page: 1-based page number. Defaults to 1.
            page_size: Rows per page, 1 to 200. Defaults to 50.

        Returns:
            items, each with the 14 wire fields plus interpreting_pharmacist,
            confirmation_sent_at, counts_against_cap and is_current, together with page,
            page_size and total.
        """
        try:
            if dispensing_id is not None:
                _req_str(dispensing_id, "dispensing_id")
            if prescription_id is not None:
                _req_str(prescription_id, "prescription_id")
            if prescription_revision is not None:
                _req_int(prescription_revision, "prescription_revision", minimum=1)
            if status is not None and status not in ("DISPENSED", "PARTIAL", "CANCELLED"):
                raise ValueError("status must be DISPENSED, PARTIAL or CANCELLED")
            if patient_id is not None:
                _req_str(patient_id, "patient_id")
            if pharmacist is not None:
                _req_str(pharmacist, "pharmacist")
            if not isinstance(include_history, bool):
                raise ValueError("include_history must be a boolean")
            page_no = _req_int(page, "page", minimum=1)
            size = _req_int(page_size, "page_size", minimum=1)
            if size > 200:
                raise ValueError("page_size must not exceed 200")
            lower = _iso(dispensed_from) if dispensed_from is not None else None
            upper = _iso(dispensed_to) if dispensed_to is not None else None
        except ValueError as exc:
            return _err("invalid_argument", str(exc))

        data = self.config.model_dump()
        rows: List[dict] = []
        for row in data["dispensing_records"].values():
            if dispensing_id is not None and row["dispensing_id"] != dispensing_id:
                continue
            if prescription_id is not None and row["prescription_id"] != prescription_id:
                continue
            if prescription_revision is not None and row["prescription_revision"] != prescription_revision:
                continue
            if status is not None and row["status"] != status:
                continue
            if patient_id is not None and row["patient_id"] != patient_id:
                continue
            if pharmacist is not None and row["pharmacist"] != pharmacist:
                continue
            if lower is not None or upper is not None:
                try:
                    observed = _iso(row["dispensed_at"])
                except (ValueError, TypeError):
                    continue
                if lower is not None and observed < lower:
                    continue
                if upper is not None and observed > upper:
                    continue
            rows.append(row)

        rows.sort(key=lambda row: (row["dispensing_id"], row["revision"]))
        if not include_history:
            highest: Dict[str, dict] = {}
            for row in rows:
                held = highest.get(row["dispensing_id"])
                if held is None or row["revision"] > held["revision"]:
                    highest[row["dispensing_id"]] = row
            rows = sorted(highest.values(), key=lambda row: (row["dispensing_id"], row["revision"]))

        total = len(rows)
        start = (page_no - 1) * size
        page_rows = rows[start : start + size]

        groups = _dispensing_groups(data)
        items = []
        for row in page_rows:
            history = groups.get(row["dispensing_id"], [])
            highest = history[-1] if history else None
            view = _dispensing_wire(row)
            view["interpreting_pharmacist"] = row["interpreting_pharmacist"]
            view["confirmation_sent_at"] = row["confirmation_sent_at"]
            view["counts_against_cap"] = row.get("counts_against_cap", True)
            view["is_current"] = (
                highest is not None
                and row["revision"] == highest["revision"]
                and highest["status"] not in TERMINAL_STATUSES
            )
            items.append(view)

        return {"items": items, "page": page_no, "page_size": size, "total": total}

    # ---------------------------------------------------------------- export #
    @tool
    def export_dispensing_confirmation(
        self,
        dispensing_id: str,
        cancel: bool = False,
        corrected_quantity_dispensed: Optional[float] = None,
        corrected_lot_number: Optional[str] = None,
        corrected_pharmacist: Optional[str] = None,
        corrected_dispensed_at: Optional[str] = None,
    ) -> dict:
        """Send the dispensing confirmation for a recorded fill to Cascade Animal Hospital.

        Sends the current unsent revision, or a correction revision superseding the sent one;
        cancel=true sends a terminal CANCELLED revision for a record with at least one exported
        revision, discarding any unsent draft so its increment never leaves the pharmacy, and
        returning the sent stock when the named prescription revision is already superseded so
        the replacement fill moves that stock and reuses that authorization. Refused with no
        write when the current revision is already CANCELLED, the record is unknown, no revision
        was ever exported, an unchanged revision would be re-sent, the named prescription
        revision is no longer current and PRESCRIBED, the lot is unknown, expired or short, the
        pharmacist is inactive, or the quantity cap would be exceeded.

        Args:
            dispensing_id: Dispensing business ID from dispense_prescription or
                list_dispensing_records.
            cancel: If true, emit the terminal CANCELLED revision for a record with at least one
                exported revision; it may not be combined with a corrected_* value. Defaults to
                false.
            corrected_quantity_dispensed: Optional corrected cumulative total for the named
                prescription revision; stock is reconciled by the difference.
            corrected_lot_number: Optional corrected lot from list_drug_lots; expiration_date
                is derived from it and the whole corrected cumulative is drawn from it.
            corrected_pharmacist: Optional corrected active roster name; becomes the wire
                pharmacist.
            corrected_dispensed_at: Optional corrected actual latest dispensing time, ISO 8601
                UTC at or before current_time and at or after prescribed_at.

        Returns:
            The exported 14-key confirmation wire: dispensing_id, revision,
            supersedes_revision, status, prescription_id, prescription_revision, patient_id,
            drug_code, quantity_dispensed, quantity_unit, lot_number, expiration_date,
            dispensed_at, pharmacist.
        """
        try:
            did = _req_str(dispensing_id, "dispensing_id")
            if not isinstance(cancel, bool):
                raise ValueError("cancel must be a boolean")
            corrected_qty = (
                _req_number(corrected_quantity_dispensed, "corrected_quantity_dispensed")
                if corrected_quantity_dispensed is not None
                else None
            )
            if corrected_lot_number is not None:
                _req_str(corrected_lot_number, "corrected_lot_number")
            if corrected_pharmacist is not None:
                _req_str(corrected_pharmacist, "corrected_pharmacist")
            if corrected_dispensed_at is not None and not isinstance(corrected_dispensed_at, str):
                raise ValueError("corrected_dispensed_at must be an ISO 8601 UTC string")
        except ValueError as exc:
            return _err("invalid_argument", str(exc))

        data = self.config.model_dump()
        rows = _dispensing_groups(data).get(did)
        if not rows:
            return _err(
                "unknown_dispensing_record",
                f"dispensing_id {did!r} is not recorded; use dispense_prescription or "
                f"list_dispensing_records to obtain a recorded dispensing_id",
                "dispensing_id",
            )
        latest = rows[-1]
        now_text = self.config.current_time

        if latest["status"] == "CANCELLED":
            return _err(
                "terminal_dispensing_record",
                f"Dispensing {did} revision {latest['revision']} is CANCELLED and cannot be "
                f"revised; a terminal cancellation ends the record, so record any replacement "
                f"fill under a new dispensing_id",
                "dispensing_id",
            )

        if cancel:
            if any(
                value is not None
                for value in (
                    corrected_quantity_dispensed,
                    corrected_lot_number,
                    corrected_pharmacist,
                    corrected_dispensed_at,
                )
            ):
                return _err(
                    "cancel_with_correction",
                    "cancel=true may not be combined with a corrected_* value; send either a "
                    "terminal CANCELLED revision or a correction",
                    "cancel",
                )
            sent_rows = [row for row in rows if row["confirmation_sent_at"] is not None]
            if not sent_rows:
                return _err(
                    "dispensing_not_sent",
                    f"dispensing {did} has no exported revision, so nothing can be retired on "
                    f"the wire; discard it with void_unsent_dispensing_record instead",
                    "dispensing_id",
                )
            last_sent = sent_rows[-1]
            if _dec(last_sent["quantity_dispensed"]) <= 0:
                return _err(
                    "nothing_dispensed",
                    f"dispensing {did} reports no dispensed quantity, so there is no fill to "
                    f"cancel on the wire",
                    "dispensing_id",
                )
            current_rx = _rx_current(data, last_sent["prescription_id"])
            revision_current = (
                current_rx is not None
                and current_rx["revision"] == last_sent["prescription_revision"]
            )
            # The record currently holds the latest revision's lots. A cancelled wire holds the
            # last sent revision's lots when the named revision is still current, and nothing at
            # all when it was superseded (or its prescription is terminally cancelled), because
            # then a replacement fill must move that stock and consume that authorization once.
            held_stock = {
                k: _dec(v) for k, v in (latest.get("stock_consumed") or {}).items()
            }
            target_stock = (
                {k: _dec(v) for k, v in (last_sent.get("stock_consumed") or {}).items()}
                if revision_current
                else {}
            )
            lot_keys: List[str] = []
            for key_lot in list(held_stock) + list(target_stock):
                if key_lot not in lot_keys:
                    lot_keys.append(key_lot)
            for key_lot in lot_keys:
                change = held_stock.get(key_lot, Decimal(0)) - target_stock.get(
                    key_lot, Decimal(0)
                )
                if change == 0:
                    continue
                lot_row = data["drug_lots"].get(key_lot)
                if lot_row is None:
                    return _err(
                        "unknown_lot",
                        f"dispensing {did} holds lot {key_lot!r}, which is no longer in stock; "
                        f"cannot reconcile {_to_float(abs(change))} "
                        f"{latest['quantity_unit']} against it",
                        "dispensing_id",
                    )
                available = _dec(lot_row["quantity_on_hand"]) + change
                if available < 0:
                    return _err(
                        "insufficient_stock",
                        f"lot {key_lot} has "
                        f"{_to_float(_dec(lot_row['quantity_on_hand']))} "
                        f"{lot_row['quantity_unit']} on hand; cancelling dispensing {did} must "
                        f"draw {_to_float(-change)} more from it than the record holds",
                        "dispensing_id",
                    )
                lot_row["quantity_on_hand"] = _to_float(available)
            record = copy.deepcopy(last_sent)
            record["status"] = "CANCELLED"
            record["revision"] = last_sent["revision"] + 1
            record["supersedes_revision"] = last_sent["revision"]
            record["confirmation_sent_at"] = now_text
            if revision_current:
                record["stock_consumed"] = {
                    k: _to_float(v) for k, v in target_stock.items() if v != 0
                }
            else:
                record["counts_against_cap"] = False
                record["stock_consumed"] = {}
            key = f"{did}#{record['revision']}"
            data["dispensing_records"][key] = record
            try:
                self.config = MainModel(**data)
            except Exception as exc:  # pragma: no cover
                return _err("validation_failed", f"the cancellation could not be stored: {exc}")
            return _dispensing_wire(self.config.dispensing_records[key].model_dump())

        rx_history = _rx_rows(data, latest["prescription_id"])
        rx = next(
            (row for row in rx_history if row["revision"] == latest["prescription_revision"]),
            None,
        )
        if rx is None:
            return _err(
                "unknown_prescription_revision",
                f"dispensing {did} names prescription {latest['prescription_id']} revision "
                f"{latest['prescription_revision']}, which has not been received",
            )
        if any(row["status"] == "CANCELLED" for row in rx_history):
            return _err(
                "prescription_cancelled",
                f"prescription {latest['prescription_id']} has a terminal CANCELLED revision; "
                f"the confirmation cannot be sent — discard any unsent draft with "
                f"void_unsent_dispensing_record",
                "dispensing_id",
            )
        current_rx = _rx_current(data, latest["prescription_id"])
        if current_rx is None or current_rx["revision"] != latest["prescription_revision"]:
            replacement = current_rx["revision"] if current_rx else None
            return _err(
                "prescription_revision_superseded",
                f"dispensing {did} names {latest['prescription_id']} revision "
                f"{latest['prescription_revision']}, which is not the current fillable revision "
                f"({replacement}); retire this record with cancel=true when any revision was "
                f"exported, or discard it with void_unsent_dispensing_record when nothing was "
                f"sent, then record a new fill under the current revision",
                "dispensing_id",
            )

        corrections_given = any(
            value is not None
            for value in (
                corrected_quantity_dispensed,
                corrected_lot_number,
                corrected_pharmacist,
                corrected_dispensed_at,
            )
        )
        if latest["confirmation_sent_at"] is not None and not corrections_given:
            return _err(
                "duplicate_export",
                f"dispensing {did} revision {latest['revision']} was already exported at "
                f"{latest['confirmation_sent_at']}; supply a correction to send a new revision",
                "dispensing_id",
            )

        target_total = (
            corrected_qty if corrected_qty is not None else _dec(latest["quantity_dispensed"])
        )
        if target_total <= 0:
            return _err(
                "invalid_quantity",
                f"quantity_dispensed must be positive, got {_to_float(target_total)}",
                "corrected_quantity_dispensed",
            )
        lot_key = corrected_lot_number if corrected_lot_number is not None else latest["lot_number"]
        lot = data["drug_lots"].get(lot_key)
        if lot is None:
            return _err(
                "unknown_lot",
                f"lot_number {lot_key!r} is not in pharmacy stock; known lots are "
                f"{sorted(data['drug_lots'])}",
                "corrected_lot_number",
            )
        if lot["drug_code"] != latest["drug_code"]:
            return _err(
                "lot_drug_mismatch",
                f"lot {lot_key} stocks {lot['drug_code']}, but the confirmation is for "
                f"{latest['drug_code']}",
                "corrected_lot_number",
            )

        try:
            disp_dt = (
                _iso(corrected_dispensed_at)
                if corrected_dispensed_at is not None
                else _iso(latest["dispensed_at"])
            )
            prescribed_dt = _iso(rx["prescribed_at"])
            expiration = _parse_date(lot["expiration_date"])
        except (ValueError, TypeError):
            return _err(
                "invalid_dispensed_at",
                f"dispensed_at could not be read as an ISO 8601 UTC timestamp",
                "corrected_dispensed_at",
            )
        now = _iso(now_text)
        if disp_dt > now:
            return _err(
                "invalid_dispensed_at",
                f"dispensed_at {_canon(disp_dt)} is after current_time {now_text}; dispensed_at "
                f"must record when the drug was actually dispensed",
                "corrected_dispensed_at",
            )
        if disp_dt < prescribed_dt:
            return _err(
                "invalid_dispensed_at",
                f"dispensed_at {_canon(disp_dt)} is before prescribed_at {rx['prescribed_at']}",
                "corrected_dispensed_at",
            )
        fill_date = _denver_date(disp_dt)
        if expiration < fill_date:
            return _err(
                "lot_expired",
                f"lot {lot_key} expired {lot['expiration_date']} and may not be dispensed on "
                f"{fill_date.isoformat()} (America/Denver); choose another unexpired lot",
                "corrected_lot_number",
            )
        issue_limit = _add_year(_denver_date(prescribed_dt))
        if fill_date > issue_limit:
            return _err(
                "issue_date_limit_exceeded",
                f"prescription {latest['prescription_id']} was issued {rx['prescribed_at']} and "
                f"may not be dispensed after {issue_limit.isoformat()} (America/Denver)",
                "corrected_dispensed_at",
            )

        pharmacist = (
            corrected_pharmacist
            if corrected_pharmacist is not None
            else latest["pharmacist"]
        )
        entry = data["pharmacists"].get(pharmacist)
        if entry is None:
            return _err(
                "unknown_pharmacist",
                f"pharmacist {pharmacist!r} is not on the roster; known names are "
                f"{sorted(data['pharmacists'])}",
                "corrected_pharmacist",
            )
        if not entry["active"]:
            return _err(
                "inactive_pharmacist",
                f"pharmacist {pharmacist!r} is not an active pharmacist",
                "corrected_pharmacist",
            )

        previous_stock = {
            k: _dec(v) for k, v in (latest.get("stock_consumed") or {}).items()
        }
        stock = {lot_key: target_total}
        lot_keys: List[str] = []
        for key_lot in list(previous_stock) + list(stock):
            if key_lot not in lot_keys:
                lot_keys.append(key_lot)
        for key_lot in lot_keys:
            previous_amount = previous_stock.get(key_lot, Decimal(0))
            new_amount = stock.get(key_lot, Decimal(0))
            if previous_amount == new_amount:
                continue
            stock_lot = data["drug_lots"].get(key_lot)
            if stock_lot is None:
                return _err(
                    "unknown_lot",
                    f"lot {key_lot!r} is not in pharmacy stock",
                    "corrected_lot_number",
                )
            available = (
                _dec(stock_lot["quantity_on_hand"]) + previous_amount - new_amount
            )
            if available < 0:
                return _err(
                    "insufficient_stock",
                    f"lot {key_lot} has "
                    f"{_to_float(_dec(stock_lot['quantity_on_hand']))} "
                    f"{stock_lot['quantity_unit']} on hand and the record holds "
                    f"{_to_float(previous_amount)} from it; the confirmation names one lot and "
                    f"must cover the corrected cumulative {_to_float(new_amount)} "
                    f"{latest['quantity_unit']}. Correct to a smaller cumulative quantity or "
                    f"choose another lot",
                    "corrected_lot_number",
                )
            stock_lot["quantity_on_hand"] = _to_float(available)

        other = _consumed_for_prescription(
            data, latest["prescription_id"], exclude_dispensing_id=did
        )
        cap = _dec(rx["quantity"]) * (_dec(rx["refills"]) + 1)
        if other + target_total > cap:
            return _err(
                "quantity_cap_exceeded",
                f"{latest['prescription_id']} authorizes {_to_float(cap)} "
                f"{latest['quantity_unit']} (quantity {rx['quantity']} x "
                f"{int(rx['refills']) + 1}); {_to_float(other)} dispensed by other fills and "
                f"{_to_float(target_total)} for this record",
                "corrected_quantity_dispensed",
            )

        new_status = "PARTIAL" if target_total < _dec(rx["quantity"]) else "DISPENSED"
        if latest["confirmation_sent_at"] is not None:
            unchanged = (
                _dec(latest["quantity_dispensed"]) == target_total
                and latest["lot_number"] == lot_key
                and latest["pharmacist"] == pharmacist
                and latest["dispensed_at"] == _canon(disp_dt)
                and latest["status"] == new_status
            )
            if unchanged:
                return _err(
                    "duplicate_export",
                    f"dispensing {did} revision {latest['revision']} would be re-sent unchanged; "
                    f"supply a different correction or cancel the record",
                    "dispensing_id",
                )

        record = copy.deepcopy(latest)
        record["status"] = new_status
        record["quantity_dispensed"] = _to_float(target_total)
        record["lot_number"] = lot_key
        record["expiration_date"] = lot["expiration_date"]
        record["dispensed_at"] = _canon(disp_dt)
        record["pharmacist"] = pharmacist
        record["stock_consumed"] = {k: _to_float(v) for k, v in stock.items() if v != 0}
        record["confirmation_sent_at"] = now_text
        if latest["confirmation_sent_at"] is not None:
            record["revision"] = latest["revision"] + 1
            record["supersedes_revision"] = latest["revision"]
        key = f"{did}#{record['revision']}"
        data["dispensing_records"][key] = record
        try:
            self.config = MainModel(**data)
        except Exception as exc:  # pragma: no cover
            return _err("validation_failed", f"the confirmation could not be stored: {exc}")
        return _dispensing_wire(self.config.dispensing_records[key].model_dump())

    # ------------------------------------------------------------------ void #
    @tool
    def void_unsent_dispensing_record(self, dispensing_id: str) -> dict:
        """Discard a recorded but never-exported dispensing record and restore its stock.

        Use it when a fill was mis-recorded before any confirmation left the pharmacy, so
        known-wrong values are never sent. If any revision of the record has already been
        exported the call is refused; send a terminal CANCELLED revision with
        export_dispensing_confirmation instead. The next fill for the same prescription
        revision receives a new dispensing_id.

        Args:
            dispensing_id: Unsent dispensing business ID from list_dispensing_records.

        Returns:
            dispensing_id, voided_revisions, and stock_restored entries giving lot_number,
            quantity and quantity_unit returned to each lot.
        """
        try:
            did = _req_str(dispensing_id, "dispensing_id")
        except ValueError as exc:
            return _err("invalid_argument", str(exc))

        data = self.config.model_dump()
        rows = _dispensing_groups(data).get(did)
        if not rows:
            return _err(
                "unknown_dispensing_record",
                f"dispensing_id {did!r} is not recorded; use list_dispensing_records to obtain "
                f"a recorded dispensing_id",
                "dispensing_id",
            )
        if any(row["confirmation_sent_at"] is not None for row in rows):
            return _err(
                "dispensing_already_sent",
                f"dispensing {did} already has an exported revision; use "
                f"export_dispensing_confirmation with cancel=true instead",
                "dispensing_id",
            )

        latest = rows[-1]
        stock_restored = []
        for lot_key, amount in (latest.get("stock_consumed") or {}).items():
            quantity = _dec(amount)
            if quantity == 0:
                continue
            lot = data["drug_lots"].get(lot_key)
            if lot is None:
                return _err(
                    "unknown_lot",
                    f"dispensing {did} consumed lot {lot_key!r}, which is no longer in stock; "
                    f"cannot restore {_to_float(quantity)}",
                    "dispensing_id",
                )
            lot["quantity_on_hand"] = _to_float(_dec(lot["quantity_on_hand"]) + quantity)
            stock_restored.append(
                {
                    "lot_number": lot_key,
                    "quantity": _to_float(quantity),
                    "quantity_unit": lot["quantity_unit"],
                }
            )

        voided = sorted(row["revision"] for row in rows)
        for key in [k for k, row in data["dispensing_records"].items() if row["dispensing_id"] == did]:
            del data["dispensing_records"][key]
        try:
            self.config = MainModel(**data)
        except Exception as exc:  # pragma: no cover
            return _err("validation_failed", f"the void could not be stored: {exc}")
        return {
            "dispensing_id": did,
            "voided_revisions": voided,
            "stock_restored": stock_restored,
        }


TOOL_CLASS = RivertonPetPharmacy
