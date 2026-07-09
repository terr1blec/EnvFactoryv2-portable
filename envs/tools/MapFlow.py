from pydantic import BaseModel, Field
from typing import Dict, List, Optional, Any

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Database Schema
# ---------------------------------------------------------------------------

class ApiKey(BaseModel):
    """An API key used to authenticate requests."""
    api_key: str = Field(..., pattern=r"^key_.+", description="Unique API key identifier (prefix key_).")
    project_id: str = Field(..., description="Owning project ID.")
    key_value: str = Field(..., description="The actual API key string (shown only once on creation).")
    restrictions: Optional[dict] = Field(default=None, description="Application/API/IP restrictions (nullable).")
    is_active: bool = Field(default=True, description="Whether the key can authenticate requests.")
    created_at: str = Field(..., description="Creation timestamp (ISO 8601).")


class Project(BaseModel):
    """A project that owns API keys and has daily quota limits."""
    project_id: str = Field(..., pattern=r"^proj_.+", description="Unique project identifier (prefix proj_).")
    name: str = Field(..., min_length=1, max_length=200, description="Project display name (unique, 1-200 chars).")
    daily_quota_used: int = Field(default=0, ge=0, description="Total API calls today.")
    daily_quota_limit: int = Field(default=2500, ge=1, le=100000, description="Max calls per day (1-100000).")
    created_at: str = Field(..., description="Creation timestamp (ISO 8601).")


class GeocodingResult(BaseModel):
    """The result of a forward or reverse geocode operation."""
    formatted_address: str = Field(..., description="Human-readable address.")
    place_id: str = Field(..., pattern=r"^ChIJ", description="Unique place identifier (prefix ChIJ).")
    latitude: float = Field(..., ge=-90, le=90, description="Latitude in decimal degrees (-90 to 90).")
    longitude: float = Field(..., ge=-180, le=180, description="Longitude in decimal degrees (-180 to 180).")
    location_type: str = Field(..., pattern=r"^(ROOFTOP|RANGE_INTERPOLATED|GEOMETRIC_CENTER|APPROXIMATE)$",
                               description="Precision: ROOFTOP, RANGE_INTERPOLATED, GEOMETRIC_CENTER, APPROXIMATE.")
    viewport_southwest_lat: float = Field(..., description="Viewport southwest corner latitude.")
    viewport_southwest_lng: float = Field(..., description="Viewport southwest corner longitude.")
    viewport_northeast_lat: float = Field(..., description="Viewport northeast corner latitude.")
    viewport_northeast_lng: float = Field(..., description="Viewport northeast corner longitude.")
    address_components: list[dict] = Field(default_factory=list, max_length=20,
                                           description="List of {long_name, short_name, types} objects (max 20).")
    plus_code_global: Optional[str] = Field(default=None, description="Global plus code (e.g. 849VCWC8+R9), nullable.")
    plus_code_compound: Optional[str] = Field(default=None, description="Compound plus code, nullable.")
    partial_match: bool = Field(default=False, description="Whether match was partial.")


class Place(BaseModel):
    """A detailed place object with location, contact, and amenity information."""
    place_id: str = Field(..., pattern=r"^ChIJ", description="Unique place identifier (prefix ChIJ).")
    display_name: str = Field(..., max_length=256, description="Localized place name (max 256 chars).")
    display_name_language: str = Field(default="en", description="BCP-47 language tag of display name.")
    types: list[str] = Field(default_factory=list, max_length=10, description="Place type categories (max 10).")
    primary_type: str = Field(default="", description="Most significant type.")
    national_phone_number: Optional[str] = Field(default=None, description="Phone in national format, nullable.")
    international_phone_number: Optional[str] = Field(default=None, description="Phone in international format, nullable.")
    formatted_address: str = Field(..., max_length=1024, description="Full human-readable address (max 1024 chars).")
    short_formatted_address: str = Field(default="", max_length=256, description="Short address (max 256 chars).")
    latitude: float = Field(..., description="Latitude in decimal degrees.")
    longitude: float = Field(..., description="Longitude in decimal degrees.")
    rating: Optional[float] = Field(default=None, ge=1.0, le=5.0, description="Average user rating (1.0-5.0), nullable.")
    user_rating_count: int = Field(default=0, ge=0, description="Number of ratings (>=0).")
    google_maps_uri: Optional[str] = Field(default=None, description="Google Maps page URL, nullable.")
    website_uri: Optional[str] = Field(default=None, description="Place's website URL, nullable.")
    price_level: Optional[str] = Field(default=None,
                                       pattern=r"^(FREE|INEXPENSIVE|MODERATE|EXPENSIVE|VERY_EXPENSIVE)$",
                                       description="Price category: FREE, INEXPENSIVE, MODERATE, EXPENSIVE, VERY_EXPENSIVE, nullable.")
    business_status: str = Field(default="OPERATIONAL",
                                 pattern=r"^(OPERATIONAL|CLOSED_TEMPORARILY|CLOSED_PERMANENTLY)$",
                                 description="OPERATIONAL, CLOSED_TEMPORARILY, CLOSED_PERMANENTLY.")
    utc_offset_minutes: int = Field(default=0, ge=-720, le=840, description="UTC offset in minutes (-720 to +840).")
    open_now: bool = Field(default=True, description="Whether currently open.")
    weekday_descriptions: list[str] = Field(default_factory=list, max_length=7, description="Opening hours per day (max 7).")
    dine_in: bool = Field(default=False, description="Supports dine-in.")
    takeout: bool = Field(default=False, description="Supports takeout.")
    delivery: bool = Field(default=False, description="Supports delivery.")
    curbside_pickup: bool = Field(default=False, description="Supports curbside pickup.")
    reservable: bool = Field(default=False, description="Accepts reservations.")
    serves_breakfast: bool = Field(default=False, description="Serves breakfast.")
    serves_lunch: bool = Field(default=False, description="Serves lunch.")
    serves_dinner: bool = Field(default=False, description="Serves dinner.")
    serves_beer: bool = Field(default=False, description="Serves beer.")
    serves_wine: bool = Field(default=False, description="Serves wine.")
    serves_vegetarian: bool = Field(default=False, description="Vegetarian options.")
    wheelchair_accessible_entrance: bool = Field(default=False, description="Wheelchair accessible entrance.")
    wheelchair_accessible_parking: bool = Field(default=False, description="Wheelchair accessible parking.")
    wheelchair_accessible_restroom: bool = Field(default=False, description="Wheelchair accessible restroom.")
    wheelchair_accessible_seating: bool = Field(default=False, description="Wheelchair accessible seating.")
    ev_charging_stations: bool = Field(default=False, description="Has EV charging stations.")
    plus_code_global: Optional[str] = Field(default=None, description="Global plus code, nullable.")
    plus_code_compound: Optional[str] = Field(default=None, description="Compound plus code, nullable.")


class PlaceReview(BaseModel):
    """A user-submitted review for a place."""
    review_id: str = Field(..., pattern=r"^rev_", description="Review identifier (prefix rev_).")
    place_id: str = Field(..., description="Associated place ID.")
    author_name: str = Field(..., min_length=1, max_length=100, description="Reviewer display name (1-100 chars).")
    author_uri: Optional[str] = Field(default=None, description="Reviewer profile URL, nullable.")
    author_photo_uri: Optional[str] = Field(default=None, description="Reviewer photo URL, nullable.")
    rating: float = Field(..., ge=1.0, le=5.0, description="Star rating (1.0-5.0).")
    text: Optional[str] = Field(default=None, max_length=5000, description="Review text (max 5000 chars), nullable.")
    original_text: Optional[str] = Field(default=None, description="Original language text, nullable.")
    publish_time: str = Field(..., description="When published (ISO 8601).")
    relative_time_description: str = Field(..., max_length=100, description="e.g. 'a month ago' (max 100 chars).")


class PlacePhoto(BaseModel):
    """A photo associated with a place."""
    photo_reference: str = Field(..., pattern=r"^photo_", description="Reference for fetching photo (prefix photo_).")
    place_id: str = Field(..., description="Associated place ID.")
    width_px: int = Field(..., ge=1, le=4800, description="Maximum width (1-4800).")
    height_px: int = Field(..., ge=1, le=4800, description="Maximum height (1-4800).")
    author_name: Optional[str] = Field(default=None, description="Photographer name, nullable.")
    author_uri: Optional[str] = Field(default=None, description="Photographer URI, nullable.")


class Route(BaseModel):
    """A computed route between an origin and destination."""
    route_id: str = Field(..., pattern=r"^rte_", description="Route identifier (prefix rte_).")
    distance_meters: int = Field(..., ge=0, description="Total distance in meters.")
    duration_seconds: int = Field(..., ge=0, description="Total duration without traffic.")
    duration_in_traffic_seconds: Optional[int] = Field(default=None, ge=0, description="Duration with traffic, nullable.")
    polyline_encoded: str = Field(..., max_length=10000, description="Encoded polyline path (max 10000 chars).")
    travel_mode: str = Field(..., pattern=r"^(DRIVE|WALK|BICYCLE|TRANSIT|TWO_WHEELER)$",
                             description="Mode of transport: DRIVE, WALK, BICYCLE, TRANSIT, TWO_WHEELER.")
    legs: list[dict] = Field(default_factory=list, max_length=10, description="Array of RouteLeg objects (max 10).")
    toll_info: Optional[dict] = Field(default=None, description="Estimated toll costs, nullable.")
    warnings: list[str] = Field(default_factory=list, description="Route warnings.")


class RouteLeg(BaseModel):
    """A single leg of a route between two waypoints."""
    distance_meters: int = Field(..., ge=0, description="Leg distance in meters.")
    duration_seconds: int = Field(..., ge=0, description="Leg duration in seconds.")
    start_address: str = Field(..., max_length=1024, description="Human-readable start address (max 1024 chars).")
    end_address: str = Field(..., max_length=1024, description="Human-readable end address (max 1024 chars).")
    start_location_lat: float = Field(..., ge=-90, le=90, description="Start latitude (-90 to 90).")
    start_location_lng: float = Field(..., ge=-180, le=180, description="Start longitude (-180 to 180).")
    end_location_lat: float = Field(..., ge=-90, le=90, description="End latitude (-90 to 90).")
    end_location_lng: float = Field(..., ge=-180, le=180, description="End longitude (-180 to 180).")
    steps: list[dict] = Field(default_factory=list, description="Array of RouteStep objects.")


class ElevationResult(BaseModel):
    """Elevation data for a single geographic point."""
    latitude: float = Field(..., description="Point latitude.")
    longitude: float = Field(..., description="Point longitude.")
    elevation_meters: float = Field(..., description="Elevation in meters above sea level.")
    resolution_meters: float = Field(..., ge=0, description="Data point resolution (>=0).")


class TimeZoneResult(BaseModel):
    """Time zone information for a geographic location at a given timestamp."""
    time_zone_id: str = Field(..., description="IANA timezone ID, e.g. America/New_York.")
    time_zone_name: str = Field(..., description="Localized name, e.g. Eastern Daylight Time.")
    dst_offset_seconds: int = Field(..., description="DST offset from UTC.")
    raw_offset_seconds: int = Field(..., description="Standard offset from UTC.")
    total_offset_seconds: int = Field(..., description="Total offset (raw + DST).")


class SnappedPoint(BaseModel):
    """A GPS point snapped to the nearest road."""
    original_index: int = Field(..., ge=0, description="Index in the original request.")
    latitude: float = Field(..., description="Snapped point latitude.")
    longitude: float = Field(..., description="Snapped point longitude.")
    place_id: Optional[str] = Field(default=None, pattern=r"^ChIJ", description="Place ID of nearest road, nullable.")
    snapped_distance_meters: float = Field(..., ge=0, description="Distance from original to snapped point.")


class AutocompleteSuggestion(BaseModel):
    """A suggestion returned by the Places Autocomplete API."""
    place_id: Optional[str] = Field(default=None, pattern=r"^ChIJ",
                                    description="Place ID (if place prediction), nullable.")
    text: str = Field(..., max_length=500, description="Full prediction text (max 500 chars).")
    main_text: str = Field(..., max_length=256, description="Primary text (e.g. place name, max 256 chars).")
    secondary_text: str = Field(default="", max_length=256, description="Secondary text (e.g. address, max 256 chars).")
    types: list[str] = Field(default_factory=list, description="Place types.")
    distance_meters: Optional[int] = Field(default=None, ge=0, description="Distance from origin, nullable.")
    is_query_prediction: bool = Field(default=False, description="Whether query prediction.")


class MapFlowScenario(BaseModel):
    """Top-level scenario model holding the full MapFlow environment state."""
    current_time: str = Field(default="2024-01-01T00:00:00Z", description="Current time as an ISO-8601 string.")
    api_status: str = Field(default="OK", description="Overall API health status.")
    api_status_message: str = Field(default="All systems operational.", description="Status detail message.")

    projects: Dict[str, Project] = Field(default_factory=dict, description="Projects keyed by project ID.")
    api_keys: Dict[str, ApiKey] = Field(default_factory=dict, description="API keys keyed by key ID.")

    geocoding_results: Dict[str, GeocodingResult] = Field(default_factory=dict,
                                                          description="Geocoding results keyed by place ID.")
    places: Dict[str, Place] = Field(default_factory=dict, description="Places keyed by place ID.")
    reviews: Dict[str, PlaceReview] = Field(default_factory=dict, description="Reviews keyed by review ID.")
    photos: Dict[str, PlacePhoto] = Field(default_factory=dict, description="Photos keyed by photo reference.")
    routes: Dict[str, Route] = Field(default_factory=dict, description="Routes keyed by route ID.")
    elevation_results: List[ElevationResult] = Field(default_factory=list, description="Stored elevation results.")
    timezone_results: Dict[str, TimeZoneResult] = Field(default_factory=dict,
                                                        description="Time zone results keyed by coordinate key.")
    snapped_points: List[SnappedPoint] = Field(default_factory=list, description="Stored snapped road points.")
    autocomplete_suggestions: List[AutocompleteSuggestion] = Field(default_factory=list,
                                                                   description="Stored autocomplete suggestions.")

    # Counters for ID generation (not underscored per requirements)
    project_counter: int = Field(default=0, ge=0, description="Counter for project ID generation.")
    api_key_counter: int = Field(default=0, ge=0, description="Counter for API key ID generation.")
    place_id_counter: int = Field(default=0, ge=0, description="Counter for place ID generation.")
    review_counter: int = Field(default=0, ge=0, description="Counter for review ID generation.")
    photo_counter: int = Field(default=0, ge=0, description="Counter for photo reference generation.")
    route_counter: int = Field(default=0, ge=0, description="Counter for route ID generation.")


DATABASE_SCHEMA = [
    ApiKey, Project, GeocodingResult, Place, PlaceReview, PlacePhoto,
    Route, RouteLeg, ElevationResult, TimeZoneResult, SnappedPoint,
    AutocompleteSuggestion, MapFlowScenario
]

# ---------------------------------------------------------------------------
# Environment Class
# ---------------------------------------------------------------------------

class MapFlow:
    """A geospatial and location services platform modelled on Google Maps Platform.

    Provides geocoding, places search, directions/routes, elevation,
    time zone, and road snapping.
    """

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = MapFlowScenario(**config)

    # ------------------------------------------------------------------ #
    #  Internal helpers
    # ------------------------------------------------------------------ #

    def _next_project_id(self) -> str:
        self.config.project_counter += 1
        return f"proj_{self.config.project_counter}"

    def _next_api_key_id(self) -> str:
        self.config.api_key_counter += 1
        return f"key_{self.config.api_key_counter}"

    def _next_place_id(self) -> str:
        self.config.place_id_counter += 1
        return f"ChIJ{self.config.place_id_counter}"

    def _next_review_id(self) -> str:
        self.config.review_counter += 1
        return f"rev_{self.config.review_counter}"

    def _next_photo_ref(self) -> str:
        self.config.photo_counter += 1
        return f"photo_{self.config.photo_counter}"

    def _next_route_id(self) -> str:
        self.config.route_counter += 1
        return f"rte_{self.config.route_counter}"

    def _increment_quota(self, project_id: str) -> None:
        """Increment the daily quota usage for a project."""
        if project_id in self.config.projects:
            self.config.projects[project_id].daily_quota_used += 1

    def _check_quota(self, project_id: str) -> bool:
        """Return True if the project has remaining quota."""
        proj = self.config.projects.get(project_id)
        if proj is None:
            return False
        return proj.daily_quota_used < proj.daily_quota_limit

    def _resolve_coordinates(self, location: dict) -> tuple:
        """Helper to extract lat/lng from a location dict that may contain
        'address', 'place_id', or {'latitude', 'longitude'}."""
        if "latitude" in location and "longitude" in location:
            return float(location["latitude"]), float(location["longitude"])
        if "place_id" in location:
            pid = location["place_id"]
            geo = self.config.geocoding_results.get(pid)
            if geo:
                return geo.latitude, geo.longitude
            place = self.config.places.get(pid)
            if place:
                return place.latitude, place.longitude
        # Fallback: generate coordinates from a string hash of the address
        addr = location.get("address", str(location))
        h = hash(addr) & 0x7FFFFFFF
        lat = (h % 180) - 90 + (h % 100) / 100.0
        lng = ((h // 180) % 360) - 180 + (h % 50) / 100.0
        return round(lat, 6), round(lng, 6)

    def _make_geocoding_result(self, address: str, lat: float, lng: float,
                               location_type: str = "APPROXIMATE",
                               partial: bool = False) -> GeocodingResult:
        """Build a GeocodingResult and cache it."""
        place_id = self._next_place_id()
        result = GeocodingResult(
            formatted_address=address,
            place_id=place_id,
            latitude=lat,
            longitude=lng,
            location_type=location_type,
            viewport_southwest_lat=lat - 0.01,
            viewport_southwest_lng=lng - 0.01,
            viewport_northeast_lat=lat + 0.01,
            viewport_northeast_lng=lng + 0.01,
            address_components=[{"long_name": address, "short_name": address, "types": ["premise"]}],
            partial_match=partial,
        )
        self.config.geocoding_results[place_id] = result
        return result

    def _make_place(self, display_name: str, lat: float, lng: float,
                    types: Optional[list] = None, formatted_address: str = "",
                    rating: Optional[float] = None) -> Place:
        """Build a Place, cache it, and return it."""
        place_id = self._next_place_id()
        if not formatted_address:
            formatted_address = f"{display_name}, {lat:.4f}, {lng:.4f}"
        place = Place(
            place_id=place_id,
            display_name=display_name,
            formatted_address=formatted_address,
            latitude=lat,
            longitude=lng,
            types=types or [],
            primary_type=(types or ["establishment"])[0],
            rating=rating,
            user_rating_count=0 if rating is None else max(10, int(rating * 20)),
        )
        self.config.places[place_id] = place
        return place

    # ------------------------------------------------------------------ #
    #  Tools — Projects & API Keys
    # ------------------------------------------------------------------ #

    @tool
    def create_project(self, name: str, daily_quota_limit: int = 2500) -> dict:
        """Creates a new project with daily quota limit.

        Args:
            name: Project display name (1-200 chars, unique).
            daily_quota_limit: Max calls per day (1-100000).

        Returns:
            The newly created Project as a dictionary.
        """
        # Check for duplicate name
        for proj in self.config.projects.values():
            if proj.name == name:
                raise ValueError(f"A project with name '{name}' already exists.")
        project_id = self._next_project_id()
        project = Project(
            project_id=project_id,
            name=name,
            daily_quota_limit=daily_quota_limit,
            created_at=self.config.current_time,
        )
        self.config.projects[project_id] = project
        return project.model_dump()

    @tool
    def get_project(self, project_id: str) -> dict:
        """Returns project details and current quota usage.

        Args:
            project_id: Project ID.

        Returns:
            The Project as a dictionary.
        """
        proj = self.config.projects.get(project_id)
        if proj is None:
            raise ValueError(f"Project '{project_id}' not found.")
        return proj.model_dump()

    @tool
    def list_projects(self) -> dict:
        """Returns all projects.

        Args:
            None.

        Returns:
            A dictionary with a 'projects' key containing a list of project dicts.
        """
        return {"projects": [p.model_dump() for p in self.config.projects.values()]}

    @tool
    def create_api_key(self, project_id: str, restrictions: Optional[dict] = None) -> dict:
        """Creates a new API key under a project.

        Args:
            project_id: Owning project ID.
            restrictions: Application/API/IP restrictions, optional.

        Returns:
            The newly created ApiKey as a dictionary (key_value shown only once).
        """
        if project_id not in self.config.projects:
            raise ValueError(f"Project '{project_id}' not found.")
        api_key_id = self._next_api_key_id()
        key_value = f"AIzaSy{api_key_id.replace('key_', '')}{hash(project_id) & 0xFFFF:04x}"
        api_key = ApiKey(
            api_key=api_key_id,
            project_id=project_id,
            key_value=key_value,
            restrictions=restrictions,
            created_at=self.config.current_time,
        )
        self.config.api_keys[api_key_id] = api_key
        return api_key.model_dump()

    @tool
    def list_api_keys(self, project_id: str) -> dict:
        """Lists all API keys for a project (without secret values).

        Args:
            project_id: Project ID.

        Returns:
            A dictionary with an 'api_keys' key containing a list of key dicts (key_value omitted).
        """
        keys = []
        for k in self.config.api_keys.values():
            if k.project_id == project_id:
                d = k.model_dump()
                d.pop("key_value", None)
                keys.append(d)
        return {"api_keys": keys}

    # ------------------------------------------------------------------ #
    #  Tools — Geocoding
    # ------------------------------------------------------------------ #

    @tool
    def geocode_address(self, address: str, components: Optional[str] = None,
                        region: Optional[str] = None, language: Optional[str] = None,
                        bounds: Optional[str] = None) -> dict:
        """Forward geocoding: converts a human-readable address into geographic coordinates.

        Args:
            address: The street address to geocode.
            components: Component filter like country:US|postal_code:94043.
            region: ccTLD region code for biasing (e.g. us).
            language: BCP-47 language code.
            bounds: Viewport bias as lat,lng|lat,lng.

        Returns:
            A GeocodingResult as a dictionary.
        """
        known = {
            "1600 amphitheatre parkway, mountain view, ca": (37.4223, -122.0848),
            "1 infinite loop, cupertino, ca": (37.3318, -122.0296),
            "times square, new york, ny": (40.7580, -73.9855),
        }
        addr_lower = address.lower().strip()
        if addr_lower in known:
            lat, lng = known[addr_lower]
            location_type = "ROOFTOP"
        else:
            # Deterministic mock coordinates based on address hash
            h = hash(address) & 0x7FFFFFFF
            lat = round(((h % 180) - 90) + (h % 100) / 100.0, 6)
            lng = round(((h // 180) % 360) - 180 + (h % 50) / 100.0, 6)
            location_type = "GEOMETRIC_CENTER"

        result = self._make_geocoding_result(address, lat, lng, location_type=location_type)
        return result.model_dump()

    @tool
    def reverse_geocode(self, latitude: float, longitude: float,
                        result_type: Optional[str] = None,
                        location_type: Optional[str] = None,
                        language: Optional[str] = None) -> dict:
        """Reverse geocoding: converts geographic coordinates into a human-readable address.

        Args:
            latitude: Latitude (-90 to 90).
            longitude: Longitude (-180 to 180).
            result_type: Pipe-separated address types to filter.
            location_type: Filter by precision: ROOFTOP, RANGE_INTERPOLATED, GEOMETRIC_CENTER, APPROXIMATE.
            language: BCP-47 language code.

        Returns:
            A GeocodingResult as a dictionary.
        """
        address = f"{latitude:.4f}, {longitude:.4f}"
        lt = location_type or "APPROXIMATE"
        result = self._make_geocoding_result(address, latitude, longitude, location_type=lt)
        return result.model_dump()

    @tool
    def geocode_place_id(self, place_id: str, language: Optional[str] = None) -> dict:
        """Gets the address for a Place ID.

        Args:
            place_id: The place ID.
            language: BCP-47 language code.

        Returns:
            A GeocodingResult as a dictionary.
        """
        # Check geocoding cache first
        geo = self.config.geocoding_results.get(place_id)
        if geo:
            return geo.model_dump()
        # Check places cache
        place = self.config.places.get(place_id)
        if place:
            result = self._make_geocoding_result(
                place.formatted_address, place.latitude, place.longitude,
                location_type="ROOFTOP"
            )
            return result.model_dump()
        raise ValueError(f"Place ID '{place_id}' not found.")

    # ------------------------------------------------------------------ #
    #  Tools — Places
    # ------------------------------------------------------------------ #

    @tool
    def search_places_text(self, text_query: str, included_type: Optional[str] = None,
                           language_code: Optional[str] = None,
                           region_code: Optional[str] = None,
                           rank_preference: str = "RELEVANCE",
                           max_result_count: int = 10,
                           location_bias: Optional[dict] = None,
                           location_restriction: Optional[dict] = None,
                           price_levels: Optional[list] = None,
                           open_now: Optional[bool] = None,
                           min_rating: Optional[float] = None,
                           strict_type_filtering: bool = False) -> dict:
        """Text Search: returns a list of places matching a text query.

        Args:
            text_query: Natural language search text (max 500 chars).
            included_type: Restrict to a specific place type (e.g. restaurant).
            language_code: BCP-47 language.
            region_code: CLDR region code.
            rank_preference: RELEVANCE or DISTANCE.
            max_result_count: Maximum number of results (1-20).
            location_bias: Circle or rectangle bias.
            location_restriction: Circle or rectangle restriction.
            price_levels: Filter by price levels.
            open_now: Only return places open now.
            min_rating: Minimum rating (0.0-5.0).
            strict_type_filtering: If true, only exact type matches.

        Returns:
            A dict with 'places' (list of Place dicts) and 'next_page_token' (null).
        """
        # Generate mock places based on the query
        count = min(max_result_count, 20)
        places = []
        base_h = hash(text_query) & 0x7FFFFFFF
        for i in range(count):
            h = (base_h + i * 10007) & 0x7FFFFFFF
            lat = round(((h % 180) - 90) + (h % 100) / 100.0, 6)
            lng = round(((h // 180) % 360) - 180 + (h % 50) / 100.0, 6)
            name = f"{text_query.title()} Result {i + 1}"
            ptypes = [included_type] if included_type else ["restaurant", "cafe", "establishment"]
            rating_val = round(3.0 + (h % 20) / 10.0, 1)
            place = self._make_place(
                display_name=name,
                lat=lat,
                lng=lng,
                types=ptypes[:3],
                formatted_address=f"{i + 1} {text_query.title()} Street, City, Region",
                rating=rating_val if not min_rating or rating_val >= min_rating else None,
            )
            places.append(place.model_dump())
        if min_rating:
            places = [p for p in places if p.get("rating") is not None and p["rating"] >= min_rating]
        return {"places": places, "next_page_token": None}

    @tool
    def search_places_nearby(self, included_types: Optional[list] = None,
                             excluded_types: Optional[list] = None,
                             included_primary_types: Optional[list] = None,
                             max_result_count: int = 10,
                             rank_preference: str = "POPULARITY",
                             location_restriction: Optional[dict] = None,
                             language_code: Optional[str] = None,
                             region_code: Optional[str] = None) -> dict:
        """Nearby Search: returns places near a specified location.

        Args:
            included_types: Place types to include.
            excluded_types: Place types to exclude.
            included_primary_types: Primary types to include.
            max_result_count: Maximum number of results (1-20).
            rank_preference: POPULARITY or DISTANCE.
            location_restriction: Circle with center and radius (required).
            language_code: BCP-47 language.
            region_code: CLDR region code.

        Returns:
            A dict with 'places' (list of Place dicts) and 'next_page_token' (null).
        """
        if location_restriction is None:
            raise ValueError("location_restriction (circle) is required for nearby search.")
        circle = location_restriction.get("circle", location_restriction)
        center = circle.get("center", {})
        lat = float(center.get("latitude", 37.4223))
        lng = float(center.get("longitude", -122.0848))
        radius = float(circle.get("radius", 1000))

        base_h = hash(f"{lat},{lng}") & 0x7FFFFFFF
        count = min(max_result_count, 20)
        places = []
        for i in range(count):
            h = (base_h + i * 9999) & 0x7FFFFFFF
            offset_lat = ((h % 200) - 100) / 100000.0 * (radius / 100.0)
            offset_lng = (((h // 200) % 200) - 100) / 100000.0 * (radius / 100.0)
            p_lat = round(lat + offset_lat, 6)
            p_lng = round(lng + offset_lng, 6)
            ptypes = included_types or ["restaurant", "cafe"]
            place = self._make_place(
                display_name=f"Nearby Place {i + 1}",
                lat=p_lat,
                lng=p_lng,
                types=ptypes[:3],
                formatted_address=f"{i + 1} Nearby Street, City, Region",
            )
            places.append(place.model_dump())
        return {"places": places, "next_page_token": None}

    @tool
    def get_place_details(self, place_id: str, language_code: Optional[str] = None,
                          region_code: Optional[str] = None,
                          fields: Optional[list] = None) -> dict:
        """Returns detailed information about a place by place_id.

        Args:
            place_id: The place ID.
            language_code: BCP-47 language.
            region_code: CLDR region code.
            fields: Specific fields to return (field mask).

        Returns:
            A Place as a dictionary (optionally filtered by fields).
        """
        place = self.config.places.get(place_id)
        if place is None:
            raise ValueError(f"Place '{place_id}' not found.")
        data = place.model_dump()
        if fields:
            data = {k: v for k, v in data.items() if k in fields}
        return data

    @tool
    def get_place_photo(self, place_id: str, photo_reference: str,
                        max_height_px: Optional[int] = None,
                        max_width_px: Optional[int] = None,
                        skip_http_redirect: bool = False) -> dict:
        """Returns a photo URI for a place.

        Args:
            place_id: The place ID.
            photo_reference: Reference to the photo.
            max_height_px: Maximum height (1-4800).
            max_width_px: Maximum width (1-4800).
            skip_http_redirect: If true, return direct URL instead of redirect.

        Returns:
            A dict with 'photo_uri' containing the photo URL.
        """
        photo = self.config.photos.get(photo_reference)
        if photo is None:
            # Create a placeholder photo entry
            photo = PlacePhoto(
                photo_reference=photo_reference,
                place_id=place_id,
                width_px=max_width_px or 400,
                height_px=max_height_px or 400,
            )
            self.config.photos[photo_reference] = photo
        return {"photo_uri": f"https://maps.googleapis.com/maps/api/place/photo?reference={photo_reference}"}

    @tool
    def autocomplete_places(self, input: str,
                            location_bias: Optional[dict] = None,
                            location_restriction: Optional[dict] = None,
                            included_primary_types: Optional[list] = None,
                            included_region_codes: Optional[list] = None,
                            language_code: Optional[str] = None,
                            region_code: Optional[str] = None,
                            origin: Optional[dict] = None,
                            input_offset: Optional[int] = None,
                            include_query_predictions: bool = True,
                            session_token: Optional[str] = None) -> dict:
        """Returns place and query predictions based on partial input.

        Args:
            input: Partial text to autocomplete (max 500 chars).
            location_bias: Circle or rectangle bias.
            location_restriction: Circle or rectangle restriction.
            included_primary_types: Primary types to filter.
            included_region_codes: Region codes to filter.
            language_code: BCP-47 language.
            region_code: CLDR region code.
            origin: {latitude, longitude} for distance calculation.
            input_offset: Cursor position in input.
            include_query_predictions: Whether to include query predictions.
            session_token: Groups requests for billing.

        Returns:
            A dict with 'suggestions' containing a list of suggestion dicts.
        """
        suggestions = []
        base_h = hash(input) & 0x7FFFFFFF
        for i in range(min(5, 20)):
            h = (base_h + i * 7777) & 0x7FFFFFFF
            place_id = self._next_place_id() if (i % 2 == 0 or include_query_predictions) else None
            dist = None
            if origin and place_id:
                dist = ((h % 1000) + 100)
            sugg = AutocompleteSuggestion(
                place_id=place_id,
                text=f"{input} Suggestion {i + 1}",
                main_text=input.title(),
                secondary_text=f"Suggestion {i + 1}, City, Region",
                types=included_primary_types or ["establishment"],
                distance_meters=dist,
                is_query_prediction=place_id is None,
            )
            self.config.autocomplete_suggestions.append(sugg)
            suggestions.append(sugg.model_dump())
        return {"suggestions": suggestions}

    # ------------------------------------------------------------------ #
    #  Tools — Routes & Distance Matrix
    # ------------------------------------------------------------------ #

    @tool
    def compute_route(self, origin: dict, destination: dict,
                      waypoints: Optional[list] = None,
                      travel_mode: str = "DRIVE",
                      routing_preference: Optional[str] = None,
                      departure_time: Optional[str] = None,
                      alternatives: bool = False,
                      language_code: Optional[str] = None,
                      region_code: Optional[str] = None,
                      units: str = "METRIC",
                      avoid: Optional[list] = None,
                      optimize_waypoint_order: bool = False) -> dict:
        """Computes a route between origin and destination.

        Args:
            origin: Origin as {address}, {place_id}, or {latitude, longitude}.
            destination: Destination as {address}, {place_id}, or {latitude, longitude}.
            waypoints: Intermediate points (max 10).
            travel_mode: DRIVE, WALK, BICYCLE, TRANSIT, TWO_WHEELER.
            routing_preference: TRAFFIC_AWARE or TRAFFIC_AWARE_OPTIMAL.
            departure_time: ISO 8601 departure time for traffic-aware routing.
            alternatives: Whether to return alternative routes.
            language_code: BCP-47 language.
            region_code: CLDR region code.
            units: METRIC or IMPERIAL.
            avoid: Features to avoid: tolls, highways, ferries, indoor.
            optimize_waypoint_order: Reorders waypoints optimally.

        Returns:
            A dict with 'routes' containing a list of Route dicts.
        """
        o_lat, o_lng = self._resolve_coordinates(origin)
        d_lat, d_lng = self._resolve_coordinates(destination)

        # Mock distance (rough Euclidean approximation)
        import math
        dx = (d_lat - o_lat) * 111320.0
        dy = (d_lng - o_lng) * 111320.0 * math.cos(math.radians((o_lat + d_lat) / 2))
        dist_m = int(math.sqrt(dx * dx + dy * dy))
        dur_s = int(dist_m / 13.9)  # ~50 km/h average

        routes_list = []
        num_routes = 2 if alternatives else 1
        for alt_idx in range(num_routes):
            route_id = self._next_route_id()
            offset = alt_idx * 0.05  # slight variation for alternatives
            route = Route(
                route_id=route_id,
                distance_meters=int(dist_m * (1 + offset)),
                duration_seconds=int(dur_s * (1 + offset)),
                duration_in_traffic_seconds=int(dur_s * 1.2) if routing_preference else None,
                polyline_encoded=f"_{{{route_id}}}_mock_polyline",
                travel_mode=travel_mode,
                legs=[{
                    "distance_meters": int(dist_m * (1 + offset)),
                    "duration_seconds": int(dur_s * (1 + offset)),
                    "start_address": f"Origin ({o_lat:.4f}, {o_lng:.4f})",
                    "end_address": f"Destination ({d_lat:.4f}, {d_lng:.4f})",
                    "start_location_lat": o_lat,
                    "start_location_lng": o_lng,
                    "end_location_lat": d_lat,
                    "end_location_lng": d_lng,
                    "steps": [],
                }],
                warnings=["Route may be longer due to traffic."] if alt_idx > 0 else [],
            )
            self.config.routes[route_id] = route
            routes_list.append(route.model_dump())

        return {"routes": routes_list}

    @tool
    def compute_distance_matrix(self, origins: list, destinations: list,
                                travel_mode: str = "DRIVE",
                                routing_preference: Optional[str] = None,
                                departure_time: Optional[str] = None,
                                language_code: Optional[str] = None,
                                region_code: Optional[str] = None,
                                units: str = "METRIC",
                                avoid: Optional[list] = None) -> dict:
        """Computes travel distance and time for a matrix of origins and destinations.

        Args:
            origins: Array of origin points (max 25).
            destinations: Array of destination points (max 25).
            travel_mode: DRIVE, WALK, BICYCLE, TRANSIT, TWO_WHEELER.
            routing_preference: TRAFFIC_AWARE or TRAFFIC_AWARE_OPTIMAL.
            departure_time: ISO 8601 departure time.
            language_code: BCP-47 language.
            region_code: CLDR region code.
            units: METRIC or IMPERIAL.
            avoid: Features to avoid.

        Returns:
            A dict with 'rows' containing origin-destination matrix elements.
        """
        import math
        rows = []
        for o in origins:
            o_lat, o_lng = self._resolve_coordinates(o)
            elements = []
            for d in destinations:
                d_lat, d_lng = self._resolve_coordinates(d)
                dx = (d_lat - o_lat) * 111320.0
                dy = (d_lng - o_lng) * 111320.0 * math.cos(math.radians((o_lat + d_lat) / 2))
                dist_m = int(math.sqrt(dx * dx + dy * dy))
                dur_s = int(dist_m / 13.9)
                elements.append({
                    "distance": {"value": dist_m, "text": f"{dist_m} m"},
                    "duration": {"value": dur_s, "text": f"{dur_s} s"},
                    "status": "OK",
                })
            rows.append({"elements": elements})
        return {"rows": rows}

    # ------------------------------------------------------------------ #
    #  Tools — Elevation & Time Zone
    # ------------------------------------------------------------------ #

    @tool
    def get_elevation(self, locations: list, path: bool = False,
                      samples: Optional[int] = None) -> dict:
        """Returns elevation data for one or more points.

        Args:
            locations: Array of {latitude, longitude} points (max 512).
            path: If true, treats locations as a sampled path.
            samples: Number of samples along path (required if path=true, max 512).

        Returns:
            A dict with 'results' (list of ElevationResult dicts) and 'status'.
        """
        results = []
        for i, loc in enumerate(locations):
            lat = float(loc["latitude"])
            lng = float(loc["longitude"])
            # Simulate elevation based on location
            h = hash(f"{lat},{lng}") & 0x7FFFFFFF
            elev = round((h % 4500) - 500 + ((h // 100) % 100) / 10.0, 2)  # -500 to 4000 m
            res = ElevationResult(
                latitude=lat,
                longitude=lng,
                elevation_meters=elev,
                resolution_meters=round(10.0 + (h % 100) / 10.0, 1),
            )
            self.config.elevation_results.append(res)
            results.append(res.model_dump())
        return {"results": results, "status": "OK"}

    @tool
    def get_time_zone(self, latitude: float, longitude: float,
                      timestamp: int, language: Optional[str] = None) -> dict:
        """Returns time zone information for a coordinate at a given date/time.

        Args:
            latitude: Latitude (-90 to 90).
            longitude: Longitude (-180 to 180).
            timestamp: Unix epoch seconds (used to determine DST).
            language: BCP-47 language for localized time zone name.

        Returns:
            A TimeZoneResult as a dictionary.
        """
        # Approximate timezone by longitude: each 15° = 1 hour
        raw_off = int(round(longitude / 15.0)) * 3600
        # Determine if it's summer (approx) for DST
        from datetime import datetime, timezone
        dt = datetime.fromtimestamp(timestamp, tz=timezone.utc)
        is_dst = 3 <= dt.month <= 10  # Northern hemisphere approximation
        dst_off = 3600 if is_dst else 0

        # Generate an IANA timezone ID based on longitude
        if longitude < -75:
            tz_id = "America/New_York"
            tz_name = "Eastern Standard Time" if not is_dst else "Eastern Daylight Time"
        elif longitude < -45:
            tz_id = "America/Chicago"
            tz_name = "Central Standard Time" if not is_dst else "Central Daylight Time"
        elif longitude < -15:
            tz_id = "America/Denver"
            tz_name = "Mountain Standard Time" if not is_dst else "Mountain Daylight Time"
        elif longitude < 15:
            tz_id = "Etc/UTC"
            tz_name = "Coordinated Universal Time"
        elif longitude < 45:
            tz_id = "Europe/London"
            tz_name = "Greenwich Mean Time" if not is_dst else "British Summer Time"
        elif longitude < 75:
            tz_id = "Europe/Paris"
            tz_name = "Central European Time" if not is_dst else "Central European Summer Time"
        elif longitude < 105:
            tz_id = "Asia/Shanghai"
            tz_name = "China Standard Time"
        else:
            tz_id = "Asia/Tokyo"
            tz_name = "Japan Standard Time"

        result = TimeZoneResult(
            time_zone_id=tz_id,
            time_zone_name=tz_name,
            dst_offset_seconds=dst_off,
            raw_offset_seconds=raw_off,
            total_offset_seconds=raw_off + dst_off,
        )
        key = f"{latitude},{longitude},{timestamp}"
        self.config.timezone_results[key] = result
        return result.model_dump()

    # ------------------------------------------------------------------ #
    #  Tools — Roads
    # ------------------------------------------------------------------ #

    @tool
    def snap_to_roads(self, points: list, interpolate: bool = False) -> dict:
        """Snaps GPS coordinates to the nearest road.

        Args:
            points: Array of {latitude, longitude} points (max 100).
            interpolate: Whether to interpolate between snapped points.

        Returns:
            A dict with 'snapped_points' containing a list of SnappedPoint dicts.
        """
        snapped = []
        for idx, pt in enumerate(points):
            lat = float(pt["latitude"])
            lng = float(pt["longitude"])
            # Simulate snapping: move the point slightly
            h = hash(f"snap_{idx}_{lat}_{lng}") & 0x7FFFFFFF
            s_lat = round(lat + ((h % 100) - 50) / 100000.0, 6)
            s_lng = round(lng + (((h // 100) % 100) - 50) / 100000.0, 6)
            dist = round(((s_lat - lat) ** 2 + (s_lng - lng) ** 2) ** 0.5 * 111320, 1)
            sp = SnappedPoint(
                original_index=idx,
                latitude=s_lat,
                longitude=s_lng,
                place_id=self._next_place_id() if idx % 3 == 0 else None,
                snapped_distance_meters=abs(dist),
            )
            self.config.snapped_points.append(sp)
            snapped.append(sp.model_dump())

            if interpolate and idx < len(points) - 1:
                # Add an interpolated point between this and the next
                next_pt = points[idx + 1]
                n_lat = float(next_pt["latitude"])
                n_lng = float(next_pt["longitude"])
                i_lat = round((s_lat + n_lat) / 2, 6)
                i_lng = round((s_lng + n_lng) / 2, 6)
                sp_i = SnappedPoint(
                    original_index=idx,
                    latitude=i_lat,
                    longitude=i_lng,
                    place_id=None,
                    snapped_distance_meters=0.0,
                )
                self.config.snapped_points.append(sp_i)
                snapped.append(sp_i.model_dump())

        return {"snapped_points": snapped}

    # ------------------------------------------------------------------ #
    #  Tools — Monitoring
    # ------------------------------------------------------------------ #

    @tool
    def get_quota_usage(self, project_id: Optional[str] = None,
                        api_key: Optional[str] = None) -> dict:
        """Returns current API call count and remaining quota for a project or key.

        Args:
            project_id: Project ID.
            api_key: API key value.

        Returns:
            A dictionary with quota usage information.
        """
        if project_id:
            proj = self.config.projects.get(project_id)
            if proj is None:
                raise ValueError(f"Project '{project_id}' not found.")
            return {
                "project_id": project_id,
                "used": proj.daily_quota_used,
                "limit": proj.daily_quota_limit,
                "remaining": max(0, proj.daily_quota_limit - proj.daily_quota_used),
            }
        if api_key:
            # Find the key
            for k in self.config.api_keys.values():
                if k.key_value == api_key:
                    proj = self.config.projects.get(k.project_id)
                    if proj:
                        return {
                            "api_key": k.api_key,
                            "project_id": k.project_id,
                            "used": proj.daily_quota_used,
                            "limit": proj.daily_quota_limit,
                            "remaining": max(0, proj.daily_quota_limit - proj.daily_quota_used),
                        }
                    break
            raise ValueError("API key not found or no associated project.")
        raise ValueError("Either project_id or api_key must be provided.")

    @tool
    def get_api_status(self) -> dict:
        """Returns the current status/health of the API.

        Args:
            None.

        Returns:
            A dictionary with status, message, and timestamp.
        """
        return {
            "status": self.config.api_status,
            "message": self.config.api_status_message,
            "timestamp": self.config.current_time,
        }


TOOL_CLASS = MapFlow
