## 1. Direction

**CiteWatch** — the legal editor's currency register for Clearwater Community Legal Clinic: a dated, published notice (amendment, repeal, overruling, receding) keyed to exactly one indexed source version, carrying an effective date and a stated effect on reliance, so that source notes, attorney verifications and deadline computations can be read as current, pending change, or superseded. It fills the gap between the librarian's dated notes (StatuteShelf) and the attorney's verification (AuthorityDesk): nothing in the ecosystem yet records *that the law itself changed*, *when it took effect*, and *what that does to reliance*.

## 2. Overview

The signed-in operator is the clinic's **legal editor**. Two connected workflows: (a) **flag** — the editor keeps a watch list of the specific source versions the clinic relies on, drafts a notice against one version with its authority citation, effective date and effect on reliance, publishes it (minting the notice reference peers read), and can correct its effective date or wording, or withdraw it as published in error; (b) **read back standing** — any peer asks CiteWatch for the standing of one source identifier + version number as of a clinic business date and receives a standing code, whether reliance is still permitted, the governing notice reference and effective date, and any notice whose effective date is still in the future. That read is what makes a librarian's note open "current or already flagged", an attorney's verification lapse, and a docketing clerk's computation hold.

**Source and API basis (and its limits).** CiteWatch has no vendor product to reproduce. The two commercial citators that define this business, LexisNexis **Shepard's Citations** and Thomson Reuters **KeyCite**, publish their treatment vocabularies only as *user-interface legends* in their help documentation; neither offers a public API for *authoring* a treatment/currency notice (their APIs are read-side subscription services). Free Law Project's **CourtListener** REST API does expose a citation-lookup endpoint that returns matched opinion clusters for cited text, but it is read-only and its treatment-status field names are not verified in this run. Accordingly: the **business semantics** below are grounded in citator practice and in Florida primary-law citation practice; the **notice record, its reference, its lifecycle and every JSON envelope are simulator-local** and must be labelled as adaptations, not vendor endpoints. Scope excludes source text and anchors (StatuteShelf's), verification decisions (AuthorityDesk's), packet assembly (PacketDesk's) and deadline computation (DocketDesk's); CiteWatch never computes a deadline and never verifies a proposition.

## 3. Entities

**TrackedSourceVersion** — the editor's own watch entry, one per source version under currency watch. This is the register's discovery surface and the precondition for any notice; it is *not* a mirror of the corpus (no text, no anchor inventory, no version chain).
- `source_identifier` — the shared handoff key minted by StatuteShelf ("minting the source_identifier that peers carry"); Draft must align the identifier format across StatuteShelf and CiteWatch so a peer-supplied identifier resolves here. Unique together with `version_number`.
- `version_number` — the shared version identity. Notes are version-scoped in the peer, so a notice on version *n* is what makes every note on version *n* stale regardless of whether the relied-on wording changed.
- `official_citation` (e.g. `Fla. Stat. § 83.57`, `Fla. R. Jud. Admin. 2.514(a)`, `HUD v. Rucker, 535 U.S. 125 (2002)`), `source_kind`, `jurisdiction`, `edition_label` (e.g. `2025 Florida Statutes`), `version_effective_date` (local calendar date the watched version itself took effect), `tracked_on` (clinic business date), `tracking_status` (`tracked` | `retired`), `retirement_reason_code`, `retirement_reason`.
- Constraint: `source_kind` and `jurisdiction` reuse the peer's closed vocabulary (statute, regulation, court rule, case digest; Florida, federal). Tracked entries carry no source text.

**CurrencyNotice** — one dated notice that one indexed source version has been amended, repealed, overruled or receded from.
- `notice_reference` — minted only at publication (drafts carry a draft identifier only), so a peer can never cite an unpublished notice.
- `source_identifier`, `version_number` — exactly one tracked version; publishing is refused for an untracked or retired version.
- `notice_kind` — closed: `amendment`, `repeal`, `overruling`, `receding`.
- `reliance_effect` — closed and consequential: `supersedes_version` (amendment: the watched version no longer states the law), `removes_authority` (repeal: no authority remains), `overrules_precedent` (overruling: no longer good law), `qualifies_reliance` (receding: reliance only for the limited proposition the notice states).
- `effective_date` — local calendar date the change takes effect, in America/New_York terms, at the Pinellas County courthouse. **May precede the publication date** (the clinic noticed a change already in force) and **may be in the future**; these two cases are the register's central temporal distinction.
- `authority_citation` — the amending/repealing/overruling authority in official form: a Laws of Florida chapter-law section (`s. 3, ch. 2026-142, Laws of Fla.`) or a court decision (`Fla. Sup. Ct. No. SC2026-0456 (July 9, 2026)`). This mirrors the `History.—` line convention printed under each Florida Statutes section (e.g. Part II of ch. 83 derives from `ch. 73-330`), and the annual-revision practice of Fla. Stat. ch. 11.2421–11.2425.
- `affected_anchor_path` — optional descriptive scope (e.g. `83.57(3)`, `2.514(a)`); **descriptive only** — the version-level effect governs, matching the peer's version-scoped notes. Do not let an anchor-scoped notice imply that notes on other anchors of the same version survive.
- `headline`, `effect_statement` — `effect_statement` is required and must say what the notice does to reliance; for `receding` it must state the limitation, and where the change alters a computation input (e.g. a notice-period length or a time-computation rule) it must say so and name the successor version, because DocketDesk's counting method is read from the packet's cited rule section, not from this register.
- `status` (`draft` | `published` | `withdrawn`), `current_revision_number`, `published_at` (instant, UTC) and `published_business_date` (local clinic date), `withdrawn_at`, `withdrawal_reason_code`, `withdrawal_note`.
- Optional `successor_version_number` — a *peer fact* supplied by the editor when StatuteShelf has indexed the amended version; CiteWatch must never mint version numbers.

**NoticeRevision** — immutable numbered revision of a notice, `revision_number` from 1 (= publication) upward, recording the changed field values, `correction_reason`, and the instant/business date recorded. Correction appends; it never rewrites the published revision.

**NoticeEvent** — append-only trail (tracked, retired, drafted, draft-updated, discarded, published, corrected, withdrawn) with instant and business date, so a peer's "when did this become flagged" question is answerable.

**StandingRead** — a computed read, not a stored record: `standing_code`, `reliance_permitted` (boolean), governing notice reference + effective date + reliance effect, pending (future-effective) notices, notice count, and the as-of date used.

## 4. Tools

Local names, arguments and envelopes are Draft's; capabilities and established requirements below.

**Discovery and reads**
- **Reference data** — every closed catalog (`notice_kind`, `reliance_effect`, `standing_code`, withdrawal reason codes, source kinds, jurisdictions) plus the clinic clock: timezone America/New_York, business hours 09:00–17:00 Mon–Fri, current business date 2026-07-20 and the current instant 2026-07-20T14:00:00+00:00.
- **Search / list tracked versions** — by free text over citation, `source_identifier`, `source_kind`, `jurisdiction`, `tracking_status`, with limit/offset. The editor's way to find the version to flag before drafting.
- **Get tracked version** — one watch entry with its tracked-on date, version effective date, current standing at the business date, and its notices (published and withdrawn).
- **Get notice** — full readback by `notice_reference`: source identifier and version, kind, reliance effect, effective date, authority citation, affected anchor path, headline, effect statement, status, revision history, withdrawal record, supersession/successor reference, event trail. This is the read AuthorityDesk performs to see *why* a verification lapsed.
- **List notices** — filters `source_identifier`, `version_number`, `notice_kind`, `status`, `reliance_effect`, effective-date range, publication-date range, limit/offset. The librarian's and attorney's sweep ("what is flagged, and since when").
- **Get source standing** — the one peer-facing computation: `source_identifier`, `version_number`, optional `as_of_date` (defaults to the current business date) → `standing_code`, `reliance_permitted`, governing notice reference + effective date + reliance effect, pending future-effective notices, and the as-of date. Must answer for a version that is tracked-but-unflagged (`clear`) and distinguish it from a version the register has never watched (`untracked`) — "we checked and it is clear" is not the same fact as "we never looked".
- **List notice events** — optional audit read by notice, source version or date range.

**Writes that advance the register**
- **Track source version** — add a watch entry for one `source_identifier` + `version_number` with citation, kind, jurisdiction, edition label, version effective date and tracked-on date. Refuses a version already tracked and refuses a retired version without reinstatement; records a tracking event. Precondition for every notice.
- **Retire tracked version** — stop watching a version (superseded in the corpus, wrongly tracked, source withdrawn from the clinic's index). Keeps its notices and history readable. Refuses while any non-withdrawn published notice rests on it — the editor must withdraw those first, so standing never silently disappears.
- **Create notice draft** — keyed to a tracked version with `notice_kind`, `effective_date`, `authority_citation`, `reliance_effect`, `headline`, `effect_statement`, optional `affected_anchor_path`. Refuses an untracked or retired version; refuses an `effective_date` earlier than the watched version's own `version_effective_date` (such a change would target a different version); refuses a `receding` notice without a stated limitation; refuses a second active notice of the same `notice_kind` on the same version (duplicate flag). Drafts never affect standing.
- **Update notice draft / discard notice draft** — drafts only; discard is terminal for the draft and leaves no notice reference.
- **Publish notice** — mints `notice_reference`, stamps `published_at` and `published_business_date` from the clinic clock (no future-dating, no back-dating of the publication stamp), makes revision 1, and makes the notice visible to `get_source_standing`. Re-runs the draft's eligibility checks at publication, because the version may have been retired or the draft made stale in the meantime.
- **Correct notice** — appends a numbered revision with a required `correction_reason`, correcting `effective_date`, `authority_citation`, `affected_anchor_path`, `headline`, `effect_statement` and/or `successor_version_number`. Refuses on a draft (use update) or a withdrawn notice; refuses an empty change; re-checks that a corrected `effective_date` is not earlier than the version's effective date. A corrected effective date changes standing for every peer that re-reads — including moving a notice from in force to pending or vice versa.
- **Withdraw notice** — terminal, reason-coded, with a note; the notice stops governing standing at once but stays readable with its revisions and withdrawal record. Refuses a draft (discard it) and a notice already withdrawn. Changing `notice_kind` (e.g. amendment → repeal) is a withdraw-and-republish, not a correction.

Deliberately excluded: no getters for peers' notes, verifications, packets or deadlines; no deadline arithmetic; no source-text or anchor storage; no bulk CRUD matrix.

## 5. State & Rules

**Lifecycle.** `draft → published → (revision 2..n by correction) → withdrawn`. Published revisions are immutable; withdrawal is terminal (recovery is a fresh notice, never reinstatement). Drafts are invisible to peers and to standing. Every transition writes an event with instant and business date.

**Standing resolution (the core rule).** Given a `source_identifier`, `version_number` and as-of date (default = current clinic business date 2026-07-20):
1. No watch entry → `untracked`, `reliance_permitted: true` but explicitly *not* an assurance; peers are told to have the editor track it.
2. Tracked, no notice with `effective_date ≤ as_of` and none pending → `clear`, no governing notice.
3. Any published notice with `effective_date > as_of` and none in force → `change_pending`; `reliance_permitted: true` today, with the pending notice reference and effective date returned so the attorney can limit a verification and the librarian can flag the note.
4. In force: governing notice = the published, non-withdrawn notice with the greatest `effective_date`; tie-break by later `published_at`, then higher revision. `standing_code` follows its `reliance_effect`: `superseded` / `repealed` / `overruled` (all `reliance_permitted: false`) or `qualified` (`reliance_permitted: true` for the limited proposition only).
5. Withdrawn notices never govern; withdrawal of the only in-force notice returns the version to `clear` (or `change_pending` if another future-effective notice exists).

**Date and time semantics.** `effective_date` is a local calendar date, never an instant; publication is an instant plus a derived clinic business date (business date = America/New_York local date; clinic open 09:00–17:00 Mon–Fri, docketing cut-off 16:00 is a peer's concern). Late noticing is normal and must be supported: a notice published 2026-07-20 with `effective_date` 2026-07-01 is in force immediately, which is the only way the ecosystem's "superseded source" path can complete on the same day. A future-effective notice must never lapse a verification early — it only flags. No clock skew, no future-event tolerance, no scheduled publication.

**Effect on reliance is a closed mapping, not free text** (simulator vocabulary drawn from citator practice — Shepard's legend "warning: negative treatment", "questioned", "caution: possible negative treatment", "positive", "analysis"; KeyCite red flag "not good law for at least one point", yellow flag "questioned/some negative history"): amendment → `supersedes_version` (lapse), repeal → `removes_authority` (lapse), overruling → `overrules_precedent` (lapse), receding → `qualifies_reliance` (limit, not lapse). `effect_statement` carries the human wording and, for `receding`, the limitation; peers decide what to do with it — CiteWatch makes no verification, packet or docketing decision.

**Consequences CiteWatch must make observable but must not implement.** A notice in force on a version makes the librarian's notes bound to that version stale (the peer supersedes them and saves a fresh note on the successor version, never edits the old one); a lapsed verification cannot appear in an issued packet version, so the coordinator issues packet version 2 citing a fresh verification; the docketing clerk holds the existing deadline entry and records a replacement date computed from the new packet version under the amended counting method, keeping the held entry readable. CiteWatch supplies the notice reference, effective date, reliance effect and effect statement; it does not touch those records.

**Correction and error coverage.** Wrong version keyed → withdraw and republish against the right version (a correction cannot move a notice between versions). Wrong effective date or wrong authority citation → correction revision. Wrong notice kind or wrong reliance effect → withdraw and republish. Duplicate flag → withdraw the duplicate. A notice withdrawn after peers acted does not restore their records; they re-read standing and CiteWatch only reports the resulting `clear`/`change_pending` state with full notice history. Unsent drafts and discarded drafts leave no standing trace.

**Unknowns / Draft's discretion.** The `notice_reference` format, draft identifiers, list/pagination/error envelopes, whether `list_notice_events` is exposed, and whether an optional `successor_version_number` is kept are local choices. Whether CiteWatch opens with a small set of historical notices on unrelated sources is a scenario choice; it must not open with a notice on the version that the Thursday packet relies on, because the supersession path must be created by the editor during the run.

## 6. Reference Data

**Closed catalogs (needed by drafting, publication and every peer read)**

| Catalog | Values |
|---|---|
| `notice_kind` | `amendment`, `repeal`, `overruling`, `receding` |
| `reliance_effect` | `supersedes_version`, `removes_authority`, `overrules_precedent`, `qualifies_reliance` |
| `standing_code` | `clear`, `change_pending`, `superseded`, `repealed`, `overruled`, `qualified`, `untracked` |
| `withdrawal_reason_code` | `published_in_error`, `wrong_source_version_keyed`, `authority_citation_incorrect`, `duplicate_notice` |
| `source_kind` | `statute`, `regulation`, `court_rule`, `case_digest` |
| `jurisdiction` | `FL`, `US-federal` |

**Clinic clock** — America/New_York (EDT, UTC-4), Monday 20 July 2026, 10:00 local / 14:00Z; open 09:00–17:00 Mon–Fri; appointments Tue/Thu 13:00–16:30 (peer facts, listed only so the register's business dates line up). Note for peers, not for this member: Independence Day 2026 falls on Saturday 4 July, observed Friday 3 July under Florida practice (Fla. Stat. § 683.01 legal-holiday scheme) — DocketDesk's computation, not CiteWatch's.

**Prerequisite watch entries.** The register must be able to answer standing on the versions the clinic's index holds at 10:00 Monday, so it opens with watch entries (no notices) for the ten sources named in the shared corpus: Fla. Stat. §§ 83.56, 83.57, 83.59, 83.60, 83.49, 683.01; Fla. R. Jud. Admin. 2.514; Fla. R. Civ. P. 1.090; 24 C.F.R. § 982.310; *HUD v. Rucker*, 535 U.S. 125 (2002) — each at its current version number, with citation, kind, jurisdiction, edition label (`2025 Florida Statutes` for the statutes) and version effective date. Representative entries: `Fla. Stat. § 83.57` / `statute` / `FL` / `2025 Florida Statutes`; `Fla. R. Jud. Admin. 2.514` / `court_rule` / `FL`; `HUD v. Rucker, 535 U.S. 125 (2002)` / `case_digest` / `US-federal`. The version numbers and identifiers are the shared peer keys, not CiteWatch's to invent. These are watch entries, not an eligibility catalog: the editor may track further versions at any time, and an `untracked` read is a legitimate answer.

**Scenario values (simulator-local, not verified law).** The supersession fixture notice the editor publishes during the run must cite an authority in the documented format (a `ch. 2026-xxx, Laws of Fla.` section, or a Florida Supreme Court opinion number) and an `effective_date` on or before 20 July 2026 (e.g. 1 July 2026 — Florida acts frequently specify 1 July or 1 October, with the constitutional default of 60 days after final adjournment absent a specified date, Fla. Const. art. III, § 9). No real 2026 chapter law is asserted here; Draft chooses the identifier and must label it local.

## 7. Response Examples

**Limitation.** There is no verifiable public API specification for authoring a currency/treatment notice; Shepard's and KeyCite document only UI signal legends and CourtListener's citation-lookup is a read-only consumer endpoint. CiteWatch's record, list, pagination and error JSON are therefore simulator-local and are Draft's to design; do not present them as a vendor response. What *is* documented and should shape the fields rather than the envelope:

| Evidence | Documented content | Use in CiteWatch |
|---|---|---|
| LexisNexis Shepard's Citations signal legend (Lexis+ help) | red stop sign = warning, negative treatment; orange Q = questioned; yellow triangle = caution, possible negative treatment; green = positive treatment; blue A = analysis/neutral | source of the `reliance_effect` vocabulary and of the split between "lapse" and "qualify" |
| Thomson Reuters KeyCite flags (KeyCite help) | red flag = not good law for one or more points; yellow flag = questioned / some negative history; blue H = cited in headnote; green C = cited | supports point-scoped vs version-scoped effect, and why `affected_anchor_path` is descriptive only |
| Florida Statutes `History.—` lines and annual revision (Fla. Stat. ch. 11.2421–11.2425; e.g. ch. 83 Part II from `ch. 73-330`) | amendment/repeal cited as `s. n, ch. YYYY-nnn, Laws of Fla.` with an act effective-date clause | `authority_citation` format and the need for an explicit `effective_date` |
| Fla. Const. art. III, § 9 | default 60-day effective date after final adjournment, with a two-thirds exception | why `effective_date` is recorded, not derived |
| Fla. Stat. § 683.01; Fla. R. Jud. Admin. 2.514 | legal-holiday list; computation of time, including the sub-7-day intermediate-day rule and last-day rollover | context only: the counting method is read by DocketDesk from the packet, and a notice touching it must say so in `effect_statement` |

Minimal field-level expectations to preserve in whatever envelope Draft settles: a standing read must return the as-of date actually used, the standing code, a boolean reliance flag, and either a governing notice reference with its effective date and reliance effect or an explicit "no notice" indication — plus pending future-effective notices separately, never folded into the in-force result. A notice read must return the version identity, kind, reliance effect, effective date, authority citation, status, current revision number and the withdrawal record when present.