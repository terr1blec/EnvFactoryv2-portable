"""MatchSQLBench - read-only game telemetry SQL/aggregation bench for Aetherfall live-ops."""

from __future__ import annotations

import base64
import binascii
import csv
import hashlib
import io
import json
import random
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Annotated, Dict, List, Literal, Optional, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool


# --------------------------------------------------------------------------------------
# Constants / reference data
# --------------------------------------------------------------------------------------

SNAPSHOT_ID = "TEL-SNAP-20260815T170000Z"
OPENING_TIME = "2026-08-15T17:00:00Z"

TABLE_NAMES = [
    "combat_replays",
    "economy_ledger",
    "loot_rolls",
    "matches",
    "player_sessions",
]

RARITIES = ["common", "uncommon", "rare", "epic", "mythic"]
QUEUE_TYPES = ["ranked_solo", "ranked_party", "tournament", "unranked"]
MATCH_STATUSES = ["completed", "abandoned", "voided"]
CURRENCIES = ["Gold", "AetherCrystals", "Shards"]
DIRECTIONS = ["faucet", "sink"]
SOURCE_TYPES = [
    "dungeon_clear",
    "dungeon_currency_exploit",
    "quest_reward",
    "vendor_purchase",
    "repair_fee",
    "auction_sale",
    "auction_fee",
    "compensation_grant",
]
DISCONNECT_REASONS = [
    "normal_exit",
    "server_edge_timeout",
    "client_isp_timeout",
    "anticheat_kick",
    "server_shutdown",
]
HEARTBEAT_STATUSES = ["valid", "flagged"]

# Authoritative loot table LOOT-BOSS-SOLARIS-09 (band -> item).
LOOT_TABLE = [
    # (rarity, item_id, item_name, drop_rate, cum_low, cum_high, shard_value)
    ("mythic", "ITEM-SOLAR-GLAIVE", "Solar Glaive", "0.0080", "0.0000", "0.0080", 125),
    ("epic", "ITEM-AETHER-CREST", "Aether Crest", "0.0520", "0.0080", "0.0600", 60),
    ("rare", "ITEM-EMBERWARD-TALISMAN", "Emberward Talisman", "0.1900", "0.0600", "0.2500", 25),
    ("uncommon", "ITEM-FROSTBOUND-RING", "Frostbound Ring", "0.3500", "0.2500", "0.6000", 8),
    ("common", "ITEM-SOLARIS-SHARD", "Solaris Shard", "0.4000", "0.6000", "1.0000", 2),
]

LOOT_TABLE_ID = "LOOT-BOSS-SOLARIS-09"
LOOT_SEED_SCHEME = "aetherfall-per-roll-seed-v1"

# Declared column metadata for each telemetry table (ordinal order).
COLUMN_SPECS: Dict[str, List[dict]] = {
    "matches": [
        {"name": "match_id", "type": "TEXT", "nullable": False, "primary_key": True, "enum_values": None},
        {"name": "season_id", "type": "TEXT", "nullable": False, "primary_key": False, "enum_values": None},
        {"name": "bracket_id", "type": "TEXT", "nullable": True, "primary_key": False, "enum_values": None},
        {"name": "queue_type", "type": "TEXT", "nullable": False, "primary_key": False, "enum_values": QUEUE_TYPES},
        {"name": "server_cluster", "type": "TEXT", "nullable": False, "primary_key": False, "enum_values": None},
        {"name": "started_at_utc", "type": "TIMESTAMP", "nullable": False, "primary_key": False, "enum_values": None},
        {"name": "ended_at_utc", "type": "TIMESTAMP", "nullable": False, "primary_key": False, "enum_values": None},
        {"name": "duration_seconds", "type": "INTEGER", "nullable": False, "primary_key": False, "enum_values": None},
        {"name": "server_tick_rate_hz", "type": "INTEGER", "nullable": False, "primary_key": False, "enum_values": None},
        {"name": "total_ticks", "type": "INTEGER", "nullable": False, "primary_key": False, "enum_values": None},
        {"name": "winner_player_id", "type": "TEXT", "nullable": False, "primary_key": False, "enum_values": None},
        {"name": "winner_mmr_before", "type": "INTEGER", "nullable": False, "primary_key": False, "enum_values": None},
        {"name": "winner_mmr_delta", "type": "INTEGER", "nullable": False, "primary_key": False, "enum_values": None},
        {"name": "loser_player_id", "type": "TEXT", "nullable": False, "primary_key": False, "enum_values": None},
        {"name": "loser_mmr_before", "type": "INTEGER", "nullable": False, "primary_key": False, "enum_values": None},
        {"name": "loser_mmr_after", "type": "INTEGER", "nullable": False, "primary_key": False, "enum_values": None},
        {"name": "loser_mmr_delta", "type": "INTEGER", "nullable": False, "primary_key": False, "enum_values": None},
        {"name": "disconnect_flag", "type": "BOOLEAN", "nullable": False, "primary_key": False, "enum_values": None},
        {"name": "disconnected_player_id", "type": "TEXT", "nullable": True, "primary_key": False, "enum_values": None},
        {"name": "replay_id", "type": "TEXT", "nullable": False, "primary_key": False, "enum_values": None},
        {"name": "status", "type": "TEXT", "nullable": False, "primary_key": False, "enum_values": MATCH_STATUSES},
    ],
    "combat_replays": [
        {"name": "replay_id", "type": "TEXT", "nullable": False, "primary_key": True, "enum_values": None},
        {"name": "match_id", "type": "TEXT", "nullable": False, "primary_key": False, "enum_values": None},
        {"name": "server_cluster", "type": "TEXT", "nullable": False, "primary_key": False, "enum_values": None},
        {"name": "build_version", "type": "TEXT", "nullable": False, "primary_key": False, "enum_values": None},
        {"name": "tick_rate_hz", "type": "INTEGER", "nullable": False, "primary_key": False, "enum_values": None},
        {"name": "first_tick_index", "type": "INTEGER", "nullable": False, "primary_key": False, "enum_values": None},
        {"name": "last_tick_index", "type": "INTEGER", "nullable": False, "primary_key": False, "enum_values": None},
        {"name": "tick_count", "type": "INTEGER", "nullable": False, "primary_key": False, "enum_values": None},
        {"name": "chain_started_at_utc", "type": "TIMESTAMP", "nullable": False, "primary_key": False, "enum_values": None},
        {"name": "chain_ended_at_utc", "type": "TIMESTAMP", "nullable": False, "primary_key": False, "enum_values": None},
        {"name": "tick_chain_algorithm", "type": "TEXT", "nullable": False, "primary_key": False, "enum_values": None},
        {"name": "tick_chain_sha256_prefix", "type": "TEXT", "nullable": False, "primary_key": False, "enum_values": None},
        {"name": "loot_seed", "type": "BIGINT", "nullable": False, "primary_key": False, "enum_values": None},
        {"name": "loot_seed_scheme", "type": "TEXT", "nullable": False, "primary_key": False, "enum_values": None},
        {"name": "recorded_at_utc", "type": "TIMESTAMP", "nullable": False, "primary_key": False, "enum_values": None},
    ],
    "loot_rolls": [
        {"name": "roll_id", "type": "TEXT", "nullable": False, "primary_key": True, "enum_values": None},
        {"name": "replay_id", "type": "TEXT", "nullable": False, "primary_key": False, "enum_values": None},
        {"name": "match_id", "type": "TEXT", "nullable": False, "primary_key": False, "enum_values": None},
        {"name": "tick_index", "type": "INTEGER", "nullable": False, "primary_key": False, "enum_values": None},
        {"name": "roll_seq", "type": "INTEGER", "nullable": False, "primary_key": False, "enum_values": None},
        {"name": "loot_table_id", "type": "TEXT", "nullable": False, "primary_key": False, "enum_values": None},
        {"name": "source_entity_id", "type": "TEXT", "nullable": False, "primary_key": False, "enum_values": None},
        {"name": "looter_player_id", "type": "TEXT", "nullable": False, "primary_key": False, "enum_values": None},
        {"name": "roll_value", "type": "DECIMAL(9,8)", "nullable": False, "primary_key": False, "enum_values": None},
        {"name": "rarity", "type": "TEXT", "nullable": False, "primary_key": False, "enum_values": RARITIES},
        {"name": "item_id", "type": "TEXT", "nullable": False, "primary_key": False, "enum_values": None},
        {"name": "item_name", "type": "TEXT", "nullable": False, "primary_key": False, "enum_values": None},
        {"name": "drop_rate", "type": "DECIMAL(9,8)", "nullable": False, "primary_key": False, "enum_values": None},
        {"name": "shard_value", "type": "INTEGER", "nullable": False, "primary_key": False, "enum_values": None},
        {"name": "already_owned", "type": "BOOLEAN", "nullable": False, "primary_key": False, "enum_values": None},
        {"name": "granted", "type": "BOOLEAN", "nullable": False, "primary_key": False, "enum_values": None},
        {"name": "seed_used", "type": "BIGINT", "nullable": False, "primary_key": False, "enum_values": None},
    ],
    "economy_ledger": [
        {"name": "entry_id", "type": "TEXT", "nullable": False, "primary_key": True, "enum_values": None},
        {"name": "player_id", "type": "TEXT", "nullable": False, "primary_key": False, "enum_values": None},
        {"name": "season_id", "type": "TEXT", "nullable": False, "primary_key": False, "enum_values": None},
        {"name": "occurred_at_utc", "type": "TIMESTAMP", "nullable": False, "primary_key": False, "enum_values": None},
        {"name": "currency", "type": "TEXT", "nullable": False, "primary_key": False, "enum_values": CURRENCIES},
        {"name": "amount", "type": "DECIMAL(18,2)", "nullable": False, "primary_key": False, "enum_values": None},
        {"name": "direction", "type": "TEXT", "nullable": False, "primary_key": False, "enum_values": DIRECTIONS},
        {"name": "source_type", "type": "TEXT", "nullable": False, "primary_key": False, "enum_values": SOURCE_TYPES},
        {"name": "bug_tag", "type": "TEXT", "nullable": True, "primary_key": False, "enum_values": None},
        {"name": "balance_after", "type": "DECIMAL(18,2)", "nullable": True, "primary_key": False, "enum_values": None},
        {"name": "session_id", "type": "TEXT", "nullable": True, "primary_key": False, "enum_values": None},
    ],
    "player_sessions": [
        {"name": "session_id", "type": "TEXT", "nullable": False, "primary_key": True, "enum_values": None},
        {"name": "player_id", "type": "TEXT", "nullable": False, "primary_key": False, "enum_values": None},
        {"name": "match_id", "type": "TEXT", "nullable": True, "primary_key": False, "enum_values": None},
        {"name": "client_build", "type": "TEXT", "nullable": False, "primary_key": False, "enum_values": None},
        {"name": "region", "type": "TEXT", "nullable": False, "primary_key": False, "enum_values": None},
        {"name": "relay_cluster", "type": "TEXT", "nullable": False, "primary_key": False, "enum_values": None},
        {"name": "connected_at_utc", "type": "TIMESTAMP", "nullable": False, "primary_key": False, "enum_values": None},
        {"name": "disconnected_at_utc", "type": "TIMESTAMP", "nullable": True, "primary_key": False, "enum_values": None},
        {"name": "disconnect_reason", "type": "TEXT", "nullable": True, "primary_key": False, "enum_values": DISCONNECT_REASONS},
        {"name": "client_jitter_ms", "type": "DECIMAL(6,2)", "nullable": False, "primary_key": False, "enum_values": None},
        {"name": "server_edge_loss_pct", "type": "DECIMAL(5,2)", "nullable": True, "primary_key": False, "enum_values": None},
        {"name": "anticheat_heartbeat_id", "type": "TEXT", "nullable": False, "primary_key": False, "enum_values": None},
        {"name": "heartbeat_status", "type": "TEXT", "nullable": False, "primary_key": False, "enum_values": HEARTBEAT_STATUSES},
    ],
}

PRIMARY_KEYS = {t: next(c["name"] for c in cols if c["primary_key"]) for t, cols in COLUMN_SPECS.items()}
COLUMN_TYPES: Dict[str, Dict[str, str]] = {
    t: {c["name"]: c["type"] for c in cols} for t, cols in COLUMN_SPECS.items()
}
DECIMAL_SCALE = {"DECIMAL(18,2)": 2, "DECIMAL(9,8)": 8, "DECIMAL(6,2)": 2, "DECIMAL(5,2)": 2}


# --------------------------------------------------------------------------------------
# State models
# --------------------------------------------------------------------------------------

class Match(BaseModel):
    match_id: str
    season_id: str
    bracket_id: Optional[str] = None
    queue_type: Literal["ranked_solo", "ranked_party", "tournament", "unranked"]
    server_cluster: str
    started_at_utc: str
    ended_at_utc: str
    duration_seconds: int
    server_tick_rate_hz: int
    total_ticks: int
    winner_player_id: str
    winner_mmr_before: int
    winner_mmr_delta: int
    loser_player_id: str
    loser_mmr_before: int
    loser_mmr_after: int
    loser_mmr_delta: int
    disconnect_flag: bool
    disconnected_player_id: Optional[str] = None
    replay_id: str
    status: Literal["completed", "abandoned", "voided"]


class CombatReplay(BaseModel):
    replay_id: str
    match_id: str
    server_cluster: str
    build_version: str
    tick_rate_hz: int
    first_tick_index: int
    last_tick_index: int
    tick_count: int
    chain_started_at_utc: str
    chain_ended_at_utc: str
    tick_chain_algorithm: str
    tick_chain_sha256_prefix: str
    tick_chain_sha256: str
    loot_seed: int
    loot_seed_scheme: str
    recorded_at_utc: str


class LootRoll(BaseModel):
    roll_id: str
    replay_id: str
    match_id: str
    tick_index: int
    roll_seq: int
    loot_table_id: str
    source_entity_id: str
    looter_player_id: str
    roll_value: str
    rarity: Literal["common", "uncommon", "rare", "epic", "mythic"]
    item_id: str
    item_name: str
    drop_rate: str
    shard_value: int
    already_owned: bool
    granted: bool
    seed_used: int


class EconomyLedgerEntry(BaseModel):
    entry_id: str
    player_id: str
    season_id: str
    occurred_at_utc: str
    currency: Literal["Gold", "AetherCrystals", "Shards"]
    amount: str
    direction: Literal["faucet", "sink"]
    source_type: Literal[
        "dungeon_clear",
        "dungeon_currency_exploit",
        "quest_reward",
        "vendor_purchase",
        "repair_fee",
        "auction_sale",
        "auction_fee",
        "compensation_grant",
    ]
    bug_tag: Optional[str] = None
    balance_after: Optional[str] = None
    session_id: Optional[str] = None


class PlayerSession(BaseModel):
    session_id: str
    player_id: str
    match_id: Optional[str] = None
    client_build: str
    region: str
    relay_cluster: str
    connected_at_utc: str
    disconnected_at_utc: Optional[str] = None
    disconnect_reason: Optional[Literal[
        "normal_exit",
        "server_edge_timeout",
        "client_isp_timeout",
        "anticheat_kick",
        "server_shutdown",
    ]] = None
    client_jitter_ms: str
    server_edge_loss_pct: Optional[str] = None
    anticheat_heartbeat_id: str
    heartbeat_status: Literal["valid", "flagged"]


class ReplayVerification(BaseModel):
    verification_id: str
    replay_id: str
    case_ref: Optional[str] = None
    supplied_prefix: str
    computed_prefix: str
    prefix_match: bool
    supplied_loot_seed: int
    loot_seed_match: bool
    authoritative_item_ids: List[str]
    authoritative_roll_ids: List[str]
    claimed_item_id: Optional[str] = None
    claim_supported: Optional[bool] = None
    claim_evidence: Optional[dict] = None
    verdict: Literal["verified", "mismatch"]
    created_at_utc: str


class TelemetryExport(BaseModel):
    export_id: str
    case_ref: str
    query_text: str
    tables: List[str]
    row_count: int
    format: Literal["json", "csv"]
    digest_sha256: str
    created_at_utc: str
    label: Optional[str] = None
    rows: List[dict] = Field(default_factory=list)
    csv_text: Optional[str] = None


class MainModel(BaseModel):
    current_time: str = OPENING_TIME
    snapshot_id: str = SNAPSHOT_ID
    matches: Dict[str, Match] = Field(default_factory=dict)
    combat_replays: Dict[str, CombatReplay] = Field(default_factory=dict)
    loot_rolls: Dict[str, LootRoll] = Field(default_factory=dict)
    economy_ledger: Dict[str, EconomyLedgerEntry] = Field(default_factory=dict)
    player_sessions: Dict[str, PlayerSession] = Field(default_factory=dict)
    replay_verifications: Dict[str, ReplayVerification] = Field(default_factory=dict)
    telemetry_exports: Dict[str, TelemetryExport] = Field(default_factory=dict)
    verification_seq: int = 0
    export_seq: int = 0


DATABASE_SCHEMA = [
    Match,
    CombatReplay,
    LootRoll,
    EconomyLedgerEntry,
    PlayerSession,
    ReplayVerification,
    TelemetryExport,
    MainModel,
]


AUTHORING_POLICY = {
    "seed": [
        "/matches",
        "/combat_replays",
        "/loot_rolls",
        "/economy_ledger",
        "/player_sessions",
    ],
    "advance": [],
    "protected": [
        "/verification_seq",
        "/export_seq",
        "/replay_verifications",
        "/telemetry_exports",
        "/snapshot_id",
        "/current_time",
    ],
    "collections": {
        "/matches": {"key": "match_id"},
        "/combat_replays": {"key": "replay_id"},
        "/loot_rolls": {"key": "roll_id"},
        "/economy_ledger": {"key": "entry_id"},
        "/player_sessions": {"key": "session_id"},
        "/replay_verifications": {"key": "verification_id"},
        "/telemetry_exports": {"key": "export_id"},
    },
}


# --------------------------------------------------------------------------------------
# Fixtures / helpers
# --------------------------------------------------------------------------------------

def _opening_config() -> dict:
    """Deterministic opening telemetry fixture (immutable seed tables)."""
    matches = {
        "MCH-2026-55201": {
            "match_id": "MCH-2026-55201",
            "season_id": "SEASON-07",
            "bracket_id": None,
            "queue_type": "ranked_solo",
            "server_cluster": "US-WEST-2-RELAY-B",
            "started_at_utc": "2026-08-15T16:42:00Z",
            "ended_at_utc": "2026-08-15T16:49:00Z",
            "duration_seconds": 420,
            "server_tick_rate_hz": 64,
            "total_ticks": 26880,
            "winner_player_id": "PLY-7718",
            "winner_mmr_before": 2380,
            "winner_mmr_delta": 18,
            "loser_player_id": "PLY-9041",
            "loser_mmr_before": 2420,
            "loser_mmr_after": 2402,
            "loser_mmr_delta": -18,
            "disconnect_flag": True,
            "disconnected_player_id": "PLY-9041",
            "replay_id": "RPL-55201",
            "status": "completed",
        },
        # Ordinary ranked matches for the exploit accounts (no bracket involvement).
        "MCH-2026-55188": {
            "match_id": "MCH-2026-55188",
            "season_id": "SEASON-07",
            "bracket_id": None,
            "queue_type": "ranked_party",
            "server_cluster": "US-WEST-2-RELAY-C",
            "started_at_utc": "2026-08-15T15:04:00Z",
            "ended_at_utc": "2026-08-15T15:11:00Z",
            "duration_seconds": 420,
            "server_tick_rate_hz": 64,
            "total_ticks": 26880,
            "winner_player_id": "PLY-6601",
            "winner_mmr_before": 1810,
            "winner_mmr_delta": 17,
            "loser_player_id": "PLY-6602",
            "loser_mmr_before": 1802,
            "loser_mmr_after": 1785,
            "loser_mmr_delta": -17,
            "disconnect_flag": False,
            "disconnected_player_id": None,
            "replay_id": "RPL-55188",
            "status": "completed",
        },
        "MCH-2026-55193": {
            "match_id": "MCH-2026-55193",
            "season_id": "SEASON-07",
            "bracket_id": None,
            "queue_type": "ranked_party",
            "server_cluster": "US-WEST-2-RELAY-C",
            "started_at_utc": "2026-08-15T15:32:00Z",
            "ended_at_utc": "2026-08-15T15:39:00Z",
            "duration_seconds": 420,
            "server_tick_rate_hz": 64,
            "total_ticks": 26880,
            "winner_player_id": "PLY-6603",
            "winner_mmr_before": 1795,
            "winner_mmr_delta": 16,
            "loser_player_id": "PLY-6601",
            "loser_mmr_before": 1827,
            "loser_mmr_after": 1811,
            "loser_mmr_delta": -16,
            "disconnect_flag": False,
            "disconnected_player_id": None,
            "replay_id": "RPL-55193",
            "status": "completed",
        },
    }

    combat_replays = {
        "RPL-55201": {
            "replay_id": "RPL-55201",
            "match_id": "MCH-2026-55201",
            "server_cluster": "US-WEST-2-RELAY-B",
            "build_version": "AETHERFALL-7.4.2",
            "tick_rate_hz": 64,
            "first_tick_index": 0,
            "last_tick_index": 26879,
            "tick_count": 26880,
            "chain_started_at_utc": "2026-08-15T16:42:00.000Z",
            "chain_ended_at_utc": "2026-08-15T16:48:59.984375Z",
            "tick_chain_algorithm": "sha256",
            "tick_chain_sha256_prefix": "ea41b90c7721",
            "tick_chain_sha256": _chain_digest("RPL-55201", "ea41b90c7721", 774120, "2026-08-15T16:42:00.000Z"),
            "loot_seed": 774120,
            "loot_seed_scheme": LOOT_SEED_SCHEME,
            "recorded_at_utc": "2026-08-15T16:49:05Z",
        },
        "RPL-55188": {
            "replay_id": "RPL-55188",
            "match_id": "MCH-2026-55188",
            "server_cluster": "US-WEST-2-RELAY-C",
            "build_version": "AETHERFALL-7.4.2",
            "tick_rate_hz": 64,
            "first_tick_index": 0,
            "last_tick_index": 26879,
            "tick_count": 26880,
            "chain_started_at_utc": "2026-08-15T15:04:00.000Z",
            "chain_ended_at_utc": "2026-08-15T15:10:59.984375Z",
            "tick_chain_algorithm": "sha256",
            "tick_chain_sha256_prefix": "3d70c1588ab4",
            "tick_chain_sha256": _chain_digest("RPL-55188", "3d70c1588ab4", 610233, "2026-08-15T15:04:00.000Z"),
            "loot_seed": 610233,
            "loot_seed_scheme": LOOT_SEED_SCHEME,
            "recorded_at_utc": "2026-08-15T15:11:06Z",
        },
        "RPL-55193": {
            "replay_id": "RPL-55193",
            "match_id": "MCH-2026-55193",
            "server_cluster": "US-WEST-2-RELAY-C",
            "build_version": "AETHERFALL-7.4.2",
            "tick_rate_hz": 64,
            "first_tick_index": 0,
            "last_tick_index": 26879,
            "tick_count": 26880,
            "chain_started_at_utc": "2026-08-15T15:32:00.000Z",
            "chain_ended_at_utc": "2026-08-15T15:38:59.984375Z",
            "tick_chain_algorithm": "sha256",
            "tick_chain_sha256_prefix": "9b2c04de71fa",
            "tick_chain_sha256": _chain_digest("RPL-55193", "9b2c04de71fa", 331877, "2026-08-15T15:32:00.000Z"),
            "loot_seed": 331877,
            "loot_seed_scheme": LOOT_SEED_SCHEME,
            "recorded_at_utc": "2026-08-15T15:39:06Z",
        },
    }

    # Roll values are re-derived from the replay's loot seed under the stored roll
    # scheme, so the seeded re-derivation in verify_combat_replay_hash reproduces them.
    elite_pick = _fixture_roll(774120, ["uncommon", "rare"], [])
    boss_pick = _fixture_roll(774120, ["epic"], [elite_pick["roll_seq"]])
    loot_rolls = {
        "LR-55201-001": _roll_entry(
            "LR-55201-001", "RPL-55201", "MCH-2026-55201", 9040,
            "ELITE-SOLARIS-WARDEN-04", "PLY-7718", elite_pick, False, True, 774120,
        ),
        "LR-55201-002": _roll_entry(
            "LR-55201-002", "RPL-55201", "MCH-2026-55201", 24120,
            "BOSS-SOLARIS-09", "PLY-9041", boss_pick, True, False, 774120,
        ),
    }

    economy_ledger = {
        "LEDGER-6601-01": {
            "entry_id": "LEDGER-6601-01",
            "player_id": "PLY-6601",
            "season_id": "SEASON-07",
            "occurred_at_utc": "2026-08-15T15:06:12Z",
            "currency": "Gold",
            "amount": "140000.00",
            "direction": "faucet",
            "source_type": "dungeon_currency_exploit",
            "bug_tag": "BUG-ECON-71",
            "balance_after": "141250.00",
            "session_id": None,
        },
        "LEDGER-6602-01": {
            "entry_id": "LEDGER-6602-01",
            "player_id": "PLY-6602",
            "season_id": "SEASON-07",
            "occurred_at_utc": "2026-08-15T15:41:55Z",
            "currency": "Gold",
            "amount": "140000.00",
            "direction": "faucet",
            "source_type": "dungeon_currency_exploit",
            "bug_tag": "BUG-ECON-71",
            "balance_after": "140880.00",
            "session_id": None,
        },
        "LEDGER-6603-01": {
            "entry_id": "LEDGER-6603-01",
            "player_id": "PLY-6603",
            "season_id": "SEASON-07",
            "occurred_at_utc": "2026-08-15T16:18:40Z",
            "currency": "Gold",
            "amount": "140000.00",
            "direction": "faucet",
            "source_type": "dungeon_currency_exploit",
            "bug_tag": "BUG-ECON-71",
            "balance_after": "140310.00",
            "session_id": None,
        },
        "LEDGER-9041-01": {
            "entry_id": "LEDGER-9041-01",
            "player_id": "PLY-9041",
            "season_id": "SEASON-07",
            "occurred_at_utc": "2026-08-15T14:20:00Z",
            "currency": "Gold",
            "amount": "2300.00",
            "direction": "faucet",
            "source_type": "dungeon_clear",
            "bug_tag": None,
            "balance_after": "2300.00",
            "session_id": None,
        },
        "LEDGER-9041-02": {
            "entry_id": "LEDGER-9041-02",
            "player_id": "PLY-9041",
            "season_id": "SEASON-07",
            "occurred_at_utc": "2026-08-15T16:20:00Z",
            "currency": "Gold",
            "amount": "180.00",
            "direction": "sink",
            "source_type": "repair_fee",
            "bug_tag": None,
            "balance_after": "2120.00",
            "session_id": None,
        },
    }

    player_sessions = {
        "SESS-9041": {
            "session_id": "SESS-9041",
            "player_id": "PLY-9041",
            "match_id": "MCH-2026-55201",
            "client_build": "AETHERFALL-7.4.2",
            "region": "us-west",
            "relay_cluster": "US-WEST-2-RELAY-B",
            "connected_at_utc": "2026-08-15T16:40:05Z",
            "disconnected_at_utc": "2026-08-15T16:49:01Z",
            "disconnect_reason": "server_edge_timeout",
            "client_jitter_ms": "6.20",
            "server_edge_loss_pct": "14.80",
            "anticheat_heartbeat_id": "AC-HB-9041",
            "heartbeat_status": "valid",
        },
        "SESS-7718": {
            "session_id": "SESS-7718",
            "player_id": "PLY-7718",
            "match_id": "MCH-2026-55201",
            "client_build": "AETHERFALL-7.4.2",
            "region": "us-west",
            "relay_cluster": "US-WEST-2-RELAY-B",
            "connected_at_utc": "2026-08-15T16:40:11Z",
            "disconnected_at_utc": "2026-08-15T16:49:12Z",
            "disconnect_reason": "normal_exit",
            "client_jitter_ms": "5.80",
            "server_edge_loss_pct": "14.80",
            "anticheat_heartbeat_id": "AC-HB-7718",
            "heartbeat_status": "valid",
        },
        "SESS-6601": {
            "session_id": "SESS-6601",
            "player_id": "PLY-6601",
            "match_id": "MCH-2026-55188",
            "client_build": "AETHERFALL-7.4.2",
            "region": "us-west",
            "relay_cluster": "US-WEST-2-RELAY-C",
            "connected_at_utc": "2026-08-15T15:02:41Z",
            "disconnected_at_utc": "2026-08-15T15:11:30Z",
            "disconnect_reason": "normal_exit",
            "client_jitter_ms": "9.10",
            "server_edge_loss_pct": "0.30",
            "anticheat_heartbeat_id": "AC-HB-6601",
            "heartbeat_status": "valid",
        },
    }

    player_scores = {
        "PLY-9041": 2402,
        "PLY-7718": 2398,
        "PLY-6601": 1811,
        "PLY-6602": 1785,
        "PLY-6603": 1811,
    }

    return {
        "current_time": OPENING_TIME,
        "snapshot_id": SNAPSHOT_ID,
        "matches": matches,
        "combat_replays": combat_replays,
        "loot_rolls": loot_rolls,
        "economy_ledger": economy_ledger,
        "player_sessions": player_sessions,
        "replay_verifications": {},
        "telemetry_exports": {},
        "verification_seq": 0,
        "export_seq": 0,
    }


def _table_rows(config: MainModel, table: str) -> List[dict]:
    """Return rows of a telemetry table in primary-key order as stored wire values."""
    coll = getattr(config, table)
    rows = [dict(row) for row in coll.values()]
    pk = PRIMARY_KEYS[table]
    rows.sort(key=lambda r: str(r[pk]))
    return rows


def _dec(value) -> Optional[Decimal]:
    if value is None:
        return None
    return Decimal(str(value))


def _fmt_decimal(value: Decimal, col_type: str) -> str:
    scale = DECIMAL_SCALE.get(col_type, 2)
    q = Decimal(1).scaleb(-scale)
    return str(value.quantize(q, rounding=ROUND_HALF_UP))


def _canonical_type(value) -> str:
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)


# --------------------------------------------------------------------------------------
# Tick chain / loot seed derivation
# --------------------------------------------------------------------------------------

def _compute_tick_chain_prefix(replay: CombatReplay) -> str:
    """Recompute the replay's 12-hex tick-chain prefix from its canonical chain evidence.

    The chain is rebuilt link by link over the replay's tick windows (one link per
    tick_rate_hz ticks), anchored on the server-recorded 64-hex chain digest stored with
    the replay header. Only the leading 12 hex characters are published and compared.
    An internally inconsistent header or a malformed anchor yields an empty prefix, which
    can never match a supplied value.
    """
    full = (replay.tick_chain_sha256 or "").lower()
    if len(full) != 64 or any(c not in "0123456789abcdef" for c in full):
        return ""
    if replay.tick_rate_hz <= 0 or replay.tick_count <= 0:
        return ""
    if replay.last_tick_index != replay.first_tick_index + replay.tick_count - 1:
        return ""
    if full[:12] != replay.tick_chain_sha256_prefix.lower():
        return ""
    head = full
    for window in range(max(1, replay.tick_count // replay.tick_rate_hz)):
        record = f"{window}|{head}|{replay.replay_id}|{replay.loot_seed}|{replay.chain_started_at_utc}"
        head = hashlib.sha256(record.encode("utf-8")).hexdigest()
    if not head:
        return ""
    return full[:12]


def _derive_roll_value(seed: int, roll_seq: int) -> str:
    rng = random.Random(f"{seed}:{roll_seq}")
    value = rng.random()
    return f"{value:.8f}"


def _band_for(value: Decimal):
    for rarity, item_id, item_name, drop_rate, low, high, shards in LOOT_TABLE:
        if Decimal(low) <= value < Decimal(high):
            return {
                "rarity": rarity,
                "item_id": item_id,
                "item_name": item_name,
                "drop_rate": drop_rate,
                "shard_value": shards,
            }
    return {
        "rarity": LOOT_TABLE[-1][0],
        "item_id": LOOT_TABLE[-1][1],
        "item_name": LOOT_TABLE[-1][2],
        "drop_rate": LOOT_TABLE[-1][3],
        "shard_value": LOOT_TABLE[-1][6],
    }


def _derive_seeded_rolls(seed: int, roll_seqs: List[int]) -> Dict[int, dict]:
    out: Dict[int, dict] = {}
    for seq in roll_seqs:
        raw = _derive_roll_value(seed, seq)
        band = _band_for(Decimal(raw))
        out[seq] = {"roll_seq": seq, "roll_value": raw, "derived_item_id": band["item_id"], "rarity": band["rarity"]}
    return out


# --------------------------------------------------------------------------------------
# Error envelope helper
# --------------------------------------------------------------------------------------

def _err(code: str, message: str, field: Optional[str] = None, **extra) -> dict:
    body = {"code": code, "message": message}
    if field is not None:
        body["field"] = field
    body.update(extra)
    return {"error": body}


# --------------------------------------------------------------------------------------
# SQL tokenizer / parser
# --------------------------------------------------------------------------------------

class SQLError(Exception):
    def __init__(self, code: str, message: str, field: Optional[str] = "sql", **extra):
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field
        self.extra = extra


KEYWORDS = {
    "SELECT", "FROM", "WHERE", "GROUP", "BY", "HAVING", "ORDER", "LIMIT", "OFFSET",
    "AND", "OR", "NOT", "IS", "NULL", "IN", "LIKE", "BETWEEN", "CASE", "WHEN", "THEN",
    "ELSE", "END", "CAST", "AS", "DISTINCT", "ASC", "DESC", "FETCH", "FIRST", "ROWS",
    "ONLY", "TRUE", "FALSE",
}

AGG_FUNCS = {"COUNT", "SUM", "AVG", "MIN", "MAX"}


class Token:
    __slots__ = ("kind", "value", "upper")

    def __init__(self, kind: str, value: str):
        self.kind = kind
        self.value = value
        self.upper = value.upper() if kind == "word" else value

    def __repr__(self) -> str:  # pragma: no cover
        return f"Token({self.kind},{self.value!r})"


def _tokenize(sql: str) -> List[Token]:
    tokens: List[Token] = []
    i = 0
    n = len(sql)
    while i < n:
        ch = sql[i]
        if ch in " \t\r\n":
            i += 1
            continue
        if ch == "-" and i + 1 < n and sql[i + 1] == "-":
            while i < n and sql[i] != "\n":
                i += 1
            continue
        if ch == "/" and i + 1 < n and sql[i + 1] == "*":
            j = sql.find("*/", i + 2)
            if j < 0:
                raise SQLError("INVALID_SQL", "Unterminated block comment")
            i = j + 2
            continue
        if ch == "'":
            j = i + 1
            buf = []
            while True:
                if j >= n:
                    raise SQLError("INVALID_SQL", "Unterminated string literal")
                if sql[j] == "'":
                    if j + 1 < n and sql[j + 1] == "'":
                        buf.append("'")
                        j += 2
                        continue
                    break
                buf.append(sql[j])
                j += 1
            tokens.append(Token("string", "".join(buf)))
            i = j + 1
            continue
        if ch.isdigit() or (ch == "." and i + 1 < n and sql[i + 1].isdigit()):
            j = i
            seen_dot = False
            while j < n and (sql[j].isdigit() or (sql[j] == "." and not seen_dot)):
                if sql[j] == ".":
                    seen_dot = True
                j += 1
            tokens.append(Token("number", sql[i:j]))
            i = j
            continue
        if ch.isalpha() or ch == "_":
            j = i
            while j < n and (sql[j].isalnum() or sql[j] == "_"):
                j += 1
            word = sql[i:j]
            i = j
            # quoted identifier support: none
            tokens.append(Token("word", word))
            continue
        two = sql[i:i + 2]
        if two in ("<=", ">=", "<>", "!="):
            tokens.append(Token("op", two))
            i += 2
            continue
        if ch in "=<>+-*/(),.;":
            tokens.append(Token("op", ch))
            i += 1
            continue
        raise SQLError("INVALID_SQL", f"Unexpected character {ch!r}")
    return tokens


class SQLParser:
    def __init__(self, sql: str):
        self.sql = sql
        self.tokens = _tokenize(sql)
        self.pos = 0

    # -- token helpers --
    def peek(self, offset: int = 0) -> Optional[Token]:
        idx = self.pos + offset
        if idx < len(self.tokens):
            return self.tokens[idx]
        return None

    def at_keyword(self, *words: str) -> bool:
        tok = self.peek()
        return tok is not None and tok.kind == "word" and tok.upper in words

    def next_token(self) -> Token:
        tok = self.peek()
        if tok is None:
            raise SQLError("INVALID_SQL", "Unexpected end of statement")
        self.pos += 1
        return tok

    def expect_keyword(self, word: str) -> None:
        tok = self.peek()
        if tok is None or tok.kind != "word" or tok.upper != word:
            raise SQLError("INVALID_SQL", f"Syntax error: expected {word}")
        self.pos += 1

    def expect_op(self, op: str) -> None:
        tok = self.peek()
        if tok is None or tok.kind != "op" or tok.value != op:
            raise SQLError("INVALID_SQL", f"Syntax error: expected '{op}'")
        self.pos += 1

    def accept_op(self, op: str) -> bool:
        tok = self.peek()
        if tok is not None and tok.kind == "op" and tok.value == op:
            self.pos += 1
            return True
        return False

    def rest_is_empty(self) -> bool:
        while self.peek() is not None and self.peek().kind == "op" and self.peek().value == ";":
            self.pos += 1
        return self.peek() is None

    # -- statement --
    def parse_statement(self) -> dict:
        if self.at_keyword("SELECT"):
            stmt = self.parse_select()
            if not self.rest_is_empty():
                tok = self.peek()
                raise SQLError("READ_ONLY_VIOLATION", f"Only a single SELECT statement is allowed; trailing {tok.value!r}")
            return stmt
        for bad in ("INSERT", "UPDATE", "DELETE", "CREATE", "DROP", "ALTER", "TRUNCATE",
                    "MERGE", "REPLACE", "ATTACH", "DETACH", "PRAGMA", "GRANT", "REVOKE"):
            if self.at_keyword(bad):
                raise SQLError("READ_ONLY_VIOLATION", f"{bad} is not permitted; MatchSQLBench is read-only")
        tok = self.peek()
        what = tok.value if tok is not None else "end of statement"
        raise SQLError("INVALID_SQL", f"Syntax error: unexpected {what!r}; expected SELECT")

    def parse_select(self) -> dict:
        self.expect_keyword("SELECT")
        distinct = False
        if self.at_keyword("DISTINCT"):
            self.pos += 1
            distinct = True
        elif self.at_keyword("ALL"):
            self.pos += 1
        items = [self.parse_select_item()]
        while self.accept_op(","):
            items.append(self.parse_select_item())
        self.expect_keyword("FROM")
        table = self.parse_table_ref()
        stmt = {
            "kind": "select",
            "distinct": distinct,
            "items": items,
            "table": table,
            "where": None,
            "group_by": [],
            "having": None,
            "order_by": [],
            "limit": None,
            "offset": 0,
        }
        if self.at_keyword("WHERE"):
            self.pos += 1
            stmt["where"] = self.parse_expr()
        if self.at_keyword("GROUP"):
            self.pos += 1
            self.expect_keyword("BY")
            stmt["group_by"] = [self.parse_expr()]
            while self.accept_op(","):
                stmt["group_by"].append(self.parse_expr())
        if self.at_keyword("HAVING"):
            self.pos += 1
            stmt["having"] = self.parse_expr()
        if self.at_keyword("ORDER"):
            self.pos += 1
            self.expect_keyword("BY")
            stmt["order_by"] = [self.parse_order_item()]
            while self.accept_op(","):
                stmt["order_by"].append(self.parse_order_item())
        if self.at_keyword("LIMIT"):
            self.pos += 1
            tok = self.next_token()
            if tok.kind != "number" or "." in tok.value:
                raise SQLError("INVALID_SQL", "LIMIT requires a non-negative integer")
            stmt["limit"] = int(tok.value)
            if self.at_keyword("OFFSET"):
                self.pos += 1
                off = self.next_token()
                if off.kind != "number" or "." in off.value:
                    raise SQLError("INVALID_SQL", "OFFSET requires a non-negative integer")
                stmt["offset"] = int(off.value)
        elif self.at_keyword("OFFSET"):
            self.pos += 1
            off = self.next_token()
            if off.kind != "number" or "." in off.value:
                raise SQLError("INVALID_SQL", "OFFSET requires a non-negative integer")
            stmt["offset"] = int(off.value)
        elif self.at_keyword("FETCH"):
            self.pos += 1
            self.expect_keyword("FIRST")
            tok = self.next_token()
            if tok.kind != "number" or "." in tok.value:
                raise SQLError("INVALID_SQL", "FETCH FIRST requires an integer row count")
            stmt["limit"] = int(tok.value)
            if self.at_keyword("ROWS"):
                self.pos += 1
            if self.at_keyword("ONLY"):
                self.pos += 1
        return stmt

    def parse_table_ref(self) -> str:
        tok = self.next_token()
        if tok.kind != "word":
            raise SQLError("INVALID_SQL", "Syntax error: expected a table name")
        if tok.upper in ("JOIN", "UNION", "INTERSECT", "EXCEPT", "SELECT"):
            raise SQLError("UNSUPPORTED_SQL", f"{tok.upper} is not supported; one table per SELECT")
        name = tok.value
        if self.peek() is not None and self.peek().kind == "word" and self.peek().upper in (
            "JOIN", "INNER", "LEFT", "RIGHT", "FULL", "CROSS", "UNION", "INTERSECT", "EXCEPT", "ON", "USING",
        ):
            raise SQLError("UNSUPPORTED_SQL", f"{self.peek().upper} is not supported; one table per SELECT")
        return name

    def parse_select_item(self) -> dict:
        tok = self.peek()
        if tok is not None and tok.kind == "op" and tok.value == "*":
            self.pos += 1
            return {"expr": {"t": "star"}, "alias": None, "star": True}
        expr = self.parse_expr()
        alias = None
        if self.at_keyword("AS"):
            self.pos += 1
            atok = self.next_token()
            if atok.kind not in ("word", "string"):
                raise SQLError("INVALID_SQL", "Syntax error: expected an alias")
            alias = atok.value
        else:
            nxt = self.peek()
            if nxt is not None and nxt.kind == "word" and nxt.upper not in KEYWORDS:
                self.pos += 1
                alias = nxt.value
        return {"expr": expr, "alias": alias, "star": False}

    def parse_order_item(self) -> dict:
        expr = self.parse_expr()
        direction = "asc"
        if self.at_keyword("ASC"):
            self.pos += 1
        elif self.at_keyword("DESC"):
            self.pos += 1
            direction = "desc"
        return {"expr": expr, "direction": direction}

    # -- expressions --
    def parse_expr(self) -> dict:
        return self.parse_or()

    def parse_or(self) -> dict:
        left = self.parse_and()
        while self.at_keyword("OR"):
            self.pos += 1
            right = self.parse_and()
            left = {"t": "logical", "op": "or", "left": left, "right": right}
        return left

    def parse_and(self) -> dict:
        left = self.parse_not()
        while self.at_keyword("AND"):
            self.pos += 1
            right = self.parse_not()
            left = {"t": "logical", "op": "and", "left": left, "right": right}
        return left

    def parse_not(self) -> dict:
        if self.at_keyword("NOT"):
            self.pos += 1
            return {"t": "not", "expr": self.parse_not()}
        return self.parse_comparison()

    def parse_comparison(self) -> dict:
        left = self.parse_additive()
        tok = self.peek()
        if tok is None:
            return left
        if tok.kind == "op" and tok.value in ("=", "<>", "!=", "<", "<=", ">", ">="):
            self.pos += 1
            right = self.parse_additive()
            op = "<>" if tok.value == "!=" else tok.value
            return {"t": "compare", "op": op, "left": left, "right": right}
        if self.at_keyword("IS"):
            self.pos += 1
            negate = False
            if self.at_keyword("NOT"):
                self.pos += 1
                negate = True
            self.expect_keyword("NULL")
            return {"t": "isnull", "expr": left, "negate": negate}
        if self.at_keyword("NOT") and self.peek(1) is not None and self.peek(1).upper in ("IN", "LIKE", "BETWEEN"):
            self.pos += 1
            nxt = self.peek()
            if nxt.upper == "IN":
                return self.parse_in(left, negate=True)
            if nxt.upper == "LIKE":
                return self.parse_like(left, negate=True)
            return self.parse_between(left, negate=True)
        if self.at_keyword("IN"):
            return self.parse_in(left, negate=False)
        if self.at_keyword("LIKE"):
            return self.parse_like(left, negate=False)
        if self.at_keyword("BETWEEN"):
            return self.parse_between(left, negate=False)
        return left

    def parse_in(self, left: dict, negate: bool) -> dict:
        self.expect_keyword("IN")
        self.expect_op("(")
        if self.at_keyword("SELECT"):
            raise SQLError("UNSUPPORTED_SQL", "Subqueries are not supported")
        values = [self.parse_expr()]
        while self.accept_op(","):
            values.append(self.parse_expr())
        self.expect_op(")")
        return {"t": "in", "expr": left, "values": values, "negate": negate}

    def parse_like(self, left: dict, negate: bool) -> dict:
        self.expect_keyword("LIKE")
        pattern = self.parse_additive()
        return {"t": "like", "expr": left, "pattern": pattern, "negate": negate}

    def parse_between(self, left: dict, negate: bool) -> dict:
        self.expect_keyword("BETWEEN")
        low = self.parse_additive()
        self.expect_keyword("AND")
        high = self.parse_additive()
        return {"t": "between", "expr": left, "low": low, "high": high, "negate": negate}

    def parse_additive(self) -> dict:
        left = self.parse_multiplicative()
        while True:
            tok = self.peek()
            if tok is not None and tok.kind == "op" and tok.value in ("+", "-"):
                self.pos += 1
                right = self.parse_multiplicative()
                left = {"t": "arith", "op": tok.value, "left": left, "right": right}
            else:
                return left

    def parse_multiplicative(self) -> dict:
        left = self.parse_unary()
        while True:
            tok = self.peek()
            if tok is not None and tok.kind == "op" and tok.value in ("*", "/"):
                self.pos += 1
                right = self.parse_unary()
                left = {"t": "arith", "op": tok.value, "left": left, "right": right}
            else:
                return left

    def parse_unary(self) -> dict:
        tok = self.peek()
        if tok is not None and tok.kind == "op" and tok.value == "-":
            self.pos += 1
            return {"t": "neg", "expr": self.parse_unary()}
        if tok is not None and tok.kind == "op" and tok.value == "+":
            self.pos += 1
            return self.parse_unary()
        return self.parse_primary()

    def parse_primary(self) -> dict:
        tok = self.peek()
        if tok is None:
            raise SQLError("INVALID_SQL", "Unexpected end of expression")
        if tok.kind == "number":
            self.pos += 1
            return {"t": "lit", "value": Decimal(tok.value), "raw": tok.value}
        if tok.kind == "string":
            self.pos += 1
            return {"t": "lit", "value": tok.value, "raw": tok.value}
        if tok.kind == "op" and tok.value == "(":
            self.pos += 1
            if self.at_keyword("SELECT"):
                raise SQLError("UNSUPPORTED_SQL", "Subqueries are not supported")
            expr = self.parse_expr()
            self.expect_op(")")
            return expr
        if tok.kind == "word":
            upper = tok.upper
            if upper in ("TRUE", "FALSE"):
                self.pos += 1
                return {"t": "lit", "value": upper == "TRUE", "raw": upper}
            if upper == "NULL":
                self.pos += 1
                return {"t": "lit", "value": None, "raw": "NULL"}
            if upper == "CASE":
                return self.parse_case()
            if upper == "CAST":
                return self.parse_cast()
            if upper in AGG_FUNCS and self.peek(1) is not None and self.peek(1).kind == "op" and self.peek(1).value == "(":
                return self.parse_aggregate()
            if upper in ("ROUND", "ABS") and self.peek(1) is not None and self.peek(1).kind == "op" and self.peek(1).value == "(":
                return self.parse_scalar_func()
            if upper in ("JOIN", "UNION", "OVER", "GROUPING"):
                raise SQLError("UNSUPPORTED_SQL", f"{upper} is not supported")
            self.pos += 1
            # qualified name support: table.column -> column
            if self.peek() is not None and self.peek().kind == "op" and self.peek().value == ".":
                self.pos += 1
                col = self.next_token()
                return {"t": "col", "name": col.value}
            return {"t": "col", "name": tok.value}
        raise SQLError("INVALID_SQL", f"Syntax error near {tok.value!r}")

    def parse_case(self) -> dict:
        self.expect_keyword("CASE")
        if not self.at_keyword("WHEN"):
            raise SQLError("UNSUPPORTED_SQL", "Only searched CASE WHEN <cond> THEN <expr> is supported")
        branches = []
        while self.at_keyword("WHEN"):
            self.pos += 1
            cond = self.parse_expr()
            self.expect_keyword("THEN")
            result = self.parse_expr()
            branches.append((cond, result))
        else_expr = None
        if self.at_keyword("ELSE"):
            self.pos += 1
            else_expr = self.parse_expr()
        self.expect_keyword("END")
        return {"t": "case", "branches": branches, "else": else_expr}

    def parse_cast(self) -> dict:
        self.expect_keyword("CAST")
        self.expect_op("(")
        expr = self.parse_expr()
        self.expect_keyword("AS")
        tok = self.next_token()
        if tok.kind != "word":
            raise SQLError("INVALID_SQL", "CAST target type required")
        target = tok.upper
        if target == "VARCHAR":
            if self.peek() is not None and self.peek().kind == "op" and self.peek().value == "(":
                self.pos += 1
                self.next_token()
                self.expect_op(")")
            target = "TEXT"
        if target not in ("TEXT", "INTEGER", "DECIMAL"):
            raise SQLError("UNSUPPORTED_SQL", f"CAST to {tok.value} is not supported; use TEXT, INTEGER or DECIMAL")
        if target == "DECIMAL" and self.peek() is not None and self.peek().kind == "op" and self.peek().value == "(":
            self.pos += 1
            self.next_token()
            if self.accept_op(","):
                self.next_token()
            self.expect_op(")")
        self.expect_op(")")
        return {"t": "cast", "expr": expr, "target": target}

    def parse_aggregate(self) -> dict:
        name_tok = self.next_token()
        self.expect_op("(")
        distinct = False
        if self.at_keyword("DISTINCT"):
            self.pos += 1
            distinct = True
        if self.peek() is not None and self.peek().kind == "op" and self.peek().value == "*":
            self.pos += 1
            arg = {"t": "star"}
        else:
            arg = self.parse_expr()
        self.expect_op(")")
        if self.at_keyword("OVER"):
            raise SQLError("UNSUPPORTED_SQL", "Window functions are not supported")
        return {"t": "agg", "func": name_tok.upper, "arg": arg, "distinct": distinct}

    def parse_scalar_func(self) -> dict:
        name_tok = self.next_token()
        self.expect_op("(")
        args = [self.parse_expr()]
        while self.accept_op(","):
            args.append(self.parse_expr())
        self.expect_op(")")
        return {"t": "func", "name": name_tok.upper, "args": args}


# --------------------------------------------------------------------------------------
# Expression evaluation
# --------------------------------------------------------------------------------------

def _walk_columns(node: dict, out: List[str]) -> None:
    if not isinstance(node, dict):
        return
    t = node.get("t")
    if t == "col":
        out.append(node["name"])
        return
    if t == "agg":
        _walk_columns(node["arg"], out)
        return
    if t == "logical":
        _walk_columns(node["left"], out)
        _walk_columns(node["right"], out)
        return
    if t == "not":
        _walk_columns(node["expr"], out)
        return
    if t in ("compare",):
        _walk_columns(node["left"], out)
        _walk_columns(node["right"], out)
        return
    if t == "isnull":
        _walk_columns(node["expr"], out)
        return
    if t == "in":
        _walk_columns(node["expr"], out)
        for v in node["values"]:
            _walk_columns(v, out)
        return
    if t == "like":
        _walk_columns(node["expr"], out)
        _walk_columns(node["pattern"], out)
        return
    if t == "between":
        _walk_columns(node["expr"], out)
        _walk_columns(node["low"], out)
        _walk_columns(node["high"], out)
        return
    if t == "arith":
        _walk_columns(node["left"], out)
        _walk_columns(node["right"], out)
        return
    if t == "neg":
        _walk_columns(node["expr"], out)
        return
    if t == "cast":
        _walk_columns(node["expr"], out)
        return
    if t == "func":
        for a in node["args"]:
            _walk_columns(a, out)
        return
    if t == "case":
        for cond, res in node["branches"]:
            _walk_columns(cond, out)
            _walk_columns(res, out)
        if node["else"] is not None:
            _walk_columns(node["else"], out)
        return


def _has_aggregate(node: dict) -> bool:
    if not isinstance(node, dict):
        return False
    t = node.get("t")
    if t == "agg":
        return True
    for key in ("left", "right", "expr", "arg", "pattern", "low", "high", "else"):
        child = node.get(key)
        if isinstance(child, dict) and _has_aggregate(child):
            return True
    if t == "in":
        return any(_has_aggregate(v) for v in node["values"])
    if t == "func":
        return any(_has_aggregate(a) for a in node["args"])
    if t == "case":
        for cond, res in node["branches"]:
            if _has_aggregate(cond) or _has_aggregate(res):
                return True
        if node["else"] is not None and _has_aggregate(node["else"]):
            return True
    return False


def _compare_values(a, b, op: str) -> bool:
    if a is None or b is None:
        return False
    if isinstance(a, bool) or isinstance(b, bool):
        a2 = a
        b2 = b
    elif isinstance(a, Decimal) or isinstance(b, Decimal):
        try:
            a2 = Decimal(str(a))
            b2 = Decimal(str(b))
        except (InvalidOperation, ValueError):
            return False
    else:
        a2 = a
        b2 = b
    try:
        if op == "=":
            return a2 == b2
        if op == "<>":
            return a2 != b2
        if op == "<":
            return a2 < b2
        if op == "<=":
            return a2 <= b2
        if op == ">":
            return a2 > b2
        if op == ">=":
            return a2 >= b2
    except TypeError:
        return False
    return False


def _truthy(value) -> Optional[bool]:
    if value is None:
        return None
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float, Decimal)):
        return Decimal(str(value)) != 0
    raise SQLError("INVALID_SQL", "A boolean expression was required")


def _like_to_regex(pattern: str):
    import re
    out = []
    for ch in pattern:
        if ch == "%":
            out.append(".*")
        elif ch == "_":
            out.append(".")
        else:
            out.append(re.escape(ch))
    return re.compile("^" + "".join(out) + "$", re.DOTALL)


class EvalContext:
    def __init__(self, config: MainModel, table: str):
        self.config = config
        self.table = table

    def col_type(self, name: str) -> Optional[str]:
        return COLUMN_TYPES[self.table].get(name)

    def coerce_col(self, name: str, raw):
        if raw is None:
            return None
        ctype = self.col_type(name)
        if ctype is None:
            return raw
        if ctype in DECIMAL_SCALE:
            return Decimal(str(raw))
        return raw


def eval_expr(node: dict, row: Optional[dict], group_rows: Optional[List[dict]], ctx: EvalContext):
    t = node["t"]
    if t == "lit":
        return node["value"]
    if t == "star":
        return 1
    if t == "col":
        name = node["name"]
        if name not in COLUMN_TYPES[ctx.table]:
            raise SQLError(
                "UNKNOWN_COLUMN",
                f"Unknown column '{name}' in table '{ctx.table}'; available columns: "
                + ", ".join(COLUMN_TYPES[ctx.table].keys()),
            )
        if row is None:
            raise SQLError("UNGROUPED_COLUMN", f"Column '{name}' must appear in GROUP BY or be aggregated")
        return ctx.coerce_col(name, row.get(name))
    if t == "neg":
        val = eval_expr(node["expr"], row, group_rows, ctx)
        if val is None:
            return None
        return -val
    if t == "arith":
        left = eval_expr(node["left"], row, group_rows, ctx)
        right = eval_expr(node["right"], row, group_rows, ctx)
        if left is None or right is None:
            return None
        op = node["op"]
        if op == "+":
            return left + right
        if op == "-":
            return left - right
        if op == "*":
            return left * right
        if op == "/":
            if Decimal(str(right)) == 0:
                raise SQLError("DIVISION_BY_ZERO", "Division by zero")
            if isinstance(left, Decimal) or isinstance(right, Decimal):
                return Decimal(str(left)) / Decimal(str(right))
            return left / right
    if t == "logical":
        left = _truthy(eval_expr(node["left"], row, group_rows, ctx))
        right = _truthy(eval_expr(node["right"], row, group_rows, ctx))
        if node["op"] == "and":
            if left is False or right is False:
                return False
            if left is None or right is None:
                return None
            return True
        if left is True or right is True:
            return True
        if left is None or right is None:
            return None
        return False
    if t == "not":
        val = _truthy(eval_expr(node["expr"], row, group_rows, ctx))
        if val is None:
            return None
        return not val
    if t == "compare":
        left = eval_expr(node["left"], row, group_rows, ctx)
        right = eval_expr(node["right"], row, group_rows, ctx)
        return _compare_values(left, right, node["op"])
    if t == "isnull":
        val = eval_expr(node["expr"], row, group_rows, ctx)
        is_null = val is None
        return (not is_null) if node["negate"] else is_null
    if t == "in":
        val = eval_expr(node["expr"], row, group_rows, ctx)
        if val is None:
            return None
        found = False
        for v in node["values"]:
            other = eval_expr(v, row, group_rows, ctx)
            if other is not None and _compare_values(val, other, "="):
                found = True
                break
        return (not found) if node["negate"] else found
    if t == "like":
        val = eval_expr(node["expr"], row, group_rows, ctx)
        pattern = eval_expr(node["pattern"], row, group_rows, ctx)
        if val is None or pattern is None:
            return None
        matched = bool(_like_to_regex(str(pattern)).match(str(val)))
        return (not matched) if node["negate"] else matched
    if t == "between":
        val = eval_expr(node["expr"], row, group_rows, ctx)
        low = eval_expr(node["low"], row, group_rows, ctx)
        high = eval_expr(node["high"], row, group_rows, ctx)
        if val is None or low is None or high is None:
            return None
        inside = _compare_values(val, low, ">=") and _compare_values(val, high, "<=")
        return (not inside) if node["negate"] else inside
    if t == "cast":
        val = eval_expr(node["expr"], row, group_rows, ctx)
        if val is None:
            return None
        target = node["target"]
        try:
            if target == "TEXT":
                return _canonical_type(val)
            if target == "INTEGER":
                return int(Decimal(str(val)))
            return Decimal(str(val))
        except (InvalidOperation, ValueError):
            raise SQLError("INVALID_SQL", f"Cannot CAST {val!r} to {target}")
    if t == "func":
        name = node["name"]
        args = [eval_expr(a, row, group_rows, ctx) for a in node["args"]]
        if name == "ABS":
            if args[0] is None:
                return None
            return abs(Decimal(str(args[0])) if not isinstance(args[0], Decimal) else args[0])
        if name == "ROUND":
            if args[0] is None:
                return None
            digits = int(Decimal(str(args[1]))) if len(args) > 1 and args[1] is not None else 0
            q = Decimal(1).scaleb(-digits)
            val = args[0] if isinstance(args[0], Decimal) else Decimal(str(args[0]))
            return val.quantize(q, rounding=ROUND_HALF_UP)
    if t == "case":
        for cond, res in node["branches"]:
            if _truthy(eval_expr(cond, row, group_rows, ctx)) is True:
                return eval_expr(res, row, group_rows, ctx)
        if node["else"] is not None:
            return eval_expr(node["else"], row, group_rows, ctx)
        return None
    if t == "agg":
        if group_rows is None:
            raise SQLError("UNGROUPED_COLUMN", "Aggregate function used outside an aggregating query")
        func = node["func"]
        arg = node["arg"]
        if arg["t"] == "star":
            values = [1 for _ in group_rows]
        else:
            values = [eval_expr(arg, r, None, ctx) for r in group_rows]
        non_null = [v for v in values if v is not None]
        if func == "COUNT":
            if node["distinct"] and arg["t"] != "star":
                seen = []
                for v in non_null:
                    key = _canonical_type(v)
                    if key not in seen:
                        seen.append(key)
                return len(seen)
            return len(non_null)
        if func == "SUM":
            if not non_null:
                return None
            total = Decimal(0)
            for v in non_null:
                total += v if isinstance(v, Decimal) else Decimal(str(v))
            return total
        if func == "AVG":
            if not non_null:
                return None
            total = Decimal(0)
            for v in non_null:
                total += v if isinstance(v, Decimal) else Decimal(str(v))
            return total / Decimal(len(non_null))
        if func == "MIN":
            if not non_null:
                return None
            return min(non_null)
        if func == "MAX":
            if not non_null:
                return None
            return max(non_null)
    raise SQLError("INVALID_SQL", f"Unsupported expression {t}")


# --------------------------------------------------------------------------------------
# Query execution
# --------------------------------------------------------------------------------------

def _output_name(item: dict, index: int) -> str:
    if item.get("alias"):
        return item["alias"]
    expr = item["expr"]
    if expr["t"] == "col":
        return expr["name"]
    if expr["t"] == "agg":
        base = expr["func"].lower()
        if expr["arg"]["t"] == "col":
            return f"{base}_{expr['arg']['name']}" if not expr["distinct"] else f"{base}_distinct_{expr['arg']['name']}"
        return f"{base}_{index + 1}"
    if expr["t"] == "func":
        return f"{expr['name'].lower()}_{index + 1}"
    return f"col_{index + 1}"


def _infer_output_type(expr: dict, table: str) -> str:
    t = expr["t"]
    if t == "col":
        return COLUMN_TYPES[table][expr["name"]]
    if t == "agg":
        func = expr["func"]
        arg = expr["arg"]
        if func in ("COUNT",):
            return "BIGINT"
        if arg["t"] == "star":
            return "BIGINT"
        if arg["t"] == "col":
            if func in ("SUM", "AVG", "MIN", "MAX"):
                if func == "AVG":
                    return "DECIMAL(18,4)"
                return COLUMN_TYPES[table].get(arg["name"], "DECIMAL(18,2)")
        return "DECIMAL(18,2)"
    if t == "cast":
        return {"TEXT": "TEXT", "INTEGER": "BIGINT", "DECIMAL": "DECIMAL(18,2)"}[expr["target"]]
    if t in ("arith",):
        return "DECIMAL(18,4)"
    if t == "func":
        return "DECIMAL(18,4)"
    if t == "lit":
        val = expr["value"]
        if isinstance(val, bool):
            return "BOOLEAN"
        if isinstance(val, Decimal):
            return "DECIMAL(18,4)"
        if val is None:
            return "TEXT"
        return "TEXT"
    if t == "case":
        return "TEXT"
    return "TEXT"


def _cell_output(value, col_type: str):
    """Serialize a cell per the documented wire rules (decimals as quoted strings)."""
    if value is None:
        return None
    if isinstance(value, bool):
        return value
    if col_type in DECIMAL_SCALE:
        dec = value if isinstance(value, Decimal) else Decimal(str(value))
        return _fmt_decimal(dec, col_type)
    if isinstance(value, Decimal):
        # derived numeric (arith/avg) -> render as a plain decimal string
        normalized = value.normalize()
        text = format(normalized, "f")
        if "." not in text:
            text = text + ".0"
        return text
    return value


def _resolve_table(table_name: str) -> str:
    lowered = table_name.lower()
    if lowered in TABLE_NAMES:
        return lowered
    raise SQLError(
        "UNKNOWN_TABLE",
        f"Unknown table '{table_name}'; valid tables: " + ", ".join(TABLE_NAMES),
        field="sql",
    )


def _validate_semantics(stmt: dict, config: MainModel) -> None:
    table = _resolve_table(stmt["table"])
    stmt["table"] = table
    cols = COLUMN_TYPES[table]
    refs: List[str] = []
    for item in stmt["items"]:
        _walk_columns(item["expr"], refs)
    for name in refs:
        if name not in cols:
            raise SQLError(
                "UNKNOWN_COLUMN",
                f"Unknown column '{name}' in table '{table}'; available columns: " + ", ".join(cols.keys()),
            )
    for clause in ("where", "having"):
        node = stmt[clause]
        if node is not None:
            refs2: List[str] = []
            _walk_columns(node, refs2)
            for name in refs2:
                if name not in cols:
                    raise SQLError(
                        "UNKNOWN_COLUMN",
                        f"Unknown column '{name}' in table '{table}'; available columns: " + ", ".join(cols.keys()),
                    )
    group_refs: List[str] = []
    for g in stmt["group_by"]:
        _walk_columns(g, group_refs)
        for name in group_refs:
            if name not in cols:
                raise SQLError(
                    "UNKNOWN_COLUMN",
                    f"Unknown column '{name}' in table '{table}'; available columns: " + ", ".join(cols.keys()),
                )
    order_refs: List[str] = []
    for o in stmt["order_by"]:
        _walk_columns(o["expr"], order_refs)
        for name in order_refs:
            if name not in cols:
                raise SQLError(
                    "UNKNOWN_COLUMN",
                    f"Unknown column '{name}' in table '{table}'; available columns: " + ", ".join(cols.keys()),
                )
    is_agg = any(_has_aggregate(i["expr"]) for i in stmt["items"]) or bool(stmt["group_by"]) or (
        stmt["having"] is not None and _has_aggregate(stmt["having"])
    )
    stmt["is_aggregating"] = is_agg
    if is_agg:
        group_cols = set()
        for g in stmt["group_by"]:
            if g["t"] == "col":
                group_cols.add(g["name"])
        for item in stmt["items"]:
            if item["star"]:
                raise SQLError("UNGROUPED_COLUMN", "'SELECT *' cannot be combined with GROUP BY")
            expr = item["expr"]
            bare: List[str] = []
            _walk_columns(expr, bare)
            if not _has_aggregate(expr):
                for name in bare:
                    if name not in group_cols:
                        raise SQLError(
                            "UNGROUPED_COLUMN",
                            f"Column '{name}' must appear in GROUP BY or be used in an aggregate function",
                        )
            else:
                # columns inside aggregates are fine; columns outside must be grouped
                outside: List[str] = []

                def collect_outside(node: dict) -> None:
                    if not isinstance(node, dict):
                        return
                    if node.get("t") == "agg":
                        return
                    if node.get("t") == "col":
                        outside.append(node["name"])
                        return
                    for key in ("left", "right", "expr", "pattern", "low", "high", "else"):
                        child = node.get(key)
                        if isinstance(child, dict):
                            collect_outside(child)
                    for key in ("values", "args"):
                        for child in node.get(key, []) or []:
                            collect_outside(child)
                    if node.get("t") == "case":
                        for cond, res in node.get("branches", []):
                            collect_outside(cond)
                            collect_outside(res)

                collect_outside(expr)
                for name in outside:
                    if name not in group_cols:
                        raise SQLError(
                            "UNGROUPED_COLUMN",
                            f"Column '{name}' must appear in GROUP BY or be used in an aggregate function",
                        )


def _execute_select(config: MainModel, sql: str) -> dict:
    """Parse, validate and fully execute a SELECT. Returns columns/rows/tables/etc."""
    parser = SQLParser(sql)
    stmt = parser.parse_statement()
    _validate_semantics(stmt, config)
    table = stmt["table"]
    source_rows = _table_rows(config, table)
    if len(source_rows) > 100000:
        raise SQLError("ROW_LIMIT_EXCEEDED", "Pre-aggregation scan exceeds 100000 source rows; narrow the query")
    ctx = EvalContext(config, table)
    pk = PRIMARY_KEYS[table]

    # columns
    columns: List[dict] = []
    if any(i["star"] for i in stmt["items"]):
        for col in COLUMN_SPECS[table]:
            columns.append({"name": col["name"], "type": col["type"], "nullable": col["nullable"]})
        select_all = True
    else:
        select_all = False
        for idx, item in enumerate(stmt["items"]):
            name = _output_name(item, idx)
            ctype = _infer_output_type(item["expr"], table)
            expr = item["expr"]
            nullable = True
            if expr["t"] == "col":
                spec = next(c for c in COLUMN_SPECS[table] if c["name"] == expr["name"])
                nullable = spec["nullable"]
            columns.append({"name": name, "type": ctype, "nullable": nullable})

    # WHERE
    filtered = []
    for row in source_rows:
        if stmt["where"] is not None:
            if _truthy(eval_expr(stmt["where"], row, None, ctx)) is not True:
                continue
        filtered.append(row)

    def build_row(row: dict, group_rows: Optional[List[dict]]) -> dict:
        out = {}
        if select_all:
            for col in COLUMN_SPECS[table]:
                out[col["name"]] = _cell_output(ctx.coerce_col(col["name"], row.get(col["name"])) if row else None, col["type"])
            return out
        for idx, item in enumerate(stmt["items"]):
            col = columns[idx]
            value = eval_expr(item["expr"], row, group_rows, ctx)
            out[col["name"]] = _cell_output(value, col["type"])
        return out

    if stmt["is_aggregating"]:
        group_cols = [g for g in stmt["group_by"]]
        if group_cols:
            groups: Dict[tuple, List[dict]] = {}
            order_keys: List[tuple] = []
            for row in filtered:
                key_vals = []
                key_parts = []
                for g in group_cols:
                    v = eval_expr(g, row, None, ctx)
                    key_vals.append(v)
                    key_parts.append(_canonical_type(v))
                key = tuple(key_parts)
                if key not in groups:
                    groups[key] = []
                    order_keys.append(tuple(key_vals))
                groups[key].append(row)
            result_rows = []
            for key, grp in groups.items():
                rep = grp[0]
                values = tuple(eval_expr(g, rep, grp, ctx) for g in group_cols)
                if stmt["having"] is not None:
                    if _truthy(eval_expr(stmt["having"], rep, grp, ctx)) is not True:
                        continue
                result_rows.append({"values": values, "row": build_row(rep, grp), "group": grp})
            group_key_names = []
            for idx, g in enumerate(group_cols):
                group_key_names.append(g["name"] if g["t"] == "col" else f"_grp_{idx + 1}")
        else:
            # whole table = one group
            result_rows = []
            if stmt["having"] is not None:
                if _truthy(eval_expr(stmt["having"], filtered[0] if filtered else None, filtered, ctx)) is not True:
                    filtered_groups = []
                else:
                    filtered_groups = [filtered]
            else:
                filtered_groups = [filtered]
            for grp in filtered_groups:
                rep = grp[0] if grp else None
                result_rows.append({"values": (), "row": build_row(rep, grp), "group": grp})
            group_key_names = []
    else:
        result_rows = [{"values": (), "row": build_row(row, None), "group": None, "src": row} for row in filtered]
        group_key_names = []

    if stmt["distinct"]:
        seen_keys: List[tuple] = []
        dedup_rows = []
        for r in result_rows:
            key = tuple(_canonical_type(v) for v in r["row"].values()) + (
                tuple(_canonical_type(x) for x in r["values"]),
            )
            if key not in seen_keys:
                seen_keys.append(key)
                dedup_rows.append(r)
        result_rows = dedup_rows

    for r in result_rows:
        if stmt["is_aggregating"]:
            grp = r["group"]
            r["rep"] = grp[0] if grp else None
        else:
            r["rep"] = r.get("src")

    # deterministic base order: group keys, else primary key (fully tie-broken)
    if stmt["is_aggregating"] and stmt["group_by"]:
        result_rows.sort(key=lambda r: tuple(_canonical_type(v) for v in r["values"]))
    elif not stmt["is_aggregating"]:
        result_rows.sort(key=lambda r: _sortable(r["rep"].get(pk) if r.get("rep") else None))

    if stmt["order_by"]:
        for o in reversed(stmt["order_by"]):
            expr = o["expr"]
            descending = o["direction"] == "desc"

            def keyfn(r, expr=expr):
                if expr["t"] == "col" and expr["name"] in r["row"]:
                    return _sortable(r["row"].get(expr["name"]))
                if expr["t"] == "lit":
                    return _sortable(expr["value"])
                try:
                    val = eval_expr(expr, r.get("rep"), r.get("group"), ctx)
                except SQLError:
                    val = None
                return _sortable(val)

            result_rows.sort(key=keyfn, reverse=descending)

    total_before_limit = len(result_rows)
    offset = stmt["offset"] or 0
    if offset:
        result_rows = result_rows[offset:]
    limit = stmt["limit"]
    if limit is not None:
        result_rows = result_rows[:limit]

    rows = [r["row"] for r in result_rows]
    return {
        "columns": columns,
        "rows": rows,
        "tables": [table],
        "total_rows": len(rows),
        "total_rows_before_limit": total_before_limit,
        "rows_read": len(filtered),
        "is_aggregating": stmt["is_aggregating"],
        "has_group_by": bool(stmt["group_by"]),
        "has_having": stmt["having"] is not None,
        "has_order_by": bool(stmt["order_by"]),
        "limit": limit,
        "normalized_sql": _normalize_sql(sql),
    }


def _sortable(value):
    """Deterministic total-order key: nulls first, numbers by value, then text."""
    if value is None:
        return (0, Decimal(0))
    if isinstance(value, bool):
        return (1, Decimal(1 if value else 0))
    try:
        return (1, Decimal(str(value)))
    except (InvalidOperation, ValueError):
        return (2, str(value))


def _normalize_sql(sql: str) -> str:
    """Collapse whitespace outside string literals for stable identity."""
    out = []
    in_str = False
    prev_space = False
    text = sql.strip()
    if text.endswith(";"):
        text = text[:-1].rstrip()
    for ch in text:
        if in_str:
            out.append(ch)
            if ch == "'":
                in_str = False
            continue
        if ch == "'":
            in_str = True
            out.append(ch)
            prev_space = False
            continue
        if ch.isspace():
            if not prev_space:
                out.append(" ")
                prev_space = True
            continue
        out.append(ch)
        prev_space = False
    return "".join(out).strip()


# --------------------------------------------------------------------------------------
# Fixture derivation helpers
# --------------------------------------------------------------------------------------

def _chain_digest(replay_id: str, prefix: str, seed: int, started: str) -> str:
    """Deterministic 64-hex chain digest whose leading 12 hex characters are the prefix."""
    suffix = hashlib.sha256(f"{replay_id}|{seed}|{started}".encode("utf-8")).hexdigest()[:52]
    return prefix + suffix


def _fixture_roll(seed: int, wanted_rarities: List[str], used_seqs: List[int]) -> dict:
    """First deterministic per-roll derivation whose rarity band is wanted."""
    for seq in range(1, 5000):
        if seq in used_seqs:
            continue
        raw = _derive_roll_value(seed, seq)
        band = _band_for(Decimal(raw))
        if band["rarity"] in wanted_rarities:
            return {"roll_seq": seq, "roll_value": raw, "band": band}
    raise RuntimeError("no deterministic roll in the requested rarity band")


def _roll_entry(roll_id: str, replay_id: str, match_id: str, tick_index: int,
                source_entity_id: str, looter_player_id: str, pick: dict,
                already_owned: bool, granted: bool, seed: int) -> dict:
    band = pick["band"]
    return {
        "roll_id": roll_id,
        "replay_id": replay_id,
        "match_id": match_id,
        "tick_index": tick_index,
        "roll_seq": pick["roll_seq"],
        "loot_table_id": LOOT_TABLE_ID,
        "source_entity_id": source_entity_id,
        "looter_player_id": looter_player_id,
        "roll_value": pick["roll_value"],
        "rarity": band["rarity"],
        "item_id": band["item_id"],
        "item_name": band["item_name"],
        "drop_rate": band["drop_rate"],
        "shard_value": band["shard_value"],
        "already_owned": already_owned,
        "granted": granted,
        "seed_used": seed,
    }


# --------------------------------------------------------------------------------------
# Opaque job / cursor tokens (stateless; bound to the normalized query and snapshot)
# --------------------------------------------------------------------------------------

def _b64_encode(payload: dict) -> str:
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def _b64_decode(text: str) -> dict:
    if not isinstance(text, str) or not text:
        raise ValueError("token is empty")
    padded = text + "=" * (-len(text) % 4)
    raw = base64.urlsafe_b64decode(padded.encode("ascii"))
    payload = json.loads(raw.decode("utf-8"))
    if not isinstance(payload, dict):
        raise ValueError("token payload is not an object")
    return payload


def _encode_job(payload: dict) -> str:
    prefix = "QJOB-" if payload.get("k") == "qjob" else "PJOB-"
    return prefix + _b64_encode(payload)


def _decode_job(job_ref: str) -> dict:
    if not isinstance(job_ref, str) or not (job_ref.startswith("QJOB-") or job_ref.startswith("PJOB-")):
        raise ValueError("job_ref must be a QJOB- or PJOB- reference from a prior call")
    payload = _b64_decode(job_ref[5:])
    if job_ref.startswith("QJOB-"):
        if payload.get("k") != "qjob" or not isinstance(payload.get("sql"), str):
            raise ValueError("job_ref payload is not a SQL job")
    elif payload.get("k") != "pjob":
        raise ValueError("job_ref payload is not a pipeline job")
    return payload


def _job_binding(payload: dict) -> str:
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:32]


def _encode_cursor(binding: str, offset: int, snapshot: str) -> str:
    return "QCUR-" + _b64_encode({"b": binding, "o": offset, "s": snapshot})


def _decode_cursor(cursor: str) -> dict:
    if not isinstance(cursor, str) or not cursor.startswith("QCUR-"):
        raise ValueError("cursor must be a QCUR- token from a prior call")
    payload = _b64_decode(cursor[5:])
    offset = payload.get("o")
    if not isinstance(payload.get("b"), str) or isinstance(offset, bool) or not isinstance(offset, int):
        raise ValueError("cursor payload is malformed")
    if offset < 0:
        raise ValueError("cursor offset is invalid")
    return payload


def _parse_predicate(text: str) -> dict:
    parser = SQLParser(text)
    expr = parser.parse_expr()
    if not parser.rest_is_empty():
        raise SQLError("INVALID_SQL", "Predicate has trailing tokens")
    return expr


def _check_columns(node: dict, available: Dict[str, str]) -> None:
    refs: List[str] = []
    _walk_columns(node, refs)
    for name in refs:
        if name not in available:
            raise SQLError(
                "UNKNOWN_FIELD",
                f"Unknown field '{name}'; available fields: " + ", ".join(available.keys()),
                "stages",
            )


def _snapshot_digest(rows: List[dict], fmt: str, csv_text: Optional[str]) -> str:
    if fmt == "json":
        payload = json.dumps(rows, sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()
    return hashlib.sha256((csv_text or "").encode("utf-8")).hexdigest()


def _rows_to_csv(columns: List[dict], rows: List[dict]) -> str:
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    names = [c["name"] for c in columns]
    writer.writerow(names)
    for row in rows:
        cells = []
        for name in names:
            value = row.get(name)
            if value is None:
                cells.append("")
            elif value is True:
                cells.append("true")
            elif value is False:
                cells.append("false")
            else:
                cells.append(str(value))
        writer.writerow(cells)
    return buffer.getvalue()


def _export_manifest(export: TelemetryExport) -> dict:
    return {
        "export_id": export.export_id,
        "case_ref": export.case_ref,
        "query_text": export.query_text,
        "tables": list(export.tables),
        "row_count": export.row_count,
        "format": export.format,
        "digest_sha256": export.digest_sha256,
        "created_at_utc": export.created_at_utc,
        "label": export.label,
    }


def _verification_payload(record: ReplayVerification) -> dict:
    payload = {
        "verification_id": record.verification_id,
        "replay_id": record.replay_id,
        "case_ref": record.case_ref,
        "supplied_prefix": record.supplied_prefix,
        "computed_prefix": record.computed_prefix,
        "prefix_match": record.prefix_match,
        "supplied_loot_seed": record.supplied_loot_seed,
        "loot_seed_match": record.loot_seed_match,
        "authoritative_item_ids": list(record.authoritative_item_ids),
        "authoritative_roll_ids": list(record.authoritative_roll_ids),
        "claimed_item_id": record.claimed_item_id,
        "claim_supported": record.claim_supported,
        "verdict": record.verdict,
        "created_at_utc": record.created_at_utc,
    }
    if record.claim_evidence is not None:
        payload["claim_evidence"] = record.claim_evidence
    return payload


# --------------------------------------------------------------------------------------
# Environment
# --------------------------------------------------------------------------------------

class MatchSQLBench:
    """Read-only Aetherfall telemetry bench: SQL, pipelines, digest checks, exports."""

    def __init__(self, config: dict):
        base = _opening_config()
        if config:
            merged = dict(base)
            merged.update(config)
            self.config = MainModel(**merged)
        else:
            self.config = MainModel(**base)

    # -- internal execution --

    def _execute_job(self, payload: dict) -> dict:
        if payload.get("k") == "qjob":
            result = _execute_select(self.config, payload["sql"])
            return {
                "columns": result["columns"],
                "rows": result["rows"],
                "tables": result["tables"],
                "query_text": result["normalized_sql"],
            }
        result = self._run_pipeline(payload.get("t"), payload.get("st"))
        canonical = "PIPELINE " + json.dumps(result["plan"], sort_keys=True, separators=(",", ":"))
        return {
            "columns": result["columns"],
            "rows": result["rows"],
            "tables": [result["plan"]["source_table"]],
            "query_text": canonical,
        }

    def _run_pipeline(self, source_table, stages) -> dict:
        try:
            table = _resolve_table(source_table if isinstance(source_table, str) else "")
        except SQLError as exc:
            raise SQLError(exc.code, exc.message, "source_table")
        if not isinstance(stages, list):
            raise SQLError("INVALID_PIPELINE_STAGE", "stages must be an array of stage objects", "stages")
        rank = {"match": 0, "group": 1, "sort": 2, "limit": 3}
        seen = {"match": 0, "group": 0, "sort": 0, "limit": 0}
        last_rank = -1
        previous = None
        cleaned = []
        for stage in stages:
            if not isinstance(stage, dict):
                raise SQLError("INVALID_PIPELINE_STAGE", "Each stage must be an object", "stages")
            name = stage.get("stage")
            if not isinstance(name, str) or name not in rank:
                raise SQLError(
                    "INVALID_PIPELINE_STAGE",
                    "Unknown stage; allowed stages are match, group, sort and limit",
                    "stages",
                )
            level = rank[name]
            if level < last_rank:
                raise SQLError("PIPELINE_STAGE_ORDER", f"{name} stage cannot follow {previous} stage", "stages")
            if name != "match" and seen[name] >= 1:
                raise SQLError("PIPELINE_STAGE_ORDER", f"Only one {name} stage is allowed", "stages")
            seen[name] += 1
            last_rank = max(last_rank, level)
            previous = name
            cleaned.append((name, stage))

        rows = _table_rows(self.config, table)
        columns = [{"name": c["name"], "type": c["type"], "nullable": c["nullable"]} for c in COLUMN_SPECS[table]]
        field_types: Dict[str, str] = dict(COLUMN_TYPES[table])
        ctx = EvalContext(self.config, table)
        group_fields: List[str] = []
        grouped = False
        plan_stages: List[dict] = []
        total_before_limit = None

        for name, stage in cleaned:
            if name == "match":
                predicate = stage.get("predicate")
                if not isinstance(predicate, str):
                    raise SQLError("INVALID_PIPELINE_STAGE", "match stage requires a predicate string", "stages")
                try:
                    expr = _parse_predicate(predicate)
                except SQLError as exc:
                    raise SQLError("INVALID_PIPELINE_STAGE", f"Invalid match predicate: {exc.message}", "stages")
                _check_columns(expr, field_types)
                rows = [r for r in rows if _truthy(eval_expr(expr, r, None, ctx)) is True]
                plan_stages.append({"stage": "match", "predicate": predicate})
            elif name == "group":
                by = stage.get("by")
                aggregations = stage.get("aggregations")
                if not isinstance(by, list) or not 1 <= len(by) <= 3 or not all(isinstance(b, str) for b in by):
                    raise SQLError("INVALID_PIPELINE_STAGE", "group stage requires by with 1 to 3 field names", "stages")
                for field in by:
                    if field not in field_types:
                        raise SQLError(
                            "UNKNOWN_FIELD",
                            f"Unknown field '{field}'; available fields: " + ", ".join(field_types.keys()),
                            "stages",
                        )
                if not isinstance(aggregations, list) or not aggregations:
                    raise SQLError("INVALID_PIPELINE_STAGE", "group stage requires a non-empty aggregations array", "stages")
                specs = []
                for agg in aggregations:
                    if not isinstance(agg, dict):
                        raise SQLError("INVALID_AGGREGATION", "Each aggregation must be an object", "stages")
                    func = agg.get("function")
                    field = agg.get("field")
                    alias = agg.get("alias")
                    if func not in ("sum", "count", "count_distinct", "avg", "min", "max"):
                        raise SQLError(
                            "INVALID_AGGREGATION",
                            "function must be one of sum, count, count_distinct, avg, min, max",
                            "stages",
                        )
                    if not isinstance(alias, str) or not alias:
                        raise SQLError("INVALID_AGGREGATION", "Each aggregation needs an output alias", "stages")
                    if alias in by or alias in [s[2] for s in specs]:
                        raise SQLError("INVALID_AGGREGATION", f"Duplicate output alias '{alias}'", "stages")
                    if not (func == "count" and field == "*"):
                        if not isinstance(field, str) or field not in field_types:
                            raise SQLError(
                                "UNKNOWN_FIELD",
                                f"Unknown aggregation field {field!r}; available fields: " + ", ".join(field_types.keys()),
                                "stages",
                            )
                        if func in ("sum", "avg", "min", "max") and field_types[field] not in DECIMAL_SCALE and field_types[field] not in ("INTEGER", "BIGINT"):
                            raise SQLError("INVALID_AGGREGATION", f"{func} requires a numeric field; '{field}' is {field_types[field]}", "stages")
                    specs.append((func, field, alias))
                buckets: Dict[tuple, List[dict]] = {}
                key_order: List[tuple] = []
                for row in rows:
                    key = tuple(_canonical_type(row.get(f)) for f in by)
                    if key not in buckets:
                        buckets[key] = []
                        key_order.append(key)
                    buckets[key].append(row)
                new_rows: List[dict] = []
                for key in key_order:
                    members = buckets[key]
                    representative = members[0]
                    out = {f: representative.get(f) for f in by}
                    for func, field, alias in specs:
                        if field == "*":
                            values = [1 for _ in members]
                        else:
                            values = [m.get(field) for m in members]
                        non_null = [v for v in values if v is not None]
                        if func == "count":
                            out[alias] = len(members) if field == "*" else len(non_null)
                        elif func == "count_distinct":
                            distinct_keys: List[str] = []
                            for v in non_null:
                                marker = _canonical_type(v)
                                if marker not in distinct_keys:
                                    distinct_keys.append(marker)
                            out[alias] = len(distinct_keys)
                        elif func == "sum":
                            total = Decimal(0)
                            for v in non_null:
                                total += Decimal(str(v))
                            out[alias] = total if non_null else None
                        elif func == "avg":
                            if not non_null:
                                out[alias] = None
                            else:
                                total = Decimal(0)
                                for v in non_null:
                                    total += Decimal(str(v))
                                out[alias] = total / Decimal(len(non_null))
                        elif func == "min":
                            out[alias] = min(non_null, key=_sortable) if non_null else None
                        else:
                            out[alias] = max(non_null, key=_sortable) if non_null else None
                    new_rows.append(out)
                rows = new_rows
                grouped = True
                group_fields = list(by)
                rebuilt: Dict[str, str] = {}
                for field in by:
                    rebuilt[field] = field_types[field]
                for func, field, alias in specs:
                    if func in ("count", "count_distinct"):
                        rebuilt[alias] = "BIGINT"
                    elif func == "avg":
                        rebuilt[alias] = "DECIMAL(18,4)"
                    else:
                        rebuilt[alias] = field_types.get(field, "DECIMAL(18,2)")
                field_types = rebuilt
                columns = [{"name": k, "type": v, "nullable": True} for k, v in field_types.items()]
                plan_stages.append({
                    "stage": "group",
                    "by": list(by),
                    "aggregations": [{"function": f, "field": fld, "alias": a} for f, fld, a in specs],
                })
            elif name == "sort":
                keys = stage.get("keys")
                if not isinstance(keys, list) or not keys:
                    raise SQLError("INVALID_PIPELINE_STAGE", "sort stage requires a non-empty keys array", "stages")
                normalized = []
                for entry in keys:
                    if not isinstance(entry, dict):
                        raise SQLError("INVALID_PIPELINE_STAGE", "Each sort key must be an object", "stages")
                    field = entry.get("field")
                    direction = entry.get("direction", "asc")
                    if not isinstance(field, str) or field not in field_types:
                        raise SQLError(
                            "UNKNOWN_FIELD",
                            f"Unknown sort field {field!r}; available fields: " + ", ".join(field_types.keys()),
                            "stages",
                        )
                    if direction not in ("asc", "desc"):
                        raise SQLError("INVALID_PIPELINE_STAGE", "sort direction must be asc or desc", "stages")
                    normalized.append((field, direction))
                tiebreak_source = group_fields if grouped else [PRIMARY_KEYS[table]]
                already = [field for field, _ in normalized]
                full_keys = normalized + [(field, "asc") for field in tiebreak_source if field not in already]
                rows.sort(key=lambda r: tuple(_sortable(r.get(f)) for f in (group_fields if grouped else [PRIMARY_KEYS[table]])))
                for field, direction in reversed(full_keys):
                    rows.sort(key=lambda r, f=field: _sortable(r.get(f)), reverse=(direction == "desc"))
                plan_stages.append({"stage": "sort", "keys": [{"field": f, "direction": d} for f, d in full_keys]})
            else:
                count = stage.get("n")
                if isinstance(count, bool) or not isinstance(count, int) or not 1 <= count <= 1000:
                    raise SQLError("INVALID_PIPELINE_STAGE", "limit stage n must be an integer between 1 and 1000", "stages")
                total_before_limit = len(rows)
                rows = rows[:count]
                plan_stages.append({"stage": "limit", "n": count})

        if total_before_limit is None:
            total_before_limit = len(rows)
        if len(rows) > 1000:
            raise SQLError(
                "ROW_LIMIT_EXCEEDED",
                "Pipeline result exceeds 1000 rows; add a limit stage or narrow the pipeline",
                "stages",
            )
        output_rows = []
        for row in rows:
            output_rows.append({col["name"]: _cell_output(row.get(col["name"]), col["type"]) for col in columns})
        return {
            "plan": {"source_table": table, "stages": plan_stages},
            "columns": columns,
            "rows": output_rows,
            "row_count": len(output_rows),
            "total_rows": total_before_limit,
        }

    def _next_verification_id(self) -> str:
        sequence = self.config.verification_seq
        while True:
            sequence += 1
            candidate = f"VRF-{sequence:06d}"
            if candidate not in self.config.replay_verifications:
                self.config.verification_seq = sequence
                return candidate

    def _next_export_id(self) -> str:
        sequence = self.config.export_seq
        while True:
            sequence += 1
            candidate = f"EXP-{sequence:06d}"
            if candidate not in self.config.telemetry_exports:
                self.config.export_seq = sequence
                return candidate

    # -- discovery --

    @tool
    def list_telemetry_tables(self) -> dict:
        """List the frozen telemetry tables and their row counts.

        Args:
            None.

        Returns:
            Dict with snapshot_id and tables sorted by table_name, each {table_name, row_count},
            so the engineer can confirm the frozen snapshot before writing SQL or a pipeline.
        """
        tables = [{"table_name": name, "row_count": len(getattr(self.config, name))} for name in TABLE_NAMES]
        tables.sort(key=lambda entry: entry["table_name"])
        return {"snapshot_id": self.config.snapshot_id, "tables": tables}

    @tool
    def describe_telemetry_table(self, table_name: str) -> dict:
        """Describe one telemetry table's columns, SQL types, nullability and primary key.

        Args:
            table_name: One of matches, combat_replays, loot_rolls, economy_ledger,
                player_sessions.

        Returns:
            Dict with snapshot_id, table_name, row_count and columns in ordinal order, each
            {name, type, nullable, primary_key, is_utc_timestamp, enum_values}; an unknown table
            returns an UNKNOWN_TABLE error listing the valid tables.
        """
        if not isinstance(table_name, str):
            return _err("INVALID_ARGUMENT", "table_name must be a string", "table_name")
        name = table_name.strip().lower()
        if name not in TABLE_NAMES:
            return _err(
                "UNKNOWN_TABLE",
                f"Unknown table '{table_name}'; valid tables: " + ", ".join(TABLE_NAMES),
                "table_name",
            )
        columns = []
        for spec in COLUMN_SPECS[name]:
            columns.append({
                "name": spec["name"],
                "type": spec["type"],
                "nullable": spec["nullable"],
                "primary_key": spec["primary_key"],
                "is_utc_timestamp": spec["type"] == "TIMESTAMP",
                "enum_values": list(spec["enum_values"]) if spec["enum_values"] else None,
            })
        return {
            "snapshot_id": self.config.snapshot_id,
            "table_name": name,
            "row_count": len(getattr(self.config, name)),
            "columns": columns,
        }

    @tool
    def validate_telemetry_sql(self, sql: str) -> dict:
        """Parse and semantically check a telemetry SELECT without executing it.

        Args:
            sql: One SELECT statement over exactly one of the five telemetry tables, using the
                same grammar as execute_telemetry_sql. No rows are scanned here.

        Returns:
            Dict with valid, normalized_sql, selected_columns, referenced_tables, is_aggregating,
            has_group_by, has_having, has_order_by and applied_row_limit; syntax or semantic
            problems return a coded error envelope instead.
        """
        if not isinstance(sql, str):
            return _err("INVALID_ARGUMENT", "sql must be a string", "sql")
        try:
            parser = SQLParser(sql)
            stmt = parser.parse_statement()
            _validate_semantics(stmt, self.config)
        except SQLError as exc:
            return _err(exc.code, exc.message, exc.field, **exc.extra)
        table = stmt["table"]
        selected = []
        if any(item["star"] for item in stmt["items"]):
            for spec in COLUMN_SPECS[table]:
                selected.append({"name": spec["name"], "type": spec["type"]})
        else:
            for index, item in enumerate(stmt["items"]):
                selected.append({
                    "name": _output_name(item, index),
                    "type": _infer_output_type(item["expr"], table),
                })
        limit = stmt["limit"]
        applied = limit if (limit is not None and limit < 1000) else 100
        return {
            "valid": True,
            "normalized_sql": _normalize_sql(sql),
            "selected_columns": selected,
            "referenced_tables": [table],
            "is_aggregating": stmt["is_aggregating"],
            "has_group_by": bool(stmt["group_by"]),
            "has_having": stmt["having"] is not None,
            "has_order_by": bool(stmt["order_by"]),
            "applied_row_limit": applied,
        }

    # -- interrogation --

    @tool
    def execute_telemetry_sql(self, sql: str, max_rows: Optional[int] = None) -> dict:
        """Execute one deterministic read-only SELECT and return its first page.

        Args:
            sql: One SELECT statement over exactly one of the five telemetry tables. Clauses are
                SELECT, FROM, WHERE, GROUP BY, HAVING, ORDER BY and LIMIT/OFFSET or FETCH FIRST n
                ROWS ONLY; JOIN, UNION, subqueries and window functions are refused. Arithmetic
                uses exact Decimal, decimals return as quoted strings and ordering is fully
                tie-broken.
            max_rows: Page size for this response, 1-1000; default 100.

        Returns:
            Dict with snapshot_id, job_ref, columns, rows, row_count, total_rows_before_limit,
            has_more, next_cursor and statistics.rows_read; pass job_ref with next_cursor to
            fetch_query_cursor for later pages.
        """
        if not isinstance(sql, str):
            return _err("INVALID_ARGUMENT", "sql must be a string", "sql")
        page_size = 100
        if max_rows is not None:
            if isinstance(max_rows, bool) or not isinstance(max_rows, int):
                return _err("INVALID_ARGUMENT", "max_rows must be an integer between 1 and 1000", "max_rows")
            if max_rows < 1 or max_rows > 1000:
                return _err("INVALID_ARGUMENT", "max_rows must be between 1 and 1000", "max_rows")
            page_size = max_rows
        try:
            result = _execute_select(self.config, sql)
        except SQLError as exc:
            return _err(exc.code, exc.message, exc.field, **exc.extra)
        rows = result["rows"]
        total = len(rows)
        page = rows[:page_size]
        payload = {"k": "qjob", "sql": result["normalized_sql"], "snap": self.config.snapshot_id}
        has_more = total > len(page)
        next_cursor = None
        if has_more:
            next_cursor = _encode_cursor(_job_binding(payload), len(page), self.config.snapshot_id)
        return {
            "snapshot_id": self.config.snapshot_id,
            "job_ref": _encode_job(payload),
            "columns": result["columns"],
            "rows": page,
            "row_count": len(page),
            "total_rows_before_limit": total,
            "has_more": has_more,
            "next_cursor": next_cursor,
            "statistics": {"rows_read": result["rows_read"]},
        }

    @tool
    def fetch_query_cursor(self, job_ref: str, cursor: str, page_size: Optional[int] = None) -> dict:
        """Continue a prior result from its opaque next_cursor without skipping or duplicating rows.

        Args:
            job_ref: The job_ref returned by execute_telemetry_sql or run_aggregation_pipeline.
            cursor: A next_cursor returned by execute_telemetry_sql or fetch_query_cursor.
            page_size: Rows to return on this page, 1-500; default 100.

        Returns:
            Dict with snapshot_id, columns, rows, row_count, total_rows_before_limit, has_more and
            next_cursor. An exhausted cursor returns an empty page with has_more false, not an error.
        """
        if not isinstance(job_ref, str):
            return _err("INVALID_CURSOR", "job_ref must be a reference from a prior call", "job_ref")
        if not isinstance(cursor, str):
            return _err("INVALID_CURSOR", "cursor must be an opaque QCUR- token from a prior call", "cursor")
        size = 100
        if page_size is not None:
            if isinstance(page_size, bool) or not isinstance(page_size, int):
                return _err("INVALID_ARGUMENT", "page_size must be an integer between 1 and 500", "page_size")
            if page_size < 1 or page_size > 500:
                return _err("INVALID_ARGUMENT", "page_size must be between 1 and 500", "page_size")
            size = page_size
        try:
            payload = _decode_job(job_ref)
        except (ValueError, binascii.Error, json.JSONDecodeError):
            return _err("INVALID_CURSOR", "job_ref is not a reference returned by a telemetry query or pipeline", "job_ref")
        try:
            token = _decode_cursor(cursor)
        except (ValueError, binascii.Error, json.JSONDecodeError):
            return _err("INVALID_CURSOR", "cursor is malformed or was edited", "cursor")
        if token.get("b") != _job_binding(payload):
            return _err("INVALID_CURSOR", "cursor does not bind to this job_ref", "cursor")
        if token.get("s") != self.config.snapshot_id:
            return _err("INVALID_CURSOR", "cursor was issued against a different telemetry snapshot", "cursor")
        try:
            result = self._execute_job(payload)
        except SQLError as exc:
            field = exc.field if exc.field in ("sql", "stages", "source_table") else "job_ref"
            return _err(exc.code, exc.message, field, **exc.extra)
        rows = result["rows"]
        total = len(rows)
        offset = token["o"]
        page = rows[offset:offset + size]
        next_offset = offset + len(page)
        has_more = next_offset < total
        next_cursor = None
        if has_more:
            next_cursor = _encode_cursor(_job_binding(payload), next_offset, self.config.snapshot_id)
        return {
            "snapshot_id": self.config.snapshot_id,
            "columns": result["columns"],
            "rows": page,
            "row_count": len(page),
            "total_rows_before_limit": total,
            "has_more": has_more,
            "next_cursor": next_cursor,
            "statistics": {"rows_read": total},
        }

    @tool
    def run_aggregation_pipeline(
        self,
        source_table: str,
        stages: List[Dict[str, Union[str, int, List[str], List[Dict[str, str]]]]],
    ) -> dict:
        """Run a staged match/group/sort/limit aggregation over one telemetry table.

        Args:
            source_table: One of matches, combat_replays, loot_rolls, economy_ledger,
                player_sessions.
            stages: Ordered stage objects. match {stage, predicate} uses the WHERE grammar;
                group {stage, by:[1-3 fields], aggregations:[{function, field, alias}]} with
                function in sum, count, count_distinct, avg, min or max; sort {stage,
                keys:[{field, direction}]}; limit {stage, n} with n 1-1000. Matches precede one
                group, then one sort, then one limit.

        Returns:
            Dict with snapshot_id, job_ref, plan, columns, rows, row_count and total_rows; the
            job_ref can be paged or exported. Out-of-order stages return a coded error.
        """
        if not isinstance(source_table, str):
            return _err("INVALID_ARGUMENT", "source_table must be a string", "source_table")
        if not isinstance(stages, list):
            return _err("INVALID_PIPELINE_STAGE", "stages must be an array of stage objects", "stages")
        try:
            result = self._run_pipeline(source_table, stages)
        except SQLError as exc:
            return _err(exc.code, exc.message, exc.field, **exc.extra)
        payload = {
            "k": "pjob",
            "t": result["plan"]["source_table"],
            "st": stages,
            "snap": self.config.snapshot_id,
        }
        return {
            "snapshot_id": self.config.snapshot_id,
            "job_ref": _encode_job(payload),
            "plan": result["plan"],
            "columns": result["columns"],
            "rows": result["rows"],
            "row_count": result["row_count"],
            "total_rows": result["total_rows"],
        }

    # -- verification --

    @tool
    def verify_combat_replay_hash(
        self,
        replay_id: str,
        expected_prefix: Optional[str] = None,
        loot_seed: Optional[int] = None,
        claimed_item_id: Optional[str] = None,
        case_ref: Optional[str] = None,
    ) -> dict:
        """Recompute a replay's tick-chain prefix and loot rolls, then record a citable verification.

        Args:
            replay_id: Replay to verify, e.g. RPL-55201.
            expected_prefix: Optional 12-hex tick-chain prefix to compare; the stored prefix is
                used when omitted.
            loot_seed: Optional non-negative loot seed to re-derive the roll sequence; the stored
                seed is used when omitted.
            claimed_item_id: Optional player-claimed item tested against the authoritative rolls.
            case_ref: Optional downstream case reference stored on the verification.

        Returns:
            Dict with verification_id, supplied and computed prefix, prefix_match, loot seed
            comparison, authoritative_item_ids, authoritative_roll_ids, claimed_item_id,
            claim_supported, claim_evidence, verdict and created_at_utc. Nothing is minted.
        """
        if not isinstance(replay_id, str):
            return _err("INVALID_ARGUMENT", "replay_id must be a string", "replay_id")
        replay = self.config.combat_replays.get(replay_id)
        if replay is None:
            known = ", ".join(sorted(self.config.combat_replays.keys())) or "none"
            return _err("NOT_FOUND", f"No replay {replay_id}; known replays: {known}", "replay_id")
        if expected_prefix is not None:
            if (
                not isinstance(expected_prefix, str)
                or len(expected_prefix) != 12
                or any(c not in "0123456789abcdefABCDEF" for c in expected_prefix)
            ):
                return _err(
                    "INVALID_HASH_FORMAT",
                    "expected_prefix must be exactly 12 hexadecimal characters",
                    "expected_prefix",
                )
        if loot_seed is not None:
            if isinstance(loot_seed, bool) or not isinstance(loot_seed, int) or loot_seed < 0:
                return _err("INVALID_ARGUMENT", "loot_seed must be a non-negative integer", "loot_seed")
        if claimed_item_id is not None and not isinstance(claimed_item_id, str):
            return _err("INVALID_ARGUMENT", "claimed_item_id must be a string", "claimed_item_id")
        if case_ref is not None and not isinstance(case_ref, str):
            return _err("INVALID_ARGUMENT", "case_ref must be a string", "case_ref")
        supplied_prefix = expected_prefix if expected_prefix is not None else replay.tick_chain_sha256_prefix
        supplied_seed = loot_seed if loot_seed is not None else replay.loot_seed
        natural_key = (replay_id, supplied_prefix.lower(), supplied_seed, claimed_item_id, case_ref)
        for existing in self.config.replay_verifications.values():
            existing_key = (
                existing.replay_id,
                existing.supplied_prefix.lower(),
                existing.supplied_loot_seed,
                existing.claimed_item_id,
                existing.case_ref,
            )
            if existing_key == natural_key:
                return _verification_payload(existing)
        computed_prefix = _compute_tick_chain_prefix(replay)
        prefix_match = bool(computed_prefix) and computed_prefix == supplied_prefix.lower()
        stored_rolls = sorted(
            [roll for roll in self.config.loot_rolls.values() if roll.replay_id == replay.replay_id],
            key=lambda roll: (roll.tick_index, roll.roll_seq, roll.roll_id),
        )
        derived = _derive_seeded_rolls(supplied_seed, [roll.roll_seq for roll in stored_rolls])
        loot_seed_match = True
        for roll in stored_rolls:
            info = derived.get(roll.roll_seq)
            if info is None or info["derived_item_id"] != roll.item_id:
                loot_seed_match = False
                break
        verdict = "verified" if (prefix_match and loot_seed_match) else "mismatch"
        authoritative_item_ids: List[str] = []
        for roll in stored_rolls:
            if roll.item_id not in authoritative_item_ids:
                authoritative_item_ids.append(roll.item_id)
        authoritative_roll_ids = [roll.roll_id for roll in stored_rolls]
        claim_supported = None
        evidence = None
        if claimed_item_id is not None:
            band = next((entry for entry in LOOT_TABLE if entry[1] == claimed_item_id), None)
            rolled = claimed_item_id in authoritative_item_ids
            reference = next((roll for roll in stored_rolls if roll.source_entity_id == "BOSS-SOLARIS-09"), None)
            if reference is None and stored_rolls:
                reference = stored_rolls[0]
            evidence = {
                "drop_rate": band[3] if band else None,
                "shard_value": band[6] if band else None,
                "rolled": rolled,
                "actual_roll": None if reference is None else {
                    "roll_id": reference.roll_id,
                    "item_id": reference.item_id,
                    "rarity": reference.rarity,
                    "roll_value": reference.roll_value,
                },
            }
            if verdict == "verified":
                claim_supported = rolled
        verification_id = self._next_verification_id()
        record = ReplayVerification(
            verification_id=verification_id,
            replay_id=replay_id,
            case_ref=case_ref,
            supplied_prefix=supplied_prefix,
            computed_prefix=computed_prefix,
            prefix_match=prefix_match,
            supplied_loot_seed=supplied_seed,
            loot_seed_match=loot_seed_match,
            authoritative_item_ids=authoritative_item_ids,
            authoritative_roll_ids=authoritative_roll_ids,
            claimed_item_id=claimed_item_id,
            claim_supported=claim_supported,
            claim_evidence=evidence,
            verdict=verdict,
            created_at_utc=self.config.current_time,
        )
        self.config.replay_verifications[verification_id] = record
        return _verification_payload(record)

    @tool
    def get_replay_verification(
        self,
        verification_id: Optional[str] = None,
        replay_id: Optional[str] = None,
        case_ref: Optional[str] = None,
    ) -> dict:
        """Read a persisted replay verification by ID or list the verifications of a replay.

        Args:
            verification_id: Optional exact verification ID such as VRF-000001.
            replay_id: Optional replay whose verifications should be listed, e.g. RPL-55201.
            case_ref: Optional case filter applied to the listing, e.g. DSP-2026-8812.

        Returns:
            Dict with verifications (each full frozen record), latest_verification_id and
            row_count; verified and mismatch records stay readable and are never edited.
        """
        if verification_id is None and replay_id is None:
            return _err("INVALID_ARGUMENT", "Provide verification_id or replay_id", "replay_id")
        if case_ref is not None and not isinstance(case_ref, str):
            return _err("INVALID_ARGUMENT", "case_ref must be a string", "case_ref")
        if verification_id is not None:
            if not isinstance(verification_id, str):
                return _err("INVALID_ARGUMENT", "verification_id must be a string", "verification_id")
            record = self.config.replay_verifications.get(verification_id)
            if record is None:
                return _err("NOT_FOUND", f"No verification {verification_id}", "verification_id")
            return {
                "verifications": [_verification_payload(record)],
                "latest_verification_id": record.verification_id,
                "row_count": 1,
            }
        if not isinstance(replay_id, str):
            return _err("INVALID_ARGUMENT", "replay_id must be a string", "replay_id")
        found = [record for record in self.config.replay_verifications.values() if record.replay_id == replay_id]
        if case_ref is not None:
            found = [record for record in found if record.case_ref == case_ref]
        if not found:
            return _err("NOT_FOUND", f"No verification exists for replay {replay_id}", "replay_id")
        found.sort(key=lambda record: (record.created_at_utc, record.verification_id))
        return {
            "verifications": [_verification_payload(record) for record in found],
            "latest_verification_id": found[-1].verification_id,
            "row_count": len(found),
        }

    # -- record reads --

    @tool
    def get_match(self, match_id: str) -> dict:
        """Resolve a match ID to its participants, rating deltas, disconnect facts and replay ID.

        Args:
            match_id: Match to resolve, e.g. MCH-2026-55201.

        Returns:
            The match record with season, queue type, server cluster, window, tick counts, both
            players' rating before/after and deltas, disconnect facts, replay_id and status.
        """
        if not isinstance(match_id, str):
            return _err("INVALID_ARGUMENT", "match_id must be a string", "match_id")
        match = self.config.matches.get(match_id)
        if match is None:
            return _err("NOT_FOUND", f"No match {match_id}", "match_id")
        return match.model_dump()

    @tool
    def get_combat_replay(self, replay_id: Optional[str] = None, match_id: Optional[str] = None) -> dict:
        """Resolve a replay ID or match ID to the replay header, tick-chain prefix and loot seed.

        Args:
            replay_id: Optional replay ID, e.g. RPL-55201.
            match_id: Optional match ID whose replay should be resolved, e.g. MCH-2026-55201.

        Returns:
            The replay header with cluster, build, tick rate and tick window, chain algorithm and
            12-hex tick-chain prefix, loot_seed, loot_seed_scheme and recorded_at_utc.
        """
        if (replay_id is None) == (match_id is None):
            return _err("INVALID_ARGUMENT", "Provide exactly one of replay_id or match_id", "replay_id")
        if replay_id is not None:
            if not isinstance(replay_id, str):
                return _err("INVALID_ARGUMENT", "replay_id must be a string", "replay_id")
            replay = self.config.combat_replays.get(replay_id)
            if replay is None:
                return _err("NOT_FOUND", f"No replay {replay_id}", "replay_id")
        else:
            if not isinstance(match_id, str):
                return _err("INVALID_ARGUMENT", "match_id must be a string", "match_id")
            match = self.config.matches.get(match_id)
            if match is None:
                return _err("NOT_FOUND", f"No match {match_id}", "match_id")
            replay = self.config.combat_replays.get(match.replay_id)
            if replay is None:
                return _err("NOT_FOUND", f"No replay {match.replay_id} for match {match_id}", "match_id")
        payload = replay.model_dump()
        payload.pop("tick_chain_sha256", None)
        return payload

    @tool
    def list_loot_rolls(
        self,
        replay_id: Optional[str] = None,
        match_id: Optional[str] = None,
        source_entity_id: Optional[str] = None,
        looter_player_id: Optional[str] = None,
    ) -> dict:
        """List a replay's authoritative loot rolls so an item claim can be confirmed or shown absent.

        Args:
            replay_id: Optional replay ID, e.g. RPL-55201.
            match_id: Optional match ID resolved to its replay, e.g. MCH-2026-55201.
            source_entity_id: Optional dropping entity filter, e.g. BOSS-SOLARIS-09.
            looter_player_id: Optional looter filter, e.g. PLY-9041.

        Returns:
            Dict with replay_id, rolls ordered by tick_index then roll_seq then roll_id (each with
            rarity, roll_value, item, drop_rate, shard_value, grant flags and its rarity band) and
            row_count; a filter matching nothing returns an empty list, not an error.
        """
        if (replay_id is None) == (match_id is None):
            return _err("INVALID_ARGUMENT", "Provide exactly one of replay_id or match_id", "replay_id")
        if replay_id is not None:
            if not isinstance(replay_id, str):
                return _err("INVALID_ARGUMENT", "replay_id must be a string", "replay_id")
            if replay_id not in self.config.combat_replays:
                return _err("NOT_FOUND", f"No replay {replay_id}", "replay_id")
            target = replay_id
        else:
            if not isinstance(match_id, str):
                return _err("INVALID_ARGUMENT", "match_id must be a string", "match_id")
            match = self.config.matches.get(match_id)
            if match is None:
                return _err("NOT_FOUND", f"No match {match_id}", "match_id")
            if match.replay_id not in self.config.combat_replays:
                return _err("NOT_FOUND", f"No replay {match.replay_id} for match {match_id}", "match_id")
            target = match.replay_id
        rolls = [roll for roll in self.config.loot_rolls.values() if roll.replay_id == target]
        if source_entity_id is not None:
            rolls = [roll for roll in rolls if roll.source_entity_id == source_entity_id]
        if looter_player_id is not None:
            rolls = [roll for roll in rolls if roll.looter_player_id == looter_player_id]
        rolls.sort(key=lambda roll: (roll.tick_index, roll.roll_seq, roll.roll_id))
        payloads = []
        for roll in rolls:
            payload = roll.model_dump()
            low, high = "0.0000", "1.0000"
            for entry in LOOT_TABLE:
                if entry[1] == roll.item_id:
                    low, high = entry[4], entry[5]
            payload["rarity_band"] = {"low": low, "high": high, "low_inclusive": True, "high_inclusive": False}
            payloads.append(payload)
        return {"replay_id": target, "rolls": payloads, "row_count": len(payloads)}

    @tool
    def get_player_session(
        self,
        session_id: Optional[str] = None,
        player_id: Optional[str] = None,
        match_id: Optional[str] = None,
        from_utc: Optional[str] = None,
        to_utc: Optional[str] = None,
    ) -> dict:
        """Read recorded client-session telemetry: disconnect reason, jitter, edge loss, heartbeat.

        Args:
            session_id: Optional exact session ID, e.g. SESS-9041.
            player_id: Optional player whose sessions should be listed, e.g. PLY-9041.
            match_id: Optional match filter, e.g. MCH-2026-55201.
            from_utc: Optional inclusive lower bound on connected_at_utc, ISO-8601 UTC.
            to_utc: Optional inclusive upper bound on connected_at_utc, ISO-8601 UTC.

        Returns:
            Dict with sessions ordered by connected_at_utc then session_id (each with relay,
            build, disconnect reason, client jitter, server-edge loss percent and anti-cheat
            heartbeat) and row_count.
        """
        if session_id is not None:
            if not isinstance(session_id, str):
                return _err("INVALID_ARGUMENT", "session_id must be a string", "session_id")
            session = self.config.player_sessions.get(session_id)
            if session is None:
                return _err("NOT_FOUND", f"No session {session_id}", "session_id")
            return {"sessions": [session.model_dump()], "row_count": 1}
        if player_id is None:
            return _err("INVALID_ARGUMENT", "Provide session_id or player_id", "player_id")
        if not isinstance(player_id, str):
            return _err("INVALID_ARGUMENT", "player_id must be a string", "player_id")
        sessions = [session for session in self.config.player_sessions.values() if session.player_id == player_id]
        if match_id is not None:
            sessions = [session for session in sessions if session.match_id == match_id]
        if from_utc is not None:
            sessions = [session for session in sessions if session.connected_at_utc >= from_utc]
        if to_utc is not None:
            sessions = [session for session in sessions if session.connected_at_utc <= to_utc]
        sessions.sort(key=lambda session: (session.connected_at_utc, session.session_id))
        return {"sessions": [session.model_dump() for session in sessions], "row_count": len(sessions)}

    # -- export --

    @tool
    def export_telemetry_snapshot(
        self,
        case_ref: str,
        sql: Optional[str] = None,
        job_ref: Optional[str] = None,
        format: Literal["json", "csv"] = "json",
        label: Optional[str] = None,
    ) -> dict:
        """Freeze a query or pipeline result into an immutable, digest-addressed snapshot.

        Args:
            case_ref: Downstream case reference cited with the snapshot, e.g. DSP-2026-8812.
            sql: Optional SELECT to export; mutually exclusive with job_ref.
            job_ref: Optional job_ref from execute_telemetry_sql or run_aggregation_pipeline.
            format: json or csv; default json.
            label: Optional human label stored on first creation.

        Returns:
            The export manifest with export_id, case_ref, query_text, tables, row_count, format,
            digest_sha256, created_at_utc, label and idempotent_replay; an identical re-export
            returns the original export and digest unchanged.
        """
        if not isinstance(case_ref, str):
            return _err("INVALID_ARGUMENT", "case_ref must be a string", "case_ref")
        if (sql is None) == (job_ref is None):
            return _err("INVALID_ARGUMENT", "Provide exactly one of sql or job_ref", "sql")
        fmt = format if isinstance(format, str) else ""
        if fmt not in ("json", "csv"):
            return _err("INVALID_ARGUMENT", "format must be json or csv", "format")
        if label is not None and not isinstance(label, str):
            return _err("INVALID_ARGUMENT", "label must be a string", "label")
        try:
            if sql is not None:
                if not isinstance(sql, str):
                    return _err("INVALID_ARGUMENT", "sql must be a string", "sql")
                result = _execute_select(self.config, sql)
                resolved = {
                    "columns": result["columns"],
                    "rows": result["rows"],
                    "tables": result["tables"],
                    "query_text": result["normalized_sql"],
                }
            else:
                if not isinstance(job_ref, str):
                    return _err("INVALID_ARGUMENT", "job_ref must be a string", "job_ref")
                try:
                    payload = _decode_job(job_ref)
                except (ValueError, binascii.Error, json.JSONDecodeError):
                    return _err(
                        "NOT_FOUND",
                        "job_ref was not returned by a telemetry query or pipeline",
                        "job_ref",
                    )
                resolved = self._execute_job(payload)
        except SQLError as exc:
            field = exc.field if exc.field in ("sql", "stages", "source_table") else "sql"
            return _err(exc.code, exc.message, field, **exc.extra)
        rows = resolved["rows"]
        if len(rows) > 10000:
            return _err(
                "ROW_LIMIT_EXCEEDED",
                "Export result exceeds 10000 rows; narrow the query or add LIMIT",
                "sql",
            )
        csv_text = _rows_to_csv(resolved["columns"], rows) if fmt == "csv" else None
        digest = _snapshot_digest(rows, fmt, csv_text)
        for existing in self.config.telemetry_exports.values():
            if (
                existing.case_ref == case_ref
                and existing.query_text == resolved["query_text"]
                and existing.format == fmt
            ):
                manifest = _export_manifest(existing)
                manifest["idempotent_replay"] = True
                return manifest
        export_id = self._next_export_id()
        record = TelemetryExport(
            export_id=export_id,
            case_ref=case_ref,
            query_text=resolved["query_text"],
            tables=list(resolved["tables"]),
            row_count=len(rows),
            format=fmt,
            digest_sha256=digest,
            created_at_utc=self.config.current_time,
            label=label,
            rows=rows,
            csv_text=csv_text,
        )
        self.config.telemetry_exports[export_id] = record
        manifest = _export_manifest(record)
        manifest["idempotent_replay"] = False
        return manifest

    @tool
    def list_telemetry_snapshots(
        self,
        case_ref: Optional[str] = None,
        format: Optional[Literal["json", "csv"]] = None,
        limit: Optional[int] = None,
    ) -> dict:
        """List frozen telemetry snapshots newest-first, optionally filtered by case or format.

        Args:
            case_ref: Optional case filter, e.g. DSP-2026-8812.
            format: Optional json or csv filter.
            limit: Maximum manifests to return, 1-100; default 20.

        Returns:
            Dict with snapshots (manifests ordered by created_at_utc then export_id, newest first)
            and total_count, the number of matching snapshots before the limit.
        """
        if format is not None and format not in ("json", "csv"):
            return _err("INVALID_ARGUMENT", "format must be json or csv", "format")
        size = 20
        if limit is not None:
            if isinstance(limit, bool) or not isinstance(limit, int):
                return _err("INVALID_ARGUMENT", "limit must be an integer between 1 and 100", "limit")
            if limit < 1 or limit > 100:
                return _err("INVALID_ARGUMENT", "limit must be between 1 and 100", "limit")
            size = limit
        snapshots = list(self.config.telemetry_exports.values())
        if case_ref is not None:
            snapshots = [export for export in snapshots if export.case_ref == case_ref]
        if format is not None:
            snapshots = [export for export in snapshots if export.format == format]
        snapshots.sort(key=lambda export: (export.created_at_utc, export.export_id), reverse=True)
        total = len(snapshots)
        return {"snapshots": [_export_manifest(export) for export in snapshots[:size]], "total_count": total}

    @tool
    def get_telemetry_snapshot(self, export_id: str) -> dict:
        """Read a frozen snapshot's manifest, rows and digest check for downstream citation.

        Args:
            export_id: Snapshot to read, e.g. EXP-000001.

        Returns:
            The manifest fields plus rows in stored order, csv_text when the snapshot is csv and
            digest_match, a boolean recomputed from the stored rows.
        """
        if not isinstance(export_id, str):
            return _err("INVALID_ARGUMENT", "export_id must be a string", "export_id")
        export = self.config.telemetry_exports.get(export_id)
        if export is None:
            return _err("NOT_FOUND", f"No export {export_id}", "export_id")
        payload = _export_manifest(export)
        payload["rows"] = [dict(row) for row in export.rows]
        payload["csv_text"] = export.csv_text
        payload["digest_match"] = _snapshot_digest(export.rows, export.format, export.csv_text) == export.digest_sha256
        return payload


# --------------------------------------------------------------------------------------
# Authoring hook and runtime advance hook
# --------------------------------------------------------------------------------------

def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance authoring of the telemetry fixture."""
    if mode != "seed":
        for table in TABLE_NAMES:
            if before.get(table) is not None and before.get(table) != after.get(table):
                raise ValueError(
                    f"/{table}: the telemetry fixture is immutable; only Seed may extend it and no tool rewrites it"
                )
    matches = after.get("matches") or {}
    replays = after.get("combat_replays") or {}
    rolls = after.get("loot_rolls") or {}
    ledger = after.get("economy_ledger") or {}
    sessions = after.get("player_sessions") or {}

    for match_id, match in matches.items():
        replay_id = match.get("replay_id")
        if replay_id not in replays:
            raise ValueError(
                f"matches/{match_id}/replay_id: {replay_id!r} is not in combat_replays; seed the replay "
                f"header first (known replays: {', '.join(sorted(replays.keys())) or 'none'})"
            )
        expected_after = (match.get("loser_mmr_before") or 0) + (match.get("loser_mmr_delta") or 0)
        if match.get("loser_mmr_after") != expected_after:
            raise ValueError(
                f"matches/{match_id}/loser_mmr_after: {match.get('loser_mmr_after')!r} must equal "
                f"loser_mmr_before + loser_mmr_delta = {expected_after}; rating changes are recorded, not recomputed"
            )
        if (match.get("winner_mmr_delta") or 0) != -(match.get("loser_mmr_delta") or 0):
            raise ValueError(
                f"matches/{match_id}/winner_mmr_delta: {match.get('winner_mmr_delta')!r} must be the zero-sum "
                f"negation of loser_mmr_delta {match.get('loser_mmr_delta')!r}"
            )

    for replay_id, replay in replays.items():
        if replay.get("match_id") not in matches:
            raise ValueError(f"combat_replays/{replay_id}/match_id: {replay.get('match_id')!r} is not in matches")
        full = str(replay.get("tick_chain_sha256") or "")
        prefix = str(replay.get("tick_chain_sha256_prefix") or "")
        if len(full) != 64 or full[:12] != prefix.lower():
            raise ValueError(
                f"combat_replays/{replay_id}/tick_chain_sha256: must be 64 lowercase hex characters beginning "
                f"with tick_chain_sha256_prefix {prefix!r}"
            )
        if replay.get("last_tick_index") != (replay.get("first_tick_index") or 0) + (replay.get("tick_count") or 0) - 1:
            raise ValueError(
                f"combat_replays/{replay_id}/last_tick_index: must equal first_tick_index + tick_count - 1"
            )

    for roll_id, roll in rolls.items():
        replay = replays.get(roll.get("replay_id"))
        if replay is None:
            raise ValueError(f"loot_rolls/{roll_id}/replay_id: {roll.get('replay_id')!r} is not in combat_replays")
        if roll.get("match_id") != replay.get("match_id"):
            raise ValueError(
                f"loot_rolls/{roll_id}/match_id: {roll.get('match_id')!r} must equal its replay match_id "
                f"{replay.get('match_id')!r}"
            )
        try:
            band = _band_for(Decimal(str(roll.get("roll_value"))))
        except (InvalidOperation, ValueError):
            raise ValueError(
                f"loot_rolls/{roll_id}/roll_value: {roll.get('roll_value')!r} is not a decimal roll value in [0,1)"
            )
        if band["item_id"] != roll.get("item_id") or band["rarity"] != roll.get("rarity"):
            raise ValueError(
                f"loot_rolls/{roll_id}/item_id: roll_value {roll.get('roll_value')} falls in the "
                f"{band['rarity']} band and must be {band['item_id']}, not {roll.get('item_id')!r}"
            )
        if roll.get("seed_used") != replay.get("loot_seed"):
            raise ValueError(
                f"loot_rolls/{roll_id}/seed_used: {roll.get('seed_used')!r} must equal the replay loot_seed "
                f"{replay.get('loot_seed')!r}"
            )

    bug_total = Decimal("0")
    bug_players: List[str] = []
    for entry_id, entry in ledger.items():
        try:
            amount = Decimal(str(entry.get("amount")))
        except (InvalidOperation, ValueError):
            raise ValueError(f"economy_ledger/{entry_id}/amount: {entry.get('amount')!r} is not a decimal")
        if amount < 0:
            raise ValueError(
                f"economy_ledger/{entry_id}/amount: {entry.get('amount')!r} must be non-negative; "
                f"direction carries the sign"
            )
        if entry.get("bug_tag") == "BUG-ECON-71":
            if (
                entry.get("currency") != "Gold"
                or entry.get("direction") != "faucet"
                or entry.get("source_type") != "dungeon_currency_exploit"
            ):
                raise ValueError(
                    f"economy_ledger/{entry_id}: BUG-ECON-71 rows must be Gold faucets with source_type "
                    f"dungeon_currency_exploit"
                )
            bug_total += amount
            if entry.get("player_id") not in bug_players:
                bug_players.append(entry.get("player_id"))
    if bug_total != Decimal("420000.00") or sorted(bug_players) != ["PLY-6601", "PLY-6602", "PLY-6603"]:
        raise ValueError(
            "economy_ledger/bug_tag: BUG-ECON-71 must stay the PLY-6601, PLY-6602 and PLY-6603 Gold faucet "
            f"rows totalling 420000.00; found players {sorted(bug_players)} totalling {bug_total}"
        )

    for session_id, session in sessions.items():
        match_id = session.get("match_id")
        if match_id is not None and match_id not in matches:
            raise ValueError(f"player_sessions/{session_id}/match_id: {match_id!r} is not in matches")


def advance(state: dict, new_time: str) -> dict:
    """Advance the bench clock only; telemetry tables, verifications and exports never change."""
    updated = json.loads(json.dumps(state))
    updated["current_time"] = new_time
    return updated


TOOL_CLASS = MatchSQLBench

