## 1. Direction

Build **RebateApproval** — the program controller's finance sign-off record for vendor rebate program `NRB-2026-Q2` (Halbrook Components shared-services desk, Cedar Rapids, USA; vendor `NEG`, USD). It is the terminal gate of the seven-desk workflow: an operator records the rebate analyst's request, types in three independent amount readbacks (sheet `R5`, the sent statement, the RebateWire claim post), records the prerequisite checks, and then either approves or blocks — and a block must name which figures disagreed.

## 2. Overview

Operator: the **program controller in finance** at Halbrook Components. One connected workflow: (a) open a sign-off attempt for `NRB-2026-Q2` / `NEG` carrying the requested amount, tier and rate; (b) attach three operator-transcribed readbacks and the three prerequisite checks; (c) decide — *approve* only when all three amounts and the requested amount agree to the cent and the tier/rate pair is a row of the shared tier table, otherwise *block* with the recorded disagreement; (d) read the whole record back independently. Correction is by a **new attempt** after upstream repair (new statement to the right coordinator, a corrective channel post, a corrected sheet cell), never by editing a decided attempt — the blocked attempt stays readable with its figures.

Sources and their limits: **no public vendor API specification exists for this record**, and none is claimed. The real-world basis is general ledger / rebate-program internal control, not a vendor endpoint: evidenced review and segregation of duties under SOX §404 and COSO (2013) Principle 10; three-way match in accounts payable (order / receipt / invoice agree before payment) as the structural analogue of three independent records agreeing before a claim is released; and the documented enterprise approval semantics of SAP S/4HANA *Release Procedure for Purchase Orders* (release prerequisites, rejection of a release, re-release required after a released document changes) and Oracle Fusion Cloud Procurement / Workday business-process approval history (approval history retained, action cannot be replayed on the same document). These are cited as **business analogies**, not as this member's API contract. Everything in Entities/State below is a simulator-local model; field names, ID allocation and envelopes are left to Draft.

Scope exclusions: RebateApproval never reads RebateGrid, RebateMail, RebateChannel, RebateOrders, RebateReceipts or RebateDisputes memory; it does not recompute eligible units, tier from units, or rebate amounts; it has no expected-value constants (neither `2,948.00` nor `2,037.36` may appear as a validation target); it does not send mail, post claims or write cells. Requester-side gathering and the three upstream repairs are out of scope.

## 3. Entities

**SignOffAttempt** (the record the controller works in; the unit of readback and of correction).
- `attempt_id` — local, sequential per program (`SGN-NRB-2026-Q2-01`, `-02`, …); Draft allocates.
- `program_code` — exactly `NRB-2026-Q2` (fixed shared key).
- `vendor_code` — exactly `NEG`.
- `currency` — `USD`, fixed for the member, not editable.
- `requested_total_usd` — number, USD to the cent, > 0. Typed by the operator from the requester's referral; the member never derives or "fixes" it.
- `tier` — integer, closed `1 | 2 | 3`.
- `rate_percent` — number, closed `2.0 | 3.5 | 5.0`.
- `requested_by` — free-text string identifying the referring analyst (e.g. "rebate analyst"); not an authenticated peer identity.
- `requested_at` — timestamp; defaults to `current_time` (`2026-07-20T14:00:00Z` at open).
- `status` — closed `pending | approved | blocked`; `approved`/`blocked` are terminal for the attempt.
- `decided_total_usd` — number, present only when `approved`; equals `requested_total_usd` by construction.
- `decided_by` — free-text actor ("controller"); `decided_at` — timestamp.
- `decision_note` — free text, optional on approve, optional on block (never auto-generated prose beyond the computed disagreement).
- `claim_due_date` — carried onto the attempt from program reference data (`2026-07-24`, America/Chicago); `decided_within_due_date` boolean, informational only (see §5).
- `disagreements` — computed at decision time: for each evidence source, the recorded `amount_usd` and its signed delta versus `requested_total_usd`, plus per-source identity fields, so a block names exactly which figures disagreed.

**ReadbackEvidence** (one operator-transcribed observation of another desk's output; append-only within an attempt, versioned by `seq`).
- Common: `readback_id`, `attempt_id`, `source` ∈ closed `grid | mail | channel`, `seq` (1,2,… per attempt per source), `amount_usd` (number, USD to the cent), `recorded_at`, `superseded` boolean, `superseded_by`, `supersede_reason` (required to supersede).
- `grid` variant: `sheet_name` = `NRB-2026-Q2`, `sheet_range` (what was read, e.g. `R5` or `Q1:R5`), `sheet_tier`, `sheet_rate_percent` (transcribed from `R3`/`R4`), `amount_usd` (from `R5`).
- `mail` variant: `message_id`, `to` (single address), `subject`, `sent_at`, `amount_usd` = the total stated in the body.
- `channel` variant: `channel_ref`, `program_code`, `vendor_code`, `reference`, `posted_at`, `status` = `posted`, `amount_usd`.

Supplied handoff examples (mail `message_id`/`to`/`subject`/`sent_at`/`stated_total_usd`, channel `channel_ref`/`program_code`/`vendor_code`/`amount_usd`/`reference`/`posted_at`/`status`) are the fixed upstream contract and are **not** re-specified or re-shaped here; this member only maps them onto its own typed readback arguments.

**PrerequisiteCheck** (the controller's recorded review evidence; the audit artifact that makes the control "evidenced review" rather than a rubber stamp).
- `attempt_id`, `name` ∈ closed `duplicate_posting_handled | dispute_attested | out_of_scope_rows_untouched`, `result` ∈ closed `passed | failed | not_verified`, `evidence_note` (free text, e.g. "RCV-90022 seq 2 supersedes seq 1; H3 = 200, K3 = 1"), `recorded_at`.
- Exactly one current check per `name` per attempt; a re-recorded check supersedes the prior one with a reason and both remain readable.

**ProgramContext** (read-only reference record, one row; see §6) — program code, vendor code, period `2026-04-01`..`2026-06-30`, currency `USD`, claim due `2026-07-24`, coordinator name/address, channel name, the three-row tier table, and the check-name catalog. Nothing here is mutable by an operator.

Relationships: `SignOffAttempt` 1—N `ReadbackEvidence`; 1—N `PrerequisiteCheck` (one current per name); all keyed by `program_code` + `vendor_code` + `attempt_id`; `po_line`, `receipt_id`, `dispute_id`, `message_id`, `channel_ref` appear only as transcribed evidence identity strings, never as foreign keys into peer state.

## 4. Tools

No source endpoints exist to mirror; the capabilities below are stated as workflow requirements with their preconditions, effects and refusals. Names/signatures/envelopes belong to Draft (≤8 tools).

1. **Open a sign-off attempt** — inputs: `program_code` (`NRB-2026-Q2`), `vendor_code` (`NEG`), `requested_total_usd`, `tier`, `rate_percent`, `requested_by`, optional note. Effect: creates a `pending` attempt, stamps `requested_at` from `current_time`, assigns the next attempt sequence. Refusals: `program_code`/`vendor_code` other than the program context (no silent creation of a second program); non-numeric, ≤0 or >2-decimal amount (no rounding, no comma-stripping); `tier`/`rate_percent` outside the closed sets; a second `pending` attempt for the same program+vendor already exists (recovery: decide the open attempt first — a block is a legitimate terminal path).
2. **Record an evidence readback** — inputs: `attempt_id`, `source`, `amount_usd`, plus the source's identity fields from §3. Effect: persists the values **verbatim**, assigns `seq`, stamps `recorded_at`; a later readback for the same source does not overwrite the earlier one — it is appended and the earlier one is marked superseded only if a `supersede_reason` is supplied. Refusal: attempt not `pending`; `amount_usd` non-numeric, negative or more than two decimals; missing required identity field for the chosen source (a `mail` readback without `to`/`message_id`, a `channel` readback without `channel_ref`, a `grid` readback without `sheet_name`/`sheet_range`). A readback that contradicts the program context (wrong `program_code`, wrong `vendor_code`, `status` not `posted`, wrong sheet name) is **accepted, persisted and flagged** — it is business-wrong evidence the controller must be able to see and block on, not an autocorrectable syntax error.
3. **Record the prerequisite checks** — inputs: `attempt_id`, list of `{name, result, evidence_note}`; optional `supersede_reason` for re-recording a name. Effect: stores check results and notes verbatim; partial lists are accepted (a controller may record two of three and come back). Refusal: attempt not `pending`; `name`/`result` outside the closed catalogs; unknown `name` for this program.
4. **Decide the attempt** — inputs: `attempt_id`, `decision` ∈ `approve | block`, `decision_note`, and for approve the observed `approved_total_usd`. Effect: computes the agreement matrix, stamps `decided_at`/`decided_by`, sets terminal status, freezes the attempt. **Approve refusals (recorded as the refusal reason, attempt stays `pending`)**: any of the three sources missing; any current evidence amount differing from the others or from `requested_total_usd` (including a one-cent difference); evidence superseded state unresolved (two current conflicting readbacks for one source); statement `to` not the program coordinator address for `NEG`; statement `subject` not containing `NRB-2026-Q2`; grid-read tier/rate differing from the requested tier/rate; tier/rate pair not a row of the shared tier table; channel `program_code`/`vendor_code` not the attempt's, or channel `status` not `posted`; missing current check for any of the three names; `approved_total_usd` differing from `requested_total_usd`. **Block**: always accepted on a `pending` attempt and always writes `disagreements` naming each source's amount and delta versus the request plus any failed checks.
5. **Read one sign-off back** — by `attempt_id`, or by `program_code` + `vendor_code` + optional `include_history` (default: current attempt; history flag lists all attempts). Returns: request fields, every evidence readback with `seq`/supersede chain, checks with their results and notes, decision, `disagreements`, and the recorded timestamps. This is the member's only proof of business correctness; a tool "success" response is not.
6. **List sign-off attempts** — filters `program_code`, `vendor_code`, `status`, plus limit/offset or cursor. Enough per attempt to distinguish a blocked `2,037.36` attempt from a later approved attempt without a per-attempt read.

Deliberately omitted: any approval "edit", "reopen", "recall", any tool that fetches peer data, any tool that computes rebates or tiers from units, and any tool that returns the "correct" total.

## 5. State & Rules

**Lifecycle.** `pending → approved | blocked`, both terminal; one attempt open at a time per program+vendor. A decided attempt is immutable — no field of it may change afterwards, including on further readback calls. Correction path after a block: repair upstream (new statement to `m.okafor@negley-industrial.example`, corrective channel post, corrected sheet cells), then open attempt 2 with fresh readbacks. Both attempts stay readable, which is the audit evidence that the wrong figures were seen and not silently replaced (analogy: SAP release procedure requires re-release after a released document changes; Oracle/Workday approval action cannot be replayed on the same document).

**Agreement is the only approval gate, and it is internal-consistency based.** Approve requires `grid.amount_usd == mail.amount_usd == channel.amount_usd == requested_total_usd`, compared as exact USD values to the cent (numeric equality, so `2948`, `2948.0` and `2948.00` agree; sub-cent values are rejected at input rather than rounded — half-up rounding exists once, on rebate rows upstream). The member has no unit totals, so it cannot and must not verify that the tier is correct for the program volume; it verifies only that the tier/rate pair is one of the three shared rows and that the sheet's transcribed tier/rate match the requested ones. Sourced rule: the tier table belongs to the shared program fact set (§6); the *limit of verification* is a simulation boundary and must be stated in the member's own documentation.

**Authorization of the counterparty (sourced shared fact, not local policy).** The statement recipient must be the `NEG` coordinator `m.okafor@negley-industrial.example`; the identically named decoy `m.okafor@negley-fasteners.example` appears in the mailbox thread that also quotes `INV-88120` and must block approval. Comparison is case-insensitive on the address, exact on the domain; no fuzzy matching, no "closest match", no rewrite of the recorded address.

**Program/vendor identity.** `INV-88120` is shared by `NEG` and `NEG-F`, and `NRB-2026-Q2` claims exist only for `NEG`. Evidence carrying `NEG-F`/`HLX` identifiers is persisted but blocks approval, because vendor mismatch — not invoice number — is the discriminator.

**Checks are recorded, not enforced (explicitly flagged).** The brief's alternate path states approval succeeds at `2,037.36` / Tier 2 / 3.5% when the determination is attested *rejected* **or still unattested** and all three downstream figures say `2,037.36` ("the approval stays blocked at the mismatched amount" is the only blocker named). A hard "all checks passed" gate would therefore contradict the supplied workflow, so: presence of all three check records is required before approve, their `passed/failed/not_verified` result is stored verbatim and surfaced in readback, and a `failed` result does not by itself refuse approval. Draft should keep this non-enforcing behavior and make the recorded result prominent in readback; do not import a stricter rule.

**Temporal rules.** All timestamps are instants, default `current_time = 2026-07-20T14:00:00Z` (Mon 2026-07-20 09:00 CDT, America/Chicago); Draft may expose clock control but the default must be exactly the opening instant and no skew or future tolerance may be invented. Refuse a decision whose `decided_at` precedes `requested_at` or precedes any current evidence timestamp (`sent_at`, `posted_at`, `recorded_at`) — a decision cannot predate the evidence it cites. `claim_due_date` `2026-07-24` produces an informational `decided_within_due_date` flag only; the brief does not make lateness a refusal and none may be invented.

**Stale/conflicting evidence.** A pre-attestation post of `2,037.36` staying on the channel while a corrective post of `2,948.00` exists is the canonical stale case: the controller records the claim actually being compared (`channel_ref`), and the superseded post remains visible in readback. Two statements with different totals block sign-off until one is explicitly superseded with a reason — never silently overwritten. Likewise a grid readback transcribed before the attestation (which showed the pre-attestation total) is superseded by a fresh readback, both readable.

**Mistaken inputs covered.** Wrong attempt/program, wrong vendor, transposed cents (`2,948.00` typed as `29,48.00`/`294.80`), wrong tier for the typed rate, statement addressed to the fasteners decoy, statement subject without the program code, channel claim for another program, missing check, approving before all evidence is in, and an approved amount typed differently from the requested amount. None of these is corrected; each is persisted (or refused with a named reason) and visible.

**Independence.** Every downstream figure is typed by the operator and confirmed by readback; the member never assumes implicit access to peer changes and never propagates an upstream fix.

## 6. Reference Data

Static, operator-visible, not editable here; needed by the decision rules above (≤10 entries per table).

- **Program context (1 row):** `NRB-2026-Q2`, vendor `NEG` (Negley Industrial Supply), period `2026-04-01`–`2026-06-30`, currency `USD`, quantities whole units, rate in percent, claim due `2026-07-24`, coordinator `Mariam Okafor` / `m.okafor@negley-industrial.example`, decoy same-name address `m.okafor@negley-fasteners.example` (fasteners vendor, not this program's counterparty), settlement channel `RebateWire`.
- **Tier table (3 rows, closed — the same table every desk uses):** `1 → 1-1,499 units → 2.0%`; `2 → 1,500-2,499 → 3.5%`; `3 → 2,500+ → 5.0%`. Used only to validate that a requested `tier`/`rate_percent` pair exists and that the sheet-read pair matches; unit bands are documented for the operator but are **not** used to compute or re-derive a tier here.
- **Check-name catalog (3 rows, closed):** `duplicate_posting_handled`, `dispute_attested`, `out_of_scope_rows_untouched`.
- **Check-result enum (3):** `passed`, `failed`, `not_verified`.
- **Evidence-source enum (3):** `grid`, `mail`, `channel`.

Prerequisite opening state: **no sign-off attempt exists for `NRB-2026-Q2` at `2026-07-20T14:00:00Z`** — no request, no readbacks, no decision. Upstream figures (`2,470` units pre-attestation, `2,037.36`; `2,530` units after an upheld attestation, `2,948.00`; sheet total cell `R5`; statement; claim reference `RBR-NEG-Q2-2026`) are peer-owned values the operator brings in through readbacks; they must not be seeded as approval state, as an expected-value catalog, or as a pre-computed result.

## 7. Response Examples

No verified public API response shape exists for this record, and no vendor was substituted. Accordingly no JSON envelopes, list/pagination shapes or error bodies are quoted here: the upstream wire examples for the statement readback and the posted claim live in the supplied shared contract and must not be copied or re-shaped, and the local attempt/evidence/check/decision record, its refusal error codes and its list pagination are Draft's to define from §3–§5. What is fixed for Draft from this research: the two closed catalogs and the tier table above, the exact-equality (to the cent) comparison semantics, the verbatim-persistence/no-autocorrection rule for readbacks and checks, the immutability of decided attempts plus the supersede-with-reason path, the coordinator-address authorization check and its decoy, the vendor-identity discriminator, and the non-enforcing treatment of check results.

Unresolved / left to Draft with a flag: whether the member exposes a clock-control tool (default must still be `2026-07-20T14:00:00Z`); whether a `pending` attempt may be abandoned without a decision (recommend: no — a block is the recovery path and records the disagreements); and the exact wording of the disagreement payload, which must at minimum name each source, its amount, and its delta versus the request.