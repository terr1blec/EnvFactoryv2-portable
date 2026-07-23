"""
MapFlow — A Google Maps Platform Location Services Environment.

Provides geocoding, place search, routes, elevation, time zone,
and road-snapping APIs. All requests are authenticated via API key
and tracked against per-project daily quotas.
"""

from pydantic import BaseModel, Field
from typing import Dict, List, Optional, Union
import math

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Reference Data (immutable constants – not part of mutable state)
# ---------------------------------------------------------------------------

PLACE_TYPES = {
    "restaurant", "cafe", "bakery", "bar", "night_club", "fast_food",
    "supermarket", "shopping_mall", "department_store", "clothing_store",
    "electronics_store", "home_goods_store", "pharmacy", "hospital",
    "doctor", "dentist", "physiotherapist", "park", "museum", "art_gallery",
    "library", "movie_theater", "concert_hall", "amusement_park", "aquarium",
    "zoo", "airport", "bus_station", "train_station", "taxi_stand",
    "subway_station", "parking", "gas_station", "electric_vehicle_charging_station",
    "hotel", "lodging", "campground", "bank", "atm", "post_office", "police",
    "fire_station", "school", "university", "place_of_worship", "cemetery",
    "city_hall", "courthouse", "embassy", "local_government_office",
    "tourist_attraction", "travel_agency", "real_estate_agency", "car_rental",
    "car_dealer", "car_repair", "car_wash", "hair_care", "spa", "gym",
    "stadium", "sports_complex", "laundry", "storage", "moving_company",
    "veterinary_care", "pet_store", "animal_shelter", "accounting", "lawyer",
    "insurance_agency", "painter", "plumber", "electrician", "roofing_contractor",
    "landscaper", "locksmith", "funeral_home", "church", "hindu_temple",
    "mosque", "synagogue",
}

SAMPLE_PLACES = [
    {
        "place_id": "ChIJaXQRs6lZwokRY6EFpJnhNNE",
        "display_name": "Googleplex",
        "display_name_language": "en",
        "types": ["tourist_attraction"],
        "primary_type": "tourist_attraction",
        "national_phone_number": "+1 650-253-0000",
        "international_phone_number": "+1 650-253-0000",
        "formatted_address": "1600 Amphitheatre Pkwy, Mountain View, CA 94043",
        "short_formatted_address": "1600 Amphitheatre Pkwy, Mountain View, CA",
        "latitude": 37.4220,
        "longitude": -122.0841,
        "rating": 4.5,
        "user_rating_count": 12345,
        "google_maps_uri": "https://maps.google.com/?q=Googleplex",
        "website_uri": "https://about.google",
        "price_level": None,
        "business_status": "OPERATIONAL",
        "utc_offset_minutes": -480,
        "open_now": True,
        "weekday_descriptions": ["Monday: 9:00 AM – 5:00 PM", "Tuesday: 9:00 AM – 5:00 PM", "Wednesday: 9:00 AM – 5:00 PM", "Thursday: 9:00 AM – 5:00 PM", "Friday: 9:00 AM – 5:00 PM", "Saturday: Closed", "Sunday: Closed"],
        "dine_in": False, "takeout": False, "delivery": False, "curbside_pickup": False,
        "reservable": False, "serves_breakfast": False, "serves_lunch": False, "serves_dinner": False,
        "serves_beer": False, "serves_wine": False, "serves_vegetarian": False,
        "wheelchair_accessible_entrance": True, "wheelchair_accessible_parking": True,
        "wheelchair_accessible_restroom": True, "wheelchair_accessible_seating": False,
        "ev_charging_stations": True, "plus_code_global": "849VCWC8+R9", "plus_code_compound": "849V+C8 Mountain View, California",
    },
    {
        "place_id": "ChIJN1t_tDeuEmsRUsoyG83frY4",
        "display_name": "Sydney Opera House",
        "display_name_language": "en",
        "types": ["tourist_attraction"],
        "primary_type": "tourist_attraction",
        "national_phone_number": "+61 2 9250 7111",
        "international_phone_number": "+61 2 9250 7111",
        "formatted_address": "Bennelong Point, Sydney NSW 2000",
        "short_formatted_address": "Bennelong Point, Sydney",
        "latitude": -33.8568,
        "longitude": 151.2153,
        "rating": 4.7,
        "user_rating_count": 9876,
        "google_maps_uri": "https://maps.google.com/?q=Sydney+Opera+House",
        "website_uri": "https://www.sydneyoperahouse.com",
        "price_level": "EXPENSIVE",
        "business_status": "OPERATIONAL",
        "utc_offset_minutes": 600,
        "open_now": True,
        "weekday_descriptions": ["Monday: 9:00 AM – 8:30 PM", "Tuesday: 9:00 AM – 8:30 PM", "Wednesday: 9:00 AM – 8:30 PM", "Thursday: 9:00 AM – 8:30 PM", "Friday: 9:00 AM – 8:30 PM", "Saturday: 9:00 AM – 8:30 PM", "Sunday: 9:00 AM – 5:00 PM"],
        "dine_in": True, "takeout": False, "delivery": False, "curbside_pickup": False,
        "reservable": True, "serves_breakfast": False, "serves_lunch": True, "serves_dinner": True,
        "serves_beer": True, "serves_wine": True, "serves_vegetarian": True,
        "wheelchair_accessible_entrance": True, "wheelchair_accessible_parking": True,
        "wheelchair_accessible_restroom": True, "wheelchair_accessible_seating": True,
        "ev_charging_stations": False, "plus_code_global": "4RRH+5M Sydney, New South Wales", "plus_code_compound": "4RRH+5M Sydney",
    },
    {
        "place_id": "ChIJd8BlQ2BZwokRAFUEcm_qrcA",
        "display_name": "Empire State Building",
        "display_name_language": "en",
        "types": ["tourist_attraction"],
        "primary_type": "tourist_attraction",
        "national_phone_number": "+1 212-736-3100",
        "international_phone_number": "+1 212-736-3100",
        "formatted_address": "350 5th Ave, New York, NY 10118",
        "short_formatted_address": "350 5th Ave, New York, NY",
        "latitude": 40.7484,
        "longitude": -73.9857,
        "rating": 4.6,
        "user_rating_count": 56789,
        "google_maps_uri": "https://maps.google.com/?q=Empire+State+Building",
        "website_uri": "https://www.esbnyc.com",
        "price_level": "MODERATE",
        "business_status": "OPERATIONAL",
        "utc_offset_minutes": -300,
        "open_now": True,
        "weekday_descriptions": ["Monday: 10:00 AM – 10:00 PM", "Tuesday: 10:00 AM – 10:00 PM", "Wednesday: 10:00 AM – 10:00 PM", "Thursday: 10:00 AM – 10:00 PM", "Friday: 10:00 AM – 10:00 PM", "Saturday: 10:00 AM – 10:00 PM", "Sunday: 10:00 AM – 10:00 PM"],
        "dine_in": False, "takeout": False, "delivery": False, "curbside_pickup": False,
        "reservable": False, "serves_breakfast": False, "serves_lunch": False, "serves_dinner": False,
        "serves_beer": False, "serves_wine": False, "serves_vegetarian": False,
        "wheelchair_accessible_entrance": True, "wheelchair_accessible_parking": False,
        "wheelchair_accessible_restroom": True, "wheelchair_accessible_seating": False,
        "ev_charging_stations": False, "plus_code_global": "X4QW+5P New York", "plus_code_compound": "X4QW+5P New York",
    },
    {
        "place_id": "ChIJ2Z2idB66j4ARI43TG-9RoCQ",
        "display_name": "Computer History Museum",
        "display_name_language": "en",
        "types": ["museum"],
        "primary_type": "museum",
        "national_phone_number": "+1 650-810-1010",
        "international_phone_number": "+1 650-810-1010",
        "formatted_address": "1401 N Shoreline Blvd, Mountain View, CA 94043",
        "short_formatted_address": "1401 N Shoreline Blvd, Mountain View, CA",
        "latitude": 37.4145,
        "longitude": -122.0771,
        "rating": 4.6,
        "user_rating_count": 3456,
        "google_maps_uri": "https://maps.google.com/?q=Computer+History+Museum",
        "website_uri": "https://computerhistory.org",
        "price_level": "MODERATE",
        "business_status": "OPERATIONAL",
        "utc_offset_minutes": -480,
        "open_now": True,
        "weekday_descriptions": ["Monday: Closed", "Tuesday: Closed", "Wednesday: 10:00 AM – 5:00 PM", "Thursday: 10:00 AM – 5:00 PM", "Friday: 10:00 AM – 5:00 PM", "Saturday: 10:00 AM – 5:00 PM", "Sunday: 10:00 AM – 5:00 PM"],
        "dine_in": False, "takeout": False, "delivery": False, "curbside_pickup": False,
        "reservable": False, "serves_breakfast": False, "serves_lunch": False, "serves_dinner": False,
        "serves_beer": False, "serves_wine": False, "serves_vegetarian": False,
        "wheelchair_accessible_entrance": True, "wheelchair_accessible_parking": True,
        "wheelchair_accessible_restroom": True, "wheelchair_accessible_seating": True,
        "ev_charging_stations": True, "plus_code_global": "849V+7M Mountain View, California", "plus_code_compound": "849V+7M Mountain View",
    },
    {
        "place_id": "ChIJkR8FdQNB0VQRm64T_lv1g1g",
        "display_name": "Café de Flore",
        "display_name_language": "en",
        "types": ["cafe"],
        "primary_type": "cafe",
        "national_phone_number": "+33 1 45 48 55 26",
        "international_phone_number": "+33 1 45 48 55 26",
        "formatted_address": "172 Boulevard Saint-Germain, 75006 Paris",
        "short_formatted_address": "172 Blvd Saint-Germain, Paris",
        "latitude": 48.8540,
        "longitude": 2.3325,
        "rating": 4.2,
        "user_rating_count": 2345,
        "google_maps_uri": "https://maps.google.com/?q=Cafe+de+Flore",
        "website_uri": "https://cafedeflore.fr",
        "price_level": "MODERATE",
        "business_status": "OPERATIONAL",
        "utc_offset_minutes": 60,
        "open_now": True,
        "weekday_descriptions": ["Monday: 7:00 AM – 1:30 AM", "Tuesday: 7:00 AM – 1:30 AM", "Wednesday: 7:00 AM – 1:30 AM", "Thursday: 7:00 AM – 1:30 AM", "Friday: 7:00 AM – 1:30 AM", "Saturday: 7:00 AM – 1:30 AM", "Sunday: 7:00 AM – 1:30 AM"],
        "dine_in": True, "takeout": True, "delivery": False, "curbside_pickup": False,
        "reservable": False, "serves_breakfast": True, "serves_lunch": True, "serves_dinner": True,
        "serves_beer": True, "serves_wine": True, "serves_vegetarian": True,
        "wheelchair_accessible_entrance": True, "wheelchair_accessible_parking": False,
        "wheelchair_accessible_restroom": True, "wheelchair_accessible_seating": True,
        "ev_charging_stations": False, "plus_code_global": "8FW4+V6 Paris", "plus_code_compound": "8FW4+V6 Paris",
    },
    {
        "place_id": "ChIJrZRDEZ0bMjkRZ0R1gPh_j_k",
        "display_name": "Tsukiji Outer Market",
        "display_name_language": "en",
        "types": ["supermarket"],
        "primary_type": "supermarket",
        "national_phone_number": "+81 3-3542-1111",
        "international_phone_number": "+81 3-3542-1111",
        "formatted_address": "4-16-2 Tsukiji, Chuo City, Tokyo 104-0045",
        "short_formatted_address": "4-16-2 Tsukiji, Chuo City, Tokyo",
        "latitude": 35.6654,
        "longitude": 139.7707,
        "rating": 4.3,
        "user_rating_count": 7890,
        "google_maps_uri": "https://maps.google.com/?q=Tsukiji+Outer+Market",
        "website_uri": "https://www.tsukiji.or.jp",
        "price_level": "MODERATE",
        "business_status": "OPERATIONAL",
        "utc_offset_minutes": 540,
        "open_now": True,
        "weekday_descriptions": ["Monday: 5:00 AM – 2:00 PM", "Tuesday: 5:00 AM – 2:00 PM", "Wednesday: 5:00 AM – 2:00 PM", "Thursday: 5:00 AM – 2:00 PM", "Friday: 5:00 AM – 2:00 PM", "Saturday: 5:00 AM – 2:00 PM", "Sunday: Closed"],
        "dine_in": False, "takeout": False, "delivery": False, "curbside_pickup": False,
        "reservable": False, "serves_breakfast": False, "serves_lunch": False, "serves_dinner": False,
        "serves_beer": False, "serves_wine": False, "serves_vegetarian": False,
        "wheelchair_accessible_entrance": True, "wheelchair_accessible_parking": False,
        "wheelchair_accessible_restroom": True, "wheelchair_accessible_seating": False,
        "ev_charging_stations": False, "plus_code_global": "8Q7X+PG Tokyo", "plus_code_compound": "8Q7X+PG Tokyo",
    },
    {
        "place_id": "ChIJj61dQgK6j4AR4GeTYWZsKWw",
        "display_name": "Golden Gate Bridge",
        "display_name_language": "en",
        "types": ["tourist_attraction"],
        "primary_type": "tourist_attraction",
        "national_phone_number": "+1 415-921-5858",
        "international_phone_number": "+1 415-921-5858",
        "formatted_address": "Golden Gate Bridge, San Francisco, CA 94129",
        "short_formatted_address": "Golden Gate Bridge, San Francisco, CA",
        "latitude": 37.8199,
        "longitude": -122.4783,
        "rating": 4.7,
        "user_rating_count": 34567,
        "google_maps_uri": "https://maps.google.com/?q=Golden+Gate+Bridge",
        "website_uri": "https://www.goldengatebridge.org",
        "price_level": "FREE",
        "business_status": "OPERATIONAL",
        "utc_offset_minutes": -480,
        "open_now": True,
        "weekday_descriptions": ["Monday: Open 24 hours", "Tuesday: Open 24 hours", "Wednesday: Open 24 hours", "Thursday: Open 24 hours", "Friday: Open 24 hours", "Saturday: Open 24 hours", "Sunday: Open 24 hours"],
        "dine_in": False, "takeout": False, "delivery": False, "curbside_pickup": False,
        "reservable": False, "serves_breakfast": False, "serves_lunch": False, "serves_dinner": False,
        "serves_beer": False, "serves_wine": False, "serves_vegetarian": False,
        "wheelchair_accessible_entrance": True, "wheelchair_accessible_parking": True,
        "wheelchair_accessible_restroom": False, "wheelchair_accessible_seating": False,
        "ev_charging_stations": False, "plus_code_global": "849V+Q5 San Francisco", "plus_code_compound": "849V+Q5 San Francisco",
    },
    {
        "place_id": "ChIJn8mZ9oBawokR2R3rBTtKGDU",
        "display_name": "Fenway Park",
        "display_name_language": "en",
        "types": ["stadium"],
        "primary_type": "stadium",
        "national_phone_number": "+1 617-226-6000",
        "international_phone_number": "+1 617-226-6000",
        "formatted_address": "4 Jersey St, Boston, MA 02215",
        "short_formatted_address": "4 Jersey St, Boston, MA",
        "latitude": 42.3467,
        "longitude": -71.0972,
        "rating": 4.6,
        "user_rating_count": 45678,
        "google_maps_uri": "https://maps.google.com/?q=Fenway+Park",
        "website_uri": "https://www.mlb.com/redsox/ballpark",
        "price_level": "EXPENSIVE",
        "business_status": "OPERATIONAL",
        "utc_offset_minutes": -300,
        "open_now": False,
        "weekday_descriptions": ["Monday: 9:00 AM – 5:00 PM", "Tuesday: 9:00 AM – 5:00 PM", "Wednesday: 9:00 AM – 5:00 PM", "Thursday: 9:00 AM – 5:00 PM", "Friday: 9:00 AM – 5:00 PM", "Saturday: 9:00 AM – 5:00 PM", "Sunday: 9:00 AM – 5:00 PM"],
        "dine_in": True, "takeout": True, "delivery": False, "curbside_pickup": False,
        "reservable": False, "serves_breakfast": False, "serves_lunch": True, "serves_dinner": True,
        "serves_beer": True, "serves_wine": True, "serves_vegetarian": True,
        "wheelchair_accessible_entrance": True, "wheelchair_accessible_parking": True,
        "wheelchair_accessible_restroom": True, "wheelchair_accessible_seating": True,
        "ev_charging_stations": False, "plus_code_global": "X4QR+4P Boston", "plus_code_compound": "X4QR+4P Boston",
    },
    {
        "place_id": "ChIJVSJzYhBQuYgR3-QBj21W4OU",
        "display_name": "British Museum",
        "display_name_language": "en",
        "types": ["museum"],
        "primary_type": "museum",
        "national_phone_number": "+44 20 7323 8000",
        "international_phone_number": "+44 20 7323 8000",
        "formatted_address": "Great Russell St, London WC1B 3DG",
        "short_formatted_address": "Great Russell St, London",
        "latitude": 51.5194,
        "longitude": -0.1270,
        "rating": 4.6,
        "user_rating_count": 67890,
        "google_maps_uri": "https://maps.google.com/?q=British+Museum",
        "website_uri": "https://www.britishmuseum.org",
        "price_level": "FREE",
        "business_status": "OPERATIONAL",
        "utc_offset_minutes": 0,
        "open_now": True,
        "weekday_descriptions": ["Monday: 10:00 AM – 5:00 PM", "Tuesday: 10:00 AM – 5:00 PM", "Wednesday: 10:00 AM – 5:00 PM", "Thursday: 10:00 AM – 5:00 PM", "Friday: 10:00 AM – 5:00 PM", "Saturday: 10:00 AM – 5:00 PM", "Sunday: 10:00 AM – 5:00 PM"],
        "dine_in": True, "takeout": True, "delivery": False, "curbside_pickup": False,
        "reservable": False, "serves_breakfast": False, "serves_lunch": True, "serves_dinner": False,
        "serves_beer": True, "serves_wine": True, "serves_vegetarian": True,
        "wheelchair_accessible_entrance": True, "wheelchair_accessible_parking": False,
        "wheelchair_accessible_restroom": True, "wheelchair_accessible_seating": True,
        "ev_charging_stations": False, "plus_code_global": "9C3X+7G London", "plus_code_compound": "9C3X+7G London",
    },
    {
        "place_id": "ChIJ3S-JXmauEmsRUcIaWtf4MzE",
        "display_name": "Bondi Beach",
        "display_name_language": "en",
        "types": ["park"],
        "primary_type": "park",
        "national_phone_number": None,
        "international_phone_number": None,
        "formatted_address": "Bondi Beach, NSW 2026",
        "short_formatted_address": "Bondi Beach, NSW",
        "latitude": -33.8915,
        "longitude": 151.2747,
        "rating": 4.5,
        "user_rating_count": 23456,
        "google_maps_uri": "https://maps.google.com/?q=Bondi+Beach",
        "website_uri": None,
        "price_level": "FREE",
        "business_status": "OPERATIONAL",
        "utc_offset_minutes": 600,
        "open_now": True,
        "weekday_descriptions": ["Monday: Open 24 hours", "Tuesday: Open 24 hours", "Wednesday: Open 24 hours", "Thursday: Open 24 hours", "Friday: Open 24 hours", "Saturday: Open 24 hours", "Sunday: Open 24 hours"],
        "dine_in": False, "takeout": False, "delivery": False, "curbside_pickup": False,
        "reservable": False, "serves_breakfast": False, "serves_lunch": False, "serves_dinner": False,
        "serves_beer": False, "serves_wine": False, "serves_vegetarian": False,
        "wheelchair_accessible_entrance": True, "wheelchair_accessible_parking": True,
        "wheelchair_accessible_restroom": True, "wheelchair_accessible_seating": False,
        "ev_charging_stations": False, "plus_code_global": "4RPH+35 Bondi Beach", "plus_code_compound": "4RPH+35 Bondi Beach",
    },
    {
        "place_id": "ChIJW-T2Wt7G1moR8fB0M7K6wB0",
        "display_name": "Shibuya Crossing",
        "display_name_language": "en",
        "types": ["tourist_attraction"],
        "primary_type": "tourist_attraction",
        "national_phone_number": None,
        "international_phone_number": None,
        "formatted_address": "2-1 Dogenzaka, Shibuya City, Tokyo 150-0043",
        "short_formatted_address": "2-1 Dogenzaka, Shibuya City, Tokyo",
        "latitude": 35.6595,
        "longitude": 139.7004,
        "rating": 4.4,
        "user_rating_count": 34567,
        "google_maps_uri": "https://maps.google.com/?q=Shibuya+Crossing",
        "website_uri": None,
        "price_level": "FREE",
        "business_status": "OPERATIONAL",
        "utc_offset_minutes": 540,
        "open_now": True,
        "weekday_descriptions": ["Monday: Open 24 hours", "Tuesday: Open 24 hours", "Wednesday: Open 24 hours", "Thursday: Open 24 hours", "Friday: Open 24 hours", "Saturday: Open 24 hours", "Sunday: Open 24 hours"],
        "dine_in": False, "takeout": False, "delivery": False, "curbside_pickup": False,
        "reservable": False, "serves_breakfast": False, "serves_lunch": False, "serves_dinner": False,
        "serves_beer": False, "serves_wine": False, "serves_vegetarian": False,
        "wheelchair_accessible_entrance": True, "wheelchair_accessible_parking": False,
        "wheelchair_accessible_restroom": False, "wheelchair_accessible_seating": False,
        "ev_charging_stations": False, "plus_code_global": "8Q7X+VR Tokyo", "plus_code_compound": "8Q7X+VR Tokyo",
    },
    {
        "place_id": "ChIJKxnCbFhZwokRtetDqG70UuE",
        "display_name": "Stanford University",
        "display_name_language": "en",
        "types": ["university"],
        "primary_type": "university",
        "national_phone_number": "+1 650-723-2300",
        "international_phone_number": "+1 650-723-2300",
        "formatted_address": "450 Serra Mall, Stanford, CA 94305",
        "short_formatted_address": "450 Serra Mall, Stanford, CA",
        "latitude": 37.4275,
        "longitude": -122.1697,
        "rating": 4.6,
        "user_rating_count": 23456,
        "google_maps_uri": "https://maps.google.com/?q=Stanford+University",
        "website_uri": "https://www.stanford.edu",
        "price_level": None,
        "business_status": "OPERATIONAL",
        "utc_offset_minutes": -480,
        "open_now": True,
        "weekday_descriptions": ["Monday: 8:00 AM – 5:00 PM", "Tuesday: 8:00 AM – 5:00 PM", "Wednesday: 8:00 AM – 5:00 PM", "Thursday: 8:00 AM – 5:00 PM", "Friday: 8:00 AM – 5:00 PM", "Saturday: 8:00 AM – 5:00 PM", "Sunday: Closed"],
        "dine_in": True, "takeout": True, "delivery": False, "curbside_pickup": False,
        "reservable": False, "serves_breakfast": True, "serves_lunch": True, "serves_dinner": True,
        "serves_beer": False, "serves_wine": False, "serves_vegetarian": True,
        "wheelchair_accessible_entrance": True, "wheelchair_accessible_parking": True,
        "wheelchair_accessible_restroom": True, "wheelchair_accessible_seating": True,
        "ev_charging_stations": True, "plus_code_global": "849V+8F Stanford, California", "plus_code_compound": "849V+8F Stanford",
    },
    {
        "place_id": "ChIJAVkDPdOAhYAR2GJMJqxpck4",
        "display_name": "Colosseum",
        "display_name_language": "en",
        "types": ["tourist_attraction"],
        "primary_type": "tourist_attraction",
        "national_phone_number": "+39 06 3996 7700",
        "international_phone_number": "+39 06 3996 7700",
        "formatted_address": "Piazza del Colosseo, 00184 Roma RM",
        "short_formatted_address": "Piazza del Colosseo, Rome",
        "latitude": 41.8902,
        "longitude": 12.4923,
        "rating": 4.7,
        "user_rating_count": 123456,
        "google_maps_uri": "https://maps.google.com/?q=Colosseum",
        "website_uri": "https://www.colosseo.it",
        "price_level": "MODERATE",
        "business_status": "OPERATIONAL",
        "utc_offset_minutes": 60,
        "open_now": True,
        "weekday_descriptions": ["Monday: 8:30 AM – 7:00 PM", "Tuesday: 8:30 AM – 7:00 PM", "Wednesday: 8:30 AM – 7:00 PM", "Thursday: 8:30 AM – 7:00 PM", "Friday: 8:30 AM – 7:00 PM", "Saturday: 8:30 AM – 7:00 PM", "Sunday: 8:30 AM – 7:00 PM"],
        "dine_in": False, "takeout": False, "delivery": False, "curbside_pickup": False,
        "reservable": False, "serves_breakfast": False, "serves_lunch": False, "serves_dinner": False,
        "serves_beer": False, "serves_wine": False, "serves_vegetarian": False,
        "wheelchair_accessible_entrance": True, "wheelchair_accessible_parking": False,
        "wheelchair_accessible_restroom": True, "wheelchair_accessible_seating": False,
        "ev_charging_stations": False, "plus_code_global": "8FHJ+5V Rome", "plus_code_compound": "8FHJ+5V Rome",
    },
    {
        "place_id": "ChIJLU7jZCluEmsRjCyLJMEPqUs",
        "display_name": "Taronga Zoo",
        "display_name_language": "en",
        "types": ["zoo"],
        "primary_type": "zoo",
        "national_phone_number": "+61 2 9969 2777",
        "international_phone_number": "+61 2 9969 2777",
        "formatted_address": "Bradleys Head Rd, Mosman NSW 2088",
        "short_formatted_address": "Bradleys Head Rd, Mosman NSW",
        "latitude": -33.8434,
        "longitude": 151.2414,
        "rating": 4.5,
        "user_rating_count": 12345,
        "google_maps_uri": "https://maps.google.com/?q=Taronga+Zoo",
        "website_uri": "https://taronga.org.au",
        "price_level": "EXPENSIVE",
        "business_status": "OPERATIONAL",
        "utc_offset_minutes": 600,
        "open_now": True,
        "weekday_descriptions": ["Monday: 9:30 AM – 5:00 PM", "Tuesday: 9:30 AM – 5:00 PM", "Wednesday: 9:30 AM – 5:00 PM", "Thursday: 9:30 AM – 5:00 PM", "Friday: 9:30 AM – 5:00 PM", "Saturday: 9:30 AM – 5:00 PM", "Sunday: 9:30 AM – 5:00 PM"],
        "dine_in": True, "takeout": True, "delivery": False, "curbside_pickup": False,
        "reservable": False, "serves_breakfast": False, "serves_lunch": True, "serves_dinner": False,
        "serves_beer": True, "serves_wine": True, "serves_vegetarian": True,
        "wheelchair_accessible_entrance": True, "wheelchair_accessible_parking": True,
        "wheelchair_accessible_restroom": True, "wheelchair_accessible_seating": True,
        "ev_charging_stations": True, "plus_code_global": "4RPH+RP Mosman", "plus_code_compound": "4RPH+RP Mosman",
    },
    {
        "place_id": "ChIJRYI78jRZwokRsGbxkQTNMHE",
        "display_name": "San Francisco International Airport",
        "display_name_language": "en",
        "types": ["airport"],
        "primary_type": "airport",
        "national_phone_number": "+1 650-821-8211",
        "international_phone_number": "+1 650-821-8211",
        "formatted_address": "SFO, San Francisco, CA 94128",
        "short_formatted_address": "SFO, San Francisco, CA",
        "latitude": 37.6213,
        "longitude": -122.3790,
        "rating": 4.2,
        "user_rating_count": 56789,
        "google_maps_uri": "https://maps.google.com/?q=SFO+Airport",
        "website_uri": "https://www.flysfo.com",
        "price_level": "EXPENSIVE",
        "business_status": "OPERATIONAL",
        "utc_offset_minutes": -480,
        "open_now": True,
        "weekday_descriptions": ["Monday: Open 24 hours", "Tuesday: Open 24 hours", "Wednesday: Open 24 hours", "Thursday: Open 24 hours", "Friday: Open 24 hours", "Saturday: Open 24 hours", "Sunday: Open 24 hours"],
        "dine_in": True, "takeout": True, "delivery": False, "curbside_pickup": False,
        "reservable": False, "serves_breakfast": True, "serves_lunch": True, "serves_dinner": True,
        "serves_beer": True, "serves_wine": True, "serves_vegetarian": True,
        "wheelchair_accessible_entrance": True, "wheelchair_accessible_parking": True,
        "wheelchair_accessible_restroom": True, "wheelchair_accessible_seating": True,
        "ev_charging_stations": True, "plus_code_global": "849V+9P San Francisco", "plus_code_compound": "849V+9P San Francisco",
    },
    {
        "place_id": "ChIJr1gE1ZBUK4cR5DgzqXj-iKs",
        "display_name": "Louvre Museum",
        "display_name_language": "en",
        "types": ["museum"],
        "primary_type": "museum",
        "national_phone_number": "+33 1 40 20 50 50",
        "international_phone_number": "+33 1 40 20 50 50",
        "formatted_address": "75001 Paris, France",
        "short_formatted_address": "75001 Paris",
        "latitude": 48.8606,
        "longitude": 2.3376,
        "rating": 4.6,
        "user_rating_count": 78901,
        "google_maps_uri": "https://maps.google.com/?q=Louvre+Museum",
        "website_uri": "https://www.louvre.fr",
        "price_level": "MODERATE",
        "business_status": "OPERATIONAL",
        "utc_offset_minutes": 60,
        "open_now": True,
        "weekday_descriptions": ["Monday: 9:00 AM – 6:00 PM", "Tuesday: Closed", "Wednesday: 9:00 AM – 6:00 PM", "Thursday: 9:00 AM – 6:00 PM", "Friday: 9:00 AM – 9:00 PM", "Saturday: 9:00 AM – 6:00 PM", "Sunday: 9:00 AM – 6:00 PM"],
        "dine_in": True, "takeout": True, "delivery": False, "curbside_pickup": False,
        "reservable": True, "serves_breakfast": False, "serves_lunch": True, "serves_dinner": False,
        "serves_beer": True, "serves_wine": True, "serves_vegetarian": True,
        "wheelchair_accessible_entrance": True, "wheelchair_accessible_parking": False,
        "wheelchair_accessible_restroom": True, "wheelchair_accessible_seating": True,
        "ev_charging_stations": False, "plus_code_global": "8FW4+V9 Paris", "plus_code_compound": "8FW4+V9 Paris",
    },
    {
        "place_id": "ChIJV3U-UCu3j4ARVGwBYSmlcPI",
        "display_name": "Disneyland Park",
        "display_name_language": "en",
        "types": ["amusement_park"],
        "primary_type": "amusement_park",
        "national_phone_number": "+1 714-781-4636",
        "international_phone_number": "+1 714-781-4636",
        "formatted_address": "1313 Disneyland Dr, Anaheim, CA 92802",
        "short_formatted_address": "1313 Disneyland Dr, Anaheim, CA",
        "latitude": 33.8121,
        "longitude": -117.9190,
        "rating": 4.6,
        "user_rating_count": 123456,
        "google_maps_uri": "https://maps.google.com/?q=Disneyland+Park",
        "website_uri": "https://disneyland.disney.go.com",
        "price_level": "VERY_EXPENSIVE",
        "business_status": "OPERATIONAL",
        "utc_offset_minutes": -480,
        "open_now": True,
        "weekday_descriptions": ["Monday: 8:00 AM – 12:00 AM", "Tuesday: 8:00 AM – 12:00 AM", "Wednesday: 8:00 AM – 12:00 AM", "Thursday: 8:00 AM – 12:00 AM", "Friday: 8:00 AM – 12:00 AM", "Saturday: 8:00 AM – 12:00 AM", "Sunday: 8:00 AM – 12:00 AM"],
        "dine_in": True, "takeout": True, "delivery": False, "curbside_pickup": False,
        "reservable": True, "serves_breakfast": True, "serves_lunch": True, "serves_dinner": True,
        "serves_beer": True, "serves_wine": True, "serves_vegetarian": True,
        "wheelchair_accessible_entrance": True, "wheelchair_accessible_parking": True,
        "wheelchair_accessible_restroom": True, "wheelchair_accessible_seating": True,
        "ev_charging_stations": True, "plus_code_global": "859V+XP Anaheim, California", "plus_code_compound": "859V+XP Anaheim",
    },
    {
        "place_id": "ChIJv6k4YJC3j4AR_sXhQUO5FBs",
        "display_name": "Griffith Observatory",
        "display_name_language": "en",
        "types": ["tourist_attraction"],
        "primary_type": "tourist_attraction",
        "national_phone_number": "+1 213-473-0800",
        "international_phone_number": "+1 213-473-0800",
        "formatted_address": "2800 E Observatory Rd, Los Angeles, CA 90027",
        "short_formatted_address": "2800 E Observatory Rd, Los Angeles, CA",
        "latitude": 34.1184,
        "longitude": -118.3004,
        "rating": 4.7,
        "user_rating_count": 34567,
        "google_maps_uri": "https://maps.google.com/?q=Griffith+Observatory",
        "website_uri": "https://griffithobservatory.org",
        "price_level": "FREE",
        "business_status": "OPERATIONAL",
        "utc_offset_minutes": -480,
        "open_now": True,
        "weekday_descriptions": ["Monday: 12:00 PM – 10:00 PM", "Tuesday: 12:00 PM – 10:00 PM", "Wednesday: 12:00 PM – 10:00 PM", "Thursday: 12:00 PM – 10:00 PM", "Friday: 12:00 PM – 10:00 PM", "Saturday: 10:00 AM – 10:00 PM", "Sunday: 10:00 AM – 5:00 PM"],
        "dine_in": False, "takeout": False, "delivery": False, "curbside_pickup": False,
        "reservable": False, "serves_breakfast": False, "serves_lunch": False, "serves_dinner": False,
        "serves_beer": False, "serves_wine": False, "serves_vegetarian": False,
        "wheelchair_accessible_entrance": True, "wheelchair_accessible_parking": True,
        "wheelchair_accessible_restroom": True, "wheelchair_accessible_seating": True,
        "ev_charging_stations": False, "plus_code_global": "859V+XV Los Angeles", "plus_code_compound": "859V+XV Los Angeles",
    },
    {
        "place_id": "ChIJR0B0Mx64j4ARQGMZf_eB3Hc",
        "display_name": "Alcatraz Island",
        "display_name_language": "en",
        "types": ["tourist_attraction"],
        "primary_type": "tourist_attraction",
        "national_phone_number": "+1 415-561-4900",
        "international_phone_number": "+1 415-561-4900",
        "formatted_address": "San Francisco, CA 94133",
        "short_formatted_address": "San Francisco, CA",
        "latitude": 37.8267,
        "longitude": -122.4230,
        "rating": 4.5,
        "user_rating_count": 45678,
        "google_maps_uri": "https://maps.google.com/?q=Alcatraz+Island",
        "website_uri": "https://www.nps.gov/alca",
        "price_level": "MODERATE",
        "business_status": "OPERATIONAL",
        "utc_offset_minutes": -480,
        "open_now": True,
        "weekday_descriptions": ["Monday: 8:30 AM – 6:30 PM", "Tuesday: 8:30 AM – 6:30 PM", "Wednesday: 8:30 AM – 6:30 PM", "Thursday: 8:30 AM – 6:30 PM", "Friday: 8:30 AM – 6:30 PM", "Saturday: 8:30 AM – 6:30 PM", "Sunday: 8:30 AM – 6:30 PM"],
        "dine_in": False, "takeout": False, "delivery": False, "curbside_pickup": False,
        "reservable": True, "serves_breakfast": False, "serves_lunch": False, "serves_dinner": False,
        "serves_beer": False, "serves_wine": False, "serves_vegetarian": False,
        "wheelchair_accessible_entrance": True, "wheelchair_accessible_parking": False,
        "wheelchair_accessible_restroom": True, "wheelchair_accessible_seating": False,
        "ev_charging_stations": False, "plus_code_global": "849V+RR San Francisco", "plus_code_compound": "849V+RR San Francisco",
    },
    {
        "place_id": "ChIJfwBzHAmhYw8RxhqSrf3uY6s",
        "display_name": "Taj Mahal",
        "display_name_language": "en",
        "types": ["tourist_attraction"],
        "primary_type": "tourist_attraction",
        "national_phone_number": "+91 562 222 7261",
        "international_phone_number": "+91 562 222 7261",
        "formatted_address": "Dharmapuri, Forest Colony, Tajganj, Agra, UP 282001",
        "short_formatted_address": "Tajganj, Agra, UP",
        "latitude": 27.1751,
        "longitude": 78.0421,
        "rating": 4.7,
        "user_rating_count": 234567,
        "google_maps_uri": "https://maps.google.com/?q=Taj+Mahal",
        "website_uri": "https://www.tajmahal.gov.in",
        "price_level": "MODERATE",
        "business_status": "OPERATIONAL",
        "utc_offset_minutes": 330,
        "open_now": True,
        "weekday_descriptions": ["Monday: Closed", "Tuesday: 6:00 AM – 6:30 PM", "Wednesday: 6:00 AM – 6:30 PM", "Thursday: 6:00 AM – 6:30 PM", "Friday: 6:00 AM – 6:30 PM", "Saturday: 6:00 AM – 6:30 PM", "Sunday: 6:00 AM – 6:30 PM"],
        "dine_in": False, "takeout": False, "delivery": False, "curbside_pickup": False,
        "reservable": False, "serves_breakfast": False, "serves_lunch": False, "serves_dinner": False,
        "serves_beer": False, "serves_wine": False, "serves_vegetarian": False,
        "wheelchair_accessible_entrance": True, "wheelchair_accessible_parking": False,
        "wheelchair_accessible_restroom": True, "wheelchair_accessible_seating": False,
        "ev_charging_stations": False, "plus_code_global": "7JVW+2X Agra, Uttar Pradesh", "plus_code_compound": "7JVW+2X Agra",
    },
]

SAMPLE_ADDRESSES = [
    {"address": "1600 Amphitheatre Parkway, Mountain View, CA", "lat": 37.4220, "lng": -122.0841, "place_id": "ChIJaXQRs6lZwokRY6EFpJnhNNE", "location_type": "ROOFTOP"},
    {"address": "1 Infinite Loop, Cupertino, CA 95014", "lat": 37.3318, "lng": -122.0294, "place_id": "ChIJKcWZ5gBNrJQRDSfIUbRbMlE", "location_type": "ROOFTOP"},
    {"address": "350 5th Ave, New York, NY 10118", "lat": 40.7484, "lng": -73.9857, "place_id": "ChIJd8BlQ2BZwokRAFUEcm_qrcA", "location_type": "ROOFTOP"},
    {"address": "10 Downing Street, London SW1A 2AA", "lat": 51.5034, "lng": -0.1275, "place_id": "ChIJw4I7NmkFdkgRbyR8Vgl9vUY", "location_type": "ROOFTOP"},
    {"address": "221B Baker Street, London NW1 6XE", "lat": 51.5238, "lng": -0.1580, "place_id": "ChIJhXJ4lGsFdkgRmC8WKANMXpI", "location_type": "ROOFTOP"},
    {"address": "1 Rue de Rivoli, 75001 Paris", "lat": 48.8592, "lng": 2.3417, "place_id": "ChIJLbM-VGBu5kcRWY2tsXPBuek", "location_type": "ROOFTOP"},
    {"address": "Potsdamer Platz 1, 10785 Berlin", "lat": 52.5095, "lng": 13.3763, "place_id": "ChIJhRdbh9VRqEcRjVXQmS6w6cA", "location_type": "ROOFTOP"},
    {"address": "Via della Conciliazione 44, 00193 Roma", "lat": 41.9029, "lng": 12.4570, "place_id": "ChIJT38TsyliLRMRehDs94p1E7M", "location_type": "ROOFTOP"},
    {"address": "1 Harbour St, Sydney NSW 2000", "lat": -33.8560, "lng": 151.2123, "place_id": "ChIJi4lZ_lauEmsRfbNYW8dyS6Q", "location_type": "ROOFTOP"},
    {"address": "1251 Avenue of the Americas, New York, NY 10020", "lat": 40.7580, "lng": -73.9810, "place_id": "ChIJial_Jl9ZwokRN9YV8f8F_z0", "location_type": "ROOFTOP"},
    {"address": "1-1-2 Oshiage, Sumida City, Tokyo 131-8634", "lat": 35.7101, "lng": 139.8107, "place_id": "ChIJd8SXfGGdGGARihV4W1a8ByU", "location_type": "ROOFTOP"},
    {"address": "233 S Wacker Dr, Chicago, IL 60606", "lat": 41.8789, "lng": -87.6359, "place_id": "ChIJmXALu0wsDogRwVTuWtW9IOI", "location_type": "ROOFTOP"},
    {"address": "1 Market St, San Francisco, CA 94105", "lat": 37.7937, "lng": -122.3965, "place_id": "ChIJx6oRPOF_j4AR4z25_VnKJEA", "location_type": "ROOFTOP"},
    {"address": "1100 Congress Ave, Austin, TX 78701", "lat": 30.2747, "lng": -97.7413, "place_id": "ChIJLw1pScOrRIYRfR0i3lTlDUI", "location_type": "ROOFTOP"},
    {"address": "4 Pennsylvania Plaza, New York, NY 10001", "lat": 40.7505, "lng": -73.9967, "place_id": "ChIJI1rZ8hZYwokRv3UJ2VNG-hY", "location_type": "ROOFTOP"},
    {"address": "3200 Point Dr, Marina del Rey, CA 90292", "lat": 33.9800, "lng": -118.4459, "place_id": "ChIJl2kMEQe-woARBvMQOBTchYI", "location_type": "ROOFTOP"},
    {"address": "Praca dos Tres Poderes, Brasilia", "lat": -15.8002, "lng": -47.8623, "place_id": "ChIJi3L8Z4G6WpQR_B0rLbjq9WY", "location_type": "ROOFTOP"},
    {"address": "1 Raffles Place, Singapore 048616", "lat": 1.2840, "lng": 103.8508, "place_id": "ChIJU1LyIYYT2jERjL6kPCnPXAE", "location_type": "ROOFTOP"},
    {"address": "Corniche Rd, Abu Dhabi", "lat": 24.4820, "lng": 54.3586, "place_id": "ChIJ3Wly9rMvXz4RkAI4wFysbFc", "location_type": "APPROXIMATE"},
    {"address": "86-60 Queens Blvd, Queens, NY 11373", "lat": 40.7370, "lng": -73.8610, "place_id": "ChIJ-zxzqMxhwokR-KBIQxkqbt0", "location_type": "ROOFTOP"},
]

TIMEZONE_DATA = [
    {"zone_id": "America/New_York", "raw_offset": -300, "dst_offset": 60, "countries": "US (East)"},
    {"zone_id": "America/Chicago", "raw_offset": -360, "dst_offset": 60, "countries": "US (Central)"},
    {"zone_id": "America/Denver", "raw_offset": -420, "dst_offset": 60, "countries": "US (Mountain)"},
    {"zone_id": "America/Los_Angeles", "raw_offset": -480, "dst_offset": 60, "countries": "US (Pacific)"},
    {"zone_id": "America/Anchorage", "raw_offset": -540, "dst_offset": 60, "countries": "US (Alaska)"},
    {"zone_id": "Pacific/Honolulu", "raw_offset": -600, "dst_offset": 0, "countries": "US (Hawaii)"},
    {"zone_id": "America/Toronto", "raw_offset": -300, "dst_offset": 60, "countries": "Canada (Eastern)"},
    {"zone_id": "America/Vancouver", "raw_offset": -480, "dst_offset": 60, "countries": "Canada (Pacific)"},
    {"zone_id": "America/Sao_Paulo", "raw_offset": -180, "dst_offset": 60, "countries": "Brazil"},
    {"zone_id": "Europe/London", "raw_offset": 0, "dst_offset": 60, "countries": "UK"},
    {"zone_id": "Europe/Paris", "raw_offset": 60, "dst_offset": 60, "countries": "France, Germany, Italy, Spain"},
    {"zone_id": "Europe/Helsinki", "raw_offset": 120, "dst_offset": 60, "countries": "Finland, Estonia"},
    {"zone_id": "Europe/Moscow", "raw_offset": 180, "dst_offset": 0, "countries": "Russia (Moscow)"},
    {"zone_id": "Asia/Dubai", "raw_offset": 240, "dst_offset": 0, "countries": "UAE"},
    {"zone_id": "Asia/Kolkata", "raw_offset": 330, "dst_offset": 0, "countries": "India"},
    {"zone_id": "Asia/Bangkok", "raw_offset": 420, "dst_offset": 0, "countries": "Thailand, Vietnam"},
    {"zone_id": "Asia/Shanghai", "raw_offset": 480, "dst_offset": 0, "countries": "China, Singapore"},
    {"zone_id": "Asia/Tokyo", "raw_offset": 540, "dst_offset": 0, "countries": "Japan, Korea"},
    {"zone_id": "Asia/Seoul", "raw_offset": 540, "dst_offset": 0, "countries": "South Korea"},
    {"zone_id": "Australia/Sydney", "raw_offset": 600, "dst_offset": 60, "countries": "Australia (Eastern)"},
    {"zone_id": "Pacific/Auckland", "raw_offset": 720, "dst_offset": 60, "countries": "New Zealand"},
    {"zone_id": "America/Mexico_City", "raw_offset": -360, "dst_offset": 60, "countries": "Mexico"},
    {"zone_id": "Africa/Cairo", "raw_offset": 120, "dst_offset": 60, "countries": "Egypt"},
    {"zone_id": "Africa/Johannesburg", "raw_offset": 120, "dst_offset": 0, "countries": "South Africa"},
]

ROUTE_DATA = [
    {"origin": "San Francisco, CA", "dest": "Los Angeles, CA", "dist_km": 559, "duration_min": 320, "mode": "DRIVE"},
    {"origin": "San Francisco, CA", "dest": "Los Angeles, CA", "dist_km": 559, "duration_min": 350, "mode": "DRIVE", "traffic": True},
    {"origin": "San Francisco, CA", "dest": "Mountain View, CA", "dist_km": 62, "duration_min": 50, "mode": "DRIVE"},
    {"origin": "San Francisco, CA", "dest": "Mountain View, CA", "dist_km": 62, "duration_min": 60, "mode": "DRIVE", "traffic": True},
    {"origin": "San Francisco, CA", "dest": "Mountain View, CA", "dist_km": 62, "duration_min": 280, "mode": "TRANSIT"},
    {"origin": "San Francisco, CA", "dest": "Mountain View, CA", "dist_km": 60, "duration_min": 240, "mode": "BICYCLE"},
    {"origin": "New York, NY", "dest": "Boston, MA", "dist_km": 306, "duration_min": 200, "mode": "DRIVE"},
    {"origin": "New York, NY", "dest": "Washington, DC", "dist_km": 362, "duration_min": 240, "mode": "DRIVE"},
    {"origin": "London, UK", "dest": "Paris, France", "dist_km": 454, "duration_min": 390, "mode": "DRIVE"},
    {"origin": "Paris, France", "dest": "Berlin, Germany", "dist_km": 1050, "duration_min": 600, "mode": "DRIVE"},
    {"origin": "Tokyo, Japan", "dest": "Osaka, Japan", "dist_km": 510, "duration_min": 360, "mode": "DRIVE"},
    {"origin": "Sydney, Australia", "dest": "Bondi Beach", "dist_km": 7, "duration_min": 20, "mode": "DRIVE"},
    {"origin": "New York, NY", "dest": "Times Square", "dist_km": 0.5, "duration_min": 5, "mode": "WALK"},
    {"origin": "Paris, France", "dest": "Versailles", "dist_km": 20, "duration_min": 35, "mode": "DRIVE"},
]

ELEVATION_DATA = [
    {"lat": 36.5323, "lng": -116.9325, "elevation": -86, "resolution": 100},
    {"lat": 29.9511, "lng": -90.0715, "elevation": 2, "resolution": 50},
    {"lat": 52.3676, "lng": 4.9041, "elevation": 5, "resolution": 50},
    {"lat": 51.5074, "lng": -0.1278, "elevation": 11, "resolution": 50},
    {"lat": 40.7128, "lng": -74.0060, "elevation": 10, "resolution": 50},
    {"lat": 37.7749, "lng": -122.4194, "elevation": 16, "resolution": 50},
    {"lat": 39.7392, "lng": -104.9903, "elevation": 1609, "resolution": 100},
    {"lat": 36.5785, "lng": -118.2920, "elevation": 4421, "resolution": 200},
    {"lat": 19.4326, "lng": -99.1332, "elevation": 2240, "resolution": 100},
    {"lat": -16.5000, "lng": -68.1500, "elevation": 3640, "resolution": 100},
    {"lat": 29.6500, "lng": 91.1000, "elevation": 3650, "resolution": 100},
    {"lat": 27.9881, "lng": 86.9250, "elevation": 8848, "resolution": 200},
    {"lat": 31.5000, "lng": 35.5000, "elevation": -430, "resolution": 200},
    {"lat": 35.6762, "lng": 139.6503, "elevation": 40, "resolution": 50},
    {"lat": -33.8688, "lng": 151.2093, "elevation": 31, "resolution": 50},
    {"lat": -0.1807, "lng": -78.4678, "elevation": 2850, "resolution": 100},
    {"lat": 27.7172, "lng": 85.3240, "elevation": 1400, "resolution": 100},
    {"lat": 11.3500, "lng": 142.2000, "elevation": -10924, "resolution": 500},
    {"lat": 39.0968, "lng": -120.0324, "elevation": 1897, "resolution": 100},
]

# Build lookup dicts for reference data
PLACES_BY_ID = {p["place_id"]: p for p in SAMPLE_PLACES}
ADDRESSES_BY_PLACE_ID = {a["place_id"]: a for a in SAMPLE_ADDRESSES}
TIMEZONE_BY_ID = {tz["zone_id"]: tz for tz in TIMEZONE_DATA}


def _haversine_km(lat1, lng1, lat2, lng2):
    """Approximate great-circle distance in km."""
    dlat = math.radians(lat2 - lat1)
    dlng = math.radians(lng2 - lng1)
    a = math.sin(dlat / 2) ** 2 + math.cos(math.radians(lat1)) * math.cos(math.radians(lat2)) * math.sin(dlng / 2) ** 2
    return 6371.0 * 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))


def _interpolate_elevation(lat, lng):
    """Return interpolated elevation (m) and resolution (m) for any coordinate."""
    closest = None
    best_dist = float("inf")
    for pt in ELEVATION_DATA:
        d = _haversine_km(lat, lng, pt["lat"], pt["lng"])
        if d < best_dist:
            best_dist = d
            closest = pt
    if closest is None:
        return 0.0, 100.0
    return closest["elevation"], closest["resolution"]


# ---------------------------------------------------------------------------
# Pydantic Models (Database Schema)
# ---------------------------------------------------------------------------


class Project(BaseModel):
    """A top-level project that owns API keys and tracks quota usage."""
    project_id: str = Field(..., description="Unique project identifier (prefix 'proj_').")
    name: str = Field(..., description="Project display name (1-200 chars, unique).")
    daily_quota_used: int = Field(default=0, ge=0, description="Total API calls made today.")
    daily_quota_limit: int = Field(default=2500, ge=1, le=100000, description="Max allowed calls per day (1-100000).")
    created_at: str = Field(..., description="Creation timestamp in ISO 8601 format.")


class ApiKey(BaseModel):
    """An API key used to authenticate requests."""
    api_key: str = Field(..., description="Unique API key identifier (prefix 'key_').")
    project_id: str = Field(..., description="Foreign key to the owning Project.")
    key_value: str = Field(..., description="The actual API key string (39-40 chars, shown only on creation).")
    restrictions: Optional[dict] = Field(default=None, description="Optional restrictions. Nullable.")
    is_active: bool = Field(default=True, description="Whether the key can authenticate requests.")
    created_at: str = Field(..., description="Creation timestamp in ISO 8601 format.")


class GeocodingResult(BaseModel):
    """Output of forward or reverse geocoding."""
    formatted_address: str = Field(..., description="Human-readable address (max 1024 chars).")
    place_id: str = Field(..., description="Unique place identifier (prefix 'ChIJ').")
    latitude: float = Field(..., ge=-90, le=90, description="Latitude in decimal degrees.")
    longitude: float = Field(..., ge=-180, le=180, description="Longitude in decimal degrees.")
    location_type: str = Field(..., description="Precision: ROOFTOP, RANGE_INTERPOLATED, GEOMETRIC_CENTER, APPROXIMATE.")
    viewport_southwest_lat: float = Field(..., description="Viewport SW latitude.")
    viewport_southwest_lng: float = Field(..., description="Viewport SW longitude.")
    viewport_northeast_lat: float = Field(..., description="Viewport NE latitude.")
    viewport_northeast_lng: float = Field(..., description="Viewport NE longitude.")
    address_components: list = Field(default=[], description="List of address component dicts (max 20).")
    plus_code_global: Optional[str] = Field(default=None, description="Global plus code. Nullable.")
    plus_code_compound: Optional[str] = Field(default=None, description="Compound plus code. Nullable.")
    partial_match: bool = Field(default=False, description="Whether the geocode was a partial match.")


class Place(BaseModel):
    """A point of interest or geographic feature."""
    place_id: str = Field(..., description="Unique place identifier (prefix 'ChIJ').")
    display_name: str = Field(..., description="Localized place name (max 256 chars).")
    display_name_language: str = Field(..., description="BCP-47 language tag.")
    types: list = Field(default=[], description="Place type categories (max 10).")
    primary_type: str = Field(..., description="Most significant type.")
    national_phone_number: Optional[str] = Field(default=None, description="Phone (national format). Nullable.")
    international_phone_number: Optional[str] = Field(default=None, description="Phone (international format). Nullable.")
    formatted_address: str = Field(..., description="Full human-readable address.")
    short_formatted_address: str = Field(..., description="Short address (max 256 chars).")
    latitude: float = Field(..., ge=-90, le=90, description="Latitude.")
    longitude: float = Field(..., ge=-180, le=180, description="Longitude.")
    rating: Optional[float] = Field(default=None, ge=1.0, le=5.0, description="Average rating. Nullable.")
    user_rating_count: int = Field(default=0, ge=0, description="Number of ratings.")
    google_maps_uri: Optional[str] = Field(default=None, description="Google Maps URL. Nullable.")
    website_uri: Optional[str] = Field(default=None, description="Place website URL. Nullable.")
    price_level: Optional[str] = Field(default=None, description="Price category: FREE, INEXPENSIVE, MODERATE, EXPENSIVE, VERY_EXPENSIVE. Nullable.")
    business_status: str = Field(default="OPERATIONAL", description="OPERATIONAL, CLOSED_TEMPORARILY, or CLOSED_PERMANENTLY.")
    utc_offset_minutes: int = Field(..., ge=-720, le=840, description="UTC offset in minutes.")
    open_now: bool = Field(default=False, description="Whether currently open.")
    weekday_descriptions: list = Field(default=[], description="Opening hours descriptions (max 7).")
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
    plus_code_global: Optional[str] = Field(default=None, description="Global plus code. Nullable.")
    plus_code_compound: Optional[str] = Field(default=None, description="Compound plus code. Nullable.")


class PlaceReview(BaseModel):
    """A user-submitted review for a place."""
    review_id: str = Field(..., description="Review identifier (prefix 'rev_').")
    place_id: str = Field(..., description="FK to associated place.")
    author_name: str = Field(..., description="Reviewer display name (1-100 chars).")
    author_uri: Optional[str] = Field(default=None, description="Reviewer profile URL. Nullable.")
    author_photo_uri: Optional[str] = Field(default=None, description="Reviewer photo URL. Nullable.")
    rating: float = Field(..., ge=1.0, le=5.0, description="Star rating.")
    text: Optional[str] = Field(default=None, description="Review text (max 5000 chars). Nullable.")
    original_text: Optional[str] = Field(default=None, description="Original language text. Nullable.")
    publish_time: str = Field(..., description="When published, ISO 8601.")
    relative_time_description: str = Field(..., description="Relative time description (max 100 chars).")


class PlacePhoto(BaseModel):
    """A photo associated with a place."""
    photo_reference: str = Field(..., description="Reference for fetching photo (prefix 'photo_').")
    place_id: str = Field(..., description="FK to associated place.")
    width_px: int = Field(..., ge=1, le=4800, description="Maximum width.")
    height_px: int = Field(..., ge=1, le=4800, description="Maximum height.")
    author_name: Optional[str] = Field(default=None, description="Photographer name. Nullable.")
    author_uri: Optional[str] = Field(default=None, description="Photographer URI. Nullable.")


class Route(BaseModel):
    """A calculated route between origin and destination."""
    route_id: str = Field(..., description="Route identifier (prefix 'rte_').")
    distance_meters: int = Field(..., ge=0, description="Total distance in meters.")
    duration_seconds: int = Field(..., ge=0, description="Total duration without traffic in seconds.")
    duration_in_traffic_seconds: Optional[int] = Field(default=None, ge=0, description="Duration with traffic. Nullable.")
    polyline_encoded: str = Field(..., description="Encoded polyline path (max 10000 chars).")
    travel_mode: str = Field(..., description="DRIVE, WALK, BICYCLE, TRANSIT, or TWO_WHEELER.")
    legs: list = Field(default=[], description="Array of RouteLeg dicts (max 10).")
    toll_info: Optional[dict] = Field(default=None, description="Estimated toll costs. Nullable.")
    warnings: list = Field(default=[], description="Route warnings.")


class RouteLeg(BaseModel):
    """A leg of a route between two waypoints."""
    distance_meters: int = Field(..., ge=0, description="Leg distance in meters.")
    duration_seconds: int = Field(..., ge=0, description="Leg duration in seconds.")
    start_address: str = Field(..., description="Human-readable start address.")
    end_address: str = Field(..., description="Human-readable end address.")
    start_location_lat: float = Field(..., ge=-90, le=90, description="Start latitude.")
    start_location_lng: float = Field(..., ge=-180, le=180, description="Start longitude.")
    end_location_lat: float = Field(..., ge=-90, le=90, description="End latitude.")
    end_location_lng: float = Field(..., ge=-180, le=180, description="End longitude.")
    steps: list = Field(default=[], description="Array of RouteStep dicts.")


class ElevationResult(BaseModel):
    """Elevation data for a specific point."""
    latitude: float = Field(..., ge=-90, le=90, description="Point latitude.")
    longitude: float = Field(..., ge=-180, le=180, description="Point longitude.")
    elevation_meters: float = Field(..., description="Elevation in meters above sea level.")
    resolution_meters: float = Field(..., ge=0, description="Data point resolution in meters.")


class TimeZoneResult(BaseModel):
    """Time zone information for a coordinate."""
    time_zone_id: str = Field(..., description="IANA timezone ID.")
    time_zone_name: str = Field(..., description="Localized time zone name (max 100 chars).")
    dst_offset_seconds: int = Field(default=0, description="DST offset from UTC in seconds.")
    raw_offset_seconds: int = Field(..., description="Standard UTC offset in seconds.")
    total_offset_seconds: int = Field(..., description="Total offset (raw + DST) in seconds.")


class SnappedPoint(BaseModel):
    """A GPS point snapped to the nearest road."""
    original_index: int = Field(..., ge=0, description="Index in the original request.")
    latitude: float = Field(..., ge=-90, le=90, description="Snapped latitude.")
    longitude: float = Field(..., ge=-180, le=180, description="Snapped longitude.")
    place_id: Optional[str] = Field(default=None, description="Place ID of nearest road. Nullable.")
    snapped_distance_meters: float = Field(..., ge=0, description="Distance from original to snapped point.")


class AutocompleteSuggestion(BaseModel):
    """A place or query prediction from autocomplete."""
    place_id: Optional[str] = Field(default=None, description="Place ID if place prediction. Nullable.")
    text: str = Field(..., description="Full prediction text (max 500 chars).")
    main_text: str = Field(..., description="Primary text (max 256 chars).")
    secondary_text: str = Field(..., description="Secondary text (max 256 chars).")
    types: list = Field(default=[], description="Place types.")
    distance_meters: Optional[int] = Field(default=None, description="Distance from origin. Nullable.")
    is_query_prediction: bool = Field(default=False, description="Whether query prediction (not a place).")


class MapFlowConfig(BaseModel):
    """Top-level scenario model holding the full MapFlow state."""
    projects: Dict[str, Project] = Field(default={}, description="Projects by project_id.")
    api_keys: Dict[str, ApiKey] = Field(default={}, description="API keys by api_key identifier.")
    next_project_num: int = Field(default=0, ge=0, description="Counter for project_id generation.")
    next_key_num: int = Field(default=0, ge=0, description="Counter for api_key generation.")
    next_review_num: int = Field(default=0, ge=0, description="Counter for review_id generation.")
    next_photo_num: int = Field(default=0, ge=0, description="Counter for photo_reference generation.")
    next_route_num: int = Field(default=0, ge=0, description="Counter for route_id generation.")
    current_time: str = Field(default="2024-01-01T00:00:00Z", description="Current simulation time (ISO 8601).")
    rate_limit_count: int = Field(default=0, ge=0, description="Requests in current rate-limit second window.")
    rate_limit_window: str = Field(default="2024-01-01T00:00:00Z", description="Start of the current rate-limit window (second granularity).")
    last_quota_reset_date: str = Field(default="2024-01-01", description="Date (YYYY-MM-DD) when quotas were last reset.")


DATABASE_SCHEMA = [
    Project, ApiKey, GeocodingResult, Place, PlaceReview, PlacePhoto,
    Route, RouteLeg, ElevationResult, TimeZoneResult, SnappedPoint,
    AutocompleteSuggestion, MapFlowConfig,
]


# ---------------------------------------------------------------------------
# Helper: produce a simple deterministic "polyline" from a route distance
# ---------------------------------------------------------------------------

def _simple_polyline(dist_m: int) -> str:
    """Return a deterministic placeholder encoded polyline string."""
    return f"poly_{dist_m}_{dist_m // 1000}_{dist_m % 1000}"


def _generate_viewport(lat, lng, offset=0.02):
    """Generate a viewport around a lat/lng."""
    return {
        "southwest_lat": lat - offset,
        "southwest_lng": lng - offset,
        "northeast_lat": lat + offset,
        "northeast_lng": lng + offset,
    }


# ---------------------------------------------------------------------------
# Environment Class
# ---------------------------------------------------------------------------


class MapFlow:
    """Geospatial and location services platform modeled on Google Maps Platform web service APIs."""

    def __init__(self, config: dict):
        """Initialize the environment; ALL mutable state lives in self.config."""
        self.config = MapFlowConfig(**config)

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _iso_now(self) -> str:
        """Return current simulation time ISO string."""
        return self.config.current_time

    def _today_date(self) -> str:
        """Extract YYYY-MM-DD from current_time."""
        return self.config.current_time[:10]

    def _current_second(self) -> str:
        """Extract YYYY-MM-DDTHH:MM:SS (second granularity) from current_time."""
        return self.config.current_time[:19]

    def _authenticate(self, api_key_str: str) -> str:
        """Validate an API key and return the owning project_id.

        Raises a dict (as error response) if authentication fails.
        """
        if not api_key_str:
            raise ValueError({"error": "REQUEST_DENIED", "message": "API key is required."})
        # Find the key by key_value
        found = None
        for ak in self.config.api_keys.values():
            if ak.key_value == api_key_str:
                found = ak
                break
        if found is None:
            raise ValueError({"error": "REQUEST_DENIED", "message": "API key not found or inactive."})
        if not found.is_active:
            raise ValueError({"error": "REQUEST_DENIED", "message": "API key is inactive."})
        project_id = found.project_id
        if project_id not in self.config.projects:
            raise ValueError({"error": "REQUEST_DENIED", "message": "Owning project not found."})
        return project_id

    def _check_and_charge_quota(self, project_id: str) -> None:
        """Check daily and per-second quota for a project, then increment daily_quota_used.

        Also auto-resets daily_quota_used at midnight UTC (G31).
        Also enforces per-second rate limit (G32).

        Raises a dict if quota is exceeded.
        """
        proj = self.config.projects[project_id]

        # --- G31: Auto-reset daily quota at midnight UTC ---
        today = self._today_date()
        if today != self.config.last_quota_reset_date:
            # Day has rolled over: reset all projects' daily_quota_used
            for p in self.config.projects.values():
                p.daily_quota_used = 0
            self.config.last_quota_reset_date = today
            # Also reset the rate-limit window
            self.config.rate_limit_window = self._current_second()
            self.config.rate_limit_count = 0

        # Daily quota check
        if proj.daily_quota_used >= proj.daily_quota_limit:
            raise ValueError({"error": "OVER_DAILY_LIMIT", "message": "Daily quota exceeded."})

        # --- G32: Per-second rate limit ---
        now_sec = self._current_second()
        if now_sec != self.config.rate_limit_window:
            # New second window: reset count
            self.config.rate_limit_count = 0
            self.config.rate_limit_window = now_sec

        self.config.rate_limit_count += 1
        if self.config.rate_limit_count > 25:
            raise ValueError({"error": "OVER_QUERY_LIMIT", "message": "Rate limit exceeded (max 25 req/s)."})

        # Increment daily quota
        proj.daily_quota_used += 1

    def _auth_and_charge(self, api_key: str) -> str:
        """Authenticate and charge quota; returns project_id or raises."""
        project_id = self._authenticate(api_key)
        self._check_and_charge_quota(project_id)
        return project_id

    def _match_address_in_reference(self, query: str) -> dict:
        """Find a matching address in the geocoding reference data."""
        q = query.lower()
        for addr in SAMPLE_ADDRESSES:
            if q in addr["address"].lower():
                return addr
        return None

    def _place_dict_to_model(self, p: dict) -> dict:
        """Convert a raw place dict to a Place model dump."""
        return Place(**p).model_dump()

    def _find_places(self, text_query: str, included_type: str = None,
                     price_levels: list = None, min_rating: float = None,
                     open_now: bool = None, strict_type: bool = False) -> list:
        """Filter the sample places by criteria."""
        q = text_query.lower() if text_query else ""
        results = []
        for p in SAMPLE_PLACES:
            # Text match against name and address
            if q and q not in p["display_name"].lower() and q not in p["formatted_address"].lower() and q not in p["primary_type"].lower():
                continue
            # Type filter
            if included_type:
                if strict_type:
                    if p["primary_type"] != included_type:
                        continue
                else:
                    if included_type not in p["types"]:
                        continue
            # Price level filter
            if price_levels is not None and len(price_levels) > 0:
                if p.get("price_level") not in price_levels:
                    continue
            # Min rating filter
            if min_rating is not None:
                r = p.get("rating")
                if r is None or r < min_rating:
                    continue
            # Open now filter
            if open_now is True:
                if not p.get("open_now", False):
                    continue
            results.append(p)
        return results

    # ------------------------------------------------------------------
    # Tools — Project & Key Management
    # ------------------------------------------------------------------

    @tool
    def create_project(self, name: str, daily_quota_limit: int = 2500) -> dict:
        """Creates a new project with a daily quota limit.

        Args:
            name: Project display name (1-200 chars, must be unique).
            daily_quota_limit: Maximum API calls per day (1-100000). Default 2500.

        Returns:
            The created Project as a dict.
        """
        # Validate quota limit [G2]
        if daily_quota_limit < 1 or daily_quota_limit > 100000:
            return {"error": "InvalidQuotaLimit", "message": "daily_quota_limit must be between 1 and 100000."}

        # Check duplicate name [G1]
        for proj in self.config.projects.values():
            if proj.name == name:
                return {"error": "DuplicateProjectName", "message": f"Project name '{name}' already exists."}

        # Create project
        self.config.next_project_num += 1
        project_id = f"proj_{self.config.next_project_num}"
        now = self._iso_now()
        proj = Project(
            project_id=project_id,
            name=name,
            daily_quota_used=0,
            daily_quota_limit=daily_quota_limit,
            created_at=now,
        )
        self.config.projects[project_id] = proj
        return proj.model_dump()

    @tool
    def get_project(self, project_id: str) -> dict:
        """Returns project details and current quota usage.

        Args:
            project_id: ID of the project to retrieve.

        Returns:
            The Project object as a dict.
        """
        if project_id not in self.config.projects:
            return {"error": "ProjectNotFound", "message": f"Project '{project_id}' not found."}
        return self.config.projects[project_id].model_dump()

    @tool
    def list_projects(self) -> dict:
        """Returns all projects.

        Args:
            None.

        Returns:
            A list of Project objects.
        """
        projects = [p.model_dump() for p in self.config.projects.values()]
        # Sort deterministically
        projects.sort(key=lambda x: x["project_id"])
        return {"projects": projects}

    @tool
    def create_api_key(self, project_id: str, restrictions: dict = None) -> dict:
        """Creates a new API key under a project.

        Args:
            project_id: ID of the owning project.
            restrictions: Optional restrictions dict.

        Returns:
            The created ApiKey including the key_value (shown only once).
        """
        if project_id not in self.config.projects:
            return {"error": "ProjectNotFound", "message": f"Project '{project_id}' not found."}

        # Check max keys [G5]
        key_count = sum(1 for ak in self.config.api_keys.values() if ak.project_id == project_id)
        if key_count >= 10:
            return {"error": "MaxApiKeysExceeded", "message": "Maximum 10 API keys per project."}

        self.config.next_key_num += 1
        api_key = f"key_{self.config.next_key_num}"
        # Deterministic key_value: 39-40 alphanumeric chars
        key_value = f"AIzaSy{self.config.next_key_num:04d}{project_id[-8:]}{api_key[-4:]}".ljust(39, "a")[:39]
        now = self._iso_now()
        ak = ApiKey(
            api_key=api_key,
            project_id=project_id,
            key_value=key_value,
            restrictions=restrictions,
            is_active=True,
            created_at=now,
        )
        self.config.api_keys[api_key] = ak
        return ak.model_dump()

    @tool
    def list_api_keys(self, project_id: str) -> dict:
        """Lists all API keys for a project (without secret values).

        Args:
            project_id: ID of the project.

        Returns:
            A list of ApiKey objects (key_value omitted).
        """
        if project_id not in self.config.projects:
            return {"error": "ProjectNotFound", "message": f"Project '{project_id}' not found."}

        keys = []
        for ak in self.config.api_keys.values():
            if ak.project_id == project_id:
                d = ak.model_dump()
                # Omit key_value per [G6]
                d.pop("key_value", None)
                keys.append(d)
        keys.sort(key=lambda x: x["api_key"])
        return {"api_keys": keys}

    @tool
    def geocode_address(self, api_key: str, address: str = None, components: str = None,
                        region: str = None, language: str = None, bounds: str = None) -> dict:
        """Forward geocoding: converts a human-readable address into geographic coordinates.

        Args:
            api_key: Valid API key for authentication.
            address: The street address to geocode.
            components: Component filter (e.g. 'country:US|postal_code:94043').
            region: ccTLD region code for biasing.
            language: BCP-47 language code.
            bounds: Viewport bias as 'lat,lng|lat,lng'.

        Returns:
            A dict with geocoding result including status.
        """
        # Validate [G8] — BEFORE authentication/charging
        if not address and not components:
            return {"error": "INVALID_REQUEST", "message": "Either address or components is required."}

        # Authenticate
        try:
            self._auth_and_charge(api_key)
        except ValueError as e:
            return e.args[0]

        # Search reference data
        match = None
        if address:
            match = self._match_address_in_reference(address)

        if match is None:
            return {
                "status": "ZERO_RESULTS",
                "results": [],
                "message": "No matching address found.",
            }

        vp = _generate_viewport(match["lat"], match["lng"])
        result = GeocodingResult(
            formatted_address=match["address"],
            place_id=match["place_id"],
            latitude=match["lat"],
            longitude=match["lng"],
            location_type=match["location_type"],
            viewport_southwest_lat=vp["southwest_lat"],
            viewport_southwest_lng=vp["southwest_lng"],
            viewport_northeast_lat=vp["northeast_lat"],
            viewport_northeast_lng=vp["northeast_lng"],
        ).model_dump()
        return {"status": "OK", "result": result}

    @tool
    def reverse_geocode(self, api_key: str, latitude: float, longitude: float,
                        result_type: str = None, location_type: str = None,
                        language: str = None) -> dict:
        """Reverse geocoding: converts geographic coordinates into an address.

        Args:
            api_key: Valid API key.
            latitude: Latitude in decimal degrees (-90 to 90).
            longitude: Longitude in decimal degrees (-180 to 180).
            result_type: Pipe-separated address types to filter.
            location_type: Filter by precision.
            language: BCP-47 language code.

        Returns:
            A dict with geocoding result.
        """
        # Validate lat/lng [G9]
        if latitude < -90 or latitude > 90 or longitude < -180 or longitude > 180:
            return {"error": "INVALID_REQUEST", "message": "Latitude must be in [-90,90] and longitude in [-180,180]."}

        try:
            self._auth_and_charge(api_key)
        except ValueError as e:
            return e.args[0]

        # Find nearest address [G10]
        best = None
        best_dist = float("inf")
        for addr in SAMPLE_ADDRESSES:
            d = _haversine_km(latitude, longitude, addr["lat"], addr["lng"])
            if d < best_dist:
                best_dist = d
                best = addr

        if best is None or best_dist > 50:  # 50 km threshold
            return {"status": "ZERO_RESULTS", "results": [], "message": "No address found near coordinates."}

        vp = _generate_viewport(best["lat"], best["lng"])
        result = GeocodingResult(
            formatted_address=best["address"],
            place_id=best["place_id"],
            latitude=best["lat"],
            longitude=best["lng"],
            location_type=best["location_type"],
            viewport_southwest_lat=vp["southwest_lat"],
            viewport_southwest_lng=vp["southwest_lng"],
            viewport_northeast_lat=vp["northeast_lat"],
            viewport_northeast_lng=vp["northeast_lng"],
        ).model_dump()
        return {"status": "OK", "result": result}

    @tool
    def geocode_place_id(self, api_key: str, place_id: str, language: str = None) -> dict:
        """Gets the address for a Place ID.

        Args:
            api_key: Valid API key.
            place_id: Place ID to look up (prefix 'ChIJ').
            language: BCP-47 language code.

        Returns:
            A GeocodingResult as a dict.
        """
        # Validate place_id format BEFORE authentication/charging
        if not place_id or not place_id.startswith("ChIJ"):
            return {"error": "INVALID_REQUEST", "message": "Invalid place_id format."}

        try:
            self._auth_and_charge(api_key)
        except ValueError as e:
            return e.args[0]

        # Look up from reference
        addr = ADDRESSES_BY_PLACE_ID.get(place_id)
        if addr is None:
            return {"error": "PlaceNotFound", "message": f"Place ID '{place_id}' not found."}

        vp = _generate_viewport(addr["lat"], addr["lng"])
        result = GeocodingResult(
            formatted_address=addr["address"],
            place_id=addr["place_id"],
            latitude=addr["lat"],
            longitude=addr["lng"],
            location_type=addr["location_type"],
            viewport_southwest_lat=vp["southwest_lat"],
            viewport_southwest_lng=vp["southwest_lng"],
            viewport_northeast_lat=vp["northeast_lat"],
            viewport_northeast_lng=vp["northeast_lng"],
        ).model_dump()
        return {"status": "OK", "result": result}

    @tool
    def search_places_text(self, api_key: str, text_query: str, included_type: str = None,
                           language_code: str = None, region_code: str = None,
                           rank_preference: str = "RELEVANCE", max_result_count: int = 10,
                           location_bias: dict = None, location_restriction: dict = None,
                           price_levels: list = None, open_now: bool = None,
                           min_rating: float = None, strict_type_filtering: bool = False) -> dict:
        """Text Search: returns a list of places matching a text query.

        Args:
            api_key: Valid API key.
            text_query: Natural language search text (max 500 chars).
            included_type: Restrict to a specific place type.
            language_code: BCP-47 language code.
            region_code: CLDR region code.
            rank_preference: RELEVANCE or DISTANCE.
            max_result_count: Maximum results to return (1-20). Default 10.
            location_bias: Bias results toward a region.
            location_restriction: Restrict results to within a region.
            price_levels: Filter by price levels.
            open_now: Only return places open now.
            min_rating: Minimum rating (0.0-5.0).
            strict_type_filtering: If true, only exact primary type matches.

        Returns:
            Dict with places list and optional next_page_token.
        """
        # Validate text_query [G12]
        if not text_query or text_query.strip() == "":
            return {"error": "INVALID_REQUEST", "message": "text_query is required."}

        # Validate max_result_count [G13]
        max_count = max_result_count
        if max_count > 20:
            max_count = 20

        try:
            self._auth_and_charge(api_key)
        except ValueError as e:
            return e.args[0]

        # Filter places
        results = self._find_places(
            text_query=text_query,
            included_type=included_type,
            price_levels=price_levels,
            min_rating=min_rating,
            open_now=open_now,
            strict_type=strict_type_filtering,
        )

        # If location_restriction, filter by circle
        if location_restriction is not None:
            circle = location_restriction.get("circle", {})
            center = circle.get("center", {})
            radius = circle.get("radius", 0)
            if center and radius:
                clat = center.get("lat", 0)
                clng = center.get("lng", 0)
                filtered = []
                for p in results:
                    d = _haversine_km(clat, clng, p["latitude"], p["longitude"]) * 1000
                    if d <= radius:
                        filtered.append(p)
                results = filtered

        # If location_bias, do the same but don't exclude (just sort later)
        bias_center = None
        if location_bias is not None:
            circle = location_bias.get("circle") or {}
            if circle:
                center = circle.get("center", {})
                if center:
                    bias_center = (center.get("lat", 0), center.get("lng", 0))
            rect = location_bias.get("rectangle") or {}
            if not bias_center and rect:
                low = rect.get("low", {})
                high = rect.get("high", {})
                if low and high:
                    bias_center = (
                        (low.get("lat", 0) + high.get("lat", 0)) / 2,
                        (low.get("lng", 0) + high.get("lng", 0)) / 2,
                    )

        # Rank by distance if requested
        if rank_preference == "DISTANCE" and bias_center:
            results.sort(key=lambda p: _haversine_km(bias_center[0], bias_center[1], p["latitude"], p["longitude"]))

        # Limit
        places = [Place(**p).model_dump() for p in results[:max_count]]

        next_token = None
        if len(results) > max_count:
            next_token = f"next_{len(places)}_{len(results)}"

        return {"places": places, "next_page_token": next_token}

    @tool
    def search_places_nearby(self, api_key: str, location_restriction: dict = None,
                             included_types: list = None, excluded_types: list = None,
                             included_primary_types: list = None,
                             max_result_count: int = 10, rank_preference: str = "POPULARITY",
                             language_code: str = None, region_code: str = None) -> dict:
        """Nearby Search: returns places near a specified location within a circle.

        Args:
            api_key: Valid API key.
            location_restriction: Required. Circle restriction.
            included_types: Place types to include.
            excluded_types: Place types to exclude.
            included_primary_types: Primary types to include.
            max_result_count: Maximum results (1-20). Default 10.
            rank_preference: POPULARITY or DISTANCE.
            language_code: BCP-47 language code.
            region_code: CLDR region code.

        Returns:
            Dict with places list and optional next_page_token.
        """
        # Validate location_restriction [G14] [G15]
        if location_restriction is None:
            return {"error": "INVALID_REQUEST", "message": "location_restriction is required for nearby search."}
        circle = location_restriction.get("circle")
        if circle is None or "center" not in circle or "radius" not in circle:
            return {"error": "INVALID_REQUEST", "message": "location_restriction must contain a circle with center and radius."}

        max_count = max_result_count
        if max_count > 20:
            max_count = 20

        try:
            self._auth_and_charge(api_key)
        except ValueError as e:
            return e.args[0]

        center = circle["center"]
        radius = circle["radius"]
        clat = center.get("lat", 0)
        clng = center.get("lng", 0)

        results = []
        for p in SAMPLE_PLACES:
            d = _haversine_km(clat, clng, p["latitude"], p["longitude"]) * 1000
            if d > radius:
                continue
            # Type filters
            if included_types:
                if not any(t in included_types for t in p["types"]):
                    continue
            if excluded_types:
                if any(t in excluded_types for t in p["types"]):
                    continue
            if included_primary_types:
                if p["primary_type"] not in included_primary_types:
                    continue
            results.append(p)

        # Sort by distance if requested
        if rank_preference == "DISTANCE":
            results.sort(key=lambda p: _haversine_km(clat, clng, p["latitude"], p["longitude"]))
        else:
            # POPULARITY: sort by rating descending
            results.sort(key=lambda p: -(p.get("rating") or 0))

        places = [Place(**p).model_dump() for p in results[:max_count]]
        next_token = None
        if len(results) > max_count:
            next_token = f"nearby_next_{len(places)}_{len(results)}"

        return {"places": places, "next_page_token": next_token}

    @tool
    def get_place_details(self, api_key: str, place_id: str,
                          fields: list = None, language_code: str = None,
                          region_code: str = None) -> dict:
        """Returns detailed information about a place.

        Args:
            api_key: Valid API key.
            place_id: Place ID to retrieve.
            fields: List of field names to return (field mask). Required.
            language_code: BCP-47 language code.
            region_code: CLDR region code.

        Returns:
            The Place object with only requested fields populated.
        """
        # Field mask required [G16]
        if fields is None or len(fields) == 0:
            return {"error": "INVALID_REQUEST", "message": "A field mask (fields list) is required for place details."}

        try:
            self._auth_and_charge(api_key)
        except ValueError as e:
            return e.args[0]

        # Look up place
        place_data = PLACES_BY_ID.get(place_id)
        if place_data is None:
            return {"error": "PlaceNotFound", "message": f"Place '{place_id}' not found."}

        # Build full place model then filter fields [G17]
        full = Place(**place_data)
        full_dict = full.model_dump()

        # Filter to requested fields [G17]
        result = {}
        for f in fields:
            if f in full_dict:
                result[f] = full_dict[f]

        return {"place": result}

    @tool
    def get_place_photo(self, api_key: str, place_id: str, photo_reference: str,
                        max_height_px: int = None, max_width_px: int = None,
                        skip_http_redirect: bool = False) -> dict:
        """Returns a photo for a place.

        Args:
            api_key: Valid API key.
            place_id: Place ID of the associated place.
            photo_reference: Photo reference (prefix 'photo_').
            max_height_px: Maximum height in pixels (1-4800).
            max_width_px: Maximum width in pixels (1-4800).
            skip_http_redirect: If true, return data directly.

        Returns:
            Dict with photo_uri.
        """
        # Validate photo_reference format BEFORE authentication/charging
        if not photo_reference or not photo_reference.startswith("photo_"):
            return {"error": "INVALID_REQUEST", "message": "Invalid photo_reference format."}

        try:
            self._auth_and_charge(api_key)
        except ValueError as e:
            return e.args[0]

        # Check place exists
        if place_id not in PLACES_BY_ID:
            return {"error": "PlaceNotFound", "message": f"Place '{place_id}' not found."}

        # Generate deterministic photo URI
        h = max_height_px or 600
        w = max_width_px or 800
        photo_uri = f"https://maps.googleapis.com/maps/api/place/photo?photo_reference={photo_reference}&maxheight={h}&maxwidth={w}&key=REDACTED"

        return {"photo_uri": photo_uri}

    @tool
    def autocomplete_places(self, api_key: str, input: str,
                            location_bias: dict = None, location_restriction: dict = None,
                            included_primary_types: list = None,
                            included_region_codes: list = None,
                            language_code: str = None, region_code: str = None,
                            origin: dict = None, input_offset: int = None,
                            include_query_predictions: bool = True,
                            session_token: str = None) -> dict:
        """Returns place and query predictions based on a partial input string.

        Args:
            api_key: Valid API key.
            input: Partial text to autocomplete (max 500 chars).
            location_bias: Bias toward location.
            location_restriction: Restrict to location.
            included_primary_types: Primary types to include.
            included_region_codes: Region codes to include.
            language_code: BCP-47 language code.
            region_code: CLDR region code.
            origin: Origin {latitude, longitude} for distance calculation.
            input_offset: Cursor position in input.
            include_query_predictions: Whether to include query predictions.
            session_token: Session token for billing.

        Returns:
            Dict with suggestions list.
        """
        # Validate input [G19]
        if not input or input.strip() == "":
            return {"error": "INVALID_REQUEST", "message": "input is required."}

        try:
            self._auth_and_charge(api_key)
        except ValueError as e:
            return e.args[0]

        inp = input.lower()
        suggestions = []

        # Match against place names
        for p in SAMPLE_PLACES:
            if inp in p["display_name"].lower() or inp in p["formatted_address"].lower():
                if included_primary_types and p["primary_type"] not in included_primary_types:
                    continue
                dist = None
                if origin:
                    dist = int(_haversine_km(origin.get("lat", 0), origin.get("lng", 0), p["latitude"], p["longitude"]) * 1000)
                suggestion = AutocompleteSuggestion(
                    place_id=p["place_id"],
                    text=p["display_name"] + ", " + p["short_formatted_address"],
                    main_text=p["display_name"],
                    secondary_text=p["short_formatted_address"],
                    types=p["types"],
                    distance_meters=dist,
                    is_query_prediction=False,
                ).model_dump()
                suggestions.append(suggestion)
                if len(suggestions) >= 5:
                    break

        # Add query predictions if requested
        if include_query_predictions and len(suggestions) < 5:
            qp = AutocompleteSuggestion(
                place_id=None,
                text=input + " near me",
                main_text=input + " near me",
                secondary_text="Search nearby",
                types=[],
                distance_meters=None,
                is_query_prediction=True,
            ).model_dump()
            suggestions.append(qp)

        return {"suggestions": suggestions}

    @tool
    def compute_route(self, api_key: str, origin: dict, destination: dict,
                      waypoints: list = None, travel_mode: str = "DRIVE",
                      routing_preference: str = None, departure_time: str = None,
                      alternatives: bool = False, language_code: str = None,
                      region_code: str = None, units: str = "METRIC",
                      avoid: list = None, optimize_waypoint_order: bool = False) -> dict:
        """Computes a route between origin and destination.

        Args:
            api_key: Valid API key.
            origin: Origin as {address, place_id, or latitude/longitude}.
            destination: Destination (same structure as origin).
            waypoints: Intermediate points (max 10).
            travel_mode: DRIVE, WALK, BICYCLE, TRANSIT, TWO_WHEELER.
            routing_preference: TRAFFIC_AWARE or TRAFFIC_AWARE_OPTIMAL.
            departure_time: ISO 8601 departure time.
            alternatives: Whether to return alternative routes.
            language_code: BCP-47 language code.
            region_code: CLDR region code.
            units: METRIC or IMPERIAL.
            avoid: Features to avoid (tolls, highways, ferries, indoor).
            optimize_waypoint_order: Reorder waypoints optimally.

        Returns:
            Dict with routes list.
        """
        # Validate origin/destination [G20]
        if not origin or not destination:
            return {"error": "INVALID_REQUEST", "message": "origin and destination are required."}

        # Check waypoints limit [G21]
        if waypoints and len(waypoints) > 10:
            return {"error": "INVALID_REQUEST", "message": "Maximum 10 waypoints allowed."}

        try:
            self._auth_and_charge(api_key)
        except ValueError as e:
            return e.args[0]

        # Resolve origin/destination to approximate city-level strings for route lookup
        def _resolve_location(loc: dict) -> str:
            if "address" in loc:
                return loc["address"]
            if "place_id" in loc:
                pid = loc["place_id"]
                p = PLACES_BY_ID.get(pid)
                if p:
                    return p["short_formatted_address"]
                a = ADDRESSES_BY_PLACE_ID.get(pid)
                if a:
                    return a["address"]
            if "latitude" in loc and "longitude" in loc:
                # Find nearest place
                lat, lng = loc["latitude"], loc["longitude"]
                best = None
                best_dist = float("inf")
                for p in SAMPLE_PLACES:
                    d = _haversine_km(lat, lng, p["latitude"], p["longitude"])
                    if d < best_dist:
                        best_dist = d
                        best = p
                if best and best_dist < 50:
                    return best["short_formatted_address"]
            return None

        orig_str = _resolve_location(origin)
        dest_str = _resolve_location(destination)

        if not orig_str or not dest_str:
            return {"error": "NoRouteFound", "message": "Could not resolve origin or destination."}

        # Look up in route reference data
        has_traffic = routing_preference in ("TRAFFIC_AWARE", "TRAFFIC_AWARE_OPTIMAL")
        best = None
        for r in ROUTE_DATA:
            if r["mode"] != travel_mode:
                continue
            if (r["origin"].lower() in orig_str.lower() or orig_str.lower() in r["origin"].lower()) and \
               (r["dest"].lower() in dest_str.lower() or dest_str.lower() in r["dest"].lower()):
                if has_traffic and r.get("traffic"):
                    best = r
                    break
                if not has_traffic and not r.get("traffic"):
                    best = r
                    break
                if best is None:
                    best = r

        if best is None:
            return {"error": "NoRouteFound", "message": "No route found between the specified locations."}

        dist_m = int(best["dist_km"] * 1000)
        dur_s = int(best["duration_min"] * 60)
        dur_traffic_s = dur_s
        if best.get("traffic"):
            dur_traffic_s = int(best["duration_min"] * 60)
        else:
            dur_traffic_s = None

        self.config.next_route_num += 1
        route_id = f"rte_{self.config.next_route_num}"

        leg = RouteLeg(
            distance_meters=dist_m,
            duration_seconds=dur_s,
            start_address=orig_str,
            end_address=dest_str,
            start_location_lat=origin.get("latitude", 0),
            start_location_lng=origin.get("longitude", 0),
            end_location_lat=destination.get("latitude", 1),
            end_location_lng=destination.get("longitude", 1),
            steps=[{"distance_meters": dist_m, "duration_seconds": dur_s, "instruction": f"Travel from {orig_str} to {dest_str}"}],
        )

        route = Route(
            route_id=route_id,
            distance_meters=dist_m,
            duration_seconds=dur_s,
            duration_in_traffic_seconds=dur_traffic_s,
            polyline_encoded=_simple_polyline(dist_m),
            travel_mode=travel_mode,
            legs=[leg.model_dump()],
            toll_info=None,
            warnings=[],
        )

        routes = [route.model_dump()]
        if alternatives:
            alt = route.model_dump()
            alt["route_id"] = f"rte_{self.config.next_route_num}_alt"
            alt["distance_meters"] = int(dist_m * 1.15)
            alt["duration_seconds"] = int(dur_s * 1.2)
            routes.append(alt)

        return {"routes": routes}

    @tool
    def compute_distance_matrix(self, api_key: str, origins: list, destinations: list,
                                travel_mode: str = "DRIVE", routing_preference: str = None,
                                departure_time: str = None, language_code: str = None,
                                region_code: str = None, units: str = "METRIC",
                                avoid: list = None) -> dict:
        """Computes travel distance and time for a matrix of origins and destinations.

        Args:
            api_key: Valid API key.
            origins: Array of origin points (max 25).
            destinations: Array of destination points (max 25).
            travel_mode: DRIVE, WALK, BICYCLE, TRANSIT, TWO_WHEELER.
            routing_preference: TRAFFIC_AWARE or TRAFFIC_AWARE_OPTIMAL.
            departure_time: ISO 8601 departure time.
            language_code: BCP-47 language code.
            region_code: CLDR region code.
            units: METRIC or IMPERIAL.
            avoid: Features to avoid.

        Returns:
            Dict with rows containing elements.
        """
        # Validate sizes [G22]
        if not origins or len(origins) > 25:
            return {"error": "INVALID_REQUEST", "message": "origins must be a non-empty list with max 25 elements."}
        if not destinations or len(destinations) > 25:
            return {"error": "INVALID_REQUEST", "message": "destinations must be a non-empty list with max 25 elements."}
        if len(origins) * len(destinations) > 625:
            return {"error": "MaxElementsExceeded", "message": "Maximum 625 elements (25 x 25)."}

        try:
            self._auth_and_charge(api_key)
        except ValueError as e:
            return e.args[0]

        has_traffic = routing_preference in ("TRAFFIC_AWARE", "TRAFFIC_AWARE_OPTIMAL")

        # Build matrix rows
        rows = []
        for orig in origins:
            elements = []
            for dest in destinations:
                # Simple distance estimation using haversine
                def _get_lat_lng(loc):
                    if "latitude" in loc and "longitude" in loc:
                        return loc["latitude"], loc["longitude"]
                    if "place_id" in loc:
                        p = PLACES_BY_ID.get(loc["place_id"])
                        if p:
                            return p["latitude"], p["longitude"]
                    return 0, 0

                o_lat, o_lng = _get_lat_lng(orig)
                d_lat, d_lng = _get_lat_lng(dest)
                dist_km = _haversine_km(o_lat, o_lng, d_lat, d_lng)
                dist_m = int(dist_km * 1000)
                # Estimate: 50 km/h average
                dur_s = int(dist_km / 50 * 3600) if dist_km > 0 else 0
                dur_traffic_s = int(dur_s * 1.2) if has_traffic else None

                elem = {
                    "status": "OK",
                    "distance_meters": dist_m,
                    "duration_seconds": dur_s,
                }
                if dur_traffic_s is not None:
                    elem["duration_in_traffic_seconds"] = dur_traffic_s
                elements.append(elem)
            rows.append({"elements": elements})

        return {"rows": rows}

    @tool
    def get_elevation(self, api_key: str, locations: list, path: bool = False,
                      samples: int = None) -> dict:
        """Returns elevation data for one or more points.

        Args:
            api_key: Valid API key.
            locations: Array of {latitude, longitude} points (max 512).
            path: If true, treat locations as a sampled path.
            samples: Number of samples along path (required if path=true).

        Returns:
            Dict with results list and status.
        """
        # Validate locations [G23]
        if not locations:
            return {"error": "INVALID_REQUEST", "message": "locations is required."}
        if len(locations) > 512:
            return {"error": "INVALID_REQUEST", "message": "Maximum 512 locations."}

        # Validate samples for path [G24] [G25]
        if path:
            if samples is None:
                return {"error": "INVALID_REQUEST", "message": "samples is required when path=true."}
            if samples > 512:
                return {"error": "INVALID_REQUEST", "message": "samples must not exceed 512."}

        # Validate lat/lng [G33]
        for loc in locations:
            lat = loc.get("latitude", 0)
            lng = loc.get("longitude", 0)
            if lat < -90 or lat > 90 or lng < -180 or lng > 180:
                return {"error": "INVALID_REQUEST", "message": f"Invalid coordinates: lat={lat}, lng={lng}"}

        try:
            self._auth_and_charge(api_key)
        except ValueError as e:
            return e.args[0]

        results = []
        if path:
            # Interpolate along path
            if len(locations) < 2:
                return {"error": "INVALID_REQUEST", "message": "At least 2 locations needed for path."}
            total_dist = 0.0
            segments = []
            for i in range(len(locations) - 1):
                d = _haversine_km(locations[i]["latitude"], locations[i]["longitude"],
                                  locations[i + 1]["latitude"], locations[i + 1]["longitude"])
                segments.append(d)
                total_dist += d
            for s in range(samples):
                frac = s / max(samples - 1, 1)
                target = frac * total_dist
                accum = 0.0
                for i, seg_d in enumerate(segments):
                    if accum + seg_d >= target or i == len(segments) - 1:
                        seg_frac = (target - accum) / max(seg_d, 1)
                        seg_frac = max(0, min(1, seg_frac))
                        lat = locations[i]["latitude"] + (locations[i + 1]["latitude"] - locations[i]["latitude"]) * seg_frac
                        lng = locations[i]["longitude"] + (locations[i + 1]["longitude"] - locations[i]["longitude"]) * seg_frac
                        elev, res = _interpolate_elevation(lat, lng)
                        results.append(ElevationResult(
                            latitude=lat, longitude=lng,
                            elevation_meters=elev, resolution_meters=res,
                        ).model_dump())
                        break
                    accum += seg_d
        else:
            for loc in locations:
                lat = loc.get("latitude", 0)
                lng = loc.get("longitude", 0)
                elev, res = _interpolate_elevation(lat, lng)
                results.append(ElevationResult(
                    latitude=lat, longitude=lng,
                    elevation_meters=elev, resolution_meters=res,
                ).model_dump())

        return {"results": results, "status": "OK"}

    @tool
    def get_time_zone(self, api_key: str, latitude: float, longitude: float,
                      timestamp: int, language: str = None) -> dict:
        """Returns time zone information for a coordinate at a given date/time.

        Args:
            api_key: Valid API key.
            latitude: Latitude in decimal degrees (-90 to 90).
            longitude: Longitude in decimal degrees (-180 to 180).
            timestamp: Unix epoch seconds (determines DST).
            language: BCP-47 language code for localized time zone name.

        Returns:
            Dict with time zone information and status.
        """
        # Validate lat/lng [G26]
        if latitude < -90 or latitude > 90 or longitude < -180 or longitude > 180:
            return {"error": "INVALID_REQUEST", "message": "Latitude must be in [-90,90] and longitude in [-180,180]."}

        try:
            self._auth_and_charge(api_key)
        except ValueError as e:
            return e.args[0]

        # Find nearest time zone based on coordinates
        # Simple heuristic: use longitude to determine approximate time zone
        # For deterministic behavior, find the closest known zone
        closest_zone = "Europe/London"  # default
        best_dist = float("inf")

        # Map of approximate lat/lng -> timezone for key reference points
        tz_approx = {
            "America/New_York": (40.7128, -74.0060),
            "America/Chicago": (41.8789, -87.6359),
            "America/Denver": (39.7392, -104.9903),
            "America/Los_Angeles": (34.0522, -118.2437),
            "America/Anchorage": (61.2181, -149.9003),
            "Pacific/Honolulu": (21.3069, -157.8583),
            "America/Toronto": (43.6532, -79.3832),
            "America/Vancouver": (49.2827, -123.1207),
            "America/Sao_Paulo": (-23.5505, -46.6333),
            "Europe/London": (51.5074, -0.1278),
            "Europe/Paris": (48.8566, 2.3522),
            "Europe/Helsinki": (60.1699, 24.9384),
            "Europe/Moscow": (55.7558, 37.6173),
            "Asia/Dubai": (25.2048, 55.2708),
            "Asia/Kolkata": (28.6139, 77.2090),
            "Asia/Bangkok": (13.7563, 100.5018),
            "Asia/Shanghai": (31.2304, 121.4737),
            "Asia/Tokyo": (35.6762, 139.6503),
            "Asia/Seoul": (37.5665, 126.9780),
            "Australia/Sydney": (-33.8688, 151.2093),
            "Pacific/Auckland": (-36.8485, 174.7633),
            "America/Mexico_City": (19.4326, -99.1332),
            "Africa/Cairo": (30.0444, 31.2357),
            "Africa/Johannesburg": (-26.2041, 28.0473),
        }

        for zid, (tlat, tlng) in tz_approx.items():
            d = _haversine_km(latitude, longitude, tlat, tlng)
            if d < best_dist:
                best_dist = d
                closest_zone = zid

        tz_info = TIMEZONE_BY_ID.get(closest_zone, TIMEZONE_BY_ID["Europe/London"])

        # Determine DST: simple heuristic using timestamp month
        days_since_epoch = timestamp // 86400
        month = ((days_since_epoch % 365) // 30) + 1
        is_dst = 3 <= month <= 10  # Approximate DST period for Northern hemisphere

        # Override for zones without DST
        if tz_info["dst_offset"] == 0:
            is_dst = False

        dst_sec = tz_info["dst_offset"] * 60
        dst_off = dst_sec if is_dst else 0
        raw_off = tz_info["raw_offset"] * 60
        total_off = raw_off + dst_off

        # Generate a localized name
        tz_name = closest_zone.split("/")[-1].replace("_", " ")
        if is_dst:
            tz_name = tz_name + " Daylight Time"
        else:
            tz_name = tz_name + " Standard Time"

        return TimeZoneResult(
            time_zone_id=closest_zone,
            time_zone_name=tz_name,
            dst_offset_seconds=dst_off,
            raw_offset_seconds=raw_off,
            total_offset_seconds=total_off,
        ).model_dump()

    @tool
    def snap_to_roads(self, api_key: str, points: list, interpolate: bool = False) -> dict:
        """Snaps GPS coordinates to the nearest road.

        Args:
            api_key: Valid API key.
            points: Array of {latitude, longitude} GPS points (max 100).
            interpolate: Whether to interpolate between snapped points.

        Returns:
            Dict with snapped_points list.
        """
        # Validate points [G27] [G28]
        if not points:
            return {"error": "INVALID_REQUEST", "message": "points list is required."}
        if len(points) > 100:
            return {"error": "INVALID_REQUEST", "message": "Maximum 100 points allowed."}

        try:
            self._auth_and_charge(api_key)
        except ValueError as e:
            return e.args[0]

        snapped = []
        for i, pt in enumerate(points):
            lat = pt.get("latitude", 0)
            lng = pt.get("longitude", 0)

            # Snap to nearest "road" - find nearest place in reference data
            nearest_place = None
            best_dist = float("inf")
            for p in SAMPLE_PLACES:
                d = _haversine_km(lat, lng, p["latitude"], p["longitude"])
                if d < best_dist:
                    best_dist = d
                    nearest_place = p

            # Snapping offset (small deterministic offset)
            snap_offset = 0.001 * (i % 5)  # 0 to 0.004 degrees
            snap_lat = lat + snap_offset
            snap_lng = lng + snap_offset
            snap_dist = best_dist * 1000  # km to m

            sp = SnappedPoint(
                original_index=i,
                latitude=snap_lat,
                longitude=snap_lng,
                place_id=nearest_place["place_id"] if nearest_place else None,
                snapped_distance_meters=round(snap_dist, 1),
            )
            snapped.append(sp.model_dump())

        # If interpolate, add intermediate points
        if interpolate and len(snapped) > 1:
            interp = []
            for j in range(len(snapped) - 1):
                interp.append(snapped[j])
                avg_lat = (snapped[j]["latitude"] + snapped[j + 1]["latitude"]) / 2
                avg_lng = (snapped[j]["longitude"] + snapped[j + 1]["longitude"]) / 2
                interp.append(SnappedPoint(
                    original_index=-1,
                    latitude=avg_lat,
                    longitude=avg_lng,
                    place_id=None,
                    snapped_distance_meters=0,
                ).model_dump())
            interp.append(snapped[-1])
            snapped = interp

        return {"snapped_points": snapped}

    @tool
    def get_quota_usage(self, api_key: str, project_id: str = None) -> dict:
        """Returns current API call count and remaining quota.

        Args:
            api_key: Valid API key (also used to authenticate).
            project_id: Project ID to query (optional, defaults to key's project).

        Returns:
            Dict with total_today, remaining, limit, reset_time.
        """
        try:
            key_project_id = self._authenticate(api_key)
        except ValueError as e:
            return e.args[0]

        # Resolve project_id [G29]
        pid = project_id if project_id else key_project_id
        if pid not in self.config.projects:
            return {"error": "INVALID_REQUEST", "message": "Project not found."}

        # Charge quota for this call
        try:
            self._check_and_charge_quota(pid)
        except ValueError as e:
            return e.args[0]

        proj = self.config.projects[pid]
        return {
            "total_today": proj.daily_quota_used,
            "remaining": max(0, proj.daily_quota_limit - proj.daily_quota_used),
            "limit": proj.daily_quota_limit,
            "reset_time": "2024-01-02T00:00:00Z",
        }

    @tool
    def get_api_status(self) -> dict:
        """Returns the current status/health of the API.

        Does not require authentication and does not consume quota [G30].

        Args:
            None.

        Returns:
            Dict with status and version.
        """
        return {"status": "OK", "version": "1.0.0"}


TOOL_CLASS = MapFlow
