# GlowDesk — A Beauty-Salon Management Simulation

## 1. Direction
GlowDesk fills the *personal-services operations* gap: a beauty salon where the agent must (a) run an appointment-based client schedule with hidden no-show and delay dynamics, (b) discover how physical equipment wears, fails, and can be probed with stress tests, (c) manage service contracts that can only be amended inside hidden windows, and (d) actively collect payments before receivables and cash-flow constraints bite. It is the counterpart to restaurant (TheHiddenBistro/TheLineKitchen) and travel-booking (ActivityBooking/HotelBooking) worlds: a service business whose "inventory" is staff time, equipment life, and contract entitlements.

## 2. Overview
The agent manages **GlowDesk**, a 6-seat salon with 6 staff and 10 pieces of equipment, over **30 operating days**. Each day, confirmed appointments execute: clients show up late or not at all, staff perform services that consume skill, equipment wear, and sterilized tools, and checkout produces revenue, tips, and invoices. Between days the agent accepts/declines/reschedules bookings, collects deposits, runs **stress tests** and maintenance on equipment, creates/amends/cancels client **service contracts** (memberships and packages), and collects **payments** (deposits, balances, no-show fees, autopay). The core loop is: *plan tomorrow's schedule → run the day → read the DayReport → probe hidden state (equipment, contracts, clients, finances) → act*. Success at day 30 requires `cumulative_profit ≥ $8,000`, `reputation ≥ 75`, at most **1 equipment breakdown**, no grade-D health inspection, and **≥ 3 active contracts**. The salon fails immediately if `cash < 0` at any day end.

Four resource pools tie everything together and are where the hidden mechanics live: **equipment life** (wear/failure/stress tests), **staff energy** (fatigue/rest), **contract entitlements** (visits, fair-use caps, amendment windows), and **client money** (deposits, balances, fees).

---

## 3. Entities

### 3.1 Salon (global)
| field | type | constraints / default | description |
|---|---|---|---|
| salon_id | string | `"glowdesk-001"` | Fixed id. |
| day | int | 0 → 30 | Current operating day. Incremented by `advance_day`. |
| cash | float | 2500 | Liquid funds. Deducted by wages, overhead, supplies, parts, maintenance, tests, fines; increased by payments collected, deposits, tips, contract billings. If < 0 at day end → forced closure (episode fails). |
| cumulative_profit | float | 0 | Sum of daily net profit. Win metric. |
| reputation | float | 60 | 0-100; **visible only as band**: `struggling`(<40), `steady`(40-59), `popular`(60-74), `renowned`(75-89), `beloved`(≥90). |
| hygiene_score | float | 80 | 0-100; **hidden numeric**; visible band: `sparkling`(≥85), `clean`(70-84), `acceptable`(55-69), `questionable`(40-54), `poor`(<40). |
| receivables_total | float | 0 | Sum of all open invoice balances. Visible. |
| incident_count | int | 0 | Equipment breakdowns / liability events. Win metric (must be ≤1). |
| last_inspection_day | int | -5 | Next health inspection occurs 8-14 days after last. Hidden. |
| notes | list | [] | Free-text hypotheses. |

### 3.2 Service (reference data — see §6.1)
Fields: `service_id`, `name`, `category` (`hair|nails|skin|body`), `duration_min` (visible), `price` (visible), `role_required` (`stylist|nail_tech|esthetician|therapist`), `equipment_required` (list of equipment types), `consumable_cost` (hidden, ~5-20% of price), `deposit_pct` (hidden: 0 for standard/nail, 25 for skin/body, 50 for chemical, 100 for spa/bridal), `notice_hours` (24 standard, 48 chemical/lash, 72 bridal/spa — hidden), `wear_points` (hidden per-equipment dict, e.g. blowout: `{dryer: +4, styling_chair: +1}`; balayage: `{dryer: +6, styling_chair: +2}`), `visit_weight` (hidden, see C5), `requires_patch_test` (bool, true for chemical + new clients).

### 3.3 StaffMember
| field | type | default | description |
|---|---|---|---|
| staff_id | string | — | e.g. `staff_sasha`. |
| name | string | — | Sasha, Marcus, Tessa, Yuki, Priya, Jonas. |
| role | string | — | `stylist` (x3), `nail_tech`, `esthetician`, `therapist`. Immutable. |
| visible_skill | int | 4-8 | 1-10, shown by `view_staff`. |
| skill_ceiling | int | hidden | Training raises visible_skill up to this ceiling, then stalls with a note. |
| license | list | hidden subset | e.g. `chemical` (color/balayage/keratin), `lashes`. Tessa (junior) lacks `chemical`; assigning her a chemical service is refused at booking time: "Tessa is not licensed for chemical services." |
| wage_daily | float | 90-150 | Visible. |
| fatigue | float | hidden 0-100 | +12 per worked day, −35 per rest day, +5 if >6 appointments. Bands via `view_staff`: `energized`(<26), `fresh`(26-50), `steady`(51-60), `tired`(61-80), `worn out`(>80). |
| loyalty | float | hidden 0-100 | Falls when overworked/overcharged; staff may quit if < 20 (visible only as a resignation note). |
| shifts_worked | int | 0 | Consecutive days worked. |
| status | string | `working` | `working|rest|sick`. `sick` auto-set by fatigue; clears after 1 day rest. |

### 3.4 Equipment
| field | type | default | description |
|---|---|---|---|
| equipment_id | string | — | `hood_dryer_a`, `hood_dryer_b`, `clipper_kit`, `autoclave`, `uv_lamp`, `facial_steamer`, `massage_table`, `styling_chair_a`, `pedicure_basin`, `wax_warmer`. |
| equipment_type | string | — | `dryer|clipper|sterilizer|nail_lamp|steamer|table|chair|basin|warmer`. |
| usage_count | int | 0 | Visible counter of service uses. |
| wear | float | hidden 0-100 | Overall wear; sum-weighted from sub-components. |
| failure_threshold | float | hidden per unit | 70-95 depending on type; when `wear ≥ threshold` the *next* use fails mid-service. |
| effective_threshold | float | hidden | = failure_threshold minus defect penalty if latent defect present. |
| latent_defect | string \| null | hidden | e.g. `cracked_heating_element`, `worn_hydraulic`, `dull_blade`, `seal_fatigue`. Only one test mode reveals it. |
| sub_components | dict | hidden | `motor_wear`, `heating_element_health`, `filter_clog`, `blade_wear`, `seal_integrity`, `structural_fatigue`, `bulb_life`, `hydraulic_wear` (0-100 each). |
| condition_band | string | `excellent` | Visible via `inspect_equipment`: `excellent`(<30), `good`(30-55), `showing signs of wear`(55-70), `worn`(70-85), `failing`(≥85). |
| out_of_service | bool | false | Set true on breakdown until repaired. |
| part_required | string \| null | null | Set when a breakdown requires a part to fix. |

### 3.5 Client
| field | type | default | description |
|---|---|---|---|
| client_id | string | — | `cli_01`… |
| name | string | — | Seeded names (see §6.5). |
| tier | string | `new` | `new|regular|vip`; visible. |
| loyalty_score | float | hidden 0-100 | Grows with visits/payments; drives first-time forgiveness (C4). |
| no_show_count | int | 0 | Visible count; auto-cancels a contract after 2 in one term (R6). |
| no_show_rate | float | hidden 0-0.4 | Per-client no-show propensity. |
| balance_due | float | 0 | Unpaid invoices total. Visible in `view_client`. |
| credit_limit | float | hidden | `new` $60, `regular` $150, `vip` $250. Exceeding ⇒ balance hold (C3). |
| on_file_card | bool | varies | Needed for deposits and contract autopay. |
| preferred_staff | string \| null | — | Client may insist on a specific staff member (booking refusal otherwise). |
| sensitivity | string \| null | hidden | e.g. `dye_sensitive`, `acne_prone`, `coarse_hair`. Affects service quality/incident risk (patch test). |
| satisfaction | float | hidden | Moving average 0-100. |
| contract_id | string \| null | — | Active contract, if any. |

### 3.6 Appointment
`appointment_id`, `client_id`, `staff_id`, `service_id`, `day`, `start_min` (minutes after 10:00), `duration_min`, `status` (`requested|confirmed|checked_in|completed|no_show|cancelled|declined`), `deposit_paid` (bool), `deposit_amount`, `payment_status` (`unpaid|partial|paid|waived`), `fee_assessed` (float), `satisfaction` (hidden), `delay_min` (hidden), `notes`.

### 3.7 BookingRequest
`request_id`, `client_id`, `service_id`, `preferred_day`, `preferred_slot`, `source` (`online|phone|walkin`), `status` (`pending|accepted|declined|expired`), `expires_day` (requests expire after 3 days if unhandled), `requires_deposit` (hidden bool derived from service), `on_hold_reason` (nullable: `balance_hold` if C3 applies).

### 3.8 ContractPlan (reference data — see §6.4)
`plan_id`, `name`, `monthly_price`, `term_months`, `commitment_months`, `early_cancel_fee_months`, `cooling_off_days` (3), `included_services`, `visits_per_period`, `rollover_limit`, `fair_use_cap` (nullable, hidden), `discount_pct`, `amend_limit_per_term` (2), `billing_cycle_days` (30).

### 3.9 Contract
`contract_id`, `client_id`, `plan_id`, `status` (`active|grace|suspended|cancelled|expired`), `start_day`, `current_period_start`, `next_billing_day`, `term_end_day`, `commitment_end_day`, `auto_renew` (bool, default true), `payment_method`, `visits_used`, `visits_entitled`, `accrued_visits`, `rollover_used`, `pending_amendment` (nullable dict: what, effective_day), `amendments_this_term`, `payment_fail_count`, `notes`.

### 3.10 Invoice
`invoice_id`, `client_id`, `appointment_id` (nullable), `contract_id` (nullable), `type` (`appointment|contract|fee|amendment|deposit`), `amount`, `balance`, `status` (`draft|open|paid|void|past_due`), `due_day`, `created_day`, `paid_day`, `payment_method`, `notes`.

### 3.11 Payment
`payment_id`, `invoice_id`, `amount`, `method` (`card|cash|gift_card|deposit`), `date`, `kind` (`checkout|deposit|autopay|no_show_fee|cancel_fee|amendment_fee|waiver`).

### 3.12 Part
`part_id`, `name`, `for_type`, `price`, `delivery_delay_days` (arrives via `advance_day`). See §6.6.

---

## 4. Tools
All failure modes below are **observable behavior** (a refusal message, state left unchanged, or a status/note returned) — never error codes.

### Scheduling
- **view_dashboard()** — day, cash, cumulative_profit, reputation band, hygiene band, incident_count, receivables_total, active contracts count, count of pending booking requests. No failure.
- **view_calendar(day=None)** — for a day: list of appointments (client, service, staff, start, status) and per-staff booked minutes. No failure.
- **view_booking_requests()** — pending requests with client tier, service, preferred day/slot, and any `on_hold_reason` (e.g., "Client has an outstanding balance of $X — collect before booking."). No failure.
- **accept_request(request_id, staff_id=None, require_deposit=False)** — Confirms the appointment, assigning an available staff member (or `preferred_staff` if set and available; assigning someone else to a client with a preference returns: "This client only books with [staff]."). If `require_deposit=True`, attempts to collect the service's hidden deposit: if the client has no card on file, returns "Deposit could not be collected — [client] has no card on file. Booking remains pending."; otherwise the deposit is charged and `deposit_paid=True`. Fails (state unchanged) if: staff busy that slot ("[staff] is already booked at that time"), staff unlicensed for chemical service, staff fatigue > 80 (auto-rest next day: "Cannot schedule [staff] — they need rest."), equipment of the required type is out_of_service ("No available [equipment] for this service."), client on balance hold, or request expired. On success, returns the appointment with payment status.
- **decline_request(request_id)** — marks declined. Returns confirmation.
- **reschedule_appointment(appointment_id, new_day, new_slot)** — Moves the appointment. Refused if the appointment has `deposit_paid=True` and the new slot is within the service's notice window ("This appointment is secured by a deposit; it cannot be moved within [n] hours of its start."). Refused if staff busy / equipment unavailable at new slot. Otherwise moves it and returns new details.
- **cancel_appointment(appointment_id, reason)** — Salon-initiated cancel (e.g., staff sick, equipment broken). No fee, and the client is offered a free reschedule (reputation preserved). Returns confirmation and frees the slot (waitlisted clients appear as new requests).
- **assign_staff(appointment_id, staff_id)** — Changes the assigned staff **only if** `deposit_paid=False`; otherwise refuses: "This appointment is secured by a deposit; its details can no longer be changed." (see R4).
- **view_staff(staff_id=None)** — With no id: list of staff with role, visible_skill, wage, status, energy band. With id: adds license list (visible) and a qualitative note ("is hitting a training plateau", "seems near their limit").
- **train_staff(staff_id)** — Costs $50. Raises visible_skill +0.5 up to hidden ceiling; at ceiling returns "No further improvement seems possible." (visible plateau note).
- **schedule_rest(staff_id, day)** — Marks a rest day; fatigue −35 on that day's advance. Refused if the staff has confirmed appointments that day unless the agent cancels them first.

### Equipment & hygiene
- **inspect_equipment(equipment_id)** — Returns `usage_count`, condition_band, and symptom prose driven by the highest sub-component, e.g. dryer: "wheezing, as if struggling to pull air" (`motor_wear`/`filter_clog` high), "smells faintly of burnt dust" (`filter_clog` critical), "heats unevenly" (`heating_element_health` low); chair: "creaks and wobbles under load"; autoclave: "door seal looks dry and cracked". Never returns numeric wear. Also returns whether a part is required.
- **run_stress_test(equipment_id, mode)** — See **R2**. Costs cash and adds wear. Returns bands per revealed sub-component, overall remaining life (`high|medium|low|critical`), and may reveal a latent defect. Unsupported mode: "This test is not applicable to [equipment]."
- **perform_maintenance(equipment_id, action)** — See **R3**. Costs $20-60. Returns either "Maintenance complete — [equipment] seems smoother." or the warning "The maintenance was performed, but it doesn't seem to have addressed anything." Wrong actions may silently add hidden wear (e.g., lubricating a dryer motor gums it) revealed next day as worse symptoms.
- **order_part(part_id)** — Deducts price, schedules delivery after hidden `delivery_delay_days` (arrives on `advance_day`). Returns ETA.
- **run_sterilization_cycle()** — Runs the autoclave (if operational): adds `sterile_batches=+1`, each batch covering 12 nail/skin/lash services; costs $8; wears autoclave `heating_element_health` −2 and increments autoclave usage. Refused if autoclave out_of_service: "The autoclave is out of service — nail and skin services are at risk." (see R7).
- **view_sterilization()** — Returns `sterile_batches` remaining and autoclave condition band. No failure.
- **clean_salon()** — Costs $25, hygiene +5. Returns new hygiene band.

### Contracts
- **view_contract(contract_id)** — Returns plan, status, start_day, current_period_start, next_billing_day, visits_used/entitled, accrued_visits, rollover_used, amendments_this_term, pending_amendment, payment_fail_count. Never returns fair_use_cap or amend window.
- **create_contract(client_id, plan_id, payment_method='card')** — Requires client card on file. Starts `active`; bills prorated first period; 3-day cooling-off window begins. Returns contract. Refused if client already has an active contract.
- **amend_contract(contract_id, changes)** — `changes` may include `plan_id` (upgrade/downgrade), `add_service`, `remove_service`, `auto_renew`. See **R5**. Downgrade during commitment refuses unless early-cancel fee is accepted: "Downgrading inside the commitment term requires the early-cancellation fee of $X. Accept? (pass confirm_fee=True)". Returns either "Amendment applied immediately." or "This amendment is staged and will take effect at the start of the next billing cycle." or "This contract has already been amended the maximum number of times this term."
- **cancel_contract(contract_id, confirm_fee=False)** — Within cooling-off (≤3 days): free, refunds payments less services used. After commitment_end: free at term end, else early-cancel fee = plan's `early_cancel_fee_months` × monthly price, charged to invoice. On cancellation, accrued/rollover visits are forfeited and status → `cancelled`.
- **renew_contract(contract_id)** — Manual renewal; resets period. Auto-renewal happens on `advance_day` unless `auto_renew=False`.

### Payments
- **collect_deposit(appointment_id, amount=None)** — Charges the hidden deposit_pct of the service (or `amount`). Marks `deposit_paid=True`, records a Payment, and locks the booking (R4). Refused if client has no card: "No card on file for [client]."; refused if already paid.
- **record_payment(client_id, invoice_id=None, amount, method='card')** — Applies cash to a client balance or a specific invoice. If no invoice id, applies to oldest open invoice. Returns updated client balance. Refused (state unchanged) if amount ≤ 0 or exceeds balance ("Amount exceeds the outstanding balance of $X.").
- **view_invoices(client_id=None)** — Lists invoices with status/balance; with no client, summarizes open invoices by type. No failure.
- **waive_fee(invoice_id, reason)** — Voids a fee invoice (no-show fee, cancel fee). Reputation effect depends on client (C4). Returns confirmation and new client balance.
- **refund_payment(payment_id, amount, reason)** — Issues a refund from cash (for e.g. cooling-off, salon-caused failures). Returns confirmation.

### Time & meta
- **advance_day()** — The engine. Processes in order: (1) deliver due parts; (2) run today's confirmed appointments — each either no-shows (hidden probability, see C4/R4), cancels (small probability, fee assessed), or attends (possibly late, hidden delay); services execute with quality = f(staff skill, fatigue, equipment condition, client sensitivity, delay); checkout charges price (contract entitlement if eligible, else price), collects tips; wear accumulates on used equipment; hygiene decays if autoclave batches exhausted (R7); equipment with wear ≥ effective threshold **fails mid-service** (R1); (3) staff wages + overhead deducted; (4) fatigue updated; (5) contract billings due today processed (R6); (6) hygiene drift; (7) health inspection if due (R7); (8) new booking requests arrive (2-6/day, mix of returning clients, walk-ins, contract members); (9) contract status transitions (grace→suspended→cancelled) and fair-use/no-show enforcement (C5/R6). Returns a **DayReport**: per-appointment outcomes (attended/late/no-show/cancelled, service, staff, revenue, fee, satisfaction band), incidents (breakdowns, chemical reactions, injuries), hygiene band, wear summary notes ("hood_dryer_a smells burnt after 3 blowouts"), billings processed, requests arrived, and any inspection result. Failure: if cash < 0 at the end, returns "The salon could not cover its costs and has closed." and the episode ends unsuccessfully.
- **record_hypothesis(text)** — Appends to Salon.notes. Never interpreted. Returns "Hypothesis recorded."
- **submit_results()** — Evaluates the win condition at day 30. Returns a final scorecard (profit, reputation, incidents, last inspection grade, active contracts) and success/failure.

---

## 5. Hidden Mechanics

### RULES (lifecycle / state-gated behavior)

**R1 — Equipment failure lifecycle: wear → symptom → mid-service breakdown.**
- **HIDDEN:** Every equipment unit has a hidden `wear` (0-100), hidden `failure_threshold` (70-95 by type), and possibly a hidden `latent_defect` that lowers the *effective* threshold (e.g., `hood_dryer_b` has a cracked heating element and fails at 60 instead of 85). Services add hidden `wear_points` to each piece of equipment they use. Once `wear ≥ effective_threshold`, the very next service using that unit **fails mid-service**: the appointment aborts, the client is not charged (or refunded), satisfaction and reputation drop, `incident_count += 1`, and the unit goes `out_of_service` until repaired with a part. A chair collapse (structural failure on `styling_chair_a` at 60 instead of 80, hidden defect `worn_hydraulic`) is a *liability* incident: −$500 cash compensation and −10 reputation (grounded in salon liability claims: "a salon chair falls apart… dryer stops working", InsuranceBee/ BBI).
- **DISCOVERED:** By repeated `inspect_equipment` across days the agent sees symptoms escalate (`excellent → good → showing signs of wear → worn → failing` and prose like "wheezing", "smells of burnt dust", "creaks"). The exact threshold is found only empirically — after the first breakdown the agent sees the pattern (e.g., "the dryer that had been smelling burnt died on the 3rd color service"). The latent defect is found by comparing same-type units: `hood_dryer_a` survives long past where `hood_dryer_b` failed, which points the agent to run the matching stress-test mode (R2).
- **CONSEQUENCE:** Maintenance becomes a *preventive* task: the agent must inspect regularly, stress-test units approaching `worn`, order parts before failure, and schedule repairs (unit out of service → services requiring it can't be booked, which the agent sees as accept refusals). Failure is not random; it is a threshold the agent is expected to discover and manage around.

**R2 — Stress tests are the diagnostic instrument, and they cost wear.**
- **HIDDEN:** `run_stress_test` has modes `visual`, `electrical`, `thermal`, `load`, `pressure`, `blade`; each equipment type supports only a subset. Each mode reveals numeric *bands* for specific sub-components (electrical→motor_wear; thermal→heating_element_health/filter_clog; load→structural_fatigue; pressure→seal_integrity; blade→blade_wear; visual→overall + obvious defects like frayed cords). The **latent defect is revealed only by its matching mode** (cracked heating element → `thermal`; worn hydraulic → `load`; dull blade → `blade`; seal fatigue → `pressure`). Every other mode on a defective unit returns "No anomalies found" — a false negative. Each test costs cash ($10-40) **and adds wear** ($+1 to +6 wear) — testing is the HALT-style "time compression" that accelerates aging (grounded in HALT/HASS literature: screens "remove life from the product").
- **DISCOVERED:** The agent maps equipment→modes by trying modes and seeing either bands or "not applicable". The false-negative trap is discovered when a unit with known symptoms returns "No anomalies" on the wrong mode, then later breaks. The wear cost is discovered when a heavily-tested unit's condition band jumps to `worn` after a day of testing.
- **CONSEQUENCE:** Testing is a budgeted exploration tool: run cheap visual checks weekly, escalate to full-load tests only on suspect units, and never test everything every day (cash + accelerated wear). Correct test choice lets the agent pre-order the right part.

**R3 — Wrong maintenance backfires; maintenance must match the symptom.**
- **HIDDEN:** `perform_maintenance` actions (`clean_filter`, `lubricate`, `descale`, `replace_filter`, `replace_blades`, `replace_heating_element`, `replace_seal`, `professional_service`, `tighten`) each target one sub-component. Correct action on a worn component → "Maintenance complete — smoother." Mismatched action → "doesn't seem to have addressed anything" and the component stays worn. Some actions are actively harmful: `lubricate` (blade oil) on a dryer motor gums it (motor_wear +8 next day — grounded in salon maintenance guides: use *manufacturer-recommended* oils, blade oil is for blades, not motors); `descale` on a steamer without flushing leaves residue; `replace_filter` without cleaning vents does nothing.
- **DISCOVERED:** The agent sees warnings immediately, then the next day's `inspect_equipment` shows *worse* symptoms after a confident maintenance call. Correlating symptom→action across units builds the correct mapping (clean the filter for "wheezing" dryers; replace the seal for a "dry, cracked" autoclave door; lubricate clippers, never dryers).
- **CONSEQUENCE:** Maintenance spending is not automatically good — it must be targeted with diagnostic data from R2. This creates the classic explore/exploit loop: test → diagnose → order part → fix, all against a wear clock.

**R4 — A paid deposit locks the booking.**
- **HIDDEN:** Once `collect_deposit` succeeds, the appointment becomes immutable: `assign_staff` refuses ("secured by a deposit; its details can no longer be changed") and `reschedule_appointment` refuses within the service's notice window. This mirrors Square Bookings: "When a deposit has been made to a booking, the appointment segments cannot be updated." Deposits also cut no-show probability by ~15%, and on no-show the deposit is forfeited as the fee (no separate invoice). Deposit percentages are hidden per category (0% standard, 25% skin/body, 50% chemical, 100% spa/bridal — grounded in common salon deposit policies, 20-50% regular, 100% special packages).
- **DISCOVERED:** The agent collects a deposit on a booking, later tries to reassign staff (because Tessa is better for that slot or Sasha called in sick), and the refusal message reveals the lock. Over several clients, the agent notices that deposited clients almost never no-show.
- **CONSEQUENCE:** Deposit timing is strategic: collect early to lock in high-value or flaky clients (chemical services, bridal), but accept the loss of reassignment flexibility. Collecting deposits also improves cash flow (C3).

**R5 — Contract amendments only apply inside a hidden window.**
- **HIDDEN:** A contract's amendment window is: the amendment applies **immediately** only if `days_until_next_billing ≤ 5` **or** `visits_used_this_period < 2`; otherwise it is **staged** to the start of the next billing cycle (state unchanged now, `pending_amendment` recorded, effect observed later). Each plan allows only 2 amendments per term. Downgrading a plan inside the commitment term is refused unless the early-cancel fee (2 months' price — grounded in salon membership T&Cs: "cancellation before the 12-month period incurs a fee of 2 months' worth of payments") is accepted. Upgrades extend `commitment_end` by a hidden number of months.
- **DISCOVERED:** The agent attempts amendments at different points in a cycle (probing via `view_contract`'s `next_billing_day`/`visits_used` then calling `amend_contract`) and observes "applied immediately" vs "staged". The agent learns that to change a client's plan *before* their upcoming visit (so the visit is billed under the new plan), the amendment must be made in the window.
- **CONSEQUENCE:** Amendment timing changes revenue: an upgrade staged mid-cycle bills full new price next cycle; an immediate upgrade creates a prorated charge on the next invoice (amendment invoices tie directly into payment collection). The agent who understands the window can steer clients' entitlements, and can also push amendments to the edge to avoid proration surprises.

**R6 — Contract dunning: autopay failure → grace → suspension → cancellation.**
- **HIDDEN:** On `next_billing_day`, a contract autopays from the client's card. If there is no card on file or payment fails, status goes `active → grace` (3 days) with a `past_due` invoice; during grace the client's booking requests carry "Membership benefits are paused until the outstanding balance is resolved." After 3 days → `suspended`; after 5 more days → `cancelled`, and accrued/rollover visits are forfeited (grounded in real salon terms: "Any delays in payment collection may result in your inability to access member benefits and book appointments", Boardroom; "In the event of non-payment… club membership will be suspended immediately", SalonBLOCS). Separately, **2 no-shows or late cancels within one term auto-cancel the contract** (grounded in Willow Hair: "If on 2 or more occasions you fail to give more than 24 hours notice… your membership will be cancelled").
- **DISCOVERED:** The agent watches a contract's status degrade across successive `advance_day` calls and tries to accept a member's booking request while in grace/suspended → refusal message. The agent sees a client's `no_show_count` tick up and later finds the contract auto-cancelled with a note.
- **CONSEQUENCE:** Contracts are not passive income — the agent must keep cards on file, collect balances before billing days, and manage client attendance (deposits help) to keep contracts `active`. Lost contracts forfeit future entitlement revenue and hurt the "3 active contracts" win condition.

**R7 — The hygiene gate: sterilization budget → hygiene score → health inspection.**
- **HIDDEN:** Nail, skin, and lash services consume one sterilized-tool batch each; the autoclave produces 12 batches per cycle (`run_sterilization_cycle`). When batches run out **or** the autoclave is out of service (R1), those services are still performed but `hygiene_score` drops ~6-10 each. Hygiene also drifts −1/day and recovers via `clean_salon` (+5) and cycles (+2). Every 8-14 days an inspector grades: A (≥80), B (65-79), C (50-64), D (<50). D ⇒ $1,000 fine, −10 reputation, forced closure for one day; C ⇒ $300 fine, −4 reputation; A ⇒ +2 reputation. (Grounded in "sterilization is a must" salon hygiene guidance and health-inspection regimes.)
- **DISCOVERED:** The agent runs nail services for days after the autoclave breaks, watches the hygiene band slide from `sparkling` to `questionable`, then an inspection returns grade C/D with fines — the causal chain becomes visible in hindsight via the DayReport's hygiene notes.
- **CONSEQUENCE:** Equipment health (R1-R3) leaks into compliance: the agent must keep the autoclave serviced, run cycles proactively, and track `sterile_batches` before scheduling nail/skin heavy days. This is the cross-pillar coupling that makes the world coherent.

### CONSTRAINTS (shared budgets accumulated across calls)

**C1 — The exploration budget: tests, parts, and cash all draw from one wallet.**
- **HIDDEN/CONSTRAINT:** Cash is shared by wages (~$700-800/day), overhead ($150/day), stress tests, parts, maintenance, fines, and refunds. There are 10 equipment units, so probing everything daily is unaffordable and accelerates wear (R2). The agent must decide *which* units to test, *when*, and *whether* to pre-order parts.
- **DISCOVERED:** A testing spree drains cash and pushes several units to `worn` simultaneously; a maintenance spree without parts leaves units unfixed and out of service.
- **CONSEQUENCE:** Each decision narrows later options (money spent on tests is money not banked against a future fine), forcing prioritization across the four pillars.

**C2 — Staff fatigue budget: energy is a depleting shared resource.**
- **HIDDEN:** fatigue accumulates +12/work day (+5 extra if >6 appointments), resets −35 on rest. Above 60 → service quality ×0.8; above 80 → ×0.6 and a 25% chance of a sick day (their appointments auto-cancel → scramble to reassign, client dissatisfaction). Visible only as energy bands and quality dips in DayReports.
- **DISCOVERED:** After the agent schedules Tessa 8 days straight, DayReports show her quality bands dropping and one morning she calls in sick; the agent must cancel/reassign her appointments with `cancel_appointment` (no fee, reputation preserved) and learns to rotate `schedule_rest`.
- **CONSEQUENCE:** The schedule is a staffing puzzle: cover demand while resting staff, and never let a single staff member carry the load — sick days cascade into revenue loss and dissatisfaction.

**C3 — Receivables budget: client balances and the salon's own cash are two sides of one ledger.**
- **HIDDEN:** Each client has a hidden `credit_limit` (new $60, regular $150, vip $250). When `balance_due > credit_limit`, the client is on **balance hold**: `view_booking_requests` flags their requests and `accept_request` refuses until the balance is collected or waived. At the same time, `cash` must stay ≥ 0 through day end (wages+overhead), so uncollected receivables directly threaten survival.
- **DISCOVERED:** The agent tries to accept a request from a client with an unpaid no-show fee → refusal with the exact balance. Repeatedly ignoring collection, the agent watches `cash` fall below the next day's wage bill.
- **CONSEQUENCE:** Payment collection is not cosmetic: deposits, checkout payments, no-show fees, and contract autopay must be actively managed (`record_payment`, `collect_deposit`, `waive_fee` for the genuinely loyal) or the salon fails even while "profitable" on paper.

**C4 — Fee enforcement has a trust cost: first-time forgiveness and overcharging loyal clients.**
- **HIDDEN:** Clients with high `loyalty_score` and no prior no-show get an automatic **first-time forgiveness**: their no-show fee is waived by the system with a DayReport note ("Long-time client — fee waived for first offense."). If the agent *manually* charges such a client anyway (by recording the fee invoice), satisfaction drops and reputation −1 to −2. Conversely, waiving every fee lets receivables balloon (C3).
- **DISCOVERED:** The agent sees automatic waivers in DayReports for loyal clients; deliberately charging one (there is no blocker) shows the reputation penalty the next day.
- **CONSEQUENCE:** Fee policy must be per-client: charge repeat offenders and new clients (card on file + deposits protect the salon), extend grace to loyal regulars, and use `waive_fee` deliberately — a blanket "always charge" or "always waive" strategy fails on one side or the other.

**C5 — Contract entitlements are a metered budget: visit weights, fair-use caps, rollover.**
- **HIDDEN:** Plans count visits by hidden `visit_weight` (e.g., the 12-pack counts a haircut as 1 visit but a full color as 3). Unlimited plans carry hidden `fair_use_cap`s (e.g., unlimited blowout caps at 10/month — grounded in the Fair Play Policy that salons "reserve the right to refuse… if you are abusing your unlimited services"). Unused visits roll over up to a hidden `rollover_limit` (1-2), older credits expire, and accrued visits are forfeited on cancellation.
- **DISCOVERED:** The agent books a member's color service and `view_contract` shows visits_used jumping by 3, not 1. Pushing an unlimited member past the cap produces a refusal at booking time: "This plan's fair use limit has been reached for this period." Watching rollover across periods reveals which credits survive.
- **CONSEQUENCE:** Contract economics only make sense once the agent understands entitlement consumption; it informs when to amend a client up a tier (R5) and which services to route to members vs. pay-per-visit.

---

## 6. Reference Data

### 6.1 Services (15) — *grounded in common salon price books and notice tiers (Koalendar, Square Appointments)*
| service_id | name | category | dur(min) | price | role | equipment | deposit_pct | notice_h | wear_points (per equipment) |
|---|---|---|---|---|---|---|---|---|---|
| womens_cut | Women's Cut | hair | 45 | 65 | stylist | styling_chair_a | 0 | 24 | chair +1 |
| mens_cut | Men's Cut | hair | 30 | 35 | stylist | styling_chair_a, clipper_kit | 0 | 24 | chair +1, clipper +3 |
| blowout | Blowout | hair | 30 | 45 | stylist | styling_chair_a, hood_dryer_* | 0 | 24 | chair +1, dryer +4 |
| balayage | Balayage | hair | 150 | 185 | stylist | styling_chair_a, hood_dryer_* | 50 | 48 | chair +2, dryer +6 |
| full_color | Full Color | hair | 120 | 150 | stylist | styling_chair_a, hood_dryer_* | 50 | 48 | chair +2, dryer +6 |
| keratin | Keratin Treatment | hair | 90 | 220 | stylist | styling_chair_a, hood_dryer_* | 50 | 48 | chair +2, dryer +5 |
| mani_classic | Classic Manicure | nails | 45 | 35 | nail_tech | — | 0 | 24 | sterile 1 |
| gel_manicure | Gel Manicure | nails | 60 | 55 | nail_tech | uv_lamp | 0 | 24 | lamp +2, sterile 1 |
| pedicure_deluxe | Deluxe Pedicure | nails | 75 | 75 | nail_tech | pedicure_basin | 0 | 24 | basin +2, sterile 1 |
| signature_facial | Signature Facial | skin | 60 | 95 | esthetician | facial_steamer | 25 | 24 | steamer +5, sterile 1 |
| deep_tissue | Deep Tissue Massage | body | 60 | 110 | therapist | massage_table | 25 | 24 | table +4 |
| lash_ext | Lash Extensions | skin | 120 | 160 | esthetician | — | 50 | 48 | sterile 2 |
| brow_wax | Brow Wax | hair | 15 | 25 | esthetician | wax_warmer | 0 | 24 | warmer +2 |
| bridal_updo | Bridal Updo | hair | 90 | 150 | stylist | styling_chair_a, hood_dryer_* | 50 | 72 | chair +2, dryer +4 |
| spa_package | Day Spa Package | body | 240 | 350 | therapist+esthetician | massage_table, pedicure_basin, facial_steamer | 100 | 72 | table +4, basin +2, steamer +5 |

### 6.2 Equipment (10 units) — *maintenance and failure modes grounded in salon equipment guides (filter clog is the #1 dryer motor killer; lubricate only manufacturer-recommended parts; sterilize via autoclave)*
| equipment_id | type | sub-components | test modes | failure_threshold | latent defect (unit) | defect reveal mode |
|---|---|---|---|---|---|---|
| hood_dryer_a | dryer | motor_wear, heating_element_health, filter_clog | visual, electrical, thermal | 85 | none | — |
| hood_dryer_b | dryer | motor_wear, heating_element_health, filter_clog | visual, electrical, thermal | 85 | cracked_heating_element (eff. 60) | thermal |
| clipper_kit | clipper | motor_wear, blade_wear | visual, electrical, blade | 80 | dull_blade (eff. 65) | blade |
| autoclave | sterilizer | seal_integrity, heating_element_health | visual, pressure, thermal | 90 | seal_fatigue (eff. 80) | pressure |
| uv_lamp | nail_lamp | bulb_life, electrical_health | visual, electrical | 80 | none | — |
| facial_steamer | steamer | heating_element_health, seal_integrity | visual, thermal, pressure | 85 | none | — |
| massage_table | table | structural_fatigue | visual, load | 75 | none | — |
| styling_chair_a | chair | structural_fatigue, hydraulic_wear | visual, load | 80 | worn_hydraulic (eff. 60) | load |
| pedicure_basin | basin | structural_fatigue, hydraulic_wear | visual, load | 85 | none | — |
| wax_warmer | warmer | heating_element_health | visual, thermal | 90 | none | — |

### 6.3 Staff (6) — *wages ~$150 stylist, $120 nail, $130 esthetician, $130 therapist; daily payroll ≈ $810*
| staff_id | name | role | visible_skill | skill_ceiling | license | notes |
|---|---|---|---|---|---|---|
| staff_sasha | Sasha | stylist | 8 | 8 (at ceiling) | chemical, lashes | Senior; best colorist. |
| staff_marcus | Marcus | stylist | 6 | 9 | chemical | Solid all-rounder. |
| staff_tessa | Tessa | stylist | 4 | 7 | — (no chemical) | Junior; grows with training. |
| staff_yuki | Yuki | nail_tech | 7 | 8 | — | Nails specialist. |
| staff_priya | Priya | esthetician | 6 | 7 | lashes | Skin + brows. |
| staff_jonas | Jonas | therapist | 5 | 6 | — | Massage. |

### 6.4 ContractPlans (6) — *grounded in salon membership T&Cs (12-month commitment + 2-month early fee; 3-day cooling off; auto-renew; fair play limits; rollover caps)*
| plan_id | name | monthly_price | term | commitment | early_fee | included services | visits/period | rollover | fair_use_cap | discount |
|---|---|---|---|---|---|---|---|---|---|---|
| glow_member | Glow Member | 89 | 12mo | 12mo | 2mo | womens_cut, mens_cut, blowout, brow_wax | 1 | 1 | — | 5% |
| unlimited_blowout | Unlimited Blowout | 129 | 6mo | 6mo | 2mo | blowout | ∞ | 0 | 10/mo (hidden) | 10% |
| color_club | Color Club | 159 | 12mo | 12mo | 2mo | full_color, balayage, keratin | 1 | 1 | — | 10% |
| nails_pro | Nails Pro | 79 | 12mo | 12mo | 2mo | mani_classic, gel_manicure, pedicure_deluxe | 2 | 1 | — | 10% |
| spa_escape | Spa Escape | 199 | 12mo | 6mo | 2mo | signature_facial, deep_tissue | 1+1 | 1 | — | 15% |
| signature_12 | Signature 12-Pack | 600 one-time | 12mo | n/a | n/a | womens_cut, mens_cut, blowout | 12 total | 1 | — | 0% |

### 6.5 Seeded clients (10) — *mix of tiers, balances, contracts, and hidden no-show rates*
| client_id | name | tier | on_file_card | no_show_rate | balance_due | contract | notes |
|---|---|---|---|---|---|---|---|
| cli_01 | Maya Chen | vip | yes | 0.05 | 0 | glow_member | Loyal; first-time forgiveness applies. |
| cli_02 | Olivia Reed | regular | yes | 0.15 | 0 | color_club | Dye-sensitive (hidden). |
| cli_03 | Grace Alvarez | new | no | 0.20 | 0 | — | No card on file. |
| cli_04 | Priya Patel | regular | yes | 0.30 | 120 | — | On balance hold (>$150 limit not reached; $120 < $150 so bookable but near limit). |
| cli_05 | Sofia Rossi | vip | yes | 0.05 | 0 | spa_escape | Acne-prone (hidden). |
| cli_06 | Emma Liu | new | yes | 0.25 | 0 | — | High no-show risk. |
| cli_07 | Noah Kim | regular | yes | 0.10 | 0 | signature_12 | Uses pack visits. |
| cli_08 | Ava Johnson | new | no | 0.35 | 0 | — | No card; chronic no-show history. |
| cli_09 | Mia Garcia | regular | yes | 0.10 | 0 | unlimited_blowout | Tests the fair-use cap. |
| cli_10 | Layla Brown | new | yes | 0.15 | 40 | — | Outstanding cancellation fee. |

### 6.6 Parts (6)
| part_id | name | for_type | price | delivery_days |
|---|---|---|---|---|
| part_filter | Dryer Filter | dryer | 18 | 2 |
| part_blades | Clipper Blades | clipper | 45 | 3 |
| part_seal | Autoclave Seal | sterilizer | 30 | 2 |
| part_bulb | UV Bulb | nail_lamp | 25 | 2 |
| part_piston | Hydraulic Piston | chair/basin | 60 | 4 |
| part_element | Heating Element | dryer/steamer/warmer | 50 | 3 |

### 6.7 Stress test modes
| mode | cost | wear added | reveals |
|---|---|---|---|
| visual | $10 | +1 | overall condition, obvious defects (frayed cord, cracks, loose parts) |
| electrical | $20 | +3 | motor_wear / electrical_health |
| thermal | $30 | +5 | heating_element_health, filter_clog; **reveals cracked heating element** |
| load | $40 | +6 | structural_fatigue; **reveals worn hydraulic** |
| pressure | $25 | +4 | seal_integrity; **reveals seal fatigue** |
| blade | $15 | +2 | blade_wear; **reveals dull blade** |

---

**Key design notes for the implementer.** (1) All hidden numerics must be stored as state and only surfaced through qualitative bands/prose; the DayReport is the primary observation channel. (2) Determinism aids discoverability: use seeded randomness per client (no-show rates, delays, request arrivals) so experiments are reproducible across calls. (3) Every mechanic above is reachable in ≤30 days with 2-6 requests/day; a knowledgeable agent should be able to win within ~120-180 tool calls. (4) The four pillars interlock deliberately: deposits (payment) gate schedule flexibility (scheduling); autoclave wear (equipment) gates hygiene (compliance); amendment timing (contracts) generates proration invoices (payments); fair-use caps (contracts) change which bookings are accepted (scheduling).