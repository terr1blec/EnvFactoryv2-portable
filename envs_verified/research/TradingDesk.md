1. **Direction**
   TradingDesk — the simulated order-execution desk of the MarketDesk ecosystem: the trader registers PortfolioBook's approved instruction reference, places simulated limit orders no larger than the approved quantity, records partial fills as executions with fee and trade date, and cancels any unfilled remainder, never touching cash or positions.

2. **Overview**
   One signed-in operator (the club's trader) works a small connected set of workflows on an otherwise empty desk at opening (2026-07-20T14:00:00Z / 10:00 America/New_York): (a) register the approved instruction handoff (`approval_ref`, approved quantity, approved limit price, currency, validity) that PortfolioBook issued; (b) place a simulated order against it; (c) record one or more executions — the simulated venue may fill only part of the order — each carrying filled quantity, price, `fee_usd`, trade date and venue timestamp; (d) cancel the unfilled remainder so the order reads `filled` or `cancelled` with a non-zero filled quantity; (e) serve each execution by `execution_ref` to SettlementDesk. The desk holds no cash, positions, watchlist, NAVs or news: it neither reads nor moves club money, and it does not settle.
   Grounding: the operation semantics (order lifecycle, partial fills, cancel, fill-activity readback, replace) follow the **Alpaca Trading API v2** order model — notably its documented order-status enum, `filled_qty`/`filled_avg_price`/`leaves_qty` accounting, `DELETE /v2/orders/{order_id}`, `PATCH /v2/orders/{order_id}` replace semantics and the `FILL` account activity — plus FIX 4.4 `ExecutionReport`/`OrderCancelRequest` quantity accounting (`LastQty`, `CumQty`, `LeavesQty`). These are **reference semantics only**: TradingDesk is a local simulated venue, not an Alpaca endpoint, and no Alpaca call is made. Alpaca's paper-trading host is itself a simulated environment, which is why its vocabulary was chosen; its actual HTTP paths, JSON envelopes, string-encoded decimals and error bodies are *not* reproduced locally (see §7).
   Scope exclusions, stated once: no cash/position mutation, no settlement or trade/settlement-date ownership (SettlementDesk), no approval decisions (PortfolioBook), no market data or pricing (MarketFeed), no fund NAV path (FundDesk — a subscription never enters this desk), no order routing to any live venue, no margin, no short selling, no order types beyond limit.

3. **Entities**
   *Simulator-local records; names, IDs and state layout are Draft's. Wire keys that are fixed by the shared contract are marked “contract”.*

   - **ApprovedInstructionRegistration** — the trader's copy of PortfolioBook's approval, and the only authority to trade. Fixed handoff keys (contract): `approval_ref`, `approved_quantity`, `approved_limit_price`, `limit_currency`, `validity_type`, `valid_until`, `valid_until_local`. The registration also records the instrument the approval names, because an order needs it: `symbol`, `quote_currency`, `asset_class`, `side` (read from the cited instruction; PortfolioBook's instruction carries `side`, `symbol`, `quote_currency`). Local derived fields: `registered_at`, `registered_by`, `approval_standing` (standing | withdrawn | superseded | expired), `ordered_quantity` (quantity on live orders), `filled_quantity`, `placeable_quantity` (= approved_quantity − ordered_quantity − filled_quantity), `last_order_ref`.
     Relationship: one registration → zero or more orders; an approval never authorises more than `approved_quantity` in total filled quantity.
   - **SimulatedOrder** — one order placed against exactly one registration. Fields: `order_ref` (desk-assigned), `client_order_ref` (operator/venue idempotency key, the analogue of Alpaca's `client_order_id`), `approval_ref` (contract), `symbol`, `quote_currency`, `side`, `order_type` (`limit` only), `quantity`, `limit_price`, `limit_currency`, `validity_type`, `valid_until`, `status` (open | partially_filled | filled | cancelled), `filled_qty`, `filled_avg_price`, `leaves_qty` (= quantity − filled_qty − cancelled_qty), `cancelled_qty`, `submitted_at`, `updated_at`, `cancelled_at`, `cancel_reason_code`, `version`, `supersedes_order_version`. Quantities are in the instrument's base unit (fractional for digital assets, base-currency units for a currency pair); prices are in `quote_currency` per unit.
   - **Execution** — one venue fill for one order; the unit SettlementDesk settles. Fields: `execution_ref` (contract — the reference the clerk hands back), `order_ref` (contract), `approval_ref`, `symbol`, `quote_currency`, `side`, `filled_quantity` (contract: “filled quantity”), `price` (contract; PortfolioBook maps it to `price_per_unit`), `fee_usd` (contract; PortfolioBook maps it to `fee_usd`), `trade_date` (contract, ISO date), `executed_at` (venue instant, America/New_York rendering available), `venue_trade_ref` (dedupe key), `status` (live | superseded | voided), `version`, `supersedes_execution_version`, `void_reason`, `recorded_at`. `execution_ref` stays stable across correction versions so a downstream settlement re-reads the same reference.
   - **ApprovalStandingNotice** — the trader's mirror of a PortfolioBook withdrawal, supersession or expiry of an approval (`approval_ref`, `standing`, `effective_at`, `note`, `recorded_at`). It never edits the approval's quantity, price or validity, and it never itself cancels an order.

   No cash, cash-amount, position or NAV field exists anywhere in this desk; that absence is the responsibility boundary, not an omission.

4. **Tools**
   Capabilities and constraints only; local names, arguments and envelopes are Draft's.

   - **register_approved_instruction** — records the contract handoff (approval_ref, approved quantity, limit price, limit currency, validity type, valid_until, valid_until_local) together with the instrument and side the approval names. Refuses a non-positive or non-fractional-approved quantity, a `limit_currency` that differs from the instrument's `quote_currency` (a mismatch is surfaced, never converted — the club has no documented conversion here), a `valid_until` already at or before current time, and a re-registration of the same `approval_ref` whose fixed values disagree (identical re-registration returns the existing registration unchanged). Effect: makes `place_order` possible for that approval only.
   - **record_approval_standing** — mirrors a PortfolioBook withdrawal/supersession/expiry with its effective instant. Effect: blocks further placements on that approval and flags any open order as “approval no longer standing” so the trader can cancel the remainder; it does not retroactively void executions already recorded.
   - **get_approved_instruction** — readback of one registration: handoff fields, standing notices, ordered/filled/placeable quantity, and its orders and executions with derived progress.
   - **list_approved_instructions** — discovery of a previously registered `approval_ref` by symbol, standing or registration window (paginated).
   - **place_order** — places one simulated limit order against a registration for no more than the placeable quantity. Refuses: unknown or unregistered `approval_ref`; standing not `standing`; quantity ≤ 0 or > placeable quantity; limit price worse than the approved limit (buy above / sell below); limit currency ≠ quote currency; current time at or after `valid_until`; duplicate `client_order_ref` with different values. Effect: order `open`, `leaves_qty = quantity`, quantity committed against the approval. Documented Alpaca analogue: `POST /v2/orders` with `symbol`, `qty`, `side`, `type=limit`, `time_in_force`, `limit_price`, `client_order_id`; the response carries `status`, `filled_qty`, `filled_avg_price` (null until filled) and `leaves_qty`-style accounting via `filled_qty`/`qty`.
   - **correct_order** — repairs a mis-keyed order (quantity, limit price, validity end) while the order is open with no executions, keeping `order_ref` and bumping `version`. Refuses once any execution exists (the correction would change what a fill means) and refuses a quantity above the approval's placeable quantity plus the order's own quantity. *Adaptation note:* Alpaca's `PATCH /v2/orders/{order_id}` is a **replace** that returns a new order `id` and sets `replaced_by`/`replaces`; the local desk deliberately keeps one stable `order_ref` so executions and the downstream settlement link stay intact.
   - **cancel_order** — cancels the unfilled remainder of an `open` or `partially_filled` order with a reason code (including `validity_expired` when current time has passed `valid_until`, and `approval_withdrawn`). Effect: `cancelled_qty = leaves_qty`, `status = cancelled`, `cancelled_at` set, filled quantity preserved. Refuses a `filled` or already `cancelled` order. Documented analogue: `DELETE /v2/orders/{order_id}` → 204 with no body; a non-cancelable order is an error.
   - **record_execution** — records one venue fill for an order: filled quantity, price, `fee_usd`, `trade_date`, `executed_at`, `venue_trade_ref`. Refuses: order not `open`/`partially_filled`; quantity > `leaves_qty`; price outside the order's limit; negative fee; trade date before the order's trade date or after `valid_until`'s date; duplicate `venue_trade_ref`. Effect: assigns `execution_ref`, recomputes `filled_qty`, `filled_avg_price`, `leaves_qty`, moves status `open → partially_filled` or `→ filled` when leaves reach zero. Documented analogue: a `FILL` account activity (`order_id`, `qty`, `price`, `cum_qty`, `leaves_qty`, `transaction_time`, `side`, `symbol`).
   - **correct_execution** — supersedes a mis-keyed execution (price, quantity, fee, trade date, executed_at) with a new version under the **same** `execution_ref`, keeping the prior version readable and recomputing the order's filled quantity; refuses a correction that would push cumulative fills past the order quantity or outside its limit. Because `execution_ref` is stable, SettlementDesk re-reads the corrected values.
   - **void_execution** — marks an execution recorded against the wrong order, wrong instrument, wrong side or a duplicate as `voided` with a reason, and recomputes the order's filled quantity, average price, leaves and status. It refuses nothing on grounds of settlement (this desk has no settlement view) but must state that a voided execution is not settleable and that a settlement already recorded against it can only be corrected in SettlementDesk — the trader cannot reverse cash.
   - **get_order** — readback: approved quantity, order quantity, filled quantity, cancelled quantity, leaves, average fill price, status, derived outcome (fully filled | partially filled and cancelled | cancelled unfilled), approval standing flag, correction history and its executions.
   - **list_orders** — recovery/discovery of `order_ref` by status, `approval_ref`, symbol or submission window; paginated.
   - **get_execution** — the handoff read SettlementDesk uses by `execution_ref`: order ref, approval ref, symbol, quote currency, side, filled quantity, price, `fee_usd`, trade date, executed_at, status and version. Voided and superseded executions remain resolvable with their status so the clerk can see why an amount changed.
   - **list_executions** — lists execution references by order, trade date, symbol or status, to recover a reference from a previous session.
   - **get_trading_reference_data** — closed catalogs an operator must pick from (sides, order types, validity types, order statuses, cancel reason codes, void reasons, approval standings, currencies) plus the America/New_York rendering of an instant (EDT, UTC−4 in July 2026).

   Out of scope and deliberately absent: any cash/position mutation, any settlement or settlement-date field, any market-data or NAV read, any order-type matrix (bracket/OCO/stop/notional), any account, funding or withdrawal operation.

5. **State & Rules**
   - **Opening state.** The shared brief fixes that no order and no settlement exists for this decision; accordingly the desk opens with **no** registrations, orders or executions, and only its reference catalogs. The club's watchlist, cash and positions live in PortfolioBook and are not prerequisites held here; the first reachable write is `register_approved_instruction` against a `approval_ref` PortfolioBook actually issued.
   - **Approval is the only authority.** An order can only be placed against a registered, standing approval, and `filled_quantity + open_order_quantity ≤ approved_quantity` at all times. A cancelled remainder frees capacity for a further order inside the same approval (a legitimate replacement of an unfilled remainder, not a new authority). Caller-supplied quantities, prices or currencies that contradict the registered handoff are refused, never silently adjusted.
   - **Price and currency.** Orders are limit-only: buy limit ≤ `approved_limit_price`, sell limit ≥ `approved_limit_price`; an execution price must satisfy the order's own limit. `limit_currency` must equal the registration's `quote_currency`; the club converts currency only where a documented rate exists, and none is supplied here, so a currency mismatch is a refusal to surface, not a conversion.
   - **Validity and time.** `valid_until` / `valid_until_local` are copied from the approval and bound the order. No order may be placed at or after `valid_until`, and an execution's `trade_date` must fall within the order's life. Current time is the shared opening instant; future expiry is a legitimate future attribute and is not pre-applied — expiry becomes effective only through the operator's `cancel_order` with `validity_expired` once the instant has passed. No automatic scheduler and no clock skew tolerance is assumed.
   - **Partial fills and terminal states.** Zero or more executions may be recorded while the order is open; when cumulative filled quantity equals the order quantity the order is `filled` and nothing remains to cancel; otherwise cancellation yields `cancelled` with `filled_qty > 0` and `cancelled_qty > 0` — the workflow's “partially filled and cancelled”. A cancelled remainder has no execution and therefore no settlement; the desk must not create a zero-quantity execution to represent it.
   - **Execution is the handoff unit.** Each execution is immutable as to identity (`execution_ref`) and versioned as to content. SettlementDesk settles executions only; TradingDesk never states a settlement date, cash amount or settled quantity, and never marks anything settled.
   - **Correction coverage.** (a) Mis-keyed order before any fill → `correct_order`, same `order_ref`, new version. (b) Mis-keyed execution (wrong price, quantity, fee or trade date) → `correct_execution`, same `execution_ref`, new version, prior version retained; downstream must re-read the current version rather than a cached amount. (c) Execution against the wrong order/instrument/side or a duplicate → `void_execution` with reason, order quantities recomputed; the voided reference stays resolvable so a settlement built on it can be identified. (d) A withdrawal, supersession or expiry of the approval after placement → `record_approval_standing`, which blocks new placements and flags the open order; the trader then cancels the remainder explicitly rather than the desk erasing the original order. (e) An order never placed is simply not created — there is no “cancelled” record for an order that was never submitted.
   - **No money movement, no settlement.** The desk holds no cash or position state and cannot reverse a settlement. Any statement showing reduced cash or a new position is PortfolioBook's, produced from SettlementDesk's settlement; this desk's observable result is the order's filled quantity, average price and cancelled remainder plus the execution references.
   - **Provenance labels.** Sourced: order-status vocabulary, `filled_qty`/`filled_avg_price`/leaves accounting, cancel returning no content, replace issuing a new id, `FILL` activity fields (Alpaca Trading API v2 docs); `LastQty`/`CumQty`/`LeavesQty` accounting (FIX 4.4). Simulator choices: limit-only orders, the approved-price inequality, the placeable-quantity formula, stable `order_ref`/`execution_ref` across corrections, `fee_usd` per execution, `venue_trade_ref` dedupe, cancel reason codes, approval-standing mirroring, and the derived outcome label. Unknown/left to Draft: exact status subset and naming, ID formats, pagination defaults, error codes and whether a `partially_filled` order may rest after a fill (this desk assumes it may, until cancelled).

6. **Reference Data**
   Small closed catalogs the operator must pick from; a few representative entries each. Values are simulator-local unless noted.
   - **Sides**: `buy`, `sell` (Alpaca-documented values).
   - **Order types**: `limit` only. (`market`, `stop`, `stop_limit`, `trailing_stop`, bracket/OCO/OTO are documented Alpaca types and are intentionally excluded because the approval fixes a limit price.)
   - **Validity types**: `day`, `gtc`, `ioc`, `fok` as Alpaca's `time_in_force` values, with `gtc` the club's default for the digital-asset case; validity maps to `valid_until` and, once passed, to a `validity_expired` cancellation.
   - **Order statuses** (documented Alpaca enum, restricted locally): documented set includes `new`, `accepted`, `pending_new`, `partially_filled`, `filled`, `canceled`, `expired`, `replaced`, `pending_cancel`, `pending_replace`, `rejected`, `done_for_day`, `stopped`, `suspended`, `calculated`; the local desk uses `open`, `partially_filled`, `filled`, `cancelled` and keeps the mapping note so Draft can choose.
   - **Cancel reason codes** (local): `unfilled_remainder`, `validity_expired`, `approval_withdrawn`, `operator_correction`.
   - **Execution void reasons** (local): `wrong_order`, `wrong_instrument`, `wrong_side`, `duplicate_fill`, `pricing_error`.
   - **Approval standings** (mirrors PortfolioBook's approval states): `standing`, `withdrawn`, `superseded`, `expired`.
   - **Currencies / units**: ISO 4217 `USD` plus the instrument's quote currency; quantity unit is the instrument's base unit with the instrument's price precision (fractional for digital assets). No conversion table exists here.
   - **Local time rendering**: `America/New_York`, UTC−4 in July 2026 (EDT), for `valid_until_local` and execution instants.
   Which workflow needs them: validity types and the approved-price inequality gate `place_order`; cancel reasons gate `cancel_order`; void reasons and standings gate the correction and withdrawal paths; currency/unit entries prevent a mis-keyed order in the wrong denomination. Prerequisite data (approval handoff, instrument identity) arrives from PortfolioBook's approval, not from seeded fixtures here.

7. **Response Examples**
   *Limitation:* no public specification for a “TradingDesk” exists — it is a simulator-local venue. The shapes below are **verified-source reference shapes from my knowledge of the Alpaca Trading API v2 documentation (Orders, Account Activities; not re-verified in this run)** and are shown only to fix the semantics of partial fills, cancels and fills. Local record/list/pagination/error JSON is Draft's to define; do not copy Alpaca's envelope, string-encoded decimals, UUID style or HTTP paths as the local contract.

   Alpaca `POST /v2/orders` order object (abridged; decimals are strings; unfilled price and timestamps are null):
   ```json
   {
     "id": "61e69015-8549-4bfd-b9c3-01e75843f47d",
     "client_order_id": "eb9e2aaa-f71a-4f51-b5b4-52a6c565dad4",
     "created_at": "2026-07-20T14:00:00.000000Z",
     "submitted_at": "2026-07-20T14:00:00.000000Z",
     "filled_at": null,
     "canceled_at": null,
     "expired_at": null,
     "replaced_at": null,
     "replaced_by": null,
     "replaces": null,
     "asset_id": "b0b6dd9d-8b9b-48a9-ba46-b9d54906e415",
     "symbol": "BTC/USD",
     "asset_class": "crypto",
     "notional": null,
     "qty": "0.500000000",
     "filled_qty": "0",
     "filled_avg_price": null,
     "order_type": "limit",
     "type": "limit",
     "side": "buy",
     "time_in_force": "gtc",
     "limit_price": "60000",
     "stop_price": null,
     "status": "new",
     "extended_hours": false,
     "legs": null
   }
   ```
   After a partial fill, the same order reports `"status": "partially_filled"`, `"filled_qty": "0.2"`, `"filled_avg_price": "59850.5"` while `"qty"` is unchanged — the remaining quantity is derived (`qty − filled_qty`), which is why the local desk states `leaves_qty` explicitly.

   `DELETE /v2/orders/{order_id}` returns **204 No Content** with an empty body; cancelling an order that is not cancelable is an error, not a silent no-op. After cancellation the order carries `"status": "canceled"` and a non-null `"canceled_at"` while retaining its filled quantity.

   `PATCH /v2/orders/{order_id}` (replace) returns a **new** order object with a new `id`; the original later shows `"status": "replaced"`, `"replaced_by": "<new id>"`, and the new order shows `"replaces": "<old id>"`. This new-identity behaviour is exactly what the local `correct_order` deliberately does **not** copy.

   `GET /v2/account/activities?activity_types=FILL` fill activity (fields per documented model):
   ```json
   {
     "id": "20260720100500123::0f9a2b1c-1f2e-4a5b-8c9d-000000000001",
     "activity_type": "FILL",
     "transaction_time": "2026-07-20T14:05:00.123456Z",
     "type": "fill",
     "price": "59850.5",
     "qty": "0.2",
     "side": "buy",
     "symbol": "BTC/USD",
     "leaves_qty": "0.3",
     "order_id": "61e69015-8549-4bfd-b9c3-01e75843f47d",
     "cum_qty": "0.2"
   }
   ```
   Note the documented fill activity carries **no fee field**; `fee_usd` on the local execution is a simulator adaptation required by the shared contract, and it is the only USD cash figure this desk emits. `transaction_time`/`id` values above are illustrative, not observed data.