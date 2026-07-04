import uuid
import math
import random
import string
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Optional, Any
from pydantic import BaseModel, Field, model_validator

from src.utils.decorator import tool

# ============================================================
# Database Schema
# ============================================================

class Location(BaseModel):
    """A rental location (airport, city, rail station, or hotel)."""
    location_id: int = Field(..., ge=0, description="Internal location identifier")
    location_code: str = Field(..., description="Supplier's location code (e.g., LAS01)")
    name: str = Field(..., description="Location name")
    city: str = Field(..., description="City")
    country_code: str = Field(..., pattern=r"^[A-Z]{2}$", description="ISO 3166-1 alpha-2 country code")
    location_type: str = Field(..., description="AIRPORT, CITY, RAIL_STATION, or HOTEL")
    airport_code: Optional[str] = Field(None, description="IATA airport code if applicable")
    vendor_code: str = Field(..., description="FK to Vendor")
    is_active: bool = Field(default=True, description="Whether the location is active")
    zone: int = Field(default=1, ge=0, description="Geographic zone for drop-fee calculation")
    region: str = Field(default="WEST", description="Geographic region (WEST, CENTRAL, EAST, etc.)")


class Vendor(BaseModel):
    """A rental car vendor/supplier."""
    vendor_code: str = Field(..., pattern=r"^[A-Z0-9]{2,3}$", description="2-3 character vendor code")
    name: str = Field(..., description="Full vendor name")
    is_active: bool = Field(default=True, description="Whether the vendor is bookable")


class VehicleClass(BaseModel):
    """A vehicle class defined by ACRISS classification."""
    acriss_code: str = Field(..., pattern=r"^[A-Z]{4}$", description="4-character ACRISS classification code")
    category: str = Field(..., pattern=r"^[A-Z]$", description="First character (size/class): M,E,C,I,S,F,P,L,O")
    vehicle_type: str = Field(..., pattern=r"^[A-Z]$", description="Second character (body style)")
    transmission_drive: str = Field(..., pattern=r"^[A-Z]$", description="Third character")
    fuel_ac: str = Field(..., pattern=r"^[A-Z]$", description="Fourth character (fuel/AC)")
    typical_passengers: int = Field(..., ge=1, le=15, description="Maximum passenger capacity")
    typical_large_bags: int = Field(..., ge=0, description="Large suitcase capacity")
    typical_small_bags: int = Field(..., ge=0, description="Small suitcase capacity")
    is_elite: bool = Field(default=False, description="Whether the category is an elite variant")
    min_rental_days: int = Field(default=1, ge=1, description="Minimum rental duration in days")


class InsuranceOption(BaseModel):
    """An insurance product available for purchase."""
    insurance_code: str = Field(..., description="Insurance code (e.g., CDW, LDW, SLI)")
    name: str = Field(..., description="Human-readable name")
    description: str = Field(..., description="What it covers")
    default_deductible: float = Field(default=0.0, ge=0, description="Standard excess amount in cents")
    trip_rate: float = Field(default=0.0, ge=0, description="Cost per rental in cents")
    daily_rate: float = Field(default=0.0, ge=0, description="Cost per day in cents")
    is_included_in_rate: bool = Field(default=False, description="Whether it's automatically included")
    min_driver_age: int = Field(default=18, ge=18, le=99, description="Minimum driver age to purchase")


class EquipmentExtra(BaseModel):
    """An optional equipment extra (GPS, child seat, etc.)."""
    equipment_code: str = Field(..., description="ACRISS equipment code (e.g., CSB, NAV)")
    name: str = Field(..., description="Descriptive name")
    daily_price: float = Field(default=0.0, ge=0, description="Cost per day or per rental in cents")
    price_type: str = Field(..., description="PER_DAY, PER_RENTAL, or FLAT")
    max_quantity_per_booking: int = Field(default=1, ge=1, description="Maximum units per booking")


class RentalOffer(BaseModel):
    """A rental offer returned from a vehicle search."""
    offer_id: str = Field(..., description="UUID unique offer identifier")
    vehicle_class_code: str = Field(..., description="FK to VehicleClass (acriss_code)")
    vendor_code: str = Field(..., description="FK to Vendor")
    pickup_location_id: int = Field(..., ge=0, description="FK to Location (pickup depot)")
    dropoff_location_id: int = Field(..., ge=0, description="FK to Location (dropoff depot)")
    pickup_datetime: str = Field(..., description="ISO 8601 pickup time")
    dropoff_datetime: str = Field(..., description="ISO 8601 dropoff time")
    daily_rate: float = Field(..., ge=0, description="Base daily rate in cents")
    total_base_rate: float = Field(..., ge=0, description="Base rate × rental days in cents")
    total_taxes_fees: float = Field(..., ge=0, description="Mandatory taxes, airport fees, surcharges in cents")
    total_inclusive: float = Field(..., ge=0, description="Total payable including taxes/fees in cents")
    currency: str = Field(default="USD", description="ISO 4217 currency code")
    fuel_policy: str = Field(default="FULL_TO_FULL", description="FULL_TO_FULL, FULL_TO_EMPTY, SAME_TO_SAME, PREPAID")
    offer_token: str = Field(..., description="Opaque token required for booking")
    expires_at: str = Field(..., description="ISO 8601 offer validity deadline")
    is_recheck_required: bool = Field(default=False, description="Whether check_rate must be called before booking")
    mileage_policy: str = Field(default="UNLIMITED", description="UNLIMITED, LIMITED")
    available_insurance: List[str] = Field(default=[], description="Insurance codes available for this offer")
    available_equipment: List[str] = Field(default=[], description="Equipment codes available for this offer")
    security_deposit: float = Field(default=0.0, ge=0, description="Required security deposit in cents")
    cancellation_policy: str = Field(default="STANDARD", description="Cancellation policy tier")


class Driver(BaseModel):
    """A driver record for a booking."""
    driver_id: str = Field(..., description="UUID driver identifier")
    first_name: str = Field(..., description="Given name")
    last_name: str = Field(..., description="Surname")
    date_of_birth: str = Field(..., pattern=r"^\d{4}-\d{2}-\d{2}$", description="YYYY-MM-DD date of birth")
    driver_license_number: str = Field(..., description="Driver's license number")
    driver_license_country: str = Field(..., pattern=r"^[A-Z]{2}$", description="ISO 3166-1 alpha-2 country")
    is_primary: bool = Field(default=False, description="Whether this is the primary driver")


class Booking(BaseModel):
    """A confirmed vehicle rental booking."""
    booking_id: str = Field(..., description="UUID booking identifier")
    booking_reference: str = Field(..., description="8-character alphanumeric locator")
    status: str = Field(default="RESERVED", description="RESERVED, CONFIRMED, ACTIVE, COMPLETED, CANCELLED, NO_SHOW")
    offer_id: str = Field(..., description="FK to RentalOffer")
    vendor_code: str = Field(..., description="FK to Vendor")
    pickup_datetime: str = Field(..., description="Confirmed pickup time")
    dropoff_datetime: str = Field(..., description="Confirmed dropoff time")
    pickup_location_id: int = Field(..., ge=0, description="Pickup location")
    dropoff_location_id: int = Field(..., ge=0, description="Dropoff location")
    primary_driver_id: str = Field(..., description="FK to Driver (primary renter)")
    additional_driver_ids: List[str] = Field(default=[], description="List of FK strings to Driver, max 2")
    vehicle_class_code: str = Field(..., description="FK to VehicleClass")
    insurance_selections: List[str] = Field(default=[], description="Selected insurance codes")
    equipment_selections: List[Dict[str, Any]] = Field(default=[], description="Selected extras: [{equipment_code, quantity}]")
    total_gross: float = Field(..., ge=0, description="Grand total payable in cents")
    amount_paid: float = Field(default=0.0, ge=0, description="Amount already paid in cents")
    currency: str = Field(default="USD", description="ISO 4217 currency")
    payment_method: str = Field(default="PAY_LATER", description="PREPAID or PAY_LATER")
    security_deposit_hold: float = Field(default=0.0, ge=0, description="Credit card authorization amount")
    fuel_policy: str = Field(default="FULL_TO_FULL", description="Fuel policy")
    young_driver_surcharge: float = Field(default=0.0, ge=0, description="Young driver surcharge added in cents")
    one_way_drop_fee: float = Field(default=0.0, ge=0, description="One-way drop fee in cents")
    insurance_cost: float = Field(default=0.0, ge=0, description="Total insurance cost in cents")
    equipment_cost: float = Field(default=0.0, ge=0, description="Total equipment cost in cents")
    effective_deductible: float = Field(default=50000, ge=0, description="Current CDW deductible in cents after any reductions")
    created_at: str = Field(..., description="ISO 8601 creation timestamp")


class CancellationQuote(BaseModel):
    """A cancellation quote for a booking."""
    quote_id: str = Field(..., description="UUID quote identifier")
    booking_id: str = Field(..., description="FK to Booking")
    cancellation_fee: float = Field(..., ge=0, description="Total penalty charged in cents")
    refund_amount: float = Field(..., ge=0, description="Amount to be refunded in cents")
    penalty_tier_applied: str = Field(..., description="Which penalty tier was used")
    expires_at: str = Field(..., description="ISO 8601 quote validity deadline")
    created_at: str = Field(..., description="ISO 8601 creation timestamp")


class CarRentalScenario(BaseModel):
    """Top-level scenario model holding the complete car rental environment state."""
    current_time: str = Field(default="2024-06-01T08:00:00Z", description="Current time as ISO-8601 string")
    locations: Dict[int, Location] = Field(default={}, description="Locations keyed by location_id")
    vendors: Dict[str, Vendor] = Field(default={}, description="Vendors keyed by vendor_code")
    vehicle_classes: Dict[str, VehicleClass] = Field(default={}, description="Vehicle classes keyed by acriss_code")
    insurance_options: Dict[str, InsuranceOption] = Field(default={}, description="Insurance options keyed by insurance_code")
    equipment_extras: Dict[str, EquipmentExtra] = Field(default={}, description="Equipment extras keyed by equipment_code")
    vehicle_allotments: Dict[str, int] = Field(default={}, description="Inventory: 'location_id_acriss_code' -> available units")
    rental_offers: Dict[str, RentalOffer] = Field(default={}, description="Active rental offers keyed by offer_id")
    drivers: Dict[str, Driver] = Field(default={}, description="Driver records keyed by driver_id")
    bookings: Dict[str, Booking] = Field(default={}, description="Bookings keyed by booking_id")
    cancellation_quotes: Dict[str, CancellationQuote] = Field(default={}, description="Cancellation quotes keyed by quote_id")
    zone_distances: Dict[str, int] = Field(default={}, description="Miles between zones: 'zoneA_zoneB' -> miles")
    default_daily_rates: Dict[str, float] = Field(default={}, description="Default daily rates by acriss_code in cents")
    tax_rate: float = Field(default=0.10, description="Default tax rate (10%)")
    refueling_charge_per_gallon: float = Field(default=800, description="Refueling charge per gallon in cents ($8.00)")

    @model_validator(mode='before')
    @classmethod
    def set_defaults(cls, data: Any) -> Any:
        if isinstance(data, dict):
            # Build default vendors if not provided
            if not data.get('vendors'):
                data['vendors'] = {
                    "ZI": Vendor(vendor_code="ZI", name="Avis Rent a Car", is_active=True),
                    "ZE": Vendor(vendor_code="ZE", name="Hertz", is_active=True),
                    "ET": Vendor(vendor_code="ET", name="Enterprise Rent-A-Car", is_active=True),
                    "ZR": Vendor(vendor_code="ZR", name="Dollar Rent A Car", is_active=True),
                    "ZT": Vendor(vendor_code="ZT", name="Thrifty Car Rental", is_active=True),
                }

            # Build default vehicle classes
            if not data.get('vehicle_classes'):
                data['vehicle_classes'] = {
                    "ECAR": VehicleClass(acriss_code="ECAR", category="E", vehicle_type="C", transmission_drive="M", fuel_ac="R", typical_passengers=4, typical_large_bags=0, typical_small_bags=2, is_elite=False, min_rental_days=1),
                    "CCAR": VehicleClass(acriss_code="CCAR", category="C", vehicle_type="C", transmission_drive="M", fuel_ac="R", typical_passengers=5, typical_large_bags=1, typical_small_bags=1, is_elite=False, min_rental_days=1),
                    "ICAR": VehicleClass(acriss_code="ICAR", category="I", vehicle_type="C", transmission_drive="M", fuel_ac="R", typical_passengers=5, typical_large_bags=2, typical_small_bags=1, is_elite=False, min_rental_days=1),
                    "SCAR": VehicleClass(acriss_code="SCAR", category="S", vehicle_type="C", transmission_drive="M", fuel_ac="R", typical_passengers=5, typical_large_bags=2, typical_small_bags=2, is_elite=False, min_rental_days=1),
                    "FCAR": VehicleClass(acriss_code="FCAR", category="F", vehicle_type="C", transmission_drive="M", fuel_ac="R", typical_passengers=5, typical_large_bags=3, typical_small_bags=2, is_elite=False, min_rental_days=1),
                    "PCAR": VehicleClass(acriss_code="PCAR", category="P", vehicle_type="C", transmission_drive="M", fuel_ac="R", typical_passengers=5, typical_large_bags=3, typical_small_bags=2, is_elite=False, min_rental_days=3),
                    "LCAR": VehicleClass(acriss_code="LCAR", category="L", vehicle_type="C", transmission_drive="M", fuel_ac="R", typical_passengers=5, typical_large_bags=3, typical_small_bags=2, is_elite=False, min_rental_days=3),
                    "IFAR": VehicleClass(acriss_code="IFAR", category="I", vehicle_type="F", transmission_drive="A", fuel_ac="R", typical_passengers=5, typical_large_bags=2, typical_small_bags=2, is_elite=False, min_rental_days=1),
                    "FFAR": VehicleClass(acriss_code="FFAR", category="F", vehicle_type="F", transmission_drive="A", fuel_ac="R", typical_passengers=7, typical_large_bags=3, typical_small_bags=2, is_elite=False, min_rental_days=3),
                    "PFAR": VehicleClass(acriss_code="PFAR", category="P", vehicle_type="F", transmission_drive="A", fuel_ac="R", typical_passengers=7, typical_large_bags=3, typical_small_bags=3, is_elite=False, min_rental_days=3),
                    "MVAR": VehicleClass(acriss_code="MVAR", category="M", vehicle_type="V", transmission_drive="A", fuel_ac="R", typical_passengers=7, typical_large_bags=2, typical_small_bags=3, is_elite=False, min_rental_days=3),
                    "ELAR": VehicleClass(acriss_code="ELAR", category="L", vehicle_type="C", transmission_drive="A", fuel_ac="R", typical_passengers=5, typical_large_bags=3, typical_small_bags=2, is_elite=True, min_rental_days=3),
                }

            # Build default insurance options
            # SCDW has min_driver_age=18 so the specific age check in create_booking handles it
            if not data.get('insurance_options'):
                data['insurance_options'] = {
                    "CDW": InsuranceOption(insurance_code="CDW", name="Collision Damage Waiver", description="Waives damage liability for the rental vehicle. Included in base rate.", default_deductible=50000, daily_rate=3000, is_included_in_rate=True, min_driver_age=18),
                    "SCDW": InsuranceOption(insurance_code="SCDW", name="Super Collision Damage Waiver", description="Reduces CDW deductible from $500 to $0. Requires driver age 25+.", default_deductible=0, daily_rate=1500, is_included_in_rate=False, min_driver_age=18),
                    "SLI": InsuranceOption(insurance_code="SLI", name="Supplemental Liability Insurance", description="Increases third-party liability coverage", default_deductible=0, daily_rate=1200, is_included_in_rate=False, min_driver_age=18),
                    "PAI": InsuranceOption(insurance_code="PAI", name="Personal Accident Insurance", description="Covers medical costs for driver and passengers", default_deductible=0, daily_rate=500, is_included_in_rate=False, min_driver_age=18),
                    "PEC": InsuranceOption(insurance_code="PEC", name="Personal Effects Coverage", description="Covers loss or damage to personal belongings", default_deductible=0, daily_rate=300, is_included_in_rate=False, min_driver_age=18),
                }

            # Build default equipment extras
            if not data.get('equipment_extras'):
                data['equipment_extras'] = {
                    "CSB": EquipmentExtra(equipment_code="CSB", name="Child Seat/Booster Seat", daily_price=1200, price_type="PER_DAY", max_quantity_per_booking=2),
                    "NAV": EquipmentExtra(equipment_code="NAV", name="GPS Navigation System", daily_price=1000, price_type="PER_DAY", max_quantity_per_booking=1),
                    "SRK": EquipmentExtra(equipment_code="SRK", name="Ski Rack", daily_price=1500, price_type="PER_DAY", max_quantity_per_booking=1),
                    "WIF": EquipmentExtra(equipment_code="WIF", name="Mobile Wi-Fi Hotspot", daily_price=1200, price_type="PER_DAY", max_quantity_per_booking=1),
                    "CBF": EquipmentExtra(equipment_code="CBF", name="Cross Border Fee Pass", daily_price=5000, price_type="PER_RENTAL", max_quantity_per_booking=1),
                    "ADW": EquipmentExtra(equipment_code="ADW", name="Additional Driver Waiver", daily_price=1300, price_type="PER_DAY", max_quantity_per_booking=1),
                }

            # Build default locations with zones and regions
            if not data.get('locations'):
                data['locations'] = {
                    1: Location(location_id=1, location_code="LAS01", name="Las Vegas McCarran International Airport", city="Las Vegas", country_code="US", location_type="AIRPORT", airport_code="LAS", vendor_code="ZI", zone=1, region="WEST", is_active=True),
                    2: Location(location_id=2, location_code="LAS02", name="Las Vegas Strip Office", city="Las Vegas", country_code="US", location_type="CITY", vendor_code="ZI", zone=1, region="WEST", is_active=True),
                    3: Location(location_id=3, location_code="LAX01", name="Los Angeles International Airport", city="Los Angeles", country_code="US", location_type="AIRPORT", airport_code="LAX", vendor_code="ZI", zone=2, region="WEST", is_active=True),
                    4: Location(location_id=4, location_code="SFO01", name="San Francisco International Airport", city="San Francisco", country_code="US", location_type="AIRPORT", airport_code="SFO", vendor_code="ZI", zone=3, region="WEST", is_active=True),
                    5: Location(location_id=5, location_code="JFK01", name="New York John F. Kennedy Airport", city="New York", country_code="US", location_type="AIRPORT", airport_code="JFK", vendor_code="ZI", zone=4, region="EAST", is_active=True),
                    6: Location(location_id=6, location_code="MIA01", name="Miami International Airport", city="Miami", country_code="US", location_type="AIRPORT", airport_code="MIA", vendor_code="ZI", zone=5, region="EAST", is_active=True),
                    7: Location(location_id=7, location_code="ORD01", name="Chicago O'Hare International Airport", city="Chicago", country_code="US", location_type="AIRPORT", airport_code="ORD", vendor_code="ZI", zone=6, region="CENTRAL", is_active=True),
                    8: Location(location_id=8, location_code="DFW01", name="Dallas/Fort Worth International Airport", city="Dallas", country_code="US", location_type="AIRPORT", airport_code="DFW", vendor_code="ZI", zone=7, region="CENTRAL", is_active=True),
                    9: Location(location_id=9, location_code="SEA01", name="Seattle-Tacoma International Airport", city="Seattle", country_code="US", location_type="AIRPORT", airport_code="SEA", vendor_code="ZI", zone=8, region="WEST", is_active=True),
                    10: Location(location_id=10, location_code="LAX02", name="Los Angeles Downtown Office", city="Los Angeles", country_code="US", location_type="CITY", vendor_code="ZE", zone=2, region="WEST", is_active=True),
                    11: Location(location_id=11, location_code="SFO02", name="San Francisco Downtown", city="San Francisco", country_code="US", location_type="CITY", vendor_code="ZT", zone=3, region="WEST", is_active=True),
                    # Cross-border location (Canada)
                    12: Location(location_id=12, location_code="YVR01", name="Vancouver International Airport", city="Vancouver", country_code="CA", location_type="AIRPORT", airport_code="YVR", vendor_code="ZI", zone=9, region="WEST", is_active=True),
                }

            # Build default zone distances (approximate driving miles between zone pairs)
            if not data.get('zone_distances'):
                distances = {
                    "1_1": 0, "1_2": 270, "1_3": 550, "1_4": 2230, "1_5": 2100, "1_6": 1500, "1_7": 1140, "1_8": 920, "1_9": 1220,
                    "2_2": 0, "2_3": 380, "2_4": 2450, "2_5": 2340, "2_6": 1740, "2_7": 1240, "2_8": 960, "2_9": 1060,
                    "3_3": 0, "3_4": 2580, "3_5": 2530, "3_6": 1850, "3_7": 1480, "3_8": 680, "3_9": 780,
                    "4_4": 0, "4_5": 1090, "4_6": 710, "4_7": 1380, "4_8": 2400, "4_9": 2500,
                    "5_5": 0, "5_6": 1190, "5_7": 1120, "5_8": 2730, "5_9": 2750,
                    "6_6": 0, "6_7": 800, "6_8": 1730, "6_9": 1850,
                    "7_7": 0, "7_8": 1660, "7_9": 1780,
                    "8_8": 0, "8_9": 140,
                    "9_9": 0,
                }
                data['zone_distances'] = distances

            # Build default daily rates by vehicle class
            if not data.get('default_daily_rates'):
                data['default_daily_rates'] = {
                    "ECAR": 4500,
                    "CCAR": 5500,
                    "ICAR": 6500,
                    "SCAR": 7500,
                    "FCAR": 8500,
                    "PCAR": 10500,
                    "LCAR": 15000,
                    "IFAR": 9000,
                    "FFAR": 11000,
                    "PFAR": 14000,
                    "MVAR": 12000,
                    "ELAR": 20000,
                }

            # Build default vehicle allotments (5 units per class per location)
            if not data.get('vehicle_allotments'):
                allotments = {}
                for loc_id in data['locations']:
                    for acriss in data['vehicle_classes']:
                        key = f"{loc_id}_{acriss}"
                        allotments[key] = 5
                data['vehicle_allotments'] = allotments

        return data


DATABASE_SCHEMA = [
    Location,
    Vendor,
    VehicleClass,
    InsuranceOption,
    EquipmentExtra,
    RentalOffer,
    Driver,
    Booking,
    CancellationQuote,
    CarRentalScenario,
]


# ============================================================
# Environment Class
# ============================================================

class CarRental:
    """A car rental booking platform connected to a Global Distribution System."""

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = CarRentalScenario(**config)

    # ------------------------------------------------------------------
    # Helper Methods (internal, NOT @tool)
    # ------------------------------------------------------------------

    def _parse_time(self, iso_str: str) -> datetime:
        """Parse an ISO 8601 string to a datetime object."""
        return datetime.fromisoformat(iso_str.replace("Z", "+00:00"))

    def _now(self) -> datetime:
        """Return current time as datetime."""
        return self._parse_time(self.config.current_time)

    def _format_time(self, dt: datetime) -> str:
        """Format a datetime back to ISO 8601 string."""
        return dt.strftime("%Y-%m-%dT%H:%M:%SZ")

    def _compute_rental_days(self, pickup_iso: str, dropoff_iso: str) -> int:
        """Compute the number of rental days, rounding up partial days."""
        pickup = self._parse_time(pickup_iso)
        dropoff = self._parse_time(dropoff_iso)
        delta = dropoff - pickup
        total_hours = delta.total_seconds() / 3600
        if total_hours < 24:
            return 0
        days = int(math.ceil(total_hours / 24))
        return max(1, days)

    def _compute_rental_hours(self, pickup_iso: str, dropoff_iso: str) -> float:
        """Compute exact rental hours."""
        pickup = self._parse_time(pickup_iso)
        dropoff = self._parse_time(dropoff_iso)
        return (dropoff - pickup).total_seconds() / 3600

    def _get_driver_age(self, driver: Driver) -> int:
        """Calculate age from date_of_birth at current time."""
        dob = datetime.strptime(driver.date_of_birth, "%Y-%m-%d")
        now = self._now()
        age = now.year - dob.year
        if (now.month, now.day) < (dob.month, dob.day):
            age -= 1
        return age

    def _driver_age_from_dob(self, dob_str: str) -> int:
        """Calculate age from a date_of_birth string."""
        dob = datetime.strptime(dob_str, "%Y-%m-%d")
        now = self._now()
        age = now.year - dob.year
        if (now.month, now.day) < (dob.month, dob.day):
            age -= 1
        return age

    def _resolve_location(self, loc_str: str) -> Optional[Location]:
        """Try to resolve a location code or ID to a Location object."""
        try:
            loc_id = int(loc_str)
            return self.config.locations.get(loc_id)
        except (ValueError, TypeError):
            pass
        for loc in self.config.locations.values():
            if loc.location_code == loc_str or loc.airport_code == loc_str:
                return loc
        return None

    def _get_zone_distance(self, zone_a: int, zone_b: int) -> int:
        """Get distance in miles between two zones."""
        if zone_a == zone_b:
            return 0
        key = f"{min(zone_a, zone_b)}_{max(zone_a, zone_b)}"
        return self.config.zone_distances.get(key, 500)

    def _compute_one_way_drop_fee(self, pickup_loc_id: int, dropoff_loc_id: int) -> float:
        """Compute one-way drop fee in cents.

        Tiers:
        - Same location (same pickup/dropoff): $0
        - Same zone (different location, same zone): $0
        - Same region (different zones, same region): $50
        - Different region, distance <= 200 miles: $150
        - Different region, distance > 200 miles: $0.50/mile
        """
        if pickup_loc_id == dropoff_loc_id:
            return 0.0

        pickup_loc = self.config.locations.get(pickup_loc_id)
        dropoff_loc = self.config.locations.get(dropoff_loc_id)
        if not pickup_loc or not dropoff_loc:
            return 15000  # default $150

        # Same zone -> $0
        if pickup_loc.zone == dropoff_loc.zone:
            return 0.0

        # Same region -> $50
        if pickup_loc.region == dropoff_loc.region:
            return 5000  # $50

        # Different region -> check distance
        distance = self._get_zone_distance(pickup_loc.zone, dropoff_loc.zone)
        if distance <= 200:
            return 15000  # $150 flat
        else:
            return int(distance * 0.50 * 100)  # $0.50/mile in cents

    def _compute_young_driver_surcharge_per_day(self, age: int, vehicle_class: VehicleClass) -> float:
        """Compute young driver surcharge per day in cents."""
        if age >= 25:
            return 0.0
        if 21 <= age <= 24:
            return 2700  # $27/day
        if 18 <= age <= 20:
            if vehicle_class.category in ("E", "C"):
                return 3500  # $35/day
            return -1  # Not allowed
        return -1  # Under 18

    def _compute_additional_driver_surcharge_per_day(self, age: int) -> float:
        """Compute young driver surcharge for additional drivers per day in cents."""
        if age < 25:
            return 1500  # $15/day
        return 0.0

    def _compute_security_deposit(self, vehicle_class: VehicleClass, driver_age: int) -> float:
        """Compute security deposit based on vehicle category."""
        cat = vehicle_class.category
        deposit_map = {
            "M": 20000,   # Mini $200
            "E": 20000,   # Economy $200
            "C": 30000,   # Compact $300
            "I": 30000,   # Intermediate $300
            "S": 40000,   # Standard $400
            "F": 40000,   # Fullsize $400
            "P": 50000,   # Premium $500
            "L": 100000,  # Luxury $1,000
            "O": 150000,  # Oversize $1,500
        }
        base = deposit_map.get(cat, 40000)
        if driver_age < 25:
            base *= 2
        return float(base)

    def _validate_age_for_category(self, age: int, vehicle_class: VehicleClass) -> Optional[str]:
        """Validate driver age against vehicle class restrictions. Returns error string or None."""
        if age < 18:
            return "DRIVER_UNDER_18"
        if age > 99:
            return "DRIVER_OVER_99"
        if vehicle_class.is_elite and age < 25:
            return "DRIVER_AGE_TOO_YOUNG"
        cat = vehicle_class.category
        if age < 21:
            if cat not in ("E", "C"):
                return "DRIVER_AGE_TOO_YOUNG"
        elif age < 25:
            restricted = ("P", "L", "O")
            if cat in restricted:
                return "DRIVER_AGE_TOO_YOUNG"
        return None

    def _generate_booking_reference(self) -> str:
        """Generate a random 8-character alphanumeric booking reference."""
        chars = string.ascii_uppercase + string.digits
        return ''.join(random.choices(chars, k=8))

    def _generate_uuid(self) -> str:
        """Generate a UUID string."""
        return str(uuid.uuid4())

    def _apply_price_fluctuation(self, total: float, fluctuation_pct: float = 0.03) -> float:
        """Apply random price fluctuation. Returns new total."""
        if random.random() < 0.15:
            direction = random.choice([-1, 1])
            return total * (1 + direction * fluctuation_pct)
        return total

    def _compute_cancellation_penalty(self, booking: Booking, now: datetime) -> Dict[str, Any]:
        """Compute cancellation penalty based on time until pickup and payment method.

        For PREPAID: base rate and surcharges are non-refundable (100% penalty).
        Insurance add-ons and equipment extras remain refundable.

        Returns dict with fee, refund, and tier.
        """
        pickup = self._parse_time(booking.pickup_datetime)
        hours_until_pickup = (pickup - now).total_seconds() / 3600

        # Prepaid (Pay Now) non-refundable rates
        if booking.payment_method == "PREPAID":
            # The base amount (non-refundable) = total_gross - insurance_cost - equipment_cost
            # Insurance and equipment are refundable for prepaid bookings
            non_refundable_base = booking.total_gross - booking.insurance_cost - booking.equipment_cost
            refundable_amount = booking.insurance_cost + booking.equipment_cost

            penalty_tier = "PREPAID_NON_REFUNDABLE"
            fee = max(0.0, non_refundable_base)
            refund = min(booking.amount_paid, refundable_amount)
            return {"fee": fee, "refund": refund, "tier": penalty_tier}

        # Standard cancellation policy (PAY_LATER)
        if hours_until_pickup >= 48:
            penalty_tier = "FREE_CANCELLATION"
            fee = 0.0
            refund = booking.amount_paid
        elif hours_until_pickup >= 24:
            penalty_tier = "50_PERCENT_PENALTY"
            fee = booking.total_gross * 0.50
            refund = max(0, booking.amount_paid - fee)
        else:
            penalty_tier = "100_PERCENT_PENALTY"
            fee = booking.total_gross
            refund = 0.0

        return {"fee": fee, "refund": refund, "tier": penalty_tier}

    def _get_vehicle_class_for_offer(self, offer: RentalOffer) -> Optional[VehicleClass]:
        """Get the vehicle class for a rental offer."""
        return self.config.vehicle_classes.get(offer.vehicle_class_code)

    def _check_offer_expired(self, offer: RentalOffer) -> bool:
        """Check if an offer has expired."""
        expires = self._parse_time(offer.expires_at)
        return self._now() > expires

    def _compute_refueling_charge(self, fuel_policy: str, gallons_needed: float = 10.0) -> float:
        """Compute refueling charge if fuel policy is FULL_TO_FULL and tank is not returned full.

        Args:
            fuel_policy: The fuel policy of the rental.
            gallons_needed: Estimated gallons required to fill the tank.

        Returns:
            Refueling charge in cents ($8.00/gallon).
        """
        if fuel_policy == "FULL_TO_FULL" and gallons_needed > 0:
            return int(gallons_needed * self.config.refueling_charge_per_gallon)
        return 0.0

    def _compute_late_return_fee(self, actual_dropoff: datetime, scheduled_dropoff: datetime) -> Dict[str, Any]:
        """Compute late return fee based on how late the vehicle is returned.

        - 30 to 90 minutes late: additional half-day charge
        - More than 90 minutes late: full extra day + $12 late-processing fee

        Args:
            actual_dropoff: Actual return date/time.
            scheduled_dropoff: Scheduled dropoff date/time.

        Returns:
            Dictionary with late minutes, additional days, and fee in cents.
        """
        late_seconds = (actual_dropoff - scheduled_dropoff).total_seconds()
        late_minutes = late_seconds / 60

        if late_minutes <= 30:
            return {"late_minutes": late_minutes, "additional_days": 0, "fee": 0.0}

        if late_minutes <= 90:
            return {"late_minutes": late_minutes, "additional_days": 0.5, "fee": None}

        return {"late_minutes": late_minutes, "additional_days": 1, "flat_fee": 1200}

    def _requires_cross_border_pass(self, pickup_loc_id: int, dropoff_loc_id: int) -> bool:
        """Check if cross-border travel is involved (different country codes)."""
        pickup_loc = self.config.locations.get(pickup_loc_id)
        dropoff_loc = self.config.locations.get(dropoff_loc_id)
        if not pickup_loc or not dropoff_loc:
            return False
        return pickup_loc.country_code != dropoff_loc.country_code

    # ------------------------------------------------------------------
    # Agent Tools
    # ------------------------------------------------------------------

    @tool
    def search_vehicles(self, pickup_location: str, dropoff_location: Optional[str] = None,
                        pickup_datetime: str = "", dropoff_datetime: str = "",
                        driver_age: int = 30, vendor_codes: Optional[List[str]] = None,
                        acriss_category: Optional[str] = None,
                        max_daily_rate: Optional[int] = None,
                        currency: str = "USD", max_results: int = 50) -> dict:
        """Search for available rental vehicles at a location for given dates.

        Args:
            pickup_location: Location code (airport IATA, location_code, or location_id).
            dropoff_location: Dropoff location for one-way rentals (defaults to same as pickup).
            pickup_datetime: Pickup date and time (ISO 8601).
            dropoff_datetime: Dropoff date and time (ISO 8601).
            driver_age: Age of primary driver.
            vendor_codes: Filter to specific vendors (max 5).
            acriss_category: Filter by vehicle category (first ACRISS char).
            max_daily_rate: Maximum daily rate in cents.
            currency: Currency for pricing.
            max_results: Max offers to return (1-200).

        Returns:
            Dictionary with list of offers and diagnostic info.
        """
        if driver_age < 18 or driver_age > 99:
            return {"error": "INVALID_DRIVER_AGE", "message": "Driver age must be between 18 and 99"}

        pickup_loc = self._resolve_location(pickup_location)
        if not pickup_loc:
            return {"error": "LOCATION_NOT_FOUND", "message": f"Pickup location '{pickup_location}' not found"}

        if not dropoff_location:
            dropoff_location = pickup_location
        dropoff_loc = self._resolve_location(dropoff_location)
        if not dropoff_loc:
            return {"error": "LOCATION_NOT_FOUND", "message": f"Dropoff location '{dropoff_location}' not found"}

        if not pickup_datetime or not dropoff_datetime:
            return {"error": "MISSING_DATES", "message": "Both pickup_datetime and dropoff_datetime are required"}

        rental_days = self._compute_rental_days(pickup_datetime, dropoff_datetime)
        rental_hours = self._compute_rental_hours(pickup_datetime, dropoff_datetime)

        if rental_hours < 24:
            return {"error": "MINIMUM_RENTAL_PERIOD", "message": "Minimum rental period is 24 hours"}
        if rental_days > 90:
            return {"error": "MAXIMUM_RENTAL_PERIOD", "message": "Maximum rental period is 90 days"}

        max_results = min(max(1, max_results), 200)

        vendor_filter = None
        if vendor_codes:
            vendor_filter = set(vc.upper() for vc in vendor_codes[:5])

        offers = []
        now = self._now()
        expires_at = self._format_time(now + timedelta(minutes=30))

        active_vendors = [v for v in self.config.vendors.values() if v.is_active]
        if vendor_filter:
            active_vendors = [v for v in active_vendors if v.vendor_code.upper() in vendor_filter]

        active_classes = list(self.config.vehicle_classes.values())

        if acriss_category:
            active_classes = [vc for vc in active_classes if vc.category == acriss_category.upper()]

        valid_classes = []
        for vc in active_classes:
            error = self._validate_age_for_category(driver_age, vc)
            if error is None:
                valid_classes.append(vc)
        active_classes = valid_classes

        for vendor in active_vendors:
            vendor_locations = [loc for loc_id, loc in self.config.locations.items()
                                if loc.vendor_code == vendor.vendor_code and loc.is_active]

            vendor_pickup = None
            for loc in vendor_locations:
                if loc.location_id == pickup_loc.location_id or loc.location_code == pickup_loc.location_code:
                    vendor_pickup = loc
                    break
            if not vendor_pickup:
                continue

            vendor_dropoff = None
            for loc in vendor_locations:
                if loc.location_id == dropoff_loc.location_id or loc.location_code == dropoff_loc.location_code:
                    vendor_dropoff = loc
                    break
            if not vendor_dropoff:
                vendor_dropoff = vendor_pickup

            for vc in active_classes:
                allotment_key = f"{vendor_pickup.location_id}_{vc.acriss_code}"
                available = self.config.vehicle_allotments.get(allotment_key, 0)
                if available <= 0:
                    continue

                if rental_days < vc.min_rental_days:
                    continue

                base_rate = self.config.default_daily_rates.get(vc.acriss_code, 5000)
                base_rate = self._apply_price_fluctuation(base_rate, 0.03)

                if max_daily_rate and base_rate > max_daily_rate:
                    continue

                total_base = base_rate * rental_days

                young_surcharge_per_day = self._compute_young_driver_surcharge_per_day(driver_age, vc)
                if young_surcharge_per_day < 0:
                    continue

                young_surcharge_total = young_surcharge_per_day * rental_days
                drop_fee = self._compute_one_way_drop_fee(vendor_pickup.location_id, vendor_dropoff.location_id)

                taxable = total_base + young_surcharge_total
                taxes = taxable * self.config.tax_rate
                total_inclusive = total_base + young_surcharge_total + drop_fee + int(taxes)

                deposit = self._compute_security_deposit(vc, driver_age)

                avail_insurance = []
                for icode, ins in self.config.insurance_options.items():
                    if driver_age >= ins.min_driver_age:
                        avail_insurance.append(icode)

                avail_equipment = list(self.config.equipment_extras.keys())

                offer_id = self._generate_uuid()
                offer_token = self._generate_uuid()

                offer = RentalOffer(
                    offer_id=offer_id,
                    vehicle_class_code=vc.acriss_code,
                    vendor_code=vendor.vendor_code,
                    pickup_location_id=vendor_pickup.location_id,
                    dropoff_location_id=vendor_dropoff.location_id,
                    pickup_datetime=pickup_datetime,
                    dropoff_datetime=dropoff_datetime,
                    daily_rate=base_rate,
                    total_base_rate=total_base,
                    total_taxes_fees=float(taxes),
                    total_inclusive=total_inclusive,
                    currency=currency,
                    fuel_policy="FULL_TO_FULL",
                    offer_token=offer_token,
                    expires_at=expires_at,
                    is_recheck_required=False,
                    available_insurance=avail_insurance,
                    available_equipment=avail_equipment,
                    security_deposit=deposit,
                )

                self.config.rental_offers[offer_id] = offer
                offers.append(offer)

                if len(offers) >= max_results:
                    break

            if len(offers) >= max_results:
                break

        return {
            "offers": [o.model_dump() for o in offers],
            "count": len(offers),
            "pickup_location": pickup_loc.model_dump(),
            "dropoff_location": dropoff_loc.model_dump(),
            "rental_days": rental_days,
        }

    @tool
    def get_vehicle_details(self, offer_id: str) -> dict:
        """Get full details and policies for a specific offer.

        Args:
            offer_id: Offer from search_vehicles.

        Returns:
            Dictionary with enriched offer details, including location hours, extras, insurance, and cancellation policy.
        """
        offer = self.config.rental_offers.get(offer_id)
        if not offer:
            return {"error": "OFFER_NOT_FOUND", "message": f"Offer '{offer_id}' not found"}

        if self._check_offer_expired(offer):
            return {"error": "OFFER_EXPIRED", "message": "This offer has expired"}

        vehicle_class = self._get_vehicle_class_for_offer(offer)
        pickup_loc = self.config.locations.get(offer.pickup_location_id)
        dropoff_loc = self.config.locations.get(offer.dropoff_location_id)
        vendor = self.config.vendors.get(offer.vendor_code)

        details = offer.model_dump()

        if vehicle_class:
            details["vehicle_class"] = vehicle_class.model_dump()
        if pickup_loc:
            details["pickup_location_details"] = pickup_loc.model_dump()
        if dropoff_loc:
            details["dropoff_location_details"] = dropoff_loc.model_dump()
        if vendor:
            details["vendor_details"] = vendor.model_dump()

        insurance_details = []
        for code in offer.available_insurance:
            ins = self.config.insurance_options.get(code)
            if ins:
                insurance_details.append(ins.model_dump())
        details["available_insurance_details"] = insurance_details

        equipment_details = []
        for code in offer.available_equipment:
            eq = self.config.equipment_extras.get(code)
            if eq:
                equipment_details.append(eq.model_dump())
        details["available_equipment_details"] = equipment_details

        details["cancellation_policy"] = {
            "standard": "Free cancellation more than 48 hours before pickup. 50% penalty between 24-48 hours. 100% penalty less than 24 hours.",
            "prepaid": "Prepaid (Pay Now) non-refundable rates incur 100% penalty on base rate and surcharges. Insurance add-ons and equipment extras remain refundable."
        }
        details["security_deposit"] = offer.security_deposit

        rental_days = self._compute_rental_days(offer.pickup_datetime, offer.dropoff_datetime)
        details["rental_days"] = rental_days

        details["one_way_drop_fee"] = self._compute_one_way_drop_fee(offer.pickup_location_id, offer.dropoff_location_id)

        return details

    @tool
    def check_rate(self, offer_id: str) -> dict:
        """Re-validate pricing and availability before booking.

        Args:
            offer_id: Offer to re-check.

        Returns:
            Dictionary with updated pricing, availability status, and whether booking is possible.
        """
        offer = self.config.rental_offers.get(offer_id)
        if not offer:
            return {"error": "OFFER_NOT_FOUND", "message": f"Offer '{offer_id}' not found"}

        if self._check_offer_expired(offer):
            return {"error": "OFFER_EXPIRED", "message": "This offer has expired and cannot be booked"}

        if random.random() < 0.10:
            return {"error": "VEHICLE_SOLDOUT", "message": "The vehicle is no longer available for this date/location", "available": False}

        new_daily_rate = offer.daily_rate
        if random.random() < 0.15:
            fluctuation = random.uniform(-0.05, 0.05)
            new_daily_rate = offer.daily_rate * (1 + fluctuation)

        rental_days = self._compute_rental_days(offer.pickup_datetime, offer.dropoff_datetime)
        new_total_base = new_daily_rate * rental_days
        new_taxes = new_total_base * self.config.tax_rate
        new_total = new_total_base + int(new_taxes)

        return {
            "available": True,
            "offer_id": offer_id,
            "original_total": offer.total_inclusive,
            "new_daily_rate": new_daily_rate,
            "new_total_base": new_total_base,
            "new_total_inclusive": new_total,
            "currency": offer.currency,
            "pricing_changed": abs(new_total - offer.total_inclusive) > 1,
        }

    @tool
    def create_booking(self, offer_id: str, primary_driver: dict,
                       additional_drivers: Optional[List[dict]] = None,
                       insurance_selections: Optional[List[str]] = None,
                       equipment_selections: Optional[List[dict]] = None,
                       payment_type: str = "PAY_LATER",
                       tolerance: float = 2.0) -> dict:
        """Reserve the vehicle and create a confirmed booking.

        Args:
            offer_id: Valid, non-expired offer.
            primary_driver: Primary renter details (first_name, last_name, date_of_birth, etc.).
            additional_drivers: Additional driver details (max 2).
            insurance_selections: Selected supplemental insurance codes.
            equipment_selections: Selected extras as [{equipment_code, quantity}].
            payment_type: PREPAID or PAY_LATER.
            tolerance: Acceptable price increase % (0.0-10.0).

        Returns:
            Dictionary with booking confirmation and details.
        """
        offer = self.config.rental_offers.get(offer_id)
        if not offer:
            return {"error": "OFFER_NOT_FOUND", "message": f"Offer '{offer_id}' not found"}

        if self._check_offer_expired(offer):
            return {"error": "OFFER_EXPIRED", "message": "This offer has expired and cannot be booked"}

        tolerance = max(0.0, min(10.0, tolerance))

        required_fields = ["first_name", "last_name", "date_of_birth", "driver_license_number", "driver_license_country"]
        for field in required_fields:
            if field not in primary_driver:
                return {"error": "MISSING_FIELD", "message": f"Primary driver missing required field: {field}"}

        primary_driver_id = self._generate_uuid()
        primary_driver_obj = Driver(
            driver_id=primary_driver_id,
            first_name=primary_driver["first_name"],
            last_name=primary_driver["last_name"],
            date_of_birth=primary_driver["date_of_birth"],
            driver_license_number=primary_driver["driver_license_number"],
            driver_license_country=primary_driver["driver_license_country"],
            is_primary=True,
        )
        self.config.drivers[primary_driver_id] = primary_driver_obj

        primary_age = self._driver_age_from_dob(primary_driver_obj.date_of_birth)
        if primary_age < 18 or primary_age > 99:
            return {"error": "INVALID_DRIVER_AGE", "message": "Driver age must be between 18 and 99"}

        vehicle_class = self._get_vehicle_class_for_offer(offer)
        if not vehicle_class:
            return {"error": "VEHICLE_CLASS_NOT_FOUND"}

        age_error = self._validate_age_for_category(primary_age, vehicle_class)
        if age_error:
            return {"error": age_error, "message": "Driver age does not meet requirements for this vehicle class"}

        additional_driver_ids = []
        additional_driver_objects = []
        if additional_drivers:
            if len(additional_drivers) > 2:
                return {"error": "TOO_MANY_DRIVERS", "message": "Maximum of 2 additional drivers allowed"}

            for add_driver in additional_drivers:
                for field in required_fields:
                    if field not in add_driver:
                        return {"error": "MISSING_FIELD", "message": f"Additional driver missing required field: {field}"}

                add_driver_id = self._generate_uuid()
                add_driver_obj = Driver(
                    driver_id=add_driver_id,
                    first_name=add_driver["first_name"],
                    last_name=add_driver["last_name"],
                    date_of_birth=add_driver["date_of_birth"],
                    driver_license_number=add_driver["driver_license_number"],
                    driver_license_country=add_driver["driver_license_country"],
                    is_primary=False,
                )
                self.config.drivers[add_driver_id] = add_driver_obj
                additional_driver_ids.append(add_driver_id)
                additional_driver_objects.append(add_driver_obj)

        rental_days = self._compute_rental_days(offer.pickup_datetime, offer.dropoff_datetime)
        rental_hours = self._compute_rental_hours(offer.pickup_datetime, offer.dropoff_datetime)

        if rental_hours < 24:
            return {"error": "MINIMUM_RENTAL_PERIOD", "message": "Minimum rental period is 24 hours"}
        if rental_days > 90:
            return {"error": "MAXIMUM_RENTAL_PERIOD", "message": "Maximum rental period is 90 days"}
        if rental_days < vehicle_class.min_rental_days:
            return {"error": "MINIMUM_RENTAL_DAYS", "message": f"This vehicle class requires a minimum of {vehicle_class.min_rental_days} days"}

        # Cross-border check: if pickup and dropoff are in different countries, CBF is required
        is_cross_border = self._requires_cross_border_pass(offer.pickup_location_id, offer.dropoff_location_id)
        if is_cross_border:
            cbf_selected = False
            if equipment_selections:
                for sel in equipment_selections:
                    if sel.get("equipment_code") == "CBF":
                        cbf_selected = True
                        break
            if not cbf_selected:
                return {"error": "CROSS_BORDER_REQUIRED",
                        "message": "Cross Border Fee Pass (CBF) is required for rentals that cross international borders."}

        # Re-price
        new_daily_rate = offer.daily_rate
        if random.random() < 0.15:
            fluctuation = random.uniform(-0.05, 0.05)
            new_daily_rate = offer.daily_rate * (1 + fluctuation)

        new_total_base = new_daily_rate * rental_days

        if new_total_base > offer.total_base_rate:
            pct_increase = ((new_total_base - offer.total_base_rate) / offer.total_base_rate) * 100
            if pct_increase > tolerance:
                return {"error": "PRICE_CHANGED",
                        "message": f"Price has increased by {pct_increase:.2f}% which exceeds your tolerance of {tolerance}%",
                        "original_price": offer.total_inclusive,
                        "new_price": new_total_base + int(new_total_base * self.config.tax_rate)}

        young_surcharge_per_day = self._compute_young_driver_surcharge_per_day(primary_age, vehicle_class)
        young_surcharge_total = young_surcharge_per_day * rental_days

        add_driver_surcharge_total = 0.0
        for add_driver in additional_driver_objects:
            add_age = self._driver_age_from_dob(add_driver.date_of_birth)
            surcharge = self._compute_additional_driver_surcharge_per_day(add_age)
            add_driver_surcharge_total += surcharge * rental_days

        drop_fee = self._compute_one_way_drop_fee(offer.pickup_location_id, offer.dropoff_location_id)

        # Process insurance selections
        selected_insurance = []
        insurance_cost = 0.0
        effective_deductible = 50000  # Default CDW deductible (included in rate)

        if insurance_selections:
            for code in insurance_selections:
                ins = self.config.insurance_options.get(code)
                if not ins:
                    return {"error": "INSURANCE_NOT_FOUND", "message": f"Insurance '{code}' not found"}

                # SCDW-specific check before generic age check
                if code == "SCDW" and primary_age < 25:
                    return {"error": "SCDW_AGE_RESTRICTION", "message": "Super CDW requires driver age 25+"}

                if primary_age < ins.min_driver_age:
                    return {"error": "INSURANCE_AGE_RESTRICTION", "message": f"Driver does not meet age requirement for {code}"}

                selected_insurance.append(code)
                insurance_cost += ins.daily_rate * rental_days if ins.daily_rate > 0 else ins.trip_rate

                # SCDW reduces CDW deductible to zero
                if code == "SCDW":
                    effective_deductible = 0

        # Process equipment selections
        selected_equipment = []
        equipment_cost = 0.0
        equipment_quantities = {}
        if equipment_selections:
            for selection in equipment_selections:
                code = selection.get("equipment_code", "")
                qty = selection.get("quantity", 1)
                eq = self.config.equipment_extras.get(code)
                if not eq:
                    return {"error": "EQUIPMENT_NOT_FOUND", "message": f"Equipment '{code}' not found"}
                if qty > eq.max_quantity_per_booking:
                    return {"error": "EQUIPMENT_QUANTITY_EXCEEDED", "message": f"Maximum {eq.max_quantity_per_booking} units of {code} per booking"}

                if code in equipment_quantities:
                    equipment_quantities[code] += qty
                else:
                    equipment_quantities[code] = qty

                if equipment_quantities.get(code, 0) > eq.max_quantity_per_booking:
                    return {"error": "EQUIPMENT_QUANTITY_EXCEEDED", "message": f"Maximum {eq.max_quantity_per_booking} units of {code} per booking"}

                if code == "CSB" and equipment_quantities.get("CSB", 0) > 2:
                    return {"error": "EQUIPMENT_LIMIT", "message": "Maximum 2 child seats per booking"}
                if code in ("NAV", "SRK", "WIF") and equipment_quantities.get(code, 0) > 1:
                    return {"error": "EQUIPMENT_LIMIT", "message": f"Maximum 1 {eq.name} per booking"}

                selected_equipment.append({"equipment_code": code, "quantity": qty})

                if eq.price_type == "PER_DAY":
                    equipment_cost += eq.daily_price * qty * rental_days
                elif eq.price_type == "PER_RENTAL":
                    equipment_cost += eq.daily_price * qty
                else:
                    equipment_cost += eq.daily_price * qty

        # Check allotment
        allotment_key = f"{offer.pickup_location_id}_{offer.vehicle_class_code}"
        available = self.config.vehicle_allotments.get(allotment_key, 0)
        if available <= 0:
            return {"error": "VEHICLE_SOLDOUT", "message": "This vehicle class is no longer available at this location"}

        # Compute total
        total_base = new_total_base
        total_surcharges = young_surcharge_total + add_driver_surcharge_total
        total_taxes_fees = (total_base + total_surcharges) * self.config.tax_rate
        total_gross = total_base + total_surcharges + drop_fee + insurance_cost + equipment_cost + int(total_taxes_fees)

        deposit = self._compute_security_deposit(vehicle_class, primary_age)

        booking_id = self._generate_uuid()
        booking_reference = self._generate_booking_reference()
        now = self._now()

        amount_paid = total_gross if payment_type == "PREPAID" else 0.0

        booking = Booking(
            booking_id=booking_id,
            booking_reference=booking_reference,
            status="CONFIRMED",
            offer_id=offer_id,
            vendor_code=offer.vendor_code,
            pickup_datetime=offer.pickup_datetime,
            dropoff_datetime=offer.dropoff_datetime,
            pickup_location_id=offer.pickup_location_id,
            dropoff_location_id=offer.dropoff_location_id,
            primary_driver_id=primary_driver_id,
            additional_driver_ids=additional_driver_ids,
            vehicle_class_code=offer.vehicle_class_code,
            insurance_selections=selected_insurance,
            equipment_selections=selected_equipment,
            total_gross=total_gross,
            amount_paid=amount_paid,
            currency=offer.currency,
            payment_method=payment_type,
            security_deposit_hold=deposit,
            fuel_policy=offer.fuel_policy,
            young_driver_surcharge=young_surcharge_total,
            one_way_drop_fee=drop_fee,
            insurance_cost=insurance_cost,
            equipment_cost=equipment_cost,
            effective_deductible=effective_deductible,
            created_at=self._format_time(now),
        )

        self.config.bookings[booking_id] = booking
        self.config.vehicle_allotments[allotment_key] = max(0, available - 1)

        return {
            "success": True,
            "booking_id": booking_id,
            "booking_reference": booking_reference,
            "status": "CONFIRMED",
            "total_gross": total_gross,
            "amount_paid": amount_paid,
            "currency": offer.currency,
            "payment_method": payment_type,
            "effective_deductible": effective_deductible,
            "primary_driver": {
                "driver_id": primary_driver_id,
                "first_name": primary_driver_obj.first_name,
                "last_name": primary_driver_obj.last_name,
            },
            "price_breakdown": {
                "base_rate": total_base,
                "young_driver_surcharge": young_surcharge_total,
                "additional_driver_surcharge": add_driver_surcharge_total,
                "one_way_drop_fee": drop_fee,
                "insurance": insurance_cost,
                "equipment": equipment_cost,
                "taxes_fees": int(total_taxes_fees),
                "total_gross": total_gross,
            },
        }

    @tool
    def get_booking(self, booking_reference: str) -> dict:
        """Retrieve full booking details by booking reference or UUID.

        Args:
            booking_reference: Booking reference code or UUID.

        Returns:
            Dictionary with booking details, including driver info and refueling/late-return estimates.
        """
        booking = None
        for b in self.config.bookings.values():
            if b.booking_reference == booking_reference or b.booking_id == booking_reference:
                booking = b
                break

        if not booking:
            return {"error": "BOOKING_NOT_FOUND", "message": f"Booking '{booking_reference}' not found"}

        result = booking.model_dump()

        primary_driver = self.config.drivers.get(booking.primary_driver_id)
        if primary_driver:
            result["primary_driver"] = primary_driver.model_dump()

        result["additional_drivers"] = []
        for did in booking.additional_driver_ids:
            d = self.config.drivers.get(did)
            if d:
                result["additional_drivers"].append(d.model_dump())

        pickup_loc = self.config.locations.get(booking.pickup_location_id)
        dropoff_loc = self.config.locations.get(booking.dropoff_location_id)
        if pickup_loc:
            result["pickup_location"] = pickup_loc.model_dump()
        if dropoff_loc:
            result["dropoff_location"] = dropoff_loc.model_dump()

        result["estimated_refueling_charge"] = self._compute_refueling_charge(booking.fuel_policy, 10.0)

        return result

    @tool
    def list_bookings(self, status: Optional[str] = None,
                      vendor_code: Optional[str] = None,
                      pickup_date_from: Optional[str] = None,
                      pickup_date_to: Optional[str] = None,
                      from_index: int = 1, to_index: int = 20) -> dict:
        """List bookings with optional filters and pagination.

        Args:
            status: Filter by booking status.
            vendor_code: Filter by vendor.
            pickup_date_from: Min pickup date (YYYY-MM-DD).
            pickup_date_to: Max pickup date (YYYY-MM-DD).
            from_index: Pagination start index (1-based).
            to_index: Pagination end index.

        Returns:
            Dictionary with filtered bookings list and pagination info.
        """
        results = []

        for b in self.config.bookings.values():
            if status and b.status != status:
                continue
            if vendor_code and b.vendor_code != vendor_code:
                continue
            if pickup_date_from:
                pickup_date = b.pickup_datetime[:10]
                if pickup_date < pickup_date_from:
                    continue
            if pickup_date_to:
                pickup_date = b.pickup_datetime[:10]
                if pickup_date > pickup_date_to:
                    continue
            results.append(b)

        results.sort(key=lambda x: x.created_at, reverse=True)

        total = len(results)
        from_idx = max(0, from_index - 1)
        to_idx = min(to_index, total)

        page = results[from_idx:to_idx]

        return {
            "bookings": [b.model_dump() for b in page],
            "total": total,
            "from": from_index,
            "to": to_idx,
            "returned": len(page),
        }

    @tool
    def modify_booking(self, booking_reference: str, mode: str = "SIMULATION",
                       changes: Optional[dict] = None) -> dict:
        """Modify a booking (dates, location, equipment, insurance). Cannot change driver.

        Args:
            booking_reference: Booking to modify.
            mode: SIMULATION or UPDATE.
            changes: Fields to change: pickup_datetime, dropoff_datetime, pickup_location,
                     dropoff_location, insurance_selections, equipment_selections.

        Returns:
            Dictionary with modification results or simulation preview.
        """
        booking = None
        for b in self.config.bookings.values():
            if b.booking_reference == booking_reference or b.booking_id == booking_reference:
                booking = b
                break

        if not booking:
            return {"error": "BOOKING_NOT_FOUND", "message": f"Booking '{booking_reference}' not found"}

        now = self._now()
        pickup = self._parse_time(booking.pickup_datetime)
        hours_until_pickup = (pickup - now).total_seconds() / 3600

        if hours_until_pickup < 24:
            return {"error": "MODIFICATION_WINDOW_CLOSED",
                    "message": "Modifications must be made at least 24 hours before scheduled pickup"}

        if not changes:
            return {"error": "NO_CHANGES", "message": "No changes specified"}

        if "primary_driver" in changes or "additional_drivers" in changes:
            return {"error": "CANNOT_CHANGE_DRIVER", "message": "Driver information cannot be changed via modification"}

        new_pickup = changes.get("pickup_datetime", booking.pickup_datetime)
        new_dropoff = changes.get("dropoff_datetime", booking.dropoff_datetime)
        new_pickup_loc = changes.get("pickup_location", str(booking.pickup_location_id))
        new_dropoff_loc = changes.get("dropoff_location", str(booking.dropoff_location_id))
        new_insurance = changes.get("insurance_selections", booking.insurance_selections)
        new_equipment = changes.get("equipment_selections", booking.equipment_selections)

        if isinstance(new_pickup_loc, str):
            pickup_loc_obj = self._resolve_location(new_pickup_loc)
            if not pickup_loc_obj:
                return {"error": "LOCATION_NOT_FOUND", "message": f"Pickup location '{new_pickup_loc}' not found"}
            new_pickup_loc_id = pickup_loc_obj.location_id
        else:
            new_pickup_loc_id = new_pickup_loc

        if isinstance(new_dropoff_loc, str):
            dropoff_loc_obj = self._resolve_location(new_dropoff_loc)
            if not dropoff_loc_obj:
                return {"error": "LOCATION_NOT_FOUND", "message": f"Dropoff location '{new_dropoff_loc}' not found"}
            new_dropoff_loc_id = dropoff_loc_obj.location_id
        else:
            new_dropoff_loc_id = new_dropoff_loc

        rental_days = self._compute_rental_days(new_pickup, new_dropoff)
        rental_hours = self._compute_rental_hours(new_pickup, new_dropoff)

        if rental_hours < 24:
            return {"error": "MINIMUM_RENTAL_PERIOD", "message": "Minimum rental period is 24 hours"}
        if rental_days > 90:
            return {"error": "MAXIMUM_RENTAL_PERIOD", "message": "Maximum rental period is 90 days"}

        vehicle_class = self.config.vehicle_classes.get(booking.vehicle_class_code)
        if not vehicle_class:
            return {"error": "VEHICLE_CLASS_NOT_FOUND"}

        if rental_days < vehicle_class.min_rental_days:
            return {"error": "MINIMUM_RENTAL_DAYS", "message": f"This vehicle class requires a minimum of {vehicle_class.min_rental_days} days"}

        allotment_key = f"{new_pickup_loc_id}_{booking.vehicle_class_code}"
        available = self.config.vehicle_allotments.get(allotment_key, 0)
        if available <= 0:
            return {"error": "VEHICLE_SOLDOUT", "message": "Vehicle class not available at the new pickup location"}

        base_rate = self.config.default_daily_rates.get(booking.vehicle_class_code, 5000)
        new_total_base = base_rate * rental_days

        primary_driver = self.config.drivers.get(booking.primary_driver_id)
        if not primary_driver:
            return {"error": "DRIVER_NOT_FOUND"}
        primary_age = self._driver_age_from_dob(primary_driver.date_of_birth)

        young_surcharge_per_day = self._compute_young_driver_surcharge_per_day(primary_age, vehicle_class)
        young_surcharge_total = young_surcharge_per_day * rental_days

        add_driver_surcharge_total = 0.0
        for did in booking.additional_driver_ids:
            add_driver = self.config.drivers.get(did)
            if add_driver:
                add_age = self._driver_age_from_dob(add_driver.date_of_birth)
                surcharge = self._compute_additional_driver_surcharge_per_day(add_age)
                add_driver_surcharge_total += surcharge * rental_days

        drop_fee = self._compute_one_way_drop_fee(new_pickup_loc_id, new_dropoff_loc_id)

        insurance_cost = 0.0
        if isinstance(new_insurance, list):
            for code in new_insurance:
                ins = self.config.insurance_options.get(code)
                if ins:
                    insurance_cost += ins.daily_rate * rental_days if ins.daily_rate > 0 else ins.trip_rate

        equipment_cost = 0.0
        if isinstance(new_equipment, list):
            for sel in new_equipment:
                code = sel.get("equipment_code", "") if isinstance(sel, dict) else sel
                qty = sel.get("quantity", 1) if isinstance(sel, dict) else 1
                eq = self.config.equipment_extras.get(code)
                if eq:
                    if eq.price_type == "PER_DAY":
                        equipment_cost += eq.daily_price * qty * rental_days
                    elif eq.price_type == "PER_RENTAL":
                        equipment_cost += eq.daily_price * qty
                    else:
                        equipment_cost += eq.daily_price * qty

        taxable = new_total_base + young_surcharge_total + add_driver_surcharge_total
        taxes = taxable * self.config.tax_rate

        new_total = new_total_base + young_surcharge_total + add_driver_surcharge_total + drop_fee + insurance_cost + equipment_cost + int(taxes)

        if mode == "SIMULATION":
            return {
                "mode": "SIMULATION",
                "original_total": booking.total_gross,
                "new_total": new_total,
                "difference": new_total - booking.total_gross,
                "price_breakdown": {
                    "base_rate": new_total_base,
                    "young_driver_surcharge": young_surcharge_total,
                    "additional_driver_surcharge": add_driver_surcharge_total,
                    "one_way_drop_fee": drop_fee,
                    "insurance": insurance_cost,
                    "equipment": equipment_cost,
                    "taxes_fees": int(taxes),
                    "total": new_total,
                },
                "changes": changes,
                "can_proceed": True,
            }

        booking.pickup_datetime = new_pickup
        booking.dropoff_datetime = new_dropoff
        booking.pickup_location_id = new_pickup_loc_id
        booking.dropoff_location_id = new_dropoff_loc_id
        booking.insurance_selections = new_insurance if isinstance(new_insurance, list) else booking.insurance_selections
        booking.equipment_selections = new_equipment if isinstance(new_equipment, list) else booking.equipment_selections
        booking.total_gross = new_total
        booking.one_way_drop_fee = drop_fee
        booking.young_driver_surcharge = young_surcharge_total
        booking.insurance_cost = insurance_cost
        booking.equipment_cost = equipment_cost

        return {
            "mode": "UPDATE",
            "success": True,
            "booking_reference": booking.booking_reference,
            "new_total": new_total,
            "message": "Booking has been updated successfully",
        }

    @tool
    def cancel_booking(self, booking_reference: str, mode: str = "SIMULATION",
                       confirm: bool = False) -> dict:
        """Cancel a booking and process refund.

        Args:
            booking_reference: Booking to cancel.
            mode: SIMULATION or CANCELLATION.
            confirm: Must be true for CANCELLATION mode.

        Returns:
            Dictionary with cancellation details or simulation preview.
        """
        booking = None
        for b in self.config.bookings.values():
            if b.booking_reference == booking_reference or b.booking_id == booking_reference:
                booking = b
                break

        if not booking:
            return {"error": "BOOKING_NOT_FOUND", "message": f"Booking '{booking_reference}' not found"}

        if booking.status in ("CANCELLED", "COMPLETED", "NO_SHOW"):
            return {"error": "BOOKING_NOT_CANCELLABLE", "message": f"Booking is already {booking.status}"}

        now = self._now()
        penalty_info = self._compute_cancellation_penalty(booking, now)

        quote_id = self._generate_uuid()
        expires_at = self._format_time(now + timedelta(minutes=15))

        quote = CancellationQuote(
            quote_id=quote_id,
            booking_id=booking.booking_id,
            cancellation_fee=penalty_info["fee"],
            refund_amount=penalty_info["refund"],
            penalty_tier_applied=penalty_info["tier"],
            expires_at=expires_at,
            created_at=self._format_time(now),
        )

        self.config.cancellation_quotes[quote_id] = quote

        if mode == "SIMULATION":
            return {
                "mode": "SIMULATION",
                "booking_reference": booking.booking_reference,
                "cancellation_fee": penalty_info["fee"],
                "refund_amount": penalty_info["refund"],
                "penalty_tier": penalty_info["tier"],
                "quote_id": quote_id,
                "expires_at": expires_at,
                "message": "Cancellation quote generated. Use mode=CANCELLATION with confirm=true to proceed.",
            }

        if not confirm:
            return {"error": "CONFIRMATION_REQUIRED", "message": "Set confirm=true to proceed with cancellation"}

        if now > self._parse_time(expires_at):
            return {"error": "QUOTE_EXPIRED", "message": "Cancellation quote has expired. Please request a new simulation."}

        booking.status = "CANCELLED"

        allotment_key = f"{booking.pickup_location_id}_{booking.vehicle_class_code}"
        current = self.config.vehicle_allotments.get(allotment_key, 0)
        self.config.vehicle_allotments[allotment_key] = current + 1

        return {
            "mode": "CANCELLATION",
            "success": True,
            "booking_reference": booking.booking_reference,
            "cancellation_fee": penalty_info["fee"],
            "refund_amount": penalty_info["refund"],
            "penalty_tier": penalty_info["tier"],
            "status": "CANCELLED",
            "message": "Booking has been cancelled successfully",
        }

    @tool
    def get_supplier_confirmation(self, booking_reference: str) -> dict:
        """Retrieve the vendor's confirmation number (simulated async).

        Args:
            booking_reference: Booking UUID or reference.

        Returns:
            Dictionary with supplier confirmation status.
        """
        booking = None
        for b in self.config.bookings.values():
            if b.booking_reference == booking_reference or b.booking_id == booking_reference:
                booking = b
                break

        if not booking:
            return {"error": "BOOKING_NOT_FOUND", "message": f"Booking '{booking_reference}' not found"}

        statuses = ["CONFIRMED", "CONFIRMED", "CONFIRMED", "PENDING", "PENDING"]
        status = random.choice(statuses)

        result = {
            "booking_reference": booking.booking_reference,
            "vendor_code": booking.vendor_code,
            "supplier_confirmation_status": status,
        }

        if status == "CONFIRMED":
            supplier_ref = ''.join(random.choices(string.ascii_uppercase + string.digits, k=8))
            result["supplier_confirmation_number"] = supplier_ref
            result["message"] = "Booking has been confirmed by the supplier"
        elif status == "PENDING":
            result["message"] = "Awaiting supplier confirmation. Please try again later."
        else:
            result["message"] = "Supplier confirmation failed. Please contact customer service."

        return result

    @tool
    def return_vehicle(self, booking_reference: str, actual_dropoff_datetime: str,
                       gallons_needed: float = 0.0, late_return: bool = False) -> dict:
        """Process a vehicle return and compute any additional charges.

        Calculates refueling charges (if FULL_TO_FULL policy and tank not full)
        and late-return fees.

        Args:
            booking_reference: Booking to process return for.
            actual_dropoff_datetime: ISO 8601 datetime of actual return.
            gallons_needed: Estimated gallons to refill (0 if returned full).
            late_return: Whether the vehicle was returned late (True) or on time (False).

        Returns:
            Dictionary with return summary including additional charges.
        """
        booking = None
        for b in self.config.bookings.values():
            if b.booking_reference == booking_reference or b.booking_id == booking_reference:
                booking = b
                break

        if not booking:
            return {"error": "BOOKING_NOT_FOUND", "message": f"Booking '{booking_reference}' not found"}

        if booking.status == "CANCELLED":
            return {"error": "BOOKING_CANCELLED", "message": "This booking has been cancelled"}

        if booking.status == "COMPLETED":
            return {"error": "ALREADY_RETURNED", "message": "Vehicle has already been returned"}

        actual_dropoff = self._parse_time(actual_dropoff_datetime)
        scheduled_dropoff = self._parse_time(booking.dropoff_datetime)

        additional_charges = 0.0
        breakdown = {}

        # 1. Refueling charge
        refueling_charge = self._compute_refueling_charge(booking.fuel_policy, gallons_needed)
        if refueling_charge > 0:
            additional_charges += refueling_charge
            breakdown["refueling_charge"] = refueling_charge

        # 2. Late return fee
        late_info = self._compute_late_return_fee(actual_dropoff, scheduled_dropoff)
        if late_info["late_minutes"] > 30:
            daily_rate = self.config.default_daily_rates.get(booking.vehicle_class_code, 5000)
            if late_info["additional_days"] == 0.5:
                late_fee = int(daily_rate * 0.5)
                breakdown["late_return_half_day"] = late_fee
                additional_charges += late_fee
            else:
                late_fee = daily_rate + late_info.get("flat_fee", 1200)
                breakdown["late_return_extra_day"] = daily_rate
                breakdown["late_return_processing_fee"] = late_info.get("flat_fee", 1200)
                additional_charges += late_fee

        booking.status = "COMPLETED"
        total_charged = booking.amount_paid + additional_charges

        return {
            "success": True,
            "booking_reference": booking.booking_reference,
            "status": "COMPLETED",
            "scheduled_dropoff": booking.dropoff_datetime,
            "actual_dropoff": actual_dropoff_datetime,
            "additional_charges": additional_charges,
            "total_charged": total_charged,
            "breakdown": breakdown,
            "message": "Vehicle return processed successfully",
        }


TOOL_CLASS = CarRental
