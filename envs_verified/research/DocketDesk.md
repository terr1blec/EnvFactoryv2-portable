## 1. Direction

**DocketDesk** — the docketing clerk's filing-deadline calendar for the Clearwater Community Legal Clinic: it mirrors the matter's triggering-event date from MatterDesk and the packet version's cited rule section and anchor from PacketDesk, records the counting method and computes the resulting local calendar date, and calendars, holds, corrects, replaces or withdraws entries that always name the packet version they rest on. It fills the gap between "a verified packet exists" and "a court deadline is on the calendar," which no existing environment holds.

## 2. Overview

The operator is the clinic's docketing clerk. On Monday 20 July 2026 at 10:00 local (America/New_York, EDT, UTC−4) the clinic holds one open landlord–tenant matter whose court papers show service of summons and complaint on Friday 17 July 2026 and whose client appointment is Thursday 23 July 2026, 14:00. The clerk's two workflows are (a) **compute-and-calendar**: read MatterDesk's docket basis (matter reference, court, case number, current triggering-event date, attached packet version and its current-ness flag) and PacketDesk's deadline basis (rule source identifier, version, anchor, verification reference, currency date, current-ness flag), record the counting method the cited section states, and calendar the resulting **local calendar date** linked to that packet version; and (b) **supersession**: when CiteWatch publishes a notice that removes reliance from the cited rule section, hold the existing entry with its reason readable, then calendar a replacement date computed from packet version 2 under the amended counting method.

**Grounding.** There is no vendor product or public API behind this member; the verifiable primary sources are the Florida rules and statutes that supply the arithmetic and the vocabulary. Everything about DocketDesk's own records, identifiers, statuses and envelopes is a simulator design left to Draft. The authoritative sources used are: **Fla. R. Jud. Admin. 2.514** (general computation of time; the rule the clinic's packet bases cite for counting), the parallel civil-procedure provision **Fla. R. Civ. P. 1.090**, **Fla. Stat. § 683.01** (legal holidays, incorporated as the definition of "legal holiday" for rule computation), **Fla. Stat. §§ 83.56, 83.57, 83.59, 83.60** (Part II, Residential Tenancies — the answer period and the notice periods a landlord–tenant packet cites), and **Fla. R. Civ. P. Form 1.939** (residential eviction summons, whose 5-day response instruction the seeded matter follows). Court venue facts come from the Sixth Judicial Circuit / Pinellas County Court civil division and the Florida Courts E-Filing Portal.

**Scope.** One operator, one calendar: mirrored peer reads, deadline computation, and the deadline-entry lifecycle (calendar → hold/release → correct → replace → withdraw) plus calendar and audit readbacks. **Excluded:** source text and anchors (StatuteShelf), currency notices (CiteWatch), verifications (AuthorityDesk), packet assembly and issuance (PacketDesk), matter/appointment records (MatterDesk), court filing fees and copy costs in USD, e-filing, service of process, and any sending or notification. DocketDesk computes no date for anyone else and owns no peer record.

## 3. Entities

**DocketBasisMirror** (local mirror of one `MatterDesk.get_docket_basis(matter_reference)` read; the only authority for the matter identity and the trigger date the clerk must not retype).
- `matter_reference` — the clinic matter reference, carried key; the same case downstream.
- `court_code`, `court_name` — e.g. the Pinellas County Court, Sixth Judicial Circuit; deadline dates are courthouse-local calendar dates, so the court identifies which calendar the date belongs to.
- `case_number` — the court case number as the matter holds it (e.g. `26-004512-CO`); display/verification only, never a key.
- `trigger_event_type`, `trigger_event_date` — closed type catalog plus a **local calendar date** (date, not instant). Seeded matter: `service_of_summons_and_complaint`, `2026-07-17`.
- `attached_packet_reference`, `attached_packet_version_number`, `packet_currency_date`, `packet_is_current` — the single packet version currently attached in MatterDesk and whether MatterDesk still shows it as current.
- `read_at`, `recorded_business_date`, `recorded_at`, `is_latest`, `superseded_by_read_id` — mirror bookkeeping so a re-read is a new row and the prior row stays readable.

**DeadlineBasisMirror** (local mirror of one `PacketDesk.get_deadline_basis(packet_reference, version_number)` read).
- `packet_reference`, `version_number` — carried keys (packet versions are numbered from 1 per matter).
- `matter_reference` — must match the docket basis, or the computation is refused.
- `rule_source_identifier`, `rule_version_number`, `rule_anchor_path` — the cited rule section and anchor the computation rests on, stored verbatim from PacketDesk (never re-derived here).
- `verification_reference` — the AuthorityDesk verification behind the basis; recorded for traceability, not re-judged.
- `basis_note` — PacketDesk's own note on the basis; the clerk reads the stated period and counting method from the cited section, not from this note.
- `packet_currency_date`, `packet_is_current`, `read_at`, `recorded_business_date`, `recorded_at`, `is_latest`.

**DeadlineEntry** (the calendared filing deadline — this member's only citable artifact).
- `deadline_reference` — local identifier (format is Draft's choice).
- `matter_reference`, `court_code`, `case_number` — copied from the docket basis, not retyped.
- `trigger_event_type`, `trigger_event_date` — copied from the docket basis.
- `packet_reference`, `packet_version_number`, `packet_currency_date` — the version this entry rests on; **every entry names one**.
- `rule_source_identifier`, `rule_version_number`, `rule_anchor_path`, `verification_reference` — copied from the deadline basis.
- `period_days` (positive integer) and `counting_method` (closed code, see Reference Data) — the method the cited section states, as transcribed by the clerk.
- `service_method` (closed: `personal`, `mail`, `none`/`not_applicable`) and `additional_days` (0 or 5) — the 5-day mail addition is recorded separately from the base period so the arithmetic is auditable.
- `deadline_date` — **ISO local calendar date in America/New_York**; no time-of-day, no UTC instant.
- `appointment_date` — optional local linking attribute (the appointment date the clerk read from MatterDesk); see State & Rules for the adaptation note.
- `computation_trail` — the counted days, the excluded intermediate dates (weekends/legal holidays) with the holiday label, and any last-day roll-forward, so the result is checkable rather than asserted.
- `status` — `calendared` | `held` | `replaced` | `withdrawn`.
- `replaces_deadline_reference`, `replaced_by_deadline_reference` — the replacement chain.
- `current_hold_reference`, `overdue_acknowledgement_code`, `note`, `recorded_business_date`, `recorded_at`, `revision_number`.

**DeadlineHold** — one hold on one entry: `hold_reference`, `deadline_reference`, `reason_code`, `reason_note`, `held_business_date`, `held_at`, `released_business_date`, `released_at`, `release_note`. Holds are records, not a flag, so a released hold and its reason stay readable.

**DeadlineRevision** — append-only correction record: `deadline_reference`, `revision_number`, `changed_fields`, `previous_values`, `new_values`, `reason_code`, `reason_note`, `recorded_business_date`, `recorded_at`.

**DeadlineEvent** — append-only trail: `subject_type`, `subject_reference`, `event_type`, `business_date`, `occurred_at`, `details`.

Relationships: one matter → many docket-basis reads (latest wins) → many deadline entries across packet versions; one deadline basis → at most one active (`calendared`) entry; a `held` entry may be replaced by exactly one new entry, which itself names a higher packet version. No peer record is ever owned or rewritten here.

## 4. Tools

Local names, signatures and envelopes are Draft's; the capabilities below are what the workflow requires. Every write stamps the clinic business date from the shared clock and the 16:00 docketing cut-off (State & Rules).

**Discovery / mirroring**
- **Record the docket basis** — inputs: the MatterDesk read (matter reference, court code/name, case number, trigger type and date, attached packet reference/version/currency date/current flag, read timestamp). Effect: appends a new latest mirror row; a re-read after a new attachment or a corrected trigger event supersedes the earlier row but leaves it readable. Refuses a trigger date that is not a valid local calendar date or a packet version number below 1.
- **Record the deadline basis** — inputs: the PacketDesk read (packet reference, version, matter reference, rule source identifier/version/anchor, verification reference, basis note, currency date, current flag). Refuses a basis whose matter reference differs from the recorded docket basis for that packet version.
- **List docket bases** — filters: matter reference, court code, case number fragment, packet current-ness, whether an active deadline exists, date range. The clerk's queue view.
- **Read one matter's docket** — the matter's latest basis rows, its packet-version history, every deadline entry with status, and any open hold: the read the clerk and the intake coordinator use to confirm the calendared date names the right packet version.
- **Reference data read** — counting methods with their governing citation, the 2026 Florida legal-holiday calendar with observed dates, court/venue codes, trigger event types, hold/release/correction/withdrawal reason codes, the clinic clock and business hours, and the docketing cut-off.

**Computation and the core write**
- **Compute the deadline (preview, no state)** — inputs: matter reference, packet version, `period_days`, `counting_method`, `service_method`/`additional_days`, optional `as_of_date`. Returns the resulting local calendar date, the counted days, the excluded intermediate dates with labels, and any roll-forward; also returns advisories (deadline precedes the recorded appointment date; period already expired). It writes nothing and mints nothing, so a clerk can try a method before committing.
- **Calendar the deadline** — inputs: matter reference, packet reference/version, `period_days`, `counting_method`, service method, `appointment_date` (optional), `replaces_deadline_reference` (optional), `overdue_acknowledgement_code` (only when the result is in the past), note. Effect: copies court, case number, trigger date, rule source/version/anchor and verification reference from the recorded mirrors; computes and stores `deadline_date` plus the trail; mints the deadline reference; if replacing, marks the prior `held` entry `replaced` and links both ways. **Refusals:** no recorded docket basis for the matter; no recorded deadline basis for that packet version; packet version not current (per the mirror) — hold first, do not issue; matter reference mismatch between bases; a counting method the cited anchor does not state (per the counting-method catalog); duplicate active entry for the same packet version and rule anchor; replacement target not `held` or belonging to another matter; past-dated result without an overdue acknowledgement.

**Lifecycle**
- **Check deadline standing** — inputs: deadline reference (or matter reference). Re-reads the stored currency flags and the latest mirrors and reports: is the cited packet version still the current attached one, has the trigger date changed, is the entry operative or held, and what action is needed. This is the read that detects the supersession case before anyone acts.
- **Hold a deadline** — inputs: deadline reference, reason code, note. Effect: status → `held`, hold record created; the entry keeps its original date and trail and is no longer the operative date. Refuses an already-held, replaced or withdrawn entry; refuses an uncoded reason.
- **Release a hold** — inputs: hold reference, release note. Used when a re-recorded basis shows the cited version current again (e.g. CiteWatch withdrew the notice that lapsed it). Returns the entry to `calendared` without touching its date; refuses when a newer entry already replaced it.
- **Correct a deadline** — inputs: deadline reference, reason code, note, and the corrected fields (counting method, period days, service method, rule anchor, deadline date). Effect: append-only revision with prior and new values; refuses a correction that would silently change the date without a reason code, and refuses corrections on `replaced` or `withdrawn` entries (those are replaced, not edited).
- **Withdraw a deadline** — inputs: deadline reference, reason code, note. Terminal: wrong matter, wrong packet version, recorded in error. Keeps the entry readable with its trail; recovery is a fresh entry, never reinstatement.

**Readbacks**
- **Read one deadline** — full entry, trail, holds (open and released), revisions, events, and standing.
- **List deadlines** — by date window, status, court, matter reference, packet version. The calendar view.
- **Read the docket calendar** — the completion read: operative local calendar dates in a date window, each naming matter reference, case number, packet reference and version, rule anchor and counting method, plus separately listed held entries with their reasons.

## 5. State & Rules

**Arithmetic (sourced).** Florida's general computation rule, **Fla. R. Jud. Admin. 2.514(a)(1)**, provides that the day of the act, event or default from which the period runs is not counted; every day is counted including intermediate Saturdays, Sundays and legal holidays, **except** that when the period allowed is **less than 7 days**, intermediate Saturdays, Sundays and legal holidays are excluded; and if the last day falls on a Saturday, Sunday or legal holiday, the period runs to the end of the next day that is neither. Fla. R. Civ. P. 1.090 states the parallel rule for civil actions. "Legal holiday" means a day designated in **Fla. Stat. § 683.01** (2.514 incorporates that statute). *(Confidence: high on the substance; the exact subdivision letters of 2.514 in the current version should be confirmed against the rule text before a packet quotes them.)*

**Seeded matter, worked through.** Trigger `service_of_summons_and_complaint` on **Friday 17 July 2026**; the packet's cited section allows **5 days**; service was personal, so no mail addition. Because 5 < 7, the short-period method applies: exclude 17 July; exclude intermediate Saturday 18 and Sunday 19 July; count Mon 20 = 1, Tue 21 = 2, Wed 22 = 3, Thu 23 = 4, Fri 24 = 5. The last day is a Friday, so no roll-forward. **Deadline: Friday 24 July 2026** — the day after the client's Thursday 23 July 14:00 appointment, which is why the packet must be attached before the appointment. Under the general (≥7 day) method the same 5-day period would have produced Sunday 19 July, rolled to Monday 20 July; the short-period rule is what moves it, and the trail must show that.

**Two further worked cases (illustrative arithmetic, not asserted facts).** (i) A 5-day short-period deadline triggered Monday 20 July 2026 → count 21, 22, 23, 24, then skip Sat 25/Sun 26 → Monday 27 July 2026. (ii) An 8-day period counted by the general method from Friday 17 July 2026 → day 8 is Saturday 25 July → rolled forward; because Monday 7 September 2026 is Labor Day, an ending that fell on Saturday 5 September 2026 rolls to Tuesday 8 September 2026, not Monday.

**Mail service (sourced, partly unresolved).** **Fla. R. Jud. Admin. 2.514(b)** adds **5 days** to a period that runs from service when service was by mail (the 2019 amendment replaced the former 3-day additions and, per the amendment, removed the addition for e-mail service). DocketDesk therefore records `service_method` and `additional_days` separately from the base period, applying 5 only for `mail`. **Unresolved:** the current treatment of e-mail service under 2.514(b) and 1.090(e) must be verified against the current rule text; DocketDesk should not apply any e-mail addition until Draft/Code can ground it. The seeded matter is personal service, so nothing turns on it here.

**Trigger date authority.** The trigger date is a **local calendar date taken from MatterDesk**, never retyped and never derived from the receipt date (received 20 July ≠ served 17 July). If the clerk re-reads the matter and the trigger date or the attached packet version changed, the existing entry is not silently edited: it is held with `trigger_event_corrected` or `packet_version_no_longer_current`, and a replacement entry is calendared from the corrected basis.

**Currency is a precondition, not a postscript.** An entry may be calendared only when the recorded deadline basis shows the cited packet version **current**; a computation citing a non-current version is refused with a hold instruction. When CiteWatch publishes a notice that removes reliance from the cited rule section, the sequence is fixed: AuthorityDesk lapses the verification → PacketDesk issues packet version 2 citing a fresh verification of the amended section → MatterDesk attaches version 2 → the clerk re-records both bases → **hold** the version-1 entry with `packet_version_no_longer_current` → **calendar** a replacement from version 2 under the amended counting method → the replacement becomes the operative date, and the held entry stays readable with its reason and its `replaced_by` link. (Illustrative: if version 2's amended section stated 8 days counted by the general method from the same 17 July service, the replacement would be Monday 27 July 2026 — day 8 falling Saturday 25 July and rolling forward.)

**Dates, not instants.** `deadline_date` is an ISO calendar date in America/New_York, meaning the last day on which the filing may be made at the Pinellas County courthouse. No deadline is stored as an instant, and no time-of-day is recorded (the e-filing portal's end-of-day rule is out of scope).

**Clinic clock and cut-off.** Shared facts: clinic open 09:00–17:00 local Mon–Fri; docketing cut-off 16:00 local; at the opening instant (Mon 20 July 2026, 10:00 local) the clinic business date is `2026-07-20`. **Simulator choice (not sourced):** a write made after 16:00 local is stamped with the next clinic business date, and no deadline may be calendared for a date on or before the business date it is recorded on unless the clerk supplies an overdue acknowledgement code with a reason. Weekends are never clinic business dates.

**Appointment linkage — adaptation.** The supplied contract carries only the clinic matter reference, source identifier+version+anchor, source-note reference, verification reference, and packet reference+version between members; **no appointment reference is carried to DocketDesk**. The "linked to the appointment" requirement is therefore met by keying the entry to `matter_reference` (the matter holds the appointment) and recording the appointment date the clerk read from MatterDesk as a local attribute. DocketDesk mints no appointment key and asserts no fact about the appointment's status.

**Correction coverage.** Mis-keyed inputs are covered without erasing history: a wrong counting method, period, service method, rule anchor or resulting date → `correct_deadline` (append-only revision); a wrong matter or packet version, or an entry made in error → `withdraw_deadline` (terminal, readable, replaced by a fresh entry); a deadline superseded by an amended rule → hold + replacement, not correction; a hold applied for a notice later withdrawn → `release_deadline_hold`. No path edits a date in place.

**Caller assertions cannot contradict predecessors.** DocketDesk refuses a computation that names a packet version MatterDesk does not show attached, a rule anchor PacketDesk did not name for that version, or a matter reference that does not match the packet's matter. The clerk transcribes the counting method; DocketDesk does not infer a period from the anchor on its own, but it does refuse a method the catalog says that anchor does not state.

## 6. Reference Data

**Counting methods** (closed catalog; each row carries its governing citation — needed by every computation, because the clerk selects a method rather than free-typing one):

| code | definition | governing source |
|---|---|---|
| `calendar_days_exclude_trigger` | exclude the trigger day; count every intermediate day including weekends and legal holidays; roll the last day forward off a Saturday, Sunday or legal holiday | Fla. R. Jud. Admin. 2.514(a)(1); Fla. R. Civ. P. 1.090 |
| `short_period_exclude_intermediate_nonbusiness` | period < 7 days: exclude the trigger day and intermediate Saturdays, Sundays and legal holidays; count the rest; roll the last day forward | Fla. R. Jud. Admin. 2.514(a)(1) |
| `plus_mail_service_days` | add 5 days after the period would otherwise expire, only when service was by mail | Fla. R. Jud. Admin. 2.514(b) |

**Seeded rule anchors the clinic's packet bases cite** (transcribed from the published text; the packet, not this table, is the authority for which anchor applies):

| source identifier | version | anchor | stated period / effect |
|---|---|---|---|
| `FL-STAT-83.60` | 1 | `/83.60/1` | 5 days after service to file a written response in a residential eviction action (as instructed on Form 1.939) |
| `FL-RJA-2.514` | 1 | `/2.514/a/1` | computation of any period stated in days; short-period rule for < 7 days |
| `FL-RJA-2.514` | 1 | `/2.514/b` | +5 days after service by mail |
| `FL-STAT-83.56` | 1 | `/83.56/3` | 3 days' written notice for nonpayment of rent |
| `FL-STAT-83.56` | 1 | `/83.56/2/b` | 7 days to cure other noncompliance |

*(The 5-day eviction response period is stated on the official residential eviction summons, Fla. R. Civ. P. Form 1.939, and derives from Fla. Stat. § 83.60; the precise subsection should be confirmed before a packet quotes it. The two § 83.56 notice periods are included because a landlord–tenant matter may present a notice deadline rather than a court deadline.)*

**2026 Florida legal-holiday calendar** (needed by every short-period computation and every roll-forward; dates are 2026, America/New_York local):

| holiday | date | counts as legal holiday |
|---|---|---|
| New Year's Day | Thu 1 Jan 2026 | yes |
| Martin Luther King, Jr. Day | Mon 19 Jan 2026 | yes |
| Washington's Birthday | Mon 16 Feb 2026 | yes |
| Memorial Day | Mon 25 May 2026 | yes |
| Independence Day | Sat 4 Jul 2026 (state-observed Fri 3 Jul 2026) | yes |
| Labor Day | Mon 7 Sep 2026 | yes |
| Columbus Day | Mon 12 Oct 2026 | yes |
| Veterans' Day | Wed 11 Nov 2026 | yes |
| Thanksgiving Day | Thu 26 Nov 2026 | yes |
| Christmas Day | Fri 25 Dec 2026 | yes |

Only **4 July / 3 July** and **7 September 2026** fall inside the window this matter can reach; the rest are needed for later matters. **Unresolved:** whether Fla. Stat. § 683.01 also lists the Friday after Thanksgiving and election days (verify the current statutory list), and whether a holiday falling on Saturday is counted on the observed Friday for rule-computation purposes — the observed-date column is a **local policy choice** and must be reconciled with the Sixth Judicial Circuit's published holiday schedule before a computation relies on it.

**Courts** (small closed list; identifies which courthouse calendar a date belongs to): Pinellas County Court, Sixth Judicial Circuit (county civil — residential eviction, case-number suffix `-CO`); Pinellas County Circuit Court, Sixth Judicial Circuit (circuit civil). Case number format: `YY-NNNNNN-SUFFIX` as printed.

**Trigger event types** (closed): `service_of_summons_and_complaint`, `service_of_notice_of_hearing`, `service_of_order`, `entry_of_order`, `service_of_motion`. Only the type MatterDesk records is copied; DocketDesk classifies nothing.

**Reason codes** (closed; each write requires one): holds — `packet_version_no_longer_current`, `verification_lapsed`, `packet_version_withdrawn`, `trigger_event_corrected`, `matter_header_corrected`, `counting_method_contested`; corrections — `mis_keyed_method`, `mis_keyed_period`, `mis_keyed_service_method`, `mis_keyed_rule_anchor`, `mis_keyed_date`; withdrawals — `wrong_matter`, `wrong_packet_version`, `recorded_in_error`; overdue acknowledgement — `papers_received_after_period_expired`, `clerk_correction_of_backlog`.

**Peer-owned values DocketDesk must never restate:** packet currency dates and current-ness flags (MatterDesk/PacketDesk), verification references and their standing (AuthorityDesk), rule text and anchor inventories (StatuteShelf). These arrive only through the recorded reads; a re-record is the only legitimate update path, and a seed example is never a closed catalog of what a peer will say later.

## 7. Response Examples

**No vendor API exists for this member.** DocketDesk is a simulator-local clinic desk; there is no product, OpenAPI document or SDK to reproduce, and this run had no web access to re-verify statute text. The verifiable "source shapes" are the rule provisions and the arithmetic, not JSON. Local record, list, pagination and error envelopes are Draft's to define; the consequential business fields and refusals are specified in Entities, Tools and State & Rules.

**Verified rule content the arithmetic rests on** (paraphrased closely; subdivision letters to be confirmed against the current text):

- Fla. R. Jud. Admin. 2.514(a)(1) — "the day of the act, event, or default from which the designated period of time begins to run shall not be included"; the last day is included "unless it is a Saturday, a Sunday, or a legal holiday, in which event the period shall run until the end of the next day which is neither"; and "when the period of time allowed or prescribed is less than 7 days, intermediate Saturdays, Sundays, and legal holidays shall be excluded from the computation."
- Fla. R. Jud. Admin. 2.514(b) — when a party must act within a specified time after service and service is by mail, 5 days are added after the period would otherwise expire.
- Fla. Stat. § 683.01 — the days designated as legal holidays in Florida, which 2.514 incorporates.
- Fla. R. Civ. P. Form 1.939 — the residential eviction summons directs a written response within 5 days after service.

**Worked computation — the seeded matter (this is the shape the clerk's trail must show):**

| item | value |
|---|---|
| matter reference | `CCLC-2026-0412` (as held by MatterDesk) |
| court / case number | Pinellas County Court, Sixth Judicial Circuit / `26-004512-CO` |
| trigger event | `service_of_summons_and_complaint`, 2026-07-17 (Friday) |
| packet version cited | packet reference with version 1, currency date as read |
| rule anchor | `FL-STAT-83.60` v1, `/83.60/1` |
| period / method | 5 days, `short_period_exclude_intermediate_nonbusiness` |
| service method / additional days | `personal` / 0 |
| excluded intermediate dates | 2026-07-18 (Saturday), 2026-07-19 (Sunday) |
| counted days | 07-20 = 1, 07-21 = 2, 07-22 = 3, 07-23 = 4, 07-24 = 5 |
| roll-forward | none (last day is a Friday) |
| **deadline date** | **2026-07-24** (local calendar date, America/New_York) |
| appointment date recorded | 2026-07-23 (advisory: deadline follows the appointment) |

**Supersession case, illustrative only:** version 1 entry `held` with `packet_version_no_longer_current`; replacement from packet version 2 with an 8-day period under `calendar_days_exclude_trigger` → counted 07-18 … 07-25, last day Saturday 25 July 2026 → rolled forward to **Monday 27 July 2026**, which then becomes the operative date while the held entry stays readable with its reason and replacement link.

**Marked gaps for Draft:** exact subdivision numbering of 2.514; the current e-mail-service treatment; the current § 683.01 list and the Saturday-holiday observance question; the precise § 83.60 subsection stating the 5-day response. None of these change the seeded computation, which rests on 5 days, personal service, and no intervening holiday.