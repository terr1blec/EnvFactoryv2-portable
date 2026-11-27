## 1. Direction

**ServiceCounter** — the front-counter clerk's hold-and-notify desk for the Larkspur College Bookshop. It fills the gap between "copies exist in the stock workbook" and "a reader is holding a copy": it keeps the single first-come queue of unfilled order lines, reserves only posted-and-versioned sellable copies oldest-first, mints holds with local-date pickup windows that StockRoom mirrors, notifies the reader, and closes holds as picked up, expired, released or cancelled.

## 2. Overview

One signed-in operator — the front-counter clerk — works one queue for the FA26 BIOL 201 adopted text (*Cell Biology: Form and Function*, 4th edition) at the Larkspur College Bookshop, Wilton, Vermont, on Monday 20 July 2026, 10:00 EDT (14:00Z). Two connected workflows: (a) **allocation** — mirror the 41 outstanding new-copy order lines (29 paid online orders handed over by WebStore with the storefront's order reference and captured USD amount, 12 counter prepaid requests taken at the till), read the current StockRoom stock position version, reserve the posted sellable copies against the oldest unfilled lines, issue holds with pickup windows in America/New_York local dates, and notify each reader; (b) **hold lifecycle** — record collection, expire holds whose window has passed, cancel a hold when its order line is withdrawn, and re-run allocation whenever StockRoom issues a version carrying new posted copies (a receipt posting or a ReturnsWindow restock), so the next waiting line is filled from the posted copy.

The operator never prices, refunds, receives deliveries, or confirms stock: cart and coupon arithmetic belong to WebStore and the captured USD amount is carried unchanged; receipt quantities belong to DeliveryDock; on-hand counts and adjustments belong to StockRoom; restock-or-unsellable and refund belong to ReturnsWindow.

**Source status.** There is no public API specification for a campus-bookshop counter hold desk, and this run has no web access, so nothing below is a verified vendor contract for the environment itself. Grounding is of two kinds, kept separate throughout: (i) the **shared CampusBookshop brief** (authoritative for the queue, the handoff keys and the opening case), and (ii) **public hold/reservation semantics from adjacent documented systems**, used only for the *meaning* of a queue position, a pickup deadline and a reservation expiry — library circulation holds (Koha's holds model: `priority`-ordered queues, `waitingdate`, `expirationdate`, `suspend`/`suspend_until`, and the Koha REST holds resource) and retail-commerce reservations (`InventoryReservation` with `reservedUntil`/`expectedAt` and fulfillment holds with coded reasons in the Shopify Admin GraphQL API). Both are recalled from published documentation and are **unverified here**; they justify semantics only, and no vendor endpoint is claimed for ServiceCounter. ServiceCounter's own record, list, pagination and error shapes are simulator-local and left to Draft.

**Scope exclusions:** no price/coupon/cart arithmetic, no refunds, no delivery receipting, no on-hand ownership, no adoption decisions, no customer account management, no marketing messaging, and no reservation from a purchase order or an expected delivery date.

## 3. Entities

### QueueLine (order-line mirror) — the counter's copy of one outstanding order line
The unit of the queue and the subject of every hold. Ownership: ServiceCounter owns the *counter-side* record (its own queue status, hold link and counter prepaid requests it takes at the till); the *commercial* facts (order reference, line number, captured USD amount, shopper identity and destination for paid online orders) are WebStore's and are carried, never recomputed.

- `line_reference` — local identifier; `source` ∈ {`WEB_ORDER`, `COUNTER_PREPAID`} (shared rule: one first-come queue names both).
- `source_reference` — WebStore's order reference plus its line number for `WEB_ORDER`; the counter's own prepaid-request reference for `COUNTER_PREPAID`. This is the key WebStore and the counter both recognise.
- `term_code` (`FA26`), `course_code` (`BIOL 201`), `isbn13`, `edition_id` (CourseShelf's printed edition identity — the same ISBN-13 CourseShelf and BuyerDesk match on; **not invented locally**), `variant_code` ∈ shared `NEW`/`USED`/`RENTAL`.
- `quantity` — whole copies; `captured_amount_usd` — the storefront's captured amount carried verbatim (display only); no coupon, tax or price arithmetic here.
- `customer_name`, `contact_channel` ∈ {`EMAIL`, `SMS`}, `destination` — the reader's contact as handed over with the order (may be absent; absence does not block a hold, only its notice).
- `placed_at` — the instant the paid order was placed or the counter prepaid request was taken (UTC instant + local rendering); **the queue sort key**.
- `variant_substitute_allowed`, `alternate_edition_allowed` — booleans recording that this reader may be given a different sellable variant (or, with the adoption revision, a different approved edition) than ordered. *Simulator adaptation, see §5.*
- `status` ∈ {`WAITING`, `HELD`, `FILLED`, `EXPIRED`, `WITHDRAWN`, `VOID`}; `hold_reference` (current); `recorded_at`.

### StockPositionVersionMirror — the counter's read of one StockRoom version
Immutable copy of the numbered StockRoom stock position version the counter reserves from. `version_number`, `edition_id`, `isbn13`, `issued_at`, `standing` (`CURRENT`/`SUPERSEDED`/`VOIDED`), `lines[]` = {`variant_code`, `on_hand`, `reserved`, `available`} in whole copies, `mirrored_at`. The counter never edits a mirrored line; it records a newer version instead. Only a version whose `standing` is `CURRENT` may be cited by a new hold.

### Hold — one reservation of posted copies against one order line
`hold_reference` (**the shared key StockRoom mirrors** through its `record_hold_reference` / `close_hold_reference`), `line_reference`, `edition_id`, `isbn13`, `variant_code` (the variant actually held), `quantity`, `stock_position_version_number` (the version the copies were posted on — mandatory evidence), `alternate_adoption_reference` (present only when the held edition differs from the ordered edition), `issued_at` (UTC), `pickup_window_start_local`, `pickup_window_end_local` (America/New_York calendar date), `expires_at` (UTC instant derived from the local close of business on that date), `status` ∈ {`OPEN`, `FILLED`, `EXPIRED`, `RELEASED`, `CANCELLED`}, `closed_at`, `close_reason_code`, `notice_reference`.

### HoldNotice — the reader notification attached to a hold
`notice_reference`, `hold_reference`, `line_reference`, `notice_kind` = `HOLD_READY` (the only kind in scope), `channel`, `destination`, `status` ∈ {`QUEUED`, `SENT`, `DELIVERED`, `FAILED`, `SUPPRESSED`}, `attempts[]` each with `attempt_number`, `provider_message_reference`, `failure_code`, `recorded_at`. Exactly one notice per hold; resending adds an attempt rather than minting a second notice. The delivery vocabulary is a simulator-local simplification of transactional-message states — no vendor's delivery API is reproduced.

### CounterEvent — append-only trail
`event_reference`, `action`, `line_reference`, `hold_reference`, `at`, `detail`, `changed_fields`, `reason_code`. Makes allocation runs, corrections, closes and notice outcomes readable after the fact.

## 4. Tools

Necessary capabilities, with the information each requires and the refusals the brief and grounded semantics force. Names/signatures are Draft's.

**Discovery / setup**
- **Reference read** — the closed code sets, the counter's hours and time zone, the pickup-window policy, the current instant, and the edition/variant identities already in the queue. Required before any write.
- **Record stock position version** — mirror one StockRoom version (number, edition, per-variant on_hand/reserved/available, issued_at). Recording a *newer* number marks the older mirror `SUPERSEDED`; a version whose number is not greater than the latest is refused. This is the *only* way posted copies become reservable; there is no path from a DeliveryDock receipt or a BuyerDesk expected date to a hold.
- **List stock position versions** — which version is `CURRENT` and which are superseded, so a hold can cite the right number and a superseded version is not cited.
- **Record order line** — mirror one outstanding line (source, source reference, edition/ISBN, variant, quantity, customer, contact, placed_at, captured amount). Refused: a duplicate `(source, source_reference, line_number)` on a live line; a variant outside the shared set; a quantity ≤ 0. Counter prepaid requests are recorded this way at the till.
- **Correct order line** — repair a mis-keyed line (wrong customer identity, wrong source reference, wrong edition/ISBN, wrong variant, wrong quantity, wrong `placed_at`, wrong destination) under a reason code, keeping the prior values readable. A corrected `placed_at` **re-orders the queue** and the next board read must show it; a corrected edition/variant re-evaluates whether an open hold still matches and must not silently rewrite an issued hold.
- **Withdraw order line** — end a line: `CUSTOMER_CANCELLED`/`ORDER_WITHDRAWN` → `WITHDRAWN`, `DUPLICATE_LINE`/`MIS_KEYED` → `VOID`. Effect: any open hold on the line is closed `CANCELLED` and its copies return to allocatable, so the next waiting line can be filled. Refused when the line is already `FILLED`.
- **Get order line** — one line with its queue position, hold and notice history, and correction trail.

**The counter's work**
- **Read counter board** — the operator's working read for one edition: the waiting queue in order with positions, ages and per-line variant/quantity, every open hold with its local pickup window and derived expiry instant, overdue flags, closed holds for the day, and — for each variant — the current version's `available` figure and how much of it the counter has already committed. Local dates are rendered in America/New_York beside their UTC instants.
- **Issue holds from stock** — the allocation run. Preconditions: a `CURRENT` mirrored version exists for the edition; at least one `WAITING` line exists. Behaviour: for each variant with allocatable copies, take `WAITING` lines in ascending `placed_at` (ties by `line_reference`) and issue one hold per line up to its quantity, oldest-first, until allocatable copies are exhausted; optional `max_lines` caps a run. Each hold mints `hold_reference`, cites `stock_position_version_number`, sets the pickup window and creates one `QUEUED` `HOLD_READY` notice (or a `SUPPRESSED` notice with a failure code when the line has no destination). Refusals: no `CURRENT` version; allocatable 0 for every variant; a request to fill a *specific* line out of order (the brief's one first-come rule over all 41 lines forbids cherry-picking); a hold on a line whose ordered variant is exhausted unless `variant_substitute_allowed`; a hold on an edition other than the ordered edition unless `alternate_edition_allowed` and an `alternate_adoption_reference` (the merchandising coordinator's recorded CourseShelf adoption revision) is supplied.
- **Correct hold** — repair a hold that was issued wrongly: wrong line (mistaken identity between two readers), wrong variant, wrong quantity, wrong pickup window, or a miscited version, under a reason code, with the prior values retained. A hold whose window is extended keeps the original window as evidence. Does not reopen a closed hold (see §5 recovery).
- **Close hold** — record the outcome of one open hold: `FILLED` (reader collected at the counter; the line becomes `FILLED`), `EXPIRED` (window elapsed; the line becomes `EXPIRED`), `CANCELLED` (line withdrawn or hold mis-keyed), `RELEASED` (copies return to the shelf without a sale, e.g. the posting they rested on was voided). Every close carries a reason code and is what StockRoom mirrors as `close_hold_reference`; copies leave the reserved position and become allocatable for the next waiting line. Refused on an already-closed hold, and `FILLED`/`EXPIRED` are refused before the corresponding event (no early expiry).
- **Expire due holds** — sweep open holds whose `expires_at` has passed at the current instant, closing each `EXPIRED` with `WINDOW_ELAPSED`. Refused when nothing is due; never expires a hold whose window still stands (no clock tolerance).
- **Get hold / list holds** — read one hold with its notice and its close trail; discover holds by edition, variant, status, line or window.

**Notification**
- **Notify reader** — issue or resend the `HOLD_READY` notice for a hold, stating the held variant (and edition, when substituted) and the pickup window as a local date. Creates the notice when the hold has none; otherwise adds an attempt. Refused when the hold is closed.
- **Record delivery receipt** — record the provider outcome (`SENT`, `DELIVERED`, `FAILED` with a failure code, `SUPPRESSED` with `NO_DESTINATION`/`INVALID_DESTINATION`) against one attempt. A mis-recorded receipt is corrected, not erased.

## 5. State & Rules

**Queue and ordering.** One queue per edition and ordered variant, spanning both sources — a paid online order and a counter prepaid request are ordered by the same rule, the instant the order was placed or the request taken, oldest first, ties broken deterministically by `line_reference`. Only `WAITING` lines occupy positions; `HELD` lines have left the queue and re-enter it only on a `RELEASED`/`CANCELLED` close, with their original `placed_at` (so a released line returns to the front, not the back). This mirrors the priority-ordered queue of a library hold system, where a hold's place is its request order, not its last status change *(Koha holds model — `priority`, `reservedate`; unverified here)*.

**Eligibility — what may be reserved.** Only whole copies that StockRoom has posted **and** published on a `CURRENT` numbered stock position version, in the same edition and variant, may back a hold. Nothing else is reservable: not a DeliveryDock receipt line, not a BuyerDesk expected delivery date, not the buyer's replacement order, not the 2 substituted 3rd-edition copies while they sit outside the 4th-edition count. A hold must cite the version number it drew from, so every reservation is traceable to a citable workbook state. A hold that would overdraw the version's `available` is refused.

**Allocation arithmetic.** `allocatable(variant) = current version.lines[variant].available − Σ quantity of OPEN holds whose cited version number equals that version`. Holds issued against an earlier version do not subtract again from a newer version, because StockRoom's new version already reflects them as `reserved`; switching the basis to a new version therefore resets the counter's commitment for that version to zero. This keeps the counter and StockRoom's `reserved` figure from double-counting, and makes "fills waiting lines when new stock is posted" a mechanical consequence of recording a new version.

**Pickup window.** *Simulator policy, no source rule:* the window runs from the issue date through the same weekday one week later, expressed as a local calendar date, and the hold expires at the counter's local close of business (17:00 America/New_York) on that date. Checked against the shared case: a hold issued Monday 20 July 2026 → "through Monday 27 July 2026", expiring 2026-07-27T21:00Z. Before `expires_at` the hold stands and is never expired early; after it, only `EXPIRED` is available as an outcome. Windows are stored as local dates and rendered with their UTC instants; they are legitimate future attributes of the hold.

**Lifecycle.**
`WAITING` → (allocation) `HELD` + hold `OPEN` + notice `QUEUED` → notice `SENT`/`DELIVERED` (or `SUPPRESSED`/`FAILED`, which do **not** affect the hold) → one of:
- `FILLED`: the reader collects; the line is `FILLED`, the copy is sold at the counter (the counter records the collection, not the sale accounting), the hold mirrors as `close_hold_reference` `FILLED`.
- `EXPIRED`: the window elapsed and the sweep ran; the line is `EXPIRED` — **terminal** (simulator choice: a reader who misses the window must place a new order, which WebStore hands over as a new line with a new `placed_at`; this avoids a silent re-hold loop while keeping the shelf honest). The copy becomes allocatable and the next waiting line may be filled.
- `CANCELLED`: the order line was withdrawn or the hold was mis-keyed; the line becomes `WITHDRAWN` for a withdrawal, or returns to `WAITING` at its original position for a mis-keyed hold.
- `RELEASED`: the copies return to the shelf without a sale (e.g. StockRoom voids the posting they rested on); the line returns to `WAITING`.

**Evidence and correction.** Every consequential decision names its evidence: the allocation cites the stock position version; the close cites the outcome event (collection at the counter, the elapsed window, the withdrawal, the voided posting); the notice cites the hold and destination. Corrections are append-only and never erase: a mis-keyed line is corrected under a reason code and the queue re-orders; a mis-keyed hold is corrected, or closed `CANCELLED` with `WRONG_LINE`/`WRONG_VARIANT` and a fresh `hold_reference` issued for the correct line (a closed hold is **not** reopened — StockRoom's mirror has no reopen operation, so the replacement-hold path is the supported recovery and keeps the shared key honest). Mistaken identity is covered by pointing the corrected hold at the right line and re-issuing the notice to that reader's destination; a notice sent to the wrong destination is recorded as a failed/suppressed attempt and resent to the corrected one. A `placed_at` typed wrongly is correctable and must move the line's position, including into or out of the oldest-34 band. An unsent artifact is simply absent: a line recorded but not yet allocated has no hold, and a hold with a `QUEUED` notice has not yet reached the reader.

**What the operator may not assert.** The counter cannot claim copies it has not seen on a current version, cannot mark a line `FILLED` without a recorded collection, cannot confirm a refund or restock (ReturnsWindow and StockRoom own those), and cannot recompute or adjust the captured USD amount. A caller-supplied "34 copies arrived" is not evidence — only the mirrored version is.

**Substitution paths (simulator adaptations, flagged).** Two shared-outcome paths require the counter to hold something other than what the line ordered:
1. *Variant substitution.* The shared completion requires the counter to fill the next waiting (new-copy) line from the **used** copy that ReturnsWindow restocks (34 new / 7 used). Because the storefront's captured amount must stand and the counter may not reprice, the hold is allowed to carry a different sellable variant only when the line records `variant_substitute_allowed`. Draft must decide where that flag comes from — most plausibly the WebStore order line (the shopper accepted a used copy) — and the notice must state which variant is held.
2. *Edition substitution.* If CourseShelf records the adoption revision approving the 3rd edition, StockRoom posts the 2 substituted copies as sellable and the counter fills two more waiting lines. The hold then records the held edition plus the `alternate_adoption_reference` the merchandising coordinator issued; the counter never decides sellability itself and never invents that reference.
Both are local mechanisms required to keep the shared observable outcomes reachable; they are not vendor behavior, and the alternative (a rule that only ever matches the ordered variant/edition) would make the brief's 35th and 36th fills unreachable.

**Time.** Single clock, America/New_York on Monday 20 July 2026 10:00 (EDT, UTC−4), matching the shared `initial_time`; counter hours 09:00–17:00 local, Monday–Friday, used for the expiry instant. No skew, no future-event tolerance.

## 6. Reference Data

**Closed sets (shared with the ecosystem; the counter validates every write against them):**
- Variants: `NEW`, `USED`, `RENTAL`.
- Conditions (carried for context only, owned by DeliveryDock/ReturnsWindow): `NEW`, `USED-GOOD`, `USED-FAIR`, `DAMAGED`.
- Term `FA26`; course `BIOL 201`; classes begin Monday 31 August 2026.

**Counter-local closed sets:**
- Line sources: `WEB_ORDER`, `COUNTER_PREPAID`.
- Line statuses: `WAITING`, `HELD`, `FILLED`, `EXPIRED`, `WITHDRAWN`, `VOID`.
- Hold statuses: `OPEN`, `FILLED`, `EXPIRED`, `RELEASED`, `CANCELLED`.
- Close reason codes (with line effect): `PICKED_UP`→FILLED, `WINDOW_ELAPSED`→EXPIRED, `CUSTOMER_CANCELLED`/`ORDER_WITHDRAWN`→WITHDRAWN, `WRONG_LINE`/`WRONG_VARIANT`→WAITING, `STOCK_POSTING_WITHDRAWN`/`READER_DECLINED`→WAITING.
- Correction reason codes: `MIS_KEYED_LINE`, `WRONG_CUSTOMER`, `WRONG_EDITION`, `WRONG_VARIANT`, `WRONG_QUANTITY`, `WRONG_PLACED_TIME`, `DUPLICATE_LINE`, `WRONG_DESTINATION`, `READER_REQUEST` (window extension).
- Notice kinds: `HOLD_READY`. Channels: `EMAIL`, `SMS`. Notice statuses: `QUEUED`, `SENT`, `DELIVERED`, `FAILED`, `SUPPRESSED`. Failure/suppression codes: `NO_DESTINATION`, `INVALID_DESTINATION`, `PROVIDER_REJECTED`, `MAILBOX_FULL`.
- Policy constants: pickup window = 7 calendar days from issue date, expiry at 17:00 local on the end date; counter open 09:00–17:00 local Mon–Fri; all counts whole copies; all amounts USD carried, never computed.

**Prerequisite records (not a closed catalog — they arrive through the peers' normal paths and may legitimately change):**
- The FA26 BIOL 201 adoption facts (adopted 4th edition with its printed ISBN-13, `NEW`/`USED`/`RENTAL` sellable, no alternate approved at open) — read from CourseShelf; the counter stores only the identity it needs and must not invent an ISBN.
- One mirrored StockRoom stock position version at 10:00 local showing, for the 4th edition: `NEW` on_hand 0 / available 0; `USED` on_hand 6 / available 6. Version number is StockRoom's; Draft picks a reachable value.
- The 41 opening `WAITING` lines: 29 `WEB_ORDER` (one being Marisol Quintero, order placed 2026-07-17, one new copy, captured amount as handed over) and 12 `COUNTER_PREPAID`, all 4th edition / `NEW` / quantity 1, with `placed_at` instants interleaving the two sources. **Constraint from the shared contract:** Marisol's position must be within the oldest 34 so the 34-copy allocation includes her; her exact position is Draft's fixture choice, not a source fact.
- No holds and no notices exist at 10:00; the 6 available `USED` copies have no waiting `USED` line, so the opening allocation run yields nothing for `NEW` (available 0) and nothing for `USED` (no lines).
- DeliveryDock's receipt reference, BuyerDesk's purchase-order reference and ReturnsWindow's disposition reference are *peer* values the operator may cite when reconciling a release, never inputs to allocation.

## 7. Response Examples

**Limitation.** No public specification exists for this desk's own records, and this run could not verify any vendor's response documentation. ServiceCounter's record, list, board, pagination and error JSON is therefore simulator-local and left to Draft; the established business fields and their consequences are fixed in §3 and §5. No wire example for ServiceCounter is presented as a source shape.

**Analog semantics relied on (unverified here, recalled from published documentation — semantics only, no endpoint claimed):**

| Analog | Documented construct | What it grounds |
|---|---|---|
| Koha ILS holds (`reserves` table; Koha REST holds resource) | `priority` (1 = next to be filled), `reservedate`, `waitingdate` (hold reached the shelf), `expirationdate`, `suspend`/`suspend_until`, `cancellationdate` | oldest-request-first queue, a distinct "waiting on the shelf" state, an expiry date after which the hold stops resolving, and cancellation as an explicit dated outcome |
| Shopify Admin GraphQL inventory | `InventoryReservation` with `quantity`, `reservedUntil`, `expectedAt`, and the reserve/release mutations | a reservation that carries the exact quantity held and a hard expiry instant, released rather than deleted |
| Shopify Admin GraphQL fulfillment holds | `fulfillmentHold` with a coded `reason` plus free-text `reasonNotes` | a hold reason is a closed code with a human note, and holds are placed and released as separate events |

Two consequences Draft should preserve from those analogs rather than from any vendor payload: (a) queue position is derived from request order and survives status churn; (b) a hold's expiry is a stored instant, and a released reservation returns its copies to the pool instead of vanishing — which is exactly how StockRoom's `close_hold_reference` statuses (`FILLED`, `RELEASED`, `EXPIRED`, `CANCELLED`) make copies available to the next waiting line.

**Conflicts checked:** none material. The shared counts are internally consistent (29 + 12 = 41 lines; 41 − 34 = 7 waiting after the receipt, then 6 after the restock fill, matching "six waiting lines remain"); the 27 July window is consistent with a 7-day policy from 20 July; StockRoom's mirrored hold fields (`hold_reference`, `edition_id`, `variant_code`, `quantity`, `recorded_at`, `pickup_window_end`) and its close statuses match the hold contract above. The one gap flagged for Draft rather than resolved by invention is the origin of `variant_substitute_allowed` (§5), which the shared completion requires and no member currently supplies.