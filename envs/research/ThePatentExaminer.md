# ThePatentExaminer

## 1. Direction
A USPTO patent examination simulation in the 'ip' domain — the only uncovered domain — where the assistant must discover hidden patent law mechanics (claim dependency cascades, classification-based search effectiveness, restriction requirement gating, analogous-art constraints on obviousness combinations, new-matter prohibition, and an applicant-patience budget) by issuing office actions, evaluating responses, and iterating toward a correct final disposition.

## 2. Overview
The assistant acts as a patent examiner at the USPTO, assigned to examine a biotechnology patent application for a novel recombinant fusion protein therapeutic. The application contains a specification describing the protein's structure, expression vector, production method, and therapeutic use, plus a set of claims spanning composition, method-of-making, and method-of-use categories. The assistant must read the specification, search for prior art across different classification areas, issue office actions (restriction requirements, rejections, objections, allowances), receive and evaluate applicant responses (amendments, arguments), and reach a final disposition — either a Notice of Allowance (win) or abandonment (loss). The core challenge is that many procedural and substantive rules of patent examination are hidden: claim dependency cascades, classification-dependent search relevance, the restriction-requirement gate, analogous-art constraints on combining references, the prohibition on new matter in amendments, and an applicant-patience budget that penalizes inefficiency.

## 3. Entities

### PatentApplication
The application under examination. One instance per episode.
| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| application_number | string | Format 'APP-XXXXX' | 'APP-10001' | Unique application identifier. |
| title | string | Max 200 chars | — | Invention title, e.g. 'Recombinant IL-2 Fusion Protein for Cancer Therapy'. |
| filing_date | string | Format 'YYYY-MM-DD' | '2024-01-15' | Actual filing date; used to compute pendency. |
| status | string | One of: filed, under_examination, allowed, abandoned | filed | Current prosecution status. |
| phase | string | One of: pre_examination, merits_examination, appeal | pre_examination | Tracks the procedural phase. |
| restriction_required | boolean | — | false | Set true when claims span multiple invention categories. |
| restriction_issued | boolean | — | false | Set true when restriction requirement has been issued. |
| applicant_patience | integer | 0-12 | 10 | Hidden. Decremented by each office action. When 0 → abandoned. |
| specification_text | string | ~2000 chars | — | Full specification describing the invention. Visible. |
| field_of_invention | string | One of: 'biotechnology', 'pharmaceutical', 'chemical', 'medical_device' | — | Hidden. Determines which CPC classes yield relevant prior art. |
| correct_cpc_class | string | e.g. 'C12N15/00' | — | Hidden. The CPC classification that yields relevant prior art. |
| total_oa_count | integer | 0-15 | 0 | Count of office actions issued this episode. |
| is_active | boolean | — | true | Set false on win, loss, or 200 calls exhausted. |

### Claim
Represents a single claim within the application.
| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| claim_id | string | Format 'CLM-XX' | — | Unique claim identifier, e.g. 'CLM-01'. |
| number | integer | 1-20 | — | Claim number as drafted (1, 2, 3, ...). |
| type | string | 'independent' or 'dependent' | — | Whether this claim stands alone or depends on another. |
| parent_claim_id | string | Nullable; must reference an existing claim_id if type='dependent' | null | The claim this claim depends on. |
| category | string | 'composition', 'method_of_making', 'method_of_using', 'vector', 'kit' | — | Invention category of this claim. |
| text | string | Max 1000 chars | — | The claim text as a single sentence. |
| status | string | 'pending', 'allowed', 'rejected', 'objected', 'canceled', 'withdrawn' | 'pending' | Current examination status. |
| rejection_basis | string | Nullable; one of '101', '102', '103', '112_written_desc', '112_enablement', '112_indefinite', 'double_patenting', 'new_matter' | null | Basis of rejection if status='rejected'. |
| rejection_references | list[string] | List of prior_art_reference ref_ids | [] | Prior art references cited in the rejection. |
| amended_text | string | Nullable | null | Text of this claim as last amended by applicant. |
| originally_filed_text | string | Max 1000 chars | — | Original claim text as filed. Used to check new matter. |
| is_elected | boolean | — | true | If restriction required, true only for the elected group. |

### PriorArtReference
A prior art document (patent, paper, or publication) discovered by search.
| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| ref_id | string | Format 'REF-XXX' | — | Unique reference identifier, e.g. 'REF-001'. |
| title | string | Max 300 chars | — | Title of the prior art document. |
| authors | string | Max 200 chars | — | Author list. |
| publication_date | string | Format 'YYYY-MM-DD' | — | Date of publication. |
| abstract | string | Max 1000 chars | — | Summary of the reference. |
| cpc_classification | string | e.g. 'C12N15/00' | — | The CPC classification this reference belongs to. Visible. |
| field_of_endeavor | string | One of: 'biotechnology', 'pharmaceutical', 'chemical', 'medical_device', 'mechanical', 'software', 'materials', 'agriculture' | — | Hidden. The technical field this reference belongs to. |
| relevance_to_claim | dict | Maps claim_id → integer (0-10) | {} | Hidden. Relevance score per claim. |
| full_text | string | Max 2000 chars | — | Detailed disclosure of the reference. Visible via examine_reference. |
| is_prior_art | boolean | — | true | Whether this qualifies as prior art (always true in sandbox). |

### OfficeAction
A communication from the examiner to the applicant.
| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| oa_id | string | Format 'OA-XX' | — | Sequential identifier, e.g. 'OA-01'. |
| oa_type | string | 'restriction_requirement', 'non_final_rejection', 'final_rejection', 'notice_of_allowance', 'advisory_action' | — | The type of office action. |
| issue_day | integer | 1-200 | — | Simulation day when issued. |
| issued_claims_rejected | list[string] | Claim IDs | [] | Claims rejected in this action. |
| issued_claims_allowed | list[string] | Claim IDs | [] | Claims allowed in this action. |
| oa_summary | string | Max 2000 chars | — | Narrative explanation of the action. |

### ApplicantResponse
A response from the applicant to an office action.
| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| response_id | string | Format 'RESP-XX' | — | Sequential identifier. |
| responding_to_oa | string | OA ID | — | Which office action this responds to. |
| response_type | string | 'amendment', 'argument', 'amendment_and_argument', 'election', 'abandonment' | — | What the applicant filed. |
| amendments | dict | Maps claim_id → amended text | {} | Changes to claim language. |
| arguments | string | Max 2000 chars | — | Applicant's legal arguments. |
| contains_new_matter | boolean | — | false | Hidden. True if amendments add elements not in original specification. |
| election_group | string | Nullable; 'group_i', 'group_ii', 'group_iii' | null | Which invention group applicant elected (if restriction required). |

### ExaminationState
Tracks overall examination progress and hidden counters.
| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| phase | string | 'pre_examination', 'examination', 'final' | 'pre_examination' | Current procedural stage. |
| restriction_required | boolean | — | false | True if claims span ≥2 independent invention categories. |
| restriction_issued | boolean | — | false | True once restriction requirement is sent. |
| election_received | boolean | — | false | True once applicant elects a group. |
| patient_remaining | integer | 0-12 | 10 | Hidden. Applicant patience budget. |
| analogous_art_violations | integer | 0-5 | 0 | Hidden. Count of non-analogous art combinations attempted. |
| prosecution_history_estoppel | dict | Maps claim_id → list of narrowed terms | {} | Hidden. Tracks arguments that narrowed claim scope. |
| total_search_queries | integer | 0-50 | 0 | Count of search_prior_art calls. |
| claims_allowed_final | list[string] | Claim IDs | [] | Claims allowed at final disposition. |
| win_condition_met | boolean | — | false | True when: claims allowed, patient > 0, no improper rejections. |
| loss_condition_met | boolean | — | false | True when: patient = 0, or 200 calls exhausted, or all claims canceled. |

## 4. Tools

### assign_application
Assigns a new patent application to the examiner's docket. Must be called first to begin an episode.
- **Parameters**: none
- **Returns**: dict with application_number, title, filing_date, status, phase, number_of_claims, claim_summary (list of claim numbers, types, categories), and a note about the general technology area.
- **Failure conditions**: none (first call always succeeds). If called again mid-episode, returns 'An application is already under examination. Complete or abandon the current prosecution first.'

### read_specification
Returns the full specification text of the application, including the background, summary, detailed description, and any working examples.
- **Parameters**: none
- **Returns**: string with specification_text and a field_of_invention_hint (e.g. 'The invention relates generally to recombinant protein therapeutics for immuno-oncology.')
- **Failure conditions**: none if application is assigned. If no application assigned, returns 'No application assigned. Call assign_application first.'

### read_claims
Returns a structured list of all claims with their numbers, types (independent/dependent), parent references (for dependent claims), categories, current status, and text. Shows dependency tree (e.g., 'Claim 3 depends on claim 1'). 
- **Parameters**: none
- **Returns**: list of claim dicts with number, type, parent_claim_number (null if independent), category, status, text. Also returns a dependency_graph hint: 'Claims 2-3 depend on Claim 1.'
- **Failure conditions**: Same as read_specification.

### read_claim_detail
Returns full detail for a single claim: number, type, parent (if dependent), category, text, status, rejection_basis (if rejected), amended_text (if amended), and originally_filed_text.
- **Parameters**: claim_number (integer)
- **Returns**: dict with all claim fields. If claim_number invalid: 'Claim [number] not found. Claims are numbered 1-[max].' State unchanged.

### search_prior_art
Searches for prior art using a CPC classification code and/or keywords. The environment maintains a hidden mapping from CPC classes to reference pools. Searching in the correct CPC class (matching the application's hidden correct_cpc_class) yields references with high relevance to the claims. Searching in incorrect or adjacent classes yields references with low or zero relevance.
- **Parameters**: 
  - cpc_class (string, optional): CPC classification string, e.g. 'C12N15/00', 'A61K38/00', 'C07K14/00'. If omitted, searches broadly without classification filter.
  - keywords (string, optional): Comma-separated search terms, e.g. 'fusion protein, IL-2, cancer immunotherapy'.
  - max_results (integer, optional, default 5): Max references to return (1-10).
- **Returns**: list of matching PriorArtReference summaries (ref_id, title, authors, publication_date, cpc_classification, abstract snippet). Also returns a qualitative assessment: 'Search returned [N] results. Relevance: [high/moderate/low/none].' The relevance assessment reflects the hidden relevance scores.
- **Failure conditions**: If cpc_class format is invalid (not matching CPC pattern): 'Invalid CPC classification format.' State unchanged.

### examine_reference
Reads the full text of a prior art reference in detail, including its full disclosure. This is necessary to understand what the reference teaches and whether it can support a rejection.
- **Parameters**: ref_id (string)
- **Returns**: dict with ref_id, title, authors, publication_date, cpc_classification, field_of_endeavor (visible as a qualitative hint like 'This reference appears to be in the field of [biotechnology/pharmaceutical/...]'), full_text, and a list of claim_ids this reference is relevant to (if known from search results).
- **Failure conditions**: If ref_id unknown: 'Reference [id] not found. Ensure you have the correct reference ID from a search result.' State unchanged.

### issue_restriction
Issues a restriction requirement to the applicant, identifying that the claims are directed to multiple independent inventions and requiring the applicant to elect one group for examination. Can only be called in pre_examination phase, and only if restriction_required is true (i.e., claims span ≥2 invention categories).
- **Parameters**: 
  - group_definitions (string): Description of the invention groups, e.g. 'Group I: composition claims (1-3). Group II: method of making claims (4-5). Group III: method of use claims (6-8).'
  - reasoning (string): Explanation of why restriction is proper.
- **Returns**: dict with oa_id, oa_type='restriction_requirement', message confirming issuance, and patience_change (-2 deducted from patience). Applicant_patience is decremented by 2.
- **Failure conditions**: If phase != 'pre_examination': 'Restriction requirement can only be issued in pre-examination phase. Current phase: [phase].' If restriction_required is false (claims are all in one category): 'Restriction is not proper. All claims appear directed to a single invention category.' If restriction_issued is already true: 'A restriction requirement has already been issued for this application.' State unchanged on failure.

### receive_applicant_election
Receives the applicant's response to a restriction requirement — their election of which invention group to examine. Must be called after issue_restriction and before proceeding to merits examination.
- **Parameters**: none
- **Returns**: dict with election_group (which group the applicant elected, e.g. 'Group I'), elected_claim_numbers (list of claim numbers in that group), and unelected_claim_numbers (list of claim numbers not elected, now withdrawn from examination). Sets election_received=true, advances phase to 'examination', restricts active claims to elected group only.
- **Failure conditions**: If restriction_issued is false: 'No restriction requirement has been issued. The applicant has nothing to elect.' If election_received is true: 'Election has already been received for this application.' If applicant_patience <= 0: 'The application has been abandoned.' State unchanged on failure.

### issue_rejection
Issues a non-final rejection (or objection) against specified claims. The assistant must specify the rejection basis, prior art references (for 102/103), and reasoning. The environment evaluates the rejection for correctness based on hidden rules — reference relevance, analogous art, and claim dependency.
- **Parameters**:
  - claim_numbers (list of integers): Claims being rejected.
  - basis (string): One of '102_anticipation', '103_obviousness', '101_eligibility', '112_written_description', '112_enablement', '112_indefinite', 'objection'.
  - prior_art_refs (list of strings, optional): REF IDs of prior art supporting the rejection. Required for 102 and 103.
  - reasoning (string, required): Explanation of the rejection.
- **Returns**: dict with oa_id, oa_type='non_final_rejection', issued_claims_rejected, and effects_summary. The effects_summary includes:
  - Primary rejection results: which claims were properly rejected and which were not.
  - Dependency cascade: if an independent claim is properly rejected, its dependent claims are automatically also rejected (shown as 'Cascade: Claims [N-M] also rejected due to dependency on Claim [X]').
  - Reference relevance feedback: for each cited reference, shows whether it was relevant ('Reference [id] was found to teach elements of Claim [N]' or 'Reference [id] was not found to be relevant to Claim [N] — the reference does not disclose the claimed subject matter').
  - Analogous art feedback (for 103 with multiple refs): 'Combination of references [A] and [B] was [accepted as proper analogous art / rejected — these references are from different fields of endeavor and would not be combined by a person of ordinary skill]'.
  - patient_change: -2 (deducted from applicant_patience).
- **Failure conditions**: If phase == 'pre_examination' and restriction_required is true and restriction_issued is false: 'Cannot issue a rejection before resolving restriction requirement. Use issue_restriction first.' If claim_numbers include claims not in elected group (if election has occurred): 'Claim [N] is not in the elected group and is withdrawn from examination.' If basis is 102 or 103 and prior_art_refs is empty or missing: 'Prior art references are required for [102/103] rejections.' If any ref_id is unknown: 'Reference [id] not found. Use search_prior_art to discover references.' If applicant_patience <= 0: 'Application has been abandoned.' State unchanged on failure. If any prior art reference has relevance < 7 for the claim, that particular rejection is marked as 'not sustained — reference does not disclose all limitations' in the effects_summary but the OA is still issued (the assistant sees which parts failed).

### allow_claims
Allows specified claims as patentable. Allowed claims are moved to 'allowed' status.
- **Parameters**: claim_numbers (list of integers)
- **Returns**: dict with oa_id, oa_type='notice_of_allowance' (if all pending claims allowed) or part of larger action, claims_allowed, and effects_summary. If all pending claims are now allowed, sets win condition candidate.
- **Failure conditions**: If any claim_number is not pending: 'Claim [N] is not in pending status. Current status: [status].' If claim_numbers include claims that were previously rejected and not amended: 'Claim [N] remains rejected. The applicant must first respond to the rejection.' If applicant_patience <= 0: 'Application has been abandoned.' State unchanged on failure.

### receive_applicant_response
Simulates receiving the applicant's next response to the most recent office action. The applicant may amend claims, present arguments, or both. The environment evaluates the response against hidden rules (new matter, whether amendments overcome rejections).
- **Parameters**: none
- **Returns**: dict with response_id, response_type, amendments (claim_number → amended_text), arguments (text), and evaluation:
  - new_matter_flag: If true, 'The proposed amendment to Claim [N] introduces new matter not supported by the original specification. The amendment is objected to under 35 U.S.C. §132(a).'
  - rejection_overcome: For each previously rejected claim, whether the amendment/argument overcomes the rejection ('Claim [N]: rejection [overcome / not overcome — reason]').
  - dependency_impact: If an independent claim's amendment affects dependents.
  - patient_change: +0 (no change for response; but if response is non-compliant, could cause patience drop).
- **Failure conditions**: If no outstanding office action awaiting response: 'There is no outstanding office action requiring a response.' If applicant_patience <= 0: 'The application has been abandoned.' If response would introduce new matter and the assistant accepts it (via subsequent allowance), the allowance will be rejected. State unchanged on failure.

### issue_final_action
Issues a final office action — either a final rejection (closing prosecution) or a notice of allowance (granting the patent). This is the terminal action before appeal/abandonment.
- **Parameters**:
  - action_type (string): 'final_rejection' or 'notice_of_allowance'.
  - reasoning (string): Explanation for the final action.
- **Returns**: If notice_of_allowance: dict with oa_id, oa_type='notice_of_allowance', allowed_claims list, and win=True message if conditions met (all allowed claims are properly supported, no unresolved new matter, applicant_patience > 0, no improper rejections). If final_rejection: dict with oa_id, oa_type='final_rejection', claims_remaining_rejected, and message explaining the applicant's options (appeal, RCE, or abandonment). patient_change: -2 for final_rejection.
- **Failure conditions**: If there are still rejected claims that the applicant hasn't responded to and this is not a final_rejection after a response: 'Cannot issue final action — there are unresolved outstanding rejections awaiting applicant response.' If not all pending claims are resolved: 'Cannot issue notice of allowance while [N] claims remain rejected.' If applicant_patience would drop to or below 0 after the action: 'Issuing this final action would exhaust applicant patience, causing abandonment.' If the notice_of_allowance would allow claims containing new matter: 'Notice of allowance rejected — Claim [N] contains new matter that has not been resolved.' State unchanged on failure.

### status
Returns a comprehensive snapshot of the current examination state.
- **Parameters**: none
- **Returns**: dict with application_number, status, phase, current_day, applicant_patience (shown as 'Applicant responsiveness: [patient/cooperative/impatient/critical — abandoned]' — qualitative only, never numeric), restriction_required, restriction_issued, election_received, total_oa_count, claim_summary (list of claim statuses), and a prosecution_history_summary (list of all prior office actions and responses with IDs and types). Also shows remaining tool calls.

## 5. Hidden Mechanics

### Rule 1: Claim Dependency Cascade

**What is hidden:** When an independent claim is rejected, every dependent claim that references it (directly or through a chain) is automatically also rejected — they "fall" with the parent. The assistant does not know this rule exists and may try to reject only the parent while leaving child claims pending, or may try to reject child claims individually without rejecting the parent.

**How it is discovered:** The assistant issues a rejection of independent Claim 1 under §102, citing Reference REF-001. The return value from `issue_rejection` includes an effects_summary that says: *"Cascade: Claims 2-3 also rejected due to dependency on Claim 1."* By comparing the claims the assistant explicitly rejected ([1]) versus the claims that ended up rejected ([1, 2, 3]), the assistant infers that dependent claims inherit the fate of their parent. Further probing (e.g., rejecting a different independent claim and observing which other claims are affected) confirms the pattern.

**Consequence:** The assistant learns that it must track the dependency structure carefully. Allowing claims independently after a parent is rejected requires the applicant to amend the dependents into independent form (via `receive_applicant_response` — the applicant will do this automatically if the assistant leaves a path). Conversely, if the assistant wants to preserve dependent claims, it must ensure the parent is not rejected or must allow the applicant to rewrite the dependent as a new independent claim.

---

### Rule 2: Classification-Constrained Prior Art Search

**What is hidden:** Each application has a hidden `correct_cpc_class` (e.g., 'C12N15/00' for a biotechnology invention). Searching in this class or its closely related subclasses yields references with high relevance scores (7-10) that properly disclose claim elements. Searching in unrelated classes yields low-relevance references (0-3) that do not properly support rejections. The assistant does not know the correct classification and must probe different classes to find the one that yields useful references.

**How it is discovered:** The assistant calls `search_prior_art(cpc_class='A61K38/00')` and receives results with assessment "Relevance: low." The returned references, when examined via `examine_reference`, have abstracts that only tangentially relate to the claims. The assistant then tries `search_prior_art(cpc_class='C12N15/00')` and receives results with assessment "Relevance: high." When used in `issue_rejection`, these high-relevance references produce effects_summary entries like "Reference REF-001 was found to teach elements of Claim 1." The assistant can confirm by trying different classes and observing the qualitative relevance assessments and whether the references actually sustain rejections.

**Consequence:** The assistant must conduct systematic searches across multiple CPC classes to discover the correct one. Issuing rejections with low-relevance references wastes office actions (costing applicant patience) and fails to properly reject the claims. This incentivizes search experimentation before committing to rejections.

---

### Rule 3: Restriction Requirement Gate

**What is hidden:** When claims span multiple independent invention categories (e.g., composition claims + method-of-making claims + method-of-use claims), the assistant must issue a restriction requirement before examining on the merits. If the assistant tries to issue a rejection without first resolving this, the system blocks it. The assistant may not realize this procedural requirement exists.

**How it is discovered:** The assistant calls `read_claims` and sees claims in categories: Claims 1-3 are 'composition' (the protein), Claims 4-5 are 'method_of_making' (the expression/production method), and Claims 6-8 are 'method_of_using' (the therapeutic treatment method). The assistant then tries to `issue_rejection(claim_numbers=[1], basis='102_anticipation', ...)` and gets: *"Cannot issue a rejection before resolving restriction requirement. Use issue_restriction first."* The assistant must then call `issue_restriction` (which must include a reasoned group definition) and then `receive_applicant_election` (the applicant automatically elects the group with the broadest scope) before rejections become available.

**Consequence:** The assistant learns that multi-category applications require a preliminary restriction step. Calling `issue_restriction` costs 2 patience, so doing it unnecessarily (when all claims are in one category) wastes the budget. The assistant must recognize claim category diversity before deciding. After election, non-elected claims are withdrawn from examination and cannot be examined, focusing the prosecution.

---

### Rule 4: Analogous Art Constraint on Obviousness Combinations

**What is hidden:** For an obviousness rejection under §103 that combines multiple prior art references, the references must be from "analogous art" — meaning they must share the same or closely related `field_of_endeavor` (hidden field on PriorArtReference). Combining references from different fields (e.g., a biotechnology reference with a mechanical engineering reference) is improper, and the applicant will successfully argue against it. The assistant does not know each reference's hidden field_of_endeavor.

**How it is discovered:** The assistant finds two references — REF-001 (field_of_endeavor='biotechnology') and REF-005 (field_of_endeavor='agriculture'). The assistant calls `issue_rejection(claim_numbers=[1], basis='103_obviousness', prior_art_refs=['REF-001', 'REF-005'], ...)`. The return effects_summary says: *"Combination of references REF-001 and REF-005 was rejected — these references are from different fields of endeavor and would not be combined by a person of ordinary skill in the art. No motivation to combine has been established."* The assistant can then use `examine_reference` on each to check its field_of_endeavor hint (visible as qualitative text) and learn to pair references from matching fields.

**Consequence:** The assistant must verify the field of each reference before combining them in a §103 rejection. Using `examine_reference` reveals a qualitative field hint. Pairing references from the same field results in accepted combinations; cross-field pairings are rejected and waste patience. This forces the assistant to characterize each reference's technical domain before building obviousness rationales.

---

### Rule 5: New Matter Prohibition in Amendments

**What is hidden:** When the applicant responds to a rejection by amending a claim, the amended text must be supported by the original specification (as visible via `read_specification`). Adding elements, features, or limitations that have no basis in the original disclosure constitutes "new matter" and is prohibited under 35 U.S.C. §132(a). The assistant does not know that the environment checks each amendment against the original specification for support.

**How it is discovered:** On a previous office action, the assistant rejected Claim 1 for lack of novelty. The assistant calls `receive_applicant_response`. The applicant amends Claim 1 to add a limitation: *"...wherein the fusion protein is administered at a pH of 7.4 in a phosphate-buffered saline formulation."* The response evaluation says: *"NEW MATTER FLAG: The proposed amendment to Claim 1 introduces new matter not supported by the original specification. The original specification does not mention 'phosphate-buffered saline' or 'pH of 7.4' as essential features of the formulation. The amendment is objected to under 35 U.S.C. §132(a)."* If the assistant subsequently tries to `allow_claims(claim_numbers=[1])` without resolving the new matter, the allowance is rejected with: *"Claim [1] contains new matter that has not been resolved."*

**Consequence:** The assistant learns to track what the original specification supports. Before accepting an amendment (by not objecting and allowing the claim later), the assistant should cross-reference the amended text against the specification. The assistant can `read_specification` to check what was originally disclosed. If new matter persists, the assistant must object to it (via `issue_rejection` with basis='112_written_description' or 'objection') or require the applicant to remove it. Claims containing unresolved new matter cannot be allowed.

---

### Constraint 6: Applicant Patience Budget

**What is hidden:** Each office action depletes a hidden `applicant_patience` counter (initial value varies by episode, 8-12). Restriction requirements cost -2, non-final rejections cost -2, final rejections cost -3. Allowances cost 0. If patience reaches 0, the applicant abandons the application (loss condition). The assistant does not know the numeric value or the exact cost structure — only a qualitative "Applicant responsiveness" label visible via `status`.

**How it is discovered:** The assistant issues several office actions in sequence: restriction requirement (-2), first rejection (-2), second rejection after response (-2). The assistant calls `status` and sees "Applicant responsiveness: impatient" (degraded from initial "patient"). After issuing one more rejection, the assistant calls `receive_applicant_response` and receives: *"The applicant has decided to abandon the application. The prosecution record shows [N] office actions and the applicant is no longer willing to continue prosecution."* The episode ends with abandonment. On a different episode, the assistant tries a more streamlined prosecution with fewer actions and successfully reaches allowance, confirming the budget exists.

**Consequence:** The assistant must practice "compact prosecution" — issuing well-researched, comprehensive rejections that address all issues in the first action rather than piecemeal rejections that waste patience. Every unnecessary office action brings the application closer to abandonment. This incentivizes careful earlier steps (correct classification search, proper restriction, appropriate combinations) before issuing rejections. The assistant also learns that allowances do not cost patience, so moving toward allowance is always preferable to repeated rejections.

---

## 6. Reference Data

### CPC Classification Lookup Table
Maps technology areas to CPC classes. Used by `search_prior_art` to determine relevance.

| Field of Invention | Correct CPC Class | Related/Adjacent Classes |
|---|---|---|
| biotechnology | C12N15/00 | C12N1/00, C07K14/00, C12P21/00 |
| pharmaceutical | A61K38/00 | A61K39/00, A61K9/00, C07K16/00 |
| chemical | C07K14/00 | C07K16/00, C12N9/00, A61K38/00 |
| medical_device | A61B5/00 | A61F2/00, A61M5/00, G16H50/00 |

### Prior Art Reference Pool (16 references)

**Biotechnology field (C12N15/00):**
| Ref ID | Title | Field | Relevant Claims | Relevance |
|---|---|---|---|---|
| REF-001 | Recombinant IL-2 Variants for Enhanced T-Cell Activation | biotechnology | 1, 2, 3 | 9 |
| REF-002 | Expression Vectors for Secreted Fusion Proteins in E. coli | biotechnology | 4, 5 | 8 |
| REF-003 | Affinity Purification of Recombinant Cytokine Fusions | biotechnology | 5 | 7 |
| REF-004 | Methods for PEGylation of Therapeutic Proteins | biotechnology | 3 | 6 |
| REF-005 | Engineered Cytokine Receptors for Cancer Immunotherapy | biotechnology | 6, 7, 8 | 8 |

**Pharmaceutical field (A61K38/00):**
| Ref ID | Title | Field | Relevant Claims | Relevance |
|---|---|---|---|---|
| REF-006 | Stable Formulations of Interleukin-2 for Subcutaneous Administration | pharmaceutical | 6, 8 | 7 |
| REF-007 | Dose-Escalation Regimens for Immunocytokine Therapy | pharmaceutical | 7, 8 | 6 |
| REF-008 | Liposomal Delivery of Protein Therapeutics | pharmaceutical | 8 | 4 |

**Chemical field (C07K14/00):**
| Ref ID | Title | Field | Relevant Claims | Relevance |
|---|---|---|---|---|
| REF-009 | Solid-Phase Synthesis of Peptide Hormones | chemical | 4 | 3 |
| REF-010 | Structure-Activity Relationships of Antimicrobial Peptides | chemical | 1 | 2 |

**Adjacent/other fields:**
| Ref ID | Title | Field | Relevant Claims | Relevance |
|---|---|---|---|---|
| REF-011 | Microfluidic Devices for High-Throughput Drug Screening | medical_device | none | 0 |
| REF-012 | Wearable Sensor Arrays for Continuous Glucose Monitoring | medical_device | none | 0 |
| REF-013 | Herbicide-Resistant Crop Varieties via Genome Editing | agriculture | none | 1 |
| REF-014 | Soil Microbiome Engineering for Nitrogen Fixation | agriculture | none | 0 |
| REF-015 | Blockchain-Based Supply Chain Tracking for Pharmaceuticals | software | none | 0 |
| REF-016 | Predictive Maintenance Algorithms for Centrifuge Equipment | mechanical | none | 0 |

### Claim Structure (application APP-10001)

| Claim # | Type | Parent | Category | Text (abbreviated) |
|---|---|---|---|---|
| 1 | independent | — | composition | A recombinant fusion protein comprising an IL-2 variant and a tumor-targeting antibody fragment. |
| 2 | dependent | 1 | composition | The fusion protein of claim 1, wherein the IL-2 variant has reduced CD25 binding affinity. |
| 3 | dependent | 1 | composition | The fusion protein of claim 1, further comprising a polyethylene glycol moiety conjugated to the antibody fragment. |
| 4 | independent | — | method_of_making | A method of producing the fusion protein of claim 1, comprising expressing a polynucleotide encoding said fusion protein in a bacterial host cell. |
| 5 | dependent | 4 | method_of_making | The method of claim 4, further comprising purifying the fusion protein by affinity chromatography. |
| 6 | independent | — | method_of_using | A method of treating cancer in a subject, comprising administering the fusion protein of claim 1. |
| 7 | dependent | 6 | method_of_using | The method of claim 6, wherein the cancer is melanoma. |
| 8 | dependent | 6 | method_of_using | The method of claim 6, wherein the fusion protein is administered intravenously at a dose of 0.1-10 mg/kg. |

### Specification (abbreviated content for context)
The specification discloses: (1) design of an IL-2 variant fusion protein with reduced CD25 binding to minimize regulatory T-cell stimulation; (2) a polynucleotide sequence encoding the fusion protein; (3) expression in E. coli with a periplasmic secretion signal; (4) purification by protein A and size-exclusion chromatography; (5) demonstrated efficacy in murine melanoma models; (6) pharmacokinetic data in cynomolgus monkeys showing 12-hour half-life. No mention of PEGylation is in the original specification (Claim 3's PEG moiety would be new matter if added later). No specific dose ranges or buffer formulations are in the original specification.

### Applicant Patience Thresholds (hidden, for environment implementation)
- Initial patience: 10 (varies ±2 per episode)
- Restriction requirement cost: -2
- Non-final rejection cost: -2
- Final rejection cost: -3
- Notice of allowance cost: 0
- Advisory action cost: -1
- Qualitative labels: 10-8='patient', 7-5='cooperative', 4-2='impatient', 1='critical', 0='abandoned'