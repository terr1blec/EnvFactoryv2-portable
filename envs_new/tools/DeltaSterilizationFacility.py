"""Delta Sterilization Facility (TREATMENT-DEL-311) autoclave treatment console.

The treatment facility manager's console for the 2026 Cypress Bend regulated medical waste
program. It imports Pelican Biohazard Transport's versioned custody manifests, records signed
receipt and treatment batches, and exports versioned treatment certificates to Cypress Bend
Medical Center and versioned treatment batch reports to Bayou Environmental Quality.
"""

import math
from datetime import datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, Field, model_validator

from src.utils.decorator import tool

PROGRAM_ID = "RMW-2026-CB"
FACILITY_PERMIT_ID = "TREATMENT-DEL-311"
OPENING_TIME = "2026-07-20T14:00:00+00:00"
WEIGHT_STEP = Decimal("0.1")
MIN_AUTOCLAVE_TEMPERATURE_C = Decimal("120.0")
MIN_AUTOCLAVE_PRESSURE_PSI = Decimal("15.0")
MIN_AUTOCLAVE_CYCLE = timedelta(minutes=30)

WasteStream = Literal["SHARPS", "RED_BAG", "PHARMACEUTICAL"]
SiteCode = Literal["SITE-CBM-NT", "SITE-CBM-ER"]
ManifestStatus = Literal["PICKED_UP", "VOID"]
TreatmentMethod = Literal["AUTOCLAVE", "INCINERATION"]
TreatmentResult = Literal["PASS", "FAIL"]
DeviationCode = Literal["TEMP_EXCURSION", "CYCLE_ABORT", "CONTAINER_DAMAGE"]
RecordStatus = Literal["FINAL", "RETIRED"]

SITE_CODES = ("SITE-CBM-NT", "SITE-CBM-ER")
WASTE_STREAMS = ("SHARPS", "RED_BAG", "PHARMACEUTICAL")
MANIFEST_STATUSES = ("PICKED_UP", "VOID")
TREATMENT_METHODS = ("AUTOCLAVE", "INCINERATION")
TREATMENT_RESULTS = ("PASS", "FAIL")
DEVIATION_CODES = ("TEMP_EXCURSION", "CYCLE_ABORT", "CONTAINER_DAMAGE")
RECORD_STATUSES = ("FINAL", "RETIRED")


# ---------------------------------------------------------------------------
# Schema
# ---------------------------------------------------------------------------


class ReceivedTransportManifest(BaseModel):
    """Verbatim Delta copy of one Pelican transport-manifest version."""

    record_key: str = Field(description="Local composite key '<manifest_id>#<version>' of this stored version.")
    manifest_id: str = Field(description="Pelican business identifier TM-YYYY-NNNN; never edited by Delta.")
    version: int = Field(ge=1, description="Manifest version; starts at 1 and the highest version is current.")
    predecessor_version: Optional[int] = Field(
        default=None, ge=1, description="Immediately prior version of the same manifest_id; null only on version 1."
    )
    pickup_request_id: str = Field(description="Upstream hospital pickup request identifier PR-YYYY-NNNN named by Pelican.")
    pickup_request_version: int = Field(ge=1, description="Version of the upstream pickup request named by Pelican.")
    transporter_permit_id: str = Field(description="Transporter permit identity, e.g. TRANSPORTER-PEL-208.")
    vehicle_id: str = Field(description="Transporter vehicle identifier.")
    driver_id: str = Field(description="Transporter driver identifier.")
    pickup_at: str = Field(description="ISO 8601 UTC custody-transfer timestamp.")
    site_code: SiteCode = Field(description="Hospital site code: SITE-CBM-NT or SITE-CBM-ER.")
    waste_stream: WasteStream = Field(description="Waste stream: SHARPS, RED_BAG or PHARMACEUTICAL.")
    container_count: int = Field(ge=0, description="Container count stated on the manifest.")
    gross_weight_lb: float = Field(ge=0, description="Gross weight in decimal pounds to one decimal place.")
    tare_weight_lb: float = Field(ge=0, description="Tare weight in decimal pounds to one decimal place.")
    net_weight_lb: float = Field(ge=0, description="Net weight in decimal pounds to one decimal place; preserved verbatim.")
    seal_numbers: List[str] = Field(default_factory=list, description="Seal numbers as received; empty when none.")
    status: ManifestStatus = Field(description="PICKED_UP or VOID; a VOID manifest cannot be received or treated.")
    recorded_at: str = Field(description="ISO 8601 UTC Pelican recording timestamp.")

    @model_validator(mode="after")
    def _check_record_key(self) -> "ReceivedTransportManifest":
        expected = "%s#%d" % (self.manifest_id, self.version)
        if self.record_key != expected:
            raise ValueError(
                "record_key must be '%s' for transport manifest %s version %d" % (expected, self.manifest_id, self.version)
            )
        return self


class ManifestReceipt(BaseModel):
    """Delta's signed acceptance of the physical shipment for one manifest version."""

    receipt_key: str = Field(description="Local key of this receipt; it is the manifest_id that was received.")
    manifest_id: str = Field(description="Received manifest identifier.")
    manifest_version: int = Field(ge=1, description="Exact manifest version accepted at receipt.")
    receipt_at: str = Field(description="ISO 8601 UTC signed acceptance timestamp.")
    received_container_count: int = Field(ge=0, description="Physically counted containers at receipt.")
    seals_intact: bool = Field(description="Local seal-check result; does not modify the manifest wire.")

    @model_validator(mode="after")
    def _check_record_key(self) -> "ManifestReceipt":
        if self.receipt_key != self.manifest_id:
            raise ValueError("receipt_key must be '%s' for the receipt of manifest %s" % (self.manifest_id, self.manifest_id))
        return self


class TreatmentBatch(BaseModel):
    """Delta's versioned treatment event and source snapshot for the state batch report."""

    record_key: str = Field(description="Local composite key '<treatment_batch_id>#<version>'.")
    treatment_batch_id: str = Field(description="Delta business identifier TB-YYYY-NNNN.")
    version: int = Field(ge=1, description="Starts at 1; the highest version is current.")
    predecessor_version: Optional[int] = Field(
        default=None, ge=1, description="Immediately prior version of the same treatment_batch_id; null only on version 1."
    )
    replaces_treatment_batch_id: Optional[str] = Field(
        default=None, description="Null unless this is a new treatment_batch_id replacing a retired batch."
    )
    facility_permit_id: Literal["TREATMENT-DEL-311"] = Field(
        default=FACILITY_PERMIT_ID, description="Fixed to TREATMENT-DEL-311, Delta's state treatment facility permit."
    )
    manifest_id: str = Field(description="Received manifest identifier treated by this batch.")
    manifest_version: int = Field(ge=1, description="Exact received manifest version treated by this batch.")
    waste_stream: WasteStream = Field(description="Waste stream copied from the treated manifest.")
    container_count: int = Field(ge=1, description="Treated container count, greater than zero.")
    net_weight_lb: float = Field(gt=0, description="Treated net weight in decimal pounds to one decimal place.")
    treatment_method: TreatmentMethod = Field(description="AUTOCLAVE or INCINERATION on the wire; Delta can create AUTOCLAVE only.")
    treatment_started_at: str = Field(description="ISO 8601 UTC treatment start; at or after the manifest receipt.")
    treatment_completed_at: str = Field(description="ISO 8601 UTC treatment completion; at or after the start.")
    treatment_result: TreatmentResult = Field(description="PASS or FAIL; FAIL is a successfully recorded outcome.")
    deviation_code: Optional[DeviationCode] = Field(
        default=None, description="Null for no deviation, or TEMP_EXCURSION, CYCLE_ABORT, CONTAINER_DAMAGE."
    )
    status: RecordStatus = Field(description="FINAL or RETIRED.")
    submitted_at: Optional[str] = Field(default=None, description="ISO 8601 UTC batch-report export time; null until exported.")

    @model_validator(mode="after")
    def _check_record_key(self) -> "TreatmentBatch":
        expected = "%s#%d" % (self.treatment_batch_id, self.version)
        if self.record_key != expected:
            raise ValueError(
                "record_key must be '%s' for treatment batch %s version %d"
                % (expected, self.treatment_batch_id, self.version)
            )
        return self


class AutoclaveRunLog(BaseModel):
    """Local operating evidence supporting an autoclave result; never exported on either wire."""

    record_key: str = Field(description="Local key of the batch version this log supports.")
    treatment_batch_id: str = Field(description="Batch whose result this log supports.")
    treatment_batch_version: int = Field(ge=1, description="Batch version whose result this log supports.")
    temperature_c: float = Field(description="Measured autoclave temperature in Celsius.")
    pressure_psi: float = Field(description="Measured autoclave pressure in psi.")
    cycle_duration_minutes: int = Field(ge=0, description="Derived from the batch start and completion timestamps.")
    sharps_rendering_confirmed: bool = Field(description="True only when the SHARPS rendering or encapsulation step ran.")

    @model_validator(mode="after")
    def _check_record_key(self) -> "AutoclaveRunLog":
        expected = "%s#%d" % (self.treatment_batch_id, self.treatment_batch_version)
        if self.record_key != expected:
            raise ValueError(
                "record_key must be '%s' for treatment batch %s version %d"
                % (expected, self.treatment_batch_id, self.treatment_batch_version)
            )
        return self


class TreatmentCertificate(BaseModel):
    """Versioned hospital-facing evidence that a manifest version and batch were treated."""

    record_key: str = Field(description="Local composite key '<certificate_id>#<version>'.")
    certificate_id: str = Field(description="Delta business identifier TC-YYYY-NNNN.")
    version: int = Field(ge=1, description="Starts at 1; the highest version is current.")
    predecessor_version: Optional[int] = Field(
        default=None, ge=1, description="Immediately prior version of the same certificate_id; null only on version 1."
    )
    replaces_certificate_id: Optional[str] = Field(
        default=None, description="Null unless this is a new certificate_id replacing a retired certificate."
    )
    manifest_id: str = Field(description="Received manifest identifier evidenced by this certificate.")
    manifest_version: int = Field(ge=1, description="Exact received manifest version evidenced by this certificate.")
    treatment_batch_id: str = Field(description="Treatment batch evidenced by this certificate.")
    treatment_method: TreatmentMethod = Field(description="Treatment method copied from the named batch.")
    receipt_at: str = Field(description="Facility receipt timestamp for the named manifest version.")
    treated_at: str = Field(description="Treatment completion timestamp copied from the named batch.")
    container_count: int = Field(ge=1, description="Treated container count copied from the named batch.")
    net_weight_lb: float = Field(gt=0, description="Treated net weight in decimal pounds to one decimal place.")
    treatment_result: TreatmentResult = Field(description="PASS or FAIL copied from the named batch.")
    deviation_code: Optional[DeviationCode] = Field(
        default=None, description="Null or TEMP_EXCURSION, CYCLE_ABORT, CONTAINER_DAMAGE copied from the named batch."
    )
    status: RecordStatus = Field(description="FINAL or RETIRED.")
    issued_at: str = Field(description="ISO 8601 UTC certificate issue timestamp.")

    @model_validator(mode="after")
    def _check_record_key(self) -> "TreatmentCertificate":
        expected = "%s#%d" % (self.certificate_id, self.version)
        if self.record_key != expected:
            raise ValueError(
                "record_key must be '%s' for treatment certificate %s version %d"
                % (expected, self.certificate_id, self.version)
            )
        return self


def _opening_manifests() -> Dict[str, ReceivedTransportManifest]:
    row = ReceivedTransportManifest(
        record_key="TM-2026-0031#1",
        manifest_id="TM-2026-0031",
        version=1,
        predecessor_version=None,
        pickup_request_id="PR-2026-0041",
        pickup_request_version=1,
        transporter_permit_id="TRANSPORTER-PEL-208",
        vehicle_id="VEH-12",
        driver_id="DRV-047",
        pickup_at="2026-07-17T13:20:00Z",
        site_code="SITE-CBM-ER",
        waste_stream="RED_BAG",
        container_count=9,
        gross_weight_lb=214.6,
        tare_weight_lb=82.2,
        net_weight_lb=132.4,
        seal_numbers=["SL-88214", "SL-88215"],
        status="PICKED_UP",
        recorded_at="2026-07-17T13:25:00Z",
    )
    return {row.record_key: row}


class MainModel(BaseModel):
    """Complete Delta Sterilization Facility console state."""

    current_time: str = Field(default=OPENING_TIME, description="Current simulator instant, ISO 8601 UTC.")
    manifests: Dict[str, ReceivedTransportManifest] = Field(
        default_factory=_opening_manifests, description="Every received Pelican manifest version, keyed '<manifest_id>#<version>'."
    )
    receipts: Dict[str, ManifestReceipt] = Field(
        default_factory=dict, description="Delta signed receipts, keyed by the received manifest_id."
    )
    batches: Dict[str, TreatmentBatch] = Field(
        default_factory=dict, description="Every treatment batch version, keyed '<treatment_batch_id>#<version>'."
    )
    autoclave_runs: Dict[str, AutoclaveRunLog] = Field(
        default_factory=dict, description="Local autoclave operating evidence, keyed by the batch version record key."
    )
    certificates: Dict[str, TreatmentCertificate] = Field(
        default_factory=dict, description="Every treatment certificate version, keyed '<certificate_id>#<version>'."
    )


DATABASE_SCHEMA = [
    ReceivedTransportManifest,
    ManifestReceipt,
    TreatmentBatch,
    AutoclaveRunLog,
    TreatmentCertificate,
    MainModel,
]


AUTHORING_POLICY = {
    "seed": [
        "/manifests",
        "/receipts",
        "/batches",
        "/autoclave_runs",
        "/certificates",
    ],
    "advance": [],
    "protected": [
        "/current_time",
        "/manifests/*/manifest_id",
        "/manifests/*/version",
        "/manifests/*/pickup_request_id",
        "/manifests/*/pickup_request_version",
        "/manifests/*/transporter_permit_id",
        "/receipts/*/manifest_id",
        "/receipts/*/manifest_version",
        "/batches/*/treatment_batch_id",
        "/batches/*/version",
        "/batches/*/facility_permit_id",
        "/certificates/*/certificate_id",
        "/certificates/*/version",
    ],
    "collections": {
        "/manifests": {"key": "record_key"},
        "/receipts": {"key": "receipt_key"},
        "/batches": {"key": "record_key"},
        "/autoclave_runs": {"key": "record_key"},
        "/certificates": {"key": "record_key"},
    },
}


def _dec(value) -> Decimal:
    return Decimal(str(value))


def _current_of(rows, id_field: str, business_id):
    best = None
    for row in rows:
        if getattr(row, id_field) != business_id:
            continue
        if best is None or row.version > best.version:
            best = row
    return best


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Check Delta domain invariants for authored state without mutating the inputs."""

    manifests = after.get("manifests") or {}
    receipts = after.get("receipts") or {}
    batches = after.get("batches") or {}
    runs = after.get("autoclave_runs") or {}
    certs = after.get("certificates") or {}

    def check_history(label, old_rows, new_rows, mutable_fields):
        for key, old in old_rows.items():
            new = new_rows.get(key)
            if new is None:
                raise ValueError(
                    "%s row '%s' is committed history and cannot be deleted; add a new version row instead." % (label, key)
                )
            for field, value in old.items():
                if field in mutable_fields:
                    continue
                if new.get(field) != value:
                    raise ValueError(
                        "%s row '%s' field '%s' is committed as %r and cannot be rewritten to %r; add a new version row instead."
                        % (label, key, field, value, new.get(field))
                    )

    check_history("transport manifest", before.get("manifests") or {}, manifests, set())
    check_history("manifest receipt", before.get("receipts") or {}, receipts, set())
    check_history("treatment batch", before.get("batches") or {}, batches, {"submitted_at"})
    check_history("autoclave run", before.get("autoclave_runs") or {}, runs, set())
    check_history("treatment certificate", before.get("certificates") or {}, certs, set())

    for label, rows, id_field in (
        ("transport manifest", manifests, "manifest_id"),
        ("treatment batch", batches, "treatment_batch_id"),
        ("treatment certificate", certs, "certificate_id"),
    ):
        groups = {}
        for key, row in rows.items():
            bid = row.get(id_field)
            if not bid:
                raise ValueError("%s row '%s' has no %s; every row must name its business ID." % (label, key, id_field))
            groups.setdefault(bid, []).append(row)
        for bid, group in groups.items():
            versions = sorted(int(r.get("version", 0)) for r in group)
            if versions != list(range(1, len(versions) + 1)):
                raise ValueError(
                    "%s %s versions must be contiguous 1..N keyed '<id>#<version>'; found %r." % (label, bid, versions)
                )
            for row in group:
                want = None if int(row.get("version", 0)) == 1 else int(row["version"]) - 1
                if row.get("predecessor_version") != want:
                    raise ValueError(
                        "%s %s version %s must have predecessor_version %r; found %r."
                        % (label, bid, row["version"], want, row.get("predecessor_version"))
                    )

    for key, receipt in receipts.items():
        if key != receipt.get("manifest_id"):
            raise ValueError("manifest receipt '%s' must be keyed by its manifest_id." % key)
        mid = receipt.get("manifest_id")
        mver = receipt.get("manifest_version")
        row = manifests.get("%s#%s" % (mid, mver))
        if row is None:
            raise ValueError(
                "manifest receipt for %s must name a stored version such as '%s#%s'; import that exact version first." % (mid, mid, mver)
            )
        if row.get("status") != "PICKED_UP":
            raise ValueError(
                "manifest receipt for %s names a manifest with status %r; only a PICKED_UP manifest may be received."
                % (mid, row.get("status"))
            )

    for key, run in runs.items():
        batch_key = "%s#%s" % (run.get("treatment_batch_id"), run.get("treatment_batch_version"))
        if batch_key not in batches:
            raise ValueError(
                "autoclave run '%s' must support a stored treatment batch version; add batch %s or drop the run log."
                % (key, batch_key)
            )

    current_batches = {}
    for bid in {b.get("treatment_batch_id") for b in batches.values()}:
        cur = None
        for row in batches.values():
            if row.get("treatment_batch_id") != bid:
                continue
            if cur is None or int(row["version"]) > int(cur["version"]):
                cur = row
        if cur is not None:
            current_batches[bid] = cur

    for bid, batch in current_batches.items():
        mid = batch.get("manifest_id")
        mver = batch.get("manifest_version")
        receipt = receipts.get(mid)
        if receipt is None or receipt.get("manifest_version") != mver:
            raise ValueError(
                "treatment batch %s version %s must name a manifest version with a Delta receipt; record the receipt for %s version %s first."
                % (bid, batch.get("version"), mid, mver)
            )
        manifest = manifests.get("%s#%s" % (mid, mver))
        if manifest is None:
            raise ValueError("treatment batch %s must name a stored manifest version; '%s#%s' is not stored." % (bid, mid, mver))
        if batch.get("waste_stream") != manifest.get("waste_stream"):
            raise ValueError(
                "treatment batch %s waste_stream %r must equal the treated manifest's %r."
                % (bid, batch.get("waste_stream"), manifest.get("waste_stream"))
            )
        if batch.get("facility_permit_id") != FACILITY_PERMIT_ID:
            raise ValueError(
                "treatment batch %s facility_permit_id must be '%s'; found %r."
                % (bid, FACILITY_PERMIT_ID, batch.get("facility_permit_id"))
            )

    totals = {}
    for bid, batch in current_batches.items():
        if batch.get("status") != "FINAL":
            continue
        key = (batch.get("manifest_id"), batch.get("manifest_version"))
        counts, weight = totals.get(key, (0, Decimal("0")))
        totals[key] = (counts + int(batch.get("container_count") or 0), weight + _dec(batch.get("net_weight_lb") or 0))

    for (mid, mver), (counts, weight) in totals.items():
        manifest = manifests.get("%s#%s" % (mid, mver))
        if manifest is None:
            raise ValueError(
                "FINAL treatment batches name manifest %s version %s, which is not stored; import that version first." % (mid, mver)
            )
        if counts > int(manifest.get("container_count") or 0):
            raise ValueError(
                "FINAL treatment batches for manifest %s version %s total %d containers, exceeding the manifest's %d."
                % (mid, mver, counts, int(manifest.get("container_count") or 0))
            )
        if weight > _dec(manifest.get("net_weight_lb") or 0):
            raise ValueError(
                "FINAL treatment batches for manifest %s version %s total %s lb, exceeding the manifest's %s lb."
                % (mid, mver, weight, manifest.get("net_weight_lb"))
            )

    for key, cert in certs.items():
        batch = current_batches.get(cert.get("treatment_batch_id"))
        if batch is None:
            raise ValueError(
                "treatment certificate '%s' must name a stored treatment batch such as '%s#1'; found %r."
                % (key, cert.get("treatment_batch_id"), cert.get("treatment_batch_id"))
            )
        if cert.get("manifest_id") != batch.get("manifest_id") or cert.get("manifest_version") != batch.get("manifest_version"):
            raise ValueError(
                "treatment certificate '%s' names manifest %s version %s but batch %s names manifest %s version %s."
                % (
                    key,
                    cert.get("manifest_id"),
                    cert.get("manifest_version"),
                    cert.get("treatment_batch_id"),
                    batch.get("manifest_id"),
                    batch.get("manifest_version"),
                )
            )
        replaces = cert.get("replaces_certificate_id")
        if replaces and replaces not in {row.get("certificate_id") for row in certs.values()}:
            raise ValueError(
                "treatment certificate '%s' replaces_certificate_id %r must name a stored certificate TC-YYYY-NNNN."
                % (key, replaces)
            )


# ---------------------------------------------------------------------------
# Refusals and runtime validation helpers
# ---------------------------------------------------------------------------


class _Refusal(Exception):
    def __init__(self, code: str, message: str, field: str = "request"):
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field

    def envelope(self) -> dict:
        return {"error": {"code": self.code, "message": self.message, "field": self.field}}


def _as_str(value, field: str) -> str:
    if not isinstance(value, str) or value == "":
        raise _Refusal("INVALID_FIELD", "%s must be a non-empty string; received %r." % (field, value), field)
    return value


def _as_optional_str(value, field: str):
    if value is None:
        return None
    return _as_str(value, field)


def _as_int(value, field: str, minimum=None, maximum=None) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise _Refusal("INVALID_FIELD", "%s must be an integer; received %r." % (field, value), field)
    if minimum is not None and value < minimum:
        raise _Refusal("INVALID_FIELD", "%s must be at least %d; received %d." % (field, minimum, value), field)
    if maximum is not None and value > maximum:
        raise _Refusal("INVALID_FIELD", "%s must be at most %d; received %d." % (field, maximum, value), field)
    return value


def _as_optional_int(value, field: str, minimum=None):
    if value is None:
        return None
    return _as_int(value, field, minimum=minimum)


def _as_bool(value, field: str) -> bool:
    if not isinstance(value, bool):
        raise _Refusal("INVALID_FIELD", "%s must be a boolean; received %r." % (field, value), field)
    return value


def _as_enum(value, field: str, allowed) -> str:
    if not isinstance(value, str) or value not in allowed:
        raise _Refusal(
            "INVALID_FIELD", "%s must be one of %s; received %r." % (field, ", ".join(allowed), value), field
        )
    return value


def _as_str_list(value, field: str) -> List[str]:
    if not isinstance(value, list):
        raise _Refusal("INVALID_FIELD", "%s must be an array of strings; received %r." % (field, value), field)
    out: List[str] = []
    for index, item in enumerate(value):
        if not isinstance(item, str) or item == "":
            raise _Refusal(
                "INVALID_FIELD", "%s[%d] must be a non-empty string; received %r." % (field, index, item), field
            )
        out.append(item)
    return out


def _as_number(value, field: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise _Refusal("INVALID_FIELD", "%s must be a number; received %r." % (field, value), field)
    number = float(value)
    if not math.isfinite(number):
        raise _Refusal("INVALID_FIELD", "%s must be a finite number; received %r." % (field, value), field)
    return number


def _as_weight(value, field: str, positive: bool = False) -> float:
    number = _as_number(value, field)
    try:
        amount = Decimal(str(number))
        quantized = amount.quantize(WEIGHT_STEP)
    except (InvalidOperation, ValueError):
        raise _Refusal("INVALID_FIELD", "%s is outside the supported decimal-pound range." % field, field)
    if amount != quantized:
        raise _Refusal(
            "INVALID_FIELD", "%s must be decimal pounds to one decimal place; received %r." % (field, value), field
        )
    if positive and amount <= 0:
        raise _Refusal("INVALID_FIELD", "%s must be greater than zero; received %r." % (field, value), field)
    if amount < 0:
        raise _Refusal("INVALID_FIELD", "%s must not be negative; received %r." % (field, value), field)
    return number


def _parse_ts(value, field: str) -> datetime:
    text = _as_str(value, field)
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        raise _Refusal(
            "INVALID_TIMESTAMP", "%s must be an ISO 8601 UTC timestamp such as 2026-07-20T14:00:00Z; received %r." % (field, value), field
        )
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise _Refusal(
            "INVALID_TIMESTAMP", "%s must carry a UTC offset such as 2026-07-20T14:00:00Z; received %r." % (field, value), field
        )
    return parsed


def _now(config: MainModel) -> datetime:
    return _parse_ts(config.current_time, "current_time")


def _not_future(moment: datetime, now: datetime, field: str) -> None:
    if moment > now:
        raise _Refusal(
            "FUTURE_EVENT",
            "%s %s is later than the current instant %s; record the event at or before current_time."
            % (field, moment.isoformat(), now.isoformat()),
            field,
        )


# ---------------------------------------------------------------------------
# Response serializers
# ---------------------------------------------------------------------------


def _manifest_wire(row: ReceivedTransportManifest) -> dict:
    return {
        "manifest_id": row.manifest_id,
        "version": row.version,
        "predecessor_version": row.predecessor_version,
        "pickup_request_id": row.pickup_request_id,
        "pickup_request_version": row.pickup_request_version,
        "transporter_permit_id": row.transporter_permit_id,
        "vehicle_id": row.vehicle_id,
        "driver_id": row.driver_id,
        "pickup_at": row.pickup_at,
        "site_code": row.site_code,
        "waste_stream": row.waste_stream,
        "container_count": row.container_count,
        "gross_weight_lb": row.gross_weight_lb,
        "tare_weight_lb": row.tare_weight_lb,
        "net_weight_lb": row.net_weight_lb,
        "seal_numbers": list(row.seal_numbers),
        "status": row.status,
        "recorded_at": row.recorded_at,
    }


def _receipt_wire(row: ManifestReceipt) -> dict:
    return {
        "manifest_id": row.manifest_id,
        "manifest_version": row.manifest_version,
        "receipt_at": row.receipt_at,
        "received_container_count": row.received_container_count,
        "seals_intact": row.seals_intact,
    }


def _manifest_view(config: MainModel, row: ReceivedTransportManifest) -> dict:
    current = _current_of(config.manifests.values(), "manifest_id", row.manifest_id)
    receipt = config.receipts.get(row.manifest_id)
    view = _manifest_wire(row)
    view["is_current"] = current is not None and current.version == row.version
    view["receipt"] = _receipt_wire(receipt) if receipt is not None and receipt.manifest_version == row.version else None
    return view


def _batch_wire(row: TreatmentBatch) -> dict:
    return {
        "treatment_batch_id": row.treatment_batch_id,
        "version": row.version,
        "predecessor_version": row.predecessor_version,
        "replaces_treatment_batch_id": row.replaces_treatment_batch_id,
        "facility_permit_id": row.facility_permit_id,
        "manifest_id": row.manifest_id,
        "manifest_version": row.manifest_version,
        "waste_stream": row.waste_stream,
        "container_count": row.container_count,
        "net_weight_lb": row.net_weight_lb,
        "treatment_method": row.treatment_method,
        "treatment_started_at": row.treatment_started_at,
        "treatment_completed_at": row.treatment_completed_at,
        "treatment_result": row.treatment_result,
        "deviation_code": row.deviation_code,
        "status": row.status,
        "submitted_at": row.submitted_at,
    }


def _run_wire(row: AutoclaveRunLog) -> dict:
    return {
        "temperature_c": row.temperature_c,
        "pressure_psi": row.pressure_psi,
        "cycle_duration_minutes": row.cycle_duration_minutes,
        "sharps_rendering_confirmed": row.sharps_rendering_confirmed,
    }


def _batch_view(config: MainModel, row: TreatmentBatch) -> dict:
    current = _current_of(config.batches.values(), "treatment_batch_id", row.treatment_batch_id)
    receipt = config.receipts.get(row.manifest_id)
    run = config.autoclave_runs.get(row.record_key)
    view = _batch_wire(row)
    view["is_current"] = current is not None and current.version == row.version
    view["manifest_receipt_at"] = receipt.receipt_at if receipt is not None else None
    view["autoclave_run"] = _run_wire(run) if run is not None else None
    return view


def _cert_wire(row: TreatmentCertificate) -> dict:
    return {
        "certificate_id": row.certificate_id,
        "version": row.version,
        "predecessor_version": row.predecessor_version,
        "replaces_certificate_id": row.replaces_certificate_id,
        "manifest_id": row.manifest_id,
        "manifest_version": row.manifest_version,
        "treatment_batch_id": row.treatment_batch_id,
        "treatment_method": row.treatment_method,
        "receipt_at": row.receipt_at,
        "treated_at": row.treated_at,
        "container_count": row.container_count,
        "net_weight_lb": row.net_weight_lb,
        "treatment_result": row.treatment_result,
        "deviation_code": row.deviation_code,
        "status": row.status,
        "issued_at": row.issued_at,
    }


def _certificate_is_stale(config: MainModel, row: TreatmentCertificate, is_current: bool) -> bool:
    if not is_current or row.status != "FINAL":
        return False
    batch = _current_of(config.batches.values(), "treatment_batch_id", row.treatment_batch_id)
    if batch is None or batch.status != "FINAL":
        return True
    receipt = config.receipts.get(batch.manifest_id)
    if receipt is None or receipt.manifest_version != batch.manifest_version:
        return True
    if row.manifest_id != batch.manifest_id or row.manifest_version != batch.manifest_version:
        return True
    if row.treatment_method != batch.treatment_method:
        return True
    if row.receipt_at != receipt.receipt_at:
        return True
    if row.treated_at != batch.treatment_completed_at:
        return True
    if row.container_count != batch.container_count:
        return True
    if _dec(row.net_weight_lb) != _dec(batch.net_weight_lb):
        return True
    if row.treatment_result != batch.treatment_result:
        return True
    if row.deviation_code != batch.deviation_code:
        return True
    return False


def _capacity_totals(config: MainModel, manifest_id: str, manifest_version: int, exclude_batch_id=None):
    counts = 0
    weight = Decimal("0")
    for row in config.batches.values():
        if row.manifest_id != manifest_id or row.manifest_version != manifest_version:
            continue
        if row.status != "FINAL":
            continue
        if exclude_batch_id is not None and row.treatment_batch_id == exclude_batch_id:
            continue
        current = _current_of(config.batches.values(), "treatment_batch_id", row.treatment_batch_id)
        if current is None or current.version != row.version:
            continue
        counts += row.container_count
        weight += _dec(row.net_weight_lb)
    return counts, weight


# ---------------------------------------------------------------------------
# Environment
# ---------------------------------------------------------------------------


class DeltaSterilizationFacility:
    """Delta Sterilization Facility autoclave treatment console (TREATMENT-DEL-311)."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # -- internal helpers ---------------------------------------------------

    def _commit(self, data: dict) -> MainModel:
        new_config = MainModel(**data)
        self.config = new_config
        return new_config

    def _require_manifest(self, manifest_id: str, manifest_version: int) -> ReceivedTransportManifest:
        row = self.config.manifests.get("%s#%d" % (manifest_id, manifest_version))
        if row is None:
            current = _current_of(self.config.manifests.values(), "manifest_id", manifest_id)
            hint = (
                "current version is %d" % current.version
                if current is not None
                else "no version of that manifest is imported; import the exact Pelican wire first"
            )
            raise _Refusal(
                "MANIFEST_NOT_FOUND",
                "transport manifest %s version %d is not stored (%s)." % (manifest_id, manifest_version, hint),
                "manifest_id",
            )
        return row

    def _require_receipt(self, manifest_id: str, manifest_version: int) -> ManifestReceipt:
        receipt = self.config.receipts.get(manifest_id)
        if receipt is None or receipt.manifest_version != manifest_version:
            raise _Refusal(
                "RECEIPT_REQUIRED",
                "manifest %s version %d has no Delta receipt; record the receipt for that exact version first."
                % (manifest_id, manifest_version),
                "manifest_id",
            )
        return receipt

    def _validate_batch_values(
        self,
        manifest: ReceivedTransportManifest,
        container_count,
        net_weight_lb,
        treatment_result,
        deviation_code,
        temperature_c,
        pressure_psi,
        sharps_rendering_confirmed,
        started: datetime,
        completed: datetime,
        exclude_batch_id=None,
    ):
        count = _as_int(container_count, "container_count", minimum=1)
        weight = _as_weight(net_weight_lb, "net_weight_lb", positive=True)
        result = _as_enum(treatment_result, "treatment_result", TREATMENT_RESULTS)
        deviation = None if deviation_code is None else _as_enum(deviation_code, "deviation_code", DEVIATION_CODES)
        temperature = _as_number(temperature_c, "autoclave_temperature_c")
        pressure = _as_number(pressure_psi, "autoclave_pressure_psi")
        sharps_ok = _as_bool(sharps_rendering_confirmed, "sharps_rendering_confirmed")

        duration = completed - started
        if duration < timedelta(0):
            raise _Refusal(
                "INVALID_TIMESTAMP",
                "treatment_completed_at %s must be at or after treatment_started_at %s." % (completed.isoformat(), started.isoformat()),
                "treatment_completed_at",
            )

        if result == "PASS":
            if _dec(temperature) < MIN_AUTOCLAVE_TEMPERATURE_C:
                raise _Refusal(
                    "AUTOCLAVE_PROFILE_INSUFFICIENT",
                    "an AUTOCLAVE PASS requires autoclave_temperature_c of at least 120.0; received %.1f." % temperature,
                    "autoclave_temperature_c",
                )
            if _dec(pressure) < MIN_AUTOCLAVE_PRESSURE_PSI:
                raise _Refusal(
                    "AUTOCLAVE_PROFILE_INSUFFICIENT",
                    "an AUTOCLAVE PASS requires autoclave_pressure_psi of at least 15.0; received %.1f." % pressure,
                    "autoclave_pressure_psi",
                )
            if duration < MIN_AUTOCLAVE_CYCLE:
                raise _Refusal(
                    "AUTOCLAVE_PROFILE_INSUFFICIENT",
                    "an AUTOCLAVE PASS requires a cycle of at least 30 minutes from treatment_started_at to treatment_completed_at; received %d minutes."
                    % int(duration.total_seconds() // 60),
                    "treatment_completed_at",
                )
            if manifest.waste_stream == "SHARPS" and not sharps_ok:
                raise _Refusal(
                    "AUTOCLAVE_PROFILE_INSUFFICIENT",
                    "a SHARPS AUTOCLAVE PASS requires sharps_rendering_confirmed true; confirm the rendering or encapsulation step.",
                    "sharps_rendering_confirmed",
                )

        used_counts, used_weight = _capacity_totals(
            self.config, manifest.manifest_id, manifest.version, exclude_batch_id=exclude_batch_id
        )
        if used_counts + count > manifest.container_count:
            raise _Refusal(
                "MANIFEST_CAPACITY_EXCEEDED",
                "FINAL batches for manifest %s version %d already account for %d of %d containers; %d more cannot be treated."
                % (manifest.manifest_id, manifest.version, used_counts, manifest.container_count, count),
                "container_count",
            )
        if used_weight + _dec(weight) > _dec(manifest.net_weight_lb):
            raise _Refusal(
                "MANIFEST_CAPACITY_EXCEEDED",
                "FINAL batches for manifest %s version %d already account for %s of %s lb; %s more lb cannot be treated."
                % (manifest.manifest_id, manifest.version, used_weight, manifest.net_weight_lb, weight),
                "net_weight_lb",
            )

        return {
            "container_count": count,
            "net_weight_lb": weight,
            "treatment_result": result,
            "deviation_code": deviation,
            "temperature_c": temperature,
            "pressure_psi": pressure,
            "sharps_rendering_confirmed": sharps_ok,
            "cycle_duration_minutes": int(duration.total_seconds() // 60),
        }

    # -- inbound handoff ----------------------------------------------------

    @tool
    def import_transport_manifest(
        self,
        manifest_id: str,
        version: int,
        predecessor_version: Optional[int],
        pickup_request_id: str,
        pickup_request_version: int,
        transporter_permit_id: str,
        vehicle_id: str,
        driver_id: str,
        pickup_at: str,
        site_code: Literal["SITE-CBM-NT", "SITE-CBM-ER"],
        waste_stream: Literal["SHARPS", "RED_BAG", "PHARMACEUTICAL"],
        container_count: int,
        gross_weight_lb: float,
        tare_weight_lb: float,
        net_weight_lb: float,
        seal_numbers: List[str],
        status: Literal["PICKED_UP", "VOID"],
        recorded_at: str,
    ) -> dict:
        """Import one version of Pelican Biohazard Transport's custody manifest into Delta's read-only copy.

        Every wire value is stored verbatim and the highest version per manifest_id becomes current.
        Refuses an exact duplicate import, a same-version conflict, skipped or stale versions, changes to
        immutable request/site/stream/container fields, future timestamps, and any version arriving after
        a receipt has frozen the manifest.

        Args:
            manifest_id: Pelican business ID TM-YYYY-NNNN.
            version: Manifest version, starting at 1.
            predecessor_version: Immediately prior version of the same manifest_id; null only on version 1.
            pickup_request_id: Upstream hospital pickup request ID PR-YYYY-NNNN named by Pelican.
            pickup_request_version: Version of that upstream pickup request.
            transporter_permit_id: Transporter permit ID such as TRANSPORTER-PEL-208.
            vehicle_id: Transporter vehicle ID.
            driver_id: Transporter driver ID.
            pickup_at: ISO 8601 UTC custody-transfer timestamp.
            site_code: SITE-CBM-NT or SITE-CBM-ER.
            waste_stream: SHARPS, RED_BAG or PHARMACEUTICAL.
            container_count: Integer container count at or above zero.
            gross_weight_lb: Gross weight in decimal pounds to one decimal place.
            tare_weight_lb: Tare weight in decimal pounds to one decimal place.
            net_weight_lb: Net weight in decimal pounds to one decimal place, preserved verbatim.
            seal_numbers: Array of seal-number strings, empty when none.
            status: PICKED_UP or VOID.
            recorded_at: ISO 8601 UTC Pelican recording timestamp.

        Returns:
            The stored manifest wire fields plus is_current and receipt (null until record_manifest_receipt).
        """
        try:
            mid = _as_str(manifest_id, "manifest_id")
            ver = _as_int(version, "version", minimum=1)
            pred = _as_optional_int(predecessor_version, "predecessor_version", minimum=1)
            prid = _as_str(pickup_request_id, "pickup_request_id")
            prver = _as_int(pickup_request_version, "pickup_request_version", minimum=1)
            permit = _as_str(transporter_permit_id, "transporter_permit_id")
            vehicle = _as_str(vehicle_id, "vehicle_id")
            driver = _as_str(driver_id, "driver_id")
            pickup_moment = _parse_ts(pickup_at, "pickup_at")
            site = _as_enum(site_code, "site_code", SITE_CODES)
            stream = _as_enum(waste_stream, "waste_stream", WASTE_STREAMS)
            count = _as_int(container_count, "container_count", minimum=0)
            gross = _as_weight(gross_weight_lb, "gross_weight_lb")
            tare = _as_weight(tare_weight_lb, "tare_weight_lb")
            net = _as_weight(net_weight_lb, "net_weight_lb")
            seals = _as_str_list(seal_numbers, "seal_numbers")
            state = _as_enum(status, "status", MANIFEST_STATUSES)
            recorded_moment = _parse_ts(recorded_at, "recorded_at")

            now = _now(self.config)
            _not_future(pickup_moment, now, "pickup_at")
            _not_future(recorded_moment, now, "recorded_at")
            if pickup_moment > recorded_moment:
                raise _Refusal(
                    "INVALID_TIMESTAMP",
                    "pickup_at %s must not be after recorded_at %s." % (pickup_at, recorded_at),
                    "pickup_at",
                )

            key = "%s#%d" % (mid, ver)
            candidate = ReceivedTransportManifest(
                record_key=key,
                manifest_id=mid,
                version=ver,
                predecessor_version=pred,
                pickup_request_id=prid,
                pickup_request_version=prver,
                transporter_permit_id=permit,
                vehicle_id=vehicle,
                driver_id=driver,
                pickup_at=pickup_at,
                site_code=site,
                waste_stream=stream,
                container_count=count,
                gross_weight_lb=gross,
                tare_weight_lb=tare,
                net_weight_lb=net,
                seal_numbers=seals,
                status=state,
                recorded_at=recorded_at,
            )

            existing = self.config.manifests.get(key)
            if existing is not None:
                if _manifest_wire(existing) == _manifest_wire(candidate):
                    raise _Refusal(
                        "DUPLICATE_IMPORT",
                        "Transport manifest %s version %d has already been imported with identical values." % (mid, ver),
                        "manifest_id",
                    )
                raise _Refusal(
                    "VERSION_CONFLICT",
                    "Transport manifest %s version %d is already stored with different values; a stored version is never edited in place. Ask Pelican for a new version."
                    % (mid, ver),
                    "version",
                )

            receipt = self.config.receipts.get(mid)
            if receipt is not None:
                raise _Refusal(
                    "MANIFEST_FROZEN",
                    "Manifest %s version %d was received at %s; no later or additional version of a received manifest is accepted."
                    % (mid, receipt.manifest_version, receipt.receipt_at),
                    "manifest_id",
                )

            same_id = [row for row in self.config.manifests.values() if row.manifest_id == mid]
            if ver == 1:
                if pred is not None:
                    raise _Refusal(
                        "INVALID_VERSION",
                        "manifest %s version 1 requires predecessor_version null; received %d." % (mid, pred),
                        "predecessor_version",
                    )
                if same_id:
                    highest = max(row.version for row in same_id)
                    raise _Refusal(
                        "STALE_VERSION",
                        "manifest %s already has version %d stored; version 1 is no longer current. Import version %d instead."
                        % (mid, highest, highest + 1),
                        "version",
                    )
            else:
                if pred != ver - 1:
                    raise _Refusal(
                        "INVALID_VERSION",
                        "manifest %s version %d requires predecessor_version %d; received %r."
                        % (mid, ver, ver - 1, pred),
                        "predecessor_version",
                    )
                prior = self.config.manifests.get("%s#%d" % (mid, pred))
                if prior is None:
                    raise _Refusal(
                        "PREDECESSOR_MISSING",
                        "manifest %s version %d names predecessor %d, which is not stored; import version %d first."
                        % (mid, ver, pred, pred),
                        "predecessor_version",
                    )
                if any(row.version >= ver for row in same_id):
                    highest = max(row.version for row in same_id)
                    raise _Refusal(
                        "STALE_VERSION",
                        "manifest %s already has version %d stored, so version %d is stale. Import version %d instead."
                        % (mid, highest, ver, highest + 1),
                        "version",
                    )
                immutable = (
                    ("pickup_request_id", prior.pickup_request_id, prid),
                    ("pickup_request_version", prior.pickup_request_version, prver),
                    ("transporter_permit_id", prior.transporter_permit_id, permit),
                    ("site_code", prior.site_code, site),
                    ("waste_stream", prior.waste_stream, stream),
                    ("container_count", prior.container_count, count),
                )
                for field, old, new in immutable:
                    if old != new:
                        raise _Refusal(
                            "IMMUTABLE_FIELD",
                            "manifest %s field %s cannot change by version; predecessor version %d has %r and version %d would have %r."
                            % (mid, field, pred, old, ver, new),
                            field,
                        )
                if prior.status == "VOID" and state != "VOID":
                    raise _Refusal(
                        "INVALID_STATUS",
                        "manifest %s version %d is VOID, a terminal status; version %d cannot return to %r."
                        % (mid, pred, ver, state),
                        "status",
                    )

            data = self.config.model_dump()
            data["manifests"][key] = candidate.model_dump()
            new_config = self._commit(data)
            return _manifest_view(new_config, new_config.manifests[key])
        except _Refusal as refusal:
            return refusal.envelope()

    @tool
    def list_transport_manifests(
        self,
        manifest_id: Optional[str] = None,
        version: Optional[int] = None,
        current_only: bool = False,
    ) -> dict:
        """Read every received transport-manifest version with its complete wire values, currentness and receipt.

        Args:
            manifest_id: Optional Pelican manifest ID TM-YYYY-NNNN filter.
            version: Optional exact manifest version filter.
            current_only: When true, return only the highest version per manifest_id; defaults to false.

        Returns:
            A manifests list sorted by manifest_id then version, each item carrying every wire field plus
            is_current and receipt (null or the nested Delta receipt).
        """
        try:
            mid = _as_optional_str(manifest_id, "manifest_id")
            ver = _as_optional_int(version, "version", minimum=1)
            only_current = _as_bool(current_only, "current_only")
            rows = sorted(self.config.manifests.values(), key=lambda r: (r.manifest_id, r.version))
            if mid is not None:
                rows = [r for r in rows if r.manifest_id == mid]
            if ver is not None:
                rows = [r for r in rows if r.version == ver]
            if only_current:
                rows = [
                    r
                    for r in rows
                    if _current_of(self.config.manifests.values(), "manifest_id", r.manifest_id).version == r.version
                ]
            return {"manifests": [_manifest_view(self.config, r) for r in rows]}
        except _Refusal as refusal:
            return refusal.envelope()

    @tool
    def record_manifest_receipt(
        self,
        manifest_id: str,
        manifest_version: int,
        receipt_at: str,
        received_container_count: int,
        seals_intact: bool,
    ) -> dict:
        """Record Delta's signed acceptance of the physical shipment against the exact current manifest version.

        One immutable receipt per manifest version; it freezes that version so no later version of the
        manifest is accepted. Refuses an unknown or non-current version, a VOID manifest, a second
        receipt, a receipt_at before pickup_at, and a receipt_at later than current_time.

        Args:
            manifest_id: Imported Pelican manifest ID TM-YYYY-NNNN.
            manifest_version: Exact current manifest version being accepted.
            receipt_at: ISO 8601 UTC signed acceptance time, at or after pickup_at and no later than current_time.
            received_container_count: Physically counted containers at receipt, at or above zero.
            seals_intact: Local seal-check result; it does not modify the manifest wire.

        Returns:
            The manifest readback object with receipt populated, including receipt_at, received_container_count
            and seals_intact for later batch and certificate calls.
        """
        try:
            mid = _as_str(manifest_id, "manifest_id")
            mver = _as_int(manifest_version, "manifest_version", minimum=1)
            receipt_moment = _parse_ts(receipt_at, "receipt_at")
            count = _as_int(received_container_count, "received_container_count", minimum=0)
            seals = _as_bool(seals_intact, "seals_intact")

            manifest = self._require_manifest(mid, mver)
            existing = self.config.receipts.get(mid)
            if existing is not None:
                raise _Refusal(
                    "ALREADY_RECEIVED",
                    "manifest %s version %d was already received at %s; one receipt per manifest version is allowed."
                    % (mid, existing.manifest_version, existing.receipt_at),
                    "manifest_version",
                )
            if manifest.status == "VOID":
                raise _Refusal(
                    "MANIFEST_VOID",
                    "manifest %s version %d has status VOID and cannot be received or treated." % (mid, mver),
                    "manifest_version",
                )
            current = _current_of(self.config.manifests.values(), "manifest_id", mid)
            if current is None or current.version != mver:
                raise _Refusal(
                    "NOT_CURRENT_VERSION",
                    "manifest %s version %d is not current; receive the current version %d."
                    % (mid, mver, current.version if current is not None else mver),
                    "manifest_version",
                )
            pickup_moment = _parse_ts(manifest.pickup_at, "pickup_at")
            if receipt_moment < pickup_moment:
                raise _Refusal(
                    "INVALID_TIMESTAMP",
                    "receipt_at %s must be at or after the manifest pickup_at %s." % (receipt_at, manifest.pickup_at),
                    "receipt_at",
                )
            _not_future(receipt_moment, _now(self.config), "receipt_at")

            receipt = ManifestReceipt(
                receipt_key=mid,
                manifest_id=mid,
                manifest_version=mver,
                receipt_at=receipt_at,
                received_container_count=count,
                seals_intact=seals,
            )
            data = self.config.model_dump()
            data["receipts"][mid] = receipt.model_dump()
            new_config = self._commit(data)
            return _manifest_view(new_config, new_config.manifests["%s#%d" % (mid, mver)])
        except _Refusal as refusal:
            return refusal.envelope()

    # -- treatment batches --------------------------------------------------

    @tool
    def record_treatment_batch(
        self,
        treatment_batch_id: str,
        manifest_id: str,
        manifest_version: int,
        container_count: int,
        net_weight_lb: float,
        treatment_method: Literal["AUTOCLAVE", "INCINERATION"],
        treatment_started_at: str,
        treatment_completed_at: str,
        treatment_result: Literal["PASS", "FAIL"],
        deviation_code: Optional[Literal["TEMP_EXCURSION", "CYCLE_ABORT", "CONTAINER_DAMAGE"]],
        autoclave_temperature_c: float,
        autoclave_pressure_psi: float,
        sharps_rendering_confirmed: bool,
        replaces_treatment_batch_id: Optional[str],
    ) -> dict:
        """Create a version 1 FINAL treatment batch and its local autoclave run for a received manifest version.

        Requires a Delta receipt for the exact manifest version and a new batch ID. AUTOCLAVE PASS needs at
        least 120.0 C, 15.0 psi and a 30 minute cycle, plus rendering confirmation for SHARPS; FAIL is stored
        as a recorded outcome. Refuses INCINERATION for TREATMENT-DEL-311, future or out-of-order event times,
        and containers or weight beyond what the manifest still has untreated.

        Args:
            treatment_batch_id: New Delta business ID TB-YYYY-NNNN.
            manifest_id: Imported Pelican manifest ID being treated.
            manifest_version: Exact received manifest version being treated.
            container_count: Treated container count, greater than zero.
            net_weight_lb: Treated net weight in decimal pounds to one decimal place, greater than zero.
            treatment_method: AUTOCLAVE only; INCINERATION is a shared wire enum this facility cannot perform.
            treatment_started_at: ISO 8601 UTC treatment start, at or after the manifest receipt.
            treatment_completed_at: ISO 8601 UTC treatment completion, at or after the start and no later than current_time.
            treatment_result: PASS or FAIL.
            deviation_code: Null for no deviation, or TEMP_EXCURSION, CYCLE_ABORT, CONTAINER_DAMAGE.
            autoclave_temperature_c: Measured autoclave temperature in Celsius.
            autoclave_pressure_psi: Measured autoclave pressure in psi.
            sharps_rendering_confirmed: True only when the SHARPS rendering or encapsulation step ran.
            replaces_treatment_batch_id: Null, or a retired TB-YYYY-NNNN this new batch ID replaces.

        Returns:
            The batch readback, including version, status, submitted_at, manifest_receipt_at and the nested
            autoclave_run; the same object list_treatment_batches returns.
        """
        try:
            tbid = _as_str(treatment_batch_id, "treatment_batch_id")
            mid = _as_str(manifest_id, "manifest_id")
            mver = _as_int(manifest_version, "manifest_version", minimum=1)
            method = _as_enum(treatment_method, "treatment_method", TREATMENT_METHODS)
            started = _parse_ts(treatment_started_at, "treatment_started_at")
            completed = _parse_ts(treatment_completed_at, "treatment_completed_at")
            replaces = _as_optional_str(replaces_treatment_batch_id, "replaces_treatment_batch_id")

            if method != "AUTOCLAVE":
                raise _Refusal(
                    "UNSUPPORTED_TREATMENT_METHOD",
                    "TREATMENT-DEL-311 is an autoclave facility; treatment_method INCINERATION cannot be recorded here. Use AUTOCLAVE.",
                    "treatment_method",
                )
            if _current_of(self.config.batches.values(), "treatment_batch_id", tbid) is not None:
                raise _Refusal(
                    "BATCH_EXISTS",
                    "treatment batch %s already exists; use correct_treatment_batch for a new version or a new TB-YYYY-NNNN." % tbid,
                    "treatment_batch_id",
                )

            manifest = self._require_manifest(mid, mver)
            if manifest.status == "VOID":
                raise _Refusal(
                    "MANIFEST_VOID",
                    "manifest %s version %d has status VOID and cannot be treated." % (mid, mver),
                    "manifest_version",
                )
            receipt = self._require_receipt(mid, mver)
            receipt_moment = _parse_ts(receipt.receipt_at, "receipt_at")
            now = _now(self.config)
            if started < receipt_moment:
                raise _Refusal(
                    "INVALID_TIMESTAMP",
                    "treatment_started_at %s must be at or after the manifest receipt_at %s."
                    % (treatment_started_at, receipt.receipt_at),
                    "treatment_started_at",
                )
            _not_future(started, now, "treatment_started_at")
            _not_future(completed, now, "treatment_completed_at")

            if replaces is not None:
                target = _current_of(self.config.batches.values(), "treatment_batch_id", replaces)
                if target is None:
                    raise _Refusal(
                        "BATCH_NOT_FOUND",
                        "replaces_treatment_batch_id %s is not a stored batch; provide a retired TB-YYYY-NNNN or null." % replaces,
                        "replaces_treatment_batch_id",
                    )
                if target.status != "RETIRED":
                    raise _Refusal(
                        "REPLACEMENT_NOT_RETIRED",
                        "treatment batch %s current version %d has status %s; retire it before creating a replacement."
                        % (replaces, target.version, target.status),
                        "replaces_treatment_batch_id",
                    )
                for row in self.config.batches.values():
                    if row.replaces_treatment_batch_id == replaces:
                        raise _Refusal(
                            "ALREADY_REPLACED",
                            "retired treatment batch %s is already replaced by %s; a retired batch is replaced once."
                            % (replaces, row.treatment_batch_id),
                            "replaces_treatment_batch_id",
                        )

            checked = self._validate_batch_values(
                manifest,
                container_count,
                net_weight_lb,
                treatment_result,
                deviation_code,
                autoclave_temperature_c,
                autoclave_pressure_psi,
                sharps_rendering_confirmed,
                started,
                completed,
            )

            key = "%s#1" % tbid
            batch = TreatmentBatch(
                record_key=key,
                treatment_batch_id=tbid,
                version=1,
                predecessor_version=None,
                replaces_treatment_batch_id=replaces,
                facility_permit_id=FACILITY_PERMIT_ID,
                manifest_id=mid,
                manifest_version=mver,
                waste_stream=manifest.waste_stream,
                container_count=checked["container_count"],
                net_weight_lb=checked["net_weight_lb"],
                treatment_method="AUTOCLAVE",
                treatment_started_at=treatment_started_at,
                treatment_completed_at=treatment_completed_at,
                treatment_result=checked["treatment_result"],
                deviation_code=checked["deviation_code"],
                status="FINAL",
                submitted_at=None,
            )
            run = AutoclaveRunLog(
                record_key=key,
                treatment_batch_id=tbid,
                treatment_batch_version=1,
                temperature_c=checked["temperature_c"],
                pressure_psi=checked["pressure_psi"],
                cycle_duration_minutes=checked["cycle_duration_minutes"],
                sharps_rendering_confirmed=checked["sharps_rendering_confirmed"],
            )
            data = self.config.model_dump()
            data["batches"][key] = batch.model_dump()
            data["autoclave_runs"][key] = run.model_dump()
            new_config = self._commit(data)
            return _batch_view(new_config, new_config.batches[key])
        except _Refusal as refusal:
            return refusal.envelope()

    @tool
    def correct_treatment_batch(
        self,
        treatment_batch_id: str,
        container_count: int,
        net_weight_lb: float,
        treatment_result: Literal["PASS", "FAIL"],
        deviation_code: Optional[Literal["TEMP_EXCURSION", "CYCLE_ABORT", "CONTAINER_DAMAGE"]],
        autoclave_temperature_c: float,
        autoclave_pressure_psi: float,
        sharps_rendering_confirmed: bool,
    ) -> dict:
        """Create the next FINAL version of the same treatment batch with corrected quantities, result or run log.

        Preserves the manifest, waste stream, method and both treatment event times; the previous version stays
        readable and any earlier export is superseded by a new export. A wrong manifest, waste stream or
        treatment event is not corrected here: retire the batch and create a new TB ID with
        replaces_treatment_batch_id.

        Args:
            treatment_batch_id: Existing TB-YYYY-NNNN whose current version is FINAL.
            container_count: Corrected treated container count, greater than zero.
            net_weight_lb: Corrected net weight in decimal pounds to one decimal place, greater than zero.
            treatment_result: Corrected PASS or FAIL.
            deviation_code: Corrected null, or TEMP_EXCURSION, CYCLE_ABORT, CONTAINER_DAMAGE.
            autoclave_temperature_c: Corrected measured autoclave temperature in Celsius.
            autoclave_pressure_psi: Corrected measured autoclave pressure in psi.
            sharps_rendering_confirmed: Corrected SHARPS rendering or encapsulation confirmation.

        Returns:
            The new current batch readback with version incremented, predecessor_version set, submitted_at null
            and the replacement autoclave_run.
        """
        try:
            tbid = _as_str(treatment_batch_id, "treatment_batch_id")
            current = _current_of(self.config.batches.values(), "treatment_batch_id", tbid)
            if current is None:
                raise _Refusal(
                    "BATCH_NOT_FOUND",
                    "treatment batch %s is not stored; record it with record_treatment_batch first." % tbid,
                    "treatment_batch_id",
                )
            if current.status != "FINAL":
                raise _Refusal(
                    "BATCH_RETIRED",
                    "treatment batch %s current version %d has status RETIRED; a retired batch cannot be corrected. Create a new TB-YYYY-NNNN with replaces_treatment_batch_id %s."
                    % (tbid, current.version, tbid),
                    "treatment_batch_id",
                )
            manifest = self._require_manifest(current.manifest_id, current.manifest_version)
            self._require_receipt(current.manifest_id, current.manifest_version)
            started = _parse_ts(current.treatment_started_at, "treatment_started_at")
            completed = _parse_ts(current.treatment_completed_at, "treatment_completed_at")

            checked = self._validate_batch_values(
                manifest,
                container_count,
                net_weight_lb,
                treatment_result,
                deviation_code,
                autoclave_temperature_c,
                autoclave_pressure_psi,
                sharps_rendering_confirmed,
                started,
                completed,
                exclude_batch_id=tbid,
            )

            version = current.version + 1
            key = "%s#%d" % (tbid, version)
            batch = TreatmentBatch(
                record_key=key,
                treatment_batch_id=tbid,
                version=version,
                predecessor_version=current.version,
                replaces_treatment_batch_id=current.replaces_treatment_batch_id,
                facility_permit_id=FACILITY_PERMIT_ID,
                manifest_id=current.manifest_id,
                manifest_version=current.manifest_version,
                waste_stream=current.waste_stream,
                container_count=checked["container_count"],
                net_weight_lb=checked["net_weight_lb"],
                treatment_method=current.treatment_method,
                treatment_started_at=current.treatment_started_at,
                treatment_completed_at=current.treatment_completed_at,
                treatment_result=checked["treatment_result"],
                deviation_code=checked["deviation_code"],
                status="FINAL",
                submitted_at=None,
            )
            run = AutoclaveRunLog(
                record_key=key,
                treatment_batch_id=tbid,
                treatment_batch_version=version,
                temperature_c=checked["temperature_c"],
                pressure_psi=checked["pressure_psi"],
                cycle_duration_minutes=checked["cycle_duration_minutes"],
                sharps_rendering_confirmed=checked["sharps_rendering_confirmed"],
            )
            data = self.config.model_dump()
            data["batches"][key] = batch.model_dump()
            data["autoclave_runs"][key] = run.model_dump()
            new_config = self._commit(data)
            return _batch_view(new_config, new_config.batches[key])
        except _Refusal as refusal:
            return refusal.envelope()

    @tool
    def retire_treatment_batch(self, treatment_batch_id: str) -> dict:
        """Retire the current FINAL version of a treatment batch so it releases its manifest capacity.

        The batch keeps its values and run log in the next RETIRED version; earlier versions stay readable.
        Refuses an already retired batch, and refuses while a current FINAL certificate still names it, because
        the hospital-facing evidence must be retired or replaced first.

        Args:
            treatment_batch_id: Existing TB-YYYY-NNNN whose current version is FINAL.

        Returns:
            The new current batch readback with status RETIRED, version incremented, predecessor_version set and
            submitted_at null until the retirement is exported.
        """
        try:
            tbid = _as_str(treatment_batch_id, "treatment_batch_id")
            current = _current_of(self.config.batches.values(), "treatment_batch_id", tbid)
            if current is None:
                raise _Refusal(
                    "BATCH_NOT_FOUND",
                    "treatment batch %s is not stored; record it with record_treatment_batch first." % tbid,
                    "treatment_batch_id",
                )
            if current.status != "FINAL":
                raise _Refusal(
                    "ALREADY_RETIRED",
                    "treatment batch %s current version %d already has status RETIRED; nothing to retire."
                    % (tbid, current.version),
                    "treatment_batch_id",
                )
            for cert in self.config.certificates.values():
                cert_current = _current_of(self.config.certificates.values(), "certificate_id", cert.certificate_id)
                if cert_current is None or cert_current.version != cert.version:
                    continue
                if cert_current.status == "FINAL" and cert_current.treatment_batch_id == tbid:
                    raise _Refusal(
                        "CERTIFICATE_ACTIVE",
                        "certificate %s version %d is FINAL for treatment batch %s; retire or replace that certificate before retiring the batch."
                        % (cert.certificate_id, cert.version, tbid),
                        "treatment_batch_id",
                    )

            version = current.version + 1
            key = "%s#%d" % (tbid, version)
            batch = current.model_copy(
                update={
                    "record_key": key,
                    "version": version,
                    "predecessor_version": current.version,
                    "status": "RETIRED",
                    "submitted_at": None,
                }
            )
            data = self.config.model_dump()
            data["batches"][key] = batch.model_dump()
            existing_run = self.config.autoclave_runs.get(current.record_key)
            if existing_run is not None:
                run = existing_run.model_copy(update={"record_key": key, "treatment_batch_version": version})
                data["autoclave_runs"][key] = run.model_dump()
            new_config = self._commit(data)
            return _batch_view(new_config, new_config.batches[key])
        except _Refusal as refusal:
            return refusal.envelope()

    # -- outbound handoff to the state --------------------------------------

    @tool
    def export_treatment_batch_report(self, treatment_batch_id: str, version: int, submitted_at: str) -> dict:
        """Emit the versioned treatment_batch_report wire to Bayou Environmental Quality for the current batch version.

        The body is exactly the fixed batch-report payload. Refuses a non-current version, a duplicate export, a
        missing manifest receipt, a submitted_at before treatment_completed_at or before the latest already-exported
        version of the same batch, and a submitted_at later than current_time. Versions never exported are simply
        skipped when ordering, so a locally corrected batch (or its RETIRED notice) remains reportable.

        Args:
            treatment_batch_id: Batch TB-YYYY-NNNN whose current version is being exported.
            version: Current batch version to export; it must not have been exported already.
            submitted_at: ISO 8601 UTC export time, at or after treatment_completed_at and no later than current_time.

        Returns:
            The exact batch-report wire with treatment_batch_id, version, predecessor_version, status,
            treatment_result, deviation_code and the recorded submitted_at.
        """
        try:
            tbid = _as_str(treatment_batch_id, "treatment_batch_id")
            ver = _as_int(version, "version", minimum=1)
            submitted_moment = _parse_ts(submitted_at, "submitted_at")

            current = _current_of(self.config.batches.values(), "treatment_batch_id", tbid)
            if current is None:
                raise _Refusal(
                    "BATCH_NOT_FOUND",
                    "treatment batch %s is not stored; record it with record_treatment_batch first." % tbid,
                    "treatment_batch_id",
                )
            if current.version != ver:
                raise _Refusal(
                    "NOT_CURRENT_VERSION",
                    "treatment batch %s current version is %d; version %d cannot be reported. Export version %d."
                    % (tbid, current.version, ver, current.version),
                    "version",
                )
            if current.submitted_at is not None:
                raise _Refusal(
                    "DUPLICATE_EXPORT",
                    "treatment batch %s version %d was already exported at %s; correct the batch and export the new version instead."
                    % (tbid, ver, current.submitted_at),
                    "version",
                )
            self._require_receipt(current.manifest_id, current.manifest_version)
            completed = _parse_ts(current.treatment_completed_at, "treatment_completed_at")
            if submitted_moment < completed:
                raise _Refusal(
                    "INVALID_TIMESTAMP",
                    "submitted_at %s must be at or after treatment_completed_at %s."
                    % (submitted_at, current.treatment_completed_at),
                    "submitted_at",
                )
            exported = [
                row
                for row in self.config.batches.values()
                if row.treatment_batch_id == tbid and row.submitted_at is not None
            ]
            if exported:
                latest = max(exported, key=lambda row: row.version)
                if submitted_moment < _parse_ts(latest.submitted_at, "submitted_at"):
                    raise _Refusal(
                        "OUT_OF_ORDER",
                        "submitted_at %s must be at or after version %d submitted_at %s for treatment batch %s."
                        % (submitted_at, latest.version, latest.submitted_at, tbid),
                        "submitted_at",
                    )
            _not_future(submitted_moment, _now(self.config), "submitted_at")

            key = current.record_key
            updated = current.model_copy(update={"submitted_at": submitted_at})
            data = self.config.model_dump()
            data["batches"][key] = updated.model_dump()
            new_config = self._commit(data)
            return _batch_wire(new_config.batches[key])
        except _Refusal as refusal:
            return refusal.envelope()

    @tool
    def export_treatment_certificate(
        self,
        certificate_id: str,
        version: int,
        predecessor_version: Optional[int],
        replaces_certificate_id: Optional[str],
        treatment_batch_id: str,
        status: Literal["FINAL", "RETIRED"],
        issued_at: str,
    ) -> dict:
        """Create and emit the versioned treatment_certificate wire to Cypress Bend Medical Center.

        A FINAL version 1 issues new evidence from the receipt and current FINAL batch; a FINAL version above 1
        corrects the same certificate while preserving its manifest and event times; a replaces_certificate_id
        issues a new certificate ID after the named certificate was retired; status RETIRED retires the current
        FINAL certificate. Refuses a retired or wrong batch, a non-retired replacement target, a duplicate
        version, an out-of-order issued_at, and any issued_at later than current_time.

        Args:
            certificate_id: Delta business ID TC-YYYY-NNNN; new for issuance or replacement, existing for correction or retirement.
            version: 1 for new issuance or replacement; current plus 1 for a correction or retirement.
            predecessor_version: Null for version 1; the current version for a correction or retirement.
            replaces_certificate_id: Null except a replacement version 1, which names the retired TC-YYYY-NNNN.
            treatment_batch_id: Current FINAL batch for issuance or correction; must equal the certificate's batch for retirement.
            status: FINAL for issuance, correction or replacement; RETIRED for retirement.
            issued_at: ISO 8601 UTC issue time, at or after treated_at and any prior certificate issued_at, and no later than current_time.

        Returns:
            The exact certificate wire with certificate_id, version, manifest and batch references, receipt_at,
            treated_at, treatment_result, deviation_code, status and issued_at.
        """
        try:
            cid = _as_str(certificate_id, "certificate_id")
            ver = _as_int(version, "version", minimum=1)
            pred = _as_optional_int(predecessor_version, "predecessor_version", minimum=1)
            replaces = _as_optional_str(replaces_certificate_id, "replaces_certificate_id")
            tbid = _as_str(treatment_batch_id, "treatment_batch_id")
            state = _as_enum(status, "status", RECORD_STATUSES)
            issued_moment = _parse_ts(issued_at, "issued_at")
            now = _now(self.config)
            _not_future(issued_moment, now, "issued_at")

            current_cert = _current_of(self.config.certificates.values(), "certificate_id", cid)
            existing_versions = [
                row for row in self.config.certificates.values() if row.certificate_id == cid
            ]

            if state == "RETIRED":
                if current_cert is None:
                    raise _Refusal(
                        "CERTIFICATE_NOT_FOUND",
                        "treatment certificate %s is not stored; only an issued certificate can be retired." % cid,
                        "certificate_id",
                    )
                if current_cert.status == "RETIRED":
                    raise _Refusal(
                        "ALREADY_RETIRED",
                        "treatment certificate %s current version %d already has status RETIRED." % (cid, current_cert.version),
                        "certificate_id",
                    )
                if ver != current_cert.version + 1:
                    raise _Refusal(
                        "INVALID_VERSION",
                        "retiring certificate %s requires version %d; received %d."
                        % (cid, current_cert.version + 1, ver),
                        "version",
                    )
                if pred != current_cert.version:
                    raise _Refusal(
                        "INVALID_VERSION",
                        "retiring certificate %s requires predecessor_version %d; received %r."
                        % (cid, current_cert.version, pred),
                        "predecessor_version",
                    )
                if replaces is not None:
                    raise _Refusal(
                        "INVALID_REPLACEMENT",
                        "a retirement version must have replaces_certificate_id null; received %r." % replaces,
                        "replaces_certificate_id",
                    )
                if tbid != current_cert.treatment_batch_id:
                    raise _Refusal(
                        "SUBJECT_MISMATCH",
                        "certificate %s evidences treatment batch %s; the retirement must name that batch, not %s."
                        % (cid, current_cert.treatment_batch_id, tbid),
                        "treatment_batch_id",
                    )
                if issued_moment < _parse_ts(current_cert.issued_at, "issued_at"):
                    raise _Refusal(
                        "OUT_OF_ORDER",
                        "issued_at %s must be at or after the current certificate issued_at %s."
                        % (issued_at, current_cert.issued_at),
                        "issued_at",
                    )
                key = "%s#%d" % (cid, ver)
                row = current_cert.model_copy(
                    update={
                        "record_key": key,
                        "version": ver,
                        "predecessor_version": current_cert.version,
                        "replaces_certificate_id": None,
                        "status": "RETIRED",
                        "issued_at": issued_at,
                    }
                )
                data = self.config.model_dump()
                data["certificates"][key] = row.model_dump()
                new_config = self._commit(data)
                return _cert_wire(new_config.certificates[key])

            # FINAL issuance, correction or replacement
            if ver == 1:
                if pred is not None:
                    raise _Refusal(
                        "INVALID_VERSION",
                        "certificate %s version 1 requires predecessor_version null; received %d." % (cid, pred),
                        "predecessor_version",
                    )
                if existing_versions:
                    highest = max(row.version for row in existing_versions)
                    raise _Refusal(
                        "CERTIFICATE_EXISTS",
                        "certificate %s already has version %d stored; correct it with version %d or use a new TC-YYYY-NNNN."
                        % (cid, highest, highest + 1),
                        "certificate_id",
                    )
                min_issued = None
                if replaces is not None:
                    target = _current_of(self.config.certificates.values(), "certificate_id", replaces)
                    if target is None:
                        raise _Refusal(
                            "CERTIFICATE_NOT_FOUND",
                            "replaces_certificate_id %s is not a stored certificate; provide the retired TC-YYYY-NNNN." % replaces,
                            "replaces_certificate_id",
                        )
                    if target.status != "RETIRED":
                        raise _Refusal(
                            "REPLACEMENT_NOT_RETIRED",
                            "certificate %s current version %d has status %s; retire it before issuing a replacement."
                            % (replaces, target.version, target.status),
                            "replaces_certificate_id",
                        )
                    for row in self.config.certificates.values():
                        if row.replaces_certificate_id == replaces:
                            raise _Refusal(
                                "ALREADY_REPLACED",
                                "retired certificate %s is already replaced by %s; a retired certificate is replaced once."
                                % (replaces, row.certificate_id),
                                "replaces_certificate_id",
                            )
                    min_issued = _parse_ts(target.issued_at, "issued_at")
                derived = self._derive_certificate(tbid)
                issued_moment = self._check_certificate_issue_time(
                    issued_moment, derived["treated_at"], min_issued, issued_at
                )
                key = "%s#1" % cid
                row = TreatmentCertificate(
                    record_key=key,
                    certificate_id=cid,
                    version=1,
                    predecessor_version=None,
                    replaces_certificate_id=replaces,
                    manifest_id=derived["manifest_id"],
                    manifest_version=derived["manifest_version"],
                    treatment_batch_id=tbid,
                    treatment_method=derived["treatment_method"],
                    receipt_at=derived["receipt_at"],
                    treated_at=derived["treated_at"],
                    container_count=derived["container_count"],
                    net_weight_lb=derived["net_weight_lb"],
                    treatment_result=derived["treatment_result"],
                    deviation_code=derived["deviation_code"],
                    status="FINAL",
                    issued_at=issued_at,
                )
                data = self.config.model_dump()
                data["certificates"][key] = row.model_dump()
                new_config = self._commit(data)
                return _cert_wire(new_config.certificates[key])

            if current_cert is None:
                raise _Refusal(
                    "CERTIFICATE_NOT_FOUND",
                    "certificate %s version %d cannot be issued because no version of that certificate is stored; issue version 1 first."
                    % (cid, ver),
                    "certificate_id",
                )
            if current_cert.status != "FINAL":
                raise _Refusal(
                    "CERTIFICATE_RETIRED",
                    "certificate %s current version %d has status RETIRED; issue a new TC-YYYY-NNNN with replaces_certificate_id %s instead of a correction."
                    % (cid, current_cert.version, cid),
                    "certificate_id",
                )
            if ver != current_cert.version + 1:
                raise _Refusal(
                    "INVALID_VERSION",
                    "certificate %s correction requires version %d; received %d."
                    % (cid, current_cert.version + 1, ver),
                    "version",
                )
            if pred != current_cert.version:
                raise _Refusal(
                    "INVALID_VERSION",
                    "certificate %s correction requires predecessor_version %d; received %r."
                    % (cid, current_cert.version, pred),
                    "predecessor_version",
                )
            if replaces is not None:
                raise _Refusal(
                    "INVALID_REPLACEMENT",
                    "a correction of certificate %s must have replaces_certificate_id null; a replacement uses a new certificate_id."
                    % cid,
                    "replaces_certificate_id",
                )
            if tbid != current_cert.treatment_batch_id:
                raise _Refusal(
                    "SUBJECT_MISMATCH",
                    "certificate %s evidences treatment batch %s; a wrong batch is not corrected here, retire the certificate and issue a new TC-YYYY-NNNN."
                    % (cid, current_cert.treatment_batch_id),
                    "treatment_batch_id",
                )
            derived = self._derive_certificate(tbid)
            if (
                derived["manifest_id"] != current_cert.manifest_id
                or derived["manifest_version"] != current_cert.manifest_version
                or derived["treatment_method"] != current_cert.treatment_method
            ):
                raise _Refusal(
                    "SUBJECT_MISMATCH",
                    "certificate %s evidences manifest %s version %s by %s, but the current batch now derives manifest %s version %s by %s; retire the certificate and issue a new TC-YYYY-NNNN."
                    % (
                        cid,
                        current_cert.manifest_id,
                        current_cert.manifest_version,
                        current_cert.treatment_method,
                        derived["manifest_id"],
                        derived["manifest_version"],
                        derived["treatment_method"],
                    ),
                    "treatment_batch_id",
                )
            self._check_certificate_issue_time(
                issued_moment,
                derived["treated_at"],
                _parse_ts(current_cert.issued_at, "issued_at"),
                issued_at,
            )
            key = "%s#%d" % (cid, ver)
            row = TreatmentCertificate(
                record_key=key,
                certificate_id=cid,
                version=ver,
                predecessor_version=current_cert.version,
                replaces_certificate_id=None,
                manifest_id=derived["manifest_id"],
                manifest_version=derived["manifest_version"],
                treatment_batch_id=tbid,
                treatment_method=derived["treatment_method"],
                receipt_at=derived["receipt_at"],
                treated_at=derived["treated_at"],
                container_count=derived["container_count"],
                net_weight_lb=derived["net_weight_lb"],
                treatment_result=derived["treatment_result"],
                deviation_code=derived["deviation_code"],
                status="FINAL",
                issued_at=issued_at,
            )
            data = self.config.model_dump()
            data["certificates"][key] = row.model_dump()
            new_config = self._commit(data)
            return _cert_wire(new_config.certificates[key])
        except _Refusal as refusal:
            return refusal.envelope()

    def _derive_certificate(self, treatment_batch_id: str) -> dict:
        batch = _current_of(self.config.batches.values(), "treatment_batch_id", treatment_batch_id)
        if batch is None:
            raise _Refusal(
                "BATCH_NOT_FOUND",
                "treatment batch %s is not stored; record it with record_treatment_batch first." % treatment_batch_id,
                "treatment_batch_id",
            )
        if batch.status != "FINAL":
            raise _Refusal(
                "BATCH_NOT_FINAL",
                "treatment batch %s current version %d has status RETIRED; only a FINAL batch can support a FINAL certificate."
                % (treatment_batch_id, batch.version),
                "treatment_batch_id",
            )
        receipt = self._require_receipt(batch.manifest_id, batch.manifest_version)
        return {
            "manifest_id": batch.manifest_id,
            "manifest_version": batch.manifest_version,
            "treatment_method": batch.treatment_method,
            "receipt_at": receipt.receipt_at,
            "treated_at": batch.treatment_completed_at,
            "container_count": batch.container_count,
            "net_weight_lb": batch.net_weight_lb,
            "treatment_result": batch.treatment_result,
            "deviation_code": batch.deviation_code,
        }

    def _check_certificate_issue_time(self, issued_moment, treated_at, prior_issued, issued_text):
        treated_moment = _parse_ts(treated_at, "treated_at")
        if issued_moment < treated_moment:
            raise _Refusal(
                "INVALID_TIMESTAMP",
                "issued_at %s must be at or after the batch treatment_completed_at %s." % (issued_text, treated_at),
                "issued_at",
            )
        if prior_issued is not None and issued_moment < prior_issued:
            raise _Refusal(
                "OUT_OF_ORDER",
                "issued_at %s must be at or after the prior certificate issued_at %s."
                % (issued_text, prior_issued.isoformat()),
                "issued_at",
            )
        return issued_moment

    # -- local readback -----------------------------------------------------

    @tool
    def list_treatment_batches(
        self,
        treatment_batch_id: Optional[str] = None,
        version: Optional[int] = None,
        current_only: bool = False,
    ) -> dict:
        """Read local treatment-batch versions with currentness, receipt time, export state and the autoclave run.

        Args:
            treatment_batch_id: Optional TB-YYYY-NNNN filter.
            version: Optional exact batch version filter.
            current_only: When true, return only the highest version per treatment_batch_id; defaults to false.

        Returns:
            A batches list sorted by treatment_batch_id then version, each item carrying every batch wire field
            plus is_current, manifest_receipt_at and the nested autoclave_run.
        """
        try:
            tbid = _as_optional_str(treatment_batch_id, "treatment_batch_id")
            ver = _as_optional_int(version, "version", minimum=1)
            only_current = _as_bool(current_only, "current_only")
            rows = sorted(self.config.batches.values(), key=lambda r: (r.treatment_batch_id, r.version))
            if tbid is not None:
                rows = [r for r in rows if r.treatment_batch_id == tbid]
            if ver is not None:
                rows = [r for r in rows if r.version == ver]
            if only_current:
                rows = [
                    r
                    for r in rows
                    if _current_of(self.config.batches.values(), "treatment_batch_id", r.treatment_batch_id).version
                    == r.version
                ]
            return {"batches": [_batch_view(self.config, r) for r in rows]}
        except _Refusal as refusal:
            return refusal.envelope()

    @tool
    def list_treatment_certificates(
        self,
        certificate_id: Optional[str] = None,
        version: Optional[int] = None,
        current_only: bool = False,
    ) -> dict:
        """Read treatment-certificate versions with currentness and staleness against the current batch evidence.

        A current FINAL certificate is stale when its batch is missing or retired, or when its manifest, method,
        receipt_at, treated_at, quantities, result or deviation no longer match the current batch and receipt.

        Args:
            certificate_id: Optional TC-YYYY-NNNN filter.
            version: Optional exact certificate version filter.
            current_only: When true, return only the highest version per certificate_id; defaults to false.

        Returns:
            A certificates list sorted by certificate_id then version, each item carrying every certificate wire
            field plus is_current and is_stale.
        """
        try:
            cid = _as_optional_str(certificate_id, "certificate_id")
            ver = _as_optional_int(version, "version", minimum=1)
            only_current = _as_bool(current_only, "current_only")
            rows = sorted(self.config.certificates.values(), key=lambda r: (r.certificate_id, r.version))
            if cid is not None:
                rows = [r for r in rows if r.certificate_id == cid]
            if ver is not None:
                rows = [r for r in rows if r.version == ver]
            if only_current:
                rows = [
                    r
                    for r in rows
                    if _current_of(self.config.certificates.values(), "certificate_id", r.certificate_id).version == r.version
                ]
            items = []
            for row in rows:
                current = _current_of(self.config.certificates.values(), "certificate_id", row.certificate_id)
                is_current = current is not None and current.version == row.version
                view = _cert_wire(row)
                view["is_current"] = is_current
                view["is_stale"] = _certificate_is_stale(self.config, row, is_current)
                items.append(view)
            return {"certificates": items}
        except _Refusal as refusal:
            return refusal.envelope()

    @tool
    def list_treatment_batch_reports(
        self,
        treatment_batch_id: Optional[str] = None,
        version: Optional[int] = None,
    ) -> dict:
        """Read every exported treatment_batch_report version exactly as it was sent to Bayou Environmental Quality.

        Args:
            treatment_batch_id: Optional TB-YYYY-NNNN filter.
            version: Optional exact batch-report version filter.

        Returns:
            A reports list sorted by treatment_batch_id then version containing only exported versions, each the
            exact batch-report wire ending with its submitted_at.
        """
        try:
            tbid = _as_optional_str(treatment_batch_id, "treatment_batch_id")
            ver = _as_optional_int(version, "version", minimum=1)
            rows = sorted(self.config.batches.values(), key=lambda r: (r.treatment_batch_id, r.version))
            rows = [r for r in rows if r.submitted_at is not None]
            if tbid is not None:
                rows = [r for r in rows if r.treatment_batch_id == tbid]
            if ver is not None:
                rows = [r for r in rows if r.version == ver]
            return {"reports": [_batch_wire(r) for r in rows]}
        except _Refusal as refusal:
            return refusal.envelope()


TOOL_CLASS = DeltaSterilizationFacility
