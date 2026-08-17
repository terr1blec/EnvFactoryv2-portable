"""
HammerFall — A fine art auction house simulation.
The agent plays a collector discovering hidden auction mechanics:
secret reserve prices, chandelier bidding, tiered buyer's premiums,
bidding increment ladders, absentee bid priority, and anti-snipe extensions.
"""

from pydantic import BaseModel, Field
from typing import Dict, List, Optional, Any
from src.utils.decorator import tool


# ---------------------------------------------------------------------------
# Database Schema — Pydantic v2 models
# ---------------------------------------------------------------------------

class Lot(BaseModel):
    """An individual lot (artwork/collectible) offered for sale."""
    lot_id: str = Field(default="", description="Unique lot identifier, e.g. LOT-001")
    sale_number: str = Field(default="", description="Sale number, e.g. N12345")
    title: str = Field(default="", description="Artwork title")
    artist: str = Field(default="", description="Artist name")
    year: int = Field(default=0, description="Year of creation")
    category: str = Field(default="painting", description="Category: painting, sculpture, drawing, print, photograph, jewelry, watch, wine, furniture")
    medium: str = Field(default="", description="Medium, e.g. Oil on canvas")
    dimensions: str = Field(default="", description="Dimensions text")
    low_estimate: float = Field(default=0.0, ge=0.0, description="Published low estimate (visible)")
    high_estimate: float = Field(default=0.0, ge=0.0, description="Published high estimate (visible)")
    estimate_currency: str = Field(default="USD", description="Currency code")
    reserve_price: float = Field(default=0.0, ge=0.0, description="HIDDEN: minimum hammer price seller accepts")
    provenance: str = Field(default="", description="Provenance text (visible)")
    provenance_quality: float = Field(default=0.5, ge=0.0, le=1.0, description="HIDDEN: 0.0-1.0 affects bidder enthusiasm")
    exhibition_history: str = Field(default="", description="Exhibition history text (visible)")
    condition_grade: str = Field(default="good", description="Visible: mint, excellent, good, fair, poor")
    has_guarantee: bool = Field(default=False, description="HIDDEN: true if third-party guarantee exists")
    guarantee_amount: float = Field(default=0.0, ge=0.0, description="HIDDEN: irrevocable bid level")
    guarantee_type: str = Field(default="", description="HIDDEN: house or third_party")
    status: str = Field(default="upcoming", description="upcoming, on_the_block, sold, bought_in, passed, withdrawn")
    current_bid: float = Field(default=0.0, ge=0.0, description="Current highest bid during auction")
    current_bidder_id: str = Field(default="", description="Paddle ID of current high bidder (visible during auction)")
    bid_count: int = Field(default=0, ge=0, description="Number of bids placed on this lot (visible)")
    hammer_price: float = Field(default=0.0, ge=0.0, description="Final hammer price if sold")
    sold_to: str = Field(default="", description="Paddle ID of winner if sold")
    is_premium_lot: bool = Field(default=False, description="HIDDEN: requires deposit to bid")
    reserve_met: bool = Field(default=False, description="HIDDEN: true once a bid reaches/exceeds reserve")
    is_no_reserve: bool = Field(default=False, description="HIDDEN: true if lot has no reserve (sold to highest bidder)")


class Bidder(BaseModel):
    """The agent's profile / bidder identity."""
    bidder_id: str = Field(default="AGENT", description="Always AGENT")
    paddle_number: str = Field(default="", description="Assigned paddle number on registration")
    is_registered: bool = Field(default=False, description="Whether registered for current sale")
    registration_sale: str = Field(default="", description="Sale for which registration is valid")
    is_verified: bool = Field(default=False, description="True after identity verification")
    deposit_held: float = Field(default=0.0, ge=0.0, description="Deposit amount held for premium lots")
    bidding_method: str = Field(default="in_person", description="in_person, absentee, telephone, online")
    max_bid_standing: Dict[str, float] = Field(default={}, description="Maps lot_id to agent's maximum absentee bid")
    has_been_outbid: bool = Field(default=False, description="True if agent's max bid was exceeded")


class Auctioneer(BaseModel):
    """The auctioneer conducting the sale."""
    auctioneer_name: str = Field(default="James Whitmore", description="Auctioneer name")
    current_lot: str = Field(default="", description="Lot_id currently being auctioned")
    starting_bid: float = Field(default=0.0, ge=0.0, description="Opening bid called by auctioneer")
    bid_increment: float = Field(default=0.0, ge=0.0, description="HIDDEN: current increment amount")
    is_chandelier_bidding: bool = Field(default=False, description="HIDDEN: true when placing phantom bids")
    chandelier_bids_placed: int = Field(default=0, ge=0, description="HIDDEN: count of phantom bids this lot")
    last_bid_source: str = Field(default="", description="HIDDEN: real_bidder, chandelier, or absentee")
    pacing: str = Field(default="normal", description="HIDDEN: slow, normal, urgent")
    paddle_direction: str = Field(default="center", description="Flavor: left, center, right")
    increment_step: int = Field(default=0, description="HIDDEN: which step in alternating increments")


class Sale(BaseModel):
    """A scheduled auction event."""
    sale_id: str = Field(default="", description="e.g. SALE-001")
    name: str = Field(default="", description="Sale name")
    sale_type: str = Field(default="live", description="live or online")
    date: str = Field(default="", description="ISO 8601 date")
    start_time: str = Field(default="", description="e.g. 19:00")
    location: str = Field(default="New York", description="New York, London, Hong Kong, Online")
    currency: str = Field(default="USD", description="USD, GBP, HKD")
    category: str = Field(default="", description="e.g. Modern Art")
    total_lots: int = Field(default=0, ge=0, description="Number of lots")
    lots_offered: List[str] = Field(default=[], description="List of Lot IDs")
    status: str = Field(default="upcoming", description="upcoming, open_for_bidding, in_progress, closed")
    preview_start: str = Field(default="", description="ISO 8601 date")
    preview_end: str = Field(default="", description="ISO 8601 date")
    buyer_premium_tiers: List[Dict[str, Any]] = Field(default=[], description="HIDDEN: tiered premium rates")
    has_online_bidding: bool = Field(default=False, description="True for online/hybrid sales")
    anti_snipe_window_seconds: int = Field(default=0, ge=0, description="HIDDEN: 180 for online, 0 for live")
    anti_snipe_extension_seconds: int = Field(default=0, ge=0, description="HIDDEN: 180")
    bid_increment_table: Dict[str, Any] = Field(default={}, description="HIDDEN: maps price ranges to increments")


class Payment(BaseModel):
    """Record of payment for a won lot."""
    payment_id: str = Field(default="", description="Auto-generated payment ID")
    lot_id: str = Field(default="", description="Lot paid for")
    hammer_price: float = Field(default=0.0, ge=0.0, description="Hammer price")
    buyer_premium_amount: float = Field(default=0.0, ge=0.0, description="Buyer's premium charged")
    overhead_premium: float = Field(default=0.0, ge=0.0, description="1% overhead if applicable")
    tax_amount: float = Field(default=0.0, ge=0.0, description="Tax amount")
    total_charged: float = Field(default=0.0, ge=0.0, description="Total charged to budget")
    status: str = Field(default="pending", description="pending, paid, overdue")


class AuctionHouse(BaseModel):
    """Global state of the auction house."""
    house_id: str = Field(default="HammerFall", description="Always HammerFall")
    current_sale: str = Field(default="Evening Sale of Modern Art", description="Name of current sale")
    sale_phase: str = Field(default="preview", description="preview, in_progress, between_lots, closed, settlement")
    catalog: List[str] = Field(default=[], description="Lot IDs in current sale")
    total_budget: float = Field(default=5000000.0, ge=0.0, description="Starting $5,000,000 budget")
    total_calls: int = Field(default=0, ge=0, description="Cumulative tool call count")
    call_limit: int = Field(default=200, ge=0, description="Maximum tool calls")
    is_active: bool = Field(default=True, description="True until win/lose condition met")
    lots_won: List[str] = Field(default=[], description="Lot IDs the agent has won")
    hammer_total_paid: float = Field(default=0.0, ge=0.0, description="Sum of hammer prices paid")
    premium_total_paid: float = Field(default=0.0, ge=0.0, description="Sum of buyer's premiums paid")
    win_count_required: int = Field(default=3, ge=0, description="Minimum lots to win")


class HammerFallScenario(BaseModel):
    """Top-level scenario model holding the complete state."""
    auction_house: AuctionHouse = Field(default_factory=AuctionHouse)
    lots: Dict[str, Lot] = Field(default={}, description="All lots keyed by lot_id")
    bidder: Bidder = Field(default_factory=Bidder)
    auctioneer: Auctioneer = Field(default_factory=Auctioneer)
    sales: Dict[str, Sale] = Field(default={}, description="All sales keyed by sale_id")
    payments: List[Payment] = Field(default=[], description="Payment records")
    current_sale_id: str = Field(default="SALE-001", description="Active sale ID")
    next_payment_id: int = Field(default=1, description="Counter for payment IDs")
    next_paddle_number: int = Field(default=100, description="Counter for paddle numbers")
    telephone_bid_slots: Dict[str, List[str]] = Field(default={}, description="sale_id -> list of lot_ids reserved for telephone")
    deposits: List[str] = Field(default=[], description="Lot IDs for which deposit has been placed")
    paid_lot_ids: List[str] = Field(default=[], description="Lot IDs already paid for")
    current_lot_index: int = Field(default=0, description="Index of next lot to advance in current sale")
    auction_started: bool = Field(default=False, description="Whether auction has been started")
    online_lot_timers: Dict[str, float] = Field(default={}, description="lot_id -> seconds remaining for online bidding")
    sale_order: List[str] = Field(default=[], description="Order of sale IDs to process")


DATABASE_SCHEMA = [Lot, Bidder, Auctioneer, Sale, Payment, AuctionHouse, HammerFallScenario]


# ---------------------------------------------------------------------------
# Helper: provenance quality lookup
# ---------------------------------------------------------------------------

def _provenance_quality(provenance: str) -> float:
    """Determine provenance quality (0.0-1.0) from provenance text."""
    p = provenance.lower()
    if "collection of" in p and any(name in p for name in ["peggy", "oprah", "paul getty", "j. paul"]):
        return 0.9
    if "prominent" in p or "distinguished" in p:
        return 0.8
    if "museum" in p or "foundation" in p or "academy" in p:
        return 0.7
    if "private collection" in p:
        return 0.5
    if "estate of" in p or "collection of the artist" in p or "collection of the artist's" in p:
        return 0.4
    if "acquired" in p or "authority" in p or "exposition" in p:
        return 0.3
    return 0.5


# ---------------------------------------------------------------------------
# Helper: condition modifier
# ---------------------------------------------------------------------------

def _condition_modifier(grade: str) -> float:
    mapping = {"mint": 1.0, "excellent": 0.9, "good": 0.7, "fair": 0.5, "poor": 0.3}
    return mapping.get(grade, 0.7)


# ---------------------------------------------------------------------------
# Helper: get bid increment for a given current bid
# ---------------------------------------------------------------------------

def _get_bid_increment(current_bid: float, step: int = 0) -> float:
    """Return the increment for the given current bid level.
    step is used for alternating increments in certain ranges.
    """
    if current_bid < 100:
        return 100.0
    elif current_bid < 2000:
        return 100.0
    elif current_bid < 3000:
        return 200.0
    elif current_bid < 5000:
        # Alternating: 200, 500, 800
        alt = [200.0, 500.0, 800.0]
        return alt[step % 3]
    elif current_bid < 10000:
        return 500.0
    elif current_bid < 20000:
        return 1000.0
    elif current_bid < 30000:
        return 2000.0
    elif current_bid < 50000:
        # Alternating: 2000, 5000, 8000
        alt = [2000.0, 5000.0, 8000.0]
        return alt[step % 3]
    elif current_bid < 100000:
        return 5000.0
    elif current_bid < 200000:
        return 10000.0
    elif current_bid < 500000:
        return 20000.0
    elif current_bid < 1000000:
        return 50000.0
    elif current_bid < 2000000:
        return 100000.0
    elif current_bid < 5000000:
        return 200000.0
    elif current_bid < 10000000:
        return 500000.0
    else:
        return 1000000.0


# ---------------------------------------------------------------------------
# Helper: compute buyer's premium given sale location and hammer price
# ---------------------------------------------------------------------------

def _compute_buyer_premium(location: str, hammer_price: float) -> float:
    """Compute buyer's premium based on sale location and hammer price."""
    if location == "Online":
        # Flat 25%
        return hammer_price * 0.25
    elif location == "Hong Kong":
        # 28% up to HKD 15M, 22% HKD 15M-60M, 15% above HKD 60M
        # Using USD as proxy
        if hammer_price <= 15000000:
            return hammer_price * 0.28
        elif hammer_price <= 60000000:
            return 15000000 * 0.28 + (hammer_price - 15000000) * 0.22
        else:
            return 15000000 * 0.28 + (60000000 - 15000000) * 0.22 + (hammer_price - 60000000) * 0.15
    else:
        # New York / London / default
        # 28% up to $2M, 22% $2M-$8M, 15% above $8M
        if hammer_price <= 2000000:
            return hammer_price * 0.28
        elif hammer_price <= 8000000:
            return 2000000 * 0.28 + (hammer_price - 2000000) * 0.22
        else:
            return 2000000 * 0.28 + (8000000 - 2000000) * 0.22 + (hammer_price - 8000000) * 0.15


# ---------------------------------------------------------------------------
# Reference data: lot definitions
# ---------------------------------------------------------------------------

_LOT_DEFS = [
    {
        "lot_id": "LOT-001", "sale_number": "N12345",
        "title": "Water Lilies (Nymphéas)", "artist": "Claude Monet", "year": 1919,
        "category": "painting", "medium": "Oil on canvas", "dimensions": "101.0 × 200.0 cm",
        "low_estimate": 1200000.0, "high_estimate": 1800000.0,
        "reserve_pct": 0.75,
        "provenance": "Estate of the Artist", "exhibition_history": "Musée de l'Orangerie, Paris (1927-1939)",
        "condition_grade": "good",
        "has_guarantee": True, "guarantee_amount": 900000.0, "guarantee_type": "third_party",
        "is_premium_lot": False, "is_no_reserve": False
    },
    {
        "lot_id": "LOT-002", "sale_number": "N12345",
        "title": "Untitled (Skull)", "artist": "Jean-Michel Basquiat", "year": 1982,
        "category": "painting", "medium": "Acrylic on canvas", "dimensions": "152.4 × 152.4 cm",
        "low_estimate": 3000000.0, "high_estimate": 4000000.0,
        "reserve_pct": 0.80,
        "provenance": "Private Collection, Tokyo", "exhibition_history": "Gagosian Gallery, New York (2016)",
        "condition_grade": "excellent",
        "has_guarantee": False, "guarantee_amount": 0.0, "guarantee_type": "",
        "is_premium_lot": True, "is_no_reserve": False
    },
    {
        "lot_id": "LOT-003", "sale_number": "N12345",
        "title": "Femme assise près d'une fenêtre", "artist": "Pablo Picasso", "year": 1932,
        "category": "painting", "medium": "Oil on canvas", "dimensions": "146.0 × 114.0 cm",
        "low_estimate": 2000000.0, "high_estimate": 3000000.0,
        "reserve_pct": 0.70,
        "provenance": "Collection of the Artist's Family", "exhibition_history": "Musée Picasso, Paris (1985)",
        "condition_grade": "good",
        "has_guarantee": False, "guarantee_amount": 0.0, "guarantee_type": "",
        "is_premium_lot": False, "is_no_reserve": False
    },
    {
        "lot_id": "LOT-004", "sale_number": "N12345",
        "title": "Jimson Weed/White Flower No. 1", "artist": "Georgia O'Keeffe", "year": 1932,
        "category": "painting", "medium": "Oil on canvas", "dimensions": "121.9 × 91.4 cm",
        "low_estimate": 800000.0, "high_estimate": 1200000.0,
        "reserve_pct": 0.85,
        "provenance": "Museum of Fine Arts, Deaccession", "exhibition_history": "Georgia O'Keeffe Museum, Santa Fe (2003)",
        "condition_grade": "excellent",
        "has_guarantee": False, "guarantee_amount": 0.0, "guarantee_type": "",
        "is_premium_lot": False, "is_no_reserve": False
    },
    {
        "lot_id": "LOT-005", "sale_number": "N12345",
        "title": "Girl with Balloon", "artist": "Banksy", "year": 2006,
        "category": "painting", "medium": "Spray paint on canvas", "dimensions": "76.0 × 56.0 cm",
        "low_estimate": 500000.0, "high_estimate": 700000.0,
        "reserve_pct": 0.90,
        "provenance": "Prominent UK Collector", "exhibition_history": "Sotheby's London (2018)",
        "condition_grade": "mint",
        "has_guarantee": False, "guarantee_amount": 0.0, "guarantee_type": "",
        "is_premium_lot": False, "is_no_reserve": False
    },
    {
        "lot_id": "LOT-006", "sale_number": "N12345",
        "title": "Infinity Nets (OQAB)", "artist": "Yayoi Kusama", "year": 2005,
        "category": "painting", "medium": "Acrylic on canvas", "dimensions": "162.0 × 130.0 cm",
        "low_estimate": 1500000.0, "high_estimate": 2200000.0,
        "reserve_pct": 0.65,
        "provenance": "European Private Collection", "exhibition_history": "Tate Modern, London (2012)",
        "condition_grade": "excellent",
        "has_guarantee": False, "guarantee_amount": 0.0, "guarantee_type": "",
        "is_premium_lot": False, "is_no_reserve": False
    },
    {
        "lot_id": "LOT-007", "sale_number": "N12345",
        "title": "No. 14 (Orange and Red)", "artist": "Mark Rothko", "year": 1957,
        "category": "painting", "medium": "Oil on canvas", "dimensions": "207.0 × 167.6 cm",
        "low_estimate": 5000000.0, "high_estimate": 7000000.0,
        "reserve_pct": 0.80,
        "provenance": "Estate of the Artist", "exhibition_history": "National Gallery of Art, Washington D.C. (1998)",
        "condition_grade": "good",
        "has_guarantee": False, "guarantee_amount": 0.0, "guarantee_type": "",
        "is_premium_lot": True, "is_no_reserve": False
    },
    {
        "lot_id": "LOT-008", "sale_number": "N12345",
        "title": "Coloured Vases (Set of 6)", "artist": "Ai Weiwei", "year": 2007,
        "category": "sculpture", "medium": "Porcelain", "dimensions": "Variable",
        "low_estimate": 150000.0, "high_estimate": 250000.0,
        "reserve_pct": 0.0,  # No reserve
        "provenance": "Acquired directly from the Artist", "exhibition_history": "Haus der Kunst, Munich (2013)",
        "condition_grade": "mint",
        "has_guarantee": False, "guarantee_amount": 0.0, "guarantee_type": "",
        "is_premium_lot": False, "is_no_reserve": True
    },
    {
        "lot_id": "LOT-009", "sale_number": "N12345",
        "title": "Portrait of an Artist (Pool with Two Figures)", "artist": "David Hockney", "year": 1972,
        "category": "painting", "medium": "Acrylic on canvas", "dimensions": "213.5 × 305.0 cm",
        "low_estimate": 8000000.0, "high_estimate": 12000000.0,
        "reserve_pct": 0.85,
        "provenance": "Distinguished American Collector", "exhibition_history": "Christie's London (2018)",
        "condition_grade": "excellent",
        "has_guarantee": True, "guarantee_amount": 7000000.0, "guarantee_type": "third_party",
        "is_premium_lot": True, "is_no_reserve": False
    },
    {
        "lot_id": "LOT-010", "sale_number": "N12345",
        "title": "Self-Portrait with Thorn Necklace", "artist": "Frida Kahlo", "year": 1940,
        "category": "painting", "medium": "Oil on canvas", "dimensions": "61.0 × 47.0 cm",
        "low_estimate": 4000000.0, "high_estimate": 6000000.0,
        "reserve_pct": 0.75,
        "provenance": "Private Collection, Mexico City", "exhibition_history": "Museo Frida Kahlo, Mexico City (2007)",
        "condition_grade": "good",
        "has_guarantee": False, "guarantee_amount": 0.0, "guarantee_type": "",
        "is_premium_lot": False, "is_no_reserve": False
    },
    # --- SALE-002 (Online) ---
    {
        "lot_id": "LOT-011", "sale_number": "N67890",
        "title": "Irises", "artist": "Vincent van Gogh", "year": 1889,
        "category": "painting", "medium": "Oil on canvas", "dimensions": "71.0 × 93.0 cm",
        "low_estimate": 10000000.0, "high_estimate": 15000000.0,
        "reserve_pct": 0.80,
        "provenance": "Formerly Collection of J. Paul Getty", "exhibition_history": "Getty Museum, Los Angeles (1990-2019)",
        "condition_grade": "good",
        "has_guarantee": False, "guarantee_amount": 0.0, "guarantee_type": "",
        "is_premium_lot": True, "is_no_reserve": False
    },
    {
        "lot_id": "LOT-012", "sale_number": "N67890",
        "title": "Campbell's Soup Cans (Complete Set)", "artist": "Andy Warhol", "year": 1962,
        "category": "painting", "medium": "Synthetic polymer on canvas", "dimensions": "Each panel 50.8 × 40.6 cm",
        "low_estimate": 2500000.0, "high_estimate": 3500000.0,
        "reserve_pct": 0.70,
        "provenance": "The Brant Foundation", "exhibition_history": "The Brant Foundation, Greenwich CT (2019)",
        "condition_grade": "excellent",
        "has_guarantee": False, "guarantee_amount": 0.0, "guarantee_type": "",
        "is_premium_lot": False, "is_no_reserve": False
    },
    {
        "lot_id": "LOT-013", "sale_number": "N67890",
        "title": "The Artist is Present (Photograph)", "artist": "Marina Abramović", "year": 2010,
        "category": "photograph", "medium": "C-print", "dimensions": "101.6 × 152.4 cm",
        "low_estimate": 80000.0, "high_estimate": 120000.0,
        "reserve_pct": 0.90,
        "provenance": "Acquired from the performance", "exhibition_history": "MoMA, New York (2010)",
        "condition_grade": "mint",
        "has_guarantee": False, "guarantee_amount": 0.0, "guarantee_type": "",
        "is_premium_lot": False, "is_no_reserve": False
    },
    {
        "lot_id": "LOT-014", "sale_number": "N67890",
        "title": "Napoleon Leading the Army", "artist": "Kehinde Wiley", "year": 2005,
        "category": "painting", "medium": "Oil on canvas", "dimensions": "243.8 × 182.9 cm",
        "low_estimate": 600000.0, "high_estimate": 900000.0,
        "reserve_pct": 0.65,
        "provenance": "Private Collection, Brooklyn", "exhibition_history": "Brooklyn Museum (2018)",
        "condition_grade": "excellent",
        "has_guarantee": False, "guarantee_amount": 0.0, "guarantee_type": "",
        "is_premium_lot": False, "is_no_reserve": False
    },
    {
        "lot_id": "LOT-015", "sale_number": "N67890",
        "title": "Flower Matango (d)", "artist": "Takashi Murakami", "year": 2001,
        "category": "sculpture", "medium": "Fiberglass, acrylic", "dimensions": "300.0 × 250.0 × 250.0 cm",
        "low_estimate": 400000.0, "high_estimate": 600000.0,
        "reserve_pct": 0.75,
        "provenance": "Collection of the Artist", "exhibition_history": "Gagosian Gallery, New York (2012)",
        "condition_grade": "mint",
        "has_guarantee": False, "guarantee_amount": 0.0, "guarantee_type": "",
        "is_premium_lot": False, "is_no_reserve": False
    },
    {
        "lot_id": "LOT-016", "sale_number": "N67890",
        "title": "The Third of May 1808 (Print)", "artist": "Francisco Goya", "year": 1814,
        "category": "print", "medium": "Etching and aquatint", "dimensions": "50.0 × 65.0 cm",
        "low_estimate": 50000.0, "high_estimate": 80000.0,
        "reserve_pct": 0.0,  # No reserve
        "provenance": "Royal Academy of Fine Arts", "exhibition_history": "Museo del Prado, Madrid (1999)",
        "condition_grade": "fair",
        "has_guarantee": False, "guarantee_amount": 0.0, "guarantee_type": "",
        "is_premium_lot": False, "is_no_reserve": True
    },
    {
        "lot_id": "LOT-017", "sale_number": "N67890",
        "title": "Balloon Dog (Magenta)", "artist": "Jeff Koons", "year": 2008,
        "category": "sculpture", "medium": "Mirror-polished stainless steel", "dimensions": "307.3 × 363.2 × 114.3 cm",
        "low_estimate": 3500000.0, "high_estimate": 5000000.0,
        "reserve_pct": 0.85,
        "provenance": "Prominent Swiss Collector", "exhibition_history": "Fondation Beyeler, Basel (2015)",
        "condition_grade": "mint",
        "has_guarantee": True, "guarantee_amount": 3000000.0, "guarantee_type": "third_party",
        "is_premium_lot": False, "is_no_reserve": False
    },
    {
        "lot_id": "LOT-018", "sale_number": "N67890",
        "title": "The Ten Largest No. 3", "artist": "Hilma af Klint", "year": 1907,
        "category": "painting", "medium": "Tempera on paper", "dimensions": "328.0 × 240.0 cm",
        "low_estimate": 1800000.0, "high_estimate": 2500000.0,
        "reserve_pct": 0.70,
        "provenance": "The Hilma af Klint Foundation", "exhibition_history": "Guggenheim Museum, New York (2018)",
        "condition_grade": "good",
        "has_guarantee": False, "guarantee_amount": 0.0, "guarantee_type": "",
        "is_premium_lot": False, "is_no_reserve": False
    },
    {
        "lot_id": "LOT-019", "sale_number": "N67890",
        "title": "Portrait of Adele Bloch-Bauer II", "artist": "Gustav Klimt", "year": 1912,
        "category": "painting", "medium": "Oil on canvas", "dimensions": "190.0 × 120.0 cm",
        "low_estimate": 12000000.0, "high_estimate": 18000000.0,
        "reserve_pct": 0.80,
        "provenance": "Oprah Winfrey Collection", "exhibition_history": "Neue Galerie, New York (2016)",
        "condition_grade": "excellent",
        "has_guarantee": False, "guarantee_amount": 0.0, "guarantee_type": "",
        "is_premium_lot": True, "is_no_reserve": False
    },
    {
        "lot_id": "LOT-020", "sale_number": "N67890",
        "title": "Past Times", "artist": "Kerry James Marshall", "year": 1997,
        "category": "painting", "medium": "Acrylic on canvas", "dimensions": "289.6 × 396.2 cm",
        "low_estimate": 2000000.0, "high_estimate": 3000000.0,
        "reserve_pct": 0.75,
        "provenance": "Metropolitan Pier and Exposition Authority", "exhibition_history": "Museum of Contemporary Art, Chicago (2017)",
        "condition_grade": "excellent",
        "has_guarantee": False, "guarantee_amount": 0.0, "guarantee_type": "",
        "is_premium_lot": False, "is_no_reserve": False
    },
]


# ---------------------------------------------------------------------------
# Environment Class
# ---------------------------------------------------------------------------

class HammerFall:
    """HammerFall — fine art auction house simulation.

    The agent plays a collector discovering hidden auction mechanics.
    """

    def __init__(self, config: dict):
        self.config = HammerFallScenario(**config)
        # Populate reference data if lots are empty (fresh start)
        if not self.config.lots:
            self._initialize_data()

    def _initialize_data(self):
        """Populate lots and sales from reference data."""
        lots = {}
        for defn in _LOT_DEFS:
            lot_id = defn["lot_id"]
            reserve_pct = defn["reserve_pct"]
            if defn["is_no_reserve"]:
                reserve_price = 0.0
            else:
                reserve_price = round(defn["low_estimate"] * reserve_pct, 2)

            provenance_quality = _provenance_quality(defn["provenance"])

            lot = Lot(
                lot_id=lot_id,
                sale_number=defn["sale_number"],
                title=defn["title"],
                artist=defn["artist"],
                year=defn["year"],
                category=defn["category"],
                medium=defn["medium"],
                dimensions=defn["dimensions"],
                low_estimate=defn["low_estimate"],
                high_estimate=defn["high_estimate"],
                estimate_currency="USD",
                reserve_price=reserve_price,
                provenance=defn["provenance"],
                provenance_quality=provenance_quality,
                exhibition_history=defn["exhibition_history"],
                condition_grade=defn["condition_grade"],
                has_guarantee=defn["has_guarantee"],
                guarantee_amount=defn["guarantee_amount"],
                guarantee_type=defn["guarantee_type"],
                status="upcoming",
                current_bid=0.0,
                current_bidder_id="",
                bid_count=0,
                hammer_price=0.0,
                sold_to="",
                is_premium_lot=defn["is_premium_lot"],
                reserve_met=False,
                is_no_reserve=defn["is_no_reserve"],
            )
            lots[lot_id] = lot

        # Sale 1: Evening Sale of Modern Art (Live, New York)
        sale1_lots = [f"LOT-{i:03d}" for i in range(1, 11)]
        sale1 = Sale(
            sale_id="SALE-001",
            name="Evening Sale of Modern Art",
            sale_type="live",
            date="2024-05-15",
            start_time="19:00",
            location="New York",
            currency="USD",
            category="Modern Art",
            total_lots=10,
            lots_offered=sale1_lots,
            status="upcoming",
            preview_start="2024-05-01",
            preview_end="2024-05-14",
            buyer_premium_tiers=[
                {"up_to": 2000000, "rate": 0.28},
                {"from": 2000000, "to": 8000000, "rate": 0.22},
                {"above": 8000000, "rate": 0.15},
            ],
            has_online_bidding=False,
            anti_snipe_window_seconds=0,
            anti_snipe_extension_seconds=0,
            bid_increment_table={
                "100": 100, "2000": 200, "3000": [200, 500, 800],
                "5000": 500, "10000": 1000, "20000": 2000,
                "30000": [2000, 5000, 8000], "50000": 5000,
                "100000": 10000, "200000": "discretion",
            },
        )

        # Sale 2: Online Art Sale (Online)
        sale2_lots = [f"LOT-{i:03d}" for i in range(11, 21)]
        sale2 = Sale(
            sale_id="SALE-002",
            name="Online Art Sale",
            sale_type="online",
            date="2024-06-01",
            start_time="10:00",
            location="Online",
            currency="USD",
            category="Contemporary Art",
            total_lots=10,
            lots_offered=sale2_lots,
            status="upcoming",
            preview_start="2024-05-15",
            preview_end="2024-05-31",
            buyer_premium_tiers=[
                {"rate": 0.25},
            ],
            has_online_bidding=True,
            anti_snipe_window_seconds=180,
            anti_snipe_extension_seconds=180,
            bid_increment_table={
                "100": 100, "2000": 200, "3000": [200, 500, 800],
                "5000": 500, "10000": 1000, "20000": 2000,
                "30000": [2000, 5000, 8000], "50000": 5000,
                "100000": 10000, "200000": "discretion",
            },
        )

        # Initialize online timers for sale 2
        online_timers = {}
        for lot_id in sale2_lots:
            online_timers[lot_id] = 300.0  # 5 minutes per lot

        self.config.lots = lots
        self.config.sales = {"SALE-001": sale1, "SALE-002": sale2}
        self.config.current_sale_id = "SALE-001"
        self.config.online_lot_timers = online_timers
        self.config.sale_order = ["SALE-001", "SALE-002"]

        # Update auction house catalog
        self.config.auction_house.catalog = list(sale1_lots)
        self.config.auction_house.current_sale = sale1.name
        self.config.auction_house.sale_phase = "preview"

        # Initialize telephone slots
        self.config.telephone_bid_slots = {"SALE-001": [], "SALE-002": []}

    def _get_current_sale(self) -> Optional[Sale]:
        """Return the current Sale object, or None."""
        sid = self.config.current_sale_id
        return self.config.sales.get(sid)

    def _get_current_lot(self) -> Optional[Lot]:
        """Return the lot currently on the block, if any."""
        lot_id = self.config.auctioneer.current_lot
        if lot_id and lot_id in self.config.lots:
            return self.config.lots[lot_id]
        return None

    def _increment_calls(self):
        """Increment the call counter and check limits."""
        self.config.auction_house.total_calls += 1
        if self.config.auction_house.total_calls >= self.config.auction_house.call_limit:
            self.config.auction_house.is_active = False

    def _catalog_symbols(self, lot: Lot) -> str:
        """Return the catalog symbols for a lot."""
        symbols = ""
        if lot.has_guarantee:
            symbols += "◙"
        if lot.is_no_reserve:
            symbols += "•"
        # No lots currently have an interested party (¤), but mechanism is ready
        return symbols

    # -----------------------------------------------------------------------
    # Tools
    # -----------------------------------------------------------------------

    @tool
    def view_catalog(self) -> dict:
        """Return the catalog of all lots in the current sale.

        Returns each lot's id, title, artist, estimates, category, condition,
        provenance, and any symbols (◙=guarantee, •=no reserve).

        No preconditions. No side effects. Never fails.
        """
        self._increment_calls()
        sale = self._get_current_sale()
        if sale is None:
            return {"catalog": [], "message": "No active sale."}

        entries = []
        for lot_id in sale.lots_offered:
            lot = self.config.lots.get(lot_id)
            if lot is None:
                continue
            symbols = self._catalog_symbols(lot)
            entries.append({
                "lot_id": lot.lot_id,
                "title": lot.title,
                "artist": lot.artist,
                "low_estimate": lot.low_estimate,
                "high_estimate": lot.high_estimate,
                "category": lot.category,
                "condition_grade": lot.condition_grade,
                "provenance": lot.provenance,
                "symbols": symbols,
            })

        return {
            "sale_name": sale.name,
            "sale_type": sale.sale_type,
            "location": sale.location,
            "catalog": entries,
        }

    @tool
    def get_lot_details(self, lot_id: str) -> dict:
        """Return full visible details of a specific lot.

        Args:
            lot_id: ID of the lot to inspect.

        Returns:
            Dictionary with visible lot fields and condition report text.

        Failure: 'Lot not found.'
        """
        self._increment_calls()
        lot = self.config.lots.get(lot_id)
        if lot is None:
            return {"error": "Lot not found."}

        # Only return visible fields
        return {
            "lot_id": lot.lot_id,
            "sale_number": lot.sale_number,
            "title": lot.title,
            "artist": lot.artist,
            "year": lot.year,
            "category": lot.category,
            "medium": lot.medium,
            "dimensions": lot.dimensions,
            "low_estimate": lot.low_estimate,
            "high_estimate": lot.high_estimate,
            "estimate_currency": lot.estimate_currency,
            "provenance": lot.provenance,
            "exhibition_history": lot.exhibition_history,
            "condition_grade": lot.condition_grade,
            "status": lot.status,
            "current_bid": lot.current_bid,
            "current_bidder_id": lot.current_bidder_id,
            "bid_count": lot.bid_count,
            "hammer_price": lot.hammer_price,
            "sold_to": lot.sold_to,
            "symbols": self._catalog_symbols(lot),
            "condition_report": f"The {lot.condition_grade} condition is consistent with the item's age and exhibition history.",
        }

    @tool
    def register_for_sale(self) -> dict:
        """Register the agent for the current sale.

        Simulates identity verification (always succeeds after first call).
        Assigns a paddle number. If the current sale is closed, switches to
        the next available sale.

        Returns:
            Confirmation with paddle number.

        Failure: 'No active sale to register for.' or 'Already registered for this sale.'
        """
        self._increment_calls()

        sale = self._get_current_sale()
        if sale is None:
            return {"error": "No active sale to register for."}

        # If current sale is closed, try to move to next sale
        if sale.status == "closed" or self.config.auction_house.sale_phase in ("closed", "settlement"):
            # Find next unprocessed sale
            order = self.config.sale_order
            current_idx = order.index(self.config.current_sale_id) if self.config.current_sale_id in order else -1
            next_idx = current_idx + 1
            while next_idx < len(order):
                next_sid = order[next_idx]
                next_sale = self.config.sales.get(next_sid)
                if next_sale and next_sale.status != "closed":
                    self.config.current_sale_id = next_sid
                    self.config.auction_house.current_sale = next_sale.name
                    self.config.auction_house.sale_phase = "preview"
                    self.config.auction_house.catalog = list(next_sale.lots_offered)
                    self.config.current_lot_index = 0
                    self.config.auction_started = False
                    # Reset bidder for new sale
                    self.config.bidder.is_registered = False
                    self.config.bidder.registration_sale = ""
                    self.config.bidder.paddle_number = ""
                    self.config.bidder.max_bid_standing = {}
                    self.config.telephone_bid_slots[self.config.current_sale_id] = []
                    self.config.deposits = []
                    sale = next_sale
                    break
                next_idx += 1
            # Check if we actually found a next sale
            if sale.status == "closed":
                return {"error": "No active sale to register for."}

        # Check if already registered for this sale
        if self.config.bidder.is_registered and self.config.bidder.registration_sale == sale.name:
            return {"error": "Already registered for this sale."}

        # Register
        paddle_num = self.config.next_paddle_number
        self.config.next_paddle_number += 1
        self.config.bidder.is_registered = True
        self.config.bidder.registration_sale = sale.name
        self.config.bidder.paddle_number = f"P-{paddle_num}"
        self.config.bidder.is_verified = True
        self.config.bidder.deposit_held = 0.0

        return {
            "message": f"Successfully registered for {sale.name}.",
            "paddle_number": self.config.bidder.paddle_number,
            "sale_name": sale.name,
        }

    @tool
    def place_absentee_bid(self, lot_id: str, max_amount: float) -> dict:
        """Place a maximum absentee bid on a lot before the live auction.

        The auctioneer will bid on the agent's behalf up to this amount at
        the lowest possible price. If two identical max bids are received,
        the earliest takes priority.

        Args:
            lot_id: Lot to bid on.
            max_amount: Maximum bid amount.

        Returns:
            Confirmation message.

        Failure cases: 'Sale not in preview phase', 'Lot not found',
        'Lot already sold', 'Must register first', 'Deposit required for premium lot.'
        """
        self._increment_calls()

        phase = self.config.auction_house.sale_phase
        if phase not in ("preview", "between_lots"):
            return {"error": "Sale not in preview phase"}

        lot = self.config.lots.get(lot_id)
        if lot is None:
            return {"error": "Lot not found"}

        if lot.status in ("sold", "bought_in", "passed", "withdrawn"):
            return {"error": "Lot already sold"}

        if not self.config.bidder.is_registered:
            return {"error": "Must register first"}

        # Check if premium lot requires deposit
        if lot.is_premium_lot and lot_id not in self.config.deposits:
            return {"error": "Deposit required for premium lot"}

        # Record max bid
        self.config.bidder.max_bid_standing[lot_id] = max_amount
        self.config.bidder.bidding_method = "absentee"

        return {
            "message": f"Absentee bid placed on {lot_id} up to ${max_amount:,.2f}.",
            "lot_id": lot_id,
            "max_amount": max_amount,
        }

    @tool
    def place_telephone_bid(self, lot_id: str) -> dict:
        """Request a telephone bid slot for a specific lot.

        When the lot comes up, the agent will be called and can bid live.

        Args:
            lot_id: Lot to request telephone bid for.

        Returns:
            Confirmation message.

        Failure: 'All telephone lines are busy' (limit 3), 'Must register first',
        'Sale not in preview phase', 'Lot not found'.
        """
        self._increment_calls()

        phase = self.config.auction_house.sale_phase
        if phase != "preview":
            return {"error": "Sale not in preview phase"}

        lot = self.config.lots.get(lot_id)
        if lot is None:
            return {"error": "Lot not found"}

        if not self.config.bidder.is_registered:
            return {"error": "Must register first"}

        # Check telephone slot limit
        sid = self.config.current_sale_id
        slots = self.config.telephone_bid_slots.get(sid, [])
        if len(slots) >= 3:
            return {"error": "All telephone lines are busy"}

        # Check if premium lot requires deposit
        if lot.is_premium_lot and lot_id not in self.config.deposits:
            return {"error": "Deposit required for premium lot"}

        if lot_id not in slots:
            slots.append(lot_id)
            self.config.telephone_bid_slots[sid] = slots

        return {
            "message": f"Telephone bid reserved for {lot_id}. You will be called when the lot comes up.",
            "lot_id": lot_id,
        }

    @tool
    def place_online_bid(self, lot_id: str, bid_type: str, max_amount: Optional[float] = None) -> dict:
        """Place a bid in an online sale.

        Can be 'quick_bid' (next increment) or 'max_bid' (highest amount).
        If a bid is placed within the anti-snipe window (3 min) of lot closing,
        the lot is extended by 3 minutes.

        Args:
            lot_id: Lot to bid on.
            bid_type: 'quick_bid' or 'max_bid'.
            max_amount: Required if bid_type is 'max_bid'.

        Returns:
            Current bid status and time remaining.

        Failure: 'Online bidding not available for this sale', 'Lot closed',
        'Bid must be ≥ current bid + increment', 'Must register first.'
        """
        self._increment_calls()

        sale = self._get_current_sale()
        if not sale or not sale.has_online_bidding:
            return {"error": "Online bidding not available for this sale"}

        if not self.config.bidder.is_registered:
            return {"error": "Must register first"}

        lot = self.config.lots.get(lot_id)
        if lot is None:
            return {"error": "Lot not found"}

        if lot.status in ("sold", "bought_in", "passed", "withdrawn"):
            return {"error": "Lot closed"}

        # Check premium lot deposit
        if lot.is_premium_lot and lot_id not in self.config.deposits:
            return {"error": "Deposit required for premium lot"}

        # Check timer
        time_left = self.config.online_lot_timers.get(lot_id, 0.0)
        if time_left <= 0:
            return {"error": "Lot closed"}

        # Determine bid amount
        current_bid = lot.current_bid
        increment = _get_bid_increment(current_bid, self.config.auctioneer.increment_step)

        if bid_type == "max_bid":
            if max_amount is None:
                return {"error": "max_amount required for max_bid"}
            if max_amount < current_bid + increment:
                return {"error": f"Bid must be ≥ ${current_bid + increment:,.2f}"}
            # Record max bid (proxy)
            self.config.bidder.max_bid_standing[lot_id] = max_amount
            # Immediately raise to at least current + increment
            new_bid = min(current_bid + increment, max_amount)
            if new_bid > current_bid:
                lot.current_bid = new_bid
                lot.current_bidder_id = self.config.bidder.paddle_number
                lot.bid_count += 1
                self.config.bidder.bidding_method = "online"
            self.config.auctioneer.increment_step += 1
        else:
            # quick_bid
            new_bid = current_bid + increment
            lot.current_bid = new_bid
            lot.current_bidder_id = self.config.bidder.paddle_number
            lot.bid_count += 1
            self.config.bidder.bidding_method = "online"
            self.config.auctioneer.increment_step += 1

        # Check anti-snipe extension
        extended = False
        if time_left <= sale.anti_snipe_window_seconds and sale.anti_snipe_window_seconds > 0:
            time_left = sale.anti_snipe_extension_seconds
            self.config.online_lot_timers[lot_id] = time_left
            extended = True

        # Update timer (reduce by a small amount for the bid action)
        if not extended:
            self.config.online_lot_timers[lot_id] = max(0, time_left - 5)

        result = {
            "message": f"Bid placed on {lot_id}. Current bid: ${lot.current_bid:,.2f}.",
            "lot_id": lot_id,
            "current_bid": lot.current_bid,
            "time_remaining_seconds": self.config.online_lot_timers.get(lot_id, 0),
        }

        if extended:
            result["message"] += f" Lot extended by {sale.anti_snipe_extension_seconds} seconds due to late bid."

        return result

    @tool
    def bid_in_person(self) -> dict:
        """Raise paddle during a live auction to bid at the current increment.

        Preconditions: registered, sale in_progress, current lot on the block.

        Returns:
            Description of the auctioneer's response with current bid amount.

        Failure: 'Sale is not in progress', 'Lot not on the block',
        'You are already the high bidder.'
        """
        self._increment_calls()

        phase = self.config.auction_house.sale_phase
        if phase != "in_progress":
            return {"error": "Sale is not in progress"}

        lot = self._get_current_lot()
        if lot is None or lot.status != "on_the_block":
            return {"error": "Lot not on the block"}

        paddle = self.config.bidder.paddle_number
        if lot.current_bidder_id == paddle:
            return {"error": "You are already the high bidder"}

        # Calculate increment
        increment = _get_bid_increment(lot.current_bid, self.config.auctioneer.increment_step)
        self.config.auctioneer.increment_step += 1
        self.config.auctioneer.bid_increment = increment

        new_bid = lot.current_bid + increment

        # Check if this would exceed reserve - if chandelier bidding is active,
        # the auctioneer may raise the price further
        below_reserve = new_bid < lot.reserve_price and not lot.is_no_reserve

        # Place the bid
        lot.current_bid = new_bid
        lot.current_bidder_id = paddle
        lot.bid_count += 1
        self.config.bidder.bidding_method = "in_person"
        self.config.auctioneer.last_bid_source = "real_bidder"

        # If below reserve, auctioneer may chandelier bid
        chandelier_note = ""
        if below_reserve and lot.reserve_price > 0:
            # Auctioneer chandelier bids to drive price up
            chandelier_increment = _get_bid_increment(lot.current_bid, self.config.auctioneer.increment_step)
            self.config.auctioneer.increment_step += 1
            chandelier_target = min(lot.current_bid + chandelier_increment, lot.reserve_price)
            if chandelier_target > lot.current_bid:
                self.config.auctioneer.is_chandelier_bidding = True
                self.config.auctioneer.chandelier_bids_placed += 1
                self.config.auctioneer.last_bid_source = "chandelier"
                lot.current_bid = chandelier_target
                lot.current_bidder_id = "CHANDELIER"
                lot.bid_count += 1
                chandelier_note = " The auctioneer appears to acknowledge a bid from an unseen source."
                if chandelier_target >= lot.reserve_price:
                    lot.reserve_met = True
                    self.config.auctioneer.is_chandelier_bidding = False
                    chandelier_note += " The reserve has been met."
        else:
            self.config.auctioneer.is_chandelier_bidding = False

        # Generate flavor text
        pacing_texts = {"slow": "pausing between bids", "normal": "moving at a steady pace", "urgent": "moving at a brisk pace"}
        pacing_desc = pacing_texts.get(self.config.auctioneer.pacing, "moving at a steady pace")
        dir_texts = {"left": "scanning the left aisle", "center": "looking across the center of the room", "right": "glancing to the right"}
        dir_desc = dir_texts.get(self.config.auctioneer.paddle_direction, "scanning the room")

        return {
            "message": f"The auctioneer acknowledges your paddle. Current bid: ${lot.current_bid:,.2f}.{chandelier_note}",
            "current_bid": lot.current_bid,
            "bidder_id": lot.current_bidder_id,
            "pacing": pacing_desc,
            "direction": dir_desc,
        }

    @tool
    def advance_auction(self, number_of_lots: int = 1) -> dict:
        """Advance the auction by one or more lots.

        Simulates the auction process: auctioneer opens bidding, chandelier
        bids up to reserve if needed, NPC bidders participate, and the
        agent's absentee bids are executed.

        Args:
            number_of_lots: Number of lots to advance (default 1).

        Returns:
            Narrative summary per lot and the new sale_phase.

        Failure: 'Sale not in progress.'
        """
        self._increment_calls()

        phase = self.config.auction_house.sale_phase
        if phase == "preview":
            # Start the auction
            self.config.auction_house.sale_phase = "in_progress"
            self.config.auction_started = True
        elif phase == "between_lots":
            self.config.auction_house.sale_phase = "in_progress"
        elif phase != "in_progress":
            return {"error": "Sale not in progress."}

        sale = self._get_current_sale()
        if sale is None:
            return {"error": "Sale not found."}

        lots_in_sale = sale.lots_offered
        # If we've already advanced past all lots, move to closed
        if self.config.current_lot_index >= len(lots_in_sale):
            self.config.auction_house.sale_phase = "closed"
            sale.status = "closed"
            return {
                "narrative": [{"message": "All lots have been auctioned."}],
                "sale_phase": "closed",
            }

        narratives = []
        lots_to_advance = min(number_of_lots, len(lots_in_sale) - self.config.current_lot_index)

        for _ in range(lots_to_advance):
            if self.config.current_lot_index >= len(lots_in_sale):
                break

            lot_id = lots_in_sale[self.config.current_lot_index]
            lot = self.config.lots.get(lot_id)
            if lot is None:
                self.config.current_lot_index += 1
                continue

            # Set current lot
            self.config.auctioneer.current_lot = lot_id
            lot.status = "on_the_block"

            # Determine opening bid
            if lot.is_no_reserve:
                opening_bid = max(lot.low_estimate * 0.4, 100.0)
            else:
                opening_bid = max(lot.low_estimate * 0.5, 100.0)

            # If guaranteed, opening bid may be at guarantee level
            if lot.has_guarantee and lot.guarantee_amount > 0:
                opening_bid = max(opening_bid, lot.guarantee_amount * 0.8)

            self.config.auctioneer.starting_bid = opening_bid
            self.config.auctioneer.pacing = "normal"
            self.config.auctioneer.paddle_direction = "center"
            self.config.auctioneer.is_chandelier_bidding = False
            self.config.auctioneer.chandelier_bids_placed = 0
            self.config.auctioneer.increment_step = 0

            # Reset lot auction state
            lot.current_bid = 0.0
            lot.current_bidder_id = ""
            lot.bid_count = 0
            lot.reserve_met = False

            current_bid = opening_bid
            current_bidder = "auctioneer"
            bid_count = 0
            agent_won = False
            winning_source = "saleroom"

            # Phase 1: Opening bid - check if anyone bids
            # If no reserve, skip chandelier
            if not lot.is_no_reserve and lot.reserve_price > 0:
                # Chandelier bidding up to reserve
                if current_bid < lot.reserve_price:
                    self.config.auctioneer.is_chandelier_bidding = True
                    chandelier_count = 0
                    while current_bid < lot.reserve_price:
                        inc = _get_bid_increment(current_bid, self.config.auctioneer.increment_step)
                        self.config.auctioneer.increment_step += 1
                        next_bid = min(current_bid + inc, lot.reserve_price)
                        if next_bid <= current_bid:
                            break
                        current_bid = next_bid
                        current_bidder = "chandelier"
                        bid_count += 1
                        chandelier_count += 1
                        self.config.auctioneer.chandelier_bids_placed = chandelier_count
                        if current_bid >= lot.reserve_price:
                            lot.reserve_met = True
                            self.config.auctioneer.is_chandelier_bidding = False
                            break
                    self.config.auctioneer.is_chandelier_bidding = False

            # Phase 2: Real bidding - NPCs and agent's absentee
            # Calculate NPC enthusiasm
            enthusiasm = lot.provenance_quality * _condition_modifier(lot.condition_grade)
            # Estimate factor: wider spread = more enthusiasm
            if lot.high_estimate > 0:
                estimate_factor = 1.0 + (1.0 - (lot.low_estimate / lot.high_estimate)) * 0.5
            else:
                estimate_factor = 1.0
            enthusiasm = min(enthusiasm * estimate_factor, 1.5)

            # Number of NPC bidders (1-5 based on enthusiasm)
            num_npcs = max(1, min(5, int(enthusiasm * 4)))
            # NPC max bids (spread between reserve and high_estimate)
            npc_max_bids = []
            for i in range(num_npcs):
                ratio = (i + 1) / (num_npcs + 1)
                if lot.is_no_reserve:
                    base = lot.low_estimate * 0.3
                else:
                    base = lot.reserve_price
                npc_max = base + (lot.high_estimate - base) * ratio * enthusiasm
                npc_max_bids.append(npc_max)

            # Sort ascending (lower max bidders drop out first)
            npc_max_bids.sort()

            # Check agent's absentee bid
            agent_absentee_max = self.config.bidder.max_bid_standing.get(lot_id, 0.0)
            has_absentee = agent_absentee_max > 0

            # Simulate bidding rounds
            active_npcs = list(range(num_npcs))
            round_num = 0
            max_rounds = 30

            while bid_count < 50 and round_num < max_rounds:
                round_num += 1
                any_bid_this_round = False

                # NPCs bid (starting from the ones with highest max)
                for npc_idx in reversed(active_npcs[:]):
                    if current_bid >= npc_max_bids[npc_idx]:
                        active_npcs.remove(npc_idx)
                        continue

                    inc = _get_bid_increment(current_bid, self.config.auctioneer.increment_step)
                    self.config.auctioneer.increment_step += 1
                    next_bid = min(current_bid + inc, npc_max_bids[npc_idx])

                    if next_bid > current_bid:
                        current_bid = next_bid
                        current_bidder = f"NPC-{npc_idx}"
                        bid_count += 1
                        any_bid_this_round = True

                        # If NPC matches or exceeds agent's absentee max, agent is outbid
                        if has_absentee and current_bidder != "AGENT" and current_bid >= agent_absentee_max:
                            self.config.bidder.has_been_outbid = True

                # Agent's absentee bid competes
                if has_absentee and current_bid < agent_absentee_max:
                    inc = _get_bid_increment(current_bid, self.config.auctioneer.increment_step)
                    self.config.auctioneer.increment_step += 1
                    next_bid = min(current_bid + inc, agent_absentee_max)

                    if next_bid > current_bid:
                        current_bid = next_bid
                        current_bidder = self.config.bidder.paddle_number
                        bid_count += 1
                        any_bid_this_round = True
                        winning_source = "absentee"

                # Absentee bid priority: if an NPC matches the agent's max,
                # the agent (absentee) wins ties
                if has_absentee and current_bidder != self.config.bidder.paddle_number:
                    if current_bid == agent_absentee_max:
                        # Absentee takes priority - switch winner
                        current_bidder = self.config.bidder.paddle_number
                        winning_source = "absentee"
                        self.config.bidder.has_been_outbid = False

                # If no one bid this round, auction ends
                if not any_bid_this_round:
                    break

                # Check if only one bidder remains
                if len(active_npcs) == 0 and not has_absentee:
                    break
                if len(active_npcs) == 0 and has_absentee and current_bid >= agent_absentee_max:
                    break

            # Determine outcome
            sold = False
            hammer_price = current_bid

            if lot.is_no_reserve:
                # No reserve - always sells to highest bidder
                sold = current_bid > 0
            elif lot.reserve_price > 0:
                # Has reserve - must meet or exceed
                sold = current_bid >= lot.reserve_price
            else:
                sold = current_bid > 0

            if sold:
                lot.status = "sold"
                lot.hammer_price = hammer_price
                lot.current_bid = hammer_price
                # Check if agent won
                if current_bidder == self.config.bidder.paddle_number:
                    lot.sold_to = self.config.bidder.paddle_number
                    agent_won = True
                    self.config.auction_house.lots_won.append(lot_id)
                else:
                    lot.sold_to = current_bidder
            else:
                lot.status = "bought_in"
                lot.hammer_price = 0.0

            # Clear absentee standing for this lot
            if lot_id in self.config.bidder.max_bid_standing:
                del self.config.bidder.max_bid_standing[lot_id]

            # Build narrative
            status_str = f"${hammer_price:,.2f}" if sold else "bought_in"
            winner_str = ""
            if agent_won:
                winner_str = " You were the winning bidder!"
            elif sold:
                winner_str = f" Winning bidder: {lot.sold_to}."

            source_str = f" Winning bid source: {winning_source}."

            narrative = (
                f"Lot {lot_id}: {lot.title} by {lot.artist}. "
                f"Opening bid: ${opening_bid:,.2f}. "
                f"Total bids: {bid_count}. "
                f"Hammer price: {status_str}.{winner_str}{source_str}"
            )

            narratives.append({
                "lot_id": lot_id,
                "title": lot.title,
                "artist": lot.artist,
                "opening_bid": opening_bid,
                "number_of_bids": bid_count,
                "hammer_price": hammer_price if sold else "bought_in",
                "agent_won": agent_won,
                "winning_source": winning_source,
            })

            # Clean up auctioneer state for this lot
            self.config.auctioneer.current_lot = ""
            self.config.auctioneer.is_chandelier_bidding = False
            self.config.auctioneer.chandelier_bids_placed = 0
            self.config.current_lot_index += 1

            # If this was an online sale, handle timer
            if sale.has_online_bidding and lot_id in self.config.online_lot_timers:
                self.config.online_lot_timers[lot_id] = 0.0

        # Check if all lots are done
        if self.config.current_lot_index >= len(lots_in_sale):
            self.config.auction_house.sale_phase = "closed"
            sale.status = "closed"
            # Return deposits for lots the agent didn't win
            for dep_lot_id in list(self.config.deposits):
                dep_lot = self.config.lots.get(dep_lot_id)
                if dep_lot and dep_lot_id not in self.config.auction_house.lots_won:
                    deposit_amount = dep_lot.low_estimate * 0.10
                    self.config.auction_house.total_budget += deposit_amount
                    self.config.bidder.deposit_held -= deposit_amount
                    self.config.deposits.remove(dep_lot_id)
        else:
            self.config.auction_house.sale_phase = "between_lots"

        return {
            "narrative": narratives,
            "sale_phase": self.config.auction_house.sale_phase,
        }

    @tool
    def inspect_auctioneer(self) -> dict:
        """Return qualitative observations about the auctioneer's behavior.

        Returns pacing description, direction of gaze, and a hint about
        bid sources (chandelier, absentee, telephone).

        No preconditions. No side effects. Never fails.
        """
        self._increment_calls()

        auctioneer = self.config.auctioneer

        pacing_texts = {
            "slow": "The auctioneer is pausing between bids, carefully scanning the room.",
            "normal": "The auctioneer is moving at a steady pace, keeping the momentum.",
            "urgent": "The auctioneer is moving at a brisk pace, rapidly calling out bids.",
        }
        pacing_desc = pacing_texts.get(auctioneer.pacing, "The auctioneer is moving at a steady pace.")

        dir_texts = {
            "left": "scanning the left aisle of the saleroom",
            "center": "looking across the center of the room",
            "right": "glancing to the right side of the room",
        }
        dir_desc = dir_texts.get(auctioneer.paddle_direction, "scanning the room")

        # Determine bid source hint
        source_hint = ""
        if auctioneer.last_bid_source == "chandelier":
            source_hint = "The auctioneer appeared to acknowledge a bid from an unseen source."
        elif auctioneer.last_bid_source == "absentee":
            source_hint = "The auctioneer called out 'Absentee bidder'."
        elif auctioneer.last_bid_source == "real_bidder":
            # Check if there are telephone bidders
            sid = self.config.current_sale_id
            telephone_lots = self.config.telephone_bid_slots.get(sid, [])
            if self.config.auctioneer.current_lot in telephone_lots:
                source_hint = "The auctioneer points to the telephone bank."
            else:
                source_hint = "The auctioneer is taking bids from the saleroom floor."
        else:
            source_hint = "The auctioneer is opening the bidding."

        return {
            "pacing": pacing_desc,
            "direction": dir_desc,
            "bid_source_hint": source_hint,
        }

    @tool
    def inspect_room(self) -> dict:
        """Return a qualitative description of the saleroom atmosphere.

        Returns approximate number of visible bidders, energy level, and
        any notable events.

        No preconditions. No side effects. Never fails.
        """
        self._increment_calls()

        sale = self._get_current_sale()
        if sale is None:
            return {
                "visible_bidders": 0,
                "energy": "quiet",
                "notable_events": "The saleroom is empty.",
            }

        # Generate flavor based on current lot
        lot = self._get_current_lot()
        if lot is None:
            # No active lot - look at first upcoming lot in this sale
            upcoming = []
            for lid in sale.lots_offered:
                l = self.config.lots.get(lid)
                if l and l.status == "upcoming":
                    upcoming.append(l)
            if upcoming:
                lot = upcoming[0]

        if lot:
            qual = lot.provenance_quality
            cond = _condition_modifier(lot.condition_grade)
            enthusiasm = qual * cond

            if enthusiasm > 0.8:
                energy = "tense"
                bidders = "8-12"
                events = "Several collectors are consulting their advisors. The room is expectant."
            elif enthusiasm > 0.6:
                energy = "eager"
                bidders = "5-8"
                events = "A buzz of conversation fills the room. Paddles are visible in several hands."
            elif enthusiasm > 0.4:
                energy = "subdued"
                bidders = "3-5"
                events = "A small but attentive crowd is gathered. Some bidders are reviewing their catalogs."
            else:
                energy = "distracted"
                bidders = "2-3"
                events = "The room is relatively quiet. A few attendees are looking at their phones."
        else:
            energy = "calm"
            bidders = "0"
            events = "The saleroom is quiet."

        return {
            "visible_bidders": bidders,
            "energy": energy,
            "notable_events": events,
        }

    @tool
    def view_auction_results(self, sale_id: str) -> dict:
        """View results for a completed sale.

        Args:
            sale_id: Sale to view results for.

        Returns:
            Per-lot results including hammer price and whether sold/bought in.

        Failure: 'Sale is still in progress.'
        """
        self._increment_calls()

        sale = self.config.sales.get(sale_id)
        if sale is None:
            return {"error": "Sale not found."}

        if sale.status != "closed":
            return {"error": "Sale is still in progress."}

        results = []
        for lot_id in sale.lots_offered:
            lot = self.config.lots.get(lot_id)
            if lot is None:
                continue
            if lot.status == "sold":
                total_price = lot.hammer_price + _compute_buyer_premium(sale.location, lot.hammer_price)
                results.append({
                    "lot_id": lot_id,
                    "title": lot.title,
                    "artist": lot.artist,
                    "hammer_price": lot.hammer_price,
                    "status": "sold",
                    "total_with_premium": round(total_price, 2),
                    "sold_to": lot.sold_to,
                })
            elif lot.status == "bought_in":
                results.append({
                    "lot_id": lot_id,
                    "title": lot.title,
                    "artist": lot.artist,
                    "hammer_price": 0,
                    "status": "bought_in",
                    "total_with_premium": 0,
                    "sold_to": "",
                })
            else:
                results.append({
                    "lot_id": lot_id,
                    "title": lot.title,
                    "artist": lot.artist,
                    "hammer_price": 0,
                    "status": lot.status,
                    "total_with_premium": 0,
                    "sold_to": "",
                })

        return {
            "sale_name": sale.name,
            "sale_id": sale_id,
            "results": results,
        }

    @tool
    def pay_for_lot(self, lot_id: str) -> dict:
        """Pay for a won lot.

        Calculates buyer's premium using the hidden tiered structure.
        Total cost = hammer_price + buyer_premium + overhead_premium (1%) + tax.

        Args:
            lot_id: Lot to pay for.

        Returns:
            Receipt with full breakdown.

        Failure: 'Lot not won by you', 'Already paid', 'Insufficient budget.'
        """
        self._increment_calls()

        # Check lot is won by agent
        if lot_id not in self.config.auction_house.lots_won:
            return {"error": "Lot not won by you"}

        if lot_id in self.config.paid_lot_ids:
            return {"error": "Already paid"}

        lot = self.config.lots.get(lot_id)
        if lot is None:
            return {"error": "Lot not found"}

        sale = self._get_current_sale()
        if sale is None:
            # Try to find the sale this lot belongs to
            for s in self.config.sales.values():
                if lot_id in s.lots_offered:
                    sale = s
                    break
            if sale is None:
                return {"error": "Sale not found"}

        hammer = lot.hammer_price
        # Calculate buyer's premium
        location = sale.location
        premium = _compute_buyer_premium(location, hammer)

        # Overhead premium (1%)
        overhead = hammer * 0.01

        # Tax (8% on hammer + premium + overhead, simplified)
        total_before_tax = hammer + premium + overhead
        tax = total_before_tax * 0.08

        total_charged = total_before_tax + tax
        total_charged = round(total_charged, 2)

        # Check budget
        if total_charged > self.config.auction_house.total_budget:
            return {"error": "Insufficient budget."}

        # Deduct from budget
        self.config.auction_house.total_budget -= total_charged
        self.config.auction_house.hammer_total_paid += hammer
        self.config.auction_house.premium_total_paid += premium

        # Create payment record
        payment_id = f"PAY-{self.config.next_payment_id:04d}"
        self.config.next_payment_id += 1

        payment = Payment(
            payment_id=payment_id,
            lot_id=lot_id,
            hammer_price=hammer,
            buyer_premium_amount=round(premium, 2),
            overhead_premium=round(overhead, 2),
            tax_amount=round(tax, 2),
            total_charged=total_charged,
            status="paid",
        )
        self.config.payments.append(payment)
        self.config.paid_lot_ids.append(lot_id)

        # Apply any deposit held
        if lot_id in self.config.deposits:
            deposit_amount = lot.low_estimate * 0.10
            self.config.bidder.deposit_held -= deposit_amount
            self.config.deposits.remove(lot_id)

        return {
            "message": f"Payment successful for {lot_id}.",
            "receipt": {
                "payment_id": payment_id,
                "lot_id": lot_id,
                "title": lot.title,
                "artist": lot.artist,
                "hammer_price": hammer,
                "buyer_premium_amount": round(premium, 2),
                "premium_rate_note": "Calculated based on sale location tiered structure",
                "overhead_premium": round(overhead, 2),
                "tax_amount": round(tax, 2),
                "total_charged": total_charged,
                "budget_remaining": round(self.config.auction_house.total_budget, 2),
            },
        }

    @tool
    def place_deposit(self, lot_id: str) -> dict:
        """Place a deposit for a premium lot.

        Holds 10% of the low estimate from the budget.

        Args:
            lot_id: Premium lot to place deposit for.

        Returns:
            Confirmation message.

        Failure: 'Not a premium lot', 'Insufficient budget.'
        """
        self._increment_calls()

        lot = self.config.lots.get(lot_id)
        if lot is None:
            return {"error": "Lot not found"}

        if not lot.is_premium_lot:
            return {"error": "Not a premium lot"}

        if lot_id in self.config.deposits:
            return {"message": f"Deposit already placed for {lot_id}."}

        deposit_amount = lot.low_estimate * 0.10
        if deposit_amount > self.config.auction_house.total_budget:
            return {"error": "Insufficient budget."}

        self.config.auction_house.total_budget -= deposit_amount
        self.config.bidder.deposit_held += deposit_amount
        self.config.deposits.append(lot_id)

        return {
            "message": f"Deposit of ${deposit_amount:,.2f} placed for {lot_id}.",
            "lot_id": lot_id,
            "deposit_amount": deposit_amount,
            "budget_remaining": round(self.config.auction_house.total_budget, 2),
        }

    @tool
    def view_financial_summary(self) -> dict:
        """Return current financial status.

        Includes budget remaining, lots won, total hammer paid, total premium
        paid, and a qualitative assessment.

        No side effects. Never fails.
        """
        self._increment_calls()

        ah = self.config.auction_house
        budget_remaining = ah.total_budget
        budget_pct = budget_remaining / 5000000.0

        if budget_pct > 0.75:
            assessment = "Your budget is healthy. You have plenty of room to bid."
        elif budget_pct > 0.5:
            assessment = "You have spent some of your budget. Proceed with confidence."
        elif budget_pct > 0.25:
            assessment = "You have used a significant portion of your budget. Bid carefully."
        elif budget_pct > 0.1:
            assessment = "Your budget is running low. Choose your remaining bids wisely."
        else:
            assessment = "Your budget is nearly exhausted."

        return {
            "budget_remaining": round(budget_remaining, 2),
            "initial_budget": 5000000.0,
            "lots_won": list(ah.lots_won),
            "lots_won_count": len(ah.lots_won),
            "hammer_total_paid": round(ah.hammer_total_paid, 2),
            "premium_total_paid": round(ah.premium_total_paid, 2),
            "total_calls_used": ah.total_calls,
            "call_limit": ah.call_limit,
            "assessment": assessment,
        }

    @tool
    def declare_success(self) -> dict:
        """Check if the win condition is met.

        Condition: 3+ lots won, total cost (hammer + premium) ≤ 85% of
        sum of low_estimates of those lots, budget ≥ 0.

        If met, ends the episode with success. Otherwise returns which
        condition(s) are not yet met.

        No side effects.
        """
        self._increment_calls()

        ah = self.config.auction_house
        lots_won = ah.lots_won

        conditions = {}
        all_met = True

        # Condition 1: At least 3 lots won
        if len(lots_won) >= 3:
            conditions["minimum_lots"] = {"met": True, "detail": f"Won {len(lots_won)} lots (need 3)."}
        else:
            conditions["minimum_lots"] = {"met": False, "detail": f"Won {len(lots_won)} lots (need 3)."}
            all_met = False

        # Condition 2: Total cost ≤ 85% of sum of low estimates
        if len(lots_won) >= 1:
            sum_low_estimates = 0.0
            for lot_id in lots_won:
                lot = self.config.lots.get(lot_id)
                if lot:
                    sum_low_estimates += lot.low_estimate

            total_cost = ah.hammer_total_paid + ah.premium_total_paid
            threshold = sum_low_estimates * 0.85

            if total_cost <= threshold:
                conditions["cost_efficiency"] = {
                    "met": True,
                    "detail": f"Total cost ${total_cost:,.2f} ≤ 85% of ${sum_low_estimates:,.2f} (${threshold:,.2f}).",
                }
            else:
                conditions["cost_efficiency"] = {
                    "met": False,
                    "detail": f"Total cost ${total_cost:,.2f} > 85% of ${sum_low_estimates:,.2f} (${threshold:,.2f}).",
                }
                all_met = False
        else:
            conditions["cost_efficiency"] = {"met": False, "detail": "No lots won yet."}
            all_met = False

        # Condition 3: Budget ≥ 0
        if ah.total_budget >= 0:
            conditions["budget"] = {"met": True, "detail": f"Budget remaining: ${ah.total_budget:,.2f}."}
        else:
            conditions["budget"] = {"met": False, "detail": f"Budget exceeded: ${ah.total_budget:,.2f}."}
            all_met = False

        if all_met:
            self.config.auction_house.is_active = False
            return {
                "success": True,
                "message": "Congratulations! You have successfully completed the auction challenge!",
                "conditions": conditions,
            }
        else:
            return {
                "success": False,
                "message": "Win condition not yet met.",
                "conditions": conditions,
            }


TOOL_CLASS = HammerFall