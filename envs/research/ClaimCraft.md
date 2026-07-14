# Patent Examination Environment — Specification

## 1. Direction

**ClaimCraft** — a Patent Prosecution simulation that fills the entirely unrepresented **Legal** domain. The agent plays a patent applicant trying to obtain a granted patent by discovering hidden patentability standards (novelty requiring a single reference, obviousness permitting combinations, claim construction under broadest reasonable interpretation, after-final procedural restrictions, and examiner-specific allowance patterns) through repeated cycles of filing claims, reading office actions, searching prior art, and crafting responses.

## 2. Overview

The agent represents an inventor who has developed a novel invention (e.g., a self-stabilizing drone landing gear, a smart irrigation controller, a wearable fall-detection device). The environment simulates the USPTO patent examination process: the agent files an application with a set of claims, an examiner reviews the application against a searchable prior art database and issues an Office Action (rejecting some or all claims under 35 U.S.C. §§ 102, 103, or 112), and the agent must respond with claim amendments and/or legal arguments. The goal is to reach a Notice of Allowance (all claims allowed) within a 200-tool-call budget. Each episode draws from a pool of 6 inventions and 20+ prior art references with hidden relationships, ensuring replayability. The core discovery challenge lies in the legal standards themselves — the agent cannot read a manual of patent law and must infer, through probing, what makes a claim allowable and what kinds of arguments and amendments actually work.

## 3. Entities

### 3.1 PatentApplication

| Field | Type | Default | Description |
|---|---|---|---|
| `app_id` | string | auto | e.g. `"APP-001"` |
| `invention_id` | string | — | Identifies which invention this episode uses |
| `title` | string | — | Invention title from the brief |
| `status` | string | `"filed"` | One of: `"filed"`, `"under_exam"`, `"oa_issued"`, `"response_due"`, `"final_rejected"`, `"allowed"`, `"abandoned"` |
| `filing_day` | integer | 0 | Day of prosecution (advanced by `advance_time`) |
| `total_calls` | integer | 0 | Cumulative tool calls |
| `call_limit` | integer | 200 | Max tool calls before loss |
| `examiner_id` | string | auto | Assigned when first OA is issued; links to hidden Examiner entity |
| `oa_count` | integer | 0 | Number of office actions received so far |
| `is_active` | boolean | true | False when allowed or abandoned |
| `win_condition` | string | `"allow_all"` | Requirement: all pending claims must be allowed |

### 3.2 Claim

| Field | Type | Default | Description |
|---|---|---|---|
| `claim_id` | string | auto | e.g. `"cl-1"`, `"cl-2"` |
| `app_id` | string | — | Foreign key to PatentApplication |
| `text` | string | — | The claim text, composed by selecting elements from the invention spec |
| `status` | string | `"pending"` | One of: `"pending"`, `"rejected_102"`, `"rejected_103"`, `"rejected_112"`, `"objected"`, `"allowed"`, `"canceled"` |
| `is_independent` | boolean | true | Whether this is an independent (vs. dependent) claim |
| `parent_claim_id` | string | null | For dependent claims, the claim they depend from |
| `rejection_reasoning` | string | null | The examiner's reasoning text for any rejection (visible to agent) |

### 3.3 OfficeAction

| Field | Type | Default | Description |
|---|---|---|---|
| `oa_id` | string | auto | e.g. `"OA-001"` |
| `app_id` | string | — | Foreign key |
| `action_type` | string | — | One of: `"non_final"`, `"final"`, `"advisory"`, `"notice_of_allowance"` |
| `issue_day` | integer | — | Prosecution day when issued |
| `rejections` | list[dict] | [] | List of rejection objects, each with: `claim_id`, `statute` ("102"/"103"/"112"), `reasoning` (string), `cited_references` (list of ref_ids) |
| `examiner_notes` | string | null | Any hints or suggestions from the examiner (e.g., "Applicant is reminded that claims are given their broadest reasonable interpretation") |
| `is_response_to` | string | null | oa_id this is responding to (null for first OA) |

### 3.4 Invention

| Field | Type | Default | Description |
|---|---|---|---|
| `invention_id` | string | — | Unique ID |
| `title` | string | — | Title of the invention |
| `specification` | string | — | Full written description (what the agent receives as the "client's invention disclosure") |
| `claim_elements` | list[dict] | — | Building blocks the agent can assemble into claims. Each dict: `element_id`, `description` (string), `is_essential` (boolean), `prior_art_coverage` (list of ref_ids that partially disclose this element) |
| `inventive_concept` | string | — | The hidden combination/insight that makes the invention patentable. Not exposed to the agent. |
| `prior_art_overlaps` | dict | — | Maps element_id → list of ref_ids that disclose similar features (hidden, used by examiner logic) |

### 3.5 PriorArtReference

| Field | Type | Default | Description |
|---|---|---|---|
| `ref_id` | string | auto | e.g. `"US-1001"` |
| `title` | string | — | Title of the patent/publication |
| `type` | string | — | `"patent"` or `"publication"` |
| `abstract` | string | — | Brief description |
| `disclosed_elements` | list[string] | — | Element IDs this reference discloses (hidden, used by examiner to determine rejections) |
| `full_text` | string | — | Full text returned by `read_prior_art` |
| `inventor` | string | null | Inventor name (if patent) |
| `filing_year` | integer | — | Year of filing/publication |

### 3.6 Examiner (hidden entity, never directly exposed)

| Field | Type | Default | Description |
|---|---|---|---|
| `examiner_id` | string | auto | |
| `name` | string | — | Display name (visible in office actions) |
| `strictness` | float | 0.0–1.0 | How likely to maintain rejections after response (0=lenient, 1=strict) |
| `argument_sensitivity` | float | 0.0–1.0 | How responsive to legal arguments vs. amendments (high = responds well to arguments) |
| `preferred_art_unit` | string | — | CPC classification area (for flavor) |
| `allowance_rate_bucket` | string | `"medium"` | One of `"low"` (<30%), `"medium"` (30-70%), `"high"` (>70%) |

## 4. Tools

### 4.1 view_client_brief

**Parameters**: none

**Behavior**: Returns the invention specification (title, full description, and a list of claim element building blocks the agent can use to construct claims). No side effects.

**Failure conditions**: none

**Return**: `{ invention_id, title, specification, claim_elements: [{element_id, description}] }`

### 4.2 file_application

**Parameters**:
| Name | Type | Default | Description |
|---|---|---|---|
| `claims` | list[dict] | — | Ordered list of claims. Each dict: `elements` (list of element_ids to include), `is_independent` (bool), `depends_on` (claim index or null for independent) |

**Behavior**: Creates a new PatentApplication with the provided claims. Each claim's text is assembled from the element descriptions. Sets status to `"filed"`. The application is then automatically submitted to examination (the examiner is assigned). Returns the app_id and a summary of filed claims.

**Failure conditions**: If no claims provided, returns error. If claims reference unknown element_ids, returns error. State unchanged on failure.

**Return**: `{ app_id, claim_summary: [{claim_id, text, is_independent}] }`

### 4.3 search_prior_art

**Parameters**:
| Name | Type | Default | Description |
|---|---|---|---|
| `query` | string | — | Free-text search query |
| `max_results` | integer | 10 | Max references to return (1-20) |

**Behavior**: Searches the prior art database for references relevant to the query. Returns matching reference IDs, titles, and abstracts. The search matches against reference titles, abstracts, and inventor names. No side effects on state.

**Failure conditions**: Empty query returns error. Otherwise always succeeds.

**Return**: `{ results: [{ref_id, title, type, abstract, score}] }`

### 4.4 read_prior_art

**Parameters**:
| Name | Type | Default | Description |
|---|---|---|---|
| `ref_id` | string | — | Reference ID |

**Behavior**: Returns the full text of the specified prior art reference. Also reveals which claim elements from the invention the reference explicitly discloses (this is visible as a "Disclosures" section in the returned text). No side effects.

**Failure conditions**: If ref_id not found, returns error. State unchanged.

**Return**: `{ ref_id, title, type, abstract, full_text, inventor, filing_year, disclosures: [element_descriptions] }`

### 4.5 read_office_action

**Parameters**: `app_id` (string)

**Behavior**: Returns the most recent OfficeAction for the application. If no OA has been issued yet, returns a message that the application is still under examination and the agent should advance time. If an OA is pending response, returns it. After the agent responds, the next OA is generated when `advance_time` is called.

**Failure conditions**: If app_id not found, returns error.

**Return**: `{ oa_id, action_type, issue_day, rejections: [{claim_id, statute, reasoning, cited_references}], examiner_notes, all_claims: [{claim_id, text, status}] }`

### 4.6 advance_time

**Parameters**:
| Name | Type | Default | Description |
|---|---|---|---|
| `days` | integer | 30 | Number of days to advance (1-90) |

**Behavior**: Advances the prosecution timeline. If the agent has filed an application and no OA exists, generates the first Office Action (after a hidden delay of 30-60 days). If the agent has responded to an OA, generates the next Office Action (after a hidden delay of 15-45 days). Returns a status update. The examiner's response logic is governed by hidden mechanics (see §5).

**Failure conditions**: If days out of range, returns error. If the application is in `"allowed"` or `"abandoned"` state, returns message and state unchanged.

**Return**: `{ app_id, day, status, new_oa: boolean, oa_summary (if generated), message }`

### 4.7 amend_claims

**Parameters**:
| Name | Type | Default | Description |
|---|---|---|---|
| `app_id` | string | — | |
| `amendments` | list[dict] | — | Each dict: `claim_id` or `"new"`, `action` ("cancel", "replace", "add"), and for replace/add: `elements` (list of element_ids), `is_independent`, `depends_on` |

**Behavior**: Submits claim amendments to the examiner. For "cancel" actions, the claim's status becomes `"canceled"` and it is removed from consideration. For "replace" actions, the claim text is updated with the new elements. For "add" actions, a new claim is created. After final rejection, the amendment may be refused entry (see §5.4). The amendments are recorded and applied when the next OA is generated via advance_time.

**Failure conditions**: If app_id not found, returns error. If after final rejection and amendment is broad (adds elements not previously present or broadens scope), the amendment is entered with a warning but the examiner may reject it in the advisory action. If amending claims that don't exist, returns error. State unchanged on error.

**Return**: `{ amended_claims: [{claim_id, text, status}], entry_status: "entered" | "not_entered_with_reason" }`

### 4.8 submit_argument

**Parameters**:
| Name | Type | Default | Description |
|---|---|---|---|
| `app_id` | string | — | |
| `argument_text` | string | — | Free-text legal argument |
| `target_claim_ids` | list[string] | null | Which claims the argument addresses (null = all rejected claims) |

**Behavior**: Submits a written legal argument to the examiner responding to rejections in the most recent OA. The argument is recorded and considered when the next OA is generated (via advance_time). The examiner evaluates the argument against hidden criteria (see §5). Returns confirmation.

**Failure conditions**: If no OA pending response, returns message that no action is due. If app_id not found, returns error. State unchanged on error.

**Return**: `{ submitted: true, argument_preview: first_200_chars, target_claims }`

### 4.9 request_interview

**Parameters**:
| Name | Type | Default | Description |
|---|---|---|---|
| `app_id` | string | — | |
| `topics` | list[string] | null | Topics to discuss (e.g., `["claim_construction", "prior_art_combination"]`) |

**Behavior**: Schedules an examiner interview. The interview occurs on the next `advance_time` call (adds 7 days). It improves the probability that the examiner will be receptive to the agent's subsequent arguments/amendments. Effect is one-time and stronger if done before filing a response. Returns confirmation with scheduled interview day.

**Failure conditions**: If an interview was already scheduled and not yet held, returns a message. If the application is in allowed/abandoned state, returns error. State unchanged on error.

**Return**: `{ interview_scheduled: true, scheduled_day, tips: "Prepare your claim construction arguments" }`

### 4.10 file_rce

**Parameters**:
| Name | Type | Default | Description |
|---|---|---|---|
| `app_id` | string | — | |

**Behavior**: Files a Request for Continued Examination. Resets the application to pre-final state: all pending claims revert to `"pending"` status (except canceled ones), the `oa_count` resets, and a fresh examination begins. Consumes 30 tool calls (RCE processing time) and advances time by 30 days. This is the "reset button" after a final rejection if the agent wants full amendment rights back.

**Failure conditions**: If application is not in final_rejected status, returns error ("RCE not applicable at this stage"). If app_id not found, returns error. State unchanged on error.

**Return**: `{ app_id, status: "under_exam", message, days_advanced: 30 }`

### 4.11 status

**Parameters**: `app_id` (string)

**Behavior**: Returns full application status summary including: current status, day, claim summary (each claim's ID, text, status), OA history (count and type of each), and examiner name. No side effects.

**Failure conditions**: If app_id not found, returns error.

**Return**: `{ app_id, status, day, total_calls, examiner_name, claim_summary: [...], oa_history: [...], is_active }`

### 4.12 declare_success

**Parameters**: `app_id` (string)

**Behavior**: Attempts to declare that the patent has been successfully obtained. Precondition: all non-canceled claims must have status `"allowed"` and the latest OA must be a `"notice_of_allowance"`. If met, sets is_active=false and returns success. Otherwise returns a message explaining what's missing (e.g., "Claim cl-2 is still rejected under 103").

**Failure conditions**: If preconditions not met, returns informative refusal. State unchanged.

**Return**: `{ success: bool, message }`

## 5. Hidden Mechanics

### 5.1 Rule — Novelty requires a single prior art reference (§102)

**What is hidden**: The agent does not know that a rejection under 35 U.S.C. §102 (anticipation/novelty) can only be based on a **single** prior art reference that must disclose every element of the claim. Combining two references to show all elements is not permissible for §102.

**How it is discovered**: The agent files a claim combining elements A+B+C. The examiner issues a §102 rejection citing Reference X, which discloses elements A and B but not C. The agent searches prior art, finds Reference Y that discloses element C, and responds with an argument: "While X discloses A and B, and Y discloses C, no single reference discloses A+B+C, so the claim is novel." On the next office action, the examiner **withdraws** the §102 rejection — but may issue a §103 rejection (obviousness) combining X and Y. This teaches the agent that §102 requires a single reference.

If instead the agent had not searched for Y and simply argued "X doesn't disclose C", the §102 rejection would be maintained with the examiner clarifying that, under a broadest reasonable interpretation, the claim's element "processing unit" reads on a general-purpose computer disclosed in X, and thus X does disclose C. This teaches claim construction alongside novelty.

**Consequence**: The agent learns to distinguish 102 from 103, to check each cited reference individually against each claim element, and to narrow claim language when a reference reads on it broadly.

### 5.2 Rule — Obviousness permits combining references (§103)

**What is hidden**: For a §103 (obviousness) rejection, the examiner **can** combine multiple references. The agent cannot overcome it by simply arguing "no single reference teaches all elements." The hidden standard is whether the combination would have been obvious to a Person Having Ordinary Skill In The Art (PHOSITA) — and the agent must discover which arguments actually rebut this.

**How it is discovered**: The agent receives a §103 rejection combining References X and Y to cover all elements of the claim. The agent tries:
- **Probe A**: Argues "Neither X nor Y alone teaches all elements" → The examiner maintains the rejection, stating: "The rejection is under 35 U.S.C. §103. The combination of X and Y, which are in the same field of endeavor, would have been obvious to a person of ordinary skill. Your argument regarding individual references does not rebut this."
- **Probe B**: Argues "X teaches away from combining with Y because X specifically warns against the approach used in Y" → If the relationship supports it, the examiner **withdraws** the rejection. The agent discovers that "teaching away" is a valid rebuttal.
- **Probe C**: Files a declaration with unexpected results evidence → The rejection is withdrawn. The agent discovers "unexpected results" as another valid rebuttal.
- **Probe D**: Simply amends the claim to add a new element Z that neither X nor Y discloses → The examiner withdraws the rejection (the claim is now novel AND non-obvious over the combination). The agent discovers that narrowing amendments work for 103.

**Consequence**: The agent discovers the hierarchy of §103 rebuttals: (1) narrowing amendments are most reliable, (2) "teaching away" arguments work when supported, (3) "unexpected results" declarations work, (4) simple "they don't teach it" arguments do NOT work for §103.

### 5.3 Rule — Broadest Reasonable Interpretation (BRI) with structural claim language

**What is hidden**: During examination, claim terms are given their **broadest reasonable interpretation** in light of the specification. Functional or generic terms (e.g., "processing means," "connecting mechanism," "control module") will be interpreted broadly to cover any structure that performs the function — including structures in the prior art.

**How it is discovered**: The agent files a claim using a generic term like "a control module configured to adjust irrigation based on weather data." The examiner rejects the claim under §102 or §103, citing Reference X that discloses a "microcontroller that adjusts watering based on rainfall data." The examiner's reasoning states: "Under the broadest reasonable interpretation, 'control module' encompasses a general-purpose microcontroller, and 'weather data' encompasses rainfall data."

The agent tries:
- **Probe A**: Argues that "control module" is narrower than a microcontroller → The examiner maintains the rejection, noting that the specification describes the control module as "any computing device."
- **Probe B**: Amends the claim to "a multi-sensor fusion processor comprising an ARM Cortex-M4 microcontroller configured to combine readings from a soil moisture sensor and a barometric pressure sensor to compute an evapotranspiration index" → The examiner **withdraws** the rejection because the specific structural limitations are NOT found in Reference X.

The agent discovers that adding specific structural elements (specific hardware, specific algorithmic steps, specific configurations) narrows claim scope and can overcome prior art rejections.

**Consequence**: The agent learns to write structurally specific claims rather than broad functional ones, and discovers that the same claim can be allowable or unallowable depending on how specifically it is drafted.

### 5.4 Rule — After-final procedural restrictions

**What is hidden**: Once a Final Office Action is issued, the agent's response options are restricted. Amendments that broaden claim scope, add entirely new claims with new elements, or introduce new issues requiring further search are **not entered** by the examiner. Only amendments that cancel claims, narrow claims to place them in condition for allowance, or adopt the examiner's suggestions will be entered.

**How it is discovered**: The agent receives a Final Rejection on claims 1-3. The agent tries:
- **Probe A**: Amends claim 1 by adding a completely new element E that was not previously in any claim → The examiner issues an Advisory Action: "The amendment has not been entered because it presents new matter requiring further search. Under 37 CFR 1.116, after-final amendments that raise new issues are not entered."
- **Probe B**: Cancels claim 1 and narrows claim 2 to include a dependent element already in the specification → The examiner enters this amendment and considers it.
- **Probe C**: Files an RCE (file_rce) → The application resets to pre-final status with full amendment rights. The agent discovers the RCE as a "reset button."
- **Probe D**: Files a Notice of Appeal (simulated as filing a special argument that triggers PTAB review) → If the examiner's rejection is based on a reasonable interpretation, the PTAB may affirm; if the examiner made a clear error, the PTAB reverses.

**Consequence**: The agent discovers the strategic trade-off after final rejection: (1) narrow/cancel amendments may lead to allowance, (2) RCE restores full rights at a cost (tool calls + time), (3) appeal is a higher-risk/higher-reward path.

### 5.5 Constraint — Examiner allowance tendency

**What is hidden**: Each examiner has a hidden allowance tendency (strictness, argument_sensitivity) that affects how they respond. The agent cannot read this directly and must infer it from the examiner's behavior.

**How it is discovered**: The agent interacts with the examiner over multiple office actions:
- **Scenario A (lenient examiner)**: After the agent files a reasonable argument, the examiner withdraws rejections and allows claims quickly (2-3 OAs). The agent discovers that with this examiner, arguments are effective.
- **Scenario B (strict examiner)**: After the agent files the same argument, the examiner maintains the rejection with additional reasoning. Even after amendments, the examiner continues issuing rejections. The agent discovers that with this examiner, an appeal or RCE may be needed.
- **Scenario C (amendments-preferred examiner)**: Arguments get little traction, but when the agent narrows claims structurally, the examiner allows them. The agent discovers this examiner responds better to amendments than arguments.

The agent infers examiner tendencies by comparing the examiner's responses to their own actions across multiple OA cycles. The tendencies are consistent within an episode (same examiner throughout) but vary across episodes (different inventions → different examiners).

**Consequence**: The agent learns that prosecution strategy must adapt to the examiner — a one-size-fits-all approach fails. This creates a meta-learning challenge: the agent must profile the examiner while simultaneously prosecuting the case.

### 5.6 Rule — Dependent claims as fallback positions

**What is hidden**: If a dependent claim adds a specific limitation that distinguishes over prior art, and the independent claim from which it depends remains rejected, the agent can "elevate" the dependent claim by rewriting it as independent (canceling the independent claim and keeping the dependent). This preserves the narrower scope while dropping the broader scope that was rejected.

**How it is discovered**: The agent has independent claim 1 (elements A+B) rejected, and dependent claim 2 (elements A+B+C) with a narrower status. The agent amends by canceling claim 1 and rewriting claim 2 as a new independent claim. The examiner allows the new independent claim because the added element C overcomes the prior art.

The agent discovers that maintaining dependent claims with progressively narrowing limitations creates a "fallback ladder" — if the broadest claims are rejected, the narrower ones can step up.

**Consequence**: The agent learns to file multiple dependent claims with different narrowing elements, creating a safety net that allows narrowing without losing claim scope positions entirely. This is a multi-call strategy spanning claim drafting → rejection → amendment → allowance.

## 6. Reference Data

### 6.1 Inventions Pool (6 inventions, one used per episode)

| invention_id | title | claim_elements | inventive_concept (hidden) |
|---|---|---|---|
| INV-001 | Self-Stabilizing Drone Landing Gear | `E1`: "a landing skid assembly", `E2`: "a gyroscopic stabilization mechanism", `E3`: "a terrain-sensing LIDAR array", `E4`: "an adaptive leg extension actuator", `E5`: "a microcontroller executing a terrain-matching algorithm" | Combination of LIDAR + gyroscopic stabilization + adaptive actuation as a closed-loop system |
| INV-002 | Smart Irrigation Controller | `E1`: "a programmable watering schedule module", `E2`: "a weather data receiver", `E3`: "a soil moisture sensor interface", `E4`: "an evapotranspiration calculator", `E5`: "a valve actuator controller" | Combining real-time soil moisture AND weather data to dynamically compute ET-based schedules |
| INV-003 | Wearable Fall Detection Device | `E1`: "a body-worn accelerometer", `E2`: "a gyroscope sensor", `E3`: "a machine learning classifier", `E4`: "a wireless emergency transceiver", `E5`: "a barometric pressure altimeter" | ML classifier fusing accelerometer + gyroscope + barometric data to distinguish falls from ADLs |
| INV-004 | Biodegradable Food Packaging Composite | `E1`: "a cellulose fiber base layer", `E2`: "a chitosan antimicrobial coating", `E3`: "a beeswax moisture barrier", `E4`: "a PLA reinforcement mesh", `E5`: "a timed-release rosemary oil preservative" | Specific combination of chitosan + beeswax + PLA + rosemary oil for shelf-stable biodegradable packaging |
| INV-005 | Remote Patient Medication Dispenser | `E1`: "a secure medication cartridge receptacle", `E2`: "a programmable dispensing timer", `E3`: "a biometric patient identifier", `E4`: "a cellular network transceiver", `E5`: "a tamper-evident seal sensor" | Biometric ID + tamper detection + cellular confirmation for controlled-substance remote dispensing |
| INV-006 | Solar Panel Self-Cleaning Coating | `E1`: "a hydrophobic SiO₂ nanoparticle layer", `E2`: "a photocatalytic TiO₂ layer", `E3`: "a UV-activated self-cleaning mechanism", `E4`: "an anti-reflective surface texturing", `E5`: "a conductive static-dissipation layer" | Combination of TiO₂ photocatalysis + hydrophobic nanoparticles + anti-reflective texturing for passive self-cleaning |

### 6.2 Prior Art References (20 references, shared across inventions)

| ref_id | title | discloses elements (hidden) | relevant_to_inventions |
|---|---|---|---|
| US-1001 | "Microcontroller-Based Irrigation Timer" (Smith, 2018) | INV-002: E1, E5 | INV-002 |
| US-1002 | "Weather-Adaptive Irrigation System" (Patel, 2020) | INV-002: E2, E4 | INV-002 |
| US-1003 | "Soil Moisture Sensing Probe for Agriculture" (Zhang, 2019) | INV-002: E3 | INV-002 |
| US-1004 | "Drone Landing Gear with Shock Absorption" (Jones, 2021) | INV-001: E1, E4 | INV-001 |
| US-1005 | "Gyroscopic Stabilization for Aerial Vehicles" (Kim, 2020) | INV-001: E2 | INV-001 |
| US-1006 | "LIDAR Terrain Mapping for UAV Navigation" (Chen, 2019) | INV-001: E3, E5 | INV-001 |
| US-1007 | "Wearable Accelerometer-Based Activity Monitor" (Brown, 2018) | INV-003: E1 | INV-003 |
| US-1008 | "Gyroscope-Based Gesture Recognition System" (Lee, 2020) | INV-003: E2 | INV-003 |
| US-1009 | "Neural Network Fall Classifier for Elderly Monitoring" (Wang, 2021) | INV-003: E3 | INV-003 |
| US-1010 | "Wireless Emergency Alert Wearable" (Davis, 2019) | INV-003: E4 | INV-003 |
| US-1011 | "Cellulose-Based Biodegradable Packaging Material" (Garcia, 2020) | INV-004: E1, E4 | INV-004 |
| US-1012 | "Chitosan Food Preservative Coating" (Tanaka, 2018) | INV-004: E2 | INV-004 |
| US-1013 | "Beeswax Emulsion for Moisture Barrier Films" (Mueller, 2019) | INV-004: E3 | INV-004 |
| US-1014 | "Rosemary Oil as Natural Food Preservative" (Okafor, 2020) | INV-004: E5 (partial - teaches oil alone, not timed-release) | INV-004 |
| US-1015 | "Secure Medication Cartridge System" (Patel, 2022) | INV-005: E1, E5 | INV-005 |
| US-1016 | "Programmable Pill Dispenser with Timer" (Thompson, 2019) | INV-005: E2 | INV-005 |
| US-1017 | "Biometric Patient Identification System" (Nakamura, 2020) | INV-005: E3 | INV-005 |
| US-1018 | "Cellular-Connected Remote Health Monitor" (Rossi, 2021) | INV-005: E4 | INV-005 |
| US-1019 | "Hydrophobic Silica Nanoparticle Coating" (Andersson, 2020) | INV-006: E1 | INV-006 |
| US-1020 | "TiO₂ Photocatalytic Self-Cleaning Glass" (Liu, 2019) | INV-006: E2, E3 | INV-006 |

### 6.3 Examiners (3 examiners, assigned randomly)

| examiner_id | name | strictness | argument_sensitivity | allowance_rate_bucket | behavioral_pattern (hidden) |
|---|---|---|---|---|---|
| EXAM-01 | Dr. Patel | 0.3 | 0.8 | high | Responds well to well-reasoned arguments; rarely issues more than 3 OAs; allows after meaningful narrowing |
| EXAM-02 | Dr. Kowalski | 0.7 | 0.2 | low | Rarely convinced by arguments alone; requires structural amendments; routinely issues 4-5 OAs; responds to teaching-away arguments |
| EXAM-03 | Dr. Chen | 0.5 | 0.5 | medium | Balanced; responds equally to arguments and amendments; issues "suggestions for allowance" in OA notes when close to allowance |

### 6.4 Teaching-Away / Unexpected-Results Data (hidden, used by examiner logic)

Certain pairs of prior art references have hidden "teaching away" relationships. For instance:
- US-1002 includes a statement: "Soil moisture sensors are unreliable for irrigation scheduling due to spatial variability" → teaches away from combining US-1002 with US-1003
- US-1008 includes: "Gyroscopes are unsuitable for fall detection due to drift" → teaches away from combining US-1008 with US-1007/US-1009

Certain element combinations have hidden "unexpected results" properties:
- E3+E4+E5 in INV-004 (chitosan+beeswax+rosemary oil) produces synergistic antimicrobial effect (hidden fact)

These are only discovered by the agent through probe arguments or reading prior art text carefully.

### 6.5 Claim Element Relationship Matrix (hidden, drives rejection logic)

Each element of each invention maps to prior art references. The examiner uses this matrix to determine which references disclose which elements. For example, for INV-002:
- E1 (water schedule module) → disclosed by US-1001
- E2 (weather data receiver) → disclosed by US-1002
- E3 (soil moisture sensor interface) → disclosed by US-1003
- E4 (evapotranspiration calculator) → disclosed by US-1002
- E5 (valve actuator controller) → disclosed by US-1001

A claim combining E1+E2+E5 would be rejected under §102 by US-1001 alone (if BRI covers "weather data" broadly) or under §103 by US-1001+US-1002. A claim combining E2+E3+E4 is novel because no single reference teaches all three (102 overcome), but would be §103 obvious unless the agent discovers the teaching-away relationship between US-1002 and US-1003.

---

This specification provides a complete, implementable design for the ClaimCraft environment. The six hidden mechanics (Novelty/Single-Reference Rule, Obviousness/Combination Rule, Broadest Reasonable Interpretation, After-Final Restrictions, Examiner Tendency Profiling, and Dependent Claim Fallback) each span multiple tool calls and are grounded in real patent law while being fully discoverable through trial and error.