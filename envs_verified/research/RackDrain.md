## 1. Direction

**RackDrain** — the traffic-desk member of ServerRackOps. Its gap: none of the catalogued environments models the *load-balancer drain* that must precede physical work on a server, i.e. per-endpoint quiescence measurement, a sustained-zero completion rule, and a case-bound, invalidatable drain attestation that a downstream interlock can re-read. The specific direction chosen is **graceful upstream-server draining via the NGINX Plus REST API for upstream servers** (peer object with a settable `drain` flag and read-only `state`/`active`), not a generic "traffic status" getter.

## 2. Overview

Operator: **Rosa Lindqvist**, network engineer on the traffic desk at Meridian Data Centers, Ashburn campus, Building B, row B12. She owns exactly two load-balancer upstream servers of host `B12-N04` — `EP-B12N04-API` and `EP-B12N04-JOBS` in upstream/zone `POOL-B12` — and the drain record for maintenance case `MC-2026-0720-B12N04`. Two connected workflows:

1. **Drain-to-attestation:** read per-endpoint traffic → start a drain for host + case → take ordered five-minute traffic samples → complete only when the two latest consecutive samples show 0 requests/s and 0 in-flight requests on both endpoints → emit a case-bound, host-bound, endpoint-set-bound **drain attestation** that RackGuard consumes as its lock prerequisite.
2. **Restore-and-invalidate:** at any time she can restore service, which re-enables new traffic, **permanently invalidates** the current attestation (closing RackPower's power-off interlock and orphaning RackGuard's lock) and appends an immutable event with reason and UTC timestamp. A fresh drain revision is the only recovery.

**Verified source product:** NGINX Plus, REST API for upstreams (`/api/{version}/http/upstreams/{upstreamName}/servers/{serverId}`), as documented in the NGINX Plus API reference (`ngx_http_api_module`, "http/upstreams" and the upstream-server object). The API generation used here is the `/api/9/` generation; the exact NGINX Plus release that first published API version 9 is **not verified in this run** and should not be asserted as a vendor fact. The NGINX Plus API cannot be reached from this simulator, so all traffic sampling windows, the drain record, attestations and history are **simulator-local records**, not vendor endpoints.

Scope and exclusions (stated once): this member simulates the *control plane of one upstream zone and the drain bookkeeping around it*. It does **not** implement health probes, maintenance locks or case verdicts (RackGuard), and **not** outlets, host derivation or power events (RackPower). It never declares the maintenance target. No DNS, TLS, upstream config editing (`POST`/`DELETE` servers), weight/backup tuning, or queue/keepalive administration is in scope — only what the drain workflow needs.

## 3. Entities

Ownership: everything below lives in RackDrain's own state; the operator is the only writer. Case refs and host refs are copied values from the shared facts, not peer-owned mirrors of peer state.

**`Pool` (`POOL-B12`)** — the upstream zone the host's endpoints belong to. Fields: `pool_ref` (`"POOL-B12"`), `zone` name, and the ordered peer set. Source-mapped to a NGINX Plus upstream object (`zone`, `peers`, `keepalive`, `zombies`, `queue{size,max,overflows}`, `state`). RackDrain only reads pool roll-ups; it never adds/removes peers.

**`Endpoint`** — one upstream server (peer) of the pool. Verified NGINX Plus upstream-server fields that matter here, with source types:

| Field | Type / source semantics |
|---|---|
| `id` | integer, upstream-local server id used in the API path; assigned by NGINX Plus, **may change after a reconfiguration** (unverified nuance — treat as unstable, never as a business key) |
| `server`, `name` | string, `address:port`; `name` defaults to the address |
| `endpoint_ref` | **simulator-local** stable key (`EP-B12N04-API`, `EP-B12N04-JOBS`, `EP-B12N03-API`, `EP-B12N03-JOBS`) because the source `id` is not stable |
| `host_ref` | simulator-local binding of the endpoint to `B12-N04` or `B12-N03` |
| `role` | `API` \| `JOBS` (simulator-local classification of the two endpoint kinds) |
| `backup` | boolean (false) |
| `weight` | integer, default `1` |
| `max_conns` | integer, `0` = unlimited |
| `max_fails` / `fail_timeout` | integer default `1` / duration string default `"10s"` |
| `slow_start` | duration string, default `"0s"` |
| `route` | string, usually `""` |
| **`drain`** | boolean, **readable and settable** via `PATCH` |
| **`state`** | read-only, derived enum `up` \| `draining` \| `down` \| `unhealthy` \| `unavailable` \| `checking` |
| **`active`** | integer, current active connections (source meaning); used here as the in-flight-request analog |
| `requests` | integer, cumulative client requests (monotonic within the zone's lifetime) |
| `responses` | object `{1xx,2xx,3xx,4xx,5xx,total}` |
| `sent`, `received` | integer bytes |
| `fails`, `unavail` | integer |
| `downtime`, `downstart`, `selected` | integer ms / timestamps; `selected` = last time the peer was selected |

RackDrain's `requests`, `responses` and `active` are the low-level counters; the *windowed* rate is **not** a source field (see State & Rules).

**`MaintenanceCaseRef` (read-only copy)** — `case_ref` `"MC-2026-0720-B12N04"`, `host_ref` `"B12-N04"`, `customer` "Alderway Payments", `work` "NIC riser replacement", `window_start` `2026-07-20T14:00:00Z`, `window_end` `2026-07-20T18:00:00Z` (10:00–14:00 EDT, America/New_York, UTC-4), `approval_status` `APPROVED`. RackDrain uses it only to bind and validate its own drain record; the case **phase** (`OPEN…VERIFIED/FAILED`) belongs to RackGuard and is not stored or guessed here.

**`DrainRecord`** — one current record per `(host_ref, case_ref)`, with a monotonically increasing `drain_revision` that increments on every new start after a restore. Fields: `drain_revision` (int), `state` ∈ shared set `NOT_REQUESTED|DRAINING|COMPLETE|RESTORED`, `endpoint_set` (the exact endpoint refs drained), `started_at`/`started_by`, `completed_at`, `sampling_revision` (int, increments on each sample), `qualifying_sample_refs` (latest consecutive qualifying samples), `current_attestation_ref` (nullable), `restored_at`, `restore_reason`, `restored_by`. Timestamps stored UTC; displayed in America/New_York.

**`TrafficSample`** — immutable. `sample_ref`, `drain_revision`, `sampled_at` (UTC), `window_start` = `sampled_at − 5 min`, `window_end`, per-endpoint `requests_per_second` (float, one decimal) and `in_flight_requests` (int), `qualifying` (bool), `qualifying_reason` (e.g. `TRAFFIC_PRESENT`, `IN_FLIGHT_PRESENT`), `sampled_by`.

**`DrainAttestation`** — the downstream handoff object. `attestation_ref` (e.g. `DA-MC-2026-0720-B12N04-R1-S2`), `case_ref`, `host_ref`, `pool_ref`, `endpoint_set`, `drain_revision`, `sampling_revision`, `sample_refs` (the two qualifying samples), `observed_requests_per_second` per endpoint (`0.0`), `observed_in_flight_requests` per endpoint (`0`), `issued_at`/`issued_by`, **`valid`** (bool), `invalidated_at` (nullable), `invalidation_cause` (nullable; `SERVICE_RESTORED` or `SUPERSEDED_BY_NEW_DRAIN`), `invalidation_reason` (operator text, nullable). Once invalid, an attestation is **never** re-validated; recovery produces a new `attestation_ref`.

**`DrainEvent`** — append-only. `seq` (int), `at` (UTC), `actor`, `event_type` ∈ `DRAIN_STARTED|SAMPLE_RECORDED|DRAIN_COMPLETED|ATTESTATION_ISSUED|ATTESTATION_INVALIDATED|SERVICE_RESTORED`, `drain_revision`, `attestation_ref` (nullable), `reason` (nullable; required on restore), `detail` (per-endpoint state before/after, e.g. `drain: false→true`). No event is ever edited or removed.

**`OperatorContext`** — signed-in engineer "Rosa Lindqvist", traffic desk, Meridian Data Centers Ashburn. Recorded as `actor` on drain records, samples, attestations and events; not a caller-supplied permission.

## 4. Tools

Verified source operations RackDrain is modelled on (NGINX Plus API reference; version placeholder is the deployed API version, effectively `/api/9/`):

- `GET /api/{v}/http/upstreams/{upstreamName}` → upstream object with the `peers` array. Source of pool + per-endpoint reads.
- `GET /api/{v}/http/upstreams/{upstreamName}/servers/{serverId}` → one upstream-server object (peer). Source of a single-endpoint read.
- `PATCH /api/{v}/http/upstreams/{upstreamName}/servers/{serverId}` with body `{"drain": true}` / `{"drain": false}` → the updated peer object; documented settable parameters on this resource are `server`, `weight`, `max_conns`, `max_fails`, `fail_timeout`, `slow_start`, `route`, `backup`, `down`, `drain`. `drain` is the **only** field RackDrain should ever set; `state` is read-only and derived. API changes are runtime state, not config-file edits.

Workflow capabilities RackDrain must expose (local names/signatures left to Draft; at most 8 operations):

1. **Read pool endpoints** — returns `POOL-B12` roll-up plus per-`endpoint_ref` current `state`, `drain`, `active`, cumulative `requests`, and the latest windowed `requests_per_second` for the trailing five minutes. Optional filter by `host_ref`. Read-only; safe at every phase. Serves discovery of the endpoint set before a drain.
2. **Read drain status** — for `host_ref` + `case_ref`: `DrainRecord` projection with `state`, `drain_revision`, `sampling_revision`, the latest two samples with their qualifiers and inter-sample window ordering, the current attestation (ref, binding, `valid`), `restored_*` fields, and a computed **`allowed_actions`** list (dynamic permissions: start available from `NOT_REQUESTED`/`RESTORED`; sample and complete-pending available from `DRAINING`; restore available from `DRAINING`/`COMPLETE`; reads always). Read-only.
3. **Start drain** — inputs `host_ref`, `case_ref`, optional explicit `endpoint_set` (default: all endpoints of the host), optional `reason`. Effects: sets `drain: true` on exactly that endpoint set (the documented NGINX Plus per-peer change), creates/advances `DrainRecord` to `DRAINING`, increments `drain_revision`, resets `sampling_revision` and qualifying samples, appends `DRAIN_STARTED`. Refusals (no state change): `HOST_MISMATCH` when the case's host or the named endpoints are not this host; `CASE_REF_MISMATCH` when the case ref is unknown or not approved for this host; local `INVALID_STATE` when a drain is already `DRAINING` or `COMPLETE`; unknown `endpoint_ref` → `HOST_MISMATCH`.
4. **Record traffic sample** — inputs `host_ref`, `case_ref`, optional explicit `at` (ISO-8601 UTC). Reads live counters, computes the trailing five-minute window per endpoint, appends an immutable `TrafficSample` under the current `sampling_revision`, and returns the sample plus how many consecutive qualifying samples now exist and what still blocks completion. Refusals: local `INVALID_STATE` when state is not `DRAINING`, when `at` is not strictly later than the previous `sampled_at`, or when `at` precedes `started_at`. Must not alter outlets, locks or the case.
5. **Complete drain** — inputs `host_ref`, `case_ref`. Precondition: state `DRAINING` **and** the two latest consecutive samples of the current revision both qualifying, with the later window starting no earlier than the earlier window's `sampled_at` (non-overlapping windows). Effects: state `COMPLETE`, `completed_at`, issues a new `DrainAttestation` bound to host + case + pool + endpoint set + drain/sampling revision + the two sample refs, appends `DRAIN_COMPLETED` then `ATTESTATION_ISSUED`, and returns the `attestation_ref` with its binding (the value the operator carries to RackGuard). Refusal: `DRAIN_INCOMPLETE` naming which endpoint/window/qualifier failed (traffic present, in-flight present, too few qualifying samples, overlapping windows) — never a partial attestation.
6. **Restore service** — inputs `host_ref`, `case_ref`, **required** `reason`. Effects: sets `drain: false` on the endpoint set (traffic resumes), state `RESTORED`, `restored_at`/`restored_by`/`restore_reason`, invalidates the current attestation permanently (`valid: false`, `invalidated_at`, `invalidation_cause: SERVICE_RESTORED`, operator reason), appends `SERVICE_RESTORED` + `ATTESTATION_INVALIDATED`. Allowed from `DRAINING` and from `COMPLETE`, and remains callable after any downstream outcome so that an extra restore is *recorded* rather than silently dropped. Refusals: local `INVALID_STATE` (nothing active to restore, i.e. `NOT_REQUESTED`/already `RESTORED`), `HOST_MISMATCH`/`CASE_REF_MISMATCH` — and a mismatched restore must leave a different host's/case's attestation untouched. Missing/blank `reason` is a validation error.
7. **Read attestation** — input `attestation_ref`. Returns binding, sample evidence, `valid`, invalidation detail. This is the object a downstream member's local mirror is checked against; it is the only supported re-read of validity. Unknown ref or a ref of a superseded revision returns `ATTESTATION_INVALID` with the ref echoed; a known-but-invalidated ref returns the record with `valid: false` and the cause. Read-only, safe after any terminal state.
8. **Read drain history** — inputs optional `host_ref`/`case_ref`, optional `since_seq`. Returns the append-only `DrainEvent` list in `seq` order with `actor`, `at` (UTC), `event_type`, `drain_revision`, `attestation_ref`, `reason`, `detail`. Read-only.

Deliberately omitted: peer add/delete, weight/backup/`down` administration, upstream config reload, `POST /api/{v}/http/upstreams/...`, DNS or TLS inspection, and any tool that would let RackDrain assert lock, probe or case-outcome facts.

## 5. State & Rules

**Documented source behaviour (NGINX Plus, API reference for upstream servers).** Setting `drain: true` on an upstream server excludes that server from new load balancing while requests already in progress are allowed to finish; the peer's read-only `state` reports `draining`, `active` continues to report current active connections, and cumulative counters (`requests`, `responses`) are not reset by the change. Setting `drain: false` returns the peer to normal selection. `state` is derived and read-only; `drain` is a settable boolean on the `PATCH` resource. `id` is upstream-local and may change after reconfiguration, so it must not be used as the shared identifier.

**Simulator adaptation: windowed traffic rate.** NGINX Plus exposes only cumulative counters and an instantaneous `active` figure — it has no native "requests per second over five minutes" gauge. RackDrain therefore derives `requests_per_second` as a local metric: `(requests(window_end) − requests(window_start)) / 300` over the trailing five-minute window, and treats `active` as the in-flight-request count. Both mappings are **simulation adaptations**, not vendor fields; Draft must label them as derived.

**Drain lifecycle.**
- `NOT_REQUESTED → DRAINING` only via start (endpoint set exactly the host's endpoints, case bound and approved).
- `DRAINING → COMPLETE` only via completion with the sustained-zero rule below.
- `DRAINING|COMPLETE → RESTORED` via restore, with reason.
- `RESTORED → DRAINING` only via a new start, which increments `drain_revision` and supersedes the prior attestation (`SUPERSEDED_BY_NEW_DRAIN`) if that attestation was still valid — practically it is already invalid because restore ran first, but the rule must hold either way.
- A started-but-unfinished drain proves nothing: only a `COMPLETE` state with a `valid` attestation is consumable downstream.

**Sustained-zero completion rule.** Completion requires the **two most recent consecutive samples** of the current `sampling_revision` to each report `requests_per_second == 0.0` **and** `in_flight_requests == 0` for **every** endpoint in the drain's endpoint set, with the second window beginning no earlier than the first sample's `sampled_at` (five-minute windows must not both cover the same interval). One zero sample, a partial endpoint set, or two overlapping windows is `DRAIN_INCOMPLETE`. Because windows are five minutes, the earliest completable instant is roughly `started_at + 5 min` plus one further sample; the workflow cannot complete at the opening instant `2026-07-20T14:00:00Z`, and all stored timestamps remain UTC with America/New_York presentation.

**Attestation validity predicate** (evaluated on every read and on every downstream re-read): `valid == true` ⟺ not invalidated **and** `case_ref`/`host_ref`/`endpoint_set`/`pool_ref` equal the current drain binding **and** `drain_revision` is the record's current revision **and** no `SERVICE_RESTORED` event exists for that revision **and** the record has not been superseded. Any restore makes it invalid irrevocably; there is no re-issue of the same ref, so an extra restore followed by a fresh drain remains visible in history and cannot resurrect the old evidence.

**Downstream consequences RackDrain causes but does not adjudicate.** A `valid` attestation is what RackGuard binds a lock to and what RackPower re-reads to open the power-off interlock; an invalid one must make RackGuard refuse a new claim and make RackPower reject an `OFF` transition with `ATTESTATION_INVALID`, and must invalidate an existing lock. RackDrain records the restore with its timestamp and reason and stops there — the `POST_TARGET_MUTATION`/`FAILED` determination against a frozen `PASS` is RackGuard's, because RackDrain cannot observe RackGuard's verdict in an offline single-operator environment.

**Time and input sanity.** All tools accept an optional explicit UTC instant defaulting to the member's `current_time` (`2026-07-20T14:00:00Z` at opening). Non-monotonic or pre-start sample instants are refused without recording a sample or bumping revisions. Drain/restore timestamps must be inside the approved window to be *started* as normal work; restoring service is never blocked by window expiry (safety action), and window enforcement on start is a **simulator choice** Draft may keep or downgrade to advisory display. The case window is displayed alongside the drain record so the operator can see it.

**Rejections.** A refused transition returns the single missing/contradictory condition with the offending refs echoed and mutates nothing: no change to `drain` flags on any peer, to `DrainRecord` state, `drain_revision`, `sampling_revision`, attestation `valid`, or the event history. Shared refusal codes consumed by the workflow are `DRAIN_INCOMPLETE`, `ATTESTATION_INVALID`, `HOST_MISMATCH`, `CASE_REF_MISMATCH`; purely local invalid-state cases (e.g. completing outside `DRAINING`, restoring nothing) use a local code such as `INVALID_STATE` and must not be confused with the shared vocabulary. Whether a refusal also writes a refusal audit row is a Draft decision, but no refusal may alter any drain fact, and no refusal record may be presented as an attestation event.

**Corrections and mistaken inputs.** Wrong host, wrong case and unknown/superseded attestation refs are refused as above rather than "fixed". Unsent drafts and abandoned attempts stay in history (a `DRAINING` drain that is restored leaves both the start and the restore events). There is no editing or deleting of samples, attestations or events; the only forward paths are completion and restore-then-redrain.

**Grant/withdraw of permissions.** `allowed_actions` in the status read is the authority: start is withdrawn while a drain is live, sample/complete are withdrawn outside `DRAINING`, complete is additionally gated on the qualifying-sample count (report the count and the blocking qualifier rather than hiding the action), and restore is withdrawn only when nothing is live. Read tools remain permitted at all times, including after every terminal downstream state.

## 6. Reference Data

**Pools and endpoints (seed for `POOL-B12`)** — required to discover the drain target set and to check that the neighbouring host is unaffected. Simulator-local refs with source-shaped peer fields:

| endpoint_ref | host_ref | role | id | server | drain | state | active | requests (cum) | window rps (5 min) |
|---|---|---|---|---|---|---|---|---|---|
| EP-B12N03-API | B12-N03 | API | 0 | 10.42.12.13:8080 | false | up | 5 | 41_882 | 138.2 |
| EP-B12N03-JOBS | B12-N03 | JOBS | 1 | 10.42.12.14:8081 | false | up | 2 | 2_463 | 8.1 |
| EP-B12N04-API | B12-N04 | API | 2 | 10.42.12.23:8080 | false | up | 6 | 43_011 | 142.6 |
| EP-B12N04-JOBS | B12-N04 | JOBS | 3 | 10.42.12.24:8081 | false | up | 2 | 2_508 | 8.4 |

Pair with `weight: 1`, `backup: false`, `max_conns: 0`, `max_fails: 1`, `fail_timeout: "10s"`, `slow_start: "0s"`, `route: ""`. Values are illustrative fixtures, not vendor data; the neighbours are exactly what makes the "unaffected state" check meaningful.

**Cases (`MaintenanceCaseRef`)** — one in-force case plus one deliberately unrelated case so `CASE_REF_MISMATCH`/`HOST_MISMATCH` are exercisable without inventing hosts:

| case_ref | host_ref | customer | window (UTC) | status |
|---|---|---|---|---|
| MC-2026-0720-B12N04 | B12-N04 | Alderway Payments | 2026-07-20T14:00:00Z–18:00:00Z | APPROVED |
| MC-2026-0719-B12N03 | B12-N03 | Alderway Payments | 2026-07-19T14:00:00Z–18:00:00Z | CLOSED |

**Shared code sets used here (fixed inputs, not to be re-catalogued):** drain `NOT_REQUESTED|DRAINING|COMPLETE|RESTORED`; case phase (read-only display only) `OPEN|DRAINED|LOCKED|POWERED_OFF|VERIFIED|FAILED`; refusal reasons as listed above; units amperes at 208 V (not used by RackDrain) and requests per second over five-minute windows (used everywhere in RackDrain). NGINX Plus's own `state` enum `up|draining|down|unhealthy|unavailable|checking` is a **source** vocabulary and must not be conflated with the shared drain-state vocabulary — Draft should keep the source-shaped `state` on the endpoint record and the shared `state` on the `DrainRecord`.

No eligibility catalog beyond this is needed: the endpoint set is derived from `host_ref`, and there is no membership list, no seeded opportunities and no per-request rate card.

## 7. Response Examples

Source shapes from the NGINX Plus API reference (upstream and upstream-server objects). Field *presence* varies with configuration (e.g. `health_checks` appears only when health checks are enabled for the upstream); treat these as a faithful subset with some fields elided, and do not build rules on fields not listed here.

`GET /api/9/http/upstreams/POOL-B12/servers/2` (opening, before drain):

```json
{
  "id": 2,
  "server": "10.42.12.23:8080",
  "name": "10.42.12.23:8080",
  "backup": false,
  "weight": 1,
  "max_conns": 0,
  "max_fails": 1,
  "fail_timeout": "10s",
  "slow_start": "0s",
  "route": "",
  "drain": false,
  "up": true,
  "down": false,
  "state": "up",
  "active": 6,
  "requests": 43011,
  "responses": {"1xx": 0, "2xx": 42930, "3xx": 12, "4xx": 60, "5xx": 9, "total": 43011},
  "sent": 619434112,
  "received": 88134022,
  "fails": 0,
  "unavail": 0,
  "downtime": 0,
  "selected": "2026-07-20T13:59:58Z"
}
```

`PATCH /api/9/http/upstreams/POOL-B12/servers/2` with `{"drain": true}` responds with the updated peer; counters are unchanged, `drain` and the derived `state` move:

```json
{
  "id": 2,
  "server": "10.42.12.23:8080",
  "name": "10.42.12.23:8080",
  "drain": true,
  "up": true,
  "down": false,
  "state": "draining",
  "active": 2,
  "requests": 43011
}
```

`GET /api/9/http/upstreams/POOL-B12` (pool read; peer array elided to one entry):

```json
{
  "peers": [
    {"id": 2, "server": "10.42.12.23:8080", "drain": true, "state": "draining", "active": 2, "requests": 43011}
  ],
  "keepalive": 32,
  "zombies": 0,
  "zone": "POOL-B12",
  "queue": {"size": 0, "max": 0, "overflows": 0},
  "state": "up"
}
```

Error envelope: NGINX Plus API errors follow an `error` object with `status`, `text` and `code` plus a `request_id` and `href`; the exact `code` strings for upstream-server resources are **not verified** in this run, so RackDrain must not depend on them in its own contract.

**Simulator-local shapes (no vendor equivalent) are deliberately not specified here** — drain status, traffic sample, attestation and history JSON, plus the refusal envelope, are Draft's to design; the required business content is fixed in Entities and State & Rules (attestation must carry host, case, pool, endpoint set, drain/sampling revision, sample refs, `valid`, invalidation detail; samples must carry the five-minute window, per-endpoint requests/s and in-flight counts, and the qualifier).

Design bases relied on without web lookup: NGINX Plus API reference for upstreams and upstream servers (`drain`/`state`/`active`/`requests` semantics), NGINX Plus Admin Guide on upstream server drain behaviour, and the shared ServerRackOps brief for the case, host, endpoint set, opening instant and shared code sets.