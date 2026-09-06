"""AIC Field Notes — mobile field notebook for the Art Institute of Chicago.

A faithful read-only reproduction of the AIC public API (artworks, exhibitions,
galleries, tours, tour stops, mobile sounds) plus an app layer for structured
Notes, Photos, and ordered Itineraries.
"""
import math
import re
from typing import Dict, List, Optional, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Shared AIC API envelope constants
# ---------------------------------------------------------------------------
LICENSE_TEXT = (
    "The `description` field in this response is licensed under a Creative Commons "
    "Attribution 4.0 Generic License (CC-By) and the Terms and Conditions of artic.edu. "
    "All other data in this response is licensed under a Creative Commons Zero (CC0) "
    "1.0 designation and the Terms and Conditions of artic.edu."
)
LICENSE_LINKS = [
    "https://creativecommons.org/publicdomain/zero/1.0/",
    "https://www.artic.edu/terms",
]
VERSION = "1.14"
INFO = {
    "license_text": LICENSE_TEXT,
    "license_links": LICENSE_LINKS,
    "version": VERSION,
}
CONFIG = {
    "iiif_url": "https://www-test.artic.edu/iiif/2",
    "website_url": "https://www-test.artic.edu",
}
LQIP = "data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///ywAAAAAAQABAAACAUwAOw=="

INTERACTION_TYPES = {
    "journeymaker",
    "touchscreen_kiosk",
    "audio_stop",
    "hands_on",
    "guided_looking",
    "looking",
    "other",
}
JOURNEYMAKER_STORYLINES = {
    "superheroes",
    "time_travelers",
    "strange_and_wild_creatures",
}
EXHIBITION_STATUSES = {"opening soon", "currently on view", "closing soon", "closed"}
TARGET_TYPES = {"artwork", "exhibition", "gallery", "tour", "interactive_station"}


# ---------------------------------------------------------------------------
# Database Schema
# ---------------------------------------------------------------------------
class Thumbnail(BaseModel):
    """Search-result thumbnail object."""
    lqip: str = Field(default="", description="Base64 data URL for a low-quality image placeholder.")
    width: int = Field(default=0, ge=0, description="Thumbnail pixel width.")
    height: int = Field(default=0, ge=0, description="Thumbnail pixel height.")
    alt_text: str = Field(default="", description="Accessibility alt text.")


class SuggestAutocompleteContexts(BaseModel):
    """Contexts payload for an autocomplete suggestion."""
    groupings: List[str] = Field(default_factory=list, description="Grouping labels for the suggestion.")


class SuggestAutocompleteAll(BaseModel):
    """Autocomplete payload with input terms and contexts."""
    input: List[str] = Field(default_factory=list, description="Autocomplete input terms.")
    contexts: SuggestAutocompleteContexts = Field(default_factory=SuggestAutocompleteContexts, description="Context groupings.")


class Artwork(BaseModel):
    """A read-only artwork record reproduced from the AIC public API."""
    id: int = Field(..., ge=0, description="Collections-management artwork id.")
    api_model: str = Field(default="artworks", description="Resource model name; always 'artworks'.")
    api_link: str = Field(default="", description="Absolute API URL for this artwork.")
    title: str = Field(..., description="Artwork title.")
    alt_titles: Optional[List[str]] = Field(default=None, description="Alternative titles; null when none.")
    artist_display: Optional[str] = Field(default=None, description="Artist display line incl. nationality/lifespan.")
    artist_title: Optional[str] = Field(default=None, description="Artist name; null when unknown.")
    artist_id: Optional[int] = Field(default=None, ge=0, description="Artist collections id; null when unknown.")
    date_display: Optional[str] = Field(default=None, description="Display date string; null when unknown.")
    date_start: Optional[int] = Field(default=None, description="Parsed start year; null when unknown.")
    date_end: Optional[int] = Field(default=None, description="Parsed end year; null when unknown.")
    medium_display: Optional[str] = Field(default=None, description="Medium display string; null when unknown.")
    dimensions: Optional[str] = Field(default=None, description="Dimensions display string; null when unknown.")
    main_reference_number: Optional[str] = Field(default=None, description="Accession number; null when unknown.")
    department_title: Optional[str] = Field(default=None, description="Department display title; null when unknown.")
    classification_titles: List[str] = Field(default_factory=list, description="Classification titles; defaults to [].")
    artwork_type_title: Optional[str] = Field(default=None, description="Artwork type display title; null when unknown.")
    is_public_domain: bool = Field(default=False, description="Whether the artwork is in the public domain.")
    is_on_view: bool = Field(default=False, description="Whether the artwork is currently on view.")
    gallery_id: Optional[int] = Field(default=None, ge=0, description="Id of the gallery housing the artwork.")
    gallery_title: Optional[str] = Field(default=None, description="Title of that gallery; null when not on view.")
    image_id: Optional[str] = Field(default=None, description="IIIF image identifier.")
    alt_image_ids: List[str] = Field(default_factory=list, description="Additional IIIF image identifiers.")
    thumbnail: Optional[Thumbnail] = Field(default=None, description="Search-result thumbnail; null in detail responses.")
    timestamp: str = Field(default="2026-02-26T00:32:58-06:00", description="ISO-8601 timestamp with offset.")
    is_boosted: bool = Field(default=False, description="Whether the record is boosted in search.")


class Exhibition(BaseModel):
    """A read-only exhibition record reproduced from the AIC public API."""
    id: int = Field(..., ge=0, description="Exhibition id.")
    api_model: str = Field(default="exhibitions", description="Resource model name; always 'exhibitions'.")
    api_link: str = Field(default="", description="Absolute API URL for this exhibition.")
    title: str = Field(..., description="Exhibition title.")
    is_featured: bool = Field(default=False, description="Whether the exhibition is featured.")
    position: int = Field(default=-1, description="Sort position, often -1.")
    short_description: Optional[str] = Field(default=None, description="Short description; null when none.")
    description: Optional[str] = Field(default=None, description="Full description; null when none.")
    status: str = Field(..., description="One of opening soon, currently on view, closing soon, closed.")
    gallery_id: Optional[int] = Field(default=None, ge=0, description="Id of the hosting gallery.")
    gallery_title: Optional[str] = Field(default=None, description="Title of the hosting gallery.")
    department_title: Optional[str] = Field(default=None, description="Department display title; null when unknown.")
    start_at: Optional[str] = Field(default=None, description="ISO-8601 opening time; null when unknown.")
    end_at: Optional[str] = Field(default=None, description="ISO-8601 closing time; null when unknown.")
    aic_start_at: Optional[str] = Field(default=None, description="ISO-8601 opening time in AIC data.")
    aic_end_at: Optional[str] = Field(default=None, description="ISO-8601 closing time in AIC data.")
    image_id: Optional[str] = Field(default=None, description="IIIF image identifier; null when none.")
    alt_image_ids: List[str] = Field(default_factory=list, description="Additional IIIF image identifiers.")
    image_url: Optional[str] = Field(default=None, description="Resolved image URL; null when none.")
    timestamp: str = Field(default="2026-02-26T00:32:58-06:00", description="ISO-8601 timestamp with offset.")
    is_boosted: bool = Field(default=False, description="Whether the record is boosted in search.")


class Gallery(BaseModel):
    """A read-only gallery record reproduced from the AIC public API."""
    id: int = Field(..., ge=0, description="Gallery id.")
    api_model: str = Field(default="galleries", description="Resource model name; always 'galleries'.")
    api_link: str = Field(default="", description="Absolute API URL for this gallery.")
    title: str = Field(..., description="Gallery title, e.g. Gallery 184.")
    gallery_id: int = Field(..., ge=0, description="Alias id field for the gallery.")
    number: Optional[str] = Field(default=None, description="Gallery number when present; null otherwise.")
    floor: Optional[Union[int, str]] = Field(default=None, description="Floor the gallery is on; integer or the string LL.")
    location: Optional[str] = Field(default=None, description="Location string in lat, lng format.")
    latitude: Optional[float] = Field(default=None, description="Latitude coordinate.")
    longitude: Optional[float] = Field(default=None, description="Longitude coordinate.")
    department_title: Optional[str] = Field(default=None, description="Department display title; null when unknown.")
    site_id: Optional[int] = Field(default=None, ge=0, description="Site id; null when unknown.")
    is_closed: bool = Field(default=False, description="Whether the gallery is closed.")
    timestamp: str = Field(default="2026-02-26T00:32:58-06:00", description="ISO-8601 timestamp with offset.")


class Tour(BaseModel):
    """A read-only audio tour reproduced from the AIC public API."""
    id: int = Field(..., ge=0, description="Tour id.")
    api_model: str = Field(default="tours", description="Resource model name; always 'tours'.")
    api_link: str = Field(default="", description="Absolute API URL for this tour.")
    title: str = Field(..., description="Tour title.")
    image: Optional[str] = Field(default=None, description="Tour image URL.")
    description: Optional[str] = Field(default=None, description="HTML description.")
    intro: Optional[str] = Field(default=None, description="HTML introductory text.")
    intro_transcript: Optional[str] = Field(default=None, description="HTML transcript of the introduction.")
    weight: Optional[int] = Field(default=None, description="Sort weight; null when unset.")
    intro_link: Optional[str] = Field(default=None, description="Optional intro link; null when unset.")
    artwork_titles: List[str] = Field(default_factory=list, description="Artwork titles covered by the tour.")
    artist_titles: List[str] = Field(default_factory=list, description="Artist titles covered by the tour.")
    suggest_autocomplete_boosted: Optional[str] = Field(default=None, description="Autocomplete suggestion title.")
    suggest_autocomplete_all: Optional[SuggestAutocompleteAll] = Field(default=None, description="Autocomplete payload.")
    source_updated_at: Optional[str] = Field(default=None, description="Source update timestamp; null when unset.")
    updated_at: str = Field(default="2024-11-21T23:05:43-06:00", description="Update timestamp.")
    timestamp: str = Field(default="2025-02-16T02:21:11-06:00", description="ISO-8601 timestamp with offset.")


class TourStop(BaseModel):
    """A read-only tour stop; its object_selector_number powers the Look It Up keypad."""
    id: int = Field(..., ge=0, description="Tour stop id.")
    api_model: str = Field(default="tour-stop", description="Resource model name; always 'tour-stop'.")
    api_link: str = Field(default="", description="Absolute API URL for this tour stop.")
    title: str = Field(..., description="Tour stop title.")
    tour_id: int = Field(..., ge=0, description="Id of the owning tour.")
    tour_title: str = Field(..., description="Title of the owning tour.")
    artwork_id: Optional[int] = Field(default=None, ge=0, description="Id of the artwork at this stop; null when none.")
    artwork_title: Optional[str] = Field(default=None, description="Title of the artwork at this stop; null when none.")
    object_selector_number: str = Field(..., description="3-digit label number printed on the wall.")
    sort: int = Field(default=0, ge=0, description="Order of the stop within the tour.")
    audio: int = Field(..., ge=0, description="MobileSound id for the stop audio.")
    audio_bumper: int = Field(..., ge=0, description="MobileSound id for the audio bumper.")
    weight: Optional[int] = Field(default=None, description="Sort weight; null when unset.")
    transcript: Optional[str] = Field(default=None, description="Transcript text; null when none.")


class MobileSoundTranslation(BaseModel):
    """A translated audio commentary unit."""
    language: str = Field(..., description="Language code, e.g. 'es'.")
    title: str = Field(..., description="Translated title.")
    audio_file_url: str = Field(..., description="URL of the translated audio file.")
    audio_transcript: str = Field(..., description="Translated transcript text.")


class MobileSound(BaseModel):
    """A read-only audio commentary unit attached to tour stops."""
    id: int = Field(..., ge=0, description="MobileSound id.")
    api_model: str = Field(default="mobile-sounds", description="Resource model name; always 'mobile-sounds'.")
    api_link: str = Field(default="", description="Absolute API URL for this sound.")
    title: str = Field(..., description="Sound title.")
    audio_file_url: str = Field(..., description="URL of the audio file.")
    audio_transcript: str = Field(..., description="Transcript text for the audio.")
    image_url: Optional[str] = Field(default=None, description="Optional image URL; null when none.")
    translations: List[MobileSoundTranslation] = Field(default_factory=list, description="Translations; defaults to [].")


class InteractiveStation(BaseModel):
    """A seeded interactive station keyed by a stable identifier."""
    key: str = Field(..., description="Stable station key, e.g. journeymaker.")
    name: str = Field(..., description="Display name of the station.")
    location: str = Field(..., description="Physical location in the museum.")
    station_type: str = Field(..., description="Station type, e.g. touch_table, audio.")
    description: str = Field(..., description="Description of the interactive experience.")


class Note(BaseModel):
    """A structured field note documenting an in-person encounter."""
    id: str = Field(..., description="UUID identifying the note.")
    title: str = Field(..., description="Short required title.")
    status: str = Field(default="draft", description="draft or final.")
    created_at: str = Field(..., description="ISO-8601 creation time.")
    updated_at: str = Field(..., description="ISO-8601 last update time.")
    observed_at: str = Field(..., description="ISO-8601 time of the encounter.")
    artwork_id: Optional[int] = Field(default=None, ge=0, description="Soft link to an Artwork id; null when unlinked.")
    artwork_title: Optional[str] = Field(default=None, description="Snapshot of the linked artwork title.")
    exhibition_id: Optional[int] = Field(default=None, ge=0, description="Soft link to an Exhibition id; null when unlinked.")
    exhibition_title: Optional[str] = Field(default=None, description="Snapshot of the linked exhibition title.")
    gallery_id: Optional[int] = Field(default=None, ge=0, description="Soft link to a Gallery id; null when unlinked.")
    gallery_title: Optional[str] = Field(default=None, description="Snapshot of the linked gallery title.")
    floor: Optional[Union[int, str]] = Field(default=None, description="Snapshot of the linked gallery floor.")
    interaction_type: str = Field(default="looking", description="One of the interaction type enum values.")
    journeymaker_storyline: Optional[str] = Field(default=None, description="One of the JourneyMaker storyline enum values.")
    engagement_rating: Optional[int] = Field(default=None, ge=1, le=5, description="1 to 5 rating; null when not rated.")
    family_friendly: Optional[bool] = Field(default=None, description="Whether the encounter is family friendly.")
    observations: str = Field(default="", description="Free-text observations.")
    questions: str = Field(default="", description="Open questions.")
    tags: List[str] = Field(default_factory=list, description="Lowercase normalized tags.")
    photo_count: int = Field(default=0, ge=0, description="Derived count of Photo records attached to the note.")


class Photo(BaseModel):
    """A captured image attached to a Note with EXIF-style metadata."""
    id: str = Field(..., description="UUID identifying the photo.")
    note_id: str = Field(..., description="UUID of the owning Note.")
    filename: str = Field(..., description="Generated filename for the capture.")
    mime_type: str = Field(..., description="MIME type, must start with image/.")
    width: int = Field(default=0, ge=0, description="Pixel width.")
    height: int = Field(default=0, ge=0, description="Pixel height.")
    size_bytes: int = Field(default=0, ge=0, description="File size in bytes.")
    captured_at: str = Field(..., description="ISO-8601 capture time.")
    latitude: Optional[float] = Field(default=None, description="Capture latitude; null when unavailable.")
    longitude: Optional[float] = Field(default=None, description="Capture longitude; null when unavailable.")
    orientation: Optional[str] = Field(default=None, description="Orientation label; null when unknown.")
    alt_text: str = Field(default="", description="Accessibility alt text.")
    image_data: Optional[str] = Field(default=None, description="Optional base64 data URL; null uses a placeholder.")
    created_at: str = Field(..., description="ISO-8601 record creation time.")


class Itinerary(BaseModel):
    """A planned museum visit with a required date and ordered stops."""
    id: str = Field(..., description="UUID identifying the itinerary.")
    title: str = Field(..., description="Required itinerary title.")
    visit_date: str = Field(..., description="Required visit date in YYYY-MM-DD.")
    notes: Optional[str] = Field(default=None, description="Optional planning notes; null when none.")
    created_at: str = Field(..., description="ISO-8601 creation time.")
    updated_at: str = Field(..., description="ISO-8601 last update time.")
    stop_count: int = Field(default=0, ge=0, description="Derived count of ItineraryStop records.")
    completed_stop_count: int = Field(default=0, ge=0, description="Derived count of stops visited or skipped.")


class ItineraryStop(BaseModel):
    """One ordered stop in an Itinerary referencing a museum resource or station."""
    id: str = Field(..., description="UUID identifying the stop.")
    itinerary_id: str = Field(..., description="UUID of the owning Itinerary.")
    position: int = Field(default=0, ge=0, description="0-based order in the itinerary.")
    target_type: str = Field(..., description="One of artwork, exhibition, gallery, tour, interactive_station.")
    target_id: Union[int, str] = Field(..., description="Museum resource id or stable interactive station key.")
    target_title: str = Field(..., description="Snapshot of the target title at creation.")
    planned_arrival_at: Optional[str] = Field(default=None, description="ISO-8601 planned arrival; null when unplanned.")
    duration_minutes: int = Field(default=45, ge=0, description="Planned duration in minutes.")
    status: str = Field(default="planned", description="planned, visited, or skipped.")
    visited_at: Optional[str] = Field(default=None, description="ISO-8601 visit time; set when status becomes visited.")
    note_id: Optional[str] = Field(default=None, description="UUID of the Note documenting the visit.")
    notes: Optional[str] = Field(default=None, description="Optional stop-level notes; null when none.")


# ---------------------------------------------------------------------------
# Seed data
# ---------------------------------------------------------------------------
def _artworks_seed() -> Dict[int, Artwork]:
    arts: Dict[int, Artwork] = {}

    def add(aw_id: int, title: str, **kw):
        arts[aw_id] = Artwork(
            id=aw_id,
            api_link=f"https://api.artic.edu/api/v1/artworks/{aw_id}",
            title=title,
            **kw,
        )

    add(27992, "A Sunday on La Grande Jatte — 1884",
        artist_display="Georges Seurat (French, 1859–1891)",
        artist_title="Georges Seurat",
        date_display="1884–86", date_start=1884, date_end=1886,
        medium_display="Oil on canvas",
        dimensions="207.6 × 308 cm (81.7 × 121.3 in.)",
        main_reference_number="1926.224",
        department_title="Painting and Sculpture of Europe",
        classification_titles=["painting"], artwork_type_title="Painting",
        is_public_domain=True, is_on_view=True,
        gallery_id=6001, gallery_title="Gallery 201",
        image_id="9a6b1c2d-3e4f-5a6b-7c8d-9e0f1a2b3c4d")
    add(28560, "The Bedroom",
        artist_display="Vincent van Gogh (Dutch, 1853–1890)",
        artist_title="Vincent van Gogh",
        date_display="1889", date_start=1889, date_end=1889,
        medium_display="Oil on canvas",
        dimensions="73.6 × 92.3 cm (29 × 36.3 in.)",
        main_reference_number="1926.200",
        department_title="Painting and Sculpture of Europe",
        classification_titles=["painting"], artwork_type_title="Painting",
        is_public_domain=True, is_on_view=True,
        gallery_id=6003, gallery_title="Gallery 240",
        image_id="1a2b3c4d-5e6f-7a8b-9c0d-1e2f3a4b5c6d")
    add(24645, "Under the Wave off Kanagawa (The Great Wave)",
        artist_display="Katsushika Hokusai (Japanese, 1760–1849)",
        artist_title="Katsushika Hokusai",
        date_display="c. 1830/36", date_start=1830, date_end=1836,
        medium_display="Color woodblock print",
        dimensions="25.7 × 37.9 cm (10 1/8 × 14 15/16 in.)",
        main_reference_number="1925.3058",
        department_title="Asian Art",
        classification_titles=["prints and drawings"], artwork_type_title="Print",
        is_public_domain=True, is_on_view=True,
        gallery_id=6003, gallery_title="Gallery 240",
        image_id="2b3c4d5e-6f7a-8b9c-0d1e-2f3a4b5c6d7e")
    add(16568, "Water Lilies",
        artist_display="Claude Monet (French, 1840–1926)",
        artist_title="Claude Monet",
        date_display="1906", date_start=1906, date_end=1906,
        medium_display="Oil on canvas",
        dimensions="89.9 × 94.1 cm (35 3/8 × 37 in.)",
        main_reference_number="1933.455",
        department_title="Painting and Sculpture of Europe",
        classification_titles=["painting"], artwork_type_title="Painting",
        is_public_domain=True, is_on_view=True,
        gallery_id=6001, gallery_title="Gallery 201",
        image_id="3c4d5e6f-7a8b-9c0d-1e2f-3a4b5c6d7e8f")
    add(16571, "Arrival of the Normandy Train, Gare Saint-Lazare",
        artist_display="Claude Monet (French, 1840–1926)",
        artist_title="Claude Monet",
        date_display="1877", date_start=1877, date_end=1877,
        medium_display="Oil on canvas",
        dimensions="59.6 × 80.2 cm (23 1/2 × 31 5/8 in.)",
        main_reference_number="1922.431",
        department_title="Painting and Sculpture of Europe",
        classification_titles=["painting"], artwork_type_title="Painting",
        is_public_domain=True, is_on_view=True,
        gallery_id=6001, gallery_title="Gallery 201",
        image_id="4d5e6f7a-8b9c-0d1e-2f3a-4b5c6d7e8f90")
    add(64818, "Stacks of Wheat (End of Summer)",
        artist_display="Claude Monet (French, 1840–1926)",
        artist_title="Claude Monet",
        date_display="1890/91", date_start=1890, date_end=1891,
        medium_display="Oil on canvas",
        dimensions="60 × 100 cm (23 5/8 × 39 3/8 in.)",
        main_reference_number="1933.1152",
        department_title="Painting and Sculpture of Europe",
        classification_titles=["painting"], artwork_type_title="Painting",
        is_public_domain=True, is_on_view=True,
        gallery_id=6001, gallery_title="Gallery 201",
        image_id="5e6f7a8b-9c0d-1e2f-3a4b-5c6d7e8f90a1")
    add(129884, "Starry Night and the Astronauts",
        artist_display="Alma Thomas (American, 1891–1978)",
        artist_title="Alma Thomas",
        date_display="1972", date_start=1972, date_end=1972,
        medium_display="Acrylic on canvas",
        dimensions="139.7 × 139.7 cm (55 × 55 in.)",
        main_reference_number=None,
        department_title="Modern Art",
        classification_titles=["painting"], artwork_type_title="Painting",
        is_public_domain=False, is_on_view=True,
        gallery_id=6006, gallery_title="Gallery 291",
        image_id="6f7a8b9c-0d1e-2f3a-4b5c-6d7e8f90a1b2")
    add(75644, "Coronation Stone of Motecuhzoma II (Stone of the Five Suns)",
        artist_display="Aztec",
        artist_title="Aztec",
        date_display="1503", date_start=1503, date_end=1503,
        medium_display="Stone",
        dimensions="117 × 95 cm (46 × 37.4 in.)",
        main_reference_number=None,
        department_title="Arts of the Americas",
        classification_titles=["sculpture"], artwork_type_title="Sculpture",
        is_public_domain=True, is_on_view=False,
        gallery_id=None, gallery_title=None,
        image_id="7a8b9c0d-1e2f-3a4b-5c6d-7e8f90a1b2c3")
    add(4, "Priest and Boy",
        artist_display="Lawrence Carmichael Earle (American, 1845–1921)",
        artist_title="Lawrence Carmichael Earle",
        date_display="n.d.",
        medium_display="Oil on canvas",
        main_reference_number="1880.1",
        department_title="Arts of the Americas",
        classification_titles=["painting"], artwork_type_title="Painting",
        is_public_domain=True, is_on_view=True,
        gallery_id=6005, gallery_title="Gallery 271",
        image_id="8b9c0d1e-2f3a-4b5c-6d7e-8f90a1b2c3d4")
    add(99652, "St. Joseph and Christ Child",
        artist_display=None, artist_title=None,
        date_display=None,
        medium_display=None,
        main_reference_number=None,
        department_title=None,
        classification_titles=[], artwork_type_title=None,
        is_public_domain=False, is_on_view=False,
        gallery_id=None, gallery_title=None,
        image_id=None)
    add(46875, "Profile of Mary Reynolds with Jewel",
        artist_display="Marcel Duchamp (American, born France, 1887–1968)",
        artist_title="Marcel Duchamp",
        date_display="1940", date_start=1940, date_end=1940,
        medium_display="Metalpoint on paper",
        main_reference_number=None,
        department_title="Modern Art",
        classification_titles=["drawings"], artwork_type_title="Drawing",
        is_public_domain=False, is_on_view=False,
        gallery_id=None, gallery_title=None,
        image_id=None)
    return arts


def _exhibitions_seed() -> Dict[int, Exhibition]:
    ex: Dict[int, Exhibition] = {}

    def add(ex_id: int, title: str, status: str, dept: Optional[str] = None,
            gallery_id: Optional[int] = None, gallery_title: Optional[str] = None,
            short: Optional[str] = None, start: Optional[str] = None,
            end: Optional[str] = None, image_id: Optional[str] = None,
            featured: bool = False):
        image_url = None
        if image_id:
            image_url = f"{CONFIG['iiif_url']}/{image_id}/full/843,/0/default.jpg"
        ex[ex_id] = Exhibition(
            id=ex_id,
            api_link=f"https://api.artic.edu/api/v1/exhibitions/{ex_id}",
            title=title,
            status=status,
            department_title=dept,
            gallery_id=gallery_id,
            gallery_title=gallery_title,
            short_description=short,
            start_at=start,
            end_at=end,
            aic_start_at=start,
            aic_end_at=end,
            image_id=image_id,
            image_url=image_url,
            is_featured=featured,
        )

    add(5, "Manet and the Sea", "closed", "European Painting",
        short="Manet and the Sea")
    add(3251, "Four Followers of Caravaggio", "closed", "European Painting",
        short="Four Followers of Caravaggio")
    add(3365, "John Massey: Cartón de Venezuela", "closed", None,
        short="John Massey: Cartón de Venezuela")
    add(7613, "Photographs by Walter Peterhans", "closed", "Photography",
        short="Photographs by Walter Peterhans")
    add(7614, "Art Student's League: Exhibition by New Members", "closed", None,
        short="Art Student's League: Exhibition by New Members")
    add(7615, "American Glass", "closed", "Decorative Arts",
        short="American Glass")
    add(99001, "Van Gogh's Bedrooms", "closed", "European Painting",
        short="Van Gogh's Bedrooms")
    add(99002, "Andy Warhol—From A to B and Back Again", "closed", "Contemporary Art",
        short="Andy Warhol—From A to B and Back Again")
    add(99003, "Monet and Chicago", "currently on view", "European Painting",
        gallery_id=6001, gallery_title="Gallery 201",
        short="An in-depth look at Monet's enduring ties to Chicago.",
        start="2026-01-15T00:00:00-06:00", end="2026-09-07T23:59:59-06:00",
        image_id="7a1b2c3d-4e5f-6a7b-8c9d-0e1f2a3b4c5d", featured=True)
    add(99004, "Designing Modern Chicago", "closing soon", "Architecture and Design",
        gallery_id=6007, gallery_title="Gallery 351",
        short="The architects who shaped Chicago's modern skyline.",
        start="2025-11-01T00:00:00-06:00", end="2026-04-30T23:59:59-06:00",
        image_id="8a2b3c4d-5e6f-7a8b-9c0d-1e2f3a4b5c6d")
    return ex


def _galleries_seed() -> Dict[int, Gallery]:
    g: Dict[int, Gallery] = {}

    def add(g_id: int, title: str, number: Optional[str] = None,
            floor: Optional[Union[int, str]] = None,
            lat: Optional[float] = None, lng: Optional[float] = None,
            dept: Optional[str] = None, site_id: Optional[int] = None,
            closed: bool = False):
        location = None
        if lat is not None and lng is not None:
            location = f"{lat}, {lng}"
        g[g_id] = Gallery(
            id=g_id,
            api_link=f"https://api.artic.edu/api/v1/galleries/{g_id}",
            title=title,
            gallery_id=g_id,
            number=number,
            floor=floor,
            location=location,
            latitude=lat,
            longitude=lng,
            department_title=dept,
            site_id=site_id,
            is_closed=closed,
        )

    add(23999, "Gallery 184", number="184", floor=1,
        lat=41.880005810703, lng=-87.622309160161,
        dept="Arts of the Americas", site_id=1)
    add(23998, "Gallery 183", number="183", floor=1,
        lat=41.880125632037, lng=-87.622315865683,
        dept="Arts of the Americas", site_id=1)
    add(2705, "Gallery 59", number="59", floor=1,
        dept="European Painting", site_id=1)
    add(346, "Stock Exchange Trading Room", number=None, floor=1,
        lat=41.879565, lng=-87.623865,
        dept="Architecture and Design", site_id=1)
    add(2, "East Garden at Columbus Drive", number=None, floor="LL",
        lat=41.880643, lng=-87.621179, site_id=1)
    add(6001, "Gallery 201", number="201", floor=2,
        lat=41.879647, lng=-87.623768,
        dept="European Painting", site_id=1)
    add(6002, "Gallery 211", number="211", floor=2,
        lat=41.879520, lng=-87.623600,
        dept="European Painting", site_id=1)
    add(6003, "Gallery 240", number="240", floor=2,
        lat=41.879900, lng=-87.624000,
        dept="European Painting", site_id=1)
    add(6004, "Gallery 262", number="262", floor=1,
        lat=41.879200, lng=-87.624300,
        dept="European Decorative Arts", site_id=1)
    add(6005, "Gallery 271", number="271", floor=1,
        lat=41.879800, lng=-87.623200,
        dept="Arts of the Americas", site_id=1)
    add(6006, "Gallery 291", number="291", floor=1,
        lat=41.879400, lng=-87.622900,
        dept="Modern Art", site_id=1)
    add(6007, "Gallery 351", number="351", floor=1,
        lat=41.880100, lng=-87.624600,
        dept="Architecture and Design", site_id=1)
    return g


def _tours_seed() -> Dict[int, Tour]:
    tours: Dict[int, Tour] = {}

    def add(t_id: int, title: str, image: Optional[str] = None,
            description: Optional[str] = None, intro: Optional[str] = None,
            intro_transcript: Optional[str] = None,
            artwork_titles: Optional[List[str]] = None,
            artist_titles: Optional[List[str]] = None,
            updated: Optional[str] = None):
        tours[t_id] = Tour(
            id=t_id,
            api_link=f"https://api.artic.edu/api/v1/tours/{t_id}",
            title=title,
            image=image,
            description=description,
            intro=intro,
            intro_transcript=intro_transcript,
            artwork_titles=artwork_titles or [],
            artist_titles=artist_titles or [],
            suggest_autocomplete_boosted=title,
            suggest_autocomplete_all=SuggestAutocompleteAll(
                input=[title],
                contexts=SuggestAutocompleteContexts(groupings=["title"]),
            ),
            source_updated_at=None,
            updated_at=updated or "2024-11-21T23:05:43-06:00",
            timestamp="2025-02-16T02:21:11-06:00",
        )

    add(1023, "The Architecture Tour",
        image="http://aic-mobile-tours.artic.edu/sites/default/files/tour-images/IM016907_008_reduced.jpg",
        description="<p>Uncover the secrets of the museum\u2019s storied architecture.</p>\n",
        intro="<p>The Art Institute of Chicago reaches across eight separate buildings covering 1 million square feet...</p>\n",
        intro_transcript="<p>ERIN HOGAN: I just think about, like, Chicago trying to prove itself...</p>\n",
        artwork_titles=["Chicago Stock Exchange Trading Room: Reconstruction at the Art Institute of Chicago"],
        artist_titles=["Adler & Sullivan, Architects"])
    add(1000, "Highlights of the Art Institute",
        image="http://aic-mobile-tours.artic.edu/sites/default/files/tour-images/highlights.jpg",
        description="<p>A rapid introduction to the museum\u2019s greatest masterpieces.</p>\n",
        intro="<p>Welcome to the Art Institute of Chicago.</p>\n",
        intro_transcript="<p>WELCOME: Let us begin with the works that made this collection famous.</p>\n",
        artwork_titles=["A Sunday on La Grande Jatte — 1884", "The Bedroom"],
        artist_titles=["Georges Seurat", "Vincent van Gogh"])
    add(2193, "Impressionism and Post-Impressionism",
        image="http://aic-mobile-tours.artic.edu/sites/default/files/tour-images/impressionism.jpg",
        description="<p>Monet, Seurat, and their contemporaries.</p>\n",
        intro="<p>Follow the light through the Impressionist galleries.</p>\n",
        intro_transcript="<p>NARRATOR: Impressionism changed how artists saw the world.</p>\n",
        artwork_titles=["Water Lilies", "Arrival of the Normandy Train, Gare Saint-Lazare", "Stacks of Wheat (End of Summer)", "A Sunday on La Grande Jatte — 1884"],
        artist_titles=["Claude Monet", "Georges Seurat"])
    add(2352, "Modern Wing Highlights",
        description="<p>Art and architecture in the Modern Wing.</p>\n",
        intro="<p>The Modern Wing is a city within a city.</p>\n",
        intro_transcript="<p>NARRATOR: Designed by Renzo Piano, the Modern Wing...</p>\n")
    add(3246, "Art of the Americas",
        description="<p>From ancient Mesoamerica to the twentieth century.</p>\n",
        intro="<p>Explore the art of the Americas.</p>\n")
    add(3906, "Thorne Miniature Rooms",
        description="<p>Sixty-eight miniature rooms in miniature.</p>\n",
        intro="<p>Step into the Thorne Miniature Rooms.</p>\n")
    add(4197, "Medieval and Renaissance Art",
        description="<p>Faith, power, and beauty.</p>\n",
        intro="<p>Medieval and Renaissance galleries.</p>\n")
    add(4219, "Photography at the Art Institute",
        description="<p>Photography from its beginnings to today.</p>\n",
        intro="<p>Photography galleries.</p>\n")
    add(4235, "Sculpture Garden Walk",
        description="<p>Outdoor sculpture across the campus.</p>\n",
        intro="<p>A walk through the sculpture garden.</p>\n")
    add(4405, "Ancient Art of the Mediterranean",
        description="<p>Greece, Rome, and Egypt.</p>\n",
        intro="<p>Ancient Mediterranean galleries.</p>\n")
    return tours


def _tour_stops_seed() -> Dict[int, TourStop]:
    stops: Dict[int, TourStop] = {}

    def add(stop_id: int, tour_id: int, tour_title: str, title: str,
            selector: str, sort: int, audio: int, audio_bumper: int,
            artwork_id: Optional[int] = None, artwork_title: Optional[str] = None,
            transcript: Optional[str] = None):
        stops[stop_id] = TourStop(
            id=stop_id,
            api_link=f"https://api.artic.edu/api/v1/tour-stop/{stop_id}",
            title=title,
            tour_id=tour_id,
            tour_title=tour_title,
            artwork_id=artwork_id,
            artwork_title=artwork_title,
            object_selector_number=selector,
            sort=sort,
            audio=audio,
            audio_bumper=audio_bumper,
            weight=None,
            transcript=transcript,
        )

    add(5001, 1023, "The Architecture Tour", "Stock Exchange Trading Room",
        "410", 0, 2001, 2002,
        artwork_title="Chicago Stock Exchange Trading Room: Reconstruction",
        transcript="This room was reconstructed from the original Stock Exchange trading room.")
    add(5002, 1023, "The Architecture Tour", "Arch of Honor",
        "411", 1, 2003, 2004,
        artwork_title="Arch of Honor",
        transcript="A monumental arch in the style of a Roman triumphal arch.")
    add(5003, 1023, "The Architecture Tour", "Ando Gallery",
        "412", 2, 2005, 2006,
        transcript="Tadao Ando's quiet concrete gallery.")
    add(5004, 1023, "The Architecture Tour", "Michigan Avenue Entrance",
        "413", 3, 2007, 2008,
        transcript="The grand entrance on Michigan Avenue.")
    add(5005, 1023, "The Architecture Tour", "Rice Building",
        "414", 4, 2009, 2010,
        transcript="The Rice Building houses the museum's Asian art.")
    add(5006, 1023, "The Architecture Tour", "Modern Wing",
        "415", 5, 2011, 2012,
        transcript="Renzo Piano's Modern Wing, a city of art.")
    add(5101, 1000, "Highlights of the Art Institute", "A Sunday on La Grande Jatte",
        "201", 0, 2020, 2021,
        artwork_id=27992, artwork_title="A Sunday on La Grande Jatte — 1884",
        transcript="Seurat's masterpiece of pointillism.")
    add(5102, 1000, "Highlights of the Art Institute", "The Bedroom",
        "202", 1, 2022, 2023,
        artwork_id=28560, artwork_title="The Bedroom",
        transcript="Van Gogh's beloved bedroom at Arles.")
    add(5201, 2193, "Impressionism and Post-Impressionism", "Water Lilies",
        "203", 0, 2030, 2031,
        artwork_id=16568, artwork_title="Water Lilies",
        transcript="Monet's shimmering pond at Giverny.")
    add(5202, 2193, "Impressionism and Post-Impressionism", "Arrival of the Normandy Train",
        "204", 1, 2032, 2033,
        artwork_id=16571, artwork_title="Arrival of the Normandy Train, Gare Saint-Lazare",
        transcript="Monet's modern train station.")
    add(5203, 2193, "Impressionism and Post-Impressionism", "Stacks of Wheat",
        "205", 2, 2034, 2035,
        artwork_id=64818, artwork_title="Stacks of Wheat (End of Summer)",
        transcript="Monet's series of wheat stacks at sunset.")
    add(5204, 2193, "Impressionism and Post-Impressionism", "A Sunday on La Grande Jatte",
        "201", 3, 2020, 2036,
        artwork_id=27992, artwork_title="A Sunday on La Grande Jatte — 1884",
        transcript="Seurat's Sunday afternoon on the island.")
    return stops


def _mobile_sounds_seed() -> Dict[int, MobileSound]:
    sounds: Dict[int, MobileSound] = {}

    def add(s_id: int, title: str, file_name: str, transcript: str,
            image: Optional[str] = None, translations: Optional[List[MobileSoundTranslation]] = None):
        sounds[s_id] = MobileSound(
            id=s_id,
            api_link=f"https://api.artic.edu/api/v1/mobile-sounds/{s_id}",
            title=title,
            audio_file_url=f"http://aic-mobile-tours.artic.edu/sites/default/files/audio/{file_name}",
            audio_transcript=transcript,
            image_url=image,
            translations=translations or [],
        )

    add(1027, "Introduction to Tour", "intro.mp3", "This is an introduction.")
    add(2001, "The Stock Exchange Trading Room", "stock-exchange.mp3",
        "This room was reconstructed from the original Stock Exchange trading room.",
        translations=[MobileSoundTranslation(
            language="es", title="La Sala de la Bolsa de Valores",
            audio_file_url="http://aic-mobile-tours.artic.edu/sites/default/files/audio/stock-exchange-es.mp3",
            audio_transcript="Esta sala fue reconstruida a partir de la sala de operaciones original.")])
    add(2002, "Now, head to the Modern Wing", "stock-bumper.mp3",
        "Now, head to the Modern Wing.")
    add(2003, "The Arch of Honor", "arch-of-honor.mp3",
        "A monumental arch in the style of a Roman triumphal arch.")
    add(2004, "Turn toward the Arch of Honor", "arch-bumper.mp3",
        "Turn toward the Arch of Honor.")
    add(2005, "The Ando Gallery", "ando-gallery.mp3",
        "Tadao Ando's quiet concrete gallery.")
    add(2006, "Visit the Ando Gallery", "ando-bumper.mp3",
        "Next, visit the Ando Gallery.")
    add(2007, "The Michigan Avenue Entrance", "michigan-entrance.mp3",
        "The grand entrance on Michigan Avenue.")
    add(2008, "Walk toward the entrance", "michigan-bumper.mp3",
        "Walk toward the Michigan Avenue entrance.")
    add(2009, "The Rice Building", "rice-building.mp3",
        "The Rice Building houses the museum's Asian art.")
    add(2010, "Continue into the Rice Building", "rice-bumper.mp3",
        "Continue into the Rice Building.")
    add(2011, "The Modern Wing", "modern-wing.mp3",
        "Renzo Piano's Modern Wing, a city of art.")
    add(2012, "Finish in the Modern Wing", "modern-bumper.mp3",
        "Finish in the Modern Wing.")
    add(2020, "A Sunday on La Grande Jatte", "grande-jatte.mp3",
        "Seurat's masterpiece of pointillism.")
    add(2021, "Highlights: next stop", "highlights-bumper-1.mp3",
        "Next, visit the bedroom painted by Van Gogh.")
    add(2022, "The Bedroom", "bedroom.mp3",
        "Van Gogh's beloved bedroom at Arles.")
    add(2023, "Highlights: continue", "highlights-bumper-2.mp3",
        "Continue through the highlights tour.")
    add(2030, "Water Lilies", "water-lilies.mp3",
        "Monet's shimmering pond at Giverny.")
    add(2031, "Impressionism: next stop", "impressionism-bumper-1.mp3",
        "Next, Monet's modern train station.")
    add(2032, "Arrival of the Normandy Train", "normandy-train.mp3",
        "Monet's modern train station.")
    add(2033, "Impressionism: continue", "impressionism-bumper-2.mp3",
        "Continue to Monet's stacks of wheat.")
    add(2034, "Stacks of Wheat", "stacks-of-wheat.mp3",
        "Monet's series of wheat stacks at sunset.")
    add(2035, "Impressionism: finale", "impressionism-bumper-3.mp3",
        "Finish with Seurat's Grande Jatte.")
    add(2036, "Highlights: finale", "highlights-bumper-3.mp3",
        "Finish with Seurat's Grande Jatte.")
    return sounds


def _interactive_stations_seed() -> Dict[str, InteractiveStation]:
    return {
        "journeymaker": InteractiveStation(
            key="journeymaker",
            name="JourneyMaker (Ryan Learning Center)",
            location="Ryan Learning Center, Modern Wing",
            station_type="touch_table",
            description="Interactive touch tables that let families create their own art adventure."),
        "audio_stop": InteractiveStation(
            key="audio_stop",
            name="Look It Up Audio Guide",
            location="Throughout the museum",
            station_type="audio",
            description="Selector keypad and audio tour stops at wall labels."),
        "touchscreen_kiosk": InteractiveStation(
            key="touchscreen_kiosk",
            name="Interactive Touchscreen Kiosk",
            location="In-gallery",
            station_type="touchscreen",
            description="Custom iPad kiosks with interpretive content."),
        "hands_on": InteractiveStation(
            key="hands_on",
            name="JourneyMaker Drawing & Writing Prompts",
            location="Ryan Learning Center",
            station_type="hands_on",
            description="Drawing and writing prompts for young visitors."),
    }


class AICFieldNotesState(BaseModel):
    """Top-level scenario model holding the complete environment state."""
    current_time: str = Field(default="2026-03-14T10:00:00-06:00", description="Environment clock used for all 'now' defaults and temporal validation.")
    artworks: Dict[int, Artwork] = Field(default_factory=_artworks_seed, description="Seeded AIC artworks keyed by id.")
    exhibitions: Dict[int, Exhibition] = Field(default_factory=_exhibitions_seed, description="Seeded AIC exhibitions keyed by id.")
    galleries: Dict[int, Gallery] = Field(default_factory=_galleries_seed, description="Seeded AIC galleries keyed by id.")
    tours: Dict[int, Tour] = Field(default_factory=_tours_seed, description="Seeded AIC audio tours keyed by id.")
    tour_stops: Dict[int, TourStop] = Field(default_factory=_tour_stops_seed, description="Seeded AIC tour stops keyed by id.")
    mobile_sounds: Dict[int, MobileSound] = Field(default_factory=_mobile_sounds_seed, description="Seeded AIC mobile sounds keyed by id.")
    interactive_stations: Dict[str, InteractiveStation] = Field(default_factory=_interactive_stations_seed, description="Seeded interactive stations keyed by stable key.")
    notes: Dict[str, Note] = Field(default_factory=dict, description="User notes keyed by note id.")
    photos: List[Photo] = Field(default_factory=list, description="User photos attached to notes.")
    itineraries: Dict[str, Itinerary] = Field(default_factory=dict, description="User itineraries keyed by id.")
    itinerary_stops: List[ItineraryStop] = Field(default_factory=list, description="User itinerary stops.")
    note_seq: int = Field(default=0, ge=0, description="Counter for deterministic note ids.")
    photo_seq: int = Field(default=0, ge=0, description="Counter for deterministic photo ids.")
    itinerary_seq: int = Field(default=0, ge=0, description="Counter for deterministic itinerary ids.")
    stop_seq: int = Field(default=0, ge=0, description="Counter for deterministic stop ids.")


DATABASE_SCHEMA = [
    Thumbnail,
    SuggestAutocompleteContexts,
    SuggestAutocompleteAll,
    Artwork,
    Exhibition,
    Gallery,
    Tour,
    TourStop,
    MobileSoundTranslation,
    MobileSound,
    InteractiveStation,
    Note,
    Photo,
    Itinerary,
    ItineraryStop,
    AICFieldNotesState,
]


# ---------------------------------------------------------------------------
# Environment Class
# ---------------------------------------------------------------------------
class AICFieldNotes:
    """Mobile field notebook for documenting Art Institute of Chicago exhibits."""

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = AICFieldNotesState(**config)

    # -- helpers ------------------------------------------------------------
    @staticmethod
    def _error(code: str, message: str) -> dict:
        return {"error": {"code": code, "message": message}}

    def _now(self) -> str:
        return self.config.current_time

    @staticmethod
    def _is_iso_datetime(s: str) -> bool:
        if not isinstance(s, str):
            return False
        return re.match(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d+)?(Z|[+-]\d{2}:\d{2})?$", s) is not None

    @staticmethod
    def _is_iso_date(s: str) -> bool:
        return isinstance(s, str) and re.match(r"^\d{4}-\d{2}-\d{2}$", s) is not None

    @staticmethod
    def _select_fields(obj_dict: dict, fields: Optional[str]) -> dict:
        if not fields:
            return obj_dict
        allowed = {f.strip() for f in fields.split(",") if f.strip()}
        return {k: v for k, v in obj_dict.items() if k in allowed}

    @staticmethod
    def _normalize_tags(tags: Optional[List[str]]) -> List[str]:
        if not tags:
            return []
        out: List[str] = []
        for t in tags:
            if t is None:
                continue
            s = str(t).strip().lower()
            if s and s not in out:
                out.append(s)
        return out

    @staticmethod
    def _page_url(path: str, page: int, limit: int, params: Optional[List[tuple]] = None) -> str:
        parts: List[str] = []
        if params:
            parts.extend(f"{k}={v}" for k, v in params)
        parts.append(f"page={page}")
        parts.append(f"limit={limit}")
        return f"https://api.artic.edu/api/v1/{path}?" + "&".join(parts)

    def _pagination(self, total: int, limit: int, page: int, path: str,
                    params: Optional[List[tuple]] = None) -> dict:
        if limit == 0:
            return {
                "total": total, "limit": 0, "offset": 0, "current_page": page,
                "total_pages": 0, "prev_url": None, "next_url": None,
            }
        total_pages = math.ceil(total / limit) if total > 0 else 0
        offset = (page - 1) * limit
        prev_url = None
        next_url = None
        if page > 1:
            prev_url = self._page_url(path, page - 1, limit, params)
        if page < total_pages:
            next_url = self._page_url(path, page + 1, limit, params)
        return {
            "total": total, "limit": limit, "offset": offset,
            "current_page": page, "total_pages": total_pages,
            "prev_url": prev_url, "next_url": next_url,
        }

    def _validate_pagination(self, limit: int, page: int, max_total: int = 10000) -> Optional[dict]:
        if limit is None or limit < 0:
            return self._error("invalid_request", "Invalid limit: must not be negative.")
        if limit > 100:
            return self._error("invalid_request", "Invalid limit: must not exceed 100.")
        if page is None or page < 1:
            return self._error("invalid_request", "Invalid page: must be at least 1.")
        offset = (page - 1) * limit if limit > 0 else 0
        if offset + limit > max_total:
            return self._error("invalid_request", "Pagination beyond 10,000 records is not supported.")
        return None

    @staticmethod
    def _thumbnail_for_image(image_id: Optional[str], alt_text: str,
                             width: int = 843, height: int = 600) -> Optional[dict]:
        if not image_id:
            return None
        return {"lqip": LQIP, "width": width, "height": height, "alt_text": alt_text}

    def _photos_for_note(self, note_id: str) -> List[Photo]:
        return [p for p in self.config.photos if p.note_id == note_id]

    def _photo_count(self, note_id: str) -> int:
        return len(self._photos_for_note(note_id))

    def _note_dict(self, note: Note) -> dict:
        d = note.model_dump()
        d["photo_count"] = self._photo_count(note.id)
        note.photo_count = d["photo_count"]
        return d

    def _stops_for_itinerary(self, itinerary_id: str) -> List[ItineraryStop]:
        return [s for s in self.config.itinerary_stops if s.itinerary_id == itinerary_id]

    def _recompute_itinerary_counts(self, itinerary_id: str) -> None:
        it = self.config.itineraries.get(itinerary_id)
        if it is None:
            return
        stops = self._stops_for_itinerary(itinerary_id)
        it.stop_count = len(stops)
        it.completed_stop_count = sum(1 for s in stops if s.status in ("visited", "skipped"))

    def _itinerary_dict(self, itinerary: Itinerary, include_stops: bool = True) -> dict:
        self._recompute_itinerary_counts(itinerary.id)
        d = itinerary.model_dump()
        if include_stops:
            stops = sorted(self._stops_for_itinerary(itinerary.id), key=lambda s: (s.position, s.id))
            d["stops"] = [s.model_dump() for s in stops]
        return d

    # -- artwork discovery -------------------------------------------------
    @staticmethod
    def _artwork_q_fields(aw: Artwork) -> List[Optional[str]]:
        return [aw.title, aw.artist_display, aw.artist_title, aw.medium_display,
                aw.department_title, aw.main_reference_number, aw.date_display,
                *aw.classification_titles]

    @classmethod
    def _artwork_q_match(cls, aw: Artwork, q: str) -> bool:
        ql = q.lower()
        return any(f and ql in f.lower() for f in cls._artwork_q_fields(aw))

    @classmethod
    def _artwork_score(cls, aw: Artwork, q: Optional[str]) -> float:
        if not q:
            return 1.0
        ql = q.lower()
        score = 0.0
        title = (aw.title or "").lower()
        if title == ql:
            score += 100.0
        elif ql in title:
            score += 50.0
        if aw.artist_display and ql in aw.artist_display.lower():
            score += 30.0
        if aw.artist_title and ql in aw.artist_title.lower():
            score += 20.0
        if aw.medium_display and ql in aw.medium_display.lower():
            score += 10.0
        if aw.department_title and ql in aw.department_title.lower():
            score += 5.0
        if aw.main_reference_number and ql in aw.main_reference_number.lower():
            score += 3.0
        return round(score + (aw.id % 10) * 0.01, 5)

    @staticmethod
    def _exhibition_q_match(ex: Exhibition, q: str) -> bool:
        ql = q.lower()
        fields = [ex.title, ex.short_description, ex.description, ex.department_title]
        return any(f and ql in f.lower() for f in fields)

    @staticmethod
    def _gallery_q_match(g: Gallery, q: str) -> bool:
        ql = q.lower()
        fields = [g.title, g.number, g.department_title]
        return any(f and ql in f.lower() for f in fields)

    @staticmethod
    def _apply_query(obj, query: Optional[dict]) -> bool:
        if not query:
            return True
        term = query.get("term")
        if term is None:
            return True
        for k, v in term.items():
            if getattr(obj, k, None) != v:
                return False
        return True

    def _search_artwork_item(self, aw: Artwork, score: float, fields: Optional[str]) -> dict:
        d = self._select_fields(aw.model_dump(), fields)
        d["_score"] = score
        d["is_boosted"] = aw.is_boosted
        d["thumbnail"] = self._thumbnail_for_image(aw.image_id, aw.title)
        d["timestamp"] = aw.timestamp
        return d

    def _search_exhibition_item(self, ex: Exhibition, fields: Optional[str]) -> dict:
        d = self._select_fields(ex.model_dump(), fields)
        d["is_boosted"] = ex.is_boosted
        d["thumbnail"] = self._thumbnail_for_image(ex.image_id, ex.title)
        d["timestamp"] = ex.timestamp
        return d

    @tool
    def search_artworks(self, q: Optional[str] = None, query: Optional[dict] = None,
                        limit: int = 10, page: int = 1, fields: Optional[str] = None) -> dict:
        """Search seeded artworks by free text and optional term filters.

        Args:
            q: Optional free-text query.
            query: Optional Elasticsearch term filter, e.g. {"term": {"is_public_domain": true}}.
            limit: Records per page; 0 returns only pagination.total; max 100.
            page: 1-based page number.
            fields: Optional comma-separated whitelist of Artwork fields.

        Returns:
            The AIC search envelope with preference, pagination, data, info, and config.
        """
        if query is not None and not isinstance(query, dict):
            return self._error("invalid_request", "Invalid query: must be an object with a term filter.")
        if query is not None and isinstance(query, dict) and "term" in query and not isinstance(query["term"], dict):
            return self._error("invalid_request", "Invalid query: term must be an object.")
        err = self._validate_pagination(limit, page)
        if err:
            return err
        results: List[Artwork] = []
        for aw in self.config.artworks.values():
            if q and not self._artwork_q_match(aw, q):
                continue
            if not self._apply_query(aw, query):
                continue
            results.append(aw)
        total = len(results)
        if limit == 0:
            data: List[dict] = []
        else:
            offset = (page - 1) * limit
            data = [self._search_artwork_item(aw, self._artwork_score(aw, q), fields)
                    for aw in results[offset:offset + limit]]
        pagination = self._pagination(total, limit, page, "artworks/search",
                                      params=[("q", q)] if q else None)
        return {"preference": "default", "pagination": pagination, "data": data,
                "info": INFO, "config": CONFIG}

    @tool
    def get_artworks(self, ids: str, fields: Optional[str] = None) -> dict:
        """Fetch batch Artwork detail for discovered ids.

        Args:
            ids: Comma-separated Artwork integer ids.
            fields: Optional comma-separated whitelist of Artwork fields.

        Returns:
            The AIC batch envelope with pagination, data, info, and config.
        """
        if ids is None or (isinstance(ids, str) and not ids.strip()):
            return self._error("invalid_request", "ids must not be empty.")
        if isinstance(ids, list):
            raw = [str(i) for i in ids]
        elif isinstance(ids, (int, float)):
            raw = [str(int(ids))]
        else:
            raw = [p.strip() for p in str(ids).split(",")]
        parsed: List[int] = []
        for r in raw:
            if not r:
                continue
            try:
                parsed.append(int(r))
            except ValueError:
                return self._error("invalid_request", "ids must be comma-separated integers.")
        if not parsed:
            return self._error("invalid_request", "ids must not be empty.")
        data: List[dict] = []
        for aid in parsed:
            aw = self.config.artworks.get(aid)
            if aw is not None:
                data.append(self._select_fields(aw.model_dump(), fields))
        pagination = self._pagination(len(self.config.artworks), len(parsed), 1, "artworks")
        return {"pagination": pagination, "data": data, "info": INFO, "config": CONFIG}

    @tool
    def get_artwork(self, artwork_id: int, fields: Optional[str] = None) -> dict:
        """Fetch a single Artwork detail with IIIF config.

        Args:
            artwork_id: Artwork collections-management id.
            fields: Optional comma-separated whitelist of Artwork fields.

        Returns:
            Dictionary with data, info, and config.
        """
        aw = self.config.artworks.get(artwork_id)
        if aw is None:
            return self._error("not_found", "Artwork not found.")
        return {"data": self._select_fields(aw.model_dump(), fields), "info": INFO, "config": CONFIG}

    # -- exhibition discovery ----------------------------------------------
    @tool
    def search_exhibitions(self, q: Optional[str] = None, status: Optional[str] = None,
                           limit: int = 12, page: int = 1, fields: Optional[str] = None) -> dict:
        """Search seeded exhibitions, optionally filtered by status.

        Args:
            q: Optional free-text query.
            status: Optional filter: opening soon, currently on view, closing soon, or closed.
            limit: Records per page; 0 returns only pagination.total; max 100.
            page: 1-based page number.
            fields: Optional comma-separated whitelist of Exhibition fields.

        Returns:
            The AIC search envelope with pagination, data, info, and config.
        """
        err = self._validate_pagination(limit, page)
        if err:
            return err
        if status is not None and status not in EXHIBITION_STATUSES:
            return self._error("validation_error", "Invalid status.")
        results: List[Exhibition] = []
        for ex in self.config.exhibitions.values():
            if q and not self._exhibition_q_match(ex, q):
                continue
            if status is not None and ex.status != status:
                continue
            results.append(ex)
        total = len(results)
        if limit == 0:
            data: List[dict] = []
        else:
            offset = (page - 1) * limit
            data = [self._search_exhibition_item(ex, fields) for ex in results[offset:offset + limit]]
        pagination = self._pagination(total, limit, page, "exhibitions/search",
                                      params=[("q", q)] if q else None)
        return {"preference": "default", "pagination": pagination, "data": data,
                "info": INFO, "config": CONFIG}

    @tool
    def get_exhibition(self, exhibition_id: int) -> dict:
        """Fetch one Exhibition's full detail.

        Args:
            exhibition_id: Exhibition id.

        Returns:
            Dictionary with data, info, and config.
        """
        ex = self.config.exhibitions.get(exhibition_id)
        if ex is None:
            return self._error("not_found", "Exhibition not found.")
        return {"data": ex.model_dump(), "info": INFO, "config": CONFIG}

    # -- gallery discovery -------------------------------------------------
    @tool
    def search_galleries(self, q: Optional[str] = None, limit: int = 12, page: int = 1,
                         fields: Optional[str] = None) -> dict:
        """Search seeded galleries by name or number.

        Args:
            q: Optional free-text query on gallery title or number.
            limit: Records per page; 0 returns only pagination.total; max 100.
            page: 1-based page number.
            fields: Optional comma-separated whitelist of Gallery fields.

        Returns:
            The AIC search envelope with pagination, data, info, and config.
        """
        err = self._validate_pagination(limit, page)
        if err:
            return err
        results: List[Gallery] = []
        for g in self.config.galleries.values():
            if q and not self._gallery_q_match(g, q):
                continue
            results.append(g)
        total = len(results)
        if limit == 0:
            data: List[dict] = []
        else:
            offset = (page - 1) * limit
            data = [self._select_fields(g.model_dump(), fields) for g in results[offset:offset + limit]]
        pagination = self._pagination(total, limit, page, "galleries/search",
                                      params=[("q", q)] if q else None)
        return {"preference": "default", "pagination": pagination, "data": data,
                "info": INFO, "config": CONFIG}

    @tool
    def get_gallery(self, gallery_id: int) -> dict:
        """Fetch one Gallery's full detail.

        Args:
            gallery_id: Gallery id.

        Returns:
            Dictionary with data, info, and config.
        """
        g = self.config.galleries.get(gallery_id)
        if g is None:
            return self._error("not_found", "Gallery not found.")
        return {"data": g.model_dump(), "info": INFO, "config": CONFIG}

    # -- tour discovery ----------------------------------------------------
    @tool
    def get_tours(self, limit: int = 12, page: int = 1, fields: Optional[str] = None) -> dict:
        """List available audio tours.

        Args:
            limit: Records per page; 0 returns only pagination.total; max 100.
            page: 1-based page number.
            fields: Optional comma-separated whitelist of Tour fields.

        Returns:
            The AIC pagination envelope with data, info, and config.
        """
        err = self._validate_pagination(limit, page)
        if err:
            return err
        tour_list = list(self.config.tours.values())
        total = len(tour_list)
        if limit == 0:
            data: List[dict] = []
        else:
            offset = (page - 1) * limit
            data = [self._select_fields(t.model_dump(), fields) for t in tour_list[offset:offset + limit]]
        pagination = self._pagination(total, limit, page, "tours")
        return {"pagination": pagination, "data": data, "info": INFO, "config": CONFIG}

    @tool
    def get_tour(self, tour_id: int) -> dict:
        """Fetch one Tour with embedded tour stops.

        Args:
            tour_id: Tour id.

        Returns:
            Dictionary with data (including tour_stops), info, and config.
        """
        t = self.config.tours.get(tour_id)
        if t is None:
            return self._error("not_found", "Tour not found.")
        d = t.model_dump()
        stops = [s for s in self.config.tour_stops.values() if s.tour_id == tour_id]
        stops.sort(key=lambda s: (s.sort, s.id))
        d["tour_stops"] = [s.model_dump() for s in stops]
        return {"data": d, "info": INFO, "config": CONFIG}

    # -- selector lookup ---------------------------------------------------
    def _resolve_gallery_title(self, artwork_id: Optional[int], artwork_title: Optional[str]) -> Optional[str]:
        if artwork_id is not None:
            aw = self.config.artworks.get(artwork_id)
            if aw is not None and aw.gallery_title:
                return aw.gallery_title
        if artwork_title:
            for g in self.config.galleries.values():
                gt = g.title or ""
                if gt and (gt in artwork_title or artwork_title in gt):
                    return gt
        return None

    @tool
    def look_up_selector(self, selector_number: str) -> dict:
        """Look up a wall-label selector number (Look It Up keypad).

        Args:
            selector_number: 3-digit selector number, e.g. 410 or 0410.

        Returns:
            Dictionary with matches; an unmatched selector returns an empty matches array.
        """
        try:
            normalized = str(int(selector_number)).zfill(3)
        except (TypeError, ValueError):
            return {"matches": []}
        matches: List[dict] = []
        for stop in self.config.tour_stops.values():
            if stop.object_selector_number != normalized:
                continue
            audio = self.config.mobile_sounds.get(stop.audio)
            audio_dict = None
            if audio is not None:
                audio_dict = {
                    "id": audio.id,
                    "title": audio.title,
                    "audio_file_url": audio.audio_file_url,
                    "audio_transcript": audio.audio_transcript,
                }
            matches.append({
                "artwork_id": stop.artwork_id,
                "artwork_title": stop.artwork_title,
                "tour_id": stop.tour_id,
                "tour_title": stop.tour_title,
                "audio": audio_dict,
                "gallery_title": self._resolve_gallery_title(stop.artwork_id, stop.artwork_title),
            })
        matches.sort(key=lambda m: (m["tour_id"], m["artwork_title"] or ""))
        return {"matches": matches}

    # -- interactive station discovery -------------------------------------
    @tool
    def get_interactive_stations(self) -> dict:
        """List the museum's interactive stations available for itinerary stops.

        Returns:
            Dictionary with a stations array; each station carries key, name,
            location, station_type, and description. The key is the value to
            pass as target_id when adding an interactive_station itinerary stop.
        """
        stations = sorted(self.config.interactive_stations.values(), key=lambda s: s.key)
        return {"stations": [s.model_dump() for s in stations]}

    # -- notes -------------------------------------------------------------
    @tool
    def create_note(self, title: str, observed_at: Optional[str] = None,
                    artwork_id: Optional[int] = None, exhibition_id: Optional[int] = None,
                    gallery_id: Optional[int] = None, interaction_type: str = "looking",
                    journeymaker_storyline: Optional[str] = None,
                    engagement_rating: Optional[int] = None,
                    family_friendly: Optional[bool] = None,
                    observations: str = "", questions: str = "",
                    tags: Optional[List[str]] = None, status: str = "draft") -> dict:
        """Create a structured Note documenting an in-person encounter.

        Args:
            title: Short required note title.
            observed_at: ISO-8601 time of the encounter; defaults to now; cannot be in the future.
            artwork_id: Artwork id to soft-link (resolves artwork_title snapshot).
            exhibition_id: Exhibition id to soft-link (resolves exhibition_title snapshot).
            gallery_id: Gallery id to soft-link (resolves gallery_title and floor snapshots).
            interaction_type: One of the interaction type enum values.
            journeymaker_storyline: One of the JourneyMaker storyline enum values.
            engagement_rating: 1 to 5 rating.
            family_friendly: Whether the encounter is family friendly.
            observations: Free-text observations.
            questions: Open questions.
            tags: Tags normalized to lowercase.
            status: draft or final.

        Returns:
            Dictionary with the full note (and a warning when a linked id was unknown).
        """
        if title is None or not str(title).strip():
            return self._error("validation_error", "title is required.")
        if interaction_type not in INTERACTION_TYPES:
            return self._error("validation_error", "Invalid interaction_type.")
        if journeymaker_storyline is not None and journeymaker_storyline not in JOURNEYMAKER_STORYLINES:
            return self._error("validation_error", "Invalid journeymaker_storyline.")
        if engagement_rating is not None and (engagement_rating < 1 or engagement_rating > 5):
            return self._error("validation_error", "engagement_rating must be between 1 and 5.")
        if status not in ("draft", "final"):
            return self._error("validation_error", "status must be draft or final.")
        if observed_at is None:
            observed_at = self._now()
        else:
            if not self._is_iso_datetime(observed_at):
                return self._error("validation_error", "observed_at must be an ISO-8601 timestamp.")
            if observed_at > self._now():
                return self._error("validation_error", "observed_at cannot be in the future.")
        if status == "final" and not (observations or "").strip() and not (questions or "").strip():
            return self._error("validation_error", "Final status requires observations, questions, or at least one photo.")

        self.config.note_seq += 1
        note_id = f"note-{self.config.note_seq}"
        warnings: List[str] = []

        artwork_title = None
        if artwork_id is not None:
            aw = self.config.artworks.get(artwork_id)
            if aw is None:
                warnings.append(f"artwork_id {artwork_id} not found; artwork_title left null.")
            else:
                artwork_title = aw.title
        exhibition_title = None
        if exhibition_id is not None:
            ex = self.config.exhibitions.get(exhibition_id)
            if ex is None:
                warnings.append(f"exhibition_id {exhibition_id} not found; exhibition_title left null.")
            else:
                exhibition_title = ex.title
        gallery_title = None
        floor = None
        if gallery_id is not None:
            g = self.config.galleries.get(gallery_id)
            if g is None:
                warnings.append(f"gallery_id {gallery_id} not found; gallery_title left null.")
            else:
                gallery_title = g.title
                floor = g.floor

        note = Note(
            id=note_id,
            title=str(title).strip(),
            status=status,
            created_at=self._now(),
            updated_at=self._now(),
            observed_at=observed_at,
            artwork_id=artwork_id,
            artwork_title=artwork_title,
            exhibition_id=exhibition_id,
            exhibition_title=exhibition_title,
            gallery_id=gallery_id,
            gallery_title=gallery_title,
            floor=floor,
            interaction_type=interaction_type,
            journeymaker_storyline=journeymaker_storyline,
            engagement_rating=engagement_rating,
            family_friendly=family_friendly,
            observations=observations or "",
            questions=questions or "",
            tags=self._normalize_tags(tags),
            photo_count=0,
        )
        self.config.notes[note_id] = note
        result: dict = {"note": self._note_dict(note)}
        if warnings:
            result["warning"] = "; ".join(warnings)
        return result

    @tool
    def get_note(self, note_id: str) -> dict:
        """Read back a Note together with its attached Photos.

        Args:
            note_id: UUID of the note.

        Returns:
            Dictionary with the note and photos array.
        """
        note = self.config.notes.get(note_id)
        if note is None:
            return self._error("not_found", "Note not found.")
        photos = [p.model_dump() for p in self._photos_for_note(note_id)]
        return {"note": self._note_dict(note), "photos": photos}

    @tool
    def list_notes(self, tag: Optional[str] = None, interaction_type: Optional[str] = None,
                   min_rating: Optional[int] = None, date_from: Optional[str] = None,
                   date_to: Optional[str] = None, has_photos: Optional[bool] = None,
                   status: Optional[str] = None) -> dict:
        """List Notes newest first with filters.

        Args:
            tag: Return only notes containing this tag.
            interaction_type: Return only notes with this interaction_type.
            min_rating: Return only notes with engagement_rating at least this value.
            date_from: Return only notes observed on or after this ISO-8601 time.
            date_to: Return only notes observed on or before this ISO-8601 time.
            has_photos: When true, only notes with photos; when false, only notes without.
            status: Return only notes with this status.

        Returns:
            Dictionary with notes summaries and total.
        """
        notes = list(self.config.notes.values())
        if tag:
            tl = tag.lower()
            notes = [n for n in notes if any(tl == t.lower() for t in n.tags)]
        if interaction_type is not None:
            notes = [n for n in notes if n.interaction_type == interaction_type]
        if min_rating is not None:
            notes = [n for n in notes if n.engagement_rating is not None and n.engagement_rating >= min_rating]
        if date_from is not None:
            notes = [n for n in notes if n.observed_at >= date_from]
        if date_to is not None:
            notes = [n for n in notes if n.observed_at <= date_to]
        if has_photos is not None:
            notes = [n for n in notes if (self._photo_count(n.id) > 0) == has_photos]
        if status is not None:
            notes = [n for n in notes if n.status == status]
        notes.sort(key=lambda n: (n.observed_at, n.id), reverse=True)
        summaries: List[dict] = []
        for n in notes:
            d = self._note_dict(n)
            summaries.append({
                "id": d["id"],
                "title": d["title"],
                "status": d["status"],
                "observed_at": d["observed_at"],
                "interaction_type": d["interaction_type"],
                "engagement_rating": d["engagement_rating"],
                "tags": d["tags"],
                "photo_count": d["photo_count"],
            })
        return {"notes": summaries, "total": len(summaries)}

    @tool
    def update_note(self, note_id: str, title: Optional[str] = None,
                    observed_at: Optional[str] = None, artwork_id: Optional[int] = None,
                    exhibition_id: Optional[int] = None, gallery_id: Optional[int] = None,
                    interaction_type: Optional[str] = None,
                    journeymaker_storyline: Optional[str] = None,
                    engagement_rating: Optional[int] = None,
                    family_friendly: Optional[bool] = None,
                    observations: Optional[str] = None, questions: Optional[str] = None,
                    tags: Optional[List[str]] = None, status: Optional[str] = None) -> dict:
        """Partially update a Note's mutable fields and advance its status.

        Args:
            note_id: UUID of the note to update.
            title: New title.
            observed_at: New ISO-8601 observation time.
            artwork_id: New artwork soft-link; re-resolves artwork_title.
            exhibition_id: New exhibition soft-link; re-resolves exhibition_title.
            gallery_id: New gallery soft-link; re-resolves gallery_title and floor.
            interaction_type: New interaction_type.
            journeymaker_storyline: New journeymaker storyline.
            engagement_rating: New 1 to 5 rating.
            family_friendly: New family-friendly flag.
            observations: New observations text.
            questions: New questions text.
            tags: New tags list, normalized to lowercase.
            status: New status; final requires observations, questions, or at least one photo.

        Returns:
            Dictionary with the updated note.
        """
        note = self.config.notes.get(note_id)
        if note is None:
            return self._error("not_found", "Note not found.")

        if title is not None and not str(title).strip():
            return self._error("validation_error", "title is required.")
        if interaction_type is not None and interaction_type not in INTERACTION_TYPES:
            return self._error("validation_error", "Invalid interaction_type.")
        if journeymaker_storyline is not None and journeymaker_storyline not in JOURNEYMAKER_STORYLINES:
            return self._error("validation_error", "Invalid journeymaker_storyline.")
        if engagement_rating is not None and (engagement_rating < 1 or engagement_rating > 5):
            return self._error("validation_error", "engagement_rating must be between 1 and 5.")
        if status is not None and status not in ("draft", "final"):
            return self._error("validation_error", "status must be draft or final.")
        if observed_at is not None:
            if not self._is_iso_datetime(observed_at):
                return self._error("validation_error", "observed_at must be an ISO-8601 timestamp.")
            if observed_at > self._now():
                return self._error("validation_error", "observed_at cannot be in the future.")
        if status == "final":
            prospective_obs = observations if observations is not None else note.observations
            prospective_q = questions if questions is not None else note.questions
            if not (prospective_obs or "").strip() and not (prospective_q or "").strip() and self._photo_count(note.id) == 0:
                return self._error("validation_error", "Final status requires observations, questions, or at least one photo.")

        warnings: List[str] = []
        if title is not None:
            note.title = str(title).strip()
        if observed_at is not None:
            note.observed_at = observed_at
        if artwork_id is not None:
            note.artwork_id = artwork_id
            aw = self.config.artworks.get(artwork_id)
            if aw is None:
                note.artwork_title = None
                warnings.append(f"artwork_id {artwork_id} not found; artwork_title left null.")
            else:
                note.artwork_title = aw.title
        if exhibition_id is not None:
            note.exhibition_id = exhibition_id
            ex = self.config.exhibitions.get(exhibition_id)
            if ex is None:
                note.exhibition_title = None
                warnings.append(f"exhibition_id {exhibition_id} not found; exhibition_title left null.")
            else:
                note.exhibition_title = ex.title
        if gallery_id is not None:
            note.gallery_id = gallery_id
            g = self.config.galleries.get(gallery_id)
            if g is None:
                note.gallery_title = None
                note.floor = None
                warnings.append(f"gallery_id {gallery_id} not found; gallery_title left null.")
            else:
                note.gallery_title = g.title
                note.floor = g.floor
        if interaction_type is not None:
            note.interaction_type = interaction_type
        if journeymaker_storyline is not None:
            note.journeymaker_storyline = journeymaker_storyline
        if engagement_rating is not None:
            note.engagement_rating = engagement_rating
        if family_friendly is not None:
            note.family_friendly = family_friendly
        if observations is not None:
            note.observations = observations
        if questions is not None:
            note.questions = questions
        if tags is not None:
            note.tags = self._normalize_tags(tags)
        if status is not None:
            note.status = status
        note.updated_at = self._now()

        result: dict = {"note": self._note_dict(note)}
        if warnings:
            result["warning"] = "; ".join(warnings)
        return result

    @tool
    def delete_note(self, note_id: str) -> dict:
        """Permanently remove a Note, cascade its Photos, and clear stop links.

        Args:
            note_id: UUID of the note to delete.

        Returns:
            Dictionary with deleted true and the note id.
        """
        if note_id not in self.config.notes:
            return self._error("not_found", "Note not found.")
        del self.config.notes[note_id]
        self.config.photos = [p for p in self.config.photos if p.note_id != note_id]
        for s in self.config.itinerary_stops:
            if s.note_id == note_id:
                s.note_id = None
        return {"deleted": True, "id": note_id}

    # -- photos ------------------------------------------------------------
    @tool
    def add_photo(self, note_id: str, mime_type: str, width: int = 0, height: int = 0,
                  size_bytes: int = 0, captured_at: Optional[str] = None,
                  latitude: Optional[float] = None, longitude: Optional[float] = None,
                  orientation: Optional[str] = None, alt_text: Optional[str] = None,
                  image_data: Optional[str] = None) -> dict:
        """Simulate a camera capture attached to a Note.

        Args:
            note_id: UUID of the Note to attach the photo to.
            mime_type: MIME type of the capture; must start with image/.
            width: Pixel width.
            height: Pixel height.
            size_bytes: File size in bytes.
            captured_at: ISO-8601 capture time; defaults to now.
            latitude: Capture latitude.
            longitude: Capture longitude.
            orientation: Orientation label.
            alt_text: Accessibility alt text.
            image_data: Optional base64 data URL.

        Returns:
            Dictionary with the created photo.
        """
        note = self.config.notes.get(note_id)
        if note is None:
            return self._error("not_found", "Note not found.")
        if mime_type is None or not str(mime_type).startswith("image/"):
            return self._error("validation_error", "mime_type must start with 'image/'.")
        if width is not None and width < 0:
            return self._error("validation_error", "width must be non-negative.")
        if height is not None and height < 0:
            return self._error("validation_error", "height must be non-negative.")
        if size_bytes is not None and size_bytes < 0:
            return self._error("validation_error", "size_bytes must be non-negative.")
        if self._photo_count(note_id) >= 12:
            return self._error("validation_error", "Photo limit of 12 per note exceeded.")
        if captured_at is None:
            captured_at = self._now()
        else:
            if not self._is_iso_datetime(captured_at):
                return self._error("validation_error", "captured_at must be an ISO-8601 timestamp.")

        self.config.photo_seq += 1
        photo_id = f"ph-{self.config.photo_seq}"
        ext_map = {
            "image/jpeg": ".jpg",
            "image/png": ".png",
            "image/gif": ".gif",
            "image/webp": ".webp",
            "image/heic": ".heic",
        }
        ext = ext_map.get(str(mime_type).lower(), ".img")
        filename = f"IMG_{self.config.photo_seq:03d}{ext}"
        photo = Photo(
            id=photo_id,
            note_id=note_id,
            filename=filename,
            mime_type=mime_type,
            width=width or 0,
            height=height or 0,
            size_bytes=size_bytes or 0,
            captured_at=captured_at,
            latitude=latitude,
            longitude=longitude,
            orientation=orientation,
            alt_text=alt_text or "",
            image_data=image_data,
            created_at=self._now(),
        )
        self.config.photos.append(photo)
        note.photo_count += 1
        return {"photo": photo.model_dump()}

    @tool
    def remove_photo(self, note_id: str, photo_id: str) -> dict:
        """Remove a Photo from a Note, decrementing the note's photo_count.

        Args:
            note_id: UUID of the owning Note.
            photo_id: UUID of the Photo to remove.

        Returns:
            Dictionary with removed true.
        """
        note = self.config.notes.get(note_id)
        if note is None:
            return self._error("not_found", "Note not found.")
        idx = None
        for i, p in enumerate(self.config.photos):
            if p.id == photo_id and p.note_id == note_id:
                idx = i
                break
        if idx is None:
            return self._error("not_found", "Photo not found.")
        self.config.photos.pop(idx)
        if note.photo_count > 0:
            note.photo_count -= 1
        return {"removed": True}

    @tool
    def export_notes(self, format: str = "json") -> dict:
        """Export the full field notebook as JSON.

        Args:
            format: Export format; only json is supported.

        Returns:
            Dictionary with exported_at and full notes with photos.
        """
        if format != "json":
            return self._error("invalid_request", "Unsupported export format.")
        notes = sorted(self.config.notes.values(), key=lambda n: (n.observed_at, n.id), reverse=True)
        entries: List[dict] = []
        for n in notes:
            entries.append({
                "note": self._note_dict(n),
                "photos": [p.model_dump() for p in self._photos_for_note(n.id)],
            })
        return {"exported_at": self._now(), "notes": entries}

    # -- itineraries -------------------------------------------------------
    @tool
    def create_itinerary(self, title: str, visit_date: str, notes: Optional[str] = None) -> dict:
        """Create a planned museum visit with a required date.

        Args:
            title: Required itinerary title.
            visit_date: Required visit date in YYYY-MM-DD.
            notes: Optional planning notes.

        Returns:
            Dictionary with the created itinerary.
        """
        if title is None or not str(title).strip():
            return self._error("validation_error", "title and visit_date are required.")
        if visit_date is None or not self._is_iso_date(visit_date):
            return self._error("validation_error", "visit_date must be a valid YYYY-MM-DD date.")
        self.config.itinerary_seq += 1
        it_id = f"it-{self.config.itinerary_seq}"
        itinerary = Itinerary(
            id=it_id,
            title=str(title).strip(),
            visit_date=visit_date,
            notes=notes,
            created_at=self._now(),
            updated_at=self._now(),
            stop_count=0,
            completed_stop_count=0,
        )
        self.config.itineraries[it_id] = itinerary
        return {"itinerary": itinerary.model_dump()}

    @tool
    def get_itinerary(self, itinerary_id: str) -> dict:
        """Read back an Itinerary with stops ordered by position.

        Args:
            itinerary_id: UUID of the itinerary.

        Returns:
            Dictionary with the itinerary and its stops.
        """
        it = self.config.itineraries.get(itinerary_id)
        if it is None:
            return self._error("not_found", "Itinerary not found.")
        return {"itinerary": self._itinerary_dict(it)}

    @tool
    def list_itineraries(self, date_from: Optional[str] = None, date_to: Optional[str] = None) -> dict:
        """List planned itineraries, optionally filtered by visit date.

        Args:
            date_from: Return only itineraries with visit_date on or after this date.
            date_to: Return only itineraries with visit_date on or before this date.

        Returns:
            Dictionary with itinerary summaries (no stop detail).
        """
        its = list(self.config.itineraries.values())
        if date_from is not None:
            its = [i for i in its if i.visit_date >= date_from]
        if date_to is not None:
            its = [i for i in its if i.visit_date <= date_to]
        its.sort(key=lambda i: (i.visit_date, i.id), reverse=True)
        summaries: List[dict] = []
        for i in its:
            self._recompute_itinerary_counts(i.id)
            d = i.model_dump()
            summaries.append({
                "id": d["id"],
                "title": d["title"],
                "visit_date": d["visit_date"],
                "notes": d["notes"],
                "stop_count": d["stop_count"],
                "completed_stop_count": d["completed_stop_count"],
            })
        return {"itineraries": summaries}

    @tool
    def add_itinerary_stop(self, itinerary_id: str, target_type: str, target_id: str,
                           planned_arrival_at: Optional[str] = None, duration_minutes: int = 45,
                           notes: Optional[str] = None) -> dict:
        """Append an ordered stop to an Itinerary referencing a museum resource or station.

        Args:
            itinerary_id: UUID of the itinerary to append to.
            target_type: One of artwork, exhibition, gallery, tour, interactive_station.
            target_id: Museum resource integer id (passed as string) or interactive station key.
            planned_arrival_at: ISO-8601 planned arrival; should fall on the visit date.
            duration_minutes: Planned duration in minutes.
            notes: Optional stop-level notes.

        Returns:
            Dictionary with the created stop (and a warning when planned arrival is off-date).
        """
        it = self.config.itineraries.get(itinerary_id)
        if it is None:
            return self._error("not_found", "Itinerary not found.")
        if target_type not in TARGET_TYPES:
            return self._error("validation_error", "Invalid target_type.")
        if duration_minutes is None or duration_minutes < 0:
            return self._error("validation_error", "duration_minutes must be non-negative.")

        target_title: Optional[str] = None
        resolved_target_id: Union[int, str]
        if target_type == "interactive_station":
            station = self.config.interactive_stations.get(str(target_id))
            if station is None:
                return self._error("not_found", "Target resource not found.")
            target_title = station.name
            resolved_target_id = str(target_id)
        else:
            try:
                tid = int(str(target_id))
            except (TypeError, ValueError):
                return self._error("not_found", "Target resource not found.")
            resolved_target_id = tid
            if target_type == "artwork":
                res = self.config.artworks.get(tid)
            elif target_type == "exhibition":
                res = self.config.exhibitions.get(tid)
            elif target_type == "gallery":
                res = self.config.galleries.get(tid)
            else:  # tour
                res = self.config.tours.get(tid)
            if res is None:
                return self._error("not_found", "Target resource not found.")
            target_title = res.title

        warning = None
        if planned_arrival_at is not None:
            if not self._is_iso_datetime(planned_arrival_at):
                return self._error("validation_error", "planned_arrival_at must be an ISO-8601 timestamp.")
            if planned_arrival_at[:10] != it.visit_date:
                warning = "planned_arrival_at is not on the itinerary visit_date."

        self.config.stop_seq += 1
        stop_id = f"st-{self.config.stop_seq}"
        position = len(self._stops_for_itinerary(itinerary_id))
        stop = ItineraryStop(
            id=stop_id,
            itinerary_id=itinerary_id,
            position=position,
            target_type=target_type,
            target_id=resolved_target_id,
            target_title=target_title,
            planned_arrival_at=planned_arrival_at,
            duration_minutes=duration_minutes,
            status="planned",
            visited_at=None,
            note_id=None,
            notes=notes,
        )
        self.config.itinerary_stops.append(stop)
        self._recompute_itinerary_counts(itinerary_id)
        it.updated_at = self._now()
        result: dict = {"stop": stop.model_dump()}
        if warning:
            result["warning"] = warning
        return result

    @tool
    def reorder_itinerary_stops(self, itinerary_id: str, ordered_ids: List[str]) -> dict:
        """Renumber an Itinerary's stops into a user-specified order.

        Args:
            itinerary_id: UUID of the itinerary.
            ordered_ids: UUIDs of all stops in the desired order.

        Returns:
            Dictionary with the reordered stops array.
        """
        it = self.config.itineraries.get(itinerary_id)
        if it is None:
            return self._error("not_found", "Itinerary not found.")
        stops = self._stops_for_itinerary(itinerary_id)
        stop_ids = sorted(s.id for s in stops)
        ordered = [str(x) for x in (ordered_ids or [])]
        if sorted(ordered) != stop_ids:
            return self._error("invalid_request", "ordered_ids must contain exactly the itinerary's stop ids.")
        by_id = {s.id: s for s in stops}
        for position, sid in enumerate(ordered):
            by_id[sid].position = position
        self._recompute_itinerary_counts(itinerary_id)
        it.updated_at = self._now()
        return {"stops": [by_id[sid].model_dump() for sid in ordered]}

    @tool
    def update_itinerary_stop(self, stop_id: str, planned_arrival_at: Optional[str] = None,
                              duration_minutes: Optional[int] = None, notes: Optional[str] = None,
                              status: Optional[str] = None) -> dict:
        """Partially update a stop's timing, notes, or status (planned or skipped only).

        Args:
            stop_id: UUID of the stop to update.
            planned_arrival_at: New ISO-8601 planned arrival.
            duration_minutes: New planned duration in minutes.
            notes: New stop-level notes.
            status: New status; only planned or skipped is allowed here.

        Returns:
            Dictionary with the updated stop (and a warning when planned arrival is off-date).
        """
        stop = None
        for s in self.config.itinerary_stops:
            if s.id == stop_id:
                stop = s
                break
        if stop is None:
            return self._error("not_found", "Stop not found.")
        if status is not None and status not in ("planned", "skipped"):
            if status == "visited":
                return self._error("validation_error", "update_itinerary_stop cannot set status to visited.")
            return self._error("validation_error", "status must be planned or skipped.")
        if duration_minutes is not None and duration_minutes < 0:
            return self._error("validation_error", "duration_minutes must be non-negative.")

        warning = None
        if planned_arrival_at is not None:
            if not self._is_iso_datetime(planned_arrival_at):
                return self._error("validation_error", "planned_arrival_at must be an ISO-8601 timestamp.")
            it = self.config.itineraries.get(stop.itinerary_id)
            if it is not None and planned_arrival_at[:10] != it.visit_date:
                warning = "planned_arrival_at is not on the itinerary visit_date."

        if planned_arrival_at is not None:
            stop.planned_arrival_at = planned_arrival_at
        if duration_minutes is not None:
            stop.duration_minutes = duration_minutes
        if notes is not None:
            stop.notes = notes
        if status is not None:
            stop.status = status
            if status != "visited":
                stop.visited_at = None
        self._recompute_itinerary_counts(stop.itinerary_id)
        it2 = self.config.itineraries.get(stop.itinerary_id)
        if it2 is not None:
            it2.updated_at = self._now()
        result: dict = {"stop": stop.model_dump()}
        if warning:
            result["warning"] = warning
        return result

    @tool
    def mark_itinerary_stop_visited(self, stop_id: str, visited_at: Optional[str] = None,
                                    note_id: Optional[str] = None) -> dict:
        """Record that a planned stop was actually visited.

        Args:
            stop_id: UUID of the stop to mark visited.
            visited_at: ISO-8601 visit time; defaults to now.
            note_id: Optional UUID of the Note documenting the visit; must exist.

        Returns:
            Dictionary with the updated stop.
        """
        stop = None
        for s in self.config.itinerary_stops:
            if s.id == stop_id:
                stop = s
                break
        if stop is None:
            return self._error("not_found", "Stop not found.")
        if visited_at is None:
            visited_at = self._now()
        else:
            if not self._is_iso_datetime(visited_at):
                return self._error("validation_error", "visited_at must be an ISO-8601 timestamp.")
        if note_id is not None and note_id not in self.config.notes:
            return self._error("not_found", "Linked note not found.")
        stop.status = "visited"
        stop.visited_at = visited_at
        if note_id is not None:
            stop.note_id = note_id
        self._recompute_itinerary_counts(stop.itinerary_id)
        it = self.config.itineraries.get(stop.itinerary_id)
        if it is not None:
            it.updated_at = self._now()
        return {"stop": stop.model_dump()}

    @tool
    def remove_itinerary_stop(self, itinerary_id: str, stop_id: str) -> dict:
        """Remove one stop from an Itinerary and renumber the remaining stops.

        Args:
            itinerary_id: UUID of the itinerary.
            stop_id: UUID of the stop to remove.

        Returns:
            Dictionary with removed true.
        """
        it = self.config.itineraries.get(itinerary_id)
        if it is None:
            return self._error("not_found", "Itinerary not found.")
        idx = None
        for i, s in enumerate(self.config.itinerary_stops):
            if s.id == stop_id and s.itinerary_id == itinerary_id:
                idx = i
                break
        if idx is None:
            return self._error("not_found", "Stop not found.")
        self.config.itinerary_stops.pop(idx)
        remaining = self._stops_for_itinerary(itinerary_id)
        for position, s in enumerate(sorted(remaining, key=lambda x: (x.position, x.id))):
            s.position = position
        self._recompute_itinerary_counts(itinerary_id)
        it.updated_at = self._now()
        return {"removed": True}

    @tool
    def delete_itinerary(self, itinerary_id: str) -> dict:
        """Permanently delete an Itinerary and its stops (not linked Notes).

        Args:
            itinerary_id: UUID of the itinerary to delete.

        Returns:
            Dictionary with deleted true and the itinerary id.
        """
        if itinerary_id not in self.config.itineraries:
            return self._error("not_found", "Itinerary not found.")
        del self.config.itineraries[itinerary_id]
        self.config.itinerary_stops = [s for s in self.config.itinerary_stops if s.itinerary_id != itinerary_id]
        return {"deleted": True, "id": itinerary_id}

    @tool
    def export_itinerary(self, itinerary_id: str) -> dict:
        """Export a complete itinerary JSON with stops and linked note titles.

        Args:
            itinerary_id: UUID of the itinerary to export.

        Returns:
            Dictionary with the full itinerary payload.
        """
        it = self.config.itineraries.get(itinerary_id)
        if it is None:
            return self._error("not_found", "Itinerary not found.")
        d = self._itinerary_dict(it, include_stops=True)
        linked_titles: List[str] = []
        for s in d["stops"]:
            if s["note_id"] is not None:
                note = self.config.notes.get(s["note_id"])
                if note is not None and note.title not in linked_titles:
                    linked_titles.append(note.title)
        d["linked_note_titles"] = linked_titles
        return {"itinerary": d}


TOOL_CLASS = AICFieldNotes
