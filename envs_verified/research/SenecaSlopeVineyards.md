## 1. Direction

**SenecaSlopeVineyards** — the grower-side counterpart to KeukaCrushHouse: a vineyard manager's console that owns grower SSV-01, six planted blocks and the versioned harvest tickets that carry a picked load's block, pick date, dock-acceptance instant, net short tons and delivery Brix into the crush house's lot records.

## 2. Overview

The operator is the vineyard manager of Seneca Slope Vineyards on the east shore of Keuka Lake (Finger Lakes, Yates County, NY) during the 2026 crush (2026‑09‑03 to 2026‑10‑16). Two connected workflows are in scope: (a) recording a picked load against an owned block and exporting a **DELIVERED** harvest ticket to Keuka Crush House, which is the only evidence by which the crush house learns the grower, block, variety, pick date, delivery instant, net weight and Brix behind a crush lot; and (b) correcting or withdrawing that ticket by exporting a higher `ticket_version` or a terminal **VOID** version, because the crush house never silently inherits a local edit ("no member owns another's records"). Readback of current and historical ticket versions and of the vineyard's own block/grower reference data completes the surface.

**Source basis and limitation.** No vendor product or public API specification defines a wine-grape harvest ticket. Commercial viticulture systems (GrapeLink, vintrace, Vinifera) capture "grape intake and weighbridge data" and let harvest events "tag back to a contract", but they publish no open request/response contract for a grower-emitted ticket ([vintrace/GrapeLink integration note](https://www.vintrace.com/fr-FR/client-stories/vineyard-management-enhanced-with-vintrace-and-grapelink-integration/), [Vinifera contracts page](https://viniferavineyardmanagement.com/features/contracts)). New York's weighmaster statute covers certified weight tickets for coal, coke, feed, fertilizer, lime and household goods by weight — **not** grapes ([NYS Agriculture & Markets, Weighmaster Licensing](https://agriculture.ny.gov/weights-and-measures/weighmaster-licensing)). So this environment is a **business-model adaptation**: record shape, versioning and enums come from the ecosystem's fixed wire contract, and the *physical quantities* on it are grounded in documented lab/regulatory practice (below). Nothing here should be presented as a vendor endpoint.

**Scope exclusions (once):** no crush lots or lot IDs, no sample orders, no lab results, no label registrations or SLA records, no purchase orders or confirmations, no carrier/custody records beyond the delivery instant already on the wire, no invoicing, pricing, settlement or payment (no member in this ecosystem holds a grape-payment record; the ticket is not an invoice), and no cellar/production records.

## 3. Entities

### 3.1 Grower (owned: SSV-01)
| Field | Type / constraint | Notes |
|---|---|---|
| `grower_id` | string, exact, `SSV-01` | Fixed shared reference value; placed on every ticket as `grower_id`. |
| `name` | string, `Seneca Slope Vineyards` | Shared reference name, exact. |
| location / region attributes | strings | Yates County, NY, east shore of Keuka Lake. |

The grower record is single-entity in this environment; it is a prerequisite for authoring any ticket and is never transmitted as a name/address — the wire carries only `grower_id`. (Contrast: the crush house's federal materials-received record must show "the date of receipt, the quantity received, the name and address from whom received" under [27 CFR 24.315](https://www.law.cornell.edu/cfr/text/27/24.315); that obligation sits on Keuka Crush House's side and does not extend this member's wire.)

### 3.2 Block (owned: SSV-BLK-01 … SSV-BLK-06)
A planted vineyard block is the smallest unit a ticket can name. Only one block's attributes are fixed by the brief; the rest are unsourced (see §6).

| Field | Type / constraint | Notes |
|---|---|---|
| `block_id` | string, one of `SSV-BLK-01`…`SSV-BLK-06`; exact | Sent as `block_id`. |
| `variety` | string | Sourced only for `SSV-BLK-03`: **Riesling**. |
| `acreage` | decimal, acres | Sourced only for `SSV-BLK-03`: **2.4 acres**. |
| `grower_id` | FK → Grower | All six blocks belong to SSV-01. |
| planted year / rootstock / location detail | optional | Unstated by the brief; local reference data only. |

A block reference is **local eligibility evidence**: a ticket may name only one of these six blocks, and the block's variety is what the ticket's `variety` field should agree with. The block is not a lot and carries no crush or chemistry state.

### 3.3 Harvest ticket (owned: `ticket_id` versions)
One business ID per picked/delivered load; each export emits one immutable **version** of that ID. Field contract is fixed by the handoff:

| Wire field | Type / constraint |
|---|---|
| `ticket_id` | string, business ID; opening form `HT-2026-0040` (pattern `HT-YYYY-NNNN` is observed, allocation otherwise local) |
| `ticket_version` | integer ≥ 1 |
| `previous_version` | integer or `null`; `null` only on version 1; otherwise the immediately preceding version number of the same `ticket_id` |
| `status` | closed enum `DELIVERED` \| `VOID` — there is **no wire draft state** |
| `grower_id` | string, exact (`SSV-01`) |
| `block_id` | string, one of the six owned blocks |
| `variety` | string (grape variety, e.g. `Riesling`) |
| `pick_date` | calendar date, `America/New_York`, within 2026‑09‑03 … 2026‑10‑16 |
| `delivered_at` | date-time instant (timezone-aware); the crush-house dock acceptance at which grape custody passes to Keuka Crush House |
| `net_weight_tons` | number, **US short tons**, three decimals (1 short ton = 2 000 lb, the unmodified "ton" of [NIST HB 44 App. C](https://www.nist.gov/document/nist-hb-44-2024-appendix-c-general-tables-units-measurement)) |
| `brix` | number, degrees Brix, one decimal; 1 °Bx = 1 g sucrose per 100 g solution, determined refractometrically ([Brix definition](https://en.wikipedia.org/wiki/Brix); [Cornell Craft Beverage Lab — Brix by refractometry](https://cals.cornell.edu/cornell-agritech/our-expertise/craft-beverage-production/craft-beverage-analytical-lab/juice-analyses)) |

Relationships: ticket → grower (many-to-one), ticket → block (many-to-one), ticket versions → ticket (many-to-one, totally ordered by `ticket_version`). `ticket_id` is the only identifier this member allocates; **it must never be a lot ID** — `LOT-2026-031` belongs to Keuka Crush House and the wire has no lot field.

### 3.4 Unsent ticket draft (local only)
Because the wire enum has no draft status, a not-yet-exported ticket is a purely local record that does not exist for Keuka Crush House. Its shape, draft numbering and lifetime are Draft's choice; it must be discardable without residue and must not consume a `ticket_id`/`ticket_version` that was never exported (or, if it does, the ID must be reusable so no version gap appears on the wire).

## 4. Tools

No vendor endpoints exist to mirror; the following are the **capabilities** the core workflows require. Local names, defaults, envelopes and pagination belong to Draft.

**A. Author a ticket for a picked load.** Preconditions: grower `SSV-01` and one of the six blocks resolve; `variety` consistent with the named block; `pick_date` inside the 2026 harvest window; `delivered_at` is not later than the console's current instant (a dock acceptance cannot be asserted before it happens) and not earlier than the load's pick. Effects: a local draft (not visible to the peer) that can be edited or discarded freely. Refusals: unknown block/grower, date outside the window, `delivered_at` before `pick_date`, negative/zero weight, Brix outside a sane juice range.

**B. Export a DELIVERED version (`export_harvest_ticket`, fixed produce tool).** Emits `ticket_version` 1 with `previous_version: null` for a new `ticket_id`, or the next version for a correction (see C). Preconditions: the draft satisfies A; no version of this `ticket_id` is already VOID (VOID is terminal); the exact same version has not already been exported (a re-export of an identical version is a duplicate — refuse with a native error and write nothing, never a silent second copy). Effect: the version becomes immutable local evidence and is the peer's current knowledge of that ticket. There is no dispatch confirmation, receipt or acknowledgment in the contract, so no tool may imply one.

**C. Correct a ticket.** Same produce tool, higher `ticket_version`, `previous_version` naming the version being corrected, and the complete payload again (every key present, as the contract's payload is flat and complete):
- **Weight or Brix correction** — new version must preserve `pick_date` and `delivered_at`; only `net_weight_tons`/`brix` change.
- **Wrong block, pick_date or delivered_at** — new version changes those fields; the prior version is superseded and **not counted** in local production tallies (the corrected version's values are the ones attributed to the block/date).

**D. Withdraw a mistaken ticket.** Same produce tool, `status: VOID`, with `previous_version` naming the version retired and the payload repeating **that version's** values; terminal — no further version, correction or re-issue of that `ticket_id` may follow. The peer's only knowledge of the withdrawal is this version.

**E. Readback.** (i) list current tickets with filters for block, pick-date window, status and grower; (ii) fetch one `ticket_id`'s full version history ordered by `ticket_version`, retaining every wire value exactly, including superseded versions and the VOID version. Readback must not re-derive, re-round or re-label stored values; date-time readback may normalize the offset spelling while preserving the instant.

**F. Discard an unsent draft.** Removes the local record so it never reaches the peer; the estate's opening ticket `HT-2026-0040` is already exported and must not be discardable.

**G. Reference readback.** Grower `SSV-01`, the six blocks with acreage/variety, and the units/variety catalogs in §6 — the discovery input for A and the validation input for C.

Omitted as peripheral: any create/update/delete of grower or block master data beyond what reference readback needs, any carrier, lot, sample, pricing, or settlement operation.

## 5. State & Rules

**Version chain (contract).** For one `ticket_id`, the highest `ticket_version` is current; `previous_version` must equal the immediately preceding version of that same ID and is `null` only on version 1. Versions are immutable once exported; a higher version supersedes earlier versions only for the fields it changes, and the peer preserves every received version.

**Correction scope (contract).**
- Weight/Brix corrections: new version, `pick_date` and `delivered_at` preserved verbatim.
- Wrong `block_id`, `pick_date` or `delivered_at`: new version with those fields changed; the prior version is superseded and not counted. This is the only path for a *wrong block* — a block reference cannot be edited in place, and there is no delete.
- Ticket recorded in error: VOID version, values repeated from the version it retires, terminal. VOID must not be used to "correct" a ticket whose load actually happened — that is C. After VOID, the estate's records show the load as withdrawn; the peer sees only the VOID version.
- A correction to a ticket whose successor is already VOID is impossible (VOID terminal). A correction must also not contradict the known predecessor: a version cannot claim `previous_version` 1 while also asserting it is version 1, cannot skip version numbers, and cannot change `ticket_id`, `grower_id` or resurrect a VOID.

**Custody and evidence boundary.** Grape custody passes to Keuka Crush House on the dock acceptance recorded at `delivered_at`; the ticket is the grower's counterpart evidence of that event, not proof of the crush house's subsequent weighing, pressing or lot creation. The crush house owns lot IDs, the press date and the official received-quantity record ([27 CFR 24.315](https://www.law.cornell.edu/cfr/text/27/24.315)); this console may not create, cite or infer a lot ID, and nothing here authorizes release, registration or sale.

**Brix is not lot chemistry.** The ticket's single `brix` is the grower's delivered-grape reading. The lot's juice chemistry is separate evidence owned by Finger Lakes Wine Lab against `LOT-2026-031` (Brix, TA as g/L tartaric acid at pH 8.2, pH, YAN by enzymatic assay — [Cornell Craft Beverage Lab](https://cals.cornell.edu/cornell-agritech/our-expertise/craft-beverage-production/craft-beverage-analytical-lab/juice-analyses)). The two numbers legitimately differ (opening ticket 21.4 °Bx vs the illustrative future lab result 21.6 °Bx), and neither overrides the other; a later lab Brix must never rewrite a ticket or vice versa.

**Commercial weight.** Delivered Brix is consequential because commercial grape contracts are routinely priced per ton with Brix-band bonuses/penalties ([Vintners Advantage grower-contract features](https://www.vintnersadvantage.com/grower-contracts)) — but this ecosystem contains no price, contract or settlement record, so no tool here computes value.

**Temporal rules.** `pick_date` is an `America/New_York` calendar date within 2026‑09‑03 … 2026‑10‑16; `delivered_at` is a full instant, must not precede `pick_date`, and must not be in the future relative to the console's current instant. Opening instant is 2026‑09‑09T13:00:00+00:00 (09:00 EDT), so the opening ticket's 2026‑09‑08T11:20:00‑04:00 delivery is valid history while any 2026‑09‑09 or later delivery is not yet assertable. **Unknown:** the brief sets no cut-off after which a ticket may no longer be corrected once the crush house has worked the load; absent such a rule, corrections stay available until VOID, and Draft should not invent a window.

**Unsent drafts.** A draft is invisible to the peer and freely editable/discardable; the only way a ticket becomes the crush house's knowledge is an explicit export. No local edit ever propagates.

**Simulator choices to keep marked as such:** refusing `delivered_at` in the future; requiring ticket `variety` to match the block's planted variety; the pattern `HT-YYYY-NNNN`; enforcing `pick_date` inside the harvest window as a write-time check rather than a warning.

## 6. Reference Data

| Table | Entries needed | Why |
|---|---|---|
| Grower | `SSV-01` — Seneca Slope Vineyards (Yates County, NY; east shore of Keuka Lake) | Prerequisite for every ticket; supplies `grower_id`. Single-row. |
| Blocks | `SSV-BLK-01` … `SSV-BLK-06`; `SSV-BLK-03` = **Riesling, 2.4 acres**; the other five have **unstated** variety/acreage | Only legal `block_id` values; `SSV-BLK-03` authored the opening ticket's Riesling delivery. |
| Grape varieties | `Riesling` (sourced); other Finger Lakes plantings (Chardonnay, Cabernet Franc, Gewürztraminer, Pinot Noir) are plausible local additions, **not sourced** | Validates `variety`; must not be presented as a closed catalog because the brief fixes only one block's variety. Mark unknown rather than fabricate per-block assignments in the report; Draft may choose them as local data. |
| Units | US short ton = 2 000 lb (net weight, 3 decimals) [NIST HB 44 App. C](https://www.nist.gov/document/nist-hb-44-2024-appendix-c-general-tables-units-measurement); °Brix = g sucrose/100 g, refractometric, 1 decimal [Brix](https://en.wikipedia.org/wiki/Brix); harvest window 2026‑09‑03…2026‑10‑16; zone `America/New_York` | Rounding, vocabulary and date allocation on the wire. |
| Wine-region context | Finger Lakes AVA, established October 1982, ~10 790 producing acres of which 832 acres Riesling (2024 NYWGF vineyard report); Riesling is the region's signature variety; deep lakes moderate the cool climate [Finger Lakes Wine Alliance quick facts](https://fingerlakeswinealliance.com/quick-facts/) | Explains why a Keuka Lake estate ships Riesling to a custom crush; **context only** — appellation and vintage are registration fields held by Keuka Crush House and NewYorkSLA, not by this wire. |
| Peer-owned, non-authoritative here | Winery license `NY-WIN-0142` (Keuka Crush House); distributor account `HWM-014`; product `KCH-DRY-RIESLING`; lot `LOT-2026-031` | These are references *other* members need. This console holds them, if at all, only as read-only context; it must not write them or place them on a harvest ticket. |
| Chemistry magnitudes (for sanity bounds only) | Finger Lakes Riesling harvest YAN averaged 91.8 mg/L across 62 commercial vineyards ([AJE 64:485](https://www.ajevonline.org/content/64/4/485)); ~150 mg/L commonly cited as the healthy-fermentation minimum ([WineBusiness YAN calculator](https://www.winebusiness.com/calculator/winemaking/calc/2114/)) | Any Brix/weight sanity range should sit inside real 2026 Finger Lakes Riesling values (≈19–23 °Bx; loads of a few short tons per pick). |

No eligibility catalog, fee schedule or conversion table is needed: this member performs no classification or calculation, only validation against its own blocks and the harvest calendar.

## 7. Response Examples

The harvest-ticket **request/response shapes are unverified as a vendor API** and must come from the supplied handoff contract, whose opening record already fixes every key and value:

```
HT-2026-0040 · ticket_version 1 · previous_version null · status DELIVERED
grower_id SSV-01 · block_id SSV-BLK-03 · variety Riesling
pick_date 2026-09-08 · delivered_at 2026-09-08T11:20:00-04:00
net_weight_tons 4.62 · brix 21.4
```
(present and processed at opening; every key is required, `previous_version` is `null` only here, and each later version repeats the full key set with the next `ticket_version`.)

A VOID version differs from the above only in `status: "VOID"`, `ticket_version`, `previous_version`, and byte-identical repetition of the retired version's `grower_id`/`block_id`/`variety`/`pick_date`/`delivered_at`/`net_weight_tons`/`brix`. The illustrative later wire values in the shared facts (e.g. the lab result for `SO-2026-0112`, `REG-2026-0014`, `PO-2026-0451`, `OC-2026-0088`) are **not** events at opening and are not this member's messages; they only show how a future ticket's block, pick date, weight and Brix will be consumed downstream.

Local list/readback, draft and error JSON (including the duplicate-export refusal and unknown-block validation error) are simulator-local and left to Draft; no field beyond the contract's keys may be added to the exported ticket, and no lot ID, price, contract or carrier reference may appear on it.