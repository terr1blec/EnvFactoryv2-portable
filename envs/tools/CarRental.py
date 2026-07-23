from pydantic import BaseModel, Field
from typing import Dict, List, Optional, Any, Tuple
import datetime
import re

from src.utils.decorator import tool

# ============================================================
# DATABASE SCHEMA — Pydantic v2 Entity Models
# ============================================================

class Supplier(BaseModel):
    """A car rental supplier company."""
    code: str = Field(..., pattern=r'^[A-Z0-9]{2,3}$', description="IATA/Supplier code (2-3 uppercase alphanumeric)")
    name: str = Field(..., max_length=100, description="Full brand name")
    logo_url: Optional[str] = Field(default=None, description="Brand logo image URL")
    participation_level: str = Field(default="B", pattern=r'^[A-D]$', description="GDS participation level: A/B/C/D")
    phone_number: Optional[str] = Field(default=None, description="Customer service phone number")
    website: Optional[str] = Field(default=None, description="Company website URL")


class RentalLocation(BaseModel):
    """A rental branch/desk."""
    code: str = Field(..., pattern=r'^[A-Z0-9]{3,5}$', description="Location code (3-5 alphanumeric)")
    name: str = Field(..., max_length=100, description="Location description")
    supplier_code: str = Field(..., description="FK -> Supplier.code")
    location_type: str = Field(default="AIRPORT", description="Counter location type")
    address_line: str = Field(..., max_length=200, description="Street address")
    city: str = Field(..., max_length=100, description="City name")
    country_code: str = Field(..., pattern=r'^[A-Z]{2}$', description="ISO 3166-1 alpha-2 country code")
    latitude: Optional[float] = Field(default=None, ge=-90, le=90, description="GPS latitude")
    longitude: Optional[float] = Field(default=None, ge=-180, le=180, description="GPS longitude")
    phone_number: Optional[str] = Field(default=None, description="Location phone number")
    opening_hours: Optional[Dict[str, Any]] = Field(default=None, description="Regular operating hours")
    airport_code: Optional[str] = Field(default=None, pattern=r'^[A-Z]{3}$', description="Associated IATA airport code")
    shuttle_info: Optional[str] = Field(default=None, max_length=200, description="Shuttle instructions")


class Vehicle(BaseModel):
    """A car model/type classified by ACRISS code."""
    acriss_code: str = Field(..., pattern=r'^[A-Z]{4}$', description="4-character ACRISS code")
    name: str = Field(..., max_length=100, description="Human-readable model description")
    category: str = Field(..., description="ACRISS category (1st char)")
    type: str = Field(..., description="ACRISS type (2nd char)")
    transmission: str = Field(default="A", description="Transmission/drive code")
    fuel_type: str = Field(default="R", description="ACRISS fuel/AC code")
    air_conditioning: bool = Field(default=True, description="Whether vehicle has AC")
    max_passengers: int = Field(default=5, ge=1, le=12, description="Passenger capacity")
    doors: int = Field(default=4, ge=2, le=5, description="Number of doors")
    large_bags: int = Field(default=2, ge=0, le=6, description="Large suitcase capacity")
    small_bags: int = Field(default=1, ge=0, le=4, description="Small bag capacity")
    image_url: Optional[str] = Field(default=None, description="Representative image URL")
    supplier_code: str = Field(..., description="FK -> Supplier.code")


class CoverageType(BaseModel):
    """An insurance/waiver product."""
    code: str = Field(..., pattern=r'^[A-Z]{3,5}$', description="Coverage code")
    name: str = Field(..., max_length=100, description="Display name")
    description: str = Field(..., max_length=500, description="What it covers")
    daily_rate: float = Field(..., ge=0, description="Price per day")
    total_rate: float = Field(..., ge=0, description="Total for rental period")
    excess_amount: float = Field(..., ge=0, description="Deductible/excess amount")
    is_included: bool = Field(default=False, description="Whether included in base rate")
    is_optional: bool = Field(default=True, description="Whether optional or mandatory")


class SpecialEquipment(BaseModel):
    """An ancillary item that can be added to a booking."""
    code: str = Field(..., pattern=r'^[A-Z]{3,4}$', description="ACRISS equipment code")
    name: str = Field(..., max_length=100, description="Human-readable name")
    description: Optional[str] = Field(default=None, max_length=500, description="Details")
    daily_rate: float = Field(..., ge=0, description="Price per day")
    total_rate: float = Field(..., ge=0, description="Total for rental period")
    max_quantity: int = Field(default=1, ge=0, le=10, description="Maximum orderable quantity")
    supplier_code: str = Field(..., description="FK -> Supplier.code")
    location_code: Optional[str] = Field(default=None, description="FK -> RentalLocation.code (null=all locations)")


class Driver(BaseModel):
    """Primary renter/driver information."""
    first_name: str = Field(..., max_length=50, description="Given name")
    last_name: str = Field(..., max_length=50, description="Family name")
    date_of_birth: str = Field(..., pattern=r'^\d{4}-\d{2}-\d{2}', description="ISO 8601 date of birth")
    email: str = Field(..., description="Contact email")
    phone: str = Field(..., description="Contact phone number")
    address_line: str = Field(..., max_length=200, description="Street address")
    city: str = Field(..., max_length=100, description="City")
    country_code: str = Field(..., pattern=r'^[A-Z]{2}$', description="ISO 3166-1 alpha-2 country")
    postal_code: Optional[str] = Field(default=None, max_length=20, description="Postal/ZIP code")
    license_number: str = Field(..., max_length=50, description="Driver's license number")
    license_country: str = Field(..., pattern=r'^[A-Z]{2}$', description="License issuing country")
    license_date_of_issue: str = Field(..., pattern=r'^\d{4}-\d{2}-\d{2}', description="ISO 8601 date of issue")


class AdditionalDriver(BaseModel):
    """An extra authorized driver on the rental."""
    id: str = Field(..., description="UUID identifier")
    first_name: str = Field(..., max_length=50, description="Given name")
    last_name: str = Field(..., max_length=50, description="Family name")
    date_of_birth: str = Field(..., pattern=r'^\d{4}-\d{2}-\d{2}', description="ISO 8601 date of birth")
    license_number: str = Field(..., max_length=50, description="Driver's license number")
    license_country: str = Field(..., pattern=r'^[A-Z]{2}$', description="License issuing country")


class VehicleOffer(BaseModel):
    """A search-result object representing a bookable vehicle at a specific rate."""
    id: str = Field(..., description="Unique offer identifier")
    supplier_code: str = Field(..., description="FK -> Supplier.code")
    vehicle_acriss: str = Field(..., pattern=r'^[A-Z]{4}$', description="FK -> Vehicle.acriss_code")
    pickup_location_code: str = Field(..., description="FK -> RentalLocation.code")
    dropoff_location_code: str = Field(..., description="FK -> RentalLocation.code")
    pickup_date_time: str = Field(..., description="ISO 8601 pickup datetime")
    dropoff_date_time: str = Field(..., description="ISO 8601 return datetime")
    status: str = Field(default="AVAILABLE", description="Availability status")
    base_rate_amount: float = Field(..., gt=0, description="Base rental price")
    base_rate_period: str = Field(default="DAILY", description="Pricing period")
    currency: str = Field(default="USD", pattern=r'^[A-Z]{3}$', description="ISO 4217 currency")
    estimated_total_amount: float = Field(..., ge=0, description="Estimated total")
    discount_amount: float = Field(default=0, ge=0, description="Discount applied")
    fees: List[Dict[str, Any]] = Field(default=[], description="Array of {indicator, amount}")
    taxes: float = Field(..., ge=0, description="Total taxes")
    mileage_allowance: str = Field(default="UNL", description="Mileage included")
    extra_mileage_charge: float = Field(default=0, ge=0, description="Per mile/km charge")
    fuel_policy: str = Field(default="FULL_FULL", description="Fuel policy type")
    rate_guaranteed: bool = Field(default=True, description="Whether rate is guaranteed")
    pay_now: Optional[float] = Field(default=None, ge=0, description="Amount due at booking")
    pay_later: Optional[float] = Field(default=None, ge=0, description="Amount due at pickup")
    included_coverage: List[str] = Field(default=["CDW"], description="Coverage included in rate")
    deposit_required: Optional[float] = Field(default=None, ge=0, description="Security deposit")
    excess_amount: float = Field(..., ge=0, description="Standard deductible")
    created_at: str = Field(..., description="ISO 8601 when offer generated")
    expires_at: str = Field(..., description="ISO 8601 when offer expires")


class RateDetail(BaseModel):
    """Detailed pricing breakdown and policy conditions for a specific offer."""
    offer_id: str = Field(..., description="FK -> VehicleOffer.id")
    base_rate: float = Field(..., ge=0, description="Base rental rate")
    currency: str = Field(default="USD", description="ISO 4217 currency")
    additional_day_rate: Optional[float] = Field(default=None, ge=0, description="Per extra day rate")
    additional_hour_rate: Optional[float] = Field(default=None, ge=0, description="Per extra hour rate")
    drop_off_charge: float = Field(default=0, ge=0, description="One-way/different dropoff fee")
    young_driver_surcharge: float = Field(default=0, ge=0, description="Daily surcharge if driver under 25")
    additional_driver_fee: Optional[float] = Field(default=None, ge=0, description="Per additional driver per day")
    equipment_prices: List[Dict[str, Any]] = Field(default=[], description="Equipment prices")
    coverage_options: List[Dict[str, Any]] = Field(default=[], description="Optional upgrade coverages")
    cancellation_policies: List[Dict[str, Any]] = Field(default=[], description="Penalty tiers")
    mileage_policy: Dict[str, Any] = Field(default_factory=lambda: {"allowance": "UNL", "unit": "MI", "extra_charge": 0.0}, description="Mileage rules")
    fuel_policy_description: str = Field(default="Full-to-Full: Pick up full, return full", max_length=500, description="Fuel rules")
    driver_requirements: List[Any] = Field(default=[18, 99, 0, []], description="Driver eligibility")
    cross_border_allowed: bool = Field(default=False, description="Cross-border permitted")
    cross_border_countries: List[str] = Field(default=[], description="Allowed countries")
    payment_methods_accepted: List[str] = Field(default=["CREDIT_CARD"], description="Accepted payment methods")


class RentalBooking(BaseModel):
    """A confirmed reservation."""
    id: str = Field(..., description="UUID booking ID")
    confirmation_number: str = Field(..., description="Supplier confirmation code")
    status: str = Field(default="PENDING", description="Lifecycle status")
    offer_id: str = Field(..., description="FK -> VehicleOffer.id")
    supplier_code: str = Field(..., description="FK -> Supplier.code")
    pickup_location_code: str = Field(..., description="FK -> RentalLocation.code")
    dropoff_location_code: str = Field(..., description="FK -> RentalLocation.code")
    pickup_date_time: str = Field(..., description="ISO 8601 scheduled pickup")
    dropoff_date_time: str = Field(..., description="ISO 8601 scheduled return")
    vehicle_acriss: str = Field(..., description="FK -> Vehicle.acriss_code")
    driver: Dict[str, Any] = Field(..., description="Primary driver details")
    additional_drivers: List[Dict[str, Any]] = Field(default=[], description="Extra authorized drivers")
    selected_coverage: List[str] = Field(default=["CDW"], description="Coverage codes selected")
    equipment: List[Dict[str, Any]] = Field(default=[], description="Array of {code, quantity}")
    total_amount: float = Field(..., ge=0, description="Total price confirmed")
    original_total_amount: float = Field(..., ge=0, description="Original total at booking time, preserved for cancellation penalty (G56)")
    currency: str = Field(default="USD", description="Billing currency")
    base_amount: float = Field(..., ge=0, description="Base rental rate")
    fees_and_taxes: float = Field(..., ge=0, description="Mandatory fees and taxes")
    coverage_cost: float = Field(default=0, ge=0, description="Cost of coverage upgrades")
    equipment_cost: float = Field(default=0, ge=0, description="Cost of equipment")
    young_driver_surcharge: float = Field(default=0, ge=0, description="Young driver surcharge")
    additional_driver_fee: float = Field(default=0, ge=0, description="Additional driver fees")
    drop_off_charge: float = Field(default=0, ge=0, description="One-way/different dropoff fee")
    mileage_policy: Dict[str, Any] = Field(default_factory=lambda: {"allowance": "UNL", "unit": "MI", "extra_charge": 0.0}, description="Mileage policy")
    fuel_policy: str = Field(default="FULL_FULL", description="Fuel policy")
    payment_type: str = Field(default="GUARANTEE", description="GUARANTEE, PREPAID, POSTPAID")
    credit_card_last_four: str = Field(default="", description="Last 4 digits of card")
    affiliate_reference_id: Optional[str] = Field(default=None, description="Unique client reference")
    created_at: str = Field(..., description="ISO 8601 creation timestamp")
    modified_at: str = Field(..., description="ISO 8601 last modification timestamp")
    cancelled_at: Optional[str] = Field(default=None, description="ISO 8601 cancellation timestamp")
    cancel_reason: Optional[str] = Field(default=None, max_length=500, description="Cancellation reason")
    refund_amount: Optional[float] = Field(default=None, ge=0, description="Amount refunded")
    penalty_amount: Optional[float] = Field(default=None, ge=0, description="Cancellation penalty")


# ============================================================
# Reference Data Defaults
# ============================================================

def _default_suppliers() -> Dict[str, Supplier]:
    return {
        "ZE": Supplier(code="ZE", name="Hertz", participation_level="A", phone_number="+18006543131", website="https://www.hertz.com"),
        "ZD": Supplier(code="ZD", name="Avis", participation_level="A", phone_number="+18003527900", website="https://www.avis.com"),
        "ZT": Supplier(code="ZT", name="Enterprise", participation_level="A", phone_number="+18002617331", website="https://www.enterprise.com"),
        "ZR": Supplier(code="ZR", name="Dollar", participation_level="B", phone_number="+18008004000", website="https://www.dollar.com"),
        "ZC": Supplier(code="ZC", name="Thrifty", participation_level="B", phone_number="+18008474389", website="https://www.thrifty.com"),
        "ZS": Supplier(code="ZS", name="Sixt", participation_level="A", phone_number="+498974444444", website="https://www.sixt.com"),
        "ZB": Supplier(code="ZB", name="Budget", participation_level="A", phone_number="+18005270700", website="https://www.budget.com"),
        "ZN": Supplier(code="ZN", name="National", participation_level="A", phone_number="+18002277368", website="https://www.nationalcar.com"),
        "ZA": Supplier(code="ZA", name="Alamo", participation_level="A", phone_number="+18004625266", website="https://www.alamo.com"),
    }

def _default_locations() -> Dict[str, RentalLocation]:
    locs = [
        ("JFK01", "Hertz JFK Terminal 4", "ZE", "JFK", "New York", "US"),
        ("JFK02", "Avis JFK Terminal 1", "ZD", "JFK", "New York", "US"),
        ("JFK03", "Enterprise JFK Terminal 4", "ZT", "JFK", "New York", "US"),
        ("LAX01", "Hertz LAX Terminal B", "ZE", "LAX", "Los Angeles", "US"),
        ("LAX02", "Avis LAX Terminal 1", "ZD", "LAX", "Los Angeles", "US"),
        ("LHR01", "Hertz LHR Terminal 3", "ZE", "LHR", "London", "GB"),
        ("LHR02", "Avis LHR Terminal 5", "ZD", "LHR", "London", "GB"),
        ("LHR03", "Sixt LHR Terminal 2", "ZS", "LHR", "London", "GB"),
        ("CDG01", "Hertz CDG Terminal 2E", "ZE", "CDG", "Paris", "FR"),
        ("CDG02", "Avis CDG Terminal 2F", "ZD", "CDG", "Paris", "FR"),
        ("SFO01", "Hertz SFO Terminal 3", "ZE", "SFO", "San Francisco", "US"),
        ("SFO02", "Avis SFO Terminal 1", "ZD", "SFO", "San Francisco", "US"),
        ("ORD01", "Hertz ORD Terminal 5", "ZE", "ORD", "Chicago", "US"),
        ("ORD02", "Enterprise ORD Terminal 2", "ZT", "ORD", "Chicago", "US"),
        ("MIA01", "Hertz MIA Terminal D", "ZE", "MIA", "Miami", "US"),
        ("MIA02", "Avis MIA Terminal E", "ZD", "MIA", "Miami", "US"),
        ("BCN01", "Sixt BCN Terminal 1", "ZS", "BCN", "Barcelona", "ES"),
        ("FRA01", "Hertz FRA Terminal 1", "ZE", "FRA", "Frankfurt", "DE"),
        ("SYD01", "Avis SYD Terminal 1", "ZD", "SYD", "Sydney", "AU"),
        ("NRT01", "Hertz NRT Terminal 1", "ZE", "NRT", "Tokyo", "JP"),
    ]
    result = {}
    for code, name, supp, airport, city, country in locs:
        result[code] = RentalLocation(
            code=code, name=name, supplier_code=supp, location_type="AIRPORT",
            address_line=f"{airport} Airport", city=city, country_code=country,
            airport_code=airport,
        )
    return result

def _default_vehicles() -> Dict[str, Vehicle]:
    return {
        "ECAR": Vehicle(acriss_code="ECAR", name="Economy (Kia Rio or similar)", category="E", type="C", transmission="A", fuel_type="R", air_conditioning=True, max_passengers=5, doors=4, large_bags=2, small_bags=1, supplier_code="ZE"),
        "EDAR": Vehicle(acriss_code="EDAR", name="Economy 4-door (Nissan Versa)", category="E", type="D", transmission="A", fuel_type="R", air_conditioning=True, max_passengers=5, doors=4, large_bags=2, small_bags=1, supplier_code="ZD"),
        "CDAR": Vehicle(acriss_code="CDAR", name="Compact (Toyota Corolla)", category="C", type="D", transmission="A", fuel_type="R", air_conditioning=True, max_passengers=5, doors=4, large_bags=2, small_bags=1, supplier_code="ZE"),
        "IDAR": Vehicle(acriss_code="IDAR", name="Intermediate (VW Jetta)", category="I", type="D", transmission="A", fuel_type="R", air_conditioning=True, max_passengers=5, doors=4, large_bags=3, small_bags=2, supplier_code="ZE"),
        "IFAR": Vehicle(acriss_code="IFAR", name="Intermediate SUV (Ford Escape)", category="I", type="F", transmission="A", fuel_type="R", air_conditioning=True, max_passengers=5, doors=4, large_bags=3, small_bags=2, supplier_code="ZT"),
        "SDAR": Vehicle(acriss_code="SDAR", name="Standard (Honda Accord)", category="S", type="D", transmission="A", fuel_type="R", air_conditioning=True, max_passengers=5, doors=4, large_bags=3, small_bags=2, supplier_code="ZE"),
        "FDAR": Vehicle(acriss_code="FDAR", name="Fullsize (Chevrolet Malibu)", category="F", type="D", transmission="A", fuel_type="R", air_conditioning=True, max_passengers=5, doors=4, large_bags=3, small_bags=2, supplier_code="ZD"),
        "FFAR": Vehicle(acriss_code="FFAR", name="Fullsize SUV (Chevrolet Tahoe)", category="F", type="F", transmission="A", fuel_type="R", air_conditioning=True, max_passengers=7, doors=4, large_bags=4, small_bags=2, supplier_code="ZT"),
        "PDAR": Vehicle(acriss_code="PDAR", name="Premium (Chrysler 300)", category="P", type="D", transmission="A", fuel_type="R", air_conditioning=True, max_passengers=5, doors=4, large_bags=3, small_bags=2, supplier_code="ZE"),
        "LDAR": Vehicle(acriss_code="LDAR", name="Luxury (Mercedes C-Class)", category="L", type="D", transmission="A", fuel_type="R", air_conditioning=True, max_passengers=5, doors=4, large_bags=3, small_bags=2, supplier_code="ZE"),
        "LFAR": Vehicle(acriss_code="LFAR", name="Luxury SUV (BMW X5)", category="L", type="F", transmission="D", fuel_type="R", air_conditioning=True, max_passengers=5, doors=4, large_bags=3, small_bags=2, supplier_code="ZS"),
        "XSAR": Vehicle(acriss_code="XSAR", name="Sport (Ford Mustang)", category="X", type="S", transmission="A", fuel_type="R", air_conditioning=True, max_passengers=4, doors=2, large_bags=1, small_bags=1, supplier_code="ZD"),
        "CDAV": Vehicle(acriss_code="CDAV", name="Compact Auto Van (Kia Soul)", category="C", type="V", transmission="A", fuel_type="R", air_conditioning=True, max_passengers=5, doors=4, large_bags=2, small_bags=2, supplier_code="ZT"),
        "FVMR": Vehicle(acriss_code="FVMR", name="Fullsize Passenger Van", category="F", type="V", transmission="M", fuel_type="R", air_conditioning=True, max_passengers=8, doors=4, large_bags=5, small_bags=3, supplier_code="ZT"),
        "CDAN": Vehicle(acriss_code="CDAN", name="Compact No AC (Fiat 500)", category="C", type="D", transmission="A", fuel_type="N", air_conditioning=False, max_passengers=4, doors=2, large_bags=1, small_bags=1, supplier_code="ZE"),
        "ECMR": Vehicle(acriss_code="ECMR", name="Economy Manual (VW Polo)", category="E", type="C", transmission="M", fuel_type="R", air_conditioning=True, max_passengers=5, doors=4, large_bags=2, small_bags=1, supplier_code="ZS"),
        "IDAH": Vehicle(acriss_code="IDAH", name="Intermediate Hybrid (Toyota Prius)", category="I", type="D", transmission="A", fuel_type="H", air_conditioning=True, max_passengers=5, doors=4, large_bags=2, small_bags=2, supplier_code="ZD"),
        "FDAE": Vehicle(acriss_code="FDAE", name="Fullsize Electric (Tesla Model 3)", category="F", type="D", transmission="A", fuel_type="E", air_conditioning=True, max_passengers=5, doors=4, large_bags=2, small_bags=2, supplier_code="ZD"),
        "PGAR": Vehicle(acriss_code="PGAR", name="Premium Crossover (Audi Q5)", category="P", type="G", transmission="A", fuel_type="R", air_conditioning=True, max_passengers=5, doors=4, large_bags=3, small_bags=2, supplier_code="ZS"),
    }

def _default_coverage_types() -> Dict[str, CoverageType]:
    return {
        "CDW": CoverageType(code="CDW", name="Collision Damage Waiver", description="Waives damage repair costs up to full vehicle value", daily_rate=0.0, total_rate=0.0, excess_amount=1500.0, is_included=True, is_optional=False),
        "LDW": CoverageType(code="LDW", name="Loss Damage Waiver", description="CDW + theft protection", daily_rate=0.0, total_rate=0.0, excess_amount=1000.0, is_included=False, is_optional=True),
        "SCDW": CoverageType(code="SCDW", name="Super CDW", description="CDW with reduced excess", daily_rate=15.0, total_rate=0.0, excess_amount=250.0, is_included=False, is_optional=True),
        "SLD": CoverageType(code="SLD", name="Super LDW", description="LDW with reduced excess", daily_rate=20.0, total_rate=0.0, excess_amount=100.0, is_included=False, is_optional=True),
        "SLI": CoverageType(code="SLI", name="Supplemental Liability Insurance", description="Third-party liability above statutory minimum", daily_rate=12.0, total_rate=0.0, excess_amount=0.0, is_included=False, is_optional=True),
        "PAI": CoverageType(code="PAI", name="Personal Accident Insurance", description="Medical coverage for driver and passengers", daily_rate=5.0, total_rate=0.0, excess_amount=0.0, is_included=False, is_optional=True),
        "PEC": CoverageType(code="PEC", name="Personal Effects Coverage", description="Coverage for theft of personal belongings", daily_rate=3.0, total_rate=0.0, excess_amount=200.0, is_included=False, is_optional=True),
        "RAP": CoverageType(code="RAP", name="Roadside Assistance", description="Towing, lockout, flat tire, battery jump", daily_rate=7.0, total_rate=0.0, excess_amount=0.0, is_included=False, is_optional=True),
    }

def _default_equipment() -> Dict[str, SpecialEquipment]:
    return {
        "NAV": SpecialEquipment(code="NAV", name="GPS Navigation (Handheld)", description="Portable GPS unit with vehicle mount", daily_rate=9.99, total_rate=0.0, max_quantity=1, supplier_code="ZE"),
        "NVS": SpecialEquipment(code="NVS", name="GPS Navigation (Built-in)", description="In-dash premium navigation", daily_rate=12.99, total_rate=0.0, max_quantity=1, supplier_code="ZE"),
        "CSI": SpecialEquipment(code="CSI", name="Infant Child Seat (0-12mo)", description="Rearward-facing infant carrier", daily_rate=10.99, total_rate=0.0, max_quantity=2, supplier_code="ZE"),
        "CSB": SpecialEquipment(code="CSB", name="Baby Child Seat (1-3yr)", description="Forward-facing child seat", daily_rate=10.99, total_rate=0.0, max_quantity=2, supplier_code="ZE"),
        "CST": SpecialEquipment(code="CST", name="Booster Seat (4-7yr)", description="Belt-positioning booster seat", daily_rate=8.99, total_rate=0.0, max_quantity=2, supplier_code="ZE"),
        "CBS": SpecialEquipment(code="CBS", name="Booster Cushion (>135cm)", description="Simple booster cushion", daily_rate=6.99, total_rate=0.0, max_quantity=2, supplier_code="ZE"),
        "BBS": SpecialEquipment(code="BBS", name="Baby Stroller", description="Foldable baby pushchair", daily_rate=11.99, total_rate=0.0, max_quantity=1, supplier_code="ZE"),
        "ADD": SpecialEquipment(code="ADD", name="Additional Driver", description="Extra authorized driver per day", daily_rate=13.50, total_rate=0.0, max_quantity=3, supplier_code="ZE"),
        "SKR": SpecialEquipment(code="SKR", name="Ski Rack", description="Roof-mounted ski/snowboard carrier", daily_rate=14.99, total_rate=0.0, max_quantity=1, supplier_code="ZE"),
        "SNO": SpecialEquipment(code="SNO", name="Snow Chains", description="Emergency snow traction devices", daily_rate=15.99, total_rate=0.0, max_quantity=1, supplier_code="ZE"),
        "WIF": SpecialEquipment(code="WIF", name="Wi-Fi Hotspot", description="In-car mobile Wi-Fi device", daily_rate=12.99, total_rate=0.0, max_quantity=1, supplier_code="ZE"),
        "TOL": SpecialEquipment(code="TOL", name="Toll Pass", description="Electronic toll collection device", daily_rate=5.99, total_rate=0.0, max_quantity=1, supplier_code="ZE"),
        "CBF": SpecialEquipment(code="CBF", name="Cross-Border Fee", description="One-time fee for cross-border travel permission", daily_rate=35.00, total_rate=0.0, max_quantity=1, supplier_code="ZE"),
        "RSN": SpecialEquipment(code="RSN", name="Roadside Assistance", description="Roadside assistance coverage card", daily_rate=7.00, total_rate=0.0, max_quantity=1, supplier_code="ZE"),
    }

def _default_airport_map() -> Dict[str, List[str]]:
    return {
        "JFK": ["JFK01", "JFK02", "JFK03"],
        "LGA": ["JFK02"],
        "LAX": ["LAX01", "LAX02"],
        "LHR": ["LHR01", "LHR02", "LHR03"],
        "CDG": ["CDG01", "CDG02"],
        "SFO": ["SFO01", "SFO02"],
        "ORD": ["ORD01", "ORD02"],
        "MIA": ["MIA01", "MIA02"],
        "BCN": ["BCN01"],
        "FRA": ["FRA01"],
        "SYD": ["SYD01"],
        "NRT": ["NRT01"],
    }

def _default_cancellation_policies() -> Dict[str, List[Dict[str, Any]]]:
    return {
        "ZE": [
            {"fee_type": "PERCENTAGE", "fee_value": 100, "metric_min": 0, "metric_max": 1, "metric_type": "DAYS"},
            {"fee_type": "PERCENTAGE", "fee_value": 50, "metric_min": 1, "metric_max": 2, "metric_type": "DAYS"},
            {"fee_type": "PERCENTAGE", "fee_value": 0, "metric_min": 2, "metric_max": 90, "metric_type": "DAYS"},
        ],
        "ZD": [
            {"fee_type": "PERCENTAGE", "fee_value": 100, "metric_min": 0, "metric_max": 1, "metric_type": "DAYS"},
            {"fee_type": "PERCENTAGE", "fee_value": 50, "metric_min": 1, "metric_max": 7, "metric_type": "DAYS"},
            {"fee_type": "PERCENTAGE", "fee_value": 0, "metric_min": 7, "metric_max": 90, "metric_type": "DAYS"},
        ],
        "ZT": [
            {"fee_type": "PERCENTAGE", "fee_value": 100, "metric_min": 0, "metric_max": 1, "metric_type": "DAYS"},
            {"fee_type": "PERCENTAGE", "fee_value": 0, "metric_min": 1, "metric_max": 90, "metric_type": "DAYS"},
        ],
        "ZS": [
            {"fee_type": "PERCENTAGE", "fee_value": 100, "metric_min": 0, "metric_max": 2, "metric_type": "DAYS"},
            {"fee_type": "PERCENTAGE", "fee_value": 50, "metric_min": 2, "metric_max": 14, "metric_type": "DAYS"},
            {"fee_type": "PERCENTAGE", "fee_value": 0, "metric_min": 14, "metric_max": 90, "metric_type": "DAYS"},
        ],
    }

# Category-based daily rates for pricing
_CATEGORY_DAILY_RATES = {
    "M": 30, "N": 32, "E": 35, "H": 38, "C": 40, "D": 42, "I": 45, "J": 48,
    "S": 50, "R": 52, "F": 55, "G": 58, "P": 65, "U": 70, "L": 85, "W": 75,
    "O": 70, "X": 75,
}

# Minimum age by vehicle category
_CATEGORY_MIN_AGE = {
    "E": 18, "C": 18, "I": 18,
    "S": 21, "F": 21,
    "P": 25, "L": 25, "O": 25, "X": 25,
    "M": 18, "N": 18, "H": 18, "D": 18, "J": 18, "R": 21, "G": 21, "U": 25, "W": 21,
}


# ============================================================
# Main Scenario Model
# ============================================================

class CarRentalScenario(BaseModel):
    """Top-level scenario model holding the full car rental state."""
    current_time: str = Field(default="2024-06-15T10:00:00Z", description="Current simulated time (ISO 8601)")

    # Reference data (immutable lookup tables)
    suppliers: Dict[str, Supplier] = Field(default_factory=_default_suppliers, description="Suppliers by code")
    rental_locations: Dict[str, RentalLocation] = Field(default_factory=_default_locations, description="Rental locations by code")
    vehicles: Dict[str, Vehicle] = Field(default_factory=_default_vehicles, description="Vehicles by ACRISS code")
    coverage_types: Dict[str, CoverageType] = Field(default_factory=_default_coverage_types, description="Coverage types by code")
    special_equipment: Dict[str, SpecialEquipment] = Field(default_factory=_default_equipment, description="Equipment by code")
    airport_location_map: Dict[str, List[str]] = Field(default_factory=_default_airport_map, description="IATA -> location codes")
    cancellation_policies: Dict[str, List[Dict[str, Any]]] = Field(default_factory=_default_cancellation_policies, description="Supplier -> cancellation tiers")

    # Dynamic state
    offers: Dict[str, VehicleOffer] = Field(default={}, description="Active vehicle offers by offer ID")
    rate_details: Dict[str, RateDetail] = Field(default={}, description="Rate details by offer ID")
    bookings: Dict[str, RentalBooking] = Field(default={}, description="Rental bookings by booking ID")

    # Deterministic counters
    next_offer_number: int = Field(default=1, ge=1, description="Counter for offer ID generation")
    next_booking_number: int = Field(default=1, ge=1, description="Counter for booking ID generation")
    next_driver_id: int = Field(default=1, ge=1, description="Counter for additional driver ID generation")


DATABASE_SCHEMA = [
    Supplier, RentalLocation, Vehicle, CoverageType, SpecialEquipment,
    Driver, AdditionalDriver, VehicleOffer, RateDetail, RentalBooking,
    CarRentalScenario,
]


# ============================================================
# ENVIRONMENT CLASS
# ============================================================

class CarRental:
    """A GDS-inspired car rental booking platform."""

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = CarRentalScenario(**config)

    # --------------------------------------------------------
    # Helpers
    # --------------------------------------------------------

    def _parse_datetime(self, dt_str: str) -> datetime.datetime:
        """Parse ISO 8601 datetime string (with or without trailing Z)."""
        s = dt_str.replace("Z", "+00:00")
        return datetime.datetime.fromisoformat(s)

    def _format_datetime(self, dt: datetime.datetime) -> str:
        """Format datetime as ISO 8601 with Z suffix."""
        return dt.strftime("%Y-%m-%dT%H:%M:%SZ")

    def _now(self) -> datetime.datetime:
        """Get the current simulated time."""
        return self._parse_datetime(self.config.current_time)

    def _add_minutes(self, dt_str: str, minutes: int) -> str:
        """Add minutes to an ISO 8601 datetime string."""
        dt = self._parse_datetime(dt_str)
        return self._format_datetime(dt + datetime.timedelta(minutes=minutes))

    def _add_days(self, dt_str: str, days: int) -> str:
        """Add days to an ISO 8601 datetime string."""
        dt = self._parse_datetime(dt_str)
        return self._format_datetime(dt + datetime.timedelta(days=days))

    def _compute_rental_days(self, pickup_dt: str, dropoff_dt: str) -> int:
        """Compute the number of full rental days."""
        p = self._parse_datetime(pickup_dt)
        d = self._parse_datetime(dropoff_dt)
        delta = d - p
        total_hours = delta.total_seconds() / 3600
        if total_hours < 0:
            return 0
        # At least 1 day; extra hours count as a full day (G26, G48)
        days = int(total_hours // 24)
        remainder_hours = total_hours % 24
        if remainder_hours > 0:
            days += 1
        if days < 1:
            days = 1
        return days

    def _compute_age(self, date_of_birth: str, reference_date: str) -> int:
        """Compute age in years at a reference date."""
        dob = self._parse_datetime(date_of_birth + "T00:00:00Z")
        ref = self._parse_datetime(reference_date)
        age = ref.year - dob.year
        if (ref.month, ref.day) < (dob.month, dob.day):
            age -= 1
        return age

    def _compute_license_years(self, issue_date: str, reference_date: str) -> float:
        """Compute number of years since license issue."""
        issue = self._parse_datetime(issue_date + "T00:00:00Z")
        ref = self._parse_datetime(reference_date)
        delta = ref - issue
        return delta.total_seconds() / (365.25 * 24 * 3600)

    def _generate_offer_id(self) -> str:
        """Generate a deterministic offer ID."""
        n = self.config.next_offer_number
        self.config.next_offer_number = n + 1
        return f"OFF-{n:04d}"

    def _generate_booking_id(self) -> str:
        """Generate a deterministic booking ID."""
        n = self.config.next_booking_number
        self.config.next_booking_number = n + 1
        return f"BOK-{n:04d}"

    def _generate_confirmation_number(self, booking_id: str) -> str:
        """Generate a deterministic confirmation number from booking ID."""
        num = booking_id.split("-")[1]
        letters = "CNF" + chr(65 + (int(num) % 26))
        return f"{letters}{num}"

    def _generate_driver_id(self) -> str:
        """Generate a deterministic additional driver ID."""
        n = self.config.next_driver_id
        self.config.next_driver_id = n + 1
        return f"ADR-{n:04d}"

    def _resolve_location(self, location_code: str) -> Optional[str]:
        """Resolve an IATA airport code or location code to a location code.
        Returns the location code or None if not found."""
        # Direct location code match
        if location_code in self.config.rental_locations:
            return location_code
        # Airport code resolution
        if location_code in self.config.airport_location_map:
            codes = self.config.airport_location_map[location_code]
            if codes:
                return codes[0]
        return None

    def _resolve_location_codes(self, location_code: str) -> List[str]:
        """Resolve IATA airport code to all nearby location codes, or return single code."""
        if location_code in self.config.rental_locations:
            return [location_code]
        if location_code in self.config.airport_location_map:
            return self.config.airport_location_map[location_code]
        return []

    def _get_daily_rate(self, vehicle_acriss: str) -> float:
        """Get the daily rate for a vehicle by ACRISS code."""
        vehicle = self.config.vehicles.get(vehicle_acriss)
        if vehicle is None:
            return 40.0
        cat = vehicle.category
        return _CATEGORY_DAILY_RATES.get(cat, 40.0)

    def _compute_offer_total(self, base_rate: float, daily_rate: float, days: int,
                             fees_list: List[Dict[str, Any]], discount: float = 0) -> Tuple[float, float, float, List[Dict[str, Any]]]:
        """Compute fees, taxes, and estimated total from base rate."""
        # Base amount = base_rate (already for the full period)
        base_amount = base_rate
        # Fees: airport fee 10%, concession 5%
        airport_fee = round(base_amount * 0.10, 2)
        concession_fee = round(base_amount * 0.05, 2)
        total_fees = airport_fee + concession_fee
        # Discount
        after_discount = base_amount - discount
        # Taxes: 8% of base + fees - discount
        taxable = after_discount + total_fees
        taxes = round(taxable * 0.08, 2)
        # Total
        total = round(after_discount + total_fees + taxes, 2)
        fee_items = [
            {"indicator": "AIRPORT", "amount": airport_fee},
            {"indicator": "CONCESSION", "amount": concession_fee},
        ]
        return total_fees, taxes, total, fee_items

    def _is_offer_expired(self, offer: VehicleOffer) -> bool:
        """Check if an offer has expired."""
        return self._parse_datetime(offer.expires_at) < self._now()

    def _is_offer_available(self, offer: VehicleOffer) -> bool:
        """Check if an offer is available (not expired, status AVAILABLE)."""
        if self._is_offer_expired(offer):
            return False
        return offer.status == "AVAILABLE"

    def _get_min_age_for_category(self, category: str) -> int:
        """Get minimum age for a vehicle category."""
        return _CATEGORY_MIN_AGE.get(category, 18)

    def _get_cancellation_penalty(self, supplier_code: str, hours_before_pickup: float, total_amount: float) -> Tuple[float, float]:
        """Calculate penalty and refund amounts based on cancellation policies.
        Returns (penalty_amount, refund_amount)."""
        policies = self.config.cancellation_policies.get(supplier_code, [])
        days_before = hours_before_pickup / 24.0

        # Default tiers if no supplier-specific policies (G30):
        # >48h -> 0%, 24-48h -> 50%, <24h -> 100%
        if not policies:
            if hours_before_pickup >= 48:
                return 0.0, total_amount
            elif hours_before_pickup >= 24:
                return round(total_amount * 0.5, 2), round(total_amount * 0.5, 2)
            else:
                return total_amount, 0.0

        # Find applicable tier
        for policy in policies:
            metric_min = policy.get("metric_min", 0)
            metric_max = policy.get("metric_max", 90)
            # Policies are in DAYS; we compare against pickup in days before
            if metric_min <= days_before < metric_max:
                fee_type = policy.get("fee_type", "PERCENTAGE")
                fee_value = policy.get("fee_value", 0)
                if fee_type == "PERCENTAGE":
                    penalty = round(total_amount * fee_value / 100.0, 2)
                else:
                    penalty = float(fee_value)
                refund = round(max(0, total_amount - penalty), 2)
                return penalty, refund

        # Default: no penalty if no policy matches (shouldn't happen)
        return 0.0, total_amount

    def _validate_coverage_selection(self, selected_coverage: List[str], driver_age: int, included_coverage: List[str]) -> List[str]:
        """Validate and fix coverage selections. Returns adjusted coverage list or raises ValueError."""
        coverage_set = set(selected_coverage)

        # G15: If SCDW selected, CDW must be included
        if "SCDW" in coverage_set and "CDW" not in coverage_set:
            coverage_set.add("CDW")

        # G15: If LDW selected without CDW, auto-add CDW
        if "LDW" in coverage_set and "CDW" not in coverage_set:
            coverage_set.add("CDW")

        # G15: SLI cannot be selected without CDW or LDW
        if "SLI" in coverage_set:
            if "CDW" not in coverage_set and "LDW" not in coverage_set:
                raise ValueError("INVALID_COVERAGE")

        # G46: If driver under 21, SCDW not available
        if driver_age < 21 and "SCDW" in coverage_set:
            raise ValueError("INVALID_COVERAGE")

        # G47: If driver over 70, LDW is mandatory
        if driver_age > 70 and "LDW" not in coverage_set:
            coverage_set.add("LDW")

        # Check all selected coverages exist
        for code in coverage_set:
            if code not in self.config.coverage_types:
                raise ValueError("INVALID_COVERAGE")

        return sorted(coverage_set)

    def _validate_equipment_list(self, equipment: List[Dict[str, Any]], pickup_location_code: str) -> None:
        """Validate equipment availability and overlap rules. Raises ValueError."""
        codes_in_request = [eq["code"] for eq in equipment]
        quantities = {}
        for eq in equipment:
            code = eq["code"]
            qty = eq.get("quantity", 1)
            if code in quantities:
                quantities[code] += qty
            else:
                quantities[code] = qty

        for code, qty in quantities.items():
            equip_def = self.config.special_equipment.get(code)
            if equip_def is None:
                raise ValueError("EQUIPMENT_UNAVAILABLE")
            # Check location availability
            if equip_def.location_code is not None and equip_def.location_code != pickup_location_code:
                raise ValueError("EQUIPMENT_UNAVAILABLE")
            # Check max_quantity
            if qty > equip_def.max_quantity:
                raise ValueError("QUANTITY_EXCEEDED")
            # G17: max_quantity=0 means globally unavailable
            if equip_def.max_quantity == 0:
                raise ValueError("EQUIPMENT_UNAVAILABLE")

        # G45: NAV and NVS cannot both be on same booking
        if "NAV" in codes_in_request and "NVS" in codes_in_request:
            raise ValueError("EQUIPMENT_UNAVAILABLE")

        # G45: No more than 2 child seats total; must be from different age categories
        child_seats = [c for c in codes_in_request if c in ("CSI", "CSB", "CST")]
        total_child = sum(quantities.get(c, 0) for c in child_seats)
        if total_child > 2:
            raise ValueError("QUANTITY_EXCEEDED")

    def _compute_coverage_cost(self, selected_coverage: List[str], included_coverage: List[str], days: int, driver_age: int = None) -> float:
        """Compute cost of selected coverage not included in base rate.

        Args:
            selected_coverage: List of coverage codes selected.
            included_coverage: List of coverage codes included in base rate.
            days: Number of rental days.
            driver_age: Driver age for age-based rate adjustments (G46: SLI higher rate for under-25).

        Returns:
            Total coverage cost.
        """
        total = 0.0
        for code in selected_coverage:
            ct = self.config.coverage_types.get(code)
            if ct is None:
                continue
            if code not in included_coverage and ct.daily_rate > 0:
                rate = ct.daily_rate
                # G46: SLI higher daily rate for drivers under 25
                if code == "SLI" and driver_age is not None and driver_age < 25:
                    rate = round(rate * 1.5, 2)
                total += rate * days
        return round(total, 2)

    def _compute_equipment_cost(self, equipment: List[Dict[str, Any]], days: int) -> float:
        """Compute cost of equipment (G26: full daily rate per day, no proration)."""
        total = 0.0
        for eq in equipment:
            code = eq["code"]
            qty = eq.get("quantity", 1)
            equip_def = self.config.special_equipment.get(code)
            if equip_def is None:
                continue
            total += equip_def.daily_rate * days * qty
        return round(total, 2)

    def _check_availability_and_reprice(self, offer_id: str) -> Optional[str]:
        """Re-check availability and price. Returns None on success, or error string."""
        offer = self.config.offers.get(offer_id)
        if offer is None:
            return "OFFER_NOT_FOUND"
        if self._is_offer_expired(offer):
            return "OFFER_EXPIRED"

        # Use original base from rate_detail (preserved at search time)
        seq_num = int(offer.id.split("-")[1])
        rd_ref = self.config.rate_details.get(offer_id)
        orig_base = rd_ref.base_rate if rd_ref else offer.base_rate_amount

        if seq_num % 3 == 0:
            # Decrease by 5%
            new_base = round(orig_base * 0.95, 2)
            change_pct = -5.0
        elif seq_num % 3 == 1:
            # Increase by 5% (≤10%)
            new_base = round(orig_base * 1.05, 2)
            change_pct = 5.0
        else:
            # Increase by 15% (>10%)
            new_base = round(orig_base * 1.15, 2)
            change_pct = 15.0

        # Update offer pricing
        days = self._compute_rental_days(offer.pickup_date_time, offer.dropoff_date_time)
        total_fees, taxes, total, fee_items = self._compute_offer_total(new_base, 0, days, [], offer.discount_amount)

        offer.base_rate_amount = new_base
        offer.estimated_total_amount = total
        offer.fees = fee_items
        offer.taxes = taxes
        offer.rate_guaranteed = (abs(change_pct) <= 10)

        # Note: rate_detail's base_rate preserved as original for rate-match comparison

        if change_pct > 10:
            return "PRICE_CHANGED_SIGNIFICANTLY"
        return None

    def _get_booking_by_id(self, booking_id: str) -> Optional[RentalBooking]:
        """Find a booking by ID or confirmation number."""
        if booking_id in self.config.bookings:
            return self.config.bookings[booking_id]
        for b in self.config.bookings.values():
            if b.confirmation_number == booking_id:
                return b
        return None

    def _find_booking_by_affiliate_ref(self, ref: str) -> Optional[RentalBooking]:
        """Find a booking by affiliate reference ID."""
        for b in self.config.bookings.values():
            if b.affiliate_reference_id == ref:
                return b
        return None

    # --------------------------------------------------------
    # Tools
    # --------------------------------------------------------

    @tool
    def search_vehicles(
        self,
        pickup_location_code: str = None,
        pickup_latitude: float = None,
        pickup_longitude: float = None,
        pickup_radius: int = 10,
        dropoff_location_code: str = None,
        pickup_date_time: str = None,
        dropoff_date_time: str = None,
        driver_age: int = 30,
        driver_country_code: str = "US",
        supplier_codes: list = None,
        excluded_supplier_codes: list = None,
        vehicle_category: str = None,
        transmission: str = None,
        min_passengers: int = None,
        fuel_policy: str = None,
        mileage_type: str = None,
        currency: str = "USD",
        max_results: int = 50,
    ) -> dict:
        """Search for available rental vehicles based on location, dates, and driver details.

        Args:
            pickup_location_code: IATA airport code or city code.
            pickup_latitude: Pickup geo-coordinate latitude (alternative to code).
            pickup_longitude: Pickup geo-coordinate longitude.
            pickup_radius: Search radius in km/miles when using coordinates. Default 10.
            dropoff_location_code: Dropoff code (same as pickup if null).
            pickup_date_time: ISO 8601 pickup datetime.
            dropoff_date_time: ISO 8601 return datetime.
            driver_age: Driver age for eligibility. Default 30.
            driver_country_code: ISO country code of driver's residence. Default "US".
            supplier_codes: List of supplier codes to include.
            excluded_supplier_codes: List of suppliers to exclude.
            vehicle_category: Filter by ACRISS category (E, C, I, S, F, P, L).
            transmission: A=Auto, M=Manual.
            min_passengers: Minimum passenger capacity.
            fuel_policy: Filter by fuel policy (FULL_FULL, SAME_SAME).
            mileage_type: UNLIMITED or LIMITED.
            currency: ISO 4217 currency for pricing. Default "USD".
            max_results: Max offers to return (capped at 200). Default 50.

        Returns:
            Dictionary with 'offers' list and optionally 'error'.
        """
        # G1: Driver age below 18
        if driver_age < 18:
            return {"offers": [], "error": "DRIVER_TOO_YOUNG"}

        # G2: Date range validation
        if not pickup_date_time or not dropoff_date_time:
            return {"offers": [], "error": "INVALID_DATE_RANGE"}

        p_dt = self._parse_datetime(pickup_date_time)
        d_dt = self._parse_datetime(dropoff_date_time)

        if d_dt <= p_dt:
            return {"offers": [], "error": "INVALID_DATE_RANGE"}

        rental_hours = (d_dt - p_dt).total_seconds() / 3600
        if rental_hours < 24:
            return {"offers": [], "error": "INVALID_DATE_RANGE"}
        if rental_hours > 90 * 24:
            return {"offers": [], "error": "INVALID_DATE_RANGE"}

        # G3: Resolve pickup location
        resolved_codes = []
        if pickup_location_code:
            resolved = self._resolve_location_codes(pickup_location_code)
            if not resolved:
                return {"offers": [], "error": "INVALID_LOCATION"}
            resolved_codes = resolved
        elif pickup_latitude is not None and pickup_longitude is not None:
            # Coordinate search: use all locations (simplified)
            resolved_codes = list(self.config.rental_locations.keys())
        else:
            return {"offers": [], "error": "INVALID_LOCATION"}

        # Resolve dropoff
        dropoff_code = dropoff_location_code if dropoff_location_code else resolved_codes[0]
        dropoff_resolved = self._resolve_location(dropoff_code)
        if dropoff_resolved is None:
            return {"offers": [], "error": "INVALID_LOCATION"}

        # G4: Supplier filters (mutually exclusive)
        supplier_filter = None
        if supplier_codes is not None and excluded_supplier_codes is not None:
            # Both provided - treat as invalid, return no results
            return {"offers": [], "error": "NO_AVAILABILITY"}
        if supplier_codes is not None:
            supplier_filter = set(supplier_codes)
        if excluded_supplier_codes is not None:
            excluded = set(excluded_supplier_codes)
            supplier_filter = set(self.config.suppliers.keys()) - excluded

        # Get locations for search
        search_locations = []
        for code in resolved_codes:
            loc = self.config.rental_locations.get(code)
            if loc and (supplier_filter is None or loc.supplier_code in supplier_filter):
                search_locations.append(loc)

        if not search_locations:
            return {"offers": [], "error": "NO_AVAILABILITY"}

        # Currency check
        if currency != "USD":
            return {"offers": [], "error": "CURRENCY_NOT_SUPPORTED"}

        # Build offers
        offers = []
        days = self._compute_rental_days(pickup_date_time, dropoff_date_time)

        for loc in search_locations:
            supp_code = loc.supplier_code
            # Find vehicles for this supplier
            supp_vehicles = [v for v in self.config.vehicles.values() if v.supplier_code == supp_code]
            if not supp_vehicles:
                continue

            for vehicle in supp_vehicles:
                # G5: Filter by minimum age for category
                min_age = self._get_min_age_for_category(vehicle.category)
                if driver_age < min_age:
                    continue

                # Apply filters
                if vehicle_category and vehicle.category != vehicle_category:
                    continue
                if transmission and vehicle.transmission != transmission:
                    continue
                if min_passengers and vehicle.max_passengers < min_passengers:
                    continue
                if fuel_policy and fuel_policy != "FULL_FULL":
                    # Only FULL_FULL is common default; skip if filtering for other
                    if fuel_policy != "FULL_FULL":
                        continue

                # Mileage type filter
                if mileage_type == "UNLIMITED":
                    pass  # All default to UNL
                elif mileage_type == "LIMITED":
                    # Skip offers with UNL
                    continue  # All default to UNL in our simplified model

                # Compute pricing
                daily_rate = self._get_daily_rate(vehicle.acriss_code)
                base_rate = round(daily_rate * days, 2)
                total_fees, taxes, total, fee_items = self._compute_offer_total(base_rate, daily_rate, days, [])

                # Create offer
                offer_id = self._generate_offer_id()
                created_at = self.config.current_time
                expires_at = self._add_minutes(created_at, 90)

                offer = VehicleOffer(
                    id=offer_id,
                    supplier_code=supp_code,
                    vehicle_acriss=vehicle.acriss_code,
                    pickup_location_code=loc.code,
                    dropoff_location_code=dropoff_resolved,
                    pickup_date_time=pickup_date_time,
                    dropoff_date_time=dropoff_date_time,
                    status="AVAILABLE",
                    base_rate_amount=base_rate,
                    base_rate_period="DAILY",
                    currency="USD",
                    estimated_total_amount=total,
                    discount_amount=0,
                    fees=fee_items,
                    taxes=taxes,
                    mileage_allowance="UNL",
                    extra_mileage_charge=0,
                    fuel_policy="FULL_FULL",
                    rate_guaranteed=True,
                    included_coverage=["CDW"],
                    excess_amount=1500.0,
                    created_at=created_at,
                    expires_at=expires_at,
                )

                # Also create RateDetail (preserves original base_rate for rate-match)
                rd = RateDetail(
                    offer_id=offer_id,
                    base_rate=base_rate,
                    currency="USD",
                    additional_day_rate=round(daily_rate, 2),
                    additional_hour_rate=round(daily_rate / 4, 2),
                    drop_off_charge=0 if loc.code == dropoff_resolved else 50.0,
                    young_driver_surcharge=25.0 if 18 <= driver_age <= 24 else 0,
                    additional_driver_fee=13.50,
                    equipment_prices=[
                        {"code": eq.code, "amount": eq.daily_rate, "currency": "USD", "per_day": True}
                        for eq in self.config.special_equipment.values()
                        if eq.location_code is None or eq.location_code == loc.code
                    ],
                    coverage_options=[
                        {"code": ct.code, "name": ct.name, "amount": ct.daily_rate, "currency": "USD", "per_day": True, "excess": ct.excess_amount}
                        for ct in self.config.coverage_types.values()
                        if ct.is_optional
                    ],
                    cancellation_policies=self.config.cancellation_policies.get(supp_code, []),
                    mileage_policy={"allowance": "UNL", "unit": "MI", "extra_charge": 0.0},
                    fuel_policy_description="Full-to-Full: Pick up full, return full",
                    driver_requirements=[18, 99, 0, ["A", "B"]],
                    cross_border_allowed=(loc.country_code == self.config.rental_locations[dropoff_resolved].country_code),
                    cross_border_countries=[],
                    payment_methods_accepted=["CREDIT_CARD", "DEBIT_CARD"],
                )

                self.config.offers[offer_id] = offer
                self.config.rate_details[offer_id] = rd
                offers.append(offer)

                if len(offers) >= min(max_results, 200):
                    break
            if len(offers) >= min(max_results, 200):
                break

        if not offers:
            return {"offers": [], "error": "NO_AVAILABILITY"}

        # Return simplified offers as dicts
        return {
            "offers": [o.model_dump() for o in offers],
        }

    @tool
    def get_vehicle_details(self, offer_id: str, language: str = "ENG") -> dict:
        """Retrieve full pricing breakdown, policy conditions, and coverage options for an offer.

        Args:
            offer_id: ID of the VehicleOffer to inspect.
            language: Language for policy text content. Default "ENG".

        Returns:
            RateDetail object with full pricing and policy information.
        """
        offer = self.config.offers.get(offer_id)
        if offer is None:
            return {"error": "OFFER_NOT_FOUND"}

        # G6: Expired offer
        if self._is_offer_expired(offer):
            return {"error": "OFFER_EXPIRED"}

        # G7: Status not AVAILABLE
        if offer.status != "AVAILABLE":
            return {"error": "INVENTORY_CHANGED"}

        rd = self.config.rate_details.get(offer_id)
        if rd is None:
            return {"error": "OFFER_NOT_FOUND"}

        return {"rate_detail": rd.model_dump()}

    @tool
    def check_availability(self, offer_id: str, driver_age: int = None) -> dict:
        """Re-check live pricing and availability for an offer.

        Args:
            offer_id: ID of VehicleOffer.
            driver_age: Override driver age for pricing recalculation. Default None.

        Returns:
            Updated VehicleOffer with status_update field.
        """
        offer = self.config.offers.get(offer_id)
        if offer is None:
            return {"error": "OFFER_NOT_FOUND"}

        if self._is_offer_expired(offer):
            return {"error": "OFFER_EXPIRED"}

        # G9: Check if vehicle is still available
        # Deterministic: odd-numbered offers may become unavailable
        seq_num = int(offer.id.split("-")[1])
        if seq_num % 7 == 0:
            # Every 7th offer is no longer available
            offer.status = "CLOSED"
            return {"error": "NO_LONGER_AVAILABLE", "status_update": "NO_LONGER_AVAILABLE"}

        # G8: Extend expiry by 15 minutes
        offer.expires_at = self._add_minutes(offer.expires_at, 15)

        # Re-price
        status_update = self._check_availability_and_reprice(offer_id)

        # G10: Price changed significantly
        result = {
            "offer": offer.model_dump(),
            "status_update": status_update if status_update else "PRICE_UPDATED",
        }

        return result

    @tool
    def create_booking(
        self,
        offer_id: str,
        driver: dict,
        additional_drivers: list = None,
        selected_coverage: list = None,
        equipment: list = None,
        payment_method: str = "CREDIT_CARD",
        credit_card: dict = None,
        affiliate_reference_id: str = None,
        note: str = None,
        flight_number: str = None,
        payment_type: str = "GUARANTEE",
    ) -> dict:
        """Confirm a reservation for the selected vehicle.

        Args:
            offer_id: ID of the VehicleOffer to book.
            driver: Primary driver details dict (first_name, last_name, date_of_birth, email, phone,
                    address_line, city, country_code, postal_code, license_number,
                    license_country, license_date_of_issue).
            additional_drivers: List of AdditionalDriver dicts (max 3). Default None.
            selected_coverage: List of coverage codes. Default ["CDW"].
            equipment: List of {code, quantity} dicts. Default None.
            payment_method: CREDIT_CARD, DEBIT_CARD, VOUCHER. Default "CREDIT_CARD".
            credit_card: Dict {number, holder_name, vendor_code, expiry_date, cvv}. Required.
            affiliate_reference_id: Unique client reference (idempotency key). Default None.
            note: Special request (max 500 chars). Default None.
            flight_number: Arriving flight number. Default None.
            payment_type: GUARANTEE (hold only, no charge) or PREPAID (charge at booking). Default "GUARANTEE".

        Returns:
            RentalBooking object with confirmation details.
        """
        # G19: Idempotency check
        if affiliate_reference_id:
            existing = self._find_booking_by_affiliate_ref(affiliate_reference_id)
            if existing is not None:
                return {"booking": existing.model_dump(), "duplicate": True}

        # Validate offer
        offer = self.config.offers.get(offer_id)
        if offer is None:
            return {"error": "OFFER_NOT_FOUND"}

        if self._is_offer_expired(offer):
            return {"error": "OFFER_EXPIRED"}

        if offer.status != "AVAILABLE":
            return {"error": "INVENTORY_LOST"}

        # Build Driver model
        try:
            driver_obj = Driver(**driver)
        except Exception:
            return {"error": "DRIVER_LICENSE_INVALID"}

        # Compute driver age
        driver_age = self._compute_age(driver_obj.date_of_birth, offer.pickup_date_time)

        # G11: Driver under 18
        if driver_age < 18:
            return {"error": "DRIVER_TOO_YOUNG"}

        # G5 check: minimum age for vehicle category
        vehicle = self.config.vehicles.get(offer.vehicle_acriss)
        if vehicle:
            min_age = self._get_min_age_for_category(vehicle.category)
            if driver_age < min_age:
                return {"error": "DRIVER_TOO_YOUNG"}

        # G13: License holding period check
        license_years = self._compute_license_years(driver_obj.license_date_of_issue, offer.pickup_date_time)
        if license_years < 1.0 and vehicle:
            if vehicle.category not in ("E", "C", "I"):
                return {"error": "DRIVER_LICENSE_INVALID"}

        # G14: Cross-border check
        pickup_loc = self.config.rental_locations.get(offer.pickup_location_code)
        dropoff_loc = self.config.rental_locations.get(offer.dropoff_location_code)
        is_cross_border = False
        if pickup_loc and dropoff_loc and pickup_loc.country_code != dropoff_loc.country_code:
            is_cross_border = True
            rd = self.config.rate_details.get(offer_id)
            if rd and not rd.cross_border_allowed:
                return {"error": "CROSS_BORDER_NOT_ALLOWED"}

        # Validate and fix coverage
        if selected_coverage is None:
            selected_coverage = ["CDW"]

        try:
            fixed_coverage = self._validate_coverage_selection(selected_coverage, driver_age, offer.included_coverage)
        except ValueError as e:
            return {"error": str(e)}

        # Validate equipment
        if equipment is None:
            equipment = []

        if equipment:
            try:
                self._validate_equipment_list(equipment, offer.pickup_location_code)
            except ValueError as e:
                err_str = str(e)
                if "QUANTITY_EXCEEDED" in err_str:
                    return {"error": "EQUIPMENT_UNAVAILABLE"}
                return {"error": err_str}

        # G18: Additional drivers limit
        add_drivers = additional_drivers or []
        if len(add_drivers) > 3:
            return {"error": "ADDITIONAL_DRIVERS_EXCEEDED"}

        # G20: Payment method validation
        if not credit_card:
            return {"error": "PAYMENT_FAILED"}

        vendor_code = credit_card.get("vendor_code", "").upper()
        rd = self.config.rate_details.get(offer_id)
        if rd:
            accepted = rd.payment_methods_accepted
            if vendor_code not in accepted:
                return {"error": "PAYMENT_FAILED"}

        # G21-G23: Rate match — compare original rate with current rate
        rd_check = self.config.rate_details.get(offer_id)
        original_base = rd_check.base_rate if rd_check else offer.base_rate_amount
        current_base = offer.base_rate_amount

        # If the rate has not been updated by check_availability, simulate rate now
        seq_num = int(offer.id.split("-")[1])
        if current_base == original_base:
            if seq_num % 3 == 0:
                current_base = round(original_base * 0.95, 2)
            elif seq_num % 3 == 1:
                current_base = round(original_base * 1.05, 2)
            else:
                current_base = round(original_base * 1.15, 2)

        change_pct = round((current_base - original_base) / original_base * 100, 2)

        if change_pct > 10:
            return {"error": "PRICE_CHANGED_SIGNIFICANTLY"}

        # Use the current rate
        effective_base = current_base
        # Update the offer if rate changed
        if current_base != offer.base_rate_amount:
            offer.base_rate_amount = current_base

        days = self._compute_rental_days(offer.pickup_date_time, offer.dropoff_date_time)

        # Compute young driver surcharge (G12)
        young_surcharge = 0.0
        if 18 <= driver_age <= 24:
            young_surcharge = round(25.0 * days, 2)

        # Compute additional driver fee
        add_driver_fee = 0.0
        if add_drivers:
            add_driver_fee = round(13.50 * len(add_drivers) * days, 2)

        # Compute drop-off charge
        drop_off_charge = 0.0
        if is_cross_border or (pickup_loc and dropoff_loc and pickup_loc.code != dropoff_loc.code):
            drop_off_charge = round(50.0 if rd else 0, 2)

        # Compute coverage cost
        coverage_cost = self._compute_coverage_cost(fixed_coverage, offer.included_coverage, days, driver_age)

        # Compute equipment cost
        equipment_cost = self._compute_equipment_cost(equipment, days)

        # Compute fees and taxes on base
        total_fees, taxes, _total, fee_items = self._compute_offer_total(effective_base, 0, days, [], 0)

        # Total
        base_amount = effective_base
        fees_and_taxes = round(total_fees + taxes, 2)
        total_amount = round(
            base_amount + fees_and_taxes + coverage_cost + equipment_cost
            + young_surcharge + add_driver_fee + drop_off_charge, 2
        )

        # Create booking
        booking_id = self._generate_booking_id()
        confirmation_number = self._generate_confirmation_number(booking_id)
        created_at = self.config.current_time

        # Build additional drivers with IDs
        add_driver_models = []
        for ad in add_drivers:
            ad_id = self._generate_driver_id()
            ad_copy = dict(ad)
            ad_copy["id"] = ad_id
            add_driver_models.append(ad_copy)

        # Card last four
        card_number = str(credit_card.get("number", ""))
        card_last_four = card_number[-4:] if len(card_number) >= 4 else "0000"

        # G24/G25: Payment type handling
        if payment_type.upper() not in ("GUARANTEE", "PREPAID"):
            payment_type = "GUARANTEE"
        else:
            payment_type = payment_type.upper()

        if payment_type == "PREPAID":
            # G25: PREPAID charges the total at booking time
            offer.pay_now = total_amount
            offer.pay_later = 0.0
            # Update estimated total to reflect prepaid amount
            offer.estimated_total_amount = total_amount

        booking = RentalBooking(
            id=booking_id,
            confirmation_number=confirmation_number,
            status="CONFIRMED",
            offer_id=offer_id,
            supplier_code=offer.supplier_code,
            pickup_location_code=offer.pickup_location_code,
            dropoff_location_code=offer.dropoff_location_code,
            pickup_date_time=offer.pickup_date_time,
            dropoff_date_time=offer.dropoff_date_time,
            vehicle_acriss=offer.vehicle_acriss,
            driver=driver_obj.model_dump(),
            additional_drivers=add_driver_models,
            selected_coverage=fixed_coverage,
            equipment=equipment,
            total_amount=total_amount,
            original_total_amount=total_amount,
            currency="USD",
            base_amount=base_amount,
            fees_and_taxes=fees_and_taxes,
            coverage_cost=coverage_cost,
            equipment_cost=equipment_cost,
            young_driver_surcharge=young_surcharge,
            additional_driver_fee=add_driver_fee,
            drop_off_charge=drop_off_charge,
            mileage_policy={"allowance": "UNL", "unit": "MI", "extra_charge": 0.0},
            fuel_policy=offer.fuel_policy,
            payment_type=payment_type,
            credit_card_last_four=card_last_four,
            affiliate_reference_id=affiliate_reference_id,
            created_at=created_at,
            modified_at=created_at,
        )

        self.config.bookings[booking_id] = booking

        # Update offer status to reflect it's been booked
        offer.status = "CLOSED"

        return {
            "booking": booking.model_dump(),
            "price_change_warning": (change_pct > 0 and change_pct <= 10),
        }

    @tool
    def get_booking(self, booking_id: str, language: str = "ENG") -> dict:
        """Retrieve full details of an existing booking.

        Args:
            booking_id: Booking UUID or confirmation_number.
            language: Language for policy text. Default "ENG".

        Returns:
            RentalBooking object.
        """
        booking = self._get_booking_by_id(booking_id)
        if booking is None:
            return {"error": "BOOKING_NOT_FOUND"}

        return {"booking": booking.model_dump()}

    @tool
    def list_bookings(
        self,
        status: str = None,
        supplier_code: str = None,
        pickup_location_code: str = None,
        driver_email: str = None,
        date_from: str = None,
        date_to: str = None,
        affiliate_reference_id: str = None,
        page: int = 1,
        per_page: int = 20,
    ) -> dict:
        """List bookings with optional filters.

        Args:
            status: Filter by status (PENDING, CONFIRMED, AMENDED, CANCELLED, CHECKED_OUT, CLOSED).
            supplier_code: Filter by supplier.
            pickup_location_code: Filter by pickup location.
            driver_email: Filter by driver email.
            date_from: Created after (ISO 8601 date).
            date_to: Created before (ISO 8601 date).
            affiliate_reference_id: Filter by client reference.
            page: Page number. Default 1.
            per_page: Results per page (max 100). Default 20.

        Returns:
            Dictionary with 'bookings' list and 'total' count.
        """
        per_page = min(per_page, 100)
        results = []

        for booking in self.config.bookings.values():
            # G41: Apply filters
            if status and booking.status != status:
                continue
            if supplier_code and booking.supplier_code != supplier_code:
                continue
            if pickup_location_code and booking.pickup_location_code != pickup_location_code:
                continue
            if driver_email:
                bd = booking.driver
                if bd.get("email") != driver_email:
                    continue
            if affiliate_reference_id and booking.affiliate_reference_id != affiliate_reference_id:
                continue
            if date_from:
                if booking.created_at[:10] < date_from[:10]:
                    continue
            if date_to:
                if booking.created_at[:10] > date_to[:10]:
                    continue
            results.append(booking)

        # Sort deterministically by created_at then id
        results.sort(key=lambda b: (b.created_at, b.id))

        # G42: Paginate
        total = len(results)
        start = (page - 1) * per_page
        end = start + per_page
        page_results = results[start:end]

        return {
            "bookings": [b.model_dump() for b in page_results],
            "total": total,
            "page": page,
            "per_page": per_page,
        }

    @tool
    def cancel_booking(self, booking_id: str, reason: str = None, simulate: bool = False) -> dict:
        """Cancel a booking and calculate applicable penalties.

        Args:
            booking_id: Booking to cancel.
            reason: Optional cancellation reason.
            simulate: If true, returns penalty estimate without cancelling. Default False.

        Returns:
            Dict with status, refund_amount, penalty_amount, currency, cancelled_at.
        """
        booking = self._get_booking_by_id(booking_id)
        if booking is None:
            return {"error": "BOOKING_NOT_FOUND"}

        # G27: Already cancelled
        if booking.status == "CANCELLED":
            return {"error": "BOOKING_ALREADY_CANCELLED"}

        # G28: Checked out or closed
        if booking.status in ("CHECKED_OUT", "CLOSED"):
            return {"error": "BOOKING_CHECKED_OUT"}

        # Calculate hours before pickup
        now = self._now()
        pickup = self._parse_datetime(booking.pickup_date_time)
        hours_before = (pickup - now).total_seconds() / 3600

        # G56: Penalty based on original total (preserved in original_total_amount)
        original_total = booking.original_total_amount

        # G30: Apply penalty tiers
        penalty, refund = self._get_cancellation_penalty(booking.supplier_code, hours_before, original_total)

        if simulate:
            # G29: Return estimate without changing status
            return {
                "status": booking.status,
                "refund_amount": refund,
                "penalty_amount": penalty,
                "currency": "USD",
                "cancelled_at": None,
            }

        # Perform cancellation
        cancelled_at = self.config.current_time
        booking.status = "CANCELLED"
        booking.cancelled_at = cancelled_at
        booking.cancel_reason = reason
        booking.refund_amount = refund
        booking.penalty_amount = penalty
        booking.modified_at = cancelled_at

        # G31: GUARANTEE payment - release hold and charge penalty
        # (simulated - no actual payment processing)

        return {
            "status": "CANCELLED",
            "refund_amount": refund,
            "penalty_amount": penalty,
            "currency": "USD",
            "cancelled_at": cancelled_at,
        }

    @tool
    def modify_booking(
        self,
        booking_id: str,
        dropoff_location_code: str = None,
        dropoff_date_time: str = None,
        selected_coverage: list = None,
        equipment: list = None,
        additional_drivers: list = None,
        note: str = None,
    ) -> dict:
        """Modify selected fields of an existing booking.

        Args:
            booking_id: Booking to modify.
            dropoff_location_code: New dropoff location.
            dropoff_date_time: New return datetime.
            selected_coverage: New coverage selections.
            equipment: New equipment list (replaces existing).
            additional_drivers: New additional driver list (replaces existing).
            note: Updated special request.

        Returns:
            Updated RentalBooking with status AMENDED.
        """
        booking = self._get_booking_by_id(booking_id)
        if booking is None:
            return {"error": "BOOKING_NOT_FOUND"}

        # G32: Status check
        if booking.status in ("CANCELLED", "CHECKED_OUT", "CLOSED"):
            status_map = {"CANCELLED": "BOOKING_CANCELLED", "CHECKED_OUT": "BOOKING_CHECKED_OUT", "CLOSED": "BOOKING_CHECKED_OUT"}
            return {"error": status_map.get(booking.status, "BOOKING_CANCELLED")}

        # G33: Cannot change pickup location, pickup datetime, or vehicle class
        # (These are not in the parameters so they can't be changed - the
        #  modify_booking only accepts dropoff changes, not pickup changes)

        modified = False
        current_time = self.config.current_time
        days = self._compute_rental_days(booking.pickup_date_time, booking.dropoff_date_time)

        # Get current offer for pricing context
        offer = self.config.offers.get(booking.offer_id)
        if offer is None:
            return {"error": "BOOKING_NOT_FOUND"}

        # Handle dropoff location change
        new_dropoff_code = dropoff_location_code or booking.dropoff_location_code
        new_dropoff_dt = dropoff_date_time or booking.dropoff_date_time

        if dropoff_location_code and dropoff_location_code != booking.dropoff_location_code:
            # Validate location
            resolved = self._resolve_location(dropoff_location_code)
            if resolved is None:
                return {"error": "MODIFICATION_NOT_ALLOWED"}
            booking.dropoff_location_code = resolved
            new_dropoff_code = resolved
            modified = True

        if dropoff_date_time and dropoff_date_time != booking.dropoff_date_time:
            # Validate date range
            p_dt = self._parse_datetime(booking.pickup_date_time)
            d_dt = self._parse_datetime(dropoff_date_time)
            if d_dt <= p_dt:
                return {"error": "MODIFICATION_NOT_ALLOWED"}
            rental_hours = (d_dt - p_dt).total_seconds() / 3600
            if rental_hours > 90 * 24:
                return {"error": "MODIFICATION_NOT_ALLOWED"}
            booking.dropoff_date_time = dropoff_date_time
            new_dropoff_dt = dropoff_date_time
            modified = True

        # If dates changed, recalculate days
        if modified:
            days = self._compute_rental_days(booking.pickup_date_time, new_dropoff_dt)

        # Handle coverage changes (G34: repriced at current rates)
        if selected_coverage is not None:
            # Get driver age from stored driver
            stored_driver = booking.driver
            driver_age = self._compute_age(stored_driver.get("date_of_birth", "2000-01-01"), booking.pickup_date_time)
            try:
                fixed_coverage = self._validate_coverage_selection(selected_coverage, driver_age, ["CDW"])
            except ValueError as e:
                return {"error": str(e)}
            booking.selected_coverage = fixed_coverage
            modified = True

        # Handle equipment changes
        if equipment is not None:
            if equipment:
                try:
                    self._validate_equipment_list(equipment, booking.pickup_location_code)
                except ValueError as e:
                    err_str = str(e)
                    if "EQUIPMENT_UNAVAILABLE" in err_str:
                        return {"error": "EQUIPMENT_UNAVAILABLE"}
                    return {"error": "EQUIPMENT_UNAVAILABLE"}
            booking.equipment = equipment
            modified = True

        # Handle additional drivers
        if additional_drivers is not None:
            if len(additional_drivers) > 3:
                return {"error": "ADDITIONAL_DRIVERS_EXCEEDED"}
            add_driver_models = []
            for ad in additional_drivers:
                ad_id = self._generate_driver_id()
                ad_copy = dict(ad)
                ad_copy["id"] = ad_id
                add_driver_models.append(ad_copy)
            booking.additional_drivers = add_driver_models
            modified = True

        # Note parameter accepted for API compatibility (field not in model)

        if not modified:
            return {"booking": booking.model_dump()}

        # G34: Recalculate pricing at current rates
        daily_rate = self._get_daily_rate(booking.vehicle_acriss)
        base_amount = round(daily_rate * days, 2)
        total_fees, taxes, _, fee_items = self._compute_offer_total(base_amount, daily_rate, days, [], 0)

        # Recompute coverage cost
        coverage_cost = self._compute_coverage_cost(booking.selected_coverage, ["CDW"], days, driver_age)

        # Recompute equipment cost
        equipment_cost = self._compute_equipment_cost(booking.equipment, days)

        # Recompute young driver surcharge
        stored_driver = booking.driver
        driver_age = self._compute_age(stored_driver.get("date_of_birth", "2000-01-01"), booking.pickup_date_time)
        young_surcharge = 0.0
        if 18 <= driver_age <= 24:
            young_surcharge = round(25.0 * days, 2)

        # Recompute additional driver fee
        add_driver_fee = round(13.50 * len(booking.additional_drivers) * days, 2)

        # Recompute drop-off charge
        pickup_loc = self.config.rental_locations.get(booking.pickup_location_code)
        new_drop_loc = self.config.rental_locations.get(new_dropoff_code)
        drop_off_charge = 0.0
        if pickup_loc and new_drop_loc and pickup_loc.code != new_drop_loc.code:
            drop_off_charge = 50.0

        fees_and_taxes = round(total_fees + taxes, 2)
        total_amount = round(
            base_amount + fees_and_taxes + coverage_cost + equipment_cost
            + young_surcharge + add_driver_fee + drop_off_charge, 2
        )

        # Update booking
        booking.base_amount = base_amount
        booking.fees_and_taxes = fees_and_taxes
        booking.coverage_cost = coverage_cost
        booking.equipment_cost = equipment_cost
        booking.young_driver_surcharge = young_surcharge
        booking.additional_driver_fee = add_driver_fee
        booking.drop_off_charge = drop_off_charge
        booking.total_amount = total_amount
        booking.modified_at = current_time

        # G35: Set status to AMENDED
        if booking.status == "CONFIRMED":
            booking.status = "AMENDED"

        return {"booking": booking.model_dump()}

    @tool
    def add_equipment(
        self,
        booking_id: str,
        equipment: list,
        replace_existing: bool = False,
    ) -> dict:
        """Add equipment to an existing booking.

        Args:
            booking_id: Booking UUID.
            equipment: Array of {code, quantity} to add.
            replace_existing: If True, replaces all existing equipment. If False, appends.

        Returns:
            Updated RentalBooking.
        """
        booking = self._get_booking_by_id(booking_id)
        if booking is None:
            return {"error": "BOOKING_NOT_FOUND"}

        # G37: Cancelled or closed
        if booking.status == "CANCELLED":
            return {"error": "BOOKING_CANCELLED"}
        if booking.status == "CLOSED":
            return {"error": "BOOKING_CHECKED_OUT"}

        # G36: CHECKED_OUT is permitted for equipment
        # (no rejection needed)

        # Validate equipment
        try:
            self._validate_equipment_list(equipment, booking.pickup_location_code)
        except ValueError as e:
            err_str = str(e)
            if "QUANTITY_EXCEEDED" in err_str:
                return {"error": "QUANTITY_EXCEEDED"}
            return {"error": "EQUIPMENT_UNAVAILABLE"}

        # G38/G39: Replace or append
        if replace_existing:
            booking.equipment = equipment
        else:
            # Append: merge quantities for same codes
            existing_map = {}
            for eq in booking.equipment:
                code = eq["code"]
                existing_map[code] = existing_map.get(code, 0) + eq.get("quantity", 1)
            for eq in equipment:
                code = eq["code"]
                qty = eq.get("quantity", 1)
                existing_map[code] = existing_map.get(code, 0) + qty

            # Re-validate after merge (check max_quantity)
            merged_list = [{"code": c, "quantity": q} for c, q in existing_map.items()]
            try:
                self._validate_equipment_list(merged_list, booking.pickup_location_code)
            except ValueError as e:
                return {"error": "QUANTITY_EXCEEDED"}

            booking.equipment = merged_list

        # Recalculate costs
        days = self._compute_rental_days(booking.pickup_date_time, booking.dropoff_date_time)
        equipment_cost = self._compute_equipment_cost(booking.equipment, days)
        booking.equipment_cost = equipment_cost

        # Recalculate total
        booking.total_amount = round(
            booking.base_amount + booking.fees_and_taxes + booking.coverage_cost
            + equipment_cost + booking.young_driver_surcharge
            + booking.additional_driver_fee + booking.drop_off_charge, 2
        )

        booking.modified_at = self.config.current_time
        if booking.status not in ("AMENDED", "CHECKED_OUT"):
            booking.status = "AMENDED"

        return {"booking": booking.model_dump()}

    @tool
    def generate_voucher(self, booking_id: str, format: str = "JSON") -> dict:
        """Generate a rent voucher/confirmation document for a booking.

        Args:
            booking_id: Booking to generate voucher for.
            format: JSON or PDF. Default "JSON".

        Returns:
            Voucher document (JSON object).
        """
        booking = self._get_booking_by_id(booking_id)
        if booking is None:
            return {"error": "BOOKING_NOT_FOUND"}

        # G40: Cancelled bookings
        if booking.status == "CANCELLED":
            return {"error": "BOOKING_CANCELLED"}

        # Build voucher
        pickup_loc = self.config.rental_locations.get(booking.pickup_location_code)
        dropoff_loc = self.config.rental_locations.get(booking.dropoff_location_code)
        supplier = self.config.suppliers.get(booking.supplier_code)
        vehicle = self.config.vehicles.get(booking.vehicle_acriss)

        voucher = {
            "voucher_type": "RENTAL_CONFIRMATION",
            "format": format,
            "confirmation_number": booking.confirmation_number,
            "booking_id": booking.id,
            "status": booking.status,
            "supplier": {
                "code": booking.supplier_code,
                "name": supplier.name if supplier else "",
                "phone": supplier.phone_number if supplier else "",
            },
            "pickup": {
                "location_code": booking.pickup_location_code,
                "name": pickup_loc.name if pickup_loc else "",
                "address": pickup_loc.address_line if pickup_loc else "",
                "city": pickup_loc.city if pickup_loc else "",
                "country": pickup_loc.country_code if pickup_loc else "",
                "datetime": booking.pickup_date_time,
            },
            "dropoff": {
                "location_code": booking.dropoff_location_code,
                "name": dropoff_loc.name if dropoff_loc else "",
                "address": dropoff_loc.address_line if dropoff_loc else "",
                "city": dropoff_loc.city if dropoff_loc else "",
                "country": dropoff_loc.country_code if dropoff_loc else "",
                "datetime": booking.dropoff_date_time,
            },
            "vehicle": {
                "acriss_code": booking.vehicle_acriss,
                "name": vehicle.name if vehicle else "",
                "transmission": vehicle.transmission if vehicle else "",
                "passengers": vehicle.max_passengers if vehicle else 0,
                "doors": vehicle.doors if vehicle else 0,
                "bags_large": vehicle.large_bags if vehicle else 0,
                "bags_small": vehicle.small_bags if vehicle else 0,
            },
            "driver": booking.driver,
            "additional_drivers": booking.additional_drivers,
            "coverage": booking.selected_coverage,
            "equipment": booking.equipment,
            "pricing": {
                "base_amount": booking.base_amount,
                "fees_and_taxes": booking.fees_and_taxes,
                "coverage_cost": booking.coverage_cost,
                "equipment_cost": booking.equipment_cost,
                "young_driver_surcharge": booking.young_driver_surcharge,
                "additional_driver_fee": booking.additional_driver_fee,
                "drop_off_charge": booking.drop_off_charge,
                "total_amount": booking.total_amount,
                "currency": booking.currency,
            },
            "fuel_policy": booking.fuel_policy,
            "mileage_policy": booking.mileage_policy,
            "payment_type": booking.payment_type,
            "created_at": booking.created_at,
            "modified_at": booking.modified_at,
        }

        return {"voucher": voucher}


TOOL_CLASS = CarRental
