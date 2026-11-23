"""StanislausOrchardCoop — cooperative field-operations console for the 2026 almond bloom.

Owns member grower/block reference data, versioned pollination orders and versioned
service acceptances; imports Golden Valley Apiaries placement confirmations and
Stanislaus County inspection certificates. It never inspects hives, tests samples or
holds hive custody.
"""

import re
from datetime import date, datetime, timezone
from decimal import Decimal, ROUND_CEILING
from typing import Dict, List, Literal, Optional
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field, model_validator

from src.utils.decorator import tool


# --------------------------------------------------------------------------- #
# Vocabularies
# --------------------------------------------------------------------------- #

OrderStatus = Literal["ISSUED", "CANCELLED"]
LocalLifecycle = Literal["DRAFT", "EXPORTED"]
HandoffStatus = Literal["UNSENT", "SENT"]
PlacementStatus = Literal["ACTIVE", "WITHDRAWN"]
PestFinding = Literal[
    "VARROA_ABOVE_THRESHOLD",
    "NOSEMA_ABOVE_THRESHOLD",
    "PESTICIDE_RESIDUE_DETECTED",
    "AMERICAN_FOULBROOD_SUSPECTED",
]
CertificateStatus = Literal["PASS", "CONDITIONAL", "FAIL", "VOIDED"]
NextAction = Literal["NONE", "TREAT_AND_REINSPECT", "REPLACE_HIVES", "REMOVE_HIVES"]
Decision = Literal["ACCEPTED", "ACCEPTED_WITH_CONDITIONS", "REJECTED"]
ReasonCode = Literal[
    "COLONY_STRENGTH_BELOW_MINIMUM",
    "PEST_FINDING_UNRESOLVED",
    "PLACEMENT_INCOMPLETE",
    "PESTICIDE_RESTRICTION_BREACH",
]
AcceptanceStatus = Literal["FINAL", "VOIDED"]

PEST_FINDING_CODES = (
    "VARROA_ABOVE_THRESHOLD",
    "NOSEMA_ABOVE_THRESHOLD",
    "PESTICIDE_RESIDUE_DETECTED",
    "AMERICAN_FOULBROOD_SUSPECTED",
)
CERTIFICATE_STATUSES = ("PASS", "CONDITIONAL", "FAIL", "VOIDED")
NEXT_ACTIONS = ("NONE", "TREAT_AND_REINSPECT", "REPLACE_HIVES", "REMOVE_HIVES")
PLACEMENT_STATUSES = ("ACTIVE", "WITHDRAWN")

MIN_COLONY_STRENGTH = Decimal("8.0")
DEFAULT_HIVE_DENSITY = 2.0
OPENING_INSTANT = datetime(2026, 2, 18, 16, 0, 0, tzinfo=timezone.utc)

PLACEMENT_WIRE_KEYS = (
    "placement_id",
    "version",
    "supersedes_version",
    "order_id",
    "order_version",
    "grower_id",
    "block_id",
    "apiary_registration_id",
    "apiary_lot_id",
    "hives_placed",
    "placed_at",
    "placement_status",
)

CERTIFICATE_WIRE_KEYS = (
    "certificate_id",
    "version",
    "supersedes_version",
    "placement_id",
    "placement_version",
    "order_id",
    "order_version",
    "apiary_registration_id",
    "apiary_lot_id",
    "inspection_date",
    "colony_strength_avg",
    "pest_findings",
    "certificate_status",
    "valid_until",
    "next_action",
    "lab_report_id",
    "issued_at",
)

ACCEPTANCE_WIRE_KEYS = (
    "acceptance_id",
    "version",
    "supersedes_version",
    "order_id",
    "order_version",
    "placement_id",
    "placement_version",
    "certificate_id",
    "certificate_version",
    "decision",
    "reason_code",
    "reinspection_required_by",
    "acceptance_status",
    "decided_at",
)


# --------------------------------------------------------------------------- #
# Authoring policy
# --------------------------------------------------------------------------- #

AUTHORING_POLICY = {
    "seed": [
        "/growers",
        "/blocks",
        "/orders",
        "/placements",
        "/certificates",
        "/acceptances",
    ],
    "advance": [
        "/placements",
        "/certificates",
    ],
    "protected": [
        "/growers/*/grower_id",
        "/blocks/*/block_id",
        "/orders/*/*/order_id",
        "/orders/*/*/version",
        "/placements/*/*/placement_id",
        "/placements/*/*/version",
        "/certificates/*/*/certificate_id",
        "/certificates/*/*/version",
        "/acceptances/*/*/acceptance_id",
        "/acceptances/*/*/version",
    ],
    "collections": {
        "/growers": {"key": "grower_id"},
        "/blocks": {"key": "block_id"},
    },
}


# --------------------------------------------------------------------------- #
# Schema
# --------------------------------------------------------------------------- #


class Grower(BaseModel):
    """Cooperative-owned member grower reference row."""

    grower_id: str = Field(default="", description="Stable cooperative grower business key.")
    display_name: str = Field(default="", description="Cooperative grower display name.")


class Block(BaseModel):
    """Cooperative-owned orchard block reference row."""

    block_id: str = Field(default="", description="Stable cooperative block business key.")
    grower_id: str = Field(default="", description="Owning member grower business key.")
    display_name: str = Field(default="", description="Cooperative block display name.")
    acres: float = Field(default=1.0, gt=0, description="Reference acreage decimal for the block.")


class PollinationOrder(BaseModel):
    """Cooperative-owned versioned pollination order; only the highest version is current."""

    order_id: str = Field(default="", description="Order business key, e.g. ORD-2026-014.")
    version: int = Field(default=1, ge=1, description="Positive version starting at 1.")
    supersedes_version: Optional[int] = Field(
        default=None, ge=1, description="Immediately prior version, or null for version 1."
    )
    grower_id: str = Field(default="", description="Member grower business key; immutable per order_id.")
    block_id: str = Field(default="", description="Member block business key; immutable per order_id.")
    acres: float = Field(default=1.0, gt=0, description="Ordered acreage snapshot; must be positive.")
    hives_required: int = Field(default=1, ge=0, description="ceil(acres x hive_density_per_acre) in hives.")
    hive_density_per_acre: float = Field(
        default=DEFAULT_HIVE_DENSITY, gt=0, description="Ordered hives per acre decimal; must be positive."
    )
    placement_window_start: str = Field(
        default="2026-02-20", description="Inclusive placement window start (America/Los_Angeles local date)."
    )
    placement_window_end: str = Field(
        default="2026-02-26", description="Inclusive placement window end (America/Los_Angeles local date)."
    )
    pesticide_restriction_start: str = Field(
        default="2026-02-19", description="Inclusive no-application period start (local date)."
    )
    pesticide_restriction_end: str = Field(
        default="2026-03-15", description="Inclusive no-application period end (local date)."
    )
    order_status: OrderStatus = Field(
        default="ISSUED", description="ISSUED or CANCELLED; the status this version publishes."
    )
    issued_at: Optional[str] = Field(
        default=None, description="ISO 8601 UTC export timestamp; null while the version is an unsent draft."
    )
    local_state: LocalLifecycle = Field(default="DRAFT", description="DRAFT (no peer wire) or EXPORTED.")
    handoff_status: HandoffStatus = Field(
        default="UNSENT", description="UNSENT for drafts and SENT once the order wire was written."
    )


class PlacementConfirmation(BaseModel):
    """Received copy of a Golden Valley Apiaries placement confirmation (evidence, not custody)."""

    placement_id: str = Field(default="", description="Beekeeper placement business key, preserved verbatim.")
    version: int = Field(default=1, ge=1, description="Positive received version.")
    supersedes_version: Optional[int] = Field(
        default=None, ge=1, description="Immediately prior version, or null for version 1."
    )
    order_id: str = Field(default="", description="Cited order business key, preserved verbatim.")
    order_version: int = Field(default=1, ge=1, description="Exact consumed order version.")
    grower_id: str = Field(default="", description="Cited grower business key.")
    block_id: str = Field(default="", description="Cited block business key.")
    apiary_registration_id: str = Field(default="", description="County apiary registration business key.")
    apiary_lot_id: str = Field(default="", description="Beekeeper apiary lot business key.")
    hives_placed: int = Field(default=0, ge=0, description="Integer hives placed, nonnegative.")
    placed_at: str = Field(default="", description="ISO 8601 UTC placement event timestamp, preserved verbatim.")
    placement_status: PlacementStatus = Field(default="ACTIVE", description="ACTIVE or WITHDRAWN.")
    received_at: str = Field(default="", description="Local ISO 8601 UTC receipt timestamp outside the wire.")


class InspectionCertificate(BaseModel):
    """Received copy of a Stanislaus County apiary-office inspection certificate."""

    certificate_id: str = Field(default="", description="County certificate business key, preserved verbatim.")
    version: int = Field(default=1, ge=1, description="Positive received version.")
    supersedes_version: Optional[int] = Field(
        default=None, ge=1, description="Immediately prior version, or null for version 1."
    )
    placement_id: str = Field(default="", description="Cited placement business key.")
    placement_version: int = Field(default=1, ge=1, description="Exact consumed placement version.")
    order_id: str = Field(default="", description="Cited order business key.")
    order_version: int = Field(default=1, ge=1, description="Exact consumed order version.")
    apiary_registration_id: str = Field(default="", description="County apiary registration business key.")
    apiary_lot_id: str = Field(default="", description="Beekeeper apiary lot business key.")
    inspection_date: str = Field(default="2026-02-24", description="Inspection local calendar date.")
    colony_strength_avg: float = Field(
        default=0.0, description="Decimal frames of adult bees; non-null on an issued certificate."
    )
    pest_findings: List[PestFinding] = Field(
        default_factory=list, description="Finding codes; an empty list means no finding."
    )
    certificate_status: CertificateStatus = Field(
        default="PASS", description="PASS, CONDITIONAL, FAIL or VOIDED, as determined by the county office."
    )
    valid_until: str = Field(default="2026-03-15", description="Inclusive validity end local calendar date.")
    next_action: NextAction = Field(default="NONE", description="Follow-up action requested by the county office.")
    lab_report_id: Optional[str] = Field(
        default=None, description="Laboratory report pointer string when cited, otherwise null."
    )
    issued_at: str = Field(default="", description="ISO 8601 UTC certificate issue timestamp, preserved verbatim.")
    received_at: str = Field(default="", description="Local ISO 8601 UTC receipt timestamp outside the wire.")


class ServiceAcceptance(BaseModel):
    """Cooperative-owned versioned service acceptance exported to the beekeeper."""

    acceptance_id: str = Field(default="", description="Acceptance business key, e.g. ACC-2026-0019.")
    version: int = Field(default=1, ge=1, description="Positive version starting at 1.")
    supersedes_version: Optional[int] = Field(
        default=None, ge=1, description="Immediately prior version, or null for version 1."
    )
    order_id: str = Field(default="", description="Cited order business key.")
    order_version: int = Field(default=1, ge=1, description="Exact consumed order version.")
    placement_id: str = Field(default="", description="Cited placement business key.")
    placement_version: int = Field(default=1, ge=1, description="Exact consumed placement version.")
    certificate_id: str = Field(default="", description="Cited operative certificate business key.")
    certificate_version: int = Field(default=1, ge=1, description="Exact consumed certificate version.")
    decision: Decision = Field(default="ACCEPTED", description="ACCEPTED, ACCEPTED_WITH_CONDITIONS or REJECTED.")
    reason_code: Optional[ReasonCode] = Field(
        default=None, description="Null for ACCEPTED; otherwise the derived non-conformity reason."
    )
    reinspection_required_by: Optional[str] = Field(
        default=None, description="Local calendar date only for ACCEPTED_WITH_CONDITIONS, otherwise null."
    )
    acceptance_status: AcceptanceStatus = Field(default="FINAL", description="FINAL or VOIDED.")
    decided_at: str = Field(default="", description="ISO 8601 UTC decision timestamp.")
    local_state: LocalLifecycle = Field(default="DRAFT", description="DRAFT (no peer wire) or EXPORTED.")
    handoff_status: HandoffStatus = Field(
        default="UNSENT", description="UNSENT for drafts and SENT once the acceptance wire was written."
    )

    @model_validator(mode="after")
    def _check_decision_fields(self) -> "ServiceAcceptance":
        if self.decision == "ACCEPTED":
            if self.reason_code is not None:
                raise ValueError("reason_code must be null when decision is ACCEPTED")
            if self.reinspection_required_by is not None:
                raise ValueError("reinspection_required_by must be null when decision is ACCEPTED")
        else:
            if self.reason_code is None:
                raise ValueError("reason_code is required unless decision is ACCEPTED")
            if self.decision == "REJECTED" and self.reinspection_required_by is not None:
                raise ValueError("reinspection_required_by must be null when decision is REJECTED")
            if self.decision == "ACCEPTED_WITH_CONDITIONS" and self.reinspection_required_by is None:
                raise ValueError("reinspection_required_by is required when decision is ACCEPTED_WITH_CONDITIONS")
        return self


class MainModel(BaseModel):
    """Complete cooperative console state."""

    current_time: str = Field(
        default="2026-02-18T16:00:00+00:00",
        description="ISO 8601 UTC instant owned by the runtime; tools read it and never advance it.",
    )
    time_zone: str = Field(
        default="America/Los_Angeles", description="IANA zone used to evaluate every local calendar date."
    )
    growers: Dict[str, Grower] = Field(default_factory=dict, description="Member growers keyed by grower_id.")
    blocks: Dict[str, Block] = Field(default_factory=dict, description="Member blocks keyed by block_id.")
    orders: Dict[str, List[PollinationOrder]] = Field(
        default_factory=dict, description="Pollination order versions keyed by order_id."
    )
    placements: Dict[str, List[PlacementConfirmation]] = Field(
        default_factory=dict, description="Received placement versions keyed by placement_id."
    )
    certificates: Dict[str, List[InspectionCertificate]] = Field(
        default_factory=dict, description="Received certificate versions keyed by certificate_id."
    )
    acceptances: Dict[str, List[ServiceAcceptance]] = Field(
        default_factory=dict, description="Service acceptance versions keyed by acceptance_id."
    )
    order_seq: int = Field(default=0, ge=0, description="Last numeric suffix issued for an order id.")
    acceptance_seq: int = Field(default=0, ge=0, description="Last numeric suffix issued for an acceptance id.")


DATABASE_SCHEMA = [
    Grower,
    Block,
    PollinationOrder,
    PlacementConfirmation,
    InspectionCertificate,
    ServiceAcceptance,
    MainModel,
]


# --------------------------------------------------------------------------- #
# Argument validation helpers
# --------------------------------------------------------------------------- #


class _Refusal(Exception):
    """Internal refusal carrying the native error envelope."""

    def __init__(self, code: str, message: str, field: Optional[str] = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field

    def envelope(self) -> dict:
        return {
            "success": False,
            "error": {"code": self.code, "message": self.message, "field": self.field},
        }


def _string(value: object, field: str) -> str:
    if not isinstance(value, str):
        raise _Refusal("INVALID_ARGUMENT", f"{field} must be a string; got {type(value).__name__}.", field)
    return value


def _integer(value: object, field: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise _Refusal("INVALID_ARGUMENT", f"{field} must be an integer; got {value!r}.", field)
    return value


def _decimal(value: object, field: str) -> Decimal:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise _Refusal("INVALID_ARGUMENT", f"{field} must be a number; got {type(value).__name__}.", field)
    parsed = Decimal(str(value))
    if not parsed.is_finite():
        raise _Refusal("INVALID_ARGUMENT", f"{field} must be a finite number; got {value!r}.", field)
    return parsed


def _boolean(value: object, field: str) -> bool:
    if not isinstance(value, bool):
        raise _Refusal("INVALID_ARGUMENT", f"{field} must be a boolean; got {value!r}.", field)
    return value


def _local_date(value: object, field: str) -> date:
    text = _string(value, field)
    if len(text) != 10 or re.fullmatch(r"\d{4}-\d{2}-\d{2}", text) is None:
        raise _Refusal(
            "INVALID_DATE",
            f"{field} must be a calendar date as YYYY-MM-DD in America/Los_Angeles; got {text!r}.",
            field,
        )
    try:
        return date.fromisoformat(text)
    except ValueError:
        raise _Refusal("INVALID_DATE", f"{field} is not a real calendar date: {text!r}.", field)


def _timestamp(value: object, field: str) -> datetime:
    text = _string(value, field)
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        raise _Refusal(
            "INVALID_TIMESTAMP",
            f"{field} must be an ISO 8601 UTC timestamp such as 2026-02-20T17:45:00Z; got {text!r}.",
            field,
        )
    if parsed.tzinfo is None:
        raise _Refusal(
            "INVALID_TIMESTAMP", f"{field} must include a Z designator or UTC offset; got {text!r}.", field
        )
    return parsed.astimezone(timezone.utc)


def _positive(value: Decimal, field: str) -> Decimal:
    if value <= 0:
        raise _Refusal("INVALID_ARGUMENT", f"{field} must be greater than 0; got {value}.", field)
    return value


def _ordered_window(start: date, end: date, label: str) -> None:
    if end < start:
        raise _Refusal(
            "INVALID_WINDOW",
            f"{label} end {end.isoformat()} is before its start {start.isoformat()}; "
            f"the end must be on or after the start.",
            f"{label}_end",
        )


def _ceil_hives(acres: Decimal, density: Decimal) -> int:
    product = acres * density
    if not product.is_finite():
        raise _Refusal("INVALID_ARGUMENT", "acres x hive_density_per_acre is not a finite number.", "acres")
    return int(product.to_integral_value(rounding=ROUND_CEILING))


# --------------------------------------------------------------------------- #
# Authoring hook
# --------------------------------------------------------------------------- #


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Validate cooperative domain invariants for Seed/Advance authoring (read-only)."""
    growers = after.get("growers") or {}
    blocks = after.get("blocks") or {}

    for block_key, block in blocks.items():
        if block.get("block_id") != block_key:
            raise ValueError(
                f"block /blocks/{block_key} must store block_id {block_key!r}; got {block.get('block_id')!r}"
            )
        if block.get("grower_id") not in growers:
            raise ValueError(
                f"block {block_key} cites grower {block.get('grower_id')!r}, which is missing from /growers; "
                f"add that grower or cite one of {sorted(growers)}"
            )
        if float(block.get("acres", 0.0)) <= 0.0:
            raise ValueError(f"block {block_key} acres must be positive; got {block.get('acres')!r}")

    orders = after.get("orders") or {}
    for order_key, versions in orders.items():
        ordered = sorted(versions, key=lambda item: item.get("version", 0))
        numbers = [item.get("version") for item in ordered]
        if numbers != list(range(1, len(numbers) + 1)):
            raise ValueError(
                f"order {order_key} versions must be contiguous starting at 1; got {numbers}"
            )
        identity = None
        for index, version in enumerate(ordered, start=1):
            if version.get("order_id") != order_key:
                raise ValueError(
                    f"order /orders/{order_key} version {index} must store order_id {order_key!r}; "
                    f"got {version.get('order_id')!r}"
                )
            expected_supersedes = None if index == 1 else index - 1
            if version.get("supersedes_version") != expected_supersedes:
                raise ValueError(
                    f"order {order_key} v{index} supersedes_version must be {expected_supersedes!r}; "
                    f"got {version.get('supersedes_version')!r}"
                )
            current_identity = (version.get("grower_id"), version.get("block_id"))
            if identity is None:
                identity = current_identity
                grower_id, block_id = current_identity
                if grower_id not in growers:
                    raise ValueError(
                        f"order {order_key} v{index} cites grower {grower_id!r}, which is missing from "
                        f"/growers; add that grower or cite one of {sorted(growers)}"
                    )
                if block_id not in blocks:
                    raise ValueError(
                        f"order {order_key} v{index} cites block {block_id!r}, which is missing from "
                        f"/blocks; add that block or cite one of {sorted(blocks)}"
                    )
                if blocks[block_id].get("grower_id") != grower_id:
                    raise ValueError(
                        f"order {order_key} v{index} cites block {block_id!r} owned by "
                        f"{blocks[block_id].get('grower_id')!r}, not grower {grower_id!r}; cite a block of "
                        f"the same grower or issue a new order_id"
                    )
            elif current_identity != identity:  # noqa: SIM114
                raise ValueError(
                    f"order {order_key} v{index} changes grower/block identity from "
                    f"{identity[0]!r}/{identity[1]!r} to {current_identity[0]!r}/{current_identity[1]!r}; "
                    f"a wrong identity needs a CANCELLED version plus a new order_id"
                )
            try:
                expected_hives = _ceil_hives(
                    Decimal(str(version.get("acres"))), Decimal(str(version.get("hive_density_per_acre")))
                )
            except Exception:
                raise ValueError(
                    f"order {order_key} v{index} acres and hive_density_per_acre must be finite positive numbers; "
                    f"got {version.get('acres')!r} and {version.get('hive_density_per_acre')!r}"
                )
            if version.get("hives_required") != expected_hives:
                raise ValueError(
                    f"order {order_key} v{index} hives_required must be {expected_hives} "
                    f"(ceil of acres x density); got {version.get('hives_required')!r}"
                )
            if version.get("placement_window_end") < version.get("placement_window_start"):
                raise ValueError(
                    f"order {order_key} v{index} placement_window_end "
                    f"{version.get('placement_window_end')!r} is before placement_window_start "
                    f"{version.get('placement_window_start')!r}"
                )
            if version.get("pesticide_restriction_end") < version.get("pesticide_restriction_start"):
                raise ValueError(
                    f"order {order_key} v{index} pesticide_restriction_end "
                    f"{version.get('pesticide_restriction_end')!r} is before pesticide_restriction_start "
                    f"{version.get('pesticide_restriction_start')!r}"
                )
            if version.get("local_state") == "EXPORTED" and not version.get("issued_at"):
                raise ValueError(
                    f"order {order_key} v{index} is EXPORTED but issued_at is empty; set the export instant"
                )
            if version.get("local_state") == "DRAFT" and version.get("issued_at") is not None:
                raise ValueError(
                    f"order {order_key} v{index} is an unsent draft but carries issued_at "
                    f"{version.get('issued_at')!r}; drafts have no wire"
                )

    # Received peer evidence is stored verbatim even when it cites a peer record this
    # console does not hold (a placement may cite an unseen order version, a certificate
    # may cite an unseen placement); eligibility is judged at acceptance time instead.
    placements = after.get("placements") or {}
    for placement_key, versions in placements.items():
        for record in versions:
            if record.get("placement_id") != placement_key:
                raise ValueError(
                    f"placement /placements/{placement_key} must store placement_id {placement_key!r}; "
                    f"got {record.get('placement_id')!r}"
                )

    certificates = after.get("certificates") or {}
    for certificate_key, versions in certificates.items():
        for record in versions:
            if record.get("certificate_id") != certificate_key:
                raise ValueError(
                    f"certificate /certificates/{certificate_key} must store certificate_id "
                    f"{certificate_key!r}; got {record.get('certificate_id')!r}"
                )

    acceptances = after.get("acceptances") or {}
    for acceptance_key, versions in acceptances.items():
        for record in versions:
            if record.get("acceptance_id") != acceptance_key:
                raise ValueError(
                    f"acceptance /acceptances/{acceptance_key} must store acceptance_id "
                    f"{acceptance_key!r}; got {record.get('acceptance_id')!r}"
                )
            order_id = record.get("order_id")
            if order_id not in orders or record.get("order_version") not in [
                item.get("version") for item in orders[order_id]
            ]:
                raise ValueError(
                    f"acceptance {acceptance_key} v{record.get('version')} cites order {order_id!r} "
                    f"version {record.get('order_version')!r}, which the cooperative does not hold"
                )
            placement_id = record.get("placement_id")
            if placement_id not in placements or record.get("placement_version") not in [
                item.get("version") for item in placements[placement_id]
            ]:
                raise ValueError(
                    f"acceptance {acceptance_key} v{record.get('version')} cites placement "
                    f"{placement_id!r} version {record.get('placement_version')!r}, which was never received"
                )
            certificate_id = record.get("certificate_id")
            if certificate_id not in certificates or record.get("certificate_version") not in [
                item.get("version") for item in certificates[certificate_id]
            ]:
                raise ValueError(
                    f"acceptance {acceptance_key} v{record.get('version')} cites certificate "
                    f"{certificate_id!r} version {record.get('certificate_version')!r}, which was never received"
                )
            decision = record.get("decision")
            if decision == "ACCEPTED" and record.get("reason_code") is not None:
                raise ValueError(
                    f"acceptance {acceptance_key} v{record.get('version')} is ACCEPTED but carries "
                    f"reason_code {record.get('reason_code')!r}; ACCEPTED requires null"
                )
            if decision != "ACCEPTED" and record.get("reason_code") is None:
                raise ValueError(
                    f"acceptance {acceptance_key} v{record.get('version')} is {decision!r} and requires a "
                    f"reason_code from COLONY_STRENGTH_BELOW_MINIMUM, PEST_FINDING_UNRESOLVED, "
                    f"PLACEMENT_INCOMPLETE, PESTICIDE_RESTRICTION_BREACH"
                )
            if decision != "ACCEPTED_WITH_CONDITIONS" and record.get("reinspection_required_by") is not None:
                raise ValueError(
                    f"acceptance {acceptance_key} v{record.get('version')} is {decision!r} but carries "
                    f"reinspection_required_by {record.get('reinspection_required_by')!r}; only "
                    f"ACCEPTED_WITH_CONDITIONS carries that date"
                )

    if mode == "advance":
        for section in ("growers", "blocks", "orders", "acceptances"):
            if (before.get(section) or {}) != (after.get(section) or {}):
                raise ValueError(
                    f"advance mode may not write /{section}; orders, acceptances and reference rows are "
                    f"cooperative user outcomes"
                )
        for section in ("placements", "certificates"):
            prior = before.get(section) or {}
            current = after.get(section) or {}
            for key, records in prior.items():
                for record in records:
                    if record not in (current.get(key) or []):
                        raise ValueError(
                            f"advance mode may not alter the received {section} record {key} "
                            f"v{record.get('version')}; received peer evidence is immutable"
                        )


# --------------------------------------------------------------------------- #
# Environment
# --------------------------------------------------------------------------- #


class StanislausOrchardCoop:
    """Cooperative field-operations console for the 2026 Stanislaus almond bloom."""

    def __init__(self, config: dict) -> None:
        self.config = MainModel(**config)
        if not self.config.growers and not self.config.blocks and not self.config.orders:
            self._load_opening_state()

    # -- opening fixture ---------------------------------------------------- #

    def _load_opening_state(self) -> None:
        self.config.growers["GROWER-SC-014"] = Grower(
            grower_id="GROWER-SC-014", display_name="Riverbend Almond Growers"
        )
        self.config.blocks["BLOCK-SC-221"] = Block(
            block_id="BLOCK-SC-221",
            grower_id="GROWER-SC-014",
            display_name="Riverbend Block 221",
            acres=38.5,
        )
        self.config.orders["ORD-2026-014"] = [
            PollinationOrder(
                order_id="ORD-2026-014",
                version=1,
                supersedes_version=None,
                grower_id="GROWER-SC-014",
                block_id="BLOCK-SC-221",
                acres=38.5,
                hives_required=77,
                hive_density_per_acre=2.0,
                placement_window_start="2026-02-20",
                placement_window_end="2026-02-26",
                pesticide_restriction_start="2026-02-19",
                pesticide_restriction_end="2026-03-15",
                order_status="ISSUED",
                issued_at="2026-02-18T15:30:00Z",
                local_state="EXPORTED",
                handoff_status="SENT",
            )
        ]
        self.config.order_seq = 14
        self.config.acceptance_seq = 0

    # -- clock helpers ------------------------------------------------------ #

    def _now_dt(self) -> datetime:
        return _timestamp(self.config.current_time, "current_time")

    def _now_text(self) -> str:
        return self._now_dt().strftime("%Y-%m-%dT%H:%M:%SZ")

    def _local_date_of(self, moment: datetime) -> date:
        return moment.astimezone(ZoneInfo(self.config.time_zone)).date()

    def _decided_local_date(self) -> date:
        return self._local_date_of(self._now_dt())

    # -- id allocation ------------------------------------------------------ #

    def _order_ids_in_use(self) -> set:
        taken = set(self.config.orders)
        for collection in (self.config.placements, self.config.certificates, self.config.acceptances):
            for versions in collection.values():
                for record in versions:
                    taken.add(record.order_id)
        return taken

    def _next_order_seq(self) -> int:
        taken = self._order_ids_in_use()
        candidate = self.config.order_seq
        while True:
            candidate += 1
            if f"ORD-2026-{candidate:03d}" not in taken:
                return candidate

    def _next_acceptance_seq(self) -> int:
        taken = set(self.config.acceptances)
        candidate = self.config.acceptance_seq
        while True:
            candidate += 1
            if f"ACC-2026-{candidate:03d}" not in taken:
                return candidate

    # -- record lookup ------------------------------------------------------ #

    def _current_order(self, order_id: str) -> Optional[PollinationOrder]:
        versions = self.config.orders.get(order_id)
        if not versions:
            return None
        return max(versions, key=lambda item: item.version)

    def _current_placement(self, placement_id: str) -> Optional[PlacementConfirmation]:
        versions = self.config.placements.get(placement_id)
        if not versions:
            return None
        return max(versions, key=lambda item: item.version)

    def _operative_certificate(
        self, placement: PlacementConfirmation, order_version: int
    ) -> Optional[InspectionCertificate]:
        candidates: List[InspectionCertificate] = []
        for versions in self.config.certificates.values():
            current = max(versions, key=lambda item: item.version)
            if (
                current.placement_id == placement.placement_id
                and current.placement_version == placement.version
                and current.order_id == placement.order_id
                and current.order_version == order_version
            ):
                candidates.append(current)
        if not candidates:
            return None
        candidates.sort(key=lambda item: (_timestamp(item.issued_at, "issued_at"), item.certificate_id), reverse=True)
        return candidates[0]

    # -- serializers -------------------------------------------------------- #

    @staticmethod
    def _order_wire(record: PollinationOrder) -> dict:
        return {
            "order_id": record.order_id,
            "version": record.version,
            "supersedes_version": record.supersedes_version,
            "grower_id": record.grower_id,
            "block_id": record.block_id,
            "acres": record.acres,
            "hives_required": record.hives_required,
            "hive_density_per_acre": record.hive_density_per_acre,
            "placement_window_start": record.placement_window_start,
            "placement_window_end": record.placement_window_end,
            "pesticide_restriction_start": record.pesticide_restriction_start,
            "pesticide_restriction_end": record.pesticide_restriction_end,
            "order_status": record.order_status,
            "issued_at": record.issued_at,
        }

    def _order_draft_view(self, record: PollinationOrder) -> dict:
        view = self._order_wire(record)
        view["local_state"] = record.local_state
        view["handoff_status"] = record.handoff_status
        return view

    def _order_list_view(self, record: PollinationOrder, current: bool) -> dict:
        view = self._order_draft_view(record)
        view["current"] = current
        return view

    @staticmethod
    def _placement_wire(record: PlacementConfirmation) -> dict:
        return {key: getattr(record, key) for key in PLACEMENT_WIRE_KEYS}

    def _placement_list_view(self, record: PlacementConfirmation, current: bool) -> dict:
        view = self._placement_wire(record)
        view["received_at"] = record.received_at
        view["current"] = current
        return view

    @staticmethod
    def _certificate_wire(record: InspectionCertificate) -> dict:
        return {key: getattr(record, key) for key in CERTIFICATE_WIRE_KEYS}

    def _certificate_list_view(self, record: InspectionCertificate, current: bool) -> dict:
        view = self._certificate_wire(record)
        view["pest_findings"] = list(record.pest_findings)
        view["received_at"] = record.received_at
        view["current"] = current
        return view

    @staticmethod
    def _acceptance_wire(record: ServiceAcceptance) -> dict:
        return {key: getattr(record, key) for key in ACCEPTANCE_WIRE_KEYS}

    def _acceptance_draft_view(self, record: ServiceAcceptance) -> dict:
        view = self._acceptance_wire(record)
        view["local_state"] = record.local_state
        view["handoff_status"] = record.handoff_status
        return view

    def _acceptance_list_view(self, record: ServiceAcceptance, current: bool, stale: bool) -> dict:
        view = self._acceptance_draft_view(record)
        view["current"] = current
        view["stale"] = stale
        return view

    # -- evidence helpers --------------------------------------------------- #

    def _acceptance_is_stale(self, record: ServiceAcceptance) -> bool:
        if record.local_state != "EXPORTED" or record.acceptance_status != "FINAL":
            return False
        order = self._current_order(record.order_id)
        if (
            order is None
            or order.version != record.order_version
            or order.local_state != "EXPORTED"
            or order.order_status != "ISSUED"
        ):
            return True
        placement = self._current_placement(record.placement_id)
        if (
            placement is None
            or placement.version != record.placement_version
            or placement.placement_status != "ACTIVE"
            or placement.order_id != record.order_id
            or placement.order_version != record.order_version
        ):
            return True
        certificate = self._operative_certificate(placement, record.order_version)
        if (
            certificate is None
            or certificate.certificate_id != record.certificate_id
            or certificate.version != record.certificate_version
            or certificate.certificate_status == "VOIDED"
        ):
            return True
        if self._local_date_of(_timestamp(record.decided_at, "decided_at")) > _local_date(
            certificate.valid_until, "valid_until"
        ):
            return True
        return False

    def _resolve_evidence(self, order_id: str):
        order = self._current_order(order_id)
        if order is None:
            raise _Refusal(
                "UNKNOWN_ORDER",
                f"Order {order_id!r} is not held by this cooperative; list_pollination_orders shows known orders.",
                "order_id",
            )
        if order.local_state != "EXPORTED" or order.handoff_status != "SENT":
            raise _Refusal(
                "ORDER_NOT_EXPORTED",
                f"Order {order_id} v{order.version} is still an unsent draft; export it before evaluating service.",
                "order_id",
            )
        if order.order_status != "ISSUED":
            raise _Refusal(
                "ORDER_NOT_ISSUED",
                f"Order {order_id} v{order.version} is {order.order_status}; a cancelled order authorises no "
                f"placement or acceptance.",
                "order_id",
            )

        citing: List[PlacementConfirmation] = []
        for versions in self.config.placements.values():
            current = max(versions, key=lambda item: item.version)
            if current.order_id == order_id and current.order_version == order.version:
                citing.append(current)

        active = [item for item in citing if item.placement_status == "ACTIVE"]
        mismatched = [
            item for item in active if item.grower_id != order.grower_id or item.block_id != order.block_id
        ]
        if mismatched:
            raise _Refusal(
                "PLACEMENT_IDENTITY_MISMATCH",
                f"Current placement {mismatched[0].placement_id} v{mismatched[0].version} cites "
                f"{mismatched[0].grower_id!r}/{mismatched[0].block_id!r} but order {order_id} v{order.version} "
                f"is for {order.grower_id!r}/{order.block_id!r}; the beekeeper must correct the placement.",
                "placement_id",
            )
        matching = [
            item for item in active if item.grower_id == order.grower_id and item.block_id == order.block_id
        ]
        if not matching:
            raise _Refusal(
                "PLACEMENT_UNAVAILABLE",
                f"No current ACTIVE placement cites order {order_id} version {order.version}; wait for the "
                f"beekeeper's placement confirmation for the current order version.",
                "placement_id",
            )
        if len(matching) > 1:
            raise _Refusal(
                "MULTIPLE_ACTIVE_PLACEMENTS",
                f"{len(matching)} current ACTIVE placements cite order {order_id} version {order.version} "
                f"({', '.join(sorted(item.placement_id for item in matching))}); only one may support an "
                f"acceptance, so the others must be WITHDRAWN by received versions.",
                "placement_id",
            )
        placement = matching[0]

        certificate = self._operative_certificate(placement, order.version)
        if certificate is None:
            raise _Refusal(
                "CERTIFICATE_UNAVAILABLE",
                f"No inspection certificate cites placement {placement.placement_id} v{placement.version} of "
                f"order {order_id} v{order.version}; wait for the county office certificate.",
                "certificate_id",
            )
        if certificate.certificate_status == "VOIDED":
            raise _Refusal(
                "CERTIFICATE_VOIDED",
                f"The operative certificate {certificate.certificate_id} v{certificate.version} is VOIDED; an "
                f"older PASS never revives, so wait for a corrected or replacement certificate.",
                "certificate_id",
            )

        now = self._now_dt()
        if now < OPENING_INSTANT:
            raise _Refusal(
                "CLOCK_BEFORE_OPENING",
                f"current_time {self.config.current_time} precedes the shared opening instant "
                f"2026-02-18T16:00:00Z; a decision cannot be recorded before opening.",
                "current_time",
            )
        placed_at = _timestamp(placement.placed_at, "placed_at")
        if now < placed_at:
            raise _Refusal(
                "EVIDENCE_NOT_YET_VALID",
                f"current_time {self._now_text()} precedes placement event time {placement.placed_at}; "
                f"the decision cannot be dated before the placement.",
                "placed_at",
            )
        issued_at = _timestamp(certificate.issued_at, "issued_at")
        if now < issued_at:
            raise _Refusal(
                "EVIDENCE_NOT_YET_VALID",
                f"current_time {self._now_text()} precedes certificate issue time {certificate.issued_at}; "
                f"the decision cannot be dated before the certificate.",
                "issued_at",
            )
        return order, placement, certificate

    def _derive_decision(
        self,
        order: PollinationOrder,
        placement: PlacementConfirmation,
        certificate: InspectionCertificate,
        reinspection_text: Optional[str],
    ):
        decided_local = self._decided_local_date()
        valid_until = _local_date(certificate.valid_until, "valid_until")
        if decided_local > valid_until:
            raise _Refusal(
                "CERTIFICATE_EXPIRED",
                f"Certificate {certificate.certificate_id} v{certificate.version} is valid until "
                f"{certificate.valid_until}, before the decision date {decided_local.isoformat()}; "
                f"an acceptance cannot cite it.",
                "valid_until",
            )

        placed_local = self._local_date_of(_timestamp(placement.placed_at, "placed_at"))
        window_start = _local_date(order.placement_window_start, "placement_window_start")
        window_end = _local_date(order.placement_window_end, "placement_window_end")
        within_window = window_start <= placed_local <= window_end

        findings = list(certificate.pest_findings)
        strength = Decimal(str(certificate.colony_strength_avg))

        decision: str
        reason: Optional[str]
        if placement.hives_placed < order.hives_required or not within_window:
            decision = "REJECTED"
            reason = "PLACEMENT_INCOMPLETE"
        else:
            status = certificate.certificate_status
            if status == "PASS":
                if findings or certificate.next_action != "NONE" or strength < MIN_COLONY_STRENGTH:
                    raise _Refusal(
                        "CERTIFICATE_INCONSISTENT",
                        f"Certificate {certificate.certificate_id} v{certificate.version} is PASS but reports "
                        f"pest_findings {findings}, next_action {certificate.next_action} and colony_strength_avg "
                        f"{certificate.colony_strength_avg}; a PASS with a non-conformity cannot be accepted — "
                        f"request a corrected certificate.",
                        "certificate_status",
                    )
                decision = "ACCEPTED"
                reason = None
            elif status in ("CONDITIONAL", "FAIL"):
                if "PESTICIDE_RESIDUE_DETECTED" in findings:
                    reason = "PESTICIDE_RESTRICTION_BREACH"
                elif strength < MIN_COLONY_STRENGTH:
                    reason = "COLONY_STRENGTH_BELOW_MINIMUM"
                elif findings or certificate.next_action != "NONE":
                    reason = "PEST_FINDING_UNRESOLVED"
                else:
                    raise _Refusal(
                        "REASON_UNDERIVABLE",
                        f"Certificate {certificate.certificate_id} v{certificate.version} is {status} but reports "
                        f"no pesticide finding, colony strength {certificate.colony_strength_avg} "
                        f"(minimum {MIN_COLONY_STRENGTH}), pest_findings {findings} and next_action "
                        f"{certificate.next_action}; no permitted reason applies, so wait for a corrected "
                        f"certificate instead of inventing one.",
                        "certificate_status",
                    )
                decision = "ACCEPTED_WITH_CONDITIONS" if status == "CONDITIONAL" else "REJECTED"
            else:
                raise _Refusal(
                    "CERTIFICATE_VOIDED",
                    f"Certificate {certificate.certificate_id} v{certificate.version} is VOIDED and supports no "
                    f"acceptance.",
                    "certificate_status",
                )

        if decision == "ACCEPTED_WITH_CONDITIONS":
            if reinspection_text is None:
                raise _Refusal(
                    "REINSPECTION_DATE_REQUIRED",
                    f"Decision ACCEPTED_WITH_CONDITIONS requires reinspection_required_by as a local date on or "
                    f"after {decided_local.isoformat()} and on or before {certificate.valid_until}.",
                    "reinspection_required_by",
                )
            reinspection = _local_date(reinspection_text, "reinspection_required_by")
            if reinspection < decided_local or reinspection > valid_until:
                raise _Refusal(
                    "INVALID_REINSPECTION_DATE",
                    f"reinspection_required_by must fall between the decision date "
                    f"{decided_local.isoformat()} and certificate valid_until {certificate.valid_until}; "
                    f"got {reinspection_text!r}.",
                    "reinspection_required_by",
                )
            reinspection_value: Optional[str] = reinspection_text
        else:
            if reinspection_text is not None:
                raise _Refusal(
                    "REINSPECTION_DATE_NOT_ALLOWED",
                    f"reinspection_required_by applies only to ACCEPTED_WITH_CONDITIONS; the derived decision is "
                    f"{decision}, so omit it.",
                    "reinspection_required_by",
                )
            reinspection_value = None

        return decision, reason, reinspection_value

    # ------------------------------------------------------------------ #
    # Reference readback
    # ------------------------------------------------------------------ #

    @tool
    def list_growers(self) -> dict:
        """List cooperative member growers and their business keys.

        Returns:
            dict: {"growers": [{"grower_id", "display_name"}, ...] sorted by grower_id, "total": int}. Use the
            returned grower_id values with list_blocks and create_order_draft.
        """
        rows = [
            {"grower_id": grower.grower_id, "display_name": grower.display_name}
            for _, grower in sorted(self.config.growers.items())
        ]
        return {"growers": rows, "total": len(rows)}

    @tool
    def list_blocks(self, grower_id: Optional[str] = None) -> dict:
        """List cooperative blocks with owning grower and reference acreage.

        Args:
            grower_id: Optional cooperative grower business key used as an exact filter; omit to list every
                block. Obtain values from list_growers.

        Returns:
            dict: {"blocks": [{"block_id", "grower_id", "display_name", "acres"}, ...] sorted by block_id,
            "total": int}. An unknown grower_id yields an empty list.
        """
        try:
            filter_grower = None if grower_id is None else _string(grower_id, "grower_id")
        except _Refusal as exc:
            return exc.envelope()
        rows = []
        for _, block in sorted(self.config.blocks.items()):
            if filter_grower is not None and block.grower_id != filter_grower:
                continue
            rows.append(
                {
                    "block_id": block.block_id,
                    "grower_id": block.grower_id,
                    "display_name": block.display_name,
                    "acres": block.acres,
                }
            )
        return {"blocks": rows, "total": len(rows)}

    # ------------------------------------------------------------------ #
    # Orders
    # ------------------------------------------------------------------ #

    @tool
    def create_order_draft(
        self,
        grower_id: str,
        block_id: str,
        acres: float,
        placement_window_start: str,
        placement_window_end: str,
        pesticide_restriction_start: str,
        pesticide_restriction_end: str,
        hive_density_per_acre: float = DEFAULT_HIVE_DENSITY,
    ) -> dict:
        """Create an unsent version-1 pollination order draft for a member block.

        Validates that the grower and block exist and that the block belongs to the grower, that acres and
        density are positive, and that each window end is not before its start. hives_required is
        ceil(acres x density) computed in exact decimal arithmetic. No wire is sent; export_pollination_order
        publishes the draft later.

        Args:
            grower_id: Cooperative member grower business key from list_growers, e.g. GROWER-SC-014.
            block_id: Cooperative block business key belonging to grower_id, from list_blocks.
            acres: Positive ordered acreage decimal snapshot.
            placement_window_start: Inclusive placement window start, America/Los_Angeles date YYYY-MM-DD.
            placement_window_end: Inclusive placement window end, not before the start.
            pesticide_restriction_start: Inclusive no-application period start date.
            pesticide_restriction_end: Inclusive no-application period end date, not before the start.
            hive_density_per_acre: Positive hives per acre decimal; defaults to 2.0.

        Returns:
            dict: The full draft record (order wire keys, issued_at null, local_state DRAFT,
            handoff_status UNSENT). Refusals return {"success": false, "error": {code, message, field}}.
        """
        try:
            gid = _string(grower_id, "grower_id")
            bid = _string(block_id, "block_id")
            acres_value = _positive(_decimal(acres, "acres"), "acres")
            density_value = _positive(_decimal(hive_density_per_acre, "hive_density_per_acre"), "hive_density_per_acre")
            placement_start = _local_date(placement_window_start, "placement_window_start")
            placement_end = _local_date(placement_window_end, "placement_window_end")
            restriction_start = _local_date(pesticide_restriction_start, "pesticide_restriction_start")
            restriction_end = _local_date(pesticide_restriction_end, "pesticide_restriction_end")

            if gid not in self.config.growers:
                raise _Refusal(
                    "UNKNOWN_GROWER",
                    f"Grower {gid!r} is not a cooperative member; list_growers returns the available grower_ids.",
                    "grower_id",
                )
            block = self.config.blocks.get(bid)
            if block is None:
                raise _Refusal(
                    "UNKNOWN_BLOCK",
                    f"Block {bid!r} is not a cooperative block; list_blocks returns the available block_ids.",
                    "block_id",
                )
            if block.grower_id != gid:
                raise _Refusal(
                    "BLOCK_GROWER_MISMATCH",
                    f"Block {bid} belongs to grower {block.grower_id!r}, not {gid!r}; cite a block of the same "
                    f"grower.",
                    "block_id",
                )
            _ordered_window(placement_start, placement_end, "placement_window")
            _ordered_window(restriction_start, restriction_end, "pesticide_restriction")

            hives_required = _ceil_hives(acres_value, density_value)
            seq = self._next_order_seq()
            record = PollinationOrder(
                order_id=f"ORD-2026-{seq:03d}",
                version=1,
                supersedes_version=None,
                grower_id=gid,
                block_id=bid,
                acres=float(acres_value),
                hives_required=hives_required,
                hive_density_per_acre=float(density_value),
                placement_window_start=placement_window_start,
                placement_window_end=placement_window_end,
                pesticide_restriction_start=pesticide_restriction_start,
                pesticide_restriction_end=pesticide_restriction_end,
                order_status="ISSUED",
                issued_at=None,
                local_state="DRAFT",
                handoff_status="UNSENT",
            )
        except _Refusal as exc:
            return exc.envelope()

        self.config.order_seq = seq
        self.config.orders.setdefault(record.order_id, []).append(record)
        return self._order_draft_view(record)

    @tool
    def revise_pollination_order(
        self,
        order_id: str,
        acres: Optional[float] = None,
        hive_density_per_acre: Optional[float] = None,
        placement_window_start: Optional[str] = None,
        placement_window_end: Optional[str] = None,
        pesticide_restriction_start: Optional[str] = None,
        pesticide_restriction_end: Optional[str] = None,
    ) -> dict:
        """Correct order terms while keeping order_id, updating a draft or staging the next version.

        A current draft is updated in place; an exported ISSUED version stages the next unsent DRAFT with
        supersedes_version set to the prior version. Omitted terms are copied. grower_id and block_id are
        immutable: a wrong grower or block needs cancel_pollination_order plus a new order_id.

        Args:
            order_id: Order business key from create_order_draft or list_pollination_orders.
            acres: Optional replacement positive acreage decimal.
            hive_density_per_acre: Optional replacement positive hives per acre decimal.
            placement_window_start: Optional replacement placement window start date YYYY-MM-DD.
            placement_window_end: Optional replacement placement window end date YYYY-MM-DD.
            pesticide_restriction_start: Optional replacement restriction start date YYYY-MM-DD.
            pesticide_restriction_end: Optional replacement restriction end date YYYY-MM-DD.

        Returns:
            dict: The updated or newly staged full draft record with recomputed hives_required,
            local_state DRAFT and handoff_status UNSENT. Refusals write nothing.
        """
        try:
            oid = _string(order_id, "order_id")
            versions = self.config.orders.get(oid)
            if not versions:
                raise _Refusal(
                    "UNKNOWN_ORDER",
                    f"Order {oid!r} is not held by this cooperative; list_pollination_orders shows known orders.",
                    "order_id",
                )
            current = max(versions, key=lambda item: item.version)

            supplied = (
                acres,
                hive_density_per_acre,
                placement_window_start,
                placement_window_end,
                pesticide_restriction_start,
                pesticide_restriction_end,
            )
            if all(value is None for value in supplied):
                raise _Refusal(
                    "INVALID_ARGUMENT",
                    "Supply at least one of acres, hive_density_per_acre, placement_window_start, "
                    "placement_window_end, pesticide_restriction_start or pesticide_restriction_end.",
                    None,
                )
            if current.order_status == "CANCELLED":
                raise _Refusal(
                    "ORDER_CANCELLED",
                    f"Order {oid} v{current.version} is {current.order_status} ({current.local_state}); a "
                    f"cancelled order cannot be revised — draft a new order_id.",
                    "order_id",
                )

            acres_value = (
                _positive(_decimal(acres, "acres"), "acres") if acres is not None else Decimal(str(current.acres))
            )
            density_value = (
                _positive(_decimal(hive_density_per_acre, "hive_density_per_acre"), "hive_density_per_acre")
                if hive_density_per_acre is not None
                else Decimal(str(current.hive_density_per_acre))
            )
            new_placement_start = (
                placement_window_start if placement_window_start is not None else current.placement_window_start
            )
            new_placement_end = (
                placement_window_end if placement_window_end is not None else current.placement_window_end
            )
            new_restriction_start = (
                pesticide_restriction_start
                if pesticide_restriction_start is not None
                else current.pesticide_restriction_start
            )
            new_restriction_end = (
                pesticide_restriction_end
                if pesticide_restriction_end is not None
                else current.pesticide_restriction_end
            )
            _ordered_window(
                _local_date(new_placement_start, "placement_window_start"),
                _local_date(new_placement_end, "placement_window_end"),
                "placement_window",
            )
            _ordered_window(
                _local_date(new_restriction_start, "pesticide_restriction_start"),
                _local_date(new_restriction_end, "pesticide_restriction_end"),
                "pesticide_restriction",
            )
            hives_required = _ceil_hives(acres_value, density_value)

            if current.local_state == "DRAFT":
                version = current.version
                supersedes = current.supersedes_version
            else:
                version = current.version + 1
                supersedes = current.version

            record = PollinationOrder(
                order_id=oid,
                version=version,
                supersedes_version=supersedes,
                grower_id=current.grower_id,
                block_id=current.block_id,
                acres=float(acres_value),
                hives_required=hives_required,
                hive_density_per_acre=float(density_value),
                placement_window_start=new_placement_start,
                placement_window_end=new_placement_end,
                pesticide_restriction_start=new_restriction_start,
                pesticide_restriction_end=new_restriction_end,
                order_status="ISSUED",
                issued_at=None,
                local_state="DRAFT",
                handoff_status="UNSENT",
            )
        except _Refusal as exc:
            return exc.envelope()

        if current.local_state == "DRAFT":
            versions[versions.index(current)] = record
        else:
            versions.append(record)
            versions.sort(key=lambda item: item.version)
        return self._order_draft_view(record)

    @tool
    def cancel_pollination_order(self, order_id: str) -> dict:
        """Stage a CANCELLED next version of a current issued order for export.

        The cancellation is an unsent draft until export_pollination_order sends it. Cancelling makes
        existing placements and FINAL acceptances stale; a later order needs a new order_id.

        Args:
            order_id: Current issued order business key from list_pollination_orders.

        Returns:
            dict: The staged CANCELLED draft record (order_status CANCELLED, supersedes_version set,
            issued_at null, local_state DRAFT, handoff_status UNSENT). Refusals write nothing.
        """
        try:
            oid = _string(order_id, "order_id")
            versions = self.config.orders.get(oid)
            if not versions:
                raise _Refusal(
                    "UNKNOWN_ORDER",
                    f"Order {oid!r} is not held by this cooperative; list_pollination_orders shows known orders.",
                    "order_id",
                )
            current = max(versions, key=lambda item: item.version)
            if current.local_state == "DRAFT":
                raise _Refusal(
                    "PENDING_DRAFT",
                    f"Order {oid} v{current.version} is already an unsent draft; export or discard it before "
                    f"staging a cancellation.",
                    "order_id",
                )
            if current.order_status == "CANCELLED":
                raise _Refusal(
                    "ORDER_CANCELLED",
                    f"Order {oid} v{current.version} is already {current.order_status}; no further cancellation "
                    f"version is needed.",
                    "order_id",
                )
            record = PollinationOrder(
                order_id=oid,
                version=current.version + 1,
                supersedes_version=current.version,
                grower_id=current.grower_id,
                block_id=current.block_id,
                acres=current.acres,
                hives_required=current.hives_required,
                hive_density_per_acre=current.hive_density_per_acre,
                placement_window_start=current.placement_window_start,
                placement_window_end=current.placement_window_end,
                pesticide_restriction_start=current.pesticide_restriction_start,
                pesticide_restriction_end=current.pesticide_restriction_end,
                order_status="CANCELLED",
                issued_at=None,
                local_state="DRAFT",
                handoff_status="UNSENT",
            )
        except _Refusal as exc:
            return exc.envelope()

        versions.append(record)
        versions.sort(key=lambda item: item.version)
        return self._order_draft_view(record)

    @tool
    def discard_order_draft(self, order_id: str) -> dict:
        """Delete the current unsent order draft without sending any wire.

        Args:
            order_id: Order business key whose highest version is an unsent draft.

        Returns:
            dict: {"order_id", "discarded_version", "resulting_current_version"} where the resulting version is
            null when the discard removed the whole order. No peer is notified.
        """
        try:
            oid = _string(order_id, "order_id")
            versions = self.config.orders.get(oid)
            if not versions:
                raise _Refusal(
                    "UNKNOWN_ORDER",
                    f"Order {oid!r} is not held by this cooperative; list_pollination_orders shows known orders.",
                    "order_id",
                )
            current = max(versions, key=lambda item: item.version)
            if current.local_state != "DRAFT":
                raise _Refusal(
                    "NO_PENDING_DRAFT",
                    f"Order {oid} v{current.version} is already {current.local_state}; only an unsent draft can be "
                    f"discarded.",
                    "order_id",
                )
            discarded_version = current.version
        except _Refusal as exc:
            return exc.envelope()

        versions.remove(current)
        if not versions:
            del self.config.orders[oid]
            resulting: Optional[int] = None
        else:
            resulting = max(versions, key=lambda item: item.version).version
        return {
            "order_id": oid,
            "discarded_version": discarded_version,
            "resulting_current_version": resulting,
        }

    @tool
    def export_pollination_order(self, order_id: str) -> dict:
        """Publish the current pending order version to Golden Valley Apiaries.

        This is the only tool that writes an order wire, including revisions and cancellations. It records the
        export instant and does not assume the recipient processed the order.

        Args:
            order_id: Order business key whose highest version is an unsent draft.

        Returns:
            dict: The 14-key order wire (order_id, version, supersedes_version, grower_id, block_id, acres,
            hives_required, hive_density_per_acre, the four window dates, order_status, issued_at).
        """
        try:
            oid = _string(order_id, "order_id")
            versions = self.config.orders.get(oid)
            if not versions:
                raise _Refusal(
                    "UNKNOWN_ORDER",
                    f"Order {oid!r} is not held by this cooperative; list_pollination_orders shows known orders.",
                    "order_id",
                )
            current = max(versions, key=lambda item: item.version)
            if current.local_state != "DRAFT":
                raise _Refusal(
                    "NO_PENDING_DRAFT",
                    f"Order {oid} v{current.version} is already {current.local_state} "
                    f"({current.handoff_status}); revise or cancel it to stage a new version to send.",
                    "order_id",
                )
        except _Refusal as exc:
            return exc.envelope()

        current.issued_at = self._now_text()
        current.local_state = "EXPORTED"
        current.handoff_status = "SENT"
        return self._order_wire(current)

    @tool
    def list_pollination_orders(self, order_id: Optional[str] = None, current_only: bool = False) -> dict:
        """Read cooperative order versions with drafts, currentness and handoff state.

        Args:
            order_id: Optional exact order business key filter; omit to list every order.
            current_only: When true, returns only the highest version of each order_id; defaults to false.

        Returns:
            dict: {"orders": [record, ...] sorted by order_id then version, "total": int}. Each record carries
            every order wire key plus local_state, handoff_status and current.
        """
        try:
            filter_id = None if order_id is None else _string(order_id, "order_id")
            only_current = _boolean(current_only, "current_only")
        except _Refusal as exc:
            return exc.envelope()

        rows = []
        for oid in sorted(self.config.orders):
            if filter_id is not None and oid != filter_id:
                continue
            versions = sorted(self.config.orders[oid], key=lambda item: item.version)
            highest = max(item.version for item in versions)
            for record in versions:
                is_current = record.version == highest
                if only_current and not is_current:
                    continue
                rows.append(self._order_list_view(record, is_current))
        return {"orders": rows, "total": len(rows)}

    # ------------------------------------------------------------------ #
    # Inbound peer evidence
    # ------------------------------------------------------------------ #

    @tool
    def import_placement_confirmation(
        self,
        placement_id: str,
        version: int,
        supersedes_version: Optional[int],
        order_id: str,
        order_version: int,
        grower_id: str,
        block_id: str,
        apiary_registration_id: str,
        apiary_lot_id: str,
        hives_placed: int,
        placed_at: str,
        placement_status: str,
    ) -> dict:
        """Receive Golden Valley Apiaries' flat placement-confirmation wire and store it verbatim.

        Receipt is evidence of a placement event, not hive custody; it never creates or edits the beekeeper's
        record. A placement citing an absent or superseded order version is still stored; acceptance
        evaluates currency later. An exact duplicate returns DUPLICATE_IMPORT and a same-version value change
        returns VERSION_COLLISION, both without writing.

        Args:
            placement_id: Beekeeper placement business key, e.g. PLC-2026-0031.
            version: Positive placement wire version starting at 1.
            supersedes_version: Null exactly for version 1, otherwise version minus 1.
            order_id: Cited order business key preserved verbatim.
            order_version: Exact consumed order version, positive integer.
            grower_id: Cited grower business key, e.g. GROWER-SC-014.
            block_id: Cited block business key, e.g. BLOCK-SC-221.
            apiary_registration_id: County apiary registration business key, e.g. API-SC-2026-0148.
            apiary_lot_id: Beekeeper apiary lot business key, e.g. LOT-GV-07.
            hives_placed: Integer hives placed, zero or more.
            placed_at: Placement event timestamp, ISO 8601 UTC such as 2026-02-20T17:45:00Z.
            placement_status: ACTIVE or WITHDRAWN.

        Returns:
            dict: The stored record (all wire keys, received_at, current). Higher versions become current while
            lower versions remain as history.
        """
        try:
            pid = _string(placement_id, "placement_id")
            wire_version = _integer(version, "version")
            if wire_version < 1:
                raise _Refusal("INVALID_VERSION", f"version must be a positive integer; got {wire_version}.", "version")
            if wire_version == 1:
                if supersedes_version is not None:
                    raise _Refusal(
                        "INVALID_VERSION_CHAIN",
                        f"supersedes_version must be null for placement version 1; got {supersedes_version!r}.",
                        "supersedes_version",
                    )
                supersedes = None
            else:
                supersedes = _integer(supersedes_version, "supersedes_version")
                if supersedes != wire_version - 1:
                    raise _Refusal(
                        "INVALID_VERSION_CHAIN",
                        f"supersedes_version must equal {wire_version - 1} for placement version "
                        f"{wire_version}; got {supersedes!r}.",
                        "supersedes_version",
                    )
            oid = _string(order_id, "order_id")
            order_ver = _integer(order_version, "order_version")
            if order_ver < 1:
                raise _Refusal(
                    "INVALID_ARGUMENT", f"order_version must be a positive integer; got {order_ver}.", "order_version"
                )
            gid = _string(grower_id, "grower_id")
            bid = _string(block_id, "block_id")
            registration = _string(apiary_registration_id, "apiary_registration_id")
            lot = _string(apiary_lot_id, "apiary_lot_id")
            hives = _integer(hives_placed, "hives_placed")
            if hives < 0:
                raise _Refusal(
                    "INVALID_ARGUMENT", f"hives_placed must be zero or more; got {hives}.", "hives_placed"
                )
            _timestamp(placed_at, "placed_at")
            if placement_status not in PLACEMENT_STATUSES:
                raise _Refusal(
                    "INVALID_ARGUMENT",
                    f"placement_status must be ACTIVE or WITHDRAWN; got {placement_status!r}.",
                    "placement_status",
                )

            incoming = {
                "placement_id": pid,
                "version": wire_version,
                "supersedes_version": supersedes,
                "order_id": oid,
                "order_version": order_ver,
                "grower_id": gid,
                "block_id": bid,
                "apiary_registration_id": registration,
                "apiary_lot_id": lot,
                "hives_placed": hives,
                "placed_at": placed_at,
                "placement_status": placement_status,
            }
            for existing in self.config.placements.get(pid, []):
                if existing.version != wire_version:
                    continue
                stored = existing.model_dump()
                if all(stored[key] == incoming[key] for key in PLACEMENT_WIRE_KEYS):
                    raise _Refusal(
                        "DUPLICATE_IMPORT",
                        f"Placement {pid} version {wire_version} was already received with identical values; "
                        f"nothing was written.",
                        "version",
                    )
                raise _Refusal(
                    "VERSION_COLLISION",
                    f"Placement {pid} version {wire_version} was already received with different values; "
                    f"a changed payload must arrive as a new version.",
                    "version",
                )
            record = PlacementConfirmation(
                placement_id=pid,
                version=wire_version,
                supersedes_version=supersedes,
                order_id=oid,
                order_version=order_ver,
                grower_id=gid,
                block_id=bid,
                apiary_registration_id=registration,
                apiary_lot_id=lot,
                hives_placed=hives,
                placed_at=placed_at,
                placement_status=placement_status,
                received_at=self._now_text(),
            )
        except _Refusal as exc:
            return exc.envelope()

        versions = self.config.placements.setdefault(pid, [])
        versions.append(record)
        versions.sort(key=lambda item: item.version)
        current = max(item.version for item in versions)
        return self._placement_list_view(record, record.version == current)

    @tool
    def list_placement_confirmations(
        self,
        placement_id: Optional[str] = None,
        version: Optional[int] = None,
        current_only: bool = False,
    ) -> dict:
        """Read received placement-confirmation versions with every wire field retained.

        Args:
            placement_id: Optional exact placement business key filter; omit to list all placements.
            version: Optional positive version filter; a value below 1 is refused.
            current_only: When true, returns only the highest received version of each placement_id.

        Returns:
            dict: {"placements": [record, ...] sorted by placement_id then version, "total": int}. Each record
            carries every placement wire key plus received_at and current.
        """
        try:
            filter_id = None if placement_id is None else _string(placement_id, "placement_id")
            filter_version = None if version is None else _integer(version, "version")
            if filter_version is not None and filter_version < 1:
                raise _Refusal("INVALID_VERSION", f"version must be a positive integer; got {filter_version}.", "version")
            only_current = _boolean(current_only, "current_only")
        except _Refusal as exc:
            return exc.envelope()

        rows = []
        for pid in sorted(self.config.placements):
            if filter_id is not None and pid != filter_id:
                continue
            versions = sorted(self.config.placements[pid], key=lambda item: item.version)
            highest = max(item.version for item in versions)
            for record in versions:
                if filter_version is not None and record.version != filter_version:
                    continue
                is_current = record.version == highest
                if only_current and not is_current:
                    continue
                rows.append(self._placement_list_view(record, is_current))
        return {"placements": rows, "total": len(rows)}

    @tool
    def import_inspection_certificate(
        self,
        certificate_id: str,
        version: int,
        supersedes_version: Optional[int],
        placement_id: str,
        placement_version: int,
        order_id: str,
        order_version: int,
        apiary_registration_id: str,
        apiary_lot_id: str,
        inspection_date: str,
        colony_strength_avg: float,
        pest_findings: List[str],
        certificate_status: str,
        valid_until: str,
        next_action: str,
        lab_report_id: Optional[str],
        issued_at: str,
    ) -> dict:
        """Receive the county apiary office's flat inspection-certificate wire and store it verbatim.

        lab_report_id is a pointer only: no laboratory report record is created and no laboratory value is
        recomputed. A certificate may cite a placement not yet received and stays stored but ineligible. An
        exact duplicate returns DUPLICATE_IMPORT and a same-version value change returns VERSION_COLLISION,
        both without writing.

        Args:
            certificate_id: County certificate business key, e.g. CERT-2026-0074.
            version: Positive certificate wire version starting at 1.
            supersedes_version: Null exactly for version 1, otherwise version minus 1.
            placement_id: Cited placement business key.
            placement_version: Exact consumed placement version, positive integer.
            order_id: Cited order business key.
            order_version: Exact consumed order version, positive integer.
            apiary_registration_id: County apiary registration business key, e.g. API-SC-2026-0148.
            apiary_lot_id: Beekeeper apiary lot business key, e.g. LOT-GV-07.
            inspection_date: Inspection local calendar date YYYY-MM-DD in America/Los_Angeles.
            colony_strength_avg: Decimal frames of adult bees; required on an issued certificate.
            pest_findings: List of codes from VARROA_ABOVE_THRESHOLD, NOSEMA_ABOVE_THRESHOLD,
                PESTICIDE_RESIDUE_DETECTED, AMERICAN_FOULBROOD_SUSPECTED; an empty list means no finding.
            certificate_status: PASS, CONDITIONAL, FAIL or VOIDED.
            valid_until: Inclusive validity end local calendar date YYYY-MM-DD.
            next_action: NONE, TREAT_AND_REINSPECT, REPLACE_HIVES or REMOVE_HIVES.
            lab_report_id: Cited laboratory report business key, or null when none is cited.
            issued_at: Certificate issue timestamp, ISO 8601 UTC.

        Returns:
            dict: The stored record (all wire keys, received_at, current). Higher versions become current while
            lower versions remain as history.
        """
        try:
            cid = _string(certificate_id, "certificate_id")
            wire_version = _integer(version, "version")
            if wire_version < 1:
                raise _Refusal("INVALID_VERSION", f"version must be a positive integer; got {wire_version}.", "version")
            if wire_version == 1:
                if supersedes_version is not None:
                    raise _Refusal(
                        "INVALID_VERSION_CHAIN",
                        f"supersedes_version must be null for certificate version 1; got {supersedes_version!r}.",
                        "supersedes_version",
                    )
                supersedes = None
            else:
                supersedes = _integer(supersedes_version, "supersedes_version")
                if supersedes != wire_version - 1:
                    raise _Refusal(
                        "INVALID_VERSION_CHAIN",
                        f"supersedes_version must equal {wire_version - 1} for certificate version "
                        f"{wire_version}; got {supersedes!r}.",
                        "supersedes_version",
                    )
            pid = _string(placement_id, "placement_id")
            placement_ver = _integer(placement_version, "placement_version")
            if placement_ver < 1:
                raise _Refusal(
                    "INVALID_ARGUMENT",
                    f"placement_version must be a positive integer; got {placement_ver}.",
                    "placement_version",
                )
            oid = _string(order_id, "order_id")
            order_ver = _integer(order_version, "order_version")
            if order_ver < 1:
                raise _Refusal(
                    "INVALID_ARGUMENT", f"order_version must be a positive integer; got {order_ver}.", "order_version"
                )
            registration = _string(apiary_registration_id, "apiary_registration_id")
            lot = _string(apiary_lot_id, "apiary_lot_id")
            _local_date(inspection_date, "inspection_date")
            strength = _decimal(colony_strength_avg, "colony_strength_avg")
            _local_date(valid_until, "valid_until")
            _timestamp(issued_at, "issued_at")
            if not isinstance(pest_findings, list):
                raise _Refusal(
                    "INVALID_ARGUMENT",
                    f"pest_findings must be a list of finding codes; got {type(pest_findings).__name__}.",
                    "pest_findings",
                )
            for code in pest_findings:
                if not isinstance(code, str) or code not in PEST_FINDING_CODES:
                    raise _Refusal(
                        "INVALID_ARGUMENT",
                        f"pest_findings may contain only {list(PEST_FINDING_CODES)}; got {code!r}.",
                        "pest_findings",
                    )
            if certificate_status not in CERTIFICATE_STATUSES:
                raise _Refusal(
                    "INVALID_ARGUMENT",
                    f"certificate_status must be one of {list(CERTIFICATE_STATUSES)}; got {certificate_status!r}.",
                    "certificate_status",
                )
            if next_action not in NEXT_ACTIONS:
                raise _Refusal(
                    "INVALID_ARGUMENT",
                    f"next_action must be one of {list(NEXT_ACTIONS)}; got {next_action!r}.",
                    "next_action",
                )
            if lab_report_id is not None:
                _string(lab_report_id, "lab_report_id")

            incoming = {
                "certificate_id": cid,
                "version": wire_version,
                "supersedes_version": supersedes,
                "placement_id": pid,
                "placement_version": placement_ver,
                "order_id": oid,
                "order_version": order_ver,
                "apiary_registration_id": registration,
                "apiary_lot_id": lot,
                "inspection_date": inspection_date,
                "colony_strength_avg": float(strength),
                "pest_findings": list(pest_findings),
                "certificate_status": certificate_status,
                "valid_until": valid_until,
                "next_action": next_action,
                "lab_report_id": lab_report_id,
                "issued_at": issued_at,
            }
            for existing in self.config.certificates.get(cid, []):
                if existing.version != wire_version:
                    continue
                stored = existing.model_dump()
                if all(stored[key] == incoming[key] for key in CERTIFICATE_WIRE_KEYS):
                    raise _Refusal(
                        "DUPLICATE_IMPORT",
                        f"Certificate {cid} version {wire_version} was already received with identical values; "
                        f"nothing was written.",
                        "version",
                    )
                raise _Refusal(
                    "VERSION_COLLISION",
                    f"Certificate {cid} version {wire_version} was already received with different values; "
                    f"a changed payload must arrive as a new version.",
                    "version",
                )
            record = InspectionCertificate(
                certificate_id=cid,
                version=wire_version,
                supersedes_version=supersedes,
                placement_id=pid,
                placement_version=placement_ver,
                order_id=oid,
                order_version=order_ver,
                apiary_registration_id=registration,
                apiary_lot_id=lot,
                inspection_date=inspection_date,
                colony_strength_avg=float(strength),
                pest_findings=list(pest_findings),
                certificate_status=certificate_status,
                valid_until=valid_until,
                next_action=next_action,
                lab_report_id=lab_report_id,
                issued_at=issued_at,
                received_at=self._now_text(),
            )
        except _Refusal as exc:
            return exc.envelope()

        versions = self.config.certificates.setdefault(cid, [])
        versions.append(record)
        versions.sort(key=lambda item: item.version)
        current = max(item.version for item in versions)
        return self._certificate_list_view(record, record.version == current)

    @tool
    def list_inspection_certificates(
        self,
        certificate_id: Optional[str] = None,
        version: Optional[int] = None,
        current_only: bool = False,
    ) -> dict:
        """Read received inspection-certificate versions with every wire field retained.

        Args:
            certificate_id: Optional exact certificate business key filter; omit to list all certificates.
            version: Optional positive version filter; a value below 1 is refused.
            current_only: When true, returns only the highest received version of each certificate_id.

        Returns:
            dict: {"certificates": [record, ...] sorted by certificate_id then version, "total": int}. Each
            record carries every certificate wire key plus received_at and current.
        """
        try:
            filter_id = None if certificate_id is None else _string(certificate_id, "certificate_id")
            filter_version = None if version is None else _integer(version, "version")
            if filter_version is not None and filter_version < 1:
                raise _Refusal("INVALID_VERSION", f"version must be a positive integer; got {filter_version}.", "version")
            only_current = _boolean(current_only, "current_only")
        except _Refusal as exc:
            return exc.envelope()

        rows = []
        for cid in sorted(self.config.certificates):
            if filter_id is not None and cid != filter_id:
                continue
            versions = sorted(self.config.certificates[cid], key=lambda item: item.version)
            highest = max(item.version for item in versions)
            for record in versions:
                if filter_version is not None and record.version != filter_version:
                    continue
                is_current = record.version == highest
                if only_current and not is_current:
                    continue
                rows.append(self._certificate_list_view(record, is_current))
        return {"certificates": rows, "total": len(rows)}

    # ------------------------------------------------------------------ #
    # Service acceptances
    # ------------------------------------------------------------------ #

    @tool
    def draft_service_acceptance(self, order_id: str, reinspection_required_by: Optional[str] = None) -> dict:
        """Draft a new service acceptance from the current order, placement and operative certificate.

        The order must be the current exported ISSUED version and exactly one current ACTIVE placement must
        cite that order version with the order's grower and block. The operative certificate is the current
        version of the most recently issued certificate citing that placement version; it must not be VOIDED,
        must already be issued, and must still be valid on the decision date. Short hives or a placed_at
        outside the order placement window derive REJECTED with PLACEMENT_INCOMPLETE; PASS derives ACCEPTED,
        CONDITIONAL derives ACCEPTED_WITH_CONDITIONS and FAIL derives REJECTED with the first permitted reason.
        The draft is unsent until export_service_acceptance.

        Args:
            order_id: Current issued order business key from list_pollination_orders.
            reinspection_required_by: Required only for ACCEPTED_WITH_CONDITIONS; local date YYYY-MM-DD on or
                after the decision date and on or before the certificate valid_until. Omit otherwise.

        Returns:
            dict: The full acceptance draft (wire keys, local_state DRAFT, handoff_status UNSENT). Refusals
            return {"success": false, "error": {code, message, field}} and write nothing.
        """
        try:
            oid = _string(order_id, "order_id")
            order, placement, certificate = self._resolve_evidence(oid)
            for aid in sorted(self.config.acceptances):
                versions = self.config.acceptances[aid]
                current = max(versions, key=lambda item: item.version)
                if current.order_id != oid or current.placement_id != placement.placement_id:
                    continue
                if current.local_state == "DRAFT":
                    raise _Refusal(
                        "PENDING_ACCEPTANCE_DRAFT",
                        f"Acceptance {aid} v{current.version} is still an unsent draft for this order and "
                        f"placement; export or discard it first.",
                        "acceptance_id",
                    )
                if current.acceptance_status == "FINAL":
                    raise _Refusal(
                        "ACCEPTANCE_EXISTS",
                        f"Acceptance {aid} v{current.version} is already exported FINAL for this order and "
                        f"placement; use revise_service_acceptance to re-derive it.",
                        "acceptance_id",
                    )
            decision, reason, reinspection = self._derive_decision(
                order, placement, certificate, reinspection_required_by
            )
            seq = self._next_acceptance_seq()
            record = ServiceAcceptance(
                acceptance_id=f"ACC-2026-{seq:03d}",
                version=1,
                supersedes_version=None,
                order_id=order.order_id,
                order_version=order.version,
                placement_id=placement.placement_id,
                placement_version=placement.version,
                certificate_id=certificate.certificate_id,
                certificate_version=certificate.version,
                decision=decision,
                reason_code=reason,
                reinspection_required_by=reinspection,
                acceptance_status="FINAL",
                decided_at=self._now_text(),
                local_state="DRAFT",
                handoff_status="UNSENT",
            )
        except _Refusal as exc:
            return exc.envelope()

        self.config.acceptance_seq = seq
        self.config.acceptances.setdefault(record.acceptance_id, []).append(record)
        return self._acceptance_draft_view(record)

    @tool
    def revise_service_acceptance(self, acceptance_id: str, reinspection_required_by: Optional[str] = None) -> dict:
        """Re-derive an acceptance for the same order and placement, keeping acceptance_id.

        An unsent draft is updated in place; an exported FINAL version stages the next unsent DRAFT with
        supersedes_version set to it. The cited order must still be the current exported ISSUED version and the
        single current ACTIVE placement must still be this acceptance's placement; the current certificate
        version and derived decision are recomputed. A wrong order or placement requires
        void_service_acceptance plus a new acceptance_id.

        Args:
            acceptance_id: Acceptance business key from draft_service_acceptance or list_service_acceptances.
            reinspection_required_by: Required only when the new decision is ACCEPTED_WITH_CONDITIONS; local
                date YYYY-MM-DD between the decision date and the certificate valid_until. Omit otherwise.

        Returns:
            dict: The updated or newly staged acceptance draft (wire keys, local_state DRAFT, handoff_status
            UNSENT). Refusals write nothing.
        """
        try:
            aid = _string(acceptance_id, "acceptance_id")
            versions = self.config.acceptances.get(aid)
            if not versions:
                raise _Refusal(
                    "UNKNOWN_ACCEPTANCE",
                    f"Acceptance {aid!r} is not held by this cooperative; list_service_acceptances shows known "
                    f"acceptances.",
                    "acceptance_id",
                )
            current = max(versions, key=lambda item: item.version)
            if current.local_state == "DRAFT":
                if current.acceptance_status == "VOIDED":
                    raise _Refusal(
                        "ACCEPTANCE_VOIDED",
                        f"Acceptance {aid} v{current.version} is a VOIDED draft; discard it instead of revising it.",
                        "acceptance_id",
                    )
                existing_draft = True
            else:
                if current.acceptance_status == "VOIDED":
                    raise _Refusal(
                        "ACCEPTANCE_VOIDED",
                        f"Acceptance {aid} v{current.version} is exported VOIDED; a retired acceptance cannot be "
                        f"revised — draft a new acceptance_id.",
                        "acceptance_id",
                    )
                existing_draft = False

            order, placement, certificate = self._resolve_evidence(current.order_id)
            if placement.placement_id != current.placement_id:
                raise _Refusal(
                    "PLACEMENT_IDENTITY_CHANGED",
                    f"Acceptance {aid} cites placement {current.placement_id}, but order {order.order_id} "
                    f"v{order.version} is now supported by placement {placement.placement_id}; export a VOIDED "
                    f"version and draft a new acceptance_id.",
                    "placement_id",
                )
            decision, reason, reinspection = self._derive_decision(
                order, placement, certificate, reinspection_required_by
            )
            if existing_draft:
                version = current.version
                supersedes = current.supersedes_version
            else:
                version = current.version + 1
                supersedes = current.version
            record = ServiceAcceptance(
                acceptance_id=aid,
                version=version,
                supersedes_version=supersedes,
                order_id=current.order_id,
                order_version=order.version,
                placement_id=placement.placement_id,
                placement_version=placement.version,
                certificate_id=certificate.certificate_id,
                certificate_version=certificate.version,
                decision=decision,
                reason_code=reason,
                reinspection_required_by=reinspection,
                acceptance_status="FINAL",
                decided_at=self._now_text(),
                local_state="DRAFT",
                handoff_status="UNSENT",
            )
        except _Refusal as exc:
            return exc.envelope()

        if existing_draft:
            versions[versions.index(current)] = record
        else:
            versions.append(record)
            versions.sort(key=lambda item: item.version)
        return self._acceptance_draft_view(record)

    @tool
    def void_service_acceptance(self, acceptance_id: str) -> dict:
        """Stage a VOIDED next version of an exported FINAL acceptance, preserving its decision and reason.

        The cited evidence is not revalidated, so withdrawal stays possible after an order cancellation, a
        placement withdrawal, a certificate voiding or certificate expiry. The voiding version is unsent until
        export_service_acceptance sends it.

        Args:
            acceptance_id: Exported FINAL acceptance business key to retire.

        Returns:
            dict: The staged VOIDED draft (copied citations, decision, reason_code and reinspection date,
            acceptance_status VOIDED, local_state DRAFT, handoff_status UNSENT). Refusals write nothing.
        """
        try:
            aid = _string(acceptance_id, "acceptance_id")
            versions = self.config.acceptances.get(aid)
            if not versions:
                raise _Refusal(
                    "UNKNOWN_ACCEPTANCE",
                    f"Acceptance {aid!r} is not held by this cooperative; list_service_acceptances shows known "
                    f"acceptances.",
                    "acceptance_id",
                )
            current = max(versions, key=lambda item: item.version)
            if current.local_state == "DRAFT":
                raise _Refusal(
                    "NO_EXPORTED_ACCEPTANCE",
                    f"Acceptance {aid} v{current.version} is still an unsent draft; discard it instead of "
                    f"voiding it.",
                    "acceptance_id",
                )
            if current.acceptance_status != "FINAL":
                raise _Refusal(
                    "ACCEPTANCE_VOIDED",
                    f"Acceptance {aid} v{current.version} is already {current.acceptance_status}; no further "
                    f"void version is needed.",
                    "acceptance_id",
                )
            record = ServiceAcceptance(
                acceptance_id=aid,
                version=current.version + 1,
                supersedes_version=current.version,
                order_id=current.order_id,
                order_version=current.order_version,
                placement_id=current.placement_id,
                placement_version=current.placement_version,
                certificate_id=current.certificate_id,
                certificate_version=current.certificate_version,
                decision=current.decision,
                reason_code=current.reason_code,
                reinspection_required_by=current.reinspection_required_by,
                acceptance_status="VOIDED",
                decided_at=self._now_text(),
                local_state="DRAFT",
                handoff_status="UNSENT",
            )
        except _Refusal as exc:
            return exc.envelope()

        versions.append(record)
        versions.sort(key=lambda item: item.version)
        return self._acceptance_draft_view(record)

    @tool
    def discard_service_acceptance_draft(self, acceptance_id: str) -> dict:
        """Delete the current unsent acceptance draft without sending any wire.

        Args:
            acceptance_id: Acceptance business key whose highest version is an unsent draft.

        Returns:
            dict: {"acceptance_id", "discarded_version", "resulting_current_version"} where the resulting
            version is null when the discard removed the whole acceptance. No peer is notified.
        """
        try:
            aid = _string(acceptance_id, "acceptance_id")
            versions = self.config.acceptances.get(aid)
            if not versions:
                raise _Refusal(
                    "UNKNOWN_ACCEPTANCE",
                    f"Acceptance {aid!r} is not held by this cooperative; list_service_acceptances shows known "
                    f"acceptances.",
                    "acceptance_id",
                )
            current = max(versions, key=lambda item: item.version)
            if current.local_state != "DRAFT":
                raise _Refusal(
                    "NO_PENDING_DRAFT",
                    f"Acceptance {aid} v{current.version} is already {current.local_state}; only an unsent draft "
                    f"can be discarded.",
                    "acceptance_id",
                )
            discarded_version = current.version
        except _Refusal as exc:
            return exc.envelope()

        versions.remove(current)
        if not versions:
            del self.config.acceptances[aid]
            resulting: Optional[int] = None
        else:
            resulting = max(versions, key=lambda item: item.version).version
        return {
            "acceptance_id": aid,
            "discarded_version": discarded_version,
            "resulting_current_version": resulting,
        }

    @tool
    def export_service_acceptance(self, acceptance_id: str) -> dict:
        """Publish the current pending acceptance version to Golden Valley Apiaries.

        A FINAL version revalidates its cited evidence first: the cited order version must still be the current
        exported ISSUED order, the cited placement must still be the current ACTIVE placement for that order
        version, and the cited certificate must still be the operative current certificate with a validity
        covering the decision date, otherwise STALE_EVIDENCE is returned. A VOIDED version exports without
        revalidating.

        Args:
            acceptance_id: Acceptance business key whose highest version is an unsent draft.

        Returns:
            dict: The 14-key acceptance wire (acceptance_id, version, supersedes_version, order and placement
            ids and versions, certificate id and version, decision, reason_code, reinspection_required_by,
            acceptance_status, decided_at).
        """
        try:
            aid = _string(acceptance_id, "acceptance_id")
            versions = self.config.acceptances.get(aid)
            if not versions:
                raise _Refusal(
                    "UNKNOWN_ACCEPTANCE",
                    f"Acceptance {aid!r} is not held by this cooperative; list_service_acceptances shows known "
                    f"acceptances.",
                    "acceptance_id",
                )
            current = max(versions, key=lambda item: item.version)
            if current.local_state != "DRAFT":
                raise _Refusal(
                    "NO_PENDING_DRAFT",
                    f"Acceptance {aid} v{current.version} is already {current.local_state} "
                    f"({current.handoff_status}); revise or void it to stage a new version to send.",
                    "acceptance_id",
                )
            if current.acceptance_status == "FINAL":
                order = self._current_order(current.order_id)
                if (
                    order is None
                    or order.version != current.order_version
                    or order.local_state != "EXPORTED"
                    or order.order_status != "ISSUED"
                ):
                    raise _Refusal(
                        "STALE_EVIDENCE",
                        f"Acceptance {aid} v{current.version} cites order {current.order_id} version "
                        f"{current.order_version}, which is no longer the current exported ISSUED order; revise "
                        f"or discard the draft.",
                        "order_version",
                    )
                placement = self._current_placement(current.placement_id)
                if (
                    placement is None
                    or placement.version != current.placement_version
                    or placement.placement_status != "ACTIVE"
                    or placement.order_id != current.order_id
                    or placement.order_version != current.order_version
                ):
                    raise _Refusal(
                        "STALE_EVIDENCE",
                        f"Acceptance {aid} v{current.version} cites placement {current.placement_id} version "
                        f"{current.placement_version}, which is no longer the current ACTIVE placement for order "
                        f"{current.order_id} version {current.order_version}; revise or discard the draft.",
                        "placement_version",
                    )
                certificate = self._operative_certificate(placement, current.order_version)
                if (
                    certificate is None
                    or certificate.certificate_id != current.certificate_id
                    or certificate.version != current.certificate_version
                    or certificate.certificate_status == "VOIDED"
                ):
                    raise _Refusal(
                        "STALE_EVIDENCE",
                        f"Acceptance {aid} v{current.version} cites certificate {current.certificate_id} version "
                        f"{current.certificate_version}, which is no longer the operative current certificate for "
                        f"placement {placement.placement_id} v{placement.version}; revise or discard the draft.",
                        "certificate_version",
                    )
                if self._local_date_of(_timestamp(current.decided_at, "decided_at")) > _local_date(
                    certificate.valid_until, "valid_until"
                ):
                    raise _Refusal(
                        "STALE_EVIDENCE",
                        f"Acceptance {aid} v{current.version} was decided on "
                        f"{self._local_date_of(_timestamp(current.decided_at, 'decided_at')).isoformat()}, after "
                        f"certificate {certificate.certificate_id} v{certificate.version} validity end "
                        f"{certificate.valid_until}; revise or discard the draft.",
                        "decided_at",
                    )
        except _Refusal as exc:
            return exc.envelope()

        current.local_state = "EXPORTED"
        current.handoff_status = "SENT"
        return self._acceptance_wire(current)

    @tool
    def list_service_acceptances(self, acceptance_id: Optional[str] = None, current_only: bool = False) -> dict:
        """Read cooperative service-acceptance versions with drafts, currentness and staleness.

        Args:
            acceptance_id: Optional exact acceptance business key filter; omit to list all acceptances.
            current_only: When true, returns only the highest version of each acceptance_id; defaults to false.

        Returns:
            dict: {"acceptances": [record, ...] sorted by acceptance_id then version, "total": int}. Each record
            carries every acceptance wire key plus local_state, handoff_status, current and stale; stale is true
            only for a current exported FINAL acceptance whose cited evidence is no longer current and operative.
        """
        try:
            filter_id = None if acceptance_id is None else _string(acceptance_id, "acceptance_id")
            only_current = _boolean(current_only, "current_only")
        except _Refusal as exc:
            return exc.envelope()

        rows = []
        for aid in sorted(self.config.acceptances):
            if filter_id is not None and aid != filter_id:
                continue
            versions = sorted(self.config.acceptances[aid], key=lambda item: item.version)
            highest = max(item.version for item in versions)
            for record in versions:
                is_current = record.version == highest
                if only_current and not is_current:
                    continue
                rows.append(self._acceptance_list_view(record, is_current, self._acceptance_is_stale(record)))
        return {"acceptances": rows, "total": len(rows)}


TOOL_CLASS = StanislausOrchardCoop
