"""GridOpsHub: grid operations lead console for ERCOT/OpenADR demand-response events.

The console owns numbered demand-response event lifecycles, a seeded ERCOT/OpenADR/
NERC/local-SOP/tariff procedure corpus, a feeder/DER topology graph, versioned draft
dispatch plans, append-only shift memory and versioned event digests. It never grants
switching permits, allocates tenant quotas, settles money or edits telemetry files.
"""

import math
import re
from datetime import datetime, timezone
from decimal import Decimal, ROUND_HALF_UP
from typing import Dict, List, Literal, Optional, Union
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field

from src.utils.decorator import tool

# --------------------------------------------------------------------------------------
# Constants and shared catalogues
# --------------------------------------------------------------------------------------

TZ = ZoneInfo("America/Chicago")
GRID_ZONE = "ERCOT-SOUTH-AUSTIN"
THREE_DP = Decimal("0.001")

NODE_TYPES = (
    "SUBSTATION",
    "FEEDER",
    "TRANSFORMER",
    "SWITCH",
    "RELAY",
    "BESS",
    "SOLAR_INVERTER",
    "LOAD",
    "METER",
)
RELATION_TYPES = ("FEEDS", "SERVED_BY", "SECTIONALIZES", "PROTECTED_BY", "MEASURES")
SOURCE_FAMILIES = (
    "ERCOT_NODAL_PROTOCOLS",
    "OPENADR_2_0B",
    "NERC_STANDARD",
    "LOCAL_SOP",
    "RETAIL_TARIFF",
    "MARKET_PROCEDURE",
)
SYSTEMS = ("GridOpsHub", "PowerCalc", "SwitchyardGate", "ScadaBox", "FlexBroker")
PURPOSES = (
    "CALCULATION",
    "PERMIT",
    "STAGED_SCHEDULE",
    "QUOTA_ALLOCATION",
    "ADVISORY",
    "TELEMETRY_FILE",
    "OTHER",
)
ENTRY_TYPES = ("OBSERVATION", "DECISION", "HANDOFF", "EVIDENCE", "STATUS_CHANGE")
REQUIRED_DIGEST_PURPOSES = (
    "CALCULATION",
    "PERMIT",
    "STAGED_SCHEDULE",
    "QUOTA_ALLOCATION",
    "ADVISORY",
)
VERSIONED_PURPOSES = ("CALCULATION", "ADVISORY")

JsonScalar = Union[str, int, float, bool, None]

_TOKEN_RE = re.compile(r"[a-z0-9]+")


class _Refusal(Exception):
    """Internal controlled refusal carrying the public error envelope fields."""

    def __init__(self, code: str, message: str, field: Optional[str] = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field


def _fail(code: str, message: str, field: Optional[str] = None):
    raise _Refusal(code, message, field)


def _err(code: str, message: str, field: Optional[str] = None) -> Dict[str, str]:
    error = {"code": code, "message": message}
    if field:
        error["field"] = field
    return {"success": False, "error": error}


# --------------------------------------------------------------------------------------
# Small validation helpers (the runtime passes decoded arguments without coercion)
# --------------------------------------------------------------------------------------


def _require_int(value, field: str, minimum: Optional[int] = None, maximum: Optional[int] = None) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        _fail("INVALID_ARGUMENT", f"{field} must be an integer", field)
    if minimum is not None and value < minimum:
        _fail("INVALID_ARGUMENT", f"{field} must be at least {minimum}", field)
    if maximum is not None and value > maximum:
        _fail("INVALID_ARGUMENT", f"{field} must be at most {maximum}", field)
    return value


def _require_number(
    value,
    field: str,
    minimum: Optional[float] = None,
    maximum: Optional[float] = None,
    strictly_positive: bool = False,
) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        _fail("INVALID_ARGUMENT", f"{field} must be a number", field)
    number = float(value)
    if not math.isfinite(number):
        _fail("INVALID_ARGUMENT", f"{field} must be a finite number", field)
    if strictly_positive and number <= 0.0:
        _fail("INVALID_ARGUMENT", f"{field} must be greater than zero", field)
    if minimum is not None and number < minimum:
        _fail("INVALID_ARGUMENT", f"{field} must be at least {minimum}", field)
    if maximum is not None and number > maximum:
        _fail("INVALID_ARGUMENT", f"{field} must be at most {maximum}", field)
    return number


def _require_str(value, field: str, min_len: int = 1, max_len: Optional[int] = None) -> str:
    if not isinstance(value, str):
        _fail("INVALID_ARGUMENT", f"{field} must be a string", field)
    if field in ("event_id", "campus_id", "feeder_id", "node_id", "procedure_id", "summary", "text", "reason"):
        if len(value.strip()) < min_len:
            _fail("INVALID_ARGUMENT", f"{field} must not be blank", field)
    elif len(value) < min_len:
        _fail("INVALID_ARGUMENT", f"{field} must be at least {min_len} characters", field)
    if max_len is not None and len(value) > max_len:
        _fail("INVALID_ARGUMENT", f"{field} must be at most {max_len} characters", field)
    return value


def _require_choice(value, field: str, choices) -> str:
    if not isinstance(value, str):
        _fail("INVALID_ARGUMENT", f"{field} must be a string", field)
    if value not in choices:
        _fail("INVALID_ARGUMENT", f"unknown {field} {value!r}", field)
    return value


def _d(value) -> Decimal:
    return Decimal(str(value))


def _q3(value: Decimal) -> float:
    return float(value.quantize(THREE_DP, rounding=ROUND_HALF_UP))


def _has_at_most_three_decimals(value: float) -> bool:
    decimal = _d(value)
    return decimal == decimal.quantize(THREE_DP)


def _tokens(text: str) -> List[str]:
    return [tok for tok in _TOKEN_RE.findall(text.lower()) if len(tok) > 1]


def _dedup(items: List[str]) -> List[str]:
    seen: List[str] = []
    for item in items:
        if item not in seen:
            seen.append(item)
    return seen


def _bm25(docs, query_terms: List[str], k1: float = 1.5, b: float = 0.75) -> Dict[str, float]:
    """Deterministic BM25 ranking over (key, term-frequency map, document length) tuples."""
    terms = _dedup(query_terms)
    scores: Dict[str, float] = {}
    if not docs or not terms:
        return {key: 0.0 for key, _tf, _dl in docs}
    total = len(docs)
    avgdl = sum(dl for _key, _tf, dl in docs) / total
    if avgdl <= 0:
        avgdl = 1.0
    doc_frequency: Dict[str, int] = {}
    for term in terms:
        count = 0
        for _key, tf, _dl in docs:
            if tf.get(term, 0.0) > 0.0:
                count += 1
        doc_frequency[term] = count
    for key, tf, dl in docs:
        score = 0.0
        norm = 1.0 - b + b * (dl / avgdl)
        for term in terms:
            freq = tf.get(term, 0.0)
            if freq <= 0.0:
                continue
            df = doc_frequency[term]
            idf = math.log(1.0 + (total - df + 0.5) / (df + 0.5))
            score += idf * (freq * (k1 + 1.0)) / (freq + k1 * norm)
        scores[key] = score
    return scores


def _parse_instant(value, field: str) -> datetime:
    if not isinstance(value, str) or not value.strip():
        _fail("INVALID_ARGUMENT", f"{field} must be an ISO-8601 instant string", field)
    text = value.strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        _fail("INVALID_ARGUMENT", f"{field} must be an ISO-8601 instant such as 2026-07-20T20:00:00Z", field)
    if parsed.tzinfo is None:
        _fail("INVALID_ARGUMENT", f"{field} must include a UTC offset or a trailing Z", field)
    return parsed.astimezone(timezone.utc)


def _utc_z(moment: datetime) -> str:
    moment = moment.astimezone(timezone.utc)
    if moment.microsecond:
        return moment.isoformat().replace("+00:00", "Z")
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


def _local_window(start: datetime, end: datetime) -> str:
    local_start = start.astimezone(TZ)
    local_end = end.astimezone(TZ)
    if local_start.date() == local_end.date():
        return (
            f"{local_start.date().isoformat()} "
            f"{local_start.strftime('%H:%M')}-{local_end.strftime('%H:%M')} {local_end.tzname()}"
        )
    return (
        f"{local_start.date().isoformat()} {local_start.strftime('%H:%M')} - "
        f"{local_end.date().isoformat()} {local_end.strftime('%H:%M')} {local_end.tzname()}"
    )


def _valid_date(value, field: str) -> str:
    if not isinstance(value, str):
        _fail("INVALID_ARGUMENT", f"{field} must be a YYYY-MM-DD date string", field)
    try:
        parsed = datetime.strptime(value, "%Y-%m-%d").date()
    except ValueError:
        _fail("INVALID_ARGUMENT", f"{field} must be a YYYY-MM-DD date", field)
    if parsed.isoformat() != value:
        _fail("INVALID_ARGUMENT", f"{field} must be a zero-padded YYYY-MM-DD date", field)
    return value


# --------------------------------------------------------------------------------------
# Pydantic v2 state models
# --------------------------------------------------------------------------------------


class GridProcedure(BaseModel):
    """Immutable authority document in the ERCOT/OpenADR/NERC/local procedure corpus."""

    procedure_id: str = Field(description="Stable procedure identifier such as SOP-BESS-010.")
    title: str = Field(description="Document title used in search ranking and display.")
    source_family: Literal[
        "ERCOT_NODAL_PROTOCOLS",
        "OPENADR_2_0B",
        "NERC_STANDARD",
        "LOCAL_SOP",
        "RETAIL_TARIFF",
        "MARKET_PROCEDURE",
    ] = Field(description="Publishing family of the document.")
    revision: str = Field(description="Revision label of the seeded document.")
    effective_date: str = Field(description="Date from which the revision applies, YYYY-MM-DD.")
    citation: str = Field(description="Named document or section the seeded prose is attributed to.")
    clause_refs: List[str] = Field(default_factory=list, description="Clause or field names relevant to the rule.")
    applies_to_node_types: List[str] = Field(default_factory=list, description="Applicable GridNode node types.")
    tags: List[str] = Field(default_factory=list, description="Searchable topic tags.")
    body_text: str = Field(description="Searchable prose stating the rule and its operational practice.")
    related_procedure_ids: List[str] = Field(default_factory=list, description="Related procedure_id values.")


class GridNode(BaseModel):
    """One vertex of the feeder/DER topology graph and the local dispatch-limit reference."""

    node_id: str = Field(description="Stable node identifier such as BESS-ATX-01.")
    name: str = Field(description="Human-readable asset or graph vertex name.")
    node_type: Literal[
        "SUBSTATION",
        "FEEDER",
        "TRANSFORMER",
        "SWITCH",
        "RELAY",
        "BESS",
        "SOLAR_INVERTER",
        "LOAD",
        "METER",
    ] = Field(description="Topology vertex kind.")
    parent_id: Optional[str] = Field(default=None, description="Parent node_id, null at the substation root.")
    feeder_id: Optional[str] = Field(default=None, description="Feeder membership identifier, null for SUBSTATION.")
    campus_id: Optional[str] = Field(default=None, description="Campus identifier, null for SUBSTATION.")
    voltage_kv: Optional[float] = Field(default=None, description="Reference voltage in kV.")
    rating_mva: Optional[float] = Field(default=None, description="Facility rating in MVA.")
    ampacity_a: Optional[int] = Field(default=None, description="Feeder ampacity in amperes.")
    nameplate_mwh: Optional[float] = Field(default=None, description="BESS nameplate energy in MWh.")
    max_continuous_discharge_mw: Optional[float] = Field(default=None, description="Maximum continuous discharge in MW.")
    reserve_floor_pct: Optional[float] = Field(default=None, description="BESS minimum reserve state of charge in percent.")
    round_trip_efficiency_pct: Optional[float] = Field(default=None, description="BESS usable delivered discharge efficiency in percent.")
    curtailable_mw: Optional[float] = Field(default=None, description="Curtailable load capacity in MW.")
    quota_owner: Optional[str] = Field(default=None, description="Label of the quota-owning console for flexible loads.")
    switching_state: Literal["IN_SERVICE", "OPEN", "DERATED", "ISOLATED"] = Field(
        default="IN_SERVICE", description="Reference switching state snapshot."
    )
    summary: str = Field(default="", description="Short searchable description used by keyword retrieval.")
    tags: List[str] = Field(default_factory=list, description="Searchable tags.")


class GridEdge(BaseModel):
    """A directed relation between two topology vertices."""

    edge_id: str = Field(description="Stable edge identifier such as E-01.")
    from_node_id: str = Field(description="Source node_id of the relation.")
    to_node_id: str = Field(description="Target node_id of the relation.")
    relation_type: Literal["FEEDS", "SERVED_BY", "SECTIONALIZES", "PROTECTED_BY", "MEASURES"] = Field(
        description="Relation kind."
    )


class ExternalEventRef(BaseModel):
    """Recorded OpenADR-style external identity of an event; recorded, never acted on."""

    source: str = Field(default="OPENADR_2_0B", description="Source protocol or program label.")
    external_event_id: str = Field(description="External event identifier, equal to event_id by default.")
    modification_number: int = Field(default=0, description="OpenADR modificationNumber, 0 at receipt.")


class Allocation(BaseModel):
    """One resource allocation inside a dispatch plan version."""

    node_id: str = Field(description="Controlled BESS or LOAD node identifier.")
    mw: float = Field(description="Planned curtailment or discharge in MW, at most 3 decimals.")
    hours: float = Field(description="Allocation duration in hours, at most 3 decimals.")
    mwh: float = Field(description="Energy in MWh, mw x hours to 3 decimals.")


class BasisCalculationRef(BaseModel):
    """Citation of a peer calculation version."""

    record_id: str = Field(description="Peer calculation record identifier.")
    version: Optional[int] = Field(default=None, description="Peer calculation version, when known.")


class BasisPermitRef(BaseModel):
    """Citation of a peer switching permit."""

    record_id: str = Field(description="Peer permit record identifier.")
    valid_from_utc: Optional[str] = Field(default=None, description="Permit validity start instant, UTC.")
    valid_to_utc: Optional[str] = Field(default=None, description="Permit validity end instant, UTC.")


class BasisRefs(BaseModel):
    """Citation object attached to a dispatch plan version."""

    calculation: Optional[BasisCalculationRef] = Field(default=None, description="Cited peer calculation.")
    permit: Optional[BasisPermitRef] = Field(default=None, description="Cited peer switching permit.")
    telemetry_paths: List[str] = Field(default_factory=list, description="Cited telemetry file paths.")


class Citation(BaseModel):
    """A cited peer record or telemetry path."""

    system: Literal["GridOpsHub", "PowerCalc", "SwitchyardGate", "ScadaBox", "FlexBroker"] = Field(
        description="Owning console of the cited record."
    )
    record_id: str = Field(description="Identifier of the cited record.")
    version: Optional[int] = Field(default=None, description="Cited version, when the peer artifact is versioned.")
    path: Optional[str] = Field(default=None, description="Cited telemetry file path, when applicable.")


class DigestCitation(BaseModel):
    """A cited peer record with the digest role it plays."""

    system: Literal["GridOpsHub", "PowerCalc", "SwitchyardGate", "ScadaBox", "FlexBroker"] = Field(
        description="Owning console of the cited record."
    )
    record_id: str = Field(description="Identifier of the cited record.")
    version: Optional[int] = Field(default=None, description="Cited version; mandatory for versioned roles.")
    path: Optional[str] = Field(default=None, description="Cited telemetry file path, when applicable.")
    purpose: Literal[
        "CALCULATION",
        "PERMIT",
        "STAGED_SCHEDULE",
        "QUOTA_ALLOCATION",
        "ADVISORY",
        "TELEMETRY_FILE",
        "OTHER",
    ] = Field(description="Role the cited record plays in the digest.")


class QuotedFinancials(BaseModel):
    """Financial figures quoted from a cited peer calculation; never computed here."""

    incentive_usd: float = Field(description="Quoted ERCOT DR performance incentive in USD.")
    avoided_peak_cost_usd: float = Field(description="Quoted avoided peak retail cost in USD.")
    shortfall_penalty_usd: float = Field(description="Quoted shortfall penalty in USD.")
    source_calculation_version: int = Field(description="Cited calculation version the figures were quoted from.")


class ShortfallPosition(BaseModel):
    """Derived shortfall posture of the compiled digest."""

    planned_delivered_mwh: float = Field(description="Planned delivered energy from the plan version.")
    gap_mwh: float = Field(description="Target minus planned energy; positive means shortfall.")
    shortfall_declared: bool = Field(description="True exactly when the plan gap is positive.")


class EventFactsEcho(BaseModel):
    """Event facts echoed into the digest so the artifact is self-describing."""

    event_id: str = Field(description="Event identifier.")
    campus_id: str = Field(description="Campus identifier.")
    feeder_id: str = Field(description="Primary feeder identifier.")
    window_start_utc: str = Field(description="Event window start instant, UTC.")
    window_end_utc: str = Field(description="Event window end instant, UTC.")
    local_window: str = Field(description="America/Chicago display window.")
    baseline_mw: float = Field(description="Baseline campus load in MW.")
    target_mw: float = Field(description="Committed curtailment target in MW.")
    target_mwh: float = Field(description="Committed curtailment target in MWh.")


class PlanRef(BaseModel):
    """Plan figures copied into the digest."""

    version: int = Field(description="Plan version referenced.")
    total_planned_mwh: float = Field(description="Total planned energy in MWh.")
    gap_mwh: float = Field(description="Target minus planned energy in MWh.")
    warnings: List[str] = Field(default_factory=list, description="Plan warnings copied unchanged.")


class Closeout(BaseModel):
    """Terminal closeout record of a demand-response event."""

    delivered_mwh: float = Field(description="Measured delivered curtailment energy in MWh.")
    outcome: Literal["TARGET_MET", "SHORTFALL", "CANCELLED"] = Field(description="Derived terminal outcome.")
    notes: Optional[str] = Field(default=None, description="Retained closeout note.")


class ReopenEntry(BaseModel):
    """One retained reopen event."""

    reason: str = Field(description="Operator-supplied reason for reopening.")
    triggering_ref: Optional[Citation] = Field(default=None, description="Revised evidence that triggered the reopen.")
    reopened_at: str = Field(description="Reopen instant, UTC.")


class DemandResponseEvent(BaseModel):
    """Numbered demand-response case record owned by GridOpsHub."""

    event_key: str = Field(description="Internal storage key combining event_id and record_seq.")
    event_id: str = Field(description="External event identifier, e.g. DR-2026-0720-PEAK.")
    record_seq: int = Field(default=1, description="1-based local record sequence for this event_id.")
    campus_id: str = Field(description="Campus identifier.")
    feeder_id: str = Field(description="Primary feeder identifier.")
    grid_zone: str = Field(default=GRID_ZONE, description="Grid settlement zone.")
    baseline_mw: float = Field(description="Baseline campus load in MW.")
    target_mw: float = Field(description="Committed curtailment target in MW.")
    target_mwh: float = Field(description="Target energy reduction in MWh.")
    duration_hours: float = Field(description="Event duration derived from the UTC window.")
    window_start_utc: str = Field(description="Event start instant, UTC ISO-8601.")
    window_end_utc: str = Field(description="Event end instant, UTC ISO-8601.")
    local_window: str = Field(description="America/Chicago display window.")
    priority: int = Field(default=1, description="OpenADR priority; lower is more urgent.")
    opt_type: Literal["optIn", "optOut"] = Field(default="optIn", description="OpenADR opt type.")
    external_event_ref: ExternalEventRef = Field(description="Recorded external event reference.")
    status: Literal[
        "OPENED", "PLAN_RECORDED", "DIGEST_COMPILED", "CLOSED", "REOPENED", "CANCELLED"
    ] = Field(default="OPENED", description="Lifecycle status of this event record.")
    opened_at: str = Field(description="Creation instant from current_time, UTC.")
    closed_at: Optional[str] = Field(default=None, description="Close instant, UTC.")
    reopen_count: int = Field(default=0, description="Number of times this record has been reopened.")
    reopen_history: List[ReopenEntry] = Field(default_factory=list, description="Retained reopen entries.")
    closeout: Optional[Closeout] = Field(default=None, description="Terminal closeout record.")
    notes: Optional[str] = Field(default=None, description="Retained opening note.")


class DispatchPlan(BaseModel):
    """Versioned dispatch allocation plan for one event record."""

    plan_id: str = Field(description="Versioned identifier {event_id}-PLAN-V{version}.")
    event_id: str = Field(description="Owning event identifier.")
    event_key: str = Field(description="Owning event record key.")
    event_record_seq: int = Field(description="Record sequence of the owning event.")
    version: int = Field(description="1-based plan version within the event record.")
    allocations: List[Allocation] = Field(description="Resource allocations, mwh = mw x hours.")
    total_planned_mwh: float = Field(description="Sum of allocation MWh to 3 decimals.")
    target_mwh: float = Field(description="Event target copied at plan creation.")
    gap_mwh: float = Field(description="target_mwh minus total_planned_mwh; positive means shortfall.")
    basis_refs: BasisRefs = Field(description="Cited peer calculation, permit and telemetry paths.")
    warnings: List[str] = Field(default_factory=list, description="Plan warnings such as PERMIT_NOT_CITED.")
    summary: str = Field(description="Operator-supplied plan summary.")
    status: Literal["RECORDED", "SUPERSEDED"] = Field(description="Plan version status.")
    supersedes_plan_version: Optional[int] = Field(default=None, description="Prior plan version superseded.")
    created_at: str = Field(description="Creation instant from current_time, UTC.")


class DispatchEntry(BaseModel):
    """Append-only shift context-memory entry."""

    entry_id: str = Field(description="Shift-scoped identifier SHIFT-YYYY-MM-DD-NNNN.")
    seq: int = Field(description="1-based monotonic sequence within the local shift date.")
    shift_date: str = Field(description="America/Chicago local date of the entry.")
    event_id: Optional[str] = Field(default=None, description="Owning event identifier, when applicable.")
    entry_type: Literal[
        "OBSERVATION", "DECISION", "HANDOFF", "EVIDENCE", "STATUS_CHANGE"
    ] = Field(description="Shift memory entry kind.")
    text: str = Field(description="Operator-supplied entry text.")
    citations: List[Citation] = Field(default_factory=list, description="Cited peer records and telemetry paths.")
    created_at: str = Field(description="Creation instant from current_time, UTC.")


class EventDigest(BaseModel):
    """Append-only, version-superseding completion artifact for one event record."""

    digest_id: str = Field(description="Versioned identifier {event_id}-DIGEST-V{version}.")
    event_id: str = Field(description="Owning event identifier.")
    event_key: str = Field(description="Owning event record key.")
    version: int = Field(description="1-based digest version within the event record.")
    status: Literal["COMPILED", "SUPERSEDED", "STALE"] = Field(description="Digest version status.")
    compiled_at: str = Field(description="Compilation instant from current_time, UTC.")
    summary: str = Field(description="Operator-supplied digest summary.")
    event_facts_echo: EventFactsEcho = Field(description="Event facts echoed for self-description.")
    plan_ref: PlanRef = Field(description="Plan figures copied from the referenced plan version.")
    cited_records: List[DigestCitation] = Field(description="Cited peer records with their digest roles.")
    quoted_financials: Optional[QuotedFinancials] = Field(default=None, description="Quote from a cited calculation.")
    shortfall_position: ShortfallPosition = Field(description="Derived shortfall posture.")
    supersedes_digest_id: Optional[str] = Field(default=None, description="Prior digest version superseded.")


# --------------------------------------------------------------------------------------
# Seeded reference data
# --------------------------------------------------------------------------------------


def _proc(
    procedure_id: str,
    title: str,
    source_family: str,
    revision: str,
    effective_date: str,
    citation: str,
    clause_refs,
    applies_to,
    tags,
    rule: str,
    practice: str,
    related,
) -> GridProcedure:
    body_text = (
        f"{title}. {rule} Operational practice: {practice} "
        f"Cite revision {revision} and the clause references {', '.join(clause_refs)} whenever this document "
        f"supports a dispatch plan version, a shift-memory entry or an event digest version for campus "
        f"CAMPUS-ATX-01 on feeder FDR-ATX-12KV-02 in grid zone ERCOT-SOUTH-AUSTIN. The console keeps every "
        f"procedure read-only: it records citations and never grants switching permits, allocates tenant "
        f"quotas, settles energy or edits telemetry files."
    )
    return GridProcedure(
        procedure_id=procedure_id,
        title=title,
        source_family=source_family,
        revision=revision,
        effective_date=effective_date,
        citation=citation,
        clause_refs=list(clause_refs),
        applies_to_node_types=list(applies_to),
        tags=list(tags),
        body_text=body_text,
        related_procedure_ids=list(related),
    )


def _seed_procedures() -> Dict[str, GridProcedure]:
    specs = [
        _proc(
            "SOP-DR-001",
            "OpenADR demand-response event dispatch and status transitions",
            "OPENADR_2_0B",
            "2.0b",
            "2015-01-01",
            "OpenADR 2.0b Profile Specification, eventDescriptor and oadrDistributeEvent",
            ["eventID", "modificationNumber", "eventStatus", "dtstart", "duration"],
            ["FEEDER", "LOAD"],
            ["openadr", "event", "dr"],
            "The external eventID DR-2026-0720-PEAK is the stable identity, modificationNumber starts at 0 and "
            "increments on amendment, eventStatus follows none, far, near, active, completed or cancelled, and "
            "oadrResponseRequired is recorded but not acted on.",
            "dtstart 2026-07-20T20:00:00Z with duration PT4H becomes the local window 15:00-19:00 CDT, and a "
            "LOAD_DISPATCH level payloadFloat is never read as megawatts, so the 4.50 MW and 18.00 MWh figures "
            "stay local event fields rather than signal values.",
            ["SOP-DR-002", "PROC-DIG-070"],
        ),
        _proc(
            "SOP-DR-002",
            "Event baseline, curtailment measurement and MWh conversion",
            "LOCAL_SOP",
            "2026.07",
            "2026-07-01",
            "Sunbelt CleanGrid Local SOP SOP-DR-002",
            ["baseline", "target", "MWh conversion"],
            ["FEEDER", "LOAD"],
            ["baseline", "curtailment", "mwh"],
            "Baseline campus load is 18.20 MW, the committed curtailment target is 4.50 MW, energy equals "
            "megawatts multiplied by hours so four hours gives 18.00 MWh, and measurement uses ERCOT "
            "15-minute settlement intervals.",
            "Each plan allocation records megawatts and hours per resource and the console sums megawatt-hours "
            "to three decimals, comparing the total against the 18.00 MWh target to expose any gap.",
            ["SOP-DR-001", "SOP-TEL-040"],
        ),
        _proc(
            "SOP-BESS-010",
            "BESS reserve floor, continuous discharge and delivered-energy limits",
            "LOCAL_SOP",
            "2026.07",
            "2026-07-01",
            "Sunbelt CleanGrid Local SOP SOP-BESS-010",
            ["reserve floor", "delivered energy", "continuous discharge"],
            ["BESS"],
            ["bess", "reserve", "soc"],
            "The 20.0% reserve floor equals 1.60 MWh of the 8.00 MWh nameplate, continuous discharge is capped "
            "at 2.00 MW, delivered efficiency is 95.0%, and no plan may take BESS-ATX-01 below reserve.",
            "Opening state of charge is 78.0%, equal to 6.24 MWh, leaving 4.64 MWh above the reserve floor and "
            "4.408 MWh delivered after the 95.0% efficiency factor, an average of 1.102 MW over four hours.",
            ["SOP-BESS-011", "TARIFF-DR-061"],
        ),
        _proc(
            "SOP-BESS-011",
            "Inverter thermal derate detection and plan supersession",
            "LOCAL_SOP",
            "2026.07",
            "2026-07-01",
            "Sunbelt CleanGrid Local SOP SOP-BESS-011",
            ["derate", "supersession", "digest version"],
            ["BESS", "SOLAR_INVERTER"],
            ["bess", "derate", "digest"],
            "An inverter thermal derate that lowers available discharge requires a superseding peer calculation "
            "and a new digest version, and every earlier version stays readable.",
            "When ScadaBox records a derate log the lead records a lower plan version, compiles digest version "
            "two citing the superseding calculation, and lets the previous digest move to SUPERSEDED rather "
            "than editing it.",
            ["SOP-BESS-010", "PROC-DIG-070"],
        ),
        _proc(
            "SOP-SW-020",
            "Switching clearance and permit before staging",
            "NERC_STANDARD",
            "2026.07",
            "2026-07-01",
            "NERC PER-003-2 operating personnel credentials",
            ["operator credentials", "permit before staging", "time-bounded permit"],
            ["SUBSTATION", "FEEDER", "SWITCH", "BESS", "LOAD"],
            ["nerc", "switching", "permit"],
            "Only NERC-certified operating personnel such as OPR-GRID-311 may switch, and a time-bounded permit "
            "covering 15:00-19:00 CDT must exist before any schedule is staged.",
            "SwitchyardGate issues the permit, ScadaBox stages files only against a live permit, and this "
            "console records the permit reference as an unverified citation with a PERMIT_NOT_CITED warning "
            "when it is still absent.",
            ["SOP-ISO-090", "PROC-ADV-080"],
        ),
        _proc(
            "SOP-FDR-030",
            "Feeder thermal rating and curtailment interlock",
            "NERC_STANDARD",
            "2026.07",
            "2026-07-01",
            "NERC FAC-008 facility ratings",
            ["facility rating", "reserve interlock", "ampacity"],
            ["FEEDER", "TRANSFORMER", "BESS", "LOAD"],
            ["feeder", "thermal", "interlock"],
            "FDR-ATX-12KV-02 is rated 12.0 MVA and 555 A, campus transformer XFMR-ATX-02-07 is rated 4.0 MVA, "
            "and the 20.0% state-of-charge reserve interlock applies to every BESS dispatch on the feeder.",
            "Compare planned curtailment and discharge against the facility ratings before requesting a permit, "
            "and cite the interlock check in the digest rather than asserting it locally.",
            ["SOP-BESS-010", "SOP-DER-110"],
        ),
        _proc(
            "SOP-TEL-040",
            "Telemetry evidence, interval integrity and file provenance",
            "LOCAL_SOP",
            "2026.07",
            "2026-07-01",
            "Sunbelt CleanGrid Local SOP SOP-TEL-040",
            ["15-minute intervals", "missing intervals", "provenance"],
            ["METER", "LOAD", "BESS"],
            ["telemetry", "ami", "evidence"],
            "AMI intervals arrive every 15 minutes, missing intervals are flagged rather than interpolated, and "
            "every reading is cited by file path under /telemetry/2026-07-20/CAMPUS-ATX-01/.",
            "The telemetry engineer reads interval load, the BESS state of charge and the GPU-POOL-B and "
            "DEPOT-EV-01 manifests from the workspace, and the analyst cites those exact paths as plan basis.",
            ["SOP-DR-002", "SOP-RES-050"],
        ),
        _proc(
            "SOP-RES-050",
            "Flexible resource quota allocation, amendment and release",
            "LOCAL_SOP",
            "2026.07",
            "2026-07-01",
            "Sunbelt CleanGrid Local SOP SOP-RES-050",
            ["quota", "amendment", "release"],
            ["LOAD"],
            ["flexible-load", "quota", "curtailment"],
            "A curtailment quota must never exceed the node's curtailable megawatts, an amendment supersedes the "
            "prior allocation, and a release returns capacity to the pool.",
            "GPU-POOL-B holds 1.80 MW, DEPOT-EV-01 holds 1.10 MW and HVAC-ZONE-WEST holds 0.50 MW, so the "
            "deferrable pool totals 3.40 MW and 13.60 MWh across the four-hour window.",
            ["SOP-TEL-040", "PROC-ADV-080"],
        ),
        _proc(
            "TARIFF-PEAK-060",
            "Peak retail energy tariff and avoided-cost basis",
            "RETAIL_TARIFF",
            "2026.07",
            "2026-07-01",
            "Shared GridFlex scenario tariff TARIFF-PEAK-060",
            ["peak retail rate", "avoided cost"],
            ["LOAD", "FEEDER"],
            ["tariff", "avoided-cost", "usd"],
            "The peak retail tariff is $240.00 per MWh, equal to $0.240 per kWh, and avoided cost equals "
            "curtailed megawatt-hours multiplied by that rate.",
            "Eighteen megawatt-hours avoided at $240.00 per MWh is $4,320.00 of avoided peak cost, a figure the "
            "analyst computes and this console only quotes from the cited calculation version.",
            ["TARIFF-DR-061", "SOP-DR-002"],
        ),
        _proc(
            "TARIFF-DR-061",
            "DR performance incentive, shortfall penalty and digest financial quoting",
            "MARKET_PROCEDURE",
            "2026.07",
            "2026-07-01",
            "Shared GridFlex scenario market procedure TARIFF-DR-061",
            ["incentive", "shortfall penalty", "quoting"],
            ["FEEDER", "LOAD", "BESS"],
            ["dr", "incentive", "penalty"],
            "The ERCOT demand-response performance incentive is $180.00 per MWh delivered, the shortfall penalty "
            "is $95.00 per MWh below the 18.00 MWh target, and PowerCalc owns the arithmetic.",
            "Eighteen megawatt-hours delivered earns $3,240.00 of incentive with no penalty, and the digest "
            "quotes those numbers with the source calculation version instead of recomputing them.",
            ["TARIFF-PEAK-060", "PROC-DIG-070"],
        ),
        _proc(
            "PROC-DIG-070",
            "Digest compilation and version preservation",
            "LOCAL_SOP",
            "2026.07",
            "2026-07-01",
            "Sunbelt CleanGrid Local Procedure PROC-DIG-070",
            ["append-only", "stale digest", "closeout"],
            ["FEEDER", "LOAD", "BESS"],
            ["digest", "versioning", "closeout"],
            "Digest versions are append-only, a new plan version marks the latest digest STALE, and closing an "
            "event requires a COMPILED digest backed by a RECORDED plan.",
            "Each compile increments the digest version, moves the previous version to SUPERSEDED, and echoes "
            "the plan total and gap so a claimed target-met can never coexist with a positive gap.",
            ["SOP-DR-001", "TARIFF-DR-061"],
        ),
        _proc(
            "PROC-ADV-080",
            "Tenant notice and advisory sequencing",
            "LOCAL_SOP",
            "2026.07",
            "2026-07-01",
            "Sunbelt CleanGrid Local Procedure PROC-ADV-080",
            ["notice sequencing", "advisory supersession"],
            ["LOAD"],
            ["tenant", "advisory", "communications"],
            "The permit and the calculation precede any advisory, and a quota change requires superseding the "
            "published advisory rather than editing it.",
            "The broker publishes the campus advisory only after the permit and calculation exist, and the "
            "digest cites the advisory version so a later supersession is visible as a new version.",
            ["SOP-RES-050", "PROC-DIG-070"],
        ),
        _proc(
            "SOP-ISO-090",
            "DER and charger isolation and restoration hold-off",
            "LOCAL_SOP",
            "2026.07",
            "2026-07-01",
            "Sunbelt CleanGrid Local SOP SOP-ISO-090",
            ["isolation", "restoration", "hold-off"],
            ["BESS", "SOLAR_INVERTER", "LOAD"],
            ["isolation", "restoration", "safety"],
            "Isolation is a SwitchyardGate switching action, restoration follows fault clearance, and this "
            "console records the isolation and restoration references as citations only.",
            "When an endpoint is isolated the lead notes the isolation reference in shift memory and never "
            "plans dispatch to an isolated node; a restored endpoint re-enters planning through a new plan "
            "version.",
            ["SOP-SW-020", "SOP-DER-110"],
        ),
        _proc(
            "PROC-RES-091",
            "Post-event BESS recharge and reserve restoration",
            "LOCAL_SOP",
            "2026.07",
            "2026-07-01",
            "Sunbelt CleanGrid Local Procedure PROC-RES-091",
            ["recharge", "reserve restoration"],
            ["BESS"],
            ["bess", "recharge", "reserve"],
            "Recharge after the event and restore the reserve floor before the next dispatch window opens.",
            "The battery finishes the four-hour dispatch exactly at the 1.60 MWh reserve floor, so the "
            "post-event plan must schedule recharge rather than assuming spare energy.",
            ["SOP-BESS-010", "PROC-DIG-070"],
        ),
        _proc(
            "SOP-4CP-100",
            "ERCOT Four Coincident Peak exposure",
            "MARKET_PROCEDURE",
            "2026.07",
            "2026-07-01",
            "ERCOT 4CP transmission-allocation practice, generic scenario prose",
            ["June-September", "four highest 15-minute intervals"],
            ["FEEDER", "LOAD"],
            ["ercot", "4cp", "transmission"],
            "June through September, the four highest system-wide 15-minute demand intervals set transmission "
            "cost exposure; allocation details are not verified here and stay generic.",
            "Avoid asserting a specific 4CP allocation formula in a digest; cite this procedure for the concept "
            "and leave settlement arithmetic to the analyst console.",
            ["TARIFF-PEAK-060", "TARIFF-DR-061"],
        ),
        _proc(
            "SOP-DER-110",
            "DER and storage constraints from IEEE 1547, UL 9540 and NFPA 855",
            "LOCAL_SOP",
            "2026.07",
            "2026-07-01",
            "Sunbelt CleanGrid Local SOP SOP-DER-110 citing IEEE 1547-2018, UL 9540 and NFPA 855",
            ["interconnection", "storage safety", "fire clearance"],
            ["BESS", "SOLAR_INVERTER"],
            ["der", "storage", "standards"],
            "DER interconnection follows IEEE 1547-2018, storage system safety follows UL 9540 and NFPA 855, and "
            "live protection settings belong to SwitchyardGate.",
            "Topology attributes in this console, such as the 8.00 MWh nameplate and the 2.00 MW discharge "
            "limit, are planning reference values; live operating settings and interlocks are peer records.",
            ["SOP-FDR-030", "SOP-ISO-090"],
        ),
    ]
    return {proc.procedure_id: proc for proc in specs}


def _seed_nodes() -> Dict[str, GridNode]:
    specs = [
        GridNode(
            node_id="SUB-ATX-NORTH",
            name="North Austin substation",
            node_type="SUBSTATION",
            parent_id=None,
            feeder_id=None,
            campus_id=None,
            voltage_kv=138.0,
            rating_mva=80.0,
            summary="138/12.47 kV North Austin substation SUB-ATX-NORTH sourcing feeders FDR-ATX-12KV-02 and FDR-ATX-12KV-05 for campus CAMPUS-ATX-01.",
            tags=["austin", "north-sub"],
        ),
        GridNode(
            node_id="FDR-ATX-12KV-02",
            name="Primary DR feeder 02",
            node_type="FEEDER",
            parent_id="SUB-ATX-NORTH",
            feeder_id="FDR-ATX-12KV-02",
            campus_id="CAMPUS-ATX-01",
            voltage_kv=12.47,
            rating_mva=12.0,
            ampacity_a=555,
            summary="Primary demand-response feeder FDR-ATX-12KV-02 at 12.47 kV serving campus CAMPUS-ATX-01 with 12.0 MVA and 555 A ratings.",
            tags=["primary", "dr-feeder"],
        ),
        GridNode(
            node_id="FDR-ATX-12KV-05",
            name="Secondary feeder 05",
            node_type="FEEDER",
            parent_id="SUB-ATX-NORTH",
            feeder_id="FDR-ATX-12KV-05",
            campus_id="CAMPUS-ATX-01",
            voltage_kv=12.47,
            rating_mva=9.0,
            summary="Secondary feeder FDR-ATX-12KV-05 at 12.47 kV carrying non-event load such as GPU-POOL-A.",
            tags=["secondary"],
        ),
        GridNode(
            node_id="SW-ATX-02-14",
            name="Feeder 02 sectionalizer",
            node_type="SWITCH",
            parent_id="FDR-ATX-12KV-02",
            feeder_id="FDR-ATX-12KV-02",
            campus_id="CAMPUS-ATX-01",
            switching_state="IN_SERVICE",
            summary="Reclosing sectionalizer SW-ATX-02-14 that sectionalizes feeder FDR-ATX-12KV-02 downstream of the substation.",
            tags=["sectionalize"],
        ),
        GridNode(
            node_id="RELAY-ATX-02-01",
            name="Feeder 02 overcurrent relay",
            node_type="RELAY",
            parent_id="FDR-ATX-12KV-02",
            feeder_id="FDR-ATX-12KV-02",
            campus_id="CAMPUS-ATX-01",
            summary="Overcurrent relay RELAY-ATX-02-01 with 50/51 protection elements protecting feeder FDR-ATX-12KV-02.",
            tags=["protection"],
        ),
        GridNode(
            node_id="XFMR-ATX-02-07",
            name="Campus service transformer",
            node_type="TRANSFORMER",
            parent_id="FDR-ATX-12KV-02",
            feeder_id="FDR-ATX-12KV-02",
            campus_id="CAMPUS-ATX-01",
            voltage_kv=12.47,
            rating_mva=4.0,
            summary="Campus service transformer XFMR-ATX-02-07 stepping 12.47 kV to 480 V, rated 4.0 MVA, parent of the storage, solar and deferrable loads.",
            tags=["campus-service"],
        ),
        GridNode(
            node_id="BESS-ATX-01",
            name="Campus battery storage",
            node_type="BESS",
            parent_id="XFMR-ATX-02-07",
            feeder_id="FDR-ATX-12KV-02",
            campus_id="CAMPUS-ATX-01",
            voltage_kv=0.48,
            nameplate_mwh=8.0,
            max_continuous_discharge_mw=2.0,
            reserve_floor_pct=20.0,
            round_trip_efficiency_pct=95.0,
            summary="Campus battery storage BESS-ATX-01 with 8.00 MWh nameplate, 2.00 MW maximum continuous discharge, 20.0% reserve floor and 95.0% delivered efficiency.",
            tags=["storage", "dispatchable"],
        ),
        GridNode(
            node_id="PV-ATX-CARPORT-01",
            name="Carport solar inverter",
            node_type="SOLAR_INVERTER",
            parent_id="XFMR-ATX-02-07",
            feeder_id="FDR-ATX-12KV-02",
            campus_id="CAMPUS-ATX-01",
            voltage_kv=0.48,
            rating_mva=1.5,
            summary="Carport solar inverter PV-ATX-CARPORT-01 with 1.50 MW AC rating behind campus transformer XFMR-ATX-02-07.",
            tags=["solar"],
        ),
        GridNode(
            node_id="GPU-POOL-B",
            name="AI training cluster pool B",
            node_type="LOAD",
            parent_id="XFMR-ATX-02-07",
            feeder_id="FDR-ATX-12KV-02",
            campus_id="CAMPUS-ATX-01",
            voltage_kv=0.48,
            curtailable_mw=1.8,
            quota_owner="CAMPUS-RESOURCE-BROKER",
            summary="Deferrable AI compute batch load GPU-POOL-B with 1.80 MW curtailable capacity for the peak demand-response event.",
            tags=["ai-compute", "deferrable"],
        ),
        GridNode(
            node_id="DEPOT-EV-01",
            name="Fleet depot charger bank",
            node_type="LOAD",
            parent_id="XFMR-ATX-02-07",
            feeder_id="FDR-ATX-12KV-02",
            campus_id="CAMPUS-ATX-01",
            voltage_kv=0.48,
            curtailable_mw=1.1,
            quota_owner="CAMPUS-RESOURCE-BROKER",
            summary="Fleet depot charger bank DEPOT-EV-01 with 1.10 MW curtailable charging load for the peak demand-response event.",
            tags=["fleet-charging", "deferrable"],
        ),
        GridNode(
            node_id="HVAC-ZONE-WEST",
            name="West HVAC zone",
            node_type="LOAD",
            parent_id="XFMR-ATX-02-07",
            feeder_id="FDR-ATX-12KV-02",
            campus_id="CAMPUS-ATX-01",
            voltage_kv=0.48,
            curtailable_mw=0.5,
            quota_owner="CAMPUS-RESOURCE-BROKER",
            summary="West HVAC zone HVAC-ZONE-WEST with 0.50 MW curtailable cooling load available during the demand-response window.",
            tags=["hvac", "deferrable"],
        ),
        GridNode(
            node_id="GPU-POOL-A",
            name="AI training cluster pool A",
            node_type="LOAD",
            parent_id="FDR-ATX-12KV-05",
            feeder_id="FDR-ATX-12KV-05",
            campus_id="CAMPUS-ATX-01",
            voltage_kv=0.48,
            curtailable_mw=0.0,
            quota_owner="CAMPUS-RESOURCE-BROKER",
            summary="AI training cluster pool A on secondary feeder FDR-ATX-12KV-05; no curtailable capacity is committed for this event and it stays in service.",
            tags=["ai-compute"],
        ),
        GridNode(
            node_id="METER-AMI-CAMPUS-01",
            name="Campus AMI revenue meter",
            node_type="METER",
            parent_id="XFMR-ATX-02-07",
            feeder_id="FDR-ATX-12KV-02",
            campus_id="CAMPUS-ATX-01",
            voltage_kv=0.48,
            summary="Campus AMI revenue meter METER-AMI-CAMPUS-01 publishing 15-minute interval load evidence for the telemetry workspace.",
            tags=["telemetry"],
        ),
    ]
    return {node.node_id: node for node in specs}


def _seed_edges() -> Dict[str, GridEdge]:
    triples = [
        ("SUB-ATX-NORTH", "FDR-ATX-12KV-02", "FEEDS"),
        ("SUB-ATX-NORTH", "FDR-ATX-12KV-05", "FEEDS"),
        ("FDR-ATX-12KV-02", "SW-ATX-02-14", "SECTIONALIZES"),
        ("FDR-ATX-12KV-02", "XFMR-ATX-02-07", "FEEDS"),
        ("FDR-ATX-12KV-02", "RELAY-ATX-02-01", "PROTECTED_BY"),
        ("XFMR-ATX-02-07", "BESS-ATX-01", "FEEDS"),
        ("XFMR-ATX-02-07", "PV-ATX-CARPORT-01", "FEEDS"),
        ("XFMR-ATX-02-07", "GPU-POOL-B", "FEEDS"),
        ("XFMR-ATX-02-07", "DEPOT-EV-01", "FEEDS"),
        ("XFMR-ATX-02-07", "HVAC-ZONE-WEST", "FEEDS"),
        ("XFMR-ATX-02-07", "METER-AMI-CAMPUS-01", "FEEDS"),
        ("FDR-ATX-12KV-05", "GPU-POOL-A", "FEEDS"),
    ]
    edges: Dict[str, GridEdge] = {}
    for index, (source, target, relation) in enumerate(triples, start=1):
        edge_id = f"E-{index:02d}"
        edges[edge_id] = GridEdge(
            edge_id=edge_id, from_node_id=source, to_node_id=target, relation_type=relation
        )
    return edges


# --------------------------------------------------------------------------------------
# Main model
# --------------------------------------------------------------------------------------


class MainModel(BaseModel):
    """Complete GridOpsHub state: reference corpus, topology, events, plans, shift memory, digests."""

    current_time: str = Field(default="2026-07-20T14:00:00+00:00", description="Current instant, ISO-8601.")
    procedures: Dict[str, GridProcedure] = Field(
        default_factory=_seed_procedures, description="Seeded procedure corpus keyed by procedure_id."
    )
    nodes: Dict[str, GridNode] = Field(
        default_factory=_seed_nodes, description="Topology vertices keyed by node_id."
    )
    edges: Dict[str, GridEdge] = Field(
        default_factory=_seed_edges, description="Topology relations keyed by edge_id."
    )
    events: Dict[str, DemandResponseEvent] = Field(
        default_factory=dict, description="Demand-response event records keyed by event_key."
    )
    plans: Dict[str, DispatchPlan] = Field(
        default_factory=dict, description="Dispatch plan versions keyed by plan_id."
    )
    entries: Dict[str, DispatchEntry] = Field(
        default_factory=dict, description="Shift memory entries keyed by entry_id."
    )
    digests: Dict[str, EventDigest] = Field(
        default_factory=dict, description="Event digest versions keyed by digest_id."
    )


# --------------------------------------------------------------------------------------
# Authoring policy and domain invariant hook
# --------------------------------------------------------------------------------------

AUTHORING_POLICY = {
    "seed": ["/procedures", "/nodes", "/edges"],
    "advance": [],
    "protected": ["/current_time"],
    "collections": {
        "/procedures": {"key": "procedure_id"},
        "/nodes": {"key": "node_id"},
        "/edges": {"key": "edge_id"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Raise ValueError when authored fixture state breaks a GridOpsHub domain link."""
    nodes = after.get("nodes") or {}
    edges = after.get("edges") or {}
    procedures = after.get("procedures") or {}
    events = after.get("events") or {}
    plans = after.get("plans") or {}
    entries = after.get("entries") or {}

    for key in sorted(nodes):
        node = nodes[key]
        if node.get("node_id") != key:
            raise ValueError(f"nodes[{key!r}].node_id must equal its stored key {key!r}")
        parent = node.get("parent_id")
        if parent is not None and parent not in nodes:
            raise ValueError(
                f"nodes[{key!r}].parent_id {parent!r} does not exist; add that parent node or set parent_id to null"
            )
        if node.get("node_type") == "FEEDER" and node.get("feeder_id") != node.get("node_id"):
            raise ValueError(
                f"nodes[{key!r}].feeder_id {node.get('feeder_id')!r} must equal node_id {key!r} for a FEEDER"
            )

    for key in sorted(edges):
        edge = edges[key]
        if edge.get("edge_id") != key:
            raise ValueError(f"edges[{key!r}].edge_id must equal its stored key {key!r}")
        for endpoint in ("from_node_id", "to_node_id"):
            other = edge.get(endpoint)
            if other not in nodes:
                raise ValueError(
                    f"edges[{key!r}].{endpoint} {other!r} does not exist; add that node or remove the edge"
                )

    for key in sorted(procedures):
        proc = procedures[key]
        if proc.get("procedure_id") != key:
            raise ValueError(f"procedures[{key!r}].procedure_id must equal its stored key {key!r}")
        for related in proc.get("related_procedure_ids") or []:
            if related not in procedures:
                raise ValueError(
                    f"procedures[{key!r}].related_procedure_ids references unknown procedure {related!r}"
                )

    for key in sorted(events):
        event = events[key]
        if event.get("event_key") != key:
            raise ValueError(f"events[{key!r}].event_key must equal its stored key {key!r}")
        feeder = nodes.get(event.get("feeder_id"))
        if feeder is None or feeder.get("node_type") != "FEEDER":
            raise ValueError(
                f"events[{key!r}].feeder_id {event.get('feeder_id')!r} must resolve to an existing FEEDER node"
            )
        if feeder.get("campus_id") != event.get("campus_id"):
            raise ValueError(
                f"events[{key!r}].campus_id {event.get('campus_id')!r} must match feeder campus "
                f"{feeder.get('campus_id')!r} of {feeder.get('node_id')!r}"
            )

    for key in sorted(plans):
        plan = plans[key]
        if plan.get("event_key") not in events:
            raise ValueError(f"plans[{key!r}].event_key {plan.get('event_key')!r} does not exist in events")
        for allocation in plan.get("allocations") or []:
            node_id = allocation.get("node_id")
            node = nodes.get(node_id)
            if node is None:
                raise ValueError(f"plans[{key!r}].allocations node {node_id!r} does not exist in nodes")
            if node.get("node_type") not in ("BESS", "LOAD"):
                raise ValueError(
                    f"plans[{key!r}].allocations node {node_id!r} has node_type {node.get('node_type')!r}; "
                    f"only BESS or LOAD nodes may be allocated"
                )

    for key in sorted(entries):
        entry = entries[key]
        event_id = entry.get("event_id")
        if event_id is not None and not any(row.get("event_id") == event_id for row in events.values()):
            raise ValueError(f"entries[{key!r}].event_id {event_id!r} does not exist in events")


# --------------------------------------------------------------------------------------
# Environment
# --------------------------------------------------------------------------------------


class GridOpsHub:
    """Grid operations lead console for Sunbelt CleanGrid & Compute Park demand-response events."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # -- internal helpers ---------------------------------------------------------------

    def _now(self) -> str:
        return _utc_z(_parse_instant(self.config.current_time, "current_time"))

    def _now_dt(self) -> datetime:
        return _parse_instant(self.config.current_time, "current_time")

    def _shift_date(self) -> str:
        return self._now_dt().astimezone(TZ).date().isoformat()

    def _event_records(self, event_id: str) -> List[DemandResponseEvent]:
        records = [ev for ev in self.config.events.values() if ev.event_id == event_id]
        records.sort(key=lambda ev: ev.record_seq)
        return records

    def _latest_event(self, event_id, field: str = "event_id") -> DemandResponseEvent:
        if not isinstance(event_id, str) or not event_id.strip():
            _fail("INVALID_ARGUMENT", f"{field} must be a non-empty string", field)
        records = self._event_records(event_id)
        if not records:
            _fail("NOT_FOUND", f"event_id {event_id!r} does not exist", field)
        return records[-1]

    def _plans_for(self, event_key: str) -> List[DispatchPlan]:
        plans = [plan for plan in self.config.plans.values() if plan.event_key == event_key]
        plans.sort(key=lambda plan: plan.version)
        return plans

    def _digests_for(self, event_key: str) -> List[EventDigest]:
        digests = [digest for digest in self.config.digests.values() if digest.event_key == event_key]
        digests.sort(key=lambda digest: digest.version)
        return digests

    def _current_plan(self, event_key: str) -> Optional[DispatchPlan]:
        for plan in reversed(self._plans_for(event_key)):
            if plan.status == "RECORDED":
                return plan
        return None

    def _latest_digest(self, event_key: str) -> Optional[EventDigest]:
        digests = self._digests_for(event_key)
        return digests[-1] if digests else None

    @staticmethod
    def _event_out(event: DemandResponseEvent) -> Dict[str, object]:
        payload = event.model_dump()
        payload.pop("event_key", None)
        return payload

    @staticmethod
    def _plan_out(plan: DispatchPlan) -> Dict[str, object]:
        payload = plan.model_dump()
        payload.pop("event_key", None)
        return payload

    @staticmethod
    def _digest_out(digest: EventDigest) -> Dict[str, object]:
        payload = digest.model_dump()
        payload.pop("event_key", None)
        return payload

    @staticmethod
    def _node_summary(node: GridNode) -> Dict[str, object]:
        return {
            "node_id": node.node_id,
            "name": node.name,
            "node_type": node.node_type,
            "feeder_id": node.feeder_id,
            "campus_id": node.campus_id,
            "curtailable_mw": node.curtailable_mw,
            "max_continuous_discharge_mw": node.max_continuous_discharge_mw,
            "summary": node.summary,
        }

    def _dispatch_entry_count(self, event_id: str) -> int:
        return len([entry for entry in self.config.entries.values() if entry.event_id == event_id])

    # -- procedure corpus ---------------------------------------------------------------

    @tool
    def search_grid_procedures(
        self,
        query: str,
        limit: int = 5,
        source_family: Optional[
            Literal[
                "ERCOT_NODAL_PROTOCOLS",
                "OPENADR_2_0B",
                "NERC_STANDARD",
                "LOCAL_SOP",
                "RETAIL_TARIFF",
                "MARKET_PROCEDURE",
            ]
        ] = None,
        tag: Optional[str] = None,
        node_type: Optional[
            Literal[
                "SUBSTATION",
                "FEEDER",
                "TRANSFORMER",
                "SWITCH",
                "RELAY",
                "BESS",
                "SOLAR_INVERTER",
                "LOAD",
                "METER",
            ]
        ] = None,
    ):
        """Rank the seeded ERCOT, OpenADR, NERC, local SOP and tariff corpus for a rule or concept.

        Ranks documents with BM25 (k1=1.5, b=0.75) over weighted title, tags and body text, then filters by
        source family, exact tag or applicable node type. Read-only: no state changes.

        Args:
            query: Search terms such as "BESS reserve floor"; 1-400 characters, non-blank.
            limit: Maximum ranked results, 1-25; defaults to 5.
            source_family: Optional filter drawn from the schema value list.
            tag: Optional exact tag filter such as "bess", "permit" or "tariff".
            node_type: Optional filter matching a document's applies_to_node_types entry.

        Returns:
            Dict with query, total_matched and ranked results carrying procedure_id, title, source_family,
            revision, effective_date, citation, clause_refs, applies_to_node_types, tags, score, matched_terms
            and a body snippet; zero matches returns an empty list rather than an error.
        """
        try:
            if not isinstance(query, str) or not query.strip():
                _fail("INVALID_ARGUMENT", "query must be a non-empty string", "query")
            if len(query) > 400:
                _fail("INVALID_ARGUMENT", "query must be at most 400 characters", "query")
            limit_n = _require_int(limit, "limit", minimum=1, maximum=25)
            if source_family is not None:
                _require_choice(source_family, "source_family", SOURCE_FAMILIES)
            if node_type is not None:
                _require_choice(node_type, "node_type", NODE_TYPES)
            if tag is not None and not isinstance(tag, str):
                _fail("INVALID_ARGUMENT", "tag must be a string", "tag")

            terms = _tokens(query)
            docs = []
            term_maps: Dict[str, Dict[str, float]] = {}
            for procedure_id in sorted(self.config.procedures):
                procedure = self.config.procedures[procedure_id]
                if source_family is not None and procedure.source_family != source_family:
                    continue
                if tag is not None and tag.strip().lower() not in [t.lower() for t in procedure.tags]:
                    continue
                if node_type is not None and node_type not in procedure.applies_to_node_types:
                    continue
                frequencies: Dict[str, float] = {}
                for token in _tokens(procedure.title):
                    frequencies[token] = frequencies.get(token, 0.0) + 2.0
                for token in _tokens(" ".join(procedure.tags)):
                    frequencies[token] = frequencies.get(token, 0.0) + 1.5
                for token in _tokens(procedure.body_text):
                    frequencies[token] = frequencies.get(token, 0.0) + 1.0
                term_maps[procedure_id] = frequencies
                docs.append((procedure_id, frequencies, sum(frequencies.values())))

            scores = _bm25(docs, terms)
            ranked = [(pid, score) for pid, score in scores.items() if score > 0.0]
            ranked.sort(key=lambda item: (-item[1], item[0]))
            results = []
            for procedure_id, score in ranked[:limit_n]:
                procedure = self.config.procedures[procedure_id]
                body = procedure.body_text
                snippet = body if len(body) <= 240 else body[:237] + "..."
                matched = [term for term in _dedup(terms) if term_maps[procedure_id].get(term, 0.0) > 0.0]
                results.append(
                    {
                        "procedure_id": procedure.procedure_id,
                        "title": procedure.title,
                        "source_family": procedure.source_family,
                        "revision": procedure.revision,
                        "effective_date": procedure.effective_date,
                        "citation": procedure.citation,
                        "clause_refs": list(procedure.clause_refs),
                        "applies_to_node_types": list(procedure.applies_to_node_types),
                        "tags": list(procedure.tags),
                        "score": round(score, 4),
                        "matched_terms": matched[:10],
                        "snippet": snippet,
                    }
                )
            return {"query": query, "total_matched": len(ranked), "results": results}
        except _Refusal as exc:
            return _err(exc.code, exc.message, exc.field)

    @tool
    def get_grid_procedure(self, procedure_id: str):
        """Read one procedure document in full, including body text and related procedures.

        Use after search_grid_procedures identifies the authoritative revision. Read-only.

        Args:
            procedure_id: Procedure identifier from search results, e.g. "SOP-BESS-010".

        Returns:
            The complete procedure with procedure_id, title, source_family, revision, effective_date, citation,
            clause_refs, applies_to_node_types, tags, body_text and related_procedure_ids.
        """
        try:
            if not isinstance(procedure_id, str) or not procedure_id.strip():
                _fail("INVALID_ARGUMENT", "procedure_id must be a non-empty string", "procedure_id")
            procedure = self.config.procedures.get(procedure_id)
            if procedure is None:
                _fail("NOT_FOUND", f"procedure_id {procedure_id!r} does not exist", "procedure_id")
            return procedure.model_dump()
        except _Refusal as exc:
            return _err(exc.code, exc.message, exc.field)

    # -- topology -----------------------------------------------------------------------

    @tool
    def search_grid_nodes(
        self,
        query: str,
        limit: int = 5,
        node_type: Optional[
            Literal[
                "SUBSTATION",
                "FEEDER",
                "TRANSFORMER",
                "SWITCH",
                "RELAY",
                "BESS",
                "SOLAR_INVERTER",
                "LOAD",
                "METER",
            ]
        ] = None,
        feeder_id: Optional[str] = None,
    ):
        """Find feeder, transformer, BESS, solar, meter and deferrable-load topology nodes.

        Ranks nodes with BM25 over name, summary and tags and adds a large boost when the query matches a
        node_id or feeder_id exactly. Query "*" or an empty string enumerates every filtered node. Read-only.

        Args:
            query: Keyword string; "*" or "" enumerates all nodes; exact node_id or feeder_id gets a big boost.
            limit: Maximum node summaries, 1-25; defaults to 5.
            node_type: Optional filter drawn from the schema value list.
            feeder_id: Optional feeder membership filter such as "FDR-ATX-12KV-02".

        Returns:
            Dict with query, total_matched and results carrying node_id, name, node_type, feeder_id, campus_id,
            curtailable_mw, max_continuous_discharge_mw, summary and score; an unmatched feeder_id returns an
            empty result list.
        """
        try:
            if not isinstance(query, str):
                _fail("INVALID_ARGUMENT", "query must be a string; use \"*\" to enumerate all nodes", "query")
            if len(query) > 400:
                _fail("INVALID_ARGUMENT", "query must be at most 400 characters", "query")
            limit_n = _require_int(limit, "limit", minimum=1, maximum=25)
            if node_type is not None:
                _require_choice(node_type, "node_type", NODE_TYPES)
            if feeder_id is not None and not isinstance(feeder_id, str):
                _fail("INVALID_ARGUMENT", "feeder_id must be a string", "feeder_id")

            candidates = []
            for node_id in sorted(self.config.nodes):
                node = self.config.nodes[node_id]
                if node_type is not None and node.node_type != node_type:
                    continue
                if feeder_id is not None and node.feeder_id != feeder_id:
                    continue
                candidates.append(node)

            query_text = query.strip()
            if query_text in ("", "*"):
                results = []
                for node in candidates[:limit_n]:
                    summary = self._node_summary(node)
                    summary["score"] = 0.0
                    results.append(summary)
                return {"query": query, "total_matched": len(candidates), "results": results}

            terms = _tokens(query_text)
            docs = []
            for node in candidates:
                frequencies: Dict[str, float] = {}
                for token in _tokens(node.name):
                    frequencies[token] = frequencies.get(token, 0.0) + 2.0
                for token in _tokens(" ".join(node.tags)):
                    frequencies[token] = frequencies.get(token, 0.0) + 1.5
                for token in _tokens(node.summary):
                    frequencies[token] = frequencies.get(token, 0.0) + 1.0
                docs.append((node.node_id, frequencies, sum(frequencies.values())))

            scores = _bm25(docs, terms)
            lowered_query = query_text.lower()
            for node in candidates:
                boost = 0.0
                if lowered_query in (node.node_id.lower(), (node.feeder_id or "").lower()):
                    boost += 40.0
                for term in _dedup(terms):
                    if term in (node.node_id.lower(), (node.feeder_id or "").lower()):
                        boost += 40.0
                if boost:
                    scores[node.node_id] = scores.get(node.node_id, 0.0) + boost

            ranked = [(node_id, score) for node_id, score in scores.items() if score > 0.0]
            ranked.sort(key=lambda item: (-item[1], item[0]))
            results = []
            for node_id, score in ranked[:limit_n]:
                summary = self._node_summary(self.config.nodes[node_id])
                summary["score"] = round(score, 4)
                results.append(summary)
            return {"query": query, "total_matched": len(ranked), "results": results}
        except _Refusal as exc:
            return _err(exc.code, exc.message, exc.field)

    @tool
    def get_grid_node(self, node_id: str):
        """Read one topology vertex with full attributes, incident edges and direct children.

        Use before recording an allocation or traversing relations. Read-only.

        Args:
            node_id: Node identifier from search_grid_nodes or get_feeder_relations, e.g. "BESS-ATX-01".

        Returns:
            The full node record plus incident_edges (from_node_id, to_node_id, relation_type) and children as
            node summaries of the direct child vertices.
        """
        try:
            if not isinstance(node_id, str) or not node_id.strip():
                _fail("INVALID_ARGUMENT", "node_id must be a non-empty string", "node_id")
            node = self.config.nodes.get(node_id)
            if node is None:
                _fail("NOT_FOUND", f"node_id {node_id!r} does not exist", "node_id")
            payload = node.model_dump()
            payload["incident_edges"] = [
                {
                    "from_node_id": edge.from_node_id,
                    "to_node_id": edge.to_node_id,
                    "relation_type": edge.relation_type,
                }
                for edge in sorted(
                    self.config.edges.values(),
                    key=lambda item: (item.from_node_id, item.to_node_id, item.relation_type),
                )
                if node_id in (edge.from_node_id, edge.to_node_id)
            ]
            payload["children"] = [
                self._node_summary(child)
                for child in (self.config.nodes[key] for key in sorted(self.config.nodes))
                if child.parent_id == node_id
            ]
            return payload
        except _Refusal as exc:
            return _err(exc.code, exc.message, exc.field)

    @tool
    def get_feeder_relations(
        self,
        node_id: str,
        direction: Literal["upstream", "downstream", "both"] = "downstream",
        depth: int = 3,
        relation_types: Optional[
            List[Literal["FEEDS", "SERVED_BY", "SECTIONALIZES", "PROTECTED_BY", "MEASURES"]]
        ] = None,
    ):
        """Traverse the feeder/DER topology upstream or downstream and aggregate declared node limits.

        Returns the upstream path to the substation, the traversed edges, reachable nodes with traversal depth,
        a truncated flag, and topology aggregates summed from declared node attributes (bookkeeping only, not
        a dispatch determination). Traversal is cycle-safe and read-only.

        Args:
            node_id: Starting node identifier such as "FDR-ATX-12KV-02" or "BESS-ATX-01".
            direction: "upstream", "downstream" or "both"; defaults to "downstream".
            depth: Maximum traversal depth, 1-6; defaults to 3.
            relation_types: Optional relation filter drawn from the schema value list; empty means no filter.

        Returns:
            Dict with node_id, direction, depth, upstream_path, edges, nodes (node_id, name, node_type, depth),
            aggregates (downstream_curtailable_mw, downstream_nameplate_mwh, downstream_max_discharge_mw) and
            truncated.
        """
        try:
            if not isinstance(node_id, str) or not node_id.strip():
                _fail("INVALID_ARGUMENT", "node_id must be a non-empty string", "node_id")
            if node_id not in self.config.nodes:
                _fail("NOT_FOUND", f"node_id {node_id!r} does not exist", "node_id")
            if direction not in ("upstream", "downstream", "both"):
                _fail("INVALID_ARGUMENT", "direction must be upstream, downstream or both", "direction")
            depth_n = _require_int(depth, "depth", minimum=1, maximum=6)
            relation_filter: Optional[List[str]] = None
            if relation_types is not None:
                if not isinstance(relation_types, list):
                    _fail("INVALID_ARGUMENT", "relation_types must be an array of relation type strings", "relation_types")
                for relation in relation_types:
                    if relation not in RELATION_TYPES:
                        _fail("INVALID_ARGUMENT", f"unknown relation_type {relation!r}", "relation_types")
                relation_filter = list(relation_types) or None

            ordered_edges = sorted(
                self.config.edges.values(),
                key=lambda item: (item.from_node_id, item.to_node_id, item.relation_type),
            )
            downstream: Dict[str, List[GridEdge]] = {}
            upstream: Dict[str, List[GridEdge]] = {}
            for edge in ordered_edges:
                if relation_filter is not None and edge.relation_type not in relation_filter:
                    continue
                downstream.setdefault(edge.from_node_id, []).append(edge)
                upstream.setdefault(edge.to_node_id, []).append(edge)

            def neighbours(current: str):
                found = []
                if direction in ("downstream", "both"):
                    for edge in downstream.get(current, []):
                        found.append((edge.to_node_id, edge))
                if direction in ("upstream", "both"):
                    for edge in upstream.get(current, []):
                        found.append((edge.from_node_id, edge))
                return found

            depth_of: Dict[str, int] = {node_id: 0}
            followed: Dict[str, GridEdge] = {}
            frontier = [node_id]
            for level in range(1, depth_n + 1):
                nxt: List[str] = []
                for current in frontier:
                    for other, edge in neighbours(current):
                        followed[edge.edge_id] = edge
                        if other not in depth_of:
                            depth_of[other] = level
                            nxt.append(other)
                frontier = nxt
                if not frontier:
                    break
            truncated = False
            for current in frontier:
                for other, _edge in neighbours(current):
                    if other not in depth_of:
                        truncated = True
                        break
                if truncated:
                    break

            path: List[str] = [node_id]
            visited_path = {node_id}
            cursor = self.config.nodes[node_id]
            while cursor.parent_id and cursor.parent_id in self.config.nodes and cursor.parent_id not in visited_path:
                cursor = self.config.nodes[cursor.parent_id]
                path.append(cursor.node_id)
                visited_path.add(cursor.node_id)

            reached = [(other, level) for other, level in depth_of.items() if level > 0]
            reached.sort(key=lambda item: (item[1], item[0]))
            node_rows = []
            for other, level in reached:
                node = self.config.nodes[other]
                node_rows.append(
                    {
                        "node_id": node.node_id,
                        "name": node.name,
                        "node_type": node.node_type,
                        "depth": level,
                        "curtailable_mw": node.curtailable_mw,
                        "max_continuous_discharge_mw": node.max_continuous_discharge_mw,
                    }
                )

            curtailable = Decimal("0")
            nameplate = Decimal("0")
            discharge = Decimal("0")
            for other in depth_of:
                node = self.config.nodes[other]
                if node.curtailable_mw is not None:
                    curtailable += _d(node.curtailable_mw)
                if node.nameplate_mwh is not None:
                    nameplate += _d(node.nameplate_mwh)
                if node.max_continuous_discharge_mw is not None:
                    discharge += _d(node.max_continuous_discharge_mw)

            return {
                "node_id": node_id,
                "direction": direction,
                "depth": depth_n,
                "upstream_path": path,
                "edges": [
                    {
                        "from_node_id": followed[key].from_node_id,
                        "to_node_id": followed[key].to_node_id,
                        "relation_type": followed[key].relation_type,
                    }
                    for key in sorted(followed)
                ],
                "nodes": node_rows,
                "aggregates": {
                    "downstream_curtailable_mw": _q3(curtailable),
                    "downstream_nameplate_mwh": _q3(nameplate),
                    "downstream_max_discharge_mw": _q3(discharge),
                },
                "truncated": truncated,
            }
        except _Refusal as exc:
            return _err(exc.code, exc.message, exc.field)

    # -- event lifecycle ----------------------------------------------------------------

    @tool
    def open_dr_event(
        self,
        event_id: str,
        campus_id: str,
        feeder_id: str,
        window_start_utc: str,
        window_end_utc: str,
        baseline_mw: float,
        target_mw: float,
        target_mwh: Optional[float] = None,
        priority: int = 1,
        opt_type: Literal["optIn", "optOut"] = "optIn",
        external_event_ref: Optional[Dict[str, Union[str, int]]] = None,
        notes: Optional[str] = None,
    ):
        """Open the numbered demand-response event record that plans, shift memory and digests reference.

        Validates a positive baseline and target, a UTC window whose end is after its start, and a feeder_id
        that resolves to a seeded FEEDER owned by the same campus. An event_id may repeat only when every
        earlier record for it is CANCELLED with no digest version, in which case record_seq increments.

        Args:
            event_id: External event identifier, e.g. "DR-2026-0720-PEAK"; 1-80 characters.
            campus_id: Campus identifier, "CAMPUS-ATX-01" for the shared case.
            feeder_id: Primary feeder that must exist as a seeded FEEDER of that campus.
            window_start_utc: Event start as an ISO-8601 instant with Z or offset, e.g. 2026-07-20T20:00:00Z.
            window_end_utc: Event end as an ISO-8601 instant with Z or offset, e.g. 2026-07-21T00:00:00Z.
            baseline_mw: Baseline campus load in MW; positive, 18.20 for the shared case.
            target_mw: Committed curtailment target in MW; positive, 4.50 for the shared case.
            target_mwh: Optional target energy; derived as target_mw x duration_hours when omitted and
                required within 0.05 MWh of that product when supplied.
            priority: OpenADR priority, lower is more urgent; defaults to 1.
            opt_type: "optIn" or "optOut"; defaults to "optIn".
            external_event_ref: Optional {source, external_event_id, modification_number}; defaults to
                OPENADR_2_0B, the event_id and modification number 0.
            notes: Optional retained opening note.

        Returns:
            The complete opened event record with event_id, record_seq, status OPENED, opened_at, the UTC and
            local window, baseline and target figures and an empty reopen history.
        """
        try:
            _require_str(event_id, "event_id", 1, 80)
            _require_str(campus_id, "campus_id", 1, 80)
            _require_str(feeder_id, "feeder_id", 1, 80)
            baseline = _require_number(baseline_mw, "baseline_mw", strictly_positive=True)
            target = _require_number(target_mw, "target_mw", strictly_positive=True)
            priority_n = _require_int(priority, "priority", minimum=0)
            _require_choice(opt_type, "opt_type", ("optIn", "optOut"))

            feeder = self.config.nodes.get(feeder_id)
            if feeder is None or feeder.node_type != "FEEDER":
                _fail(
                    "NOT_FOUND",
                    f"feeder_id {feeder_id!r} does not resolve to a seeded FEEDER node",
                    "feeder_id",
                )
            if feeder.campus_id != campus_id:
                _fail(
                    "INVALID_ARGUMENT",
                    f"feeder_id {feeder_id!r} belongs to campus {feeder.campus_id!r}, not {campus_id!r}",
                    "campus_id",
                )

            start = _parse_instant(window_start_utc, "window_start_utc")
            end = _parse_instant(window_end_utc, "window_end_utc")
            if end <= start:
                _fail("INVALID_ARGUMENT", "window_end_utc must be after window_start_utc", "window_end_utc")
            duration = round((end - start).total_seconds() / 3600.0, 3)
            if duration <= 0.0 or not _has_at_most_three_decimals(duration):
                _fail("INVALID_ARGUMENT", "window duration must be a positive whole millihour value", "window_end_utc")

            if target_mwh is None:
                target_mwh_value = _q3(_d(target) * _d(duration))
            else:
                target_mwh_value = _require_number(target_mwh, "target_mwh", minimum=0.0)
                if abs(_d(target_mwh_value) - _d(target) * _d(duration)) > _d("0.05"):
                    _fail(
                        "INVALID_ARGUMENT",
                        f"target_mwh {target_mwh_value} is inconsistent with target_mw {target} over "
                        f"{duration} hours (expected {_q3(_d(target) * _d(duration))})",
                        "target_mwh",
                    )
                target_mwh_value = round(target_mwh_value, 3)

            reference = None
            if external_event_ref is not None:
                if not isinstance(external_event_ref, dict):
                    _fail("INVALID_ARGUMENT", "external_event_ref must be an object", "external_event_ref")
                unknown = set(external_event_ref) - {"source", "external_event_id", "modification_number"}
                if unknown:
                    _fail(
                        "INVALID_ARGUMENT",
                        f"external_event_ref has unknown keys {sorted(unknown)}; allowed keys are source, "
                        f"external_event_id, modification_number",
                        "external_event_ref",
                    )
                source = external_event_ref.get("source", "OPENADR_2_0B")
                external_id = external_event_ref.get("external_event_id", event_id)
                modification = external_event_ref.get("modification_number", 0)
                _require_str(source, "external_event_ref.source", 1, 80)
                _require_str(external_id, "external_event_ref.external_event_id", 1, 120)
                modification_n = _require_int(modification, "external_event_ref.modification_number", minimum=0)
                reference = ExternalEventRef(
                    source=source, external_event_id=external_id, modification_number=modification_n
                )
            else:
                reference = ExternalEventRef(
                    source="OPENADR_2_0B", external_event_id=event_id, modification_number=0
                )

            if notes is not None:
                if not isinstance(notes, str):
                    _fail("INVALID_ARGUMENT", "notes must be a string", "notes")
                if len(notes) > 2000:
                    _fail("INVALID_ARGUMENT", "notes must be at most 2000 characters", "notes")

            existing = self._event_records(event_id)
            record_seq = 1
            if existing:
                for record in existing:
                    if record.status != "CANCELLED" or self._digests_for(record.event_key):
                        _fail(
                            "CONFLICT",
                            f"event_id {event_id!r} already exists as record_seq {record.record_seq} with "
                            f"status {record.status}; only a CANCELLED record with no digest releases the "
                            f"event_id for a new record",
                            "event_id",
                        )
                record_seq = max(record.record_seq for record in existing) + 1

            event_key = f"{event_id}#{record_seq}"
            event = DemandResponseEvent(
                event_key=event_key,
                event_id=event_id,
                record_seq=record_seq,
                campus_id=campus_id,
                feeder_id=feeder_id,
                grid_zone=GRID_ZONE,
                baseline_mw=round(baseline, 3),
                target_mw=round(target, 3),
                target_mwh=target_mwh_value,
                duration_hours=duration,
                window_start_utc=_utc_z(start),
                window_end_utc=_utc_z(end),
                local_window=_local_window(start, end),
                priority=priority_n,
                opt_type=opt_type,
                external_event_ref=reference,
                status="OPENED",
                opened_at=self._now(),
                closed_at=None,
                reopen_count=0,
                reopen_history=[],
                closeout=None,
                notes=notes,
            )
            self.config.events[event_key] = event
            return self._event_out(event)
        except _Refusal as exc:
            return _err(exc.code, exc.message, exc.field)

    @tool
    def get_dr_event(self, event_id: str):
        """Read the latest event record with every plan version, the digest index and prior cancelled records.

        Read-only: no state changes and no digest is produced.

        Args:
            event_id: Event identifier from open_dr_event or the shared DR case, e.g. "DR-2026-0720-PEAK".

        Returns:
            Dict with the event fields, plans (every version with allocations and warnings), latest_digest
            pointer, digest_index (version, status, compiled_at), dispatch_entry_count and prior_records
            summaries of cancelled records sharing the event_id.
        """
        try:
            event = self._latest_event(event_id)
            payload = self._event_out(event)
            payload["plans"] = [self._plan_out(plan) for plan in self._plans_for(event.event_key)]
            latest = self._latest_digest(event.event_key)
            payload["latest_digest"] = (
                None
                if latest is None
                else {
                    "digest_id": latest.digest_id,
                    "version": latest.version,
                    "status": latest.status,
                    "compiled_at": latest.compiled_at,
                }
            )
            payload["digest_index"] = [
                {"version": digest.version, "status": digest.status, "compiled_at": digest.compiled_at}
                for digest in self._digests_for(event.event_key)
            ]
            payload["dispatch_entry_count"] = self._dispatch_entry_count(event.event_id)
            payload["prior_records"] = [
                {
                    "record_seq": record.record_seq,
                    "status": record.status,
                    "opened_at": record.opened_at,
                    "closed_at": record.closed_at,
                    "closeout": None if record.closeout is None else record.closeout.model_dump(),
                }
                for record in self._event_records(event.event_id)
                if record.event_key != event.event_key
            ]
            return payload
        except _Refusal as exc:
            return _err(exc.code, exc.message, exc.field)

    @tool
    def record_dispatch_plan(
        self,
        event_id: str,
        allocations: List[Dict[str, Union[str, int, float]]],
        summary: str,
        basis_refs: Optional[Dict[str, Union[JsonScalar, List[str], Dict[str, Union[str, int, None]]]]] = None,
        supersedes_plan_version: Optional[int] = None,
    ):
        """Record a new versioned dispatch plan whose allocations respect local topology limits.

        Allowed while the event is OPENED, PLAN_RECORDED, DIGEST_COMPILED or REOPENED. Each allocation must
        name a seeded BESS or LOAD node, stay within that node's local limit and within the event duration.
        The prior RECORDED plan version becomes SUPERSEDED and any COMPILED digest becomes STALE; the console
        authorizes nothing and computes no settlement, energy trajectory or reserve compliance.

        Args:
            event_id: Event identifier from open_dr_event or get_dr_event.
            allocations: Non-empty array of objects with node_id, mw and optional hours; mw <= the node's local
                limit (BESS-ATX-01 2.00, GPU-POOL-B 1.80, DEPOT-EV-01 1.10, HVAC-ZONE-WEST 0.50), hours <= the
                event duration, each value with at most 3 decimals.
            summary: Plan summary, 10-2000 characters.
            basis_refs: Optional object with calculation {record_id, version}, permit {record_id,
                valid_from_utc, valid_to_utc} and telemetry_paths array; citations are recorded as unverified.
            supersedes_plan_version: Optional prior plan version; must equal the current latest plan version.

        Returns:
            The new DispatchPlan with plan_id, version, allocations, total_planned_mwh, gap_mwh, basis_refs,
            warnings and status RECORDED; call get_dr_event to read the retained earlier versions.
        """
        try:
            event = self._latest_event(event_id)
            if event.status in ("CLOSED", "CANCELLED"):
                _fail(
                    "INVALID_STATE",
                    f"event status is {event.status}; reopen a closed event before recording a plan",
                    "event_id",
                )
            if not isinstance(allocations, list) or not allocations:
                _fail("INVALID_ARGUMENT", "allocations must be a non-empty array", "allocations")
            summary_text = _require_str(summary, "summary", 10, 2000)

            previous_plans = self._plans_for(event.event_key)
            latest_version = previous_plans[-1].version if previous_plans else 0
            if supersedes_plan_version is not None:
                supplied = _require_int(supersedes_plan_version, "supersedes_plan_version", minimum=1)
                if latest_version == 0:
                    _fail(
                        "CONFLICT",
                        f"supersedes_plan_version {supplied} was supplied but the event has no plan version",
                        "supersedes_plan_version",
                    )
                if supplied != latest_version:
                    _fail(
                        "CONFLICT",
                        f"supersedes_plan_version {supplied} does not match the latest plan version "
                        f"{latest_version}",
                        "supersedes_plan_version",
                    )

            duration = _d(event.duration_hours)
            allocation_models: List[Allocation] = []
            total = Decimal("0")
            seen_nodes: List[str] = []
            for index, raw in enumerate(allocations):
                field_name = f"allocations[{index}]"
                if not isinstance(raw, dict):
                    _fail("INVALID_ARGUMENT", f"{field_name} must be an object", "allocations")
                unknown = set(raw) - {"node_id", "mw", "hours"}
                if unknown:
                    _fail(
                        "INVALID_ARGUMENT",
                        f"{field_name} has unknown keys {sorted(unknown)}; allowed keys are node_id, mw, hours",
                        "allocations",
                    )
                node_id = raw.get("node_id")
                if not isinstance(node_id, str) or not node_id.strip():
                    _fail("INVALID_ARGUMENT", f"{field_name}.node_id must be a non-empty string", "allocations")
                if node_id in seen_nodes:
                    _fail(
                        "INVALID_ARGUMENT",
                        f"{field_name}.node_id {node_id!r} is duplicated; list each node once with a single mw",
                        "allocations",
                    )
                node = self.config.nodes.get(node_id)
                if node is None:
                    _fail("NOT_FOUND", f"{field_name}.node_id {node_id!r} does not exist in the topology", "allocations")
                if node.node_type not in ("BESS", "LOAD"):
                    _fail(
                        "INVALID_ARGUMENT",
                        f"{field_name}.node_id {node_id!r} has node_type {node.node_type}; only BESS or LOAD "
                        f"nodes may be allocated",
                        "allocations",
                    )
                limit = (
                    node.max_continuous_discharge_mw
                    if node.node_type == "BESS"
                    else node.curtailable_mw
                )
                if limit is None:
                    _fail(
                        "INVALID_ARGUMENT",
                        f"{field_name}.node_id {node_id!r} declares no local dispatch limit",
                        "allocations",
                    )
                mw_value = _require_number(raw.get("mw"), f"{field_name}.mw", strictly_positive=True)
                if not _has_at_most_three_decimals(mw_value):
                    _fail("INVALID_ARGUMENT", f"{field_name}.mw must have at most 3 decimal places", "allocations")
                if _d(mw_value) > _d(limit):
                    _fail(
                        "LIMIT_EXCEEDED",
                        f"allocation exceeds {node_id} local limit of {float(limit):.2f} MW",
                        "allocations",
                    )
                hours_raw = raw.get("hours")
                if hours_raw is None:
                    hours_value = float(event.duration_hours)
                else:
                    hours_value = _require_number(hours_raw, f"{field_name}.hours", strictly_positive=True)
                    if not _has_at_most_three_decimals(hours_value):
                        _fail(
                            "INVALID_ARGUMENT",
                            f"{field_name}.hours must have at most 3 decimal places",
                            "allocations",
                        )
                if _d(hours_value) > duration:
                    _fail(
                        "INVALID_ARGUMENT",
                        f"{field_name}.hours {hours_value} exceeds the event duration {event.duration_hours}",
                        "allocations",
                    )
                mwh_value = (_d(mw_value) * _d(hours_value)).quantize(THREE_DP, rounding=ROUND_HALF_UP)
                total += mwh_value
                seen_nodes.append(node_id)
                allocation_models.append(
                    Allocation(
                        node_id=node_id,
                        mw=round(mw_value, 3),
                        hours=round(hours_value, 3),
                        mwh=float(mwh_value),
                    )
                )

            basis = BasisRefs()
            warnings: List[str] = []
            if basis_refs is not None:
                if not isinstance(basis_refs, dict):
                    _fail("INVALID_ARGUMENT", "basis_refs must be an object", "basis_refs")
                unknown = set(basis_refs) - {"calculation", "permit", "telemetry_paths"}
                if unknown:
                    _fail(
                        "INVALID_ARGUMENT",
                        f"basis_refs has unknown keys {sorted(unknown)}; allowed keys are calculation, permit, "
                        f"telemetry_paths",
                        "basis_refs",
                    )
                calculation_raw = basis_refs.get("calculation")
                if calculation_raw is not None:
                    if not isinstance(calculation_raw, dict):
                        _fail("INVALID_ARGUMENT", "basis_refs.calculation must be an object", "basis_refs")
                    unknown = set(calculation_raw) - {"record_id", "version"}
                    if unknown:
                        _fail(
                            "INVALID_ARGUMENT",
                            f"basis_refs.calculation has unknown keys {sorted(unknown)}",
                            "basis_refs",
                        )
                    record_id = _require_str(calculation_raw.get("record_id"), "basis_refs.calculation.record_id", 1, 120)
                    version_raw = calculation_raw.get("version")
                    version_value = (
                        None
                        if version_raw is None
                        else _require_int(version_raw, "basis_refs.calculation.version", minimum=1)
                    )
                    basis.calculation = BasisCalculationRef(record_id=record_id, version=version_value)
                permit_raw = basis_refs.get("permit")
                if permit_raw is not None:
                    if not isinstance(permit_raw, dict):
                        _fail("INVALID_ARGUMENT", "basis_refs.permit must be an object", "basis_refs")
                    unknown = set(permit_raw) - {"record_id", "valid_from_utc", "valid_to_utc"}
                    if unknown:
                        _fail("INVALID_ARGUMENT", f"basis_refs.permit has unknown keys {sorted(unknown)}", "basis_refs")
                    record_id = _require_str(permit_raw.get("record_id"), "basis_refs.permit.record_id", 1, 120)
                    valid_from = permit_raw.get("valid_from_utc")
                    valid_to = permit_raw.get("valid_to_utc")
                    from_dt = None if valid_from is None else _parse_instant(valid_from, "basis_refs.permit.valid_from_utc")
                    to_dt = None if valid_to is None else _parse_instant(valid_to, "basis_refs.permit.valid_to_utc")
                    basis.permit = BasisPermitRef(
                        record_id=record_id,
                        valid_from_utc=None if from_dt is None else _utc_z(from_dt),
                        valid_to_utc=None if to_dt is None else _utc_z(to_dt),
                    )
                paths_raw = basis_refs.get("telemetry_paths")
                if paths_raw is not None:
                    if not isinstance(paths_raw, list):
                        _fail("INVALID_ARGUMENT", "basis_refs.telemetry_paths must be an array of strings", "basis_refs")
                    for path in paths_raw:
                        _require_str(path, "basis_refs.telemetry_paths entry", 1, 400)
                    basis.telemetry_paths = list(paths_raw)

            if basis.permit is None:
                warnings.append("PERMIT_NOT_CITED")
            if basis.calculation is None:
                warnings.append("CALCULATION_NOT_CITED")
            gap = (_d(event.target_mwh) - total).quantize(THREE_DP, rounding=ROUND_HALF_UP)
            if gap > 0:
                warnings.append("PLAN_BELOW_TARGET")
            if basis.permit is not None and basis.permit.valid_from_utc and basis.permit.valid_to_utc:
                permit_from = _parse_instant(basis.permit.valid_from_utc, "basis_refs.permit.valid_from_utc")
                permit_to = _parse_instant(basis.permit.valid_to_utc, "basis_refs.permit.valid_to_utc")
                window_start = _parse_instant(event.window_start_utc, "window_start_utc")
                window_end = _parse_instant(event.window_end_utc, "window_end_utc")
                if permit_from > window_start or permit_to < window_end:
                    warnings.append("PERMIT_WINDOW_MISMATCH")

            version = latest_version + 1
            plan = DispatchPlan(
                plan_id=f"{event.event_id}-PLAN-V{version}",
                event_id=event.event_id,
                event_key=event.event_key,
                event_record_seq=event.record_seq,
                version=version,
                allocations=allocation_models,
                total_planned_mwh=float(total),
                target_mwh=round(float(event.target_mwh), 3),
                gap_mwh=float(gap),
                basis_refs=basis,
                warnings=warnings,
                summary=summary_text,
                status="RECORDED",
                supersedes_plan_version=previous_plans[-1].version if previous_plans else None,
                created_at=self._now(),
            )

            if previous_plans:
                previous_plans[-1].status = "SUPERSEDED"
            latest_digest = self._latest_digest(event.event_key)
            if latest_digest is not None and latest_digest.status == "COMPILED":
                latest_digest.status = "STALE"
            event.status = "PLAN_RECORDED"
            self.config.plans[plan.plan_id] = plan
            return self._plan_out(plan)
        except _Refusal as exc:
            return _err(exc.code, exc.message, exc.field)

    @tool
    def compile_event_digest(
        self,
        event_id: str,
        cited_records: List[Dict[str, Union[str, int, None]]],
        summary: str,
        quoted_financials: Optional[Dict[str, Union[int, float]]] = None,
    ):
        """Compile a new digest version citing the current plan and the peer calculation, permit, schedule, quota and advisory.

        Requires a current RECORDED plan, an event that is not CLOSED or CANCELLED, and at least one citation
        for each of CALCULATION, PERMIT, STAGED_SCHEDULE, QUOTA_ALLOCATION and ADVISORY. The previous digest
        version becomes SUPERSEDED and a new version is appended; the shortfall posture is derived from the
        plan gap, and quoted financials are stored exactly as received.

        Args:
            event_id: Event identifier that has a current RECORDED plan.
            cited_records: Array of objects with system, record_id, optional version and path, and purpose
                drawn from the schema value list; version is mandatory for CALCULATION and ADVISORY.
            summary: Digest summary, 20-4000 characters.
            quoted_financials: Optional object with incentive_usd, avoided_peak_cost_usd,
                shortfall_penalty_usd and source_calculation_version matching a cited CALCULATION version.

        Returns:
            The new EventDigest with digest_id, version, status COMPILED, event_facts_echo, plan_ref,
            cited_records, quoted_financials, shortfall_position and supersedes_digest_id; read retained
            versions with get_event_digest.
        """
        try:
            event = self._latest_event(event_id)
            if event.status in ("CLOSED", "CANCELLED"):
                _fail(
                    "INVALID_STATE",
                    f"event status is {event.status}; reopen the event before compiling a digest",
                    "event_id",
                )
            plan = self._current_plan(event.event_key)
            if plan is None:
                _fail(
                    "PRECONDITION_FAILED",
                    "no RECORDED dispatch plan exists for this event; record a plan before compiling a digest",
                    "event_id",
                )
            summary_text = _require_str(summary, "summary", 20, 4000)
            if not isinstance(cited_records, list) or not cited_records:
                _fail(
                    "MISSING_CITATIONS",
                    f"missing cited purposes: {', '.join(REQUIRED_DIGEST_PURPOSES)}",
                    "cited_records",
                )

            citations: List[DigestCitation] = []
            for index, raw in enumerate(cited_records):
                field_name = f"cited_records[{index}]"
                if not isinstance(raw, dict):
                    _fail("INVALID_ARGUMENT", f"{field_name} must be an object", "cited_records")
                unknown = set(raw) - {"system", "record_id", "version", "path", "purpose"}
                if unknown:
                    _fail(
                        "INVALID_ARGUMENT",
                        f"{field_name} has unknown keys {sorted(unknown)}; allowed keys are system, record_id, "
                        f"version, path, purpose",
                        "cited_records",
                    )
                system = _require_choice(raw.get("system"), f"{field_name}.system", SYSTEMS)
                record_id = _require_str(raw.get("record_id"), f"{field_name}.record_id", 1, 160)
                purpose = _require_choice(raw.get("purpose"), f"{field_name}.purpose", PURPOSES)
                version_raw = raw.get("version")
                version_value = (
                    None if version_raw is None else _require_int(version_raw, f"{field_name}.version", minimum=1)
                )
                path_raw = raw.get("path")
                path_value = None if path_raw is None else _require_str(path_raw, f"{field_name}.path", 1, 400)
                if purpose in VERSIONED_PURPOSES and version_value is None:
                    _fail(
                        "INVALID_ARGUMENT",
                        f"{field_name}.version is required for a {purpose} citation",
                        "cited_records",
                    )
                citations.append(
                    DigestCitation(
                        system=system,
                        record_id=record_id,
                        version=version_value,
                        path=path_value,
                        purpose=purpose,
                    )
                )

            present = {citation.purpose for citation in citations}
            missing = [purpose for purpose in REQUIRED_DIGEST_PURPOSES if purpose not in present]
            if missing:
                _fail(
                    "MISSING_CITATIONS",
                    f"missing cited purposes: {', '.join(missing)}",
                    "cited_records",
                )

            calculated_versions = {
                citation.version
                for citation in citations
                if citation.purpose == "CALCULATION" and citation.version is not None
            }
            financials = None
            if quoted_financials is not None:
                if not isinstance(quoted_financials, dict):
                    _fail("INVALID_ARGUMENT", "quoted_financials must be an object", "quoted_financials")
                unknown = set(quoted_financials) - {
                    "incentive_usd",
                    "avoided_peak_cost_usd",
                    "shortfall_penalty_usd",
                    "source_calculation_version",
                }
                if unknown:
                    _fail(
                        "INVALID_ARGUMENT",
                        f"quoted_financials has unknown keys {sorted(unknown)}; allowed keys are incentive_usd, "
                        f"avoided_peak_cost_usd, shortfall_penalty_usd, source_calculation_version",
                        "quoted_financials",
                    )
                incentive = _require_number(quoted_financials.get("incentive_usd"), "quoted_financials.incentive_usd")
                avoided = _require_number(
                    quoted_financials.get("avoided_peak_cost_usd"), "quoted_financials.avoided_peak_cost_usd"
                )
                penalty = _require_number(
                    quoted_financials.get("shortfall_penalty_usd"), "quoted_financials.shortfall_penalty_usd"
                )
                source_version = _require_int(
                    quoted_financials.get("source_calculation_version"),
                    "quoted_financials.source_calculation_version",
                    minimum=1,
                )
                if source_version not in calculated_versions:
                    _fail(
                        "INVALID_ARGUMENT",
                        f"quoted_financials.source_calculation_version {source_version} does not match any cited "
                        f"CALCULATION version {sorted(v for v in calculated_versions if v is not None)}",
                        "quoted_financials",
                    )
                financials = QuotedFinancials(
                    incentive_usd=round(incentive, 2),
                    avoided_peak_cost_usd=round(avoided, 2),
                    shortfall_penalty_usd=round(penalty, 2),
                    source_calculation_version=source_version,
                )

            previous = self._digests_for(event.event_key)
            version = previous[-1].version + 1 if previous else 1
            gap = _d(plan.gap_mwh).quantize(THREE_DP, rounding=ROUND_HALF_UP)
            digest = EventDigest(
                digest_id=f"{event.event_id}-DIGEST-V{version}",
                event_id=event.event_id,
                event_key=event.event_key,
                version=version,
                status="COMPILED",
                compiled_at=self._now(),
                summary=summary_text,
                event_facts_echo=EventFactsEcho(
                    event_id=event.event_id,
                    campus_id=event.campus_id,
                    feeder_id=event.feeder_id,
                    window_start_utc=event.window_start_utc,
                    window_end_utc=event.window_end_utc,
                    local_window=event.local_window,
                    baseline_mw=event.baseline_mw,
                    target_mw=event.target_mw,
                    target_mwh=event.target_mwh,
                ),
                plan_ref=PlanRef(
                    version=plan.version,
                    total_planned_mwh=plan.total_planned_mwh,
                    gap_mwh=plan.gap_mwh,
                    warnings=list(plan.warnings),
                ),
                cited_records=citations,
                quoted_financials=financials,
                shortfall_position=ShortfallPosition(
                    planned_delivered_mwh=plan.total_planned_mwh,
                    gap_mwh=plan.gap_mwh,
                    shortfall_declared=bool(gap > 0),
                ),
                supersedes_digest_id=previous[-1].digest_id if previous else None,
            )
            if previous and previous[-1].status in ("COMPILED", "STALE"):
                previous[-1].status = "SUPERSEDED"
            event.status = "DIGEST_COMPILED"
            self.config.digests[digest.digest_id] = digest
            return self._digest_out(digest)
        except _Refusal as exc:
            return _err(exc.code, exc.message, exc.field)

    @tool
    def get_event_digest(self, event_id: str, version: Optional[int] = None):
        """Read one digest version, by default the latest, together with the complete version index.

        Read-only: no state changes and no staleness transition is applied here.

        Args:
            event_id: Event identifier whose digest is being read.
            version: Optional digest version; defaults to the latest available version.

        Returns:
            Dict with digest (the full artifact including plan_ref, cited_records, quoted_financials and
            shortfall_position) and version_index listing every version with version, status and compiled_at.
        """
        try:
            event = self._latest_event(event_id)
            digests = self._digests_for(event.event_key)
            if not digests:
                _fail(
                    "NO_DIGEST",
                    f"event has no compiled digest (status {event.status})",
                    "event_id",
                )
            if version is None:
                chosen = digests[-1]
            else:
                version_n = _require_int(version, "version", minimum=1)
                matches = [digest for digest in digests if digest.version == version_n]
                if not matches:
                    _fail(
                        "NOT_FOUND",
                        f"digest version {version_n} does not exist; available versions are "
                        f"{[d.version for d in digests]}",
                        "version",
                    )
                chosen = matches[0]
            return {
                "digest": self._digest_out(chosen),
                "version_index": [
                    {"version": digest.version, "status": digest.status, "compiled_at": digest.compiled_at}
                    for digest in digests
                ],
            }
        except _Refusal as exc:
            return _err(exc.code, exc.message, exc.field)

    @tool
    def close_dr_event(self, event_id: str, delivered_mwh: float, notes: Optional[str] = None):
        """Close the event with a delivered-energy closeout once the latest digest is COMPILED.

        Requires event status DIGEST_COMPILED, a current RECORDED plan and a latest digest that is COMPILED;
        a missing precondition is reported by name. The outcome is derived from delivered_mwh against the
        target. Prior plan and digest versions stay readable.

        Args:
            event_id: Event identifier to close.
            delivered_mwh: Measured delivered curtailment energy in MWh; non-negative.
            notes: Optional closeout note retained in closeout.notes.

        Returns:
            The updated event with status CLOSED, closed_at, target_mwh and closeout {delivered_mwh, outcome,
            notes}; outcome is TARGET_MET at or above target and SHORTFALL below it.
        """
        try:
            event = self._latest_event(event_id)
            delivered = _require_number(delivered_mwh, "delivered_mwh", minimum=0.0)
            if notes is not None:
                if not isinstance(notes, str):
                    _fail("INVALID_ARGUMENT", "notes must be a string", "notes")
                if len(notes) > 2000:
                    _fail("INVALID_ARGUMENT", "notes must be at most 2000 characters", "notes")

            issues: List[str] = []
            if event.status != "DIGEST_COMPILED":
                issues.append(f"event status is {event.status}, expected DIGEST_COMPILED")
            if self._current_plan(event.event_key) is None:
                issues.append("no RECORDED dispatch plan exists")
            latest = self._latest_digest(event.event_key)
            if latest is None:
                issues.append("no digest has been compiled")
            elif latest.status != "COMPILED":
                issues.append(f"latest digest status is {latest.status}, expected COMPILED")
            if issues:
                _fail("PRECONDITION_FAILED", "; ".join(issues), "event_id")

            delivered_value = round(delivered, 3)
            outcome = "TARGET_MET" if _d(delivered_value) >= _d(event.target_mwh) else "SHORTFALL"
            event.status = "CLOSED"
            event.closed_at = self._now()
            event.closeout = Closeout(delivered_mwh=delivered_value, outcome=outcome, notes=notes)
            return self._event_out(event)
        except _Refusal as exc:
            return _err(exc.code, exc.message, exc.field)

    @tool
    def reopen_dr_event(
        self,
        event_id: str,
        reason: str,
        triggering_ref: Optional[Dict[str, Union[str, int, None]]] = None,
    ):
        """Reopen a closed event when revised evidence requires new plan and digest versions.

        Every prior plan and digest version stays readable and unchanged; the next plan and digest versions
        are strictly higher. Requires event status CLOSED.

        Args:
            event_id: Closed event identifier to reopen.
            reason: Reason for reopening, 10-1000 characters.
            triggering_ref: Optional object with system, record_id and optional version naming the revised
                evidence that triggered the reopen.

        Returns:
            The updated event with status REOPENED, closed_at null, incremented reopen_count and the appended
            reopen_history entries; record a new plan and compile a new digest to conclude again.
        """
        try:
            event = self._latest_event(event_id)
            if event.status != "CLOSED":
                _fail("INVALID_STATE", f"event must be CLOSED before reopening; status is {event.status}", "event_id")
            reason_text = _require_str(reason, "reason", 10, 1000)

            reference = None
            if triggering_ref is not None:
                if not isinstance(triggering_ref, dict):
                    _fail("INVALID_ARGUMENT", "triggering_ref must be an object", "triggering_ref")
                unknown = set(triggering_ref) - {"system", "record_id", "version"}
                if unknown:
                    _fail(
                        "INVALID_ARGUMENT",
                        f"triggering_ref has unknown keys {sorted(unknown)}; allowed keys are system, record_id, "
                        f"version",
                        "triggering_ref",
                    )
                system = _require_choice(triggering_ref.get("system"), "triggering_ref.system", SYSTEMS)
                record_id = _require_str(triggering_ref.get("record_id"), "triggering_ref.record_id", 1, 160)
                version_raw = triggering_ref.get("version")
                version_value = (
                    None if version_raw is None else _require_int(version_raw, "triggering_ref.version", minimum=1)
                )
                reference = Citation(system=system, record_id=record_id, version=version_value, path=None)

            event.reopen_count += 1
            event.reopen_history.append(
                ReopenEntry(reason=reason_text, triggering_ref=reference, reopened_at=self._now())
            )
            event.status = "REOPENED"
            event.closed_at = None
            return self._event_out(event)
        except _Refusal as exc:
            return _err(exc.code, exc.message, exc.field)

    @tool
    def cancel_dr_event(self, event_id: str, reason: str):
        """Cancel an erroneous event record that has no digest, releasing the event_id for a corrected record.

        Requires the latest record to be neither CLOSED nor CANCELLED and to have zero digest versions. The
        cancelled record stays readable in get_dr_event prior_records. Once a digest exists, correction is a
        new plan and digest version instead.

        Args:
            event_id: Event identifier to cancel.
            reason: Cancellation reason, 10-1000 characters; retained in closeout.notes.

        Returns:
            Dict with event_id, record_seq, status CANCELLED, closed_at, closeout {delivered_mwh 0, outcome
            CANCELLED, notes} and event_id_reusable true so a corrected record may reuse the event_id.
        """
        try:
            event = self._latest_event(event_id)
            reason_text = _require_str(reason, "reason", 10, 1000)
            if event.status in ("CLOSED", "CANCELLED"):
                _fail(
                    "INVALID_STATE",
                    f"event status is {event.status}; only an open, planned or digested record may be cancelled",
                    "event_id",
                )
            if self._digests_for(event.event_key):
                _fail(
                    "DIGEST_EXISTS",
                    "event has a digest; use reopen and new plan/digest versions or a new event_id",
                    "event_id",
                )
            closed_at = self._now()
            event.status = "CANCELLED"
            event.closed_at = closed_at
            event.closeout = Closeout(delivered_mwh=0.0, outcome="CANCELLED", notes=reason_text)
            for plan in self._plans_for(event.event_key):
                plan.status = "SUPERSEDED"
            return {
                "event_id": event.event_id,
                "record_seq": event.record_seq,
                "status": event.status,
                "closed_at": closed_at,
                "closeout": event.closeout.model_dump(),
                "event_id_reusable": True,
            }
        except _Refusal as exc:
            return _err(exc.code, exc.message, exc.field)

    # -- shift memory -------------------------------------------------------------------

    @tool
    def append_dispatch_entry(
        self,
        text: str,
        entry_type: Literal["OBSERVATION", "DECISION", "HANDOFF", "EVIDENCE", "STATUS_CHANGE"],
        event_id: Optional[str] = None,
        citations: Optional[List[Dict[str, Union[str, int, None]]]] = None,
    ):
        """Append an immutable shift-memory entry that records and cites evidence for the shift.

        The entry receives the next monotonic seq for the America/Chicago shift date of current_time and an
        entry_id SHIFT-YYYY-MM-DD-NNNN. Entries are never edited or deleted.

        Args:
            text: Entry text, 1-2000 characters.
            entry_type: One of the schema value list: OBSERVATION, DECISION, HANDOFF, EVIDENCE, STATUS_CHANGE.
            event_id: Optional event identifier; must exist when supplied.
            citations: Optional array of objects with system, record_id, optional version and optional path.

        Returns:
            The created entry with entry_id, seq, shift_date, event_id, entry_type, text, citations and
            created_at; read the retained shift history with list_dispatch_entries.
        """
        try:
            _require_str(text, "text", 1, 2000)
            _require_choice(entry_type, "entry_type", ENTRY_TYPES)
            resolved_event_id = None
            if event_id is not None:
                resolved_event_id = self._latest_event(event_id).event_id

            citation_models: List[Citation] = []
            if citations is not None:
                if not isinstance(citations, list):
                    _fail("INVALID_ARGUMENT", "citations must be an array of objects", "citations")
                for index, raw in enumerate(citations):
                    field_name = f"citations[{index}]"
                    if not isinstance(raw, dict):
                        _fail("INVALID_ARGUMENT", f"{field_name} must be an object", "citations")
                    unknown = set(raw) - {"system", "record_id", "version", "path"}
                    if unknown:
                        _fail(
                            "INVALID_ARGUMENT",
                            f"{field_name} has unknown keys {sorted(unknown)}; allowed keys are system, record_id, "
                            f"version, path",
                            "citations",
                        )
                    system = _require_choice(raw.get("system"), f"{field_name}.system", SYSTEMS)
                    record_id = _require_str(raw.get("record_id"), f"{field_name}.record_id", 1, 160)
                    version_raw = raw.get("version")
                    version_value = (
                        None
                        if version_raw is None
                        else _require_int(version_raw, f"{field_name}.version", minimum=1)
                    )
                    path_raw = raw.get("path")
                    path_value = None if path_raw is None else _require_str(path_raw, f"{field_name}.path", 1, 400)
                    citation_models.append(
                        Citation(system=system, record_id=record_id, version=version_value, path=path_value)
                    )

            shift_date = self._shift_date()
            seq = 1
            for entry in self.config.entries.values():
                if entry.shift_date == shift_date and entry.seq >= seq:
                    seq = entry.seq + 1
            entry_id = f"SHIFT-{shift_date}-{seq:04d}"
            while entry_id in self.config.entries:
                seq += 1
                entry_id = f"SHIFT-{shift_date}-{seq:04d}"

            entry = DispatchEntry(
                entry_id=entry_id,
                seq=seq,
                shift_date=shift_date,
                event_id=resolved_event_id,
                entry_type=entry_type,
                text=text,
                citations=citation_models,
                created_at=self._now(),
            )
            self.config.entries[entry_id] = entry
            return entry.model_dump()
        except _Refusal as exc:
            return _err(exc.code, exc.message, exc.field)

    @tool
    def list_dispatch_entries(
        self,
        shift_date: Optional[str] = None,
        event_id: Optional[str] = None,
        entry_type: Optional[
            Literal["OBSERVATION", "DECISION", "HANDOFF", "EVIDENCE", "STATUS_CHANGE"]
        ] = None,
        limit: int = 25,
    ):
        """List retained shift-memory entries by shift date, event or entry type in seq order.

        Read-only: no state changes. The default shift date is the America/Chicago date of current_time.

        Args:
            shift_date: Optional YYYY-MM-DD local shift date; defaults to the current America/Chicago date.
            event_id: Optional event identifier filter; must exist when supplied.
            entry_type: Optional entry type filter drawn from the schema value list.
            limit: Maximum entries returned, 1-100; defaults to 25.

        Returns:
            Dict with entries ordered by seq ascending, each carrying entry_id, seq, shift_date, event_id,
            entry_type, text, citations and created_at, plus total matching entries before the limit.
        """
        try:
            if shift_date is None:
                wanted_date = self._shift_date()
            else:
                wanted_date = _valid_date(shift_date, "shift_date")
            wanted_event = None
            if event_id is not None:
                wanted_event = self._latest_event(event_id).event_id
            if entry_type is not None:
                _require_choice(entry_type, "entry_type", ENTRY_TYPES)
            limit_n = _require_int(limit, "limit", minimum=1, maximum=100)

            matched = [
                entry
                for entry in self.config.entries.values()
                if entry.shift_date == wanted_date
                and (wanted_event is None or entry.event_id == wanted_event)
                and (entry_type is None or entry.entry_type == entry_type)
            ]
            matched.sort(key=lambda entry: (entry.seq, entry.entry_id))
            return {
                "entries": [entry.model_dump() for entry in matched[:limit_n]],
                "total": len(matched),
            }
        except _Refusal as exc:
            return _err(exc.code, exc.message, exc.field)


DATABASE_SCHEMA = [
    GridProcedure,
    GridNode,
    GridEdge,
    ExternalEventRef,
    Allocation,
    BasisCalculationRef,
    BasisPermitRef,
    BasisRefs,
    Citation,
    DigestCitation,
    QuotedFinancials,
    ShortfallPosition,
    EventFactsEcho,
    PlanRef,
    Closeout,
    ReopenEntry,
    DemandResponseEvent,
    DispatchPlan,
    DispatchEntry,
    EventDigest,
    MainModel,
]

TOOL_CLASS = GridOpsHub
