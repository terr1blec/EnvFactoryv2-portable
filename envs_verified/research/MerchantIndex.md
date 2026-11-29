1. **Direction**
   Build **MerchantIndex**, the local dining guide editor's merchant-and-review index for West Asheville, Asheville NC: published merchant profiles (cuisine, neighbourhood, delivery coverage) that a supper-club coordinator compares, plus the editor's gate that turns the coordinator's post-dinner submission into a published, visit-dated review. It fills the "who should we book, and what did we think of them" gap between ClubRoster/SupperDesk (the party) and MenuBoard/TableBook/PackageDesk/DeliveryDesk (what a single merchant sells).

2. **Overview**
   One signed-in operator — the guide's merchant-and-review editor — maintains published merchant profiles, corrects and retires them, and runs the review gate: she records a diner's submitted review (merchant reference, reviewer reference, visit date, rating, text), corrects or discards it while unpublished, publishes it, or withdraws an already-published one with a reason. The coordinator of Haywood Table reads the profile-and-review comparison to shortlist merchants (step 3 of the shared workflow) and, after the Friday 24 July 2026 dinner, submits one review with visit date 2026-07-24, which the editor publishes so it "joins the comparison the next dinner case reads."

   Verified grounding comes from four public merchant/review APIs, used only for field semantics and shape, never blended into a claimed vendor endpoint: **Yelp Fusion API v3** (Business Search, Business Details, Reviews), **Foursquare Places API v3** (`/v3/places/search`, `/v3/places/{fsq_id}`), **Google Places API (New)** Place Details, and **TripAdvisor Content API v1** Location Reviews. No live fetch was possible in this run; facts below are stated from those published documents and anything I could not pin is marked unknown.

   Scope exclusions, stated once: MerchantIndex holds **no** menus, prices, tables, packages, delivery orders, payments, member records or case records. It does not verify that a reviewer actually attended; a review is a published opinion keyed to a stated visit date, not a receipt.

3. **Entities**

   **MerchantProfile** (guide-owned; the record the coordinator compares and the merchant the review attaches to)
   - `merchant_ref` — stable opaque merchant identifier, the key SupperDesk copies onto its case when a merchant is chosen. Vendors key businesses the same way (`business.id`/`alias` in Yelp Fusion, `fsq_id` in Foursquare, `place_id` in Google, `location_id` in TripAdvisor); ours is local and opaque.
   - `name` (string), `street_address` (string), `city`, `state`, `postal_code` (US), `neighborhood` (string; Foursquare exposes `location.neighborhood` as an array of names, Yelp exposes only `location.city/state/zip_code` — so a first-class neighbourhood is a local field grounded in Foursquare's model).
   - `cuisine_categories` — non-empty list of `{alias, title}` pairs drawn from the Yelp category catalog (e.g. `{"alias":"newamerican","title":"New American"}`).
   - `price_band` — integer 1–4 rendered `$`…`$$$$` (Yelp `price` is one of `$`,`$$`,`$$$`,`$$$$`; Foursquare `price` is 1–4).
   - `coordinates` — `{latitude, longitude}` decimals.
   - `delivery_coverage` — `{offers_delivery: bool, radius_km: decimal|null, origin_address: string|null, note: string|null}`. Bellwether Kitchen: `offers_delivery = true`, `radius_km = 5.0`, origin 743 Haywood Road. Yelp's `transactions` array (`delivery`, `pickup`, `restaurant_reservation`) is the only vendor analogue and is boolean-ish, not a radius — **the km radius is a simulator adaptation**.
   - `status` — `published` | `retired`; `published_at`, `updated_at` (UTC instants).
   - Derived aggregates over **published** reviews only: `aggregate_rating` (decimal 1.0–5.0, nullable when `review_count = 0`), `review_count` (int), `latest_visit_date` (date, nullable). Nullability mirrors Google Places (`rating`/`userRatingCount` omitted when unreviewed) and Yelp (`rating` may be absent).

   **Review** (diner-submitted, editor-gated)
   - `review_ref` — stable opaque review identifier; the reference SupperDesk reads back to observe publication.
   - `merchant_ref` (required, must resolve to a published, non-retired profile at publication time).
   - `reviewer` — `{reviewer_ref, display_name}`. `reviewer_ref` is opaque; the Haywood Table coordinator submits under a club/coordinator reference. Vendor analogue: Yelp `user.id`, Google `authorAttribution.displayName`, TripAdvisor `user.username`.
   - `visit_date` — date only, in **America/New_York** (the club's local date). TripAdvisor's review object carries `travel_date` (a date) alongside `published_date`; Yelp and Google carry only a publication timestamp (`time_created`, `publishTime`). So visit-date keying is grounded in TripAdvisor but is the local contract here.
   - `rating` — integer 1–5 (Yelp review `rating`, Google review `rating` and TripAdvisor `rating` are integers; only the *business* aggregate is a float).
   - `text` — free-text body (string, non-empty; Yelp documents a 5,000-character review limit).
   - `status` — `draft` | `published` | `withdrawn`; `submitted_at`, `published_at`, `withdrawn_at` (UTC instants); `withdrawal_reason` (code + note, only when withdrawn).
   - Optional local traceability field `submitted_via_reference` (opaque, e.g. the supper case) — audit only; no peer is obliged to read it.

   **EditorEvent** (append-only audit line: profile registered/corrected/retired/reinstated, review submitted/corrected/published/withdrawn, with actor, instant, before/after of changed fields). Not a vendor record; local.

   Relationships: one MerchantProfile → many Reviews; a Review belongs to exactly one MerchantProfile; the unique published-review key is (`merchant_ref`, `reviewer_ref`, `visit_date`).

4. **Tools** (capabilities and constraints; local names, signatures and envelopes left to Draft)

   - **Discover / compare** (used by the coordinator in step 3, before anything is confirmed)
     - Search published merchant profiles by free text, `neighborhood`, `cuisine_category` alias, and `offers_delivery`; retired profiles excluded by default, readable when named. Yelp's `GET /v3/businesses/search` (term, location/lat-long+radius, categories, price, sort_by, limit ≤ 50, offset) is the model for the filter set — the radius search is *not* ours; we have no geographic search radius, only the profile's declared coverage.
     - Read one merchant profile: full fields plus derived aggregates and delivery coverage.
     - **Compare a shortlist** (2–5 `merchant_ref`s): per merchant return name, neighbourhood, cuisine categories, delivery coverage, `aggregate_rating`, `review_count`, `latest_visit_date`, and that merchant's published reviews as `{review_ref, visit_date, rating, reviewer.display_name, text}` — the read SupperDesk uses to say "Bellwether comes out ahead". Refuses unknown refs; includes retired merchants only with an explicit flag.
     - List a merchant's published reviews (withdrawn excluded by default).
   - **Profile maintenance**
     - Register a merchant profile (name, address, neighbourhood, ≥1 cuisine category, price band, coordinates, delivery coverage) → `merchant_ref`; publication is the registering act (status `published`).
     - Correct a profile (any field, including `delivery_coverage`); each correction appends an EditorEvent and keeps prior values readable.
     - Retire a profile (and reinstate it), which stops new reviews being published against it while keeping its published reviews readable.
   - **Review gate** (the consequential workflow)
     - Record a review submission (merchant_ref, reviewer_ref, display_name, visit_date, rating, text) → `draft` review_ref. **Refusals:** merchant unknown; merchant retired; `visit_date` later than the operator's current America/New_York date (`visit_date_in_future`); rating outside 1–5 or absent; empty text; an existing *published* review for the same (`merchant_ref`, `reviewer_ref`, `visit_date`) (`duplicate_review`).
     - Correct a draft (any field, including visit_date and rating); discard a draft (draft only, never touches the profile's aggregates).
     - Publish a review: re-checks merchant published/non-retired, visit-date-not-future and duplicate key *at the moment of publication*, sets `published_at`, and updates the merchant's `aggregate_rating`, `review_count` and `latest_visit_date`.
     - Withdraw a published review with a reason code and note: the review stays readable with `status = withdrawn`, and the merchant's aggregates are recomputed without it. Replacement is a fresh submission, not an edit.
     - Read one review (any status) and its event history.

   Deliberately omitted: any ranking/leaderboard endpoint, vendor-style photo or hours endpoints, review "helpful" votes, and review-response endpoints — none is needed by this workflow.

5. **State & Rules**

   **Review lifecycle.** `draft → published → withdrawn`, plus `draft → discarded`. Only `published` reviews count toward `aggregate_rating`, `review_count` and `latest_visit_date`, and only `published` reviews appear in the comparison read. Drafts are invisible to any downstream reader — an unsent draft never moves a merchant's standing. A published review is never edited in place: correction is withdraw-then-resubmit, so a value the coordinator already read cannot change underneath her (simulator choice; Yelp does allow authors to edit reviews, which is why this is labelled local).

   **Publication evidence and its scope.** The authorizing evidence is the editor's own recorded submission: a reviewer reference, a visit date, a rating and text, plus a merchant reference that resolves to a live profile. Scope is exactly one merchant × one reviewer × one visit date. MerchantIndex does **not** verify attendance or cross-check the supper case; the visit date is the submitter's assertion and the gate is policy (duplicate, future date, retired merchant), not proof. This matches the brief's framing: a review is a published opinion keyed to a visit date, not a price, table or order.

   **Time rule.** `visit_date` must be ≤ the operator's current local date in America/New_York. At the shared opening instant (2026-07-20T14:00Z = 10:00 EDT on Monday 20 July 2026) a submission for 2026-07-24 is refused with `visit_date_in_future`; it becomes admissible on or after 24 July local. Granularity limit, stated openly: the record is date-only (as TripAdvisor's `travel_date`), so a same-day submission is accepted without asserting that the 19:00 seating already happened. No clock-skew or future-event tolerance is introduced. All timestamps the desk records are UTC instants; all displayed dates are America/New_York.

   **Duplicates and mistaken inputs.** A second *published* review for the same merchant + reviewer + visit date is refused at submission and re-refused at publication (`duplicate_review`). A review published against the wrong merchant, wrong visit date or wrong rating is withdrawn with `wrong_merchant` / `incorrect_visit_date` / `incorrect_rating` and a replacement is submitted; the withdrawn review remains readable and excluded from aggregates. Publishing against a merchant retired between submission and publication is refused (`merchant_retired`), and the draft stays correctable. A draft that is never published has no effect anywhere.

   **Aggregate computation.** `aggregate_rating` = arithmetic mean of the ratings of currently published reviews, rounded to one decimal, `null` when there are none; `review_count` counts published reviews only; `latest_visit_date` = max published `visit_date`. This is a **local rule**, not Yelp's or Google's ranking algorithm, and it does not reproduce Yelp's half-star display convention.

   **Effect the workflow must show.** Before publication, Bellwether Kitchen's comparison row reflects only its seeded reviews. After the editor publishes the 2026-07-24 review, the same comparison read shows the new `review_count`, the recomputed `aggregate_rating` and `latest_visit_date = 2026-07-24` — the observable downstream effect for the next dinner case.

   **Unknowns left to Draft.** Whether a review's text should carry a title field (Yelp and Google do not; TripAdvisor does), whether profile publication should be numbered/versioned rather than corrected-with-audit, and the exact local withdrawal-reason catalog beyond the codes suggested in Reference Data.

6. **Reference Data**

   - **Cuisine categories** (`alias`, `title`; Yelp category catalog, open list, not closed): `newamerican`/New American, `southern`/Southern, `italian`/Italian, `mexican`/Mexican, `pizza`/Pizza, `bbq`/Barbeque, `vegetarian`/Vegetarian, `bakeries`/Bakeries, `cafes`/Cafes, `seafood`/Seafood. Needed to classify and filter profiles in the shortlist comparison.
   - **Neighbourhoods** (local, Asheville-specific, open): West Asheville, Downtown Asheville, River Arts District, North Asheville, South Slope, Montford, Kenilworth. Needed because the comparison is neighbourhood-scoped ("two other West Asheville merchants").
   - **Price bands**: 1→`$`, 2→`$$`, 3→`$$$`, 4→`$$$$` (Yelp/Foursquare semantics).
   - **Rating scales**: review `rating` integer 1–5; `aggregate_rating` decimal 1.0–5.0, nullable.
   - **Units**: `radius_km` decimal kilometres (≥0), `distance` never stored as metres from a search centre (Foursquare's `distance` is a per-query artefact, not a profile field).
   - **Review statuses**: `draft`, `published`, `withdrawn`.
   - **Withdrawal reasons** (local codes): `incorrect_visit_date`, `incorrect_rating`, `wrong_merchant`, `duplicate_submission`, `other` (free-text note always required).
   - **Prerequisite seed data** (fixtures, chosen by Draft, consistent with the shared facts): three published West Asheville merchant profiles — Bellwether Kitchen, 743 Haywood Road, West Asheville, `offers_delivery = true`, `radius_km = 5.0`, cuisine and price band per its published Friday family-style menu, plus two comparison merchants with weaker or absent delivery coverage and lower published ratings; and pre-2026-07-24 published reviews for all three (visit dates in June–early July 2026) so the comparison has rating, review count and visit dates to compare. Seeded aggregates must equal the mean of the seeded published reviews. No review with visit date 2026-07-24 exists at opening. Menus, prices, tables, packages and orders are **not** seeded here — they belong to MenuBoard/TableBook/PackageDesk/DeliveryDesk.

7. **Response Examples**

   Source shapes only; these are **not** MerchantIndex's envelopes, which Draft designs.

   Yelp Fusion v3 Business Details, `GET /v3/businesses/{id}` (documented example fields; note `rating` is a float in half-star steps while individual review ratings are integers):
   ```json
   {
     "id": "WavvLdfdP6g8aZTtbBQHTw",
     "alias": "gary-danko-san-francisco",
     "name": "Gary Danko",
     "image_url": "https://s3-media2.fl.yelpcdn.com/bphoto/...",
     "is_closed": false,
     "url": "https://www.yelp.com/biz/gary-danko-san-francisco",
     "review_count": 5296,
     "categories": [{"alias": "newamerican", "title": "New American"},
                    {"alias": "french", "title": "French"}],
     "rating": 4.5,
     "coordinates": {"latitude": 37.80587, "longitude": -122.42058},
     "transactions": ["restaurant_reservation"],
     "price": "$$$$",
     "location": {"address1": "800 N Point St", "address2": "", "address3": "",
                  "city": "San Francisco", "zip_code": "94109", "country": "US",
                  "state": "CA",
                  "display_address": ["800 N Point St", "San Francisco, CA 94109"]},
     "phone": "+14157492060",
     "display_phone": "(415) 749-2060",
     "distance": 0.0
   }
   ```

   Yelp Fusion v3 Reviews, `GET /v3/businesses/{id}/reviews` (documented: the array is capped at three excerpts, `total` is the full count, `time_created` is a publication timestamp with no visit date):
   ```json
   {
     "reviews": [
       {"id": "xAG4O7l-t1ubbwVAlPnDKg",
        "rating": 5,
        "user": {"id": "W8UK02IDdRS2GL_66fuq6w", "profile_url": "https://www.yelp.com/user_details?userid=...",
                 "image_url": "https://s3-media1.fl.yelpcdn.com/photo/...", "name": "Chris C."},
        "text": "It was a great experience...",
        "time_created": "2019-01-06 19:47:07",
        "url": "https://www.yelp.com/biz/gary-danko-san-francisco?hrid=..."}
     ],
     "total": 5296,
     "possible_languages": ["en", "fr", "es"]
   }
   ```

   Foursquare Places v3 search result (neighbourhood and geocodes are Foursquare's; `distance` is metres from the query centre):
   ```json
   {
     "results": [
       {"fsq_id": "4a8c1b5ef964a5207f0f1fe3",
        "name": "Example Kitchen",
        "categories": [{"id": 13065, "name": "Restaurant", "short_name": "Restaurant",
                        "plural_name": "Restaurants", "icon": {"prefix": "https://...", "suffix": ".png"}}],
        "distance": 231,
        "geocodes": {"main": {"latitude": 40.72309, "longitude": -73.98748}},
        "location": {"address": "123 Main St", "formatted_address": "123 Main St, New York, NY 10002",
                     "locality": "New York", "region": "NY", "postcode": "10002", "country": "US",
                     "neighborhood": ["Lower East Side"]},
        "timezone": "America/New_York"}
     ]
   }
   ```
   (Place Details adds `rating` on a 0–10 scale, `price` 1–4 and `stats.total_ratings` — note the scale differs from Yelp's 1–5 and is **not** reproduced locally.)

   Google Places API (New) Place Details review object (publication time only; integer per-review rating; place-level float rating plus `userRatingCount`):
   ```json
   {
     "rating": 4.4,
     "userRatingCount": 1523,
     "reviews": [
       {"name": "places/ChIJ.../reviews/Ci9D...",
        "relativePublishTimeDescription": "2 weeks ago",
        "rating": 4,
        "text": {"text": "Great family-style dinner...", "languageCode": "en"},
        "originalText": {"text": "Great family-style dinner...", "languageCode": "en"},
        "authorAttribution": {"displayName": "Jane D.",
                              "uri": "https://www.google.com/maps/contrib/...",
                              "photoUri": "https://lh3.googleusercontent.com/..."},
        "publishTime": "2026-06-30T14:22:11Z",
        "flagContentUri": "https://www.google.com/local/review/rap/report?postId=...",
        "googleMapsUri": "https://www.google.com/maps/reviews/data=..."}
     ]
   }
   ```

   TripAdvisor Content API v1 Location Reviews (the only source here that separates a **travel/visit date** from a publication date; `travel_date` is the grounding for our `visit_date`):
   ```json
   {
     "data": [
       {"id": 123456, "lang": "en", "location_id": "89575",
        "published_date": "2026-05-14T12:00:00Z", "rating": 5, "helpful_votes": 2,
        "trip_type": "Couples", "travel_date": "2026-04-30",
        "title": "Wonderful evening", "text": "...",
        "user": {"username": "example_user",
                 "user_location": {"name": "Boston", "id": "12345"},
                 "avatar": {"small": {"url": "..."}}}}
     ]
   }
   ```
   Uncertain: exact optional/omitted members of TripAdvisor review objects and the current Yelp review-array cap should be re-confirmed against the live docs; no fetch was available this run.

   MerchantIndex's own record, list, comparison, pagination and error JSON are **unverified local designs** and are left to Draft; the established business fields and consequences are the ones stated in Entities and State & Rules.