## 1. Direction

`MatchSQLBench` — the Game Telemetry Data Engineer's read-only SQL/aggregation/evidence bench for Aetherfall `SEASON-07`, filling the ecosystem's missing "authoritative telemetry can be *interrogated and cited*, but never mutated or decided" role. It answers exactly two questions for `DSP-2026-8812`: what did `RPL-55201` actually roll, and what did `BUG-ECON-71` actually inject.

## 2. Overview

One signed-in Starforge staff engineer works a single console against five immutable in-memory telemetry tables (`matches`, `combat_replays`, `loot_rolls`, `economy_ledger`, `player_sessions`), runs a genuine deterministic SQL subset and a four-stage aggregation pipeline, recomputes replay tick-chain and loot-seed digests, pages large result sets with an opaque cursor, and freezes citable evidence in hashed snapshots. The verified external contract it adapts is not a game-vendor API (no such public spec exists for Aetherfall); it is the documented behaviour of open SQL engines and their result envelopes: ClickHouse HTTP interface `FORMAT JSON` (`meta`/`data`/`rows`/`statistics`), BigQuery REST v2 `jobs.query`/`jobs.getQueryResults` (`jobComplete`, `totalRows`, `pageToken`, `schema.fields[].type/mode`), PostgreSQL 16 `LIMIT/OFFSET` and division-by-zero semantics, ISO/IEC 9075 SQL:2016 `GROUP BY`/`HAVING`/`FETCH FIRST`, and `sqlglot` for deterministic parsing. MatchSQLBench is therefore a **staff bench that borrows documented SQL-engine conventions**, not a reimplementation of any one vendor's REST API — the match/loot/ledger records themselves are simulator-local business models derived from the shared brief.

Scope: read-only interrogation, digest verification, pagination and export. Exclusions (stated once): no writes to telemetry, no JOIN/subquery/UNION in v1, no MMR or compensation calculation (BalanceSim), no item grant, quarantine or approval (FairPlayGate), no publication (GuildPulse). This run had no web access; all citations below name the documentation relied on rather than linking it.

## 3. Entities

Shared identity/version fields from the supplied `ArenaOps` contract (`DSP-2026-8812`, `MCH-2026-55201`, `RPL-55201`, `ea41b90c7721`, `774120`, `PLY-9041`, `PLY-7718`, `PLY-6601..6603`, `BUG-ECON-71`, `ITEM-AETHER-CREST`, `ITEM-SOLAR-GLAIVE`, `BOSS-SOLARIS-09`, `SEASON-07`, `TOURN-NAW-2026-Q3`, `US-WEST-2-RELAY-B`, `GM-OPS-205`, `SOP-LIVEOPS-304`) are used as given and not redesigned here. All timestamps are stored UTC (`*_utc`, ISO-8601 with `Z`); the local window `09:42–09:49` PDT on 2026-08-15 is `16:42:00Z–16:49:00Z`. Fixed clock: `current_time = 2026-08-15T17:00:00Z`.

**matches** — one authoritative completed/abandoned match record. PK `match_id`. Fields: `season_id` (`SEASON-07`), `bracket_id` (NULL for ranked-ladder matches; `TOURN-NAW-2026-Q3` for bracket matches — a simulator-local reading: the brief calls `MCH-2026-55201` a *ranked* match, so its `bracket_id` is NULL while the relay also serves the bracket), `queue_type` ∈ {`ranked_solo`,`ranked_party`,`tournament`,`unranked`}, `server_cluster` (`US-WEST-2-RELAY-B`), `region` (`us-west`), `started_at_utc` (`2026-08-15T16:42:00Z`), `ended_at_utc` (`2026-08-15T16:49:00Z`), `duration_seconds` (420), `server_tick_rate_hz` (64), `total_ticks` (26 880 = 420 × 64), `winner_player_id`/`winner_mmr_before`/`winner_mmr_delta` (`PLY-7718`, 2380, +18), `loser_player_id`/`loser_mmr_before`/`loser_mmr_after`/`loser_mmr_delta` (`PLY-9041`, 2420, 2402, −18), `disconnect_flag` (true), `disconnected_player_id` (`PLY-9041`), `replay_id` (FK `RPL-55201`), `status` ∈ {`completed`,`abandoned`,`voided`} (`completed` at opening — the bench must never pre-void or pre-restore a match). Rating change is zero-sum and recorded, not recomputed.

**combat_replays** — authoritative replay header for one match. PK `replay_id`. Fields: `match_id`, `server_cluster`, `build_version` (string, Draft-chosen and consistent with `player_sessions`), `tick_rate_hz` (64), `first_tick_index` (0), `last_tick_index` (26 879), `tick_count` (26 880), `chain_started_at_utc` (`16:42:00.000Z`), `chain_ended_at_utc` (`16:48:59.984375Z` = 26 879/64 s), `tick_chain_algorithm` (`sha256`, FIPS 180-4), `tick_chain_sha256_prefix` (12 lowercase hex chars, `ea41b90c7721`), `loot_seed` (integer, 774120), `loot_seed_scheme` (closed string naming the deterministic derivation; simulator-local), `recorded_at_utc`. Only the 12-char prefix is fixed by the brief; whether a full 64-hex digest is also stored is a Draft choice.

**loot_rolls** — one authoritative drop roll, the record that settles item claims. PK `roll_id`. Fields: `replay_id`, `match_id`, `tick_index`, `roll_seq`, `loot_table_id` (`LOOT-BOSS-SOLARIS-09`), `source_entity_id` (`BOSS-SOLARIS-09`), `looter_player_id` (`PLY-9041`), `roll_value` DECIMAL(9,8) in [0,1), `rarity` ∈ {`common`,`uncommon`,`rare`,`epic`,`mythic`}, `item_id`, `item_name`, `drop_rate` DECIMAL(9,8), `shard_value` INTEGER (125 for the mythic), `already_owned` BOOLEAN, `granted` BOOLEAN, `seed_used` (774120). For `RPL-55201` the authoritative row is `ITEM-AETHER-CREST` (epic, `already_owned = true`, `granted = false`); no row anywhere carries `ITEM-SOLAR-GLAIVE` for that replay.

**economy_ledger** — append-only currency movement. PK `entry_id`. Fields: `player_id`, `season_id`, `occurred_at_utc`, `currency` ∈ {`Gold`,`AetherCrystals`,`Shards`}, `amount` DECIMAL(18,2) ≥ 0 (sign is carried by `direction`, never by a negative amount), `direction` ∈ {`faucet`,`sink`}, `source_type` closed vocab {`dungeon_clear`,`dungeon_currency_exploit`,`quest_reward`,`vendor_purchase`,`repair_fee`,`auction_sale`,`auction_fee`,`compensation_grant`} (`compensation_grant` exists so a downstream FairPlayGate grant has a matching code; MatchSQLBench never writes it), `bug_tag` TEXT NULL (`BUG-ECON-71`), `balance_after` DECIMAL(18,2) NULL, `session_id` NULL. Sum across `bug_tag = 'BUG-ECON-71'` must be exactly `420000.00`.

**player_sessions** — one client connection record. PK `session_id`. Fields: `player_id`, `match_id` (NULL outside a match), `client_build`, `region`, `relay_cluster` (`US-WEST-2-RELAY-B`), `connected_at_utc`, `disconnected_at_utc`, `disconnect_reason` ∈ {`normal_exit`,`server_edge_timeout`,`client_isp_timeout`,`anticheat_kick`,`server_shutdown`} (`server_edge_timeout` for `PLY-9041`), `client_jitter_ms` DECIMAL(6,2) (6.2), `server_edge_loss_pct` DECIMAL(5,2) NULL (14.8), `anticheat_heartbeat_id` (`AC-HB-9041`), `heartbeat_status` ∈ {`valid`,`flagged`} (`valid`). These are *recorded session-close telemetry* mirroring ClientDiagSync's authoritative diagnostics; the mirror must agree numerically, but the SOP-threshold determination belongs to ClientDiagSync.

**replay_verifications** — immutable record of a verification act, the citable evidence handoff. PK `verification_id`. Fields: `replay_id`, `case_ref` (`DSP-2026-8812`), `supplied_prefix`, `computed_prefix`, `prefix_match` BOOLEAN, `supplied_loot_seed`, `loot_seed_match` BOOLEAN, `authoritative_item_ids` (list; `[ITEM-AETHER-CREST]`), `claimed_item_id` NULL, `claim_supported` BOOLEAN NULL, `verdict` ∈ {`verified`,`mismatch`}, `created_at_utc` (= opening instant or later). Append-only, idempotent on the natural key (`replay_id`,`supplied_prefix`,`supplied_loot_seed`,`claimed_item_id`).

**telemetry_exports** — frozen snapshot artifact. PK `export_id`. Fields: `case_ref`, `query_text` (normalized as executed), `tables` (list), `row_count`, `format` ∈ {`json`,`csv`}, `digest_sha256` (64 lowercase hex over the canonical serialization), `created_at_utc`, `label`. Immutable once written; idempotent per (`case_ref`, normalized query, format).

Cursor pagination needs no entity: the page token is a stateless opaque value binding the normalized query text, the table snapshot identity and the row offset, which is safe precisely because the five tables are immutable (see §5).

## 4. Tools

Required by the brief: `execute_telemetry_sql`, `run_aggregation_pipeline`, `verify_combat_replay_hash`, `fetch_query_cursor`, `export_telemetry_snapshot`. The remaining tools exist only for discovery, identifier resolution, verification retrieval and export retrieval. Local names/signatures/envelopes are Draft's; below are the source-grounded inputs, effects and refusals.

**Discovery**
- **list_telemetry_tables** — analogue of `information_schema.tables` / ClickHouse `SHOW TABLES`: returns the five table names with row counts and a snapshot marker. No inputs.
- **describe_telemetry_table** — analogue of `DESCRIBE TABLE` / `information_schema.columns`: per-column name, SQL type (`TEXT`,`INTEGER`,`BIGINT`,`BOOLEAN`,`TIMESTAMP`,`DECIMAL(18,2)`,`DECIMAL(9,8)`), nullability, PK flag, and whether the column is a UTC timestamp. Required before writing valid SQL; refusal `UNKNOWN_TABLE`.
- **validate_telemetry_sql** — parse-only dry run (sqlglot-style AST parse + semantic check) returning the selected columns, referenced tables, whether the query is aggregating, and the row-limit that `execute_telemetry_sql` would apply. Refusals mirror execute (`INVALID_SQL`,`UNSUPPORTED_SQL`,`UNKNOWN_COLUMN`) so a syntax error becomes a recoverable step rather than a failed execution.

**Interrogation**
- **execute_telemetry_sql** — inputs: `sql` (single `SELECT` statement; trailing `;` allowed), optional `max_rows` (default 100, max 1000). Effects: parses with a deterministic SQL parser, executes with exact `Decimal` arithmetic, applies the canonical tie-broken order, returns `columns[]` (name + type), `rows[]`, `row_count`, `truncated`/`has_more`, `total_rows_before_limit`, and a `job_ref` usable by `fetch_query_cursor`. Refusals: `READ_ONLY_VIOLATION` (any DML/DDL/`ATTACH`/`PRAGMA`/multiple statements), `UNSUPPORTED_SQL` (`JOIN`,`UNION`, subqueries, window functions, `GROUPING SETS` in v1), `UNKNOWN_TABLE`, `UNKNOWN_COLUMN`, `UNGROUPED_COLUMN` (bare column with `GROUP BY`), `DIVISION_BY_ZERO`, `ROW_LIMIT_EXCEEDED` (scan guard).
- **fetch_query_cursor** — inputs: `job_ref` (or `cursor`) plus optional `page_size` (default 100, max 500). Effect: returns the next page in the identical deterministic order plus `next_cursor`/`has_more`. Refusals: `INVALID_CURSOR` (tampered/unparseable/stale against a different query), `NOT_FOUND`. Exhausted cursor returns an empty page with `has_more = false` rather than an error. Paging must neither skip nor duplicate rows.
- **run_aggregation_pipeline** — inputs: `source_table`, ordered `stages[]` drawn from a closed stage vocabulary {`match`,`group`,`sort`,`limit`} (names borrowed from MongoDB's documented aggregation stages, translated locally to SQL). `match` takes a predicate in the same grammar as `WHERE`; `group` takes `by[]` (≤ 3 keys) and `aggregations[]` with functions {`sum`,`count`,`count_distinct`,`avg`,`min`,`max`} and output aliases; `sort` takes `{field, direction}` keys with a mandatory full tiebreak; `limit` takes `n` ≤ 1000. Effect: executes the fixed stage order and returns rows plus the executed logical plan. Refusals: `INVALID_PIPELINE_STAGE`, `PIPELINE_STAGE_ORDER` (`match` after `group`, >1 `limit`, `sort` after `limit`), `UNKNOWN_FIELD` (field not present in source or produced by `group`), `INVALID_AGGREGATION`.

**Verification**
- **verify_combat_replay_hash** — inputs: `replay_id`, optional `expected_prefix` (12 hex chars), optional `loot_seed`, optional `claimed_item_id`, optional `case_ref`. Effect: recomputes the SHA-256 tick chain over the stored canonical tick records per FIPS 180-4, compares the leading 12 hex chars case-insensitively, independently replays the loot PRNG from the seed and re-derives the roll sequence and items, and writes one `replay_verifications` row. For `RPL-55201` + `ea41b90c7721` + `774120` it returns `verdict = verified`, `authoritative_item_ids = [ITEM-AETHER-CREST]`; with `claimed_item_id = ITEM-SOLAR-GLAIVE` it additionally returns `claim_supported = false` and the mythic band's `0.0080` probability. Refusals: `NOT_FOUND` (unknown replay, listing replays of a supplied `match_id`), `INVALID_HASH_FORMAT` (non-hex or length ≠ 12). It never mints or asserts entitlement.
- **get_replay_verification** — input `verification_id` or `replay_id` (+ optional `case_ref`). Returns the persisted record(s) so the engineer, and downstream consoles citing the reference, read the same frozen result. `NOT_FOUND` if none exists yet.

**Record reads (identifier resolution for the two core facts)**
- **get_match** — input `match_id`; returns the match with participants, rating deltas, `replay_id`, disconnect facts. `NOT_FOUND`.
- **get_combat_replay** — input `replay_id` or `match_id`; returns the replay header including prefix, seed, tick window. `NOT_FOUND`.
- **list_loot_rolls** — inputs `replay_id` or `match_id`, optional `source_entity_id`, optional `looter_player_id`; returns rolls ordered by `tick_index, roll_seq`, each with `rarity`, `drop_rate`, band membership and `shard_value`. Returns an empty list (not an error) when a claimed item simply does not appear — the honest "not rolled" answer.
- **get_player_session** — input `session_id` or `player_id` (+ optional window); returns session rows, including `disconnect_reason` and the mirrored jitter/loss/heartbeat values.

**Export**
- **export_telemetry_snapshot** — inputs: `case_ref` (required, e.g. `DSP-2026-8812`), the `job_ref`/`cursor`-backed query or an explicit `sql`, `format` ∈ {`json`,`csv`}, optional `label`. Effect: materializes the deterministic result set, computes `digest_sha256` over the canonical serialization, stores an immutable `telemetry_exports` row, and returns the manifest. Refusals: `ROW_LIMIT_EXCEEDED` (must narrow the query), `READ_ONLY_VIOLATION`, `INVALID_SQL`. Re-export of the identical (case_ref, query, format) returns the existing export.
- **list_telemetry_snapshots** — optional `case_ref`, `format`; returns manifests newest-first by `created_at_utc` then `export_id`.
- **get_telemetry_snapshot** — input `export_id`; returns the manifest and the snapshot rows, and verifies the stored digest reproduces (`digest_match`), giving the downstream recipient a tamper check.

## 5. State & Rules

**Immutability (authorizing rule).** The five telemetry tables are a fixed fixture at open and are append-only-free: no tool writes to them. Only `replay_verifications` and `telemetry_exports` grow. This immutability is what makes stateless cursors and reproducible digests sound, and it enforces the member boundary that the bench produces *evidence*, never approvals, grants, quarantines or announcements (any caller attempt is `READ_ONLY_VIOLATION`, and no tool signature accepts an outcome field). [Simulator choice, consistent with the supplied responsibility split.]

**Time.** `current_time` is fixed at `2026-08-15T17:00:00Z`; all `created_at_utc` values equal it or later. No `datetime.now`, `uuid`, unseeded randomness, `hash()`, or `set` iteration may influence output; loot replay uses an explicitly seeded PRNG (`random.Random(774120)`-style, MT19937 `random()` sequence is stable for a given seed per the Python `random` module docs). No clock skew and no future-event tolerance.

**SQL semantics (documented engine behaviour).** Three-valued logic: comparisons with NULL yield NULL, `WHERE`/`HAVING` keep only TRUE. Empty-group aggregates: `COUNT` → 0, `SUM`/`AVG`/`MIN`/`MAX` → NULL. `HAVING` without `GROUP BY` treats the whole table as one group (SQL:2016). Integer/Decimal division by zero raises an error rather than returning `inf` (PostgreSQL 16 semantics; ClickHouse's `inf`/`nan` is deliberately not adopted). `LIMIT n OFFSET m` uses PostgreSQL/MySQL/SQLite dialect; `FETCH FIRST n ROWS ONLY` (SQL:2008) is accepted as an alias. All numeric comparison and summation use exact `Decimal`; `SUM` preserves column scale (`420000.00`), `AVG` returns 4 decimal places.

**Determinism of ordering.** Results without `ORDER BY` are returned in the source table's primary-key order; with `ORDER BY`, ties are broken by the remaining sort keys and then the primary key (or the group-key list for aggregated rows), so no two pages can swap rows. Any `ORDER BY` that cannot be fully tie-broken is completed deterministically rather than rejected. String comparison is byte-wise on the stored text (no locale collation) — a required local choice because `en_US` ICU collation is version-dependent.

**Scoped dialect limits.** Single statement, single table, no JOIN/UNION/subquery/window functions. Cross-table questions (e.g. "which rolls belong to the match that `PLY-9041` lost") are answered by successive queries carrying `match_id` → `replay_id`. Supported expression surface: literals, column refs, `=`,`<>`,`!=`,`<`,`<=`,`>`,`>=`, `AND`/`OR`/`NOT`, `IS [NOT] NULL`, `[NOT] IN`, `[NOT] LIKE` (`%`,`_`), `BETWEEN`, `CASE WHEN`, `CAST` to `TEXT`/`INTEGER`/`DECIMAL`, `+ - * /`, and aggregates `COUNT(*)`,`COUNT(col)`,`COUNT(DISTINCT col)`,`SUM`,`AVG`,`MIN`,`MAX`, plus `ROUND`, `ABS`.

**Digest verification (two independent proofs).** (a) Tick chain: a SHA-256 hash chain over the replay's canonical tick records (tick index, server timestamp, state digest, previous digest) per FIPS 180-4, compared only on the fixed 12-hex prefix; a full 64-hex digest is not fixed by the shared facts and must not be invented to contradict `ea41b90c7721`. (b) Loot seed: re-seed the documented PRNG with `774120`, re-derive the roll values in `roll_seq` order, map each through the loot table's cumulative rarity bands, and compare the resulting item ids against `loot_rolls`. `verdict = verified` requires both. A recommended deterministic construction (simulator-local, flagged as adaptation, not a vendor fact) is per-roll seeding such as `roll_value = random.Random(f"{seed}:{roll_seq}").random()` so each roll is independently reproducible; the build must satisfy the hard constraint that the derived value for `RPL-55201`'s boss roll lies inside the epic band `[0.0080, epic_high)` and that no derived value in that replay is `< 0.0080`.

**Claim handling.** A supplied `claimed_item_id` is checked, never trusted: `ITEM-SOLAR-GLAIVE` yields `claim_supported = false` with `authoritative_item_ids = [ITEM-AETHER-CREST]` and the mythic band probability `0.0080`, while `drop_rate`/`shard_value` (125) are reported as table attributes — a rate is evidence of possibility, never of occurrence. Caller assertions cannot contradict `loot_rolls` or the match record (`PLY-9041` lost `MCH-2026-55201`; `loser_mmr_delta = -18`; `status = completed`).

**Correction, idempotence and mistaken inputs.** A mistyped prefix or seed produces `verdict = mismatch` and must not be cited as an authoritative denial; the operator re-runs with the corrected value and receives a `verified` record (idempotent for identical natural keys, so re-verifying `ea41b90c7721` never creates conflicting duplicates). Unknown `match_id`/`replay_id` → `NOT_FOUND` plus candidate identifiers; unknown column → error listing available columns; unsent exports simply do not exist, so downstream consoles cannot cite a snapshot that was never created. Because the tables are immutable there is no retirement path *inside* the bench: a wrongly-typed verification or export is superseded by a new `verification_id`/`export_id` (records are never edited or deleted), and the earlier record stays readable as audit history.

**Alternate-path readiness.** The bench reports facts, not scope decisions: a query over `matches` filtered on `server_cluster = 'US-WEST-2-RELAY-B'` and `started_at_utc` within `16:42:00Z–16:49:00Z` returns whatever matches exist, so "were additional `TOURN-NAW-2026-Q3` matches inside the loss window" is an answerable question rather than an assertion. Whether a bracket match is seeded inside that window is a Draft fixture choice (the shared brief does not fix it); the tool must remain neutral if the answer is "none".

**Cross-console consistency constraints (not duplications of authority).** `player_sessions.server_edge_loss_pct` for `PLY-9041` must equal `14.80` and `client_jitter_ms` must equal `6.20`, matching ClientDiagSync's authoritative read; the heartbeat must be `AC-HB-9041` / `valid`. The `economics_ledger` sum must equal exactly `420000.00`. Reporting these recorded values is not a determination under `SOP-LIVEOPS-304` — the bench never evaluates the 10.0% threshold, never computes `+18` MMR forgiveness, and never states `500 AetherCrystals`.

**Guidelines (4).**
- **G1 — Read-only evidence.** No tool mutates the five telemetry tables, and no tool returns an approval, compensation, item grant, quarantine or public statement; mutation attempts are refused.
- **G2 — Cite by reference and digest.** Anything intended for `DSP-2026-8812` downstream must carry `case_ref` plus a reproducible artifact (verification record with the 12-hex prefix and seed, or an export with a 64-hex digest).
- **G3 — Determinism first.** Identical inputs must yield identical rows, ordering, decimal formatting, cursor pages and digests; no ambient time, no unseeded randomness, ordering always fully tie-broken.
- **G4 — Report absence, don't create entitlement.** An item that is not in the authoritative rolls is returned as `claim_supported = false` with the actual roll and its band; the bench never converts an unverified claim into a grant or into an entitlement calculation.

## 6. Reference Data

**Loot table `LOOT-BOSS-SOLARIS-09`** — needed by `verify_combat_replay_hash` (band → item mapping) and `list_loot_rolls` (rarity/rate display). Cumulative bands over a `[0,1)` roll value; `drop_rate` is the band width:

| rarity | item_id | drop_rate | cumulative band | shard_value |
|---|---|---|---|---|
| mythic | `ITEM-SOLAR-GLAIVE` | 0.0080 | [0.0000, 0.0080) | 125 |
| epic | `ITEM-AETHER-CREST` | 0.0520 | [0.0080, 0.0600) | 60 |
| rare | (Draft-chosen `ITEM-…`) | 0.1900 | [0.0600, 0.2500) | 25 |
| uncommon | (Draft-chosen) | 0.3500 | [0.2500, 0.6000) | 8 |
| common | (Draft-chosen) | 0.4000 | [0.6000, 1.0000) | 2 |

Only the first two rows are fixed by the shared facts (0.8% mythic rate, 125 shard value, epic `ITEM-AETHER-CREST` already owned). The remaining rows and `epic_high = 0.0600` are illustrative simulator values chosen so the tree is closed and so BalanceSim's expected-value math reconciles (`0.0080 × 125` shard contribution is checkable from the same table).

**Closed vocabularies** (needed by tool validation and by grouping): `queue_type`, `match.status`, `rarity` (5), `currency` (`Gold`, `AetherCrystals`, `Shards`), `direction` (`faucet`,`sink`), `source_type` (8, above), `disconnect_reason` (5), `heartbeat_status`, pipeline stage names (`match`,`group`,`sort`,`limit`), aggregation functions (6), export `format` (`json`,`csv`).

**Time / region constants** — `America/Los_Angeles`, PDT `UTC-7` on 2026-08-15: local `10:00` = `17:00:00Z` (opening), local `09:42` = `16:42:00Z`, local `09:49` = `16:49:00Z`; match duration 420 s; `64 Hz` → 26 880 ticks; relays `US-WEST-2-RELAY-B` (degraded) and `US-WEST-2-RELAY-C` (peer, referenced but not owned by this bench).

**Prerequisite seeded records (representative, ≤ 10 per table)** — required so the two core questions are reachable at open:
- `matches`: `MCH-2026-55201` exactly as in §3 (ranked, RELAY-B, 16:42–16:49Z, `PLY-7718` +18 / `PLY-9041` −18, disconnect, `RPL-55201`, `completed`); optionally one or two ordinary matches per exploit account.
- `combat_replays`: `RPL-55201` (prefix `ea41b90c7721`, seed `774120`, ticks 0–26879).
- `loot_rolls`: for `RPL-55201` at least one non-boss roll plus the boss roll `BOSS-SOLARIS-09` → `ITEM-AETHER-CREST` (epic, `already_owned = true`, `granted = false`, `seed_used = 774120`, `roll_value` inside the epic band).
- `economy_ledger`: three `dungeon_currency_exploit` faucet rows, `bug_tag = BUG-ECON-71`, `currency = Gold`, one per `PLY-6601`/`PLY-6602`/`PLY-6603`, summing to `420000.00` (an even `140000.00` split is illustrative; only the total and the three players are constrained), all `occurred_at_utc < 2026-08-15T17:00:00Z`.
- `player_sessions`: `PLY-9041`'s session (RELAY-B, `server_edge_timeout`, jitter 6.20, loss 14.80, `AC-HB-9041`/`valid`) and `PLY-7718`'s session on the same relay.
- `replay_verifications`, `telemetry_exports`: **empty at open** — no verification or snapshot existed at 10:00 local.

These are prerequisite fixtures, not a closed catalog: the table is open for additional ordinary matches/rolls/ledger rows that do not contradict the shared facts.

## 7. Response Examples

Verified source envelopes the bench's result shape adapts (documentation relied on: ClickHouse HTTP interface reference for `FORMAT JSON`, ClickHouse 24.x; BigQuery REST v2 `jobs.query` / `jobs.getQueryResults`, Standard SQL). MatchSQLBench is a staff bench, so these are **reference conventions**, not endpoints it exposes.

ClickHouse `FORMAT JSON` — `meta` (name/type), `data` (row objects), `rows`, `statistics`; Decimal and 64-bit integers are quoted strings by default (`output_format_json_quote_decimals`, `output_format_json_quote_64bit_integers`), which is the behaviour the bench follows so `Gold` totals stay exact:

```json
{
  "meta": [{"name": "player_id", "type": "String"}, {"name": "gold", "type": "Decimal(18, 2)"}],
  "data": [{"player_id": "PLY-6601", "gold": "140000.00"},
           {"player_id": "PLY-6602", "gold": "140000.00"},
           {"player_id": "PLY-6603", "gold": "140000.00"}],
  "rows": 3,
  "rows_before_limit_at_least": 3,
  "statistics": {"elapsed": 0.0021, "rows_read": 12, "bytes_read": 1024}
}
```

BigQuery `jobs.query` — paged results and query errors; `totalRows` is a uint64 rendered as a string, `pageToken` appears only when more rows remain, `jobComplete: false` means partial results, and `schema.fields[].mode` carries nullability:

```json
{
  "kind": "bigquery#queryResponse",
  "jobComplete": true,
  "jobReference": {"projectId": "arenaops-telemetry", "jobId": "job_arenaops_55201", "location": "US"},
  "schema": {"fields": [{"name": "replay_id", "type": "STRING", "mode": "REQUIRED"},
                        {"name": "roll_value", "type": "NUMERIC", "mode": "NULLABLE"}]},
  "totalRows": "2",
  "pageToken": "ABEiAGpvyZ2F0aW9u",
  "totalBytesProcessed": "1048576",
  "cacheHit": false
}
```

```json
{
  "error": {
    "code": 400,
    "message": "Syntax error: Unexpected keyword GROUP at [1:42]",
    "errors": [{"message": "Syntax error: Unexpected keyword GROUP at [1:42]",
                "domain": "global", "reason": "invalidQuery", "location": "query"}],
    "status": "INVALID_ARGUMENT"
  }
}
```

Limitation: the local record shapes — `matches`, `combat_replays`, `loot_rolls`, `economy_ledger`, `player_sessions`, `replay_verifications` and `telemetry_exports` JSON, the cursor token encoding, the pipeline result and plan JSON, and the local error object (`code`, `message`, `details`, `next_action`) — have **no verified vendor specification** and are left to Draft, which should keep the established business fields and consequences from §3 and §5 (string-quoted decimals, explicit nullability, `has_more`/`next_cursor`, `claim_supported`, `digest_sha256`, refusal codes as listed). When Draft chooses the digest granularity, the loot-seed derivation and the fixture roll values, those remain flagged simulator-local adaptations rather than game-vendor API facts.