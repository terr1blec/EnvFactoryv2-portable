# 1. Direction

**Household Budget & Low-Risk Savings Planner** — a spreadsheet environment for reviewing a household budget, sizing an emergency fund, and modeling a small low-risk savings ladder (CDs + I Bonds) using *current* published rates, with an enforced rule that certificate/I-Bond funding never draws from the emergency fund.

It fills the gap of a personal-finance planning environment grounded in the **real rate sources** a household would actually check: TreasuryDirect's I Bond rates, the FDIC National Rates & Rate Caps table, bank CD rate disclosures, and the U.S. Treasury daily yield curve.

# 2. Overview

The environment is a multi-sheet workbook (`Budget`, `EmergencyFund`, `Rates`, `CDLadder`, `IBonds`, `Summary`). The agent (1) maintains monthly income/expense lines categorized into the 50/30/20 buckets (needs/wants/savings) and computes surplus; (2) sizes an emergency fund as 3–6 months of essential (needs) expenses held in a liquid FDIC-insured high-yield savings account; (3) checks **current rates** from a frozen as-of snapshot (2026-08-24) of four authentic sources — the CD rate card (real bank disclosures: Capital One 360, Marcus, Synchrony, Ally, EverBank), the FDIC National Rates & Rate Caps table (as of 2026-08-17), the Series I Savings Bond fixed/inflation/composite rates (May 1, 2026 announcement, composite 4.26%), and the Treasury Constant Maturity yield curve (2026-08-24); (4) models a **CD ladder** (rungs with term, APY, maturity, monthly compounding, early-withdrawal penalty tiers, 10-day maturity grace period, auto-renewal); and (5) models **I Bond purchases** (min $25, $10,000/yr/SSN limit, 12-month lockup, 3-month interest penalty under 5 years, semiannual compounding and 6-month rate resets, 30-year maturity). Core cross-entity rule: **CD and I Bond funding is limited to surplus above the emergency-fund target** (`available_surplus`); any rung/bond that would drop the emergency fund below target is rejected.

# 3. Entities

## 3.1 `BudgetLine` — sheet `Budget`
One row per monthly income or expense line.
| field | type | constraints | default | description |
|---|---|---|---|---|
| `id` | string | auto (`B-001`…) | — | row identifier |
| `line_type` | enum | `income` \| `expense` | — | direction of the line |
| `bucket` | enum | `needs` \| `wants` \| `savings`; `income` for income lines | `needs` | 50/30/20 bucket (categories per §6.1) |
| `category` | string | from §6.1 category list | — | budget category |
| `description` | string | free text | — | line item label |
| `monthly_amount` | number | ≥ 0, dollars, 2 dp | — | recurring monthly amount |
| `notes` | string | optional | `""` | free text |

Grounded in the 50/30/20 framework (50% needs, 30% wants, 20% savings) as published by NerdWallet ("The 50/30/20 rule suggests using 50% of your take-home pay for needs, 30% for wants, and 20% for savings") and Citizens Bank.

## 3.2 `EmergencyFund` — sheet `EmergencyFund` (single row)
| field | type | constraints | default | description |
|---|---|---|---|---|
| `goal_months` | int | 3–6 | `6` | months of essential expenses to hold; "financial experts generally recommend… at least six months of living expenses in a federally insured product" (FDIC, *Saving for the Unexpected and Your Future*, Jan 2025); "aim to build three to six months' worth of living expenses" (Vanguard, *Emergency fund*) |
| `target_amount` | number | computed | — | `monthly_needs_expenses × goal_months` |
| `hy_account_balance` | number | ≥ 0 | 0 | current balance in the high-yield savings account (FDIC-insured, liquid) |
| `hy_apy` | number | from rate card | 3.40% | HYSA APY, e.g., Marcus "High-Yield Savings · 3.40% APY Online" (marcus.com, as of Aug 2026) |
| `months_covered` | number | computed | — | `hy_account_balance / monthly_needs_expenses` |
| `available_surplus` | number | computed | — | `hy_account_balance − target_amount`; the only pool that may fund CDs/I Bonds (rule §5.3) |

## 3.3 `CdAccount` (a ladder rung) — sheet `CDLadder`
| field | type | constraints | default | description |
|---|---|---|---|---|
| `rung_id` | string | auto (`C-001`…) | — | rung identifier |
| `institution` | enum | from §6.2 rate card | — | bank/credit union offering the CD |
| `term_months` | int | a term present in §6.2 for that institution | — | CD term in months |
| `principal` | number | > 0, ≤ `available_surplus` (§5.3) | — | amount deposited at opening |
| `apy` | number | from §6.2 (locked at opening) | — | fixed Annual Percentage Yield for the term |
| `issue_date` | date | = environment clock | — | account opening date |
| `maturity_date` | date | computed | — | `issue_date + term_months` |
| `status` | enum | `planned` \| `open` \| `matured` \| `closed_early` | `planned` | lifecycle (§5.2) |
| `projected_interest` | number | computed | — | interest at maturity under monthly compounding (§5.4) |
| `penalty_months` | int | from §6.4 penalty schedule | — | months of interest forfeited on early withdrawal |
| `funding_source` | enum | `surplus` | `surplus` | enforced; emergency fund is never a source |

CD mechanics grounded in Capital One 360 CD disclosure ("There is no minimum deposit… account may not exceed $1,000,000… interest… compounded and credited on a monthly basis… daily balance method… We will not permit partial withdrawals of principal during the term… the account will automatically renew to another CD of the same term length… Grace period: You may redeem… within ten (10) calendar days after the maturity date without penalty") and FDIC coverage ("$250,000 per depositor, per insured bank, for each account ownership category").

## 3.4 `IBondHolding` — sheet `IBonds`
| field | type | constraints | default | description |
|---|---|---|---|---|
| `bond_id` | string | auto (`I-001`…) | — | bond identifier |
| `issue_month` | date | 1st of month ≥ env clock month | — | "I bonds earn interest from the first day of the month you buy them" (TreasuryDirect) |
| `purchase_amount` | number | ≥ $25, any amount to the penny; annual per-SSN total ≤ $10,000 (electronic; paper discontinued Jan 1, 2025) | — | TreasuryDirect: "$25 minimum or any amount above that to the penny"; "up to $10,000 in electronic I bonds" per SSN/EIN per calendar year |
| `fixed_rate` | number | from §6.5 announcement window | 0.90% | "The fixed rate never changes… announced every May 1 and November 1" (TreasuryDirect) |
| `semi_annual_inflation_rate` | number | from §6.5 | 1.67% | semiannual inflation rate at issue; reset for all bonds every May 1/Nov 1 |
| `composite_rate` | number | computed | 4.26% | formula §5.5 |
| `current_value` | number | computed | — | penalty-adjusted value (excludes last 3 months' interest if < 5 yr) |
| `status` | enum | `held` \| `redeemed` \| `matured` | `held` | lifecycle (§5.2) |
| `held_months` | int | computed | — | months since issue month |
| `annual_limit_used` | number | computed | — | sum of `purchase_amount` per calendar year per SSN |

## 3.5 `RateSnapshot` — sheet `Rates` (read-only reference)
| field | type | constraints | default | description |
|---|---|---|---|---|
| `as_of_date` | date | frozen | 2026-08-24 | all shipped rates are as of this date |
| `cd_rates` | table | §6.2 | — | institution × term × APY × min deposit |
| `fdic_national_rates` | table | §6.3 | — | product × national rate × rate cap (FDIC, as of 2026-08-17) |
| `treasury_yields` | table | §6.6 | — | CMT by tenor (home.treasury.gov, 2026-08-24) |
| `ibond_rates` | table | §6.5 | — | announcement date × fixed × inflation × composite (TreasuryDirect) |
| `hy_rates` | table | §6.7 | — | HYSA APY by institution |

## 3.6 `PlanSummary` — sheet `Summary` (computed)
Monthly income, monthly expenses, surplus, needs/wants/savings percentages, EF target/balance/months-covered, `available_surplus`, ladder principal + projected interest + maturity schedule, I Bond principal + current value + redemption value, total low-risk assets. No user-editable fields.

# 4. Tools

All money is dollars with 2 dp; all percentages are decimal (0.041 = 4.1%). Tools 1–22 (22 tools, under the 30 cap).

### Budget review
1. **`add_budget_line`** — *advance core state*. Params: `line_type`, `bucket`, `category`, `description`, `monthly_amount`, `notes=""`. Inserts a row into `Budget`, validates category vs §6.1 and amount ≥ 0; returns the created row and new monthly totals. Errors: `INVALID_CATEGORY`, `INVALID_AMOUNT`.
2. **`update_budget_line`** — *recovery path*. Params: `line_id`, optional fields to change. Recomputes totals. Errors: `NOT_FOUND`.
3. **`delete_budget_line`** — *recovery path*. Params: `line_id`. Removes row. Errors: `NOT_FOUND`.
4. **`get_budget`** — *discover identifiers*. Params: `bucket=None` (filter). Returns all `Budget` rows (ids, types, categories, amounts).
5. **`summarize_budget`** — *verify effect*. Params: none. Returns income, total expenses, surplus, needs/wants/savings totals and percentages vs income, monthly essential (needs) expenses, and 50/30/20 variance flags (e.g., `needs_pct > 50%`). 50/30/20 grounding: NerdWallet/Citizens Bank.

### Emergency fund
6. **`set_emergency_fund_goal`** — *advance core state*. Params: `goal_months` (3–6), `hy_account_balance=None` (set balance), `hy_apy=None` (from §6.7). Recomputes `target_amount`, `months_covered`, `available_surplus`. Errors: `GOAL_OUT_OF_RANGE` (3–6 per FDIC/Vanguard guidance).
7. **`get_emergency_fund_status`** — *verify effect*. Params: none. Returns `goal_months`, `target_amount`, `hy_account_balance`, `months_covered`, `available_surplus`, and a readiness flag (`months_covered ≥ goal_months`).

### Rate checking (the "check current CD and I-bond rates" core use case)
8. **`get_cd_rates`** — *discover inputs*. Params: `term_months=None`, `institution=None`. Returns matching rows from §6.2 (institution, term, APY, min deposit) plus, for the requested/any term, the FDIC national rate and rate cap from §6.3. Grounded in FDIC National Rates & Rate Caps (2026-08-17).
9. **`get_fdic_national_rates`** — *discover inputs*. Params: `product=None`. Returns the §6.3 table (savings, interest checking, money market, 1/3/6/12/24/36/48/60-month CDs), national rate and rate cap.
10. **`get_ibond_rates`** — *discover inputs*. Params: `announcement_date=None` (default: latest). Returns fixed rate, semiannual inflation rate, composite rate, and the composite-rate formula, per TreasuryDirect *I bonds interest rates*. History from §6.5.
11. **`get_treasury_yields`** — *discover inputs*. Params: `tenor=None`. Returns CMT yields from §6.6 with `as_of_date` (home.treasury.gov, 2026-08-24). Used as the tax-advantaged/risk-free benchmark for ladder decisions.

### CD ladder
12. **`plan_cd_rung`** — *advance core state*. Params: `institution`, `term_months`, `principal`. Validates: institution/term pair exists in §6.2; `principal ≤ available_surplus` (§5.3 — emergency fund untouched); term in §6.4 penalty schedule. Creates rung (`status=planned`), computes `apy`, `maturity_date`, `projected_interest`, `penalty_months`. Errors: `RATE_NOT_AVAILABLE`, `EXCEEDS_SURPLUS` (message includes `available_surplus`), `TERM_NOT_AVAILABLE`.
13. **`update_cd_rung`** — *recovery path*. Params: `rung_id`, optional `institution`, `term_months`, `principal`. Re-validates rate card and surplus constraint; recomputes schedule. Errors: `NOT_FOUND`, `EXCEEDS_SURPLUS`.
14. **`get_cd_ladder`** — *verify effect*. Params: `status=None`. Returns rungs with issue/maturity dates, APY, principal, projected interest, penalty months, months-to-maturity, and ladder totals.
15. **`simulate_cd_early_withdrawal`** — *verify effect*. Params: `rung_id`, `withdraw_at_month` (int, 1..term). Computes accrued interest to date (monthly compounding, §5.4), penalty from §6.4 tier, net proceeds = principal + accrued − penalty, and a flag if penalty > accrued ("the penalty for early redemption may be greater than the interest you have earned" — Capital One disclosure). Does not change state. Errors: `NOT_FOUND`, `MONTH_OUT_OF_RANGE`.
16. **`mature_cd`** — *advance core state*. Params: `rung_id`, `renewal="renew"|"transfer_to_hysa"`. Applies maturity rules: within 10-calendar-day grace period redemption is penalty-free (Capital One); default `renew` reopens a new rung of the same term at the then-current §6.2 rate ("The interest rate for each renewal term will be the rate currently offered on the maturity date"); `transfer_to_hysa` credits principal + interest to `hy_account_balance`. Errors: `NOT_MATURED`.

### I Bonds
17. **`purchase_ibond`** — *advance core state*. Params: `purchase_amount`, `issue_month=None` (default env clock month, floored to the 1st). Validates: ≥ $25; `annual_limit_used + purchase_amount ≤ 10,000`; `purchase_amount ≤ available_surplus` (§5.3). Locks the fixed/semi-annual/composite rates from the §6.5 announcement window covering `issue_month`. Errors: `BELOW_MINIMUM`, `EXCEEDS_ANNUAL_LIMIT`, `EXCEEDS_SURPLUS`.
18. **`get_ibond_holdings`** — *verify effect*. Params: none. Returns each bond: issue month, amount, fixed rate, current composite, `held_months`, penalty-adjusted `current_value`, redeemable flag (≥ 12 months), annual limit usage.
19. **`project_ibond_value`** — *verify effect*. Params: `bond_id`, `months_out` (1..360−held), `assumed_future_inflation_rate=None` (default = current 1.67%). Returns month-by-month value schedule applying §5.5 (semiannual compounding on the 1st of month 6 months after issue; rate resets; 3-month penalty until year 5; 30-year terminal maturity). The assumption parameter is labeled in output ("future semiannual inflation assumed constant at X%") because future inflation is not known (Treasury sets it May 1/Nov 1). Errors: `NOT_FOUND`, `MONTH_OUT_OF_RANGE`.
20. **`redeem_ibond`** — *advance core state*. Params: `bond_id`. Enforces: `held_months ≥ 12` ("You can cash in… after 12 months"); if `held_months < 60`, forfeits last 3 months' interest ("you lose the last 3 months of interest… if you cash in the bond in less than 5 years"). Credits net proceeds to `hy_account_balance`, sets `status=redeemed`. Errors: `LOCKUP_NOT_EXPIRED`.

### Time & summary
21. **`simulate_month`** — *advance core state* (environment clock). Params: `months=1`. Advances the clock; accrues CD interest monthly (§5.4); auto-renews or matures rungs per §5.2; advances I Bond held_months, applies 6-month rate resets (fixed stays, inflation component moves to the next announced rate in §6.5; after the last announced rate, future periods use the current inflation rate with an explicit label); flags rungs/bonds that cross the 12-month redeemability or 5-year penalty thresholds.
22. **`get_plan_summary`** — *verify effect*. Params: none. Returns §3.6 consolidated summary used as the final plan deliverable.

**Excluded as redundant or peripheral** (from the same real sources): EE Bond modeling and paper savings bonds (paper discontinued Jan 1, 2025); I Bond gifting, reissue, and deceased-owner workflows; Savings Bond Calculator web app (covered by `project_ibond_value`); Treasury bill/note auction bidding (CMT is used only as the benchmark curve); CD interest-disbursement choices (interest credited to account — Capital One default); FDIC's EDIE insurance calculator; tax-form preparation and the higher-education interest exclusion (rules noted only in §5.6); bank CD "special"/limited-time promotional terms and rate-lock guarantees.

# 5. State & Rules

## 5.1 Environment clock & rate snapshot
- Clock starts **2026-08-24** (matches the shipped rate snapshot; "Monday Aug 24, 2026" — home.treasury.gov daily rates).
- All rate data is a **frozen as-of snapshot**: CD card (compiled from bank pages dated ~Aug 2026), FDIC table as of 2026-08-17, I Bond announcement for issues May 1, 2026–Oct 31, 2026, Treasury CMT as of 2026-08-24. Real-world cadence for future extension: I Bond rates announced May 1/Nov 1; FDIC national rates published the 3rd Monday monthly; Treasury yields daily; bank APYs change at any time.

## 5.2 Lifecycles
- **CdAccount**: `planned` (created by `plan_cd_rung`) → `open` (funded on `issue_date`) → `matured` (on `maturity_date`; grace period 10 calendar days to redeem penalty-free; auto-renews to same term at current rate if no action — Capital One disclosure) or `closed_early` (via `simulate_cd_early_withdrawal` at execution).
- **IBondHolding**: `held` → `redeemed` (≥12 months) or `matured` (30 years from issue; "I bonds earn interest until… the bond reaches 30 years old" — TreasuryDirect).

## 5.3 Emergency-fund protection (cross-entity, enforced)
- `available_surplus = hy_account_balance − target_amount`.
- `plan_cd_rung` and `purchase_ibond` reject any transaction where the resulting `hy_account_balance` would fall below `target_amount` (error `EXCEEDS_SURPLUS`).
- Rationale grounded in sources: the EF must stay liquid in an FDIC-insured account (FDIC: hold "living expenses in a federally insured product, such as a savings account"); CDs and I Bonds are illiquid (CD penalties; I Bond 12-month lockup and 3-month penalty under 5 years).

## 5.4 CD interest & penalties
- APY fixed at opening, monthly compounding: `monthly_rate = (1 + apy)^(1/12) − 1`; balance accrues monthly (Capital One: "compounded and credited on a monthly basis… daily balance method"). At 12 months the balance equals `principal × (1 + apy)`.
- `projected_interest = principal × ((1 + monthly_rate)^term_months − 1)`.
- Early withdrawal: no partial principal withdrawals (Capital One); penalty = `penalty_months × principal × (apy/12)` (simple "N months' interest" per disclosure), capped at total accrued interest. Penalty tiers in §6.4.
- FDIC coverage cap: $250,000 per depositor, per insured bank, per ownership category (FDIC.gov); the model flags any single-institution rung total above $250,000.

## 5.5 I Bond value rules (TreasuryDirect *I bonds* and *I bonds interest rates*)
- Earns from the 1st of the issue month; interest accrues monthly and compounds semiannually ("interest… added… twice a year… on a new principal value").
- Composite rate for the current 6-month window: `fixed_rate + (2 × semiannual_inflation_rate) + (fixed_rate × semiannual_inflation_rate)`, floored at 0. Example (TreasuryDirect): `[0.0090 + (2 × 0.0167) + (0.0090 × 0.0167)] = 0.0425503 → 4.26%`.
- Rate resets every 6 months from the issue date (issue in month M → resets on the 1st of M+6 and M+12…; fixed rate never changes; inflation component = latest May/Nov announcement).
- Redemption: min hold 12 months; < 5 years forfeits last 3 months' interest (values shown exclude those 3 months); ≥ 5 years no penalty; 30-year final maturity.
- Limits: min $25; max $10,000/calendar year/SSN electronic (paper discontinued Jan 1, 2025).

## 5.6 Tax treatment (recorded, not computed)
- I Bonds and CD interest: federal income taxable (I Bond earnings may be deferred until redemption); I Bond interest exempt from state and local income tax (TreasuryDirect). A note field carries this into plan output.

## 5.7 50/30/20 budget rule
- Budgets are checked against: needs ≤ 50%, wants ≤ 30%, savings ≥ 20% of monthly income; `summarize_budget` flags deviations (NerdWallet/Citizens Bank).

# 6. Reference Data

## 6.1 Budget categories (50/30/20)
**Needs**: Housing (rent/mortgage), Utilities, Groceries, Transportation, Health insurance & medical, Minimum debt payments, Car insurance, Home/renters insurance, Childcare, Phone, Internet, Personal care essentials.
**Wants**: Dining out, Entertainment, Subscriptions/streaming, Travel/vacation, Hobbies, Clothing/shopping, Gifts, Gym/fitness.
**Savings**: Emergency fund, Retirement (401(k)/IRA), CD ladder, I Bonds, Other investments, Sinking funds (car repair, home maintenance).
(Sources: NerdWallet 50/30/20 calculator; Citizens Bank 50/30/20 explainer; UNFCU budgeting basics.)

## 6.2 CD rate card (APY, as of ~Aug 24, 2026; compiled from the cited bank pages)
| institution | 3M | 6M | 9M | 12M | 18M | 24M | 36M | 60M |
|---|---|---|---|---|---|---|---|---|
| Capital One 360 | — | 3.30% | 3.75% | 4.00% | 3.60% | 3.50% | — | — |
| Marcus (Goldman Sachs) | — | 4.05% | 4.10% | 4.00% | 4.30% | 4.00% | — | — |
| Synchrony | — | 4.10% | 3.90% | 4.10% | 4.00% (15M) | — | — | 4.35% |
| Ally (High Yield CD) | 2.70% | 3.50% | 3.75% | 3.85% | — | — | 3.50% | — |
| EverBank | 3.60% | 3.60% | 3.40% | 3.40% | — | — | — | — |

Sources: Capital One 360 CD rates (nerdwallet.com/learn/capital-one-cd-rates, Jul 2026; capitalone.com/bank/disclosures/cds/online-cds/ "Up to 4.00% APY effective 8/24/2026"); Marcus CD rates (marcus.com 18-month 4.30% APY as of 8/25/2026; bankrate.com/banking/cds/marcus-cd-rates/ 9M 4.10%, 11M 4.00%); Synchrony (depositaccounts.com 6M 4.10%, 9M 3.90%, 12M 4.10%, 13M 4.10%, 15M 4.00%, 48M 3.90%; investopedia best-CD list 60M 4.35%); Ally (fortune.com/article/ally-bank-cd-rates 3M 2.70%, 6M 3.50%, 9M 3.75%; bankrate 12M 3.85%; ally.com 36M 3.50%); EverBank (everbank.com 3M/6M 3.60%, 9M/12M 3.40%). Missing term cells are intentionally empty (the planner errors `RATE_NOT_AVAILABLE` for pairs with no row).

## 6.3 FDIC National Rates & Rate Caps (as of August 17, 2026; fdic.gov/national-rates-and-rate-caps)
| deposit product | national rate | rate cap |
|---|---|---|
| Savings | 0.38% | 4.38% |
| Interest Checking | 0.07% | 4.38% |
| Money Market | 0.63% | 4.38% |
| 1 month CD | 0.22% | 5.29% |
| 3 month CD | 1.14% | 5.35% |
| 6 month CD | 1.41% | 5.53% |
| 12 month CD | 1.71% | 5.65% |
| 24 month CD | 1.57% | 5.89% |
| 36 month CD | 1.34% | 5.96% |
| 48 month CD | 1.27% | 5.96% |
| 60 month CD | 1.36% | 6.09% |

## 6.4 CD early-withdrawal penalty tiers (months of interest)
| term | Capital One | Ally | Chase |
|---|---|---|---|
| ≤ 12 months | 3 | 90 days | 3 |
| 13–24 months | 6 | 6 | 6 |
| 25–36 months | 6 | 180 days | — |
| 37–60 months | 6 | 365 days | 12 (5-yr CD) |
(Sources: Capital One 360 CD disclosure "twelve (12) month or shorter term… three (3) months interest… greater than twelve (12) months… six (6) months"; Ally "12 months: 90 days… 36 months: 180 days… 60 months: 365 days of interest"; Chase "five-year CD… 12 months' interest".)

## 6.5 I Bond rate history (TreasuryDirect, *I bonds interest rates*)
| announcement | fixed | semiannual inflation | composite for that issue window |
|---|---|---|---|
| May 1, 2026 | 0.90% | 1.67% | 4.26% |
| Nov 1, 2025 | 0.90% | 1.56% | 4.03% |
| May 1, 2025 | 1.10% | 1.43% | 3.98% |
| Nov 1, 2024 | 1.20% | 0.95% | 3.11% |
| May 1, 2024 | 1.30% | 1.48% | 4.28% |
| Nov 1, 2023 | 1.30% | 1.97% | 5.27% |
| May 1, 2023 | 0.90% | 1.69% | 4.30% |
| Nov 1, 2022 | 0.40% | 3.24% | 6.89% |
| May 1, 2022 | 0.00% | 4.81% | 9.62% |
| Nov 1, 2021 | 0.00% | 3.56% | 7.12% |
| May 1, 2021 | 0.00% | 1.77% | 3.54% |
| Nov 1, 2020 | 0.00% | 0.84% | 1.68% |

## 6.6 Treasury Constant Maturity yields (as of 2026-08-24; home.treasury.gov daily yield curve)
1M 3.79 | 2M 3.80 | 3M 3.87 | 6M 3.96 | 1Y 4.04 | 2Y 4.24 | 3Y 4.31 | 5Y 4.41 | 7Y 4.55 | 10Y 4.70 | 20Y 5.21 | 30Y 5.23 (all %; 1.5M 3.78, 4M 3.90 also published).

## 6.7 HYSA APY (as of ~Aug 2026)
Marcus 3.40% (marcus.com), Ally ~3.50% (ally.com view-rates), Capital One 360 Performance Savings 3.80% (nerdwallet/CNBC roundups).

# 7. Response Examples

### 7.1 `get_ibond_rates` (environment output contract; values verbatim from TreasuryDirect *I bonds interest rates*, May 1, 2026 announcement)
```json
{
  "as_of": "2026-08-24",
  "issue_window": {"from": "2026-05-01", "to": "2026-10-31"},
  "fixed_rate": 0.0090,
  "semiannual_inflation_rate": 0.0167,
  "composite_rate": 0.0426,
  "composite_formula": "fixed_rate + (2 * semiannual_inflation_rate) + (fixed_rate * semiannual_inflation_rate)",
  "example": "0.0090 + 0.0334 + 0.0001503 = 0.0425503 -> 4.26%",
  "rules": {
    "minimum_purchase": 25.00,
    "annual_limit_per_ssn_electronic": 10000.00,
    "min_hold_months": 12,
    "penalty_months_under_5_years": 3,
    "maturity_years": 30,
    "earns_interest_from": "first day of issue month",
    "compounding": "semiannual",
    "rate_reset": "every 6 months from issue date",
    "state_tax": "exempt",
    "federal_tax": "taxable (may defer until redemption)"
  }
}
```
Authoritative backing: TreasuryDirect *I bonds* ("$25 minimum… up to $10,000 in electronic I bonds… You can cash in… after 12 months… if you cash in the bond in less than 5 years, you lose the last 3 months of interest… 30 years"; "I savings bonds earn interest monthly. Interest is compounded semiannually").

### 7.2 Verbatim shape of the real Fiscal Data API (the pattern the rate tables follow; from fiscaldata.treasury.gov/api-documentation/)
```json
{"data":[{"country_currency_desc":"Canada-Dollar","exchange_rate":"1.426","record_date":"2020-03-31"},
  {"country_currency_desc":"Canada-Dollar","exchange_rate":"1.26","record_date":"2021-03-31"}],
 "meta":{"count":12,"labels":{"country_currency_desc":"Country-CurrencyDescription","exchange_rate":"ExchangeRate","record_date":"RecordDate"},
   "dataTypes":{"country_currency_desc":"STRING","exchange_rate":"NUMBER","record_date":"DATE"},
   "dataFormats":{"country_currency_desc":"String","exchange_rate":"10.2","record_date":"YYYY-MM-DD"},
   "total-count":12,"total-pages":1},
 "links":{"self":"&page%5Bnumber%5D=1&page%5Bsize%5D=100","first":"&page%5Bnumber%5D=1&page%5Bsize%5D=100","prev":null,"next":null,"last":"&page%5Bnumber%5D=1&page%5Bsize%5D=100"}}
```
The I Bonds Rates dataset table fields (fiscaldata.treasury.gov/datasets/i-bonds-interest-rates/): `earning_period`, `earning_period_start`, `earning_period_end`, `issue_year_month`, `fixed_rate`, `inflation_rate`, `composite_rate` (all returned as strings).

### 7.3 `get_cd_rates` (environment output; APY values from §6.2, FDIC row verbatim from §6.3)
```json
{
  "as_of": "2026-08-24",
  "query": {"term_months": 12},
  "rates": [
    {"institution": "Capital One 360", "term_months": 12, "apy": 0.0400, "min_deposit": 0, "source": "capitalone.com 360 CD disclosures (8/24/2026)"},
    {"institution": "Marcus", "term_months": 12, "apy": 0.0400, "min_deposit": 500, "source": "marcus.com / bankrate.com"},
    {"institution": "Synchrony", "term_months": 12, "apy": 0.0410, "min_deposit": 0, "source": "depositaccounts.com"},
    {"institution": "Ally", "term_months": 12, "apy": 0.0385, "min_deposit": 0, "source": "bankrate.com"}
  ],
  "fdic": {"product": "12 month CD", "national_rate": 0.0171, "rate_cap": 0.0565, "as_of": "2026-08-17"}
}
```

### 7.4 `summarize_budget` (environment output; 50/30/20 per NerdWallet/Citizens)
```json
{
  "monthly_income": 7500.00,
  "monthly_expenses": 6000.00,
  "monthly_savings": 1500.00,
  "surplus": 0.00,
  "buckets": {"needs": {"total": 3600.00, "pct": 0.48, "flag": "ok"}, "wants": {"total": 2400.00, "pct": 0.32, "flag": "over_30%"}, "savings": {"total": 1500.00, "pct": 0.20, "flag": "ok"}},
  "monthly_essential_expenses": 3600.00,
  "notes": ["wants_pct 32% exceeds 30% guideline"]
}
```

### 7.5 `plan_cd_rung` (environment output; enforces the emergency-fund rule)
```json
{
  "status": "ok",
  "rung": {"rung_id": "C-001", "institution": "Synchrony", "term_months": 12, "principal": 5000.00,
    "apy": 0.0410, "issue_date": "2026-08-24", "maturity_date": "2027-08-24",
    "projected_interest": 205.00, "penalty_months": 3, "status": "planned"},
  "emergency_fund_check": {"target_amount": 21600.00, "hy_account_balance_after": 26000.00, "available_surplus_after": 4400.00, "emergency_fund_untouched": true}
}
```
Rejected case: `{"error": "EXCEEDS_SURPLUS", "message": "principal 30000.00 exceeds available_surplus 2000.00; emergency fund target 21600.00 must remain untouched"}`.

### 7.6 `project_ibond_value` (environment output; uses TreasuryDirect rules and the 4.26% composite; assumption labeled)
```json
{
  "bond_id": "I-001", "issue_month": "2026-08-01", "purchase_amount": 5000.00,
  "fixed_rate": 0.0090, "composite_rate_at_issue": 0.0426,
  "assumption": "future semiannual inflation held at 0.0167 (latest announced)",
  "projection_months": [{"month": 6, "date": "2027-02-01", "value": 5106.50, "redemption_value": 5067.26, "penalty_months": 3},
    {"month": 12, "date": "2027-08-01", "value": 5215.02, "redemption_value": 5176.22, "penalty_months": 3},
    {"month": 60, "date": "2031-08-01", "value": 6169.08, "redemption_value": 6169.08, "penalty_months": 0},
    {"month": 360, "date": "2056-08-01", "value": 23682.44, "redemption_value": 23682.44, "penalty_months": 0}]
}
```
(Values computed with the §5.5 formula: 6-month value = 5000 × (1 + 0.0426/2) = 5106.50; redemption before 60 months excludes the last 3 months' interest; maturity at 30 years from issue.)

### 7.7 Verbatim excerpts carried into the tool catalog (Capital One 360 CD disclosure)
> "For a CD with a twelve (12) month or shorter term, the penalty is three (3) months interest… For a CD with a term greater than twelve (12) months, the penalty is six (6) months of interest… Depending on how early you redeem your CD, the penalty for early redemption may be greater than the interest you have earned on your account." — "You may redeem or make changes to your Certificate of Deposit within ten (10) calendar days after the maturity date without penalty." — "The account will automatically renew to another CD of the same term length… The interest rate for each renewal term will be the rate currently offered on the maturity date."

### 7.8 Verbatim excerpt for the I Bond composite-rate example (TreasuryDirect)
> "Composite rate formula: [Fixed rate + (2 x semiannual inflation rate) + (fixed rate x semiannual inflation rate)] [0.0090 + (2 x 0.0167) + (0.0090 x 0.0167)] … 0.0425503 … 4.26%"