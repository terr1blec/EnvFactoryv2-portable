"""CalendarGuard: chief-of-staff policy gate, clearance, calendar and briefing control surface.

Single-operator environment for Horizon Executive Mobility & Life Concierge. Peer facts are
mirrored read-only; CalendarGuard owns the budget/dietary policy gate, booking clearance,
the atomic calendar itinerary revisions, and client/assistant briefing dispatch.
"""

import hashlib
import json
import math
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal
from typing import Dict, List, Literal, Optional, Tuple, Union

from pydantic import BaseModel, Field, ValidationError

from src.utils.decorator import tool

try:  # Asia/Shanghai has no DST, so the fallback offset is identical to the named zone
    from zoneinfo import ZoneInfo

    _CST = ZoneInfo("Asia/Shanghai")
except Exception:  # pragma: no cover - tzdata missing
    _CST = timezone(timedelta(hours=8), "Asia/Shanghai")

TZ_NAME = "Asia/Shanghai"

FACT_SOURCE: Dict[str, str] = {
    "itinerary_manifest": "TransitStayHub",
    "dining_delivery": "LocalLifeBox",
    "preference_profile": "PrefMemoryHub",
    "geo_advisory": "GeoChronoEngine",
}
FACT_ORDER: List[str] = [
    "itinerary_manifest",
    "dining_delivery",
    "preference_profile",
    "geo_advisory",
]
SOURCE_SYSTEMS: List[str] = [
    "TransitStayHub",
    "LocalLifeBox",
    "PrefMemoryHub",
    "GeoChronoEngine",
]
BLOCK_CATEGORIES: List[str] = ["rail", "transfer", "checkin", "delivery", "dinner", "hotel"]
COST_CATEGORIES: List[str] = ["rail", "hotel", "dining", "delivery"]
CHECK_CODES: List[str] = [
    "BUDGET_CAP",
    "CURRENCY_UNIT",
    "EVIDENCE_COMPLETE",
    "DIETARY_SAFETY",
    "RAIL_CLASS_RULE",
    "HOTEL_RULE",
    "TIMING_FEASIBILITY",
    "DELIVERY_LEAD_TIME",
]

PayloadScalar = Union[str, int, float, bool, None]
PayloadObject = Dict[str, PayloadScalar]
PayloadValue = Union[str, int, float, bool, None, List[str], List[PayloadObject], PayloadObject]


# --------------------------------------------------------------------------------------
# refusals and small pure helpers
# --------------------------------------------------------------------------------------
class Refusal(Exception):
    """A controlled refusal that leaves the whole state unchanged."""

    def __init__(self, code: int, message: str, field: Optional[str] = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field

    def envelope(self) -> dict:
        error: Dict[str, object] = {"code": self.code, "message": self.message}
        if self.field:
            error["field"] = self.field
        return {"error": error}


def _require_str(value, field: str, code: int = 400) -> str:
    if not isinstance(value, str) or not value.strip():
        raise Refusal(code, f"{field} must be a non-empty string", field)
    return value


def _require_bool(value, field: str, code: int = 400) -> bool:
    if not isinstance(value, bool):
        raise Refusal(code, f"{field} must be a JSON boolean", field)
    return value


def _require_int(value, field: str, code: int = 400) -> int:
    if isinstance(value, bool):
        raise Refusal(code, f"{field} must be a JSON integer", field)
    if isinstance(value, int):
        return value
    if isinstance(value, float) and math.isfinite(value) and float(value).is_integer():
        return int(value)
    raise Refusal(code, f"{field} must be a JSON integer", field)


def _require_number(value, field: str, code: int = 400) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise Refusal(code, f"{field} must be a JSON number", field)
    result = float(value)
    if not math.isfinite(result):
        raise Refusal(code, f"{field} must be a finite number", field)
    return result


def _require_str_list(value, field: str, code: int = 400) -> List[str]:
    if not isinstance(value, list):
        raise Refusal(code, f"{field} must be an array of strings", field)
    out: List[str] = []
    for idx, item in enumerate(value):
        if not isinstance(item, str):
            raise Refusal(code, f"{field}[{idx}] must be a string", field)
        out.append(item)
    return out


def _parse_iso(value, field: str, code: int = 400) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise Refusal(code, f"{field} must be an ISO-8601 date-time string", field)
    text = value.strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        raise Refusal(code, f"{field} is not a valid ISO-8601 date-time", field)
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise Refusal(code, f"{field} must include a UTC offset such as +08:00", field)
    return parsed


def _check_amount(value, field: str, code: int = 400) -> float:
    amount = _require_number(value, field, code)
    if amount < 0:
        raise Refusal(code, f"{field} must not be negative", field)
    if amount > 1000000:
        raise Refusal(code, f"{field} must not exceed 1000000 CNY", field)
    decimal_value = Decimal(str(amount))
    if -decimal_value.as_tuple().exponent > 2:
        raise Refusal(code, f"{field} must use at most 2 decimal places (minor-unit precision)", field)
    return amount


def _minor(amount: float) -> int:
    """Exact integer minor units for an amount already validated to 2 decimal places."""
    return int((Decimal(str(amount)) * 100).to_integral_value())


def _as_amount(value: int) -> float:
    return round(value / 100.0, 2)


def _digest(obj) -> str:
    raw = json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str)
    return "sha256:" + hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _is_cst(value: datetime) -> bool:
    return value.utcoffset() == timedelta(hours=8)


def _fmt(value: datetime) -> str:
    return value.astimezone(_CST).isoformat(timespec="seconds")


def _local_date(value: datetime) -> str:
    return value.astimezone(_CST).date().isoformat()


def _ref_num(ref: str) -> int:
    tail = ref.rsplit("-", 1)[-1]
    return int(tail) if tail.isdigit() else 0


def _buffer_check(entries: List[dict], required_minutes: Optional[int]) -> dict:
    def find(category: str):
        for entry in entries:
            if entry["category"] == category:
                return entry
        return None

    rail = find("rail")
    transfer = find("transfer")
    checkin = find("checkin")
    missing = [
        category
        for category, entry in (("rail", rail), ("transfer", transfer), ("checkin", checkin))
        if entry is None
    ]
    result = {
        "required_minutes": required_minutes,
        "rail_block_index": rail["index"] if rail is not None else None,
        "transfer_block_index": transfer["index"] if transfer is not None else None,
        "checkin_block_index": checkin["index"] if checkin is not None else None,
        "actual_minutes": None,
        "status": "missing_blocks",
        "missing_categories": missing,
        "reasons": [],
    }
    if missing:
        return result
    actual = int(round((transfer["end"] - rail["end"]).total_seconds() / 60.0))
    reasons: List[str] = []
    if transfer["start"] != rail["end"]:
        reasons.append("transfer block must start at the rail arrival")
    if required_minutes is None:
        reasons.append("active geo_advisory transfer_minutes is unavailable")
    elif actual < int(required_minutes):
        reasons.append(
            f"transfer block covers {actual} minutes but {int(required_minutes)} are required"
        )
    if transfer["end"] > checkin["start"]:
        reasons.append("transfer must end at or before the check-in block starts")
    result["actual_minutes"] = actual
    result["status"] = "satisfied" if not reasons else "insufficient"
    result["reasons"] = reasons
    return result


def _overlaps(entries: List[dict]) -> List[dict]:
    conflicts: List[dict] = []
    for i in range(len(entries)):
        for j in range(i + 1, len(entries)):
            first, second = entries[i], entries[j]
            if first["transparency"] != "opaque" or second["transparency"] != "opaque":
                continue
            if first["start"] < second["end"] and second["start"] < first["end"]:
                conflicts.append(
                    {"block_a": _conflict_side(first), "block_b": _conflict_side(second)}
                )
    return conflicts


def _conflict_side(entry: dict) -> dict:
    return {
        "index": entry.get("index"),
        "block_ref": entry.get("block_ref"),
        "category": entry["category"],
        "start": _fmt(entry["start"]),
        "end": _fmt(entry["end"]),
    }


# --------------------------------------------------------------------------------------
# schema
# --------------------------------------------------------------------------------------
class CostLineInput(BaseModel):
    line_ref: str
    category: Literal["rail", "hotel", "dining", "delivery"]
    amount: float = Field(ge=0, le=1000000)
    currency: str
    status: Literal["confirmed"] = "confirmed"


class CostLine(BaseModel):
    line_ref: str
    category: Literal["rail", "hotel", "dining", "delivery"]
    amount: float = Field(ge=0, le=1000000)
    currency: str
    status: Literal["confirmed", "superseded"]
    source_system: str
    source_ref: str
    evidence_ref: str


class RailRule(BaseModel):
    rail_class: Optional[str] = None
    quiet_car: Optional[bool] = None
    seat_position: Optional[str] = None


class HotelRule(BaseModel):
    min_floor: Optional[int] = None
    max_distance_km: Optional[float] = None
    poi_ref: Optional[str] = None
    non_smoking: Optional[bool] = None


class EvidencePayload(BaseModel):
    # itinerary_manifest (TransitStayHub)
    rail_service: Optional[str] = None
    rail_class: Optional[str] = None
    quiet_car: Optional[bool] = None
    seat_position: Optional[str] = None
    rail_depart_at: Optional[str] = None
    rail_arrive_at: Optional[str] = None
    rail_from_ref: Optional[str] = None
    rail_to_ref: Optional[str] = None
    rail_from_name: Optional[str] = None
    rail_to_name: Optional[str] = None
    hotel_ref: Optional[str] = None
    hotel_name: Optional[str] = None
    hotel_non_smoking_floor: Optional[int] = None
    hotel_distance_km: Optional[float] = None
    manifest_status: Optional[str] = None
    # dining_delivery (LocalLifeBox)
    restaurant_ref: Optional[str] = None
    dinner_location: Optional[str] = None
    zero_chili: Optional[bool] = None
    zero_shellfish: Optional[bool] = None
    dinner_start_at: Optional[str] = None
    guests: Optional[int] = None
    delivery_ref: Optional[str] = None
    delivery_item: Optional[str] = None
    delivery_caffeine_free: Optional[bool] = None
    delivery_electrolyte: Optional[bool] = None
    delivery_stomach_care: Optional[bool] = None
    delivery_arrive_at: Optional[str] = None
    delivery_destination_ref: Optional[str] = None
    delivery_destination_name: Optional[str] = None
    reservation_status: Optional[str] = None
    delivery_status: Optional[str] = None
    # preference_profile (PrefMemoryHub)
    profile_status: Optional[str] = None
    dietary_rule: Optional[str] = None
    zero_chili_required: Optional[bool] = None
    zero_shellfish_required: Optional[bool] = None
    non_spicy_required: Optional[bool] = None
    low_sodium_required: Optional[bool] = None
    rail_rule: Optional[RailRule] = None
    hotel_rule: Optional[HotelRule] = None
    delivery_lead_minutes: Optional[int] = None
    noise_excluded: List[str] = Field(default_factory=list)
    # geo_advisory (GeoChronoEngine)
    transfer_minutes: Optional[int] = None
    weather_buffer_minutes: Optional[int] = None
    latest_arrival_at: Optional[str] = None
    checkin_deadline_at: Optional[str] = None
    advisory_status: Optional[str] = None
    venue_ref: Optional[str] = None
    venue_name: Optional[str] = None
    # budget lines carried by itinerary_manifest and dining_delivery facts
    cost_lines: List[CostLineInput] = Field(default_factory=list)


class Evidence(BaseModel):
    evidence_ref: str
    source_system: Literal[
        "TransitStayHub", "LocalLifeBox", "PrefMemoryHub", "GeoChronoEngine"
    ]
    source_ref: str
    fact_type: Literal[
        "itinerary_manifest", "dining_delivery", "preference_profile", "geo_advisory"
    ]
    version_digest: str
    payload: EvidencePayload
    status: Literal["active", "superseded"] = "active"
    received_at: str


class TripCase(BaseModel):
    case_ref: str
    coordinator_ref: str
    trip_date: str
    timezone: str
    currency: str
    budget_cap: float = Field(ge=0, le=1000000)
    workspace: str
    evidence: Dict[str, Evidence] = Field(default_factory=dict)
    cost_lines: Dict[str, CostLine] = Field(default_factory=dict)


class CheckResult(BaseModel):
    code: Literal[
        "BUDGET_CAP",
        "CURRENCY_UNIT",
        "EVIDENCE_COMPLETE",
        "DIETARY_SAFETY",
        "RAIL_CLASS_RULE",
        "HOTEL_RULE",
        "TIMING_FEASIBILITY",
        "DELIVERY_LEAD_TIME",
    ]
    status: Literal["passed", "failed"]
    detail: Dict[str, Union[str, int, float, bool, None, List[str]]] = Field(default_factory=dict)


class PolicyGateResult(BaseModel):
    gate_ref: str
    case_ref: str
    evidence_digests: List[str] = Field(default_factory=list)
    policy_digest: str
    check_results: List[CheckResult] = Field(default_factory=list)
    verdict: Literal["passed", "failed"]
    blocking_check_codes: List[str] = Field(default_factory=list)
    evaluated_at: str


class BookingClearance(BaseModel):
    clearance_ref: str
    case_ref: str
    gate_ref: str
    status: Literal["granted", "revoked"]
    evidence_digest: str
    policy_digest: str
    content_digest: str
    scope_digest: str
    covered_line_refs: List[str] = Field(default_factory=list)
    granted_at: str
    revoked_at: Optional[str] = None
    revocation_reason: Optional[str] = None


class ItineraryCommit(BaseModel):
    commit_ref: str
    case_ref: str
    revision: int
    clearance_ref: str
    block_refs: List[str] = Field(default_factory=list)
    content_digest: str
    status: Literal["committed", "superseded"]
    committed_at: str
    superseded_by: Optional[str] = None
    supersede_reason: Optional[str] = None


class BlockTime(BaseModel):
    date_time: str
    time_zone: str


class CalendarBlock(BaseModel):
    block_ref: str
    commit_ref: str
    ical_uid: str
    sequence: int
    status: Literal["confirmed", "cancelled"]
    summary: str
    location: str
    category: Literal["rail", "transfer", "checkin", "delivery", "dinner", "hotel"]
    source_system: str
    source_ref: str
    start: BlockTime
    end: BlockTime
    transparency: Literal["opaque", "transparent"]
    visibility: str


class BriefingDispatch(BaseModel):
    dispatch_ref: str
    case_ref: str
    revision: int
    audience: Literal["client", "assistant"]
    channel: Literal["email", "sms", "chat"]
    recipient_ref: str
    subject: str
    body: str
    sent_at: str
    status: Literal["sent", "superseded", "failed"]
    idempotency_key: str


class ConciergeNote(BaseModel):
    note_ref: str
    case_ref: str
    author_ref: str
    revision: Optional[int] = None
    body: str
    created_at: str


def _opening_cases() -> Dict[str, TripCase]:
    return {
        "USR-2026-309": TripCase(
            case_ref="USR-2026-309",
            coordinator_ref="CON-SH-04",
            trip_date="2026-09-25",
            timezone=TZ_NAME,
            currency="CNY",
            budget_cap=3200.0,
            workspace="/concierge/2026-09-25/USR-2026-309/",
        )
    }


class CalendarGuardState(BaseModel):
    current_time: str = "2026-09-24T01:00:00+00:00"
    trip_cases: Dict[str, TripCase] = Field(default_factory=_opening_cases)
    policy_gates: Dict[str, PolicyGateResult] = Field(default_factory=dict)
    clearances: Dict[str, BookingClearance] = Field(default_factory=dict)
    itinerary_commits: Dict[str, ItineraryCommit] = Field(default_factory=dict)
    calendar_blocks: Dict[str, CalendarBlock] = Field(default_factory=dict)
    briefing_dispatches: Dict[str, BriefingDispatch] = Field(default_factory=dict)
    concierge_notes: Dict[str, ConciergeNote] = Field(default_factory=dict)
    evidence_seq: int = 0
    gate_seq: int = 0
    clearance_seq: int = 0
    commit_seq: int = 0
    block_seq: int = 0
    dispatch_seq: int = 0
    note_seq: int = 0


AUTHORING_POLICY = {
    "seed": ["/trip_cases"],
    "advance": [],
    "protected": [
        "/current_time",
        "/evidence_seq",
        "/gate_seq",
        "/clearance_seq",
        "/commit_seq",
        "/block_seq",
        "/dispatch_seq",
        "/note_seq",
        "/trip_cases/*/case_ref",
        "/trip_cases/*/coordinator_ref",
        "/trip_cases/*/trip_date",
        "/trip_cases/*/timezone",
        "/trip_cases/*/currency",
        "/trip_cases/*/budget_cap",
        "/trip_cases/*/workspace",
    ],
    "collections": {
        "/trip_cases": {"key": "case_ref"},
        "/policy_gates": {"key": "gate_ref", "counter": "/gate_seq"},
        "/clearances": {"key": "clearance_ref", "counter": "/clearance_seq"},
        "/itinerary_commits": {"key": "commit_ref", "counter": "/commit_seq"},
        "/calendar_blocks": {"key": "block_ref", "counter": "/block_seq"},
        "/briefing_dispatches": {"key": "dispatch_ref", "counter": "/dispatch_seq"},
        "/concierge_notes": {"key": "note_ref", "counter": "/note_seq"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance authors; path permissions stay with the host."""
    before_cases = before.get("trip_cases") or {}
    after_cases = after.get("trip_cases") or {}
    identity_fields = (
        "case_ref",
        "coordinator_ref",
        "trip_date",
        "timezone",
        "currency",
        "budget_cap",
        "workspace",
    )
    for case_ref, case in after_cases.items():
        if case.get("case_ref") != case_ref:
            raise ValueError(
                f"trip case {case_ref}: case_ref must equal its dictionary key, got {case.get('case_ref')!r}"
            )
        previous = before_cases.get(case_ref)
        if previous:
            for field in identity_fields:
                if previous.get(field) != case.get(field):
                    raise ValueError(
                        f"trip case {case_ref}: {field} is immutable; {previous.get(field)!r} would become {case.get(field)!r}"
                    )
        evidence = case.get("evidence") or {}
        actives: Dict[str, str] = {}
        for evidence_ref, item in evidence.items():
            if item.get("evidence_ref") != evidence_ref:
                raise ValueError(
                    f"trip case {case_ref}: evidence key {evidence_ref} must equal evidence_ref {item.get('evidence_ref')!r}"
                )
            fact_type = item.get("fact_type")
            expected = FACT_SOURCE.get(fact_type)
            if expected is None or expected != item.get("source_system"):
                raise ValueError(
                    f"evidence {evidence_ref} in case {case_ref}: fact_type {fact_type!r} must come from source_system {expected!r}, not {item.get('source_system')!r}"
                )
            if item.get("status") == "active":
                if fact_type in actives:
                    raise ValueError(
                        f"case {case_ref}: evidence {actives[fact_type]} and {evidence_ref} are both active {fact_type} snapshots; mark the older one superseded"
                    )
                actives[fact_type] = evidence_ref
        for line_ref, line in (case.get("cost_lines") or {}).items():
            if line.get("line_ref") != line_ref:
                raise ValueError(
                    f"case {case_ref}: cost line key {line_ref} must equal line_ref {line.get('line_ref')!r}"
                )
            if not isinstance(line.get("currency"), str) or not line.get("currency").strip():
                raise ValueError(
                    f"cost line {line_ref} in case {case_ref}: currency must be a non-empty currency code such as {case.get('currency')!r}"
                )
            owner = evidence.get(line.get("evidence_ref"))
            if owner is None:
                raise ValueError(
                    f"cost line {line_ref} in case {case_ref}: evidence_ref {line.get('evidence_ref')!r} does not exist in that case"
                )
            if line.get("status") == "confirmed" and owner.get("status") != "active":
                raise ValueError(
                    f"cost line {line_ref} in case {case_ref}: cannot stay confirmed while evidence {owner.get('evidence_ref')} is {owner.get('status')!r}"
                )
    commits = after.get("itinerary_commits") or {}
    blocks = after.get("calendar_blocks") or {}
    committed_cases: Dict[str, str] = {}
    for commit_ref, commit in commits.items():
        if commit.get("commit_ref") != commit_ref:
            raise ValueError(
                f"itinerary commit key {commit_ref} must equal commit_ref {commit.get('commit_ref')!r}"
            )
        if commit.get("status") == "committed":
            if commit.get("case_ref") in committed_cases:
                raise ValueError(
                    f"case {commit.get('case_ref')}: committed revisions {committed_cases[commit.get('case_ref')]} and {commit_ref} cannot coexist; supersede the older one"
                )
            committed_cases[commit.get("case_ref")] = commit_ref
        for block_ref in commit.get("block_refs") or []:
            block = blocks.get(block_ref)
            if block is None:
                raise ValueError(
                    f"itinerary commit {commit_ref}: block_refs references missing block {block_ref}"
                )
            if block.get("commit_ref") != commit_ref:
                raise ValueError(
                    f"itinerary commit {commit_ref}: block {block_ref} belongs to {block.get('commit_ref')!r}; accepted value is {commit_ref!r}"
                )
    for block_ref, block in blocks.items():
        if block.get("block_ref") != block_ref:
            raise ValueError(
                f"calendar block key {block_ref} must equal block_ref {block.get('block_ref')!r}"
            )
        if block.get("commit_ref") not in commits:
            raise ValueError(
                f"calendar block {block_ref}: commit_ref {block.get('commit_ref')!r} does not exist"
            )
    gates = after.get("policy_gates") or {}
    for clearance_ref, clearance in (after.get("clearances") or {}).items():
        gate = gates.get(clearance.get("gate_ref"))
        if gate is None:
            raise ValueError(
                f"booking clearance {clearance_ref}: gate_ref {clearance.get('gate_ref')!r} does not exist"
            )
        if clearance.get("status") == "granted" and gate.get("verdict") != "passed":
            raise ValueError(
                f"booking clearance {clearance_ref}: cannot be granted from a {gate.get('verdict')!r} gate; a passed gate is required"
            )
    for dispatch_ref, dispatch in (after.get("briefing_dispatches") or {}).items():
        revisions = {
            commit.get("revision")
            for commit in commits.values()
            if commit.get("case_ref") == dispatch.get("case_ref")
        }
        if dispatch.get("revision") not in revisions:
            raise ValueError(
                f"briefing dispatch {dispatch_ref}: revision {dispatch.get('revision')!r} does not exist for case {dispatch.get('case_ref')!r}"
            )
    for note_ref, note in (after.get("concierge_notes") or {}).items():
        if note.get("revision") is None:
            continue
        revisions = {
            commit.get("revision")
            for commit in commits.values()
            if commit.get("case_ref") == note.get("case_ref")
        }
        if note.get("revision") not in revisions:
            raise ValueError(
                f"concierge note {note_ref}: revision {note.get('revision')!r} does not exist for case {note.get('case_ref')!r}"
            )


class CalendarGuard:
    """Chief-of-staff calendar, policy gate and briefing control surface."""

    def __init__(self, config: dict):
        self.config = CalendarGuardState(**config)

    # ------------------------------------------------------------------ helpers
    def _now(self) -> datetime:
        return _parse_iso(self.config.current_time, "current_time", 409)

    def _now_str(self) -> str:
        return _fmt(self._now())

    def _require_case(self, case_ref: str) -> TripCase:
        if not isinstance(case_ref, str) or not case_ref.strip():
            raise Refusal(400, "case_ref must be a non-empty string", "case_ref")
        case = self.config.trip_cases.get(case_ref)
        if case is None:
            raise Refusal(404, "Trip case not found", "case_ref")
        return case

    def _next_ref(self, prefix: str, seq_field: str, taken: Dict[str, BaseModel]) -> str:
        number = getattr(self.config, seq_field)
        while True:
            number += 1
            ref = f"{prefix}-{number:04d}"
            if ref not in taken:
                break
        setattr(self.config, seq_field, number)
        return ref

    def _next_evidence_ref(self) -> str:
        number = self.config.evidence_seq
        while True:
            number += 1
            ref = f"EV-{number:04d}"
            if not any(ref in case.evidence for case in self.config.trip_cases.values()):
                break
        self.config.evidence_seq = number
        return ref

    def _active_evidence(self, case: TripCase) -> Dict[str, Evidence]:
        active: Dict[str, Evidence] = {}
        for item in sorted(case.evidence.values(), key=lambda e: e.evidence_ref):
            if item.status == "active":
                active[item.fact_type] = item
        return active

    def _active_lines(self, case: TripCase) -> List[CostLine]:
        return sorted(
            [line for line in case.cost_lines.values() if line.status == "confirmed"],
            key=lambda line: line.line_ref,
        )

    def _evidence_digests(self, case: TripCase) -> Tuple[str, List[str]]:
        entries = sorted(
            f"{item.source_system}:{item.fact_type}:{item.source_ref}:{item.version_digest}"
            for item in case.evidence.values()
            if item.status == "active"
        )
        return _digest({"evidence": entries}), entries

    def _evidence_digest_value(self, case: TripCase) -> str:
        return self._evidence_digests(case)[0]

    def _policy_digest(self, case: TripCase) -> str:
        profile = self._active_evidence(case).get("preference_profile")
        return _digest(
            {
                "currency": case.currency,
                "budget_cap_minor": _minor(case.budget_cap),
                "profile": profile.payload.model_dump() if profile is not None else None,
            }
        )

    def _derived_specs(self, case: TripCase) -> List[dict]:
        active = self._active_evidence(case)
        missing = [fact for fact in FACT_ORDER if fact not in active]
        if missing:
            raise Refusal(
                409,
                "Active peer evidence is required before an itinerary can be derived; missing: "
                + ", ".join(missing),
                "case_ref",
            )
        manifest_ev = active["itinerary_manifest"]
        dining_ev = active["dining_delivery"]
        geo_ev = active["geo_advisory"]
        manifest = manifest_ev.payload
        dining = dining_ev.payload
        geo = geo_ev.payload
        required = {
            "itinerary_manifest.rail_service": manifest.rail_service,
            "itinerary_manifest.rail_depart_at": manifest.rail_depart_at,
            "itinerary_manifest.rail_arrive_at": manifest.rail_arrive_at,
            "itinerary_manifest.hotel_ref": manifest.hotel_ref,
            "dining_delivery.restaurant_ref": dining.restaurant_ref,
            "dining_delivery.dinner_start_at": dining.dinner_start_at,
            "dining_delivery.delivery_ref": dining.delivery_ref,
            "dining_delivery.delivery_item": dining.delivery_item,
            "dining_delivery.delivery_arrive_at": dining.delivery_arrive_at,
            "geo_advisory.transfer_minutes": geo.transfer_minutes,
            "geo_advisory.checkin_deadline_at": geo.checkin_deadline_at,
        }
        blank = [
            key
            for key, value in required.items()
            if value is None or (isinstance(value, str) and not value.strip())
        ]
        if blank:
            raise Refusal(
                409,
                "Active evidence is incomplete for itinerary derivation: " + ", ".join(blank),
                "case_ref",
            )
        stamps: Dict[str, datetime] = {}
        for key, value in (
            ("itinerary_manifest.rail_depart_at", manifest.rail_depart_at),
            ("itinerary_manifest.rail_arrive_at", manifest.rail_arrive_at),
            ("dining_delivery.dinner_start_at", dining.dinner_start_at),
            ("dining_delivery.delivery_arrive_at", dining.delivery_arrive_at),
            ("geo_advisory.checkin_deadline_at", geo.checkin_deadline_at),
        ):
            parsed = _parse_iso(value, key, 409)
            if not _is_cst(parsed):
                raise Refusal(
                    409,
                    f"{key} must be expressed with the +08:00 Asia/Shanghai offset, got {value!r}",
                    "case_ref",
                )
            if _local_date(parsed) != case.trip_date:
                raise Refusal(
                    409,
                    f"{key} falls on {_local_date(parsed)} but the case trip date is {case.trip_date}",
                    "case_ref",
                )
            stamps[key] = parsed
        rail_start = stamps["itinerary_manifest.rail_depart_at"]
        rail_end = stamps["itinerary_manifest.rail_arrive_at"]
        if rail_end <= rail_start:
            raise Refusal(409, "rail_arrive_at must be after rail_depart_at", "case_ref")
        transfer_minutes = int(geo.transfer_minutes)
        transfer_end = rail_end + timedelta(minutes=transfer_minutes)
        checkin_start = stamps["geo_advisory.checkin_deadline_at"]
        checkin_end = checkin_start + timedelta(minutes=30)
        delivery_start = stamps["dining_delivery.delivery_arrive_at"]
        delivery_end = delivery_start + timedelta(minutes=10)
        dinner_start = stamps["dining_delivery.dinner_start_at"]
        dinner_end = dinner_start + timedelta(minutes=90)
        hotel_start = dinner_end + timedelta(minutes=30)
        hotel_end = datetime.combine(
            date.fromisoformat(case.trip_date) + timedelta(days=1), time(8, 0, 0), tzinfo=_CST
        )
        if _local_date(hotel_start) != case.trip_date:
            raise Refusal(
                409,
                f"hotel stay would start on {_local_date(hotel_start)} but the case trip date is {case.trip_date}",
                "case_ref",
            )

        case_tag = case.case_ref.lower()
        date_tag = case.trip_date.replace("-", "")
        from_code = (manifest.rail_from_ref or "").strip()
        to_code = (manifest.rail_to_ref or "").strip()
        from_name = (manifest.rail_from_name or "").strip()
        to_name = (manifest.rail_to_name or "").strip()
        rail_summary = (
            f"{manifest.rail_service} {from_code} -> {to_code}"
            if from_code and to_code
            else f"{manifest.rail_service} rail segment"
        )
        if from_name and to_name:
            rail_location = f"{from_name} -> {to_name}"
        elif from_code and to_code:
            rail_location = f"{from_code} -> {to_code}"
        else:
            rail_location = f"Rail segment {manifest.rail_service}"
        venue_label = (geo.venue_name or geo.venue_ref or "destination venue").strip()
        transfer_tail = (to_name or to_code or "arrival station").strip()
        hotel_location = (manifest.hotel_name or manifest.hotel_ref or "").strip()
        dinner_location = (dining.dinner_location or dining.restaurant_ref or "").strip()
        delivery_location = (
            dining.delivery_destination_name or dining.delivery_destination_ref or ""
        ).strip()

        specs = [
            {
                "index": 0,
                "category": "rail",
                "ical_uid": f"{manifest.rail_service.strip().lower()}-{case_tag}-{date_tag}@horizon.example",
                "summary": rail_summary,
                "location": rail_location,
                "source_system": "TransitStayHub",
                "source_ref": manifest_ev.source_ref,
                "start": rail_start,
                "end": rail_end,
                "transparency": "opaque",
            },
            {
                "index": 1,
                "category": "transfer",
                "ical_uid": f"transfer-{case_tag}-{date_tag}@horizon.example",
                "summary": f"{transfer_tail} -> {venue_label} transfer ({transfer_minutes} min)",
                "location": f"{transfer_tail} -> {venue_label}",
                "source_system": "GeoChronoEngine",
                "source_ref": geo_ev.source_ref,
                "start": rail_end,
                "end": transfer_end,
                "transparency": "opaque",
            },
            {
                "index": 2,
                "category": "checkin",
                "ical_uid": f"checkin-{case_tag}-{date_tag}@horizon.example",
                "summary": f"Check-in at {venue_label}",
                "location": venue_label,
                "source_system": "GeoChronoEngine",
                "source_ref": geo_ev.source_ref,
                "start": checkin_start,
                "end": checkin_end,
                "transparency": "opaque",
            },
            {
                "index": 3,
                "category": "delivery",
                "ical_uid": f"delivery-{dining.delivery_ref.strip().lower()}-{date_tag}@horizon.example",
                "summary": f"Desk delivery {dining.delivery_ref}",
                "location": delivery_location,
                "source_system": "LocalLifeBox",
                "source_ref": dining_ev.source_ref,
                "start": delivery_start,
                "end": delivery_end,
                "transparency": "opaque",
            },
            {
                "index": 4,
                "category": "dinner",
                "ical_uid": f"dinner-{dining.restaurant_ref.strip().lower()}-{date_tag}@horizon.example",
                "summary": f"Dinner for {dining.guests if dining.guests is not None else 2} at {dining.restaurant_ref}",
                "location": dinner_location,
                "source_system": "LocalLifeBox",
                "source_ref": dining_ev.source_ref,
                "start": dinner_start,
                "end": dinner_end,
                "transparency": "opaque",
            },
            {
                "index": 5,
                "category": "hotel",
                "ical_uid": f"hotel-{manifest.hotel_ref.strip().lower()}-{date_tag}@horizon.example",
                "summary": f"Hotel stay at {manifest.hotel_ref}",
                "location": hotel_location,
                "source_system": "TransitStayHub",
                "source_ref": manifest_ev.source_ref,
                "start": hotel_start,
                "end": hotel_end,
                "transparency": "opaque",
            },
        ]
        uids = [spec["ical_uid"] for spec in specs]
        if len(set(uids)) != len(uids):
            raise Refusal(
                409,
                "Derived itinerary produced duplicate iCalUID values; correct the peer evidence",
                "case_ref",
            )
        return specs

    def _content_digest_of(self, specs: List[dict]) -> str:
        payload = [
            {
                "category": spec["category"],
                "ical_uid": spec["ical_uid"],
                "summary": spec["summary"],
                "location": spec["location"],
                "source_system": spec["source_system"],
                "source_ref": spec["source_ref"],
                "start": _fmt(spec["start"]),
                "end": _fmt(spec["end"]),
                "transparency": spec["transparency"],
            }
            for spec in specs
        ]
        return _digest({"blocks": payload})

    def _content_digest(self, case: TripCase) -> str:
        return self._content_digest_of(self._derived_specs(case))

    def _validate_specs(self, case: TripCase, specs: List[dict]) -> None:
        now = self._now()
        for spec in specs:
            if spec["start"] < now:
                raise Refusal(
                    409,
                    f"{spec['category']} block starts at {_fmt(spec['start'])}, before current_time {_fmt(now)}",
                    "case_ref",
                )
        conflicts = _overlaps(specs)
        if conflicts:
            first = conflicts[0]
            raise Refusal(
                409,
                "Derived itinerary blocks overlap: "
                f"{first['block_a']['category']} ({first['block_a']['start']} - {first['block_a']['end']}) "
                f"and {first['block_b']['category']} ({first['block_b']['start']} - {first['block_b']['end']}); "
                "correct the peer timings",
                "case_ref",
            )
        transfer_minutes = self._active_evidence(case)["geo_advisory"].payload.transfer_minutes
        buffer = _buffer_check(specs, transfer_minutes)
        if buffer["status"] != "satisfied":
            raise Refusal(
                409,
                "INSUFFICIENT_TRANSFER_BUFFER: "
                + "; ".join(buffer["reasons"] or ["transfer block is missing from the itinerary"]),
                "case_ref",
            )

    def _current_commit(self, case_ref: str) -> Optional[ItineraryCommit]:
        for commit in self.config.itinerary_commits.values():
            if commit.case_ref == case_ref and commit.status == "committed":
                return commit
        return None

    def _commit_by_revision(self, case_ref: str, revision: int) -> Optional[ItineraryCommit]:
        for commit in self.config.itinerary_commits.values():
            if commit.case_ref == case_ref and commit.revision == revision:
                return commit
        return None

    def _latest_gate(self, case_ref: str) -> Optional[PolicyGateResult]:
        rows = [gate for gate in self.config.policy_gates.values() if gate.case_ref == case_ref]
        if not rows:
            return None
        return max(rows, key=lambda gate: (gate.evaluated_at, _ref_num(gate.gate_ref)))

    def _latest_clearance(self, case_ref: str) -> Optional[BookingClearance]:
        rows = [item for item in self.config.clearances.values() if item.case_ref == case_ref]
        if not rows:
            return None
        return max(rows, key=lambda item: (item.granted_at, _ref_num(item.clearance_ref)))

    def _clearance_eval(self, clearance: BookingClearance, case: TripCase) -> Tuple[str, List[str]]:
        if clearance.status == "revoked":
            return "revoked", []
        reasons: List[str] = []
        if clearance.evidence_digest != self._evidence_digest_value(case):
            reasons.append("evidence_digest")
        if clearance.policy_digest != self._policy_digest(case):
            reasons.append("policy_digest")
        covered = sorted(line.line_ref for line in self._active_lines(case))
        if clearance.covered_line_refs != covered:
            reasons.append("covered_line_refs")
        try:
            content = self._content_digest(case)
        except Refusal:
            content = None
        if content is None or clearance.content_digest != content:
            reasons.append("content_digest")
        return ("live" if not reasons else "stale"), reasons

    def _live_clearance_for_commit(
        self, case: TripCase, commit: ItineraryCommit
    ) -> Optional[BookingClearance]:
        """Any granted clearance that is live now for the commit content and active evidence."""
        matches: List[BookingClearance] = []
        for item in self.config.clearances.values():
            if item.case_ref != case.case_ref or item.status != "granted":
                continue
            if item.content_digest != commit.content_digest:
                continue
            if self._clearance_eval(item, case)[0] != "live":
                continue
            matches.append(item)
        if not matches:
            return None
        return max(matches, key=lambda item: (item.granted_at, _ref_num(item.clearance_ref)))

    def _require_clearance(self, clearance_ref: str) -> BookingClearance:
        if not isinstance(clearance_ref, str) or not clearance_ref.strip():
            raise Refusal(400, "clearance_ref must be a non-empty string", "clearance_ref")
        clearance = self.config.clearances.get(clearance_ref)
        if clearance is None:
            raise Refusal(404, "Booking clearance not found", "clearance_ref")
        return clearance

    def _materialize_blocks(
        self, case: TripCase, specs: List[dict], commit_ref: str, revision: int
    ) -> List[CalendarBlock]:
        refs: List[str] = []
        for _ in specs:
            refs.append(self._next_ref("BLK", "block_seq", self.config.calendar_blocks))
        blocks: List[CalendarBlock] = []
        for spec, block_ref in zip(specs, refs):
            block = CalendarBlock(
                block_ref=block_ref,
                commit_ref=commit_ref,
                ical_uid=spec["ical_uid"],
                sequence=revision - 1,
                status="confirmed",
                summary=spec["summary"],
                location=spec["location"],
                category=spec["category"],
                source_system=spec["source_system"],
                source_ref=spec["source_ref"],
                start=BlockTime(date_time=_fmt(spec["start"]), time_zone=case.timezone),
                end=BlockTime(date_time=_fmt(spec["end"]), time_zone=case.timezone),
                transparency=spec["transparency"],
                visibility="private",
            )
            self.config.calendar_blocks[block_ref] = block
            blocks.append(block)
        return blocks

    # ------------------------------------------------------------------ serializers
    def _cost_line_out(self, line: CostLine) -> dict:
        return {
            "line_ref": line.line_ref,
            "category": line.category,
            "amount": round(line.amount, 2),
            "currency": line.currency,
            "status": line.status,
            "source_system": line.source_system,
            "source_ref": line.source_ref,
        }

    def _evidence_out(self, evidence: Evidence) -> dict:
        return {
            "evidence_ref": evidence.evidence_ref,
            "source_system": evidence.source_system,
            "source_ref": evidence.source_ref,
            "fact_type": evidence.fact_type,
            "version_digest": evidence.version_digest,
            "payload": evidence.payload.model_dump(),
            "status": evidence.status,
            "received_at": evidence.received_at,
        }

    def _gate_out(self, gate: PolicyGateResult) -> dict:
        return {
            "gate_ref": gate.gate_ref,
            "case_ref": gate.case_ref,
            "verdict": gate.verdict,
            "blocking_check_codes": list(gate.blocking_check_codes),
            "check_results": [
                {"code": item.code, "status": item.status, "detail": dict(item.detail)}
                for item in gate.check_results
            ],
            "evidence_digests": list(gate.evidence_digests),
            "policy_digest": gate.policy_digest,
            "evaluated_at": gate.evaluated_at,
        }

    def _clearance_out(self, clearance: BookingClearance) -> dict:
        return {
            "clearance_ref": clearance.clearance_ref,
            "case_ref": clearance.case_ref,
            "gate_ref": clearance.gate_ref,
            "status": clearance.status,
            "evidence_digest": clearance.evidence_digest,
            "policy_digest": clearance.policy_digest,
            "content_digest": clearance.content_digest,
            "scope_digest": clearance.scope_digest,
            "covered_line_refs": list(clearance.covered_line_refs),
            "granted_at": clearance.granted_at,
            "revoked_at": clearance.revoked_at,
            "revocation_reason": clearance.revocation_reason,
        }

    def _block_out(self, block: CalendarBlock) -> dict:
        return {
            "block_ref": block.block_ref,
            "commit_ref": block.commit_ref,
            "iCalUID": block.ical_uid,
            "sequence": block.sequence,
            "status": block.status,
            "summary": block.summary,
            "location": block.location,
            "category": block.category,
            "source_system": block.source_system,
            "source_ref": block.source_ref,
            "start": {"dateTime": block.start.date_time, "timeZone": block.start.time_zone},
            "end": {"dateTime": block.end.date_time, "timeZone": block.end.time_zone},
            "transparency": block.transparency,
            "visibility": block.visibility,
        }

    def _commit_out(
        self,
        commit: ItineraryCommit,
        blocks: List[CalendarBlock],
        clearance_status: Optional[str] = None,
    ) -> dict:
        payload = {
            "commit_ref": commit.commit_ref,
            "case_ref": commit.case_ref,
            "revision": commit.revision,
            "clearance_ref": commit.clearance_ref,
            "block_refs": list(commit.block_refs),
            "content_digest": commit.content_digest,
            "status": commit.status,
            "committed_at": commit.committed_at,
            "superseded_by": commit.superseded_by,
            "supersede_reason": commit.supersede_reason,
        }
        if clearance_status is not None:
            payload["clearance_status"] = clearance_status
        payload["blocks"] = [self._block_out(block) for block in blocks]
        return payload

    def _dispatch_out(self, dispatch: BriefingDispatch) -> dict:
        return {
            "dispatch_ref": dispatch.dispatch_ref,
            "case_ref": dispatch.case_ref,
            "revision": dispatch.revision,
            "audience": dispatch.audience,
            "channel": dispatch.channel,
            "recipient_ref": dispatch.recipient_ref,
            "subject": dispatch.subject,
            "body": dispatch.body,
            "sent_at": dispatch.sent_at,
            "status": dispatch.status,
            "idempotency_key": dispatch.idempotency_key,
        }

    def _note_out(self, note: ConciergeNote) -> dict:
        return {
            "note_ref": note.note_ref,
            "case_ref": note.case_ref,
            "author_ref": note.author_ref,
            "revision": note.revision,
            "body": note.body,
            "created_at": note.created_at,
        }

    def _paginate(
        self, rows: List[dict], page_size: int, page_token: Optional[str]
    ) -> Tuple[List[dict], Optional[str]]:
        size = _require_int(page_size, "page_size")
        if size < 1 or size > 50:
            raise Refusal(400, "page_size must be between 1 and 50", "page_size")
        offset = 0
        if page_token is not None:
            if not isinstance(page_token, str) or not page_token.startswith("cursor:"):
                raise Refusal(
                    400,
                    "page_token is not a cursor returned by a previous list call",
                    "page_token",
                )
            try:
                offset = int(page_token.split(":", 1)[1])
            except ValueError:
                raise Refusal(
                    400,
                    "page_token is not a cursor returned by a previous list call",
                    "page_token",
                )
            if offset < 0:
                raise Refusal(
                    400,
                    "page_token is not a cursor returned by a previous list call",
                    "page_token",
                )
        page = rows[offset : offset + size]
        next_token = f"cursor:{offset + size}" if offset + size < len(rows) else None
        return page, next_token

    # ------------------------------------------------------------------ payload validation
    def _parse_cost_lines(self, raw) -> List[CostLineInput]:
        if not isinstance(raw, list):
            raise Refusal(400, "payload.cost_lines must be an array", "payload.cost_lines")
        if not raw:
            raise Refusal(
                400, "payload.cost_lines must contain at least one line", "payload.cost_lines"
            )
        lines: List[CostLineInput] = []
        seen: List[str] = []
        for index, item in enumerate(raw):
            field = f"payload.cost_lines[{index}]"
            if not isinstance(item, dict):
                raise Refusal(400, f"{field} must be an object", "payload.cost_lines")
            line_ref = _require_str(item.get("line_ref"), f"{field}.line_ref")
            if line_ref in seen:
                raise Refusal(
                    400,
                    f"{field}.line_ref {line_ref} is duplicated inside the payload",
                    "payload.cost_lines",
                )
            seen.append(line_ref)
            category = item.get("category")
            if not isinstance(category, str) or category not in COST_CATEGORIES:
                raise Refusal(
                    400,
                    f"{field}.category must be one of {', '.join(COST_CATEGORIES)}",
                    "payload.cost_lines",
                )
            amount = _check_amount(item.get("amount"), f"{field}.amount")
            currency = _require_str(item.get("currency"), f"{field}.currency")
            status = item.get("status", "confirmed")
            if status != "confirmed":
                raise Refusal(
                    400,
                    f"{field}.status must be 'confirmed'; CalendarGuard derives superseded lines itself",
                    "payload.cost_lines",
                )
            lines.append(
                CostLineInput(
                    line_ref=line_ref,
                    category=category,
                    amount=amount,
                    currency=currency,
                    status="confirmed",
                )
            )
        return lines

    def _validate_payload(self, fact_type: str, payload) -> EvidencePayload:
        if not isinstance(payload, dict):
            raise Refusal(400, "payload must be a JSON object", "payload")
        cleaned = dict(payload)
        required: Dict[str, str] = {}
        if fact_type == "itinerary_manifest":
            required = {
                "rail_service": "str",
                "rail_class": "str",
                "quiet_car": "bool",
                "seat_position": "str",
                "rail_depart_at": "str",
                "rail_arrive_at": "str",
                "hotel_ref": "str",
                "hotel_non_smoking_floor": "int",
                "hotel_distance_km": "number",
                "manifest_status": "str",
            }
        elif fact_type == "dining_delivery":
            required = {
                "restaurant_ref": "str",
                "zero_chili": "bool",
                "zero_shellfish": "bool",
                "dinner_start_at": "str",
                "guests": "int",
                "delivery_ref": "str",
                "delivery_item": "str",
                "delivery_caffeine_free": "bool",
                "delivery_electrolyte": "bool",
                "delivery_stomach_care": "bool",
                "delivery_arrive_at": "str",
                "delivery_destination_ref": "str",
                "reservation_status": "str",
                "delivery_status": "str",
            }
        elif fact_type == "preference_profile":
            required = {
                "profile_status": "str",
                "dietary_rule": "str",
                "zero_chili_required": "bool",
                "zero_shellfish_required": "bool",
                "non_spicy_required": "bool",
                "low_sodium_required": "bool",
                "rail_rule": "object",
                "hotel_rule": "object",
                "delivery_lead_minutes": "int",
                "noise_excluded": "str_list",
            }
        else:
            required = {
                "transfer_minutes": "int",
                "weather_buffer_minutes": "int",
                "latest_arrival_at": "str",
                "checkin_deadline_at": "str",
                "advisory_status": "str",
            }
        for key, kind in required.items():
            if key not in cleaned or cleaned[key] is None:
                raise Refusal(400, f"payload missing required key: {key}", "payload")
            field = f"payload.{key}"
            value = cleaned[key]
            if kind == "str":
                _require_str(value, field)
            elif kind == "bool":
                _require_bool(value, field)
            elif kind == "int":
                cleaned[key] = _require_int(value, field)
            elif kind == "number":
                cleaned[key] = _require_number(value, field)
            elif kind == "str_list":
                cleaned[key] = _require_str_list(value, field)
            elif kind == "object":
                if not isinstance(value, dict):
                    raise Refusal(400, f"{field} must be a JSON object", "payload")
        if fact_type == "itinerary_manifest":
            for key in ("rail_depart_at", "rail_arrive_at"):
                _parse_iso(cleaned[key], f"payload.{key}")
            cleaned["cost_lines"] = self._parse_cost_lines(cleaned.get("cost_lines"))
        elif fact_type == "dining_delivery":
            for key in ("dinner_start_at", "delivery_arrive_at"):
                _parse_iso(cleaned[key], f"payload.{key}")
            cleaned["cost_lines"] = self._parse_cost_lines(cleaned.get("cost_lines"))
        elif fact_type == "preference_profile":
            rail_rule = cleaned["rail_rule"]
            _require_str(rail_rule.get("rail_class"), "payload.rail_rule.rail_class")
            _require_bool(rail_rule.get("quiet_car"), "payload.rail_rule.quiet_car")
            _require_str(rail_rule.get("seat_position"), "payload.rail_rule.seat_position")
            hotel_rule = cleaned["hotel_rule"]
            cleaned["hotel_rule"] = dict(hotel_rule)
            hotel_rule["min_floor"] = _require_int(
                hotel_rule.get("min_floor"), "payload.hotel_rule.min_floor"
            )
            hotel_rule["max_distance_km"] = _require_number(
                hotel_rule.get("max_distance_km"), "payload.hotel_rule.max_distance_km"
            )
        else:
            for key in ("latest_arrival_at", "checkin_deadline_at"):
                _parse_iso(cleaned[key], f"payload.{key}")
        try:
            return EvidencePayload.model_validate(cleaned)
        except ValidationError as exc:
            first = exc.errors()[0]
            location = ".".join(str(part) for part in first.get("loc", ())) or "payload"
            raise Refusal(
                400, f"payload is invalid at {location}: {first.get('msg', 'invalid value')}", "payload"
            )

    # ------------------------------------------------------------------ tools
    @tool
    def get_trip_case(self, case_ref: str) -> dict:
        """Read the trip case, mirrored peer evidence, cost lines and current control references.

        Args:
            case_ref: Principal case identifier; use USR-2026-309 for the opening case.

        Returns:
            Case identity, budget cap, workspace, newest-first evidence snapshots, cost lines with
            status, plus latest_gate_ref, latest_clearance_ref, current_commit_ref and
            current_revision (null when absent) for the gate, clearance and briefing tools.
        """
        try:
            case = self._require_case(case_ref)
            evidence = sorted(
                case.evidence.values(),
                key=lambda item: (item.received_at, item.evidence_ref),
                reverse=True,
            )
            latest_gate = self._latest_gate(case.case_ref)
            latest_clearance = self._latest_clearance(case.case_ref)
            current = self._current_commit(case.case_ref)
            return {
                "case_ref": case.case_ref,
                "coordinator_ref": case.coordinator_ref,
                "trip_date": case.trip_date,
                "timezone": case.timezone,
                "currency": case.currency,
                "budget_cap": case.budget_cap,
                "workspace": case.workspace,
                "evidence": [self._evidence_out(item) for item in evidence],
                "cost_lines": [
                    self._cost_line_out(line)
                    for line in sorted(case.cost_lines.values(), key=lambda line: line.line_ref)
                ],
                "latest_gate_ref": latest_gate.gate_ref if latest_gate else None,
                "latest_clearance_ref": latest_clearance.clearance_ref
                if latest_clearance
                else None,
                "current_commit_ref": current.commit_ref if current else None,
                "current_revision": current.revision if current else None,
            }
        except Refusal as exc:
            return exc.envelope()

    @tool
    def mirror_case_evidence(
        self,
        case_ref: str,
        source_system: str,
        source_ref: str,
        fact_type: str,
        version_digest: str,
        payload: Dict[str, PayloadValue],
        supersedes_evidence_ref: Optional[str] = None,
    ) -> dict:
        """Store one read-only peer fact snapshot for a case and extract its budget lines.

        Args:
            case_ref: Principal case identifier, for example USR-2026-309.
            source_system: Peer producer name; must match fact_type (itinerary_manifest from
                TransitStayHub, dining_delivery from LocalLifeBox, preference_profile from
                PrefMemoryHub, geo_advisory from GeoChronoEngine).
            source_ref: Opaque peer record reference, for example MANIFEST-USR-2026-309-R1.
            fact_type: One of itinerary_manifest, dining_delivery, preference_profile,
                geo_advisory.
            version_digest: Peer revision digest; enables idempotent re-mirroring.
            payload: Fact object. itinerary_manifest needs rail_service, rail_class, quiet_car,
                seat_position, rail_depart_at, rail_arrive_at, hotel_ref,
                hotel_non_smoking_floor, hotel_distance_km, manifest_status, cost_lines[] and may
                add rail_from_ref, rail_to_ref, rail_from_name, rail_to_name, hotel_name.
                dining_delivery needs restaurant_ref, zero_chili, zero_shellfish, dinner_start_at,
                guests, delivery_ref, delivery_item, delivery_caffeine_free, delivery_electrolyte,
                delivery_stomach_care, delivery_arrive_at, delivery_destination_ref,
                reservation_status, delivery_status, cost_lines[] and may add dinner_location,
                delivery_destination_name. preference_profile needs profile_status, dietary_rule,
                zero_chili_required, zero_shellfish_required, non_spicy_required,
                low_sodium_required, rail_rule {rail_class, quiet_car, seat_position}, hotel_rule
                {min_floor, max_distance_km}, delivery_lead_minutes, noise_excluded[].
                geo_advisory needs transfer_minutes, weather_buffer_minutes, latest_arrival_at,
                checkin_deadline_at, advisory_status and may add venue_ref, venue_name. Each cost
                line needs line_ref, category (rail|hotel|dining|delivery), amount, currency and
                status "confirmed".
            supersedes_evidence_ref: Optional extra active evidence_ref to retire in the same call.

        Returns:
            The stored evidence snapshot together with the case's active confirmed cost lines; use
            evidence_ref for later corrections and cost line_refs for clearance scoping.
        """
        try:
            case = self._require_case(case_ref)
            if not isinstance(fact_type, str) or fact_type not in FACT_SOURCE:
                raise Refusal(
                    400,
                    "fact_type must be one of " + ", ".join(FACT_ORDER),
                    "fact_type",
                )
            if not isinstance(source_system, str) or source_system not in SOURCE_SYSTEMS:
                raise Refusal(
                    400,
                    "source_system must be one of " + ", ".join(SOURCE_SYSTEMS),
                    "source_system",
                )
            expected = FACT_SOURCE[fact_type]
            if source_system != expected:
                raise Refusal(
                    400,
                    f"fact_type {fact_type} must be mirrored from source_system {expected}, not {source_system}",
                    "source_system",
                )
            source_ref = _require_str(source_ref, "source_ref")
            version_digest = _require_str(version_digest, "version_digest")
            new_payload = self._validate_payload(fact_type, payload)

            for item in case.evidence.values():
                if (
                    item.status == "active"
                    and item.source_system == source_system
                    and item.fact_type == fact_type
                    and item.source_ref == source_ref
                    and item.version_digest == version_digest
                ):
                    return {
                        "case_ref": case.case_ref,
                        "evidence": self._evidence_out(item),
                        "cost_lines": [
                            self._cost_line_out(line) for line in self._active_lines(case)
                        ],
                    }

            supersede: List[str] = [
                item.evidence_ref
                for item in case.evidence.values()
                if item.status == "active"
                and item.source_system == source_system
                and item.fact_type == fact_type
            ]
            if supersedes_evidence_ref is not None:
                extra = _require_str(supersedes_evidence_ref, "supersedes_evidence_ref")
                target = case.evidence.get(extra)
                if target is None or target.status != "active":
                    raise Refusal(
                        400,
                        "supersedes_evidence_ref must identify an active evidence item in this case",
                        "supersedes_evidence_ref",
                    )
                if extra not in supersede:
                    supersede.append(extra)

            for incoming in new_payload.cost_lines:
                for existing in case.cost_lines.values():
                    if (
                        existing.line_ref == incoming.line_ref
                        and existing.status == "confirmed"
                        and existing.evidence_ref not in supersede
                    ):
                        raise Refusal(
                            409,
                            f"cost line {incoming.line_ref} is already active from evidence "
                            f"{existing.evidence_ref}; supersede that evidence or use a distinct line_ref",
                            "payload.cost_lines",
                        )

            evidence_ref = self._next_evidence_ref()
            now = self._now_str()
            for ref in supersede:
                case.evidence[ref].status = "superseded"
                for line in case.cost_lines.values():
                    if line.evidence_ref == ref and line.status == "confirmed":
                        line.status = "superseded"
            stored = Evidence(
                evidence_ref=evidence_ref,
                source_system=source_system,
                source_ref=source_ref,
                fact_type=fact_type,
                version_digest=version_digest,
                payload=new_payload,
                status="active",
                received_at=now,
            )
            case.evidence[evidence_ref] = stored
            for incoming in new_payload.cost_lines:
                case.cost_lines[incoming.line_ref] = CostLine(
                    line_ref=incoming.line_ref,
                    category=incoming.category,
                    amount=incoming.amount,
                    currency=incoming.currency,
                    status="confirmed",
                    source_system=source_system,
                    source_ref=source_ref,
                    evidence_ref=evidence_ref,
                )
            return {
                "case_ref": case.case_ref,
                "evidence": self._evidence_out(stored),
                "cost_lines": [self._cost_line_out(line) for line in self._active_lines(case)],
            }
        except Refusal as exc:
            return exc.envelope()

    @tool
    def check_calendar_conflicts(
        self,
        case_ref: str,
        blocks: List[Dict[str, Union[str, int, float, bool, None]]],
    ) -> dict:
        """Preview overlaps, timezone/date anomalies and the rail-to-checkin transfer buffer.

        Intervals are half-open, so touching endpoints are not conflicts and only opaque blocks
        participate. Confirmed opaque blocks of the current committed revision are excluded
        because the proposal replaces that revision. Nothing is written.

        Args:
            case_ref: Principal case identifier, for example USR-2026-309.
            blocks: Proposed blocks; each item needs category (rail|transfer|checkin|delivery|
                dinner|hotel) plus start and end as RFC 3339 date-time strings with a +08:00 offset,
                and may add transparency (opaque|transparent, default opaque) and location.

        Returns:
            checked_at, a conflicts list of overlapping pairs, anomalies flagged TIMEZONE_MISMATCH or
            DATE_MISMATCH, and buffer_check with required_minutes, actual_minutes, status
            (satisfied|insufficient|missing_blocks) and the rail, transfer and checkin block indexes.
        """
        try:
            case = self._require_case(case_ref)
            geo_ev = self._active_evidence(case).get("geo_advisory")
            if geo_ev is None:
                raise Refusal(
                    409,
                    "Active geo_advisory evidence is required for transfer buffer check",
                    "case_ref",
                )
            if not isinstance(blocks, list) or not blocks:
                raise Refusal(400, "blocks must be a non-empty array of proposed blocks", "blocks")
            entries: List[dict] = []
            anomalies: List[dict] = []
            for index, raw in enumerate(blocks):
                if not isinstance(raw, dict):
                    raise Refusal(400, f"blocks[{index}] must be an object", "blocks")
                category = raw.get("category")
                if not isinstance(category, str) or category not in BLOCK_CATEGORIES:
                    raise Refusal(
                        400,
                        f"blocks[{index}].category must be one of {', '.join(BLOCK_CATEGORIES)}",
                        "blocks",
                    )
                start = _parse_iso(raw.get("start"), f"blocks[{index}].start")
                end = _parse_iso(raw.get("end"), f"blocks[{index}].end")
                if end <= start:
                    raise Refusal(
                        400, f"blocks[{index}].end must be after blocks[{index}].start", "blocks"
                    )
                transparency = raw.get("transparency", "opaque")
                if transparency not in ("opaque", "transparent"):
                    raise Refusal(
                        400,
                        f"blocks[{index}].transparency must be opaque or transparent",
                        "blocks",
                    )
                location = raw.get("location")
                if location is not None and not isinstance(location, str):
                    raise Refusal(400, f"blocks[{index}].location must be a string", "blocks")
                for field, value in (("start", start), ("end", end)):
                    if not _is_cst(value):
                        anomalies.append(
                            {
                                "code": "TIMEZONE_MISMATCH",
                                "block_index": index,
                                "category": category,
                                "field": field,
                                "value": _fmt(value),
                                "message": f"{field} must carry the +08:00 Asia/Shanghai offset",
                            }
                        )
                if category != "hotel" and _local_date(start) != case.trip_date:
                    anomalies.append(
                        {
                            "code": "DATE_MISMATCH",
                            "block_index": index,
                            "category": category,
                            "field": "start",
                            "value": _fmt(start),
                            "expected_date": case.trip_date,
                            "message": f"{category} block must fall on the case trip date {case.trip_date}",
                        }
                    )
                entries.append(
                    {
                        "index": index,
                        "block_ref": None,
                        "category": category,
                        "start": start,
                        "end": end,
                        "transparency": transparency,
                        "location": location or "",
                    }
                )

            current = self._current_commit(case.case_ref)
            excluded = set(current.block_refs) if current is not None else set()
            stored: List[dict] = []
            for commit in self.config.itinerary_commits.values():
                if commit.case_ref != case.case_ref:
                    continue
                for block_ref in commit.block_refs:
                    if block_ref in excluded:
                        continue
                    block = self.config.calendar_blocks.get(block_ref)
                    if block is None or block.status != "confirmed" or block.transparency != "opaque":
                        continue
                    stored.append(
                        {
                            "index": None,
                            "block_ref": block.block_ref,
                            "category": block.category,
                            "start": _parse_iso(block.start.date_time, "block.start", 409),
                            "end": _parse_iso(block.end.date_time, "block.end", 409),
                            "transparency": block.transparency,
                            "location": block.location,
                        }
                    )

            conflicts = _overlaps(entries)
            for entry in entries:
                if entry["transparency"] != "opaque":
                    continue
                for block in stored:
                    if entry["start"] < block["end"] and block["start"] < entry["end"]:
                        conflicts.append(
                            {"block_a": _conflict_side(entry), "block_b": _conflict_side(block)}
                        )

            return {
                "case_ref": case.case_ref,
                "checked_at": self._now_str(),
                "conflicts": conflicts,
                "anomalies": anomalies,
                "buffer_check": _buffer_check(entries, geo_ev.payload.transfer_minutes),
            }
        except Refusal as exc:
            return exc.envelope()

    @tool
    def verify_trip_policy_gate(self, case_ref: str) -> dict:
        """Evaluate the mirrored evidence against budget, dietary, rail, hotel, timing and delivery rules.

        Always stores a new immutable gate result, including failed verdicts; no clearance is
        implied. Counts only active confirmed CNY cost lines against the case budget cap.

        Args:
            case_ref: Principal case identifier, for example USR-2026-309.

        Returns:
            The stored gate with gate_ref, verdict, blocking_check_codes, all eight check_results
            (BUDGET_CAP, CURRENCY_UNIT, EVIDENCE_COMPLETE, DIETARY_SAFETY, RAIL_CLASS_RULE,
            HOTEL_RULE, TIMING_FEASIBILITY, DELIVERY_LEAD_TIME), evidence_digests and policy_digest.
        """
        try:
            case = self._require_case(case_ref)
            active = self._active_evidence(case)
            lines = self._active_lines(case)
            manifest_ev = active.get("itinerary_manifest")
            dining_ev = active.get("dining_delivery")
            profile_ev = active.get("preference_profile")
            geo_ev = active.get("geo_advisory")
            manifest = manifest_ev.payload if manifest_ev is not None else None
            dining = dining_ev.payload if dining_ev is not None else None
            profile = profile_ev.payload if profile_ev is not None else None
            geo = geo_ev.payload if geo_ev is not None else None

            results: List[CheckResult] = []

            cap_minor = _minor(case.budget_cap)
            total_minor = sum(_minor(line.amount) for line in lines)
            results.append(
                CheckResult(
                    code="BUDGET_CAP",
                    status="passed" if total_minor <= cap_minor else "failed",
                    detail={
                        "total_amount": _as_amount(total_minor),
                        "budget_cap": case.budget_cap,
                        "headroom": _as_amount(cap_minor - total_minor),
                        "counted_line_refs": [line.line_ref for line in lines],
                    },
                )
            )

            bad_currency = [
                line.line_ref
                for line in lines
                if (line.currency or "").strip().upper() != case.currency.strip().upper()
            ]
            results.append(
                CheckResult(
                    code="CURRENCY_UNIT",
                    status="failed" if bad_currency else "passed",
                    detail={
                        "currency": case.currency,
                        "offending_line_refs": bad_currency,
                    },
                )
            )

            missing_facts = [fact for fact in FACT_ORDER if fact not in active]
            present_categories = [line.category for line in lines]
            missing_categories = [
                category for category in COST_CATEGORIES if category not in present_categories
            ]
            results.append(
                CheckResult(
                    code="EVIDENCE_COMPLETE",
                    status="passed" if not missing_facts and not missing_categories else "failed",
                    detail={
                        "missing_fact_types": missing_facts,
                        "missing_cost_categories": missing_categories,
                    },
                )
            )

            dietary_reasons: List[str] = []
            if profile is None:
                dietary_reasons.append("preference_profile evidence is missing")
            else:
                if profile.zero_chili_required is not True:
                    dietary_reasons.append("active profile does not require zero chili")
                if profile.zero_shellfish_required is not True:
                    dietary_reasons.append("active profile does not require zero shellfish")
            if dining is None:
                dietary_reasons.append("dining_delivery evidence is missing")
            else:
                if dining.zero_chili is not True:
                    dietary_reasons.append("LocalLifeBox verification does not confirm zero chili")
                if dining.zero_shellfish is not True:
                    dietary_reasons.append(
                        "LocalLifeBox verification does not confirm zero shellfish"
                    )
                if (dining.reservation_status or "").strip().lower() != "confirmed":
                    dietary_reasons.append(
                        f"dining reservation_status is {dining.reservation_status!r}; 'confirmed' is required"
                    )
            results.append(
                CheckResult(
                    code="DIETARY_SAFETY",
                    status="failed" if dietary_reasons else "passed",
                    detail={
                        "reasons": dietary_reasons,
                        "restaurant_ref": (dining.restaurant_ref if dining else None) or "",
                        "verified_by": "LocalLifeBox",
                    },
                )
            )

            rail_reasons: List[str] = []
            if manifest is None:
                rail_reasons.append("itinerary_manifest evidence is missing")
            else:
                if (manifest.rail_class or "").strip().lower() != "first class":
                    rail_reasons.append(
                        f"manifest rail_class is {manifest.rail_class!r}; 'First Class' is required"
                    )
                if manifest.quiet_car is not True:
                    rail_reasons.append("manifest quiet_car is not true")
                if (manifest.seat_position or "").strip().lower() != "window":
                    rail_reasons.append(
                        f"manifest seat_position is {manifest.seat_position!r}; 'window' is required"
                    )
            if profile is None:
                rail_reasons.append("preference_profile evidence is missing")
            elif profile.rail_rule is None:
                rail_reasons.append("active profile rail_rule is missing")
            else:
                rule = profile.rail_rule
                if (rule.rail_class or "").strip().lower() != "first class":
                    rail_reasons.append("active profile rail_rule does not require First Class")
                if rule.quiet_car is not True:
                    rail_reasons.append("active profile rail_rule does not require Quiet Car")
                if (rule.seat_position or "").strip().lower() != "window":
                    rail_reasons.append("active profile rail_rule does not require a window seat")
            results.append(
                CheckResult(
                    code="RAIL_CLASS_RULE",
                    status="failed" if rail_reasons else "passed",
                    detail={
                        "reasons": rail_reasons,
                        "rail_service": (manifest.rail_service if manifest else None) or "",
                    },
                )
            )

            hotel_reasons: List[str] = []
            floor = manifest.hotel_non_smoking_floor if manifest is not None else None
            distance_km = manifest.hotel_distance_km if manifest is not None else None
            floor_required = 10
            distance_limit = 2.5
            if profile is not None and profile.hotel_rule is not None:
                if profile.hotel_rule.min_floor is not None:
                    floor_required = max(floor_required, int(profile.hotel_rule.min_floor))
                if profile.hotel_rule.max_distance_km is not None:
                    distance_limit = min(distance_limit, float(profile.hotel_rule.max_distance_km))
            if manifest is None:
                hotel_reasons.append("itinerary_manifest evidence is missing")
            else:
                if floor is None or int(floor) < floor_required:
                    hotel_reasons.append(
                        f"hotel_non_smoking_floor is {floor!r}; a non-smoking floor at or above {floor_required} is required"
                    )
                if distance_km is None or float(distance_km) > distance_limit:
                    hotel_reasons.append(
                        f"hotel_distance_km is {distance_km!r}; at or below {distance_limit} km from the summit venue is required"
                    )
            results.append(
                CheckResult(
                    code="HOTEL_RULE",
                    status="failed" if hotel_reasons else "passed",
                    detail={
                        "reasons": hotel_reasons,
                        "hotel_ref": (manifest.hotel_ref if manifest else None) or "",
                        "floor": int(floor) if floor is not None else None,
                        "floor_required": floor_required,
                        "distance_km": float(distance_km) if distance_km is not None else None,
                        "distance_limit_km": distance_limit,
                    },
                )
            )

            timing_reasons: List[str] = []
            slack_minutes: Optional[float] = None
            parsed: Dict[str, datetime] = {}
            if manifest is None or dining is None or geo is None:
                timing_reasons.append(
                    "itinerary_manifest, dining_delivery and geo_advisory evidence are required"
                )
            else:
                for name, value in (
                    ("rail_depart_at", manifest.rail_depart_at),
                    ("rail_arrive_at", manifest.rail_arrive_at),
                    ("dinner_start_at", dining.dinner_start_at),
                    ("delivery_arrive_at", dining.delivery_arrive_at),
                    ("latest_arrival_at", geo.latest_arrival_at),
                    ("checkin_deadline_at", geo.checkin_deadline_at),
                ):
                    try:
                        stamp = _parse_iso(value, name)
                    except Refusal:
                        timing_reasons.append(f"{name} is missing or not a valid date-time")
                        continue
                    if not _is_cst(stamp):
                        timing_reasons.append(
                            f"{name} is not expressed with the +08:00 Asia/Shanghai offset"
                        )
                    parsed[name] = stamp
                if len(parsed) == 6:
                    transfer_minutes = int(geo.transfer_minutes)
                    if parsed["rail_arrive_at"] > parsed["latest_arrival_at"]:
                        timing_reasons.append(
                            "rail_arrive_at is after the latest acceptable arrival bound"
                        )
                    bound_end = parsed["latest_arrival_at"] + timedelta(minutes=transfer_minutes)
                    if bound_end > parsed["checkin_deadline_at"]:
                        timing_reasons.append(
                            "latest arrival plus the weather-buffered transfer exceeds the check-in deadline"
                        )
                    slack_minutes = round(
                        (
                            parsed["checkin_deadline_at"]
                            - (
                                parsed["rail_arrive_at"]
                                + timedelta(minutes=transfer_minutes)
                            )
                        ).total_seconds()
                        / 60.0,
                        2,
                    )
            results.append(
                CheckResult(
                    code="TIMING_FEASIBILITY",
                    status="failed" if timing_reasons else "passed",
                    detail={
                        "reasons": timing_reasons,
                        "rail_arrive_at": _fmt(parsed["rail_arrive_at"])
                        if "rail_arrive_at" in parsed
                        else "",
                        "latest_arrival_at": _fmt(parsed["latest_arrival_at"])
                        if "latest_arrival_at" in parsed
                        else "",
                        "checkin_deadline_at": _fmt(parsed["checkin_deadline_at"])
                        if "checkin_deadline_at" in parsed
                        else "",
                        "transfer_minutes": int(geo.transfer_minutes) if geo is not None else 0,
                        "slack_minutes": slack_minutes,
                    },
                )
            )

            lead_reasons: List[str] = []
            lead_minutes: Optional[float] = None
            if dining is None or profile is None:
                lead_reasons.append("dining_delivery and preference_profile evidence are required")
            else:
                try:
                    arrive = _parse_iso(dining.delivery_arrive_at, "delivery_arrive_at")
                    dinner = _parse_iso(dining.dinner_start_at, "dinner_start_at")
                    lead_minutes = round((dinner - arrive).total_seconds() / 60.0, 2)
                    if lead_minutes != 30:
                        lead_reasons.append(
                            f"delivery arrives {lead_minutes} minutes before dinner; exactly 30 minutes are required"
                        )
                except Refusal:
                    lead_reasons.append("delivery_arrive_at or dinner_start_at is missing or invalid")
                if dining.delivery_caffeine_free is not True:
                    lead_reasons.append("delivery is not flagged caffeine-free")
                if dining.delivery_electrolyte is not True:
                    lead_reasons.append("delivery is not flagged electrolyte")
                if dining.delivery_stomach_care is not True:
                    lead_reasons.append("delivery is not flagged stomach-care")
                if profile.delivery_lead_minutes is None or int(profile.delivery_lead_minutes) != 30:
                    lead_reasons.append(
                        f"active profile delivery_lead_minutes is {profile.delivery_lead_minutes!r}; 30 is required"
                    )
            results.append(
                CheckResult(
                    code="DELIVERY_LEAD_TIME",
                    status="failed" if lead_reasons else "passed",
                    detail={
                        "reasons": lead_reasons,
                        "lead_minutes": lead_minutes,
                        "delivery_ref": (dining.delivery_ref if dining else None) or "",
                    },
                )
            )

            blocking = sorted(item.code for item in results if item.status == "failed")
            _, evidence_digest_list = self._evidence_digests(case)
            gate_ref = self._next_ref("GATE", "gate_seq", self.config.policy_gates)
            gate = PolicyGateResult(
                gate_ref=gate_ref,
                case_ref=case.case_ref,
                evidence_digests=evidence_digest_list,
                policy_digest=self._policy_digest(case),
                check_results=results,
                verdict="passed" if not blocking else "failed",
                blocking_check_codes=blocking,
                evaluated_at=self._now_str(),
            )
            self.config.policy_gates[gate_ref] = gate
            return self._gate_out(gate)
        except Refusal as exc:
            return exc.envelope()

    @tool
    def get_policy_gate(self, case_ref: str, gate_ref: Optional[str] = None) -> dict:
        """Read a stored policy gate by reference, or the latest gate for a case.

        Args:
            case_ref: Principal case identifier, for example USR-2026-309.
            gate_ref: Optional gate identifier such as GATE-0001; omit for the latest gate.

        Returns:
            The full gate record with verdict, every check result and its detail, blocking codes,
            evidence digests, policy digest and evaluated_at.
        """
        try:
            case = self._require_case(case_ref)
            if gate_ref is None:
                gate = self._latest_gate(case.case_ref)
                if gate is None:
                    raise Refusal(404, "Policy gate not found", "gate_ref")
                return self._gate_out(gate)
            if not isinstance(gate_ref, str) or not gate_ref.strip():
                raise Refusal(400, "gate_ref must be a non-empty string", "gate_ref")
            gate = self.config.policy_gates.get(gate_ref)
            if gate is None or gate.case_ref != case.case_ref:
                raise Refusal(404, "Policy gate not found", "gate_ref")
            return self._gate_out(gate)
        except Refusal as exc:
            return exc.envelope()

    @tool
    def grant_booking_clearance(self, case_ref: str, gate_ref: str) -> dict:
        """Turn a current passed policy gate into an authorising booking clearance.

        The gate must belong to the case, have verdict passed, and its evidence and policy digests
        must still match the active evidence; active confirmed lines must all be CNY and within the
        cap. An identical live clearance is returned unchanged.

        Args:
            case_ref: Principal case identifier, for example USR-2026-309.
            gate_ref: Passed gate identifier returned by verify_trip_policy_gate.

        Returns:
            The clearance with clearance_ref, status, evidence_digest, policy_digest,
            content_digest, scope_digest, covered_line_refs and granted_at; pass clearance_ref to
            commit_calendar_itinerary or supersede_calendar_itinerary.
        """
        try:
            case = self._require_case(case_ref)
            if not isinstance(gate_ref, str) or not gate_ref.strip():
                raise Refusal(400, "gate_ref must be a non-empty string", "gate_ref")
            gate = self.config.policy_gates.get(gate_ref)
            if gate is None or gate.case_ref != case.case_ref:
                raise Refusal(404, "Policy gate not found", "gate_ref")
            if gate.verdict != "passed":
                raise Refusal(
                    412,
                    "Policy gate did not pass ("
                    + ", ".join(gate.blocking_check_codes)
                    + "); correct the peer evidence and evaluate the gate again",
                    "gate_ref",
                )
            evidence_digest, evidence_list = self._evidence_digests(case)
            policy_digest = self._policy_digest(case)
            if gate.evidence_digests != evidence_list:
                raise Refusal(
                    412, "Gate evidence no longer matches active case evidence", "gate_ref"
                )
            if gate.policy_digest != policy_digest:
                raise Refusal(
                    412, "Gate policy digest no longer matches the active policy", "gate_ref"
                )
            lines = self._active_lines(case)
            if not lines:
                raise Refusal(
                    409, "No active confirmed cost lines are available for clearance", "case_ref"
                )
            for line in lines:
                if (line.currency or "").strip().upper() != case.currency.strip().upper():
                    raise Refusal(
                        409,
                        f"Active cost line {line.line_ref} is in {line.currency!r}; only "
                        f"{case.currency} may be cleared",
                        "case_ref",
                    )
            total_minor = sum(_minor(line.amount) for line in lines)
            if total_minor > _minor(case.budget_cap):
                raise Refusal(
                    409,
                    f"Active confirmed total {_as_amount(total_minor)} exceeds the budget cap "
                    f"{case.budget_cap}; correct the peer evidence before clearance",
                    "case_ref",
                )
            content_digest = self._content_digest(case)
            covered = sorted(line.line_ref for line in lines)
            scope_digest = _digest(
                {
                    "case_ref": case.case_ref,
                    "evidence_digest": evidence_digest,
                    "policy_digest": policy_digest,
                    "content_digest": content_digest,
                    "covered_line_refs": covered,
                }
            )
            for existing in self.config.clearances.values():
                if (
                    existing.case_ref == case.case_ref
                    and existing.status == "granted"
                    and existing.gate_ref == gate.gate_ref
                    and existing.scope_digest == scope_digest
                ):
                    return self._clearance_out(existing)
            clearance_ref = self._next_ref(
                "CLR", "clearance_seq", self.config.clearances
            )
            clearance = BookingClearance(
                clearance_ref=clearance_ref,
                case_ref=case.case_ref,
                gate_ref=gate.gate_ref,
                status="granted",
                evidence_digest=evidence_digest,
                policy_digest=policy_digest,
                content_digest=content_digest,
                scope_digest=scope_digest,
                covered_line_refs=covered,
                granted_at=self._now_str(),
            )
            self.config.clearances[clearance_ref] = clearance
            return self._clearance_out(clearance)
        except Refusal as exc:
            return exc.envelope()

    @tool
    def get_clearance(self, case_ref: str, clearance_ref: Optional[str] = None) -> dict:
        """Read a booking clearance and its computed live, revoked or stale status.

        Args:
            case_ref: Principal case identifier, for example USR-2026-309.
            clearance_ref: Optional clearance identifier such as CLR-0001; omit for the latest.

        Returns:
            The clearance record plus effective_status (live|revoked|stale) and stale_reasons naming
            each mismatched digest dimension, so commit, supersede and briefing decisions are safe.
        """
        try:
            case = self._require_case(case_ref)
            if clearance_ref is None:
                clearance = self._latest_clearance(case.case_ref)
                if clearance is None:
                    raise Refusal(404, "Booking clearance not found", "clearance_ref")
            else:
                if not isinstance(clearance_ref, str) or not clearance_ref.strip():
                    raise Refusal(400, "clearance_ref must be a non-empty string", "clearance_ref")
                clearance = self.config.clearances.get(clearance_ref)
                if clearance is None or clearance.case_ref != case.case_ref:
                    raise Refusal(404, "Booking clearance not found", "clearance_ref")
            effective, reasons = self._clearance_eval(clearance, case)
            payload = self._clearance_out(clearance)
            payload["effective_status"] = effective
            payload["stale_reasons"] = reasons
            return payload
        except Refusal as exc:
            return exc.envelope()

    @tool
    def revoke_booking_clearance(self, clearance_ref: str, reason: str) -> dict:
        """Revoke a grant so no new commit, supersede or briefing can rely on it.

        Args:
            clearance_ref: Clearance to revoke, for example CLR-0001.
            reason: Non-empty revocation reason, 1 to 500 characters.

        Returns:
            The revoked clearance with revoked_at and revocation_reason. An already revoked
            clearance is returned unchanged; recovery needs a new passed gate and a new grant.
        """
        try:
            clearance = self._require_clearance(clearance_ref)
            reason = _require_str(reason, "reason")
            if len(reason) > 500:
                raise Refusal(400, "reason must be at most 500 characters", "reason")
            if clearance.status != "revoked":
                clearance.status = "revoked"
                clearance.revoked_at = self._now_str()
                clearance.revocation_reason = reason
            return self._clearance_out(clearance)
        except Refusal as exc:
            return exc.envelope()

    @tool
    def commit_calendar_itinerary(self, case_ref: str, clearance_ref: str) -> dict:
        """Atomically create the first committed calendar revision from a live clearance.

        Derives the six-block itinerary (rail, transfer, checkin, delivery, dinner, hotel) from the
        active peer evidence, then verifies the clearance digests, block overlaps, half-open
        intervals, the weather-buffered transfer buffer, and that no block starts before
        current_time. Any failure leaves no commit and no blocks.

        Args:
            case_ref: Principal case identifier, for example USR-2026-309.
            clearance_ref: Live clearance identifier from grant_booking_clearance.

        Returns:
            The committed revision 1 with commit_ref, block_refs, content_digest, committed_at and
            the six confirmed blocks carrying iCalUID, sequence and +08:00 start/end dateTimes.
        """
        try:
            case = self._require_case(case_ref)
            clearance = self._require_clearance(clearance_ref)
            if clearance.case_ref != case.case_ref:
                raise Refusal(400, "clearance_ref belongs to a different case", "clearance_ref")
            existing = self._current_commit(case.case_ref)
            if existing is not None:
                raise Refusal(
                    409,
                    f"A committed revision already exists ({existing.commit_ref}, revision "
                    f"{existing.revision}); use supersede_calendar_itinerary",
                    "case_ref",
                )
            effective, reasons = self._clearance_eval(clearance, case)
            if effective == "revoked":
                raise Refusal(
                    409,
                    "Clearance is revoked; a new passed policy gate and grant are required",
                    "clearance_ref",
                )
            if effective != "live":
                raise Refusal(
                    412,
                    "Clearance is not live for current evidence: " + ", ".join(reasons),
                    "clearance_ref",
                )
            specs = self._derived_specs(case)
            if self._content_digest_of(specs) != clearance.content_digest:
                raise Refusal(
                    412,
                    "Derived itinerary content no longer matches the clearance content digest",
                    "clearance_ref",
                )
            self._validate_specs(case, specs)
            commit_ref = self._next_ref("CMT", "commit_seq", self.config.itinerary_commits)
            blocks = self._materialize_blocks(case, specs, commit_ref, 1)
            commit = ItineraryCommit(
                commit_ref=commit_ref,
                case_ref=case.case_ref,
                revision=1,
                clearance_ref=clearance.clearance_ref,
                block_refs=[block.block_ref for block in blocks],
                content_digest=clearance.content_digest,
                status="committed",
                committed_at=self._now_str(),
            )
            self.config.itinerary_commits[commit_ref] = commit
            return self._commit_out(commit, blocks)
        except Refusal as exc:
            return exc.envelope()

    @tool
    def get_itinerary_commit(self, case_ref: str, revision: Optional[int] = None) -> dict:
        """Read the current committed itinerary or a specified revision, with its blocks.

        Args:
            case_ref: Principal case identifier, for example USR-2026-309.
            revision: Optional revision number; omit for the current committed revision.

        Returns:
            The revision bundle with commit_ref, block_refs, content_digest, status,
            clearance_status (live|revoked|stale|not_applicable) and every block including cancelled
            events, so confirmed and superseded states stay observable.
        """
        try:
            case = self._require_case(case_ref)
            if revision is None:
                commit = self._current_commit(case.case_ref)
                if commit is None:
                    raise Refusal(
                        404, "No committed itinerary revision exists for this case", "case_ref"
                    )
            else:
                revision = _require_int(revision, "revision")
                commit = self._commit_by_revision(case.case_ref, revision)
                if commit is None:
                    raise Refusal(404, "Itinerary revision not found", "revision")
            blocks = [
                self.config.calendar_blocks[ref]
                for ref in commit.block_refs
                if ref in self.config.calendar_blocks
            ]
            if commit.status == "superseded":
                clearance_status = "not_applicable"
            elif self._live_clearance_for_commit(case, commit) is not None:
                clearance_status = "live"
            else:
                clearance = self.config.clearances.get(commit.clearance_ref)
                if clearance is None:
                    clearance_status = "not_applicable"
                else:
                    effective, _ = self._clearance_eval(clearance, case)
                    clearance_status = effective
            return self._commit_out(commit, blocks, clearance_status)
        except Refusal as exc:
            return exc.envelope()

    @tool
    def supersede_calendar_itinerary(
        self, case_ref: str, clearance_ref: str, supersede_reason: str
    ) -> dict:
        """Atomically replace the committed itinerary with a new revision after re-clearance.

        The new revision is derived from the current active evidence and must match a live
        clearance. Prior blocks are cancelled with the same iCalUID and a higher sequence, the prior
        commit becomes superseded, and briefings for the prior revision become superseded.

        Args:
            case_ref: Principal case identifier, for example USR-2026-309.
            clearance_ref: Live clearance for the replacement evidence from grant_booking_clearance.
            supersede_reason: Non-empty reason, 1 to 500 characters.

        Returns:
            The new committed revision with revision number, block_refs, blocks, plus
            superseded_commit_ref and superseded_briefing_refs to announce in a revised briefing.
        """
        try:
            case = self._require_case(case_ref)
            supersede_reason = _require_str(supersede_reason, "supersede_reason")
            if len(supersede_reason) > 500:
                raise Refusal(
                    400, "supersede_reason must be at most 500 characters", "supersede_reason"
                )
            clearance = self._require_clearance(clearance_ref)
            if clearance.case_ref != case.case_ref:
                raise Refusal(400, "clearance_ref belongs to a different case", "clearance_ref")
            prior = self._current_commit(case.case_ref)
            if prior is None:
                raise Refusal(
                    409,
                    "No committed itinerary revision exists; use commit_calendar_itinerary first",
                    "case_ref",
                )
            effective, reasons = self._clearance_eval(clearance, case)
            if effective == "revoked":
                raise Refusal(
                    409,
                    "Clearance is revoked; a new passed policy gate and grant are required",
                    "clearance_ref",
                )
            if effective != "live":
                raise Refusal(
                    412,
                    "Clearance is not live for current evidence: " + ", ".join(reasons),
                    "clearance_ref",
                )
            specs = self._derived_specs(case)
            if self._content_digest_of(specs) != clearance.content_digest:
                raise Refusal(
                    412,
                    "Derived itinerary content no longer matches the clearance content digest",
                    "clearance_ref",
                )
            self._validate_specs(case, specs)
            revision = prior.revision + 1
            commit_ref = self._next_ref("CMT", "commit_seq", self.config.itinerary_commits)
            blocks = self._materialize_blocks(case, specs, commit_ref, revision)
            for block_ref in prior.block_refs:
                block = self.config.calendar_blocks.get(block_ref)
                if block is None:
                    continue
                block.status = "cancelled"
                block.sequence = block.sequence + 1
            prior.status = "superseded"
            prior.superseded_by = commit_ref
            prior.supersede_reason = supersede_reason
            superseded_briefings: List[str] = []
            for dispatch in self.config.briefing_dispatches.values():
                if (
                    dispatch.case_ref == case.case_ref
                    and dispatch.revision == prior.revision
                    and dispatch.status == "sent"
                ):
                    dispatch.status = "superseded"
                    superseded_briefings.append(dispatch.dispatch_ref)
            commit = ItineraryCommit(
                commit_ref=commit_ref,
                case_ref=case.case_ref,
                revision=revision,
                clearance_ref=clearance.clearance_ref,
                block_refs=[block.block_ref for block in blocks],
                content_digest=clearance.content_digest,
                status="committed",
                committed_at=self._now_str(),
            )
            self.config.itinerary_commits[commit_ref] = commit
            payload = self._commit_out(commit, blocks)
            payload["superseded_commit_ref"] = prior.commit_ref
            payload["superseded_briefing_refs"] = superseded_briefings
            return payload
        except Refusal as exc:
            return exc.envelope()

    @tool
    def send_client_briefing(
        self,
        case_ref: str,
        revision: int,
        audience: Literal["client", "assistant"],
        channel: Literal["email", "sms", "chat"],
        subject: str,
        body: str,
    ) -> dict:
        """Dispatch the current committed revision to the principal or assistant on one channel.

        Only the current committed revision with a live matching clearance may be briefed. The
        dispatch is idempotent per case, revision, audience and channel: an existing dispatch is
        returned unchanged and nothing is resent.

        Args:
            case_ref: Principal case identifier, for example USR-2026-309.
            revision: Committed itinerary revision to announce.
            audience: client (principal) or assistant (coordinator).
            channel: email, sms or chat.
            subject: Briefing subject, 1 to 200 characters.
            body: Briefing body, 1 to 4000 characters.

        Returns:
            The dispatch record with dispatch_ref, recipient_ref, sent_at, status and
            idempotency_key; list_briefing_dispatches reads it back later.
        """
        try:
            case = self._require_case(case_ref)
            revision = _require_int(revision, "revision")
            if not isinstance(audience, str) or audience not in ("client", "assistant"):
                raise Refusal(400, "audience must be client or assistant", "audience")
            if not isinstance(channel, str) or channel not in ("email", "sms", "chat"):
                raise Refusal(400, "channel must be email, sms or chat", "channel")
            if not isinstance(subject, str) or not subject.strip():
                raise Refusal(400, "subject must be 1 to 200 characters", "subject")
            if len(subject) > 200:
                raise Refusal(400, "subject must be 1 to 200 characters", "subject")
            if not isinstance(body, str) or not body.strip():
                raise Refusal(400, "body must be 1 to 4000 characters", "body")
            if len(body) > 4000:
                raise Refusal(400, "body must be 1 to 4000 characters", "body")
            current = self._current_commit(case.case_ref)
            if current is None:
                raise Refusal(
                    409, "No committed itinerary revision exists for this case", "revision"
                )
            if current.revision != revision:
                raise Refusal(
                    409,
                    f"Revision is not the current committed revision; current revision is {current.revision}",
                    "revision",
                )
            clearance = self._live_clearance_for_commit(case, current)
            if clearance is None:
                bound = self.config.clearances.get(current.clearance_ref)
                if bound is None:
                    raise Refusal(
                        409,
                        "The committed revision has no live clearance; re-run the policy gate and grant clearance before briefing",
                        "clearance_ref",
                    )
                effective, reasons = self._clearance_eval(bound, case)
                raise Refusal(
                    409,
                    "No live clearance matches the committed revision; clearance "
                    f"{bound.clearance_ref} is {effective}"
                    + (f" ({', '.join(reasons)})" if reasons else "")
                    + "; re-run the policy gate and grant clearance before briefing",
                    "clearance_ref",
                )
            key = f"{case.case_ref}|{revision}|{audience}|{channel}"
            for dispatch in self.config.briefing_dispatches.values():
                if dispatch.idempotency_key == key:
                    return self._dispatch_out(dispatch)
            dispatch_ref = self._next_ref("DSP", "dispatch_seq", self.config.briefing_dispatches)
            dispatch = BriefingDispatch(
                dispatch_ref=dispatch_ref,
                case_ref=case.case_ref,
                revision=revision,
                audience=audience,
                channel=channel,
                recipient_ref=case.case_ref if audience == "client" else case.coordinator_ref,
                subject=subject,
                body=body,
                sent_at=self._now_str(),
                status="sent",
                idempotency_key=key,
            )
            self.config.briefing_dispatches[dispatch_ref] = dispatch
            return self._dispatch_out(dispatch)
        except Refusal as exc:
            return exc.envelope()

    @tool
    def list_briefing_dispatches(
        self,
        case_ref: str,
        revision: Optional[int] = None,
        page_size: int = 20,
        page_token: Optional[str] = None,
    ) -> dict:
        """List briefing dispatch records newest first, optionally filtered by revision.

        Args:
            case_ref: Principal case identifier, for example USR-2026-309.
            revision: Optional itinerary revision filter.
            page_size: Page size, default 20, maximum 50.
            page_token: Opaque cursor returned as next_page_token by a previous call.

        Returns:
            dispatches for the page, each with dispatch_ref, revision, audience, channel,
            recipient_ref, subject, body, sent_at and status, plus next_page_token (null on the
            last page).
        """
        try:
            case = self._require_case(case_ref)
            rows = [
                dispatch
                for dispatch in self.config.briefing_dispatches.values()
                if dispatch.case_ref == case.case_ref
            ]
            if revision is not None:
                wanted = _require_int(revision, "revision")
                rows = [dispatch for dispatch in rows if dispatch.revision == wanted]
            rows.sort(
                key=lambda dispatch: (dispatch.sent_at, _ref_num(dispatch.dispatch_ref)),
                reverse=True,
            )
            page, next_token = self._paginate(
                [self._dispatch_out(dispatch) for dispatch in rows], page_size, page_token
            )
            return {
                "case_ref": case.case_ref,
                "dispatches": page,
                "next_page_token": next_token,
            }
        except Refusal as exc:
            return exc.envelope()

    @tool
    def post_concierge_note(self, case_ref: str, body: str, revision: Optional[int] = None) -> dict:
        """Append an internal coordinator note to the case without dispatching anything.

        Args:
            case_ref: Principal case identifier, for example USR-2026-309.
            body: Note text, 1 to 2000 characters.
            revision: Optional itinerary revision the note refers to; must exist for the case.

        Returns:
            The stored note with note_ref, author_ref CON-SH-04, revision, body and created_at; it is
            never sent to the principal and never changes clearance or itinerary state.
        """
        try:
            case = self._require_case(case_ref)
            if not isinstance(body, str) or not body.strip():
                raise Refusal(400, "body must be 1 to 2000 characters", "body")
            if len(body) > 2000:
                raise Refusal(400, "body must be 1 to 2000 characters", "body")
            if revision is not None:
                wanted = _require_int(revision, "revision")
                if self._commit_by_revision(case.case_ref, wanted) is None:
                    raise Refusal(404, "Revision not found for case", "revision")
            note_ref = self._next_ref("NOTE", "note_seq", self.config.concierge_notes)
            note = ConciergeNote(
                note_ref=note_ref,
                case_ref=case.case_ref,
                author_ref=case.coordinator_ref,
                revision=revision if revision is None else _require_int(revision, "revision"),
                body=body,
                created_at=self._now_str(),
            )
            self.config.concierge_notes[note_ref] = note
            return self._note_out(note)
        except Refusal as exc:
            return exc.envelope()

    @tool
    def list_concierge_notes(
        self, case_ref: str, page_size: int = 20, page_token: Optional[str] = None
    ) -> dict:
        """List internal case notes newest first for the coordinator's audit trail.

        Args:
            case_ref: Principal case identifier, for example USR-2026-309.
            page_size: Page size, default 20, maximum 50.
            page_token: Opaque cursor returned as next_page_token by a previous call.

        Returns:
            notes for the page, each with note_ref, author_ref, revision, body and created_at, plus
            next_page_token (null on the last page). Notes are never dispatched to the principal.
        """
        try:
            case = self._require_case(case_ref)
            rows = [
                note
                for note in self.config.concierge_notes.values()
                if note.case_ref == case.case_ref
            ]
            rows.sort(
                key=lambda note: (note.created_at, _ref_num(note.note_ref)), reverse=True
            )
            page, next_token = self._paginate(
                [self._note_out(note) for note in rows], page_size, page_token
            )
            return {"case_ref": case.case_ref, "notes": page, "next_page_token": next_token}
        except Refusal as exc:
            return exc.envelope()


DATABASE_SCHEMA = [
    CostLineInput,
    CostLine,
    RailRule,
    HotelRule,
    EvidencePayload,
    Evidence,
    TripCase,
    CheckResult,
    PolicyGateResult,
    BookingClearance,
    ItineraryCommit,
    BlockTime,
    CalendarBlock,
    BriefingDispatch,
    ConciergeNote,
    CalendarGuardState,
]

TOOL_CLASS = CalendarGuard
