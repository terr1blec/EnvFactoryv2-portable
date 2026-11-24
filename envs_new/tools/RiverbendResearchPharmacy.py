"""Riverbend Research Pharmacy agent environment (protocol ONC-2026-014).

Research-pharmacy console: sponsor drug-shipment import, kit receipt and accountability,
subject dispensing, and versioned dispensing/return/correction/void confirmations.
"""

import math
from datetime import date, datetime, timedelta, timezone
from typing import Dict, List, Literal, Optional, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool

try:  # pragma: no cover - tzdata is normally available
    from zoneinfo import ZoneInfo

    _EASTERN = ZoneInfo("America/New_York")
except Exception:  # pragma: no cover
    _EASTERN = None


# ---------------------------------------------------------------------------
# Shared helpers
# ---------------------------------------------------------------------------

def _parse_dt(value):
    """Parse an ISO 8601 timestamp with an explicit UTC offset."""
    if not isinstance(value, str) or not value.strip():
        raise ValueError("timestamp must be a non-empty ISO 8601 string")
    text = value.strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    parsed = datetime.fromisoformat(text)
    if parsed.tzinfo is None:
        raise ValueError("timestamp must include a UTC offset")
    return parsed.astimezone(timezone.utc)


def _fmt_dt(moment):
    """Render a datetime as an ISO 8601 UTC string."""
    moment = moment.astimezone(timezone.utc)
    text = moment.strftime("%Y-%m-%dT%H:%M:%S")
    if moment.microsecond:
        text += ".%06d" % moment.microsecond
    return text + "Z"


def _parse_date(value):
    """Parse a YYYY-MM-DD calendar date."""
    if not isinstance(value, str):
        raise ValueError("date must be a YYYY-MM-DD string")
    return datetime.strptime(value.strip(), "%Y-%m-%d").date()


def _nth_sunday(year, month, n):
    first = datetime(year, month, 1, tzinfo=timezone.utc)
    offset = (6 - first.weekday()) % 7
    return first + timedelta(days=offset + 7 * (n - 1))


def _eastern(moment):
    """Return an aware datetime expressed in America/New_York."""
    if _EASTERN is not None:
        return moment.astimezone(_EASTERN)
    year = moment.year
    dst_start = _nth_sunday(year, 3, 2) + timedelta(hours=7)
    dst_end = _nth_sunday(year, 11, 1) + timedelta(hours=6)
    hours = -4 if dst_start <= moment < dst_end else -5
    return moment.astimezone(timezone(timedelta(hours=hours)))


def _eastern_date(moment):
    return _eastern(moment).date()


def _eastern_midnight_utc(day):
    """UTC instant of 00:00 America/New_York on the given date."""
    midday = datetime(day.year, day.month, day.day, 12, 0, 0, tzinfo=timezone.utc)
    offset = _eastern(midday).utcoffset()
    naive = datetime(day.year, day.month, day.day, 0, 0, 0)
    return (naive - offset).replace(tzinfo=timezone.utc)


def _is_int(value):
    return isinstance(value, int) and not isinstance(value, bool)


def _is_number(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    return math.isfinite(float(value))


def _err(code, message, field=None):
    error = {"code": code, "message": message}
    if field is not None:
        error["field"] = field
    return {"success": False, "error": error}


# ---------------------------------------------------------------------------
# Closed vocabularies
# ---------------------------------------------------------------------------

ShipmentStatus = Literal["PREPARED", "IN_TRANSIT", "RECEIVED", "VOID"]
KitStatus = Literal[
    "IN_TRANSIT", "AVAILABLE", "QUARANTINED", "DISPENSED", "RETURNED", "VOID"
]
QuarantineReason = Literal[
    "TEMPERATURE_EXCURSION",
    "EXPIRED",
    "LABEL_UNVERIFIED",
    "DAMAGED",
    "DUPLICATE_IDENTITY",
    "SHIPMENT_VOID",
    "RECEIPT_CORRECTION",
    "DISPENSING_VOID_UNACCOUNTED",
]
ConfirmationStatus = Literal["DISPENSED", "RETURNED", "VOID"]
DraftChangeType = Literal["NEW", "RETURN", "CORRECTION", "VOID"]
DraftStatus = Literal["DRAFT", "EXPORTED", "DISCARDED"]
ReturnCondition = Literal["INTACT", "DAMAGED", "TEMPERATURE_EXCURSION"]
VoidReason = Literal[
    "DATA_ENTRY_ERROR", "DUPLICATE_RECORD", "WRONG_KIT", "SUBJECT_NOT_DISPENSED"
]
KitCustody = Literal[
    "NEVER_LEFT_PHARMACY", "LEFT_UNACCOUNTED", "RETURNED_TO_PHARMACY"
]
ReceiptAssessment = Literal["ACCEPTED", "QUARANTINED"]
ReceiptStatus = Literal["ACTIVE", "CORRECTED"]
SubjectReferenceStatus = Literal["ACTIVE", "CLOSED"]


# ---------------------------------------------------------------------------
# Schema
# ---------------------------------------------------------------------------

class PharmacyReference(BaseModel):
    protocol_id: str = Field(default="ONC-2026-014", description="Protocol business identifier.")
    protocol_title: str = Field(
        default="RB-014: A Phase II Study of Targeted Therapy in Advanced Solid Tumors",
        description="Protocol title.",
    )
    phase: Literal["I", "II", "III", "IV"] = Field(default="II", description="Protocol phase.")
    current_protocol_version: int = Field(default=3, ge=1, description="Current protocol version.")
    protocol_effective_date: str = Field(
        default="2026-09-01",
        pattern=r"^\d{4}-\d{2}-\d{2}$",
        description="Protocol effective date (America/New_York calendar date).",
    )
    protocol_status: Literal["ACTIVE", "SUSPENDED", "CLOSED"] = Field(
        default="ACTIVE", description="Protocol status."
    )
    sponsor_id: str = Field(default="SPN-0042", description="Sponsor identifier.")
    sponsor_name: str = Field(default="Helix Oncology Research", description="Sponsor name.")
    site_id: Literal["SITE-RB-03"] = Field(default="SITE-RB-03", description="Site identifier.")
    site_name: str = Field(default="Riverbend Cancer Center", description="Site name.")
    pharmacy_id: Literal["PHM-RB-02"] = Field(
        default="PHM-RB-02", description="Pharmacy identifier of this operator."
    )
    pharmacy_name: str = Field(default="Riverbend Research Pharmacy", description="Pharmacy name.")
    principal_investigator_id: str = Field(
        default="INV-0027", description="Principal investigator identifier."
    )
    principal_investigator_name: str = Field(
        default="Riverbend Site Investigator", description="Principal investigator name."
    )
    quantity_unit: Literal["kit"] = Field(default="kit", description="Closed quantity unit.")
    storage_condition_code: Literal["REFRIGERATED_2_8C"] = Field(
        default="REFRIGERATED_2_8C", description="Simulator-local storage reference code."
    )
    storage_min_c: float = Field(default=2.0, description="Inclusive lower storage bound, Celsius.")
    storage_max_c: float = Field(default=8.0, description="Inclusive upper storage bound, Celsius.")
    storage_unit: Literal["C"] = Field(default="C", description="Storage temperature unit.")
    shipment_statuses: List[ShipmentStatus] = Field(
        default_factory=lambda: ["PREPARED", "IN_TRANSIT", "RECEIVED", "VOID"],
        description="Accepted sponsor shipment statuses.",
    )
    kit_statuses: List[KitStatus] = Field(
        default_factory=lambda: [
            "IN_TRANSIT", "AVAILABLE", "QUARANTINED", "DISPENSED", "RETURNED", "VOID"
        ],
        description="Local kit status vocabulary.",
    )
    confirmation_statuses: List[ConfirmationStatus] = Field(
        default_factory=lambda: ["DISPENSED", "RETURNED", "VOID"],
        description="Dispensing confirmation status vocabulary.",
    )
    receipt_assessments: List[ReceiptAssessment] = Field(
        default_factory=lambda: ["ACCEPTED", "QUARANTINED"],
        description="Receipt temperature assessment vocabulary.",
    )
    return_conditions: List[ReturnCondition] = Field(
        default_factory=lambda: ["INTACT", "DAMAGED", "TEMPERATURE_EXCURSION"],
        description="Subject return condition vocabulary.",
    )
    void_reasons: List[VoidReason] = Field(
        default_factory=lambda: [
            "DATA_ENTRY_ERROR", "DUPLICATE_RECORD", "WRONG_KIT", "SUBJECT_NOT_DISPENSED"
        ],
        description="Void reason vocabulary.",
    )
    previous_kit_dispositions: List[KitCustody] = Field(
        default_factory=lambda: [
            "NEVER_LEFT_PHARMACY", "RETURNED_TO_PHARMACY", "LEFT_UNACCOUNTED"
        ],
        description="Allowed disposition of a former kit on a correction.",
    )
    kit_custody_options: List[KitCustody] = Field(
        default_factory=lambda: [
            "NEVER_LEFT_PHARMACY", "LEFT_UNACCOUNTED", "RETURNED_TO_PHARMACY"
        ],
        description="Custody outcomes accepted on a terminal void.",
    )


class ReceivedDrugShipment(BaseModel):
    shipment_id: str = Field(default="", description="Sponsor business shipment identifier.")
    shipment_version: int = Field(default=1, ge=1, description="Sponsor shipment version.")
    protocol_id: Literal["ONC-2026-014"] = Field(
        default="ONC-2026-014", description="Protocol identifier carried by the shipment."
    )
    protocol_version: Literal[3] = Field(
        default=3, description="Protocol version carried by the shipment."
    )
    site_id: Literal["SITE-RB-03"] = Field(default="SITE-RB-03", description="Receiving site.")
    pharmacy_id: Literal["PHM-RB-02"] = Field(
        default="PHM-RB-02", description="Receiving pharmacy."
    )
    kit_ids: List[str] = Field(default_factory=list, description="Distinct kit identifiers.")
    quantity: int = Field(default=0, ge=0, description="Integer count of kits shipped.")
    unit: Literal["kit"] = Field(default="kit", description="Closed quantity unit.")
    ship_date: str = Field(
        default="2026-01-01",
        pattern=r"^\d{4}-\d{2}-\d{2}$",
        description="Sponsor ship date (America/New_York calendar date).",
    )
    temperature_c: float = Field(default=0.0, description="Recorded shipment temperature, Celsius.")
    status: ShipmentStatus = Field(default="IN_TRANSIT", description="Sponsor shipment status.")
    imported_at: str = Field(default="", description="ISO 8601 UTC import timestamp.")
    is_current: bool = Field(default=False, description="True for the highest version of the shipment_id.")


class DrugShipmentReceipt(BaseModel):
    receipt_id: str = Field(default="", description="Local receipt identifier.")
    shipment_id: str = Field(default="", description="Shipment received against.")
    shipment_version: int = Field(default=1, ge=1, description="Exact shipment version received.")
    kit_ids: List[str] = Field(default_factory=list, description="Kit identifiers covered by the receipt.")
    received_at: str = Field(default="", description="ISO 8601 UTC physical receipt instant.")
    received_by: str = Field(default="", description="Signed-in pharmacist recorded as receiver.")
    temperature_c: float = Field(default=0.0, description="Shipment temperature used for the assessment.")
    storage_condition: Literal["REFRIGERATED_2_8C"] = Field(
        default="REFRIGERATED_2_8C", description="Local storage reference code."
    )
    temperature_assessment: ReceiptAssessment = Field(
        default="QUARANTINED", description="ACCEPTED or QUARANTINED."
    )
    status: ReceiptStatus = Field(default="ACTIVE", description="ACTIVE or CORRECTED.")
    superseded_by_receipt_id: Optional[str] = Field(
        default=None, description="Replacement receipt identifier when corrected."
    )


class Kit(BaseModel):
    kit_id: str = Field(default="", description="Unique physical kit identifier.")
    receipt_id: Optional[str] = Field(default=None, description="Receipt that activated the kit.")
    shipment_id: str = Field(default="", description="Shipment the kit belongs to.")
    shipment_version: int = Field(default=1, ge=1, description="Shipment version the kit belongs to.")
    protocol_id: Literal["ONC-2026-014"] = Field(default="ONC-2026-014", description="Protocol identifier.")
    protocol_version: Literal[3] = Field(default=3, description="Protocol version.")
    lot_number: Optional[str] = Field(default=None, description="Local lot number from the physical label.")
    expiration_date: Optional[str] = Field(
        default=None,
        pattern=r"^\d{4}-\d{2}-\d{2}$",
        description="Local expiry date (America/New_York calendar date).",
    )
    storage_condition: Literal["REFRIGERATED_2_8C"] = Field(
        default="REFRIGERATED_2_8C", description="Local storage reference code."
    )
    status: KitStatus = Field(default="IN_TRANSIT", description="Current kit accountability status.")
    quarantine_reason: Optional[QuarantineReason] = Field(
        default=None, description="Reason for the current quarantine hold."
    )
    current_dispensing_id: Optional[str] = Field(
        default=None, description="Current dispensing confirmation business identifier."
    )
    current_dispensing_version: Optional[int] = Field(
        default=None, description="Current dispensing confirmation version."
    )
    quarantined_at: Optional[str] = Field(default=None, description="ISO 8601 UTC quarantine instant.")
    released_at: Optional[str] = Field(default=None, description="ISO 8601 UTC last release instant.")
    last_updated_at: str = Field(default="", description="ISO 8601 UTC last status change.")


class SubjectDispensingReference(BaseModel):
    subject_id: str = Field(default="", description="Site-reported subject identifier.")
    protocol_id: Literal["ONC-2026-014"] = Field(default="ONC-2026-014", description="Protocol identifier.")
    protocol_version: Literal[3] = Field(default=3, description="Protocol version.")
    status: SubjectReferenceStatus = Field(default="ACTIVE", description="ACTIVE or CLOSED.")
    source: Literal["SITE_REPORTED"] = Field(default="SITE_REPORTED", description="Reference source.")
    recorded_at: str = Field(default="", description="ISO 8601 UTC first-recorded instant.")
    updated_at: str = Field(default="", description="ISO 8601 UTC last status change instant.")


class DispensingDraft(BaseModel):
    draft_id: str = Field(default="", description="Local draft identifier.")
    change_type: DraftChangeType = Field(default="NEW", description="NEW, RETURN, CORRECTION or VOID.")
    dispensing_id: str = Field(default="", description="Dispensing business identifier to export under.")
    base_version: int = Field(default=0, ge=0, description="Current confirmation version the draft is based on.")
    subject_id: str = Field(default="", description="Subject identifier to place on the confirmation.")
    kit_id: str = Field(default="", description="Kit identifier to place on the confirmation.")
    dose_mg: Union[int, float] = Field(default=0, description="Dose in milligrams, stored as supplied.")
    quantity: int = Field(default=1, ge=1, description="Kit count; fixed at 1.")
    unit: Literal["kit"] = Field(default="kit", description="Closed quantity unit.")
    dispensed_at: str = Field(default="", description="ISO 8601 UTC custody-transfer instant.")
    returned_at: Optional[str] = Field(default=None, description="ISO 8601 UTC return instant (local only).")
    return_condition: Optional[ReturnCondition] = Field(
        default=None, description="Return condition for a RETURN draft (local only)."
    )
    void_reason: Optional[VoidReason] = Field(default=None, description="Void reason (local only).")
    kit_custody: Optional[KitCustody] = Field(default=None, description="Void custody outcome (local only).")
    previous_kit_disposition: Optional[KitCustody] = Field(
        default=None, description="Former-kit disposition when a correction changes kit (local only)."
    )
    restore_dispensed: bool = Field(default=False, description="True when a correction reverses a return.")
    status: DraftStatus = Field(default="DRAFT", description="DRAFT, EXPORTED or DISCARDED.")
    created_at: str = Field(default="", description="ISO 8601 UTC draft creation instant.")
    exported_confirmation_version: Optional[int] = Field(
        default=None, description="Confirmation version produced or returned at export."
    )
    discarded_at: Optional[str] = Field(default=None, description="ISO 8601 UTC discard instant.")


class DispensingConfirmation(BaseModel):
    dispensing_id: str = Field(default="", description="Pharmacy dispensing business identifier.")
    dispensing_version: int = Field(default=1, ge=1, description="Confirmation version.")
    protocol_id: Literal["ONC-2026-014"] = Field(default="ONC-2026-014", description="Protocol identifier.")
    protocol_version: Literal[3] = Field(default=3, description="Protocol version.")
    site_id: Literal["SITE-RB-03"] = Field(default="SITE-RB-03", description="Site identifier.")
    subject_id: str = Field(default="", description="Subject identifier supplied for the dispensing.")
    kit_id: str = Field(default="", description="Kit identifier supplied for the dispensing.")
    dispensed_at: str = Field(default="", description="ISO 8601 UTC custody-transfer instant.")
    dose_mg: Union[int, float] = Field(default=0, description="Dose in milligrams, stored as supplied.")
    quantity: int = Field(default=1, ge=1, description="Kit count; fixed at 1.")
    unit: Literal["kit"] = Field(default="kit", description="Closed quantity unit.")
    status: ConfirmationStatus = Field(default="DISPENSED", description="DISPENSED, RETURNED or VOID.")
    returned_at: Optional[str] = Field(default=None, description="Local return instant (outside the wire).")
    return_condition: Optional[ReturnCondition] = Field(
        default=None, description="Local return condition (outside the wire)."
    )
    void_reason: Optional[VoidReason] = Field(default=None, description="Local terminal void reason.")
    created_by: str = Field(default="", description="Signed-in pharmacist who exported the version.")
    exported_at: str = Field(default="", description="ISO 8601 UTC export instant.")
    return_id: Optional[str] = Field(default=None, description="Local return event linked to this version.")
    is_current: bool = Field(default=False, description="True for the highest version of the dispensing_id.")


class DispensingReturn(BaseModel):
    return_id: str = Field(default="", description="Local return event identifier.")
    dispensing_id: str = Field(default="", description="Dispensing business identifier returned against.")
    kit_id: str = Field(default="", description="Kit identifier returned.")
    returned_at: str = Field(default="", description="ISO 8601 UTC return instant (outside the wire).")
    quantity_returned: int = Field(default=1, ge=1, description="Kits returned; fixed at 1.")
    condition: ReturnCondition = Field(default="INTACT", description="Return condition.")
    recorded_by: str = Field(default="", description="Signed-in pharmacist who exported the return.")
    status: Literal["ACTIVE", "CORRECTED"] = Field(default="ACTIVE", description="ACTIVE or CORRECTED.")


class MainModel(BaseModel):
    current_time: str = Field(
        default="2026-09-14T13:00:00+00:00", description="Environment clock, ISO 8601 UTC."
    )
    reference: PharmacyReference = Field(
        default_factory=PharmacyReference, description="Static pharmacy reference data."
    )
    drug_shipments: Dict[str, ReceivedDrugShipment] = Field(
        default_factory=dict, description="Received sponsor shipment versions keyed by 'shipment_id#version'."
    )
    receipts: Dict[str, DrugShipmentReceipt] = Field(
        default_factory=dict, description="Local custody receipts keyed by receipt_id."
    )
    kits: Dict[str, Kit] = Field(default_factory=dict, description="Physical kits keyed by kit_id.")
    subject_references: Dict[str, SubjectDispensingReference] = Field(
        default_factory=dict, description="Site-reported subject keying aids keyed by subject_id."
    )
    dispensing_drafts: Dict[str, DispensingDraft] = Field(
        default_factory=dict, description="Unsent dispensing intent drafts keyed by draft_id."
    )
    dispensing_confirmations: Dict[str, DispensingConfirmation] = Field(
        default_factory=dict, description="Confirmation versions keyed by 'dispensing_id#version'."
    )
    dispensing_returns: Dict[str, DispensingReturn] = Field(
        default_factory=dict, description="Local return events keyed by return_id."
    )
    receipt_seq: int = Field(default=0, ge=0, description="Receipt identifier sequence.")
    draft_seq: int = Field(default=0, ge=0, description="Draft identifier sequence.")
    return_seq: int = Field(default=0, ge=0, description="Return identifier sequence.")


DATABASE_SCHEMA = [
    PharmacyReference,
    ReceivedDrugShipment,
    DrugShipmentReceipt,
    Kit,
    SubjectDispensingReference,
    DispensingDraft,
    DispensingConfirmation,
    DispensingReturn,
    MainModel,
]


AUTHORING_POLICY = {
    "seed": ["/reference"],
    "advance": [],
    "protected": [
        "/current_time",
        "/reference/protocol_id",
        "/reference/current_protocol_version",
        "/reference/sponsor_id",
        "/reference/site_id",
        "/reference/pharmacy_id",
        "/reference/quantity_unit",
    ],
    "collections": {
        "/receipts": {"key": "receipt_id", "counter": "/receipt_seq"},
        "/dispensing_drafts": {"key": "draft_id", "counter": "/draft_seq"},
        "/dispensing_returns": {"key": "return_id", "counter": "/return_seq"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Validate pharmacy link and currentness invariants for authoring writes."""
    shipments = after.get("drug_shipments") or {}
    receipts = after.get("receipts") or {}
    kits = after.get("kits") or {}
    drafts = after.get("dispensing_drafts") or {}
    confirmations = after.get("dispensing_confirmations") or {}
    returns = after.get("dispensing_returns") or {}

    for name, collection in (
        ("drug_shipments", shipments),
        ("receipts", receipts),
        ("kits", kits),
        ("subject_references", after.get("subject_references") or {}),
        ("dispensing_drafts", drafts),
        ("dispensing_confirmations", confirmations),
        ("dispensing_returns", returns),
    ):
        for key in (before.get(name) or {}):
            if key not in collection:
                raise ValueError(
                    "%s[%s] would be removed; pharmacy records are retained for audit." % (name, key)
                )

    for key, kit in kits.items():
        sid = kit.get("shipment_id")
        sver = kit.get("shipment_version")
        if "%s#%s" % (sid, sver) not in shipments:
            raise ValueError(
                "kits[%s].shipment_version %s would reference missing shipment version %s v%s."
                % (key, sver, sid, sver)
            )
        rid = kit.get("receipt_id")
        if rid is not None and rid not in receipts:
            raise ValueError(
                "kits[%s].receipt_id %s would reference missing receipt." % (key, rid)
            )
        did = kit.get("current_dispensing_id")
        if did is not None and not any(
            c.get("dispensing_id") == did for c in confirmations.values()
        ):
            raise ValueError(
                "kits[%s].current_dispensing_id %s would reference missing dispensing." % (key, did)
            )

    for key, receipt in receipts.items():
        if "%s#%s" % (receipt.get("shipment_id"), receipt.get("shipment_version")) not in shipments:
            raise ValueError(
                "receipts[%s] would reference missing shipment %s v%s."
                % (key, receipt.get("shipment_id"), receipt.get("shipment_version"))
            )

    for key, conf in confirmations.items():
        if conf.get("kit_id") not in kits:
            raise ValueError(
                "dispensing_confirmations[%s].kit_id %s would reference missing kit."
                % (key, conf.get("kit_id"))
            )

    for key, event in returns.items():
        if not any(
            c.get("dispensing_id") == event.get("dispensing_id") for c in confirmations.values()
        ):
            raise ValueError(
                "dispensing_returns[%s].dispensing_id %s would reference missing dispensing."
                % (key, event.get("dispensing_id"))
            )

    top_shipment = {}
    for ship in shipments.values():
        sid = ship.get("shipment_id")
        top_shipment[sid] = max(top_shipment.get(sid, 0), ship.get("shipment_version") or 0)
    for key, ship in shipments.items():
        expected = (ship.get("shipment_version") or 0) == top_shipment[ship.get("shipment_id")]
        if bool(ship.get("is_current")) != expected:
            raise ValueError(
                "drug_shipments[%s].is_current would be %s but version %s of %s is %s."
                % (
                    key,
                    ship.get("is_current"),
                    ship.get("shipment_version"),
                    ship.get("shipment_id"),
                    "current" if expected else "history",
                )
            )

    top_conf = {}
    for conf in confirmations.values():
        did = conf.get("dispensing_id")
        top_conf[did] = max(top_conf.get(did, 0), conf.get("dispensing_version") or 0)
    for key, conf in confirmations.items():
        expected = (conf.get("dispensing_version") or 0) == top_conf[conf.get("dispensing_id")]
        if bool(conf.get("is_current")) != expected:
            raise ValueError(
                "dispensing_confirmations[%s].is_current would be %s but version %s of %s is %s."
                % (
                    key,
                    conf.get("is_current"),
                    conf.get("dispensing_version"),
                    conf.get("dispensing_id"),
                    "current" if expected else "history",
                )
            )


def advance(state: dict, new_time: str) -> dict:
    """Advance the pharmacy clock; no time-driven custody effect is applied automatically."""
    moment = _parse_dt(new_time)
    updated = dict(state)
    updated["current_time"] = _fmt_dt(moment)
    return updated


# ---------------------------------------------------------------------------
# Environment
# ---------------------------------------------------------------------------

class RiverbendResearchPharmacy:
    """Research-pharmacy console for protocol ONC-2026-014 at PHM-RB-02."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # -- internal helpers ---------------------------------------------------

    def _copy(self):
        return MainModel(**self.config.model_dump())

    def _install(self, candidate):
        self.config = MainModel(**candidate.model_dump())

    def _now_dt(self):
        return _parse_dt(self.config.current_time)

    def _now_iso(self):
        return _fmt_dt(self._now_dt())

    def _actor(self):
        return "%s pharmacist" % self.config.reference.pharmacy_id

    @staticmethod
    def _shipment_key(shipment_id, shipment_version):
        return "%s#%s" % (shipment_id, shipment_version)

    @staticmethod
    def _confirmation_key(dispensing_id, dispensing_version):
        return "%s#%s" % (dispensing_id, dispensing_version)

    @staticmethod
    def _shipment_wire(shipment):
        return {
            "shipment_id": shipment.shipment_id,
            "shipment_version": shipment.shipment_version,
            "protocol_id": shipment.protocol_id,
            "protocol_version": shipment.protocol_version,
            "site_id": shipment.site_id,
            "pharmacy_id": shipment.pharmacy_id,
            "kit_ids": list(shipment.kit_ids),
            "quantity": shipment.quantity,
            "unit": shipment.unit,
            "ship_date": shipment.ship_date,
            "temperature_c": shipment.temperature_c,
            "status": shipment.status,
        }

    @staticmethod
    def _wire(confirmation):
        return {
            "dispensing_id": confirmation.dispensing_id,
            "dispensing_version": confirmation.dispensing_version,
            "protocol_id": confirmation.protocol_id,
            "protocol_version": confirmation.protocol_version,
            "site_id": confirmation.site_id,
            "subject_id": confirmation.subject_id,
            "kit_id": confirmation.kit_id,
            "dispensed_at": confirmation.dispensed_at,
            "dose_mg": confirmation.dose_mg,
            "quantity": confirmation.quantity,
            "unit": confirmation.unit,
            "status": confirmation.status,
        }

    @staticmethod
    def _kit_public(kit):
        return {
            "kit_id": kit.kit_id,
            "receipt_id": kit.receipt_id,
            "shipment_id": kit.shipment_id,
            "shipment_version": kit.shipment_version,
            "protocol_id": kit.protocol_id,
            "protocol_version": kit.protocol_version,
            "lot_number": kit.lot_number,
            "expiration_date": kit.expiration_date,
            "storage_condition": kit.storage_condition,
            "status": kit.status,
            "quarantine_reason": kit.quarantine_reason,
            "current_dispensing_id": kit.current_dispensing_id,
            "current_dispensing_version": kit.current_dispensing_version,
            "quarantined_at": kit.quarantined_at,
            "released_at": kit.released_at,
            "last_updated_at": kit.last_updated_at,
        }

    @staticmethod
    def _draft_public(draft):
        return {
            "draft_id": draft.draft_id,
            "change_type": draft.change_type,
            "dispensing_id": draft.dispensing_id,
            "base_version": draft.base_version,
            "subject_id": draft.subject_id,
            "kit_id": draft.kit_id,
            "dose_mg": draft.dose_mg,
            "quantity": draft.quantity,
            "unit": draft.unit,
            "dispensed_at": draft.dispensed_at,
            "returned_at": draft.returned_at,
            "return_condition": draft.return_condition,
            "void_reason": draft.void_reason,
            "kit_custody": draft.kit_custody,
            "previous_kit_disposition": draft.previous_kit_disposition,
            "restore_dispensed": draft.restore_dispensed,
            "status": draft.status,
            "created_at": draft.created_at,
            "exported_confirmation_version": draft.exported_confirmation_version,
            "discarded_at": draft.discarded_at,
        }

    def _next_id(self, state, field_name, prefix, width, taken):
        number = getattr(state, field_name) + 1
        candidate = "%s%0*d" % (prefix, width, number)
        while candidate in taken:
            number += 1
            candidate = "%s%0*d" % (prefix, width, number)
        setattr(state, field_name, number)
        return candidate

    @staticmethod
    def _shipment_top_version(state, shipment_id):
        versions = [
            s.shipment_version for s in state.drug_shipments.values() if s.shipment_id == shipment_id
        ]
        return max(versions) if versions else 0

    @staticmethod
    def _current_confirmation(state, dispensing_id):
        rows = [
            c for c in state.dispensing_confirmations.values() if c.dispensing_id == dispensing_id
        ]
        if not rows:
            return None
        return max(rows, key=lambda c: c.dispensing_version)

    @staticmethod
    def _refresh_confirmation_flags(state, dispensing_id):
        rows = [
            c for c in state.dispensing_confirmations.values() if c.dispensing_id == dispensing_id
        ]
        if not rows:
            return
        top = max(c.dispensing_version for c in rows)
        for row in rows:
            row.is_current = row.dispensing_version == top

    def _parse_kit_labels(self, labels, allowed_ids):
        parsed = {}
        if not isinstance(labels, list):
            raise ValueError("kit_labels must be a list of label objects.")
        for item in labels:
            if not isinstance(item, dict):
                raise ValueError("each kit_labels entry must be an object with kit_id, lot_number and expiration_date.")
            if "kit_id" not in item:
                raise ValueError("each kit_labels entry must carry a kit_id.")
            kit_id = item.get("kit_id")
            if not isinstance(kit_id, str) or not kit_id.strip():
                raise ValueError("kit_labels[].kit_id must be a non-empty string.")
            kit_id = kit_id.strip()
            if kit_id not in allowed_ids:
                raise ValueError(
                    "kit %s is not part of this shipment; accepted kit identifiers are %s."
                    % (kit_id, ", ".join(sorted(allowed_ids)))
                )
            if kit_id in parsed:
                raise ValueError("kit %s appears more than once in kit_labels." % kit_id)
            lot = item.get("lot_number")
            if lot is not None and not isinstance(lot, str):
                raise ValueError("kit_labels[].lot_number must be a string when supplied.")
            lot = lot.strip() if isinstance(lot, str) else ""
            expiry_value = item.get("expiration_date")
            expiry = None
            if expiry_value not in (None, ""):
                if not isinstance(expiry_value, str):
                    raise ValueError("kit_labels[].expiration_date must be a YYYY-MM-DD string when supplied.")
                try:
                    expiry = _parse_date(expiry_value).strftime("%Y-%m-%d")
                except ValueError:
                    raise ValueError(
                        "kit_labels[].expiration_date %r is not a valid YYYY-MM-DD date." % (expiry_value,)
                    )
            parsed[kit_id] = (lot or None, expiry)
        return parsed

    def _hold_kit(self, kit, disposition, now_iso, state):
        """Apply a custody outcome to a kit that is no longer held by a subject."""
        shipment = state.drug_shipments.get(
            self._shipment_key(kit.shipment_id, kit.shipment_version)
        )
        if disposition == "NEVER_LEFT_PHARMACY":
            reason = None
            if not kit.lot_number or not kit.expiration_date:
                reason = "LABEL_UNVERIFIED"
            elif _parse_date(kit.expiration_date) < _eastern_date(_parse_dt(now_iso)):
                reason = "EXPIRED"
            elif shipment is None or shipment.status == "VOID":
                reason = "SHIPMENT_VOID"
            if reason is None:
                if kit.status == "QUARANTINED":
                    kit.released_at = now_iso
                kit.status = "AVAILABLE"
                kit.quarantine_reason = None
                kit.quarantined_at = None
            else:
                kit.status = "QUARANTINED"
                kit.quarantine_reason = reason
                kit.quarantined_at = now_iso
        elif disposition == "RETURNED_TO_PHARMACY":
            kit.status = "RETURNED"
            kit.quarantine_reason = None
            kit.quarantined_at = None
        else:
            kit.status = "QUARANTINED"
            kit.quarantine_reason = "DISPENSING_VOID_UNACCOUNTED"
            kit.quarantined_at = now_iso
        kit.last_updated_at = now_iso

    # -- inbound shipment ---------------------------------------------------

    @tool
    def import_drug_shipment(
        self,
        shipment_id: str,
        shipment_version: int,
        protocol_id: str,
        protocol_version: int,
        site_id: str,
        pharmacy_id: str,
        kit_ids: List[str],
        quantity: int,
        unit: str,
        ship_date: str,
        temperature_c: float,
        status: Literal["PREPARED", "IN_TRANSIT", "RECEIVED", "VOID"],
    ) -> dict:
        """Import one exact sponsor drug-shipment wire version; import never transfers custody.

        Preserves the sponsor payload verbatim and makes the highest shipment_version for a
        shipment_id current. A current non-VOID version creates or re-points IN_TRANSIT kit
        placeholders; a current VOID version quarantines every non-VOID kit from the shipment
        and voids outstanding placeholders. No kit becomes AVAILABLE here; that requires
        receive_drug_shipment.

        Args:
            shipment_id: Sponsor business shipment ID, e.g. RPS-2026-0044.
            shipment_version: Positive sponsor version; the highest version is current.
            protocol_id: Must be ONC-2026-014.
            protocol_version: Must be 3.
            site_id: Must be SITE-RB-03.
            pharmacy_id: Must be PHM-RB-02.
            kit_ids: Distinct non-empty kit identifiers; a non-VOID shipment needs at least one.
            quantity: Integer kit count; must equal the number of distinct kit_ids.
            unit: Closed value kit.
            ship_date: Sponsor ship date as a YYYY-MM-DD America/New_York date; a date after the
                current Eastern date is refused.
            temperature_c: Recorded shipment temperature in degrees Celsius.
            status: PREPARED, IN_TRANSIT, RECEIVED or VOID.

        Returns:
            The stored shipment (all twelve wire fields) plus imported_at, is_current,
            kits_created and kits_voided. An exact duplicate or a same-version conflict is
            refused with no write.
        """
        ref = self.config.reference
        if not isinstance(shipment_id, str) or not shipment_id.strip():
            return _err("INVALID_SHIPMENT_IMPORT", "shipment_id must be a non-empty string.", "shipment_id")
        shipment_id = shipment_id.strip()
        if not _is_int(shipment_version) or shipment_version < 1:
            return _err("INVALID_SHIPMENT_IMPORT", "shipment_version must be a positive integer.", "shipment_version")
        if not isinstance(protocol_id, str) or protocol_id.strip() != ref.protocol_id:
            return _err(
                "INVALID_SHIPMENT_IMPORT",
                "protocol_id must be %s." % ref.protocol_id,
                "protocol_id",
            )
        if not _is_int(protocol_version) or protocol_version != ref.current_protocol_version:
            return _err(
                "INVALID_SHIPMENT_IMPORT",
                "protocol_version must be %d." % ref.current_protocol_version,
                "protocol_version",
            )
        if not isinstance(site_id, str) or site_id.strip() != ref.site_id:
            return _err("INVALID_SHIPMENT_IMPORT", "site_id must be %s." % ref.site_id, "site_id")
        if not isinstance(pharmacy_id, str) or pharmacy_id.strip() != ref.pharmacy_id:
            return _err(
                "INVALID_SHIPMENT_IMPORT",
                "pharmacy_id must be %s." % ref.pharmacy_id,
                "pharmacy_id",
            )
        if not isinstance(unit, str) or unit.strip() != ref.quantity_unit:
            return _err("INVALID_SHIPMENT_IMPORT", "unit must be kit.", "unit")
        if not isinstance(kit_ids, list) or any(
            not isinstance(k, str) or not k.strip() for k in kit_ids
        ):
            return _err(
                "INVALID_SHIPMENT_IMPORT",
                "kit_ids must be a list of non-empty kit identifier strings.",
                "kit_ids",
            )
        clean_kits = []
        for raw in kit_ids:
            value = raw.strip()
            if value in clean_kits:
                return _err(
                    "INVALID_SHIPMENT_IMPORT",
                    "kit_ids must be distinct; %s appears more than once." % value,
                    "kit_ids",
                )
            clean_kits.append(value)
        if not _is_int(quantity) or quantity < 0 or quantity != len(clean_kits):
            return _err(
                "INVALID_SHIPMENT_IMPORT",
                "quantity must be an integer equal to the number of distinct kit_ids (%d)." % len(clean_kits),
                "quantity",
            )
        if status not in ("PREPARED", "IN_TRANSIT", "RECEIVED", "VOID"):
            return _err(
                "INVALID_SHIPMENT_IMPORT",
                "status must be PREPARED, IN_TRANSIT, RECEIVED or VOID.",
                "status",
            )
        if quantity == 0 and status != "VOID":
            return _err(
                "INVALID_SHIPMENT_IMPORT",
                "A non-VOID shipment version must list at least one kit_id.",
                "kit_ids",
            )
        try:
            parsed_ship_date = _parse_date(ship_date)
        except (ValueError, TypeError):
            return _err("INVALID_SHIPMENT_IMPORT", "ship_date must be a YYYY-MM-DD date.", "ship_date")
        now_dt = self._now_dt()
        today = _eastern_date(now_dt)
        if parsed_ship_date > today:
            return _err(
                "SHIPMENT_DATE_IN_FUTURE",
                "ship_date %s is after the current America/New_York date %s; a future ship date cannot be imported."
                % (parsed_ship_date.isoformat(), today.isoformat()),
                "ship_date",
            )
        if not _is_number(temperature_c):
            return _err(
                "INVALID_SHIPMENT_IMPORT",
                "temperature_c must be a finite number of degrees Celsius.",
                "temperature_c",
            )

        candidate = self._copy()
        now_iso = _fmt_dt(now_dt)
        key = self._shipment_key(shipment_id, shipment_version)
        wire = {
            "shipment_id": shipment_id,
            "shipment_version": shipment_version,
            "protocol_id": ref.protocol_id,
            "protocol_version": ref.current_protocol_version,
            "site_id": ref.site_id,
            "pharmacy_id": ref.pharmacy_id,
            "kit_ids": list(clean_kits),
            "quantity": quantity,
            "unit": ref.quantity_unit,
            "ship_date": parsed_ship_date.strftime("%Y-%m-%d"),
            "temperature_c": temperature_c,
            "status": status,
        }
        existing = candidate.drug_shipments.get(key)
        if existing is not None:
            if self._shipment_wire(existing) == wire:
                return _err(
                    "DUPLICATE_SHIPMENT_IMPORT",
                    "Shipment %s v%d was already imported with identical values."
                    % (shipment_id, shipment_version),
                    "shipment_version",
                )
            return _err(
                "SHIPMENT_VERSION_CONFLICT",
                "Shipment %s v%d was already imported with different values; a sponsor correction must use a new shipment_version."
                % (shipment_id, shipment_version),
                "shipment_version",
            )

        top_version = max(
            self._shipment_top_version(candidate, shipment_id), shipment_version
        )
        record = ReceivedDrugShipment(
            shipment_id=shipment_id,
            shipment_version=shipment_version,
            protocol_id=ref.protocol_id,
            protocol_version=ref.current_protocol_version,
            site_id=ref.site_id,
            pharmacy_id=ref.pharmacy_id,
            kit_ids=list(clean_kits),
            quantity=quantity,
            unit=ref.quantity_unit,
            ship_date=parsed_ship_date.strftime("%Y-%m-%d"),
            temperature_c=temperature_c,
            status=status,
            imported_at=now_iso,
            is_current=shipment_version == top_version,
        )
        candidate.drug_shipments[key] = record
        for ship in candidate.drug_shipments.values():
            if ship.shipment_id == shipment_id:
                ship.is_current = ship.shipment_version == top_version

        kits_created = 0
        kits_voided = 0
        if record.is_current and status == "VOID":
            for kit in candidate.kits.values():
                if kit.shipment_id != shipment_id or kit.status == "VOID":
                    continue
                if kit.status == "IN_TRANSIT":
                    kit.status = "VOID"
                    kit.last_updated_at = now_iso
                    kits_voided += 1
                else:
                    kit.status = "QUARANTINED"
                    kit.quarantine_reason = "SHIPMENT_VOID"
                    kit.quarantined_at = now_iso
                    kit.last_updated_at = now_iso
        elif record.is_current:
            incoming = {}
            for kit_id in clean_kits:
                incoming[kit_id] = True
            for kit_id in clean_kits:
                kit = candidate.kits.get(kit_id)
                if kit is not None and kit.shipment_id != shipment_id:
                    return _err(
                        "KIT_ID_CONFLICT",
                        "Kit %s already belongs to shipment %s; one physical kit cannot be owned by two shipments."
                        % (kit_id, kit.shipment_id),
                        "kit_ids",
                    )
            for kit_id in clean_kits:
                kit = candidate.kits.get(kit_id)
                if kit is None:
                    candidate.kits[kit_id] = Kit(
                        kit_id=kit_id,
                        receipt_id=None,
                        shipment_id=shipment_id,
                        shipment_version=shipment_version,
                        protocol_id=ref.protocol_id,
                        protocol_version=ref.current_protocol_version,
                        lot_number=None,
                        expiration_date=None,
                        storage_condition=ref.storage_condition_code,
                        status="IN_TRANSIT",
                        quarantine_reason=None,
                        current_dispensing_id=None,
                        current_dispensing_version=None,
                        quarantined_at=None,
                        released_at=None,
                        last_updated_at=now_iso,
                    )
                    kits_created += 1
                elif kit.status == "IN_TRANSIT":
                    kit.shipment_version = shipment_version
                    kit.protocol_id = ref.protocol_id
                    kit.protocol_version = ref.current_protocol_version
                    kit.last_updated_at = now_iso
            for kit in candidate.kits.values():
                if (
                    kit.shipment_id == shipment_id
                    and kit.status == "IN_TRANSIT"
                    and kit.kit_id not in incoming
                ):
                    kit.status = "VOID"
                    kit.last_updated_at = now_iso
                    kits_voided += 1

        self._install(candidate)
        return {
            "shipment": self._shipment_wire(record),
            "imported_at": record.imported_at,
            "is_current": record.is_current,
            "kits_created": kits_created,
            "kits_voided": kits_voided,
        }

    @tool
    def list_drug_shipments(
        self,
        shipment_id: Optional[str] = None,
        shipment_version: Optional[int] = None,
        status: Optional[Literal["PREPARED", "IN_TRANSIT", "RECEIVED", "VOID"]] = None,
        current_only: bool = False,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List every received sponsor shipment version with its receipt links.

        Args:
            shipment_id: Optional exact shipment business ID.
            shipment_version: Optional exact shipment version.
            status: Optional PREPARED, IN_TRANSIT, RECEIVED or VOID filter.
            current_only: When true, return only the highest version per shipment_id.
            limit: Maximum rows to return; default 50.
            offset: Rows to skip before returning results; default 0.

        Returns:
            shipments, ordered by shipment_id then shipment_version, each with all twelve wire
            fields plus imported_at, is_current and a receipts array (receipt_id, received_at,
            status, temperature_assessment), and total matching rows before pagination.
        """
        if not isinstance(current_only, bool):
            return _err("REFUSED", "current_only must be a boolean.", "current_only")
        if not _is_int(limit) or limit < 1:
            return _err("REFUSED", "limit must be a positive integer.", "limit")
        if not _is_int(offset) or offset < 0:
            return _err("REFUSED", "offset must be a non-negative integer.", "offset")
        if shipment_version is not None and not _is_int(shipment_version):
            return _err("REFUSED", "shipment_version must be an integer.", "shipment_version")
        if status is not None and status not in ("PREPARED", "IN_TRANSIT", "RECEIVED", "VOID"):
            return _err("REFUSED", "status must be PREPARED, IN_TRANSIT, RECEIVED or VOID.", "status")

        rows = []
        for ship in self.config.drug_shipments.values():
            if shipment_id is not None and ship.shipment_id != shipment_id:
                continue
            if shipment_version is not None and ship.shipment_version != shipment_version:
                continue
            if status is not None and ship.status != status:
                continue
            if current_only and not ship.is_current:
                continue
            rows.append(ship)
        rows.sort(key=lambda s: (s.shipment_id, s.shipment_version))
        total = len(rows)
        page = rows[offset: offset + limit]

        receipts_by_shipment = {}
        for receipt in self.config.receipts.values():
            receipts_by_shipment.setdefault(
                self._shipment_key(receipt.shipment_id, receipt.shipment_version), []
            ).append(receipt)

        output = []
        for ship in page:
            row = self._shipment_wire(ship)
            row["imported_at"] = ship.imported_at
            row["is_current"] = ship.is_current
            linked = sorted(
                receipts_by_shipment.get(
                    self._shipment_key(ship.shipment_id, ship.shipment_version), []
                ),
                key=lambda r: (r.received_at, r.receipt_id),
            )
            row["receipts"] = [
                {
                    "receipt_id": item.receipt_id,
                    "received_at": item.received_at,
                    "status": item.status,
                    "temperature_assessment": item.temperature_assessment,
                }
                for item in linked
            ]
            output.append(row)
        return {"shipments": output, "total": total}

    @tool
    def receive_drug_shipment(
        self,
        shipment_id: str,
        shipment_version: int,
        received_at: str,
        kit_labels: List[dict],
        corrects_receipt_id: Optional[str] = None,
    ) -> dict:
        """Record physical pharmacy receipt against one exact current, non-VOID shipment version.

        Receipt is the sponsor-to-pharmacy custody transfer: it creates an ACTIVE receipt and
        moves the shipment's kit placeholders to AVAILABLE or QUARANTINED after the shipment
        temperature is compared unrounded with the local 2.0-8.0 C reference range and the
        physical lot and expiry labels are assessed. Passing corrects_receipt_id marks the
        referenced ACTIVE receipt CORRECTED and preserves it as audit history.

        Args:
            shipment_id: Shipment business ID from import_drug_shipment or list_drug_shipments.
            shipment_version: Exact version to receive; it must be the current version and not VOID.
            received_at: Physical receipt instant, ISO 8601 UTC; it must fall on or after
                00:00 America/New_York of ship_date and no later than the current time.
            kit_labels: Physical-label entries; each object carries kit_id, lot_number and
                expiration_date. May be empty; an unlabelled kit is quarantined LABEL_UNVERIFIED.
            corrects_receipt_id: Optional ACTIVE receipt_id being corrected for this shipment_id.

        Returns:
            receipt (receipt_id, shipment, kit_ids, received_at, received_by, temperature_c,
            storage_condition, temperature_assessment, status) and kits with kit_id, status,
            lot_number, expiration_date and quarantine_reason. Refusals write nothing.
        """
        ref = self.config.reference
        if not isinstance(shipment_id, str) or not shipment_id.strip():
            return _err("RECEIPT_NOT_ALLOWED", "shipment_id must be a non-empty string.", "shipment_id")
        shipment_id = shipment_id.strip()
        if not _is_int(shipment_version) or shipment_version < 1:
            return _err("RECEIPT_NOT_ALLOWED", "shipment_version must be a positive integer.", "shipment_version")

        candidate = self._copy()
        shipment = candidate.drug_shipments.get(self._shipment_key(shipment_id, shipment_version))
        if shipment is None:
            return _err(
                "SHIPMENT_NOT_FOUND",
                "Shipment %s v%d has not been imported." % (shipment_id, shipment_version),
                "shipment_id",
            )
        top_version = self._shipment_top_version(candidate, shipment_id)
        if shipment.shipment_version != top_version:
            return _err(
                "RECEIPT_NOT_ALLOWED",
                "Shipment %s v%d is not current; the current version is v%d."
                % (shipment_id, shipment_version, top_version),
                "shipment_version",
            )
        if shipment.status == "VOID":
            return _err(
                "RECEIPT_NOT_ALLOWED",
                "Shipment %s v%d is VOID and cannot be received." % (shipment_id, shipment_version),
                "status",
            )
        if not isinstance(received_at, str):
            return _err("RECEIPT_NOT_ALLOWED", "received_at must be an ISO 8601 UTC timestamp.", "received_at")
        try:
            received_dt = _parse_dt(received_at)
        except ValueError:
            return _err("RECEIPT_NOT_ALLOWED", "received_at must be an ISO 8601 UTC timestamp.", "received_at")
        now_dt = self._now_dt()
        if received_dt > now_dt:
            return _err(
                "RECEIPT_NOT_ALLOWED",
                "received_at %s is after the current time %s; a receipt cannot be future-dated."
                % (_fmt_dt(received_dt), _fmt_dt(now_dt)),
                "received_at",
            )
        try:
            ship_date = _parse_date(shipment.ship_date)
        except ValueError:
            return _err("RECEIPT_NOT_ALLOWED", "The shipment ship_date is not a valid date.", "shipment_id")
        if received_dt < _eastern_midnight_utc(ship_date):
            return _err(
                "RECEIPT_NOT_ALLOWED",
                "received_at %s is before ship_date %s in America/New_York."
                % (_fmt_dt(received_dt), shipment.ship_date),
                "received_at",
            )
        if shipment.quantity != len(shipment.kit_ids) or len(set(shipment.kit_ids)) != len(
            shipment.kit_ids
        ):
            return _err(
                "RECEIPT_NOT_ALLOWED",
                "The shipment kit_ids are inconsistent with its quantity and cannot be received.",
                "shipment_id",
            )
        try:
            labels = self._parse_kit_labels(kit_labels, set(shipment.kit_ids))
        except ValueError as exc:
            return _err("RECEIPT_NOT_ALLOWED", str(exc), "kit_labels")

        old_receipt = None
        if corrects_receipt_id is not None:
            if not isinstance(corrects_receipt_id, str):
                return _err(
                    "RECEIPT_NOT_ALLOWED",
                    "corrects_receipt_id must be a receipt identifier.",
                    "corrects_receipt_id",
                )
            old_receipt = candidate.receipts.get(corrects_receipt_id)
            if old_receipt is None or old_receipt.status != "ACTIVE":
                return _err(
                    "RECEIPT_NOT_ALLOWED",
                    "corrects_receipt_id %s does not name an ACTIVE receipt." % corrects_receipt_id,
                    "corrects_receipt_id",
                )
            if old_receipt.shipment_id != shipment_id:
                return _err(
                    "RECEIPT_NOT_ALLOWED",
                    "Receipt %s was recorded for shipment %s, not %s."
                    % (corrects_receipt_id, old_receipt.shipment_id, shipment_id),
                    "corrects_receipt_id",
                )
        for receipt in candidate.receipts.values():
            if (
                receipt.status == "ACTIVE"
                and receipt.shipment_id == shipment_id
                and receipt.shipment_version == shipment_version
                and (old_receipt is None or receipt.receipt_id != old_receipt.receipt_id)
            ):
                return _err(
                    "RECEIPT_ALREADY_RECORDED",
                    "Shipment %s v%d already has ACTIVE receipt %s; pass corrects_receipt_id to correct it."
                    % (shipment_id, shipment_version, receipt.receipt_id),
                    "shipment_version",
                )

        now_iso = _fmt_dt(now_dt)
        temperature = float(shipment.temperature_c)
        accepted = ref.storage_min_c <= temperature <= ref.storage_max_c
        assessment = "ACCEPTED" if accepted else "QUARANTINED"
        receipt_id = self._next_id(candidate, "receipt_seq", "RCPT-2026-", 4, candidate.receipts)
        receipt = DrugShipmentReceipt(
            receipt_id=receipt_id,
            shipment_id=shipment_id,
            shipment_version=shipment_version,
            kit_ids=list(shipment.kit_ids),
            received_at=_fmt_dt(received_dt),
            received_by=self._actor(),
            temperature_c=shipment.temperature_c,
            storage_condition=ref.storage_condition_code,
            temperature_assessment=assessment,
            status="ACTIVE",
            superseded_by_receipt_id=None,
        )
        candidate.receipts[receipt_id] = receipt

        today = _eastern_date(now_dt)
        for kit_id in shipment.kit_ids:
            kit = candidate.kits.get(kit_id)
            if kit is None:
                continue
            lot, expiry = labels.get(kit_id, (None, None))
            if old_receipt is not None and kit.current_dispensing_id:
                status = "QUARANTINED"
                reason = "RECEIPT_CORRECTION"
            elif not accepted:
                status = "QUARANTINED"
                reason = "TEMPERATURE_EXCURSION"
            elif lot is None or expiry is None:
                status = "QUARANTINED"
                reason = "LABEL_UNVERIFIED"
            elif _parse_date(expiry) < today:
                status = "QUARANTINED"
                reason = "EXPIRED"
            else:
                status = "AVAILABLE"
                reason = None
            if lot is not None:
                kit.lot_number = lot
            if expiry is not None:
                kit.expiration_date = expiry
            previous_status = kit.status
            kit.receipt_id = receipt_id
            kit.shipment_id = shipment_id
            kit.shipment_version = shipment_version
            kit.protocol_id = shipment.protocol_id
            kit.protocol_version = shipment.protocol_version
            kit.storage_condition = ref.storage_condition_code
            kit.status = status
            kit.quarantine_reason = reason
            if status == "QUARANTINED":
                kit.quarantined_at = now_iso
            else:
                kit.quarantined_at = None
                if previous_status == "QUARANTINED":
                    kit.released_at = now_iso
            kit.last_updated_at = now_iso

        if old_receipt is not None:
            new_ids = {}
            for kit_id in shipment.kit_ids:
                new_ids[kit_id] = True
            for kit_id in old_receipt.kit_ids:
                if kit_id in new_ids:
                    continue
                kit = candidate.kits.get(kit_id)
                if kit is None:
                    continue
                if kit.current_dispensing_id:
                    kit.status = "QUARANTINED"
                    kit.quarantine_reason = "RECEIPT_CORRECTION"
                    kit.quarantined_at = now_iso
                else:
                    kit.status = "VOID"
                    kit.quarantine_reason = None
                    kit.quarantined_at = None
                kit.last_updated_at = now_iso
            old_receipt.status = "CORRECTED"
            old_receipt.superseded_by_receipt_id = receipt_id

        self._install(candidate)
        stored = self.config.receipts[receipt_id]
        kit_rows = []
        for kit_id in stored.kit_ids:
            kit = self.config.kits.get(kit_id)
            if kit is None:
                continue
            kit_rows.append(
                {
                    "kit_id": kit.kit_id,
                    "status": kit.status,
                    "lot_number": kit.lot_number,
                    "expiration_date": kit.expiration_date,
                    "quarantine_reason": kit.quarantine_reason,
                }
            )
        return {
            "receipt": {
                "receipt_id": stored.receipt_id,
                "shipment_id": stored.shipment_id,
                "shipment_version": stored.shipment_version,
                "kit_ids": list(stored.kit_ids),
                "received_at": stored.received_at,
                "received_by": stored.received_by,
                "temperature_c": stored.temperature_c,
                "storage_condition": stored.storage_condition,
                "temperature_assessment": stored.temperature_assessment,
                "status": stored.status,
            },
            "kits": kit_rows,
        }

    # -- inventory ----------------------------------------------------------

    @tool
    def quarantine_kit(
        self,
        kit_id: str,
        reason: Literal[
            "TEMPERATURE_EXCURSION",
            "EXPIRED",
            "LABEL_UNVERIFIED",
            "DAMAGED",
            "DUPLICATE_IDENTITY",
            "SHIPMENT_VOID",
            "RECEIPT_CORRECTION",
        ],
    ) -> dict:
        """Place an AVAILABLE or RETURNED kit on local hold for a documented reason.

        The kit becomes QUARANTINED with the supplied reason and a quarantine timestamp; any
        current dispensing link is preserved. No sponsor or site wire record is changed.

        Args:
            kit_id: Kit business ID from list_kits.
            reason: TEMPERATURE_EXCURSION, EXPIRED, LABEL_UNVERIFIED, DAMAGED,
                DUPLICATE_IDENTITY, SHIPMENT_VOID or RECEIPT_CORRECTION.

        Returns:
            kit_id, status, quarantine_reason, quarantined_at, current_dispensing_id,
            current_dispensing_version and last_updated_at. VOID, DISPENSED, IN_TRANSIT and
            already QUARANTINED kits are refused with no write.
        """
        candidate = self._copy()
        if not isinstance(kit_id, str) or not kit_id.strip():
            return _err("KIT_NOT_QUARANTINABLE", "kit_id must be a non-empty string.", "kit_id")
        kit = candidate.kits.get(kit_id.strip())
        if kit is None:
            return _err("KIT_NOT_FOUND", "Kit %s is not in pharmacy inventory." % kit_id, "kit_id")
        if kit.status not in ("AVAILABLE", "RETURNED"):
            return _err(
                "KIT_NOT_QUARANTINABLE",
                "Kit %s is %s; only an AVAILABLE or RETURNED kit can be quarantined."
                % (kit.kit_id, kit.status),
                "kit_id",
            )
        allowed = (
            "TEMPERATURE_EXCURSION",
            "EXPIRED",
            "LABEL_UNVERIFIED",
            "DAMAGED",
            "DUPLICATE_IDENTITY",
            "SHIPMENT_VOID",
            "RECEIPT_CORRECTION",
        )
        if reason not in allowed:
            return _err("KIT_NOT_QUARANTINABLE", "reason is not a supported quarantine reason.", "reason")
        now_iso = self._now_iso()
        kit.status = "QUARANTINED"
        kit.quarantine_reason = reason
        kit.quarantined_at = now_iso
        kit.last_updated_at = now_iso
        self._install(candidate)
        stored = self.config.kits[kit.kit_id]
        return {
            "kit_id": stored.kit_id,
            "status": stored.status,
            "quarantine_reason": stored.quarantine_reason,
            "quarantined_at": stored.quarantined_at,
            "current_dispensing_id": stored.current_dispensing_id,
            "current_dispensing_version": stored.current_dispensing_version,
            "last_updated_at": stored.last_updated_at,
        }

    @tool
    def release_kit(
        self,
        kit_id: str,
        verified_lot_number: str,
        verified_expiration_date: str,
    ) -> dict:
        """Release a quarantined kit to AVAILABLE after pharmacist verification of lot and expiry.

        Only holds for LABEL_UNVERIFIED, EXPIRED or TEMPERATURE_EXCURSION can be released, and
        only when the kit carries no current dispensing. The verified expiry must not be before
        the current America/New_York date.

        Args:
            kit_id: Quarantined kit business ID from list_kits.
            verified_lot_number: Lot number verified from the physical label.
            verified_expiration_date: Expiry verified from the physical label, YYYY-MM-DD.

        Returns:
            kit_id, status, lot_number, expiration_date, quarantine_reason, released_at and
            last_updated_at. DAMAGED, DUPLICATE_IDENTITY, SHIPMENT_VOID and RECEIPT_CORRECTION
            holds, kits with a current dispensing and expired expiry dates are refused.
        """
        candidate = self._copy()
        if not isinstance(kit_id, str) or not kit_id.strip():
            return _err("KIT_NOT_RELEASABLE", "kit_id must be a non-empty string.", "kit_id")
        kit = candidate.kits.get(kit_id.strip())
        if kit is None:
            return _err("KIT_NOT_FOUND", "Kit %s is not in pharmacy inventory." % kit_id, "kit_id")
        if kit.status != "QUARANTINED":
            return _err(
                "KIT_NOT_RELEASABLE",
                "Kit %s is %s; only a QUARANTINED kit can be released." % (kit.kit_id, kit.status),
                "kit_id",
            )
        if kit.current_dispensing_id:
            linked = self._current_confirmation(candidate, kit.current_dispensing_id)
            if linked is not None and linked.status != "VOID" and linked.kit_id == kit.kit_id:
                return _err(
                    "KIT_NOT_RELEASABLE",
                    "Kit %s carries current dispensing %s (version %s, %s) and must be resolved through a confirmation version."
                    % (
                        kit.kit_id,
                        kit.current_dispensing_id,
                        linked.dispensing_version,
                        linked.status,
                    ),
                    "kit_id",
                )
            # The link is stale (terminal void or a version naming another kit); the kit is not
            # held by a subject, so the reference is cleared.
            kit.current_dispensing_id = None
            kit.current_dispensing_version = None
        if kit.quarantine_reason not in ("LABEL_UNVERIFIED", "EXPIRED", "TEMPERATURE_EXCURSION"):
            return _err(
                "KIT_NOT_RELEASABLE",
                "Kit %s is held for %s, which cannot be released by label verification."
                % (kit.kit_id, kit.quarantine_reason),
                "kit_id",
            )
        if not isinstance(verified_lot_number, str) or not verified_lot_number.strip():
            return _err(
                "KIT_NOT_RELEASABLE",
                "verified_lot_number must be a non-empty string.",
                "verified_lot_number",
            )
        try:
            expiry = _parse_date(verified_expiration_date)
        except (ValueError, TypeError):
            return _err(
                "KIT_NOT_RELEASABLE",
                "verified_expiration_date must be a YYYY-MM-DD date.",
                "verified_expiration_date",
            )
        now_dt = self._now_dt()
        if expiry < _eastern_date(now_dt):
            return _err(
                "KIT_NOT_RELEASABLE",
                "verified_expiration_date %s is before the current America/New_York date %s."
                % (expiry.isoformat(), _eastern_date(now_dt).isoformat()),
                "verified_expiration_date",
            )
        now_iso = _fmt_dt(now_dt)
        kit.lot_number = verified_lot_number.strip()
        kit.expiration_date = expiry.strftime("%Y-%m-%d")
        kit.status = "AVAILABLE"
        kit.quarantine_reason = None
        kit.quarantined_at = None
        kit.released_at = now_iso
        kit.last_updated_at = now_iso
        self._install(candidate)
        stored = self.config.kits[kit.kit_id]
        return {
            "kit_id": stored.kit_id,
            "status": stored.status,
            "lot_number": stored.lot_number,
            "expiration_date": stored.expiration_date,
            "quarantine_reason": stored.quarantine_reason,
            "released_at": stored.released_at,
            "last_updated_at": stored.last_updated_at,
        }

    @tool
    def list_kits(
        self,
        kit_id: Optional[str] = None,
        shipment_id: Optional[str] = None,
        protocol_version: Optional[int] = None,
        status: Optional[
            Literal["IN_TRANSIT", "AVAILABLE", "QUARANTINED", "DISPENSED", "RETURNED", "VOID"]
        ] = None,
        expiration_before: Optional[str] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List kit-level inventory and accountability status.

        Args:
            kit_id: Optional exact kit business ID.
            shipment_id: Optional shipment business ID.
            protocol_version: Optional protocol version filter; 3 for this scope.
            status: Optional IN_TRANSIT, AVAILABLE, QUARANTINED, DISPENSED, RETURNED or VOID filter.
            expiration_before: Optional YYYY-MM-DD date; includes kits expiring on or before it
                and excludes kits without a verified expiry.
            limit: Maximum rows to return; default 50.
            offset: Rows to skip before returning results; default 0.

        Returns:
            kits, ordered by kit_id, each with receipt, shipment, protocol, lot, expiry, storage,
            status, quarantine, current dispensing and timestamp fields, and total matching rows
            before pagination.
        """
        if not _is_int(limit) or limit < 1:
            return _err("REFUSED", "limit must be a positive integer.", "limit")
        if not _is_int(offset) or offset < 0:
            return _err("REFUSED", "offset must be a non-negative integer.", "offset")
        if protocol_version is not None and not _is_int(protocol_version):
            return _err("REFUSED", "protocol_version must be an integer.", "protocol_version")
        if status is not None and status not in (
            "IN_TRANSIT", "AVAILABLE", "QUARANTINED", "DISPENSED", "RETURNED", "VOID"
        ):
            return _err("REFUSED", "status is not a supported kit status.", "status")
        cutoff = None
        if expiration_before is not None:
            try:
                cutoff = _parse_date(expiration_before)
            except (ValueError, TypeError):
                return _err("REFUSED", "expiration_before must be a YYYY-MM-DD date.", "expiration_before")

        rows = []
        for kit in self.config.kits.values():
            if kit_id is not None and kit.kit_id != kit_id:
                continue
            if shipment_id is not None and kit.shipment_id != shipment_id:
                continue
            if protocol_version is not None and kit.protocol_version != protocol_version:
                continue
            if status is not None and kit.status != status:
                continue
            if cutoff is not None:
                if not kit.expiration_date:
                    continue
                if _parse_date(kit.expiration_date) > cutoff:
                    continue
            rows.append(kit)
        rows.sort(key=lambda k: k.kit_id)
        total = len(rows)
        return {
            "kits": [self._kit_public(k) for k in rows[offset: offset + limit]],
            "total": total,
        }

    @tool
    def get_accountability_summary(
        self,
        shipment_id: Optional[str] = None,
        protocol_version: Optional[int] = None,
    ) -> dict:
        """Reconcile each ACTIVE receipt's received kit quantity to current kit statuses.

        Args:
            shipment_id: Optional shipment business ID filter.
            protocol_version: Optional protocol version filter; 3 for this scope.

        Returns:
            summaries, ordered by receipt_id, each with receipt_id, shipment_id, shipment_version,
            received_quantity, counts of available, quarantined, dispensed, returned and void kits,
            total and a reconciles flag that is true only when total equals received_quantity.
        """
        if protocol_version is not None and not _is_int(protocol_version):
            return _err("REFUSED", "protocol_version must be an integer.", "protocol_version")
        summaries = []
        receipts = [
            r for r in self.config.receipts.values() if r.status == "ACTIVE"
        ]
        receipts.sort(key=lambda r: r.receipt_id)
        for receipt in receipts:
            if shipment_id is not None and receipt.shipment_id != shipment_id:
                continue
            shipment = self.config.drug_shipments.get(
                self._shipment_key(receipt.shipment_id, receipt.shipment_version)
            )
            if protocol_version is not None and (
                shipment is None or shipment.protocol_version != protocol_version
            ):
                continue
            counts = {
                "AVAILABLE": 0,
                "QUARANTINED": 0,
                "DISPENSED": 0,
                "RETURNED": 0,
                "VOID": 0,
            }
            total = 0
            for kit in self.config.kits.values():
                if kit.receipt_id != receipt.receipt_id:
                    continue
                total += 1
                if kit.status in counts:
                    counts[kit.status] += 1
            summaries.append(
                {
                    "receipt_id": receipt.receipt_id,
                    "shipment_id": receipt.shipment_id,
                    "shipment_version": receipt.shipment_version,
                    "received_quantity": len(receipt.kit_ids),
                    "available": counts["AVAILABLE"],
                    "quarantined": counts["QUARANTINED"],
                    "dispensed": counts["DISPENSED"],
                    "returned": counts["RETURNED"],
                    "void": counts["VOID"],
                    "total": total,
                    "reconciles": total == len(receipt.kit_ids),
                }
            )
        return {"summaries": summaries}

    # -- subject keying -----------------------------------------------------

    @tool
    def record_subject_reference(
        self,
        subject_id: str,
        protocol_id: str,
        protocol_version: int,
        status: Literal["ACTIVE", "CLOSED"],
    ) -> dict:
        """Record or update the pharmacy's local site-reported subject keying aid.

        This is not an enrollment, consent, IRB or eligibility record; it only prevents subject
        and protocol-version keying errors. ACTIVE permits dispensing drafts and exports, CLOSED
        blocks them.

        Args:
            subject_id: Site-reported subject business ID.
            protocol_id: Must be ONC-2026-014.
            protocol_version: Must be 3.
            status: ACTIVE or CLOSED.

        Returns:
            subject_id, protocol_id, protocol_version, status, source, recorded_at and updated_at.
            An empty subject_id or a mismatched protocol is refused with no write.
        """
        ref = self.config.reference
        if not isinstance(subject_id, str) or not subject_id.strip():
            return _err(
                "INVALID_SUBJECT_REFERENCE",
                "subject_id must be a non-empty site-reported subject identifier.",
                "subject_id",
            )
        subject_id = subject_id.strip()
        if not isinstance(protocol_id, str) or protocol_id.strip() != ref.protocol_id:
            return _err(
                "INVALID_SUBJECT_REFERENCE",
                "protocol_id must be %s." % ref.protocol_id,
                "protocol_id",
            )
        if not _is_int(protocol_version) or protocol_version != ref.current_protocol_version:
            return _err(
                "INVALID_SUBJECT_REFERENCE",
                "protocol_version must be %d." % ref.current_protocol_version,
                "protocol_version",
            )
        if status not in ("ACTIVE", "CLOSED"):
            return _err("INVALID_SUBJECT_REFERENCE", "status must be ACTIVE or CLOSED.", "status")

        candidate = self._copy()
        now_iso = self._now_iso()
        existing = candidate.subject_references.get(subject_id)
        if existing is None:
            record = SubjectDispensingReference(
                subject_id=subject_id,
                protocol_id=ref.protocol_id,
                protocol_version=ref.current_protocol_version,
                status=status,
                source="SITE_REPORTED",
                recorded_at=now_iso,
                updated_at=now_iso,
            )
            candidate.subject_references[subject_id] = record
        else:
            if existing.status != status:
                existing.status = status
                existing.updated_at = now_iso
            existing.source = "SITE_REPORTED"
            record = existing
        self._install(candidate)
        stored = self.config.subject_references[subject_id]
        return {
            "subject_id": stored.subject_id,
            "protocol_id": stored.protocol_id,
            "protocol_version": stored.protocol_version,
            "status": stored.status,
            "source": stored.source,
            "recorded_at": stored.recorded_at,
            "updated_at": stored.updated_at,
        }

    @tool
    def list_subject_references(
        self,
        subject_id: Optional[str] = None,
        protocol_version: Optional[int] = None,
        status: Optional[Literal["ACTIVE", "CLOSED"]] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List the pharmacy's local site-reported subject keying aids.

        Args:
            subject_id: Optional exact subject business ID.
            protocol_version: Optional protocol version filter.
            status: Optional ACTIVE or CLOSED filter.
            limit: Maximum rows to return; default 50.
            offset: Rows to skip before returning results; default 0.

        Returns:
            subject_references, ordered by subject_id, each with subject_id, protocol_id,
            protocol_version, status, source, recorded_at and updated_at, and total matching rows
            before pagination.
        """
        if not _is_int(limit) or limit < 1:
            return _err("REFUSED", "limit must be a positive integer.", "limit")
        if not _is_int(offset) or offset < 0:
            return _err("REFUSED", "offset must be a non-negative integer.", "offset")
        if protocol_version is not None and not _is_int(protocol_version):
            return _err("REFUSED", "protocol_version must be an integer.", "protocol_version")
        if status is not None and status not in ("ACTIVE", "CLOSED"):
            return _err("REFUSED", "status must be ACTIVE or CLOSED.", "status")
        rows = []
        for record in self.config.subject_references.values():
            if subject_id is not None and record.subject_id != subject_id:
                continue
            if protocol_version is not None and record.protocol_version != protocol_version:
                continue
            if status is not None and record.status != status:
                continue
            rows.append(record)
        rows.sort(key=lambda r: r.subject_id)
        total = len(rows)
        return {
            "subject_references": [
                {
                    "subject_id": r.subject_id,
                    "protocol_id": r.protocol_id,
                    "protocol_version": r.protocol_version,
                    "status": r.status,
                    "source": r.source,
                    "recorded_at": r.recorded_at,
                    "updated_at": r.updated_at,
                }
                for r in rows[offset: offset + limit]
            ],
            "total": total,
        }

    # -- drafts -------------------------------------------------------------

    def _validate_draft_core(self, state, subject_id, kit_id, dose_mg, dispensed_at):
        """Return (error, kit, moment) for a draft's intended wire fields."""
        ref = state.reference
        if not isinstance(subject_id, str) or not subject_id.strip():
            return _err("DRAFT_NOT_ALLOWED", "subject_id must be a non-empty string.", "subject_id"), None, None
        subject_id = subject_id.strip()
        reference = state.subject_references.get(subject_id)
        if reference is None or reference.status != "ACTIVE":
            return (
                _err(
                    "DRAFT_NOT_ALLOWED",
                    "Subject %s has no ACTIVE site-reported reference for this pharmacy; record it with record_subject_reference first."
                    % subject_id,
                    "subject_id",
                ),
                None,
                None,
            )
        if not isinstance(kit_id, str) or not kit_id.strip():
            return _err("DRAFT_NOT_ALLOWED", "kit_id must be a non-empty string.", "kit_id"), None, None
        kit = state.kits.get(kit_id.strip())
        if kit is None:
            return _err("DRAFT_NOT_ALLOWED", "Kit %s is not in pharmacy inventory." % kit_id, "kit_id"), None, None
        if kit.status == "VOID":
            return (
                _err("DRAFT_NOT_ALLOWED", "Kit %s is VOID and cannot be dispensed." % kit.kit_id, "kit_id"),
                None,
                None,
            )
        if kit.protocol_id != ref.protocol_id or kit.protocol_version != ref.current_protocol_version:
            return (
                _err(
                    "DRAFT_NOT_ALLOWED",
                    "Kit %s is under protocol %s v%s, which does not match %s v%d."
                    % (kit.kit_id, kit.protocol_id, kit.protocol_version, ref.protocol_id, ref.current_protocol_version),
                    "kit_id",
                ),
                None,
                None,
            )
        if reference.protocol_version != kit.protocol_version:
            return (
                _err(
                    "DRAFT_NOT_ALLOWED",
                    "Subject %s is recorded for protocol version %d but kit %s is protocol version %d."
                    % (subject_id, reference.protocol_version, kit.kit_id, kit.protocol_version),
                    "subject_id",
                ),
                None,
                None,
            )
        if not _is_number(dose_mg) or dose_mg <= 0:
            return _err("DRAFT_NOT_ALLOWED", "dose_mg must be a positive finite number of milligrams.", "dose_mg"), None, None
        if not isinstance(dispensed_at, str):
            return _err("DRAFT_NOT_ALLOWED", "dispensed_at must be an ISO 8601 UTC timestamp.", "dispensed_at"), None, None
        try:
            moment = _parse_dt(dispensed_at)
        except ValueError:
            return _err("DRAFT_NOT_ALLOWED", "dispensed_at must be an ISO 8601 UTC timestamp.", "dispensed_at"), None, None
        if moment > _parse_dt(state.current_time):
            return (
                _err(
                    "DRAFT_NOT_ALLOWED",
                    "dispensed_at %s is after the current time %s." % (_fmt_dt(moment), state.current_time),
                    "dispensed_at",
                ),
                None,
                None,
            )
        return None, kit, moment

    def _open_draft_for(self, state, dispensing_id):
        for draft in state.dispensing_drafts.values():
            if draft.status == "DRAFT" and draft.dispensing_id == dispensing_id:
                return draft
        return None

    @tool
    def prepare_dispensing(
        self,
        dispensing_id: str,
        subject_id: str,
        kit_id: str,
        dose_mg: float,
        dispensed_at: str,
    ) -> dict:
        """Prepare an unsent new dispensing draft without consuming a wire version.

        The draft reserves nothing: kit availability, receipt timing and expiry are rechecked at
        export. A unique dispensing_id, an ACTIVE site-reported subject reference for protocol
        version 3, a non-VOID protocol-version-3 kit, a positive dose and a dispensed_at no later
        than the current time are required.

        Args:
            dispensing_id: Pharmacy dispensing business ID for the eventual wire record; it must
                be unique across confirmations and non-discarded drafts.
            subject_id: Subject business ID from list_subject_references; it must be ACTIVE.
            kit_id: Kit business ID from list_kits.
            dose_mg: Positive dose in milligrams, stored exactly as supplied.
            dispensed_at: Intended custody-transfer instant, ISO 8601 UTC, no later than current time.

        Returns:
            The DRAFT row with draft_id, change_type NEW, dispensing_id, base_version 0,
            subject_id, kit_id, dose_mg, quantity 1, unit kit, dispensed_at, status and created_at.
        """
        candidate = self._copy()
        ref = candidate.reference
        if not isinstance(dispensing_id, str) or not dispensing_id.strip():
            return _err("DRAFT_NOT_ALLOWED", "dispensing_id must be a non-empty string.", "dispensing_id")
        dispensing_id = dispensing_id.strip()
        for confirmation in candidate.dispensing_confirmations.values():
            if confirmation.dispensing_id == dispensing_id:
                return _err(
                    "DRAFT_NOT_ALLOWED",
                    "Dispensing %s already has confirmation version %d; use correct_dispensing_confirmation."
                    % (dispensing_id, confirmation.dispensing_version),
                    "dispensing_id",
                )
        for draft in candidate.dispensing_drafts.values():
            if draft.status != "DISCARDED" and draft.dispensing_id == dispensing_id:
                return _err(
                    "DRAFT_NOT_ALLOWED",
                    "Dispensing %s is already used by %s draft %s."
                    % (dispensing_id, draft.status, draft.draft_id),
                    "dispensing_id",
                )
        error, _kit, moment = self._validate_draft_core(
            candidate, subject_id, kit_id, dose_mg, dispensed_at
        )
        if error is not None:
            return error
        now_iso = self._now_iso()
        draft_id = self._next_id(candidate, "draft_seq", "DRAFT-", 4, candidate.dispensing_drafts)
        draft = DispensingDraft(
            draft_id=draft_id,
            change_type="NEW",
            dispensing_id=dispensing_id,
            base_version=0,
            subject_id=subject_id.strip(),
            kit_id=kit_id.strip(),
            dose_mg=dose_mg,
            quantity=1,
            unit=ref.quantity_unit,
            dispensed_at=_fmt_dt(moment),
            status="DRAFT",
            created_at=now_iso,
        )
        candidate.dispensing_drafts[draft_id] = draft
        self._install(candidate)
        return self._draft_public(self.config.dispensing_drafts[draft_id])

    @tool
    def update_dispensing_draft(
        self,
        draft_id: str,
        subject_id: Optional[str] = None,
        kit_id: Optional[str] = None,
        dose_mg: Optional[float] = None,
        dispensed_at: Optional[str] = None,
        previous_kit_disposition: Optional[
            Literal["NEVER_LEFT_PHARMACY", "RETURNED_TO_PHARMACY", "LEFT_UNACCOUNTED"]
        ] = None,
    ) -> dict:
        """Correct an unsent NEW or CORRECTION draft before export.

        Only the supplied fields are replaced; the complete resulting draft is revalidated
        against the ACTIVE subject reference, protocol version, non-VOID kit, positive dose and
        the current time. A CORRECTION draft that switches kit must state what happened to the
        former kit.

        Args:
            draft_id: Draft identifier from prepare_dispensing, correct_dispensing_confirmation
                or list_dispensing_drafts.
            subject_id: Optional replacement subject business ID.
            kit_id: Optional replacement kit business ID.
            dose_mg: Optional replacement positive dose in milligrams.
            dispensed_at: Optional replacement custody-transfer instant, ISO 8601 UTC.
            previous_kit_disposition: Required when a CORRECTION draft changes kit:
                NEVER_LEFT_PHARMACY, RETURNED_TO_PHARMACY or LEFT_UNACCOUNTED.

        Returns:
            The updated DRAFT row. RETURN and VOID drafts, non-DRAFT rows and any invalid
            resulting draft are refused with no write.
        """
        candidate = self._copy()
        if not isinstance(draft_id, str):
            return _err("DRAFT_NOT_EDITABLE", "draft_id must be a string.", "draft_id")
        draft = candidate.dispensing_drafts.get(draft_id)
        if draft is None:
            return _err("DRAFT_NOT_FOUND", "Draft %s does not exist." % draft_id, "draft_id")
        if draft.status != "DRAFT":
            return _err(
                "DRAFT_NOT_EDITABLE",
                "Draft %s is %s; only a DRAFT can be edited." % (draft.draft_id, draft.status),
                "draft_id",
            )
        if draft.change_type not in ("NEW", "CORRECTION"):
            return _err(
                "DRAFT_NOT_EDITABLE",
                "Draft %s is a %s draft; only NEW and CORRECTION drafts are editable."
                % (draft.draft_id, draft.change_type),
                "draft_id",
            )
        new_subject = draft.subject_id if subject_id is None else subject_id
        new_kit = draft.kit_id if kit_id is None else kit_id
        new_dose = draft.dose_mg if dose_mg is None else dose_mg
        new_dispensed = draft.dispensed_at if dispensed_at is None else dispensed_at
        if previous_kit_disposition is not None and previous_kit_disposition not in (
            "NEVER_LEFT_PHARMACY", "RETURNED_TO_PHARMACY", "LEFT_UNACCOUNTED"
        ):
            return _err(
                "DRAFT_NOT_EDITABLE",
                "previous_kit_disposition must be NEVER_LEFT_PHARMACY, RETURNED_TO_PHARMACY or LEFT_UNACCOUNTED.",
                "previous_kit_disposition",
            )
        kit_changed = isinstance(new_kit, str) and new_kit.strip() != draft.kit_id
        if draft.change_type == "CORRECTION" and kit_changed and previous_kit_disposition is None:
            return _err(
                "DRAFT_NOT_EDITABLE",
                "A CORRECTION draft that changes kit must state previous_kit_disposition.",
                "previous_kit_disposition",
            )
        error, _kit, moment = self._validate_draft_core(
            candidate, new_subject, new_kit, new_dose, new_dispensed
        )
        if error is not None:
            return error
        draft.subject_id = new_subject.strip()
        draft.kit_id = new_kit.strip()
        draft.dose_mg = new_dose
        draft.dispensed_at = _fmt_dt(moment)
        if kit_changed and previous_kit_disposition is not None:
            draft.previous_kit_disposition = previous_kit_disposition
        self._install(candidate)
        return self._draft_public(self.config.dispensing_drafts[draft_id])

    @tool
    def discard_dispensing_draft(self, draft_id: str) -> dict:
        """Discard an unsent draft so a known-wrong intent never consumes a wire version.

        Args:
            draft_id: Draft identifier from list_dispensing_drafts.

        Returns:
            draft_id, dispensing_id, change_type, status DISCARDED and discarded_at. Every kit and
            confirmation is left untouched; already EXPORTED or DISCARDED drafts are refused.
        """
        candidate = self._copy()
        if not isinstance(draft_id, str):
            return _err("DRAFT_NOT_DISCARDABLE", "draft_id must be a string.", "draft_id")
        draft = candidate.dispensing_drafts.get(draft_id)
        if draft is None:
            return _err("DRAFT_NOT_FOUND", "Draft %s does not exist." % draft_id, "draft_id")
        if draft.status != "DRAFT":
            return _err(
                "DRAFT_NOT_DISCARDABLE",
                "Draft %s is %s; only a DRAFT can be discarded." % (draft.draft_id, draft.status),
                "draft_id",
            )
        now_iso = self._now_iso()
        draft.status = "DISCARDED"
        draft.discarded_at = now_iso
        self._install(candidate)
        stored = self.config.dispensing_drafts[draft_id]
        return {
            "draft_id": stored.draft_id,
            "dispensing_id": stored.dispensing_id,
            "change_type": stored.change_type,
            "status": stored.status,
            "discarded_at": stored.discarded_at,
        }

    @tool
    def list_dispensing_drafts(
        self,
        draft_id: Optional[str] = None,
        dispensing_id: Optional[str] = None,
        status: Optional[Literal["DRAFT", "EXPORTED", "DISCARDED"]] = None,
        kit_id: Optional[str] = None,
        subject_id: Optional[str] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List pending, exported or discarded dispensing drafts so the pharmacist can resume them.

        Args:
            draft_id: Optional exact draft identifier.
            dispensing_id: Optional dispensing business ID.
            status: Optional DRAFT, EXPORTED or DISCARDED filter.
            kit_id: Optional kit business ID.
            subject_id: Optional subject business ID.
            limit: Maximum rows to return; default 50.
            offset: Rows to skip before returning results; default 0.

        Returns:
            drafts, ordered by draft_id, each with change_type, base_version, the wire-intended
            fields, local return or void fields, status, created_at,
            exported_confirmation_version and discarded_at, and total matching rows before
            pagination.
        """
        if not _is_int(limit) or limit < 1:
            return _err("REFUSED", "limit must be a positive integer.", "limit")
        if not _is_int(offset) or offset < 0:
            return _err("REFUSED", "offset must be a non-negative integer.", "offset")
        if status is not None and status not in ("DRAFT", "EXPORTED", "DISCARDED"):
            return _err("REFUSED", "status must be DRAFT, EXPORTED or DISCARDED.", "status")
        rows = []
        for draft in self.config.dispensing_drafts.values():
            if draft_id is not None and draft.draft_id != draft_id:
                continue
            if dispensing_id is not None and draft.dispensing_id != dispensing_id:
                continue
            if status is not None and draft.status != status:
                continue
            if kit_id is not None and draft.kit_id != kit_id:
                continue
            if subject_id is not None and draft.subject_id != subject_id:
                continue
            rows.append(draft)
        rows.sort(key=lambda d: d.draft_id)
        total = len(rows)
        return {
            "drafts": [self._draft_public(d) for d in rows[offset: offset + limit]],
            "total": total,
        }

    # -- dispensing lifecycle drafts ---------------------------------------

    @tool
    def record_dispensing_return(
        self,
        dispensing_id: str,
        returned_at: str,
        condition: Literal["INTACT", "DAMAGED", "TEMPERATURE_EXCURSION"],
    ) -> dict:
        """Prepare a versioned subject-return draft from a currently DISPENSED confirmation.

        Nothing on the wire, the kit or the return history changes until the draft is exported;
        the return instant and condition stay local because the wire has no return field.

        Args:
            dispensing_id: Dispensing business ID whose current version must be DISPENSED.
            returned_at: Physical return instant, ISO 8601 UTC, on or after the dispensed_at of the
                current version and no later than the current time.
            condition: INTACT, DAMAGED or TEMPERATURE_EXCURSION.

        Returns:
            The DRAFT row with change_type RETURN, base_version equal to the current version,
            inherited subject, kit, dose, quantity and dispensed_at, final status RETURNED, plus
            returned_at and return_condition. An existing DRAFT for the same dispensing is refused.
        """
        candidate = self._copy()
        if not isinstance(dispensing_id, str) or not dispensing_id.strip():
            return _err("RETURN_NOT_ALLOWED", "dispensing_id must be a non-empty string.", "dispensing_id")
        dispensing_id = dispensing_id.strip()
        current = self._current_confirmation(candidate, dispensing_id)
        if current is None:
            return _err(
                "RETURN_NOT_ALLOWED",
                "Dispensing %s has no exported confirmation version." % dispensing_id,
                "dispensing_id",
            )
        if current.status != "DISPENSED":
            return _err(
                "RETURN_NOT_ALLOWED",
                "Dispensing %s v%d is %s; only a DISPENSED version can be returned."
                % (dispensing_id, current.dispensing_version, current.status),
                "dispensing_id",
            )
        if self._open_draft_for(candidate, dispensing_id) is not None:
            return _err(
                "RETURN_NOT_ALLOWED",
                "Dispensing %s already has an open DRAFT; export or discard it first." % dispensing_id,
                "dispensing_id",
            )
        if condition not in ("INTACT", "DAMAGED", "TEMPERATURE_EXCURSION"):
            return _err(
                "RETURN_NOT_ALLOWED",
                "condition must be INTACT, DAMAGED or TEMPERATURE_EXCURSION.",
                "condition",
            )
        try:
            returned_dt = _parse_dt(returned_at)
        except (ValueError, TypeError):
            return _err("RETURN_NOT_ALLOWED", "returned_at must be an ISO 8601 UTC timestamp.", "returned_at")
        now_dt = self._now_dt()
        if returned_dt < _parse_dt(current.dispensed_at):
            return _err(
                "RETURN_NOT_ALLOWED",
                "returned_at %s is before dispensed_at %s."
                % (_fmt_dt(returned_dt), current.dispensed_at),
                "returned_at",
            )
        if returned_dt > now_dt:
            return _err(
                "RETURN_NOT_ALLOWED",
                "returned_at %s is after the current time %s." % (_fmt_dt(returned_dt), _fmt_dt(now_dt)),
                "returned_at",
            )
        now_iso = _fmt_dt(now_dt)
        draft_id = self._next_id(candidate, "draft_seq", "DRAFT-", 4, candidate.dispensing_drafts)
        draft = DispensingDraft(
            draft_id=draft_id,
            change_type="RETURN",
            dispensing_id=dispensing_id,
            base_version=current.dispensing_version,
            subject_id=current.subject_id,
            kit_id=current.kit_id,
            dose_mg=current.dose_mg,
            quantity=1,
            unit=current.unit,
            dispensed_at=current.dispensed_at,
            returned_at=_fmt_dt(returned_dt),
            return_condition=condition,
            status="DRAFT",
            created_at=now_iso,
        )
        candidate.dispensing_drafts[draft_id] = draft
        self._install(candidate)
        return self._draft_public(self.config.dispensing_drafts[draft_id])

    @tool
    def correct_dispensing_confirmation(
        self,
        dispensing_id: str,
        subject_id: Optional[str] = None,
        kit_id: Optional[str] = None,
        dose_mg: Optional[float] = None,
        dispensed_at: Optional[str] = None,
        restore_dispensed: bool = False,
        previous_kit_disposition: Optional[
            Literal["NEVER_LEFT_PHARMACY", "RETURNED_TO_PHARMACY", "LEFT_UNACCOUNTED"]
        ] = None,
    ) -> dict:
        """Prepare a corrected confirmation version, including reversing a return recorded in error.

        Supplied values replace the current wire fields; omitted values are inherited. The stored
        wire, kit status and return history are unchanged until export. A RETURNED version may not
        switch kit (void it and create a new dispensing instead); a DISPENSED version may switch
        kit only with an explicit former-kit disposition.

        Args:
            dispensing_id: Dispensing business ID whose current version is DISPENSED or RETURNED.
            subject_id: Optional replacement subject business ID.
            kit_id: Optional replacement kit business ID.
            dose_mg: Optional replacement positive dose in milligrams.
            dispensed_at: Optional replacement custody-transfer instant, ISO 8601 UTC.
            restore_dispensed: When true, reverse an erroneous RETURNED status; the new version is
                DISPENSED and the linked return event is marked CORRECTED on export.
            previous_kit_disposition: Required when a DISPENSED correction changes kit:
                NEVER_LEFT_PHARMACY, RETURNED_TO_PHARMACY or LEFT_UNACCOUNTED.

        Returns:
            The DRAFT row with change_type CORRECTION, base_version equal to the current version,
            the resulting wire-intended fields, restore_dispensed and status. VOID versions and an
            already open DRAFT for the same dispensing are refused.
        """
        candidate = self._copy()
        if not isinstance(dispensing_id, str) or not dispensing_id.strip():
            return _err(
                "CORRECTION_NOT_ALLOWED", "dispensing_id must be a non-empty string.", "dispensing_id"
            )
        dispensing_id = dispensing_id.strip()
        current = self._current_confirmation(candidate, dispensing_id)
        if current is None:
            return _err(
                "CORRECTION_NOT_ALLOWED",
                "Dispensing %s has no exported confirmation version." % dispensing_id,
                "dispensing_id",
            )
        if current.status == "VOID":
            return _err(
                "CORRECTION_NOT_ALLOWED",
                "Dispensing %s v%d is VOID and terminal." % (dispensing_id, current.dispensing_version),
                "dispensing_id",
            )
        if self._open_draft_for(candidate, dispensing_id) is not None:
            return _err(
                "CORRECTION_NOT_ALLOWED",
                "Dispensing %s already has an open DRAFT; export or discard it first." % dispensing_id,
                "dispensing_id",
            )
        if not isinstance(restore_dispensed, bool):
            return _err(
                "CORRECTION_NOT_ALLOWED", "restore_dispensed must be a boolean.", "restore_dispensed"
            )
        if restore_dispensed and current.status != "RETURNED":
            return _err(
                "CORRECTION_NOT_ALLOWED",
                "restore_dispensed is only valid when the current version is RETURNED; it is %s."
                % current.status,
                "restore_dispensed",
            )
        new_subject = current.subject_id if subject_id is None else subject_id
        new_kit = current.kit_id if kit_id is None else kit_id
        new_dose = current.dose_mg if dose_mg is None else dose_mg
        new_dispensed = current.dispensed_at if dispensed_at is None else dispensed_at
        kit_changed = isinstance(new_kit, str) and new_kit.strip() != current.kit_id
        if kit_changed and current.status == "RETURNED":
            return _err(
                "CORRECTION_NOT_ALLOWED",
                "A RETURNED version may not change kit because the return event is kit-specific; void it and create a new dispensing.",
                "kit_id",
            )
        if previous_kit_disposition is not None and previous_kit_disposition not in (
            "NEVER_LEFT_PHARMACY", "RETURNED_TO_PHARMACY", "LEFT_UNACCOUNTED"
        ):
            return _err(
                "CORRECTION_NOT_ALLOWED",
                "previous_kit_disposition must be NEVER_LEFT_PHARMACY, RETURNED_TO_PHARMACY or LEFT_UNACCOUNTED.",
                "previous_kit_disposition",
            )
        if kit_changed and previous_kit_disposition is None:
            return _err(
                "CORRECTION_NOT_ALLOWED",
                "A correction that changes kit must state previous_kit_disposition.",
                "previous_kit_disposition",
            )
        error, _kit, moment = self._validate_draft_core(
            candidate, new_subject, new_kit, new_dose, new_dispensed
        )
        if error is not None:
            return error
        now_iso = self._now_iso()
        draft_id = self._next_id(candidate, "draft_seq", "DRAFT-", 4, candidate.dispensing_drafts)
        draft = DispensingDraft(
            draft_id=draft_id,
            change_type="CORRECTION",
            dispensing_id=dispensing_id,
            base_version=current.dispensing_version,
            subject_id=new_subject.strip(),
            kit_id=new_kit.strip(),
            dose_mg=new_dose,
            quantity=1,
            unit=current.unit,
            dispensed_at=_fmt_dt(moment),
            returned_at=current.returned_at,
            return_condition=current.return_condition,
            restore_dispensed=restore_dispensed,
            previous_kit_disposition=previous_kit_disposition if kit_changed else None,
            status="DRAFT",
            created_at=now_iso,
        )
        candidate.dispensing_drafts[draft_id] = draft
        self._install(candidate)
        return self._draft_public(self.config.dispensing_drafts[draft_id])

    @tool
    def void_dispensing_confirmation(
        self,
        dispensing_id: str,
        void_reason: Literal[
            "DATA_ENTRY_ERROR", "DUPLICATE_RECORD", "WRONG_KIT", "SUBJECT_NOT_DISPENSED"
        ],
        kit_custody: Literal[
            "NEVER_LEFT_PHARMACY", "LEFT_UNACCOUNTED", "RETURNED_TO_PHARMACY"
        ],
    ) -> dict:
        """Prepare a terminal VOID version for a confirmation that should not stand at all.

        The custody outcome decides the kit's destination on export: a verified NEVER_LEFT_PHARMACY
        may restore AVAILABLE, RETURNED_TO_PHARMACY leaves the kit RETURNED, and LEFT_UNACCOUNTED
        quarantines it. A current RETURNED version requires RETURNED_TO_PHARMACY.

        Args:
            dispensing_id: Dispensing business ID whose current version is DISPENSED or RETURNED.
            void_reason: DATA_ENTRY_ERROR, DUPLICATE_RECORD, WRONG_KIT or SUBJECT_NOT_DISPENSED.
            kit_custody: NEVER_LEFT_PHARMACY, LEFT_UNACCOUNTED or RETURNED_TO_PHARMACY; a RETURNED
                current version requires RETURNED_TO_PHARMACY.

        Returns:
            The DRAFT row with change_type VOID, base_version equal to the current version,
            inherited wire fields, void_reason, kit_custody and status DRAFT. Nothing changes
            until export, and an already open DRAFT for the same dispensing is refused.
        """
        candidate = self._copy()
        if not isinstance(dispensing_id, str) or not dispensing_id.strip():
            return _err("VOID_NOT_ALLOWED", "dispensing_id must be a non-empty string.", "dispensing_id")
        dispensing_id = dispensing_id.strip()
        current = self._current_confirmation(candidate, dispensing_id)
        if current is None:
            return _err(
                "VOID_NOT_ALLOWED",
                "Dispensing %s has no exported confirmation version." % dispensing_id,
                "dispensing_id",
            )
        if current.status not in ("DISPENSED", "RETURNED"):
            return _err(
                "VOID_NOT_ALLOWED",
                "Dispensing %s v%d is %s; only DISPENSED or RETURNED versions can be voided."
                % (dispensing_id, current.dispensing_version, current.status),
                "dispensing_id",
            )
        if self._open_draft_for(candidate, dispensing_id) is not None:
            return _err(
                "VOID_NOT_ALLOWED",
                "Dispensing %s already has an open DRAFT; export or discard it first." % dispensing_id,
                "dispensing_id",
            )
        if void_reason not in (
            "DATA_ENTRY_ERROR", "DUPLICATE_RECORD", "WRONG_KIT", "SUBJECT_NOT_DISPENSED"
        ):
            return _err(
                "VOID_NOT_ALLOWED",
                "void_reason must be DATA_ENTRY_ERROR, DUPLICATE_RECORD, WRONG_KIT or SUBJECT_NOT_DISPENSED.",
                "void_reason",
            )
        if kit_custody not in (
            "NEVER_LEFT_PHARMACY", "LEFT_UNACCOUNTED", "RETURNED_TO_PHARMACY"
        ):
            return _err(
                "VOID_NOT_ALLOWED",
                "kit_custody must be NEVER_LEFT_PHARMACY, LEFT_UNACCOUNTED or RETURNED_TO_PHARMACY.",
                "kit_custody",
            )
        if current.status == "RETURNED" and kit_custody != "RETURNED_TO_PHARMACY":
            return _err(
                "VOID_NOT_ALLOWED",
                "A RETURNED current version requires kit_custody RETURNED_TO_PHARMACY.",
                "kit_custody",
            )
        now_iso = self._now_iso()
        draft_id = self._next_id(candidate, "draft_seq", "DRAFT-", 4, candidate.dispensing_drafts)
        draft = DispensingDraft(
            draft_id=draft_id,
            change_type="VOID",
            dispensing_id=dispensing_id,
            base_version=current.dispensing_version,
            subject_id=current.subject_id,
            kit_id=current.kit_id,
            dose_mg=current.dose_mg,
            quantity=1,
            unit=current.unit,
            dispensed_at=current.dispensed_at,
            void_reason=void_reason,
            kit_custody=kit_custody,
            status="DRAFT",
            created_at=now_iso,
        )
        candidate.dispensing_drafts[draft_id] = draft
        self._install(candidate)
        return self._draft_public(self.config.dispensing_drafts[draft_id])

    # -- export -------------------------------------------------------------

    def _confirmation_from_draft(self, state, draft, version, status):
        return DispensingConfirmation(
            dispensing_id=draft.dispensing_id,
            dispensing_version=version,
            protocol_id=state.reference.protocol_id,
            protocol_version=state.reference.current_protocol_version,
            site_id=state.reference.site_id,
            subject_id=draft.subject_id,
            kit_id=draft.kit_id,
            dispensed_at=draft.dispensed_at,
            dose_mg=draft.dose_mg,
            quantity=1,
            unit=state.reference.quantity_unit,
            status=status,
        )

    def _validate_kit_for_dispensing(self, state, kit, moment):
        """Return an error envelope when the kit cannot back a dispensed_at at this instant."""
        ref = state.reference
        if kit is None:
            return _err("EXPORT_NOT_ALLOWED", "The dispensing kit is not in pharmacy inventory.", "kit_id")
        if kit.status != "AVAILABLE":
            return _err(
                "EXPORT_NOT_ALLOWED",
                "Kit %s is %s; only an AVAILABLE kit can be dispensed." % (kit.kit_id, kit.status),
                "kit_id",
            )
        if kit.protocol_id != ref.protocol_id or kit.protocol_version != ref.current_protocol_version:
            return _err(
                "EXPORT_NOT_ALLOWED",
                "Kit %s is under protocol %s v%s, not %s v%d."
                % (kit.kit_id, kit.protocol_id, kit.protocol_version, ref.protocol_id, ref.current_protocol_version),
                "kit_id",
            )
        if not kit.lot_number or not kit.expiration_date:
            return _err(
                "EXPORT_NOT_ALLOWED",
                "Kit %s has no verified lot and expiry; verify the label before dispensing." % kit.kit_id,
                "kit_id",
            )
        shipment = state.drug_shipments.get(
            self._shipment_key(kit.shipment_id, kit.shipment_version)
        )
        if shipment is None:
            return _err(
                "EXPORT_NOT_ALLOWED",
                "Kit %s references shipment %s v%d which the pharmacy does not hold."
                % (kit.kit_id, kit.shipment_id, kit.shipment_version),
                "kit_id",
            )
        if shipment.status == "VOID":
            return _err(
                "EXPORT_NOT_ALLOWED",
                "Kit %s comes from VOID shipment %s v%d."
                % (kit.kit_id, kit.shipment_id, kit.shipment_version),
                "kit_id",
            )
        receipt = state.receipts.get(kit.receipt_id) if kit.receipt_id else None
        if receipt is None or receipt.status != "ACTIVE":
            return _err(
                "EXPORT_NOT_ALLOWED",
                "Kit %s has no ACTIVE receipt; record pharmacy receipt first." % kit.kit_id,
                "kit_id",
            )
        if moment < _parse_dt(receipt.received_at):
            return _err(
                "EXPORT_NOT_ALLOWED",
                "dispensed_at %s is before the kit receipt instant %s."
                % (_fmt_dt(moment), receipt.received_at),
                "dispensed_at",
            )
        if _parse_date(kit.expiration_date) < _eastern_date(moment):
            return _err(
                "EXPORT_NOT_ALLOWED",
                "Kit %s expired on %s, before the dispensed_at date."
                % (kit.kit_id, kit.expiration_date),
                "kit_id",
            )
        return None

    @tool
    def export_dispensing_confirmation(self, draft_id: str) -> dict:
        """Export the next dispensing-confirmation wire version from a prepared draft.

        A NEW draft becomes version 1 DISPENSED and transfers custody to the subject; a RETURN
        draft becomes the next RETURNED version and creates the local return event; a CORRECTION
        becomes the next version of the same status (or DISPENSED when restore_dispensed reverses
        a return); a VOID draft becomes a terminal VOID version and applies its custody outcome to
        the kit. A kit under a local quarantine hold keeps that hold through a correction or return
        export; only release_kit, a documented receipt re-assessment or an explicit custody outcome
        clears a hold. Exporting an unchanged correction, or an already exported draft, returns the
        existing wire object without writing.

        Args:
            draft_id: Draft identifier from prepare_dispensing, record_dispensing_return,
                correct_dispensing_confirmation, void_dispensing_confirmation or
                list_dispensing_drafts.

        Returns:
            The exact wire object: dispensing_id, dispensing_version, protocol_id,
            protocol_version, site_id, subject_id, kit_id, dispensed_at, dose_mg, quantity, unit
            and status. Local return, void, custody and audit detail stay in
            list_dispensing_confirmations.
        """
        candidate = self._copy()
        if not isinstance(draft_id, str):
            return _err("EXPORT_NOT_ALLOWED", "draft_id must be a string.", "draft_id")
        draft = candidate.dispensing_drafts.get(draft_id)
        if draft is None:
            return _err("DRAFT_NOT_FOUND", "Draft %s does not exist." % draft_id, "draft_id")
        if draft.status == "EXPORTED":
            stored = self._find_confirmation(
                candidate, draft.dispensing_id, draft.exported_confirmation_version
            )
            if stored is None:
                return _err(
                    "EXPORT_NOT_ALLOWED",
                    "Draft %s was exported but its confirmation version is missing." % draft.dispensing_id,
                    "draft_id",
                )
            return self._wire(stored)
        if draft.status != "DRAFT":
            return _err(
                "EXPORT_NOT_ALLOWED",
                "Draft %s is %s and cannot be exported." % (draft.draft_id, draft.status),
                "draft_id",
            )

        now_dt = self._now_dt()
        now_iso = _fmt_dt(now_dt)
        ref = candidate.reference

        if draft.change_type == "NEW":
            for confirmation in candidate.dispensing_confirmations.values():
                if confirmation.dispensing_id == draft.dispensing_id:
                    return _err(
                        "EXPORT_NOT_ALLOWED",
                        "Dispensing %s already has confirmation version %d; use correct_dispensing_confirmation."
                        % (draft.dispensing_id, confirmation.dispensing_version),
                        "draft_id",
                    )
            subject = candidate.subject_references.get(draft.subject_id)
            if subject is None or subject.status != "ACTIVE":
                return _err(
                    "EXPORT_NOT_ALLOWED",
                    "Subject %s has no ACTIVE site-reported reference." % draft.subject_id,
                    "subject_id",
                )
            if subject.protocol_version != ref.current_protocol_version:
                return _err(
                    "EXPORT_NOT_ALLOWED",
                    "Subject %s is recorded for protocol version %d, not %d."
                    % (draft.subject_id, subject.protocol_version, ref.current_protocol_version),
                    "subject_id",
                )
            if not _is_number(draft.dose_mg) or draft.dose_mg <= 0:
                return _err("EXPORT_NOT_ALLOWED", "dose_mg must be a positive finite number.", "dose_mg")
            try:
                moment = _parse_dt(draft.dispensed_at)
            except ValueError:
                return _err(
                    "EXPORT_NOT_ALLOWED", "dispensed_at is not an ISO 8601 UTC timestamp.", "dispensed_at"
                )
            if moment > now_dt:
                return _err(
                    "EXPORT_NOT_ALLOWED",
                    "dispensed_at %s is after the current time %s."
                    % (_fmt_dt(moment), _fmt_dt(now_dt)),
                    "dispensed_at",
                )
            kit = candidate.kits.get(draft.kit_id)
            problem = self._validate_kit_for_dispensing(candidate, kit, moment)
            if problem is not None:
                return problem
            confirmation = self._confirmation_from_draft(candidate, draft, 1, "DISPENSED")
            confirmation.created_by = self._actor()
            confirmation.exported_at = now_iso
            confirmation.is_current = True
            candidate.dispensing_confirmations[
                self._confirmation_key(draft.dispensing_id, 1)
            ] = confirmation
            kit.status = "DISPENSED"
            kit.quarantine_reason = None
            kit.quarantined_at = None
            kit.current_dispensing_id = draft.dispensing_id
            kit.current_dispensing_version = 1
            kit.last_updated_at = now_iso
            draft.status = "EXPORTED"
            draft.exported_confirmation_version = 1
            self._install(candidate)
            return self._wire(self.config.dispensing_confirmations[
                self._confirmation_key(draft.dispensing_id, 1)
            ])

        current = self._current_confirmation(candidate, draft.dispensing_id)
        if current is None:
            return _err(
                "EXPORT_NOT_ALLOWED",
                "Dispensing %s has no confirmation version to build on." % draft.dispensing_id,
                "draft_id",
            )
        if current.dispensing_version != draft.base_version:
            return _err(
                "EXPORT_NOT_ALLOWED",
                "Draft %s is based on version %d but version %d is current; discard the draft and prepare a new one."
                % (draft.draft_id, draft.base_version, current.dispensing_version),
                "draft_id",
            )

        if draft.change_type == "RETURN":
            if current.status != "DISPENSED":
                return _err(
                    "EXPORT_NOT_ALLOWED",
                    "Dispensing %s v%d is %s; a return needs a DISPENSED version."
                    % (draft.dispensing_id, current.dispensing_version, current.status),
                    "draft_id",
                )
            if draft.returned_at is None or draft.return_condition not in (
                "INTACT", "DAMAGED", "TEMPERATURE_EXCURSION"
            ):
                return _err(
                    "EXPORT_NOT_ALLOWED",
                    "A return draft needs returned_at and a valid return condition.",
                    "draft_id",
                )
            try:
                returned_dt = _parse_dt(draft.returned_at)
            except ValueError:
                return _err(
                    "EXPORT_NOT_ALLOWED", "returned_at is not an ISO 8601 UTC timestamp.", "returned_at"
                )
            if returned_dt < _parse_dt(current.dispensed_at) or returned_dt > now_dt:
                return _err(
                    "EXPORT_NOT_ALLOWED",
                    "returned_at %s must fall between dispensed_at %s and the current time %s."
                    % (_fmt_dt(returned_dt), current.dispensed_at, _fmt_dt(now_dt)),
                    "returned_at",
                )
            new_version = current.dispensing_version + 1
            return_id = self._next_id(
                candidate, "return_seq", "RET-2026-", 4, candidate.dispensing_returns
            )
            confirmation = self._confirmation_from_draft(candidate, draft, new_version, "RETURNED")
            confirmation.returned_at = _fmt_dt(returned_dt)
            confirmation.return_condition = draft.return_condition
            confirmation.return_id = return_id
            confirmation.created_by = self._actor()
            confirmation.exported_at = now_iso
            confirmation.is_current = True
            current.is_current = False
            candidate.dispensing_confirmations[
                self._confirmation_key(draft.dispensing_id, new_version)
            ] = confirmation
            candidate.dispensing_returns[return_id] = DispensingReturn(
                return_id=return_id,
                dispensing_id=draft.dispensing_id,
                kit_id=confirmation.kit_id,
                returned_at=confirmation.returned_at,
                quantity_returned=1,
                condition=draft.return_condition,
                recorded_by=self._actor(),
                status="ACTIVE",
            )
            kit = candidate.kits.get(confirmation.kit_id)
            if kit is not None:
                if kit.status != "QUARANTINED":
                    kit.status = "RETURNED"
                    kit.quarantine_reason = None
                    kit.quarantined_at = None
                kit.current_dispensing_id = draft.dispensing_id
                kit.current_dispensing_version = new_version
                kit.last_updated_at = now_iso
            draft.status = "EXPORTED"
            draft.exported_confirmation_version = new_version
            self._install(candidate)
            return self._wire(self.config.dispensing_confirmations[
                self._confirmation_key(draft.dispensing_id, new_version)
            ])

        if draft.change_type == "CORRECTION":
            if current.status == "VOID":
                return _err(
                    "EXPORT_NOT_ALLOWED",
                    "Dispensing %s v%d is VOID and terminal."
                    % (draft.dispensing_id, current.dispensing_version),
                    "draft_id",
                )
            restore = bool(draft.restore_dispensed)
            if restore and current.status != "RETURNED":
                return _err(
                    "EXPORT_NOT_ALLOWED",
                    "restore_dispensed needs a RETURNED base version; it is %s." % current.status,
                    "restore_dispensed",
                )
            new_status = "DISPENSED" if restore else current.status
            unchanged = (
                draft.subject_id == current.subject_id
                and draft.kit_id == current.kit_id
                and draft.dose_mg == current.dose_mg
                and draft.dispensed_at == current.dispensed_at
                and new_status == current.status
            )
            if unchanged:
                draft.status = "EXPORTED"
                draft.exported_confirmation_version = current.dispensing_version
                self._install(candidate)
                return self._wire(self.config.dispensing_confirmations[
                    self._confirmation_key(current.dispensing_id, current.dispensing_version)
                ])
            subject = candidate.subject_references.get(draft.subject_id)
            if subject is None or subject.status != "ACTIVE":
                return _err(
                    "EXPORT_NOT_ALLOWED",
                    "Subject %s has no ACTIVE site-reported reference." % draft.subject_id,
                    "subject_id",
                )
            if not _is_number(draft.dose_mg) or draft.dose_mg <= 0:
                return _err("EXPORT_NOT_ALLOWED", "dose_mg must be a positive finite number.", "dose_mg")
            try:
                moment = _parse_dt(draft.dispensed_at)
            except ValueError:
                return _err(
                    "EXPORT_NOT_ALLOWED", "dispensed_at is not an ISO 8601 UTC timestamp.", "dispensed_at"
                )
            if moment > now_dt:
                return _err(
                    "EXPORT_NOT_ALLOWED",
                    "dispensed_at %s is after the current time %s."
                    % (_fmt_dt(moment), _fmt_dt(now_dt)),
                    "dispensed_at",
                )
            kit_changed = draft.kit_id != current.kit_id
            if kit_changed:
                if current.status == "RETURNED":
                    return _err(
                        "EXPORT_NOT_ALLOWED",
                        "A RETURNED version may not change kit; void it and create a new dispensing.",
                        "kit_id",
                    )
                if draft.previous_kit_disposition not in (
                    "NEVER_LEFT_PHARMACY", "RETURNED_TO_PHARMACY", "LEFT_UNACCOUNTED"
                ):
                    return _err(
                        "EXPORT_NOT_ALLOWED",
                        "Changing kit on a correction needs previous_kit_disposition NEVER_LEFT_PHARMACY, RETURNED_TO_PHARMACY or LEFT_UNACCOUNTED.",
                        "previous_kit_disposition",
                    )
                old_kit = candidate.kits.get(current.kit_id)
                receipt = candidate.receipts.get(old_kit.receipt_id) if old_kit and old_kit.receipt_id else None
                if old_kit is not None and (receipt is None or receipt.status != "ACTIVE"):
                    return _err(
                        "EXPORT_NOT_ALLOWED",
                        "Former kit %s has no ACTIVE receipt to correct against." % current.kit_id,
                        "kit_id",
                    )
            new_kit = candidate.kits.get(draft.kit_id)
            if kit_changed:
                problem = self._validate_kit_for_dispensing(candidate, new_kit, moment)
                if problem is not None:
                    return problem
            else:
                if new_kit is None:
                    return _err(
                        "EXPORT_NOT_ALLOWED",
                        "Kit %s is not in pharmacy inventory." % draft.kit_id,
                        "kit_id",
                    )
                if not new_kit.lot_number or not new_kit.expiration_date:
                    return _err(
                        "EXPORT_NOT_ALLOWED",
                        "Kit %s has no verified lot and expiry." % new_kit.kit_id,
                        "kit_id",
                    )
                receipt = candidate.receipts.get(new_kit.receipt_id) if new_kit.receipt_id else None
                if receipt is None or receipt.status != "ACTIVE":
                    return _err(
                        "EXPORT_NOT_ALLOWED",
                        "Kit %s has no ACTIVE receipt." % new_kit.kit_id,
                        "kit_id",
                    )
                if moment < _parse_dt(receipt.received_at):
                    return _err(
                        "EXPORT_NOT_ALLOWED",
                        "dispensed_at %s is before the kit receipt instant %s."
                        % (_fmt_dt(moment), receipt.received_at),
                        "dispensed_at",
                    )
                if _parse_date(new_kit.expiration_date) < _eastern_date(moment):
                    return _err(
                        "EXPORT_NOT_ALLOWED",
                        "Kit %s expired on %s, before the dispensed_at date."
                        % (new_kit.kit_id, new_kit.expiration_date),
                        "kit_id",
                    )
            if new_status == "RETURNED":
                if current.returned_at is None:
                    return _err(
                        "EXPORT_NOT_ALLOWED",
                        "The RETURNED version has no local return event to preserve.",
                        "draft_id",
                    )
                returned_dt = _parse_dt(current.returned_at)
                if returned_dt < moment or returned_dt > now_dt:
                    return _err(
                        "EXPORT_NOT_ALLOWED",
                        "The recorded return instant %s must fall between the corrected dispensed_at %s and the current time %s."
                        % (current.returned_at, _fmt_dt(moment), _fmt_dt(now_dt)),
                        "dispensed_at",
                    )
            new_version = current.dispensing_version + 1
            confirmation = self._confirmation_from_draft(candidate, draft, new_version, new_status)
            confirmation.created_by = self._actor()
            confirmation.exported_at = now_iso
            confirmation.is_current = True
            if new_status == "RETURNED":
                confirmation.returned_at = current.returned_at
                confirmation.return_condition = current.return_condition
                confirmation.return_id = current.return_id
            current.is_current = False
            candidate.dispensing_confirmations[
                self._confirmation_key(draft.dispensing_id, new_version)
            ] = confirmation
            if kit_changed:
                old_kit = candidate.kits.get(current.kit_id)
                if old_kit is not None:
                    self._hold_kit(old_kit, draft.previous_kit_disposition, now_iso, candidate)
                    # The corrected version names a different kit, so the retired kit no longer
                    # references the live dispensing confirmation.
                    old_kit.current_dispensing_id = None
                    old_kit.current_dispensing_version = None
            if new_kit is not None:
                if not kit_changed and new_kit.status == "QUARANTINED":
                    # A local quarantine hold is independent inventory evidence: only
                    # release_kit, a documented receipt re-assessment or an explicit custody
                    # outcome may clear it, so the wire correction leaves the hold untouched.
                    new_kit.current_dispensing_id = draft.dispensing_id
                    new_kit.current_dispensing_version = new_version
                    new_kit.last_updated_at = now_iso
                else:
                    if new_status == "DISPENSED":
                        new_kit.status = "DISPENSED"
                    else:
                        new_kit.status = "RETURNED"
                    new_kit.quarantine_reason = None
                    new_kit.quarantined_at = None
                    new_kit.current_dispensing_id = draft.dispensing_id
                    new_kit.current_dispensing_version = new_version
                    new_kit.last_updated_at = now_iso
            if restore and current.return_id:
                event = candidate.dispensing_returns.get(current.return_id)
                if event is not None:
                    event.status = "CORRECTED"
            draft.status = "EXPORTED"
            draft.exported_confirmation_version = new_version
            self._install(candidate)
            return self._wire(self.config.dispensing_confirmations[
                self._confirmation_key(draft.dispensing_id, new_version)
            ])

        if draft.change_type == "VOID":
            if current.status not in ("DISPENSED", "RETURNED"):
                return _err(
                    "EXPORT_NOT_ALLOWED",
                    "Dispensing %s v%d is %s; only DISPENSED or RETURNED versions can be voided."
                    % (draft.dispensing_id, current.dispensing_version, current.status),
                    "draft_id",
                )
            if draft.void_reason not in (
                "DATA_ENTRY_ERROR", "DUPLICATE_RECORD", "WRONG_KIT", "SUBJECT_NOT_DISPENSED"
            ):
                return _err(
                    "EXPORT_NOT_ALLOWED",
                    "void_reason is not a supported reason.",
                    "void_reason",
                )
            if draft.kit_custody not in (
                "NEVER_LEFT_PHARMACY", "LEFT_UNACCOUNTED", "RETURNED_TO_PHARMACY"
            ):
                return _err(
                    "EXPORT_NOT_ALLOWED",
                    "kit_custody must be NEVER_LEFT_PHARMACY, LEFT_UNACCOUNTED or RETURNED_TO_PHARMACY.",
                    "kit_custody",
                )
            if current.status == "RETURNED" and draft.kit_custody != "RETURNED_TO_PHARMACY":
                return _err(
                    "EXPORT_NOT_ALLOWED",
                    "A RETURNED current version requires kit_custody RETURNED_TO_PHARMACY.",
                    "kit_custody",
                )
            new_version = current.dispensing_version + 1
            confirmation = self._confirmation_from_draft(candidate, draft, new_version, "VOID")
            confirmation.created_by = self._actor()
            confirmation.exported_at = now_iso
            confirmation.void_reason = draft.void_reason
            confirmation.is_current = True
            current.is_current = False
            candidate.dispensing_confirmations[
                self._confirmation_key(draft.dispensing_id, new_version)
            ] = confirmation
            kit = candidate.kits.get(confirmation.kit_id)
            if kit is not None:
                self._hold_kit(kit, draft.kit_custody, now_iso, candidate)
                # A void version is terminal: custody is no longer held by the subject, so the
                # kit must not keep pointing at a version that can never be resolved.
                kit.current_dispensing_id = None
                kit.current_dispensing_version = None
            draft.status = "EXPORTED"
            draft.exported_confirmation_version = new_version
            self._install(candidate)
            return self._wire(self.config.dispensing_confirmations[
                self._confirmation_key(draft.dispensing_id, new_version)
            ])

        return _err(
            "EXPORT_NOT_ALLOWED",
            "Draft change_type %s cannot be exported." % draft.change_type,
            "draft_id",
        )

    def _find_confirmation(self, state, dispensing_id, version):
        if version is None:
            return None
        return state.dispensing_confirmations.get(self._confirmation_key(dispensing_id, version))

    @tool
    def list_dispensing_confirmations(
        self,
        dispensing_id: Optional[str] = None,
        subject_id: Optional[str] = None,
        kit_id: Optional[str] = None,
        status: Optional[Literal["DISPENSED", "RETURNED", "VOID"]] = None,
        current_only: bool = False,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List every dispensing-confirmation version with currentness and local lifecycle detail.

        Args:
            dispensing_id: Optional exact dispensing business ID.
            subject_id: Optional subject business ID filter.
            kit_id: Optional kit business ID filter.
            status: Optional DISPENSED, RETURNED or VOID filter.
            current_only: When true, return only the highest version per dispensing_id.
            limit: Maximum rows to return; default 50.
            offset: Rows to skip before returning results; default 0.

        Returns:
            dispensings, ordered by dispensing_id then dispensing_version, each with all twelve
            wire fields plus returned_at, return_condition, void_reason, created_by, exported_at,
            is_current and a return_event object (return_id, returned_at, quantity_returned,
            condition, status) when a return exists, and total matching rows before pagination.
        """
        if not isinstance(current_only, bool):
            return _err("REFUSED", "current_only must be a boolean.", "current_only")
        if not _is_int(limit) or limit < 1:
            return _err("REFUSED", "limit must be a positive integer.", "limit")
        if not _is_int(offset) or offset < 0:
            return _err("REFUSED", "offset must be a non-negative integer.", "offset")
        if status is not None and status not in ("DISPENSED", "RETURNED", "VOID"):
            return _err("REFUSED", "status must be DISPENSED, RETURNED or VOID.", "status")
        rows = []
        for confirmation in self.config.dispensing_confirmations.values():
            if dispensing_id is not None and confirmation.dispensing_id != dispensing_id:
                continue
            if subject_id is not None and confirmation.subject_id != subject_id:
                continue
            if kit_id is not None and confirmation.kit_id != kit_id:
                continue
            if status is not None and confirmation.status != status:
                continue
            if current_only and not confirmation.is_current:
                continue
            rows.append(confirmation)
        rows.sort(key=lambda c: (c.dispensing_id, c.dispensing_version))
        total = len(rows)
        output = []
        for confirmation in rows[offset: offset + limit]:
            row = self._wire(confirmation)
            row["returned_at"] = confirmation.returned_at
            row["return_condition"] = confirmation.return_condition
            row["void_reason"] = confirmation.void_reason
            row["created_by"] = confirmation.created_by
            row["exported_at"] = confirmation.exported_at
            row["is_current"] = confirmation.is_current
            event = (
                self.config.dispensing_returns.get(confirmation.return_id)
                if confirmation.return_id
                else None
            )
            row["return_event"] = (
                None
                if event is None
                else {
                    "return_id": event.return_id,
                    "returned_at": event.returned_at,
                    "quantity_returned": event.quantity_returned,
                    "condition": event.condition,
                    "status": event.status,
                }
            )
            output.append(row)
        return {"dispensings": output, "total": total}

    @tool
    def get_reference_data(self) -> dict:
        """Return the static protocol, facility, unit, storage-range and closed-set vocabularies.

        Returns:
            The protocol, sponsor, site, pharmacy and investigator reference values, the closed
            quantity unit, the simulator-local refrigerated storage range 2.0-8.0 C inclusive, and
            the shipment, kit, confirmation, receipt, return, void, disposition and custody
            vocabularies used by pharmacy workflows. No parameters and no writes.
        """
        return self.config.reference.model_dump()


TOOL_CLASS = RiverbendResearchPharmacy
