"""Boise Asset Recovery - IT asset disposition console for Facility 2 (SITE-BAR-02).

One signed-in operator (the ITAD operations manager) imports Treasure Valley Health's asset
manifests, Snake River Secure Logistics' delivery confirmations and Gem State Electronics
Recycling's recycling certificates, records per-asset sanitization and reuse outcomes, and
exports destruction certificates, recycling lots and the USD credit settlement.
"""

from __future__ import annotations

import math
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, Field, ValidationError

from src.utils.decorator import tool

FACILITY_SITE_ID = "SITE-BAR-02"
ASSET_CLASSES = ("LAPTOP", "DESKTOP", "SERVER", "NETWORK")
DATA_CLASSIFICATIONS = ("PHI", "PII", "PUBLIC")
SANITIZATION_REQUIREMENTS = ("PURGE", "DESTROY")
SANITIZATION_METHODS = ("NIST_800_88_PURGE", "NIST_800_88_DESTROY", "PHYSICAL_SHRED")
DESTRUCTION_METHODS = ("NIST_800_88_DESTROY", "PHYSICAL_SHRED")
CERTIFICATE_METHODS = ("NIST_800_88_PURGE", "NIST_800_88_DESTROY", "PHYSICAL_SHRED", "MIXED")
MATERIAL_CLASSES = ("ELECTRONICS", "BATTERIES", "CABLES", "MIXED")
CERTIFICATE_STANDARD = "NIST_SP_800_88"
EXCEPTION_REASONS = ("DESTRUCTION_REQUIRED", "DAMAGED", "MISSING")
EXCEPTION_ACTIONS = ("PHYSICAL_SHRED", "NIST_800_88_DESTROY", "HOLD_FOR_RESOLUTION")


# --------------------------------------------------------------------------------------
# Errors and small helpers
# --------------------------------------------------------------------------------------
class ToolError(Exception):
    """A refused request; rendered as the shared error envelope and never mutates state."""

    def __init__(self, code: str, message: str, field: Optional[str] = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field

    def envelope(self) -> dict:
        error = {"code": self.code, "message": self.message}
        if self.field:
            error["field"] = self.field
        return {"success": False, "error": error}


def _raw_dt(value):
    """Best-effort ISO 8601 parse of a raw (authoring) value; None when unparseable."""
    if not isinstance(value, str):
        return None
    text = value.strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _parse_dt(value, field: str) -> datetime:
    if not isinstance(value, str):
        raise ToolError("invalid_timestamp", f"{field} must be an ISO 8601 timestamp string", field)
    parsed = _raw_dt(value)
    if parsed is None:
        raise ToolError(
            "invalid_timestamp",
            f"{field} value {value!r} is not an ISO 8601 timestamp; use e.g. 2026-05-04T18:42:00Z",
            field,
        )
    return parsed


def _str_req(value, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ToolError("invalid_argument", f"{field} must be a non-empty string", field)
    return value


def _str_opt(value, field: str):
    if value is None:
        return None
    if not isinstance(value, str):
        raise ToolError("invalid_argument", f"{field} must be a string or null", field)
    return value


def _int_req(value, field: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ToolError("invalid_argument", f"{field} must be an integer", field)
    return value


def _int_opt(value, field: str):
    if value is None:
        return None
    return _int_req(value, field)


def _bool_req(value, field: str) -> bool:
    if not isinstance(value, bool):
        raise ToolError("invalid_argument", f"{field} must be a boolean", field)
    return value


def _literal(value, allowed, field: str) -> str:
    if not isinstance(value, str) or value not in allowed:
        raise ToolError(
            "invalid_argument", f"{field} must be one of {', '.join(allowed)}", field
        )
    return value


def _dec_req(value, field: str, max_places: int, minimum=None) -> Decimal:
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        raise ToolError("invalid_argument", f"{field} must be a decimal number", field)
    if isinstance(value, float) and not math.isfinite(value):
        raise ToolError("invalid_argument", f"{field} must be a finite number", field)
    try:
        dec = Decimal(str(value).strip())
    except (InvalidOperation, ValueError):
        raise ToolError("invalid_argument", f"{field} must be a decimal number", field)
    if not dec.is_finite():
        raise ToolError("invalid_argument", f"{field} must be a finite number", field)
    exponent = dec.as_tuple().exponent
    if isinstance(exponent, int) and exponent < -max_places:
        raise ToolError(
            "invalid_argument",
            f"{field} allows at most {max_places} decimal places; got {value}",
            field,
        )
    if minimum is not None and dec < minimum:
        raise ToolError("invalid_argument", f"{field} must be >= {minimum}", field)
    return dec


def _dec(value) -> Decimal:
    return Decimal(str(value))


def _raw_dec(value):
    """Best-effort decimal parse of a raw (authoring) value; None when unparseable."""
    try:
        dec = Decimal(str(value).strip())
    except (InvalidOperation, ValueError):
        return None
    return dec if dec.is_finite() else None


def _meets_floor(required: str, method: str) -> bool:
    if required == "DESTROY":
        return method in DESTRUCTION_METHODS
    return method in SANITIZATION_METHODS


# --------------------------------------------------------------------------------------
# Schema
# --------------------------------------------------------------------------------------
class ManifestAsset(BaseModel):
    asset_id: str = Field(description="Asset business ID from the manifest, e.g. AST-0001.")
    asset_class: Literal["LAPTOP", "DESKTOP", "SERVER", "NETWORK"] = Field(
        description="Asset class from the shared reference set."
    )
    manufacturer: str = Field(description="Equipment manufacturer, preserved from the wire.")
    model: str = Field(description="Equipment model, preserved from the wire.")
    serial_number: str = Field(description="Manufacturer serial number, preserved verbatim.")
    data_classification: Literal["PHI", "PII", "PUBLIC"] = Field(
        description="Data classification of the decommissioned media."
    )
    sanitization_required: Literal["PURGE", "DESTROY"] = Field(
        description="Sanitization floor required by the manifest for this asset."
    )


class AssetManifestVersion(BaseModel):
    record_key: str = Field(description="Local storage key, manifest_id@v<version>.")
    manifest_id: str = Field(description="Business ID fixed across versions, e.g. MAN-2026-0412.")
    version: int = Field(ge=1, description="Version starting at 1; highest version is current.")
    supersedes_version: Optional[int] = Field(
        default=None, ge=1, description="Immediately previous version, or null for version 1."
    )
    pickup_request_id: str = Field(description="Pickup request business ID cited by the manifest.")
    generated_at: str = Field(description="ISO 8601 UTC generation timestamp of the wire.")
    asset_count: int = Field(ge=0, description="Number of listed assets; equals len(assets).")
    assets: List[ManifestAsset] = Field(
        default_factory=list, description="Assets covered by this manifest version."
    )
    status: Literal["FINAL", "VOID"] = Field(description="FINAL is active authority; VOID is terminal.")


class DeliveryConfirmationVersion(BaseModel):
    record_key: str = Field(description="Local storage key, delivery_id@v<version>.")
    delivery_id: str = Field(description="Business ID fixed across versions, e.g. DEL-2026-0412.")
    version: int = Field(ge=1, description="Version starting at 1; highest version is current.")
    supersedes_version: Optional[int] = Field(
        default=None, ge=1, description="Immediately previous version, or null for version 1."
    )
    pickup_request_id: str = Field(description="Pickup request business ID cited by the delivery.")
    pickup_receipt_id: str = Field(description="Snake River pickup receipt business ID, verbatim.")
    received_at: str = Field(description="ISO 8601 UTC arrival timestamp at Facility 2.")
    site_id: Literal["SITE-BAR-02"] = Field(
        description="Receiving site; only SITE-BAR-02 (Boise Asset Recovery - Facility 2) is accepted."
    )
    seal_number: str = Field(description="Seal identifier preserved from the carrier wire.")
    seal_intact: bool = Field(description="Whether the seal was intact on arrival.")
    asset_count: int = Field(ge=0, description="Number of assets received.")
    condition: Literal["INTACT", "DAMAGED", "MISSING"] = Field(
        description="Arrival condition reported by the carrier."
    )
    exception_note: Optional[str] = Field(
        default=None, description="Carrier exception note; null means no delivery exception."
    )
    status: Literal["DELIVERED", "VOID"] = Field(
        description="DELIVERED is active arrival evidence; VOID is terminal."
    )


class SanitizationRecord(BaseModel):
    record_id: str = Field(description="Local stable identifier, e.g. SAN-0001.")
    supersedes_record_id: Optional[str] = Field(
        default=None, description="Active record this one replaces, or null for a first record."
    )
    status: Literal["ACTIVE", "SUPERSEDED", "VOID"] = Field(
        description="ACTIVE evidence, SUPERSEDED by a correction, or VOID."
    )
    manifest_id: str = Field(description="Cited manifest business ID.")
    manifest_version: int = Field(ge=1, description="Cited manifest version.")
    pickup_request_id: str = Field(description="Pickup request ID copied from the cited manifest.")
    asset_id: str = Field(description="Manifest asset ID treated.")
    serial_number: str = Field(description="Serial number copied from the cited manifest entry.")
    sanitization_required: Literal["PURGE", "DESTROY"] = Field(
        description="Requirement copied from the cited manifest entry."
    )
    method: Literal["NIST_800_88_PURGE", "NIST_800_88_DESTROY", "PHYSICAL_SHRED"] = Field(
        description="Sanitization method actually applied."
    )
    performed_at: str = Field(description="ISO 8601 UTC treatment timestamp.")
    equipment_id: str = Field(description="Erasure tool or destruction equipment identifier.")
    operator_name: str = Field(description="Person who performed the treatment.")
    verifier_name: str = Field(description="Independent verifier; differs from operator_name.")
    verification_basis: Literal["FULL_READBACK", "REPRESENTATIVE_SAMPLE", "VISUAL_PARTICLE_SIZE"] = Field(
        description="How the treatment was verified."
    )
    verification_result: Literal["PASS"] = Field(description="Only PASS treatment is recorded.")
    software_record_reference: Optional[str] = Field(
        default=None, description="Erasure-software record reference for logical purge; null for destruction."
    )


class RefurbishmentRecord(BaseModel):
    record_id: str = Field(description="Local stable identifier, e.g. REF-0001.")
    supersedes_record_id: Optional[str] = Field(
        default=None, description="Active record this one replaces, or null for a first record."
    )
    status: Literal["ACTIVE", "SUPERSEDED", "VOID"] = Field(
        description="ACTIVE outcome, SUPERSEDED by a correction, or VOID."
    )
    manifest_id: str = Field(description="Cited manifest business ID.")
    manifest_version: int = Field(ge=1, description="Cited manifest version.")
    pickup_request_id: str = Field(description="Pickup request ID copied from the cited manifest.")
    asset_id: str = Field(description="Manifest asset ID assessed.")
    functional_grade: Literal["A", "B", "C", "D", "SCRAP"] = Field(
        description="Functional grade assigned during test and repair."
    )
    disposition_path: Literal["REUSE", "RECYCLE"] = Field(
        description="Reuse-versus-recycle decision feeding settlement counts."
    )
    assessed_at: str = Field(description="ISO 8601 UTC assessment timestamp.")


class CertificateException(BaseModel):
    asset_id: str = Field(description="Manifest asset ID the exception applies to.")
    reason: Literal["DESTRUCTION_REQUIRED", "DAMAGED", "MISSING"] = Field(
        description="Why the asset is called out instead of closed by routine evidence."
    )
    action: Literal["PHYSICAL_SHRED", "NIST_800_88_DESTROY", "HOLD_FOR_RESOLUTION"] = Field(
        description="Handling applied or required for the excepted asset."
    )


class DestructionCertificateVersion(BaseModel):
    record_key: str = Field(description="Local storage key, certificate_id@v<version>.")
    certificate_id: str = Field(description="Business ID fixed across versions, e.g. CERT-2026-0412-01.")
    version: int = Field(ge=1, description="Version starting at 1; highest version is current.")
    supersedes_version: Optional[int] = Field(
        default=None, ge=1, description="Immediately previous version, or null for version 1."
    )
    pickup_request_id: str = Field(description="Pickup request business ID cited.")
    manifest_id: str = Field(description="Cited manifest business ID.")
    manifest_version: int = Field(ge=1, description="Cited manifest version; current when issued.")
    delivery_id: str = Field(description="Cited current DELIVERED delivery confirmation.")
    asset_count: int = Field(ge=0, description="Equal to the cited manifest asset_count.")
    sanitization_method: Literal[
        "NIST_800_88_PURGE", "NIST_800_88_DESTROY", "PHYSICAL_SHRED", "MIXED"
    ] = Field(description="Aggregate of the sanitization methods used for the cited set.")
    sanitization_standard: Literal["NIST_SP_800_88"] = Field(
        description="Fixed wire standard string."
    )
    completed_at: str = Field(description="ISO 8601 UTC completion timestamp.")
    result: Literal["DESTROYED", "PARTIAL", "VOID"] = Field(
        description="DESTROYED for a fully sanitized set, PARTIAL when an asset is excepted, VOID on withdrawal."
    )
    exceptions: List[CertificateException] = Field(
        default_factory=list, description="Assets called out asset-by-asset; empty means none."
    )
    status: Literal["FINAL", "VOID"] = Field(description="FINAL is active; VOID is terminal.")


class RecyclingLotVersion(BaseModel):
    record_key: str = Field(description="Local storage key, lot_id@v<version>.")
    lot_id: str = Field(description="Business ID fixed across versions, e.g. LOT-2026-0412-R1.")
    version: int = Field(ge=1, description="Version starting at 1; highest version is current.")
    supersedes_version: Optional[int] = Field(
        default=None, ge=1, description="Immediately previous version, or null for version 1."
    )
    certificate_id: str = Field(description="Cited FINAL destruction certificate business ID.")
    material_class: Literal["ELECTRONICS", "BATTERIES", "CABLES", "MIXED"] = Field(
        description="Material class shipped to the recycler."
    )
    gross_weight_kg: float = Field(gt=0, description="Outbound gross weight in decimal kilograms.")
    container_count: int = Field(gt=0, description="Positive count of containers shipped.")
    shipped_at: str = Field(description="ISO 8601 UTC shipment timestamp.")
    status: Literal["SHIPPED", "VOID"] = Field(description="SHIPPED is active; VOID is terminal.")


class RecyclingCertificateVersion(BaseModel):
    record_key: str = Field(description="Local storage key, recycling_certificate_id@v<version>.")
    recycling_certificate_id: str = Field(
        description="Business ID fixed across versions, e.g. RC-2026-0412-01."
    )
    version: int = Field(ge=1, description="Version starting at 1; highest version is current.")
    supersedes_version: Optional[int] = Field(
        default=None, ge=1, description="Immediately previous version, or null for version 1."
    )
    lot_id: str = Field(description="Cited recycling lot business ID.")
    received_weight_kg: float = Field(ge=0, description="Received weight in decimal kilograms, verbatim.")
    recovered_weight_kg: float = Field(ge=0, description="Recovered weight in decimal kilograms, verbatim.")
    residue_weight_kg: float = Field(ge=0, description="Residue weight in decimal kilograms, verbatim.")
    method: str = Field(description="Recovery method string, preserved verbatim.")
    completed_at: str = Field(description="ISO 8601 UTC recovery completion timestamp.")
    status: Literal["FINAL", "VOID"] = Field(description="FINAL is active; VOID is terminal.")


class SettlementVersion(BaseModel):
    record_key: str = Field(description="Local storage key, settlement_id@v<version>.")
    settlement_id: str = Field(description="Business ID fixed across versions, e.g. SET-2026-0412.")
    version: int = Field(ge=1, description="Version starting at 1; highest version is current.")
    supersedes_version: Optional[int] = Field(
        default=None, ge=1, description="Immediately previous version, or null for version 1."
    )
    pickup_request_id: str = Field(description="Pickup request business ID cited.")
    certificate_id: str = Field(description="Cited FINAL destruction certificate business ID.")
    asset_count: int = Field(ge=0, description="Equal to the cited certificate asset_count.")
    reuse_count: int = Field(ge=0, description="Derived count of ACTIVE REUSE outcomes.")
    recycle_count: int = Field(ge=0, description="Derived count of ACTIVE RECYCLE outcomes.")
    credit_amount: float = Field(ge=0, description="Decimal USD credit memo amount.")
    currency: Literal["USD"] = Field(description="Fixed settlement currency.")
    status: Literal["FINAL", "VOID"] = Field(description="FINAL is active; VOID is terminal.")


def _opening_manifests() -> Dict[str, AssetManifestVersion]:
    """The opening record this facility already holds: MAN-2026-0412 v1, received and unprocessed."""
    record = AssetManifestVersion(
        record_key="MAN-2026-0412@v1",
        manifest_id="MAN-2026-0412",
        version=1,
        supersedes_version=None,
        pickup_request_id="PU-2026-0412",
        generated_at="2026-05-01T16:00:00Z",
        asset_count=3,
        assets=[
            ManifestAsset(
                asset_id="AST-0001",
                asset_class="LAPTOP",
                manufacturer="Dell",
                model="Latitude 5420",
                serial_number="SN-8842101",
                data_classification="PHI",
                sanitization_required="PURGE",
            ),
            ManifestAsset(
                asset_id="AST-0002",
                asset_class="DESKTOP",
                manufacturer="HP",
                model="EliteDesk 800",
                serial_number="SN-8842102",
                data_classification="PHI",
                sanitization_required="PURGE",
            ),
            ManifestAsset(
                asset_id="AST-0003",
                asset_class="SERVER",
                manufacturer="Dell",
                model="PowerEdge R740",
                serial_number="SN-8842103",
                data_classification="PHI",
                sanitization_required="DESTROY",
            ),
        ],
        status="FINAL",
    )
    return {record.record_key: record}


class MainModel(BaseModel):
    current_time: str = Field(
        default="2026-05-01T16:30:00+00:00",
        description="Current instant of this console, ISO 8601; owned and advanced by the runtime.",
    )
    asset_manifests: Dict[str, AssetManifestVersion] = Field(
        default_factory=_opening_manifests,
        description="Received asset-manifest versions keyed by local record key.",
    )
    delivery_confirmations: Dict[str, DeliveryConfirmationVersion] = Field(
        default_factory=dict,
        description="Received delivery-confirmation versions keyed by local record key.",
    )
    sanitization_records: Dict[str, SanitizationRecord] = Field(
        default_factory=dict, description="Local per-asset sanitization evidence keyed by record_id."
    )
    refurbishment_records: Dict[str, RefurbishmentRecord] = Field(
        default_factory=dict, description="Local per-asset reuse/recycle outcomes keyed by record_id."
    )
    destruction_certificates: Dict[str, DestructionCertificateVersion] = Field(
        default_factory=dict,
        description="Exported destruction-certificate versions keyed by local record key.",
    )
    recycling_lots: Dict[str, RecyclingLotVersion] = Field(
        default_factory=dict, description="Exported recycling-lot versions keyed by local record key."
    )
    recycling_certificates: Dict[str, RecyclingCertificateVersion] = Field(
        default_factory=dict,
        description="Received recycling-certificate versions keyed by local record key.",
    )
    settlements: Dict[str, SettlementVersion] = Field(
        default_factory=dict, description="Exported settlement versions keyed by local record key."
    )
    san_seq: int = Field(default=0, ge=0, description="Last issued sanitization record number.")
    ref_seq: int = Field(default=0, ge=0, description="Last issued refurbishment record number.")


DATABASE_SCHEMA = [
    ManifestAsset,
    AssetManifestVersion,
    DeliveryConfirmationVersion,
    SanitizationRecord,
    RefurbishmentRecord,
    CertificateException,
    DestructionCertificateVersion,
    RecyclingLotVersion,
    RecyclingCertificateVersion,
    SettlementVersion,
    MainModel,
]


AUTHORING_POLICY = {
    "seed": [
        "/asset_manifests",
        "/delivery_confirmations",
        "/sanitization_records",
        "/refurbishment_records",
        "/destruction_certificates",
        "/recycling_lots",
        "/recycling_certificates",
        "/settlements",
    ],
    "advance": [],
    "protected": [
        "/asset_manifests/*/record_key",
        "/delivery_confirmations/*/record_key",
        "/destruction_certificates/*/record_key",
        "/recycling_lots/*/record_key",
        "/recycling_certificates/*/record_key",
        "/settlements/*/record_key",
        "/sanitization_records/*/record_id",
        "/refurbishment_records/*/record_id",
    ],
    "collections": {
        "/asset_manifests": {"key": "record_key"},
        "/delivery_confirmations": {"key": "record_key"},
        "/sanitization_records": {
            "key": "record_id",
            "counter": "/san_seq",
            "counter_prefix": "SAN-",
            "counter_base": 10,
            "counter_offset": 0,
        },
        "/refurbishment_records": {
            "key": "record_id",
            "counter": "/ref_seq",
            "counter_prefix": "REF-",
            "counter_base": 10,
            "counter_offset": 0,
        },
        "/destruction_certificates": {"key": "record_key"},
        "/recycling_lots": {"key": "record_key"},
        "/recycling_certificates": {"key": "record_key"},
        "/settlements": {"key": "record_key"},
    },
}


# --------------------------------------------------------------------------------------
# Authoring hook
# --------------------------------------------------------------------------------------
def _check_version_chain(family: str, records: dict, id_field: str) -> None:
    groups: Dict[str, List[dict]] = {}
    for record in records.values():
        if not isinstance(record, dict):
            raise ValueError(f"{family} rows must be objects")
        groups.setdefault(record.get(id_field), []).append(record)
    for business_id, rows in groups.items():
        rows = sorted(rows, key=lambda row: row.get("version") if row.get("version") is not None else 0)
        for index, row in enumerate(rows, start=1):
            if row.get("version") != index:
                raise ValueError(
                    f"{family}[{business_id}] versions must run 1..n without gaps; "
                    f"found version {row.get('version')!r}"
                )
            expected = None if index == 1 else index - 1
            if row.get("supersedes_version") != expected:
                raise ValueError(
                    f"{family}[{business_id}] version {index}.supersedes_version must be "
                    f"{expected!r}; got {row.get('supersedes_version')!r}"
                )


def _check_record_keys(family: str, records: dict) -> None:
    for key, record in records.items():
        if not isinstance(record, dict):
            raise ValueError(f"{family}[{key}] must be an object")
        if record.get("record_key") != key:
            raise ValueError(
                f"{family}[{key}].record_key must equal the collection key; "
                f"got {record.get('record_key')!r}"
            )


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance authoring; raises ValueError on an invalid world."""
    manifests = after.get("asset_manifests") or {}
    deliveries = after.get("delivery_confirmations") or {}
    sans = after.get("sanitization_records") or {}
    refs = after.get("refurbishment_records") or {}
    certs = after.get("destruction_certificates") or {}
    lots = after.get("recycling_lots") or {}
    rcs = after.get("recycling_certificates") or {}
    settlements = after.get("settlements") or {}
    now = _raw_dt(after.get("current_time"))

    _check_record_keys("asset_manifests", manifests)
    _check_record_keys("delivery_confirmations", deliveries)
    _check_record_keys("destruction_certificates", certs)
    _check_record_keys("recycling_lots", lots)
    _check_record_keys("recycling_certificates", rcs)
    _check_record_keys("settlements", settlements)
    for family, records in (
        ("sanitization_records", sans),
        ("refurbishment_records", refs),
    ):
        for key, record in records.items():
            if not isinstance(record, dict):
                raise ValueError(f"{family}[{key}] must be an object")
            if record.get("record_id") != key:
                raise ValueError(
                    f"{family}[{key}].record_id must equal the collection key; "
                    f"got {record.get('record_id')!r}"
                )

    manifest_index = {}
    for key, rec in manifests.items():
        assets = rec.get("assets") or []
        if rec.get("asset_count") != len(assets):
            raise ValueError(
                f"asset_manifests[{key}].asset_count is {rec.get('asset_count')!r} but the manifest "
                f"lists {len(assets)} assets; asset_count must equal the number of assets"
            )
        asset_ids = [asset.get("asset_id") for asset in assets]
        if len(set(asset_ids)) != len(asset_ids):
            raise ValueError(
                f"asset_manifests[{key}].assets contains duplicate asset_id values; "
                f"every asset_id must be unique"
            )
        generated = _raw_dt(rec.get("generated_at"))
        if generated is None:
            raise ValueError(
                f"asset_manifests[{key}].generated_at must be an ISO 8601 timestamp; "
                f"got {rec.get('generated_at')!r}"
            )
        if now is not None and generated > now:
            raise ValueError(
                f"asset_manifests[{key}].generated_at {rec.get('generated_at')} is after "
                f"current_time {after.get('current_time')}"
            )
        manifest_index[(rec.get("manifest_id"), rec.get("version"))] = rec

    for key, rec in deliveries.items():
        if rec.get("site_id") != FACILITY_SITE_ID:
            raise ValueError(
                f"delivery_confirmations[{key}].site_id must be {FACILITY_SITE_ID}; "
                f"got {rec.get('site_id')!r}"
            )
        received = _raw_dt(rec.get("received_at"))
        if received is None:
            raise ValueError(
                f"delivery_confirmations[{key}].received_at must be an ISO 8601 timestamp; "
                f"got {rec.get('received_at')!r}"
            )
        if now is not None and received > now:
            raise ValueError(
                f"delivery_confirmations[{key}].received_at {rec.get('received_at')} is after "
                f"current_time {after.get('current_time')}"
            )

    for family, records in (("asset_manifests", manifests), ("delivery_confirmations", deliveries),
                            ("destruction_certificates", certs), ("recycling_lots", lots),
                            ("recycling_certificates", rcs), ("settlements", settlements)):
        id_field = {
            "asset_manifests": "manifest_id",
            "delivery_confirmations": "delivery_id",
            "destruction_certificates": "certificate_id",
            "recycling_lots": "lot_id",
            "recycling_certificates": "recycling_certificate_id",
            "settlements": "settlement_id",
        }[family]
        _check_version_chain(family, records, id_field)

    active_san = {}
    for key, rec in sans.items():
        manifest = manifest_index.get((rec.get("manifest_id"), rec.get("manifest_version")))
        if manifest is None:
            raise ValueError(
                f"sanitization_records[{key}].manifest_id {rec.get('manifest_id')!r} version "
                f"{rec.get('manifest_version')!r} does not exist; import the manifest first"
            )
        asset = None
        for candidate in manifest.get("assets") or []:
            if candidate.get("asset_id") == rec.get("asset_id"):
                asset = candidate
                break
        if asset is None:
            raise ValueError(
                f"sanitization_records[{key}].asset_id {rec.get('asset_id')!r} is not listed in "
                f"manifest {rec.get('manifest_id')} version {rec.get('manifest_version')}"
            )
        if rec.get("serial_number") != asset.get("serial_number"):
            raise ValueError(
                f"sanitization_records[{key}].serial_number {rec.get('serial_number')!r} must equal "
                f"the manifest serial {asset.get('serial_number')!r}"
            )
        if rec.get("sanitization_required") != asset.get("sanitization_required"):
            raise ValueError(
                f"sanitization_records[{key}].sanitization_required "
                f"{rec.get('sanitization_required')!r} must equal the manifest requirement "
                f"{asset.get('sanitization_required')!r}"
            )
        if rec.get("operator_name") == rec.get("verifier_name"):
            raise ValueError(
                f"sanitization_records[{key}].verifier_name must differ from operator_name; "
                f"got {rec.get('verifier_name')!r} for both"
            )
        if rec.get("status") == "ACTIVE":
            slot = (rec.get("manifest_id"), rec.get("manifest_version"), rec.get("asset_id"))
            if slot in active_san:
                raise ValueError(
                    f"sanitization_records[{key}] and sanitization_records[{active_san[slot]}] are "
                    f"both ACTIVE for asset {rec.get('asset_id')} in manifest {rec.get('manifest_id')} "
                    f"version {rec.get('manifest_version')}; only one ACTIVE record may exist"
                )
            active_san[slot] = key

    for key, rec in refs.items():
        manifest = manifest_index.get((rec.get("manifest_id"), rec.get("manifest_version")))
        if manifest is None:
            raise ValueError(
                f"refurbishment_records[{key}].manifest_id {rec.get('manifest_id')!r} version "
                f"{rec.get('manifest_version')!r} does not exist; import the manifest first"
            )
        slot = (rec.get("manifest_id"), rec.get("manifest_version"), rec.get("asset_id"))
        san = None
        for san_rec in sans.values():
            if (san_rec.get("manifest_id"), san_rec.get("manifest_version"),
                    san_rec.get("asset_id")) == slot and san_rec.get("status") == "ACTIVE":
                san = san_rec
                break
        if san is None:
            raise ValueError(
                f"refurbishment_records[{key}].asset_id {rec.get('asset_id')!r} has no ACTIVE "
                f"sanitization record in manifest {rec.get('manifest_id')} version "
                f"{rec.get('manifest_version')}"
            )
        if san.get("method") in DESTRUCTION_METHODS and rec.get("disposition_path") != "RECYCLE":
            raise ValueError(
                f"refurbishment_records[{key}].disposition_path must be RECYCLE because asset "
                f"{rec.get('asset_id')} was sanitized by {san.get('method')}"
            )
        if rec.get("disposition_path") == "REUSE" and rec.get("functional_grade") == "SCRAP":
            raise ValueError(
                f"refurbishment_records[{key}].functional_grade SCRAP cannot be dispositioned REUSE; "
                f"use RECYCLE or a grade of A, B, C or D"
            )

    for key, rec in certs.items():
        manifest = manifest_index.get((rec.get("manifest_id"), rec.get("manifest_version")))
        if manifest is None:
            raise ValueError(
                f"destruction_certificates[{key}].manifest_id {rec.get('manifest_id')!r} version "
                f"{rec.get('manifest_version')!r} does not exist"
            )
        if rec.get("asset_count") != manifest.get("asset_count"):
            raise ValueError(
                f"destruction_certificates[{key}].asset_count {rec.get('asset_count')!r} must equal "
                f"the cited manifest asset_count {manifest.get('asset_count')!r}"
            )
        if rec.get("pickup_request_id") != manifest.get("pickup_request_id"):
            raise ValueError(
                f"destruction_certificates[{key}].pickup_request_id {rec.get('pickup_request_id')!r} "
                f"must equal the manifest pickup_request_id {manifest.get('pickup_request_id')!r}"
            )
        asset_ids = {asset.get("asset_id") for asset in manifest.get("assets") or []}
        for exc in rec.get("exceptions") or []:
            if exc.get("asset_id") not in asset_ids:
                raise ValueError(
                    f"destruction_certificates[{key}].exceptions asset_id {exc.get('asset_id')!r} is "
                    f"not listed in manifest {rec.get('manifest_id')} version "
                    f"{rec.get('manifest_version')}"
                )

    for key, rec in lots.items():
        weight = _raw_dec(rec.get("gross_weight_kg"))
        if weight is None or weight <= 0:
            raise ValueError(
                f"recycling_lots[{key}].gross_weight_kg must be a positive decimal kilogram weight; "
                f"got {rec.get('gross_weight_kg')!r}"
            )
        containers = rec.get("container_count")
        if isinstance(containers, bool) or not isinstance(containers, int) or containers <= 0:
            raise ValueError(
                f"recycling_lots[{key}].container_count must be a positive integer; "
                f"got {rec.get('container_count')!r}"
            )
        if rec.get("certificate_id") not in {c.get("certificate_id") for c in certs.values()}:
            raise ValueError(
                f"recycling_lots[{key}].certificate_id {rec.get('certificate_id')!r} does not exist; "
                f"export a destruction certificate first"
            )

    lot_ids = {rec.get("lot_id") for rec in lots.values()}
    for key, rec in rcs.items():
        if rec.get("lot_id") not in lot_ids:
            raise ValueError(
                f"recycling_certificates[{key}].lot_id {rec.get('lot_id')!r} does not exist; "
                f"export the recycling lot first"
            )

    current_certs = {}
    for rec in certs.values():
        current_certs[rec.get("certificate_id")] = rec
    for key, rec in settlements.items():
        cert = current_certs.get(rec.get("certificate_id"))
        if cert is None:
            raise ValueError(
                f"settlements[{key}].certificate_id {rec.get('certificate_id')!r} does not exist"
            )
        if rec.get("asset_count") != cert.get("asset_count"):
            raise ValueError(
                f"settlements[{key}].asset_count {rec.get('asset_count')!r} must equal the cited "
                f"certificate asset_count {cert.get('asset_count')!r}"
            )
        counts = [rec.get("asset_count"), rec.get("reuse_count"), rec.get("recycle_count")]
        if any(isinstance(value, bool) or not isinstance(value, int) for value in counts):
            raise ValueError(
                f"settlements[{key}] asset_count, reuse_count and recycle_count must be integers; "
                f"got {counts!r}"
            )
        if rec.get("reuse_count") + rec.get("recycle_count") != rec.get("asset_count"):
            raise ValueError(
                f"settlements[{key}] reuse_count {rec.get('reuse_count')!r} plus recycle_count "
                f"{rec.get('recycle_count')!r} must equal asset_count {rec.get('asset_count')!r}"
            )


# --------------------------------------------------------------------------------------
# Wire serializers
# --------------------------------------------------------------------------------------
def _manifest_wire(rec: AssetManifestVersion) -> dict:
    return {
        "manifest_id": rec.manifest_id,
        "version": rec.version,
        "supersedes_version": rec.supersedes_version,
        "pickup_request_id": rec.pickup_request_id,
        "generated_at": rec.generated_at,
        "asset_count": rec.asset_count,
        "assets": [asset.model_dump() for asset in rec.assets],
        "status": rec.status,
    }


def _delivery_wire(rec: DeliveryConfirmationVersion) -> dict:
    return {
        "delivery_id": rec.delivery_id,
        "version": rec.version,
        "supersedes_version": rec.supersedes_version,
        "pickup_request_id": rec.pickup_request_id,
        "pickup_receipt_id": rec.pickup_receipt_id,
        "received_at": rec.received_at,
        "site_id": rec.site_id,
        "seal_number": rec.seal_number,
        "seal_intact": rec.seal_intact,
        "asset_count": rec.asset_count,
        "condition": rec.condition,
        "exception_note": rec.exception_note,
        "status": rec.status,
    }


def _certificate_wire(rec: DestructionCertificateVersion) -> dict:
    return {
        "certificate_id": rec.certificate_id,
        "version": rec.version,
        "supersedes_version": rec.supersedes_version,
        "pickup_request_id": rec.pickup_request_id,
        "manifest_id": rec.manifest_id,
        "manifest_version": rec.manifest_version,
        "delivery_id": rec.delivery_id,
        "asset_count": rec.asset_count,
        "sanitization_method": rec.sanitization_method,
        "sanitization_standard": rec.sanitization_standard,
        "completed_at": rec.completed_at,
        "result": rec.result,
        "exceptions": [exc.model_dump() for exc in rec.exceptions],
        "status": rec.status,
    }


def _lot_wire(rec: RecyclingLotVersion) -> dict:
    return {
        "lot_id": rec.lot_id,
        "version": rec.version,
        "supersedes_version": rec.supersedes_version,
        "certificate_id": rec.certificate_id,
        "material_class": rec.material_class,
        "gross_weight_kg": rec.gross_weight_kg,
        "container_count": rec.container_count,
        "shipped_at": rec.shipped_at,
        "status": rec.status,
    }


def _recycling_certificate_wire(rec: RecyclingCertificateVersion) -> dict:
    return {
        "recycling_certificate_id": rec.recycling_certificate_id,
        "version": rec.version,
        "supersedes_version": rec.supersedes_version,
        "lot_id": rec.lot_id,
        "received_weight_kg": rec.received_weight_kg,
        "recovered_weight_kg": rec.recovered_weight_kg,
        "residue_weight_kg": rec.residue_weight_kg,
        "method": rec.method,
        "completed_at": rec.completed_at,
        "status": rec.status,
    }


def _settlement_wire(rec: SettlementVersion) -> dict:
    return {
        "settlement_id": rec.settlement_id,
        "version": rec.version,
        "supersedes_version": rec.supersedes_version,
        "pickup_request_id": rec.pickup_request_id,
        "certificate_id": rec.certificate_id,
        "asset_count": rec.asset_count,
        "reuse_count": rec.reuse_count,
        "recycle_count": rec.recycle_count,
        "credit_amount": rec.credit_amount,
        "currency": rec.currency,
        "status": rec.status,
    }


def _parse_manifest_assets(entries) -> List[ManifestAsset]:
    if not isinstance(entries, list):
        raise ToolError("invalid_argument", "assets must be an array of objects", "assets")
    required = {
        "asset_id",
        "asset_class",
        "manufacturer",
        "model",
        "serial_number",
        "data_classification",
        "sanitization_required",
    }
    parsed: List[ManifestAsset] = []
    for index, raw in enumerate(entries):
        field = f"assets[{index}]"
        if not isinstance(raw, dict):
            raise ToolError("invalid_argument", f"{field} must be an object", field)
        keys = set(raw.keys())
        if keys != required:
            missing = sorted(required - keys)
            extra = sorted(keys - required)
            detail = []
            if missing:
                detail.append("missing " + ", ".join(missing))
            if extra:
                detail.append("unexpected " + ", ".join(extra))
            raise ToolError(
                "invalid_argument", f"{field} keys are invalid ({'; '.join(detail)})", field
            )
        _str_req(raw["asset_id"], f"{field}.asset_id")
        _literal(raw["asset_class"], ASSET_CLASSES, f"{field}.asset_class")
        _str_req(raw["manufacturer"], f"{field}.manufacturer")
        _str_req(raw["model"], f"{field}.model")
        _str_req(raw["serial_number"], f"{field}.serial_number")
        _literal(raw["data_classification"], DATA_CLASSIFICATIONS, f"{field}.data_classification")
        _literal(raw["sanitization_required"], SANITIZATION_REQUIREMENTS, f"{field}.sanitization_required")
        try:
            parsed.append(ManifestAsset(**raw))
        except ValidationError as exc:
            raise ToolError("invalid_argument", f"{field}: {exc.errors()[0]['msg']}", field)
    return parsed


def _parse_exceptions(entries) -> List[CertificateException]:
    if not isinstance(entries, list):
        raise ToolError("invalid_argument", "exceptions must be an array of objects", "exceptions")
    required = {"asset_id", "reason", "action"}
    parsed: List[CertificateException] = []
    seen = set()
    for index, raw in enumerate(entries):
        field = f"exceptions[{index}]"
        if not isinstance(raw, dict):
            raise ToolError("invalid_argument", f"{field} must be an object", field)
        if set(raw.keys()) != required:
            raise ToolError(
                "invalid_argument",
                f"{field} must contain exactly asset_id, reason and action",
                field,
            )
        asset_id = _str_req(raw["asset_id"], f"{field}.asset_id")
        reason = _literal(raw["reason"], EXCEPTION_REASONS, f"{field}.reason")
        action = _literal(raw["action"], EXCEPTION_ACTIONS, f"{field}.action")
        if asset_id in seen:
            raise ToolError(
                "invalid_argument",
                f"{field}.asset_id {asset_id} appears more than once; each asset may be listed once",
                field,
            )
        seen.add(asset_id)
        if reason == "MISSING" and action != "HOLD_FOR_RESOLUTION":
            raise ToolError(
                "invalid_argument",
                f"{field} with reason MISSING requires action HOLD_FOR_RESOLUTION",
                field,
            )
        parsed.append(CertificateException(asset_id=asset_id, reason=reason, action=action))
    return parsed


# --------------------------------------------------------------------------------------
# Environment
# --------------------------------------------------------------------------------------
class BoiseAssetRecovery:
    """ITAD disposition console for Boise Asset Recovery - Facility 2."""

    def __init__(self, config: dict):
        config = config or {}
        self.config = MainModel(**config)

    # ---------------------------------------------------------------- generic helpers
    def _now(self) -> datetime:
        return _parse_dt(self.config.current_time, "current_time")

    def _versions(self, records, id_field: str, business_id: str) -> list:
        return sorted(
            [rec for rec in records.values() if getattr(rec, id_field) == business_id],
            key=lambda rec: rec.version,
        )

    def _current(self, records, id_field: str, business_id: str):
        versions = self._versions(records, id_field, business_id)
        return versions[-1] if versions else None

    def _current_manifest(self, manifest_id: str):
        return self._current(self.config.asset_manifests, "manifest_id", manifest_id)

    def _manifest_version(self, manifest_id: str, manifest_version: int):
        for rec in self.config.asset_manifests.values():
            if rec.manifest_id == manifest_id and rec.version == manifest_version:
                return rec
        return None

    def _current_delivery_for(self, pickup_request_id: str):
        best = None
        for delivery_id in sorted({rec.delivery_id for rec in self.config.delivery_confirmations.values()}):
            current = self._current(self.config.delivery_confirmations, "delivery_id", delivery_id)
            if current is None or current.status != "DELIVERED":
                continue
            if current.pickup_request_id != pickup_request_id:
                continue
            if best is None or _parse_dt(current.received_at, "received_at") > _parse_dt(
                best.received_at, "received_at"
            ):
                best = current
        return best

    def _active_sanitization(self, manifest_id: str, manifest_version: int, asset_id: str):
        for rec in self.config.sanitization_records.values():
            if (
                rec.manifest_id == manifest_id
                and rec.manifest_version == manifest_version
                and rec.asset_id == asset_id
                and rec.status == "ACTIVE"
            ):
                return rec
        return None

    def _active_refurbishment(self, manifest_id: str, manifest_version: int, asset_id: str):
        for rec in self.config.refurbishment_records.values():
            if (
                rec.manifest_id == manifest_id
                and rec.manifest_version == manifest_version
                and rec.asset_id == asset_id
                and rec.status == "ACTIVE"
            ):
                return rec
        return None

    def _current_final_certificate(self, certificate_id: str):
        return self._current(self.config.destruction_certificates, "certificate_id", certificate_id)

    def _current_final_certificate_for_manifest(self, manifest_id: str, manifest_version: int):
        for certificate_id in sorted(
            {rec.certificate_id for rec in self.config.destruction_certificates.values()}
        ):
            current = self._current_final_certificate(certificate_id)
            if (
                current is not None
                and current.status == "FINAL"
                and current.manifest_id == manifest_id
                and current.manifest_version == manifest_version
            ):
                return current
        return None

    def _current_final_settlement_for_certificate(self, certificate_id: str):
        for settlement_id in sorted({rec.settlement_id for rec in self.config.settlements.values()}):
            current = self._current(self.config.settlements, "settlement_id", settlement_id)
            if current is not None and current.status == "FINAL" and current.certificate_id == certificate_id:
                return current
        return None

    def _current_final_settlement_for_manifest(self, manifest_id: str, manifest_version: int):
        for settlement_id in sorted({rec.settlement_id for rec in self.config.settlements.values()}):
            current = self._current(self.config.settlements, "settlement_id", settlement_id)
            if current is None or current.status != "FINAL":
                continue
            certificate = self._current_final_certificate(current.certificate_id)
            if (
                certificate is not None
                and certificate.manifest_id == manifest_id
                and certificate.manifest_version == manifest_version
            ):
                return current
        return None

    def _current_final_recycling_certificate_for_lot(self, lot_id: str):
        for rc_id in sorted(
            {rec.recycling_certificate_id for rec in self.config.recycling_certificates.values()}
        ):
            current = self._current(
                self.config.recycling_certificates, "recycling_certificate_id", rc_id
            )
            if current is not None and current.status == "FINAL" and current.lot_id == lot_id:
                return current
        return None

    def _allocate(self, counter_field: str, prefix: str, taken: dict) -> str:
        seq = getattr(self.config, counter_field) + 1
        while True:
            candidate = f"{prefix}-{seq:04d}"
            if candidate not in taken:
                break
            seq += 1
        setattr(self.config, counter_field, seq)
        return candidate

    def _page(self, items: list, page, page_size) -> dict:
        page = _int_req(page, "page")
        page_size = _int_req(page_size, "page_size")
        if page < 1:
            raise ToolError("invalid_argument", "page must be >= 1", "page")
        if page_size < 1 or page_size > 200:
            raise ToolError("invalid_argument", "page_size must be between 1 and 200", "page_size")
        total = len(items)
        start = (page - 1) * page_size
        return {
            "items": items[start : start + page_size],
            "page": page,
            "page_size": page_size,
            "total": total,
        }

    # ---------------------------------------------------------------- imports
    @tool
    def import_asset_manifest(
        self,
        manifest_id: str,
        version: int,
        supersedes_version: Optional[int],
        pickup_request_id: str,
        generated_at: str,
        asset_count: int,
        assets: list,
        status: str,
    ) -> dict:
        """Import Treasure Valley Health's asset-manifest wire as Facility 2's work list.

        Args:
            manifest_id: Business ID fixed across versions, e.g. MAN-2026-0412.
            version: Version starting at 1; for a known ID it must be the current version plus 1.
            supersedes_version: Immediately previous version, or null for version 1.
            pickup_request_id: Pickup request business ID cited by the manifest.
            generated_at: ISO 8601 UTC generation timestamp, not after current time.
            asset_count: Must equal the number of entries in assets.
            assets: Objects with exactly asset_id, asset_class (LAPTOP|DESKTOP|SERVER|NETWORK),
                manufacturer, model, serial_number, data_classification (PHI|PII|PUBLIC) and
                sanitization_required (PURGE|DESTROY).
            status: FINAL or VOID; VOID is terminal for that manifest ID.

        Returns:
            The stored manifest wire with the eight handoff keys, or an error envelope whose code is
            duplicate_import when that exact version is already stored.
        """
        try:
            wire = self._import_asset_manifest(
                manifest_id,
                version,
                supersedes_version,
                pickup_request_id,
                generated_at,
                asset_count,
                assets,
                status,
            )
        except ToolError as exc:
            return exc.envelope()
        return wire

    def _import_asset_manifest(
        self,
        manifest_id,
        version,
        supersedes_version,
        pickup_request_id,
        generated_at,
        asset_count,
        assets,
        status,
    ) -> dict:
        manifest_id = _str_req(manifest_id, "manifest_id")
        version = _int_req(version, "version")
        if version < 1:
            raise ToolError("invalid_argument", "version must be an integer >= 1", "version")
        supersedes_version = _int_opt(supersedes_version, "supersedes_version")
        pickup_request_id = _str_req(pickup_request_id, "pickup_request_id")
        generated_at = _str_req(generated_at, "generated_at")
        generated = _parse_dt(generated_at, "generated_at")
        asset_count = _int_req(asset_count, "asset_count")
        status = _literal(status, ("FINAL", "VOID"), "status")
        parsed_assets = _parse_manifest_assets(assets)
        if asset_count != len(parsed_assets):
            raise ToolError(
                "asset_count_mismatch",
                f"asset_count {asset_count} does not match the {len(parsed_assets)} listed assets",
                "asset_count",
            )
        asset_ids = [asset.asset_id for asset in parsed_assets]
        if len(set(asset_ids)) != len(asset_ids):
            raise ToolError(
                "duplicate_asset_id",
                "assets must list each asset_id once; remove the duplicate asset IDs",
                "assets",
            )
        if generated > self._now():
            raise ToolError(
                "invalid_timestamp",
                f"generated_at {generated_at} is after current_time {self.config.current_time}",
                "generated_at",
            )

        wire = {
            "manifest_id": manifest_id,
            "version": version,
            "supersedes_version": supersedes_version,
            "pickup_request_id": pickup_request_id,
            "generated_at": generated_at,
            "asset_count": asset_count,
            "assets": [asset.model_dump() for asset in parsed_assets],
            "status": status,
        }

        existing = self._versions(self.config.asset_manifests, "manifest_id", manifest_id)
        if existing:
            current = existing[-1]
            same_version = [rec for rec in existing if rec.version == version]
            if same_version:
                if _manifest_wire(same_version[0]) == wire:
                    raise ToolError(
                        "duplicate_import",
                        "Exact manifest version already imported",
                        "manifest_id",
                    )
                raise ToolError(
                    "version_conflict",
                    f"manifest {manifest_id} version {version} already exists with different "
                    f"values; unsent corrections are never re-sent under the same version",
                    "version",
                )
            if version != current.version + 1:
                raise ToolError(
                    "invalid_version",
                    f"next version for manifest {manifest_id} is {current.version + 1}; got {version}",
                    "version",
                )
            if supersedes_version != current.version:
                raise ToolError(
                    "invalid_supersedes_version",
                    f"supersedes_version must be {current.version} for manifest {manifest_id} "
                    f"version {version}; got {supersedes_version}",
                    "supersedes_version",
                )
            if current.status == "VOID":
                raise ToolError(
                    "manifest_void",
                    f"manifest {manifest_id} version {current.version} is VOID and terminal; a "
                    f"corrected subject needs a new manifest ID",
                    "manifest_id",
                )
            if pickup_request_id != current.pickup_request_id:
                raise ToolError(
                    "subject_change_requires_new_id",
                    f"manifest {manifest_id} cites pickup request {current.pickup_request_id}; a "
                    f"changed pickup request requires a VOID version and a new manifest ID",
                    "pickup_request_id",
                )
            if set(asset_ids) != {asset.asset_id for asset in current.assets}:
                raise ToolError(
                    "subject_change_requires_new_id",
                    f"manifest {manifest_id} asset set "
                    f"{sorted(asset.asset_id for asset in current.assets)} cannot change on a new "
                    f"version; void it and issue a new manifest ID",
                    "assets",
                )
            if generated != _parse_dt(current.generated_at, "generated_at"):
                raise ToolError(
                    "event_date_change_requires_new_id",
                    f"manifest {manifest_id} generated_at {current.generated_at} cannot change on a "
                    f"new version; void it and issue a new manifest ID",
                    "generated_at",
                )
        else:
            if version != 1:
                raise ToolError(
                    "invalid_version",
                    f"a new manifest ID starts at version 1; got {version} for {manifest_id}",
                    "version",
                )
            if supersedes_version is not None:
                raise ToolError(
                    "invalid_supersedes_version",
                    f"supersedes_version must be null for the first version of {manifest_id}",
                    "supersedes_version",
                )

        record = AssetManifestVersion(
            record_key=f"{manifest_id}@v{version}",
            manifest_id=manifest_id,
            version=version,
            supersedes_version=supersedes_version,
            pickup_request_id=pickup_request_id,
            generated_at=generated_at,
            asset_count=asset_count,
            assets=parsed_assets,
            status=status,
        )
        self.config.asset_manifests[record.record_key] = record
        return _manifest_wire(record)

    @tool
    def import_delivery_confirmation(
        self,
        delivery_id: str,
        version: int,
        supersedes_version: Optional[int],
        pickup_request_id: str,
        pickup_receipt_id: str,
        received_at: str,
        site_id: str,
        seal_number: str,
        seal_intact: bool,
        asset_count: int,
        condition: str,
        exception_note: Optional[str],
        status: str,
    ) -> dict:
        """Import Snake River Secure Logistics' delivery confirmation as the only arrival evidence.

        Args:
            delivery_id: Business ID fixed across versions, e.g. DEL-2026-0412.
            version: Version starting at 1; for a known ID it must be the current version plus 1.
            supersedes_version: Immediately previous version, or null for version 1.
            pickup_request_id: Pickup request business ID cited by the delivery.
            pickup_receipt_id: Snake River pickup receipt business ID, preserved verbatim.
            received_at: ISO 8601 UTC arrival timestamp, not after current time.
            site_id: Must be SITE-BAR-02, this facility.
            seal_number: Seal identifier preserved from the carrier wire.
            seal_intact: Whether the seal was intact on arrival.
            asset_count: Number of assets received.
            condition: INTACT, DAMAGED or MISSING.
            exception_note: Carrier exception note, or null when there is no delivery exception.
            status: DELIVERED or VOID; VOID is terminal for that delivery ID.

        Returns:
            The stored delivery wire with the thirteen handoff keys, or an error envelope whose code
            is duplicate_import when that exact version is already stored.
        """
        try:
            wire = self._import_delivery_confirmation(
                delivery_id,
                version,
                supersedes_version,
                pickup_request_id,
                pickup_receipt_id,
                received_at,
                site_id,
                seal_number,
                seal_intact,
                asset_count,
                condition,
                exception_note,
                status,
            )
        except ToolError as exc:
            return exc.envelope()
        return wire

    def _import_delivery_confirmation(
        self,
        delivery_id,
        version,
        supersedes_version,
        pickup_request_id,
        pickup_receipt_id,
        received_at,
        site_id,
        seal_number,
        seal_intact,
        asset_count,
        condition,
        exception_note,
        status,
    ) -> dict:
        delivery_id = _str_req(delivery_id, "delivery_id")
        version = _int_req(version, "version")
        if version < 1:
            raise ToolError("invalid_argument", "version must be an integer >= 1", "version")
        supersedes_version = _int_opt(supersedes_version, "supersedes_version")
        pickup_request_id = _str_req(pickup_request_id, "pickup_request_id")
        pickup_receipt_id = _str_req(pickup_receipt_id, "pickup_receipt_id")
        received_at = _str_req(received_at, "received_at")
        received = _parse_dt(received_at, "received_at")
        if site_id != FACILITY_SITE_ID:
            raise ToolError(
                "site_mismatch",
                f"site_id must be {FACILITY_SITE_ID} (Boise Asset Recovery - Facility 2); got {site_id!r}",
                "site_id",
            )
        seal_number = _str_req(seal_number, "seal_number")
        seal_intact = _bool_req(seal_intact, "seal_intact")
        asset_count = _int_req(asset_count, "asset_count")
        if asset_count < 0:
            raise ToolError("invalid_argument", "asset_count must be >= 0", "asset_count")
        condition = _literal(condition, ("INTACT", "DAMAGED", "MISSING"), "condition")
        exception_note = _str_opt(exception_note, "exception_note")
        status = _literal(status, ("DELIVERED", "VOID"), "status")
        if received > self._now():
            raise ToolError(
                "invalid_timestamp",
                f"received_at {received_at} is after current_time {self.config.current_time}",
                "received_at",
            )
        for manifest_id in sorted({rec.manifest_id for rec in self.config.asset_manifests.values()}):
            current = self._current_manifest(manifest_id)
            if current is None or current.pickup_request_id != pickup_request_id:
                continue
            if _parse_dt(current.generated_at, "generated_at") > received:
                raise ToolError(
                    "timeline_conflict",
                    f"received_at {received_at} precedes manifest {manifest_id} "
                    f"generated_at {current.generated_at} for pickup request {pickup_request_id}",
                    "received_at",
                )

        wire = {
            "delivery_id": delivery_id,
            "version": version,
            "supersedes_version": supersedes_version,
            "pickup_request_id": pickup_request_id,
            "pickup_receipt_id": pickup_receipt_id,
            "received_at": received_at,
            "site_id": site_id,
            "seal_number": seal_number,
            "seal_intact": seal_intact,
            "asset_count": asset_count,
            "condition": condition,
            "exception_note": exception_note,
            "status": status,
        }

        existing = self._versions(self.config.delivery_confirmations, "delivery_id", delivery_id)
        if existing:
            current = existing[-1]
            same_version = [rec for rec in existing if rec.version == version]
            if same_version:
                if _delivery_wire(same_version[0]) == wire:
                    raise ToolError(
                        "duplicate_import",
                        "Exact delivery confirmation version already imported",
                        "delivery_id",
                    )
                raise ToolError(
                    "version_conflict",
                    f"delivery {delivery_id} version {version} already exists with different values",
                    "version",
                )
            if version != current.version + 1:
                raise ToolError(
                    "invalid_version",
                    f"next version for delivery {delivery_id} is {current.version + 1}; got {version}",
                    "version",
                )
            if supersedes_version != current.version:
                raise ToolError(
                    "invalid_supersedes_version",
                    f"supersedes_version must be {current.version} for delivery {delivery_id} "
                    f"version {version}; got {supersedes_version}",
                    "supersedes_version",
                )
            if current.status == "VOID":
                raise ToolError(
                    "delivery_void",
                    f"delivery {delivery_id} version {current.version} is VOID and terminal; a "
                    f"corrected subject or arrival time needs a new delivery ID",
                    "delivery_id",
                )
            if site_id != current.site_id:
                raise ToolError(
                    "subject_change_requires_new_id",
                    f"delivery {delivery_id} cites site {current.site_id}; a changed site requires a "
                    f"VOID version and a new delivery ID",
                    "site_id",
                )
            if received != _parse_dt(current.received_at, "received_at"):
                raise ToolError(
                    "event_date_change_requires_new_id",
                    f"delivery {delivery_id} received_at {current.received_at} cannot change on a new "
                    f"version; void it and issue a new delivery ID",
                    "received_at",
                )
        else:
            if version != 1:
                raise ToolError(
                    "invalid_version",
                    f"a new delivery ID starts at version 1; got {version} for {delivery_id}",
                    "version",
                )
            if supersedes_version is not None:
                raise ToolError(
                    "invalid_supersedes_version",
                    f"supersedes_version must be null for the first version of {delivery_id}",
                    "supersedes_version",
                )

        record = DeliveryConfirmationVersion(
            record_key=f"{delivery_id}@v{version}",
            delivery_id=delivery_id,
            version=version,
            supersedes_version=supersedes_version,
            pickup_request_id=pickup_request_id,
            pickup_receipt_id=pickup_receipt_id,
            received_at=received_at,
            site_id=site_id,
            seal_number=seal_number,
            seal_intact=seal_intact,
            asset_count=asset_count,
            condition=condition,
            exception_note=exception_note,
            status=status,
        )
        self.config.delivery_confirmations[record.record_key] = record
        return _delivery_wire(record)

    # ---------------------------------------------------------------- local evidence
    @tool
    def record_sanitization(
        self,
        manifest_id: str,
        manifest_version: int,
        asset_id: str,
        method: str,
        performed_at: str,
        equipment_id: str,
        operator_name: str,
        verifier_name: str,
        verification_basis: str,
        verification_result: str,
        software_record_reference: Optional[str],
        supersedes_record_id: Optional[str],
    ) -> dict:
        """Record per-asset NIST SP 800-88 sanitization evidence for a manifested asset.

        Requires the cited manifest version to be the current FINAL manifest, a current DELIVERED
        confirmation at SITE-BAR-02 for its pickup request, and a method meeting the asset's floor
        (DESTROY needs NIST_800_88_DESTROY or PHYSICAL_SHRED). Purge needs FULL_READBACK or
        REPRESENTATIVE_SAMPLE plus a software record; destruction needs VISUAL_PARTICLE_SIZE and no
        software record. Verifier must differ from operator. Refused while a current FINAL
        destruction certificate cites that manifest version.

        Args:
            manifest_id: Current FINAL manifest business ID, e.g. MAN-2026-0412.
            manifest_version: Current FINAL manifest version.
            asset_id: Asset ID listed in that manifest version.
            method: NIST_800_88_PURGE, NIST_800_88_DESTROY or PHYSICAL_SHRED; MIXED is certificate-only.
            performed_at: ISO 8601 UTC treatment timestamp, not before arrival and not after current time.
            equipment_id: Erasure tool or destruction equipment identifier.
            operator_name: Person who performed the treatment.
            verifier_name: Independent verifier; must differ from operator_name.
            verification_basis: FULL_READBACK or REPRESENTATIVE_SAMPLE for purge; VISUAL_PARTICLE_SIZE
                for destruction.
            verification_result: Must be PASS; a failed treatment must be destroyed instead.
            software_record_reference: Required for NIST_800_88_PURGE; null for destruction methods.
            supersedes_record_id: The current ACTIVE record being corrected, or null for a first record.

        Returns:
            The stored local sanitization record, including record_id, status and the serial number
            and sanitization requirement copied from the cited manifest version.
        """
        try:
            record = self._record_sanitization(
                manifest_id,
                manifest_version,
                asset_id,
                method,
                performed_at,
                equipment_id,
                operator_name,
                verifier_name,
                verification_basis,
                verification_result,
                software_record_reference,
                supersedes_record_id,
            )
        except ToolError as exc:
            return exc.envelope()
        return record.model_dump()

    def _record_sanitization(
        self,
        manifest_id,
        manifest_version,
        asset_id,
        method,
        performed_at,
        equipment_id,
        operator_name,
        verifier_name,
        verification_basis,
        verification_result,
        software_record_reference,
        supersedes_record_id,
    ) -> SanitizationRecord:
        manifest_id = _str_req(manifest_id, "manifest_id")
        manifest_version = _int_req(manifest_version, "manifest_version")
        if manifest_version < 1:
            raise ToolError("invalid_argument", "manifest_version must be >= 1", "manifest_version")
        asset_id = _str_req(asset_id, "asset_id")
        method = _literal(method, SANITIZATION_METHODS, "method")
        performed_at = _str_req(performed_at, "performed_at")
        performed = _parse_dt(performed_at, "performed_at")
        equipment_id = _str_req(equipment_id, "equipment_id")
        operator_name = _str_req(operator_name, "operator_name")
        verifier_name = _str_req(verifier_name, "verifier_name")
        verification_basis = _literal(
            verification_basis,
            ("FULL_READBACK", "REPRESENTATIVE_SAMPLE", "VISUAL_PARTICLE_SIZE"),
            "verification_basis",
        )
        if verification_result != "PASS":
            raise ToolError(
                "verification_not_passed",
                "verification_result must be PASS; failed or unverifiable logical sanitization must be "
                "handled by a destruction method instead",
                "verification_result",
            )
        software_record_reference = _str_opt(software_record_reference, "software_record_reference")
        supersedes_record_id = _str_opt(supersedes_record_id, "supersedes_record_id")

        manifest = self._manifest_version(manifest_id, manifest_version)
        if manifest is None:
            raise ToolError(
                "unknown_manifest",
                f"manifest {manifest_id} version {manifest_version} has not been imported",
                "manifest_id",
            )
        current_manifest = self._current_manifest(manifest_id)
        if current_manifest is None or current_manifest.version != manifest_version:
            raise ToolError(
                "manifest_not_current",
                f"manifest {manifest_id} version {manifest_version} is not current; current version is "
                f"{current_manifest.version if current_manifest else 'none'}",
                "manifest_version",
            )
        if manifest.status != "FINAL":
            raise ToolError(
                "manifest_not_final",
                f"manifest {manifest_id} version {manifest_version} is VOID; no treatment can be "
                f"recorded against it",
                "manifest_version",
            )
        asset = None
        for candidate in manifest.assets:
            if candidate.asset_id == asset_id:
                asset = candidate
                break
        if asset is None:
            raise ToolError(
                "unknown_asset",
                f"asset {asset_id} is not listed in manifest {manifest_id} version {manifest_version}; "
                f"listed assets are {', '.join(a.asset_id for a in manifest.assets)}",
                "asset_id",
            )
        delivery = self._current_delivery_for(manifest.pickup_request_id)
        if delivery is None:
            raise ToolError(
                "delivery_required",
                f"no current DELIVERED confirmation at {FACILITY_SITE_ID} for pickup request "
                f"{manifest.pickup_request_id}; import the delivery confirmation first",
                "pickup_request_id",
            )
        if not _meets_floor(asset.sanitization_required, method):
            raise ToolError(
                "method_below_requirement",
                f"asset {asset_id} requires {asset.sanitization_required}; {method} does not meet that "
                f"floor for a {asset.sanitization_required} asset",
                "method",
            )
        if verifier_name.strip().lower() == operator_name.strip().lower():
            raise ToolError(
                "verifier_not_independent",
                f"verifier_name must differ from operator_name; got {verifier_name!r} for both",
                "verifier_name",
            )
        if method == "NIST_800_88_PURGE":
            if verification_basis not in ("FULL_READBACK", "REPRESENTATIVE_SAMPLE"):
                raise ToolError(
                    "invalid_verification_basis",
                    f"NIST_800_88_PURGE requires FULL_READBACK or REPRESENTATIVE_SAMPLE verification; "
                    f"got {verification_basis}",
                    "verification_basis",
                )
            if not software_record_reference or not software_record_reference.strip():
                raise ToolError(
                    "invalid_argument",
                    "software_record_reference is required for NIST_800_88_PURGE",
                    "software_record_reference",
                )
        else:
            if verification_basis != "VISUAL_PARTICLE_SIZE":
                raise ToolError(
                    "invalid_verification_basis",
                    f"{method} requires VISUAL_PARTICLE_SIZE verification; got {verification_basis}",
                    "verification_basis",
                )
            if software_record_reference is not None:
                raise ToolError(
                    "invalid_argument",
                    f"software_record_reference must be null for {method}",
                    "software_record_reference",
                )
        if performed < _parse_dt(manifest.generated_at, "generated_at"):
            raise ToolError(
                "invalid_timestamp",
                f"performed_at {performed_at} precedes manifest generated_at {manifest.generated_at}",
                "performed_at",
            )
        if performed < _parse_dt(delivery.received_at, "received_at"):
            raise ToolError(
                "invalid_timestamp",
                f"performed_at {performed_at} precedes delivery received_at {delivery.received_at} for "
                f"{delivery.delivery_id}",
                "performed_at",
            )
        if performed > self._now():
            raise ToolError(
                "invalid_timestamp",
                f"performed_at {performed_at} is after current_time {self.config.current_time}",
                "performed_at",
            )
        certificate = self._current_final_certificate_for_manifest(manifest_id, manifest_version)
        if certificate is not None:
            raise ToolError(
                "records_frozen",
                f"sanitization records for manifest {manifest_id} version {manifest_version} are frozen "
                f"by current FINAL certificate {certificate.certificate_id}; void that certificate first",
                "manifest_id",
            )

        active = self._active_sanitization(manifest_id, manifest_version, asset_id)
        if active is not None:
            if supersedes_record_id != active.record_id:
                raise ToolError(
                    "supersedes_required",
                    f"asset {asset_id} already has ACTIVE sanitization record {active.record_id}; "
                    f"supersedes_record_id must name it to correct the evidence",
                    "supersedes_record_id",
                )
        elif supersedes_record_id is not None:
            previous = self.config.sanitization_records.get(supersedes_record_id)
            if previous is None:
                raise ToolError(
                    "unknown_record",
                    f"sanitization record {supersedes_record_id} does not exist",
                    "supersedes_record_id",
                )
            if previous.status != "ACTIVE":
                raise ToolError(
                    "record_not_active",
                    f"sanitization record {supersedes_record_id} is {previous.status}; only an ACTIVE "
                    f"record can be superseded",
                    "supersedes_record_id",
                )
            raise ToolError(
                "supersedes_mismatch",
                f"sanitization record {supersedes_record_id} covers asset {previous.asset_id} in manifest "
                f"{previous.manifest_id} version {previous.manifest_version}; it is not the ACTIVE record "
                f"for asset {asset_id}",
                "supersedes_record_id",
            )

        record_id = self._allocate("san_seq", "SAN", self.config.sanitization_records)
        record = SanitizationRecord(
            record_id=record_id,
            supersedes_record_id=supersedes_record_id,
            status="ACTIVE",
            manifest_id=manifest_id,
            manifest_version=manifest_version,
            pickup_request_id=manifest.pickup_request_id,
            asset_id=asset_id,
            serial_number=asset.serial_number,
            sanitization_required=asset.sanitization_required,
            method=method,
            performed_at=performed_at,
            equipment_id=equipment_id,
            operator_name=operator_name,
            verifier_name=verifier_name,
            verification_basis=verification_basis,
            verification_result="PASS",
            software_record_reference=software_record_reference,
        )
        if active is not None:
            active.status = "SUPERSEDED"
        self.config.sanitization_records[record_id] = record
        return record

    @tool
    def void_sanitization_record(self, record_id: str) -> dict:
        """Retire an ACTIVE sanitization record so the asset can be re-treated or excepted.

        The evidence fields are left unchanged and the record stays readable. Refused for
        SUPERSEDED or already VOID records, and while a current FINAL destruction certificate
        cites the record's manifest version.

        Args:
            record_id: ACTIVE local sanitization record_id to retire, e.g. SAN-0001.

        Returns:
            The updated sanitization record with status VOID and all evidence fields unchanged.
        """
        try:
            record_id = _str_req(record_id, "record_id")
            record = self.config.sanitization_records.get(record_id)
            if record is None:
                raise ToolError(
                    "unknown_record", f"sanitization record {record_id} does not exist", "record_id"
                )
            if record.status != "ACTIVE":
                raise ToolError(
                    "record_not_active",
                    f"sanitization record {record_id} is {record.status}; only an ACTIVE record can be "
                    f"voided",
                    "record_id",
                )
            certificate = self._current_final_certificate_for_manifest(
                record.manifest_id, record.manifest_version
            )
            if certificate is not None:
                raise ToolError(
                    "records_frozen",
                    f"sanitization records for manifest {record.manifest_id} version "
                    f"{record.manifest_version} are frozen by current FINAL certificate "
                    f"{certificate.certificate_id}; void that certificate first",
                    "record_id",
                )
        except ToolError as exc:
            return exc.envelope()
        record.status = "VOID"
        return record.model_dump()

    @tool
    def record_refurbishment_outcome(
        self,
        manifest_id: str,
        manifest_version: int,
        asset_id: str,
        functional_grade: str,
        disposition_path: str,
        assessed_at: str,
        supersedes_record_id: Optional[str],
    ) -> dict:
        """Record an asset's functional grade and reuse-versus-recycle decision after sanitization.

        Requires the current FINAL manifest version, a current DELIVERED confirmation at SITE-BAR-02
        for its pickup request, and a current ACTIVE sanitization record for the asset. A destruction
        method forces RECYCLE, and grade SCRAP cannot be dispositioned REUSE. Refused while a current
        FINAL settlement cites a certificate covering that manifest version.

        Args:
            manifest_id: Current FINAL manifest business ID.
            manifest_version: Current FINAL manifest version.
            asset_id: Asset ID with a current ACTIVE sanitization record.
            functional_grade: A, B, C, D or SCRAP.
            disposition_path: REUSE or RECYCLE; must be RECYCLE for a destroyed asset.
            assessed_at: ISO 8601 UTC assessment timestamp, not before sanitization and not after
                current time.
            supersedes_record_id: The current ACTIVE outcome being corrected, or null for a first record.

        Returns:
            The stored local refurbishment record, including record_id, status, functional_grade and
            disposition_path used later to derive settlement counts.
        """
        try:
            record = self._record_refurbishment_outcome(
                manifest_id,
                manifest_version,
                asset_id,
                functional_grade,
                disposition_path,
                assessed_at,
                supersedes_record_id,
            )
        except ToolError as exc:
            return exc.envelope()
        return record.model_dump()

    def _record_refurbishment_outcome(
        self,
        manifest_id,
        manifest_version,
        asset_id,
        functional_grade,
        disposition_path,
        assessed_at,
        supersedes_record_id,
    ) -> RefurbishmentRecord:
        manifest_id = _str_req(manifest_id, "manifest_id")
        manifest_version = _int_req(manifest_version, "manifest_version")
        if manifest_version < 1:
            raise ToolError("invalid_argument", "manifest_version must be >= 1", "manifest_version")
        asset_id = _str_req(asset_id, "asset_id")
        functional_grade = _literal(functional_grade, ("A", "B", "C", "D", "SCRAP"), "functional_grade")
        disposition_path = _literal(disposition_path, ("REUSE", "RECYCLE"), "disposition_path")
        assessed_at = _str_req(assessed_at, "assessed_at")
        assessed = _parse_dt(assessed_at, "assessed_at")
        supersedes_record_id = _str_opt(supersedes_record_id, "supersedes_record_id")

        manifest = self._manifest_version(manifest_id, manifest_version)
        if manifest is None:
            raise ToolError(
                "unknown_manifest",
                f"manifest {manifest_id} version {manifest_version} has not been imported",
                "manifest_id",
            )
        current_manifest = self._current_manifest(manifest_id)
        if current_manifest is None or current_manifest.version != manifest_version:
            raise ToolError(
                "manifest_not_current",
                f"manifest {manifest_id} version {manifest_version} is not current; current version is "
                f"{current_manifest.version if current_manifest else 'none'}",
                "manifest_version",
            )
        if manifest.status != "FINAL":
            raise ToolError(
                "manifest_not_final",
                f"manifest {manifest_id} version {manifest_version} is VOID",
                "manifest_version",
            )
        if not any(candidate.asset_id == asset_id for candidate in manifest.assets):
            raise ToolError(
                "unknown_asset",
                f"asset {asset_id} is not listed in manifest {manifest_id} version {manifest_version}",
                "asset_id",
            )
        delivery = self._current_delivery_for(manifest.pickup_request_id)
        if delivery is None:
            raise ToolError(
                "delivery_required",
                f"no current DELIVERED confirmation at {FACILITY_SITE_ID} for pickup request "
                f"{manifest.pickup_request_id}",
                "pickup_request_id",
            )
        sanitization = self._active_sanitization(manifest_id, manifest_version, asset_id)
        if sanitization is None:
            raise ToolError(
                "sanitization_required",
                f"asset {asset_id} has no ACTIVE sanitization record in manifest {manifest_id} version "
                f"{manifest_version}; record sanitization first",
                "asset_id",
            )
        if sanitization.method in DESTRUCTION_METHODS and disposition_path != "RECYCLE":
            raise ToolError(
                "disposition_conflict",
                f"asset {asset_id} was sanitized by {sanitization.method}; a destroyed asset must be "
                f"dispositioned RECYCLE",
                "disposition_path",
            )
        if disposition_path == "REUSE" and functional_grade == "SCRAP":
            raise ToolError(
                "disposition_conflict",
                f"grade SCRAP cannot be dispositioned REUSE for asset {asset_id}; use RECYCLE or grade "
                f"A, B, C or D",
                "functional_grade",
            )
        if assessed < _parse_dt(sanitization.performed_at, "performed_at"):
            raise ToolError(
                "invalid_timestamp",
                f"assessed_at {assessed_at} precedes sanitization performed_at "
                f"{sanitization.performed_at} for asset {asset_id}",
                "assessed_at",
            )
        if assessed > self._now():
            raise ToolError(
                "invalid_timestamp",
                f"assessed_at {assessed_at} is after current_time {self.config.current_time}",
                "assessed_at",
            )
        settlement = self._current_final_settlement_for_manifest(manifest_id, manifest_version)
        if settlement is not None:
            raise ToolError(
                "records_frozen",
                f"refurbishment outcomes for manifest {manifest_id} version {manifest_version} are frozen "
                f"by current FINAL settlement {settlement.settlement_id}; void that settlement first",
                "manifest_id",
            )

        active = self._active_refurbishment(manifest_id, manifest_version, asset_id)
        if active is not None:
            if supersedes_record_id != active.record_id:
                raise ToolError(
                    "supersedes_required",
                    f"asset {asset_id} already has ACTIVE refurbishment record {active.record_id}; "
                    f"supersedes_record_id must name it to correct the outcome",
                    "supersedes_record_id",
                )
        elif supersedes_record_id is not None:
            previous = self.config.refurbishment_records.get(supersedes_record_id)
            if previous is None:
                raise ToolError(
                    "unknown_record",
                    f"refurbishment record {supersedes_record_id} does not exist",
                    "supersedes_record_id",
                )
            if previous.status != "ACTIVE":
                raise ToolError(
                    "record_not_active",
                    f"refurbishment record {supersedes_record_id} is {previous.status}; only an ACTIVE "
                    f"record can be superseded",
                    "supersedes_record_id",
                )
            raise ToolError(
                "supersedes_mismatch",
                f"refurbishment record {supersedes_record_id} covers asset {previous.asset_id} in manifest "
                f"{previous.manifest_id} version {previous.manifest_version}; it is not the ACTIVE record "
                f"for asset {asset_id}",
                "supersedes_record_id",
            )

        record_id = self._allocate("ref_seq", "REF", self.config.refurbishment_records)
        record = RefurbishmentRecord(
            record_id=record_id,
            supersedes_record_id=supersedes_record_id,
            status="ACTIVE",
            manifest_id=manifest_id,
            manifest_version=manifest_version,
            pickup_request_id=manifest.pickup_request_id,
            asset_id=asset_id,
            functional_grade=functional_grade,
            disposition_path=disposition_path,
            assessed_at=assessed_at,
        )
        if active is not None:
            active.status = "SUPERSEDED"
        self.config.refurbishment_records[record_id] = record
        return record

    @tool
    def void_refurbishment_record(self, record_id: str) -> dict:
        """Retire an ACTIVE refurbishment outcome before a settlement relies on it.

        The record stays readable with all fields unchanged. Refused for SUPERSEDED or already VOID
        records, and while a current FINAL settlement cites a certificate covering that manifest
        version.

        Args:
            record_id: ACTIVE local refurbishment record_id to retire, e.g. REF-0001.

        Returns:
            The updated refurbishment record with status VOID and every other field unchanged.
        """
        try:
            record_id = _str_req(record_id, "record_id")
            record = self.config.refurbishment_records.get(record_id)
            if record is None:
                raise ToolError(
                    "unknown_record",
                    f"refurbishment record {record_id} does not exist",
                    "record_id",
                )
            if record.status != "ACTIVE":
                raise ToolError(
                    "record_not_active",
                    f"refurbishment record {record_id} is {record.status}; only an ACTIVE record can be "
                    f"voided",
                    "record_id",
                )
            settlement = self._current_final_settlement_for_manifest(
                record.manifest_id, record.manifest_version
            )
            if settlement is not None:
                raise ToolError(
                    "records_frozen",
                    f"refurbishment outcomes for manifest {record.manifest_id} version "
                    f"{record.manifest_version} are frozen by current FINAL settlement "
                    f"{settlement.settlement_id}; void that settlement first",
                    "record_id",
                )
        except ToolError as exc:
            return exc.envelope()
        record.status = "VOID"
        return record.model_dump()

    # ---------------------------------------------------------------- exports
    @tool
    def export_destruction_certificate(
        self,
        certificate_id: str,
        version: int,
        supersedes_version: Optional[int],
        pickup_request_id: str,
        manifest_id: str,
        manifest_version: int,
        delivery_id: str,
        asset_count: int,
        sanitization_method: str,
        sanitization_standard: str,
        completed_at: str,
        result: str,
        exceptions: list,
        status: str,
    ) -> dict:
        """Export a destruction certificate to Treasure Valley Health for the cited assets.

        Requires the cited manifest version to be current and FINAL, the cited delivery to be the
        current DELIVERED confirmation at SITE-BAR-02 for the same pickup request, and every manifest
        asset either to hold current ACTIVE PASS sanitization evidence meeting its floor or to be
        named in exceptions. asset_count and sanitization_method must match the derived evidence
        (differing or absent methods aggregate to MIXED). DESTROYED needs every asset sanitized;
        PARTIAL needs an unsanitized asset named in exceptions. A MISSING delivery forces PARTIAL with
        a MISSING exception, a DAMAGED delivery requires a DAMAGED exception. A VOID version withdraws
        the certificate and requires result VOID with no exceptions.

        Args:
            certificate_id: Business ID fixed across versions, e.g. CERT-2026-0412-01.
            version: Version starting at 1; for a known ID it must be the current version plus 1.
            supersedes_version: Immediately previous version, or null for version 1.
            pickup_request_id: Pickup request business ID cited.
            manifest_id: Current FINAL manifest business ID cited.
            manifest_version: Current FINAL manifest version cited.
            delivery_id: Current DELIVERED delivery confirmation ID at SITE-BAR-02.
            asset_count: Must equal the cited manifest asset_count.
            sanitization_method: NIST_800_88_PURGE, NIST_800_88_DESTROY, PHYSICAL_SHRED or MIXED.
            sanitization_standard: Must be NIST_SP_800_88.
            completed_at: ISO 8601 UTC completion timestamp, not before arrival, the cited treatment
                times or current time.
            result: DESTROYED, PARTIAL or VOID; VOID only with status VOID.
            exceptions: Objects with exactly asset_id, reason (DESTRUCTION_REQUIRED|DAMAGED|MISSING)
                and action (PHYSICAL_SHRED|NIST_800_88_DESTROY|HOLD_FOR_RESOLUTION).
            status: FINAL or VOID; VOID is terminal for that certificate ID.

        Returns:
            The exported certificate wire with the fourteen handoff keys, including the exceptions
            array and the currentness version numbers used by later lots and settlements.
        """
        try:
            wire = self._export_destruction_certificate(
                certificate_id,
                version,
                supersedes_version,
                pickup_request_id,
                manifest_id,
                manifest_version,
                delivery_id,
                asset_count,
                sanitization_method,
                sanitization_standard,
                completed_at,
                result,
                exceptions,
                status,
            )
        except ToolError as exc:
            return exc.envelope()
        return wire

    def _export_destruction_certificate(
        self,
        certificate_id,
        version,
        supersedes_version,
        pickup_request_id,
        manifest_id,
        manifest_version,
        delivery_id,
        asset_count,
        sanitization_method,
        sanitization_standard,
        completed_at,
        result,
        exceptions,
        status,
    ) -> dict:
        certificate_id = _str_req(certificate_id, "certificate_id")
        version = _int_req(version, "version")
        if version < 1:
            raise ToolError("invalid_argument", "version must be an integer >= 1", "version")
        supersedes_version = _int_opt(supersedes_version, "supersedes_version")
        pickup_request_id = _str_req(pickup_request_id, "pickup_request_id")
        manifest_id = _str_req(manifest_id, "manifest_id")
        manifest_version = _int_req(manifest_version, "manifest_version")
        if manifest_version < 1:
            raise ToolError("invalid_argument", "manifest_version must be >= 1", "manifest_version")
        delivery_id = _str_req(delivery_id, "delivery_id")
        asset_count = _int_req(asset_count, "asset_count")
        sanitization_method = _literal(sanitization_method, CERTIFICATE_METHODS, "sanitization_method")
        if sanitization_standard != CERTIFICATE_STANDARD:
            raise ToolError(
                "invalid_argument",
                f"sanitization_standard must be {CERTIFICATE_STANDARD}",
                "sanitization_standard",
            )
        completed_at = _str_req(completed_at, "completed_at")
        completed = _parse_dt(completed_at, "completed_at")
        result = _literal(result, ("DESTROYED", "PARTIAL", "VOID"), "result")
        status = _literal(status, ("FINAL", "VOID"), "status")
        parsed_exceptions = _parse_exceptions(exceptions)
        if status == "FINAL" and result == "VOID":
            raise ToolError(
                "invalid_argument", "result VOID requires status VOID", "result"
            )
        if status == "VOID" and result != "VOID":
            raise ToolError(
                "invalid_argument", "a VOID certificate version requires result VOID", "result"
            )

        wire = {
            "certificate_id": certificate_id,
            "version": version,
            "supersedes_version": supersedes_version,
            "pickup_request_id": pickup_request_id,
            "manifest_id": manifest_id,
            "manifest_version": manifest_version,
            "delivery_id": delivery_id,
            "asset_count": asset_count,
            "sanitization_method": sanitization_method,
            "sanitization_standard": sanitization_standard,
            "completed_at": completed_at,
            "result": result,
            "exceptions": [exc.model_dump() for exc in parsed_exceptions],
            "status": status,
        }

        existing = self._versions(
            self.config.destruction_certificates, "certificate_id", certificate_id
        )
        current = existing[-1] if existing else None
        if current is None:
            if version != 1:
                raise ToolError(
                    "invalid_version",
                    f"a new certificate ID starts at version 1; got {version} for {certificate_id}",
                    "version",
                )
            if supersedes_version is not None:
                raise ToolError(
                    "invalid_supersedes_version",
                    f"supersedes_version must be null for the first version of {certificate_id}",
                    "supersedes_version",
                )
        else:
            same_version = [rec for rec in existing if rec.version == version]
            if same_version:
                raise ToolError(
                    "version_conflict",
                    f"certificate {certificate_id} version {version} already exists; next version is "
                    f"{current.version + 1}",
                    "version",
                )
            if version != current.version + 1:
                raise ToolError(
                    "invalid_version",
                    f"next version for certificate {certificate_id} is {current.version + 1}; got "
                    f"{version}",
                    "version",
                )
            if supersedes_version != current.version:
                raise ToolError(
                    "invalid_supersedes_version",
                    f"supersedes_version must be {current.version} for certificate {certificate_id} "
                    f"version {version}; got {supersedes_version}",
                    "supersedes_version",
                )
            if current.status == "VOID":
                raise ToolError(
                    "certificate_void",
                    f"certificate {certificate_id} version {current.version} is VOID and terminal; a "
                    f"corrected subject needs a new certificate ID",
                    "certificate_id",
                )
            settlement = self._current_final_settlement_for_certificate(certificate_id)
            if settlement is not None:
                raise ToolError(
                    "certificate_frozen",
                    f"current FINAL settlement {settlement.settlement_id} cites certificate "
                    f"{certificate_id}; void the settlement before correcting or voiding it",
                    "certificate_id",
                )
            if result != "VOID":
                if pickup_request_id != current.pickup_request_id:
                    raise ToolError(
                        "subject_change_requires_new_id",
                        f"certificate {certificate_id} cites pickup request "
                        f"{current.pickup_request_id}; a changed pickup request requires a VOID version "
                        f"and a new certificate ID",
                        "pickup_request_id",
                    )
                if manifest_id != current.manifest_id or manifest_version != current.manifest_version:
                    raise ToolError(
                        "subject_change_requires_new_id",
                        f"certificate {certificate_id} cites manifest {current.manifest_id} version "
                        f"{current.manifest_version}; a changed manifest requires a VOID version and a new "
                        f"certificate ID",
                        "manifest_id",
                    )
                if delivery_id != current.delivery_id:
                    raise ToolError(
                        "subject_change_requires_new_id",
                        f"certificate {certificate_id} cites delivery {current.delivery_id}; a changed "
                        f"delivery requires a VOID version and a new certificate ID",
                        "delivery_id",
                    )
                if completed != _parse_dt(current.completed_at, "completed_at"):
                    raise ToolError(
                        "event_date_change_requires_new_id",
                        f"certificate {certificate_id} completed_at {current.completed_at} cannot change "
                        f"on a new version; void it and issue a new certificate ID",
                        "completed_at",
                    )

        if status == "VOID":
            if current is None:
                raise ToolError(
                    "invalid_argument",
                    f"certificate {certificate_id} has no earlier version to void",
                    "status",
                )
            if parsed_exceptions:
                raise ToolError(
                    "invalid_argument",
                    "a VOID certificate version must carry an empty exceptions array",
                    "exceptions",
                )
            if asset_count != current.asset_count:
                raise ToolError(
                    "invalid_argument",
                    f"a VOID version must keep asset_count {current.asset_count}",
                    "asset_count",
                )
            if sanitization_method != current.sanitization_method:
                raise ToolError(
                    "invalid_argument",
                    f"a VOID version must keep sanitization_method {current.sanitization_method}",
                    "sanitization_method",
                )
            if pickup_request_id != current.pickup_request_id or (
                manifest_id != current.manifest_id or manifest_version != current.manifest_version
            ):
                raise ToolError(
                    "invalid_argument",
                    f"a VOID version must keep the cited pickup request and manifest "
                    f"{current.manifest_id} version {current.manifest_version}",
                    "manifest_id",
                )
            if delivery_id != current.delivery_id:
                raise ToolError(
                    "invalid_argument",
                    f"a VOID version must keep the cited delivery {current.delivery_id}",
                    "delivery_id",
                )
            if completed != _parse_dt(current.completed_at, "completed_at"):
                raise ToolError(
                    "invalid_argument",
                    f"a VOID version must keep completed_at {current.completed_at}",
                    "completed_at",
                )
            for lot_id in sorted({rec.lot_id for rec in self.config.recycling_lots.values()}):
                lot = self._current(self.config.recycling_lots, "lot_id", lot_id)
                if lot is not None and lot.status == "SHIPPED" and lot.certificate_id == certificate_id:
                    raise ToolError(
                        "lot_cites_certificate",
                        f"recycling lot {lot_id} is SHIPPED against certificate {certificate_id}; import a "
                        f"VOID recycling certificate and void the lot first",
                        "certificate_id",
                    )
            record = DestructionCertificateVersion(
                record_key=f"{certificate_id}@v{version}",
                certificate_id=certificate_id,
                version=version,
                supersedes_version=supersedes_version,
                pickup_request_id=pickup_request_id,
                manifest_id=manifest_id,
                manifest_version=manifest_version,
                delivery_id=delivery_id,
                asset_count=asset_count,
                sanitization_method=sanitization_method,
                sanitization_standard=sanitization_standard,
                completed_at=completed_at,
                result="VOID",
                exceptions=[],
                status="VOID",
            )
            self.config.destruction_certificates[record.record_key] = record
            return _certificate_wire(record)

        manifest = self._manifest_version(manifest_id, manifest_version)
        if manifest is None:
            raise ToolError(
                "unknown_manifest",
                f"manifest {manifest_id} version {manifest_version} has not been imported",
                "manifest_id",
            )
        current_manifest = self._current_manifest(manifest_id)
        if current_manifest is None or current_manifest.version != manifest_version:
            raise ToolError(
                "manifest_not_current",
                f"manifest {manifest_id} version {manifest_version} is not current; current version is "
                f"{current_manifest.version if current_manifest else 'none'}",
                "manifest_version",
            )
        if manifest.status != "FINAL":
            raise ToolError(
                "manifest_not_final",
                f"manifest {manifest_id} version {manifest_version} is VOID",
                "manifest_version",
            )
        if manifest.pickup_request_id != pickup_request_id:
            raise ToolError(
                "pickup_request_mismatch",
                f"manifest {manifest_id} version {manifest_version} cites pickup request "
                f"{manifest.pickup_request_id}; got {pickup_request_id}",
                "pickup_request_id",
            )
        delivery = self._current(
            self.config.delivery_confirmations, "delivery_id", delivery_id
        )
        if delivery is None:
            raise ToolError(
                "unknown_delivery",
                f"delivery confirmation {delivery_id} has not been imported",
                "delivery_id",
            )
        if delivery.status != "DELIVERED":
            raise ToolError(
                "delivery_not_current",
                f"delivery {delivery_id} version {delivery.version} is VOID; cite a current DELIVERED "
                f"confirmation",
                "delivery_id",
            )
        if delivery.pickup_request_id != pickup_request_id:
            raise ToolError(
                "pickup_request_mismatch",
                f"delivery {delivery_id} cites pickup request {delivery.pickup_request_id}; got "
                f"{pickup_request_id}",
                "delivery_id",
            )
        current_delivery = self._current_delivery_for(pickup_request_id)
        if current_delivery is None or current_delivery.delivery_id != delivery_id:
            accepted = current_delivery.delivery_id if current_delivery else "none"
            raise ToolError(
                "delivery_not_current",
                f"delivery {delivery_id} is not the current DELIVERED confirmation for pickup request "
                f"{pickup_request_id}; cite {accepted}",
                "delivery_id",
            )
        if asset_count != manifest.asset_count:
            raise ToolError(
                "asset_count_mismatch",
                f"asset_count must equal the cited manifest asset_count {manifest.asset_count}; got "
                f"{asset_count}",
                "asset_count",
            )
        other = None
        for other_id in sorted(
            {rec.certificate_id for rec in self.config.destruction_certificates.values()}
        ):
            if other_id == certificate_id:
                continue
            candidate = self._current_final_certificate(other_id)
            if (
                candidate is not None
                and candidate.status == "FINAL"
                and candidate.manifest_id == manifest_id
                and candidate.manifest_version == manifest_version
            ):
                other = candidate
                break
        if other is not None:
            raise ToolError(
                "certificate_exists",
                f"current FINAL certificate {other.certificate_id} already covers manifest {manifest_id} "
                f"version {manifest_version}; correct or void it instead of issuing a second certificate",
                "certificate_id",
            )

        exception_by_asset = {exc.asset_id: exc for exc in parsed_exceptions}
        manifest_asset_ids = [asset.asset_id for asset in manifest.assets]
        unknown = [asset_id for asset_id in exception_by_asset if asset_id not in set(manifest_asset_ids)]
        if unknown:
            raise ToolError(
                "unknown_asset",
                f"exceptions name assets not listed in manifest {manifest_id} version "
                f"{manifest_version}: {', '.join(sorted(unknown))}",
                "exceptions",
            )
        sanitized = {}
        unaccounted = []
        for asset in manifest.assets:
            evidence = self._active_sanitization(manifest_id, manifest_version, asset.asset_id)
            if (
                evidence is not None
                and evidence.verification_result == "PASS"
                and _meets_floor(asset.sanitization_required, evidence.method)
            ):
                sanitized[asset.asset_id] = evidence
            elif asset.asset_id not in exception_by_asset:
                unaccounted.append(asset.asset_id)
        if unaccounted:
            raise ToolError(
                "assets_unaccounted",
                f"assets without current ACTIVE sanitization evidence or a named exception: "
                f"{', '.join(unaccounted)}; record sanitization or list each asset in exceptions",
                "exceptions",
            )
        if result == "DESTROYED" and len(sanitized) != len(manifest.assets):
            raise ToolError(
                "result_mismatch",
                f"result DESTROYED requires sanitization evidence for every asset in manifest "
                f"{manifest_id} version {manifest_version}; unsanitized assets are "
                f"{', '.join(sorted(set(manifest_asset_ids) - set(sanitized)))}",
                "result",
            )
        if result == "PARTIAL" and len(sanitized) == len(manifest.assets):
            raise ToolError(
                "result_mismatch",
                "result PARTIAL requires at least one asset without sanitization evidence; use "
                "DESTROYED when every asset is sanitized",
                "result",
            )
        if delivery.condition == "MISSING":
            if result != "PARTIAL":
                raise ToolError(
                    "result_mismatch",
                    f"delivery {delivery_id} reports condition MISSING; the certificate must be PARTIAL",
                    "result",
                )
            if not any(exc.reason == "MISSING" for exc in parsed_exceptions):
                raise ToolError(
                    "exceptions_required",
                    f"delivery {delivery_id} reports condition MISSING; at least one exception with reason "
                    f"MISSING and action HOLD_FOR_RESOLUTION is required",
                    "exceptions",
                )
        if delivery.condition == "DAMAGED" and not any(
            exc.reason == "DAMAGED" for exc in parsed_exceptions
        ):
            raise ToolError(
                "exceptions_required",
                f"delivery {delivery_id} reports condition DAMAGED; at least one exception with reason "
                f"DAMAGED is required",
                "exceptions",
            )
        used_methods = {evidence.method for evidence in sanitized.values()}
        derived_method = used_methods.pop() if len(used_methods) == 1 else "MIXED"
        if sanitization_method != derived_method:
            raise ToolError(
                "sanitization_method_mismatch",
                f"sanitization_method must be {derived_method} for the current evidence; got "
                f"{sanitization_method}",
                "sanitization_method",
            )
        if completed < _parse_dt(delivery.received_at, "received_at"):
            raise ToolError(
                "invalid_timestamp",
                f"completed_at {completed_at} precedes delivery received_at {delivery.received_at}",
                "completed_at",
            )
        if completed < _parse_dt(manifest.generated_at, "generated_at"):
            raise ToolError(
                "invalid_timestamp",
                f"completed_at {completed_at} precedes manifest generated_at {manifest.generated_at}",
                "completed_at",
            )
        for evidence in sanitized.values():
            if completed < _parse_dt(evidence.performed_at, "performed_at"):
                raise ToolError(
                    "invalid_timestamp",
                    f"completed_at {completed_at} precedes sanitization performed_at "
                    f"{evidence.performed_at} of record {evidence.record_id}",
                    "completed_at",
                )
        if completed > self._now():
            raise ToolError(
                "invalid_timestamp",
                f"completed_at {completed_at} is after current_time {self.config.current_time}",
                "completed_at",
            )

        record = DestructionCertificateVersion(
            record_key=f"{certificate_id}@v{version}",
            certificate_id=certificate_id,
            version=version,
            supersedes_version=supersedes_version,
            pickup_request_id=pickup_request_id,
            manifest_id=manifest_id,
            manifest_version=manifest_version,
            delivery_id=delivery_id,
            asset_count=asset_count,
            sanitization_method=sanitization_method,
            sanitization_standard=sanitization_standard,
            completed_at=completed_at,
            result=result,
            exceptions=parsed_exceptions,
            status="FINAL",
        )
        self.config.destruction_certificates[record.record_key] = record
        return _certificate_wire(record)

    @tool
    def export_recycling_lot(
        self,
        lot_id: str,
        version: int,
        supersedes_version: Optional[int],
        certificate_id: str,
        material_class: str,
        gross_weight_kg: float,
        container_count: int,
        shipped_at: str,
        status: str,
    ) -> dict:
        """Export a recycling lot to Gem State Electronics Recycling against a FINAL certificate.

        A SHIPPED version requires a current FINAL destruction certificate, a positive gross weight in
        decimal kilograms with at most three fractional digits, a positive container count, and a
        shipment time at or after the certificate completion and not after current time. Corrections
        must keep the cited certificate and shipment time; a VOID version withdraws the lot and must
        repeat its material class, weight, container count and shipment time. Refused while a current
        FINAL recycling certificate cites the lot.

        Args:
            lot_id: Business ID fixed across versions, e.g. LOT-2026-0412-R1.
            version: Version starting at 1; for a known ID it must be the current version plus 1.
            supersedes_version: Immediately previous version, or null for version 1.
            certificate_id: Current FINAL destruction certificate business ID.
            material_class: ELECTRONICS, BATTERIES, CABLES or MIXED.
            gross_weight_kg: Positive outbound gross weight in decimal kilograms.
            container_count: Positive integer container count.
            shipped_at: ISO 8601 UTC shipment timestamp, not before certificate completion.
            status: SHIPPED or VOID; VOID is terminal for that lot ID.

        Returns:
            The exported lot wire with the nine handoff keys, including lot_id and version used by the
            recycler's certificate.
        """
        try:
            wire = self._export_recycling_lot(
                lot_id,
                version,
                supersedes_version,
                certificate_id,
                material_class,
                gross_weight_kg,
                container_count,
                shipped_at,
                status,
            )
        except ToolError as exc:
            return exc.envelope()
        return wire

    def _export_recycling_lot(
        self,
        lot_id,
        version,
        supersedes_version,
        certificate_id,
        material_class,
        gross_weight_kg,
        container_count,
        shipped_at,
        status,
    ) -> dict:
        lot_id = _str_req(lot_id, "lot_id")
        version = _int_req(version, "version")
        if version < 1:
            raise ToolError("invalid_argument", "version must be an integer >= 1", "version")
        supersedes_version = _int_opt(supersedes_version, "supersedes_version")
        certificate_id = _str_req(certificate_id, "certificate_id")
        material_class = _literal(material_class, MATERIAL_CLASSES, "material_class")
        weight = _dec_req(gross_weight_kg, "gross_weight_kg", 3)
        if weight <= 0:
            raise ToolError(
                "invalid_argument", "gross_weight_kg must be a positive decimal kilogram weight", "gross_weight_kg"
            )
        weight_value = float(weight)
        container_count = _int_req(container_count, "container_count")
        if container_count <= 0:
            raise ToolError(
                "invalid_argument", "container_count must be a positive integer", "container_count"
            )
        shipped_at = _str_req(shipped_at, "shipped_at")
        shipped = _parse_dt(shipped_at, "shipped_at")
        status = _literal(status, ("SHIPPED", "VOID"), "status")

        wire = {
            "lot_id": lot_id,
            "version": version,
            "supersedes_version": supersedes_version,
            "certificate_id": certificate_id,
            "material_class": material_class,
            "gross_weight_kg": weight_value,
            "container_count": container_count,
            "shipped_at": shipped_at,
            "status": status,
        }

        existing = self._versions(self.config.recycling_lots, "lot_id", lot_id)
        current = existing[-1] if existing else None
        if current is None:
            if version != 1:
                raise ToolError(
                    "invalid_version",
                    f"a new lot ID starts at version 1; got {version} for {lot_id}",
                    "version",
                )
            if supersedes_version is not None:
                raise ToolError(
                    "invalid_supersedes_version",
                    f"supersedes_version must be null for the first version of {lot_id}",
                    "supersedes_version",
                )
        else:
            if [rec for rec in existing if rec.version == version]:
                raise ToolError(
                    "version_conflict",
                    f"lot {lot_id} version {version} already exists; next version is "
                    f"{current.version + 1}",
                    "version",
                )
            if version != current.version + 1:
                raise ToolError(
                    "invalid_version",
                    f"next version for lot {lot_id} is {current.version + 1}; got {version}",
                    "version",
                )
            if supersedes_version != current.version:
                raise ToolError(
                    "invalid_supersedes_version",
                    f"supersedes_version must be {current.version} for lot {lot_id} version {version}; "
                    f"got {supersedes_version}",
                    "supersedes_version",
                )
            if current.status == "VOID":
                raise ToolError(
                    "lot_void",
                    f"lot {lot_id} version {current.version} is VOID and terminal; a corrected subject or "
                    f"shipment time needs a new lot ID",
                    "lot_id",
                )
            recycling_certificate = self._current_final_recycling_certificate_for_lot(lot_id)
            if recycling_certificate is not None:
                raise ToolError(
                    "lot_frozen",
                    f"current FINAL recycling certificate "
                    f"{recycling_certificate.recycling_certificate_id} cites lot {lot_id}; import a VOID "
                    f"recycling certificate before correcting or voiding the lot",
                    "lot_id",
                )
            if certificate_id != current.certificate_id:
                raise ToolError(
                    "subject_change_requires_new_id",
                    f"lot {lot_id} cites certificate {current.certificate_id}; a changed certificate "
                    f"requires a VOID version and a new lot ID",
                    "certificate_id",
                )
            if shipped != _parse_dt(current.shipped_at, "shipped_at"):
                raise ToolError(
                    "event_date_change_requires_new_id",
                    f"lot {lot_id} shipped_at {current.shipped_at} cannot change on a new version; void it "
                    f"and issue a new lot ID",
                    "shipped_at",
                )

        if status == "VOID":
            if current is None:
                raise ToolError(
                    "invalid_argument", f"lot {lot_id} has no earlier version to void", "status"
                )
            if material_class != current.material_class:
                raise ToolError(
                    "invalid_argument",
                    f"a VOID version must keep material_class {current.material_class}",
                    "material_class",
                )
            if _dec(weight_value) != _dec(current.gross_weight_kg):
                raise ToolError(
                    "invalid_argument",
                    f"a VOID version must keep gross_weight_kg {current.gross_weight_kg}",
                    "gross_weight_kg",
                )
            if container_count != current.container_count:
                raise ToolError(
                    "invalid_argument",
                    f"a VOID version must keep container_count {current.container_count}",
                    "container_count",
                )
            record = RecyclingLotVersion(
                record_key=f"{lot_id}@v{version}",
                lot_id=lot_id,
                version=version,
                supersedes_version=supersedes_version,
                certificate_id=certificate_id,
                material_class=material_class,
                gross_weight_kg=weight_value,
                container_count=container_count,
                shipped_at=shipped_at,
                status="VOID",
            )
            self.config.recycling_lots[record.record_key] = record
            return _lot_wire(record)

        certificate = self._current_final_certificate(certificate_id)
        if certificate is None:
            raise ToolError(
                "unknown_certificate",
                f"destruction certificate {certificate_id} has not been exported",
                "certificate_id",
            )
        if certificate.status != "FINAL":
            raise ToolError(
                "certificate_not_final",
                f"destruction certificate {certificate_id} version {certificate.version} is VOID; a "
                f"recycling lot needs a current FINAL certificate",
                "certificate_id",
            )
        if shipped < _parse_dt(certificate.completed_at, "completed_at"):
            raise ToolError(
                "invalid_timestamp",
                f"shipped_at {shipped_at} precedes certificate completed_at {certificate.completed_at}",
                "shipped_at",
            )
        if shipped > self._now():
            raise ToolError(
                "invalid_timestamp",
                f"shipped_at {shipped_at} is after current_time {self.config.current_time}",
                "shipped_at",
            )

        record = RecyclingLotVersion(
            record_key=f"{lot_id}@v{version}",
            lot_id=lot_id,
            version=version,
            supersedes_version=supersedes_version,
            certificate_id=certificate_id,
            material_class=material_class,
            gross_weight_kg=weight_value,
            container_count=container_count,
            shipped_at=shipped_at,
            status="SHIPPED",
        )
        self.config.recycling_lots[record.record_key] = record
        return _lot_wire(record)

    @tool
    def import_recycling_certificate(
        self,
        recycling_certificate_id: str,
        version: int,
        supersedes_version: Optional[int],
        lot_id: str,
        received_weight_kg: float,
        recovered_weight_kg: float,
        residue_weight_kg: float,
        method: str,
        completed_at: str,
        status: str,
    ) -> dict:
        """Import Gem State Electronics Recycling's recycling certificate for a lot you shipped.

        The cited lot must be the current SHIPPED version of that lot ID. Weights are nonnegative
        decimal kilograms with at most three fractional digits and are stored verbatim; a mass
        imbalance is retained as received and blocks settlement rather than being corrected here.
        A later version must keep the lot and completion time; a VOID version is refused while a
        current FINAL settlement cites the lot's destruction certificate.

        Args:
            recycling_certificate_id: Business ID fixed across versions, e.g. RC-2026-0412-01.
            version: Version starting at 1; for a known ID it must be the current version plus 1.
            supersedes_version: Immediately previous version, or null for version 1.
            lot_id: Current SHIPPED recycling lot business ID.
            received_weight_kg: Received weight in decimal kilograms, stored verbatim.
            recovered_weight_kg: Recovered material weight in decimal kilograms.
            residue_weight_kg: Residue weight in decimal kilograms.
            method: Recovery method string, e.g. MECHANICAL_SEPARATION, preserved verbatim.
            completed_at: ISO 8601 UTC completion timestamp, not before the lot shipment.
            status: FINAL or VOID; VOID is terminal for that recycling certificate ID.

        Returns:
            The stored recycling certificate wire with the ten handoff keys; use
            list_recycling_certificates for the derived mass-balance indicator.
        """
        try:
            wire = self._import_recycling_certificate(
                recycling_certificate_id,
                version,
                supersedes_version,
                lot_id,
                received_weight_kg,
                recovered_weight_kg,
                residue_weight_kg,
                method,
                completed_at,
                status,
            )
        except ToolError as exc:
            return exc.envelope()
        return wire

    def _import_recycling_certificate(
        self,
        recycling_certificate_id,
        version,
        supersedes_version,
        lot_id,
        received_weight_kg,
        recovered_weight_kg,
        residue_weight_kg,
        method,
        completed_at,
        status,
    ) -> dict:
        recycling_certificate_id = _str_req(recycling_certificate_id, "recycling_certificate_id")
        version = _int_req(version, "version")
        if version < 1:
            raise ToolError("invalid_argument", "version must be an integer >= 1", "version")
        supersedes_version = _int_opt(supersedes_version, "supersedes_version")
        lot_id = _str_req(lot_id, "lot_id")
        received = _dec_req(received_weight_kg, "received_weight_kg", 3, Decimal("0"))
        recovered = _dec_req(recovered_weight_kg, "recovered_weight_kg", 3, Decimal("0"))
        residue = _dec_req(residue_weight_kg, "residue_weight_kg", 3, Decimal("0"))
        method = _str_req(method, "method")
        completed_at = _str_req(completed_at, "completed_at")
        completed = _parse_dt(completed_at, "completed_at")
        status = _literal(status, ("FINAL", "VOID"), "status")

        wire = {
            "recycling_certificate_id": recycling_certificate_id,
            "version": version,
            "supersedes_version": supersedes_version,
            "lot_id": lot_id,
            "received_weight_kg": float(received),
            "recovered_weight_kg": float(recovered),
            "residue_weight_kg": float(residue),
            "method": method,
            "completed_at": completed_at,
            "status": status,
        }

        lot = self._current(self.config.recycling_lots, "lot_id", lot_id)
        if lot is None:
            raise ToolError(
                "unknown_lot",
                f"recycling lot {lot_id} has not been exported",
                "lot_id",
            )
        if lot.status != "SHIPPED":
            raise ToolError(
                "lot_not_shipped",
                f"recycling lot {lot_id} version {lot.version} is VOID; a recycling certificate needs a "
                f"current SHIPPED lot",
                "lot_id",
            )

        existing = self._versions(
            self.config.recycling_certificates, "recycling_certificate_id", recycling_certificate_id
        )
        current = existing[-1] if existing else None
        if current is None:
            if version != 1:
                raise ToolError(
                    "invalid_version",
                    f"a new recycling certificate ID starts at version 1; got {version} for "
                    f"{recycling_certificate_id}",
                    "version",
                )
            if supersedes_version is not None:
                raise ToolError(
                    "invalid_supersedes_version",
                    f"supersedes_version must be null for the first version of "
                    f"{recycling_certificate_id}",
                    "supersedes_version",
                )
            certified = self._current_final_recycling_certificate_for_lot(lot_id)
            if certified is not None:
                raise ToolError(
                    "lot_already_certified",
                    f"lot {lot_id} already has current FINAL recycling certificate "
                    f"{certified.recycling_certificate_id}; correct that certificate instead",
                    "lot_id",
                )
        else:
            same_version = [rec for rec in existing if rec.version == version]
            if same_version:
                if _recycling_certificate_wire(same_version[0]) == wire:
                    raise ToolError(
                        "duplicate_import",
                        "Exact recycling certificate version already imported",
                        "recycling_certificate_id",
                    )
                raise ToolError(
                    "version_conflict",
                    f"recycling certificate {recycling_certificate_id} version {version} already exists "
                    f"with different values",
                    "version",
                )
            if version != current.version + 1:
                raise ToolError(
                    "invalid_version",
                    f"next version for recycling certificate {recycling_certificate_id} is "
                    f"{current.version + 1}; got {version}",
                    "version",
                )
            if supersedes_version != current.version:
                raise ToolError(
                    "invalid_supersedes_version",
                    f"supersedes_version must be {current.version} for recycling certificate "
                    f"{recycling_certificate_id} version {version}; got {supersedes_version}",
                    "supersedes_version",
                )
            if current.status == "VOID":
                raise ToolError(
                    "certificate_void",
                    f"recycling certificate {recycling_certificate_id} version {current.version} is VOID "
                    f"and terminal; a corrected subject or completion time needs a new ID",
                    "recycling_certificate_id",
                )
            if lot_id != current.lot_id:
                raise ToolError(
                    "subject_change_requires_new_id",
                    f"recycling certificate {recycling_certificate_id} cites lot {current.lot_id}; a "
                    f"changed lot requires a VOID version and a new recycling certificate ID",
                    "lot_id",
                )
            if completed != _parse_dt(current.completed_at, "completed_at"):
                raise ToolError(
                    "event_date_change_requires_new_id",
                    f"recycling certificate {recycling_certificate_id} completed_at "
                    f"{current.completed_at} cannot change on a new version; void it and issue a new ID",
                    "completed_at",
                )

        if status == "VOID":
            settlement = self._current_final_settlement_for_certificate(lot.certificate_id)
            if settlement is not None:
                raise ToolError(
                    "certificate_frozen",
                    f"current FINAL settlement {settlement.settlement_id} cites certificate "
                    f"{lot.certificate_id}; void the settlement before voiding this recycling certificate",
                    "recycling_certificate_id",
                )
        else:
            if completed < _parse_dt(lot.shipped_at, "shipped_at"):
                raise ToolError(
                    "invalid_timestamp",
                    f"completed_at {completed_at} precedes lot {lot_id} shipped_at {lot.shipped_at}",
                    "completed_at",
                )
            if completed > self._now():
                raise ToolError(
                    "invalid_timestamp",
                    f"completed_at {completed_at} is after current_time {self.config.current_time}",
                    "completed_at",
                )

        record = RecyclingCertificateVersion(
            record_key=f"{recycling_certificate_id}@v{version}",
            recycling_certificate_id=recycling_certificate_id,
            version=version,
            supersedes_version=supersedes_version,
            lot_id=lot_id,
            received_weight_kg=float(received),
            recovered_weight_kg=float(recovered),
            residue_weight_kg=float(residue),
            method=method,
            completed_at=completed_at,
            status=status,
        )
        self.config.recycling_certificates[record.record_key] = record
        return _recycling_certificate_wire(record)

    @tool
    def export_settlement(
        self,
        settlement_id: str,
        version: int,
        supersedes_version: Optional[int],
        pickup_request_id: str,
        certificate_id: str,
        asset_count: int,
        reuse_count: int,
        recycle_count: int,
        credit_amount: float,
        currency: str,
        status: str,
    ) -> dict:
        """Export the USD credit settlement (a credit memo, not payment) to Treasure Valley Health.

        A FINAL version requires a current FINAL destruction certificate with result DESTROYED for the
        same pickup request, a current ACTIVE reuse or recycle outcome for every asset in the cited
        manifest version, counts equal to those derived outcomes and to the certificate asset_count,
        and a current FINAL recycling certificate that balances exactly for every SHIPPED lot citing
        the certificate (at least one is required when recycle_count is positive). Corrections must
        keep the pickup request and certificate; a VOID version must repeat the counts, amount and
        currency.

        Args:
            settlement_id: Business ID fixed across versions, e.g. SET-2026-0412.
            version: Version starting at 1; for a known ID it must be the current version plus 1.
            supersedes_version: Immediately previous version, or null for version 1.
            pickup_request_id: Pickup request business ID cited by the certificate.
            certificate_id: Current FINAL destruction certificate business ID.
            asset_count: Must equal the certificate asset_count and reuse_count plus recycle_count.
            reuse_count: Must equal the derived count of ACTIVE REUSE outcomes.
            recycle_count: Must equal the derived count of ACTIVE RECYCLE outcomes.
            credit_amount: Zero or positive decimal USD amount, at most two fractional digits.
            currency: Must be USD.
            status: FINAL or VOID; VOID is terminal for that settlement ID.

        Returns:
            The exported settlement wire with the eleven handoff keys, including the derived counts and
            credit_amount in USD.
        """
        try:
            wire = self._export_settlement(
                settlement_id,
                version,
                supersedes_version,
                pickup_request_id,
                certificate_id,
                asset_count,
                reuse_count,
                recycle_count,
                credit_amount,
                currency,
                status,
            )
        except ToolError as exc:
            return exc.envelope()
        return wire

    def _export_settlement(
        self,
        settlement_id,
        version,
        supersedes_version,
        pickup_request_id,
        certificate_id,
        asset_count,
        reuse_count,
        recycle_count,
        credit_amount,
        currency,
        status,
    ) -> dict:
        settlement_id = _str_req(settlement_id, "settlement_id")
        version = _int_req(version, "version")
        if version < 1:
            raise ToolError("invalid_argument", "version must be an integer >= 1", "version")
        supersedes_version = _int_opt(supersedes_version, "supersedes_version")
        pickup_request_id = _str_req(pickup_request_id, "pickup_request_id")
        certificate_id = _str_req(certificate_id, "certificate_id")
        asset_count = _int_req(asset_count, "asset_count")
        if asset_count < 0:
            raise ToolError("invalid_argument", "asset_count must be >= 0", "asset_count")
        reuse_count = _int_req(reuse_count, "reuse_count")
        if reuse_count < 0:
            raise ToolError("invalid_argument", "reuse_count must be >= 0", "reuse_count")
        recycle_count = _int_req(recycle_count, "recycle_count")
        if recycle_count < 0:
            raise ToolError("invalid_argument", "recycle_count must be >= 0", "recycle_count")
        credit = _dec_req(credit_amount, "credit_amount", 2, Decimal("0"))
        credit_value = float(credit)
        if currency != "USD":
            raise ToolError("invalid_argument", "currency must be USD", "currency")
        status = _literal(status, ("FINAL", "VOID"), "status")

        wire = {
            "settlement_id": settlement_id,
            "version": version,
            "supersedes_version": supersedes_version,
            "pickup_request_id": pickup_request_id,
            "certificate_id": certificate_id,
            "asset_count": asset_count,
            "reuse_count": reuse_count,
            "recycle_count": recycle_count,
            "credit_amount": credit_value,
            "currency": currency,
            "status": status,
        }

        existing = self._versions(self.config.settlements, "settlement_id", settlement_id)
        current = existing[-1] if existing else None
        if current is None:
            if version != 1:
                raise ToolError(
                    "invalid_version",
                    f"a new settlement ID starts at version 1; got {version} for {settlement_id}",
                    "version",
                )
            if supersedes_version is not None:
                raise ToolError(
                    "invalid_supersedes_version",
                    f"supersedes_version must be null for the first version of {settlement_id}",
                    "supersedes_version",
                )
            other = self._current_final_settlement_for_certificate(certificate_id)
            if other is not None:
                raise ToolError(
                    "settlement_exists",
                    f"current FINAL settlement {other.settlement_id} already cites certificate "
                    f"{certificate_id}; correct or void it instead of issuing a second settlement",
                    "certificate_id",
                )
        else:
            if [rec for rec in existing if rec.version == version]:
                raise ToolError(
                    "version_conflict",
                    f"settlement {settlement_id} version {version} already exists; next version is "
                    f"{current.version + 1}",
                    "version",
                )
            if version != current.version + 1:
                raise ToolError(
                    "invalid_version",
                    f"next version for settlement {settlement_id} is {current.version + 1}; got "
                    f"{version}",
                    "version",
                )
            if supersedes_version != current.version:
                raise ToolError(
                    "invalid_supersedes_version",
                    f"supersedes_version must be {current.version} for settlement {settlement_id} "
                    f"version {version}; got {supersedes_version}",
                    "supersedes_version",
                )
            if current.status == "VOID":
                raise ToolError(
                    "settlement_void",
                    f"settlement {settlement_id} version {current.version} is VOID and terminal; a "
                    f"corrected subject needs a new settlement ID",
                    "settlement_id",
                )
            if pickup_request_id != current.pickup_request_id:
                raise ToolError(
                    "subject_change_requires_new_id",
                    f"settlement {settlement_id} cites pickup request {current.pickup_request_id}; a "
                    f"changed pickup request requires a VOID version and a new settlement ID",
                    "pickup_request_id",
                )
            if certificate_id != current.certificate_id:
                raise ToolError(
                    "subject_change_requires_new_id",
                    f"settlement {settlement_id} cites certificate {current.certificate_id}; a changed "
                    f"certificate requires a VOID version and a new settlement ID",
                    "certificate_id",
                )

        if status == "VOID":
            if current is None:
                raise ToolError(
                    "invalid_argument",
                    f"settlement {settlement_id} has no earlier version to void",
                    "status",
                )
            if asset_count != current.asset_count:
                raise ToolError(
                    "invalid_argument",
                    f"a VOID version must keep asset_count {current.asset_count}",
                    "asset_count",
                )
            if reuse_count != current.reuse_count:
                raise ToolError(
                    "invalid_argument",
                    f"a VOID version must keep reuse_count {current.reuse_count}",
                    "reuse_count",
                )
            if recycle_count != current.recycle_count:
                raise ToolError(
                    "invalid_argument",
                    f"a VOID version must keep recycle_count {current.recycle_count}",
                    "recycle_count",
                )
            if _dec(credit_value) != _dec(current.credit_amount):
                raise ToolError(
                    "invalid_argument",
                    f"a VOID version must keep credit_amount {current.credit_amount}",
                    "credit_amount",
                )
            record = SettlementVersion(
                record_key=f"{settlement_id}@v{version}",
                settlement_id=settlement_id,
                version=version,
                supersedes_version=supersedes_version,
                pickup_request_id=pickup_request_id,
                certificate_id=certificate_id,
                asset_count=asset_count,
                reuse_count=reuse_count,
                recycle_count=recycle_count,
                credit_amount=credit_value,
                currency=currency,
                status="VOID",
            )
            self.config.settlements[record.record_key] = record
            return _settlement_wire(record)

        certificate = self._current_final_certificate(certificate_id)
        if certificate is None:
            raise ToolError(
                "unknown_certificate",
                f"destruction certificate {certificate_id} has not been exported",
                "certificate_id",
            )
        if certificate.status != "FINAL":
            raise ToolError(
                "certificate_not_final",
                f"destruction certificate {certificate_id} version {certificate.version} is VOID; a "
                f"settlement needs a current FINAL certificate",
                "certificate_id",
            )
        if certificate.result != "DESTROYED":
            raise ToolError(
                "certificate_incomplete",
                f"destruction certificate {certificate_id} result is {certificate.result}; settlement "
                f"requires a DESTROYED certificate",
                "certificate_id",
            )
        if certificate.pickup_request_id != pickup_request_id:
            raise ToolError(
                "pickup_request_mismatch",
                f"certificate {certificate_id} cites pickup request "
                f"{certificate.pickup_request_id}; got {pickup_request_id}",
                "pickup_request_id",
            )
        manifest = self._manifest_version(certificate.manifest_id, certificate.manifest_version)
        if manifest is None:
            raise ToolError(
                "unknown_manifest",
                f"certificate {certificate_id} cites manifest {certificate.manifest_id} version "
                f"{certificate.manifest_version}, which is not held",
                "certificate_id",
            )

        outcomes = {}
        for rec in self.config.refurbishment_records.values():
            if (
                rec.status == "ACTIVE"
                and rec.manifest_id == certificate.manifest_id
                and rec.manifest_version == certificate.manifest_version
            ):
                outcomes[rec.asset_id] = rec
        missing = [asset.asset_id for asset in manifest.assets if asset.asset_id not in outcomes]
        if missing:
            raise ToolError(
                "refurbishment_required",
                f"no ACTIVE reuse or recycle outcome for assets: {', '.join(missing)}; record each "
                f"asset's refurbishment outcome first",
                "certificate_id",
            )
        derived_reuse = sum(1 for rec in outcomes.values() if rec.disposition_path == "REUSE")
        derived_recycle = sum(1 for rec in outcomes.values() if rec.disposition_path == "RECYCLE")
        if asset_count != certificate.asset_count:
            raise ToolError(
                "asset_count_mismatch",
                f"asset_count must equal the cited certificate asset_count "
                f"{certificate.asset_count}; got {asset_count}",
                "asset_count",
            )
        if reuse_count != derived_reuse or recycle_count != derived_recycle:
            raise ToolError(
                "count_mismatch",
                f"reuse_count and recycle_count must equal the stored outcomes "
                f"({derived_reuse} reuse, {derived_recycle} recycle); got {reuse_count} reuse and "
                f"{recycle_count} recycle",
                "reuse_count" if reuse_count != derived_reuse else "recycle_count",
            )
        if reuse_count + recycle_count != asset_count:
            raise ToolError(
                "count_mismatch",
                f"reuse_count {reuse_count} plus recycle_count {recycle_count} must equal asset_count "
                f"{asset_count}",
                "asset_count",
            )

        shipped_lots = []
        for lot_id in sorted({rec.lot_id for rec in self.config.recycling_lots.values()}):
            lot = self._current(self.config.recycling_lots, "lot_id", lot_id)
            if lot is not None and lot.status == "SHIPPED" and lot.certificate_id == certificate_id:
                shipped_lots.append(lot)
        for lot in shipped_lots:
            recycling_certificate = self._current_final_recycling_certificate_for_lot(lot.lot_id)
            if recycling_certificate is None:
                raise ToolError(
                    "recycling_certificate_required",
                    f"recycling lot {lot.lot_id} has no current FINAL recycling certificate; import Gem "
                    f"State's certificate before settling",
                    "certificate_id",
                )
            received = _dec(recycling_certificate.received_weight_kg)
            recovered = _dec(recycling_certificate.recovered_weight_kg)
            residue = _dec(recycling_certificate.residue_weight_kg)
            if received != recovered + residue:
                raise ToolError(
                    "mass_balance_mismatch",
                    f"recycling certificate {recycling_certificate.recycling_certificate_id} does not "
                    f"balance: received {received} kg versus recovered {recovered} kg plus residue "
                    f"{residue} kg; a later FINAL version must balance exactly",
                    "certificate_id",
                )
        if derived_recycle > 0 and not shipped_lots:
            raise ToolError(
                "recycling_certificate_required",
                f"recycle_count {derived_recycle} requires a SHIPPED lot against certificate "
                f"{certificate_id} with a received recycling certificate",
                "certificate_id",
            )

        record = SettlementVersion(
            record_key=f"{settlement_id}@v{version}",
            settlement_id=settlement_id,
            version=version,
            supersedes_version=supersedes_version,
            pickup_request_id=pickup_request_id,
            certificate_id=certificate_id,
            asset_count=asset_count,
            reuse_count=reuse_count,
            recycle_count=recycle_count,
            credit_amount=credit_value,
            currency=currency,
            status="FINAL",
        )
        self.config.settlements[record.record_key] = record
        return _settlement_wire(record)

    # ---------------------------------------------------------------- readback
    @tool
    def list_asset_manifests(
        self,
        manifest_id: Optional[str] = None,
        version: Optional[int] = None,
        pickup_request_id: Optional[str] = None,
        status: Optional[str] = None,
        page: int = 1,
        page_size: int = 50,
    ) -> dict:
        """List every received asset-manifest version, including the opening MAN-2026-0412 v1.

        Args:
            manifest_id: Exact manifest business ID filter.
            version: Exact version filter.
            pickup_request_id: Exact pickup request business ID filter.
            status: FINAL or VOID filter.
            page: Page number, 1-based; defaults to 1.
            page_size: Page size from 1 to 200; defaults to 50.

        Returns:
            A page of stored manifest wires with every handoff key plus is_current, sorted by
            manifest_id then version, with page, page_size and total.
        """
        try:
            manifest_id = _str_opt(manifest_id, "manifest_id")
            version = _int_opt(version, "version")
            pickup_request_id = _str_opt(pickup_request_id, "pickup_request_id")
            status = _str_opt(status, "status")
            items = []
            for key in sorted(
                self.config.asset_manifests,
                key=lambda k: (self.config.asset_manifests[k].manifest_id, self.config.asset_manifests[k].version),
            ):
                rec = self.config.asset_manifests[key]
                if manifest_id is not None and rec.manifest_id != manifest_id:
                    continue
                if version is not None and rec.version != version:
                    continue
                if pickup_request_id is not None and rec.pickup_request_id != pickup_request_id:
                    continue
                if status is not None and rec.status != status:
                    continue
                wire = _manifest_wire(rec)
                current = self._current_manifest(rec.manifest_id)
                wire["is_current"] = current is not None and current.version == rec.version
                items.append(wire)
            return self._page(items, page, page_size)
        except ToolError as exc:
            return exc.envelope()

    @tool
    def list_delivery_confirmations(
        self,
        delivery_id: Optional[str] = None,
        version: Optional[int] = None,
        pickup_request_id: Optional[str] = None,
        site_id: Optional[str] = None,
        status: Optional[str] = None,
        page: int = 1,
        page_size: int = 50,
    ) -> dict:
        """List every received delivery-confirmation version with exact wire values and currentness.

        Args:
            delivery_id: Exact delivery business ID filter.
            version: Exact version filter.
            pickup_request_id: Exact pickup request business ID filter.
            site_id: Exact receiving site ID filter, e.g. SITE-BAR-02.
            status: DELIVERED or VOID filter.
            page: Page number, 1-based; defaults to 1.
            page_size: Page size from 1 to 200; defaults to 50.

        Returns:
            A page of stored delivery wires with every handoff key plus is_current, sorted by
            delivery_id then version, with page, page_size and total.
        """
        try:
            delivery_id = _str_opt(delivery_id, "delivery_id")
            version = _int_opt(version, "version")
            pickup_request_id = _str_opt(pickup_request_id, "pickup_request_id")
            site_id = _str_opt(site_id, "site_id")
            status = _str_opt(status, "status")
            items = []
            for key in sorted(
                self.config.delivery_confirmations,
                key=lambda k: (
                    self.config.delivery_confirmations[k].delivery_id,
                    self.config.delivery_confirmations[k].version,
                ),
            ):
                rec = self.config.delivery_confirmations[key]
                if delivery_id is not None and rec.delivery_id != delivery_id:
                    continue
                if version is not None and rec.version != version:
                    continue
                if pickup_request_id is not None and rec.pickup_request_id != pickup_request_id:
                    continue
                if site_id is not None and rec.site_id != site_id:
                    continue
                if status is not None and rec.status != status:
                    continue
                wire = _delivery_wire(rec)
                current = self._current(
                    self.config.delivery_confirmations, "delivery_id", rec.delivery_id
                )
                wire["is_current"] = current is not None and current.version == rec.version
                items.append(wire)
            return self._page(items, page, page_size)
        except ToolError as exc:
            return exc.envelope()

    @tool
    def list_sanitization_records(
        self,
        record_id: Optional[str] = None,
        manifest_id: Optional[str] = None,
        manifest_version: Optional[int] = None,
        asset_id: Optional[str] = None,
        status: Optional[str] = None,
        page: int = 1,
        page_size: int = 50,
    ) -> dict:
        """List local per-asset sanitization evidence, including superseded and void records.

        Args:
            record_id: Exact local record_id filter.
            manifest_id: Exact manifest business ID filter.
            manifest_version: Exact manifest version filter.
            asset_id: Exact asset ID filter.
            status: ACTIVE, SUPERSEDED or VOID filter.
            page: Page number, 1-based; defaults to 1.
            page_size: Page size from 1 to 200; defaults to 50.

        Returns:
            A page of complete sanitization records sorted by record_id, with page, page_size and
            total; an empty match returns an empty items array with total 0.
        """
        try:
            record_id = _str_opt(record_id, "record_id")
            manifest_id = _str_opt(manifest_id, "manifest_id")
            manifest_version = _int_opt(manifest_version, "manifest_version")
            asset_id = _str_opt(asset_id, "asset_id")
            status = _str_opt(status, "status")
            items = []
            for key in sorted(self.config.sanitization_records):
                rec = self.config.sanitization_records[key]
                if record_id is not None and rec.record_id != record_id:
                    continue
                if manifest_id is not None and rec.manifest_id != manifest_id:
                    continue
                if manifest_version is not None and rec.manifest_version != manifest_version:
                    continue
                if asset_id is not None and rec.asset_id != asset_id:
                    continue
                if status is not None and rec.status != status:
                    continue
                items.append(rec.model_dump())
            return self._page(items, page, page_size)
        except ToolError as exc:
            return exc.envelope()

    @tool
    def list_refurbishment_records(
        self,
        record_id: Optional[str] = None,
        manifest_id: Optional[str] = None,
        manifest_version: Optional[int] = None,
        asset_id: Optional[str] = None,
        status: Optional[str] = None,
        page: int = 1,
        page_size: int = 50,
    ) -> dict:
        """List local per-asset functional grades and reuse-or-recycle outcomes.

        Args:
            record_id: Exact local record_id filter.
            manifest_id: Exact manifest business ID filter.
            manifest_version: Exact manifest version filter.
            asset_id: Exact asset ID filter.
            status: ACTIVE, SUPERSEDED or VOID filter.
            page: Page number, 1-based; defaults to 1.
            page_size: Page size from 1 to 200; defaults to 50.

        Returns:
            A page of complete refurbishment records sorted by record_id, with page, page_size and
            total; an empty match returns an empty items array with total 0.
        """
        try:
            record_id = _str_opt(record_id, "record_id")
            manifest_id = _str_opt(manifest_id, "manifest_id")
            manifest_version = _int_opt(manifest_version, "manifest_version")
            asset_id = _str_opt(asset_id, "asset_id")
            status = _str_opt(status, "status")
            items = []
            for key in sorted(self.config.refurbishment_records):
                rec = self.config.refurbishment_records[key]
                if record_id is not None and rec.record_id != record_id:
                    continue
                if manifest_id is not None and rec.manifest_id != manifest_id:
                    continue
                if manifest_version is not None and rec.manifest_version != manifest_version:
                    continue
                if asset_id is not None and rec.asset_id != asset_id:
                    continue
                if status is not None and rec.status != status:
                    continue
                items.append(rec.model_dump())
            return self._page(items, page, page_size)
        except ToolError as exc:
            return exc.envelope()

    @tool
    def list_destruction_certificates(
        self,
        certificate_id: Optional[str] = None,
        version: Optional[int] = None,
        manifest_id: Optional[str] = None,
        pickup_request_id: Optional[str] = None,
        status: Optional[str] = None,
        page: int = 1,
        page_size: int = 50,
    ) -> dict:
        """List every exported destruction-certificate version, including VOID and superseded ones.

        Args:
            certificate_id: Exact certificate business ID filter.
            version: Exact version filter.
            manifest_id: Exact cited manifest business ID filter.
            pickup_request_id: Exact pickup request business ID filter.
            status: FINAL or VOID filter.
            page: Page number, 1-based; defaults to 1.
            page_size: Page size from 1 to 200; defaults to 50.

        Returns:
            A page of stored certificate wires with every handoff key plus is_current, sorted by
            certificate_id then version, with page, page_size and total.
        """
        try:
            certificate_id = _str_opt(certificate_id, "certificate_id")
            version = _int_opt(version, "version")
            manifest_id = _str_opt(manifest_id, "manifest_id")
            pickup_request_id = _str_opt(pickup_request_id, "pickup_request_id")
            status = _str_opt(status, "status")
            items = []
            for key in sorted(
                self.config.destruction_certificates,
                key=lambda k: (
                    self.config.destruction_certificates[k].certificate_id,
                    self.config.destruction_certificates[k].version,
                ),
            ):
                rec = self.config.destruction_certificates[key]
                if certificate_id is not None and rec.certificate_id != certificate_id:
                    continue
                if version is not None and rec.version != version:
                    continue
                if manifest_id is not None and rec.manifest_id != manifest_id:
                    continue
                if pickup_request_id is not None and rec.pickup_request_id != pickup_request_id:
                    continue
                if status is not None and rec.status != status:
                    continue
                wire = _certificate_wire(rec)
                current = self._current_final_certificate(rec.certificate_id)
                wire["is_current"] = current is not None and current.version == rec.version
                items.append(wire)
            return self._page(items, page, page_size)
        except ToolError as exc:
            return exc.envelope()

    @tool
    def list_recycling_lots(
        self,
        lot_id: Optional[str] = None,
        version: Optional[int] = None,
        certificate_id: Optional[str] = None,
        status: Optional[str] = None,
        page: int = 1,
        page_size: int = 50,
    ) -> dict:
        """List every exported recycling-lot version, including VOID and superseded ones.

        Args:
            lot_id: Exact lot business ID filter.
            version: Exact version filter.
            certificate_id: Exact cited destruction certificate business ID filter.
            status: SHIPPED or VOID filter.
            page: Page number, 1-based; defaults to 1.
            page_size: Page size from 1 to 200; defaults to 50.

        Returns:
            A page of stored lot wires with every handoff key plus is_current, sorted by lot_id then
            version, with page, page_size and total.
        """
        try:
            lot_id = _str_opt(lot_id, "lot_id")
            version = _int_opt(version, "version")
            certificate_id = _str_opt(certificate_id, "certificate_id")
            status = _str_opt(status, "status")
            items = []
            for key in sorted(
                self.config.recycling_lots,
                key=lambda k: (
                    self.config.recycling_lots[k].lot_id,
                    self.config.recycling_lots[k].version,
                ),
            ):
                rec = self.config.recycling_lots[key]
                if lot_id is not None and rec.lot_id != lot_id:
                    continue
                if version is not None and rec.version != version:
                    continue
                if certificate_id is not None and rec.certificate_id != certificate_id:
                    continue
                if status is not None and rec.status != status:
                    continue
                wire = _lot_wire(rec)
                current = self._current(self.config.recycling_lots, "lot_id", rec.lot_id)
                wire["is_current"] = current is not None and current.version == rec.version
                items.append(wire)
            return self._page(items, page, page_size)
        except ToolError as exc:
            return exc.envelope()

    @tool
    def list_recycling_certificates(
        self,
        recycling_certificate_id: Optional[str] = None,
        version: Optional[int] = None,
        lot_id: Optional[str] = None,
        status: Optional[str] = None,
        page: int = 1,
        page_size: int = 50,
    ) -> dict:
        """List every received recycling-certificate version with exact weights and mass balance.

        Args:
            recycling_certificate_id: Exact recycling certificate business ID filter.
            version: Exact version filter.
            lot_id: Exact recycling lot business ID filter.
            status: FINAL or VOID filter.
            page: Page number, 1-based; defaults to 1.
            page_size: Page size from 1 to 200; defaults to 50.

        Returns:
            A page of stored wires with every handoff key plus is_current, mass_balance_ok and
            mass_balance_difference_kg (received minus recovered minus residue), sorted by ID and
            version, with page, page_size and total.
        """
        try:
            recycling_certificate_id = _str_opt(recycling_certificate_id, "recycling_certificate_id")
            version = _int_opt(version, "version")
            lot_id = _str_opt(lot_id, "lot_id")
            status = _str_opt(status, "status")
            items = []
            for key in sorted(
                self.config.recycling_certificates,
                key=lambda k: (
                    self.config.recycling_certificates[k].recycling_certificate_id,
                    self.config.recycling_certificates[k].version,
                ),
            ):
                rec = self.config.recycling_certificates[key]
                if recycling_certificate_id is not None and rec.recycling_certificate_id != recycling_certificate_id:
                    continue
                if version is not None and rec.version != version:
                    continue
                if lot_id is not None and rec.lot_id != lot_id:
                    continue
                if status is not None and rec.status != status:
                    continue
                wire = _recycling_certificate_wire(rec)
                current = self._current(
                    self.config.recycling_certificates, "recycling_certificate_id",
                    rec.recycling_certificate_id,
                )
                wire["is_current"] = current is not None and current.version == rec.version
                difference = (
                    _dec(rec.received_weight_kg)
                    - _dec(rec.recovered_weight_kg)
                    - _dec(rec.residue_weight_kg)
                )
                wire["mass_balance_ok"] = difference == 0
                wire["mass_balance_difference_kg"] = float(difference)
                items.append(wire)
            return self._page(items, page, page_size)
        except ToolError as exc:
            return exc.envelope()

    @tool
    def list_settlements(
        self,
        settlement_id: Optional[str] = None,
        version: Optional[int] = None,
        certificate_id: Optional[str] = None,
        pickup_request_id: Optional[str] = None,
        status: Optional[str] = None,
        page: int = 1,
        page_size: int = 50,
    ) -> dict:
        """List every exported settlement version, including VOID and superseded ones.

        Args:
            settlement_id: Exact settlement business ID filter.
            version: Exact version filter.
            certificate_id: Exact cited destruction certificate business ID filter.
            pickup_request_id: Exact pickup request business ID filter.
            status: FINAL or VOID filter.
            page: Page number, 1-based; defaults to 1.
            page_size: Page size from 1 to 200; defaults to 50.

        Returns:
            A page of stored settlement wires with every handoff key plus is_current, sorted by
            settlement_id then version, with page, page_size and total.
        """
        try:
            settlement_id = _str_opt(settlement_id, "settlement_id")
            version = _int_opt(version, "version")
            certificate_id = _str_opt(certificate_id, "certificate_id")
            pickup_request_id = _str_opt(pickup_request_id, "pickup_request_id")
            status = _str_opt(status, "status")
            items = []
            for key in sorted(
                self.config.settlements,
                key=lambda k: (
                    self.config.settlements[k].settlement_id,
                    self.config.settlements[k].version,
                ),
            ):
                rec = self.config.settlements[key]
                if settlement_id is not None and rec.settlement_id != settlement_id:
                    continue
                if version is not None and rec.version != version:
                    continue
                if certificate_id is not None and rec.certificate_id != certificate_id:
                    continue
                if pickup_request_id is not None and rec.pickup_request_id != pickup_request_id:
                    continue
                if status is not None and rec.status != status:
                    continue
                wire = _settlement_wire(rec)
                current = self._current(self.config.settlements, "settlement_id", rec.settlement_id)
                wire["is_current"] = current is not None and current.version == rec.version
                items.append(wire)
            return self._page(items, page, page_size)
        except ToolError as exc:
            return exc.envelope()


TOOL_CLASS = BoiseAssetRecovery
