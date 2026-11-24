## 1. Direction

**PatronBook** — the Wickham Theater's patron services household record for the 2026 summer–fall season. It fills the gap the BoxOffice ecosystem leaves open on both sides of its workflow: nobody yet owns *who may be contacted on which channel* (so CampaignDesk has no audience facts to rest a snapshot on) and *who may exchange without a fee* (so TicketWindow has no entitlement to cite when a moved performance forces exchange-or-refund decisions).

## 2. Overview

One signed-in operator — the patron services coordinator at The Wickham Theater, Fairhaven, Connecticut — maintains patron **households**, their per-channel **contact destinations**, **marketing consent** per channel, **opt-outs** and staff-set **do-not-contact flags**, the household's **season subscription** (package and tier), and a versioned **exchange entitlement**. Two connected workflows use it: (a) the marketing coordinator's campaign audience — a read that returns, per household, whether it is contactable on each channel plus the exact record versions that fact rests on, so CampaignDesk can name those versions in its segment snapshot and still account for every suppressed recipient; (b) the box office's post-move disposition — a read of the ordering household's exchange entitlement that decides free-of-charge exchange versus fee-bearing exchange, and whose version the box office records as the entitlement it relied on.

**Source basis and limitation.** The business pattern is grounded in professional arts-ticketing CRM practice: Tessitura Network's *Tessitura CRM* / *TNEW Web API* documentation (constituent records; constituent **contact permissions** such as Do Not Email / Do Not Call / Do Not Mail; channel-scoped **marketing consent** with source and effective dates; series **subscriptions** with package and price-type tiers; **exchange** rules with exchange fees and exchange privileges attached to package/price type) and, as secondary corroboration, Spektrix's developer documentation (customer records with contact preferences and membership benefits). US federal rules supply the hard constraints: CAN-SPAM (15 U.S.C. §7701; 16 CFR 316.5) requires a functioning unsubscribe mechanism honoured within 10 business days for commercial email, and the TCPA (47 U.S.C. §227; 47 CFR 64.1200(a)(2)) requires prior express written consent for autodialled marketing texts. **This run had no web access, so no endpoint path, parameter name or JSON response schema was verified against a live vendor reference.** Treat every field name below as a business fact, not a vendor wire name; Draft owns local names, envelopes, pagination and errors.

**Scope exclusions (once):** no orders, seats, payments, refunds, sends or delivery results (TicketWindow, HouseAccounts, CampaignDesk); no performance dates or public listing copy (StageCalendar, Playbill); no ticket-level seat inventory; no member-by-member consent split (the household is the consent subject — a simulator scope decision, see §5); no counts of exchanges already used (PatronBook holds no orders, so entitlement states *whether a fee applies*, never an allowance balance).

## 3. Entities

**Household** — the patron unit of record and the key every other member cites (TicketWindow as "the ordering household"). Fields: `household_reference` (PatronBook-issued, stable), `display_name`, `primary_contact_name`, postal address (line1/line2/city/state/postal_code/country, US default), `household_status` ∈ {ACTIVE, INACTIVE, CLOSED, MERGED} plus `merged_into_household_reference` when MERGED, `record_version` (increments on each correction so a read can cite the household version too), `created_at`, `updated_at`, `notes`. Closed/inactive/merged households are never contactable; a merged reference redirects to the survivor.

**HouseholdContactChannel** — one destination per channel per household: `channel_code` ∈ {EMAIL, SMS, PHONE, POST}, `recipient_name` (who in the household receives it), `destination` (email address; E.164 mobile; phone; postal block), `is_primary`, `status` ∈ {ACTIVE, RETIRED}, `channel_version`, `supersedes_channel_version`, `recorded_at`. Consent attaches to the *channel*, not to a typed address; correcting an address changes where a send goes and retains the prior value in the event trail. A channel with no ACTIVE destination is not contactable even with consent granted.

**MarketingConsentVersion** — the sole record of whether a household may be marketed to on one channel. Fields: `consent_version_id` (the version identity CampaignDesk names in its snapshot), `household_reference`, `channel_code`, `version` (monotonic per household+channel), `consent_status` ∈ {GRANTED, DECLINED, WITHDRAWN, CORRECTED}, `consent_source` (WEB_FORM, BOX_OFFICE, PHONE_REQUEST, PAPER_FORM, SUBSCRIPTION_RENEWAL, IMPORT), `evidence_reference` (form submission id, scanned signed form, box-office note), `consent_text_version` (which wording was accepted), `effective_at`, `recorded_at`, `recorded_by`, `supersedes_version_id`, `superseded_by_version_id`, `correction_of_version_id`, `reason_code`, `note`. Only the governing version (highest version whose `effective_at` ≤ the read instant) has effect.

**ContactRestriction** — a block on contact, in two documented flavours kept as one record type with a discriminator: `restriction_id`, `household_reference`, `restriction_type` ∈ {OPT_OUT (patron-initiated), DO_NOT_CONTACT (staff/legal-set)}, `scope` ∈ {ALL_CHANNELS} or a single `channel_code`, `reason_code`, `source`, `evidence_reference`, `stated_at` / `effective_from`, `status` ∈ {ACTIVE, WITHDRAWN, VOID}, `withdrawn_at`, `withdrawal_evidence_reference`, `recorded_by`, `note`. A restriction suppresses contact regardless of a GRANTED consent; the consent version is never overwritten to record a restriction.

**SubscriptionVersion** — the household's season subscription; the record behind "subscription standing" and the usual basis of a fee-free exchange entitlement. Fields: `subscription_reference` (stable across versions), `household_reference`, `version`, `season_code` (2026_SUMMER_FALL), `package_code`, `tier_code`, `status` ∈ {ACTIVE, LAPSED, CANCELLED, ENDED}, `started_on`, `ends_on`, `ticket_quantity` (tickets per production in the package), `renewal_of_subscription_reference`, `effective_from`, `supersedes_version_id`, `reason_code`, `recorded_at`. A household with no subscription has standing `NON_SUBSCRIBER`.

**ExchangeEntitlementVersion** — the record TicketWindow cites when deciding free versus fee-bearing exchange. Fields: `entitlement_reference` (stable per household), `household_reference`, `version`, `entitlement_code` ∈ {FREE_UNLIMITED_EXCHANGE, FEE_APPLIES_EXCHANGE, REFUND_ONLY}, `exchange_fee_applies` (boolean, derived from the code and stored explicitly so a read is unambiguous), `basis_type` ∈ {SUBSCRIPTION, SINGLE_TICKET_POLICY}, `basis_subscription_reference`, `effective_from`, `status` ∈ {CURRENT, SUPERSEDED, CORRECTED}, `supersedes_version_id`, `reason_code`, `recorded_at`. **No fee amount and no remaining-exchange count** — both are outside this environment.

**HouseholdEvent** — append-only audit row written by every consequential write and by every served handoff read: `event_id`, `household_reference`, `event_type` (CONSENT_RECORDED, CONSENT_WITHDRAWN, OPT_OUT_RECORDED, DNC_SET, DNC_CLEARED, SUBSCRIPTION_RECORDED, SUBSCRIPTION_ENDED, ENTITLEMENT_SET, ENTITLEMENT_SERVED, CONTACTABILITY_READ, HOUSEHOLD_CORRECTED…), `subject_type`/`subject_reference` (the version or restriction id), `occurred_at`, `actor`, `reason_code`, `note`, `changed_fields` with prior and new values.

## 4. Tools

Discovery and readback (all reads take an optional `as_of`, defaulting to the current instant, and refuse a future instant):

- **search_households** — by name, email, phone, `household_reference`, subscription status, `tier_code`, restriction type; must surface same-name households with different addresses/emails so the coordinator never acts on the wrong household.
- **get_household** — full readback: identity and status, channel destinations with their versions, governing consent per channel, active restrictions, current subscription version, current exchange entitlement, and the derived contactability per channel for a stated `purpose`.
- **get_reference_data** — the closed catalogs of §6, the season window, `America/New_York`, and the current instant, before any write.

Consent and suppression writes:

- **record_marketing_consent** — record or supersede consent for one household+channel with `consent_source`, `evidence_reference`, `effective_at` and `expected_current_version_id` (optimistic guard). Accepts `correction_of_version_id` to disavow a version recorded against the wrong household or wrong channel and replace it in one step; the corrected version becomes CORRECTED and stays readable. Refuses GRANTED without a source and evidence reference; refuses a channel code outside the catalog; refuses when `expected_current_version_id` no longer matches.
- **withdraw_marketing_consent** — record the patron's withdrawal for one channel or all channels with source and evidence; issues WITHDRAWN versions effective at `effective_at` (may be future-dated for "stop after the 15th").
- **record_opt_out** — patron-initiated opt-out, one channel or ALL_CHANNELS, with `reason_code` (PATRON_REQUEST, UNSUBSCRIBE_LINK, COMPLAINT), `stated_at`, `source` and `evidence_reference`; effective immediately at `stated_at` (never future).
- **withdraw_opt_out** — retire a patron opt-out when the patron rescinds it or when it was keyed against the wrong household; requires `reason_code` and `withdrawal_evidence_reference`. Withdrawing an opt-out **does not** restore consent.
- **set_do_not_contact_flag** — staff/legal flag (DECEASED, COMPLAINT, LEGAL_HOLD, DUPLICATE_RECORD, STAFF_REQUEST) for ALL_CHANNELS or one channel, with `effective_from` and note.
- **clear_do_not_contact_flag** — clear a mistaken flag; DECEASED and LEGAL_HOLD additionally require an `evidence_reference` naming the authority for clearing.

Campaign audience handoff:

- **list_contactable_households** — the read CampaignDesk's snapshot rests on. Inputs: `purpose` ∈ {MARKETING, SERVICE}, `channels` (subset of the catalog), `as_of`, optional standing/tier filters, `include_suppressed` (default true), paging. Returns an `evaluated_at`, a read reference, scope counts (total / contactable / suppressed with a per-reason breakdown), and per household: `household_reference`, `display_name`, subscription standing (`SUBSCRIBER_ACTIVE` / `SUBSCRIBER_LAPSED` / `NON_SUBSCRIBER`), `tier_code`, `subscription_reference`+version, `contactable_channels` with the destination (recipient name + address) per contactable channel, the governing `consent_version_id` per channel, and for suppressed channels the primary reason plus all reasons and the `restriction_id`s responsible. Every household in scope appears; suppression is reported, never silent.
- **get_household_contactability** — the same derivation for one household, with the full explanation and version ids; used before a follow-up send or to answer "why was this household not in the campaign".

Household maintenance:

- **create_household** — register a household with display name, primary contact, postal address and channel destinations; issues `household_reference`. Creating a household **never** grants marketing consent.
- **update_household** — correct name, address, channel destinations, or move status (INACTIVE, CLOSED, MERGED with `merged_into_household_reference`) with `expected_record_version` and a mandatory `reason_code`; prior values retained in HouseholdEvent. Merging is refused while the household has an ACTIVE subscription or a CURRENT fee-free entitlement — those must be ended first.

Subscription and exchange entitlement:

- **record_subscription** — record or supersede the household's season subscription (package, tier, status, dates, quantity, renewal link) with a reason; issues or reuses `subscription_reference`.
- **end_subscription** — end, cancel or lapse a subscription at `effective_on` with a reason **and** a mandatory `entitlement_after_end` decision (FEE_APPLIES_EXCHANGE, REFUND_ONLY, or RETAIN_UNTIL_TERM_END). The tool records the superseding entitlement version itself, so no window exists in which a subscriber entitlement rests on a dead subscription.
- **set_exchange_entitlement** — record the next entitlement version for a household (code, fee-applies, basis subscription, `effective_from` ≥ now, reason); a correction supersedes the wrong version without deleting it.
- **get_exchange_entitlement** — the TicketWindow handoff. Inputs `household_reference`, `as_of`. Returns `entitlement_reference`, version, `entitlement_code`, `exchange_fee_applies`, basis type and `basis_subscription_reference` with its current status, `effective_from`, and household status. Refuses (with the recovery path named) when the household is unknown, CLOSED, or blocked by an active DECEASED/LEGAL_HOLD flag; when no entitlement version is effective at `as_of`; and when the basis subscription is no longer ACTIVE (stale-basis refusal — see §5).

Trail:

- **list_household_events** — append-only history by household and window, so a correction, a suppression or an earlier served entitlement can be explained after the fact.

## 5. State & Rules

**Contactability derivation (both reads, one rule).** For a household, channel C and instant T: contactable iff household status is ACTIVE (not merged/closed) **and** no ACTIVE restriction covers C or ALL_CHANNELS **and** an ACTIVE destination exists for C **and** — for `purpose = MARKETING` only — the governing consent version at T is GRANTED. `purpose = SERVICE` (order confirmations, refund notices, exchange logistics) does not require marketing consent, but restrictions and destinations still apply; a COMPLAINT/DECEASED/LEGAL_HOLD flag blocks service contact too. Suppression reason codes in precedence order: HOUSEHOLD_INACTIVE, HOUSEHOLD_MERGED, DO_NOT_CONTACT, OPT_OUT, CONSENT_NOT_GRANTED, CONSENT_WITHDRAWN, CONSENT_DECLINED, MISSING_DESTINATION. *(Business rule, grounded in the channel-specific consent/opt-out practice above; the exact precedence list is a simulator choice.)*

**Version precedence.** The governing consent version is the highest version number whose `effective_at` ≤ T; a future-dated version has no effect before its `effective_at`, and the prior version keeps governing until then. CORRECTED and superseded versions never govern but stay readable. The same precedence applies to subscription and entitlement versions via `effective_from`.

**Consent evidence.** GRANTED or DECLINED consent must name a source and an evidence reference; the simulator refuses an unprovenanced consent record. *(Simulator rule; US federal law does not require affirmative consent for email, but record-keeping of who consented, how and when is standard CRM practice and is required for TCPA-covered texts.)*

**Opt-out timing.** A patron opt-out is effective at `stated_at` and suppresses the next read, which is stricter than CAN-SPAM's 10-business-day honouring window for commercial email (16 CFR 316.5) and consistent with TCPA revocation practice for texts. *(Stricter-than-law simulator choice, stated explicitly so Draft does not soften it.)*

**Restrictions outrank consent, and withdrawal is not revival.** An active opt-out or DNC flag suppresses contact while leaving the consent version untouched. `withdraw_opt_out` or `clear_do_not_contact_flag` removes the block but does **not** recreate consent: if the consent version was withdrawn or declined in the meantime, the household stays suppressed until a new consent version is recorded with fresh evidence. A still-GRANTED consent version resumes governing once the restriction is lifted. *(Simulator rule preventing silent re-subscription; matches the "opt-out is not the same as consent" separation in the source practice.)*

**Mistaken identity and mistaken reference.** Wrong-household consent or opt-out is repaired by `record_marketing_consent(correction_of_version_id=…)` or `withdraw_opt_out(reason_code=WRONG_HOUSEHOLD)`, which restores the pre-existing governing state rather than inventing a new one. A duplicate household is MERGED into a survivor; the merged reference redirects, and the survivor's own consent and entitlement facts govern — **consent does not transfer automatically**, because the merged record's consent may belong to a different person. A wrong postal/email destination is corrected through `update_household`, which keeps the prior value and does not silently re-validate consent.

**Entitlement staleness and forward-effective correction.** `end_subscription` forces an explicit post-subscription entitlement decision, so an entitlement cannot silently rest on a dead subscription; if a subscription is changed by any other path, `get_exchange_entitlement` refuses with `ENTITLEMENT_BASIS_STALE` and points at `set_exchange_entitlement`. Entitlement corrections are forward-effective (`effective_from` ≥ now): a version the box office already served and cited on a completed exchange is retained as SUPERSEDED with the citation intact, and the correction changes only exchanges not yet decided. A household blocked by an active DECEASED or LEGAL_HOLD flag serves no entitlement. *(Simulator rule; the "which entitlement it relied on" citation is what makes retroactive rewriting unacceptable.)*

**Correction never erases.** No write deletes a version, restriction or event. Corrections, withdrawals, clears and merges append; the audit trail explains a household that was in an earlier campaign read and is not in the current one.

**No future reads.** `as_of` later than the current instant is refused (`AS_OF_IN_FUTURE`); PatronBook reports records, never predictions. All instants stored UTC ISO-8601, displayed in America/New_York; the season window is 2026-07-24 to 2026-11-15 local. Opening time is 2026-07-20T14:00:00+00:00.

**One operator, no second permission system.** The signed-in patron services coordinator performs all writes; the campaign audience read and the entitlement read are ordinary reads served in the same session, not a second caller identity. No caller-supplied claim overrides a recorded restriction or a predecessor event.

## 6. Reference Data

Needed by every write and by the derivation; seeded, closed, and returned by `get_reference_data`.

| Catalog | Representative entries | Used by |
|---|---|---|
| `channel_code` (with `campaign_channel` flag, destination format) | EMAIL (campaign), SMS (campaign), PHONE, POST | consent, restrictions, contactability |
| `consent_status` | GRANTED, DECLINED, WITHDRAWN, CORRECTED | consent writes/reads |
| `consent_source` | WEB_FORM, BOX_OFFICE, PHONE_REQUEST, PAPER_FORM, SUBSCRIPTION_RENEWAL, IMPORT | consent evidence |
| `restriction_type` / `reason_code` | OPT_OUT: PATRON_REQUEST, UNSUBSCRIBE_LINK, COMPLAINT, WRONG_HOUSEHOLD · DO_NOT_CONTACT: DECEASED, COMPLAINT, LEGAL_HOLD, DUPLICATE_RECORD, STAFF_REQUEST | restriction writes |
| `package_code` | FULL_SEASON_6PLAY, MAINSTAGE_4PLAY, STUDIO_3PLAY, FLEX_PASS | subscriptions |
| `tier_code` (with `exchange_benefit`) | BENEFACTOR (FREE_UNLIMITED_EXCHANGE), PREMIUM (FREE_UNLIMITED_EXCHANGE), STANDARD (FREE_UNLIMITED_EXCHANGE), BASIC (FEE_APPLIES_EXCHANGE) | subscriptions, entitlement defaults |
| `entitlement_code` | FREE_UNLIMITED_EXCHANGE, FEE_APPLIES_EXCHANGE, REFUND_ONLY | entitlement writes/reads |
| `season_code` | 2026_SUMMER_FALL (2026-07-24 → 2026-11-15, America/New_York) | subscriptions, reads |

**Prerequisite households (illustrative seed, not a fixture database):** a full-season PREMIUM subscriber with EMAIL consent GRANTED (BOX_OFFICE, March 2026) and a CURRENT FREE_UNLIMITED_EXCHANGE entitlement; a MAINSTAGE_4PLAY STANDARD subscriber whose EMAIL consent was WITHDRAWN in June and who carries an ACTIVE EMAIL opt-out; a NON_SUBSCRIBER household with EMAIL consent GRANTED and FEE_APPLIES_EXCHANGE; a household with an ACTIVE ALL_CHANNELS DO_NOT_CONTACT flag; and a household whose EMAIL consent is GRANTED but whose email destination was retired — the MISSING_DESTINATION case. Every seeded household needs a CURRENT entitlement version, otherwise the box-office read has no answer. **Arrival path for new facts:** households, consents, restrictions and subscriptions are created only through the tools above; nothing arrives by webhook, import or another member's push. **Peer-owned records:** none — all records in this environment are PatronBook's own; TicketWindow and CampaignDesk hold only the `household_reference`, the consent version ids and the entitlement version id.

## 7. Response Examples

**No verified source response shape exists for this run.** The Tessitura/TNEW and Spektrix references describe the *concepts* (constituent, contact permission, marketing consent, subscription package/price type, exchange fee and privilege) but this offline run could not confirm any endpoint path, parameter or JSON body, and no vendor example should be reproduced here. Draft therefore owns all local envelopes, ids, paging and error JSON.

The only response contracts that matter across members are these two reads; their essential fields are established above and must be present whatever the envelope:

- **Campaign audience read** — `evaluated_at`, scope counts including a suppressed-by-reason breakdown, and per household `household_reference`, standing/tier, contactable channels with destination, the governing `consent_version_id` per channel, and suppression reasons with the responsible restriction ids. This is what CampaignDesk stores as "the PatronBook versions it rests on".
- **Exchange entitlement read** — `entitlement_reference`, version, `entitlement_code`, `exchange_fee_applies`, basis type plus basis subscription status, `effective_from`, household status. Refusals must be distinguishable at least for: household unknown, household closed, household blocked (DECEASED/LEGAL_HOLD), no effective entitlement, and stale entitlement basis — each with the recovery tool named.