1. **Direction**
   **CascadeBallotPress** — the ballot print-and-mail vendor console for Millbrook County's 2026 municipal general election. It fills the production/mail gap between the county's issued ballot production order and the postal hub's induction: nothing else in the network prints ballot packets, records spoilage, or attests what was mailed and inducted.

2. **Overview**
   The signed-in operator is the production manager at Cascade Ballot Press, the county's contracted ballot printer and mail vendor. Two connected workflows run through the console: (1) receive a versioned ballot production order from MillbrookElectionOffice, schedule and run a print/insert job against the current order version, record press spoilage, and export a versioned mailing manifest back to the county; (2) prepare and export a versioned mail induction manifest to PacificMailConsolidator, which tenders the trays to USPS. There is no public API specification for a ballot print-and-mail production console: Runbeck Election Services, the closest real-world analogue, publishes capability descriptions and a production-integrity case study but no API contract ([Runbeck/Lake Image case study](https://lakeimage.com/casestudies/runbeck-election-services-enhances-mail-integrity-for-vote-by-mail-ballots/)). The business semantics below are therefore grounded in USPS Ballot Mail rules and Oregon election law, with API shapes and local lifecycle left to Draft. Explicitly excluded: voter registration, ballot-style assignment, signature verification, cure handling, envelope acceptance, provisional ballots and certification — those belong to the other members.

3. **Entities**

   **BallotProductionOrder (received wire, held verbatim)**
   - Business key: `order_id`; currentness by highest `order_version` received for that `order_id`. A correction increments `order_version` and supersedes lower versions; the press must use the highest version.
   - Fields/types: `order_id` string; `order_version` integer ≥ 1; `election_id` ("ELE-2026-11"); `jurisdiction_id` ("JUR-MC-01"); `ballot_styles` array of `{style_code, quantity}` with integer ballot counts; `total_ballots` integer; `mail_window_start` / `mail_window_end` America/Los_Angeles dates (`YYYY-MM-DD`); `production_due_date` local date; `status` from the shared closed vocabulary (an issued order is `ISSUED`).
   - Invariant: `total_ballots` equals the sum of `ballot_styles[].quantity`; no negative/fractional counts; required fields never null.
   - Ownership: the election office owns the order, quantities, window, due date and serial assignment. The press may not amend these; it only receives, schedules against and reports on them.
   - A post-induction replacement is a **new `order_id`** and does not supersede the inducted order (shared contract).

   **ProductionJob (press-local record)**
   - Local identifier (`job_id`, e.g. the wire's illustrative `JOB-MC-2026-09`) formed by the press; it is a vendor job number, not a county ID.
   - Cites the exact `order_id` + `order_version` it produces, plus scheduled print/insert dates, production line/equipment and per-style planned quantities.
   - One order version may have one or more jobs (initial run, reprint run); one job backs exactly one mailing manifest.
   - The closed shared status vocabulary applies to every status field, so a job must either carry no status or use an existing code (e.g. `ACTIVE` while running, `CLOSED` once its manifest is exported) — inventing `SCHEDULED`/`PRINTING` is not allowed.

   **Spoilage / reprint record (press-local, reported through the manifest)**
   - `spoiled_ballots`: integer count of ballot packets destroyed, misprinted or rejected during production and not mailed. In the supplied example 8,340 were mailed with 42 spoiled, which reads as **spoilage additional to the ordered mail quantity** (8,382 printed), not as a deduction from 8,340. Treat that interpretation as the baseline.
   - Reprint/replacement quantities are produced either inside the same job (to cover spoilage) or under a new order from the county after induction.

   **MailingManifest (outbound wire to MillbrookElectionOffice)**
   - Key `manifest_id`, currentness by `manifest_version`. Exported values (fixed keys): `manifest_id`, `manifest_version`, `order_id`, `order_version`, `job_id`, `mailed_at` (ISO 8601 UTC), `envelope_serial_start`, `envelope_serial_end`, `ballots_mailed` (integer), `spoiled_ballots` (integer), `status` (`MAILED`).
   - Relationship: cites the exact order version produced; must agree with the job's completed run; the serial block is the contiguous block of envelopes actually mailed.

   **MailInduction (outbound wire to PacificMailConsolidator)**
   - Key `induction_id`, currentness by `induction_version`. Values: `induction_id`, `induction_version`, `manifest_id`, `manifest_version`, `order_id`, `order_version`, `envelope_serial_start`, `envelope_serial_end`, `ballots_inducted` (integer), `induction_date` (local date), `status` (`INDUCTED`).
   - Cites one exact manifest version and must reproduce that version's serial range and mailed count.

   **Reference/supporting records (not wires)**: ballot style code→name mapping, election and jurisdiction rows, press lines/inserters, mail-entry point and Ballot Mail service-type/permit reference.

4. **Tools**
   No verified vendor endpoints exist; the capabilities below are the minimum coherent surface. Only `import_ballot_production_order`, `export_mailing_manifest` and `export_mail_induction` are fixed by the shared contract.

   - **Import a production order** (`import_ballot_production_order`): accept the exact wire payload, store it verbatim, and make it current if it is the highest `order_version` for that `order_id`. Refuse malformed payloads: missing required keys, `total_ballots` ≠ sum of style quantities, negative/fractional quantities, invalid status code, unknown election/jurisdiction/style codes. An **exact duplicate** (same `order_id` and `order_version` with identical values) returns a native duplicate/conflict error with no write. A lower version arriving after a higher one is stored as a received record but is not current — not an error.
   - **Readback**: fetch a received order by `order_id` (current plus all received versions), and list orders current at the highest version. Same for manifests and inductions, including superseded versions.
   - **Schedule a production job**: input the `order_id` + `order_version` to produce (must be current), planned print/insert start and completion dates, line/equipment, and per-style quantities. Refuse if the cited version is superseded, if the plan does not match the order's quantities, or if the order's `production_due_date` cannot be met and no recovery path is being used. Assign `job_id`.
   - **Record print/insert completion and spoilage**: record actual completion time, good packets produced, and integer `spoiled_ballots`; refuse negatives/fractions. A late job must remain completable (recovery), even if the production due date has passed.
   - **Export mailing manifest** (`export_mailing_manifest`): requires a completed job, a county-assigned envelope serial block, and `mailed_at`. Emit version 1 against the cited order version; refuse if `mailed_at` is in the future relative to the current time, if its America/Los_Angeles date falls outside the cited order's mail window, if the serial block does not contain exactly `ballots_mailed` serials, or if `ballots_mailed` ≠ the order's `total_ballots`.
   - **Correct a mailing manifest**: export the next `manifest_version` with corrected values, superseding lower versions while preserving them for audit. Refuse a version that is not greater than the current one, or a correction citing an unknown order version.
   - **Export mail induction** (`export_mail_induction`): requires an exported manifest; copies its `manifest_id`/`manifest_version`, serial range and count; `induction_date` may not precede the manifest's local mailed date and may not be in the future. Refuse count/range mismatch.
   - **Correct a mail induction**: next `induction_version`, superseding lower versions, prior preserved.
   - **List reference data** (styles, election, lines, mail-entry/permit reference).
   - Peripheral CRUD, ballot content/proofing, USPS postage statements and any signature/acceptance action are out of scope.

5. **State & Rules**

   **Versioning and currentness (shared contract).** Highest version wins for orders, manifests and inductions. Corrections increment the version and supersede lower ones; all versions are retained verbatim. A replacement order after induction uses a new `order_id` and leaves the inducted order intact. The press must never edit a previously exported manifest or induction in place, and must not rewrite a stored wire `status` to `SUPERSEDED`; supersession is derived from version comparison, not by mutating history.

   **Quantity integrity.** Ballots are integer counts; negative/fractional invalid; null not used in required fields. Order total = style sum. Manifest `ballots_mailed` = cited order's `total_ballots`. `spoiled_ballots` is a separate non-negative count of extra production not mailed. The serial block (`start`…`end`) must be a valid ordered range containing exactly `ballots_mailed` serials (the supplied example: MC-0000001–MC-0008340 = 8,340).

   **Timing.** All calendar dates and windows are evaluated in America/Los_Angeles; wire timestamps are ISO 8601 UTC. The opening instant is 2026-09-14T16:00:00Z. A manifest cannot be exported before the mailing occurs (no future `mailed_at`), and an induction cannot precede the mailing it reports. The initial order's `production_due_date` is 2026-09-25 and its mail window 2026-10-05…2026-10-09; the press may not mail outside the cited order version's window. A replacement order carries its own window, so post-window replacement mailing is handled by a new order rather than by waiving this rule.

   **Serial ownership — unresolved consequential input.** The shared facts assign envelope serial assignment to MillbrookElectionOffice, and the voter-envelope roster's `envelope_id`/`envelope_serial` values belong to the county. The declared production order wire carries **no serial-range field**, yet the manifest and induction must emit `envelope_serial_start`/`end`. Draft must resolve this without letting the press invent voter-level envelope IDs: model the block as a county-owned allocation recorded against the job (a locally held allocation reference or an order-pack value), not as press-generated serials, and treat `MC-0000001` in the example as illustrative rather than fixed.

   **Production evidence.** The press's real-world control is per-piece reconciliation: a unique barcode read from each ballot drives the address/IMb printing and is re-read at the inserter to confirm the right ballot, return envelope and voter data went into the right carrier, with mismatches out-sorted and every piece time-stamped ([Runbeck/Lake Image](https://lakeimage.com/casestudies/runbeck-election-services-enhances-mail-integrity-for-vote-by-mail-ballots/)). Draft need not model piece-level barcodes, but the manifest must rest on a recorded completed run, not on a scheduled one.

   **Mail preparation and induction.** Ballot Mail is the subset of Election Mail sent by or to an authorized election official containing a ballot; only Ballot Mail may use Green Tag 191 ("Ballots Only") and Ballot Mail service type identifiers ([USPS](https://news.usps.com/2024/08/27/when-handling-election-mail-the-color-must-be-right/)). Tag 191 is optional and attaches to strapped/non-strapped letter trays and flat sacks bearing the tray/sack label ([FVAP](https://www.fvap.gov/eo/overview/sending-ballots/preparing-mail)). A consolidator is a mailing agent that consolidates plant-verified drop shipments and transports them to a destination facility; induction is governed by critical entry times, and eVS/eInduction replace paper PS Form 8125 manifests with electronic manifests ([USPS Pub 804](https://about.usps.com/publications/pub804/pub804_f.htm)). This supports treating "induction" as the hub's USPS tender event and the induction wire as the press's attestation of what the hub received, not as a USPS API.

   **Oregon legal frame (state law, not vendor API).** ORS 254.470 requires the clerk to mail ballots by nonforwardable mail not sooner than the 20th and not later than the 14th day before the election, with earlier mailing allowed for out-of-state non-UOCAVA ballots (29th day) and advance-request absentee ballots (43rd day); replacement ballots may be issued for destroyed, spoiled, lost or unreceived ballots, and need not be mailed after the fifth day before the election ([ORS 254.470](https://oregon.public.law/statutes/ors_254.470)); replacement mechanics are in [ORS 254.480](https://www.oregonlaws.org/ors/254.480), and reissue after a post-deadline registration update in [ORS 247.307](https://oregon.public.law/statutes/ors_247.307). The Oregon Secretary of State's 2026 directive lists October 29, 2026 as the last day counties are required to mail absentee, reissued or replacement ballots (snippet from Directive 2026-08; PDF not opened).

   **Source/brief conflict to report, not fix.** For election day 2026-11-03, Oregon's general in-state mailing window is October 14–20, 2026. The fixed shared mail window is October 5–9, 2026, which begins on the 29th day before the election — the earliest date Oregon allows for out-of-state ballots — yet the order covers all 8,340 ballots. The shared dates are authoritative for this simulator and must be used as given; Draft should not describe October 5–9 as the ordinary Oregon in-state mailing period and must not add a statutory 20-day gate that would refuse the supplied order. This is a scenario discrepancy with state law, not a contract conflict between members.

   **Correction coverage.** Wrong `order_id`/`order_version` citation, wrong serial range, wrong counts, wrong `mailed_at` and wrong `induction_date` are all correctable by exporting a higher version; no accepted-state gate is stated for manifests/inductions, so a correction may follow mailing/induction and simply supersedes. A wrong voter-level record is not the press's to correct — it never holds voter records, and an envelope accepted by Riverton cannot be un-accepted by anything the press exports.

   **Boundaries.** The press does not register voters, assign ballot styles, generate envelope IDs, verify signatures, send cure notices, accept/reject envelopes or certify results. Caller assertions cannot override the county's order values, and no tool may treat another member's database as shared.

6. **Reference Data**

   | Table | Entries needed (representative) | Used by |
   |---|---|---|
   | Jurisdiction | `JUR-MC-01` — Millbrook County, Oregon | Every imported order; validates `jurisdiction_id` |
   | Election | `ELE-2026-11` — 2026 Millbrook Municipal General Election, election day 2026-11-03 | Every imported order; validates `election_id` |
   | Ballot styles | `BS-NORTH` North District; `BS-SOUTH` South District; `BS-AT-LARGE` At-Large | Order line validation and production planning; quantities on the opening draft are 4,120 / 3,220 / 1,000 |
   | Production lines | Local press/inserter rows (e.g. one ballot press line and one inserting line) | Job scheduling; press-local, not a county code |
   | Mail-entry / permit reference | USPS entry point and Ballot Mail service-type/permit reference | Mail prep and induction; specific numeric STID is published through PostalPro's STID tool, not fixed in accessible docs — do not invent digits |

   Static lookup codes (jurisdiction, election, styles) come from the shared reference set and are seeded at opening. Press lines and mail-entry data are simulator-local prerequisites; no operational order, job, manifest or induction exists at opening, because the county's `BPO-2026-0001 v1` is an unsent draft held only by MillbrookElectionOffice.

7. **Response Examples**

   No verifiable public API exists for a ballot print-and-mail production console, so there are no vendor response shapes to reproduce; local record, list, pagination and error JSON are left to Draft. The fixed request/response contracts are the supplied shared wires, which should be referenced rather than copied: `import_ballot_production_order` consumes the order payload, `export_mailing_manifest` produces the manifest payload (`status: MAILED`), and `export_mail_induction` produces the induction payload (`status: INDUCTED`). Their future values (v2 order, MM-2026-0001, IND-2026-0001, serial range, 42 spoilage, dates) are illustrative of the post-opening workflow, not opening records; the press must begin with reference data only and create these through the declared workflow at the proper time.