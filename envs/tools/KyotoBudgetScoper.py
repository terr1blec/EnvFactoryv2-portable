"""KyotoBudgetScoper - a budget-trip research/scoping environment for Kevin.

Kevin, a US graduate student, researches a one-week Kyoto trip: tea-ceremony
activities from Viator and GetYourGuide, capsule-hostel pricing from
Booking.com, a YNAB-style budget tracker that enforces zero-based spending
limits, and a deterministic advisory returning a green/yellow/red
student-loan-safe verdict.
"""

import datetime
from typing import Dict, List, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------
ACCOMMODATION_TAX_NOTE = (
    "An accommodation tax per person, per night is not included in the price "
    "and must be paid at the property"
)
VIATOR_ALLOWED_FLAGS = {
    "FREE_CANCELLATION",
    "LIKELY_TO_SELL_OUT",
    "PRIVATE_TOUR",
    "NEW_ON_VIATOR",
    "SKIP_THE_LINE",
}
VIATOR_SORT_FIELDS = {
    "DEFAULT",
    "PRICE",
    "TRAVELER_RATING",
    "ITINERARY_DURATION",
    "DATE_ADDED",
}
VIATOR_SORT_ORDERS = {"ASCENDING", "DESCENDING"}
GYG_SORT_FIELDS = {"DEFAULT", "PRICE", "RATING"}
_MONTH_NAMES = {
    1: "January", 2: "February", 3: "March", 4: "April",
    5: "May", 6: "June", 7: "July", 8: "August",
    9: "September", 10: "October", 11: "November", 12: "December",
}


def _fmt_milli(amount: int) -> str:
    """Format a milliunit amount as a USD display string, e.g. -28000 -> '-$28.00'."""
    dollars = abs(amount) / 1000.0
    sign = "-" if amount < 0 else ""
    return f"{sign}${dollars:,.2f}"


# ---------------------------------------------------------------------------
# Traveler / Destination / ExchangeRate
# ---------------------------------------------------------------------------
class Traveler(BaseModel):
    """Persona anchor for Kevin, the budget traveler."""
    traveler_id: str = Field(default="kevin-01", description="Unique persona id, e.g. kevin-01.")
    name: str = Field(default="Kevin", description="Display name.")
    occupation: str = Field(default="Graduate student (teaching assistant)", description="Persona frame.")
    home_currency: str = Field(default="USD", description="Currency used for display and YNAB amounts.")
    trip_start: str = Field(default="2026-06-08", description="Fixed trip start YYYY-MM-DD.")
    trip_end: str = Field(default="2026-06-14", description="Fixed checkout date YYYY-MM-DD; nights = trip_end - trip_start = 6.")
    daily_allowance_target: float = Field(default=50.00, ge=0, description="Reference target USD/day; overridden by category balances.")


class Destination(BaseModel):
    """Viator destination taxonomy record for Kyoto (id 332)."""
    destination_id: int = Field(default=332, ge=0, description="Viator destination id for Kyoto.")
    name: str = Field(default="Kyoto", description="Destination name.")
    type: str = Field(default="CITY", description="Viator taxonomy type.")
    parent_destination_id: int = Field(default=298, ge=0, description="Kinki/Osaka region parent id.")
    lookup_id: str = Field(default="KIX", description="Viator lookup code.")
    destination_url: str = Field(default="https://www.viator.com/Kyoto/d332-ttd", description="Affiliate URL, returned verbatim.")
    default_currency_code: str = Field(default="JPY", description="Supplier-side currency.")
    time_zone: str = Field(default="Asia/Tokyo", description="Local timezone.")
    iata_codes: List[str] = Field(default_factory=lambda: ["KIX", "ITM"], description="Nearby airports.")
    languages: List[str] = Field(default_factory=lambda: ["ja", "en"], description="Taxonomy languages.")
    center: Dict[str, float] = Field(default_factory=lambda: {"latitude": 35.0116, "longitude": 135.7681}, description="Coordinates.")
    gyg_location_id: int = Field(default=96826, ge=0, description="GetYourGuide location id for Kyoto.")


class ExchangeRate(BaseModel):
    """Viator POST /exchange-rates record, pinned daily."""
    source_currency: str = Field(default="USD", description="Source currency.")
    target_currency: str = Field(default="JPY", description="Target currency.")
    rate: float = Field(default=156.0, ge=0, description="Units of target per 1 source.")
    last_updated: str = Field(default="2026-05-20T00:00:00Z", description="ISO8601 rate timestamp.")
    expiry: str = Field(default="2026-05-21T00:00:00Z", description="ISO8601 daily cache-until.")


# ---------------------------------------------------------------------------
# Viator nested models
# ---------------------------------------------------------------------------
class ImageVariant(BaseModel):
    height: int = Field(default=480, ge=0, description="Variant height in pixels.")
    width: int = Field(default=640, ge=0, description="Variant width in pixels.")
    url: str = Field(default="", description="Variant image URL.")


class ActivityImage(BaseModel):
    imageSource: str = Field(default="SUPPLIER", description="Image source.")
    caption: str = Field(default="", description="Image caption.")
    isCover: bool = Field(default=True, description="Cover image flag.")
    variants: List[ImageVariant] = Field(default_factory=list, description="Image size variants.")


class ActivityReviews(BaseModel):
    sources: List[str] = Field(default_factory=list, description="Review sources.")
    totalReviews: int = Field(default=0, ge=0, description="Total review count.")
    combinedAverageRating: float = Field(default=0.0, ge=0, le=5, description="Combined average rating 0-5.")


class ActivityDuration(BaseModel):
    fixedDurationInMinutes: int = Field(default=0, ge=0, description="Fixed duration in minutes.")
    minDurationInMinutes: Optional[int] = Field(default=None, ge=0, description="Minimum duration if a range.")
    maxDurationInMinutes: Optional[int] = Field(default=None, ge=0, description="Maximum duration if a range.")


class PricingSummary(BaseModel):
    fromPrice: float = Field(default=0.0, ge=0, description="From price in the pricing currency.")
    fromPriceBeforeDiscount: Optional[float] = Field(default=None, ge=0, description="From price before discount.")


class ActivityPricing(BaseModel):
    summary: PricingSummary = Field(default_factory=PricingSummary, description="Pricing summary.")
    currency: str = Field(default="USD", description="Pricing currency.")


class DestinationRef(BaseModel):
    ref: str = Field(default="332", description="Destination reference id.")
    primary: bool = Field(default=True, description="Primary destination flag.")


class CancellationPolicy(BaseModel):
    type: str = Field(default="FREE_CANCELLATION", description="Cancellation policy type.")
    text: str = Field(default="", description="Cancellation policy text.")


class ActivitySupplier(BaseModel):
    name: str = Field(default="", description="Supplier name.")


class ProductOption(BaseModel):
    productOptionCode: str = Field(default="OPT1", description="Option code.")
    title: str = Field(default="", description="Option title.")


class ViatorActivity(BaseModel):
    """Viator product summary + detail."""
    productCode: str = Field(default="", description="Viator product code.")
    title: str = Field(default="", description="Product title.")
    description: str = Field(default="", description="Product description text.")
    images: List[ActivityImage] = Field(default_factory=list, description="Product images.")
    reviews: ActivityReviews = Field(default_factory=ActivityReviews, description="Review summary.")
    duration: ActivityDuration = Field(default_factory=ActivityDuration, description="Duration.")
    confirmationType: str = Field(default="INSTANT", description="Confirmation type.")
    itineraryType: str = Field(default="SMALL_GROUP", description="Itinerary type.")
    pricing: ActivityPricing = Field(default_factory=ActivityPricing, description="Pricing summary.")
    productUrl: str = Field(default="", description="Affiliate URL, returned verbatim.")
    destinations: List[DestinationRef] = Field(default_factory=list, description="Destination refs.")
    tags: List[int] = Field(default_factory=list, description="Tag ids.")
    flags: List[str] = Field(default_factory=list, description="Product flags.")
    inclusions: List[str] = Field(default_factory=list, description="Detail-only included items.")
    exclusions: List[str] = Field(default_factory=list, description="Detail-only excluded items.")
    additionalInfo: List[str] = Field(default_factory=list, description="Detail-only extra info.")
    cancellationPolicy: CancellationPolicy = Field(default_factory=CancellationPolicy, description="Detail-only cancellation rules.")
    supplier: ActivitySupplier = Field(default_factory=ActivitySupplier, description="Detail-only supplier.")
    productOptions: List[ProductOption] = Field(default_factory=list, description="Detail-only bookable options.")
    status: str = Field(default="ACTIVE", description="Polymorphic product status; only ACTIVE products are returned.")


# ---------------------------------------------------------------------------
# Availability schedule nested models
# ---------------------------------------------------------------------------
class UnavailableDate(BaseModel):
    date: str = Field(default="", description="Unavailable date YYYY-MM-DD.")
    reason: str = Field(default="", description="Unavailability reason.")


class TimedEntry(BaseModel):
    startTime: str = Field(default="", description="Start time HH:MM.")
    unavailableDates: List[UnavailableDate] = Field(default_factory=list, description="Unavailable dates for this start time.")


class OriginalPrice(BaseModel):
    recommendedRetailPrice: float = Field(default=0.0, ge=0, description="Recommended retail price in JPY.")
    partnerNetPrice: float = Field(default=0.0, ge=0, description="Partner net price in JPY.")
    bookingFee: float = Field(default=0.0, ge=0, description="Booking fee in JPY.")
    partnerTotalPrice: float = Field(default=0.0, ge=0, description="Partner total price in JPY.")


class PriceWrapper(BaseModel):
    original: OriginalPrice = Field(default_factory=OriginalPrice, description="Original price.")
    special: Optional[float] = Field(default=None, ge=0, description="Special price or null.")


class PricingDetail(BaseModel):
    pricingPackageType: str = Field(default="STANDARD", description="Pricing package type.")
    minTravelers: int = Field(default=1, ge=1, description="Minimum travelers.")
    ageBand: str = Field(default="ADULT", description="Age band.")
    price: PriceWrapper = Field(default_factory=PriceWrapper, description="Price wrapper.")


class PricingRecord(BaseModel):
    daysOfWeek: List[int] = Field(default_factory=list, description="Days of week 0-6.")
    timedEntries: List[TimedEntry] = Field(default_factory=list, description="Timed entries.")
    pricingDetails: List[PricingDetail] = Field(default_factory=list, description="Pricing details.")


class Season(BaseModel):
    startDate: str = Field(default="", description="Season start date.")
    endDate: Optional[str] = Field(default=None, description="Season end date.")
    pricingRecords: List[PricingRecord] = Field(default_factory=list, description="Pricing records.")


class BookableItem(BaseModel):
    productOptionCode: str = Field(default="OPT1", description="Product option code.")
    seasons: List[Season] = Field(default_factory=list, description="Seasons.")


class ScheduleSummary(BaseModel):
    fromPrice: float = Field(default=0.0, ge=0, description="From price in supplier currency (JPY).")


class AvailabilitySchedule(BaseModel):
    """Viator GET /availability/schedules/{product-code} response; prices in JPY."""
    productCode: str = Field(default="", description="Queried Viator product.")
    currency: str = Field(default="JPY", description="Supplier currency.")
    bookableItems: List[BookableItem] = Field(default_factory=list, description="Bookable items.")
    summary: ScheduleSummary = Field(default_factory=ScheduleSummary, description="Summary from price in JPY.")
    extraChargesSummary: Optional[Dict[str, float]] = Field(default=None, description="Optional extra-charges summary.")


# ---------------------------------------------------------------------------
# GetYourGuide models
# ---------------------------------------------------------------------------
class GYGCoordinates(BaseModel):
    lat: float = Field(default=0.0, description="Latitude.")
    long: float = Field(default=0.0, description="Longitude.")


class GYGPicture(BaseModel):
    id: int = Field(default=0, ge=0, description="Picture id.")
    url: str = Field(default="", description="Picture URL.")
    ssl_url: str = Field(default="", description="Picture SSL URL.")
    verified: bool = Field(default=True, description="Verified flag.")


class GYGPriceValues(BaseModel):
    amount: float = Field(default=0.0, ge=0, description="Price amount in request currency.")


class GYGPrice(BaseModel):
    values: GYGPriceValues = Field(default_factory=GYGPriceValues, description="Price values.")
    description: str = Field(default="", description="Price description.")


class GYGCategory(BaseModel):
    category_id: int = Field(default=0, ge=0, description="Category id.")
    name: str = Field(default="", description="Category name.")


class GYGLocation(BaseModel):
    location_id: int = Field(default=0, ge=0, description="Location id.")
    type: str = Field(default="area", description="Location type.")
    name: str = Field(default="", description="Location name.")
    english_name: str = Field(default="", description="English name.")
    country: str = Field(default="", description="Country code.")
    coordinates: GYGCoordinates = Field(default_factory=GYGCoordinates, description="Coordinates.")


class GYGDuration(BaseModel):
    duration: int = Field(default=0, ge=0, description="Duration value.")
    unit: str = Field(default="minute", description="Duration unit.")


class GYGTourOption(BaseModel):
    option_id: int = Field(default=0, ge=0, description="Bookable option id.")
    title: str = Field(default="", description="Option title.")
    description: str = Field(default="", description="Option description.")
    meeting_point: str = Field(default="", description="Meeting point.")
    duration: int = Field(default=0, ge=0, description="Option duration.")
    duration_unit: str = Field(default="minute", description="Option duration unit.")
    cond_language: List[str] = Field(default_factory=list, description="Conducted languages.")
    questions: List[Dict[str, str]] = Field(default_factory=list, description="Booking questions.")
    coordinates: GYGCoordinates = Field(default_factory=GYGCoordinates, description="Coordinates.")
    price: GYGPrice = Field(default_factory=GYGPrice, description="Option price in request currency.")
    free_sale: bool = Field(default=True, description="Free-sale flag.")


class GetYourGuideTour(BaseModel):
    """GetYourGuide tour record (list + detail)."""
    tour_id: int = Field(default=0, ge=0, description="GYG tour id.")
    tour_code: str = Field(default="deprecated", description="Deprecated tour code field.")
    cond_language: List[str] = Field(default_factory=list, description="Conducted languages.")
    title: str = Field(default="", description="Tour title.")
    abstract: str = Field(default="", description="Short description.")
    bestseller: bool = Field(default=False, description="Bestseller flag.")
    certified: bool = Field(default=False, description="Certified flag.")
    has_pick_up: bool = Field(default=False, description="Pick-up flag.")
    overall_rating: float = Field(default=0.0, ge=0, le=5, description="Rating 0-5.")
    number_of_ratings: int = Field(default=0, ge=0, description="Rating count.")
    pictures: List[GYGPicture] = Field(default_factory=list, description="Pictures.")
    coordinates: GYGCoordinates = Field(default_factory=GYGCoordinates, description="Coordinates.")
    price: GYGPrice = Field(default_factory=GYGPrice, description="Price in request currency.")
    categories: List[GYGCategory] = Field(default_factory=list, description="Categories.")
    locations: List[GYGLocation] = Field(default_factory=list, description="Locations.")
    url: str = Field(default="", description="Marketplace URL with partner attribution.")
    durations: List[GYGDuration] = Field(default_factory=list, description="Durations.")
    tour_options: List[GYGTourOption] = Field(default_factory=list, description="Detail-only bookable options.")


# ---------------------------------------------------------------------------
# Booking.com / Accommodation models
# ---------------------------------------------------------------------------
class AccommodationCurrency(BaseModel):
    accommodation: str = Field(default="JPY", description="Accommodation-side currency.")
    booker: str = Field(default="USD", description="Booker-side currency.")


class AccommodationPrice(BaseModel):
    book: float = Field(default=0.0, ge=0, description="Per-night book price in booker currency.")
    total: float = Field(default=0.0, ge=0, description="Per-night total price.")


class ProductDeal(BaseModel):
    discount_percentage: float = Field(default=0.0, ge=0, description="Discount percentage.")
    public_price: float = Field(default=0.0, ge=0, description="Discounted display price.")
    tags: List[str] = Field(default_factory=list, description="Deal tags.")


class MaximumOccupancy(BaseModel):
    adults: int = Field(default=1, ge=1, description="Adult occupancy.")
    children: Optional[int] = Field(default=None, ge=0, description="Child occupancy.")
    total: int = Field(default=1, ge=1, description="Total occupancy.")


class CancellationPolicyDetail(BaseModel):
    free_cancellation_until: Optional[str] = Field(default=None, description="Free cancellation deadline.")
    type: str = Field(default="free_cancellation", description="Cancellation type.")


class ProductPolicies(BaseModel):
    cancellation: CancellationPolicyDetail = Field(default_factory=CancellationPolicyDetail, description="Cancellation policy.")


class ExtraChargeItem(BaseModel):
    charge: float = Field(default=0.0, description="Charge amount.")
    mode: str = Field(default="tax", description="Charge mode.")
    percentage: Optional[float] = Field(default=None, description="Charge percentage.")
    total_amount: Optional[float] = Field(default=None, description="Charge total amount.")
    unit_amount: Optional[float] = Field(default=None, description="Charge unit amount.")


class ExtraCharges(BaseModel):
    conditional: List[ExtraChargeItem] = Field(default_factory=list, description="Conditional charges.")
    excluded: List[ExtraChargeItem] = Field(default_factory=list, description="Excluded charges.")
    included: List[ExtraChargeItem] = Field(default_factory=list, description="Included charges.")


class ProductPrice(BaseModel):
    base: float = Field(default=0.0, ge=0, description="Base price.")
    book: float = Field(default=0.0, ge=0, description="Book price.")
    extra_charges: ExtraCharges = Field(default_factory=ExtraCharges, description="Extra charges.")
    total: float = Field(default=0.0, ge=0, description="Total price.")


class AccommodationProduct(BaseModel):
    id: str = Field(default="", description="Product id.")
    bundle: Optional[str] = Field(default=None, description="Bundle id or null.")
    deal: ProductDeal = Field(default_factory=ProductDeal, description="Deal info.")
    maximum_occupancy: MaximumOccupancy = Field(default_factory=MaximumOccupancy, description="Maximum occupancy.")
    number_available: int = Field(default=0, ge=0, description="Number available.")
    policies: ProductPolicies = Field(default_factory=ProductPolicies, description="Policies.")
    price: ProductPrice = Field(default_factory=ProductPrice, description="Price.")


class CheckinCheckoutTimes(BaseModel):
    checkin_from: str = Field(default="15:00", description="Earliest checkin.")
    checkin_to: str = Field(default="00:00", description="Latest checkin.")
    checkout_from: str = Field(default="05:00", description="Earliest checkout.")
    checkout_to: str = Field(default="10:00", description="Latest checkout.")


class AccommodationLocation(BaseModel):
    address: Dict[str, str] = Field(default_factory=dict, description="Localized address.")
    city: str = Field(default="Kyoto", description="City.")
    coordinates: Dict[str, float] = Field(default_factory=dict, description="Coordinates.")
    distance_from_center: float = Field(default=0.0, ge=0, description="Distance from center.")


class ReviewScore(BaseModel):
    review_score: float = Field(default=0.0, ge=0, le=10, description="Review score.")
    review_count: int = Field(default=0, ge=0, description="Review count.")
    review_score_word: str = Field(default="", description="Review score word.")


class Accommodation(BaseModel):
    """Booking.com accommodation search result + details."""
    id: int = Field(default=0, ge=0, description="Booking.com accommodation id.")
    name: Dict[str, str] = Field(default_factory=dict, description="Localized name.")
    accommodation_type: str = Field(default="capsule_hotel", description="Accommodation type.")
    currency: AccommodationCurrency = Field(default_factory=AccommodationCurrency, description="Two-currency display.")
    price: AccommodationPrice = Field(default_factory=AccommodationPrice, description="Cheapest product per-night price.")
    products: List[AccommodationProduct] = Field(default_factory=list, description="Products (cheapest available returned).")
    deep_link_url: str = Field(default="", description="Deep link URL base.")
    checkin_checkout_times: CheckinCheckoutTimes = Field(default_factory=CheckinCheckoutTimes, description="Checkin/checkout times.")
    location: AccommodationLocation = Field(default_factory=AccommodationLocation, description="Location details.")
    review_score: ReviewScore = Field(default_factory=ReviewScore, description="Review score.")
    accommodation_tax_note: str = Field(default=ACCOMMODATION_TAX_NOTE, description="Accommodation tax listing note.")


# ---------------------------------------------------------------------------
# YNAB models
# ---------------------------------------------------------------------------
class DateFormat(BaseModel):
    format: str = Field(default="MM/DD/YYYY", description="Date format setting.")


class CurrencyFormat(BaseModel):
    iso_code: str = Field(default="USD", description="Currency ISO code.")
    decimal_digits: int = Field(default=2, ge=0, description="Decimal digits.")
    decimal_separator: str = Field(default=".", description="Decimal separator.")
    symbol_first: bool = Field(default=True, description="Symbol-first flag.")
    group_separator: str = Field(default=",", description="Group separator.")
    currency_symbol: str = Field(default="$", description="Currency symbol.")
    display_symbol: bool = Field(default=True, description="Display-symbol flag.")


class Account(BaseModel):
    id: str = Field(default="", description="Account UUID.")
    name: str = Field(default="", description="Account name.")
    type: str = Field(default="checking", description="checking / savings / other / creditCard.")
    on_budget: bool = Field(default=True, description="Budget vs tracking account.")
    closed: bool = Field(default=False, description="Closed flag.")
    note: Optional[str] = Field(default=None, description="Optional note or null.")
    balance: int = Field(default=0, description="Milliunits current balance.")
    cleared_balance: int = Field(default=0, description="Milliunits cleared balance.")
    uncleared_balance: int = Field(default=0, description="Milliunits uncleared balance.")
    transfer_payee_id: Optional[str] = Field(default=None, description="Transfer payee id or null.")
    debt_original_balance: Optional[int] = Field(default=None, description="Loan original balance in milliunits.")
    debt_interest_rates: Optional[float] = Field(default=None, description="Loan APR.")
    debt_minimum_payments: Optional[int] = Field(default=None, description="Monthly minimum in milliunits.")
    deleted: bool = Field(default=False, description="Deleted flag.")


class Payee(BaseModel):
    id: str = Field(default="", description="Payee UUID.")
    name: str = Field(default="", description="Payee name.")
    transfer_account_id: Optional[str] = Field(default=None, description="Transfer account id or null.")
    deleted: bool = Field(default=False, description="Deleted flag.")


class SubTransaction(BaseModel):
    id: str = Field(default="", description="Subtransaction UUID.")
    transaction_id: str = Field(default="", description="Parent transaction id.")
    amount: int = Field(default=0, description="Milliunits amount.")
    memo: Optional[str] = Field(default=None, description="Memo.")
    payee_id: Optional[str] = Field(default=None, description="Payee id.")
    payee_name: Optional[str] = Field(default=None, description="Payee name.")
    category_id: Optional[str] = Field(default=None, description="Category id.")
    category_name: Optional[str] = Field(default=None, description="Category name.")
    transfer_account_id: Optional[str] = Field(default=None, description="Transfer account id.")
    deleted: bool = Field(default=False, description="Deleted flag.")


class Category(BaseModel):
    id: str = Field(default="", description="Category UUID.")
    category_group_id: str = Field(default="", description="Parent group id.")
    category_group_name: str = Field(default="", description="Denormalized group name.")
    name: str = Field(default="", description="Category name.")
    hidden: bool = Field(default=False, description="Hidden flag.")
    internal: bool = Field(default=False, description="Internal flag.")
    original_category_group_id: Optional[str] = Field(default=None, description="Set when hidden, else null.")
    note: Optional[str] = Field(default=None, description="Optional note or null.")
    budgeted: int = Field(default=0, description="Milliunits assigned for the month.")
    activity: int = Field(default=0, description="Milliunits net spending (negative for spending).")
    balance: int = Field(default=0, description="Milliunits available = budgeted + activity.")
    goal_type: Optional[str] = Field(default=None, description="Goal type enum, e.g. TBD.")
    goal_target: Optional[int] = Field(default=None, description="Goal target milliunits.")
    goal_target_month: Optional[str] = Field(default=None, description="Goal completion month.")
    goal_under_funded: Optional[int] = Field(default=None, description="Milliunits still needed or null.")
    balance_formatted: str = Field(default="$0.00", description="Display string.")
    budgeted_formatted: str = Field(default="$0.00", description="Display string.")
    activity_formatted: str = Field(default="$0.00", description="Display string.")
    deleted: bool = Field(default=False, description="Deleted flag.")


class CategoryGroup(BaseModel):
    id: str = Field(default="", description="Group UUID.")
    name: str = Field(default="", description="Group name.")
    hidden: bool = Field(default=False, description="Hidden flag.")
    internal: bool = Field(default=False, description="True for the inflow group.")
    deleted: bool = Field(default=False, description="Deleted flag.")
    categories: List[Category] = Field(default_factory=list, description="Categories (present on GET /categories).")


class Transaction(BaseModel):
    id: str = Field(default="", description="Transaction UUID.")
    date: str = Field(default="", description="YYYY-MM-DD date.")
    amount: int = Field(default=0, description="Milliunits; negative for spending.")
    memo: Optional[str] = Field(default=None, description="Memo or null.")
    cleared: str = Field(default="cleared", description="cleared / uncleared / reconciled.")
    approved: bool = Field(default=True, description="Approval flag.")
    flag_color: Optional[str] = Field(default=None, description="Flag color or null.")
    account_id: str = Field(default="", description="Account UUID.")
    payee_id: Optional[str] = Field(default=None, description="Payee UUID.")
    payee_name: str = Field(default="", description="Denormalized payee name.")
    category_id: Optional[str] = Field(default=None, description="Category UUID (null plus subtransactions for splits).")
    category_name: str = Field(default="", description="Denormalized category name.")
    account_name: str = Field(default="", description="Denormalized account name.")
    import_id: Optional[str] = Field(default=None, description="Import dedupe key or null.")
    amount_formatted: str = Field(default="$0.00", description="Display string.")
    amount_currency: int = Field(default=1000, description="Milliunit multiplier.")
    subtransactions: List[SubTransaction] = Field(default_factory=list, description="Split legs.")


class BudgetMonth(BaseModel):
    month: str = Field(default="", description="YYYY-MM-01 or current.")
    note: Optional[str] = Field(default=None, description="Month note or null.")
    income: int = Field(default=0, description="Milliunits inflow to Ready to Assign.")
    budgeted: int = Field(default=0, description="Milliunits total assigned.")
    activity: int = Field(default=0, description="Milliunits total spending (negative for spending).")
    to_be_budgeted: int = Field(default=0, description="Milliunits ready-to-assign remaining; never negative.")
    age_of_money: Optional[int] = Field(default=None, description="Age of Money or null.")
    categories: List[Category] = Field(default_factory=list, description="Month-specific category snapshots.")
    income_formatted: str = Field(default="$0.00", description="Display string.")
    budgeted_formatted: str = Field(default="$0.00", description="Display string.")
    activity_formatted: str = Field(default="$0.00", description="Display string.")
    to_be_budgeted_formatted: str = Field(default="$0.00", description="Display string.")
    deleted: bool = Field(default=False, description="Deleted flag.")


class ScheduledTransaction(BaseModel):
    id: str = Field(default="", description="Scheduled transaction UUID.")
    date_first: str = Field(default="", description="First occurrence.")
    date_next: str = Field(default="", description="Next occurrence.")
    frequency: str = Field(default="monthly", description="Frequency enum.")
    amount: int = Field(default=0, description="Milliunits amount.")
    memo: Optional[str] = Field(default=None, description="Memo or null.")
    flag_color: Optional[str] = Field(default=None, description="Flag color or null.")
    account_id: str = Field(default="", description="Account UUID.")
    payee_id: Optional[str] = Field(default=None, description="Payee UUID.")
    category_id: Optional[str] = Field(default=None, description="Category UUID.")
    payee_name: str = Field(default="", description="Denormalized payee name.")
    category_name: str = Field(default="", description="Denormalized category name.")
    account_name: str = Field(default="", description="Denormalized account name.")
    subtransactions: List[SubTransaction] = Field(default_factory=list, description="Split legs.")


class Plan(BaseModel):
    """YNAB budget plan (current API calls it a plan)."""
    id: str = Field(default="6ee704d9-ee24-4c36-b1a6-cb8ccf6a216c", description="Plan UUID.")
    name: str = Field(default="Kevin's Budget", description="Plan name.")
    last_modified_on: str = Field(default="2026-05-20T00:00:00Z", description="ISO8601 last change time.")
    first_month: str = Field(default="2026-05-01", description="Earliest budget month.")
    last_month: str = Field(default="2026-06-01", description="Latest budget month.")
    date_format: DateFormat = Field(default_factory=DateFormat, description="Date setting.")
    currency_format: CurrencyFormat = Field(default_factory=CurrencyFormat, description="Currency setting.")
    accounts: List[Account] = Field(default_factory=list, description="Account records.")
    payees: List[Payee] = Field(default_factory=list, description="Payee records.")
    category_groups: List[CategoryGroup] = Field(default_factory=list, description="Category group records.")
    months: List[BudgetMonth] = Field(default_factory=list, description="Budget month records.")
    transactions: List[Transaction] = Field(default_factory=list, description="Transaction records.")
    scheduled_transactions: List[ScheduledTransaction] = Field(default_factory=list, description="Scheduled transaction records.")
    server_knowledge: int = Field(default=0, ge=0, description="Delta cursor; increments on every mutation.")


# ---------------------------------------------------------------------------
# Seed data factories
# ---------------------------------------------------------------------------
def _cat(cid: str, gid: str, gname: str, name: str, budgeted: int, activity: int = 0,
         goal_type: Optional[str] = None, goal_target: Optional[int] = None,
         goal_target_month: Optional[str] = None) -> Category:
    balance = budgeted + activity
    return Category(
        id=cid, category_group_id=gid, category_group_name=gname, name=name,
        hidden=False, internal=False, budgeted=budgeted, activity=activity, balance=balance,
        goal_type=goal_type, goal_target=goal_target, goal_target_month=goal_target_month,
        budgeted_formatted=_fmt_milli(budgeted), activity_formatted=_fmt_milli(activity),
        balance_formatted=_fmt_milli(balance), deleted=False,
    )


def _default_viator_activities() -> Dict[str, ViatorActivity]:
    return {
        "293458P17": ViatorActivity(
            productCode="293458P17",
            title="Kimono Tea Ceremony Experience at Kyoto Oritsuruya, Nishiki",
            description="Don a beautiful kimono and participate in a traditional tea ceremony in an elegant tea room in the heart of Nishiki, Kyoto.",
            images=[ActivityImage(
                imageSource="SUPPLIER", caption="Tea ceremony at Nishiki", isCover=True,
                variants=[ImageVariant(height=480, width=640, url="https://cdn.viator.com/images/293458P17.jpg")],
            )],
            reviews=ActivityReviews(sources=["VIATOR", "TRIPADVISOR"], totalReviews=40, combinedAverageRating=5.0),
            duration=ActivityDuration(fixedDurationInMinutes=120),
            confirmationType="INSTANT",
            itineraryType="SMALL_GROUP",
            pricing=ActivityPricing(summary=PricingSummary(fromPrice=55.05, fromPriceBeforeDiscount=62.00), currency="USD"),
            productUrl="https://www.viator.com/tours/Kyoto/Kimono-Tea-Ceremony-Experience-at-Kyoto-Oritsuruya-NISHIKI/d332-293458P17?mcid=56757",
            destinations=[DestinationRef(ref="332", primary=True)],
            tags=[21972, 29609],
            flags=["LIKELY_TO_SELL_OUT", "FREE_CANCELLATION"],
            inclusions=["Kimono rental", "Green tea and wagashi", "Tea ceremony instruction in English"],
            exclusions=["Hotel pickup and drop-off", "Food and drinks other than those specified"],
            additionalInfo=["Confirmation will be received at time of booking", "Not wheelchair accessible"],
            cancellationPolicy=CancellationPolicy(type="FREE_CANCELLATION", text="Free cancellation up to 24 hours before experience starts"),
            supplier=ActivitySupplier(name="Oritsuruya"),
            productOptions=[
                ProductOption(productOptionCode="OPT1", title="Standard experience"),
                ProductOption(productOptionCode="OPT2", title="Premium kimono upgrade"),
            ],
            status="ACTIVE",
        ),
        "118796P4": ViatorActivity(
            productCode="118796P4",
            title="A Unique Antique Kimono and Tea ceremony Experience in English",
            description="Experience a tea ceremony in antique kimonos while learning about the rich history of the Japanese tea ceremony in English.",
            images=[ActivityImage(
                imageSource="SUPPLIER", caption="Antique kimono tea ceremony", isCover=True,
                variants=[ImageVariant(height=480, width=640, url="https://cdn.viator.com/images/118796P4.jpg")],
            )],
            reviews=ActivityReviews(sources=["VIATOR", "TRIPADVISOR"], totalReviews=75, combinedAverageRating=5.0),
            duration=ActivityDuration(fixedDurationInMinutes=90),
            confirmationType="INSTANT",
            itineraryType="SMALL_GROUP",
            pricing=ActivityPricing(summary=PricingSummary(fromPrice=78.00, fromPriceBeforeDiscount=90.00), currency="USD"),
            productUrl="https://www.viator.com/tours/Kyoto/Tea-ceremony-experience-in-antique-kimonos-in-English/d332-118796P4?mcid=56757",
            destinations=[DestinationRef(ref="332", primary=True)],
            tags=[21972],
            flags=["FREE_CANCELLATION"],
            inclusions=["Antique kimono rental", "Green tea and wagashi", "English-speaking instructor"],
            exclusions=["Hotel pickup and drop-off"],
            additionalInfo=["Confirmation will be received at time of booking"],
            cancellationPolicy=CancellationPolicy(type="FREE_CANCELLATION", text="Free cancellation up to 24 hours before experience starts"),
            supplier=ActivitySupplier(name="Tea Ceremony Kyoto"),
            productOptions=[ProductOption(productOptionCode="OPT1", title="Standard experience")],
            status="ACTIVE",
        ),
        "491875P1": ViatorActivity(
            productCode="491875P1",
            title="Authentic Kyoto Tea Ceremony in a Historic Machiya House",
            description="Step into a restored machiya townhouse and enjoy an authentic tea ceremony led by a licensed tea master.",
            images=[],
            reviews=ActivityReviews(sources=["VIATOR"], totalReviews=120, combinedAverageRating=4.8),
            duration=ActivityDuration(fixedDurationInMinutes=90),
            confirmationType="INSTANT",
            itineraryType="SMALL_GROUP",
            pricing=ActivityPricing(summary=PricingSummary(fromPrice=85.00, fromPriceBeforeDiscount=95.00), currency="USD"),
            productUrl="https://www.viator.com/tours/Kyoto/Authentic-Kyoto-Tea-Ceremony-in-a-Historic-Machiya-House/d332-491875P1?mcid=56757",
            destinations=[DestinationRef(ref="332", primary=True)],
            tags=[21972],
            flags=["FREE_CANCELLATION"],
            inclusions=["Tea ceremony with a licensed tea master", "Matcha and seasonal wagashi"],
            exclusions=["Transportation to the meeting point"],
            additionalInfo=["Confirmation will be received at time of booking"],
            cancellationPolicy=CancellationPolicy(type="FREE_CANCELLATION", text="Free cancellation up to 24 hours before experience starts"),
            supplier=ActivitySupplier(name="Machiya Tea House"),
            productOptions=[ProductOption(productOptionCode="OPT1", title="Standard experience")],
            status="ACTIVE",
        ),
        "182P1": ViatorActivity(
            productCode="182P1",
            title="Private Kyoto Tea Ceremony and Sweets Experience",
            description="Enjoy a private tea ceremony paired with traditional Japanese sweets in a serene Kyoto setting.",
            images=[],
            reviews=ActivityReviews(sources=["VIATOR"], totalReviews=32, combinedAverageRating=5.0),
            duration=ActivityDuration(fixedDurationInMinutes=60),
            confirmationType="INSTANT",
            itineraryType="PRIVATE",
            pricing=ActivityPricing(summary=PricingSummary(fromPrice=77.79, fromPriceBeforeDiscount=88.00), currency="USD"),
            productUrl="https://www.viator.com/tours/Kyoto/Private-Kyoto-Tea-Ceremony-and-Sweets-Experience/d332-182P1?mcid=56757",
            destinations=[DestinationRef(ref="332", primary=True)],
            tags=[21972, 29609],
            flags=["PRIVATE_TOUR", "FREE_CANCELLATION"],
            inclusions=["Private tea ceremony", "Traditional Japanese sweets", "Tea master instruction"],
            exclusions=["Hotel pickup and drop-off"],
            additionalInfo=["Confirmation will be received at time of booking"],
            cancellationPolicy=CancellationPolicy(type="FREE_CANCELLATION", text="Free cancellation up to 24 hours before experience starts"),
            supplier=ActivitySupplier(name="Kyoto Sweets & Tea"),
            productOptions=[ProductOption(productOptionCode="OPT1", title="Private experience")],
            status="ACTIVE",
        ),
    }


def _default_schedules() -> Dict[str, AvailabilitySchedule]:
    trip_days = ["2026-06-08", "2026-06-09", "2026-06-10", "2026-06-11", "2026-06-12", "2026-06-13"]
    return {
        "293458P17": AvailabilitySchedule(
            productCode="293458P17",
            currency="JPY",
            summary=ScheduleSummary(fromPrice=8590),
            bookableItems=[BookableItem(
                productOptionCode="OPT1",
                seasons=[Season(
                    startDate="2026-04-01",
                    endDate="2026-07-31",
                    pricingRecords=[PricingRecord(
                        daysOfWeek=[1, 2, 3, 4, 5, 6, 0],
                        timedEntries=[
                            TimedEntry(startTime="10:00", unavailableDates=[UnavailableDate(date="2026-06-10", reason="SOLD_OUT")]),
                            TimedEntry(startTime="14:00", unavailableDates=[]),
                        ],
                        pricingDetails=[PricingDetail(
                            pricingPackageType="STANDARD", minTravelers=1, ageBand="ADULT",
                            price=PriceWrapper(original=OriginalPrice(
                                recommendedRetailPrice=8590, partnerNetPrice=7200,
                                bookingFee=0, partnerTotalPrice=7200,
                            ), special=None),
                        )],
                    )],
                )],
            )],
        ),
        "118796P4": AvailabilitySchedule(
            productCode="118796P4",
            currency="JPY",
            summary=ScheduleSummary(fromPrice=12168),
            bookableItems=[BookableItem(
                productOptionCode="OPT1",
                seasons=[Season(
                    startDate="2026-04-01",
                    endDate="2026-07-31",
                    pricingRecords=[PricingRecord(
                        daysOfWeek=[1, 2, 3, 4, 5, 6, 0],
                        timedEntries=[
                            TimedEntry(startTime="09:00", unavailableDates=[]),
                            TimedEntry(startTime="13:00", unavailableDates=[UnavailableDate(date="2026-06-12", reason="SOLD_OUT")]),
                        ],
                        pricingDetails=[PricingDetail(
                            pricingPackageType="STANDARD", minTravelers=1, ageBand="ADULT",
                            price=PriceWrapper(original=OriginalPrice(
                                recommendedRetailPrice=12168, partnerNetPrice=10500,
                                bookingFee=0, partnerTotalPrice=10500,
                            ), special=None),
                        )],
                    )],
                )],
            )],
        ),
        "491875P1": AvailabilitySchedule(
            productCode="491875P1",
            currency="JPY",
            summary=ScheduleSummary(fromPrice=13260),
            bookableItems=[BookableItem(
                productOptionCode="OPT1",
                seasons=[Season(
                    startDate="2026-04-01",
                    endDate="2026-07-31",
                    pricingRecords=[PricingRecord(
                        daysOfWeek=[1, 2, 3, 4, 5, 6, 0],
                        timedEntries=[TimedEntry(
                            startTime="10:00",
                            unavailableDates=[UnavailableDate(date=d, reason="SOLD_OUT") for d in trip_days],
                        )],
                        pricingDetails=[PricingDetail(
                            pricingPackageType="STANDARD", minTravelers=1, ageBand="ADULT",
                            price=PriceWrapper(original=OriginalPrice(
                                recommendedRetailPrice=13260, partnerNetPrice=11500,
                                bookingFee=0, partnerTotalPrice=11500,
                            ), special=None),
                        )],
                    )],
                )],
            )],
        ),
        "182P1": AvailabilitySchedule(
            productCode="182P1",
            currency="JPY",
            summary=ScheduleSummary(fromPrice=12135),
            bookableItems=[BookableItem(
                productOptionCode="OPT1",
                seasons=[Season(
                    startDate="2026-04-01",
                    endDate="2026-07-31",
                    pricingRecords=[PricingRecord(
                        daysOfWeek=[1, 2, 3, 4, 5, 6, 0],
                        timedEntries=[TimedEntry(startTime="15:00", unavailableDates=[])],
                        pricingDetails=[PricingDetail(
                            pricingPackageType="STANDARD", minTravelers=1, ageBand="ADULT",
                            price=PriceWrapper(original=OriginalPrice(
                                recommendedRetailPrice=12135, partnerNetPrice=10800,
                                bookingFee=0, partnerTotalPrice=10800,
                            ), special=None),
                        )],
                    )],
                )],
            )],
        ),
    }


def _default_gyg_tours() -> Dict[int, GetYourGuideTour]:
    return {
        186627: GetYourGuideTour(
            tour_id=186627,
            tour_code="deprecated",
            cond_language=["en", "ja"],
            title="Kyoto: Tea Ceremony Ju-An at Jotokuji Temple",
            abstract="Experience the genuine and traditional art of the Japanese tea ceremony at Ju-An at Jotokuji Temple in a quiet temple setting.",
            bestseller=True,
            certified=True,
            has_pick_up=False,
            overall_rating=4.9,
            number_of_ratings=3596,
            pictures=[GYGPicture(id=1, url="https://cdn.getyourguide.com/img/tour/186627.jpeg/[format_id].jpg", ssl_url="https://cdn.getyourguide.com/img/tour/186627.jpeg/[format_id].jpg", verified=True)],
            coordinates=GYGCoordinates(lat=35.0036, long=135.7664),
            price=GYGPrice(values=GYGPriceValues(amount=28), description="individual"),
            categories=[GYGCategory(category_id=27, name="Culture & History")],
            locations=[GYGLocation(location_id=96826, type="area", name="Kyoto", english_name="Kyoto", country="JP", coordinates=GYGCoordinates(lat=35.0116, long=135.7681))],
            url="https://www.getyourguide.com/kyoto-l96826/kyoto-tea-ceremony-ju-an-at-jotokuji-temple-t186627/?partner_id=8OXMHTJ&psrc=partner_api&currency=USD",
            durations=[GYGDuration(duration=70, unit="minute")],
            tour_options=[GYGTourOption(
                option_id=186627, title="Tea Ceremony", description="Traditional tea ceremony experience",
                meeting_point="Ju-An at Jotokuji Temple", duration=70, duration_unit="minute",
                cond_language=["en", "ja"], questions=[],
                coordinates=GYGCoordinates(lat=35.0036, long=135.7664),
                price=GYGPrice(values=GYGPriceValues(amount=28), description="individual"),
                free_sale=True,
            )],
        ),
        516144: GetYourGuideTour(
            tour_id=516144,
            tour_code="deprecated",
            cond_language=["en", "ja"],
            title="Kyoto: Tea Ceremony and Matcha Experience at a Traditional Tea House",
            abstract="Whisk your own matcha and enjoy a seated tea ceremony in a traditional Kyoto tea house.",
            bestseller=False,
            certified=True,
            has_pick_up=False,
            overall_rating=4.8,
            number_of_ratings=804,
            pictures=[GYGPicture(id=2, url="https://cdn.getyourguide.com/img/tour/516144.jpeg/[format_id].jpg", ssl_url="https://cdn.getyourguide.com/img/tour/516144.jpeg/[format_id].jpg", verified=True)],
            coordinates=GYGCoordinates(lat=35.0116, long=135.7681),
            price=GYGPrice(values=GYGPriceValues(amount=35), description="individual"),
            categories=[GYGCategory(category_id=27, name="Culture & History")],
            locations=[GYGLocation(location_id=96826, type="area", name="Kyoto", english_name="Kyoto", country="JP", coordinates=GYGCoordinates(lat=35.0116, long=135.7681))],
            url="https://www.getyourguide.com/kyoto-l96826/kyoto-tea-ceremony-and-matcha-experience-at-a-traditional-tea-house-t516144/?partner_id=8OXMHTJ&psrc=partner_api&currency=USD",
            durations=[GYGDuration(duration=75, unit="minute")],
            tour_options=[GYGTourOption(
                option_id=516144, title="Tea Ceremony & Matcha", description="Tea ceremony with matcha whisking",
                meeting_point="Tea house near Gion", duration=75, duration_unit="minute",
                cond_language=["en", "ja"], questions=[],
                coordinates=GYGCoordinates(lat=35.0116, long=135.7681),
                price=GYGPrice(values=GYGPriceValues(amount=35), description="individual"),
                free_sale=True,
            )],
        ),
        447322: GetYourGuideTour(
            tour_id=447322,
            tour_code="deprecated",
            cond_language=["en", "ja"],
            title="Kyoto: Kimono Tea Ceremony Experience",
            abstract="Dress in a kimono and take part in a refined tea ceremony led by a local tea master.",
            bestseller=False,
            certified=False,
            has_pick_up=False,
            overall_rating=4.9,
            number_of_ratings=1502,
            pictures=[GYGPicture(id=3, url="https://cdn.getyourguide.com/img/tour/447322.jpeg/[format_id].jpg", ssl_url="https://cdn.getyourguide.com/img/tour/447322.jpeg/[format_id].jpg", verified=True)],
            coordinates=GYGCoordinates(lat=35.0044, long=135.7729),
            price=GYGPrice(values=GYGPriceValues(amount=52), description="individual"),
            categories=[GYGCategory(category_id=27, name="Culture & History")],
            locations=[GYGLocation(location_id=96826, type="area", name="Kyoto", english_name="Kyoto", country="JP", coordinates=GYGCoordinates(lat=35.0116, long=135.7681))],
            url="https://www.getyourguide.com/kyoto-l96826/kyoto-kimono-tea-ceremony-experience-t447322/?partner_id=8OXMHTJ&psrc=partner_api&currency=USD",
            durations=[GYGDuration(duration=100, unit="minute")],
            tour_options=[GYGTourOption(
                option_id=447322, title="Kimono Tea Ceremony", description="Kimono rental and tea ceremony",
                meeting_point="Kimono studio near Yasaka Shrine", duration=100, duration_unit="minute",
                cond_language=["en", "ja"], questions=[],
                coordinates=GYGCoordinates(lat=35.0044, long=135.7729),
                price=GYGPrice(values=GYGPriceValues(amount=52), description="individual"),
                free_sale=True,
            )],
        ),
    }


def _acc(id: int, slug: str, display_name: str, usd_price: float, rating: float,
         review_count: int, review_word: str, address: str, lat: float, lon: float,
         distance: float, available: int, product_id: str) -> Accommodation:
    base = round(usd_price * 0.9375, 2)
    public_price = round(usd_price * 1.03125, 2)
    tax_amount = round(usd_price - base, 2)
    return Accommodation(
        id=id,
        name={"en-gb": display_name},
        accommodation_type="capsule_hotel",
        currency=AccommodationCurrency(accommodation="JPY", booker="USD"),
        price=AccommodationPrice(book=round(usd_price, 2), total=round(usd_price, 2)),
        deep_link_url=f"https://www.booking.com/hotel/jp/{slug}.en-gb.html?aid=!AFFILIATE_ID!",
        products=[AccommodationProduct(
            id=product_id,
            bundle=None,
            deal=ProductDeal(discount_percentage=3, public_price=public_price, tags=["mobile_rate"]),
            maximum_occupancy=MaximumOccupancy(adults=1, children=None, total=1),
            number_available=available,
            policies=ProductPolicies(cancellation=CancellationPolicyDetail(
                free_cancellation_until="2026-06-06T00:00:00+00:00", type="free_cancellation",
            )),
            price=ProductPrice(
                base=base,
                book=round(usd_price, 2),
                extra_charges=ExtraCharges(
                    conditional=[],
                    excluded=[ExtraChargeItem(charge=tax_amount, mode="tax", percentage=None, total_amount=tax_amount, unit_amount=tax_amount)],
                    included=[],
                ),
                total=round(usd_price, 2),
            ),
        )],
        checkin_checkout_times=CheckinCheckoutTimes(checkin_from="15:00", checkin_to="00:00", checkout_from="05:00", checkout_to="10:00"),
        location=AccommodationLocation(
            address={"en-gb": address}, city="Kyoto",
            coordinates={"latitude": lat, "longitude": lon}, distance_from_center=distance,
        ),
        review_score=ReviewScore(review_score=rating, review_count=review_count, review_score_word=review_word),
        accommodation_tax_note=ACCOMMODATION_TAX_NOTE,
    )


def _default_accommodations() -> Dict[int, Accommodation]:
    seed = [
        _acc(1001, "nine-hours-kyoto", "Nine Hours Kyoto", 22.4, 4.4, 1244, "Excellent",
             "594-11 Higashishiokoji-cho, Karasuma, Kyoto", 34.9839, 135.7599, 1.2, 6, "1001a_405384551_2_0_0"),
        _acc(1002, "the-millennials-kyoto", "The Millennials Kyoto", 70.5, 4.6, 2103, "Excellent",
             "227, Kiyomoto-cho, Shijo Kawaramachi, Kyoto", 35.0037, 135.7681, 0.4, 4, "1002a_405384551_2_0_0"),
        _acc(1003, "first-cabin-kyoto-kawaramachi-sanjo", "First Cabin Kyoto Kawaramachi Sanjo", 22.4, 4.3, 856, "Very Good",
             "46-2, Sanjo-dori Kawaramachi, Nakagyo-ku, Kyoto", 35.0105, 135.7685, 0.5, 8, "1003a_405384551_2_0_0"),
        _acc(1004, "first-cabin-kyoto-nijojo", "First Cabin Kyoto Nijojo", 19.2, 4.2, 512, "Very Good",
             "11-1, Sanjo-dori Horikawa, Nakagyo-ku, Kyoto", 35.0116, 135.7486, 1.6, 5, "1004a_405384551_2_0_0"),
        _acc(1005, "first-cabin-kyoto-karasuma", "First Cabin Kyoto Karasuma", 20.5, 4.3, 391, "Very Good",
             "618, Hachijoguchi-cho, Karasuma, Shimogyo-ku, Kyoto", 34.9878, 135.7596, 1.3, 3, "1005a_405384551_2_0_0"),
        _acc(1006, "capsule-hotel-anshin-oyado-premier-kyoto-shijo-karasuma", "Capsule Hotel Anshin Oyado Premier Kyoto Shijo Karasuma", 27.0, 4.5, 1876, "Excellent",
             "708-9, Shijo-dori Karasuma, Shimogyo-ku, Kyoto", 35.0026, 135.7594, 0.7, 7, "1006a_405384551_2_0_0"),
        _acc(1007, "capsule-ryokan-kyoto", "Capsule Ryokan Kyoto", 22.4, 4.4, 322, "Excellent",
             "453, Shinkyogoku-dori, Nakagyo-ku, Kyoto", 35.0043, 135.7645, 0.9, 2, "1007a_405384551_2_0_0"),
        _acc(1008, "glansit-kyoto-kawaramachi", "Glansit Kyoto Kawaramachi", 25.6, 4.3, 264, "Very Good",
             "38, Sanjo-dori Kawaramachi, Nakagyo-ku, Kyoto", 35.0102, 135.7691, 0.5, 4, "1008a_405384551_2_0_0"),
        _acc(1009, "continue-nijojo-kita", "CAPSULE HOTEL CONTINUE NijojoKita", 41.79, 4.5, 189, "Excellent",
             "26-4, Nijo-dori Horikawa, Nakagyo-ku, Kyoto", 35.0111, 135.7489, 1.6, 3, "1009a_405384551_2_0_0"),
        _acc(1010, "capsule-resort-kyoto-square", "Capsule Resort Kyoto Square", 22.4, 4.0, 458, "Good",
             "572, Higashishiokoji-cho, Karasuma, Kyoto", 34.9841, 135.7601, 1.2, 6, "1010a_405384551_2_0_0"),
        _acc(1011, "comicap-kyoto-shinkyogoku", "Comics & Capsule Hotel Comicap, Kyoto Shinkyogoku", 17.9, 4.2, 601, "Very Good",
             "560, Shinkyogoku-dori, Nakagyo-ku, Kyoto", 35.0041, 135.7648, 0.9, 9, "1011a_405384551_2_0_0"),
        _acc(1012, "cabin-inn-kyoto-sanjo-kawaramachi", "Cabin Inn Kyoto Sanjo Kawaramachi", 19.2, 4.1, 742, "Very Good",
             "48, Sanjo-dori Kawaramachi, Nakagyo-ku, Kyoto", 35.0104, 135.7687, 0.5, 5, "1012a_405384551_2_0_0"),
        _acc(1013, "utsuwa-designed-hostel", "Utsuwa Designed Hostel", 22.4, 4.3, 155, "Very Good",
             "167-20, Kitafudodo-cho, Shimogyo-ku, Kyoto", 34.9915, 135.7522, 1.4, 4, "1013a_405384551_2_0_0"),
        _acc(1014, "centurion-cabin-and-spa-kyoto-shijo", "Centurion Cabin & Spa Kyoto Shijo", 28.8, 4.4, 988, "Very Good",
             "296, Shijo-dori Omiya, Shimogyo-ku, Kyoto", 35.0008, 135.7531, 1.1, 6, "1014a_405384551_2_0_0"),
        _acc(1015, "amenity-hotel-kyoto", "Amenity Hotel Kyoto", 22.4, 4.3, 210, "Very Good",
             "163, Higashikujo Kitakarasuma-cho, Minami-ku, Kyoto", 34.9801, 135.7602, 1.8, 3, "1015a_405384551_2_0_0"),
    ]
    return {a.id: a for a in seed}


def _default_plan() -> Plan:
    accounts = [
        Account(id="acc-checking", name="Student Checking", type="checking", on_budget=True,
                balance=152350, cleared_balance=152350, uncleared_balance=0),
        Account(id="acc-savings", name="Savings", type="savings", on_budget=True,
                balance=2500000, cleared_balance=2500000, uncleared_balance=0),
        Account(id="acc-loan", name="Federal Student Loans", type="other", on_budget=False,
                balance=-18500000, cleared_balance=-18500000, uncleared_balance=0,
                debt_original_balance=-18500000, debt_interest_rates=4.99, debt_minimum_payments=250000),
    ]
    payees = [
        Payee(id="payee-tastipend", name="TA Stipend"),
        Payee(id="payee-loan", name="Federal Student Loans"),
        Payee(id="payee-rent", name="Rent"),
        Payee(id="payee-utilities", name="Utilities"),
        Payee(id="payee-groceries", name="Groceries"),
        Payee(id="payee-viator", name="Viator"),
        Payee(id="payee-gyg", name="GetYourGuide"),
        Payee(id="payee-ninehours", name="Nine Hours Kyoto"),
        Payee(id="payee-firstcabin", name="First Cabin Kyoto"),
        Payee(id="payee-anshin", name="Anshin Oyado"),
        Payee(id="payee-icoca", name="ICOCA Recharge"),
        Payee(id="payee-familymart", name="FamilyMart"),
        Payee(id="payee-7eleven", name="7-Eleven"),
        Payee(id="payee-klook", name="Klook"),
    ]
    fixed_cats = [
        _cat("cat-rent", "fixed-costs-group", "Fixed Costs", "Rent", 950000),
        _cat("cat-loan", "fixed-costs-group", "Fixed Costs", "Student Loan Payment", 250000),
        _cat("cat-utilities", "fixed-costs-group", "Fixed Costs", "Utilities", 100000),
        _cat("cat-groceries", "fixed-costs-group", "Fixed Costs", "Groceries", 300000),
    ]
    kyoto_cats = [
        _cat("cat-tea-ceremony", "kyoto-trip-group", "Kyoto Trip", "Tea Ceremony Workshops", 80000,
             goal_type="TBD", goal_target=800000, goal_target_month="2026-06-01"),
        _cat("cat-hostel", "kyoto-trip-group", "Kyoto Trip", "Capsule Hostel (6 Nights)", 180000,
             goal_type="TBD", goal_target=800000, goal_target_month="2026-06-01"),
        _cat("cat-meals", "kyoto-trip-group", "Kyoto Trip", "Daily Meals (6 Days)", 300000,
             goal_type="TBD", goal_target=800000, goal_target_month="2026-06-01"),
        _cat("cat-transport", "kyoto-trip-group", "Kyoto Trip", "ICOCA & Local Transport", 60000,
             goal_type="TBD", goal_target=800000, goal_target_month="2026-06-01"),
        _cat("cat-attractions", "kyoto-trip-group", "Kyoto Trip", "Attractions & Entrances", 100000,
             goal_type="TBD", goal_target=800000, goal_target_month="2026-06-01"),
        _cat("cat-souvenirs", "kyoto-trip-group", "Kyoto Trip", "Souvenirs", 40000,
             goal_type="TBD", goal_target=800000, goal_target_month="2026-06-01"),
        _cat("cat-contingency", "kyoto-trip-group", "Kyoto Trip", "Contingency", 40000,
             goal_type="TBD", goal_target=800000, goal_target_month="2026-06-01"),
    ]
    fun_cats = [_cat("cat-fun", "fun-money-group", "Fun Money", "Fun Money", 100000)]
    groups = [
        CategoryGroup(id="inflow-group", name="Inflow: Ready to Assign", hidden=False, internal=True, deleted=False, categories=[]),
        CategoryGroup(id="fixed-costs-group", name="Fixed Costs", hidden=False, internal=False, deleted=False, categories=fixed_cats),
        CategoryGroup(id="kyoto-trip-group", name="Kyoto Trip", hidden=False, internal=False, deleted=False, categories=kyoto_cats),
        CategoryGroup(id="fun-money-group", name="Fun Money", hidden=False, internal=False, deleted=False, categories=fun_cats),
    ]

    def _month_categories(overrides: Optional[Dict[str, int]] = None) -> List[Category]:
        overrides = overrides or {}
        cats: List[Category] = []
        for group in groups:
            for c in group.categories:
                activity = overrides.get(c.id, 0)
                balance = c.budgeted + activity
                cats.append(Category(
                    id=c.id, category_group_id=c.category_group_id,
                    category_group_name=c.category_group_name, name=c.name,
                    hidden=False, internal=False, budgeted=c.budgeted, activity=activity,
                    balance=balance, goal_type=c.goal_type, goal_target=c.goal_target,
                    goal_target_month=c.goal_target_month,
                    budgeted_formatted=_fmt_milli(c.budgeted),
                    activity_formatted=_fmt_milli(activity),
                    balance_formatted=_fmt_milli(balance),
                    deleted=False,
                ))
        return cats

    may_cats = _month_categories()
    june_cats = _month_categories({"cat-tea-ceremony": -28000})

    months = [
        BudgetMonth(
            month="2026-05-01", note=None, income=2600000, budgeted=2500000, activity=0,
            to_be_budgeted=100000, age_of_money=42, categories=may_cats, deleted=False,
            income_formatted="$2,600.00", budgeted_formatted="$2,500.00",
            activity_formatted="$0.00", to_be_budgeted_formatted="$100.00",
        ),
        BudgetMonth(
            month="2026-06-01", note=None, income=2600000, budgeted=2500000, activity=-28000,
            to_be_budgeted=100000, age_of_money=42, categories=june_cats, deleted=False,
            income_formatted="$2,600.00", budgeted_formatted="$2,500.00",
            activity_formatted="-$28.00", to_be_budgeted_formatted="$100.00",
        ),
    ]

    transactions = [
        Transaction(
            id="txn-101", date="2026-06-09", amount=-28000, memo="Kyoto tea ceremony deposit",
            cleared="cleared", approved=True, flag_color=None,
            account_id="acc-checking", payee_id="payee-gyg", payee_name="GetYourGuide",
            category_id="cat-tea-ceremony", category_name="Tea Ceremony Workshops",
            account_name="Student Checking", import_id="YNAB:-28000:2026-06-09:1",
            amount_formatted="-$28.00", amount_currency=1000, subtransactions=[],
        ),
    ]

    scheduled = [
        ScheduledTransaction(
            id="sched-loan-01", date_first="2026-05-01", date_next="2026-06-01",
            frequency="monthly", amount=-250000, memo=None, flag_color=None,
            account_id="acc-loan", payee_id="payee-loan", category_id="cat-loan",
            payee_name="Federal Student Loans", category_name="Student Loan Payment",
            account_name="Federal Student Loans", subtransactions=[],
        ),
    ]

    return Plan(
        id="6ee704d9-ee24-4c36-b1a6-cb8ccf6a216c", name="Kevin's Budget",
        last_modified_on="2026-05-20T00:00:00Z", first_month="2026-05-01", last_month="2026-06-01",
        date_format=DateFormat(), currency_format=CurrencyFormat(),
        accounts=accounts, payees=payees, category_groups=groups, months=months,
        transactions=transactions, scheduled_transactions=scheduled, server_knowledge=203,
    )


# ---------------------------------------------------------------------------
# Main state model
# ---------------------------------------------------------------------------
class KyotoBudgetScoperState(BaseModel):
    """Complete state for the KyotoBudgetScoper environment."""
    current_time: str = Field(default="2026-05-20T00:00:00Z", description="Simulated current time (ISO8601).")
    current_month: str = Field(default="2026-05-01", description="Current YNAB budget month YYYY-MM-01.")
    traveler: Traveler = Field(default_factory=Traveler, description="Persona anchor.")
    destination: Destination = Field(default_factory=Destination, description="Kyoto destination record.")
    exchange_rate: ExchangeRate = Field(default_factory=ExchangeRate, description="Pinned USD->JPY rate.")
    viator_activities: Dict[str, ViatorActivity] = Field(default_factory=_default_viator_activities, description="Viator products keyed by product code.")
    availability_schedules: Dict[str, AvailabilitySchedule] = Field(default_factory=_default_schedules, description="Viator availability schedules keyed by product code.")
    gyg_tours: Dict[int, GetYourGuideTour] = Field(default_factory=_default_gyg_tours, description="GetYourGuide tours keyed by tour id.")
    accommodations: Dict[int, Accommodation] = Field(default_factory=_default_accommodations, description="Booking.com accommodations keyed by id.")
    plan: Plan = Field(default_factory=_default_plan, description="Kevin's YNAB plan.")
    next_transaction_id: int = Field(default=102, ge=0, description="Deterministic transaction id counter.")


DATABASE_SCHEMA = [
    Traveler, Destination, ExchangeRate,
    ImageVariant, ActivityImage, ActivityReviews, ActivityDuration, PricingSummary,
    ActivityPricing, DestinationRef, CancellationPolicy, ActivitySupplier, ProductOption,
    ViatorActivity,
    UnavailableDate, TimedEntry, OriginalPrice, PriceWrapper, PricingDetail, PricingRecord,
    Season, BookableItem, ScheduleSummary, AvailabilitySchedule,
    GYGCoordinates, GYGPicture, GYGPriceValues, GYGPrice, GYGCategory, GYGLocation,
    GYGDuration, GYGTourOption, GetYourGuideTour,
    AccommodationCurrency, AccommodationPrice, ProductDeal, MaximumOccupancy,
    CancellationPolicyDetail, ProductPolicies, ExtraChargeItem, ExtraCharges, ProductPrice,
    AccommodationProduct, CheckinCheckoutTimes, AccommodationLocation, ReviewScore,
    Accommodation,
    DateFormat, CurrencyFormat, Account, Payee, SubTransaction, Category, CategoryGroup,
    Transaction, BudgetMonth, ScheduledTransaction, Plan,
    KyotoBudgetScoperState,
]


# ---------------------------------------------------------------------------
# Environment class
# ---------------------------------------------------------------------------
class KyotoBudgetScoper:
    """KyotoBudgetScoper — research/scoping environment for Kevin's Kyoto trip."""

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = KyotoBudgetScoperState(**config)

    # ----- deterministic helpers -------------------------------------------------
    @staticmethod
    def _stable_id(*parts) -> str:
        s = "|".join(str(p) for p in parts)
        h = 0
        for ch in s:
            h = (h * 31 + ord(ch)) & 0xFFFFFFFF
        return format(h, "x")

    def _convert_price(self, usd_amount: float, currency: str) -> float:
        if currency == "JPY":
            return round(usd_amount * self.config.exchange_rate.rate, 2)
        return round(usd_amount, 2)

    def _resolve_plan(self, plan_id: str) -> Optional[Plan]:
        plan = self.config.plan
        if plan_id in ("last-used", "default") or plan_id == plan.id:
            return plan
        return None

    def _find_month(self, month_str: str) -> Optional[BudgetMonth]:
        for m in self.config.plan.months:
            if m.month == month_str:
                return m
        return None

    def _find_month_category(self, month: Optional[BudgetMonth], category_id: str) -> Optional[Category]:
        if month is None:
            return None
        for c in month.categories:
            if c.id == category_id:
                return c
        return None

    def _find_account(self, account_id: str) -> Optional[Account]:
        for a in self.config.plan.accounts:
            if a.id == account_id:
                return a
        return None

    def _find_category(self, category_id: str):
        for g in self.config.plan.category_groups:
            for c in g.categories:
                if c.id == category_id:
                    return c, g
        return None, None

    def _find_payee_by_name(self, name: str) -> Optional[Payee]:
        for p in self.config.plan.payees:
            if p.name.lower() == name.lower():
                return p
        return None

    def _create_payee(self, name: str) -> Payee:
        pid = "payee-" + self._stable_id(name)
        payee = Payee(id=pid, name=name, transfer_account_id=None, deleted=False)
        self.config.plan.payees.append(payee)
        return payee

    def _list_days(self, start: str, end: str) -> List[str]:
        start_d = datetime.date.fromisoformat(start)
        end_d = datetime.date.fromisoformat(end)
        days: List[str] = []
        cur = start_d
        while cur < end_d:
            days.append(cur.isoformat())
            cur += datetime.timedelta(days=1)
        return days

    def _list_days_inclusive(self, start: str, end: str) -> List[str]:
        days = self._list_days(start, end)
        if not days or days[-1] != end:
            days.append(end)
        return days

    def _activity_available(self, trip_days: List[str], product_code: str) -> bool:
        schedule = self.config.availability_schedules.get(product_code)
        if schedule is None:
            return True
        available_days = set()
        for item in schedule.bookableItems:
            for season in item.seasons:
                for record in season.pricingRecords:
                    for entry in record.timedEntries:
                        unavailable = {ud.date for ud in entry.unavailableDates}
                        for day in trip_days:
                            if day not in unavailable:
                                available_days.add(day)
        return all(day in available_days for day in trip_days)

    def _activity_summary(self, activity: ViatorActivity, currency: str = "USD") -> dict:
        d = activity.model_dump()
        out = {k: d[k] for k in (
            "productCode", "title", "description", "images", "reviews", "duration",
            "confirmationType", "itineraryType", "pricing", "productUrl",
            "destinations", "tags", "flags", "status",
        )}
        if currency != "USD":
            fp = out["pricing"]["summary"].get("fromPrice") or 0.0
            fpb = out["pricing"]["summary"].get("fromPriceBeforeDiscount")
            out["pricing"]["summary"]["fromPrice"] = self._convert_price(fp, currency)
            if fpb is not None:
                out["pricing"]["summary"]["fromPriceBeforeDiscount"] = self._convert_price(fpb, currency)
            out["pricing"]["currency"] = currency
        return out

    def _tour_search_dict(self, tour: GetYourGuideTour, currency: str) -> dict:
        d = tour.model_dump()
        d.pop("tour_options", None)
        if currency != "USD":
            d["price"]["values"]["amount"] = self._convert_price(tour.price.values.amount, currency)
        return d

    def _accommodation_search_dict(self, acc: Accommodation, currency: str, checkin: str, checkout: str) -> Optional[dict]:
        products = [p for p in acc.products if p.number_available > 0]
        if not products:
            return None
        best = min(products, key=lambda p: p.price.book)
        sep = "&" if "?" in acc.deep_link_url else "?"
        deep = acc.deep_link_url + f"{sep}checkin={checkin}&checkout={checkout}"
        product_dict = best.model_dump()
        product_dict["price"]["base"] = self._convert_price(best.price.base, currency)
        product_dict["price"]["book"] = self._convert_price(best.price.book, currency)
        product_dict["price"]["total"] = self._convert_price(best.price.total, currency)
        product_dict["deal"]["public_price"] = self._convert_price(best.deal.public_price, currency)
        for section in ("conditional", "excluded", "included"):
            for item in product_dict["price"]["extra_charges"][section]:
                if item.get("charge") is not None:
                    item["charge"] = self._convert_price(item["charge"], currency)
                if item.get("total_amount") is not None:
                    item["total_amount"] = self._convert_price(item["total_amount"], currency)
                if item.get("unit_amount") is not None:
                    item["unit_amount"] = self._convert_price(item["unit_amount"], currency)
        return {
            "id": acc.id,
            "name": acc.name,
            "accommodation_type": acc.accommodation_type,
            "currency": {"accommodation": "JPY", "booker": currency},
            "price": {
                "book": self._convert_price(best.price.book, currency),
                "total": self._convert_price(best.price.total, currency),
            },
            "deep_link_url": deep,
            "products": [product_dict],
        }

    def _month_display_name(self, month_str: str) -> str:
        try:
            d = datetime.date.fromisoformat(month_str)
            return f"{_MONTH_NAMES[d.month]} {d.year}"
        except ValueError:
            return month_str

    def _category_balance_usd(self, cat_id: str) -> float:
        june = self._find_month("2026-06-01") or self._find_month(self.config.current_month)
        snap = self._find_month_category(june, cat_id)
        if snap is None:
            return 0.0
        return round(snap.balance / 1000.0, 2)

    def _kyoto_group_balance_usd(self) -> float:
        june = self._find_month("2026-06-01") or self._find_month(self.config.current_month)
        if june is None:
            return 0.0
        total = 0
        for c in june.categories:
            if c.category_group_id == "kyoto-trip-group":
                total += c.balance
        return round(total / 1000.0, 2)

    def _monthly_funding_ok(self) -> bool:
        june = self._find_month("2026-06-01")
        if june is None:
            return True
        return june.to_be_budgeted >= 0

    def _over_budget_message(self, activities_cost: float, hostel_total: float,
                             meals_total: float, transport_total: float) -> str:
        checks = [
            ("Capsule Hostel (6 Nights)", hostel_total, self._category_balance_usd("cat-hostel")),
            ("Daily Meals (6 Days)", meals_total, self._category_balance_usd("cat-meals")),
            ("ICOCA & Local Transport", transport_total, self._category_balance_usd("cat-transport")),
            ("Tea Ceremony Workshops", activities_cost, self._category_balance_usd("cat-tea-ceremony")),
        ]
        for name, cost, available in checks:
            if cost > available:
                return f"{name} is over budget by ${cost - available:.2f}"
        return "Kyoto Trip is over budget"

    # ----- Viator surface ---------------------------------------------------------
    @tool
    def get_destination(self) -> dict:
        """Return the seeded Kyoto Destination taxonomy record plus gyg_location_id.

        Args:
            None.

        Returns:
            Dictionary with the destination record (Viator GET /destinations filtered to 332).
        """
        return {"destination": self.config.destination.model_dump()}

    @tool
    def search_activities(self, destination: str = "332", tags: list = None, flags: list = None,
                          lowest_price: float = None, highest_price: float = None,
                          start_date: str = None, end_date: str = None, currency: str = "USD",
                          sorting: dict = None, pagination: dict = None) -> dict:
        """Search Viator ACTIVE tea-ceremony products for Kyoto (destination 332).

        Args:
            destination: Viator destination id (332 for Kyoto).
            tags: Product tag ids to filter by.
            flags: Product flags to filter by.
            lowest_price: Inclusive lower price bound in request currency.
            highest_price: Inclusive upper price bound in request currency.
            start_date: Activity window start YYYY-MM-DD (inside the trip window).
            end_date: Activity window end YYYY-MM-DD (inside the trip window).
            currency: Price filter and display currency.
            sorting: {sort, order} with DEFAULT|PRICE|TRAVELER_RATING|ITINERARY_DURATION|DATE_ADDED.
            pagination: {start: 1-based, count: int}; count clamps to 50.

        Returns:
            Dictionary with products and totalCount, or an error on refusal.
        """
        if destination != "332":
            return {"error": {"code": 400, "message": "Unknown destination"}}
        if flags:
            for f in flags:
                if f not in VIATOR_ALLOWED_FLAGS:
                    return {"error": {"code": 400, "message": "Unknown flag"}}
        sort_field = "DEFAULT"
        sort_order = "ASCENDING"
        if sorting:
            sort_field = sorting.get("sort", "DEFAULT")
            sort_order = sorting.get("order", "ASCENDING")
            if sort_field not in VIATOR_SORT_FIELDS or sort_order not in VIATOR_SORT_ORDERS:
                return {"error": {"code": 400, "message": "Unknown search sorting field"}}
        trip_start = self.config.traveler.trip_start
        trip_end = self.config.traveler.trip_end
        window_days = None
        if start_date or end_date:
            if not (start_date and end_date):
                return {"error": {"code": 400, "message": "Both start_date and end_date are required"}}
            if start_date < trip_start or end_date > trip_end:
                return {"error": {"code": 400, "message": "Activity window must fall inside the trip window"}}
            window_days = self._list_days_inclusive(start_date, end_date)
        results = []
        for p in self.config.viator_activities.values():
            if p.status != "ACTIVE":
                continue
            if not any(d.ref == "332" for d in p.destinations):
                continue
            if tags and not all(t in p.tags for t in tags):
                continue
            if flags and not all(f in p.flags for f in flags):
                continue
            price = self._convert_price(p.pricing.summary.fromPrice, currency)
            if lowest_price is not None and price < lowest_price:
                continue
            if highest_price is not None and price > highest_price:
                continue
            if window_days is not None and not self._activity_available(window_days, p.productCode):
                continue
            results.append(p)
        reverse = sort_order == "DESCENDING"
        if sort_field == "PRICE":
            results.sort(key=lambda p: self._convert_price(p.pricing.summary.fromPrice, currency), reverse=reverse)
        elif sort_field == "TRAVELER_RATING":
            results.sort(key=lambda p: p.reviews.combinedAverageRating, reverse=reverse)
        elif sort_field == "ITINERARY_DURATION":
            results.sort(key=lambda p: p.duration.fixedDurationInMinutes, reverse=reverse)
        total = len(results)
        start_idx = 1
        count = 50
        if pagination:
            start_idx = int(pagination.get("start", 1) or 1)
            count = int(pagination.get("count", 50) or 50)
            if count > 50:
                count = 50
        page = results[start_idx - 1: start_idx - 1 + count]
        return {"products": [self._activity_summary(p, currency) for p in page], "totalCount": total}

    @tool
    def search_freetext(self, search_term: str = None, search_types: list = None,
                        currency: str = "USD", product_filtering: dict = None,
                        product_sorting: dict = None, pagination: dict = None) -> dict:
        """Keyword search over Viator products (POST /search/freetext).

        Args:
            search_term: Free-text keyword, e.g. "tea ceremony".
            search_types: Types to search, default ["PRODUCTS"].
            currency: Display and filter currency.
            product_filtering: {destination, dateRange, price, rating, durationInMinutes, tags, flags}.
            product_sorting: {sort, order} as in search_activities.
            pagination: {start, count}; count clamps to 50.

        Returns:
            Per-type block {products: {totalCount, results}} or an error on refusal.
        """
        if not search_term:
            return {"error": {"code": 400, "message": "search_term is required"}}
        if search_types is None:
            search_types = ["PRODUCTS"]
        if product_sorting:
            sf = product_sorting.get("sort")
            if sf not in VIATOR_SORT_FIELDS:
                return {"error": {"code": 400, "message": "Unknown search sorting field"}}
        term = search_term.lower()
        results = []
        for p in self.config.viator_activities.values():
            if p.status != "ACTIVE":
                continue
            if term not in p.title.lower() and term not in p.description.lower():
                continue
            if product_filtering:
                pf = product_filtering
                if pf.get("destination") and pf["destination"] != "332":
                    continue
                dr = pf.get("dateRange") or {}
                if dr.get("from") and dr.get("to"):
                    days = self._list_days_inclusive(dr["from"], dr["to"])
                    if not self._activity_available(days, p.productCode):
                        continue
                pr = pf.get("price") or {}
                price = self._convert_price(p.pricing.summary.fromPrice, currency)
                if pr.get("from") is not None and price < pr["from"]:
                    continue
                if pr.get("to") is not None and price > pr["to"]:
                    continue
                rt = pf.get("rating") or {}
                rating = p.reviews.combinedAverageRating
                if rt.get("from") is not None and rating < rt["from"]:
                    continue
                if rt.get("to") is not None and rating > rt["to"]:
                    continue
                dur = pf.get("durationInMinutes") or {}
                mins = p.duration.fixedDurationInMinutes
                if dur.get("from") is not None and mins < dur["from"]:
                    continue
                if dur.get("to") is not None and mins > dur["to"]:
                    continue
                if pf.get("tags") and not all(t in p.tags for t in pf["tags"]):
                    continue
                if pf.get("flags") and not all(f in p.flags for f in pf["flags"]):
                    continue
            results.append(p)
        if product_sorting:
            sf = product_sorting.get("sort")
            so = product_sorting.get("order", "ASCENDING")
            reverse = so == "DESCENDING"
            if sf == "PRICE":
                results.sort(key=lambda p: self._convert_price(p.pricing.summary.fromPrice, currency), reverse=reverse)
            elif sf == "TRAVELER_RATING":
                results.sort(key=lambda p: p.reviews.combinedAverageRating, reverse=reverse)
            elif sf == "ITINERARY_DURATION":
                results.sort(key=lambda p: p.duration.fixedDurationInMinutes, reverse=reverse)
        total = len(results)
        start_idx = 1
        count = 50
        if pagination:
            start_idx = int(pagination.get("start", 1) or 1)
            count = int(pagination.get("count", 50) or 50)
            if count > 50:
                count = 50
        page = results[start_idx - 1: start_idx - 1 + count]
        return {"products": {"totalCount": total, "results": [self._activity_summary(p, currency) for p in page]}}

    @tool
    def get_activity(self, product_code: str = None, campaign_value: str = None) -> dict:
        """Return full Viator product detail for a product_code.

        Args:
            product_code: Viator product code, e.g. 293458P17.
            campaign_value: Optional campaign attribution value.

        Returns:
            {product: {full ViatorActivity detail}} or 404 error.
        """
        if product_code is None or product_code not in self.config.viator_activities:
            return {"error": {"code": 404, "message": "Not found"}}
        return {"product": self.config.viator_activities[product_code].model_dump()}

    @tool
    def get_activity_schedule(self, product_code: str = None) -> dict:
        """Return the Viator AvailabilitySchedule for a product_code (JPY prices).

        Args:
            product_code: Viator product code.

        Returns:
            Availability schedule with supplier-currency JPY pricing, or 404 error.
        """
        if product_code is None or product_code not in self.config.availability_schedules:
            return {"error": {"code": 404, "message": "Not found"}}
        return self.config.availability_schedules[product_code].model_dump()

    @tool
    def get_exchange_rate(self, source_currencies: list = None, target_currencies: list = None) -> dict:
        """Return Viator exchange rates (POST /exchange-rates).

        Args:
            source_currencies: Source currency codes.
            target_currencies: Target currency codes.

        Returns:
            {rates: [{sourceCurrency, targetCurrency, rate, lastUpdated, expiry}]}.
        """
        sources = source_currencies if source_currencies is not None else ["USD"]
        targets = target_currencies if target_currencies is not None else ["JPY"]
        rates = []
        for src in sources:
            for tgt in targets:
                if src == tgt:
                    rate = 1.0
                elif src == "USD" and tgt == "JPY":
                    rate = self.config.exchange_rate.rate
                elif src == "JPY" and tgt == "USD":
                    rate = round(1.0 / self.config.exchange_rate.rate, 6)
                else:
                    continue
                rates.append({
                    "sourceCurrency": src,
                    "targetCurrency": tgt,
                    "rate": rate,
                    "lastUpdated": self.config.exchange_rate.last_updated,
                    "expiry": self.config.exchange_rate.expiry,
                })
        return {"rates": rates}

    # ----- GetYourGuide surface ---------------------------------------------------
    @tool
    def search_tours(self, q: str = "Kyoto tea ceremony", currency: str = "USD",
                     cnt_language: str = "en", prices: list = None, dates: list = None,
                     ratings: list = None, categories: list = None, durations: list = None,
                     flags: list = None, sortfield: str = None, sortdirection: str = None,
                     limit: int = 10, offset: int = 0) -> dict:
        """Search GetYourGuide tours (GET /1/tours).

        Args:
            q: Search query.
            currency: Display/filter currency.
            cnt_language: Content language.
            prices: Two-element [min, max] range in request currency.
            dates: ISO datetime range filter.
            ratings: Rating filter.
            categories: Category ids.
            durations: Duration filter.
            flags: Tour flags (bestseller/certified).
            sortfield: DEFAULT | PRICE | RATING.
            sortdirection: Sort direction.
            limit: Page size.
            offset: Page offset.

        Returns:
            GYG envelope {_metadata, data: {tours}} or an error on refusal.
        """
        if sortfield not in (None, "DEFAULT", "PRICE", "RATING"):
            return {"error": {"code": 400, "message": "Unknown sort field"}}
        term = q.lower()
        results = []
        for t in self.config.gyg_tours.values():
            if term not in t.title.lower() and term not in (t.abstract or "").lower():
                continue
            price = self._convert_price(t.price.values.amount, currency)
            if prices is not None and len(prices) == 2 and (price < prices[0] or price > prices[1]):
                continue
            if ratings and t.overall_rating < min(ratings):
                continue
            if categories and not any(c.category_id in categories for c in t.categories):
                continue
            if durations and not any(d.duration in durations for d in t.durations):
                continue
            if flags:
                for f in flags:
                    if f == "bestseller" and not t.bestseller:
                        break
                    if f == "certified" and not t.certified:
                        break
                else:
                    results.append(t)
                    continue
                continue
            results.append(t)
        if sortfield == "PRICE":
            reverse = str(sortdirection).upper() == "DESCENDING"
            results.sort(key=lambda t: self._convert_price(t.price.values.amount, currency), reverse=reverse)
        elif sortfield == "RATING":
            reverse = str(sortdirection).upper() == "DESCENDING"
            results.sort(key=lambda t: t.overall_rating, reverse=reverse)
        total = len(results)
        page = results[offset: offset + limit]
        query_parts = [f"q={q}", f"currency={currency}", f"cnt_language={cnt_language}"]
        if prices is not None and len(prices) == 2:
            query_parts.append(f"prices[]={prices[0]}&prices[]={prices[1]}")
        metadata = {
            "descriptor": "GetYourGuide AG",
            "method": "getTourByQueryAction",
            "date": "2026-05-20T12:21:43Z",
            "status": "OK",
            "query": "&".join(query_parts),
            "availableLanguages": ["en", "es", "fr", "de"],
            "exchange": {"rate": 156.0 if currency == "JPY" else 1.0, "currency": currency},
            "totalCount": total,
            "limit": limit,
            "offset": offset,
        }
        return {"_metadata": metadata, "data": {"tours": [self._tour_search_dict(t, currency) for t in page]}}

    @tool
    def get_tour(self, tour_id: int = None, currency: str = "USD", cnt_language: str = "en") -> dict:
        """Return GetYourGuide tour detail including tour_options.

        Args:
            tour_id: GYG tour id, e.g. 186627.
            currency: Display currency.
            cnt_language: Content language.

        Returns:
            {_metadata, data: {tours: [{...tour, tour_options}]}} or 404 error.
        """
        if tour_id is None or int(tour_id) not in self.config.gyg_tours:
            return {"error": {"code": 404, "message": "Not found"}}
        tour = self.config.gyg_tours[int(tour_id)]
        d = tour.model_dump()
        if currency != "USD":
            d["price"]["values"]["amount"] = self._convert_price(tour.price.values.amount, currency)
            for opt in d["tour_options"]:
                opt["price"]["values"]["amount"] = self._convert_price(opt["price"]["values"]["amount"], currency)
        return {
            "_metadata": {
                "descriptor": "GetYourGuide AG",
                "method": "getTourByIdAction",
                "date": "2026-05-20T12:21:43Z",
                "status": "OK",
                "exchange": {"rate": 156.0 if currency == "JPY" else 1.0, "currency": currency},
            },
            "data": {"tours": [d]},
        }

    # ----- Booking.com surface -----------------------------------------------------
    @tool
    def search_accommodations(self, booker: dict = None, checkin: str = None, checkout: str = None,
                              guests: dict = None, city: str = "Kyoto", currency: str = "USD",
                              accommodation_types: list = None, extras: list = None,
                              filters: dict = None) -> dict:
        """Search Booking.com capsule accommodations in Kyoto (POST /accommodations/search).

        Args:
            booker: Required {country, platform}.
            checkin: Required YYYY-MM-DD checkin.
            checkout: Required YYYY-MM-DD checkout.
            guests: Required {number_of_adults, number_of_rooms}.
            city: "Kyoto" or the numeric Kyoto city id.
            currency: Booker display currency.
            accommodation_types: Canonical type ids, default ["capsule_hotel"].
            extras: Response extras.
            filters: {price: {minimum, maximum}} per-night inclusive, plus payment/free_cancellation/review_score.

        Returns:
            {request_id, data: [Accommodation...]} with cheapest available product per accommodation, or 400 error.
        """
        if booker is None or checkin is None or checkout is None or guests is None:
            return {"error": {"code": 400, "message": "Bad request"}}
        if filters and "price" in filters and currency is None:
            return {"error": {"code": 400, "message": "Bad request"}}
        try:
            ci = datetime.date.fromisoformat(checkin)
            co = datetime.date.fromisoformat(checkout)
        except ValueError:
            return {"error": {"code": 400, "message": "Bad request"}}
        today = datetime.date(2026, 5, 20)
        if ci < today or ci > today + datetime.timedelta(days=500):
            return {"error": {"code": 400, "message": "Bad request"}}
        if co <= ci or co > ci + datetime.timedelta(days=90):
            return {"error": {"code": 400, "message": "Bad request"}}
        if accommodation_types is None:
            accommodation_types = ["capsule_hotel"]
        price_filter = None
        if filters:
            pf = filters.get("price")
            if pf is not None and (pf.get("minimum") is not None or pf.get("maximum") is not None):
                price_filter = pf
        data = []
        for acc in self.config.accommodations.values():
            if accommodation_types and acc.accommodation_type not in accommodation_types:
                continue
            if price_filter is not None:
                book_price = self._convert_price(acc.price.book, currency)
                if price_filter.get("minimum") is not None and book_price < price_filter["minimum"]:
                    continue
                if price_filter.get("maximum") is not None and book_price > price_filter["maximum"]:
                    continue
            if filters and filters.get("free_cancellation") is True:
                products = [p for p in acc.products if p.number_available > 0]
                if not products or not all(p.policies.cancellation.type == "free_cancellation" for p in products):
                    continue
            if filters and filters.get("review_score") is not None:
                if acc.review_score.review_score < filters["review_score"]:
                    continue
            item = self._accommodation_search_dict(acc, currency, checkin, checkout)
            if item is not None:
                data.append(item)
        if checkin == "2026-06-08" and checkout == "2026-06-14":
            request_id = "01k2m3js8k6rkgb09vehxcfbjy"
        else:
            request_id = "req-" + checkin.replace("-", "") + checkout.replace("-", "")
        return {"request_id": request_id, "data": data}

    @tool
    def get_accommodation(self, accommodation_ids: list = None, languages: list = None,
                          extras: list = None) -> dict:
        """Return full Booking.com accommodation details (POST /accommodations/details).

        Args:
            accommodation_ids: Booking.com accommodation ids, at most 100.
            languages: Localization languages.
            extras: Detail sections (review_score, location, facilities).

        Returns:
            {data: [{accommodation details...}]} or 404 error.
        """
        if accommodation_ids is None:
            return {"error": {"code": 400, "message": "accommodation_ids is required"}}
        if len(accommodation_ids) > 100:
            return {"error": {"code": 400, "message": "Too many accommodation ids"}}
        missing = [i for i in accommodation_ids if i not in self.config.accommodations]
        if missing:
            return {"error": {"code": 404, "message": "Not found"}}
        data = []
        for aid in accommodation_ids:
            acc = self.config.accommodations[aid]
            data.append({
                "id": acc.id,
                "name": acc.name,
                "accommodation_type": acc.accommodation_type,
                "checkin_checkout_times": acc.checkin_checkout_times.model_dump(),
                "location": acc.location.model_dump(),
                "review_score": acc.review_score.model_dump(),
                "accommodation_tax_note": acc.accommodation_tax_note,
            })
        return {"data": data}

    # ----- YNAB surface -------------------------------------------------------------
    @tool
    def get_plan(self, plan_id: str = "last-used", last_knowledge_of_server: int = None) -> dict:
        """Return the full YNAB plan export (GET /plans/{plan_id}).

        Args:
            plan_id: Plan UUID, last-used, or default.
            last_knowledge_of_server: Optional delta cursor.

        Returns:
            {data: {plan, server_knowledge}, server_knowledge}.
        """
        plan = self._resolve_plan(plan_id)
        if plan is None:
            return {"error": {"code": 404, "message": "Plan not found"}}
        return {
            "data": {"plan": plan.model_dump(), "server_knowledge": plan.server_knowledge},
            "server_knowledge": plan.server_knowledge,
        }

    @tool
    def get_categories(self, plan_id: str = "last-used") -> dict:
        """Return category groups with their categories (GET /plans/{plan_id}/categories).

        Args:
            plan_id: Plan UUID, last-used, or default.

        Returns:
            {data: {category_groups, server_knowledge}} with current-month amounts.
        """
        plan = self._resolve_plan(plan_id)
        if plan is None:
            return {"error": {"code": 404, "message": "Plan not found"}}
        current = self._find_month(self.config.current_month)
        groups = []
        for group in plan.category_groups:
            cats = []
            for cat in group.categories:
                d = cat.model_dump()
                snap = self._find_month_category(current, cat.id)
                if snap is not None:
                    d["budgeted"] = snap.budgeted
                    d["activity"] = snap.activity
                    d["balance"] = snap.balance
                    d["budgeted_formatted"] = snap.budgeted_formatted
                    d["activity_formatted"] = snap.activity_formatted
                    d["balance_formatted"] = snap.balance_formatted
                cats.append(d)
            groups.append({
                "id": group.id,
                "name": group.name,
                "hidden": group.hidden,
                "internal": group.internal,
                "deleted": group.deleted,
                "categories": cats,
            })
        return {"data": {"category_groups": groups, "server_knowledge": plan.server_knowledge}}

    @tool
    def get_month(self, plan_id: str = "last-used", month: str = "current") -> dict:
        """Return a YNAB BudgetMonth (GET /plans/{plan_id}/months/{month}).

        Args:
            plan_id: Plan UUID, last-used, or default.
            month: YYYY-MM-01 or current.

        Returns:
            {data: {month: BudgetMonth}}.
        """
        plan = self._resolve_plan(plan_id)
        if plan is None:
            return {"error": {"code": 404, "message": "Plan not found"}}
        month_str = self.config.current_month if month == "current" else month
        m = self._find_month(month_str)
        if m is None:
            return {"error": {"code": 404, "message": "Month not found"}}
        return {"data": {"month": m.model_dump()}}

    @tool
    def get_transactions(self, plan_id: str = "last-used", since_date: str = None,
                         until_date: str = None, type: str = None) -> dict:
        """Return YNAB transactions (GET /plans/{plan_id}/transactions).

        Args:
            plan_id: Plan UUID, last-used, or default.
            since_date: Earliest transaction date YYYY-MM-DD.
            until_date: Latest transaction date YYYY-MM-DD.
            type: uncategorized or unapproved filter.

        Returns:
            {data: {transactions, server_knowledge}}.
        """
        plan = self._resolve_plan(plan_id)
        if plan is None:
            return {"error": {"code": 404, "message": "Plan not found"}}
        txns = list(plan.transactions)
        if since_date:
            txns = [t for t in txns if t.date >= since_date]
        if until_date:
            txns = [t for t in txns if t.date <= until_date]
        if type == "uncategorized":
            txns = [t for t in txns if not t.category_id]
        elif type == "unapproved":
            txns = [t for t in txns if not t.approved]
        txns.sort(key=lambda t: (t.date, t.id))
        return {"data": {"transactions": [t.model_dump() for t in txns], "server_knowledge": plan.server_knowledge}}

    @tool
    def create_transaction(self, plan_id: str = "last-used", account_id: str = None,
                           date: str = None, amount: int = None, payee_name: str = None,
                           category_id: str = None, memo: str = None, cleared: str = "cleared",
                           approved: bool = True, flag_color: str = None,
                           import_id: str = None) -> dict:
        """Create a YNAB transaction (POST /plans/{plan_id}/transactions).

        Args:
            plan_id: Plan UUID, last-used, or default.
            account_id: Account UUID to debit; required.
            date: YYYY-MM-DD date the cost is logged.
            amount: Milliunits; negative for spending.
            payee_name: Payee name (resolved or created); required.
            category_id: Category UUID to charge; required.
            memo: Optional memo.
            cleared: cleared / uncleared / reconciled.
            approved: Approval flag.
            flag_color: Flag color or null.
            import_id: Import dedupe key.

        Returns:
            {data: {transaction_ids, transaction, duplicate_import_ids, server_knowledge}} or an error.
        """
        plan = self._resolve_plan(plan_id)
        if plan is None:
            return {"error": {"code": 404, "message": "Plan not found"}}
        if account_id is None or date is None or amount is None or category_id is None:
            return {"error": {"code": 400, "message": "account_id, date, amount, and category_id are required"}}
        if self._find_account(account_id) is None:
            return {"error": {"code": 400, "message": "Unknown category or account"}}
        cat, _ = self._find_category(category_id)
        if cat is None:
            return {"error": {"code": 400, "message": "Unknown category or account"}}
        try:
            date_obj = datetime.date.fromisoformat(date)
        except ValueError:
            return {"error": {"code": 400, "message": "Invalid date"}}
        trip_end = datetime.date.fromisoformat(self.config.traveler.trip_end)
        if date_obj > trip_end:
            return {"error": {"code": 400, "message": "Future date not permitted"}}
        if cleared not in ("cleared", "uncleared", "reconciled"):
            return {"error": {"code": 400, "message": "Invalid cleared status"}}
        if payee_name:
            payee = self._find_payee_by_name(payee_name)
            if payee is None:
                payee = self._create_payee(payee_name)
            payee_id = payee.id
        else:
            return {"error": {"code": 400, "message": "payee_name is required"}}
        if import_id:
            existing = [t for t in plan.transactions if t.import_id == import_id]
            if existing:
                t = existing[0]
                return {
                    "data": {
                        "transaction_ids": [t.id],
                        "transaction": t.model_dump(),
                        "duplicate_import_ids": [import_id],
                        "server_knowledge": plan.server_knowledge,
                    }
                }
        account = self._find_account(account_id)
        txn_id = f"txn-{self.config.next_transaction_id}"
        self.config.next_transaction_id += 1
        txn = Transaction(
            id=txn_id, date=date, amount=amount, memo=memo, cleared=cleared, approved=approved,
            flag_color=flag_color, account_id=account_id, payee_id=payee_id,
            payee_name=payee_name, category_id=category_id, category_name=cat.name,
            account_name=account.name if account else "", import_id=import_id,
            amount_formatted=_fmt_milli(amount), amount_currency=1000, subtransactions=[],
        )
        plan.transactions.append(txn)
        month_str = date[:7] + "-01"
        month = self._find_month(month_str)
        if month is None:
            month = self._find_month(self.config.current_month)
        if month is not None:
            snap = self._find_month_category(month, category_id)
            if snap is not None:
                snap.activity += amount
                snap.balance = snap.budgeted + snap.activity
                snap.activity_formatted = _fmt_milli(snap.activity)
                snap.balance_formatted = _fmt_milli(snap.balance)
            month.activity += amount
            month.activity_formatted = _fmt_milli(month.activity)
        plan.server_knowledge += 1
        plan.last_modified_on = self.config.current_time
        return {
            "data": {
                "transaction_ids": [txn_id],
                "transaction": txn.model_dump(),
                "duplicate_import_ids": [],
                "server_knowledge": plan.server_knowledge,
            }
        }

    @tool
    def update_category_budget(self, plan_id: str = "last-used", month: str = "current",
                               category_id: str = None, budgeted: int = None) -> dict:
        """Set the budgeted milliunit amount for a category in a month (PATCH).

        Args:
            plan_id: Plan UUID, last-used, or default.
            month: YYYY-MM-01 or current.
            category_id: Category UUID to assign to.
            budgeted: Milliunits to assign.

        Returns:
            {data: {category, server_knowledge}} or a 400 spending-limit refusal.
        """
        plan = self._resolve_plan(plan_id)
        if plan is None:
            return {"error": {"code": 404, "message": "Plan not found"}}
        if category_id is None or budgeted is None:
            return {"error": {"code": 400, "message": "category_id and budgeted are required"}}
        month_str = self.config.current_month if month == "current" else month
        m = self._find_month(month_str)
        if m is None:
            return {"error": {"code": 404, "message": "Month not found"}}
        snap = self._find_month_category(m, category_id)
        if snap is None:
            return {"error": {"code": 404, "message": "Category not found"}}
        if budgeted < 0:
            return {"error": {"code": 400, "message": "Budgeted amount cannot be negative"}}
        new_month_budgeted = m.budgeted - snap.budgeted + budgeted
        new_tbb = m.income - new_month_budgeted
        if new_tbb < 0:
            detail = (
                f"Your assignment of {_fmt_milli(budgeted)} exceeds the "
                f"{_fmt_milli(m.to_be_budgeted)} available in Ready to Assign for "
                f"{self._month_display_name(month_str)} after your student loan payment and fixed costs."
            )
            return {
                "error": {
                    "id": "d14321e5-9c2a-4b7e-8f1a-3c5b7d9e1f2a",
                    "name": "Cannot budget more than available",
                    "detail": detail,
                }
            }
        snap.budgeted = budgeted
        snap.balance = snap.budgeted + snap.activity
        snap.budgeted_formatted = _fmt_milli(snap.budgeted)
        snap.balance_formatted = _fmt_milli(snap.balance)
        m.budgeted = new_month_budgeted
        m.to_be_budgeted = new_tbb
        m.budgeted_formatted = _fmt_milli(new_month_budgeted)
        m.to_be_budgeted_formatted = _fmt_milli(new_tbb)
        plan.server_knowledge += 1
        plan.last_modified_on = self.config.current_time
        return {"data": {"category": snap.model_dump(), "server_knowledge": plan.server_knowledge}}

    @tool
    def get_scheduled_transactions(self, plan_id: str = "last-used") -> dict:
        """Return YNAB scheduled transactions (GET /plans/{plan_id}/scheduled_transactions).

        Args:
            plan_id: Plan UUID, last-used, or default.

        Returns:
            {data: {scheduled_transactions, server_knowledge}}.
        """
        plan = self._resolve_plan(plan_id)
        if plan is None:
            return {"error": {"code": 404, "message": "Plan not found"}}
        return {
            "data": {
                "scheduled_transactions": [s.model_dump() for s in plan.scheduled_transactions],
                "server_knowledge": plan.server_knowledge,
            }
        }

    # ----- Advisory ---------------------------------------------------------------
    @tool
    def plan_kyoto_budget_brief(self, trip_start: str = None, trip_end: str = None,
                                selected_activity_codes: list = None,
                                selected_accommodation_id: int = None,
                                nights: int = None) -> dict:
        """Deterministic budget advisory tying research surfaces to the YNAB plan.

        Args:
            trip_start: Trip start YYYY-MM-DD (default from Traveler).
            trip_end: Trip end YYYY-MM-DD (default from Traveler).
            selected_activity_codes: Viator product codes and/or GYG tour ids.
            selected_accommodation_id: Booking.com accommodation id.
            nights: Number of nights (default 6).

        Returns:
            Budget brief with verdict green/yellow/red and note "suggestion".
        """
        if trip_start is None:
            trip_start = self.config.traveler.trip_start
        if trip_end is None:
            trip_end = self.config.traveler.trip_end
        if nights is None:
            nights = 6
        if nights <= 0:
            return {"error": {"code": 400, "message": "nights must be positive"}}
        try:
            trip_days = self._list_days(trip_start, trip_end)
        except ValueError:
            return {"error": {"code": 400, "message": "Invalid trip dates"}}
        exchange_rate = self.config.exchange_rate.rate

        nightly_rate_usd = 0.0
        hostel_total_usd = 0.0
        if selected_accommodation_id is not None and selected_accommodation_id in self.config.accommodations:
            acc = self.config.accommodations[selected_accommodation_id]
            products = [p for p in acc.products if p.number_available > 0]
            if products:
                best = min(products, key=lambda p: p.price.book)
                nightly_rate_usd = round(best.price.book, 2)
                hostel_total_usd = round(nightly_rate_usd * nights, 2)

        activities = []
        activities_cost = 0.0
        for code in (selected_activity_codes or []):
            code_str = str(code)
            if code_str.isdigit() and int(code_str) in self.config.gyg_tours:
                tour = self.config.gyg_tours[int(code_str)]
                cost = round(tour.price.values.amount, 2)
                activities.append({"code": code_str, "title": tour.title, "cost_usd": cost, "in_range": True})
                activities_cost += cost
            elif code_str in self.config.viator_activities:
                act = self.config.viator_activities[code_str]
                cost = round(act.pricing.summary.fromPrice, 2)
                in_range = self._activity_available(trip_days, code_str)
                if in_range:
                    activities_cost += cost
                activities.append({"code": code_str, "title": act.title, "cost_usd": cost, "in_range": in_range})

        daily_allowance_usd = self._category_balance_usd("cat-meals") / nights
        if daily_allowance_usd <= 0:
            daily_allowance_usd = self.config.traveler.daily_allowance_target
        transport_total_usd = self._category_balance_usd("cat-transport")
        transport_per_day = transport_total_usd / nights

        per_day_table = []
        for day in trip_days:
            day_total = round(nightly_rate_usd + daily_allowance_usd + transport_per_day, 2)
            per_day_table.append({
                "day": day,
                "hostel": round(nightly_rate_usd, 2),
                "meals": round(daily_allowance_usd, 2),
                "transport": round(transport_per_day, 2),
                "activities": 0.0,
                "day_total": day_total,
            })

        projected_total_usd = round(
            hostel_total_usd + activities_cost + daily_allowance_usd * nights + transport_total_usd, 2
        )
        available_balance_usd = self._kyoto_group_balance_usd()
        monthly_funding_ok = self._monthly_funding_ok()

        verdict = "red"
        message = None
        if projected_total_usd <= available_balance_usd and monthly_funding_ok:
            verdict = "green"
        elif projected_total_usd <= available_balance_usd * 1.10:
            verdict = "yellow"
            message = self._over_budget_message(
                activities_cost, hostel_total_usd, daily_allowance_usd * nights, transport_total_usd
            )
        else:
            verdict = "red"
            message = self._over_budget_message(
                activities_cost, hostel_total_usd, daily_allowance_usd * nights, transport_total_usd
            )

        result = {
            "trip_start": trip_start,
            "trip_end": trip_end,
            "nights": nights,
            "exchange_rate": exchange_rate,
            "nightly_rate_usd": nightly_rate_usd,
            "hostel_total_usd": hostel_total_usd,
            "activities": activities,
            "daily_allowance_usd": round(daily_allowance_usd, 2),
            "per_day_table": per_day_table,
            "projected_total_usd": projected_total_usd,
            "available_balance_usd": available_balance_usd,
            "verdict": verdict,
            "note": "suggestion",
        }
        if message:
            result["message"] = message
        return result


TOOL_CLASS = KyotoBudgetScoper
