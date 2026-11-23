"""Treasure Valley Health - hospital-side IT asset manager desk.

Hospital IT asset manager at Treasure Valley Health's Boise campus. The operator
registers and releases retired assets, drafts and exports versioned pickup
requests (to Snake River Secure Logistics) and asset manifests (to Boise Asset
Recovery), and imports and reviews pickup receipts, destruction certificates and
credit settlements.
"""

import math
from datetime import date, datetime, time as dtime, timedelta, timezone
from typing import Dict, List, Literal, Optional, Tuple

from pydantic import BaseModel, Field

from src.utils.decorator import tool


# --------------------------------------------------------------------------- #
# Shared reference data and vocabularies
# --------------------------------------------------------------------------- #

SITE_TVH = "SITE-TVH-01"

SITE_NAMES: Dict[str, str] = {
    "SITE-TVH-01": "Treasure Valley Health - Boise Campus",
    "SITE-BAR-02": "Boise Asset Recovery - Facility 2",
    "SITE-GSER-03": "Gem State Electronics Recycling - Plant 1",
}

ASSET_CLASSES: Tuple[str, ...] = ("LAPTOP", "DESKTOP", "SERVER", "NETWORK")
DATA_CLASSIFICATIONS: Tuple[str, ...] = ("PHI", "PII", "PUBLIC")
CLASSIFICATION_RANK: Dict[str, int] = {"PUBLIC": 0, "PII": 1, "PHI": 2}
SANITIZATION_REQUIREMENTS: Tuple[str, ...] = ("PURGE", "DESTROY")
SANITIZATION_METHODS: Tuple[str, ...] = (
    "NIST_800_88_PURGE",
    "NIST_800_88_DESTROY",
    "PHYSICAL_SHRED",
    "MIXED",
)
DESTROY_METHODS: Tuple[str, ...] = ("NIST_800_88_DESTROY", "PHYSICAL_SHRED")
SPECIAL_HANDLING_VALUES: Tuple[str, ...] = ("SEALED_CONTAINER", "STANDARD")
DISPOSITION_STATUSES: Tuple[str, ...] = (
    "IN_INVENTORY",
    "RELEASED",
    "ON_MANIFEST",
    "IN_CUSTODY",
    "SANITIZED",
    "EXCEPTION",
)

AssetClass = Literal["LAPTOP", "DESKTOP", "SERVER", "NETWORK"]
DataClassification = Literal["PHI", "PII", "PUBLIC"]
SanitizationRequirement = Literal["PURGE", "DESTROY"]
SiteId = Literal["SITE-TVH-01", "SITE-BAR-02", "SITE-GSER-03"]
SpecialHandling = Literal["SEALED_CONTAINER", "STANDARD"]
ReleaseDecisionValue = Literal["RELEASED", "REVOKED"]
PickupRequestStatus = Literal["REQUESTED", "CANCELLED"]
ManifestStatus = Literal["FINAL", "VOID"]
ReceiptStatus = Literal["PICKED_UP", "VOID"]
CertificateStatus = Literal["FINAL", "VOID"]
CertificateResult = Literal["DESTROYED", "PARTIAL", "VOID"]
SanitizationMethod = Literal[
    "NIST_800_88_PURGE", "NIST_800_88_DESTROY", "PHYSICAL_SHRED", "MIXED"
]
SanitizationStandard = Literal["NIST_SP_800_88"]
SettlementStatus = Literal["FINAL", "VOID"]


# --------------------------------------------------------------------------- #
# Small deterministic helpers
# --------------------------------------------------------------------------- #

class ToolRefusal(Exception):
    """A controlled refusal carrying the native error envelope."""

    def __init__(self, code: str, message: str, field: Optional[str] = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field

    def envelope(self) -> dict:
        payload: Dict[str, object] = {"error": self.code, "message": self.message}
        if self.field:
            payload["field"] = self.field
        return payload


def _vkey(business_id: str, version: int) -> str:
    return "{}#v{}".format(business_id, version)


def _parse_instant(value: str) -> Optional[datetime]:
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
    if parsed.tzinfo is None:
        return None
    return parsed.astimezone(timezone.utc)


def _utc_z(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse_calendar_date(value: str) -> Optional[date]:
    if not isinstance(value, str):
        return None
    text = value.strip()
    if len(text) != 10:
        return None
    try:
        return date.fromisoformat(text)
    except ValueError:
        return None


def _nth_sunday(year: int, month: int, n: int) -> date:
    first = date(year, month, 1)
    offset = (6 - first.weekday()) % 7
    return first + timedelta(days=offset + 7 * (n - 1))


def _boise_local(moment_utc: datetime) -> datetime:
    """Convert an aware UTC instant to America/Boise local time (US DST rules)."""
    year = moment_utc.year
    start_local = datetime.combine(_nth_sunday(year, 3, 2), dtime(2, 0))
    end_local = datetime.combine(_nth_sunday(year, 11, 1), dtime(2, 0))
    start_utc = start_local.replace(
        tzinfo=timezone(timedelta(hours=-7))
    ).astimezone(timezone.utc)
    end_utc = end_local.replace(
        tzinfo=timezone(timedelta(hours=-6))
    ).astimezone(timezone.utc)
    offset = timedelta(hours=-6) if start_utc <= moment_utc < end_utc else timedelta(hours=-7)
    return moment_utc.astimezone(timezone(offset))


def _need_str(value: object, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ToolRefusal(
            "invalid_{}".format(field),
            "{} must be a non-empty string.".format(field),
            field,
        )
    return value


def _need_enum(value: object, allowed: Tuple[str, ...], field: str) -> str:
    if not isinstance(value, str) or value not in allowed:
        raise ToolRefusal(
            "invalid_{}".format(field),
            "{} must be one of {}.".format(field, ", ".join(allowed)),
            field,
        )
    return value


def _need_int(value: object, field: str, minimum: Optional[int] = None) -> int:
    if not isinstance(value, int) or isinstance(value, bool):
        raise ToolRefusal(
            "invalid_{}".format(field),
            "{} must be an integer.".format(field),
            field,
        )
    if minimum is not None and value < minimum:
        raise ToolRefusal(
            "invalid_{}".format(field),
            "{} must be at least {}.".format(field, minimum),
            field,
        )
    return value


def _need_number(value: object, field: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ToolRefusal(
            "invalid_{}".format(field),
            "{} must be a decimal number.".format(field),
            field,
        )
    number = float(value)
    if not math.isfinite(number):
        raise ToolRefusal(
            "invalid_{}".format(field),
            "{} must be a finite decimal number.".format(field),
            field,
        )
    if number < 0:
        raise ToolRefusal(
            "invalid_{}".format(field),
            "{} must not be negative.".format(field),
            field,
        )
    return number


def _need_bool(value: object, field: str) -> bool:
    if not isinstance(value, bool):
        raise ToolRefusal(
            "invalid_{}".format(field),
            "{} must be a boolean.".format(field),
            field,
        )
    return value


def _need_id_list(value: object, field: str) -> List[str]:
    if not isinstance(value, list) or not value:
        raise ToolRefusal(
            "invalid_{}".format(field),
            "{} must be a non-empty list of identifiers.".format(field),
            field,
        )
    result: List[str] = []
    for item in value:
        if not isinstance(item, str) or not item.strip():
            raise ToolRefusal(
                "invalid_{}".format(field),
                "{} must contain non-empty string identifiers.".format(field),
                field,
            )
        if item in result:
            raise ToolRefusal(
                "duplicate_{}".format(field),
                "{} lists {} more than once.".format(field, item),
                field,
            )
        result.append(item)
    return result


# --------------------------------------------------------------------------- #
# State models
# --------------------------------------------------------------------------- #

class DecommissionedAsset(BaseModel):
    asset_id: str = Field(
        ..., description="Business asset identifier such as AST-0001; unique in the inventory."
    )
    asset_class: AssetClass = Field(
        ..., description="One of LAPTOP, DESKTOP, SERVER, NETWORK."
    )
    manufacturer: str = Field(..., description="Equipment manufacturer copied into manifest rows.")
    model: str = Field(..., description="Equipment model copied into manifest rows.")
    serial_number: str = Field(
        ..., description="Serialized asset identifier copied into manifest rows."
    )
    data_classification: DataClassification = Field(
        ..., description="One of PHI, PII, PUBLIC."
    )
    sanitization_required: SanitizationRequirement = Field(
        ..., description="PURGE or DESTROY sanitization strength required."
    )
    site_id: SiteId = Field(
        default=SITE_TVH, description="Origin site; always SITE-TVH-01 for this operator."
    )
    decommissioned_at: str = Field(
        ..., description="ISO 8601 UTC decommissioning event time, not after current_time."
    )


class AssetReleaseDecision(BaseModel):
    release_decision_id: str = Field(..., description="Local decision identifier.")
    asset_id: str = Field(..., description="Asset being released or revoked.")
    decision: ReleaseDecisionValue = Field(..., description="RELEASED or REVOKED.")
    decided_at: str = Field(..., description="ISO 8601 UTC timestamp set to current_time.")
    note: str = Field(..., description="Operator note retained with the decision.")
    supersedes_release_decision_id: Optional[str] = Field(
        default=None, description="Previous decision identifier for the same asset, or null."
    )
    is_current: bool = Field(
        default=True, description="True for the current decision for the asset."
    )


class PickupRequestDraft(BaseModel):
    pickup_request_id: str = Field(..., description="Pickup request business identifier.")
    requested_pickup_date: str = Field(
        ..., description="America/Boise calendar date such as 2026-05-05."
    )
    contact_name: str = Field(..., description="Hospital pickup contact name.")
    contact_phone: str = Field(..., description="Hospital pickup contact phone.")
    asset_ids: List[str] = Field(..., description="Selected released asset identifiers.")
    asset_count: int = Field(..., description="Integer count of selected assets.")
    asset_classes: List[AssetClass] = Field(
        ..., description="Distinct asset classes of the selection, in first-selected order."
    )
    data_classification: DataClassification = Field(
        ..., description="Strongest data classification in the selection."
    )
    special_handling: SpecialHandling = Field(
        ..., description="SEALED_CONTAINER or STANDARD."
    )


class PickupRequestVersion(BaseModel):
    version_key: str = Field(..., description="Local record key for this immutable version.")
    pickup_request_id: str = Field(..., description="Fixed wire business identifier.")
    version: int = Field(..., description="Wire version starting at 1.")
    supersedes_version: Optional[int] = Field(
        default=None, description="Immediately previous version, or null for the first version."
    )
    submitted_at: str = Field(..., description="ISO 8601 UTC submission timestamp.")
    requested_pickup_date: str = Field(..., description="America/Boise requested pickup date.")
    site_id: SiteId = Field(..., description="Origin site; SITE-TVH-01.")
    site_name: str = Field(..., description="Origin site display name.")
    contact_name: str = Field(..., description="Hospital pickup contact name.")
    contact_phone: str = Field(..., description="Hospital pickup contact phone.")
    asset_count: int = Field(..., description="Integer asset count of the batch.")
    asset_classes: List[AssetClass] = Field(..., description="Distinct asset classes of the batch.")
    data_classification: DataClassification = Field(
        ..., description="Strongest classification of the batch."
    )
    special_handling: SpecialHandling = Field(..., description="SEALED_CONTAINER or STANDARD.")
    status: PickupRequestStatus = Field(..., description="REQUESTED or CANCELLED.")
    selected_asset_ids: List[str] = Field(
        default_factory=list, description="Local selection backing the wire aggregate fields."
    )


class ManifestDraft(BaseModel):
    manifest_id: str = Field(..., description="Manifest business identifier.")
    pickup_request_id: str = Field(..., description="Pickup request cited by the manifest.")
    asset_ids: List[str] = Field(..., description="Serialized assets to itemize.")


class ManifestAssetRow(BaseModel):
    asset_id: str = Field(..., description="Asset identifier.")
    asset_class: AssetClass = Field(..., description="Asset class.")
    manufacturer: str = Field(..., description="Manufacturer.")
    model: str = Field(..., description="Model.")
    serial_number: str = Field(..., description="Serial number.")
    data_classification: DataClassification = Field(..., description="Data classification.")
    sanitization_required: SanitizationRequirement = Field(
        ..., description="PURGE or DESTROY."
    )


class ManifestVersion(BaseModel):
    version_key: str = Field(..., description="Local record key for this immutable version.")
    manifest_id: str = Field(..., description="Fixed wire business identifier.")
    version: int = Field(..., description="Wire version starting at 1.")
    supersedes_version: Optional[int] = Field(
        default=None, description="Immediately previous version, or null for the first version."
    )
    pickup_request_id: str = Field(..., description="Pickup request cited by the manifest.")
    generated_at: str = Field(..., description="ISO 8601 UTC generation timestamp.")
    asset_count: int = Field(..., description="Integer count of itemized assets.")
    assets: List[ManifestAssetRow] = Field(..., description="Itemized serialized asset rows.")
    status: ManifestStatus = Field(..., description="FINAL or VOID.")


class PickupReceipt(BaseModel):
    version_key: str = Field(..., description="Local record key for this immutable version.")
    pickup_receipt_id: str = Field(..., description="Wire pickup receipt identifier.")
    version: int = Field(..., description="Wire version starting at 1.")
    supersedes_version: Optional[int] = Field(
        default=None, description="Immediately previous version, or null for the first version."
    )
    pickup_request_id: str = Field(..., description="Pickup request cited by the receipt.")
    site_id: SiteId = Field(..., description="Pickup site; must be SITE-TVH-01.")
    picked_up_at: str = Field(..., description="ISO 8601 UTC pickup event time.")
    asset_count: int = Field(..., description="Integer count of assets physically picked up.")
    seal_number: str = Field(..., description="Carrier seal identifier.")
    seal_intact: bool = Field(..., description="Whether the carrier reports the seal intact.")
    status: ReceiptStatus = Field(..., description="PICKED_UP or VOID.")


class CustodyAcceptance(BaseModel):
    acceptance_id: str = Field(..., description="Local review identifier.")
    pickup_receipt_id: str = Field(..., description="Receipt reviewed.")
    pickup_receipt_version: int = Field(..., description="Receipt version reviewed.")
    pickup_request_id: str = Field(..., description="Pickup request associated with the receipt.")
    decision: Literal["ACCEPTED", "ACCEPTED_WITH_DISCREPANCY", "REJECTED"] = Field(
        ..., description="ACCEPTED, ACCEPTED_WITH_DISCREPANCY or REJECTED."
    )
    note: Optional[str] = Field(default=None, description="Discrepancy or rejection note, or null.")
    reviewed_at: str = Field(..., description="ISO 8601 UTC timestamp set to current_time.")
    supersedes_acceptance_id: Optional[str] = Field(
        default=None, description="Previous current acceptance for the same pickup request, or null."
    )
    is_stale: bool = Field(
        default=False, description="True when the reviewed receipt version is no longer current."
    )
    manifest_asset_count: Optional[int] = Field(
        default=None, description="Asset count on the current FINAL manifest, or null if none."
    )
    count_matches: bool = Field(
        default=False, description="Whether receipt asset_count equals the current manifest count."
    )
    timing_anomaly: Optional[str] = Field(
        default=None, description="Surfaced anomaly such as PICKED_UP_BEFORE_REQUESTED_DATE, or null."
    )


class DestructionException(BaseModel):
    asset_id: str = Field(..., description="Asset identifier the exception applies to.")
    reason: str = Field(..., description="Exception reason as supplied by the producer.")
    action: str = Field(..., description="Exception action as supplied by the producer.")


class DestructionCertificate(BaseModel):
    version_key: str = Field(..., description="Local record key for this immutable version.")
    certificate_id: str = Field(..., description="Wire destruction certificate identifier.")
    version: int = Field(..., description="Wire version starting at 1.")
    supersedes_version: Optional[int] = Field(
        default=None, description="Immediately previous version, or null for the first version."
    )
    pickup_request_id: str = Field(..., description="Pickup request cited by the certificate.")
    manifest_id: str = Field(..., description="Manifest business identifier cited.")
    manifest_version: int = Field(..., description="Manifest version cited.")
    delivery_id: str = Field(
        ..., description="Peer delivery identifier; stored verbatim, not locally verifiable."
    )
    asset_count: int = Field(..., description="Integer covered asset count.")
    sanitization_method: SanitizationMethod = Field(
        ..., description="NIST_800_88_PURGE, NIST_800_88_DESTROY, PHYSICAL_SHRED or MIXED."
    )
    sanitization_standard: SanitizationStandard = Field(..., description="NIST_SP_800_88.")
    completed_at: str = Field(..., description="ISO 8601 UTC sanitization completion time.")
    result: CertificateResult = Field(..., description="DESTROYED, PARTIAL or VOID.")
    exceptions: List[DestructionException] = Field(
        default_factory=list, description="Certificate exceptions; empty array means none."
    )
    status: CertificateStatus = Field(..., description="FINAL or VOID.")


class AssetDetermination(BaseModel):
    asset_id: str = Field(..., description="Manifest asset identifier.")
    determination: Literal["SANITIZED", "EXCEPTION"] = Field(
        ..., description="SANITIZED when absent from exceptions, otherwise EXCEPTION."
    )
    exception_action: Optional[str] = Field(
        default=None, description="Certificate exception action when the asset is an exception."
    )


class CertificateReview(BaseModel):
    review_id: str = Field(..., description="Local review identifier.")
    certificate_id: str = Field(..., description="Certificate reviewed.")
    certificate_version: int = Field(..., description="Certificate version reviewed.")
    pickup_request_id: str = Field(..., description="Pickup request associated with the certificate.")
    decision: Literal["ACCEPTED", "ACCEPTED_WITH_EXCEPTIONS", "REJECTED"] = Field(
        ..., description="ACCEPTED, ACCEPTED_WITH_EXCEPTIONS or REJECTED."
    )
    note: Optional[str] = Field(default=None, description="Rejection or exception note, or null.")
    reviewed_at: str = Field(..., description="ISO 8601 UTC timestamp set to current_time.")
    supersedes_review_id: Optional[str] = Field(
        default=None, description="Previous current review for the same certificate, or null."
    )
    is_stale: bool = Field(
        default=False, description="True when the reviewed evidence is no longer current."
    )
    delivery_verification: Literal["NOT_HELD_LOCALLY"] = Field(
        default="NOT_HELD_LOCALLY",
        description="Always NOT_HELD_LOCALLY; delivery ids cannot be verified here.",
    )
    asset_determinations: List[AssetDetermination] = Field(
        default_factory=list, description="Per manifest asset sanitization determination."
    )
    unverified_citation_flags: List[str] = Field(
        default_factory=list, description="Flags naming citations that could not be verified."
    )


class Settlement(BaseModel):
    version_key: str = Field(..., description="Local record key for this immutable version.")
    settlement_id: str = Field(..., description="Wire settlement identifier.")
    version: int = Field(..., description="Wire version starting at 1.")
    supersedes_version: Optional[int] = Field(
        default=None, description="Immediately previous version, or null for the first version."
    )
    pickup_request_id: str = Field(..., description="Pickup request cited by the settlement.")
    certificate_id: str = Field(..., description="Destruction certificate cited by the settlement.")
    asset_count: int = Field(..., description="Integer asset count.")
    reuse_count: int = Field(..., description="Integer reuse count.")
    recycle_count: int = Field(..., description="Integer recycle count.")
    credit_amount: float = Field(
        ..., ge=0.0, description="Decimal USD credit amount; the wire carries no timestamp."
    )
    currency: Literal["USD"] = Field(default="USD", description="USD.")
    status: SettlementStatus = Field(..., description="FINAL or VOID.")


class SettlementAcceptance(BaseModel):
    acceptance_id: str = Field(..., description="Local review identifier.")
    settlement_id: str = Field(..., description="Settlement reviewed.")
    settlement_version: int = Field(..., description="Settlement version reviewed.")
    pickup_request_id: str = Field(..., description="Pickup request associated with the settlement.")
    certificate_id: str = Field(..., description="Certificate cited by the settlement.")
    decision: Literal["ACCEPTED", "REJECTED"] = Field(..., description="ACCEPTED or REJECTED.")
    note: Optional[str] = Field(default=None, description="Rejection note, or null.")
    reviewed_at: str = Field(..., description="ISO 8601 UTC timestamp set to current_time.")
    supersedes_acceptance_id: Optional[str] = Field(
        default=None, description="Previous current acceptance for the same settlement, or null."
    )
    is_stale: bool = Field(
        default=False, description="True when the settlement or its certificate review is no longer current."
    )
    count_consistency: Literal["MATCH", "MISMATCH"] = Field(
        default="MATCH", description="Advisory reuse+recycle versus asset_count consistency."
    )


# --------------------------------------------------------------------------- #
# Opening fixtures (2026-05-01T16:30:00Z)
# --------------------------------------------------------------------------- #

def _default_assets() -> Dict[str, DecommissionedAsset]:
    return {
        "AST-0001": DecommissionedAsset(
            asset_id="AST-0001",
            asset_class="LAPTOP",
            manufacturer="Dell",
            model="Latitude 5420",
            serial_number="SN-8842101",
            data_classification="PHI",
            sanitization_required="PURGE",
            site_id=SITE_TVH,
            decommissioned_at="2026-04-28T17:00:00Z",
        ),
        "AST-0002": DecommissionedAsset(
            asset_id="AST-0002",
            asset_class="DESKTOP",
            manufacturer="HP",
            model="EliteDesk 800",
            serial_number="SN-8842102",
            data_classification="PHI",
            sanitization_required="PURGE",
            site_id=SITE_TVH,
            decommissioned_at="2026-04-28T17:00:00Z",
        ),
        "AST-0003": DecommissionedAsset(
            asset_id="AST-0003",
            asset_class="SERVER",
            manufacturer="Dell",
            model="PowerEdge R740",
            serial_number="SN-8842103",
            data_classification="PHI",
            sanitization_required="DESTROY",
            site_id=SITE_TVH,
            decommissioned_at="2026-04-28T17:00:00Z",
        ),
    }


def _default_release_decisions() -> Dict[str, AssetReleaseDecision]:
    decisions: Dict[str, AssetReleaseDecision] = {}
    for index, asset_id in enumerate(("AST-0001", "AST-0002", "AST-0003"), start=1):
        decision_id = "REL-{:06d}".format(index)
        decisions[decision_id] = AssetReleaseDecision(
            release_decision_id=decision_id,
            asset_id=asset_id,
            decision="RELEASED",
            decided_at="2026-04-29T15:00:00Z",
            note="Approved for decommissioning pickup.",
            supersedes_release_decision_id=None,
            is_current=True,
        )
    return decisions


def _default_pickup_request_versions() -> Dict[str, PickupRequestVersion]:
    return {
        "PU-2026-0412#v1": PickupRequestVersion(
            version_key="PU-2026-0412#v1",
            pickup_request_id="PU-2026-0412",
            version=1,
            supersedes_version=None,
            submitted_at="2026-05-01T15:45:00Z",
            requested_pickup_date="2026-05-04",
            site_id=SITE_TVH,
            site_name=SITE_NAMES[SITE_TVH],
            contact_name="Riley Chen",
            contact_phone="208-555-0142",
            asset_count=3,
            asset_classes=["LAPTOP", "DESKTOP", "SERVER"],
            data_classification="PHI",
            special_handling="SEALED_CONTAINER",
            status="REQUESTED",
            selected_asset_ids=["AST-0001", "AST-0002", "AST-0003"],
        )
    }


def _default_manifest_versions() -> Dict[str, ManifestVersion]:
    assets = _default_assets()
    rows = [
        ManifestAssetRow(
            asset_id=asset.asset_id,
            asset_class=asset.asset_class,
            manufacturer=asset.manufacturer,
            model=asset.model,
            serial_number=asset.serial_number,
            data_classification=asset.data_classification,
            sanitization_required=asset.sanitization_required,
        )
        for asset in (assets["AST-0001"], assets["AST-0002"], assets["AST-0003"])
    ]
    return {
        "MAN-2026-0412#v1": ManifestVersion(
            version_key="MAN-2026-0412#v1",
            manifest_id="MAN-2026-0412",
            version=1,
            supersedes_version=None,
            pickup_request_id="PU-2026-0412",
            generated_at="2026-05-01T16:00:00Z",
            asset_count=3,
            assets=rows,
            status="FINAL",
        )
    }


# --------------------------------------------------------------------------- #
# Authoring policy
# --------------------------------------------------------------------------- #

AUTHORING_POLICY = {
    "seed": [
        "/assets",
        "/release_decisions",
        "/pickup_request_drafts",
        "/pickup_request_versions",
        "/manifest_drafts",
        "/manifest_versions",
    ],
    "advance": [],
    "protected": [
        "/current_time",
        "/release_seq",
        "/custody_seq",
        "/certreview_seq",
        "/settlement_acceptance_seq",
        "/assets/*/asset_id",
        "/pickup_request_versions/*/version",
        "/manifest_versions/*/version",
        "/pickup_receipts/*/version",
        "/destruction_certificates/*/version",
        "/settlements/*/version",
    ],
    "collections": {
        "/assets": {"key": "asset_id"},
        "/release_decisions": {"key": "release_decision_id"},
        "/pickup_request_versions": {"key": "version_key"},
        "/manifest_versions": {"key": "version_key"},
        "/pickup_receipts": {"key": "version_key"},
        "/destruction_certificates": {"key": "version_key"},
        "/settlements": {"key": "version_key"},
        "/custody_acceptances": {"key": "acceptance_id"},
        "/certificate_reviews": {"key": "review_id"},
        "/settlement_acceptances": {"key": "acceptance_id"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Pure domain checks for Seed/Advance authoring (no mutation, no clock checks)."""
    assets = after.get("assets") or {}
    releases = after.get("release_decisions") or {}

    current_release: Dict[str, dict] = {}
    for release_id in sorted(releases):
        release = releases[release_id] or {}
        asset_id = release.get("asset_id")
        if asset_id not in assets:
            raise ValueError(
                "release decision {} cites unknown asset {}; release decisions must cite an "
                "existing inventory asset".format(release_id, asset_id)
            )
        if release.get("is_current"):
            if asset_id in current_release:
                raise ValueError(
                    "asset {} has more than one current release decision ({} and {}); keep "
                    "exactly one current decision per asset".format(
                        asset_id,
                        current_release[asset_id].get("release_decision_id"),
                        release_id,
                    )
                )
            current_release[asset_id] = release

    for asset_id in sorted(assets):
        asset = assets[asset_id] or {}
        if asset.get("site_id") != SITE_TVH:
            raise ValueError(
                "asset {} site_id must be {}; got {}".format(
                    asset_id, SITE_TVH, asset.get("site_id")
                )
            )

    pickup_versions = after.get("pickup_request_versions") or {}
    for key in sorted(pickup_versions):
        version = pickup_versions[key] or {}
        request_id = version.get("pickup_request_id")
        number = version.get("version")
        supersedes = version.get("supersedes_version")
        if version.get("site_id") != SITE_TVH:
            raise ValueError(
                "pickup request {} version {} site_id must be {}".format(
                    request_id, number, SITE_TVH
                )
            )
        if number == 1 and supersedes is not None:
            raise ValueError(
                "pickup request {} version 1 must have supersedes_version null; got {}".format(
                    request_id, supersedes
                )
            )
        if isinstance(number, int) and number > 1 and _vkey(request_id, number - 1) not in pickup_versions:
            raise ValueError(
                "pickup request {} version {} must supersede immediately previous version {}; "
                "no record {} exists".format(
                    request_id, number, number - 1, _vkey(request_id, number - 1)
                )
            )

    manifest_versions = after.get("manifest_versions") or {}
    request_ids = {
        version.get("pickup_request_id") for version in pickup_versions.values() if version
    }
    for key in sorted(manifest_versions):
        version = manifest_versions[key] or {}
        manifest_id = version.get("manifest_id")
        number = version.get("version")
        supersedes = version.get("supersedes_version")
        request_id = version.get("pickup_request_id")
        if number == 1 and supersedes is not None:
            raise ValueError(
                "manifest {} version 1 must have supersedes_version null; got {}".format(
                    manifest_id, supersedes
                )
            )
        if isinstance(number, int) and number > 1 and _vkey(manifest_id, number - 1) not in manifest_versions:
            raise ValueError(
                "manifest {} version {} must supersede immediately previous version {}".format(
                    manifest_id, number, number - 1
                )
            )
        if request_id not in request_ids:
            raise ValueError(
                "manifest {} version {} cites unknown pickup request {}; export the pickup "
                "request first".format(manifest_id, number, request_id)
            )
        if version.get("status") == "FINAL":
            for row in version.get("assets") or []:
                asset_id = (row or {}).get("asset_id")
                release = current_release.get(asset_id)
                if release is None or release.get("decision") != "RELEASED":
                    raise ValueError(
                        "manifest {} version {} lists asset {} which has no current RELEASED "
                        "decision; record a RELEASED decision for {} first".format(
                            manifest_id, number, asset_id, asset_id
                        )
                    )

    for collection in (
        "pickup_request_versions",
        "manifest_versions",
        "pickup_receipts",
        "destruction_certificates",
        "settlements",
    ):
        previous = before.get(collection) or {}
        current = after.get(collection) or {}
        for key in sorted(previous):
            if key not in current:
                raise ValueError(
                    "{} record {} was removed; exported wire versions are immutable audit "
                    "history".format(collection, key)
                )
            old = previous[key] or {}
            new = current[key] or {}
            for field in ("version", "status"):
                if old.get(field) != new.get(field):
                    raise ValueError(
                        "{} record {} field {} changed from {} to {}; wire versions are "
                        "immutable".format(collection, key, field, old.get(field), new.get(field))
                    )


# --------------------------------------------------------------------------- #
# Environment
# --------------------------------------------------------------------------- #

class TreasureValleyHealthState(BaseModel):
    current_time: str = Field(
        default="2026-05-01T16:30:00+00:00",
        description="Environment clock, ISO 8601 UTC; tools stamp new records from it.",
    )
    assets: Dict[str, DecommissionedAsset] = Field(
        default_factory=_default_assets, description="Hospital decommissioned asset inventory."
    )
    release_decisions: Dict[str, AssetReleaseDecision] = Field(
        default_factory=_default_release_decisions,
        description="Asset release decisions, keyed by release decision id.",
    )
    pickup_request_drafts: Dict[str, PickupRequestDraft] = Field(
        default_factory=dict, description="Unsent pickup request drafts keyed by pickup_request_id."
    )
    pickup_request_versions: Dict[str, PickupRequestVersion] = Field(
        default_factory=_default_pickup_request_versions,
        description="Immutable pickup request wire versions.",
    )
    manifest_drafts: Dict[str, ManifestDraft] = Field(
        default_factory=dict, description="Unsent manifest drafts keyed by manifest_id."
    )
    manifest_versions: Dict[str, ManifestVersion] = Field(
        default_factory=_default_manifest_versions,
        description="Immutable asset manifest wire versions.",
    )
    pickup_receipts: Dict[str, PickupReceipt] = Field(
        default_factory=dict, description="Received pickup receipt versions stored verbatim."
    )
    custody_acceptances: Dict[str, CustodyAcceptance] = Field(
        default_factory=dict, description="Local custody acceptance reviews."
    )
    destruction_certificates: Dict[str, DestructionCertificate] = Field(
        default_factory=dict, description="Received destruction certificate versions stored verbatim."
    )
    certificate_reviews: Dict[str, CertificateReview] = Field(
        default_factory=dict, description="Local destruction certificate reviews."
    )
    settlements: Dict[str, Settlement] = Field(
        default_factory=dict, description="Received settlement versions stored verbatim."
    )
    settlement_acceptances: Dict[str, SettlementAcceptance] = Field(
        default_factory=dict, description="Local settlement acceptance reviews."
    )
    release_seq: int = Field(default=3, ge=0, description="Last issued local release decision number.")
    custody_seq: int = Field(default=0, ge=0, description="Last issued custody acceptance number.")
    certreview_seq: int = Field(default=0, ge=0, description="Last issued certificate review number.")
    settlement_acceptance_seq: int = Field(
        default=0, ge=0, description="Last issued settlement acceptance number."
    )


class TreasureValleyHealth:
    """Hospital-side IT asset manager desk for Treasure Valley Health."""

    def __init__(self, config: dict):
        self.config = TreasureValleyHealthState(**config)

    # ------------------------------------------------------------------ #
    # Internal helpers
    # ------------------------------------------------------------------ #

    @staticmethod
    def _versions_of(collection: dict, id_field: str, business_id: str) -> list:
        return [record for record in collection.values() if getattr(record, id_field) == business_id]

    def _current_of(self, collection: dict, id_field: str, business_id: str):
        records = self._versions_of(collection, id_field, business_id)
        if not records:
            return None
        return max(records, key=lambda record: record.version)

    @staticmethod
    def _alloc(seq_value: int, prefix: str, taken: set) -> Tuple[str, int]:
        number = seq_value
        while True:
            number += 1
            candidate = "{}{:06d}".format(prefix, number)
            if candidate not in taken:
                return candidate, number

    def _now(self) -> str:
        moment = _parse_instant(self.config.current_time)
        if moment is None:
            raise ToolRefusal(
                "invalid_current_time", "The environment clock is not a valid ISO 8601 instant."
            )
        return _utc_z(moment)

    def _now_dt(self) -> datetime:
        moment = _parse_instant(self.config.current_time)
        if moment is None:
            raise ToolRefusal(
                "invalid_current_time", "The environment clock is not a valid ISO 8601 instant."
            )
        return moment

    def _chain_current(self, records: dict, id_attr: str, supersedes_attr: str, match: dict):
        items = [
            record
            for record in records.values()
            if all(getattr(record, key) == value for key, value in match.items())
        ]
        if not items:
            return None
        superseded = {
            getattr(record, supersedes_attr)
            for record in items
            if getattr(record, supersedes_attr)
        }
        heads = [record for record in items if getattr(record, id_attr) not in superseded]
        pool = heads if heads else items
        return max(pool, key=lambda record: getattr(record, id_attr))

    def _current_release(self, asset_id: str) -> Optional[AssetReleaseDecision]:
        current = [
            decision
            for decision in self.config.release_decisions.values()
            if decision.asset_id == asset_id and decision.is_current
        ]
        if not current:
            return None
        return max(current, key=lambda decision: decision.release_decision_id)

    def _custody_exists(self, pickup_request_id: str) -> bool:
        current_by_receipt: Dict[str, PickupReceipt] = {}
        for receipt in self.config.pickup_receipts.values():
            if receipt.pickup_request_id != pickup_request_id:
                continue
            existing = current_by_receipt.get(receipt.pickup_receipt_id)
            if existing is None or receipt.version > existing.version:
                current_by_receipt[receipt.pickup_receipt_id] = receipt
        return any(receipt.status == "PICKED_UP" for receipt in current_by_receipt.values())

    def _current_pickup_receipt(self, pickup_request_id: str) -> Optional[PickupReceipt]:
        current_by_receipt: Dict[str, PickupReceipt] = {}
        for receipt in self.config.pickup_receipts.values():
            if receipt.pickup_request_id != pickup_request_id:
                continue
            existing = current_by_receipt.get(receipt.pickup_receipt_id)
            if existing is None or receipt.version > existing.version:
                current_by_receipt[receipt.pickup_receipt_id] = receipt
        candidates = [
            receipt for receipt in current_by_receipt.values() if receipt.status == "PICKED_UP"
        ]
        if not candidates:
            return None
        return max(
            candidates,
            key=lambda receipt: (receipt.picked_up_at, receipt.pickup_receipt_id, receipt.version),
        )

    def _certificate_completed_before_pickup(
        self, certificate: DestructionCertificate
    ) -> bool:
        receipt = self._current_pickup_receipt(certificate.pickup_request_id)
        if receipt is None:
            return False
        completed = _parse_instant(certificate.completed_at)
        picked_up = _parse_instant(receipt.picked_up_at)
        if completed is None or picked_up is None:
            return False
        return completed < picked_up

    def _current_final_manifest_for_request(self, pickup_request_id: str) -> Optional[ManifestVersion]:
        candidates = []
        for manifest_id in {version.manifest_id for version in self.config.manifest_versions.values()}:
            current = self._current_of(self.config.manifest_versions, "manifest_id", manifest_id)
            if current is None:
                continue
            if current.status != "FINAL":
                continue
            if current.pickup_request_id != pickup_request_id:
                continue
            candidates.append(current)
        if not candidates:
            return None
        return max(candidates, key=lambda version: (version.generated_at, version.manifest_id))

    def _current_manifest_for_asset(self, asset_id: str) -> Optional[ManifestVersion]:
        candidates = []
        for manifest_id in {version.manifest_id for version in self.config.manifest_versions.values()}:
            current = self._current_of(self.config.manifest_versions, "manifest_id", manifest_id)
            if current is None or current.status != "FINAL":
                continue
            if any(row.asset_id == asset_id for row in current.assets):
                candidates.append(current)
        if not candidates:
            return None
        return max(candidates, key=lambda version: (version.generated_at, version.manifest_id))

    def _manifest_containing(self, asset_id: str, exclude_manifest_id: Optional[str]) -> Optional[ManifestVersion]:
        candidates = []
        for manifest_id in {version.manifest_id for version in self.config.manifest_versions.values()}:
            if manifest_id == exclude_manifest_id:
                continue
            current = self._current_of(self.config.manifest_versions, "manifest_id", manifest_id)
            if current is None or current.status != "FINAL":
                continue
            if any(row.asset_id == asset_id for row in current.assets):
                candidates.append(current)
        if not candidates:
            return None
        return max(candidates, key=lambda version: (version.generated_at, version.manifest_id))

    def _current_requested_pickup_for_asset(self, asset_id: str) -> Optional[PickupRequestVersion]:
        candidates = []
        for request_id in {
            version.pickup_request_id for version in self.config.pickup_request_versions.values()
        }:
            current = self._current_of(
                self.config.pickup_request_versions, "pickup_request_id", request_id
            )
            if current is None or current.status != "REQUESTED":
                continue
            if asset_id in current.selected_asset_ids:
                candidates.append(current)
        if not candidates:
            return None
        return max(candidates, key=lambda version: (version.pickup_request_id, version.version))

    def _asset_on_requested_pickup(self, asset_id: str, exclude_request_id: Optional[str]) -> Optional[str]:
        for request_id in sorted(
            {version.pickup_request_id for version in self.config.pickup_request_versions.values()}
        ):
            if request_id == exclude_request_id:
                continue
            current = self._current_of(
                self.config.pickup_request_versions, "pickup_request_id", request_id
            )
            if current is None or current.status != "REQUESTED":
                continue
            if asset_id in current.selected_asset_ids:
                return request_id
        return None

    def _custody_acceptance_live(self, acceptance: CustodyAcceptance) -> bool:
        if acceptance.is_stale:
            return False
        record = self.config.pickup_receipts.get(
            _vkey(acceptance.pickup_receipt_id, acceptance.pickup_receipt_version)
        )
        if record is None or record.status != "PICKED_UP":
            return False
        current = self._current_of(
            self.config.pickup_receipts, "pickup_receipt_id", acceptance.pickup_receipt_id
        )
        if current is None or current.version != acceptance.pickup_receipt_version:
            return False
        return True

    def _current_custody_acceptance(self, pickup_request_id: str) -> Optional[CustodyAcceptance]:
        return self._chain_current(
            self.config.custody_acceptances,
            "acceptance_id",
            "supersedes_acceptance_id",
            {"pickup_request_id": pickup_request_id},
        )

    def _current_certificate_review(self, certificate_id: str) -> Optional[CertificateReview]:
        return self._chain_current(
            self.config.certificate_reviews,
            "review_id",
            "supersedes_review_id",
            {"certificate_id": certificate_id},
        )

    def _current_settlement_acceptance(self, settlement_id: str) -> Optional[SettlementAcceptance]:
        return self._chain_current(
            self.config.settlement_acceptances,
            "acceptance_id",
            "supersedes_acceptance_id",
            {"settlement_id": settlement_id},
        )

    def _certificate_review_live(self, review: CertificateReview) -> bool:
        if review.is_stale:
            return False
        certificate = self._current_of(
            self.config.destruction_certificates, "certificate_id", review.certificate_id
        )
        if certificate is None:
            return False
        if certificate.version != review.certificate_version:
            return False
        if certificate.status != "FINAL" or certificate.result == "VOID":
            return False
        manifest = self.config.manifest_versions.get(
            _vkey(certificate.manifest_id, certificate.manifest_version)
        )
        if manifest is None or manifest.status != "FINAL":
            return False
        current_manifest = self._current_of(
            self.config.manifest_versions, "manifest_id", certificate.manifest_id
        )
        if current_manifest is None or current_manifest.version != certificate.manifest_version:
            return False
        if not self._custody_exists(certificate.pickup_request_id):
            return False
        return True

    def _settlement_acceptance_live(self, acceptance: SettlementAcceptance) -> bool:
        if acceptance.is_stale:
            return False
        settlement = self._current_of(
            self.config.settlements, "settlement_id", acceptance.settlement_id
        )
        if settlement is None or settlement.version != acceptance.settlement_version:
            return False
        if settlement.status != "FINAL":
            return False
        review = self._current_certificate_review(acceptance.certificate_id)
        if review is None or not self._certificate_review_live(review):
            return False
        return review.decision in ("ACCEPTED", "ACCEPTED_WITH_EXCEPTIONS")

    def _determination_for(self, asset_id: str) -> Optional[AssetDetermination]:
        for review in sorted(
            self.config.certificate_reviews.values(), key=lambda item: item.review_id
        ):
            if not self._certificate_review_live(review):
                continue
            if review.decision not in ("ACCEPTED", "ACCEPTED_WITH_EXCEPTIONS"):
                continue
            for determination in review.asset_determinations:
                if determination.asset_id == asset_id:
                    return determination
        return None

    def _disposition(self, asset_id: str) -> str:
        determination = self._determination_for(asset_id)
        if determination is not None:
            return "SANITIZED" if determination.determination == "SANITIZED" else "EXCEPTION"
        manifest = self._current_manifest_for_asset(asset_id)
        if manifest is not None:
            if self._custody_exists(manifest.pickup_request_id):
                return "IN_CUSTODY"
            return "ON_MANIFEST"
        release = self._current_release(asset_id)
        if release is not None and release.decision == "RELEASED":
            return "RELEASED"
        return "IN_INVENTORY"

    def _release_public(self, decision: AssetReleaseDecision) -> dict:
        return {
            "release_decision_id": decision.release_decision_id,
            "asset_id": decision.asset_id,
            "decision": decision.decision,
            "decided_at": decision.decided_at,
            "note": decision.note,
            "supersedes_release_decision_id": decision.supersedes_release_decision_id,
        }

    def _asset_public(self, asset: DecommissionedAsset) -> dict:
        release = self._current_release(asset.asset_id)
        manifest = self._current_manifest_for_asset(asset.asset_id)
        request = self._current_requested_pickup_for_asset(asset.asset_id)
        return {
            "asset_id": asset.asset_id,
            "asset_class": asset.asset_class,
            "manufacturer": asset.manufacturer,
            "model": asset.model,
            "serial_number": asset.serial_number,
            "data_classification": asset.data_classification,
            "sanitization_required": asset.sanitization_required,
            "site_id": asset.site_id,
            "decommissioned_at": asset.decommissioned_at,
            "disposition_status": self._disposition(asset.asset_id),
            "current_release": self._release_public(release) if release else None,
            "current_pickup_request_id": request.pickup_request_id if request else None,
            "current_manifest_id": manifest.manifest_id if manifest else None,
        }

    @staticmethod
    def _pickup_request_wire(version: PickupRequestVersion) -> dict:
        return {
            "pickup_request_id": version.pickup_request_id,
            "version": version.version,
            "supersedes_version": version.supersedes_version,
            "submitted_at": version.submitted_at,
            "requested_pickup_date": version.requested_pickup_date,
            "site_id": version.site_id,
            "site_name": version.site_name,
            "contact_name": version.contact_name,
            "contact_phone": version.contact_phone,
            "asset_count": version.asset_count,
            "asset_classes": list(version.asset_classes),
            "data_classification": version.data_classification,
            "special_handling": version.special_handling,
            "status": version.status,
        }

    @staticmethod
    def _manifest_wire(version: ManifestVersion) -> dict:
        return {
            "manifest_id": version.manifest_id,
            "version": version.version,
            "supersedes_version": version.supersedes_version,
            "pickup_request_id": version.pickup_request_id,
            "generated_at": version.generated_at,
            "asset_count": version.asset_count,
            "assets": [row.model_dump() for row in version.assets],
            "status": version.status,
        }

    def _pickup_request_public(self, version: PickupRequestVersion, current_version: Optional[int]) -> dict:
        payload = self._pickup_request_wire(version)
        payload["selected_asset_ids"] = list(version.selected_asset_ids)
        payload["is_current"] = current_version is not None and version.version == current_version
        return payload

    def _manifest_public(self, version: ManifestVersion, current_version: Optional[int]) -> dict:
        payload = self._manifest_wire(version)
        payload["is_current"] = current_version is not None and version.version == current_version
        return payload

    def _receipt_public(self, receipt: PickupReceipt, current_version: Optional[int]) -> dict:
        return {
            "pickup_receipt_id": receipt.pickup_receipt_id,
            "version": receipt.version,
            "supersedes_version": receipt.supersedes_version,
            "pickup_request_id": receipt.pickup_request_id,
            "site_id": receipt.site_id,
            "picked_up_at": receipt.picked_up_at,
            "asset_count": receipt.asset_count,
            "seal_number": receipt.seal_number,
            "seal_intact": receipt.seal_intact,
            "status": receipt.status,
            "is_current": current_version is not None and receipt.version == current_version,
        }

    def _certificate_public(self, certificate: DestructionCertificate, current_version: Optional[int]) -> dict:
        return {
            "certificate_id": certificate.certificate_id,
            "version": certificate.version,
            "supersedes_version": certificate.supersedes_version,
            "pickup_request_id": certificate.pickup_request_id,
            "manifest_id": certificate.manifest_id,
            "manifest_version": certificate.manifest_version,
            "delivery_id": certificate.delivery_id,
            "asset_count": certificate.asset_count,
            "sanitization_method": certificate.sanitization_method,
            "sanitization_standard": certificate.sanitization_standard,
            "completed_at": certificate.completed_at,
            "result": certificate.result,
            "exceptions": [item.model_dump() for item in certificate.exceptions],
            "status": certificate.status,
            "is_current": current_version is not None and certificate.version == current_version,
        }

    def _settlement_public(self, settlement: Settlement, current_version: Optional[int]) -> dict:
        return {
            "settlement_id": settlement.settlement_id,
            "version": settlement.version,
            "supersedes_version": settlement.supersedes_version,
            "pickup_request_id": settlement.pickup_request_id,
            "certificate_id": settlement.certificate_id,
            "asset_count": settlement.asset_count,
            "reuse_count": settlement.reuse_count,
            "recycle_count": settlement.recycle_count,
            "credit_amount": settlement.credit_amount,
            "currency": settlement.currency,
            "status": settlement.status,
            "is_current": current_version is not None and settlement.version == current_version,
        }

    def _custody_summary(self, acceptance: CustodyAcceptance) -> dict:
        return {
            "acceptance_id": acceptance.acceptance_id,
            "decision": acceptance.decision,
            "note": acceptance.note,
            "reviewed_at": acceptance.reviewed_at,
            "is_stale": not self._custody_acceptance_live(acceptance),
        }

    def _review_summary(self, review: CertificateReview) -> dict:
        return {
            "review_id": review.review_id,
            "decision": review.decision,
            "note": review.note,
            "reviewed_at": review.reviewed_at,
            "is_stale": not self._certificate_review_live(review),
            "delivery_verification": review.delivery_verification,
        }

    def _settlement_acceptance_summary(self, acceptance: SettlementAcceptance) -> dict:
        return {
            "acceptance_id": acceptance.acceptance_id,
            "decision": acceptance.decision,
            "note": acceptance.note,
            "reviewed_at": acceptance.reviewed_at,
            "is_stale": not self._settlement_acceptance_live(acceptance),
            "count_consistency": acceptance.count_consistency,
        }

    def _mark_pickup_dependents_stale(self, pickup_request_id: str) -> None:
        for acceptance in self.config.custody_acceptances.values():
            if acceptance.pickup_request_id == pickup_request_id:
                acceptance.is_stale = True
        for review in self.config.certificate_reviews.values():
            if review.pickup_request_id == pickup_request_id:
                review.is_stale = True
        for acceptance in self.config.settlement_acceptances.values():
            if acceptance.pickup_request_id == pickup_request_id:
                acceptance.is_stale = True

    def _mark_certificate_dependents_stale(self, pickup_request_id: str) -> None:
        for review in self.config.certificate_reviews.values():
            if review.pickup_request_id == pickup_request_id:
                review.is_stale = True
        for acceptance in self.config.settlement_acceptances.values():
            if acceptance.pickup_request_id == pickup_request_id:
                acceptance.is_stale = True

    def _validate_event_time(self, value: object, field: str) -> str:
        if not isinstance(value, str) or _parse_instant(value) is None:
            raise ToolRefusal(
                "invalid_{}".format(field),
                "{} must be an ISO 8601 UTC timestamp such as 2026-05-04T15:10:00Z.".format(field),
                field,
            )
        if _parse_instant(value) > self._now_dt():
            raise ToolRefusal(
                "future_{}".format(field),
                "{} must not be after the current time {}.".format(field, self._now()),
                field,
            )
        return value

    def _check_version_sequence(
        self,
        collection: dict,
        id_field: str,
        business_id: str,
        version: int,
        supersedes_version: Optional[int],
        label: str,
    ) -> None:
        existing = self._versions_of(collection, id_field, business_id)
        for record in existing:
            if record.version == version:
                raise ToolRefusal(
                    "duplicate_{}".format(label),
                    "{} {} version {} already exists; an exact duplicate import is refused.".format(
                        label, business_id, version
                    ),
                    "version",
                )
        if not existing:
            if version != 1:
                raise ToolRefusal(
                    "invalid_version_sequence",
                    "{} {} has no earlier versions, so the first imported version must be 1 with "
                    "supersedes_version null.".format(label, business_id),
                    "version",
                )
            if supersedes_version is not None:
                raise ToolRefusal(
                    "invalid_version_sequence",
                    "{} {} version 1 must have supersedes_version null.".format(label, business_id),
                    "supersedes_version",
                )
            return
        maximum = max(record.version for record in existing)
        if version != maximum + 1:
            raise ToolRefusal(
                "invalid_version_sequence",
                "{} {} must be imported as version {} (current maximum is {}).".format(
                    label, business_id, maximum + 1, maximum
                ),
                "version",
            )
        if supersedes_version != maximum:
            raise ToolRefusal(
                "invalid_version_sequence",
                "{} {} version {} must have supersedes_version {}.".format(
                    label, business_id, version, maximum
                ),
                "supersedes_version",
            )

    # ------------------------------------------------------------------ #
    # Asset inventory and release
    # ------------------------------------------------------------------ #

    @tool
    def register_decommissioned_asset(
        self,
        asset_id: str,
        asset_class: Literal["LAPTOP", "DESKTOP", "SERVER", "NETWORK"],
        manufacturer: str,
        model: str,
        serial_number: str,
        data_classification: Literal["PHI", "PII", "PUBLIC"],
        sanitization_required: Literal["PURGE", "DESTROY"],
        site_id: str,
        decommissioned_at: str,
    ) -> dict:
        """Register one retired hospital asset in the local inventory.

        The asset is created unreleased (disposition IN_INVENTORY); a separate
        record_asset_release call is required before it can be selected for a pickup
        request or a FINAL manifest. Nothing is written when the call is refused.

        Args:
            asset_id: Unique asset business identifier such as AST-0004.
            asset_class: LAPTOP, DESKTOP, SERVER or NETWORK.
            manufacturer: Equipment manufacturer, copied into manifest rows.
            model: Equipment model, copied into manifest rows.
            serial_number: Serialized asset identifier, copied into manifest rows.
            data_classification: PHI, PII or PUBLIC.
            sanitization_required: PURGE or DESTROY.
            site_id: Origin site; must be SITE-TVH-01.
            decommissioned_at: ISO 8601 UTC event time, not after the environment clock.

        Returns:
            The stored asset with every inventory field, derived disposition_status and
            current_release (null until released).
        """
        try:
            _need_str(asset_id, "asset_id")
            if asset_id in self.config.assets:
                raise ToolRefusal(
                    "duplicate_asset_id", "Asset {} already exists.".format(asset_id), "asset_id"
                )
            _need_enum(asset_class, ASSET_CLASSES, "asset_class")
            _need_enum(data_classification, DATA_CLASSIFICATIONS, "data_classification")
            _need_enum(sanitization_required, SANITIZATION_REQUIREMENTS, "sanitization_required")
            if site_id != SITE_TVH:
                raise ToolRefusal(
                    "invalid_site_id",
                    "This operator may only register assets at {}.".format(SITE_TVH),
                    "site_id",
                )
            for field, value in (
                ("manufacturer", manufacturer),
                ("model", model),
                ("serial_number", serial_number),
            ):
                if not isinstance(value, str) or not value.strip():
                    raise ToolRefusal(
                        "invalid_{}".format(field),
                        "{} must be a non-empty string.".format(field),
                        field,
                    )
            self._validate_event_time(decommissioned_at, "decommissioned_at")
            asset = DecommissionedAsset(
                asset_id=asset_id,
                asset_class=asset_class,
                manufacturer=manufacturer,
                model=model,
                serial_number=serial_number,
                data_classification=data_classification,
                sanitization_required=sanitization_required,
                site_id=site_id,
                decommissioned_at=decommissioned_at,
            )
            self.config.assets[asset_id] = asset
            return self._asset_public(asset)
        except ToolRefusal as refusal:
            return refusal.envelope()

    @tool
    def update_decommissioned_asset(
        self,
        asset_id: str,
        asset_class: Optional[Literal["LAPTOP", "DESKTOP", "SERVER", "NETWORK"]] = None,
        manufacturer: Optional[str] = None,
        model: Optional[str] = None,
        serial_number: Optional[str] = None,
        data_classification: Optional[Literal["PHI", "PII", "PUBLIC"]] = None,
        sanitization_required: Optional[Literal["PURGE", "DESTROY"]] = None,
        decommissioned_at: Optional[str] = None,
    ) -> dict:
        """Correct inventory facts for an asset that is not yet in custody or sanitized.

        Only supplied fields change and at least one must be supplied. An asset already
        covered by a current PICKED_UP receipt or by an accepted destruction certificate
        cannot be edited; already exported manifest versions are never altered.

        Args:
            asset_id: Asset to update.
            asset_class: LAPTOP, DESKTOP, SERVER or NETWORK.
            manufacturer: Corrected manufacturer.
            model: Corrected model.
            serial_number: Corrected serial number.
            data_classification: PHI, PII or PUBLIC.
            sanitization_required: PURGE or DESTROY.
            decommissioned_at: Corrected ISO 8601 UTC event time, not after the clock.

        Returns:
            The updated asset with every inventory field, current_release and derived
            disposition_status.
        """
        try:
            _need_str(asset_id, "asset_id")
            asset = self.config.assets.get(asset_id)
            if asset is None:
                raise ToolRefusal(
                    "unknown_asset", "Asset {} is not in the inventory.".format(asset_id), "asset_id"
                )
            changes: Dict[str, object] = {}
            if asset_class is not None:
                changes["asset_class"] = _need_enum(asset_class, ASSET_CLASSES, "asset_class")
            if manufacturer is not None:
                if not isinstance(manufacturer, str) or not manufacturer.strip():
                    raise ToolRefusal(
                        "invalid_manufacturer", "manufacturer must be a non-empty string.", "manufacturer"
                    )
                changes["manufacturer"] = manufacturer
            if model is not None:
                if not isinstance(model, str) or not model.strip():
                    raise ToolRefusal("invalid_model", "model must be a non-empty string.", "model")
                changes["model"] = model
            if serial_number is not None:
                if not isinstance(serial_number, str) or not serial_number.strip():
                    raise ToolRefusal(
                        "invalid_serial_number",
                        "serial_number must be a non-empty string.",
                        "serial_number",
                    )
                changes["serial_number"] = serial_number
            if data_classification is not None:
                changes["data_classification"] = _need_enum(
                    data_classification, DATA_CLASSIFICATIONS, "data_classification"
                )
            if sanitization_required is not None:
                changes["sanitization_required"] = _need_enum(
                    sanitization_required, SANITIZATION_REQUIREMENTS, "sanitization_required"
                )
            if decommissioned_at is not None:
                changes["decommissioned_at"] = self._validate_event_time(
                    decommissioned_at, "decommissioned_at"
                )
            if not changes:
                raise ToolRefusal(
                    "no_fields_supplied",
                    "Supply at least one field to update; nothing was supplied.",
                )
            if self._determination_for(asset_id) is not None:
                raise ToolRefusal(
                    "asset_already_sanitized",
                    "Asset {} is covered by an accepted destruction certificate; inventory facts "
                    "can no longer be corrected.".format(asset_id),
                    "asset_id",
                )
            manifest = self._current_manifest_for_asset(asset_id)
            if manifest is not None and self._custody_exists(manifest.pickup_request_id):
                raise ToolRefusal(
                    "asset_in_custody",
                    "Asset {} has a current PICKED_UP receipt on pickup request {}; after custody "
                    "record discrepancies as destruction-certificate exceptions.".format(
                        asset_id, manifest.pickup_request_id
                    ),
                    "asset_id",
                )
            merged = asset.model_dump()
            merged.update(changes)
            updated = DecommissionedAsset(**merged)
            self.config.assets[asset_id] = updated
            return self._asset_public(updated)
        except ToolRefusal as refusal:
            return refusal.envelope()

    @tool
    def record_asset_release(
        self,
        asset_id: str,
        decision: Literal["RELEASED", "REVOKED"],
        note: str,
    ) -> dict:
        """Record the hospital's release authorization for one asset.

        A RELEASED decision is the gate for pickup-request and FINAL manifest inclusion; a
        new decision supersedes the prior current decision for the same asset. REVOKED is
        refused once the asset is on a current FINAL manifest or in custody.

        Args:
            asset_id: Asset being released or revoked.
            decision: RELEASED or REVOKED.
            note: Operator note retained with the decision.

        Returns:
            The new decision with is_current true and supersedes_release_decision_id naming
            the prior current decision, or null.
        """
        try:
            _need_str(asset_id, "asset_id")
            if asset_id not in self.config.assets:
                raise ToolRefusal(
                    "unknown_asset", "Asset {} is not in the inventory.".format(asset_id), "asset_id"
                )
            _need_enum(decision, ("RELEASED", "REVOKED"), "decision")
            if not isinstance(note, str):
                raise ToolRefusal("invalid_note", "note must be a string.", "note")
            if decision == "REVOKED":
                manifest = self._current_manifest_for_asset(asset_id)
                if manifest is not None:
                    raise ToolRefusal(
                        "asset_on_final_manifest",
                        "Asset {} is on current FINAL manifest {}; revoke it only before it is "
                        "manifested.".format(asset_id, manifest.manifest_id),
                        "asset_id",
                    )
            prior = self._current_release(asset_id)
            decision_id, next_seq = self._alloc(
                self.config.release_seq,
                "REL-",
                set(self.config.release_decisions.keys()),
            )
            record = AssetReleaseDecision(
                release_decision_id=decision_id,
                asset_id=asset_id,
                decision=decision,
                decided_at=self._now(),
                note=note,
                supersedes_release_decision_id=prior.release_decision_id if prior else None,
                is_current=True,
            )
            for existing in self.config.release_decisions.values():
                if existing.asset_id == asset_id and existing.is_current:
                    existing.is_current = False
            self.config.release_decisions[decision_id] = record
            self.config.release_seq = next_seq
            payload = self._release_public(record)
            payload["is_current"] = True
            return payload
        except ToolRefusal as refusal:
            return refusal.envelope()

    # ------------------------------------------------------------------ #
    # Pickup requests
    # ------------------------------------------------------------------ #

    @tool
    def save_pickup_request_draft(
        self,
        pickup_request_id: str,
        requested_pickup_date: str,
        contact_name: str,
        contact_phone: str,
        asset_ids: List[str],
        special_handling: Literal["SEALED_CONTAINER", "STANDARD"],
    ) -> dict:
        """Create or replace the unsent draft of a pickup request.

        Every selected asset must exist, be at SITE-TVH-01, have a current RELEASED
        decision, and not already sit on another current REQUESTED pickup request or
        another current FINAL manifest. asset_count, asset_classes and data_classification
        are derived from the selection. For an identifier that already has exported
        versions the current version must still be REQUESTED with no custody recorded, and
        the selected asset set and requested_pickup_date must stay unchanged.

        Args:
            pickup_request_id: Pickup request identifier to draft or correct.
            requested_pickup_date: America/Boise calendar date such as 2026-05-05, not
                before the current Boise date.
            contact_name: Hospital pickup contact name.
            contact_phone: Hospital pickup contact phone.
            asset_ids: Selected released asset identifiers; at least one, no duplicates.
            special_handling: SEALED_CONTAINER or STANDARD.

        Returns:
            The pickup_request_id and the stored draft with derived asset_count,
            asset_classes and data_classification.
        """
        try:
            _need_str(pickup_request_id, "pickup_request_id")
            parsed_date = _parse_calendar_date(requested_pickup_date)
            if parsed_date is None:
                raise ToolRefusal(
                    "invalid_requested_pickup_date",
                    "requested_pickup_date must be an America/Boise calendar date such as "
                    "2026-05-05.",
                    "requested_pickup_date",
                )
            if parsed_date < _boise_local(self._now_dt()).date():
                raise ToolRefusal(
                    "past_requested_pickup_date",
                    "requested_pickup_date {} is before today's Boise date {}.".format(
                        requested_pickup_date, _boise_local(self._now_dt()).date().isoformat()
                    ),
                    "requested_pickup_date",
                )
            _need_enum(special_handling, SPECIAL_HANDLING_VALUES, "special_handling")
            for field, value in (("contact_name", contact_name), ("contact_phone", contact_phone)):
                if not isinstance(value, str) or not value.strip():
                    raise ToolRefusal(
                        "invalid_{}".format(field),
                        "{} must be a non-empty string.".format(field),
                        field,
                    )
            selection = _need_id_list(asset_ids, "asset_ids")

            current = self._current_of(
                self.config.pickup_request_versions, "pickup_request_id", pickup_request_id
            )
            if current is not None:
                if current.status == "CANCELLED":
                    raise ToolRefusal(
                        "pickup_request_cancelled",
                        "Pickup request {} is CANCELLED; use a new pickup_request_id.".format(
                            pickup_request_id
                        ),
                        "pickup_request_id",
                    )
                if self._custody_exists(pickup_request_id):
                    raise ToolRefusal(
                        "custody_recorded",
                        "Pickup request {} already has a current PICKED_UP receipt; its batch can no "
                        "longer be re-drafted.".format(pickup_request_id),
                        "pickup_request_id",
                    )
                if requested_pickup_date != current.requested_pickup_date:
                    raise ToolRefusal(
                        "pickup_date_change_requires_new_id",
                        "Requested pickup date for {} is fixed at {}; changing it requires "
                        "cancelling this pickup request and issuing a new pickup_request_id.".format(
                            pickup_request_id, current.requested_pickup_date
                        ),
                        "requested_pickup_date",
                    )
                if set(selection) != set(current.selected_asset_ids):
                    raise ToolRefusal(
                        "subject_change_requires_new_id",
                        "The selected asset set of {} is fixed at {}; changing it requires "
                        "cancelling this pickup request and issuing a new pickup_request_id.".format(
                            pickup_request_id, sorted(current.selected_asset_ids)
                        ),
                        "asset_ids",
                    )

            classes: List[str] = []
            strongest = "PUBLIC"
            for aid in selection:
                asset = self.config.assets.get(aid)
                if asset is None:
                    raise ToolRefusal(
                        "unknown_asset", "Asset {} is not in the inventory.".format(aid), "asset_ids"
                    )
                release = self._current_release(aid)
                if release is None or release.decision != "RELEASED":
                    raise ToolRefusal(
                        "asset_not_released",
                        "Asset {} has no current RELEASED decision; record one with "
                        "record_asset_release first.".format(aid),
                        "asset_ids",
                    )
                other_request = self._asset_on_requested_pickup(aid, pickup_request_id)
                if other_request is not None:
                    raise ToolRefusal(
                        "asset_double_allocated",
                        "Asset {} is already on current pickup request {}.".format(aid, other_request),
                        "asset_ids",
                    )
                other_manifest = self._manifest_containing(aid, None)
                if other_manifest is not None and other_manifest.pickup_request_id != pickup_request_id:
                    raise ToolRefusal(
                        "asset_double_allocated",
                        "Asset {} is already on current FINAL manifest {}.".format(
                            aid, other_manifest.manifest_id
                        ),
                        "asset_ids",
                    )
                if asset.asset_class not in classes:
                    classes.append(asset.asset_class)
                if CLASSIFICATION_RANK[asset.data_classification] > CLASSIFICATION_RANK[strongest]:
                    strongest = asset.data_classification

            draft = PickupRequestDraft(
                pickup_request_id=pickup_request_id,
                requested_pickup_date=requested_pickup_date,
                contact_name=contact_name,
                contact_phone=contact_phone,
                asset_ids=selection,
                asset_count=len(selection),
                asset_classes=classes,
                data_classification=strongest,
                special_handling=special_handling,
            )
            self.config.pickup_request_drafts[pickup_request_id] = draft
            return {"pickup_request_id": pickup_request_id, "draft": draft.model_dump()}
        except ToolRefusal as refusal:
            return refusal.envelope()

    @tool
    def discard_pickup_request_draft(self, pickup_request_id: str) -> dict:
        """Discard the unsent draft of a pickup request so wrong data is never exported.

        An identifier with no exported versions disappears entirely and becomes reusable;
        an identifier with exported versions keeps every immutable version.

        Args:
            pickup_request_id: Pickup request whose unsent draft is discarded.

        Returns:
            discarded true, the pickup_request_id, and exported_versions counting the
            immutable versions that remain.
        """
        try:
            _need_str(pickup_request_id, "pickup_request_id")
            if pickup_request_id not in self.config.pickup_request_drafts:
                raise ToolRefusal(
                    "no_draft",
                    "Pickup request {} has no unsent draft to discard.".format(pickup_request_id),
                    "pickup_request_id",
                )
            del self.config.pickup_request_drafts[pickup_request_id]
            exported = len(
                self._versions_of(
                    self.config.pickup_request_versions, "pickup_request_id", pickup_request_id
                )
            )
            return {
                "discarded": True,
                "pickup_request_id": pickup_request_id,
                "exported_versions": exported,
            }
        except ToolRefusal as refusal:
            return refusal.envelope()

    @tool
    def export_pickup_request(self, pickup_request_id: str, cancel: bool = False) -> dict:
        """Emit the next pickup-request wire version to Snake River Secure Logistics.

        With cancel false the unsent draft is exported as version 1 or the next version of
        the same identifier, status REQUESTED, stamped submitted_at from the environment
        clock. With cancel true the current version's business fields are re-emitted with
        status CANCELLED. Both refuse when custody is already recorded or the request is
        already CANCELLED. The returned object is the wire payload only.

        Args:
            pickup_request_id: Pickup request to export or cancel.
            cancel: When true emit a CANCELLED version instead of exporting the draft.

        Returns:
            The exported wire version: pickup_request_id, version, supersedes_version,
            submitted_at, requested_pickup_date, site_id, site_name, contact details,
            asset_count, asset_classes, data_classification, special_handling, status.
        """
        try:
            _need_str(pickup_request_id, "pickup_request_id")
            _need_bool(cancel, "cancel")
            current = self._current_of(
                self.config.pickup_request_versions, "pickup_request_id", pickup_request_id
            )
            if cancel:
                if current is None:
                    raise ToolRefusal(
                        "no_current_version",
                        "Pickup request {} has no exported version to cancel.".format(
                            pickup_request_id
                        ),
                        "pickup_request_id",
                    )
                if current.status == "CANCELLED":
                    raise ToolRefusal(
                        "already_cancelled",
                        "Pickup request {} is already CANCELLED.".format(pickup_request_id),
                        "pickup_request_id",
                    )
                if self._custody_exists(pickup_request_id):
                    raise ToolRefusal(
                        "custody_recorded",
                        "Pickup request {} already has a current PICKED_UP receipt and cannot be "
                        "cancelled.".format(pickup_request_id),
                        "pickup_request_id",
                    )
                next_version = current.version + 1
                cancelled = PickupRequestVersion(
                    version_key=_vkey(pickup_request_id, next_version),
                    pickup_request_id=pickup_request_id,
                    version=next_version,
                    supersedes_version=current.version,
                    submitted_at=self._now(),
                    requested_pickup_date=current.requested_pickup_date,
                    site_id=current.site_id,
                    site_name=current.site_name,
                    contact_name=current.contact_name,
                    contact_phone=current.contact_phone,
                    asset_count=current.asset_count,
                    asset_classes=list(current.asset_classes),
                    data_classification=current.data_classification,
                    special_handling=current.special_handling,
                    status="CANCELLED",
                    selected_asset_ids=list(current.selected_asset_ids),
                )
                self.config.pickup_request_versions[cancelled.version_key] = cancelled
                self.config.pickup_request_drafts.pop(pickup_request_id, None)
                return self._pickup_request_wire(cancelled)

            draft = self.config.pickup_request_drafts.get(pickup_request_id)
            if draft is None:
                raise ToolRefusal(
                    "no_draft",
                    "Pickup request {} has no unsent draft to export; save a draft first.".format(
                        pickup_request_id
                    ),
                    "pickup_request_id",
                )
            if current is not None:
                if current.status == "CANCELLED":
                    raise ToolRefusal(
                        "pickup_request_cancelled",
                        "Pickup request {} is CANCELLED; use a new pickup_request_id.".format(
                            pickup_request_id
                        ),
                        "pickup_request_id",
                    )
                if self._custody_exists(pickup_request_id):
                    raise ToolRefusal(
                        "custody_recorded",
                        "Pickup request {} already has a current PICKED_UP receipt.".format(
                            pickup_request_id
                        ),
                        "pickup_request_id",
                    )
                if draft.requested_pickup_date != current.requested_pickup_date:
                    raise ToolRefusal(
                        "pickup_date_change_requires_new_id",
                        "Requested pickup date for {} is fixed at {}.".format(
                            pickup_request_id, current.requested_pickup_date
                        ),
                        "requested_pickup_date",
                    )
                if set(draft.asset_ids) != set(current.selected_asset_ids):
                    raise ToolRefusal(
                        "subject_change_requires_new_id",
                        "The selected asset set of {} is fixed at {}.".format(
                            pickup_request_id, sorted(current.selected_asset_ids)
                        ),
                        "asset_ids",
                    )
            for aid in draft.asset_ids:
                asset = self.config.assets.get(aid)
                if asset is None:
                    raise ToolRefusal(
                        "unknown_asset", "Asset {} is not in the inventory.".format(aid), "asset_ids"
                    )
                release = self._current_release(aid)
                if release is None or release.decision != "RELEASED":
                    raise ToolRefusal(
                        "asset_not_released",
                        "Asset {} no longer has a current RELEASED decision.".format(aid),
                        "asset_ids",
                    )
                other_request = self._asset_on_requested_pickup(aid, pickup_request_id)
                if other_request is not None:
                    raise ToolRefusal(
                        "asset_double_allocated",
                        "Asset {} is already on current pickup request {}.".format(aid, other_request),
                        "asset_ids",
                    )
                other_manifest = self._manifest_containing(aid, None)
                if other_manifest is not None and other_manifest.pickup_request_id != pickup_request_id:
                    raise ToolRefusal(
                        "asset_double_allocated",
                        "Asset {} is already on current FINAL manifest {}.".format(
                            aid, other_manifest.manifest_id
                        ),
                        "asset_ids",
                    )
            next_version = 1 if current is None else current.version + 1
            exported = PickupRequestVersion(
                version_key=_vkey(pickup_request_id, next_version),
                pickup_request_id=pickup_request_id,
                version=next_version,
                supersedes_version=None if current is None else current.version,
                submitted_at=self._now(),
                requested_pickup_date=draft.requested_pickup_date,
                site_id=SITE_TVH,
                site_name=SITE_NAMES[SITE_TVH],
                contact_name=draft.contact_name,
                contact_phone=draft.contact_phone,
                asset_count=draft.asset_count,
                asset_classes=list(draft.asset_classes),
                data_classification=draft.data_classification,
                special_handling=draft.special_handling,
                status="REQUESTED",
                selected_asset_ids=list(draft.asset_ids),
            )
            self.config.pickup_request_versions[exported.version_key] = exported
            self.config.pickup_request_drafts.pop(pickup_request_id, None)
            return self._pickup_request_wire(exported)
        except ToolRefusal as refusal:
            return refusal.envelope()

    # ------------------------------------------------------------------ #
    # Asset manifests
    # ------------------------------------------------------------------ #

    @tool
    def save_asset_manifest_draft(
        self,
        manifest_id: str,
        pickup_request_id: str,
        asset_ids: List[str],
    ) -> dict:
        """Create or replace the unsent draft of an asset manifest.

        The cited pickup request must have a current REQUESTED version, and every asset
        must exist, be at SITE-TVH-01, carry a current RELEASED decision and not already
        sit on another current FINAL manifest. For an identifier with exported versions the
        current version must be FINAL, no custody may be recorded for its pickup request,
        and the cited pickup request and asset set must stay unchanged.

        Args:
            manifest_id: Manifest identifier to draft or correct.
            pickup_request_id: Pickup request cited by the manifest.
            asset_ids: Serialized assets to itemize; at least one, no duplicates.

        Returns:
            The manifest_id and the stored draft with its pickup_request_id and asset_ids.
        """
        try:
            _need_str(manifest_id, "manifest_id")
            _need_str(pickup_request_id, "pickup_request_id")
            selection = _need_id_list(asset_ids, "asset_ids")
            current_request = self._current_of(
                self.config.pickup_request_versions, "pickup_request_id", pickup_request_id
            )
            if current_request is None:
                raise ToolRefusal(
                    "unknown_pickup_request",
                    "Pickup request {} has no exported version; export it before citing it.".format(
                        pickup_request_id
                    ),
                    "pickup_request_id",
                )
            if current_request.status != "REQUESTED":
                raise ToolRefusal(
                    "pickup_request_not_requested",
                    "Pickup request {} is {}; only a current REQUESTED request can be "
                    "manifested.".format(pickup_request_id, current_request.status),
                    "pickup_request_id",
                )
            current = self._current_of(
                self.config.manifest_versions, "manifest_id", manifest_id
            )
            if current is not None:
                if current.status != "FINAL":
                    raise ToolRefusal(
                        "manifest_void",
                        "Manifest {} is VOID; issue a new manifest_id for the corrected "
                        "subject.".format(manifest_id),
                        "manifest_id",
                    )
                if self._custody_exists(current.pickup_request_id):
                    raise ToolRefusal(
                        "custody_recorded",
                        "Manifest {} can no longer be amended because pickup request {} has a "
                        "current PICKED_UP receipt; record discrepancies as destruction-certificate "
                        "exceptions.".format(manifest_id, current.pickup_request_id),
                        "manifest_id",
                    )
                if pickup_request_id != current.pickup_request_id:
                    raise ToolRefusal(
                        "subject_change_requires_new_id",
                        "Manifest {} cites pickup request {}; changing the cited pickup request "
                        "requires voiding it and issuing a new manifest_id.".format(
                            manifest_id, current.pickup_request_id
                        ),
                        "pickup_request_id",
                    )
                if set(selection) != {row.asset_id for row in current.assets}:
                    raise ToolRefusal(
                        "subject_change_requires_new_id",
                        "Manifest {} itemizes {}; changing the asset set requires voiding it and "
                        "issuing a new manifest_id.".format(
                            manifest_id, [row.asset_id for row in current.assets]
                        ),
                        "asset_ids",
                    )
            for aid in selection:
                if aid not in self.config.assets:
                    raise ToolRefusal(
                        "unknown_asset", "Asset {} is not in the inventory.".format(aid), "asset_ids"
                    )
                release = self._current_release(aid)
                if release is None or release.decision != "RELEASED":
                    raise ToolRefusal(
                        "asset_not_released",
                        "Asset {} has no current RELEASED decision.".format(aid),
                        "asset_ids",
                    )
                other = self._manifest_containing(aid, manifest_id)
                if other is not None:
                    raise ToolRefusal(
                        "asset_double_allocated",
                        "Asset {} is already on current FINAL manifest {}.".format(
                            aid, other.manifest_id
                        ),
                        "asset_ids",
                    )
            draft = ManifestDraft(
                manifest_id=manifest_id,
                pickup_request_id=pickup_request_id,
                asset_ids=selection,
            )
            self.config.manifest_drafts[manifest_id] = draft
            return {"manifest_id": manifest_id, "draft": draft.model_dump()}
        except ToolRefusal as refusal:
            return refusal.envelope()

    @tool
    def discard_asset_manifest_draft(self, manifest_id: str) -> dict:
        """Discard the unsent draft of an asset manifest so wrong data is never exported.

        An identifier with no exported versions disappears entirely and becomes reusable;
        an identifier with exported versions keeps every immutable version.

        Args:
            manifest_id: Manifest whose unsent draft is discarded.

        Returns:
            discarded true, the manifest_id, and exported_versions counting the immutable
            versions that remain.
        """
        try:
            _need_str(manifest_id, "manifest_id")
            if manifest_id not in self.config.manifest_drafts:
                raise ToolRefusal(
                    "no_draft",
                    "Manifest {} has no unsent draft to discard.".format(manifest_id),
                    "manifest_id",
                )
            del self.config.manifest_drafts[manifest_id]
            exported = len(
                self._versions_of(self.config.manifest_versions, "manifest_id", manifest_id)
            )
            return {
                "discarded": True,
                "manifest_id": manifest_id,
                "exported_versions": exported,
            }
        except ToolRefusal as refusal:
            return refusal.envelope()

    @tool
    def export_asset_manifest(self, manifest_id: str, void: bool = False) -> dict:
        """Emit the next asset-manifest wire version to Boise Asset Recovery.

        With void false the unsent draft becomes version 1 or the next version of the same
        identifier, status FINAL, generated_at stamped from the environment clock, and its
        asset rows copied from the current inventory. With void true the current version's
        business fields are re-emitted with status VOID. Both refuse once a current
        PICKED_UP receipt exists for the cited pickup request. The returned object is the
        wire payload only.

        Args:
            manifest_id: Manifest to export or void.
            void: When true emit a VOID version instead of exporting the draft.

        Returns:
            The exported wire version: manifest_id, version, supersedes_version,
            pickup_request_id, generated_at, asset_count, assets rows and status.
        """
        try:
            _need_str(manifest_id, "manifest_id")
            _need_bool(void, "void")
            current = self._current_of(self.config.manifest_versions, "manifest_id", manifest_id)
            if void:
                if current is None:
                    raise ToolRefusal(
                        "no_current_version",
                        "Manifest {} has no exported version to void.".format(manifest_id),
                        "manifest_id",
                    )
                if current.status != "FINAL":
                    raise ToolRefusal(
                        "already_void",
                        "Manifest {} is already VOID.".format(manifest_id),
                        "manifest_id",
                    )
                if self._custody_exists(current.pickup_request_id):
                    raise ToolRefusal(
                        "post_custody_correction",
                        "Manifest {} cannot be voided because pickup request {} has a current "
                        "PICKED_UP receipt; record discrepancies as destruction-certificate "
                        "exceptions.".format(manifest_id, current.pickup_request_id),
                        "manifest_id",
                    )
                next_version = current.version + 1
                voided = ManifestVersion(
                    version_key=_vkey(manifest_id, next_version),
                    manifest_id=manifest_id,
                    version=next_version,
                    supersedes_version=current.version,
                    pickup_request_id=current.pickup_request_id,
                    generated_at=self._now(),
                    asset_count=current.asset_count,
                    assets=[row.model_copy() for row in current.assets],
                    status="VOID",
                )
                self.config.manifest_versions[voided.version_key] = voided
                self.config.manifest_drafts.pop(manifest_id, None)
                self._mark_certificate_dependents_stale(current.pickup_request_id)
                return self._manifest_wire(voided)

            draft = self.config.manifest_drafts.get(manifest_id)
            if draft is None:
                raise ToolRefusal(
                    "no_draft",
                    "Manifest {} has no unsent draft to export; save a draft first.".format(
                        manifest_id
                    ),
                    "manifest_id",
                )
            current_request = self._current_of(
                self.config.pickup_request_versions, "pickup_request_id", draft.pickup_request_id
            )
            if current_request is None:
                raise ToolRefusal(
                    "unknown_pickup_request",
                    "Pickup request {} has no exported version.".format(draft.pickup_request_id),
                    "pickup_request_id",
                )
            if current_request.status != "REQUESTED":
                raise ToolRefusal(
                    "pickup_request_not_requested",
                    "Pickup request {} is {}; only a current REQUESTED request can be "
                    "manifested.".format(draft.pickup_request_id, current_request.status),
                    "pickup_request_id",
                )
            if self._custody_exists(draft.pickup_request_id):
                raise ToolRefusal(
                    "post_custody_correction",
                    "Pickup request {} already has a current PICKED_UP receipt; a manifest can no "
                    "longer be issued or corrected for it.".format(draft.pickup_request_id),
                    "manifest_id",
                )
            if current is not None:
                if current.status != "FINAL":
                    raise ToolRefusal(
                        "manifest_void",
                        "Manifest {} is VOID; issue a new manifest_id.".format(manifest_id),
                        "manifest_id",
                    )
                if draft.pickup_request_id != current.pickup_request_id:
                    raise ToolRefusal(
                        "subject_change_requires_new_id",
                        "Manifest {} cites pickup request {}; changing it requires voiding the "
                        "manifest and issuing a new manifest_id.".format(
                            manifest_id, current.pickup_request_id
                        ),
                        "pickup_request_id",
                    )
                if set(draft.asset_ids) != {row.asset_id for row in current.assets}:
                    raise ToolRefusal(
                        "subject_change_requires_new_id",
                        "Manifest {} itemizes {}; changing it requires voiding the manifest and "
                        "issuing a new manifest_id.".format(
                            manifest_id, [row.asset_id for row in current.assets]
                        ),
                        "asset_ids",
                    )
            rows: List[ManifestAssetRow] = []
            classes: List[str] = []
            for aid in draft.asset_ids:
                asset = self.config.assets.get(aid)
                if asset is None:
                    raise ToolRefusal(
                        "unknown_asset", "Asset {} is not in the inventory.".format(aid), "asset_ids"
                    )
                release = self._current_release(aid)
                if release is None or release.decision != "RELEASED":
                    raise ToolRefusal(
                        "asset_not_released",
                        "Asset {} no longer has a current RELEASED decision.".format(aid),
                        "asset_ids",
                    )
                if aid not in current_request.selected_asset_ids:
                    raise ToolRefusal(
                        "asset_not_on_pickup_request",
                        "Asset {} is not part of pickup request {}; the manifest may itemize only "
                        "that request's assets.".format(aid, draft.pickup_request_id),
                        "asset_ids",
                    )
                other = self._manifest_containing(aid, manifest_id)
                if other is not None:
                    raise ToolRefusal(
                        "asset_double_allocated",
                        "Asset {} is already on current FINAL manifest {}.".format(
                            aid, other.manifest_id
                        ),
                        "asset_ids",
                    )
                rows.append(
                    ManifestAssetRow(
                        asset_id=asset.asset_id,
                        asset_class=asset.asset_class,
                        manufacturer=asset.manufacturer,
                        model=asset.model,
                        serial_number=asset.serial_number,
                        data_classification=asset.data_classification,
                        sanitization_required=asset.sanitization_required,
                    )
                )
                if asset.asset_class not in classes:
                    classes.append(asset.asset_class)
            if len(rows) != current_request.asset_count:
                raise ToolRefusal(
                    "asset_count_mismatch",
                    "Manifest itemizes {} assets but pickup request {} covers {}.".format(
                        len(rows), draft.pickup_request_id, current_request.asset_count
                    ),
                    "asset_ids",
                )
            if set(classes) != set(current_request.asset_classes):
                raise ToolRefusal(
                    "asset_class_mismatch",
                    "Manifest asset classes {} do not match pickup request {} classes {}.".format(
                        sorted(classes),
                        draft.pickup_request_id,
                        sorted(current_request.asset_classes),
                    ),
                    "asset_ids",
                )
            generated_at = self._now()
            request_submitted = _parse_instant(current_request.submitted_at)
            if request_submitted is not None and _parse_instant(generated_at) < request_submitted:
                raise ToolRefusal(
                    "generated_before_pickup_request",
                    "generated_at {} is before pickup request {} submitted_at {}.".format(
                        generated_at, draft.pickup_request_id, current_request.submitted_at
                    ),
                )
            next_version = 1 if current is None else current.version + 1
            exported = ManifestVersion(
                version_key=_vkey(manifest_id, next_version),
                manifest_id=manifest_id,
                version=next_version,
                supersedes_version=None if current is None else current.version,
                pickup_request_id=draft.pickup_request_id,
                generated_at=generated_at,
                asset_count=len(rows),
                assets=rows,
                status="FINAL",
            )
            self.config.manifest_versions[exported.version_key] = exported
            self.config.manifest_drafts.pop(manifest_id, None)
            self._mark_certificate_dependents_stale(draft.pickup_request_id)
            return self._manifest_wire(exported)
        except ToolRefusal as refusal:
            return refusal.envelope()

    # ------------------------------------------------------------------ #
    # Pickup receipt import and review
    # ------------------------------------------------------------------ #

    @tool
    def import_pickup_receipt(
        self,
        pickup_receipt_id: str,
        version: int,
        supersedes_version: Optional[int],
        pickup_request_id: str,
        site_id: str,
        picked_up_at: str,
        asset_count: int,
        seal_number: str,
        seal_intact: bool,
        status: Literal["PICKED_UP", "VOID"],
    ) -> dict:
        """Import one Snake River Secure Logistics pickup receipt version verbatim.

        The receipt proves physical custody only, never data sanitization. Version 1 needs
        supersedes_version null; later versions must be the current maximum plus one and
        name that maximum. An exact duplicate identifier and version is refused without any
        write. Importing a version staleness-marks the hospital's custody, certificate and
        settlement reviews for the same pickup request; re-review is then required.

        Args:
            pickup_receipt_id: Wire pickup receipt identifier.
            version: Wire version starting at 1.
            supersedes_version: Immediately previous version, or null for the first version.
            pickup_request_id: Pickup request cited by the receipt.
            site_id: Pickup site; must be SITE-TVH-01.
            picked_up_at: ISO 8601 UTC pickup time, not after the environment clock.
            asset_count: Integer count of assets physically picked up, at least 1.
            seal_number: Carrier seal identifier.
            seal_intact: Whether the carrier reports the seal intact.
            status: PICKED_UP or VOID.

        Returns:
            The stored pickup_receipt_id, version, status, is_current, stored and
            review_required flags.
        """
        try:
            _need_str(pickup_receipt_id, "pickup_receipt_id")
            _need_int(version, "version", 1)
            if supersedes_version is not None:
                _need_int(supersedes_version, "supersedes_version", 1)
            _need_str(pickup_request_id, "pickup_request_id")
            if site_id != SITE_TVH:
                raise ToolRefusal(
                    "invalid_site_id",
                    "Pickup receipts for this hospital must cite {}.".format(SITE_TVH),
                    "site_id",
                )
            self._validate_event_time(picked_up_at, "picked_up_at")
            _need_int(asset_count, "asset_count", 1)
            _need_str(seal_number, "seal_number")
            _need_bool(seal_intact, "seal_intact")
            _need_enum(status, ("PICKED_UP", "VOID"), "status")
            if not self._versions_of(
                self.config.pickup_request_versions, "pickup_request_id", pickup_request_id
            ):
                raise ToolRefusal(
                    "unknown_pickup_request",
                    "Pickup receipt cites unknown pickup request {}.".format(pickup_request_id),
                    "pickup_request_id",
                )
            self._check_version_sequence(
                self.config.pickup_receipts,
                "pickup_receipt_id",
                pickup_receipt_id,
                version,
                supersedes_version,
                "pickup_receipt",
            )
            record = PickupReceipt(
                version_key=_vkey(pickup_receipt_id, version),
                pickup_receipt_id=pickup_receipt_id,
                version=version,
                supersedes_version=supersedes_version,
                pickup_request_id=pickup_request_id,
                site_id=site_id,
                picked_up_at=picked_up_at,
                asset_count=asset_count,
                seal_number=seal_number,
                seal_intact=seal_intact,
                status=status,
            )
            self.config.pickup_receipts[record.version_key] = record
            self._mark_pickup_dependents_stale(pickup_request_id)
            return {
                "pickup_receipt_id": pickup_receipt_id,
                "version": version,
                "status": status,
                "is_current": True,
                "stored": True,
                "review_required": True,
            }
        except ToolRefusal as refusal:
            return refusal.envelope()

    @tool
    def review_pickup_receipt(
        self,
        pickup_receipt_id: str,
        pickup_receipt_version: int,
        decision: Literal["ACCEPTED", "ACCEPTED_WITH_DISCREPANCY", "REJECTED"],
        note: Optional[str] = None,
    ) -> dict:
        """Record the hospital's custody acceptance or rejection of a pickup receipt version.

        Only the current version of the receipt can be reviewed. ACCEPTED requires the
        receipt asset_count to equal the current FINAL manifest count, a seal reported
        intact, and a non-VOID receipt; otherwise use ACCEPTED_WITH_DISCREPANCY or REJECTED
        with a note. A pickup timing anomaly is surfaced, not refused.

        Args:
            pickup_receipt_id: Receipt being reviewed.
            pickup_receipt_version: Current receipt version being reviewed.
            decision: ACCEPTED, ACCEPTED_WITH_DISCREPANCY or REJECTED.
            note: Required for ACCEPTED_WITH_DISCREPANCY and REJECTED; optional otherwise.

        Returns:
            The stored custody acceptance with acceptance_id, decision, reviewed_at,
            supersedes_acceptance_id, is_stale, manifest_asset_count, count_matches and
            timing_anomaly.
        """
        try:
            _need_str(pickup_receipt_id, "pickup_receipt_id")
            _need_int(pickup_receipt_version, "pickup_receipt_version", 1)
            _need_enum(
                decision,
                ("ACCEPTED", "ACCEPTED_WITH_DISCREPANCY", "REJECTED"),
                "decision",
            )
            if note is not None and not isinstance(note, str):
                raise ToolRefusal("invalid_note", "note must be a string.", "note")
            current = self._current_of(
                self.config.pickup_receipts, "pickup_receipt_id", pickup_receipt_id
            )
            if current is None:
                raise ToolRefusal(
                    "unknown_pickup_receipt",
                    "Pickup receipt {} has not been imported.".format(pickup_receipt_id),
                    "pickup_receipt_id",
                )
            if current.version != pickup_receipt_version:
                raise ToolRefusal(
                    "receipt_version_not_current",
                    "Pickup receipt {} version {} is not current; current version is {}.".format(
                        pickup_receipt_id, pickup_receipt_version, current.version
                    ),
                    "pickup_receipt_version",
                )
            if decision in ("ACCEPTED_WITH_DISCREPANCY", "REJECTED") and not (note and note.strip()):
                raise ToolRefusal(
                    "note_required",
                    "A note is required for {} reviews.".format(decision),
                    "note",
                )
            if current.status == "VOID" and decision != "REJECTED":
                raise ToolRefusal(
                    "receipt_void",
                    "Pickup receipt {} version {} is VOID; only REJECTED can be recorded.".format(
                        pickup_receipt_id, pickup_receipt_version
                    ),
                    "decision",
                )
            manifest = self._current_final_manifest_for_request(current.pickup_request_id)
            manifest_asset_count = manifest.asset_count if manifest is not None else None
            count_matches = manifest is not None and current.asset_count == manifest.asset_count
            if decision == "ACCEPTED" and not count_matches:
                raise ToolRefusal(
                    "count_discrepancy_requires_note",
                    "Receipt asset_count {} does not match the current FINAL manifest count {}; "
                    "record ACCEPTED_WITH_DISCREPANCY with a note or REJECTED.".format(
                        current.asset_count, manifest_asset_count
                    ),
                    "decision",
                )
            if decision == "ACCEPTED" and not current.seal_intact:
                raise ToolRefusal(
                    "seal_not_intact",
                    "Receipt {} reports the seal not intact; record ACCEPTED_WITH_DISCREPANCY "
                    "with a note or REJECTED.".format(pickup_receipt_id),
                    "decision",
                )
            timing_anomaly = None
            picked_up = _parse_instant(current.picked_up_at)
            request_version = self._current_of(
                self.config.pickup_request_versions,
                "pickup_request_id",
                current.pickup_request_id,
            )
            if picked_up is not None and request_version is not None:
                requested_date = _parse_calendar_date(request_version.requested_pickup_date)
                if requested_date is not None and _boise_local(picked_up).date() < requested_date:
                    timing_anomaly = "PICKED_UP_BEFORE_REQUESTED_DATE"
            prior = self._current_custody_acceptance(current.pickup_request_id)
            acceptance_id, next_seq = self._alloc(
                self.config.custody_seq, "CUST-", set(self.config.custody_acceptances.keys())
            )
            record = CustodyAcceptance(
                acceptance_id=acceptance_id,
                pickup_receipt_id=pickup_receipt_id,
                pickup_receipt_version=pickup_receipt_version,
                pickup_request_id=current.pickup_request_id,
                decision=decision,
                note=note if note is not None else None,
                reviewed_at=self._now(),
                supersedes_acceptance_id=prior.acceptance_id if prior else None,
                is_stale=False,
                manifest_asset_count=manifest_asset_count,
                count_matches=count_matches,
                timing_anomaly=timing_anomaly,
            )
            if prior is not None:
                prior.is_stale = True
            self.config.custody_acceptances[acceptance_id] = record
            self.config.custody_seq = next_seq
            return {
                "acceptance_id": record.acceptance_id,
                "pickup_receipt_id": record.pickup_receipt_id,
                "pickup_receipt_version": record.pickup_receipt_version,
                "pickup_request_id": record.pickup_request_id,
                "decision": record.decision,
                "note": record.note,
                "reviewed_at": record.reviewed_at,
                "supersedes_acceptance_id": record.supersedes_acceptance_id,
                "is_stale": not self._custody_acceptance_live(record),
                "manifest_asset_count": record.manifest_asset_count,
                "count_matches": record.count_matches,
                "timing_anomaly": record.timing_anomaly,
            }
        except ToolRefusal as refusal:
            return refusal.envelope()

    # ------------------------------------------------------------------ #
    # Destruction certificate import and review
    # ------------------------------------------------------------------ #

    @tool
    def import_destruction_certificate(
        self,
        certificate_id: str,
        version: int,
        supersedes_version: Optional[int],
        pickup_request_id: str,
        manifest_id: str,
        manifest_version: int,
        delivery_id: str,
        asset_count: int,
        sanitization_method: Literal[
            "NIST_800_88_PURGE", "NIST_800_88_DESTROY", "PHYSICAL_SHRED", "MIXED"
        ],
        sanitization_standard: Literal["NIST_SP_800_88"],
        completed_at: str,
        result: Literal["DESTROYED", "PARTIAL", "VOID"],
        exceptions: List[dict],
        status: Literal["FINAL", "VOID"],
    ) -> dict:
        """Import one Boise Asset Recovery destruction certificate version verbatim.

        Version 1 needs supersedes_version null; later versions must be the current maximum
        plus one and name that maximum. An exact duplicate identifier and version is
        refused without any write. Exceptions are stored exactly as supplied; an empty
        array means no certificate exceptions. The delivery_id is stored but is never
        verifiable here. Importing a version staleness-marks prior reviews of the
        certificate, so re-review is required.

        Args:
            certificate_id: Wire destruction certificate identifier.
            version: Wire version starting at 1.
            supersedes_version: Immediately previous version, or null for the first version.
            pickup_request_id: Pickup request cited by the certificate.
            manifest_id: Manifest business identifier cited.
            manifest_version: Manifest version cited.
            delivery_id: Peer delivery identifier; stored verbatim, not verifiable here.
            asset_count: Integer covered asset count, at least 1.
            sanitization_method: NIST_800_88_PURGE, NIST_800_88_DESTROY, PHYSICAL_SHRED or
                MIXED.
            sanitization_standard: Must be NIST_SP_800_88.
            completed_at: ISO 8601 UTC completion time, not after the environment clock.
            result: DESTROYED, PARTIAL or VOID.
            exceptions: Objects with asset_id, reason and action strings; may be empty.
            status: FINAL or VOID.

        Returns:
            The stored certificate_id, version, status, is_current, stored and
            review_required flags.
        """
        try:
            _need_str(certificate_id, "certificate_id")
            _need_int(version, "version", 1)
            if supersedes_version is not None:
                _need_int(supersedes_version, "supersedes_version", 1)
            _need_str(pickup_request_id, "pickup_request_id")
            _need_str(manifest_id, "manifest_id")
            _need_int(manifest_version, "manifest_version", 1)
            _need_str(delivery_id, "delivery_id")
            _need_int(asset_count, "asset_count", 1)
            _need_enum(sanitization_method, SANITIZATION_METHODS, "sanitization_method")
            if sanitization_standard != "NIST_SP_800_88":
                raise ToolRefusal(
                    "invalid_sanitization_standard",
                    "sanitization_standard must be NIST_SP_800_88.",
                    "sanitization_standard",
                )
            self._validate_event_time(completed_at, "completed_at")
            _need_enum(result, ("DESTROYED", "PARTIAL", "VOID"), "result")
            _need_enum(status, ("FINAL", "VOID"), "status")
            if not isinstance(exceptions, list):
                raise ToolRefusal(
                    "invalid_exceptions",
                    "exceptions must be an array of objects with asset_id, reason and action.",
                    "exceptions",
                )
            parsed: List[DestructionException] = []
            for index, item in enumerate(exceptions):
                if not isinstance(item, dict):
                    raise ToolRefusal(
                        "invalid_exceptions",
                        "exceptions[{}] must be an object with asset_id, reason and action.".format(
                            index
                        ),
                        "exceptions",
                    )
                asset_id = item.get("asset_id")
                reason = item.get("reason")
                action = item.get("action")
                for name, value in (("asset_id", asset_id), ("reason", reason), ("action", action)):
                    if not isinstance(value, str) or not value.strip():
                        raise ToolRefusal(
                            "invalid_exceptions",
                            "exceptions[{}].{} must be a non-empty string.".format(index, name),
                            "exceptions",
                        )
                parsed.append(
                    DestructionException(asset_id=asset_id, reason=reason, action=action)
                )
            self._check_version_sequence(
                self.config.destruction_certificates,
                "certificate_id",
                certificate_id,
                version,
                supersedes_version,
                "destruction_certificate",
            )
            record = DestructionCertificate(
                version_key=_vkey(certificate_id, version),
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
                exceptions=parsed,
                status=status,
            )
            self.config.destruction_certificates[record.version_key] = record
            for review in self.config.certificate_reviews.values():
                if review.certificate_id == certificate_id:
                    review.is_stale = True
            for acceptance in self.config.settlement_acceptances.values():
                if acceptance.certificate_id == certificate_id:
                    acceptance.is_stale = True
            return {
                "certificate_id": certificate_id,
                "version": version,
                "status": status,
                "is_current": True,
                "stored": True,
                "review_required": True,
            }
        except ToolRefusal as refusal:
            return refusal.envelope()

    @tool
    def review_destruction_certificate(
        self,
        certificate_id: str,
        certificate_version: int,
        decision: Literal["ACCEPTED", "ACCEPTED_WITH_EXCEPTIONS", "REJECTED"],
        note: Optional[str] = None,
    ) -> dict:
        """Record the hospital's review of a current destruction certificate version.

        Acceptance requires the cited manifest version to be the current FINAL manifest with
        the same pickup request, a current PICKED_UP receipt, a matching asset count, unique
        exception asset ids drawn from that manifest, and every DESTROY-required asset
        covered by an aggregate destroy method or a PHYSICAL_SHRED exception. The cited
        delivery_id is always reported as NOT_HELD_LOCALLY and never blocks acceptance; a
        completed_at earlier than the current pickup receipt's picked_up_at is surfaced as the
        COMPLETED_BEFORE_PICKUP citation flag without blocking acceptance.
        REJECTED is always recordable; an acceptance that contradicts the checks is refused.

        Args:
            certificate_id: Certificate being reviewed.
            certificate_version: Current certificate version being reviewed.
            decision: ACCEPTED, ACCEPTED_WITH_EXCEPTIONS or REJECTED.
            note: Required for REJECTED; optional otherwise.

        Returns:
            The stored review with review_id, decision, reviewed_at, supersedes_review_id,
            is_stale, delivery_verification, asset_determinations and
            unverified_citation_flags.
        """
        try:
            _need_str(certificate_id, "certificate_id")
            _need_int(certificate_version, "certificate_version", 1)
            _need_enum(
                decision, ("ACCEPTED", "ACCEPTED_WITH_EXCEPTIONS", "REJECTED"), "decision"
            )
            if note is not None and not isinstance(note, str):
                raise ToolRefusal("invalid_note", "note must be a string.", "note")
            current = self._current_of(
                self.config.destruction_certificates, "certificate_id", certificate_id
            )
            if current is None:
                raise ToolRefusal(
                    "unknown_certificate",
                    "Destruction certificate {} has not been imported.".format(certificate_id),
                    "certificate_id",
                )
            if current.version != certificate_version:
                raise ToolRefusal(
                    "certificate_version_not_current",
                    "Certificate {} version {} is not current; current version is {}.".format(
                        certificate_id, certificate_version, current.version
                    ),
                    "certificate_version",
                )
            if decision == "REJECTED" and not (note and note.strip()):
                raise ToolRefusal(
                    "note_required", "A note is required for a REJECTED review.", "note"
                )
            flags: List[str] = ["DELIVERY_ID_NOT_HELD_LOCALLY"]
            blockers: List[str] = []

            def add_flag(flag: str) -> None:
                if flag not in flags:
                    flags.append(flag)

            if self._certificate_completed_before_pickup(current):
                add_flag("COMPLETED_BEFORE_PICKUP")

            if current.status != "FINAL" or current.result == "VOID":
                add_flag("CERTIFICATE_NOT_FINAL")
                blockers.append("certificate is VOID; only REJECTED can be recorded")
            manifest = self.config.manifest_versions.get(
                _vkey(current.manifest_id, current.manifest_version)
            )
            manifest_assets: Dict[str, ManifestAssetRow] = {}
            if manifest is None:
                add_flag("MANIFEST_NOT_HELD_LOCALLY")
                blockers.append(
                    "cited manifest {} version {} is not held locally".format(
                        current.manifest_id, current.manifest_version
                    )
                )
            else:
                current_manifest = self._current_of(
                    self.config.manifest_versions, "manifest_id", current.manifest_id
                )
                if current_manifest is None or current_manifest.version != manifest.version:
                    add_flag("MANIFEST_VERSION_NOT_CURRENT")
                    blockers.append(
                        "cited manifest {} version {} is not the current version".format(
                            current.manifest_id, manifest.version
                        )
                    )
                if manifest.status != "FINAL":
                    add_flag("MANIFEST_NOT_FINAL")
                    blockers.append("cited manifest is VOID")
                if manifest.pickup_request_id != current.pickup_request_id:
                    add_flag("PICKUP_REQUEST_MISMATCH")
                    blockers.append(
                        "cited manifest cites pickup request {} but the certificate cites "
                        "{}".format(manifest.pickup_request_id, current.pickup_request_id)
                    )
                manifest_assets = {row.asset_id: row for row in manifest.assets}
                if current.asset_count != manifest.asset_count:
                    add_flag("ASSET_COUNT_MISMATCH")
                    blockers.append(
                        "certificate asset_count {} does not equal the cited manifest count "
                        "{}".format(current.asset_count, manifest.asset_count)
                    )
            if not self._custody_exists(current.pickup_request_id):
                add_flag("PICKUP_RECEIPT_MISSING")
                blockers.append(
                    "no current PICKED_UP receipt exists for pickup request {}".format(
                        current.pickup_request_id
                    )
                )
            seen: List[str] = []
            exception_map: Dict[str, DestructionException] = {}
            for exception in current.exceptions:
                if manifest is not None and exception.asset_id not in manifest_assets:
                    add_flag("EXCEPTION_ASSET_NOT_ON_MANIFEST")
                    blockers.append(
                        "exception asset {} is not on the cited manifest".format(exception.asset_id)
                    )
                if exception.asset_id in seen:
                    add_flag("DUPLICATE_EXCEPTION")
                    blockers.append(
                        "exception asset {} appears more than once".format(exception.asset_id)
                    )
                seen.append(exception.asset_id)
                exception_map[exception.asset_id] = exception
            for row in manifest_assets.values():
                if row.sanitization_required != "DESTROY":
                    continue
                covered = current.sanitization_method in DESTROY_METHODS
                if not covered:
                    exception = exception_map.get(row.asset_id)
                    covered = exception is not None and exception.action == "PHYSICAL_SHRED"
                if not covered:
                    add_flag("DESTROY_METHOD_INSUFFICIENT")
                    blockers.append(
                        "DESTROY-required asset {} is not covered by a destroy method or a "
                        "PHYSICAL_SHRED exception".format(row.asset_id)
                    )
            if current.result == "PARTIAL" and not current.exceptions:
                add_flag("PARTIAL_WITHOUT_EXCEPTIONS")
                blockers.append("result PARTIAL must carry certificate exceptions")
            determinations: List[AssetDetermination] = []
            for row in (manifest.assets if manifest is not None else []):
                exception = exception_map.get(row.asset_id)
                if exception is not None:
                    determinations.append(
                        AssetDetermination(
                            asset_id=row.asset_id,
                            determination="EXCEPTION",
                            exception_action=exception.action,
                        )
                    )
                else:
                    determinations.append(
                        AssetDetermination(
                            asset_id=row.asset_id,
                            determination="SANITIZED",
                            exception_action=None,
                        )
                    )
            if decision in ("ACCEPTED", "ACCEPTED_WITH_EXCEPTIONS"):
                if blockers:
                    raise ToolRefusal(
                        "certificate_not_acceptable",
                        "The certificate cannot be accepted: {}.".format("; ".join(blockers)),
                        "decision",
                    )
                if decision == "ACCEPTED" and current.exceptions:
                    raise ToolRefusal(
                        "exceptions_present",
                        "The certificate carries {} exception(s); record "
                        "ACCEPTED_WITH_EXCEPTIONS instead.".format(len(current.exceptions)),
                        "decision",
                    )
                if decision == "ACCEPTED_WITH_EXCEPTIONS" and not current.exceptions:
                    raise ToolRefusal(
                        "no_exceptions",
                        "The certificate carries no exceptions; record ACCEPTED instead.",
                        "decision",
                    )
            prior = self._current_certificate_review(certificate_id)
            review_id, next_seq = self._alloc(
                self.config.certreview_seq, "CERTREV-", set(self.config.certificate_reviews.keys())
            )
            record = CertificateReview(
                review_id=review_id,
                certificate_id=certificate_id,
                certificate_version=certificate_version,
                pickup_request_id=current.pickup_request_id,
                decision=decision,
                note=note if note is not None else None,
                reviewed_at=self._now(),
                supersedes_review_id=prior.review_id if prior else None,
                is_stale=False,
                delivery_verification="NOT_HELD_LOCALLY",
                asset_determinations=determinations,
                unverified_citation_flags=flags,
            )
            if prior is not None:
                prior.is_stale = True
            self.config.certificate_reviews[review_id] = record
            self.config.certreview_seq = next_seq
            for acceptance in self.config.settlement_acceptances.values():
                if acceptance.certificate_id == certificate_id:
                    acceptance.is_stale = True
            return {
                "review_id": record.review_id,
                "certificate_id": record.certificate_id,
                "certificate_version": record.certificate_version,
                "pickup_request_id": record.pickup_request_id,
                "decision": record.decision,
                "note": record.note,
                "reviewed_at": record.reviewed_at,
                "supersedes_review_id": record.supersedes_review_id,
                "is_stale": not self._certificate_review_live(record),
                "delivery_verification": record.delivery_verification,
                "asset_determinations": [
                    item.model_dump() for item in record.asset_determinations
                ],
                "unverified_citation_flags": list(record.unverified_citation_flags),
            }
        except ToolRefusal as refusal:
            return refusal.envelope()

    # ------------------------------------------------------------------ #
    # Settlement import and review
    # ------------------------------------------------------------------ #

    @tool
    def import_settlement(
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
        currency: Literal["USD"],
        status: Literal["FINAL", "VOID"],
    ) -> dict:
        """Import one Boise Asset Recovery settlement version verbatim.

        The settlement is a credit memo, not payment, and the wire carries no timestamp.
        Version 1 needs supersedes_version null; later versions must be the current maximum
        plus one and name that maximum. An exact duplicate identifier and version is
        refused without any write. Importing a version staleness-marks prior settlement
        acceptances for the same identifier.

        Args:
            settlement_id: Wire settlement identifier.
            version: Wire version starting at 1.
            supersedes_version: Immediately previous version, or null for the first version.
            pickup_request_id: Pickup request cited by the settlement.
            certificate_id: Destruction certificate cited by the settlement.
            asset_count: Integer asset count.
            reuse_count: Integer reuse count.
            recycle_count: Integer recycle count.
            credit_amount: Decimal USD credit amount, not negative.
            currency: Must be USD.
            status: FINAL or VOID.

        Returns:
            The stored settlement_id, version, status, is_current, stored and
            review_required flags.
        """
        try:
            _need_str(settlement_id, "settlement_id")
            _need_int(version, "version", 1)
            if supersedes_version is not None:
                _need_int(supersedes_version, "supersedes_version", 1)
            _need_str(pickup_request_id, "pickup_request_id")
            _need_str(certificate_id, "certificate_id")
            _need_int(asset_count, "asset_count", 0)
            _need_int(reuse_count, "reuse_count", 0)
            _need_int(recycle_count, "recycle_count", 0)
            amount = _need_number(credit_amount, "credit_amount")
            if currency != "USD":
                raise ToolRefusal(
                    "invalid_currency", "currency must be USD.", "currency"
                )
            _need_enum(status, ("FINAL", "VOID"), "status")
            self._check_version_sequence(
                self.config.settlements,
                "settlement_id",
                settlement_id,
                version,
                supersedes_version,
                "settlement",
            )
            record = Settlement(
                version_key=_vkey(settlement_id, version),
                settlement_id=settlement_id,
                version=version,
                supersedes_version=supersedes_version,
                pickup_request_id=pickup_request_id,
                certificate_id=certificate_id,
                asset_count=asset_count,
                reuse_count=reuse_count,
                recycle_count=recycle_count,
                credit_amount=amount,
                currency=currency,
                status=status,
            )
            self.config.settlements[record.version_key] = record
            for acceptance in self.config.settlement_acceptances.values():
                if acceptance.settlement_id == settlement_id:
                    acceptance.is_stale = True
            return {
                "settlement_id": settlement_id,
                "version": version,
                "status": status,
                "is_current": True,
                "stored": True,
                "review_required": True,
            }
        except ToolRefusal as refusal:
            return refusal.envelope()

    @tool
    def review_settlement(
        self,
        settlement_id: str,
        settlement_version: int,
        decision: Literal["ACCEPTED", "REJECTED"],
        note: Optional[str] = None,
    ) -> dict:
        """Record the hospital's booking decision for a current settlement version.

        ACCEPTED requires a FINAL settlement whose pickup request matches the cited
        certificate and a current, non-stale certificate review with decision ACCEPTED or
        ACCEPTED_WITH_EXCEPTIONS. A VOID settlement, a missing, stale or rejected certificate
        review allows only REJECTED. reuse_count plus recycle_count versus asset_count is
        reported as MATCH or MISMATCH but never blocks acceptance. A settlement acceptance is
        not payment.

        Args:
            settlement_id: Settlement being reviewed.
            settlement_version: Current settlement version being reviewed.
            decision: ACCEPTED or REJECTED.
            note: Required for REJECTED; optional for ACCEPTED.

        Returns:
            The stored acceptance with acceptance_id, decision, reviewed_at,
            supersedes_acceptance_id, is_stale and count_consistency.
        """
        try:
            _need_str(settlement_id, "settlement_id")
            _need_int(settlement_version, "settlement_version", 1)
            _need_enum(decision, ("ACCEPTED", "REJECTED"), "decision")
            if note is not None and not isinstance(note, str):
                raise ToolRefusal("invalid_note", "note must be a string.", "note")
            current = self._current_of(self.config.settlements, "settlement_id", settlement_id)
            if current is None:
                raise ToolRefusal(
                    "unknown_settlement",
                    "Settlement {} has not been imported.".format(settlement_id),
                    "settlement_id",
                )
            if current.version != settlement_version:
                raise ToolRefusal(
                    "settlement_version_not_current",
                    "Settlement {} version {} is not current; current version is {}.".format(
                        settlement_id, settlement_version, current.version
                    ),
                    "settlement_version",
                )
            if decision == "REJECTED" and not (note and note.strip()):
                raise ToolRefusal(
                    "note_required", "A note is required for a REJECTED review.", "note"
                )
            consistency = (
                "MATCH"
                if current.reuse_count + current.recycle_count == current.asset_count
                else "MISMATCH"
            )
            if decision == "ACCEPTED":
                if current.status != "FINAL":
                    raise ToolRefusal(
                        "settlement_void",
                        "Settlement {} version {} is VOID; only REJECTED can be "
                        "recorded.".format(settlement_id, settlement_version),
                        "decision",
                    )
                certificate = self._current_of(
                    self.config.destruction_certificates, "certificate_id", current.certificate_id
                )
                if certificate is None:
                    raise ToolRefusal(
                        "certificate_not_held_locally",
                        "Cited certificate {} is not held locally.".format(current.certificate_id),
                        "decision",
                    )
                if certificate.status != "FINAL" or certificate.result == "VOID":
                    raise ToolRefusal(
                        "certificate_not_current",
                        "Cited certificate {} is void or not final.".format(
                            current.certificate_id
                        ),
                        "decision",
                    )
                if certificate.pickup_request_id != current.pickup_request_id:
                    raise ToolRefusal(
                        "pickup_request_mismatch",
                        "Certificate {} cites pickup request {} but the settlement cites "
                        "{}.".format(
                            current.certificate_id,
                            certificate.pickup_request_id,
                            current.pickup_request_id,
                        ),
                        "decision",
                    )
                review = self._current_certificate_review(current.certificate_id)
                if review is None:
                    raise ToolRefusal(
                        "certificate_review_missing",
                        "Certificate {} has no hospital review; review it before booking the "
                        "settlement.".format(current.certificate_id),
                        "decision",
                    )
                if not self._certificate_review_live(review):
                    raise ToolRefusal(
                        "certificate_review_stale",
                        "The current review of certificate {} is stale; re-review it before "
                        "booking the settlement.".format(current.certificate_id),
                        "decision",
                    )
                if review.decision not in ("ACCEPTED", "ACCEPTED_WITH_EXCEPTIONS"):
                    raise ToolRefusal(
                        "certificate_review_rejected",
                        "The current review of certificate {} is {}.".format(
                            current.certificate_id, review.decision
                        ),
                        "decision",
                    )
                if review.pickup_request_id != current.pickup_request_id:
                    raise ToolRefusal(
                        "pickup_request_mismatch",
                        "The certificate review covers pickup request {} but the settlement cites "
                        "{}.".format(review.pickup_request_id, current.pickup_request_id),
                        "decision",
                    )
            prior = self._current_settlement_acceptance(settlement_id)
            acceptance_id, next_seq = self._alloc(
                self.config.settlement_acceptance_seq,
                "SETACC-",
                set(self.config.settlement_acceptances.keys()),
            )
            record = SettlementAcceptance(
                acceptance_id=acceptance_id,
                settlement_id=settlement_id,
                settlement_version=settlement_version,
                pickup_request_id=current.pickup_request_id,
                certificate_id=current.certificate_id,
                decision=decision,
                note=note if note is not None else None,
                reviewed_at=self._now(),
                supersedes_acceptance_id=prior.acceptance_id if prior else None,
                is_stale=False,
                count_consistency=consistency,
            )
            if prior is not None:
                prior.is_stale = True
            self.config.settlement_acceptances[acceptance_id] = record
            self.config.settlement_acceptance_seq = next_seq
            return {
                "acceptance_id": record.acceptance_id,
                "settlement_id": record.settlement_id,
                "settlement_version": record.settlement_version,
                "pickup_request_id": record.pickup_request_id,
                "certificate_id": record.certificate_id,
                "decision": record.decision,
                "note": record.note,
                "reviewed_at": record.reviewed_at,
                "supersedes_acceptance_id": record.supersedes_acceptance_id,
                "is_stale": not self._settlement_acceptance_live(record),
                "count_consistency": record.count_consistency,
            }
        except ToolRefusal as refusal:
            return refusal.envelope()

    # ------------------------------------------------------------------ #
    # Readback
    # ------------------------------------------------------------------ #

    @tool
    def list_decommissioned_assets(
        self,
        asset_id: Optional[str] = None,
        disposition_status: Optional[
            Literal[
                "IN_INVENTORY",
                "RELEASED",
                "ON_MANIFEST",
                "IN_CUSTODY",
                "SANITIZED",
                "EXCEPTION",
            ]
        ] = None,
    ) -> dict:
        """Read hospital inventory rows with release state and derived disposition status.

        Each row carries every inventory field, current_release, current_pickup_request_id,
        current_manifest_id and the derived disposition_status. The read never changes
        state.

        Args:
            asset_id: Optional exact asset identifier filter.
            disposition_status: Optional filter: IN_INVENTORY, RELEASED, ON_MANIFEST,
                IN_CUSTODY, SANITIZED or EXCEPTION.

        Returns:
            assets: the matching inventory rows, ordered by asset_id.
        """
        try:
            if disposition_status is not None:
                _need_enum(disposition_status, DISPOSITION_STATUSES, "disposition_status")
            if asset_id is not None:
                _need_str(asset_id, "asset_id")
                if asset_id not in self.config.assets:
                    raise ToolRefusal(
                        "unknown_asset",
                        "Asset {} is not in the inventory.".format(asset_id),
                        "asset_id",
                    )
                rows = [self._asset_public(self.config.assets[asset_id])]
            else:
                rows = [
                    self._asset_public(self.config.assets[key]) for key in sorted(self.config.assets)
                ]
            if disposition_status is not None:
                rows = [row for row in rows if row["disposition_status"] == disposition_status]
            return {"assets": rows}
        except ToolRefusal as refusal:
            return refusal.envelope()

    @tool
    def list_pickup_requests(self, pickup_request_id: Optional[str] = None) -> dict:
        """Read pickup request drafts and every immutable wire version with currentness.

        Drafts are unsent local data and never appear in an exported wire. The read never
        changes state.

        Args:
            pickup_request_id: Optional exact pickup request identifier filter.

        Returns:
            pickup_requests: groups with pickup_request_id, draft (or null), current_version
            and versions carrying every wire key plus selected_asset_ids and is_current.
        """
        try:
            known = sorted(
                set(self.config.pickup_request_drafts.keys())
                | {
                    version.pickup_request_id
                    for version in self.config.pickup_request_versions.values()
                }
            )
            if pickup_request_id is not None:
                _need_str(pickup_request_id, "pickup_request_id")
                if pickup_request_id not in known:
                    raise ToolRefusal(
                        "unknown_pickup_request",
                        "Pickup request {} is not held locally.".format(pickup_request_id),
                        "pickup_request_id",
                    )
                known = [pickup_request_id]
            groups = []
            for request_id in known:
                versions = sorted(
                    self._versions_of(
                        self.config.pickup_request_versions, "pickup_request_id", request_id
                    ),
                    key=lambda version: version.version,
                )
                current_version = versions[-1].version if versions else None
                draft = self.config.pickup_request_drafts.get(request_id)
                groups.append(
                    {
                        "pickup_request_id": request_id,
                        "draft": draft.model_dump() if draft is not None else None,
                        "current_version": current_version,
                        "versions": [
                            self._pickup_request_public(version, current_version)
                            for version in versions
                        ],
                    }
                )
            return {"pickup_requests": groups}
        except ToolRefusal as refusal:
            return refusal.envelope()

    @tool
    def list_asset_manifests(self, manifest_id: Optional[str] = None) -> dict:
        """Read asset manifest drafts and every immutable wire version with currentness.

        Drafts are unsent local data and never appear in an exported wire. The read never
        changes state.

        Args:
            manifest_id: Optional exact manifest identifier filter.

        Returns:
            manifests: groups with manifest_id, draft (or null), current_version and versions
            carrying every wire key plus is_current.
        """
        try:
            known = sorted(
                set(self.config.manifest_drafts.keys())
                | {version.manifest_id for version in self.config.manifest_versions.values()}
            )
            if manifest_id is not None:
                _need_str(manifest_id, "manifest_id")
                if manifest_id not in known:
                    raise ToolRefusal(
                        "unknown_manifest",
                        "Manifest {} is not held locally.".format(manifest_id),
                        "manifest_id",
                    )
                known = [manifest_id]
            groups = []
            for identifier in known:
                versions = sorted(
                    self._versions_of(self.config.manifest_versions, "manifest_id", identifier),
                    key=lambda version: version.version,
                )
                current_version = versions[-1].version if versions else None
                draft = self.config.manifest_drafts.get(identifier)
                groups.append(
                    {
                        "manifest_id": identifier,
                        "draft": draft.model_dump() if draft is not None else None,
                        "current_version": current_version,
                        "versions": [
                            self._manifest_public(version, current_version)
                            for version in versions
                        ],
                    }
                )
            return {"manifests": groups}
        except ToolRefusal as refusal:
            return refusal.envelope()

    @tool
    def list_received_evidence(
        self,
        type: Literal["PICKUP_RECEIPT", "DESTRUCTION_CERTIFICATE", "SETTLEMENT"],
        business_id: Optional[str] = None,
    ) -> dict:
        """Read imported evidence groups with every stored wire version and local review.

        All versions, including VOID versions, stay readable. The read never changes state.

        Args:
            type: PICKUP_RECEIPT, DESTRUCTION_CERTIFICATE or SETTLEMENT.
            business_id: Optional exact pickup_receipt_id, certificate_id or settlement_id.

        Returns:
            evidence: groups with type, business_id, current_version, versions (every stored
            wire field plus is_current) and current_review or null.
        """
        try:
            _need_enum(
                type, ("PICKUP_RECEIPT", "DESTRUCTION_CERTIFICATE", "SETTLEMENT"), "type"
            )
            if type == "PICKUP_RECEIPT":
                collection = self.config.pickup_receipts
                id_field = "pickup_receipt_id"
            elif type == "DESTRUCTION_CERTIFICATE":
                collection = self.config.destruction_certificates
                id_field = "certificate_id"
            else:
                collection = self.config.settlements
                id_field = "settlement_id"
            known = sorted({getattr(record, id_field) for record in collection.values()})
            if business_id is not None:
                _need_str(business_id, "business_id")
                if business_id not in known:
                    raise ToolRefusal(
                        "unknown_business_id",
                        "No {} evidence is held for {}.".format(type, business_id),
                        "business_id",
                    )
                known = [business_id]
            groups = []
            for identifier in known:
                versions = sorted(
                    self._versions_of(collection, id_field, identifier),
                    key=lambda record: record.version,
                )
                current_version = versions[-1].version if versions else None
                if type == "PICKUP_RECEIPT":
                    serialized = [
                        self._receipt_public(record, current_version) for record in versions
                    ]
                    review = None
                    current_receipt = versions[-1]
                    acceptance = self._current_custody_acceptance(
                        current_receipt.pickup_request_id
                    )
                    if acceptance is not None and acceptance.pickup_receipt_id == identifier:
                        review = self._custody_summary(acceptance)
                elif type == "DESTRUCTION_CERTIFICATE":
                    serialized = [
                        self._certificate_public(record, current_version) for record in versions
                    ]
                    current_review = self._current_certificate_review(identifier)
                    review = self._review_summary(current_review) if current_review else None
                else:
                    serialized = [
                        self._settlement_public(record, current_version) for record in versions
                    ]
                    current_acceptance = self._current_settlement_acceptance(identifier)
                    review = (
                        self._settlement_acceptance_summary(current_acceptance)
                        if current_acceptance
                        else None
                    )
                groups.append(
                    {
                        "type": type,
                        "business_id": identifier,
                        "current_version": current_version,
                        "versions": serialized,
                        "current_review": review,
                    }
                )
            return {"type": type, "evidence": groups}
        except ToolRefusal as refusal:
            return refusal.envelope()

    @tool
    def get_case_file(self, pickup_request_id: str) -> dict:
        """Read the full custody, sanitization and settlement chain for one pickup request.

        Returns every version of each family linked to the pickup request, the current
        custody acceptance, certificate review and settlement acceptance with staleness
        flags, derived asset disposition, and flags for citations that cannot be verified
        locally. Missing links are null or empty arrays. The read never changes state.

        Args:
            pickup_request_id: Pickup request whose chain is read.

        Returns:
            The chain object: pickup_request_versions, manifest_versions,
            pickup_receipt_versions, custody_acceptance, destruction_certificate_versions,
            certificate_review, settlement_versions, settlement_acceptance,
            asset_disposition and flags.
        """
        try:
            _need_str(pickup_request_id, "pickup_request_id")
            request_versions = sorted(
                self._versions_of(
                    self.config.pickup_request_versions, "pickup_request_id", pickup_request_id
                ),
                key=lambda version: version.version,
            )
            if not request_versions and pickup_request_id not in self.config.pickup_request_drafts:
                raise ToolRefusal(
                    "unknown_pickup_request",
                    "Pickup request {} is not held locally.".format(pickup_request_id),
                    "pickup_request_id",
                )
            request_current = request_versions[-1].version if request_versions else None

            manifest_versions = sorted(
                self._versions_of(
                    self.config.manifest_versions, "pickup_request_id", pickup_request_id
                ),
                key=lambda version: (version.manifest_id, version.version),
            )
            manifest_current: Dict[str, int] = {}
            for version in manifest_versions:
                manifest_current[version.manifest_id] = max(
                    manifest_current.get(version.manifest_id, 0), version.version
                )

            receipt_versions = sorted(
                self._versions_of(
                    self.config.pickup_receipts, "pickup_request_id", pickup_request_id
                ),
                key=lambda record: (record.pickup_receipt_id, record.version),
            )
            receipt_current: Dict[str, int] = {}
            for record in receipt_versions:
                receipt_current[record.pickup_receipt_id] = max(
                    receipt_current.get(record.pickup_receipt_id, 0), record.version
                )

            certificate_versions = sorted(
                self._versions_of(
                    self.config.destruction_certificates, "pickup_request_id", pickup_request_id
                ),
                key=lambda record: (record.certificate_id, record.version),
            )
            certificate_current: Dict[str, int] = {}
            for record in certificate_versions:
                certificate_current[record.certificate_id] = max(
                    certificate_current.get(record.certificate_id, 0), record.version
                )

            settlement_versions = sorted(
                self._versions_of(self.config.settlements, "pickup_request_id", pickup_request_id),
                key=lambda record: (record.settlement_id, record.version),
            )
            settlement_current: Dict[str, int] = {}
            for record in settlement_versions:
                settlement_current[record.settlement_id] = max(
                    settlement_current.get(record.settlement_id, 0), record.version
                )

            custody_acceptance = self._current_custody_acceptance(pickup_request_id)

            current_certificates = [
                record
                for record in certificate_versions
                if certificate_current.get(record.certificate_id) == record.version
            ]
            certificate_review = None
            if current_certificates:
                latest = max(
                    current_certificates,
                    key=lambda record: (
                        record.completed_at,
                        record.certificate_id,
                        record.version,
                    ),
                )
                review = self._current_certificate_review(latest.certificate_id)
                if review is not None:
                    certificate_review = {
                        "review_id": review.review_id,
                        "certificate_id": review.certificate_id,
                        "certificate_version": review.certificate_version,
                        "decision": review.decision,
                        "note": review.note,
                        "reviewed_at": review.reviewed_at,
                        "is_stale": not self._certificate_review_live(review),
                        "delivery_verification": review.delivery_verification,
                        "unverified_citation_flags": list(review.unverified_citation_flags),
                    }

            settlement_acceptance = None
            current_settlements = [
                record
                for record in settlement_versions
                if settlement_current.get(record.settlement_id) == record.version
            ]
            if current_settlements:
                latest_settlement = max(
                    current_settlements, key=lambda record: (record.settlement_id, record.version)
                )
                acceptance = self._current_settlement_acceptance(latest_settlement.settlement_id)
                if acceptance is not None:
                    settlement_acceptance = self._settlement_acceptance_summary(acceptance)

            asset_ids: List[str] = []
            for version in manifest_versions:
                for row in version.assets:
                    if row.asset_id not in asset_ids:
                        asset_ids.append(row.asset_id)
            asset_disposition = [
                {"asset_id": aid, "disposition_status": self._disposition(aid)} for aid in asset_ids
            ]

            flags: List[str] = []
            if certificate_versions:
                flags.append("DELIVERY_ID_NOT_HELD_LOCALLY")
                if any(
                    self._certificate_completed_before_pickup(record)
                    for record in current_certificates
                ):
                    flags.append("COMPLETED_BEFORE_PICKUP")
            if custody_acceptance is not None and not self._custody_acceptance_live(
                custody_acceptance
            ):
                flags.append("CUSTODY_ACCEPTANCE_STALE")
            if certificate_review is not None and certificate_review["is_stale"]:
                flags.append("CERTIFICATE_REVIEW_STALE")
            if settlement_acceptance is not None and settlement_acceptance["is_stale"]:
                flags.append("SETTLEMENT_ACCEPTANCE_STALE")

            return {
                "pickup_request_id": pickup_request_id,
                "pickup_request_versions": [
                    {
                        "pickup_request_id": version.pickup_request_id,
                        "version": version.version,
                        "supersedes_version": version.supersedes_version,
                        "requested_pickup_date": version.requested_pickup_date,
                        "submitted_at": version.submitted_at,
                        "status": version.status,
                        "is_current": version.version == request_current,
                    }
                    for version in request_versions
                ],
                "manifest_versions": [
                    {
                        "manifest_id": version.manifest_id,
                        "version": version.version,
                        "supersedes_version": version.supersedes_version,
                        "pickup_request_id": version.pickup_request_id,
                        "generated_at": version.generated_at,
                        "asset_count": version.asset_count,
                        "status": version.status,
                        "is_current": manifest_current.get(version.manifest_id) == version.version,
                    }
                    for version in manifest_versions
                ],
                "pickup_receipt_versions": [
                    {
                        "pickup_receipt_id": record.pickup_receipt_id,
                        "version": record.version,
                        "supersedes_version": record.supersedes_version,
                        "picked_up_at": record.picked_up_at,
                        "asset_count": record.asset_count,
                        "seal_number": record.seal_number,
                        "seal_intact": record.seal_intact,
                        "status": record.status,
                        "is_current": receipt_current.get(record.pickup_receipt_id) == record.version,
                    }
                    for record in receipt_versions
                ],
                "custody_acceptance": (
                    {
                        "acceptance_id": custody_acceptance.acceptance_id,
                        "pickup_receipt_id": custody_acceptance.pickup_receipt_id,
                        "pickup_receipt_version": custody_acceptance.pickup_receipt_version,
                        "decision": custody_acceptance.decision,
                        "note": custody_acceptance.note,
                        "reviewed_at": custody_acceptance.reviewed_at,
                        "is_stale": not self._custody_acceptance_live(custody_acceptance),
                        "manifest_asset_count": custody_acceptance.manifest_asset_count,
                        "count_matches": custody_acceptance.count_matches,
                        "timing_anomaly": custody_acceptance.timing_anomaly,
                    }
                    if custody_acceptance is not None
                    else None
                ),
                "destruction_certificate_versions": [
                    {
                        "certificate_id": record.certificate_id,
                        "version": record.version,
                        "supersedes_version": record.supersedes_version,
                        "pickup_request_id": record.pickup_request_id,
                        "manifest_id": record.manifest_id,
                        "manifest_version": record.manifest_version,
                        "delivery_id": record.delivery_id,
                        "asset_count": record.asset_count,
                        "result": record.result,
                        "status": record.status,
                        "is_current": certificate_current.get(record.certificate_id) == record.version,
                    }
                    for record in certificate_versions
                ],
                "certificate_review": certificate_review,
                "settlement_versions": [
                    {
                        "settlement_id": record.settlement_id,
                        "version": record.version,
                        "supersedes_version": record.supersedes_version,
                        "pickup_request_id": record.pickup_request_id,
                        "certificate_id": record.certificate_id,
                        "asset_count": record.asset_count,
                        "reuse_count": record.reuse_count,
                        "recycle_count": record.recycle_count,
                        "credit_amount": record.credit_amount,
                        "currency": record.currency,
                        "status": record.status,
                        "is_current": settlement_current.get(record.settlement_id) == record.version,
                    }
                    for record in settlement_versions
                ],
                "settlement_acceptance": settlement_acceptance,
                "asset_disposition": asset_disposition,
                "flags": flags,
            }
        except ToolRefusal as refusal:
            return refusal.envelope()


DATABASE_SCHEMA = [
    DecommissionedAsset,
    AssetReleaseDecision,
    PickupRequestDraft,
    PickupRequestVersion,
    ManifestDraft,
    ManifestAssetRow,
    ManifestVersion,
    PickupReceipt,
    CustodyAcceptance,
    DestructionException,
    DestructionCertificate,
    AssetDetermination,
    CertificateReview,
    Settlement,
    SettlementAcceptance,
    TreasureValleyHealthState,
]

TOOL_CLASS = TreasureValleyHealth
