# LicenceLedger — Commercial Broadcasting Licence & Venue Media Pass Management (Ireland)

## 1. Direction
**LicenceLedger** simulates management of commercial-premises broadcasting entitlements in the Republic of Ireland: the **RTÉ TV Licence** (collected by An Post under the Broadcasting Act 2009) and the **GAA+ Commercial Premises Pass** (seasonal venue streaming licence), plus the regulatory compliance file (notices, statutory declarations, inspector records, IMRO/PPI music licence) that a venue must keep in order. It fills the gap of **regulatory/media compliance** — nothing in the existing catalogue covers broadcast licensing, pass/entitlement expiry tracking, or inspection/enforcement workflows (closest analogues are TravelGuard's policy lifecycle and DocketPro's deadline/compliance machinery, neither of which models a statutory licensing regime).

## 2. Overview
The agent acts as compliance manager for a commercial venue (pub, hotel, restaurant, etc.) operated by a Business. The environment's clock advances in day-ticks; each premises must hold a **TV Licence** (one per premises, €160/year, first licence valid to the end of the 11th month after issue, renewals valid 12 months and backdated to the old expiry) and, if it screens GAA content, a **GAA+ Commercial Premises Pass** (seasonal, **non-auto-renewing**, €300 incl. VAT, covering ~40 exclusive Championship games in Ireland / 180+ overseas). The core loop is: **renewal checks** (when is each entitlement due, what authentication/documentation is needed), **validity & expiry tracking** (both the licence and the pass), and **compliance documentation** (keep a complete, current dossier of certificates, notices, declarations, inspection records and the optional IMRO/PPI Dual Music Licence). Hidden mechanics include the 11-month first-licence quirk, late-renewal backdating that silently covers gaps, the annual PIN rotation that blocks online renewal without the current notice, the two-reminder + fixed-penalty enforcement ladder, inspection probability rising when lapsed or after declarations, and the seasonal non-renewal of the GAA+ pass. Success = full compliance (no prosecution, all entitlements valid, dossier complete) at the target date.

## 3. Entities
All timestamps ISO 8601; all monetary values EUR (€) unless stated. Sources for every field: An Post tvlicence.ie (renewal logon, FAQ, payment methods), Citizens Information "TV licences", S.I. No. 404/2006 Television Licences Regulations, Broadcasting Act 2009 Part 9 (ss. 140–153), gaaplus.ie (pass-v + help-centre "Commercial Pass Explained", "Can I screen GAA+ in my pub?"), gaa.ie/hoganstand 2026 pricing, IMRO/PPI Dual Music Licence tariff PVFI.

### 3.1 Business
Purpose: the legal entity that owns/operates the venues (needed because enforcement and VAT reclaim operate at company level).
- `business_id` — string, auto-generated prefix `bus_`. Immutable.
- `name` — string, 1–200 chars, unique. Registered legal name. (Source: An Post licence form requires "Name in full" — S.I. 404/2006 Schedule.)
- `cro_number` — string, Companies Registration Office number, format e.g. `123456`. Immutable.
- `vat_number` — string, nullable. Irish VAT format `IE1234567X`. When present, `is_vat_registered` on premises is implied true and GAA+ pass VAT is reclaimable. (Source: GAA+ "if you are a VAT-registered business you can claim back the VAT" — help.gaaplus.ie.)
- `registered_address` — string, 1–300 chars.
- `contact_email`, `contact_phone` — string, contact details.
- `created_at` — ISO timestamp.

### 3.2 Premises
Purpose: a single commercial address. **One TV licence covers all TV sets at one premises; each separate premises needs its own licence.** (Source: Citizens Information "Business premises"; An Post FAQ "one TV Licence covers all TV sets at a single premises".)
- `premises_id` — string, prefix `pre_`. Immutable.
- `business_id` — FK to Business.
- `name` — string, venue trading name (e.g., "The Copper Kettle").
- `premises_type` — enum: `PUB_BAR`, `HOTEL`, `RESTAURANT`, `GUESTHOUSE_BB`, `GYM_LEISURE`, `RETAIL`, `OFFICE`, `SPORTS_SOCIAL_CLUB`, `CARE_FACILITY`. Default `PUB_BAR`. Drives IMRO/PPI tariff applicability and inspection frequency.
- `address_line1`, `address_line2`, `city` — strings.
- `eircode` — string, 7-char Eircode (e.g., `D01 F5P2`). Unique. (Source: An Post records use Eircode; Minister Martin on database reform — TheJournal.ie.)
- `is_vat_registered` — boolean, default false. Enables VAT reclaim on GAA+ pass.
- `has_tv_equipment` — boolean, default true. If false, premises may file a Statutory Declaration (no TV). (Source: Citizens Information "If you receive a TV licence notice but do not have a TV… fill out Statutory Declaration Form".)
- `status` — enum `OPERATIONAL`, `CLOSED`. Default `OPERATIONAL`. Closed premises cannot hold/acquire entitlements.
- `notes` — string, max 2000.

### 3.3 TvLicence
Purpose: the RTÉ/An Post television licence for one premises. Reproduces the licence document in S.I. 404/2006 Schedule ("Television Licence… Issued by An Post on behalf of the Minister for Communications") plus the modern online record (17-digit reference + 5-digit PIN). (Sources: S.I. 404/2006 Schedule; tvlicence.ie Renewal Log On "Please enter your 17 digit TV Reference Number and 5 digit PIN as printed on your Renewal Notice".)
- `licence_id` — string, prefix `tvl_`. Immutable.
- `reference_number` — string, exactly **17 digits**, unique, auto-generated (e.g., `40001234567890123`). This is the "TV reference number". (Source: Citizens Information "Your TV licence number (or TV reference number) is a 17 digit number shown on your renewal notice".)
- `premises_id` — FK to Premises. One active licence per premises.
- `holder_name` — string, 1–100 chars, the licence holder ("Name in full").
- `holder_address` — string, the licensed "specified place" (S.I. 404/2006 reg 3(1): licence to keep a TV set "in a specified place in the State").
- `issue_date` — ISO date.
- `expiry_date` — ISO date. First licence: **end of the 11th month after the month of issue** (issued mid-April → expires 31 March next year). Renewal: 12 months from expiry of previous licence. (Source: Citizens Information; S.I. 404/2006 reg 8.)
- `status` — enum: `ACTIVE`, `LAPSED`, `EXPIRED`, `REVOKED`, `TRANSFERRED`. Default `ACTIVE`. (See §5 state machine.)
- `is_first_licence` — boolean. True when not granted by way of renewal.
- `is_renewal` — boolean. True when granted within 1 month before or 12 months after expiry of the previous licence for same holder & same place (S.I. 404/2006 reg 8(3)).
- `previous_licence_id` — FK to the licence this renews, nullable.
- `payment_method` — enum `POST_OFFICE`, `ONLINE`, `PHONE`, `DIRECT_DEBIT`, `STAMPS`. (Source: Citizens Information purchase/renewal channels.)
- `fee_paid_eur` — float, default **160.00**. "A TV licence costs €160 a year for both homes and businesses." (Source: Citizens Information; tvlicence.ie.)
- `direct_debit_active` — boolean, default false. Direct debit allows monthly/quarterly/half-yearly/yearly instalments; missed instalment is a licence condition breach (S.I. 404/2006 reg 12(e)).
- `pin` — string, exactly **5 digits**, regenerated **every year**; printed on the current renewal notice. Required for online renewal/transfer. "You will get a new PIN each year." (Source: Citizens Information; tvlicence.ie.)
- `last_notice_issued_at` — ISO timestamp of most recent An Post notice, nullable.
- `created_at`, `updated_at` — timestamps.

### 3.4 RenewalNotice
Purpose: An Post enforcement correspondence. Reproduces the notice sequence: renewal reminder → first reminder → second reminder → fixed penalty notice → prosecution notice. (Sources: Citizens Information "If you don't pay your TV licence"; Broadcasting Act 2009 ss. 148–149; legalblog.ie "a fixed payment notice shall not be served… unless at least two reminder notices have issued and a period of 28 days has elapsed since the first notification, and… 28 days since the second"; FPN "during the period of 21 days… make a payment".)
- `notice_id` — string, prefix `ntc_`.
- `licence_id` — FK to TvLicence.
- `premises_id` — FK to Premises.
- `notice_type` — enum `RENEWAL_REMINDER`, `FIRST_REMINDER`, `SECOND_REMINDER`, `FIXED_PENALTY_NOTICE`, `PROSECUTION_NOTICE`.
- `issue_date` — ISO date.
- `response_deadline` — ISO date (21 days after a FIXED_PENALTY_NOTICE).
- `amount_due_eur` — float, 0 for reminders; for FIXED_PENALTY_NOTICE = one-third of the licence fee = **€53.33**, capped at one-third of the maximum fine. (Source: legalblog.ie "The appropriate amount is an amount being one-third of the amount of the television licence or… not more than one-third of the amount of that fine".)
- `status` — enum `ISSUED`, `PAID`, `RESPONDED`, `IGNORED`, `LAPSED`.
- `response_date` — nullable.
- `notes` — string.

### 3.5 InspectionEvent
Purpose: record of an An Post inspector visit. (Sources: Broadcasting Act 2009 ss. 145–146 (officers of the agent; entry at reasonable times; request to produce licence); legalblog.ie.)
- `inspection_id` — string, prefix `ins_`.
- `premises_id` — FK.
- `licence_id` — FK, nullable (no licence on record).
- `inspection_date` — ISO date.
- `outcome` — enum `LICENCE_PRODUCED`, `NO_LICENCE_FOUND`, `DECLARATION_VERIFIED`, `NO_TV_FOUND`, `UNABLE_TO_ACCESS`.
- `notes` — string, max 1000.
- `created_at` — timestamp.

### 3.6 StatutoryDeclaration
Purpose: the no-TV/no-receiving-equipment declaration. (Sources: Citizens Information Statutory Declaration Form; Broadcasting Act 2009 s.147; legalblog.ie: notice requires a sworn declaration within 21 days; failure → presumption of TV set with no licence.)
- `declaration_id` — string, prefix `dec_`.
- `premises_id` — FK.
- `notice_id` — FK, nullable (self-initiated).
- `declaration_type` — enum `NO_TV_HELD`, `NO_SIGNAL_RECEIVING_EQUIPMENT`.
- `submitted_date` — ISO date.
- `response_deadline` — ISO date (21 days from the initiating notice).
- `status` — enum `PENDING_VERIFICATION`, `VERIFIED`, `REJECTED`, `OVERDUE`.
- `verified_date` — nullable.
- `notes` — string.

### 3.7 GaaPass
Purpose: the GAA+ **Commercial Pass** for screening GAA+ content at a venue. (Sources: gaaplus.ie/fixture/pass-v; help.gaaplus.ie "Commercial Pass Explained"; gaa.ie "A GAA club pass is priced at €150 and commercial premises pass at €300"; thesun.ie.)
- `pass_id` — string, prefix `gps_`.
- `premises_id` — FK.
- `season` — string, e.g. `Championship 2026`. Unique per premises per season.
- `territory` — enum `IE`, `GB`, `ROW`, `US_CA`. IE: ~40 exclusive Championship games; overseas (incl. GB): 180+ live games/yr; **GB: All-Ireland Finals and Semi-Finals not available on GAA+** (free-to-air via BBC); US/CA: must purchase via Premium Sports. (Source: gaaplus.ie pass-v.)
- `purchase_date` — ISO date.
- `season_start` — ISO date, first exclusive match day of the season (Championship 2026: 11 April 2026, London v Mayo — gaa.ie/hoganstand).
- `season_end` — ISO date, end of inter-county season (31 July 2026).
- `price_eur` — float, **300.00** (commercial premises pass; VAT included at local rate). (Sources: gaa.ie; thesun.ie; gaaplus.ie "Pricing displayed includes VAT".)
- `vat_amount` — float; reclaimable if the premises' business is VAT-registered.
- `status` — enum `ACTIVE`, `EXPIRED`, `VOID`. **Does not auto-renew**; "Your pass will need to be renewed ahead of the next inter-county season. It will not auto-renew." (Source: gaaplus.ie pass-v.)
- `screens` — integer, default 1. "Multi-game and multi-screen options supported" (gaaplus.ie); >1 screens requires supplier arrangement via help@gaaplus.ie.
- `confirmation_ref` — string, auto-generated.
- `purchase_channel` — enum `GAA_PLUS_DIRECT`, `PREMIUM_SPORTS`. (Source: help.gaaplus.ie — outside North America purchase direct under 'SUBSCRIBE'; US/Canada via Premium Sports.)
- `notes` — string.

### 3.8 MusicLicence (optional compliance item)
Purpose: the IMRO/PPI **Dual Music Licence** covering public performance of copyright music (composition rights via IMRO, sound-recording rights via PPI under s.38 Copyright and Related Rights Act 2000). Included because venue broadcast compliance (e.g., TV audio in the bar) is enforced alongside music licensing, and hotel/bar tariffs are standardised. (Sources: IMRO "Dual Music Licence" docs; IMRO Tariff PVFI; imro.ie/music-users.)
- `licence_id` — string, prefix `mus_`.
- `premises_id` — FK.
- `tariff_code` — enum `PVFI`, `PLVA`, `HRNPD`, `J`, `HLC`, `RS`, `SP`, `MH` (see Reference Data).
- `licence_year` — integer (e.g., 2026).
- `annual_royalty_eur` — float; per tariff (PVFI composite 2017 ≈ €361.81, CPI-adjusted; venue-specific).
- `status` — enum `ACTIVE`, `LAPSED`, `EXPIRED`.
- `renewal_due_date` — ISO date (annual).
- `notes` — string.

### 3.9 ComplianceDocument
Purpose: the **regulatory compliance documentation** file per premises — every piece of paper the venue must hold/produce. (Sources: S.I. 404/2006 Schedule licence form; Citizens Information; GAA+ pass confirmation; IMRO contract.)
- `document_id` — string, prefix `doc_`.
- `premises_id` — FK.
- `document_type` — enum `TV_LICENCE_CERTIFICATE`, `RENEWAL_NOTICE`, `FIXED_PENALTY_NOTICE`, `STATUTORY_DECLARATION`, `INSPECTION_REPORT`, `GAA_PASS_CONFIRMATION`, `MUSIC_LICENCE_CONTRACT`, `VAT_RECLAIM_FORM`, `CORRESPONDENCE`, `COMPLIANCE_REPORT`.
- `title` — string, 1–200 chars.
- `doc_ref` — string, nullable (e.g., licence reference number).
- `issue_date` — ISO date.
- `status` — enum `CURRENT`, `SUPERSEDED`, `ARCHIVED`.
- `file_name` — string, must end in `.pdf`/`.jpg`/`.png`.
- `created_at` — timestamp.

## 4. Tools
All tools are synchronous; errors returned as structured error strings. Time advances only via `advance_time` (deterministic, documented per tick).

1. **register_business** — creates a Business. Params: `name`, `cro_number`, `vat_number?`, `registered_address`, `contact_email`, `contact_phone`. Validates CRO format and VAT format `IE\d{7}\w`. Returns Business. Errors: `NAME_TAKEN`, `INVALID_CRO`, `INVALID_VAT`.

2. **create_premises** — creates a Premises for a Business. Params: `business_id`, `name`, `premises_type`, `address_line1`, `address_line2?`, `city`, `eircode`, `is_vat_registered?`, `has_tv_equipment?`. Eircode must be unique and 7-char. Returns Premises. Errors: `BUSINESS_NOT_FOUND`, `INVALID_EIRCODE`, `DUPLICATE_EIRCODE`.

3. **purchase_tv_licence** — first-time licence for a premises. Params: `premises_id`, `holder_name`, `payment_method` (default `POST_OFFICE`), `payment_date` (default today). Validates: premises exists, operational, `has_tv_equipment=true`, no ACTIVE licence already. Creates TvLicence: 17-digit `reference_number`, 5-digit `pin`, fee €160, `is_first_licence=true`, expiry = **end of the 11th month after the month of issue**. Generates `TV_LICENCE_CERTIFICATE` document. Returns full TvLicence. Errors: `PREMISES_NOT_FOUND`, `PREMISES_CLOSED`, `NO_TV_EQUIPMENT`, `LICENCE_ALREADY_ACTIVE`, `INVALID_PAYMENT_METHOD`.

4. **get_tv_licence** — by `reference_number`. Returns full record incl. PIN only if caller supplies `holder_name` match. Errors: `LICENCE_NOT_FOUND`.

5. **list_tv_licences** — params: `premises_id?`, `status?`, `page?`, `per_page?`. Read-only list.

6. **check_tv_licence_renewal** — the **renewal check**. Params: `reference_number`. Computes and returns: current status, `expiry_date`, `days_to_expiry`, `renewal_window_open` (within 1 month before expiry **or 12 months after**), `renewal_fee_eur` (€160), `effective_start_date` (the later of expiry date and grant date per S.I. 404/2006 reg 8(2); late renewals **backdate to expiry**), `effective_end_date` (expiry + 12 months), `auth_required` (`PIN` needed for ONLINE/phone channels — the **current year's** PIN), `available_channels` (`POST_OFFICE` always; `ONLINE`/`PHONE` only if current PIN supplied), `enforcement_stage` (none/first/second/fixed-penalty/prosecution), `notices_issued`. Errors: `LICENCE_NOT_FOUND`. (Sources: S.I. 404/2006 reg 8; Citizens Information renewal + "valid from the date the old licence expires… even if you paid later".)

7. **renew_tv_licence** — renews an existing licence. Params: `reference_number`, `pin?`, `payment_method`, `payment_date`. Validates: within renewal window (1 month before → 12 months after expiry) else `OUTSIDE_RENEWAL_WINDOW` (must purchase a fresh first licence instead); if channel is ONLINE/PHONE, `pin` must equal the **current** PIN else `INVALID_PIN` (a new PIN is issued each year — Citizens Information). Creates successor licence: `is_renewal=true`, `previous_licence_id` set, `expiry_date = previous expiry + 12 months`, effective start = previous expiry date (backdated even if paid late); **if paid after a FIXED_PENALTY_NOTICE was issued, paying + producing evidence of the licence clears the offence** (Broadcasting Act 2009 s.149; legalblog). New PIN generated. Old licence status → `EXPIRED`. Returns new TvLicence. Errors: `LICENCE_NOT_FOUND`, `OUTSIDE_RENEWAL_WINDOW`, `INVALID_PIN`, `INVALID_PAYMENT_METHOD`, `LICENCE_ALREADY_RENEWED`.

8. **transfer_tv_licence** — change of premises address. Params: `reference_number`, `pin?`, `new_eircode`, `new_address`, `evidence` (e.g., utility bill/bank statement ref). Records transfer; records update completes **10 working days later** (Citizens Information: "updated on the TV licence database within 10 working days"). During the window the licence still resolves to the old address — an inspection at the new address during the window will fail to find it. Returns `TransferReceipt` with `effective_date`. Errors: `LICENCE_NOT_FOUND`, `INVALID_PIN`, `MISSING_EVIDENCE`, `ADDRESS_SAME`.

9. **file_statutory_declaration** — premises with no TV. Params: `premises_id`, `declaration_type`, `notice_id?`. Creates StatutoryDeclaration with 21-day deadline from initiating notice (Broadcasting Act 2009 s.147; legalblog). If filed, `has_tv_equipment` may be set false; inspection risk drops; an inspector may still verify. Errors: `PREMISES_NOT_FOUND`, `ACTIVE_TV_LICENCE`, `NO_INITIATING_NOTICE`.

10. **list_notices** — params: `premises_id?`, `licence_id?`, `status?`. Returns RenewalNotice list, oldest first.

11. **respond_to_fixed_penalty** — params: `notice_id`, `action` (`PAY` | `SUBMIT_DECLARATION` | `RENEW`). `PAY`: pays €53.33 fixed penalty **and requires evidence of a current licence** (renewal) else prosecution may still proceed; `SUBMIT_DECLARATION`: files declaration (only if no TV); `RENEW`: performs renewal and marks notice paid. Must be within 21-day window else `NOTICE_LAPSED`. Errors: `NOTICE_NOT_FOUND`, `NOTICE_LAPSED`, `WRONG_NOTICE_TYPE`, `NO_LICENCE_EVIDENCE`.

12. **list_inspections** — params: `premises_id`. Read-only list of InspectionEvent.

13. **purchase_gaa_pass** — Commercial Pass for a season. Params: `premises_id`, `season` (e.g., `Championship 2026`), `territory` (default `IE`), `screens` (default 1), `purchase_date`. Validates: no existing ACTIVE pass for same season; if `territory=US_CA` → `purchase_channel=PREMIUM_SPORTS` (premiumsports.tv) else `GAA_PLUS_DIRECT`; screens >1 requires `supplier_approved=true` (multi-screen via help@gaaplus.ie) else `MULTI_SCREEN_NOT_APPROVED`. Price €300 incl. VAT. Sets `season_start`/`season_end` from Reference Data. **Does not auto-renew.** Generates `GAA_PASS_CONFIRMATION` document. Errors: `PREMISES_NOT_FOUND`, `PASS_ALREADY_ACTIVE`, `UNKNOWN_SEASON`, `MULTI_SCREEN_NOT_APPROVED`.

14. **get_gaa_pass / list_gaa_passes** — pass detail / list by `premises_id`, `season?`, `status?`.

15. **check_gaa_pass_validity** — the **pass validity check**. Params: `pass_id`, `date` (default today). Returns `{ valid: bool, reason, season, season_start, season_end, days_remaining, auto_renews: false, screening_allowed: bool }`. `valid=false` when status≠ACTIVE or date outside [season_start, season_end] or pass not yet purchased for that season — i.e., a venue screening GAA+ on a Championship date with an expired/absent pass is in breach ("You are only permitted to screen GAA+ in a pub or other commercial outlets if you hold a Commercial Pass" — help.gaaplus.ie). Errors: `PASS_NOT_FOUND`.

16. **renew_gaa_pass** — alias for purchasing the next season's pass; validates the new season exists and no overlap/duplicate. Errors: `SEASON_ALREADY_COVERED`, `UNKNOWN_SEASON`.

17. **submit_vat_reclaim** — params: `pass_id`. Only if owning Business `vat_number` present (premises `is_vat_registered`). Returns `VATReclaim { pass_id, season, vat_amount, status: SUBMITTED }`; generates `VAT_RECLAIM_FORM` doc. Errors: `NOT_VAT_REGISTERED`, `PASS_NOT_FOUND`, `ALREADY_RECLAIMED`. (Source: gaaplus.ie "you may be eligible to reclaim the VAT charged".)

18. **purchase_music_licence** — optional IMRO/PPI Dual Music Licence. Params: `premises_id`, `tariff_code`, `licence_year`. Computes `annual_royalty_eur` from tariff table (venue-type dependent; PVFI composite base ≈ €361.81/yr, CPI-adjusted). Errors: `PREMISES_NOT_FOUND`, `TARIFF_INAPPLICABLE` (e.g., PVFI only for bars/lounges not forming part of a hotel/disco/restaurant — IMRO Tariff PVFI §1), `LICENCE_EXISTS`.

19. **upload_compliance_document / list_compliance_documents** — add/query ComplianceDocument per premises. `file_name` must end `.pdf/.jpg/.jpeg/.png/.doc/.docx`.

20. **get_compliance_dossier** — the **regulatory compliance documentation** deliverable. Params: `premises_id`. Returns `ComplianceReport`: all entitlements (TvLicence, GaaPass, MusicLicence) with status/expiry; enforcement state (notices, inspections, declarations); document checklist (which required doc types are CURRENT vs missing); and overall `compliance_status` (`COMPLIANT` | `AT_RISK` | `NON_COMPLIANT`), `risk_level` (0–100), `gaps[]`. COMPLIANT requires: valid ACTIVE TvLicence (or verified declaration), GAA+ pass ACTIVE if the venue screens GAA (or explicit `screens_gaa=false`), music licence current if music played, no outstanding notices/prosecutions, all required docs CURRENT. Errors: `PREMISES_NOT_FOUND`.

21. **advance_time** — params: `days` (1–90). Advances the clock; emits events: renewal reminders at 30 days before expiry (`RENEWAL_REMINDER`); if lapsed: `FIRST_REMINDER` immediately, `SECOND_REMINDER` after 28 days, `FIXED_PENALTY_NOTICE` after a further 28 days (only if ≥2 reminders and ≥28 days each — legalblog), then `PROSECUTION_NOTICE` after the 21-day FPN window if unpaid; probabilistic `InspectionEvent` (baseline ~2%/day when ACTIVE, ~12%/day when LAPSED, ~20%/day after a declaration awaiting verification); GAA+ season rollover (passes auto-EXPIRED at season_end; new season's calendar becomes available). Returns `{ date, events[] }`.

## 5. State & Rules
**TvLicence lifecycle** (Sources: S.I. 404/2006 reg 8; Broadcasting Act 2009 ss. 140–153; Citizens Information):
- `NOT_HELD → ACTIVE` via `purchase_tv_licence`.
- `ACTIVE → LAPSED` automatically on `expiry_date + 1 day` if no renewal within the window.
- `ACTIVE/LAPSED → EXPIRED` when superseded by a renewal (or by a fresh first licence).
- `ACTIVE → REVOKED` if a licence condition is breached (e.g., direct-debit instalment missed — S.I. 404/2006 reg 12(e) & reg 13). No refund on revocation (reg 13(3)).
- `ACTIVE → TRANSFERRED` after address transfer completes.

**First-licence validity**: issued in month M, valid until the **end of the 11th month after M** (issue mid-April → 31 March next year). (Citizens Information.)

**Renewal window & backdating**: a licence is "by way of renewal" if same holder, same place, granted within **1 month before or 12 months after** the previous expiry (S.I. 404/2006 reg 8(3)). A renewal in force from the later of (old expiry, grant date) and runs **one year from the old expiry** (reg 8(2)) — so late renewal backdates coverage and there is no gap, **provided** renewal happens within the window; this is a hidden rule the agent should discover by comparing `effective_start_date` vs `payment_date`. (Citizens Information example: expired 31 Jan 2022, paid 1 Mar 2022 → valid 1 Feb 2022–31 Jan 2023.)

**Enforcement ladder** (Broadcasting Act 2009 ss. 148–150; legalblog):
1. Expiry → `RENEWAL_REMINDER` (30 days before expiry).
2. Lapsed → `FIRST_REMINDER`; `SECOND_REMINDER` ≥28 days later; a fixed-payment notice may not be served unless ≥2 reminders and 28 days have elapsed since the first and 28 since the second.
3. `FIXED_PENALTY_NOTICE`: pay within **21 days** an amount = **one-third of the licence fee (€53.33)**, plus evidence of having obtained a valid licence; prosecution is then barred.
4. Otherwise → `PROSECUTION_NOTICE` → court; fine **€1,000 first offence / €2,000 subsequent** (Citizens Information; Broadcasting Act 2009).
5. **Presumptions** (legalblog): failure to return a served declaration within 21 days → presumed to have a TV and no licence; in a prosecution, TV found at premises → presumed in the occupier's possession.

**Inspections**: An Post officers may enter at all reasonable hours and request production of the licence (S.I. 404/2006 reg 12(a),(d); Broadcasting Act 2009 s.146). Failure to produce is an offence. Inspection probability rises when LAPSED and after declarations filed (verification of declarations is real — "This Declaration will be verified by a TV Licence Inspector in due course" — tvlicence.ie FAQ).

**One licence per premises**: separate licences for each premises, even same company (Citizens Information). One licence covers all TV sets at one premises — no per-screen surcharge under current law (the €169.50 per 15/5 screens proposal in RTÉ's An Post reform options is **not law** — rte.ie July 2024; use €160 flat).

**GAA+ Commercial Pass rules** (help.gaaplus.ie; gaaplus.ie): screening GAA+ in a pub/commercial outlet **requires** a Commercial Pass; pass is **seasonal and non-renewing** — must purchase a new pass each season; **no auto-renewal**; must be renewed **ahead of the next inter-county season**; Ireland venues get ~40 exclusive Championship games, overseas 180+; GB excludes All-Ireland Finals/Semi-Finals (BBC free-to-air); US/Canada via Premium Sports; VAT reclaimable for VAT-registered businesses; multi-screen requires supplier approval.

**Music licence**: annual renewal; tariff applicability by venue type (PVFI = bars/lounges not part of hotel/disco/restaurant — IMRO Tariff PVFI §1); missing licence while playing music = copyright infringement (Copyright and Related Rights Act 2000 s.38 equitable remuneration).

**Dossier completeness**: `get_compliance_dossier` is COMPLIANT only when every required document type is CURRENT, all entitlements valid, no outstanding notices or prosecutions.

## 6. Reference Data
**(a) Premises types** (Source: IMRO tariff scope + An Post business context): `PUB_BAR`, `HOTEL`, `RESTAURANT`, `GUESTHOUSE_BB`, `GYM_LEISURE`, `RETAIL`, `OFFICE`, `SPORTS_SOCIAL_CLUB`, `CARE_FACILITY`, `CINEMA`.

**(b) TV licence fee history** (Source: Wikipedia "Television licensing in the Republic of Ireland" fee table / SIs): 2008→ €160 (S.I. 851/2007); 2006 €158 (S.I. 404/2006); 2005 €155 (S.I. 165/2005); 2004 €152 (S.I. 720/2003); 2003 €150 (S.I. 608/2002); 2002 €107 (S.I. 396/2001); 2001 £84.50; 1996 £70 (S.I. 249/1996). Ship the current fee €160 as the operative value; the rest are context.

**(c) Payment methods** (Source: Citizens Information / tvlicence.ie): `POST_OFFICE` (cash, cheque, debit/credit, saving stamps), `ONLINE` (TV Licence Online, needs 17-digit ref + 5-digit PIN), `PHONE` (01 705 8800, credit/debit only, needs 17-digit ref), `DIRECT_DEBIT` (monthly/quarterly/half-yearly/yearly), `STAMPS` (TV licence saving stamps).

**(d) Notice types** (Source: Broadcasting Act 2009 ss. 148–149; legalblog): `RENEWAL_REMINDER`, `FIRST_REMINDER`, `SECOND_REMINDER`, `FIXED_PENALTY_NOTICE`, `PROSECUTION_NOTICE`. Timings: 30 days pre-expiry reminder; 28d, 28d between reminders; 21d FPN window.

**(e) GAA+ 2026 pricing** (Source: gaa.ie; thesun.ie; hoganstand.com): Season Pass IE €95 (2026; €79 in 2025); GAA member (Foireann) −10%; single match €15; '3for2' bundle €30; GAA Club Pass €150; **Commercial Premises Pass €300**; care facilities free (via HSE/Nursing Homes Ireland).

**(f) GAA+ Championship 2026 season calendar** (Source: hoganstand.com / gaa.ie schedule): season_start Sat 11 Apr 2026 (Connacht SFC QF London v Mayo); Sun 12 Apr (New York v Roscommon); Sat 18 Apr (Leinster SHC Offaly v Dublin; Galway v Kilkenny); Sat 25 Apr (Connacht SFC SF; Munster SFC SF Clare v Kerry); Sun 26 Apr (Munster SHC Waterford v Tipperary; Ulster SFC QF); w/c 2–3 May (Ulster SFC SF; Leinster SFC 2×SF); 9–10 May (Munster SHC; Tailteann Cup R1); 16–17 May; 23–24 May (All-Ireland SFC R1 ×3); 30–31 May (All-Ireland SFC R1 ×3); 6–7 Jun (Tailteann Cup); 13–14 Jun (All-Ireland SFC R2 ×3); 20–21 Jun (All-Ireland SFC R3 ×3); 27 Jun (All-Ireland SFC 2×QF); season_end 31 Jul 2026 (after All-Ireland finals).

**(g) Enforcement ladder** (Source: legalblog.ie; Broadcasting Act 2009 ss. 148–150): stage, trigger, deadline, consequence: (1) RENEWAL_REMINDER — 30d before expiry — none; (2) FIRST_REMINDER — day after expiry — none; (3) SECOND_REMINDER — +28d — none; (4) FIXED_PENALTY_NOTICE — +28d — pay €53.33 + licence evidence within 21d or prosecution; (5) PROSECUTION_NOTICE — +21d — fine €1,000/€2,000.

**(h) IMRO/PPI Dual Music Licence tariffs** (Source: IMRO "music-licences-by-business" + Tariff PVFI, 2017 base rates, CPI-adjusted): `PVFI` bars/lounges/cabaret (composite €361.81/yr); `PLVA` licensed vintners (LVA) bars; `HRNPD` hotels/restaurants w/o dance; `J` sports & social clubs; `HLC` leisure centres/gyms; `RS` retail shops; `SP` hair/beauty/doctors waiting rooms (small premises); `MH` music on hold.

**(i) Compliance document types** (Source: S.I. 404/2006 Schedule; tvlicence.ie; GAA+): `TV_LICENCE_CERTIFICATE`, `RENEWAL_NOTICE`, `FIXED_PENALTY_NOTICE`, `STATUTORY_DECLARATION`, `INSPECTION_REPORT`, `GAA_PASS_CONFIRMATION`, `MUSIC_LICENCE_CONTRACT`, `VAT_RECLAIM_FORM`, `CORRESPONDENCE`, `COMPLIANCE_REPORT`.

**(j) GAA+ territory rules** (Source: gaaplus.ie pass-v): `IE` 40 exclusive games, €300, direct; `GB` 180+ games but **no All-Ireland Finals/Semi-Finals** (BBC FTA), direct; `ROW` 180+ games, direct; `US_CA` via Premium Sports (premiumsports.tv).

## 7. Response Examples
**Example A — `purchase_tv_licence`** (shape reproduces the S.I. 404/2006 Schedule licence form + the 17/5 online record; Sources: S.I. 404/2006 Schedule; tvlicence.ie Renewal LogOn; Citizens Information first-licence rule):
```json
{
  "licence_id": "tvl_8f3a21",
  "reference_number": "40001234567890123",
  "pin": "48291",
  "premises_id": "pre_001",
  "holder_name": "The Copper Kettle Ltd",
  "holder_address": "12 Main Street, Kilkenny, R95 X2C4",
  "issue_date": "2026-04-15",
  "expiry_date": "2027-03-31",
  "status": "ACTIVE",
  "is_first_licence": true,
  "is_renewal": false,
  "previous_licence_id": null,
  "payment_method": "ONLINE",
  "fee_paid_eur": 160.0,
  "direct_debit_active": false,
  "created_at": "2026-04-15T09:12:00Z",
  "note": "First licence valid until the end of the 11th month after the month of issue. Issued by An Post on behalf of the Minister."
}
```

**Example B — renewal notice / `check_tv_licence_renewal`** (Sources: tvlicence.ie "Television Licence Renewal Notice" with 17-digit reference + 5-digit PIN; Citizens Information late-renewal backdating; S.I. 404/2006 reg 8):
```json
{
  "reference_number": "40001234567890123",
  "pin_required": "new PIN issued each year — printed on the current Renewal Notice",
  "status": "ACTIVE",
  "expiry_date": "2027-03-31",
  "days_to_expiry": 21,
  "renewal_window_open": true,
  "renewal_fee_eur": 160.0,
  "effective_start_date": "2027-04-01",
  "effective_end_date": "2028-03-31",
  "auth_required": { "online": "17-digit reference + 5-digit PIN", "phone": "17-digit reference", "post_office": "reminder notice barcode" },
  "enforcement_stage": "none",
  "notices_issued": []
}
```

**Example C — fixed penalty notice (`list_notices`)** (Sources: Broadcasting Act 2009 s.149; legalblog — 21-day window, one-third-of-fee amount):
```json
{
  "notice_id": "ntc_77b1",
  "licence_id": "tvl_8f3a21",
  "premises_id": "pre_001",
  "notice_type": "FIXED_PENALTY_NOTICE",
  "issue_date": "2027-06-10",
  "response_deadline": "2027-07-01",
  "amount_due_eur": 53.33,
  "status": "ISSUED",
  "note": "Pay within 21 days and provide evidence of a valid TV licence for the premises to avoid prosecution (Broadcasting Act 2009 s.149)."
}
```

**Example D — `purchase_gaa_pass`** (Sources: gaaplus.ie pass-v "A COMMERCIAL PASS INCLUDES…"; "will need to be renewed ahead of the next inter-county season. It will not auto-renew."; gaa.ie €300):
```json
{
  "pass_id": "gps_42c9",
  "premises_id": "pre_001",
  "season": "Championship 2026",
  "territory": "IE",
  "purchase_date": "2026-04-01",
  "season_start": "2026-04-11",
  "season_end": "2026-07-31",
  "price_eur": 300.0,
  "vat_amount": 57.38,
  "vat_reclaimable": true,
  "status": "ACTIVE",
  "screens": 1,
  "confirmation_ref": "GAA-CP-2026-88412",
  "purchase_channel": "GAA_PLUS_DIRECT",
  "note": "Seasonal, non-renewing pass. Includes ~40 exclusive Championship games in Ireland; screening requires a Commercial Pass. Does not auto-renew."
}
```

**Example E — `check_gaa_pass_validity` on a season rollover date** (Source: help.gaaplus.ie "you would need to purchase a new pass package each season"):
```json
{
  "pass_id": "gps_42c9",
  "date": "2027-04-11",
  "valid": false,
  "reason": "Pass covered Championship 2026 only (seasonal, non-renewing). No pass purchased for the 2027 season. Screening GAA+ at a commercial outlet without a Commercial Pass is not permitted.",
  "season": "Championship 2026",
  "season_start": "2026-04-11",
  "season_end": "2026-07-31",
  "days_remaining": 0,
  "auto_renews": false,
  "screening_allowed": false
}
```

**Example F — inspection record (`list_inspections`)** (Source: S.I. 404/2006 reg 12(a); Broadcasting Act 2009 s.146 — entry at reasonable hours, produce licence on request):
```json
{
  "inspection_id": "ins_903",
  "premises_id": "pre_001",
  "licence_id": null,
  "inspection_date": "2027-08-02",
  "outcome": "NO_LICENCE_FOUND",
  "notes": "Officer attended during opening hours; licence for premises could not be produced. First reminder notice to follow.",
  "created_at": "2027-08-02T14:30:00Z"
}
```

**Example G — `get_compliance_dossier` (summary)** (Sources: aggregated from all above; required-doc checklist derived from S.I. 404/2006 Schedule + tvlicence.ie forms + GAA+ confirmation):
```json
{
  "premises_id": "pre_001",
  "generated_at": "2027-08-02T15:00:00Z",
  "compliance_status": "NON_COMPLIANT",
  "risk_level": 87,
  "entitlements": {
    "tv_licence": { "status": "LAPSED", "expiry_date": "2027-03-31", "renewal_window_open": true },
    "gaa_pass": { "season": "Championship 2026", "status": "EXPIRED", "next_season_available": "Championship 2027" },
    "music_licence": { "tariff_code": "PVFI", "status": "ACTIVE", "renewal_due_date": "2028-01-01" }
  },
  "enforcement": {
    "notices": [ { "notice_type": "FIXED_PENALTY_NOTICE", "status": "ISSUED", "response_deadline": "2027-07-01" } ],
    "inspections": [ { "outcome": "NO_LICENCE_FOUND", "date": "2027-08-02" } ],
    "declarations": []
  },
  "documents": {
    "required_types": ["TV_LICENCE_CERTIFICATE", "RENEWAL_NOTICE", "GAA_PASS_CONFIRMATION", "MUSIC_LICENCE_CONTRACT"],
    "missing": ["TV_LICENCE_CERTIFICATE", "RENEWAL_NOTICE"],
    "current": ["GAA_PASS_CONFIRMATION", "MUSIC_LICENCE_CONTRACT"]
  },
  "gaps": [
    "TV licence lapsed since 2027-03-31 — renew within 12 months of expiry to backdate cover, or face prosecution (fine €1,000 first / €2,000 subsequent).",
    "Fixed penalty notice unpaid — respond within the 21-day window with payment and licence evidence.",
    "No GAA+ Commercial Pass for Championship 2027 — pass must be purchased before the season starts; it does not auto-renew."
  ]
}
```

**Implementation note for the Draft/Code agents**: keep the authentic identifiers (17-digit reference, 5-digit annual PIN, €160 flat fee, €53.33 fixed penalty = ⅓ × fee, €300 GAA+ commercial pass, 21/28-day deadlines, 11-month first-licence rule, 12-month renewal backdating) exactly as specified — they are the "hidden rule" set agents must discover through `check_tv_licence_renewal`, `check_gaa_pass_validity`, and the notice/inspection streams. All fields above trace to the cited sources; do not invent fees, deadlines, or document types beyond §3–§6.