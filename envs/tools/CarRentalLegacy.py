from typing import Dict, List, Optional, Any
from pydantic import BaseModel, Field, model_validator
from datetime import datetime, timedelta

from src.utils.decorator import tool


# ───────────────────────────── Database Schema ─────────────────────────────

class Supplier(BaseModel):
    """A rental car supplier/brand (e.g., Hertz, Avis)."""
    code: str = Field(..., description="IATA/Supplier code (e.g., ZE for Hertz)")
    name: str = Field(..., description="Full brand name")
    participation_level: str = Field(..., pattern=r"^[A-D]$", description="GDS participation level (A, B, C, D)")
    phone_number: str = Field(default="", description="Customer service phone number")


class RentalLocation(BaseModel):
    """A physical rental pickup/return location."""
    code: str = Field(..., description="Location code (e.g., JFK01)")
    name: str = Field(default="", description="Location description")
    supplier_code: str = Field(..., description="Supplier operating this location")
    location_type: str = Field(default="AIRPORT", description="Type (AIRPORT, CITY, etc.)")
    address_line: str = Field(default="", description="Street address")
    city: str = Field(default="", description="City name")
    country_code: str = Field(default="US", description="ISO 3166-1 alpha-2 country code")
    airport_code: str = Field(default="", description="Associated IATA airport code if applicable")


class Vehicle(BaseModel):
    """A vehicle type definition per ACRISS classification."""
    acriss_code: str = Field(..., description="4-character ACRISS classification code")
    name: str = Field(default="", description="Human-readable description (e.g., Toyota Corolla or similar)")
    category: str = Field(..., description="ACRISS category (E, C, I, S, F, P, L, etc.)")
    type: str = Field(default="C", description="ACRISS body type (C, D, F, V, etc.)")
    transmission: str = Field(default="A", description="Transmission/drive (A, M, etc.)")
    fuel_type: str = Field(default="R", description="Fuel type code (R, D, H, E)")
    air_conditioning: bool = Field(default=True, description="Whether the vehicle has air conditioning")
    max_passengers: int = Field(default=5, ge=1, description="Maximum passenger capacity")
    doors: int = Field(default=4, ge=2, description="Number of doors")
    large_bags: int = Field(default=2, ge=0, description="Large suitcase capacity")
    small_bags: int = Field(default=2, ge=0, description="Small bag capacity")
    supplier_code: str = Field(..., description="Supplier that operates this vehicle type")


class VehicleOffer(BaseModel):
    """A rental offer returned from a vehicle search."""
    id: str = Field(..., description="Unique offer identifier")
    supplier_code: str = Field(..., description="Rental supplier code")
    vehicle_acriss: str = Field(..., description="ACRISS code of the vehicle")
    pickup_location_code: str = Field(..., description="Pickup rental location code")
    dropoff_location_code: str = Field(..., description="Return rental location code")
    pickup_date_time: str = Field(..., description="ISO 8601 pickup datetime")
    dropoff_date_time: str = Field(..., description="ISO 8601 return datetime")
    status: str = Field(default="AVAILABLE", description="Availability status (AVAILABLE, CALL, CLOSED)")
    base_rate_amount: float = Field(default=0.0, ge=0.0, description="Base rental price")
    currency: str = Field(default="USD", description="ISO 4217 currency code")
    estimated_total_amount: float = Field(default=0.0, ge=0.0, description="Estimated total including fees and taxes")
    mileage_allowance: str = Field(default="UNL", description="Mileage allowance (UNL or distance+unit)")
    fuel_policy: str = Field(default="FULL_FULL", description="Fuel policy type (FULL_FULL, SAME_SAME, etc.)")
    excess_amount: float = Field(default=500.0, ge=0.0, description="Standard deductible in case of damage")
    created_at: str = Field(..., description="Offer creation timestamp")
    expires_at: str = Field(..., description="Offer expiration timestamp")
    last_refreshed_at: str = Field(default="", description="Timestamp of last price/availability check")


class CoverageType(BaseModel):
    """An insurance/coverage option."""
    code: str = Field(..., description="Coverage code (CDW, LDW, SCDW, etc.)")
    name: str = Field(default="", description="Display name")
    description: str = Field(default="", description="What it covers")
    daily_rate: float = Field(default=0.0, ge=0.0, description="Price per day")
    excess_amount: float = Field(default=0.0, ge=0.0, description="Deductible/excess amount")
    is_included: bool = Field(default=False, description="Whether included in base rate")


class SpecialEquipment(BaseModel):
    """A special equipment item available for rental."""
    code: str = Field(..., description="ACRISS equipment code (NAV, CSI, ADD, etc.)")
    name: str = Field(default="", description="Human-readable name")
    daily_rate: float = Field(default=0.0, ge=0.0, description="Price per day")
    max_quantity: int = Field(default=1, ge=1, description="Maximum orderable quantity")
    supplier_code: str = Field(..., description="Supplier that offers it")
    location_code: Optional[str] = Field(default=None, description="Location-specific availability (null if all locations)")
    available_from: Optional[str] = Field(default=None, description="Seasonal availability start (ISO 8601 date)")
    available_to: Optional[str] = Field(default=None, description="Seasonal availability end (ISO 8601 date)")


class Driver(BaseModel):
    """Primary driver information."""
    first_name: str = Field(..., description="Given name")
    last_name: str = Field(..., description="Family name")
    date_of_birth: str = Field(..., description="Date of birth (ISO 8601)")
    email: str = Field(default="", description="Contact email")
    phone: str = Field(default="", description="Contact phone number")
    address_line: str = Field(default="", description="Street address")
    city: str = Field(default="", description="City")
    country_code: str = Field(default="US", description="Country code (ISO 3166-1 alpha-2)")
    license_number: str = Field(..., description="Driver's license number")
    license_country: str = Field(default="US", description="License issuing country")
    license_date_of_issue: str = Field(..., description="License issue date (ISO 8601)")


class AdditionalDriver(BaseModel):
    """An additional driver on the booking."""
    id: str = Field(..., description="Unique identifier")
    first_name: str = Field(..., description="Given name")
    last_name: str = Field(..., description="Family name")
    date_of_birth: str = Field(..., description="Date of birth")
    license_number: str = Field(..., description="Driver's license number")
    license_country: str = Field(default="US", description="License country")


class RateDetail(BaseModel):
    """Full rate breakdown, policies, and options for an offer."""
    offer_id: str = Field(..., description="Parent offer ID")
    base_rate: float = Field(default=0.0, ge=0.0, description="Base rental rate")
    currency: str = Field(default="USD", description="Currency code")
    young_driver_surcharge: float = Field(default=0.0, ge=0.0, description="Daily surcharge for drivers under 25")
    additional_driver_fee: float = Field(default=0.0, ge=0.0, description="Per additional driver per day fee")
    drop_off_charge: float = Field(default=0.0, ge=0.0, description="One-way drop-off fee")
    cancellation_policies: List[dict] = Field(default_factory=list, description="List of cancellation policy tiers")
    coverage_options: List[CoverageType] = Field(default_factory=list, description="Available optional coverage upgrades")
    equipment_prices: List[SpecialEquipment] = Field(default_factory=list, description="Available equipment with prices")
    driver_requirements: List[str] = Field(default_factory=list, description="Minimum age, license requirements")
    cross_border_countries: List[str] = Field(default_factory=list, description="Countries where cross-border driving is permitted")
    payment_methods_accepted: List[str] = Field(default_factory=list, description="Accepted payment method types")


class RentalBooking(BaseModel):
    """A confirmed rental booking."""
    id: str = Field(..., description="Unique booking ID")
    confirmation_number: str = Field(default="", description="Supplier confirmation/locator code")
    status: str = Field(default="PENDING", description="Booking status (PENDING, CONFIRMED, AMENDED, CANCELLED, CHECKED_OUT, CLOSED)")
    offer_id: str = Field(..., description="Associated VehicleOffer ID")
    supplier_code: str = Field(..., description="Rental supplier code")
    pickup_location_code: str = Field(..., description="Pickup location code")
    dropoff_location_code: str = Field(..., description="Return location code")
    pickup_date_time: str = Field(..., description="Scheduled pickup datetime")
    dropoff_date_time: str = Field(..., description="Scheduled return datetime")
    vehicle_acriss: str = Field(..., description="ACRISS code of booked vehicle")
    driver: Driver = Field(..., description="Primary driver details")
    additional_drivers: List[AdditionalDriver] = Field(default_factory=list, description="List of AdditionalDriver objects")
    selected_coverage: List[str] = Field(default_factory=list, description="List of selected coverage codes")
    equipment: List[dict] = Field(default_factory=list, description="List of equipment {code, quantity}")
    total_amount: float = Field(default=0.0, ge=0.0, description="Total confirmed price")
    currency: str = Field(default="USD", description="Billing currency")
    base_amount: float = Field(default=0.0, ge=0.0, description="Base rental rate")
    fees_and_taxes: float = Field(default=0.0, ge=0.0, description="Mandatory fees and taxes")
    young_driver_surcharge: float = Field(default=0.0, ge=0.0, description="Young driver surcharge applied")
    additional_driver_fee: float = Field(default=0.0, ge=0.0, description="Additional driver fees")
    drop_off_charge: float = Field(default=0.0, ge=0.0, description="One-way drop-off fee")
    fuel_policy: str = Field(default="FULL_FULL", description="Fuel policy at booking time")
    payment_type: str = Field(default="GUARANTEE", description="GUARANTEE, PREPAID, or POSTPAID")
    credit_card_last_four: str = Field(default="", description="Last four digits of card used")
    affiliate_reference_id: Optional[str] = Field(default=None, description="Unique client reference for idempotency")
    created_at: str = Field(..., description="Booking creation timestamp")
    cancelled_at: Optional[str] = Field(default=None, description="Cancellation timestamp")
    refund_amount: float = Field(default=0.0, ge=0.0, description="Amount refunded if cancelled")
    penalty_amount: float = Field(default=0.0, ge=0.0, description="Cancellation penalty amount")
    payment_action: str = Field(default="HOLD", description="Whether a hold or charge was applied")
    loyalty_number_applied: Optional[str] = Field(default=None, description="Loyalty number used for discount")


class CarRentalScenario(BaseModel):
    """Top-level scenario model holding the complete car rental environment state."""
    current_time: str = Field(default="2025-01-15T10:00:00Z", description="Current time as ISO-8601 string")
    suppliers: Dict[str, Supplier] = Field(default_factory=dict, description="Suppliers keyed by code")
    locations: Dict[str, RentalLocation] = Field(default_factory=dict, description="Rental locations keyed by code")
    vehicles: Dict[str, Vehicle] = Field(default_factory=dict, description="Vehicle types keyed by ACRISS code")
    offers: Dict[str, VehicleOffer] = Field(default_factory=dict, description="Vehicle offers keyed by offer ID")
    rate_details: Dict[str, RateDetail] = Field(default_factory=dict, description="Rate details keyed by offer ID")
    bookings: Dict[str, RentalBooking] = Field(default_factory=dict, description="Bookings keyed by booking ID")
    equipment_catalog: Dict[str, SpecialEquipment] = Field(default_factory=dict, description="Equipment catalog keyed by code")
    loyalty_numbers: List[str] = Field(default_factory=list, description="Valid loyalty program numbers")
    next_booking_id: int = Field(default=1, ge=1, description="Sequential booking ID counter")
    next_offer_id: int = Field(default=1, ge=1, description="Sequential offer ID counter")
    booking_counter: int = Field(default=0, ge=0, description="Counter for generating confirmation numbers")

    @model_validator(mode="before")
    @classmethod
    def ensure_defaults(cls, data: Any) -> Any:
        """Ensure nested defaults are populated even when data is empty."""
        if isinstance(data, dict):
            for field_name, field_info in cls.model_fields.items():
                if field_name not in data or data[field_name] is None:
                    # Check if it's a model field that should default to empty dict
                    if hasattr(field_info, "default_factory") and field_info.default_factory is not None:
                        data[field_name] = field_info.default_factory()
                    elif field_info.default is not None:
                        data[field_name] = field_info.default
            # Ensure locations dict has at least some data for search to work
            if "locations" not in data or not data.get("locations"):
                data["locations"] = {}
            if "suppliers" not in data or not data.get("suppliers"):
                data["suppliers"] = {}
            if "vehicles" not in data or not data.get("vehicles"):
                data["vehicles"] = {}
            if "offers" not in data or not data.get("offers"):
                data["offers"] = {}
            if "rate_details" not in data or not data.get("rate_details"):
                data["rate_details"] = {}
            if "bookings" not in data or not data.get("bookings"):
                data["bookings"] = {}
            if "equipment_catalog" not in data or not data.get("equipment_catalog"):
                data["equipment_catalog"] = {}
            if "loyalty_numbers" not in data or not data.get("loyalty_numbers"):
                data["loyalty_numbers"] = []
        return data


DATABASE_SCHEMA = [
    Supplier,
    RentalLocation,
    Vehicle,
    VehicleOffer,
    CoverageType,
    SpecialEquipment,
    Driver,
    AdditionalDriver,
    RateDetail,
    RentalBooking,
    CarRentalScenario,
]


# ──────────────────────────── Environment Class ────────────────────────────

class CarRentalLegacy:
    """GDS-inspired car rental booking platform."""

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = CarRentalScenario(**config)

    # ───────── Private helpers ─────────

    def _parse_iso(self, dt_str: str) -> datetime:
        """Parse an ISO-8601 datetime string, handling 'Z' suffix."""
        if dt_str.endswith("Z"):
            dt_str = dt_str[:-1] + "+00:00"
        return datetime.fromisoformat(dt_str)

    def _now(self) -> datetime:
        """Return current time as datetime."""
        return self._parse_iso(self.config.current_time)

    def _rental_days(self, pickup_dt: str, dropoff_dt: str) -> int:
        """Calculate number of rental days (ceil)."""
        p = self._parse_iso(pickup_dt)
        d = self._parse_iso(dropoff_dt)
        diff = d - p
        if diff.total_seconds() <= 0:
            return 0
        days = diff.total_seconds() / 86400.0
        # Round up to nearest day, minimum 1
        import math
        return max(1, math.ceil(days))

    def _get_vehicle_category(self, acriss_code: str) -> str:
        """Get ACRISS category (first char) for a vehicle."""
        vehicle = self.config.vehicles.get(acriss_code)
        if vehicle:
            return vehicle.category
        # Fallback: first char of ACRISS code
        return acriss_code[0] if acriss_code else ""

    def _calculate_age(self, date_of_birth: str) -> int:
        """Calculate age from date of birth relative to current_time."""
        dob = self._parse_iso(date_of_birth)
        now = self._now()
        age = now.year - dob.year
        if (now.month, now.day) < (dob.month, dob.day):
            age -= 1
        return age

    def _months_since_license(self, license_date_of_issue: str) -> int:
        """Calculate months since license issue."""
        issue = self._parse_iso(license_date_of_issue)
        now = self._now()
        return (now.year - issue.year) * 12 + (now.month - issue.month)

    def _get_rate_detail(self, offer_id: str) -> Optional[RateDetail]:
        """Get rate detail for an offer."""
        return self.config.rate_details.get(offer_id)

    def _get_offer(self, offer_id: str) -> Optional[VehicleOffer]:
        """Get a vehicle offer."""
        return self.config.offers.get(offer_id)

    def _validate_equipment(
        self,
        equipment: List[dict],
        location_code: str,
        pickup_date_time: str,
        supplier_code: str,
    ) -> None:
        """Validate equipment availability, quantities, and conflicts."""
        if not equipment:
            return

        eq_by_code: Dict[str, int] = {}
        for eq in equipment:
            code = eq.get("code", "")
            qty = eq.get("quantity", 1)
            eq_by_code[code] = eq_by_code.get(code, 0) + qty

        pickup_date = self._parse_iso(pickup_date_time).date()

        # Check each equipment item
        for code, total_qty in eq_by_code.items():
            catalog_item = self.config.equipment_catalog.get(code)
            if not catalog_item:
                # Check in rate detail equipment_prices
                catalog_item = self._find_equipment_in_rate_details(code, supplier_code)

            if catalog_item is None:
                raise ValueError(f"Equipment code '{code}' not found in catalog")

            # Supplier match
            if catalog_item.supplier_code and catalog_item.supplier_code != supplier_code:
                raise ValueError(f"Equipment '{code}' not available from supplier '{supplier_code}'")

            # Location-specific availability
            if catalog_item.location_code and catalog_item.location_code != location_code:
                raise ValueError(f"Equipment '{code}' not available at location '{location_code}'")

            # Seasonal availability
            if catalog_item.available_from:
                avail_from = self._parse_iso(catalog_item.available_from).date()
                if pickup_date < avail_from:
                    raise ValueError(f"Equipment '{code}' is not available until {catalog_item.available_from}")
            if catalog_item.available_to:
                avail_to = self._parse_iso(catalog_item.available_to).date()
                if pickup_date > avail_to:
                    raise ValueError(f"Equipment '{code}' is not available after {catalog_item.available_to}")

            # Max quantity
            if total_qty > catalog_item.max_quantity:
                raise ValueError(
                    f"Equipment '{code}' max quantity is {catalog_item.max_quantity}, requested {total_qty}"
                )

            # Specific: child seat caps (CSI = child seat infant, CHD = child seat)
            if code in ("CSI", "CHD") and total_qty > 2:
                raise ValueError(f"Maximum of 2 child seats per booking, requested {total_qty}")

        # Conflict: handheld GPS (NAV) and built-in GPS (GPS) cannot be rented together
        has_handheld = "NAV" in eq_by_code
        has_builtin = "GPS" in eq_by_code
        if has_handheld and has_builtin:
            raise ValueError("Handheld GPS (NAV) and built-in GPS (GPS) cannot be rented together")

    def _find_equipment_in_rate_details(self, code: str, supplier_code: str) -> Optional[SpecialEquipment]:
        """Search rate details for an equipment item."""
        for rd in self.config.rate_details.values():
            for ep in rd.equipment_prices:
                if ep.code == code:
                    return ep
        return None

    def _find_coverage_by_code(self, offer_id: str, code: str) -> Optional[CoverageType]:
        """Find coverage option by code from rate detail."""
        rd = self._get_rate_detail(offer_id)
        if not rd:
            return None
        for cov in rd.coverage_options:
            if cov.code == code:
                return cov
        return None

    def _validate_coverage_hierarchy(self, selected_coverage: List[str]) -> None:
        """Validate that coverage selections form a valid hierarchy."""
        # SCDW requires CDW
        if "SCDW" in selected_coverage and "CDW" not in selected_coverage:
            raise ValueError("Super CDW (SCDW) requires basic CDW to be selected")

    def _validate_coverage_age(self, selected_coverage: List[str], driver_age: int) -> None:
        """Validate coverage age restrictions."""
        if "SCDW" in selected_coverage and driver_age < 21:
            raise ValueError("Super CDW (SCDW) is not available to drivers under 21")

    def _validate_driver_age_for_category(self, age: int, category: str) -> None:
        """Validate minimum driver age by vehicle category."""
        min_age = 18  # default for Economy
        if category in ("C",):  # Compact - 18
            min_age = 18
        elif category in ("E",):  # Economy - 18
            min_age = 18
        elif category in ("I", "S", "F"):  # Intermediate, Standard, Fullsize - 21
            min_age = 21
        elif category in ("P", "L"):  # Premium, Luxury - 25
            min_age = 25
        else:
            min_age = 18

        if age < min_age:
            raise ValueError(
                f"Minimum driver age for category '{category}' is {min_age}, driver is {age}"
            )

    def _validate_license_tenure(self, category: str, license_date_of_issue: str) -> None:
        """Validate license held for at least 12 months for Premium/Luxury."""
        if category in ("P", "L"):
            months = self._months_since_license(license_date_of_issue)
            if months < 12:
                raise ValueError(
                    f"Driver must hold a valid license for at least 12 months to rent "
                    f"category '{category}' vehicles (held {months} months)"
                )

    def _validate_rental_duration(self, pickup_date_time: str, dropoff_date_time: str) -> int:
        """Validate rental duration is between 1 and 90 days. Returns days."""
        days = self._rental_days(pickup_date_time, dropoff_date_time)
        if days < 1:
            raise ValueError("Minimum rental duration is 1 day (24 hours)")
        if days > 90:
            raise ValueError("Maximum rental duration is 90 days")
        return days

    def _validate_cross_border(
        self,
        pickup_location_code: str,
        dropoff_location_code: str,
        rate_detail: RateDetail,
    ) -> bool:
        """Check if cross-border is involved and validate. Returns True if cross-border."""
        pickup_loc = self.config.locations.get(pickup_location_code)
        dropoff_loc = self.config.locations.get(dropoff_location_code)

        if not pickup_loc or not dropoff_loc:
            return False

        if pickup_loc.country_code == dropoff_loc.country_code:
            return False  # Same country, no cross-border

        # Cross-border: check both countries are permitted
        if not rate_detail.cross_border_countries:
            raise ValueError("Cross-border driving is not permitted for this rental")

        if (
            pickup_loc.country_code not in rate_detail.cross_border_countries
            or dropoff_loc.country_code not in rate_detail.cross_border_countries
        ):
            raise ValueError(
                f"Cross-border driving from '{pickup_loc.country_code}' to "
                f"'{dropoff_loc.country_code}' is not permitted under this offer terms. "
                f"Permitted countries: {rate_detail.cross_border_countries}"
            )
        return True

    def _validate_payment_method(
        self,
        payment_method: str,
        credit_card: Optional[dict],
        rate_detail: RateDetail,
    ) -> dict:
        """Validate payment method and card acceptance. Returns validated card info."""
        accepted = rate_detail.payment_methods_accepted
        if not accepted:
            return credit_card or {}

        if payment_method not in accepted:
            raise ValueError(
                f"Payment method '{payment_method}' is not accepted. "
                f"Accepted methods: {accepted}"
            )

        if credit_card and "vendor_code" in credit_card:
            vendor = credit_card["vendor_code"]
            # Check vendor-specific acceptance
            if vendor not in accepted and vendor:
                raise ValueError(
                    f"Card vendor '{vendor}' is not accepted. Accepted vendors: {accepted}"
                )
        return credit_card or {}

    def _calculate_equipment_cost(self, equipment: List[dict], days: int, offer_id: str, supplier_code: str) -> float:
        """Calculate total equipment cost for the rental period."""
        total = 0.0
        for eq in equipment:
            code = eq.get("code", "")
            qty = eq.get("quantity", 1)
            # Find rate
            catalog_item = self.config.equipment_catalog.get(code)
            if not catalog_item:
                catalog_item = self._find_equipment_in_rate_details(code, supplier_code)
            daily = catalog_item.daily_rate if catalog_item else 0.0
            total += daily * qty * days
        return round(total, 2)

    def _calculate_coverage_cost(self, selected_coverage: List[str], days: int, offer_id: str) -> float:
        """Calculate total coverage cost."""
        total = 0.0
        rd = self._get_rate_detail(offer_id)
        if not rd:
            return 0.0
        for code in selected_coverage:
            for cov in rd.coverage_options:
                if cov.code == code and not cov.is_included:
                    total += cov.daily_rate * days
        return round(total, 2)

    def _is_offer_valid(self, offer: VehicleOffer) -> bool:
        """Check if an offer is still valid (not expired)."""
        now = self._now()
        expires = self._parse_iso(offer.expires_at)
        return offer.status == "AVAILABLE" and now < expires

    def _check_offer_revalidation(self, offer: VehicleOffer) -> None:
        """Check if offer needs re-validation (>15 min since last refresh)."""
        if not offer.last_refreshed_at:
            raise ValueError(
                "Offer has not been price-checked. Please use check_availability first."
            )
        now = self._now()
        last_refresh = self._parse_iso(offer.last_refreshed_at)
        if (now - last_refresh).total_seconds() > 900:  # 15 minutes
            raise ValueError(
                "Offer has not been re-validated in over 15 minutes. "
                "Please use check_availability to refresh pricing before booking."
            )

    def _apply_loyalty_discount(self, base_amount: float, loyalty_number: Optional[str]) -> tuple:
        """Apply loyalty discount if valid. Returns (discounted_amount, discount_applied)."""
        if not loyalty_number:
            return base_amount, False
        if loyalty_number in self.config.loyalty_numbers:
            discounted = round(base_amount * 0.95, 2)  # 5% discount
            return discounted, True
        return base_amount, False

    def _compute_fuel_charge(self, fuel_policy: str, days: int) -> float:
        """Compute fuel-related charges based on policy."""
        if fuel_policy == "PREPAID":
            return round(15.0 * days, 2)  # $15/day prepaid fuel
        return 0.0

    def _compute_amex_surcharge(self, vendor_code: str, total: float) -> float:
        """Compute AMEX surcharge (2%)."""
        if vendor_code and vendor_code.upper() == "AMEX":
            return round(total * 0.02, 2)
        return 0.0

    def _generate_booking_id(self) -> str:
        """Generate a unique booking ID."""
        bid = self.config.next_booking_id
        self.config.next_booking_id += 1
        return f"BK-{bid:06d}"

    def _generate_confirmation_number(self) -> str:
        """Generate a confirmation/locator number."""
        self.config.booking_counter += 1
        return f"CNF-{self.config.booking_counter:06d}"

    # ───────────────────── Agent Tools ─────────────────────

    @tool
    def search_vehicles(
        self,
        pickup_location_code: Optional[str] = None,
        pickup_latitude: Optional[float] = None,
        pickup_longitude: Optional[float] = None,
        dropoff_location_code: Optional[str] = None,
        pickup_date_time: Optional[str] = None,
        dropoff_date_time: Optional[str] = None,
        driver_age: int = 30,
        supplier_codes: Optional[List[str]] = None,
        vehicle_category: Optional[str] = None,
        transmission: Optional[str] = None,
        currency: str = "USD",
        max_results: int = 50,
    ) -> dict:
        """Search for available rental cars by location, dates, and optional filters.

        Args:
            pickup_location_code: IATA airport or city code for pickup.
            pickup_latitude: Pickup location latitude (alternative to code).
            pickup_longitude: Pickup location longitude.
            dropoff_location_code: Return location code (same as pickup if null).
            pickup_date_time: ISO 8601 pickup datetime.
            dropoff_date_time: ISO 8601 return datetime.
            driver_age: Driver age for eligibility and pricing.
            supplier_codes: List of supplier codes to include.
            vehicle_category: Filter by ACRISS category (E, C, I, S, F, P, L).
            transmission: Transmission filter: A=Auto, M=Manual.
            currency: ISO 4217 currency for pricing display.
            max_results: Maximum number of offers to return (capped at 200).

        Returns:
            Dictionary with a list of matching offers and metadata.
        """
        # For simplicity, return offers that match the filters.
        # In a real GDS, this would query supplier inventory.
        # Since the environment is state-based, we return offers that exist.
        results: list = []
        max_results = min(max_results, 200)

        for offer in self.config.offers.values():
            # Basic filters
            if pickup_location_code and offer.pickup_location_code != pickup_location_code:
                continue
            if dropoff_location_code and offer.dropoff_location_code != dropoff_location_code:
                continue
            if supplier_codes and offer.supplier_code not in supplier_codes:
                continue

            # Vehicle filters
            vehicle = self.config.vehicles.get(offer.vehicle_acriss)
            if vehicle:
                if vehicle_category and vehicle.category != vehicle_category:
                    continue
                if transmission and vehicle.transmission != transmission:
                    continue

            # Status check
            if offer.status != "AVAILABLE":
                continue

            # Not expired
            if not self._is_offer_valid(offer):
                continue

            results.append(offer.model_dump())
            if len(results) >= max_results:
                break

        return {
            "offers": results,
            "total_count": len(results),
            "currency": currency,
            "driver_age": driver_age,
        }

    @tool
    def get_vehicle_details(self, offer_id: str) -> dict:
        """Retrieve full pricing breakdown, coverage options, equipment, and policy conditions.

        Args:
            offer_id: ID of the VehicleOffer to inspect.

        Returns:
            RateDetail object with pricing and policy info.
        """
        offer = self._get_offer(offer_id)
        if not offer:
            raise ValueError(f"Offer '{offer_id}' not found")
        if not self._is_offer_valid(offer):
            raise ValueError(f"Offer '{offer_id}' is no longer available or has expired")

        rd = self._get_rate_detail(offer_id)
        if not rd:
            raise ValueError(f"Rate detail for offer '{offer_id}' not found")

        return rd.model_dump()

    @tool
    def check_availability(self, offer_id: str, driver_age: Optional[int] = None) -> dict:
        """Re-check live pricing and availability for an offer.

        Args:
            offer_id: ID of the VehicleOffer to re-check.
            driver_age: Override driver age for recalculation.

        Returns:
            Updated offer details with refreshed pricing and new expiry.
        """
        offer = self._get_offer(offer_id)
        if not offer:
            raise ValueError(f"Offer '{offer_id}' not found")

        # Simulate live refresh: update last_refreshed_at and extend expiry by 15 min
        now = self._now()
        offer.last_refreshed_at = self.config.current_time

        # Extend expiry by 15 minutes
        new_expiry = now + timedelta(minutes=15)
        # Format back to ISO string
        offer.expires_at = new_expiry.strftime("%Y-%m-%dT%H:%M:%SZ")

        # Simulate potential price change (in a real system this would query supplier)
        # For simulation, we keep the same price but note it was refreshed
        offer.status = "AVAILABLE"

        update_msg = "Price refreshed successfully. Offer extended by 15 minutes."
        return {
            "offer": offer.model_dump(),
            "message": update_msg,
        }

    @tool
    def create_booking(
        self,
        offer_id: str,
        driver: dict,
        additional_drivers: Optional[List[dict]] = None,
        selected_coverage: Optional[List[str]] = None,
        equipment: Optional[List[dict]] = None,
        payment_method: str = "CREDIT_CARD",
        credit_card: Optional[dict] = None,
        affiliate_reference_id: Optional[str] = None,
        flight_number: Optional[str] = None,
        loyalty_number: Optional[str] = None,
    ) -> dict:
        """Confirm a reservation for the selected vehicle.

        Args:
            offer_id: ID of the VehicleOffer to book.
            driver: Primary driver details (Driver object).
            additional_drivers: List of AdditionalDriver objects (max 3).
            selected_coverage: List of coverage codes (e.g., ["CDW", "SLI"]).
            equipment: List of equipment {code, quantity}.
            payment_method: Payment method type.
            credit_card: Credit card details (number, holder_name, vendor_code, expiry_date, cvv).
            affiliate_reference_id: Unique client reference for idempotency.
            flight_number: Arriving flight number for airport pickup synchronization.
            loyalty_number: Loyalty program membership number for discount.

        Returns:
            Booking confirmation with booking ID and details.
        """
        if selected_coverage is None:
            selected_coverage = ["CDW"]
        if additional_drivers is None:
            additional_drivers = []
        if equipment is None:
            equipment = []

        # ── Validate offer ──
        offer = self._get_offer(offer_id)
        if not offer:
            raise ValueError(f"Offer '{offer_id}' not found")
        if not self._is_offer_valid(offer):
            raise ValueError(f"Offer '{offer_id}' is no longer available or has expired")

        # ── Re-validation check (15 min rule) ──
        self._check_offer_revalidation(offer)

        # ── Parse driver ──
        driver_obj = Driver(**driver)
        driver_age = self._calculate_age(driver_obj.date_of_birth)

        # ── Validate rental duration ──
        self._validate_rental_duration(offer.pickup_date_time, offer.dropoff_date_time)
        days = self._rental_days(offer.pickup_date_time, offer.dropoff_date_time)

        # ── Validate driver age against vehicle category ──
        category = self._get_vehicle_category(offer.vehicle_acriss)
        self._validate_driver_age_for_category(driver_age, category)

        # ── Validate license tenure for Premium/Luxury ──
        self._validate_license_tenure(category, driver_obj.license_date_of_issue)

        # ── Get rate details ──
        rd = self._get_rate_detail(offer_id)
        if not rd:
            raise ValueError(f"Rate detail for offer '{offer_id}' not found")

        # ── Cross-border validation ──
        is_cross_border = self._validate_cross_border(
            offer.pickup_location_code, offer.dropoff_location_code, rd
        )

        # ── Additional drivers validation ──
        if len(additional_drivers) > 3:
            raise ValueError("Maximum of 3 additional drivers allowed")
        additional_driver_objs = []
        for ad in additional_drivers:
            additional_driver_objs.append(AdditionalDriver(**ad))

        # ── Coverage validation ──
        self._validate_coverage_hierarchy(selected_coverage)
        self._validate_coverage_age(selected_coverage, driver_age)

        # ── Equipment validation ──
        self._validate_equipment(
            equipment, offer.pickup_location_code, offer.pickup_date_time, offer.supplier_code
        )

        # ── Payment method validation ──
        card_info = self._validate_payment_method(payment_method, credit_card, rd)

        # ── Pricing calculation ──
        base_amount = offer.base_rate_amount

        # Loyalty discount
        discounted_amount, loyalty_applied = self._apply_loyalty_discount(base_amount, loyalty_number)
        if loyalty_applied:
            base_amount = discounted_amount

        # Young driver surcharge (age 18-24)
        young_surcharge = 0.0
        if 18 <= driver_age <= 24:
            young_surcharge = round(rd.young_driver_surcharge * days, 2)

        # Additional driver fee
        add_driver_fee = round(rd.additional_driver_fee * len(additional_driver_objs) * days, 2)

        # Drop-off charge (one-way)
        drop_off_charge = 0.0
        if offer.pickup_location_code != offer.dropoff_location_code:
            drop_off_charge = rd.drop_off_charge

        # Equipment cost
        equipment_cost = self._calculate_equipment_cost(equipment, days, offer_id, offer.supplier_code)

        # Coverage cost
        coverage_cost = self._calculate_coverage_cost(selected_coverage, days, offer_id)

        # Fuel charge
        fuel_charge = self._compute_fuel_charge(offer.fuel_policy, days)

        # Subtotal
        subtotal = base_amount + young_surcharge + add_driver_fee + drop_off_charge + equipment_cost + coverage_cost + fuel_charge

        # AMEX surcharge
        vendor_code = card_info.get("vendor_code", "") if card_info else ""
        amex_surcharge = self._compute_amex_surcharge(vendor_code, subtotal)

        # Fees and taxes (estimated ~12% of base)
        fees_and_taxes = round(subtotal * 0.12 + amex_surcharge, 2)

        total_amount = round(subtotal + fees_and_taxes, 2)

        # ── Payment type / action ──
        if payment_method.upper() == "PREPAID":
            payment_type = "PREPAID"
            payment_action = "CHARGE"
        else:
            payment_type = "GUARANTEE"
            payment_action = "HOLD"

        # ── Create booking ──
        booking_id = self._generate_booking_id()
        confirmation_number = self._generate_confirmation_number()

        credit_card_last_four = ""
        if credit_card and "number" in credit_card:
            cc_num = str(credit_card["number"])
            credit_card_last_four = cc_num[-4:] if len(cc_num) >= 4 else cc_num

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
            driver=driver_obj,
            additional_drivers=additional_driver_objs,
            selected_coverage=selected_coverage,
            equipment=equipment,
            total_amount=total_amount,
            currency=offer.currency,
            base_amount=base_amount,
            fees_and_taxes=fees_and_taxes,
            young_driver_surcharge=young_surcharge,
            additional_driver_fee=add_driver_fee,
            drop_off_charge=drop_off_charge,
            fuel_policy=offer.fuel_policy,
            payment_type=payment_type,
            credit_card_last_four=credit_card_last_four,
            affiliate_reference_id=affiliate_reference_id,
            created_at=self.config.current_time,
            payment_action=payment_action,
            loyalty_number_applied=loyalty_number if loyalty_applied else None,
        )

        self.config.bookings[booking_id] = booking

        return {
            "booking_id": booking_id,
            "confirmation_number": confirmation_number,
            "status": "CONFIRMED",
            "total_amount": total_amount,
            "currency": offer.currency,
            "payment_action": payment_action,
            "loyalty_discount_applied": loyalty_applied,
        }

    @tool
    def get_booking(self, booking_id: str) -> dict:
        """Retrieve full details of an existing booking by booking ID or confirmation number.

        Args:
            booking_id: Booking UUID or confirmation number.

        Returns:
            Full booking details.
        """
        # Try direct lookup
        booking = self.config.bookings.get(booking_id)
        if not booking:
            # Search by confirmation number
            for b in self.config.bookings.values():
                if b.confirmation_number == booking_id:
                    booking = b
                    break
        if not booking:
            raise ValueError(f"Booking '{booking_id}' not found")

        return booking.model_dump()

    @tool
    def list_bookings(
        self,
        status: Optional[str] = None,
        supplier_code: Optional[str] = None,
        driver_email: Optional[str] = None,
        page: int = 1,
        per_page: int = 20,
    ) -> dict:
        """List bookings with optional filters.

        Args:
            status: Filter by booking status.
            supplier_code: Filter by supplier code.
            driver_email: Filter by driver email.
            page: Page number for pagination.
            per_page: Results per page (max 100).

        Returns:
            Paginated list of bookings.
        """
        per_page = min(per_page, 100)
        filtered = []
        for booking in self.config.bookings.values():
            if status and booking.status != status:
                continue
            if supplier_code and booking.supplier_code != supplier_code:
                continue
            if driver_email and booking.driver.email != driver_email:
                continue
            filtered.append(booking.model_dump())

        total = len(filtered)
        start = (page - 1) * per_page
        end = start + per_page
        page_results = filtered[start:end]

        return {
            "bookings": page_results,
            "total": total,
            "page": page,
            "per_page": per_page,
            "total_pages": max(1, (total + per_page - 1) // per_page),
        }

    @tool
    def cancel_booking(self, booking_id: str, reason: Optional[str] = None, simulate: bool = False) -> dict:
        """Cancel a booking and calculate applicable cancellation penalty.

        Args:
            booking_id: Booking to cancel.
            reason: Optional cancellation reason.
            simulate: If true, returns penalty estimate without cancelling.

        Returns:
            Cancellation result with penalty and refund amounts.
        """
        booking = self.config.bookings.get(booking_id)
        if not booking:
            raise ValueError(f"Booking '{booking_id}' not found")

        if booking.status in ("CANCELLED", "CLOSED"):
            raise ValueError(f"Booking '{booking_id}' is already {booking.status}")

        # Calculate penalty based on time until pickup
        now = self._now()
        pickup = self._parse_iso(booking.pickup_date_time)
        hours_until_pickup = (pickup - now).total_seconds() / 3600.0

        penalty_percent = 0.0
        if hours_until_pickup <= 0:
            penalty_percent = 1.0  # 100% - no-show or after pickup
        elif hours_until_pickup < 2:
            penalty_percent = 1.0
        elif hours_until_pickup < 24:
            penalty_percent = 0.5  # 50%
        elif hours_until_pickup < 48:
            penalty_percent = 0.25  # 25%
        else:
            penalty_percent = 0.0  # Free cancellation

        penalty_amount = round(booking.total_amount * penalty_percent, 2)
        refund_amount = round(booking.total_amount - penalty_amount, 2)

        if simulate:
            return {
                "booking_id": booking_id,
                "status": booking.status,
                "estimated_penalty": penalty_amount,
                "estimated_refund": refund_amount,
                "hours_until_pickup": round(hours_until_pickup, 2),
                "cancellation_policy": f"{int(penalty_percent * 100)}% penalty",
                "simulate": True,
            }

        # Actually cancel
        booking.status = "CANCELLED"
        booking.cancelled_at = self.config.current_time
        booking.refund_amount = refund_amount
        booking.penalty_amount = penalty_amount

        return {
            "booking_id": booking_id,
            "status": "CANCELLED",
            "penalty_amount": penalty_amount,
            "refund_amount": refund_amount,
            "reason": reason,
        }

    @tool
    def modify_booking(
        self,
        booking_id: str,
        dropoff_location_code: Optional[str] = None,
        dropoff_date_time: Optional[str] = None,
        selected_coverage: Optional[List[str]] = None,
        equipment: Optional[List[dict]] = None,
        additional_drivers: Optional[List[dict]] = None,
    ) -> dict:
        """Modify selected fields of an existing booking.

        Args:
            booking_id: Booking to modify.
            dropoff_location_code: New dropoff location code.
            dropoff_date_time: New return datetime.
            selected_coverage: New coverage selections (replaces existing).
            equipment: New equipment list (replaces existing).
            additional_drivers: New additional driver list (replaces existing).

        Returns:
            Updated booking details with new pricing.
        """
        booking = self.config.bookings.get(booking_id)
        if not booking:
            raise ValueError(f"Booking '{booking_id}' not found")

        # Cannot modify after pickup
        now = self._now()
        pickup = self._parse_iso(booking.pickup_date_time)
        if now >= pickup:
            raise ValueError(
                "Cannot modify booking after the scheduled pickup time has passed"
            )

        # Cannot modify if checked out or closed or cancelled
        if booking.status in ("CHECKED_OUT", "CLOSED", "CANCELLED"):
            raise ValueError(f"Cannot modify a booking with status '{booking.status}'")

        # Get the offer for pricing (use current live rates)
        offer = self._get_offer(booking.offer_id)
        if not offer:
            raise ValueError("Associated offer not found for pricing")

        rd = self._get_rate_detail(booking.offer_id)
        if not rd:
            raise ValueError("Associated rate detail not found")

        # Update fields
        new_dropoff_location = dropoff_location_code or booking.dropoff_location_code
        new_dropoff_dt = dropoff_date_time or booking.dropoff_date_time

        # Validate rental duration with new dates
        self._validate_rental_duration(booking.pickup_date_time, new_dropoff_dt)
        days = self._rental_days(booking.pickup_date_time, new_dropoff_dt)

        # Validate cross-border with new dropoff location
        if dropoff_location_code and dropoff_location_code != booking.dropoff_location_code:
            self._validate_cross_border(booking.pickup_location_code, dropoff_location_code, rd)

        # Coverage updates
        new_coverage = selected_coverage if selected_coverage is not None else booking.selected_coverage
        self._validate_coverage_hierarchy(new_coverage)
        driver_age = self._calculate_age(booking.driver.date_of_birth)
        self._validate_coverage_age(new_coverage, driver_age)

        # Equipment updates
        new_equipment = equipment if equipment is not None else booking.equipment
        self._validate_equipment(
            new_equipment, booking.pickup_location_code, booking.pickup_date_time, booking.supplier_code
        )

        # Additional drivers
        new_add_drivers = additional_drivers if additional_drivers is not None else [ad.model_dump() for ad in booking.additional_drivers]
        if len(new_add_drivers) > 3:
            raise ValueError("Maximum of 3 additional drivers allowed")
        new_add_driver_objs = [AdditionalDriver(**ad) if isinstance(ad, dict) else ad for ad in new_add_drivers]

        # ── Recalculate pricing using current live rates ──
        base_amount = offer.base_rate_amount

        # Loyalty discount if previously applied
        if booking.loyalty_number_applied:
            discounted_amount, _ = self._apply_loyalty_discount(base_amount, booking.loyalty_number_applied)
            base_amount = discounted_amount

        # Young driver surcharge
        young_surcharge = 0.0
        if 18 <= driver_age <= 24:
            young_surcharge = round(rd.young_driver_surcharge * days, 2)

        # Additional driver fee
        add_driver_fee = round(rd.additional_driver_fee * len(new_add_driver_objs) * days, 2)

        # Drop-off charge
        drop_off_charge = 0.0
        if booking.pickup_location_code != new_dropoff_location:
            drop_off_charge = rd.drop_off_charge

        # Equipment cost
        equipment_cost = self._calculate_equipment_cost(new_equipment, days, booking.offer_id, booking.supplier_code)

        # Coverage cost
        coverage_cost = self._calculate_coverage_cost(new_coverage, days, booking.offer_id)

        # Fuel charge
        fuel_charge = self._compute_fuel_charge(booking.fuel_policy, days)

        subtotal = base_amount + young_surcharge + add_driver_fee + drop_off_charge + equipment_cost + coverage_cost + fuel_charge

        fees_and_taxes = round(subtotal * 0.12, 2)
        total_amount = round(subtotal + fees_and_taxes, 2)

        # ── Apply updates ──
        old_values = {}
        changes = []

        if dropoff_location_code and dropoff_location_code != booking.dropoff_location_code:
            old_values["dropoff_location_code"] = booking.dropoff_location_code
            booking.dropoff_location_code = dropoff_location_code
            changes.append(f"dropoff_location: {old_values['dropoff_location_code']} -> {dropoff_location_code}")

        if dropoff_date_time and dropoff_date_time != booking.dropoff_date_time:
            old_values["dropoff_date_time"] = booking.dropoff_date_time
            booking.dropoff_date_time = dropoff_date_time
            changes.append(f"dropoff_time: {old_values['dropoff_date_time']} -> {dropoff_date_time}")

        if selected_coverage is not None:
            old_values["selected_coverage"] = booking.selected_coverage
            booking.selected_coverage = selected_coverage
            changes.append("coverage updated")

        if equipment is not None:
            old_values["equipment"] = booking.equipment
            booking.equipment = equipment
            changes.append("equipment updated")

        if additional_drivers is not None:
            old_values["additional_drivers"] = [ad.model_dump() for ad in booking.additional_drivers]
            booking.additional_drivers = new_add_driver_objs
            changes.append("additional drivers updated")

        booking.status = "AMENDED"
        booking.base_amount = base_amount
        booking.fees_and_taxes = fees_and_taxes
        booking.total_amount = total_amount
        booking.young_driver_surcharge = young_surcharge
        booking.additional_driver_fee = add_driver_fee
        booking.drop_off_charge = drop_off_charge

        return {
            "booking_id": booking_id,
            "status": "AMENDED",
            "total_amount": total_amount,
            "currency": booking.currency,
            "changes": changes,
        }

    @tool
    def add_equipment(
        self,
        booking_id: str,
        equipment: List[dict],
        replace_existing: bool = False,
    ) -> dict:
        """Add equipment to an existing booking.

        Args:
            booking_id: Booking UUID.
            equipment: Array of {code, quantity} to add.
            replace_existing: If true, replace all existing equipment; if false, append.

        Returns:
            Updated booking with new equipment and pricing.
        """
        booking = self.config.bookings.get(booking_id)
        if not booking:
            raise ValueError(f"Booking '{booking_id}' not found")

        # Cannot modify after pickup
        now = self._now()
        pickup = self._parse_iso(booking.pickup_date_time)
        if now >= pickup:
            raise ValueError("Cannot add equipment after the scheduled pickup time has passed")

        if booking.status in ("CHECKED_OUT", "CLOSED", "CANCELLED"):
            raise ValueError(f"Cannot modify a booking with status '{booking.status}'")

        # Validate equipment
        self._validate_equipment(
            equipment, booking.pickup_location_code, booking.pickup_date_time, booking.supplier_code
        )

        # Resolve equipment list
        if replace_existing:
            new_equipment = list(equipment)
        else:
            # Merge: combine existing + new, summing quantities for same code
            existing = {eq["code"]: eq["quantity"] for eq in booking.equipment}
            for eq in equipment:
                code = eq["code"]
                qty = eq.get("quantity", 1)
                existing[code] = existing.get(code, 0) + qty
            new_equipment = [{"code": k, "quantity": v} for k, v in existing.items()]

        # Re-validate merged quantities
        self._validate_equipment(
            new_equipment, booking.pickup_location_code, booking.pickup_date_time, booking.supplier_code
        )

        booking.equipment = new_equipment

        # Recalculate pricing
        days = self._rental_days(booking.pickup_date_time, booking.dropoff_date_time)
        equipment_cost = self._calculate_equipment_cost(new_equipment, days, booking.offer_id, booking.supplier_code)

        # Recalculate total
        subtotal = (
            booking.base_amount
            + booking.young_driver_surcharge
            + booking.additional_driver_fee
            + booking.drop_off_charge
            + equipment_cost
        )
        fees_and_taxes = round(subtotal * 0.12, 2)
        total_amount = round(subtotal + fees_and_taxes, 2)

        booking.total_amount = total_amount
        booking.fees_and_taxes = fees_and_taxes
        booking.status = "AMENDED"

        return {
            "booking_id": booking_id,
            "status": "AMENDED",
            "total_amount": total_amount,
            "currency": booking.currency,
            "equipment": new_equipment,
        }

    @tool
    def generate_voucher(self, booking_id: str, format: str = "JSON") -> dict:
        """Generate a rental voucher/confirmation document for a confirmed booking.

        Args:
            booking_id: Booking to generate voucher for.
            format: Output format (JSON or PDF).

        Returns:
            Voucher data with all booking details.
        """
        booking = self.config.bookings.get(booking_id)
        if not booking:
            # Search by confirmation number
            for b in self.config.bookings.values():
                if b.confirmation_number == booking_id:
                    booking = b
                    break
        if not booking:
            raise ValueError(f"Booking '{booking_id}' not found")

        voucher_data = {
            "voucher_type": format,
            "confirmation_number": booking.confirmation_number,
            "booking_id": booking.id,
            "status": booking.status,
            "supplier_code": booking.supplier_code,
            "driver": {
                "first_name": booking.driver.first_name,
                "last_name": booking.driver.last_name,
            },
            "pickup": {
                "location_code": booking.pickup_location_code,
                "date_time": booking.pickup_date_time,
            },
            "dropoff": {
                "location_code": booking.dropoff_location_code,
                "date_time": booking.dropoff_date_time,
            },
            "vehicle": booking.vehicle_acriss,
            "total_amount": booking.total_amount,
            "currency": booking.currency,
            "coverage": booking.selected_coverage,
            "equipment": booking.equipment,
            "fuel_policy": booking.fuel_policy,
            "payment_type": booking.payment_type,
            "generated_at": self.config.current_time,
        }

        if format.upper() == "PDF":
            voucher_data["pdf_stub_url"] = f"https://rental.example.com/vouchers/{booking.confirmation_number}.pdf"

        return voucher_data


TOOL_CLASS = CarRentalLegacy
