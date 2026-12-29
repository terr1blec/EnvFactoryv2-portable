## 1. Direction

YardDispatch is the dispatch yard of the WorkshopHire ecosystem: it turns one confirmed BenchBook booking version into exactly one delivery job and one collection job, assigns yard vehicles and drivers, and publishes a booking-version-scoped dispatch standing (`RELEASED` / `DELIVERED` / `COLLECTED` / `BLOCKED`, plus one return condition code) that DepositLedger can act on and BenchBook can read back. The gap it fills: nobody in the ecosystem currently converts a hire promise into scheduled, resourced physical movements with an auditable standing that decides whether the deposit is released or deducted — and it must do so once per booking, across a date amendment.

## 2. Overview

**Operator:** the dispatch coordinator at WorkshopHire's counter and yard (14 Water Street, Troy, New York; America/New_York; yard open 07:30–17:00 Mon–Sat). **Upstream fact:** a confirmed BenchBook version for `WH-2026-0718` (Riverside Renovations, St. Agnes Lofts, 8 State Street, Troy; `SCAFF` 6.0 m alloy tower + `POWER` 3.5 kVA generator; hire 2026‑07‑21 08:00 → 2026‑07‑24 16:00 local). **Downstream effects:** a dispatch standing published to BenchBook and DepositLedger, and a return condition code on collection.

**Two connected workflows.** (a) *Release:* read the current confirmed version, schedule a delivery job (21 Jul 07:30–09:00 local) and a collection job (24 Jul 15:00–17:00 local), assign a vehicle and driver, publish `RELEASED`; then `DELIVERED` on 21 Jul and `COLLECTED` + condition on 24 Jul. (b) *Amendment:* the client extends the hire to Saturday 25 July; the operator reschedules the **existing** collection job in place against the new version and the standing is republished under it — never a second collection job, never a second standing.

**Source basis and limitations.** No public vendor API exists that models tool/equipment hire dispatch with deposits, return condition grading and numbered booking versions; that layer is WorkshopHire business logic from the brief. For the neutral mechanics — a scheduled job with a time window, a pickup-type job, task dependencies, worker assignment, completion with a success flag, in-place update — the closest documented public contract is **Onfleet's API v2 Tasks/Workers reference (docs.onfleet.com)**. This run had no network access and no search/extract tools, so Onfleet facts below are stated from knowledge of that public reference and every field-level claim I cannot vouch for is marked *unverified*. Onfleet's four task states (`0` unassigned, `1` assigned, `2` active, `3` completed) and its pickup/dropoff distinction do **not** equal the shared WorkshopHire dispatch catalog; that mapping is an adaptation, not vendor behaviour. Nothing here should be read as Onfleet endorsing hire conditions, deposits or versioning.

**Explicit exclusions.** YardDispatch does not create, amend or cancel bookings, does not compute, hold, settle or deduct money, does not choose deposit outcomes from a condition code (it only publishes the code), and does not own client records. Gate codes and site contacts are read from BenchBook and carried on the job; they are never edited here.

## 3. Entities

**DispatchJob** — one physical movement. Owner: YardDispatch. Two per booking at most, for the life of the booking reference.
- `job_ref` (local public identifier, e.g. `YD-J-0001`; Onfleet's analogue is the `id`) and the shorter human-quotable `short_code` (Onfleet `shortId` is a short unique string usable in place of the long id — *pattern unverified*).
- `kind`: `DELIVERY` | `COLLECTION` — local closed pair. Onfleet models the same distinction with `pickupTask: false` (dropoff) vs `pickupTask: true` (pickup at the destination); the collection job is a `pickupTask` at the site. *Adaptation:* local `kind` is the operator-facing name.
- `booking_reference` (external business key, e.g. `WH-2026-0718`) — the stable identity used for all downstream keying. Job identity is **booking-scoped, not version-scoped**: a new BenchBook version must never mint a second job.
- `scheduled_version` — the BenchBook version the job's current window was set against; refreshed in place on amendment.
- `window_start` / `window_end` — instants, stored UTC (RFC 3339 / ISO 8601), displayed America/New_York. Onfleet's `completeAfter` / `completeBefore` are Unix epoch **milliseconds**; that unit is consequential and must not be confused with seconds.
- `destination` — site address (`8 State Street, Troy, New York`), plus `site_contact_name`, `site_contact_phone`, `gate_code` copied from the confirmed version. Gate code is a restricted field (see Rules).
- `category_codes` — read-only copy of the version's equipment categories (`SCAFF`, `POWER`, and `LIGHT` in the shared catalog) for load planning; never an eligibility decision by YardDispatch.
- `vehicle_id`, `driver_id` — nullable until assigned.
- `job_state` — local state of the individual move (`SCHEDULED`, `ASSIGNED`, `COMPLETED`, `BLOCKED`, plus an overdue marker derived from time). Internal mapping to Onfleet `state` 0–3 is a local convenience.
- `completion` — nullable object: `completed_at` instant, `outcome` (`DELIVERED` / `COLLECTED`), `condition_code` (collection only), `note`, `recorded_by`. Onfleet's complete call takes `success` (boolean) plus `notes` and an optional `completionDetails` object; the *exact* `completionDetails` sub-fields (photo/signature upload ids) are **unverified** and are not required here.
- `dependencies` — the collection job depends on the delivery job (Onfleet supports task `dependencies` as an array of task ids). *Adaptation:* the dependency is enforced as a business precondition (see Rules), not as an autodispatch hint.
- `notes`, `created_at`, `updated_at`, `revision` (monotonic per job, for correction ordering).

**DispatchStanding** — the single record published downstream. Owner: YardDispatch; consumed read-only by BenchBook and DepositLedger.
- Identity: `booking_reference` + `benchbook_version` (the shared version identity — supplied contract, not re-derived here).
- `dispatch_state`: one of `RELEASED`, `DELIVERED`, `COLLECTED`, `BLOCKED` — the shared closed catalog; all four must exist.
- `condition_code`: `CLEAN` | `WORN` | `DAMAGED` | `MISSING` — present only when `dispatch_state = COLLECTED`; absent/null otherwise.
- `delivery_job_ref`, `collection_job_ref` (nullable before creation), `delivery_completed_at`, `collection_completed_at`, `block_reason` (present only when `BLOCKED`), `published_at`, `standing_revision` (local ordering metadata; **not** part of the shared identity — see Rules on corrections).
- Exactly one standing row per booking at a time. It is **absent** until the booking is released (an unsent draft has no downstream presence).

**Vehicle** — yard fleet record (local; no vendor contract verified for fleet management).
- `vehicle_id`, `registration_plate` (e.g. `YD-1042`, NY plate), `vehicle_type` (`FLATBED` | `BOX` | `VAN` — local catalog), `load_bed_length_m` (decimal metres, e.g. 4.5), `payload_kg` (integer, e.g. 3500), `tail_lift` (boolean), `status` (`AVAILABLE` | `OUT` | `MAINTENANCE`), `home_yard` (14 Water Street). Never holds booking or money data.

**Driver** — YardDispatch staff record.
- `driver_id`, `name`, `mobile`, `authorised_vehicle_types` (subset of the vehicle-type catalog — deliberately a yard authorisation list, not a legal licence determination), `shift` (07:30–17:00 Mon–Sat), `status` (`AVAILABLE` | `OFF` | `SICK`).

**DispatchEvent** — append-only audit of every standing/job transition: `event_id`, `booking_reference`, `benchbook_version`, `job_ref` (nullable for booking-level events), `from_state`, `to_state`, `reason_code` (nullable), `actor`, `occurred_at`, `note`. Corrections are new events; nothing is erased.

**Block reason code** (local catalog, makes `BLOCKED` auditable for the accounts clerk): `SITE_LOCKED`, `GATE_CODE_REJECTED`, `NO_SAFE_ACCESS`, `CONTACT_UNREACHABLE`, `VEHICLE_BREAKDOWN`, `DRIVER_UNAVAILABLE`, `LOAD_REJECTED`.

## 4. Tools

Local names are the dispatch coordinator's vocabulary; suppliers of verified shapes are noted. All refusals are atomic — nothing is created, moved or published unless the whole operation validates.

**Read upstream (BenchBook, read-only)**
1. `list_ready_bookings()` — 0 params. Confirmed BenchBook versions for hire windows in the near term (bounded horizon, e.g. the next 14 days) that have no YardDispatch job yet. Returns per row: booking reference, version, client, site address, hire window, category codes, and **readiness flags** `has_site_contact` / `has_gate_code`. Deliberately scoped; there is no unscoped "all bookings" call.
2. `get_booking(booking_reference)` — returns the **current confirmed** version only, echoing the requested reference, plus `superseded_versions` count/list so a stale print-out is detectable. Must never return a different reference's booking, and must not blend an older version's site details into the current one (Onfleet analogue: `GET /v2/tasks/{id}` returning one object; there is no version concept in the source — this is business logic).

**Schedule and resource**
3. `schedule_jobs(booking_reference, delivery_start, collection_start)` — 3 params. Reads the current confirmed version at call time (never trusts a caller-supplied version or remembered details), validates, then atomically creates the delivery job and the collection job with the dependency set, copying site contact, gate code, categories and address. Window ends are derived by yard policy (delivery 90 min, collection 120 min). *Effects:* two job rows, both `SCHEDULED`; no standing published yet. *Refusals (no partial creation — if the collection window is invalid the delivery job is not created):* version missing `site_contact` or `gate_code` (naming the missing fields); booking reference unknown; the booking's confirmed version changed between read and write; a job already exists for the booking reference (idempotent refusal returning the existing job refs rather than duplicating); window outside yard hours or on a Sunday; window not anchored to the hire window; collection window starting before the delivery window ends. Onfleet analogue: `POST /v2/tasks` with `completeAfter`/`completeBefore` (epoch ms), `pickupTask`, `dependencies`, `destination`, `recipients`, `notes`.
4. `assign_job(job_reference, vehicle_id, driver_id)` — 3 params. Assigns both resources to one job. *Refusals:* unknown job/vehicle/driver; vehicle status not `AVAILABLE`; driver not `AVAILABLE`; driver's `authorised_vehicle_types` lacks the vehicle type; vehicle or driver already committed to an overlapping window on another booking; job already `COMPLETED`/`BLOCKED`; job's booking standing is `BLOCKED`. Onfleet analogue: assigning a task to an executor/worker (`executor`, `worker` fields); vehicles are a local adaptation.
5. `release_dispatch(booking_reference)` — 1 param. The publish gate. Validates that both jobs exist for the booking reference, both carry complete site access, the delivery job has a vehicle and driver, and the standing is not already published; then writes standing `RELEASED` for the current version and appends a `DispatchEvent`. This is the first and only point at which BenchBook/DepositLedger can see anything.
6. `reschedule_collection(booking_reference, new_collection_start)` — 2 params. Amendment path. Re-reads the current confirmed version, checks the amended hire end date actually moved the collection window, then **updates the existing collection job in place** (window and `scheduled_version`), preserving its `job_ref`, assignment and dependency — and republishes the standing under the new version with an incremented `standing_revision`. *Refusals:* new version's hire **start** differs from the basis the delivery job was scheduled against (material change YardDispatch must not silently absorb); collection job already `COLLECTED` or `BLOCKED`; new window outside yard hours / Sunday; no new version exists (nothing to amend). Onfleet analogue: `PUT /v2/tasks/{id}` partial update of the same task object.

**Execute**
7. `record_delivery(job_reference)` — 1 param. Requires a `DELIVERY` job that is assigned, whose window has opened, and whose booking standing is `RELEASED`; writes completion (`outcome=DELIVERED`) and publishes standing `DELIVERED`. Onfleet analogue: `PUT /v2/tasks/{id}/complete` with `success: true`. No money, no deposit text.
8. `record_collection(job_reference, condition_code)` — 2 params. Requires a `COLLECTION` job, delivery already completed for the same booking reference, standing currently `DELIVERED`, and `condition_code` in the shared four-code set; writes completion and publishes standing `COLLECTED` **plus** the single condition code. Refuses a second completion with a *different* code (correction path is tool 10).
9. `block_dispatch(booking_reference, reason_code)` — 2 params. Allowed only while standing is `RELEASED` and the delivery job is not completed; publishes `BLOCKED` with the reason and freezes the jobs. Refuses from `DELIVERED`, `COLLECTED` or an unpublished booking (see Rules — this is what protects DepositLedger's "no charge when blocked" invariant).
10. `amend_collection_condition(job_reference, condition_code, reason)` — 3 params. Correction of a wrong condition code after `COLLECTED`: appends an event, republishes `COLLECTED` with the new code and an incremented revision. Must not be used to flip a code after the deposit was settled without DepositLedger superseding — flagged for Draft.
11. `void_block(booking_reference, reason)` — 2 params. Correction of a mistaken block (including "blocked the wrong booking reference"): restores standing to `RELEASED`, republished with a higher revision so accounts re-reads instead of treating the release as final. The wrongly-touched booking, if it was cancelled by BenchBook meanwhile, refuses here.

**Observe**
12. `get_dispatch_standing(booking_reference)` — 1 param. The exact publication BenchBook and DepositLedger read: state, `benchbook_version`, condition code or null, job refs, completion timestamps, block reason, `published_at`, `standing_revision`. Returns "not published" (not an empty `RELEASED`) when only drafts exist.
13. `list_board(date)` — 1 param. All jobs on one service date with state, window, booking reference + version, vehicle plate, driver name. **No gate codes, no contact phones** on this view.
14. `get_job(job_reference)` — 1 param. Full job, including the site access contact and gate code, which are exposed only here and only to the signed-in operator.
15. `list_resources(date)` — 1 param. Vehicles and drivers free for that service date, with any committed intervals and conflict flags, so assignment inputs are discoverable without a fleet-wide dump.

*Parameter budget:* 15 tools, three with 3 parameters (`schedule_jobs`, `assign_job`, `amend_collection_condition`); 12/15 = 80% at ≤2 parameters.

## 5. State & Rules

**Standing lifecycle.** `RELEASED → DELIVERED → COLLECTED` is the only forward path; `RELEASED → BLOCKED` is the only block transition. `COLLECTED` and `BLOCKED` are terminal for YardDispatch (only `void_block` reverses a block, and it is a correction, not a business transition). No state exists before `RELEASED`: scheduled-but-unreleased drafts are invisible downstream, so an incomplete dispatch can never look like a release. The four names are the shared closed catalog — do not add a fifth (no `SCHEDULED`, `PENDING` or `CANCELLED` in the published standing; "draft" and "overdue" are local, unpublished markers).

**Version and correction rules (business logic; the source API has no versioning).**
- Identity for everything downstream is `booking_reference` + `benchbook_version`. YardDispatch never accepts a version as an input to a write; it re-reads BenchBook's current confirmed version inside the call and reports which version it used. That is how "it does not copy details from an older version or from another client with a similar name" is enforced.
- A new version supersedes only **future** arrangements. Completed job facts carry forward: a delivery completed under version 2 remains true under version 3, so the standing republished under version 3 still says `DELIVERED` (with the original `delivery_completed_at` and job ref). This is what keeps DepositLedger's "hire started" evidence valid through the 22 July amendment while the charge itself is re-based.
- Amendment keeps cardinality at one collection job and one standing per booking. Two collection jobs, or two standings for the same version, are defects. `standing_revision` (local, monotonic) exists so a superseding publication can be ordered; it must never override the shared version identity.
- Corrections: a wrong condition code is corrected by republishing `COLLECTED` (tool 10); a mistaken block by `void_block` (tool 11); a wrong booking reference is repaired by voiding the block on the wrongly-touched booking and blocking the correct one. Original events remain in `DispatchEvent`.

**Temporal rules (America/New_York, EDT = UTC−4 in July 2026; IANA tzdb; instants per RFC 3339).** Yard hours 07:30–17:00 local, Monday–Saturday; Sundays closed. Derived windows: delivery 90 minutes, collection 120 minutes from the supplied start. Each window must fit entirely inside yard hours, and must be anchored to the hire window: delivery start no earlier than hire start −4 h and no later than hire start +4 h; collection start no earlier than hire end −4 h and no later than hire end +4 h; collection window start after the delivery window end. For `WH-2026-0718` the brief supplies 07:30–09:00 on 21 July and 15:00–17:00 on 24 July, both legal under this rule; the collection window therefore straddles the 16:00 hire end, which is correct and must not be "fixed". Times are validated in UTC and stated in local time; no clock skew or future-event tolerance is introduced (at 2026‑07‑20T13:00:00Z the yard is open and the jobs are simply in the future).

**Resource rules.** One vehicle and one driver cannot be on overlapping windows across all bookings; overlap is by instant interval, not by date. A job may only be released with a fully resourced delivery. Windows that pass without completion mark the job overdue but **do not** auto-block and **do not** change the standing — blocking is an explicit, attributed act with a reason code, because it has a monetary consequence downstream.

**Blocked semantics.** `BLOCKED` is only reachable before the delivery completes. After `DELIVERED`, the hire has started, so the "no hire charge may be captured" consequence must not be triggerable; a failed collection after delivery leaves the standing at `DELIVERED` and needs escalation (see Unknowns). While blocked, scheduling, assignment, release and completion calls refuse for that booking reference.

**Site access handling.** `site_contact_name`, `site_contact_phone` and `gate_code` are ingested from the confirmed version and never editable here; missing values are a hard refusal at scheduling (this is exactly the opening gap in BenchBook's version) and are excluded from `list_board`. Changing a gate code is BenchBook's job; YardDispatch re-reads it on the next version.

**Unknowns left to Draft.** (1) Whether `record_delivery` should require the window to have opened or merely an assignment — I propose the former; the brief is silent. (2) The stuck-collection exception after `DELIVERED` (a fifth state is forbidden by the shared catalog, so any answer is a local convention). (3) Whether `amend_collection_condition` must be gated on DepositLedger not yet having settled — YardDispatch cannot see settlement, so Draft must decide whether the publication revision alone is sufficient. (4) Exact error envelope (Onfleet returns JSON errors with a message and HTTP status 400/401/404/429; the exact keys are **unverified**, so define local refusals).

## 6. Reference Data

**Shared catalogs that must be implemented in full (closed):** equipment categories `SCAFF`, `POWER`, `LIGHT` (read-only; `SCAFF` and `POWER` on the opening booking); return condition codes `CLEAN`, `WORN`, `DAMAGED`, `MISSING`; dispatch states `RELEASED`, `DELIVERED`, `COLLECTED`, `BLOCKED`. The condition codes are a WorkshopHire business catalog, not a vendor enum — no public standard for equipment condition grading was verified.

**Local catalogs (simulator choices):** job kinds `DELIVERY`/`COLLECTION`; vehicle types `FLATBED`/`BOX`/`VAN`; job states `SCHEDULED`/`ASSIGNED`/`COMPLETED`/`BLOCKED` (+ derived overdue); block reason codes listed in Entities.

**Prerequisite records to seed** (illustrative; Draft settles the actual fixture set):

| Vehicle | Type | Plate | Bed m | Payload kg | Tail lift | Status |
|---|---|---|---|---|---|---|
| `YD-V-01` | FLATBED | YD-1042 | 4.5 | 3500 | no | AVAILABLE |
| `YD-V-02` | FLATBED | YD-4488 | 3.6 | 2500 | yes | AVAILABLE |
| `YD-V-03` | BOX | YD-2077 | 3.0 | 1800 | yes | AVAILABLE |
| `YD-V-04` | VAN | YD-3310 | — | 900 | no | MAINTENANCE |

| Driver | Mobile | Authorised types | Shift | Status |
|---|---|---|---|---|
| Marcus Bell | +1 518 555 0142 | FLATBED, BOX | 07:30–17:00 Mon–Sat | AVAILABLE |
| Dale Ortiz | +1 518 555 0177 | FLATBED, BOX, VAN | 07:30–17:00 Mon–Sat | AVAILABLE |
| Rosa Nguyen | +1 518 555 0193 | BOX, VAN | 07:30–17:00 Mon–Sat | AVAILABLE |

A flatbed with a 4.5 m bed and 3,500 kg payload is the natural carrier for the 6.0 m alloy tower (sectional) plus the 3.5 kVA generator; the VAN/BOX entries exist so that an under-capacity assignment is a real refusal rather than a foregone conclusion. Mutable peer-owned records (BenchBook bookings and versions, and the deposit/charge standing YardDispatch only reads back) arrive exclusively through the read tools above — seed examples are not a closed eligibility catalog, and YardDispatch must never assume a booking list is exhaustive beyond its declared horizon.

## 7. Response Examples

Verified source shapes were not fetched in this run; the following are stated from the Onfleet v2 Tasks reference and should be re-checked by Code before being described as vendor-contractual. Where a field is uncertain it is marked.

**Onfleet `POST /v2/tasks` → 200, task object (shape; values illustrative):**
```json
{
  "id": "6Q9hF3w2rT0aB1cD2eF3gH4",
  "shortId": "a1B2c3D4",
  "timeCreated": 1784552400000,
  "timeLastModified": 1784552400000,
  "state": 0,
  "pickupTask": false,
  "completeAfter": 1784633400000,
  "completeBefore": 1784638800000,
  "dependencies": [],
  "destination": { "address": { "unparsed": "8 State Street, Troy, New York" } },
  "recipients": [{ "name": "Riverside Renovations site contact", "phone": "+1..." }],
  "quantity": 1,
  "notes": "WH-2026-0718 delivery - 6.0 m alloy tower + 3.5 kVA generator",
  "worker": null
}
```
Consequential points: time fields are **epoch milliseconds**; `state` is an integer enum (0–3) not a string; `worker` is null until assignment; `pickupTask: true` distinguishes the collection task, which additionally carries `dependencies: ["<delivery task id>"]`. The two window values above are derived from the opening facts (21 Jul 07:30–09:00 local = 11:30–13:00 UTC); the collection pair would be 1784919600000 / 1784926800000 (24 Jul 19:00–21:00 UTC). *Address sub-fields (`number`/`street`/`city`/`state`/`postalCode`/`country`) exist alongside `unparsed`; exact nesting unverified in this run.*

**Onfleet `PUT /v2/tasks/{id}/complete` → 200, same task object with `state: 3`.** Request body is `{ "success": true, "notes": "…" }` with an optional `completionDetails` object; the sub-fields of `completionDetails` (photo/signature upload ids) are **unverified** and are not needed for the `CLEAN`/`WORN`/`DAMAGED`/`MISSING` code, which is YardDispatch business data.

**Onfleet list/pagination:** job listing is time-range-parameterised rather than cursor-paginated in the reference I know; pagination behaviour for workers/vehicles is **unverified**. That is precisely why every YardDispatch list tool takes a date or a horizon rather than returning a fleet-wide or all-bookings dump.

**Local record/list/risk shapes are left to Draft.** No vendor response defines a dispatch standing, a return condition code, a block reason or a booking version, so the standing JSON, error envelope, refusal codes and board rows must be designed locally: keep `booking_reference` + `benchbook_version` as the identity keys, keep `condition_code` null except on `COLLECTED`, keep `block_reason` present only on `BLOCKED`, keep gate codes off list views, and keep audit/ordering metadata (`standing_revision`, `published_at`) clearly outside the shared identity so no peer is obliged to interpret it.