"""
GameStore — a digital game publishing and distribution platform environment.
"""

from datetime import datetime, timedelta, timezone
from typing import Dict, List, Optional, Tuple

from pydantic import BaseModel, Field, model_validator
from src.utils.decorator import tool


# ─────────────────────────────────────────────
# Database Schema — Pydantic Models
# ─────────────────────────────────────────────

class Developer(BaseModel):
    """A developer/publisher account on the platform."""
    developer_id: str = Field(..., description="Unique identifier (e.g., 'dev_xxx')")
    name: str = Field(..., min_length=1, max_length=200, description="Display name (1-200 chars)")
    email: str = Field(..., description="Contact email")
    website: str = Field(default="", description="Developer website URL")
    is_active: bool = Field(default=True, description="Whether account is active")


class App(BaseModel):
    """A digital application (game, DLC, demo, soundtrack, tool, video)."""
    app_id: int = Field(..., ge=0, description="Unique app identifier (uint32)")
    developer_id: str = Field(..., description="Owning developer")
    name: str = Field(..., description="App name (unique per developer)")
    type: str = Field(..., pattern=r"^(game|dlc|demo|soundtrack|tool|video)$", description="App type")
    is_free: bool = Field(default=False, description="Whether the app is free")
    status: str = Field(default="draft", pattern=r"^(draft|review_pending|approved|rejected|released|retired)$",
                        description="Lifecycle status")
    release_date: str = Field(default="", description="ISO 8601 release date")
    parent_app_id: Optional[int] = Field(default=None, description="For DLC/demo/soundtrack, parent app ID")
    platforms: List[str] = Field(default=["windows"], description="List of platforms (windows, mac, linux)")
    genres: List[str] = Field(default=[], description="Genre tags")
    categories: List[str] = Field(default=[], description="Category tags")
    short_description: str = Field(default="", description="Store tagline")
    detailed_description: str = Field(default="", description="Full HTML description")
    header_image_url: str = Field(default="", description="Store header image")
    screenshots: List[str] = Field(default=[], description="Store screenshot URLs")


class Build(BaseModel):
    """A game build on a specific branch."""
    build_id: str = Field(..., description="Unique build identifier")
    app_id: int = Field(..., description="App this build belongs to")
    branch: str = Field(default="default", description="Branch name")
    build_number: int = Field(..., ge=1, description="Monotonically increasing build number")
    description: str = Field(default="", description="Build description")
    created_at: str = Field(..., description="ISO 8601 timestamp")


class Package(BaseModel):
    """A purchasable package containing one or more apps."""
    package_id: int = Field(..., ge=0, description="Unique package ID")
    app_ids: List[int] = Field(..., description="Apps included in this package")
    name: str = Field(..., description="Package display name")
    base_price_cents: int = Field(..., ge=0, description="Base price in USD cents")
    final_price_cents: int = Field(..., ge=0, description="Current effective price after discount")
    discount_percent: int = Field(default=0, ge=0, le=100, description="Applied discount percentage")
    currency: str = Field(default="USD", description="ISO 4217 currency code")
    status: str = Field(default="active", pattern=r"^(active|disabled|pending_review)$", description="Package status")
    created_at: str = Field(..., description="ISO 8601 timestamp")
    price_updated_at: str = Field(default="", description="ISO 8601 timestamp of last price change")
    released_price_cents: Optional[int] = Field(default=None, description="Price at package creation for release lock")
    sale_discount_applied: int = Field(default=0, ge=0, le=100, description="Discount from active sale")


class Player(BaseModel):
    """A player account on the platform."""
    player_id: str = Field(..., description="Unique player identifier (e.g., 'player_xxx')")
    steam_id: str = Field(..., pattern=r"^\d{17}$", description="17-digit numeric SteamID")
    username: str = Field(..., description="Unique display handle")
    wallet_balance_cents: int = Field(default=0, ge=0, description="Steam Wallet balance in cents")
    country_code: str = Field(default="US", pattern=r"^[A-Z]{2}$", description="ISO 3166-1 alpha-2 billing country")
    developer_id: Optional[str] = Field(default=None, description="Linked developer account ID, if the player is also a developer")


class License(BaseModel):
    """A license granting a player access to a package."""
    license_id: str = Field(..., description="Unique license ID")
    player_id: str = Field(..., description="License owner")
    package_id: int = Field(..., description="Purchased package")
    grant_type: str = Field(..., pattern=r"^(purchase|auto_grant|gift|free_weekend|store_purchase)$",
                            description="How the license was granted")
    granted_at: str = Field(..., description="ISO 8601 timestamp")


class Review(BaseModel):
    """A player-written review of an app."""
    review_id: str = Field(..., description="Unique review ID")
    player_id: str = Field(..., description="Author")
    app_id: int = Field(..., description="Reviewed app")
    recommended: bool = Field(..., description="True = thumbs up, false = thumbs down")
    review_text: str = Field(default="", max_length=10000, description="Review content (max 10,000 chars)")
    playtime_at_review_minutes: int = Field(default=0, ge=0, description="Player playtime when review was written")
    created_at: str = Field(..., description="ISO 8601 timestamp")
    updated_at: str = Field(..., description="ISO 8601 timestamp")


class AchievementDefinition(BaseModel):
    """Definition of an achievement for an app."""
    achievement_id: str = Field(..., description="Unique achievement ID")
    app_id: int = Field(..., description="Associated app")
    api_name: str = Field(..., description="Internal name (unique per app)")
    display_name: str = Field(..., description="Player-facing name")
    description: str = Field(default="", description="How to unlock")
    hidden: bool = Field(default=False, description="Whether hidden until unlocked")


class PlayerAchievement(BaseModel):
    """Tracks a player's progress toward an achievement."""
    player_id: str = Field(..., description="Player")
    achievement_id: str = Field(..., description="Achievement definition")
    unlocked: bool = Field(default=False, description="Whether unlocked")
    unlock_time: str = Field(default="", description="ISO 8601 timestamp if unlocked")


class ItemDefinition(BaseModel):
    """Defines a type of virtual item for an app."""
    itemdef_id: int = Field(..., ge=1, le=999999, description="Unique item definition ID within app (1-999,999)")
    app_id: int = Field(..., description="Owning app")
    name: str = Field(..., description="Item display name")
    type: str = Field(default="item", pattern=r"^(item|bundle|generator|playtimegenerator|tag_generator)$",
                      description="Item type")
    marketable: bool = Field(default=False, description="Can be sold on market")
    tradable: bool = Field(default=False, description="Can be traded between players")
    exchange_recipe: str = Field(default="", description="Crafting recipe string (format: 'itemdef_id1:qty1,itemdef_id2:qty2')")
    bundle_contents: str = Field(default="", description="Bundle/generator expansion rules")
    promo_rules: str = Field(default="", description="Promotion grant rules")
    purchase_limit: int = Field(default=0, ge=0, description="Max quantity per player (0 = unlimited)")


class InventoryItem(BaseModel):
    """A specific instance of a virtual item owned by a player."""
    item_instance_id: str = Field(..., description="Unique instance ID")
    app_id: int = Field(..., description="Owning app")
    player_id: str = Field(..., description="Owner")
    itemdef_id: int = Field(..., description="Item definition reference")
    quantity: int = Field(default=1, ge=0, description="Quantity if stackable")
    state: str = Field(default="normal", pattern=r"^(normal|in_trade|in_market_listing|escrow)$",
                       description="Item state")
    tradable_after: str = Field(default="", description="ISO 8601 when trade restriction lifts")
    marketable_after: str = Field(default="", description="ISO 8601 when market restriction lifts")


class MarketListing(BaseModel):
    """A buy or sell order on the community market."""
    listing_id: str = Field(..., description="Unique listing ID")
    item_instance_id: str = Field(default="", description="Item listed (for sell orders)")
    player_id: str = Field(..., description="Seller (sell order) or buyer (buy order)")
    listing_type: str = Field(..., pattern=r"^(sell_order|buy_order)$", description="Order type")
    price_cents: int = Field(..., ge=1, description="Price per item in cents")
    quantity: int = Field(default=1, ge=1, description="Quantity offered")
    status: str = Field(default="active", pattern=r"^(active|filled|cancelled|expired)$",
                        description="Listing status")
    steam_fee_cents: int = Field(default=0, ge=0, description="Platform fee (computed)")
    created_at: str = Field(..., description="ISO 8601 timestamp")


class TradeOffer(BaseModel):
    """A trade offer between two players."""
    trade_id: str = Field(..., description="Unique trade ID")
    sender_id: str = Field(..., description="Sender player")
    receiver_id: str = Field(..., description="Receiver player")
    sender_items: List[str] = Field(default=[], description="Item instance IDs offered by sender")
    receiver_items: List[str] = Field(default=[], description="Item instance IDs offered by receiver")
    message: str = Field(default="", max_length=500, description="Optional message (max 500 chars)")
    status: str = Field(default="pending", pattern=r"^(pending|accepted|declined|cancelled|countered|expired)$",
                        description="Trade status")
    created_at: str = Field(..., description="ISO 8601 timestamp")


class GameServer(BaseModel):
    """A game server account (GSLT) for hosting a game."""
    server_id: str = Field(..., description="Unique server ID")
    developer_id: str = Field(..., description="Owning developer")
    app_id: int = Field(..., description="Game this server runs")
    memo: str = Field(..., description="Descriptive label")
    login_token: str = Field(..., description="GSLT token (shown only once)")
    status: str = Field(default="offline", pattern=r"^(offline|online|banned|expired)$",
                        description="Server status")
    player_count: int = Field(default=0, ge=0, description="Current players online")
    created_at: str = Field(..., description="ISO 8601 timestamp")


class WorkshopItem(BaseModel):
    """A user-generated content item on the Steam Workshop."""
    item_id: str = Field(..., description="Unique UGC item ID")
    app_id: int = Field(..., description="Parent game")
    creator_id: str = Field(..., description="Player who created it")
    title: str = Field(..., min_length=1, max_length=200, description="Item title")
    description: str = Field(default="", max_length=50000, description="Item description")
    visibility: str = Field(default="public", pattern=r"^(public|friends_only|private)$",
                            description="Visibility setting")
    status: str = Field(default="published", pattern=r"^(published|hidden|removed)$",
                        description="Item status")
    version: int = Field(default=1, ge=1, description="Version number, incremented on each update")
    subscriber_count: int = Field(default=0, ge=0, description="Number of subscribers")
    created_at: str = Field(..., description="ISO 8601 timestamp")
    updated_at: str = Field(..., description="ISO 8601 timestamp")
    tags: List[str] = Field(default=[], description="User-defined tags")
    votes: Dict[str, bool] = Field(default={}, description="Votes: player_id -> True for upvote, False for downvote")


class SaleEvent(BaseModel):
    """A promotional sale event on the store."""
    sale_id: str = Field(..., description="Unique sale ID")
    name: str = Field(..., description="Sale name")
    type: str = Field(..., pattern=r"^(seasonal|themed_festival|daily_deal|weekend_deal|free_weekend|publisher_weekend)$",
                      description="Sale type")
    app_ids: List[int] = Field(..., description="Participating apps")
    discount_percent: int = Field(..., ge=0, le=100, description="Discount percentage (0-100)")
    start_time: str = Field(..., description="ISO 8601 start")
    end_time: str = Field(..., description="ISO 8601 end")
    status: str = Field(default="scheduled", pattern=r"^(scheduled|active|completed|cancelled)$",
                        description="Sale status")
    affected_package_ids: List[int] = Field(default=[], description="Packages discounted by this sale")


class PendingTransaction(BaseModel):
    """A pending in-game microtransaction."""
    transaction_id: str = Field(..., description="Unique transaction ID")
    player_id: str = Field(..., description="Player ID")
    app_id: int = Field(..., description="App ID")
    amount_cents: int = Field(..., ge=0, description="Amount in cents")
    item_id: str = Field(default="", description="Optional item being purchased")
    status: str = Field(default="pending", pattern=r"^(pending|completed|cancelled)$",
                        description="Transaction status")
    created_at: str = Field(..., description="ISO 8601 timestamp")


class GameStoreScenario(BaseModel):
    """Top-level scenario model holding the full storefront state."""
    current_time: str = Field(default="2024-01-01T00:00:00Z", description="Current time as ISO 8601 string")

    # Counters for auto-generated IDs
    next_developer_num: int = Field(default=1, ge=1, description="Counter for developer IDs")
    next_player_num: int = Field(default=1, ge=1, description="Counter for player IDs")
    next_app_id: int = Field(default=1, ge=0, description="Counter for app IDs")
    next_package_id: int = Field(default=1, ge=0, description="Counter for package IDs")
    next_review_num: int = Field(default=1, ge=1, description="Counter for review IDs")
    next_achievement_num: int = Field(default=1, ge=1, description="Counter for achievement IDs")
    next_item_instance_num: int = Field(default=1, ge=1, description="Counter for item instance IDs")
    next_listing_num: int = Field(default=1, ge=1, description="Counter for listing IDs")
    next_trade_num: int = Field(default=1, ge=1, description="Counter for trade IDs")
    next_server_num: int = Field(default=1, ge=1, description="Counter for server IDs")
    next_ugc_num: int = Field(default=1, ge=1, description="Counter for UGC item IDs")
    next_sale_num: int = Field(default=1, ge=1, description="Counter for sale IDs")
    next_license_num: int = Field(default=1, ge=1, description="Counter for license IDs")
    next_build_num: int = Field(default=1, ge=1, description="Counter for build IDs")
    next_transaction_num: int = Field(default=1, ge=1, description="Counter for transaction IDs")

    # Data stores
    developers: Dict[str, Developer] = Field(default={}, description="Developers by developer_id")
    apps: Dict[int, App] = Field(default={}, description="Apps by app_id")
    packages: Dict[int, Package] = Field(default={}, description="Packages by package_id")
    players: Dict[str, Player] = Field(default={}, description="Players by player_id")
    licenses: Dict[str, License] = Field(default={}, description="Licenses by license_id")
    reviews: Dict[str, Review] = Field(default={}, description="Reviews by review_id")
    achievement_definitions: Dict[str, AchievementDefinition] = Field(default={}, description="Achievement definitions by achievement_id")
    player_achievements: Dict[str, PlayerAchievement] = Field(default={}, description="Player achievements by composite key 'player_id:achievement_id'")
    item_definitions: Dict[str, ItemDefinition] = Field(default={}, description="Item definitions by 'app_id:itemdef_id'")
    inventory_items: Dict[str, InventoryItem] = Field(default={}, description="Inventory items by item_instance_id")
    market_listings: Dict[str, MarketListing] = Field(default={}, description="Market listings by listing_id")
    trade_offers: Dict[str, TradeOffer] = Field(default={}, description="Trade offers by trade_id")
    game_servers: Dict[str, GameServer] = Field(default={}, description="Game servers by server_id")
    workshop_items: Dict[str, WorkshopItem] = Field(default={}, description="Workshop items by item_id")
    workshop_subscriptions: Dict[str, List[str]] = Field(default={}, description="Workshop item subscriptions: item_id -> list of subscriber player_ids")
    sale_events: Dict[str, SaleEvent] = Field(default={}, description="Sale events by sale_id")
    builds: Dict[str, Build] = Field(default={}, description="Builds by build_id")
    pending_transactions: Dict[str, PendingTransaction] = Field(default={}, description="Pending microtransactions by transaction_id")

    # Playtime tracking: player_id -> app_id -> minutes
    playtime_minutes: Dict[str, Dict[int, int]] = Field(default={}, description="Playtime per player per app")

    @model_validator(mode="before")
    @classmethod
    def fill_defaults(cls, data):
        """Ensure all dict fields default to empty dict if not provided."""
        defaults = {
            "developers": {}, "apps": {}, "packages": {}, "players": {},
            "licenses": {}, "reviews": {}, "achievement_definitions": {},
            "player_achievements": {}, "item_definitions": {}, "inventory_items": {},
            "market_listings": {}, "trade_offers": {}, "game_servers": {},
            "workshop_items": {}, "workshop_subscriptions": {}, "sale_events": {}, "builds": {},
            "pending_transactions": {}, "playtime_minutes": {},
        }
        if isinstance(data, dict):
            for k, v in defaults.items():
                data.setdefault(k, v)
        return data


DATABASE_SCHEMA = [
    Developer, App, Build, Package, Player, License, Review,
    AchievementDefinition, PlayerAchievement, ItemDefinition, InventoryItem,
    MarketListing, TradeOffer, GameServer, WorkshopItem, SaleEvent,
    PendingTransaction, GameStoreScenario,
]


# ─────────────────────────────────────────────
# Environment Class
# ─────────────────────────────────────────────

class GameStore:
    """A digital game publishing and distribution platform (Steamworks-like)."""

    # Maximum limits
    MAX_GAME_SERVERS_PER_DEVELOPER = 1000
    MAX_WORKSHOP_ITEMS_PER_PLAYER_PER_APP = 1000
    MAX_TRADE_ITEMS = 100
    MIN_PACKAGE_PRICE_CENTS = 99  # $0.99
    STEAM_FEE_PERCENT = 10  # 10% platform fee on market
    MIN_STEAM_FEE_CENTS = 1

    # Sale type constraints
    SALE_MAX_DISCOUNT = {
        "seasonal": 75, "themed_festival": 75, "daily_deal": 90,
        "weekend_deal": 90, "free_weekend": 100, "publisher_weekend": 90,
    }
    SALE_MAX_DURATION_HOURS = {
        "seasonal": 336, "themed_festival": 336, "daily_deal": 24,
        "weekend_deal": 72, "free_weekend": 72, "publisher_weekend": 72,
    }

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = GameStoreScenario(**config)

    # ── Helpers ──────────────────────────────────────────────

    def _now(self) -> str:
        return self.config.current_time

    def _parse_iso(self, s: str) -> datetime:
        """Parse ISO 8601 string to datetime (assumes UTC)."""
        if s.endswith("Z"):
            s = s[:-1] + "+00:00"
        return datetime.fromisoformat(s)

    def _days_since(self, past_iso: str) -> float:
        """Number of days between past_iso and current_time."""
        if not past_iso:
            return float("inf")
        now = self._parse_iso(self._now())
        past = self._parse_iso(past_iso)
        return (now - past).total_seconds() / 86400.0

    def _hours_since(self, past_iso: str) -> float:
        if not past_iso:
            return float("inf")
        now = self._parse_iso(self._now())
        past = self._parse_iso(past_iso)
        return (now - past).total_seconds() / 3600.0

    def _next_id(self, prefix: str, counter_attr: str) -> str:
        """Generate a sequential ID like 'dev_1', 'player_2', etc."""
        num = getattr(self.config, counter_attr)
        setattr(self.config, counter_attr, num + 1)
        return f"{prefix}{num}"

    def _next_int_id(self, counter_attr: str) -> int:
        num = getattr(self.config, counter_attr)
        setattr(self.config, counter_attr, num + 1)
        return num

    def _get_developer(self, developer_id: str) -> Developer:
        dev = self.config.developers.get(developer_id)
        if not dev:
            raise ValueError(f"Developer '{developer_id}' not found")
        return dev

    def _get_player(self, player_id: str) -> Player:
        player = self.config.players.get(player_id)
        if not player:
            raise ValueError(f"Player '{player_id}' not found")
        return player

    def _get_app(self, app_id: int) -> App:
        app = self.config.apps.get(app_id)
        if not app:
            raise ValueError(f"App '{app_id}' not found")
        return app

    def _get_package(self, package_id: int) -> Package:
        pkg = self.config.packages.get(package_id)
        if not pkg:
            raise ValueError(f"Package '{package_id}' not found")
        return pkg

    def _get_inventory_item(self, item_instance_id: str) -> InventoryItem:
        item = self.config.inventory_items.get(item_instance_id)
        if not item:
            raise ValueError(f"Inventory item '{item_instance_id}' not found")
        return item

    def _get_item_definition(self, app_id: int, itemdef_id: int) -> ItemDefinition:
        key = f"{app_id}:{itemdef_id}"
        idef = self.config.item_definitions.get(key)
        if not idef:
            raise ValueError(f"Item definition '{itemdef_id}' for app '{app_id}' not found")
        return idef

    def _player_owns_package(self, player_id: str, package_id: int) -> bool:
        return any(
            lic.package_id == package_id and lic.player_id == player_id
            for lic in self.config.licenses.values()
        )

    def _player_owns_app(self, player_id: str, app_id: int) -> bool:
        """Check if a player owns any package that includes the given app."""
        for lic in self.config.licenses.values():
            if lic.player_id == player_id:
                pkg = self.config.packages.get(lic.package_id)
                if pkg and app_id in pkg.app_ids:
                    return True
        return False

    def _get_playtime(self, player_id: str, app_id: int) -> int:
        return self.config.playtime_minutes.get(player_id, {}).get(app_id, 0)

    def _set_playtime(self, player_id: str, app_id: int, minutes: int):
        self.config.playtime_minutes.setdefault(player_id, {})[app_id] = minutes

    def _compute_steam_fee(self, price_cents: int) -> int:
        """Compute platform fee for a market transaction."""
        fee = max(price_cents * self.STEAM_FEE_PERCENT // 100, self.MIN_STEAM_FEE_CENTS)
        return fee

    def _item_is_tradable(self, item: InventoryItem) -> bool:
        # Auto-release escrow if trade restriction time has passed
        if item.state == "escrow":
            if item.tradable_after and self._parse_iso(self._now()) >= self._parse_iso(item.tradable_after):
                item.state = "normal"
            else:
                return False
        if item.state != "normal":
            return False
        if item.tradable_after and self._parse_iso(self._now()) < self._parse_iso(item.tradable_after):
            return False
        return True

    def _item_is_marketable(self, item: InventoryItem) -> bool:
        # Auto-release escrow if market restriction time has passed
        if item.state == "escrow":
            if item.marketable_after and self._parse_iso(self._now()) >= self._parse_iso(item.marketable_after):
                item.state = "normal"
            else:
                return False
        if item.state != "normal":
            return False
        if item.marketable_after and self._parse_iso(self._now()) < self._parse_iso(item.marketable_after):
            return False
        return True

    def _get_player_inventory_items(self, player_id: str) -> List[InventoryItem]:
        return [it for it in self.config.inventory_items.values() if it.player_id == player_id]

    def _filter_sale_type_discount(self, sale_type: str, discount: int) -> int:
        max_disc = self.SALE_MAX_DISCOUNT.get(sale_type, 75)
        return min(discount, max_disc)

    def _price_tier_max_discount(self, base_price_cents: int) -> int:
        """Returns the maximum discount percentage allowed for a given base price.

        Price tiers:
          - < $5.00 (500 cents): max 50%
          - < $10.00 (1000 cents): max 75%
          - >= $10.00: no additional restriction (100%)
        """
        if base_price_cents < 500:
            return 50
        elif base_price_cents < 1000:
            return 75
        return 100

    def _check_overlapping_active_sales(self, app_ids: List[int], exclude_sale_id: Optional[str] = None) -> Optional[str]:
        """Check if any of the given apps already has an active sale. Returns the conflicting sale name or None."""
        for sale in self.config.sale_events.values():
            if sale.status != "active":
                continue
            if exclude_sale_id and sale.sale_id == exclude_sale_id:
                continue
            for aid in app_ids:
                if aid in sale.app_ids:
                    return sale.name
        return None

    def _apply_sale_to_packages(self, sale: SaleEvent):
        """Apply discount to all affected packages."""
        for pkg in self.config.packages.values():
            if pkg.status != "active":
                continue
            for aid in sale.app_ids:
                if aid in pkg.app_ids:
                    # Calculate combined discount: max of existing sale discount and new sale
                    new_disc = self._filter_sale_type_discount(sale.type, sale.discount_percent)
                    combined_disc = max(pkg.sale_discount_applied, new_disc)
                    pkg.sale_discount_applied = combined_disc
                    pkg.discount_percent = combined_disc
                    pkg.final_price_cents = pkg.base_price_cents * (100 - combined_disc) // 100
                    if aid not in sale.affected_package_ids:
                        sale.affected_package_ids.append(pkg.package_id)
                    break

    def _restore_package_prices(self, sale: SaleEvent):
        """Restore package prices after a sale completes or is cancelled."""
        for pkg_id in sale.affected_package_ids:
            pkg = self.config.packages.get(pkg_id)
            if not pkg:
                continue
            # Recompute combined discount from other active sales
            max_other_disc = 0
            for other_sale in self.config.sale_events.values():
                if other_sale.sale_id == sale.sale_id or other_sale.status != "active":
                    continue
                for aid in other_sale.app_ids:
                    if aid in pkg.app_ids:
                        other_disc = self._filter_sale_type_discount(other_sale.type, other_sale.discount_percent)
                        max_other_disc = max(max_other_disc, other_disc)
                        break
            pkg.sale_discount_applied = max_other_disc
            pkg.discount_percent = max_other_disc
            pkg.final_price_cents = pkg.base_price_cents * (100 - max_other_disc) // 100

    # ── Tools ────────────────────────────────────────────────

    @tool
    def create_developer(self, name: str, email: str, website: str = "") -> dict:
        """Creates a new developer/publisher account.

        Args:
            name: Display name (1-200 chars).
            email: Contact email.
            website: Developer website URL (optional).

        Returns:
            Dictionary with the created developer's developer_id and name.
        """
        # Validate name uniqueness
        for dev in self.config.developers.values():
            if dev.name.lower() == name.lower():
                raise ValueError(f"Developer name '{name}' already exists")

        developer_id = self._next_id("dev_", "next_developer_num")
        dev = Developer(
            developer_id=developer_id,
            name=name,
            email=email,
            website=website,
            is_active=True,
        )
        self.config.developers[developer_id] = dev
        return {"developer_id": developer_id, "name": name}

    @tool
    def create_app(self, developer_id: str, name: str, type: str = "game",
                   parent_app_id: Optional[int] = None, is_free: bool = False,
                   platforms: Optional[List[str]] = None,
                   genres: Optional[List[str]] = None,
                   categories: Optional[List[str]] = None) -> dict:
        """Creates a new application in 'draft' status.

        Args:
            developer_id: Owning developer ID.
            name: App name (unique per developer).
            type: App type (game, dlc, demo, soundtrack, tool, video).
            parent_app_id: Parent app ID for DLC/demo/soundtrack.
            is_free: Free app flag.
            platforms: List of platforms (windows, mac, linux).
            genres: Genre tags.
            categories: Category tags.

        Returns:
            Dictionary with the created app_id and name.
        """
        dev = self._get_developer(developer_id)
        if not dev.is_active:
            raise ValueError(f"Developer '{developer_id}' is not active")

        # Validate type
        valid_types = {"game", "dlc", "demo", "soundtrack", "tool", "video"}
        if type not in valid_types:
            raise ValueError(f"Invalid app type '{type}'. Must be one of: {valid_types}")

        # Name unique per developer
        for app in self.config.apps.values():
            if app.developer_id == developer_id and app.name.lower() == name.lower():
                raise ValueError(f"App name '{name}' already exists for this developer")

        # DLC/demo/soundtrack require a parent app
        if type in ("dlc", "demo", "soundtrack"):
            if parent_app_id is None:
                raise ValueError(f"{type} requires a parent_app_id")
            parent = self._get_app(parent_app_id)
            if parent.developer_id != developer_id:
                raise ValueError("Parent app must be owned by the same developer")
            if parent.status != "released":
                raise ValueError(f"Parent app must be 'released', not '{parent.status}'")
            if type == "dlc" and parent.type != "game":
                raise ValueError("DLC parent must be a game")
            if type == "demo" and parent.type != "game":
                raise ValueError("Demo parent must be a game")

        app_id = self._next_int_id("next_app_id")
        app = App(
            app_id=app_id,
            developer_id=developer_id,
            name=name,
            type=type,
            is_free=is_free,
            status="draft",
            parent_app_id=parent_app_id,
            platforms=platforms or ["windows"],
            genres=genres or [],
            categories=categories or [],
        )
        self.config.apps[app_id] = app
        return {"app_id": app_id, "name": name}

    @tool
    def update_app_store_page(self, app_id: int, short_description: str = "",
                               detailed_description: str = "", header_image_url: str = "",
                               screenshots: Optional[List[str]] = None) -> dict:
        """Updates the store page fields for an app (developer-side).

        Args:
            app_id: App ID to update.
            short_description: Store tagline.
            detailed_description: Full HTML description.
            header_image_url: Store header image URL.
            screenshots: List of screenshot URLs.

        Returns:
            Dictionary confirming the update.
        """
        app = self._get_app(app_id)
        if app.status not in ("draft", "review_pending", "approved"):
            raise ValueError(f"Cannot update store page for app in '{app.status}' status")

        if short_description:
            app.short_description = short_description
        if detailed_description:
            app.detailed_description = detailed_description
        if header_image_url:
            app.header_image_url = header_image_url
        if screenshots is not None:
            app.screenshots = screenshots
        return {"app_id": app_id, "status": app.status}

    @tool
    def submit_app_for_review(self, app_id: int) -> dict:
        """Submits a draft or rejected app for review.

        Validates store page completeness (short description, detailed description,
        header image, at least one category, at least one genre, at least one screenshot).
        Transitions status from 'draft' or 'rejected' to 'review_pending'.

        Args:
            app_id: App ID to submit.

        Returns:
            Dictionary with app_id and new status.
        """
        app = self._get_app(app_id)
        if app.status not in ("draft", "rejected"):
            raise ValueError(f"App '{app_id}' is in '{app.status}' status, expected 'draft' or 'rejected'")

        # Store page completeness validation
        errors = []
        if not app.short_description:
            errors.append("short_description is required")
        if not app.detailed_description:
            errors.append("detailed_description is required")
        if not app.header_image_url:
            errors.append("header_image_url is required")
        if not app.categories:
            errors.append("at least one category is required")
        if not app.genres:
            errors.append("at least one genre is required")
        if not app.screenshots:
            errors.append("at least one screenshot is required")
        if errors:
            raise ValueError(f"Store page incomplete: {', '.join(errors)}")

        app.status = "review_pending"
        return {"app_id": app_id, "status": app.status}

    @tool
    def release_app(self, app_id: int) -> dict:
        """Releases an approved app.

        Sets status to 'released', release_date to current time.
        Requires at least one active package containing this app and
        at least one build on the default branch.

        Args:
            app_id: App ID to release.

        Returns:
            Dictionary with app_id and release_date.
        """
        app = self._get_app(app_id)
        if app.status != "approved":
            raise ValueError(f"App '{app_id}' is in '{app.status}' status, expected 'approved'")

        # Check for at least one active package containing this app
        has_package = any(
            pkg.status == "active" and app_id in pkg.app_ids
            for pkg in self.config.packages.values()
        )
        if not has_package:
            raise ValueError(f"App '{app_id}' must be in at least one active package before release")

        # Check for at least one build on the default branch
        has_build = any(
            build.app_id == app_id and build.branch == "default"
            for build in self.config.builds.values()
        )
        if not has_build:
            raise ValueError(f"App '{app_id}' must have at least one build on the 'default' branch")

        now = self._now()
        app.status = "released"
        app.release_date = now

        # Set released_price_cents on all packages containing this app
        for pkg in self.config.packages.values():
            if app_id in pkg.app_ids and pkg.released_price_cents is None:
                pkg.released_price_cents = pkg.base_price_cents

        return {"app_id": app_id, "release_date": now}

    @tool
    def approve_app(self, app_id: int) -> dict:
        """Approves a review-pending app, transitioning it to 'approved'.

        Args:
            app_id: App ID to approve.

        Returns:
            Dictionary with app_id and new status.
        """
        app = self._get_app(app_id)
        if app.status != "review_pending":
            raise ValueError(f"App '{app_id}' is in '{app.status}' status, expected 'review_pending'")
        app.status = "approved"
        return {"app_id": app_id, "status": app.status}

    @tool
    def reject_app(self, app_id: int, reason: str = "") -> dict:
        """Rejects a review-pending app, transitioning it to 'rejected'.

        The app can be resubmitted by calling submit_app_for_review again.

        Args:
            app_id: App ID to reject.
            reason: Optional rejection reason.

        Returns:
            Dictionary with app_id and new status.
        """
        app = self._get_app(app_id)
        if app.status != "review_pending":
            raise ValueError(f"App '{app_id}' is in '{app.status}' status, expected 'review_pending'")
        app.status = "rejected"
        return {"app_id": app_id, "status": app.status, "reason": reason}

    @tool
    def retire_app(self, app_id: int) -> dict:
        """Retires a released app, transitioning it to 'retired'.

        Args:
            app_id: App ID to retire.

        Returns:
            Dictionary with app_id and new status.
        """
        app = self._get_app(app_id)
        if app.status != "released":
            raise ValueError(f"App '{app_id}' is in '{app.status}' status, expected 'released'")
        app.status = "retired"
        return {"app_id": app_id, "status": app.status}

    @tool
    def create_build(self, app_id: int, developer_id: str, branch: str = "default",
                     description: str = "") -> dict:
        """Creates a new build for an app on a specific branch.

        Args:
            app_id: App to build for.
            developer_id: Developer creating the build.
            branch: Branch name (default: 'default').
            description: Build description.

        Returns:
            Dictionary with build_id, app_id, build_number, and branch.
        """
        app = self._get_app(app_id)
        if app.developer_id != developer_id:
            raise ValueError("Developer does not own this app")
        self._get_developer(developer_id)

        # Get next build number for this app
        existing_builds = [b for b in self.config.builds.values() if b.app_id == app_id]
        build_number = max((b.build_number for b in existing_builds), default=0) + 1

        build_id = self._next_id("build_", "next_build_num")
        build = Build(
            build_id=build_id,
            app_id=app_id,
            branch=branch,
            build_number=build_number,
            description=description,
            created_at=self._now(),
        )
        self.config.builds[build_id] = build
        return {"build_id": build_id, "app_id": app_id, "build_number": build_number, "branch": branch}

    @tool
    def create_package(self, developer_id: str, name: str, app_ids: List[int],
                       base_price_cents: int, currency: str = "USD") -> dict:
        """Creates a purchasable package.

        Base price must meet minimum threshold ($0.99 equivalent).
        All app_ids must exist and belong to the same developer.

        Args:
            developer_id: Developer creating the package.
            name: Package display name.
            app_ids: List of app IDs included.
            base_price_cents: Base price in USD cents (>= 0).
            currency: Currency code (e.g., USD).

        Returns:
            Dictionary with package_id, name, and price.
        """
        self._get_developer(developer_id)

        if not app_ids:
            raise ValueError("Package must include at least one app")

        # All apps must exist and belong to the same developer
        for aid in app_ids:
            app = self._get_app(aid)
            if app.developer_id != developer_id:
                raise ValueError(f"App '{aid}' is not owned by developer '{developer_id}'")

        # Minimum price floor ($0.99) unless all apps are free
        all_free = all(self.config.apps[aid].is_free for aid in app_ids)
        if not all_free and base_price_cents < self.MIN_PACKAGE_PRICE_CENTS:
            raise ValueError(f"Base price must be at least {self.MIN_PACKAGE_PRICE_CENTS} cents ($0.99)")
        if base_price_cents < 0:
            raise ValueError("Base price must be non-negative")

        package_id = self._next_int_id("next_package_id")
        now = self._now()
        pkg = Package(
            package_id=package_id,
            app_ids=app_ids,
            name=name,
            base_price_cents=base_price_cents,
            final_price_cents=base_price_cents,
            discount_percent=0,
            currency=currency,
            status="active",
            created_at=now,
            price_updated_at=now,
        )
        self.config.packages[package_id] = pkg
        return {"package_id": package_id, "name": name, "base_price_cents": base_price_cents}

    @tool
    def update_package_price(self, package_id: int, base_price_cents: int,
                              currency: str = "USD") -> dict:
        """Updates base price for a package.

        Enforces 30-day discount cooldown after a price increase, and 30-day
        release price lock (cannot increase within 30 days of package release).

        Args:
            package_id: Package ID.
            base_price_cents: New base price.
            currency: Currency code.

        Returns:
            Dictionary with package_id and new price.
        """
        pkg = self._get_package(package_id)
        if pkg.status != "active":
            raise ValueError(f"Package '{package_id}' is not active")

        if base_price_cents < 0:
            raise ValueError("Base price must be non-negative")

        now = self._now()

        # 30-day release price lock: cannot increase within 30 days of package creation
        if base_price_cents > pkg.base_price_cents and pkg.released_price_cents is not None:
            days_since_release = self._days_since(pkg.created_at)
            if days_since_release < 30:
                raise ValueError(
                    f"Cannot increase price within 30 days of release "
                    f"({days_since_release:.1f} days since creation)"
                )

        # 30-day discount cooldown after a price increase
        if base_price_cents > pkg.base_price_cents:
            days_since_price_update = self._days_since(pkg.price_updated_at)
            if days_since_price_update < 30:
                raise ValueError(
                    f"Cannot increase price within 30 days of last price change "
                    f"({days_since_price_update:.1f} days since last update)"
                )

        pkg.base_price_cents = base_price_cents
        pkg.currency = currency
        pkg.price_updated_at = now

        # Recompute final price with existing discount
        pkg.final_price_cents = base_price_cents * (100 - pkg.sale_discount_applied) // 100

        return {"package_id": package_id, "base_price_cents": base_price_cents}

    @tool
    def purchase_package(self, player_id: str, package_id: int) -> dict:
        """Purchases a package for a player.

        Deducts wallet balance. Creates a License. Validates player does not
        already own the package, and that developer accounts cannot purchase
        their own packages.

        Args:
            player_id: Purchasing player.
            package_id: Package ID.

        Returns:
            Dictionary containing the license_id and amount charged.
        """
        player = self._get_player(player_id)
        pkg = self._get_package(package_id)

        if pkg.status != "active":
            raise ValueError(f"Package '{package_id}' is not active")

        # Check if player already owns the package
        if self._player_owns_package(player_id, package_id):
            raise ValueError(f"Player '{player_id}' already owns package '{package_id}'")

        # Check that developer accounts cannot purchase their own packages
        # A player might also be a developer - check via player.developer_id link
        if player.developer_id is not None:
            for aid in pkg.app_ids:
                app = self.config.apps.get(aid)
                if app and app.developer_id == player.developer_id:
                    raise ValueError("Developer accounts cannot purchase their own packages")

        # Check wallet balance
        if player.wallet_balance_cents < pkg.final_price_cents:
            raise ValueError(
                f"Insufficient wallet balance: {player.wallet_balance_cents} cents needed, "
                f"but only {pkg.final_price_cents} cents available"
            )

        # Deduct balance
        player.wallet_balance_cents -= pkg.final_price_cents

        # Create license
        license_id = self._next_id("license_", "next_license_num")
        lic = License(
            license_id=license_id,
            player_id=player_id,
            package_id=package_id,
            grant_type="store_purchase",
            granted_at=self._now(),
        )
        self.config.licenses[license_id] = lic

        return {"license_id": license_id, "amount_cents": pkg.final_price_cents}

    @tool
    def create_player(self, username: str, country_code: str = "US",
                      wallet_balance_cents: int = 0) -> dict:
        """Creates a new player account.

        Args:
            username: Unique display handle.
            country_code: ISO 3166-1 alpha-2 billing country.
            wallet_balance_cents: Initial wallet balance.

        Returns:
            Dictionary with player_id, steam_id, and username.
        """
        # Check username uniqueness
        for p in self.config.players.values():
            if p.username.lower() == username.lower():
                raise ValueError(f"Username '{username}' already taken")

        player_id = self._next_id("player_", "next_player_num")
        # Generate a pseudo-random 17-digit SteamID
        import random
        steam_id = f"7656119{random.randint(10_000_000_00, 99_999_999_99):010d}"

        player = Player(
            player_id=player_id,
            steam_id=steam_id,
            username=username,
            wallet_balance_cents=wallet_balance_cents,
            country_code=country_code,
        )
        self.config.players[player_id] = player
        return {"player_id": player_id, "steam_id": steam_id, "username": username}

    @tool
    def add_wallet_funds(self, player_id: str, amount_cents: int) -> dict:
        """Adds funds to a player's Steam Wallet.

        Args:
            player_id: Player ID.
            amount_cents: Amount to add in cents (must be positive).

        Returns:
            Dictionary with player_id and new wallet balance.
        """
        if amount_cents <= 0:
            raise ValueError("Amount must be positive")
        player = self._get_player(player_id)
        player.wallet_balance_cents += amount_cents
        return {"player_id": player_id, "wallet_balance_cents": player.wallet_balance_cents}

    @tool
    def record_playtime(self, player_id: str, app_id: int, minutes: int) -> dict:
        """Records playtime for a player on an app.

        Args:
            player_id: Player ID.
            app_id: App ID.
            minutes: Additional minutes played (must be non-negative).

        Returns:
            Dictionary with player_id, app_id, and total playtime.
        """
        if minutes < 0:
            raise ValueError("Minutes must be non-negative")
        player = self._get_player(player_id)
        app = self._get_app(app_id)

        current = self._get_playtime(player_id, app_id)
        self._set_playtime(player_id, app_id, current + minutes)
        return {"player_id": player_id, "app_id": app_id, "total_playtime_minutes": current + minutes}

    @tool
    def submit_review(self, player_id: str, app_id: int, recommended: bool,
                       review_text: str = "") -> dict:
        """Submits a player review for an app.

        Player must own the app and have at least 5 minutes playtime.
        Only one review per player per app; updates existing review if resubmitted.

        Args:
            player_id: Review author.
            app_id: Reviewed app.
            recommended: Thumbs up (true) or down (false).
            review_text: Review content (max 10,000 chars).

        Returns:
            Dictionary with review_id and recommended status.
        """
        player = self._get_player(player_id)
        app = self._get_app(app_id)

        # Must own the app
        if not self._player_owns_app(player_id, app_id):
            raise ValueError(f"Player '{player_id}' does not own app '{app_id}'")

        # Must have at least 5 minutes playtime
        playtime = self._get_playtime(player_id, app_id)
        if playtime < 5:
            raise ValueError(f"Player must have at least 5 minutes playtime (current: {playtime})")

        if len(review_text) > 10000:
            raise ValueError("Review text exceeds 10,000 character limit")

        now = self._now()

        # Check for existing review
        existing_review = None
        for rev in self.config.reviews.values():
            if rev.player_id == player_id and rev.app_id == app_id:
                existing_review = rev
                break

        if existing_review:
            # Update existing review
            existing_review.recommended = recommended
            existing_review.review_text = review_text
            existing_review.updated_at = now
            return {"review_id": existing_review.review_id, "recommended": recommended, "updated": True}

        # Create new review
        review_id = self._next_id("review_", "next_review_num")
        review = Review(
            review_id=review_id,
            player_id=player_id,
            app_id=app_id,
            recommended=recommended,
            review_text=review_text,
            playtime_at_review_minutes=playtime,
            created_at=now,
            updated_at=now,
        )
        self.config.reviews[review_id] = review
        return {"review_id": review_id, "recommended": recommended, "updated": False}

    @tool
    def define_achievement(self, app_id: int, api_name: str, display_name: str,
                            description: str = "", hidden: bool = False) -> dict:
        """Creates a new achievement definition for an app.

        Args:
            app_id: App ID.
            api_name: Internal name (unique per app).
            display_name: Player-facing name.
            description: How to unlock.
            hidden: Whether hidden until unlocked.

        Returns:
            Dictionary with achievement_id and api_name.
        """
        app = self._get_app(app_id)

        # api_name must be unique per app
        for ach in self.config.achievement_definitions.values():
            if ach.app_id == app_id and ach.api_name.lower() == api_name.lower():
                raise ValueError(f"Achievement api_name '{api_name}' already exists for app '{app_id}'")

        achievement_id = self._next_id("ach_", "next_achievement_num")
        ach_def = AchievementDefinition(
            achievement_id=achievement_id,
            app_id=app_id,
            api_name=api_name,
            display_name=display_name,
            description=description,
            hidden=hidden,
        )
        self.config.achievement_definitions[achievement_id] = ach_def
        return {"achievement_id": achievement_id, "api_name": api_name}

    @tool
    def unlock_achievement(self, player_id: str, achievement_id: str) -> dict:
        """Unlocks an achievement for a player. Idempotent.

        Player must own the app associated with the achievement.

        Args:
            player_id: Player ID.
            achievement_id: Achievement definition ID.

        Returns:
            Dictionary with achievement_id, unlocked status, and whether it was newly unlocked.
        """
        player = self._get_player(player_id)
        ach_def = self.config.achievement_definitions.get(achievement_id)
        if not ach_def:
            raise ValueError(f"Achievement '{achievement_id}' not found")

        # Player must own the app
        if not self._player_owns_app(player_id, ach_def.app_id):
            raise ValueError(f"Player '{player_id}' does not own app '{ach_def.app_id}'")

        composite_key = f"{player_id}:{achievement_id}"
        existing = self.config.player_achievements.get(composite_key)

        if existing and existing.unlocked:
            return {"achievement_id": achievement_id, "unlocked": True, "newly_unlocked": False}

        now = self._now()
        if existing:
            existing.unlocked = True
            existing.unlock_time = now
        else:
            pa = PlayerAchievement(
                player_id=player_id,
                achievement_id=achievement_id,
                unlocked=True,
                unlock_time=now,
            )
            self.config.player_achievements[composite_key] = pa

        return {"achievement_id": achievement_id, "unlocked": True, "newly_unlocked": True}

    @tool
    def define_item(self, app_id: int, itemdef_id: int, name: str,
                     type: str = "item", marketable: bool = False,
                     tradable: bool = False, exchange_recipe: str = "",
                     bundle_contents: str = "", promo_rules: str = "",
                     purchase_limit: int = 0) -> dict:
        """Defines a new item type for an app (developer-side).

        Args:
            app_id: Owning app.
            itemdef_id: Unique item definition ID within app (1-999,999).
            name: Item display name.
            type: Item type (item, bundle, generator, playtimegenerator, tag_generator).
            marketable: Can be sold on market.
            tradable: Can be traded.
            exchange_recipe: Crafting recipe string.
            bundle_contents: Bundle/generator expansion rules.
            promo_rules: Promotion grant rules.
            purchase_limit: Max quantity per player (0 = unlimited).

        Returns:
            Dictionary with the item definition key.
        """
        app = self._get_app(app_id)

        if itemdef_id < 1 or itemdef_id > 999999:
            raise ValueError("itemdef_id must be between 1 and 999,999")

        key = f"{app_id}:{itemdef_id}"
        if key in self.config.item_definitions:
            raise ValueError(f"Item definition '{itemdef_id}' already exists for app '{app_id}'")

        valid_types = {"item", "bundle", "generator", "playtimegenerator", "tag_generator"}
        if type not in valid_types:
            raise ValueError(f"Invalid item type '{type}'")

        idef = ItemDefinition(
            itemdef_id=itemdef_id,
            app_id=app_id,
            name=name,
            type=type,
            marketable=marketable,
            tradable=tradable,
            exchange_recipe=exchange_recipe,
            bundle_contents=bundle_contents,
            promo_rules=promo_rules,
            purchase_limit=purchase_limit,
        )
        self.config.item_definitions[key] = idef
        return {"itemdef_key": key, "name": name}

    def _grant_item_instance(self, player_id: str, app_id: int, itemdef_id: int,
                              quantity: int = 1) -> List[str]:
        """Internal: grant an item (or bundle/generator contents) to a player.
        Returns list of item_instance_ids created."""
        idef = self._get_item_definition(app_id, itemdef_id)
        created_ids = []

        if idef.type == "bundle" and idef.bundle_contents:
            # Expand bundle
            contents = self._parse_item_list(idef.bundle_contents)
            for c_itemdef_id, c_qty in contents:
                created_ids.extend(self._grant_item_instance(player_id, app_id, c_itemdef_id, c_qty))
            return created_ids

        if idef.type in ("generator", "playtimegenerator", "tag_generator") and idef.bundle_contents:
            # Expand generator
            contents = self._parse_item_list(idef.bundle_contents)
            import random
            for c_itemdef_id, c_qty in contents:
                created_ids.extend(self._grant_item_instance(player_id, app_id, c_itemdef_id, c_qty * quantity))
            return created_ids

        # Regular item - create instances
        for _ in range(quantity):
            instance_id = self._next_id("item_inst_", "next_item_instance_num")
            item = InventoryItem(
                item_instance_id=instance_id,
                app_id=app_id,
                player_id=player_id,
                itemdef_id=itemdef_id,
                quantity=1,
                state="normal",
            )
            self.config.inventory_items[instance_id] = item
            created_ids.append(instance_id)

        return created_ids

    def _parse_item_list(self, spec: str) -> List[Tuple[int, int]]:
        """Parse 'itemdef_id1:qty1,itemdef_id2:qty2' into list of (id, qty) tuples."""
        result = []
        if not spec.strip():
            return result
        for part in spec.split(","):
            part = part.strip()
            if not part:
                continue
            if ":" in part:
                item_id_str, qty_str = part.split(":", 1)
                result.append((int(item_id_str.strip()), int(qty_str.strip())))
            else:
                result.append((int(part.strip()), 1))
        return result

    def _parse_exchange_recipe(self, recipe_spec: str) -> Dict[int, int]:
        """Parse a recipe string into a dict of itemdef_id -> quantity needed."""
        result = {}
        if not recipe_spec.strip():
            return result
        for part in recipe_spec.split(","):
            part = part.strip()
            if not part:
                continue
            if ":" in part:
                item_id_str, qty_str = part.split(":", 1)
                result[int(item_id_str.strip())] = int(qty_str.strip())
            else:
                result[int(part.strip())] = 1
        return result

    @tool
    def grant_item(self, developer_id: str, player_id: str, app_id: int,
                    itemdef_id: int, quantity: int = 1) -> dict:
        """Grants inventory items to a player.

        Resolves bundles and generators. Checks purchase_limit and promo_rules.
        Player must own the app.

        Args:
            developer_id: Developer granting the item.
            player_id: Target player.
            app_id: App that defines the item.
            itemdef_id: Item definition ID.
            quantity: Number to grant.

        Returns:
            Dictionary with list of created item instance IDs.
        """
        self._get_developer(developer_id)
        player = self._get_player(player_id)
        app = self._get_app(app_id)

        if app.developer_id != developer_id:
            raise ValueError(f"Developer '{developer_id}' does not own app '{app_id}'")

        # Player must own the app
        if not self._player_owns_app(player_id, app_id):
            raise ValueError(f"Player '{player_id}' does not own app '{app_id}'")

        if quantity < 1:
            raise ValueError("Quantity must be at least 1")

        idef = self._get_item_definition(app_id, itemdef_id)

        # Check purchase limit
        if idef.purchase_limit > 0:
            # Count existing items of this definition owned by player
            existing_count = sum(
                it.quantity for it in self.config.inventory_items.values()
                if it.player_id == player_id and it.itemdef_id == itemdef_id and it.app_id == app_id
            )
            if existing_count + quantity > idef.purchase_limit:
                raise ValueError(
                    f"Purchase limit of {idef.purchase_limit} reached "
                    f"(already have {existing_count}, requesting {quantity})"
                )

        # Check promo_rules (basic validation - could be extended)
        if idef.promo_rules:
            # Simple check: if promo_rules contains "require_playtime" check minimum playtime
            if "require_playtime" in idef.promo_rules.lower():
                minutes_needed = 30  # default
                playtime = self._get_playtime(player_id, app_id)
                if playtime < minutes_needed:
                    raise ValueError(
                        f"Promo rule requires at least {minutes_needed} minutes playtime "
                        f"(current: {playtime})"
                    )

        # Grant items
        created_ids = self._grant_item_instance(player_id, app_id, itemdef_id, quantity)
        return {"item_instance_ids": created_ids, "quantity": quantity}

    @tool
    def exchange_items(self, player_id: str, app_id: int, target_itemdef_id: int,
                        material_item_instance_ids: List[str]) -> dict:
        """Performs an item crafting/exchange recipe atomically.

        Consumes material items and creates result items. Validates recipe match.

        Args:
            player_id: Player performing exchange.
            app_id: App ID.
            target_itemdef_id: Result item definition ID.
            material_item_instance_ids: List of item instance IDs to consume.

        Returns:
            Dictionary with created item instance IDs.
        """
        player = self._get_player(player_id)
        idef = self._get_item_definition(app_id, target_itemdef_id)

        if not idef.exchange_recipe:
            raise ValueError(f"Item definition '{target_itemdef_id}' has no exchange recipe")

        recipe = self._parse_exchange_recipe(idef.exchange_recipe)
        if not recipe:
            raise ValueError(f"Empty exchange recipe for item '{target_itemdef_id}'")

        # Validate materials: check ownership, state, and that they match the recipe
        material_items = []
        material_counts: Dict[int, int] = {}
        for inst_id in material_item_instance_ids:
            item = self._get_inventory_item(inst_id)
            if item.player_id != player_id:
                raise ValueError(f"Item '{inst_id}' does not belong to player '{player_id}'")
            if item.state != "normal":
                raise ValueError(f"Item '{inst_id}' is in state '{item.state}', expected 'normal'")
            if item.app_id != app_id:
                raise ValueError(f"Item '{inst_id}' belongs to a different app")
            material_items.append(item)
            material_counts[item.itemdef_id] = material_counts.get(item.itemdef_id, 0) + 1

        # Check recipe match
        for req_itemdef_id, req_qty in recipe.items():
            if material_counts.get(req_itemdef_id, 0) < req_qty:
                raise ValueError(
                    f"Recipe requires {req_qty}x of itemdef '{req_itemdef_id}', "
                    f"but only {material_counts.get(req_itemdef_id, 0)} provided"
                )

        # Grant result items FIRST (atomicity: don't consume materials until creation succeeds)
        created_ids = self._grant_item_instance(player_id, app_id, target_itemdef_id, 1)

        # Then consume materials (remove items)
        for item in material_items:
            del self.config.inventory_items[item.item_instance_id]

        return {"created_item_instance_ids": created_ids}

    @tool
    def create_market_listing(self, player_id: str, item_instance_id: str,
                               price_cents: int) -> dict:
        """Creates a sell order for an item on the community market.

        Item must be marketable, marketable_after must have passed, and
        item state must be 'normal'. Calculates steam fee.
        Item state becomes 'in_market_listing'.

        Args:
            player_id: Seller.
            item_instance_id: Item to list.
            price_cents: Price in cents (must be >= 1).

        Returns:
            Dictionary with listing_id, price_cents, and steam_fee_cents.
        """
        player = self._get_player(player_id)
        item = self._get_inventory_item(item_instance_id)

        if item.player_id != player_id:
            raise ValueError("Item does not belong to this player")

        if price_cents < 1:
            raise ValueError("Price must be at least 1 cent")

        # Check marketable flag
        idef = self._get_item_definition(item.app_id, item.itemdef_id)
        if not idef.marketable:
            raise ValueError("Item definition is not marketable")

        # Check marketable_after
        if not self._item_is_marketable(item):
            if item.state != "normal":
                raise ValueError(f"Item is in state '{item.state}', expected 'normal'")
            if item.marketable_after and self._parse_iso(self._now()) < self._parse_iso(item.marketable_after):
                raise ValueError("Item's market restriction has not yet lifted")

        # Compute fee
        fee = self._compute_steam_fee(price_cents)

        # Create listing
        listing_id = self._next_id("listing_", "next_listing_num")
        listing = MarketListing(
            listing_id=listing_id,
            item_instance_id=item_instance_id,
            player_id=player_id,
            listing_type="sell_order",
            price_cents=price_cents,
            quantity=1,
            status="active",
            steam_fee_cents=fee,
            created_at=self._now(),
        )
        self.config.market_listings[listing_id] = listing

        # Update item state
        item.state = "in_market_listing"

        return {"listing_id": listing_id, "price_cents": price_cents, "steam_fee_cents": fee}

    @tool
    def buy_market_listing(self, buyer_id: str, listing_id: str, quantity: int = 1) -> dict:
        """Purchases an active market listing (sell order).

        Transfers the item to buyer, credits seller (minus fees).

        Args:
            buyer_id: Buyer player ID.
            listing_id: Listing ID to buy.
            quantity: Quantity to buy (must be 1 for unique items).

        Returns:
            Dictionary with item_instance_id and amount charged.
        """
        buyer = self._get_player(buyer_id)
        listing = self.config.market_listings.get(listing_id)
        if not listing:
            raise ValueError(f"Listing '{listing_id}' not found")
        if listing.status != "active":
            raise ValueError(f"Listing '{listing_id}' is not active (status: {listing.status})")
        if listing.listing_type != "sell_order":
            raise ValueError("Can only buy from sell orders")
        if listing.player_id == buyer_id:
            raise ValueError("Cannot buy your own listing")

        item = self._get_inventory_item(listing.item_instance_id)
        if item.state != "in_market_listing":
            raise ValueError(f"Item is in state '{item.state}', expected 'in_market_listing'")

        total_cost = listing.price_cents * quantity
        total_fee = listing.steam_fee_cents * quantity
        seller_payout = total_cost - total_fee

        if buyer.wallet_balance_cents < total_cost:
            raise ValueError(
                f"Insufficient balance: need {total_cost} cents, have {buyer.wallet_balance_cents}"
            )

        # Deduct from buyer
        buyer.wallet_balance_cents -= total_cost

        # Credit seller
        seller = self._get_player(listing.player_id)
        seller.wallet_balance_cents += seller_payout

        # Transfer item to buyer
        item.player_id = buyer_id
        item.state = "normal"

        # Update listing
        listing.status = "filled"

        return {
            "item_instance_id": listing.item_instance_id,
            "amount_cents": total_cost,
            "fee_cents": total_fee,
        }

    @tool
    def cancel_market_listing(self, player_id: str, listing_id: str) -> dict:
        """Cancels an active market listing and returns the item to normal state.

        Args:
            player_id: Owner of the listing.
            listing_id: Listing ID to cancel.

        Returns:
            Dictionary confirming cancellation.
        """
        player = self._get_player(player_id)
        listing = self.config.market_listings.get(listing_id)
        if not listing:
            raise ValueError(f"Listing '{listing_id}' not found")
        if listing.player_id != player_id:
            raise ValueError("Listing does not belong to this player")
        if listing.status != "active":
            raise ValueError(f"Listing is in status '{listing.status}', expected 'active'")

        listing.status = "cancelled"

        item = self.config.inventory_items.get(listing.item_instance_id)
        if item:
            item.state = "normal"

        return {"listing_id": listing_id, "status": "cancelled"}

    @tool
    def create_trade_offer(self, sender_id: str, receiver_id: str,
                            sender_items: Optional[List[str]] = None,
                            receiver_items: Optional[List[str]] = None,
                            message: str = "") -> dict:
        """Creates a pending trade offer between two players.

        Validates all items are tradable, in 'normal' state, and
        tradable_after has passed. Cannot trade with self.
        Transitions items to 'in_trade' state.

        Args:
            sender_id: Sender player.
            receiver_id: Receiver player.
            sender_items: List of item instance IDs from sender.
            receiver_items: List of item instance IDs from receiver.
            message: Optional message (max 500 chars).

        Returns:
            Dictionary with trade_id and status.
        """
        sender = self._get_player(sender_id)
        receiver = self._get_player(receiver_id)

        if sender_id == receiver_id:
            raise ValueError("Cannot trade with yourself")

        if len(message) > 500:
            raise ValueError("Message exceeds 500 character limit")

        sender_items = sender_items or []
        receiver_items = receiver_items or []

        total_items = len(sender_items) + len(receiver_items)
        if total_items > self.MAX_TRADE_ITEMS:
            raise ValueError(f"Trade exceeds maximum of {self.MAX_TRADE_ITEMS} items")

        # Validate all sender items
        for inst_id in sender_items:
            item = self._get_inventory_item(inst_id)
            if item.player_id != sender_id:
                raise ValueError(f"Sender item '{inst_id}' does not belong to sender")
            idef = self._get_item_definition(item.app_id, item.itemdef_id)
            if not idef.tradable:
                raise ValueError(f"Item '{inst_id}' (def {item.itemdef_id}) is not tradable")
            if not self._item_is_tradable(item):
                if item.state != "normal":
                    raise ValueError(f"Item '{inst_id}' is in state '{item.state}', expected 'normal'")
                if item.tradable_after and self._parse_iso(self._now()) < self._parse_iso(item.tradable_after):
                    raise ValueError("Item's trade restriction has not yet lifted")

        # Validate all receiver items
        for inst_id in receiver_items:
            item = self._get_inventory_item(inst_id)
            if item.player_id != receiver_id:
                raise ValueError(f"Receiver item '{inst_id}' does not belong to receiver")
            idef = self._get_item_definition(item.app_id, item.itemdef_id)
            if not idef.tradable:
                raise ValueError(f"Item '{inst_id}' (def {item.itemdef_id}) is not tradable")
            if not self._item_is_tradable(item):
                if item.state != "normal":
                    raise ValueError(f"Item '{inst_id}' is in state '{item.state}', expected 'normal'")
                if item.tradable_after and self._parse_iso(self._now()) < self._parse_iso(item.tradable_after):
                    raise ValueError("Item's trade restriction has not yet lifted")

        # Set items to in_trade state
        for inst_id in sender_items + receiver_items:
            item = self.config.inventory_items[inst_id]
            item.state = "in_trade"

        # Create trade offer
        trade_id = self._next_id("trade_", "next_trade_num")
        trade = TradeOffer(
            trade_id=trade_id,
            sender_id=sender_id,
            receiver_id=receiver_id,
            sender_items=sender_items,
            receiver_items=receiver_items,
            message=message,
            status="pending",
            created_at=self._now(),
        )
        self.config.trade_offers[trade_id] = trade
        return {"trade_id": trade_id, "status": "pending"}

    @tool
    def accept_trade_offer(self, trade_id: str, receiver_id: str) -> dict:
        """Accepts a pending trade.

        Transfers ownership of all items, updates states. Applies trade
        holds if any item has remaining restriction.

        Args:
            trade_id: Trade offer ID.
            receiver_id: Receiver confirming acceptance.

        Returns:
            Dictionary with trade_id and status.
        """
        trade = self.config.trade_offers.get(trade_id)
        if not trade:
            raise ValueError(f"Trade '{trade_id}' not found")
        if trade.status != "pending":
            raise ValueError(f"Trade is in status '{trade.status}', expected 'pending'")
        if trade.receiver_id != receiver_id:
            raise ValueError("Only the receiver can accept this trade")

        now = self._now()
        now_dt = self._parse_iso(now)

        # Transfer sender items to receiver
        for inst_id in trade.sender_items:
            item = self._get_inventory_item(inst_id)
            item.player_id = trade.receiver_id
            # Check if trade hold is needed
            if item.tradable_after and self._parse_iso(item.tradable_after) > now_dt:
                item.state = "escrow"
            else:
                item.state = "normal"

        # Transfer receiver items to sender
        for inst_id in trade.receiver_items:
            item = self._get_inventory_item(inst_id)
            item.player_id = trade.sender_id
            if item.tradable_after and self._parse_iso(item.tradable_after) > now_dt:
                item.state = "escrow"
            else:
                item.state = "normal"

        trade.status = "accepted"
        return {"trade_id": trade_id, "status": "accepted"}

    @tool
    def decline_trade_offer(self, trade_id: str, player_id: str) -> dict:
        """Declines a pending trade offer.

        Args:
            trade_id: Trade offer ID.
            player_id: Player declining (sender or receiver).

        Returns:
            Dictionary with trade_id and status.
        """
        trade = self.config.trade_offers.get(trade_id)
        if not trade:
            raise ValueError(f"Trade '{trade_id}' not found")
        if trade.status != "pending":
            raise ValueError(f"Trade is in status '{trade.status}', expected 'pending'")
        if player_id not in (trade.sender_id, trade.receiver_id):
            raise ValueError("Only participants can decline this trade")

        # Return items to normal state
        for inst_id in trade.sender_items + trade.receiver_items:
            item = self.config.inventory_items.get(inst_id)
            if item and item.state == "in_trade":
                item.state = "normal"

        trade.status = "declined"
        return {"trade_id": trade_id, "status": "declined"}

    @tool
    def cancel_trade_offer(self, trade_id: str, sender_id: str) -> dict:
        """Cancels a pending trade offer (sender only).

        Args:
            trade_id: Trade offer ID.
            sender_id: Sender cancelling.

        Returns:
            Dictionary with trade_id and status.
        """
        trade = self.config.trade_offers.get(trade_id)
        if not trade:
            raise ValueError(f"Trade '{trade_id}' not found")
        if trade.status != "pending":
            raise ValueError(f"Trade is in status '{trade.status}', expected 'pending'")
        if trade.sender_id != sender_id:
            raise ValueError("Only the sender can cancel this trade")

        for inst_id in trade.sender_items + trade.receiver_items:
            item = self.config.inventory_items.get(inst_id)
            if item and item.state == "in_trade":
                item.state = "normal"

        trade.status = "cancelled"
        return {"trade_id": trade_id, "status": "cancelled"}

    @tool
    def create_game_server(self, developer_id: str, app_id: int, memo: str) -> dict:
        """Creates a game server account (GSLT) for an app.

        Developer must own the app. Max 1,000 servers per developer.

        Args:
            developer_id: Developer ID.
            app_id: Game app ID.
            memo: Descriptive label (1-200 chars).

        Returns:
            Dictionary with server_id and login_token.
        """
        dev = self._get_developer(developer_id)
        app = self._get_app(app_id)

        if app.developer_id != developer_id:
            raise ValueError("Developer does not own this app")

        if len(memo) < 1 or len(memo) > 200:
            raise ValueError("Memo must be between 1 and 200 characters")

        # Check max servers per developer
        dev_servers = sum(1 for s in self.config.game_servers.values() if s.developer_id == developer_id)
        if dev_servers >= self.MAX_GAME_SERVERS_PER_DEVELOPER:
            raise ValueError(
                f"Maximum of {self.MAX_GAME_SERVERS_PER_DEVELOPER} game servers per developer reached"
            )

        server_id = self._next_id("server_", "next_server_num")
        import random
        login_token = f"{''.join(random.choices('0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz', k=32))}"

        server = GameServer(
            server_id=server_id,
            developer_id=developer_id,
            app_id=app_id,
            memo=memo,
            login_token=login_token,
            status="offline",
            player_count=0,
            created_at=self._now(),
        )
        self.config.game_servers[server_id] = server
        return {"server_id": server_id, "login_token": login_token}

    @tool
    def delete_game_server(self, server_id: str, developer_id: str) -> dict:
        """Deletes a game server account. Irreversible.

        Server must be in 'offline' state.

        Args:
            server_id: Server ID.
            developer_id: Developer ID.

        Returns:
            Dictionary confirming deletion.
        """
        self._get_developer(developer_id)
        server = self.config.game_servers.get(server_id)
        if not server:
            raise ValueError(f"Server '{server_id}' not found")
        if server.developer_id != developer_id:
            raise ValueError("Developer does not own this server")
        if server.status != "offline":
            raise ValueError(f"Server must be offline to delete (current status: {server.status})")

        del self.config.game_servers[server_id]
        return {"server_id": server_id, "deleted": True}

    @tool
    def create_workshop_item(self, player_id: str, app_id: int, title: str,
                              description: str = "", visibility: str = "public",
                              tags: Optional[List[str]] = None) -> dict:
        """Creates a new workshop item for an app.

        Player must own the app. Max 1,000 items per player per app.

        Args:
            player_id: Creator player.
            app_id: App ID.
            title: Item title (1-200 chars).
            description: Item description (max 50,000 chars).
            visibility: Visibility (public, friends_only, private).
            tags: User-defined tags.

        Returns:
            Dictionary with item_id and title.
        """
        player = self._get_player(player_id)
        app = self._get_app(app_id)

        if not self._player_owns_app(player_id, app_id):
            raise ValueError(f"Player '{player_id}' does not own app '{app_id}'")

        if len(title) < 1 or len(title) > 200:
            raise ValueError("Title must be between 1 and 200 characters")

        if len(description) > 50000:
            raise ValueError("Description exceeds 50,000 character limit")

        valid_vis = {"public", "friends_only", "private"}
        if visibility not in valid_vis:
            raise ValueError(f"Invalid visibility '{visibility}'")

        # Check per-player-per-app limit
        player_items = sum(
            1 for wi in self.config.workshop_items.values()
            if wi.creator_id == player_id and wi.app_id == app_id
        )
        if player_items >= self.MAX_WORKSHOP_ITEMS_PER_PLAYER_PER_APP:
            raise ValueError(
                f"Maximum of {self.MAX_WORKSHOP_ITEMS_PER_PLAYER_PER_APP} workshop items "
                f"per player per app reached"
            )

        item_id = self._next_id("ugc_", "next_ugc_num")
        now = self._now()
        wi = WorkshopItem(
            item_id=item_id,
            app_id=app_id,
            creator_id=player_id,
            title=title,
            description=description,
            visibility=visibility,
            status="published",
            subscriber_count=0,
            created_at=now,
            updated_at=now,
            tags=tags or [],
        )
        self.config.workshop_items[item_id] = wi
        return {"item_id": item_id, "title": title}

    @tool
    def subscribe_workshop_item(self, player_id: str, item_id: str) -> dict:
        """Subscribes a player to a workshop item.

        Args:
            player_id: Subscribing player.
            item_id: Workshop item ID.

        Returns:
            Dictionary with item_id and new subscriber count.
        """
        player = self._get_player(player_id)
        wi = self.config.workshop_items.get(item_id)
        if not wi:
            raise ValueError(f"Workshop item '{item_id}' not found")
        if wi.status != "published":
            raise ValueError(f"Workshop item is '{wi.status}', not 'published'")
        if wi.visibility == "private" and wi.creator_id != player_id:
            raise ValueError("Cannot subscribe to a private item")

        # Track subscription and prevent duplicates
        subs = self.config.workshop_subscriptions.setdefault(item_id, [])
        if player_id in subs:
            return {"item_id": item_id, "subscriber_count": wi.subscriber_count, "already_subscribed": True}

        subs.append(player_id)
        wi.subscriber_count += 1
        return {"item_id": item_id, "subscriber_count": wi.subscriber_count}

    @tool
    def update_workshop_item(self, player_id: str, item_id: str,
                              title: str = None, description: str = None,
                              visibility: str = None,
                              tags: Optional[List[str]] = None) -> dict:
        """Updates an existing workshop item, incrementing the version.

        Only the creator may update the item. Title, description, visibility,
        and tags are optional; only provided fields are updated.

        Args:
            player_id: Creator player.
            item_id: Workshop item ID.
            title: New title (1-200 chars).
            description: New description (max 50,000 chars).
            visibility: New visibility (public, friends_only, private).
            tags: New tags list (replaces existing).

        Returns:
            Dictionary with item_id, title, and new version.
        """
        wi = self.config.workshop_items.get(item_id)
        if not wi:
            raise ValueError(f"Workshop item '{item_id}' not found")
        if wi.creator_id != player_id:
            raise ValueError("Only the creator can update this workshop item")

        if title is not None:
            if len(title) < 1 or len(title) > 200:
                raise ValueError("Title must be between 1 and 200 characters")
            wi.title = title

        if description is not None:
            if len(description) > 50000:
                raise ValueError("Description exceeds 50,000 character limit")
            wi.description = description

        if visibility is not None:
            valid_vis = {"public", "friends_only", "private"}
            if visibility not in valid_vis:
                raise ValueError(f"Invalid visibility '{visibility}'")
            wi.visibility = visibility

        if tags is not None:
            wi.tags = tags

        wi.version += 1
        wi.updated_at = self._now()
        return {"item_id": item_id, "title": wi.title, "version": wi.version}

    @tool
    def vote_workshop_item(self, player_id: str, item_id: str, upvote: bool) -> dict:
        """Cast or change a vote on a workshop item (one vote per player).

        Each player can vote only once. Casting a new vote overwrites the
        previous vote. A player cannot vote on their own item.

        Args:
            player_id: Voting player.
            item_id: Workshop item ID.
            upvote: True for upvote, False for downvote.

        Returns:
            Dictionary with item_id, upvote status, and total votes.
        """
        player = self._get_player(player_id)
        wi = self.config.workshop_items.get(item_id)
        if not wi:
            raise ValueError(f"Workshop item '{item_id}' not found")
        if wi.creator_id == player_id:
            raise ValueError("Cannot vote on your own workshop item")

        wi.votes[player_id] = upvote
        upvote_count = sum(1 for v in wi.votes.values() if v)
        downvote_count = sum(1 for v in wi.votes.values() if not v)
        return {
            "item_id": item_id,
            "upvote": upvote,
            "upvotes": upvote_count,
            "downvotes": downvote_count,
        }

    @tool
    def create_sale_event(self, name: str, type: str, app_ids: List[int],
                           discount_percent: int, start_time: str,
                           end_time: str) -> dict:
        """Creates a promotional sale event.

        Validates no overlapping active sales for same apps, discount_percent
        within maximum tier allowed, and duration limits per sale type.

        Args:
            name: Sale name.
            type: Sale type (e.g., seasonal, daily_deal).
            app_ids: Participating apps.
            discount_percent: Discount percentage (0-100).
            start_time: ISO 8601 start time.
            end_time: ISO 8601 end time (after start).

        Returns:
            Dictionary with sale_id and status.
        """
        if not app_ids:
            raise ValueError("Sale must include at least one app")

        # Validate all apps exist
        for aid in app_ids:
            self._get_app(aid)

        # Validate discount against sale type max
        max_disc = self.SALE_MAX_DISCOUNT.get(type, 75)
        if discount_percent > max_disc:
            raise ValueError(
                f"Discount {discount_percent}% exceeds maximum of {max_disc}% for '{type}'"
            )

        # Validate discount against price tiers for existing packages
        for aid in app_ids:
            for pkg in self.config.packages.values():
                if pkg.status == "active" and aid in pkg.app_ids:
                    price_tier_max = self._price_tier_max_discount(pkg.base_price_cents)
                    if discount_percent > price_tier_max:
                        raise ValueError(
                            f"Discount {discount_percent}% exceeds maximum of {price_tier_max}% "
                            f"for package '{pkg.package_id}' with base price {pkg.base_price_cents} cents"
                        )

        # Validate times
        start_dt = self._parse_iso(start_time)
        end_dt = self._parse_iso(end_time)
        now_dt = self._parse_iso(self._now())

        if end_dt <= start_dt:
            raise ValueError("End time must be after start time")

        if start_dt <= now_dt:
            raise ValueError("Start time must be in the future")

        # Check duration limit
        max_hours = self.SALE_MAX_DURATION_HOURS.get(type, 336)
        duration_hours = (end_dt - start_dt).total_seconds() / 3600.0
        if duration_hours > max_hours:
            raise ValueError(
                f"Sale duration {duration_hours:.1f}h exceeds max of {max_hours}h for '{type}'"
            )

        # Check no overlapping active/scheduled sales for same apps (during the time window)
        for sale in self.config.sale_events.values():
            if sale.status in ("active", "scheduled"):
                s_start = self._parse_iso(sale.start_time)
                s_end = self._parse_iso(sale.end_time)
                # Check time overlap
                if start_dt < s_end and end_dt > s_start:
                    for aid in app_ids:
                        if aid in sale.app_ids:
                            raise ValueError(
                                f"App '{aid}' already has a '{sale.status}' sale "
                                f"'{sale.name}' overlapping this time window"
                            )

        sale_id = self._next_id("sale_", "next_sale_num")
        sale = SaleEvent(
            sale_id=sale_id,
            name=name,
            type=type,
            app_ids=app_ids,
            discount_percent=discount_percent,
            start_time=start_time,
            end_time=end_time,
            status="scheduled",
        )
        self.config.sale_events[sale_id] = sale
        return {"sale_id": sale_id, "status": "scheduled"}

    @tool
    def activate_sale(self, sale_id: str) -> dict:
        """Activates a scheduled sale.

        Applies discounts to packages. Checks no overlapping active sales.

        Args:
            sale_id: Sale event ID.

        Returns:
            Dictionary with sale_id and status.
        """
        sale = self.config.sale_events.get(sale_id)
        if not sale:
            raise ValueError(f"Sale '{sale_id}' not found")
        if sale.status != "scheduled":
            raise ValueError(f"Sale is in status '{sale.status}', expected 'scheduled'")

        # Validate current time is within sale window
        now_dt = self._parse_iso(self._now())
        start_dt = self._parse_iso(sale.start_time)
        end_dt = self._parse_iso(sale.end_time)

        if now_dt < start_dt:
            raise ValueError("Sale start time has not been reached yet")
        if now_dt >= end_dt:
            raise ValueError("Sale end time has already passed")

        # Check no overlapping active sales for same apps
        conflict = self._check_overlapping_active_sales(sale.app_ids, exclude_sale_id=sale_id)
        if conflict:
            raise ValueError(f"Apps in this sale already have an active sale '{conflict}'")

        sale.status = "active"
        self._apply_sale_to_packages(sale)
        return {"sale_id": sale_id, "status": "active"}

    @tool
    def complete_sale(self, sale_id: str) -> dict:
        """Manually completes/completes an active sale, restoring prices.

        Args:
            sale_id: Sale event ID.

        Returns:
            Dictionary with sale_id and status.
        """
        sale = self.config.sale_events.get(sale_id)
        if not sale:
            raise ValueError(f"Sale '{sale_id}' not found")
        if sale.status != "active":
            raise ValueError(f"Sale is in status '{sale.status}', expected 'active'")

        self._restore_package_prices(sale)
        sale.status = "completed"
        return {"sale_id": sale_id, "status": "completed"}

    @tool
    def cancel_sale(self, sale_id: str) -> dict:
        """Cancels a scheduled or active sale.

        Args:
            sale_id: Sale event ID.

        Returns:
            Dictionary with sale_id and status.
        """
        sale = self.config.sale_events.get(sale_id)
        if not sale:
            raise ValueError(f"Sale '{sale_id}' not found")
        if sale.status not in ("scheduled", "active"):
            raise ValueError(f"Sale is in status '{sale.status}', expected 'scheduled' or 'active'")

        if sale.status == "active":
            self._restore_package_prices(sale)
        sale.status = "cancelled"
        return {"sale_id": sale_id, "status": "cancelled"}

    @tool
    def init_microtransaction(self, player_id: str, app_id: int,
                               amount_cents: int, item_id: str = "") -> dict:
        """Initiates an in-game purchase.

        Reserves funds from player wallet (pending). Player must own the app.

        Args:
            player_id: Player ID.
            app_id: App ID.
            amount_cents: Amount in cents (must be positive).
            item_id: Optional item being purchased.

        Returns:
            Dictionary with transaction_id and status.
        """
        player = self._get_player(player_id)
        app = self._get_app(app_id)

        if not self._player_owns_app(player_id, app_id):
            raise ValueError(f"Player '{player_id}' does not own app '{app_id}'")

        if amount_cents <= 0:
            raise ValueError("Amount must be positive")

        if player.wallet_balance_cents < amount_cents:
            raise ValueError(
                f"Insufficient balance: need {amount_cents} cents, have {player.wallet_balance_cents}"
            )

        # Reserve funds by deducting immediately (pending-style)
        player.wallet_balance_cents -= amount_cents

        txn_id = self._next_id("txn_", "next_transaction_num")
        txn = PendingTransaction(
            transaction_id=txn_id,
            player_id=player_id,
            app_id=app_id,
            amount_cents=amount_cents,
            item_id=item_id,
            status="pending",
            created_at=self._now(),
        )
        self.config.pending_transactions[txn_id] = txn
        return {"transaction_id": txn_id, "status": "pending"}

    @tool
    def finalize_microtransaction(self, transaction_id: str) -> dict:
        """Finalizes an initiated microtransaction.

        Args:
            transaction_id: Transaction ID.

        Returns:
            Dictionary with transaction_id and status.
        """
        txn = self.config.pending_transactions.get(transaction_id)
        if not txn:
            raise ValueError(f"Transaction '{transaction_id}' not found")
        if txn.status != "pending":
            raise ValueError(f"Transaction is in status '{txn.status}', expected 'pending'")

        txn.status = "completed"
        return {"transaction_id": transaction_id, "status": "completed"}

    @tool
    def cancel_microtransaction(self, transaction_id: str) -> dict:
        """Cancels an initiated microtransaction and refunds the wallet.

        Args:
            transaction_id: Transaction ID.

        Returns:
            Dictionary with transaction_id and status.
        """
        txn = self.config.pending_transactions.get(transaction_id)
        if not txn:
            raise ValueError(f"Transaction '{transaction_id}' not found")
        if txn.status != "pending":
            raise ValueError(f"Transaction is in status '{txn.status}', expected 'pending'")

        # Refund the wallet
        player = self._get_player(txn.player_id)
        player.wallet_balance_cents += txn.amount_cents

        txn.status = "cancelled"
        return {"transaction_id": transaction_id, "status": "cancelled"}


TOOL_CLASS = GameStore
