"""TMDB (The Movie Database) API v3 — Environment.

A content discovery, metadata, and user-account environment for movies,
TV shows, and people. Implements TMDB v3 API semantics.
"""

from __future__ import annotations

from typing import Dict, List, Optional

from pydantic import BaseModel, Field
from src.utils.decorator import tool


# ---------------------------------------------------------------------------
# Database Schema — Pydantic v2 models
# ---------------------------------------------------------------------------

class Genre(BaseModel):
    """A content category used for filtering and discovery."""
    id: int = Field(..., ge=1, description="Genre identifier (≥1)")
    name: str = Field(..., description="Genre display name")


class ProductionCompany(BaseModel):
    """A company involved in producing a movie or TV show."""
    id: int = Field(..., ge=1, description="Company identifier (≥1)")
    name: str = Field(..., description="Company name")
    logo_path: Optional[str] = Field(default=None, description="Logo image path")
    origin_country: str = Field(default="", description="Country of origin (ISO 3166-1)")


class Network(BaseModel):
    """A TV network or streaming service."""
    id: int = Field(..., ge=1, description="Network identifier (≥1)")
    name: str = Field(..., description="Network name")
    logo_path: Optional[str] = Field(default=None, description="Logo image path")
    origin_country: str = Field(default="", description="Country of origin")


class Person(BaseModel):
    """A cast or crew member (actor, director, writer, etc.)."""
    id: int = Field(..., ge=1, description="Unique person identifier (≥1)")
    name: str = Field(..., description="Full name")
    biography: Optional[str] = Field(default=None, description="Biographical text")
    birthday: Optional[str] = Field(default=None, description="Date of birth")
    deathday: Optional[str] = Field(default=None, description="Date of death")
    gender: int = Field(default=0, ge=0, le=3, description="0=Not set, 1=Female, 2=Male, 3=Non-binary")
    known_for_department: Optional[str] = Field(default=None, description="Primary department (e.g. 'Acting')")
    popularity: float = Field(default=0, ge=0, description="Popularity score")
    profile_path: Optional[str] = Field(default=None, description="Profile image path")
    also_known_as: List[str] = Field(default=[], description="Alternate names")
    place_of_birth: Optional[str] = Field(default=None, description="Birthplace")
    homepage: Optional[str] = Field(default=None, description="Personal website")
    imdb_id: Optional[str] = Field(default=None, description="IMDb identifier")


class Collection(BaseModel):
    """A group of movies that belong together (trilogies, franchises)."""
    id: int = Field(..., ge=1, description="Collection identifier (≥1)")
    name: str = Field(..., description="Collection name")
    overview: Optional[str] = Field(default=None, description="Collection synopsis")
    poster_path: Optional[str] = Field(default=None, description="Poster path")
    backdrop_path: Optional[str] = Field(default=None, description="Backdrop path")
    parts: List[dict] = Field(default=[], description="Movies in this collection")


class TVEpisode(BaseModel):
    """A single episode within a TV season."""
    id: int = Field(..., ge=1, description="Episode identifier (≥1)")
    name: str = Field(..., description="Episode title")
    overview: Optional[str] = Field(default=None, description="Episode synopsis")
    episode_number: int = Field(..., ge=1, description="Episode number within season (≥1)")
    season_number: int = Field(..., ge=0, description="Season number (≥0)")
    air_date: Optional[str] = Field(default=None, description="Original air date")
    runtime: int = Field(default=0, ge=0, description="Runtime in minutes")
    vote_average: float = Field(default=0, ge=0, le=10, description="Average rating (0.0–10.0)")
    vote_count: int = Field(default=0, ge=0, description="Number of votes")
    still_path: Optional[str] = Field(default=None, description="Episode still image")
    crew: List[dict] = Field(default=[], description="Episode crew")
    guest_stars: List[dict] = Field(default=[], description="Guest star appearances")
    production_code: Optional[str] = Field(default=None, description="Production code")


class TVSeason(BaseModel):
    """A numbered season within a TV series."""
    id: int = Field(..., ge=1, description="Season identifier (≥1)")
    season_number: int = Field(..., ge=0, description="Season number (0 = specials)")
    name: str = Field(..., description="Season name")
    overview: Optional[str] = Field(default=None, description="Season synopsis")
    air_date: Optional[str] = Field(default=None, description="First episode date of season")
    episode_count: int = Field(default=0, ge=0, description="Number of episodes")
    poster_path: Optional[str] = Field(default=None, description="Season poster")
    episodes: List[dict] = Field(default=[], description="Episodes in this season")
    mongo_id: str = Field(default="", description="Internal Mongo-style ID (was _id in TMDB API)")


class Movie(BaseModel):
    """A single film with full metadata."""
    id: int = Field(..., ge=1, description="Unique TMDB movie identifier (≥1)")
    title: str = Field(..., max_length=255, description="Movie title")
    original_title: str = Field(default="", max_length=255, description="Original language title")
    overview: str = Field(default="", max_length=2000, description="Plot synopsis")
    tagline: Optional[str] = Field(default=None, description="Marketing tagline")
    status: str = Field(default="Released", description="Release status",
                        pattern="^(Rumored|Planned|In Production|Post Production|Released|Canceled)$")
    release_date: Optional[str] = Field(default=None, description="Theatrical release date (YYYY-MM-DD)")
    runtime: Optional[int] = Field(default=None, ge=0, description="Runtime in minutes")
    budget: int = Field(default=0, ge=0, description="Budget in USD")
    revenue: int = Field(default=0, ge=0, description="Revenue in USD")
    popularity: float = Field(default=0, ge=0, description="TMDB popularity score")
    vote_average: float = Field(default=0, ge=0, le=10, description="Average user rating (0.0–10.0)")
    vote_count: int = Field(default=0, ge=0, description="Number of user votes")
    adult: bool = Field(default=False, description="Adult content flag")
    video: bool = Field(default=False, description="Has video")
    homepage: Optional[str] = Field(default=None, description="Official website URL")
    imdb_id: Optional[str] = Field(default=None, pattern=r"^tt\d{7,8}$", description="IMDb identifier")
    poster_path: Optional[str] = Field(default=None, description="Relative poster image path")
    backdrop_path: Optional[str] = Field(default=None, description="Relative backdrop image path")
    original_language: str = Field(default="en", description="ISO 639-1 code")
    origin_country: List[str] = Field(default=[], description="Production countries (ISO 3166-1)")
    genres: List[dict] = Field(default=[], description="Associated genres")
    production_companies: List[dict] = Field(default=[], description="Production companies")
    production_countries: List[dict] = Field(default=[], description="Production countries")
    spoken_languages: List[dict] = Field(default=[], description="Spoken languages")
    belongs_to_collection: Optional[dict] = Field(default=None, description="Parent collection")


class TVSeries(BaseModel):
    """A television series with season/episode hierarchy."""
    id: int = Field(..., ge=1, description="Unique TMDB series identifier (≥1)")
    name: str = Field(..., max_length=255, description="Series name")
    original_name: str = Field(default="", max_length=255, description="Original language name")
    overview: str = Field(default="", max_length=2000, description="Plot synopsis")
    status: str = Field(default="Returning Series",
                        description="Airing status",
                        pattern="^(Returning Series|Planned|In Production|Ended|Canceled|Pilot)$")
    first_air_date: Optional[str] = Field(default=None, description="First episode air date")
    last_air_date: Optional[str] = Field(default=None, description="Most recent episode air date")
    in_production: bool = Field(default=True, description="Whether actively producing")
    number_of_seasons: int = Field(default=0, ge=0, description="Total seasons")
    number_of_episodes: int = Field(default=0, ge=0, description="Total episodes")
    episode_run_time: List[int] = Field(default=[], description="Episode runtimes in minutes")
    popularity: float = Field(default=0, ge=0, description="TMDB popularity score")
    vote_average: float = Field(default=0, ge=0, le=10, description="Average user rating")
    vote_count: int = Field(default=0, ge=0, description="Number of votes")
    origin_country: List[str] = Field(default=[], description="Origin countries (ISO 3166-1)")
    original_language: str = Field(default="en", description="ISO 639-1 code")
    genres: List[dict] = Field(default=[], description="Associated genres")
    networks: List[dict] = Field(default=[], description="Broadcasting networks")
    created_by: List[dict] = Field(default=[], description="Series creators")
    last_episode_to_air: Optional[dict] = Field(default=None, description="Last aired episode")
    next_episode_to_air: Optional[dict] = Field(default=None, description="Next upcoming episode")
    seasons: List[dict] = Field(default=[], description="List of seasons")
    homepage: Optional[str] = Field(default=None, description="Official website")
    poster_path: Optional[str] = Field(default=None, description="Poster image path")
    backdrop_path: Optional[str] = Field(default=None, description="Backdrop image path")


class Account(BaseModel):
    """A TMDB user account for personalized features."""
    id: int = Field(..., ge=1, description="Account identifier (≥1)")
    username: str = Field(..., description="Username")
    name: Optional[str] = Field(default=None, description="Display name")
    avatar: dict = Field(default_factory=lambda: {"gravatar": {"hash": ""}, "tmdb": {"avatar_path": None}},
                         description="Avatar info")
    iso_639_1: str = Field(default="en", description="Language preference (ISO 639-1)")
    iso_3166_1: str = Field(default="US", description="Country preference (ISO 3166-1)")
    include_adult: bool = Field(default=False, description="Adult content filter")


class AccountState(BaseModel):
    """User's interaction state with a specific movie or TV show."""
    id: int = Field(..., ge=1, description="Media identifier")
    favorite: bool = Field(default=False, description="Whether marked as favorite")
    rated: Optional[float] = Field(default=None, description="User's rating value (0.5–10.0)")
    watchlist: bool = Field(default=False, description="Whether in watchlist")


class AuthToken(BaseModel):
    """Internal representation of an authentication token."""
    token: str = Field(..., description="Token value")
    created_at: int = Field(..., ge=0, description="Creation tick")
    expires_at: int = Field(..., ge=0, description="Expiry tick")
    approved: bool = Field(default=False, description="Whether user has approved")
    used: bool = Field(default=False, description="Whether already used to create session")


class GuestSession(BaseModel):
    """Internal representation of a guest session."""
    guest_session_id: str = Field(..., description="Guest session ID")
    created_at: int = Field(..., ge=0, description="Creation tick")
    last_activity_at: int = Field(..., ge=0, description="Last activity tick")
    expires_after_inactivity: int = Field(default=60, description="Minutes of inactivity before expiry")


class UserSession(BaseModel):
    """Internal representation of a user session."""
    session_id: str = Field(..., description="Session ID")
    account_id: int = Field(..., ge=1, description="Associated account ID")
    created_at: int = Field(..., ge=0, description="Creation tick")
    request_token: str = Field(..., description="Request token used to create this session")


class AccountData(BaseModel):
    """Per-account data: favorites, watchlist, ratings."""
    favorite_movies: Dict[int, bool] = Field(default={}, description="Movie IDs that are favorited")
    favorite_tv: Dict[int, bool] = Field(default={}, description="TV IDs that are favorited")
    watchlist_movies: Dict[int, bool] = Field(default={}, description="Movie IDs in watchlist")
    watchlist_tv: Dict[int, bool] = Field(default={}, description="TV IDs in watchlist")
    rated_movies: Dict[int, float] = Field(default={}, description="Movie ID -> rating")
    rated_tv: Dict[int, float] = Field(default={}, description="TV ID -> rating")


# ---------------------------------------------------------------------------
# Main Model — complete state
# ---------------------------------------------------------------------------

class TMDBScenario(BaseModel):
    """Top-level scenario holding the complete TMDB simulation state."""
    current_tick: int = Field(default=0, ge=0, description="Internal tick counter (deterministic time)")

    # Reference data
    movies: Dict[int, Movie] = Field(default={}, description="Movies by ID")
    tv_series: Dict[int, TVSeries] = Field(default={}, description="TV series by ID")
    tv_seasons: Dict[int, TVSeason] = Field(default={}, description="TV seasons by ID")
    tv_episodes: Dict[int, TVEpisode] = Field(default={}, description="TV episodes by ID")
    people: Dict[int, Person] = Field(default={}, description="People by ID")
    collections: Dict[int, Collection] = Field(default={}, description="Collections by ID")
    accounts: Dict[int, Account] = Field(default={}, description="Accounts by ID")
    account_data: Dict[int, AccountData] = Field(default={}, description="Per-account data")

    # Genre reference lists
    movie_genres: Dict[int, Genre] = Field(default={}, description="Movie genre definitions")
    tv_genres: Dict[int, Genre] = Field(default={}, description="TV genre definitions")

    # Authentication state
    request_tokens: Dict[str, AuthToken] = Field(default={}, description="Request tokens by token value")
    sessions: Dict[str, UserSession] = Field(default={}, description="User sessions by session_id")
    guest_sessions: Dict[str, GuestSession] = Field(default={}, description="Guest sessions by guest_session_id")

    # API key (simulated bearer token)
    api_key: str = Field(default="tmdb_api_key_v3", description="Simulated API key")

    # Token expiry configuration (in ticks/minutes)
    request_token_expiry_minutes: int = Field(default=60, description="Minutes before request token expires")
    guest_session_inactivity_minutes: int = Field(default=60, description="Minutes of inactivity before guest session expires")
    tick_minutes: int = Field(default=1, description="Minutes per tick")

    # Auto-approve request tokens (simulates user approval)
    auto_approve_tokens: bool = Field(default=True, description="Whether to auto-approve created request tokens")

    # Trending simulation data
    trending_movies_day: List[int] = Field(default=[], description="Movie IDs trending today")
    trending_tv_day: List[int] = Field(default=[], description="TV IDs trending today")
    trending_people_day: List[int] = Field(default=[], description="Person IDs trending today")
    trending_movies_week: List[int] = Field(default=[], description="Movie IDs trending this week")
    trending_tv_week: List[int] = Field(default=[], description="TV IDs trending this week")
    trending_people_week: List[int] = Field(default=[], description="Person IDs trending this week")

    # Rate limiting config
    rate_limit_enabled: bool = Field(default=False, description="Whether rate limiting is simulated")
    rate_limit_max_per_window: int = Field(default=40, description="Max requests per window")
    rate_limit_window_seconds: int = Field(default=10, description="Window in seconds")
    request_counter: int = Field(default=0, ge=0, description="Total requests made (for rate limiting simulation)")


DATABASE_SCHEMA = [
    Genre, ProductionCompany, Network, Person, Collection,
    TVEpisode, TVSeason, Movie, TVSeries, Account,
    AccountState, AuthToken, GuestSession, UserSession, AccountData,
    TMDBScenario,
]


# ---------------------------------------------------------------------------
# Environment Class
# ---------------------------------------------------------------------------

class TMDB:
    """TMDB (The Movie Database) API v3 environment.

    Provides a simulated TMDB API with search, discover, details, trending,
    genres, authentication, and account actions (ratings, favorites, watchlists).
    All state is stored in self.config.
    """

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = TMDBScenario(**config)

        # Seed reference data if empty (first-time init)
        if not self.config.movies:
            self._seed_reference_data()

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _tick(self) -> int:
        """Advance the deterministic tick counter and return current tick."""
        self.config.current_tick += 1
        return self.config.current_tick

    def _current_tick(self) -> int:
        return self.config.current_tick

    def _token_expired(self, token: AuthToken) -> bool:
        return self._current_tick() > token.expires_at

    def _guest_session_expired(self, gs: GuestSession) -> bool:
        inactive_ticks = self._current_tick() - gs.last_activity_at
        return inactive_ticks > gs.expires_after_inactivity

    def _validate_session(self, session_id: str) -> Optional[UserSession]:
        """Validate a user session. Returns the session or None."""
        session = self.config.sessions.get(session_id)
        return session

    def _validate_guest_session(self, guest_session_id: str) -> Optional[GuestSession]:
        """Validate a guest session. Returns the session or None."""
        gs = self.config.guest_sessions.get(guest_session_id)
        if gs is None:
            return None
        if self._guest_session_expired(gs):
            return None
        return gs

    def _resolve_session_or_guest(self, session_id: Optional[str],
                                   guest_session_id: Optional[str]) -> tuple:
        """Resolve authentication. Returns (account_id_or_none, is_guest, error_response)."""
        if not session_id and not guest_session_id:
            return None, False, {"status_code": 17, "status_message": "Session or guest session required."}

        if session_id:
            session = self._validate_session(session_id)
            if session is None:
                return None, False, {"status_code": 17, "status_message": "Invalid session ID."}
            return session.account_id, False, None

        if guest_session_id:
            gs = self._validate_guest_session(guest_session_id)
            if gs is None:
                return None, True, {"status_code": 17, "status_message": "Invalid or expired guest session."}
            # Touch last activity
            gs.last_activity_at = self._current_tick()
            return -1, True, None  # -1 indicates guest account

        return None, False, {"status_code": 17, "status_message": "Session or guest session required."}

    def _get_account_data(self, account_id: int) -> AccountData:
        """Get or create AccountData for a given account ID."""
        if account_id not in self.config.account_data:
            self.config.account_data[account_id] = AccountData()
        return self.config.account_data[account_id]

    def _make_movie_summary(self, movie: Movie) -> dict:
        """Create a MovieSummary dict from a Movie."""
        return {
            "id": movie.id,
            "title": movie.title,
            "original_title": movie.original_title,
            "overview": movie.overview,
            "poster_path": movie.poster_path,
            "backdrop_path": movie.backdrop_path,
            "media_type": "movie",
            "adult": movie.adult,
            "original_language": movie.original_language,
            "genre_ids": [g.get("id", 0) for g in movie.genres],
            "popularity": movie.popularity,
            "release_date": movie.release_date,
            "video": movie.video,
            "vote_average": movie.vote_average,
            "vote_count": movie.vote_count,
        }

    def _make_tv_summary(self, tv: TVSeries) -> dict:
        """Create a TVSeriesSummary dict from a TVSeries."""
        return {
            "id": tv.id,
            "name": tv.name,
            "original_name": tv.original_name,
            "overview": tv.overview,
            "poster_path": tv.poster_path,
            "backdrop_path": tv.backdrop_path,
            "media_type": "tv",
            "adult": False,
            "original_language": tv.original_language,
            "genre_ids": [g.get("id", 0) for g in tv.genres],
            "popularity": tv.popularity,
            "first_air_date": tv.first_air_date,
            "vote_average": tv.vote_average,
            "vote_count": tv.vote_count,
            "origin_country": tv.origin_country,
        }

    def _make_person_summary(self, person: Person) -> dict:
        """Create a PersonSummary dict from a Person."""
        return {
            "id": person.id,
            "name": person.name,
            "gender": person.gender,
            "known_for_department": person.known_for_department,
            "profile_path": person.profile_path,
            "popularity": person.popularity,
            "adult": False,
            "media_type": "person",
        }

    def _paginate(self, items: list, page: int, page_size: int = 20) -> dict:
        """Paginate a list of items.

        Returns { page, results, total_pages, total_results }.
        """
        total_results = len(items)
        total_pages = max(1, (total_results + page_size - 1) // page_size) if total_results > 0 else 1
        if page < 1:
            page = 1
        if page > total_pages:
            page = total_pages
        start = (page - 1) * page_size
        end = start + page_size
        results = items[start:end]
        return {
            "page": page,
            "results": results,
            "total_pages": total_pages,
            "total_results": total_results,
        }

    def _validate_rating_value(self, value: float) -> Optional[str]:
        """Validate rating value. Returns error message or None."""
        if value < 0.5 or value > 10.0:
            return "Rating value must be between 0.5 and 10.0."
        # Must be multiple of 0.5
        if abs((value * 2) - round(value * 2)) > 0.001:
            return "Rating value must be a multiple of 0.5."
        return None

    def _parse_genre_filter(self, genre_str: Optional[str]) -> tuple:
        """Parse a genre filter string into (and_ids, or_ids).

        Comma-separated = AND, pipe-separated = OR.
        Returns (set_of_and_ids, set_of_or_ids).
        """
        if not genre_str:
            return (set(), set())
        and_ids = set()
        or_ids = set()
        if "|" in genre_str:
            # Pipe-separated = OR
            for part in genre_str.split("|"):
                part = part.strip()
                if part:
                    try:
                        or_ids.add(int(part))
                    except ValueError:
                        pass
        elif "," in genre_str:
            # Comma-separated = AND
            for part in genre_str.split(","):
                part = part.strip()
                if part:
                    try:
                        and_ids.add(int(part))
                    except ValueError:
                        pass
        else:
            # Single value - treat as OR (any match)
            try:
                or_ids.add(int(genre_str.strip()))
            except ValueError:
                pass
        return (and_ids, or_ids)

    def _match_genre_filter(self, genre_ids: set, and_ids: set, or_ids: set) -> bool:
        """Check if a set of genre IDs matches the filter."""
        if not and_ids and not or_ids:
            return True
        # AND check: all must be present
        if and_ids and not and_ids.issubset(genre_ids):
            return False
        # OR check: at least one must be present
        if or_ids and not or_ids.intersection(genre_ids):
            return False
        return True

    # ------------------------------------------------------------------
    # Seed data
    # ------------------------------------------------------------------

    def _seed_reference_data(self):
        """Seed the environment with reference data from the spec."""
        self._seed_genres()
        self._seed_movies()
        self._seed_tv_series()
        self._seed_people()
        self._seed_collections()
        self._seed_accounts()
        self._seed_trending()

    def _seed_genres(self):
        """Seed movie and TV genres from reference tables."""
        movie_genre_data = [
            (28, "Action"), (12, "Adventure"), (16, "Animation"), (35, "Comedy"),
            (80, "Crime"), (99, "Documentary"), (18, "Drama"), (10751, "Family"),
            (14, "Fantasy"), (36, "History"), (27, "Horror"), (10402, "Music"),
            (9648, "Mystery"), (10749, "Romance"), (878, "Science Fiction"),
            (10770, "TV Movie"), (53, "Thriller"), (10752, "War"), (37, "Western"),
        ]
        tv_genre_data = [
            (10759, "Action & Adventure"), (16, "Animation"), (35, "Comedy"),
            (80, "Crime"), (99, "Documentary"), (18, "Drama"), (10751, "Family"),
            (10762, "Kids"), (9648, "Mystery"), (10763, "News"), (10764, "Reality"),
            (10765, "Sci-Fi & Fantasy"), (10766, "Soap"), (10767, "Talk"),
            (10768, "War & Politics"), (37, "Western"),
        ]
        for gid, gname in movie_genre_data:
            self.config.movie_genres[gid] = Genre(id=gid, name=gname)
        for gid, gname in tv_genre_data:
            self.config.tv_genres[gid] = Genre(id=gid, name=gname)

    def _seed_movies(self):
        """Seed sample movie data."""
        movie_data = [
            {
                "id": 11, "title": "Star Wars", "original_title": "Star Wars",
                "overview": "Princess Leia is captured and held hostage by the evil Imperial forces in their effort to take over the galactic Empire.",
                "tagline": "A long time ago in a galaxy far, far away...",
                "status": "Released", "release_date": "1977-05-25", "runtime": 121,
                "budget": 11000000, "revenue": 775398007, "popularity": 80.5,
                "vote_average": 8.2, "vote_count": 19000, "adult": False,
                "video": False, "homepage": "https://www.starwars.com/films/star-wars-episode-iv-a-new-hope",
                "imdb_id": "tt0076759", "original_language": "en",
                "origin_country": ["US"], "poster_path": "/6FfCtAuVAW8XJjZ7eWeLibRLWTw.jpg",
                "backdrop_path": "/zqkmTXzjkAgXmEWLRsY4UpTWCeo.jpg",
                "genres": [{"id": 12, "name": "Adventure"}, {"id": 28, "name": "Action"}, {"id": 878, "name": "Science Fiction"}],
                "production_companies": [{"id": 1, "name": "Lucasfilm", "origin_country": "US"}],
                "production_countries": [{"iso_3166_1": "US", "name": "United States of America"}],
                "spoken_languages": [{"iso_639_1": "en", "name": "English"}],
            },
            {
                "id": 550, "title": "Fight Club", "original_title": "Fight Club",
                "overview": "A ticking-lock, suspenseful thriller in which a insomniac office worker and a devil-may-care soap maker form an underground fight club.",
                "tagline": "Mischief. Mayhem. Soap.",
                "status": "Released", "release_date": "1999-10-15", "runtime": 139,
                "budget": 63000000, "revenue": 100853753, "popularity": 75.2,
                "vote_average": 8.4, "vote_count": 26000, "adult": False,
                "video": False, "imdb_id": "tt0137523", "original_language": "en",
                "origin_country": ["US"], "poster_path": "/pB8BM7pdSp6B6Ih7QZ4DrQ3PmJK.jpg",
                "backdrop_path": "/hZkgoQYus5dXo3H8T7Uef6DNknx.jpg",
                "genres": [{"id": 18, "name": "Drama"}, {"id": 53, "name": "Thriller"}],
                "production_companies": [{"id": 508, "name": "Regency Enterprises", "origin_country": "US"}],
                "production_countries": [{"iso_3166_1": "US", "name": "United States of America"}],
                "spoken_languages": [{"iso_639_1": "en", "name": "English"}],
            },
            {
                "id": 680, "title": "Pulp Fiction", "original_title": "Pulp Fiction",
                "overview": "A burger-loving hit man, his philosophical partner, a drug-addled gangster's moll, and a washed-up boxer converge in this sprawling, comedic crime caper.",
                "tagline": "Just because you are a character doesn't mean you have character.",
                "status": "Released", "release_date": "1994-09-10", "runtime": 154,
                "budget": 8000000, "revenue": 213928762, "popularity": 68.9,
                "vote_average": 8.5, "vote_count": 24000, "adult": False,
                "video": False, "imdb_id": "tt0110912", "original_language": "en",
                "origin_country": ["US"], "poster_path": "/d5iIlFn5s0ImszYzBPb8JPIfbXD.jpg",
                "backdrop_path": "/suaEOtk1N1sgg2MTM7oZd2cfVp3.jpg",
                "genres": [{"id": 53, "name": "Thriller"}, {"id": 80, "name": "Crime"}],
                "production_companies": [{"id": 4, "name": "Miramax", "origin_country": "US"}],
                "production_countries": [{"iso_3166_1": "US", "name": "United States of America"}],
                "spoken_languages": [{"iso_639_1": "en", "name": "English"}],
            },
            {
                "id": 155, "title": "The Dark Knight", "original_title": "The Dark Knight",
                "overview": "Batman raises the stakes in his war on crime. With the help of Lt. Jim Gordon and District Attorney Harvey Dent, Batman sets out to dismantle the remaining criminal organizations.",
                "tagline": "Why so serious?",
                "status": "Released", "release_date": "2008-07-16", "runtime": 152,
                "budget": 185000000, "revenue": 1004558444, "popularity": 90.1,
                "vote_average": 8.5, "vote_count": 30000, "adult": False,
                "video": False, "imdb_id": "tt0468569", "original_language": "en",
                "origin_country": ["US"], "poster_path": "/qJ2tW6WMUDux911BytT9FJVfjtf.jpg",
                "backdrop_path": "/nMKdUUepR0i5zn0y1T4CsSB5ez.jpg",
                "genres": [{"id": 28, "name": "Action"}, {"id": 80, "name": "Crime"}, {"id": 18, "name": "Drama"}],
                "production_companies": [{"id": 429, "name": "DC Comics", "origin_country": "US"}, {"id": 923, "name": "Legendary Entertainment", "origin_country": "US"}],
                "production_countries": [{"iso_3166_1": "US", "name": "United States of America"}],
                "spoken_languages": [{"iso_639_1": "en", "name": "English"}],
            },
            {
                "id": 27205, "title": "Inception", "original_title": "Inception",
                "overview": "Cobb, a skilled thief who commits corporate espionage by infiltrating the subconscious of his targets, is offered a chance to regain his old life.",
                "tagline": "Your mind is the scene of the crime.",
                "status": "Released", "release_date": "2010-07-15", "runtime": 148,
                "budget": 160000000, "revenue": 829895144, "popularity": 85.3,
                "vote_average": 8.4, "vote_count": 32000, "adult": False,
                "video": False, "imdb_id": "tt1375666", "original_language": "en",
                "origin_country": ["US"], "poster_path": "/oYuLEt3zVCKq57qu2F8dT7NIa6f.jpg",
                "backdrop_path": "/8ZTVqvKDQ8emSGUEMjsS4yHAwrp.jpg",
                "genres": [{"id": 28, "name": "Action"}, {"id": 878, "name": "Science Fiction"}, {"id": 12, "name": "Adventure"}],
                "production_companies": [{"id": 923, "name": "Legendary Entertainment", "origin_country": "US"}, {"id": 9996, "name": "Syncopy", "origin_country": "GB"}],
                "production_countries": [{"iso_3166_1": "US", "name": "United States of America"}, {"iso_3166_1": "GB", "name": "United Kingdom"}],
                "spoken_languages": [{"iso_639_1": "en", "name": "English"}],
            },
            {
                "id": 244786, "title": "Whiplash", "original_title": "Whiplash",
                "overview": "Under the direction of a ruthless instructor, a talented young drummer begins to pursue perfection at any cost.",
                "tagline": "The road to greatness can take you to the edge.",
                "status": "Released", "release_date": "2014-10-10", "runtime": 106,
                "budget": 3300000, "revenue": 49217875, "popularity": 55.7,
                "vote_average": 8.4, "vote_count": 13000, "adult": False,
                "video": False, "imdb_id": "tt2582802", "original_language": "en",
                "origin_country": ["US"], "poster_path": "/7fn624j5lj3xTme2SgiLCeuedmO.jpg",
                "backdrop_path": "/6oCHlhgKxZo1C8byYzVfH2GWTj4.jpg",
                "genres": [{"id": 18, "name": "Drama"}, {"id": 10402, "name": "Music"}],
                "production_companies": [{"id": 10163, "name": "Bold Films", "origin_country": "US"}],
                "production_countries": [{"iso_3166_1": "US", "name": "United States of America"}],
                "spoken_languages": [{"iso_639_1": "en", "name": "English"}],
            },
            {
                "id": 157336, "title": "Interstellar", "original_title": "Interstellar",
                "overview": "The adventures of a group of explorers who make use of a newly discovered wormhole to surpass the limitations on human space travel.",
                "tagline": "Mankind was born on Earth. It was never meant to die here.",
                "status": "Released", "release_date": "2014-11-05", "runtime": 169,
                "budget": 165000000, "revenue": 701729206, "popularity": 82.1,
                "vote_average": 8.4, "vote_count": 29000, "adult": False,
                "video": False, "imdb_id": "tt0816692", "original_language": "en",
                "origin_country": ["US"], "poster_path": "/gEU2QniE6E77NI6lCU6MxlNBvIx.jpg",
                "backdrop_path": "/rAiYTfKGqDCRIIqo664sY9XZIvQ.jpg",
                "genres": [{"id": 12, "name": "Adventure"}, {"id": 18, "name": "Drama"}, {"id": 878, "name": "Science Fiction"}],
                "production_companies": [{"id": 923, "name": "Legendary Entertainment", "origin_country": "US"}, {"id": 9996, "name": "Syncopy", "origin_country": "GB"}],
                "production_countries": [{"iso_3166_1": "US", "name": "United States of America"}, {"iso_3166_1": "GB", "name": "United Kingdom"}],
                "spoken_languages": [{"iso_639_1": "en", "name": "English"}],
            },
            {
                "id": 76341, "title": "Mad Max: Fury Road", "original_title": "Mad Max: Fury Road",
                "overview": "An apocalyptic story set in the furthest reaches of our planet, in a stark desert landscape where humanity is broken.",
                "tagline": "What a lovely day!",
                "status": "Released", "release_date": "2015-05-13", "runtime": 120,
                "budget": 150000000, "revenue": 378858340, "popularity": 60.3,
                "vote_average": 7.6, "vote_count": 19000, "adult": False,
                "video": False, "imdb_id": "tt1392190", "original_language": "en",
                "origin_country": ["AU"], "poster_path": "/8tZYtuWezp8Jbc7HYW2YrtH5Zkb.jpg",
                "backdrop_path": "/lP5eKhINZP8F2m3SFKqY04qYr7.jpg",
                "genres": [{"id": 28, "name": "Action"}, {"id": 12, "name": "Adventure"}, {"id": 878, "name": "Science Fiction"}],
                "production_companies": [{"id": 79, "name": "Village Roadshow Pictures", "origin_country": "AU"}],
                "production_countries": [{"iso_3166_1": "AU", "name": "Australia"}],
                "spoken_languages": [{"iso_639_1": "en", "name": "English"}],
            },
            {
                "id": 299536, "title": "Avengers: Infinity War", "original_title": "Avengers: Infinity War",
                "overview": "The Avengers and their allies must be willing to sacrifice all in an attempt to defeat the powerful Thanos.",
                "tagline": "An entire universe. Once and for all.",
                "status": "Released", "release_date": "2018-04-25", "runtime": 149,
                "budget": 316000000, "revenue": 2048359754, "popularity": 95.8,
                "vote_average": 8.3, "vote_count": 23000, "adult": False,
                "video": False, "imdb_id": "tt4154756", "original_language": "en",
                "origin_country": ["US"], "poster_path": "/7WsyChQLEftFiDOVTGkv3hFpyyt.jpg",
                "backdrop_path": "/bOGkgRGdhnBYIIYzQ7I4J3Hr1oG.jpg",
                "genres": [{"id": 12, "name": "Adventure"}, {"id": 28, "name": "Action"}, {"id": 878, "name": "Science Fiction"}],
                "production_companies": [{"id": 420, "name": "Marvel Studios", "origin_country": "US"}],
                "production_countries": [{"iso_3166_1": "US", "name": "United States of America"}],
                "spoken_languages": [{"iso_639_1": "en", "name": "English"}],
            },
            {
                "id": 569094, "title": "Spider-Man: Across the Spider-Verse", "original_title": "Spider-Man: Across the Spider-Verse",
                "overview": "Miles Morales catapults across the Multiverse, where he encounters a team of Spider-People charged with protecting its existence.",
                "tagline": "It's how you wear the mask that matters.",
                "status": "Released", "release_date": "2023-06-02", "runtime": 140,
                "budget": 100000000, "revenue": 690824738, "popularity": 70.4,
                "vote_average": 8.4, "vote_count": 6000, "adult": False,
                "video": False, "imdb_id": "tt9362722", "original_language": "en",
                "origin_country": ["US"], "poster_path": "/8Vt6mWEReuy4Of61Lnj5Xj704m8.jpg",
                "backdrop_path": "/5g9B13QmFxRKJ8AMM8ZXnP02bXy.jpg",
                "genres": [{"id": 16, "name": "Animation"}, {"id": 28, "name": "Action"}, {"id": 12, "name": "Adventure"}],
                "production_companies": [{"id": 5, "name": "Columbia Pictures", "origin_country": "US"}],
                "production_countries": [{"iso_3166_1": "US", "name": "United States of America"}],
                "spoken_languages": [{"iso_639_1": "en", "name": "English"}],
            },
        ]
        for md in movie_data:
            self.config.movies[md["id"]] = Movie(**md)

    def _seed_tv_series(self):
        """Seed sample TV series data."""
        tv_data = [
            {
                "id": 1399, "name": "Game of Thrones", "original_name": "Game of Thrones",
                "overview": "Seven noble families fight for control of the mythical land of Westeros.",
                "status": "Ended", "first_air_date": "2011-04-17", "last_air_date": "2019-05-19",
                "in_production": False, "number_of_seasons": 8, "number_of_episodes": 73,
                "episode_run_time": [60], "popularity": 88.7, "vote_average": 8.4,
                "vote_count": 21000, "origin_country": ["US"], "original_language": "en",
                "genres": [{"id": 18, "name": "Drama"}, {"id": 10759, "name": "Action & Adventure"}, {"id": 10765, "name": "Sci-Fi & Fantasy"}],
                "poster_path": "/u3bZgnGQ9T01s5I4uGmYhFjG2wj.jpg",
                "backdrop_path": "/suopoADq0kQQYZz5iHf2wshT8Yz.jpg",
            },
            {
                "id": 1668, "name": "Friends", "original_name": "Friends",
                "overview": "Six young people from New York City, on their own and struggling to survive in the real world.",
                "status": "Ended", "first_air_date": "1994-09-22", "last_air_date": "2004-05-06",
                "in_production": False, "number_of_seasons": 10, "number_of_episodes": 236,
                "episode_run_time": [22], "popularity": 78.5, "vote_average": 8.8,
                "vote_count": 15000, "origin_country": ["US"], "original_language": "en",
                "genres": [{"id": 35, "name": "Comedy"}, {"id": 18, "name": "Drama"}],
                "poster_path": "/f496cm9enuEsZkSPz4S7Y66wYfm.jpg",
                "backdrop_path": "/fTdAwWdDtLQHKB7Q6m2oM7LNEHE.jpg",
            },
            {
                "id": 1396, "name": "Breaking Bad", "original_name": "Breaking Bad",
                "overview": "A high school chemistry teacher diagnosed with inoperable lung cancer turns to manufacturing and selling methamphetamine.",
                "status": "Ended", "first_air_date": "2008-01-20", "last_air_date": "2013-09-29",
                "in_production": False, "number_of_seasons": 5, "number_of_episodes": 62,
                "episode_run_time": [47], "popularity": 82.3, "vote_average": 8.9,
                "vote_count": 18000, "origin_country": ["US"], "original_language": "en",
                "genres": [{"id": 18, "name": "Drama"}, {"id": 80, "name": "Crime"}, {"id": 53, "name": "Thriller"}],
                "poster_path": "/ggFHVNu6YYI5L9n8f8LwXoY0R8g.jpg",
                "backdrop_path": "/tsRy63Mu5cu8etL1X7ZLyf7UP1M.jpg",
            },
            {
                "id": 60625, "name": "Rick and Morty", "original_name": "Rick and Morty",
                "overview": "Rick is a mentally-unbalanced but scientifically gifted old man who recently reconnected with his family.",
                "status": "Returning Series", "first_air_date": "2013-12-02",
                "in_production": True, "number_of_seasons": 7, "number_of_episodes": 71,
                "episode_run_time": [22], "popularity": 75.1, "vote_average": 8.7,
                "vote_count": 12000, "origin_country": ["US"], "original_language": "en",
                "genres": [{"id": 16, "name": "Animation"}, {"id": 35, "name": "Comedy"}, {"id": 10765, "name": "Sci-Fi & Fantasy"}],
                "poster_path": "/8kOWDBK6Xk2s2AtH7M1dCG8RjhM.jpg",
                "backdrop_path": "/gLhHHZUzeseRXHBGgN2UcTQV2A1.jpg",
            },
            {
                "id": 1416, "name": "Grey's Anatomy", "original_name": "Grey's Anatomy",
                "overview": "Follows the personal and professional lives of a group of doctors at Seattle's Grey Sloan Memorial Hospital.",
                "status": "Returning Series", "first_air_date": "2005-03-27",
                "in_production": True, "number_of_seasons": 20, "number_of_episodes": 431,
                "episode_run_time": [43], "popularity": 72.8, "vote_average": 7.8,
                "vote_count": 9000, "origin_country": ["US"], "original_language": "en",
                "genres": [{"id": 18, "name": "Drama"}, {"id": 10764, "name": "Reality"}],
                "poster_path": "/ekSqY1P7S4nUbIMLHGEnFnJpCHr.jpg",
                "backdrop_path": "/z1M0Cw0KQmH3FhGTQoEZjCQzRDH.jpg",
            },
        ]
        for td in tv_data:
            self.config.tv_series[td["id"]] = TVSeries(**td)

    def _seed_people(self):
        """Seed sample person data."""
        people_data = [
            {"id": 31, "name": "Tom Hanks", "gender": 2, "known_for_department": "Acting",
             "popularity": 45.2, "biography": "Thomas Jeffrey Hanks is an American actor and filmmaker.",
             "birthday": "1956-07-09", "place_of_birth": "Concord, California, USA",
             "imdb_id": "nm0000158"},
            {"id": 6193, "name": "Leonardo DiCaprio", "gender": 2, "known_for_department": "Acting",
             "popularity": 55.1, "biography": "Leonardo Wilhelm DiCaprio is an American actor and film producer.",
             "birthday": "1974-11-11", "place_of_birth": "Los Angeles, California, USA",
             "imdb_id": "nm0000138"},
            {"id": 500, "name": "Meryl Streep", "gender": 1, "known_for_department": "Acting",
             "popularity": 35.8, "biography": "Mary Louise 'Meryl' Streep is an American actress.",
             "birthday": "1949-06-22", "place_of_birth": "Summit, New Jersey, USA",
             "imdb_id": "nm0000658"},
            {"id": 2524, "name": "Tom Hardy", "gender": 2, "known_for_department": "Acting",
             "popularity": 42.3, "biography": "Edward Thomas Hardy is an English actor, producer, and screenwriter.",
             "birthday": "1977-09-15", "place_of_birth": "Hammersmith, London, England, UK",
             "imdb_id": "nm0362766"},
            {"id": 18918, "name": "Dwayne Johnson", "gender": 2, "known_for_department": "Acting",
             "popularity": 50.5, "biography": "Dwayne Douglas Johnson is an American actor, producer, and former professional wrestler.",
             "birthday": "1972-05-02", "place_of_birth": "Hayward, California, USA",
             "imdb_id": "nm0425005"},
            {"id": 1032, "name": "Steven Spielberg", "gender": 2, "known_for_department": "Directing",
             "popularity": 30.1, "biography": "Steven Allan Spielberg is an American film director, producer, and screenwriter.",
             "birthday": "1946-12-18", "place_of_birth": "Cincinnati, Ohio, USA",
             "imdb_id": "nm0000229"},
            {"id": 138, "name": "Quentin Tarantino", "gender": 2, "known_for_department": "Directing",
             "popularity": 32.4, "biography": "Quentin Jerome Tarantino is an American film director, writer, producer, and actor.",
             "birthday": "1963-03-27", "place_of_birth": "Knoxville, Tennessee, USA",
             "imdb_id": "nm0000233"},
            {"id": 3223, "name": "Robert Downey Jr.", "gender": 2, "known_for_department": "Acting",
             "popularity": 48.9, "biography": "Robert John Downey Jr. is an American actor and producer.",
             "birthday": "1965-04-04", "place_of_birth": "New York City, New York, USA",
             "imdb_id": "nm0000375"},
            {"id": 1245, "name": "Scarlett Johansson", "gender": 1, "known_for_department": "Acting",
             "popularity": 47.2, "biography": "Scarlett Ingrid Johansson is an American actress.",
             "birthday": "1984-11-22", "place_of_birth": "New York City, New York, USA",
             "imdb_id": "nm0424060"},
            {"id": 17419, "name": "Bryan Cranston", "gender": 2, "known_for_department": "Acting",
             "popularity": 28.5, "biography": "Bryan Lee Cranston is an American actor, producer, and director.",
             "birthday": "1956-03-07", "place_of_birth": "Hollywood, California, USA",
             "imdb_id": "nm0186505"},
        ]
        for pd in people_data:
            self.config.people[pd["id"]] = Person(**pd)

    def _seed_collections(self):
        """Seed sample collection data."""
        self.config.collections[10] = Collection(
            id=10, name="Star Wars Original Trilogy",
            overview="The original Star Wars trilogy.",
            parts=[
                {"id": 11, "title": "Star Wars", "poster_path": "/6FfCtAuVAW8XJjZ7eWeLibRLWTw.jpg"},
            ]
        )

    def _seed_accounts(self):
        """Seed sample account data."""
        self.config.accounts[1] = Account(
            id=1, username="tmdb_user", name="Test User",
            avatar={"gravatar": {"hash": "c9e9fc152ee756a900db85757c29815d"}, "tmdb": {"avatar_path": None}},
            iso_639_1="en", iso_3166_1="US", include_adult=False,
        )
        self.config.account_data[1] = AccountData()

    def _seed_trending(self):
        """Seed trending data for simulation."""
        self.config.trending_movies_day = [11, 550, 680, 155, 27205]
        self.config.trending_tv_day = [1399, 1668, 1396, 60625]
        self.config.trending_people_day = [6193, 31, 2524]
        self.config.trending_movies_week = [11, 550, 680, 155, 27205, 157336, 299536, 76341, 244786, 569094]
        self.config.trending_tv_week = [1399, 1668, 1396, 60625, 1416]
        self.config.trending_people_week = [31, 6193, 500, 2524, 18918, 1032, 138]

    # ------------------------------------------------------------------
    # Search Tools
    # ------------------------------------------------------------------

    @tool
    def search_movies(self, query: str, language: str = "en-US", page: int = 1,
                      include_adult: bool = False, region: Optional[str] = None,
                      year: Optional[int] = None,
                      primary_release_year: Optional[int] = None) -> dict:
        """Search for movies by title.

        Args:
            query: Search text.
            language: ISO 639-1 + ISO 3166-1 language code.
            page: Page number (1–1000).
            include_adult: Include adult content.
            region: ISO 3166-1 region code.
            year: Filter by release year.
            primary_release_year: Filter by primary release year.

        Returns:
            Paginated dictionary with page, results, total_pages, total_results.
        """
        self._tick()
        if page < 1:
            page = 1
        if page > 1000:
            page = 1000

        query_lower = query.lower().strip()
        results = []
        for m in self.config.movies.values():
            if query_lower in m.title.lower() or query_lower in m.original_title.lower():
                if not include_adult and m.adult:
                    continue
                if year is not None:
                    if m.release_date and m.release_date.startswith(str(year)):
                        pass
                    else:
                        continue
                if primary_release_year is not None:
                    if m.release_date and m.release_date.startswith(str(primary_release_year)):
                        pass
                    else:
                        continue
                results.append(self._make_movie_summary(m))

        if not results:
            return {"page": page, "results": [], "total_pages": 0, "total_results": 0}

        return self._paginate(results, page)

    @tool
    def search_tv(self, query: str, language: str = "en-US", page: int = 1,
                  include_adult: bool = False,
                  first_air_date_year: Optional[int] = None) -> dict:
        """Search for TV shows by name.

        Args:
            query: Search text.
            language: ISO 639-1 + ISO 3166-1 language code.
            page: Page number.
            include_adult: Include adult content.
            first_air_date_year: Filter by first air year.

        Returns:
            Paginated dictionary with page, results, total_pages, total_results.
        """
        self._tick()
        if page < 1:
            page = 1

        query_lower = query.lower().strip()
        results = []
        for s in self.config.tv_series.values():
            if query_lower in s.name.lower() or query_lower in s.original_name.lower():
                if first_air_date_year is not None:
                    if s.first_air_date and s.first_air_date.startswith(str(first_air_date_year)):
                        pass
                    else:
                        continue
                results.append(self._make_tv_summary(s))

        if not results:
            return {"page": page, "results": [], "total_pages": 0, "total_results": 0}

        return self._paginate(results, page)

    @tool
    def search_people(self, query: str, language: str = "en-US", page: int = 1,
                      include_adult: bool = False) -> dict:
        """Search for people by name.

        Args:
            query: Search text.
            language: ISO 639-1 + ISO 3166-1 language code.
            page: Page number.
            include_adult: Include adult content.

        Returns:
            Paginated dictionary with page, results, total_pages, total_results.
        """
        self._tick()
        if page < 1:
            page = 1

        query_lower = query.lower().strip()
        results = []
        for p in self.config.people.values():
            if query_lower in p.name.lower():
                results.append(self._make_person_summary(p))

        if not results:
            return {"page": page, "results": [], "total_pages": 0, "total_results": 0}

        return self._paginate(results, page)

    # ------------------------------------------------------------------
    # Discovery Tools
    # ------------------------------------------------------------------

    @tool
    def discover_movie(self, language: str = "en-US", page: int = 1,
                       sort_by: str = "popularity.desc",
                       include_adult: bool = False,
                       include_video: bool = False,
                       primary_release_year: Optional[int] = None,
                       primary_release_date_gte: Optional[str] = None,
                       primary_release_date_lte: Optional[str] = None,
                       release_date_gte: Optional[str] = None,
                       release_date_lte: Optional[str] = None,
                       with_genres: Optional[str] = None,
                       without_genres: Optional[str] = None,
                       with_keywords: Optional[str] = None,
                       vote_average_gte: Optional[float] = None,
                       vote_average_lte: Optional[float] = None,
                       vote_count_gte: Optional[int] = None,
                       with_original_language: Optional[str] = None,
                       region: Optional[str] = None,
                       certification: Optional[str] = None,
                       certification_gte: Optional[str] = None,
                       certification_lte: Optional[str] = None,
                       certification_country: Optional[str] = None,
                       with_companies: Optional[str] = None,
                       with_release_type: Optional[int] = None) -> dict:
        """Find movies using filters and sort options.

        Comma-separated multi-values act as AND; pipe-separated act as OR.
        Unknown/unsupported parameters are silently ignored.

        Args:
            language: Language.
            page: Page (1–1000).
            sort_by: Sort option.
            include_adult: Adult filter.
            include_video: Include video-only.
            primary_release_year: Filter by year.
            primary_release_date_gte: Release date >= (YYYY-MM-DD).
            primary_release_date_lte: Release date <= (YYYY-MM-DD).
            release_date_gte: Any release date >= (YYYY-MM-DD).
            release_date_lte: Any release date <= (YYYY-MM-DD).
            with_genres: Comma(AND)|pipe(OR) separated genre IDs.
            without_genres: Exclude genres (comma|pipe).
            with_keywords: Keyword IDs (comma|pipe) — simulated as no-op.
            vote_average_gte: Min vote average.
            vote_average_lte: Max vote average.
            vote_count_gte: Min vote count.
            with_original_language: ISO 639-1 filter.
            region: ISO 3166-1 region.
            certification: Certification — simulated as no-op.
            certification_gte: Min certification — simulated as no-op.
            certification_lte: Max certification — simulated as no-op.
            certification_country: Certification country — simulated as no-op.
            with_companies: Company IDs (comma|pipe) — simulated as no-op.
            with_release_type: Release type filter (1–6) — simulated as no-op.

        Returns:
            Paginated dictionary with page, results, total_pages, total_results.
        """
        self._tick()
        if page < 1:
            page = 1
        if page > 1000:
            page = 1000

        # Parse genre filters
        and_genre_ids, or_genre_ids = self._parse_genre_filter(with_genres)
        without_and_ids, without_or_ids = self._parse_genre_filter(without_genres)

        results = []
        for m in self.config.movies.values():
            # Adult filter
            if not include_adult and m.adult:
                continue
            # Primary release year
            if primary_release_year is not None:
                if not (m.release_date and m.release_date.startswith(str(primary_release_year))):
                    continue
            # Primary release date range
            if primary_release_date_gte is not None:
                if not (m.release_date and m.release_date >= primary_release_date_gte):
                    continue
            if primary_release_date_lte is not None:
                if not (m.release_date and m.release_date <= primary_release_date_lte):
                    continue
            # Release date range (any release)
            if release_date_gte is not None:
                if not (m.release_date and m.release_date >= release_date_gte):
                    continue
            if release_date_lte is not None:
                if not (m.release_date and m.release_date <= release_date_lte):
                    continue
            # Vote average range
            if vote_average_gte is not None and m.vote_average < vote_average_gte:
                continue
            if vote_average_lte is not None and m.vote_average > vote_average_lte:
                continue
            # Vote count
            if vote_count_gte is not None and m.vote_count < vote_count_gte:
                continue
            # Original language
            if with_original_language is not None and m.original_language != with_original_language:
                continue

            # Genre filter
            movie_genre_ids = {g.get("id", 0) for g in m.genres}
            if not self._match_genre_filter(movie_genre_ids, and_genre_ids, or_genre_ids):
                continue

            # Without genres
            if without_and_ids and without_and_ids.issubset(movie_genre_ids):
                continue
            if without_or_ids and without_or_ids.intersection(movie_genre_ids):
                continue

            results.append(self._make_movie_summary(m))

        # Sort
        sort_field = sort_by if sort_by else "popularity.desc"
        reverse = True
        if sort_field.endswith(".asc"):
            reverse = False
            sort_field = sort_field[:-4]
        elif sort_field.endswith(".desc"):
            reverse = True
            sort_field = sort_field[:-5]

        def sort_key(item):
            if sort_field == "popularity":
                return item.get("popularity", 0)
            elif sort_field == "revenue":
                m_obj = self.config.movies.get(item["id"])
                return m_obj.revenue if m_obj else 0
            elif sort_field == "primary_release_date":
                return item.get("release_date") or ""
            elif sort_field == "original_title":
                return item.get("original_title") or ""
            elif sort_field == "vote_average":
                return item.get("vote_average", 0)
            elif sort_field == "vote_count":
                return item.get("vote_count", 0)
            return item.get("popularity", 0)

        results.sort(key=sort_key, reverse=reverse)

        return self._paginate(results, page)

    @tool
    def discover_tv(self, language: str = "en-US", page: int = 1,
                    sort_by: str = "popularity.desc",
                    include_adult: bool = False,
                    first_air_date_gte: Optional[str] = None,
                    first_air_date_lte: Optional[str] = None,
                    first_air_date_year: Optional[int] = None,
                    with_genres: Optional[str] = None,
                    with_networks: Optional[str] = None,
                    vote_average_gte: Optional[float] = None,
                    vote_count_gte: Optional[int] = None,
                    with_original_language: Optional[str] = None,
                    timezone: Optional[str] = None) -> dict:
        """Find TV shows using filters.

        Comma-separated = AND, pipe-separated = OR for multi-value filters.

        Args:
            language: Language.
            page: Page.
            sort_by: Sort option.
            include_adult: Adult filter.
            first_air_date_gte: First air date >= (YYYY-MM-DD).
            first_air_date_lte: First air date <= (YYYY-MM-DD).
            first_air_date_year: Specific year.
            with_genres: Genre IDs (comma=AND, pipe=OR).
            with_networks: Network IDs — simulated.
            vote_average_gte: Min rating.
            vote_count_gte: Min votes.
            with_original_language: Language filter.
            timezone: Timezone — simulated.

        Returns:
            Paginated dictionary with page, results, total_pages, total_results.
        """
        self._tick()
        if page < 1:
            page = 1

        and_genre_ids, or_genre_ids = self._parse_genre_filter(with_genres)

        results = []
        for s in self.config.tv_series.values():
            # First air date range
            if first_air_date_gte is not None:
                if not (s.first_air_date and s.first_air_date >= first_air_date_gte):
                    continue
            if first_air_date_lte is not None:
                if not (s.first_air_date and s.first_air_date <= first_air_date_lte):
                    continue
            if first_air_date_year is not None:
                if not (s.first_air_date and s.first_air_date.startswith(str(first_air_date_year))):
                    continue
            # Vote average
            if vote_average_gte is not None and s.vote_average < vote_average_gte:
                continue
            # Vote count
            if vote_count_gte is not None and s.vote_count < vote_count_gte:
                continue
            # Language
            if with_original_language is not None and s.original_language != with_original_language:
                continue

            # Genre filter
            tv_genre_ids = {g.get("id", 0) for g in s.genres}
            if not self._match_genre_filter(tv_genre_ids, and_genre_ids, or_genre_ids):
                continue

            results.append(self._make_tv_summary(s))

        # Sort
        sort_field = sort_by if sort_by else "popularity.desc"
        reverse = True
        if sort_field.endswith(".asc"):
            reverse = False
            sort_field = sort_field[:-4]
        elif sort_field.endswith(".desc"):
            reverse = True
            sort_field = sort_field[:-5]

        def sort_key(item):
            if sort_field == "popularity":
                return item.get("popularity", 0)
            elif sort_field == "vote_average":
                return item.get("vote_average", 0)
            elif sort_field == "vote_count":
                return item.get("vote_count", 0)
            elif sort_field == "first_air_date":
                return item.get("first_air_date") or ""
            elif sort_field == "original_title":
                return item.get("original_name") or ""
            return item.get("popularity", 0)

        results.sort(key=sort_key, reverse=reverse)

        return self._paginate(results, page)

    # ------------------------------------------------------------------
    # Details & Retrieval Tools
    # ------------------------------------------------------------------

    @tool
    def get_movie_details(self, movie_id: int, language: str = "en-US",
                          append_to_response: Optional[str] = None) -> dict:
        """Get full details for a movie by ID.

        Args:
            movie_id: TMDB movie ID.
            language: Language.
            append_to_response: Comma-separated sub-resources (max 20).

        Returns:
            Full Movie object with optional appended sub-resources.
        """
        self._tick()
        movie = self.config.movies.get(movie_id)
        if movie is None:
            return {"status_code": 6, "status_message": "Invalid id: The pre-requisite id is invalid or not found."}

        result = movie.model_dump()

        # Simulate append_to_response
        if append_to_response:
            resources = [r.strip() for r in append_to_response.split(",") if r.strip()]
            if len(resources) > 20:
                resources = resources[:20]
            for res in resources:
                result[res] = self._simulate_sub_resource(movie_id, res)

        return result

    @tool
    def get_tv_series_details(self, series_id: int, language: str = "en-US",
                              append_to_response: Optional[str] = None) -> dict:
        """Get full details for a TV series by ID.

        Args:
            series_id: TMDB series ID.
            language: Language.
            append_to_response: Comma-separated sub-resources (max 20).

        Returns:
            Full TVSeries object with optional appended sub-resources.
        """
        self._tick()
        tv = self.config.tv_series.get(series_id)
        if tv is None:
            return {"status_code": 6, "status_message": "Invalid id: The pre-requisite id is invalid or not found."}

        result = tv.model_dump()

        if append_to_response:
            resources = [r.strip() for r in append_to_response.split(",") if r.strip()]
            if len(resources) > 20:
                resources = resources[:20]
            for res in resources:
                result[res] = self._simulate_tv_sub_resource(series_id, res)

        return result

    @tool
    def get_tv_season_details(self, series_id: int, season_number: int,
                              language: str = "en-US",
                              append_to_response: Optional[str] = None) -> dict:
        """Get details for a specific season of a TV series.

        Args:
            series_id: TMDB series ID.
            season_number: Season number (0 = specials).
            language: Language.
            append_to_response: Comma-separated sub-resources.

        Returns:
            Full TVSeason object with episodes array.
        """
        self._tick()
        tv = self.config.tv_series.get(series_id)
        if tv is None:
            return {"status_code": 6, "status_message": "Invalid id: The pre-requisite id is invalid or not found."}

        # Build a simulated season from the TV series data
        season_id = series_id * 100 + season_number
        season = TVSeason(
            id=season_id,
            season_number=season_number,
            name=f"Season {season_number}" if season_number > 0 else "Specials",
            overview=f"Season {season_number} of {tv.name}",
            air_date=tv.first_air_date,
            episode_count=min(tv.number_of_episodes, 10) if tv.number_of_episodes > 0 else 0,
            episodes=[
                {"id": season_id * 100 + ep, "name": f"Episode {ep}",
                 "episode_number": ep, "season_number": season_number,
                 "overview": "", "air_date": tv.first_air_date,
                 "runtime": tv.episode_run_time[0] if tv.episode_run_time else 0,
                 "vote_average": tv.vote_average, "vote_count": 0}
                for ep in range(1, min(tv.number_of_episodes, 10) + 1)
            ],
            mongo_id=f"season/{series_id}/{season_number}",
        )

        result = season.model_dump()

        if append_to_response:
            resources = [r.strip() for r in append_to_response.split(",") if r.strip()]
            if len(resources) > 20:
                resources = resources[:20]
            for res in resources:
                result[res] = self._simulate_tv_sub_resource(series_id, res)

        return result

    @tool
    def get_tv_episode_details(self, series_id: int, season_number: int,
                               episode_number: int, language: str = "en-US",
                               append_to_response: Optional[str] = None) -> dict:
        """Get details for a specific episode of a TV series.

        Args:
            series_id: TMDB series ID.
            season_number: Season number.
            episode_number: Episode number.
            language: Language.
            append_to_response: Comma-separated sub-resources.

        Returns:
            Full TVEpisode object with crew and guest_stars.
        """
        self._tick()
        tv = self.config.tv_series.get(series_id)
        if tv is None:
            return {"status_code": 6, "status_message": "Invalid id: The pre-requisite id is invalid or not found."}

        episode_id = series_id * 10000 + season_number * 100 + episode_number
        episode = TVEpisode(
            id=episode_id,
            name=f"Episode {episode_number}",
            overview=f"Episode {episode_number} of Season {season_number} of {tv.name}",
            episode_number=episode_number,
            season_number=season_number,
            air_date=tv.first_air_date,
            runtime=tv.episode_run_time[0] if tv.episode_run_time else 0,
            vote_average=tv.vote_average,
            vote_count=0,
            crew=[],
            guest_stars=[],
        )

        result = episode.model_dump()

        if append_to_response:
            resources = [r.strip() for r in append_to_response.split(",") if r.strip()]
            if len(resources) > 20:
                resources = resources[:20]
            for res in resources:
                result[res] = {}

        return result

    @tool
    def get_person_details(self, person_id: int, language: str = "en-US",
                           append_to_response: Optional[str] = None) -> dict:
        """Get details for a person.

        Args:
            person_id: TMDB person ID.
            language: Language.
            append_to_response: Comma-separated sub-resources (movie_credits, tv_credits, images, external_ids).

        Returns:
            Full Person object with optional appended sub-resources.
        """
        self._tick()
        person = self.config.people.get(person_id)
        if person is None:
            return {"status_code": 6, "status_message": "Invalid id: The pre-requisite id is invalid or not found."}

        result = person.model_dump()

        if append_to_response:
            resources = [r.strip() for r in append_to_response.split(",") if r.strip()]
            if len(resources) > 20:
                resources = resources[:20]
            for res in resources:
                if res == "movie_credits":
                    result[res] = {"cast": [], "crew": []}
                elif res == "tv_credits":
                    result[res] = {"cast": [], "crew": []}
                elif res == "images":
                    result[res] = {"profiles": []}
                elif res == "external_ids":
                    result[res] = {"imdb_id": person.imdb_id, "facebook_id": None, "instagram_id": None, "twitter_id": None}
                else:
                    result[res] = {}

        return result

    @tool
    def get_collection_details(self, collection_id: int, language: str = "en-US") -> dict:
        """Get collection details by ID.

        Args:
            collection_id: Collection ID.
            language: Language.

        Returns:
            Full Collection object with parts array.
        """
        self._tick()
        collection = self.config.collections.get(collection_id)
        if collection is None:
            return {"status_code": 6, "status_message": "Invalid id: The pre-requisite id is invalid or not found."}

        return collection.model_dump()

    # ------------------------------------------------------------------
    # Trending Tools
    # ------------------------------------------------------------------

    @tool
    def get_trending(self, media_type: str, time_window: str,
                     language: str = "en-US") -> dict:
        """Get trending content.

        Args:
            media_type: One of "all", "movie", "tv", "person".
            time_window: "day" or "week".
            language: Language.

        Returns:
            Paginated array of mixed-type results.
        """
        self._tick()
        if time_window not in ("day", "week"):
            time_window = "day"

        results = []
        if media_type in ("all", "movie"):
            ids = self.config.trending_movies_day if time_window == "day" else self.config.trending_movies_week
            for mid in ids:
                m = self.config.movies.get(mid)
                if m:
                    summary = self._make_movie_summary(m)
                    summary["media_type"] = "movie"
                    results.append(summary)
        if media_type in ("all", "tv"):
            ids = self.config.trending_tv_day if time_window == "day" else self.config.trending_tv_week
            for sid in ids:
                s = self.config.tv_series.get(sid)
                if s:
                    summary = self._make_tv_summary(s)
                    summary["media_type"] = "tv"
                    results.append(summary)
        if media_type in ("all", "person"):
            ids = self.config.trending_people_day if time_window == "day" else self.config.trending_people_week
            for pid in ids:
                p = self.config.people.get(pid)
                if p:
                    summary = self._make_person_summary(p)
                    summary["media_type"] = "person"
                    results.append(summary)

        return self._paginate(results, 1)

    # ------------------------------------------------------------------
    # Genre Tools
    # ------------------------------------------------------------------

    @tool
    def get_movie_genres(self, language: str = "en") -> dict:
        """Get the official list of movie genres.

        Args:
            language: Language (ISO 639-1), defaults to 'en'.

        Returns:
            Dictionary with genres list.
        """
        self._tick()
        genres = [g.model_dump() for g in self.config.movie_genres.values()]
        return {"genres": genres}

    @tool
    def get_tv_genres(self, language: str = "en") -> dict:
        """Get the official list of TV show genres.

        Args:
            language: Language (ISO 639-1), defaults to 'en'.

        Returns:
            Dictionary with genres list.
        """
        self._tick()
        genres = [g.model_dump() for g in self.config.tv_genres.values()]
        return {"genres": genres}

    # ------------------------------------------------------------------
    # Authentication Tools
    # ------------------------------------------------------------------

    @tool
    def create_request_token(self) -> dict:
        """Create a temporary request token (step 1 of user authentication).

        Token expires in 60 minutes (configurable). Simulates user approval
        automatically (token is pre-approved for create_session use).

        Returns:
            Dictionary with success, request_token, expires_at.
        """
        self._tick()
        tick = self._current_tick()
        token_value = f"request_token_{tick}_{len(self.config.request_tokens) + 1}"
        expires_at = tick + self.config.request_token_expiry_minutes
        auth_token = AuthToken(
            token=token_value,
            created_at=tick,
            expires_at=expires_at,
            approved=self.config.auto_approve_tokens,
            used=False,
        )
        self.config.request_tokens[token_value] = auth_token
        return {
            "success": True,
            "request_token": token_value,
            "expires_at": f"simulated_tick_{expires_at}",
        }

    @tool
    def create_session(self, request_token: str) -> dict:
        """Create a fully valid session ID from an approved request token (step 3).

        Args:
            request_token: Approved request token.

        Returns:
            Dictionary with success and session_id, or error.
        """
        self._tick()
        token = self.config.request_tokens.get(request_token)
        if token is None:
            return {"status_code": 17, "status_message": "Invalid request token."}
        if self._token_expired(token):
            return {"status_code": 17, "status_message": "Request token has expired."}
        if not token.approved:
            return {"status_code": 17, "status_message": "Request token is not approved yet."}
        if token.used:
            return {"status_code": 17, "status_message": "Request token has already been used."}

        # Mark token as used
        token.used = True

        # Create session (use account_id 1 as default)
        tick = self._current_tick()
        session_id = f"session_{tick}_{len(self.config.sessions) + 1}"
        session = UserSession(
            session_id=session_id,
            account_id=1,
            created_at=tick,
            request_token=request_token,
        )
        self.config.sessions[session_id] = session

        return {"success": True, "session_id": session_id}

    @tool
    def create_guest_session(self) -> dict:
        """Create a guest session for anonymous rating.

        Expires after 60 minutes of inactivity (configurable).

        Returns:
            Dictionary with success, guest_session_id, expires_at.
        """
        self._tick()
        tick = self._current_tick()
        guest_id = f"guest_session_{tick}_{len(self.config.guest_sessions) + 1}"
        gs = GuestSession(
            guest_session_id=guest_id,
            created_at=tick,
            last_activity_at=tick,
            expires_after_inactivity=self.config.guest_session_inactivity_minutes,
        )
        self.config.guest_sessions[guest_id] = gs

        return {
            "success": True,
            "guest_session_id": guest_id,
            "expires_at": f"simulated_inactivity_timeout_{self.config.guest_session_inactivity_minutes}_ticks",
        }

    # ------------------------------------------------------------------
    # Account & User Action Tools
    # ------------------------------------------------------------------

    @tool
    def get_account_details(self, account_id: int, session_id: str) -> dict:
        """Get the public details of an account.

        Args:
            account_id: TMDB account ID.
            session_id: Valid session ID (guest sessions cannot access).

        Returns:
            Account object.
        """
        self._tick()
        session = self._validate_session(session_id)
        if session is None:
            return {"status_code": 17, "status_message": "Invalid session ID. Guest sessions cannot access account details."}

        account = self.config.accounts.get(account_id)
        if account is None:
            return {"status_code": 6, "status_message": "Invalid id."}

        return account.model_dump()

    @tool
    def add_favorite(self, account_id: int, session_id: str, media_type: str,
                     media_id: int, favorite: bool) -> dict:
        """Mark or unmark a movie/TV show as favorite.

        Idempotent: favoriting an already-favorited item, or un-favoriting a
        non-favorited item, has no additional effect.

        Args:
            account_id: Account ID.
            session_id: Valid session ID.
            media_type: "movie" or "tv".
            media_id: Movie or TV ID.
            favorite: true to add, false to remove.

        Returns:
            Dictionary with status_code and status_message.
        """
        self._tick()
        session = self._validate_session(session_id)
        if session is None:
            return {"status_code": 17, "status_message": "Invalid session ID. Guest sessions cannot modify favorites."}

        if media_type not in ("movie", "tv"):
            return {"status_code": 5, "status_message": "Invalid parameters: media_type must be 'movie' or 'tv'."}

        ad = self._get_account_data(account_id)

        if media_type == "movie":
            if favorite:
                ad.favorite_movies[media_id] = True
            else:
                ad.favorite_movies.pop(media_id, None)
        else:
            if favorite:
                ad.favorite_tv[media_id] = True
            else:
                ad.favorite_tv.pop(media_id, None)

        return {"status_code": 1, "status_message": "Success."}

    @tool
    def add_to_watchlist(self, account_id: int, session_id: str, media_type: str,
                         media_id: int, watchlist: bool) -> dict:
        """Add or remove a movie/TV show from the account's watchlist.

        Idempotent: watchlisting an already-watchlisted item, or removing a
        non-watchlisted item, has no additional effect.

        Args:
            account_id: Account ID.
            session_id: Valid session ID.
            media_type: "movie" or "tv".
            media_id: Movie or TV ID.
            watchlist: true to add, false to remove.

        Returns:
            Dictionary with status_code and status_message.
        """
        self._tick()
        session = self._validate_session(session_id)
        if session is None:
            return {"status_code": 17, "status_message": "Invalid session ID. Guest sessions cannot modify watchlist."}

        if media_type not in ("movie", "tv"):
            return {"status_code": 5, "status_message": "Invalid parameters: media_type must be 'movie' or 'tv'."}

        ad = self._get_account_data(account_id)

        if media_type == "movie":
            if watchlist:
                ad.watchlist_movies[media_id] = True
            else:
                ad.watchlist_movies.pop(media_id, None)
        else:
            if watchlist:
                ad.watchlist_tv[media_id] = True
            else:
                ad.watchlist_tv.pop(media_id, None)

        return {"status_code": 1, "status_message": "Success."}

    @tool
    def rate_movie(self, movie_id: int, value: float,
                   session_id: Optional[str] = None,
                   guest_session_id: Optional[str] = None) -> dict:
        """Rate a movie (0.5–10.0 scale, step 0.5).

        Automatically removes the movie from watchlist if present.
        Requires either session_id or guest_session_id.
        If the movie is already rated, updates the rating.

        Args:
            movie_id: Movie ID.
            value: Rating value (0.5–10.0, step 0.5).
            session_id: Session ID (mutually exclusive with guest_session_id).
            guest_session_id: Guest session ID (mutually exclusive with session_id).

        Returns:
            Dictionary with status_code and status_message.
        """
        self._tick()

        # Validate rating value
        err = self._validate_rating_value(value)
        if err:
            return {"status_code": 400, "status_message": err}

        # Resolve authentication
        account_id, is_guest, err_resp = self._resolve_session_or_guest(session_id, guest_session_id)
        if err_resp:
            return err_resp

        if is_guest:
            guest_account_id = -1
            ad = self._get_account_data(guest_account_id)
            ad.rated_movies[movie_id] = value
            # Remove from watchlist per TMDB rule
            ad.watchlist_movies.pop(movie_id, None)
        else:
            ad = self._get_account_data(account_id)
            ad.rated_movies[movie_id] = value
            # Remove from watchlist per TMDB rule
            ad.watchlist_movies.pop(movie_id, None)

        return {"status_code": 1, "status_message": "Success."}

    @tool
    def rate_tv(self, series_id: int, value: float,
                session_id: Optional[str] = None,
                guest_session_id: Optional[str] = None) -> dict:
        """Rate a TV show (0.5–10.0 scale, step 0.5).

        Requires either session_id or guest_session_id.

        Args:
            series_id: TV series ID.
            value: Rating value (0.5–10.0, step 0.5).
            session_id: Session ID.
            guest_session_id: Guest session ID.

        Returns:
            Dictionary with status_code and status_message.
        """
        self._tick()

        err = self._validate_rating_value(value)
        if err:
            return {"status_code": 400, "status_message": err}

        account_id, is_guest, err_resp = self._resolve_session_or_guest(session_id, guest_session_id)
        if err_resp:
            return err_resp

        if is_guest:
            guest_account_id = -1
            ad = self._get_account_data(guest_account_id)
            ad.rated_tv[series_id] = value
            ad.watchlist_tv.pop(series_id, None)
        else:
            ad = self._get_account_data(account_id)
            ad.rated_tv[series_id] = value
            ad.watchlist_tv.pop(series_id, None)

        return {"status_code": 1, "status_message": "Success."}

    @tool
    def delete_movie_rating(self, movie_id: int,
                            session_id: Optional[str] = None,
                            guest_session_id: Optional[str] = None) -> dict:
        """Delete/remove a user rating for a movie.

        Succeeds even if the movie has no rating (no state change).

        Args:
            movie_id: Movie ID.
            session_id: Session ID.
            guest_session_id: Guest session ID.

        Returns:
            Dictionary with status_code and status_message.
        """
        self._tick()

        account_id, is_guest, err_resp = self._resolve_session_or_guest(session_id, guest_session_id)
        if err_resp:
            return err_resp

        if is_guest:
            ad = self._get_account_data(-1)
            ad.rated_movies.pop(movie_id, None)
        else:
            ad = self._get_account_data(account_id)
            ad.rated_movies.pop(movie_id, None)

        return {"status_code": 12, "status_message": "The record/object was updated/deleted successfully."}

    @tool
    def get_favorite_movies(self, account_id: int, session_id: str,
                            language: str = "en-US", page: int = 1,
                            sort_by: str = "created_at.asc") -> dict:
        """Get the account's favorite movies.

        Args:
            account_id: Account ID.
            session_id: Valid session ID (guest sessions cannot access).
            language: Language.
            page: Page.
            sort_by: Sort order.

        Returns:
            Paginated list of MovieSummary objects.
        """
        self._tick()
        session = self._validate_session(session_id)
        if session is None:
            return {"status_code": 17, "status_message": "Invalid session ID. Guest sessions cannot access favorites."}

        if page < 1:
            page = 1

        ad = self._get_account_data(account_id)
        results = []
        for mid in ad.favorite_movies:
            m = self.config.movies.get(mid)
            if m:
                results.append(self._make_movie_summary(m))

        return self._paginate(results, page)

    @tool
    def get_watchlist_movies(self, account_id: int, session_id: str,
                             language: str = "en-US", page: int = 1,
                             sort_by: str = "created_at.asc") -> dict:
        """Get the account's watchlist movies.

        Args:
            account_id: Account ID.
            session_id: Valid session ID (guest sessions cannot access).
            language: Language.
            page: Page.
            sort_by: Sort order.

        Returns:
            Paginated list of MovieSummary objects.
        """
        self._tick()
        session = self._validate_session(session_id)
        if session is None:
            return {"status_code": 17, "status_message": "Invalid session ID. Guest sessions cannot access watchlist."}

        if page < 1:
            page = 1

        ad = self._get_account_data(account_id)
        results = []
        for mid in ad.watchlist_movies:
            m = self.config.movies.get(mid)
            if m:
                results.append(self._make_movie_summary(m))

        return self._paginate(results, page)

    @tool
    def get_rated_movies(self, account_id: int, session_id: str,
                         language: str = "en-US", page: int = 1,
                         sort_by: str = "created_at.asc") -> dict:
        """Get movies rated by the account.

        Each returned movie includes an additional 'rating' field.

        Args:
            account_id: Account ID.
            session_id: Valid session ID (guest sessions cannot access).
            language: Language.
            page: Page.
            sort_by: Sort order.

        Returns:
            Paginated list of MovieSummary objects with 'rating' field.
        """
        self._tick()
        session = self._validate_session(session_id)
        if session is None:
            return {"status_code": 17, "status_message": "Invalid session ID. Guest sessions cannot access rated movies."}

        if page < 1:
            page = 1

        ad = self._get_account_data(account_id)
        results = []
        for mid, rating in ad.rated_movies.items():
            m = self.config.movies.get(mid)
            if m:
                summary = self._make_movie_summary(m)
                summary["rating"] = rating
                results.append(summary)

        return self._paginate(results, page)

    @tool
    def get_movie_account_states(self, movie_id: int, session_id: str) -> dict:
        """Get the account state for a specific movie.

        Args:
            movie_id: Movie ID.
            session_id: Valid session ID (guest sessions cannot access).

        Returns:
            AccountState object: { id, favorite, rated, watchlist }.
        """
        self._tick()
        session = self._validate_session(session_id)
        if session is None:
            return {"status_code": 17, "status_message": "Invalid session ID. Guest sessions cannot access account states."}

        ad = self._get_account_data(session.account_id)

        is_favorite = movie_id in ad.favorite_movies
        is_watchlist = movie_id in ad.watchlist_movies
        rating = ad.rated_movies.get(movie_id)

        return {
            "id": movie_id,
            "favorite": is_favorite,
            "rated": rating,
            "watchlist": is_watchlist,
        }

    # ------------------------------------------------------------------
    # Simulated sub-resources for append_to_response
    # ------------------------------------------------------------------

    def _simulate_sub_resource(self, movie_id: int, resource: str) -> dict:
        """Simulate a sub-resource for movie details append_to_response."""
        if resource == "videos":
            return {"results": [{"id": f"video_{movie_id}_1", "key": "trailer_key", "name": "Trailer",
                                 "site": "YouTube", "type": "Trailer"}]}
        elif resource == "credits":
            return {"cast": [{"id": 31, "name": "Tom Hanks", "character": "Lead Role", "order": 0}],
                    "crew": [{"id": 1032, "name": "Steven Spielberg", "job": "Director", "department": "Directing"}]}
        elif resource == "images":
            return {"backdrops": [{"file_path": "/backdrop.jpg", "width": 1920, "height": 1080}],
                    "posters": [{"file_path": "/poster.jpg", "width": 500, "height": 750}]}
        elif resource == "external_ids":
            m = self.config.movies.get(movie_id)
            return {"imdb_id": m.imdb_id if m else None, "facebook_id": None, "instagram_id": None, "twitter_id": None}
        elif resource == "keywords":
            return {"keywords": [{"id": 123, "name": "space"}, {"id": 456, "name": "adventure"}]}
        elif resource == "recommendations":
            return {"page": 1, "results": [], "total_pages": 1, "total_results": 0}
        elif resource == "similar":
            return {"page": 1, "results": [], "total_pages": 1, "total_results": 0}
        elif resource == "reviews":
            return {"page": 1, "results": [], "total_pages": 1, "total_results": 0}
        elif resource == "watch/providers":
            return {"results": {"US": {"link": "https://www.themoviedb.org/movie/11/watch", "flatrate": []}}}
        elif resource == "release_dates":
            return {"results": [{"iso_3166_1": "US", "release_dates": [{"certification": "PG-13", "type": 3}]}]}
        else:
            return {}

    def _simulate_tv_sub_resource(self, series_id: int, resource: str) -> dict:
        """Simulate a sub-resource for TV series details append_to_response."""
        if resource == "videos":
            return {"results": [{"id": f"tv_video_{series_id}_1", "key": "trailer_key", "name": "Trailer",
                                 "site": "YouTube", "type": "Trailer"}]}
        elif resource == "credits":
            return {"cast": [], "crew": []}
        elif resource == "images":
            return {"backdrops": [], "posters": []}
        elif resource == "external_ids":
            return {"imdb_id": None, "facebook_id": None, "instagram_id": None, "twitter_id": None}
        elif resource == "keywords":
            return {"results": []}
        elif resource == "recommendations":
            return {"page": 1, "results": [], "total_pages": 1, "total_results": 0}
        elif resource == "similar":
            return {"page": 1, "results": [], "total_pages": 1, "total_results": 0}
        elif resource == "reviews":
            return {"page": 1, "results": [], "total_pages": 1, "total_results": 0}
        elif resource == "watch/providers":
            return {"results": {"US": {"link": "https://www.themoviedb.org/tv/11/watch", "flatrate": []}}}
        elif resource == "content_ratings":
            return {"results": [{"iso_3166_1": "US", "rating": "TV-MA"}]}
        else:
            return {}


TOOL_CLASS = TMDB
