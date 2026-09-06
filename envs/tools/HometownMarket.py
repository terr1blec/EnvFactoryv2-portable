import hashlib
import math
from datetime import datetime, timedelta
from typing import Dict, List, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Reference data
# ---------------------------------------------------------------------------

CONDITIONS = [
    "New",
    "Used - Like New",
    "Used - Good",
    "Used - Fair",
    "Refurbished",
    "Open box",
]

CATEGORY_TREE = [
    {"name": "Lawn & Garden Equipment", "category_id": None},
    {"name": "Rotary Mowers/Shredders", "category_id": None},
    {"name": "Riding Lawn Mowers", "category_id": 1170},
    {"name": "Walk-Behind Lawn Mowers", "category_id": 1190},
    {"name": "Tractors", "category_id": 4},
    {"name": "Farm Parts & Supplies", "category_id": None},
    {"name": "Tractor Parts", "category_id": None},
    {"name": "Power Units", "category_id": None},
    {"name": "Generators", "category_id": None},
    {"name": "Shop Supplies & Tools", "category_id": None},
    {"name": "ATVs/UTVs/Motorcycles", "category_id": None},
    {"name": "Lawn & Garden", "category_id": None},
]

TOWNS = [
    {"town": "Norfolk", "county": "Madison", "zip": "68701", "distance": 0, "lat": 42.0283, "lon": -97.4169},
    {"town": "Hoskins", "county": "Wayne", "zip": "68740", "distance": 11, "lat": 42.116, "lon": -97.306},
    {"town": "Pierce", "county": "Pierce", "zip": "68767", "distance": 16, "lat": 42.199, "lon": -97.527},
    {"town": "Madison", "county": "Madison", "zip": "68748", "distance": 8, "lat": 41.828, "lon": -97.457},
    {"town": "Battle Creek", "county": "Madison", "zip": "68715", "distance": 14, "lat": 41.943, "lon": -97.599},
    {"town": "Wayne", "county": "Wayne", "zip": "68787", "distance": 21, "lat": 42.230, "lon": -97.018},
    {"town": "Stanton", "county": "Stanton", "zip": "68779", "distance": 24, "lat": 41.950, "lon": -97.224},
    {"town": "Tilden", "county": "Madison", "zip": "68781", "distance": 26, "lat": 42.047, "lon": -97.834},
    {"town": "Osmond", "county": "Pierce", "zip": "68765", "distance": 26, "lat": 42.359, "lon": -97.598},
    {"town": "Plainview", "county": "Pierce", "zip": "68769", "distance": 31, "lat": 42.352, "lon": -97.790},
    {"town": "Neligh", "county": "Antelope", "zip": "68756", "distance": 33, "lat": 42.128, "lon": -98.030},
    {"town": "Creighton", "county": "Knox", "zip": "68729", "distance": 44, "lat": 42.467, "lon": -97.908},
    {"town": "Saint Edward", "county": "Boone", "zip": "68660", "distance": 45, "lat": 41.572, "lon": -97.865},
    {"town": "Albion", "county": "Boone", "zip": "68620", "distance": 48, "lat": 41.691, "lon": -98.004},
    {"town": "Bloomfield", "county": "Knox", "zip": "68718", "distance": 50, "lat": 42.599, "lon": -97.646},
    {"town": "Wausa", "county": "Knox", "zip": "68786", "distance": 52, "lat": 42.499, "lon": -97.541},
    {"town": "Randolph", "county": "Cedar", "zip": "68771", "distance": 54, "lat": 42.378, "lon": -97.355},
    {"town": "Columbus", "county": "Platte", "zip": "68601", "distance": 55, "lat": 41.430, "lon": -97.368},
    {"town": "Hartington", "county": "Cedar", "zip": "68739", "distance": 56, "lat": 42.622, "lon": -97.264},
    {"town": "O'Neill", "county": "Holt", "zip": "68763", "distance": 57, "lat": 42.457, "lon": -98.648},
]

STATE_FULL = {"NE": "Nebraska", "IA": "Iowa", "SD": "South Dakota"}

AUCTION_INFO = (
    "First 2 items close at 9:00 AM CDT each 2 items following closing at 1 minute intervals there after "
    "unless time extends. Each bid during the extension period extends the auction by 5 minutes. This is an "
    "unreserved online only internet auction event. Each piece will sell without reserve to the highest bidder."
)

DEFAULT_QUICK_REPLY = "Is this available?"


# ---------------------------------------------------------------------------
# Database schema
# ---------------------------------------------------------------------------

class Location(BaseModel):
    """A listing's geographic location."""
    town: str = Field(..., description="Town name")
    county: str = Field(..., description="County name")
    state: str = Field(default="NE", description="State abbreviation")
    zip: str = Field(..., description="ZIP code")
    lat: float = Field(..., description="Latitude")
    lon: float = Field(..., description="Longitude")
    distance_miles: float = Field(..., ge=0, description="Straight-line distance from Norfolk")


class EngineDetail(BaseModel):
    """Vintage small-engine detail for a listing."""
    make: str = Field(..., description="Engine make")
    model: str = Field(..., description="Engine model")
    hp: float = Field(..., ge=0, description="Horsepower")
    runs: bool = Field(..., description="Whether the engine runs")
    notes: str = Field(default="", description="Engine notes")


class Listing(BaseModel):
    """A sellable item: a Facebook Marketplace post or the base record of an auction lot."""
    id: str = Field(..., description="Unique listing id, e.g. lst_1042")
    source: str = Field(..., description="marketplace or auction")
    title: str = Field(..., min_length=1, max_length=200, description="Listing title")
    description: str = Field(default="", description="Free-text description")
    price_cents: int = Field(..., ge=0, description="Price in cents; 0 means free")
    condition: str = Field(default="Used - Good", description="FB Marketplace condition")
    category: str = Field(..., description="Category path, e.g. Lawn & Garden > Outdoor Power Equipment")
    brand: Optional[str] = Field(default=None, description="Make/brand facet")
    model: Optional[str] = Field(default=None, description="Model string")
    year: Optional[int] = Field(default=None, description="Manufacture year")
    engine: Optional[EngineDetail] = Field(default=None, description="Vintage small-engine detail")
    hours: Optional[int] = Field(default=None, ge=0, description="Meter hours")
    location: Location = Field(..., description="Location")
    seller_id: str = Field(..., description="Owning user id")
    posted_at: str = Field(..., description="ISO-8601 posted timestamp")
    status: str = Field(default="active", description="active, sold, or removed")
    image_urls: List[str] = Field(default_factory=list, max_length=10, description="Photo URLs")
    url: Optional[str] = Field(default=None, description="Canonical listing URL")
    meetup_preference: str = Field(default="Public meetup", description="Meetup preference")
    delivery_method: str = Field(default="Local pickup", description="Delivery method")


class AuctionLot(BaseModel):
    """Auction-specific extension of a listing carrying BigIron/AuctionTime lot-card fields."""
    listing_id: str = Field(..., description="FK to the base listing")
    auction_id: str = Field(..., description="BigIron auction slug, e.g. Aug_25_2026_9A")
    lot_id: str = Field(..., description="Lot code, e.g. KN6051")
    listing_provider: str = Field(default="", description="Auction house/provider name")
    opening_bid_cents: int = Field(..., ge=0, description="Starting bid in cents")
    current_bid_cents: int = Field(..., ge=0, description="Current leading bid in cents")
    bid_count: int = Field(default=0, ge=0, description="Number of accepted bids")
    min_increment_cents: int = Field(..., ge=0, description="Minimum raise from the increment ladder")
    closing_at: str = Field(..., description="ISO-8601 close time")
    soft_close_minutes: int = Field(default=5, ge=3, le=5, description="Soft-close extension minutes")
    buyer_premium_pct: float = Field(default=10.0, description="Buyer's premium percent")
    buyer_premium_max_cents: int = Field(default=100000, ge=0, description="Premium cap in cents")
    lot_state: str = Field(default="open", description="upcoming, open, sold, or passed")
    high_bidder_state: Optional[str] = Field(default=None, description="US state of the current leader")
    ring: Optional[int] = Field(default=None, description="BigIron ring number")
    increment_override_cents: Optional[int] = Field(default=None, ge=0, description="Per-auction increment override")
    opens_at: Optional[str] = Field(default=None, description="ISO-8601 opening time for upcoming lots")


class User(BaseModel):
    """Buyer/seller identity."""
    id: str = Field(..., description="User id, e.g. usr_steven")
    name: str = Field(..., description="Display name")
    town: str = Field(..., description="Home town")
    county: str = Field(..., description="Home county")
    role: str = Field(default="both", description="buyer, seller, or both")
    seller_type: str = Field(default="Private seller", description="Private seller, Dealer, or Auction house")
    rating: float = Field(..., ge=0.0, le=5.0, description="Seller rating 0..5")
    response_rate_pct: int = Field(..., ge=0, le=100, description="Message response rate percent")
    response_time_minutes: int = Field(..., ge=0, description="Simulated reply delay in minutes")
    member_since: str = Field(..., description="Membership date")
    is_verified: bool = Field(default=False, description="Profile confirmation badge")
    state: str = Field(default="NE", description="US state abbreviation")
    is_registered_bidder: bool = Field(default=False, description="Whether the user may place bids")


class Conversation(BaseModel):
    """One thread per buyer/listing pair."""
    id: str = Field(..., description="Conversation id, e.g. conv_301")
    listing_id: str = Field(..., description="FK to listing")
    buyer_id: str = Field(..., description="FK to buyer user")
    seller_id: str = Field(..., description="FK to seller user")
    created_at: str = Field(..., description="ISO-8601 creation time")
    last_message_at: Optional[str] = Field(default=None, description="ISO-8601 latest message time")
    unread_count: int = Field(default=0, ge=0, description="Unread messages for the viewer")
    status: str = Field(default="open", description="open or closed")
    read_at: Optional[str] = Field(default=None, description="ISO-8601 read watermark")


class Message(BaseModel):
    """A single message in a conversation (Messenger webhook/Send API shape)."""
    mid: str = Field(..., description="Messenger-style message id")
    conversation_id: str = Field(..., description="FK to conversation")
    sender_id: str = Field(..., description="FK to the sending user")
    text: str = Field(..., min_length=1, max_length=2000, description="Message text")
    quick_reply_payload: Optional[str] = Field(default=None, description="Quick-reply payload")
    sent_at: str = Field(..., description="ISO-8601 send time")
    read_at: Optional[str] = Field(default=None, description="ISO-8601 read watermark")


class Inspection(BaseModel):
    """'Arrange to inspect' meetup appointment."""
    id: str = Field(..., description="Inspection id, e.g. insp_501")
    listing_id: str = Field(..., description="FK to listing")
    requester_id: str = Field(..., description="FK to the buyer requesting")
    seller_id: str = Field(..., description="FK to the listing seller")
    proposed_at: str = Field(..., description="ISO-8601 meetup time")
    location: str = Field(..., description="Meetup place")
    notes: str = Field(default="", description="Buyer notes")
    status: str = Field(default="pending", description="pending, confirmed, declined, cancelled, completed, or expired")
    created_at: str = Field(..., description="ISO-8601 creation time")


class WatchlistItem(BaseModel):
    """BigIron Watch+ / FB saved-listing membership."""
    user_id: str = Field(..., description="FK to the watching user")
    listing_id: str = Field(..., description="FK to the listing")
    saved_at: str = Field(..., description="ISO-8601 time saved")


class Bid(BaseModel):
    """An accepted hard or proxy max bid on an auction lot."""
    id: str = Field(..., description="Bid id")
    lot_id: str = Field(..., description="FK to auction_lot")
    bidder_id: str = Field(..., description="FK to the bidding user")
    amount_cents: int = Field(..., ge=0, description="Bid amount in cents")
    is_max_bid: bool = Field(default=False, description="true for proxy max bids")
    placed_at: str = Field(..., description="ISO-8601 placement time")
    status: str = Field(default="winning", description="winning/outbid/won/lost")
    bidder_state: str = Field(default="Nebraska", description="US state of the bidder")


class HometownMarketState(BaseModel):
    """Top-level scenario model holding the complete local-marketplace state."""
    current_time: str = Field(default="2026-08-25T08:00:00-05:00", description="Simulated clock")
    buyer_id: str = Field(default="usr_steven", description="Environment buyer user id")
    users: Dict[str, User] = Field(default_factory=dict, description="Users keyed by id")
    listings: Dict[str, Listing] = Field(default_factory=dict, description="Listings keyed by id")
    auction_lots: Dict[str, AuctionLot] = Field(default_factory=dict, description="Auction lots keyed by lot_id")
    conversations: Dict[str, Conversation] = Field(default_factory=dict, description="Conversations keyed by id")
    messages: Dict[str, Message] = Field(default_factory=dict, description="Messages keyed by mid")
    inspections: Dict[str, Inspection] = Field(default_factory=dict, description="Inspections keyed by id")
    watchlist: List[WatchlistItem] = Field(default_factory=list, description="Watchlist memberships")
    bids: List[Bid] = Field(default_factory=list, description="Accepted bids")
    next_conversation_seq: int = Field(default=1, ge=1, description="Conversation id counter")
    next_message_seq: int = Field(default=1, ge=1, description="Message id counter")
    next_inspection_seq: int = Field(default=1, ge=1, description="Inspection id counter")
    next_bid_seq: int = Field(default=1, ge=1, description="Bid id counter")


DATABASE_SCHEMA = [
    Location,
    EngineDetail,
    Listing,
    AuctionLot,
    User,
    Conversation,
    Message,
    Inspection,
    WatchlistItem,
    Bid,
    HometownMarketState,
]


# ---------------------------------------------------------------------------
# Environment class
# ---------------------------------------------------------------------------

class HometownMarket:
    """A local-marketplace API for vintage small-engine mowers around Norfolk and Hoskins, Nebraska."""

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = HometownMarketState(**config)
        self._seed()

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    def _parse_ts(self, value: str) -> datetime:
        parsed = datetime.fromisoformat(value)
        if parsed.tzinfo is None:
            current = datetime.fromisoformat(self.config.current_time)
            if current.tzinfo is not None:
                parsed = parsed.replace(tzinfo=current.tzinfo)
        return parsed

    def _fmt_dt(self, value: datetime) -> str:
        return value.isoformat()

    def _fmt_price(self, cents: int) -> str:
        if cents == 0:
            return "free"
        return "${:,}".format(cents // 100)

    def _state_name(self, user_id: str) -> str:
        user = self.config.users.get(user_id)
        abbr = user.state if user else "NE"
        return STATE_FULL.get(abbr, "Nebraska")

    def _distance_miles(self, lat1: float, lon1: float, lat2: float, lon2: float) -> float:
        radius = 3958.8
        p1 = math.radians(lat1)
        p2 = math.radians(lat2)
        dp = math.radians(lat2 - lat1)
        dl = math.radians(lon2 - lon1)
        a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
        return radius * 2 * math.asin(math.sqrt(a))

    def _resolve_town(self, town: str) -> Optional[dict]:
        needle = town.strip().lower().replace("'", "")
        for info in TOWNS:
            if info["town"].lower().replace("'", "") == needle:
                return info
        return None

    def _resolve_category(self, category: str) -> Optional[str]:
        c = str(category).strip()
        if c.isdigit():
            cid = int(c)
            for entry in CATEGORY_TREE:
                if entry["category_id"] == cid:
                    return entry["name"]
            return None
        cl = c.lower()
        for entry in CATEGORY_TREE:
            if entry["name"].lower() == cl:
                return entry["name"]
        return None

    def _category_matches(self, listing: Listing, cat_name: str) -> bool:
        parts = [s.strip() for s in listing.category.split(">")]
        return cat_name in parts

    def _increment_for(self, lot: AuctionLot) -> int:
        if lot.increment_override_cents is not None:
            return lot.increment_override_cents
        b = lot.current_bid_cents
        if b < 50000:
            return 2500
        if b < 100000:
            return 5000
        if b < 250000:
            return 10000
        if b < 500000:
            return 25000
        if b < 1000000:
            return 50000
        if b < 2500000:
            return 100000
        if b < 5000000:
            return 250000
        if b < 10000000:
            return 500000
        return 1000000

    def _lot_by_id(self, lot_id: str) -> Optional[AuctionLot]:
        return self.config.auction_lots.get(lot_id)

    def _lot_for_listing(self, listing_id: str) -> Optional[AuctionLot]:
        for lot in self.config.auction_lots.values():
            if lot.listing_id == listing_id:
                return lot
        return None

    def _conversation_for(self, listing_id: str) -> Optional[Conversation]:
        for conv in self.config.conversations.values():
            if conv.buyer_id == self.config.buyer_id and conv.listing_id == listing_id:
                return conv
        return None

    def _make_mid(self, conv_id: str, seq: int, sent_at: str) -> str:
        epoch_ms = int(self._parse_ts(sent_at).timestamp() * 1000)
        h = hashlib.md5(f"{conv_id}:{seq}:{sent_at}".encode("utf-8")).hexdigest()[:8]
        return f"mid.{epoch_ms}:{h}"

    def _cache_id(self, *parts) -> str:
        raw = "|".join(str(p) for p in parts) + "|" + self.config.current_time
        return hashlib.md5(raw.encode("utf-8")).hexdigest()[:20]

    def _add_watchlist(self, listing_id: str) -> None:
        for item in self.config.watchlist:
            if item.user_id == self.config.buyer_id and item.listing_id == listing_id:
                return
        self.config.watchlist.append(
            WatchlistItem(user_id=self.config.buyer_id, listing_id=listing_id, saved_at=self.config.current_time)
        )

    def _close_conversations(self, listing_id: str) -> None:
        for conv in self.config.conversations.values():
            if conv.listing_id == listing_id and conv.status == "open":
                conv.status = "closed"

    def _scripted_seller_reply(self, listing: Listing, seller: Optional[User], buyer_text: str) -> str:
        t = (buyer_text or "").lower()
        if "available" in t or "is this" in t:
            return f"Yep, still available. {self._fmt_price(listing.price_cents)} firm. Pickup in {listing.location.town}."
        if any(k in t for k in ["price", "$", "offer", "deal", "cash"]):
            disc = int(listing.price_cents * 0.85) // 100 * 100
            return f"Could do {self._fmt_price(disc)} cash if you come get it."
        if any(k in t for k in ["saturday", "sunday", "look", "inspect", "come", "see"]):
            return "Come look Saturday, it's in the shed off Highway 35."
        return f"Sure, it's still around. Let me know if you want to come look in {listing.location.town}."

    def _search_row(self, listing: Listing, dist: float) -> dict:
        row = {
            "posting_id": int(listing.id.rsplit("_", 1)[-1]),
            "title": listing.title,
            "price_usd": listing.price_cents // 100,
            "price_label": self._fmt_price(listing.price_cents),
            "location_label": f"{listing.location.town} ({listing.location.county} Co)",
            "subarea": listing.location.town.lower(),
            "lat": listing.location.lat,
            "lon": listing.location.lon,
            "posted_at_iso": listing.posted_at,
            "url": listing.url,
            "source": listing.source,
            "condition": listing.condition,
        }
        if listing.engine is not None:
            row["engine"] = listing.engine.model_dump()
        if listing.source == "auction":
            lot = self._lot_for_listing(listing.id)
            if lot is not None:
                row["current_bid"] = lot.current_bid_cents
                row["bid_count"] = lot.bid_count
                row["auction_end"] = lot.closing_at
        return row

    def _lot_card_dict(self, lot: AuctionLot, listing: Optional[Listing]) -> dict:
        return {
            "lot_id": lot.lot_id,
            "auction_id": lot.auction_id,
            "listing_id": lot.listing_id,
            "title": listing.title if listing else "",
            "description": listing.description if listing else "",
            "image_urls": listing.image_urls if listing else [],
            "listing_provider": lot.listing_provider,
            "location": listing.location.model_dump() if listing else None,
            "opening_bid_cents": lot.opening_bid_cents,
            "current_bid_cents": lot.current_bid_cents,
            "bid_count": lot.bid_count,
            "min_increment_cents": lot.min_increment_cents,
            "closing_at": lot.closing_at,
            "soft_close_minutes": lot.soft_close_minutes,
            "buyer_premium_pct": lot.buyer_premium_pct,
            "buyer_premium_max_cents": lot.buyer_premium_max_cents,
            "high_bidder_state": lot.high_bidder_state,
            "lot_state": lot.lot_state,
            "ring": lot.ring,
            "auction_info": AUCTION_INFO,
        }

    def _auction_row(self, lot: AuctionLot, listing: Listing) -> dict:
        img = listing.image_urls[0] if listing.image_urls else ""
        return {
            "lot_id": lot.lot_id,
            "imageUrl": img,
            "title": listing.title,
            "manufacturer": (listing.brand or "").upper(),
            "model": (listing.model or "").upper(),
            "year": str(listing.year) if listing.year is not None else "",
            "currentBidFormatted": self._fmt_price(lot.current_bid_cents),
            "bidCount": lot.bid_count,
            "auctionEndDate": lot.closing_at,
            "locationFormatted": f"{listing.location.town}, {STATE_FULL.get(listing.location.state, listing.location.state)}",
            "listingUrl": listing.url or f"https://www.auctiontime.com/listings/detail/{lot.lot_id}",
            "scrapedAt": self.config.current_time,
            "error": None,
        }

    def _recompute_lot_bids(self, lot: AuctionLot) -> None:
        active = [b for b in self.config.bids if b.lot_id == lot.lot_id and b.status in ("winning", "outbid")]
        lot.bid_count = len([b for b in self.config.bids if b.lot_id == lot.lot_id])
        if not active:
            return
        bidder_max: Dict[str, int] = {}
        for b in active:
            bidder_max[b.bidder_id] = max(bidder_max.get(b.bidder_id, 0), b.amount_cents)

        def earliest(bidder_id: str) -> str:
            return min((b.placed_at for b in active if b.bidder_id == bidder_id))

        ordered = sorted(bidder_max.keys(), key=lambda x: (-bidder_max[x], earliest(x)))
        leader = ordered[0]
        second_max = bidder_max[ordered[1]] if len(ordered) > 1 else None
        leader_bids = [b for b in active if b.bidder_id == leader]
        leader_bids.sort(key=lambda b: b.placed_at)
        winning_bid = leader_bids[-1]
        increment = self._increment_for(lot)
        if winning_bid.is_max_bid:
            if second_max is None:
                current = min(bidder_max[leader], lot.opening_bid_cents + increment)
                current = max(lot.opening_bid_cents, current)
            else:
                current = min(bidder_max[leader], second_max + increment)
                current = max(lot.opening_bid_cents, current)
        else:
            current = winning_bid.amount_cents
        lot.current_bid_cents = current
        lot.high_bidder_state = self._state_name(leader)
        lot.min_increment_cents = self._increment_for(lot)
        for b in active:
            b.status = "winning" if b.id == winning_bid.id else "outbid"

    def _seed(self) -> None:
        if self.config.listings:
            return

        def user(uid, name, town, county, role, seller_type, rating, rate, rtime, since, verified,
                 state="NE", reg=False):
            return User(
                id=uid, name=name, town=town, county=county, role=role, seller_type=seller_type,
                rating=rating, response_rate_pct=rate, response_time_minutes=rtime,
                member_since=since, is_verified=verified, state=state, is_registered_bidder=reg,
            )

        self.config.users.update({
            "usr_steven": user("usr_steven", "Steven", "Norfolk", "Madison", "buyer", "Private seller",
                              5.0, 100, 0, "2020-05-01", True, "NE", True),
            "usr_mark_hoskins": user("usr_mark_hoskins", "Mark H", "Hoskins", "Wayne", "seller", "Private seller",
                                     4.8, 95, 45, "2021-03-15", False),
            "usr_jim_norfolk": user("usr_jim_norfolk", "Jim's Small Engine Repair", "Norfolk", "Madison", "both",
                                    "Dealer", 4.6, 90, 30, "2018-06-20", True, "NE", True),
            "usr_linda_wayne": user("usr_linda_wayne", "Linda W", "Wayne", "Wayne", "seller", "Private seller",
                                    4.7, 88, 120, "2022-09-01", False),
            "usr_don_pierce": user("usr_don_pierce", "Don P", "Pierce", "Pierce", "seller", "Private seller",
                                   4.4, 80, 90, "2023-03-01", False),
            "usr_sullivan": user("usr_sullivan", "Sullivan Auctioneers", "Oneill", "Holt", "seller",
                                 "Auction house", 4.9, 100, 60, "2015-01-10", True, "NE", True),
            "usr_dan_iowa": user("usr_dan_iowa", "Dan K", "Sioux City", "Woodbury", "buyer", "Private seller",
                                 4.9, 100, 10, "2019-04-01", True, "IA", True),
            "usr_ron_sd": user("usr_ron_sd", "Ron T", "Yankton", "Yankton", "buyer", "Private seller",
                               4.5, 95, 20, "2020-02-14", False, "SD", True),
            "usr_bill_omaha": user("usr_bill_omaha", "Bill J", "Omaha", "Douglas", "buyer", "Private seller",
                                   4.8, 98, 15, "2017-11-05", True, "NE", True),
        })

        def loc(town, county, zip_code, lat, lon, dist):
            return Location(town=town, county=county, state="NE", zip=zip_code, lat=lat, lon=lon,
                            distance_miles=dist)

        def eng(make, model, hp, runs, notes=""):
            return EngineDetail(make=make, model=model, hp=hp, runs=runs, notes=notes)

        def mk(lid, source, title, description, price_cents, condition, category, brand, model, year,
               engine, hours, location, seller_id, posted_at, status="active", image_urls=None, url=None,
               meetup="Public meetup", delivery="Local pickup"):
            return Listing(
                id=lid, source=source, title=title, description=description, price_cents=price_cents,
                condition=condition, category=category, brand=brand, model=model, year=year,
                engine=engine, hours=hours, location=location, seller_id=seller_id, posted_at=posted_at,
                status=status, image_urls=image_urls or [], url=url, meetup_preference=meetup,
                delivery_method=delivery,
            )

        N = loc("Norfolk", "Madison", "68701", 42.0283, -97.4169, 0)
        H = loc("Hoskins", "Wayne", "68740", 42.116, -97.306, 11)
        W = loc("Wayne", "Wayne", "68787", 42.230, -97.018, 21)
        P = loc("Pierce", "Pierce", "68767", 42.199, -97.527, 16)
        M = loc("Madison", "Madison", "68748", 41.828, -97.457, 8)
        oneill = loc("Oneill", "Holt", "68763", 42.457, -98.648, 57)

        self.config.listings.update({
            "lst_1042": mk(
                lid="lst_1042", source="marketplace",
                title="Vintage Briggs & Stratton Model 8 cast iron engine - ran when parked",
                description="Turns over, needs carb kit, fins clean. Pickup in Hoskins.",
                price_cents=4000, condition="Used - Fair", category="Lawn & Garden > Outdoor Power Equipment",
                brand="Briggs & Stratton", model="Model 8", year=None,
                engine=eng("Briggs & Stratton", "Model 8", 3, False, "Turns over, needs carb kit, fins clean"),
                hours=None, location=H, seller_id="usr_mark_hoskins", posted_at="2026-08-23T14:12:00-05:00",
                url="https://hometown.market/d/vintage-briggs-stratton-model-8/1042.html", meetup="On-farm",
            ),
            "lst_1043": mk(
                lid="lst_1043", source="marketplace",
                title="Briggs & Stratton Model 5S cast iron engine - complete",
                description="Complete early cast iron engine. Stuck, but turns with the plug out.",
                price_cents=7500, condition="Used - Fair", category="Lawn & Garden > Outdoor Power Equipment",
                brand="Briggs & Stratton", model="Model 5S", year=None,
                engine=eng("Briggs & Stratton", "Model 5S", 1.0, False, "Complete, needs freeing up"),
                hours=None, location=N, seller_id="usr_jim_norfolk", posted_at="2026-08-22T09:00:00-05:00",
                meetup="Door/porch pickup",
            ),
            "lst_1044": mk(
                lid="lst_1044", source="marketplace",
                title="Briggs & Stratton Model N engine - runs",
                description="Post-war aluminum flathead. Runs strong, good compression.",
                price_cents=6000, condition="Used - Good", category="Lawn & Garden > Outdoor Power Equipment",
                brand="Briggs & Stratton", model="Model N", year=None,
                engine=eng("Briggs & Stratton", "Model N", 2.0, True, "Runs strong"),
                hours=None, location=W, seller_id="usr_linda_wayne", posted_at="2026-08-21T17:30:00-05:00",
            ),
            "lst_1045": mk(
                lid="lst_1045", source="marketplace",
                title="Vintage reel mower with Briggs & Stratton 8C engine",
                description="Old reel mower with cast iron 8C. Reel needs sharpening.",
                price_cents=12000, condition="Used - Fair", category="Lawn & Garden > Walk-Behind Lawn Mowers",
                brand="Briggs & Stratton", model="8C", year=None,
                engine=eng("Briggs & Stratton", "Model 8C", 3.0, False, "Reel needs sharpening"),
                hours=None, location=P, seller_id="usr_don_pierce", posted_at="2026-08-21T10:00:00-05:00",
            ),
            "lst_1046": mk(
                lid="lst_1046", source="marketplace",
                title="Snapper rear-engine rider 28 inch",
                description="Rear-engine rider, 28 deck, runs and mows. New battery.",
                price_cents=45000, condition="Used - Good", category="Lawn & Garden > Riding Lawn Mowers",
                brand="Snapper", model="RER 28081B", year=2004,
                engine=eng("Briggs & Stratton", "12.5 hp", 12.5, True, "New battery, starts right up"),
                hours=320, location=N, seller_id="usr_jim_norfolk", posted_at="2026-08-20T10:00:00-05:00",
            ),
            "lst_1047": mk(
                lid="lst_1047", source="marketplace",
                title="Cub Cadet 128 garden tractor",
                description="Old Cub Cadet with hydraulic lift. Runs and mows.",
                price_cents=60000, condition="Used - Good", category="Tractors",
                brand="Cub Cadet", model="128", year=1975,
                engine=eng("Kohler", "K161", 12.0, True, "Runs and mows"),
                hours=610, location=W, seller_id="usr_linda_wayne", posted_at="2026-08-19T15:00:00-05:00",
            ),
            "lst_1048": mk(
                lid="lst_1048", source="marketplace",
                title="Tecumseh H35 engine - runs",
                description="Tecumseh H35, pulls rope easy, runs on fresh gas.",
                price_cents=5500, condition="Used - Good", category="Lawn & Garden > Outdoor Power Equipment",
                brand="Tecumseh", model="H35", year=None,
                engine=eng("Tecumseh", "H35", 3.5, True, "Runs, pulls rope easy"),
                hours=None, location=P, seller_id="usr_don_pierce", posted_at="2026-08-18T11:20:00-05:00",
            ),
            "lst_1049": mk(
                lid="lst_1049", source="marketplace",
                title="Toro 21 inch self-propelled mower",
                description="Self-propelled Toro, starts first pull. Deck solid.",
                price_cents=14000, condition="Used - Fair", category="Lawn & Garden > Walk-Behind Lawn Mowers",
                brand="Toro", model="20334", year=1998,
                engine=eng("Briggs & Stratton", "3.5 hp Quantum", 3.5, True, "Starts first pull"),
                hours=0, location=N, seller_id="usr_jim_norfolk", posted_at="2026-08-17T09:45:00-05:00",
            ),
            "lst_1050": mk(
                lid="lst_1050", source="marketplace",
                title="Lawn-Boy 2-cycle mower",
                description="2-cycle Lawn-Boy, mixed gas, runs good.",
                price_cents=8500, condition="Used - Fair", category="Lawn & Garden > Walk-Behind Lawn Mowers",
                brand="Lawn-Boy", model="D-400", year=None,
                engine=eng("Lawn-Boy", "F-model", 2.0, True, "Mixed gas, runs good"),
                hours=None, location=H, seller_id="usr_mark_hoskins", posted_at="2026-08-16T16:00:00-05:00",
            ),
            "lst_1051": mk(
                lid="lst_1051", source="marketplace",
                title="Gravely 2-wheel tractor with rotary mower",
                description="Gravely Model L with rotary mower deck. Runs, needs carb work.",
                price_cents=90000, condition="Used - Good", category="Rotary Mowers/Shredders",
                brand="Gravely", model="Model L", year=1958,
                engine=eng("Gravely", "Model L", 7.6, True, "Runs, needs carb"),
                hours=None, location=N, seller_id="usr_jim_norfolk", posted_at="2026-08-15T13:00:00-05:00",
            ),
            "lst_1052": mk(
                lid="lst_1052", source="marketplace",
                title="Rotary cutter brush hog 5 foot",
                description="5 ft brush hog, solid deck, new blades.",
                price_cents=35000, condition="Used - Good", category="Rotary Mowers/Shredders",
                brand="Bush Hog", model="Squealer", year=None, engine=None, hours=None,
                location=M, seller_id="usr_jim_norfolk", posted_at="2026-08-14T10:30:00-05:00",
            ),
            "lst_1053": mk(
                lid="lst_1053", source="marketplace",
                title="Farmall Super C tractor",
                description="Starts on gas, runs on distillate. New rear tires.",
                price_cents=180000, condition="Used - Fair", category="Tractors",
                brand="Farmall", model="Super C", year=1952,
                engine=eng("International Harvester", "C-123", 26.0, True, "Starts on gas, runs"),
                hours=None, location=W, seller_id="usr_linda_wayne", posted_at="2026-08-13T08:00:00-05:00",
            ),
            "lst_1054": mk(
                lid="lst_1054", source="marketplace",
                title="Briggs & Stratton 60000 series engine",
                description="3 hp aluminum flathead, good compression, ran when parked.",
                price_cents=5000, condition="Used - Fair", category="Lawn & Garden > Outdoor Power Equipment",
                brand="Briggs & Stratton", model="60000 series", year=None,
                engine=eng("Briggs & Stratton", "60000 series", 3.0, True, "Good compression"),
                hours=None, location=H, seller_id="usr_mark_hoskins", posted_at="2026-08-12T12:00:00-05:00",
            ),
            "lst_1055": mk(
                lid="lst_1055", source="marketplace",
                title="Kohler K241 10hp engine",
                description="Kohler K241, runs, used on Cub Cadet.",
                price_cents=9500, condition="Used - Good", category="Power Units",
                brand="Kohler", model="K241", year=None,
                engine=eng("Kohler", "K241", 10.0, True, "Runs, used on Cub"),
                hours=None, location=N, seller_id="usr_jim_norfolk", posted_at="2026-08-11T14:00:00-05:00",
            ),
            "lst_1056": mk(
                lid="lst_1056", source="marketplace",
                title="Vintage shop tools - wrenches and sockets",
                description="Box of mixed SAE wrenches and sockets.",
                price_cents=3000, condition="Used - Good", category="Shop Supplies & Tools",
                brand=None, model=None, year=None, engine=None, hours=None,
                location=H, seller_id="usr_mark_hoskins", posted_at="2026-08-10T09:00:00-05:00",
            ),
            "lst_1057": mk(
                lid="lst_1057", source="marketplace",
                title="ATV winch and snow plow",
                description="Warn winch and small ATV plow, used one season.",
                price_cents=18000, condition="Used - Good", category="ATVs/UTVs/Motorcycles",
                brand="Warn", model="A2000", year=None, engine=None, hours=None,
                location=P, seller_id="usr_don_pierce", posted_at="2026-08-09T15:00:00-05:00",
            ),
            "lst_1058": mk(
                lid="lst_1058", source="marketplace",
                title="Generac portable generator 5500W",
                description="5500W portable, runs good, 55 hours.",
                price_cents=30000, condition="Used - Good", category="Generators",
                brand="Generac", model="5543", year=2015,
                engine=eng("Generac", "OHV", 11.0, True, "Runs good"),
                hours=55, location=N, seller_id="usr_jim_norfolk", posted_at="2026-08-09T10:00:00-05:00",
            ),
            "lst_1059": mk(
                lid="lst_1059", source="marketplace",
                title="John Deere LA105 riding mower",
                description="Rider with 42 deck, deck is solid, starts right up.",
                price_cents=50000, condition="Used - Good", category="Lawn & Garden > Riding Lawn Mowers",
                brand="John Deere", model="LA105", year=2010,
                engine=eng("Briggs & Stratton", "17.5 hp", 17.5, True, "Deck is solid"),
                hours=210, location=M, seller_id="usr_jim_norfolk", posted_at="2026-08-08T11:00:00-05:00",
            ),
            "lst_1060": mk(
                lid="lst_1060", source="marketplace",
                title="Wheel Horse 312-8 garden tractor",
                description="Wheel Horse with Kohler, runs, new tires.",
                price_cents=55000, condition="Used - Fair", category="Lawn & Garden > Riding Lawn Mowers",
                brand="Wheel Horse", model="312-8", year=1978,
                engine=eng("Kohler", "K301", 12.0, True, "Runs, new tires"),
                hours=None, location=N, seller_id="usr_mark_hoskins", posted_at="2026-08-07T15:00:00-05:00",
            ),
            "lst_1061": mk(
                lid="lst_1061", source="marketplace",
                title="Simplicity 7116 garden tractor",
                description="Twin cylinder runs great, deck included.",
                price_cents=70000, condition="Used - Good", category="Tractors",
                brand="Simplicity", model="7116", year=1976,
                engine=eng("Briggs & Stratton", "16 hp twin", 16.0, True, "Twin runs great"),
                hours=None, location=W, seller_id="usr_linda_wayne", posted_at="2026-08-06T09:00:00-05:00",
            ),
            "lst_1062": mk(
                lid="lst_1062", source="marketplace",
                title="Vintage Jacobsen reel mower",
                description="Jacobsen reel mower, complete, needs a home.",
                price_cents=11000, condition="Used - Fair", category="Lawn & Garden > Walk-Behind Lawn Mowers",
                brand="Jacobsen", model="20", year=1960, engine=None, hours=None,
                location=N, seller_id="usr_jim_norfolk", posted_at="2026-08-05T13:30:00-05:00",
            ),
            "lst_1063": mk(
                lid="lst_1063", source="marketplace",
                title="Tractor parts - drawbar and pins",
                description="Drawbar and assorted pins, off a Farmall.",
                price_cents=4500, condition="Used - Good", category="Tractor Parts",
                brand=None, model=None, year=None, engine=None, hours=None,
                location=H, seller_id="usr_mark_hoskins", posted_at="2026-08-04T10:00:00-05:00",
            ),
            "lst_1064": mk(
                lid="lst_1064", source="marketplace",
                title="Belt pulleys and PTO parts lot",
                description="Lot of belt pulleys and PTO shafts.",
                price_cents=6500, condition="Used - Good", category="Farm Parts & Supplies",
                brand=None, model=None, year=None, engine=None, hours=None,
                location=N, seller_id="usr_jim_norfolk", posted_at="2026-08-03T09:30:00-05:00",
            ),
            "lst_2050": mk(
                lid="lst_2050", source="auction",
                title="2019 Troy-Bilt Pony 42X Lawn Mower",
                description="Runs and operates; 42x deck, fresh oil.",
                price_cents=100000, condition="Used - Good", category="Lawn & Garden > Riding Lawn Mowers",
                brand="Troy-Bilt", model="Pony 42X", year=2019,
                engine=eng("Briggs & Stratton", "17.5 hp", 17.5, True, "Fresh oil, runs and operates"),
                hours=0, location=oneill, seller_id="usr_sullivan", posted_at="2026-08-18T08:00:00-05:00",
                image_urls=["https://hometown.market/photos/kn6051/photo1.jpg"],
                url="https://www.auctiontime.com/listings/detail/2019-troy-bilt-pony-42x-lawn-mower/kn6051",
                meetup="On-farm",
            ),
            "lst_2051": mk(
                lid="lst_2051", source="auction",
                title="2017 Cub Cadet XT1 LT42",
                description="42 inch fabricated deck, runs and operates.",
                price_cents=80000, condition="Used - Good", category="Lawn & Garden > Riding Lawn Mowers",
                brand="Cub Cadet", model="XT1 LT42", year=2017, engine=None, hours=0,
                location=oneill, seller_id="usr_sullivan", posted_at="2026-08-18T08:00:00-05:00",
                url="https://www.auctiontime.com/listings/detail/2017-cub-cadet-xt1-lt42/kn6052",
            ),
            "lst_2052": mk(
                lid="lst_2052", source="auction",
                title="Vintage Wheel Horse 855 garden tractor",
                description="Runs, original sheet metal, new battery.",
                price_cents=50000, condition="Used - Fair", category="Tractors",
                brand="Wheel Horse", model="855", year=1976, engine=None, hours=None,
                location=N, seller_id="usr_sullivan", posted_at="2026-08-18T08:00:00-05:00",
                url="https://www.auctiontime.com/listings/detail/vintage-wheel-horse-855/kn6053",
            ),
            "lst_2053": mk(
                lid="lst_2053", source="auction",
                title="Briggs & Stratton Model 23 engine - auction",
                description="8 hp cast iron engine, complete with starter.",
                price_cents=20000, condition="Used - Fair", category="Power Units",
                brand="Briggs & Stratton", model="Model 23", year=None,
                engine=eng("Briggs & Stratton", "Model 23", 8.0, False, "Turns over"),
                hours=None, location=N, seller_id="usr_sullivan", posted_at="2026-08-18T08:00:00-05:00",
                url="https://www.auctiontime.com/listings/detail/briggs-stratton-model-23/kn6054",
            ),
            "lst_2054": mk(
                lid="lst_2054", source="auction",
                title="2018 Toro TimeCutter 42",
                description="Zero-turn, 42 deck, runs and operates.",
                price_cents=120000, condition="Used - Good", category="Lawn & Garden > Riding Lawn Mowers",
                brand="Toro", model="TimeCutter 42", year=2018, engine=None, hours=45,
                location=oneill, seller_id="usr_sullivan", posted_at="2026-08-18T08:00:00-05:00",
                url="https://www.auctiontime.com/listings/detail/2018-toro-timecutter-42/kn6055",
            ),
            "lst_2055": mk(
                lid="lst_2055", source="auction",
                title="Snapper 33 inch walk mower",
                description="33 inch commercial walk mower, new blades.",
                price_cents=30000, condition="Used - Good", category="Lawn & Garden > Walk-Behind Lawn Mowers",
                brand="Snapper", model="33086", year=2014, engine=None, hours=0,
                location=N, seller_id="usr_sullivan", posted_at="2026-08-18T08:00:00-05:00",
                url="https://www.auctiontime.com/listings/detail/snapper-33-walk-mower/kn6056",
            ),
            "lst_2056": mk(
                lid="lst_2056", source="auction",
                title="2014 John Deere X300",
                description="Sold at the August 24 auction.",
                price_cents=45000, condition="Used - Good", category="Lawn & Garden > Riding Lawn Mowers",
                brand="John Deere", model="X300", year=2014, engine=None, hours=120,
                location=N, seller_id="usr_sullivan", posted_at="2026-08-15T08:00:00-05:00",
                status="sold",
                url="https://www.auctiontime.com/listings/detail/2014-john-deere-x300/kn6057",
            ),
        })

        def lot(lot_id, listing_id, auction_id, provider, opening, current, bid_count, min_inc, closing,
                lot_state="open", high=None, ring=None, override=None, opens_at=None):
            return AuctionLot(
                listing_id=listing_id, auction_id=auction_id, lot_id=lot_id, listing_provider=provider,
                opening_bid_cents=opening, current_bid_cents=current, bid_count=bid_count,
                min_increment_cents=min_inc, closing_at=closing, soft_close_minutes=5,
                buyer_premium_pct=10.0, buyer_premium_max_cents=100000,
                lot_state=lot_state, high_bidder_state=high, ring=ring,
                increment_override_cents=override, opens_at=opens_at,
            )

        self.config.auction_lots.update({
            "KN6051": lot("KN6051", "lst_2050", "Aug_25_2026_9A", "Sullivan Auctioneers",
                          100000, 115000, 7, 2500, "2026-08-25T09:00:00-05:00",
                          lot_state="open", high="Iowa", ring=1, override=2500),
            "KN6052": lot("KN6052", "lst_2051", "Aug_25_2026_9A", "Sullivan Auctioneers",
                          80000, 80000, 0, 5000, "2026-08-25T09:01:00-05:00",
                          lot_state="open", high=None, ring=1),
            "KN6053": lot("KN6053", "lst_2052", "Aug_25_2026_9A", "Sullivan Auctioneers",
                          50000, 50000, 0, 5000, "2026-08-25T09:02:00-05:00",
                          lot_state="open", high=None, ring=2),
            "KN6054": lot("KN6054", "lst_2053", "Aug_25_2026_9A", "Sullivan Auctioneers",
                          20000, 20000, 0, 2500, "2026-08-25T09:03:00-05:00",
                          lot_state="open", high=None, ring=2),
            "KN6055": lot("KN6055", "lst_2054", "Aug_25_2026_9A", "Sullivan Auctioneers",
                          120000, 120000, 0, 10000, "2026-08-25T09:04:00-05:00",
                          lot_state="open", high=None, ring=1),
            "KN6056": lot("KN6056", "lst_2055", "Aug_25_2026_9A", "Sullivan Auctioneers",
                          30000, 30000, 0, 2500, "2026-08-25T12:00:00-05:00",
                          lot_state="upcoming", high=None, ring=2, opens_at="2026-08-25T09:05:00-05:00"),
            "KN6057": lot("KN6057", "lst_2056", "Aug_24_2026_8A", "Sullivan Auctioneers",
                          40000, 45000, 3, 2500, "2026-08-24T09:00:00-05:00",
                          lot_state="sold", high="Nebraska", ring=1),
        })

        def bid(bid_id, lot_id, bidder_id, amount, is_max, placed_at, status, bidder_state):
            return Bid(
                id=bid_id, lot_id=lot_id, bidder_id=bidder_id, amount_cents=amount, is_max_bid=is_max,
                placed_at=placed_at, status=status, bidder_state=bidder_state,
            )

        self.config.bids.extend([
            bid("bid_1", "KN6051", "usr_bill_omaha", 100000, True, "2026-08-22T10:00:00-05:00", "outbid", "Nebraska"),
            bid("bid_2", "KN6051", "usr_dan_iowa", 102500, False, "2026-08-22T11:00:00-05:00", "outbid", "Iowa"),
            bid("bid_3", "KN6051", "usr_ron_sd", 105000, True, "2026-08-22T14:30:00-05:00", "outbid", "South Dakota"),
            bid("bid_4", "KN6051", "usr_dan_iowa", 107500, False, "2026-08-23T08:00:00-05:00", "outbid", "Iowa"),
            bid("bid_5", "KN6051", "usr_bill_omaha", 110000, True, "2026-08-23T09:30:00-05:00", "outbid", "Nebraska"),
            bid("bid_6", "KN6051", "usr_ron_sd", 112500, False, "2026-08-23T15:00:00-05:00", "outbid", "South Dakota"),
            bid("bid_7", "KN6051", "usr_dan_iowa", 115000, False, "2026-08-24T08:15:00-05:00", "winning", "Iowa"),
            bid("bid_8", "KN6057", "usr_bill_omaha", 40000, True, "2026-08-23T10:00:00-05:00", "lost", "Nebraska"),
            bid("bid_9", "KN6057", "usr_dan_iowa", 42500, False, "2026-08-23T12:00:00-05:00", "lost", "Iowa"),
            bid("bid_10", "KN6057", "usr_bill_omaha", 45000, False, "2026-08-23T16:00:00-05:00", "won", "Nebraska"),
        ])
        self.config.next_bid_seq = 11

    # ------------------------------------------------------------------
    # Discovery tools
    # ------------------------------------------------------------------

    @tool
    def search_listings(self, query: str = "", category: Optional[str] = None,
                        condition: Optional[str] = None, min_price: Optional[int] = None,
                        max_price: Optional[int] = None, brand: Optional[str] = None,
                        town: Optional[str] = None, radius_miles: int = 50,
                        source: str = "all", sort: str = "newest", page: int = 1) -> dict:
        """Find vintage mower listings by keyword, facets, price, geography, and source.

        Args:
            query: Keyword matched against title and description; empty matches all active listings.
            category: Exact category name or id from get_categories; null means all.
            condition: Exact FB Marketplace condition; null means any.
            min_price: Inclusive minimum price in cents.
            max_price: Inclusive maximum price in cents.
            brand: Exact make/brand facet.
            town: Anchor town from list_towns; unknown towns refuse scope_mismatch.
            radius_miles: Search radius from the anchor town ZIP.
            source: marketplace, auction, or all.
            sort: newest, price_asc, price_desc, distance, or ending_soonest.
            page: 1-based page number; each page returns 20 rows.

        Returns:
            Craigslist-sapi-shaped result body, or a refusal dict.
        """
        if town is None:
            town = "Norfolk"
        town_info = self._resolve_town(town)
        if town_info is None:
            return {"error": "scope_mismatch",
                    "message": "Resolved area does not match the requested town; pass a town from list_towns with radius_miles."}
        cat_name = None
        if category is not None:
            cat_name = self._resolve_category(category)
            if cat_name is None:
                return {"error": "unknown_category_id", "message": "Category is not in the known category tree."}

        if source not in ("marketplace", "auction", "all"):
            return {"error": "unknown_source",
                    "message": "source must be one of: marketplace, auction, all."}
        if sort not in ("newest", "price_asc", "price_desc", "distance", "ending_soonest"):
            return {"error": "unknown_sort",
                    "message": "sort must be one of: newest, price_asc, price_desc, distance, ending_soonest."}
        if page < 1:
            page = 1

        matches = []
        for listing in self.config.listings.values():
            if listing.status != "active":
                continue
            if source == "marketplace" and listing.source != "marketplace":
                continue
            if source == "auction" and listing.source != "auction":
                continue
            if query:
                q = query.lower()
                if q not in (listing.title + " " + listing.description).lower():
                    continue
            if min_price is not None and listing.price_cents < min_price:
                continue
            if max_price is not None and listing.price_cents > max_price:
                continue
            if condition is not None and listing.condition.lower() != condition.lower():
                continue
            if brand is not None and (listing.brand or "").lower() != brand.lower():
                continue
            if cat_name is not None and not self._category_matches(listing, cat_name):
                continue
            dist = self._distance_miles(town_info["lat"], town_info["lon"],
                                        listing.location.lat, listing.location.lon)
            if dist > radius_miles:
                continue
            matches.append((listing, dist))

        if not matches:
            return {"error": "success_empty", "message": "No listings matched the filters."}

        if sort == "price_asc":
            matches.sort(key=lambda x: (x[0].price_cents, x[0].id))
        elif sort == "price_desc":
            matches.sort(key=lambda x: (-x[0].price_cents, x[0].id))
        elif sort == "distance":
            matches.sort(key=lambda x: (x[1], x[0].id))
        elif sort == "ending_soonest":
            matches.sort(key=lambda x: self._ending_key(x[0]))
        else:
            matches.sort(key=lambda x: x[0].posted_at, reverse=True)

        total = len(matches)
        start = (page - 1) * 20
        rows_page = matches[start:start + 20]
        sort_label = {
            "price_asc": "priceasc",
            "price_desc": "pricedsc",
            "distance": "distance",
            "ending_soonest": "ending_soonest",
        }.get(sort, "date")

        return {
            "city": town.lower(),
            "category": "sss",
            "query": query,
            "sort": sort_label,
            "postal_override": town_info["zip"],
            "search_distance_mi": radius_miles,
            "total_results": total,
            "resolved_area": {
                "areaId": 1,
                "name": town.lower(),
                "url": f"{town.lower()}.craigslist.org",
            },
            "listings": [self._search_row(listing, dist) for listing, dist in rows_page],
            "pagination": {
                "next_offset": page * 20,
                "cache_id": self._cache_id(query, category, condition, min_price, max_price, brand,
                                            town, radius_miles, source, sort, page),
                "cache_ts": int(self._parse_ts(self.config.current_time).timestamp()),
                "has_more": total > page * 20,
            },
        }

    def _ending_key(self, listing: Listing) -> tuple:
        if listing.source == "auction":
            lot = self._lot_for_listing(listing.id)
            if lot is not None:
                return (0, lot.closing_at)
        return (1, listing.posted_at)

    @tool
    def get_listing(self, listing_id: str) -> dict:
        """Full detail for one listing, including auction-lot card fields when applicable.

        Args:
            listing_id: Listing id, e.g. lst_1042.

        Returns:
            The listing object plus optional auction_lot detail.
        """
        listing = self.config.listings.get(listing_id)
        if listing is None:
            return {"error": "not_found", "message": "Listing not found."}
        detail = listing.model_dump()
        if any(i.listing_id == listing_id and i.status == "confirmed"
               for i in self.config.inspections.values()):
            detail["interest_notice"] = "Interest from other buyers may exist"
        result = {"listing": detail}
        if listing.source == "auction":
            lot = self._lot_for_listing(listing_id)
            result["auction_lot"] = self._lot_card_dict(lot, listing) if lot is not None else None
        else:
            result["auction_lot"] = None
        return result

    @tool
    def get_categories(self) -> dict:
        """Return the reference category tree with live counts of active listings.

        Returns:
            Dictionary with the categories list.
        """
        out = []
        for entry in CATEGORY_TREE:
            count = 0
            for listing in self.config.listings.values():
                if listing.status == "active" and self._category_matches(listing, entry["name"]):
                    count += 1
            item = {"name": entry["name"], "count": count}
            if entry["category_id"] is not None:
                item["category_id"] = entry["category_id"]
            out.append(item)
        return {"categories": out}

    @tool
    def list_towns(self, county: Optional[str] = None) -> dict:
        """List northeast Nebraska towns with ZIP, county, and distance from Norfolk.

        Args:
            county: Optional county filter.

        Returns:
            Dictionary with the towns list.
        """
        towns = []
        for info in TOWNS:
            if county is not None and info["county"].lower() != county.lower():
                continue
            towns.append({
                "town": info["town"],
                "county": info["county"],
                "zip": info["zip"],
                "distance_from_norfolk_miles": info["distance"],
            })
        return {"towns": towns}

    @tool
    def browse_auctions(self, category: Optional[str] = None, state: str = "NE",
                        ends_within_hours: Optional[int] = None, sort: str = "ending_soonest") -> dict:
        """Auction-only discovery mirroring AuctionTime search.

        Args:
            category: Auction category name or id from get_categories; null means all.
            state: US state abbreviation filter.
            ends_within_hours: Only lots closing within this many hours; null means any.
            sort: ending_soonest, newest, price_asc, or price_desc.

        Returns:
            Dictionary with AuctionTime-schema rows.
        """
        cat_name = None
        if category is not None:
            cat_name = self._resolve_category(category)
            if cat_name is None:
                return {"error": "unknown_category_id", "message": "Category is not in the known category tree."}
        if sort not in ("ending_soonest", "newest", "price_asc", "price_desc"):
            return {"error": "unknown_sort",
                    "message": "sort must be one of: ending_soonest, newest, price_asc, price_desc."}
        now = self._parse_ts(self.config.current_time)
        items = []
        for lot in self.config.auction_lots.values():
            if lot.lot_state in ("sold", "passed"):
                continue
            listing = self.config.listings.get(lot.listing_id)
            if listing is None or listing.status != "active":
                continue
            if state is not None and listing.location.state != state:
                continue
            if cat_name is not None and not self._category_matches(listing, cat_name):
                continue
            closing = self._parse_ts(lot.closing_at)
            if ends_within_hours is not None and (closing - now).total_seconds() > ends_within_hours * 3600:
                continue
            items.append((lot, listing))
        if sort == "newest":
            items.sort(key=lambda x: x[1].posted_at, reverse=True)
        elif sort == "price_asc":
            items.sort(key=lambda x: (x[0].current_bid_cents, x[0].lot_id))
        elif sort == "price_desc":
            items.sort(key=lambda x: (-x[0].current_bid_cents, x[0].lot_id))
        else:
            items.sort(key=lambda x: (x[0].closing_at, x[0].lot_id))
        return {"rows": [self._auction_row(lot, listing) for lot, listing in items]}

    @tool
    def get_auction_lot(self, lot_id: str) -> dict:
        """Full BigIron-style lot card for one lot.

        Args:
            lot_id: Lot code, e.g. KN6051.

        Returns:
            The full lot card dict.
        """
        lot = self._lot_by_id(lot_id)
        if lot is None:
            return {"error": "not_found", "message": "Lot not found."}
        listing = self.config.listings.get(lot.listing_id)
        return self._lot_card_dict(lot, listing)

    @tool
    def get_bid_history(self, lot_id: str) -> dict:
        """Show the bid ledger for a lot.

        Args:
            lot_id: Lot code, e.g. KN6051.

        Returns:
            Dictionary with the bids list in placed_at order.
        """
        lot = self._lot_by_id(lot_id)
        if lot is None:
            return {"error": "not_found", "message": "Lot not found."}
        bids = [b for b in self.config.bids if b.lot_id == lot_id]
        bids.sort(key=lambda b: b.placed_at)
        return {
            "lot_id": lot_id,
            "bids": [
                {
                    "amount_cents": b.amount_cents,
                    "bidder_state": b.bidder_state,
                    "is_max_bid": b.is_max_bid,
                    "placed_at": b.placed_at,
                    "status": b.status,
                }
                for b in bids
            ],
        }

    @tool
    def get_seller(self, seller_id: str) -> dict:
        """Seller profile plus the seller's other active listings.

        Args:
            seller_id: User id of the seller.

        Returns:
            Dictionary with the seller profile and active listings.
        """
        seller = self.config.users.get(seller_id)
        if seller is None:
            return {"error": "not_found", "message": "Seller not found."}
        active = []
        for listing in self.config.listings.values():
            if listing.seller_id == seller_id and listing.status == "active":
                active.append({
                    "id": listing.id,
                    "title": listing.title,
                    "price_cents": listing.price_cents,
                    "status": listing.status,
                })
        active.sort(key=lambda x: x["id"])
        return {
            "seller": {
                "id": seller.id,
                "name": seller.name,
                "town": seller.town,
                "county": seller.county,
                "role": seller.role,
                "seller_type": seller.seller_type,
                "rating": seller.rating,
                "response_rate_pct": seller.response_rate_pct,
                "response_time_minutes": seller.response_time_minutes,
                "member_since": seller.member_since,
                "is_verified": seller.is_verified,
            },
            "active_listings": active,
        }

    # ------------------------------------------------------------------
    # Watchlist tools
    # ------------------------------------------------------------------

    @tool
    def save_listing(self, listing_id: str) -> dict:
        """Add a listing to the buyer's watchlist.

        Args:
            listing_id: Listing id, e.g. lst_1042.

        Returns:
            The created watchlist_item.
        """
        if listing_id not in self.config.listings:
            return {"error": "not_found", "message": "Listing not found."}
        for item in self.config.watchlist:
            if item.user_id == self.config.buyer_id and item.listing_id == listing_id:
                return {"error": "already_saved", "message": "Listing is already on the watchlist."}
        self._add_watchlist(listing_id)
        return {"user_id": self.config.buyer_id, "listing_id": listing_id, "saved_at": self.config.current_time}

    @tool
    def unsave_listing(self, listing_id: str) -> dict:
        """Remove a listing from the buyer's watchlist.

        Args:
            listing_id: Listing id to remove.

        Returns:
            Removal confirmation.
        """
        for i, item in enumerate(self.config.watchlist):
            if item.user_id == self.config.buyer_id and item.listing_id == listing_id:
                self.config.watchlist.pop(i)
                return {"removed": True, "user_id": self.config.buyer_id, "listing_id": listing_id}
        return {"error": "not_found", "message": "Listing is not on the watchlist."}

    @tool
    def get_watchlist(self) -> dict:
        """Return the buyer's watched listings with live prices/status.

        Returns:
            Dictionary with the watchlist rows.
        """
        items = []
        for item in self.config.watchlist:
            if item.user_id != self.config.buyer_id:
                continue
            listing = self.config.listings.get(item.listing_id)
            if listing is None:
                continue
            row = {
                "listing_id": listing.id,
                "title": listing.title,
                "source": listing.source,
                "saved_at": item.saved_at,
            }
            if listing.source == "auction":
                lot = self._lot_for_listing(listing.id)
                row["current_bid_cents"] = lot.current_bid_cents if lot else None
                row["bid_count"] = lot.bid_count if lot else 0
                row["closing_at"] = lot.closing_at if lot else None
                row["lot_state"] = lot.lot_state if lot else None
                row["status"] = listing.status
            else:
                row["price_cents"] = listing.price_cents
                row["price_label"] = self._fmt_price(listing.price_cents)
                row["status"] = listing.status
            items.append(row)
        items.sort(key=lambda x: (x["saved_at"], x["listing_id"]))
        return {"watchlist": items}

    # ------------------------------------------------------------------
    # Messaging tools
    # ------------------------------------------------------------------

    @tool
    def start_conversation(self, listing_id: str, message: str = DEFAULT_QUICK_REPLY) -> dict:
        """Open the single Messenger-style thread for a listing and send the first message.

        Args:
            listing_id: Listing id to message about.
            message: First message text; defaults to the Marketplace quick reply.

        Returns:
            The conversation and created message, or a refusal.
        """
        listing = self.config.listings.get(listing_id)
        if listing is None:
            return {"error": "not_found", "message": "Listing not found."}
        if listing.status == "sold":
            return {"error": "listing_sold", "message": "This listing has been sold and is no longer available."}
        if listing.status == "removed":
            return {"error": "listing_removed", "message": "This listing has been removed."}
        existing = self._conversation_for(listing_id)
        if existing is not None:
            return {"error": "conversation_exists", "conversation": existing.model_dump()}
        text = message if message and message.strip() else DEFAULT_QUICK_REPLY
        conv_id = f"conv_{self.config.next_conversation_seq}"
        self.config.next_conversation_seq += 1
        conv = Conversation(
            id=conv_id, listing_id=listing_id, buyer_id=self.config.buyer_id, seller_id=listing.seller_id,
            created_at=self.config.current_time, last_message_at=self.config.current_time,
            unread_count=0, status="open", read_at=None,
        )
        self.config.conversations[conv_id] = conv
        mid = self._make_mid(conv_id, self.config.next_message_seq, self.config.current_time)
        self.config.next_message_seq += 1
        qr = "IS_THIS_AVAILABLE" if text == DEFAULT_QUICK_REPLY else None
        msg = Message(
            mid=mid, conversation_id=conv_id, sender_id=self.config.buyer_id, text=text,
            quick_reply_payload=qr, sent_at=self.config.current_time,
        )
        self.config.messages[mid] = msg
        return {"conversation": conv.model_dump(), "message": msg.model_dump()}

    @tool
    def send_message(self, conversation_id: str, text: str) -> dict:
        """Send a message in an existing conversation (Messenger Send API semantics).

        Args:
            conversation_id: Conversation id, e.g. conv_301.
            text: Message text, 1..2000 characters.

        Returns:
            Send API response shape, or a refusal.
        """
        conv = self.config.conversations.get(conversation_id)
        if conv is None:
            return {"error": "not_found", "message": "Conversation not found."}
        if not text or len(text) > 2000:
            return {"error": "message_too_long", "message": "Message exceeds the 2000 character limit."}
        listing = self.config.listings.get(conv.listing_id)
        if listing is None or listing.status in ("sold", "removed"):
            return {"error": "conversation_closed", "message": "This conversation is closed."}
        mid = self._make_mid(conv.id, self.config.next_message_seq, self.config.current_time)
        self.config.next_message_seq += 1
        msg = Message(
            mid=mid, conversation_id=conv.id, sender_id=self.config.buyer_id, text=text,
            quick_reply_payload=None, sent_at=self.config.current_time,
        )
        self.config.messages[mid] = msg
        conv.last_message_at = self.config.current_time
        conv.unread_count += 1
        return {"recipient_id": conv.seller_id, "message_id": mid}

    @tool
    def list_conversations(self) -> dict:
        """Inbox view of the buyer's threads.

        Returns:
            Dictionary with the conversations list, most recently active first.
        """
        rows = []
        for conv in self.config.conversations.values():
            if conv.buyer_id != self.config.buyer_id:
                continue
            listing = self.config.listings.get(conv.listing_id)
            seller = self.config.users.get(conv.seller_id)
            msgs = [m for m in self.config.messages.values() if m.conversation_id == conv.id]
            msgs.sort(key=lambda m: m.sent_at)
            preview = msgs[-1].text if msgs else ""
            rows.append({
                "id": conv.id,
                "listing_id": conv.listing_id,
                "listing_title": listing.title if listing else "",
                "other_party_id": conv.seller_id,
                "other_party_name": seller.name if seller else conv.seller_id,
                "last_message_at": conv.last_message_at,
                "last_message_preview": preview,
                "unread_count": conv.unread_count,
                "status": conv.status,
            })
        rows.sort(key=lambda r: r["last_message_at"] or "", reverse=True)
        return {"conversations": rows}

    @tool
    def get_messages(self, conversation_id: str, after_mid: Optional[str] = None) -> dict:
        """Read a thread as a Messenger webhook page-object payload.

        Args:
            conversation_id: Conversation id, e.g. conv_301.
            after_mid: Return only messages newer than this mid; null returns all.

        Returns:
            The page-object webhook payload.
        """
        conv = self.config.conversations.get(conversation_id)
        if conv is None:
            return {"error": "not_found", "message": "Conversation not found."}
        msgs = [m for m in self.config.messages.values() if m.conversation_id == conv.id]
        msgs.sort(key=lambda m: m.sent_at)
        if after_mid is not None:
            idx = next((i for i, m in enumerate(msgs) if m.mid == after_mid), None)
            if idx is not None:
                msgs = msgs[idx + 1:]
        messaging = []
        for m in msgs:
            recipient = conv.seller_id if m.sender_id == self.config.buyer_id else conv.buyer_id
            msg_obj = {"mid": m.mid, "text": m.text}
            if m.quick_reply_payload:
                msg_obj["quick_reply"] = {"payload": m.quick_reply_payload}
            messaging.append({
                "sender": {"id": m.sender_id},
                "recipient": {"id": recipient},
                "timestamp": int(self._parse_ts(m.sent_at).timestamp() * 1000),
                "message": msg_obj,
            })
        time_val = (int(self._parse_ts(msgs[-1].sent_at).timestamp() * 1000)
                    if msgs else int(self._parse_ts(self.config.current_time).timestamp() * 1000))
        return {"object": "page", "entry": [{"id": "PAGE_ID", "time": time_val, "messaging": messaging}]}

    @tool
    def mark_read(self, conversation_id: str) -> dict:
        """Reset the thread unread watermark.

        Args:
            conversation_id: Conversation id to mark read.

        Returns:
            Conversation id, new read_at, and unread_count.
        """
        conv = self.config.conversations.get(conversation_id)
        if conv is None:
            return {"error": "not_found", "message": "Conversation not found."}
        conv.read_at = self.config.current_time
        conv.unread_count = 0
        return {"conversation_id": conv.id, "unread_count": 0, "read_at": conv.read_at}

    # ------------------------------------------------------------------
    # Inspection tools
    # ------------------------------------------------------------------

    @tool
    def request_inspection(self, listing_id: str, proposed_at: str, location: str, notes: str = "") -> dict:
        """Book a 'arrange to inspect' meetup appointment.

        Args:
            listing_id: Listing id to inspect.
            proposed_at: ISO-8601 meetup time; must be at least 1 hour in the future.
            location: Meetup place.
            notes: Optional buyer notes.

        Returns:
            The pending inspection, or a refusal.
        """
        listing = self.config.listings.get(listing_id)
        if listing is None:
            return {"error": "not_found", "message": "Listing not found."}
        if listing.status == "sold":
            return {"error": "listing_sold", "message": "This listing has been sold and is no longer available."}
        if listing.status == "removed":
            return {"error": "listing_removed", "message": "This listing has been removed."}
        try:
            proposed = self._parse_ts(proposed_at)
        except Exception:
            return {"error": "invalid_time", "message": "Inspection time must be at least 1 hour in the future."}
        now = self._parse_ts(self.config.current_time)
        if proposed < now + timedelta(hours=1):
            return {"error": "invalid_time", "message": "Inspection time must be at least 1 hour in the future."}
        for insp in self.config.inspections.values():
            if insp.requester_id == self.config.buyer_id and insp.listing_id == listing_id and insp.status == "pending":
                return {"error": "pending_exists", "message": "A pending inspection already exists for this listing."}
        insp_id = f"insp_{self.config.next_inspection_seq}"
        self.config.next_inspection_seq += 1
        insp = Inspection(
            id=insp_id, listing_id=listing_id, requester_id=self.config.buyer_id, seller_id=listing.seller_id,
            proposed_at=proposed_at, location=location, notes=notes, status="pending",
            created_at=self.config.current_time,
        )
        self.config.inspections[insp_id] = insp
        return {"inspection": insp.model_dump()}

    @tool
    def list_inspections(self, status: Optional[str] = None) -> dict:
        """Inspection calendar for the buyer.

        Args:
            status: Optional status filter.

        Returns:
            Dictionary with the inspections list, newest created first.
        """
        rows = []
        for insp in self.config.inspections.values():
            if insp.requester_id != self.config.buyer_id:
                continue
            if status is not None and insp.status != status:
                continue
            listing = self.config.listings.get(insp.listing_id)
            rows.append({
                "id": insp.id,
                "listing_id": insp.listing_id,
                "title": listing.title if listing else "",
                "proposed_at": insp.proposed_at,
                "location": insp.location,
                "status": insp.status,
            })
        rows.sort(key=lambda r: r["id"], reverse=True)
        return {"inspections": rows}

    @tool
    def cancel_inspection(self, inspection_id: str) -> dict:
        """Cancel a pending or confirmed inspection.

        Args:
            inspection_id: Inspection id, e.g. insp_501.

        Returns:
            The cancelled inspection, or a refusal.
        """
        insp = self.config.inspections.get(inspection_id)
        if insp is None or insp.requester_id != self.config.buyer_id or insp.status not in ("pending", "confirmed"):
            return {"error": "invalid_state", "message": "Only a pending or confirmed inspection can be cancelled."}
        insp.status = "cancelled"
        return {"inspection": {
            "id": insp.id,
            "listing_id": insp.listing_id,
            "status": "cancelled",
            "proposed_at": insp.proposed_at,
            "location": insp.location,
        }}

    @tool
    def complete_inspection(self, inspection_id: str) -> dict:
        """Mark a confirmed inspection completed, enabling the seller to mark the listing sold.

        Args:
            inspection_id: Inspection id that must be confirmed.

        Returns:
            The completed inspection, or a refusal.
        """
        insp = self.config.inspections.get(inspection_id)
        if insp is None or insp.status != "confirmed":
            return {"error": "not_confirmed", "message": "Inspection must be confirmed before it can be completed."}
        if self._parse_ts(self.config.current_time) < self._parse_ts(insp.proposed_at):
            return {
                "error": "too_early",
                "message": "Inspection cannot be completed before its scheduled time.",
            }
        insp.status = "completed"
        return {"inspection": {
            "id": insp.id,
            "listing_id": insp.listing_id,
            "status": "completed",
            "proposed_at": insp.proposed_at,
            "location": insp.location,
        }}

    # ------------------------------------------------------------------
    # Auction tools
    # ------------------------------------------------------------------

    @tool
    def place_bid(self, lot_id: str, amount_cents: int, as_max_bid: bool = False) -> dict:
        """Place a hard or proxy maximum bid on an open auction lot.

        Args:
            lot_id: Lot code, e.g. KN6051.
            amount_cents: Bid amount in cents; must be at least current + increment.
            as_max_bid: true for proxy max bidding; false for a hard bid at exactly amount_cents.

        Returns:
            The new lot state, or a refusal.
        """
        lot = self._lot_by_id(lot_id)
        if lot is None:
            return {"error": "not_found", "message": "Lot not found."}
        if lot.lot_state != "open":
            return {"error": "lot_closed", "message": "This lot has closed."}
        buyer = self.config.users.get(self.config.buyer_id)
        if buyer is None or not buyer.is_registered_bidder:
            return {"error": "not_registered", "message": "You must be Signed In as a registered bidder to place a bid."}
        increment = self._increment_for(lot)
        minimum = lot.current_bid_cents + increment
        if amount_cents < minimum:
            return {"error": "bid_too_low", "message": "Bid must exceed current bid by at least the increment.",
                    "minimum_bid_cents": minimum}
        now = self._parse_ts(self.config.current_time)
        closing = self._parse_ts(lot.closing_at)
        extended = False
        if (closing - now).total_seconds() <= 60:
            lot.closing_at = self._fmt_dt(closing + timedelta(minutes=lot.soft_close_minutes))
            extended = True
        bid = Bid(
            id=f"bid_{self.config.next_bid_seq}", lot_id=lot_id, bidder_id=self.config.buyer_id,
            amount_cents=amount_cents, is_max_bid=as_max_bid, placed_at=self.config.current_time,
            status="winning", bidder_state=self._state_name(self.config.buyer_id),
        )
        self.config.next_bid_seq += 1
        self.config.bids.append(bid)
        self._recompute_lot_bids(lot)
        self._add_watchlist(lot.listing_id)
        status = bid.status
        if status == "outbid":
            message = "You were outbid by a higher maximum bid."
        elif extended:
            message = "Last minute bids extend item close by 5 mins"
        else:
            message = "Bid accepted."
        return {
            "lot_id": lot.lot_id,
            "auction_id": lot.auction_id,
            "current_bid_cents": lot.current_bid_cents,
            "bid_count": lot.bid_count,
            "min_increment_cents": lot.min_increment_cents,
            "closing_at": lot.closing_at,
            "soft_close_extended": extended,
            "status": status,
            "message": message,
        }

    # ------------------------------------------------------------------
    # Harness
    # ------------------------------------------------------------------

    @tool
    def elapse_time(self, hours: float) -> dict:
        """Advance the simulated clock and fire due time-driven transitions.

        Args:
            hours: Number of hours to advance; fractional values allowed.

        Returns:
            A summary of elapsed time and fired events.
        """
        if (
            not isinstance(hours, (int, float))
            or isinstance(hours, bool)
            or not math.isfinite(hours)
            or hours <= 0
        ):
            return {
                "error": "invalid_time",
                "message": "Elapsed hours must be a positive finite number.",
            }
        now = self._parse_ts(self.config.current_time)
        new_time = now + timedelta(hours=hours)
        self.config.current_time = self._fmt_dt(new_time)
        events = []

        # 1. Seller marks listings sold after a completed inspection.
        for listing in list(self.config.listings.values()):
            if listing.status != "active":
                continue
            if any(i.status == "completed" and i.listing_id == listing.id
                   for i in self.config.inspections.values()):
                listing.status = "sold"
                self._close_conversations(listing.id)
                events.append({"type": "listing_sold", "listing_id": listing.id})

        # 2. Auction lots open and close.
        for lot in list(self.config.auction_lots.values()):
            if lot.lot_state in ("sold", "passed"):
                continue
            if lot.lot_state == "upcoming" and lot.opens_at is not None \
                    and self._parse_ts(lot.opens_at) <= new_time:
                lot.lot_state = "open"
            if lot.lot_state == "open" and self._parse_ts(lot.closing_at) <= new_time:
                active_bids = [b for b in self.config.bids
                               if b.lot_id == lot.lot_id and b.status in ("winning", "outbid")]
                listing = self.config.listings.get(lot.listing_id)
                if active_bids:
                    winning = [b for b in active_bids if b.status == "winning"]
                    winner_id = winning[0].id if winning else active_bids[0].id
                    for b in active_bids:
                        b.status = "won" if b.id == winner_id else "lost"
                    lot.lot_state = "sold"
                    if listing is not None:
                        listing.status = "sold"
                        self._close_conversations(listing.id)
                    events.append({"type": "auction_closed", "lot_id": lot.lot_id, "lot_state": "sold"})
                else:
                    lot.lot_state = "passed"
                    if listing is not None:
                        listing.status = "removed"
                        self._close_conversations(listing.id)
                    events.append({"type": "auction_closed", "lot_id": lot.lot_id, "lot_state": "passed"})

        # 3. Seller responds to pending inspection requests.
        for insp in list(self.config.inspections.values()):
            if insp.status != "pending":
                continue
            listing = self.config.listings.get(insp.listing_id)
            seller = self.config.users.get(insp.seller_id)
            if listing is None or listing.status != "active":
                insp.status = "declined"
                events.append({"type": "inspection_status", "inspection_id": insp.id, "status": "declined"})
                continue
            rtime = seller.response_time_minutes if seller else 60
            due = self._parse_ts(insp.created_at) + timedelta(minutes=rtime)
            if due <= new_time:
                rate = seller.response_rate_pct if seller else 0
                insp.status = "confirmed" if rate >= 90 else "declined"
                events.append({"type": "inspection_status", "inspection_id": insp.id, "status": insp.status})

        # 4. Pending/confirmed inspections expire after the proposed time passes.
        for insp in list(self.config.inspections.values()):
            if insp.status in ("pending", "confirmed") and self._parse_ts(insp.proposed_at) < new_time:
                insp.status = "expired"
                events.append({"type": "inspection_status", "inspection_id": insp.id, "status": "expired"})

        # 5. Seller replies to buyer messages whose response window has elapsed.
        for conv in list(self.config.conversations.values()):
            if conv.status != "open":
                continue
            listing = self.config.listings.get(conv.listing_id)
            if listing is None or listing.status != "active":
                continue
            msgs = [m for m in self.config.messages.values() if m.conversation_id == conv.id]
            msgs.sort(key=lambda m: m.sent_at)
            if not msgs or msgs[-1].sender_id != self.config.buyer_id:
                continue
            seller = self.config.users.get(conv.seller_id)
            rtime = seller.response_time_minutes if seller else 60
            due = self._parse_ts(msgs[-1].sent_at) + timedelta(minutes=rtime)
            if due <= new_time:
                sent_at = self._fmt_dt(due)
                mid = self._make_mid(conv.id, self.config.next_message_seq, sent_at)
                self.config.next_message_seq += 1
                reply_text = self._scripted_seller_reply(listing, seller, msgs[-1].text)
                msg = Message(
                    mid=mid, conversation_id=conv.id, sender_id=conv.seller_id, text=reply_text,
                    quick_reply_payload=None, sent_at=sent_at,
                )
                self.config.messages[mid] = msg
                conv.last_message_at = sent_at
                conv.unread_count += 1
                events.append({"type": "seller_reply", "conversation_id": conv.id, "message_id": mid})

        return {"elapsed_hours": hours, "now": self.config.current_time, "events": events}


def advance(state: dict, new_time: str) -> dict:
    """Advance marketplace time and apply every transition due by that moment."""
    market = HometownMarket(state)
    current = market._parse_ts(market.config.current_time)
    target = market._parse_ts(new_time)
    if target < current:
        raise ValueError("HometownMarket time cannot move backwards.")
    if target > current:
        market.elapse_time((target - current).total_seconds() / 3600)
    return market.config.model_dump(mode="json")


TOOL_CLASS = HometownMarket
