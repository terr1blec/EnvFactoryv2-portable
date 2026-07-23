"""
TMDB API v3 — Environment for discovering movies, TV shows, people, collections,
and genres, with authenticated user features for rating, favoriting, and watchlisting content.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Dict, List, Optional

from pydantic import BaseModel, Field
from src.utils.decorator import tool


# ======================================================================
# Database Schema — Pydantic v2 Models
# ======================================================================

class Genre(BaseModel):
    """A content category used for filtering and discovery."""
    id: int = Field(..., ge=1, description="Genre identifier")
    name: str = Field(..., description="Genre display name")


class ProductionCompany(BaseModel):
    """A company involved in producing a movie or TV show."""
    id: int = Field(..., ge=1, description="Company identifier")
    name: str = Field(..., description="Company name")
    logo_path: Optional[str] = Field(default=None, description="Logo image path")
    origin_country: str = Field(..., description="Country of origin ISO 3166-1")


class ProductionCountry(BaseModel):
    """A production country."""
    iso_3166_1: str = Field(..., description="ISO 3166-1 country code")
    name: str = Field(..., description="Country name")


class SpokenLanguage(BaseModel):
    """A spoken language."""
    iso_639_1: str = Field(..., description="ISO 639-1 language code")
    name: str = Field(..., description="Language name")
    english_name: str = Field(default="", description="English name of the language")


class Network(BaseModel):
    """A TV network or streaming service."""
    id: int = Field(..., ge=1, description="Network identifier")
    name: str = Field(..., description="Network name")
    logo_path: Optional[str] = Field(default=None, description="Logo image path")
    origin_country: str = Field(default="", description="Country of origin")


class Person(BaseModel):
    """A cast or crew member (actor, director, writer, etc.)."""
    id: int = Field(..., ge=1, description="Person identifier")
    name: str = Field(..., description="Full name")
    biography: Optional[str] = Field(default=None, description="Biographical text")
    birthday: Optional[str] = Field(default=None, description="Date of birth ISO 8601")
    deathday: Optional[str] = Field(default=None, description="Date of death ISO 8601")
    gender: int = Field(default=0, ge=0, le=3, description="0=Not set, 1=Female, 2=Male, 3=Non-binary")
    known_for_department: Optional[str] = Field(default=None, description="Primary department (e.g., Acting)")
    popularity: float = Field(default=0, ge=0, description="Popularity score")
    profile_path: Optional[str] = Field(default=None, description="Profile image path")
    also_known_as: List[str] = Field(default_factory=list, description="Alternate names")
    place_of_birth: Optional[str] = Field(default=None, description="Birthplace")
    homepage: Optional[str] = Field(default=None, description="Personal website")
    imdb_id: Optional[str] = Field(default=None, description="IMDb identifier")


class Crew(BaseModel):
    """A crew member for a TV episode."""
    id: int = Field(..., ge=1, description="Person identifier")
    name: str = Field(..., description="Full name")
    job: str = Field(default="", description="Job title")
    department: str = Field(default="", description="Department name")
    profile_path: Optional[str] = Field(default=None, description="Profile image path")


class TVEpisode(BaseModel):
    """A single episode within a TV season."""
    id: int = Field(..., ge=1, description="Episode identifier")
    name: str = Field(..., description="Episode title")
    overview: Optional[str] = Field(default=None, description="Episode synopsis")
    episode_number: int = Field(..., ge=1, description="Episode number within season")
    season_number: int = Field(..., ge=0, description="Season number")
    air_date: Optional[str] = Field(default=None, description="Original air date")
    runtime: int = Field(default=0, ge=0, description="Runtime in minutes")
    vote_average: float = Field(default=0, ge=0, le=10, description="Average rating (0.0-10.0)")
    vote_count: int = Field(default=0, ge=0, description="Number of votes")
    still_path: Optional[str] = Field(default=None, description="Episode still image path")
    crew: List[Crew] = Field(default_factory=list, description="Episode crew")
    guest_stars: List[Person] = Field(default_factory=list, description="Guest star appearances")
    production_code: Optional[str] = Field(default=None, description="Production code")


class TVSeason(BaseModel):
    """A numbered season within a TV series."""
    id: int = Field(..., ge=1, description="Season identifier")
    season_number: int = Field(..., ge=0, description="Season number (0 = specials)")
    name: str = Field(..., description="Season name")
    overview: Optional[str] = Field(default=None, description="Season synopsis")
    air_date: Optional[str] = Field(default=None, description="First episode date of season")
    episode_count: int = Field(default=0, ge=0, description="Number of episodes")
    poster_path: Optional[str] = Field(default=None, description="Season poster path")
    episodes: List[TVEpisode] = Field(default_factory=list, description="Episodes in this season")
    internal_id: str = Field(default="", description="Internal Mongo-style ID")


class Collection(BaseModel):
    """A group of movies that belong together (e.g., trilogies, franchises)."""
    id: int = Field(..., ge=1, description="Collection identifier")
    name: str = Field(..., description="Collection name")
    overview: Optional[str] = Field(default=None, description="Collection synopsis")
    poster_path: Optional[str] = Field(default=None, description="Poster path")
    backdrop_path: Optional[str] = Field(default=None, description="Backdrop path")
    parts: List[dict] = Field(default_factory=list, description="Movies in this collection (simplified)")


class Movie(BaseModel):
    """Represents a single film with full metadata."""
    id: int = Field(..., ge=1, description="TMDB movie identifier")
    title: str = Field(..., max_length=255, description="Movie title")
    original_title: str = Field(..., max_length=255, description="Original language title")
    overview: str = Field(..., max_length=2000, description="Plot synopsis")
    tagline: Optional[str] = Field(default=None, description="Marketing tagline")
    status: str = Field(default="Released", description="Release status")
    release_date: Optional[str] = Field(default=None, description="ISO 8601 date YYYY-MM-DD")
    runtime: Optional[int] = Field(default=None, ge=0, description="Runtime in minutes")
    budget: int = Field(default=0, ge=0, description="Budget in USD")
    revenue: int = Field(default=0, ge=0, description="Revenue in USD")
    popularity: float = Field(default=0, ge=0, description="TMDB popularity score")
    vote_average: float = Field(default=0, ge=0, le=10, description="Average user rating (0.0-10.0)")
    vote_count: int = Field(default=0, ge=0, description="Number of user votes")
    adult: bool = Field(default=False, description="Adult content flag")
    video: bool = Field(default=False, description="Has video")
    homepage: Optional[str] = Field(default=None, description="Official website URL")
    imdb_id: Optional[str] = Field(default=None, pattern=r"^tt\d{7,8}$", description="IMDb identifier")
    poster_path: Optional[str] = Field(default=None, description="Relative poster image path")
    backdrop_path: Optional[str] = Field(default=None, description="Relative backdrop image path")
    original_language: str = Field(..., description="ISO 639-1 code")
    origin_country: List[str] = Field(default_factory=list, description="Production countries ISO 3166-1")
    genres: List[Genre] = Field(default_factory=list, description="Associated genres")
    production_companies: List[ProductionCompany] = Field(default_factory=list, description="Production companies")
    production_countries: List[ProductionCountry] = Field(default_factory=list, description="Production countries")
    spoken_languages: List[SpokenLanguage] = Field(default_factory=list, description="Spoken languages")
    belongs_to_collection: Optional[dict] = Field(default=None, description="Parent collection (nullable)")


class TVSeries(BaseModel):
    """Represents a television series with season/episode hierarchy."""
    id: int = Field(..., ge=1, description="TMDB series identifier")
    name: str = Field(..., max_length=255, description="Series name")
    original_name: str = Field(..., max_length=255, description="Original language name")
    overview: str = Field(..., max_length=2000, description="Plot synopsis")
    status: str = Field(..., description="Airing status")
    first_air_date: Optional[str] = Field(default=None, description="First episode air date")
    last_air_date: Optional[str] = Field(default=None, description="Most recent episode air date")
    in_production: bool = Field(default=True, description="Whether actively producing")
    number_of_seasons: int = Field(default=0, ge=0, description="Total seasons")
    number_of_episodes: int = Field(default=0, ge=0, description="Total episodes")
    episode_run_time: List[int] = Field(default_factory=list, description="Episode runtimes in minutes")
    popularity: float = Field(default=0, ge=0, description="TMDB popularity score")
    vote_average: float = Field(default=0, ge=0, le=10, description="Average user rating (0.0-10.0)")
    vote_count: int = Field(default=0, ge=0, description="Number of votes")
    origin_country: List[str] = Field(default_factory=list, description="Origin countries")
    original_language: str = Field(..., description="ISO 639-1 code")
    genres: List[Genre] = Field(default_factory=list, description="Associated genres")
    networks: List[Network] = Field(default_factory=list, description="Broadcasting networks")
    created_by: List[Person] = Field(default_factory=list, description="Series creators")
    last_episode_to_air: Optional[dict] = Field(default=None, description="Last aired episode")
    next_episode_to_air: Optional[dict] = Field(default=None, description="Next upcoming episode")
    seasons: List[TVSeason] = Field(default_factory=list, description="List of seasons")
    homepage: Optional[str] = Field(default=None, description="Official website")
    poster_path: Optional[str] = Field(default=None, description="Poster image path")
    backdrop_path: Optional[str] = Field(default=None, description="Backdrop image path")


class Account(BaseModel):
    """A TMDB user account for personalized features."""
    id: int = Field(..., ge=1, description="Account identifier")
    username: str = Field(..., description="Username")
    name: Optional[str] = Field(default=None, description="Display name")
    avatar: dict = Field(default_factory=lambda: {"gravatar": {"hash": ""}, "tmdb": {"avatar_path": None}},
                         description="Avatar info")
    iso_639_1: str = Field(default="en", description="Language preference ISO 639-1")
    iso_3166_1: str = Field(default="US", description="Country preference ISO 3166-1")
    include_adult: bool = Field(default=False, description="Adult content filter")


class AccountState(BaseModel):
    """Represents a user's interaction state with a specific movie or TV show."""
    id: int = Field(..., ge=1, description="Media identifier")
    favorite: bool = Field(default=False, description="Whether marked as favorite")
    rated: Optional[float] = Field(default=None, description="User's rating value (0.5-10.0)")
    watchlist: bool = Field(default=False, description="Whether in watchlist")


class RequestToken(BaseModel):
    """A request token for authentication flow."""
    token: str = Field(..., description="The request token string")
    approved: bool = Field(default=False, description="Whether the user has approved the token")
    created_at: str = Field(..., description="ISO 8601 creation timestamp")
    expires_at: str = Field(..., description="ISO 8601 expiry timestamp")


class GuestSession(BaseModel):
    """A guest session for anonymous operations."""
    guest_session_id: str = Field(..., description="Guest session ID")
    created_at: str = Field(..., description="ISO 8601 creation timestamp")
    expires_at: str = Field(..., description="ISO 8601 expiry timestamp")
    last_activity: str = Field(..., description="ISO 8601 last activity timestamp")


class SessionInfo(BaseModel):
    """Information about a user session."""
    session_id: str = Field(..., description="Session ID")
    account_id: int = Field(..., ge=1, description="Associated account ID")
    created_at: str = Field(..., description="ISO 8601 creation timestamp")


class AccountData(BaseModel):
    """Per-account ratings, favorites, and watchlist data."""
    ratings: Dict[str, Dict[int, float]] = Field(default_factory=lambda: {"movie": {}, "tv": {}},
                                                  description="Ratings by media_type -> media_id -> rating")
    favorites: Dict[str, Dict[int, bool]] = Field(default_factory=lambda: {"movie": {}, "tv": {}},
                                                  description="Favorites by media_type -> media_id -> bool")
    watchlist: Dict[str, Dict[int, bool]] = Field(default_factory=lambda: {"movie": {}, "tv": {}},
                                                  description="Watchlist by media_type -> media_id -> bool")


class TMDBConfig(BaseModel):
    """Top-level configuration and state for the TMDB environment."""
    current_time: str = Field(
        default="2024-01-01T00:00:00Z",
        description="Current simulated time as ISO 8601 string"
    )
    api_key: str = Field(
        default="tmdb_api_key_12345",
        description="API key for read access"
    )
    # Reference data stores
    movies: Dict[int, Movie] = Field(default_factory=dict, description="Movies by ID")
    tv_series: Dict[int, TVSeries] = Field(default_factory=dict, description="TV series by ID")
    persons: Dict[int, Person] = Field(default_factory=dict, description="Persons by ID")
    collections: Dict[int, Collection] = Field(default_factory=dict, description="Collections by ID")
    movie_genres: Dict[int, Genre] = Field(default_factory=dict, description="Movie genre lookup")
    tv_genres: Dict[int, Genre] = Field(default_factory=dict, description="TV genre lookup")
    # Authentication state
    request_tokens: Dict[str, RequestToken] = Field(default_factory=dict, description="Request tokens")
    sessions: Dict[str, SessionInfo] = Field(default_factory=dict, description="Active sessions by session_id")
    guest_sessions: Dict[str, GuestSession] = Field(default_factory=dict, description="Guest sessions by ID")
    # Account state
    accounts: Dict[int, Account] = Field(default_factory=dict, description="TMDB accounts by ID")
    account_data: Dict[int, AccountData] = Field(default_factory=dict, description="Per-account state data")
    # Token counter for deterministic ID generation
    id_counter: int = Field(default=10000, ge=0, description="Internal counter for generating deterministic IDs")
    movie_ids: List[int] = Field(default_factory=list, description="Sorted list of movie IDs for deterministic iteration")
    guest_account_counter: int = Field(default=0, ge=0, description="Counter for deterministic guest account IDs")
    guest_account_map: Dict[str, int] = Field(default_factory=dict, description="Maps guest_session_id to stable account ID")


DATABASE_SCHEMA = [
    Genre, ProductionCompany, ProductionCountry, SpokenLanguage, Network,
    Person, Crew, TVEpisode, TVSeason, Collection, Movie, TVSeries,
    Account, AccountState, RequestToken, GuestSession, SessionInfo,
    AccountData, TMDBConfig
]


# ======================================================================
# Reference Data Builders
# ======================================================================

def _build_movie_genres() -> Dict[int, Genre]:
    """Build the movie genre lookup table from reference data."""
    data = {
        28: "Action", 12: "Adventure", 16: "Animation", 35: "Comedy",
        80: "Crime", 99: "Documentary", 18: "Drama", 10751: "Family",
        14: "Fantasy", 36: "History", 27: "Horror", 10402: "Music",
        9648: "Mystery", 10749: "Romance", 878: "Science Fiction",
        10770: "TV Movie", 53: "Thriller", 10752: "War", 37: "Western",
    }
    return {gid: Genre(id=gid, name=name) for gid, name in data.items()}


def _build_tv_genres() -> Dict[int, Genre]:
    """Build the TV genre lookup table from reference data."""
    data = {
        10759: "Action & Adventure", 16: "Animation", 35: "Comedy",
        80: "Crime", 99: "Documentary", 18: "Drama", 10751: "Family",
        10762: "Kids", 9648: "Mystery", 10763: "News", 10764: "Reality",
        10765: "Sci-Fi & Fantasy", 10766: "Soap", 10767: "Talk",
        10768: "War & Politics", 37: "Western",
    }
    return {gid: Genre(id=gid, name=name) for gid, name in data.items()}


def _build_sample_movies(movie_genres: Dict[int, Genre]) -> Dict[int, Movie]:
    """Build sample movies with reference data."""
    g = movie_genres
    movies = {
        11: Movie(
            id=11, title="Star Wars", original_title="Star Wars",
            overview="Princess Leia is captured and held hostage by the evil Imperial forces in their effort to take over the galactic Empire.",
            tagline="A long time ago in a galaxy far, far away...",
            status="Released", release_date="1977-05-25", runtime=121,
            budget=11000000, revenue=775398007, popularity=85.3, vote_average=8.2, vote_count=19000,
            adult=False, video=False, homepage="https://www.starwars.com/",
            imdb_id="tt0076759", poster_path="/starwars.jpg", backdrop_path="/starwars_bg.jpg",
            original_language="en", origin_country=["US"],
            genres=[g[12], g[878], g[28]],
        ),
        550: Movie(
            id=550, title="Fight Club", original_title="Fight Club",
            overview="A ticking-Loss Madness and Mayhem unleash a powerful dark chaos.",
            tagline="Mischief. Mayhem. Soap.",
            status="Released", release_date="1999-10-15", runtime=139,
            budget=63000000, revenue=100853753, popularity=70.5, vote_average=8.4, vote_count=26000,
            adult=False, video=False, homepage=None,
            imdb_id="tt0137523", poster_path="/fightclub.jpg", backdrop_path="/fightclub_bg.jpg",
            original_language="en", origin_country=["US", "DE"],
            genres=[g[18], g[53]],
        ),
        680: Movie(
            id=680, title="Pulp Fiction", original_title="Pulp Fiction",
            overview="The lives of two mob hitmen, a boxer, a gangster and his wife intertwine in four tales of violence and redemption.",
            tagline="Just because you are a character doesn't mean you have character.",
            status="Released", release_date="1994-10-14", runtime=154,
            budget=8000000, revenue=213928762, popularity=65.2, vote_average=8.5, vote_count=25000,
            adult=False, video=False, homepage=None,
            imdb_id="tt0110912", poster_path="/pulpfiction.jpg", backdrop_path="/pulpfiction_bg.jpg",
            original_language="en", origin_country=["US"],
            genres=[g[53], g[80]],
        ),
        155: Movie(
            id=155, title="The Dark Knight", original_title="The Dark Knight",
            overview="When the menace known as the Joker wreaks havoc and chaos on the people of Gotham, Batman must accept one of the greatest psychological and physical tests of his ability to fight injustice.",
            tagline="Why so serious?",
            status="Released", release_date="2008-07-18", runtime=152,
            budget=185000000, revenue=1004558444, popularity=90.1, vote_average=8.5, vote_count=30000,
            adult=False, video=False, homepage="https://www.warnerbros.com/movies/dark-knight/",
            imdb_id="tt0468569", poster_path="/darkknight.jpg", backdrop_path="/darkknight_bg.jpg",
            original_language="en", origin_country=["US", "GB"],
            genres=[g[28], g[80], g[18]],
        ),
        27205: Movie(
            id=27205, title="Inception", original_title="Inception",
            overview="Cobb, a skilled thief who commits corporate espionage by infiltrating the subconscious of his targets is offered a chance to regain his old life as payment for a task considered to be impossible.",
            tagline="Your mind is the scene of the crime.",
            status="Released", release_date="2010-07-16", runtime=148,
            budget=160000000, revenue=825532764, popularity=78.9, vote_average=8.3, vote_count=34000,
            adult=False, video=False, homepage="https://www.warnerbros.com/movies/inception/",
            imdb_id="tt1375666", poster_path="/inception.jpg", backdrop_path="/inception_bg.jpg",
            original_language="en", origin_country=["US", "GB"],
            genres=[g[28], g[878], g[12]],
        ),
        244786: Movie(
            id=244786, title="Whiplash", original_title="Whiplash",
            overview="Under the direction of a ruthless instructor, a talented young drummer begins to pursue perfection at any cost.",
            tagline="The road to greatness can take you to the edge.",
            status="Released", release_date="2014-10-10", runtime=107,
            budget=3300000, revenue=48951065, popularity=45.2, vote_average=8.4, vote_count=14000,
            adult=False, video=False, homepage=None,
            imdb_id="tt2582802", poster_path="/whiplash.jpg", backdrop_path="/whiplash_bg.jpg",
            original_language="en", origin_country=["US"],
            genres=[g[18], g[10402]],
        ),
        157336: Movie(
            id=157336, title="Interstellar", original_title="Interstellar",
            overview="The adventures of a group of explorers who make use of a newly discovered wormhole to surpass the limitations on human space travel and conquer the vast distances involved in an interstellar voyage.",
            tagline="Mankind was born on Earth. It was never meant to die here.",
            status="Released", release_date="2014-11-07", runtime=169,
            budget=165000000, revenue=701729206, popularity=82.1, vote_average=8.4, vote_count=32000,
            adult=False, video=False, homepage="https://www.warnerbros.com/movies/interstellar/",
            imdb_id="tt0816692", poster_path="/interstellar.jpg", backdrop_path="/interstellar_bg.jpg",
            original_language="en", origin_country=["US", "GB"],
            genres=[g[12], g[18], g[878]],
        ),
        76341: Movie(
            id=76341, title="Mad Max: Fury Road", original_title="Mad Max: Fury Road",
            overview="An apocalyptic story set in the furthest reaches of our planet, in a stark desert landscape where humanity is broken.",
            tagline="What a lovely day!",
            status="Released", release_date="2015-05-15", runtime=120,
            budget=150000000, revenue=378858340, popularity=55.7, vote_average=7.9, vote_count=20000,
            adult=False, video=False, homepage="https://www.warnerbros.com/movies/mad-max-fury-road/",
            imdb_id="tt1392190", poster_path="/madmax.jpg", backdrop_path="/madmax_bg.jpg",
            original_language="en", origin_country=["AU", "US"],
            genres=[g[28], g[12], g[878]],
        ),
        299536: Movie(
            id=299536, title="Avengers: Infinity War", original_title="Avengers: Infinity War",
            overview="As the Avengers and their allies have continued to protect the world from threats too large for any one hero to handle, a new danger has emerged from the cosmic shadows.",
            tagline="An entire universe. Once and for all.",
            status="Released", release_date="2018-04-27", runtime=149,
            budget=300000000, revenue=2048359754, popularity=88.3, vote_average=8.3, vote_count=26000,
            adult=False, video=False, homepage="https://www.marvel.com/movies/avengers-infinity-war",
            imdb_id="tt4154756", poster_path="/infinitywar.jpg", backdrop_path="/infinitywar_bg.jpg",
            original_language="en", origin_country=["US"],
            genres=[g[28], g[12], g[878]],
        ),
        569094: Movie(
            id=569094, title="Spider-Man: Across the Spider-Verse", original_title="Spider-Man: Across the Spider-Verse",
            overview="Miles Morales catapults across the Multiverse, where he encounters a team of Spider-People charged with protecting its existence.",
            tagline="It's how you wear the mask that matters.",
            status="Released", release_date="2023-06-02", runtime=140,
            budget=100000000, revenue=690000000, popularity=72.4, vote_average=8.5, vote_count=8000,
            adult=False, video=False, homepage="https://www.sonypictures.com/movies/spidermanacrossthespiderverse",
            imdb_id="tt9362722", poster_path="/spiderverse.jpg", backdrop_path="/spiderverse_bg.jpg",
            original_language="en", origin_country=["US"],
            genres=[g[16], g[28], g[12]],
        ),
    }
    return movies


def _build_sample_tv_series(tv_genres: Dict[int, Genre], persons: Dict[int, Person]) -> Dict[int, TVSeries]:
    """Build sample TV series with reference data."""
    g = tv_genres
    p = persons
    series = {
        1399: TVSeries(
            id=1399, name="Game of Thrones", original_name="Game of Thrones",
            overview="Seven noble families fight for control of the mythical land of Westeros.",
            status="Ended", first_air_date="2011-04-17", last_air_date="2019-05-19",
            in_production=False, number_of_seasons=8, number_of_episodes=73,
            episode_run_time=[60], popularity=85.6, vote_average=8.3, vote_count=21802,
            origin_country=["US"], original_language="en",
            genres=[g[10759], g[18], g[10765]],
            created_by=[], seasons=[], homepage="https://www.hbo.com/game-of-thrones",
            poster_path="/got.jpg", backdrop_path="/got_bg.jpg",
        ),
        1668: TVSeries(
            id=1668, name="Friends", original_name="Friends",
            overview="Follows the personal and professional lives of six twenty to thirty-something-year-old friends living in Manhattan.",
            status="Ended", first_air_date="1994-09-22", last_air_date="2004-05-06",
            in_production=False, number_of_seasons=10, number_of_episodes=236,
            episode_run_time=[30], popularity=82.1, vote_average=8.4, vote_count=9200,
            origin_country=["US"], original_language="en",
            genres=[g[35], g[18]],
            created_by=[], seasons=[],
            homepage=None, poster_path="/friends.jpg", backdrop_path="/friends_bg.jpg",
        ),
        1396: TVSeries(
            id=1396, name="Breaking Bad", original_name="Breaking Bad",
            overview="A high school chemistry teacher diagnosed with inoperable lung cancer turns to manufacturing and selling methamphetamine in order to secure his family's future.",
            status="Ended", first_air_date="2008-01-20", last_air_date="2013-09-29",
            in_production=False, number_of_seasons=5, number_of_episodes=62,
            episode_run_time=[45], popularity=78.3, vote_average=8.9, vote_count=12450,
            origin_country=["US"], original_language="en",
            genres=[g[18], g[80]],
            created_by=[p[138]], seasons=[],
            homepage=None, poster_path="/breakingbad.jpg", backdrop_path="/breakingbad_bg.jpg",
        ),
        60625: TVSeries(
            id=60625, name="Rick and Morty", original_name="Rick and Morty",
            overview="A sociopathic scientist drags his unintelligent grandson on interdimensional adventures.",
            status="Returning Series", first_air_date="2013-12-02", last_air_date=None,
            in_production=True, number_of_seasons=7, number_of_episodes=71,
            episode_run_time=[22], popularity=74.8, vote_average=8.7, vote_count=8900,
            origin_country=["US"], original_language="en",
            genres=[g[16], g[35], g[10765]],
            created_by=[], seasons=[],
            homepage=None, poster_path="/rickandmorty.jpg", backdrop_path="/rickandmorty_bg.jpg",
        ),
        1416: TVSeries(
            id=1416, name="Grey's Anatomy", original_name="Grey's Anatomy",
            overview="A drama centered on the personal and professional lives of surgical interns and residents at Seattle Grace Hospital.",
            status="Returning Series", first_air_date="2005-03-27", last_air_date=None,
            in_production=True, number_of_seasons=20, number_of_episodes=430,
            episode_run_time=[43], popularity=71.2, vote_average=8.0, vote_count=5800,
            origin_country=["US"], original_language="en",
            genres=[g[18], g[10766]],
            created_by=[], seasons=[],
            homepage=None, poster_path="/greys.jpg", backdrop_path="/greys_bg.jpg",
        ),
    }
    return series


def _build_sample_persons() -> Dict[int, Person]:
    """Build sample persons with reference data."""
    persons = {
        31: Person(id=31, name="Tom Hanks", biography="Thomas Jeffrey Hanks is an American actor and filmmaker.",
                   birthday="1956-07-09", deathday=None, gender=2,
                   known_for_department="Acting", popularity=65.2,
                   profile_path="/tomhanks.jpg", also_known_as=["Thomas Hanks"],
                   place_of_birth="Concord, California, USA", homepage=None, imdb_id="nm0000158"),
        6193: Person(id=6193, name="Leonardo DiCaprio", biography="Leonardo Wilhelm DiCaprio is an American actor.",
                     birthday="1974-11-11", deathday=None, gender=2,
                     known_for_department="Acting", popularity=72.8,
                     profile_path="/leodicaprio.jpg", also_known_as=["Leo"],
                     place_of_birth="Los Angeles, California, USA", homepage=None, imdb_id="nm0000138"),
        500: Person(id=500, name="Meryl Streep", biography="Mary Louise Streep is an American actress.",
                    birthday="1949-06-22", deathday=None, gender=1,
                    known_for_department="Acting", popularity=55.3,
                    profile_path="/merylstreep.jpg", also_known_as=[],
                    place_of_birth="Summit, New Jersey, USA", homepage=None, imdb_id="nm0000658"),
        2524: Person(id=2524, name="Tom Hardy", biography="Edward Thomas Hardy is an English actor.",
                     birthday="1977-09-15", deathday=None, gender=2,
                     known_for_department="Acting", popularity=58.7,
                     profile_path="/tomhardy.jpg", also_known_as=[],
                     place_of_birth="Hammersmith, London, England", homepage=None, imdb_id="nm0362766"),
        18918: Person(id=18918, name="Dwayne Johnson", biography="Dwayne Douglas Johnson is an American actor and businessman.",
                      birthday="1972-05-02", deathday=None, gender=2,
                      known_for_department="Acting", popularity=68.1,
                      profile_path="/therock.jpg", also_known_as=["The Rock"],
                      place_of_birth="Hayward, California, USA", homepage=None, imdb_id="nm0425005"),
        1032: Person(id=1032, name="Steven Spielberg", biography="Steven Allan Spielberg is an American film director.",
                     birthday="1946-12-18", deathday=None, gender=2,
                     known_for_department="Directing", popularity=48.9,
                     profile_path="/spielberg.jpg", also_known_as=[],
                     place_of_birth="Cincinnati, Ohio, USA", homepage=None, imdb_id="nm0000229"),
        138: Person(id=138, name="Quentin Tarantino", biography="Quentin Jerome Tarantino is an American film director.",
                    birthday="1963-03-27", deathday=None, gender=2,
                    known_for_department="Directing", popularity=52.4,
                    profile_path="/tarantino.jpg", also_known_as=[],
                    place_of_birth="Knoxville, Tennessee, USA", homepage=None, imdb_id="nm0000233"),
    }
    return persons


def _build_sample_collections(movies: Dict[int, Movie]) -> Dict[int, Collection]:
    """Build sample collections."""
    return {
        10: Collection(
            id=10, name="Star Wars Original Trilogy",
            overview="The original Star Wars trilogy.",
            poster_path="/starwars_collection.jpg", backdrop_path="/starwars_col_bg.jpg",
            parts=[{"id": 11, "title": "Star Wars", "release_date": "1977-05-25"}],
        ),
    }


def _build_default_accounts() -> Dict[int, Account]:
    """Build a default account."""
    return {
        1: Account(
            id=1, username="tmdb_user", name="Test User",
            avatar={"gravatar": {"hash": "abc123"}, "tmdb": {"avatar_path": None}},
            iso_639_1="en", iso_3166_1="US", include_adult=False,
        ),
    }


# ======================================================================
# Environment Class
# ======================================================================

class TMDBAPIv3:
    """The Movie Database (TMDB) API v3 environment.

    A content discovery, metadata, and user-account environment for movies,
    TV shows, and people.
    """

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        # Build reference data
        movie_genres = _build_movie_genres()
        tv_genres = _build_tv_genres()
        persons = _build_sample_persons()
        movies = _build_sample_movies(movie_genres)
        tv_series = _build_sample_tv_series(tv_genres, persons)
        collections = _build_sample_collections(movies)
        accounts = _build_default_accounts()

        # Build default config
        default_config = {
            "movies": movies,
            "tv_series": tv_series,
            "persons": persons,
            "collections": collections,
            "movie_genres": movie_genres,
            "tv_genres": tv_genres,
            "accounts": accounts,
            "movie_ids": sorted(movies.keys()),
        }

        # Merge with provided config (provided values override defaults)
        merged = dict(default_config)
        for k, v in config.items():
            merged[k] = v

        self.config = TMDBConfig(**merged)

    # ------------------------------------------------------------------
    # Utility / Helper Methods
    # ------------------------------------------------------------------

    def _now(self) -> str:
        """Get the current simulated time as ISO 8601."""
        return self.config.current_time

    def _parse_time(self, time_str: str) -> datetime:
        """Parse an ISO 8601 time string to datetime."""
        if time_str.endswith("Z"):
            time_str = time_str[:-1] + "+00:00"
        return datetime.fromisoformat(time_str)

    def _format_time(self, dt: datetime) -> str:
        """Format a datetime to ISO 8601 with Z suffix."""
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.strftime("%Y-%m-%dT%H:%M:%SZ")

    def _add_60_minutes(self, time_str: str) -> str:
        """Add 60 minutes to the given ISO 8601 time string."""
        return self._format_time(self._parse_time(time_str) + timedelta(minutes=60))

    def _time_remaining(self, time_str: str) -> float:
        """Get remaining seconds from now until the given time. Negative means expired."""
        now = self._parse_time(self._now())
        target = self._parse_time(time_str)
        return (target - now).total_seconds()

    def _is_expired(self, time_str: str) -> bool:
        """Check if a timestamp is in the past (expired)."""
        return self._time_remaining(time_str) <= 0

    def _generate_id(self) -> int:
        """Generate a deterministic unique ID."""
        self.config.id_counter += 1
        return self.config.id_counter

    def _get_guest_account_id(self, guest_session_id: str) -> int:
        """Get or create a stable deterministic ID for a guest session.
        Uses a lookup map to ensure the same guest_session_id always
        maps to the same account ID.
        """
        if guest_session_id in self.config.guest_account_map:
            return self.config.guest_account_map[guest_session_id]
        self.config.guest_account_counter += 1
        aid = 90000000 + self.config.guest_account_counter
        self.config.guest_account_map[guest_session_id] = aid
        return aid

    def _get_account_data(self, account_id: int) -> AccountData:
        """Get or create account data for the given account ID."""
        if account_id not in self.config.account_data:
            self.config.account_data[account_id] = AccountData()
        return self.config.account_data[account_id]

    def _validate_session(self, session_id: str) -> Optional[int]:
        """Validate a session ID and return the account ID, or None if invalid."""
        session = self.config.sessions.get(session_id)
        if session is None:
            return None
        return session.account_id

    def _is_valid_guest_session(self, guest_session_id: str) -> bool:
        """Pure validation of a guest session. Returns True if session exists and not expired.
        Does NOT mutate state — purely a read-only check."""
        gs = self.config.guest_sessions.get(guest_session_id)
        if gs is None:
            return False
        if self._is_expired(gs.expires_at):
            return False
        return True

    def _touch_guest_session(self, guest_session_id: str) -> None:
        """Update last activity and extend expiry of a guest session by 60 minutes.
        Must only be called AFTER all preconditions have been validated."""
        gs = self.config.guest_sessions[guest_session_id]  # trust that session is valid
        now_str = self._now()
        gs.last_activity = now_str
        gs.expires_at = self._add_60_minutes(now_str)

    def _validate_session_or_guest(self, session_id: Optional[str],
                                    guest_session_id: Optional[str]) -> Tuple[bool, Optional[int], bool]:
        """Validate session or guest session (read-only, no side effects).
        Returns (is_valid, account_id_or_None, is_guest).
        If both missing, returns (False, None, False).
        """
        if guest_session_id:
            if self._is_valid_guest_session(guest_session_id):
                return True, None, True
            return False, None, False
        if session_id:
            account_id = self._validate_session(session_id)
            if account_id is not None:
                return True, account_id, False
            return False, None, False
        return False, None, False

    def _make_error(self, status_code: int, status_message: str) -> dict:
        """Create a TMDB-style error response."""
        return {"success": False, "status_code": status_code, "status_message": status_message}

    def _make_success(self, status_code: int = 1, status_message: str = "Success") -> dict:
        """Create a TMDB-style success response."""
        return {"success": True, "status_code": status_code, "status_message": status_message}

    def _get_movie_summary(self, movie: Movie) -> dict:
        """Create a summary dict for a movie (for search/discover results)."""
        return {
            "id": movie.id,
            "title": movie.title,
            "original_title": movie.original_title,
            "overview": movie.overview,
            "poster_path": movie.poster_path,
            "backdrop_path": movie.backdrop_path,
            "release_date": movie.release_date,
            "genre_ids": [g.id for g in movie.genres],
            "original_language": movie.original_language,
            "popularity": movie.popularity,
            "vote_average": movie.vote_average,
            "vote_count": movie.vote_count,
            "adult": movie.adult,
            "video": movie.video,
        }

    def _get_tv_summary(self, series: TVSeries) -> dict:
        """Create a summary dict for a TV series."""
        return {
            "id": series.id,
            "name": series.name,
            "original_name": series.original_name,
            "overview": series.overview,
            "poster_path": series.poster_path,
            "backdrop_path": series.backdrop_path,
            "first_air_date": series.first_air_date,
            "genre_ids": [g.id for g in series.genres],
            "original_language": series.original_language,
            "popularity": series.popularity,
            "vote_average": series.vote_average,
            "vote_count": series.vote_count,
            "origin_country": series.origin_country,
        }

    def _get_person_summary(self, person: Person) -> dict:
        """Create a summary dict for a person."""
        return {
            "id": person.id,
            "name": person.name,
            "profile_path": person.profile_path,
            "adult": False,
            "popularity": person.popularity,
            "known_for_department": person.known_for_department,
            "gender": person.gender,
        }

    def _paginate(self, items: list, page: int, page_size: int = 20) -> dict:
        """Paginate a list of items, returning TMDB-style result envelope."""
        total_results = len(items)
        total_pages = max(1, (total_results + page_size - 1) // page_size)
        if page < 1 or page > total_pages:
            return {"page": page, "results": [], "total_pages": total_pages, "total_results": total_results}
        start = (page - 1) * page_size
        end = start + page_size
        return {
            "page": page,
            "results": items[start:end],
            "total_pages": total_pages,
            "total_results": total_results,
        }

    def _parse_genre_filter(self, genre_str: Optional[str]) -> Optional[Tuple[List[int], bool]]:
        """Parse a genre filter string.
        Returns (list_of_genre_ids, is_and) where is_and=True means comma (AND),
        is_and=False means pipe (OR). Returns None if empty.
        """
        if not genre_str:
            return None
        if "|" in genre_str:
            ids = [int(x.strip()) for x in genre_str.split("|") if x.strip()]
            return ids, False  # OR
        if "," in genre_str:
            ids = [int(x.strip()) for x in genre_str.split(",") if x.strip()]
            return ids, True  # AND
        ids = [int(genre_str.strip())]
        return ids, True  # single value acts as AND

    def _filter_movies(self, movies: List[Movie], params: dict) -> List[Movie]:
        """Filter a list of movies by discover parameters. Silently ignore unknown params."""
        result = list(movies)

        # include_adult
        if not params.get("include_adult", False):
            result = [m for m in result if not m.adult]

        # primary_release_year
        pry = params.get("primary_release_year")
        if pry is not None:
            result = [m for m in result if m.release_date and m.release_date.startswith(str(pry))]

        # primary_release_date.gte / .lte
        pr_gte = params.get("primary_release_date.gte")
        if pr_gte is not None:
            result = [m for m in result if m.release_date and m.release_date >= pr_gte]
        pr_lte = params.get("primary_release_date.lte")
        if pr_lte is not None:
            result = [m for m in result if m.release_date and m.release_date <= pr_lte]

        # release_date.gte / .lte
        r_gte = params.get("release_date.gte")
        if r_gte is not None:
            result = [m for m in result if m.release_date and m.release_date >= r_gte]
        r_lte = params.get("release_date.lte")
        if r_lte is not None:
            result = [m for m in result if m.release_date and m.release_date <= r_lte]

        # with_genres
        wg = params.get("with_genres")
        parsed = self._parse_genre_filter(wg)
        if parsed is not None:
            genre_ids, is_and = parsed
            if is_and:
                for gid in genre_ids:
                    result = [m for m in result if any(g.id == gid for g in m.genres)]
            else:
                result = [m for m in result if any(g.id in genre_ids for g in m.genres)]

        # without_genres
        wog = params.get("without_genres")
        if wog:
            exclude_ids = [int(x.strip()) for x in wog.replace("|", ",").split(",") if x.strip()]
            result = [m for m in result if not any(g.id in exclude_ids for g in m.genres)]

        # vote_average.gte / .lte
        va_gte = params.get("vote_average.gte")
        if va_gte is not None:
            result = [m for m in result if m.vote_average >= va_gte]
        va_lte = params.get("vote_average.lte")
        if va_lte is not None:
            result = [m for m in result if m.vote_average <= va_lte]

        # vote_count.gte
        vc_gte = params.get("vote_count.gte")
        if vc_gte is not None:
            result = [m for m in result if m.vote_count >= vc_gte]

        # with_original_language
        wol = params.get("with_original_language")
        if wol is not None:
            result = [m for m in result if m.original_language == wol]

        # region (ISO 3166-1) - filter where origin_country includes the region
        region = params.get("region")
        if region is not None:
            result = [m for m in result if region in m.origin_country]

        # year
        year = params.get("year")
        if year is not None:
            result = [m for m in result if m.release_date and m.release_date.startswith(str(year))]

        # include_video
        if not params.get("include_video", False):
            pass  # not filtering by video by default

        # with_companies
        wc = params.get("with_companies")
        if wc is not None:
            company_ids = [int(x.strip()) for x in wc.replace("|", ",").split(",") if x.strip()]
            # Filter by production company IDs
            result = [m for m in result if any(pc.id in company_ids for pc in m.production_companies)]

        # with_release_type - we don't have release_type on Movie model, so skip

        return result

    def _sort_movies(self, movies: List[Movie], sort_by: str) -> List[Movie]:
        """Sort movies by the given sort option."""
        reverse = True  # default is desc
        key_fn = None
        sort_map = {
            "popularity.asc": (False, lambda m: m.popularity),
            "popularity.desc": (True, lambda m: m.popularity),
            "revenue.asc": (False, lambda m: m.revenue),
            "revenue.desc": (True, lambda m: m.revenue),
            "primary_release_date.asc": (False, lambda m: m.release_date or ""),
            "primary_release_date.desc": (True, lambda m: m.release_date or ""),
            "original_title.asc": (False, lambda m: m.original_title),
            "original_title.desc": (True, lambda m: m.original_title),
            "vote_average.asc": (False, lambda m: m.vote_average),
            "vote_average.desc": (True, lambda m: m.vote_average),
            "vote_count.asc": (False, lambda m: m.vote_count),
            "vote_count.desc": (True, lambda m: m.vote_count),
        }
        if sort_by in sort_map:
            reverse, key_fn = sort_map[sort_by]
            movies = sorted(movies, key=key_fn, reverse=reverse)
        return movies

    def _filter_tv(self, series_list: List[TVSeries], params: dict) -> List[TVSeries]:
        """Filter TV series by discover parameters."""
        result = list(series_list)

        # include_adult
        if not params.get("include_adult", False):
            pass  # TV series don't have adult field in our model

        # first_air_date.gte / .lte
        fad_gte = params.get("first_air_date.gte")
        if fad_gte is not None:
            result = [s for s in result if s.first_air_date and s.first_air_date >= fad_gte]
        fad_lte = params.get("first_air_date.lte")
        if fad_lte is not None:
            result = [s for s in result if s.first_air_date and s.first_air_date <= fad_lte]

        # first_air_date_year
        fady = params.get("first_air_date_year")
        if fady is not None:
            result = [s for s in result if s.first_air_date and s.first_air_date.startswith(str(fady))]

        # with_genres
        wg = params.get("with_genres")
        parsed = self._parse_genre_filter(wg)
        if parsed is not None:
            genre_ids, is_and = parsed
            if is_and:
                for gid in genre_ids:
                    result = [s for s in result if any(g.id == gid for g in s.genres)]
            else:
                result = [s for s in result if any(g.id in genre_ids for g in s.genres)]

        # with_networks
        wn = params.get("with_networks")
        if wn is not None:
            network_ids = [int(x.strip()) for x in str(wn).replace("|", ",").split(",") if x.strip()]
            result = [s for s in result if any(n.id in network_ids for n in s.networks)]

        # vote_average.gte
        va_gte = params.get("vote_average.gte")
        if va_gte is not None:
            result = [s for s in result if s.vote_average >= va_gte]

        # vote_count.gte
        vc_gte = params.get("vote_count.gte")
        if vc_gte is not None:
            result = [s for s in result if s.vote_count >= vc_gte]

        # with_original_language
        wol = params.get("with_original_language")
        if wol is not None:
            result = [s for s in result if s.original_language == wol]

        return result

    # ------------------------------------------------------------------
    # Search Tools
    # ------------------------------------------------------------------

    @tool
    def search_movies(self, query: str, language: str = "en-US",
                       page: int = 1, include_adult: bool = False,
                       region: Optional[str] = None,
                       year: Optional[int] = None,
                       primary_release_year: Optional[int] = None) -> dict:
        """Search for movies by title.

        Args:
            query: Search text.
            language: ISO 639-1 + ISO 3166-1 language code.
            page: Page number (1-1000).
            include_adult: Include adult content.
            region: ISO 3166-1 region code.
            year: Filter by release year.
            primary_release_year: Filter by primary release year.

        Returns:
            Paginated list of MovieSummary objects.
        """
        if not query or not query.strip():
            return {
                "page": page,
                "results": [],
                "total_pages": 0,
                "total_results": 0,
                "success": False,
                "status_code": 34,
                "status_message": "The resource you requested could not be found.",
            }

        q = query.strip().lower()
        movies = list(self.config.movies.values())

        # Filter by query (simple substring match on title)
        result = [m for m in movies if q in m.title.lower() or q in m.original_title.lower()]

        # Apply filters
        filters = {"include_adult": include_adult}
        if region:
            filters["region"] = region
        if year:
            filters["year"] = year
        if primary_release_year:
            filters["primary_release_year"] = primary_release_year

        result = self._filter_movies(result, filters)

        if not result:
            return {
                "page": page,
                "results": [],
                "total_pages": 0,
                "total_results": 0,
                "success": False,
                "status_code": 34,
                "status_message": "The resource you requested could not be found.",
            }

        summaries = [self._get_movie_summary(m) for m in result]
        paginated = self._paginate(summaries, page)
        paginated["page"] = page
        return paginated

    @tool
    def search_tv(self, query: str, language: str = "en-US",
                   page: int = 1, include_adult: bool = False,
                   first_air_date_year: Optional[int] = None) -> dict:
        """Search for TV shows by name.

        Args:
            query: Search text.
            language: Language code.
            page: Page number.
            include_adult: Include adult content.
            first_air_date_year: Filter by first air year.

        Returns:
            Paginated list of TVSeriesSummary objects.
        """
        if not query or not query.strip():
            return {
                "page": page, "results": [], "total_pages": 0, "total_results": 0,
                "success": False, "status_code": 34,
                "status_message": "The resource you requested could not be found.",
            }

        q = query.strip().lower()
        series = list(self.config.tv_series.values())
        result = [s for s in series if q in s.name.lower() or q in s.original_name.lower()]

        if first_air_date_year:
            result = [s for s in result if s.first_air_date and s.first_air_date.startswith(str(first_air_date_year))]

        if not result:
            return {
                "page": page, "results": [], "total_pages": 0, "total_results": 0,
                "success": False, "status_code": 34,
                "status_message": "The resource you requested could not be found.",
            }

        summaries = [self._get_tv_summary(s) for s in result]
        paginated = self._paginate(summaries, page)
        paginated["page"] = page
        return paginated

    @tool
    def search_people(self, query: str, language: str = "en-US",
                       page: int = 1, include_adult: bool = False) -> dict:
        """Search for people by name.

        Args:
            query: Search text.
            language: Language code.
            page: Page number.
            include_adult: Include adult content.

        Returns:
            Paginated list of PersonSummary objects.
        """
        if not query or not query.strip():
            return {
                "page": page, "results": [], "total_pages": 0, "total_results": 0,
                "success": False, "status_code": 34,
                "status_message": "The resource you requested could not be found.",
            }

        q = query.strip().lower()
        persons = list(self.config.persons.values())
        result = [p for p in persons if q in p.name.lower()]

        if not result:
            return {
                "page": page, "results": [], "total_pages": 0, "total_results": 0,
                "success": False, "status_code": 34,
                "status_message": "The resource you requested could not be found.",
            }

        summaries = [self._get_person_summary(p) for p in result]
        paginated = self._paginate(summaries, page)
        paginated["page"] = page
        return paginated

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
                        with_release_type: Optional[int] = None,
                        year: Optional[int] = None) -> dict:
        """Find movies using multiple filters.

        Unknown parameters are silently ignored (returns unfiltered results).

        Args:
            language: Language (ISO 639-1 + ISO 3166-1).
            page: Page number (1-1000).
            sort_by: Sort option (e.g., popularity.desc).
            include_adult: Include adult content.
            include_video: Include video-only content.
            primary_release_year: Filter by primary release year.
            primary_release_date_gte: Release date >= (ISO 8601).
            primary_release_date_lte: Release date <= (ISO 8601).
            release_date_gte: Any release date >= (ISO 8601).
            release_date_lte: Any release date <= (ISO 8601).
            with_genres: Comma (AND) or pipe (OR) separated genre IDs.
            without_genres: Exclude genres (comma/pipe separated).
            with_keywords: Comma/pipe separated keyword IDs.
            vote_average_gte: Minimum vote average.
            vote_average_lte: Maximum vote average.
            vote_count_gte: Minimum vote count.
            with_original_language: ISO 639-1 language filter.
            region: ISO 3166-1 region code.
            certification: Certification rating.
            certification_gte: Minimum certification level.
            certification_lte: Maximum certification level.
            certification_country: Certification country.
            with_companies: Comma/pipe separated company IDs.
            with_release_type: Release type (1=Premiere, 2=Theatrical limited, 3=Theatrical, 4=Digital, 5=Physical, 6=TV).
            year: Filter by release year.

        Returns:
            Paginated list of MovieSummary objects.
        """
        # Build filter params; unknown parameters (not in our param list) are silently ignored (G10)
        params = {
            "include_adult": include_adult,
            "include_video": include_video,
        }
        if primary_release_year is not None:
            params["primary_release_year"] = primary_release_year
        # Map dotted parameter names
        param_map = {
            "primary_release_date_gte": "primary_release_date.gte",
            "primary_release_date_lte": "primary_release_date.lte",
            "release_date_gte": "release_date.gte",
            "release_date_lte": "release_date.lte",
            "vote_average_gte": "vote_average.gte",
            "vote_average_lte": "vote_average.lte",
            "vote_count_gte": "vote_count.gte",
            "certification_gte": "certification.gte",
            "certification_lte": "certification.lte",
        }
        for local_name, api_name in param_map.items():
            val = locals().get(local_name)
            if val is not None:
                params[api_name] = val
        # Direct passthrough params
        for pname in ("with_genres", "without_genres", "with_keywords", "with_original_language",
                       "region", "certification", "certification_country", "with_companies",
                       "with_release_type", "year"):
            val = locals().get(pname)
            if val is not None:
                params[pname] = val

        movies = list(self.config.movies.values())
        filtered = self._filter_movies(movies, params)
        sorted_movies = self._sort_movies(filtered, sort_by)
        summaries = [self._get_movie_summary(m) for m in sorted_movies]
        paginated = self._paginate(summaries, page)
        paginated["page"] = page
        return paginated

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

        Unknown parameters silently ignored.

        Args:
            language: Language (ISO 639-1 + ISO 3166-1).
            page: Page number.
            sort_by: Sort option (e.g., popularity.desc).
            include_adult: Include adult content.
            first_air_date_gte: First air date >= (ISO 8601).
            first_air_date_lte: First air date <= (ISO 8601).
            first_air_date_year: Filter by first air year.
            with_genres: Genre IDs (comma=AND, pipe=OR).
            with_networks: Network IDs (comma/pipe separated).
            vote_average_gte: Minimum vote average.
            vote_count_gte: Minimum vote count.
            with_original_language: ISO 639-1 language filter.
            timezone: Timezone for air dates.

        Returns:
            Paginated list of TVSeriesSummary objects.
        """
        params = {"include_adult": include_adult}
        param_map = {
            "first_air_date_gte": "first_air_date.gte",
            "first_air_date_lte": "first_air_date.lte",
            "vote_average_gte": "vote_average.gte",
            "vote_count_gte": "vote_count.gte",
        }
        for local_name, api_name in param_map.items():
            val = locals().get(local_name)
            if val is not None:
                params[api_name] = val
        for pname in ("first_air_date_year", "with_genres", "with_networks",
                       "with_original_language", "timezone"):
            val = locals().get(pname)
            if val is not None:
                params[pname] = val

        series = list(self.config.tv_series.values())
        filtered = self._filter_tv(series, params)

        # Sort by popularity descending by default
        if sort_by == "popularity.asc":
            filtered = sorted(filtered, key=lambda s: s.popularity, reverse=False)
        elif sort_by == "popularity.desc":
            filtered = sorted(filtered, key=lambda s: s.popularity, reverse=True)
        elif sort_by == "vote_average.asc":
            filtered = sorted(filtered, key=lambda s: s.vote_average, reverse=False)
        elif sort_by == "vote_average.desc":
            filtered = sorted(filtered, key=lambda s: s.vote_average, reverse=True)
        elif sort_by == "first_air_date.asc":
            filtered = sorted(filtered, key=lambda s: s.first_air_date or "")
        elif sort_by == "first_air_date.desc":
            filtered = sorted(filtered, key=lambda s: s.first_air_date or "", reverse=True)

        summaries = [self._get_tv_summary(s) for s in filtered]
        paginated = self._paginate(summaries, page)
        paginated["page"] = page
        return paginated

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
            Full Movie object with any appended sub-resources.
        """
        movie = self.config.movies.get(movie_id)
        if movie is None:
            return self._make_error(34, "The resource you requested could not be found.")

        result = movie.model_dump()

        # Handle append_to_response (G13)
        if append_to_response:
            valid_resources = {
                "videos", "credits", "images", "external_ids", "keywords",
                "recommendations", "similar", "reviews", "watch/providers",
                "release_dates",
            }
            resources = [r.strip() for r in append_to_response.split(",") if r.strip()][:20]
            for resource in resources:
                if resource in valid_resources:
                    result[resource] = self._generate_sub_resource(movie_id, resource)
                # Invalid sub-resource names are silently ignored (G13)

        return result

    def _generate_sub_resource(self, media_id: int, resource: str) -> dict:
        """Generate a fake sub-resource for append_to_response."""
        if resource == "credits":
            return {"cast": [], "crew": []}
        elif resource == "videos":
            return {"results": []}
        elif resource == "images":
            return {"backdrops": [], "posters": [], "logos": []}
        elif resource == "external_ids":
            return {"imdb_id": None, "facebook_id": None, "instagram_id": None, "twitter_id": None}
        elif resource == "keywords":
            return {"keywords": []}
        elif resource == "recommendations":
            return {"page": 1, "results": [], "total_pages": 0, "total_results": 0}
        elif resource == "similar":
            return {"page": 1, "results": [], "total_pages": 0, "total_results": 0}
        elif resource == "reviews":
            return {"page": 1, "results": [], "total_pages": 0, "total_results": 0}
        elif resource == "watch/providers":
            return {"results": {}}
        elif resource == "release_dates":
            return {"results": []}
        return {}

    @tool
    def get_tv_series_details(self, series_id: int, language: str = "en-US",
                               append_to_response: Optional[str] = None) -> dict:
        """Get full details for a TV series by ID.

        Args:
            series_id: TMDB series ID.
            language: Language.
            append_to_response: Comma-separated sub-resources.

        Returns:
            Full TVSeries object with any appended sub-resources.
        """
        series = self.config.tv_series.get(series_id)
        if series is None:
            return self._make_error(34, "The resource you requested could not be found.")

        result = series.model_dump()

        if append_to_response:
            valid_resources = {
                "videos", "credits", "images", "external_ids", "keywords",
                "recommendations", "similar", "reviews", "watch/providers",
                "content_ratings",
            }
            resources = [r.strip() for r in append_to_response.split(",") if r.strip()][:20]
            for resource in resources:
                if resource in valid_resources:
                    result[resource] = self._generate_sub_resource(series_id, resource)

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
            append_to_response: Sub-resources.

        Returns:
            Full TVSeason object with episodes array.
        """
        series = self.config.tv_series.get(series_id)
        if series is None:
            return self._make_error(34, "The resource you requested could not be found.")

        season = None
        for s in series.seasons:
            if s.season_number == season_number:
                season = s
                break

        if season is None:
            return self._make_error(34, "The resource you requested could not be found.")

        result = season.model_dump()

        if append_to_response:
            valid_resources = {"videos", "credits", "images", "external_ids"}
            resources = [r.strip() for r in append_to_response.split(",") if r.strip()][:20]
            for resource in resources:
                if resource in valid_resources:
                    result[resource] = self._generate_sub_resource(series_id, resource)

        return result

    @tool
    def get_tv_episode_details(self, series_id: int, season_number: int,
                                episode_number: int, language: str = "en-US",
                                append_to_response: Optional[str] = None) -> dict:
        """Get details for a specific episode.

        Args:
            series_id: TMDB series ID.
            season_number: Season number.
            episode_number: Episode number.
            language: Language.
            append_to_response: Sub-resources.

        Returns:
            Full TVEpisode object with crew and guest_stars.
        """
        series = self.config.tv_series.get(series_id)
        if series is None:
            return self._make_error(34, "The resource you requested could not be found.")

        # Find the season and episode
        episode = None
        for s in series.seasons:
            if s.season_number == season_number:
                for ep in s.episodes:
                    if ep.episode_number == episode_number:
                        episode = ep
                        break
                break

        if episode is None:
            return self._make_error(34, "The resource you requested could not be found.")

        result = episode.model_dump()

        if append_to_response:
            valid_resources = {"videos", "credits", "images", "external_ids"}
            resources = [r.strip() for r in append_to_response.split(",") if r.strip()][:20]
            for resource in resources:
                if resource in valid_resources:
                    result[resource] = self._generate_sub_resource(series_id, resource)

        return result

    @tool
    def get_person_details(self, person_id: int, language: str = "en-US",
                            append_to_response: Optional[str] = None) -> dict:
        """Get details for a person by ID.

        Args:
            person_id: TMDB person ID.
            language: Language.
            append_to_response: Sub-resources: movie_credits, tv_credits, images, external_ids.

        Returns:
            Full Person object.
        """
        person = self.config.persons.get(person_id)
        if person is None:
            return self._make_error(34, "The resource you requested could not be found.")

        result = person.model_dump()

        if append_to_response:
            valid_resources = {"movie_credits", "tv_credits", "images", "external_ids"}
            resources = [r.strip() for r in append_to_response.split(",") if r.strip()][:20]
            for resource in resources:
                if resource in valid_resources:
                    if resource == "movie_credits":
                        result["movie_credits"] = {"cast": [], "crew": []}
                    elif resource == "tv_credits":
                        result["tv_credits"] = {"cast": [], "crew": []}
                    elif resource == "images":
                        result["images"] = {"profiles": []}
                    elif resource == "external_ids":
                        result["external_ids"] = {"imdb_id": None, "facebook_id": None, "instagram_id": None}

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
        collection = self.config.collections.get(collection_id)
        if collection is None:
            return self._make_error(34, "The resource you requested could not be found.")

        return collection.model_dump()

    # ------------------------------------------------------------------
    # Trending Tools
    # ------------------------------------------------------------------

    @tool
    def get_trending(self, media_type: str, time_window: str, language: str = "en-US") -> dict:
        """Get trending content across all media or filtered by type.

        Args:
            media_type: One of all, movie, tv, person.
            time_window: One of day, week.
            language: Language.

        Returns:
            Paginated array of mixed-type results.
        """
        if media_type not in ("all", "movie", "tv", "person"):
            return self._make_error(5, "Invalid parameters: your request parameters are incorrect.")

        if time_window not in ("day", "week"):
            return self._make_error(5, "Invalid parameters: your request parameters are incorrect.")

        results = []
        if media_type in ("all", "movie"):
            for m in self.config.movies.values():
                results.append(self._get_movie_summary(m))
        if media_type in ("all", "tv"):
            for s in self.config.tv_series.values():
                results.append(self._get_tv_summary(s))
        if media_type in ("all", "person"):
            for p in self.config.persons.values():
                results.append(self._get_person_summary(p))

        # Sort by popularity descending
        results.sort(key=lambda x: x.get("popularity", 0), reverse=True)

        paginated = self._paginate(results, 1)
        paginated["page"] = 1
        return paginated

    # ------------------------------------------------------------------
    # Genre Tools
    # ------------------------------------------------------------------

    @tool
    def get_movie_genres(self, language: str = "en") -> dict:
        """Get the official list of movie genres.

        Args:
            language: Language (ISO 639-1).

        Returns:
            { genres: Genre[] }
        """
        genres = sorted(self.config.movie_genres.values(), key=lambda g: g.id)
        return {"genres": [g.model_dump() for g in genres]}

    @tool
    def get_tv_genres(self, language: str = "en") -> dict:
        """Get the official list of TV show genres.

        Args:
            language: Language (ISO 639-1).

        Returns:
            { genres: Genre[] }
        """
        genres = sorted(self.config.tv_genres.values(), key=lambda g: g.id)
        return {"genres": [g.model_dump() for g in genres]}

    # ------------------------------------------------------------------
    # Authentication Tools
    # ------------------------------------------------------------------

    @tool
    def create_request_token(self) -> dict:
        """Create a temporary request token (step 1 of user authentication).

        Args:
            None.

        Returns:
            { success: bool, request_token: string, expires_at: string }
        """
        token_id = f"request_token_{self._generate_id()}"
        now_str = self._now()
        expires_at = self._add_60_minutes(now_str)

        token = RequestToken(
            token=token_id,
            approved=False,
            created_at=now_str,
            expires_at=expires_at,
        )
        self.config.request_tokens[token_id] = token

        return {
            "success": True,
            "request_token": token_id,
            "expires_at": expires_at,
        }

    @tool
    def create_session(self, request_token: str) -> dict:
        """Create a valid session ID from an approved request token (step 3).

        Args:
            request_token: Previously created and approved request token.

        Returns:
            { success: bool, session_id: string }
        """
        token = self.config.request_tokens.get(request_token)
        if token is None:
            return self._make_error(17, "Session not found.")

        # Check if expired (G4)
        if self._is_expired(token.expires_at):
            return self._make_error(17, "Session not found.")

        # Check if approved (in simulation, auto-approve on first use, unless already consumed)
        if not token.approved:
            # Auto-approve (simulate user authorization)
            token.approved = True

        # Create session
        session_id = f"session_{self._generate_id()}"
        # Use account_id 1 as the default account
        session = SessionInfo(
            session_id=session_id,
            account_id=1,
            created_at=self._now(),
        )
        self.config.sessions[session_id] = session

        # Consume the request token (G3)
        del self.config.request_tokens[request_token]

        return {
            "success": True,
            "session_id": session_id,
        }

    @tool
    def create_guest_session(self) -> dict:
        """Create a guest session for anonymous rating.

        Args:
            None.

        Returns:
            { success: bool, guest_session_id: string, expires_at: string }
        """
        gsid = f"guest_session_{self._generate_id()}"
        now_str = self._now()
        expires_at = self._add_60_minutes(now_str)

        gs = GuestSession(
            guest_session_id=gsid,
            created_at=now_str,
            expires_at=expires_at,
            last_activity=now_str,
        )
        self.config.guest_sessions[gsid] = gs

        return {
            "success": True,
            "guest_session_id": gsid,
            "expires_at": expires_at,
        }

    # ------------------------------------------------------------------
    # Account & User Action Tools
    # ------------------------------------------------------------------

    @tool
    def get_account_details(self, account_id: int, session_id: str) -> dict:
        """Get public details of a TMDB account.

        Args:
            account_id: TMDB account ID.
            session_id: Valid session ID.

        Returns:
            Account object.
        """
        # Validate session (G9)
        aid = self._validate_session(session_id)
        if aid is None:
            return self._make_error(17, "Session not found.")

        account = self.config.accounts.get(account_id)
        if account is None:
            return self._make_error(6, "Invalid id: the pre-requisite id is invalid or not found.")

        return account.model_dump()

    @tool
    def add_favorite(self, account_id: int, session_id: str,
                      media_type: str, media_id: int, favorite: bool) -> dict:
        """Mark or unmark a movie or TV show as favorite for the account.

        Args:
            account_id: Account ID.
            session_id: Valid session ID.
            media_type: movie or tv.
            media_id: Movie or TV ID.
            favorite: true to add, false to remove.

        Returns:
            { status_code: int, status_message: string }
        """
        if media_type not in ("movie", "tv"):
            return self._make_error(5, "Invalid parameters: your request parameters are incorrect.")

        # Validate session
        aid = self._validate_session(session_id)
        if aid is None:
            return self._make_error(17, "Session not found.")

        # Check media exists
        if media_type == "movie" and media_id not in self.config.movies:
            return self._make_error(6, "Invalid id: the pre-requisite id is invalid or not found.")
        if media_type == "tv" and media_id not in self.config.tv_series:
            return self._make_error(6, "Invalid id: the pre-requisite id is invalid or not found.")

        ad = self._get_account_data(aid)
        ad.favorites[media_type][media_id] = favorite

        return self._make_success(1, "Success")

    @tool
    def add_to_watchlist(self, account_id: int, session_id: str,
                          media_type: str, media_id: int, watchlist: bool) -> dict:
        """Add or remove a movie/TV show from the account's watchlist.

        Args:
            account_id: Account ID.
            session_id: Valid session ID.
            media_type: movie or tv.
            media_id: Movie or TV ID.
            watchlist: true to add, false to remove.

        Returns:
            { status_code: int, status_message: string }
        """
        if media_type not in ("movie", "tv"):
            return self._make_error(5, "Invalid parameters: your request parameters are incorrect.")

        # Validate session
        aid = self._validate_session(session_id)
        if aid is None:
            return self._make_error(17, "Session not found.")

        # Check media exists
        if media_type == "movie" and media_id not in self.config.movies:
            return self._make_error(6, "Invalid id: the pre-requisite id is invalid or not found.")
        if media_type == "tv" and media_id not in self.config.tv_series:
            return self._make_error(6, "Invalid id: the pre-requisite id is invalid or not found.")

        ad = self._get_account_data(aid)
        ad.watchlist[media_type][media_id] = watchlist

        return self._make_success(1, "Success")

    @tool
    def rate_movie(self, movie_id: int, value: float,
                    session_id: Optional[str] = None,
                    guest_session_id: Optional[str] = None) -> dict:
        """Rate a movie (0.5–10.0 scale, step 0.5).

        If the movie is in the account's watchlist, it is automatically removed.

        Args:
            movie_id: Movie ID.
            value: Rating value (0.5–10.0, step 0.5).
            session_id: Session ID (mutually exclusive with guest_session_id).
            guest_session_id: Guest session ID.

        Returns:
            { status_code: int, status_message: string }
        """
        # Check rating value is valid (G2)
        if value < 0.5 or value > 10.0:
            return self._make_error(400, "Invalid parameters: your request parameters are incorrect.")

        # Check step 0.5
        if abs((value * 2) - round(value * 2)) > 1e-9:
            return self._make_error(400, "Invalid parameters: your request parameters are incorrect.")

        # Must have either session_id or guest_session_id (G8)
        if not session_id and not guest_session_id:
            return self._make_error(17, "Session not found.")

        # Validate auth
        is_valid, account_id, is_guest = self._validate_session_or_guest(session_id, guest_session_id)
        if not is_valid:
            return self._make_error(17, "Session not found.")

        # Check movie exists
        if movie_id not in self.config.movies:
            return self._make_error(6, "Invalid id: the pre-requisite id is invalid or not found.")

        if is_guest:
            # Touch guest session only after all preconditions pass
            self._touch_guest_session(guest_session_id)
            # Guest sessions only store ratings in a separate namespace.
            # Derive a stable account ID from guest_session_id.
            guest_account_id = self._get_guest_account_id(guest_session_id)
            ad = self._get_account_data(guest_account_id)
        else:
            ad = self._get_account_data(account_id)

        # Set the rating
        ad.ratings["movie"][movie_id] = value

        # Auto-remove from watchlist if present (G1)
        if movie_id in ad.watchlist["movie"] and ad.watchlist["movie"][movie_id]:
            ad.watchlist["movie"][movie_id] = False

        return self._make_success(1, "Success")

    @tool
    def rate_tv(self, series_id: int, value: float,
                 session_id: Optional[str] = None,
                 guest_session_id: Optional[str] = None) -> dict:
        """Rate a TV show (0.5–10.0 scale, step 0.5).

        Args:
            series_id: TV series ID.
            value: Rating value (0.5–10.0, step 0.5).
            session_id: Session ID.
            guest_session_id: Guest session ID.

        Returns:
            { status_code: int, status_message: string }
        """
        # Check rating value
        if value < 0.5 or value > 10.0:
            return self._make_error(400, "Invalid parameters: your request parameters are incorrect.")
        if abs((value * 2) - round(value * 2)) > 1e-9:
            return self._make_error(400, "Invalid parameters: your request parameters are incorrect.")

        if not session_id and not guest_session_id:
            return self._make_error(17, "Session not found.")

        is_valid, account_id, is_guest = self._validate_session_or_guest(session_id, guest_session_id)
        if not is_valid:
            return self._make_error(17, "Session not found.")

        if series_id not in self.config.tv_series:
            return self._make_error(6, "Invalid id: the pre-requisite id is invalid or not found.")

        if is_guest:
            # Touch guest session only after all preconditions pass
            self._touch_guest_session(guest_session_id)
            guest_account_id = self._get_guest_account_id(guest_session_id)
            ad = self._get_account_data(guest_account_id)
        else:
            ad = self._get_account_data(account_id)

        ad.ratings["tv"][series_id] = value

        return self._make_success(1, "Success")

    @tool
    def delete_movie_rating(self, movie_id: int,
                             session_id: Optional[str] = None,
                             guest_session_id: Optional[str] = None) -> dict:
        """Delete/remove a user rating for a movie.

        Args:
            movie_id: Movie ID.
            session_id: Session ID.
            guest_session_id: Guest session ID.

        Returns:
            { status_code: int, status_message: string }
        """
        if not session_id and not guest_session_id:
            return self._make_error(17, "Session not found.")

        is_valid, account_id, is_guest = self._validate_session_or_guest(session_id, guest_session_id)
        if not is_valid:
            return self._make_error(17, "Session not found.")

        if movie_id not in self.config.movies:
            return self._make_error(6, "Invalid id: the pre-requisite id is invalid or not found.")

        if is_guest:
            # Touch guest session only after all preconditions pass
            self._touch_guest_session(guest_session_id)
            guest_account_id = self._get_guest_account_id(guest_session_id)
            ad = self._get_account_data(guest_account_id)
        else:
            ad = self._get_account_data(account_id)

        # Idempotent: if not rated, succeed with status_code 1 (G15)
        if movie_id in ad.ratings["movie"]:
            del ad.ratings["movie"][movie_id]

        return self._make_success(1, "Success")

    @tool
    def get_favorite_movies(self, account_id: int, session_id: str,
                             language: str = "en-US", page: int = 1,
                             sort_by: str = "created_at.asc") -> dict:
        """Get the account's favorite movies.

        Args:
            account_id: Account ID.
            session_id: Valid session ID.
            language: Language.
            page: Page.
            sort_by: Sort order.

        Returns:
            Paginated list of MovieSummary objects.
        """
        # Validate session (G9)
        aid = self._validate_session(session_id)
        if aid is None:
            return self._make_error(17, "Session not found.")

        # Validate page range (G18)
        if page < 1 or page > 1000:
            return self._make_error(400, "Invalid parameters: your request parameters are incorrect.")

        ad = self._get_account_data(aid)
        favorite_ids = [mid for mid, is_fav in ad.favorites["movie"].items() if is_fav]
        favorite_movies = [self.config.movies[mid] for mid in favorite_ids if mid in self.config.movies]

        summaries = [self._get_movie_summary(m) for m in favorite_movies]
        return self._paginate(summaries, page)

    @tool
    def get_watchlist_movies(self, account_id: int, session_id: str,
                              language: str = "en-US", page: int = 1,
                              sort_by: str = "created_at.asc") -> dict:
        """Get the account's watchlist movies.

        Args:
            account_id: Account ID.
            session_id: Valid session ID.
            language: Language.
            page: Page.
            sort_by: Sort order.

        Returns:
            Paginated list of MovieSummary objects.
        """
        aid = self._validate_session(session_id)
        if aid is None:
            return self._make_error(17, "Session not found.")

        if page < 1 or page > 1000:
            return self._make_error(400, "Invalid parameters: your request parameters are incorrect.")

        ad = self._get_account_data(aid)
        watchlist_ids = [mid for mid, is_wl in ad.watchlist["movie"].items() if is_wl]
        watchlist_movies = [self.config.movies[mid] for mid in watchlist_ids if mid in self.config.movies]

        summaries = [self._get_movie_summary(m) for m in watchlist_movies]
        return self._paginate(summaries, page)

    @tool
    def get_rated_movies(self, account_id: int, session_id: str,
                          language: str = "en-US", page: int = 1,
                          sort_by: str = "created_at.asc") -> dict:
        """Get movies rated by the account.

        Args:
            account_id: Account ID.
            session_id: Valid session ID.
            language: Language.
            page: Page.
            sort_by: Sort order.

        Returns:
            Paginated list of MovieSummary objects with user's rating value appended.
        """
        aid = self._validate_session(session_id)
        if aid is None:
            return self._make_error(17, "Session not found.")

        if page < 1 or page > 1000:
            return self._make_error(400, "Invalid parameters: your request parameters are incorrect.")

        ad = self._get_account_data(aid)
        rated = ad.ratings["movie"]

        results = []
        for mid, rating in sorted(rated.items()):
            movie = self.config.movies.get(mid)
            if movie:
                summary = self._get_movie_summary(movie)
                summary["rating"] = rating
                results.append(summary)

        return self._paginate(results, page)

    @tool
    def get_movie_account_states(self, movie_id: int, session_id: str) -> dict:
        """Get the account state for a specific movie.

        Args:
            movie_id: Movie ID.
            session_id: Valid session ID.

        Returns:
            AccountState object: { id, favorite, rated, watchlist }
        """
        aid = self._validate_session(session_id)
        if aid is None:
            return self._make_error(17, "Session not found.")

        if movie_id not in self.config.movies:
            return self._make_error(34, "The resource you requested could not be found.")

        ad = self._get_account_data(aid)
        is_favorite = ad.favorites["movie"].get(movie_id, False)
        is_watchlist = ad.watchlist["movie"].get(movie_id, False)
        rating = ad.ratings["movie"].get(movie_id, None)

        return {
            "id": movie_id,
            "favorite": is_favorite,
            "rated": rating,
            "watchlist": is_watchlist,
        }


TOOL_CLASS = TMDBAPIv3
