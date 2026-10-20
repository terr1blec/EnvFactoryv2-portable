# 1. **Direction**

A single BLM field-office rangeland-management specialist's public-lands livestock-grazing administration desk over one federal grazing district, reproducing the Taylor Grazing Act (43 U.S.C. §§ 315–316o), 43 CFR Part 4100 (Grazing Administration), the Public Rangelands Improvement Act grazing-fee formula, and BLM grazing-permit and billing form conventions (Forms 4120-1 permit, 4120-3a authorized bill). It administers allotments, base properties, grazing permits and leases, per-allotment AUM allocations and seasons, annual grazing-use and fee billing, grazing-fee payment, non-use, transfer of grazing preference, 10-year renewal, cancellation, and compliance. This fills the livestock/forage gap in the resource domain, which today covers water rights (WaterRightsDesk), mineral claims (MiningClaimsDesk), and oil & gas leases (FederalOnshoreOilGasLeaseDesk) but no range/livestock program — a genuinely distinct, self-contained public-lands natural-resource compliance system. All counterparties (permittees, co-permittees, base-property owners, the state office) are records in desk state, so every workflow completes with this environment alone.

# 2. **Overview**

The operator is the authorized officer running one grazing district's system of record for federal livestock grazing. Grazing starts at the **GrazingAllotment** (a fenced management unit with an AUM carrying capacity and a defined season) and the **BaseProperty** (the private/state ranchland that qualifies a rancher to graze public land). The active record is the **GrazingPermit**, which carries one or more **PermitAuthorization** lines tying a livestock class, a head count, and a number of Animal Unit Months (AUMs) to a specific allotment over a season. Each grazing year the officer records **AnnualGrazingUse**, applies the current statutory fee per AUM by the PRIA formula (`$1.23 × (FVI + CI) / 2`), issues the annual fee bill, and records **payment** of the grazing fee. When natural conditions preclude full use, the officer grants **NonuseAuthorization** that reduces the billed AUMs. Grazing preference may be conveyed to a successor ranch via **PreferenceTransfer** (effective at the end of a grazing year); permits renew on their term via **RenewalRecord**; and noncomplying permits are addressed through **TerminationRecord** with an opportunity to cure. A derived **Deadline** inventory and a compliance gate surface every statutory clock against FieldOfficeProfile.today. The design reproduces the real BLM range file (permit serial, allotment, AUM, base property, season-of-use) and its annual grazing-fee billing cycle.

# 3. **Entities**

*(Authoritative sources: 43 CFR Part 4100 terms — allotment, grazing permit/lease, base property, grazing preference/AUM, season of use; BLM Form 4120-1 permit; BLM Form 4120-3a bill.)*

- **FieldOfficeProfile** *(singleton identity + clock)* — field_office_id (str, pk), office_code (str, e.g. "CO-020"), office_name (str), state_code (str "CO"), district (str), authorized_officer (str), today (date, simulated), fee_years (array of {fee_year, base_usd, fvi, ci, fee_rate_per_aum_usd}), policy_windows (dict of named windows in days).

- **GrazingAllotment** *(reference management unit)* — allotment_id (str, pk), allotment_number (str, e.g. "1001"), name, total_acres (int), fed_acres (int), carrying_capacity_aum (numeric, the sustainable AUM count), season_start (month-day), season_end (month-day), land_status (enum federal/state/private/mixed), stipulations (list[str]), nepa_complete (bool), status (enum active/vacant/unavailable).

- **Party** *(in-state counterparty)* — party_id (str, pk), legal_name, party_type (enum permittee/co_permittee/base_owner/grantee/state_office), mailing_address, state, county, phone, email, active (bool).

- **BaseProperty** *(qualifying ranchland)* — base_property_id (str, pk), owner_id (ref Party), legal_description, state, county, total_acres (int), land_type (enum private/state/private_and_state), public_land_percent (numeric 0-100), verification_date (date), active (bool).

- **GrazingPermit** *(root aggregate, the unit of authorization)* — permit_id (str, pk), permit_number (str serial, e.g. "0100451"), permittee_id (ref Party), base_property_id (ref), permit_type (enum permit/lease), issue_date, effective_date, term_years (int, default 10), expiration_date, preference_aum (numeric), status (enum pending/active/expired/renewed/cancelled/suspended), reason (str?).

- **PermitAuthorization** *(per-allotment line)* — authorization_id (str, pk), permit_id (ref), allotment_id (ref), livestock_class (ref table), head_count (int), aum_per_head (numeric, from class), season_start, season_end, authorized_aum (computed = head_count × aum_per_head), status (enum authorized/reduced).

- **AnnualGrazingUse** *(annual billing per permit per grazing year)* — use_id (str, pk), permit_id (ref), grazing_year (int), authorized_aum (numeric), nonuse_aum (numeric, default 0), billed_aum (numeric, = authorized − nonuse), fee_rate_per_aum_usd (numeric, default current), gross_fee_usd (numeric, = billed_aum × rate), bill_number (str, e.g. "GB-2025-0100451-01"), bill_date, due_date (bill_date + 30 days), paid_date, receipt_number (str?), status (enum pending/billed/paid/overdue/waived).

- **NonuseAuthorization** *(temporary natural-condition relief)* — nonuse_id (str, pk), permit_id (ref), grazing_year, allotment_id (ref), reason (enum drought/fire/insect_infestation/severe_winter/other_natural), request_date, requested_from, requested_to, aum_reduced (numeric), status (enum requested/approved/denied), decision_date, decision_note.

- **PreferenceTransfer** *(conveyance of grazing preference)* — transfer_id (str, pk), permit_id (ref), grantor_id (ref Party), grantee_id (ref Party), basis (enum purchase/inheritance/lease/other), filing_date, effective_grazing_year, status (enum filed/approved/denied), approval_date, new_permittee_id (ref Party).

- **RenewalRecord** *(10-year renewal)* — renewal_id (str, pk), permit_id (ref), prior_expiration_date, term_start, term_end, renewal_type (enum full/partial), status (enum initiated/nepa_done/offered/accepted/issued), issued_date.

- **TerminationRecord** *(cancellation/suspension)* — termination_id (str, pk), permit_id (ref), reason (enum nonpayment/noncompliance/expiration/requested_by_permittee/violation), notice_date, cure_deadline, termination_date, status (enum noticed/cancelled/suspended/reinstated), reinstatement_note.

- **Deadline** *(derived, never stored)* — deadline_id, category, subject_type, subject_id, obligation, regulation, basis_date, due_date, days_remaining, status (enum due/overdue/upcoming), consequence.

- **ReferenceTable** — code/id, description, attributes, is_terminal.

# 4. **Tools** (24; ceiling 30)

*A few core workflows with real lifecycles dominate; thin getters and the source CRUD matrix are omitted. Fetchers that only rediscover an id are kept only where they advance a workflow.*

1. **get_office_profile** — read singleton today, fee_years, policy_windows. (params none) → FieldOfficeProfile.
2. **get_reference_data** — validated enums/constants. params: table, query?, limit? → rows.
3. **list_allotments** — discover allotment_ids. params: status?, state?, name_query?, limit? → list.
4. **get_allotment** — read carrying_capacity, season, status. params: allotment_id → allotment.
5. **list_base_properties** — discover base_property_ids. params: owner_id?, active?, limit? → list.
6. **get_base_property** — read a base property. params: base_property_id → base property.
7. **create_base_property** — create qualifying ranchland. params: owner_id, legal_description, state, county, total_acres, land_type, public_land_percent → base_property_id.
8. **list_permits** — discover permit_ids. params: status?, permittee_id?, expiring_before?, limit? → list.
9. **get_permit** — read full permit aggregate w/ authorizations, billings, nonuse, transfers. params: permit_id → permit.
10. **create_permit** — open a new pending permit; validates permittee holds base property and allotment season. params: permittee_id, base_property_id, permit_type, effective_date, term_years? → permit (status pending).
11. **add_permit_authorization** — attach an allotment authorization line; authorizes all active allotment AUM capacity within season. params: permit_id, allotment_id, livestock_class, head_count, season_start, season_end → authorization (authorized_aum computed).
12. **activate_permit** — issue the permit; sets effective/expiration (eff + 10yr) and status active; rolls preference_aum. params: permit_id, issue_date → permit (status active).
13. **record_annual_grazing_use** — finalize a grazing year's use and open billing. params: permit_id, grazing_year, billed_aum? → AnnualGrazingUse (status billed) w/ bill_number, bill_date, due_date.
14. **compute_grazing_fee** — apply the PRIA formula rate for the fee year and compute gross. params: use_id → {fee_year, fee_rate_per_aum_usd, billed_aum, gross_fee_usd}.
15. **list_billings** — discover outstanding bills. params: status?, grazing_year?, due_before?, limit? → list.
16. **get_billing** — read one bill. params: use_id → AnnualGrazingUse.
17. **pay_grazing_fee** — record fee payment; marks paid and posts receipt. params: use_id, payment_amount, paid_date → bill (status paid/overdue→paid).
18. **request_nonuse** — file natural-condition non-use relief. params: permit_id, grazing_year, allotment_id, reason, requested_from, requested_to → NonuseAuthorization (requested).
19. **decide_nonuse** — approve/deny; on approve reduce billed AUMs for the year. params: nonuse_id, outcome (approved/denied), decision_note → nonuse + updated use.
20. **file_preference_transfer** — file conveyance of preference to a grantee effective at year end. params: permit_id, grantor_id, grantee_id, basis, effective_grazing_year → PreferenceTransfer (filed).
21. **decide_preference_transfer** — approve/deny the transfer; on approve set new permittee. params: transfer_id, outcome, approval_date → transfer.
22. **renew_permit** — run the renewal path (initiate → NEPA → offer → accept → issue). params: permit_id, term_start?, renewal_type → RenewalRecord (issued) + updated expiration.
23. **terminate_permit** — notice noncompliance, set cure deadline, then cancel/suspend. params: permit_id, reason, notice_date, action (notice/cancel/suspend/reinstate) → TerminationRecord.
24. **list_deadlines** — derived dated-obligation inventory. params: category?, subject_id?, horizon_days?, include_overdue? → deadlines.
25. **check_compliance** — audit sweep; reports violations/warnings w/ citation & remedy. params: permit_id?, as_of? → compliance report.

*Excluded as redundant/peripheral:* a per-line `update_permit_authorization` (amendment handled via renew/terminate paths), manual bill re-issue, generic `update_permit`/`delete_permit`, thin `list_payments` (receipts are columns), and a `get_compliance_summary` (a column on check_compliance).

# 5. **State & Rules**

- **AUM standard** — 1 AUM = forage for one mature cow/calf pair for one month (~780 lb of air-dry forage). Other classes convert via reference factors (sheep/goats 0.2, horse 1.0, bull 1.2, bison 1.0, elk 0.8).
- **Permit lifecycle** — pending → active (issue) → expiring → renewed | cancelled. A permit may be suspended and reinstated. Cancellation is effective at the end of the grazing year.
- **Billing lifecycle** — pending → billed (record_annual_grazing_use) → paid | overdue. Bill is due 30 days after bill_date; overdue at due_date + 1.
- **Grazing-fee formula** — for a fee year (effective Federal fiscal year beginning Oct 1), `fee_rate = round(1.23 × (FVI + CI) / 2, 2)` where 1.23 is the 1966 base, FVI the Forage Value Index, CI the Combined Index (PRIA formula). `gross_fee = billed_aum × fee_rate`.
- **Non-use** — must be requested before/within the affected use period; granted only for natural conditions (drought, fire, insect infestation, severe winter). Approved non-use reduces billed_aum_s; no fee on non-use AUMs.
- **Preference transfer** — filed by end of the current grazing year; effective at the end of that grazing year; the grantee assumes the preference and its obligations (new_permittee_id set on approval).
- **Renewal** — a permit term is up to 10 years; renewal requires the NEPA gate (nepa_done) before offer; acceptance issues a new term effective at the prior expiration.
- **Termination** — nonpayment/noncompliance triggers a notice with an opportunity to cure (cure_deadline); failure to cure cancels. Some violations suspend first.
- All obligations derive from FieldOfficeProfile.today; the billing/use/fee/non-use/transfer/termination clocks flow from the grazing year and fee year.

# 6. **Reference Data** (entries each table)

- **livestock_classes**: cow_calf_pair 1.0, bull 1.2, horse 1.0, sheep 0.2, goat 0.2, bison 1.0, elk 0.8.
- **land_statuses**: federal, state, private, federal_state, federal_private, mixed.
- **permit_types**: permit, lease.
- **permit_statuses**: pending, active, expired, renewed, cancelled, suspended.
- **nonuse_reasons**: drought, fire, insect_infestation, severe_winter, other_natural.
- **violation_codes**: NV-1 grazing fee nonpayment; NV-2 unauthorized grazing; NV-3 overuse of AUMs; NV-4 failure to comply with terms & conditions; NV-5 failure to maintain range facilities.
- **fee_years** (formula-consistent): fee_year 2023 {base 1.23, fvi 108, ci 111, rate 1.35}, 2024 {fvi 111, ci 107, rate 1.34}, 2025 {fvi 116, ci 115, rate 1.42}. (Each reproduces `round(1.23×(fvi+ci)/2,2)`.)

# 7. **Response Examples** (in the desk's own BLM-convention JSON)

- **Success — get_permit**: `{"permit_id":"prm-...","permit_number":"0100451","permittee_id":"pty-010","permit_type":"permit","status":"active","effective_date":"2025-03-01","expiration_date":"2035-02-28","term_years":10,"preference_aum":642.0,"authorizations":[{"authorization_id":"ath-...","allotment_id":"alt-1001","allotment_number":"1001","livestock_class":"cow_calf_pair","head_count":200,"aum_per_head":1.0,"season_start":"05-01","season_end":"10-31","authorized_aum":200.0,"status":"authorized"}],"latest_use":{"grazing_year":2025,"billed_aum":200.0,"gross_fee_usd":284.00,"bill_number":"GB-2025-0100451-01","bill_date":"2025-06-01","due_date":"2025-07-01","status":"billed"}}`
- **List envelope — list_billings**: `{"data":[{"use_id":"use-...","permit_number":"0100451","grazing_year":2025,"billed_aum":200.0,"gross_fee_usd":284.00,"due_date":"2025-07-01","status":"billed"}],"meta":{"limit":20,"offset":0,"total":1}}`
- **Error envelope**: `{"error":{"code":"CONFLICT","message":"Permit 0100451 is already active; renew or terminate the current term before issuing another.","details":[{"field":"effective_date","reason":"overlaps active term"}]}}`
- **compute_grazing_fee**: `{"use_id":"use-...","fee_year":2025,"fee_rate_per_aum_usd":1.42,"billed_aum":200.0,"gross_fee_usd":284.00}`