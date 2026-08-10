"""The Evening Book Club — a social reading-club environment.

A five-member club reads a book, keeps a shared notebook of favorite quotes,
and holds an evening discussion session about the book's film adaptation.

Composite of four real-world API contracts:
- Meetup: club, members, discussion session, RSVP, comments, attendance, ratings.
- Goodreads: book, quotes, reviews.
- Google Books: volume metadata.
- TMDb: film adaptation and credits.
"""

import re
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Optional

from pydantic import BaseModel, Field, model_validator

from src.utils.decorator import tool

LOCAL_OFFSET = timezone(timedelta(hours=-5))
URLNAME_RE = re.compile(r"^[a-z0-9-]+$")


def _liked_by(count: int) -> List[int]:
    """Deterministic list of synthetic member ids that liked a reference quote."""
    return list(range(1000000, 1000000 + count))


# ---------------------------------------------------------------------------
# Database schema
# ---------------------------------------------------------------------------


class Member(BaseModel):
    """A club member (Meetup Member + Profile)."""

    id: int = Field(..., description="Member id")
    name: str = Field("", description="Display name")
    bio: str = Field("", max_length=250, description="Free-form member bio")
    intro: str = Field("", description="Optional group-profile intro")
    role: str = Field(
        "member",
        description="Role within the club: organizer, coorganizer, assistant_organizer, event_organizer, or member",
    )
    title: Optional[str] = Field(None, description="Organizer-defined title")
    status: str = Field("active", description="active, pending, declined, or left")
    joined_at: str = Field("", description="When the profile was created")
    exit_comment: str = Field("", description="Optional farewell comment retained when leaving")
    answers: Dict[str, str] = Field(default_factory=dict, description="Answers to group application questions")


class MemberRef(BaseModel):
    """A lightweight member reference embedded in comments/RSVPs."""

    id: int = Field(..., description="Member id")
    name: str = Field("", description="Member display name")


class Club(BaseModel):
    """A book club (Meetup Group)."""

    id: str = Field(..., description="Meetup-style group id")
    urlname: str = Field(
        ...,
        pattern=r"^[a-z0-9-]+$",
        min_length=6,
        max_length=60,
        description="URL slug used for the group's web address",
    )
    name: str = Field(..., max_length=60, description="Display name")
    description: str = Field("", description="HTML summary of the club")
    who: str = Field("members", max_length=32, description="What members are called")
    join_mode: str = Field("approval", description="open, approval, or closed")
    visibility: str = Field("public", description="public, public_limited, or members")
    member_count: int = Field(0, ge=0, description="Current number of members")
    organizer: int = Field(..., description="Member id of the club creator")
    topics: List[int] = Field(default_factory=list, description="Topic ids, max 15")
    created: str = Field("", description="ISO-8601 creation timestamp")
    updated: str = Field("", description="ISO-8601 last-updated timestamp")
    require_intro: bool = Field(False, description="Whether joining requires an intro")


class Genre(BaseModel):
    """A TMDb genre."""

    id: int = Field(..., description="Genre id")
    name: str = Field("", description="Genre name")


class CastMember(BaseModel):
    """A TMDb credits cast member."""

    actor: str = Field(..., description="Actor name")
    character: str = Field("", description="Character name")
    order: int = Field(0, ge=0, description="Billing order")
    person_id: int = Field(0, ge=0, description="TMDb person id")


class Book(BaseModel):
    """A book on the shelf (Google Books Volume + Goodreads book)."""

    google_books_id: str = Field(..., description="Google Books volume id")
    goodreads_book_id: Optional[int] = Field(None, description="Goodreads book id")
    work_id: Optional[int] = Field(None, description="Goodreads work id")
    title: str = Field(..., description="Volume title")
    subtitle: Optional[str] = Field(None, description="Volume subtitle")
    authors: List[str] = Field(default_factory=list, description="Author names")
    publisher: Optional[str] = Field(None, description="Publisher")
    published_date: Optional[str] = Field(None, description="Publication date YYYY-MM-DD or YYYY-MM")
    description: str = Field("", description="HTML synopsis")
    isbn_10: Optional[str] = Field(None, description="ISBN-10")
    isbn_13: Optional[str] = Field(None, description="ISBN-13")
    page_count: Optional[int] = Field(None, ge=0, description="Number of pages")
    categories: List[str] = Field(default_factory=list, description="Category strings")
    average_rating: float = Field(0.0, ge=0.0, le=5.0, description="Average reader rating")
    ratings_count: int = Field(0, ge=0, description="Number of ratings")
    image_links: Dict[str, str] = Field(default_factory=dict, description="Image size to URL map")
    language: str = Field("en", description="ISO 639-1 language code")
    preview_link: Optional[str] = Field(None, description="Google Books preview URL")
    info_link: Optional[str] = Field(None, description="Google Books info URL")
    canonical_volume_link: Optional[str] = Field(None, description="Canonical Google Books volume URL")
    film: Optional[int] = Field(None, description="TMDb movie id of the film adaptation")


class Film(BaseModel):
    """A film adaptation (TMDb Movie + Credits)."""

    id: int = Field(..., description="TMDb movie id")
    title: str = Field("", description="Movie title")
    original_title: str = Field("", description="Original movie title")
    overview: str = Field("", description="Plot summary")
    release_date: str = Field("", description="Release date YYYY-MM-DD")
    runtime: int = Field(0, ge=0, description="Runtime in minutes")
    status: str = Field("", description="Release status")
    tagline: str = Field("", description="Movie tagline")
    vote_average: float = Field(0.0, description="Community average score")
    vote_count: int = Field(0, ge=0, description="Number of votes")
    genres: List[Genre] = Field(default_factory=list, description="Genres")
    budget: int = Field(0, ge=0, description="Production budget")
    revenue: int = Field(0, ge=0, description="Box office revenue")
    director: str = Field("", description="Director from credits crew")
    cast: List[CastMember] = Field(default_factory=list, description="Cast")
    based_on: Optional[str] = Field(None, description="Google Books id of the novel it adapts")


class Quote(BaseModel):
    """A favorite quote (Goodreads Quote)."""

    id: int = Field(..., ge=0, description="Quote id")
    text: str = Field(..., min_length=1, description="The quoted line")
    author: str = Field("", description="Quoted author")
    book_title: Optional[str] = Field(None, description="Book the quote is from")
    work_id: Optional[int] = Field(None, description="Goodreads work id")
    source: str = Field("book", description="book or film")
    tags: List[str] = Field(default_factory=list, description="Tags")
    likes: int = Field(0, ge=0, description="Count of distinct member likes")
    liked_by: List[int] = Field(default_factory=list, description="Distinct member ids who liked the quote")
    added_by: int = Field(..., description="Member id who added the quote")
    added_at: str = Field("", description="ISO-8601 timestamp")

    @model_validator(mode="after")
    def _sync_likes(self) -> "Quote":
        self.likes = len(self.liked_by)
        return self


class NotebookEntry(BaseModel):
    """A shared-notebook entry (club + quote + note)."""

    id: str = Field(..., description="Entry id, e.g. ntb-0001")
    club_id: str = Field(..., description="Owning club urlname")
    quote_id: int = Field(..., description="Quote id")
    member_id: int = Field(..., description="Member who added the entry")
    note: str = Field("", max_length=500, description="Member note about the quote")
    added_at: str = Field("", description="ISO-8601 timestamp")


class Venue(BaseModel):
    """A session venue."""

    name: str = Field("", description="Venue name")
    address_1: str = Field("", description="Street address")
    city: str = Field("", description="City")
    country: str = Field("", description="Country")


class DiscussionSession(BaseModel):
    """An evening discussion session (Meetup Event)."""

    id: str = Field(..., description="Session id")
    club_id: str = Field(..., description="Hosting club urlname")
    name: str = Field(..., max_length=80, description="Session name")
    description: str = Field("", description="HTML description")
    time: str = Field("", description="Start time ISO-8601 with offset")
    duration: str = Field("PT3H", description="ISO-8601 duration")
    status: str = Field("draft", description="draft, upcoming, past, or cancelled")
    publish_status: str = Field("draft", description="draft or published")
    rsvp_open: Optional[str] = Field(None, description="RSVP window open")
    rsvp_close: Optional[str] = Field(None, description="RSVP window close")
    rsvp_limit: int = Field(0, ge=0, description="Maximum yes RSVPs; 0 unlimited")
    yes_rsvp_count: int = Field(0, ge=0, description="Number of yes RSVPs")
    waitlist_count: int = Field(0, ge=0, description="Number of waitlist RSVPs")
    event_url: str = Field("", description="Meetup event URL")
    hosts: List[int] = Field(default_factory=list, description="Host member ids, max 5")
    survey_questions: List[str] = Field(default_factory=list, description="Survey questions")
    venue: Optional[Venue] = Field(None, description="Optional venue")


class Rsvp(BaseModel):
    """A member's RSVP to a session (Meetup RSVP)."""

    rsvp_id: str = Field(..., description="RSVP id")
    event_id: str = Field(..., description="Discussion session id")
    member: MemberRef = Field(..., description="RSVPing member")
    response: str = Field(..., description="yes, no, or waitlist")
    guests: int = Field(0, ge=0, description="Number of guests")
    comments: str = Field("", description="Optional comment")
    answers: Dict[str, str] = Field(default_factory=dict, description="Survey answers")
    created: str = Field("", description="ISO-8601 creation timestamp")
    updated: str = Field("", description="ISO-8601 last-updated timestamp")


class EventComment(BaseModel):
    """A comment on a session (Meetup Event Comment)."""

    id: int = Field(..., ge=0, description="Comment id")
    event_id: str = Field(..., description="Discussion session id")
    member: MemberRef = Field(..., description="Author")
    comment: str = Field(..., description="Comment text")
    in_reply_to: Optional[int] = Field(None, description="Id of the comment being replied to")
    created: str = Field("", description="ISO-8601 timestamp")


class Attendance(BaseModel):
    """A post-session attendance record (Meetup Attendance)."""

    event_id: str = Field(..., description="Discussion session id")
    member: MemberRef = Field(..., description="Attendee")
    status: str = Field(..., description="attended, noshow, or absent")
    guests: int = Field(0, ge=0, le=99, description="Guests accompanying the member")
    headcount: Optional[int] = Field(None, ge=0, description="Overall event headcount")


class EventRating(BaseModel):
    """A post-session rating (Meetup Event Rating)."""

    event_id: str = Field(..., description="Discussion session id")
    member: MemberRef = Field(..., description="Rater")
    rating: int = Field(..., ge=1, le=5, description="Rating 1-5")
    attendee_count: Optional[int] = Field(None, ge=0, description="Number of attendees (organizers/hosts only)")


class Review(BaseModel):
    """A Goodreads-style review."""

    id: int = Field(..., ge=0, description="Review id")
    book_id: int = Field(..., description="Goodreads book id")
    member_id: int = Field(..., description="Reviewing member id")
    rating: Optional[int] = Field(None, ge=1, le=5, description="Rating 1-5")
    review_text: str = Field("", description="Review text")
    shelf_name: str = Field("read", description="Shelf name")
    date_read: Optional[str] = Field(None, description="Date read")


# ---------------------------------------------------------------------------
# Reference / demo seed data (deterministic)
# ---------------------------------------------------------------------------


def _default_members() -> Dict[int, Member]:
    return {
        1001: Member(id=1001, name="Priya Sharma", bio="Started the club so we could argue about books."),
        1002: Member(id=1002, name="Marcus Bell", bio="Reads the book, then watches the movie to complain."),
        1003: Member(id=1003, name="Elena Petrova", bio="Keeper of the notebook."),
        1004: Member(id=1004, name="Sam Okafor", bio="Here for the quotes."),
        1005: Member(id=1005, name="Chloe Nguyen", bio="Will finish the book this time, promise."),
        1006: Member(id=1006, name="Alex Rivera", bio="New to the neighborhood, looking for a book club."),
    }


def _default_clubs() -> Dict[str, Club]:
    return {
        "cerulean-book-club": Club(
            id="6622782",
            urlname="cerulean-book-club",
            name="Cerulean Book Club",
            description="A book club that reads with a movie night.",
            who="readers",
            join_mode="approval",
            visibility="public",
            member_count=5,
            organizer=1001,
            topics=[1, 3, 4],
            created="2026-01-15T20:00:00-05:00",
            updated="2026-03-20T12:00:00-05:00",
        )
    }


def _default_memberships() -> Dict[str, Dict[int, Member]]:
    club = "cerulean-book-club"
    return {
        club: {
            1001: Member(
                id=1001,
                name="Priya Sharma",
                bio="Started the club so we could argue about books.",
                role="organizer",
                status="active",
                joined_at="2026-01-15T20:00:00-05:00",
            ),
            1002: Member(
                id=1002,
                name="Marcus Bell",
                bio="Reads the book, then watches the movie to complain.",
                role="member",
                status="active",
                joined_at="2026-01-16T09:00:00-05:00",
            ),
            1003: Member(
                id=1003,
                name="Elena Petrova",
                bio="Keeper of the notebook.",
                role="coorganizer",
                status="active",
                joined_at="2026-01-16T09:10:00-05:00",
            ),
            1004: Member(
                id=1004,
                name="Sam Okafor",
                bio="Here for the quotes.",
                role="member",
                status="active",
                joined_at="2026-01-17T18:30:00-05:00",
            ),
            1005: Member(
                id=1005,
                name="Chloe Nguyen",
                bio="Will finish the book this time, promise.",
                role="member",
                status="active",
                joined_at="2026-01-20T12:00:00-05:00",
            ),
            1006: Member(
                id=1006,
                name="Alex Rivera",
                bio="New to the neighborhood, looking for a book club.",
                role="member",
                status="pending",
                intro="I love arguing about books.",
                joined_at="2026-03-19T18:00:00-05:00",
            ),
        }
    }


def _default_books() -> Dict[str, Book]:
    def _links(gid: str) -> Dict[str, str]:
        return {
            "smallThumbnail": f"http://books.google.com/books/content?id={gid}&printsec=frontcover&img=1&zoom=5",
            "thumbnail": f"http://books.google.com/books/content?id={gid}&printsec=frontcover&img=1&zoom=1",
        }

    def _preview(gid: str) -> str:
        return f"http://books.google.com/books?id={gid}&printsec=frontcover"

    return {
        "UQ9vQgAACAAJ": Book(
            google_books_id="UQ9vQgAACAAJ",
            goodreads_book_id=38765,
            work_id=38765,
            title="The Devil Wears Prada",
            authors=["Lauren Weisberger"],
            publisher="Broadway Books",
            published_date="2003-04-01",
            description="Andrea Sachs, a small-town girl fresh out of college, lands a job working for Miranda Priestly, editor in chief of Runway magazine.",
            isbn_10="0767914767",
            isbn_13="9780767914765",
            page_count=360,
            categories=["Fiction"],
            average_rating=3.82,
            ratings_count=937081,
            image_links=_links("UQ9vQgAACAAJ"),
            language="en",
            preview_link=_preview("UQ9vQgAACAAJ"),
            info_link=f"http://books.google.com/books?id=UQ9vQgAACAAJ",
            canonical_volume_link="https://books.google.com/books/about/The_Devil_Wears_Prada.html",
            film=350,
        ),
        "p8qXW1o5e8IC": Book(
            google_books_id="p8qXW1o5e8IC",
            goodreads_book_id=13652,
            work_id=13652,
            title="Sophie's Choice",
            authors=["William Styron"],
            publisher="Random House",
            published_date="1979-06-11",
            description="A young writer befriends a brilliant, tormented Polish survivor of the Holocaust in postwar Brooklyn.",
            isbn_13="9780679736370",
            page_count=562,
            categories=["Fiction", "Classics"],
            average_rating=4.30,
            ratings_count=170512,
            image_links=_links("p8qXW1o5e8IC"),
            language="en",
            preview_link=_preview("p8qXW1o5e8IC"),
            info_link="http://books.google.com/books?id=p8qXW1o5e8IC",
            canonical_volume_link="https://books.google.com/books/about/Sophie_s_Choice.html",
            film=14537,
        ),
        "Z0LwAAAAMAAJ": Book(
            google_books_id="Z0LwAAAAMAAJ",
            goodreads_book_id=781,
            work_id=781,
            title="Out of Africa",
            authors=["Karen Blixen"],
            publisher="Random House",
            published_date="1937-01-01",
            description="The author's account of her life on a coffee plantation in colonial Kenya.",
            page_count=389,
            categories=["Biography", "Memoir"],
            average_rating=4.06,
            ratings_count=84215,
            image_links=_links("Z0LwAAAAMAAJ"),
            language="en",
            preview_link=_preview("Z0LwAAAAMAAJ"),
            info_link="http://books.google.com/books?id=Z0LwAAAAMAAJ",
            canonical_volume_link="https://books.google.com/books/about/Out_of_Africa.html",
            film=6068,
        ),
        "7a1V2Lq3sxMC": Book(
            google_books_id="7a1V2Lq3sxMC",
            goodreads_book_id=382,
            work_id=382,
            title="The French Lieutenant's Woman",
            authors=["John Fowles"],
            publisher="Little, Brown and Company",
            published_date="1969-06-12",
            description="A Victorian gentleman falls for a woman of mysterious reputation in this postmodern historical romance.",
            page_count=445,
            categories=["Fiction", "Historical"],
            average_rating=3.98,
            ratings_count=104386,
            image_links=_links("7a1V2Lq3sxMC"),
            language="en",
            preview_link=_preview("7a1V2Lq3sxMC"),
            info_link="http://books.google.com/books?id=7a1V2Lq3sxMC",
            canonical_volume_link="https://books.google.com/books/about/The_French_Lieutenant_s_Woman.html",
            film=42177,
        ),
        "m3nYVhQ0XjEC": Book(
            google_books_id="m3nYVhQ0XjEC",
            goodreads_book_id=2746,
            work_id=2746,
            title="The Hours",
            authors=["Michael Cunningham"],
            publisher="Farrar, Straus and Giroux",
            published_date="1998-11-09",
            description="Three women, separated by decades, are connected by Virginia Woolf's Mrs. Dalloway.",
            page_count=230,
            categories=["Fiction", "Literary"],
            average_rating=3.90,
            ratings_count=314756,
            image_links=_links("m3nYVhQ0XjEC"),
            language="en",
            preview_link=_preview("m3nYVhQ0XjEC"),
            info_link="http://books.google.com/books?id=m3nYVhQ0XjEC",
            canonical_volume_link="https://books.google.com/books/about/The_Hours.html",
            film=887,
        ),
        "qR7wE6tY2lOA": Book(
            google_books_id="qR7wE6tY2lOA",
            goodreads_book_id=4631,
            work_id=4631,
            title="August: Osage County",
            authors=["Tracy Letts"],
            publisher="Theatre Communications Group",
            published_date="2007-12-04",
            description="A sprawling family drama about the Weston family reuniting at their Oklahoma homestead.",
            page_count=138,
            categories=["Drama", "Plays"],
            average_rating=3.83,
            ratings_count=25741,
            image_links=_links("qR7wE6tY2lOA"),
            language="en",
            preview_link=_preview("qR7wE6tY2lOA"),
            info_link="http://books.google.com/books?id=qR7wE6tY2lOA",
            canonical_volume_link="https://books.google.com/books/about/August_Osage_County.html",
            film=205596,
        ),
        "k9jH5gF4d3sA": Book(
            google_books_id="k9jH5gF4d3sA",
            goodreads_book_id=2236,
            work_id=2236,
            title="Julie & Julia",
            authors=["Julie Powell"],
            publisher="Little, Brown and Company",
            published_date="2005-09-22",
            description="A year of cooking every recipe in Mastering the Art of French Cooking, one blog post at a time.",
            page_count=320,
            categories=["Memoir", "Food"],
            average_rating=3.91,
            ratings_count=217342,
            image_links=_links("k9jH5gF4d3sA"),
            language="en",
            preview_link=_preview("k9jH5gF4d3sA"),
            info_link="http://books.google.com/books?id=k9jH5gF4d3sA",
            canonical_volume_link="https://books.google.com/books/about/Julie_Julia.html",
            film=24803,
        ),
    }


def _default_films() -> Dict[int, Film]:
    return {
        350: Film(
            id=350,
            title="The Devil Wears Prada",
            original_title="The Devil Wears Prada",
            overview="A smart but small-town girl lands a job working for a demanding fashion editor in New York.",
            release_date="2006-06-30",
            runtime=109,
            status="Released",
            tagline="Sometimes getting what you want means losing what you need",
            vote_average=7.055,
            vote_count=5432,
            genres=[Genre(id=35, name="Comedy"), Genre(id=18, name="Drama")],
            budget=41000000,
            revenue=326551094,
            director="David Frankel",
            cast=[
                CastMember(actor="Meryl Streep", character="Miranda Priestly", order=0, person_id=5064),
                CastMember(actor="Anne Hathaway", character="Andy Sachs", order=1),
                CastMember(actor="Emily Blunt", character="Emily", order=2),
                CastMember(actor="Stanley Tucci", character="Nigel", order=3),
            ],
            based_on="UQ9vQgAACAAJ",
        ),
        14537: Film(
            id=14537,
            title="Sophie's Choice",
            original_title="Sophie's Choice",
            overview="A Polish survivor of the Holocaust struggles with a terrible choice she was forced to make.",
            release_date="1982-12-10",
            runtime=150,
            status="Released",
            tagline="Between love and madness lies her choice.",
            vote_average=7.3,
            vote_count=980,
            genres=[Genre(id=18, name="Drama")],
            budget=12000000,
            revenue=11000000,
            director="Alan J. Pakula",
            cast=[
                CastMember(actor="Meryl Streep", character="Sophie Zawistowski", order=0, person_id=5064),
                CastMember(actor="Kevin Kline", character="Nathan Landau", order=1),
                CastMember(actor="Peter MacNicol", character="Stingo", order=2),
            ],
            based_on="p8qXW1o5e8IC",
        ),
        6068: Film(
            id=6068,
            title="Out of Africa",
            original_title="Out of Africa",
            overview="A Danish baroness and a big-game hunter fall in love in colonial Kenya.",
            release_date="1985-12-20",
            runtime=161,
            status="Released",
            tagline="She had a farm in Africa.",
            vote_average=7.1,
            vote_count=1100,
            genres=[Genre(id=10749, name="Romance"), Genre(id=18, name="Drama")],
            budget=31000000,
            revenue=128500000,
            director="Sydney Pollack",
            cast=[
                CastMember(actor="Meryl Streep", character="Karen Blixen", order=0, person_id=5064),
                CastMember(actor="Robert Redford", character="Denys Finch Hatton", order=1),
            ],
            based_on="Z0LwAAAAMAAJ",
        ),
        42177: Film(
            id=42177,
            title="The French Lieutenant's Woman",
            original_title="The French Lieutenant's Woman",
            overview="A Victorian gentleman's affair with a mysterious woman is mirrored by the modern actors portraying them.",
            release_date="1981-11-18",
            runtime=124,
            status="Released",
            tagline="A woman with a past. A man with a future.",
            vote_average=6.9,
            vote_count=420,
            genres=[Genre(id=18, name="Drama"), Genre(id=10749, name="Romance")],
            budget=15000000,
            revenue=4000000,
            director="Karel Reisz",
            cast=[
                CastMember(actor="Meryl Streep", character="Sarah Woodruff", order=0, person_id=5064),
                CastMember(actor="Jeremy Irons", character="Charles Henry Smithson", order=1),
            ],
            based_on="7a1V2Lq3sxMC",
        ),
        887: Film(
            id=887,
            title="The Hours",
            original_title="The Hours",
            overview="Three women in different eras are connected by Virginia Woolf's Mrs. Dalloway.",
            release_date="2002-12-27",
            runtime=114,
            status="Released",
            tagline="The time to hide is over.",
            vote_average=7.1,
            vote_count=1300,
            genres=[Genre(id=18, name="Drama")],
            budget=25000000,
            revenue=108000000,
            director="Stephen Daldry",
            cast=[
                CastMember(actor="Meryl Streep", character="Clarissa Vaughan", order=0, person_id=5064),
                CastMember(actor="Nicole Kidman", character="Virginia Woolf", order=1),
                CastMember(actor="Julianne Moore", character="Laura Brown", order=2),
            ],
            based_on="m3nYVhQ0XjEC",
        ),
        205596: Film(
            id=205596,
            title="August: Osage County",
            original_title="August: Osage County",
            overview="The Weston family gathers at the family homestead in Oklahoma after a crisis.",
            release_date="2013-12-27",
            runtime=121,
            status="Released",
            tagline="The Weston family reunion is about to begin.",
            vote_average=6.4,
            vote_count=890,
            genres=[Genre(id=18, name="Drama")],
            budget=25000000,
            revenue=74000000,
            director="John Wells",
            cast=[
                CastMember(actor="Meryl Streep", character="Violet Weston", order=0, person_id=5064),
                CastMember(actor="Julia Roberts", character="Barbara Weston", order=1),
            ],
            based_on="qR7wE6tY2lOA",
        ),
        24803: Film(
            id=24803,
            title="Julie & Julia",
            original_title="Julie & Julia",
            overview="Julia Child's life story is interwoven with a young blogger cooking her way through Child's cookbook.",
            release_date="2009-08-07",
            runtime=123,
            status="Released",
            tagline="Passion. Ambition. Butter.",
            vote_average=6.8,
            vote_count=1800,
            genres=[Genre(id=35, name="Comedy"), Genre(id=18, name="Drama")],
            budget=40000000,
            revenue=129500000,
            director="Nora Ephron",
            cast=[
                CastMember(actor="Meryl Streep", character="Julia Child", order=0, person_id=5064),
                CastMember(actor="Amy Adams", character="Julie Powell", order=1),
            ],
            based_on="k9jH5gF4d3sA",
        ),
    }


def _default_quotes() -> Dict[int, Quote]:
    return {
        1: Quote(
            id=1,
            text="Oh, don't be silly - EVERYONE wants this. Everyone wants to be *us*.",
            author="Lauren Weisberger",
            book_title="The Devil Wears Prada",
            work_id=38765,
            source="book",
            tags=["movie"],
            liked_by=_liked_by(165),
            added_by=1003,
            added_at="2026-03-01T20:10:00-05:00",
        ),
        2: Quote(
            id=2,
            text="That blue represents millions of dollars and countless jobs. ... you're wearing the sweater that was selected for you by the people in this room.",
            author="Lauren Weisberger",
            book_title="The Devil Wears Prada",
            work_id=38765,
            source="book",
            tags=[],
            liked_by=_liked_by(148),
            added_by=1003,
            added_at="2026-03-01T20:12:00-05:00",
        ),
        3: Quote(
            id=3,
            text="I've always expressed my thoughts in color but we remain blind.",
            author="Lauren Weisberger",
            book_title="The Devil Wears Prada",
            work_id=38765,
            source="book",
            tags=[],
            liked_by=_liked_by(80),
            added_by=1003,
            added_at="2026-03-02T19:00:00-05:00",
        ),
        4: Quote(
            id=4,
            text="The panicked cries of 'Emily said she's on her way in' and 'Miranda's coming!' filled the air as the entire staff scrambled to look busy.",
            author="Lauren Weisberger",
            book_title="The Devil Wears Prada",
            work_id=38765,
            source="book",
            tags=["fiction", "humor"],
            liked_by=_liked_by(24),
            added_by=1003,
            added_at="2026-03-02T19:05:00-05:00",
        ),
        5: Quote(
            id=5,
            text="Insatiable, impatient, impossible.",
            author="Lauren Weisberger",
            book_title="The Devil Wears Prada",
            work_id=38765,
            source="book",
            tags=[],
            liked_by=_liked_by(8),
            added_by=1003,
            added_at="2026-03-03T20:00:00-05:00",
        ),
        6: Quote(
            id=6,
            text="Okay, she's tough, but if Miranda were a man... no one would notice anything about her, except how great she is at her job.",
            author="Lauren Weisberger",
            book_title="The Devil Wears Prada",
            work_id=38765,
            source="book",
            tags=[],
            liked_by=_liked_by(10),
            added_by=1003,
            added_at="2026-03-03T20:05:00-05:00",
        ),
        7: Quote(
            id=7,
            text="Florals? For spring? Groundbreaking.",
            author="Miranda Priestly (Meryl Streep)",
            source="film",
            tags=["movie"],
            liked_by=[],
            added_by=1003,
            added_at="2026-03-04T21:00:00-05:00",
        ),
        8: Quote(
            id=8,
            text="By all means move at a glacial pace. You know how that thrills me.",
            author="Miranda Priestly (Meryl Streep)",
            source="film",
            tags=["movie"],
            liked_by=[],
            added_by=1003,
            added_at="2026-03-04T21:05:00-05:00",
        ),
        9: Quote(
            id=9,
            text="That's all.",
            author="Miranda Priestly (Meryl Streep)",
            source="film",
            tags=["movie"],
            liked_by=[],
            added_by=1003,
            added_at="2026-03-04T21:06:00-05:00",
        ),
        10: Quote(
            id=10,
            text="I'm on this new diet. I don't eat anything, and when I feel like I'm about to faint, I eat a cube of cheese.",
            author="Emily Charlton (Emily Blunt)",
            source="film",
            tags=["movie"],
            liked_by=[],
            added_by=1003,
            added_at="2026-03-04T21:10:00-05:00",
        ),
    }


def _default_work_quotes() -> Dict[int, List[int]]:
    return {38765: [1, 2, 3, 4, 5, 6]}


def _default_notebooks() -> Dict[str, List[str]]:
    return {"cerulean-book-club": ["ntb-0001"]}


def _default_entries() -> Dict[str, NotebookEntry]:
    return {
        "ntb-0001": NotebookEntry(
            id="ntb-0001",
            club_id="cerulean-book-club",
            quote_id=5,
            member_id=1003,
            note="The thesis of the whole book, in three words.",
            added_at="2026-03-10T20:14:00-05:00",
        )
    }


def _default_sessions() -> Dict[str, DiscussionSession]:
    return {
        "305912100": DiscussionSession(
            id="305912100",
            club_id="cerulean-book-club",
            name="Kickoff: pick the book",
            description="We picked The Devil Wears Prada and planned the read.",
            time="2026-03-04T19:30:00-05:00",
            duration="PT3H",
            status="past",
            publish_status="published",
            rsvp_limit=5,
            yes_rsvp_count=5,
            waitlist_count=0,
            event_url="https://www.meetup.com/cerulean-book-club/events/305912100/",
            hosts=[1001],
            survey_questions=["Which book should we read next?"],
        ),
        "305912101": DiscussionSession(
            id="305912101",
            club_id="cerulean-book-club",
            name="Mid-read check-in",
            description="How is everyone finding the book so far?",
            time="2026-03-18T19:30:00-05:00",
            duration="PT3H",
            status="past",
            publish_status="published",
            rsvp_limit=5,
            yes_rsvp_count=5,
            waitlist_count=0,
            event_url="https://www.meetup.com/cerulean-book-club/events/305912101/",
            hosts=[1001],
            survey_questions=[],
        ),
        "305912102": DiscussionSession(
            id="305912102",
            club_id="cerulean-book-club",
            name="Evening Discussion: The Devil Wears Prada (book vs. film)",
            description="We read the book, we watched the movie. Miranda vs. Andy vs. the cerulean speech.",
            time="2026-04-01T19:30:00-05:00",
            duration="PT3H",
            status="upcoming",
            publish_status="published",
            rsvp_open="2026-03-15T00:00:00-05:00",
            rsvp_close="2026-04-01T18:00:00-05:00",
            rsvp_limit=5,
            yes_rsvp_count=4,
            waitlist_count=0,
            event_url="https://www.meetup.com/cerulean-book-club/events/305912102/",
            hosts=[1001],
            survey_questions=[
                "Is Miranda Priestly a villain or a survival artist?",
                "Book vs. film: which ending lands better?",
            ],
        ),
        "305912103": DiscussionSession(
            id="305912103",
            club_id="cerulean-book-club",
            name="Draft: Sophie's Choice planning",
            description="Planning our next read.",
            time="2026-04-15T19:30:00-05:00",
            duration="PT3H",
            status="draft",
            publish_status="draft",
            rsvp_limit=0,
            yes_rsvp_count=0,
            waitlist_count=0,
            event_url="https://www.meetup.com/cerulean-book-club/events/305912103/",
            hosts=[1001],
            survey_questions=[],
        ),
    }


def _default_rsvps() -> Dict[str, Dict[int, Rsvp]]:
    def mk(event_id: str, member_id: int, name: str, response: str, created: str) -> Rsvp:
        return Rsvp(
            rsvp_id=f"{event_id}!{member_id:04d}",
            event_id=event_id,
            member=MemberRef(id=member_id, name=name),
            response=response,
            guests=0,
            created=created,
            updated=created,
        )

    return {
        "305912100": {
            1001: mk("305912100", 1001, "Priya Sharma", "yes", "2026-02-20T10:00:00-05:00"),
            1002: mk("305912100", 1002, "Marcus Bell", "yes", "2026-02-21T11:30:00-05:00"),
            1003: mk("305912100", 1003, "Elena Petrova", "yes", "2026-02-21T12:00:00-05:00"),
            1004: mk("305912100", 1004, "Sam Okafor", "yes", "2026-02-22T09:15:00-05:00"),
            1005: mk("305912100", 1005, "Chloe Nguyen", "yes", "2026-02-23T18:45:00-05:00"),
        },
        "305912101": {
            1001: mk("305912101", 1001, "Priya Sharma", "yes", "2026-03-05T10:00:00-05:00"),
            1002: mk("305912101", 1002, "Marcus Bell", "yes", "2026-03-05T11:00:00-05:00"),
            1003: mk("305912101", 1003, "Elena Petrova", "yes", "2026-03-05T12:00:00-05:00"),
            1004: mk("305912101", 1004, "Sam Okafor", "yes", "2026-03-06T09:00:00-05:00"),
            1005: mk("305912101", 1005, "Chloe Nguyen", "yes", "2026-03-06T10:00:00-05:00"),
        },
        "305912102": {
            1001: mk("305912102", 1001, "Priya Sharma", "yes", "2026-03-15T09:00:00-05:00"),
            1002: mk("305912102", 1002, "Marcus Bell", "yes", "2026-03-16T09:12:00-05:00"),
            1003: mk("305912102", 1003, "Elena Petrova", "yes", "2026-03-16T10:00:00-05:00"),
            1004: mk("305912102", 1004, "Sam Okafor", "yes", "2026-03-17T08:30:00-05:00"),
            1005: mk("305912102", 1005, "Chloe Nguyen", "no", "2026-03-18T19:00:00-05:00"),
        },
    }


class EveningBookClubState(BaseModel):
    """Complete state of the Evening Book Club environment."""

    current_time: str = Field(
        default="2026-03-20T12:00:00-05:00",
        description="Current time as ISO-8601 with offset; advances only when tools update it",
    )
    acting_member_id: int = Field(
        default=1001,
        description="Member acting as the caller for organizer-gated tools (defaults to the demo organizer)",
    )
    next_club_id: int = Field(default=6622783, ge=0, description="Counter for new club ids")
    next_quote_id: int = Field(default=11, ge=0, description="Counter for new quote ids")
    next_entry_seq: int = Field(default=2, ge=1, description="Counter for notebook entry ids")
    next_session_seq: int = Field(default=305912104, ge=0, description="Counter for session ids")
    next_comment_id: int = Field(default=0, ge=0, description="Counter for comment ids")
    next_review_id: int = Field(default=1, ge=0, description="Counter for review ids")
    members: Dict[int, Member] = Field(default_factory=_default_members, description="Global member directory")
    clubs: Dict[str, Club] = Field(default_factory=_default_clubs, description="Clubs keyed by urlname")
    memberships: Dict[str, Dict[int, Member]] = Field(
        default_factory=_default_memberships,
        description="Per-club member profiles keyed by urlname then member id",
    )
    books: Dict[str, Book] = Field(default_factory=_default_books, description="Book shelf keyed by Google Books volume id")
    films: Dict[int, Film] = Field(default_factory=_default_films, description="Films keyed by TMDb movie id")
    quotes: Dict[int, Quote] = Field(default_factory=_default_quotes, description="Quotes keyed by id")
    work_quotes: Dict[int, List[int]] = Field(default_factory=_default_work_quotes, description="Work id to quote id list")
    notebooks: Dict[str, List[str]] = Field(default_factory=_default_notebooks, description="Club urlname to ordered entry ids")
    entries: Dict[str, NotebookEntry] = Field(default_factory=_default_entries, description="Notebook entries keyed by entry id")
    sessions: Dict[str, DiscussionSession] = Field(default_factory=_default_sessions, description="Sessions keyed by session id")
    rsvps: Dict[str, Dict[int, Rsvp]] = Field(default_factory=_default_rsvps, description="Event id to member id to rsvp")
    comments: Dict[str, List[int]] = Field(default_factory=dict, description="Event id to ordered comment ids")
    comments_by_id: Dict[int, EventComment] = Field(default_factory=dict, description="Comment id to comment")
    attendance: Dict[str, Dict[int, Attendance]] = Field(default_factory=dict, description="Event id to member id to attendance")
    ratings: Dict[str, Dict[int, EventRating]] = Field(default_factory=dict, description="Event id to member id to rating")
    reviews: Dict[int, Review] = Field(default_factory=dict, description="Reviews keyed by review id")


DATABASE_SCHEMA = [
    Member,
    MemberRef,
    Club,
    Genre,
    CastMember,
    Book,
    Film,
    Quote,
    NotebookEntry,
    Venue,
    DiscussionSession,
    Rsvp,
    EventComment,
    Attendance,
    EventRating,
    Review,
    EveningBookClubState,
]


# ---------------------------------------------------------------------------
# Environment class
# ---------------------------------------------------------------------------


class EveningBookClub:
    """The Evening Book Club environment."""

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = EveningBookClubState(**config)

    # -- helpers ------------------------------------------------------------

    def _local_iso(self, ms: int) -> str:
        dt = datetime.fromtimestamp(ms / 1000.0, tz=LOCAL_OFFSET)
        base = dt.strftime("%Y-%m-%dT%H:%M:%S")
        off = dt.strftime("%z")
        return f"{base}{off[:3]}:{off[3:]}"

    def _utc(self, ts: str) -> datetime:
        if ts.endswith("Z"):
            ts = ts[:-1] + "+00:00"
        dt = datetime.fromisoformat(ts)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)

    def _local_hour(self, ts: str) -> int:
        if ts.endswith("Z"):
            ts = ts[:-1] + "+00:00"
        dt = datetime.fromisoformat(ts)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=LOCAL_OFFSET)
        return dt.astimezone(LOCAL_OFFSET).hour

    def _is_evening(self, ts: str) -> bool:
        return 18 <= self._local_hour(ts) <= 22

    def _get_club(self, urlname: str) -> Optional[Club]:
        return self.config.clubs.get(urlname)

    def _get_session(self, session_id: str) -> Optional[DiscussionSession]:
        return self.config.sessions.get(session_id)

    def _profile(self, club: Club, member_id: int) -> Optional[Member]:
        return self.config.memberships.get(club.urlname, {}).get(member_id)

    def _is_active_member(self, club: Club, member_id: int) -> bool:
        profile = self._profile(club, member_id)
        return profile is not None and profile.status == "active"

    def _is_organizer(self, club: Club) -> bool:
        return self.config.acting_member_id == club.organizer

    def _is_organizer_or_host(self, session: DiscussionSession, club: Club) -> bool:
        return self.config.acting_member_id == club.organizer or self.config.acting_member_id in session.hosts

    def _member_ref(self, member_id: int) -> MemberRef:
        member = self.config.members.get(member_id)
        return MemberRef(id=member_id, name=member.name if member else "")

    def _reconcile_rsvps(self, session: DiscussionSession) -> None:
        """Recompute yes/waitlist counts and promote waitlist RSVPs when space frees."""
        event_rsvps = self.config.rsvps.get(session.id, {})
        yes = sum(1 for r in event_rsvps.values() if r.response == "yes")
        waitlist = sum(1 for r in event_rsvps.values() if r.response == "waitlist")
        limit = session.rsvp_limit
        if limit > 0:
            changed = True
            while changed and yes < limit:
                changed = False
                waitlist_members = sorted(
                    [mid for mid, r in event_rsvps.items() if r.response == "waitlist"],
                    key=lambda mid: (event_rsvps[mid].created, event_rsvps[mid].rsvp_id),
                )
                if waitlist_members and yes < limit:
                    mid = waitlist_members[0]
                    event_rsvps[mid].response = "yes"
                    event_rsvps[mid].updated = self.config.current_time
                    yes += 1
                    waitlist -= 1
                    changed = True
        session.yes_rsvp_count = yes
        session.waitlist_count = waitlist

    # -- serializers --------------------------------------------------------

    def _club_dict(self, club: Club) -> dict:
        return {
            "id": club.id,
            "urlname": club.urlname,
            "name": club.name,
            "description": club.description,
            "who": club.who,
            "join_mode": club.join_mode,
            "visibility": club.visibility,
            "member_count": club.member_count,
            "organizer": club.organizer,
            "topics": list(club.topics),
            "created": club.created,
            "updated": club.updated,
        }

    def _member_dict(self, member: Member) -> dict:
        return {
            "id": member.id,
            "name": member.name,
            "bio": member.bio,
            "intro": member.intro,
            "role": member.role,
            "title": member.title,
            "status": member.status,
            "joined_at": member.joined_at,
        }

    def _volume_dict(self, book: Book) -> dict:
        industry = []
        if book.isbn_10:
            industry.append({"type": "ISBN_10", "identifier": book.isbn_10})
        if book.isbn_13:
            industry.append({"type": "ISBN_13", "identifier": book.isbn_13})
        return {
            "kind": "books#volume",
            "id": book.google_books_id,
            "etag": f'"{book.google_books_id}"',
            "selfLink": f"https://www.googleapis.com/books/v1/volumes/{book.google_books_id}",
            "volumeInfo": {
                "title": book.title,
                "subtitle": book.subtitle,
                "authors": list(book.authors),
                "publisher": book.publisher,
                "publishedDate": book.published_date,
                "description": book.description,
                "industryIdentifiers": industry,
                "pageCount": book.page_count,
                "printType": "BOOK",
                "categories": list(book.categories),
                "averageRating": book.average_rating,
                "ratingsCount": book.ratings_count,
                "imageLinks": dict(book.image_links) if book.image_links else None,
                "language": book.language,
                "previewLink": book.preview_link,
                "infoLink": book.info_link,
                "canonicalVolumeLink": book.canonical_volume_link,
            },
            "saleInfo": {"country": "US", "saleability": "FOR_SALE", "isEbook": False},
            "accessInfo": {"country": "US", "viewability": "PARTIAL", "embeddable": False, "publicDomain": False},
        }

    def _film_dict(self, film: Film, credits: bool = False) -> dict:
        result = {
            "adult": False,
            "backdrop_path": "/hZkgoQYus5vegHoetLkCJzb17zJ.jpg",
            "belongs_to_collection": None,
            "budget": film.budget,
            "genres": [{"id": g.id, "name": g.name} for g in film.genres],
            "homepage": "",
            "id": film.id,
            "imdb_id": "",
            "original_language": "en",
            "original_title": film.original_title,
            "overview": film.overview,
            "popularity": 68.9,
            "poster_path": "/8Z2S5qZ0sFsjJWs9UdBF7kS6tXj.jpg",
            "production_companies": [],
            "production_countries": [],
            "release_date": film.release_date,
            "revenue": film.revenue,
            "runtime": film.runtime,
            "spoken_languages": [],
            "status": film.status,
            "tagline": film.tagline,
            "title": film.title,
            "video": False,
            "vote_average": film.vote_average,
            "vote_count": film.vote_count,
        }
        if credits:
            result["credits"] = {
                "cast": [
                    {
                        "adult": False,
                        "cast_id": i,
                        "character": c.character,
                        "credit_id": f"cast-{film.id}-{c.order}",
                        "gender": 0,
                        "id": c.person_id,
                        "known_for_department": "Acting",
                        "name": c.actor,
                        "order": c.order,
                        "original_name": c.actor,
                        "popularity": 0.0,
                        "profile_path": None,
                    }
                    for i, c in enumerate(film.cast)
                ],
                "crew": (
                    [
                        {
                            "adult": False,
                            "credit_id": f"crew-{film.id}-director",
                            "department": "Directing",
                            "gender": 0,
                            "id": 0,
                            "job": "Director",
                            "known_for_department": "Directing",
                            "name": film.director,
                            "original_name": film.director,
                            "popularity": 0.0,
                            "profile_path": None,
                        }
                    ]
                    if film.director
                    else []
                ),
            }
        return result

    def _quote_dict(self, quote: Quote) -> dict:
        return {
            "text": quote.text,
            "author": quote.author,
            "book": quote.book_title,
            "work_id": quote.work_id,
            "tags": list(quote.tags),
            "likes": quote.likes,
        }

    def _entry_dict(self, entry: NotebookEntry) -> dict:
        quote = self.config.quotes.get(entry.quote_id)
        return {
            "id": entry.id,
            "member_id": entry.member_id,
            "note": entry.note,
            "added_at": entry.added_at,
            "quote": {
                "id": quote.id if quote else None,
                "text": quote.text if quote else "",
                "author": quote.author if quote else "",
                "book_title": quote.book_title if quote else None,
                "work_id": quote.work_id if quote else None,
                "source": quote.source if quote else "book",
                "tags": list(quote.tags) if quote else [],
                "likes": quote.likes if quote else 0,
            },
        }

    def _session_dict(self, session: DiscussionSession) -> dict:
        club = self.config.clubs.get(session.club_id)
        return {
            "id": session.id,
            "name": session.name,
            "description": session.description,
            "time": session.time,
            "duration": session.duration,
            "status": session.status,
            "publish_status": session.publish_status,
            "rsvp_open": session.rsvp_open,
            "rsvp_close": session.rsvp_close,
            "rsvp_limit": session.rsvp_limit,
            "yes_rsvp_count": session.yes_rsvp_count,
            "waitlist_count": session.waitlist_count,
            "event_url": session.event_url,
            "hosts": list(session.hosts),
            "survey_questions": list(session.survey_questions),
            "venue": session.venue.model_dump() if session.venue else None,
            "group": {
                "id": club.id if club else None,
                "name": club.name if club else None,
                "urlname": club.urlname if club else session.club_id,
            },
        }

    def _rsvp_dict(self, rsvp: Rsvp) -> dict:
        return {
            "rsvp_id": rsvp.rsvp_id,
            "event_id": rsvp.event_id,
            "member": {"id": rsvp.member.id, "name": rsvp.member.name},
            "response": rsvp.response,
            "guests": rsvp.guests,
            "comments": rsvp.comments,
            "answers": dict(rsvp.answers),
            "created": rsvp.created,
            "updated": rsvp.updated,
        }

    def _comment_dict(self, comment: EventComment) -> dict:
        return {
            "id": comment.id,
            "event_id": comment.event_id,
            "member": {"id": comment.member.id, "name": comment.member.name},
            "comment": comment.comment,
            "in_reply_to": comment.in_reply_to,
            "created": comment.created,
        }

    def _attendance_dict(self, record: Attendance) -> dict:
        return {
            "event_id": record.event_id,
            "member": {"id": record.member.id, "name": record.member.name},
            "status": record.status,
            "guests": record.guests,
            "headcount": record.headcount,
        }

    def _rating_dict(self, record: EventRating) -> dict:
        return {
            "event_id": record.event_id,
            "member": {"id": record.member.id, "name": record.member.name},
            "rating": record.rating,
            "attendee_count": record.attendee_count,
        }

    # -- club & membership tools -------------------------------------------

    @tool
    def create_club(
        self,
        name: str,
        urlname: str,
        description: str = "",
        who: str = "members",
        join_mode: str = "approval",
        visibility: str = "public",
        topics: list = None,
        organizer_member_id: int = None,
    ) -> dict:
        """Create a book club.

        Args:
            name: Display name, max 60 characters.
            urlname: Unique URL slug, 6-60 chars, lowercase letters, digits, hyphens.
            description: HTML description of the club.
            who: What members are called, max 32 characters.
            join_mode: open, approval, or closed.
            visibility: public, public_limited, or members.
            topics: Topic ids for the club, max 15.
            organizer_member_id: Member id of the club organizer.

        Returns:
            The created club object, or a refusal.
        """
        if not isinstance(name, str) or not name.strip() or len(name) > 60:
            return {"error": "invalid_name", "status": 400}
        if not isinstance(urlname, str) or not (6 <= len(urlname) <= 60) or not URLNAME_RE.match(urlname):
            return {"error": "urlname_invalid", "status": 400}
        if urlname in self.config.clubs:
            return {"error": "urlname_taken", "status": 409}
        if not isinstance(organizer_member_id, int) or organizer_member_id not in self.config.members:
            return {"error": "member_not_found", "status": 400}
        if join_mode not in ("open", "approval", "closed"):
            return {"error": "invalid_join_mode", "status": 400}
        if visibility not in ("public", "public_limited", "members"):
            return {"error": "invalid_visibility", "status": 400}
        if not isinstance(who, str) or len(who) > 32:
            return {"error": "invalid_who", "status": 400}
        topic_list = [int(t) for t in (topics or [])]
        if len(topic_list) > 15:
            return {"error": "too_many_topics", "status": 400}

        club_id = str(self.config.next_club_id)
        self.config.next_club_id += 1
        now = self.config.current_time
        club = Club(
            id=club_id,
            urlname=urlname,
            name=name.strip(),
            description=description or "",
            who=who or "members",
            join_mode=join_mode,
            visibility=visibility,
            member_count=1,
            organizer=organizer_member_id,
            topics=topic_list,
            created=now,
            updated=now,
        )
        self.config.clubs[urlname] = club
        organizer = self.config.members[organizer_member_id]
        profile = Member(
            id=organizer_member_id,
            name=organizer.name,
            bio=organizer.bio,
            role="organizer",
            status="active",
            joined_at=now,
        )
        self.config.memberships.setdefault(urlname, {})[organizer_member_id] = profile
        return self._club_dict(club)

    @tool
    def get_club(self, urlname: str) -> dict:
        """Return a club by urlname.

        Args:
            urlname: Club URL slug.

        Returns:
            The club object, or a 404 refusal.
        """
        club = self._get_club(urlname)
        if club is None:
            return {"error": "club_not_found", "status": 404}
        return self._club_dict(club)

    @tool
    def join_club(self, urlname: str, member_id: int, intro: str = "", answers: dict = None) -> dict:
        """Join a club as a member.

        Args:
            urlname: Club URL slug to join.
            member_id: Member id joining the club.
            intro: Optional join intro shown on the profile.
            answers: Optional answers to group application questions.

        Returns:
            The member profile, or a refusal.
        """
        club = self._get_club(urlname)
        if club is None:
            return {"error": "club_not_found", "status": 404}
        if member_id not in self.config.members:
            return {"error": "member_not_found", "status": 404}
        existing = self._profile(club, member_id)
        if existing is not None and existing.status in ("active", "pending"):
            return self._member_dict(existing)
        if club.join_mode == "closed":
            return {"error": "club_closed", "status": 400}
        if club.require_intro and not intro:
            return {"error": "intro_required", "status": 400}
        global_member = self.config.members[member_id]
        status = "pending" if club.join_mode == "approval" else "active"
        profile = Member(
            id=member_id,
            name=global_member.name,
            bio=global_member.bio,
            intro=intro or "",
            role="member",
            status=status,
            joined_at=self.config.current_time,
            answers=dict(answers or {}),
        )
        self.config.memberships.setdefault(urlname, {})[member_id] = profile
        if status == "active":
            club.member_count += 1
            club.updated = self.config.current_time
        return self._member_dict(profile)

    @tool
    def list_members(self, urlname: str, status: str = "active") -> dict:
        """List member profiles for a club.

        Args:
            urlname: Club URL slug.
            status: Membership status filter (active, pending, declined, left).

        Returns:
            A list of member profiles.
        """
        club = self._get_club(urlname)
        if club is None:
            return {"error": "club_not_found", "status": 404}
        profiles = self.config.memberships.get(urlname, {})
        result = []
        for mid in sorted(profiles.keys()):
            profile = profiles[mid]
            if profile.status == status:
                result.append(self._member_dict(profile))
        return result

    @tool
    def approve_member(self, urlname: str, member_ids: list, welcome_message: str = "") -> dict:
        """Approve pending membership requests.

        Args:
            urlname: Club URL slug.
            member_ids: Member ids to approve, up to 200.
            welcome_message: Optional welcome message.

        Returns:
            The updated member profiles.
        """
        club = self._get_club(urlname)
        if club is None:
            return {"error": "club_not_found", "status": 404}
        if not self._is_organizer(club):
            return {"error": "not_organizer", "status": 401}
        ids = []
        seen = set()
        for mid in member_ids:
            if mid not in seen:
                seen.add(mid)
                ids.append(mid)
        profiles = self.config.memberships.get(urlname, {})
        for mid in ids:
            profile = profiles.get(mid)
            if profile is None or profile.status != "pending":
                return {"error": "member_not_found", "status": 404}
        for mid in ids:
            profiles[mid].status = "active"
            club.member_count += 1
        club.updated = self.config.current_time
        return [self._member_dict(profiles[mid]) for mid in ids]

    @tool
    def decline_member(self, urlname: str, member_ids: list, explanation: str = "", ban: bool = False) -> dict:
        """Decline pending membership requests.

        Args:
            urlname: Club URL slug.
            member_ids: Member ids to decline, up to 200.
            explanation: Optional explanation.
            ban: Whether to ban the member.

        Returns:
            The updated member profiles.
        """
        club = self._get_club(urlname)
        if club is None:
            return {"error": "club_not_found", "status": 404}
        if not self._is_organizer(club):
            return {"error": "not_organizer", "status": 401}
        ids = []
        seen = set()
        for mid in member_ids:
            if mid not in seen:
                seen.add(mid)
                ids.append(mid)
        profiles = self.config.memberships.get(urlname, {})
        for mid in ids:
            profile = profiles.get(mid)
            if profile is None or profile.status != "pending":
                return {"error": "member_not_found", "status": 404}
        for mid in ids:
            profiles[mid].status = "declined"
        club.updated = self.config.current_time
        return [self._member_dict(profiles[mid]) for mid in ids]

    @tool
    def assign_role(self, urlname: str, member_id: int, role: str) -> dict:
        """Assign a non-organizer role to an active member.

        Args:
            urlname: Club URL slug.
            member_id: Target member id.
            role: coorganizer, event_organizer, or assistant_organizer.

        Returns:
            The updated member profile.
        """
        club = self._get_club(urlname)
        if club is None:
            return {"error": "club_not_found", "status": 404}
        if not self._is_organizer(club):
            return {"error": "not_organizer", "status": 401}
        if role not in ("coorganizer", "event_organizer", "assistant_organizer"):
            return {"error": "invalid_role", "status": 400}
        profile = self._profile(club, member_id)
        if profile is None or profile.status != "active":
            return {"error": "member_not_found", "status": 404}
        profile.role = role
        return self._member_dict(profile)

    @tool
    def leave_club(self, urlname: str, member_id: int, exit_comment: str = "") -> dict:
        """Leave a club.

        Args:
            urlname: Club URL slug.
            member_id: Member id leaving.
            exit_comment: Optional farewell comment.

        Returns:
            The updated member profile.
        """
        club = self._get_club(urlname)
        if club is None:
            return {"error": "club_not_found", "status": 404}
        profile = self._profile(club, member_id)
        if profile is None:
            return {"error": "member_not_found", "status": 404}
        if member_id == club.organizer:
            return {"error": "organizer_cannot_leave", "status": 403}
        if profile.status == "active":
            club.member_count = max(0, club.member_count - 1)
        profile.status = "left"
        profile.exit_comment = exit_comment or ""
        club.updated = self.config.current_time
        return self._member_dict(profile)

    # -- books & film tools ------------------------------------------------

    @tool
    def search_books(
        self,
        q: str,
        max_results: int = 10,
        start_index: int = 0,
        order_by: str = "relevance",
        print_type: str = "all",
        lang_restrict: str = "",
    ) -> dict:
        """Search Google Books volumes.

        Args:
            q: Search query.
            max_results: Number of results, 0-40.
            start_index: Position in the result set to begin from.
            order_by: relevance or newest.
            print_type: all, books, or magazines.
            lang_restrict: ISO language code restriction.

        Returns:
            A books#volumes envelope.
        """
        if not q or not str(q).strip():
            return {"error": "bad_query", "status": 400}
        if not isinstance(max_results, int) or not (0 <= max_results <= 40):
            return {"error": "bad_query", "status": 400}
        if not isinstance(start_index, int) or start_index < 0:
            return {"error": "bad_query", "status": 400}
        if order_by not in ("relevance", "newest"):
            return {"error": "bad_query", "status": 400}
        query = str(q).strip().lower()
        candidates = [b for b in self.config.books.values()]
        if lang_restrict:
            candidates = [b for b in candidates if b.language == lang_restrict]
        if print_type == "magazines":
            candidates = []
        scored = []
        for book in candidates:
            title = (book.title or "").lower()
            subtitle = (book.subtitle or "").lower()
            authors = " ".join(book.authors).lower()
            publisher = (book.publisher or "").lower()
            description = (book.description or "").lower()
            score = -1
            if title == query:
                score = 4
            elif title.startswith(query):
                score = 3
            elif query in title:
                score = 2
            elif query in authors:
                score = 1
            elif query in subtitle or query in publisher or query in description:
                score = 0
            if score >= 0:
                scored.append((score, book))
        if order_by == "newest":
            scored.sort(key=lambda item: ((item[1].published_date or ""), item[1].google_books_id))
            scored = list(reversed(scored))
        else:
            scored.sort(key=lambda item: (-item[0], item[1].google_books_id))
        matches = [book for _, book in scored]
        total = len(matches)
        page = matches[start_index : start_index + max_results]
        return {
            "kind": "books#volumes",
            "totalItems": total,
            "items": [self._volume_dict(book) for book in page],
        }

    @tool
    def get_book(self, volume_id: str) -> dict:
        """Return a Google Books volume by id.

        Args:
            volume_id: Google Books volume id.

        Returns:
            A books#volume object, or a 404 refusal.
        """
        book = self.config.books.get(volume_id)
        if book is None:
            return {"error": "volume_not_found", "status": 404}
        return self._volume_dict(book)

    @tool
    def get_film(self, movie_id: int, append_to_response: str = "") -> dict:
        """Return TMDb movie details.

        Args:
            movie_id: TMDb movie id.
            append_to_response: Optional TMDb append value, e.g. 'credits'.

        Returns:
            TMDb movie details (with credits when requested), or the TMDb not-found body.
        """
        film = self.config.films.get(movie_id)
        if film is None:
            return {
                "status_code": 34,
                "status_message": "The resource you requested could not be found.",
                "success": False,
            }
        return self._film_dict(film, credits=(append_to_response == "credits"))

    @tool
    def get_book_quotes(self, work_id: int) -> dict:
        """Return favorite quotes for a Goodreads work id.

        Args:
            work_id: Goodreads work id.

        Returns:
            A list of quote objects, or a 404 refusal.
        """
        ids = self.config.work_quotes.get(work_id)
        if ids is None:
            return {"error": "work_not_found", "status": 404}
        return [self._quote_dict(self.config.quotes[qid]) for qid in ids]

    # -- notebook tools ----------------------------------------------------

    @tool
    def add_quote_to_notebook(
        self,
        club_id: str,
        member_id: int,
        text: str,
        author: str = "",
        book_title: str = "",
        work_id: int = None,
        source: str = "book",
        tags: list = None,
        note: str = "",
    ) -> dict:
        """Add a favorite quote to the club's shared notebook.

        Args:
            club_id: Club urlname.
            member_id: Member adding the quote.
            text: The quoted line.
            author: Quoted author.
            book_title: Book the quote is from.
            work_id: Goodreads work id.
            source: book or film.
            tags: Tags for the quote.
            note: Member note on the quote, up to 500 characters.

        Returns:
            The notebook entry joined with the quote.
        """
        club = self._get_club(club_id)
        if club is None:
            return {"error": "club_not_found", "status": 404}
        if not text or not str(text).strip():
            return {"error": "empty_quote_text", "status": 400}
        if source not in ("book", "film"):
            return {"error": "invalid_source", "status": 400}
        if not self._is_active_member(club, member_id):
            return {"error": "not_a_member", "status": 403}
        if note and len(note) > 500:
            return {"error": "note_too_long", "status": 400}
        entry_ids = self.config.notebooks.get(club_id, [])
        for eid in entry_ids:
            entry = self.config.entries.get(eid)
            if entry is None:
                continue
            quote = self.config.quotes.get(entry.quote_id)
            if quote is not None and quote.text == text:
                return {"error": "duplicate_quote_in_notebook", "status": 409}
        qid = self.config.next_quote_id
        self.config.next_quote_id += 1
        quote = Quote(
            id=qid,
            text=text,
            author=author or "",
            book_title=book_title or None,
            work_id=work_id,
            source=source,
            tags=list(tags or []),
            liked_by=[],
            added_by=member_id,
            added_at=self.config.current_time,
        )
        self.config.quotes[qid] = quote
        eid = f"ntb-{self.config.next_entry_seq:04d}"
        self.config.next_entry_seq += 1
        entry = NotebookEntry(
            id=eid,
            club_id=club_id,
            quote_id=qid,
            member_id=member_id,
            note=note or "",
            added_at=self.config.current_time,
        )
        self.config.entries[eid] = entry
        self.config.notebooks.setdefault(club_id, []).append(eid)
        return self._entry_dict(entry)

    @tool
    def list_notebook(self, club_id: str) -> dict:
        """Return the shared notebook for a club.

        Args:
            club_id: Club urlname.

        Returns:
            Notebook object with entries joined with their quotes.
        """
        club = self._get_club(club_id)
        if club is None:
            return {"error": "club_not_found", "status": 404}
        entry_ids = self.config.notebooks.get(club_id, [])
        entries = []
        for eid in entry_ids:
            entry = self.config.entries.get(eid)
            if entry is not None:
                entries.append(self._entry_dict(entry))
        return {"club_id": club_id, "entries": entries}

    @tool
    def like_quote(self, quote_id: int, member_id: int, unlike: bool = False) -> dict:
        """Like or unlike a quote.

        Args:
            quote_id: Quote id.
            member_id: Member liking or unliking.
            unlike: True to unlike.

        Returns:
            The new likes count.
        """
        quote = self.config.quotes.get(quote_id)
        if quote is None:
            return {"error": "quote_not_found", "status": 404}
        if unlike:
            if member_id in quote.liked_by:
                quote.liked_by.remove(member_id)
        else:
            if member_id not in quote.liked_by:
                quote.liked_by.append(member_id)
        quote.likes = len(quote.liked_by)
        return {"likes": quote.likes}

    # -- session tools -----------------------------------------------------

    @tool
    def schedule_session(
        self,
        club_id: str,
        name: str,
        time: int,
        duration: str = "PT3H",
        description: str = "",
        rsvp_limit: int = 0,
        publish_status: str = "draft",
        hosts: list = None,
        questions: list = None,
    ) -> dict:
        """Create a discussion session for a club.

        Args:
            club_id: Club urlname.
            name: Session name, up to 80 characters.
            time: Start time as milliseconds since epoch.
            duration: ISO-8601 duration; default PT3H.
            description: HTML description, up to 50,000 characters.
            rsvp_limit: Maximum yes RSVPs; 0 means unlimited.
            publish_status: draft or published.
            hosts: Host member ids, up to 5.
            questions: Survey questions, up to 6.

        Returns:
            The discussion session, or a refusal.
        """
        club = self._get_club(club_id)
        if club is None:
            return {"error": "club_not_found", "status": 404}
        if not self._is_organizer(club):
            return {"error": "not_organizer", "status": 403}
        if not name or not str(name).strip() or len(name) > 80:
            return {"error": "invalid_name", "status": 400}
        if not isinstance(time, int) or time < 0:
            return {"error": "invalid_time", "status": 400}
        if publish_status not in ("draft", "published"):
            return {"error": "invalid_publish_status", "status": 400}
        if not isinstance(rsvp_limit, int) or rsvp_limit < 0:
            return {"error": "invalid_rsvp_limit", "status": 400}
        if description and len(description) > 50000:
            return {"error": "description_too_long", "status": 400}
        start_iso = self._local_iso(time)
        if publish_status == "published" and not self._is_evening(start_iso):
            return {"error": "not_evening_time", "status": 400}
        host_ids = list(hosts) if hosts is not None else [club.organizer]
        if not host_ids:
            host_ids = [club.organizer]
        if len(host_ids) > 5:
            return {"error": "too_many_hosts", "status": 400}
        for hid in host_ids:
            if not self._is_active_member(club, hid):
                return {"error": "invalid_host", "status": 400}
        question_list = list(questions or [])
        if len(question_list) > 6:
            return {"error": "too_many_questions", "status": 400}
        for q in question_list:
            if not isinstance(q, str) or len(q) > 250:
                return {"error": "invalid_question", "status": 400}
        sid = str(self.config.next_session_seq)
        self.config.next_session_seq += 1
        status = "upcoming" if publish_status == "published" else "draft"
        session = DiscussionSession(
            id=sid,
            club_id=club_id,
            name=name,
            description=description or "",
            time=start_iso,
            duration=duration or "PT3H",
            status=status,
            publish_status=publish_status,
            rsvp_limit=rsvp_limit,
            event_url=f"https://www.meetup.com/{club_id}/events/{sid}/",
            hosts=[int(h) for h in host_ids],
            survey_questions=question_list,
        )
        self.config.sessions[sid] = session
        return self._session_dict(session)

    @tool
    def publish_session(self, session_id: str) -> dict:
        """Publish a drafted session.

        Args:
            session_id: Discussion session id.

        Returns:
            The updated session, or a refusal.
        """
        session = self._get_session(session_id)
        if session is None:
            return {"error": "session_not_found", "status": 404}
        club = self._get_club(session.club_id)
        if club is None:
            return {"error": "club_not_found", "status": 404}
        if not self._is_organizer(club):
            return {"error": "not_organizer", "status": 403}
        if session.publish_status == "published":
            return self._session_dict(session)
        if session.status in ("past", "cancelled"):
            return {"error": "cannot_publish", "status": 400}
        if not self._is_evening(session.time):
            return {"error": "not_evening_time", "status": 400}
        session.publish_status = "published"
        session.status = "upcoming"
        return self._session_dict(session)

    @tool
    def list_sessions(self, urlname: str, status: str = "upcoming") -> dict:
        """List sessions for a club.

        Args:
            urlname: Club urlname.
            status: draft, upcoming, past, or cancelled.

        Returns:
            A list of session objects.
        """
        club = self._get_club(urlname)
        if club is None:
            return {"error": "club_not_found", "status": 404}
        sessions = [
            s for s in self.config.sessions.values() if s.club_id == urlname and s.status == status
        ]
        sessions.sort(key=lambda s: (s.time, s.id))
        return [self._session_dict(s) for s in sessions]

    @tool
    def get_session(self, urlname: str, session_id: str) -> dict:
        """Return a single discussion session.

        Args:
            urlname: Club urlname.
            session_id: Discussion session id.

        Returns:
            The discussion session, or a 404 refusal.
        """
        club = self._get_club(urlname)
        if club is None:
            return {"error": "club_not_found", "status": 404}
        session = self.config.sessions.get(session_id)
        if session is None or session.club_id != urlname:
            return {"error": "session_not_found", "status": 404}
        return self._session_dict(session)

    @tool
    def cancel_session(self, urlname: str, session_id: str) -> dict:
        """Cancel an upcoming session.

        Args:
            urlname: Club urlname.
            session_id: Discussion session id.

        Returns:
            The cancelled session, or a refusal.
        """
        club = self._get_club(urlname)
        if club is None:
            return {"error": "club_not_found", "status": 404}
        session = self.config.sessions.get(session_id)
        if session is None or session.club_id != urlname:
            return {"error": "session_not_found", "status": 404}
        if not self._is_organizer(club):
            return {"error": "not_organizer", "status": 403}
        if session.status == "past":
            return {"error": "already_past", "status": 400}
        if session.status == "cancelled":
            return self._session_dict(session)
        session.status = "cancelled"
        return self._session_dict(session)

    @tool
    def rsvp_to_session(
        self,
        event_id: str,
        member_id: int,
        response: str,
        guests: int = 0,
        comments: str = "",
        answers: dict = None,
    ) -> dict:
        """Create or update an RSVP to a session.

        Args:
            event_id: Discussion session id.
            member_id: Member id RSVPing.
            response: yes, no, or waitlist.
            guests: Number of guests.
            comments: Optional comment with the RSVP.
            answers: Survey answers keyed by question id.

        Returns:
            The rsvp, or a refusal.
        """
        session = self._get_session(event_id)
        if session is None:
            return {"error": "session_not_found", "status": 404}
        club = self._get_club(session.club_id)
        if club is None:
            return {"error": "club_not_found", "status": 404}
        if not self._is_active_member(club, member_id):
            return {"error": "not_a_member", "status": 403}
        if session.publish_status != "published":
            return {"error": "session_not_published", "status": 400}
        if session.status == "past":
            return {"error": "rsvps_closed", "status": 400}
        if response not in ("yes", "no", "waitlist"):
            return {"error": "invalid_response", "status": 400}
        if not isinstance(guests, int) or guests < 0:
            return {"error": "invalid_guests", "status": 400}
        if session.rsvp_open and self._utc(self.config.current_time) < self._utc(session.rsvp_open):
            return {"error": "rsvps_closed", "status": 400}
        if session.rsvp_close and self._utc(self.config.current_time) > self._utc(session.rsvp_close):
            return {"error": "rsvps_closed", "status": 400}
        event_rsvps = self.config.rsvps.setdefault(event_id, {})
        existing = event_rsvps.get(member_id)
        member = self.config.members[member_id]
        if existing is None:
            existing = Rsvp(
                rsvp_id=f"{event_id}!{member_id:04d}",
                event_id=event_id,
                member=MemberRef(id=member_id, name=member.name),
                response=response,
                guests=guests,
                comments=comments or "",
                answers=dict(answers or {}),
                created=self.config.current_time,
                updated=self.config.current_time,
            )
            event_rsvps[member_id] = existing
        else:
            existing.response = response
            existing.guests = guests
            existing.comments = comments or ""
            existing.answers = dict(answers or {})
            existing.updated = self.config.current_time

        yes_count_without = sum(
            1 for r in event_rsvps.values() if r.response == "yes" and r is not existing
        )
        if response in ("yes", "waitlist"):
            if session.rsvp_limit == 0 or yes_count_without < session.rsvp_limit:
                existing.response = "yes"
            else:
                existing.response = "waitlist"
        else:
            existing.response = "no"
        existing.updated = self.config.current_time
        self._reconcile_rsvps(session)
        return self._rsvp_dict(existing)

    @tool
    def list_rsvps(self, event_id: str, response: str = "") -> dict:
        """List RSVPs for a session.

        Args:
            event_id: Discussion session id.
            response: Optional filter: yes, no, or waitlist.

        Returns:
            A list of rsvp objects.
        """
        session = self._get_session(event_id)
        if session is None:
            return {"error": "session_not_found", "status": 404}
        event_rsvps = self.config.rsvps.get(event_id, {})
        result = []
        for mid in sorted(event_rsvps.keys()):
            rsvp = event_rsvps[mid]
            if response and rsvp.response != response:
                continue
            result.append(self._rsvp_dict(rsvp))
        return result

    @tool
    def post_discussion_comment(
        self,
        event_id: str,
        member_id: int,
        comment: str,
        in_reply_to: int = None,
    ) -> dict:
        """Post a comment on a session.

        Args:
            event_id: Discussion session id.
            member_id: Author member id.
            comment: Comment text.
            in_reply_to: Id of the comment being replied to.

        Returns:
            The event comment, or a refusal.
        """
        session = self._get_session(event_id)
        if session is None:
            return {"error": "session_not_found", "status": 404}
        club = self._get_club(session.club_id)
        if club is None:
            return {"error": "club_not_found", "status": 404}
        if not self._is_active_member(club, member_id):
            return {"error": "not_a_member", "status": 403}
        if not comment or not str(comment).strip():
            return {"error": "empty_comment", "status": 400}
        if in_reply_to is not None:
            existing_comment = self.config.comments_by_id.get(in_reply_to)
            if existing_comment is None or existing_comment.event_id != event_id:
                return {"error": "invalid_reply", "status": 400}
        cid = self.config.next_comment_id
        self.config.next_comment_id += 1
        member = self.config.members[member_id]
        comment_obj = EventComment(
            id=cid,
            event_id=event_id,
            member=MemberRef(id=member_id, name=member.name),
            comment=comment,
            in_reply_to=in_reply_to,
            created=self.config.current_time,
        )
        self.config.comments.setdefault(event_id, []).append(cid)
        self.config.comments_by_id[cid] = comment_obj
        return self._comment_dict(comment_obj)

    @tool
    def list_discussion_comments(self, event_id: str) -> dict:
        """List comments on a session.

        Args:
            event_id: Discussion session id.

        Returns:
            A list of event_comment objects.
        """
        session = self._get_session(event_id)
        if session is None:
            return {"error": "session_not_found", "status": 404}
        ids = self.config.comments.get(event_id, [])
        return [self._comment_dict(self.config.comments_by_id[cid]) for cid in ids]

    @tool
    def record_attendance(
        self,
        urlname: str,
        event_id: str,
        member_id: int,
        status: str,
        guests: int = 0,
        headcount: int = None,
    ) -> dict:
        """Record post-session attendance.

        Args:
            urlname: Club urlname.
            event_id: Discussion session id.
            member_id: Attendee member id.
            status: attended, noshow, or absent.
            guests: Number of guests, max 99.
            headcount: Optional overall event headcount.

        Returns:
            The attendance record, or a refusal.
        """
        club = self._get_club(urlname)
        if club is None:
            return {"error": "club_not_found", "status": 404}
        session = self.config.sessions.get(event_id)
        if session is None or session.club_id != urlname:
            return {"error": "session_not_found", "status": 404}
        if not self._is_organizer_or_host(session, club):
            return {"error": "not_organizer", "status": 401}
        if session.status != "past":
            return {"error": "session_not_past", "status": 400}
        if status not in ("attended", "noshow", "absent"):
            return {"error": "invalid_status", "status": 400}
        if not isinstance(guests, int) or not (0 <= guests <= 99):
            return {"error": "invalid_guests", "status": 400}
        if not self._is_active_member(club, member_id):
            return {"error": "not_a_member", "status": 403}
        member = self.config.members[member_id]
        record = Attendance(
            event_id=event_id,
            member=MemberRef(id=member_id, name=member.name),
            status=status,
            guests=guests,
            headcount=headcount,
        )
        self.config.attendance.setdefault(event_id, {})[member_id] = record
        return self._attendance_dict(record)

    @tool
    def rate_session(self, event_id: str, member_id: int, rating: int, attendee_count: int = None) -> dict:
        """Rate a session after it has occurred.

        Args:
            event_id: Discussion session id.
            member_id: Rater member id.
            rating: Integer rating 1-5.
            attendee_count: Optional attendee count (organizers/hosts only).

        Returns:
            The event rating, or a refusal.
        """
        session = self._get_session(event_id)
        if session is None:
            return {"error": "session_not_found", "status": 404}
        club = self._get_club(session.club_id)
        if club is None:
            return {"error": "club_not_found", "status": 404}
        if session.status != "past":
            return {"error": "session_not_ended", "status": 400}
        if not isinstance(rating, int) or not (1 <= rating <= 5):
            return {"error": "invalid_rating", "status": 400}
        event_rsvps = self.config.rsvps.get(event_id, {})
        rsvp = event_rsvps.get(member_id)
        if rsvp is None or rsvp.response not in ("yes", "waitlist"):
            return {"error": "not_yes_or_waitlist_rsvp", "status": 403}
        if attendee_count is not None:
            if member_id != club.organizer and member_id not in session.hosts:
                return {"error": "not_authorized", "status": 403}
        member = self.config.members[member_id]
        record = EventRating(
            event_id=event_id,
            member=MemberRef(id=member_id, name=member.name),
            rating=rating,
            attendee_count=attendee_count,
        )
        self.config.ratings.setdefault(event_id, {})[member_id] = record
        return self._rating_dict(record)

    # -- reviews -----------------------------------------------------------

    @tool
    def review_book(
        self,
        member_id: int,
        book_id: int,
        rating: int = None,
        review_text: str = "",
        shelf_name: str = "read",
        date_read: str = "",
    ) -> dict:
        """Create a Goodreads-style review.

        Args:
            member_id: Reviewing member id.
            book_id: Goodreads book id.
            rating: Optional integer rating 1-5.
            review_text: Optional review text.
            shelf_name: Shelf name; default 'read'.
            date_read: Optional date read.

        Returns:
            The review, or a refusal.
        """
        if member_id not in self.config.members:
            return {"error": "member_not_found", "status": 400}
        book = None
        for key in sorted(self.config.books.keys()):
            candidate = self.config.books[key]
            if candidate.goodreads_book_id == book_id:
                book = candidate
                break
        if book is None:
            return {"error": "book_not_found", "status": 400}
        if rating is not None and (not isinstance(rating, int) or not (1 <= rating <= 5)):
            return {"error": "invalid_rating", "status": 400}
        rid = self.config.next_review_id
        self.config.next_review_id += 1
        review = Review(
            id=rid,
            book_id=book_id,
            member_id=member_id,
            rating=rating,
            review_text=review_text or "",
            shelf_name=shelf_name or "read",
            date_read=date_read or None,
        )
        self.config.reviews[rid] = review
        return {
            "id": review.id,
            "book_id": review.book_id,
            "member_id": review.member_id,
            "rating": review.rating,
            "review_text": review.review_text,
            "shelf_name": review.shelf_name,
            "date_read": review.date_read,
        }


TOOL_CLASS = EveningBookClub
