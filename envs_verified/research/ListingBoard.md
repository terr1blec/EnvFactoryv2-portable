1. **Direction**
   ListingBoard — Kestrel Property Management's versioned rental-listing registry for the Marquette Lofts / Wingra Terrace portfolio in Madison, Wisconsin: numbered, immutable listing versions with USD rent and deposit, available date, lease term and neighborhood; a public-safe read; and correction/withdrawal that never erases an earlier version. It fills the "source of the terms everyone else cites" gap: every other MovingDay member (adviser, viewing coordinator, negotiator, building manager, mover) quotes a listing reference *and a version number*, and no existing environment anywhere in the catalogue owns a versioned, citable rental listing.

2. **Overview**
   One signed-in operator — Kestrel's listing agent — works a registry of portfolio listings. Opening state (fixed by the shared facts): two listings published at version 1, L-2026-0142 Marquette Lofts Unit 4C (USD 1,845/month, USD 1,845 deposit, available 2026-08-15, 12-month term, neighborhood "Marquette") and L-2026-0149 Wingra Terrace Unit 2A (USD 1,720 / USD 1,720, available 2026-08-01, 12-month term, neighborhood "Wingra"); no drafts, no withdrawn listings. Two connected workflows: (a) the adviser's read path — search the published portfolio and open each listing at its current version through a public-safe projection, then cite `reference + version` downstream; (b) the agent's own maintenance path — publish a new listing at version 1, correct terms as a numbered superseding version, and withdraw a listing while every earlier version and its terms stay resolvable.

   Source basis and limitation: "Kestrel Property Management" is a fictional agency with no public API specification, so there is **no vendor contract to reproduce**. The business grounding is (i) the RESO (Real Estate Standards Organization) Data Dictionary / RESO Web API `Property` resource — the US MLS field and status vocabulary that rental listings and their syndicated public copies are actually built on — and (ii) MLS listing-history practice, in which a record has one stable key and its price/status changes are preserved as history rather than overwriting the earlier state. Field names below are cited to the RESO Data Dictionary 2.0/2.1 as I know it; I had no network access this run and cannot re-verify the exact DD point-release or every enumeration member, so uncertain items are marked. Wisconsin landlord-tenant rules are cited only where they constrain what a listing may state. Everything about the local version chain, references, drafts, public projection and error envelopes is a simulator adaptation for Draft to finish.

   Scope exclusions: ListingBoard owns no viewing slot, application, offer, lease, handover appointment or move booking; it holds no household, tenant, applicant or budget data; it computes no commute and no proration.

3. **Entities**

   **Listing** (registry identity; the thing that has a reference)
   - `listing_reference` — string, minted by ListingBoard, opaque and permanent (opening values `L-2026-0142`, `L-2026-0149`). Never reused, never renumbered, never derived from unit or date. RESO analogue: `ListingKey`/`ListingId` — a listing has one stable key for its whole life (RESO Data Dictionary, `Property.ListingKey`, `Property.ListingId`).
   - `property_code` / `property_name` — portfolio reference, e.g. `MARQUETTE_LOFTS` / "Marquette Lofts", `WINGRA_TERRACE` / "Wingra Terrace".
   - `unit_code` — string, e.g. `4C`, `2A`.
   - `neighborhood_name` — closed catalog value, **exact spelling** `Marquette` / `Wingra`; the shared contract requires identical spelling with CommuteCheck, so this is a lookup, not free text.
   - `listing_status` — shared category `draft` / `published` / `withdrawn`. `draft` listings have no `listing_reference` and are not Listings in this registry (see ListingDraft).
   - `current_version_number` — integer ≥ 1 once published; equals the highest published version.
   - `internal_notes` — agent-private free text (owner preference, lockbox/access note, internal remarks). Mutable, never versioned, **never** in the public read. This is what makes the "public-safe read" meaningful; its mutability is a local adaptation (see §5).
   - `created_at_utc`, `updated_at_utc` — instants; stored UTC, rendered `America/Chicago`.

   **ListingVersion** (immutable terms snapshot — the only carrier of citable terms)
   - `listing_reference`, `version_number` (1-based, contiguous, strictly increasing per listing), `published_at_utc` (instant; local render is the effective time — RESO `ModificationTimestamp`, `OriginalEntryTimestamp`).
   - `monthly_rent_usd` — decimal, 2 dp, > 0, USD (RESO `ListPrice` / `LeaseAmount` + `LeaseAmountFrequency = Monthly`).
   - `deposit_usd` — decimal, 2 dp, ≥ 0, USD. The security deposit as advertised (Wis. Admin. Code ATCP 134 requires the rental agreement to state the deposit and its use; the advertised amount is a lease term, not a computed value).
   - `available_date` — **local calendar date in America/Chicago, no time component** (RESO `AvailabilityDate` is a Date, not a DateTime). 2026-08-15 and 2026-08-01 at opening.
   - `lease_term_months` — positive integer months, from the term catalog (12 at opening). RESO carries `LeaseTerm`/`LeaseAmountFrequency`; expressing the term as whole months is a local simplification.
   - `property_name`, `unit_code`, `neighborhood_name` — the terms as of this version, so a unit/neighborhood correction is visible in history rather than silently rewriting an earlier citation.
   - Optional portfolio attributes (not fixed by the shared facts; include only if Draft seeds them): `bedrooms`, `bathrooms`, `square_feet`, `amenities` (coded list), `public_description`.
   - `version_reason_code` (from catalog), `change_summary`, `supersedes_version_number` (null on version 1).
   - A version is never edited and never deleted; its *standing* is derived (see §5).

   **ListingDraft** (adaptation) — unsent staging record with `draft_id` and no `listing_reference`, holding the same term fields plus `internal_notes`; lets the agent fix a wrong year, unit or rent before anything becomes citable. Drafts never appear in search, public read, or version history.

   **ListingEvent** (append-only audit) — `event_id`, `event_kind` (draft created/updated/discarded, published, revised, withdrawn, reinstated, internal note corrected), `listing_reference`, `draft_id`, `version_number`, `occurred_at_utc`, `reason_code`, `note`. Gives corrections and withdrawals a reason trail separate from the terms chain.

   Relationships: one Listing → many ListingVersions; one ListingDraft → at most one Listing at publication; many ListingEvents per Listing or draft. No relationship to any household, tenant, viewing, offer or appointment — those references live in peer members.

4. **Tools**
   Only the operations the two workflows need. Source endpoint mapping is given where a documented analogue exists; names, arguments and envelopes are Draft's.

   - **Reference/catalog read** — return the closed vocabularies and fixed rules the operator needs before writing: listing statuses, version reason codes, withdrawal reason codes, neighborhoods (with exact spelling), portfolio properties, lease-term options, unit/time-zone rules and the USD decimal rule. Analogue: none needed (static catalogs).
   - **Search published listings** — filter by neighborhood, status, available-date window, rent band, term, property; returns each match at its current version with the public-safe fields. RESO analogue: `GET Property?$filter=…&$orderby=…&$top=…&$skip=…` with server paging via `@odata.nextLink`; RESO `StandardStatus` is the status filter field. Drafts and internal notes never appear. This is how the adviser finds the portfolio in step 1 and how a mis-typed reference is recovered.
   - **Public-safe listing read** — one published listing at its current version, projected to the public field allowlist (reference, version, property, unit, neighborhood, rent, deposit, available date, term months, optional attributes, public description, amenities, status, published_at). Excludes `internal_notes` and any operator-only metadata. Grounding: syndicated/IDX public display plus fair-housing limits on advertised content (42 U.S.C. § 3604(c)) and Wisconsin's prohibition on deceptive representations about rental terms (Wis. Stat. § 100.18); the field allowlist itself is a simulator choice.
   - **Read a listing (operator)** — identity, lifecycle status, current version number, internal notes, timestamps: the agent's readback after publish/revise/withdraw.
   - **Read one exact version** — `(listing_reference, version_number)` → the full immutable terms of that version **even if superseded or withdrawn**, plus its standing. Required because ViewingDesk and OfferDesk quote a cited version and the adviser mirrors standings; no single RESO endpoint answers "what did version 1 say", so this is a local adaptation of MLS history (`HistoryTransactional` in the RESO Data Dictionary carries prior `ListPrice`/`StandardStatus` values per listing).
   - **Version standing check** — `(listing_reference, version_number)` → `current_version_number`, version standing (`current` / `superseded`), listing status (`published` / `withdrawn`), and whether the cited version may still be quoted. Refusals: unknown reference, version never published (e.g. version 3 when only 2 exist). This is the gate peers use before quoting terms; local adaptation, no RESO equivalent.
   - **Publish** — create a draft (no reference) or publish it: mints `listing_reference`, writes version 1, sets status `published`. This is the only operation that issues a new reference (RESO `POST Property` with `StandardStatus = Active`).
   - **Revise (correct terms)** — on a `published` listing: takes `listing_reference`, `expected_current_version` (optimistic concurrency), `reason_code`, `change_summary` and the changed term fields; writes version N+1 with the full term snapshot, supersedes N. Refusals: stale `expected_current_version`; withdrawn listing (reinstate or re-publish instead); no field actually changed (no-op revision refused); invalid enum/date/amount. RESO analogue is a `PATCH Property` on `ListPrice`; the immutable numbered chain is a local adaptation.
   - **Withdraw** — status → `withdrawn` with a reason code and note; no new terms version (terms are unchanged; RESO `StandardStatus = Withdrawn` is a record-level state, not a price version). The listing and all versions stay resolvable; it leaves search and the public read.
   - **Reinstate (recovery path)** — reverse a mistaken withdrawal by returning the listing to `published` with a reason, writing a new version so the reinstatement is visible and dated rather than pretending the withdrawal never happened. Local adaptation; the shared status category has no separate "reinstated" value, so the version reason code carries it.
   - **Version history / event trail** — list versions of one listing with reasons and supersession links; list audit events. Needed to answer "why did the adviser's saved version 1 stop being current".
   - **Draft operations** — create, update, discard a draft. Unsent drafts are absent from the registry, the public read and search.

   Not to be built: any application, viewing, offer, tenancy, handover or move operation; any household/tenant field; any commute computation; any proration or deposit adjustment arithmetic.

5. **State & Rules**
   - **Publication lifecycle** (shared category): `draft → published → withdrawn`, plus `withdrawn → published` only through an explicit reinstatement that writes a new version. Only `published` listings are searchable and publicly readable. Withdrawal is not deletion: reference, every version and every event stay readable.
   - **Version numbering and immutability**: version 1 is written at publication; each revision is N+1 and carries the complete term snapshot, so an earlier version is a self-contained answer, not a diff. `current_version_number` is the highest published version. A cited version that is not current is *superseded* but still readable — the mechanism the adviser's saved comparison relies on ("a later listing correction arrives as a new version and does not silently rewrite the saved comparison").
   - **Stale-write protection**: revision requires the caller's expected current version; a mismatch is refused rather than silently forking or overwriting (simulator choice, standard optimistic concurrency).
   - **Correction coverage**: wrong rent, deposit, available date (e.g. a mistyped year), term, unit, neighborhood or description → a new version with a reason code; the wrong value remains in history and downstream must re-read. A wrong value in an unsent draft → update the draft, never publish it first. A duplicate listing published for a unit already carrying a published listing → withdraw the erroneous one with reason `listing_error`; references are never reissued, and a reference typed wrong downstream yields not-found plus the search path, not a renumbering.
   - **Withdrawal as terminal-by-default**: a withdrawn listing cannot be revised (nothing to advertise); reinstate first. Withdrawal reason codes are required and closed.
   - **Term validation**: `monthly_rent_usd > 0`; `deposit_usd ≥ 0`; both USD with 2 decimals; `lease_term_months` from the catalog; `available_date` a valid local date with no time part; `neighborhood_name` exactly a catalog value (so the CommuteCheck lookup by spelling always matches). Simulator choice, marked: refuse an `available_date` earlier than the local date of the publication/revision (a listing that is already past its availability when published is misleading advertising — Wis. Stat. § 100.18 — but this is a local policy, not a documented vendor rule).
   - **Deposit is a stated term, not a computed one**: ListingBoard never prorates, never ties the deposit to the rent, and never adjusts it when a key release moves. The opening fixtures' deposit = one month's rent is Kestrel's business term. I can find no Wisconsin statewide statutory cap on a residential security deposit amount that I can verify offline (ATCP 134 governs the agreement's disclosure of the deposit and its return); do not encode a cap.
   - **Key-release delay path — ListingBoard is not involved.** When the building manager records a delay on 2026-08-05 and the lease start moves to 2026-08-17, OfferDesk issues the superseding offer with prorated rent and MoveDesk revises the reservation; the listing's `available_date` (2026-08-15) is a market fact and stays at version 1. Do not wire a listing revision into that path, and do not let ListingBoard compute 892.74 (1845 × 15/31) — that is OfferDesk's proration of *its* offer.
   - **Identity and time**: `listing_reference` and `version_number` together are the citation key; timestamps are stored UTC and rendered `America/Chicago` (CDT, UTC-5) with `available_date` remaining a date. Desk hours 08:30–17:30 Mon–Fri are context: do not block writes outside them (the workflow's consequential events on 2026-07-24 and 2026-08-05 belong to peers anyway).
   - **Privacy/public-safety**: public read carries no `internal_notes`, no owner or landlord identity, no applicant/household data (none is ever accepted), and no fields that could encode a discriminatory preference; advertising content is subject to 42 U.S.C. § 3604(c).
   - Unknowns left to Draft: exact pagination and error envelope shapes, the public field allowlist extent, whether the agent may add new neighborhoods/properties to the catalog, and whether internal notes are audited per keystroke or per event.

6. **Reference Data**
   Needed by both workflows; a few entries each, not a fixture database.

   | Catalog | Representative entries | Used by |
   |---|---|---|
   | Listing status (shared category) | `draft`, `published`, `withdrawn` | publish, search filter, public read, withdrawal |
   | Version reason codes | `rent_change`, `deposit_change`, `availability_change`, `term_change`, `unit_correction`, `neighborhood_correction`, `description_correction`, `listing_error`, `reinstated` | revise, reinstate |
   | Withdrawal reason codes | `leased`, `owner_withdrew`, `listing_error`, `under_renovation` | withdraw |
   | Neighborhoods (closed, exact spelling, shared with CommuteCheck) | `Marquette`, `Wingra` | listing terms; adviser's commute lookup by spelling |
   | Portfolio properties | `MARQUETTE_LOFTS` "Marquette Lofts" (`Marquette`), `WINGRA_TERRACE` "Wingra Terrace" (`Wingra`) | publish, search |
   | Lease-term options (months) | `12` | publish, revise |
   | Fixed rules | currency `USD`; amounts to 2 dp; dates `America/Chicago` calendar dates; time zone `America/Chicago` (CDT, UTC-5) on 2026-07-20 | all writes and reads |

   Notes: the neighborhood list is operator-maintained but must be seeded with exactly `Marquette` and `Wingra`; adding a third value is a local catalog decision, not a shared-fact change. No street address is supplied by the shared facts, so omit street address from the public read rather than inventing one; property name + unit + neighborhood is the public location detail. There is no eligibility catalog here — ListingBoard classifies no applicant and publishes no availability guarantee.

7. **Response Examples**
   No verified vendor response shapes exist for ListingBoard: Kestrel Property Management publishes no public API specification, so no source envelope, error body or pagination shape can be reproduced. Record, list, pagination and error JSON is left entirely to Draft.

   What *is* documented and worth preserving as the field contract, from the RESO Data Dictionary / RESO Web API `Property` resource (cited by name; DD point-release not re-verifiable offline):
   - `ListingKey` (string, stable unique key), `ListingId` (string, source-assigned listing number) — the model for `listing_reference` being opaque, permanent and non-reused.
   - `StandardStatus` (enumeration: `Active`, `ActiveUnderContract`, `Canceled`, `Closed`, `ComingSoon`, `Expired`, `Hold`, `Incomplete`, `Pending`, `Withdrawn` — member list from memory, verify before quoting) — the source vocabulary behind the shared `draft/published/withdrawn` category; note that `Withdrawn` is a record state, which is why withdrawal here is not a new terms version.
   - `ListPrice` (Decimal), `LeaseAmount` + `LeaseAmountFrequency` (e.g. `Monthly`), `LeaseTerm` — the rent/term basis.
   - `AvailabilityDate` (**Date**, no time component) — the reason `available_date` must not be a UTC instant.
   - `ModificationTimestamp` / `OriginalEntryTimestamp` (DateTimeOffset) — publication and revision instants.
   - Prior `ListPrice`/`StandardStatus` values are kept in the DD's `HistoryTransactional` resource rather than overwritten — the business evidence for the immutable numbered version chain and for a "read version N" operation.
   - Server paging via `$top`/`$skip` and `@odata.nextLink` — the model for search pagination.

   Any local example that Draft writes (e.g. a public read for `L-2026-0142` version 1 showing USD 1,845 / USD 1,845 / 2026-08-15 / 12 months / "Marquette") is a simulation fixture, not a vendor response.