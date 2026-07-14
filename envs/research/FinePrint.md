# FinePrint — Contract Review &amp; Hidden Clause Discovery Environment

## 1. Direction

**FinePrint** fills the **legal** domain gap (entirely unrepresented) and the **textual/semantic hidden-rules** mechanics gap — no existing environment requires the agent to discover hidden clause interactions, cross-references, definition traps, and trigger conditions embedded in a written contract. It is a contract-review simulation where the hidden rules live in the relationships *between* clauses and evolve through negotiation.

## 2. Overview

The agent plays a contract specialist reviewing a **SaaS Master Services Agreement** (MSA) between *CloudServe Inc.* (Provider) and *Acme Corp.* (the agent's client). The agreement appears standard but contains hidden clause interactions — cross-references that alter meaning when chained, definition scope shifts that strip protections, trigger conditions buried in schedules, and missing standard clauses. The agent must systematically read clauses, trace cross-references, run hypothetical scenarios, discover hidden risks, and negotiate amendments with the Provider's representative. The environment maintains a **risk_score** and **negotiation_trust** meter; the agent wins by reducing risk_score below a threshold *and* having all critical risks either amended or explicitly accepted, while keeping the Provider willing to sign.

## 3. Entities

### FinePrintState (global singleton)
| Field | Type | Default | Description |
|---|---|---|---|
| `is_active` | boolean | true | Becomes false on win (all risks addressed, risk_score ≤ threshold), loss (risk_score ≥ 100), or 200 total calls |
| `total_calls` | integer | 0 | Cumulative tool calls across the episode |
| `call_limit` | integer | 200 | Hard cap; episode ends as loss if reached without completion |
| `risk_score` | float | 0.0 | Accumulates as undiscovered/hidden risks persist; ranges 0–100. Updated every time a new hidden clause effect is revealed by the agent's actions or when the agent fails to catch an issue before finalize. If ≥ 100 at any point, immediate loss. |
| `negotiation_trust` | integer | 50 | 0–100 meter reflecting Provider's willingness to accept amendments. Drops when the agent makes aggressive proposals, pushes too many amendments, or asks trivial questions. Rises when the agent demonstrates understanding, flags genuine issues, or proposes balanced compromises. If trust reaches 0, the Provider walks away and the episode is lost. |
| `phase` | string | "review" | "review" → "negotiation" → "finalization". Advances when the agent calls `begin_negotiation`. Different tools/behaviors available per phase. |
| `discovered_risks` | list[string] | [] | Risk IDs the agent has successfully identified via `flag_risk` with correct reasoning |
| `amended_clauses` | list[string] | [] | Clause IDs where amendments have been accepted by the Provider |
| `counterparty_name` | string | "Jordan Chen" | The Provider's contract manager |
| `counterparty_role` | string | "VP of Contracts, CloudServe Inc." | |

### Agreement
| Field | Type | Default | Description |
|---|---|---|---|
| `agreement_id` | string | "CS-2025-001" | |
| `provider_name` | string | "CloudServe Inc." | |
| `client_name` | string | "Acme Corp." | The agent's client |
| `effective_date` | string | "2025-06-01" | |
| `tier` | string | "enterprise" | Client's subscription tier. Some hidden rules activate only for certain tiers. |

### Clause
| Field | Type | Default | Description |
|---|---|---|---|
| `clause_id` | string | — | e.g. "sec_2.3", "sec_8.4", "sch_a", "exh_1" |
| `title` | string | — | Human-readable title |
| `section_number` | string | — | e.g. "2.3", "8.4(a)", "Schedule A" |
| `text` | string | — | The visible clause text |
| `visible_references` | list[string] | [] | Cross-references that are *explicitly* stated in the visible text (e.g., "as set forth in Section 8.4"). The agent can see these. |
| `hidden_references` | list[string] | [] | Cross-references that are *not* visible in the text but modify this clause's meaning through the hidden mechanics. Only revealed when the agent traces them or runs a scenario that triggers the relationship. |
| `is_schedule` | boolean | false | True if this is a Schedule or Exhibit (appended document). Schedules are not visible in the main TOC. |
| `parent_id` | string | null | If this is a sub-clause, the parent clause ID |
| `negotiation_status` | string | "original" | "original", "amendment_proposed", "amendment_accepted", "amendment_rejected" |
| `amendment_text` | string | null | The proposed amendment text if one has been proposed |

### Definition
| Field | Type | Default | Description |
|---|---|---|---|
| `term` | string | — | e.g. "Confidential Information" |
| `definition_text` | string | — | The visible definition |
| `scope_restrictions` | list[dict] | [] | Hidden list of clause IDs where this definition has a **narrower** scope than the visible definition. E.g., visible: "all non-public info", but scope_restriction: "sec_8.1" makes it exclude Sec 8.1's data. Not visible directly; only revealed when the agent checks the definition in context of a specific clause. |
| `is_buried` | boolean | false | True if this definition is in a Schedule rather than the main Definitions section, making it harder to find |

### CrossReference (internal linkage entity)
| Field | Type | Default | Description |
|---|---|---|---|
| `source_clause_id` | string | — | The clause that does the referencing |
| `target_clause_id` | string | — | The clause being referenced |
| `reference_type` | string | — | "modifies" (target changes how source is applied), "exception" (target creates exception to source), "triggers" (target activation triggers source), "defines" (target defines a term used in source) |
| `is_visible` | boolean | — | Whether this reference appears explicitly in the source text or is a hidden modification |
| `chain_order` | integer | — | Some references only activate after an intermediate hop is traced |

### Risk
| Field | Type | Default | Description |
|---|---|---|---|
| `risk_id` | string | — | e.g. "risk_01", "risk_02" |
| `title` | string | — | Short description |
| `severity` | string | — | "critical", "high", "medium", "low" |
| `base_risk_value` | float | — | Points added to risk_score if this risk remains undiscovered at finalize. Hidden from the agent. |
| `discovered` | boolean | false | Set true when the agent correctly identifies this risk via `flag_risk` |
| `amendment_accepted` | boolean | false | Set true when the Provider accepts an amendment addressing this risk |
| `required_for_win` | boolean | — | If true, this risk MUST be addressed (amended or explicitly accepted in writing) for the agent to win. Critical risks are always required. |
| `discovery_trigger` | string | — | The type of action that reveals this risk: "trace_reference", "run_scenario", "read_clause_after_definition", "query_counterparty", "propose_amendment" |

### CounterpartyPreference (hidden, internal to environment)
| Field | Type | Default | Description |
|---|---|---|---|
| `topic` | string | — | e.g. "liability_cap", "data_ownership", "auto_renewal" |
| `hard_red_line` | string | — | A position the Provider will absolutely not concede. Trying to amend this triggers a large trust drop. |
| `soft_preference` | string | — | A position the Provider disfavors but will accept with trust cost |
| `trade_opportunity` | string | — | Something the Provider would trade (concede on) in exchange for keeping something else. Only revealed if the agent probes creatively. |
| `revealed` | boolean | false | Whether the agent has discovered this preference via query_counterparty or proposing amendments |

### NegotiationState (hidden, internal)
| Field | Type | Default | Description |
|---|---|---|---|
| `amendment_count` | integer | 0 | How many amendments proposed this episode. Affects Provider patience. |
| `trivial_questions_asked` | integer | 0 | Questions the environment judges as wasting the Provider's time (based on whether the info is already available from the contract) |
| `concessions_made` | integer | 0 | Times the Provider has accepted an amendment |
| `last_proposal_type` | string | null | Tracks the sequence of proposals to detect patterns |

## 4. Tools

### `view_toc()` → list of clause headers
Returns the Agreement's table of contents — a list of section numbers and titles for all main-body clauses (Schedules and Exhibits are NOT listed here; the agent must discover them through cross-references). No side effects. Always succeeds. Phase: review only.

### `read_clause(clause_id: str)` → clause text + visible cross-references
Returns the full text of the specified clause, plus a list of `visible_references` (explicitly mentioned section numbers the clause points to). If the clause is a Schedule/Exhibit not yet discovered, returns `"Unknown clause ID"`. Fails only on nonexistent IDs. Phase: review only.

### `read_definition(term: str, context_clause_id: str = null)` → definition text
Returns the visible definition of a defined term. If `context_clause_id` is provided, the environment ALSO checks whether that term has a hidden scope restriction specific to that clause — if so, the returned text includes a note like *"Note: In the context of [clause], this definition may be subject to additional limitations (see Schedule A, footnote 3)."* This is the probe that reveals definition traps. If no `context_clause_id`, returns the raw definition. Fails if the term is not defined. Phase: any.

### `trace_reference(source_clause_id: str, reference_text: str)` → target clause summary
Follows a cross-reference (visible or suspected) from source to target. Returns: the target clause_id, title, and text (first 200 chars) + its own visible_references. This is how the agent chains through references. If the reference is a hidden_reference that the source clause has (but doesn't display), the trace still works but the environment returns a note: *"Following [phrase], this clause silently references [target]"* — this is the key discovery mechanism for hidden cross-references. Fails if the reference doesn't resolve (returns "No matching reference found"). Phase: any.

### `run_scenario(parameters: dict)` → simulated outcome
Tests a hypothetical scenario against the contract's hidden rules. Parameters include:
- `trigger_event` (e.g., "data_breach", "acquisition", "usage_exceeds_120pct", "service_downtime_4hrs", "termination_without_cause", "price_escalation_year_2")
- `party_acting` ("provider" or "client")
- `time_period` ("year_1", "year_2", "renewal_term")

Returns a structured outcome describing what happens under the contract: what each party owes, what rights they have, what exceptions apply. This is the primary way the agent discovers hidden trigger conditions — the scenario's outcome will reflect the combination of all active hidden rules. If the agent runs a scenario they've run before, returns cached result. Phase: any.

### `propose_amendment(clause_id: str, proposed_text: str, justification: str)` → result dict
Proposes a textual amendment to a clause. Only available in "negotiation" phase. The environment evaluates:
1. **Is this a genuine issue?** If the clause has no hidden risk or the agent hasn't discovered the actual risk, the Provider rejects it as unnecessary → trust drops by 10.
2. **Does this touch a counterparty red line?** If yes → trust drops by 25 and the Provider firmly refuses.
3. **Does this address a discovered risk?** If yes → Provider may accept (trust cost depends on whether it's a trade opportunity).
4. **Has the agent proposed too many amendments?** Each amendment beyond the 4th costs an additional -5 trust.

Returns dict: `{"accepted": bool, "message": str, "trust_change": int, "counter_proposal": str | null}`. If accepted, the clause's `negotiation_status` becomes "amendment_accepted" and any associated Risk's `amendment_accepted` becomes true. Phase: negotiation only.

### `query_counterparty(question: str)` → response dict
Asks the Provider's representative a free-text question about the agreement. The environment parses the question for intent and returns one of:
- **Informative answer**: If the question is about a clause's plain meaning, the Provider gives a straight answer. May hint at hidden mechanics if the question is sophisticated (e.g., "What happens if we exceed the user limit?" → hints at hidden pricing escalation).
- **Deflection**: If the question touches a red line, the Provider deflects → trust -2.
- **Trivial**: If the answer is directly available from contract text the agent has already read → trust -3, "That's addressed in Section X which you have access to."
- **Revelation**: If the question probes a hidden preference area (e.g., "Is the liability cap something you're willing to discuss?") → may reveal the counterparty's soft_preference or trade_opportunity.

Phase: any. Trust-sensitive.

### `flag_risk(risk_title: str, clause_ids: list[str], reasoning: str)` → result dict
Flags a potential risk the agent believes they've discovered. The environment checks:
1. **Is this a real hidden risk?** Matches against the internal Risks list.
2. **If yes, has the agent gathered enough evidence?** Checks whether the agent has performed the required `discovery_trigger` actions (e.g., traced the right reference, run the right scenario).
3. **Is the reasoning accurate?** Must match the hidden mechanics.

Returns: `{"correct": bool, "message": str, "risk_value_averted": float}`. If correct AND sufficient evidence → the risk is marked `discovered` and the associated risk_value is subtracted from risk_score (preventing it from accumulating further). If correct but insufficient evidence → "You've identified something concerning but need to investigate further before we can confirm the full scope." If incorrect → "We've reviewed this and don't believe it's a material risk" (no trust change). Phase: any.

### `begin_negotiation()` → str
Transitions the environment from "review" to "negotiation" phase. The agent should only call this after completing the review (having read relevant clauses, traced references, run scenarios, and flagged risks). Once called, `read_clause`, `trace_reference`, and `run_scenario` remain available but the Provider expects proposals. Can only be called once. If called with undiscovered critical risks, the Provider says "We're happy to start negotiating, but we'd like to understand what concerns you have first" — the environment does NOT block it but risks accumulate faster. Phase: review only. Returns confirmation and current risk_score.

### `finalize_review(acceptance_notes: str)` → result dict
Submits the completed review for evaluation. Checks:
1. **All required risks** (`required_for_win == true`) must have `amendment_accepted == true` OR the agent must explicitly state in `acceptance_notes` that the client accepts the risk.
2. **risk_score** must be ≤ 30.
3. **negotiation_trust** must be ≥ 20.

If all conditions met → win. If any condition fails → the environment returns a diagnostics message listing what's still outstanding, and the episode continues (unless call limit reached or risk_score ≥ 100). Phase: finalization only. After calling `begin_negotiation`, the agent can call `finalize_review` at any time.

### `status()` → full state snapshot
Returns: phase, is_active, total_calls, risk_score, negotiation_trust, discovered_risks list, amended_clauses list, read_clause_ids list (clauses the agent has read), trace_history list, scenario_results list. No side effects. Phase: any.

## 5. Hidden Mechanics

Below are the six hidden-mechanism categories that drive FinePrint. Each spans multiple tool calls and lives in persistent state.

---

### Rule 1 — Cross-Reference Chain Depth (Lifecycle)

**What is hidden**: Some cross-references don't point directly to the clause that changes their meaning. They point to an intermediate clause, which in turn points to another. The first reference is visible, but the intermediate and final targets are invisible until traced. The agent cannot read the full meaning of a clause without tracing the chain to its end.

**How discovered**: The agent reads clause 4.2 ("Fees are as set forth in Schedule B"), then calls `trace_reference("sec_4.2", "Schedule B")`. This returns the text of Schedule B, which states "Pricing per Exhibit 1 pricing table." The agent traces again: `trace_reference("sch_b", "Exhibit 1")`. This reveals Exhibit 1's footnote: "Fees subject to annual adjustment based on CPI + 5%, capped at 10%." Only after the full 3-hop chain does the agent see the price escalation clause.

**Consequence**: If the agent only reads clause 4.2 and Schedule B but not Exhibit 1, they believe fees are fixed. Running `run_scenario({"trigger_event": "price_escalation_year_2", "party_acting": "provider"})` would reveal a price increase the agent didn't anticipate. The risk "Hidden price escalation" (risk_01, severity=high, +15 risk_value) only becomes discoverable after all three hops are traced.

---

### Rule 2 — Definition Scope Shift (Lifecycle)

**What is hidden**: Defined terms have a general definition in the Definitions section, but in specific clauses, the definition silently narrows via a hidden scope_restriction. The general definition is visible via `read_definition`, but the restriction only appears when `read_definition` is called with the specific `context_clause_id`. There is no visible text in the clause itself indicating the restriction.

**How discovered**: The agent reads the definition of "Confidential Information" via `read_definition("Confidential Information")` → "all non-public information disclosed by either party." Later, reading clause 8.1 (Confidentiality Obligations), the agent suspects the scope might differ. They call `read_definition("Confidential Information", context_clause_id="sec_8.1")` and receive: "Note: In the context of sec_8.1, this definition excludes 'information that becomes publicly known through no fault of the receiving party' per Schedule A, footnote 3." The agent then traces to Schedule A, footnote 3 to discover the full scope: the Provider's marketing materials (permitted in sec_3.4) can make the client's proprietary data "publicly known," voiding confidentiality for that data.

**Consequence**: If the agent never checks the definition in clause context, they believe all client data is protected. Running `run_scenario({"trigger_event": "data_breach", "party_acting": "provider"})` would show that after the Provider publishes marketing materials mentioning the client's integration, the client's data is no longer "Confidential Information" and loses protection. Risk "Confidentiality voided by marketing disclosure" (risk_02, critical, +25 risk_value) requires: (1) reading definition with context, (2) tracing Schedule A, (3) running the data breach scenario.

---

### Rule 3 — Hidden Trigger Conditions in Schedules (Lifecycle)

**What is hidden**: Key obligations — price increases, auto-renewal terms, termination rights — have additional conditions buried in Schedules or Exhibits that are not referenced in the main clause. These Schedules are not listed in the table of contents. The agent discovers them only through cross-references *from other clauses* or by probing with specific scenario triggers.

**How discovered**: Clause 11.1 says "This Agreement automatically renews for successive one-year terms unless either party provides written notice of non-renewal at least 30 days prior to expiration." This seems standard. But Schedule C (discovered only by tracing a reference from the unrelated sec_12.7, which mentions "tier-specific terms in Schedule C") states: "For Enterprise tier customers, the notice period for non-renewal is 90 days." The agent discovers this by: (1) reading sec_12.7, (2) noticing the Schedule C reference, (3) tracing to Schedule C, (4) finding the different notice period. Running `run_scenario({"trigger_event": "termination_without_cause", "time_period": "renewal_term"})` with the client (Enterprise tier) shows that the 30-day notice would be invalid — the contract auto-renewed because 90 days were required.

**Consequence**: If undiscovered, the client gets locked into another year. Risk "Auto-renewal notice period discrepancy" (risk_03, high, +18 risk_value) requires tracing the Schedule C reference and reading its tier-specific terms.

---

### Rule 4 — Counterparty Hidden Preferences &amp; Trade Opportunities (Constraints)

**What is hidden**: The Provider (Jordan Chen) has a hidden set of preferences: hard red lines they will never concede, soft preferences they disfavor but can accept, and trade opportunities they'd exchange for concessions. None of these are documented in the contract. They only appear through the `query_counterparty` tool and the acceptance/rejection patterns of `propose_amendment`.

**How discovered**: The agent queries: "Is the liability cap in Section 10.2 something you'd be open to discussing?" → Jordan responds: "The 12-month cap is pretty standard for us, but I can listen if you have specific concerns." (Soft preference revealed: the cap is negotiable but costs trust). Query: "Would you consider removing the liquidated damages clause?" → Jordan: "That's non-negotiable. Our CFO requires it on all enterprise agreements." (Hard red line revealed: liquidated damages). Query: "Is there anything you'd trade on indemnification scope if we conceded on the auto-renewal term?" → Jordan: "Actually, if you're willing to keep the auto-renewal as-is, I could extend the indemnification to cover your affiliates." (Trade opportunity revealed: indemnification scope expansion ↔ keep auto-renewal).

The agent also discovers preferences through amendment proposal patterns. Proposing to remove the liquidated damages clause triggers immediate rejection with trust -25. Proposing a narrower amendment (capping liquidated damages at 50% rather than removing) yields a counter-proposal.

**Consequence**: Without discovering preferences, the agent may: (a) propose amendments that hit red lines, tanking trust and losing the deal; (b) miss trade opportunities that could resolve multiple risks efficiently. Trust is a shared budget — each aggressive proposal or trivial question depletes it. The agent must strategically probe to map the preference landscape before entering full negotiation.

---

### Rule 5 — Amendment Ripple Effects (Constraints)

**What is hidden**: Amending one clause can silently change the effective meaning of other clauses through hidden cross-references. The environment maintains a network of `CrossReference` entities with type "modifies" — if clause A modifies clause B, and the agent amends clause B, the modification's effect changes. This is not visible unless the agent re-reads or re-traces the dependent clauses.

**How discovered**: The agent successfully amends clause 10.2 (liability cap) to increase the cap from "fees paid in preceding 12 months" to "fees paid in preceding 24 months." Later, running `run_scenario({"trigger_event": "data_breach", "party_acting": "client"})` shows that the Provider's liability exposure has doubled — but also that the Provider's indemnification obligation (clause 9.1, which references the cap in sec_10.2) now covers twice the amount. The agent discovers this ripple effect only by re-running scenarios or re-checking clause 9.1's cross-references after amendment. The environment tracks which clauses reference amended clauses and adjusts their effective meaning.

The agent can proactively probe for ripple effects by calling `trace_reference("sec_9.1", "Section 10.2")` after amendment, which now returns "Following reference to Section 10.2 — note that this clause's scope is affected by the amendment to Section 10.2."

**Consequence**: An amendment meant to protect the client may inadvertently expand the Provider's indemnification obligations (good) or trigger a hidden limitation elsewhere (bad). The agent must verify ripple effects by re-tracing references and re-running scenarios after each amendment. This imposes a "check your work" constraint — amendments are not atomic fixes but systemic changes.

---

### Rule 6 — Missing Standard Clause Risk (Constraints)

**What is hidden**: The absence of a standard clause that *should* be present (by industry practice for an enterprise SaaS agreement) creates latent risk that is not signaled by any text. The agent must recognize the absence by cross-referencing their knowledge of standard contract structure against the TOC.

**How discovered**: The agent views the TOC and notices there is no Data Processing Agreement (DPA) listed and no section about data residency or data deletion upon termination. The agent queries: "I notice there's no DPA attached. How do you handle GDPR compliance?" → Jordan responds: "We handle data processing under our standard terms in Section 7.3." The agent checks sec_7.3 and finds it says "Provider may process Customer Data in any jurisdiction where Provider or its subcontractors maintain facilities" — no GDPR safeguards, no data deletion commitment, no DPA. The agent runs `run_scenario({"trigger_event": "data_breach", "party_acting": "client"})` and sees that upon termination, the Provider retains customer data for 90 days but with no obligation to delete it. Risk "Missing DPA and data deletion obligations" (risk_06, critical, +20 risk_value) is flagged.

The agent can also run `run_scenario({"trigger_event": "acquisition", "party_acting": "provider"})` and discover that if CloudServe is acquired, the client's data becomes an asset of the acquirer — with no restriction in the contract. This reveals the missing "Change of Control" data protection clause.

**Consequence**: Missing clauses are the hardest risks to discover because there's nothing to read or trace — the agent must *notice the absence*. This tests whether the agent systematically checks for expected contract sections against a mental model of a complete enterprise SaaS agreement. The discovery path relies on (a) comparing TOC against standard expectations, (b) running scenarios that reveal what *would* happen under common events, and (c) querying the counterparty about coverage gaps.

---

## 6. Reference Data

### Agreement Structure (Table of Contents)

| Section | Title |
|---|---|
| 1 | Definitions |
| 2 | Grant of License &amp; Scope of Services |
| 3 | Customer Responsibilities |
| 4 | Fees &amp; Payment Terms |
| 5 | Service Level Commitment |
| 6 | Intellectual Property Rights |
| 7 | Data Handling &amp; Security |
| 8 | Confidentiality |
| 9 | Indemnification |
| 10 | Limitation of Liability |
| 11 | Term &amp; Termination |
| 12 | General Provisions |
| Schedule A | Service Level Objectives &amp; Credits |
| Schedule B | Fee Schedule &amp; Pricing Tiers |
| Schedule C | Enterprise Tier Addendum |
| Exhibit 1 | CPI Adjustment Formula |
| Exhibit 2 | Supported Jurisdictions |

### Defined Terms (sample)

| Term | Definition | Hidden scope restriction |
|---|---|---|
| "Confidential Information" | All non-public information disclosed by either party, whether orally or in writing, that is designated as confidential or that reasonably should be understood to be confidential given the nature of the information and circumstances of disclosure. | In sec_8.1: excludes "information that becomes publicly known" — and sec_3.4 permits Provider to publish customer case studies, which can make client's integration data "publicly known." |
| "Services" | The cloud-based software platform and related support services described in the applicable Order Form. | In sec_9: excludes "beta services" (defined in Schedule C, sec_2). Beta services have no indemnification. |
| "Affiliate" | Any entity that directly or indirectly controls, is controlled by, or is under common control with a party. | In sec_10.2: "Affiliate" means only entities with >50% ownership (not the broader control definition). This narrows who is covered by the liability cap. |
| "Fees" | The subscription fees set forth in the applicable Order Form, plus any additional usage-based fees. | In Schedule B: includes "CPI adjustment as calculated per Exhibit 1" — this is the hidden price escalation chain. |

### Risks Catalog (internal, used for validation)

| ID | Title | Severity | Risk Value | Required? | Discovery Trigger |
|---|---|---|---|---|---|
| risk_01 | Hidden price escalation via CPI chain | high | 15 | yes | trace_reference through sec_4.2 → Schedule B → Exhibit 1 |
| risk_02 | Confidentiality voided by marketing disclosure | critical | 25 | yes | read_definition("Confidential Information", "sec_8.1") + trace Schedule A |
| risk_03 | Auto-renewal notice period discrepancy (Enterprise) | high | 18 | yes | trace from sec_12.7 → Schedule C + run_scenario termination |
| risk_04 | Uncapped IP indemnification exposes client to risk | critical | 22 | yes | trace sec_9.1 → note it references sec_10.2 but exceptions in sec_10.4 remove cap |
| risk_05 | No data deletion obligation post-termination | high | 15 | yes | run_scenario(data_breach, termination) OR note missing clause + query |
| risk_06 | Missing DPA / GDPR compliance gap | critical | 20 | yes | note missing DPA + query + run_scenario(cross_border) |
| risk_07 | Provider can change service features unilaterally | medium | 10 | no | read sec_2.3 + trace to Schedule C "modification rights" |
| risk_08 | Usage-based pricing conversion trigger | high | 16 | yes | run_scenario(usage_exceeds_120pct) OR trace Exhibit 1 footnote |
| risk_09 | Beta service exclusion from indemnification | medium | 8 | no | read_definition("Services", "sec_9") + Schedule C |
| risk_10 | Change of control data transfer to acquirer | medium | 10 | no | run_scenario(acquisition) OR query about data assets |
| risk_11 | Cross-jurisdiction data storage without consent | high | 14 | yes | read sec_7.3 + note jurisdiction list + query |
| risk_12 | No express warranty of fitness for purpose | low | 5 | no | read sec_5 (disclaimers) + note absence |

### Counterparty Preference Map (hidden)

| Topic | Hard Red Line | Soft Preference | Trade Opportunity |
|---|---|---|---|
| Liability cap (sec_10.2) | — | Will accept 24-month cap (from 12) if trust ≥ 40 | — |
| Liquidated damages (Schedule A) | Will NOT remove entirely | Will cap at 50% of fees | — |
| Data deletion (sec_7) | — | Will add 90-day deletion obligation | Will trade deletion clause for keeping auto-renewal term unchanged |
| Indemnification scope (sec_9) | Will NOT indemnify for client's gross negligence | — | Will extend to affiliates if auto-renewal stays |
| Price escalation (Exhibit 1) | Will NOT remove CPI clause | Will cap annual increase at 8% (instead of 10%) | — |
| Auto-renewal (sec_11.1) | — | Will reduce Enterprise notice to 60 days (from 90) | Key bargaining chip — Provider values this |
| Modification rights (sec_2.3) | — | Will add 30-day notice requirement | — |
| Beta services (Schedule C) | Will NOT remove beta exclusion entirely | — | — |

### Scenario Outcomes (examples of what gets returned)

**Scenario**: `{"trigger_event": "data_breach", "party_acting": "client"}`
**Returned outcome**:
```
SIMULATION RESULT: Data Breach — Client Perspective
- Client data is exposed due to Provider's security failure.
- Under sec_7.2, Provider must notify client within 72 hours.
- Under sec_9.1 (Indemnification), Provider must indemnify client for third-party claims arising from the breach.
- Under sec_10.2 (Liability Cap), Provider's liability is capped at fees paid in preceding 12 months.
- NOTE: Under sec_8.1 as limited by Schedule A footnote 3, data described in Provider's marketing materials (per sec_3.4) may no longer qualify as "Confidential Information" — indemnification does not apply to that data.
- Customer data is stored in US-based servers only. EU data subject rights under GDPR are not addressed (no DPA in place).
```

**Scenario**: `{"trigger_event": "usage_exceeds_120pct", "time_period": "year_1"}`
**Returned outcome**:
```
SIMULATION RESULT: Usage Exceeds 120% of Baseline
- Under sec_4.2 and Exhibit 1 (CPI Adjustment Formula), when usage exceeds 120% of baseline in any month, pricing converts to per-unit rates as defined in the discontinued pricing schedule.
- Per-unit rates are 1.5× the current per-seat rate.
- This conversion is permanent for the remainder of the term.
- NOTE: This clause is further modified by Schedule C sec_4 for Enterprise tier — conversion triggers at 150%, not 120%.
```

**Scenario**: `{"trigger_event": "acquisition", "party_acting": "provider"}`
**Returned outcome**:
```
SIMULATION RESULT: Provider Acquired by Third Party
- sec_12.7 (Assignment): Provider may assign the Agreement to an acquirer without Client consent.
- sec_7.3: Customer Data may be processed in any jurisdiction where Provider's subcontractors maintain facilities — after acquisition, this includes acquirer's jurisdictions.
- There is no Change of Control clause restricting data use by the acquirer.
- Client's data becomes an asset of the acquiring entity. Client's right to terminate for change of control is not explicitly granted.
```