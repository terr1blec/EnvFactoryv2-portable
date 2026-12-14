# ClientDiagSync — Research Handoff (ArenaOps, `gaming`)

## 1. Direction

ClientDiagSync is the network reliability engineer’s dual-plane client/edge diagnostic console for Aetherfall live operations. It fills the gap between raw match telemetry and integrity/economy decisions by producing a citable, time-scoped network verdict and an auditable relay reroute/drain state, without granting MMR, items, compensation or quarantine.

## 2. Overview

At `2026-08-15T17:00:00Z` (`10:00` PDT, `America/Los_Angeles`), the operator opens escalated dispute `DSP-2026-8812` for `PLY-9041` and match `MCH-2026-55201` against `PLY-7718`, covering the closed incident window `09:42–09:49` local (`16:42:00Z–16:49:00Z`). The core workflow is: retrieve the local diagnostic case; read the recorded client probe and route snapshot for `PLY-9041`; verify anti-cheat heartbeat `AC-HB-9041`; inspect `US-WEST-2-RELAY-B` and peer `US-WEST-2-RELAY-C`; reconcile client-side and server-edge evidence into a versioned verdict; then reroute live traffic from B to C and drain B. The pinned result is `14.8%` server-edge packet loss on B, `6.2 ms` normal client ISP-hop jitter, and a window-valid heartbeat, which yields `server_edge_degradation` and `threshold_met=true` under `SOP-LIVEOPS-304`’s `10.0%` threshold.

No public API specification exists for Starforge Interactive, Aetherfall, or its internal relay-control plane; there is no OpenAPI/Swagger contract, SDK, or public GitHub repository for this console. The operations below are therefore simulator-local adaptations of a live-ops network console. Public standards and industry documentation inform only metric and diagnostic semantics: TWAMP for two-way active packet-loss/delay/delay-variation measurement [RFC 5357], RTP-style interarrival jitter [RFC 3550 §6.4.1], IP packet-delay-variation and packet-loss-ratio definitions [ITU-T Y.1541], and Steam Datagram Relay/client-to-relay quality reporting as an industry analog [Steamworks Documentation: Steam Datagram Relay; `ISteamNetworkingSockets::GetConnectionRealTimeStatus`; `ISteamNetworkingUtils::GetRelayNetworkStatus`]. None of those sources defines Starforge’s endpoints, `SOP-LIVEOPS-304`, or a gaming packet-loss remedy.

Scope is one signed-in network reliability engineer and one console. Player clients, relays, probes, heartbeats, reconciliations and network changes are records the operator acts on. The console owns network evidence and relay change state only. It does not verify replay hashes, inspect loot rolls, calculate MMR, grant AetherCrystals, mint items, quarantine accounts, or publish community copy. The shared `+18 MMR` / `500 AetherCrystals` remedy and the `ITEM-SOLAR-GLAIVE` claim are downstream context, not ClientDiagSync outputs. The MatchSQLBench replay hash `ea41b90c7721` is also not accepted or returned here.

## 3. Entities

### 3.1 `DiagnosticCase`

Purpose: local network-diagnostic projection of an escalated dispute or additional affected match. It is not the authoritative dispute record owned by integrity or community systems; it stores only the network scope and evidence links.

Fields:
- `case_id: str` — `DSP-2026-8812`.
- `season_id: str` — `SEASON-07`.
- `player_id: str` — `PLY-9041`.
- `opponent_player_id: str | None` — `PLY-7718`.
- `match_id: str` — `MCH-2026-55201`.
- `incident_window_start: datetime` — `2026-08-15T16:42:00Z`.
- `incident_window_end: datetime` — `2026-08-15T16:49:00Z`; half-open `[start, end)`.
- `reported_relay_id: str` — `US-WEST-2-RELAY-B`.
- `status: enum[open, reconciled, network_change_applied]`.
- `current_reconciliation_id: str | None` — `null` at opening.
- `created_at: datetime`.

Relationships: one case to many `NetworkReconciliation` versions and many `NetworkChange` records; only one reconciliation is `current` per case/subject/window.

### 3.2 `ClientConnection`

Purpose: a player’s game-network connection record, used to tie client-side evidence to a match and relay. Despite the name, this is not an authentication session.

Fields:
- `connection_id: str`.
- `player_id: str`.
- `handle: str | None` — `@ValkyrieNine` for `PLY-9041`.
- `match_id: str`.
- `client_build: str`.
- `region: str` — e.g. `NA-WEST`.
- `home_relay_id: str`.
- `assigned_relay_id: str` — B for both dispute connections at incident.
- `state: enum[connected, disconnected, reconnecting]`.
- `connected_at: datetime`.
- `disconnected_at: datetime | None` — set for `PLY-9041` at the end of the incident window; `null` for active `PLY-7718`.
- `last_seen_at: datetime`.
- `vpn_detected: bool`.
- `route_snapshot: RouteSnapshot` — most recent captured path for this connection.

Nested `RouteSnapshot`:
- `snapshot_id: str`.
- `captured_at: datetime`.
- `path_type: enum[direct, vpn, relay]`.
- `selected_relay_id: str`.
- `vpn_exit_asn: int | None` — `null` for direct/ISP paths.
- `is_pseudonymized: bool` — always `true`; no raw player IPs.
- `hops: list[RouteHop]`.

Nested `RouteHop`:
- `hop_index: int`.
- `asn: int | None`.
- `role: enum[client_lan, isp_access, isp_backbone, transit, edge_ingress, relay]`.
- `rtt_ms: float`.
- `jitter_ms: float`.
- `loss_pct: float` — percentage points, `0–100`.

`inspect_client_route_table` returns this client-observed path, not a BGP RIB. The ISP-access hop for `PLY-9041` carries the pinned `6.2 ms` jitter.

### 3.3 `ClientProbe`

Purpose: recorded or live client-path jitter/loss evidence for a specific window.

Fields:
- `probe_id: str`.
- `player_id`, `connection_id`, `match_id`, `relay_id`: strings.
- `window_start`, `window_end`: datetimes.
- `evidence_kind: enum[recorded, live]` — the `09:42–09:49` case evidence is `recorded`; a probe at/after `17:00:00Z` cannot be substituted for the historical window.
- `sample_interval_ms: int` — local default `1000`.
- `sample_count: int` — `420` for the seven-minute window at 1 Hz.
- `coverage_pct: float` — `100.0` for the case window.
- `mean_jitter_ms: float` — `6.2`; scope is the client ISP-access hop, not server-edge loss.
- `p50_rtt_ms`, `p95_rtt_ms`, `p99_rtt_ms`: floats.
- `client_path_loss_pct: float` — local fixture value `0.4`; must remain below the local normal-path boundary.
- `jitter_scope: str` — e.g. `isp_access_hop`.
- `samples: list[ProbeSample] | omitted` — summary responses omit samples by default; sample pages use a cursor.
- `created_at: datetime`.

The `64 Hz` authoritative server tick is a MatchSQLBench/replay concept; it is not the probe sample rate and must not be used to derive packet loss.

### 3.4 `AntiCheatHeartbeat`

Purpose: client anti-cheat attestation record. No public anti-cheat heartbeat specification is adopted; this is a simulator-local proprietary-client attestation, not a vendor API.

Fields:
- `heartbeat_id: str` — `AC-HB-9041`.
- `player_id`, `connection_id`, `match_id`: strings.
- `client_build: str`.
- `sequence: int`.
- `issued_at`, `received_at`: datetimes.
- `coverage_start`, `coverage_end`: datetimes.
- `attestation_status: enum[valid, invalid, missing]` — recorded attestation.
- `window_status: enum[valid, invalid, missing, stale]` — validity scoped to a requested window.
- `current_status: enum[valid, invalid, missing, stale]` — status at `current_time`; at opening, the incident-window attestation is `valid` but the current heartbeat is `stale`.
- `tamper_flags: list[str]` — empty list, not `null`.
- `clock_skew_ms: int` — no tolerance is implied; no clock skew is to be invented.

A valid heartbeat rules out an anti-cheat attestation failure for that window; it does not prove network quality or fair play.

### 3.5 `EdgeRelay`

Purpose: authoritative local state for a game edge relay and its historical health snapshots.

Fields:
- `relay_id: str` — `US-WEST-2-RELAY-B` or `US-WEST-2-RELAY-C`.
- `display_name: str`.
- `region: str` — `US-WEST-2`.
- `pop: str` — `SEA`.
- `status: enum[healthy, degraded, draining, drained, offline]`.
- `capacity_connections: int`.
- `active_connections: int`.
- `utilization_pct: float`.
- `accepting_new_connections: bool`.
- `peer_relay_ids: list[str]`.
- `active_change_id: str | None`.
- `health_snapshots: list[RelayHealthSnapshot]` — immutable evidence; the latest snapshot is not a rewrite of earlier ones.

Nested `RelayHealthSnapshot`:
- `health_id: str`.
- `relay_id: str`.
- `captured_at: datetime`.
- `observed_window_start`, `observed_window_end`: datetimes.
- `status: enum[healthy, degraded, draining, drained, offline]`.
- `loss_pct: float` — server-edge packet-loss percentage points.
- `p95_rtt_ms`, `jitter_ms`: floats.
- `active_connections: int`.
- `status_basis: enum[window_aggregate, operator_action, recovery_probe]`.
- `freshness: enum[fresh, stale]` — derived at `current_time`.

At opening, B is `degraded` with `loss_pct=14.8` for the `16:42–16:49Z` window; C is `healthy`. B’s last sample is old at `17:00Z`, so `freshness=stale` and `status=degraded` may coexist. A stale degraded status can support a precautionary reroute; it can never support a recovery/healthy declaration.

### 3.6 `NetworkReconciliation`

Purpose: immutable, versioned dual-plane evidence result. It is decision support, not an approval.

Fields:
- `reconciliation_id: str`.
- `version: int` — starts at `1`; increments on correction.
- `case_id`, `player_id`, `match_id`, `relay_id`: strings.
- `window_start`, `window_end`: datetimes; exact case window for case-linked reconciliations.
- `client_probe_id`, `heartbeat_id`, `route_snapshot_id`, `relay_health_id`: strings.
- `verdict: enum[server_edge_degradation, client_isp_or_vpn_degradation, mixed_or_inconclusive, no_network_fault_detected, insufficient_evidence]`.
- `edge_loss_pct: float` — `14.8` for the case.
- `client_jitter_ms: float` — `6.2` for the case; scope recorded separately.
- `client_path_loss_pct: float`.
- `heartbeat_status: enum[valid, invalid, missing, stale]` — window-scoped.
- `attestation_valid: bool` — true only for `heartbeat_status=valid`.
- `sop_id: str` — `SOP-LIVEOPS-304`.
- `sop_threshold_pct: float` — `10.0`.
- `threshold_met: bool` — network threshold only; does not authorize compensation.
- `evidence_digest: str` — deterministic canonical digest.
- `created_at: datetime`.
- `supersedes_id: str | None` — `null` for version 1.
- `status: enum[current, superseded]`.

It must not contain `mmr_delta`, `mmr_after`, `aether_crystals`, `item_id`, loot-roll fields, or a replay-verified flag.

### 3.7 `NetworkChange`

Purpose: auditable relay operation record.

Fields:
- `change_id: str`.
- `action: enum[reroute, drain, restore]`.
- `case_id: str`.
- `reconciliation_id: str`.
- `source_relay_id: str`.
- `target_relay_id: str | None` — null for `drain` and `restore`.
- `reroute_change_id: str | None` — null for `reroute`; required for `drain`/`restore`.
- `requested_at`, `effective_at`: datetimes; `effective_at` is immediate at `current_time`, not a future schedule.
- `action_status: enum[applied]`.
- `evidence_status: enum[current, superseded]`.
- `affected_connection_count: int`.
- `source_status_after`, `target_status_after`: relay statuses.
- `reason_code: enum[SOP_LIVEOPS_304_EDGE_LOSS, RELAY_MAINTENANCE, CAPACITY_RELIEF, POST_REPAIR_RESTORE]`.

A change remains `applied` even if its reconciliation is later superseded; only `evidence_status` changes. It is never silently auto-reverted.

## 4. Tools

The brief fixes seven core operations. A 15-operation public surface is proposed: the seven core operations plus narrow case, discovery, recovery and evidence-export operations. Draft may adjust local names and envelopes while preserving the required effects and refusals.

### 4.1 Required core operations

| Operation | Inputs | Effect and refusals |
|---|---|---|
| `probe_client_net_jitter` | `player_id`, optional `connection_id`, `window_start`, `window_end`, optional `relay_id`, optional `include_samples` | Returns a `ClientProbe`. For a closed window it reads `recorded` evidence; for a window ending at `current_time` it may produce deterministic `live` samples. Refuses future windows, subject/window mismatches, and attempts to label live samples as historical. `PLY-9041` returns `6.2 ms` ISP-hop jitter, 420 samples, 100% coverage. |
| `verify_anticheat_heartbeat` | `heartbeat_id`, or `player_id` plus a window | Returns the heartbeat record with separate `window_status` and `current_status`. `AC-HB-9041` is window-valid and currently stale. Refuses a missing heartbeat or a heartbeat that does not cover the requested window; never infers network quality from attestation. |
| `inspect_client_route_table` | `player_id`, optional `connection_id`, optional `captured_at`/window | Returns the pseudonymized `RouteSnapshot`: path type, selected relay, VPN flag/exit ASN, and hop RTT/jitter/loss. Refuses if no snapshot exists in the requested window. For `PLY-9041` it shows `direct` ISP path to B with `6.2 ms` ISP-hop jitter. |
| `inspect_edge_relay_health` | `relay_id`, optional `window_start`/`window_end` | Returns a `RelayHealthSnapshot`. For B: `degraded`, `loss_pct=14.8`, observed `16:42–16:49Z`, `freshness=stale` at opening, peer C. For C: `healthy` with headroom. Refuses unknown relays; a stale snapshot cannot be reported as proof of recovery. |
| `reconcile_client_server_sync` | `case_id`, `player_id`, `match_id`, `window_start`, `window_end`, `client_probe_id`, `heartbeat_id`, `route_snapshot_id`, `relay_health_id`, optional `supersedes_reconciliation_id` | Validates that every evidence item has the same subject/match/window/relay and that the route uses the inspected relay; computes the verdict, `sop_id`, `sop_threshold_pct`, and `threshold_met`; creates an immutable version and updates the case’s `current_reconciliation_id`. Refuses mismatched subjects, windows, relays or evidence kinds; refuses a second current version without an explicit supersede. It does not calculate or expose MMR, AetherCrystals, items or replay results. |
| `reroute_edge_relay` | `source_relay_id`, `target_relay_id`, `case_id`, `reconciliation_id`, `reason_code`, optional `effective_at` | Requires a current qualifying reconciliation for the same case and source relay, `verdict=server_edge_degradation`, `threshold_met=true`; target must be a healthy peer with capacity after the move at or below local utilization policy. Atomically moves active connections from B to C, sets B `draining` and non-accepting, updates active connection assignments, records an applied `NetworkChange`, and changes the case to `network_change_applied`. Historical route snapshots remain unchanged. Idempotent for the same action/source/target/reconciliation; refuses same relay, unhealthy target, non-peer target, insufficient capacity, future `effective_at`, or a non-current/non-qualifying reconciliation. |
| `drain_degraded_relay` | `relay_id`, `case_id`, `reconciliation_id`, `reroute_change_id`, `reason_code` | Requires an applied reroute for the same source/case, zero active connections, and a current reconciliation. Sets B `drained`, non-accepting, and records an applied drain change with `target_relay_id=null`. Refuses if active connections remain, no reroute exists, or the relay is not in `draining`/`degraded` state. Idempotent for an already-drained relay. |

### 4.2 Supporting operations for a 13–17 tool surface

| Operation | Purpose |
|---|---|
| `open_diagnostic_case` | Creates a local network-diagnostic case for an existing public `case_id`/player/match/window/relay reference. Requires unique case ID and a closed window ending at or before `current_time`; does not create a dispute or a decision. Used for additional matches inside the same packet-loss window. |
| `list_diagnostic_cases` | Cursor-paginated case discovery filtered by status, player, match or relay. Deterministic order. |
| `get_diagnostic_case` | Returns one case with its current reconciliation summary and latest change summary. |
| `list_client_connections` | Cursor-paginated connection discovery filtered by player, match, relay or active state. |
| `list_edge_relays` | Returns the small relay catalogue with current status and health summary; needed to discover peer C. |
| `list_network_changes` | Cursor-paginated change history filtered by case or relay; preserves superseded-evidence history. |
| `restore_edge_relay` | Recovery path for a drained relay. Requires an applied drain, zero active connections, and a fresh post-repair probe window ending at `current_time` with loss below the local normal boundary and adequate coverage. Sets the relay `healthy` and accepting; does not automatically move traffic back from C. |
| `export_diagnostic_evidence` | Read-only, deterministic bundle for downstream citation. Defaults to the current reconciliation; can include superseded versions. Excludes raw IPs, MMR, AetherCrystals, items and replay/loot data. |

### 4.3 Cross-cutting tool rules

- No tool takes an operator, login, auth-session, token, password, or `acting_as` field. `connection_id`, `heartbeat_id`, `reconciliation_id` and `change_id` are business record IDs, not credentials.
- Callers cannot assert `edge_loss_pct`, `client_jitter_ms`, `verdict` or `threshold_met`; those are derived from referenced evidence.
- “Dual control” is implemented as a two-plane evidence interlock: client-side evidence and server-edge evidence must both be present for the same subject, match, window and relay. It is not a second human signer; a second signer would conflict with the one-operator rule.
- Probe synthesis, if needed, uses `random.Random(explicit_seed)` or fixed recorded samples; IDs are monotonic; digests use canonical SHA-256. No `uuid`, `datetime.now`, unseeded randomness, Python `hash`, or set iteration.
- Local errors should distinguish `case_not_found`, `evidence_subject_mismatch`, `evidence_match_mismatch`, `evidence_window_mismatch`, `evidence_relay_mismatch`, `evidence_kind_mismatch`, `evidence_coverage_insufficient`, `current_reconciliation_exists`, `reconciliation_not_current`, `sop_threshold_not_met`, `target_relay_unhealthy`, `target_capacity_insufficient`, `source_has_active_connections`, `reroute_required`, `post_repair_probe_required`, and `future_time_not_allowed`. These are local codes, not vendor errors.

## 5. State & Rules

### 5.1 Four guidelines

1. **Dual-plane evidence rule.** A network verdict requires a client probe, a route snapshot, an anti-cheat heartbeat and a server-edge relay-health snapshot for the same player, match, window and relay. One probe or one relay metric is insufficient. The route must actually select the inspected relay; otherwise the relay’s loss cannot be attributed to that client.
2. **SOP boundary rule.** `SOP-LIVEOPS-304` defines the qualifying network condition as verified server-edge packet loss `>= 10.0%` over the incident window. ClientDiagSync may return `sop_id`, `sop_threshold_pct`, `threshold_met` and the observed `14.8%`, but it must not calculate, expose or grant the downstream `+18 MMR` or `500 AetherCrystals` remedy, and it must not verify or deny the mythic item claim. Those belong to BalanceSim and FairPlayGate.
3. **Time and evidence-scope rule.** The incident window is closed at opening; the `09:42–09:49` probe is historical `recorded` evidence, not a live measurement at `10:00`. A heartbeat is valid for the window and may be stale for the current instant; both states must be returned separately. Relay status persists until changed by a later observed recovery or an operator action; `freshness=stale` does not auto-clear `degraded`, and stale data never proves recovery.
4. **Change safety and correction rule.** Reroute requires a current qualifying reconciliation, a healthy peer and sufficient target capacity; drain requires an applied reroute and zero active connections; restore requires fresh post-repair evidence. Actions are idempotent and audited. A corrected reconciliation supersedes the prior version; a change linked to the old version remains `applied` but becomes `evidence_status=superseded` and is reviewed rather than silently reverted. Historical route snapshots and connection assignments are immutable.

### 5.2 Opening state

| Record | Opening state |
|---|---|
| `DSP-2026-8812` | `status=open`; `current_reconciliation_id=null`; no network change. |
| `PLY-9041` connection | On B, `disconnected` at approximately `16:49:00Z`; historical route remains B. |
| `PLY-7718` connection | On B, `connected`; may be moved to C by the reroute. |
| `PLY-9041` probe | Recorded `16:42–16:49Z`; `mean_jitter_ms=6.2`, 420 samples, 100% coverage, client path loss `0.4%` (local fixture value). |
| `AC-HB-9041` | `window_status=valid`; `current_status=stale` at `17:00Z`. |
| `US-WEST-2-RELAY-B` | `degraded`; `loss_pct=14.8`; observed `16:42–16:49Z`; `active_connections=1180`; capacity `4000`; peer C; no active change. |
| `US-WEST-2-RELAY-C` | `healthy`; local baseline loss `0.3%`; `active_connections=2100`; capacity `4200`; peer B. |
| Network changes | Empty at opening; nothing has been rerouted or drained. |

These active/capacity values are local fixture choices; only the relay IDs, the `14.8%` B loss, `6.2 ms` client jitter, `AC-HB-9041` validity and `SOP-LIVEOPS-304`’s `10.0%` threshold are shared facts.

### 5.3 Reconciliation classification

All checks below require exact subject/match/window/relay matching and probe coverage `>= 90.0%`.

| Condition | Verdict |
|---|---|
| `edge_loss_pct >= 10.0`, client ISP-hop jitter `<= 30.0 ms`, client path loss `<= 1.0%`, route uses the inspected relay | `server_edge_degradation` |
| `edge_loss_pct < 10.0`, and client jitter `> 30.0 ms` or client path loss `> 1.0%` or a VPN path with degraded client metrics | `client_isp_or_vpn_degradation` |
| Both server-edge and client-side degradation signatures are present | `mixed_or_inconclusive` |
| Neither signature is present | `no_network_fault_detected` |
| Missing evidence, coverage below 90%, future/incorrect window, or subject/relay mismatch | `insufficient_evidence` |

Heartbeat status is reported separately and is not collapsed into the network verdict. For the case: B loss `14.8 >= 10.0`, client jitter `6.2 <= 30.0`, client path loss `0.4 <= 1.0`, route B, coverage 100%, heartbeat valid → `verdict=server_edge_degradation`, `threshold_met=true`, `sop_id=SOP-LIVEOPS-304`.

The `30.0 ms` jitter boundary, `1.0%` client-loss boundary, `90%` coverage floor and `85%` target-utilization ceiling are simulator-local classification/safety choices, not TWAMP, ITU-T or Starforge facts. `SOP-LIVEOPS-304` only supplies the `10.0%` server-edge threshold.

### 5.4 Change transitions and refusals

- **B lifecycle:** `degraded` → `draining` after a qualifying B→C reroute → `drained` after drain finalization → `healthy` only after a fresh post-repair restore probe.
- **C lifecycle:** remains `healthy`; its active count increases by B’s moved active connections. The fixture’s capacity check must pass: B `1180` + C `2100` = `3280`, below `85%` of C’s `4200` capacity.
- **Case lifecycle:** `open` → `reconciled` when the first current reconciliation exists → `network_change_applied` when a reroute is recorded.
- **Reroute refusal:** no current reconciliation, non-`server_edge_degradation` verdict, `threshold_met=false`, source not degraded, target not a healthy peer, target capacity insufficient, same source/target, or future `effective_at`. No state change occurs on refusal.
- **Drain refusal:** active connections remain, no applied reroute for the same case/source, or relay not in a drainable state. No partial drain.
- **Restore refusal:** relay not drained, no fresh post-repair probe, or the fresh probe still shows loss above the local normal boundary. Restore does not automatically return traffic from C.
- **Mistaken identity:** a probe for `PLY-7718` cannot be reconciled under `PLY-9041`; a route using C cannot support a B-edge verdict; a snapshot outside the case window cannot be used for `DSP-2026-8812`. The tool returns an explicit mismatch error rather than selecting the nearest record.
- **Unsent drafts:** there is no draft `NetworkChange`; failed reroute/drain calls create no applied record and leave relay state unchanged. A case can exist `open` with no reconciliation, matching the opening state.
- **Correction:** call `reconcile_client_server_sync` again with `supersedes_reconciliation_id`. The old reconciliation becomes `superseded`; the new one becomes `current`. Prior evidence and prior changes remain readable. If an additional tournament match fell inside the packet-loss window, open a separate diagnostic case for that match/player rather than mutating `DSP-2026-8812`; the network verdict for each affected match can then be exported independently.

No material contract conflict was found. Two ambiguities are resolved locally: “dual control” is a two-plane evidence interlock because a second human signer would conflict with the one-operator rule; and the `09:42–09:49` “probe” at `10:00` is a retrospective read of recorded evidence, not a claim that a live probe measured the past.

## 6. Reference Data

The relay catalogue feeds `open_diagnostic_case`, `inspect_edge_relay_health`, `reroute_edge_relay` and `drain_degraded_relay`. The SOP/verdict catalog feeds `reconcile_client_server_sync`. Status and reason catalogs feed change transitions. Units are percentage points for `*_pct`, milliseconds for `*_ms`, counts for connections, and ISO-8601 UTC for timestamps.

### Relay catalogue (static)

| relay_id | region | POP | role | capacity_connections | peer_relay_ids |
|---|---|---|---:|---:|---|
| `US-WEST-2-RELAY-B` | `US-WEST-2` | `SEA` | primary | 4000 | `["US-WEST-2-RELAY-C"]` |
| `US-WEST-2-RELAY-C` | `US-WEST-2` | `SEA` | peer | 4200 | `["US-WEST-2-RELAY-B"]` |

Capacity is local fixture data, not a vendor specification.

### SOP lookup

| sop_id | metric | threshold_pct | comparison | minimum_window | required evidence | decision owner | calculation owner |
|---|---|---:|---|---:|---|---|---|
| `SOP-LIVEOPS-304` | `server_edge_packet_loss_pct` | 10.0 | `>=` | 7 minutes | client probe + route + heartbeat + edge relay snapshot, reconciled | FairPlayGate | BalanceSim |

The SOP title/version is not supplied; do not invent a revision. The SOP record intentionally excludes the remedy amounts from ClientDiagSync’s lookup surface.

### Verdict catalog

| value | meaning |
|---|---|
| `server_edge_degradation` | Server-edge loss meets the SOP threshold while client path and heartbeat are normal. |
| `client_isp_or_vpn_degradation` | Client-side path or VPN degradation is present without qualifying edge loss. |
| `mixed_or_inconclusive` | Both client and edge signatures are present, or attribution is ambiguous. |
| `no_network_fault_detected` | Neither client nor edge degradation signature is present. |
| `insufficient_evidence` | Missing, stale, mismatched or under-covering evidence. |

### Relay status catalog

| value | meaning |
|---|---|
| `healthy` | Accepting traffic; no active degradation. |
| `degraded` | Observed edge degradation; may still carry traffic until rerouted. |
| `draining` | No longer accepting new traffic; active connections being moved or already zero. |
| `drained` | No active connections; maintenance state. |
| `offline` | Out of service. |

### Heartbeat status catalog

| value | meaning |
|---|---|
| `valid` | Attestation covers the requested window and passes integrity checks. |
| `invalid` | Attestation failed integrity checks. |
| `missing` | No attestation record for the requested window. |
| `stale` | Attestation is too old for the current instant; may still be valid for a historical window. |

### Change/reason catalog

| code | type | meaning |
|---|---|---|
| `reroute` | action | Move active traffic from a source relay to a peer. |
| `drain` | action | Finalize a rerouted relay into a no-traffic maintenance state. |
| `restore` | action | Return a drained relay to healthy after fresh repair evidence. |
| `SOP_LIVEOPS_304_EDGE_LOSS` | reason | Change responds to qualifying server-edge loss. |
| `RELAY_MAINTENANCE` | reason | Planned maintenance action. |
| `CAPACITY_RELIEF` | reason | Capacity-driven movement. |
| `POST_REPAIR_RESTORE` | reason | Recovery after repair verification. |

### Local thresholds and defaults

| key | value | status |
|---|---:|---|
| `client_isp_hop_jitter_normal_max_ms` | 30.0 | local classification choice |
| `client_path_loss_normal_max_pct` | 1.0 | local classification choice |
| `min_probe_coverage_pct` | 90.0 | local evidence-completeness choice |
| `target_max_utilization_pct` | 85.0 | local capacity-safety choice |
| `probe_sample_interval_ms` | 1000 | local fixture/default |
| `relay_status_stale_after_seconds` | 300 | local freshness choice |
| `future_time_tolerance_ms` | 0 | no early/future processing |

Shared facts must remain distinguishable from local choices: `US-WEST-2-RELAY-B/C`, `14.8%` B loss, `6.2 ms` client jitter, `AC-HB-9041` validity, `SOP-LIVEOPS-304` and its `10.0%` threshold are shared. Active counts, C’s `0.3%` baseline, capacity values, the `30.0 ms`/`1.0%`/`90%`/`85%` boundaries, the 300-second stale window and all local IDs/statuses are simulator choices.

## 7. Response Examples

No verified vendor request/response envelope is available for ClientDiagSync. Starforge’s relay-control plane is internal, and no public OpenAPI/Swagger, SDK or GitHub contract was found. Steam SDR structures such as `SteamRelayNetworkStatus_t` and `SteamNetworkingQuickConnectionStatus` are a different product and must not be copied into this environment as if they were Starforge’s API. Local JSON keys, pagination, error envelopes and field naming remain Draft’s choices; the established content and consequences are in Entities and State & Rules.

The following minimum content must be representable and citable, without being a source envelope:

- A reconciliation for `DSP-2026-8812` must expose `reconciliation_id`, `case_id`, `player_id=PLY-9041`, `match_id=MCH-2026-55201`, the exact `16:42:00Z–16:49:00Z` window, `relay_id=US-WEST-2-RELAY-B`, `edge_loss_pct=14.8`, `client_jitter_ms=6.2`, `heartbeat_status=valid`, `verdict=server_edge_degradation`, `sop_id=SOP-LIVEOPS-304`, `sop_threshold_pct=10.0`, `threshold_met=true`, `status=current`, and `supersedes_id=null`.
- A B relay inspection must expose `status=degraded`, `loss_pct=14.8`, the observed window, `freshness=stale` at opening, `active_connections=1180`, `capacity_connections=4000`, and peer C. A C inspection must expose `status=healthy` and sufficient capacity headroom.
- A reroute change must expose `action=reroute`, `source_relay_id=US-WEST-2-RELAY-B`, `target_relay_id=US-WEST-2-RELAY-C`, `action_status=applied`, `affected_connection_count=1180`, `effective_at=2026-08-15T17:00:00Z`, and the authorizing `reconciliation_id`.
- A drain change must expose `action=drain`, `source_relay_id=US-WEST-2-RELAY-B`, `target_relay_id=null`, `action_status=applied`, and zero remaining active connections.
- The export must expose the evidence digest and referenced network facts while excluding MMR, AetherCrystals, item/loot results, replay hashes and raw player IPs.