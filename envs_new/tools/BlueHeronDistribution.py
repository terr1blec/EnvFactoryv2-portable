"""BlueHeronDistribution — regional seafood distributor quality console.

The distributor-side member of the ESVA-OYSTER-2026 chain: imports Cape Charles Dealer
shipment manifests verbatim, records dock cold-chain and tag evidence, keeps lot
traceability, and exports versioned ACCEPTED / HOLD / REJECTED / RELEASED market
dispositions back to the dealer. It never alters harvest tags or state decisions.
"""

from __future__ import annotations

import math
import re
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation
from typing import Dict, List, Optional, Tuple
from typing import Literal
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field, ValidationError, field_validator

from src.utils.decorator import tool

# --------------------------------------------------------------------------------------
# Static reference data
# --------------------------------------------------------------------------------------

LOCAL_TZ = ZoneInfo("America/New_York")
PROGRAM_ID = "ESVA-OYSTER-2026"
DOCK_ID = "CHERITON-DOCK-1"
FACILITY_NAME = "BlueHeron Distribution - Cheriton Receiving Dock"
KNOWN_DEALER_LICENSE_ID = "VA-DLR-0217"

AIR_MAX_F = 45.0
INTERNAL_RECEIPT_MAX_F = 50.0
INTERNAL_REJECT_F = 60.0
TAG_RETENTION_DAYS = 90
COLD_CHAIN_LOG_REQUIRED = True

QUANTITY_MAX = 1000000.0
TEMP_LOW = -1000.0
TEMP_HIGH = 1000.0

MANIFEST_STATUSES = ("SHIPPED", "RECEIVED", "ON_HOLD", "RETURNED")
RECEIPT_STATUSES = ("RECORDED", "VOID")
SEAL_STATUSES = ("INTACT", "BROKEN", "NOT_SEALED")
RECHECK_STATUSES = ("ACTIVE", "VOID")
DECISIONS = ("ACCEPTED", "HOLD", "REJECTED", "RELEASED")
DISPOSITION_STATUSES = ("ISSUED", "VOID")
DRAFT_STATES = ("DRAFT", "DISCARDED", "EXPORTED")

REASON_CODES: List[dict] = [
    {"code": "TEMP_ABOVE_45F", "allowed_decisions": ["HOLD"],
     "description": "Conveyance or storage air above 45.0 F."},
    {"code": "INTERNAL_TEMP_ABOVE_50F", "allowed_decisions": ["HOLD"],
     "description": "Shellstock internal temperature above 50.0 F but not above 60.0 F."},
    {"code": "INTERNAL_TEMP_ABOVE_60F", "allowed_decisions": ["REJECTED"],
     "description": "Shellstock internal temperature above 60.0 F."},
    {"code": "TAG_MISSING_OR_ILLEGIBLE", "allowed_decisions": ["HOLD", "REJECTED"],
     "description": "Required tag absent, unreadable or incomplete."},
    {"code": "TAG_MISMATCH", "allowed_decisions": ["HOLD", "REJECTED"],
     "description": "Observed tag number does not match the manifest."},
    {"code": "QUANTITY_DISCREPANCY", "allowed_decisions": ["HOLD"],
     "description": "Received bushels differ from manifest quantity."},
    {"code": "DEAD_OR_BROKEN_SHELLSTOCK", "allowed_decisions": ["HOLD", "REJECTED"],
     "description": "Dead shellstock or broken shells observed."},
    {"code": "COLD_CHAIN_LOG_MISSING", "allowed_decisions": ["HOLD"],
     "description": "Required shipping time and temperature documentation absent."},
    {"code": "CARRIER_SEAL_BROKEN", "allowed_decisions": ["HOLD"],
     "description": "Carrier seal broken or integrity not established."},
]
REASON_CODE_ALLOWED: Dict[str, List[str]] = {r["code"]: r["allowed_decisions"] for r in REASON_CODES}

ReasonCodeLiteral = Literal[
    "TEMP_ABOVE_45F",
    "INTERNAL_TEMP_ABOVE_50F",
    "INTERNAL_TEMP_ABOVE_60F",
    "TAG_MISSING_OR_ILLEGIBLE",
    "TAG_MISMATCH",
    "QUANTITY_DISCREPANCY",
    "DEAD_OR_BROKEN_SHELLSTOCK",
    "COLD_CHAIN_LOG_MISSING",
    "CARRIER_SEAL_BROKEN",
]

AUTHORING_POLICY = {
    "seed": [
        "/received_manifests",
        "/dock_receipts",
        "/cold_chain_rechecks",
        "/disposition_drafts",
        "/market_dispositions",
    ],
    "advance": [],
    "protected": ["/current_time"],
    "collections": {},
}

_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


# --------------------------------------------------------------------------------------
# Refusals and input coercion
# --------------------------------------------------------------------------------------

class _Refusal(Exception):
    def __init__(self, code: str, message: str, field: Optional[str] = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field

    def envelope(self) -> dict:
        body = {"code": self.code, "message": self.message}
        if self.field is not None:
            body["field"] = self.field
        return {"error": body}


def _err(code: str, message: str, field: Optional[str] = None) -> dict:
    return _Refusal(code, message, field).envelope()


def _validation_refusal(exc: ValidationError) -> dict:
    first = exc.errors()[0]
    loc = ".".join(str(part) for part in first.get("loc", ())) or "record"
    return _err("INVALID_RECORD", f"{loc}: {first.get('msg', 'invalid value')}", loc)


def _as_str(value, field: str) -> str:
    if not isinstance(value, str):
        raise _Refusal("INVALID_FIELD_TYPE",
                       f"{field} must be a string; got {type(value).__name__}.", field)
    return value


def _as_int(value, field: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise _Refusal("INVALID_FIELD_TYPE",
                       f"{field} must be an integer; got {type(value).__name__}.", field)
    return value


def _as_bool(value, field: str) -> bool:
    if not isinstance(value, bool):
        raise _Refusal("INVALID_FIELD_TYPE",
                       f"{field} must be a boolean; got {type(value).__name__}.", field)
    return value


def _as_number(value, field: str, low: Optional[float] = None,
               high: Optional[float] = None) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise _Refusal("INVALID_FIELD_TYPE",
                       f"{field} must be a number; got {type(value).__name__}.", field)
    try:
        number = float(value)
    except OverflowError:
        raise _Refusal("INVALID_FIELD_VALUE", f"{field} must be a finite number.", field)
    if not math.isfinite(number):
        raise _Refusal("INVALID_FIELD_VALUE", f"{field} must be a finite number.", field)
    if low is not None and number < low:
        raise _Refusal("INVALID_FIELD_VALUE", f"{field} must be at least {low}.", field)
    if high is not None and number > high:
        raise _Refusal("INVALID_FIELD_VALUE", f"{field} must be at most {high}.", field)
    return number


def _as_enum(value, allowed: Tuple[str, ...], field: str) -> str:
    text = _as_str(value, field)
    if text not in allowed:
        raise _Refusal("INVALID_FIELD_VALUE",
                       f"{field} must be one of {', '.join(allowed)}; got {text!r}.", field)
    return text


def _dec(value: float) -> Decimal:
    return Decimal(str(value))


def _require_one_decimal(value: float, field: str) -> float:
    try:
        number = _dec(value)
        if number != number.quantize(Decimal("0.1")):
            raise _Refusal("INVALID_FIELD_VALUE",
                           f"{field} must have at most one decimal place; got {value}.", field)
    except InvalidOperation:
        raise _Refusal("INVALID_FIELD_VALUE",
                       f"{field} must be a finite quantity with at most one decimal place.", field)
    return float(number)


def _parse_date(value, field: str) -> date:
    text = _as_str(value, field)
    if not _DATE_RE.match(text):
        raise _Refusal("INVALID_DATE",
                       f"{field} must be a calendar date in YYYY-MM-DD form; got {text!r}.", field)
    try:
        return date.fromisoformat(text)
    except ValueError:
        raise _Refusal("INVALID_DATE", f"{field} is not a real calendar date: {text!r}.", field)


def _parse_timestamp(value, field: str) -> datetime:
    text = _as_str(value, field).strip()
    candidate = text
    if candidate.endswith("Z") or candidate.endswith("z"):
        candidate = candidate[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(candidate)
    except ValueError:
        raise _Refusal("INVALID_TIMESTAMP",
                       f"{field} must be an ISO 8601 UTC timestamp such as 2026-04-24T10:15:00Z; "
                       f"got {text!r}.", field)
    if parsed.tzinfo is None:
        raise _Refusal("INVALID_TIMESTAMP",
                       f"{field} must carry a UTC offset (for example Z); got {text!r}.", field)
    return parsed.astimezone(timezone.utc)


def _fmt_utc(value: datetime) -> str:
    text = value.astimezone(timezone.utc).isoformat()
    if text.endswith("+00:00"):
        text = text[:-6] + "Z"
    return text


def _alloc_seq(current_seq: int, prefix: str, taken) -> Tuple[str, int]:
    number = int(current_seq) + 1
    while f"{prefix}-2026-{number:04d}" in taken:
        number += 1
    return f"{prefix}-2026-{number:04d}", number


def _latest(rows, id_attr: str, version_attr: str) -> Dict[str, object]:
    best: Dict[str, object] = {}
    for row in rows:
        key = getattr(row, id_attr)
        current = best.get(key)
        if current is None or getattr(row, version_attr) > getattr(current, version_attr):
            best[key] = row
    return best


# --------------------------------------------------------------------------------------
# Database schema
# --------------------------------------------------------------------------------------

class ReceivedDealerManifest(BaseModel):
    manifest_id: str = Field(description="Dealer manifest business ID preserved verbatim.")
    version: int = Field(ge=1, description="Positive manifest version; the highest version is current.")
    predecessor_version: Optional[int] = Field(
        default=None, ge=1,
        description="Null for version 1; otherwise the immediately preceding manifest version.")
    dealer_license_id: str = Field(description="Dealer shellfish license ID preserved verbatim.")
    harvest_lot_id: str = Field(description="Harvest-lot identifier preserved verbatim.")
    tag_number: str = Field(description="Harvest tag number preserved verbatim; never rewritten here.")
    quantity_bushels: float = Field(gt=0, description="Decimal bushels with one decimal place; greater than zero.")
    ship_date: str = Field(description="Calendar date YYYY-MM-DD evaluated in America/New_York.")
    carrier: str = Field(description="Carrier name preserved verbatim.")
    status: Literal["SHIPPED", "RECEIVED", "ON_HOLD", "RETURNED"] = Field(
        description="Dealer-owned uppercase manifest status.")
    imported_at: str = Field(default="2026-04-15T13:00:00+00:00",
                             description="Local audit UTC timestamp of the import.")

    @field_validator("quantity_bushels")
    @classmethod
    def _one_decimal(cls, value: float) -> float:
        try:
            number = _dec(value)
            if number != number.quantize(Decimal("0.1")):
                raise ValueError("quantity_bushels must have at most one decimal place")
        except InvalidOperation:
            raise ValueError("quantity_bushels must be a finite one-decimal quantity")
        return float(number)

    @field_validator("ship_date")
    @classmethod
    def _calendar_date(cls, value: str) -> str:
        if not _DATE_RE.match(value):
            raise ValueError("ship_date must be a calendar date in YYYY-MM-DD form")
        date.fromisoformat(value)
        return value


class DockReceipt(BaseModel):
    receipt_id: str = Field(description="Local receipt business ID, stable across receipt versions.")
    receipt_version: int = Field(ge=1, description="Positive receipt version; the highest version is current.")
    predecessor_version: Optional[int] = Field(
        default=None, ge=1,
        description="Null for receipt version 1; otherwise the immediately preceding receipt version.")
    manifest_id: str = Field(description="Source manifest business ID; immutable across amendments.")
    manifest_version: int = Field(ge=1, description="Exact source manifest version; immutable across amendments.")
    received_at: str = Field(description="ISO 8601 UTC timestamp of physical dock receipt.")
    dock_id: str = Field(default=DOCK_ID, description="Local dock reference.")
    seal_status: Literal["INTACT", "BROKEN", "NOT_SEALED"] = Field(
        description="Uppercase carrier seal observation.")
    trailer_air_temp_f: float = Field(description="Conveyance air temperature in degrees Fahrenheit, unrounded.")
    shellstock_internal_temp_f: float = Field(
        description="Shellstock internal temperature in degrees Fahrenheit, unrounded.")
    cold_chain_log_present: bool = Field(description="Whether required shipping temperature documentation was present.")
    tag_present: bool = Field(description="Whether a harvest tag was physically present.")
    tag_number_observed: str = Field(description="Tag number observed at the dock, preserved verbatim.")
    tag_matches_manifest: bool = Field(
        description="Derived: tag present and observed tag exactly equals the manifest tag_number.")
    quantity_received_bushels: float = Field(
        ge=0, description="Decimal bushels received with one decimal place; nonnegative.")
    dead_shellstock_observed: bool = Field(description="Whether dead shellstock was observed at intake.")
    broken_shellstock_observed: bool = Field(description="Whether broken shellstock was observed at intake.")
    status: Literal["RECORDED", "VOID"] = Field(
        description="Uppercase receipt status; a VOID receipt cannot support a disposition.")
    recorded_at: str = Field(default="2026-04-15T13:00:00+00:00",
                             description="Local audit UTC timestamp when this receipt version was recorded.")

    @field_validator("quantity_received_bushels")
    @classmethod
    def _one_decimal(cls, value: float) -> float:
        try:
            number = _dec(value)
            if number != number.quantize(Decimal("0.1")):
                raise ValueError("quantity_received_bushels must have at most one decimal place")
        except InvalidOperation:
            raise ValueError("quantity_received_bushels must be a finite one-decimal quantity")
        return float(number)


class ColdChainRecheck(BaseModel):
    recheck_id: str = Field(description="Local recheck ID.")
    receipt_id: str = Field(description="Dock receipt business ID being re-examined.")
    receipt_version: int = Field(ge=1, description="Exact receipt version being re-examined.")
    checked_at: str = Field(description="ISO 8601 UTC timestamp of the physical re-examination.")
    air_temp_f: float = Field(description="Recheck air temperature in degrees Fahrenheit, unrounded.")
    internal_temp_f: float = Field(description="Recheck shellstock internal temperature in degrees Fahrenheit.")
    tag_ok: bool = Field(description="Whether the tag was present and matched during recheck.")
    seal_ok: bool = Field(description="Whether seal integrity was acceptable during recheck.")
    cold_chain_log_present: bool = Field(description="Whether the cold-chain log was present during recheck.")
    status: Literal["ACTIVE", "VOID"] = Field(
        description="Uppercase recheck status; only the latest ACTIVE recheck is current.")
    recorded_at: str = Field(default="2026-04-15T13:00:00+00:00",
                             description="Local audit UTC timestamp when the recheck was recorded.")


class MarketDispositionDraft(BaseModel):
    draft_id: str = Field(description="Local draft ID.")
    disposition_id: str = Field(description="Proposed stable disposition business ID for the export.")
    manifest_id: str = Field(description="Manifest business ID the draft cites.")
    manifest_version: int = Field(ge=1, description="Exact manifest version the draft cites.")
    decision: Literal["ACCEPTED", "HOLD", "REJECTED", "RELEASED"] = Field(
        description="Uppercase market decision.")
    reason_code: Optional[ReasonCodeLiteral] = Field(
        default=None, description="Local quality reason code; null for ACCEPTED and RELEASED.")
    effective_date: str = Field(description="Calendar date YYYY-MM-DD evaluated in America/New_York.")
    is_void: bool = Field(default=False,
                          description="True when the draft exports a terminal VOID version.")
    state: Literal["DRAFT", "DISCARDED", "EXPORTED"] = Field(
        description="Uppercase draft lifecycle state; only DRAFT is editable.")
    source_receipt_id: str = Field(description="Dock receipt business ID supplying the evidence.")
    source_receipt_version: int = Field(ge=1, description="Exact receipt version supplying the evidence.")
    created_at: str = Field(default="2026-04-15T13:00:00+00:00", description="Local audit creation timestamp.")
    updated_at: str = Field(default="2026-04-15T13:00:00+00:00", description="Local audit update timestamp.")

    @field_validator("effective_date")
    @classmethod
    def _calendar_date(cls, value: str) -> str:
        if not _DATE_RE.match(value):
            raise ValueError("effective_date must be a calendar date in YYYY-MM-DD form")
        date.fromisoformat(value)
        return value


class MarketDispositionVersion(BaseModel):
    disposition_id: str = Field(description="Stable disposition business ID; versioned.")
    manifest_id: str = Field(description="Manifest business ID cited by the disposition.")
    manifest_version: int = Field(ge=1, description="Exact manifest version cited by the disposition.")
    harvest_lot_id: str = Field(description="Harvest-lot identifier copied from the cited manifest version.")
    version: int = Field(ge=1, description="Positive disposition version; the highest version is current.")
    predecessor_version: Optional[int] = Field(
        default=None, ge=1,
        description="Null for version 1; otherwise the immediately preceding disposition version.")
    decision: Literal["ACCEPTED", "HOLD", "REJECTED", "RELEASED"] = Field(
        description="Uppercase market-quality decision.")
    reason_code: Optional[ReasonCodeLiteral] = Field(
        default=None, description="Nullable wire reason code; required for HOLD and REJECTED.")
    effective_date: str = Field(description="Calendar date YYYY-MM-DD evaluated in America/New_York.")
    status: Literal["ISSUED", "VOID"] = Field(description="Uppercase disposition status.")
    source_receipt_id: str = Field(description="Local audit link to the dock receipt used for the decision.")
    source_receipt_version: int = Field(ge=1, description="Exact receipt version used for the decision.")
    exported_at: str = Field(default="2026-04-15T13:00:00+00:00",
                             description="Local audit UTC timestamp of the export.")

    @field_validator("effective_date")
    @classmethod
    def _calendar_date(cls, value: str) -> str:
        if not _DATE_RE.match(value):
            raise ValueError("effective_date must be a calendar date in YYYY-MM-DD form")
        date.fromisoformat(value)
        return value


class BlueHeronDistributionState(BaseModel):
    current_time: str = Field(default="2026-04-15T13:00:00+00:00",
                              description="Environment clock as an ISO 8601 UTC timestamp.")
    program_id: str = Field(default=PROGRAM_ID, description="Shared 2026 program identifier.")
    facility_name: str = Field(default=FACILITY_NAME, description="Local receiving facility name.")
    dock_id: str = Field(default=DOCK_ID, description="Local receiving dock reference.")
    timezone: str = Field(default="America/New_York", description="Local time zone for calendar evaluation.")
    known_dealer_license_id: str = Field(default=KNOWN_DEALER_LICENSE_ID,
                                         description="Cape Charles Dealer shellfish license reference value.")
    conveyance_air_max_f: float = Field(default=AIR_MAX_F, description="Conveyance air gate limit in F.")
    shellstock_internal_receipt_max_f: float = Field(
        default=INTERNAL_RECEIPT_MAX_F, description="Shellstock internal receipt limit in F.")
    shellstock_internal_reject_f: float = Field(
        default=INTERNAL_REJECT_F, description="Shellstock internal rejection threshold in F.")
    tag_retention_days: int = Field(default=TAG_RETENTION_DAYS, ge=0,
                                    description="Calendar-day tag retention requirement.")
    cold_chain_log_required: bool = Field(default=COLD_CHAIN_LOG_REQUIRED,
                                          description="Whether shipping temperature documentation is required.")
    received_manifests: Dict[str, ReceivedDealerManifest] = Field(
        default_factory=dict, description="Imported dealer manifest versions keyed by manifest_id:version.")
    dock_receipts: Dict[str, DockReceipt] = Field(
        default_factory=dict, description="Dock receipt versions keyed by receipt_id:receipt_version.")
    cold_chain_rechecks: Dict[str, ColdChainRecheck] = Field(
        default_factory=dict, description="Cold-chain rechecks keyed by recheck_id.")
    disposition_drafts: Dict[str, MarketDispositionDraft] = Field(
        default_factory=dict, description="Disposition drafts keyed by draft_id.")
    market_dispositions: Dict[str, MarketDispositionVersion] = Field(
        default_factory=dict, description="Exported disposition versions keyed by disposition_id:version.")
    receipt_seq: int = Field(default=0, ge=0, description="Local receipt ID counter.")
    recheck_seq: int = Field(default=0, ge=0, description="Local recheck ID counter.")
    draft_seq: int = Field(default=0, ge=0, description="Local draft ID counter.")
    disposition_seq: int = Field(default=41, ge=0, description="Local disposition ID counter.")


# --------------------------------------------------------------------------------------
# Serializers
# --------------------------------------------------------------------------------------

def _manifest_wire(row: ReceivedDealerManifest) -> dict:
    return {
        "manifest_id": row.manifest_id,
        "version": row.version,
        "predecessor_version": row.predecessor_version,
        "dealer_license_id": row.dealer_license_id,
        "harvest_lot_id": row.harvest_lot_id,
        "tag_number": row.tag_number,
        "quantity_bushels": row.quantity_bushels,
        "ship_date": row.ship_date,
        "carrier": row.carrier,
        "status": row.status,
    }


def _manifest_payload(row: ReceivedDealerManifest, is_current: bool) -> dict:
    payload = _manifest_wire(row)
    payload["is_current"] = is_current
    return payload


def _receipt_payload(row: DockReceipt, is_current: bool) -> dict:
    return {
        "receipt_id": row.receipt_id,
        "receipt_version": row.receipt_version,
        "predecessor_version": row.predecessor_version,
        "manifest_id": row.manifest_id,
        "manifest_version": row.manifest_version,
        "received_at": row.received_at,
        "dock_id": row.dock_id,
        "seal_status": row.seal_status,
        "trailer_air_temp_f": row.trailer_air_temp_f,
        "shellstock_internal_temp_f": row.shellstock_internal_temp_f,
        "cold_chain_log_present": row.cold_chain_log_present,
        "tag_present": row.tag_present,
        "tag_number_observed": row.tag_number_observed,
        "tag_matches_manifest": row.tag_matches_manifest,
        "quantity_received_bushels": row.quantity_received_bushels,
        "dead_shellstock_observed": row.dead_shellstock_observed,
        "broken_shellstock_observed": row.broken_shellstock_observed,
        "status": row.status,
        "is_current": is_current,
    }


def _recheck_payload(row: ColdChainRecheck, is_current: bool) -> dict:
    return {
        "recheck_id": row.recheck_id,
        "receipt_id": row.receipt_id,
        "receipt_version": row.receipt_version,
        "checked_at": row.checked_at,
        "air_temp_f": row.air_temp_f,
        "internal_temp_f": row.internal_temp_f,
        "tag_ok": row.tag_ok,
        "seal_ok": row.seal_ok,
        "cold_chain_log_present": row.cold_chain_log_present,
        "status": row.status,
        "is_current": is_current,
    }


def _draft_payload(row: MarketDispositionDraft) -> dict:
    return {
        "draft_id": row.draft_id,
        "disposition_id": row.disposition_id,
        "manifest_id": row.manifest_id,
        "manifest_version": row.manifest_version,
        "decision": row.decision,
        "reason_code": row.reason_code,
        "effective_date": row.effective_date,
        "is_void": row.is_void,
        "state": row.state,
        "source_receipt_id": row.source_receipt_id,
        "source_receipt_version": row.source_receipt_version,
    }


def _disposition_wire(row: MarketDispositionVersion) -> dict:
    return {
        "disposition_id": row.disposition_id,
        "manifest_id": row.manifest_id,
        "manifest_version": row.manifest_version,
        "harvest_lot_id": row.harvest_lot_id,
        "version": row.version,
        "predecessor_version": row.predecessor_version,
        "decision": row.decision,
        "reason_code": row.reason_code,
        "effective_date": row.effective_date,
        "status": row.status,
    }


# --------------------------------------------------------------------------------------
# Environment
# --------------------------------------------------------------------------------------

class BlueHeronDistribution:
    """Distributor quality console for the 2026 Eastern Shore oyster season."""

    def __init__(self, config: dict):
        self.config = BlueHeronDistributionState(**config)

    # ---------------------------------------------------------------- clock helpers

    def _now(self) -> datetime:
        return _parse_timestamp(self.config.current_time, "current_time")

    def _today(self) -> date:
        return self._now().astimezone(LOCAL_TZ).date()

    def _local_date(self, stamp: str, field: str) -> date:
        return _parse_timestamp(stamp, field).astimezone(LOCAL_TZ).date()

    # ---------------------------------------------------------------- lookup helpers

    def _manifest_rows(self, manifest_id: str) -> List[ReceivedDealerManifest]:
        return [r for r in self.config.received_manifests.values() if r.manifest_id == manifest_id]

    def _manifest_current(self, manifest_id: str) -> Optional[ReceivedDealerManifest]:
        rows = self._manifest_rows(manifest_id)
        if not rows:
            return None
        return max(rows, key=lambda r: r.version)

    def _manifest_row(self, manifest_id: str, version: int) -> Optional[ReceivedDealerManifest]:
        for row in self.config.received_manifests.values():
            if row.manifest_id == manifest_id and row.version == version:
                return row
        return None

    def _receipt_current(self, receipt_id: str) -> Optional[DockReceipt]:
        rows = [r for r in self.config.dock_receipts.values() if r.receipt_id == receipt_id]
        if not rows:
            return None
        return max(rows, key=lambda r: r.receipt_version)

    def _receipt_row(self, receipt_id: str, version: int) -> Optional[DockReceipt]:
        for row in self.config.dock_receipts.values():
            if row.receipt_id == receipt_id and row.receipt_version == version:
                return row
        return None

    def _latest_receipts(self) -> Dict[str, DockReceipt]:
        return _latest(self.config.dock_receipts.values(), "receipt_id", "receipt_version")

    def _latest_dispositions(self) -> Dict[str, MarketDispositionVersion]:
        return _latest(self.config.market_dispositions.values(), "disposition_id", "version")

    def _current_issued_for_lot(self, manifest_id: str,
                                harvest_lot_id: Optional[str]) -> Optional[MarketDispositionVersion]:
        chains = self._latest_dispositions()
        candidates = [r for r in chains.values()
                      if r.status == "ISSUED" and r.manifest_id == manifest_id
                      and harvest_lot_id is not None and r.harvest_lot_id == harvest_lot_id]
        if not candidates:
            return None
        return max(candidates, key=lambda r: (r.version, r.disposition_id))

    def _current_active_recheck(self, receipt_id: str,
                                receipt_version: int) -> Optional[ColdChainRecheck]:
        rows = [r for r in self.config.cold_chain_rechecks.values()
                if r.receipt_id == receipt_id and r.receipt_version == receipt_version
                and r.status == "ACTIVE"]
        if not rows:
            return None
        return max(rows, key=lambda r: (_parse_timestamp(r.checked_at, "checked_at"), r.recheck_id))

    def _current_recheck_id(self, receipt_id: str) -> Optional[str]:
        rows = [r for r in self.config.cold_chain_rechecks.values()
                if r.receipt_id == receipt_id and r.status == "ACTIVE"]
        if not rows:
            return None
        return max(rows, key=lambda r: (_parse_timestamp(r.checked_at, "checked_at"),
                                        r.recheck_id)).recheck_id

    def _disposition_id_exported(self, disposition_id: str) -> bool:
        return any(r.disposition_id == disposition_id
                   for r in self.config.market_dispositions.values())

    def _alloc_disposition_id(self) -> Tuple[str, Optional[int]]:
        exported = {r.disposition_id for r in self.config.market_dispositions.values()}
        active_drafts = {d.disposition_id for d in self.config.disposition_drafts.values()
                         if d.state != "DISCARDED"}
        reusable = sorted({d.disposition_id for d in self.config.disposition_drafts.values()
                           if d.state == "DISCARDED"
                           and d.disposition_id not in exported
                           and d.disposition_id not in active_drafts})
        if reusable:
            return reusable[0], None
        taken = exported | active_drafts
        number = int(self.config.disposition_seq) + 1
        while f"DISP-2026-{number:04d}" in taken:
            number += 1
        return f"DISP-2026-{number:04d}", number

    # ---------------------------------------------------------------- evidence helpers

    def _validate_bushels(self, value, field: str, allow_zero: bool = True) -> float:
        low = 0.0 if allow_zero else 0.0000001
        number = _as_number(value, field, low=low, high=QUANTITY_MAX)
        if not allow_zero and number <= 0:
            raise _Refusal("INVALID_FIELD_VALUE", f"{field} must be greater than zero.", field)
        return _require_one_decimal(number, field)

    def _validate_temp(self, value, field: str) -> float:
        return _as_number(value, field, low=TEMP_LOW, high=TEMP_HIGH)

    def _validate_receipt_time(self, value, manifest: ReceivedDealerManifest, field: str) -> str:
        stamp = _parse_timestamp(value, field)
        if stamp > self._now():
            raise _Refusal("RECEIVED_AT_IN_FUTURE",
                           f"{field} {_fmt_utc(stamp)} is after the current time "
                           f"{_fmt_utc(self._now())}; a dock receipt records an actual past or present event.",
                           field)
        ship = date.fromisoformat(manifest.ship_date)
        local = stamp.astimezone(LOCAL_TZ).date()
        if local < ship:
            raise _Refusal("RECEIPT_BEFORE_SHIP_DATE",
                           f"{field} falls on local date {local.isoformat()}, before manifest "
                           f"{manifest.manifest_id} v{manifest.version} ship_date {manifest.ship_date}.",
                           field)
        return _fmt_utc(stamp)

    def _gate_failures(self, receipt: DockReceipt, manifest_quantity: float) -> List[str]:
        fails: List[str] = []
        if not receipt.tag_present:
            fails.append("TAG_MISSING_OR_ILLEGIBLE")
        elif not receipt.tag_matches_manifest:
            fails.append("TAG_MISMATCH")
        if receipt.seal_status != "INTACT":
            fails.append("CARRIER_SEAL_BROKEN")
        if not receipt.cold_chain_log_present:
            fails.append("COLD_CHAIN_LOG_MISSING")
        if receipt.trailer_air_temp_f > self.config.conveyance_air_max_f:
            fails.append("TEMP_ABOVE_45F")
        if receipt.shellstock_internal_temp_f > self.config.shellstock_internal_reject_f:
            fails.append("INTERNAL_TEMP_ABOVE_60F")
        elif receipt.shellstock_internal_temp_f > self.config.shellstock_internal_receipt_max_f:
            fails.append("INTERNAL_TEMP_ABOVE_50F")
        if receipt.dead_shellstock_observed or receipt.broken_shellstock_observed:
            fails.append("DEAD_OR_BROKEN_SHELLSTOCK")
        if _dec(receipt.quantity_received_bushels) != _dec(manifest_quantity):
            fails.append("QUANTITY_DISCREPANCY")
        return fails

    def _recheck_passes(self, recheck: ColdChainRecheck) -> bool:
        return (recheck.air_temp_f <= self.config.conveyance_air_max_f
                and recheck.internal_temp_f <= self.config.shellstock_internal_receipt_max_f
                and recheck.tag_ok and recheck.seal_ok and recheck.cold_chain_log_present)

    def _source_manifest_for_receipt(self, receipt: DockReceipt) -> Optional[ReceivedDealerManifest]:
        return self._manifest_row(receipt.manifest_id, receipt.manifest_version)

    def _receipt_supports_manifest(self, receipt: DockReceipt,
                                   manifest: ReceivedDealerManifest) -> bool:
        source = self._source_manifest_for_receipt(receipt)
        if source is None:
            return False
        return (source.dealer_license_id == manifest.dealer_license_id
                and source.harvest_lot_id == manifest.harvest_lot_id
                and source.tag_number == manifest.tag_number)

    def _require_current_receipt(self, receipt_id: str, receipt_version: int,
                                 label: str = "source_receipt_version") -> DockReceipt:
        row = self._receipt_row(receipt_id, receipt_version)
        if row is None:
            raise _Refusal("RECEIPT_NOT_FOUND",
                           f"No dock receipt {receipt_id} version {receipt_version} exists; "
                           f"record the receipt first and cite a version returned by list_receipts.",
                           "source_receipt_id")
        current = self._receipt_current(receipt_id)
        if current is None or current.receipt_version != receipt_version:
            raise _Refusal("RECEIPT_VERSION_NOT_CURRENT",
                           f"Receipt {receipt_id} current version is "
                           f"{current.receipt_version if current else 'missing'}; cite that active version.",
                           label)
        if current.status != "RECORDED":
            raise _Refusal("RECEIPT_VOID",
                           f"Receipt {receipt_id} v{receipt_version} is VOID and cannot support a "
                           f"disposition; record a new receipt.",
                           "source_receipt_id")
        return current

    # ---------------------------------------------------------------- shared handoff: import

    @tool
    def import_shipment_manifest(
        self,
        manifest_id: str,
        version: int,
        predecessor_version: Optional[int],
        dealer_license_id: str,
        harvest_lot_id: str,
        tag_number: str,
        quantity_bushels: float,
        ship_date: str,
        carrier: str,
        status: Literal["SHIPPED", "RECEIVED", "ON_HOLD", "RETURNED"],
    ) -> dict:
        """Import one Cape Charles Dealer shipment-manifest version verbatim.

        Accepts exactly the declared wire keys. A new manifest_id must start at version 1 with
        predecessor_version null; a later version must be the current version plus one and name
        that current version. An exact duplicate is refused as DUPLICATE_MANIFEST_VERSION and a
        same-version payload with different values as MANIFEST_VERSION_CONFLICT, both without a
        write. The import does not create a dock receipt or transfer custody.

        Args:
            manifest_id: Dealer manifest business ID, preserved verbatim.
            version: Positive manifest version.
            predecessor_version: Null for version 1, otherwise the immediately preceding version.
            dealer_license_id: Dealer shellfish license ID, preserved verbatim.
            harvest_lot_id: Harvest-lot identifier, preserved verbatim.
            tag_number: Harvest tag number, preserved verbatim.
            quantity_bushels: Decimal bushels with one decimal place, greater than zero.
            ship_date: Calendar date YYYY-MM-DD evaluated in America/New_York.
            carrier: Carrier name, preserved verbatim.
            status: SHIPPED, RECEIVED, ON_HOLD or RETURNED.

        Returns:
            The stored wire record: the ten wire keys exactly as received. On refusal, an
            error envelope whose error.code is DUPLICATE_MANIFEST_VERSION,
            MANIFEST_VERSION_CONFLICT, INVALID_MANIFEST_VERSION or INVALID_PREDECESSOR_VERSION.
        """
        try:
            mid = _as_str(manifest_id, "manifest_id")
            ver = _as_int(version, "version")
            pred = None if predecessor_version is None else _as_int(
                predecessor_version, "predecessor_version")
            lic = _as_str(dealer_license_id, "dealer_license_id")
            lot = _as_str(harvest_lot_id, "harvest_lot_id")
            tag = _as_str(tag_number, "tag_number")
            qty = self._validate_bushels(quantity_bushels, "quantity_bushels", allow_zero=False)
            ship = _parse_date(ship_date, "ship_date")
            carrier_value = _as_str(carrier, "carrier")
            status_value = _as_enum(status, MANIFEST_STATUSES, "status")

            if not mid:
                raise _Refusal("INVALID_FIELD_VALUE", "manifest_id must not be empty.", "manifest_id")
            if ver < 1:
                raise _Refusal("INVALID_FIELD_VALUE", "version must be a positive integer.", "version")

            candidate = {
                "manifest_id": mid,
                "version": ver,
                "predecessor_version": pred,
                "dealer_license_id": lic,
                "harvest_lot_id": lot,
                "tag_number": tag,
                "quantity_bushels": qty,
                "ship_date": ship.isoformat(),
                "carrier": carrier_value,
                "status": status_value,
            }

            by_version: Dict[int, ReceivedDealerManifest] = {
                r.version: r for r in self._manifest_rows(mid)}

            if ver in by_version:
                if _manifest_wire(by_version[ver]) == candidate:
                    raise _Refusal(
                        "DUPLICATE_MANIFEST_VERSION",
                        f"Manifest {mid} version {ver} was already imported with identical values; "
                        f"nothing was written.", "manifest_id")
                raise _Refusal(
                    "MANIFEST_VERSION_CONFLICT",
                    f"Manifest {mid} version {ver} was already imported with different values; "
                    f"send a new version with version {max(by_version) + 1} instead.", "version")

            current = max(by_version) if by_version else None
            if current is None:
                if ver != 1:
                    raise _Refusal("INVALID_MANIFEST_VERSION",
                                   f"Manifest {mid} is new; the first accepted version is 1.",
                                   "version")
                if pred is not None:
                    raise _Refusal("INVALID_PREDECESSOR_VERSION",
                                   "Version 1 must carry predecessor_version null.",
                                   "predecessor_version")
            else:
                if ver != current + 1:
                    raise _Refusal(
                        "INVALID_MANIFEST_VERSION",
                        f"Manifest {mid} current version is {current}; the next accepted version is "
                        f"{current + 1}.", "version")
                if pred != current:
                    raise _Refusal(
                        "INVALID_PREDECESSOR_VERSION",
                        f"Manifest {mid} version {ver} must name predecessor_version {current}.",
                        "predecessor_version")

            record = ReceivedDealerManifest(**candidate, imported_at=_fmt_utc(self._now()))
            self.config.received_manifests[f"{mid}:{ver}"] = record
            return _manifest_wire(record)
        except _Refusal as refusal:
            return refusal.envelope()
        except ValidationError as exc:
            return _validation_refusal(exc)

    # ---------------------------------------------------------------- manifest readback

    @tool
    def list_received_manifests(
        self,
        manifest_id: Optional[str] = None,
        dealer_license_id: Optional[str] = None,
        harvest_lot_id: Optional[str] = None,
        tag_number: Optional[str] = None,
        status: Optional[Literal["SHIPPED", "RECEIVED", "ON_HOLD", "RETURNED"]] = None,
        current_only: bool = False,
    ) -> dict:
        """List imported dealer manifest versions with every wire field and currentness.

        Read-only. Filters combine with AND; the highest version of each manifest_id is current.
        No match returns an empty items array. An invalid status filter returns the error envelope.

        Args:
            manifest_id: Optional manifest business ID filter.
            dealer_license_id: Optional dealer license ID filter.
            harvest_lot_id: Optional harvest-lot ID filter.
            tag_number: Optional tag number filter.
            status: Optional SHIPPED, RECEIVED, ON_HOLD or RETURNED filter.
            current_only: When true, return only the highest version per manifest_id.

        Returns:
            items: manifest objects containing the ten wire fields plus is_current, sorted by
            manifest_id then version.
        """
        try:
            filters = {}
            for field, value in (("manifest_id", manifest_id),
                                 ("dealer_license_id", dealer_license_id),
                                 ("harvest_lot_id", harvest_lot_id),
                                 ("tag_number", tag_number)):
                if value is not None:
                    filters[field] = _as_str(value, field)
            if status is not None:
                filters["status"] = _as_enum(status, MANIFEST_STATUSES, "status")
            only_current = _as_bool(current_only, "current_only")

            rows = list(self.config.received_manifests.values())
            for field, value in filters.items():
                rows = [r for r in rows if getattr(r, field) == value]

            current_by_id: Dict[str, int] = {}
            for row in self.config.received_manifests.values():
                best = current_by_id.get(row.manifest_id)
                if best is None or row.version > best:
                    current_by_id[row.manifest_id] = row.version

            if only_current:
                rows = [r for r in rows if current_by_id.get(r.manifest_id) == r.version]

            rows.sort(key=lambda r: (r.manifest_id, r.version))
            return {"items": [_manifest_payload(r, current_by_id.get(r.manifest_id) == r.version)
                              for r in rows]}
        except _Refusal as refusal:
            return refusal.envelope()

    # ---------------------------------------------------------------- dock receipt writes

    @tool
    def record_dock_receipt(
        self,
        manifest_id: str,
        manifest_version: int,
        received_at: str,
        seal_status: Literal["INTACT", "BROKEN", "NOT_SEALED"],
        trailer_air_temp_f: float,
        shellstock_internal_temp_f: float,
        cold_chain_log_present: bool,
        tag_present: bool,
        tag_number_observed: str,
        quantity_received_bushels: float,
        dead_shellstock_observed: bool,
        broken_shellstock_observed: bool,
    ) -> dict:
        """Record the physical dock receipt and intake evidence for a current manifest version.

        Requires the cited manifest version to be current and no active RECORDED receipt for it.
        received_at must be an ISO 8601 UTC timestamp not after the current time whose
        America/New_York date is on or after the manifest ship_date. Allocates a new receipt_id
        at receipt_version 1, dock CHERITON-DOCK-1, status RECORDED, and derives
        tag_matches_manifest from tag_present and the observed tag. Custody begins with this
        record; it does not change manifest status, tags or any state decision.

        Args:
            manifest_id: Manifest business ID from list_received_manifests.
            manifest_version: Exact current manifest version being received.
            received_at: ISO 8601 UTC timestamp of the physical dock receipt.
            seal_status: INTACT, BROKEN or NOT_SEALED.
            trailer_air_temp_f: Conveyance air temperature in degrees Fahrenheit.
            shellstock_internal_temp_f: Shellstock internal temperature in degrees Fahrenheit.
            cold_chain_log_present: Whether shipping temperature documentation was present.
            tag_present: Whether a harvest tag was physically present.
            tag_number_observed: Observed tag number preserved verbatim; empty string if absent.
            quantity_received_bushels: Decimal bushels received, one decimal place, nonnegative.
            dead_shellstock_observed: Whether dead shellstock was observed.
            broken_shellstock_observed: Whether broken shellstock was observed.

        Returns:
            The new receipt: receipt_id, receipt_version, predecessor_version, manifest and dock
            evidence fields, status and is_current true. Refusals return the error envelope with
            a code such as MANIFEST_VERSION_NOT_CURRENT or RECEIPT_ALREADY_RECORDED.
        """
        try:
            mid = _as_str(manifest_id, "manifest_id")
            mver = _as_int(manifest_version, "manifest_version")
            manifest = self._manifest_row(mid, mver)
            if manifest is None:
                raise _Refusal("MANIFEST_NOT_FOUND",
                               f"Manifest {mid} version {mver} has not been imported.",
                               "manifest_id")
            current = self._manifest_current(mid)
            if current is None or current.version != mver:
                raise _Refusal("MANIFEST_VERSION_NOT_CURRENT",
                               f"Manifest {mid} current version is "
                               f"{current.version if current else 'missing'}; record the receipt "
                               f"against that version.", "manifest_version")

            received = self._validate_receipt_time(received_at, manifest, "received_at")
            seal = _as_enum(seal_status, SEAL_STATUSES, "seal_status")
            air = self._validate_temp(trailer_air_temp_f, "trailer_air_temp_f")
            internal = self._validate_temp(shellstock_internal_temp_f, "shellstock_internal_temp_f")
            log_present = _as_bool(cold_chain_log_present, "cold_chain_log_present")
            has_tag = _as_bool(tag_present, "tag_present")
            observed = _as_str(tag_number_observed, "tag_number_observed")
            qty = self._validate_bushels(quantity_received_bushels,
                                         "quantity_received_bushels", allow_zero=True)
            dead = _as_bool(dead_shellstock_observed, "dead_shellstock_observed")
            broken = _as_bool(broken_shellstock_observed, "broken_shellstock_observed")

            for row in self._latest_receipts().values():
                if (row.manifest_id == mid and row.manifest_version == mver
                        and row.status == "RECORDED"):
                    raise _Refusal(
                        "RECEIPT_ALREADY_RECORDED",
                        f"Receipt {row.receipt_id} v{row.receipt_version} already records the dock "
                        f"receipt for manifest {mid} version {mver}; amend or void it instead.",
                        "manifest_id")

            taken = {r.receipt_id for r in self.config.dock_receipts.values()}
            receipt_id, new_seq = _alloc_seq(self.config.receipt_seq, "RCPT", taken)
            record = DockReceipt(
                receipt_id=receipt_id,
                receipt_version=1,
                predecessor_version=None,
                manifest_id=mid,
                manifest_version=mver,
                received_at=received,
                dock_id=self.config.dock_id,
                seal_status=seal,
                trailer_air_temp_f=air,
                shellstock_internal_temp_f=internal,
                cold_chain_log_present=log_present,
                tag_present=has_tag,
                tag_number_observed=observed,
                tag_matches_manifest=bool(has_tag and observed == manifest.tag_number),
                quantity_received_bushels=qty,
                dead_shellstock_observed=dead,
                broken_shellstock_observed=broken,
                status="RECORDED",
                recorded_at=_fmt_utc(self._now()),
            )
            self.config.dock_receipts[f"{receipt_id}:1"] = record
            self.config.receipt_seq = new_seq
            return _receipt_payload(record, True)
        except _Refusal as refusal:
            return refusal.envelope()
        except ValidationError as exc:
            return _validation_refusal(exc)

    @tool
    def amend_dock_receipt(
        self,
        receipt_id: str,
        receipt_version: int,
        received_at: Optional[str] = None,
        seal_status: Optional[Literal["INTACT", "BROKEN", "NOT_SEALED"]] = None,
        trailer_air_temp_f: Optional[float] = None,
        shellstock_internal_temp_f: Optional[float] = None,
        cold_chain_log_present: Optional[bool] = None,
        tag_present: Optional[bool] = None,
        tag_number_observed: Optional[str] = None,
        quantity_received_bushels: Optional[float] = None,
        dead_shellstock_observed: Optional[bool] = None,
        broken_shellstock_observed: Optional[bool] = None,
    ) -> dict:
        """Correct transcription errors on a current RECORDED dock receipt as a new version.

        Only supplied evidence fields change; manifest_id and manifest_version are immutable, so a
        wrong manifest requires void_dock_receipt plus a new receipt. All supplied values are
        revalidated exactly as at intake and tag_matches_manifest is re-derived. The prior version
        stays readable; status remains RECORDED. At least one field must be supplied.

        Args:
            receipt_id: Receipt business ID from list_receipts.
            receipt_version: Current receipt version being corrected.
            received_at: Optional corrected ISO 8601 UTC receipt timestamp.
            seal_status: Optional corrected INTACT, BROKEN or NOT_SEALED observation.
            trailer_air_temp_f: Optional corrected conveyance air temperature in F.
            shellstock_internal_temp_f: Optional corrected shellstock internal temperature in F.
            cold_chain_log_present: Optional corrected cold-chain log presence.
            tag_present: Optional corrected tag presence.
            tag_number_observed: Optional corrected observed tag number.
            quantity_received_bushels: Optional corrected decimal bushels, one decimal place.
            dead_shellstock_observed: Optional corrected dead-shellstock observation.
            broken_shellstock_observed: Optional corrected broken-shellstock observation.

        Returns:
            The new receipt version with receipt_version incremented, predecessor_version set,
            every evidence field and is_current true. Refusals name a code such as
            RECEIPT_VERSION_NOT_CURRENT, RECEIPT_VOID or NO_CHANGES_SUPPLIED.
        """
        try:
            rid = _as_str(receipt_id, "receipt_id")
            rver = _as_int(receipt_version, "receipt_version")
            base = self._receipt_row(rid, rver)
            if base is None:
                raise _Refusal("RECEIPT_NOT_FOUND",
                               f"No dock receipt {rid} version {rver} exists.", "receipt_id")
            current = self._receipt_current(rid)
            if current is None or current.receipt_version != rver:
                raise _Refusal("RECEIPT_VERSION_NOT_CURRENT",
                               f"Receipt {rid} current version is "
                               f"{current.receipt_version if current else 'missing'}; amend that "
                               f"version.", "receipt_version")
            if current.status != "RECORDED":
                raise _Refusal("RECEIPT_VOID",
                               f"Receipt {rid} v{rver} is VOID and cannot be amended; record a new "
                               f"receipt.", "receipt_id")
            manifest = self._manifest_row(current.manifest_id, current.manifest_version)
            if manifest is None:
                raise _Refusal("MANIFEST_NOT_FOUND",
                               f"Receipt {rid} v{rver} cites manifest {current.manifest_id} version "
                               f"{current.manifest_version}, which is not present.", "manifest_id")

            changes: Dict[str, object] = {}
            if received_at is not None:
                changes["received_at"] = self._validate_receipt_time(
                    received_at, manifest, "received_at")
            if seal_status is not None:
                changes["seal_status"] = _as_enum(seal_status, SEAL_STATUSES, "seal_status")
            if trailer_air_temp_f is not None:
                changes["trailer_air_temp_f"] = self._validate_temp(
                    trailer_air_temp_f, "trailer_air_temp_f")
            if shellstock_internal_temp_f is not None:
                changes["shellstock_internal_temp_f"] = self._validate_temp(
                    shellstock_internal_temp_f, "shellstock_internal_temp_f")
            if cold_chain_log_present is not None:
                changes["cold_chain_log_present"] = _as_bool(
                    cold_chain_log_present, "cold_chain_log_present")
            if tag_present is not None:
                changes["tag_present"] = _as_bool(tag_present, "tag_present")
            if tag_number_observed is not None:
                changes["tag_number_observed"] = _as_str(
                    tag_number_observed, "tag_number_observed")
            if quantity_received_bushels is not None:
                changes["quantity_received_bushels"] = self._validate_bushels(
                    quantity_received_bushels, "quantity_received_bushels", allow_zero=True)
            if dead_shellstock_observed is not None:
                changes["dead_shellstock_observed"] = _as_bool(
                    dead_shellstock_observed, "dead_shellstock_observed")
            if broken_shellstock_observed is not None:
                changes["broken_shellstock_observed"] = _as_bool(
                    broken_shellstock_observed, "broken_shellstock_observed")

            if not changes:
                raise _Refusal("NO_CHANGES_SUPPLIED",
                               "Supply at least one evidence field to correct; nothing was written.",
                               "receipt_id")

            merged = current.model_dump()
            merged.update(changes)
            merged["receipt_version"] = rver + 1
            merged["predecessor_version"] = rver
            merged["status"] = "RECORDED"
            merged["tag_matches_manifest"] = bool(
                merged["tag_present"] and merged["tag_number_observed"] == manifest.tag_number)
            merged["recorded_at"] = _fmt_utc(self._now())

            record = DockReceipt(**merged)
            self.config.dock_receipts[f"{rid}:{rver + 1}"] = record
            return _receipt_payload(record, True)
        except _Refusal as refusal:
            return refusal.envelope()
        except ValidationError as exc:
            return _validation_refusal(exc)

    @tool
    def void_dock_receipt(self, receipt_id: str, receipt_version: int) -> dict:
        """Retire a current RECORDED dock receipt with a terminal VOID version.

        Copies all evidence into a new receipt_version, sets predecessor_version to the supplied
        version and status VOID. The prior version stays readable; the VOID version cannot support
        any disposition. A later physical receipt for the same manifest version must use a new
        receipt_id.

        Args:
            receipt_id: Receipt business ID from list_receipts.
            receipt_version: Current RECORDED receipt version to retire.

        Returns:
            The new VOID receipt version with receipt_version incremented, predecessor_version and
            is_current true; it is now the current version of the chain. Refusals use codes
            RECEIPT_VERSION_NOT_CURRENT, RECEIPT_VOID or RECEIPT_NOT_FOUND.
        """
        try:
            rid = _as_str(receipt_id, "receipt_id")
            rver = _as_int(receipt_version, "receipt_version")
            base = self._receipt_row(rid, rver)
            if base is None:
                raise _Refusal("RECEIPT_NOT_FOUND",
                               f"No dock receipt {rid} version {rver} exists.", "receipt_id")
            current = self._receipt_current(rid)
            if current is None or current.receipt_version != rver:
                raise _Refusal("RECEIPT_VERSION_NOT_CURRENT",
                               f"Receipt {rid} current version is "
                               f"{current.receipt_version if current else 'missing'}; void that "
                               f"version.", "receipt_version")
            if current.status != "RECORDED":
                raise _Refusal("RECEIPT_VOID",
                               f"Receipt {rid} v{rver} is already VOID.", "receipt_id")

            merged = current.model_dump()
            merged["receipt_version"] = rver + 1
            merged["predecessor_version"] = rver
            merged["status"] = "VOID"
            merged["recorded_at"] = _fmt_utc(self._now())

            record = DockReceipt(**merged)
            self.config.dock_receipts[f"{rid}:{rver + 1}"] = record
            return _receipt_payload(record, True)
        except _Refusal as refusal:
            return refusal.envelope()
        except ValidationError as exc:
            return _validation_refusal(exc)

    # ---------------------------------------------------------------- rechecks

    @tool
    def record_cold_chain_recheck(
        self,
        receipt_id: str,
        receipt_version: int,
        checked_at: str,
        air_temp_f: float,
        internal_temp_f: float,
        tag_ok: bool,
        seal_ok: bool,
        cold_chain_log_present: bool,
    ) -> dict:
        """Record a later physical re-examination of a held lot without overwriting intake evidence.

        Allowed only when the cited current RECORDED receipt's lot has a current HOLD disposition or
        a DRAFT HOLD draft. checked_at must be ISO 8601 UTC, later than that receipt's received_at
        and not after the current time. Creates a separate ACTIVE recheck; the latest ACTIVE
        recheck for a receipt is current. Does not modify the receipt or any disposition.

        Args:
            receipt_id: Receipt business ID from list_receipts.
            receipt_version: Exact current receipt version being re-examined.
            checked_at: ISO 8601 UTC timestamp of the re-examination.
            air_temp_f: Recheck air temperature in degrees Fahrenheit.
            internal_temp_f: Recheck shellstock internal temperature in degrees Fahrenheit.
            tag_ok: Whether the tag was present and matched during recheck.
            seal_ok: Whether seal integrity was acceptable during recheck.
            cold_chain_log_present: Whether the cold-chain log was present during recheck.

        Returns:
            The new recheck with recheck_id, receipt_id, receipt_version, evidence fields, status
            ACTIVE and is_current true. Refusals use codes such as NO_HOLD_BASIS,
            RECHECK_BEFORE_RECEIPT or RECHECK_IN_FUTURE.
        """
        try:
            rid = _as_str(receipt_id, "receipt_id")
            rver = _as_int(receipt_version, "receipt_version")
            receipt = self._receipt_row(rid, rver)
            if receipt is None:
                raise _Refusal("RECEIPT_NOT_FOUND",
                               f"No dock receipt {rid} version {rver} exists.", "receipt_id")
            current = self._receipt_current(rid)
            if current is None or current.receipt_version != rver:
                raise _Refusal("RECEIPT_VERSION_NOT_CURRENT",
                               f"Receipt {rid} current version is "
                               f"{current.receipt_version if current else 'missing'}; re-examine "
                               f"that version.", "receipt_version")
            if current.status != "RECORDED":
                raise _Refusal("RECEIPT_VOID",
                               f"Receipt {rid} v{rver} is VOID and cannot be re-examined under this "
                               f"receipt.", "receipt_id")

            manifest = self._manifest_row(receipt.manifest_id, receipt.manifest_version)
            lot_id = manifest.harvest_lot_id if manifest is not None else None
            hold = self._current_issued_for_lot(receipt.manifest_id, lot_id)
            has_hold_basis = hold is not None and hold.decision == "HOLD"
            if not has_hold_basis:
                has_hold_basis = any(
                    d.state == "DRAFT" and d.decision == "HOLD"
                    and d.manifest_id == receipt.manifest_id
                    and d.source_receipt_id == rid
                    for d in self.config.disposition_drafts.values())
            if not has_hold_basis:
                raise _Refusal(
                    "NO_HOLD_BASIS",
                    f"Receipt {rid} v{rver} has no current HOLD disposition and no DRAFT HOLD "
                    f"draft; a recheck applies only to a held lot.", "receipt_id")

            checked = _parse_timestamp(checked_at, "checked_at")
            if checked <= _parse_timestamp(receipt.received_at, "received_at"):
                raise _Refusal(
                    "RECHECK_BEFORE_RECEIPT",
                    f"checked_at must be later than the receipt received_at "
                    f"{receipt.received_at}; a recheck is a later physical re-examination.",
                    "checked_at")
            if checked > self._now():
                raise _Refusal(
                    "RECHECK_IN_FUTURE",
                    f"checked_at {_fmt_utc(checked)} is after the current time "
                    f"{_fmt_utc(self._now())}.", "checked_at")

            air = self._validate_temp(air_temp_f, "air_temp_f")
            internal = self._validate_temp(internal_temp_f, "internal_temp_f")
            tag_ok_value = _as_bool(tag_ok, "tag_ok")
            seal_ok_value = _as_bool(seal_ok, "seal_ok")
            log_present = _as_bool(cold_chain_log_present, "cold_chain_log_present")

            taken = {r.recheck_id for r in self.config.cold_chain_rechecks.values()}
            recheck_id, new_seq = _alloc_seq(self.config.recheck_seq, "RCHK", taken)
            record = ColdChainRecheck(
                recheck_id=recheck_id,
                receipt_id=rid,
                receipt_version=rver,
                checked_at=_fmt_utc(checked),
                air_temp_f=air,
                internal_temp_f=internal,
                tag_ok=tag_ok_value,
                seal_ok=seal_ok_value,
                cold_chain_log_present=log_present,
                status="ACTIVE",
                recorded_at=_fmt_utc(self._now()),
            )
            self.config.cold_chain_rechecks[recheck_id] = record
            self.config.recheck_seq = new_seq
            return _recheck_payload(record, True)
        except _Refusal as refusal:
            return refusal.envelope()
        except ValidationError as exc:
            return _validation_refusal(exc)

    @tool
    def void_cold_chain_recheck(self, recheck_id: str) -> dict:
        """Retire a wrong ACTIVE cold-chain recheck so it cannot support a release.

        Sets status VOID on the record in place; the record stays readable and no replacement is
        created automatically. Record a fresh recheck through record_cold_chain_recheck.

        Args:
            recheck_id: Recheck ID from list_receipts or get_lot_traceability.

        Returns:
            The recheck with status VOID and is_current false. Refusals use codes
            RECHECK_NOT_FOUND or RECHECK_ALREADY_VOID.
        """
        try:
            key = _as_str(recheck_id, "recheck_id")
            row = self.config.cold_chain_rechecks.get(key)
            if row is None:
                raise _Refusal("RECHECK_NOT_FOUND",
                               f"No cold-chain recheck {key} exists.", "recheck_id")
            if row.status != "ACTIVE":
                raise _Refusal("RECHECK_ALREADY_VOID",
                               f"Cold-chain recheck {key} is already VOID.", "recheck_id")
            updated = ColdChainRecheck(**{**row.model_dump(), "status": "VOID"})
            self.config.cold_chain_rechecks[key] = updated
            return _recheck_payload(updated, False)
        except _Refusal as refusal:
            return refusal.envelope()
        except ValidationError as exc:
            return _validation_refusal(exc)

    # ---------------------------------------------------------------- receipt readback

    @tool
    def list_receipts(
        self,
        receipt_id: Optional[str] = None,
        manifest_id: Optional[str] = None,
        manifest_version: Optional[int] = None,
        status: Optional[Literal["RECORDED", "VOID"]] = None,
        current_only: bool = False,
    ) -> dict:
        """List dock receipt versions with their cold-chain rechecks and currentness.

        Read-only. Filters combine with AND; the highest receipt_version of a receipt_id is
        current. Each item carries every receipt field, is_current and its rechecks array, where
        only the latest ACTIVE recheck by checked_at is flagged current. No match returns an empty
        items array.

        Args:
            receipt_id: Optional receipt business ID filter.
            manifest_id: Optional source manifest ID filter.
            manifest_version: Optional source manifest version filter.
            status: Optional RECORDED or VOID filter.
            current_only: When true, return only the highest version per receipt_id.

        Returns:
            items: receipt objects with all evidence fields, is_current and rechecks, sorted by
            receipt_id then receipt_version.
        """
        try:
            rid_filter = None if receipt_id is None else _as_str(receipt_id, "receipt_id")
            mid_filter = None if manifest_id is None else _as_str(manifest_id, "manifest_id")
            mver_filter = None if manifest_version is None else _as_int(
                manifest_version, "manifest_version")
            status_filter = None if status is None else _as_enum(status, RECEIPT_STATUSES, "status")
            only_current = _as_bool(current_only, "current_only")

            rows = list(self.config.dock_receipts.values())
            if rid_filter is not None:
                rows = [r for r in rows if r.receipt_id == rid_filter]
            if mid_filter is not None:
                rows = [r for r in rows if r.manifest_id == mid_filter]
            if mver_filter is not None:
                rows = [r for r in rows if r.manifest_version == mver_filter]
            if status_filter is not None:
                rows = [r for r in rows if r.status == status_filter]

            latest = self._latest_receipts()
            if only_current:
                rows = [r for r in rows
                        if latest.get(r.receipt_id) is not None
                        and latest[r.receipt_id].receipt_version == r.receipt_version]

            rows.sort(key=lambda r: (r.receipt_id, r.receipt_version))
            items = []
            for row in rows:
                payload = _receipt_payload(row, latest.get(row.receipt_id) is not None
                                           and latest[row.receipt_id].receipt_version == row.receipt_version)
                current_recheck = self._current_recheck_id(row.receipt_id)
                rechecks = [recheck for recheck in self.config.cold_chain_rechecks.values()
                            if recheck.receipt_id == row.receipt_id
                            and recheck.receipt_version == row.receipt_version]
                rechecks.sort(key=lambda r: (_parse_timestamp(r.checked_at, "checked_at"),
                                             r.recheck_id))
                payload["rechecks"] = [
                    _recheck_payload(recheck,
                                     recheck.status == "ACTIVE"
                                     and current_recheck == recheck.recheck_id)
                    for recheck in rechecks]
                items.append(payload)
            return {"items": items}
        except _Refusal as refusal:
            return refusal.envelope()

    # ---------------------------------------------------------------- disposition drafts

    @tool
    def save_disposition_draft(
        self,
        manifest_id: str,
        manifest_version: int,
        decision: Literal["ACCEPTED", "HOLD", "REJECTED", "RELEASED"],
        reason_code: Optional[ReasonCodeLiteral],
        effective_date: str,
        source_receipt_id: str,
        source_receipt_version: int,
        draft_id: Optional[str] = None,
        is_void: bool = False,
    ) -> dict:
        """Create or update an unsent market-disposition composition with evidence validation.

        Omit draft_id to create a draft; supply an existing DRAFT to update it. A normal draft must
        cite the current manifest version and the current RECORDED receipt whose cited lot identity
        (dealer_license_id, harvest_lot_id, tag_number) matches that manifest. is_void drafts must
        cite the exact manifest version, lot and source receipt behind the current non-VOID
        disposition being retired, so a superseded lot decision stays retirable after a dealer
        correction. reason_code must be null for ACCEPTED and RELEASED and an allowed quality code for
        HOLD and REJECTED; RELEASED also requires the lot's current disposition to be HOLD.
        effective_date must be on or after the source receipt local date (and, for RELEASED, the
        qualifying recheck local date) and not after the current America/New_York date.

        Args:
            manifest_id: Manifest business ID from list_received_manifests.
            manifest_version: Exact manifest version the draft cites.
            decision: ACCEPTED, HOLD, REJECTED or RELEASED.
            reason_code: Null for ACCEPTED and RELEASED; a quality reference code otherwise.
            effective_date: Calendar date YYYY-MM-DD in America/New_York.
            source_receipt_id: Receipt business ID supplying the evidence.
            source_receipt_version: Exact receipt version supplying the evidence.
            draft_id: Omit to create a new draft, or an existing DRAFT draft ID to update.
            is_void: True to compose a terminal VOID version of an existing disposition.

        Returns:
            The DRAFT with draft_id, proposed disposition_id, cited manifest and receipt, decision,
            reason_code, effective_date, is_void and state DRAFT. Refusals return the error envelope.
        """
        try:
            mid = _as_str(manifest_id, "manifest_id")
            mver = _as_int(manifest_version, "manifest_version")
            decision_value = _as_enum(decision, DECISIONS, "decision")
            reason = None if reason_code is None else _as_str(reason_code, "reason_code")
            eff = _parse_date(effective_date, "effective_date")
            rid = _as_str(source_receipt_id, "source_receipt_id")
            rver = _as_int(source_receipt_version, "source_receipt_version")
            void_flag = _as_bool(is_void, "is_void")

            if decision_value in ("ACCEPTED", "RELEASED"):
                if reason is not None:
                    raise _Refusal("REASON_CODE_NOT_ALLOWED",
                                   f"{decision_value} requires reason_code null; got {reason!r}.",
                                   "reason_code")
            else:
                if reason is None:
                    raise _Refusal("REASON_CODE_REQUIRED",
                                   f"{decision_value} requires a quality reason code from "
                                   f"get_quality_reference.", "reason_code")
                if reason not in REASON_CODE_ALLOWED:
                    raise _Refusal("INVALID_REASON_CODE",
                                   f"Unknown reason_code {reason!r}; use a code from "
                                   f"get_quality_reference.", "reason_code")
                if decision_value not in REASON_CODE_ALLOWED[reason]:
                    raise _Refusal(
                        "REASON_CODE_NOT_ALLOWED",
                        f"reason_code {reason} is allowed only for "
                        f"{', '.join(REASON_CODE_ALLOWED[reason])}, not {decision_value}.",
                        "reason_code")

            if draft_id is None:
                taken = {d.draft_id for d in self.config.disposition_drafts.values()}
                new_draft_id, new_seq = _alloc_seq(self.config.draft_seq, "DRAFT", taken)
                existing = None
            else:
                provided = _as_str(draft_id, "draft_id")
                existing = self.config.disposition_drafts.get(provided)
                if existing is None:
                    raise _Refusal("DRAFT_NOT_FOUND",
                                   f"No disposition draft {provided} exists.", "draft_id")
                if existing.state != "DRAFT":
                    raise _Refusal("DRAFT_NOT_EDITABLE",
                                   f"Draft {provided} is {existing.state}; only DRAFT drafts can be "
                                   f"updated.", "draft_id")
                new_draft_id = provided
                new_seq = None

            disposition_seq: Optional[int] = None

            if void_flag:
                chains = self._latest_dispositions()
                for_manifest = [r for r in chains.values()
                                if r.status == "ISSUED" and r.manifest_id == mid]
                candidates = [r for r in for_manifest if r.manifest_version == mver]
                manifest_at_version = self._manifest_row(mid, mver)
                if manifest_at_version is not None:
                    candidates = [r for r in candidates
                                  if r.harvest_lot_id == manifest_at_version.harvest_lot_id]
                if not candidates:
                    if for_manifest:
                        cited = sorted({r.manifest_version for r in for_manifest})
                        raise _Refusal(
                            "NO_CURRENT_DISPOSITION",
                            f"Manifest {mid} has no current non-VOID disposition citing manifest "
                            f"version {mver}; current dispositions cite manifest versions "
                            f"{', '.join(str(v) for v in cited)}. Cite one of those versions to "
                            f"retire that lot's decision.", "manifest_version")
                    raise _Refusal(
                        "NO_CURRENT_DISPOSITION",
                        f"Manifest {mid} has no current non-VOID disposition to retire with a VOID "
                        f"version.", "manifest_id")
                matching = [r for r in candidates
                            if r.source_receipt_id == rid
                            and r.source_receipt_version == rver]
                if not matching:
                    base = max(candidates, key=lambda r: (r.version, r.disposition_id))
                    raise _Refusal(
                        "VOID_SOURCE_RECEIPT_MISMATCH",
                        f"The VOID draft must cite receipt {base.source_receipt_id} v"
                        f"{base.source_receipt_version}, the evidence behind disposition "
                        f"{base.disposition_id} v{base.version}.", "source_receipt_id")
                prior = max(matching, key=lambda r: (r.version, r.disposition_id))
                receipt = self._receipt_row(rid, rver)
                if receipt is None:
                    raise _Refusal("RECEIPT_NOT_FOUND",
                                   f"No dock receipt {rid} version {rver} exists.",
                                   "source_receipt_id")
                disposition_id = prior.disposition_id
            else:
                manifest = self._manifest_current(mid)
                if manifest is None:
                    raise _Refusal("MANIFEST_NOT_FOUND",
                                   f"Manifest {mid} has not been imported.", "manifest_id")
                if mver != manifest.version:
                    raise _Refusal(
                        "MANIFEST_VERSION_NOT_CURRENT",
                        f"Manifest {mid} current version is {manifest.version}; a disposition "
                        f"composition must cite that version.", "manifest_version")
                receipt = self._require_current_receipt(rid, rver)
                if receipt.manifest_id != mid:
                    raise _Refusal(
                        "RECEIPT_MANIFEST_MISMATCH",
                        f"Receipt {rid} v{rver} cites manifest {receipt.manifest_id}; a receipt "
                        f"supports only versions of the manifest it received.", "source_receipt_id")
                if not self._receipt_supports_manifest(receipt, manifest):
                    raise _Refusal(
                        "LOT_IDENTITY_CHANGED",
                        f"The current manifest {mid} v{manifest.version} changed dealer_license_id, "
                        f"harvest_lot_id or tag_number since receipt {rid} v{rver}; record a new dock "
                        f"receipt before composing a disposition.", "manifest_id")
                if decision_value == "RELEASED":
                    prior = self._current_issued_for_lot(mid, manifest.harvest_lot_id)
                    if prior is None or prior.decision != "HOLD":
                        raise _Refusal(
                            "RELEASE_REQUIRES_HOLD",
                            f"RELEASED requires the current disposition for lot "
                            f"{manifest.harvest_lot_id} to be HOLD.", "decision")
                prior = self._current_issued_for_lot(mid, manifest.harvest_lot_id)
                if prior is not None:
                    disposition_id = prior.disposition_id
                elif existing is not None and not self._disposition_id_exported(
                        existing.disposition_id):
                    disposition_id = existing.disposition_id
                else:
                    disposition_id, disposition_seq = self._alloc_disposition_id()

            today = self._today()
            if eff > today:
                raise _Refusal(
                    "EFFECTIVE_DATE_IN_FUTURE",
                    f"effective_date {eff.isoformat()} is after the current America/New_York date "
                    f"{today.isoformat()}; future dispositions are refused.", "effective_date")
            receipt_date = self._local_date(receipt.received_at, "received_at")
            if eff < receipt_date:
                raise _Refusal(
                    "EFFECTIVE_DATE_BEFORE_RECEIPT",
                    f"effective_date {eff.isoformat()} is before the source receipt local date "
                    f"{receipt_date.isoformat()}.", "effective_date")
            if decision_value == "RELEASED":
                recheck = self._current_active_recheck(rid, rver)
                if recheck is None:
                    raise _Refusal(
                        "RELEASE_RECHECK_MISSING",
                        f"No ACTIVE cold-chain recheck exists for receipt {rid} v{rver}; record a "
                        f"recheck before composing a RELEASED disposition.", "decision")
                recheck_date = self._local_date(recheck.checked_at, "checked_at")
                if eff < recheck_date:
                    raise _Refusal(
                        "EFFECTIVE_DATE_BEFORE_RECHECK",
                        f"effective_date {eff.isoformat()} is before the qualifying recheck local "
                        f"date {recheck_date.isoformat()}.", "effective_date")

            now_text = _fmt_utc(self._now())
            record = MarketDispositionDraft(
                draft_id=new_draft_id,
                disposition_id=disposition_id,
                manifest_id=mid,
                manifest_version=mver,
                decision=decision_value,
                reason_code=reason,
                effective_date=eff.isoformat(),
                is_void=void_flag,
                state="DRAFT",
                source_receipt_id=rid,
                source_receipt_version=rver,
                created_at=existing.created_at if existing is not None else now_text,
                updated_at=now_text,
            )
            self.config.disposition_drafts[new_draft_id] = record
            if new_seq is not None:
                self.config.draft_seq = new_seq
            if disposition_seq is not None:
                self.config.disposition_seq = disposition_seq
            return _draft_payload(record)
        except _Refusal as refusal:
            return refusal.envelope()
        except ValidationError as exc:
            return _validation_refusal(exc)

    @tool
    def discard_disposition_draft(self, draft_id: str) -> dict:
        """Discard an unsent DRAFT disposition without exporting it.

        Sets state DISCARDED and keeps the record readable for audit; the draft is never exported
        and its unexported proposed disposition_id becomes reusable.

        Args:
            draft_id: Draft ID from list_disposition_drafts or save_disposition_draft.

        Returns:
            The draft with state DISCARDED and all composition fields. Refusals use codes
            DRAFT_NOT_FOUND or DRAFT_NOT_EDITABLE when the draft is already DISCARDED or EXPORTED.
        """
        try:
            key = _as_str(draft_id, "draft_id")
            row = self.config.disposition_drafts.get(key)
            if row is None:
                raise _Refusal("DRAFT_NOT_FOUND", f"No disposition draft {key} exists.", "draft_id")
            if row.state != "DRAFT":
                raise _Refusal("DRAFT_NOT_EDITABLE",
                               f"Draft {key} is {row.state}; only a DRAFT draft can be discarded.",
                               "draft_id")
            updated = row.model_copy(update={"state": "DISCARDED",
                                             "updated_at": _fmt_utc(self._now())})
            self.config.disposition_drafts[key] = updated
            return _draft_payload(updated)
        except _Refusal as refusal:
            return refusal.envelope()

    @tool
    def list_disposition_drafts(
        self,
        draft_id: Optional[str] = None,
        state: Optional[Literal["DRAFT", "DISCARDED", "EXPORTED"]] = None,
        manifest_id: Optional[str] = None,
    ) -> dict:
        """List disposition drafts including discarded and exported audit states.

        Read-only. Filters combine with AND. No match returns an empty items array; an invalid state
        filter returns the error envelope.

        Args:
            draft_id: Optional draft ID filter.
            state: Optional DRAFT, DISCARDED or EXPORTED filter.
            manifest_id: Optional manifest business ID filter.

        Returns:
            items: draft objects with draft_id, disposition_id, cited manifest and receipt,
            decision, reason_code, effective_date, is_void and state, sorted by draft_id.
        """
        try:
            did_filter = None if draft_id is None else _as_str(draft_id, "draft_id")
            state_filter = None if state is None else _as_enum(state, DRAFT_STATES, "state")
            mid_filter = None if manifest_id is None else _as_str(manifest_id, "manifest_id")

            rows = list(self.config.disposition_drafts.values())
            if did_filter is not None:
                rows = [r for r in rows if r.draft_id == did_filter]
            if state_filter is not None:
                rows = [r for r in rows if r.state == state_filter]
            if mid_filter is not None:
                rows = [r for r in rows if r.manifest_id == mid_filter]
            rows.sort(key=lambda r: r.draft_id)
            return {"items": [_draft_payload(r) for r in rows]}
        except _Refusal as refusal:
            return refusal.envelope()

    # ---------------------------------------------------------------- shared handoff: export

    @tool
    def export_market_disposition(self, draft_id: str) -> dict:
        """Export a DRAFT as the exact market-disposition wire for Cape Charles Dealer.

        Runs every gate before writing. A normal export requires the draft's manifest version to be
        current and its receipt to be the current RECORDED receipt supporting that lot identity;
        ACCEPTED needs a clean intake with null reason_code, HOLD needs a matching hold reason and
        internal temperature at or below 60.0 F, REJECTED needs a matching reject reason, and
        RELEASED needs null reason_code, a prior current HOLD and a passing latest ACTIVE recheck.
        An existing non-VOID current disposition for the lot is reused with version incremented;
        otherwise a new disposition_id starts at version 1. is_void drafts retire the current
        non-VOID disposition with a terminal VOID version. The draft becomes EXPORTED.

        Args:
            draft_id: DRAFT composition from save_disposition_draft.

        Returns:
            Exactly the wire keys: disposition_id, manifest_id, manifest_version, harvest_lot_id,
            version, predecessor_version, decision, reason_code, effective_date, status. Refusals
            return the error envelope and write nothing.
        """
        try:
            key = _as_str(draft_id, "draft_id")
            draft = self.config.disposition_drafts.get(key)
            if draft is None:
                raise _Refusal("DRAFT_NOT_FOUND", f"No disposition draft {key} exists.", "draft_id")
            if draft.state != "DRAFT":
                raise _Refusal("DRAFT_NOT_EDITABLE",
                               f"Draft {key} is {draft.state} and cannot be exported again.",
                               "draft_id")

            if draft.is_void:
                record = self._build_void_export(draft)
            else:
                record = self._build_normal_export(draft)

            self.config.market_dispositions[
                f"{record.disposition_id}:{record.version}"] = record
            self.config.disposition_drafts[key] = draft.model_copy(
                update={"state": "EXPORTED", "updated_at": _fmt_utc(self._now())})
            return _disposition_wire(record)
        except _Refusal as refusal:
            return refusal.envelope()
        except ValidationError as exc:
            return _validation_refusal(exc)

    def _build_normal_export(self, draft: MarketDispositionDraft) -> MarketDispositionVersion:
        manifest = self._manifest_current(draft.manifest_id)
        if manifest is None:
            raise _Refusal("MANIFEST_NOT_FOUND",
                           f"Manifest {draft.manifest_id} has not been imported.", "manifest_id")
        if draft.manifest_version != manifest.version:
            raise _Refusal(
                "MANIFEST_VERSION_STALE",
                f"Draft cites manifest {draft.manifest_id} version {draft.manifest_version} but the "
                f"current version is {manifest.version}; update the draft to the current version.",
                "manifest_version")
        receipt = self._require_current_receipt(
            draft.source_receipt_id, draft.source_receipt_version)
        if receipt.manifest_id != draft.manifest_id:
            raise _Refusal(
                "RECEIPT_MANIFEST_MISMATCH",
                f"Receipt {receipt.receipt_id} v{receipt.receipt_version} cites manifest "
                f"{receipt.manifest_id}, not {draft.manifest_id}.", "source_receipt_id")
        if not self._receipt_supports_manifest(receipt, manifest):
            raise _Refusal(
                "LOT_IDENTITY_CHANGED",
                f"The current manifest {manifest.manifest_id} v{manifest.version} changed "
                f"dealer_license_id, harvest_lot_id or tag_number since receipt "
                f"{receipt.receipt_id} v{receipt.receipt_version}; record a new dock receipt.",
                "manifest_id")

        effective = _parse_date(draft.effective_date, "effective_date")
        today = self._today()
        if effective > today:
            raise _Refusal(
                "EFFECTIVE_DATE_IN_FUTURE",
                f"effective_date {effective.isoformat()} is after the current America/New_York date "
                f"{today.isoformat()}.", "effective_date")
        receipt_date = self._local_date(receipt.received_at, "received_at")
        if effective < receipt_date:
            raise _Refusal(
                "EFFECTIVE_DATE_BEFORE_RECEIPT",
                f"effective_date {effective.isoformat()} is before the source receipt local date "
                f"{receipt_date.isoformat()}.", "effective_date")

        reason = draft.reason_code
        if reason is not None:
            if reason not in REASON_CODE_ALLOWED:
                raise _Refusal("INVALID_REASON_CODE",
                               f"Unknown reason_code {reason!r}.", "reason_code")
            if draft.decision not in REASON_CODE_ALLOWED[reason]:
                raise _Refusal("REASON_CODE_NOT_ALLOWED",
                               f"reason_code {reason} is not allowed for {draft.decision}.",
                               "reason_code")

        fails = self._gate_failures(receipt, manifest.quantity_bushels)
        if draft.decision == "ACCEPTED":
            if reason is not None:
                raise _Refusal("REASON_CODE_NOT_ALLOWED",
                               "ACCEPTED requires reason_code null.", "reason_code")
            if fails:
                raise _Refusal(
                    "ACCEPTED_GATES_FAILED",
                    f"ACCEPTED requires a clean intake; observed exceptions at receipt "
                    f"{receipt.receipt_id} v{receipt.receipt_version}: {', '.join(sorted(fails))}.",
                    "decision")
        elif draft.decision == "HOLD":
            if "INTERNAL_TEMP_ABOVE_60F" in fails:
                raise _Refusal(
                    "HOLD_NOT_ALLOWED",
                    f"Internal temperature {receipt.shellstock_internal_temp_f} F is above "
                    f"{self.config.shellstock_internal_reject_f} F; export REJECTED with "
                    f"INTERNAL_TEMP_ABOVE_60F instead of HOLD.", "decision")
            if reason is None or reason not in fails:
                raise _Refusal(
                    "REASON_CODE_NOT_OBSERVED",
                    f"reason_code {reason} does not match an exception observed at receipt "
                    f"{receipt.receipt_id} v{receipt.receipt_version}; observed exceptions: "
                    f"{', '.join(sorted(fails)) if fails else 'none'}.", "reason_code")
        elif draft.decision == "REJECTED":
            if reason is None or reason not in fails:
                raise _Refusal(
                    "REASON_CODE_NOT_OBSERVED",
                    f"reason_code {reason} does not match an exception observed at receipt "
                    f"{receipt.receipt_id} v{receipt.receipt_version}; observed exceptions: "
                    f"{', '.join(sorted(fails)) if fails else 'none'}.", "reason_code")
        elif draft.decision == "RELEASED":
            if reason is not None:
                raise _Refusal("REASON_CODE_NOT_ALLOWED",
                               "RELEASED requires reason_code null.", "reason_code")
            prior = self._current_issued_for_lot(draft.manifest_id, manifest.harvest_lot_id)
            if prior is None or prior.decision != "HOLD":
                raise _Refusal(
                    "RELEASE_REQUIRES_HOLD",
                    f"RELEASED requires the current disposition for lot "
                    f"{manifest.harvest_lot_id} to be HOLD; it is "
                    f"{prior.decision if prior is not None else 'missing'}.", "decision")
            recheck = self._current_active_recheck(receipt.receipt_id, receipt.receipt_version)
            if recheck is None:
                raise _Refusal(
                    "RELEASE_RECHECK_MISSING",
                    f"No ACTIVE cold-chain recheck exists for receipt {receipt.receipt_id} v"
                    f"{receipt.receipt_version}.", "decision")
            if not self._recheck_passes(recheck):
                raise _Refusal(
                    "RELEASE_RECHECK_FAILED",
                    f"Recheck {recheck.recheck_id} failed a release gate: air_temp_f <= "
                    f"{self.config.conveyance_air_max_f}, internal_temp_f <= "
                    f"{self.config.shellstock_internal_receipt_max_f}, tag_ok, seal_ok and "
                    f"cold_chain_log_present are all required.", "decision")
            recheck_date = self._local_date(recheck.checked_at, "checked_at")
            if effective < recheck_date:
                raise _Refusal(
                    "EFFECTIVE_DATE_BEFORE_RECHECK",
                    f"effective_date {effective.isoformat()} is before the qualifying recheck local "
                    f"date {recheck_date.isoformat()}.", "effective_date")

        prior = self._current_issued_for_lot(draft.manifest_id, manifest.harvest_lot_id)
        if prior is not None:
            disposition_id = prior.disposition_id
            version = prior.version + 1
            predecessor = prior.version
        else:
            disposition_id = draft.disposition_id
            if self._disposition_id_exported(disposition_id):
                raise _Refusal(
                    "DISPOSITION_ID_CONFLICT",
                    f"Disposition ID {disposition_id} already has exported versions and the lot has "
                    f"no current non-VOID disposition; save a new draft so a fresh disposition_id is "
                    f"allocated.", "disposition_id")
            version = 1
            predecessor = None

        return MarketDispositionVersion(
            disposition_id=disposition_id,
            manifest_id=manifest.manifest_id,
            manifest_version=manifest.version,
            harvest_lot_id=manifest.harvest_lot_id,
            version=version,
            predecessor_version=predecessor,
            decision=draft.decision,
            reason_code=reason,
            effective_date=effective.isoformat(),
            status="ISSUED",
            source_receipt_id=receipt.receipt_id,
            source_receipt_version=receipt.receipt_version,
            exported_at=_fmt_utc(self._now()),
        )

    def _build_void_export(self, draft: MarketDispositionDraft) -> MarketDispositionVersion:
        chains = self._latest_dispositions()
        for_manifest = [r for r in chains.values()
                        if r.status == "ISSUED" and r.manifest_id == draft.manifest_id]
        candidates = [r for r in for_manifest
                      if r.manifest_version == draft.manifest_version]
        manifest_at_version = self._manifest_row(draft.manifest_id, draft.manifest_version)
        if manifest_at_version is not None:
            candidates = [r for r in candidates
                          if r.harvest_lot_id == manifest_at_version.harvest_lot_id]
        if not candidates:
            if for_manifest:
                cited = sorted({r.manifest_version for r in for_manifest})
                raise _Refusal(
                    "NO_CURRENT_DISPOSITION",
                    f"Manifest {draft.manifest_id} has no current non-VOID disposition citing "
                    f"manifest version {draft.manifest_version}; current dispositions cite manifest "
                    f"versions {', '.join(str(v) for v in cited)}.", "manifest_version")
            raise _Refusal(
                "NO_CURRENT_DISPOSITION",
                f"Manifest {draft.manifest_id} has no current non-VOID disposition to retire.",
                "manifest_id")
        matching = [r for r in candidates
                    if r.source_receipt_id == draft.source_receipt_id
                    and r.source_receipt_version == draft.source_receipt_version]
        if not matching:
            base = max(candidates, key=lambda r: (r.version, r.disposition_id))
            raise _Refusal(
                "VOID_SOURCE_RECEIPT_MISMATCH",
                f"The VOID draft must cite receipt {base.source_receipt_id} v"
                f"{base.source_receipt_version}, the evidence behind disposition "
                f"{base.disposition_id} v{base.version}.", "source_receipt_id")
        prior = max(matching, key=lambda r: (r.version, r.disposition_id))

        effective = _parse_date(draft.effective_date, "effective_date")
        today = self._today()
        if effective > today:
            raise _Refusal(
                "EFFECTIVE_DATE_IN_FUTURE",
                f"effective_date {effective.isoformat()} is after the current America/New_York date "
                f"{today.isoformat()}.", "effective_date")
        if draft.reason_code is not None and draft.reason_code not in REASON_CODE_ALLOWED:
            raise _Refusal("INVALID_REASON_CODE",
                           f"Unknown reason_code {draft.reason_code!r}.", "reason_code")

        return MarketDispositionVersion(
            disposition_id=prior.disposition_id,
            manifest_id=prior.manifest_id,
            manifest_version=prior.manifest_version,
            harvest_lot_id=prior.harvest_lot_id,
            version=prior.version + 1,
            predecessor_version=prior.version,
            decision=draft.decision,
            reason_code=draft.reason_code,
            effective_date=effective.isoformat(),
            status="VOID",
            source_receipt_id=prior.source_receipt_id,
            source_receipt_version=prior.source_receipt_version,
            exported_at=_fmt_utc(self._now()),
        )

    # ---------------------------------------------------------------- disposition readback

    @tool
    def list_market_dispositions(
        self,
        disposition_id: Optional[str] = None,
        manifest_id: Optional[str] = None,
        manifest_version: Optional[int] = None,
        decision: Optional[Literal["ACCEPTED", "HOLD", "REJECTED", "RELEASED"]] = None,
        status: Optional[Literal["ISSUED", "VOID"]] = None,
        current_only: bool = False,
    ) -> dict:
        """List exported market-disposition versions with currentness and stale evidence flags.

        Read-only. Filters combine with AND; the highest version of a disposition_id is current.
        stale_evidence is true for a current ISSUED version when a later manifest version exists,
        or its source receipt has been amended or voided; VOID versions are never stale. No match
        returns an empty items array.

        Args:
            disposition_id: Optional disposition business ID filter.
            manifest_id: Optional manifest business ID filter.
            manifest_version: Optional manifest version filter.
            decision: Optional ACCEPTED, HOLD, REJECTED or RELEASED filter.
            status: Optional ISSUED or VOID filter.
            current_only: When true, return only the highest version per disposition_id.

        Returns:
            items: disposition objects with the ten wire fields, source_receipt_id,
            source_receipt_version, is_current and stale_evidence, sorted by disposition_id then
            version.
        """
        try:
            did_filter = None if disposition_id is None else _as_str(
                disposition_id, "disposition_id")
            mid_filter = None if manifest_id is None else _as_str(manifest_id, "manifest_id")
            mver_filter = None if manifest_version is None else _as_int(
                manifest_version, "manifest_version")
            decision_filter = None if decision is None else _as_enum(
                decision, DECISIONS, "decision")
            status_filter = None if status is None else _as_enum(
                status, DISPOSITION_STATUSES, "status")
            only_current = _as_bool(current_only, "current_only")

            rows = list(self.config.market_dispositions.values())
            if did_filter is not None:
                rows = [r for r in rows if r.disposition_id == did_filter]
            if mid_filter is not None:
                rows = [r for r in rows if r.manifest_id == mid_filter]
            if mver_filter is not None:
                rows = [r for r in rows if r.manifest_version == mver_filter]
            if decision_filter is not None:
                rows = [r for r in rows if r.decision == decision_filter]
            if status_filter is not None:
                rows = [r for r in rows if r.status == status_filter]

            chains = self._latest_dispositions()
            if only_current:
                rows = [r for r in rows
                        if chains.get(r.disposition_id) is not None
                        and chains[r.disposition_id].version == r.version]

            rows.sort(key=lambda r: (r.disposition_id, r.version))
            items = []
            for row in rows:
                payload = _disposition_wire(row)
                payload["source_receipt_id"] = row.source_receipt_id
                payload["source_receipt_version"] = row.source_receipt_version
                is_current = (chains.get(row.disposition_id) is not None
                              and chains[row.disposition_id].version == row.version)
                payload["is_current"] = is_current
                payload["stale_evidence"] = self._is_stale(row, is_current)
                items.append(payload)
            return {"items": items}
        except _Refusal as refusal:
            return refusal.envelope()

    def _is_stale(self, row: MarketDispositionVersion, is_current: bool) -> bool:
        if row.status == "VOID" or not is_current:
            return False
        manifest = self._manifest_current(row.manifest_id)
        if manifest is None or manifest.version > row.manifest_version:
            return True
        current_receipt = self._receipt_current(row.source_receipt_id)
        if current_receipt is None:
            return True
        if current_receipt.receipt_version != row.source_receipt_version:
            return True
        if current_receipt.status != "RECORDED":
            return True
        return False

    # ---------------------------------------------------------------- traceability

    @tool
    def get_lot_traceability(
        self,
        dealer_license_id: str,
        harvest_lot_id: str,
        tag_number: str,
    ) -> dict:
        """Return the evidence chain for one dealer license, harvest lot and tag.

        Requires the exact trace key. The view is derived from stored records, never persisted:
        current_manifest is the highest matching manifest version, and its is_current flag is true
        only when that version is the highest version of its manifest_id overall; current_receipt is
        the latest RECORDED receipt whose cited lot identity matches; latest_active_recheck is the
        latest ACTIVE recheck for that receipt. current_disposition is the highest-version non-VOID
        disposition among records citing a manifest version found under this trace key (or the
        highest-version VOID when all are void); dispositions for the same manifest and lot that
        cite another manifest version are listed under prior_disposition_versions with
        evidence_mismatch true.

        Args:
            dealer_license_id: Dealer license ID from a received manifest, e.g. VA-DLR-0217.
            harvest_lot_id: Harvest-lot ID from a received manifest.
            tag_number: Tag number from a received manifest.

        Returns:
            dealer_license_id, harvest_lot_id, tag_number, current_manifest, current_receipt,
            latest_active_recheck, current_disposition and the prior_*_versions arrays; disposition
            objects carry is_current, stale_evidence and evidence_mismatch. An unknown trace key
            returns an error envelope with code LOT_NOT_FOUND.
        """
        try:
            license_id = _as_str(dealer_license_id, "dealer_license_id")
            lot_id = _as_str(harvest_lot_id, "harvest_lot_id")
            tag = _as_str(tag_number, "tag_number")

            manifests = [m for m in self.config.received_manifests.values()
                         if m.dealer_license_id == license_id
                         and m.harvest_lot_id == lot_id
                         and m.tag_number == tag]
            if not manifests:
                raise _Refusal(
                    "LOT_NOT_FOUND",
                    f"No received manifest matches dealer_license_id {license_id!r}, "
                    f"harvest_lot_id {lot_id!r}, tag_number {tag!r}.", "harvest_lot_id")

            manifests.sort(key=lambda m: (m.manifest_id, m.version))
            current_by_manifest: Dict[str, int] = {}
            for row in self.config.received_manifests.values():
                best = current_by_manifest.get(row.manifest_id)
                if best is None or row.version > best:
                    current_by_manifest[row.manifest_id] = row.version
            globally_current = [m for m in manifests
                                if current_by_manifest.get(m.manifest_id) == m.version]
            pool = globally_current or manifests
            current_manifest = max(pool, key=lambda m: (m.version, m.manifest_id))
            current_manifest_is_current = any(m is current_manifest for m in globally_current)
            prior_manifests = [m for m in manifests if m is not current_manifest]

            receipts = [r for r in self.config.dock_receipts.values()
                        if self._receipt_trace_key(r) == (license_id, lot_id, tag)]
            receipts.sort(key=lambda r: (r.receipt_id, r.receipt_version))
            latest_receipts = _latest(receipts, "receipt_id", "receipt_version")
            supporting = [r for r in latest_receipts.values() if r.status == "RECORDED"]
            if supporting:
                current_receipt = max(
                    supporting,
                    key=lambda r: (_parse_timestamp(r.received_at, "received_at"), r.receipt_id))
            else:
                current_receipt = None
            prior_receipts = [r for r in receipts if r is not current_receipt]
            all_latest_receipts = self._latest_receipts()

            latest_recheck = None
            recheck_payload = None
            if current_receipt is not None:
                latest_recheck = self._current_active_recheck(
                    current_receipt.receipt_id, current_receipt.receipt_version)
                if latest_recheck is not None:
                    recheck_payload = _recheck_payload(latest_recheck, True)

            manifest_ids = {m.manifest_id for m in manifests}
            traced_versions: Dict[Tuple[str, int], bool] = {
                (m.manifest_id, m.version): True for m in manifests}
            related = [d for d in self.config.market_dispositions.values()
                       if d.manifest_id in manifest_ids and d.harvest_lot_id == lot_id]
            related.sort(key=lambda d: (d.disposition_id, d.version))
            traced_rows = [d for d in related
                           if (d.manifest_id, d.manifest_version) in traced_versions]
            mismatched_rows = [d for d in related
                               if (d.manifest_id, d.manifest_version) not in traced_versions]
            chains = _latest(traced_rows, "disposition_id", "version")
            non_void = [r for r in chains.values() if r.status != "VOID"]
            current_disposition = None
            if non_void:
                current_disposition = max(non_void, key=lambda r: (r.version, r.disposition_id))
            elif chains:
                current_disposition = max(chains.values(),
                                          key=lambda r: (r.version, r.disposition_id))
            prior_dispositions = ([d for d in traced_rows if d is not current_disposition]
                                  + mismatched_rows)

            return {
                "dealer_license_id": license_id,
                "harvest_lot_id": lot_id,
                "tag_number": tag,
                "current_manifest": _manifest_payload(current_manifest,
                                                      current_manifest_is_current),
                "current_receipt": (None if current_receipt is None
                                    else _receipt_payload(current_receipt, True)),
                "latest_active_recheck": recheck_payload,
                "current_disposition": (None if current_disposition is None else
                                        self._traced_disposition_payload(
                                            current_disposition, traced_versions)),
                "prior_manifest_versions": [
                    _manifest_payload(m, current_by_manifest.get(m.manifest_id) == m.version)
                    for m in prior_manifests],
                "prior_receipt_versions": [
                    _receipt_payload(r,
                                     all_latest_receipts.get(r.receipt_id) is not None
                                     and all_latest_receipts[r.receipt_id].receipt_version
                                     == r.receipt_version)
                    for r in prior_receipts],
                "prior_disposition_versions": [
                    self._traced_disposition_payload(d, traced_versions)
                    for d in prior_dispositions],
            }
        except _Refusal as refusal:
            return refusal.envelope()

    def _receipt_trace_key(self, receipt: DockReceipt) -> Optional[Tuple[str, str, str]]:
        source = self._source_manifest_for_receipt(receipt)
        if source is None:
            return None
        return (source.dealer_license_id, source.harvest_lot_id, source.tag_number)

    def _traced_disposition_payload(
            self, row: MarketDispositionVersion,
            traced_versions: Optional[Dict[Tuple[str, int], bool]] = None) -> dict:
        chains = self._latest_dispositions()
        current = chains.get(row.disposition_id)
        is_current = current is not None and current.version == row.version
        payload = _disposition_wire(row)
        payload["source_receipt_id"] = row.source_receipt_id
        payload["source_receipt_version"] = row.source_receipt_version
        payload["is_current"] = is_current
        payload["stale_evidence"] = self._is_stale(row, is_current)
        if traced_versions is not None:
            payload["evidence_mismatch"] = (
                (row.manifest_id, row.manifest_version) not in traced_versions)
        return payload

    # ---------------------------------------------------------------- quality reference

    @tool
    def get_quality_reference(self) -> dict:
        """Return static dock, quality-limit, reason-code and enum reference data.

        Read-only static reference for receiving and disposition gates; no operational records are
        included.

        Returns:
            program_id, facility (dock_id, name, timezone), known dealer_license_id, quality_limits
            and the reason-code catalog with allowed decisions plus the closed enums in scope.
        """
        return {
            "program_id": self.config.program_id,
            "facility": {
                "dock_id": self.config.dock_id,
                "name": self.config.facility_name,
                "timezone": self.config.timezone,
            },
            "dealer_license_id": self.config.known_dealer_license_id,
            "quality_limits": {
                "conveyance_air_max_f": self.config.conveyance_air_max_f,
                "shellstock_internal_receipt_max_f": self.config.shellstock_internal_receipt_max_f,
                "shellstock_internal_reject_f": self.config.shellstock_internal_reject_f,
                "tag_retention_days": self.config.tag_retention_days,
                "cold_chain_log_required": self.config.cold_chain_log_required,
            },
            "reason_codes": [
                {
                    "code": entry["code"],
                    "allowed_decisions": list(entry["allowed_decisions"]),
                    "description": entry["description"],
                }
                for entry in REASON_CODES
            ],
            "enums": {
                "manifest_status": list(MANIFEST_STATUSES),
                "disposition_status": list(DISPOSITION_STATUSES),
                "decision": list(DECISIONS),
                "seal_status": list(SEAL_STATUSES),
                "receipt_status": list(RECEIPT_STATUSES),
                "recheck_status": list(RECHECK_STATUSES),
                "draft_state": list(DRAFT_STATES),
            },
        }


# --------------------------------------------------------------------------------------
# Authoring validation
# --------------------------------------------------------------------------------------

def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Reject authored state that breaks manifest, receipt, recheck or disposition invariants."""
    if mode not in ("seed", "advance"):
        raise ValueError("mode must be 'seed' or 'advance'")

    manifests = after.get("received_manifests") or {}
    manifest_index: Dict[Tuple[str, int], dict] = {}
    for key, row in manifests.items():
        manifest_id = row.get("manifest_id")
        version = row.get("version")
        if not isinstance(version, int) or version < 1:
            raise ValueError(f"/received_manifests/{key}/version must be a positive integer")
        if (manifest_id, version) in manifest_index:
            raise ValueError(f"/received_manifests/{key} duplicates manifest {manifest_id} "
                             f"version {version}")
        predecessor = row.get("predecessor_version")
        if version == 1 and predecessor is not None:
            raise ValueError(f"/received_manifests/{key}/predecessor_version must be null for "
                             f"version 1")
        if version > 1:
            if predecessor != version - 1:
                raise ValueError(f"/received_manifests/{key}/predecessor_version must be "
                                 f"{version - 1}, got {predecessor!r}")
            if (manifest_id, version - 1) not in manifest_index:
                raise ValueError(f"/received_manifests/{key} requires manifest {manifest_id} "
                                 f"version {version - 1} to exist")
        manifest_index[(manifest_id, version)] = row

    receipts = after.get("dock_receipts") or {}
    receipt_index: Dict[Tuple[str, int], dict] = {}
    for key, row in receipts.items():
        receipt_id = row.get("receipt_id")
        version = row.get("receipt_version")
        if not isinstance(version, int) or version < 1:
            raise ValueError(f"/dock_receipts/{key}/receipt_version must be a positive integer")
        if (receipt_id, version) in receipt_index:
            raise ValueError(f"/dock_receipts/{key} duplicates receipt {receipt_id} version "
                             f"{version}")
        predecessor = row.get("predecessor_version")
        if version == 1 and predecessor is not None:
            raise ValueError(f"/dock_receipts/{key}/predecessor_version must be null for version 1")
        if version > 1:
            if predecessor != version - 1:
                raise ValueError(f"/dock_receipts/{key}/predecessor_version must be "
                                 f"{version - 1}, got {predecessor!r}")
            if (receipt_id, version - 1) not in receipt_index:
                raise ValueError(f"/dock_receipts/{key} requires receipt {receipt_id} version "
                                 f"{version - 1} to exist")
        source = manifest_index.get((row.get("manifest_id"), row.get("manifest_version")))
        if source is None:
            raise ValueError(f"/dock_receipts/{key} cites manifest {row.get('manifest_id')} version "
                             f"{row.get('manifest_version')}, which is not present")
        expected = bool(row.get("tag_present")) and \
            row.get("tag_number_observed") == source.get("tag_number")
        if bool(row.get("tag_matches_manifest")) != expected:
            raise ValueError(f"/dock_receipts/{key}/tag_matches_manifest must be {expected} for "
                             f"observed tag {row.get('tag_number_observed')!r} against manifest tag "
                             f"{source.get('tag_number')!r}")
        receipt_index[(receipt_id, version)] = row

    rechecks = after.get("cold_chain_rechecks") or {}
    for key, row in rechecks.items():
        if (row.get("receipt_id"), row.get("receipt_version")) not in receipt_index:
            raise ValueError(f"/cold_chain_rechecks/{key} cites receipt {row.get('receipt_id')} "
                             f"version {row.get('receipt_version')}, which is not present")

    dispositions = after.get("market_dispositions") or {}
    disposition_index: Dict[Tuple[str, int], dict] = {}
    for key, row in dispositions.items():
        disposition_id = row.get("disposition_id")
        version = row.get("version")
        if not isinstance(version, int) or version < 1:
            raise ValueError(f"/market_dispositions/{key}/version must be a positive integer")
        if (disposition_id, version) in disposition_index:
            raise ValueError(f"/market_dispositions/{key} duplicates disposition {disposition_id} "
                             f"version {version}")
        predecessor = row.get("predecessor_version")
        if version == 1 and predecessor is not None:
            raise ValueError(f"/market_dispositions/{key}/predecessor_version must be null for "
                             f"version 1")
        if version > 1:
            if predecessor != version - 1:
                raise ValueError(f"/market_dispositions/{key}/predecessor_version must be "
                                 f"{version - 1}, got {predecessor!r}")
            if (disposition_id, version - 1) not in disposition_index:
                raise ValueError(f"/market_dispositions/{key} requires disposition "
                                 f"{disposition_id} version {version - 1} to exist")
        source = manifest_index.get((row.get("manifest_id"), row.get("manifest_version")))
        if source is None:
            raise ValueError(f"/market_dispositions/{key} cites manifest {row.get('manifest_id')} "
                             f"version {row.get('manifest_version')}, which is not present")
        if row.get("harvest_lot_id") != source.get("harvest_lot_id"):
            raise ValueError(f"/market_dispositions/{key}/harvest_lot_id must be "
                             f"{source.get('harvest_lot_id')!r} copied from manifest "
                             f"{row.get('manifest_id')} version {row.get('manifest_version')}")
        decision = row.get("decision")
        reason = row.get("reason_code")
        if decision in ("ACCEPTED", "RELEASED") and reason is not None:
            raise ValueError(f"/market_dispositions/{key}/reason_code must be null for {decision}")
        if decision in ("HOLD", "REJECTED"):
            if reason not in REASON_CODE_ALLOWED:
                raise ValueError(f"/market_dispositions/{key}/reason_code must be one of "
                                 f"{', '.join(REASON_CODE_ALLOWED)} for {decision}")
            if decision not in REASON_CODE_ALLOWED[reason]:
                raise ValueError(f"/market_dispositions/{key}/reason_code {reason} is not allowed "
                                 f"for {decision}")
        disposition_index[(disposition_id, version)] = row

    for key, row in (after.get("disposition_drafts") or {}).items():
        if (row.get("manifest_id"), row.get("manifest_version")) not in manifest_index:
            raise ValueError(f"/disposition_drafts/{key} cites manifest {row.get('manifest_id')} "
                             f"version {row.get('manifest_version')}, which is not present")
        if (row.get("source_receipt_id"), row.get("source_receipt_version")) not in receipt_index:
            raise ValueError(f"/disposition_drafts/{key} cites receipt "
                             f"{row.get('source_receipt_id')} version "
                             f"{row.get('source_receipt_version')}, which is not present")

    if mode == "advance":
        for collection in ("received_manifests", "dock_receipts", "market_dispositions"):
            before_rows = before.get(collection) or {}
            after_rows = after.get(collection) or {}
            for key, row in before_rows.items():
                if after_rows.get(key) != row:
                    raise ValueError(f"/{collection}/{key} is committed history and cannot be "
                                     f"changed in advance mode")


DATABASE_SCHEMA = [
    ReceivedDealerManifest,
    DockReceipt,
    ColdChainRecheck,
    MarketDispositionDraft,
    MarketDispositionVersion,
    BlueHeronDistributionState,
]

TOOL_CLASS = BlueHeronDistribution
