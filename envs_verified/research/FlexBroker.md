1. **Direction**
`FlexBroker` (`resource`) — a campus flexible-capacity quota broker and tenant/ops communications console for one signed-in broker operator at Sunbelt CleanGrid & Compute Park. It owns flexible pool capacity, curtailment quota allocations, field paging, ops war-room messaging, tenant curtailment notices and versioned campus grid advisories for `DR-2026-0720-PEAK`, and it fills the gap no other GridFlex member covers: converting an authorized permit/calculation into bounded, amendable multi-resource commitments plus the communications trail that makes them observable.

2. **Overview**
The operator is the campus resource quota broker. Two connected workflows: (a) **quota allocation** — search flexible workload pools, allocate curtailable MW for `GPU-POOL-B` (`1.80 MW`), `DEPOT-EV-01` (`1.10 MW`) and `HVAC-ZONE-WEST` (`0.50 MW`) across the `15:00–19:00` local window within a declared SwitchyardGate permit cap and a cited PowerCalc calculation version, then amend or release as evidence changes; (b) **dispatch communications** — page field engineer `OPR-GRID-311`, open an ops war-room channel and post/reply/search in it, send tenant curtailment notices, and publish/supersede/withdraw a versioned campus grid advisory. Scope excludes all dollar settlement (PowerCalc), permit granting and interlocks (SwitchyardGate), telemetry files and schedule staging (ScadaBox), and DR event lifecycle/digest (GridOpsHub). Meaningful exclusions: no live Slack, PagerDuty, OpenADR or email connectivity; no cross-member credential exchange — peer facts arrive as operator-declared references (`permit_ref`, `calculation_ref`, `event_id`) plus their declared limits.

Business/API basis (no web access in this run; documented from knowledge of the public specifications named, not linked):
- **Slack Web API** (`conversations.create`, `chat.postMessage`, `conversations.replies`, `search.messages`) — the closest public contract for channel/message/thread/search semantics, including the `ts` message-and-thread identifier and the `in:`/`from:`/`before:`/`after:`/`during:` search modifiers.
- **PagerDuty Events API v2** (`POST /v2/enqueue`) — public contract for an urgent field page: `routing_key`, `event_action`, `dedup_key`, `payload.{summary,source,severity,timestamp,component,group,class,custom_details}`.
- **OpenADR 2.0b Profile Specification** (`oadrDistributeEvent` → `eiEvent`) — public contract for event distribution/modification/cancellation to a VEN tenant: `eventDescriptor.{eventID,modificationNumber,modificationReason,eventStatus,priority}`, `eiActivePeriod.{dtstart,duration,properties.x-eiNotification}`, `eiEventSignals.{signalName,signalType,currentValue,intervals}`, `eiTarget.{venID,groupID,resourceID}`.
- **ERCOT operating-condition notice tiers** (Normal / Advisory / Watch / Conservation Appeal / Emergency EEA 1–3) — public business vocabulary used here only as an *adaptation* for advisory severity levels, not as an ERCOT API envelope.

Anything describing quotas, allocation versions, advisory versioning mechanics or page status is a simulator/business adaptation, labelled as such below.

3. **Entities**

**FlexibleWorkloadPool** — the curtailable capacity pool the broker can commit. Local model (no vendor spec); capacity figures are shared brief facts.
- `pool_id` (closed local set: `GPU-POOL-A`, `GPU-POOL-B`, `DEPOT-EV-01`, `HVAC-ZONE-WEST`)
- `name`, `resource_type` (e.g. `batch-gpu-compute`, `ev-charging-bank`, `hvac-zone`)
- `curtailable_mw` (Decimal, MW) — `GPU-POOL-B` `1.80`, `DEPOT-EV-01` `1.10`, `HVAC-ZONE-WEST` `0.50`; `GPU-POOL-A` exists but is seeded as not available for this event (local seed: firm tenant SLA / training run in progress) so allocation to it must be refused — this is an availability attribute, not a conversion
- `feeder_id` — `FDR-ATX-12KV-02` for the campus pools
- `availability` (`available` | `unavailable`) and `constraint_reason` (free text, e.g. tenant SLA hold)
- `min_notice_minutes` (int) — pool-specific advance notice needed before the event window opens; descriptive reference data
- `control_endpoint` / `tenant_id` — the party that receives the notice
- Derived, not stored as truth elsewhere: pool energy ceiling = `curtailable_mw × 4.0 h`.

**CurtailmentAllocation** — one pool's committed share of the window; the broker's primary record.
- `allocation_id`, `event_id` (`DR-2026-0720-PEAK`), `campus_id` (`CAMPUS-ATX-01`), `pool_id`, `tenant_id`
- `allocated_mw` (Decimal MW), `window_start`/`window_end` (`2026-07-20T20:00:00Z`–`2026-07-21T00:00:00Z`, displayed also as `15:00–19:00` CDT), `duration_hours` (Decimal `4.0`), `allocated_mwh` (= `allocated_mw × 4.0`; `1.80 → 7.20`, `1.10 → 4.40`, `0.50 → 2.00`, total `13.60`)
- `status` (`proposed` | `active` | `released` | `expired`; local vocabulary), `version` (int, 1-based), `supersedes_allocation_id` (nullable)
- `permit_ref` and `calculation_ref` (operator-declared peer references, required), `declared_permit_cap_mw` (the curtailment cap the operator read from the SwitchyardGate permit), `evidence_refs` (e.g. `FDR-ATX-12KV-02`, telemetry file paths cited from ScadaBox), `amend_reason` (nullable), `created_at`
- Ownership: FlexBroker owns quota; it never authorizes switching or computes USD.

**FieldPage** — PagerDuty-shaped urgent notification to a field engineer.
- `page_id`, `engineer_id` (`OPR-GRID-311`), `severity` (closed set `critical` | `error` | `warning` | `info`), `summary` (required, ≤1024 chars), `source` (required), `component`/`group`/`class` (optional), `custom_details` (object), `dedup_key`, `event_id`, `status` (`triggered` local, since no acknowledge/resolve surface is required), `created_at`.

**OpsChannel** — Slack-shaped war-room channel.
- `channel_id`, `name` (Slack rules: lowercase letters/digits/`-`/`_`, no spaces or periods, ≤80 chars — e.g. `ops-dr-2026-0720-peak`), `purpose`, `event_id`, `created_at`, `created_by` (the signed-in operator, implicit, never a parameter).

**OpsMessage** — Slack-shaped message.
- `message_id`/`ts` (the Slack `channel:ts` style unique message identifier), `channel_id`, `text` (≤40,000 chars), `thread_ts` (nullable; `null`/absent on a parent, equal to the parent `ts` on a reply), `author` (implicit operator), `posted_at`, `edited` (nullable `{ts}` like Slack `chat.update`'s `edited`), `reply_count` (derived).

**TenantNotice** — OpenADR-derived distribution record to one tenant/VEN.
- `notice_id`, `event_id`, `tenant_id`, `ven_id`/`group_id` (OpenADR `eiTarget` style), `signal_name` (`SIMPLE` | `LOAD_CONTROL` | `LOAD_DISPATCH` — OpenADR closed vocabulary subset) and `signal_type` (`level`), `committed_mw` (copy of the cited allocation), `window_start`/`window_end`, `notification_lead` (OpenADR `x-eiNotification` style ISO-8601 duration, derived from send time to window start), `modification_number` (int, OpenADR `eventDescriptor.modificationNumber` semantics: increments when a notice is re-issued for changed quantities), `status` (`sent` | `failed`; `superseded` for reissues), `allocation_ids` (cited), `advisory_ref`, `sent_at`, `instructions` (free text).

**GridAdvisory** — versioned campus advisory; the broker's public announcement record.
- `advisory_id` (stable across versions), `event_id`, `version` (int, 1-based), `modification_number` (OpenADR-analogue, increments per supersede), `supersedes_version` (nullable int), `level` (adaptation of ERCOT notice tiers: `normal` | `advisory` | `watch` | `emergency`), `headline`, `body`, `audience` (e.g. `campus-tenants`, `public`), `window_start`/`window_end`, `total_committed_mw` and `total_committed_mwh` (from the active allocations at publication), `target_mwh` (`18.00`), `stated_shortfall_mwh` (nullable Decimal; populated only when committed energy is below target — FlexBroker states the gap but never prices it), `status` (`published` | `superseded` | `withdrawn`), `published_at`, `withdraw_reason` (nullable), `evidence_refs`.

4. **Tools** (source semantics named; local names/signatures/envelopes are Draft's)
- **`search_flexible_workloads`** — baseline: Slack-`search.messages`-style keyword relevance over pools + allocation history, filtered by `event_id`, `window`, `resource_type`, `min_curtailable_mw`, `availability`. Must genuinely rank (keyword/BM25-like), return `curtailable_mw`, availability and the *unallocated remainder* per pool (capacity − active allocations), because that remainder is what the operator needs before allocating.
- **`allocate_curtailment_quota`** — inputs: `event_id`, `pool_id`, `allocated_mw`, window, `permit_ref`, `calculation_ref`, `declared_permit_cap_mw`, optional `evidence_refs`. Preconditions/refusals (documented source analogue: OpenADR `eiEvent` targeting cannot exceed the signaled resource; local arithmetic rule): pool must exist and be `available`; `allocated_mw` ≤ pool `curtailable_mw` and ≤ remaining pool capacity; (existing active allocations + new MW) ≤ `declared_permit_cap_mw`; window must equal the DR window; refused if the event window has already ended. Effect: creates allocation `version: 1`, `status: active`; returns id, MW, MWh and the running committed total.
- **`amend_curtailment_quota`** — inputs: `allocation_id`, new `allocated_mw` (or null), `reason` (required), optional revised `declared_permit_cap_mw`/`evidence_refs`. Source analogue: OpenADR modification via incremented `modificationNumber` with `modificationReason`. Effect: prior allocation becomes `superseded` (kept, not mutated), new version created with `version+1`; same cap/capacity refusals re-applied. Refuses if allocation is `released`/`expired`.
- **`release_curtailment_quota`** — inputs: `allocation_id`, `reason`. Effect: `status: released` (terminal), capacity returned to the pool remainder. Refuses after window end (state becomes `expired` instead) and refuses double-release.
- **`page_field_engineer`** — PagerDuty Events API v2 `enqueue` semantics: `engineer_id`, `severity`, `summary` (required ≤1024), `source` (required), `component`/`group`/`custom_details`, `dedup_key` (default derived from `event_id` + `engineer_id`). Effect: page recorded `triggered`; repeat with same `dedup_key` must not create a duplicate open page — return the existing page (PagerDuty dedup behavior). Refusals mirror documented 400 behavior: empty summary, summary >1024 chars, unknown severity vocabulary value.
- **`create_ops_channel`** — Slack `conversations.create` semantics: `name` required, `purpose` optional; validated against Slack naming/length rules; duplicate name → `name_taken`-style refusal.
- **`post_ops_message`** — Slack `chat.postMessage` semantics: `channel` (id or name), `text` (required unless structured content present → `no_text`), optional `thread_ts` (posting into a thread), `reply_broadcast`. Refusals: channel not found (`channel_not_found` analogue), empty text, text >40,000 chars (`msg_too_long`). Effect returns message id + parent `ts`.
- **`reply_ops_thread`** — Slack `chat.postMessage` with `thread_ts` (or `conversations.replies` view): `channel`, `parent_ts`, `text`. Refusal when parent does not exist in that channel. Returns reply `ts`, parent `ts`, `reply_count`.
- **`search_ops_messages`** — Slack `search.messages` semantics: free-text `query` with modifiers `in:#channel`, `from:`, `before:`, `after:`, `during:`; `sort` (`score` → relevance, `timestamp`), `sort_dir`, `count`/pagination. Returns matches with channel, `ts`, text, and thread context (`channel_name`, `permalink`-analogue local link) plus total count.
- **`send_tenant_curtailment_notice`** — OpenADR-derived: `event_id`, `allocation_ids` (or `tenant_id`), `signal_name`, `instructions`, optional `advisory_ref`. Preconditions: cited allocations must be `active` for that event/tenant/window; window must not have ended; if send time is later than `window_start − pool.min_notice_minutes`, refuse (insufficient advance notice — the OpenADR `x-eiNotification` idea, "delay time before the event becomes active"). Effect: `status: sent` with computed `notification_lead`; re-sending after an amendment issues a new notice with incremented `modification_number` and marks the prior one `superseded`.
- **`publish_grid_advisory`** — inputs: `event_id`, `level`, `headline`, `body`, `audience`. Effect: creates `advisory_id` `version: 1`, `modification_number: 1`, `status: published`, totaling active allocations; refuses when nothing is allocated (no announcement of unawarded quota) and when a `published` version already exists for the event (must use supersede).
- **`supersede_grid_advisory`** — OpenADR `oadrDistributeEvent` modification analogue: `advisory_id`, revised `level`/`headline`/`body`, `reason` (required). Effect: prior version → `superseded` (immutable), new version published with `version+1`, `modification_number+1`, re-totalled from current active allocations and re-stated `stated_shortfall_mwh`. Refuses if latest version is `withdrawn` or a newer version already exists.
- **`withdraw_grid_advisory`** — OpenADR `eventStatus: cancelled` analogue: `advisory_id`, `reason` (required). Effect: latest published version → `withdrawn` (terminal); refuses non-latest versions and already-withdrawn advisories.

5. **State & Rules**
- **Opening state at `2026-07-20T14:00:00Z` (09:00 CDT):** four pools exist with their seeded capacities/availability; **zero** allocations, pages, channels, messages, notices and advisories ("nothing has been … announced"). Advisories/allocations must be created only through the tools above; no opening advisory or digest exists to read.
- **Time:** everything is expressed in `America/Chicago` (CDT, UTC-5) for display and stored/compared as UTC instants; the event window is `2026-07-20T20:00:00Z`–`2026-07-21T00:00:00Z` (`15:00–19:00` local), `4.0 h`. No clock-skew or future-event tolerance is invented; "current time" is the member's default `2026-07-20T14:00:00Z` advanced only by real actions.
- **Units/arithmetic:** MW and MWh are Decimals; `allocated_mwh = allocated_mw × duration_hours`. Pool energy ceiling `curtailable_mw × 4.0`. Committed totals are sums of `active` allocations only; `superseded`/`released`/`expired` never count.
- **Cap/authorization rules:** (a) allocation ≤ pool capacity and available remainder; (b) sum of active allocations ≤ the operator-declared permit curtailment cap; (c) `permit_ref` + `calculation_ref` mandatory on allocate. FlexBroker cannot verify the peer record itself — cross-member authorization is by declared reference and declared cap only, and a withdrawn/expired peer permit cannot be detected locally (documented limitation, not a loophole to invent verification). FlexBroker must never allocate beyond `4.50 MW`/`18.00 MWh` target semantics or issue a permit-like artifact.
- **Notice lead time:** a tenant notice must be sent at least `pool.min_notice_minutes` before `window_start`; with the opening instant at 09:00 local and a 15:00 window, the main path has ample notice, and a late send is a refusal, not an override.
- **Version preservation/correction:** amend and supersede are the *only* correction paths — the original allocation version and advisory version remain readable; there is no delete. A mistaken allocation (wrong pool, wrong MW, typo'd permit ref) is corrected by amend with reason, or released and re-allocated; a mistaken advisory is superseded or withdrawn, never edited in place. A notice issued from a later-superseded allocation is marked `superseded` at reissue rather than rewritten.
- **Alternate/derate path (business rule):** if a derate (`BESS-ATX-01` thermal log) or a tenant SLA hold cuts flexible capacity, the broker must (i) reduce the affected allocation via `amend_curtailment_quota` (with the reduced pool capacity declared as evidence, e.g. tenant hold reference) or `release_curtailment_quota`, (ii) supersede the advisory with the revised committed MWh and an explicit `stated_shortfall_mwh` when the revised total is below `18.00 MWh`, and (iii) reissue the tenant notice with an incremented `modification_number`. The advisory must state the shortfall rather than claim the target was met. FlexBroker reports the energy gap only; the `$95.00/MWh` shortfall position belongs to PowerCalc.
- **Open design point for Draft (flagged, not decided):** the alternate path needs a way for the operator to record a *reduced pool capacity* (SLA hold). Either add a 14th tool (`record_pool_constraint` / capacity-hold) or accept a declared reduced capacity on `amend_curtailment_quota`; the total surface must stay ≤17 tools. Recording a tenant capacity constraint is inside FlexBroker's responsibility; granting any relief is not.
- **Operator model:** exactly one signed-in broker; authors/creators are implicit. No login, session, token, password or `acting_as` parameters anywhere.
- Guidelines worth shipping (3–4): units/time discipline (MW/MWh Decimals, UTC+CDT, DR window fixed), ownership boundary (no permits, no USD, no telemetry writes), evidence citation (`permit_ref`, `calculation_ref`, telemetry/advisory refs on every commitment), and version-preserving correction (amend/supersede/withdraw; nothing is deleted or edited in place).

6. **Reference Data**
- **Flexible pools (4, seeded):**

| pool_id | resource_type | curtailable_mw | availability | min_notice_minutes | tenant_id |
|---|---|---|---|---|---|
| `GPU-POOL-B` | batch-gpu-compute | 1.80 | available | 60 | `TENANT-AICLUSTER` |
| `DEPOT-EV-01` | ev-charging-bank | 1.10 | available | 30 | `TENANT-FLEET` |
| `HVAC-ZONE-WEST` | hvac-zone | 0.50 | available | 30 | `TENANT-FACILITIES` |
| `GPU-POOL-A` | batch-gpu-compute | 2.40 | unavailable (tenant SLA / active training run — local seed) | 120 | `TENANT-AICLUSTER` |

  Needed by `search_flexible_workloads` and every allocation tool; `GPU-POOL-A` exists to prove availability checks are real rather than a fixed catalogue.
- **Engineer roster:** `OPR-GRID-311` (NERC-certified field switching engineer, shared fact). Draft may add one alternate on-call engineer as an explicitly local seed; the shared fact fixes only `OPR-GRID-311`.
- **Closed vocabularies:** page severity `critical|error|warning|info` (PagerDuty); page status `triggered` (local, no ack/resolve surface); advisory level `normal|advisory|watch|emergency` (ERCOT-tier adaptation); advisory status `published|superseded|withdrawn`; allocation status `proposed|active|released|expired`; OpenADR signal names allowed to notices: `SIMPLE`, `LOAD_CONTROL`, `LOAD_DISPATCH` with `signal_type: level`.
- **Prerequisite/event constants used verbatim:** `DR-2026-0720-PEAK`, `CAMPUS-ATX-01`, `FDR-ATX-12KV-02`, `18.20 MW` baseline, `4.50 MW`/`18.00 MWh` target, `13.60 MWh` flexible-pool plan, `FDR-ATX-12KV-02`-hosted pools, USD currency (not used for math here).
- No seeded allocations, pages, channels, messages, notices or advisories — the opening state is empty by shared fact.

7. **Response Examples**
Verified public shapes are cited by specification; this run had no web access, so treat exact envelope keys as documented-from-memory and confirm against the named docs before Code hardcodes field names. Because FlexBroker's own records are local models, its list/pagination/error JSON is Draft's to define; the shared `DR-2026-0720-PEAK` wire facts come from the ecosystem brief and must be referenced, not restated.

- **Slack `chat.postMessage` success (documented shape, Slack Web API):**
```json
{"ok": true, "channel": "C09DR0720PK", "ts": "1784577600.000100",
 "message": {"user": "U09BROKER", "type": "message", "ts": "1784577600.000100",
             "text": "Permit SWP-… live for BESS-ATX-01 + 3.40 MW flexible curtailment, 15:00–19:00 CDT",
             "team": "T09SUNBELT"}}
```
  Consequential nullable fields: reply messages carry the *same* `ts` semantics but add `thread_ts` = parent `ts`; `edited: {user, ts}` appears only after `chat.update`.
- **Slack `search.messages` (documented shape):**
```json
{"ok": true, "query": "permit in:#ops-dr-2026-0720-peak",
 "messages": {"total": 1,
   "pagination": {"total_count": 1, "page": 1, "per_page": 20, "page_count": 1, "first": 1, "last": 1},
   "matches": [{"channel_id": "C09DR0720PK", "channel_name": "ops-dr-2026-0720-peak",
                "type": "message", "ts": "1784577600.000100",
                "text": "Permit SWP-… live …", "permalink": "…"}]}}
```
  Note `total`/`pagination`/`matches` nesting and the requirement of a user-scoped token in the real product — the simulator replaces that with the single signed-in operator.
- **PagerDuty Events API v2 `enqueue` (documented):** request `{"routing_key":"…","event_action":"trigger","dedup_key":"DR-2026-0720-PEAK/OPR-GRID-311","payload":{"summary":"…","source":"FlexBroker","severity":"critical","component":"BESS-ATX-01","custom_details":{…}}}` → `202 {"status":"success","message":"Event processed","dedup_key":"DR-2026-0720-PEAK/OPR-GRID-311"}`; invalid input → `400 {"status":"invalid event","message":"Event object is invalid","errors":["length of 'payload.summary' is greater than the maximum allowed length 1024"]}`.
- **OpenADR 2.0b `oadrDistributeEvent`/`eiEvent` (documented field set; XML, not JSON):** `eventDescriptor.eventID`, monotonic `modificationNumber` + `modificationReason` on modification, `eventStatus` from the closed set `far|near|active|completed|cancelled`; `eiActivePeriod` `dtstart`/`duration` plus `properties.x-eiNotification`; `eiEventSignals` `signalName` + `signalType` + `currentValue`; `eiTarget` `venID|groupID|resourceID`. Cancellation is expressed as `eventStatus: cancelled` with an incremented `modificationNumber` — the source pattern behind `withdraw_grid_advisory`, and permission-style response (`optIn`/`optOut`) is *not* modeled here because the broker does not accept or grant tenant consent.
- **Unverified for this build:** there is no public vendor API for campus curtailment-quota allocation or versioned campus advisories; those records, their status vocabularies, IDs and error envelopes are FlexBroker-local adaptations to be designed by Draft, keeping the shared event/campus/feeder/pool identifiers and MW/MWh/time facts intact.