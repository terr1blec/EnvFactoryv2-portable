"""Smart-Home Shopping & Setup environment.

A single deterministic environment reproducing a real-world journey:
browse/compare smart displays on Amazon, read accessibility-focused reviews,
order an Echo Show 8 with Prime delivery, track it to delivery, unbox it,
connect it to Wi-Fi, link it to an Alexa account, and configure its
accessibility settings (screen magnifier / large text, captions, speaking rate).

All time is simulated: ``current_time`` in state advances only through the
``advance_time`` tool, and order shipment statuses progress along
pending -> not_yet_shipped -> preparing_for_shipment -> shipped ->
out_for_delivery -> delivered based on that simulated clock.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Dict, List, Optional, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Database schema
# ---------------------------------------------------------------------------


class Address(BaseModel):
    """A shipping address on the Amazon account."""

    address_id: str = Field(..., description="Unique address id")
    name: str = Field(..., description="Recipient display name")
    line1: str = Field(..., description="Street address line 1")
    city: str = Field(..., description="City")
    state: str = Field(..., description="State code")
    postal_code: str = Field(..., description="ZIP / postal code")
    is_default: bool = Field(default=False, description="Whether this is the default shipping address")


class PaymentMethod(BaseModel):
    """A payment method stored on the Amazon account."""

    payment_method_id: str = Field(..., description="Unique payment method id")
    label: str = Field(..., description="Masked display label, e.g. 'Visa ••• 4242'")
    is_default: bool = Field(default=False, description="Whether this is the default payment method")
    declines: bool = Field(default=False, description="True when the card is declined at checkout")


class ProductSpecs(BaseModel):
    """Key specifications for a smart display."""

    display_size: str = Field(default="", description="Display diagonal, e.g. 8\"")
    resolution: str = Field(default="", description="Screen resolution, e.g. 1280 x 800")
    camera_mp: Optional[float] = Field(default=None, ge=0, description="Camera megapixels; None if no camera")
    audio: str = Field(default="", description="Audio description")
    processor: str = Field(default="", description="Processor model")
    hub_support: List[str] = Field(default_factory=list, description="Smart home hub protocols supported")
    connectivity: List[str] = Field(default_factory=list, description="Connectivity options")
    dimensions: str = Field(default="", description="Physical dimensions")
    weight: str = Field(default="", description="Weight")
    power_adapter_watts: Optional[float] = Field(default=None, ge=0, description="Power adapter wattage")


class Product(BaseModel):
    """A smart display in the Amazon catalogue."""

    asin: str = Field(..., pattern=r"^[A-Z0-9]{10}$", description="10-character Amazon Standard Identification Number")
    title: str = Field(..., description="Full product title")
    brand: str = Field(default="Amazon", description="Brand")
    price: float = Field(..., gt=0, description="Current buy-box price in USD")
    list_price: float = Field(..., ge=0, description="List price in USD")
    rating: Optional[float] = Field(default=None, ge=1.0, le=5.0, description="Star rating 1.0-5.0; None if unrated")
    review_count: int = Field(default=0, ge=0, description="Number of customer reviews")
    is_prime_eligible: bool = Field(default=True, description="Prime eligible offer")
    is_amazon_fulfilled: bool = Field(default=True, description="Fulfilled by Amazon")
    is_free_shipping_eligible: bool = Field(default=True, description="Free shipping eligible")
    availability: str = Field(default="in_stock", description="in_stock or currently_unavailable")
    features: List[str] = Field(default_factory=list, description="Product bullet features")
    specs: ProductSpecs = Field(default_factory=ProductSpecs, description="Key specifications")
    colors: List[str] = Field(default_factory=lambda: ["Charcoal", "Glacier White"], description="Color variations")
    browse_node: int = Field(default=2102313011, description="Amazon browse node")
    detail_page_url: str = Field(default="", description="Detail page URL")
    thumbnail: str = Field(default="", description="Search thumbnail URL")
    image_url: str = Field(default="", description="Primary product image URL")
    max_order_qty: int = Field(default=5, ge=1, description="Maximum order quantity per line")


class Review(BaseModel):
    """An editorial or accessibility-focused review."""

    review_id: str = Field(..., description="Unique review id")
    product_asin: str = Field(..., description="Reviewed product ASIN")
    source: str = Field(..., description="Publication or author")
    source_type: str = Field(..., description="professional, accessibility_org, blogger, or video")
    author: str = Field(..., description="Review author")
    title: str = Field(..., description="Review title")
    url: str = Field(default="", description="Canonical URL")
    rating: float = Field(default=0, ge=0, le=5, description="Score 0-5; 0 means no score")
    verdict: str = Field(default="", description="Bottom-line verdict")
    accessibility_highlights: List[str] = Field(default_factory=list, description="Accessibility features called out")
    excerpt: str = Field(default="", description="Quoted excerpt")
    published_at: str = Field(default="", description="Publication date (ISO)")


class CartItem(BaseModel):
    """One line in the shopping cart."""

    cart_item_id: str = Field(..., description="Unique cart line id")
    asin: str = Field(..., description="Product ASIN")
    quantity: int = Field(..., ge=1, description="Units on the line")
    unit_price: float = Field(..., ge=0, description="Buy-box price at add time")
    line_total: float = Field(..., ge=0, description="unit_price * quantity")
    is_prime_eligible: bool = Field(default=True, description="Prime eligibility copied from offer")


class Cart(BaseModel):
    """The customer's Amazon shopping cart."""

    cart_id: str = Field(..., description="Cart id")
    customer_id: str = Field(..., description="Owning customer id")
    items: List[CartItem] = Field(default_factory=list, description="Cart lines")
    subtotal: float = Field(default=0, ge=0, description="Sum of line totals")


class DeliveryOption(BaseModel):
    """Template for a checkout delivery choice."""

    delivery_option_id: str = Field(..., description="Short id: SD, ND, TD, AD, ST")
    name: str = Field(..., description="Display name")
    speed: str = Field(..., description="same_day, next_day, two_day, amazon_day, standard")
    price: float = Field(default=0, ge=0, description="Shipping cost in USD")
    delivery_date: str = Field(default="", description="Delivery promise date")
    fastest_delivery_text: str = Field(default="", description="Fastest promise text")
    requires_prime: bool = Field(default=True, description="Requires Prime membership")
    cutoff_time: str = Field(default="", description="Same-day cutoff time (HH:MM)")
    min_order_value: float = Field(default=0, ge=0, description="Minimum cart subtotal for free delivery")
    eligible: bool = Field(default=True, description="Eligibility computed per request")


class OrderItem(BaseModel):
    """Snapshot of an ordered line at checkout."""

    asin: str = Field(..., description="Product ASIN")
    title: str = Field(..., description="Product title snapshot")
    quantity: int = Field(..., ge=1, description="Units ordered")
    unit_price: float = Field(..., ge=0, description="Unit price at checkout")
    line_total: float = Field(..., ge=0, description="unit_price * quantity")


class OrderDeliveryOption(BaseModel):
    """Snapshot of the delivery choice on an order."""

    delivery_option_id: str = Field(..., description="Chosen delivery option id")
    name: str = Field(..., description="Chosen delivery option name")
    speed: str = Field(..., description="Chosen delivery speed")
    delivery_date: str = Field(default="", description="Estimated delivery date (ISO)")
    price: float = Field(default=0, ge=0, description="Shipping price charged")


class Shipment(BaseModel):
    """A shipment with carrier and tracking number."""

    shipment_id: str = Field(..., description="Unique shipment id")
    carrier: str = Field(..., description="Carrier name")
    tracking_number: str = Field(..., description="Tracking number")
    shipped_at: Optional[str] = Field(default=None, description="ISO datetime shipped")
    delivered_at: Optional[str] = Field(default=None, description="ISO datetime delivered")


class OrderStatusEvent(BaseModel):
    """A timestamped status change on an order."""

    status: str = Field(..., description="Order status at this event")
    at: str = Field(..., description="ISO datetime")
    tracking_number: Optional[str] = Field(default=None, description="Tracking number if shipped event")
    carrier: Optional[str] = Field(default=None, description="Carrier if shipped event")


class Order(BaseModel):
    """A placed Amazon order with shipment tracking."""

    order_id: str = Field(..., pattern=r"^\d{3}-\d{7}-\d{7}$", description="Amazon order number")
    customer_id: str = Field(..., description="Owning customer id")
    items: List[OrderItem] = Field(..., min_length=1, description="Order line snapshot")
    delivery_option: OrderDeliveryOption = Field(..., description="Chosen delivery option snapshot")
    shipping_address: Address = Field(..., description="Shipping address snapshot")
    payment_method: str = Field(..., description="Masked payment method")
    status: str = Field(default="pending", description="Order lifecycle status")
    subtotal: float = Field(default=0, ge=0, description="Subtotal in USD")
    shipping: float = Field(default=0, ge=0, description="Shipping in USD")
    tax: float = Field(default=0, ge=0, description="Tax in USD")
    total: float = Field(default=0, ge=0, description="Total in USD")
    placed_at: str = Field(..., description="ISO datetime placed")
    estimated_delivery_date: str = Field(..., description="ISO delivery estimate")
    shipments: List[Shipment] = Field(default_factory=list, description="Shipments")
    status_history: List[OrderStatusEvent] = Field(default_factory=list, description="Timestamped status events")
    package_opened: bool = Field(default=False, description="Whether the delivered package was opened")


class WiFiNetwork(BaseModel):
    """A Wi-Fi network the Echo can see or join."""

    ssid: str = Field(..., description="Network name, e.g. HomeNetwork-5G")
    band: str = Field(..., description="2.4GHz or 5GHz")
    security: str = Field(default="WPA2", description="WPA2, WPA3, WPA2/WPA3, or Open")
    signal_strength: int = Field(..., ge=0, le=100, description="RSSI-scaled signal 0-100")
    is_known: bool = Field(default=False, description="Saved in the Alexa app (Frustration-Free Setup)")
    password: str = Field(default="", description="Network password (internal validation only)")


class CaptionPreferences(BaseModel):
    """Caption styling preferences."""

    text_size: str = Field(default="medium", description="small, medium, or large")
    font: str = Field(default="Default", description="Caption font")
    text_color: str = Field(default="White", description="Caption text color")
    background_opacity: float = Field(default=0.8, ge=0, le=1, description="Caption background opacity 0-1")


class AccessibilitySettings(BaseModel):
    """Per-device accessibility configuration (Amazon Alexa accessibility menu)."""

    voiceview: bool = Field(default=False, description="VoiceView screen reader reads items on screen aloud")
    screen_magnifier: bool = Field(default=False, description="Screen Magnifier enlarges on-screen content")
    color_inversion: bool = Field(default=False, description="Color Inversion exchanges color values")
    color_correction: str = Field(default="off", description="off, deuteranomaly, protanomaly, or tritanomaly")
    closed_captioning: bool = Field(default=False, description="Closed Captioning for video audio")
    alexa_captions: bool = Field(default=False, description="Captions for Alexa's responses")
    call_captioning: bool = Field(default=False, description="Real-time captions for Alexa calls")
    real_time_text: bool = Field(default=False, description="Live chat feed during Alexa calls or Drop In")
    caption_preferences: CaptionPreferences = Field(default_factory=CaptionPreferences, description="Caption styling")
    preferred_speaking_rate: int = Field(default=0, description="Alexa speaking rate -2..+4 (0 = default)")


class Device(BaseModel):
    """A physical Echo device registered to the Alexa account."""

    device_id: str = Field(..., description="Unique Echo device id")
    product_asin: str = Field(default="B0BLRZTX7Q", description="Ordered model ASIN")
    name: str = Field(default="", description="Device name chosen at setup")
    room: str = Field(default="", description="Room chosen at setup")
    serial_number: str = Field(..., description="Serial printed on the device")
    software_version: str = Field(default="", description="Firmware version")
    wifi_network: Optional[WiFiNetwork] = Field(default=None, description="Connected Wi-Fi network")
    online: bool = Field(default=False, description="Online status")
    setup_status: str = Field(default="new_in_box", description="Device lifecycle status")
    accessibility: AccessibilitySettings = Field(default_factory=AccessibilitySettings, description="Accessibility settings")
    registered_account: str = Field(default="", description="Linked Amazon account id")


class SetupSession(BaseModel):
    """The on-device onboarding state machine."""

    setup_id: str = Field(..., description="Unique setup session id")
    device_id: str = Field(..., description="Device being set up")
    current_step: str = Field(default="welcome", description="Current onboarding step")
    language: str = Field(default="English (United States)", description="Selected language")
    wifi_password_attempts: int = Field(default=0, ge=0, le=3, description="Wrong-password retry counter")
    otp_required: bool = Field(default=False, description="Two-factor code required")
    expected_otp: str = Field(default="", description="Deterministic verification code")
    completed_at: Optional[str] = Field(default=None, description="ISO datetime completed")


class Customer(BaseModel):
    """The Amazon account holder."""

    customer_id: str = Field(..., description="Unique Amazon account id")
    name: str = Field(..., description="Account display name")
    email: str = Field(..., pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$", description="Sign-in email")
    password: str = Field(..., description="Account password for device sign-in")
    is_prime: bool = Field(default=True, description="Prime membership status")
    requires_otp: bool = Field(default=True, description="Two-factor authentication enabled")
    addresses: List[Address] = Field(..., min_length=1, description="Shipping addresses")
    payment_methods: List[PaymentMethod] = Field(..., min_length=1, description="Payment methods")
    known_wifi_networks: List[WiFiNetwork] = Field(default_factory=list, description="Wi-Fi networks saved in the Alexa app")
    devices: List[Device] = Field(default_factory=list, description="Registered Echo devices")


# ---------------------------------------------------------------------------
# Reference data
# ---------------------------------------------------------------------------

PRODUCTS_DATA = [
    {
        "asin": "B0BLRZTX7Q",
        "title": "Echo Show 8 | 3rd generation (2023 release), HD smart touchscreen with spatial audio, smart home hub and Alexa, Charcoal",
        "brand": "Amazon",
        "price": 149.99,
        "list_price": 149.99,
        "rating": 4.3,
        "review_count": 404,
        "features": [
            "MEET ALEXA: Voice-controlled HD smart display with speaker that uses the Alexa voice service to play music, set timers and alarms, make your home smarter with compatible devices, and more.",
            "BETTER INSIDE AND OUT: entertainment is more immersive with spatial audio and an 8\" HD touchscreen. Video interactions are crisper with high-quality sound and a 13 MP camera.",
            "SMART HOME, SIMPLIFIED: pair and control devices compatible with Zigbee, Matter and Thread without a separate smart home hub.",
            "DESIGNED TO PROTECT YOUR PRIVACY: built with multiple layers of privacy control including a Mic/Camera Off button and a built-in camera cover.",
        ],
        "specs": {
            "display_size": "8\"",
            "resolution": "1280 x 800",
            "camera_mp": 13,
            "audio": "Spatial audio, 2x 2\" drivers",
            "processor": "Octa-core Amazon AZ2",
            "hub_support": ["Zigbee", "Matter", "Thread", "Sidewalk"],
            "connectivity": ["Wi-Fi 802.11a/b/g/n/ac", "Bluetooth"],
            "dimensions": "7.9 x 5.5 x 4.2 in",
            "weight": "1030 g",
            "power_adapter_watts": 30,
        },
        "colors": ["Charcoal", "Glacier White"],
        "detail_page_url": "https://www.amazon.com/dp/B0BLRZTX7Q",
        "thumbnail": "https://m.media-amazon.com/images/I/61iu+HLbejL._AC_UY218_.jpg",
        "image_url": "https://m.media-amazon.com/images/I/61iu+HLbejL._AC_SL500_.jpg",
        "max_order_qty": 5,
    },
    {
        "asin": "B0BLS3X4V8",
        "title": "Echo Show 5 | 3rd generation (2023 release), HD smart display with Alexa and 2 MP camera, Charcoal",
        "brand": "Amazon",
        "price": 89.99,
        "list_price": 99.99,
        "rating": 4.6,
        "review_count": 4213,
        "features": [
            "MEET ALEXA: Compact 5.5\" smart display that shows the time, weather, music, and more.",
            "COMPACT AND SMART: fits on a nightstand or counter and controls compatible smart home devices.",
            "DESIGNED TO PROTECT YOUR PRIVACY: built with a mic/camera off button and camera shutter.",
        ],
        "specs": {
            "display_size": "5.5\"",
            "resolution": "960 x 480",
            "camera_mp": 2,
            "audio": "1x 1.65\" full-range driver",
            "processor": "MediaTek MT8163",
            "hub_support": ["Sidewalk"],
            "connectivity": ["Wi-Fi 802.11a/b/g/n/ac", "Bluetooth"],
            "dimensions": "5.8 x 3.2 x 3.6 in",
            "weight": "456 g",
            "power_adapter_watts": 22,
        },
        "colors": ["Charcoal", "Glacier White"],
        "max_order_qty": 5,
    },
    {
        "asin": "B09B2XK9J8",
        "title": "Echo Show 10 (3rd Gen) | HD smart display with motion and 13 MP camera, Charcoal",
        "brand": "Amazon",
        "price": 249.99,
        "list_price": 249.99,
        "rating": 4.5,
        "review_count": 12284,
        "features": [
            "MOTION: the display rotates to keep you in frame during video calls and shows content as you move.",
            "SMART HOME HUB: control compatible Zigbee and Sidewalk devices without a separate hub.",
            "13 MP camera with auto-framing and built-in camera shutter.",
        ],
        "specs": {
            "display_size": "10.1\"",
            "resolution": "1280 x 800",
            "camera_mp": 13,
            "audio": "2x 1\" tweeters and 1x 3\" woofer",
            "processor": "Amazon AZ1",
            "hub_support": ["Zigbee", "Sidewalk"],
            "connectivity": ["Wi-Fi 802.11a/b/g/n/ac", "Bluetooth"],
            "dimensions": "9.9 x 6.7 x 6.7 in",
            "weight": "2.6 kg",
            "power_adapter_watts": 30,
        },
        "colors": ["Charcoal", "Glacier White"],
        "max_order_qty": 5,
    },
    {
        "asin": "B0BLZQ2D1V",
        "title": "Echo Show 15 | Full HD 15.6\" smart display with Alexa, smart home hub and Fire TV, Charcoal",
        "brand": "Amazon",
        "price": 249.99,
        "list_price": 279.99,
        "rating": 4.4,
        "review_count": 3128,
        "features": [
            "LARGE 15.6\" FULL HD DISPLAY: family calendar, photo slideshows, and widgets at a glance.",
            "FIRE TV BUILT IN: stream video and control your entertainment hands-free.",
            "SMART HOME HUB: built-in Zigbee, Matter and Thread support.",
        ],
        "specs": {
            "display_size": "15.6\"",
            "resolution": "1920 x 1080",
            "camera_mp": 5,
            "audio": "2x 1.5\" drivers",
            "processor": "Octa-core",
            "hub_support": ["Zigbee", "Matter", "Thread"],
            "connectivity": ["Wi-Fi 802.11a/b/g/n/ac", "Bluetooth"],
            "dimensions": "15.3 x 9.6 x 0.5 in",
            "weight": "3.5 kg",
            "power_adapter_watts": 30,
        },
        "colors": ["Charcoal"],
        "max_order_qty": 3,
    },
    {
        "asin": "B0F1T1YQ7Z",
        "title": "Echo Show 21 | 21.5\" FHD smart display with Alexa, smart home hub and Fire TV, (2025 release), Charcoal",
        "brand": "Amazon",
        "price": 399.99,
        "list_price": 419.99,
        "rating": 4.2,
        "review_count": 212,
        "features": [
            "LARGEST ECHO SHOW: a 21.5\" FHD display for the whole family.",
            "FIRE TV BUILT IN: stream, control your home, and see your family calendar.",
            "13 MP camera with auto-framing and a built-in camera shutter.",
        ],
        "specs": {
            "display_size": "21.5\"",
            "resolution": "1920 x 1080",
            "camera_mp": 13,
            "audio": "3x 1.5\" drivers",
            "processor": "Octa-core",
            "hub_support": ["Zigbee", "Matter", "Thread"],
            "connectivity": ["Wi-Fi 6E", "Bluetooth"],
            "dimensions": "20.5 x 12.6 x 1.1 in",
            "weight": "5.1 kg",
            "power_adapter_watts": 30,
        },
        "colors": ["Charcoal"],
        "max_order_qty": 2,
    },
    {
        "asin": "B0CGV2G5T8",
        "title": "Echo Hub | 8\" smart home control panel with Alexa, Charcoal",
        "brand": "Amazon",
        "price": 179.99,
        "list_price": 179.99,
        "rating": 4.3,
        "review_count": 1091,
        "features": [
            "SMART HOME CONTROL PANEL: control compatible devices and routines with a tap.",
            "NO CAMERA: designed for the bedroom with privacy in mind.",
            "BUILT-IN ZIGBEE, MATTER, THREAD AND SIDEWALK HUB.",
        ],
        "specs": {
            "display_size": "8\"",
            "resolution": "1280 x 800",
            "camera_mp": None,
            "audio": "2x full-range drivers",
            "processor": "Octa-core",
            "hub_support": ["Zigbee", "Matter", "Thread", "Sidewalk"],
            "connectivity": ["Wi-Fi 802.11a/b/g/n/ac", "Bluetooth", "Thread"],
            "dimensions": "7.8 x 5.4 x 0.5 in",
            "weight": "560 g",
            "power_adapter_watts": 30,
        },
        "colors": ["Charcoal"],
        "max_order_qty": 5,
    },
    {
        "asin": "B0F4QX8L7M",
        "title": "Echo Show 8 (4th generation, 2025 release) | HD smart display with Alexa+, Charcoal",
        "brand": "Amazon",
        "price": 179.99,
        "list_price": 179.99,
        "rating": 4.4,
        "review_count": 342,
        "features": [
            "NEW SPHEROID DESIGN with spatial audio and an 8\" HD touchscreen.",
            "ALEXA+: smarter, more conversational Alexa experiences.",
            "13 MP auto-framing camera with built-in camera shutter.",
        ],
        "specs": {
            "display_size": "8\"",
            "resolution": "1280 x 800",
            "camera_mp": 13,
            "audio": "Spatial audio, 2x 2\" drivers",
            "processor": "Octa-core Amazon AZ2",
            "hub_support": ["Zigbee", "Matter", "Thread"],
            "connectivity": ["Wi-Fi 802.11a/b/g/n/ac", "Bluetooth"],
            "dimensions": "8.2 x 5.0 x 5.9 in",
            "weight": "980 g",
            "power_adapter_watts": 30,
        },
        "colors": ["Charcoal", "Glacier White"],
        "max_order_qty": 5,
    },
    {
        "asin": "B0B4J9XQ6K",
        "title": "Google Nest Hub (2nd Gen) | 7-inch smart display with Google Assistant, Chalk",
        "brand": "Google",
        "price": 99.99,
        "list_price": 99.99,
        "rating": 4.6,
        "review_count": 50123,
        "features": [
            "SMART DISPLAY WITH GOOGLE ASSISTANT: control compatible devices and stream video.",
            "NO CAMERA: designed for the bedroom with sleep sensing (with compatible sensors).",
            "MULTI-ROOM AUDIO and Matter support.",
        ],
        "specs": {
            "display_size": "7\"",
            "resolution": "1024 x 600",
            "camera_mp": None,
            "audio": "1x 1.5\" driver",
            "processor": "Amlogic",
            "hub_support": ["Matter"],
            "connectivity": ["Wi-Fi 802.11a/b/g/n/ac", "Bluetooth"],
            "dimensions": "7.1 x 4.7 x 2.7 in",
            "weight": "558 g",
            "power_adapter_watts": 15,
        },
        "colors": ["Chalk", "Charcoal"],
        "max_order_qty": 5,
    },
    {
        "asin": "B07W5HDP3C",
        "title": "Google Nest Hub Max | 10-inch smart display with camera, Chalk",
        "brand": "Google",
        "price": 229.99,
        "list_price": 229.99,
        "rating": 4.6,
        "review_count": 38910,
        "features": [
            "10-INCH HD SMART DISPLAY with a 6.5 MP camera for video calls.",
            "STRONGER AUDIO: dual 18 mm drivers and a 30 W woofer.",
            "BUILT-IN GOOGLE ASSISTANT with Thread support.",
        ],
        "specs": {
            "display_size": "10\"",
            "resolution": "1280 x 800",
            "camera_mp": 6.5,
            "audio": "2x 18 mm drivers and 30 W woofer",
            "processor": "NXP i.MX 8M",
            "hub_support": ["Thread"],
            "connectivity": ["Wi-Fi 802.11a/b/g/n/ac", "Bluetooth"],
            "dimensions": "9.9 x 7.2 x 4.1 in",
            "weight": "1.3 kg",
            "power_adapter_watts": 15,
        },
        "colors": ["Chalk", "Charcoal"],
        "max_order_qty": 5,
    },
    {
        "asin": "B0B4KJ7L2N",
        "title": "Echo Show 5 (2nd Generation, 2021 release) | Smart display with Alexa and 2 MP camera, Charcoal",
        "brand": "Amazon",
        "price": 84.99,
        "list_price": 84.99,
        "rating": 4.5,
        "review_count": 76543,
        "availability": "currently_unavailable",
        "features": [
            "MEET ALEXA: compact 5.5\" smart display for the nightstand or counter.",
            "2 MP camera with a built-in camera shutter.",
        ],
        "specs": {
            "display_size": "5.5\"",
            "resolution": "960 x 480",
            "camera_mp": 2,
            "audio": "1x 1.65\" full-range driver",
            "processor": "MediaTek MT8163",
            "hub_support": ["Sidewalk"],
            "connectivity": ["Wi-Fi 802.11a/b/g/n/ac", "Bluetooth"],
            "dimensions": "5.8 x 3.2 x 3.6 in",
            "weight": "419 g",
            "power_adapter_watts": 15,
        },
        "colors": ["Charcoal", "Deep Sea Blue"],
        "max_order_qty": 3,
    },
    {
        "asin": "B07PF1Y28C",
        "title": "Echo Show 8 (2nd Gen, 2021 release) | HD smart display with Alexa and 13 MP camera, Charcoal",
        "brand": "Amazon",
        "price": 129.99,
        "list_price": 129.99,
        "rating": 4.4,
        "review_count": 30987,
        "features": [
            "MEET ALEXA: 8\" HD smart display with a 13 MP camera and built-in camera shutter.",
            "SMART HOME HUB: control compatible Zigbee devices without a separate hub.",
        ],
        "specs": {
            "display_size": "8\"",
            "resolution": "1280 x 800",
            "camera_mp": 13,
            "audio": "2x 2\" drivers",
            "processor": "Octa-core Amazon AZ1",
            "hub_support": ["Zigbee", "Sidewalk"],
            "connectivity": ["Wi-Fi 802.11a/b/g/n/ac", "Bluetooth"],
            "dimensions": "7.9 x 5.4 x 4.2 in",
            "weight": "1030 g",
            "power_adapter_watts": 30,
        },
        "colors": ["Charcoal", "Glacier White"],
        "max_order_qty": 5,
    },
]

REVIEWS_DATA = [
    {
        "review_id": "rev-pcmag-8",
        "product_asin": "B0BLRZTX7Q",
        "source": "PCMag",
        "source_type": "professional",
        "author": "Will Greenwald",
        "title": "Echo Show 8 (3rd Generation) Review",
        "url": "https://www.pcmag.com/reviews/amazon-echo-show-8-3rd-generation",
        "rating": 4.5,
        "verdict": "The bottom line: The third-generation Echo Show 8 remains the best Alexa smart display for most homes.",
        "accessibility_highlights": ["VoiceView screen reader", "Screen Magnifier", "Captions", "Call Captioning"],
        "excerpt": "The Echo Show 8 remains the best Alexa smart display for most homes.",
        "published_at": "2023-09-20",
    },
    {
        "review_id": "rev-verge-8",
        "product_asin": "B0BLRZTX7Q",
        "source": "The Verge",
        "source_type": "professional",
        "author": "Jennifer Pattison Tuohy",
        "title": "Echo Show 8 (3rd Gen) review: still the smart display to beat",
        "url": "https://www.theverge.com/23014690/amazon-echo-show-8-3rd-gen-review",
        "rating": 0,
        "verdict": "The third-generation Echo Show 8 is still the smart display to beat for Alexa fans.",
        "accessibility_highlights": ["VoiceView screen reader", "Screen Magnifier", "Captions"],
        "excerpt": "Amazon's mid-range smart display gets a camera upgrade and a full smart home hub.",
        "published_at": "2023-09-20",
    },
    {
        "review_id": "rev-techradar-8",
        "product_asin": "B0BLRZTX7Q",
        "source": "TechRadar",
        "source_type": "professional",
        "author": "TechRadar Reviews",
        "title": "Echo Show 8 (3rd generation) review: a near-perfect smart display",
        "url": "https://www.techradar.com/reviews/amazon-echo-show-8",
        "rating": 4.0,
        "verdict": "A near-perfect smart display for the price.",
        "accessibility_highlights": ["Screen Magnifier", "Captions"],
        "excerpt": "The Echo Show 8 is a near-perfect smart display.",
        "published_at": "2023-10-11",
    },
    {
        "review_id": "rev-toms-8",
        "product_asin": "B0BLRZTX7Q",
        "source": "Tom's Guide",
        "source_type": "professional",
        "author": "Tom's Guide Staff",
        "title": "Echo Show 8 (3rd Gen) review: the best Alexa smart display",
        "url": "https://www.tomsguide.com/reviews/amazon-echo-show-8-3rd-gen",
        "rating": 4.5,
        "verdict": "The Echo Show 8's 13 MP auto-framing camera and fast Wi-Fi make it the best Alexa display.",
        "accessibility_highlights": ["Captions"],
        "excerpt": "It supports Wi-Fi 802.11a/b/g/n/ac and has a 13 MP auto-framing camera.",
        "published_at": "2023-09-21",
    },
    {
        "review_id": "rev-reviewed-8g2",
        "product_asin": "B07PF1Y28C",
        "source": "Reviewed.com",
        "source_type": "accessibility",
        "author": "Cassandra Brooklyn",
        "title": "Echo Show 8: A caregiver's perspective",
        "url": "https://www.reviewed.com/smart-home/features/echo-show-8-review",
        "rating": 0,
        "verdict": "For caregivers, voice-first usability makes the Echo Show 8 a helpful companion.",
        "accessibility_highlights": ["VoiceView screen reader", "Screen Magnifier"],
        "excerpt": "As a caregiver, I found the voice-first design let me help without fiddling with menus.",
        "published_at": "2021-11-05",
    },
    {
        "review_id": "rev-lobg-echo",
        "product_asin": "B0BLRZTX7Q",
        "source": "Life of a Blind Girl",
        "source_type": "blogger",
        "author": "Holly",
        "title": "Amazon Echo and accessibility: VoiceView, Screen Magnifier and more",
        "url": "https://lifeofablindgirl.com/2023/10/12/amazon-echo-accessibility/",
        "rating": 0,
        "verdict": "The accessibility features on Echo devices make them usable without sight.",
        "accessibility_highlights": ["VoiceView screen reader", "Screen Magnifier", "Color Inversion", "Color Correction"],
        "excerpt": "VoiceView reads the screen to me, and the Screen Magnifier lets me enlarge content.",
        "published_at": "2023-10-12",
    },
    {
        "review_id": "rev-rnib-echo",
        "product_asin": "B0BLRZTX7Q",
        "source": "RNIB",
        "source_type": "accessibility_org",
        "author": "RNIB Technology Team",
        "title": "Amazon Echo smart speakers and displays",
        "url": "https://www.rnib.org.uk/living-with-sight-loss/assistive-aids/amazon-echo/",
        "rating": 0,
        "verdict": "Echo devices are very accessible and usable for blind and partially sighted people.",
        "accessibility_highlights": ["VoiceView screen reader", "Voice control"],
        "excerpt": "Voice control is the great leveler, giving blind users the same access as sighted users.",
        "published_at": "2022-03-08",
    },
    {
        "review_id": "rev-afb-echo",
        "product_asin": "B0BLRZTX7Q",
        "source": "AFB AccessWorld",
        "source_type": "accessibility_org",
        "author": "Jamie Pauls",
        "title": "Echo Show 8: Setting up with VoiceOver and using Alexa",
        "url": "https://www.afb.org/aw/23/10/16788",
        "rating": 0,
        "verdict": "Setup is possible with the Alexa app and VoiceOver, and voice purchasing works well.",
        "accessibility_highlights": ["VoiceView screen reader", "Alexa app with VoiceOver"],
        "excerpt": "I set up the device using the Alexa app on my iPhone with VoiceOver.",
        "published_at": "2022-10-01",
    },
    {
        "review_id": "rev-blindlife-8",
        "product_asin": "B0BLRZTX7Q",
        "source": "The Blind Life",
        "source_type": "video",
        "author": "Sam",
        "title": "Echo Show 8 unboxing and accessibility overview",
        "url": "https://www.youtube.com/watch?v=example-blindlife-8",
        "rating": 0,
        "verdict": "The Screen Magnifier and VoiceView gestures are easy to learn and use.",
        "accessibility_highlights": ["Screen Magnifier", "VoiceView screen reader", "Show and Tell"],
        "excerpt": "Let's unbox the Echo Show 8 and walk through the accessibility features.",
        "published_at": "2024-01-15",
    },
    {
        "review_id": "rev-blindlife-5",
        "product_asin": "B0BLS3X4V8",
        "source": "The Blind Life",
        "source_type": "video",
        "author": "Sam",
        "title": "Echo Show 5 accessibility tour",
        "url": "https://www.youtube.com/watch?v=example-blindlife-5",
        "rating": 0,
        "verdict": "A compact option with the same accessibility toolkit.",
        "accessibility_highlights": ["VoiceView screen reader", "Screen Magnifier"],
        "excerpt": "The Show 5 is smaller but still gives you VoiceView and the Screen Magnifier.",
        "published_at": "2024-02-20",
    },
]

WIFI_NETWORKS_DATA = [
    {"ssid": "HomeNetwork-5G", "band": "5GHz", "security": "WPA2", "signal_strength": 92, "is_known": True, "password": "Home2026!"},
    {"ssid": "HomeNetwork", "band": "2.4GHz", "security": "WPA2", "signal_strength": 70, "is_known": True, "password": "Home2026!"},
    {"ssid": "XFINITY-7A3K", "band": "5GHz", "security": "WPA2/WPA3", "signal_strength": 55, "is_known": False, "password": "xfi-seattle"},
    {"ssid": "ATT-Vn9m4", "band": "2.4GHz", "security": "WPA3", "signal_strength": 41, "is_known": False, "password": "att12345"},
    {"ssid": "CoffeeShop_Guest", "band": "2.4GHz", "security": "Open", "signal_strength": 23, "is_known": False, "password": ""},
]

DELIVERY_OPTIONS_DATA = [
    {"delivery_option_id": "SD", "name": "Prime Same-Day", "speed": "same_day", "price": 0, "requires_prime": True, "cutoff_time": "13:00", "min_order_value": 25.0},
    {"delivery_option_id": "ND", "name": "Prime Next-Day", "speed": "next_day", "price": 0, "requires_prime": True, "cutoff_time": "", "min_order_value": 0.0},
    {"delivery_option_id": "TD", "name": "Prime Two-Day", "speed": "two_day", "price": 0, "requires_prime": True, "cutoff_time": "", "min_order_value": 0.0},
    {"delivery_option_id": "AD", "name": "Amazon Day", "speed": "amazon_day", "price": 0, "requires_prime": True, "cutoff_time": "", "min_order_value": 0.0},
    {"delivery_option_id": "ST", "name": "Standard", "speed": "standard", "price": 0, "requires_prime": False, "cutoff_time": "", "min_order_value": 35.0},
]

SAME_DAY_ZIPS = {"98101", "98121"}
SAME_DAY_CUTOFF = "13:00"
TAX_RATE = 0.0875


def _default_products() -> Dict[str, Product]:
    products: Dict[str, Product] = {}
    for data in PRODUCTS_DATA:
        d = dict(data)
        d.setdefault("detail_page_url", f"https://www.amazon.com/dp/{d['asin']}")
        d.setdefault("thumbnail", f"https://m.media-amazon.com/images/I/{d['asin']}._AC_UY218_.jpg")
        d.setdefault("image_url", f"https://m.media-amazon.com/images/I/{d['asin']}._AC_SL500_.jpg")
        products[d["asin"]] = Product(**d)
    return products


def _default_reviews() -> List[Review]:
    return [Review(**r) for r in REVIEWS_DATA]


def _default_wifi_networks() -> List[WiFiNetwork]:
    return [WiFiNetwork(**n) for n in WIFI_NETWORKS_DATA]


def _default_delivery_options() -> List[DeliveryOption]:
    return [DeliveryOption(**o) for o in DELIVERY_OPTIONS_DATA]


def _default_customer() -> Customer:
    known = [n for n in WIFI_NETWORKS_DATA if n["is_known"]]
    return Customer(
        customer_id="A1B2C3D4E5F6G7",
        name="Ching",
        email="ching@example.com",
        password="Ching2026!",
        is_prime=True,
        requires_otp=True,
        addresses=[
            Address(address_id="addr-1", name="Ching", line1="2101 4th Ave", city="Seattle", state="WA", postal_code="98121", is_default=True),
            Address(address_id="addr-2", name="Ching", line1="800 Pine St", city="Seattle", state="WA", postal_code="98101", is_default=False),
        ],
        payment_methods=[
            PaymentMethod(payment_method_id="pm-1", label="Visa ••• 4242", is_default=True),
            PaymentMethod(payment_method_id="pm-2", label="Amex ••• 0005", is_default=False),
            PaymentMethod(payment_method_id="pm-3", label="Visa ••• 1111", is_default=False, declines=True),
        ],
        known_wifi_networks=[WiFiNetwork(**n) for n in known],
    )


def _default_cart() -> Cart:
    return Cart(cart_id="cart-001", customer_id="A1B2C3D4E5F6G7")


class MainModel(BaseModel):
    """Top-level model holding the complete smart-home shopping/setup state."""

    current_time: str = Field(default="2026-05-01T09:41:00Z", description="Simulated current time (ISO-8601)")
    customer: Customer = Field(default_factory=_default_customer, description="Amazon account holder")
    products: Dict[str, Product] = Field(default_factory=_default_products, description="Smart display catalogue keyed by ASIN")
    reviews: List[Review] = Field(default_factory=_default_reviews, description="Editorial and accessibility reviews")
    cart: Cart = Field(default_factory=_default_cart, description="Shopping cart")
    delivery_options: List[DeliveryOption] = Field(default_factory=_default_delivery_options, description="Delivery option templates")
    orders: List[Order] = Field(default_factory=list, description="Placed orders")
    setup_sessions: List[SetupSession] = Field(default_factory=list, description="On-device onboarding sessions")
    wifi_networks: List[WiFiNetwork] = Field(default_factory=_default_wifi_networks, description="Nearby Wi-Fi networks")
    order_sequence: int = Field(default=0, ge=0, description="Order id counter")
    cart_item_sequence: int = Field(default=0, ge=0, description="Cart line id counter")
    device_sequence: int = Field(default=0, ge=0, description="Device id counter")
    setup_sequence: int = Field(default=0, ge=0, description="Setup session id counter")
    shipment_sequence: int = Field(default=0, ge=0, description="Shipment id counter")


DATABASE_SCHEMA = [
    Address,
    PaymentMethod,
    ProductSpecs,
    Product,
    Review,
    CartItem,
    Cart,
    DeliveryOption,
    OrderItem,
    OrderDeliveryOption,
    Shipment,
    OrderStatusEvent,
    Order,
    WiFiNetwork,
    CaptionPreferences,
    AccessibilitySettings,
    Device,
    SetupSession,
    Customer,
    MainModel,
]

# ---------------------------------------------------------------------------
# Environment class
# ---------------------------------------------------------------------------


class SmartHomeShoppingSetup:
    """Amazon.com shopping for an Echo Show 8 + device setup and accessibility config."""

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = MainModel(**config)

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _parse_time(value: str) -> datetime:
        return datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ")

    @staticmethod
    def _format_time(dt: datetime) -> str:
        return dt.strftime("%Y-%m-%dT%H:%M:%SZ")

    @staticmethod
    def _format_date(dt: datetime) -> str:
        return dt.strftime("%Y-%m-%d")

    @staticmethod
    def _pretty_date(dt: datetime) -> str:
        return f"{dt.strftime('%a')}, {dt.strftime('%b')} {dt.day}"

    @staticmethod
    def _short_date(dt: datetime) -> str:
        return f"{dt.strftime('%b')} {dt.day}"

    def _now(self) -> datetime:
        return self._parse_time(self.config.current_time)

    def _find_device(self, device_id: str) -> Optional[Device]:
        for device in self.config.customer.devices:
            if device.device_id == device_id:
                return device
        return None

    def _find_session(self, device_id: str) -> Optional[SetupSession]:
        for session in self.config.setup_sessions:
            if session.device_id == device_id:
                return session
        return None

    def _next_order_id(self) -> str:
        seq = self.config.order_sequence
        self.config.order_sequence += 1
        return f"112-{3456789 + seq:07d}-{123456 + seq:07d}"

    def _next_cart_item_id(self) -> str:
        self.config.cart_item_sequence += 1
        return f"ci-{self.config.cart_item_sequence}"

    def _next_device_serial(self) -> str:
        seq = self.config.device_sequence
        self.config.device_sequence += 1
        return "G0908A0" + f"{1000000000 + seq:010d}"

    def _next_setup_id(self) -> str:
        self.config.setup_sequence += 1
        return f"setup-{self.config.setup_sequence}"

    @staticmethod
    def _carrier_for(speed: str) -> str:
        if speed == "standard":
            return "USPS"
        return "Amazon Logistics"

    @staticmethod
    def _tracking_for(carrier: str, seq: int) -> str:
        if carrier == "USPS":
            return f"9400{100000000000 + seq}"
        return f"TBA{100000000000 + seq}"

    def _recompute_subtotal(self) -> None:
        self.config.cart.subtotal = round(sum(i.line_total for i in self.config.cart.items), 2)

    def _cart_dict(self) -> dict:
        return {
            "cart_id": self.config.cart.cart_id,
            "items": [
                {
                    "cart_item_id": i.cart_item_id,
                    "asin": i.asin,
                    "quantity": i.quantity,
                    "unit_price": i.unit_price,
                    "line_total": i.line_total,
                    "is_prime_eligible": i.is_prime_eligible,
                }
                for i in self.config.cart.items
            ],
            "subtotal": self.config.cart.subtotal,
        }

    @staticmethod
    def _at_time(dt: datetime, hour: int, minute: int) -> datetime:
        return dt.replace(hour=hour, minute=minute, second=0, microsecond=0)

    def _schedule(self, order: Order) -> List[tuple]:
        """Return the (status, at) shipment schedule for an order."""
        placed = self._parse_time(order.placed_at)
        speed = order.delivery_option.speed
        if speed == "same_day":
            return [
                ("not_yet_shipped", placed + timedelta(minutes=3)),
                ("preparing_for_shipment", placed + timedelta(minutes=45)),
                ("shipped", placed + timedelta(minutes=90)),
                ("out_for_delivery", placed + timedelta(hours=4)),
                ("delivered", placed + timedelta(hours=6)),
            ]
        if speed == "next_day":
            return [
                ("not_yet_shipped", placed + timedelta(minutes=3)),
                ("preparing_for_shipment", placed + timedelta(hours=2)),
                ("shipped", placed + timedelta(hours=4)),
                ("out_for_delivery", self._at_time(placed + timedelta(days=1), 10, 0)),
                ("delivered", self._at_time(placed + timedelta(days=1), 14, 0)),
            ]
        if speed == "two_day":
            return [
                ("not_yet_shipped", placed + timedelta(minutes=3)),
                ("preparing_for_shipment", placed + timedelta(days=1)),
                ("shipped", placed + timedelta(days=1, hours=6)),
                ("out_for_delivery", self._at_time(placed + timedelta(days=3), 10, 0)),
                ("delivered", self._at_time(placed + timedelta(days=3), 14, 0)),
            ]
        if speed == "amazon_day":
            return [
                ("not_yet_shipped", placed + timedelta(minutes=3)),
                ("preparing_for_shipment", placed + timedelta(days=1)),
                ("shipped", placed + timedelta(days=1, hours=12)),
                ("out_for_delivery", self._at_time(placed + timedelta(days=3), 10, 0)),
                ("delivered", self._at_time(placed + timedelta(days=3), 14, 0)),
            ]
        return [
            ("not_yet_shipped", placed + timedelta(minutes=3)),
            ("preparing_for_shipment", placed + timedelta(days=1)),
            ("shipped", placed + timedelta(days=2, hours=12)),
            ("out_for_delivery", self._at_time(placed + timedelta(days=9), 10, 0)),
            ("delivered", self._at_time(placed + timedelta(days=9), 14, 0)),
        ]

    def _issue_shipment(self, order: Order) -> None:
        carrier = self._carrier_for(order.delivery_option.speed)
        self.config.shipment_sequence += 1
        seq = self.config.shipment_sequence
        order.shipments.append(
            Shipment(
                shipment_id=f"ship-{seq}",
                carrier=carrier,
                tracking_number=self._tracking_for(carrier, seq),
            )
        )

    def _refresh_order(self, order: Order) -> None:
        """Advance one order to the status implied by current_time (deterministic)."""
        now = self._now()
        schedule = self._schedule(order)
        recorded = {ev.status for ev in order.status_history}
        new_status = order.status
        for status, at in schedule:
            if now >= at:
                new_status = status
        order.status = new_status
        for status, at in schedule:
            if status in recorded or at > now:
                continue
            event = OrderStatusEvent(status=status, at=self._format_time(at))
            if status == "shipped":
                if not order.shipments:
                    self._issue_shipment(order)
                shipment = order.shipments[0]
                event.carrier = shipment.carrier
                event.tracking_number = shipment.tracking_number
                shipment.shipped_at = event.at
            order.status_history.append(event)
            recorded.add(status)
        if order.shipments:
            delivered_ev = next((ev for ev in order.status_history if ev.status == "delivered"), None)
            if delivered_ev is not None:
                order.shipments[0].delivered_at = delivered_ev.at

    def _refresh_all_orders(self) -> None:
        for order in self.config.orders:
            self._refresh_order(order)

    @staticmethod
    def _status_event_dict(ev: OrderStatusEvent) -> dict:
        d = {"status": ev.status, "at": ev.at}
        if ev.tracking_number:
            d["tracking_number"] = ev.tracking_number
            d["carrier"] = ev.carrier
        return d

    @staticmethod
    def _otp_for(customer_id: str) -> str:
        total = sum(ord(c) for c in customer_id)
        return str(100000 + (total % 900000))

    def _delivery_option_snapshot(self, subtotal: float, address: Address, is_prime: bool, now: datetime) -> List[dict]:
        """Compute price/date/message/eligible for every delivery option."""
        results: List[dict] = []
        same_day_zip = address.postal_code in SAME_DAY_ZIPS
        cutoff = now.replace(hour=13, minute=0, second=0, microsecond=0)
        for opt in self.config.delivery_options:
            entry = {
                "delivery_option_id": opt.delivery_option_id,
                "name": opt.name,
                "speed": opt.speed,
                "price": 0.0,
                "delivery_date": "",
                "message": "",
                "requires_prime": opt.requires_prime,
                "eligible": True,
            }
            speed = opt.speed
            if speed == "same_day":
                if not is_prime or not same_day_zip:
                    entry["eligible"] = False
                else:
                    before_cutoff = now < cutoff
                    free = before_cutoff and subtotal >= 25
                    entry["price"] = 0.0 if free else 2.99
                    entry["delivery_date"] = f"Today, {self._short_date(now)}"
                    if free:
                        remaining = cutoff - now
                        h = int(remaining.total_seconds() // 3600)
                        m = int((remaining.total_seconds() % 3600) // 60)
                        entry["message"] = f"FREE Same-Day Delivery on orders over $25. Order within {h} hr {m} min."
                    elif subtotal < 25:
                        entry["message"] = "Same-Day Delivery for $2.99. Free Same-Day Delivery on orders over $25."
                    else:
                        entry["message"] = "Same-Day Delivery for $2.99. Order by 1:00 PM for free Same-Day Delivery on orders over $25."
            elif speed == "next_day":
                if not is_prime:
                    entry["eligible"] = False
                else:
                    entry["price"] = 0.0
                    entry["delivery_date"] = f"Tomorrow, {self._short_date(now + timedelta(days=1))}"
                    entry["message"] = "FREE delivery Tomorrow"
            elif speed == "two_day":
                if not is_prime:
                    entry["eligible"] = False
                else:
                    entry["price"] = 0.0
                    entry["delivery_date"] = self._pretty_date(now + timedelta(days=3))
                    entry["message"] = "FREE Two-Day Delivery"
            elif speed == "amazon_day":
                if not is_prime:
                    entry["eligible"] = False
                else:
                    entry["price"] = 0.0
                    entry["delivery_date"] = self._pretty_date(now + timedelta(days=3))
                    entry["message"] = "FREE delivery on your Amazon Day"
            else:  # standard
                entry["price"] = 0.0 if subtotal >= 35 else 5.99
                d1 = self._short_date(now + timedelta(days=9))
                d2 = self._short_date(now + timedelta(days=12))
                entry["delivery_date"] = self._pretty_date(now + timedelta(days=9))
                if entry["price"] == 0:
                    entry["message"] = f"FREE delivery {d1} – {d2}"
                else:
                    entry["message"] = f"Standard shipping ${entry['price']:.2f}. Free Standard shipping on orders over $35."
            results.append(entry)
        return results

    def _estimated_delivery_date(self, now: datetime, speed: str) -> str:
        if speed == "same_day":
            return self._format_date(now)
        if speed == "next_day":
            return self._format_date(now + timedelta(days=1))
        if speed in ("two_day", "amazon_day"):
            return self._format_date(now + timedelta(days=3))
        return self._format_date(now + timedelta(days=9))

    def _delivery_promise(self, order: Order) -> str:
        speed = order.delivery_option.speed
        if speed == "same_day":
            return "FREE Same-Day Delivery — arriving today"
        if speed == "next_day":
            return "FREE delivery Tomorrow"
        if speed == "two_day":
            return "FREE Two-Day Delivery"
        if speed == "amazon_day":
            return "FREE delivery on your Amazon Day"
        placed = self._parse_time(order.placed_at)
        return f"FREE delivery {self._short_date(placed + timedelta(days=9))} – {self._short_date(placed + timedelta(days=12))}"

    @staticmethod
    def _step_message(step: str) -> str:
        messages = {
            "welcome": "Welcome. Plug in your device to begin.",
            "plug_in": "Plug in your device.",
            "select_language": "Select your language on the screen.",
            "connect_wifi": "Choose a Wi-Fi network to connect your device.",
            "wifi_entered": "Enter the Wi-Fi password.",
            "sign_in_account": "Log in to your Amazon account.",
            "verify_otp": "Enter the verification code sent to your mobile phone.",
            "agree_terms": "Review and agree to the terms.",
            "time_zone": "Select your time zone.",
            "confirm_address": "Confirm your shipping address.",
            "name_device": "Name your device.",
            "select_room": "Choose a room for your device.",
            "software_update": "Updating this device…",
            "ready": "This device is ready.",
        }
        return messages.get(step, "Follow the on-screen instructions.")

    # ------------------------------------------------------------------
    # Shopping phase tools
    # ------------------------------------------------------------------

    @tool
    def search_products(self, query: str, max_results: int = 10) -> dict:
        """Search the smart-display catalogue and return Amazon-style result cards.

        Args:
            query: Free-text search matched against title, brand, and features.
            max_results: Maximum number of result cards to return.

        Returns:
            Dictionary with matching_product_count, organic_results, and refinements.
        """
        q = (query or "").strip().lower()
        matches = []
        for product in self.config.products.values():
            haystack = " ".join([product.title, product.brand, " ".join(product.features)]).lower()
            if q and q not in haystack:
                continue
            matches.append(product)
        matches.sort(key=lambda p: (p.review_count, p.rating if p.rating is not None else 0.0), reverse=True)
        if not matches:
            return {"error": {"code": "NoResults", "message": "No products matched your search."}}
        now = self._now()
        std_dt = now + timedelta(days=6)
        fast_dt = now + timedelta(days=1)
        std_text = f"FREE delivery {self._pretty_date(std_dt)}"
        fast_text = f"Or fastest delivery Tomorrow, {self._short_date(fast_dt)}"
        organic = []
        for idx, p in enumerate(matches[:max_results], start=1):
            organic.append(
                {
                    "position": idx,
                    "asin": p.asin,
                    "title": p.title,
                    "brand": p.brand,
                    "rating": p.rating,
                    "reviews": p.review_count,
                    "price": f"${p.price:.2f}",
                    "extracted_price": p.price,
                    "is_prime": p.is_prime_eligible,
                    "fulfillment": {
                        "standard_delivery": {"text": std_text, "type": "FREE delivery", "date": self._pretty_date(std_dt)},
                        "fastest_delivery": {"text": fast_text, "type": "Or fastest delivery", "date": f"Tomorrow, {self._short_date(fast_dt)}"},
                    },
                    "thumbnail": p.thumbnail,
                }
            )
        return {
            "matching_product_count": len(matches),
            "organic_results": organic,
            "refinements": {
                "delivery_day": [{"displayName": "Get It Today"}, {"displayName": "Get It Tomorrow"}],
                "prime_eligible": all(p.is_prime_eligible for p in matches),
            },
        }

    @tool
    def get_product(self, asin: str) -> dict:
        """Return PA-API GetItems-style detail for one ASIN.

        Args:
            asin: 10-character Amazon Standard Identification Number.

        Returns:
            PA-API shaped response with Errors and ItemResults.
        """
        product = self.config.products.get(asin)
        if product is None:
            return {"Errors": [{"Code": "ProductNotFound", "Message": "The product with the given ASIN was not found."}]}
        if product.availability != "in_stock":
            return {"Errors": [{"Code": "ItemNotAccessible", "Message": "The item is not currently accessible. It may be unavailable."}]}
        item = {
            "ASIN": product.asin,
            "DetailPageURL": product.detail_page_url or f"https://www.amazon.com/dp/{product.asin}",
            "Images": {
                "Primary": {
                    "Large": {
                        "Height": 500,
                        "URL": product.image_url or f"https://m.media-amazon.com/images/I/{product.asin}._AC_SL500_.jpg",
                        "Width": 500,
                    }
                }
            },
            "ItemInfo": {
                "Title": {"DisplayValue": product.title, "Locale": "en_US"},
                "Features": {"DisplayValues": list(product.features)},
            },
            "Offers": {
                "Summaries": [
                    {
                        "Condition": {"Value": "New"},
                        "LowestPrice": {"Amount": product.price, "Currency": "USD", "DisplayAmount": f"${product.price:.2f}"},
                    }
                ]
            },
            "specs": product.specs.model_dump(),
            "colors": list(product.colors),
            "availability": product.availability,
            "rating": product.rating,
            "review_count": product.review_count,
            "brand": product.brand,
            "list_price": product.list_price,
        }
        return {"Errors": [], "ItemResults": {"Items": [item]}}

    @tool
    def compare_products(self, asins: List[str]) -> dict:
        """Build the product-page Compare view for up to three smart displays.

        Args:
            asins: List of 1-3 ASINs to compare.

        Returns:
            Dictionary with an aligned products array.
        """
        if asins is None or len(asins) > 3:
            return {"error": {"code": "TooManyItems", "message": "You can compare up to 3 products at a time."}}
        products = []
        seen = []
        for asin in asins:
            if asin in seen:
                continue
            seen.append(asin)
            p = self.config.products.get(asin)
            if p is None:
                continue
            s = p.specs
            products.append(
                {
                    "asin": p.asin,
                    "title": p.title,
                    "price": p.price,
                    "rating": p.rating,
                    "specs": {
                        "display_size": s.display_size,
                        "resolution": s.resolution,
                        "camera_mp": s.camera_mp,
                        "audio": s.audio,
                        "hub_support": list(s.hub_support),
                        "connectivity": list(s.connectivity),
                        "dimensions": s.dimensions,
                    },
                }
            )
        return {"products": products}

    @tool
    def get_reviews(self, asin: str, review_type: str = "accessibility", max_results: int = 5) -> dict:
        """Return shipped reviews for a product filtered by review type.

        Args:
            asin: Product ASIN to fetch reviews for.
            review_type: professional, accessibility, or all.
            max_results: Maximum number of reviews to return.

        Returns:
            Dictionary with review_count and reviews.
        """
        type_map = {
            "professional": {"professional"},
            "accessibility": {"accessibility_org", "blogger", "video"},
            "all": {"professional", "accessibility_org", "blogger", "video"},
        }
        types = type_map.get(review_type, type_map["accessibility"])
        reviews = [r for r in self.config.reviews if r.product_asin == asin and r.source_type in types]
        reviews.sort(key=lambda r: (r.published_at, r.review_id), reverse=True)
        if not reviews:
            return {"error": {"code": "NoReviews", "message": "No reviews found for this product with the requested type."}}
        out = reviews[:max_results]
        return {
            "review_count": len(out),
            "reviews": [
                {
                    "review_id": r.review_id,
                    "product_asin": r.product_asin,
                    "source": r.source,
                    "source_type": r.source_type,
                    "author": r.author,
                    "title": r.title,
                    "url": r.url,
                    "rating": r.rating,
                    "verdict": r.verdict,
                    "accessibility_highlights": list(r.accessibility_highlights),
                    "excerpt": r.excerpt,
                    "published_at": r.published_at,
                }
                for r in out
            ],
        }

    @tool
    def add_to_cart(self, asin: str, quantity: int = 1) -> dict:
        """Add an in-stock product to the cart and return the updated Cart.

        Args:
            asin: Product ASIN to add.
            quantity: Number of units to add (1..max_order_qty).

        Returns:
            Dictionary with cart_id, items, and subtotal.
        """
        product = self.config.products.get(asin)
        if product is None:
            return {"error": {"code": "ProductNotFound", "message": "The product was not found."}}
        if product.availability != "in_stock":
            return {"error": {"code": "CurrentlyUnavailable", "message": "Currently unavailable. We don't know when or if this item will be back in stock."}}
        if quantity < 1 or quantity > product.max_order_qty:
            return {"error": {"code": "QuantityExceeded", "message": "Quantity exceeds the maximum order quantity."}}
        for item in self.config.cart.items:
            if item.asin == asin:
                new_qty = item.quantity + quantity
                if new_qty > product.max_order_qty:
                    return {"error": {"code": "QuantityExceeded", "message": "Quantity exceeds the maximum order quantity."}}
                item.quantity = new_qty
                item.line_total = round(item.unit_price * new_qty, 2)
                self._recompute_subtotal()
                return self._cart_dict()
        item = CartItem(
            cart_item_id=self._next_cart_item_id(),
            asin=asin,
            quantity=quantity,
            unit_price=product.price,
            line_total=round(product.price * quantity, 2),
            is_prime_eligible=product.is_prime_eligible,
        )
        self.config.cart.items.append(item)
        self._recompute_subtotal()
        return self._cart_dict()

    @tool
    def view_cart(self) -> dict:
        """Return the current cart with items and computed subtotal.

        Returns:
            Dictionary with cart_id, items, and subtotal.
        """
        if not self.config.cart.items:
            return {"error": {"code": "EmptyCart", "message": "Your cart is empty."}}
        return self._cart_dict()

    @tool
    def update_cart_item(self, cart_item_id: str, quantity: int) -> dict:
        """Update the quantity of a cart line; quantity 0 removes the line.

        Args:
            cart_item_id: Identifier of the cart line to change.
            quantity: New quantity (0 removes the line).

        Returns:
            Dictionary with the updated cart.
        """
        item = next((i for i in self.config.cart.items if i.cart_item_id == cart_item_id), None)
        if item is None:
            return {"error": {"code": "CartItemNotFound", "message": "The cart item was not found."}}
        product = self.config.products.get(item.asin)
        max_qty = product.max_order_qty if product else 99
        if quantity < 0 or quantity > max_qty:
            return {"error": {"code": "QuantityExceeded", "message": "Quantity exceeds the maximum order quantity."}}
        if quantity == 0:
            self.config.cart.items = [i for i in self.config.cart.items if i.cart_item_id != cart_item_id]
        else:
            item.quantity = quantity
            item.line_total = round(item.unit_price * quantity, 2)
        self._recompute_subtotal()
        return self._cart_dict()

    @tool
    def get_delivery_options(self, cart_id: str, address_id: str) -> dict:
        """Compute the eligible delivery choices for the cart to an address.

        Args:
            cart_id: Cart to ship.
            address_id: Shipping address id; its ZIP drives eligible options.

        Returns:
            Dictionary with delivery_options.
        """
        if self.config.cart.cart_id != cart_id or not self.config.cart.items:
            return {"error": {"code": "CartEmpty", "message": "Your cart is empty."}}
        address = next((a for a in self.config.customer.addresses if a.address_id == address_id), None)
        if address is None:
            return {"error": {"code": "AddressRequired", "message": "A valid shipping address is required."}}
        options = self._delivery_option_snapshot(self.config.cart.subtotal, address, self.config.customer.is_prime, self._now())
        return {"delivery_options": options}

    @tool
    def place_order(self, cart_id: str, address_id: str, payment_method_id: str, delivery_option_id: str) -> dict:
        """Check out the cart, create a pending order, and return confirmation.

        Args:
            cart_id: Cart to check out.
            address_id: Shipping address id for the order.
            payment_method_id: Payment method id to charge.
            delivery_option_id: Selected delivery option id, e.g. SD.

        Returns:
            Order confirmation with totals and delivery promise.
        """
        if self.config.cart.cart_id != cart_id or not self.config.cart.items:
            return {"error": {"code": "CartEmpty", "message": "Your cart is empty."}}
        address = next((a for a in self.config.customer.addresses if a.address_id == address_id), None)
        if address is None:
            return {"error": {"code": "AddressRequired", "message": "A valid shipping address is required."}}
        payment = next((p for p in self.config.customer.payment_methods if p.payment_method_id == payment_method_id), None)
        if payment is None:
            return {"error": {"code": "PaymentMethodNotFound", "message": "The payment method was not found."}}
        template = next((o for o in self.config.delivery_options if o.delivery_option_id == delivery_option_id), None)
        if template is None:
            return {"error": {"code": "DeliveryOptionChanged", "message": "The delivery option you selected is no longer available. Please choose again."}}
        if template.requires_prime and not self.config.customer.is_prime:
            return {"error": {"code": "PrimeRequired", "message": "This delivery option requires an Amazon Prime membership."}}
        now = self._now()
        options = self._delivery_option_snapshot(self.config.cart.subtotal, address, self.config.customer.is_prime, now)
        chosen = next((o for o in options if o["delivery_option_id"] == delivery_option_id), None)
        if chosen is None or not chosen["eligible"]:
            return {"error": {"code": "DeliveryOptionChanged", "message": "The delivery option you selected is no longer available. Please choose again."}}
        if payment.declines:
            return {"error": {"code": "PaymentDeclined", "message": "Your payment method was declined. Please use a different card."}}

        subtotal = round(self.config.cart.subtotal, 2)
        shipping = round(chosen["price"], 2)
        tax = round(subtotal * TAX_RATE, 2)
        total = round(subtotal + shipping + tax, 2)
        placed = self._format_time(now)
        est = self._estimated_delivery_date(now, chosen["speed"])
        order_items = [
            OrderItem(
                asin=item.asin,
                title=(self.config.products[item.asin].title if item.asin in self.config.products else item.asin),
                quantity=item.quantity,
                unit_price=item.unit_price,
                line_total=item.line_total,
            )
            for item in self.config.cart.items
        ]
        order = Order(
            order_id=self._next_order_id(),
            customer_id=self.config.customer.customer_id,
            items=order_items,
            delivery_option=OrderDeliveryOption(
                delivery_option_id=chosen["delivery_option_id"],
                name=chosen["name"],
                speed=chosen["speed"],
                delivery_date=est,
                price=shipping,
            ),
            shipping_address=address,
            payment_method=payment.label,
            status="pending",
            subtotal=subtotal,
            shipping=shipping,
            tax=tax,
            total=total,
            placed_at=placed,
            estimated_delivery_date=est,
            status_history=[OrderStatusEvent(status="pending", at=placed)],
        )
        self.config.orders.append(order)
        self.config.cart.items = []
        self.config.cart.subtotal = 0.0
        return {
            "order_id": order.order_id,
            "status": order.status,
            "placed_at": placed,
            "items": [
                {"asin": oi.asin, "title": oi.title, "quantity": oi.quantity, "unit_price": oi.unit_price, "line_total": oi.line_total}
                for oi in order_items
            ],
            "delivery_option": {"name": order.delivery_option.name, "delivery_date": est},
            "shipping_address": {
                "name": address.name,
                "line1": address.line1,
                "city": address.city,
                "state": address.state,
                "postal_code": address.postal_code,
            },
            "payment_method": payment.label,
            "totals": {"subtotal": subtotal, "shipping": shipping, "tax": tax, "total": total},
            "delivery_promise": self._delivery_promise(order),
        }

    @tool
    def get_order(self, order_id: str) -> dict:
        """Return an order with current status, history, shipments, and estimate.

        Args:
            order_id: Order number to fetch.

        Returns:
            Dictionary with order status, status_history, shipments, and totals.
        """
        order = next((o for o in self.config.orders if o.order_id == order_id), None)
        if order is None:
            return {"error": {"code": "OrderNotFound", "message": "The order was not found."}}
        self._refresh_order(order)
        return {
            "order_id": order.order_id,
            "status": order.status,
            "status_history": [self._status_event_dict(ev) for ev in order.status_history],
            "shipments": [
                {
                    "shipment_id": s.shipment_id,
                    "carrier": s.carrier,
                    "tracking_number": s.tracking_number,
                    "shipped_at": s.shipped_at,
                    "delivered_at": s.delivered_at,
                }
                for s in order.shipments
            ],
            "estimated_delivery_date": order.estimated_delivery_date,
            "delivery_promise": self._delivery_promise(order),
            "totals": {"subtotal": order.subtotal, "shipping": order.shipping, "tax": order.tax, "total": order.total},
            "items": [
                {"asin": oi.asin, "title": oi.title, "quantity": oi.quantity, "unit_price": oi.unit_price, "line_total": oi.line_total}
                for oi in order.items
            ],
        }

    @tool
    def list_orders(self) -> dict:
        """Return the customer's orders with current status and total.

        Returns:
            Dictionary with an orders list.
        """
        self._refresh_all_orders()
        orders = sorted(self.config.orders, key=lambda o: o.placed_at, reverse=True)
        return {
            "orders": [
                {"order_id": o.order_id, "status": o.status, "placed_at": o.placed_at, "total": o.total}
                for o in orders
            ]
        }

    @tool
    def advance_time(self, days: int = 0, hours: int = 0, minutes: int = 0) -> dict:
        """Advance the simulated clock and progress orders through shipment.

        Args:
            days: Number of days to advance.
            hours: Number of hours to advance.
            minutes: Number of minutes to advance.

        Returns:
            Dictionary with the new current_time and order statuses.
        """
        delta = timedelta(days=days, hours=hours, minutes=minutes)
        new_time = self._now() + delta
        self.config.current_time = self._format_time(new_time)
        self._refresh_all_orders()
        return {
            "current_time": self.config.current_time,
            "orders": [{"order_id": o.order_id, "status": o.status} for o in self.config.orders],
        }

    # ------------------------------------------------------------------
    # Setup phase tools
    # ------------------------------------------------------------------

    @tool
    def open_package(self, order_id: str) -> dict:
        """Unbox a delivered order and register the Echo Show 8 as a Device.

        Args:
            order_id: Delivered order whose package to open.

        Returns:
            Dictionary with box_contents and the registered device.
        """
        order = next((o for o in self.config.orders if o.order_id == order_id), None)
        if order is None:
            return {"error": {"code": "OrderNotFound", "message": "The order was not found."}}
        self._refresh_order(order)
        if order.status != "delivered":
            return {"error": {"code": "NotYetDelivered", "message": "The package has not been delivered yet."}}
        if order.package_opened:
            return {"error": {"code": "AlreadyOpened", "message": "This package has already been opened."}}
        asin = next((oi.asin for oi in order.items if oi.asin == "B0BLRZTX7Q"), order.items[0].asin)
        serial = self._next_device_serial()
        device = Device(
            device_id=serial,
            product_asin=asin,
            serial_number=serial,
            setup_status="new_in_box",
            registered_account=order.customer_id,
        )
        self.config.customer.devices.append(device)
        order.package_opened = True
        return {
            "order_id": order.order_id,
            "box_contents": [
                "Echo Show 8 (3rd generation) device",
                "Amazon Echo Power Adapter 30W",
                "Quick Start Guide",
            ],
            "device": {
                "device_id": device.device_id,
                "product_asin": device.product_asin,
                "serial_number": device.serial_number,
                "setup_status": device.setup_status,
            },
        }

    @tool
    def plug_in_device(self, device_id: str) -> dict:
        """Power on the unboxed device and begin the on-screen onboarding flow.

        Args:
            device_id: Echo device to power on.

        Returns:
            Dictionary with the current setup step.
        """
        device = self._find_device(device_id)
        if device is None:
            return {"error": {"code": "DeviceNotFound", "message": "The device was not found."}}
        if device.setup_status == "new_in_box":
            session = SetupSession(
                setup_id=self._next_setup_id(),
                device_id=device_id,
                current_step="select_language",
                language="English (United States)",
            )
            self.config.setup_sessions.append(session)
            device.setup_status = "powered_on"
        session = self._find_session(device_id)
        if session is None:
            return {"error": {"code": "RequiresPackageOpened", "message": "Open the package before plugging in the device."}}
        return {"device_id": device_id, "step": session.current_step, "message": self._step_message(session.current_step)}

    @tool
    def scan_wifi_networks(self, device_id: str) -> dict:
        """Return the nearby Wi-Fi networks the Echo can see.

        Args:
            device_id: Echo device to scan from.

        Returns:
            Dictionary with networks.
        """
        device = self._find_device(device_id)
        if device is None:
            return {"error": {"code": "DeviceNotFound", "message": "The device was not found."}}
        if device.setup_status == "new_in_box":
            return {"error": {"code": "DeviceOffline", "message": "The device is offline and cannot scan for networks."}}
        networks = [
            {
                "ssid": n.ssid,
                "band": n.band,
                "security": n.security,
                "signal_strength": n.signal_strength,
                "is_known": n.is_known,
                **({"saved_password": n.password} if n.is_known else {}),
            }
            for n in self.config.wifi_networks
        ]
        return {"networks": networks}

    @tool
    def connect_wifi(self, device_id: str, ssid: str, password: str) -> dict:
        """Connect the device to a named Wi-Fi network.

        Args:
            device_id: Echo device to connect.
            ssid: Network name to join.
            password: Wi-Fi password for the network.

        Returns:
            Dictionary with the connection result and next setup step.
        """
        device = self._find_device(device_id)
        if device is None:
            return {"error": {"code": "DeviceNotFound", "message": "The device was not found."}}
        if device.setup_status == "new_in_box":
            return {"error": {"code": "DeviceOffline", "message": "The device is offline and cannot connect to Wi-Fi."}}
        low = (ssid or "").lower()
        if "adhoc" in low or low in {"p2p", "direct", "pc-to-pc"}:
            return {"error": {"code": "AdHocNetwork", "message": "Echo devices cannot join ad-hoc or peer-to-peer networks."}}
        network = next((n for n in self.config.wifi_networks if n.ssid == ssid), None)
        if network is None:
            return {"error": {"code": "OutOfRange", "message": "The Wi-Fi network is not in range of the device."}}
        session = self._find_session(device_id)
        if session is None:
            session = SetupSession(setup_id=self._next_setup_id(), device_id=device_id, current_step="connect_wifi")
            self.config.setup_sessions.append(session)
        if network.security != "Open" and password != network.password:
            session.wifi_password_attempts += 1
            if session.wifi_password_attempts >= 3:
                session.wifi_password_attempts = 0
                session.current_step = "connect_wifi"
            return {"error": {"code": "IncorrectPassword", "message": "Wi-Fi password is incorrect. Please try again."}}
        device.wifi_network = WiFiNetwork(**network.model_dump())
        device.setup_status = "wifi_connected"
        session.wifi_password_attempts = 0
        session.current_step = "sign_in_account"
        return {
            "step": "connect_wifi",
            "ssid": network.ssid,
            "band": network.band,
            "security": network.security,
            "result": "connected",
            "next_step": "sign_in_account",
            "message": "Your Echo Show 8 is online and ready to use. Now log in to your Amazon account.",
        }

    @tool
    def sign_in_alexa(self, device_id: str, email: str, password: str) -> dict:
        """Sign the device into the Amazon account.

        Args:
            device_id: Echo device to sign in on.
            email: Amazon account email.
            password: Amazon account password.

        Returns:
            Dictionary with the sign-in result and next setup step.
        """
        device = self._find_device(device_id)
        if device is None:
            return {"error": {"code": "DeviceNotFound", "message": "The device was not found."}}
        if device.setup_status in ("new_in_box", "unpacked", "powered_on"):
            return {"error": {"code": "WiFiRequired", "message": "Connect the device to Wi-Fi before signing in."}}
        if email != self.config.customer.email or password != self.config.customer.password:
            return {"error": {"code": "InvalidCredentials", "message": "The email or password is incorrect."}}
        session = self._find_session(device_id)
        if session is None:
            session = SetupSession(setup_id=self._next_setup_id(), device_id=device_id, current_step="sign_in_account")
            self.config.setup_sessions.append(session)
        device.setup_status = "account_linked"
        if self.config.customer.requires_otp:
            session.otp_required = True
            session.expected_otp = self._otp_for(self.config.customer.customer_id)
            session.current_step = "verify_otp"
            return {
                "device_id": device_id,
                "step": "sign_in_account",
                "result": "success",
                "otp_required": True,
                "next_step": "verify_otp",
                "message": "Enter the verification code sent to your mobile phone.",
                "verification_code": session.expected_otp,
            }
        session.otp_required = False
        session.current_step = "agree_terms"
        return {
            "device_id": device_id,
            "step": "sign_in_account",
            "result": "success",
            "otp_required": False,
            "next_step": "agree_terms",
            "message": "Account linked. Review and agree to the terms.",
        }

    @tool
    def verify_otp(self, device_id: str, code: str) -> dict:
        """Complete the two-factor authentication step.

        Args:
            device_id: Echo device awaiting the code.
            code: One-time verification code sent to the account phone.

        Returns:
            Dictionary with the verification result and next setup step.
        """
        device = self._find_device(device_id)
        if device is None:
            return {"error": {"code": "DeviceNotFound", "message": "The device was not found."}}
        session = self._find_session(device_id)
        if session is None or not session.otp_required:
            return {"error": {"code": "InvalidOtp", "message": "No verification code is pending."}}
        if code != session.expected_otp:
            return {"error": {"code": "InvalidOtp", "message": "The code you entered is incorrect."}}
        session.otp_required = False
        session.current_step = "agree_terms"
        return {"device_id": device_id, "step": "verify_otp", "result": "verified", "next_step": "agree_terms"}

    @tool
    def complete_setup(self, device_id: str, name: str, room: str, time_zone: str, address: str) -> dict:
        """Finish onboarding: terms, time zone, address, name, room, software update.

        Args:
            device_id: Echo device finishing setup.
            name: Device name chosen during onboarding.
            room: Room the device is in.
            time_zone: Time zone selected for the device.
            address: Address confirmed during onboarding.

        Returns:
            Dictionary with the ready device details.
        """
        device = self._find_device(device_id)
        if device is None:
            return {"error": {"code": "DeviceNotFound", "message": "The device was not found."}}
        if device.setup_status == "ready":
            return {
                "device_id": device_id,
                "setup_status": "ready",
                "online": True,
                "software_version": device.software_version,
                "name": device.name,
                "room": device.room,
                "message": "This device is ready.",
            }
        if name.strip().lower() in ("fail", "software update failed"):
            return {"error": {"code": "SoftwareUpdateFailed", "message": "The software update failed. The device is not ready."}}
        session = self._find_session(device_id)
        blocked_steps = ("welcome", "plug_in", "select_language", "connect_wifi", "wifi_entered", "sign_in_account", "verify_otp")
        if session is None or session.current_step in blocked_steps or device.setup_status != "account_linked":
            return {"error": {"code": "SetupIncomplete", "message": "Complete account sign-in before finishing device setup."}}
        device.name = name
        device.room = room
        device.software_version = "6.5.7.3"
        device.setup_status = "ready"
        device.online = True
        session.current_step = "ready"
        session.completed_at = self.config.current_time
        return {
            "device_id": device_id,
            "setup_status": "ready",
            "online": True,
            "software_version": device.software_version,
            "name": name,
            "room": room,
            "message": "This device is ready.",
        }

    @tool
    def get_device_status(self, device_id: str) -> dict:
        """Return the device's online flag, Wi-Fi network, software, and setup status.

        Args:
            device_id: Echo device to inspect.

        Returns:
            Dictionary with device status fields.
        """
        device = self._find_device(device_id)
        if device is None:
            return {"error": {"code": "DeviceNotFound", "message": "The device was not found."}}
        wifi = None
        if device.wifi_network is not None:
            n = device.wifi_network
            wifi = {"ssid": n.ssid, "band": n.band, "security": n.security, "signal_strength": n.signal_strength, "is_known": n.is_known}
        return {
            "device_id": device_id,
            "online": device.online,
            "wifi_network": wifi,
            "software_version": device.software_version,
            "setup_status": device.setup_status,
        }

    @tool
    def set_accessibility_setting(self, device_id: str, setting: str, value: Union[bool, int, str, dict]) -> dict:
        """Change one accessibility setting on a ready device.

        Args:
            device_id: Echo device to configure.
            setting: voiceview, screen_magnifier, color_inversion, color_correction,
                captions, closed_captioning, alexa_captions, call_captioning,
                real_time_text, caption_preferences, or preferred_speaking_rate.
            value: Boolean for toggles, int for preferred_speaking_rate,
                string for color_correction, dict for caption_preferences.

        Returns:
            Dictionary with the confirmation and menu path.
        """
        device = self._find_device(device_id)
        if device is None:
            return {"error": {"code": "DeviceNotFound", "message": "The device was not found."}}
        if device.setup_status != "ready":
            return {"error": {"code": "DeviceNotReady", "message": "Accessibility settings are only available after device setup is complete."}}
        acc = device.accessibility
        key = setting

        if key == "voiceview":
            if not isinstance(value, bool):
                return {"error": {"code": "SettingUnavailable", "message": "The setting requires a boolean value."}}
            acc.voiceview = value
            if value:
                acc.screen_magnifier = False
            return {
                "device_id": device_id,
                "setting": "voiceview",
                "value": value,
                "confirmation": ("VoiceView on. VoiceView reads items on the screen aloud." if value else "VoiceView off."),
                "menu_path": "Settings > Accessibility > Vision > VoiceView",
            }

        if key == "screen_magnifier":
            if not isinstance(value, bool):
                return {"error": {"code": "SettingUnavailable", "message": "The setting requires a boolean value."}}
            acc.screen_magnifier = value
            if value:
                acc.voiceview = False
            return {
                "device_id": device_id,
                "setting": "screen_magnifier",
                "value": value,
                "confirmation": (
                    "Screen Magnifier on. Triple-tap the screen to zoom; use two fingers to move around and pinch to zoom."
                    if value
                    else "Screen Magnifier off."
                ),
                "menu_path": "Settings > Accessibility > Vision > Screen Magnifier",
            }

        if key == "color_inversion":
            if not isinstance(value, bool):
                return {"error": {"code": "SettingUnavailable", "message": "The setting requires a boolean value."}}
            acc.color_inversion = value
            return {
                "device_id": device_id,
                "setting": "color_inversion",
                "value": value,
                "confirmation": ("Color Inversion on. Color values are exchanged on the screen." if value else "Color Inversion off."),
                "menu_path": "Settings > Accessibility > Vision > Color Inversion",
            }

        if key == "color_correction":
            if not isinstance(value, str) or value not in ("off", "deuteranomaly", "protanomaly", "tritanomaly"):
                return {"error": {"code": "SettingUnavailable", "message": "Color Correction must be off, deuteranomaly, protanomaly, or tritanomaly."}}
            acc.color_correction = value
            return {
                "device_id": device_id,
                "setting": "color_correction",
                "value": value,
                "confirmation": f"Color Correction set to {value}.",
                "menu_path": "Settings > Accessibility > Vision > Color Correction",
            }

        if key == "captions":
            if not isinstance(value, bool):
                return {"error": {"code": "SettingUnavailable", "message": "The setting requires a boolean value."}}
            acc.closed_captioning = value
            acc.alexa_captions = value
            acc.call_captioning = value
            return {
                "device_id": device_id,
                "setting": "captions",
                "value": value,
                "confirmation": (
                    "Consolidated captions on. Closed Captioning, Alexa Captions, and Call Captioning are now enabled across all your supported Echo Show devices."
                    if value
                    else "Consolidated captions off. Closed Captioning, Alexa Captions, and Call Captioning are now off."
                ),
                "menu_path": "Settings > Accessibility > Hearing > Captions",
            }

        if key == "closed_captioning":
            if not isinstance(value, bool):
                return {"error": {"code": "SettingUnavailable", "message": "The setting requires a boolean value."}}
            acc.closed_captioning = value
            return {
                "device_id": device_id,
                "setting": "closed_captioning",
                "value": value,
                "confirmation": (
                    "Closed Captioning on. Closed Captioning converts the audio content of a video broadcast into text."
                    if value
                    else "Closed Captioning off."
                ),
                "menu_path": "Settings > Accessibility > Hearing > Closed Captioning",
            }

        if key == "alexa_captions":
            if not isinstance(value, bool):
                return {"error": {"code": "SettingUnavailable", "message": "The setting requires a boolean value."}}
            acc.alexa_captions = value
            response = {
                "device_id": device_id,
                "setting": "alexa_captions",
                "value": value,
                "confirmation": (
                    "Alexa Captions on. Captions for Alexa's responses will appear on supported Echo devices."
                    if value
                    else "Alexa Captions off."
                ),
                "menu_path": "Settings > Accessibility > Hearing > Alexa Captions",
            }
            if value and acc.closed_captioning:
                response["note"] = "If Closed Captioning is also on, only Closed Captioning appears when watching videos."
            return response

        if key == "call_captioning":
            if not isinstance(value, bool):
                return {"error": {"code": "SettingUnavailable", "message": "The setting requires a boolean value."}}
            acc.call_captioning = value
            return {
                "device_id": device_id,
                "setting": "call_captioning",
                "value": value,
                "confirmation": ("Call Captioning on. Real-time captions for Alexa calls are enabled." if value else "Call Captioning off."),
                "menu_path": "Settings > Accessibility > Hearing > Call Captioning",
            }

        if key == "real_time_text":
            if not isinstance(value, bool):
                return {"error": {"code": "SettingUnavailable", "message": "The setting requires a boolean value."}}
            acc.real_time_text = value
            return {
                "device_id": device_id,
                "setting": "real_time_text",
                "value": value,
                "confirmation": (
                    "Real Time Text on. A live chat feed appears during an Alexa call or Drop In."
                    if value
                    else "Real Time Text off."
                ),
                "menu_path": "Settings > Accessibility > Hearing > Real Time Text",
            }

        if key == "caption_preferences":
            if not isinstance(value, dict):
                return {"error": {"code": "SettingUnavailable", "message": "Caption preferences require a dictionary value."}}
            allowed = {"text_size", "font", "text_color", "background_opacity"}
            unknown = set(value.keys()) - allowed
            if unknown:
                return {"error": {"code": "SettingUnavailable", "message": f"Unknown caption preference: {sorted(unknown)[0]}"}}
            prefs = acc.caption_preferences
            new_text_size = prefs.text_size
            new_font = prefs.font
            new_text_color = prefs.text_color
            new_background_opacity = prefs.background_opacity
            if "text_size" in value:
                if value["text_size"] not in ("small", "medium", "large"):
                    return {"error": {"code": "SettingUnavailable", "message": "text_size must be small, medium, or large."}}
                new_text_size = value["text_size"]
            if "font" in value:
                new_font = str(value["font"])
            if "text_color" in value:
                new_text_color = str(value["text_color"])
            if "background_opacity" in value:
                opacity = value["background_opacity"]
                if not isinstance(opacity, (int, float)) or isinstance(opacity, bool) or not (0 <= opacity <= 1):
                    return {"error": {"code": "SettingUnavailable", "message": "background_opacity must be between 0 and 1."}}
                new_background_opacity = float(opacity)
            prefs.text_size = new_text_size
            prefs.font = new_font
            prefs.text_color = new_text_color
            prefs.background_opacity = new_background_opacity
            return {
                "device_id": device_id,
                "setting": "caption_preferences",
                "value": {
                    "text_size": prefs.text_size,
                    "font": prefs.font,
                    "text_color": prefs.text_color,
                    "background_opacity": prefs.background_opacity,
                },
                "confirmation": "Caption preferences updated.",
                "menu_path": "Settings > Accessibility > Hearing > Captioning Preferences",
            }

        if key == "preferred_speaking_rate":
            if isinstance(value, bool) or not isinstance(value, int):
                return {"error": {"code": "SettingUnavailable", "message": "Preferred Speaking Rate requires an integer between -2 and +4."}}
            if value < -2:
                return {"error": {"code": "SpeakingRateBound", "message": "Sorry, I am already at my lowest speaking rate"}}
            if value > 4:
                return {"error": {"code": "SpeakingRateBound", "message": "Sorry, I am already at my highest speaking rate"}}
            acc.preferred_speaking_rate = value
            if value == 0:
                confirmation = "Default speaking rate set."
            elif value < 0:
                confirmation = "Slower speaking rate set. Say 'Alexa, speak at your default rate' to reset."
            else:
                confirmation = "Faster speaking rate set. Say 'Alexa, speak at your default rate' to reset."
            return {
                "device_id": device_id,
                "setting": "preferred_speaking_rate",
                "value": value,
                "confirmation": confirmation,
                "menu_path": "Settings > Accessibility > Speech > Preferred Speaking Rate",
            }

        return {"error": {"code": "SettingUnavailable", "message": "The setting is not available on this device."}}

    @tool
    def get_accessibility_settings(self, device_id: str) -> dict:
        """Return the full AccessibilitySettings object for a device.

        Args:
            device_id: Echo device whose accessibility settings to read.

        Returns:
            Dictionary with accessibility grouped under vision, hearing, and speech.
        """
        device = self._find_device(device_id)
        if device is None:
            return {"error": {"code": "DeviceNotFound", "message": "The device was not found."}}
        acc = device.accessibility
        return {
            "device_id": device_id,
            "accessibility": {
                "vision": {
                    "voiceview": acc.voiceview,
                    "screen_magnifier": acc.screen_magnifier,
                    "color_inversion": acc.color_inversion,
                    "color_correction": acc.color_correction,
                },
                "hearing": {
                    "closed_captioning": acc.closed_captioning,
                    "alexa_captions": acc.alexa_captions,
                    "call_captioning": acc.call_captioning,
                    "real_time_text": acc.real_time_text,
                    "caption_preferences": {
                        "text_size": acc.caption_preferences.text_size,
                        "font": acc.caption_preferences.font,
                        "text_color": acc.caption_preferences.text_color,
                        "background_opacity": acc.caption_preferences.background_opacity,
                    },
                },
                "speech": {"preferred_speaking_rate": acc.preferred_speaking_rate},
            },
        }


TOOL_CLASS = SmartHomeShoppingSetup
