# Research Report — AIC Field Notes: Mobile Exhibit Documentation & Itinerary Environment at the Art Institute of Chicago

## 1. Direction
This is the **first** environment, so there is no gap-vs-existing-environment analysis; the user's guidance is the direction: build a **mobile note-taking + itinerary environment** for documenting museum interactive exhibits **in person at the Art Institute of Chicago**, with photo capture, structured note fields, and itinerary planning. The environment reproduces the **real Art Institute of Chicago public API** (api.artic.edu) as its read-only discovery layer — the exact API that powers the museum's own website and official mobile app (api.artic.edu/docs "Introduction") — and adds an app-layer for notes, photos, and itineraries modeled on the official app's own data structures (aic-mobile-ios README).

## 2. Overview
The environment is a mobile "field notebook" used on-site at the Art Institute. Users discover museum resources through a faithful reproduction of the AIC public API: **artworks**, **exhibitions**, **galleries**, **tours**, **tour stops**, and **mobile sounds** (audio commentary). The official app's signature interaction — the **"Look It Up"** keypad, where you type the 3-digit number printed on a wall label to pull up an artwork's audio and info (archive.artic.edu/new-mobile; aic-mobile-ios "Audio Guide") — is reproduced as a lookup tool keyed on `object_selector_number` (appData.json `audio_commentary[].object_selector_number`). Users then create **Notes** (structured field notes about an encounter with an artwork, exhibition, or interactive station such as JourneyMaker), attach **Photos** with capture metadata, and plan their visit with ordered **Itineraries** whose stops reference real museum resources. All read-only museum data follows AIC API conventions verbatim (snake_case, `id`+`title` on every resource, `null` never empty strings, arrays default `[]`, pagination envelope, `fields`/`ids`/`include` params, IIIF image URLs); all user data is the app layer.

## 3. Entities

### 3.1 Read-only museum resources (reproduced from the AIC public API; api.artic.edu/docs)

**Artwork** — `GET /artworks/{id}` (api.artic.edu/docs #get-artworks-id). Selected fields (all verified against docs examples):
| field | type | notes |
|---|---|---|
| `id` | int | collections-management id |
| `api_model` | string | `"artworks"` |
| `api_link` | string | e.g. `https://api.artic.edu/api/v1/artworks/27992` |
| `title` | string | required on every resource |
| `alt_titles` | string[]\|null | |
| `artist_display` | string\|null | display line incl. nationality/lifespan |
| `artist_title` | string\|null | |
| `artist_id` | int\|null | `_id` suffix convention |
| `date_display` | string\|null | |
| `date_start`/`date_end` | int\|null | parsed numbers |
| `medium_display` | string\|null | |
| `dimensions` | string\|null | |
| `main_reference_number` | string\|null | accession number |
| `department_title` | string\|null | |
| `classification_titles` | string[] | array default `[]` |
| `artwork_type_title` | string\|null | |
| `is_public_domain` | bool | |
| `is_on_view` | bool | |
| `gallery_id`/`gallery_title` | int\|string\|null | links to Gallery |
| `image_id` | string\|null | IIIF identifier; build URL: `{config.iiif_url}/{image_id}/full/843,/0/default.jpg` |
| `alt_image_ids` | string[] | |
| `thumbnail` | object\|null | `{lqip, width, height, alt_text}` (search responses) |
| `timestamp` | string | ISO-8601 with offset, e.g. `2026-02-26T00:32:58-06:00` |

**Exhibition** — `GET /exhibitions/{id}` (docs #get-exhibitions-id). Selected fields: `id`, `api_model` (`"exhibitions"`), `api_link`, `title`, `is_featured` (bool), `position` (int, often `-1`), `short_description`, `description`, `status` (one of `"opening soon"`, `"currently on view"`, `"closing soon"`, `"closed"`), `gallery_id`/`gallery_title`, `department_title`, `start_at`/`end_at` (ISO-8601\|null), `aic_start_at`/`aic_end_at`, `image_id`/`alt_image_ids` (docs: "Exhibitions have images, too"), `image_url`.

**Gallery** — `GET /galleries/{id}` (docs #get-galleries-id). Selected fields: `id`, `api_model` (`"galleries"`), `api_link`, `title` (e.g. `"Gallery 184"`, `"Stock Exchange Trading Room"`), `gallery_id`, `number` (gallery number), `floor` (int or `"LL"`; per docs field table "The level the gallery is on"; appData.json `"floor":1`), `location` (string "lat, lng"), `latitude` (float, e.g. `41.880005810703`), `longitude` (float), `department_title`, `site_id`, `is_closed` (bool; appData.json `"closed":false`), `timestamp`.

**Tour** — `GET /tours/{id}` (docs "Mobile # Tours"; verified verbatim from api-data `json/tours/1023.json`): `id`, `api_model` (`"tours"`), `api_link`, `title`, `image` (URL), `description` (HTML string), `intro` (HTML string), `intro_transcript` (HTML), `weight` (int\|null), `intro_link` (string\|null), `artwork_titles` (string[]), `artist_titles` (string[]), `suggest_autocomplete_boosted`, `suggest_autocomplete_all` (`{input:[...], contexts:{groupings:["title"]}}`), `source_updated_at`, `updated_at`, `timestamp`.

**TourStop** — `GET /tour-stop` / `GET /tour-stop/{id}` (docs: multi-word endpoints hyphenated, e.g. `/tour-stop`). Fields follow AIC conventions plus the appData.json tour_stops model (`{sort, object, audio_id, audio_bumper}`): `id`, `api_model` (`"tour-stop"`), `api_link`, `title`, `tour_id`/`tour_title`, `artwork_id`/`artwork_title`, `object_selector_number` (string — the 3-digit label number), `sort` (int), `audio` (mobile-sounds id), `audio_bumper` (mobile-sounds id), `weight`, `transcript`.

**MobileSound** — `GET /mobile-sounds` (api-data json folder includes `mobile-sounds`; license block "mobile-sounds" in info.json): `id`, `api_model`, `api_link`, `title`, `audio_file_url`, `audio_transcript`, `image_url`, `translations` (array of `{language, title, audio_file_url, audio_transcript}` per appData.json).

### 3.2 App-layer entities (user-generated; this environment's design, following the appData.json object/audio/tour patterns)

**Note** — a structured field note documenting an in-person encounter.
| field | type | default | description |
|---|---|---|---|
| `id` | uuid | generated | |
| `title` | string | required | short title |
| `status` | enum | `"draft"` | `draft` \| `final` |
| `created_at`/`updated_at` | ISO-8601 | now | |
| `observed_at` | ISO-8601 | now | when encountered in museum |
| `artwork_id`/`artwork_title` | int\|null / string\|null | null | soft link (title snapshot) |
| `exhibition_id`/`exhibition_title` | int\|null / string\|null | null | soft link |
| `gallery_id`/`gallery_title`/`floor` | int\|string\|null | null | soft link; floor int or `"LL"` |
| `interaction_type` | enum | `"looking"` | `journeymaker`, `touchscreen_kiosk`, `audio_stop`, `hands_on`, `guided_looking`, `looking`, `other` (see §6) |
| `journeymaker_storyline` | enum\|null | null | `superheroes`, `time_travelers`, `strange_and_wild_creatures` (verified names, §6) |
| `engagement_rating` | int\|null | null | 1–5 |
| `family_friendly` | bool\|null | null | |
| `observations` | string | "" | free text |
| `questions` | string | "" | open questions |
| `tags` | string[] | [] | lowercase normalized |
| `photo_count` | int | 0 | derived |

**Photo** — a captured image attached to a Note (photo capture abstraction; EXIF-style metadata).
`id` (uuid), `note_id`, `filename`, `mime_type` (e.g. `image/jpeg`), `width`, `height`, `size_bytes`, `captured_at` (ISO-8601, default now), `latitude`/`longitude` (float\|null), `orientation` (string\|null), `alt_text`, `image_data` (optional base64 data URL; omitted ⇒ placeholder), `created_at`.

**Itinerary** — a planned visit.
`id` (uuid), `title`, `visit_date` (date), `notes`, `created_at`/`updated_at`, derived: `stop_count`, `completed_stop_count`.

**ItineraryStop** — one ordered stop referencing a museum resource.
`id` (uuid), `itinerary_id`, `position` (int, 0-based), `target_type` (`artwork`\|`exhibition`\|`gallery`\|`tour`\|`interactive_station`), `target_id` (int\|string), `target_title` (snapshot), `planned_arrival_at` (ISO-8601\|null), `duration_minutes` (int, default 45), `status` (`planned`\|`visited`\|`skipped`), `visited_at` (ISO-8601\|null), `note_id` (uuid\|null — note documenting the visit), `notes`.

## 4. Tools
Discovery tools reproduce AIC endpoints; note/photo/itinerary tools are the app layer. Representative excluded source operations (redundant/peripheral): `/agents`, `/places`, `/artworks/{id}/manifest.json`, `/artworks/search` aggregations/facets, `/msearch`, `/autocomplete`, admin/listing CRUD for the app layer.

### Discovery (AIC API — faithful)

1. **search_artworks** — discover artworks to document. Params: `q` (str, optional), `query` (object, optional — ES `term` filters, e.g. `{"term":{"is_public_domain":true}}` or `{"term":{"is_on_view":true}}`), `limit` (int, default 10, max 100, 0 allowed), `page` (int, default 1), `fields` (comma list, optional). Behavior: `/artworks/search`. Return: AIC search envelope (`preference`, `pagination`, `data[]` with `_score`, `is_boosted`, `thumbnail{lqip,width,height,alt_text}`, `timestamp`), `info`, `config`. Errors: `limit`>100 or pagination beyond 10,000 → error (docs "Pagination").

2. **get_artworks** — batch detail. Params: `ids` (comma-separated int list, required), `fields` optional. Behavior: `/artworks?ids=` multi-id (docs Best Practices "Batch detail queries with the multi-id parameter"). Return: `data[]` of Artwork. Errors: unknown id → entry `null`-ish/omitted per API behavior; empty ids → error.

3. **get_artwork** — single detail. Params: `artwork_id` (int, required), `fields` optional. Behavior: `/artworks/{id}`. Return: `data` Artwork + `info` + `config` (config includes `iiif_url` for building image URLs). Errors: nonexistent id → not-found error.

4. **search_exhibitions** — find exhibitions on view. Params: `q`, `status` (enum: `opening soon`\|`currently on view`\|`closing soon`\|`closed`, optional), `limit`, `page`, `fields`. Behavior: `/exhibitions/search` with `query[term][status]=...`. Return: search envelope with Exhibition summaries.

5. **get_exhibition** — Params: `exhibition_id` (int). Return: `data` Exhibition (includes `short_description`, `status`, `gallery_title`, `start_at`/`end_at`, `image_id`). Errors: not found.

6. **search_galleries** — find galleries by name/number. Params: `q`, `limit`, `page`, `fields`. Return: Gallery search envelope.

7. **get_gallery** — Params: `gallery_id` (int). Return: `data` Gallery (lat/long, floor, number, `is_closed`). Errors: not found.

8. **get_tours** — list audio tours. Params: `limit`, `page`, `fields`. Return: `data[]` Tour summaries.

9. **get_tour** — Params: `tour_id` (int). Behavior: `/tours/{id}` including embedded `tour_stops` (each with `object_selector_number`, `artwork_title`, `audio`, `audio_bumper`, `sort`). Return: `data` Tour. Errors: not found.

10. **look_up_selector** — the app's "Look It Up" keypad. Params: `selector_number` (string, 3-digit, e.g. `"410"`; accepts `410`/`0410`). Behavior: matches `object_selector_number` across tour stops (the numbers printed next to artworks; aic-mobile-ios Audio Guide). Return: `{matches:[{artwork_id, artwork_title, tour_id, tour_title, audio:{id,title,audio_file_url,audio_transcript}, gallery_title}]}` — all matches (same artwork may appear on multiple tours). Errors: no match → empty `matches` (not an error), matching the app's "no results" behavior.

### Notes & photos (app layer)

11. **create_note** — params: `title` (required), `observed_at` (default now), `artwork_id`/`exhibition_id`/`gallery_id` (optional; env resolves and snapshots titles, floor), `interaction_type`, `journeymaker_storyline`, `engagement_rating` (1–5), `family_friendly`, `observations`, `questions`, `tags` (string[]), `status` (default `draft`). Return: full Note. Errors: missing title; rating outside 1–5; unknown linked resource id → warning but note still created with snapshot `null`.

12. **get_note** — params: `note_id`. Return: Note + `photos[]`.

13. **list_notes** — params: `tag`, `interaction_type`, `min_rating`, `date_from`, `date_to`, `has_photos` (bool), `status`. Return: `{notes:[...], total}` newest first.

14. **update_note** — params: `note_id` + any mutable fields (partial). Setting `status=final` requires non-empty `observations` or `photo_count>0` (see §5). Return: updated Note.

15. **delete_note** — params: `note_id`. Cascades photos; unlinks from itinerary stops (`note_id=null`). Return: `{deleted: true, id}`.

16. **add_photo** — params: `note_id` (required), `mime_type`, `width`, `height`, `size_bytes`, `captured_at` (default now), `latitude`/`longitude`, `orientation`, `alt_text`, `image_data` (base64 data URL, optional). Behavior: simulates camera capture; enforces max 12 photos/note. Return: Photo. Errors: unknown note; mime not `image/*`; over photo limit.

17. **remove_photo** — params: `note_id`, `photo_id`. Return: `{removed: true}`.

18. **export_notes** — params: `format` (`json` default). Return: `{exported_at, notes:[...]}` full records incl. photos (JSON download equivalent).

### Itinerary (app layer)

19. **create_itinerary** — params: `title` (required), `visit_date` (date, required), `notes`. Return: Itinerary.

20. **get_itinerary** — params: `itinerary_id`. Return: Itinerary + `stops[]` ordered by `position`.

21. **list_itineraries** — params: `date_from`/`date_to` optional. Return: `{itineraries:[...]}`.

22. **add_itinerary_stop** — params: `itinerary_id`, `target_type`, `target_id` (int for artwork/exhibition/gallery/tour; string for interactive_station), `planned_arrival_at`, `duration_minutes` (default 45), `notes`. Behavior: appends at end (position = current count); if target is a museum resource, resolves + snapshots `target_title` (and gallery/floor for artworks). Return: ItineraryStop. Errors: unknown target_id for museum types → error; duplicates allowed.

23. **reorder_itinerary_stops** — params: `itinerary_id`, `ordered_ids` (uuid[]). Behavior: renumbers positions 0..n-1. Return: reordered `stops[]`. Errors: id set mismatch.

24. **update_itinerary_stop** — params: `stop_id`, any of `planned_arrival_at`, `duration_minutes`, `notes`, `status` (`planned`\|`skipped`). Return: ItineraryStop.

25. **mark_itinerary_stop_visited** — params: `stop_id`, `visited_at` (default now), `note_id` (optional link). Behavior: sets `status=visited`; if `note_id` given, validates the note exists. Return: ItineraryStop. Errors: unknown note_id.

26. **remove_itinerary_stop** — params: `itinerary_id`, `stop_id`. Renumbers remaining stops. Return: `{removed: true}`.

27. **delete_itinerary** — params: `itinerary_id`. Cascades stops; does not delete linked notes. Return: `{deleted: true, id}`.

28. **export_itinerary** — params: `itinerary_id`. Return: full itinerary JSON incl. stops, planned/visited times, linked note titles (markdown itinerary text also derivable).

## 5. State & Rules
- **AIC API envelope** (docs "Conventions"): all fields lowercase snake_case; every resource has `id` and `title`; single id refs end `_id`, plural `_ids`, title refs `artist_title`/`classification_titles`; **never emit empty strings — only `null`**; arrays default `[]` not `null`; numbers/booleans parsed as real types.
- **Pagination** (docs): `page` 1-based default 1; `limit` default 12, max 100, `limit=0` returns `pagination.total` only; search cannot exceed 10,000 records; response always includes `pagination{total,limit,offset,current_page,total_pages,prev_url,next_url}`; `info{license_text,license_links,version}`; `config{iiif_url,website_url}`.
- **Image URLs** (docs "IIIF Image API"): `https://www.artic.edu/iiif/2/{image_id}/full/843,/0/default.jpg`; derive base from `config.iiif_url`, never hardcode.
- **Selector lookup** (aic-mobile-ios Audio Guide): numbers are the 3-digit `object_selector_number` on wall labels; lookup is exact match, zero-padded to 3 digits; an artwork can appear in multiple tours ⇒ return all matches.
- **Note lifecycle**: `draft` → `final`; `final` requires at least one non-empty `observations`/`questions` or ≥1 photo; deleting a note cascades photos and clears `note_id` on any itinerary stop.
- **Photo rules**: max 12 per note; `captured_at` defaults to `observed_at` if later? (no — defaults to now); photos are immutable except deletion (no update tool); `image_data` optional so the env works without real images.
- **Itinerary rules**: `visit_date` required; stops ordered by `position` (0-based, renumber on insert/remove/reorder); status transitions `planned → visited|skipped`; `visited` sets `visited_at`; a stop may link to at most one note; completed when all stops `visited`/`skipped`; deleting an itinerary does not delete notes.
- **Temporal rules**: `planned_arrival_at` should fall on `visit_date` (env warns otherwise); `observed_at` cannot be in the future; `status` of exhibitions is time-based (e.g. `start_at` ≤ now ≤ `end_at` ⇒ `currently on view`).
- **Error convention**: AIC's error envelope is not publicly documented verbatim; the env returns a conventional `{"error": {"code": "...", "message": "..."}}` and keeps AIC semantics (not-found, `limit`>100, deep pagination, invalid query) with messages mirroring the docs' descriptions.

## 6. Reference Data (seed the environment with 10–20 realistic entries per table; ids verified from api.artic.edu docs / api-data repo unless noted)

**artworks** (verified ids from docs examples; accession numbers only where confident, else `null` per API convention):
| id | title | artist_display | date_display | main_reference_number | is_public_domain |
|---|---|---|---|---|---|
| 27992 | A Sunday on La Grande Jatte — 1884 | Georges Seurat | 1884–86 | 1926.224 | true |
| 28560 | The Bedroom | Vincent van Gogh | 1889 | 1926.200 | true |
| 24645 | Under the Wave off Kanagawa (The Great Wave) | Katsushika Hokusai | c. 1830/36 | 1925.3058 | true |
| 16568 | Water Lilies | Claude Monet | 1906 | 1933.455 | true |
| 16571 | Arrival of the Normandy Train, Gare Saint-Lazare | Claude Monet | 1877 | 1922.431 | true |
| 64818 | Stacks of Wheat (End of Summer) | Claude Monet | 1890/91 | 1933.1152 | true |
| 129884 | Starry Night and the Astronauts | Alma Thomas | 1972 | — | false |
| 75644 | Coronation Stone of Motecuhzoma II (Stone of the Five Suns) | Aztec | 1503 | — | true |
| 4 | Priest and Boy | Lawrence Carmichael Earle | n.d. | 1880.1 | true |
| 99652 | St. Joseph and Christ Child | — | — | — | — |
| 46875 | Profile of Mary Reynolds with Jewel | Marcel Duchamp | 1940 | — | false |

**exhibitions** (ids/titles verbatim from docs examples; status/gallery illustrative):
| id | title | status | department_title |
|---|---|---|---|
| 5 | Manet and the Sea | closed | European Painting |
| 3251 | Four Followers of Caravaggio | closed | European Painting |
| 3365 | John Massey: Cartón de Venezuela | closed | — |
| 7613 | Photographs by Walter Peterhans | closed | Photography |
| 7614 | Art Student's League: Exhibition by New Members | closed | — |
| 7615 | American Glass | closed | Decorative Arts |
| (seed-only) | Van Gogh's Bedrooms (2016) | closed | European Painting |
| (seed-only) | Andy Warhol—From A to B and Back Again (2019) | closed | Contemporary Art |

**galleries** (verified ids from docs: 2, 346, 2705, 23998, 23999; remaining rows use real gallery numbers, ids marked seed):
| id | title | floor | latitude | longitude |
|---|---|---|---|---|
| 23999 | Gallery 184 | 1 | 41.880005810703 | -87.622309160161 |
| 23998 | Gallery 183 | 1 | 41.880125632037 | -87.622315865683 |
| 2705 | Gallery 59 | 1 | — | — |
| 346 | Stock Exchange Trading Room | 1 | 41.879565 | -87.623865 |
| 2 | East Garden at Columbus Drive | LL | 41.880643 | -87.621179 |
| (seed) | Gallery 201 (Impressionism) | 2 | 41.879647 | -87.623768 |
| (seed) | Gallery 211 (Impressionism) | 2 | 41.879520 | -87.623600 |
| (seed) | Gallery 240 (Post-Impressionism) | 2 | 41.879900 | -87.624000 |
| (seed) | Gallery 262 (European Decorative Arts) | 1 | 41.879200 | -87.624300 |
| (seed) | Gallery 271 (American Art) | 1 | 41.879800 | -87.623200 |
| (seed) | Gallery 291 (Modern Art) | 1 | 41.879400 | -87.622900 |
| (seed) | Gallery 351 (Architecture and Design) | 1 | 41.880100 | -87.624600 |

**tours & tour stops** (tour 1023 verified verbatim from api-data `tours/1023.json`; selector numbers are 3-digit label numbers per app model):
- Tour 1023 — **The Architecture Tour** — `intro`/`intro_transcript` recorded; `artwork_titles:["Chicago Stock Exchange Trading Room: Reconstruction at the Art Institute of Chicago"]`, `artist_titles:["Adler & Sullivan, Architects"]`. Additional real tour ids in seed: 1000, 2193, 2352, 3246, 3906, 4197, 4219, 4235, 4405 (titles resolved from live API).
- Stops (seed): stop `{sort:0, object_selector_number:"410", artwork:"Chicago Stock Exchange Trading Room: Reconstruction", audio:"The Stock Exchange Trading Room", audio_bumper:"Now, head to the Modern Wing"}`; stop `{sort:1, object_selector_number:"411", artwork:"Arch of Honor", ...}`; plus stops for the Ando Gallery, Michigan Avenue entrance, Rice Building, Modern Wing (real tour content areas per the tour intro's mentions of the Ando Gallery and city-of-a-city framing).

**mobile_sounds** (seed): `{id:1027, title:"Introduction to Tour", audio_file_url, audio_transcript:"This is an introduction."}` (appData.json shape); plus one audio per Architecture Tour stop above, each with `audio_transcript` (1–2 sentences), and a Spanish translation entry (`{language:"es", ...}`) per the translations model.

**interactive_stations** (verified AIC interactives; the app's `interaction_type` enum values trace here):
| key | name | location | type | verified source |
|---|---|---|---|---|
| journeymaker | JourneyMaker interactive touch tables | Ryan Learning Center, Modern Wing | touch table, choose-your-own-adventure | artic.edu; bwco.info |
| journeymaker_storyline | Superheroes | JourneyMaker | storyline | bwco.info; journeymaker-client |
| journeymaker_storyline | Time Travelers | JourneyMaker | storyline | bwco.info |
| journeymaker_storyline | Strange and Wild Creatures | JourneyMaker | storyline | bwco.info |
| audio_stop | "Look It Up" selector keypad / audio tours | throughout museum | audio | aic-mobile-ios; archive.artic.edu/new-mobile |
| touchscreen_kiosk | Custom iPad kiosks (Ideum) | in-gallery | touchscreen | public gallery documentation |
| hands_on | JourneyMaker drawing & writing prompts | Ryan Learning Center | hands-on | AIC press release (2016) |

## 7. Response Examples
All museum-layer examples are verbatim from api.artic.edu/docs (or api-data repo) — reproduce these shapes exactly.

**Pagination block** (docs #pagination):
```json
{"pagination":{"total":112773,"limit":12,"offset":24,"current_page":3,"total_pages":9398,
"prev_url":"https://api.artic.edu/api/v1/artworks?page=2&limit=12",
"next_url":"https://api.artic.edu/api/v1/artworks?page=4&limit=12"},"data":[]}
```

**GET /artworks (docs, elided per source)**:
```json
{"pagination":{"total":131066,"limit":2,"offset":0,"total_pages":65533,"current_page":1,
"next_url":"https://api.artic.edu/api/v1/artworks?page=2&limit=2"},
"data":[{"id":99652,"api_model":"artworks","api_link":"https://api.artic.edu/api/v1/artworks/99652",
"is_boosted":false,"title":"St. Joseph and Christ Child","alt_titles":null,...},
{"id":46875,"api_model":"artworks","api_link":"https://api.artic.edu/api/v1/artworks/46875",
"is_boosted":false,"title":"Profile of Mary Reynolds with Jewel","alt_titles":null,...}],
"info":{"license_text":"The `description` field in this response is licensed under a Creative Commons Attribution 4.0 Generic License (CC-By) and the Terms and Conditions of artic.edu. All other data in this response is licensed under a Creative Commons Zero (CC0) 1.0 designation and the Terms and Conditions of artic.edu.",
"license_links":["https://creativecommons.org/publicdomain/zero/1.0/","https://www.artic.edu/terms"],
"version":"1.14"},
"config":{"iiif_url":"https://www-test.artic.edu/iiif/2","website_url":"https://www-test.artic.edu"}}
```

**GET /artworks/search?q=monet (docs)** — `data[]` items carry `_score`, `is_boosted`, `thumbnail{lqip,width,height,alt_text}`, `timestamp`; e.g. `{"_score":122.00677,"id":16568,"api_model":"artworks","api_link":".../artworks/16568","is_boosted":true,"title":"Water Lilies","thumbnail":{"lqip":"data:image/gif;base64,...","width":8808,"height":8460,"alt_text":"Painting of a pond seen up close spotted with thickly painted pink and white water lilies..."},"timestamp":"2026-02-26T00:32:58-06:00"}`.

**GET /galleries?limit=2 (docs)**:
```json
{"pagination":{"total":179,"limit":2,"offset":0,"total_pages":90,"current_page":1,
"next_url":"https://api.artic.edu/api/v1/galleries?page=2&limit=2"},
"data":[{"id":23999,"api_model":"galleries","api_link":"https://api.artic.edu/api/v1/galleries/23999",
"title":"Gallery 184","latitude":41.880005810703,"longitude":-87.622309160161,...},
{"id":23998,"api_model":"galleries","api_link":"https://api.artic.edu/api/v1/galleries/23998",
"title":"Gallery 183","latitude":41.880125632037,"longitude":-87.622315865683,...}],
"info":{"license_text":"The data in this response is licensed under a Creative Commons Zero (CC0) 1.0 designation and the Terms and Conditions of artic.edu.",
"license_links":["https://creativecommons.org/publicdomain/zero/1.0/","https://www.artic.edu/terms"],
"version":"1.14"},
"config":{"iiif_url":"https://www-test.artic.edu/iiif/2","website_url":"https://www-test.artic.edu"}}
```

**GET /tours/1023 (api-data repo, verbatim fields)**:
```json
{"id":1023,"api_model":"tours","api_link":"https://api.artic.edu/api/v1/tours/1023",
"title":"The Architecture Tour",
"image":"http://aic-mobile-tours.artic.edu/sites/default/files/tour-images/IM016907_008_reduced.jpg",
"description":"<p>Uncover the secrets of the museum\u2019s storied architecture.</p>\n",
"intro":"<p>The Art Institute of Chicago reaches across eight separate buildings covering 1 million square feet...</p>\n",
"weight":null,"intro_link":null,
"intro_transcript":"<p>ERIN HOGAN: I just think about, like, Chicago trying to prove itself...</p>\n",
"artwork_titles":["Chicago Stock Exchange Trading Room: Reconstruction at the Art Institute of Chicago"],
"artist_titles":["Adler & Sullivan, Architects"],
"suggest_autocomplete_boosted":"The Architecture Tour",
"suggest_autocomplete_all":{"input":["The Architecture Tour"],"contexts":{"groupings":["title"]}},
"source_updated_at":null,"updated_at":"2024-11-21T23:05:43-06:00",
"timestamp":"2025-02-16T02:21:11-06:00"}
```

**IIIF image URL construction (docs)**: `https://www.artic.edu/iiif/2/2d484387-2509-5e8e-2c43-22f9981972eb/full/843,/0/default.jpg` from `{config.iiif_url}/{image_id}/full/843,/0/default.jpg`.

**App-layer example — create_note returns**:
```json
{"note":{"id":"9f1c2b3e-...","title":"JourneyMaker with the kids","status":"draft",
"created_at":"2026-03-14T10:32:00-06:00","updated_at":"2026-03-14T10:32:00-06:00",
"observed_at":"2026-03-14T10:15:00-06:00",
"artwork_id":27992,"artwork_title":"A Sunday on La Grande Jatte — 1884",
"exhibition_id":null,"exhibition_title":null,
"gallery_id":23999,"gallery_title":"Gallery 184","floor":1,
"interaction_type":"journeymaker","journeymaker_storyline":"superheroes",
"engagement_rating":5,"family_friendly":true,
"observations":"Chose the Superheroes storyline; the kids matched Seurat's figures to powers.",
"questions":"How does the touch table choose artworks across departments?",
"tags":["family","journeymaker","impressionism"],"photo_count":2}}
```

**App-layer example — get_itinerary returns**:
```json
{"itinerary":{"id":"it-77","title":"Saturday family visit","visit_date":"2026-03-14",
"notes":"Enter Michigan Ave, end at Modern Wing.","stop_count":3,"completed_stop_count":1,
"stops":[
{"id":"st-1","position":0,"target_type":"gallery","target_id":23999,"target_title":"Gallery 184",
 "planned_arrival_at":"2026-03-14T10:00:00-06:00","duration_minutes":45,"status":"visited",
 "visited_at":"2026-03-14T10:12:00-06:00","note_id":"9f1c2b3e-...","notes":null},
{"id":"st-2","position":1,"target_type":"tour","target_id":1023,"target_title":"The Architecture Tour",
 "planned_arrival_at":"2026-03-14T10:45:00-06:00","duration_minutes":60,"status":"planned",
 "visited_at":null,"note_id":null,"notes":"Start at the Stock Exchange Trading Room"},
{"id":"st-3","position":2,"target_type":"interactive_station","target_id":"journeymaker",
 "target_title":"JourneyMaker (Ryan Learning Center)",
 "planned_arrival_at":"2026-03-14T11:45:00-06:00","duration_minutes":30,"status":"planned",
 "visited_at":null,"note_id":null,"notes":null}]}}
```