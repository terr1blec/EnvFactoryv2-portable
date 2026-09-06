# AIC Art Lab — Jupyter Data-Science Environment for the Art Institute of Chicago API

## 1. Direction

A Python/Jupyter data-science environment that faithfully reproduces the Art Institute of Chicago (AIC) public API — `https://api.artic.edu/api/v1/` — and ships notebook, plotting, and generative-art tooling for prototyping an interactive visualization of collection data: mediums, dates, and provenance. As the first environment in the catalogue, it opens the cultural-heritage / GLAM open-data analytics domain, which no existing environment covers.

## 2. Overview

The environment reproduces the AIC API's core collection resources — **Artwork**, **Agent** (artists/makers), **Place** (TGN-reconciled geographies), and **Exhibition** — with the exact JSON envelopes (`data`, `info`, `config`, `pagination`), field names, and conventions of the live API. It runs on a Jupyter notebook (IPython) kernel with preinstalled `requests`, `pandas`, `numpy`, `matplotlib`, `plotly`, `Pillow`, `scikit-learn`, `networkx`, and `ipywidgets`, and exposes a small domain client (`aic_*` tools) plus data-science/generative helpers. The AIC API has no authentication; anonymous clients are throttled to 60 requests/minute, and images are served separately via an IIIF Image API 2.0 endpoint whose base URL is returned in every response's `config.iiif_url` [AIC Docs: Quick Start, Authentication, Images](https://api.artic.edu/docs/). The core workflow the environment supports: (1) search/facet the collection by medium, department, style, and date ranges; (2) pull detailed records with `provenance_text` and `exhibition_history`; (3) resolve artists (agents) and provenance cities (places with coordinates); (4) fetch artwork images via IIIF for thumbnails, palette extraction, and generative montages; (5) assemble everything into `pandas` DataFrames and interactive `plotly`/`matplotlib` figures.

## 3. Entities

All entities and fields below are the AIC API's own resources and fields, from the official field reference [data-aggregator `docs/.sections/fields.md`](https://github.com/art-institute-of-chicago/data-aggregator/blob/develop/docs/.sections/fields.md) and live responses. Every record carries `id`, `api_model`, `api_link`; all timestamps are ISO 8601 with timezone offset. Conventions: scalar fields that are empty return `null` (never `""`); array fields return `[]` (never `null`) [AIC Docs: Conventions](https://api.artic.edu/docs/).

### 3.1 Artwork
The central resource; every response for it also carries `info` (license) and `config` (iiif_url, website_url) blocks. Source: `fields.md → Artworks`; full default record example: `json/artworks/4.json` in [api-data](https://github.com/art-institute-of-chicago/api-data).

| Field | Type | Default | Description (paraphrased from official docs) |
|---|---|---|---|
| `id` | integer | — | Unique identifier from the collections system |
| `api_model` | string | `"artworks"` | REST API resource type |
| `api_link` | string | — | REST API link for this resource |
| `title` | string | — | Name of the resource |
| `alt_titles` | array\|null | null | Alternate names for the work |
| `main_reference_number` | string | — | Accession number assigned upon acquisition (e.g. `"1926.224"`) |
| `is_boosted` | boolean | false | Whether this document is boosted in search |
| `thumbnail` | object\|null | null | `{lqip, width, height, alt_text}` — IIIF thumbnail metadata |
| `date_start` | number\|null | null | Year beginning the creation period |
| `date_end` | number\|null | null | Year ending the creation period |
| `date_display` | string\|null | null | Curator-written display date (preferred for display, e.g. `"1884–86, border added 1888–89"`) |
| `date_qualifier_title` / `date_qualifier_id` | string / integer | null | Qualifier for the date (e.g. "Artist's working dates") |
| `artist_display` | string\|null | null | Readable creator line incl. nationality + lifespan (e.g. `"Alma Thomas\nAmerican, 1891–1978"`) |
| `artist_id` / `artist_title` | integer / string | null | Preferred artist/culture |
| `artist_ids` / `artist_titles` / `alt_artist_ids` | array | [] | All / alternate artists |
| `place_of_origin` | string\|null | null | Where creation/design/production took place |
| `description` / `short_description` | string\|null | null | Long/short explanatory text |
| `dimensions` | string\|null | null | Free-form house-style dimensions (e.g. `"207.5 × 308.1 cm (81 3/4 × 121 1/4 in.)"`) |
| `dimensions_detail` | array | [] | Per-section `{depth,width,height,diameter,clarification}` in cm |
| `medium_display` | string\|null | null | Substances/materials used (e.g. `"Oil on canvas"`) |
| `inscriptions` | string\|null | null | Physical markings on the work |
| `credit_line` | string\|null | null | How the work came into the collection |
| `provenance_text` | string\|null | null | **Ownership/collecting history**; free-form house style, semicolon-separated transfer events |
| `publication_history` / `exhibition_history` | string\|null | null | Where the work was published / exhibited |
| `catalogue_display` | string\|null | null | Catalogues raisonnés including the work |
| `edition` | string\|null | null | Edition number |
| `publishing_verification_level` | string | — | e.g. `"Web Basic"` |
| `fiscal_year` / `fiscal_year_deaccession` | number\|null | null | Acquisition/deaccession fiscal year |
| `is_public_domain` | boolean | false | Public-domain status (drives image-use policy) |
| `is_zoomable` / `max_zoom_window_size` | boolean / number | — | Zoom display rules |
| `copyright_notice` | string\|null | null | Copyright notice for the work |
| `has_multimedia_resources` / `has_educational_resources` / `has_advanced_imaging` | boolean | false | Asset flags |
| `colorfulness` | float | — | Unbounded positive colorfulness measure |
| `color` | object\|null | null | Dominant HSL color `{h,l,s,percentage,population}` |
| `latitude` / `longitude` / `latlon` | number / number / string | null | Gallery location of the work |
| `is_on_view` | boolean | false | Whether the work is on display |
| `on_loan_display` | string\|null | null | Loan details |
| `gallery_title` / `gallery_id` | string / number | null | In-museum location |
| `nomisma_id` | string\|null | null | Nomisma coin database id |
| `artwork_type_title` / `artwork_type_id` | string / number | null | Kind of object (e.g. "Painting", "Drawing and Watercolor") |
| `department_title` / `department_id` | string / string | null | Curatorial department (e.g. "Painting and Sculpture of Europe") |
| `category_ids` / `category_titles` | array | [] | Categories |
| `term_titles` | array | [] | Taxonomy tags |
| `style_id` / `style_title` / `style_ids` / `style_titles` | string / string / array / array | — | Style terms (e.g. "Pointillism", "Post-Impressionism") |
| `classification_id` / `classification_title` / `classification_ids` / `classification_titles` | string / string / array / array | — | Classification terms (e.g. "oil on canvas", "paint", "oil paintings (visual works)") |
| `subject_id`/`subject_title`/`subject_ids`/`subject_titles` | — | — | Subject terms |
| `material_id`/`material_title`/`material_ids`/`material_titles` | — | — | Material terms (e.g. "paper (fiber product)", "watercolor") |
| `technique_id`/`technique_title`/`technique_ids`/`technique_titles` | — | — | Technique terms |
| `theme_titles` | array | [] | Thematic publish categories |
| `image_id` | uuid\|null | null | Preferred IIIF image identifier |
| `alt_image_ids` | array | [] | Non-preferred images |
| `document_ids` / `sound_ids` / `video_ids` / `text_ids` / `section_ids` / `section_titles` / `site_ids` | array | [] | Related assets |
| `source_updated_at` / `updated_at` / `timestamp` | ISO 8601 | — | Source / aggregator / index update times |

### 3.2 Agent
A person or organization; in the API this includes artists. Source: `fields.md → Agents`; example: `GET /agents/44708` (Alma Thomas).

| Field | Type | Description |
|---|---|---|
| `id`, `api_model` (`"agents"`), `api_link` | — | Standard identifiers |
| `title` | string | Name |
| `sort_title` | string | Sortable name, last name first (e.g. `"Thomas, Alma"`) |
| `alt_titles` | array\|null | Alternate names (e.g. `["Alma W. Thomas", "Alma Woodsey Thomas"]`) |
| `is_artist` | boolean | Whether the agent is an artist (has artwork relations) |
| `birth_date` / `death_date` | number\|null | Lifespan years (e.g. 1891 / 1978) |
| `description` | string\|null | Biographical text (may contain HTML) |
| `ulan_id` | number\|null | Getty ULAN identifier |
| `source_updated_at`, `updated_at`, `timestamp` | ISO 8601 | Timestamps |

### 3.3 Place
A geographic location, reconciled to Getty TGN; used to geolocate provenance chains. Source: `fields.md → Places`; examples: `GET /places/33519` (Sana'a, 15.4, 44.2333), `GET /places/-2147483613` (Peoria, 40.683, -89.583). Note place ids can be negative integers.

| Field | Type | Description |
|---|---|---|
| `id`, `api_model` (`"places"`), `api_link` | — | Standard identifiers |
| `title` | string | Place name (e.g. `"Peoria"`, `"Zürich"`) |
| `tgn_id` | number\|null | Getty Thesaurus of Geographic Names id |
| `latitude` / `longitude` | number\|null | Coordinates (present in live responses) |
| `source_updated_at`, `updated_at`, `timestamp` | ISO 8601 | Timestamps |

### 3.4 Exhibition
An organized presentation of artworks. Source: `fields.md → Exhibitions`; example: `json/exhibitions/5.json` (Manet and the Sea) in api-data.

| Field | Type | Description |
|---|---|---|
| `id`, `api_model` (`"exhibitions"`), `api_link` | — | Standard identifiers |
| `title` | string | Name (e.g. `"Manet and the Sea"`) |
| `is_featured` | boolean | Featured on website |
| `position` | number | Featured ordering |
| `short_description` | string\|null | Brief description |
| `web_url` / `image_url` | string\|null | Website / hero image URLs |
| `status` | string | `"Open"` or `"Closed"` |
| `aic_start_at` / `aic_end_at` | ISO 8601\|null | Opening/closing datetimes |
| `gallery_id` / `gallery_title` | number / string | Main housing gallery |
| `artwork_ids` / `artwork_titles` | array | Artworks in the exhibition (join key to Artwork) |
| `artist_ids` | array | Artist agent ids shown |
| `site_ids` | array | Related microsites |
| `image_id` / `alt_image_ids` | uuid / array | Exhibition images |
| `document_ids` | array | Documentation assets |
| `source_updated_at`, `updated_at`, `timestamp` | ISO 8601 | Timestamps |

## 4. Tools

26 tools. The `aic_*` client tools reproduce the AIC API endpoints verbatim (envelope, params, pagination); the `viz_*`/data helpers are environment-provided (clearly noted) and built on the reproduced data. All HTTP tools raise `aic.ApiError(status, message)` on non-2xx and enforce the throttling/pagination rules in §5.

### AIC API client (faithful reproduction)

**1. `aic_get_artwork(artwork_id, fields=None)`** — Use case: pull a single artwork's full record (dates, medium, provenance). Reproduces `GET /artworks/{id}`. `fields`: comma-separated string or list of field names to return (e.g. `"id,title,date_display,medium_display,provenance_text"`). Returns the full envelope dict `{"data": {...}, "info": {...}, "config": {...}}`. Errors: `404` unknown id; `400` malformed id.

**2. `aic_get_artworks(ids, fields=None)`** — Use case: batch-fetch many records in one request. Reproduces `GET /artworks?ids=27992,28560&fields=...`. `ids`: list or comma-separated string (≤100). Returns listing envelope with `pagination` + `data` list [AIC Docs: Best Practices — batch detail queries with `?ids=`].

**3. `aic_search_artworks(q=None, query=None, fields=None, sort=None, facets=None, size=10, from_=0, page=None, limit=None)`** — Use case: the primary discovery/analysis tool (full-text search, ES-DSL filters, date ranges, facets). Reproduces `GET /artworks/search` (also POST-compatible). Params: `q` full-text query string (e.g. `"monet"`); `query` dict of Elasticsearch Query DSL (e.g. `{"term": {"is_public_domain": True}}`, `{"range": {"date_start": {"gte": 1800, "lte": 1900}}}`); `fields`; `sort` (string or `{"field": {"order": "desc"}}`); `facets` comma-separated field list for count aggregations (e.g. `"department_title,classification_titles"`); pagination via `size`/`from_` (ES conventions), with `page`/`limit` accepted as convenience (mapped to `from`/`size`). Returns search envelope: `{"preference": null, "pagination": {...}, "data": [...], "info": {...}, "config": {...}, "aggregations": {...}?}`. Errors: `400` on invalid ES query syntax; `400` when `from_ + size > 10000`.

**4. `aic_get_agent(agent_id, fields=None)`** — `GET /agents/{id}`. Use case: resolve an artist (from `artist_id`) to lifespan/bio for date analyses.

**5. `aic_search_agents(q=None, query=None, fields=None, sort=None, facets=None, size=10, from_=0)`** — `GET /agents/search`. Use case: find artists by name.

**6. `aic_get_place(place_id, fields=None)`** — `GET /places/{id}`. Use case: get coordinates for a provenance city.

**7. `aic_search_places(q=None, query=None, fields=None, sort=None, facets=None, size=10, from_=0)`** — `GET /places/search`. Use case: geocode provenance mentions ("Paris", "Chicago") to place records.

**8. `aic_get_exhibition(exhibition_id, fields=None, include=None)`** — `GET /exhibitions/{id}`. Use case: join `artwork_ids` for "where was this shown" analysis. `include` accepts `"artworks"` or `"sites"` [AIC Docs: Exhibitions include options].

**9. `aic_search_exhibitions(q=None, query=None, fields=None, sort=None, facets=None, size=10, from_=0)`** — `GET /exhibitions/search`. Use case: find exhibitions by title/description.

**10. `aic_autocomplete(q, size=10)`** — `GET /autocomplete?q=...`. Reproduces `SearchController::autocompleteWithTitle` → returns a **bare JSON array of title strings** (e.g. `["Water Lilies", "Arrival of the Normandy Train, Gare Saint-Lazare"]`) [data-aggregator `app/Http/Controllers/SearchController.php`, `app/Http/Search/Response.php`]. Use case: discover valid search inputs / typeahead.

**11. `aic_autosuggest(q, size=10)`** — `GET /autosuggest?q=...`. Reproduces `autocompleteWithSource` → returns a **bare JSON array of objects** from `_source`: `[{"id": 16568, "title": "Water Lilies", "api_model": "artworks", ...}]`; deaccessioned artworks get `" (deaccessioned)"` appended to `title` [Response.php]. Use case: discover valid identifiers across resources.

**12. `aic_msearch(queries)`** — `POST /msearch`. Use case: run several search queries in one request (efficient pagination/aggregation). `queries`: list of search-query dicts (e.g. `[{"q": "monet", "fields": [...]}, {"q": "renoir", "fields": [...]}]`). Returns a **list** of search envelopes (one per query). Root must be an indexed array; otherwise 400 `Invalid Query` [SearchController::mquery].

**13. `aic_get_manifest(artwork_id)`** — `GET /artworks/{id}/manifest.json`. Use case: obtain the IIIF Presentation API 2.0 manifest (canonical canvas dimensions/services) for IIIF-compliant tools. Returns the manifest JSON [AIC Docs: IIIF Manifests].

**14. `aic_iiif_url(image_id, region='full', size='843,', rotation=0, quality='default', fmt='jpg')`** — Use case: build image URLs. Reproduces the IIIF Image API 2.0 pattern `{iiif_url}/{identifier}/{region}/{size}/{rotation}/{quality}.{format}` with `iiif_url` taken from `config.iiif_url` (never hardcoded) [AIC Docs: IIIF Image API]. Recommended sizes: `200,`, `400,`, `600,`, `843,`; `1686,` for public-domain works.

**15. `aic_fetch_image(image_id_or_url, size=843)`** — Use case: download an artwork image as a `PIL.Image` for thumbnails, palette extraction, and generative montages. Accepts an `image_id` (builds URL via `aic_iiif_url`) or a full IIIF URL; returns `PIL.Image`; in-memory cache keyed by `(image_id, size)`; throttles ≥1s between downloads [AIC Docs: Scraping Images]. Warns when the owning artwork has `is_public_domain=false`.

### Data-science & generative helpers (environment-provided)

**16. `aic_to_dataframe(records, index='id')`** — Normalizes a list of record dicts (from `data`) into a `pandas.DataFrame` (uses `json_normalize`); nested objects (e.g. `thumbnail`, `color`) become columns with `_`-joined keys. Use case: tabular analysis of mediums/dates.

**17. `aic_facet_table(aggregations)`** — Converts the `aggregations` block from a search response into a tidy DataFrame `(field, key, doc_count)` ordered by count desc. Use case: bar/treemap charts of department/medium distributions.

**18. `aic_provenance_parse(provenance_text)`** — Parses house-style `provenance_text` (semicolon-separated transfer events, e.g. La Grande Jatte's chain) into a list of structured events: `[{index, raw, party, place, year, method, note}]`. Heuristics: split on `;`/`\n`; extract 4-digit years and `c. 1900`/`18xx`; method keywords (`sold`, `given`, `bequeathed`, `purchased`, `acquired`, `by descent`, `auctioned`, `transferred`); trailing place tokens. Unparseable clauses kept as `raw` with `null` parts. Use case: provenance timeline/graph visualization.

**19. `aic_palette(image_or_url, n_colors=5)`** — Extracts dominant colors from an artwork image (PIL quantization or `sklearn.cluster.KMeans` on RGB pixels). Returns `[{rgb: (r,g,b), hex: "#rrggbb", proportion: float}]`. Use case: color palettes driving generative art and styling.

**20. `aic_montage(images, cols=4, size=(400,400), titles=None)`** — Builds a grid montage of artwork thumbnails with `ImageDraw` titles into one `PIL.Image`. Use case: visual overview of a search result set.

**21. `aic_pattern(palette, style='stripes', size=(800,800), seed=0)`** — Generative-art tool: renders a deterministic pattern (`stripes`, `mosaic`, `diamond`, `circles`) from a color palette using `numpy`+`PIL`. Use case: generative-art exploration driven by real artwork palettes.

**22. `aic_show(obj, title=None)`** — Displays a `PIL.Image`, `matplotlib.figure.Figure`, `plotly.Figure`, or DataFrame in the notebook via `IPython.display`. Use case: verifying visual output inline.

### Notebook substrate

**23. `run_python(code)`** — Executes Python code in the Jupyter kernel; returns `{"stdout": str, "stderr": str, "displays": [{mime, data}...]}` (matplotlib inline, images as `image/png`). Use case: arbitrary analysis/plotting in the notebook (plotly, matplotlib, networkx, pandas).

**24. `list_files(path='.')`** — Lists files in the workspace. **25. `read_file(path)`** — Reads a file (UTF-8). **26. `write_file(path, content, append=False)`** — Writes/creates a file (JSON, CSV, PNG via base64 in `content`). Use case: persisting datasets, saved figures, and notebook artifacts.

### Excluded source operations (redundant or peripheral)
- `/artworks` plain listing (thin getter — batch `ids` covers the need); `/galleries` + `/galleries/search` (peripheral to mediums/dates/provenance; artwork already carries `gallery_title`); `/artwork-types`, `/category-terms`, `/agent-types`, `/agent-roles`, `/artwork-date-qualifiers`, `/artwork-place-qualifiers` (tiny lookup resources; the artwork record already embeds the resolved titles); `/images`, `/sounds`, `/texts`, `/videos` (assets; images are reached via IIIF `image_id`); `/search` (global multi-resource search) and `/msuggest` (advanced; `msearch`+`autosuggest` cover the need); `/image-search` (visual-similarity search, out of scope); website/shop/mobile resources (`/events`, `/products`, `/tours`, `/publications`, `/sections`, `/sites`, `/articles`, etc.) — unrelated to collection analytics.

## 5. State & Rules

**Envelope invariant.** Every API call returns a dict with `data` (dict for detail, list for list/search) plus `info` (`license_text`, `license_links`, `version`) and `config` (`iiif_url`, `website_url`). List and search responses add `pagination`; search responses add `preference` (null) at the top and `aggregations` when `facets` was requested [data-aggregator `Search/Response.php::getSearchResponse`; AIC Docs examples].

**Pagination.** Listings: `page` (1-based, default 1) and `limit` (default 12, max 100; `limit=0` returns counts only) [AIC Docs: Pagination]. Search: `from` (default 0) and `size` (default 10, max 100) [AIC Docs: search params]. A single search cannot return more than 10,000 records — `from+size > 10000` is an error [AIC Docs: Pagination]. `pagination` block: `{total, limit, offset, total_pages, current_page, prev_url?, next_url?}` — `prev_url`/`next_url` appear only on listing endpoints, not search.

**Field selection.** `fields` accepts a comma-separated string or array; the response returns only those fields (unknown names are dropped; scalar empties are `null`, array empties are `[]`) [AIC Docs: Conventions, Quick Start].

**Search semantics.** `q` is opinionated full-text search across metadata, with "essentials" artworks boosted (they rank higher); `query` accepts ES Query DSL (term, range, bool, exists) [AIC Docs: Quick Start]. Sort syntax: `sort[field][order]=desc` or a dict [data-aggregator README]. `facets=field1,field2` triggers count aggregations returned verbatim from Elasticsearch in the `aggregations` key (terms-agg shape: `{"<field>": {"doc_count_error_upper_bound": n, "sum_other_doc_count": n, "buckets": [{"key": "...", "doc_count": n}]}}`) [Response.php::aggregate — straight passthrough].

**Batch & include.** `ids=27992,28560` fetches multiple detail records in one call; `include` on artworks: `artist_pivots`, `dates`, `place_pivots`, `sites`; on exhibitions: `artworks`, `sites` [AIC Docs].

**Throttling & courtesy.** Anonymous limit is 60 requests/min; the environment enforces ≥1s spacing and a 60/min budget, and sends an `AIC-User-Agent` header (`aic-art-lab (engineering@example.org)`) on every request [AIC Docs: Authentication, Best Practices].

**IIIF rules.** Image URLs must be built from `config.iiif_url` in the response, never hardcoded. Pattern: `{iiif_url}/{image_id}/full/{size},/0/default.jpg`; preferred sizes 200/400/600/843; 1686 only for public-domain works; `alt_image_ids` are fallbacks; images support CORS `*` but can be unpublished at any time [AIC Docs: Images, Image Sizes, Copyright]. The environment warns before fetching non-public-domain images.

**Provenance parsing rules.** `provenance_text` is free-form, semicolon-separated, chronological; the chain ends with the museum acquisition (e.g. La Grande Jatte: "…sold for $20,000 … to Frederic Clay and Helen Birch Bartlett, Chicago, 1924; given to the Art Institute, 1926.") [live `GET /artworks/27992`]. `aic_provenance_parse` must keep clause order, preserve `raw`, and never invent data; unresolvable clauses yield `null` parts.

**Cross-entity joins.** `artwork.artist_id(s)` → `agents`; `artwork.gallery_id` → galleries (not exposed as a tool); `exhibition.artwork_ids` ↔ `artworks`; provenance place mentions → `places` (via `aic_search_places`) for coordinates. `date_start`/`date_end` are numeric years usable in range queries; `date_display` is preferred for display [fields.md].

**Reference-data parity.** The environment ships a read-only seed mirror of the official [api-data](https://github.com/art-institute-of-chicago/api-data) sample records (10 records per resource) plus `getting-started/someArtworks.csv`, so offline sessions behave identically to live calls; live mode is enabled by default.

## 6. Reference Data

Seed tables ship with the environment (read-only). Sources: official [api-data repo](https://github.com/art-institute-of-chicago/api-data) and live API responses.

**A. Curated artworks** (subset of official `someArtworks.csv` — `id,title,main_reference_number,department_title,artist_title`):

| id | title | main_reference_number | department_title | artist_title |
|---|---|---|---|---|
| 6565 | American Gothic | 1930.934 | Arts of the Americas | Grant Wood |
| 20684 | Paris Street; Rainy Day | 1964.336 | Painting and Sculpture of Europe | Gustave Caillebotte |
| 27992 | A Sunday on La Grande Jatte — 1884 | 1926.224 | Painting and Sculpture of Europe | Georges Seurat |
| 28560 | The Bedroom | 1926.417 | Painting and Sculpture of Europe | Vincent van Gogh |
| 28067 | The Old Guitarist | 1926.253 | Modern Art | Pablo Picasso |
| 111628 | Nighthawks | 1942.51 | Arts of the Americas | Edward Hopper |
| 16568 | Water Lilies | 1933.1157 | Painting and Sculpture of Europe | Claude Monet |
| 16571 | Arrival of the Normandy Train, Gare Saint-Lazare | 1933.1158 | Painting and Sculpture of Europe | Claude Monet |
| 64818 | Stacks of Wheat (End of Summer) | 1985.1103 | Painting and Sculpture of Europe | Claude Monet |
| 89503 | Under the Wave off Kanagawa (The Great Wave) | 1928.1086 | Arts of Asia | Katsushika Hokusai |
| 24306 | Blue and Green Music | 1969.835 | Arts of the Americas | Georgia O'Keeffe |
| 100858 | Sky above Clouds IV | 1983.821 | Arts of the Americas | Georgia O'Keeffe |
| 129884 | Starry Night and the Astronauts | 1994.36 | Contemporary Art | Alma Thomas |
| 59426 | White Crucifixion | 1946.925 | Modern Art | Marc Chagall |
| 100472 | Untitled (Purple, White, and Red) | 1983.509 | Contemporary Art | Mark Rothko |
| 111442 | The Child's Bath | 1910.2 | Arts of the Americas | Mary Cassatt |
| 124072 | (placeholder — use api-data ids) | — | — | — |
| 61128 | At the Moulin Rouge | 1928.610 | Painting and Sculpture of Europe | Henri de Toulouse-Lautrec |
| 117266 | Nightlife | 1992.89 | Arts of the Americas | Archibald John Motley Jr. |
| 137125 | Many Mansions | 1995.147 | Contemporary Art | Kerry James Marshall |

(Drop the placeholder row; the CSV itself contains ~330 such rows shipped verbatim.) Canonical full-record fixture ids from the official api-data sample set: **artworks 4, 9, 11, 16, 19, 20, 22, 23, 24, 25**; exhibitions 5, 6, 7, 37, 71, 73, 74, 77, 84, 93 [api-data `json/`].

**B. Departments** (distinct `department_title` values in the seed CSV): Painting and Sculpture of Europe · Modern Art · Contemporary Art · Arts of the Americas · Arts of Asia · Arts of Africa · Arts of Greece, Rome, and Byzantium · Prints and Drawings · Photography and Media · Textiles · Applied Arts of Europe · Architecture and Design.

**C. Provenance cities → places** (representative of `/places` TGN records; used by `aic_search_places`/`aic_get_place`; `id` values follow the AIC places resource, which includes negative synthetic ids):

| title | latitude | longitude | typical provenance role |
|---|---|---|---|
| Paris | 48.8566 | 2.3522 | artist/dealer market |
| Chicago | 41.8781 | -87.6298 | final acquisition (AIC) |
| New York | 40.7128 | -74.0060 | dealer/gallery market |
| London | 51.5074 | -0.1278 | auction houses |
| Amsterdam | 52.3676 | 4.9041 | dealer market |
| Brussels | 50.8503 | 4.3517 | dealer market |
| Berlin | 52.5200 | 13.4050 | pre-war collections |
| Vienna | 48.2082 | 16.3738 | pre-war collections |
| Rome | 41.9028 | 12.4964 | provenance of antiquities |
| Florence | 43.7696 | 11.2558 | Renaissance provenance |
| Madrid | 40.4168 | -3.7038 | royal collections |
| Zurich | 47.3769 | 8.5417 | dealer market |
| Geneva | 46.2044 | 6.1432 | dealer market |
| Tokyo | 35.6762 | 139.6503 | 20th-c. collectors |

(Coordinates are the real-world TGN values the API serves; the seed ships its own exact copy.)

**D. Artwork types** (from `/artwork-types`; e.g. `id 1 Painting, aat_id 300033618`; `id 23 Vessel, aat_id 300193015`): Painting · Drawing and Watercolor · Print · Photograph · Sculpture · Vessel · Furniture · Textile · Jewelry · Book · Coin · Architectural Fragment.

## 7. Response Examples

All examples are verbatim captures from the live API or the official api-data dump (captured during research); two are marked **derived** (from the data-aggregator source code) because the live call was rate-limited.

**Example 1 — `GET /artworks/129884?fields=id,title,artist_title,date_display,medium_display,provenance_text,credit_line,dimensions,image_id,is_public_domain,department_title,classification_titles,style_titles,place_of_origin,date_start,date_end,main_reference_number,artist_id`** (verbatim, live API; provenance is the core use case):
```json
{"data":{"id":129884,"title":"Starry Night and the Astronauts","main_reference_number":"1994.36","date_start":1972,"date_end":1972,"date_display":"1972","artist_display":"Alma Thomas\nAmerican, 1891\u20131978","place_of_origin":"United States","dimensions":"152.4 \u00d7 134.6 cm (60 \u00d7 53 in.)","medium_display":"Acrylic on canvas","credit_line":"Purchased with funds provided by Mary P. Hines in memory of her mother, Frances W. Pick","provenance_text":"The artist; sold to Martha Jackson Gallery [later Anderson Gallery, Buffalo, NY], New York, Oct. 9, 1973 [invoice; copy in curatorial object file]; sold to the Art Institute of Chicago, Mar. 14, 1994.","is_public_domain":false,"department_title":"Contemporary Art","artist_id":44708,"artist_title":"Alma Thomas","style_titles":["contemporary"],"classification_titles":["painting","modern and contemporary art"],"image_id":"e966799b-97ee-1cc6-bd2f-a94b4b8bb8f9"},"info":{"license_text":"The `description` field in this response is licensed under a Creative Commons Attribution 4.0 Generic License (CC-By) and the Terms and Conditions of artic.edu. All other data in this response is licensed under a Creative Commons Zero (CC0) 1.0 designation and the Terms and Conditions of artic.edu.","license_links":["https://creativecommons.org/publicdomain/zero/1.0/","https://www.artic.edu/terms"],"version":"1.14"},"config":{"iiif_url":"https://www.artic.edu/iiif/2","website_url":"http://www.artic.edu"}}
```

**Example 2 — `GET /artworks/search?q=monet&limit=2&fields=id,title,artist_title,date_display,is_public_domain,image_id,thumbnail`** (verbatim, live API; note search pagination has no `prev_url`/`next_url`, and data items carry `_score`):
```json
{"preference":null,"pagination":{"total":132681,"limit":2,"offset":0,"total_pages":66341,"current_page":1},"data":[{"_score":129.00552,"id":16568,"title":"Water Lilies","thumbnail":{"lqip":"data:image/gif;base64,R0lGODlhBQAFAPQAAEZcaFFfdVtqbk9ldFBlcVFocllrcFlrd11rdl9sdFZtf15wcWV0d2R2eGByfmd6eGl6e2t9elZxiGF4kWB4kmJ9kGJ8lWeCkWSAnQAAAAAAAAAAAAAAAAAAAAAAAAAAACH5BAAAAAAALAAAAAAFAAUAAAUVoJBADXI4TLRMWHU9hmRRCjAURBACADs=","width":8808,"height":8460,"alt_text":"Painting of a pond seen up close spotted with thickly painted pink and white water lilies and a shadow across the top third of the picture."},"date_display":"1906","is_public_domain":true,"artist_title":"Claude Monet","image_id":"3c27b499-af56-f0d5-93b5-a7f2f1ad5813"},{"_score":119.52404,"id":16571,"title":"Arrival of the Normandy Train, Gare Saint-Lazare","thumbnail":{"lqip":"data:image/gif;base64,R0lGODlhBwAFAPUAADU8QkROS0ZPU0hSVk1YXVFWUlBXXlFaWVNcWFFkV1plVVtjWmBnWmFqXmRrX05ZYFFaYlljbF5qbGNsY2ZydmlzdWRxeGdze2l1fWx3fG16enJ4fH+KioWOkZeam5yjqZ2lqrG1ubS6vwAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAACH5BAAAAAAALAAAAAAHAAUAAAYhQIKmYslQDoONp8ORBECi0OfyKEAMmAhAgFhMHA2GIhEEADs=","width":6786,"height":5092,"alt_text":"Loosely painted image of an open-air train station. On the right, a parked train gives off an enormous plumb of white smoke, making the scene look as though it were full of clouds. A huddled mass of barely discernible people crowd around the train on both sides of the tracks. Blue, green, and gray tones dominate."},"date_display":"1877","is_public_domain":true,"artist_title":"Claude Monet","image_id":"0f1cc0e0-e42e-be16-3f71-2022da38cb93"}],"info":{"license_text":"The `description` field in this response is licensed under a Creative Commons Attribution 4.0 Generic License (CC-By) and the Terms and Conditions of artic.edu. All other data in this response is licensed under a Creative Commons Zero (CC0) 1.0 designation and the Terms and Conditions of artic.edu.","license_links":["https://creativecommons.org/publicdomain/zero/1.0/","https://www.artic.edu/terms"],"version":"1.14"},"config":{"iiif_url":"https://www.artic.edu/iiif/2","website_url":"http://www.artic.edu"}}
```

**Example 3 — `GET /artworks/27992?fields=id,title,artist_title,date_display,medium_display,dimensions,provenance_text,credit_line,image_id,is_public_domain,department_title,style_titles,date_start,date_end,color,colorfulness`** (verbatim, live API; shows a rich provenance chain and the dominant-color object):
```json
{"data":{"id":27992,"title":"A Sunday on La Grande Jatte \u2014 1884","main_reference_number":"1926.224","date_start":1884,"date_end":1886,"date_display":"1884\u201386, border added 1888\u201389","place_of_origin":"France","dimensions":"207.5 \u00d7 308.1 cm (81 3/4 \u00d7 121 1/4 in.)","medium_display":"Oil on canvas","credit_line":"Helen Birch Bartlett Memorial Collection","provenance_text":"By descent to Mme. Seurat, the artist\u2019s mother (died 1899), Paris, 1891; by descent to Emile Seurat, the artist\u2019s brother; sold for 800 francs to Casimir Br\u00fbu, Paris, 1900; given by him to his daughter, Lucie, Paris, 1900; Lucie Br\u00fbu Cousturier and Edmond Cousturier, Paris; sold for $20,000 possibly through Charles Vildrac, Paris to Frederic Clay and Helen Birch Bartlett, Chicago, 1924; given to the Art Institute, 1926.","is_public_domain":true,"colorfulness":0,"color":{"h":59,"l":52,"s":12,"percentage":0.002095873918287094,"population":1217},"department_title":"Painting and Sculpture of Europe","artist_title":"Georges Seurat","style_titles":["Pointillism","nineteenth century","19th century","Post-Impressionism","Impressionism"],"image_id":"2d484387-2509-5e8e-2c43-22f9981972eb"},"info":{"license_text":"The `description` field in this response is licensed under a Creative Commons Attribution 4.0 Generic License (CC-By) and the Terms and Conditions of artic.edu. All other data in this response is licensed under a Creative Commons Zero (CC0) 1.0 designation and the Terms and Conditions of artic.edu.","license_links":["https://creativecommons.org/publicdomain/zero/1.0/","https://www.artic.edu/terms"],"version":"1.14"},"config":{"iiif_url":"https://www.artic.edu/iiif/2","website_url":"http://www.artic.edu"}}
```

**Example 4 — `GET /agents/44708?fields=id,title,sort_title,alt_titles,birth_date,death_date,ulan_id`** (verbatim, live API; `description` elided for brevity):
```json
{"data":{"id":44708,"title":"Alma Thomas","sort_title":"Thomas, Alma","alt_titles":["Alma W. Thomas","Alma Woodsey Thomas"],"birth_date":1891,"death_date":1978,"ulan_id":null},"info":{"license_text":"The data in this response is licensed under a Creative Commons Zero (CC0) 1.0 designation and the Terms and Conditions of artic.edu.","license_links":["https://creativecommons.org/publicdomain/zero/1.0/","https://www.artic.edu/terms"],"version":"1.14"},"config":{"iiif_url":"https://www.artic.edu/iiif/2","website_url":"http://www.artic.edu"}}
```

**Example 5 — `GET /exhibitions/5`** (verbatim from official api-data dump `json/exhibitions/5.json`):
```json
{"id":5,"api_model":"exhibitions","api_link":"https://api.artic.edu/api/v1/exhibitions/5","title":"Manet and the Sea","is_featured":false,"position":-1,"short_description":"This landmark exhibition is devoted to the marine paintings of Edouard Manet (1832\u20131883), a little-studied but highly significant aspect of the career of the artist who is sometimes referred to as the father of Impressionism.","web_url":"https://www.artic.edu/exhibitions/5/manet-and-the-sea","image_url":"https://artic-web.imgix.net/c1005a4f-71b3-4dab-9b88-43d4bf3dd07c/14598.jpg?auto=compress%2Cformat&fit=min&fm=jpg&q=80&rect=0%2C87%2C1024%2C576","status":"Closed","aic_start_at":"2003-10-20T00:00:00-05:00","aic_end_at":"2004-01-04T00:00:00-06:00","gallery_id":2147475902,"gallery_title":"Regenstein Hall","artwork_ids":[81557,103101,81572,14598,14620,44892,81533],"artwork_titles":["Seascape","Marine","Trouville (Grey and Green, the Silver Sea)","The Beach at Sainte-Adresse","Cliff Walk at Pourville","Fish (Still Life)","The Races at Longchamp"],"artist_ids":[36351,35577,37279,35809],"site_ids":[12],"image_id":null,"alt_image_ids":[],"document_ids":[]}
```

**Example 6 — `GET /artworks/4` default record** (verbatim from official api-data dump `json/artworks/4.json`, abridged with `...`):
```json
{"id":4,"api_model":"artworks","api_link":"https://api.artic.edu/api/v1/artworks/4","is_boosted":false,"title":"Priest and Boy","alt_titles":null,"thumbnail":{"lqip":"data:image/gif;base64,...","width":557,"height":768,"alt_text":"A work made of watercolor over graphite on cream wove paper."},"main_reference_number":"1880.1","date_start":1865,"date_end":1880,"date_display":"n.d.","date_qualifier_title":"Artist's working dates","date_qualifier_id":15,"artist_display":"Lawrence Carmichael Earle\nAmerican, 1845-1921","place_of_origin":"United States","dimensions":"47.2 \u00d7 34.5 cm (18 5/8 \u00d7 13 5/8 in.)","dimensions_detail":[{"depth":null,"width":34,"height":47,"diameter":null,"clarification":null}],"medium_display":"Watercolor over graphite on cream wove paper","credit_line":"The Charles Deering Collection","provenance_text":null,"publishing_verification_level":"Web Basic","internal_department_id":3,"is_public_domain":true,"is_zoomable":true,"colorfulness":18.8599,"color":{"h":43,"l":49,"s":16,"percentage":0.011841978998862765,"population":116},"is_on_view":false,"gallery_title":null,"gallery_id":null,"artwork_type_title":"Drawing and Watercolor","artwork_type_id":14,"department_title":"Prints and Drawings","department_id":"PC-13","artist_id":34348,"artist_title":"Lawrence Carmichael Earle","alt_artist_ids":[],"artist_ids":[34348],"artist_titles":["Lawrence Carmichael Earle"],"classification_id":"TM-5","classification_title":"drawings (visual works)","classification_ids":["TM-5","TM-4"],"classification_titles":["drawings (visual works)","prints and drawing"],"material_titles":["paper (fiber product)","watercolor","water-base paint","paint","graphite"],"image_id":"1753b638-d4fb-8e45-3db9-92dde7f053da","alt_image_ids":[],"source_updated_at":"2022-09-21T19:18:44-05:00","updated_at":"2024-12-13T01:23:51-06:00","timestamp":"2025-02-16T00:21:59-06:00", ...}
```

**Example 7 — Listing envelope with pagination** (verbatim from docs example for `GET /artworks?limit=2`; note `prev_url`/`next_url`):
```json
{"pagination":{"total":131066,"limit":2,"offset":0,"total_pages":65533,"current_page":1,"next_url":"https://api.artic.edu/api/v1/artworks?page=2&limit=2"},"data":[...],"info":{"license_text":"...","license_links":["https://creativecommons.org/publicdomain/zero/1.0/","https://www.artic.edu/terms"],"version":"1.14"},"config":{"iiif_url":"https://www.artic.edu/iiif/2","website_url":"http://www.artic.edu"}}
```

**Example 8 — `GET /autocomplete?q=monet`** (**derived** from `SearchController::autocompleteWithTitle` → `Response::getAutocompleteWithTitleResponse`, which returns the raw `suggest.autocomplete` title array): the HTTP body is a bare JSON array of strings, e.g.
```json
["Water Lilies","Arrival of the Normandy Train, Gare Saint-Lazare","Stacks of Wheat (End of Summer)"]
```
`GET /autosuggest?q=monet` similarly returns a bare array of source objects, e.g. `[{"id":16568,"title":"Water Lilies","api_model":"artworks", ...}]` [data-aggregator `Search/Response.php`].

**Example 9 — `GET /artworks/search?q=monet&facets=department_title&limit=0` aggregations block** (**derived**; the API passes Elasticsearch's `aggregations` through unchanged — `Response::aggregate()` returns `$searchResponse['aggregations']` verbatim [Response.php]), so the shape follows the ES terms aggregation:
```json
{"preference":null,"pagination":{"total":49,"limit":0,"offset":0,"total_pages":null,"current_page":null},"data":[],"aggregations":{"department_title":{"doc_count_error_upper_bound":0,"sum_other_doc_count":0,"buckets":[{"key":"Painting and Sculpture of Europe","doc_count":41},{"key":"Prints and Drawings","doc_count":5},{"key":"Modern Art","doc_count":3}]}},"info":{...},"config":{...}}
```

**Example 10 — IIIF URL construction** (verbatim from docs): `image_id` `2d484387-2509-5e8e-2c43-22f9981972eb` + `config.iiif_url` `https://www.artic.edu/iiif/2` → `https://www.artic.edu/iiif/2/2d484387-2509-5e8e-2c43-22f9981972eb/full/843,/0/default.jpg`. Manifest URL: `GET /artworks/24645/manifest.json` (The Great Wave) [AIC Docs: IIIF Image API, IIIF Manifests].

**End-to-end demonstration cell** (how the tools compose; provided as a starting notebook):
```python
res = aic_search_artworks(q="impressionism", fields="id,title,artist_title,date_start,date_end,medium_display,image_id,is_public_domain", size=50)
df = aic_to_dataframe(res["data"])
med_counts = aic_facet_table(aic_search_artworks(query={"term":{"is_public_domain":True}}, facets="classification_titles", size=0)["aggregations"])
montage = aic_montage([aic_fetch_image(r["image_id"], 400) for r in df.head(12).to_dict("records") if r.get("image_id")], titles=df["title"].head(12).tolist())
aic_show(montage, "Impressionism thumbnails")
provenance = aic_provenance_parse(aic_get_artwork(27992, fields="provenance_text")["data"]["provenance_text"])
palette = aic_palette(aic_fetch_image("2d484387-2509-5e8e-2c43-22f9981972eb", 843), 5)
aic_show(aic_pattern(palette, "mosaic", seed=42), "La Grande Jatte mosaic")
```

**Authoritative sources cited throughout**: [AIC API Documentation](https://api.artic.edu/docs/) (Quick Start, Conventions, Pagination, Images, Endpoints); [data-aggregator](https://github.com/art-institute-of-chicago/data-aggregator) `routes/api.php`, `app/Http/Controllers/SearchController.php`, `app/Http/Search/Response.php`, `docs/.sections/endpoints.md`, `docs/.sections/fields.md`; [api-data](https://github.com/art-institute-of-chicago/api-data) `getting-started/someArtworks.csv`, `json/artworks/4.json`, `json/exhibitions/5.json`; live API responses captured during research (`/artworks/129884`, `/artworks/27992`, `/artworks/search?q=monet`, `/agents/44708`).