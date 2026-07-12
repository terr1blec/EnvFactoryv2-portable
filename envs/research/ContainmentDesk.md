# ContainmentDesk — Complete Environment Specification

## 1. Direction

A public-health outbreak command center (domain: health) that fills the gap of a **precondition-chain discovery world** — no existing environment implements the CDC/WHO outbreak-investigation workflow as a set of hard sequential gates, delayed-intervention ramps, and a terminal surveillance-countdown rule. The hidden mechanics (transmission parameters, incubation period, intervention lag) are discoverable only through repeated cycles of acting and observing the daily epidemic curve.

## 2. Overview

The agent manages a single-outbreak response in a fixed population of 100,000. The environment simulates an SEIR-like deterministic ODE process with a hidden incubation period (drawn per episode from a range 6–12 days) and a hidden transmission rate (set so that the basic reproduction number R₀ is between 1.8 and 3.0). The agent's tools correspond to the canonical CDC outbreak-investigation steps: verify the diagnosis, set a case definition, find cases/test, perform contact tracing, isolate confirmed cases, quarantine exposed contacts, ring-vaccinate around index cases, advance the simulated day, monitor surveillance data, and finally declare the outbreak over. A shared budget of test kits, quarantine-bed-days, and vaccine doses replenishes each week and constrains how aggressively the agent can deploy all three interventions simultaneously. Win requires driving the effective reproduction number below 1 and sustaining zero new confirmed cases for 42 consecutive days under uninterrupted surveillance — the WHO Ebola rule. The agent must infer the hidden parameters from the daily epi curve and lag patterns in traced exposures, never from direct disclosure.

## 3. Entities

### ContainmentDeskState
| Field | Type | Constraints/Default | Description |
|---|---|---|---|
| day | integer | ≥0, starts at 0 | Current simulation day. Advanced by `advance_day`. |
| is_active | boolean | true | True until `declare_over` succeeds or the agent exceeds a total-call limit (300). |
| total_calls | integer | 0, ≤300 | Total tool calls made. |
| population_size | integer | 100,000 | Fixed. |
| susceptible | integer | 99,850 initially | Current count of susceptible individuals. |
| exposed | integer | 0 initially | Individuals in the incubation period (infected but not yet infectious). |
| infectious | integer | 0 initially | Symptomatic, infectious individuals. |
| isolated | integer | 0 | Confirmed cases currently in isolation. |
| recovered | integer | 0 | Survivors (immune). |
| deceased | integer | 0 | Cumulative deaths. |
| total_confirmed_cases | integer | 0 | Cumulative confirmed cases since day 0. |
| new_confirmed_today | integer | 0 | Confirmed cases reported on the current day (via testing or case finding). |
| days_since_last_case | integer | 0 | Days elapsed since the last confirmed case was detected. Reset to 0 whenever a new case is confirmed. |
| effective_r | float | hidden | Current effective reproduction number (never directly revealed by any tool; inferable from the epi curve). |
| surveillance_active | boolean | false | True once `set_case_definition` has been called; required for new cases to be detected. |
| case_definition_set | boolean | false | True once `set_case_definition` succeeds. |
| diagnosis_verified | boolean | false | True once `verify_diagnosis` succeeds. |
| investigation_phase | string | "initial" | One of: "initial", "diagnosis_verified", "case_definition_set", "control_measures_deployed", "surveillance". Reflects the highest workflow gate passed. |
| budget_test_kits | integer | 200 | Weekly replenishing budget of RT-PCR tests. |
| budget_bed_days | integer | 500 | Weekly quarantine bed-day capacity (1 bed-day = 1 person quarantined for 1 day). |
| budget_vaccine_doses | integer | 800 | Weekly vaccine doses available. |
| budget_day_of_week | integer | 0 | Day counter since last budget replenishment; at day 7 (each Monday), budgets replenish to their weekly maximum. |
| last_case_details | dict | null | If a new confirmed case was detected today, contains `{"id": int, "day_of_onset": int, "source_cluster_id": int}`. |

### CompartmentModel (hidden, never exposed)
| Field | Type | Constraints | Description |
|---|---|---|---|
| incubation_period_mean | float | 6.0–12.0, drawn per episode | Mean incubation period in days. Determines the rate at which exposed individuals become infectious. |
| transmission_rate_beta | float | hidden | Per-capita transmission rate (β). Set so R₀ = β / γ is 1.8–3.0. |
| recovery_rate_gamma | float | 1/14 | Rate at which infectious individuals recover or die (mean infectious period = 14 days). |
| case_fatality_rate | float | 0.5–0.7 | Proportion of infectious individuals who die vs recover. |
| intervention_efficacy | dict | hidden | Per-intervention reduction factors applied to β. Isolation reduces community β by 60%. Quarantine reduces β from traced contacts by 80%. Ring vaccination reduces β by 44% (0.8 efficacy × 0.7 coverage; per Kucharski et al. 2016, Emerg Infect Dis). |

### Case
| Field | Type | Constraints | Description |
|---|---|---|---|
| case_id | integer | auto-increment | Unique identifier. |
| day_detected | integer | ≥0 | The day this case was confirmed via `case_finding` or `test`. |
| day_of_onset | integer | day_detected – (drawn from incubation period) | Approximate day symptoms began (back-calculated from the hidden incubation distribution). |
| status | string | "confirmed" | Always "confirmed" after detection. |
| cluster_id | integer | null | If this case was linked to a known transmission cluster via contact tracing, the cluster ID. |

### ContactList
| Field | Type | Constraints | Description |
|---|---|---|---|
| cluster_id | integer | auto-increment | ID of the transmission cluster. |
| index_case_id | integer | FK to Case | The confirmed case around which tracing was done. |
| contacts_identified | integer | 0–50 | Number of contacts traced (proportional to the infectious period and the hidden R₀). |
| contacts_quarantined | integer | 0 | How many of the identified contacts have been placed in quarantine. |
| day_traced | integer | day of `contact_trace` call | When tracing was conducted. |
| ring_size | integer | 0 | If `ring_vaccinate` has been called on this cluster, the size of the vaccinated ring (contacts + contacts of contacts). |

### DailyReport (returned by `monitor`)
| Field | Type | Description |
|---|---|---|
| day | integer | The current day. |
| new_confirmed_cases | integer | Cases confirmed today. |
| cumulative_confirmed | integer | Running total. |
| active_infectious | integer | Estimated current infectious individuals in community (not isolated). |
| isolated_count | integer | Currently in isolation. |
| quarantined_count | integer | Currently in quarantine. |
| deaths_today | integer | Deaths occurring today. |
| cumulative_deaths | integer | Running total. |
| compliance_isolation | string | "none", "ramping_up", "full_effect" — reflects the delayed-ramp mechanic. |
| compliance_quarantine | string | same as above. |
| compliance_vaccination | string | same as above. |
| days_since_last_case | integer | days since last confirmed case. |
| budget_remaining | dict | `{"test_kits": int, "bed_days": int, "vaccine_doses": int}` |
| epi_curve | list[int] | New confirmed cases per day for the last 30 days (or since day 0 if fewer). |

## 4. Tools

### verify_diagnosis
- **Parameters**: none
- **Behavior**: Simulates laboratory confirmation of the index case(s). On success, sets `diagnosis_verified = True` and `investigation_phase = "diagnosis_verified"`. Returns "Diagnosis verified: RT-PCR positive for Zaire ebolavirus in 3 of 4 initial specimens."
- **Failure condition**: If `diagnosis_verified` is already True, returns "Diagnosis already verified." State unchanged.

### set_case_definition
- **Parameters**: none (the definition is auto-generated by the environment based on hidden disease characteristics)
- **Behavior**: Precondition: `diagnosis_verified` must be True. Sets `case_definition_set = True`, `investigation_phase = "case_definition_set"`, and activates **surveillance** (from now on, cases are automatically detected each day proportional to the hidden infectious population and testing capacity). Returns "Case definition established: suspect = fever ≥38.5°C + ≥3 of [headache, myalgia, vomiting, diarrhea, unexplained hemorrhage] + epidemiological link; probable = suspect + antigen rapid test positive; confirmed = RT-PCR positive."
- **Failure condition**: If `diagnosis_verified` is False, returns "Cannot set case definition: diagnosis not yet verified. Please run verify_diagnosis first." State unchanged. If already set, returns "Case definition already in place."

### case_finding
- **Parameters**: none (enhanced active surveillance)
- **Behavior**: Precondition: `case_definition_set` must be True. Conducts active case finding (contacting clinics, reviewing records). Discovers additional cases beyond passive surveillance. Returns a line-listing dict: `{"new_cases": int, "cases": [{"id": int, "day_of_onset": int, "cluster_id": null}], "testing_consumed": int}`. Consumes test kits from budget (1 kit per new case found). If insufficient kits, returns warning and finds only as many cases as kits allow.
- **Failure condition**: If `case_definition_set` is False, returns "Cannot find cases: no case definition established. Run set_case_definition first." State unchanged.

### test
- **Parameters**: `count` (integer, default 1, min 1, max 100)
- **Behavior**: Precondition: `case_definition_set` must be True. Performs RT-PCR tests on suspected cases from the community. Each test consumes 1 test kit. Returns `{"tested": int, "positive": int, "kits_remaining": int}`. The positivity rate depends on the hidden prevalence (infectious population size).
- **Failure condition**: If `case_definition_set` is False, returns "No case definition: testing cannot proceed." If `budget_test_kits` < count, tests only as many as kits allow and returns a warning. If `budget_test_kits` = 0, returns "No test kits available. Budget replenishes weekly (every 7 days)."

### contact_trace
- **Parameters**: `case_id` (integer, required)
- **Behavior**: Precondition: the specified case must be confirmed (exists in the case list). Traces contacts of this confirmed case over the past N days (N = the hidden mean incubation period + 3 days buffer). Creates a `ContactList` entry. The number of contacts identified is drawn stochastically based on the hidden R₀ and the case's infectious period before isolation. Returns `{"cluster_id": int, "contacts_identified": int, "message": "Traced {n} contacts from case {id} over the past {inc_period+3} days."}`
- **Failure condition**: If case_id does not exist or is not confirmed, returns "Case not found or not yet confirmed." If `contact_trace` has already been run on this case, returns "Contacts for this case have already been traced. See cluster_id: {id}."

### isolate
- **Parameters**: `case_id` (integer, required)
- **Behavior**: Precondition: the case must be confirmed (exists in Case entities) AND must NOT already be in isolation. Places the case into isolation, reducing community transmission. After isolation, the hidden ODE model reduces the case's contribution to β by 60%. Returns `{"case_id": int, "isolated": True}`.
- **Failure condition**: If the case is not confirmed, returns "Cannot isolate: case not confirmed." If already isolated, returns "Case already in isolation." State unchanged.

### quarantine
- **Parameters**: `cluster_id` (integer, required)
- **Behavior**: Precondition: a `ContactList` for this cluster_id must exist (i.e., `contact_trace` must have been called first) AND the contacts must not already be in quarantine. Places all traced contacts in quarantine for 21 days. Each quarantined contact consumes 21 bed-days from `budget_bed_days`. If insufficient bed-days, quarantines as many as the budget allows and reports the shortfall. Quarantine reduces the probability that exposed contacts become infectious and transmit. Returns `{"cluster_id": int, "quarantined": int, "bed_days_remaining": int}`.
- **Failure condition**: If no `ContactList` exists for this cluster_id, returns "No contact list found for this cluster. Run contact_trace first." If contacts are already quarantined, returns "Contacts in this cluster are already in quarantine." If `budget_bed_days` = 0, returns "No quarantine bed-days available. Budget replenishes weekly."

### ring_vaccinate
- **Parameters**: `case_id` (integer, required)
- **Behavior**: Precondition: the specified case must be confirmed AND `contact_trace` must have been completed for this case (i.e., a ContactList exists where this case is the index_case). Vaccinates the ring: the index case's traced contacts AND the contacts of those contacts (the "ring"). Consumes 1 vaccine dose per person vaccinated (ring size = contacts_identified × 1.5 on average). If insufficient doses, vaccinates as many as available. The vaccine effect is delayed: immunity develops after 7 days (per the Guinea ring vaccination trial protocol; BMJ 2015). After the 7-day delay, the hidden model reduces transmission within the ring by 44% (80% efficacy × 70% coverage; Kucharski et al. 2016). Returns `{"case_id": int, "ring_vaccinated": int, "doses_used": int, "doses_remaining": int, "immunity_effective_day": day + 7}`.
- **Failure condition**: If case_id is not confirmed, returns "Cannot ring-vaccinate: case not confirmed." If `contact_trace` has not been run on this case, returns "Cannot ring-vaccinate: contact tracing not yet completed for this case. Run contact_trace first." If `budget_vaccine_doses` = 0, returns "No vaccine doses available."

### advance_day
- **Parameters**: `days` (integer, default 1, min 1, max 7)
- **Behavior**: Advances the simulation by the specified number of days. Steps through the deterministic ODE model day by day:
  1. **Transmission**: New exposures = β × (S/N) × (I + (1 - isolation_effect) × isolated) × quarantine_effect × vaccination_effect (each intervention's effect ramps from 0 to full efficacy over 5 days).
  2. **Incubation progression**: A fixed fraction (1/mean_incubation_period) of exposed individuals progress to infectious each day.
  3. **Outcomes**: A fraction γ (1/14) of infectious individuals either recover (with prob 1-CFR) or die (with prob CFR). Recovered individuals are immune.
  4. **Surveillance detection**: If `case_definition_set` is True, a fraction of newly infectious individuals are detected as confirmed cases (detection rate depends on whether surveillance is enhanced via `case_finding` or passive only).
  5. **Budget**: `budget_day_of_week` increments. At day 7, budgets replenish to their weekly max and the counter resets to 0.
  6. **Intervention compliance**: For each intervention (isolation, quarantine, vaccination), on day 1 of deployment the effect is at 0%, ramping linearly to 100% by day 5.
  7. **Days since last case**: If new_confirmed_today > 0, `days_since_last_case` resets to 0. Otherwise it increments by the number of days advanced.
  Returns a `DailyReport` for the final day.

- **Failure condition**: If days is out of range (<1 or >7), returns "Days must be between 1 and 7." State unchanged.

### monitor
- **Parameters**: none
- **Behavior**: Returns a complete `DailyReport` for the current simulation day. No side effects. Does not consume a budget or advance time. Always succeeds (even if surveillance is not active; but the epi curve will show 0s before surveillance began).

### declare_over
- **Parameters**: none
- **Behavior**: Precondition: `surveillance_active` must be True (i.e., `case_definition_set` was called) AND `days_since_last_case` ≥ 42 (the WHO 42-day rule: twice the maximum incubation period of 21 days) AND `investigation_phase` must be at least "control_measures_deployed" (at least one control measure must have been used). If all preconditions met, checks that the hidden effective R < 1.0. If so, the outbreak is declared over: `is_active = False`, returns "Containment confirmed! No new cases for 42 days. The outbreak is declared over." and the episode is won. If R ≥ 1.0 (hidden condition), returns "No new cases for 42 days, but modeling indicates transmission risk persists (R≥1). Containment not confirmed. Continue surveillance and control measures." — state unchanged, `days_since_last_case` remains ≥42 but the episode continues.
- **Failure condition**: If `surveillance_active` is False, returns "Cannot declare outbreak over: surveillance has not been initiated. Run set_case_definition first." If `days_since_last_case` < 42, returns "Cannot declare outbreak over: only {n} days since last confirmed case. WHO guidelines require 42 days (2× max incubation period) with zero new cases under uninterrupted surveillance." If no control measure has been deployed, returns "Cannot declare outbreak over: no control measures have been implemented."

## 5. Hidden Mechanics

### Rules (lifecycle/state-gated behavior)

#### Rule 1: The CDC Workflow Precondition Chain (Hard Gates)

**What is hidden**: The agent does not know upfront that several tools are locked until specific prior steps are taken. The gate is not documented in any tool description's "precondition" phrasing — only that the tool "refuses" under certain conditions. The agent must discover the ordering through trial and error.

**How it is discovered**: The agent tries `set_case_definition` first and receives: "Cannot set case definition: diagnosis not yet verified. Please run verify_diagnosis first." The agent then calls `verify_diagnosis` (which succeeds immediately), then retries `set_case_definition` (success). Later, the agent tries `isolate(case_id=X)` on a case found before `set_case_definition` — but the case doesn't exist as a confirmed entity yet because surveillance wasn't active. The agent must discover that `case_finding` only works after `set_case_definition`. Further, `contact_trace` works on any confirmed case, but `quarantine(cluster_id)` fails with "No contact list found for this cluster. Run contact_trace first." And `ring_vaccinate(case_id)` fails with "Cannot ring-vaccinate: contact tracing not yet completed for this case" even though the case is confirmed.

**Consequence**: The agent must follow: verify_diagnosis → set_case_definition → case_finding → (find a case) → isolate(case) AND contact_trace(case) → quarantine(cluster) → ring_vaccinate(case). Any deviation (e.g., isolating before case definition, quarantining before tracing, vaccinating before tracing) hits a refusal that explains what is missing.

#### Rule 2: The Delayed-Intervention Ramp (Compliance Buildup)

**What is hidden**: When the agent deploys an intervention (isolation, quarantine, or ring vaccination), its effect on the ODE is not immediate. On day 1, compliance is 0%; it ramps linearly to 100% over 5 days. The `monitor` report includes a `compliance_*` field that reads "ramping_up" during this period — a signal the agent must learn to read.

**How it is discovered**: The agent isolates several cases on day 10 and checks the epi curve on day 11 via `monitor`. New cases are the same as before. The agent might conclude isolation is ineffective. But on day 12, 13, 14, 15, the cases begin to decline progressively. If the agent looks at `monitor` output, it sees `compliance_isolation: "ramping_up"` on days 11-14 and `"full_effect"` on day 15. Cross-referencing the timing reveals the 5-day ramp.

**Consequence**: The agent learns not to judge interventions after 1 day. They must wait 5+ days after deployment to see the full effect. This prevents rapid A/B testing across days and forces sustained commitment.

#### Rule 3: The Terminal Surveillance Countdown (WHO 42-Day Rule)

**What is hidden**: `declare_over` has a double gate: (a) `days_since_last_case ≥ 42` and (b) hidden effective R < 1.0. The agent only discovers the 42-day threshold by trying to declare early and receiving the refusal with the specific count: "only {n} days since last case... WHO guidelines require 42 days."

**How it is discovered**: The agent gets cases to zero (no new confirmed cases for, say, 10 days) and tries `declare_over`. It gets: "Cannot declare outbreak over: only 10 days since last confirmed case. WHO guidelines require 42 days (2× max incubation period) with zero new cases under uninterrupted surveillance." The agent counts down over subsequent days, rechecking periodically. On day 42, the tool no longer gives the count rejection — but if R ≥ 1.0 (hidden), it returns the "transmission risk persists" message instead of success. The agent must realize that suppressing cases to zero is necessary but not sufficient — continued control measures are needed to keep R below 1.

**Consequence**: The agent must maintain surveillance and control measures for 42 days even after the last case, and must deploy enough intervention strength to push R below 1. If they relax interventions too early (stop isolating, stop tracing), the hidden R may creep back above 1 even with zero detected cases, and `declare_over` will keep failing.

### Constraints (shared budgets)

#### Constraint 1: Three-Pool Replenishing Budget

**What is hidden**: Test kits, quarantine bed-days, and vaccine doses share a weekly replenishment cycle (every 7 days). The pools are independent but compete implicitly because the agent must triage which interventions to prioritize each week. If the agent exhausts test kits in 3 days, they cannot test for the remaining 4 days of the week. If they blow all bed-days quarantining one large cluster, they cannot quarantine the next cluster until the weekly refresh.

**How it is discovered**: The agent tests heavily (200 kits used) on day 1-2. On day 3, `test` returns "No test kits available. Budget replenishes weekly (every 7 days)." The agent realizes kits are finite and replenish on a schedule. Similarly, `quarantine` returns a bed-days-remaining count each time, and `ring_vaccinate` returns doses remaining. By calling `monitor`, the agent sees the `budget_remaining` dict. The agent notices that on day 7 or 8 the budgets jump back to their weekly maximum. Through experience, the agent learns the 7-day cycle and can plan interventions around it.

**Consequence**: The agent cannot use all tools maximally every day. They must budget for a full week: do they invest heavily in testing early (finding more cases, spending kits) or save kits for later? Do they quarantine one large cluster aggressively (consuming many bed-days) or spread quarantine capacity across multiple clusters? The replenishment means the constraint is soft but imposes a pacing discipline.

#### Constraint 2: Intervention Efficacy Depends on Coverage and Timing

**What is hidden**: Each intervention's effect on the ODE is multiplicative. If the agent isolates only 30% of cases (because they run out of test kits and miss the rest), the isolation effect is proportionally reduced. The hidden model tracks what fraction of infectious individuals are in isolation vs. community.

**How it is discovered**: The agent notes that even after isolating some cases, new cases continue to appear — possibly at a lower rate. By comparing the slope of the epi curve before and after intervention, and cross-referencing with the `compliance_*` field reaching "full_effect", the agent can estimate that isolation is reducing but not eliminating transmission. The agent learns that partial coverage (not finding all cases) produces partial effect.

**Consequence**: The agent must invest in finding cases comprehensively (via `case_finding` which is more thorough than passive surveillance) to maximize the effect of isolation. Testing alone without active case-finding misses asymptomatic and mild cases.

## 6. Reference Data

### Pathogen Parameter Templates (drawn per episode)
| Parameter | Value | Source |
|---|---|---|
| Incubation period (mean) | 6–12 days, drawn uniformly per episode | Meta-analysis mean ~8.5 days (95% CI 7.7–9.2); Lancet Infect Dis 2024 |
| Incubation period (max) | 21 days (fixed) | WHO standard, Eichner et al. 2011 |
| Infectious period (mean) | 14 days (fixed) | Chowell et al. 2014, BMC Med |
| R₀ range | 1.8–3.0 (drawn per episode) | Althaus 2014: Guinea R₀=1.51, Sierra Leone R₀=2.53 |
| Case fatality rate | 50–70% (drawn per episode) | WHO: Zaire ebolavirus CFR ~50–90% |
| Ring vaccination efficacy | 80% (fixed) | Henao-Restrepo et al. 2015, Lancet |
| Ring vaccination coverage | 70% (fixed) | Kucharski et al. 2016, Emerg Infect Dis |
| Combined ring effect | 44% transmission reduction | Calculated: 1 – (0.8 × 0.7) |
| Isolation effect on β | 60% reduction (fixed) | Based on modeled effectiveness of case isolation |
| Quarantine effect on β | 80% reduction (fixed) | Based on high effectiveness of removing exposed contacts |
| WHO end-of-outbreak rule | 42 days (2× max incubation) | WHO technical note, March 2020 |
| Intervention compliance ramp | 5 days to full effect | Based on operational delays in field responses |

### Budget Parameters (fixed per episode)
| Resource | Weekly Replenishment | Unit Cost |
|---|---|---|
| RT-PCR test kits | 200 | 1 kit per test or case finding |
| Quarantine bed-days | 500 | 21 bed-days per quarantined contact |
| Vaccine doses | 800 | 1 dose per ring vaccination person |

### Case Detection Rate Template
| Surveillance Mode | Detection Probability per Infectious Person Per Day |
|---|---|
| Passive (after case definition only) | 15% |
| Enhanced (after `case_finding` called) | 40% |
| Maximum (active surveillance + testing) | 70% |

### Reference Clinical Case Definition (returned by `set_case_definition`)
- **Suspect case**: acute fever ≥38.5°C AND ≥3 of: severe headache, myalgia, vomiting, diarrhea, abdominal pain, unexplained hemorrhage, AND epidemiological risk factor within 21 days before onset
- **Probable case**: suspect case AND positive antigen rapid diagnostic test OR epidemiological link to a confirmed case
- **Confirmed case**: probable case AND positive RT-PCR on blood specimen (or oral swab if deceased)

### WHO End-of-Outbreak Criteria (used by `declare_over`)
Per WHO technical note (updated 4 March 2020): "The acute phase of the outbreak will be considered to have been interrupted when no confirmed or probable Ebola virus disease cases are detected for a period of 42 days (i.e. twice the maximum incubation period for Ebola infections) since the last potential exposure to the last case occurred."