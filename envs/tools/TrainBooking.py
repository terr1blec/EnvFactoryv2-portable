"""
TrainBooking — European rail ticket booking system.

Domain: travel
Modeled on Sabre Rail Web Services and All Aboard APIs.
"""
from __future__ import annotations

import re
from typing import Dict, List, Optional, Tuple

from pydantic import BaseModel, Field

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
#  Helper: deterministic ID generation
# ---------------------------------------------------------------------------

def _next_id(prefix: str, counter: int) -> str:
    """Return a deterministic ID based on an incrementing counter."""
    return f"{prefix}-{counter:04d}"

def _time_add_minutes(iso_str: str, minutes: int) -> str:
    """Add minutes to an ISO 8601 datetime string (UTC, no timezone change)."""
    # Simple parsing: YYYY-MM-DDTHH:MM:SSZ
    import datetime
    dt = datetime.datetime.strptime(iso_str, "%Y-%m-%dT%H:%M:%SZ")
    dt += datetime.timedelta(minutes=minutes)
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")

def _parse_date(iso_str: str) -> tuple:
    """Parse YYYY-MM-DD from an ISO string."""
    import datetime
    return datetime.datetime.strptime(iso_str[:10], "%Y-%m-%d").date()

def _is_expired(expires_at: str, current_time: str) -> bool:
    """Check if expires_at is before current_time."""
    return expires_at < current_time

# ---------------------------------------------------------------------------
#  Reference data constants
# ---------------------------------------------------------------------------

STATIONS_DATA = [
    {"code": "8775100", "name": "Paris Gare du Nord", "city_name": "Paris", "country_code": "FR", "is_city": False, "timezone": "Europe/Paris", "latitude": 48.8809, "longitude": 2.3553, "address": None, "eva_number": None, "sncf_code": None},
    {"code": "8778401", "name": "Paris Gare de Lyon", "city_name": "Paris", "country_code": "FR", "is_city": False, "timezone": "Europe/Paris", "latitude": 48.8448, "longitude": 2.3735, "address": None, "eva_number": None, "sncf_code": None},
    {"code": "8739310", "name": "Paris Gare Montparnasse", "city_name": "Paris", "country_code": "FR", "is_city": False, "timezone": "Europe/Paris", "latitude": 48.8404, "longitude": 2.3193, "address": None, "eva_number": None, "sncf_code": None},
    {"code": "8711300", "name": "Paris Gare de l'Est", "city_name": "Paris", "country_code": "FR", "is_city": False, "timezone": "Europe/Paris", "latitude": 48.8763, "longitude": 2.3592, "address": None, "eva_number": None, "sncf_code": None},
    {"code": "8001071", "name": "Hamburg Hbf", "city_name": "Hamburg", "country_code": "DE", "is_city": False, "timezone": "Europe/Berlin", "latitude": 53.5527, "longitude": 10.0067, "address": None, "eva_number": "8001071", "sncf_code": None},
    {"code": "8000105", "name": "Frankfurt(M)Hbf", "city_name": "Frankfurt", "country_code": "DE", "is_city": False, "timezone": "Europe/Berlin", "latitude": 50.1070, "longitude": 8.6627, "address": None, "eva_number": "8000105", "sncf_code": None},
    {"code": "8000261", "name": "München Hbf", "city_name": "Munich", "country_code": "DE", "is_city": False, "timezone": "Europe/Berlin", "latitude": 48.1402, "longitude": 11.5607, "address": None, "eva_number": "8000261", "sncf_code": None},
    {"code": "8011160", "name": "Berlin Hbf", "city_name": "Berlin", "country_code": "DE", "is_city": False, "timezone": "Europe/Berlin", "latitude": 52.5251, "longitude": 13.3694, "address": None, "eva_number": "8011160", "sncf_code": None},
    {"code": "8303800", "name": "Amsterdam Centraal", "city_name": "Amsterdam", "country_code": "NL", "is_city": False, "timezone": "Europe/Amsterdam", "latitude": 52.3790, "longitude": 4.9006, "address": None, "eva_number": None, "sncf_code": None},
    {"code": "8800004", "name": "London St Pancras", "city_name": "London", "country_code": "GB", "is_city": False, "timezone": "Europe/London", "latitude": 51.5300, "longitude": -0.1253, "address": None, "eva_number": None, "sncf_code": None},
    {"code": "8300088", "name": "Brussel-Zuid/Midi", "city_name": "Brussels", "country_code": "BE", "is_city": False, "timezone": "Europe/Brussels", "latitude": 50.8357, "longitude": 4.3366, "address": None, "eva_number": None, "sncf_code": None},
    {"code": "8302100", "name": "Rotterdam Centraal", "city_name": "Rotterdam", "country_code": "NL", "is_city": False, "timezone": "Europe/Amsterdam", "latitude": 51.9249, "longitude": 4.4687, "address": None, "eva_number": None, "sncf_code": None},
    {"code": "8579127", "name": "Milano Centrale", "city_name": "Milan", "country_code": "IT", "is_city": False, "timezone": "Europe/Rome", "latitude": 45.4858, "longitude": 9.2043, "address": None, "eva_number": None, "sncf_code": None},
    {"code": "8579372", "name": "Roma Termini", "city_name": "Rome", "country_code": "IT", "is_city": False, "timezone": "Europe/Rome", "latitude": 41.9005, "longitude": 12.5018, "address": None, "eva_number": None, "sncf_code": None},
    {"code": "8300604", "name": "Wien Hbf", "city_name": "Vienna", "country_code": "AT", "is_city": False, "timezone": "Europe/Vienna", "latitude": 48.1867, "longitude": 16.3758, "address": None, "eva_number": None, "sncf_code": None},
    {"code": "8503000", "name": "Zürich HB", "city_name": "Zurich", "country_code": "CH", "is_city": False, "timezone": "Europe/Zurich", "latitude": 47.3777, "longitude": 8.5403, "address": None, "eva_number": None, "sncf_code": None},
    {"code": "7100000", "name": "Berlin Ostbahnhof", "city_name": "Berlin", "country_code": "DE", "is_city": False, "timezone": "Europe/Berlin", "latitude": 52.5106, "longitude": 13.4346, "address": None, "eva_number": None, "sncf_code": None},
    {"code": "8775800", "name": "Lyon Part-Dieu", "city_name": "Lyon", "country_code": "FR", "is_city": False, "timezone": "Europe/Paris", "latitude": 45.7606, "longitude": 4.8595, "address": None, "eva_number": None, "sncf_code": None},
    {"code": "7170000", "name": "Madrid Puerta de Atocha", "city_name": "Madrid", "country_code": "ES", "is_city": False, "timezone": "Europe/Madrid", "latitude": 40.4069, "longitude": -3.6897, "address": None, "eva_number": None, "sncf_code": None},
    {"code": "7100130", "name": "Barcelona Sants", "city_name": "Barcelona", "country_code": "ES", "is_city": False, "timezone": "Europe/Madrid", "latitude": 41.3802, "longitude": 2.1407, "address": None, "eva_number": None, "sncf_code": None},
]

OPERATORS_DATA = [
    {"code": "SNCF", "name": "SNCF Voyageurs", "country_code": "FR", "gds_code": "2C"},
    {"code": "DB", "name": "Deutsche Bahn", "country_code": "DE", "gds_code": None},
    {"code": "EUROSTAR", "name": "Eurostar International", "country_code": "GB", "gds_code": None},
    {"code": "TRENITALIA", "name": "Trenitalia", "country_code": "IT", "gds_code": None},
    {"code": "RENFE", "name": "Renfe Viajeros", "country_code": "ES", "gds_code": "8X"},
    {"code": "OBB", "name": "ÖBB (Austrian Federal Railways)", "country_code": "AT", "gds_code": None},
    {"code": "SBB", "name": "Swiss Federal Railways", "country_code": "CH", "gds_code": None},
    {"code": "NS", "name": "Nederlandse Spoorwegen", "country_code": "NL", "gds_code": "6X"},
]

SERVICE_BRANDS_DATA = [
    {"code": "TGV_INOUI", "name": "TGV INOUI", "operator_code": "SNCF"},
    {"code": "OUIGO", "name": "OUIGO", "operator_code": "SNCF"},
    {"code": "INTERCITES", "name": "Intercités", "operator_code": "SNCF"},
    {"code": "ICE", "name": "InterCityExpress", "operator_code": "DB"},
    {"code": "IC", "name": "InterCity", "operator_code": "DB"},
    {"code": "EC", "name": "EuroCity", "operator_code": "DB"},
    {"code": "EUROSTAR", "name": "Eurostar", "operator_code": "EUROSTAR"},
    {"code": "FRECCIAROSSA", "name": "Frecciarossa", "operator_code": "TRENITALIA"},
    {"code": "FRECCIARGENTO", "name": "Frecciargento", "operator_code": "TRENITALIA"},
    {"code": "AVE", "name": "AVE", "operator_code": "RENFE"},
    {"code": "NIGHTJET", "name": "Nightjet", "operator_code": "OBB"},
    {"code": "IC_NOTTE", "name": "InterCity Notte", "operator_code": "TRENITALIA"},
]

FARE_TYPES_DATA = [
    {"code": "PREMS", "name": "Prem's", "operator_code": "SNCF", "service_class": "SECOND", "comfort_class": None, "is_refundable": False, "is_exchangeable": False, "refund_penalty_percent": 100, "exchange_penalty_percent": 100, "max_exchanges": 0, "instant_cancel_minutes": 0},
    {"code": "LOISIR", "name": "Loisir", "operator_code": "SNCF", "service_class": "SECOND", "comfort_class": None, "is_refundable": True, "is_exchangeable": True, "refund_penalty_percent": 19, "exchange_penalty_percent": 19, "max_exchanges": 1, "instant_cancel_minutes": 0},
    {"code": "BUSINESS_PREMIERE", "name": "Business Première", "operator_code": "SNCF", "service_class": "FIRST", "comfort_class": None, "is_refundable": True, "is_exchangeable": True, "refund_penalty_percent": 0, "exchange_penalty_percent": 0, "max_exchanges": 999, "instant_cancel_minutes": 0},
    {"code": "SUPER_SPAR", "name": "Super Sparpreis", "operator_code": "DB", "service_class": "SECOND", "comfort_class": None, "is_refundable": False, "is_exchangeable": False, "refund_penalty_percent": 100, "exchange_penalty_percent": 100, "max_exchanges": 0, "instant_cancel_minutes": 180},
    {"code": "SPAR", "name": "Sparpreis", "operator_code": "DB", "service_class": "SECOND", "comfort_class": None, "is_refundable": True, "is_exchangeable": True, "refund_penalty_percent": 19, "exchange_penalty_percent": 19, "max_exchanges": 1, "instant_cancel_minutes": 0},
    {"code": "FLEX", "name": "Flexpreis", "operator_code": "DB", "service_class": "SECOND", "comfort_class": None, "is_refundable": True, "is_exchangeable": True, "refund_penalty_percent": 0, "exchange_penalty_percent": 0, "max_exchanges": 999, "instant_cancel_minutes": 0},
    {"code": "STD", "name": "Standard", "operator_code": "EUROSTAR", "service_class": "SECOND", "comfort_class": None, "is_refundable": True, "is_exchangeable": True, "refund_penalty_percent": 25, "exchange_penalty_percent": 25, "max_exchanges": 1, "instant_cancel_minutes": 0},
    {"code": "STD_PREMIER", "name": "Standard Premier", "operator_code": "EUROSTAR", "service_class": "FIRST", "comfort_class": None, "is_refundable": True, "is_exchangeable": True, "refund_penalty_percent": 25, "exchange_penalty_percent": 25, "max_exchanges": 1, "instant_cancel_minutes": 0},
    {"code": "BUSINESS", "name": "Business Premier", "operator_code": "EUROSTAR", "service_class": "FIRST", "comfort_class": None, "is_refundable": True, "is_exchangeable": True, "refund_penalty_percent": 0, "exchange_penalty_percent": 0, "max_exchanges": 999, "instant_cancel_minutes": 0},
    {"code": "FLEXIBLE", "name": "Flexible", "operator_code": "FLEXIBLE", "service_class": "SECOND", "comfort_class": None, "is_refundable": True, "is_exchangeable": True, "refund_penalty_percent": 15, "exchange_penalty_percent": 15, "max_exchanges": 2, "instant_cancel_minutes": 0},
]

DISCOUNT_CARDS_DATA = [
    {"code": "AVANTAGE_JEUNE", "name": "Carte Avantage Jeune", "operator_code": "SNCF", "discount_percent": 30, "min_age": 12, "max_age": 27, "country_code": "FR"},
    {"code": "AVANTAGE_SENIOR", "name": "Carte Avantage Senior", "operator_code": "SNCF", "discount_percent": 30, "min_age": 60, "max_age": None, "country_code": "FR"},
    {"code": "AVANTAGE_ADULTE", "name": "Carte Avantage Adulte", "operator_code": "SNCF", "discount_percent": 30, "min_age": 28, "max_age": 59, "country_code": "FR"},
    {"code": "AVANTAGE_ENFANT", "name": "Carte Avantage Enfant", "operator_code": "SNCF", "discount_percent": 60, "min_age": 4, "max_age": 11, "country_code": "FR"},
    {"code": "BAHNCARD_25", "name": "BahnCard 25", "operator_code": "DB", "discount_percent": 25, "min_age": None, "max_age": None, "country_code": "DE"},
    {"code": "BAHNCARD_50", "name": "BahnCard 50", "operator_code": "DB", "discount_percent": 50, "min_age": None, "max_age": None, "country_code": "DE"},
    {"code": "SENIOR_RAILCARD", "name": "Senior Railcard", "operator_code": "EUROSTAR", "discount_percent": 33, "min_age": 60, "max_age": None, "country_code": "GB"},
    {"code": "YOUTH_RAILCARD", "name": "Youth Railcard", "operator_code": "EUROSTAR", "discount_percent": 33, "min_age": 12, "max_age": 27, "country_code": "GB"},
]

RAIL_PASS_PRODUCTS_DATA = [
    {"id": "PASS_GLOBAL_4D", "type": "GLOBAL", "name": "Global Pass 4 days", "class": "SECOND", "country_code": None, "travel_day_count": 4, "validity_days": 30, "price_amount": 21200, "price_currency": "EUR", "is_refundable": True, "youth_discount_percent": 20, "senior_discount_percent": 10, "child_free": True},
    {"id": "PASS_GLOBAL_5D", "type": "GLOBAL", "name": "Global Pass 5 days", "class": "SECOND", "country_code": None, "travel_day_count": 5, "validity_days": 30, "price_amount": 23900, "price_currency": "EUR", "is_refundable": True, "youth_discount_percent": 20, "senior_discount_percent": 10, "child_free": True},
    {"id": "PASS_GLOBAL_7D", "type": "GLOBAL", "name": "Global Pass 7 days", "class": "SECOND", "country_code": None, "travel_day_count": 7, "validity_days": 30, "price_amount": 28600, "price_currency": "EUR", "is_refundable": True, "youth_discount_percent": 20, "senior_discount_percent": 10, "child_free": True},
    {"id": "PASS_GLOBAL_10D", "type": "GLOBAL", "name": "Global Pass 10 days", "class": "SECOND", "country_code": None, "travel_day_count": 10, "validity_days": 60, "price_amount": 33500, "price_currency": "EUR", "is_refundable": True, "youth_discount_percent": 20, "senior_discount_percent": 10, "child_free": True},
    {"id": "PASS_GLOBAL_15D", "type": "GLOBAL", "name": "Global Pass 15 days", "class": "SECOND", "country_code": None, "travel_day_count": 15, "validity_days": 60, "price_amount": 41500, "price_currency": "EUR", "is_refundable": True, "youth_discount_percent": 20, "senior_discount_percent": 10, "child_free": True},
    {"id": "PASS_GLOBAL_CONT_15", "type": "GLOBAL", "name": "Continuous Pass 15 days", "class": "SECOND", "country_code": None, "travel_day_count": None, "validity_days": 15, "price_amount": 37000, "price_currency": "EUR", "is_refundable": True, "youth_discount_percent": 20, "senior_discount_percent": 10, "child_free": True},
]

ACCOMMODATIONS_DATA = [
    {"type": "SEAT", "description": "Standard seat (2nd class)", "max_occupancy": 1, "has_washbasin": False, "has_shower": False, "bed_linen_included": False, "is_private": False},
    {"type": "RECLINING", "description": "Reclining airline-style seat", "max_occupancy": 1, "has_washbasin": False, "has_shower": False, "bed_linen_included": False, "is_private": False},
    {"type": "COUCHETTE_6", "description": "6-berth couchette compartment", "max_occupancy": 6, "has_washbasin": False, "has_shower": False, "bed_linen_included": True, "is_private": False},
    {"type": "COUCHETTE_4", "description": "4-berth couchette compartment", "max_occupancy": 4, "has_washbasin": False, "has_shower": False, "bed_linen_included": True, "is_private": False},
    {"type": "SLEEPER_3", "description": "3-berth sleeper compartment", "max_occupancy": 3, "has_washbasin": True, "has_shower": False, "bed_linen_included": True, "is_private": False},
    {"type": "SLEEPER_2", "description": "2-berth sleeper compartment", "max_occupancy": 2, "has_washbasin": True, "has_shower": False, "bed_linen_included": True, "is_private": True},
    {"type": "SLEEPER_1", "description": "Single sleeper compartment", "max_occupancy": 1, "has_washbasin": True, "has_shower": False, "bed_linen_included": True, "is_private": True},
    {"type": "DELUXE_SLEEPER", "description": "Deluxe sleeper with private shower", "max_occupancy": 2, "has_washbasin": True, "has_shower": True, "bed_linen_included": True, "is_private": True},
]

ANCILLARIES_DATA = [
    {"code": "BICYCLE", "name": "Bicycle transport", "type": "BIKE", "price_amount": 1200, "price_currency": "EUR", "description": "Transport a bicycle on the train", "max_quantity": 1},
    {"code": "PET", "name": "Pet carriage", "type": "PET", "price_amount": 600, "price_currency": "EUR", "description": "Small pet in carrier (cat, small dog)", "max_quantity": 1},
    {"code": "EXTRA_LUGGAGE", "name": "Extra checked luggage", "type": "LUGGAGE", "price_amount": 800, "price_currency": "EUR", "description": "Additional suitcase beyond standard allowance", "max_quantity": 2},
    {"code": "BREAKFAST", "name": "Pre-ordered breakfast", "type": "MEAL", "price_amount": 950, "price_currency": "EUR", "description": "Continental breakfast served at seat (morning trains)", "max_quantity": 1},
    {"code": "MEAL", "name": "Hot meal service", "type": "MEAL", "price_amount": 1950, "price_currency": "EUR", "description": "Hot meal with drink (lunch/dinner trains)", "max_quantity": 1},
    {"code": "LOUNGE", "name": "Station lounge access", "type": "LOUNGE", "price_amount": 2900, "price_currency": "EUR", "description": "Access to DB/SNCF first-class lounges", "max_quantity": 1},
    {"code": "WIFI_PREMIUM", "name": "Premium WiFi", "type": "ENTERTAINMENT", "price_amount": 450, "price_currency": "EUR", "description": "High-speed WiFi throughout journey", "max_quantity": 1},
    {"code": "INSURANCE", "name": "Trip cancellation insurance", "type": "INSURANCE", "price_amount": 3500, "price_currency": "EUR", "description": "Covers cancellation for medical/emergency reasons", "max_quantity": 1},
]

# ---------------------------------------------------------------------------
#  Route table (origin_code, destination_code) -> segment info
# ---------------------------------------------------------------------------

def _make_route_data(train_number, service_brand, operator, duration_min, amenities, bikes=False, dogs=False, co2=None):
    return {
        "train_number": train_number,
        "service_brand_code": service_brand,
        "operator_code": operator,
        "duration_minutes": duration_min,
        "amenities": amenities,
        "bicycles_allowed": bikes,
        "dogs_allowed": dogs,
        "co2_emission_kg": co2,
    }

ROUTES = {
    # Paris Gare du Nord (8775100) connections
    ("8775100", "8800004"): _make_route_data("9015", "EUROSTAR", "EUROSTAR", 160, ["WIFI", "DINING", "POWER"], False, True, 2.0),
    ("8775100", "8300088"): _make_route_data("9400", "EUROSTAR", "EUROSTAR", 90, ["WIFI", "POWER"], True, True, 1.2),
    ("8775100", "8303800"): _make_route_data("9400", "EUROSTAR", "EUROSTAR", 200, ["WIFI", "DINING", "POWER"], True, True, 2.0),
    
    # Paris Gare de Lyon (8778401) connections
    ("8778401", "8775800"): _make_route_data("6601", "TGV_INOUI", "SNCF", 120, ["WIFI", "DINING", "POWER"], True, True, 0.8),
    ("8778401", "8579127"): _make_route_data("9200", "TGV_INOUI", "SNCF", 420, ["WIFI", "DINING", "POWER"], False, True, 3.5),
    ("8778401", "7100130"): _make_route_data("9750", "TGV_INOUI", "SNCF", 390, ["WIFI", "DINING", "POWER"], False, True, 3.0),
    ("8778401", "8579372"): _make_route_data("9200", "TGV_INOUI", "SNCF", 660, ["WIFI", "DINING", "POWER"], False, True, 5.0),
    ("8778401", "8503000"): _make_route_data("9202", "TGV_INOUI", "SNCF", 240, ["WIFI", "DINING", "POWER"], True, True, 1.8),
    
    # Paris Gare de l'Est (8711300) connections
    ("8711300", "8000105"): _make_route_data("9550", "ICE", "DB", 220, ["WIFI", "DINING", "POWER"], True, True, 2.5),
    ("8711300", "8000261"): _make_route_data("9550", "ICE", "DB", 360, ["WIFI", "DINING", "POWER"], True, True, 4.0),
    
    # Paris Gare Montparnasse (8739310)
    ("8739310", "7170000"): _make_route_data("9700", "TGV_INOUI", "SNCF", 780, ["WIFI", "DINING", "POWER"], False, True, 6.0),
    ("8739310", "7100130"): _make_route_data("9750", "TGV_INOUI", "SNCF", 390, ["WIFI", "DINING", "POWER"], False, True, 3.0),
    
    # London St Pancras (8800004)
    ("8800004", "8775100"): _make_route_data("9010", "EUROSTAR", "EUROSTAR", 160, ["WIFI", "DINING", "POWER"], False, True, 2.0),
    ("8800004", "8300088"): _make_route_data("9010", "EUROSTAR", "EUROSTAR", 120, ["WIFI", "POWER"], False, True, 1.5),
    ("8800004", "8303800"): None,  # via Brussels
    ("8800004", "8778401"): None,  # via Paris Nord
    
    # Brussels (8300088)
    ("8300088", "8775100"): _make_route_data("9401", "EUROSTAR", "EUROSTAR", 90, ["WIFI", "POWER"], True, True, 1.2),
    ("8300088", "8800004"): _make_route_data("9011", "EUROSTAR", "EUROSTAR", 120, ["WIFI", "POWER"], False, True, 1.5),
    ("8300088", "8303800"): _make_route_data("9200", "IC", "NS", 120, ["WIFI", "POWER"], True, True, 1.5),
    ("8300088", "8000105"): _make_route_data("100", "ICE", "DB", 180, ["WIFI", "DINING", "POWER"], True, True, 2.0),
    
    # Amsterdam (8303800)
    ("8303800", "8302100"): _make_route_data("500", "IC", "NS", 40, ["WIFI", "POWER"], True, True, 0.5),
    ("8303800", "8011160"): _make_route_data("140", "ICE", "DB", 360, ["WIFI", "DINING", "POWER"], True, True, 4.0),
    ("8303800", "8300088"): _make_route_data("9201", "IC", "NS", 120, ["WIFI", "POWER"], True, True, 1.5),
    ("8303800", "8775100"): _make_route_data("9400", "EUROSTAR", "EUROSTAR", 200, ["WIFI", "DINING", "POWER"], True, True, 2.0),
    
    # Rotterdam (8302100)
    ("8302100", "8303800"): _make_route_data("501", "IC", "NS", 40, ["WIFI", "POWER"], True, True, 0.5),
    
    # Berlin Hbf (8011160)
    ("8011160", "8001071"): _make_route_data("ICE802", "ICE", "DB", 110, ["WIFI", "DINING", "POWER"], True, True, 1.5),
    ("8011160", "8000105"): _make_route_data("ICE792", "ICE", "DB", 240, ["WIFI", "DINING", "POWER"], True, True, 3.0),
    ("8011160", "8000261"): _make_route_data("ICE1005", "ICE", "DB", 280, ["WIFI", "DINING", "POWER"], True, True, 3.5),
    ("8011160", "8303800"): _make_route_data("ICE140", "ICE", "DB", 360, ["WIFI", "DINING", "POWER"], True, True, 4.0),
    ("8011160", "8300604"): _make_route_data("EC170", "EC", "DB", 300, ["WIFI", "DINING", "POWER"], True, True, 3.5),
    ("8011160", "7100000"): _make_route_data("S7", "IC", "DB", 10, ["POWER"], True, True, 0.1),
    
    # Hamburg (8001071)
    ("8001071", "8011160"): _make_route_data("ICE803", "ICE", "DB", 110, ["WIFI", "DINING", "POWER"], True, True, 1.5),
    ("8001071", "8000105"): _make_route_data("ICE1525", "ICE", "DB", 200, ["WIFI", "DINING", "POWER"], True, True, 2.5),
    ("8001071", "8000261"): _make_route_data("ICE908", "ICE", "DB", 360, ["WIFI", "DINING", "POWER"], True, True, 4.0),
    ("8001071", "8300604"): _make_route_data("NJ490", "NIGHTJET", "OBB", 600, ["POWER", "DINING"], False, False, 5.0),
    
    # Frankfurt (8000105)
    ("8000105", "8000261"): _make_route_data("ICE521", "ICE", "DB", 220, ["WIFI", "DINING", "POWER"], True, True, 2.5),
    ("8000105", "8300604"): _make_route_data("ICE123", "ICE", "DB", 360, ["WIFI", "DINING", "POWER"], True, True, 4.0),
    ("8000105", "8011160"): _make_route_data("ICE793", "ICE", "DB", 240, ["WIFI", "DINING", "POWER"], True, True, 3.0),
    ("8000105", "8001071"): _make_route_data("ICE1520", "ICE", "DB", 200, ["WIFI", "DINING", "POWER"], True, True, 2.5),
    ("8000105", "8711300"): _make_route_data("ICE9555", "ICE", "DB", 220, ["WIFI", "DINING", "POWER"], True, True, 2.5),
    ("8000105", "8300088"): _make_route_data("ICE100", "ICE", "DB", 180, ["WIFI", "DINING", "POWER"], True, True, 2.0),
    
    # Munich (8000261)
    ("8000261", "8300604"): _make_route_data("RJ62", "IC", "OBB", 240, ["WIFI", "DINING", "POWER"], True, True, 2.5),
    ("8000261", "8503000"): _make_route_data("IC8", "IC", "SBB", 240, ["WIFI", "DINING", "POWER"], True, True, 2.0),
    ("8000261", "8011160"): _make_route_data("ICE1006", "ICE", "DB", 280, ["WIFI", "DINING", "POWER"], True, True, 3.5),
    ("8000261", "8001071"): _make_route_data("ICE908", "ICE", "DB", 360, ["WIFI", "DINING", "POWER"], True, True, 4.0),
    ("8000261", "8000105"): _make_route_data("ICE520", "ICE", "DB", 220, ["WIFI", "DINING", "POWER"], True, True, 2.5),
    
    # Vienna (8300604)
    ("8300604", "8503000"): _make_route_data("EC170", "EC", "OBB", 480, ["WIFI", "DINING", "POWER"], True, True, 4.5),
    ("8300604", "8000261"): _make_route_data("RJ63", "IC", "OBB", 240, ["WIFI", "DINING", "POWER"], True, True, 2.5),
    ("8300604", "8001071"): _make_route_data("NJ491", "NIGHTJET", "OBB", 600, ["POWER", "DINING"], False, False, 5.0),
    ("8300604", "8011160"): _make_route_data("EC171", "EC", "DB", 300, ["WIFI", "DINING", "POWER"], True, True, 3.5),
    
    # Milan (8579127)
    ("8579127", "8579372"): _make_route_data("FR9500", "FRECCIAROSSA", "TRENITALIA", 180, ["WIFI", "DINING", "POWER"], True, True, 2.0),
    ("8579127", "8503000"): _make_route_data("EC150", "EC", "SBB", 200, ["WIFI", "DINING", "POWER"], True, True, 1.8),
    ("8579127", "8778401"): _make_route_data("TGV9200", "TGV_INOUI", "SNCF", 420, ["WIFI", "DINING", "POWER"], False, True, 3.5),
    ("8579127", "8300604"): _make_route_data("NJ40466", "NIGHTJET", "OBB", 480, ["POWER", "DINING"], False, False, 4.0),
    
    # Rome (8579372)
    ("8579372", "8579127"): _make_route_data("FR9501", "FRECCIAROSSA", "TRENITALIA", 180, ["WIFI", "DINING", "POWER"], True, True, 2.0),
    
    # Madrid (7170000)
    ("7170000", "7100130"): _make_route_data("AVE3125", "AVE", "RENFE", 150, ["WIFI", "DINING", "POWER"], False, True, 1.5),
    ("7170000", "8739310"): _make_route_data("TGV9700", "TGV_INOUI", "SNCF", 780, ["WIFI", "DINING", "POWER"], False, True, 6.0),
    
    # Barcelona (7100130)
    ("7100130", "7170000"): _make_route_data("AVE3120", "AVE", "RENFE", 150, ["WIFI", "DINING", "POWER"], False, True, 1.5),
    ("7100130", "8778401"): _make_route_data("TGV9750", "TGV_INOUI", "SNCF", 390, ["WIFI", "DINING", "POWER"], False, True, 3.0),
    
    # Lyon (8775800)
    ("8775800", "8778401"): _make_route_data("TGV6600", "TGV_INOUI", "SNCF", 120, ["WIFI", "DINING", "POWER"], True, True, 0.8),
    
    # Zurich (8503000)
    ("8503000", "8579127"): _make_route_data("EC151", "EC", "SBB", 200, ["WIFI", "DINING", "POWER"], True, True, 1.8),
    ("8503000", "8000261"): _make_route_data("IC9", "IC", "SBB", 240, ["WIFI", "DINING", "POWER"], True, True, 2.0),
    ("8503000", "8300604"): _make_route_data("EC171", "EC", "OBB", 480, ["WIFI", "DINING", "POWER"], True, True, 4.5),
    
    # Berlin Ostbahnhof (7100000)
    ("7100000", "8011160"): _make_route_data("S7", "IC", "DB", 10, ["POWER"], True, True, 0.1),
}

# ---------------------------------------------------------------------------
#  Pydantic Models
# ---------------------------------------------------------------------------

class Station(BaseModel):
    """A railway station or city-level location."""
    code: str = Field(..., pattern=r"^\d{7}$", description="UIC station code (7-digit string, unique)")
    name: str = Field(..., min_length=1, max_length=100, description="Human-readable station name")
    city_name: str = Field(..., min_length=1, max_length=60, description="City name")
    country_code: str = Field(..., pattern=r"^[A-Z]{2}$", description="ISO 3166-1 alpha-2 country code")
    is_city: bool = Field(default=False, description="Whether this is a city-level location")
    timezone: str = Field(..., description="IANA timezone ID")
    latitude: float = Field(..., ge=-90, le=90, description="Geographic latitude")
    longitude: float = Field(..., ge=-180, le=180, description="Geographic longitude")
    address: Optional[str] = Field(default=None, max_length=200, description="Street address")
    eva_number: Optional[str] = Field(default=None, pattern=r"^\d{7}$", description="DB EVA number")
    sncf_code: Optional[str] = Field(default=None, pattern=r"^\d{8}$", description="SNCF code with checksum")

class Operator(BaseModel):
    """A train operating company."""
    code: str = Field(..., min_length=2, max_length=10, description="Operator identifier (unique)")
    name: str = Field(..., min_length=1, max_length=100, description="Full operating company name")
    country_code: str = Field(..., pattern=r"^[A-Z]{2}$", description="ISO 3166-1 alpha-2 home country code")
    gds_code: Optional[str] = Field(default=None, min_length=2, max_length=2, description="Sabre IATA vendor code")

class ServiceBrand(BaseModel):
    """Specific train service brand under an operator."""
    code: str = Field(..., min_length=1, max_length=20, description="Service brand code")
    name: str = Field(..., min_length=1, max_length=100, description="Brand name")
    operator_code: str = Field(..., description="References Operator.code")

class RailSegment(BaseModel):
    """A single train between two stops — the atomic unit of travel."""
    id: str = Field(..., description="UUID. Unique segment identifier.")
    train_number: str = Field(..., min_length=1, max_length=10, description="Train number")
    service_brand_code: str = Field(..., description="References ServiceBrand.code")
    operator_code: str = Field(..., description="References Operator.code")
    origin_station_code: str = Field(..., pattern=r"^\d{7}$", description="References Station.code")
    destination_station_code: str = Field(..., pattern=r"^\d{7}$", description="References Station.code")
    departure_datetime: str = Field(..., description="ISO 8601 datetime in local time at origin station")
    arrival_datetime: str = Field(..., description="ISO 8601 datetime in local time at destination station")
    duration_minutes: int = Field(..., gt=0, description="Journey duration in minutes")
    co2_emission_kg: Optional[float] = Field(default=None, gt=0, description="CO₂ emission in kg")
    amenities: List[str] = Field(default=[], description="Onboard amenity codes")
    bicycles_allowed: bool = Field(default=False, description="Whether bicycles can be carried")
    dogs_allowed: bool = Field(default=False, description="Whether dogs/pets are allowed")

class RailJourney(BaseModel):
    """A complete trip from origin to destination, composed of one or more segments."""
    id: str = Field(..., description="UUID. Unique journey identifier.")
    status: str = Field(..., description="One of 'LOADING', 'SUCCESS', 'ERROR'")
    origin_station_code: str = Field(..., pattern=r"^\d{7}$", description="Origin station code")
    destination_station_code: str = Field(..., pattern=r"^\d{7}$", description="Destination station code")
    departure_datetime: str = Field(..., description="ISO 8601 datetime of first segment's departure")
    arrival_datetime: str = Field(..., description="ISO 8601 datetime of last segment's arrival")
    total_duration_minutes: int = Field(..., gt=0, description="Total journey time including transfers")
    transfers_count: int = Field(default=0, ge=0, le=5, description="Number of train changes")
    segments: List[RailSegment] = Field(..., min_length=1, description="Ordered list of segments")
    journey_type: str = Field(default="SMART", description="One of 'SMART', 'NON_STOP', 'BLUEPRINT'")

class FareType(BaseModel):
    """A specific fare category offered by an operator."""
    code: str = Field(..., min_length=1, max_length=30, description="Operator-specific fare code")
    name: str = Field(..., min_length=1, max_length=100, description="Display name")
    operator_code: str = Field(..., description="References Operator.code")
    service_class: str = Field(..., description="Travel class: 'FIRST', 'SECOND', 'BUSINESS'")
    comfort_class: Optional[str] = Field(default=None, description="Operator-specific comfort level")
    is_refundable: bool = Field(..., description="Whether full refund is possible")
    is_exchangeable: bool = Field(..., description="Whether exchange is possible")
    refund_penalty_percent: float = Field(..., ge=0, le=100, description="Percentage penalty for refund")
    exchange_penalty_percent: float = Field(..., ge=0, le=100, description="Percentage penalty for exchange")
    max_exchanges: int = Field(..., ge=0, le=999, description="Number of exchanges allowed (0 = none, 999 = unlimited)")
    instant_cancel_minutes: int = Field(default=0, ge=0, le=180, description="Minutes after purchase for no-fee cancellation (0 = none)")

class DiscountCard(BaseModel):
    """A discount card that a passenger can apply to receive reduced fares."""
    code: str = Field(..., min_length=1, max_length=20, description="Card code (unique)")
    name: str = Field(..., min_length=1, max_length=100, description="Display name")
    operator_code: Optional[str] = Field(default=None, description="References Operator.code. Null = multi-operator")
    discount_percent: float = Field(..., ge=0, le=100, description="Typical discount percentage")
    min_age: Optional[int] = Field(default=None, ge=0, le=120, description="Minimum age for eligibility")
    max_age: Optional[int] = Field(default=None, ge=0, le=120, description="Maximum age for eligibility")
    country_code: Optional[str] = Field(default=None, pattern=r"^[A-Z]{2}$", description="Country of issuance")

class Accommodation(BaseModel):
    """Describes the type of seating or sleeping accommodation available on a segment."""
    type: str = Field(..., description="Accommodation category")
    description: Optional[str] = Field(default=None, max_length=200, description="Human-readable description")
    max_occupancy: int = Field(..., ge=1, le=6, description="Maximum passengers per compartment")
    has_washbasin: bool = Field(default=False, description="Whether compartment has a private washbasin")
    has_shower: bool = Field(default=False, description="Whether compartment has a private shower")
    bed_linen_included: bool = Field(default=True, description="Whether bed linen and towel are provided")
    is_private: bool = Field(default=False, description="Whether this is a private (not shared) compartment")

class Offer(BaseModel):
    """A priced, bookable fare for a specific segment or set of segments."""
    id: str = Field(..., description="UUID. Unique offer identifier.")
    segment_ids: List[str] = Field(..., description="References RailSegment.id")
    fare_type_code: str = Field(..., description="References FareType.code")
    accommodation_type: Optional[str] = Field(default=None, description="References Accommodation.type")
    price_amount: int = Field(..., gt=0, description="Price in cents (e.g., 5000 = €50.00)")
    price_currency: str = Field(default="EUR", description="ISO 4217 currency code")
    is_reservation_required: bool = Field(default=False, description="Whether seat/berth reservation is mandatory")
    reservation_price: int = Field(default=0, ge=0, description="Reservation fee in cents")
    refund_policy: str = Field(..., description="Human-readable refund/exchange conditions")
    flexibility_level: int = Field(default=1, ge=1, le=5, description="Flexibility score (1-5)")
    available_quantity: int = Field(..., ge=0, description="Number of bookable seats at this fare")
    is_expired: bool = Field(default=False, description="Whether the offer has passed its validity window")
    expires_at: str = Field(..., description="ISO 8601 datetime, expiration timestamp")
    created_at: str = Field(..., description="ISO 8601 datetime, when the offer was generated")

class Ancillary(BaseModel):
    """An optional add-on service that can be purchased alongside a ticket."""
    code: str = Field(..., min_length=1, max_length=20, description="Ancillary code")
    name: str = Field(..., min_length=1, max_length=100, description="Display name")
    type: str = Field(..., description="Category")
    price_amount: int = Field(..., ge=0, description="Price in cents")
    price_currency: str = Field(default="EUR", description="ISO 4217 currency code")
    description: Optional[str] = Field(default=None, max_length=300, description="Description of the service")
    max_quantity: int = Field(default=1, ge=1, le=10, description="Max units purchasable per passenger")

class Passenger(BaseModel):
    """A traveler on a booking, with personal details required for ticketing."""
    id: str = Field(..., description="UUID. Unique passenger identifier.")
    type: str = Field(..., description="Passenger category: 'ADULT', 'CHILD', 'INFANT', 'YOUTH', 'SENIOR'")
    title: Optional[str] = Field(default=None, pattern=r"^(MR|MS|MRS|MISS|DR)$", description="Honorific title")
    first_name: str = Field(..., min_length=1, max_length=50, description="Given name (uppercase)")
    last_name: str = Field(..., min_length=1, max_length=50, description="Surname (uppercase)")
    date_of_birth: Optional[str] = Field(default=None, description="ISO 8601 date of birth")
    nationality: Optional[str] = Field(default=None, pattern=r"^[A-Z]{2}$", description="ISO 3166-1 alpha-2 nationality code")
    country_residence: Optional[str] = Field(default=None, pattern=r"^[A-Z]{2}$", description="ISO 3166-1 alpha-2 country of residence")
    email: Optional[str] = Field(default=None, max_length=100, description="Contact email")
    phone: Optional[str] = Field(default=None, max_length=30, description="Contact phone")
    passport_number: Optional[str] = Field(default=None, max_length=20, description="Passport/ID number")
    discount_card_code: Optional[str] = Field(default=None, description="References DiscountCard.code")
    discount_card_number: Optional[str] = Field(default=None, max_length=30, description="Card/membership number")
    is_contact_person: bool = Field(default=False, description="Whether this passenger is the booking contact")

class Booking(BaseModel):
    """A temporary hold on selected offers before payment and confirmation."""
    id: str = Field(..., description="UUID. Unique booking identifier.")
    status: str = Field(default="PENDING", description="One of 'PENDING', 'CONFIRMED', 'EXPIRED', 'CANCELLED'")
    offer_ids: List[str] = Field(..., min_length=1, max_length=9, description="References Offer.id (1-9)")
    passengers: List[Passenger] = Field(..., min_length=1, max_length=9, description="Travelers on this booking")
    total_price_amount: int = Field(..., ge=0, description="Total price in cents")
    total_price_currency: str = Field(default="EUR", description="ISO 4217 currency")
    ticketing_fee_amount: int = Field(default=0, ge=0, description="Service/ticketing fee in cents")
    terms_and_conditions: List[str] = Field(default=[], description="T&C lines from operator(s)")
    created_at: str = Field(..., description="ISO 8601 datetime")
    expires_at: str = Field(..., description="ISO 8601 datetime, expiration timestamp")

class Ticket(BaseModel):
    """A digital travel document issued for a passenger on a segment."""
    id: str = Field(..., description="UUID. Unique ticket identifier.")
    order_id: str = Field(..., description="References Order.id")
    passenger_id: str = Field(..., description="References Passenger.id")
    segment_ids: List[str] = Field(..., description="References RailSegment.id")
    type: str = Field(..., description="Ticket format")
    download_url: Optional[str] = Field(default=None, description="URL to download PDF ticket")
    qr_data: Optional[str] = Field(default=None, description="QR code payload for conductor scanning")
    collection_code: Optional[str] = Field(default=None, min_length=6, max_length=20, description="Code to collect ticket at station kiosk")
    issued_at: str = Field(..., description="ISO 8601 datetime")

class Order(BaseModel):
    """A confirmed purchase with issued tickets."""
    id: str = Field(..., description="UUID. Unique order identifier.")
    booking_id: str = Field(..., description="References Booking.id")
    status: str = Field(default="PREBOOKED", description="One of 'PREBOOKED', 'TICKETED', 'PARTIALLY_REFUNDED', 'REFUNDED', 'CANCELLED'")
    reference: str = Field(..., min_length=6, max_length=20, description="Customer-facing booking reference")
    total_price_amount: int = Field(..., ge=0, description="Final charged amount in cents")
    total_price_currency: str = Field(default="EUR", description="ISO 4217 currency")
    tickets: List[Ticket] = Field(default=[], description="Issued ticket documents")
    passengers: List[Passenger] = Field(..., description="Final passenger details")
    created_at: str = Field(..., description="ISO 8601 datetime")
    finalized_at: Optional[str] = Field(default=None, description="ISO 8601 datetime when tickets were issued")

class RailPassProduct(BaseModel):
    """A Eurail/Interrail-style rail pass product."""
    model_config = {"populate_by_name": True}

    id: str = Field(..., description="UUID. Unique pass product identifier.")
    type: str = Field(..., description="Pass scope: 'GLOBAL' or 'ONE_COUNTRY'")
    name: str = Field(..., min_length=1, max_length=100, description="Product name")
    class_: str = Field(alias="class", min_length=1, description="Travel class: 'FIRST' or 'SECOND'")
    country_code: Optional[str] = Field(default=None, pattern=r"^[A-Z]{2}$", description="ISO 3166-1 alpha-2")
    travel_day_count: Optional[int] = Field(default=None, ge=1, le=15, description="Number of travel days")
    validity_days: int = Field(..., ge=15, le=92, description="Days the pass is valid from activation")
    price_amount: int = Field(..., gt=0, description="Price in cents")
    price_currency: str = Field(default="EUR", description="ISO 4217 currency")
    is_refundable: bool = Field(default=True, description="Whether pass can be refunded if unused")
    youth_discount_percent: float = Field(default=0, ge=0, le=30, description="Discount for youth passengers")
    senior_discount_percent: float = Field(default=0, ge=0, le=30, description="Discount for senior passengers")
    child_free: bool = Field(default=True, description="Whether children under 12 travel free")

# ---------------------------------------------------------------------------
#  Main Model
# ---------------------------------------------------------------------------

class TrainBookingScenario(BaseModel):
    """Top-level scenario model holding the complete train booking system state."""
    current_time: str = Field(default="2024-01-01T00:00:00Z", description="Current time as ISO-8601 string")
    id_counter: int = Field(default=0, ge=0, description="Counter for deterministic ID generation")

    # Reference data
    stations: Dict[str, Station] = Field(default={}, description="Stations keyed by UIC code")
    operators: Dict[str, Operator] = Field(default={}, description="Operators keyed by code")
    service_brands: Dict[str, ServiceBrand] = Field(default={}, description="Service brands keyed by code")
    fare_types: Dict[str, FareType] = Field(default={}, description="Fare types keyed by code")
    discount_cards: Dict[str, DiscountCard] = Field(default={}, description="Discount cards keyed by code")
    accommodations: Dict[str, Accommodation] = Field(default={}, description="Accommodations keyed by type")
    ancillaries: Dict[str, Ancillary] = Field(default={}, description="Ancillaries keyed by code")
    rail_pass_products: Dict[str, RailPassProduct] = Field(default={}, description="Rail pass products keyed by id")

    # Runtime data
    journeys: Dict[str, RailJourney] = Field(default={}, description="Journeys keyed by id")
    offers: Dict[str, Offer] = Field(default={}, description="Offers keyed by id")
    bookings: Dict[str, Booking] = Field(default={}, description="Bookings keyed by id")
    orders: Dict[str, Order] = Field(default={}, description="Orders keyed by id")
    tickets: Dict[str, Ticket] = Field(default={}, description="Tickets keyed by id")

    # Exchange tracking
    exchange_counts: Dict[str, int] = Field(default={}, description="Order ID -> exchange count")

    # Seat maps: "{offer_id}:{segment_id}" -> dict with coaches, compartments, seats
    seat_maps: Dict[str, dict] = Field(default={}, description="Seat maps keyed by 'offer_id:segment_id'")

    # Seat assignments: "{booking_id}:{segment_id}:{passenger_id}" -> seat info
    seat_assignments: Dict[str, dict] = Field(default={}, description="Seat assignments keyed by 'booking_id:segment_id:passenger_id'")

    # Ancillary assignments: "{booking_id}:{passenger_id}:{ancillary_code}" -> quantity
    ancillary_assignments: Dict[str, int] = Field(default={}, description="Ancillary assignments keyed by 'booking_id:passenger_id:code'")

    # Order offer consumption: order_id -> list of offer_ids consumed
    order_offers: Dict[str, List[str]] = Field(default={}, description="Offers consumed per order")

    class Config:
        populate_by_name = True

    def model_post_init(self, __context):
        """Populate reference data if not already set."""
        if not self.stations:
            for s in STATIONS_DATA:
                self.stations[s["code"]] = Station(**s)
        if not self.operators:
            for o in OPERATORS_DATA:
                self.operators[o["code"]] = Operator(**o)
        if not self.service_brands:
            for sb in SERVICE_BRANDS_DATA:
                self.service_brands[sb["code"]] = ServiceBrand(**sb)
        if not self.fare_types:
            for ft in FARE_TYPES_DATA:
                self.fare_types[ft["code"]] = FareType(**ft)
        if not self.discount_cards:
            for dc in DISCOUNT_CARDS_DATA:
                self.discount_cards[dc["code"]] = DiscountCard(**dc)
        if not self.accommodations:
            for a in ACCOMMODATIONS_DATA:
                self.accommodations[a["type"]] = Accommodation(**a)
        if not self.ancillaries:
            for a in ANCILLARIES_DATA:
                self.ancillaries[a["code"]] = Ancillary(**a)
        if not self.rail_pass_products:
            for rp in RAIL_PASS_PRODUCTS_DATA:
                self.rail_pass_products[rp["id"]] = RailPassProduct(**rp)


DATABASE_SCHEMA = [
    Station, Operator, ServiceBrand, RailSegment, RailJourney,
    FareType, DiscountCard, Accommodation, Offer, Ancillary,
    Passenger, Booking, Ticket, Order, RailPassProduct,
    TrainBookingScenario,
]


# ---------------------------------------------------------------------------
#  Environment Class
# ---------------------------------------------------------------------------

class TrainBooking:
    """European rail ticket booking system."""

    def __init__(self, config: dict):
        self.config = TrainBookingScenario(**config)
        # Pre-populate reference data if config was empty
        # model_post_init handles default populations

    # ------------------------------------------------------------------ #
    #  Helpers
    # ------------------------------------------------------------------ #

    def _next_id(self, prefix: str) -> str:
        self.config.id_counter += 1
        return _next_id(prefix, self.config.id_counter)

    def _now(self) -> str:
        return self.config.current_time

    def _increment_time(self, minutes: int = 1):
        self.config.current_time = _time_add_minutes(self.config.current_time, minutes)

    def _get_offer_base_price(self, segment: RailSegment, fare_type: FareType, passengers_count: int = 1) -> int:
        """Calculate a deterministic base price for a segment with a given fare type."""
        # Per-minute rates by operator (cents/min)
        rates = {
            "SNCF": 25,
            "DB": 20,
            "EUROSTAR": 40,
            "TRENITALIA": 22,
            "RENFE": 18,
            "OBB": 20,
            "SBB": 30,
            "NS": 15,
        }
        rate = rates.get(segment.operator_code, 20)
        duration = segment.duration_minutes
        base = duration * rate

        # First class multiplier
        if fare_type.service_class in ("FIRST", "BUSINESS"):
            base = int(base * 1.5)

        # Apply discount for non-flexible fares (simplified)
        if not fare_type.is_refundable and not fare_type.is_exchangeable:
            base = int(base * 0.7)

        return max(base, 500)  # minimum €5

    def _get_fare_types_for_operator(self, operator_code: str) -> List[FareType]:
        """Get available fare types for an operator."""
        result = []
        for ft in self.config.fare_types.values():
            if ft.operator_code == operator_code or ft.operator_code == "FLEXIBLE":
                result.append(ft)
        # Also include FLEXIBLE fare for any operator
        return sorted(result, key=lambda x: (x.service_class, x.is_refundable))

    def _get_discount_for_passenger(self, passenger_info: dict, operator_code: str) -> Tuple[Optional[DiscountCard], float]:
        """Get applicable discount for a passenger on an operator's segment.
        Returns (card, discount_percent) or (None, 0.0).
        """
        card_code = passenger_info.get("discount_card_code")
        if not card_code:
            return None, 0.0

        card = self.config.discount_cards.get(card_code)
        if not card:
            return None, 0.0

        # Check age eligibility
        age = passenger_info.get("age")
        if age is not None:
            if card.min_age is not None and age < card.min_age:
                return None, 0.0
            if card.max_age is not None and age > card.max_age:
                return None, 0.0

        # Check operator applicability
        if card.operator_code is not None and card.operator_code != operator_code:
            return None, 0.0

        return card, card.discount_percent

    def _apply_discount_to_price(self, base_price: int, discount_percent: float) -> int:
        """Apply a percentage discount to a price in cents."""
        if discount_percent <= 0:
            return base_price
        discount = int(base_price * discount_percent / 100.0)
        return base_price - discount

    def _compute_route(self, origin: str, destination: str, via_stations: List[str] = None,
                       max_transfers: int = 3, bicycles: bool = False, dogs: bool = False,
                       departure_dt: str = None) -> List[RailSegment]:
        """Find a route from origin to destination.
        Returns a list of RailSegments (empty if no route found).
        """
        if via_stations:
            stations_chain = [origin] + via_stations + [destination]
        else:
            stations_chain = [origin, destination]

        if departure_dt is None:
            departure_dt = self._now()

        segments = []
        current_dep = departure_dt

        for i in range(len(stations_chain) - 1):
            o = stations_chain[i]
            d = stations_chain[i + 1]
            route = ROUTES.get((o, d))
            if route is None:
                # Try reverse
                route = ROUTES.get((d, o))
                if route is None:
                    return []  # no route for this segment

            segment = self._make_segment(o, d, route, departure_dt=current_dep)

            # For the next segment, departure is this segment's arrival + min connection time
            if i < len(stations_chain) - 2:
                arr_dt = segment.arrival_datetime
                # Determine minimum connection time
                next_o = stations_chain[i + 1]
                if segments and segments[-1].destination_station_code == next_o:
                    min_connect = 10  # same station
                else:
                    # Check if same city
                    origin_station = self.config.stations.get(next_o)
                    dest_station = self.config.stations.get(d)
                    min_connect = 30  # different station or same city
                    # Same station check
                    if d == next_o:
                        min_connect = 10
                    elif (origin_station and dest_station and
                          origin_station.city_name == dest_station.city_name):
                        min_connect = 30  # cross-station same city

                current_dep = _time_add_minutes(arr_dt, min_connect)

            segments.append(segment)

        # Check max transfers
        if len(segments) - 1 > max_transfers:
            return []

        # Filter by bicycles and dogs
        if bicycles:
            for seg in segments:
                if not seg.bicycles_allowed:
                    return []
        if dogs:
            for seg in segments:
                if not seg.dogs_allowed:
                    return []

        return segments

    def _make_segment(self, origin: str, destination: str, route_data: dict,
                       departure_dt: str = None) -> RailSegment:
        """Create a RailSegment from route data with a given departure datetime."""
        seg_id = self._next_id("SEG")
        if departure_dt is None:
            departure_dt = self._now()
        arr_dt = _time_add_minutes(departure_dt, route_data["duration_minutes"])

        return RailSegment(
            id=seg_id,
            train_number=route_data["train_number"],
            service_brand_code=route_data["service_brand_code"],
            operator_code=route_data["operator_code"],
            origin_station_code=origin,
            destination_station_code=destination,
            departure_datetime=departure_dt,
            arrival_datetime=arr_dt,
            duration_minutes=route_data["duration_minutes"],
            co2_emission_kg=route_data.get("co2_emission_kg"),
            amenities=list(route_data.get("amenities", [])),
            bicycles_allowed=route_data.get("bicycles_allowed", False),
            dogs_allowed=route_data.get("dogs_allowed", False),
        )

    def _minutes_between(self, t1: str, t2: str) -> int:
        """Get minutes between two ISO datetime strings."""
        import datetime
        dt1 = datetime.datetime.strptime(t1, "%Y-%m-%dT%H:%M:%SZ")
        dt2 = datetime.datetime.strptime(t2, "%Y-%m-%dT%H:%M:%SZ")
        diff = (dt2 - dt1).total_seconds() / 60.0
        return max(0, int(diff))

    def _get_booking_seat_assignments(self, booking_id: str) -> Dict[str, dict]:
        """Get all seat assignments for a booking."""
        result = {}
        prefix = f"{booking_id}:"
        for key, value in self.config.seat_assignments.items():
            if key.startswith(prefix):
                result[key] = value
        return result

    def _generate_seat_map(self, offer: Offer, segment: RailSegment) -> dict:
        """Generate a deterministic seat map for an offer/segment."""
        # Determine coach layout based on accommodation type
        acc_type = offer.accommodation_type or "SEAT"
        # Create a seat map
        coaches = []
        if acc_type in ("SEAT", "RECLINING"):
            num_coaches = 4
            for c in range(num_coaches):
                coach_letter = chr(65 + c)  # A, B, C, D
                seats = []
                for row in range(1, 21):  # 20 rows
                    for pos in ["W", "A"]:  # Window, Aisle
                        seat_num = f"{row}{pos}"
                        seats.append({
                            "seat_number": seat_num,
                            "coach": coach_letter,
                            "position": "window" if pos == "W" else "aisle",
                            "status": "available",
                            "passenger_id": None,
                        })
                coaches.append({
                    "coach": coach_letter,
                    "type": "seat",
                    "seats": seats,
                    "quiet_zone": c == 0,
                    "family_zone": c == 3,
                })
        elif acc_type in ("COUCHETTE_6", "COUCHETTE_4"):
            # Night train couchette
            num_compartments = 4
            max_occ = 6 if acc_type == "COUCHETTE_6" else 4
            for c in range(num_compartments):
                coach_letter = chr(65 + c)
                berths = []
                # Non-consecutive numbering: compartment 1 -> berths 11-16
                base = (c + 1) * 10 + 1
                for b in range(max_occ):
                    berth_num = base + b
                    acc_type_str = "couchette"
                    berths.append({
                        "berth_number": berth_num,
                        "coach": coach_letter,
                        "type": acc_type_str,
                        "status": "available",
                        "passenger_id": None,
                    })
                coaches.append({
                    "coach": coach_letter,
                    "type": "couchette",
                    "max_occupancy": max_occ,
                    "berths": berths,
                    "gender": "mixed",
                })
        elif acc_type in ("SLEEPER_3", "SLEEPER_2", "SLEEPER_1", "DELUXE_SLEEPER"):
            # Sleeper
            max_occ = {"SLEEPER_3": 3, "SLEEPER_2": 2, "SLEEPER_1": 1, "DELUXE_SLEEPER": 2}[acc_type]
            num_coaches = 2
            for c in range(num_coaches):
                coach_letter = chr(65 + c)
                compartments = []
                for comp in range(1, 5):  # 4 compartments per coach
                    berths = []
                    base = comp * 10 + 1
                    for b in range(max_occ):
                        berth_num = base + b * 4  # Non-consecutive: 11, 15 for 2-berth
                        berths.append({
                            "berth_number": berth_num,
                            "coach": coach_letter,
                            "compartment": comp,
                            "type": "sleeper",
                            "status": "available",
                            "passenger_id": None,
                        })
                    compartments.append({
                        "compartment": comp,
                        "type": "sleeper",
                        "max_occupancy": max_occ,
                        "has_washbasin": True,
                        "has_shower": acc_type == "DELUXE_SLEEPER",
                        "is_private": max_occ <= 2,
                        "berths": berths,
                        "gender": "mixed",
                    })
                coaches.append({
                    "coach": coach_letter,
                    "type": "sleeper",
                    "compartments": compartments,
                })

        return {"coaches": coaches, "accommodation_type": acc_type}

    def _get_required_passenger_fields(self, operator_codes: List[str]) -> List[str]:
        """Get required passenger fields based on operators involved."""
        required = ["first_name", "last_name", "type"]
        if "EUROSTAR" in operator_codes:
            required.append("passport_number")
        return sorted(set(required))

    def _get_passenger_age(self, p: Passenger) -> Optional[int]:
        """Get passenger age from birth date."""
        if p.date_of_birth:
            import datetime
            dob = datetime.datetime.strptime(p.date_of_birth, "%Y-%m-%d").date()
            now = datetime.datetime.strptime(self._now()[:10], "%Y-%m-%d").date()
            age = now.year - dob.year - ((now.month, now.day) < (dob.month, dob.day))
            return age
        # Infer from type
        type_ages = {"INFANT": 2, "CHILD": 7, "YOUTH": 20, "ADULT": 35, "SENIOR": 65}
        return type_ages.get(p.type, 30)

    # ------------------------------------------------------------------ #
    #  Tools
    # ------------------------------------------------------------------ #

    @tool
    def search_stations(self, query: str = None, country_code: str = None,
                        latitude: float = None, longitude: float = None,
                        max_results: int = 20) -> dict:
        """Search for stations by name, city, country, or coordinates.

        Args:
            query: Search by name or address (e.g., 'Paris', 'Berlin Hbf')
            country_code: Filter by ISO country code (e.g., 'FR', 'DE')
            latitude: Search near this latitude (requires longitude)
            longitude: Search near this longitude (requires latitude)
            max_results: Max results (1-100)

        Returns:
            Dictionary with a 'stations' key containing a list of station dicts.
        """
        if max_results < 1:
            max_results = 1
        if max_results > 100:
            max_results = 100

        # Validate coordinate pair
        if (latitude is not None and longitude is None) or (longitude is not None and latitude is None):
            return {"error": "INVALID_PARAMETER", "message": "Both latitude and longitude must be provided together"}

        stations = list(self.config.stations.values())

        # Filter by country
        if country_code:
            stations = [s for s in stations if s.country_code.upper() == country_code.upper()]

        # Filter by query
        if query:
            q = query.lower()
            stations = [s for s in stations if q in s.name.lower() or q in s.city_name.lower() or q in s.code]

        # Sort by relevance
        if latitude is not None and longitude is not None:
            # Sort by proximity
            def _distance(s):
                import math
                lat_diff = s.latitude - latitude
                lng_diff = s.longitude - longitude
                return math.sqrt(lat_diff ** 2 + lng_diff ** 2)
            stations.sort(key=_distance)
        elif query:
            # Sort by exact match first, then name match
            def _relevance(s):
                q = query.lower()
                score = 0
                if s.name.lower() == q:
                    score -= 10
                elif s.name.lower().startswith(q):
                    score -= 5
                if s.city_name.lower() == q:
                    score -= 3
                return score
            stations.sort(key=_relevance)
        else:
            # Default sort by name
            stations.sort(key=lambda s: s.name)

        stations = stations[:max_results]

        return {"stations": [s.model_dump() for s in stations]}

    @tool
    def search_journeys(self, origin_station_code: str, destination_station_code: str,
                        departure_date: str, departure_time: str = None,
                        passengers: list = None, journey_type: str = "SMART",
                        via_station_codes: list = None, max_transfers: int = 3,
                        bicycles: bool = False, dogs: bool = False,
                        currency: str = "EUR", max_results: int = 10) -> dict:
        """Search for train journeys between two locations.

        Args:
            origin_station_code: Departure station code (7-digit UIC)
            destination_station_code: Arrival station code
            departure_date: ISO 8601 date (YYYY-MM-DD)
            departure_time: Preferred departure time (HH:MM); null = anytime
            passengers: List of passenger dicts with 'type' field
            journey_type: SMART, NON_STOP, or BLUEPRINT
            via_station_codes: Stopover station codes
            max_transfers: Maximum train changes (0-5)
            bicycles: Filter to journeys allowing bicycles
            dogs: Filter to journeys allowing dogs
            currency: ISO 4217 currency
            max_results: Max journeys returned (1-50)

        Returns:
            Dictionary with 'journeys' key containing list of journey dicts, or 'error' key.
        """
        # Validate max_results
        if max_results < 1:
            max_results = 1
        if max_results > 50:
            max_results = 50

        # Cap max_transfers at 5
        max_transfers = min(max_transfers, 5)

        # Validate stations
        origin = self.config.stations.get(origin_station_code)
        dest = self.config.stations.get(destination_station_code)
        if origin is None or dest is None:
            return {"error": "UNKNOWN_STATION", "message": f"Station not found: {origin_station_code if origin is None else destination_station_code}"}

        # Validate passengers
        if passengers is None:
            passengers = [{"type": "ADULT"}]
        if len(passengers) < 1 or len(passengers) > 9:
            return {"error": "INVALID_PASSENGER_COUNT", "message": "Passenger count must be between 1 and 9"}

        # Validate date (not beyond 12 months)
        import datetime
        try:
            dep_date = datetime.datetime.strptime(departure_date, "%Y-%m-%d").date()
        except ValueError:
            return {"error": "INVALID_PARAMETER", "message": "Invalid date format"}
        now_date = datetime.datetime.strptime(self._now()[:10], "%Y-%m-%d").date()
        if (dep_date - now_date).days > 365:
            return {"error": "DATES_TOO_FAR", "message": "Date is beyond the booking horizon (max 12 months)"}
        if dep_date < now_date:
            return {"error": "INVALID_PARAMETER", "message": "Date cannot be in the past"}

        # Compute departure datetime
        dep_time = departure_time or "08:00"
        dep_dt_str = f"{departure_date}T{dep_time}:00Z"

        # Find routes
        via = via_station_codes or []
        segments = self._compute_route(origin_station_code, destination_station_code, via,
                                       max_transfers, bicycles, dogs, departure_dt=dep_dt_str)

        if not segments:
            return {"error": "NO_ROUTE", "message": "No routes exist between these stations"}

        # Build journey
        journey_id = self._next_id("JRN")
        journey = RailJourney(
            id=journey_id,
            status="SUCCESS",
            origin_station_code=origin_station_code,
            destination_station_code=destination_station_code,
            departure_datetime=segments[0].departure_datetime,
            arrival_datetime=segments[-1].arrival_datetime,
            total_duration_minutes=self._minutes_between(segments[0].departure_datetime, segments[-1].arrival_datetime),
            transfers_count=len(segments) - 1,
            segments=segments,
            journey_type=journey_type,
        )

        self.config.journeys[journey_id] = journey

        return {"journeys": [journey.model_dump()]}

    @tool
    def get_journey_offers(self, journey_id: str, passengers: list = None,
                           currency: str = "EUR") -> dict:
        """Get live pricing and fare options for a journey.

        Args:
            journey_id: RailJourney.id to price
            passengers: List of passenger dicts with type, optional age,
                       discount_card_code, discount_card_number
            currency: ISO 4217 currency

        Returns:
            Dictionary with the updated journey including offers, or error.
        """
        journey = self.config.journeys.get(journey_id)
        if journey is None:
            return {"error": "JOURNEY_NOT_FOUND", "message": f"Journey {journey_id} not found"}

        if passengers is None:
            passengers = [{"type": "ADULT"}]

        # Validate discount cards
        for p in passengers:
            card_code = p.get("discount_card_code")
            if card_code:
                card = self.config.discount_cards.get(card_code)
                if card:
                    age = p.get("age")
                    if age is not None:
                        if card.min_age is not None and age < card.min_age:
                            return {"error": "INVALID_DISCOUNT_CARD",
                                    "message": f"Age {age} below minimum {card.min_age} for card {card_code}"}
                        if card.max_age is not None and age > card.max_age:
                            return {"error": "INVALID_DISCOUNT_CARD",
                                    "message": f"Age {age} above maximum {card.max_age} for card {card_code}"}

        now = self._now()

        # Generate offers for each segment
        offers = []
        for segment in journey.segments:
            fare_types = self._get_fare_types_for_operator(segment.operator_code)
            for ft in fare_types[:3]:  # Limit to 3 fare types per segment
                base_price = self._get_offer_base_price(segment, ft, len(passengers))

                # Apply discount cards
                total_discount = 0.0
                total_base = 0
                for p in passengers:
                    card, disc = self._get_discount_for_passenger(p, segment.operator_code)
                    total_discount += disc
                    total_base += base_price

                # Average discount
                if total_base > 0 and len(passengers) > 0:
                    avg_discount = total_discount / len(passengers)
                    price = self._apply_discount_to_price(base_price, avg_discount)
                else:
                    price = base_price

                # Per passenger: multiply by passenger count
                price = price * len(passengers)

                # Add reservation fee for high-speed/trains with reservation required
                is_reservation_required = segment.service_brand_code in ("TGV_INOUI", "EUROSTAR", "ICE", "FRECCIAROSSA", "AVE", "NIGHTJET")
                reservation_price = 0
                if is_reservation_required:
                    reservation_price = 500  # €5 reservation fee

                # Determine accommodation type for night trains
                accommodation_type = None
                if segment.service_brand_code == "NIGHTJET" or segment.service_brand_code == "IC_NOTTE":
                    if ft.service_class == "FIRST":
                        accommodation_type = "SLEEPER_2"
                    else:
                        accommodation_type = "COUCHETTE_6"
                elif ft.service_class == "FIRST":
                    accommodation_type = "SEAT"

                offer_id = self._next_id("OFF")
                expires_at = _time_add_minutes(now, 30)

                # Determine flexibility and refund policy
                if ft.is_refundable and ft.is_exchangeable:
                    flex_level = 5
                    refund_policy = f"Refundable with {ft.refund_penalty_percent}% penalty/exchange fee. Max {ft.max_exchanges} exchanges."
                elif ft.is_exchangeable:
                    flex_level = 3
                    refund_policy = f"Exchangeable with {ft.exchange_penalty_percent}% fee. Not refundable."
                else:
                    flex_level = 1
                    refund_policy = f"Non-refundable, non-exchangeable"
                    if ft.instant_cancel_minutes > 0:
                        refund_policy = f"Non-refundable after {ft.instant_cancel_minutes} min. Full refund within {ft.instant_cancel_minutes} min."

                offer = Offer(
                    id=offer_id,
                    segment_ids=[segment.id],
                    fare_type_code=ft.code,
                    accommodation_type=accommodation_type,
                    price_amount=price + (reservation_price * len(passengers)),
                    price_currency=currency if currency in ("EUR", "GBP", "CHF", "SEK", "NOK") else "EUR",
                    is_reservation_required=is_reservation_required,
                    reservation_price=reservation_price * len(passengers),
                    refund_policy=refund_policy,
                    flexibility_level=flex_level,
                    available_quantity=10,  # Default availability
                    is_expired=False,
                    expires_at=expires_at,
                    created_at=now,
                )
                self.config.offers[offer_id] = offer
                offers.append(offer)

        # Generate seat maps for offers that require reservation
        for offer in offers:
            if offer.is_reservation_required or offer.accommodation_type is not None:
                for seg_id in offer.segment_ids:
                    segment = next((s for s in journey.segments if s.id == seg_id), None)
                    if segment:
                        key = f"{offer.id}:{seg_id}"
                        self.config.seat_maps[key] = self._generate_seat_map(offer, segment)

        # Return the journey with offers
        result_journey = journey.model_dump()
        result_journey["offers"] = [o.model_dump() for o in offers]

        return {"journey": result_journey}

    @tool
    def get_seatmap(self, offer_id: str, segment_id: str) -> dict:
        """Get the seat/berth map for a specific offer and segment.

        Args:
            offer_id: Offer.id to retrieve the seat map for
            segment_id: RailSegment.id within the offer

        Returns:
            Dictionary with seat map structure, or error.
        """
        offer = self.config.offers.get(offer_id)
        if offer is None:
            return {"error": "OFFER_NOT_FOUND", "message": f"Offer {offer_id} not found"}

        if not offer.is_reservation_required and offer.accommodation_type is None:
            return {"error": "RESERVATION_NOT_MANDATORY",
                    "message": "Seat selection is not applicable for this train (reservation not required)"}

        key = f"{offer_id}:{segment_id}"
        seat_map = self.config.seat_maps.get(key)
        if seat_map is None:
            return {"error": "SEATMAP_NOT_AVAILABLE",
                    "message": "Seat map is not available for this offer/segment"}

        return {"seatmap": seat_map}

    @tool
    def create_booking(self, offer_ids: list, passengers: list, currency: str = "EUR") -> dict:
        """Create a temporary booking holding selected offers.

        Args:
            offer_ids: List of Offer.id to book (1-9 offers)
            passengers: List of passenger detail dicts
            currency: ISO 4217 for display

        Returns:
            Dictionary with Booking object or error.
        """
        now = self._now()

        # Validate offer count
        if not offer_ids or len(offer_ids) < 1:
            return {"error": "INVALID_PARAMETER", "message": "At least one offer is required"}
        if len(offer_ids) > 9:
            return {"error": "INVALID_PARAMETER", "message": "Maximum 9 offers per booking"}

        # Validate passenger count
        if not passengers or len(passengers) < 1:
            return {"error": "INVALID_PARAMETER", "message": "At least one passenger is required"}
        if len(passengers) > 9:
            return {"error": "INVALID_PASSENGER_COUNT", "message": "Maximum 9 passengers per booking"}

        # Validate and load offers
        offers = []
        for oid in offer_ids:
            offer = self.config.offers.get(oid)
            if offer is None:
                return {"error": "OFFER_NOT_FOUND", "message": f"Offer {oid} not found"}
            # Check expiration
            if _is_expired(offer.expires_at, now):
                return {"error": "OFFER_EXPIRED", "message": f"Offer {oid} has expired"}
            # Check availability
            if offer.available_quantity <= 0:
                return {"error": "OFFER_SOLD_OUT", "message": f"Offer {oid} is sold out"}
            offers.append(offer)

        # Check accommodation capacity for night trains
        for offer in offers:
            if offer.accommodation_type is not None:
                acc = self.config.accommodations.get(offer.accommodation_type)
                if acc and acc.max_occupancy < len(passengers):
                    return {"error": "MAX_OCCUPANCY_EXCEEDED",
                            "message": f"Accommodation {offer.accommodation_type} allows max {acc.max_occupancy} passengers, but {len(passengers)} provided"}

        # Create Passenger objects
        booking_passengers = []
        for p_data in passengers:
            p_id = self._next_id("PAX")
            p = Passenger(
                id=p_id,
                type=p_data.get("type", "ADULT"),
                title=p_data.get("title"),
                first_name=p_data.get("first_name", ""),
                last_name=p_data.get("last_name", ""),
                date_of_birth=p_data.get("date_of_birth"),
                nationality=p_data.get("nationality"),
                country_residence=p_data.get("country_residence"),
                email=p_data.get("email"),
                phone=p_data.get("phone"),
                passport_number=p_data.get("passport_number"),
                discount_card_code=p_data.get("discount_card_code"),
                discount_card_number=p_data.get("discount_card_number"),
                is_contact_person=p_data.get("is_contact_person", False),
            )
            booking_passengers.append(p)

        # Validate required fields
        required_fields = ["first_name", "last_name", "type"]
        for p in booking_passengers:
            for field in required_fields:
                if not getattr(p, field):
                    return {"error": "MISSING_REQUIRED_FIELD",
                            "message": f"Missing required field '{field}' for passenger"}

        # Calculate total price
        total_price = sum(o.price_amount for o in offers)

        # Create booking
        booking_id = self._next_id("BKG")
        expires_at = _time_add_minutes(now, 30)

        booking = Booking(
            id=booking_id,
            status="PENDING",
            offer_ids=list(offer_ids),
            passengers=booking_passengers,
            total_price_amount=total_price,
            total_price_currency=currency if currency in ("EUR", "GBP", "CHF", "SEK", "NOK") else "EUR",
            ticketing_fee_amount=0,
            terms_and_conditions=["Standard terms and conditions apply"],
            created_at=now,
            expires_at=expires_at,
        )

        # Decrease available_quantity on offers
        for o in offers:
            o.available_quantity -= len(passengers)

        self.config.bookings[booking_id] = booking

        # Determine required fields for passengers
        operator_codes = set()
        for oid in offer_ids:
            offer = self.config.offers.get(oid)
            if offer:
                for seg_id in offer.segment_ids:
                    for j in self.config.journeys.values():
                        for seg in j.segments:
                            if seg.id == seg_id:
                                operator_codes.add(seg.operator_code)

        required = self._get_required_passenger_fields(list(operator_codes))

        result = booking.model_dump()
        result["requirements"] = required

        return {"booking": result}

    @tool
    def update_booking(self, booking_id: str, passengers: list = None,
                       seat_preferences: list = None, ancillaries: list = None,
                       gift_card_code: str = None) -> dict:
        """Update passenger details on a pending booking.

        Args:
            booking_id: Booking.id to update
            passengers: Updated passenger details (must include at least one contact)
            seat_preferences: Seat/berth preferences per segment per passenger
            ancillaries: Ancillaries to add
            gift_card_code: Gift card to apply

        Returns:
            Updated Booking object, or error.
        """
        now = self._now()
        booking = self.config.bookings.get(booking_id)
        if booking is None:
            return {"error": "BOOKING_NOT_FOUND", "message": f"Booking {booking_id} not found"}

        if booking.status != "PENDING":
            return {"error": "BOOKING_EXPIRED", "message": f"Booking status is {booking.status}"}

        if _is_expired(booking.expires_at, now):
            booking.status = "EXPIRED"
            return {"error": "BOOKING_EXPIRED", "message": "Booking has expired"}

        # Update passengers if provided
        if passengers is not None:
            # Check contact requirement
            has_contact = False
            for p_data in passengers:
                if p_data.get("is_contact_person") and p_data.get("email") and p_data.get("phone"):
                    has_contact = True
                    break
            if not has_contact:
                # Check among existing passengers too
                for p in booking.passengers:
                    if p.is_contact_person and p.email and p.phone:
                        has_contact = True
                        break
            if not has_contact:
                return {"error": "CONTACT_REQUIRED",
                        "message": "At least one passenger must be marked as contact person with email and phone"}

            # Update passengers
            updated_passengers = []
            for i, p_data in enumerate(passengers):
                if i < len(booking.passengers):
                    existing = booking.passengers[i]
                    updated = Passenger(
                        id=existing.id,
                        type=p_data.get("type", existing.type),
                        title=p_data.get("title", existing.title),
                        first_name=p_data.get("first_name", existing.first_name),
                        last_name=p_data.get("last_name", existing.last_name),
                        date_of_birth=p_data.get("date_of_birth", existing.date_of_birth),
                        nationality=p_data.get("nationality", existing.nationality),
                        country_residence=p_data.get("country_residence", existing.country_residence),
                        email=p_data.get("email", existing.email),
                        phone=p_data.get("phone", existing.phone),
                        passport_number=p_data.get("passport_number", existing.passport_number),
                        discount_card_code=p_data.get("discount_card_code", existing.discount_card_code),
                        discount_card_number=p_data.get("discount_card_number", existing.discount_card_number),
                        is_contact_person=p_data.get("is_contact_person", existing.is_contact_person),
                    )
                    updated_passengers.append(updated)
                else:
                    p_id = self._next_id("PAX")
                    updated = Passenger(
                        id=p_id,
                        type=p_data.get("type", "ADULT"),
                        title=p_data.get("title"),
                        first_name=p_data.get("first_name", ""),
                        last_name=p_data.get("last_name", ""),
                        date_of_birth=p_data.get("date_of_birth"),
                        nationality=p_data.get("nationality"),
                        country_residence=p_data.get("country_residence"),
                        email=p_data.get("email"),
                        phone=p_data.get("phone"),
                        passport_number=p_data.get("passport_number"),
                        discount_card_code=p_data.get("discount_card_code"),
                        discount_card_number=p_data.get("discount_card_number"),
                        is_contact_person=p_data.get("is_contact_person", False),
                    )
                    updated_passengers.append(updated)
            booking.passengers = updated_passengers

        # Validate seat preferences if provided
        if seat_preferences:
            for sp in seat_preferences:
                seg_id = sp.get("segment_id")
                pax_id = sp.get("passenger_id")
                seat_num = sp.get("seat_number")
                coach = sp.get("coach")

                # Check seat is part of a valid offer
                found = False
                for oid in booking.offer_ids:
                    offer = self.config.offers.get(oid)
                    if offer and seg_id in offer.segment_ids:
                        key = f"{oid}:{seg_id}"
                        seat_map = self.config.seat_maps.get(key)
                        if seat_map:
                            # Search for the seat
                            for coach_data in seat_map.get("coaches", []):
                                if coach_data.get("coach") == coach:
                                    seats = coach_data.get("seats", []) or coach_data.get("berths", [])
                                    for seat in seats:
                                        if str(seat.get("seat_number") or seat.get("berth_number")) == str(seat_num):
                                            if seat.get("status") != "available":
                                                return {"error": "INVALID_SEAT",
                                                        "message": f"Seat {seat_num} in coach {coach} is not available"}
                                            found = True
                                            seat["status"] = "occupied"
                                            seat["passenger_id"] = pax_id
                                            break
                                # Check compartments for night trains
                                for comp in coach_data.get("compartments", []):
                                    for berth in comp.get("berths", []):
                                        if str(berth.get("berth_number")) == str(seat_num):
                                            if berth.get("status") != "available":
                                                return {"error": "INVALID_SEAT",
                                                        "message": f"Berth {seat_num} is not available"}
                                            found = True
                                            berth["status"] = "occupied"
                                            berth["passenger_id"] = pax_id
                                            break
                            if found:
                                break
                if not found:
                    return {"error": "INVALID_SEAT",
                            "message": f"Seat {seat_num} in coach {coach} not found or not applicable"}

                # Store assignment
                assign_key = f"{booking_id}:{seg_id}:{pax_id}"
                self.config.seat_assignments[assign_key] = sp

        # Process ancillaries if provided
        if ancillaries:
            for anc in ancillaries:
                anc_code = anc.get("ancillary_code")
                pax_id = anc.get("passenger_id")
                if anc_code and pax_id:
                    # Validate ancillary exists
                    ancillary = self.config.ancillaries.get(anc_code)
                    if ancillary is None:
                        return {"error": "ANCILLARY_NOT_AVAILABLE",
                                "message": f"Ancillary {anc_code} not found"}
                    # Store assignment
                    key = f"{booking_id}:{pax_id}:{anc_code}"
                    self.config.ancillary_assignments[key] = self.config.ancillary_assignments.get(key, 0) + 1

        # Determine required fields for passengers
        operator_codes = set()
        for oid in booking.offer_ids:
            offer = self.config.offers.get(oid)
            if offer:
                for seg_id in offer.segment_ids:
                    for j in self.config.journeys.values():
                        for seg in j.segments:
                            if seg.id == seg_id:
                                operator_codes.add(seg.operator_code)

        required = self._get_required_passenger_fields(list(operator_codes))
        result = booking.model_dump()
        result["requirements"] = required

        return {"booking": result}

    @tool
    def create_order(self, booking_id: str) -> dict:
        """Convert a booking into a confirmed order.

        Args:
            booking_id: Booking.id to confirm

        Returns:
            Order object, or error.
        """
        now = self._now()
        booking = self.config.bookings.get(booking_id)
        if booking is None:
            return {"error": "BOOKING_NOT_FOUND", "message": f"Booking {booking_id} not found"}

        if booking.status != "PENDING":
            return {"error": "BOOKING_EXPIRED", "message": f"Booking is not in PENDING state (status: {booking.status})"}

        if _is_expired(booking.expires_at, now):
            booking.status = "EXPIRED"
            return {"error": "BOOKING_EXPIRED", "message": "Booking has expired"}

        # Check if an order already exists for this booking
        for existing_order in self.config.orders.values():
            if existing_order.booking_id == booking_id:
                return {"error": "BOOKING_ALREADY_CONFIRMED",
                        "message": f"An order already exists for booking {booking_id}"}

        # Verify offers are still available
        for oid in booking.offer_ids:
            offer = self.config.offers.get(oid)
            if offer is None or _is_expired(offer.expires_at, now):
                return {"error": "PRICE_CHANGED",
                        "message": f"Offer {oid} is no longer available or has expired"}

        # Create order
        order_id = self._next_id("ORD")
        ref_chars = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
        import hashlib
        hash_val = hashlib.md5(order_id.encode()).hexdigest()
        ref = ""
        idx = 0
        for i in range(8):
            pos = int(hash_val[idx:idx+2], 16) % len(ref_chars)
            ref += ref_chars[pos]
            idx += 2

        order = Order(
            id=order_id,
            booking_id=booking_id,
            status="PREBOOKED",
            reference=ref,
            total_price_amount=booking.total_price_amount,
            total_price_currency=booking.total_price_currency,
            tickets=[],
            passengers=booking.passengers,
            created_at=now,
            finalized_at=None,
        )

        self.config.orders[order_id] = order
        self.config.order_offers[order_id] = list(booking.offer_ids)

        return {"order": order.model_dump()}

    @tool
    def finalize_order(self, order_id: str) -> dict:
        """Issue tickets for a pre-booked order.

        Args:
            order_id: Order.id to finalize

        Returns:
            Updated Order with tickets, or error.
        """
        now = self._now()
        order = self.config.orders.get(order_id)
        if order is None:
            return {"error": "ORDER_NOT_FOUND", "message": f"Order {order_id} not found"}

        if order.status == "TICKETED":
            return {"error": "ORDER_ALREADY_FINALIZED", "message": "Tickets already issued"}

        if order.status != "PREBOOKED":
            return {"error": "ORDER_NOT_FOUND", "message": f"Order status is {order.status}, expected PREBOOKED"}

        # Check required fields
        booking = self.config.bookings.get(order.booking_id)
        if booking:
            operator_codes = set()
            for oid in booking.offer_ids:
                offer = self.config.offers.get(oid)
                if offer:
                    for seg_id in offer.segment_ids:
                        for j in self.config.journeys.values():
                            for seg in j.segments:
                                if seg.id == seg_id:
                                    operator_codes.add(seg.operator_code)

            required = self._get_required_passenger_fields(list(operator_codes))
            for p in order.passengers:
                for field in required:
                    if not getattr(p, field, None):
                        return {"error": "MISSING_REQUIRED_FIELD",
                                "message": f"Passenger {p.first_name} {p.last_name} is missing required field '{field}'"}

        # Generate tickets
        tickets = []
        for p in order.passengers:
            t_id = self._next_id("TKT")

            # Collect segment IDs from offers
            seg_ids = []
            for oid in self.config.order_offers.get(order_id, []):
                offer = self.config.offers.get(oid)
                if offer:
                    seg_ids.extend(offer.segment_ids)

            # Ticket type depends on operators
            t_type = "QR_CODE"
            for oid in self.config.order_offers.get(order_id, []):
                offer = self.config.offers.get(oid)
                if offer:
                    for seg_id in offer.segment_ids:
                        for j in self.config.journeys.values():
                            for seg in j.segments:
                                if seg.id == seg_id and seg.operator_code == "EUROSTAR":
                                    t_type = "PDF_TICKET"
                                    break

            ticket = Ticket(
                id=t_id,
                order_id=order_id,
                passenger_id=p.id,
                segment_ids=list(set(seg_ids)),
                type=t_type,
                download_url=f"https://ticketing.example.com/tickets/{t_id}.pdf" if t_type == "PDF_TICKET" else None,
                qr_data=f"TRAIN:{order.reference}:{p.id}" if t_type != "PDF_TICKET" else None,
                collection_code=None,
                issued_at=now,
            )
            tickets.append(ticket)
            self.config.tickets[t_id] = ticket

        order.tickets = tickets
        order.status = "TICKETED"
        order.finalized_at = now

        return {"order": order.model_dump()}

    @tool
    def get_booking(self, booking_id: str) -> dict:
        """Retrieve a booking by ID.

        Args:
            booking_id: Booking.id

        Returns:
            Booking object, or error.
        """
        booking = self.config.bookings.get(booking_id)
        if booking is None:
            return {"error": "NOT_FOUND", "message": f"Booking {booking_id} not found"}
        return {"booking": booking.model_dump()}

    @tool
    def get_order(self, order_id: str) -> dict:
        """Retrieve an order and its tickets.

        Args:
            order_id: Order.id

        Returns:
            Order object with tickets, or error.
        """
        order = self.config.orders.get(order_id)
        if order is None:
            return {"error": "NOT_FOUND", "message": f"Order {order_id} not found"}
        return {"order": order.model_dump()}

    @tool
    def cancel_booking(self, booking_id: str) -> dict:
        """Cancel a pending booking.

        Args:
            booking_id: Booking.id to cancel

        Returns:
            Updated Booking with status CANCELLED, or error.
        """
        booking = self.config.bookings.get(booking_id)
        if booking is None:
            return {"error": "BOOKING_NOT_FOUND", "message": f"Booking {booking_id} not found"}

        # Check if an order exists for this booking
        for order in self.config.orders.values():
            if order.booking_id == booking_id:
                return {"error": "BOOKING_ALREADY_ORDERED",
                        "message": f"Booking {booking_id} has an associated order; use cancel_order instead"}

        if booking.status == "CANCELLED":
            return {"booking": booking.model_dump()}

        # Release inventory
        for oid in booking.offer_ids:
            offer = self.config.offers.get(oid)
            if offer:
                offer.available_quantity += len(booking.passengers)

        booking.status = "CANCELLED"
        return {"booking": booking.model_dump()}

    @tool
    def cancel_order(self, order_id: str, item_ids: list = None, reason: str = "") -> dict:
        """Cancel a ticketed order and process refund.

        Args:
            order_id: Order.id to cancel
            item_ids: Specific offer part IDs to refund (null = cancel entire order)
            reason: Cancellation reason (max 200 chars)

        Returns:
            Refund details, or error.
        """
        now = self._now()
        order = self.config.orders.get(order_id)
        if order is None:
            return {"error": "ORDER_NOT_FOUND", "message": f"Order {order_id} not found"}

        if len(reason) > 200:
            reason = reason[:200]

        # Get the booking to find offer information
        booking = self.config.bookings.get(order.booking_id)

        # Determine which offers to refund
        if item_ids is not None:
            target_offer_ids = item_ids
            # Validate they belong to this order
            order_offers = self.config.order_offers.get(order_id, [])
            for oid in target_offer_ids:
                if oid not in order_offers:
                    return {"error": "INVALID_ITEMS", "message": f"Offer {oid} is not part of this order"}
            partial = len(target_offer_ids) < len(order_offers)
        else:
            target_offer_ids = list(self.config.order_offers.get(order_id, []))
            partial = False

        # Calculate refund
        total_refund = 0
        refund_type = "MONETARY"
        remaining_items = []
        any_departed = False

        # Time since order creation
        mins_since_order = self._minutes_between(order.created_at, now)

        for oid in target_offer_ids:
            offer = self.config.offers.get(oid)
            if offer is None:
                continue

            fare_type = None
            for ft in self.config.fare_types.values():
                if ft.code == offer.fare_type_code:
                    fare_type = ft
                    break

            if fare_type is None:
                continue

            # Check if any segment has already departed
            seg_has_departed = False
            for seg_id in offer.segment_ids:
                for jid, j in self.config.journeys.items():
                    for seg in j.segments:
                        if seg.id == seg_id and seg.departure_datetime < now:
                            seg_has_departed = True
                            break
            if seg_has_departed:
                any_departed = True
                # Check if fare allows post-departure refund (very rare)
                if not fare_type.is_refundable:
                    if partial:
                        total_refund += 0
                        remaining_items.append(oid)
                        continue
                    else:
                        return {"error": "ALREADY_DEPARTED",
                                "message": f"Train has already departed and fare does not allow post-departure refund"}
                # Even if refundable, apply full penalty for post-departure
                total_refund += 0
                if not partial:
                    refund_type = "NONE"
                continue

            # Check instant cancel window
            if fare_type.instant_cancel_minutes > 0 and mins_since_order <= fare_type.instant_cancel_minutes:
                # Full refund
                total_refund += offer.price_amount
                refund_type = "MONETARY"
            elif fare_type.is_refundable:
                # Apply penalty
                penalty_pct = fare_type.refund_penalty_percent
                if penalty_pct >= 100:
                    if partial:
                        total_refund += 0
                        remaining_items.append(oid)
                    else:
                        refund_type = "NONE"
                        return {"error": "NON_REFUNDABLE",
                                "message": f"Fare {fare_type.code} is non-refundable and outside instant cancel window"}
                else:
                    refund_amount = int(offer.price_amount * (100 - penalty_pct) / 100)
                    total_refund += refund_amount
                    refund_type = "MONETARY"
            else:
                # Non-refundable fare
                if partial:
                    total_refund += 0
                    remaining_items.append(oid)
                else:
                    return {"error": "NON_REFUNDABLE",
                            "message": f"Fare {fare_type.code} is non-refundable and outside instant cancel window"}

        # Update order status
        if any_departed or partial:
            order.status = "PARTIALLY_REFUNDED"
        else:
            order.status = "REFUNDED"

        # Release inventory for refunded offers
        for oid in target_offer_ids:
            offer = self.config.offers.get(oid)
            if offer and booking:
                offer.available_quantity += len(booking.passengers)

        result = {
            "refund_amount": total_refund,
            "refund_type": refund_type if total_refund > 0 else "NONE",
            "reason": reason,
        }

        if partial:
            result["remaining_items"] = remaining_items

        return result

    @tool
    def exchange_offer(self, order_id: str, offer_id: str, new_journey_id: str,
                       new_offer_ids: list, passengers: list) -> dict:
        """Exchange a ticketed offer for a different departure.

        Args:
            order_id: Order.id
            offer_id: The original Offer.id being exchanged
            new_journey_id: RailJourney.id of new journey
            new_offer_ids: Offer.id(s) on the new journey
            passengers: Must match original passenger names

        Returns:
            Updated Order with new offer details, or error.
        """
        now = self._now()
        order = self.config.orders.get(order_id)
        if order is None:
            return {"error": "ORDER_NOT_FOUND", "message": f"Order {order_id} not found"}

        # Get the original offer
        original_offer = self.config.offers.get(offer_id)
        if original_offer is None:
            return {"error": "ORDER_NOT_FOUND", "message": f"Original offer {offer_id} not found"}

        # Check fare exchangeability
        fare_type = None
        for ft in self.config.fare_types.values():
            if ft.code == original_offer.fare_type_code:
                fare_type = ft
                break

        if fare_type is None or not fare_type.is_exchangeable:
            return {"error": "EXCHANGE_NOT_ALLOWED",
                    "message": f"Fare {original_offer.fare_type_code} does not permit exchanges"}

        # Check exchange limit
        exchange_count = self.config.exchange_counts.get(order_id, 0)
        if fare_type.max_exchanges <= exchange_count:
            return {"error": "EXCHANGE_LIMIT_REACHED",
                    "message": f"Maximum exchanges ({fare_type.max_exchanges}) already reached"}

        # Validate passenger names match
        if passengers:
            for i, p_data in enumerate(passengers):
                if i < len(order.passengers):
                    orig_p = order.passengers[i]
                    if (p_data.get("first_name", "").upper() != orig_p.first_name.upper() or
                            p_data.get("last_name", "").upper() != orig_p.last_name.upper()):
                        return {"error": "PASSENGER_MISMATCH",
                                "message": f"Passenger name mismatch: expected {orig_p.first_name} {orig_p.last_name}"}

        # Validate new journey exists
        new_journey = self.config.journeys.get(new_journey_id)
        if new_journey is None:
            return {"error": "ORDER_NOT_FOUND", "message": f"New journey {new_journey_id} not found"}

        # Validate new offers exist and are available
        new_offers = []
        for oid in new_offer_ids:
            offer = self.config.offers.get(oid)
            if offer is None:
                return {"error": "ORDER_NOT_FOUND", "message": f"New offer {oid} not found"}
            if _is_expired(offer.expires_at, now):
                return {"error": "OFFER_EXPIRED", "message": f"New offer {oid} has expired"}
            new_offers.append(offer)

        # Calculate price difference
        old_price = original_offer.price_amount
        new_price = sum(o.price_amount for o in new_offers)

        # Exchange
        # Replace the offer in the order
        order_offers = self.config.order_offers.get(order_id, [])
        if offer_id in order_offers:
            idx = order_offers.index(offer_id)
            order_offers[idx:idx+1] = new_offer_ids
        else:
            order_offers.extend(new_offer_ids)

        # Update exchange count
        self.config.exchange_counts[order_id] = exchange_count + 1

        # Generate new tickets (invalidate old ones by status update)
        # For simplicity, keep order at TICKETED and add new tickets
        new_tickets = []
        for p in order.passengers:
            t_id = self._next_id("TKT")
            seg_ids = []
            for o in new_offers:
                seg_ids.extend(o.segment_ids)

            ticket = Ticket(
                id=t_id,
                order_id=order_id,
                passenger_id=p.id,
                segment_ids=list(set(seg_ids)),
                type="QR_CODE",
                qr_data=f"TRAIN:{order.reference}:EXCH:{p.id}",
                issued_at=now,
            )
            new_tickets.append(ticket)
            self.config.tickets[t_id] = ticket

        order.tickets = new_tickets
        order.status = "TICKETED"

        # Calculate price difference charged
        price_diff = new_price - old_price
        if price_diff < 0:
            price_diff = 0  # No refund on exchange

        return {
            "order": order.model_dump(),
            "price_difference_charged": price_diff,
            "remaining_exchanges": fare_type.max_exchanges - (exchange_count + 1),
        }

    @tool
    def search_rail_passes(self, passengers: list, pass_type: str = None,
                           country_code: str = None, travel_days: int = None,
                           travel_class: str = None, currency: str = "EUR") -> dict:
        """Search for available rail pass products.

        Args:
            passengers: Each with type (ADULT, YOUTH, SENIOR, CHILD), optional age
            pass_type: GLOBAL or ONE_COUNTRY; null = both
            country_code: For ONE_COUNTRY passes
            travel_days: Preferred number of travel days
            travel_class: FIRST or SECOND; null = both
            currency: ISO 4217

        Returns:
            List of RailPassProduct objects with per-passenger pricing.
        """
        if not passengers:
            passengers = [{"type": "ADULT"}]

        # Filter products
        products = list(self.config.rail_pass_products.values())

        if pass_type:
            products = [p for p in products if p.type == pass_type]

        if country_code and pass_type == "ONE_COUNTRY":
            products = [p for p in products if p.country_code == country_code]
        elif country_code:
            pass  # country_code only filters ONE_COUNTRY, but we show all if pass_type not set

        if travel_days:
            products = [p for p in products if p.travel_day_count == travel_days or p.travel_day_count is None]

        if travel_class:
            products = [p for p in products if p.class_ == travel_class]

        # Compute per-passenger pricing
        results = []
        for product in products:
            total_price = 0
            passenger_prices = []
            for p_data in passengers:
                p_type = p_data.get("type", "ADULT")
                age = p_data.get("age")

                # Determine age from type if not provided
                if age is None:
                    age_map = {"INFANT": 2, "CHILD": 7, "YOUTH": 20, "ADULT": 35, "SENIOR": 65}
                    age = age_map.get(p_type, 30)

                # Apply discounts
                price = product.price_amount
                if p_type == "YOUTH" or (age is not None and 12 <= age <= 27):
                    discount = product.youth_discount_percent
                    price = int(price * (100 - discount) / 100)
                elif p_type == "SENIOR" or (age is not None and age >= 60):
                    discount = product.senior_discount_percent
                    price = int(price * (100 - discount) / 100)
                elif (p_type == "CHILD" or (age is not None and 4 <= age <= 11)) and product.child_free:
                    price = 0  # Free child pass
                elif p_type == "INFANT" or (age is not None and age < 4):
                    price = 0  # Under 4 travels free

                total_price += price
                passenger_prices.append({
                    "type": p_type,
                    "age": age,
                    "price_amount": price,
                    "price_currency": currency,
                })

            result = product.model_dump()
            result["total_price_amount"] = total_price
            result["passenger_prices"] = passenger_prices
            results.append(result)

        return {"rail_passes": results}

    @tool
    def create_pass_order(self, pass_product_id: str, passengers: list,
                          start_date: str, currency: str = "EUR") -> dict:
        """Purchase a rail pass for one or more passengers.

        Args:
            pass_product_id: RailPassProduct.id
            passengers: Full passenger details (same as create_booking)
            start_date: Activation date (ISO 8601)
            currency: ISO 4217

        Returns:
            Order object with pass tickets, or error.
        """
        now = self._now()
        product = self.config.rail_pass_products.get(pass_product_id)
        if product is None:
            return {"error": "PASS_NOT_FOUND", "message": f"Pass product {pass_product_id} not found"}

        # Validate start date
        import datetime
        try:
            act_date = datetime.datetime.strptime(start_date[:10], "%Y-%m-%d").date()
        except ValueError:
            return {"error": "INVALID_START_DATE", "message": "Invalid date format"}

        now_date = datetime.datetime.strptime(now[:10], "%Y-%m-%d").date()
        if act_date < now_date:
            return {"error": "INVALID_START_DATE", "message": "Start date cannot be in the past"}
        if (act_date - now_date).days > 335:  # ~11 months
            return {"error": "INVALID_START_DATE", "message": "Start date must be within 11 months"}

        # Validate passenger ages and create passengers
        order_passengers = []
        total_price = 0
        for p_data in passengers:
            p_type = p_data.get("type", "ADULT")
            age = p_data.get("age")

            age_map = {"INFANT": 2, "CHILD": 7, "YOUTH": 20, "ADULT": 35, "SENIOR": 65}
            if age is None:
                age = age_map.get(p_type, 30)

            # Check age eligibility for pass
            if product.type == "GLOBAL":
                if p_type == "YOUTH" and age is not None and (age < 12 or age > 27):
                    return {"error": "AGE_INELIGIBLE",
                            "message": f"Youth passenger age {age} is outside the 12-27 range"}
                if p_type == "SENIOR" and age is not None and age < 60:
                    return {"error": "AGE_INELIGIBLE",
                            "message": f"Senior passenger age {age} is below 60"}

            # Calculate price
            price = product.price_amount
            if p_type == "YOUTH" or (age is not None and 12 <= age <= 27):
                discount = product.youth_discount_percent
                price = int(price * (100 - discount) / 100)
            elif p_type == "SENIOR" or (age is not None and age >= 60):
                discount = product.senior_discount_percent
                price = int(price * (100 - discount) / 100)
            elif (p_type == "CHILD" or (age is not None and 4 <= age <= 11)) and product.child_free:
                price = 0
            elif p_type == "INFANT" or (age is not None and age < 4):
                price = 0

            total_price += price

            p_id = self._next_id("PAX")
            p = Passenger(
                id=p_id,
                type=p_type,
                first_name=p_data.get("first_name", ""),
                last_name=p_data.get("last_name", ""),
                date_of_birth=p_data.get("date_of_birth"),
                email=p_data.get("email"),
                phone=p_data.get("phone"),
                nationality=p_data.get("nationality"),
                passport_number=p_data.get("passport_number"),
            )
            order_passengers.append(p)

        # Create order
        order_id = self._next_id("ORD")
        import hashlib
        hash_val = hashlib.md5(order_id.encode()).hexdigest()
        ref_chars = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
        ref = ""
        idx = 0
        for i in range(8):
            pos = int(hash_val[idx:idx+2], 16) % len(ref_chars)
            ref += ref_chars[pos]
            idx += 2

        # Generate pass tickets
        tickets = []
        for p in order_passengers:
            t_id = self._next_id("TKT")
            ticket = Ticket(
                id=t_id,
                order_id=order_id,
                passenger_id=p.id,
                segment_ids=[],
                type="MOBILE_PASS",
                qr_data=f"RAILPASS:{product.id}:{p.id}:{start_date}",
                issued_at=now,
            )
            tickets.append(ticket)
            self.config.tickets[t_id] = ticket

        order = Order(
            id=order_id,
            booking_id="PASS_" + order_id,
            status="TICKETED",
            reference=ref,
            total_price_amount=total_price,
            total_price_currency=currency if currency in ("EUR", "GBP", "CHF", "SEK", "NOK") else "EUR",
            tickets=tickets,
            passengers=order_passengers,
            created_at=now,
            finalized_at=now,
        )
        self.config.orders[order_id] = order

        return {"order": order.model_dump()}

    @tool
    def create_pass_reservation(self, pass_order_id: str, journey_id: str,
                                passengers: list, currency: str = "EUR") -> dict:
        """Create a reservation-only booking for rail pass holders on mandatory-reservation trains.

        Rail pass holders only need to pay the reservation fee (not the ticket price)
        for high-speed trains like TGV INOUI, ICE, EUROSTAR, etc.

        Args:
            pass_order_id: Order.id of the purchased rail pass
            journey_id: RailJourney.id to reserve seats on
            passengers: List of passenger detail dicts (must match pass order passengers)
            currency: ISO 4217

        Returns:
            Booking object with only reservation fees charged, or error.
        """
        now = self._now()

        # Validate pass order exists
        pass_order = self.config.orders.get(pass_order_id)
        if pass_order is None:
            return {"error": "PASS_NOT_FOUND", "message": f"Pass order {pass_order_id} not found"}

        # Validate journey exists
        journey = self.config.journeys.get(journey_id)
        if journey is None:
            return {"error": "JOURNEY_NOT_FOUND", "message": f"Journey {journey_id} not found"}

        # Validate passengers
        if not passengers or len(passengers) < 1:
            return {"error": "INVALID_PARAMETER", "message": "At least one passenger is required"}
        if len(passengers) > 9:
            return {"error": "INVALID_PASSENGER_COUNT", "message": "Maximum 9 passengers per booking"}

        # Validate passenger names match pass order
        for i, p_data in enumerate(passengers):
            if i < len(pass_order.passengers):
                pass_p = pass_order.passengers[i]
                fn_match = p_data.get("first_name", "").upper() == pass_p.first_name.upper()
                ln_match = p_data.get("last_name", "").upper() == pass_p.last_name.upper()
                if not fn_match or not ln_match:
                    return {"error": "PASSENGER_MISMATCH",
                            "message": f"Passenger {p_data.get('first_name')} {p_data.get('last_name')} does not match pass order passenger {pass_p.first_name} {pass_p.last_name}"}

        # Check all segments require reservation
        for seg in journey.segments:
            is_reservation_required = seg.service_brand_code in ("TGV_INOUI", "EUROSTAR", "ICE", "FRECCIAROSSA", "AVE", "NIGHTJET")
            if not is_reservation_required:
                return {"error": "RESERVATION_NOT_MANDATORY",
                        "message": f"Segment {seg.id} ({seg.service_brand_code}) does not require mandatory reservation"}

        # Generate reservation-only offers (just the reservation fee, no ticket price)
        offers = []
        for segment in journey.segments:
            offer_id = self._next_id("OFF")
            expires_at = _time_add_minutes(now, 30)

            # Reservation fee: €5 per passenger per segment for mandatory-reservation trains
            reservation_fee = 500 * len(passengers)

            # Determine accommodation type
            accommodation_type = None
            if segment.service_brand_code == "NIGHTJET" or segment.service_brand_code == "IC_NOTTE":
                accommodation_type = "COUCHETTE_6"
            elif segment.service_brand_code in ("TGV_INOUI", "ICE", "EUROSTAR", "FRECCIAROSSA", "AVE"):
                accommodation_type = "SEAT"

            offer = Offer(
                id=offer_id,
                segment_ids=[segment.id],
                fare_type_code="PASS_RESERVATION",
                accommodation_type=accommodation_type,
                price_amount=reservation_fee,
                price_currency=currency if currency in ("EUR", "GBP", "CHF", "SEK", "NOK") else "EUR",
                is_reservation_required=True,
                reservation_price=reservation_fee,
                refund_policy="Reservation fees are non-refundable",
                flexibility_level=1,
                available_quantity=10,
                is_expired=False,
                expires_at=expires_at,
                created_at=now,
            )
            self.config.offers[offer_id] = offer
            offers.append(offer)

        # Create booking passengers (with details from pass order)
        booking_passengers = []
        for i, p_data in enumerate(passengers):
            p_id = self._next_id("PAX")
            p = Passenger(
                id=p_id,
                type=p_data.get("type", "ADULT"),
                title=p_data.get("title"),
                first_name=p_data.get("first_name", ""),
                last_name=p_data.get("last_name", ""),
                date_of_birth=p_data.get("date_of_birth"),
                nationality=p_data.get("nationality"),
                country_residence=p_data.get("country_residence"),
                email=p_data.get("email"),
                phone=p_data.get("phone"),
                passport_number=p_data.get("passport_number"),
                is_contact_person=p_data.get("is_contact_person", False),
            )
            booking_passengers.append(p)

        # Calculate total price (just reservation fees)
        total_price = sum(o.price_amount for o in offers)

        # Create booking
        booking_id = self._next_id("BKG")
        expires_at = _time_add_minutes(now, 30)
        offer_ids = [o.id for o in offers]

        booking = Booking(
            id=booking_id,
            status="PENDING",
            offer_ids=offer_ids,
            passengers=booking_passengers,
            total_price_amount=total_price,
            total_price_currency=currency if currency in ("EUR", "GBP", "CHF", "SEK", "NOK") else "EUR",
            ticketing_fee_amount=0,
            terms_and_conditions=["Rail pass reservation - ticket price covered by pass. Reservation fee charged separately."],
            created_at=now,
            expires_at=expires_at,
        )

        # Decrease available_quantity on offers
        for o in offers:
            o.available_quantity -= len(passengers)

        self.config.bookings[booking_id] = booking

        # Generate seat maps
        for offer in offers:
            for seg_id in offer.segment_ids:
                segment = next((s for s in journey.segments if s.id == seg_id), None)
                if segment:
                    key = f"{offer.id}:{seg_id}"
                    self.config.seat_maps[key] = self._generate_seat_map(offer, segment)

        result = booking.model_dump()
        result["requirements"] = ["first_name", "last_name", "type"]

        return {"booking": result}

    @tool
    def list_operators(self) -> dict:
        """List all available rail operators.

        Returns:
            List of Operator objects.
        """
        operators = sorted(self.config.operators.values(), key=lambda o: o.code)
        return {"operators": [o.model_dump() for o in operators]}

    @tool
    def list_discount_cards(self, passenger_age: int = None, country_code: str = None) -> dict:
        """List available discount cards with eligibility rules.

        Args:
            passenger_age: Filter cards available for this age
            country_code: Filter cards from this country

        Returns:
            List of DiscountCard objects.
        """
        cards = list(self.config.discount_cards.values())

        if passenger_age is not None:
            cards = [c for c in cards if
                     (c.min_age is None or passenger_age >= c.min_age) and
                     (c.max_age is None or passenger_age <= c.max_age)]

        if country_code:
            cards = [c for c in cards if c.country_code == country_code or c.country_code is None]

        cards.sort(key=lambda c: c.code)
        return {"discount_cards": [c.model_dump() for c in cards]}


TOOL_CLASS = TrainBooking
