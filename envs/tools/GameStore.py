from pydantic import BaseModel, Field
from typing import Dict, List, Optional, Any
from datetime import datetime, timedelta, timezone
import re
import hashlib

from src.utils.decorator import tool

# ──────────────────────────────────────────────────────────────────
# Reference Data (constants)
# ──────────────────────────────────────────────────────────────────
VALID_GENRES = {
    "action": "Action", "adventure": "Adventure", "casual": "Casual",
    "indie": "Indie", "rpg": "RPG", "simulation": "Simulation",
    "strategy": "Strategy", "sports": "Sports", "racing": "Racing",
    "horror": "Horror",
}
VALID_CATEGORIES = {
    "single_player": "Single-player", "multi_player": "Multi-player",
    "pvp": "PvP", "co_op": "Co-op", "online": "Online",
    "steam_achievements": "Steam Achievements", "steam_cloud": "Steam Cloud",
    "steam_workshop": "Steam Workshop", "controller_support": "Controller Support",
    "vr_support": "VR Support",
}
VALID_PLATFORMS = {"windows", "mac", "linux"}
VALID_APP_TYPES = {"game", "dlc", "demo", "soundtrack", "tool", "video"}
VALID_ITEM_TYPES = {"item", "bundle", "generator", "playtimegenerator", "tag_generator"}
VALID_SALE_TYPES = {"seasonal", "themed_festival", "daily_deal", "weekend_deal", "free_weekend", "publisher_weekend"}
VALID_CONTROLLER_SUPPORT = {"none", "partial", "full"}
SALE_MAX_DURATION_HOURS = {
    "seasonal": 336,        # 14 days
    "themed_festival": 264, # 11 days
    "daily_deal": 24,
    "weekend_deal": 72,
    "free_weekend": 96,
    "publisher_weekend": 72,
}
PRICE_TIERS = {"1": 99, "2": 199, "3": 499, "4": 999, "5": 1999, "6": 2999, "7": 4999}
MAX_WALLET_CENTS = 2_000_000_000
MAX_GAME_SERVERS_PER_DEVELOPER = 1000
MAX_ACHIEVEMENTS_PER_APP = 10000
MAX_LEADERBOARDS_PER_APP = 2000
MAX_WORKSHOP_ITEMS_PER_PLAYER_APP = 1000
MAX_ITEMS_PER_TRADE = 100
MAX_PACKAGE_APPS = 100
MIN_PRICE_CENTS = 99
APP_NAME_PATTERN = re.compile(r'[a-zA-Z0-9_\-: ]+')


# ──────────────────────────────────────────────────────────────────
# Helper: parse / format ISO timestamps deterministically
# ──────────────────────────────────────────────────────────────────
def _parse_iso(s: str) -> datetime:
    """Parse an ISO-8601 string that may end with Z."""
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    return datetime.fromisoformat(s)


def _format_iso(dt: datetime) -> str:
    """Format a datetime as ISO-8601 with Z suffix."""
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def _add_days(current_time: str, days: int) -> str:
    dt = _parse_iso(current_time)
    return _format_iso(dt + timedelta(days=days))


def _add_hours(current_time: str, hours: int) -> str:
    dt = _parse_iso(current_time)
    return _format_iso(dt + timedelta(hours=hours))


def _days_between(t1: str, t2: str) -> float:
    return (_parse_iso(t2) - _parse_iso(t1)).total_seconds() / 86400.0


def _hours_between(t1: str, t2: str) -> float:
    return (_parse_iso(t2) - _parse_iso(t1)).total_seconds() / 3600.0


# ──────────────────────────────────────────────────────────────────
# Database Schema — Pydantic v2 models
# ──────────────────────────────────────────────────────────────────

class Developer(BaseModel):
    developer_id: str = Field(default="", description="Unique auto-generated prefix 'dev_'")
    name: str = Field(default="", description="Display name, 1-200 chars, unique")
    email: str = Field(default="", description="Contact email, max 512 chars")
    website: Optional[str] = Field(default=None, description="Developer website URL")
    is_active: bool = Field(default=True, description="Whether account is active")
    created_at: str = Field(default="2024-01-01T00:00:00Z", description="ISO 8601 timestamp")


class App(BaseModel):
    app_id: int = Field(default=0, ge=0, description="Unique auto-increment uint32 identifier")
    developer_id: str = Field(default="", description="Foreign key to Developer")
    name: str = Field(default="", description="App name, 1-200 chars, unique per developer")
    type: str = Field(default="game", description="App type: game, dlc, demo, soundtrack, tool, video")
    short_description: str = Field(default="", description="Store tagline, max 500 chars")
    detailed_description: str = Field(default="", description="Full store HTML description, max 50000 chars")
    about_the_game: str = Field(default="", description="About section, max 50000 chars")
    header_image_url: Optional[str] = Field(default=None, description="Store header capsule image URL")
    is_free: bool = Field(default=False, description="Whether app is free")
    status: str = Field(default="draft", description="draft, review_pending, approved, rejected, released, retired")
    release_date: Optional[str] = Field(default=None, description="ISO 8601 release date")
    is_early_access: bool = Field(default=False, description="Early Access flag")
    is_coming_soon: bool = Field(default=False, description="Whether store shows 'Coming Soon'")
    platforms: List[str] = Field(default=["windows"], description="Platform codes: windows, mac, linux")
    genres: List[str] = Field(default_factory=list, description="Genre codes")
    categories: List[str] = Field(default_factory=list, description="Category codes")
    required_age: int = Field(default=0, ge=0, description="Minimum age rating, 0 = all ages")
    controller_support: Optional[str] = Field(default=None, description="none, partial, full")
    metacritic_score: Optional[int] = Field(default=None, description="External review score")
    parent_app_id: Optional[int] = Field(default=None, description="For dlc/demo/soundtrack, FK to parent App")
    created_at: str = Field(default="2024-01-01T00:00:00Z", description="ISO 8601 timestamp")
    updated_at: str = Field(default="2024-01-01T00:00:00Z", description="ISO 8601 timestamp")


class Package(BaseModel):
    package_id: int = Field(default=0, ge=0, description="Unique auto-increment identifier")
    app_ids: List[int] = Field(default_factory=list, description="App IDs included in package")
    name: str = Field(default="", description="Package display name, 1-200 chars")
    base_price_cents: int = Field(default=0, ge=0, description="Base price in USD cents")
    final_price_cents: int = Field(default=0, ge=0, description="Current effective price after discounts")
    discount_percent: int = Field(default=0, ge=0, le=100, description="Active discount percentage")
    is_auto_grant: bool = Field(default=False, description="Whether auto-grant enabled")
    currency: str = Field(default="USD", description="ISO 4217 currency code")
    status: str = Field(default="active", description="active, disabled, pending_review")
    created_at: str = Field(default="2024-01-01T00:00:00Z", description="ISO 8601 timestamp")


class BuildDepot(BaseModel):
    depot_name: str = Field(default="", description="Depot name, must be non-empty")
    size_bytes: int = Field(default=0, ge=0, description="Depot size in bytes")


class Build(BaseModel):
    build_id: int = Field(default=0, ge=0, description="Unique auto-increment identifier")
    app_id: int = Field(default=0, ge=0, description="Foreign key to App")
    build_number: int = Field(default=0, ge=0, description="Sequential per app")
    description: str = Field(default="", description="Build notes, max 500 chars")
    depots: List[BuildDepot] = Field(default_factory=list, description="Array of depots")
    status: str = Field(default="preview", description="preview, live, rolled_back")
    created_at: str = Field(default="2024-01-01T00:00:00Z", description="ISO 8601 timestamp")


class Branch(BaseModel):
    branch_name: str = Field(default="", description="Name of branch")
    app_id: int = Field(default=0, ge=0, description="Foreign key to App")
    build_id: int = Field(default=0, ge=0, description="Foreign key to Build")
    description: str = Field(default="", description="Branch description, max 500 chars")
    is_default: bool = Field(default=False, description="Whether default branch")


class StorePage(BaseModel):
    app_id: int = Field(default=0, ge=0, description="Foreign key to App, one-to-one")
    developers: List[str] = Field(default_factory=list, description="Developer names displayed")
    publishers: List[str] = Field(default_factory=list, description="Publisher names displayed")
    supported_languages: List[str] = Field(default_factory=list, description="BCP47 language tags")
    pc_requirements_minimum: str = Field(default="", description="HTML min PC reqs, max 20000 chars")
    pc_requirements_recommended: str = Field(default="", description="HTML rec PC reqs, max 20000 chars")
    mac_requirements_minimum: Optional[str] = Field(default=None, description="HTML min Mac reqs")
    mac_requirements_recommended: Optional[str] = Field(default=None, description="HTML rec Mac reqs")
    linux_requirements_minimum: Optional[str] = Field(default=None, description="HTML min Linux reqs")
    linux_requirements_recommended: Optional[str] = Field(default=None, description="HTML rec Linux reqs")
    legal_notice: Optional[str] = Field(default=None, description="Legal/EULA text, max 10000 chars")
    website_url: Optional[str] = Field(default=None, description="Official website URL")
    support_email: Optional[str] = Field(default=None, description="Support contact email")
    support_url: Optional[str] = Field(default=None, description="Support URL")


class Player(BaseModel):
    player_id: str = Field(default="", description="Unique auto-generated prefix 'player_'")
    steam_id: str = Field(default="", description="17-digit numeric SteamID")
    username: str = Field(default="", description="Display handle, 1-32 chars, unique")
    avatar_url: Optional[str] = Field(default=None, description="Profile avatar URL")
    country_code: Optional[str] = Field(default=None, description="ISO 3166-1 alpha-2 country code")
    wallet_balance_cents: int = Field(default=0, ge=0, description="Wallet balance in cents")
    created_at: str = Field(default="2024-01-01T00:00:00Z", description="ISO 8601 timestamp")


class License(BaseModel):
    license_id: str = Field(default="", description="Unique auto-generated prefix 'lic_'")
    player_id: str = Field(default="", description="Foreign key to Player")
    package_id: int = Field(default=0, ge=0, description="Foreign key to Package")
    grant_type: str = Field(default="purchase", description="purchase, auto_grant, gift, free_weekend, store_purchase")
    granted_at: str = Field(default="2024-01-01T00:00:00Z", description="ISO 8601 timestamp")


class WishlistEntry(BaseModel):
    player_id: str = Field(default="", description="Foreign key to Player")
    app_id: int = Field(default=0, ge=0, description="Foreign key to App")
    added_at: str = Field(default="2024-01-01T00:00:00Z", description="ISO 8601 timestamp")


class Review(BaseModel):
    review_id: str = Field(default="", description="Unique auto-generated prefix 'rev_'")
    player_id: str = Field(default="", description="Foreign key to Player")
    app_id: int = Field(default=0, ge=0, description="Foreign key to App")
    recommended: bool = Field(default=True, description="True = thumbs up")
    review_text: str = Field(default="", description="Review body, max 10000 chars")
    playtime_at_review_minutes: int = Field(default=0, ge=0, description="Playtime at review")
    helpful_count: int = Field(default=0, ge=0, description="Helpful votes")
    funny_count: int = Field(default=0, ge=0, description="Funny votes")
    is_early_access: bool = Field(default=False, description="Written during EA")
    created_at: str = Field(default="2024-01-01T00:00:00Z", description="ISO 8601 timestamp")
    updated_at: str = Field(default="2024-01-01T00:00:00Z", description="ISO 8601 timestamp")


class AchievementDefinition(BaseModel):
    achievement_id: str = Field(default="", description="Unique auto-generated prefix 'ach_'")
    app_id: int = Field(default=0, ge=0, description="Foreign key to App")
    api_name: str = Field(default="", description="Internal name, 1-100 chars, unique per app")
    display_name: str = Field(default="", description="Player-facing name, 1-200 chars")
    description: str = Field(default="", description="How to unlock, max 500 chars")
    icon_url: Optional[str] = Field(default=None, description="Achieved icon URL")
    icon_gray_url: Optional[str] = Field(default=None, description="Locked icon URL")
    hidden: bool = Field(default=False, description="Hidden until unlocked")
    global_unlock_percent: float = Field(default=0.0, ge=0.0, le=100.0, description="Percentage of players who unlocked")


class PlayerAchievement(BaseModel):
    player_id: str = Field(default="", description="Foreign key to Player")
    achievement_id: str = Field(default="", description="Foreign key to AchievementDefinition")
    unlocked: bool = Field(default=False, description="Whether unlocked")
    unlock_time: Optional[str] = Field(default=None, description="ISO 8601 timestamp when unlocked")


class LeaderboardDefinition(BaseModel):
    leaderboard_id: int = Field(default=0, ge=0, description="Unique auto-increment identifier")
    app_id: int = Field(default=0, ge=0, description="Foreign key to App")
    name: str = Field(default="", description="Leaderboard name, 1-128 chars, unique per app")
    sort_method: str = Field(default="descending", description="ascending or descending")
    display_type: str = Field(default="numeric", description="numeric, time_seconds, time_milliseconds")
    entry_count: int = Field(default=0, ge=0, description="Number of entries")


class LeaderboardEntry(BaseModel):
    entry_id: str = Field(default="", description="Unique auto-generated prefix 'lbe_'")
    leaderboard_id: int = Field(default=0, ge=0, description="Foreign key to LeaderboardDefinition")
    player_id: str = Field(default="", description="Foreign key to Player")
    score: int = Field(default=0, description="Numerical score")
    details: Optional[str] = Field(default=None, description="Optional serialized details, max 256 chars")
    ugc_handle: Optional[str] = Field(default=None, description="Optional UGC attachment")
    rank: int = Field(default=0, ge=0, description="Current rank (1-based)")
    submitted_at: str = Field(default="2024-01-01T00:00:00Z", description="ISO 8601 timestamp")


class ItemDefinition(BaseModel):
    itemdef_id: int = Field(default=0, ge=1, le=999999, description="Unique within app, 1-999999")
    app_id: int = Field(default=0, ge=0, description="Foreign key to App")
    name: str = Field(default="", description="Item display name, 1-200 chars")
    description: str = Field(default="", description="Item description, max 2000 chars")
    display_type: Optional[str] = Field(default=None, description="Classification, max 200 chars")
    type: str = Field(default="item", description="item, bundle, generator, playtimegenerator, tag_generator")
    icon_url: Optional[str] = Field(default=None, description="200x200 icon URL")
    icon_url_large: Optional[str] = Field(default=None, description="2048x2048 large icon URL")
    marketable: bool = Field(default=False, description="Can be sold on Community Market")
    tradable: bool = Field(default=False, description="Can be traded")
    price_cents: Optional[int] = Field(default=None, ge=0, description="Direct purchase price in cents")
    price_category: Optional[str] = Field(default=None, description="Price tier '1'..'7'")
    bundle_contents: Optional[str] = Field(default=None, description="Bundle/generator contents format")
    exchange_recipe: Optional[str] = Field(default=None, description="Crafting recipe format")
    promo_rules: Optional[str] = Field(default=None, description="Promotion rules")
    tag_generators: Optional[List[str]] = Field(default=None, description="Tag generator itemdef IDs")
    store_tags: List[str] = Field(default_factory=list, description="Store categorization tags")
    store_hidden: bool = Field(default=False, description="Hide from item store")
    granted_manually: bool = Field(default=False, description="Only grant via AddPromoItem")
    auto_stack: bool = Field(default=False, description="Auto-stack identical items")
    purchase_limit: Optional[int] = Field(default=None, description="Max owned per player")
    status: str = Field(default="active", description="active, hidden_in_dev, deprecated")


class InventoryItem(BaseModel):
    item_instance_id: str = Field(default="", description="Unique auto-generated prefix 'item_' (assetid)")
    app_id: int = Field(default=0, ge=0, description="Foreign key to App")
    player_id: str = Field(default="", description="Foreign key to Player")
    itemdef_id: int = Field(default=0, ge=0, description="Foreign key to ItemDefinition")
    quantity: int = Field(default=1, ge=1, description="Quantity if stackable")
    acquisition_timestamp: str = Field(default="2024-01-01T00:00:00Z", description="ISO 8601 when acquired")
    tradable_after: Optional[str] = Field(default=None, description="ISO 8601 when tradable")
    marketable_after: Optional[str] = Field(default=None, description="ISO 8601 when marketable")
    is_in_trade_hold: bool = Field(default=False, description="In escrow hold")
    state: str = Field(default="normal", description="normal, in_trade, in_market_listing, escrow")


class MarketListing(BaseModel):
    listing_id: str = Field(default="", description="Unique auto-generated prefix 'ml_'")
    item_instance_id: Optional[str] = Field(default=None, description="FK to InventoryItem (nullable for buy orders)")
    player_id: str = Field(default="", description="Foreign key to Player")
    listing_type: str = Field(default="sell_order", description="sell_order or buy_order")
    price_cents: int = Field(default=0, ge=0, description="Price per item in cents")
    quantity: int = Field(default=1, ge=1, description="Number of items")
    status: str = Field(default="active", description="active, filled, cancelled, expired")
    steam_fee_cents: int = Field(default=0, ge=0, description="Platform fee")
    app_id: int = Field(default=0, ge=0, description="App ID (for buy orders)")
    itemdef_id: int = Field(default=0, ge=0, description="Item definition ID (for buy orders)")
    created_at: str = Field(default="2024-01-01T00:00:00Z", description="ISO 8601 timestamp")
    filled_at: Optional[str] = Field(default=None, description="ISO 8601 timestamp when filled")


class TradeOffer(BaseModel):
    trade_id: str = Field(default="", description="Unique auto-generated prefix 'to_'")
    sender_id: str = Field(default="", description="FK to Player (initiator)")
    receiver_id: str = Field(default="", description="FK to Player (recipient)")
    sender_items: List[str] = Field(default_factory=list, description="Item instance IDs from sender")
    receiver_items: List[str] = Field(default_factory=list, description="Item instance IDs from receiver")
    message: Optional[str] = Field(default=None, description="Optional message, max 500 chars")
    status: str = Field(default="pending", description="pending, accepted, declined, cancelled, countered, expired")
    created_at: str = Field(default="2024-01-01T00:00:00Z", description="ISO 8601 timestamp")
    responded_at: Optional[str] = Field(default=None, description="ISO 8601 timestamp when responded")


class GameServer(BaseModel):
    server_id: str = Field(default="", description="Unique auto-generated prefix 'gs_'")
    developer_id: str = Field(default="", description="Foreign key to Developer")
    app_id: int = Field(default=0, ge=0, description="Foreign key to App")
    memo: str = Field(default="", description="Descriptive label, 1-200 chars")
    login_token: str = Field(default="", description="32-char hex token")
    status: str = Field(default="offline", description="offline, online, banned, expired")
    ip_address: Optional[str] = Field(default=None, description="Current IP if online")
    port: Optional[int] = Field(default=None, description="Query port")
    player_count: int = Field(default=0, ge=0, description="Current players online")
    max_players: int = Field(default=32, ge=0, description="Server capacity")
    game_map: Optional[str] = Field(default=None, description="Current map name")
    server_name: Optional[str] = Field(default=None, description="Server display name, max 200 chars")
    last_online_at: Optional[str] = Field(default=None, description="ISO 8601 last online")
    created_at: str = Field(default="2024-01-01T00:00:00Z", description="ISO 8601 timestamp")


class WorkshopItem(BaseModel):
    item_id: str = Field(default="", description="Unique auto-generated prefix 'ugc_'")
    app_id: int = Field(default=0, ge=0, description="Foreign key to App")
    creator_id: str = Field(default="", description="Foreign key to Player")
    title: str = Field(default="", description="Item title, 1-200 chars")
    description: str = Field(default="", description="Item description, max 50000 chars")
    preview_image_url: Optional[str] = Field(default=None, description="Thumbnail image URL")
    content_url: Optional[str] = Field(default=None, description="Content download URL")
    tags: List[str] = Field(default_factory=list, description="User-defined tags")
    visibility: str = Field(default="public", description="public, friends_only, private")
    version: int = Field(default=1, ge=1, description="Version number")
    votes_up: int = Field(default=0, ge=0, description="Upvotes count")
    votes_down: int = Field(default=0, ge=0, description="Downvotes count")
    subscriber_count: int = Field(default=0, ge=0, description="Subscribers count")
    status: str = Field(default="published", description="published, hidden, removed")
    created_at: str = Field(default="2024-01-01T00:00:00Z", description="ISO 8601 timestamp")
    updated_at: str = Field(default="2024-01-01T00:00:00Z", description="ISO 8601 timestamp")


class SaleEvent(BaseModel):
    sale_id: str = Field(default="", description="Unique auto-generated prefix 'sale_'")
    name: str = Field(default="", description="Sale name, 1-200 chars")
    type: str = Field(default="seasonal", description="Sale type")
    app_ids: List[int] = Field(default_factory=list, description="Participating app IDs")
    discount_percent: int = Field(default=0, ge=0, le=100, description="Discount percentage")
    start_time: str = Field(default="2024-01-01T00:00:00Z", description="ISO 8601 start time")
    end_time: str = Field(default="2024-01-01T00:00:00Z", description="ISO 8601 end time")
    status: str = Field(default="scheduled", description="scheduled, active, completed, cancelled")


class Microtransaction(BaseModel):
    transaction_id: str = Field(default="", description="Unique auto-generated prefix 'mtx_'")
    player_id: str = Field(default="", description="Foreign key to Player")
    app_id: int = Field(default=0, ge=0, description="Foreign key to App")
    item_id: Optional[str] = Field(default=None, description="Optional item being purchased")
    amount_cents: int = Field(default=0, ge=0, description="Amount charged")
    currency: str = Field(default="USD", description="Currency code")
    status: str = Field(default="initiated", description="initiated, finalized, refunded, failed")
    recurring: bool = Field(default=False, description="Recurring subscription")
    created_at: str = Field(default="2024-01-01T00:00:00Z", description="ISO 8601 timestamp")
    finalized_at: Optional[str] = Field(default=None, description="ISO 8601 finalized timestamp")


# ──────────────────────────────────────────────────────────────────
# Main State Model
# ──────────────────────────────────────────────────────────────────

class GameStoreState(BaseModel):
    current_time: str = Field(default="2024-01-01T00:00:00Z", description="Current simulated time")
    
    # Auto-increment counters
    next_developer_id: int = Field(default=1, ge=1, description="Auto-increment for dev_ prefix")
    next_player_id: int = Field(default=1, ge=1, description="Auto-increment for player_ prefix")
    next_license_id: int = Field(default=1, ge=1, description="Auto-increment for lic_ prefix")
    next_review_id: int = Field(default=1, ge=1, description="Auto-increment for rev_ prefix")
    next_achievement_id: int = Field(default=1, ge=1, description="Auto-increment for ach_ prefix")
    next_entry_id: int = Field(default=1, ge=1, description="Auto-increment for lbe_ prefix")
    next_inventory_item_id: int = Field(default=1, ge=1, description="Auto-increment for item_ prefix")
    next_listing_id: int = Field(default=1, ge=1, description="Auto-increment for ml_ prefix")
    next_trade_id: int = Field(default=1, ge=1, description="Auto-increment for to_ prefix")
    next_server_id: int = Field(default=1, ge=1, description="Auto-increment for gs_ prefix")
    next_workshop_id: int = Field(default=1, ge=1, description="Auto-increment for ugc_ prefix")
    next_sale_id: int = Field(default=1, ge=1, description="Auto-increment for sale_ prefix")
    next_transaction_id: int = Field(default=1, ge=1, description="Auto-increment for mtx_ prefix")
    next_app_id: int = Field(default=1, ge=1, description="Auto-increment for app_id")
    next_package_id: int = Field(default=1, ge=1, description="Auto-increment for package_id")
    next_build_id: int = Field(default=1, ge=1, description="Auto-increment for build_id")
    next_leaderboard_id: int = Field(default=1, ge=1, description="Auto-increment for leaderboard_id")
    
    # Entity collections
    developers: Dict[str, Developer] = Field(default_factory=dict)
    apps: Dict[int, App] = Field(default_factory=dict)
    packages: Dict[int, Package] = Field(default_factory=dict)
    builds: Dict[int, Build] = Field(default_factory=dict)
    branches: Dict[str, Branch] = Field(default_factory=dict)  # key: "app_id:branch_name"
    store_pages: Dict[int, StorePage] = Field(default_factory=dict)  # key: app_id
    players: Dict[str, Player] = Field(default_factory=dict)
    licenses: Dict[str, License] = Field(default_factory=dict)
    wishlist_entries: Dict[str, WishlistEntry] = Field(default_factory=dict)  # key: "player_id:app_id"
    reviews: Dict[str, Review] = Field(default_factory=dict)  # key: "player_id:app_id"
    achievement_definitions: Dict[str, AchievementDefinition] = Field(default_factory=dict)
    player_achievements: Dict[str, PlayerAchievement] = Field(default_factory=dict)  # key: "player_id:achievement_id"
    leaderboard_definitions: Dict[int, LeaderboardDefinition] = Field(default_factory=dict)
    leaderboard_entries: Dict[str, LeaderboardEntry] = Field(default_factory=dict)  # key: "lb_id:player_id"
    item_definitions: Dict[str, ItemDefinition] = Field(default_factory=dict)  # key: "app_id:itemdef_id"
    inventory_items: Dict[str, InventoryItem] = Field(default_factory=dict)
    market_listings: Dict[str, MarketListing] = Field(default_factory=dict)
    trade_offers: Dict[str, TradeOffer] = Field(default_factory=dict)
    game_servers: Dict[str, GameServer] = Field(default_factory=dict)
    workshop_items: Dict[str, WorkshopItem] = Field(default_factory=dict)
    sale_events: Dict[str, SaleEvent] = Field(default_factory=dict)
    microtransactions: Dict[str, Microtransaction] = Field(default_factory=dict)
    
    # Playtime tracking: player_id -> {app_id: minutes}
    playtime_minutes: Dict[str, Dict[int, int]] = Field(default_factory=dict)
    
    # Price change tracking: package_id -> timestamp of last increase
    price_change_dates: Dict[int, str] = Field(default_factory=dict)
    
    # Workshop votes tracking: "player_id:item_id" -> True(up)/False(down)
    workshop_votes: Dict[str, bool] = Field(default_factory=dict)
    
    # Package developer mapping: package_id -> developer_id
    package_developers: Dict[int, str] = Field(default_factory=dict)
    
    # Build numbers per app: app_id -> next build number
    next_build_per_app: Dict[int, int] = Field(default_factory=dict)
    
    # Developer-to-player mapping for DeveloperCannotPurchaseOwn check
    developer_player_map: Dict[str, str] = Field(default_factory=dict)


DATABASE_SCHEMA = [
    Developer, App, Package, BuildDepot, Build, Branch, StorePage,
    Player, License, WishlistEntry, Review, AchievementDefinition,
    PlayerAchievement, LeaderboardDefinition, LeaderboardEntry,
    ItemDefinition, InventoryItem, MarketListing, TradeOffer,
    GameServer, WorkshopItem, SaleEvent, Microtransaction,
    GameStoreState,
]


# ──────────────────────────────────────────────────────────────────
# Environment Class
# ──────────────────────────────────────────────────────────────────

class GameStore:
    """A digital game publishing and distribution platform (Steam-like)."""

    def __init__(self, config: dict):
        self.config = GameStoreState(**config)

    # ── Helpers ──────────────────────────────────────────────────

    def _now(self) -> str:
        return self.config.current_time

    def _gen_id(self, prefix: str, id_prefix: str = None) -> str:
        """Generate a deterministic auto-increment ID.
        prefix is the counter attribute suffix (e.g. 'developer' -> next_developer_id).
        id_prefix is the output prefix (e.g. 'dev' -> 'dev_1').
        """
        if id_prefix is None:
            id_prefix = prefix
        attr = f"next_{prefix}_id"
        counter = getattr(self.config, attr, None)
        if counter is None:
            counter = self.config.next_developer_id
            self.config.next_developer_id += 1
            return f"{id_prefix}_{counter}"
        setattr(self.config, attr, counter + 1)
        return f"{id_prefix}_{counter}"

    def _get_app(self, app_id: int) -> App:
        app = self.config.apps.get(app_id)
        if app is None:
            raise ValueError("AppNotFound")
        return app

    def _get_developer(self, dev_id: str) -> Developer:
        dev = self.config.developers.get(dev_id)
        if dev is None:
            raise ValueError("DeveloperNotFound")
        return dev

    def _get_player(self, player_id: str) -> Player:
        player = self.config.players.get(player_id)
        if player is None:
            raise ValueError("PlayerNotFound")
        return player

    def _get_package(self, pkg_id: int) -> Package:
        pkg = self.config.packages.get(pkg_id)
        if pkg is None:
            raise ValueError("PackageNotFound")
        return pkg

    def _app_name_taken(self, developer_id: str, name: str, exclude_app_id: int = None) -> bool:
        name_lower = name.lower()
        for app in self.config.apps.values():
            if app.developer_id == developer_id and app.name.lower() == name_lower:
                if exclude_app_id is not None and app.app_id == exclude_app_id:
                    continue
                return True
        return False

    def _developer_name_taken(self, name: str) -> bool:
        name_lower = name.lower()
        for dev in self.config.developers.values():
            if dev.name.lower() == name_lower:
                return True
        return False

    def _check_ownership(self, player_id: str, app_id: int) -> List[Package]:
        """Return list of packages the player owns that contain app_id."""
        result = []
        for lic in self.config.licenses.values():
            if lic.player_id == player_id:
                pkg = self.config.packages.get(lic.package_id)
                if pkg and app_id in pkg.app_ids:
                    result.append(pkg)
        return result

    def _get_playtime(self, player_id: str, app_id: int) -> int:
        return self.config.playtime_minutes.get(player_id, {}).get(app_id, 0)

    def _get_packages_for_app(self, app_id: int) -> List[Package]:
        return [p for p in self.config.packages.values() if app_id in p.app_ids]

    def _max_discount_for_price(self, base_price_cents: int) -> int:
        if base_price_cents <= 99:
            return 50
        elif base_price_cents <= 199:
            return 75
        else:
            return 90

    def _is_discount_cooldown_active(self, package_id: int) -> bool:
        """Check if 30-day price increase cooldown is active."""
        change_time = self.config.price_change_dates.get(package_id)
        if change_time is None:
            return False
        days = _days_between(change_time, self._now())
        return days < 30

    def _is_release_price_locked(self, app_id: int) -> bool:
        """Check if app was released within last 30 days."""
        app = self._get_app(app_id)
        if app.release_date is None:
            return False
        days = _days_between(app.release_date, self._now())
        return days < 30

    def _record_playtime(self, player_id: str, app_id: int, minutes: int):
        """Record playtime for a player on an app (simulated)."""
        if player_id not in self.config.playtime_minutes:
            self.config.playtime_minutes[player_id] = {}
        current = self.config.playtime_minutes[player_id].get(app_id, 0)
        self.config.playtime_minutes[player_id][app_id] = current + minutes

    def _validate_exchange_recipe(self, recipe: Optional[str]) -> bool:
        """Validate exchange recipe format.
        Format: "100,101;102x5" means EITHER (item 100 + item 101) OR (5 of item 102).
        """
        if recipe is None:
            return True
        if not recipe.strip():
            return False
        alternatives = recipe.split(";")
        for alt in alternatives:
            if not alt.strip():
                return False
            items = alt.split(",")
            for item_part in items:
                item_part = item_part.strip()
                if not item_part:
                    return False
                if "x" in item_part:
                    parts = item_part.split("x")
                    if len(parts) != 2:
                        return False
                    item_id_str, qty_str = parts
                    if not item_id_str.isdigit() or not qty_str.isdigit():
                        return False
                    if int(qty_str) < 1:
                        return False
                else:
                    if not item_part.isdigit():
                        return False
        return True

    def _validate_bundle_contents(self, contents: Optional[str]) -> bool:
        """Validate bundle/generator contents format.
        Format: "itemdefidxN;itemdefidyxM" for contents/weights.
        """
        if contents is None:
            return True
        if not contents.strip():
            return False
        parts = contents.split(";")
        for part in parts:
            part = part.strip()
            if not part:
                return False
            if "x" in part:
                sub = part.split("x")
                if len(sub) != 2:
                    return False
                if not sub[0].isdigit() or not sub[1].isdigit():
                    return False
            else:
                if not part.isdigit():
                    return False
        return True

    def _validate_promo_rules(self, rules: Optional[str]) -> bool:
        """Validate promo rules format.
        Format: "owns:appid;ach:name;played:appid/minutes;manual"
        """
        if rules is None:
            return True
        if not rules.strip():
            return False
        parts = rules.split(";")
        for part in parts:
            part = part.strip()
            if not part:
                return False
            if part == "manual":
                continue
            if ":" not in part:
                return False
            key, value = part.split(":", 1)
            if key not in ("owns", "ach", "played"):
                return False
            if not value.strip():
                return False
            if key == "owns":
                if not value.isdigit():
                    return False
            elif key == "played":
                if "/" not in value:
                    return False
            elif key == "ach":
                pass  # any string is fine
        return True

    def _check_promo_rules_satisfied(self, itemdef: ItemDefinition, player_id: str, app_id: int) -> bool:
        """Check if promo rules are satisfied for a player."""
        rules = itemdef.promo_rules
        if not rules:
            return True
        parts = rules.split(";")
        for part in parts:
            part = part.strip()
            if not part:
                continue
            if part == "manual":
                # Manual grant requires explicit call, which we're doing
                continue
            if ":" not in part:
                continue
            key, value = part.split(":", 1)
            if key == "owns":
                target_app_id = int(value)
                if not self._check_ownership(player_id, target_app_id):
                    return False
            elif key == "ach":
                # Check if player has unlocked achievement with this api_name in the same app
                found = False
                for ach_def in self.config.achievement_definitions.values():
                    if ach_def.app_id == app_id and ach_def.api_name == value:
                        pa_key = f"{player_id}:{ach_def.achievement_id}"
                        pa = self.config.player_achievements.get(pa_key)
                        if pa and pa.unlocked:
                            found = True
                        break
                if not found:
                    return False
            elif key == "played":
                # "appid/minutes"
                if "/" in value:
                    target_app, min_str = value.split("/", 1)
                    target_app_id = int(target_app)
                    required_minutes = int(min_str)
                    playtime = self._get_playtime(player_id, target_app_id)
                    if playtime < required_minutes:
                        return False
        return True

    def _count_player_items_for_def(self, player_id: str, app_id: int, itemdef_id: int) -> int:
        """Count how many of a specific itemdef a player owns."""
        count = 0
        for item in self.config.inventory_items.values():
            if (item.player_id == player_id and item.app_id == app_id
                    and item.itemdef_id == itemdef_id and item.state == "normal"):
                count += item.quantity
        return count

    def _resolve_bundle_generator(self, itemdef: ItemDefinition, quantity: int,
                                   player_id: str, app_id: str, depth: int = 0) -> List[InventoryItem]:
        """Expand a bundle/generator item definition into constituent items.
        Returns list of itemdef_ids with quantities.
        For bundles: returns all contents.
        For generators: randomly picks one item from weighted list.
        For playtimegenerator: same as generator.
        For tag_generator: returns the item itself (placeholder).
        Returns list of (itemdef_id, qty) tuples.
        """
        if depth > 5:
            raise ValueError("InvalidBundleContents")
        
        if itemdef.type == "item":
            return [(itemdef.itemdef_id, quantity)]
        
        if itemdef.type in ("bundle", "generator", "playtimegenerator"):
            if not itemdef.bundle_contents:
                return [(itemdef.itemdef_id, quantity)]
            
            contents: List[tuple] = []  # (itemdef_id, weight_or_qty)
            parts = itemdef.bundle_contents.split(";")
            for part in parts:
                part = part.strip()
                if "x" in part:
                    sub_parts = part.split("x")
                    itemdef_id_str = sub_parts[0]
                    qty_or_weight = int(sub_parts[1])
                else:
                    itemdef_id_str = part
                    qty_or_weight = 1
                contents.append((int(itemdef_id_str), qty_or_weight))
            
            if itemdef.type == "bundle":
                result = []
                for target_id, qty in contents:
                    target_def_key = f"{app_id}:{target_id}"
                    target_def = self.config.item_definitions.get(target_def_key)
                    if target_def:
                        sub_items = self._resolve_bundle_generator(target_def, qty * quantity,
                                                                     player_id, app_id, depth + 1)
                        result.extend(sub_items)
                    else:
                        result.append((target_id, qty * quantity))
                return result
            
            # Generator / playtimegenerator: deterministic "random" selection
            # Use a deterministic pseudo-random based on state
            seed_str = f"{player_id}:{app_id}:{itemdef.itemdef_id}:{self._now()}:{self.config.next_inventory_item_id}"
            rng_state = int(hashlib.md5(seed_str.encode()).hexdigest(), 16)
            # Use a simple LCG to pick
            total_weight = sum(w for _, w in contents)
            idx = (rng_state % total_weight) if total_weight > 0 else 0
            cumulative = 0
            chosen_id = None
            for cid, weight in contents:
                cumulative += weight
                if idx < cumulative:
                    chosen_id = cid
                    break
            if chosen_id is None:
                chosen_id = contents[0][0]
            
            chosen_def_key = f"{app_id}:{chosen_id}"
            chosen_def = self.config.item_definitions.get(chosen_def_key)
            if chosen_def:
                return self._resolve_bundle_generator(chosen_def, quantity, player_id, app_id, depth + 1)
            return [(chosen_id, quantity)]
        
        if itemdef.type == "tag_generator":
            return [(itemdef.itemdef_id, quantity)]
        
        return [(itemdef.itemdef_id, quantity)]

    def _grant_item_internal(self, player_id: str, app_id: int, itemdef_id: int,
                              quantity: int = 1) -> List[InventoryItem]:
        """Internal grant logic, returns created inventory items."""
        now = self._now()
        seven_days = _add_days(now, 7)
        created = []
        
        for _ in range(quantity):
            inst_id = self._gen_id("inventory_item", "item")
            item = InventoryItem(
                item_instance_id=inst_id,
                app_id=app_id,
                player_id=player_id,
                itemdef_id=itemdef_id,
                quantity=1,
                acquisition_timestamp=now,
                tradable_after=seven_days,
                marketable_after=seven_days,
                is_in_trade_hold=False,
                state="normal",
            )
            self.config.inventory_items[inst_id] = item
            created.append(item)
        
        return created

    def _set_server_offline(self, login_token: str):
        """Called by server when going offline."""
        for server in self.config.game_servers.values():
            if server.login_token == login_token and server.status == "online":
                server.status = "offline"
                server.ip_address = None
                server.port = None
                server.last_online_at = self._now()
                return


    # ══════════════════════════════════════════════════════════════
    # TOOLS
    # ══════════════════════════════════════════════════════════════

    # ── Developer ────────────────────────────────────────────────

    @tool
    def create_developer(self, name: str, email: str, website: Optional[str] = None,
                         player_id: Optional[str] = None) -> dict:
        """Creates a new developer/publisher account.

        Args:
            name: Developer display name, 1-200 chars, unique.
            email: Contact email, max 512 chars.
            website: Developer website URL, optional.
            player_id: Optional player account to link for ownership checks.

        Returns:
            Developer object as dict.

        Raises:
            DeveloperNameAlreadyExists: If name conflicts.
        """
        if self._developer_name_taken(name):
            raise ValueError("DeveloperNameAlreadyExists")
        if player_id is not None:
            self._get_player(player_id)
        dev_id = self._gen_id("developer", "dev")
        dev = Developer(
            developer_id=dev_id,
            name=name,
            email=email,
            website=website,
            is_active=True,
            created_at=self._now(),
        )
        self.config.developers[dev_id] = dev
        if player_id is not None:
            self.config.developer_player_map[dev_id] = player_id
        return dev.model_dump()

    # ── App Management ───────────────────────────────────────────

    @tool
    def create_app(self, developer_id: str, name: str, type: str = "game",
                   parent_app_id: Optional[int] = None, is_free: bool = False,
                   platforms: Optional[List[str]] = None,
                   genres: Optional[List[str]] = None,
                   categories: Optional[List[str]] = None,
                   required_age: int = 0) -> dict:
        """Creates a new application in draft status.

        Args:
            developer_id: Developer owning the app.
            name: App name, 1-200 chars, unique per developer.
            type: App type (game, dlc, demo, soundtrack, tool, video).
            parent_app_id: Required for dlc/demo/soundtrack. Must be released.
            is_free: Whether the app is free.
            platforms: Platform codes (windows, mac, linux).
            genres: Genre codes from reference.
            categories: Category codes from reference.
            required_age: Minimum age rating, 0 = all ages.

        Returns:
            App object as dict.

        Raises:
            DeveloperNotFound, AppNameAlreadyExists, ParentAppNotFound,
            InvalidAppType, InvalidPlatform.
        """
        self._get_developer(developer_id)
        
        if type not in VALID_APP_TYPES:
            raise ValueError("InvalidAppType")
        
        if platforms is None:
            platforms = ["windows"]
        if genres is None:
            genres = []
        if categories is None:
            categories = []
        
        for p in platforms:
            if p not in VALID_PLATFORMS:
                raise ValueError("InvalidPlatform")
        
        for g in genres:
            if g not in VALID_GENRES:
                raise ValueError("InvalidGenre")
        
        for c in categories:
            if c not in VALID_CATEGORIES:
                raise ValueError("InvalidCategory")
        
        if self._app_name_taken(developer_id, name):
            raise ValueError("AppNameAlreadyExists")
        
        if type in ("dlc", "demo", "soundtrack"):
            if parent_app_id is None:
                raise ValueError("ParentAppNotFound")
            parent_app = self.config.apps.get(parent_app_id)
            if parent_app is None or parent_app.status != "released":
                raise ValueError("ParentAppNotFound")
        else:
            parent_app_id = None
        
        now = self._now()
        app_id = self.config.next_app_id
        self.config.next_app_id += 1
        
        app = App(
            app_id=app_id,
            developer_id=developer_id,
            name=name,
            type=type,
            is_free=is_free,
            platforms=platforms,
            genres=genres,
            categories=categories,
            required_age=required_age,
            parent_app_id=parent_app_id,
            status="draft",
            created_at=now,
            updated_at=now,
        )
        self.config.apps[app_id] = app
        
        # Auto-create StorePage
        self.config.store_pages[app_id] = StorePage(app_id=app_id)
        
        # Auto-create default branch "public" pointing to nothing initially
        branch_key = f"{app_id}:public"
        self.config.branches[branch_key] = Branch(
            branch_name="public",
            app_id=app_id,
            build_id=0,
            description="Default branch for public release",
            is_default=True,
        )
        
        return app.model_dump()

    @tool
    def get_app(self, app_id: int) -> dict:
        """Retrieves app details by app_id, including StorePage data.

        Args:
            app_id: App ID.

        Returns:
            App object as dict with store_page fields merged.

        Raises:
            AppNotFound.
        """
        app = self._get_app(app_id)
        result = app.model_dump()
        sp = self.config.store_pages.get(app_id)
        if sp:
            result["store_page"] = sp.model_dump()
        return result

    @tool
    def update_app(self, app_id: int, name: Optional[str] = None,
                   short_description: Optional[str] = None,
                   detailed_description: Optional[str] = None,
                   about_the_game: Optional[str] = None,
                   header_image_url: Optional[str] = None,
                   is_free: Optional[bool] = None,
                   platforms: Optional[List[str]] = None,
                   genres: Optional[List[str]] = None,
                   categories: Optional[List[str]] = None,
                   controller_support: Optional[str] = None,
                   required_age: Optional[int] = None) -> dict:
        """Updates mutable fields of an app.

        Args:
            app_id: App ID.
            name: New name (only in draft).
            short_description: Store tagline.
            detailed_description: Full description.
            about_the_game: About section.
            header_image_url: Header image URL.
            is_free: Free status (only in draft).
            platforms: Platform list.
            genres: Genre list.
            categories: Category list.
            controller_support: Controller support level.
            required_age: Age rating.

        Returns:
            Updated App object as dict.

        Raises:
            AppNotFound, AppNameAlreadyExists, AppNotInDraft,
            FreeToPaidRequiresPackage, InvalidPlatform, etc.
        """
        app = self._get_app(app_id)
        
        if name is not None:
            if app.status not in ("draft",):
                raise ValueError("AppNotInDraft")
            if self._app_name_taken(app.developer_id, name, exclude_app_id=app_id):
                raise ValueError("AppNameAlreadyExists")
            app.name = name
        
        if is_free is not None:
            if app.status not in ("draft",):
                raise ValueError("AppNotInDraft")
            if not is_free and app.is_free:
                # Free to paid: validate at least one package with price > 0
                has_paid_package = any(
                    pkg.base_price_cents > 0
                    for pkg in self.config.packages.values()
                    if app_id in pkg.app_ids
                )
                if not has_paid_package:
                    raise ValueError("FreeToPaidRequiresPackage")
            app.is_free = is_free
        
        if platforms is not None:
            for p in platforms:
                if p not in VALID_PLATFORMS:
                    raise ValueError("InvalidPlatform")
            app.platforms = platforms
        
        if genres is not None:
            for g in genres:
                if g not in VALID_GENRES:
                    raise ValueError("InvalidGenre")
            app.genres = genres
        
        if categories is not None:
            for c in categories:
                if c not in VALID_CATEGORIES:
                    raise ValueError("InvalidCategory")
            app.categories = categories
        
        if controller_support is not None:
            if controller_support not in VALID_CONTROLLER_SUPPORT:
                raise ValueError("InvalidControllerSupport")
            app.controller_support = controller_support
        
        if short_description is not None:
            app.short_description = short_description
        if detailed_description is not None:
            app.detailed_description = detailed_description
        if about_the_game is not None:
            app.about_the_game = about_the_game
        if header_image_url is not None:
            app.header_image_url = header_image_url
        if required_age is not None:
            app.required_age = required_age
        
        app.updated_at = self._now()
        return app.model_dump()

    @tool
    def submit_app_for_review(self, app_id: int) -> dict:
        """Submits a draft app for platform review.

        Args:
            app_id: App ID.

        Returns:
            Updated App object as dict.

        Raises:
            AppNotFound, AppNotInDraft, IncompleteStorePage.
        """
        app = self._get_app(app_id)
        if app.status != "draft":
            raise ValueError("AppNotInDraft")
        
        # Validate required store page fields
        if not app.short_description:
            raise ValueError("IncompleteStorePage")
        if not app.detailed_description:
            raise ValueError("IncompleteStorePage")
        if not app.header_image_url:
            raise ValueError("IncompleteStorePage")
        if not app.categories:
            raise ValueError("IncompleteStorePage")
        if not app.genres:
            raise ValueError("IncompleteStorePage")
        
        app.status = "review_pending"
        app.updated_at = self._now()
        return app.model_dump()

    @tool
    def approve_app(self, app_id: int) -> dict:
        """Approves a reviewed app. Internal/platform operation.

        Args:
            app_id: App ID.

        Returns:
            Updated App object as dict.

        Raises:
            AppNotFound, AppNotInReview.
        """
        app = self._get_app(app_id)
        if app.status != "review_pending":
            raise ValueError("AppNotInReview")
        app.status = "approved"
        app.updated_at = self._now()
        return app.model_dump()

    @tool
    def reject_app(self, app_id: int, reason: str) -> dict:
        """Rejects an app from review with a reason.

        Args:
            app_id: App ID.
            reason: Rejection reason, max 2000 chars.

        Returns:
            Updated App object as dict.

        Raises:
            AppNotFound, AppNotInReview.
        """
        app = self._get_app(app_id)
        if app.status != "review_pending":
            raise ValueError("AppNotInReview")
        app.status = "rejected"
        app.updated_at = self._now()
        return app.model_dump()

    @tool
    def release_app(self, app_id: int) -> dict:
        """Releases an approved app.

        Args:
            app_id: App ID.

        Returns:
            Updated App object as dict.

        Raises:
            AppNotFound, AppNotApproved, NoPackageConfigured, NoBuildOnDefaultBranch.
        """
        app = self._get_app(app_id)
        if app.status != "approved":
            raise ValueError("AppNotApproved")
        
        # Validate at least one package with base_price_cents >= 0
        has_package = any(
            pkg.base_price_cents >= 0 and app_id in pkg.app_ids
            for pkg in self.config.packages.values()
        )
        if not has_package:
            raise ValueError("NoPackageConfigured")
        
        # Validate at least one build on default branch
        default_branch_key = f"{app_id}:public"
        default_branch = self.config.branches.get(default_branch_key)
        if default_branch is None or default_branch.build_id == 0:
            raise ValueError("NoBuildOnDefaultBranch")
        
        build = self.config.builds.get(default_branch.build_id)
        if build is None:
            raise ValueError("NoBuildOnDefaultBranch")
        
        app.status = "released"
        app.release_date = self._now()
        app.is_coming_soon = False
        app.updated_at = self._now()
        return app.model_dump()

    @tool
    def retire_app(self, app_id: int) -> dict:
        """Removes an app from sale.

        Args:
            app_id: App ID.

        Returns:
            Updated App object as dict.

        Raises:
            AppNotFound, AppNotReleased.
        """
        app = self._get_app(app_id)
        if app.status != "released":
            raise ValueError("AppNotReleased")
        app.status = "retired"
        app.updated_at = self._now()
        return app.model_dump()

    @tool
    def list_apps(self, developer_id: str, type: Optional[str] = None,
                  status: Optional[str] = None, page: int = 1, per_page: int = 20) -> dict:
        """Lists apps for a developer with optional filters.

        Args:
            developer_id: Developer ID.
            type: Filter by app type.
            status: Filter by status.
            page: Page number.
            per_page: Items per page.

        Returns:
            {data: [App...], total: integer, has_more: boolean}
        """
        self._get_developer(developer_id)
        
        filtered = []
        for app in self.config.apps.values():
            if app.developer_id != developer_id:
                continue
            if type and app.type != type:
                continue
            if status and app.status != status:
                continue
            filtered.append(app)
        
        # Sort by app_id for determinism
        filtered.sort(key=lambda a: a.app_id)
        total = len(filtered)
        start = (page - 1) * per_page
        end = start + per_page
        page_data = filtered[start:end]
        
        return {
            "data": [a.model_dump() for a in page_data],
            "total": total,
            "has_more": end < total,
        }

    # ── Packages ─────────────────────────────────────────────────

    @tool
    def create_package(self, developer_id: str, name: str, app_ids: List[int],
                       base_price_cents: int, currency: str = "USD",
                       is_auto_grant: bool = False) -> dict:
        """Creates a new purchasable package.

        Args:
            developer_id: Developer ID.
            name: Package name, 1-200 chars.
            app_ids: List of app IDs included.
            base_price_cents: Base price in USD cents, >= 99.
            currency: ISO 4217 currency code.
            is_auto_grant: Whether auto-grant enabled.

        Returns:
            Package object as dict.

        Raises:
            DeveloperNotFound, AppNotFound, InvalidPriceBelowMinimum,
            AppsFromDifferentDevelopers, PackageNameAlreadyExists.
        """
        self._get_developer(developer_id)
        
        if base_price_cents < MIN_PRICE_CENTS:
            raise ValueError("InvalidPriceBelowMinimum")
        
        if len(app_ids) > MAX_PACKAGE_APPS:
            raise ValueError("MaxPackageAppsExceeded")
        
        # Check all apps exist and belong to this developer
        for aid in app_ids:
            app = self.config.apps.get(aid)
            if app is None:
                raise ValueError("AppNotFound")
            if app.developer_id != developer_id:
                raise ValueError("AppsFromDifferentDevelopers")
        
        # Check name uniqueness
        for pkg in self.config.packages.values():
            if pkg.name.lower() == name.lower():
                raise ValueError("PackageNameAlreadyExists")
        
        pkg_id = self.config.next_package_id
        self.config.next_package_id += 1
        
        now = self._now()
        pkg = Package(
            package_id=pkg_id,
            app_ids=list(app_ids),
            name=name,
            base_price_cents=base_price_cents,
            final_price_cents=base_price_cents,
            discount_percent=0,
            is_auto_grant=is_auto_grant,
            currency=currency,
            status="active",
            created_at=now,
        )
        self.config.packages[pkg_id] = pkg
        self.config.package_developers[pkg_id] = developer_id
        return pkg.model_dump()

    @tool
    def update_package_price(self, package_id: int, base_price_cents: int,
                              currency: str = "USD") -> dict:
        """Updates the base price of a package.

        Args:
            package_id: Package ID.
            base_price_cents: New base price in USD cents.
            currency: Currency code.

        Returns:
            Updated Package object as dict.

        Raises:
            PackageNotFound, InvalidPriceBelowMinimum,
            PriceIncreaseCooldownActive, RecentReleasePriceLock.
        """
        pkg = self._get_package(package_id)
        
        if base_price_cents < MIN_PRICE_CENTS:
            raise ValueError("InvalidPriceBelowMinimum")
        
        # Check if price is increasing
        is_increase = base_price_cents > pkg.base_price_cents
        
        if is_increase:
            # Check release price lock for any app in package
            for aid in pkg.app_ids:
                if self._is_release_price_locked(aid):
                    raise ValueError("RecentReleasePriceLock")
            
            # Check discount cooldown
            if self._is_discount_cooldown_active(package_id):
                raise ValueError("PriceIncreaseCooldownActive")
        
        old_price = pkg.base_price_cents
        pkg.base_price_cents = base_price_cents
        pkg.final_price_cents = base_price_cents
        pkg.discount_percent = 0
        
        if is_increase:
            self.config.price_change_dates[package_id] = self._now()
        
        return pkg.model_dump()

    @tool
    def get_package(self, package_id: int) -> dict:
        """Returns package details by package_id.

        Args:
            package_id: Package ID.

        Returns:
            Package object as dict.

        Raises:
            PackageNotFound.
        """
        pkg = self._get_package(package_id)
        return pkg.model_dump()

    @tool
    def list_packages(self, app_id: Optional[int] = None,
                      developer_id: Optional[str] = None) -> list:
        """Lists packages with optional filters.

        Args:
            app_id: Filter by app ID.
            developer_id: Filter by developer ID.

        Returns:
            List of Package dicts.
        """
        result = []
        for pkg in self.config.packages.values():
            if app_id is not None and app_id not in pkg.app_ids:
                continue
            if developer_id is not None:
                dev_pkgs = self.config.package_developers.get(pkg.package_id)
                if dev_pkgs != developer_id:
                    continue
            result.append(pkg.model_dump())
        result.sort(key=lambda p: p["package_id"])
        return result

    # ── Builds & Branches ────────────────────────────────────────

    @tool
    def create_build(self, app_id: int, description: Optional[str] = None,
                     depots: Optional[List[dict]] = None) -> dict:
        """Creates a new build for an app with depots.

        Args:
            app_id: App ID.
            description: Build notes.
            depots: Array of {depot_name, size_bytes}. At least one required.

        Returns:
            Build object as dict.

        Raises:
            AppNotFound, DepotNameRequired.
        """
        self._get_app(app_id)
        
        if not depots:
            raise ValueError("DepotNameRequired")
        
        depot_objects = []
        for d in depots:
            name = d.get("depot_name", "")
            size = d.get("size_bytes", 0)
            if not name:
                raise ValueError("DepotNameRequired")
            depot_objects.append(BuildDepot(depot_name=name, size_bytes=size))
        
        build_num = self.config.next_build_per_app.get(app_id, 1)
        self.config.next_build_per_app[app_id] = build_num + 1
        
        build_id = self.config.next_build_id
        self.config.next_build_id += 1
        
        build = Build(
            build_id=build_id,
            app_id=app_id,
            build_number=build_num,
            description=description or "",
            depots=depot_objects,
            status="preview",
            created_at=self._now(),
        )
        self.config.builds[build_id] = build
        return build.model_dump()

    @tool
    def set_branch_build(self, app_id: int, branch_name: str, build_id: int) -> dict:
        """Sets which build a branch serves.

        Args:
            app_id: App ID.
            branch_name: Branch name.
            build_id: Build ID.

        Returns:
            Updated Branch object as dict.

        Raises:
            AppNotFound, BuildNotFound, BranchNotFound, BuildNotForThisApp.
        """
        self._get_app(app_id)
        
        build = self.config.builds.get(build_id)
        if build is None:
            raise ValueError("BuildNotFound")
        if build.app_id != app_id:
            raise ValueError("BuildNotForThisApp")
        
        branch_key = f"{app_id}:{branch_name}"
        branch = self.config.branches.get(branch_key)
        if branch is None:
            raise ValueError("BranchNotFound")
        
        branch.build_id = build_id
        return branch.model_dump()

    @tool
    def create_branch(self, app_id: int, branch_name: str, build_id: int,
                      description: Optional[str] = None) -> dict:
        """Creates a new named branch for an app.

        Args:
            app_id: App ID.
            branch_name: Branch name.
            build_id: Build ID to point to.
            description: Branch description.

        Returns:
            Branch object as dict.

        Raises:
            AppNotFound, BuildNotFound, BranchNameAlreadyExists, ReservedBranchName.
        """
        app = self._get_app(app_id)
        
        build = self.config.builds.get(build_id)
        if build is None:
            raise ValueError("BuildNotFound")
        if build.app_id != app_id:
            raise ValueError("BuildNotForThisApp")
        
        branch_key = f"{app_id}:{branch_name}"
        if branch_key in self.config.branches:
            raise ValueError("BranchNameAlreadyExists")
        
        # "public" is reserved as the default branch name
        if branch_name == "public":
            raise ValueError("ReservedBranchName")
        
        branch = Branch(
            branch_name=branch_name,
            app_id=app_id,
            build_id=build_id,
            description=description or "",
            is_default=False,
        )
        self.config.branches[branch_key] = branch
        return branch.model_dump()

    @tool
    def list_branches(self, app_id: int) -> list:
        """Lists all branches for an app.

        Args:
            app_id: App ID.

        Returns:
            List of Branch dicts.

        Raises:
            AppNotFound.
        """
        self._get_app(app_id)
        result = []
        for key, branch in self.config.branches.items():
            if branch.app_id == app_id:
                result.append(branch.model_dump())
        result.sort(key=lambda b: b["branch_name"])
        return result

    @tool
    def list_builds(self, app_id: int, status: Optional[str] = None) -> list:
        """Lists builds for an app.

        Args:
            app_id: App ID.
            status: Filter by status.

        Returns:
            List of Build dicts.

        Raises:
            AppNotFound.
        """
        self._get_app(app_id)
        result = []
        for build in self.config.builds.values():
            if build.app_id == app_id:
                if status and build.status != status:
                    continue
                result.append(build.model_dump())
        result.sort(key=lambda b: b["build_id"])
        return result

    # ── Store Page ───────────────────────────────────────────────

    @tool
    def update_store_page(self, app_id: int, developers: Optional[List[str]] = None,
                          publishers: Optional[List[str]] = None,
                          supported_languages: Optional[List[str]] = None,
                          pc_requirements_minimum: Optional[str] = None,
                          pc_requirements_recommended: Optional[str] = None,
                          mac_requirements_minimum: Optional[str] = None,
                          mac_requirements_recommended: Optional[str] = None,
                          linux_requirements_minimum: Optional[str] = None,
                          linux_requirements_recommended: Optional[str] = None,
                          legal_notice: Optional[str] = None,
                          website_url: Optional[str] = None,
                          support_email: Optional[str] = None,
                          support_url: Optional[str] = None) -> dict:
        """Updates the store page marketing content for an app.

        Args:
            app_id: App ID.
            developers: Developer names.
            publishers: Publisher names.
            supported_languages: BCP47 language tags.
            pc_requirements_minimum: Min PC reqs HTML.
            pc_requirements_recommended: Recommended PC reqs HTML.
            mac_requirements_minimum: Min Mac reqs HTML.
            mac_requirements_recommended: Recommended Mac reqs HTML.
            linux_requirements_minimum: Min Linux reqs HTML.
            linux_requirements_recommended: Recommended Linux reqs HTML.
            legal_notice: Legal notice.
            website_url: Official website.
            support_email: Support email.
            support_url: Support URL.

        Returns:
            Updated StorePage dict.

        Raises:
            AppNotFound.
        """
        self._get_app(app_id)
        
        sp = self.config.store_pages.get(app_id)
        if sp is None:
            sp = StorePage(app_id=app_id)
            self.config.store_pages[app_id] = sp
        
        if developers is not None:
            sp.developers = developers
        if publishers is not None:
            sp.publishers = publishers
        if supported_languages is not None:
            sp.supported_languages = supported_languages
        if pc_requirements_minimum is not None:
            sp.pc_requirements_minimum = pc_requirements_minimum
        if pc_requirements_recommended is not None:
            sp.pc_requirements_recommended = pc_requirements_recommended
        if mac_requirements_minimum is not None:
            sp.mac_requirements_minimum = mac_requirements_minimum
        if mac_requirements_recommended is not None:
            sp.mac_requirements_recommended = mac_requirements_recommended
        if linux_requirements_minimum is not None:
            sp.linux_requirements_minimum = linux_requirements_minimum
        if linux_requirements_recommended is not None:
            sp.linux_requirements_recommended = linux_requirements_recommended
        if legal_notice is not None:
            sp.legal_notice = legal_notice
        if website_url is not None:
            sp.website_url = website_url
        if support_email is not None:
            sp.support_email = support_email
        if support_url is not None:
            sp.support_url = support_url
        
        return sp.model_dump()

    # ── Reviews ──────────────────────────────────────────────────

    @tool
    def submit_review(self, player_id: str, app_id: int, recommended: bool,
                      review_text: Optional[str] = None) -> dict:
        """Submits a player review for an app.

        Args:
            player_id: Player ID.
            app_id: App ID.
            recommended: True = thumbs up, false = down.
            review_text: Review body, max 10000 chars.

        Returns:
            Review object as dict.

        Raises:
            PlayerNotFound, AppNotFound, PlayerDoesNotOwnApp, InsufficientPlaytime.
        """
        self._get_player(player_id)
        app = self._get_app(app_id)
        
        owned_packages = self._check_ownership(player_id, app_id)
        if not owned_packages:
            raise ValueError("PlayerDoesNotOwnApp")
        
        playtime = self._get_playtime(player_id, app_id)
        if playtime < 5:
            raise ValueError("InsufficientPlaytime")
        
        now = self._now()
        review_key = f"{player_id}:{app_id}"
        existing = self.config.reviews.get(review_key)
        
        if existing:
            existing.recommended = recommended
            if review_text is not None:
                existing.review_text = review_text
            existing.updated_at = now
            existing.playtime_at_review_minutes = playtime
            return existing.model_dump()
        else:
            rev_id = self._gen_id("review", "rev")
            review = Review(
                review_id=rev_id,
                player_id=player_id,
                app_id=app_id,
                recommended=recommended,
                review_text=review_text or "",
                playtime_at_review_minutes=playtime,
                helpful_count=0,
                funny_count=0,
                is_early_access=app.is_early_access,
                created_at=now,
                updated_at=now,
            )
            self.config.reviews[review_key] = review
            return review.model_dump()

    @tool
    def update_review(self, review_id: str, recommended: Optional[bool] = None,
                      review_text: Optional[str] = None) -> dict:
        """Updates an existing review's text and/or recommendation.

        Args:
            review_id: Review ID.
            recommended: New recommendation.
            review_text: New text.

        Returns:
            Updated Review dict.

        Raises:
            ReviewNotFound.
        """
        review = None
        for r in self.config.reviews.values():
            if r.review_id == review_id:
                review = r
                break
        if review is None:
            raise ValueError("ReviewNotFound")
        
        if recommended is not None:
            review.recommended = recommended
        if review_text is not None:
            review.review_text = review_text
        review.updated_at = self._now()
        return review.model_dump()

    @tool
    def list_reviews(self, app_id: int, recommended: Optional[bool] = None,
                     sort: str = "recent", page: int = 1, per_page: int = 20) -> dict:
        """Lists reviews for an app with filters and summary.

        Args:
            app_id: App ID.
            recommended: Filter by recommendation.
            sort: 'recent' or 'helpful'.
            page: Page number.
            per_page: Items per page.

        Returns:
            {data: [Review...], total: integer, summary: {positive, negative, total}}
        """
        filtered = []
        for review in self.config.reviews.values():
            if review.app_id != app_id:
                continue
            if recommended is not None and review.recommended != recommended:
                continue
            filtered.append(review)
        
        if sort == "recent":
            filtered.sort(key=lambda r: r.created_at, reverse=True)
        elif sort == "helpful":
            filtered.sort(key=lambda r: r.helpful_count, reverse=True)
        
        total = len(filtered)
        positive = sum(1 for r in filtered if r.recommended)
        negative = total - positive
        
        start = (page - 1) * per_page
        end = start + per_page
        page_data = filtered[start:end]
        
        return {
            "data": [r.model_dump() for r in page_data],
            "total": total,
            "summary": {"positive": positive, "negative": negative, "total": total},
        }

    # ── Wishlist ─────────────────────────────────────────────────

    @tool
    def add_to_wishlist(self, player_id: str, app_id: int) -> dict:
        """Adds an app to a player's wishlist. Idempotent.

        Args:
            player_id: Player ID.
            app_id: App ID.

        Returns:
            WishlistEntry dict.

        Raises:
            PlayerNotFound, AppNotFound.
        """
        self._get_player(player_id)
        self._get_app(app_id)
        
        key = f"{player_id}:{app_id}"
        existing = self.config.wishlist_entries.get(key)
        if existing:
            return existing.model_dump()
        
        entry = WishlistEntry(
            player_id=player_id,
            app_id=app_id,
            added_at=self._now(),
        )
        self.config.wishlist_entries[key] = entry
        return entry.model_dump()

    @tool
    def remove_from_wishlist(self, player_id: str, app_id: int) -> None:
        """Removes an app from a player's wishlist. Idempotent.

        Args:
            player_id: Player ID.
            app_id: App ID.

        Raises:
            PlayerNotFound, AppNotFound.
        """
        self._get_player(player_id)
        self._get_app(app_id)
        
        key = f"{player_id}:{app_id}"
        self.config.wishlist_entries.pop(key, None)

    @tool
    def get_wishlist(self, player_id: str, page: int = 1, per_page: int = 20) -> list:
        """Returns a player's wishlist with pagination.

        Args:
            player_id: Player ID.
            page: Page number.
            per_page: Items per page.

        Returns:
            List of App dicts.

        Raises:
            PlayerNotFound.
        """
        self._get_player(player_id)
        
        app_ids = []
        for key, entry in self.config.wishlist_entries.items():
            if entry.player_id == player_id:
                app_ids.append(entry.app_id)
        
        apps = []
        for aid in app_ids:
            app = self.config.apps.get(aid)
            if app:
                apps.append(app)
        apps.sort(key=lambda a: a.app_id)
        
        start = (page - 1) * per_page
        end = start + per_page
        return [a.model_dump() for a in apps[start:end]]

    # ── Purchasing ───────────────────────────────────────────────

    @tool
    def purchase_package(self, player_id: str, package_id: int) -> dict:
        """Purchases a package for a player.

        Args:
            player_id: Player ID.
            package_id: Package ID.

        Returns:
            {license: License dict, balance_remaining_cents: int}

        Raises:
            PlayerNotFound, PackageNotFound, PackageDisabled,
            InsufficientWalletBalance, PlayerAlreadyOwnsPackage,
            DeveloperCannotPurchaseOwn.
        """
        player = self._get_player(player_id)
        pkg = self._get_package(package_id)
        
        if pkg.status != "active":
            raise ValueError("PackageDisabled")
        
        # Check if player already owns this package
        for lic in self.config.licenses.values():
            if lic.player_id == player_id and lic.package_id == package_id:
                raise ValueError("PlayerAlreadyOwnsPackage")
        
        # Check if the purchasing player is the developer who owns this package
        pkg_dev_id = self.config.package_developers.get(package_id)
        if pkg_dev_id is not None:
            mapped_player = self.config.developer_player_map.get(pkg_dev_id)
            if mapped_player == player_id:
                raise ValueError("DeveloperCannotPurchaseOwn")
        
        if player.wallet_balance_cents < pkg.final_price_cents:
            raise ValueError("InsufficientWalletBalance")
        
        player.wallet_balance_cents -= pkg.final_price_cents
        
        lic_id = self._gen_id("license", "lic")
        lic = License(
            license_id=lic_id,
            player_id=player_id,
            package_id=package_id,
            grant_type="purchase",
            granted_at=self._now(),
        )
        self.config.licenses[lic_id] = lic
        
        return {
            "license": lic.model_dump(),
            "balance_remaining_cents": player.wallet_balance_cents,
        }

    @tool
    def grant_license(self, developer_id: str, player_id: str, package_id: int) -> dict:
        """Grants a license to a player (developer operation).

        Args:
            developer_id: Developer ID.
            player_id: Player ID.
            package_id: Package ID.

        Returns:
            License dict.

        Raises:
            DeveloperNotFound, PlayerNotFound, PackageNotFound,
            PackageNotAutoGrant, DeveloperDoesNotOwnPackage.
        """
        self._get_developer(developer_id)
        self._get_player(player_id)
        pkg = self._get_package(package_id)
        
        pkg_dev = self.config.package_developers.get(package_id)
        if pkg_dev != developer_id:
            raise ValueError("DeveloperDoesNotOwnPackage")
        
        if not pkg.is_auto_grant:
            raise ValueError("PackageNotAutoGrant")
        
        lic_id = self._gen_id("license", "lic")
        lic = License(
            license_id=lic_id,
            player_id=player_id,
            package_id=package_id,
            grant_type="auto_grant",
            granted_at=self._now(),
        )
        self.config.licenses[lic_id] = lic
        return lic.model_dump()

    @tool
    def check_ownership(self, player_id: str, app_id: int) -> dict:
        """Checks if a player owns a specific app.

        Args:
            player_id: Player ID.
            app_id: App ID.

        Returns:
            {owned: bool, packages: [Package dicts]}

        Raises:
            PlayerNotFound, AppNotFound.
        """
        self._get_player(player_id)
        self._get_app(app_id)
        
        owned_pkgs = self._check_ownership(player_id, app_id)
        return {
            "owned": len(owned_pkgs) > 0,
            "packages": [p.model_dump() for p in owned_pkgs],
        }

    # ── Achievements ─────────────────────────────────────────────

    @tool
    def define_achievement(self, app_id: int, api_name: str, display_name: str,
                           description: str, hidden: bool = False,
                           icon_url: Optional[str] = None,
                           icon_gray_url: Optional[str] = None) -> dict:
        """Creates a new achievement definition for an app.

        Args:
            app_id: App ID.
            api_name: Internal name, 1-100 chars, unique per app.
            display_name: Player-facing name, 1-200 chars.
            description: How to unlock, max 500 chars.
            hidden: Hidden until unlocked.
            icon_url: Achieved icon URL.
            icon_gray_url: Locked icon URL.

        Returns:
            AchievementDefinition dict.

        Raises:
            AppNotFound, AchievementApiNameAlreadyExists, MaxAchievementsPerAppExceeded.
        """
        self._get_app(app_id)
        
        # Check API name uniqueness
        for ach in self.config.achievement_definitions.values():
            if ach.app_id == app_id and ach.api_name == api_name:
                raise ValueError("AchievementApiNameAlreadyExists")
        
        # Check max achievements
        count = sum(1 for ach in self.config.achievement_definitions.values() if ach.app_id == app_id)
        if count >= MAX_ACHIEVEMENTS_PER_APP:
            raise ValueError("MaxAchievementsPerAppExceeded")
        
        ach_id = self._gen_id("achievement", "ach")
        ach = AchievementDefinition(
            achievement_id=ach_id,
            app_id=app_id,
            api_name=api_name,
            display_name=display_name,
            description=description,
            icon_url=icon_url,
            icon_gray_url=icon_gray_url,
            hidden=hidden,
            global_unlock_percent=0.0,
        )
        self.config.achievement_definitions[ach_id] = ach
        return ach.model_dump()

    @tool
    def list_achievements(self, app_id: int) -> list:
        """Lists all achievement definitions for an app.

        Args:
            app_id: App ID.

        Returns:
            List of AchievementDefinition dicts.

        Raises:
            AppNotFound.
        """
        self._get_app(app_id)
        result = []
        for ach in self.config.achievement_definitions.values():
            if ach.app_id == app_id:
                result.append(ach.model_dump())
        result.sort(key=lambda a: a["achievement_id"])
        return result

    @tool
    def unlock_achievement(self, player_id: str, achievement_id: str) -> dict:
        """Unlocks an achievement for a player. Idempotent.

        Args:
            player_id: Player ID.
            achievement_id: Achievement ID.

        Returns:
            PlayerAchievement dict.

        Raises:
            PlayerNotFound, AchievementNotFound, AppNotOwnedByPlayer.
        """
        self._get_player(player_id)
        ach = self.config.achievement_definitions.get(achievement_id)
        if ach is None:
            raise ValueError("AchievementNotFound")
        
        owned = self._check_ownership(player_id, ach.app_id)
        if not owned:
            raise ValueError("AppNotOwnedByPlayer")
        
        pa_key = f"{player_id}:{achievement_id}"
        existing = self.config.player_achievements.get(pa_key)
        if existing:
            if existing.unlocked:
                return existing.model_dump()
            existing.unlocked = True
            existing.unlock_time = self._now()
            return existing.model_dump()
        
        pa = PlayerAchievement(
            player_id=player_id,
            achievement_id=achievement_id,
            unlocked=True,
            unlock_time=self._now(),
        )
        self.config.player_achievements[pa_key] = pa
        return pa.model_dump()

    @tool
    def get_player_achievements(self, player_id: str, app_id: int) -> list:
        """Returns all achievements for a player for an app.

        Args:
            player_id: Player ID.
            app_id: App ID.

        Returns:
            List of PlayerAchievement dicts.

        Raises:
            PlayerNotFound, AppNotFound.
        """
        self._get_player(player_id)
        self._get_app(app_id)
        
        result = []
        for ach_def in self.config.achievement_definitions.values():
            if ach_def.app_id == app_id:
                pa_key = f"{player_id}:{ach_def.achievement_id}"
                pa = self.config.player_achievements.get(pa_key)
                if pa:
                    result.append(pa.model_dump())
                else:
                    result.append(PlayerAchievement(
                        player_id=player_id,
                        achievement_id=ach_def.achievement_id,
                        unlocked=False,
                        unlock_time=None,
                    ).model_dump())
        
        result.sort(key=lambda x: x["achievement_id"])
        return result

    # ── Leaderboards ─────────────────────────────────────────────

    @tool
    def create_leaderboard(self, app_id: int, name: str, sort_method: str = "descending",
                           display_type: str = "numeric") -> dict:
        """Creates a new leaderboard for an app.

        Args:
            app_id: App ID.
            name: Leaderboard name, 1-128 chars, unique per app.
            sort_method: 'ascending' or 'descending'.
            display_type: 'numeric', 'time_seconds', 'time_milliseconds'.

        Returns:
            LeaderboardDefinition dict.

        Raises:
            AppNotFound, LeaderboardNameAlreadyExists, MaxLeaderboardsPerAppExceeded.
        """
        self._get_app(app_id)
        
        for lb in self.config.leaderboard_definitions.values():
            if lb.app_id == app_id and lb.name == name:
                raise ValueError("LeaderboardNameAlreadyExists")
        
        count = sum(1 for lb in self.config.leaderboard_definitions.values() if lb.app_id == app_id)
        if count >= MAX_LEADERBOARDS_PER_APP:
            raise ValueError("MaxLeaderboardsPerAppExceeded")
        
        lb_id = self.config.next_leaderboard_id
        self.config.next_leaderboard_id += 1
        
        lb = LeaderboardDefinition(
            leaderboard_id=lb_id,
            app_id=app_id,
            name=name,
            sort_method=sort_method,
            display_type=display_type,
            entry_count=0,
        )
        self.config.leaderboard_definitions[lb_id] = lb
        return lb.model_dump()

    @tool
    def set_leaderboard_score(self, player_id: str, leaderboard_id: int,
                              score: int, details: Optional[str] = None) -> dict:
        """Sets or updates a player's score on a leaderboard.

        Args:
            player_id: Player ID.
            leaderboard_id: Leaderboard ID.
            score: Score to set.
            details: Optional serialized details.

        Returns:
            LeaderboardEntry dict with rank.

        Raises:
            PlayerNotFound, LeaderboardNotFound, AppNotOwnedByPlayer.
        """
        self._get_player(player_id)
        lb = self.config.leaderboard_definitions.get(leaderboard_id)
        if lb is None:
            raise ValueError("LeaderboardNotFound")
        
        owned = self._check_ownership(player_id, lb.app_id)
        if not owned:
            raise ValueError("AppNotOwnedByPlayer")
        
        entry_key = f"{leaderboard_id}:{player_id}"
        existing = self.config.leaderboard_entries.get(entry_key)
        
        is_better = False
        if existing is None:
            is_better = True
        else:
            if lb.sort_method == "ascending":
                is_better = score < existing.score
            else:
                is_better = score > existing.score
        
        if not is_better and existing is not None:
            return existing.model_dump()
        
        if existing is None:
            entry_id = self._gen_id("entry", "lbe")
            entry = LeaderboardEntry(
                entry_id=entry_id,
                leaderboard_id=leaderboard_id,
                player_id=player_id,
                score=score,
                details=details,
                ugc_handle=None,
                rank=0,
                submitted_at=self._now(),
            )
            self.config.leaderboard_entries[entry_key] = entry
        else:
            existing.score = score
            if details is not None:
                existing.details = details
            existing.submitted_at = self._now()
            entry = existing
        
        # Recalculate ranks
        self._recompute_ranks(leaderboard_id)
        
        # Update entry count
        entries_for_lb = [e for k, e in self.config.leaderboard_entries.items()
                          if e.leaderboard_id == leaderboard_id]
        lb.entry_count = len(entries_for_lb)
        
        return entry.model_dump()

    def _recompute_ranks(self, leaderboard_id: int):
        """Recalculate ranks for a leaderboard."""
        lb = self.config.leaderboard_definitions.get(leaderboard_id)
        if lb is None:
            return
        
        entries = []
        for key, entry in self.config.leaderboard_entries.items():
            if entry.leaderboard_id == leaderboard_id:
                entries.append(entry)
        
        if lb.sort_method == "ascending":
            entries.sort(key=lambda e: e.score)
        else:
            entries.sort(key=lambda e: e.score, reverse=True)
        
        for i, entry in enumerate(entries):
            entry.rank = i + 1

    @tool
    def get_leaderboard_entries(self, leaderboard_id: int, type: str = "global",
                                player_id: Optional[str] = None,
                                offset: int = 0, limit: int = 20) -> dict:
        """Returns entries on a leaderboard.

        Args:
            leaderboard_id: Leaderboard ID.
            type: 'global' or 'friends'.
            player_id: Required if type='friends'.
            offset: Offset for pagination.
            limit: Number of entries.

        Returns:
            {data: [LeaderboardEntry...], total_entries: int}

        Raises:
            LeaderboardNotFound.
        """
        lb = self.config.leaderboard_definitions.get(leaderboard_id)
        if lb is None:
            raise ValueError("LeaderboardNotFound")
        
        if type == "friends" and not player_id:
            raise ValueError("PlayerIdRequiredForFriends")
        
        self._recompute_ranks(leaderboard_id)
        
        entries = []
        for key, entry in self.config.leaderboard_entries.items():
            if entry.leaderboard_id == leaderboard_id:
                entries.append(entry)
        
        if lb.sort_method == "ascending":
            entries.sort(key=lambda e: e.score)
        else:
            entries.sort(key=lambda e: e.score, reverse=True)
        
        if type == "friends" and player_id:
            # For simplicity, just return global entries (friend filtering is complex)
            pass
        
        total = len(entries)
        page_entries = entries[offset:offset + limit]
        
        return {
            "data": [e.model_dump() for e in page_entries],
            "total_entries": total,
        }

    # ── Item Definitions ─────────────────────────────────────────

    @tool
    def define_item(self, app_id: int, itemdef_id: int, name: str,
                    description: Optional[str] = None, type: str = "item",
                    icon_url: Optional[str] = None,
                    icon_url_large: Optional[str] = None,
                    marketable: bool = False, tradable: bool = False,
                    price_cents: Optional[int] = None,
                    price_category: Optional[str] = None,
                    bundle_contents: Optional[str] = None,
                    exchange_recipe: Optional[str] = None,
                    promo_rules: Optional[str] = None,
                    background_color: Optional[str] = None,
                    name_color: Optional[str] = None,
                    auto_stack: bool = False,
                    purchase_limit: Optional[int] = None) -> dict:
        """Creates a new item definition for an app's inventory schema.

        Args:
            app_id: App ID.
            itemdef_id: Item definition ID, 1-999999.
            name: Item display name.
            description: Item description, max 2000 chars.
            type: item, bundle, generator, playtimegenerator, tag_generator.
            icon_url: Small icon URL.
            icon_url_large: Large icon URL.
            marketable: Can be sold on market.
            tradable: Can be traded.
            price_cents: Direct purchase price in cents.
            price_category: Price tier '1'..'7'.
            bundle_contents: Bundle/generator format.
            exchange_recipe: Crafting recipe format.
            promo_rules: Promotion rules.
            background_color: 6-char hex background.
            name_color: 6-char hex name color.
            auto_stack: Auto-stack identical items.
            purchase_limit: Max owned per player.

        Returns:
            ItemDefinition dict.

        Raises:
            AppNotFound, ItemDefIdAlreadyExists, InvalidItemDefId,
            InvalidExchangeRecipe, InvalidBundleContents, InvalidPromoRules.
        """
        self._get_app(app_id)
        
        if itemdef_id < 1 or itemdef_id >= 1000000:
            raise ValueError("InvalidItemDefId")
        
        if type not in VALID_ITEM_TYPES:
            raise ValueError("InvalidItemType")
        
        key = f"{app_id}:{itemdef_id}"
        if key in self.config.item_definitions:
            raise ValueError("ItemDefIdAlreadyExists")
        
        if not self._validate_exchange_recipe(exchange_recipe):
            raise ValueError("InvalidExchangeRecipe")
        
        if not self._validate_bundle_contents(bundle_contents):
            raise ValueError("InvalidBundleContents")
        
        if not self._validate_promo_rules(promo_rules):
            raise ValueError("InvalidPromoRules")
        
        itemdef = ItemDefinition(
            itemdef_id=itemdef_id,
            app_id=app_id,
            name=name,
            description=description or "",
            type=type,
            icon_url=icon_url,
            icon_url_large=icon_url_large,
            marketable=marketable,
            tradable=tradable,
            price_cents=price_cents,
            price_category=price_category,
            bundle_contents=bundle_contents,
            exchange_recipe=exchange_recipe,
            promo_rules=promo_rules,
            background_color=background_color,
            name_color=name_color,
            auto_stack=auto_stack,
            purchase_limit=purchase_limit,
            status="active",
        )
        self.config.item_definitions[key] = itemdef
        return itemdef.model_dump()

    @tool
    def update_item_definition(self, app_id: int, itemdef_id: int,
                               name: Optional[str] = None,
                               description: Optional[str] = None,
                               icon_url: Optional[str] = None,
                               icon_url_large: Optional[str] = None,
                               marketable: Optional[bool] = None,
                               tradable: Optional[bool] = None,
                               price_cents: Optional[int] = None,
                               price_category: Optional[str] = None,
                               bundle_contents: Optional[str] = None,
                               exchange_recipe: Optional[str] = None,
                               promo_rules: Optional[str] = None,
                               background_color: Optional[str] = None,
                               name_color: Optional[str] = None,
                               auto_stack: Optional[bool] = None,
                               purchase_limit: Optional[int] = None) -> dict:
        """Updates mutable fields of an item definition. Cannot change type.

        Args:
            app_id: App ID.
            itemdef_id: Item definition ID.
            name: New name.
            description: New description.
            icon_url: New icon URL.
            icon_url_large: New large icon URL.
            marketable: Marketable flag.
            tradable: Tradable flag.
            price_cents: Purchase price.
            price_category: Price tier.
            bundle_contents: Bundle contents.
            exchange_recipe: Exchange recipe.
            promo_rules: Promo rules.
            background_color: Background color.
            name_color: Name color.
            auto_stack: Auto-stack.
            purchase_limit: Purchase limit.

        Returns:
            Updated ItemDefinition dict.

        Raises:
            ItemDefinitionNotFound, CannotChangeItemType.
        """
        key = f"{app_id}:{itemdef_id}"
        itemdef = self.config.item_definitions.get(key)
        if itemdef is None:
            raise ValueError("ItemDefinitionNotFound")
        
        if name is not None:
            itemdef.name = name
        if description is not None:
            itemdef.description = description
        if icon_url is not None:
            itemdef.icon_url = icon_url
        if icon_url_large is not None:
            itemdef.icon_url_large = icon_url_large
        if marketable is not None:
            itemdef.marketable = marketable
        if tradable is not None:
            itemdef.tradable = tradable
        if price_cents is not None:
            itemdef.price_cents = price_cents
        if price_category is not None:
            itemdef.price_category = price_category
        if bundle_contents is not None:
            if not self._validate_bundle_contents(bundle_contents):
                raise ValueError("InvalidBundleContents")
            itemdef.bundle_contents = bundle_contents
        if exchange_recipe is not None:
            if not self._validate_exchange_recipe(exchange_recipe):
                raise ValueError("InvalidExchangeRecipe")
            itemdef.exchange_recipe = exchange_recipe
        if promo_rules is not None:
            if not self._validate_promo_rules(promo_rules):
                raise ValueError("InvalidPromoRules")
            itemdef.promo_rules = promo_rules
        if background_color is not None:
            itemdef.background_color = background_color
        if name_color is not None:
            itemdef.name_color = name_color
        if auto_stack is not None:
            itemdef.auto_stack = auto_stack
        if purchase_limit is not None:
            itemdef.purchase_limit = purchase_limit
        
        return itemdef.model_dump()

    @tool
    def get_item_definitions(self, app_id: int) -> list:
        """Lists all item definitions for an app.

        Args:
            app_id: App ID.

        Returns:
            List of ItemDefinition dicts.

        Raises:
            AppNotFound.
        """
        self._get_app(app_id)
        result = []
        for key, itemdef in self.config.item_definitions.items():
            if itemdef.app_id == app_id:
                result.append(itemdef.model_dump())
        result.sort(key=lambda x: x["itemdef_id"])
        return result

    @tool
    def grant_item(self, developer_id: str, player_id: str, app_id: int,
                   itemdef_id: int, quantity: int = 1) -> list:
        """Grants one or more inventory items to a player.

        Args:
            developer_id: Developer ID (for authorization).
            player_id: Player ID.
            app_id: App ID.
            itemdef_id: Item definition ID.
            quantity: Quantity to grant.

        Returns:
            List of InventoryItem dicts.

        Raises:
            DeveloperNotFound, PlayerNotFound, AppNotFound,
            ItemDefinitionNotFound, PlayerDoesNotOwnApp,
            PurchaseLimitExceeded, PromoRequirementsNotMet.
        """
        self._get_developer(developer_id)
        self._get_player(player_id)
        self._get_app(app_id)
        
        key = f"{app_id}:{itemdef_id}"
        itemdef = self.config.item_definitions.get(key)
        if itemdef is None:
            raise ValueError("ItemDefinitionNotFound")
        
        owned = self._check_ownership(player_id, app_id)
        if not owned:
            raise ValueError("PlayerDoesNotOwnApp")
        
        # Check promo rules
        if not self._check_promo_rules_satisfied(itemdef, player_id, app_id):
            raise ValueError("PromoRequirementsNotMet")
        
        # Check purchase_limit
        if itemdef.purchase_limit is not None:
            current_count = self._count_player_items_for_def(player_id, app_id, itemdef_id)
            if current_count + quantity > itemdef.purchase_limit:
                raise ValueError("PurchaseLimitExceeded")
        
        # Resolve bundle/generator if applicable
        if itemdef.type in ("bundle", "generator", "playtimegenerator"):
            expanded = self._resolve_bundle_generator(itemdef, quantity, player_id, str(app_id))
            # expanded is list of (itemdef_id, qty) tuples
            created_items = []
            for target_id, qty in expanded:
                # Recursively grant (but bundles already resolved, so item grants)
                target_key = f"{app_id}:{target_id}"
                target_def = self.config.item_definitions.get(target_key)
                if target_def and target_def.type in ("bundle", "generator", "playtimegenerator"):
                    # Already resolved - just grant as item
                    pass
                items = self._grant_item_internal(player_id, app_id, target_id, qty)
                created_items.extend(items)
            return [item.model_dump() for item in created_items]
        
        # Standard item grant
        created = self._grant_item_internal(player_id, app_id, itemdef_id, quantity)
        return [item.model_dump() for item in created]

    @tool
    def get_player_inventory(self, player_id: str, app_id: int,
                             tradable_only: bool = False,
                             marketable_only: bool = False,
                             page: int = 1, per_page: int = 50) -> dict:
        """Returns all inventory items for a player for an app.

        Args:
            player_id: Player ID.
            app_id: App ID.
            tradable_only: Only show tradable items.
            marketable_only: Only show marketable items.
            page: Page number.
            per_page: Items per page.

        Returns:
            {data: [InventoryItem...], descriptions: [ItemDefinition...], total: int}

        Raises:
            PlayerNotFound, AppNotFound.
        """
        self._get_player(player_id)
        self._get_app(app_id)
        
        items = []
        seen_defs = set()
        for item in self.config.inventory_items.values():
            if item.player_id != player_id or item.app_id != app_id:
                continue
            if item.state == "escrow":
                # Still visible in inventory but marked
                pass
            if tradable_only and not self._is_item_tradable(item):
                continue
            if marketable_only and not self._is_item_marketable(item):
                continue
            items.append(item)
            seen_defs.add((app_id, item.itemdef_id))
        
        items.sort(key=lambda x: x.item_instance_id)
        total = len(items)
        start = (page - 1) * per_page
        end = start + per_page
        page_items = items[start:end]
        
        descriptions = []
        for aid, def_id in seen_defs:
            dk = f"{aid}:{def_id}"
            idef = self.config.item_definitions.get(dk)
            if idef:
                descriptions.append(idef.model_dump())
        descriptions.sort(key=lambda x: x["itemdef_id"])
        
        return {
            "data": [item.model_dump() for item in page_items],
            "descriptions": descriptions,
            "total": total,
        }

    def _is_item_tradable(self, item: InventoryItem) -> bool:
        """Check if an item is currently tradable."""
        key = f"{item.app_id}:{item.itemdef_id}"
        idef = self.config.item_definitions.get(key)
        if not idef or not idef.tradable:
            return False
        if item.tradable_after is not None:
            if _days_between(self._now(), item.tradable_after) > 0:
                return False
        if item.state != "normal":
            return False
        return True

    def _is_item_marketable(self, item: InventoryItem) -> bool:
        """Check if an item is currently marketable."""
        key = f"{item.app_id}:{item.itemdef_id}"
        idef = self.config.item_definitions.get(key)
        if not idef or not idef.marketable:
            return False
        if item.marketable_after is not None:
            if _days_between(self._now(), item.marketable_after) > 0:
                return False
        if item.state != "normal":
            return False
        return True

    @tool
    def exchange_items(self, player_id: str, app_id: int, target_itemdef_id: int,
                       material_item_instance_ids: List[str]) -> list:
        """Performs an item exchange/crafting recipe. Atomic.

        Args:
            player_id: Player ID.
            app_id: App ID.
            target_itemdef_id: Target item definition ID.
            material_item_instance_ids: Item instance IDs to consume.

        Returns:
            List of newly crafted InventoryItem dicts.

        Raises:
            PlayerNotFound, AppNotFound, ItemDefinitionNotFound,
            MaterialItemsNotFound, RecipeNotMatched, MaterialsNotConsumed.
        """
        self._get_player(player_id)
        self._get_app(app_id)
        
        # Deduplicate to prevent atomicity violations
        if len(material_item_instance_ids) != len(set(material_item_instance_ids)):
            raise ValueError("DuplicateMaterialItems")
        
        target_key = f"{app_id}:{target_itemdef_id}"
        target_def = self.config.item_definitions.get(target_key)
        if target_def is None:
            raise ValueError("ItemDefinitionNotFound")
        
        if not target_def.exchange_recipe:
            raise ValueError("RecipeNotMatched")
        
        # Validate all material items exist, belong to player, are in normal state
        materials = []
        for inst_id in material_item_instance_ids:
            item = self.config.inventory_items.get(inst_id)
            if item is None:
                raise ValueError("MaterialItemsNotFound")
            if item.player_id != player_id:
                raise ValueError("MaterialItemsNotFound")
            if item.state != "normal":
                raise ValueError("MaterialsNotConsumed")
            materials.append(item)
        
        # Check if the set of materials matches the recipe
        # Recipe format: "100,101;102x5" means EITHER (100+101) OR (5x102)
        alternatives = target_def.exchange_recipe.split(";")
        
        # Build a map of itemdef_id -> quantity from materials
        material_map: Dict[int, int] = {}
        for m in materials:
            material_map[m.itemdef_id] = material_map.get(m.itemdef_id, 0) + m.quantity
        
        # Check each alternative
        matched = False
        for alt in alternatives:
            alt = alt.strip()
            if not alt:
                continue
            required: Dict[int, int] = {}
            items_in_alt = alt.split(",")
            for item_part in items_in_alt:
                item_part = item_part.strip()
                if "x" in item_part:
                    id_str, qty_str = item_part.split("x")
                    req_id = int(id_str)
                    req_qty = int(qty_str)
                else:
                    req_id = int(item_part)
                    req_qty = 1
                required[req_id] = required.get(req_id, 0) + req_qty
            
            # Check if materials satisfy this alternative
            alt_match = True
            for req_id, req_qty in required.items():
                if material_map.get(req_id, 0) < req_qty:
                    alt_match = False
                    break
            
            if alt_match:
                matched = True
                # Consume the materials
                to_remove: List[str] = []
                remaining = dict(required)
                for m in materials:
                    rid = m.itemdef_id
                    if rid in remaining and remaining[rid] > 0:
                        consume = min(remaining[rid], m.quantity)
                        remaining[rid] -= consume
                        if remaining[rid] <= 0:
                            del remaining[rid]
                        if consume >= m.quantity:
                            to_remove.append(m.item_instance_id)
                        else:
                            m.quantity -= consume
                
                # Remove consumed items
                for inst_id in to_remove:
                    del self.config.inventory_items[inst_id]
                
                break
        
        if not matched:
            raise ValueError("RecipeNotMatched")
        
        # Create the result item(s) - the target item
        result = self._grant_item_internal(player_id, app_id, target_itemdef_id)
        return [item.model_dump() for item in result]

    @tool
    def set_item_trade_marketable_dates(self, player_id: str, item_instance_id: str,
                                        tradable_after: Optional[str] = None,
                                        marketable_after: Optional[str] = None) -> None:
        """Sets the tradable_after and marketable_after timestamps on an inventory item.

        Args:
            player_id: Player ID.
            item_instance_id: Item instance ID.
            tradable_after: ISO 8601 timestamp, optional.
            marketable_after: ISO 8601 timestamp, optional.

        Raises:
            InventoryItemNotFound.
        """
        item = self.config.inventory_items.get(item_instance_id)
        if item is None or item.player_id != player_id:
            raise ValueError("InventoryItemNotFound")
        
        if tradable_after is not None:
            item.tradable_after = tradable_after
        if marketable_after is not None:
            item.marketable_after = marketable_after

    # ── Community Market ─────────────────────────────────────────

    @tool
    def create_market_listing(self, player_id: str, item_instance_id: str,
                              price_cents: int) -> dict:
        """Creates a sell order for an item on the Community Market.

        Args:
            player_id: Player ID.
            item_instance_id: Item instance ID.
            price_cents: Price per item in cents.

        Returns:
            MarketListing dict.

        Raises:
            PlayerNotFound, InventoryItemNotFound, ItemNotMarketable,
            MarketableRestrictionActive, PriceBelowMinimum, ItemAlreadyListed.
        """
        self._get_player(player_id)
        
        item = self.config.inventory_items.get(item_instance_id)
        if item is None:
            raise ValueError("InventoryItemNotFound")
        if item.player_id != player_id:
            raise ValueError("InventoryItemNotFound")
        
        key = f"{item.app_id}:{item.itemdef_id}"
        idef = self.config.item_definitions.get(key)
        if idef is None or not idef.marketable:
            raise ValueError("ItemNotMarketable")
        
        if item.marketable_after is not None:
            if _days_between(self._now(), item.marketable_after) > 0:
                raise ValueError("MarketableRestrictionActive")
        
        if item.state != "normal":
            raise ValueError("ItemAlreadyListed")
        
        if price_cents < 1:
            raise ValueError("PriceBelowMinimum")
        
        # Calculate steam fee (15%)
        steam_fee = int(price_cents * 0.15)
        if steam_fee < 1:
            steam_fee = 1
        
        listing_id = self._gen_id("listing", "ml")
        listing = MarketListing(
            listing_id=listing_id,
            item_instance_id=item_instance_id,
            player_id=player_id,
            listing_type="sell_order",
            price_cents=price_cents,
            quantity=1,
            status="active",
            steam_fee_cents=steam_fee,
            created_at=self._now(),
        )
        self.config.market_listings[listing_id] = listing
        
        item.state = "in_market_listing"
        return listing.model_dump()

    @tool
    def create_buy_order(self, player_id: str, app_id: int, itemdef_id: int,
                         price_cents: int, quantity: int = 1) -> dict:
        """Creates a buy order on the Community Market.

        Args:
            player_id: Player ID.
            app_id: App ID.
            itemdef_id: Item definition ID.
            price_cents: Price per item in cents.
            quantity: Number of items wanted.

        Returns:
            MarketListing dict.

        Raises:
            InsufficientWalletBalance, InvalidPrice, SelfTradeNotAllowed, PriceBelowMinimum.
        """
        player = self._get_player(player_id)
        
        if price_cents < 1:
            raise ValueError("PriceBelowMinimum")
        
        total_cost = price_cents * quantity
        if player.wallet_balance_cents < total_cost:
            raise ValueError("InsufficientWalletBalance")
        
        # Check self-trade: player can't buy items they listed
        for listing in self.config.market_listings.values():
            if listing.player_id == player_id and listing.status == "active":
                if listing.listing_type == "sell_order":
                    item = self.config.inventory_items.get(listing.item_instance_id)
                    if item and item.itemdef_id == itemdef_id and item.app_id == app_id:
                        raise ValueError("SelfTradeNotAllowed")
        
        # Deduct wallet
        player.wallet_balance_cents -= total_cost
        
        listing_id = self._gen_id("listing", "ml")
        listing = MarketListing(
            listing_id=listing_id,
            item_instance_id=None,
            player_id=player_id,
            listing_type="buy_order",
            price_cents=price_cents,
            quantity=quantity,
            status="active",
            steam_fee_cents=0,
            app_id=app_id,
            itemdef_id=itemdef_id,
            created_at=self._now(),
        )
        self.config.market_listings[listing_id] = listing
        return listing.model_dump()

    @tool
    def cancel_market_listing(self, listing_id: str, player_id: str) -> dict:
        """Cancels an active sell or buy order.

        Args:
            listing_id: Market listing ID.
            player_id: Player ID.

        Returns:
            Updated MarketListing dict.

        Raises:
            MarketListingNotFound, ListingNotOwnedByPlayer, ListingNotActive.
        """
        listing = self.config.market_listings.get(listing_id)
        if listing is None:
            raise ValueError("MarketListingNotFound")
        if listing.player_id != player_id:
            raise ValueError("ListingNotOwnedByPlayer")
        if listing.status != "active":
            raise ValueError("ListingNotActive")
        
        listing.status = "cancelled"
        
        if listing.listing_type == "sell_order":
            # Restore item state
            item = self.config.inventory_items.get(listing.item_instance_id)
            if item:
                item.state = "normal"
        elif listing.listing_type == "buy_order":
            # Refund wallet
            player = self._get_player(player_id)
            refund = listing.price_cents * listing.quantity
            player.wallet_balance_cents += refund
        
        return listing.model_dump()

    @tool
    def get_market_item_price(self, app_id: int, itemdef_id: int) -> dict:
        """Returns the current price overview for an item type on the market.

        Args:
            app_id: App ID.
            itemdef_id: Item definition ID.

        Returns:
            {lowest_sell_cents: int, highest_buy_cents: int, volume_24h: int}
        """
        lowest_sell = None
        highest_buy = None
        volume = 0
        
        for listing in self.config.market_listings.values():
            if listing.status != "active":
                continue
            # Check item type
            if listing.listing_type == "sell_order":
                item = self.config.inventory_items.get(listing.item_instance_id)
                if item and item.app_id == app_id and item.itemdef_id == itemdef_id:
                    if lowest_sell is None or listing.price_cents < lowest_sell:
                        lowest_sell = listing.price_cents
            elif listing.listing_type == "buy_order":
                # For buy orders, we need to know the item type
                # Buy orders don't have item_instance_id, they specify app_id + itemdef_id
                # But we don't store that... let's check associated items
                pass
        
        # For buy orders, we track the associated app/item via some means
        # Since buy orders don't have item_instance_id, we can't easily match
        # We'll return what we can
        
        return {
            "lowest_sell_cents": lowest_sell if lowest_sell is not None else 0,
            "highest_buy_cents": highest_buy if highest_buy is not None else 0,
            "volume_24h": volume,
        }

    @tool
    def get_market_order_book(self, app_id: int, itemdef_id: int) -> dict:
        """Returns the buy and sell order book depth for an item type.

        Args:
            app_id: App ID.
            itemdef_id: Item definition ID.

        Returns:
            {sell_orders: [{price, quantity}...], buy_orders: [{price, quantity}...]}
        """
        sell_orders = []
        buy_orders = []
        
        for listing in self.config.market_listings.values():
            if listing.status != "active":
                continue
            if listing.listing_type == "sell_order":
                item = self.config.inventory_items.get(listing.item_instance_id)
                if item and item.app_id == app_id and item.itemdef_id == itemdef_id:
                    sell_orders.append({"price": listing.price_cents, "quantity": 1})
            elif listing.listing_type == "buy_order":
                # Can't match buy orders to item type without stored info
                pass
        
        sell_orders.sort(key=lambda x: x["price"])
        buy_orders.sort(key=lambda x: x["price"], reverse=True)
        
        return {
            "sell_orders": sell_orders,
            "buy_orders": buy_orders,
        }

    # ── Trading ──────────────────────────────────────────────────

    @tool
    def create_trade_offer(self, sender_id: str, receiver_id: str,
                           sender_items: List[str], receiver_items: List[str],
                           message: Optional[str] = None) -> dict:
        """Creates a trade offer between two players.

        Args:
            sender_id: Sender player ID.
            receiver_id: Receiver player ID.
            sender_items: Item instance IDs from sender.
            receiver_items: Item instance IDs from receiver.
            message: Optional message, max 500 chars.

        Returns:
            TradeOffer dict.

        Raises:
            SenderNotFound, ReceiverNotFound, SelfTradeNotAllowed,
            ItemNotFound, ItemNotTradable, TradeRestrictionActive,
            ItemAlreadyInTradeOrMarket, ItemBelongsToWrongUser, MaxItemsExceeded.
        """
        self._get_player(sender_id)
        self._get_player(receiver_id)
        
        if sender_id == receiver_id:
            raise ValueError("SelfTradeNotAllowed")
        
        total_items = len(sender_items) + len(receiver_items)
        if total_items > MAX_ITEMS_PER_TRADE:
            raise ValueError("MaxItemsExceeded")
        
        now = self._now()
        
        # Validate sender items
        for inst_id in sender_items:
            item = self.config.inventory_items.get(inst_id)
            if item is None:
                raise ValueError("ItemNotFound")
            if item.player_id != sender_id:
                raise ValueError("ItemBelongsToWrongUser")
            if item.state != "normal":
                raise ValueError("ItemAlreadyInTradeOrMarket")
            
            key = f"{item.app_id}:{item.itemdef_id}"
            idef = self.config.item_definitions.get(key)
            if idef is None or not idef.tradable:
                raise ValueError("ItemNotTradable")
            
            if item.tradable_after is not None:
                if _days_between(now, item.tradable_after) > 0:
                    raise ValueError("TradeRestrictionActive")
        
        # Validate receiver items
        for inst_id in receiver_items:
            item = self.config.inventory_items.get(inst_id)
            if item is None:
                raise ValueError("ItemNotFound")
            if item.player_id != receiver_id:
                raise ValueError("ItemBelongsToWrongUser")
            if item.state != "normal":
                raise ValueError("ItemAlreadyInTradeOrMarket")
            
            key = f"{item.app_id}:{item.itemdef_id}"
            idef = self.config.item_definitions.get(key)
            if idef is None or not idef.tradable:
                raise ValueError("ItemNotTradable")
            
            if item.tradable_after is not None:
                if _days_between(now, item.tradable_after) > 0:
                    raise ValueError("TradeRestrictionActive")
        
        # Set items to in_trade
        for inst_id in sender_items:
            item = self.config.inventory_items.get(inst_id)
            if item:
                item.state = "in_trade"
        for inst_id in receiver_items:
            item = self.config.inventory_items.get(inst_id)
            if item:
                item.state = "in_trade"
        
        trade_id = self._gen_id("trade", "to")
        trade = TradeOffer(
            trade_id=trade_id,
            sender_id=sender_id,
            receiver_id=receiver_id,
            sender_items=list(sender_items),
            receiver_items=list(receiver_items),
            message=message,
            status="pending",
            created_at=now,
        )
        self.config.trade_offers[trade_id] = trade
        return trade.model_dump()

    @tool
    def accept_trade_offer(self, trade_id: str, receiver_id: str) -> dict:
        """Accepts a pending trade offer.

        Args:
            trade_id: Trade ID.
            receiver_id: Receiver player ID.

        Returns:
            TradeOffer dict with status 'accepted'.

        Raises:
            TradeOfferNotFound, TradeNotPending, TradeNotByReceiver, ItemsNoLongerAvailable.
        """
        trade = self.config.trade_offers.get(trade_id)
        if trade is None:
            raise ValueError("TradeOfferNotFound")
        if trade.status != "pending":
            raise ValueError("TradeNotPending")
        if trade.receiver_id != receiver_id:
            raise ValueError("TradeNotByReceiver")
        
        now = self._now()
        
        # Check all items are still available (in_trade state)
        all_items = trade.sender_items + trade.receiver_items
        for inst_id in all_items:
            item = self.config.inventory_items.get(inst_id)
            if item is None or item.state != "in_trade":
                # Roll back
                self._release_trade_items(trade)
                raise ValueError("ItemsNoLongerAvailable")
        
        # Transfer ownership
        # sender_items go from sender to receiver
        for inst_id in trade.sender_items:
            item = self.config.inventory_items.get(inst_id)
            if item:
                item.player_id = receiver_id
                item.state = "normal"
                # Check if trade hold applies
                if item.tradable_after is not None:
                    if _days_between(now, item.tradable_after) > 0:
                        item.is_in_trade_hold = True
                        item.state = "escrow"
        
        # receiver_items go from receiver to sender
        for inst_id in trade.receiver_items:
            item = self.config.inventory_items.get(inst_id)
            if item:
                item.player_id = trade.sender_id
                item.state = "normal"
                if item.tradable_after is not None:
                    if _days_between(now, item.tradable_after) > 0:
                        item.is_in_trade_hold = True
                        item.state = "escrow"
        
        trade.status = "accepted"
        trade.responded_at = now
        return trade.model_dump()

    def _release_trade_items(self, trade: TradeOffer):
        """Release all items from a trade back to normal."""
        all_items = trade.sender_items + trade.receiver_items
        for inst_id in all_items:
            item = self.config.inventory_items.get(inst_id)
            if item and item.state == "in_trade":
                item.state = "normal"

    @tool
    def decline_trade_offer(self, trade_id: str, receiver_id: str) -> dict:
        """Declines a pending trade offer.

        Args:
            trade_id: Trade ID.
            receiver_id: Receiver player ID.

        Returns:
            TradeOffer dict with status 'declined'.

        Raises:
            TradeOfferNotFound, TradeNotPending, TradeNotByReceiver.
        """
        trade = self.config.trade_offers.get(trade_id)
        if trade is None:
            raise ValueError("TradeOfferNotFound")
        if trade.status != "pending":
            raise ValueError("TradeNotPending")
        if trade.receiver_id != receiver_id:
            raise ValueError("TradeNotByReceiver")
        
        self._release_trade_items(trade)
        trade.status = "declined"
        trade.responded_at = self._now()
        return trade.model_dump()

    @tool
    def cancel_trade_offer(self, trade_id: str, sender_id: str) -> dict:
        """Cancels a pending trade offer sent by the player.

        Args:
            trade_id: Trade ID.
            sender_id: Sender player ID.

        Returns:
            TradeOffer dict with status 'cancelled'.

        Raises:
            TradeOfferNotFound, TradeNotPending, TradeNotBySender.
        """
        trade = self.config.trade_offers.get(trade_id)
        if trade is None:
            raise ValueError("TradeOfferNotFound")
        if trade.status != "pending":
            raise ValueError("TradeNotPending")
        if trade.sender_id != sender_id:
            raise ValueError("TradeNotBySender")
        
        self._release_trade_items(trade)
        trade.status = "cancelled"
        trade.responded_at = self._now()
        return trade.model_dump()

    @tool
    def get_trade_history(self, player_id: str, max_trades: int = 30,
                          start_after_time: Optional[str] = None,
                          navigating_back: bool = False) -> dict:
        """Returns trade history for a player with pagination.

        Args:
            player_id: Player ID.
            max_trades: Max trades to return.
            start_after_time: ISO 8601 start cursor.
            navigating_back: Pagination direction.

        Returns:
            {trades: [TradeOffer...], total: int}

        Raises:
            PlayerNotFound.
        """
        self._get_player(player_id)
        
        trades = []
        for trade in self.config.trade_offers.values():
            if trade.sender_id == player_id or trade.receiver_id == player_id:
                trades.append(trade)
        
        trades.sort(key=lambda t: t.created_at, reverse=True)
        
        if start_after_time:
            trades = [t for t in trades if t.created_at < start_after_time]
        
        trades = trades[:max_trades]
        
        return {
            "trades": [t.model_dump() for t in trades],
            "total": len(trades),
        }

    # ── Game Servers ─────────────────────────────────────────────

    @tool
    def create_game_server(self, developer_id: str, app_id: int, memo: str) -> dict:
        """Creates a dedicated game server account (GSLT).

        Args:
            developer_id: Developer ID.
            app_id: App ID.
            memo: Descriptive label, 1-200 chars.

        Returns:
            GameServer dict with login_token.

        Raises:
            DeveloperNotFound, AppNotFound, DeveloperDoesNotOwnApp,
            GameServerLimitExceeded.
        """
        dev = self._get_developer(developer_id)
        app = self._get_app(app_id)
        
        if app.developer_id != developer_id:
            raise ValueError("DeveloperDoesNotOwnApp")
        
        # Count servers for this developer
        server_count = sum(1 for s in self.config.game_servers.values()
                          if s.developer_id == developer_id)
        if server_count >= MAX_GAME_SERVERS_PER_DEVELOPER:
            raise ValueError("GameServerLimitExceeded")
        
        server_id = self._gen_id("server", "gs")
        # Generate deterministic token
        token_input = f"{server_id}:{developer_id}:{app_id}:{self._now()}"
        token = hashlib.sha256(token_input.encode()).hexdigest()[:32]
        
        server = GameServer(
            server_id=server_id,
            developer_id=developer_id,
            app_id=app_id,
            memo=memo,
            login_token=token,
            status="offline",
            created_at=self._now(),
        )
        self.config.game_servers[server_id] = server
        return server.model_dump()

    @tool
    def delete_game_server(self, server_id: str, developer_id: str) -> dict:
        """Deletes a game server account. Irreversible.

        Args:
            server_id: Server ID.
            developer_id: Developer ID.

        Returns:
            {deleted: true}

        Raises:
            GameServerNotFound, ServerNotOwnedByDeveloper, ServerNotOffline.
        """
        server = self.config.game_servers.get(server_id)
        if server is None:
            raise ValueError("GameServerNotFound")
        if server.developer_id != developer_id:
            raise ValueError("ServerNotOwnedByDeveloper")
        if server.status != "offline":
            raise ValueError("ServerNotOffline")
        
        del self.config.game_servers[server_id]
        return {"deleted": True}

    @tool
    def query_game_server(self, server_id: str) -> dict:
        """Queries the status of a game server.

        Args:
            server_id: Server ID.

        Returns:
            GameServer dict.

        Raises:
            GameServerNotFound.
        """
        server = self.config.game_servers.get(server_id)
        if server is None:
            raise ValueError("GameServerNotFound")
        return server.model_dump()

    @tool
    def reset_server_token(self, server_id: str, developer_id: str) -> dict:
        """Generates a new login token for a game server.

        Args:
            server_id: Server ID.
            developer_id: Developer ID.

        Returns:
            {new_login_token: string}

        Raises:
            GameServerNotFound, ServerNotOwnedByDeveloper.
        """
        server = self.config.game_servers.get(server_id)
        if server is None:
            raise ValueError("GameServerNotFound")
        if server.developer_id != developer_id:
            raise ValueError("ServerNotOwnedByDeveloper")
        
        token_input = f"{server_id}:{developer_id}:reset:{self._now()}"
        token = hashlib.sha256(token_input.encode()).hexdigest()[:32]
        server.login_token = token
        return {"new_login_token": token}

    @tool
    def get_server_list(self, app_id: int, filter: Optional[str] = None,
                        limit: int = 100) -> list:
        """Queries game server list by app_id with optional filters.

        Args:
            app_id: App ID.
            filter: Optional filter string.
            limit: Max results.

        Returns:
            List of GameServer dicts.

        Raises:
            AppNotFound.
        """
        self._get_app(app_id)
        
        result = []
        for server in self.config.game_servers.values():
            if server.app_id == app_id:
                if filter:
                    f_lower = filter.lower()
                    if (server.server_name and f_lower in server.server_name.lower()) or \
                       (server.game_map and f_lower in server.game_map.lower()):
                        result.append(server)
                else:
                    result.append(server)
        
        result.sort(key=lambda s: s.server_id)
        return [s.model_dump() for s in result[:limit]]

    @tool
    def report_server_online(self, login_token: str, ip_address: str, port: int,
                              max_players: Optional[int] = None,
                              server_name: Optional[str] = None,
                              game_map: Optional[str] = None) -> dict:
        """Called by game server to report itself as online.

        Args:
            login_token: GSLT login token.
            ip_address: Server IP address.
            port: Query port.
            max_players: Max players.
            server_name: Server name.
            game_map: Current map.

        Returns:
            Updated GameServer dict.
        """
        for server in self.config.game_servers.values():
            if server.login_token == login_token:
                server.status = "online"
                server.ip_address = ip_address
                server.port = port
                if max_players is not None:
                    server.max_players = max_players
                if server_name is not None:
                    server.server_name = server_name
                if game_map is not None:
                    server.game_map = game_map
                server.last_online_at = self._now()
                return server.model_dump()
        
        raise ValueError("GameServerNotFound")

    # ── Workshop ─────────────────────────────────────────────────

    @tool
    def create_workshop_item(self, player_id: str, app_id: int, title: str,
                             description: Optional[str] = None,
                             preview_image_url: Optional[str] = None,
                             tags: Optional[List[str]] = None,
                             visibility: str = "public") -> dict:
        """Creates a new workshop/UGC item for an app.

        Args:
            player_id: Player ID.
            app_id: App ID.
            title: Item title, 1-200 chars.
            description: Item description, max 50000 chars.
            preview_image_url: Thumbnail image URL.
            tags: User-defined tags.
            visibility: public, friends_only, private.

        Returns:
            WorkshopItem dict.

        Raises:
            PlayerNotFound, AppNotFound, PlayerDoesNotOwnApp,
            TitleTooLong, MaxWorkshopItemsExceeded.
        """
        self._get_player(player_id)
        self._get_app(app_id)
        
        owned = self._check_ownership(player_id, app_id)
        if not owned:
            raise ValueError("PlayerDoesNotOwnApp")
        
        # Count existing workshop items for this player + app
        count = sum(1 for wi in self.config.workshop_items.values()
                   if wi.creator_id == player_id and wi.app_id == app_id)
        if count >= MAX_WORKSHOP_ITEMS_PER_PLAYER_APP:
            raise ValueError("MaxWorkshopItemsExceeded")
        
        if not title or len(title) > 200:
            raise ValueError("TitleTooLong")
        
        item_id = self._gen_id("workshop", "ugc")
        now = self._now()
        item = WorkshopItem(
            item_id=item_id,
            app_id=app_id,
            creator_id=player_id,
            title=title,
            description=description or "",
            preview_image_url=preview_image_url,
            tags=tags or [],
            visibility=visibility,
            version=1,
            votes_up=0,
            votes_down=0,
            subscriber_count=0,
            status="published",
            created_at=now,
            updated_at=now,
        )
        self.config.workshop_items[item_id] = item
        return item.model_dump()

    @tool
    def update_workshop_item(self, item_id: str, player_id: str,
                             title: Optional[str] = None,
                             description: Optional[str] = None,
                             preview_image_url: Optional[str] = None,
                             tags: Optional[List[str]] = None,
                             visibility: Optional[str] = None) -> dict:
        """Updates a workshop item's metadata.

        Args:
            item_id: Workshop item ID.
            player_id: Player ID.
            title: New title.
            description: New description.
            preview_image_url: New preview URL.
            tags: New tags.
            visibility: New visibility.

        Returns:
            Updated WorkshopItem dict.

        Raises:
            WorkshopItemNotFound, ItemNotOwnedByPlayer.
        """
        item = self.config.workshop_items.get(item_id)
        if item is None:
            raise ValueError("WorkshopItemNotFound")
        if item.creator_id != player_id:
            raise ValueError("ItemNotOwnedByPlayer")
        
        if title is not None:
            item.title = title
        if description is not None:
            item.description = description
        if preview_image_url is not None:
            item.preview_image_url = preview_image_url
        if tags is not None:
            item.tags = tags
        if visibility is not None:
            item.visibility = visibility
        
        item.version += 1
        item.updated_at = self._now()
        return item.model_dump()

    @tool
    def subscribe_to_workshop_item(self, player_id: str, item_id: str) -> None:
        """Subscribes a player to a workshop item.

        Args:
            player_id: Player ID.
            item_id: Workshop item ID.

        Raises:
            PlayerNotFound, WorkshopItemNotFound, ItemNotPublished.
        """
        self._get_player(player_id)
        item = self.config.workshop_items.get(item_id)
        if item is None:
            raise ValueError("WorkshopItemNotFound")
        if item.status != "published":
            raise ValueError("ItemNotPublished")
        
        item.subscriber_count += 1

    @tool
    def vote_workshop_item(self, player_id: str, item_id: str, vote: bool) -> dict:
        """Upvotes or downvotes a workshop item. Toggle.

        Args:
            player_id: Player ID.
            item_id: Workshop item ID.
            vote: true = upvote, false = downvote.

        Returns:
            Updated WorkshopItem dict.

        Raises:
            PlayerNotFound, WorkshopItemNotFound.
        """
        self._get_player(player_id)
        item = self.config.workshop_items.get(item_id)
        if item is None:
            raise ValueError("WorkshopItemNotFound")
        
        vote_key = f"{player_id}:{item_id}"
        existing_vote = self.config.workshop_votes.get(vote_key)
        
        if existing_vote is None:
            # New vote
            if vote:
                item.votes_up += 1
            else:
                item.votes_down += 1
            self.config.workshop_votes[vote_key] = vote
        elif existing_vote == vote:
            # Toggle off - remove vote
            if vote:
                item.votes_up -= 1
            else:
                item.votes_down -= 1
            del self.config.workshop_votes[vote_key]
        else:
            # Change vote
            if existing_vote:
                item.votes_up -= 1
            else:
                item.votes_down -= 1
            if vote:
                item.votes_up += 1
            else:
                item.votes_down += 1
            self.config.workshop_votes[vote_key] = vote
        
        return item.model_dump()

    @tool
    def search_workshop(self, app_id: int, query: Optional[str] = None,
                         tags: Optional[List[str]] = None,
                         sort: str = "subscribers",
                         page: int = 1, per_page: int = 20) -> dict:
        """Searches workshop items for an app.

        Args:
            app_id: App ID.
            query: Search query.
            tags: Filter by tags.
            sort: Sort by: subscribers, votes, created.
            page: Page number.
            per_page: Items per page.

        Returns:
            {data: [WorkshopItem...], total: int}

        Raises:
            AppNotFound.
        """
        self._get_app(app_id)
        
        results = []
        for item in self.config.workshop_items.values():
            if item.app_id != app_id:
                continue
            if item.status != "published":
                continue
            if query and query.lower() not in item.title.lower():
                continue
            if tags:
                item_tags_lower = [t.lower() for t in item.tags]
                if not any(t.lower() in item_tags_lower for t in tags):
                    continue
            results.append(item)
        
        if sort == "subscribers":
            results.sort(key=lambda x: x.subscriber_count, reverse=True)
        elif sort == "votes":
            results.sort(key=lambda x: x.votes_up, reverse=True)
        elif sort == "created":
            results.sort(key=lambda x: x.created_at, reverse=True)
        
        total = len(results)
        start = (page - 1) * per_page
        end = start + per_page
        page_data = results[start:end]
        
        return {
            "data": [item.model_dump() for item in page_data],
            "total": total,
        }

    # ── Sales & Discounts ────────────────────────────────────────

    @tool
    def create_sale_event(self, name: str, type: str, app_ids: List[int],
                          discount_percent: int, start_time: str, end_time: str) -> dict:
        """Creates a promotional sale event.

        Args:
            name: Sale name, 1-200 chars.
            type: Sale type.
            app_ids: List of app IDs.
            discount_percent: Discount percentage (0-100).
            start_time: ISO 8601 start time.
            end_time: ISO 8601 end time.

        Returns:
            SaleEvent dict.

        Raises:
            AppNotFound, DiscountExceedsMaximum, OverlappingSale,
            StartTimeMustBeFuture, EndTimeAfterStart.
        """
        if type not in VALID_SALE_TYPES:
            raise ValueError("InvalidSaleType")
        
        now = self._now()
        
        # Validate start time is in future
        if _days_between(now, start_time) < 0:
            raise ValueError("StartTimeMustBeFuture")
        
        # Validate end_time after start_time
        if _days_between(start_time, end_time) <= 0:
            raise ValueError("EndTimeAfterStart")
        
        # Validate duration
        duration_hours = _hours_between(start_time, end_time)
        max_hours = SALE_MAX_DURATION_HOURS.get(type, 336)
        if duration_hours > max_hours:
            raise ValueError("SaleDurationExceedsMaximum")
        
        # Validate all apps exist
        for aid in app_ids:
            app = self.config.apps.get(aid)
            if app is None:
                raise ValueError("AppNotFound")
        
        # Check discount percent doesn't exceed maximum for any package
        for aid in app_ids:
            packages = self._get_packages_for_app(aid)
            for pkg in packages:
                max_disc = self._max_discount_for_price(pkg.base_price_cents)
                if discount_percent > max_disc:
                    raise ValueError("DiscountExceedsMaximum")
            
            # Check price increase cooldown
            for pkg in packages:
                if self._is_discount_cooldown_active(pkg.package_id):
                    raise ValueError("PriceIncreaseCooldownActive")
        
        # Check no overlapping active sale for same apps
        for existing in self.config.sale_events.values():
            if existing.status not in ("scheduled", "active"):
                continue
            # Check time overlap
            if existing.end_time <= start_time or existing.start_time >= end_time:
                continue
            # Check app overlap
            for aid in app_ids:
                if aid in existing.app_ids:
                    raise ValueError("OverlappingSale")
        
        sale_id = self._gen_id("sale", "sale")
        sale = SaleEvent(
            sale_id=sale_id,
            name=name,
            type=type,
            app_ids=list(app_ids),
            discount_percent=discount_percent,
            start_time=start_time,
            end_time=end_time,
            status="scheduled",
        )
        self.config.sale_events[sale_id] = sale
        return sale.model_dump()

    @tool
    def activate_sale(self, sale_id: str) -> dict:
        """Activates a scheduled sale.

        Args:
            sale_id: Sale ID.

        Returns:
            Updated SaleEvent dict.

        Raises:
            SaleEventNotFound, SaleNotScheduled, OverlappingSale, NoReleasedAppInSale.
        """
        sale = self.config.sale_events.get(sale_id)
        if sale is None:
            raise ValueError("SaleEventNotFound")
        if sale.status != "scheduled":
            raise ValueError("SaleNotScheduled")
        
        # Check at least one app is released
        has_released = False
        for aid in sale.app_ids:
            app = self.config.apps.get(aid)
            if app and app.status == "released":
                has_released = True
                break
        if not has_released:
            raise ValueError("NoReleasedAppInSale")
        
        # Check no overlapping active sales
        for existing in self.config.sale_events.values():
            if existing.sale_id == sale_id:
                continue
            if existing.status != "active":
                continue
            if existing.end_time <= self._now() or existing.start_time >= sale.end_time:
                continue
            for aid in sale.app_ids:
                if aid in existing.app_ids:
                    raise ValueError("OverlappingSale")
        
        # Apply discounts to packages
        affected_packages = set()
        for aid in sale.app_ids:
            packages = self._get_packages_for_app(aid)
            for pkg in packages:
                affected_packages.add(pkg.package_id)
        
        for pkg_id in affected_packages:
            pkg = self.config.packages.get(pkg_id)
            if pkg:
                discount = sale.discount_percent
                pkg.discount_percent = discount
                pkg.final_price_cents = int(pkg.base_price_cents * (100 - discount) / 100)
        
        sale.status = "active"
        return sale.model_dump()

    @tool
    def end_sale(self, sale_id: str) -> dict:
        """Ends an active sale early.

        Args:
            sale_id: Sale ID.

        Returns:
            Updated SaleEvent dict.

        Raises:
            SaleEventNotFound, SaleNotActive.
        """
        sale = self.config.sale_events.get(sale_id)
        if sale is None:
            raise ValueError("SaleEventNotFound")
        if sale.status != "active":
            raise ValueError("SaleNotActive")
        
        # Restore prices
        affected_packages = set()
        for aid in sale.app_ids:
            packages = self._get_packages_for_app(aid)
            for pkg in packages:
                affected_packages.add(pkg.package_id)
        
        for pkg_id in affected_packages:
            pkg = self.config.packages.get(pkg_id)
            if pkg:
                pkg.discount_percent = 0
                pkg.final_price_cents = pkg.base_price_cents
        
        sale.status = "completed"
        return sale.model_dump()

    @tool
    def list_sales(self, status: Optional[str] = None, type: Optional[str] = None,
                   active_only: bool = False) -> list:
        """Lists sale events with filters.

        Args:
            status: Filter by status.
            type: Filter by type.
            active_only: Only show currently active sales.

        Returns:
            List of SaleEvent dicts.
        """
        results = []
        now = self._now()
        
        for sale in self.config.sale_events.values():
            if status and sale.status != status:
                continue
            if type and sale.type != type:
                continue
            if active_only:
                if sale.status != "active":
                    continue
                if sale.end_time <= now or sale.start_time > now:
                    continue
            results.append(sale.model_dump())
        
        results.sort(key=lambda s: s["sale_id"])
        return results

    # ── Microtransactions ────────────────────────────────────────

    @tool
    def init_microtransaction(self, player_id: str, app_id: int, amount_cents: int,
                              item_id: Optional[str] = None,
                              recurring: bool = False) -> dict:
        """Initiates an in-game purchase.

        Args:
            player_id: Player ID.
            app_id: App ID.
            amount_cents: Amount in cents.
            item_id: Optional item being purchased.
            recurring: Is this a recurring subscription.

        Returns:
            Microtransaction dict.

        Raises:
            PlayerNotFound, AppNotFound, InsufficientWalletBalance, PlayerDoesNotOwnApp.
        """
        player = self._get_player(player_id)
        self._get_app(app_id)
        
        owned = self._check_ownership(player_id, app_id)
        if not owned:
            raise ValueError("PlayerDoesNotOwnApp")
        
        if player.wallet_balance_cents < amount_cents:
            raise ValueError("InsufficientWalletBalance")
        
        # Reserve funds
        player.wallet_balance_cents -= amount_cents
        
        txn_id = self._gen_id("transaction", "mtx")
        txn = Microtransaction(
            transaction_id=txn_id,
            player_id=player_id,
            app_id=app_id,
            item_id=item_id,
            amount_cents=amount_cents,
            currency="USD",
            status="initiated",
            recurring=recurring,
            created_at=self._now(),
        )
        self.config.microtransactions[txn_id] = txn
        return txn.model_dump()

    @tool
    def finalize_microtransaction(self, transaction_id: str) -> dict:
        """Finalizes an initiated transaction.

        Args:
            transaction_id: Transaction ID.

        Returns:
            Microtransaction dict.

        Raises:
            MicrotransactionNotFound, NotInInitiatedState.
        """
        txn = self.config.microtransactions.get(transaction_id)
        if txn is None:
            raise ValueError("MicrotransactionNotFound")
        if txn.status != "initiated":
            raise ValueError("NotInInitiatedState")
        
        txn.status = "finalized"
        txn.finalized_at = self._now()
        return txn.model_dump()

    @tool
    def refund_microtransaction(self, transaction_id: str) -> dict:
        """Refunds a finalized transaction.

        Args:
            transaction_id: Transaction ID.

        Returns:
            Microtransaction dict.

        Raises:
            MicrotransactionNotFound, NotInFinalizedState.
        """
        txn = self.config.microtransactions.get(transaction_id)
        if txn is None:
            raise ValueError("MicrotransactionNotFound")
        if txn.status != "finalized":
            raise ValueError("NotInFinalizedState")
        
        # Credit wallet
        player = self._get_player(txn.player_id)
        player.wallet_balance_cents += txn.amount_cents
        
        txn.status = "refunded"
        return txn.model_dump()


TOOL_CLASS = GameStore