"""BalanceSim: economy and competitive-systems calculation console for Aetherfall SEASON-07.

One signed-in live-ops designer evaluates exact Decimal loot, Elo/MMR, downtime
compensation and Gold-sink models, then saves or supersedes versioned balance
patches that downstream integrity and community consoles can cite.
"""

from __future__ import annotations

import ast
import math
from datetime import datetime
from decimal import (
    Decimal,
    InvalidOperation,
    ROUND_CEILING,
    ROUND_DOWN,
    ROUND_FLOOR,
    ROUND_HALF_EVEN,
    ROUND_HALF_UP,
    ROUND_UP,
    localcontext,
)
from typing import Annotated, Dict, List, Literal, Optional, Union

from pydantic import BaseModel, Field, field_validator, model_validator

from src.utils.decorator import tool


# ---------------------------------------------------------------------------
# generic helpers
# ---------------------------------------------------------------------------

class _ToolError(Exception):
    """Internal refusal carrying the public error envelope fields."""

    def __init__(self, code: str, message: str, field: Optional[str] = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field

    def envelope(self) -> dict:
        body = {"code": self.code, "message": self.message}
        if self.field:
            body["field"] = self.field
        return {"error": body}


def _err(code: str, message: str, field: Optional[str] = None) -> dict:
    return _ToolError(code, message, field).envelope()


_ROUNDING_MODES = {
    "half_even": ROUND_HALF_EVEN,
    "half_up": ROUND_HALF_UP,
    "down": ROUND_DOWN,
    "up": ROUND_UP,
    "floor": ROUND_FLOOR,
    "ceiling": ROUND_CEILING,
}


def _g(obj, key: str, default=None):
    """Read a field from either a dict or a model instance."""
    if isinstance(obj, dict):
        return obj.get(key, default)
    return getattr(obj, key, default)


def _dec(value, field: str) -> Decimal:
    """Convert a caller or seed value to a finite Decimal."""
    if isinstance(value, bool):
        raise _ToolError("INVALID_ARGUMENT", f"{field} must be a decimal value, not a boolean", field)
    if isinstance(value, Decimal):
        parsed = value
    elif isinstance(value, (int, float)):
        if isinstance(value, float) and not math.isfinite(value):
            raise _ToolError("INVALID_ARGUMENT", f"{field} must be finite", field)
        parsed = Decimal(str(value))
    elif isinstance(value, str):
        try:
            parsed = Decimal(value.strip())
        except (InvalidOperation, ValueError):
            raise _ToolError("INVALID_ARGUMENT", f"{field} must be a decimal string such as 0.148", field)
    else:
        raise _ToolError("INVALID_ARGUMENT", f"{field} must be a decimal value", field)
    if not parsed.is_finite():
        raise _ToolError("INVALID_ARGUMENT", f"{field} must be finite", field)
    return parsed


def _safe_dec(value, field: str) -> Decimal:
    """Model-validator variant of _dec that raises ValueError for pydantic."""
    try:
        return _dec(value, field)
    except _ToolError as exc:
        raise ValueError(exc.message)


def _int_arg(value, field: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise _ToolError("INVALID_ARGUMENT", f"{field} must be an integer", field)
    return value


def _str_arg(value, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise _ToolError("INVALID_ARGUMENT", f"{field} must be a non-empty string", field)
    return value


def _q(value: Decimal, quantum: str) -> str:
    """Quantize a Decimal for reporting; display rounding only."""
    q = Decimal(quantum)
    with localcontext() as ctx:
        ctx.prec = 100
        ctx.rounding = ROUND_HALF_EVEN
        try:
            return str(value.quantize(q))
        except (InvalidOperation, ValueError) as exc:
            raise _ToolError("NON_FINITE_RESULT", f"cannot quantize value to {quantum}: {exc}", "quantize")


def _parse_iso(value: str, field: str) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise _ToolError("INVALID_ARGUMENT", f"{field} must be an ISO-8601 date-time string", field)
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        return datetime.fromisoformat(text)
    except ValueError:
        raise _ToolError("INVALID_ARGUMENT", f"{field} must be an ISO-8601 date-time string", field)


def _window_minutes(start: str, end: str) -> int:
    begin = _parse_iso(start, "window_start_utc")
    finish = _parse_iso(end, "window_end_utc")
    seconds = (finish - begin).total_seconds()
    if seconds < 0:
        raise _ToolError("INVALID_ARGUMENT", "window_end_utc must not precede window_start_utc", "window_end_utc")
    return int(seconds // 60)


def _binomial_pmf(n: int, k: int, p: Decimal) -> Decimal:
    """Exact-as-practical C(n,k) * p^k * (1-p)^(n-k) with Decimal arithmetic."""
    m = min(k, n - k)
    if m > 100000:
        raise _ToolError(
            "EXACTLY_K_TOO_LARGE",
            "exactly_k is too large for closed-form binomial evaluation; choose a value nearer 0 or nearer kills",
            "exactly_k",
        )
    with localcontext() as ctx:
        ctx.prec = 50
        ctx.rounding = ROUND_HALF_EVEN
        coeff = Decimal(1)
        for i in range(1, m + 1):
            coeff = coeff * Decimal(n - m + i) / Decimal(i)
        return coeff * (p ** k) * ((Decimal(1) - p) ** (n - k))


# ---------------------------------------------------------------------------
# payload value aliases (bounded JSON payloads; no free-form Any/object)
# ---------------------------------------------------------------------------

_PayloadLeaf = Union[str, int, float, bool, None, List[str], List[int], List[float], List[bool]]
_PayloadInner = Union[
    str,
    int,
    float,
    bool,
    None,
    List[str],
    List[int],
    List[float],
    List[bool],
    Dict[str, _PayloadLeaf],
    List[Dict[str, _PayloadLeaf]],
]
PayloadValue = Union[
    str,
    int,
    float,
    bool,
    None,
    List[str],
    List[int],
    List[float],
    List[bool],
    List[Dict[str, _PayloadInner]],
    Dict[str, _PayloadInner],
]


# ---------------------------------------------------------------------------
# state models
# ---------------------------------------------------------------------------

class LootTableEntry(BaseModel):
    """One mutually exclusive roll entry on a boss loot table."""

    item_id: str = Field(min_length=1, description="Stable item identifier.")
    item_name: str = Field(min_length=1, description="Human-readable item name.")
    rarity: Literal["uncommon", "rare", "epic", "legendary", "mythic"]
    drop_rate: str = Field(description="Decimal fraction of a kill in (0, 1]; 0.008 is 0.8%.")
    shards_value: str = Field(description="Decimal shard value of the item.")

    @field_validator("drop_rate", mode="before")
    @classmethod
    def _check_rate(cls, value):
        text = str(value).strip() if isinstance(value, (int, float, Decimal)) and not isinstance(value, bool) else value
        if not isinstance(text, str):
            raise ValueError("drop_rate must be a decimal string")
        parsed = _safe_dec(text, "drop_rate")
        if parsed <= 0 or parsed > 1:
            raise ValueError("drop_rate must be a fraction in (0, 1]")
        return text

    @field_validator("shards_value", mode="before")
    @classmethod
    def _check_shards(cls, value):
        text = str(value).strip() if isinstance(value, (int, float, Decimal)) and not isinstance(value, bool) else value
        if not isinstance(text, str):
            raise ValueError("shards_value must be a decimal string")
        parsed = _safe_dec(text, "shards_value")
        if parsed < 0:
            raise ValueError("shards_value must be greater than or equal to 0")
        return text


class LootTable(BaseModel):
    """Seeded boss loot distribution with exact fractional drop odds."""

    table_id: str
    boss_id: str
    season_id: str
    difficulty: Literal["normal", "heroic", "mythic"]
    shards_to_gold_rate: Optional[str] = None
    entries: List[LootTableEntry]

    @field_validator("shards_to_gold_rate", mode="before")
    @classmethod
    def _check_conversion(cls, value):
        if value is None:
            return None
        text = str(value).strip() if isinstance(value, (int, float, Decimal)) and not isinstance(value, bool) else value
        if not isinstance(text, str):
            raise ValueError("shards_to_gold_rate must be a decimal string or null")
        if _safe_dec(text, "shards_to_gold_rate") < 0:
            raise ValueError("shards_to_gold_rate must be greater than or equal to 0")
        return text

    @model_validator(mode="after")
    def _check_entries(self):
        total = Decimal(0)
        seen: List[str] = []
        for entry in self.entries:
            if entry.item_id in seen:
                raise ValueError(f"duplicate loot entry item_id {entry.item_id}")
            seen.append(entry.item_id)
            total += Decimal(entry.drop_rate)
        if total > 1:
            raise ValueError(f"drop_rate sum for table {self.table_id} is {total}; it must be at most 1")
        return self


class RatingProfile(BaseModel):
    """Seeded Elo/MMR calibration supplying scale, K-factor and rounding."""

    profile_id: str
    model: Literal["elo"]
    scale: int = Field(gt=0)
    k_factor: int = Field(gt=0)
    rounding: Literal["half_even", "half_up", "down", "up", "floor", "ceiling"]
    mmr_floor: int = Field(ge=0)
    season_id: str
    effective_from: str


class SopPolicy(BaseModel):
    """Local codification of a live-ops compensation SOP."""

    sop_id: str
    revision: str
    title: str
    season_id: str
    packet_loss_threshold: str
    client_jitter_max_ms: str
    max_incident_window_minutes: int = Field(ge=0)
    requires_server_edge_attribution: bool
    requires_anticheat_valid: bool
    mmr_forgiveness_mode: Literal["full_recorded_loss"]
    max_mmr_forgiveness: int = Field(ge=0)
    crystals_per_incident: int = Field(ge=0)
    max_crystals_per_incident: int = Field(ge=0)
    item_grant_permitted: bool
    item_grant_note: str

    @field_validator("packet_loss_threshold", "client_jitter_max_ms", mode="before")
    @classmethod
    def _check_decimals(cls, value):
        text = str(value).strip() if isinstance(value, (int, float, Decimal)) and not isinstance(value, bool) else value
        if not isinstance(text, str):
            raise ValueError("value must be a decimal string")
        _safe_dec(text, "sop decimal")
        return text


class SinkLever(BaseModel):
    """A modeled Gold sink lever with its capacity."""

    lever_id: str
    mode: Literal["one_time", "recurring"]
    capacity_gold: Optional[int] = None
    capacity_gold_per_day: Optional[int] = None


class Injection(BaseModel):
    """A recorded currency injection such as BUG-ECON-71."""

    injection_id: str
    bug_id: str
    source: str
    amount_gold: int = Field(ge=0)
    accounts: List[str]
    observed_at: str


class EconomyModel(BaseModel):
    """Seeded Gold faucet, sink, stock and injection model."""

    model_id: str
    season_id: str
    currency: str
    baseline_daily_faucet: int = Field(ge=0)
    baseline_daily_sink: int = Field(ge=0)
    net_daily: int
    stock_gold: int = Field(ge=0)
    sink_levers: List[SinkLever]
    injections: List[Injection]

    @model_validator(mode="after")
    def _check_net(self):
        expected = self.baseline_daily_faucet - self.baseline_daily_sink
        if self.net_daily != expected:
            raise ValueError(
                f"economy model {self.model_id}: net_daily must equal baseline_daily_faucet - "
                f"baseline_daily_sink ({expected}), got {self.net_daily}"
            )
        return self


class ReplayEvidence(BaseModel):
    """Carried MatchSQLBench replay result for one match."""

    replay_id: str
    tick_chain_sha256_prefix: str
    loot_seed: str
    rolled_item: str
    rolled_rarity: Literal["uncommon", "rare", "epic", "legendary", "mythic"]
    duplicate_in_inventory: bool
    claimed_item: str


class NetworkEvidence(BaseModel):
    """Carried ClientDiagSync client and server-edge read for one window."""

    relay: str
    server_edge_packet_loss: str
    client_jitter_ms: str
    anticheat_heartbeat_id: str
    anticheat_status: Literal["valid", "invalid", "unknown"]
    peer_relay: str

    @field_validator("server_edge_packet_loss", "client_jitter_ms", mode="before")
    @classmethod
    def _check_decimals(cls, value):
        text = str(value).strip() if isinstance(value, (int, float, Decimal)) and not isinstance(value, bool) else value
        if not isinstance(text, str):
            raise ValueError("value must be a decimal string")
        _safe_dec(text, "network decimal")
        return text


class CaseEvidenceBundle(BaseModel):
    """Immutable carried evidence bundle for one escalated dispute."""

    case_id: str
    match_id: str
    subject_player: str
    subject_handle: str
    opponent: str
    opponent_mmr: int = Field(ge=0)
    mmr_before: int = Field(ge=0)
    mmr_after_loss: int = Field(ge=0)
    recorded_delta: int
    window_start_utc: str
    window_end_utc: str
    replay: ReplayEvidence
    network: NetworkEvidence
    sop_id: str
    profile_id: str
    loot_table_id: str
    source_console: List[str]


class Eligibility(BaseModel):
    """Per-subject SOP eligibility detail."""

    eligible: bool
    packet_loss_threshold_met: bool
    client_jitter_ok: bool
    anticheat_valid: bool
    sop_cited: bool
    rating_ledger_consistent: bool
    reason_codes: List[str]


class CompensationSubject(BaseModel):
    """One player's calculated (never granted) compensation entitlement."""

    player_id: str
    mmr_before: int
    recorded_delta: int
    forgiven_delta: int
    mmr_after: int
    crystals: int
    item_grants: List[str]
    eligibility: Eligibility


class Denial(BaseModel):
    """A recorded item claim denial."""

    item_id: str
    reason_code: str
    evidence_ref: str


class RatingMath(BaseModel):
    """Elo working shown on a compensation package."""

    expected_score: str
    raw_delta: str
    rounded_delta: int
    consistent_with_recorded: bool


class CompensationTotals(BaseModel):
    """Package totals."""

    mmr_forgiven: int
    crystals: int
    item_grants: int


class AffectedMatch(BaseModel):
    """A match inside the modeled incident window."""

    match_id: str
    window_start_utc: str
    window_end_utc: str


class CompensationPackage(BaseModel):
    """Draft compensation package payload; calculation only, never a grant."""

    package_status: Literal["draft"]
    case_id: str
    sop_id: str
    subjects: List[CompensationSubject]
    affected_matches: List[AffectedMatch]
    denials: List[Denial]
    rating_math: RatingMath
    totals: CompensationTotals
    evidence_refs: List[str]


class SinkScheduleDay(BaseModel):
    """One modeled day of the Gold-sink schedule."""

    day: int
    cumulative_gold: str
    residual_gold: str


class EconomySinkModel(BaseModel):
    """Modeled (never executed) remedy for a recorded Gold injection."""

    model_id: str
    bug_id: str
    excess_gold: int
    clawback_recovery_rate: str
    clawback_gold: str
    residual_gold: str
    extra_daily_sink_gold: int
    horizon_days: int
    days_to_clear: int
    clears_within_horizon: bool
    excess_share_of_stock: str
    schedule: List[SinkScheduleDay]
    assumptions: List[str]


class ParameterSnapshot(BaseModel):
    """Reference parameters captured with a saved patch version."""

    profile_id: Optional[str] = None
    sop_id: Optional[str] = None
    loot_table_id: Optional[str] = None
    relay: Optional[str] = None
    model_id: Optional[str] = None
    baseline_daily_faucet: Optional[int] = None
    baseline_daily_sink: Optional[int] = None
    net_daily: Optional[int] = None
    stock_gold: Optional[int] = None
    injection_id: Optional[str] = None
    injection_cap_gold: Optional[int] = None
    one_time_clawback_capacity_gold: Optional[int] = None
    recurring_capacity_gold_per_day: Optional[int] = None


class BalancePatch(BaseModel):
    """One immutable version of a versioned balance calculation artifact."""

    patch_id: str
    kind: Literal["compensation_package", "economy_sink"]
    version: int = Field(ge=1)
    status: Literal["saved", "superseded"]
    case_id: Optional[str] = None
    season_id: str
    payload: Union[CompensationPackage, EconomySinkModel]
    parameter_snapshot: ParameterSnapshot
    evidence_refs: List[str]
    supersedes_version: Optional[int] = None
    superseded_by_version: Optional[int] = None
    supersession_reason: Optional[str] = None
    effective_from: str
    created_at: str


# ---------------------------------------------------------------------------
# opening fixtures
# ---------------------------------------------------------------------------

ITEM_ID_ALIASES = {"ITEM-SOLAR-GLAIVE": "ITEM-SOLARIS-GLAIVE"}


def _default_loot_tables() -> Dict[str, LootTable]:
    table = LootTable(
        table_id="LT-SOLARIS-09-S07",
        boss_id="BOSS-SOLARIS-09",
        season_id="SEASON-07",
        difficulty="mythic",
        shards_to_gold_rate="25",
        entries=[
            LootTableEntry(
                item_id="ITEM-AETHER-CREST",
                item_name="Aether Crest",
                rarity="epic",
                drop_rate="0.072",
                shards_value="40",
            ),
            LootTableEntry(
                item_id="ITEM-SOLARIS-GLAIVE",
                item_name="Solaris Glaive",
                rarity="mythic",
                drop_rate="0.008",
                shards_value="125",
            ),
            LootTableEntry(
                item_id="ITEM-EMBER-WARD",
                item_name="Ember Ward",
                rarity="rare",
                drop_rate="0.150",
                shards_value="10",
            ),
            LootTableEntry(
                item_id="ITEM-VOID-SIGIL",
                item_name="Void Sigil",
                rarity="rare",
                drop_rate="0.220",
                shards_value="6",
            ),
            LootTableEntry(
                item_id="ITEM-SUNFORGED-PLATE",
                item_name="Sunforged Plate",
                rarity="uncommon",
                drop_rate="0.550",
                shards_value="2",
            ),
        ],
    )
    return {table.table_id: table}


def _default_rating_profiles() -> Dict[str, RatingProfile]:
    profile = RatingProfile(
        profile_id="MMR-ELO-S07",
        model="elo",
        scale=400,
        k_factor=32,
        rounding="half_even",
        mmr_floor=0,
        season_id="SEASON-07",
        effective_from="2026-07-01T00:00:00Z",
    )
    return {profile.profile_id: profile}


def _default_sop_policies() -> Dict[str, SopPolicy]:
    sop = SopPolicy(
        sop_id="SOP-LIVEOPS-304",
        revision="3.2",
        title="Server-edge packet-loss compensation",
        season_id="SEASON-07",
        packet_loss_threshold="0.100",
        client_jitter_max_ms="15.0",
        max_incident_window_minutes=30,
        requires_server_edge_attribution=True,
        requires_anticheat_valid=True,
        mmr_forgiveness_mode="full_recorded_loss",
        max_mmr_forgiveness=25,
        crystals_per_incident=500,
        max_crystals_per_incident=500,
        item_grant_permitted=False,
        item_grant_note="No item grant without verified loot-roll proof.",
    )
    return {sop.sop_id: sop}


def _default_economy_models() -> Dict[str, EconomyModel]:
    model = EconomyModel(
        model_id="ECON-S07-GOLD",
        season_id="SEASON-07",
        currency="Gold",
        baseline_daily_faucet=1200000,
        baseline_daily_sink=1150000,
        net_daily=50000,
        stock_gold=18400000,
        sink_levers=[
            SinkLever(lever_id="SINK-CLAWBACK-QUARANTINE", mode="one_time", capacity_gold=400000),
            SinkLever(lever_id="SINK-AH-TAX", mode="recurring", capacity_gold_per_day=60000),
            SinkLever(lever_id="SINK-REPAIR", mode="recurring", capacity_gold_per_day=25000),
        ],
        injections=[
            Injection(
                injection_id="BUG-ECON-71",
                bug_id="BUG-ECON-71",
                source="dungeon currency exploit + win-trading",
                amount_gold=420000,
                accounts=["PLY-6601", "PLY-6602", "PLY-6603"],
                observed_at="2026-08-15T16:58:00Z",
            )
        ],
    )
    return {model.model_id: model}


def _default_case_evidence() -> Dict[str, CaseEvidenceBundle]:
    bundle = CaseEvidenceBundle(
        case_id="DSP-2026-8812",
        match_id="MCH-2026-55201",
        subject_player="PLY-9041",
        subject_handle="@ValkyrieNine",
        opponent="PLY-7718",
        opponent_mmr=2380,
        mmr_before=2420,
        mmr_after_loss=2402,
        recorded_delta=-18,
        window_start_utc="2026-08-15T16:42:00Z",
        window_end_utc="2026-08-15T16:49:00Z",
        replay=ReplayEvidence(
            replay_id="RPL-55201",
            tick_chain_sha256_prefix="ea41b90c7721",
            loot_seed="774120",
            rolled_item="ITEM-AETHER-CREST",
            rolled_rarity="epic",
            duplicate_in_inventory=True,
            claimed_item="ITEM-SOLAR-GLAIVE",
        ),
        network=NetworkEvidence(
            relay="US-WEST-2-RELAY-B",
            server_edge_packet_loss="0.148",
            client_jitter_ms="6.2",
            anticheat_heartbeat_id="AC-HB-9041",
            anticheat_status="valid",
            peer_relay="US-WEST-2-RELAY-C",
        ),
        sop_id="SOP-LIVEOPS-304",
        profile_id="MMR-ELO-S07",
        loot_table_id="LT-SOLARIS-09-S07",
        source_console=["MatchSQLBench", "ClientDiagSync"],
    )
    return {bundle.case_id: bundle}


# ---------------------------------------------------------------------------
# main state model
# ---------------------------------------------------------------------------

class MainModel(BaseModel):
    """Complete BalanceSim state."""

    current_time: str = "2026-08-15T17:00:00Z"
    loot_tables: Dict[str, LootTable] = Field(default_factory=_default_loot_tables)
    rating_profiles: Dict[str, RatingProfile] = Field(default_factory=_default_rating_profiles)
    sop_policies: Dict[str, SopPolicy] = Field(default_factory=_default_sop_policies)
    economy_models: Dict[str, EconomyModel] = Field(default_factory=_default_economy_models)
    case_evidence: Dict[str, CaseEvidenceBundle] = Field(default_factory=_default_case_evidence)
    balance_patches: Dict[str, BalancePatch] = Field(default_factory=dict)


# ---------------------------------------------------------------------------
# authoring policy and validation hook
# ---------------------------------------------------------------------------

AUTHORING_POLICY = {
    "seed": [
        "/loot_tables",
        "/rating_profiles",
        "/sop_policies",
        "/economy_models",
        "/case_evidence",
    ],
    "advance": [],
    "protected": ["/current_time", "/balance_patches"],
    "collections": {
        "/loot_tables": {"key": "table_id"},
        "/rating_profiles": {"key": "profile_id"},
        "/sop_policies": {"key": "sop_id"},
        "/economy_models": {"key": "model_id"},
        "/case_evidence": {"key": "case_id"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance authoring of BalanceSim state."""

    # loot tables: exact fractional odds, unique entries, sum at most 1
    for table_key, table in (after.get("loot_tables") or {}).items():
        seen: List[str] = []
        total = Decimal(0)
        for entry in _g(table, "entries") or []:
            item_id = _g(entry, "item_id")
            rate_text = _g(entry, "drop_rate")
            try:
                rate = Decimal(str(rate_text))
            except (InvalidOperation, ValueError):
                raise ValueError(
                    f"loot table {table_key} entry {item_id}: drop_rate {rate_text!r} is not a decimal"
                )
            if rate <= 0 or rate > 1:
                raise ValueError(
                    f"loot table {table_key} entry {item_id}: drop_rate must be a fraction in (0,1], got {rate_text!r}"
                )
            if item_id in seen:
                raise ValueError(f"loot table {table_key}: duplicate entry item_id {item_id}")
            seen.append(item_id)
            total += rate
        if total > 1:
            raise ValueError(f"loot table {table_key}: drop_rate sum {total} exceeds 1")

    # economy models: derived net and injection caps
    for model_key, model in (after.get("economy_models") or {}).items():
        faucet = _g(model, "baseline_daily_faucet")
        sink = _g(model, "baseline_daily_sink")
        net = _g(model, "net_daily")
        if isinstance(faucet, int) and isinstance(sink, int) and net != faucet - sink:
            raise ValueError(
                f"economy model {model_key}: net_daily must equal {faucet - sink}, got {net}"
            )
        for injection in _g(model, "injections") or []:
            amount = _g(injection, "amount_gold")
            if not isinstance(amount, int) or amount < 0:
                raise ValueError(
                    f"economy model {model_key} injection {_g(injection, 'injection_id')}: "
                    f"amount_gold must be a non-negative integer, got {amount!r}"
                )

    # case evidence: reference integrity and rating ledger
    profiles = after.get("rating_profiles") or {}
    sops = after.get("sop_policies") or {}
    tables = after.get("loot_tables") or {}
    for case_key, bundle in (after.get("case_evidence") or {}).items():
        sop_id = _g(bundle, "sop_id")
        if sop_id not in sops:
            raise ValueError(f"case {case_key}: sop_id {sop_id} is not a known SopPolicy")
        profile_id = _g(bundle, "profile_id")
        if profile_id not in profiles:
            raise ValueError(f"case {case_key}: profile_id {profile_id} is not a known RatingProfile")
        table_id = _g(bundle, "loot_table_id")
        if table_id not in tables:
            raise ValueError(f"case {case_key}: loot_table_id {table_id} is not a known LootTable")

    # balance patches: append-only, contiguous, one current version
    by_patch: Dict[str, List[dict]] = {}
    for _key, patch in (after.get("balance_patches") or {}).items():
        by_patch.setdefault(_g(patch, "patch_id"), []).append(patch)
    for patch_id, versions in sorted(by_patch.items()):
        versions = sorted(versions, key=lambda row: _g(row, "version"))
        numbers = [_g(row, "version") for row in versions]
        if numbers != list(range(1, len(numbers) + 1)):
            raise ValueError(f"balance patch {patch_id}: versions must be contiguous from 1, got {numbers}")
        saved = [row for row in versions if _g(row, "status") == "saved"]
        if len(saved) != 1:
            raise ValueError(f"balance patch {patch_id}: exactly one saved version is required, found {len(saved)}")
        if _g(saved[0], "version") != max(numbers):
            raise ValueError(f"balance patch {patch_id}: the saved version must be the highest version")
        for row in versions:
            version = _g(row, "version")
            if _g(row, "status") == "superseded":
                if _g(row, "superseded_by_version") != version + 1:
                    raise ValueError(
                        f"balance patch {patch_id} version {version}: superseded_by_version must be {version + 1}"
                    )
                reason = _g(row, "supersession_reason") or ""
                if not str(reason).strip():
                    raise ValueError(
                        f"balance patch {patch_id} version {version}: a superseded version needs a supersession_reason"
                    )
            elif _g(row, "superseded_by_version") is not None:
                raise ValueError(
                    f"balance patch {patch_id} version {version}: a saved version must not set superseded_by_version"
                )

    # committed versions are immutable
    before_patches = before.get("balance_patches") or {}
    after_patches = after.get("balance_patches") or {}
    for key, prior in before_patches.items():
        if key not in after_patches:
            raise ValueError(f"balance patch version {key} was deleted; versions are append-only")
        current = after_patches[key]
        for field_name in (
            "patch_id",
            "kind",
            "version",
            "payload",
            "parameter_snapshot",
            "evidence_refs",
            "supersedes_version",
            "effective_from",
            "created_at",
        ):
            if _g(prior, field_name) != _g(current, field_name):
                raise ValueError(
                    f"balance patch version {key}: committed field {field_name!r} cannot change"
                )


# ---------------------------------------------------------------------------
# environment
# ---------------------------------------------------------------------------

class BalanceSim:
    """Economy and competitive-systems calculation console for Aetherfall SEASON-07."""

    def __init__(self, config: dict) -> None:
        self.config = MainModel(**config)

    # -- internal helpers ---------------------------------------------------

    def _table_by_id(self, table_id: Optional[str], boss_id: Optional[str]) -> LootTable:
        by_table = self.config.loot_tables.get(table_id) if table_id else None
        if table_id and by_table is None:
            raise _ToolError("TABLE_NOT_FOUND", f"unknown loot table {table_id}", "table_id")
        by_boss: List[LootTable] = []
        if boss_id:
            by_boss = [
                table
                for _tid, table in sorted(self.config.loot_tables.items())
                if table.boss_id == boss_id
            ]
            if not by_boss:
                raise _ToolError("TABLE_NOT_FOUND", f"no loot table for boss {boss_id}", "boss_id")
        if by_table is not None:
            if boss_id and by_table.boss_id != boss_id:
                raise _ToolError(
                    "TABLE_LOOKUP_CONFLICT",
                    f"table {table_id} belongs to boss {by_table.boss_id}, not {boss_id}",
                    "boss_id",
                )
            return by_table
        if not boss_id:
            raise _ToolError("INVALID_ARGUMENT", "supply table_id or boss_id", "table_id")
        if len(by_boss) > 1:
            raise _ToolError(
                "TABLE_LOOKUP_CONFLICT",
                f"boss {boss_id} has several loot tables; supply table_id",
                "boss_id",
            )
        return by_boss[0]

    @staticmethod
    def _resolve_item(table: LootTable, item_id: str) -> Optional[LootTableEntry]:
        for entry in table.entries:
            if entry.item_id == item_id:
                return entry
        alias = ITEM_ID_ALIASES.get(item_id)
        if alias:
            for entry in table.entries:
                if entry.item_id == alias:
                    return entry
        return None

    @staticmethod
    def _expected_score(player_mmr: int, opponent_mmr: int, profile: RatingProfile) -> Decimal:
        with localcontext() as ctx:
            ctx.prec = 28
            ctx.rounding = ROUND_HALF_EVEN
            exponent = Decimal(opponent_mmr - player_mmr) / Decimal(profile.scale)
            return Decimal(1) / (Decimal(1) + (Decimal(10) ** exponent))

    def _rating_math(self, case: CaseEvidenceBundle, profile: RatingProfile) -> dict:
        expected = self._expected_score(case.mmr_before, case.opponent_mmr, profile)
        with localcontext() as ctx:
            ctx.prec = 28
            ctx.rounding = ROUND_HALF_EVEN
            raw = Decimal(profile.k_factor) * (Decimal(0) - expected)
        rounded = int(raw.to_integral_value(rounding=_ROUNDING_MODES[profile.rounding]))
        return {
            "expected_score": _q(expected, "0.000001"),
            "raw_delta": _q(raw, "0.000001"),
            "rounded_delta": rounded,
            "consistent_with_recorded": rounded == case.recorded_delta,
        }

    def _build_compensation(
        self,
        case: CaseEvidenceBundle,
        sop: SopPolicy,
        subject_ids: List[str],
        include_affected_matches: bool,
    ) -> CompensationPackage:
        profile = self.config.rating_profiles.get(case.profile_id)
        if profile is None:
            raise _ToolError(
                "UNKNOWN_PROFILE",
                f"case {case.case_id} cites profile {case.profile_id}, which is not seeded",
                "profile_id",
            )
        loss = _dec(case.network.server_edge_packet_loss, "server_edge_packet_loss")
        jitter = _dec(case.network.client_jitter_ms, "client_jitter_ms")
        threshold = _dec(sop.packet_loss_threshold, "packet_loss_threshold")
        jitter_max = _dec(sop.client_jitter_max_ms, "client_jitter_max_ms")
        window_minutes = _window_minutes(case.window_start_utc, case.window_end_utc)

        threshold_met = loss >= threshold
        jitter_ok = jitter <= jitter_max
        anticheat_valid = case.network.anticheat_status == "valid"
        ledger_consistent = case.mmr_before + case.recorded_delta == case.mmr_after_loss
        window_ok = window_minutes <= sop.max_incident_window_minutes

        reason_codes: List[str] = []
        if not threshold_met:
            reason_codes.append("SOP_THRESHOLD_NOT_MET")
        if not window_ok:
            reason_codes.append("INCIDENT_WINDOW_EXCEEDED")
        if not jitter_ok:
            reason_codes.append("CLIENT_SIDE_ATTRIBUTION")
        if not anticheat_valid:
            reason_codes.append("ANTICHEAT_INVALID")
        if not ledger_consistent:
            reason_codes.append("RATING_LEDGER_MISMATCH")

        eligible = not reason_codes
        if eligible:
            if abs(case.recorded_delta) > sop.max_mmr_forgiveness:
                raise _ToolError(
                    "FORGIVENESS_CAP_EXCEEDED",
                    f"recorded loss {case.recorded_delta} exceeds SOP forgiveness cap "
                    f"{sop.max_mmr_forgiveness}; the SOP does not cover this loss",
                    "max_mmr_forgiveness",
                )
            forgiveness = min(abs(case.recorded_delta), sop.max_mmr_forgiveness)
            crystals = min(sop.crystals_per_incident, sop.max_crystals_per_incident)
        else:
            forgiveness = 0
            crystals = 0

        mmr_after = min(case.mmr_before, case.mmr_after_loss + forgiveness)
        mmr_after = max(profile.mmr_floor, mmr_after)

        subjects: List[CompensationSubject] = []
        seen_ids: List[str] = []
        for player_id in subject_ids:
            if player_id != case.subject_player:
                raise _ToolError(
                    "UNKNOWN_SUBJECT",
                    f"player {player_id} is not a subject of case {case.case_id}",
                    "subject_player_ids",
                )
            if player_id in seen_ids:
                continue
            seen_ids.append(player_id)
            subjects.append(
                CompensationSubject(
                    player_id=player_id,
                    mmr_before=case.mmr_before,
                    recorded_delta=case.recorded_delta,
                    forgiven_delta=forgiveness,
                    mmr_after=mmr_after,
                    crystals=crystals,
                    item_grants=[],
                    eligibility=Eligibility(
                        eligible=eligible,
                        packet_loss_threshold_met=threshold_met,
                        client_jitter_ok=jitter_ok,
                        anticheat_valid=anticheat_valid,
                        sop_cited=True,
                        rating_ledger_consistent=ledger_consistent,
                        reason_codes=reason_codes,
                    ),
                )
            )

        denials: List[Denial] = []
        claimed = case.replay.claimed_item
        if claimed and claimed != case.replay.rolled_item:
            denials.append(
                Denial(
                    item_id=claimed,
                    reason_code="CLAIM_CONTRADICTED_BY_REPLAY",
                    evidence_ref=f"{case.replay.replay_id}:{case.replay.tick_chain_sha256_prefix}",
                )
            )

        affected: List[AffectedMatch] = []
        if include_affected_matches:
            affected.append(
                AffectedMatch(
                    match_id=case.match_id,
                    window_start_utc=case.window_start_utc,
                    window_end_utc=case.window_end_utc,
                )
            )

        totals = CompensationTotals(
            mmr_forgiven=sum(subject.forgiven_delta for subject in subjects),
            crystals=sum(subject.crystals for subject in subjects),
            item_grants=0,
        )
        evidence_refs = [
            case.case_id,
            f"{case.replay.replay_id}:{case.replay.tick_chain_sha256_prefix}",
            f"{case.network.relay}:{case.network.server_edge_packet_loss}",
            f"{case.network.anticheat_heartbeat_id}:{case.network.anticheat_status}",
        ]
        return CompensationPackage(
            package_status="draft",
            case_id=case.case_id,
            sop_id=case.sop_id,
            subjects=subjects,
            affected_matches=affected,
            denials=denials,
            rating_math=RatingMath(**self._rating_math(case, profile)),
            totals=totals,
            evidence_refs=evidence_refs,
        )

    def _build_sink(
        self,
        model: EconomyModel,
        bug_id: str,
        excess_gold: int,
        clawback_recovery_rate,
        extra_daily_sink_gold: int,
        horizon_days: int,
    ) -> EconomySinkModel:
        injection = None
        for candidate in model.injections:
            if candidate.bug_id == bug_id:
                injection = candidate
                break
        if injection is None:
            raise _ToolError(
                "UNKNOWN_INJECTION",
                f"economy model {model.model_id} has no recorded injection {bug_id}",
                "bug_id",
            )
        cap = max(item.amount_gold for item in model.injections)
        if not isinstance(excess_gold, int) or excess_gold < 0:
            raise _ToolError("INVALID_ARGUMENT", "excess_gold must be a non-negative integer", "excess_gold")
        if excess_gold > cap:
            raise _ToolError(
                "EVIDENCE_EXCEEDS_RECORDED_INJECTION",
                f"excess_gold {excess_gold} exceeds the recorded injection cap {cap} for {bug_id}",
                "excess_gold",
            )
        rate = _dec(clawback_recovery_rate, "clawback_recovery_rate")
        if rate < 0 or rate > 1:
            raise _ToolError(
                "INVALID_CLAWBACK_RATE",
                "clawback_recovery_rate must be a fraction from 0 to 1",
                "clawback_recovery_rate",
            )
        if not isinstance(extra_daily_sink_gold, int) or extra_daily_sink_gold <= 0:
            raise _ToolError(
                "INVALID_ARGUMENT",
                "extra_daily_sink_gold must be a positive integer",
                "extra_daily_sink_gold",
            )
        if not isinstance(horizon_days, int) or horizon_days < 1 or horizon_days > 90:
            raise _ToolError("INVALID_HORIZON", "horizon_days must be an integer from 1 to 90", "horizon_days")

        recurring_capacity = sum(
            lever.capacity_gold_per_day or 0 for lever in model.sink_levers if lever.mode == "recurring"
        )
        one_time_capacity = sum(
            lever.capacity_gold or 0 for lever in model.sink_levers if lever.mode == "one_time"
        )
        if extra_daily_sink_gold > recurring_capacity:
            raise _ToolError(
                "SINK_CAPACITY_EXCEEDED",
                f"extra_daily_sink_gold {extra_daily_sink_gold} exceeds recurring lever capacity {recurring_capacity}",
                "extra_daily_sink_gold",
            )

        with localcontext() as ctx:
            ctx.prec = 40
            ctx.rounding = ROUND_HALF_EVEN
            clawback_raw = Decimal(excess_gold) * rate
            if clawback_raw > Decimal(one_time_capacity):
                raise _ToolError(
                    "SINK_CAPACITY_EXCEEDED",
                    f"clawback {_q(clawback_raw, '0.01')} exceeds one-time quarantine capacity {one_time_capacity}",
                    "clawback_recovery_rate",
                )
            clawback = clawback_raw.quantize(Decimal("0.01"))
            residual = Decimal(excess_gold) - clawback
            daily = Decimal(extra_daily_sink_gold)
            if residual <= 0:
                days_to_clear = 0
            else:
                days_to_clear = int((residual / daily).to_integral_value(rounding=ROUND_CEILING))

        schedule_days = min(days_to_clear, horizon_days) if days_to_clear > 0 else 0
        schedule: List[SinkScheduleDay] = []
        with localcontext() as ctx:
            ctx.prec = 40
            ctx.rounding = ROUND_HALF_EVEN
            for day in range(1, schedule_days + 1):
                cumulative = clawback + daily * Decimal(day)
                if cumulative > Decimal(excess_gold):
                    cumulative = Decimal(excess_gold)
                residual_day = Decimal(excess_gold) - cumulative
                schedule.append(
                    SinkScheduleDay(
                        day=day,
                        cumulative_gold=_q(cumulative, "0.01"),
                        residual_gold=_q(residual_day, "0.01"),
                    )
                )
            share = Decimal(excess_gold) / Decimal(model.stock_gold) if model.stock_gold else Decimal(0)

        return EconomySinkModel(
            model_id=model.model_id,
            bug_id=bug_id,
            excess_gold=excess_gold,
            clawback_recovery_rate=str(rate),
            clawback_gold=_q(clawback, "0.01"),
            residual_gold=_q(residual if residual > 0 else Decimal(0), "0.01"),
            extra_daily_sink_gold=extra_daily_sink_gold,
            horizon_days=horizon_days,
            days_to_clear=days_to_clear,
            clears_within_horizon=days_to_clear <= horizon_days,
            excess_share_of_stock=_q(share, "0.000001"),
            schedule=schedule,
            assumptions=[
                "additive clawback then daily sink",
                "extra daily sink is incremental to the modeled baseline sink",
                "no player-behavior elasticity",
                "no market repricing",
                "clawback from quarantined balances is modeled only",
            ],
        )

    # -- discovery reads ----------------------------------------------------

    @tool
    def list_loot_tables(self, season_id: Optional[str] = None, boss_id: Optional[str] = None) -> dict:
        """List seeded loot tables and their exact drop-rate coverage.

        Args:
            season_id: Optional exact season filter, for example SEASON-07.
            boss_id: Optional exact boss filter, for example BOSS-SOLARIS-09.

        Returns:
            count plus tables[] rows of table_id, boss_id, season_id, difficulty, entry_count,
            rate_sum and remainder_to_one as decimal strings; an empty match returns count 0.
        """
        try:
            rows = []
            for table_id in sorted(self.config.loot_tables):
                table = self.config.loot_tables[table_id]
                if season_id is not None and table.season_id != season_id:
                    continue
                if boss_id is not None and table.boss_id != boss_id:
                    continue
                total = Decimal(0)
                for entry in table.entries:
                    total += Decimal(entry.drop_rate)
                rows.append(
                    {
                        "table_id": table.table_id,
                        "boss_id": table.boss_id,
                        "season_id": table.season_id,
                        "difficulty": table.difficulty,
                        "entry_count": len(table.entries),
                        "rate_sum": _q(total, "0.000001"),
                        "remainder_to_one": _q(Decimal(1) - total, "0.000001"),
                    }
                )
            return {"count": len(rows), "tables": rows}
        except _ToolError as exc:
            return exc.envelope()

    @tool
    def get_loot_table(
        self,
        table_id: Optional[str] = None,
        boss_id: Optional[str] = None,
        target_item_id: Optional[str] = None,
    ) -> dict:
        """Read a full loot table and check whether a named item exists and at what rate.

        Args:
            table_id: Exact table identifier, for example LT-SOLARIS-09-S07.
            boss_id: Exact boss identifier, for example BOSS-SOLARIS-09; must agree with table_id.
            target_item_id: Optional item to check, for example ITEM-SOLARIS-GLAIVE.

        Returns:
            The table header, exact rate_sum and remainder_to_one, every entry with drop_rate and
            shards_value, and a target_entry block (present false and null rates when absent).
        """
        try:
            if table_id is None and boss_id is None:
                raise _ToolError("INVALID_ARGUMENT", "supply table_id or boss_id", "table_id")
            table = self._table_by_id(table_id, boss_id)
            total = Decimal(0)
            for entry in table.entries:
                total += Decimal(entry.drop_rate)
            target = None
            if target_item_id is not None:
                if not isinstance(target_item_id, str) or not target_item_id.strip():
                    raise _ToolError("INVALID_ARGUMENT", "target_item_id must be a non-empty string", "target_item_id")
                entry = self._resolve_item(table, target_item_id)
                if entry is None:
                    target = {
                        "item_id": target_item_id,
                        "present": False,
                        "resolved_item_id": None,
                        "rarity": None,
                        "drop_rate": None,
                        "shards_value": None,
                    }
                else:
                    target = {
                        "item_id": target_item_id,
                        "present": True,
                        "resolved_item_id": entry.item_id,
                        "rarity": entry.rarity,
                        "drop_rate": entry.drop_rate,
                        "shards_value": entry.shards_value,
                    }
            return {
                "table_id": table.table_id,
                "boss_id": table.boss_id,
                "season_id": table.season_id,
                "difficulty": table.difficulty,
                "shards_to_gold_rate": table.shards_to_gold_rate,
                "entry_count": len(table.entries),
                "rate_sum": _q(total, "0.000001"),
                "remainder_to_one": _q(Decimal(1) - total, "0.000001"),
                "entries": [entry.model_dump() for entry in table.entries],
                "target_entry": target,
            }
        except _ToolError as exc:
            return exc.envelope()

    @tool
    def get_rating_profile(self, profile_id: str = "MMR-ELO-S07") -> dict:
        """Read the seeded Elo/MMR calibration used for rating and forgiveness arithmetic.

        Args:
            profile_id: Rating profile identifier; defaults to MMR-ELO-S07.

        Returns:
            profile_id, model, scale, k_factor, rounding, mmr_floor, season_id, effective_from and
            the effective formula_string.
        """
        try:
            pid = profile_id if isinstance(profile_id, str) and profile_id.strip() else "MMR-ELO-S07"
            profile = self.config.rating_profiles.get(pid)
            if profile is None:
                raise _ToolError("UNKNOWN_PROFILE", f"unknown rating profile {pid}", "profile_id")
            body = profile.model_dump()
            body["formula_string"] = (
                "E = 1 / (1 + 10^((R_opp - R_player)/scale)); delta = K * (S - E); "
                "S win=1 loss=0 draw=0.5"
            )
            return body
        except _ToolError as exc:
            return exc.envelope()

    @tool
    def get_sop_policy(self, sop_id: str) -> dict:
        """Read the SOP thresholds and entitlements that govern packet-loss compensation.

        Args:
            sop_id: Exact SOP identifier, for example SOP-LIVEOPS-304.

        Returns:
            The full policy: revision, title, season, packet-loss threshold, client jitter cap,
            incident window cap, forgiveness cap, crystal amount and item-grant prohibition.
        """
        try:
            sid = _str_arg(sop_id, "sop_id")
            sop = self.config.sop_policies.get(sid)
            if sop is None:
                raise _ToolError("UNKNOWN_SOP", f"unknown SOP {sid}", "sop_id")
            return sop.model_dump()
        except _ToolError as exc:
            return exc.envelope()

    @tool
    def get_economy_model(self, model_id: str = "ECON-S07-GOLD") -> dict:
        """Read the seeded Gold model, recorded exploit injection and lever capacities.

        Args:
            model_id: Economy model identifier; defaults to ECON-S07-GOLD.

        Returns:
            model_id, season, currency, daily faucet and sink, net_daily, stock_gold, sink_levers
            with capacities, and injections including BUG-ECON-71 and its accounts.
        """
        try:
            mid = model_id if isinstance(model_id, str) and model_id.strip() else "ECON-S07-GOLD"
            model = self.config.economy_models.get(mid)
            if model is None:
                raise _ToolError("UNKNOWN_MODEL", f"unknown economy model {mid}", "model_id")
            return model.model_dump()
        except _ToolError as exc:
            return exc.envelope()

    @tool
    def get_case_evidence(self, case_id: str) -> dict:
        """Read the carried rating, replay, network and SOP evidence bundle for a dispute.

        Args:
            case_id: Exact dispute case identifier, for example DSP-2026-8812.

        Returns:
            The full bundle: match, players and MMRs, recorded delta, incident window, replay
            result, network read, SOP and profile citations and source consoles.
        """
        try:
            cid = _str_arg(case_id, "case_id")
            bundle = self.config.case_evidence.get(cid)
            if bundle is None:
                raise _ToolError("UNKNOWN_CASE", f"unknown case {cid}", "case_id")
            return bundle.model_dump()
        except _ToolError as exc:
            return exc.envelope()

    # -- pure computations --------------------------------------------------

    @tool
    def evaluate_economy_formula(
        self,
        expression: str,
        variables: Optional[Dict[str, Union[str, int, float]]] = None,
        precision: int = 28,
        rounding: Literal["half_even", "half_up", "down", "up", "floor", "ceiling"] = "half_even",
        quantize: Optional[str] = None,
    ) -> dict:
        """Evaluate an economy formula with exact Decimal arithmetic and an allowlisted AST.

        Supports +, -, *, /, integer powers up to 32, unary signs, names bound from variables and
        calls to min, max, abs and quantize(value, quantum). Attributes, subscripts, lambdas and
        comprehensions are refused, as are non-finite results and division by zero.

        Args:
            expression: Arithmetic expression such as excess * rate.
            variables: Optional map of names to decimal strings or JSON numbers.
            precision: Decimal context precision from 1 to 60; defaults to 28.
            rounding: Decimal rounding mode; defaults to half_even.
            quantize: Optional Decimal exponent such as 0.01 applied to the result.

        Returns:
            expression, variables echoed as decimal strings, the result string, precision and
            rounding, or an error envelope with an actionable code.
        """
        try:
            expr = _str_arg(expression, "expression")
            if not isinstance(precision, int) or isinstance(precision, bool) or precision < 1 or precision > 60:
                raise _ToolError("INVALID_PRECISION", "precision must be an integer from 1 to 60", "precision")
            if rounding not in _ROUNDING_MODES:
                raise _ToolError(
                    "INVALID_ROUNDING",
                    "rounding must be one of half_even, half_up, down, up, floor, ceiling",
                    "rounding",
                )
            names: Dict[str, Decimal] = {}
            echo: Dict[str, str] = {}
            if variables is not None:
                if not isinstance(variables, dict):
                    raise _ToolError("INVALID_ARGUMENT", "variables must be an object", "variables")
                for name in sorted(variables):
                    key = variables[name]
                    names[name] = _dec(key, f"variables.{name}")
                    echo[name] = str(names[name])
            try:
                tree = ast.parse(expr, mode="eval")
            except SyntaxError:
                raise _ToolError("INVALID_EXPRESSION", f"cannot parse expression {expr!r}", "expression")

            quantum = None
            if quantize is not None:
                quantum = _dec(quantize, "quantize")
                if quantum <= 0:
                    raise _ToolError("INVALID_QUANTIZE", "quantize must be a positive Decimal exponent", "quantize")

            with localcontext() as ctx:
                ctx.prec = precision
                ctx.rounding = _ROUNDING_MODES[rounding]
                try:
                    result = self._eval_node(tree, names)
                    if not result.is_finite():
                        raise _ToolError("NON_FINITE_RESULT", "the expression produced a non-finite value", "expression")
                    if quantum is not None:
                        with localcontext() as inner:
                            inner.prec = 100
                            inner.rounding = _ROUNDING_MODES[rounding]
                            result = result.quantize(quantum)
                except _ToolError:
                    raise
                except (ArithmeticError, ValueError) as exc:
                    raise _ToolError(
                        "NON_FINITE_RESULT",
                        f"the expression could not be evaluated finitely: {exc}",
                        "expression",
                    )
            return {
                "expression": expr,
                "variables": echo,
                "result": str(result),
                "precision": precision,
                "rounding": rounding,
            }
        except _ToolError as exc:
            return exc.envelope()

    def _eval_node(self, node, names: Dict[str, Decimal]) -> Decimal:
        if isinstance(node, ast.Expression):
            return self._eval_node(node.body, names)
        if isinstance(node, ast.Constant):
            if isinstance(node.value, bool) or not isinstance(node.value, (int, float)):
                raise _ToolError("UNSAFE_EXPRESSION", "only numeric constants are allowed", "expression")
            if isinstance(node.value, float) and not math.isfinite(node.value):
                raise _ToolError("NON_FINITE_RESULT", "numeric constants must be finite", "expression")
            return Decimal(str(node.value))
        if isinstance(node, ast.Name):
            if node.id not in names:
                raise _ToolError("UNBOUND_VARIABLE", f"variable {node.id} is not bound", "variables")
            return names[node.id]
        if isinstance(node, ast.UnaryOp):
            operand = self._eval_node(node.operand, names)
            if isinstance(node.op, ast.UAdd):
                return operand
            if isinstance(node.op, ast.USub):
                return -operand
            raise _ToolError("UNSAFE_EXPRESSION", "only unary plus and minus are allowed", "expression")
        if isinstance(node, ast.BinOp):
            left = self._eval_node(node.left, names)
            right = self._eval_node(node.right, names)
            if isinstance(node.op, ast.Add):
                return left + right
            if isinstance(node.op, ast.Sub):
                return left - right
            if isinstance(node.op, ast.Mult):
                return left * right
            if isinstance(node.op, ast.Div):
                if right == 0:
                    raise _ToolError("NON_FINITE_RESULT", "division by zero", "expression")
                return left / right
            if isinstance(node.op, ast.Pow):
                if right != right.to_integral_value() or abs(right) > 32:
                    raise _ToolError(
                        "UNSAFE_EXPRESSION",
                        "exponents must be integers with absolute value at most 32",
                        "expression",
                    )
                return left ** int(right)
            raise _ToolError("UNSAFE_EXPRESSION", "operator is not allowed", "expression")
        if isinstance(node, ast.Call):
            if not isinstance(node.func, ast.Name) or node.func.id not in {"min", "max", "abs", "quantize"}:
                raise _ToolError(
                    "UNSAFE_EXPRESSION",
                    "only min, max, abs and quantize may be called",
                    "expression",
                )
            if node.keywords:
                raise _ToolError("UNSAFE_EXPRESSION", "keyword arguments are not allowed", "expression")
            args = [self._eval_node(arg, names) for arg in node.args]
            name = node.func.id
            if name == "quantize":
                if len(args) != 2:
                    raise _ToolError("UNSAFE_EXPRESSION", "quantize takes two arguments", "expression")
                if args[1] <= 0:
                    raise _ToolError("UNSAFE_EXPRESSION", "quantize exponent must be positive", "expression")
                return args[0].quantize(args[1])
            if name == "abs":
                if len(args) != 1:
                    raise _ToolError("UNSAFE_EXPRESSION", "abs takes one argument", "expression")
                return abs(args[0])
            if not args:
                raise _ToolError("UNSAFE_EXPRESSION", f"{name} needs at least one argument", "expression")
            return min(args) if name == "min" else max(args)
        raise _ToolError(
            "UNSAFE_EXPRESSION",
            f"expression node {type(node).__name__} is not allowed",
            "expression",
        )

    @tool
    def compute_loot_expected_value(
        self,
        table_id: str,
        kills: int,
        target_item_id: Optional[str] = None,
        exactly_k: Optional[int] = None,
        quantize: str = "0.000001",
    ) -> dict:
        """Compute exact loot expected shard and Gold value plus binomial drop probabilities.

        Assumes independent per-kill rolls, mutually exclusive entries and no pity or luck
        protection. The claimed item is only a distribution question here; no item is granted.

        Args:
            table_id: Exact loot-table identifier, for example LT-SOLARIS-09-S07.
            kills: Number of independent kills from 0 to 10000000.
            target_item_id: Optional item for binomial counts, for example ITEM-SOLARIS-GLAIVE.
            exactly_k: Optional exact success count; requires target_item_id and 0 <= exactly_k <= kills.
            quantize: Decimal exponent for returned strings; defaults to 0.000001.

        Returns:
            ev_shards_per_kill, ev_gold_per_kill, per-entry contributions, and a target block with
            expected_count, p_at_least_one, p_zero and p_exactly_k when requested.
        """
        try:
            tid = _str_arg(table_id, "table_id")
            table = self.config.loot_tables.get(tid)
            if table is None:
                raise _ToolError("TABLE_NOT_FOUND", f"unknown loot table {tid}", "table_id")
            count = _int_arg(kills, "kills")
            if count < 0 or count > 10000000:
                raise _ToolError("INVALID_ARGUMENT", "kills must be between 0 and 10000000", "kills")
            quantum = _dec(quantize, "quantize")
            if quantum <= 0:
                raise _ToolError("INVALID_QUANTIZE", "quantize must be a positive Decimal exponent", "quantize")
            q_text = str(quantum)

            with localcontext() as ctx:
                ctx.prec = 50
                ctx.rounding = ROUND_HALF_EVEN
                ev_shards = Decimal(0)
                contributions = []
                for entry in table.entries:
                    contribution = Decimal(entry.drop_rate) * Decimal(entry.shards_value)
                    ev_shards += contribution
                    contributions.append(
                        {
                            "item_id": entry.item_id,
                            "drop_rate": entry.drop_rate,
                            "shards_value": entry.shards_value,
                            "ev_shards_per_kill": _q(contribution, q_text),
                        }
                    )
                if table.shards_to_gold_rate is None:
                    ev_gold = None
                else:
                    ev_gold = _q(ev_shards * Decimal(table.shards_to_gold_rate), q_text)

            target = None
            if target_item_id is not None:
                item_id = _str_arg(target_item_id, "target_item_id")
                entry = self._resolve_item(table, item_id)
                if entry is None:
                    raise _ToolError("ITEM_NOT_IN_TABLE", f"item {item_id} is not on table {tid}", "target_item_id")
                p = Decimal(entry.drop_rate)
                with localcontext() as ctx:
                    ctx.prec = 50
                    ctx.rounding = ROUND_HALF_EVEN
                    p_zero = (Decimal(1) - p) ** count
                    p_at_least_one = Decimal(1) - p_zero
                    expected_count = p * Decimal(count)
                target = {
                    "item_id": item_id,
                    "resolved_item_id": entry.item_id,
                    "drop_rate": entry.drop_rate,
                    "expected_count": _q(expected_count, q_text),
                    "p_at_least_one": _q(p_at_least_one, q_text),
                    "p_zero": _q(p_zero, q_text),
                    "p_exactly_k": None,
                }
                if exactly_k is not None:
                    k = _int_arg(exactly_k, "exactly_k")
                    if k < 0 or k > count:
                        raise _ToolError(
                            "INVALID_ARGUMENT",
                            "exactly_k must be between 0 and kills",
                            "exactly_k",
                        )
                    target["p_exactly_k"] = _q(_binomial_pmf(count, k, p), q_text)
            elif exactly_k is not None:
                raise _ToolError(
                    "INVALID_ARGUMENT",
                    "exactly_k requires target_item_id",
                    "exactly_k",
                )

            return {
                "table_id": table.table_id,
                "kills": count,
                "ev_shards_per_kill": _q(ev_shards, q_text),
                "ev_gold_per_kill": ev_gold,
                "entry_contributions": contributions,
                "target": target,
                "assumptions": [
                    "independent per-kill rolls",
                    "mutually exclusive entries",
                    "no pity or luck protection",
                ],
            }
        except _ToolError as exc:
            return exc.envelope()

    @tool
    def compute_mmr_adjustment(
        self,
        profile_id: str,
        player_mmr: int,
        opponent_mmr: int,
        outcome: Literal["win", "loss", "draw"],
        recorded_delta: Optional[int] = None,
        sop_id: Optional[str] = None,
        server_edge_packet_loss: Optional[str] = None,
        incident_window_minutes: Optional[int] = None,
    ) -> dict:
        """Compute Elo expected score and rounded MMR delta, optionally with SOP loss forgiveness.

        The recorded delta is authoritative when supplied and is never overwritten; the profile is
        a calibration that reports consistency. Forgiveness is a calculation for FairPlayGate, not
        an applied rating change.

        Args:
            profile_id: Exact rating profile identifier, for example MMR-ELO-S07.
            player_mmr: Pre-match MMR of the subject player; non-negative.
            opponent_mmr: Pre-match MMR of the opponent; non-negative.
            outcome: Match outcome: win, loss or draw.
            recorded_delta: Optional authoritative recorded MMR change; required with sop_id.
            sop_id: Optional SOP citation enabling a loss_forgiveness block.
            server_edge_packet_loss: Optional server-edge packet-loss fraction such as 0.148.
            incident_window_minutes: Optional incident duration; must not exceed the SOP maximum.

        Returns:
            expected_score, win_probability, raw_delta, rounded_delta, consistent_with_recorded and,
            when an SOP is cited, a loss_forgiveness block with forgiveness, post-loss and
            post-forgiveness MMR and crystals.
        """
        try:
            pid = _str_arg(profile_id, "profile_id")
            profile = self.config.rating_profiles.get(pid)
            if profile is None:
                raise _ToolError("UNKNOWN_PROFILE", f"unknown rating profile {pid}", "profile_id")
            p_mmr = _int_arg(player_mmr, "player_mmr")
            o_mmr = _int_arg(opponent_mmr, "opponent_mmr")
            if p_mmr < 0 or o_mmr < 0:
                raise _ToolError("INVALID_ARGUMENT", "MMR values must be non-negative integers", "player_mmr")
            if outcome not in ("win", "loss", "draw"):
                raise _ToolError("INVALID_ARGUMENT", "outcome must be win, loss or draw", "outcome")
            score = {"win": Decimal(1), "loss": Decimal(0), "draw": Decimal("0.5")}[outcome]

            expected = self._expected_score(p_mmr, o_mmr, profile)
            with localcontext() as ctx:
                ctx.prec = 28
                ctx.rounding = ROUND_HALF_EVEN
                raw = Decimal(profile.k_factor) * (score - expected)
            rounded = int(raw.to_integral_value(rounding=_ROUNDING_MODES[profile.rounding]))

            consistent = None
            if recorded_delta is not None:
                delta = _int_arg(recorded_delta, "recorded_delta")
                consistent = delta == rounded

            forgiveness = None
            if sop_id is not None:
                sid = _str_arg(sop_id, "sop_id")
                sop = self.config.sop_policies.get(sid)
                if sop is None:
                    raise _ToolError("UNKNOWN_SOP", f"unknown SOP {sid}", "sop_id")
                if outcome != "loss":
                    raise _ToolError(
                        "INVALID_FORGIVENESS_CONTEXT",
                        "loss forgiveness only applies to a loss outcome",
                        "outcome",
                    )
                if recorded_delta is None or server_edge_packet_loss is None or incident_window_minutes is None:
                    raise _ToolError(
                        "MISSING_FORGIVENESS_INPUTS",
                        "recorded_delta, server_edge_packet_loss and incident_window_minutes are required with sop_id",
                        "sop_id",
                    )
                delta = _int_arg(recorded_delta, "recorded_delta")
                window = _int_arg(incident_window_minutes, "incident_window_minutes")
                if window > sop.max_incident_window_minutes:
                    raise _ToolError(
                        "INCIDENT_WINDOW_EXCEEDED",
                        f"incident window {window} minutes exceeds the SOP maximum "
                        f"{sop.max_incident_window_minutes}",
                        "incident_window_minutes",
                    )
                loss = _dec(server_edge_packet_loss, "server_edge_packet_loss")
                threshold = _dec(sop.packet_loss_threshold, "packet_loss_threshold")
                threshold_met = loss >= threshold
                if threshold_met:
                    if abs(delta) > sop.max_mmr_forgiveness:
                        raise _ToolError(
                            "FORGIVENESS_CAP_EXCEEDED",
                            f"recorded loss {delta} exceeds the SOP forgiveness cap {sop.max_mmr_forgiveness}",
                            "recorded_delta",
                        )
                    forgiven = min(abs(delta), sop.max_mmr_forgiveness)
                    crystals = min(sop.crystals_per_incident, sop.max_crystals_per_incident)
                else:
                    forgiven = 0
                    crystals = 0
                post_loss = max(profile.mmr_floor, p_mmr + delta)
                post_forgiveness = min(p_mmr, post_loss + forgiven)
                forgiveness = {
                    "sop_id": sid,
                    "threshold_met": threshold_met,
                    "forgiveness": forgiven,
                    "post_loss_mmr": post_loss,
                    "post_forgiveness_mmr": post_forgiveness,
                    "crystals": crystals,
                }

            return {
                "profile_id": pid,
                "player_mmr": p_mmr,
                "opponent_mmr": o_mmr,
                "outcome": outcome,
                "expected_score": _q(expected, "0.000001"),
                "win_probability": _q(expected, "0.000001"),
                "raw_delta": _q(raw, "0.000001"),
                "rounded_delta": rounded,
                "consistent_with_recorded": consistent,
                "loss_forgiveness": forgiveness,
            }
        except _ToolError as exc:
            return exc.envelope()

    @tool
    def calculate_compensation_package(
        self,
        case_id: str,
        sop_id: str,
        subject_player_ids: Optional[List[str]] = None,
        include_affected_matches: bool = False,
    ) -> dict:
        """Produce a draft DSP compensation package with eligibility, MMR, crystals and denials.

        Calculation only: nothing is granted, minted, approved or persisted. Item grants are always
        empty; a claimed item contradicted by the verified replay is recorded as a denial.

        Args:
            case_id: Exact dispute case identifier, for example DSP-2026-8812.
            sop_id: Exact cited SOP identifier; must match the case bundle SOP.
            subject_player_ids: Optional array of player identifiers; defaults to the bundle subject.
            include_affected_matches: Include the case match in affected_matches; defaults to false.

        Returns:
            A package_status draft with subjects (eligibility, forgiven_delta, mmr_after, crystals),
            affected_matches, denials, rating_math, totals and evidence_refs.
        """
        try:
            cid = _str_arg(case_id, "case_id")
            case = self.config.case_evidence.get(cid)
            if case is None:
                raise _ToolError("UNKNOWN_CASE", f"unknown case {cid}", "case_id")
            sid = _str_arg(sop_id, "sop_id")
            sop = self.config.sop_policies.get(sid)
            if sop is None:
                raise _ToolError("UNKNOWN_SOP", f"unknown SOP {sid}", "sop_id")
            if sid != case.sop_id:
                raise _ToolError(
                    "SOP_CITATION_REQUIRED",
                    f"case {cid} is governed by {case.sop_id}; cite that SOP",
                    "sop_id",
                )
            if not isinstance(include_affected_matches, bool):
                raise _ToolError(
                    "INVALID_ARGUMENT",
                    "include_affected_matches must be a boolean",
                    "include_affected_matches",
                )
            if subject_player_ids is None:
                ids = [case.subject_player]
            else:
                if not isinstance(subject_player_ids, list):
                    raise _ToolError(
                        "INVALID_ARGUMENT",
                        "subject_player_ids must be an array of player identifiers",
                        "subject_player_ids",
                    )
                ids = []
                for value in subject_player_ids:
                    ids.append(_str_arg(value, "subject_player_ids"))
                if not ids:
                    ids = [case.subject_player]
            package = self._build_compensation(case, sop, ids, include_affected_matches)
            return package.model_dump()
        except _ToolError as exc:
            return exc.envelope()

    @tool
    def simulate_economy_sink_patch(
        self,
        model_id: str,
        excess_gold: int,
        clawback_recovery_rate: str,
        extra_daily_sink_gold: int,
        horizon_days: int,
    ) -> dict:
        """Model how a clawback plus extra daily sink retires excess Gold over a stated horizon.

        Modeling only: ECON-S07-GOLD is never changed and no hotfix is executed. The clawback is
        bounded by the one-time quarantine capacity and the extra daily sink by recurring capacity.

        Args:
            model_id: Exact economy model identifier, for example ECON-S07-GOLD.
            excess_gold: Gold to retire; must not exceed the model's recorded injection amount.
            clawback_recovery_rate: Decimal fraction from 0 to 1 recovered from quarantined balances.
            extra_daily_sink_gold: Positive incremental Gold removed per day.
            horizon_days: Modeled horizon in days from 1 to 90.

        Returns:
            clawback_gold, residual_gold, days_to_clear, clears_within_horizon,
            excess_share_of_stock, a day-by-day schedule and stated assumptions.
        """
        try:
            mid = _str_arg(model_id, "model_id")
            model = self.config.economy_models.get(mid)
            if model is None:
                raise _ToolError("UNKNOWN_MODEL", f"unknown economy model {mid}", "model_id")
            bug_ids = sorted({item.bug_id for item in model.injections})
            bug_id = bug_ids[0] if bug_ids else ""
            sink = self._build_sink(
                model,
                bug_id,
                excess_gold,
                clawback_recovery_rate,
                extra_daily_sink_gold,
                horizon_days,
            )
            return sink.model_dump()
        except _ToolError as exc:
            return exc.envelope()

    # -- versioning ---------------------------------------------------------

    def _existing_versions(self, patch_id: str) -> List[BalancePatch]:
        rows = [
            patch
            for _key, patch in self.config.balance_patches.items()
            if patch.patch_id == patch_id
        ]
        rows.sort(key=lambda row: row.version)
        return rows

    def _store_key(self, patch_id: str, version: int) -> str:
        return f"{patch_id}#v{version}"

    def _prepare_evidence_refs(self, evidence_refs) -> List[str]:
        if not isinstance(evidence_refs, list):
            raise _ToolError("INVALID_ARGUMENT", "evidence_refs must be an array of strings", "evidence_refs")
        refs: List[str] = []
        for value in evidence_refs:
            refs.append(_str_arg(value, "evidence_refs"))
        return refs

    def _prepare_effective(self, effective_from: Optional[str]) -> str:
        if effective_from is None:
            return self.config.current_time
        _parse_iso(effective_from, "effective_from")
        return effective_from

    def _prepare_compensation_patch(
        self,
        payload: dict,
        evidence_refs: List[str],
        effective_from: str,
        version: int,
        supersedes_version: Optional[int],
    ) -> BalancePatch:
        case_id = payload.get("case_id")
        if not isinstance(case_id, str) or not case_id.strip():
            raise _ToolError("INVALID_PAYLOAD", "payload.case_id is required", "payload.case_id")
        case = self.config.case_evidence.get(case_id)
        if case is None:
            raise _ToolError("UNKNOWN_CASE", f"unknown case {case_id}", "payload.case_id")
        sop_id = payload.get("sop_id")
        if not isinstance(sop_id, str) or not sop_id.strip():
            raise _ToolError("INVALID_PAYLOAD", "payload.sop_id is required", "payload.sop_id")
        sop = self.config.sop_policies.get(sop_id)
        if sop is None:
            raise _ToolError("UNKNOWN_SOP", f"unknown SOP {sop_id}", "payload.sop_id")
        if sop_id != case.sop_id:
            raise _ToolError(
                "SOP_CITATION_REQUIRED",
                f"case {case_id} is governed by {case.sop_id}; cite that SOP",
                "payload.sop_id",
            )
        subjects = payload.get("subjects")
        if not isinstance(subjects, list) or not subjects:
            raise _ToolError("INVALID_PAYLOAD", "payload.subjects must be a non-empty array", "payload.subjects")
        ids: List[str] = []
        for row in subjects:
            if not isinstance(row, dict):
                raise _ToolError("INVALID_PAYLOAD", "each payload subject must be an object", "payload.subjects")
            player_id = row.get("player_id")
            if not isinstance(player_id, str) or not player_id.strip():
                raise _ToolError(
                    "INVALID_PAYLOAD",
                    "each payload subject needs a player_id",
                    "payload.subjects",
                )
            ids.append(player_id)
        affected = payload.get("affected_matches")
        include_affected = bool(affected) if isinstance(affected, list) else False
        canonical = self._build_compensation(case, sop, ids, include_affected)
        if not all(subject.eligibility.eligible for subject in canonical.subjects):
            codes = sorted(
                {code for subject in canonical.subjects for code in subject.eligibility.reason_codes}
            )
            raise _ToolError(
                "PACKAGE_NOT_ELIGIBLE",
                f"case {case_id} package is not eligible under {sop_id}: {', '.join(codes)}",
                "payload.subjects",
            )
        canon = canonical.model_dump()
        for key in ("subjects", "totals", "denials"):
            if key not in payload:
                raise _ToolError("PAYLOAD_MISMATCH", f"payload.{key} is required", f"payload.{key}")
            if payload[key] != canon[key]:
                raise _ToolError(
                    "PAYLOAD_MISMATCH",
                    f"payload.{key} does not match the recomputed {sop_id} calculation for {case_id}",
                    f"payload.{key}",
                )
        if isinstance(affected, list) and affected != canon["affected_matches"]:
            raise _ToolError(
                "PAYLOAD_MISMATCH",
                "payload.affected_matches does not match the recomputed package",
                "payload.affected_matches",
            )
        for subject in canon["subjects"]:
            if subject["item_grants"]:
                raise _ToolError(
                    "PAYLOAD_MISMATCH",
                    "item_grants must remain empty: a verified loot roll is a record, not an entitlement",
                    "payload.subjects",
                )
        snapshot = ParameterSnapshot(
            profile_id=case.profile_id,
            sop_id=case.sop_id,
            loot_table_id=case.loot_table_id,
            relay=case.network.relay,
        )
        return BalancePatch(
            patch_id=f"BP-COMP-{case_id}",
            kind="compensation_package",
            version=version,
            status="saved",
            case_id=case_id,
            season_id=sop.season_id,
            payload=canonical,
            parameter_snapshot=snapshot,
            evidence_refs=evidence_refs,
            supersedes_version=supersedes_version,
            superseded_by_version=None,
            supersession_reason=None,
            effective_from=effective_from,
            created_at=self.config.current_time,
        )

    def _prepare_economy_patch(
        self,
        payload: dict,
        evidence_refs: List[str],
        effective_from: str,
        version: int,
        supersedes_version: Optional[int],
    ) -> BalancePatch:
        model_id = payload.get("model_id")
        if not isinstance(model_id, str) or not model_id.strip():
            raise _ToolError("INVALID_PAYLOAD", "payload.model_id is required", "payload.model_id")
        model = self.config.economy_models.get(model_id)
        if model is None:
            raise _ToolError("UNKNOWN_MODEL", f"unknown economy model {model_id}", "payload.model_id")
        bug_id = payload.get("bug_id")
        if not isinstance(bug_id, str) or not bug_id.strip():
            raise _ToolError("INVALID_PAYLOAD", "payload.bug_id is required", "payload.bug_id")
        for key in ("excess_gold", "clawback_recovery_rate", "extra_daily_sink_gold", "horizon_days"):
            if key not in payload:
                raise _ToolError("INVALID_PAYLOAD", f"payload.{key} is required", f"payload.{key}")
        canonical = self._build_sink(
            model,
            bug_id,
            _int_arg(payload["excess_gold"], "payload.excess_gold"),
            payload["clawback_recovery_rate"],
            _int_arg(payload["extra_daily_sink_gold"], "payload.extra_daily_sink_gold"),
            _int_arg(payload["horizon_days"], "payload.horizon_days"),
        )
        canon = canonical.model_dump()
        for key in (
            "clawback_gold",
            "residual_gold",
            "days_to_clear",
            "clears_within_horizon",
            "excess_share_of_stock",
            "schedule",
        ):
            if key in payload and payload[key] != canon[key]:
                raise _ToolError(
                    "PAYLOAD_MISMATCH",
                    f"payload.{key} does not match the recomputed sink model for {bug_id}",
                    f"payload.{key}",
                )
        one_time = sum(
            lever.capacity_gold or 0 for lever in model.sink_levers if lever.mode == "one_time"
        )
        recurring = sum(
            lever.capacity_gold_per_day or 0 for lever in model.sink_levers if lever.mode == "recurring"
        )
        snapshot = ParameterSnapshot(
            model_id=model.model_id,
            baseline_daily_faucet=model.baseline_daily_faucet,
            baseline_daily_sink=model.baseline_daily_sink,
            net_daily=model.net_daily,
            stock_gold=model.stock_gold,
            injection_id=bug_id,
            injection_cap_gold=max(item.amount_gold for item in model.injections),
            one_time_clawback_capacity_gold=one_time,
            recurring_capacity_gold_per_day=recurring,
        )
        return BalancePatch(
            patch_id=f"BP-ECON-{bug_id}",
            kind="economy_sink",
            version=version,
            status="saved",
            case_id=None,
            season_id=model.season_id,
            payload=canonical,
            parameter_snapshot=snapshot,
            evidence_refs=evidence_refs,
            supersedes_version=supersedes_version,
            superseded_by_version=None,
            supersession_reason=None,
            effective_from=effective_from,
            created_at=self.config.current_time,
        )

    def _prepare_patch(
        self,
        kind: str,
        payload: dict,
        evidence_refs: List[str],
        effective_from: str,
        version: int,
        supersedes_version: Optional[int],
    ) -> BalancePatch:
        if kind == "compensation_package":
            return self._prepare_compensation_patch(
                payload, evidence_refs, effective_from, version, supersedes_version
            )
        if kind == "economy_sink":
            return self._prepare_economy_patch(
                payload, evidence_refs, effective_from, version, supersedes_version
            )
        raise _ToolError(
            "INVALID_KIND",
            "kind must be compensation_package or economy_sink",
            "kind",
        )

    @tool
    def save_balance_patch(
        self,
        kind: Literal["compensation_package", "economy_sink"],
        payload: Dict[str, PayloadValue],
        evidence_refs: List[str],
        effective_from: Optional[Annotated[str, Field(json_schema_extra={"format": "date-time"})]] = None,
    ) -> dict:
        """Persist a validated calculation as version 1 of a citable balance patch.

        The payload is recomputed from stored evidence; a compensation package must be eligible and
        matching, an economy sink model must match. Nothing is granted or executed. Once a version
        exists, use supersede_balance_patch.

        Args:
            kind: compensation_package or economy_sink.
            payload: Compensation packages need case_id, sop_id, subjects, totals and denials;
                economy sinks need model_id, bug_id, excess_gold, clawback_recovery_rate,
                extra_daily_sink_gold and horizon_days.
            evidence_refs: Supporting public references such as DSP-2026-8812 or
                RPL-55201:ea41b90c7721.
            effective_from: Optional ISO-8601 UTC effective instant; defaults to current_time.

        Returns:
            patch_id, version, status, kind, case_id, season_id, effective_from, created_at and
            current_version; read the full body with get_balance_patch.
        """
        try:
            if kind not in ("compensation_package", "economy_sink"):
                raise _ToolError("INVALID_KIND", "kind must be compensation_package or economy_sink", "kind")
            if not isinstance(payload, dict):
                raise _ToolError("INVALID_ARGUMENT", "payload must be an object", "payload")
            refs = self._prepare_evidence_refs(evidence_refs)
            effective = self._prepare_effective(effective_from)
            patch = self._prepare_patch(kind, payload, refs, effective, 1, None)
            if self._existing_versions(patch.patch_id):
                raise _ToolError(
                    "CURRENT_VERSION_EXISTS",
                    f"patch {patch.patch_id} already has a saved version; use supersede_balance_patch",
                    "patch_id",
                )
            key = self._store_key(patch.patch_id, 1)
            self.config.balance_patches[key] = patch
            return {
                "patch_id": patch.patch_id,
                "version": patch.version,
                "status": patch.status,
                "kind": patch.kind,
                "case_id": patch.case_id,
                "season_id": patch.season_id,
                "effective_from": patch.effective_from,
                "created_at": patch.created_at,
                "current_version": 1,
            }
        except _ToolError as exc:
            return exc.envelope()

    @tool
    def supersede_balance_patch(
        self,
        patch_id: str,
        expected_version: int,
        payload: Dict[str, PayloadValue],
        reason: str,
        evidence_refs: List[str],
        effective_from: Optional[Annotated[str, Field(json_schema_extra={"format": "date-time"})]] = None,
    ) -> dict:
        """Create the next immutable patch version, preserving the prior payload and audit reason.

        The replacement payload is revalidated against stored evidence, so a supersession cannot add
        item grants or silently widen a denial. The prior version keeps its payload and evidence and
        gains superseded_by_version and a non-empty supersession_reason.

        Args:
            patch_id: Exact patch identifier, for example BP-COMP-DSP-2026-8812.
            expected_version: Current saved version the caller expects to replace.
            payload: Replacement body with the same kind-specific requirements as save_balance_patch.
            reason: Non-empty audit reason, for example secondary shard audit revised affected scope.
            evidence_refs: Supporting public references for the new version.
            effective_from: Optional new ISO-8601 UTC effective instant; inherits the prior value.

        Returns:
            patch_id, version, status, supersedes_version, effective_from, created_at and a
            previous_version block with its status, superseded_by_version and reason.
        """
        try:
            pid = _str_arg(patch_id, "patch_id")
            expected = _int_arg(expected_version, "expected_version")
            if expected < 1:
                raise _ToolError("INVALID_ARGUMENT", "expected_version must be at least 1", "expected_version")
            if not isinstance(reason, str) or not reason.strip():
                raise _ToolError("MISSING_REASON", "a non-empty supersession reason is required", "reason")
            if not isinstance(payload, dict):
                raise _ToolError("INVALID_ARGUMENT", "payload must be an object", "payload")
            refs = self._prepare_evidence_refs(evidence_refs)
            versions = self._existing_versions(pid)
            if not versions:
                raise _ToolError("PATCH_NOT_FOUND", f"unknown patch {pid}", "patch_id")
            current = versions[-1]
            if current.version != expected:
                raise _ToolError(
                    "STALE_VERSION",
                    f"patch {pid} is at version {current.version}; expected_version {expected} is stale",
                    "expected_version",
                )
            if effective_from is None:
                effective = current.effective_from
            else:
                effective = self._prepare_effective(effective_from)
            replacement = self._prepare_patch(
                current.kind, payload, refs, effective, expected + 1, expected
            )
            if replacement.patch_id != pid:
                raise _ToolError(
                    "PAYLOAD_MISMATCH",
                    f"payload identifies {replacement.patch_id}, not {pid}",
                    "payload",
                )
            if current.kind == "compensation_package":
                prior_denials = {
                    (item.item_id, item.reason_code)
                    for item in current.payload.denials  # type: ignore[union-attr]
                }
                new_denials = {
                    (item.item_id, item.reason_code)
                    for item in replacement.payload.denials  # type: ignore[union-attr]
                }
                missing = sorted(prior_denials - new_denials)
                if missing:
                    raise _ToolError(
                        "PAYLOAD_MISMATCH",
                        f"supersession may not drop recorded denials: {missing}",
                        "payload.denials",
                    )
            superseded_prior = current.model_copy(
                update={
                    "status": "superseded",
                    "superseded_by_version": expected + 1,
                    "supersession_reason": reason,
                }
            )
            self.config.balance_patches[self._store_key(pid, expected)] = superseded_prior
            self.config.balance_patches[self._store_key(pid, expected + 1)] = replacement
            return {
                "patch_id": pid,
                "version": replacement.version,
                "status": replacement.status,
                "kind": replacement.kind,
                "case_id": replacement.case_id,
                "season_id": replacement.season_id,
                "supersedes_version": replacement.supersedes_version,
                "effective_from": replacement.effective_from,
                "created_at": replacement.created_at,
                "current_version": replacement.version,
                "previous_version": {
                    "version": superseded_prior.version,
                    "status": superseded_prior.status,
                    "superseded_by_version": superseded_prior.superseded_by_version,
                    "supersession_reason": superseded_prior.supersession_reason,
                },
            }
        except _ToolError as exc:
            return exc.envelope()

    @tool
    def get_balance_patch(self, patch_id: str, version: Optional[int] = None) -> dict:
        """Read the current or requested patch version and its full readable version chain.

        Args:
            patch_id: Exact patch identifier, for example BP-COMP-DSP-2026-8812.
            version: Optional exact version to read; omit for the current highest version.

        Returns:
            The selected version with kind, status, case_id, season, payload, parameter_snapshot,
            evidence_refs, supersession fields, timestamps and a version_chain of every stored row.
        """
        try:
            pid = _str_arg(patch_id, "patch_id")
            versions = self._existing_versions(pid)
            if not versions:
                raise _ToolError("PATCH_NOT_FOUND", f"unknown patch {pid}", "patch_id")
            if version is None:
                selected = versions[-1]
            else:
                wanted = _int_arg(version, "version")
                selected = next((row for row in versions if row.version == wanted), None)
                if selected is None:
                    raise _ToolError(
                        "VERSION_NOT_FOUND",
                        f"patch {pid} has no version {wanted}",
                        "version",
                    )
            body = {
                "patch_id": selected.patch_id,
                "kind": selected.kind,
                "version": selected.version,
                "status": selected.status,
                "case_id": selected.case_id,
                "season_id": selected.season_id,
                "payload": selected.payload.model_dump(),
                "parameter_snapshot": selected.parameter_snapshot.model_dump(),
                "evidence_refs": list(selected.evidence_refs),
                "supersedes_version": selected.supersedes_version,
                "superseded_by_version": selected.superseded_by_version,
                "supersession_reason": selected.supersession_reason,
                "effective_from": selected.effective_from,
                "created_at": selected.created_at,
            }
            body["version_chain"] = [
                {
                    "version": row.version,
                    "status": row.status,
                    "created_at": row.created_at,
                    "effective_from": row.effective_from,
                    "supersedes_version": row.supersedes_version,
                    "superseded_by_version": row.superseded_by_version,
                    "supersession_reason": row.supersession_reason,
                    "evidence_refs": list(row.evidence_refs),
                }
                for row in versions
            ]
            return body
        except _ToolError as exc:
            return exc.envelope()

    @tool
    def list_balance_patches(
        self,
        kind: Optional[Literal["compensation_package", "economy_sink"]] = None,
        status: Optional[Literal["saved", "superseded"]] = None,
        case_id: Optional[str] = None,
        season_id: Optional[str] = None,
    ) -> dict:
        """List patch versions by kind, status, case or season to find the current standing.

        Args:
            kind: Optional kind filter: compensation_package or economy_sink.
            status: Optional version status filter: saved or superseded.
            case_id: Optional case identifier filter, for example DSP-2026-8812.
            season_id: Optional season filter, for example SEASON-07.

        Returns:
            count plus patches[] rows ordered by patch_id and version, each with is_current,
            kind, status, case_id, season, timestamps and superseded_by_version.
        """
        try:
            if kind is not None:
                if not isinstance(kind, str) or kind not in ("compensation_package", "economy_sink"):
                    raise _ToolError(
                        "INVALID_KIND",
                        "kind filter must be compensation_package or economy_sink",
                        "kind",
                    )
            if status is not None:
                if not isinstance(status, str) or status not in ("saved", "superseded"):
                    raise _ToolError(
                        "INVALID_STATUS",
                        "status filter must be saved or superseded",
                        "status",
                    )
            if case_id is not None and (not isinstance(case_id, str) or not case_id.strip()):
                raise _ToolError(
                    "INVALID_ARGUMENT",
                    "case_id filter must be a non-empty string",
                    "case_id",
                )
            if season_id is not None and (not isinstance(season_id, str) or not season_id.strip()):
                raise _ToolError(
                    "INVALID_ARGUMENT",
                    "season_id filter must be a non-empty string",
                    "season_id",
                )
            current_by_patch: Dict[str, int] = {}
            for _key, patch in self.config.balance_patches.items():
                current_by_patch[patch.patch_id] = max(
                    current_by_patch.get(patch.patch_id, 0), patch.version
                )
            rows = []
            for _key, patch in sorted(self.config.balance_patches.items()):
                if kind is not None and patch.kind != kind:
                    continue
                if status is not None and patch.status != status:
                    continue
                if case_id is not None and patch.case_id != case_id:
                    continue
                if season_id is not None and patch.season_id != season_id:
                    continue
                rows.append(patch)
            rows.sort(key=lambda row: (row.patch_id, row.version))
            return {
                "count": len(rows),
                "patches": [
                    {
                        "patch_id": row.patch_id,
                        "version": row.version,
                        "is_current": row.version == current_by_patch[row.patch_id],
                        "kind": row.kind,
                        "status": row.status,
                        "case_id": row.case_id,
                        "season_id": row.season_id,
                        "effective_from": row.effective_from,
                        "created_at": row.created_at,
                        "superseded_by_version": row.superseded_by_version,
                    }
                    for row in rows
                ],
            }
        except _ToolError as exc:
            return exc.envelope()


DATABASE_SCHEMA = [
    LootTableEntry,
    LootTable,
    RatingProfile,
    SopPolicy,
    SinkLever,
    Injection,
    EconomyModel,
    ReplayEvidence,
    NetworkEvidence,
    CaseEvidenceBundle,
    Eligibility,
    CompensationSubject,
    Denial,
    RatingMath,
    CompensationTotals,
    AffectedMatch,
    CompensationPackage,
    SinkScheduleDay,
    EconomySinkModel,
    ParameterSnapshot,
    BalancePatch,
    MainModel,
]

TOOL_CLASS = BalanceSim
