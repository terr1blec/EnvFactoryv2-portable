# TMDB (The Movie Database) API v3 — Environment Specification

## 1. Direction

**The Movie Database (TMDB) API v3** — a content discovery, metadata, and user-account environment for movies, TV shows, and people. As the first environment, it fills the *entertainment / media metadata* gap with a rich, publicly documented API that combines read-only discovery (search, filter, browse) with authenticated user actions (ratings, favorites, watchlists).

## 2. Overview

TMDB API v3 provides programmatic access to the world's largest community-built movie and TV database. Its core resources are **Movie**, **TV Series**, **TV Season**, **TV Episode**, **Person** (cast/crew), **Collection**, **Genre**, and **Account**. Movies and TV shows can be searched, discovered via 30+ filters, or retrieved by ID with full metadata (genres, production companies, budgets, release dates, runtime, ratings). **Account**-level operations let authenticated users: rate content (0.5–10.0 scale), mark favorites, build watchlists, and retrieve their rated/favorited/watchlisted items. Authentication uses a session-based model: an API key (Bearer token) for read access, plus a `session_id` (obtained via a 3-step request-token flow) or a `guest_session_id` for write operations. All data is versioned; the base URL is `https://api.themoviedb.org/3`.

**Sources:** [TMDB Getting Started](https://developer.themoviedb.org/docs/getting-started), [TMDB API Reference Overview](https://developer.themoviedb.org/reference/getting-started)

---

## 3. Entities

### 3.1 Movie

**Purpose:** Represents a single film with full metadata.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `id` | integer | ≥ 1, unique | — | TMDB movie identifier |
| `title` | string | max 255 chars | — | Movie title |
| `original_title` | string | max 255 chars | — | Original language title |
| `overview` | string | max 2000 chars | — | Plot synopsis |
| `tagline` | string | nullable | — | Marketing tagline |
| `status` | enum | "Rumored", "Planned", "In Production", "Post Production", "Released", "Canceled" | "Released" | Release status |
| `release_date` | string (date) | ISO 8601 `YYYY-MM-DD`, nullable | — | Theatrical release date |
| `runtime` | integer | ≥ 0, nullable | — | Runtime in minutes |
| `budget` | integer | ≥ 0 | 0 | Budget in USD |
| `revenue` | integer | ≥ 0 | 0 | Revenue in USD |
| `popularity` | float | ≥ 0 | 0 | TMDB popularity score |
| `vote_average` | float | 0.0 – 10.0 | 0 | Average user rating |
| `vote_count` | integer | ≥ 0 | 0 | Number of user votes |
| `adult` | boolean | — | false | Adult content flag |
| `video` | boolean | — | false | Has video |
| `homepage` | string | nullable | — | Official website URL |
| `imdb_id` | string | nullable, pattern: `tt\d{7,8}` | — | IMDb identifier |
| `poster_path` | string | nullable | — | Relative poster image path |
| `backdrop_path` | string | nullable | — | Relative backdrop image path |
| `original_language` | string | ISO 639-1 code | — | Original language |
| `origin_country` | array[string] | — | [] | Production countries ISO 3166-1 |
| `genres` | array[Genre] | — | [] | Associated genres |
| `production_companies` | array[ProductionCompany] | — | [] | Production companies |
| `production_countries` | array[ProductionCountry] | — | [] | Production countries |
| `spoken_languages` | array[SpokenLanguage] | — | [] | Spoken languages |
| `belongs_to_collection` | Collection | nullable | — | Parent collection |

**Source:** [TMDB Movie Details](https://developer.themoviedb.org/reference/movie-details)

### 3.2 TV Series

**Purpose:** Represents a television series with season/episode hierarchy.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `id` | integer | ≥ 1, unique | — | TMDB series identifier |
| `name` | string | max 255 chars | — | Series name |
| `original_name` | string | max 255 chars | — | Original language name |
| `overview` | string | max 2000 chars | — | Plot synopsis |
| `status` | enum | "Returning Series", "Planned", "In Production", "Ended", "Canceled", "Pilot" | — | Airing status |
| `first_air_date` | string (date) | nullable | — | First episode air date |
| `last_air_date` | string (date) | nullable | — | Most recent episode air date |
| `in_production` | boolean | — | — | Whether actively producing |
| `number_of_seasons` | integer | ≥ 0 | 0 | Total seasons |
| `number_of_episodes` | integer | ≥ 0 | 0 | Total episodes |
| `episode_run_time` | array[integer] | ≥ 0 each | [] | Episode runtimes in minutes |
| `popularity` | float | ≥ 0 | 0 | TMDB popularity score |
| `vote_average` | float | 0.0 – 10.0 | 0 | Average user rating |
| `vote_count` | integer | ≥ 0 | 0 | Number of votes |
| `origin_country` | array[string] | — | [] | Origin countries |
| `original_language` | string | ISO 639-1 | — | Original language |
| `genres` | array[Genre] | — | [] | Associated genres |
| `networks` | array[Network] | — | [] | Broadcasting networks |
| `created_by` | array[Person] | — | [] | Series creators |
| `last_episode_to_air` | TVEpisode | nullable | — | Last aired episode |
| `next_episode_to_air` | TVEpisode | nullable | — | Next upcoming episode |
| `seasons` | array[TVSeason] | — | [] | List of seasons |
| `homepage` | string | nullable | — | Official website |
| `poster_path` | string | nullable | — | Poster image path |
| `backdrop_path` | string | nullable | — | Backdrop image path |

**Source:** [TMDB TV Series Details](https://developer.themoviedb.org/reference/tv-series-details)

### 3.3 TV Season

**Purpose:** A numbered season within a TV series.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `id` | integer | ≥ 1 | — | Season identifier |
| `season_number` | integer | ≥ 0 (0 = specials) | — | Season number |
| `name` | string | — | — | Season name |
| `overview` | string | nullable | — | Season synopsis |
| `air_date` | string (date) | nullable | — | First episode date of season |
| `episode_count` | integer | ≥ 0 | 0 | Number of episodes |
| `poster_path` | string | nullable | — | Season poster |
| `episodes` | array[TVEpisode] | — | [] | Episodes in this season |
| `_id` | string | internal | — | Internal Mongo-style ID |

**Source:** [TMDB TV Season Details](https://developer.themoviedb.org/reference/tv-season-details)

### 3.4 TV Episode

**Purpose:** A single episode within a TV season.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `id` | integer | ≥ 1 | — | Episode identifier |
| `name` | string | — | — | Episode title |
| `overview` | string | nullable | — | Episode synopsis |
| `episode_number` | integer | ≥ 1 | — | Episode number within season |
| `season_number` | integer | ≥ 0 | — | Season number |
| `air_date` | string (date) | nullable | — | Original air date |
| `runtime` | integer | ≥ 0 | 0 | Runtime in minutes |
| `vote_average` | float | 0.0–10.0 | 0 | Average rating |
| `vote_count` | integer | ≥ 0 | 0 | Number of votes |
| `still_path` | string | nullable | — | Episode still image |
| `crew` | array[Crew] | — | [] | Episode crew |
| `guest_stars` | array[Person] | — | [] | Guest star appearances |
| `production_code` | string | nullable | — | Production code |

**Source:** [TMDB TV Episode Details](https://developer.themoviedb.org/reference/tv-episode-details)

### 3.5 Person

**Purpose:** A cast or crew member (actor, director, writer, etc.).

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `id` | integer | ≥ 1, unique | — | Person identifier |
| `name` | string | — | — | Full name |
| `biography` | string | nullable | — | Biographical text |
| `birthday` | string (date) | nullable | — | Date of birth |
| `deathday` | string (date) | nullable | — | Date of death |
| `gender` | integer | 0=Not set, 1=Female, 2=Male, 3=Non-binary | 0 | Gender |
| `known_for_department` | string | nullable | — | Primary department (e.g., "Acting") |
| `popularity` | float | ≥ 0 | 0 | Popularity score |
| `profile_path` | string | nullable | — | Profile image path |
| `also_known_as` | array[string] | — | [] | Alternate names |
| `place_of_birth` | string | nullable | — | Birthplace |
| `homepage` | string | nullable | — | Personal website |
| `imdb_id` | string | nullable | — | IMDb identifier |

**Source:** [TMDB Person Details](https://developer.themoviedb.org/reference/person-details)

### 3.6 Collection

**Purpose:** A group of movies that belong together (e.g., trilogies, franchises).

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `id` | integer | ≥ 1 | — | Collection identifier |
| `name` | string | — | — | Collection name |
| `overview` | string | nullable | — | Collection synopsis |
| `poster_path` | string | nullable | — | Poster path |
| `backdrop_path` | string | nullable | — | Backdrop path |
| `parts` | array[Movie] | — | [] | Movies in this collection |

**Source:** [TMDB Collection Details](https://developer.themoviedb.org/reference/collection-details)

### 3.7 Genre

**Purpose:** A content category used for filtering and discovery.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `id` | integer | ≥ 1 | — | Genre identifier |
| `name` | string | — | — | Genre display name |

**Source:** [TMDB Genre Movie List](https://developer.themoviedb.org/reference/genre-movie-list), [TMDB Genre TV List](https://developer.themoviedb.org/reference/genre-tv-list)

### 3.8 ProductionCompany

**Purpose:** A company involved in producing a movie or TV show.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `id` | integer | ≥ 1 | — | Company identifier |
| `name` | string | — | — | Company name |
| `logo_path` | string | nullable | — | Logo image path |
| `origin_country` | string | ISO 3166-1 | — | Country of origin |

### 3.9 Network

**Purpose:** A TV network or streaming service.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `id` | integer | ≥ 1 | — | Network identifier |
| `name` | string | — | — | Network name |
| `logo_path` | string | nullable | — | Logo image path |
| `origin_country` | string | — | — | Country of origin |

### 3.10 Account

**Purpose:** A TMDB user account for personalized features.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `id` | integer | ≥ 1 | — | Account identifier |
| `username` | string | — | — | Username |
| `name` | string | nullable | — | Display name |
| `avatar` | object | — | — | Avatar info (gravatar hash, TMDB path) |
| `iso_639_1` | string | ISO 639-1 | — | Language preference |
| `iso_3166_1` | string | ISO 3166-1 | — | Country preference |
| `include_adult` | boolean | — | false | Adult content filter |

**Source:** [TMDB Account Details](https://developer.themoviedb.org/reference/account-details)

### 3.11 AccountState

**Purpose:** Represents a user's interaction state with a specific movie or TV show (rating, favorite, watchlist status).

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `id` | integer | ≥ 1 | — | Media identifier |
| `favorite` | boolean | — | false | Whether marked as favorite |
| `rated` | float | nullable, 0.5–10.0 | — | User's rating value |
| `watchlist` | boolean | — | false | Whether in watchlist |

---

## 4. Tools

All tools operate against `https://api.themoviedb.org/3/`. Read tools require a valid API key/Bearer token; write tools additionally require a `session_id` or `guest_session_id`.

### 4.1 Search Tools

#### 4.1.1 `search_movies`

**Description:** Search for movies by title.

**Parameters:**

| Parameter | Type | Default | Description |
|---|---|---|---|
| `query` | string | **required** | Search text |
| `language` | string | "en-US" | ISO 639-1 + ISO 3166-1 |
| `page` | integer | 1 | Page number (1–1000) |
| `include_adult` | boolean | false | Include adult content |
| `region` | string | — | ISO 3166-1 region code |
| `year` | integer | — | Filter by release year |
| `primary_release_year` | integer | — | Filter by primary release year |

**Returns:** `{ page, results: MovieSummary[], total_pages, total_results }`

**Errors:** `401` (invalid API key), `404` (no results)

**Source:** [TMDB Search Movie](https://developer.themoviedb.org/reference/search-movie)

#### 4.1.2 `search_tv`

**Description:** Search for TV shows by name.

**Parameters:**

| Parameter | Type | Default | Description |
|---|---|---|---|
| `query` | string | **required** | Search text |
| `language` | string | "en-US" | ISO 639-1 + ISO 3166-1 |
| `page` | integer | 1 | Page number |
| `include_adult` | boolean | false | Include adult content |
| `first_air_date_year` | integer | — | Filter by first air year |

**Returns:** `{ page, results: TVSeriesSummary[], total_pages, total_results }`

**Source:** [TMDB Search TV](https://developer.themoviedb.org/reference/search-tv)

#### 4.1.3 `search_people`

**Description:** Search for people (actors, crew) by name.

**Parameters:**

| Parameter | Type | Default | Description |
|---|---|---|---|
| `query` | string | **required** | Search text |
| `language` | string | "en-US" | ISO 639-1 + ISO 3166-1 |
| `page` | integer | 1 | Page number |
| `include_adult` | boolean | false | Include adult content |

**Returns:** `{ page, results: PersonSummary[], total_pages, total_results }`

**Source:** [TMDB Search Person](https://developer.themoviedb.org/reference/search-person)

### 4.2 Discovery Tools

#### 4.2.1 `discover_movie`

**Description:** Find movies using 30+ filters and sort options.

**Parameters (selected major ones):**

| Parameter | Type | Default | Description |
|---|---|---|---|
| `language` | string | "en-US" | Language |
| `page` | integer | 1 | Page (1–1000) |
| `sort_by` | string | "popularity.desc" | Sort: `popularity.asc\|.desc`, `revenue.asc\|.desc`, `primary_release_date.asc\|.desc`, `vote_average.asc\|.desc`, `vote_count.asc\|.desc` |
| `include_adult` | boolean | false | Adult filter |
| `include_video` | boolean | false | Include video-only |
| `primary_release_year` | integer | — | Filter by year |
| `primary_release_date.gte` | string (date) | — | Release date >= |
| `primary_release_date.lte` | string (date) | — | Release date <= |
| `release_date.gte` | string (date) | — | Any release date >= |
| `release_date.lte` | string (date) | — | Any release date <= |
| `with_genres` | string | — | Comma(AND)\|pipe(OR) separated genre IDs |
| `without_genres` | string | — | Exclude genres |
| `with_keywords` | string | — | Comma(AND)\|pipe(OR) keyword IDs |
| `vote_average.gte` | float | — | Min vote average |
| `vote_average.lte` | float | — | Max vote average |
| `vote_count.gte` | integer | — | Min vote count |
| `with_original_language` | string | — | ISO 639-1 filter |
| `region` | string | — | ISO 3166-1 region |
| `certification` | string | — | Certification (use with `certification_country`) |
| `certification.gte` | string | — | Min certification level |
| `certification.lte` | string | — | Max certification level |
| `certification_country` | string | — | Certification country |
| `with_companies` | string | — | Comma/pipe separated company IDs |
| `with_release_type` | integer | — | 1=Premiere, 2=Theatrical (limited), 3=Theatrical, 4=Digital, 5=Physical, 6=TV |

**Returns:** `{ page, results: MovieSummary[], total_pages, total_results }`

**Errors:** `401` (invalid key)

**Notes:** Comma-separated values act as AND; pipe-separated act as OR. Unknown parameters silently ignored (returns unfiltered results).

**Source:** [TMDB Discover Movie](https://developer.themoviedb.org/reference/discover-movie)

#### 4.2.2 `discover_tv`

**Description:** Find TV shows using 30+ filters.

**Parameters (selected major ones):**

| Parameter | Type | Default | Description |
|---|---|---|---|
| `language` | string | "en-US" | Language |
| `page` | integer | 1 | Page |
| `sort_by` | string | "popularity.desc" | Sort options |
| `include_adult` | boolean | false | Adult filter |
| `first_air_date.gte` | string (date) | — | First air date >= |
| `first_air_date.lte` | string (date) | — | First air date <= |
| `first_air_date_year` | integer | — | Specific year |
| `with_genres` | string | — | Genre IDs (comma=AND, pipe=OR) |
| `with_networks` | string | — | Network IDs |
| `vote_average.gte` | float | — | Min rating |
| `vote_count.gte` | integer | — | Min votes |
| `with_original_language` | string | — | Language filter |
| `timezone` | string | — | Timezone for air dates |

**Returns:** `{ page, results: TVSeriesSummary[], total_pages, total_results }`

**Source:** [TMDB Discover TV](https://developer.themoviedb.org/reference/discover-tv)

### 4.3 Details & Retrieval Tools

#### 4.3.1 `get_movie_details`

**Description:** Get full details for a movie by ID.

**Parameters:**

| Parameter | Type | Default | Description |
|---|---|---|---|
| `movie_id` | integer | **required** | TMDB movie ID |
| `language` | string | "en-US" | Language |
| `append_to_response` | string | — | Comma-separated sub-resources (max 20): `videos`, `credits`, `images`, `external_ids`, `keywords`, `recommendations`, `similar`, `reviews`, `watch/providers`, `release_dates` |

**Returns:** Full Movie object (see §3.1) + appended sub-resources.

**Source:** [TMDB Movie Details](https://developer.themoviedb.org/reference/movie-details)

#### 4.3.2 `get_tv_series_details`

**Description:** Get full details for a TV series by ID.

**Parameters:**

| Parameter | Type | Default | Description |
|---|---|---|---|
| `series_id` | integer | **required** | TMDB series ID |
| `language` | string | "en-US" | Language |
| `append_to_response` | string | — | Sub-resources: `videos`, `credits`, `images`, `external_ids`, `keywords`, `recommendations`, `similar`, `reviews`, `watch/providers`, `content_ratings` |

**Returns:** Full TVSeries object (see §3.2).

**Source:** [TMDB TV Series Details](https://developer.themoviedb.org/reference/tv-series-details)

#### 4.3.3 `get_tv_season_details`

**Description:** Get details for a specific season.

**Parameters:**

| Parameter | Type | Default | Description |
|---|---|---|---|
| `series_id` | integer | **required** | TMDB series ID |
| `season_number` | integer | **required** | Season number (0 = specials) |
| `language` | string | "en-US" | Language |
| `append_to_response` | string | — | Sub-resources |

**Returns:** Full TVSeason object with `episodes` array.

**Source:** [TMDB TV Season Details](https://developer.themoviedb.org/reference/tv-season-details)

#### 4.3.4 `get_tv_episode_details`

**Description:** Get details for a specific episode.

**Parameters:**

| Parameter | Type | Default | Description |
|---|---|---|---|
| `series_id` | integer | **required** | TMDB series ID |
| `season_number` | integer | **required** | Season number |
| `episode_number` | integer | **required** | Episode number |
| `language` | string | "en-US" | Language |
| `append_to_response` | string | — | Sub-resources |

**Returns:** Full TVEpisode object with `crew` and `guest_stars`.

**Source:** [TMDB TV Episode Details](https://developer.themoviedb.org/reference/tv-episode-details)

#### 4.3.5 `get_person_details`

**Description:** Get details for a person.

**Parameters:**

| Parameter | Type | Default | Description |
|---|---|---|---|
| `person_id` | integer | **required** | TMDB person ID |
| `language` | string | "en-US" | Language |
| `append_to_response` | string | — | Sub-resources: `movie_credits`, `tv_credits`, `images`, `external_ids` |

**Returns:** Full Person object (see §3.5).

**Source:** [TMDB Person Details](https://developer.themoviedb.org/reference/person-details)

#### 4.3.6 `get_collection_details`

**Description:** Get collection details by ID.

**Parameters:**

| Parameter | Type | Default | Description |
|---|---|---|---|
| `collection_id` | integer | **required** | Collection ID |
| `language` | string | "en-US" | Language |

**Returns:** Full Collection object with `parts` array (movies in the collection).

**Source:** [TMDB Collection Details](https://developer.themoviedb.org/reference/collection-details)

### 4.4 Trending Tools

#### 4.4.1 `get_trending`

**Description:** Get trending content across all media types, or filtered by a specific type.

**Parameters:**

| Parameter | Type | Default | Description |
|---|---|---|---|
| `media_type` | string | **required** | `"all"`, `"movie"`, `"tv"`, `"person"` |
| `time_window` | string | **required** | `"day"` or `"week"` |
| `language` | string | "en-US" | Language |

**Returns:** Paginated array of mixed-type results (movies, TV shows, or people depending on `media_type`).

**Source:** [TMDB Trending All](https://developer.themoviedb.org/reference/trending-all)

### 4.5 Genre Tools

#### 4.5.1 `get_movie_genres`

**Description:** Get the official list of movie genres.

**Parameters:**

| Parameter | Type | Default | Description |
|---|---|---|---|
| `language` | string | "en" | Language |

**Returns:** `{ genres: Genre[] }`

**Source:** [TMDB Genre Movie List](https://developer.themoviedb.org/reference/genre-movie-list)

#### 4.5.2 `get_tv_genres`

**Description:** Get the official list of TV show genres.

**Parameters:**

| Parameter | Type | Default | Description |
|---|---|---|---|
| `language` | string | "en" | Language |

**Returns:** `{ genres: Genre[] }`

**Source:** [TMDB Genre TV List](https://developer.themoviedb.org/reference/genre-tv-list)

### 4.6 Authentication Tools

#### 4.6.1 `create_request_token`

**Description:** Create a temporary request token (step 1 of user auth). Expires in 60 minutes.

**Parameters:** None (uses API key from environment/configuration).

**Returns:** `{ success: bool, request_token: string, expires_at: string }`

**Source:** [TMDB Authentication Docs](https://developer.themoviedb.org/docs/authentication-user)

#### 4.6.2 `create_session`

**Description:** Create a fully valid session ID from an approved request token (step 3 of user auth).

**Parameters:**

| Parameter | Type | Default | Description |
|---|---|---|---|
| `request_token` | string | **required** | Approved request token |

**Returns:** `{ success: bool, session_id: string }`

**Source:** [TMDB Create Session](https://developer.themoviedb.org/reference/authentication-create-session)

#### 4.6.3 `create_guest_session`

**Description:** Create a guest session for anonymous rating (expires after 60 minutes of inactivity).

**Parameters:** None

**Returns:** `{ success: bool, guest_session_id: string, expires_at: string }`

**Source:** [TMDB Authentication Docs](https://developer.themoviedb.org/docs/authentication-user)

### 4.7 Account & User Action Tools

#### 4.7.1 `get_account_details`

**Description:** Get the public details of an account.

**Parameters:**

| Parameter | Type | Default | Description |
|---|---|---|---|
| `account_id` | integer | **required** | TMDB account ID |
| `session_id` | string | **required** | Valid session ID |

**Returns:** Account object (see §3.10).

**Source:** [TMDB Account Details](https://developer.themoviedb.org/reference/account-details)

#### 4.7.2 `add_favorite`

**Description:** Mark or unmark a movie/TV show as favorite.

**Parameters:**

| Parameter | Type | Default | Description |
|---|---|---|---|
| `account_id` | integer | **required** | Account ID |
| `session_id` | string | **required** | Valid session ID |
| `media_type` | string | **required** | `"movie"` or `"tv"` |
| `media_id` | integer | **required** | Movie or TV ID |
| `favorite` | boolean | **required** | `true` to add, `false` to remove |

**Returns:** `{ status_code: int, status_message: string }`

**Errors:** `401` (invalid session), `403` (insufficient permissions)

**Source:** [TMDB Add Favorite](https://developer.themoviedb.org/reference/account-add-favorite)

#### 4.7.3 `add_to_watchlist`

**Description:** Add or remove a movie/TV show from the account's watchlist.

**Parameters:**

| Parameter | Type | Default | Description |
|---|---|---|---|
| `account_id` | integer | **required** | Account ID |
| `session_id` | string | **required** | Valid session ID |
| `media_type` | string | **required** | `"movie"` or `"tv"` |
| `media_id` | integer | **required** | Movie or TV ID |
| `watchlist` | boolean | **required** | `true` to add, `false` to remove |

**Returns:** `{ status_code: int, status_message: string }`

**Source:** [TMDB Add To Watchlist](https://developer.themoviedb.org/reference/account-add-to-watchlist)

#### 4.7.4 `rate_movie`

**Description:** Rate a movie (0.5–10.0 scale). Removes the movie from watchlist if present.

**Parameters:**

| Parameter | Type | Default | Description |
|---|---|---|---|
| `movie_id` | integer | **required** | Movie ID |
| `value` | float | **required** | Rating value (0.5–10.0, step 0.5) |
| `session_id` | string | — | Session ID (mutually exclusive with `guest_session_id`) |
| `guest_session_id` | string | — | Guest session ID |

**Returns:** `{ status_code: int, status_message: string }`

**Errors:** `400` (invalid rating value), `401` (no valid session)

**Important:** By default, rating a movie removes it from the watchlist. Source: [TMDB Add Rating](https://developer.themoviedb.org/reference/movie-add-rating)

#### 4.7.5 `rate_tv`

**Description:** Rate a TV show (0.5–10.0).

**Parameters:**

| Parameter | Type | Default | Description |
|---|---|---|---|
| `series_id` | integer | **required** | TV series ID |
| `value` | float | **required** | Rating value (0.5–10.0) |
| `session_id` | string | — | Session ID |
| `guest_session_id` | string | — | Guest session ID |

**Returns:** `{ status_code: int, status_message: string }`

#### 4.7.6 `delete_movie_rating`

**Description:** Delete/remove a user rating for a movie.

**Parameters:**

| Parameter | Type | Default | Description |
|---|---|---|---|
| `movie_id` | integer | **required** | Movie ID |
| `session_id` | string | — | Session ID |
| `guest_session_id` | string | — | Guest session ID |

**Returns:** `{ status_code: int, status_message: string }`

**Source:** [TMDB Delete Rating](https://developer.themoviedb.org/reference/movie-delete-rating)

#### 4.7.7 `get_favorite_movies`

**Description:** Get the account's favorite movies.

**Parameters:**

| Parameter | Type | Default | Description |
|---|---|---|---|
| `account_id` | integer | **required** | Account ID |
| `session_id` | string | **required** | Valid session ID |
| `language` | string | "en-US" | Language |
| `page` | integer | 1 | Page |
| `sort_by` | string | "created_at.asc" | Sort order |

**Returns:** Paginated list of MovieSummary objects.

**Source:** [TMDB Favorite Movies](https://developer.themoviedb.org/reference/account-get-favorites)

#### 4.7.8 `get_watchlist_movies`

**Description:** Get the account's watchlist movies.

**Parameters:**

| Parameter | Type | Default | Description |
|---|---|---|---|
| `account_id` | integer | **required** | Account ID |
| `session_id` | string | **required** | Valid session ID |
| `language` | string | "en-US" | Language |
| `page` | integer | 1 | Page |
| `sort_by` | string | "created_at.asc" | Sort order |

**Returns:** Paginated list of MovieSummary objects.

**Source:** [TMDB Watchlist Movies](https://developer.themoviedb.org/reference/account-watchlist-movies)

#### 4.7.9 `get_rated_movies`

**Description:** Get movies rated by the account.

**Parameters:**

| Parameter | Type | Default | Description |
|---|---|---|---|
| `account_id` | integer | **required** | Account ID |
| `session_id` | string | **required** | Valid session ID |
| `language` | string | "en-US" | Language |
| `page` | integer | 1 | Page |
| `sort_by` | string | "created_at.asc" | Sort order |

**Returns:** Paginated list of MovieSummary objects with user's `rating` value appended.

**Source:** [TMDB Rated Movies](https://developer.themoviedb.org/reference/account-rated-movies)

#### 4.7.10 `get_movie_account_states`

**Description:** Get the account state (favorite, watchlist, rating) for a specific movie.

**Parameters:**

| Parameter | Type | Default | Description |
|---|---|---|---|
| `movie_id` | integer | **required** | Movie ID |
| `session_id` | string | **required** | Valid session ID |

**Returns:** `AccountState` object: `{ id, favorite, rated, watchlist }`

---

## 5. State & Rules

### 5.1 Authentication State Machine

```
API Key (read-only)
    |
    v
Create Request Token  ──> User Authorizes ──> Create Session
(expires 60 min)           (approve via TMDB)    (returns session_id)
    |
    v                                              |
Create Guest Session ──────────────────────────────┘
(expires 60 min                                     (guest_session_id
 inactivity)                                         for writing)
```

**Rules:**
- A `request_token` auto-expires 60 minutes after creation if not approved.
- A `guest_session_id` auto-expires after 60 minutes of inactivity.
- A `session_id` does not expire on its own but can be invalidated by the user (password change, etc.).
- Write operations (rating, favorite, watchlist) require either `session_id` or `guest_session_id`.
- Read operations require only the API key (Bearer token).

**Source:** [TMDB Authentication User](https://developer.themoviedb.org/docs/authentication-user)

### 5.2 Movie/Content State Machine

Movies and TV shows are not mutable via the API (they are fixed reference data). However, the USER's relationship with them is stateful:

```
Unrated ──> Rate ──> Rated
               │
               └──> Delete Rating ──> Unrated

Not Favorite ──> Add Favorite ──> Favorited
Favorited ──> Add Favorite(false) ──> Not Favorite

Not Watchlisted ──> Add to Watchlist ──> Watchlisted
Watchlisted ──> Add to Watchlist(false) ──> Not Watchlisted
```

### 5.3 Cross-Entity Rules

1. **Rating removes from watchlist**: By default, when a user rates a movie that is in their watchlist, it is automatically removed. This is documented behavior from TMDB: *"By default, we will remove a rated item from your watchlist if it's present."* (Source: [TMDB Add Rating](https://developer.themoviedb.org/reference/movie-add-rating))

2. **Append-to-response**: Multiple sub-resources can be fetched in a single call via the `append_to_response` parameter (comma-separated, max 20 items). This applies to movie, TV series, TV season, TV episode, person, and collection details calls. (Source: [TMDB Append To Response](https://developer.themoviedb.org/docs/append-to-response))

3. **Discover AND/OR logic**: Comma-separated filter values act as AND; pipe-separated act as OR. For example, `with_genres=28,12` finds movies that are BOTH Action AND Adventure; `with_genres=28|12` finds movies that are EITHER Action OR Adventure. (Source: [TMDB Discover Movie](https://developer.themoviedb.org/reference/discover-movie))

4. **Release type precedence**: When `with_release_type` and `region` are specified together, the release date returned is the earliest date matching the query. The order of release type values matters (e.g., `2|3` vs `3|2` changes which date is returned). (Source: [TMDB Discover Movie](https://developer.themoviedb.org/reference/discover-movie))

5. **Silent parameter ignoring**: Unknown/bogus query parameters on discover endpoints return HTTP 200 with unfiltered results rather than an error, making it invisible to the caller that the filter was ignored. (Source: [TMDB live-API notes](https://github.com/adamayoung/TMDb/blob/main/knowledge/tmdb-api-notes.md))

6. **Guest session limitations**: Guest sessions can rate movies/TV but cannot access favorites, watchlists, or account details.

### 5.4 Temporal Rules

| Rule | Detail |
|---|---|
| Request token expiry | 60 minutes from creation, if not approved |
| Guest session expiry | 60 minutes from last activity |
| Trending time windows | `day` or `week` (UTC-based) |
| Daily ID exports | TMDB provides daily exports of all valid IDs for sync |
| Rate limiting | TMDB enforces rate limits (typically 40 requests per 10 seconds for free tier) |
| HTTP caching | GET responses return `Cache-Control: public, max-age=...` with varying durations (trending: ~1-6 min, movie details: ~5 hours) |

---

## 6. Reference Data

### 6.1 Movie Genre Lookup Table

| ID | Name |
|---|---|
| 28 | Action |
| 12 | Adventure |
| 16 | Animation |
| 35 | Comedy |
| 80 | Crime |
| 99 | Documentary |
| 18 | Drama |
| 10751 | Family |
| 14 | Fantasy |
| 36 | History |
| 27 | Horror |
| 10402 | Music |
| 9648 | Mystery |
| 10749 | Romance |
| 878 | Science Fiction |
| 10770 | TV Movie |
| 53 | Thriller |
| 10752 | War |
| 37 | Western |

**Source:** [TMDB Genre Movie List](https://developer.themoviedb.org/reference/genre-movie-list)

### 6.2 TV Genre Lookup Table

| ID | Name |
|---|---|
| 10759 | Action & Adventure |
| 16 | Animation |
| 35 | Comedy |
| 80 | Crime |
| 99 | Documentary |
| 18 | Drama |
| 10751 | Family |
| 10762 | Kids |
| 9648 | Mystery |
| 10763 | News |
| 10764 | Reality |
| 10765 | Sci-Fi & Fantasy |
| 10766 | Soap |
| 10767 | Talk |
| 10768 | War & Politics |
| 37 | Western |

**Source:** [TMDB Genre TV List](https://developer.themoviedb.org/reference/genre-tv-list)

### 6.3 Discover Sort Options

| Value | Description |
|---|---|
| `popularity.asc` | Popularity ascending |
| `popularity.desc` | Popularity descending (default) |
| `revenue.asc` | Revenue ascending |
| `revenue.desc` | Revenue descending |
| `primary_release_date.asc` | Primary release date ascending |
| `primary_release_date.desc` | Primary release date descending |
| `original_title.asc` | Original title ascending |
| `original_title.desc` | Original title descending |
| `vote_average.asc` | Vote average ascending |
| `vote_average.desc` | Vote average descending |
| `vote_count.asc` | Vote count ascending |
| `vote_count.desc` | Vote count descending |

**Source:** [TMDB Discover Movie](https://developer.themoviedb.org/reference/discover-movie)

### 6.4 Person Gender Values

| Value | Meaning |
|---|---|
| 0 | Not set / Not specified |
| 1 | Female |
| 2 | Male |
| 3 | Non-binary |

**Source:** [TMDB Person Details](https://developer.themoviedb.org/reference/person-details)

### 6.5 Movie Status Values

| Value | Description |
|---|---|
| Rumored | Rumored but unconfirmed |
| Planned | In planning stages |
| In Production | Currently being filmed |
| Post Production | Filming complete, in editing |
| Released | Publicly released |
| Canceled | Production canceled |

### 6.6 TV Series Status Values

| Value | Description |
|---|---|
| Returning Series | Still airing new episodes |
| Planned | Confirmed but not yet filming |
| In Production | Currently filming |
| Ended | Series concluded |
| Canceled | Canceled before conclusion |
| Pilot | Only a pilot episode exists |

### 6.7 Release Type Values (for Discover filtering)

| ID | Description |
|---|---|
| 1 | Premiere |
| 2 | Theatrical (limited) |
| 3 | Theatrical |
| 4 | Digital |
| 5 | Physical |
| 6 | TV |

### 6.8 Sample Movie Reference Data

These IDs and titles can be used by the environment for testing and demos:

| ID | Title | Year |
|---|---|---|
| 11 | Star Wars | 1977 |
| 550 | Fight Club | 1999 |
| 680 | Pulp Fiction | 1994 |
| 155 | The Dark Knight | 2008 |
| 27205 | Inception | 2010 |
| 244786 | Whiplash | 2014 |
| 157336 | Interstellar | 2014 |
| 76341 | Mad Max: Fury Road | 2015 |
| 299536 | Avengers: Infinity War | 2018 |
| 569094 | Spider-Man: Across the Spider-Verse | 2023 |

### 6.9 Sample TV Series Reference Data

| ID | Name | First Air Date |
|---|---|---|
| 1399 | Game of Thrones | 2011 |
| 1668 | Friends | 1994 |
| 1429 | Breaking Bad | 2008 |
| 60625 | Rick and Morty | 2013 |
| 1416 | Grey's Anatomy | 2005 |
| 1396 | Breaking Bad (alternative ID, actually 1396) — *Correction: Breaking Bad is ID 1396* |

### 6.10 Sample Person Reference Data

| ID | Name | Known For |
|---|---|---|
| 31 | Tom Hanks | Acting |
| 6193 | Leonardo DiCaprio | Acting |
| 500 | Meryl Streep | Acting |
| 2524 | Tom Hardy | Acting |
| 18918 | Dwayne Johnson | Acting |
| 1032 | Steven Spielberg | Directing |
| 138 | Quentin Tarantino | Directing |

### 6.11 API Status Codes

| Code | Message |
|---|---|
| 1 | Success |
| 2 | Invalid service: this service does not exist |
| 3 | Authentication failed: you do not have permissions to access the service |
| 4 | Invalid format: this service doesn't exist in that format |
| 5 | Invalid parameters: your request parameters are incorrect |
| 6 | Invalid id: the pre-requisite id is invalid or not found |
| 7 | Invalid API key: you must be granted a valid key |
| 8 | Duplicate entry: the data you tried to submit already exists |
| 9 | Service offline: this service is temporarily offline |
| 10 | Suspended API key: access to your account has been suspended |
| 11 | Internal error: the service is temporarily unavailable |
| 12 | The record/object was updated/deleted successfully |
| 13 | The method was parsed correctly but the request has no valid content |
| 14 | The request timed out |
| 15 | The service is maintainence [sic] |
| 16 | Too many requests |
| 17 | Invalid session |
| 18 | Page not found |
| 19 | Method/endpoint not found |

**Source:** TMDB API error responses observed across endpoints.

---

## Implementation Notes for Code Agent

1. **Fake API mode**: Since this is a simulation, seed the environment with the reference data tables above plus 20–50 realistic movie/TV/person records with full metadata matching the entity schemas.

2. **Session simulation**: Simulate the 3-step authentication flow internally:
   - `create_request_token` → generates token, marks as pending
   - Simulate user approval automatically (or via a config flag)
   - `create_session` → returns session_id linked to a simulated account

3. **State storage**: Track per-account state for favorites, watchlists, and ratings in an in-memory store. Enforce the "rating removes from watchlist" rule.

4. **Pagination**: All list endpoints return `{ page, results, total_pages, total_results }` with max 20 results per page. Default to returning all results if page=1 and total ≤ 20.

5. **Append-to-response**: Support comma-separated `append_to_response` on details endpoints; merge sub-resource data into the response.

6. **Error codes**: Return structured errors matching the TMDB format: `{ success: false, status_code: int, status_message: string }`.

7. **Discover filter logic**: Implement comma=AND, pipe=OR semantics for multi-value filters. Silently ignore unknown parameters.

8. **Rate limiting**: Optionally simulate rate limiting (40 req/10s) with a configurable threshold.