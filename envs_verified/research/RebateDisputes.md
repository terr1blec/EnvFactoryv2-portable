# RebateDisputes — disputed-amount register and attestation of the NEG vendor determination

## 1. Direction

A single dispute-analyst register for Halbrook Components' NRB-2026-Q2 rebate claim: it holds the documented Negley determination on `DSP-2026-014` (2026-07-16), lets the analyst attest it `upheld`/`rejected` with an eligible-quantity figure, author and server-stamped time, and emits the one portable payload (`attested_eligible_qty` 1070 or 1010) that opens or closes POL-4471-03 to rebate. It fills the gap between dock inspection and the reconciliation sheet: nobody else in the ecosystem may convert a vendor determination into eligibility.

## 2. Overview

Operator: the dispute analyst on the procurement shared-services desk in Cedar Rapids (America/Chicago), at the fixed opening clock 2026-07-20T14:00:00Z = Mon 2026-07-20 09:00 CDT. Two connected workflows, both completing inside this member: (a) **read the register** — find `DSP-2026-014` (NEG) and the HLX decoy `DSP-2026-011`, read the 2026-07-16 determination on the NEG case, confirm the HLX case has no determination; (b) **attest** — record `upheld` with `attested_eligible_qty` 1070 (or `rejected` with 1010), author string and register timestamp, then read the record back independently and hand `dispute_id` / `attested_at` / `attested_eligible_qty` to RebateGrid. Recovery: a wrongly keyed outcome is corrected by a **new superseding attestation**, never by editing the recorded one.

Source basis: this register has **no public vendor API**. Its lifecycle shape is grounded in the Stripe REST API Disputes resource (Stripe API reference, *Disputes* — `GET /v1/disputes/{id}`, `POST /v1/disputes/{id}` evidence submission, `POST /v1/disputes/{id}/close`, `GET /v1/disputes` list; the resource has been stable for years, no version pin was verifiable offline), which documents a dispute id, an amount, an `evidence_details.due_by` clock, a closed `status` vocabulary and a one-way close. Everything else here — `determination_received`, `upheld`/`rejected`, `attested_eligible_qty`, `attested_by`, `attested_at` — is the **supplied shared contract**, not Stripe vocabulary, and is treated as fixed input.

Scope and exclusions once: this member does not compute rebate dollars, tier or rate (RebateGrid owns that), does not say what arrived (RebateReceipts), does not write cells, send mail or post claims. Determination intake for future disputes, vendor correspondence and multi-level appeals are out of scope.

**Brief conflict, reported and resolved:** the shared facts state "2,470 units / Tier 2 / **2.0%** -> USD 2,037.36", but Tier 2 is defined as **3.5%** and the workflow's alternate path states "Tier 2 at 3.5%, with lines 957.60 / 336.00 / 441.88 / 301.88 and total 2,037.36". Arithmetic agrees with 3.5%: 570×48 = 27,360; 200×48 = 9,600; 1,010×12.50 = 12,625; 690×12.50 = 8,625 → 58,210 × 3.5% = 2,037.35, and half-up per line gives 2,037.36 (2.0% would give 1,164.20). Resolution for Draft: 2,470 units = Tier 2 = **3.5%** = 2,037.36; the "2.0%" annotation belongs to Tier 1 and is a transcription error. This member computes no rate, so its own behavior is unaffected.

## 3. Entities

**DisputeRecord** (register row; one owner — this member). Opening set is exactly `DSP-2026-014` and `DSP-2026-011`.
- `dispute_id` string, pattern `DSP-YYYY-NNN`, primary key.
- `vendor_code` enum `NEG` | `NEG-F` | `HLX` (confirmed categories).
- `po_line` string — join key to the line table and to RebateOrders/RebateReceipts; formats `POL-4471-03` (NEG), `POL-NF-…` (NEG-F), `POL-HX-…` (HLX).
- `receipt_id` string `RCV-#####` — globally unique across vendors; nullable in general.
- `invoice_no` string, nullable, **per-vendor numbering**: `INV-88120` exists for both NEG and NEG-F, so it never joins anything alone.
- `disputed_qty` integer, whole units, > 0, and necessarily ≤ the rejected quantity on the cited receipt (60 ≤ 190 on RCV-90025).
- `disputed_value_usd` decimal, 2 dp, USD.
- `program_code` string `NRB-2026-Q2` — local addition (the determination names the program); used only to scope lists, not a wire field.
- `line_accepted_qty` integer — **local adaptation**: the accepted quantity on the cited receipt as recorded at determination intake (1010), so the analyst's +60 arithmetic is auditable inside this isolated member. The authoritative accepted figure remains RebateReceipts' fact.
- `status` — the brief fixes the literals `open` and `determination_received`; the post-attestation literal is a local choice (see §5).
- `determination` nullable object — the received vendor determination (see below).
- `attestations` list — append-only history (see below).
- Local technical fields (record layout, created/updated stamps, list cursors/offsets) are left to Draft.

**VendorDetermination** (immutable evidence held on the dispute; never edited in place).
- `received_on` date — 2026-07-16 for DSP-2026-014, before the opening clock.
- `received_from` — name `Mariam Okafor`, address `m.okafor@negley-industrial.example`. The identically named coordinator at `m.okafor@negley-fasteners.example` belongs to NEG-F and must never be read as the determining party for the NEG case.
- `statement` text — the 60 units rejected as damaged on `RCV-90025` count as accepted volume for NRB-2026-Q2 with no replacement shipment.
- `no_replacement_shipment` boolean `true`.
- Withdrawal/correction path: a corrected determination would be a new determination version citing the one it retires; unexercised at open, and not required to complete the workflow.

**Attestation** (the analyst's consequential decision; append-only).
- `attestation_id` string, register-issued, unique.
- `attested_outcome` enum `upheld` | `rejected` — closed vocabulary from the shared contract; nothing else accepted.
- `attested_eligible_qty` integer, whole units, ≥ 0 — the analyst's typed figure, stored **verbatim**, never recomputed or corrected by the register. For `DSP-2026-014`: 1070 when upheld, 1010 when rejected.
- `attested_by` string, non-empty (e.g. `dispute analyst`), echoed verbatim.
- `attested_at` timestamp, ISO 8601 — **server-stamped from the register clock**, never caller-supplied; equals `2026-07-20T14:00:00+00:00` if attested at open, later if attested later. Backdating is impossible because the field has no request home.
- `note` optional string; `supersedes_attestation_id` nullable; `superseded_by_attestation_id` nullable.
- Local verification aids exposed on readback only: `expected_eligible_qty` (= `line_accepted_qty` + `disputed_qty` when upheld, = `line_accepted_qty` when rejected → 1070 / 1010) and `qty_matches_expected` boolean. These are readback evidence, not wire fields.

## 4. Tools

Five focused operations; local names/signatures and envelopes are Draft's. No tool recalculates another member's figures and none writes outside this register.

1. **`list_disputes`** — discover the cases. Inputs: `vendor_code` (optional), `status` (optional), `po_line` (optional), `program_code` (optional), `limit` (default 20, max 100), `offset`. Effect: none. Must return both seeded rows at open — `DSP-2026-014` (`determination_received`, unattested) and `DSP-2026-011` (`open`, no determination) — with one row each: ids, vendor, po_line, receipt, invoice, disputed qty/value, status, `attested_outcome` null at open. Filtering by `vendor_code=NEG` must not surface the HLX decoy.
2. **`get_dispute`** — full independent readback of one case: `dispute_id` (required). Returns the record plus the determination text/author/date and the whole attestation history with the current/superseded marker, `expected_eligible_qty` and `qty_matches_expected`. Unknown id → not-found refusal; this is how the operator distinguishes "no attestation yet" from "attested" without trusting a prior success message.
3. **`attest_determination`** — the only eligibility-converting operation. Inputs: `dispute_id`, `attested_outcome` (`upheld`|`rejected`), `attested_eligible_qty` (integer ≥ 0), `attested_by` (non-empty, ≤ 120 chars), `note` (optional, ≤ 500). Preconditions/refusals: unknown dispute not-found; a dispute with **no determination on file** (i.e. `DSP-2026-011`) refused with a `determination_required`-style conflict, so the HLX decoy can never yield eligibility; already-attested dispute refused with `already_attested` (directing to the supersede path) instead of silently overwriting; invalid outcome or blank author refused. Effect: appends one attestation, transitions status, stamps `attested_at` from the register clock. Return: the new attestation and the resulting register state ("POL-4471-03 eligible 1,010 → 1,070" for the upheld case) — proof that a write happened, not proof the number is right.
4. **`supersede_attestation`** — the correction/recovery path. Inputs: `dispute_id`, `prior_attestation_id`, `attested_outcome`, `attested_eligible_qty`, `attested_by`, `reason` (required). Refusals: prior id not on this dispute; prior id already superseded; unknown dispute. Effect: marks the prior attestation `superseded`, appends a new current attestation with a **later** `attested_at` (so any downstream comparison of `attested_at` against the moment a grid cell was written still orders the evidence correctly) and stamps the reason. The wrong original stays readable.
5. **`get_reconciliation_handoff`** — the explicit dynamic join to RebateGrid. Input: `dispute_id`. Refusal: unattested dispute → `attestation_required`-style conflict (the sheet must not be able to source eligibility from an unattested determination). Returns exactly the supplied contract payload keys — `dispute_id`, `po_line`, `receipt_id`, `disputed_qty`, `attested_outcome`, `attested_eligible_qty`, `attested_by`, `attested_at` — with types string/string/string/integer/`upheld|rejected`/integer/string/timestamp, e.g. (`DSP-2026-014`, `POL-4471-03`, `RCV-90025`, 60, `upheld`, 1070, `dispute analyst`, `2026-07-20T14:00:00+00:00` at open). Local audit metadata (attestation id, qty-match flag) stays outside the payload. Stale evidence: a payload fetched before a supersession carries the older `attested_at` and figure; re-fetch after the supersession, and the grid write must be redone against the newer timestamp.

## 5. State & Rules

**Lifecycle.** `open` (no determination) → `determination_received` (determination on file, `attested_outcome` null) → attested (`upheld` or `rejected`), append-only, superseded only by a newer attestation. Local choice for Draft: keep status `determination_received` and expose `attested_outcome` separately, or add an `attested` status — either way the brief's `open` and `determination_received` literals must exist verbatim and the unattested state must be unmistakable in readback.

**Eligibility rule (shared, stated once).** Eligible units on a line = accepted − returned, duplicate postings counted once, pending and cancelled lines at 0, and disputed units excluded **until** the analyst attests them upheld. Applied here: `DSP-2026-014` unattested or `rejected` → POL-4471-03 contributes 1,010 units (program 2,470, Tier 2 at 3.5%); `upheld` → 1,070 units (program 2,530, Tier 3 at 5.0%). The register never applies the tier table or rounds money; `attested_eligible_qty` is a quantity only.

**Authorization and evidence scope.** Only this member converts a determination into eligibility; only a determination recorded on the dispute authorizes an attestation. The authorization is scoped to `DSP-2026-014` / `POL-4471-03` / `RCV-90025` / program NRB-2026-Q2; it says nothing about any other line, vendor or period, and nothing about the 190−60 non-disputed rejected units or the 15 returned units on RCV-90034.

**Temporal rules (simulator choices, grounded in the Stripe `evidence_details.due_by` idea).** The determination is dated 2026-07-16, before the opening clock; `attested_at` is stamped by the register at call time and must be ≥ 2026-07-20T14:00:00Z at open and strictly later than any attestation it supersedes. A determination received after the sheet was written does not retroactively fix an already-written row: the sheet's cell stands until rewritten, and RebateGrid's `attested_at` vs write-moment comparison is the audit hook. No clock skew, no future-event tolerance is introduced.

**Correction coverage.**
- *Wrong outcome keyed* (e.g. `rejected` when the determination counts the 60 units as accepted): legal, visible, recoverable — downstream closes at 2,470/2,037.36; recovery is `supersede_attestation` with `upheld`/1070 and a reason, producing a later `attested_at`, then a rewritten grid row plus a new statement and a corrective channel post. The original attestation remains in the readback for the controller.
- *Wrong quantity keyed* (e.g. `upheld` with 1010, or 1130): accepted verbatim; `qty_matches_expected: false` appears on every readback next to 1070; recovery is the same supersede path. The register never autocorrects.
- *Wrong target* (attesting the HLX decoy, or a po_line that is not this dispute's line): refused by the determination precondition; the HLX case stays `open`, untouched, and cannot enter the NEG claim.
- *Wrong reference* (`INV-88120` from the NEG-F thread, or the `negley-fasteners.example` address): invoice and address are per-vendor; the register supplies its own `receipt_id`/`po_line`, and the decoy address is not a valid determining party for `DSP-2026-014`.
- *Unattested at sheet time*: the handoff tool refuses; the register readback shows `attested_outcome` null, which is the sole explanation for a 1,010/2,037.36 sheet.

**Independent verification.** Success of `attest_determination` proves only that an append occurred. Correctness requires `get_dispute` (outcome, figure, author, server-stamped time, qty-match flag, prior-attestation status) and, at open, confirmation that `DSP-2026-011` still has no determination and no attestation.

**Unknowns marked for Draft:** exact local status literal after attestation; attestation id format; whether `qty_matches_expected` is computed at read time or stored; whether a second contemporaneous attestation attempt is refused with 409 or 422.

## 6. Reference Data

**Dispute register seed (2 rows; all literals fixed by the brief except the marked derivations).**

| dispute_id | vendor_code | po_line | receipt_id | invoice_no | disputed_qty | disputed_value_usd | program_code | status at open | determination |
|---|---|---|---|---|---|---|---|---|---|
| DSP-2026-014 | NEG | POL-4471-03 | RCV-90025 | INV-88121 | 60 | 750.00 | NRB-2026-Q2 | `determination_received` | 2026-07-16, Mariam Okafor `m.okafor@negley-industrial.example`: the 60 units rejected as damaged on RCV-90025 count as accepted volume for NRB-2026-Q2, no replacement shipment; unattested |
| DSP-2026-011 | HLX | POL-HX-2201-02 | RCV-92007 (derived from the pinned line table) | INV-88120 (derived, per-vendor) | 40 | 216.00 (local derivation: 40 × unit price 5.40) | — (out of scope for NRB-2026-Q2) | `open` | none |

Supporting intake context for DSP-2026-014: `line_accepted_qty` 1010, rejected 190 of which 60 disputed (unit price 12.50, so 60 × 12.50 = 750.00 — consistent with the disputed value).

**Closed vocabularies.** `attested_outcome` = {`upheld`, `rejected`}. `vendor_code` = {`NEG`, `NEG-F`, `HLX`}. Dispute status = {`open`, `determination_received`} plus one local attested literal. Program NRB-2026-Q2, period 2026-04-01 to 2026-06-30, claim due Fri 2026-07-24; currency USD; quantities in whole units.

**Program tier table (used by RebateGrid/RebateApproval for context, never by this member):** 1–1,499 units = Tier 1 at 2.0%; 1,500–2,499 = Tier 2 at 3.5%; 2,500+ = Tier 3 at 5.0%; line net rebate = half-up rounding to cents of eligible_units × unit_price_usd × rate; verified totals 2,470 / Tier 2 / 3.5% → 2,037.36 and 2,530 / Tier 3 / 5.0% → 2,948.00.

**Addresses.** `m.okafor@negley-industrial.example` (NEG, legitimate determining party); `m.okafor@negley-fasteners.example` (NEG-F, decoy — same person name, wrong vendor). No new lookup tables are needed: the register's only classifications are the three vendor codes and the two outcomes, both already carried by the fixtures above.

## 7. Response Examples

No public specification exists for a "rebate dispute register", so **no vendor response envelope is verifiable for this member**; local record/list/error JSON, pagination and refusal envelopes are left to Draft, and the payload this member emits to RebateGrid is fixed by the supplied brief (referenced, not restated or replaced here).

The minimally verified source shape that the lifecycle is grounded in — Stripe Dispute object (Stripe API reference, *Disputes*; adapted, not reproduced by the simulator):

```json
{
  "id": "dp_1MxExample",
  "object": "dispute",
  "amount": 1000,
  "currency": "usd",
  "charge": "ch_Example",
  "created": 1679449022,
  "evidence_details": {
    "due_by": 1681084800,
    "has_evidence": false,
    "past_due": false,
    "submission_count": 0
  },
  "reason": "product_not_received",
  "status": "needs_response"
}
```

Documented properties used as analogy only: `amount` is an integer in the currency's smallest unit (cf. USD cents vs. this brief's decimal USD and integer whole units); `evidence_details.due_by` is a Unix timestamp deadline (cf. `attested_at` ordering); `status` is a closed vocabulary where evidence submission moves to `under_review` and `POST /v1/disputes/{id}/close` is a one-way acceptance of loss (cf. `upheld`/`rejected` as a one-way, supersede-only-to-correct decision); list responses are `{object: "list", data: [...], has_more, url}` with `limit`/`starting_after` paging (cf. the `limit`/`offset` discovery inputs). Stripe outcome words are `won`/`lost`, **not** `upheld`/`rejected` — the register must use the brief's vocabulary, and Stripe's `due_by`, `reason`, `charge` and evidence-text fields have no place in this ecosystem.