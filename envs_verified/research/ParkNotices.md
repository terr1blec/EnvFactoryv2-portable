1. **Direction**
   **ParkNotices** — the park ranger's dated notice-and-alert register for the Blue Ridge Walking Club's Saturday outings. It fills the gap left by route registries and access/weather desks: nothing in the catalogue owns the *authoritative closure/advisory decision* for a named park site on a named date, with an effective window, a supersession/withdrawal chain, and a "current standing" read kept separate from issued history.

2. **Overview**
   The single signed-in operator is the park ranger (district/authority officer) for the Blue Ridge foothill park sites `SLATE_ROCK` and `TURKEY_CREEK`. Two connected workflows: (a) **standing query** — the route leader's desk asks "what is in effect at this site on 25 July 2026?" and receives closure notices and advisory notices separately, each carrying its notice id, category, affected feature, effective window and required action; (b) **issue → correct → supersede/withdraw** — the ranger issues a dated notice (for example a `TRAIL_CLOSURE` for the Slate Rock bridge effective 23 July–10 August, issued 22 July 16:00 local), later extends, shortens or replaces it, or withdraws a mistaken one, while every earlier notice stays readable.

   Scope: one register, one operator, two sites, five fixed alert categories. Excluded: trail distance/gain/difficulty/walking time (TrailGuide), drive times, gate hours and parking (TrailAccess), forecasts and observations (SkyWatch), the club's go/no-go decision and published outing versions (OutingDesk), walker registration and consent (WalkerRoster). ParkNotices never states a route length, a drive time, a forecast, or whether the club should walk.

   **Source grounding and its limit.** No public vendor API exists for a county ranger's notice register, and the brief's site codes and category catalog are fixed inputs, so ParkNotices is a **simulator product**. Its shape is grounded in the closest real published registers I know of, documented in the **NPS Data API v1** (`developer.nps.gov/api/v1`, endpoints `/alerts` and `/roadevents`, API key required) and the alert/closure presentation on NPS park "current conditions" pages (e.g. Blue Ridge Parkway road closures, Pisgah-area trail and bear-activity advisories, USFS fire-restriction orders, campground status notices). Those sources confirm the *business* pattern — dated, site-scoped, category-typed notices; closure notices with start and end dates; current standing published separately from a notice list — but not the brief's five-category catalog, not per-notice supersession chains, and not an effective-window field on alerts. All of that is adaptation.

3. **Entities**

   - **Site (reference, peer-keyed).** `site_code` (closed local mirror of the shared codes `SLATE_ROCK`, `TURKEY_CREEK`), display name ("Slate Rock Trailhead", "Turkey Creek Campground day-use area"), managing area/unit, timezone `America/New_York`. TrailGuide issues these codes and owns every trail fact; ParkNotices holds only what it needs to address a notice, and the ranger does not edit distance, gain, difficulty or walking time. Two entries are enough for the workflow; the register must refuse an unknown site code rather than invent one.

   - **Notice (aggregate root).** Ranger-minted stable `notice_id` plus a revision number. Fields:
     - `site_code` — one of the mirrored site codes.
     - `category` — exactly one of the shared closed catalog: `TRAIL_CLOSURE`, `WILDLIFE`, `FIRE_RESTRICTION`, `ROAD_CLOSURE`, `CAMPGROUND_STATUS`.
     - `title` / `summary` — short public-safe wording.
     - `detail` — full notice text (may be free prose; the NPS alerts `description` is HTML in practice, so the register should not assume plain text).
     - `required_action` — advisory instruction to be carried into the club's notes, e.g. "bear activity in the day-use area; travel in a group of four or more and store food" (the Turkey Creek `WILDLIFE` notice fixed by the shared facts).
     - `affected_feature` — free-text locator within the site, e.g. "bridge on Slate Rock Trail", "Turkey Creek day-use parking loop". ParkNotices does not own route geometry; this is descriptive text, not a route reference.
     - `effective_from`, `effective_to` — **inclusive local calendar dates** in `America/New_York` (the NPS road-event `startDate`/`endDate` analogue). `effective_to` may be open-ended/omitted for an indefinite notice; the simulator should state which.
     - `issued_at` — instant with offset (the ranger's recorded issue time; the worked example is `2026-07-22T16:00:00-04:00`).
     - `issued_by` — ranger identity/role.
     - `authority_note` — the basis, e.g. "district closure order", "bear activity report".
     - Derived standing per notice at a read instant: `scheduled` (issued, not yet in effect), `in_effect`, `expired`, `superseded`, `withdrawn`.
     - Supersession links: `supersedes_notice_id` / `superseded_by_notice_id`; withdrawal: `withdrawn_at`, `withdrawal_reason`.
   - **Notice revision.** Immutable numbered revisions of the same `notice_id` created by correction (wrong dates, wrong category, wrong site, wrong wording). Revision 1 remains readable; only the latest revision is operative. (Adaptation: NPS alerts are a current-state list with `lastIndexedDate` and no revision chain.)
   - **Notice event (audit).** Append-only: `issued`, `corrected`, `superseded`, `withdrawn`, each with instant, actor and reason. This is what makes the "issued-alert history" read trustworthy.

   **Relationship and identity rules.** A notice belongs to exactly one site (correction may move it, leaving the move visible in history). A superseding notice is a *new* `notice_id` pointing at the one it replaces; a correction stays on the *same* `notice_id`. Multiple notices of the same category may be in effect at one site simultaneously (two separate closures, or a closure plus a fire restriction) — the standing read must list them all rather than collapse them.

4. **Tools**
   Verified source operations behind the business pattern (NPS Data API v1): `GET /alerts?parkCode=&q=&limit=&start=` returns current alerts for a park with `category` and `lastIndexedDate`; `GET /roadevents?parkCode=` returns road events with `startDate`, `endDate`, `isClosure`, `roadName`. Neither endpoint supports issuing, correcting, superseding or withdrawing anything — NPS content is authored in the park's CMS, not through the API. So all write operations below are simulator-local capabilities described in workflow terms; Draft chooses names, argument names, defaults and envelopes.

   Required capabilities:
   - **Reference read** — categories, site codes, status vocabulary, local timezone and unit conventions (miles/feet are *not* used here; dates and local times only).
   - **Issue notice** — inputs: site code, category, title/summary, detail, required action, affected feature, effective-from and effective-to (or open-ended), issue instant, authority note. Preconditions: site code exists in the mirror; category is one of the five; `effective_to` is not before `effective_from`; `issued_at` is not in the future relative to the desk's current time (no future-dated evidence). Effect: a notice exists with revision 1 and an `issued` event. A notice whose `effective_from` is later than its `issued_at` is legitimate (a closure announced Wednesday for Thursday) and must not be refused.
   - **Correct notice** — inputs: notice id, corrected field values, reason. Effect: revision n+1 becomes operative, prior revision stays readable, `corrected` event appended. Used for the mistaken cases: wrong site code, wrong category, transposed effective dates, wrong affected feature, typo in the required action. Refuse on a withdrawn notice (it is not operative and must not be revived by editing).
   - **Supersede notice** — inputs: the notice being replaced, the replacement terms (may shorten, extend, narrow or reword), reason. Effect: a new notice id is issued and linked, the earlier notice becomes `superseded` and stops applying no later than the replacement's effective start; the earlier notice remains fully readable. Use when the *operative fact* changes (closure extended past 10 August; window shortened after a repair) rather than a transcription error.
   - **Withdraw notice** — inputs: notice id, withdrawal instant, reason. Effect: notice stops applying from that instant, stays readable, `withdrawn` event appended. Use for a notice that should never have applied (issued to the wrong site, duplicate of an existing notice, ranger cancelled the order). Nothing is ever deleted; there is no "reopen" of a withdrawn notice — a new notice must be issued instead.
   - **Read notice** — one notice with its current revision, standing, supersession links and full event/revision history.
   - **List notices (issued history)** — filters by site code, category, and an overlap window over effective dates, plus inclusion of superseded/withdrawn/expired items. This is the "issued-alert history for both sites" read: it must be able to return the Turkey Creek `WILDLIFE` notice (15 July–15 August) *and* notices that no longer apply.
   - **Site standing read** — inputs: site code and a target local date (or date window; the workflow queries 25 July 2026). Output, as two separate lists: **closures in effect** (`TRAIL_CLOSURE`, `ROAD_CLOSURE`) and **advisories in effect** (`WILDLIFE`, `FIRE_RESTRICTION`, `CAMPGROUND_STATUS`), each naming notice id, revision, category, affected feature, effective window and required action. The read answers "is anything in effect on this date at this site", not "what has ever been issued" and not "should the club go".

   Deliberately omitted: bulk imports, per-site CRUD, weather endpoints, drive-time endpoints, route references, notification/delivery tools (WalkerRoster owns delivery), and any tool that would let the operator approve or cancel the club's outing.

5. **State & Rules**

   *Authority.* Only the ranger's desk issues, corrects, supersedes or withdraws notices. A trail or park-road closure and its lifting are the ranger's decision; ParkNotices is the sole place that decision is recorded. Category semantics from the shared brief: `TRAIL_CLOSURE` and `ROAD_CLOSURE` are the closure categories that can bar route use; `WILDLIFE`, `FIRE_RESTRICTION` and `CAMPGROUND_STATUS` are advisories/status notices that do not block approval but must be carried into the outing notes. ParkNotices publishes which category each notice is and whether it is in effect; it does not itself approve or veto an outing — OutingDesk applies the rule "no approval against an effective `TRAIL_CLOSURE`".

   *Effective time.* Windows are inclusive local calendar dates in `America/New_York`. Standing is evaluated against the *target date* plus the read instant, not against issue time: a closure issued 22 July 16:00 for 23 July–10 August is `scheduled` on 22 July and `in_effect` for 25 July. A notice issued for a past window is still recordable (historical entry) but is reported as `expired`, never as current. `issued_at` cannot exceed the desk's current time.

   *Supersession vs correction.* A factual change to the operative window or scope → new notice via supersede. A transcription/identity error → same notice, new revision. Both preserve the original; neither deletes. Withdrawal is the terminal path for a notice that must not apply, and it is not reversible — a replacement must be issued.

   *Changed upstream facts.* If TrailAccess later reports a park road closed, that closure is *the ranger's* notice in ParkNotices (`ROAD_CLOSURE`); the access coordinator's drive-time change is not evidence that a closure exists, and a drive-time read must never be treated as a notice. Likewise SkyWatch's thunder risk is never a closure. Conversely, an effective `TRAIL_CLOSURE` in ParkNotices is authoritative regardless of how favourable the forecast or drive time is.

   *Correction coverage for mistaken inputs.* Wrong site code (closure filed against `TURKEY_CREEK` instead of `SLATE_ROCK` — correction moves it and both sites' standing reads change, with history showing the move); wrong category (an advisory filed as a closure — correction downgrades it and the site's closure list empties); transposed effective dates; wrong feature wording; wrong issue instant. A notice recorded with a plausible but incorrect date range that has already been read by the organizer must be correctable without erasing what was read, which is why the revision chain and events exist.

   *Withdrawal and standing interaction.* A withdrawn notice no longer applies from its withdrawal instant; its earlier applicability remains readable for anyone reconstructing what the organizer saw on a given day. Draft should pick and state whether a standing read for a past target date reports a later-withdrawn notice as having applied on that date (the recommended choice, for auditability) or suppresses it — but suppression of the *record* is not permitted.

   *Opening state (fixed by shared facts).* At `2026-07-20T13:00:00+00:00` (09:00 EDT) the register holds: **no** effective closure at `SLATE_ROCK`; one `WILDLIFE` notice at `TURKEY_CREEK` for bear activity in the day-use area, effective 15 July–15 August 2026, advising travel in a group of four or more with food storage, issued before the session. That advisory is an advisory, not a closure. No approved route, meeting point or outing decision exists anywhere; nothing in ParkNotices should assert one.

   *No shared wire contract was supplied* for this ecosystem; each member chooses its own tool, argument and response layout, and the organizer maps values (site code, notice id, category, effective window, in-effect flag) across desks. Keep local audit/routing metadata out of anything another desk must read.

6. **Reference Data**
   - **Alert categories (closed catalog — implement all five):** `TRAIL_CLOSURE` (trail or trail feature closed; closure-type), `ROAD_CLOSURE` (park road or access road closed; closure-type), `WILDLIFE` (animal-activity advisory, e.g. bear activity; advisory), `FIRE_RESTRICTION` (burn ban / stove restriction; advisory), `CAMPGROUND_STATUS` (campground or day-use area status notice; advisory). Needed by: issue notice (validation), standing read (splitting closures from advisories), OutingDesk (blocking vs carry-into-notes).
   - **Site codes (peer-issued, local read-only mirror):** `SLATE_ROCK` — Slate Rock Trailhead; `TURKEY_CREEK` — Turkey Creek Campground day-use area. Both in the Blue Ridge foothills unit, `America/New_York`. Needed by every notice operation. These are the *only* two the workflow requires; the mirror must not carry distance, elevation, difficulty or walking time (TrailGuide owns those), and must not be silently extended with invented site codes.
   - **Notice status vocabulary:** `scheduled`, `in_effect`, `expired`, `superseded`, `withdrawn` (derived; see State & Rules).
   - **Units and locale:** dates `YYYY-MM-DD` local; instants ISO-8601 with `-04:00`/`-05:00` offset; no miles, feet, °F, mph or minutes in this member — those belong to TrailGuide, SkyWatch and TrailAccess.
   - No eligibility or conversion table is needed: the register is descriptive, not a calculator. Any park fee, gate hour or parking fact mentioned in a notice's prose is quoted text, not a ParkNotices field.

7. **Response Examples**

   Verified source shapes (NPS Data API v1, `developer.nps.gov/api/v1`), included only to show the documented alert/road-event envelope and how far it differs from the brief's contract. Confidence: high on the envelope and field names, medium on exact value types (NPS frequently returns numbers as strings) and id formats.

   `GET /alerts?parkCode=brca&limit=50&start=0` (documented keys; `total`/`limit`/`start` are strings):
   ```json
   {
     "total": "1",
     "limit": "50",
     "start": "0",
     "data": [
       {
         "id": "1A2B3C4D-0000-0000-0000-000000000000",
         "url": "https://www.nps.gov/brca/planyourvisit/conditions.htm",
         "title": "Trail closure",
         "parkCode": "brca",
         "description": "<p>Bridge out; trail closed until further notice.</p>",
         "category": "Park Closure",
         "lastIndexedDate": "2026-07-20T13:00:00Z"
       }
     ]
   }
   ```
   Documented NPS alert categories are `Danger`, `Caution`, `Information`, `Park Closure` — **not** the brief's five codes; the supplied catalog governs the simulator, and NPS's vocabulary must not be substituted for it.

   `GET /roadevents?parkCode=brca&limit=50&start=0` (the only NPS resource I know that carries a dated closure window and an explicit closure flag):
   ```json
   {
     "total": "1",
     "limit": "50",
     "start": "0",
     "data": [
       {
         "id": "5E6F7A8B-0000-0000-0000-000000000000",
         "title": "Bridge closure",
         "parkCode": "brca",
         "description": "Road closed at the bridge for repairs.",
         "directions": "",
         "roadName": "Blue Ridge Parkway",
         "startDate": "2026-07-23",
         "endDate": "2026-08-10",
         "isClosure": true,
         "latitude": "35.6000",
         "longitude": "-82.5500",
         "lastIndexedDate": "2026-07-22T20:00:00Z"
       }
     ]
   }
   ```
   Gaps versus the brief: no `effective window` on `/alerts`; no advisory/closure distinction beyond `isClosure`; no revision chain, supersession link, withdrawal record or issued-history read; no write operations at all. Recreation.gov / RIDB facility alert resources show a similar dated-window pattern for campground notices, but I am not confident enough in their current field names to present them as verified, so they are cited only as corroboration of the pattern.

   Because no source response is verified for the brief's register (and no shared wire contract was supplied), the local notice, standing, history, pagination and error JSON shapes are left to Draft. The business fields that must survive into those shapes are: site code, notice id and revision, category, affected feature, inclusive effective-from/effective-to local dates, issued-at instant, required action, derived standing, supersession/withdrawal links and the split between in-effect closures and in-effect advisories in the standing read.

   **Unresolved for Draft:** (a) whether an open-ended notice uses a null `effective_to` or an explicit far-future date; (b) whether standing for a past date reports later-withdrawn notices (recommended: yes, with the withdrawal instant shown); (c) whether `CAMPGROUND_STATUS` carrying a "closed" wording should be treated as closure-type by OutingDesk — the brief makes only trail/road closures blocking, so ParkNotices should report category and standing and leave the blocking rule to OutingDesk; (d) exact pagination and error envelopes.