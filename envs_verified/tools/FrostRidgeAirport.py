"""Frost Ridge Regional Airport deicing and glycol-runoff compliance console.

FrostRidgeAirport owns the airport's pad-runoff inventory, sample orders, discharge
requests and the 2026-27 seasonal compliance file. Deicing-event wires, laboratory
results and POTW acceptance determinations arrive by import and are preserved
verbatim; the airport never applies fluid, accessions samples or sets POTW limits.
"""

import math
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Annotated, Dict, List, Literal, Optional, Tuple, Union

from pydantic import BaseModel, Field, model_validator

from src.utils.decorator import tool

try:  # pragma: no cover - tzdata is present in normal deployments
    from zoneinfo import ZoneInfo

    _EASTERN = ZoneInfo("America/New_York")
except Exception:  # pragma: no cover - endpoints of this season are both EDT
    _EASTERN = timezone(timedelta(hours=-4))

_OPENING_TIME = "2026-11-16T14:00:00+00:00"
_DATETIME_FORMAT = {"format": "date-time"}
_INSTANT_FIELDS = frozenset(
    {
        "event_started_at",
        "event_ended_at",
        "resulted_at",
        "valid_from",
        "valid_through",
        "determined_at",
        "collected_at",
        "measured_at",
        "discharged_start",
        "discharged_end",
        "requested_discharge_start",
        "requested_discharge_end",
        "created_at",
        "exported_at",
        "recorded_at",
    }
)

REQUESTED_ANALYTES: List[str] = ["GLYCOL_PERCENT", "BOD5", "PH"]
ANALYTE_UNITS: Dict[str, str] = {"GLYCOL_PERCENT": "percent", "BOD5": "mg/L", "PH": "pH"}


# --------------------------------------------------------------------------- #
# Small shared helpers
# --------------------------------------------------------------------------- #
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


def _dec(value: float) -> Decimal:
    return Decimal(str(value))


def _parse_instant(value: object) -> Optional[datetime]:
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


def _instant_or_min(value: object) -> datetime:
    parsed = _parse_instant(value)
    if parsed is None:
        return datetime(1, 1, 1, tzinfo=timezone.utc)
    return parsed


def _norm_record(value: object) -> object:
    """Normalize a wire-shaped record so equivalent spellings compare equal."""
    if isinstance(value, dict):
        return {key: _norm_record(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_norm_record(item) for item in value]
    return value


def _norm_wire(record: Dict[str, object]) -> Dict[str, object]:
    normalized: Dict[str, object] = {}
    for key, value in record.items():
        if key in _INSTANT_FIELDS and isinstance(value, str):
            normalized[key] = _parse_instant(value)
        elif isinstance(value, list):
            normalized[key] = [_norm_record(item) for item in value]
        elif _is_num(value):
            normalized[key] = _dec(float(value))
        else:
            normalized[key] = value
    return normalized


def _event_key(event_id: str, version: int) -> str:
    return f"{event_id}#{version}"


def _sample_order_key(sample_order_id: str, version: int) -> str:
    return f"{sample_order_id}#{version}"


def _lab_key(result_id: str, version: int) -> str:
    return f"{result_id}#{version}"


def _request_key(request_id: str, version: int) -> str:
    return f"{request_id}#{version}"


def _determination_key(determination_id: str, version: int) -> str:
    return f"{determination_id}#{version}"


# --------------------------------------------------------------------------- #
# Database schema
# --------------------------------------------------------------------------- #
class LabAnalyteResult(BaseModel):
    analyte: Literal["GLYCOL_PERCENT", "BOD5", "PH"] = Field(
        description="Program analyte name."
    )
    value: Union[int, float] = Field(description="Measured value in the analyte's wire unit.")
    unit: Literal["percent", "mg/L", "pH"] = Field(description="Exact wire unit string.")

    @model_validator(mode="after")
    def _check_pairing(self) -> "LabAnalyteResult":
        if isinstance(self.value, bool) or not isinstance(self.value, (int, float)):
            raise ValueError("result value must be a number")
        if not math.isfinite(float(self.value)):
            raise ValueError("result value must be finite")
        expected = ANALYTE_UNITS[self.analyte]
        if self.unit != expected:
            raise ValueError(f"analyte {self.analyte} requires unit {expected!r}, got {self.unit!r}")
        if self.analyte == "BOD5" and not isinstance(self.value, int):
            raise ValueError("BOD5 value must be an integer mg/L")
        return self


class ReceivedDeicingEvent(BaseModel):
    event_id: str = Field(description="Provider business event identifier.")
    event_version: int = Field(ge=1, description="Integer version starting at 1.")
    airport_id: Literal["FRR-2026"] = Field(description="Airport reference; always FRR-2026.")
    pad_id: Literal["PAD-A", "PAD-B"] = Field(description="Deicing pad.")
    carrier_id: str = Field(description="Carrier reference.")
    aircraft_tail: str = Field(description="Aircraft tail number.")
    fluid_type: Literal["Type I", "Type IV"] = Field(description="Applied fluid type.")
    fluid_gallons: float = Field(ge=0, description="Applied fluid in decimal gallons; evidence only.")
    event_started_at: str = Field(description="Timezone-aware ISO 8601 event start instant.")
    event_ended_at: str = Field(description="Timezone-aware ISO 8601 event end instant.")
    status: Literal["SENT", "VOID"] = Field(description="Wire status; VOID is terminal.")
    supersedes_event_version: Optional[int] = Field(
        default=None, description="Immediate predecessor version; null only on version 1."
    )
    inbox_status: Literal["UNPROCESSED", "PROCESSED"] = Field(
        default="UNPROCESSED", description="Local inbox state; not part of the wire."
    )


class RunoffInventoryEntry(BaseModel):
    entry_id: str = Field(description="Local inventory movement identifier.")
    container_id: Literal["TANK-02", "TANK-03"] = Field(
        description="TANK-02 glycol runoff or TANK-03 stormwater holding."
    )
    direction: Literal["IN", "OUT"] = Field(description="Movement direction.")
    gallons: float = Field(gt=0, description="Measured decimal gallons.")
    measured_at: str = Field(description="Instant of the actual measurement.")
    source_kind: Literal["EVENT_EVIDENCE", "DISCHARGE", "ADJUSTMENT"] = Field(
        description="Locally recorded source of the movement."
    )
    source_ref_id: Optional[str] = Field(
        default=None, description="Cited event_id, local discharge_entry_id, or null for ADJUSTMENT."
    )
    source_ref_version: Optional[int] = Field(
        default=None, description="Cited event_version for EVENT_EVIDENCE; otherwise null."
    )
    status: Literal["RECORDED", "VOID"] = Field(description="VOID entries stay readable but leave balances.")
    recorded_at: str = Field(description="Local clock instant when the entry was created.")


class SampleOrderDraft(BaseModel):
    draft_id: str = Field(description="Local draft identifier; not a wire business ID.")
    container_id: Literal["TANK-02"] = Field(default="TANK-02", description="Always TANK-02.")
    pad_id: Literal["PAD-A", "PAD-B"] = Field(description="Pad derived from the cited received event.")
    site_id: Literal["FRR-APRON-3"] = Field(default="FRR-APRON-3", description="Always FRR-APRON-3.")
    sample_type: Literal["GLYCOL_RUNOFF"] = Field(default="GLYCOL_RUNOFF", description="Always GLYCOL_RUNOFF.")
    source_event_id: str = Field(description="Received deicing event business identifier.")
    source_event_version: int = Field(ge=1, description="Cited received event version.")
    collected_at: Optional[str] = Field(default=None, description="Actual collection instant; null until set.")
    requested_analytes: List[str] = Field(
        default_factory=lambda: list(REQUESTED_ANALYTES),
        description="Exactly GLYCOL_PERCENT, BOD5, PH in that order.",
    )
    sampler_name: Optional[str] = Field(default=None, description="Local sampler identity; not on the wire.")
    sampling_method: Optional[str] = Field(default=None, description="Local method detail; not on the wire.")
    preservative: Optional[str] = Field(default=None, description="Local preservative detail; not on the wire.")
    status: Literal["DRAFT", "EXPORTED"] = Field(description="DRAFT or EXPORTED.")
    created_at: str = Field(description="Local clock instant when the draft was created.")


class SampleOrder(BaseModel):
    sample_order_id: str = Field(description="Airport business sample-order identifier.")
    sample_order_version: int = Field(ge=1, description="Integer version starting at 1.")
    airport_id: Literal["FRR-2026"] = Field(description="Always FRR-2026.")
    site_id: Literal["FRR-APRON-3"] = Field(description="Always FRR-APRON-3.")
    pad_id: Literal["PAD-A", "PAD-B"] = Field(description="Pad derived from the cited event.")
    container_id: Literal["TANK-02"] = Field(description="Always TANK-02.")
    sample_type: Literal["GLYCOL_RUNOFF"] = Field(description="Always GLYCOL_RUNOFF.")
    source_event_id: str = Field(description="Received event identifier cited by the order.")
    source_event_version: int = Field(ge=1, description="Event version cited by the order.")
    collected_at: str = Field(description="Actual collection instant; preserved across corrections.")
    requested_analytes: List[str] = Field(description="Exactly the fixed three-element array.")
    status: Literal["SENT", "VOID"] = Field(description="VOID is terminal for the business ID.")
    supersedes_sample_order_version: Optional[int] = Field(
        default=None, description="Immediate predecessor version; null only on version 1."
    )
    sampler_name: Optional[str] = Field(default=None, description="Local sampler identity; not on the wire.")
    sampling_method: Optional[str] = Field(default=None, description="Local sampling method; not on the wire.")
    preservative: Optional[str] = Field(default=None, description="Local preservative detail; not on the wire.")
    exported_at: str = Field(description="Local clock instant of this version's export.")


class ReceivedLabResult(BaseModel):
    result_id: str = Field(description="Laboratory business result identifier.")
    result_version: int = Field(ge=1, description="Integer version starting at 1.")
    lab_id: Literal["LAKEVIEW-LAB-07"] = Field(description="Always LAKEVIEW-LAB-07.")
    sample_order_id: str = Field(description="Sample-order business identifier cited by the lab.")
    sample_order_version: int = Field(ge=1, description="Sample-order version cited by the lab.")
    airport_id: Literal["FRR-2026"] = Field(description="Always FRR-2026.")
    container_id: Literal["TANK-02"] = Field(description="Always TANK-02 in this program.")
    results: List[LabAnalyteResult] = Field(description="Exactly three analyte result objects.")
    status: Literal["FINAL", "CORRECTED", "VOID"] = Field(description="VOID is terminal.")
    resulted_at: str = Field(description="Laboratory analysis completion instant.")
    supersedes_result_version: Optional[int] = Field(
        default=None, description="Immediate predecessor version; null only on version 1."
    )

    @model_validator(mode="after")
    def _check_analyte_set(self) -> "ReceivedLabResult":
        names = sorted(item.analyte for item in self.results)
        if names != sorted(REQUESTED_ANALYTES):
            raise ValueError(
                "results must contain exactly one GLYCOL_PERCENT, one BOD5 and one PH entry"
            )
        return self


class DischargeRequestDraft(BaseModel):
    draft_id: str = Field(description="Local draft identifier; not a wire business ID.")
    container_id: Literal["TANK-02"] = Field(default="TANK-02", description="Always TANK-02.")
    industrial_user_id: Literal["POTW-FRR-0142"] = Field(
        default="POTW-FRR-0142", description="Always POTW-FRR-0142."
    )
    volume_gallons: Optional[float] = Field(default=None, description="Requested decimal gallons; may be unset.")
    discharge_route: Literal["SEWER"] = Field(default="SEWER", description="Always SEWER.")
    lab_result_id: str = Field(description="Received lab-result business identifier.")
    lab_result_version: int = Field(ge=1, description="Received lab-result version cited by the draft.")
    requested_discharge_start: Optional[str] = Field(default=None, description="Requested window start.")
    requested_discharge_end: Optional[str] = Field(default=None, description="Requested window end.")
    status: Literal["DRAFT", "EXPORTED"] = Field(description="DRAFT or EXPORTED.")
    created_at: str = Field(description="Local clock instant when the draft was created.")


class DischargeRequest(BaseModel):
    discharge_request_id: str = Field(description="Airport business discharge-request identifier.")
    discharge_request_version: int = Field(ge=1, description="Integer version starting at 1.")
    airport_id: Literal["FRR-2026"] = Field(description="Always FRR-2026.")
    industrial_user_id: Literal["POTW-FRR-0142"] = Field(description="Always POTW-FRR-0142.")
    container_id: Literal["TANK-02"] = Field(description="Always TANK-02.")
    volume_gallons: float = Field(gt=0, description="Requested decimal gallons.")
    discharge_route: Literal["SEWER"] = Field(description="Always SEWER.")
    lab_result_id: str = Field(description="Received lab-result identifier relied upon.")
    lab_result_version: int = Field(ge=1, description="Exact received lab-result version relied upon.")
    requested_discharge_start: str = Field(description="Requested window start.")
    requested_discharge_end: str = Field(description="Requested window end.")
    status: Literal["SENT", "VOID"] = Field(description="VOID is terminal for the business ID.")
    supersedes_discharge_request_version: Optional[int] = Field(
        default=None, description="Immediate predecessor version; null only on version 1."
    )
    exported_at: str = Field(description="Local clock instant of this version's export.")


class ReceivedAcceptanceDetermination(BaseModel):
    determination_id: str = Field(description="Plant business determination identifier.")
    determination_version: int = Field(ge=1, description="Integer version starting at 1.")
    discharge_request_id: str = Field(description="Discharge-request business identifier authorized.")
    discharge_request_version: int = Field(ge=1, description="Exact discharge-request version authorized.")
    industrial_user_id: Literal["POTW-FRR-0142"] = Field(description="Always POTW-FRR-0142.")
    lab_result_id: str = Field(description="Lab-result business identifier authorized.")
    lab_result_version: int = Field(ge=1, description="Exact lab-result version authorized.")
    decision: Literal["ACCEPTED", "CONDITIONAL", "REJECTED"] = Field(
        description="REJECTED never authorizes discharge."
    )
    authorized_volume_gallons: float = Field(ge=0, description="Maximum authorized decimal gallons.")
    surcharge_usd: float = Field(ge=0, description="Plant decimal USD surcharge; never recomputed here.")
    valid_from: str = Field(description="Inclusive start of the authorized discharge window.")
    valid_through: str = Field(description="Inclusive end of the authorized discharge window.")
    status: Literal["FINAL", "CORRECTED", "VOID"] = Field(description="VOID is terminal.")
    determined_at: str = Field(description="Plant decision instant.")
    supersedes_determination_version: Optional[int] = Field(
        default=None, description="Immediate predecessor version; null only on version 1."
    )
    conditional_note: Optional[str] = Field(
        default=None, description="Local note of communicated conditions; not on the wire."
    )
    conditional_acknowledged: bool = Field(
        default=False, description="Local acknowledgment flag used only for CONDITIONAL decisions."
    )


class LocalDischargeEntry(BaseModel):
    discharge_entry_id: str = Field(description="Local custody record identifier.")
    container_id: Literal["TANK-02"] = Field(description="Always TANK-02.")
    gallons: float = Field(gt=0, description="Actual decimal gallons discharged.")
    discharged_start: str = Field(description="Actual discharge start instant.")
    discharged_end: str = Field(description="Actual discharge end instant.")
    determination_id: str = Field(description="Relied-upon determination identifier.")
    determination_version: int = Field(ge=1, description="Relied-upon determination version.")
    discharge_request_id: str = Field(description="Relied-upon request identifier.")
    discharge_request_version: int = Field(ge=1, description="Relied-upon request version.")
    lab_result_id: str = Field(description="Relied-upon lab-result identifier.")
    lab_result_version: int = Field(ge=1, description="Relied-upon lab-result version.")
    status: Literal["RECORDED", "VOID"] = Field(description="VOID remains readable.")
    recorded_at: str = Field(description="Local clock instant when custody was recorded.")
    inventory_entry_id: str = Field(description="Linked DISCHARGE OUT inventory entry.")


def _opening_events() -> Dict[str, ReceivedDeicingEvent]:
    record = ReceivedDeicingEvent(
        event_id="DE-2026-0006",
        event_version=1,
        airport_id="FRR-2026",
        pad_id="PAD-B",
        carrier_id="CARRIER-NW-07",
        aircraft_tail="N742NW",
        fluid_type="Type I",
        fluid_gallons=38.5,
        event_started_at="2026-11-16T06:10:00-05:00",
        event_ended_at="2026-11-16T06:28:00-05:00",
        status="SENT",
        supersedes_event_version=None,
        inbox_status="UNPROCESSED",
    )
    return {_event_key("DE-2026-0006", 1): record}


def _opening_sample_order_drafts() -> Dict[str, SampleOrderDraft]:
    record = SampleOrderDraft(
        draft_id="SODRAFT-0001",
        container_id="TANK-02",
        pad_id="PAD-B",
        site_id="FRR-APRON-3",
        sample_type="GLYCOL_RUNOFF",
        source_event_id="DE-2026-0006",
        source_event_version=1,
        collected_at=None,
        requested_analytes=list(REQUESTED_ANALYTES),
        sampler_name=None,
        sampling_method=None,
        preservative=None,
        status="DRAFT",
        created_at="2026-11-16T09:00:00-05:00",
    )
    return {"SODRAFT-0001": record}


class FrostRidgeAirportState(BaseModel):
    current_time: str = Field(
        default=_OPENING_TIME,
        description="Runtime-owned clock instant; tools read now from here.",
    )
    received_deicing_events: Dict[str, ReceivedDeicingEvent] = Field(
        default_factory=_opening_events, description="Imported deicing-event versions keyed by id#version."
    )
    runoff_inventory: Dict[str, RunoffInventoryEntry] = Field(
        default_factory=dict, description="Local measured container movements keyed by entry_id."
    )
    sample_order_drafts: Dict[str, SampleOrderDraft] = Field(
        default_factory=_opening_sample_order_drafts, description="Unsent sample-order drafts keyed by draft_id."
    )
    sample_orders: Dict[str, SampleOrder] = Field(
        default_factory=dict, description="Exported sample-order versions keyed by id#version."
    )
    received_lab_results: Dict[str, ReceivedLabResult] = Field(
        default_factory=dict, description="Imported laboratory result versions keyed by id#version."
    )
    discharge_request_drafts: Dict[str, DischargeRequestDraft] = Field(
        default_factory=dict, description="Unsent discharge-request drafts keyed by draft_id."
    )
    discharge_requests: Dict[str, DischargeRequest] = Field(
        default_factory=dict, description="Exported discharge-request versions keyed by id#version."
    )
    received_acceptance_determinations: Dict[str, ReceivedAcceptanceDetermination] = Field(
        default_factory=dict, description="Imported determination versions keyed by id#version."
    )
    local_discharges: Dict[str, LocalDischargeEntry] = Field(
        default_factory=dict, description="Local custody records keyed by discharge_entry_id."
    )


DATABASE_SCHEMA = [
    LabAnalyteResult,
    ReceivedDeicingEvent,
    RunoffInventoryEntry,
    SampleOrderDraft,
    SampleOrder,
    ReceivedLabResult,
    DischargeRequestDraft,
    DischargeRequest,
    ReceivedAcceptanceDetermination,
    LocalDischargeEntry,
    FrostRidgeAirportState,
]


AUTHORING_POLICY = {
    "seed": [
        "/received_deicing_events",
        "/runoff_inventory",
        "/sample_order_drafts",
        "/sample_orders",
        "/received_lab_results",
        "/discharge_request_drafts",
        "/discharge_requests",
        "/received_acceptance_determinations",
        "/local_discharges",
    ],
    "advance": [
        "/received_deicing_events",
        "/received_lab_results",
        "/received_acceptance_determinations",
    ],
    "protected": [
        "/received_deicing_events/*/event_id",
        "/received_deicing_events/*/event_version",
        "/runoff_inventory/*/entry_id",
        "/sample_orders/*/sample_order_id",
        "/sample_orders/*/sample_order_version",
        "/received_lab_results/*/result_id",
        "/received_lab_results/*/result_version",
        "/discharge_requests/*/discharge_request_id",
        "/discharge_requests/*/discharge_request_version",
        "/received_acceptance_determinations/*/determination_id",
        "/received_acceptance_determinations/*/determination_version",
        "/local_discharges/*/discharge_entry_id",
    ],
    "collections": {
        "/runoff_inventory": {"key": "entry_id"},
        "/sample_order_drafts": {"key": "draft_id"},
        "/discharge_request_drafts": {"key": "draft_id"},
        "/local_discharges": {"key": "discharge_entry_id"},
    },
}


def _policy_decimal(value: object, owner: str) -> Decimal:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{owner} must be a number, got {value!r}")
    return Decimal(str(value))


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Guard the domain invariants Seed and Advance must not break."""
    if mode not in ("seed", "advance"):
        raise ValueError(f"mode must be 'seed' or 'advance', got {mode!r}")
    if not isinstance(after, dict):
        raise ValueError("after must be a state dictionary")
    prior = before if isinstance(before, dict) else {}

    versioned = (
        ("received_deicing_events", "event_id", "event_version", "supersedes_event_version"),
        ("sample_orders", "sample_order_id", "sample_order_version", "supersedes_sample_order_version"),
        ("received_lab_results", "result_id", "result_version", "supersedes_result_version"),
        ("discharge_requests", "discharge_request_id", "discharge_request_version",
         "supersedes_discharge_request_version"),
        ("received_acceptance_determinations", "determination_id", "determination_version",
         "supersedes_determination_version"),
    )
    plain = (
        ("runoff_inventory", "entry_id"),
        ("sample_order_drafts", "draft_id"),
        ("discharge_request_drafts", "draft_id"),
        ("local_discharges", "discharge_entry_id"),
    )

    advance_collections = tuple(plain) + tuple((c, key_field) for c, key_field, _v, _s in versioned)
    if mode == "advance":
        for collection, _key_field in advance_collections:
            old_rows = prior.get(collection) or {}
            new_rows = after.get(collection) or {}
            for key, row in old_rows.items():
                if new_rows.get(key) != row:
                    raise ValueError(
                        f"advance may not modify the committed record {collection}[{key!r}]; "
                        "add a new record version instead"
                    )

    for collection, id_field, version_field, _sup in versioned:
        for key, row in (after.get(collection) or {}).items():
            expected = f"{row.get(id_field)}#{row.get(version_field)}"
            if key != expected:
                raise ValueError(
                    f"{collection}[{key!r}] must be keyed by '{expected}' "
                    f"({id_field} plus {version_field}); found id {row.get(id_field)!r} "
                    f"version {row.get(version_field)!r}"
                )
    for collection, id_field in plain:
        for key, row in (after.get(collection) or {}).items():
            if key != row.get(id_field):
                raise ValueError(
                    f"{collection}[{key!r}] must be keyed by its {id_field} {row.get(id_field)!r}"
                )

    for collection, id_field, version_field, sup_field in versioned:
        rows = list((after.get(collection) or {}).values())
        business_ids = sorted({row.get(id_field) for row in rows})
        for business_id in business_ids:
            for row in rows:
                if row.get(id_field) != business_id:
                    continue
                version = row.get(version_field)
                supersedes = row.get(sup_field)
                if not isinstance(version, int) or isinstance(version, bool):
                    raise ValueError(f"{collection} {business_id!r} has a non-integer {version_field}: {version!r}")
                if version == 1 and supersedes is not None:
                    raise ValueError(
                        f"{collection} {business_id!r} version 1 must have {sup_field} null, got {supersedes!r}"
                    )
                if version > 1 and supersedes != version - 1:
                    raise ValueError(
                        f"{collection} {business_id!r} version {version} must name the immediate "
                        f"predecessor {version - 1} in {sup_field}, got {supersedes!r}"
                    )

    events = after.get("received_deicing_events") or {}
    inventory = after.get("runoff_inventory") or {}
    local = after.get("local_discharges") or {}
    labs = after.get("received_lab_results") or {}
    orders = after.get("sample_orders") or {}
    requests = after.get("discharge_requests") or {}
    determinations = after.get("received_acceptance_determinations") or {}
    drafts = after.get("sample_order_drafts") or {}
    request_drafts = after.get("discharge_request_drafts") or {}

    for key, row in inventory.items():
        kind = row.get("source_kind")
        ref = row.get("source_ref_id")
        version = row.get("source_ref_version")
        if kind == "EVENT_EVIDENCE":
            ref_key = f"{ref}#{version}"
            if ref_key not in events:
                raise ValueError(
                    f"runoff_inventory[{key!r}].source_ref_id must name a held deicing event version; "
                    f"'{ref_key}' is absent from /received_deicing_events"
                )
        elif kind == "DISCHARGE":
            if ref not in local:
                raise ValueError(
                    f"runoff_inventory[{key!r}].source_ref_id must name a local discharge entry; "
                    f"{ref!r} is absent from /local_discharges"
                )
        elif kind == "ADJUSTMENT":
            if ref is not None or version is not None:
                raise ValueError(
                    f"runoff_inventory[{key!r}] of source_kind ADJUSTMENT must have source_ref_id and "
                    f"source_ref_version null, got {ref!r} and {version!r}"
                )

    balances: Dict[str, Decimal] = {}
    for key, row in inventory.items():
        if row.get("status") != "RECORDED":
            continue
        gallons = _policy_decimal(row.get("gallons"), f"runoff_inventory[{key!r}].gallons")
        if gallons <= 0:
            raise ValueError(f"runoff_inventory[{key!r}].gallons must be greater than zero, got {gallons}")
        direction = row.get("direction")
        if direction not in ("IN", "OUT"):
            raise ValueError(f"runoff_inventory[{key!r}].direction must be IN or OUT, got {direction!r}")
        container = row.get("container_id")
        signed = gallons if direction == "IN" else -gallons
        balances[container] = balances.get(container, Decimal("0")) + signed
    for container in sorted(balances):
        if balances[container] < 0:
            raise ValueError(
                f"container {container!r} would hold {balances[container]} gal; recorded IN movements must "
                "cover every OUT movement"
            )

    for collection, rows in (("sample_order_drafts", drafts), ("sample_orders", orders)):
        for key, row in rows.items():
            ref_key = f"{row.get('source_event_id')}#{row.get('source_event_version')}"
            if ref_key not in events:
                raise ValueError(
                    f"{collection}[{key!r}] cites source event '{ref_key}', which is absent from "
                    "/received_deicing_events"
                )
            if row.get("container_id") != "TANK-02":
                raise ValueError(
                    f"{collection}[{key!r}].container_id must be 'TANK-02' for GLYCOL_RUNOFF sampling, "
                    f"got {row.get('container_id')!r}"
                )
            analytes = row.get("requested_analytes")
            if list(analytes or []) != REQUESTED_ANALYTES:
                raise ValueError(
                    f"{collection}[{key!r}].requested_analytes must be {REQUESTED_ANALYTES}, got {analytes!r}"
                )

    for collection, rows in (("discharge_request_drafts", request_drafts), ("discharge_requests", requests)):
        for key, row in rows.items():
            ref_key = f"{row.get('lab_result_id')}#{row.get('lab_result_version')}"
            if ref_key not in labs:
                raise ValueError(
                    f"{collection}[{key!r}] cites lab result '{ref_key}', which is absent from "
                    "/received_lab_results"
                )
            if row.get("container_id") != "TANK-02":
                raise ValueError(
                    f"{collection}[{key!r}].container_id must be 'TANK-02', got {row.get('container_id')!r}"
                )
            if row.get("discharge_route") not in (None, "SEWER"):
                raise ValueError(
                    f"{collection}[{key!r}].discharge_route must be 'SEWER', got {row.get('discharge_route')!r}"
                )

    for key, row in local.items():
        pairs = (
            ("determination", f"{row.get('determination_id')}#{row.get('determination_version')}", determinations),
            ("discharge request", f"{row.get('discharge_request_id')}#{row.get('discharge_request_version')}",
             requests),
            ("lab result", f"{row.get('lab_result_id')}#{row.get('lab_result_version')}", labs),
            ("inventory entry", row.get("inventory_entry_id"), inventory),
        )
        for label, ref_key, collection in pairs:
            if ref_key not in collection:
                raise ValueError(
                    f"local_discharges[{key!r}] cites {label} {ref_key!r}, which is absent from that collection"
                )
        if row.get("container_id") != "TANK-02":
            raise ValueError(
                f"local_discharges[{key!r}].container_id must be 'TANK-02', got {row.get('container_id')!r}"
            )


# --------------------------------------------------------------------------- #
# Environment
# --------------------------------------------------------------------------- #
class FrostRidgeAirport:
    """Airport environmental compliance console for Frost Ridge Regional Airport (FRR-2026)."""

    def __init__(self, config: dict):
        self.config = FrostRidgeAirportState(**config)

    # ---------------------------------------------------------------- helpers
    def _now(self) -> datetime:
        parsed = _parse_instant(self.config.current_time)
        if parsed is None:
            return datetime(2026, 11, 16, 14, 0, 0, tzinfo=timezone.utc)
        return parsed

    def _season_bounds(self) -> Tuple[datetime, datetime]:
        start = datetime(2026, 11, 1, 0, 0, 0, tzinfo=_EASTERN).astimezone(timezone.utc)
        end = datetime(2027, 3, 31, 23, 59, 59, 999999, tzinfo=_EASTERN).astimezone(timezone.utc)
        return start, end

    def _in_season(self, instant: datetime) -> bool:
        start, end = self._season_bounds()
        return start <= instant <= end

    @staticmethod
    def _next_id(prefix: str, existing: List[str], width: int) -> str:
        highest = 0
        for key in existing:
            if key.startswith(prefix):
                suffix = key[len(prefix):]
                if suffix.isdigit():
                    highest = max(highest, int(suffix))
        taken = set(existing)
        candidate_number = highest + 1
        candidate = f"{prefix}{candidate_number:0{width}d}"
        while candidate in taken:
            candidate_number += 1
            candidate = f"{prefix}{candidate_number:0{width}d}"
        return candidate

    # ---------------------------------------------------------- collection lookups
    def _event_rows(self, event_id: str) -> List[ReceivedDeicingEvent]:
        return [r for r in self.config.received_deicing_events.values() if r.event_id == event_id]

    def _current_event(self, event_id: str) -> Optional[ReceivedDeicingEvent]:
        rows = self._event_rows(event_id)
        if not rows or any(r.status == "VOID" for r in rows):
            return None
        return max(rows, key=lambda r: r.event_version)

    def _sample_order_rows(self, sample_order_id: str) -> List[SampleOrder]:
        return [r for r in self.config.sample_orders.values() if r.sample_order_id == sample_order_id]

    def _current_sample_order(self, sample_order_id: str) -> Optional[SampleOrder]:
        rows = self._sample_order_rows(sample_order_id)
        if not rows or any(r.status == "VOID" for r in rows):
            return None
        return max(rows, key=lambda r: r.sample_order_version)

    def _lab_rows(self, result_id: str) -> List[ReceivedLabResult]:
        return [r for r in self.config.received_lab_results.values() if r.result_id == result_id]

    def _current_lab_result(self, result_id: str) -> Optional[ReceivedLabResult]:
        rows = self._lab_rows(result_id)
        if not rows or any(r.status == "VOID" for r in rows):
            return None
        return max(rows, key=lambda r: r.result_version)

    def _request_rows(self, request_id: str) -> List[DischargeRequest]:
        return [r for r in self.config.discharge_requests.values() if r.discharge_request_id == request_id]

    def _current_request(self, request_id: str) -> Optional[DischargeRequest]:
        rows = self._request_rows(request_id)
        if not rows or any(r.status == "VOID" for r in rows):
            return None
        return max(rows, key=lambda r: r.discharge_request_version)

    def _determination_rows(self, determination_id: str) -> List[ReceivedAcceptanceDetermination]:
        return [
            r
            for r in self.config.received_acceptance_determinations.values()
            if r.determination_id == determination_id
        ]

    def _current_determination(self, determination_id: str) -> Optional[ReceivedAcceptanceDetermination]:
        rows = self._determination_rows(determination_id)
        if not rows or any(r.status == "VOID" for r in rows):
            return None
        return max(rows, key=lambda r: r.determination_version)

    def _balance(self, container_id: str, as_of: Optional[datetime] = None) -> Decimal:
        total = Decimal("0")
        for entry in self.config.runoff_inventory.values():
            if entry.container_id != container_id or entry.status != "RECORDED":
                continue
            if as_of is not None:
                measured = _parse_instant(entry.measured_at)
                if measured is not None and measured > as_of:
                    continue
            gallons = _dec(entry.gallons)
            total += gallons if entry.direction == "IN" else -gallons
        return total

    def _lab_result_linked(self, lab: ReceivedLabResult) -> bool:
        rows = self._sample_order_rows(lab.sample_order_id)
        if not rows or any(r.status == "VOID" for r in rows):
            return False
        match = next((r for r in rows if r.sample_order_version == lab.sample_order_version), None)
        return match is not None and match.status == "SENT"

    # --------------------------------------------------------------- validators
    def _chain_subject_error(
        self,
        label: str,
        business_id: str,
        version_field: str,
        held_subjects: Dict[int, Dict[str, object]],
        incoming_version: int,
        incoming_subjects: Dict[str, object],
        subject_fields: Tuple[str, ...],
    ) -> Optional[dict]:
        """Refuse any version whose subject disagrees with its nearest lower held version.

        Out-of-order delivery is checked against whatever lower version is already held, so a
        missing predecessor arriving later re-validates the whole chain instead of relabeling
        the business ID.
        """
        merged: Dict[int, Dict[str, object]] = dict(held_subjects)
        merged[incoming_version] = incoming_subjects
        ordered = sorted(merged)
        for index in range(1, len(ordered)):
            predecessor = ordered[index - 1]
            version = ordered[index]
            for field in subject_fields:
                prior = merged[predecessor][field]
                current = merged[version][field]
                if prior != current:
                    return _err(
                        "CONTRADICTION",
                        f"{label} {business_id} {version_field} {version} carries {field} {current!r} but its "
                        f"nearest lower version {predecessor} carries {prior!r}; every version of one business "
                        f"ID must repeat {field} {prior!r}, so a wrong subject or location requires voiding "
                        f"{business_id} and creating a new business ID.",
                        field,
                    )
        return None

    def _validate_sample_order(self, record: SampleOrder, for_send: bool) -> Optional[dict]:
        if record.airport_id != "FRR-2026":
            return _err("INVALID_FIELD", "airport_id must be FRR-2026.", "airport_id")
        if record.site_id != "FRR-APRON-3":
            return _err("INVALID_FIELD", "site_id must be FRR-APRON-3.", "site_id")
        if record.container_id != "TANK-02":
            return _err("INVALID_FIELD", "container_id must be TANK-02 for GLYCOL_RUNOFF sampling.", "container_id")
        if record.sample_type != "GLYCOL_RUNOFF":
            return _err("INVALID_FIELD", "sample_type must be GLYCOL_RUNOFF.", "sample_type")
        if list(record.requested_analytes) != REQUESTED_ANALYTES:
            return _err(
                "INVALID_FIELD",
                f"requested_analytes must be exactly {REQUESTED_ANALYTES} in that order.",
                "requested_analytes",
            )
        collected = _parse_instant(record.collected_at)
        if collected is None:
            return _err(
                "INCOMPLETE_DRAFT",
                "collected_at must be a timezone-aware instant before the sample order can be exported.",
                "collected_at",
            )
        if not self._in_season(collected):
            return _err(
                "INVALID_FIELD",
                "collected_at must fall inside the 2026-11-01 through 2027-03-31 season.",
                "collected_at",
            )
        now = self._now()
        if collected > now:
            return _err(
                "INVALID_FIELD",
                f"collected_at may not be after current_time {self.config.current_time}.",
                "collected_at",
            )
        event = self.config.received_deicing_events.get(
            _event_key(record.source_event_id, record.source_event_version)
        )
        if event is None:
            return _err(
                "NOT_FOUND",
                f"Source event {record.source_event_id} version {record.source_event_version} has not been received.",
                "source_event_id",
            )
        if for_send and any(r.status == "VOID" for r in self._event_rows(record.source_event_id)):
            return _err(
                "CONTRADICTION",
                f"Source event {record.source_event_id} has a VOID version and cannot support a sent sample order; "
                "void this sample order and create a new one against a live event.",
                "source_event_id",
            )
        event_end = _parse_instant(event.event_ended_at)
        if event_end is not None and collected < event_end:
            return _err(
                "INVALID_FIELD",
                f"collected_at must be at or after source event end {event.event_ended_at}.",
                "collected_at",
            )
        return None

    def _validate_discharge_request(self, record: DischargeRequest, for_send: bool) -> Optional[dict]:
        if record.container_id != "TANK-02":
            return _err("INVALID_FIELD", "A SEWER discharge request must draw from TANK-02.", "container_id")
        if record.discharge_route != "SEWER":
            return _err("INVALID_FIELD", "discharge_route must be SEWER.", "discharge_route")
        if record.industrial_user_id != "POTW-FRR-0142":
            return _err("INVALID_FIELD", "industrial_user_id must be POTW-FRR-0142.", "industrial_user_id")
        gallons = _dec(record.volume_gallons)
        if gallons <= 0:
            return _err("INVALID_FIELD", "volume_gallons must be greater than zero.", "volume_gallons")
        start = _parse_instant(record.requested_discharge_start)
        end = _parse_instant(record.requested_discharge_end)
        if start is None or end is None:
            return _err(
                "INCOMPLETE_DRAFT",
                "requested_discharge_start and requested_discharge_end must both be timezone-aware instants.",
                "requested_discharge_start",
            )
        if start >= end:
            return _err(
                "INVALID_FIELD",
                "requested_discharge_start must be before requested_discharge_end.",
                "requested_discharge_start",
            )
        if not self._in_season(start) or not self._in_season(end):
            return _err(
                "INVALID_FIELD",
                "The requested discharge window must fall inside the 2026-11-01 through 2027-03-31 season.",
                "requested_discharge_start",
            )
        if not for_send:
            return None
        now = self._now()
        if start < now:
            return _err(
                "INVALID_FIELD",
                f"requested_discharge_start must be at or after current_time {self.config.current_time}.",
                "requested_discharge_start",
            )
        balance = self._balance("TANK-02", as_of=now)
        if gallons > balance:
            return _err(
                "INSUFFICIENT_BALANCE",
                f"volume_gallons {record.volume_gallons} exceeds the current TANK-02 balance of {float(balance)} gal.",
                "volume_gallons",
            )
        lab = next(
            (
                row
                for row in self._lab_rows(record.lab_result_id)
                if row.result_version == record.lab_result_version
            ),
            None,
        )
        if lab is None:
            return _err(
                "NOT_FOUND",
                f"Lab result {record.lab_result_id} version {record.lab_result_version} has not been received.",
                "lab_result_id",
            )
        current_lab = self._current_lab_result(record.lab_result_id)
        if current_lab is None or current_lab.result_version != record.lab_result_version:
            return _err(
                "STALE_EVIDENCE",
                f"Lab result {record.lab_result_id} version {record.lab_result_version} is not the current "
                "non-VOID version; cite the current version or submit a new request.",
                "lab_result_version",
            )
        if lab.container_id != "TANK-02":
            return _err("INVALID_FIELD", "The cited lab result must concern container TANK-02.", "lab_result_id")
        if not self._lab_result_linked(lab):
            return _err(
                "CONTRADICTION",
                f"Lab result {record.lab_result_id} version {record.lab_result_version} does not cite a sample-order "
                "version this airport exported as SENT without a VOID.",
                "lab_result_id",
            )
        resulted = _parse_instant(lab.resulted_at)
        if resulted is not None and start < resulted:
            return _err(
                "INVALID_FIELD",
                f"requested_discharge_start must be at or after the cited laboratory result time {lab.resulted_at}.",
                "requested_discharge_start",
            )
        order = next(
            (
                row
                for row in self._sample_order_rows(lab.sample_order_id)
                if row.sample_order_version == lab.sample_order_version
            ),
            None,
        )
        if order is not None:
            collected = _parse_instant(order.collected_at)
            if collected is not None and start < collected:
                return _err(
                    "INVALID_FIELD",
                    f"requested_discharge_start must be at or after the sample collection time {order.collected_at}.",
                    "requested_discharge_start",
                )
        return None

    def _evaluate_discharge(
        self,
        determination_id: str,
        determination_version: int,
        discharge_request_id: str,
        discharge_request_version: int,
        lab_result_id: str,
        lab_result_version: int,
        gallons: float,
        start_dt: datetime,
        end_dt: datetime,
    ) -> dict:
        now = self._now()
        det = next(
            (
                row
                for row in self._determination_rows(determination_id)
                if row.determination_version == determination_version
            ),
            None,
        )
        current_det = self._current_determination(determination_id)
        checks: Dict[str, bool] = {}
        checks["determination_current"] = bool(
            det is not None
            and current_det is not None
            and current_det.determination_version == det.determination_version
            and det.status != "VOID"
        )
        checks["decision_authorizes"] = bool(det is not None and det.decision in ("ACCEPTED", "CONDITIONAL"))
        checks["conditional_acknowledged"] = bool(
            det is not None and (det.decision != "CONDITIONAL" or bool(det.conditional_acknowledged))
        )

        req = next(
            (
                row
                for row in self._request_rows(discharge_request_id)
                if row.discharge_request_version == discharge_request_version
            ),
            None,
        )
        current_req = self._current_request(discharge_request_id)
        checks["request_version_current"] = bool(
            det is not None
            and req is not None
            and req.status == "SENT"
            and current_req is not None
            and current_req.discharge_request_version == discharge_request_version
            and det.discharge_request_id == discharge_request_id
            and det.discharge_request_version == discharge_request_version
        )

        lab = next(
            (row for row in self._lab_rows(lab_result_id) if row.result_version == lab_result_version),
            None,
        )
        current_lab = self._current_lab_result(lab_result_id)
        checks["lab_result_version_current"] = bool(
            det is not None
            and lab is not None
            and lab.status != "VOID"
            and current_lab is not None
            and current_lab.result_version == lab_result_version
            and det.lab_result_id == lab_result_id
            and det.lab_result_version == lab_result_version
        )
        checks["lab_result_held_and_linked"] = bool(lab is not None and self._lab_result_linked(lab))

        requested = _dec(gallons)
        authorized = _dec(det.authorized_volume_gallons) if det is not None else Decimal("0")
        used = Decimal("0")
        for row in self.config.local_discharges.values():
            if row.status != "RECORDED":
                continue
            if row.determination_id == determination_id and row.determination_version == determination_version:
                used += _dec(row.gallons)
        remaining = authorized - used
        checks["volume_within_authorized"] = bool(det is not None and requested > 0 and requested <= remaining)

        balance_now = self._balance("TANK-02", as_of=now)
        balance_end = self._balance("TANK-02", as_of=end_dt)
        checks["volume_within_tank_balance"] = bool(requested > 0 and requested <= balance_end)

        valid_from = _parse_instant(det.valid_from) if det is not None else None
        valid_through = _parse_instant(det.valid_through) if det is not None else None
        checks["window_within_validity"] = bool(
            valid_from is not None
            and valid_through is not None
            and start_dt <= end_dt
            and valid_from <= start_dt
            and end_dt <= valid_through
        )
        checks["actual_time_not_future"] = bool(end_dt <= now)

        return {
            "checks": checks,
            "balance_now": balance_now,
            "balance_end": balance_end,
            "authorized": authorized,
            "remaining": remaining,
            "det": det,
        }

    # ------------------------------------------------------------- wire shapers
    @staticmethod
    def _event_wire(record: ReceivedDeicingEvent) -> dict:
        return {
            "event_id": record.event_id,
            "event_version": record.event_version,
            "airport_id": record.airport_id,
            "pad_id": record.pad_id,
            "carrier_id": record.carrier_id,
            "aircraft_tail": record.aircraft_tail,
            "fluid_type": record.fluid_type,
            "fluid_gallons": record.fluid_gallons,
            "event_started_at": record.event_started_at,
            "event_ended_at": record.event_ended_at,
            "status": record.status,
            "supersedes_event_version": record.supersedes_event_version,
        }

    @staticmethod
    def _sample_order_wire(record: SampleOrder) -> dict:
        return {
            "sample_order_id": record.sample_order_id,
            "sample_order_version": record.sample_order_version,
            "airport_id": record.airport_id,
            "site_id": record.site_id,
            "pad_id": record.pad_id,
            "container_id": record.container_id,
            "sample_type": record.sample_type,
            "source_event_id": record.source_event_id,
            "source_event_version": record.source_event_version,
            "collected_at": record.collected_at,
            "requested_analytes": list(record.requested_analytes),
            "status": record.status,
            "supersedes_sample_order_version": record.supersedes_sample_order_version,
        }

    @staticmethod
    def _lab_result_wire(record: ReceivedLabResult) -> dict:
        return {
            "result_id": record.result_id,
            "result_version": record.result_version,
            "lab_id": record.lab_id,
            "sample_order_id": record.sample_order_id,
            "sample_order_version": record.sample_order_version,
            "airport_id": record.airport_id,
            "container_id": record.container_id,
            "results": [
                {"analyte": item.analyte, "value": item.value, "unit": item.unit}
                for item in record.results
            ],
            "status": record.status,
            "resulted_at": record.resulted_at,
            "supersedes_result_version": record.supersedes_result_version,
        }

    @staticmethod
    def _discharge_request_wire(record: DischargeRequest) -> dict:
        return {
            "discharge_request_id": record.discharge_request_id,
            "discharge_request_version": record.discharge_request_version,
            "airport_id": record.airport_id,
            "industrial_user_id": record.industrial_user_id,
            "container_id": record.container_id,
            "volume_gallons": record.volume_gallons,
            "discharge_route": record.discharge_route,
            "lab_result_id": record.lab_result_id,
            "lab_result_version": record.lab_result_version,
            "requested_discharge_start": record.requested_discharge_start,
            "requested_discharge_end": record.requested_discharge_end,
            "status": record.status,
            "supersedes_discharge_request_version": record.supersedes_discharge_request_version,
        }

    @staticmethod
    def _determination_wire(record: ReceivedAcceptanceDetermination) -> dict:
        return {
            "determination_id": record.determination_id,
            "determination_version": record.determination_version,
            "discharge_request_id": record.discharge_request_id,
            "discharge_request_version": record.discharge_request_version,
            "industrial_user_id": record.industrial_user_id,
            "lab_result_id": record.lab_result_id,
            "lab_result_version": record.lab_result_version,
            "decision": record.decision,
            "authorized_volume_gallons": record.authorized_volume_gallons,
            "surcharge_usd": record.surcharge_usd,
            "valid_from": record.valid_from,
            "valid_through": record.valid_through,
            "status": record.status,
            "determined_at": record.determined_at,
            "supersedes_determination_version": record.supersedes_determination_version,
        }

    # ------------------------------------------------------------ event intake
    @tool
    def import_deicing_event(
        self,
        event_id: str,
        event_version: int,
        airport_id: str,
        pad_id: str,
        carrier_id: str,
        aircraft_tail: str,
        fluid_type: str,
        fluid_gallons: float,
        event_started_at: Annotated[str, Field(json_schema_extra=_DATETIME_FORMAT)],
        event_ended_at: Annotated[str, Field(json_schema_extra=_DATETIME_FORMAT)],
        status: str,
        supersedes_event_version: Optional[int],
    ) -> dict:
        """Receive one LakeEffectDeicing deicing-event wire into the local inbox.

        Flat wire contract: the arguments are exactly the wire keys. The event must be
        FRR-2026 on PAD-A or PAD-B, Type I or Type IV, end before current_time and inside the
        2026-11-01..2027-03-31 season. Version 1 requires a null supersedes_event_version;
        later versions name the immediate predecessor. Every version must repeat the pad_id,
        aircraft_tail and carrier_id of its nearest lower held version, so a wrong aircraft,
        pad or carrier means voiding this event_id and creating a new one. A VOID version must
        be the highest held version and terminates the business ID.

        Args:
            event_id: Provider business event identifier, exact string.
            event_version: Integer version starting at 1.
            airport_id: Must be FRR-2026.
            pad_id: PAD-A or PAD-B.
            carrier_id: Carrier reference such as CARRIER-NW-07.
            aircraft_tail: Aircraft tail number such as N742NW.
            fluid_type: Type I or Type IV.
            fluid_gallons: Applied fluid in decimal gallons, at least zero; evidence only.
            event_started_at: Timezone-aware ISO 8601 event start instant.
            event_ended_at: Timezone-aware ISO 8601 event end instant.
            status: SENT or VOID.
            supersedes_event_version: Null on version 1; otherwise the immediate predecessor.

        Returns:
            The stored wire record plus local inbox_status (UNPROCESSED). Refusals return an
            error object with code DUPLICATE_IMPORT, VERSION_CONFLICT, VERSION_TERMINAL or
            INVALID_FIELD and leave state unchanged.
        """
        if not isinstance(event_id, str) or not event_id:
            return _err("INVALID_FIELD", "event_id must be a non-empty string.", "event_id")
        if not _is_int(event_version) or event_version < 1:
            return _err("INVALID_FIELD", "event_version must be an integer of at least 1.", "event_version")

        incoming = {
            "event_id": event_id,
            "event_version": event_version,
            "airport_id": airport_id,
            "pad_id": pad_id,
            "carrier_id": carrier_id,
            "aircraft_tail": aircraft_tail,
            "fluid_type": fluid_type,
            "fluid_gallons": fluid_gallons,
            "event_started_at": event_started_at,
            "event_ended_at": event_ended_at,
            "status": status,
            "supersedes_event_version": supersedes_event_version,
        }
        key = _event_key(event_id, event_version)
        held = self.config.received_deicing_events.get(key)
        if held is not None:
            if _norm_wire(self._event_wire(held)) == _norm_wire(incoming):
                return _err(
                    "DUPLICATE_IMPORT",
                    f"Deicing event {event_id} version {event_version} is already held.",
                    "event_version",
                )
            return _err(
                "VERSION_CONFLICT",
                f"Deicing event {event_id} version {event_version} is already held with different values.",
                "event_version",
            )

        if airport_id != "FRR-2026":
            return _err("INVALID_FIELD", "airport_id must be FRR-2026.", "airport_id")
        if pad_id not in ("PAD-A", "PAD-B"):
            return _err("INVALID_FIELD", "pad_id must be PAD-A or PAD-B.", "pad_id")
        if fluid_type not in ("Type I", "Type IV"):
            return _err("INVALID_FIELD", "fluid_type must be Type I or Type IV.", "fluid_type")
        if status not in ("SENT", "VOID"):
            return _err("INVALID_FIELD", "status must be SENT or VOID.", "status")
        if not isinstance(carrier_id, str) or not carrier_id:
            return _err("INVALID_FIELD", "carrier_id must be a non-empty string.", "carrier_id")
        if not isinstance(aircraft_tail, str) or not aircraft_tail:
            return _err("INVALID_FIELD", "aircraft_tail must be a non-empty string.", "aircraft_tail")
        if not _is_num(fluid_gallons) or fluid_gallons < 0:
            return _err(
                "INVALID_FIELD", "fluid_gallons must be a finite number of at least zero.", "fluid_gallons"
            )
        started = _parse_instant(event_started_at)
        ended = _parse_instant(event_ended_at)
        if started is None:
            return _err(
                "INVALID_FIELD", "event_started_at must be a timezone-aware ISO 8601 instant.",
                "event_started_at",
            )
        if ended is None:
            return _err(
                "INVALID_FIELD", "event_ended_at must be a timezone-aware ISO 8601 instant.", "event_ended_at"
            )
        if started >= ended:
            return _err("INVALID_FIELD", "event_started_at must be before event_ended_at.", "event_started_at")
        if not self._in_season(ended):
            return _err(
                "INVALID_FIELD",
                "event_ended_at must fall inside the 2026-11-01 through 2027-03-31 season.",
                "event_ended_at",
            )
        if ended > self._now():
            return _err(
                "INVALID_FIELD",
                f"event_ended_at may not be after current_time {self.config.current_time}.",
                "event_ended_at",
            )
        if event_version == 1:
            if supersedes_event_version is not None:
                return _err(
                    "INVALID_VERSION",
                    "supersedes_event_version must be null on version 1.",
                    "supersedes_event_version",
                )
        else:
            if not _is_int(supersedes_event_version) or supersedes_event_version != event_version - 1:
                return _err(
                    "INVALID_VERSION",
                    f"supersedes_event_version must be the immediate predecessor {event_version - 1} "
                    f"for version {event_version}.",
                    "supersedes_event_version",
                )
        rows = self._event_rows(event_id)
        failure = self._chain_subject_error(
            "Deicing event",
            event_id,
            "event_version",
            {
                r.event_version: {
                    "pad_id": r.pad_id,
                    "aircraft_tail": r.aircraft_tail,
                    "carrier_id": r.carrier_id,
                }
                for r in rows
            },
            event_version,
            {"pad_id": pad_id, "aircraft_tail": aircraft_tail, "carrier_id": carrier_id},
            ("pad_id", "aircraft_tail", "carrier_id"),
        )
        if failure is not None:
            return failure
        if any(r.status == "VOID" for r in rows):
            return _err(
                "VERSION_TERMINAL",
                f"Deicing event {event_id} already has a VOID version; reinstatement requires a new event_id.",
                "event_id",
            )
        if status == "VOID" and any(r.event_version > event_version for r in rows):
            return _err(
                "INVALID_VERSION",
                "A VOID version may only be accepted as the highest held version for the event.",
                "event_version",
            )

        record = ReceivedDeicingEvent(
            event_id=event_id,
            event_version=event_version,
            airport_id=airport_id,
            pad_id=pad_id,
            carrier_id=carrier_id,
            aircraft_tail=aircraft_tail,
            fluid_type=fluid_type,
            fluid_gallons=float(fluid_gallons),
            event_started_at=event_started_at,
            event_ended_at=event_ended_at,
            status=status,
            supersedes_event_version=supersedes_event_version,
            inbox_status="UNPROCESSED",
        )
        self.config.received_deicing_events[key] = record
        return record.model_dump()

    @tool
    def list_received_deicing_events(
        self,
        event_id: Optional[str] = None,
        event_version: Optional[int] = None,
        pad_id: Optional[Literal["PAD-A", "PAD-B"]] = None,
        aircraft_tail: Optional[str] = None,
        status: Optional[Literal["SENT", "VOID"]] = None,
        inbox_status: Optional[Literal["UNPROCESSED", "PROCESSED"]] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """Read imported deicing-event versions with every wire field preserved.

        Filters combine with AND; event_id alone returns every held version of that business
        ID. Records are ordered by event_started_at descending, then event_id and version.

        Args:
            event_id: Optional exact event business identifier.
            event_version: Optional exact integer version.
            pad_id: Optional PAD-A or PAD-B filter.
            aircraft_tail: Optional exact tail filter.
            status: Optional SENT or VOID filter.
            inbox_status: Optional UNPROCESSED or PROCESSED filter.
            limit: Page size from 1 to 200; defaults to 50.
            offset: Zero-based page offset; defaults to 0.

        Returns:
            records (full wire fields plus inbox_status), total, limit and offset. Use event_id
            and event_version from a record to cite it on a sample-order draft.
        """
        if not _is_int(limit) or limit < 1 or limit > 200:
            return _err("INVALID_FIELD", "limit must be an integer between 1 and 200.", "limit")
        if not _is_int(offset) or offset < 0:
            return _err("INVALID_FIELD", "offset must be an integer of at least 0.", "offset")
        if event_version is not None and (not _is_int(event_version) or event_version < 1):
            return _err("INVALID_FIELD", "event_version must be an integer of at least 1.", "event_version")
        if pad_id is not None and pad_id not in ("PAD-A", "PAD-B"):
            return _err("INVALID_FIELD", "pad_id must be PAD-A or PAD-B.", "pad_id")
        if status is not None and status not in ("SENT", "VOID"):
            return _err("INVALID_FIELD", "status must be SENT or VOID.", "status")
        if inbox_status is not None and inbox_status not in ("UNPROCESSED", "PROCESSED"):
            return _err("INVALID_FIELD", "inbox_status must be UNPROCESSED or PROCESSED.", "inbox_status")

        rows = list(self.config.received_deicing_events.values())
        if event_id is not None:
            rows = [r for r in rows if r.event_id == event_id]
        if event_version is not None:
            rows = [r for r in rows if r.event_version == event_version]
        if pad_id is not None:
            rows = [r for r in rows if r.pad_id == pad_id]
        if aircraft_tail is not None:
            rows = [r for r in rows if r.aircraft_tail == aircraft_tail]
        if status is not None:
            rows = [r for r in rows if r.status == status]
        if inbox_status is not None:
            rows = [r for r in rows if r.inbox_status == inbox_status]
        rows.sort(
            key=lambda r: (_instant_or_min(r.event_started_at), r.event_id, r.event_version),
            reverse=True,
        )
        total = len(rows)
        page = rows[offset: offset + limit]
        return {
            "records": [r.model_dump() for r in page],
            "total": total,
            "limit": limit,
            "offset": offset,
        }

    # --------------------------------------------------------- runoff inventory
    @tool
    def record_runoff_inventory_entry(
        self,
        container_id: Literal["TANK-02", "TANK-03"],
        direction: Literal["IN", "OUT"],
        gallons: float,
        measured_at: Annotated[str, Field(json_schema_extra=_DATETIME_FORMAT)],
        source_kind: Literal["EVENT_EVIDENCE", "ADJUSTMENT"],
        source_ref_id: Optional[str] = None,
        source_ref_version: Optional[int] = None,
    ) -> dict:
        """Record a measured runoff or holding container movement.

        source_kind EVENT_EVIDENCE credits a received deicing event version as corroborating
        evidence, requires the movement at or after that event's end, and marks the cited event
        PROCESSED. ADJUSTMENT is an operator correction and must omit both source fields.
        DISCHARGE movements are created only by record_discharge.

        Args:
            container_id: TANK-02 glycol runoff or TANK-03 stormwater holding.
            direction: IN or OUT.
            gallons: Measured decimal gallons, greater than zero.
            measured_at: Timezone-aware measurement instant inside the season, not after current_time.
            source_kind: EVENT_EVIDENCE or ADJUSTMENT.
            source_ref_id: Held event_id for EVENT_EVIDENCE; omit for ADJUSTMENT.
            source_ref_version: Held event_version for EVENT_EVIDENCE; omit for ADJUSTMENT.

        Returns:
            The recorded entry, its entry_id, status RECORDED and container_balance_gallons for
            that container after the movement.
        """
        if container_id not in ("TANK-02", "TANK-03"):
            return _err("INVALID_FIELD", "container_id must be TANK-02 or TANK-03.", "container_id")
        if direction not in ("IN", "OUT"):
            return _err("INVALID_FIELD", "direction must be IN or OUT.", "direction")
        if not _is_num(gallons) or gallons <= 0:
            return _err("INVALID_FIELD", "gallons must be a finite number greater than zero.", "gallons")
        measured = _parse_instant(measured_at)
        if measured is None:
            return _err(
                "INVALID_FIELD", "measured_at must be a timezone-aware ISO 8601 instant.", "measured_at"
            )
        if not self._in_season(measured):
            return _err(
                "INVALID_FIELD",
                "measured_at must fall inside the 2026-11-01 through 2027-03-31 season.",
                "measured_at",
            )
        if measured > self._now():
            return _err(
                "INVALID_FIELD",
                f"measured_at may not be after current_time {self.config.current_time}.",
                "measured_at",
            )
        if source_kind not in ("EVENT_EVIDENCE", "ADJUSTMENT"):
            return _err(
                "INVALID_FIELD",
                "source_kind must be EVENT_EVIDENCE or ADJUSTMENT; DISCHARGE entries are created only by "
                "record_discharge.",
                "source_kind",
            )

        event: Optional[ReceivedDeicingEvent] = None
        ref_id: Optional[str] = None
        ref_version: Optional[int] = None
        if source_kind == "EVENT_EVIDENCE":
            if not isinstance(source_ref_id, str) or not source_ref_id:
                return _err(
                    "INVALID_FIELD", "source_ref_id is required for EVENT_EVIDENCE.", "source_ref_id"
                )
            if not _is_int(source_ref_version):
                return _err(
                    "INVALID_FIELD", "source_ref_version is required for EVENT_EVIDENCE.", "source_ref_version"
                )
            event = self.config.received_deicing_events.get(
                _event_key(source_ref_id, source_ref_version)
            )
            if event is None:
                return _err(
                    "NOT_FOUND",
                    f"Deicing event {source_ref_id} version {source_ref_version} has not been received.",
                    "source_ref_id",
                )
            if any(r.status == "VOID" for r in self._event_rows(source_ref_id)):
                return _err(
                    "CONTRADICTION",
                    f"Deicing event {source_ref_id} has a VOID version and cannot be cited as evidence.",
                    "source_ref_id",
                )
            event_end = _parse_instant(event.event_ended_at)
            if event_end is not None and measured < event_end:
                return _err(
                    "INVALID_FIELD",
                    f"measured_at must be at or after the cited event end {event.event_ended_at}.",
                    "measured_at",
                )
            ref_id = source_ref_id
            ref_version = source_ref_version
        else:
            if source_ref_id is not None or source_ref_version is not None:
                return _err(
                    "INVALID_FIELD",
                    "ADJUSTMENT entries must omit source_ref_id and source_ref_version.",
                    "source_ref_id",
                )

        if direction == "OUT":
            balance = self._balance(container_id, as_of=measured)
            if _dec(gallons) > balance:
                return _err(
                    "INSUFFICIENT_BALANCE",
                    f"{gallons} gal exceeds the recorded {container_id} balance of {float(balance)} gal at "
                    f"measured_at.",
                    "gallons",
                )

        entry_id = self._next_id("INV-2026-", list(self.config.runoff_inventory.keys()), 4)
        entry = RunoffInventoryEntry(
            entry_id=entry_id,
            container_id=container_id,
            direction=direction,
            gallons=float(gallons),
            measured_at=measured_at,
            source_kind=source_kind,
            source_ref_id=ref_id,
            source_ref_version=ref_version,
            status="RECORDED",
            recorded_at=self.config.current_time,
        )
        self.config.runoff_inventory[entry_id] = entry
        if event is not None:
            event.inbox_status = "PROCESSED"
        result = entry.model_dump()
        result["container_balance_gallons"] = float(self._balance(container_id, as_of=self._now()))
        return result

    @tool
    def void_runoff_inventory_entry(self, entry_id: str) -> dict:
        """Void a mistaken measured inventory movement without deleting its history.

        Voided entries leave every balance but stay readable. Voiding a DISCHARGE OUT movement
        does not void the local discharge entry and does not restore custody automatically.

        Args:
            entry_id: Local inventory movement identifier such as INV-2026-0001.

        Returns:
            entry_id, container_id, status VOID and the resulting container_balance_gallons.
            Unknown or already-voided entries return an error object.
        """
        entry = self.config.runoff_inventory.get(entry_id) if isinstance(entry_id, str) else None
        if entry is None:
            return _err("NOT_FOUND", f"Inventory entry {entry_id!r} is not recorded.", "entry_id")
        if entry.status == "VOID":
            return _err("ALREADY_VOID", f"Inventory entry {entry_id} is already VOID.", "entry_id")
        entry.status = "VOID"
        return {
            "entry_id": entry.entry_id,
            "container_id": entry.container_id,
            "status": "VOID",
            "container_balance_gallons": float(self._balance(entry.container_id, as_of=self._now())),
        }

    @tool
    def list_runoff_inventory(
        self,
        container_id: Literal["TANK-02", "TANK-03"],
        include_void: bool = False,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """Read one container's current position and its measured movement history.

        Balances are exact decimal gallons from non-void movements measured at or before
        current_time; voided entries are excluded from the balance even when listed.

        Args:
            container_id: TANK-02 glycol runoff or TANK-03 stormwater holding.
            include_void: Include VOID entries in the history; defaults to false.
            limit: Page size from 1 to 200; defaults to 50.
            offset: Zero-based page offset; defaults to 0.

        Returns:
            container_id, balance_gallons, entries ordered by measured_at then entry_id, total,
            limit and offset. Use balance_gallons before drafting a discharge request.
        """
        if container_id not in ("TANK-02", "TANK-03"):
            return _err("INVALID_FIELD", "container_id must be TANK-02 or TANK-03.", "container_id")
        if not isinstance(include_void, bool):
            return _err("INVALID_FIELD", "include_void must be a boolean.", "include_void")
        if not _is_int(limit) or limit < 1 or limit > 200:
            return _err("INVALID_FIELD", "limit must be an integer between 1 and 200.", "limit")
        if not _is_int(offset) or offset < 0:
            return _err("INVALID_FIELD", "offset must be an integer of at least 0.", "offset")

        rows = [e for e in self.config.runoff_inventory.values() if e.container_id == container_id]
        if not include_void:
            rows = [e for e in rows if e.status == "RECORDED"]
        rows.sort(key=lambda e: (_instant_or_min(e.measured_at), e.entry_id))
        total = len(rows)
        page = rows[offset: offset + limit]
        return {
            "container_id": container_id,
            "balance_gallons": float(self._balance(container_id, as_of=self._now())),
            "entries": [e.model_dump() for e in page],
            "total": total,
            "limit": limit,
            "offset": offset,
        }

    # ------------------------------------------------------------ sample orders
    @tool
    def save_sample_order_draft(
        self,
        source_event_id: str,
        source_event_version: int,
        draft_id: Optional[str] = None,
        collected_at: Optional[Annotated[str, Field(json_schema_extra=_DATETIME_FORMAT)]] = None,
        sampler_name: Optional[str] = None,
        sampling_method: Optional[str] = None,
        preservative: Optional[str] = None,
    ) -> dict:
        """Create or edit the unsent TANK-02 GLYCOL_RUNOFF sample-order draft.

        Container, site, sample type and the ordered analyte array are fixed. The cited event
        version must be held and its business ID must have no VOID version; pad_id is derived
        from that event. collected_at may stay unset until sampling is complete. Omitted
        optional fields keep their current value when updating an existing draft.

        Args:
            source_event_id: Held deicing event identifier cited by the draft.
            source_event_version: Held event version cited by the draft.
            draft_id: Existing DRAFT to update; omit to create a new draft.
            collected_at: Actual collection instant, at or after the event end and not after current_time.
            sampler_name: Local sampler identity; not sent on the wire.
            sampling_method: Local method or composite-window detail; not sent on the wire.
            preservative: Local preservative detail; not sent on the wire.

        Returns:
            The full draft including draft_id, pad_id, status DRAFT and created_at. Pass draft_id
            to export_sample_order or discard_draft.
        """
        if not isinstance(source_event_id, str) or not source_event_id:
            return _err("INVALID_FIELD", "source_event_id must be a non-empty string.", "source_event_id")
        if not _is_int(source_event_version) or source_event_version < 1:
            return _err(
                "INVALID_FIELD", "source_event_version must be an integer of at least 1.", "source_event_version"
            )
        event = self.config.received_deicing_events.get(
            _event_key(source_event_id, source_event_version)
        )
        if event is None:
            return _err(
                "NOT_FOUND",
                f"Deicing event {source_event_id} version {source_event_version} has not been received.",
                "source_event_id",
            )
        if any(r.status == "VOID" for r in self._event_rows(source_event_id)):
            return _err(
                "CONTRADICTION",
                f"Deicing event {source_event_id} has a VOID version and cannot be cited by a sample order.",
                "source_event_id",
            )

        if draft_id is None:
            new_id = self._next_id("SODRAFT-", list(self.config.sample_order_drafts.keys()), 4)
            candidate_data: Dict[str, object] = {
                "draft_id": new_id,
                "container_id": "TANK-02",
                "pad_id": event.pad_id,
                "site_id": "FRR-APRON-3",
                "sample_type": "GLYCOL_RUNOFF",
                "source_event_id": source_event_id,
                "source_event_version": source_event_version,
                "collected_at": collected_at,
                "requested_analytes": list(REQUESTED_ANALYTES),
                "sampler_name": sampler_name,
                "sampling_method": sampling_method,
                "preservative": preservative,
                "status": "DRAFT",
                "created_at": self.config.current_time,
            }
            target_key = new_id
        else:
            existing = self.config.sample_order_drafts.get(draft_id) if isinstance(draft_id, str) else None
            if existing is None:
                return _err("NOT_FOUND", f"Sample-order draft {draft_id!r} does not exist.", "draft_id")
            if existing.status != "DRAFT":
                return _err(
                    "NOT_A_DRAFT",
                    f"Sample-order draft {draft_id} was already exported and can no longer be edited.",
                    "draft_id",
                )
            candidate_data = existing.model_dump()
            candidate_data["pad_id"] = event.pad_id
            candidate_data["source_event_id"] = source_event_id
            candidate_data["source_event_version"] = source_event_version
            if collected_at is not None:
                candidate_data["collected_at"] = collected_at
            if sampler_name is not None:
                candidate_data["sampler_name"] = sampler_name
            if sampling_method is not None:
                candidate_data["sampling_method"] = sampling_method
            if preservative is not None:
                candidate_data["preservative"] = preservative
            target_key = existing.draft_id

        retained = candidate_data.get("collected_at")
        if retained is not None:
            parsed = _parse_instant(retained)
            if parsed is None:
                return _err(
                    "INVALID_FIELD", "collected_at must be a timezone-aware ISO 8601 instant.", "collected_at"
                )
            if not self._in_season(parsed):
                return _err(
                    "INVALID_FIELD",
                    "collected_at must fall inside the 2026-11-01 through 2027-03-31 season.",
                    "collected_at",
                )
            if parsed > self._now():
                return _err(
                    "INVALID_FIELD",
                    f"collected_at may not be after current_time {self.config.current_time}.",
                    "collected_at",
                )
            event_end = _parse_instant(event.event_ended_at)
            if event_end is not None and parsed < event_end:
                return _err(
                    "INVALID_FIELD",
                    f"collected_at must be at or after the cited event end {event.event_ended_at}.",
                    "collected_at",
                )

        draft = SampleOrderDraft(**candidate_data)
        self.config.sample_order_drafts[target_key] = draft
        return draft.model_dump()

    @tool
    def discard_draft(
        self,
        draft_type: Literal["SAMPLE_ORDER_DRAFT", "DISCHARGE_REQUEST_DRAFT"],
        draft_id: str,
    ) -> dict:
        """Delete an unsent draft so it never reaches a peer.

        Args:
            draft_type: SAMPLE_ORDER_DRAFT or DISCHARGE_REQUEST_DRAFT.
            draft_id: Local draft identifier to delete.

        Returns:
            draft_type, draft_id and status DISCARDED. No wire record is created and no peer is
            notified; unknown or already-exported drafts return an error object.
        """
        if draft_type not in ("SAMPLE_ORDER_DRAFT", "DISCHARGE_REQUEST_DRAFT"):
            return _err(
                "INVALID_FIELD",
                "draft_type must be SAMPLE_ORDER_DRAFT or DISCHARGE_REQUEST_DRAFT.",
                "draft_type",
            )
        if not isinstance(draft_id, str) or not draft_id:
            return _err("INVALID_FIELD", "draft_id must be a non-empty string.", "draft_id")
        store = (
            self.config.sample_order_drafts
            if draft_type == "SAMPLE_ORDER_DRAFT"
            else self.config.discharge_request_drafts
        )
        existing = store.get(draft_id)
        if existing is None:
            return _err("NOT_FOUND", f"{draft_type} {draft_id!r} does not exist.", "draft_id")
        if existing.status != "DRAFT":
            return _err(
                "NOT_A_DRAFT",
                f"{draft_type} {draft_id} was already exported and cannot be discarded.",
                "draft_id",
            )
        del store[draft_id]
        return {"draft_type": draft_type, "draft_id": draft_id, "status": "DISCARDED"}

    @tool
    def export_sample_order(
        self,
        sample_order_id: str,
        status: Literal["SENT", "VOID"],
        draft_id: Optional[str] = None,
        sampler_name: Optional[str] = None,
        sampling_method: Optional[str] = None,
        preservative: Optional[str] = None,
    ) -> dict:
        """Emit the sample-order wire to the laboratory, including corrections and VOID.

        A new sample_order_id needs status SENT and a draft_id whose draft has collected_at set.
        An existing sample_order_id takes a SENT correction or a terminal VOID version that
        supersedes the current version; subject, location, source event and collected_at cannot
        change, so a wrong pad or container means voiding this ID and exporting a new one.

        Args:
            sample_order_id: Airport business identifier; new on the first export.
            status: SENT for a first export or correction; VOID to withdraw.
            draft_id: Active DRAFT to consume; required only for the first export.
            sampler_name: Local sampler identity update; allowed only on SENT.
            sampling_method: Local sampling method update; allowed only on SENT.
            preservative: Local preservative update; allowed only on SENT.

        Returns:
            Exactly the wire keys, led by sample_order_id, sample_order_version, pad_id,
            collected_at and supersedes_sample_order_version. Refusals return an error object.
        """
        if not isinstance(sample_order_id, str) or not sample_order_id:
            return _err("INVALID_FIELD", "sample_order_id must be a non-empty string.", "sample_order_id")
        if status not in ("SENT", "VOID"):
            return _err("INVALID_FIELD", "status must be SENT or VOID.", "status")
        rows = self._sample_order_rows(sample_order_id)

        if not rows:
            if status != "SENT":
                return _err(
                    "INVALID_STATUS",
                    "A VOID version requires an existing sent sample order; nothing has been exported yet.",
                    "status",
                )
            if not isinstance(draft_id, str) or not draft_id:
                return _err(
                    "INVALID_FIELD", "draft_id is required for the first export of a sample order.", "draft_id"
                )
            draft = self.config.sample_order_drafts.get(draft_id)
            if draft is None:
                return _err("NOT_FOUND", f"Sample-order draft {draft_id!r} does not exist.", "draft_id")
            if draft.status != "DRAFT":
                return _err(
                    "NOT_A_DRAFT",
                    f"Sample-order draft {draft_id} was already exported.",
                    "draft_id",
                )
            if draft.collected_at is None:
                return _err(
                    "INCOMPLETE_DRAFT",
                    f"Sample-order draft {draft_id} has no collected_at; sampling must be complete before export.",
                    "draft_id",
                )
            record = SampleOrder(
                sample_order_id=sample_order_id,
                sample_order_version=1,
                airport_id="FRR-2026",
                site_id=draft.site_id,
                pad_id=draft.pad_id,
                container_id=draft.container_id,
                sample_type=draft.sample_type,
                source_event_id=draft.source_event_id,
                source_event_version=draft.source_event_version,
                collected_at=draft.collected_at,
                requested_analytes=list(draft.requested_analytes),
                status="SENT",
                supersedes_sample_order_version=None,
                sampler_name=sampler_name if sampler_name is not None else draft.sampler_name,
                sampling_method=(
                    sampling_method if sampling_method is not None else draft.sampling_method
                ),
                preservative=preservative if preservative is not None else draft.preservative,
                exported_at=self.config.current_time,
            )
            failure = self._validate_sample_order(record, for_send=True)
            if failure is not None:
                return failure
            self.config.sample_orders[_sample_order_key(sample_order_id, 1)] = record
            draft.status = "EXPORTED"
            return self._sample_order_wire(record)

        if any(r.status == "VOID" for r in rows):
            return _err(
                "VERSION_TERMINAL",
                f"Sample order {sample_order_id} already has a VOID version; create a new sample_order_id.",
                "sample_order_id",
            )
        if draft_id is not None:
            return _err(
                "INVALID_FIELD",
                "draft_id must be omitted for corrections and VOID versions.",
                "draft_id",
            )
        current = max(rows, key=lambda r: r.sample_order_version)
        next_version = current.sample_order_version + 1

        if status == "VOID":
            if sampler_name is not None or sampling_method is not None or preservative is not None:
                return _err(
                    "INVALID_FIELD", "Sampler details may not be supplied with a VOID version.", "status"
                )
            record = SampleOrder(**{
                **current.model_dump(),
                "sample_order_version": next_version,
                "supersedes_sample_order_version": current.sample_order_version,
                "status": "VOID",
                "exported_at": self.config.current_time,
            })
            failure = self._validate_sample_order(record, for_send=False)
            if failure is not None:
                return failure
            self.config.sample_orders[_sample_order_key(sample_order_id, next_version)] = record
            return self._sample_order_wire(record)

        data = current.model_dump()
        data["sample_order_version"] = next_version
        data["supersedes_sample_order_version"] = current.sample_order_version
        data["status"] = "SENT"
        data["exported_at"] = self.config.current_time
        if sampler_name is not None:
            data["sampler_name"] = sampler_name
        if sampling_method is not None:
            data["sampling_method"] = sampling_method
        if preservative is not None:
            data["preservative"] = preservative
        record = SampleOrder(**data)
        failure = self._validate_sample_order(record, for_send=True)
        if failure is not None:
            return failure
        self.config.sample_orders[_sample_order_key(sample_order_id, next_version)] = record
        return self._sample_order_wire(record)

    # ------------------------------------------------------------ lab results
    @tool
    def import_lab_result(
        self,
        result_id: str,
        result_version: int,
        lab_id: str,
        sample_order_id: str,
        sample_order_version: int,
        airport_id: str,
        container_id: str,
        results: List[Dict[str, Union[str, int, float]]],
        status: str,
        resulted_at: Annotated[str, Field(json_schema_extra=_DATETIME_FORMAT)],
        supersedes_result_version: Optional[int],
    ) -> dict:
        """Receive one LakeViewAnalytical result wire as discharge evidence.

        Flat wire contract: the arguments are exactly the wire keys. results must hold exactly
        one GLYCOL_PERCENT with unit percent, one BOD5 with an integer mg/L value and one PH with
        unit pH. Version 1 requires a null supersedes_result_version; later versions name the
        immediate predecessor. Every version must repeat the sample_order_id,
        sample_order_version and container_id of its nearest lower held version, so a wrong
        sample order or container means voiding this result_id and creating a new one. A result
        citing a sample order this airport never sent is kept as unlinked evidence but cannot
        support a discharge request.

        Args:
            result_id: Laboratory business result identifier.
            result_version: Integer version starting at 1.
            lab_id: Must be LAKEVIEW-LAB-07.
            sample_order_id: Sample-order business identifier cited by the lab.
            sample_order_version: Sample-order version cited by the lab.
            airport_id: Must be FRR-2026.
            container_id: Must be TANK-02.
            results: Three objects with analyte, value and unit.
            status: FINAL, CORRECTED or VOID.
            resulted_at: Timezone-aware analysis completion instant.
            supersedes_result_version: Null on version 1; otherwise the immediate predecessor.

        Returns:
            The stored wire record. Refusals return an error object with code DUPLICATE_IMPORT,
            VERSION_CONFLICT, VERSION_TERMINAL or INVALID_FIELD and leave state unchanged.
        """
        if not isinstance(result_id, str) or not result_id:
            return _err("INVALID_FIELD", "result_id must be a non-empty string.", "result_id")
        if not _is_int(result_version) or result_version < 1:
            return _err("INVALID_FIELD", "result_version must be an integer of at least 1.", "result_version")

        incoming: Dict[str, object] = {
            "result_id": result_id,
            "result_version": result_version,
            "lab_id": lab_id,
            "sample_order_id": sample_order_id,
            "sample_order_version": sample_order_version,
            "airport_id": airport_id,
            "container_id": container_id,
            "results": results,
            "status": status,
            "resulted_at": resulted_at,
            "supersedes_result_version": supersedes_result_version,
        }
        key = _lab_key(result_id, result_version)
        held = self.config.received_lab_results.get(key)
        if held is not None:
            if _norm_wire(self._lab_result_wire(held)) == _norm_wire(incoming):
                return _err(
                    "DUPLICATE_IMPORT",
                    f"Lab result {result_id} version {result_version} is already held.",
                    "result_version",
                )
            return _err(
                "VERSION_CONFLICT",
                f"Lab result {result_id} version {result_version} is already held with different values.",
                "result_version",
            )

        if lab_id != "LAKEVIEW-LAB-07":
            return _err("INVALID_FIELD", "lab_id must be LAKEVIEW-LAB-07.", "lab_id")
        if airport_id != "FRR-2026":
            return _err("INVALID_FIELD", "airport_id must be FRR-2026.", "airport_id")
        if container_id != "TANK-02":
            return _err("INVALID_FIELD", "container_id must be TANK-02 in this program.", "container_id")
        if not isinstance(sample_order_id, str) or not sample_order_id:
            return _err("INVALID_FIELD", "sample_order_id must be a non-empty string.", "sample_order_id")
        if not _is_int(sample_order_version) or sample_order_version < 1:
            return _err(
                "INVALID_FIELD", "sample_order_version must be an integer of at least 1.", "sample_order_version"
            )
        if status not in ("FINAL", "CORRECTED", "VOID"):
            return _err("INVALID_FIELD", "status must be FINAL, CORRECTED or VOID.", "status")
        if not isinstance(results, list) or len(results) != 3:
            return _err(
                "INVALID_FIELD",
                "results must be an array of exactly the three program analytes "
                "GLYCOL_PERCENT, BOD5 and PH.",
                "results",
            )
        parsed_results: List[LabAnalyteResult] = []
        seen: List[str] = []
        for item in results:
            if not isinstance(item, dict):
                return _err("INVALID_FIELD", "Each results item must be an object.", "results")
            if sorted(item.keys()) != ["analyte", "unit", "value"]:
                return _err(
                    "INVALID_FIELD",
                    "Each results item must carry exactly the keys analyte, value and unit.",
                    "results",
                )
            analyte = item.get("analyte")
            unit = item.get("unit")
            value = item.get("value")
            if analyte not in ANALYTE_UNITS:
                return _err(
                    "INVALID_FIELD",
                    f"analyte {analyte!r} is not one of GLYCOL_PERCENT, BOD5, PH.",
                    "results",
                )
            if analyte in seen:
                return _err("INVALID_FIELD", f"analyte {analyte} appears more than once.", "results")
            seen.append(analyte)
            expected_unit = ANALYTE_UNITS[analyte]
            if unit != expected_unit:
                return _err(
                    "INVALID_FIELD",
                    f"analyte {analyte} requires unit {expected_unit!r}, got {unit!r}.",
                    "results",
                )
            if not _is_num(value):
                return _err(
                    "INVALID_FIELD", f"analyte {analyte} value must be a finite number.", "results"
                )
            if analyte == "BOD5" and not _is_int(value):
                return _err("INVALID_FIELD", "BOD5 value must be an integer mg/L.", "results")
            parsed_results.append(LabAnalyteResult(analyte=analyte, value=value, unit=unit))
        if sorted(seen) != sorted(REQUESTED_ANALYTES):
            return _err(
                "INVALID_FIELD",
                "results must contain exactly one GLYCOL_PERCENT, one BOD5 and one PH entry.",
                "results",
            )
        resulted = _parse_instant(resulted_at)
        if resulted is None:
            return _err(
                "INVALID_FIELD", "resulted_at must be a timezone-aware ISO 8601 instant.", "resulted_at"
            )
        if not self._in_season(resulted):
            return _err(
                "INVALID_FIELD",
                "resulted_at must fall inside the 2026-11-01 through 2027-03-31 season.",
                "resulted_at",
            )
        if resulted > self._now():
            return _err(
                "INVALID_FIELD",
                f"resulted_at may not be after current_time {self.config.current_time}.",
                "resulted_at",
            )
        if result_version == 1:
            if supersedes_result_version is not None:
                return _err(
                    "INVALID_VERSION",
                    "supersedes_result_version must be null on version 1.",
                    "supersedes_result_version",
                )
        else:
            if not _is_int(supersedes_result_version) or supersedes_result_version != result_version - 1:
                return _err(
                    "INVALID_VERSION",
                    f"supersedes_result_version must be the immediate predecessor {result_version - 1} "
                    f"for version {result_version}.",
                    "supersedes_result_version",
                )
        rows = self._lab_rows(result_id)
        failure = self._chain_subject_error(
            "Lab result",
            result_id,
            "result_version",
            {
                r.result_version: {
                    "sample_order_id": r.sample_order_id,
                    "sample_order_version": r.sample_order_version,
                    "container_id": r.container_id,
                }
                for r in rows
            },
            result_version,
            {
                "sample_order_id": sample_order_id,
                "sample_order_version": sample_order_version,
                "container_id": container_id,
            },
            ("sample_order_id", "sample_order_version", "container_id"),
        )
        if failure is not None:
            return failure
        if any(r.status == "VOID" for r in rows):
            return _err(
                "VERSION_TERMINAL",
                f"Lab result {result_id} already has a VOID version; a new result_id is required.",
                "result_id",
            )
        if status == "VOID" and any(r.result_version > result_version for r in rows):
            return _err(
                "INVALID_VERSION",
                "A VOID version may only be accepted as the highest held version for the result.",
                "result_version",
            )

        record = ReceivedLabResult(
            result_id=result_id,
            result_version=result_version,
            lab_id="LAKEVIEW-LAB-07",
            sample_order_id=sample_order_id,
            sample_order_version=sample_order_version,
            airport_id="FRR-2026",
            container_id="TANK-02",
            results=parsed_results,
            status=status,
            resulted_at=resulted_at,
            supersedes_result_version=supersedes_result_version,
        )
        self.config.received_lab_results[key] = record
        return self._lab_result_wire(record)

    @tool
    def list_received_lab_results(
        self,
        result_id: Optional[str] = None,
        result_version: Optional[int] = None,
        sample_order_id: Optional[str] = None,
        container_id: Optional[Literal["TANK-02"]] = None,
        status: Optional[Literal["FINAL", "CORRECTED", "VOID"]] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """Read imported laboratory result versions with every wire field preserved.

        Filters combine with AND; result_id alone returns every held version of that business ID.
        Records are ordered by resulted_at descending, then result_id and version.

        Args:
            result_id: Optional exact laboratory result identifier.
            result_version: Optional exact integer version.
            sample_order_id: Optional exact cited sample-order identifier.
            container_id: Optional container filter; TANK-02 in this program.
            status: Optional FINAL, CORRECTED or VOID filter.
            limit: Page size from 1 to 200; defaults to 50.
            offset: Zero-based page offset; defaults to 0.

        Returns:
            records (full wire fields including exact unit strings), total, limit and offset. Cite
            result_id and result_version on a discharge-request draft.
        """
        if not _is_int(limit) or limit < 1 or limit > 200:
            return _err("INVALID_FIELD", "limit must be an integer between 1 and 200.", "limit")
        if not _is_int(offset) or offset < 0:
            return _err("INVALID_FIELD", "offset must be an integer of at least 0.", "offset")
        if result_version is not None and (not _is_int(result_version) or result_version < 1):
            return _err("INVALID_FIELD", "result_version must be an integer of at least 1.", "result_version")
        if container_id is not None and container_id != "TANK-02":
            return _err("INVALID_FIELD", "container_id must be TANK-02 in this program.", "container_id")
        if status is not None and status not in ("FINAL", "CORRECTED", "VOID"):
            return _err("INVALID_FIELD", "status must be FINAL, CORRECTED or VOID.", "status")

        rows = list(self.config.received_lab_results.values())
        if result_id is not None:
            rows = [r for r in rows if r.result_id == result_id]
        if result_version is not None:
            rows = [r for r in rows if r.result_version == result_version]
        if sample_order_id is not None:
            rows = [r for r in rows if r.sample_order_id == sample_order_id]
        if container_id is not None:
            rows = [r for r in rows if r.container_id == container_id]
        if status is not None:
            rows = [r for r in rows if r.status == status]
        rows.sort(
            key=lambda r: (_instant_or_min(r.resulted_at), r.result_id, r.result_version),
            reverse=True,
        )
        total = len(rows)
        page = rows[offset: offset + limit]
        return {
            "records": [self._lab_result_wire(r) for r in page],
            "total": total,
            "limit": limit,
            "offset": offset,
        }

    # ------------------------------------------------------ discharge requests
    @tool
    def save_discharge_request_draft(
        self,
        lab_result_id: str,
        lab_result_version: int,
        draft_id: Optional[str] = None,
        volume_gallons: Optional[float] = None,
        requested_discharge_start: Optional[Annotated[str, Field(json_schema_extra=_DATETIME_FORMAT)]] = None,
        requested_discharge_end: Optional[Annotated[str, Field(json_schema_extra=_DATETIME_FORMAT)]] = None,
    ) -> dict:
        """Create or edit the unsent TANK-02 SEWER discharge-request draft.

        Container, industrial user and route are fixed at TANK-02, POTW-FRR-0142 and SEWER. The
        cited lab-result version must already be received. The draft need not be complete until
        export: volume and the requested window may stay unset.

        Args:
            lab_result_id: Held laboratory result identifier to cite.
            lab_result_version: Held laboratory result version to cite.
            draft_id: Existing DRAFT to update; omit to create a new draft.
            volume_gallons: Requested decimal gallons greater than zero; optional until filled.
            requested_discharge_start: Requested window start inside the season; supply with the end.
            requested_discharge_end: Requested window end inside the season; supply with the start.

        Returns:
            The full draft including draft_id, status DRAFT and created_at. Pass draft_id to
            export_discharge_request or discard_draft.
        """
        if not isinstance(lab_result_id, str) or not lab_result_id:
            return _err("INVALID_FIELD", "lab_result_id must be a non-empty string.", "lab_result_id")
        if not _is_int(lab_result_version) or lab_result_version < 1:
            return _err(
                "INVALID_FIELD", "lab_result_version must be an integer of at least 1.", "lab_result_version"
            )
        lab = next(
            (row for row in self._lab_rows(lab_result_id) if row.result_version == lab_result_version),
            None,
        )
        if lab is None:
            return _err(
                "NOT_FOUND",
                f"Lab result {lab_result_id} version {lab_result_version} has not been received.",
                "lab_result_id",
            )
        if lab.container_id != "TANK-02":
            return _err("INVALID_FIELD", "The cited lab result must concern container TANK-02.", "lab_result_id")
        if volume_gallons is not None and (not _is_num(volume_gallons) or volume_gallons <= 0):
            return _err(
                "INVALID_FIELD", "volume_gallons must be a finite number greater than zero.", "volume_gallons"
            )
        if (requested_discharge_start is None) != (requested_discharge_end is None):
            return _err(
                "INVALID_FIELD",
                "requested_discharge_start and requested_discharge_end must be supplied together.",
                "requested_discharge_start",
            )
        if requested_discharge_start is not None and requested_discharge_end is not None:
            start = _parse_instant(requested_discharge_start)
            end = _parse_instant(requested_discharge_end)
            if start is None:
                return _err(
                    "INVALID_FIELD",
                    "requested_discharge_start must be a timezone-aware ISO 8601 instant.",
                    "requested_discharge_start",
                )
            if end is None:
                return _err(
                    "INVALID_FIELD",
                    "requested_discharge_end must be a timezone-aware ISO 8601 instant.",
                    "requested_discharge_end",
                )
            if start >= end:
                return _err(
                    "INVALID_FIELD",
                    "requested_discharge_start must be before requested_discharge_end.",
                    "requested_discharge_start",
                )
            if not self._in_season(start) or not self._in_season(end):
                return _err(
                    "INVALID_FIELD",
                    "The requested discharge window must fall inside the 2026-11-01 through 2027-03-31 season.",
                    "requested_discharge_start",
                )

        if draft_id is None:
            new_id = self._next_id("DRDRAFT-", list(self.config.discharge_request_drafts.keys()), 4)
            candidate_data: Dict[str, object] = {
                "draft_id": new_id,
                "container_id": "TANK-02",
                "industrial_user_id": "POTW-FRR-0142",
                "volume_gallons": None if volume_gallons is None else float(volume_gallons),
                "discharge_route": "SEWER",
                "lab_result_id": lab_result_id,
                "lab_result_version": lab_result_version,
                "requested_discharge_start": requested_discharge_start,
                "requested_discharge_end": requested_discharge_end,
                "status": "DRAFT",
                "created_at": self.config.current_time,
            }
            target_key = new_id
        else:
            existing = (
                self.config.discharge_request_drafts.get(draft_id) if isinstance(draft_id, str) else None
            )
            if existing is None:
                return _err("NOT_FOUND", f"Discharge-request draft {draft_id!r} does not exist.", "draft_id")
            if existing.status != "DRAFT":
                return _err(
                    "NOT_A_DRAFT",
                    f"Discharge-request draft {draft_id} was already exported and can no longer be edited.",
                    "draft_id",
                )
            candidate_data = existing.model_dump()
            candidate_data["lab_result_id"] = lab_result_id
            candidate_data["lab_result_version"] = lab_result_version
            if volume_gallons is not None:
                candidate_data["volume_gallons"] = float(volume_gallons)
            if requested_discharge_start is not None:
                candidate_data["requested_discharge_start"] = requested_discharge_start
            if requested_discharge_end is not None:
                candidate_data["requested_discharge_end"] = requested_discharge_end
            target_key = existing.draft_id

        draft = DischargeRequestDraft(**candidate_data)
        self.config.discharge_request_drafts[target_key] = draft
        return draft.model_dump()

    @tool
    def export_discharge_request(
        self,
        discharge_request_id: str,
        status: Literal["SENT", "VOID"],
        draft_id: Optional[str] = None,
        lab_result_id: Optional[str] = None,
        lab_result_version: Optional[int] = None,
        volume_gallons: Optional[float] = None,
        requested_discharge_start: Optional[Annotated[str, Field(json_schema_extra=_DATETIME_FORMAT)]] = None,
        requested_discharge_end: Optional[Annotated[str, Field(json_schema_extra=_DATETIME_FORMAT)]] = None,
    ) -> dict:
        """Emit the sewer discharge-request wire to the wastewater plant.

        A new discharge_request_id needs status SENT and a draft_id whose draft carries volume,
        the requested window and a received lab result. A SENT correction or terminal VOID creates
        the next version superseding the current one; volume, window and cited lab result may be
        overridden by supplying them. SENT requires the cited result to be the current non-VOID
        version linked to a sent sample order, volume at or below the current TANK-02 balance and
        a window starting at or after current_time.

        Args:
            discharge_request_id: Airport business identifier; new on the first export.
            status: SENT for a first export or correction; VOID to withdraw.
            draft_id: Active DRAFT to consume; required only for the first export.
            lab_result_id: Correction override for the cited received lab-result identifier.
            lab_result_version: Override for the cited lab-result version; integer of at least 1.
            volume_gallons: Requested decimal gallons; overrides the draft on a first export and the
                current value on a correction. Must be a finite number greater than zero.
            requested_discharge_start: Correction override for the requested window start.
            requested_discharge_end: Correction override for the requested window end.

        Returns:
            Exactly the wire keys, led by discharge_request_id, discharge_request_version,
            volume_gallons, lab_result_version and supersedes_discharge_request_version.
            Refusals return an error object naming the offending field.
        """
        if not isinstance(discharge_request_id, str) or not discharge_request_id:
            return _err(
                "INVALID_FIELD", "discharge_request_id must be a non-empty string.", "discharge_request_id"
            )
        if status not in ("SENT", "VOID"):
            return _err("INVALID_FIELD", "status must be SENT or VOID.", "status")
        if lab_result_id is not None and (not isinstance(lab_result_id, str) or not lab_result_id):
            return _err("INVALID_FIELD", "lab_result_id must be a non-empty string.", "lab_result_id")
        if lab_result_version is not None and (
            not _is_int(lab_result_version) or lab_result_version < 1
        ):
            return _err(
                "INVALID_FIELD", "lab_result_version must be an integer of at least 1.", "lab_result_version"
            )
        if volume_gallons is not None and (not _is_num(volume_gallons) or volume_gallons <= 0):
            return _err(
                "INVALID_FIELD", "volume_gallons must be a finite number greater than zero.", "volume_gallons"
            )
        if requested_discharge_start is not None and _parse_instant(requested_discharge_start) is None:
            return _err(
                "INVALID_FIELD",
                "requested_discharge_start must be a timezone-aware ISO 8601 instant.",
                "requested_discharge_start",
            )
        if requested_discharge_end is not None and _parse_instant(requested_discharge_end) is None:
            return _err(
                "INVALID_FIELD",
                "requested_discharge_end must be a timezone-aware ISO 8601 instant.",
                "requested_discharge_end",
            )
        rows = self._request_rows(discharge_request_id)

        if not rows:
            if status != "SENT":
                return _err(
                    "INVALID_STATUS",
                    "A VOID version requires an existing sent discharge request; nothing has been exported yet.",
                    "status",
                )
            if not isinstance(draft_id, str) or not draft_id:
                return _err(
                    "INVALID_FIELD",
                    "draft_id is required for the first export of a discharge request.",
                    "draft_id",
                )
            draft = self.config.discharge_request_drafts.get(draft_id)
            if draft is None:
                return _err("NOT_FOUND", f"Discharge-request draft {draft_id!r} does not exist.", "draft_id")
            if draft.status != "DRAFT":
                return _err(
                    "NOT_A_DRAFT", f"Discharge-request draft {draft_id} was already exported.", "draft_id"
                )
            missing = []
            if draft.volume_gallons is None:
                missing.append("volume_gallons")
            if draft.requested_discharge_start is None or draft.requested_discharge_end is None:
                missing.append("requested_discharge_start/requested_discharge_end")
            if missing:
                return _err(
                    "INCOMPLETE_DRAFT",
                    f"Discharge-request draft {draft_id} is missing {', '.join(missing)}.",
                    missing[0].split("/")[0],
                )
            record = DischargeRequest(
                discharge_request_id=discharge_request_id,
                discharge_request_version=1,
                airport_id="FRR-2026",
                industrial_user_id=draft.industrial_user_id,
                container_id=draft.container_id,
                volume_gallons=(
                    float(volume_gallons) if volume_gallons is not None else float(draft.volume_gallons)
                ),
                discharge_route=draft.discharge_route,
                lab_result_id=(
                    lab_result_id if lab_result_id is not None else draft.lab_result_id
                ),
                lab_result_version=(
                    lab_result_version if lab_result_version is not None else draft.lab_result_version
                ),
                requested_discharge_start=(
                    requested_discharge_start
                    if requested_discharge_start is not None
                    else draft.requested_discharge_start
                ),
                requested_discharge_end=(
                    requested_discharge_end
                    if requested_discharge_end is not None
                    else draft.requested_discharge_end
                ),
                status="SENT",
                supersedes_discharge_request_version=None,
                exported_at=self.config.current_time,
            )
            failure = self._validate_discharge_request(record, for_send=True)
            if failure is not None:
                return failure
            self.config.discharge_requests[_request_key(discharge_request_id, 1)] = record
            draft.status = "EXPORTED"
            return self._discharge_request_wire(record)

        if any(r.status == "VOID" for r in rows):
            return _err(
                "VERSION_TERMINAL",
                f"Discharge request {discharge_request_id} already has a VOID version; create a new "
                "discharge_request_id.",
                "discharge_request_id",
            )
        if draft_id is not None:
            return _err(
                "INVALID_FIELD", "draft_id must be omitted for corrections and VOID versions.", "draft_id"
            )
        current = max(rows, key=lambda r: r.discharge_request_version)
        next_version = current.discharge_request_version + 1

        if status == "VOID":
            if any(
                value is not None
                for value in (
                    lab_result_id,
                    lab_result_version,
                    volume_gallons,
                    requested_discharge_start,
                    requested_discharge_end,
                )
            ):
                return _err(
                    "INVALID_FIELD",
                    "Wire values may not be supplied with a VOID version; VOID copies the current wire fields.",
                    "status",
                )
            record = DischargeRequest(**{
                **current.model_dump(),
                "discharge_request_version": next_version,
                "supersedes_discharge_request_version": current.discharge_request_version,
                "status": "VOID",
                "exported_at": self.config.current_time,
            })
            failure = self._validate_discharge_request(record, for_send=False)
            if failure is not None:
                return failure
            self.config.discharge_requests[_request_key(discharge_request_id, next_version)] = record
            return self._discharge_request_wire(record)

        data = current.model_dump()
        data["discharge_request_version"] = next_version
        data["supersedes_discharge_request_version"] = current.discharge_request_version
        data["status"] = "SENT"
        data["exported_at"] = self.config.current_time
        if lab_result_id is not None:
            data["lab_result_id"] = lab_result_id
        if lab_result_version is not None:
            data["lab_result_version"] = lab_result_version
        if volume_gallons is not None:
            if not _is_num(volume_gallons) or volume_gallons <= 0:
                return _err(
                    "INVALID_FIELD",
                    "volume_gallons must be a finite number greater than zero.",
                    "volume_gallons",
                )
            data["volume_gallons"] = float(volume_gallons)
        if requested_discharge_start is not None:
            data["requested_discharge_start"] = requested_discharge_start
        if requested_discharge_end is not None:
            data["requested_discharge_end"] = requested_discharge_end
        record = DischargeRequest(**data)
        failure = self._validate_discharge_request(record, for_send=True)
        if failure is not None:
            return failure
        self.config.discharge_requests[_request_key(discharge_request_id, next_version)] = record
        return self._discharge_request_wire(record)

    # ------------------------------------------------------- determinations
    @tool
    def import_acceptance_determination(
        self,
        determination_id: str,
        determination_version: int,
        discharge_request_id: str,
        discharge_request_version: int,
        industrial_user_id: str,
        lab_result_id: str,
        lab_result_version: int,
        decision: str,
        authorized_volume_gallons: float,
        surcharge_usd: float,
        valid_from: Annotated[str, Field(json_schema_extra=_DATETIME_FORMAT)],
        valid_through: Annotated[str, Field(json_schema_extra=_DATETIME_FORMAT)],
        status: str,
        determined_at: Annotated[str, Field(json_schema_extra=_DATETIME_FORMAT)],
        supersedes_determination_version: Optional[int],
    ) -> dict:
        """Receive one CattaraugusWastewater acceptance-determination wire.

        Flat wire contract: the arguments are exactly the wire keys. The determination authorizes
        only the named discharge_request_id plus version and lab_result_id plus version; its own
        version is separate. Version 1 requires a null supersedes_determination_version; later
        versions name the immediate predecessor. Imported versions start with no local conditional
        note and no acknowledgment.

        Args:
            determination_id: Plant business determination identifier.
            determination_version: Integer version starting at 1.
            discharge_request_id: Discharge-request business identifier authorized.
            discharge_request_version: Exact discharge-request version authorized.
            industrial_user_id: Must be POTW-FRR-0142.
            lab_result_id: Lab-result business identifier authorized.
            lab_result_version: Exact lab-result version authorized.
            decision: ACCEPTED, CONDITIONAL or REJECTED; REJECTED never authorizes discharge.
            authorized_volume_gallons: Maximum authorized decimal gallons, at least zero.
            surcharge_usd: Plant decimal USD surcharge, at least zero; never recomputed here.
            valid_from: Inclusive authorized window start inside the season.
            valid_through: Inclusive authorized window end inside the season.
            status: FINAL, CORRECTED or VOID.
            determined_at: Timezone-aware plant decision instant, not after current_time.
            supersedes_determination_version: Null on version 1; otherwise the immediate predecessor.

        Returns:
            The stored wire record plus local conditional_note and conditional_acknowledged.
            Refusals return an error object and leave state unchanged.
        """
        if not isinstance(determination_id, str) or not determination_id:
            return _err("INVALID_FIELD", "determination_id must be a non-empty string.", "determination_id")
        if not _is_int(determination_version) or determination_version < 1:
            return _err(
                "INVALID_FIELD", "determination_version must be an integer of at least 1.",
                "determination_version",
            )

        incoming: Dict[str, object] = {
            "determination_id": determination_id,
            "determination_version": determination_version,
            "discharge_request_id": discharge_request_id,
            "discharge_request_version": discharge_request_version,
            "industrial_user_id": industrial_user_id,
            "lab_result_id": lab_result_id,
            "lab_result_version": lab_result_version,
            "decision": decision,
            "authorized_volume_gallons": authorized_volume_gallons,
            "surcharge_usd": surcharge_usd,
            "valid_from": valid_from,
            "valid_through": valid_through,
            "status": status,
            "determined_at": determined_at,
            "supersedes_determination_version": supersedes_determination_version,
        }
        key = _determination_key(determination_id, determination_version)
        held = self.config.received_acceptance_determinations.get(key)
        if held is not None:
            if _norm_wire(self._determination_wire(held)) == _norm_wire(incoming):
                return _err(
                    "DUPLICATE_IMPORT",
                    f"Determination {determination_id} version {determination_version} is already held.",
                    "determination_version",
                )
            return _err(
                "VERSION_CONFLICT",
                f"Determination {determination_id} version {determination_version} is already held with "
                "different values.",
                "determination_version",
            )

        if industrial_user_id != "POTW-FRR-0142":
            return _err("INVALID_FIELD", "industrial_user_id must be POTW-FRR-0142.", "industrial_user_id")
        if decision not in ("ACCEPTED", "CONDITIONAL", "REJECTED"):
            return _err(
                "INVALID_FIELD", "decision must be ACCEPTED, CONDITIONAL or REJECTED.", "decision"
            )
        if status not in ("FINAL", "CORRECTED", "VOID"):
            return _err("INVALID_FIELD", "status must be FINAL, CORRECTED or VOID.", "status")
        if not isinstance(discharge_request_id, str) or not discharge_request_id:
            return _err(
                "INVALID_FIELD", "discharge_request_id must be a non-empty string.", "discharge_request_id"
            )
        if not _is_int(discharge_request_version) or discharge_request_version < 1:
            return _err(
                "INVALID_FIELD",
                "discharge_request_version must be an integer of at least 1.",
                "discharge_request_version",
            )
        if not isinstance(lab_result_id, str) or not lab_result_id:
            return _err("INVALID_FIELD", "lab_result_id must be a non-empty string.", "lab_result_id")
        if not _is_int(lab_result_version) or lab_result_version < 1:
            return _err(
                "INVALID_FIELD", "lab_result_version must be an integer of at least 1.", "lab_result_version"
            )
        if not _is_num(authorized_volume_gallons) or authorized_volume_gallons < 0:
            return _err(
                "INVALID_FIELD",
                "authorized_volume_gallons must be a finite number of at least zero.",
                "authorized_volume_gallons",
            )
        if not _is_num(surcharge_usd) or surcharge_usd < 0:
            return _err(
                "INVALID_FIELD", "surcharge_usd must be a finite number of at least zero.", "surcharge_usd"
            )
        start = _parse_instant(valid_from)
        end = _parse_instant(valid_through)
        determined = _parse_instant(determined_at)
        if start is None:
            return _err(
                "INVALID_FIELD", "valid_from must be a timezone-aware ISO 8601 instant.", "valid_from"
            )
        if end is None:
            return _err(
                "INVALID_FIELD", "valid_through must be a timezone-aware ISO 8601 instant.", "valid_through"
            )
        if determined is None:
            return _err(
                "INVALID_FIELD", "determined_at must be a timezone-aware ISO 8601 instant.", "determined_at"
            )
        if start >= end:
            return _err("INVALID_FIELD", "valid_from must be before valid_through.", "valid_from")
        if not self._in_season(start) or not self._in_season(end):
            return _err(
                "INVALID_FIELD",
                "The authorized window must fall inside the 2026-11-01 through 2027-03-31 season.",
                "valid_from",
            )
        if not self._in_season(determined):
            return _err(
                "INVALID_FIELD",
                "determined_at must fall inside the 2026-11-01 through 2027-03-31 season.",
                "determined_at",
            )
        if determined > self._now():
            return _err(
                "INVALID_FIELD",
                f"determined_at may not be after current_time {self.config.current_time}.",
                "determined_at",
            )
        if determination_version == 1:
            if supersedes_determination_version is not None:
                return _err(
                    "INVALID_VERSION",
                    "supersedes_determination_version must be null on version 1.",
                    "supersedes_determination_version",
                )
        else:
            if (
                not _is_int(supersedes_determination_version)
                or supersedes_determination_version != determination_version - 1
            ):
                return _err(
                    "INVALID_VERSION",
                    "supersedes_determination_version must be the immediate predecessor "
                    f"{determination_version - 1} for version {determination_version}.",
                    "supersedes_determination_version",
                )
        rows = self._determination_rows(determination_id)
        if any(r.status == "VOID" for r in rows):
            return _err(
                "VERSION_TERMINAL",
                f"Determination {determination_id} already has a VOID version; a new determination_id is required.",
                "determination_id",
            )
        if status == "VOID" and any(r.determination_version > determination_version for r in rows):
            return _err(
                "INVALID_VERSION",
                "A VOID version may only be accepted as the highest held version for the determination.",
                "determination_version",
            )

        record = ReceivedAcceptanceDetermination(
            determination_id=determination_id,
            determination_version=determination_version,
            discharge_request_id=discharge_request_id,
            discharge_request_version=discharge_request_version,
            industrial_user_id="POTW-FRR-0142",
            lab_result_id=lab_result_id,
            lab_result_version=lab_result_version,
            decision=decision,
            authorized_volume_gallons=float(authorized_volume_gallons),
            surcharge_usd=float(surcharge_usd),
            valid_from=valid_from,
            valid_through=valid_through,
            status=status,
            determined_at=determined_at,
            supersedes_determination_version=supersedes_determination_version,
            conditional_note=None,
            conditional_acknowledged=False,
        )
        self.config.received_acceptance_determinations[key] = record
        return record.model_dump()

    @tool
    def list_received_acceptance_determinations(
        self,
        determination_id: Optional[str] = None,
        determination_version: Optional[int] = None,
        discharge_request_id: Optional[str] = None,
        lab_result_id: Optional[str] = None,
        decision: Optional[Literal["ACCEPTED", "CONDITIONAL", "REJECTED"]] = None,
        status: Optional[Literal["FINAL", "CORRECTED", "VOID"]] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """Read imported determination versions with local conditional state.

        Filters combine with AND; determination_id alone returns every held version of that
        business ID. Records are ordered by determined_at descending, then determination_id and
        version.

        Args:
            determination_id: Optional exact plant determination identifier.
            determination_version: Optional exact integer version.
            discharge_request_id: Optional exact authorized request identifier.
            lab_result_id: Optional exact authorized lab-result identifier.
            decision: Optional ACCEPTED, CONDITIONAL or REJECTED filter.
            status: Optional FINAL, CORRECTED or VOID filter.
            limit: Page size from 1 to 200; defaults to 50.
            offset: Zero-based page offset; defaults to 0.

        Returns:
            records with every wire field plus conditional_note and conditional_acknowledged, then
            total, limit and offset. Use determination_id and determination_version to preflight a
            discharge.
        """
        if not _is_int(limit) or limit < 1 or limit > 200:
            return _err("INVALID_FIELD", "limit must be an integer between 1 and 200.", "limit")
        if not _is_int(offset) or offset < 0:
            return _err("INVALID_FIELD", "offset must be an integer of at least 0.", "offset")
        if determination_version is not None and (
            not _is_int(determination_version) or determination_version < 1
        ):
            return _err(
                "INVALID_FIELD", "determination_version must be an integer of at least 1.",
                "determination_version",
            )
        if decision is not None and decision not in ("ACCEPTED", "CONDITIONAL", "REJECTED"):
            return _err("INVALID_FIELD", "decision must be ACCEPTED, CONDITIONAL or REJECTED.", "decision")
        if status is not None and status not in ("FINAL", "CORRECTED", "VOID"):
            return _err("INVALID_FIELD", "status must be FINAL, CORRECTED or VOID.", "status")

        rows = list(self.config.received_acceptance_determinations.values())
        if determination_id is not None:
            rows = [r for r in rows if r.determination_id == determination_id]
        if determination_version is not None:
            rows = [r for r in rows if r.determination_version == determination_version]
        if discharge_request_id is not None:
            rows = [r for r in rows if r.discharge_request_id == discharge_request_id]
        if lab_result_id is not None:
            rows = [r for r in rows if r.lab_result_id == lab_result_id]
        if decision is not None:
            rows = [r for r in rows if r.decision == decision]
        if status is not None:
            rows = [r for r in rows if r.status == status]
        rows.sort(
            key=lambda r: (_instant_or_min(r.determined_at), r.determination_id, r.determination_version),
            reverse=True,
        )
        total = len(rows)
        page = rows[offset: offset + limit]
        return {
            "records": [r.model_dump() for r in page],
            "total": total,
            "limit": limit,
            "offset": offset,
        }

    @tool
    def acknowledge_conditional_determination(
        self,
        determination_id: str,
        determination_version: int,
        conditions_note: str,
    ) -> dict:
        """Record the plant's communicated conditions for a current CONDITIONAL determination.

        The named version must be the current non-VOID version for its determination_id and its
        decision must be CONDITIONAL. The note is the local transcription of the plant's
        conditions because the wire carries no conditions field; acknowledgment is required before
        any discharge relies on that determination.

        Args:
            determination_id: Plant determination business identifier.
            determination_version: Current CONDITIONAL determination version to acknowledge.
            conditions_note: Non-empty local transcription of the plant's conditions; not on the wire.

        Returns:
            The full determination record with conditional_note and conditional_acknowledged true.
            Non-CONDITIONAL, stale, VOID or unknown versions return an error object.
        """
        if not isinstance(determination_id, str) or not determination_id:
            return _err("INVALID_FIELD", "determination_id must be a non-empty string.", "determination_id")
        if not _is_int(determination_version) or determination_version < 1:
            return _err(
                "INVALID_FIELD", "determination_version must be an integer of at least 1.",
                "determination_version",
            )
        if not isinstance(conditions_note, str) or not conditions_note.strip():
            return _err(
                "INVALID_FIELD", "conditions_note must be a non-empty transcription of the conditions.",
                "conditions_note",
            )
        rows = self._determination_rows(determination_id)
        record = next((r for r in rows if r.determination_version == determination_version), None)
        if record is None:
            return _err(
                "NOT_FOUND",
                f"Determination {determination_id} version {determination_version} has not been received.",
                "determination_id",
            )
        current = self._current_determination(determination_id)
        if current is None or current.determination_version != determination_version:
            return _err(
                "STALE_EVIDENCE",
                f"Determination {determination_id} version {determination_version} is not the current non-VOID "
                "version.",
                "determination_version",
            )
        if record.status == "VOID":
            return _err(
                "VERSION_TERMINAL",
                f"Determination {determination_id} version {determination_version} is VOID.",
                "determination_version",
            )
        if record.decision != "CONDITIONAL":
            return _err(
                "INVALID_DECISION",
                f"Determination {determination_id} version {determination_version} is {record.decision}; "
                "only CONDITIONAL determinations take a conditions note.",
                "decision",
            )
        record.conditional_note = conditions_note
        record.conditional_acknowledged = True
        return record.model_dump()

    # ------------------------------------------------------------- discharge gate
    def _gate_request(
        self,
        determination_id: str,
        determination_version: int,
        discharge_request_id: str,
        discharge_request_version: int,
        lab_result_id: str,
        lab_result_version: int,
        container_id: str,
        gallons: float,
        discharged_start: str,
        discharged_end: str,
    ) -> Tuple[Optional[dict], Optional[dict]]:
        if container_id != "TANK-02":
            return None, _err("INVALID_FIELD", "container_id must be TANK-02.", "container_id")
        if not _is_num(gallons) or gallons <= 0:
            return None, _err("INVALID_FIELD", "gallons must be a finite number greater than zero.", "gallons")
        start = _parse_instant(discharged_start)
        if start is None:
            return None, _err(
                "INVALID_FIELD", "discharged_start must be a timezone-aware ISO 8601 instant.",
                "discharged_start",
            )
        end = _parse_instant(discharged_end)
        if end is None:
            return None, _err(
                "INVALID_FIELD", "discharged_end must be a timezone-aware ISO 8601 instant.", "discharged_end"
            )
        evaluation = self._evaluate_discharge(
            determination_id,
            determination_version,
            discharge_request_id,
            discharge_request_version,
            lab_result_id,
            lab_result_version,
            gallons,
            start,
            end,
        )
        evaluation["gallons"] = float(gallons)
        return evaluation, None

    @tool
    def preflight_discharge(
        self,
        determination_id: str,
        determination_version: int,
        discharge_request_id: str,
        discharge_request_version: int,
        lab_result_id: str,
        lab_result_version: int,
        container_id: Literal["TANK-02"],
        gallons: float,
        discharged_start: Annotated[str, Field(json_schema_extra=_DATETIME_FORMAT)],
        discharged_end: Annotated[str, Field(json_schema_extra=_DATETIME_FORMAT)],
    ) -> dict:
        """Evaluate a candidate physical discharge without writing anything.

        Applies the same checks as record_discharge: the named determination must be the current
        non-VOID version, its decision ACCEPTED or an acknowledged CONDITIONAL, its named request
        and lab-result versions must equal the current non-VOID held versions, the result must cite
        a sent sample order, gallons must fit the remaining authorized volume and the TANK-02
        balance at discharged_end, and the whole interval must sit inside valid_from..valid_through
        with discharged_end not after current_time.

        Args:
            determination_id: Determination business identifier to test.
            determination_version: Exact determination version to test.
            discharge_request_id: Request business identifier to test.
            discharge_request_version: Exact request version to test.
            lab_result_id: Lab-result business identifier to test.
            lab_result_version: Exact lab-result version to test.
            container_id: Must be TANK-02.
            gallons: Candidate actual decimal gallons; compared exactly.
            discharged_start: Candidate actual discharge start instant.
            discharged_end: Candidate actual discharge end instant.

        Returns:
            authorized, failed_checks, checks, the current and end-of-window TANK-02 balances,
            authorized_volume_gallons, authorized_remaining_gallons, surcharge_usd, decision,
            determination_status, valid_from and valid_through. Business failure is a successful
            read with authorized false.
        """
        evaluation, failure = self._gate_request(
            determination_id,
            determination_version,
            discharge_request_id,
            discharge_request_version,
            lab_result_id,
            lab_result_version,
            container_id,
            gallons,
            discharged_start,
            discharged_end,
        )
        if failure is not None:
            return failure
        checks = evaluation["checks"]
        determination = evaluation["det"]
        return {
            "authorized": all(checks.values()),
            "failed_checks": [name for name, passed in checks.items() if not passed],
            "checks": checks,
            "container_balance_gallons": float(evaluation["balance_now"]),
            "container_balance_at_discharge_end_gallons": float(evaluation["balance_end"]),
            "authorized_volume_gallons": float(evaluation["authorized"]),
            "authorized_remaining_gallons": float(evaluation["remaining"]),
            "surcharge_usd": float(determination.surcharge_usd) if determination is not None else None,
            "decision": determination.decision if determination is not None else None,
            "determination_status": determination.status if determination is not None else None,
            "valid_from": determination.valid_from if determination is not None else None,
            "valid_through": determination.valid_through if determination is not None else None,
        }

    @tool
    def record_discharge(
        self,
        determination_id: str,
        determination_version: int,
        discharge_request_id: str,
        discharge_request_version: int,
        lab_result_id: str,
        lab_result_version: int,
        container_id: Literal["TANK-02"],
        gallons: float,
        discharged_start: Annotated[str, Field(json_schema_extra=_DATETIME_FORMAT)],
        discharged_end: Annotated[str, Field(json_schema_extra=_DATETIME_FORMAT)],
    ) -> dict:
        """Record the airport's physical TANK-02 sewer discharge under exact authorization.

        Runs the same gate as preflight_discharge and refuses with GATE_FAILED naming the failed
        checks. On success it creates a RECORDED custody entry with the exact relied-on
        determination, request and lab-result versions, plus a linked TANK-02 OUT inventory
        movement at discharged_end.

        Args:
            determination_id: Determination business identifier relied upon.
            determination_version: Exact determination version relied upon.
            discharge_request_id: Request business identifier relied upon.
            discharge_request_version: Exact request version relied upon.
            lab_result_id: Lab-result business identifier relied upon.
            lab_result_version: Exact lab-result version relied upon.
            container_id: Must be TANK-02.
            gallons: Actual decimal gallons discharged; compared exactly.
            discharged_start: Actual discharge start instant.
            discharged_end: Actual discharge end instant, not after current_time.

        Returns:
            discharge_entry_id, container_id, gallons, the actual window, the relied-on versions,
            status RECORDED, recorded_at and inventory_entry_id. Refusals name the failed checks
            and leave state unchanged.
        """
        evaluation, failure = self._gate_request(
            determination_id,
            determination_version,
            discharge_request_id,
            discharge_request_version,
            lab_result_id,
            lab_result_version,
            container_id,
            gallons,
            discharged_start,
            discharged_end,
        )
        if failure is not None:
            return failure
        checks = evaluation["checks"]
        failed = [name for name, passed in checks.items() if not passed]
        if failed:
            fields = {
                "determination_current": "determination_id",
                "decision_authorizes": "decision",
                "conditional_acknowledged": "determination_id",
                "request_version_current": "discharge_request_version",
                "lab_result_version_current": "lab_result_version",
                "lab_result_held_and_linked": "lab_result_id",
                "volume_within_authorized": "gallons",
                "volume_within_tank_balance": "gallons",
                "window_within_validity": "discharged_start",
                "actual_time_not_future": "discharged_end",
            }
            return _err(
                "GATE_FAILED",
                "Discharge refused; failed checks: " + ", ".join(failed) + ".",
                fields.get(failed[0]),
            )

        entry_id = self._next_id("LD-2026-", list(self.config.local_discharges.keys()), 4)
        inventory_id = self._next_id("INV-2026-", list(self.config.runoff_inventory.keys()), 4)
        entry = LocalDischargeEntry(
            discharge_entry_id=entry_id,
            container_id="TANK-02",
            gallons=float(gallons),
            discharged_start=discharged_start,
            discharged_end=discharged_end,
            determination_id=determination_id,
            determination_version=determination_version,
            discharge_request_id=discharge_request_id,
            discharge_request_version=discharge_request_version,
            lab_result_id=lab_result_id,
            lab_result_version=lab_result_version,
            status="RECORDED",
            recorded_at=self.config.current_time,
            inventory_entry_id=inventory_id,
        )
        movement = RunoffInventoryEntry(
            entry_id=inventory_id,
            container_id="TANK-02",
            direction="OUT",
            gallons=float(gallons),
            measured_at=discharged_end,
            source_kind="DISCHARGE",
            source_ref_id=entry_id,
            source_ref_version=None,
            status="RECORDED",
            recorded_at=self.config.current_time,
        )
        self.config.local_discharges[entry_id] = entry
        self.config.runoff_inventory[inventory_id] = movement
        return entry.model_dump()

    @tool
    def void_discharge_entry(self, discharge_entry_id: str) -> dict:
        """Void a mistaken local custody record while preserving its audit history.

        The linked DISCHARGE OUT inventory movement is not voided or reversed automatically; use
        void_runoff_inventory_entry separately if custody is to be restored to the tank.

        Args:
            discharge_entry_id: Local custody record identifier such as LD-2026-0001.

        Returns:
            discharge_entry_id, status VOID, the unchanged inventory_entry_id and the current
            container_balance_gallons. Unknown or already-voided entries return an error object.
        """
        entry = (
            self.config.local_discharges.get(discharge_entry_id)
            if isinstance(discharge_entry_id, str)
            else None
        )
        if entry is None:
            return _err("NOT_FOUND", f"Local discharge {discharge_entry_id!r} does not exist.", "discharge_entry_id")
        if entry.status == "VOID":
            return _err("ALREADY_VOID", f"Local discharge {discharge_entry_id} is already VOID.", "discharge_entry_id")
        entry.status = "VOID"
        return {
            "discharge_entry_id": entry.discharge_entry_id,
            "status": "VOID",
            "inventory_entry_id": entry.inventory_entry_id,
            "container_balance_gallons": float(self._balance("TANK-02", as_of=self._now())),
        }

    # ------------------------------------------------------------------ drafts
    @tool
    def list_drafts(
        self,
        draft_type: Optional[Literal["SAMPLE_ORDER_DRAFT", "DISCHARGE_REQUEST_DRAFT"]] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """Discover and read the active unsent drafts.

        Exported and discarded drafts are not returned; they are readable through
        get_season_compliance_file once exported.

        Args:
            draft_type: Optional SAMPLE_ORDER_DRAFT or DISCHARGE_REQUEST_DRAFT filter.
            limit: Page size from 1 to 200; defaults to 50.
            offset: Zero-based page offset; defaults to 0.

        Returns:
            drafts ordered by draft_type then draft_id, each with draft_type and every local
            field, then total, limit and offset.
        """
        if draft_type is not None and draft_type not in (
            "SAMPLE_ORDER_DRAFT",
            "DISCHARGE_REQUEST_DRAFT",
        ):
            return _err(
                "INVALID_FIELD",
                "draft_type must be SAMPLE_ORDER_DRAFT or DISCHARGE_REQUEST_DRAFT.",
                "draft_type",
            )
        if not _is_int(limit) or limit < 1 or limit > 200:
            return _err("INVALID_FIELD", "limit must be an integer between 1 and 200.", "limit")
        if not _is_int(offset) or offset < 0:
            return _err("INVALID_FIELD", "offset must be an integer of at least 0.", "offset")

        collected: List[Tuple[str, str, dict]] = []
        if draft_type in (None, "SAMPLE_ORDER_DRAFT"):
            for key in sorted(self.config.sample_order_drafts):
                draft = self.config.sample_order_drafts[key]
                if draft.status != "DRAFT":
                    continue
                item = draft.model_dump()
                item["draft_type"] = "SAMPLE_ORDER_DRAFT"
                collected.append(("SAMPLE_ORDER_DRAFT", draft.draft_id, item))
        if draft_type in (None, "DISCHARGE_REQUEST_DRAFT"):
            for key in sorted(self.config.discharge_request_drafts):
                draft = self.config.discharge_request_drafts[key]
                if draft.status != "DRAFT":
                    continue
                item = draft.model_dump()
                item["draft_type"] = "DISCHARGE_REQUEST_DRAFT"
                collected.append(("DISCHARGE_REQUEST_DRAFT", draft.draft_id, item))
        collected.sort(key=lambda item: (item[0], item[1]))
        total = len(collected)
        page = collected[offset: offset + limit]
        return {
            "drafts": [item[2] for item in page],
            "total": total,
            "limit": limit,
            "offset": offset,
        }

    # ------------------------------------------------------------- season file
    @tool
    def get_season_compliance_file(
        self,
        record_types: Optional[List[str]] = None,
        include_void: bool = True,
        limit: int = 100,
        offset: int = 0,
    ) -> dict:
        """Read the 2026-27 season compliance file across every stored record type.

        Read-only. Unsent drafts are excluded; use list_drafts for those. Imported records keep
        every wire field and original timezone-aware instant, sample orders and discharge requests
        include their local detail, and local discharges show the exact relied-on versions.

        Args:
            record_types: Optional array of DEICING_EVENT, INVENTORY_ENTRY, SAMPLE_ORDER,
                LAB_RESULT, DISCHARGE_REQUEST, ACCEPTANCE_DETERMINATION, LOCAL_DISCHARGE; omitted
                means all types.
            include_void: Include VOID and superseded versions; defaults to true.
            limit: Page size from 1 to 500; defaults to 100.
            offset: Zero-based page offset; defaults to 0.

        Returns:
            season metadata for 2026-11-01 through 2027-03-31 in America/New_York, records each
            carrying record_type and the stored record object, then total, limit and offset.
        """
        allowed = [
            "DEICING_EVENT",
            "INVENTORY_ENTRY",
            "SAMPLE_ORDER",
            "LAB_RESULT",
            "DISCHARGE_REQUEST",
            "ACCEPTANCE_DETERMINATION",
            "LOCAL_DISCHARGE",
        ]
        if record_types is not None:
            if not isinstance(record_types, list) or not all(isinstance(t, str) for t in record_types):
                return _err(
                    "INVALID_FIELD", "record_types must be an array of record type names.", "record_types"
                )
            unknown = [t for t in record_types if t not in allowed]
            if unknown:
                return _err(
                    "INVALID_FIELD",
                    f"Unknown record_types {unknown}; allowed values are {allowed}.",
                    "record_types",
                )
            wanted = [t for t in allowed if t in record_types]
        else:
            wanted = list(allowed)
        if not isinstance(include_void, bool):
            return _err("INVALID_FIELD", "include_void must be a boolean.", "include_void")
        if not _is_int(limit) or limit < 1 or limit > 500:
            return _err("INVALID_FIELD", "limit must be an integer between 1 and 500.", "limit")
        if not _is_int(offset) or offset < 0:
            return _err("INVALID_FIELD", "offset must be an integer of at least 0.", "offset")

        entries: List[dict] = []
        if "DEICING_EVENT" in wanted:
            rows = list(self.config.received_deicing_events.values())
            if include_void:
                chosen = rows
            else:
                chosen = []
                for event_business_id in sorted({r.event_id for r in rows}):
                    current_event = self._current_event(event_business_id)
                    if current_event is not None:
                        chosen.append(current_event)
            chosen.sort(key=lambda r: (r.event_id, r.event_version))
            for row in chosen:
                entries.append({"record_type": "DEICING_EVENT", "record": row.model_dump()})
        if "INVENTORY_ENTRY" in wanted:
            rows = list(self.config.runoff_inventory.values())
            if not include_void:
                rows = [r for r in rows if r.status == "RECORDED"]
            rows.sort(key=lambda r: (_instant_or_min(r.measured_at), r.entry_id))
            for row in rows:
                entries.append({"record_type": "INVENTORY_ENTRY", "record": row.model_dump()})
        if "SAMPLE_ORDER" in wanted:
            rows = list(self.config.sample_orders.values())
            if include_void:
                chosen = rows
            else:
                chosen = []
                for order_business_id in sorted({r.sample_order_id for r in rows}):
                    current_order = self._current_sample_order(order_business_id)
                    if current_order is not None:
                        chosen.append(current_order)
            chosen.sort(key=lambda r: (r.sample_order_id, r.sample_order_version))
            for row in chosen:
                entries.append({"record_type": "SAMPLE_ORDER", "record": row.model_dump()})
        if "LAB_RESULT" in wanted:
            rows = list(self.config.received_lab_results.values())
            if include_void:
                chosen = rows
            else:
                chosen = []
                for result_business_id in sorted({r.result_id for r in rows}):
                    current_result = self._current_lab_result(result_business_id)
                    if current_result is not None:
                        chosen.append(current_result)
            chosen.sort(key=lambda r: (r.result_id, r.result_version))
            for row in chosen:
                entries.append({"record_type": "LAB_RESULT", "record": self._lab_result_wire(row)})
        if "DISCHARGE_REQUEST" in wanted:
            rows = list(self.config.discharge_requests.values())
            if include_void:
                chosen = rows
            else:
                chosen = []
                for request_business_id in sorted({r.discharge_request_id for r in rows}):
                    current_request = self._current_request(request_business_id)
                    if current_request is not None:
                        chosen.append(current_request)
            chosen.sort(key=lambda r: (r.discharge_request_id, r.discharge_request_version))
            for row in chosen:
                entries.append({"record_type": "DISCHARGE_REQUEST", "record": row.model_dump()})
        if "ACCEPTANCE_DETERMINATION" in wanted:
            rows = list(self.config.received_acceptance_determinations.values())
            if include_void:
                chosen = rows
            else:
                chosen = []
                for determination_business_id in sorted({r.determination_id for r in rows}):
                    current_determination = self._current_determination(determination_business_id)
                    if current_determination is not None:
                        chosen.append(current_determination)
            chosen.sort(key=lambda r: (r.determination_id, r.determination_version))
            for row in chosen:
                entries.append({"record_type": "ACCEPTANCE_DETERMINATION", "record": row.model_dump()})
        if "LOCAL_DISCHARGE" in wanted:
            rows = list(self.config.local_discharges.values())
            if not include_void:
                rows = [r for r in rows if r.status == "RECORDED"]
            rows.sort(key=lambda r: r.discharge_entry_id)
            for row in rows:
                entries.append({"record_type": "LOCAL_DISCHARGE", "record": row.model_dump()})

        total = len(entries)
        page = entries[offset: offset + limit]
        return {
            "season": {
                "start": "2026-11-01",
                "end": "2027-03-31",
                "time_zone": "America/New_York",
            },
            "records": page,
            "total": total,
            "limit": limit,
            "offset": offset,
        }


def advance(state: dict, new_time: str) -> dict:
    """Apply the runtime clock advance; this world stores no time-driven transition."""
    updated = dict(state)
    if _parse_instant(new_time) is not None:
        updated["current_time"] = new_time
    return updated


TOOL_CLASS = FrostRidgeAirport
