from pydantic import BaseModel, Field, field_validator, model_validator
from typing import Dict, List, Optional, Any
from src.utils.decorator import tool
import random
from datetime import datetime, timezone


# ============================================================
# Database Schema
# ============================================================

class TierConfig(BaseModel):
    """A single tier in a tiered pricing scheme."""
    up_to: object = Field(default="inf", description="Upper bound for this tier, or 'inf' for the last tier")
    unit_amount: int = Field(default=0, ge=0, description="Per-unit price in this tier")
    flat_amount: int = Field(default=0, description="Fixed fee for this tier")


class Product(BaseModel):
    """A product offering in the system."""
    product_id: str = Field(default="", description="Unique identifier, prefix prod_")
    name: str = Field(default="", max_length=200, description="Display name, max 200 characters")
    description: str = Field(default="", max_length=500, description="Description, max 500 chars")
    is_active: bool = Field(default=True, description="Whether product can be used for new plans")
    metadata: Dict[str, str] = Field(default={}, description="Key-value pairs, max 20 keys")
    created_at: str = Field(default="2024-01-01T00:00:00Z", description="ISO 8601 creation timestamp")

    @field_validator('metadata')
    @classmethod
    def validate_metadata_keys(cls, v):
        if len(v) > 20:
            raise ValueError('Metadata max 20 keys')
        return v


class Plan(BaseModel):
    """A pricing plan for a product."""
    plan_id: str = Field(default="", description="Unique identifier, prefix plan_")
    product_id: str = Field(default="", description="FK to Product")
    nickname: str = Field(default="", max_length=100, description="Internal description, max 100 chars")
    currency: str = Field(default="usd", description="ISO 4217 currency code, lowercase")
    interval: str = Field(default="month", pattern=r"^(day|week|month|year)$", description="Billing frequency")
    interval_count: int = Field(default=1, ge=1, le=365, description="Number of intervals between billings")
    billing_scheme: str = Field(default="per_unit", pattern=r"^(per_unit|tiered)$", description="per_unit or tiered")
    unit_amount: Optional[int] = Field(default=None, ge=1, description="Per-unit price in cents, nullable")
    tiers: Optional[List[TierConfig]] = Field(default=None, description="Tier boundaries for tiered pricing")
    tiers_mode: Optional[str] = Field(default=None, pattern=r"^(volume|graduated)$", description="volume or graduated")
    usage_type: str = Field(default="licensed", pattern=r"^(licensed|metered)$", description="licensed or metered")
    trial_period_days: int = Field(default=0, ge=0, le=730, description="Free trial days, 0-730")
    is_active: bool = Field(default=True, description="Whether plan can be used for new subscriptions")
    metadata: Dict[str, str] = Field(default={}, description="Key-value pairs, max 20 keys")
    created_at: str = Field(default="2024-01-01T00:00:00Z", description="ISO 8601 creation timestamp")

    @field_validator('metadata')
    @classmethod
    def validate_metadata_keys(cls, v):
        if len(v) > 20:
            raise ValueError('Metadata max 20 keys')
        return v

    @model_validator(mode='after')
    def validate_pricing_scheme(self):
        if self.billing_scheme == 'per_unit' and self.unit_amount is None:
            raise ValueError('unit_amount is required for per_unit billing scheme')
        if self.billing_scheme == 'tiered':
            if self.tiers is None:
                raise ValueError('tiers required for tiered billing scheme')
            if self.tiers_mode is None:
                raise ValueError('tiers_mode required for tiered billing scheme')
            if self.unit_amount is not None:
                raise ValueError('unit_amount should not be set for tiered billing scheme')
        return self


class AddOn(BaseModel):
    """An add-on for a plan."""
    addon_id: str = Field(default="", description="Unique identifier, prefix addon_")
    plan_id: str = Field(default="", description="FK to Plan")
    name: str = Field(default="", max_length=200, description="Display name, max 200 chars")
    unit_amount: int = Field(default=0, ge=0, description="Price per unit in cents")
    currency: str = Field(default="usd", description="ISO 4217 currency code")
    billing_scheme: str = Field(default="per_unit", pattern=r"^(per_unit|tiered)$", description="per_unit or tiered")
    tiers: Optional[List[TierConfig]] = Field(default=None, description="Tiered pricing structure, nullable")
    quantity_default: int = Field(default=1, ge=0, description="Default quantity when added")
    quantity_min: int = Field(default=0, ge=0, description="Minimum quantity")
    quantity_max: Optional[int] = Field(default=None, ge=0, description="Maximum quantity, nullable")
    is_active: bool = Field(default=True, description="Whether add-on is available")
    created_at: str = Field(default="2024-01-01T00:00:00Z", description="ISO 8601 creation timestamp")
    metadata: Dict[str, str] = Field(default={}, description="Key-value pairs, max 20 keys")

    @field_validator('metadata')
    @classmethod
    def validate_metadata_keys(cls, v):
        if len(v) > 20:
            raise ValueError('Metadata max 20 keys')
        return v


class Customer(BaseModel):
    """A customer entity."""
    customer_id: str = Field(default="", description="Unique identifier, prefix cus_")
    name: str = Field(default="", max_length=256, description="Full name or business name, max 256 chars")
    email: str = Field(default="", max_length=512, description="Email address, max 512 chars")
    phone: str = Field(default="", max_length=20, description="Phone number, max 20 chars")
    balance: int = Field(default=0, ge=-99999999, le=99999999, description="Credit balance in cents")
    currency: str = Field(default="usd", description="Default currency, ISO 4217")
    delinquent: bool = Field(default=False, description="Whether customer has an unpaid invoice")
    created_at: str = Field(default="2024-01-01T00:00:00Z", description="ISO 8601 creation timestamp")
    metadata: Dict[str, str] = Field(default={}, description="Key-value pairs, max 50 keys")

    @field_validator('metadata')
    @classmethod
    def validate_metadata_keys(cls, v):
        if len(v) > 50:
            raise ValueError('Metadata max 50 keys')
        return v


class Subscription(BaseModel):
    """A subscription for a customer."""
    subscription_id: str = Field(default="", description="Unique identifier, prefix sub_")
    customer_id: str = Field(default="", description="FK to Customer")
    status: str = Field(default="incomplete", pattern=r"^(incomplete|incomplete_expired|trialing|active|past_due|canceled|unpaid|paused)$", description="Lifecycle status")
    currency: str = Field(default="usd", description="Billing currency, ISO 4217")
    collection_method: str = Field(default="charge_automatically", pattern=r"^(charge_automatically|send_invoice)$", description="Collection method")
    billing_cycle_anchor: int = Field(default=0, ge=0, description="Unix timestamp of first billing period start")
    current_period_start: int = Field(default=0, ge=0, description="Unix timestamp of current billing period start")
    current_period_end: int = Field(default=0, ge=0, description="Unix timestamp of current billing period end")
    trial_start: Optional[int] = Field(default=None, description="Unix timestamp when trial started, nullable")
    trial_end: Optional[int] = Field(default=None, description="Unix timestamp when trial ends, nullable")
    cancel_at_period_end: bool = Field(default=False, description="Whether to cancel at period end")
    canceled_at: Optional[int] = Field(default=None, description="Unix timestamp of cancellation, nullable")
    ended_at: Optional[int] = Field(default=None, description="Unix timestamp when subscription ended/terminated, nullable")
    default_payment_method: Optional[str] = Field(default=None, description="Default payment method for charges, nullable")
    latest_invoice_id: Optional[str] = Field(default=None, description="FK to most recent Invoice, nullable")
    metadata: Dict[str, str] = Field(default={}, description="Key-value pairs, max 20 keys")
    created_at: str = Field(default="2024-01-01T00:00:00Z", description="ISO 8601 creation timestamp")

    @field_validator('metadata')
    @classmethod
    def validate_metadata_keys(cls, v):
        if len(v) > 20:
            raise ValueError('Metadata max 20 keys')
        return v


class SubscriptionItem(BaseModel):
    """An item within a subscription."""
    item_id: str = Field(default="", description="Unique identifier, prefix si_")
    subscription_id: str = Field(default="", description="FK to Subscription")
    plan_id: str = Field(default="", description="FK to Plan")
    addon_id: Optional[str] = Field(default=None, description="FK to AddOn, nullable")
    quantity: int = Field(default=1, ge=0, description="Number of units, >=0")
    current_period_start: int = Field(default=0, ge=0, description="Unix timestamp of billing period start")
    current_period_end: int = Field(default=0, ge=0, description="Unix timestamp of billing period end")
    metadata: Dict[str, str] = Field(default={}, description="Key-value pairs, max 20 keys")
    created_at: str = Field(default="2024-01-01T00:00:00Z", description="ISO 8601 creation timestamp")

    @field_validator('metadata')
    @classmethod
    def validate_metadata_keys(cls, v):
        if len(v) > 20:
            raise ValueError('Metadata max 20 keys')
        return v


class Coupon(BaseModel):
    """A coupon with discount rules."""
    coupon_id: str = Field(default="", description="Unique readable code")
    name: str = Field(default="", max_length=40, description="Display name for customers, max 40 chars")
    percent_off: Optional[float] = Field(default=None, description="Percentage discount, 0-100, nullable")
    amount_off: Optional[int] = Field(default=None, ge=1, description="Fixed discount in cents, nullable")
    currency: Optional[str] = Field(default=None, description="Required if amount_off, ISO 4217")
    duration: str = Field(default="once", pattern=r"^(once|forever|repeating)$", description="Duration type")
    duration_in_months: Optional[int] = Field(default=None, ge=1, le=12, description="Required if repeating, 1-12")
    max_redemptions: Optional[int] = Field(default=None, ge=1, description="Maximum times redeemable, nullable")
    redeem_by: Optional[int] = Field(default=None, ge=0, description="Unix timestamp of expiry, nullable")
    times_redeemed: int = Field(default=0, ge=0, description="Number of times used, auto-tracked")
    applies_to_products: Optional[List[str]] = Field(default=None, description="List of product_ids, nullable means all")
    is_valid: bool = Field(default=True, description="Whether coupon is still valid")
    created_at: str = Field(default="2024-01-01T00:00:00Z", description="ISO 8601 creation timestamp")

    @model_validator(mode='after')
    def validate_discount(self):
        if self.percent_off is None and self.amount_off is None:
            raise ValueError('Either percent_off or amount_off is required')
        if self.percent_off is not None and self.amount_off is not None:
            raise ValueError('Cannot set both percent_off and amount_off')
        if self.amount_off is not None and self.currency is None:
            raise ValueError('currency required if amount_off')
        if self.duration == 'repeating' and self.duration_in_months is None:
            raise ValueError('duration_in_months required for repeating duration')
        if self.percent_off is not None and (self.percent_off <= 0 or self.percent_off >= 100):
            raise ValueError('percent_off must be strictly between 0 and 100')
        return self


class Discount(BaseModel):
    """A discount applied to a customer or subscription."""
    discount_id: str = Field(default="", description="Unique identifier, prefix di_")
    coupon_id: str = Field(default="", description="FK to Coupon")
    customer_id: Optional[str] = Field(default=None, description="FK to Customer, nullable")
    subscription_id: Optional[str] = Field(default=None, description="FK to Subscription, nullable")
    start_date: int = Field(default=0, ge=0, description="Unix timestamp when discount started")
    end_date: Optional[int] = Field(default=None, description="Unix timestamp when discount ends, nullable")
    coupon_snapshot: Dict[str, object] = Field(default={}, description="Copy of coupon attributes at time of application")


class DiscountAllocation(BaseModel):
    """A discount allocation on an invoice line item."""
    discount_id: str = Field(default="", description="FK to Discount")
    amount: int = Field(default=0, ge=0, description="Discount amount in cents")


class InvoiceLineItem(BaseModel):
    """A line item on an invoice."""
    line_item_id: str = Field(default="", description="Unique identifier, prefix il_")
    invoice_id: str = Field(default="", description="FK to Invoice")
    description: str = Field(default="", max_length=500, description="What this line is for, max 500 chars")
    amount: int = Field(default=0, description="Line amount in cents (can be negative)")
    currency: str = Field(default="usd", description="ISO 4217")
    quantity: int = Field(default=1, ge=0, description="Unit count, >=0")
    unit_amount: int = Field(default=0, description="Per-unit price")
    period_start: int = Field(default=0, ge=0, description="Unix timestamp of service period start")
    period_end: int = Field(default=0, ge=0, description="Unix timestamp of service period end")
    is_proration: bool = Field(default=False, description="Whether this line is a proration adjustment")
    is_discountable: bool = Field(default=True, description="Whether discounts can apply to this line")
    discount_amounts: List[DiscountAllocation] = Field(default=[], description="Discount allocations")
    plan_id: Optional[str] = Field(default=None, description="FK to Plan, nullable")
    subscription_item_id: Optional[str] = Field(default=None, description="FK to SubscriptionItem, nullable")
    type: str = Field(default="subscription", pattern=r"^(subscription|invoice_item|proration|adjustment)$", description="Line item type")


class Invoice(BaseModel):
    """An invoice for a customer."""
    invoice_id: str = Field(default="", description="Unique identifier, prefix in_")
    customer_id: str = Field(default="", description="FK to Customer")
    subscription_id: Optional[str] = Field(default=None, description="FK to Subscription, nullable")
    status: str = Field(default="draft", pattern=r"^(draft|open|paid|uncollectible|void)$", description="Invoice status")
    number: str = Field(default="", description="Auto-incrementing human-readable number")
    currency: str = Field(default="usd", description="ISO 4217")
    subtotal: int = Field(default=0, description="Total before discounts and taxes")
    total_discounts: int = Field(default=0, description="Total discount amount")
    total_taxes: int = Field(default=0, description="Total tax amount")
    total: int = Field(default=0, description="Grand total (subtotal - discounts + taxes)")
    amount_due: int = Field(default=0, description="Amount remaining to be paid")
    amount_paid: int = Field(default=0, description="Amount already paid")
    amount_remaining: int = Field(default=0, description="Amount still owed")
    collection_method: str = Field(default="charge_automatically", description="Collection method")
    billing_reason: str = Field(default="manual", pattern=r"^(subscription_cycle|subscription_create|subscription_update|manual)$", description="Why invoice was generated")
    period_start: int = Field(default=0, ge=0, description="Unix timestamp of billing period start")
    period_end: int = Field(default=0, ge=0, description="Unix timestamp of billing period end")
    auto_advance: bool = Field(default=True, description="Whether to auto-finalize and attempt payment")
    hosted_invoice_url: Optional[str] = Field(default=None, description="URL for customer payment page, nullable")
    invoice_pdf: Optional[str] = Field(default=None, description="PDF download URL, nullable")
    paid_at: Optional[int] = Field(default=None, description="Unix timestamp of payment, nullable")
    voided_at: Optional[int] = Field(default=None, description="Unix timestamp of void, nullable")
    created_at: str = Field(default="2024-01-01T00:00:00Z", description="ISO 8601 creation timestamp")
    metadata: Dict[str, str] = Field(default={}, description="Key-value pairs, max 50 keys")
    line_items: List[InvoiceLineItem] = Field(default=[], description="Line items on this invoice")

    @field_validator('metadata')
    @classmethod
    def validate_metadata_keys(cls, v):
        if len(v) > 50:
            raise ValueError('Metadata max 50 keys')
        return v


class UsageRecord(BaseModel):
    """A usage record for metered billing."""
    record_id: str = Field(default="", description="Unique identifier, prefix mbur_")
    subscription_item_id: str = Field(default="", description="FK to SubscriptionItem")
    quantity: int = Field(default=0, ge=0, description="Usage quantity, >=0")
    timestamp: int = Field(default=0, ge=0, description="Unix timestamp when usage occurred")
    action: str = Field(default="increment", pattern=r"^(increment|set)$", description="increment or set")
    created_at: str = Field(default="2024-01-01T00:00:00Z", description="ISO 8601 creation timestamp")


class DunningAttempt(BaseModel):
    """A dunning retry attempt for failed payment."""
    attempt_id: str = Field(default="", description="Unique identifier, prefix dun_")
    invoice_id: str = Field(default="", description="FK to Invoice")
    subscription_id: str = Field(default="", description="FK to Subscription")
    attempt_number: int = Field(default=1, ge=1, description="1-based retry attempt number")
    status: str = Field(default="pending", pattern=r"^(pending|succeeded|failed)$", description="Status of attempt")
    scheduled_at: int = Field(default=0, ge=0, description="Unix timestamp of scheduled retry")
    attempted_at: Optional[int] = Field(default=None, description="Unix timestamp of actual attempt, nullable")
    error_code: Optional[str] = Field(default=None, description="Reason for failure, nullable")
    created_at: str = Field(default="2024-01-01T00:00:00Z", description="ISO 8601 creation timestamp")


# --- Input models for tool parameters (concrete types for OpenAI schema) ---

class SubscriptionItemInput(BaseModel):
    """Input model for a subscription item when creating a subscription."""
    plan_id: str = Field(default="", description="Plan identifier")
    addon_id: Optional[str] = Field(default=None, description="Add-on identifier, nullable")
    quantity: int = Field(default=1, ge=0, description="Number of units")


class SubscriptionUpdateItemInput(BaseModel):
    """Input model for a subscription item when updating a subscription."""
    item_id: Optional[str] = Field(default=None, description="Existing item identifier to update")
    plan_id: Optional[str] = Field(default=None, description="Plan identifier for new items")
    addon_id: Optional[str] = Field(default=None, description="Add-on identifier, nullable")
    quantity: Optional[int] = Field(default=None, ge=0, description="Number of units")


class TierInput(BaseModel):
    """Input model for a tier in tiered pricing."""
    up_to: object = Field(default="inf", description="Upper bound for this tier, or 'inf' for the last tier")
    unit_amount: int = Field(default=0, ge=0, description="Per-unit price in this tier")
    flat_amount: int = Field(default=0, description="Fixed fee for this tier")


class SubscriptionManagementScenario(BaseModel):
    """Top-level scenario model holding the full subscription management state."""
    current_time: str = Field(default="2024-01-01T00:00:00Z", description="Current time as ISO-8601 string")
    products: Dict[str, Product] = Field(default={}, description="Products keyed by product_id")
    plans: Dict[str, Plan] = Field(default={}, description="Plans keyed by plan_id")
    addons: Dict[str, AddOn] = Field(default={}, description="Add-ons keyed by addon_id")
    customers: Dict[str, Customer] = Field(default={}, description="Customers keyed by customer_id")
    subscriptions: Dict[str, Subscription] = Field(default={}, description="Subscriptions keyed by subscription_id")
    subscription_items: Dict[str, SubscriptionItem] = Field(default={}, description="Subscription items keyed by item_id")
    coupons: Dict[str, Coupon] = Field(default={}, description="Coupons keyed by coupon_id")
    discounts: Dict[str, Discount] = Field(default={}, description="Discounts keyed by discount_id")
    invoices: Dict[str, Invoice] = Field(default={}, description="Invoices keyed by invoice_id")
    usage_records: Dict[str, UsageRecord] = Field(default={}, description="Usage records keyed by record_id")
    dunning_attempts: Dict[str, DunningAttempt] = Field(default={}, description="Dunning attempts keyed by attempt_id")
    plan_used_map: Dict[str, bool] = Field(default={}, description="Track if a plan has been used by any subscription")
    product_counter: int = Field(default=0, ge=0, description="Auto-increment counter for product IDs")
    plan_counter: int = Field(default=0, ge=0, description="Auto-increment counter for plan IDs")
    addon_counter: int = Field(default=0, ge=0, description="Auto-increment counter for add-on IDs")
    customer_counter: int = Field(default=0, ge=0, description="Auto-increment counter for customer IDs")
    subscription_counter: int = Field(default=0, ge=0, description="Auto-increment counter for subscription IDs")
    subscription_item_counter: int = Field(default=0, ge=0, description="Auto-increment counter for subscription item IDs")
    discount_counter: int = Field(default=0, ge=0, description="Auto-increment counter for discount IDs")
    invoice_counter: int = Field(default=0, ge=0, description="Auto-increment counter for invoice IDs")
    line_item_counter: int = Field(default=0, ge=0, description="Auto-increment counter for line item IDs")
    usage_record_counter: int = Field(default=0, ge=0, description="Auto-increment counter for usage record IDs")
    dunning_counter: int = Field(default=0, ge=0, description="Auto-increment counter for dunning attempt IDs")
    coupon_counter: int = Field(default=0, ge=0, description="Auto-increment counter for coupon IDs")
    invoice_number_counter: int = Field(default=1000, ge=1000, description="Auto-increment counter for invoice numbers")


SubscriptionManagementScenario.model_rebuild()

DATABASE_SCHEMA = [
    TierConfig, Product, Plan, AddOn, Customer, Subscription, SubscriptionItem,
    Coupon, Discount, DiscountAllocation, InvoiceLineItem, Invoice,
    UsageRecord, DunningAttempt, SubscriptionItemInput,
    SubscriptionUpdateItemInput, TierInput, SubscriptionManagementScenario
]


# ============================================================
# Environment Class
# ============================================================

class SubscriptionManagement:
    """A Stripe Billing-inspired subscription management platform."""

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = SubscriptionManagementScenario(**config)

    # ---------- Helper Methods ----------

    def _iso_to_unix(self, iso_str: str) -> int:
        try:
            return int(datetime.fromisoformat(iso_str.replace('Z', '+00:00')).timestamp())
        except Exception:
            return 1704067200

    def _unix_to_iso(self, ts: int) -> str:
        return datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    def _now(self) -> int:
        return self._iso_to_unix(self.config.current_time)

    def _seconds_in_interval(self, interval: str, interval_count: int) -> int:
        m = {'day': 86400, 'week': 604800, 'month': 2592000, 'year': 31536000}
        return m.get(interval, 86400) * interval_count

    def _next_id(self, prefix: str) -> str:
        if prefix == 'prod_': self.config.product_counter += 1; return f"prod_{self.config.product_counter:06d}"
        elif prefix == 'plan_': self.config.plan_counter += 1; return f"plan_{self.config.plan_counter:06d}"
        elif prefix == 'addon_': self.config.addon_counter += 1; return f"addon_{self.config.addon_counter:06d}"
        elif prefix == 'cus_': self.config.customer_counter += 1; return f"cus_{self.config.customer_counter:06d}"
        elif prefix == 'sub_': self.config.subscription_counter += 1; return f"sub_{self.config.subscription_counter:06d}"
        elif prefix == 'si_': self.config.subscription_item_counter += 1; return f"si_{self.config.subscription_item_counter:06d}"
        elif prefix == 'di_': self.config.discount_counter += 1; return f"di_{self.config.discount_counter:06d}"
        elif prefix == 'in_': self.config.invoice_counter += 1; return f"in_{self.config.invoice_counter:06d}"
        elif prefix == 'il_': self.config.line_item_counter += 1; return f"il_{self.config.line_item_counter:06d}"
        elif prefix == 'mbur_': self.config.usage_record_counter += 1; return f"mbur_{self.config.usage_record_counter:06d}"
        elif prefix == 'dun_': self.config.dunning_counter += 1; return f"dun_{self.config.dunning_counter:06d}"
        elif prefix == 'CPN_': self.config.coupon_counter += 1; return f"CPN_{self.config.coupon_counter:04d}"
        return ""

    def _next_invoice_number(self) -> str:
        n = self.config.invoice_number_counter; self.config.invoice_number_counter += 1
        return f"INV-{n:04d}"

    def _get_plan(self, plan_id: str) -> Plan:
        p = self.config.plans.get(plan_id)
        if not p: raise ValueError(f"Plan {plan_id} not found")
        return p

    def _get_customer(self, customer_id: str) -> Customer:
        c = self.config.customers.get(customer_id)
        if not c: raise ValueError(f"Customer {customer_id} not found")
        return c

    def _get_subscription(self, subscription_id: str) -> Subscription:
        s = self.config.subscriptions.get(subscription_id)
        if not s: raise ValueError(f"Subscription {subscription_id} not found")
        return s

    def _get_coupon(self, coupon_id: str) -> Coupon:
        c = self.config.coupons.get(coupon_id)
        if not c: raise ValueError(f"Coupon {coupon_id} not found")
        return c

    def _get_invoice(self, invoice_id: str) -> Invoice:
        inv = self.config.invoices.get(invoice_id)
        if not inv: raise ValueError(f"Invoice {invoice_id} not found")
        return inv

    def _get_subscription_item(self, item_id: str) -> SubscriptionItem:
        si = self.config.subscription_items.get(item_id)
        if not si: raise ValueError(f"Subscription item {item_id} not found")
        return si

    def _compute_item_amount(self, plan: Plan, quantity: int, addon: Optional[AddOn] = None, addon_qty: int = 1) -> int:
        total = 0
        if plan.billing_scheme == 'per_unit' and plan.unit_amount is not None:
            total += plan.unit_amount * quantity
        elif plan.billing_scheme == 'tiered' and plan.tiers:
            total += self._compute_tiered_amount(plan.tiers, plan.tiers_mode, quantity)
        if addon:
            if addon.billing_scheme == 'per_unit': total += addon.unit_amount * addon_qty
            elif addon.billing_scheme == 'tiered' and addon.tiers:
                total += self._compute_tiered_amount(addon.tiers, 'volume', addon_qty)
        return total

    def _compute_tiered_amount(self, tiers: List[TierConfig], mode: Optional[str], quantity: int) -> int:
        total = 0
        if mode == 'volume':
            for t in tiers:
                u = t.up_to
                if u == 'inf' or quantity <= u: total = t.unit_amount * quantity + t.flat_amount; break
        elif mode == 'graduated':
            r = quantity
            for t in tiers:
                u = t.up_to
                if u == 'inf': total += t.flat_amount + t.unit_amount * r; break
                else: q = min(r, u); total += t.flat_amount + t.unit_amount * q; r -= q
                if r <= 0: break
        return total

    def _get_effective_discount_ratio(self, sub_id: str) -> float:
        discounts = self._get_discounts_for_subscription(sub_id)
        if not discounts: return 0.0
        pct = 0.0
        for d in discounts:
            s = d.coupon_snapshot
            if s.get('percent_off') is not None: pct += s['percent_off']
        return min(pct, 100.0) / 100.0

    def _validate_coupon_for_subscription(self, coupon: Coupon, sub: Subscription, now: int) -> None:
        if not coupon.is_valid: raise ValueError(f"Coupon {coupon.coupon_id} is no longer valid")
        if coupon.redeem_by is not None and now > coupon.redeem_by: raise ValueError(f"Coupon {coupon.coupon_id} has expired")
        if coupon.max_redemptions is not None and coupon.times_redeemed >= coupon.max_redemptions: raise ValueError(f"Coupon {coupon.coupon_id} has reached max redemptions")
        if coupon.applies_to_products is not None:
            sub_items = [si for si in self.config.subscription_items.values() if si.subscription_id == sub.subscription_id]
            prod_ids = set()
            for si in sub_items: prod_ids.add(self._get_plan(si.plan_id).product_id)
            if not prod_ids.intersection(set(coupon.applies_to_products)): raise ValueError(f"Coupon {coupon.coupon_id} does not apply to any products in this subscription")
        if coupon.amount_off is not None and coupon.currency != sub.currency: raise ValueError(f"Coupon currency {coupon.currency} does not match subscription currency {sub.currency}")
        existing = [d for d in self.config.discounts.values() if d.subscription_id == sub.subscription_id and d.coupon_id == coupon.coupon_id]
        if existing: raise ValueError(f"Coupon {coupon.coupon_id} is already applied to subscription {sub.subscription_id}")

    def _get_discounts_for_subscription(self, sub_id: str) -> List[Discount]:
        now = self._now()
        return [d for d in self.config.discounts.values() if d.subscription_id == sub_id and (d.end_date is None or now < d.end_date)]

    def _compute_discount_amount(self, amount: int, snapshot: Dict[str, object]) -> int:
        pct = snapshot.get('percent_off')
        if pct is not None: return int(amount * pct / 100)
        ao = snapshot.get('amount_off')
        if ao is not None: return min(ao, amount)
        return 0

    def _apply_discounts_to_lines(self, lines: List[InvoiceLineItem], discounts: List[Discount]) -> int:
        total_discount = 0
        for line in lines:
            if line.is_discountable and line.amount > 0:
                ld = 0
                for d in discounts:
                    amt = self._compute_discount_amount(line.amount - ld, d.coupon_snapshot)
                    if amt > 0:
                        line.discount_amounts.append(DiscountAllocation(discount_id=d.discount_id, amount=amt))
                        ld += amt; total_discount += amt
        return total_discount

    def _compute_discounted_item_amount(self, plan: Plan, quantity: int, sub_id: str, addon: Optional[AddOn] = None, addon_qty: int = 1) -> int:
        raw = self._compute_item_amount(plan, quantity, addon, addon_qty)
        ratio = self._get_effective_discount_ratio(sub_id)
        if ratio > 0: raw = raw - int(raw * ratio)
        for d in self._get_discounts_for_subscription(sub_id):
            s = d.coupon_snapshot
            if s.get('amount_off') is not None: raw = max(0, raw - s['amount_off'])
        return raw

    def _create_invoice_lines_for_sub(self, sub: Subscription, period_start: int, period_end: int) -> List[InvoiceLineItem]:
        lines = []
        for si in [s for s in self.config.subscription_items.values() if s.subscription_id == sub.subscription_id]:
            plan = self._get_plan(si.plan_id)
            if plan.usage_type == 'metered': continue
            qty = si.quantity; addon = self.config.addons.get(si.addon_id) if si.addon_id else None
            amount = self._compute_item_amount(plan, qty, addon, qty)
            desc = plan.nickname or f"Plan {plan.plan_id}"
            if addon: desc += f" + {addon.name}"
            lines.append(InvoiceLineItem(line_item_id=self._next_id('il_'), invoice_id="", description=desc, amount=amount, currency=sub.currency, quantity=qty, unit_amount=amount // max(qty, 1) if qty > 0 else 0, period_start=period_start, period_end=period_end, is_proration=False, is_discountable=True, discount_amounts=[], plan_id=si.plan_id, subscription_item_id=si.item_id, type='subscription'))
        return lines

    def _create_proration_lines(self, sub: Subscription, old_items: List[SubscriptionItem], new_items: List[SubscriptionItem], now: int) -> List[InvoiceLineItem]:
        lines = []; ps, pe = sub.current_period_start, sub.current_period_end
        ts, rs = pe - ps, pe - now
        if ts <= 0 or rs <= 0: return lines
        for si in old_items:
            plan = self._get_plan(si.plan_id)
            if plan.usage_type == 'metered': continue
            addon = self.config.addons.get(si.addon_id) if si.addon_id else None
            amt = self._compute_discounted_item_amount(plan, si.quantity, sub.subscription_id, addon, si.quantity)
            credit = -int(amt * rs / ts)
            if credit != 0: lines.append(InvoiceLineItem(line_item_id=self._next_id('il_'), invoice_id="", description=f"Proration credit - {plan.nickname or plan.plan_id}", amount=credit, currency=sub.currency, quantity=1, unit_amount=credit, period_start=now, period_end=pe, is_proration=True, is_discountable=False, discount_amounts=[], plan_id=si.plan_id, subscription_item_id=si.item_id, type='proration'))
        for si in new_items:
            plan = self._get_plan(si.plan_id)
            if plan.usage_type == 'metered': continue
            addon = self.config.addons.get(si.addon_id) if si.addon_id else None
            amt = self._compute_discounted_item_amount(plan, si.quantity, sub.subscription_id, addon, si.quantity)
            charge = int(amt * rs / ts)
            if charge != 0: lines.append(InvoiceLineItem(line_item_id=self._next_id('il_'), invoice_id="", description=f"Proration - {plan.nickname or plan.plan_id}", amount=charge, currency=sub.currency, quantity=1, unit_amount=charge, period_start=now, period_end=pe, is_proration=True, is_discountable=False, discount_amounts=[], plan_id=si.plan_id, subscription_item_id=si.item_id, type='proration'))
        return lines

    def _usage_lines(self, sub: Subscription, ps: int, pe: int) -> List[InvoiceLineItem]:
        lines = []
        for si in [s for s in self.config.subscription_items.values() if s.subscription_id == sub.subscription_id]:
            plan = self._get_plan(si.plan_id)
            if plan.usage_type != 'metered': continue
            total = sum(ur.quantity for ur in self.config.usage_records.values() if ur.subscription_item_id == si.item_id and ps <= ur.timestamp <= pe)
            if total > 0:
                amt = self._compute_item_amount(plan, total)
                lines.append(InvoiceLineItem(line_item_id=self._next_id('il_'), invoice_id="", description=f"Usage - {plan.nickname or plan.plan_id} ({total} units)", amount=amt, currency=sub.currency, quantity=total, unit_amount=amt // total, period_start=ps, period_end=pe, is_proration=False, is_discountable=True, discount_amounts=[], plan_id=si.plan_id, subscription_item_id=si.item_id, type='subscription'))
        return lines

    def _handle_once_coupon_consumption(self, sub: Subscription, invoice: Invoice) -> None:
        for d in self._get_discounts_for_subscription(sub.subscription_id):
            if d.coupon_snapshot.get('duration') == 'once' and d.discount_id in self.config.discounts:
                del self.config.discounts[d.discount_id]

    def _generate_invoice(self, sub: Subscription, reason: str, line_items: Optional[List[InvoiceLineItem]] = None, ps: Optional[int] = None, pe: Optional[int] = None) -> Invoice:
        ps = ps or sub.current_period_start; pe = pe or sub.current_period_end
        inv_id = self._next_id('in_'); inv_num = self._next_invoice_number()
        if line_items is None: line_items = self._create_invoice_lines_for_sub(sub, ps, pe)
        line_items.extend(self._usage_lines(sub, ps, pe))
        for li in line_items: li.invoice_id = inv_id
        sub_total = sum(li.amount for li in line_items)
        discounts = self._get_discounts_for_subscription(sub.subscription_id)
        total_discounts = self._apply_discounts_to_lines(line_items, discounts); total = sub_total - total_discounts
        invoice = Invoice(invoice_id=inv_id, customer_id=sub.customer_id, subscription_id=sub.subscription_id, status='draft', number=inv_num, currency=sub.currency, subtotal=sub_total, total_discounts=total_discounts, total_taxes=0, total=total, amount_due=total, amount_paid=0, amount_remaining=total, collection_method=sub.collection_method, billing_reason=reason, period_start=ps, period_end=pe, auto_advance=True, line_items=line_items, created_at=self._unix_to_iso(self._now()))
        self.config.invoices[inv_id] = invoice; self._handle_once_coupon_consumption(sub, invoice); sub.latest_invoice_id = inv_id
        return invoice

    def _mark_plan_used(self, plan_id: str) -> None: self.config.plan_used_map[plan_id] = True

    def _process_dunning(self, invoice: Invoice, sub: Subscription) -> None:
        now = self._now()
        for i, d in enumerate([1, 3, 7, 14]):
            a = DunningAttempt(attempt_id=self._next_id('dun_'), invoice_id=invoice.invoice_id, subscription_id=sub.subscription_id, attempt_number=i + 1, status='pending', scheduled_at=now + d * 86400, created_at=self._unix_to_iso(now))
            self.config.dunning_attempts[a.attempt_id] = a

    def _execute_dunning(self, invoice: Invoice, sub: Subscription, now: int) -> None:
        attempts = sorted([a for a in self.config.dunning_attempts.values() if a.invoice_id == invoice.invoice_id and a.status == 'pending' and a.scheduled_at <= now], key=lambda x: x.attempt_number)
        for a in attempts:
            a.attempted_at = now
            if random.random() < 0.3:
                a.status = 'succeeded'; invoice.status = 'paid'; invoice.amount_paid = invoice.amount_due; invoice.amount_remaining = 0; invoice.paid_at = now
                sub.status = 'active'; self._get_customer(invoice.customer_id).delinquent = False; return
            else: a.status = 'failed'; a.error_code = 'card_declined'
        all_a = [a for a in self.config.dunning_attempts.values() if a.invoice_id == invoice.invoice_id]
        if len(all_a) >= 4 and all(a.status != 'pending' for a in all_a) and not any(a.status == 'succeeded' for a in all_a):
            if sub.collection_method == 'charge_automatically': sub.status = 'unpaid'
            else: sub.status = 'canceled'; sub.ended_at = now

    # ============================================================
    # Tools
    # ============================================================

    @tool
    def create_product(self, name: str, description: str = "", metadata: Optional[Dict[str, str]] = None) -> dict:
        """Creates a new product. Returns the Product object.

        Args:
            name: Display name for the product, max 200 characters.
            description: Description of the product, max 500 characters.
            metadata: Key-value pairs, max 20 keys.

        Returns:
            Dictionary with the created Product data.
        """
        if len(name) > 200: raise ValueError("Product name must be 200 characters or fewer")
        if len(description) > 500: raise ValueError("Product description must be 500 characters or fewer")
        if metadata is None: metadata = {}
        if len(metadata) > 20: raise ValueError("Metadata max 20 keys")
        pid = self._next_id('prod_'); now = self._now()
        p = Product(product_id=pid, name=name, description=description, is_active=True, metadata=metadata, created_at=self._unix_to_iso(now))
        self.config.products[pid] = p; return p.model_dump()

    @tool
    def list_products(self, is_active: Optional[bool] = None, limit: int = 20, starting_after: Optional[str] = None) -> dict:
        """Lists all products, optionally filtered by is_active.

        Args:
            is_active: Filter by active status.
            limit: Maximum number to return, 1-100.
            starting_after: Cursor for pagination.

        Returns:
            Dictionary with products list.
        """
        if limit < 1 or limit > 100: raise ValueError("limit must be between 1 and 100")
        ps = list(self.config.products.values())
        if is_active is not None: ps = [p for p in ps if p.is_active == is_active]
        ps.sort(key=lambda p: p.product_id)
        if starting_after:
            idx = None
            for i, p in enumerate(ps):
                if p.product_id == starting_after: idx = i + 1; break
            if idx is not None: ps = ps[idx:]
        ps = ps[:limit]
        return {"data": [p.model_dump() for p in ps], "has_more": len(ps) == limit}

    @tool
    def create_plan(self, product_id: str, nickname: str = "", currency: str = "usd", interval: str = "month", interval_count: int = 1, billing_scheme: str = "per_unit", unit_amount: Optional[int] = None, tiers: Optional[List[TierInput]] = None, tiers_mode: Optional[str] = None, usage_type: str = "licensed", trial_period_days: int = 0, metadata: Optional[Dict[str, str]] = None) -> dict:
        """Creates a pricing plan for a product. Validates pricing model consistency.

        Args:
            product_id: FK to the product.
            nickname: Internal description, max 100 chars.
            currency: ISO 4217 currency code, lowercase.
            interval: Billing frequency: day, week, month, year.
            interval_count: Number of intervals between billings, 1-365.
            billing_scheme: per_unit or tiered.
            unit_amount: Per-unit price in cents (required if per_unit).
            tiers: Tier boundaries, required if tiered.
            tiers_mode: volume or graduated, required if tiered.
            usage_type: licensed or metered.
            trial_period_days: Free trial days, 0-730.
            metadata: Key-value pairs, max 20 keys.

        Returns:
            Dictionary with the created Plan data.
        """
        if product_id not in self.config.products: raise ValueError(f"Product {product_id} not found")
        if not self.config.products[product_id].is_active: raise ValueError(f"Product {product_id} is not active")
        if len(nickname) > 100: raise ValueError("Nickname max 100 characters")
        if metadata is None: metadata = {}
        if len(metadata) > 20: raise ValueError("Metadata max 20 keys")
        parsed_tiers = None
        if tiers is not None:
            parsed_tiers = [TierConfig(up_to=t.up_to, unit_amount=t.unit_amount, flat_amount=t.flat_amount) for t in tiers]
            for i, t in enumerate(parsed_tiers):
                if t.up_to == 'inf' and i != len(parsed_tiers) - 1: raise ValueError("Only the last tier can have up_to='inf'")
                if i > 0:
                    prev = parsed_tiers[i - 1].up_to
                    if prev != 'inf' and t.up_to != 'inf' and prev >= t.up_to: raise ValueError("Tiers must have increasing up_to values")
                    if prev == 'inf': raise ValueError("Only the last tier can have up_to='inf'")
            if parsed_tiers[-1].up_to != 'inf': raise ValueError("Last tier must have up_to='inf'")
        pid = self._next_id('plan_'); now = self._now()
        pl = Plan(plan_id=pid, product_id=product_id, nickname=nickname, currency=currency, interval=interval, interval_count=interval_count, billing_scheme=billing_scheme, unit_amount=unit_amount, tiers=parsed_tiers, tiers_mode=tiers_mode, usage_type=usage_type, trial_period_days=trial_period_days, is_active=True, metadata=metadata, created_at=self._unix_to_iso(now))
        self.config.plans[pid] = pl; return pl.model_dump()

    @tool
    def update_plan(self, plan_id: str, is_active: Optional[bool] = None, nickname: Optional[str] = None, metadata: Optional[Dict[str, str]] = None) -> dict:
        """Updates mutable plan fields. Cannot change pricing fields after any subscription uses this plan.

        Args:
            plan_id: Unique identifier of the plan.
            is_active: Whether the plan can be used for new subscriptions.
            nickname: Internal description.
            metadata: Key-value pairs.

        Returns:
            Dictionary with the updated Plan data.
        """
        pl = self._get_plan(plan_id)
        if is_active is not None: pl.is_active = is_active
        if nickname is not None:
            if len(nickname) > 100: raise ValueError("Nickname max 100 characters")
            pl.nickname = nickname
        if metadata is not None:
            if len(metadata) > 20: raise ValueError("Metadata max 20 keys")
            pl.metadata = metadata
        return pl.model_dump()

    @tool
    def list_plans(self, product_id: Optional[str] = None, is_active: Optional[bool] = None, limit: int = 20) -> dict:
        """Lists plans, optionally filtered by product.

        Args:
            product_id: Filter by product.
            is_active: Filter by active status.
            limit: Maximum number to return, 1-100.

        Returns:
            Dictionary with plans list.
        """
        if limit < 1 or limit > 100: raise ValueError("limit must be between 1 and 100")
        ps = list(self.config.plans.values())
        if product_id: ps = [p for p in ps if p.product_id == product_id]
        if is_active is not None: ps = [p for p in ps if p.is_active == is_active]
        ps.sort(key=lambda p: p.plan_id); ps = ps[:limit]
        return {"data": [p.model_dump() for p in ps], "has_more": len(ps) == limit}

    @tool
    def create_addon(self, plan_id: str, name: str, unit_amount: int, currency: str = "usd", billing_scheme: str = "per_unit", tiers: Optional[List[TierInput]] = None, quantity_default: int = 1, quantity_min: int = 0, quantity_max: Optional[int] = None, metadata: Optional[Dict[str, str]] = None) -> dict:
        """Creates an add-on for a plan. Returns AddOn object.

        Args:
            plan_id: FK to the plan.
            name: Display name, max 200 chars.
            unit_amount: Price per unit in cents.
            currency: ISO 4217 currency code.
            billing_scheme: per_unit or tiered.
            tiers: Tiered pricing structure, for tiered schemes.
            quantity_default: Default quantity when added.
            quantity_min: Minimum quantity.
            quantity_max: Maximum quantity, nullable.
            metadata: Key-value pairs.

        Returns:
            Dictionary with the created AddOn data.
        """
        if plan_id not in self.config.plans: raise ValueError(f"Plan {plan_id} not found")
        if len(name) > 200: raise ValueError("Name max 200 characters")
        if metadata is None: metadata = {}
        if len(metadata) > 20: raise ValueError("Metadata max 20 keys")
        pt = [TierConfig(up_to=t.up_to, unit_amount=t.unit_amount, flat_amount=t.flat_amount) for t in tiers] if tiers else None
        aid = self._next_id('addon_'); now = self._now()
        a = AddOn(addon_id=aid, plan_id=plan_id, name=name, unit_amount=unit_amount, currency=currency, billing_scheme=billing_scheme, tiers=pt, quantity_default=quantity_default, quantity_min=quantity_min, quantity_max=quantity_max, is_active=True, created_at=self._unix_to_iso(now), metadata=metadata)
        self.config.addons[aid] = a; return a.model_dump()

    @tool
    def create_customer(self, name: str = "", email: str = "", phone: str = "", currency: str = "usd", metadata: Optional[Dict[str, str]] = None) -> dict:
        """Creates a new customer. Returns Customer object.

        Args:
            name: Full name or business name, max 256 chars.
            email: Email address, max 512 chars.
            phone: Phone number, max 20 chars.
            currency: Default currency, ISO 4217.
            metadata: Key-value pairs.

        Returns:
            Dictionary with the created Customer data.
        """
        if len(name) > 256: raise ValueError("Name max 256 characters")
        if len(email) > 512: raise ValueError("Email max 512 characters")
        if len(phone) > 20: raise ValueError("Phone max 20 characters")
        if metadata is None: metadata = {}
        if len(metadata) > 50: raise ValueError("Metadata max 50 keys")
        cid = self._next_id('cus_'); now = self._now()
        c = Customer(customer_id=cid, name=name, email=email, phone=phone, balance=0, currency=currency, delinquent=False, created_at=self._unix_to_iso(now), metadata=metadata)
        self.config.customers[cid] = c; return c.model_dump()

    @tool
    def update_customer(self, customer_id: str, name: Optional[str] = None, email: Optional[str] = None, phone: Optional[str] = None, metadata: Optional[Dict[str, str]] = None) -> dict:
        """Updates mutable customer fields. Returns Customer object.

        Args:
            customer_id: Unique identifier.
            name: New name.
            email: New email.
            phone: New phone.
            metadata: New metadata.

        Returns:
            Dictionary with the updated Customer data.
        """
        c = self._get_customer(customer_id)
        if name is not None:
            if len(name) > 256: raise ValueError("Name max 256 characters")
            c.name = name
        if email is not None:
            if len(email) > 512: raise ValueError("Email max 512 characters")
            c.email = email
        if phone is not None:
            if len(phone) > 20: raise ValueError("Phone max 20 characters")
            c.phone = phone
        if metadata is not None:
            if len(metadata) > 50: raise ValueError("Metadata max 50 keys")
            c.metadata = metadata
        return c.model_dump()

    @tool
    def retrieve_customer(self, customer_id: str) -> dict:
        """Returns a Customer object by ID.

        Args:
            customer_id: Unique identifier.

        Returns:
            Dictionary with the Customer data.
        """
        return self._get_customer(customer_id).model_dump()

    @tool
    def list_customers(self, limit: int = 10, starting_after: Optional[str] = None, email: Optional[str] = None) -> dict:
        """Lists customers with pagination and optional email filter.

        Args:
            limit: Maximum number to return, 1-100.
            starting_after: Cursor for pagination.
            email: Filter by exact email.

        Returns:
            Dictionary with customers list.
        """
        if limit < 1 or limit > 100: raise ValueError("limit must be between 1 and 100")
        cs = list(self.config.customers.values())
        if email: cs = [c for c in cs if c.email == email]
        cs.sort(key=lambda c: c.customer_id)
        if starting_after:
            idx = None
            for i, c in enumerate(cs):
                if c.customer_id == starting_after: idx = i + 1; break
            if idx is not None: cs = cs[idx:]
        cs = cs[:limit]
        return {"data": [c.model_dump() for c in cs], "has_more": len(cs) == limit}

    @tool
    def create_coupon(self, percent_off: Optional[float] = None, amount_off: Optional[int] = None, currency: Optional[str] = None, name: str = "", duration: str = "once", duration_in_months: Optional[int] = None, max_redemptions: Optional[int] = None, redeem_by: Optional[int] = None, applies_to_products: Optional[List[str]] = None) -> dict:
        """Creates a coupon with discount rules. Requires either percent_off or amount_off.

        Args:
            percent_off: Percentage discount, 0-100 exclusive.
            amount_off: Fixed discount in cents, min 1.
            currency: Required if amount_off, ISO 4217.
            name: Display name, max 40 chars.
            duration: once, forever, or repeating.
            duration_in_months: Required if repeating, 1-12.
            max_redemptions: Maximum times redeemable.
            redeem_by: Unix timestamp of expiry.
            applies_to_products: List of product_ids this coupon applies to.

        Returns:
            Dictionary with the created Coupon data.
        """
        if percent_off is None and amount_off is None: raise ValueError("Either percent_off or amount_off is required")
        if percent_off is not None and amount_off is not None: raise ValueError("Cannot set both percent_off and amount_off")
        if amount_off is not None and currency is None: raise ValueError("currency required if amount_off")
        if percent_off is not None and (percent_off <= 0 or percent_off >= 100): raise ValueError("percent_off must be strictly between 0 and 100")
        if amount_off is not None and amount_off < 1: raise ValueError("amount_off must be at least 1 cent")
        if duration == 'repeating' and duration_in_months is None: raise ValueError("duration_in_months required for repeating duration")
        if len(name) > 40: raise ValueError("Name max 40 characters")
        cid = self._next_id('CPN_'); now = self._now()
        c = Coupon(coupon_id=cid, name=name or cid, percent_off=percent_off, amount_off=amount_off, currency=currency, duration=duration, duration_in_months=duration_in_months, max_redemptions=max_redemptions, redeem_by=redeem_by, times_redeemed=0, applies_to_products=applies_to_products, is_valid=True, created_at=self._unix_to_iso(now))
        self.config.coupons[cid] = c; return c.model_dump()

    @tool
    def update_coupon(self, coupon_id: str, name: Optional[str] = None, max_redemptions: Optional[int] = None, redeem_by: Optional[int] = None, metadata: Optional[Dict[str, str]] = None) -> dict:
        """Updates mutable coupon fields. Returns Coupon object.

        Args:
            coupon_id: Unique identifier.
            name: New name.
            max_redemptions: New max redemptions.
            redeem_by: New expiry timestamp.
            metadata: New metadata.

        Returns:
            Dictionary with the updated Coupon data.
        """
        c = self._get_coupon(coupon_id)
        if name is not None:
            if len(name) > 40: raise ValueError("Name max 40 characters")
            c.name = name
        if max_redemptions is not None: c.max_redemptions = max_redemptions
        if redeem_by is not None: c.redeem_by = redeem_by
        return c.model_dump()

    @tool
    def list_coupons(self, is_valid: Optional[bool] = None, limit: int = 20) -> dict:
        """Lists coupons with optional validity filter.

        Args:
            is_valid: Filter by validity status.
            limit: Maximum number to return, 1-100.

        Returns:
            Dictionary with coupons list.
        """
        if limit < 1 or limit > 100: raise ValueError("limit must be between 1 and 100")
        cs = list(self.config.coupons.values())
        if is_valid is not None: cs = [c for c in cs if c.is_valid == is_valid]
        cs.sort(key=lambda c: c.coupon_id); cs = cs[:limit]
        return {"data": [c.model_dump() for c in cs], "has_more": len(cs) == limit}

    @tool
    def create_subscription(self, customer_id: str, items: List[SubscriptionItemInput], currency: str = "usd", collection_method: str = "charge_automatically", trial_period_days: int = 0, trial_end: Optional[int] = None, billing_cycle_anchor: Optional[int] = None, coupon_ids: Optional[List[str]] = None, metadata: Optional[Dict[str, str]] = None) -> dict:
        """Creates a subscription for a customer. Generates first invoice.

        Args:
            customer_id: FK to Customer.
            items: List of items, max 20.
            currency: Billing currency, ISO 4217.
            collection_method: charge_automatically or send_invoice.
            trial_period_days: Free trial days, 0-730.
            trial_end: Unix timestamp of trial end, overrides trial_period_days.
            billing_cycle_anchor: Unix timestamp of first billing period start.
            coupon_ids: List of coupon IDs to apply.
            metadata: Key-value pairs.

        Returns:
            Dictionary with the created Subscription data.
        """
        customer = self._get_customer(customer_id)
        if metadata is None: metadata = {}
        if len(metadata) > 20: raise ValueError("Metadata max 20 keys")
        if trial_period_days > 730: raise ValueError("Trial period cannot exceed 730 days")
        active_subs = [s for s in self.config.subscriptions.values() if s.customer_id == customer_id and s.status in ('active', 'trialing', 'past_due')]
        if len(active_subs) >= 500: raise ValueError("Customer has reached maximum of 500 active subscriptions")
        if not items or len(items) > 20: raise ValueError("Items must be between 1 and 20")
        now = self._now(); details = []
        for item in items:
            pid = item.plan_id; plan = self._get_plan(pid)
            if not plan.is_active: raise ValueError(f"Plan {pid} is not active")
            aid = item.addon_id
            if aid:
                a = self.config.addons.get(aid)
                if not a: raise ValueError(f"AddOn {aid} not found")
                if not a.is_active: raise ValueError(f"AddOn {aid} is not active")
                if a.plan_id != pid: raise ValueError(f"AddOn {aid} does not belong to plan {pid}")
            qty = item.quantity
            if qty < 0: raise ValueError("Quantity must be >= 0")
            if plan.usage_type == 'metered' and qty != 0: raise ValueError("Metered items must have quantity 0")
            details.append((plan, aid, qty))
        base_cur = details[0][0].currency
        for pl, _, _ in details:
            if pl.currency != base_cur: raise ValueError("All items must use the same currency")
        if currency != base_cur: raise ValueError(f"Subscription currency must match plan currency ({base_cur})")
        actual_te = trial_end
        if actual_te is None and trial_period_days > 0: actual_te = now + trial_period_days * 86400
        if billing_cycle_anchor is None: billing_cycle_anchor = actual_te if actual_te else now
        period_start = billing_cycle_anchor; period_end = period_start + self._seconds_in_interval(details[0][0].interval, details[0][0].interval_count)
        sid = self._next_id('sub_')
        sub = Subscription(subscription_id=sid, customer_id=customer_id, status='incomplete', currency=currency, collection_method=collection_method, billing_cycle_anchor=billing_cycle_anchor, current_period_start=period_start, current_period_end=period_end, trial_start=now if actual_te else None, trial_end=actual_te, cancel_at_period_end=False, canceled_at=None, ended_at=None, default_payment_method=None, latest_invoice_id=None, metadata=metadata, created_at=self._unix_to_iso(now))
        self.config.subscriptions[sid] = sub
        for pl, aid, qty in details:
            si = SubscriptionItem(item_id=self._next_id('si_'), subscription_id=sid, plan_id=pl.plan_id, addon_id=aid, quantity=qty, current_period_start=period_start, current_period_end=period_end, metadata={}, created_at=self._unix_to_iso(now))
            self.config.subscription_items[si.item_id] = si; self._mark_plan_used(pl.plan_id)
        if coupon_ids:
            for cid in coupon_ids:
                try: self.apply_coupon_to_subscription(subscription_id=sid, coupon_id=cid)
                except ValueError as e:
                    for s in [s for s in self.config.subscription_items.values() if s.subscription_id == sid]: del self.config.subscription_items[s.item_id]
                    del self.config.subscriptions[sid]; raise e
        if actual_te:
            sub.status = 'trialing'
            inv = self._generate_invoice(sub, 'subscription_create')
            inv.status = 'paid'; inv.amount_due = 0; inv.amount_paid = 0; inv.amount_remaining = 0; inv.subtotal = 0; inv.total = 0; inv.line_items = []; inv.paid_at = now
        else:
            inv = self._generate_invoice(sub, 'subscription_create'); sub.status = 'active'
            if collection_method == 'charge_automatically' and inv.total > 0:
                inv.status = 'open'
                if random.random() < 0.9: inv.status = 'paid'; inv.amount_paid = inv.total; inv.amount_remaining = 0; inv.paid_at = now
                else: sub.status = 'past_due'; customer.delinquent = True; self._process_dunning(inv, sub)
            elif inv.total == 0: inv.status = 'paid'; inv.paid_at = now
            else: inv.status = 'open'
        sub.latest_invoice_id = inv.invoice_id; return sub.model_dump()

    @tool
    def update_subscription(self, subscription_id: str, items: Optional[List[SubscriptionUpdateItemInput]] = None, coupon_ids: Optional[List[str]] = None, trial_end: Optional[str] = None, proration_behavior: str = "create_prorations", collection_method: Optional[str] = None, cancel_at_period_end: Optional[bool] = None, metadata: Optional[Dict[str, str]] = None) -> dict:
        """Changes subscription items, quantity, coupons, or settings. Triggers proration if items/quantity change.

        Args:
            subscription_id: Unique identifier.
            items: New list of items.
            coupon_ids: New list of coupon IDs (pass empty list to remove all).
            trial_end: Unix timestamp or 'now'.
            proration_behavior: create_prorations, always_invoice, none.
            collection_method: New collection method.
            cancel_at_period_end: Whether to cancel at period end.
            metadata: New metadata.

        Returns:
            Dictionary with the updated Subscription data.
        """
        sub = self._get_subscription(subscription_id)
        if sub.status in ('canceled', 'unpaid', 'incomplete_expired'): raise ValueError(f"Cannot update subscription in {sub.status} status")
        if metadata is not None:
            if len(metadata) > 20: raise ValueError("Metadata max 20 keys")
            sub.metadata = metadata
        if collection_method is not None: sub.collection_method = collection_method
        if cancel_at_period_end is not None: sub.cancel_at_period_end = cancel_at_period_end
        if trial_end is not None:
            if trial_end == 'now':
                n = self._now(); sub.trial_end = n
                if sub.status == 'trialing': sub.status = 'paused' if sub.default_payment_method is None else 'active'
            else:
                try: sub.trial_end = int(trial_end)
                except ValueError: raise ValueError("trial_end must be a unix timestamp or 'now'")
        if items is not None:
            if len(items) == 0: raise ValueError("Subscription must have at least one item")
            if len(items) > 20: raise ValueError("Max 20 items per subscription")
            now = self._now()
            existing = sorted([s for s in self.config.subscription_items.values() if s.subscription_id == subscription_id], key=lambda x: x.item_id)
            old = list(existing); new_objs = []
            for item_data in items:
                if item_data.item_id is not None:
                    esi = self._get_subscription_item(item_data.item_id)
                    nq = item_data.quantity if item_data.quantity is not None else esi.quantity
                    if nq < 0: raise ValueError("Quantity must be a non-negative integer")
                    esi.quantity = nq; new_objs.append(esi)
                else:
                    pid = item_data.plan_id
                    if not pid: raise ValueError("New items must have a plan_id")
                    pl = self._get_plan(pid)
                    if not pl.is_active: raise ValueError(f"Plan {pid} is not active")
                    aid = item_data.addon_id; qty = item_data.quantity if item_data.quantity is not None else 1
                    if qty < 0: raise ValueError("Quantity must be a non-negative integer")
                    if pl.currency != sub.currency: raise ValueError(f"Plan currency {pl.currency} doesn't match subscription currency {sub.currency}")
                    si = SubscriptionItem(item_id=self._next_id('si_'), subscription_id=subscription_id, plan_id=pid, addon_id=aid, quantity=qty, current_period_start=sub.current_period_start, current_period_end=sub.current_period_end, metadata={}, created_at=self._unix_to_iso(now))
                    self.config.subscription_items[si.item_id] = si; new_objs.append(si); self._mark_plan_used(pl.plan_id)
            to_remove = []
            for e in existing:
                if not any(im.item_id == e.item_id for im in items if im.item_id is not None): to_remove.append(e)
            new_count = sum(1 for im in items if im.item_id is None)
            if to_remove and len(existing) - len(to_remove) + new_count < 1: raise ValueError("Cannot remove the last item; cancel the subscription instead")
            for si in to_remove: del self.config.subscription_items[si.item_id]
            if proration_behavior != 'none' and sub.status not in ('canceled', 'unpaid', 'incomplete_expired', 'trialing'):
                plines = self._create_proration_lines(sub, old, new_objs, now)
                if plines:
                    inv = self._generate_invoice(sub, 'subscription_update', plines)
                    if sub.collection_method == 'charge_automatically':
                        inv.status = 'open'
                        if inv.total > 0:
                            if random.random() < 0.9: inv.status = 'paid'; inv.amount_paid = inv.total; inv.amount_remaining = 0; inv.paid_at = now
                            else: sub.status = 'past_due'
                        else: inv.status = 'paid'; inv.paid_at = now
        if coupon_ids is not None:
            for d in [d for d in self.config.discounts.values() if d.subscription_id == subscription_id]: del self.config.discounts[d.discount_id]
            for cid in coupon_ids: self.apply_coupon_to_subscription(subscription_id=subscription_id, coupon_id=cid)
        return sub.model_dump()

    @tool
    def cancel_subscription(self, subscription_id: str, cancel_at_period_end: bool = False, proration_behavior: str = "create_prorations", metadata: Optional[Dict[str, str]] = None) -> dict:
        """Cancels a subscription. Options: immediate or at period end.

        Args:
            subscription_id: Unique identifier.
            cancel_at_period_end: If false, cancels immediately.
            proration_behavior: Only for immediate cancellation.
            metadata: Additional metadata.

        Returns:
            Dictionary with the updated Subscription data.
        """
        sub = self._get_subscription(subscription_id); now = self._now()
        if metadata is not None: sub.metadata.update(metadata)
        if cancel_at_period_end: sub.cancel_at_period_end = True
        else:
            sub.status = 'canceled'; sub.canceled_at = now; sub.ended_at = now
            if proration_behavior != 'none' and sub.current_period_start < now < sub.current_period_end:
                ts = sub.current_period_end - sub.current_period_start; rs = sub.current_period_end - now
                if ts > 0 and rs > 0:
                    plines = []
                    for si in [s for s in self.config.subscription_items.values() if s.subscription_id == subscription_id]:
                        pl = self._get_plan(si.plan_id)
                        if pl.usage_type == 'metered': continue
                        a = self.config.addons.get(si.addon_id) if si.addon_id else None
                        amt = self._compute_discounted_item_amount(pl, si.quantity, subscription_id, a, si.quantity)
                        cr = -int(amt * rs / ts)
                        if cr != 0: plines.append(InvoiceLineItem(line_item_id=self._next_id('il_'), invoice_id="", description=f"Cancelation credit - {pl.nickname or pl.plan_id}", amount=cr, currency=sub.currency, quantity=1, unit_amount=cr, period_start=now, period_end=sub.current_period_end, is_proration=True, is_discountable=False, discount_amounts=[], plan_id=si.plan_id, subscription_item_id=si.item_id, type='proration'))
                    if plines:
                        inv = self._generate_invoice(sub, 'subscription_update', plines)
                        if inv.total < 0: inv.status = 'paid'; inv.paid_at = now
        return sub.model_dump()

    @tool
    def retrieve_subscription(self, subscription_id: str) -> dict:
        """Returns full Subscription object with items.

        Args:
            subscription_id: Unique identifier.

        Returns:
            Dictionary with the Subscription data.
        """
        sub = self._get_subscription(subscription_id)
        r = sub.model_dump()
        r['items'] = [s.model_dump() for s in self.config.subscription_items.values() if s.subscription_id == subscription_id]
        return r

    @tool
    def list_subscriptions(self, customer_id: Optional[str] = None, status: Optional[str] = None, plan_id: Optional[str] = None, limit: int = 20, starting_after: Optional[str] = None) -> dict:
        """Lists subscriptions with filters.

        Args:
            customer_id: Filter by customer.
            status: Filter by status.
            plan_id: Filter by plan.
            limit: Maximum number to return, 1-100.
            starting_after: Cursor for pagination.

        Returns:
            Dictionary with subscriptions list.
        """
        if limit < 1 or limit > 100: raise ValueError("limit must be between 1 and 100")
        subs = list(self.config.subscriptions.values())
        if customer_id: subs = [s for s in subs if s.customer_id == customer_id]
        if status: subs = [s for s in subs if s.status == status]
        if plan_id:
            sids = {si.subscription_id for si in self.config.subscription_items.values() if si.plan_id == plan_id}
            subs = [s for s in subs if s.subscription_id in sids]
        subs.sort(key=lambda s: s.subscription_id)
        if starting_after:
            idx = None
            for i, s in enumerate(subs):
                if s.subscription_id == starting_after: idx = i + 1; break
            if idx is not None: subs = subs[idx:]
        subs = subs[:limit]
        return {"data": [s.model_dump() for s in subs], "has_more": len(subs) == limit}

    @tool
    def add_subscription_item(self, subscription_id: str, plan_id: str, addon_id: Optional[str] = None, quantity: int = 1, proration_behavior: str = "create_prorations") -> dict:
        """Adds a new item (plan/add-on) to an existing subscription. Triggers proration.

        Args:
            subscription_id: Parent subscription.
            plan_id: Plan to add.
            addon_id: Add-on to add, optional.
            quantity: Number of units.
            proration_behavior: create_prorations, always_invoice, none.

        Returns:
            Dictionary with the updated Subscription data.
        """
        sub = self._get_subscription(subscription_id); pl = self._get_plan(plan_id)
        if not pl.is_active: raise ValueError(f"Plan {plan_id} is not active")
        if len([s for s in self.config.subscription_items.values() if s.subscription_id == subscription_id]) >= 20: raise ValueError("Subscription already has maximum 20 items")
        if pl.currency != sub.currency: raise ValueError(f"Plan currency {pl.currency} doesn't match subscription currency {sub.currency}")
        if addon_id:
            a = self.config.addons.get(addon_id)
            if not a: raise ValueError(f"AddOn {addon_id} not found")
            if not a.is_active: raise ValueError(f"AddOn {addon_id} is not active")
            if a.plan_id != plan_id: raise ValueError(f"AddOn {addon_id} does not belong to plan {plan_id}")
        if quantity < 0: raise ValueError("Quantity must be >= 0")
        if pl.usage_type == 'metered' and quantity != 0: raise ValueError("Metered items must have quantity 0")
        now = self._now()
        si = SubscriptionItem(item_id=self._next_id('si_'), subscription_id=subscription_id, plan_id=plan_id, addon_id=addon_id, quantity=quantity, current_period_start=sub.current_period_start, current_period_end=sub.current_period_end, metadata={}, created_at=self._unix_to_iso(now))
        self.config.subscription_items[si.item_id] = si; self._mark_plan_used(pl.plan_id)
        if proration_behavior != 'none' and sub.status not in ('canceled', 'unpaid', 'incomplete_expired') and sub.current_period_start < now < sub.current_period_end:
            ts = sub.current_period_end - sub.current_period_start; rs = sub.current_period_end - now
            if ts > 0 and rs > 0:
                ao = self.config.addons.get(addon_id) if addon_id else None
                amt = self._compute_discounted_item_amount(pl, quantity, subscription_id, ao, quantity)
                charge = int(amt * rs / ts)
                if charge > 0:
                    line = InvoiceLineItem(line_item_id=self._next_id('il_'), invoice_id="", description=f"Proration - {pl.nickname or pl.plan_id}", amount=charge, currency=sub.currency, quantity=1, unit_amount=charge, period_start=now, period_end=sub.current_period_end, is_proration=True, is_discountable=False, discount_amounts=[], plan_id=plan_id, subscription_item_id=si.item_id, type='proration')
                    inv = self._generate_invoice(sub, 'subscription_update', [line])
                    if sub.collection_method == 'charge_automatically':
                        inv.status = 'open'
                        if random.random() < 0.9: inv.status = 'paid'; inv.amount_paid = inv.total; inv.amount_remaining = 0; inv.paid_at = now
                        else: sub.status = 'past_due'
        return sub.model_dump()

    @tool
    def update_subscription_item(self, item_id: str, quantity: Optional[int] = None, proration_behavior: str = "create_prorations") -> dict:
        """Changes quantity or price on a subscription item. Triggers proration.

        Args:
            item_id: Subscription item to update.
            quantity: New quantity.
            proration_behavior: create_prorations, always_invoice, none.

        Returns:
            Dictionary with the updated Subscription data.
        """
        si = self._get_subscription_item(item_id); sub = self._get_subscription(si.subscription_id)
        if quantity is not None:
            if quantity < 0: raise ValueError("Quantity must be >= 0")
            pl = self._get_plan(si.plan_id)
            if pl.usage_type == 'metered' and quantity != 0: raise ValueError("Metered items must have quantity 0")
            old_qty = si.quantity; si.quantity = quantity
            if proration_behavior != 'none' and sub.status not in ('canceled', 'unpaid', 'incomplete_expired', 'trialing'):
                now = self._now()
                if sub.current_period_start < now < sub.current_period_end:
                    ts = sub.current_period_end - sub.current_period_start; rs = sub.current_period_end - now
                    if ts > 0:
                        pl = self._get_plan(si.plan_id); a = self.config.addons.get(si.addon_id) if si.addon_id else None
                        old_amt = self._compute_discounted_item_amount(pl, old_qty, sub.subscription_id, a, old_qty)
                        new_amt = self._compute_discounted_item_amount(pl, quantity, sub.subscription_id, a, quantity)
                        cr = -int(old_amt * rs / ts); ch = int(new_amt * rs / ts)
                        plines = []
                        if cr != 0: plines.append(InvoiceLineItem(line_item_id=self._next_id('il_'), invoice_id="", description=f"Proration credit - {pl.nickname or pl.plan_id}", amount=cr, currency=sub.currency, quantity=1, unit_amount=cr, period_start=now, period_end=sub.current_period_end, is_proration=True, is_discountable=False, discount_amounts=[], plan_id=si.plan_id, subscription_item_id=item_id, type='proration'))
                        if ch != 0: plines.append(InvoiceLineItem(line_item_id=self._next_id('il_'), invoice_id="", description=f"Proration - {pl.nickname or pl.plan_id}", amount=ch, currency=sub.currency, quantity=1, unit_amount=ch, period_start=now, period_end=sub.current_period_end, is_proration=True, is_discountable=False, discount_amounts=[], plan_id=si.plan_id, subscription_item_id=item_id, type='proration'))
                        if plines:
                            inv = self._generate_invoice(sub, 'subscription_update', plines)
                            if sub.collection_method == 'charge_automatically':
                                inv.status = 'open'
                                if inv.total > 0:
                                    if random.random() < 0.9: inv.status = 'paid'; inv.amount_paid = inv.total; inv.amount_remaining = 0; inv.paid_at = now
                                    else: sub.status = 'past_due'
                                else: inv.status = 'paid'; inv.paid_at = now
        return sub.model_dump()

    @tool
    def remove_subscription_item(self, item_id: str, proration_behavior: str = "create_prorations") -> dict:
        """Removes an item from a subscription. Triggers proration credit. Cannot remove the last item.

        Args:
            item_id: Subscription item to remove.
            proration_behavior: create_prorations, always_invoice, none.

        Returns:
            Dictionary with the updated Subscription data.
        """
        si = self._get_subscription_item(item_id); sub = self._get_subscription(si.subscription_id)
        items = [s for s in self.config.subscription_items.values() if s.subscription_id == sub.subscription_id]
        if len(items) <= 1: raise ValueError("Cannot remove the last item; cancel the subscription instead")
        now = self._now()
        if proration_behavior != 'none' and sub.status not in ('canceled', 'unpaid', 'incomplete_expired') and sub.current_period_start < now < sub.current_period_end:
            pl = self._get_plan(si.plan_id); ts = sub.current_period_end - sub.current_period_start; rs = sub.current_period_end - now
            if ts > 0:
                a = self.config.addons.get(si.addon_id) if si.addon_id else None
                amt = self._compute_discounted_item_amount(pl, si.quantity, sub.subscription_id, a, si.quantity)
                cr = -int(amt * rs / ts)
                if cr != 0:
                    line = InvoiceLineItem(line_item_id=self._next_id('il_'), invoice_id="", description=f"Proration credit - {pl.nickname or pl.plan_id}", amount=cr, currency=sub.currency, quantity=1, unit_amount=cr, period_start=now, period_end=sub.current_period_end, is_proration=True, is_discountable=False, discount_amounts=[], plan_id=si.plan_id, subscription_item_id=item_id, type='proration')
                    inv = self._generate_invoice(sub, 'subscription_update', [line])
                    if sub.collection_method == 'charge_automatically':
                        inv.status = 'open'
                        if inv.total > 0:
                            if random.random() < 0.9: inv.status = 'paid'; inv.amount_paid = inv.total; inv.amount_remaining = 0; inv.paid_at = now
                            else: sub.status = 'past_due'
                        else: inv.status = 'paid'; inv.paid_at = now
        del self.config.subscription_items[item_id]; return sub.model_dump()

    @tool
    def create_usage_record(self, subscription_item_id: str, quantity: int, timestamp: Optional[int] = None, action: str = "increment") -> dict:
        """Records usage for a metered subscription item. Returns UsageRecord.

        Args:
            subscription_item_id: Metered subscription item.
            quantity: Usage quantity, >=0.
            timestamp: Unix timestamp of usage (default now).
            action: increment or set.

        Returns:
            Dictionary with the created UsageRecord data.
        """
        si = self._get_subscription_item(subscription_item_id); sub = self._get_subscription(si.subscription_id); pl = self._get_plan(si.plan_id)
        if pl.usage_type != 'metered': raise ValueError(f"Plan {pl.plan_id} is not metered")
        if sub.status not in ('active', 'trialing'): raise ValueError(f"Subscription is in {sub.status} status, must be active or trialing")
        now = self._now(); ts = timestamp or now
        if ts < sub.current_period_start or ts > sub.current_period_end: raise ValueError("Usage timestamp must be within the current billing period")
        if quantity < 0: raise ValueError("Quantity must be >= 0")
        if action not in ('increment', 'set'): raise ValueError("Action must be 'increment' or 'set'")
        rid = self._next_id('mbur_')
        if action == 'set':
            for uid, ur in list(self.config.usage_records.items()):
                if ur.subscription_item_id == subscription_item_id: del self.config.usage_records[uid]
        ur = UsageRecord(record_id=rid, subscription_item_id=subscription_item_id, quantity=quantity, timestamp=ts, action=action, created_at=self._unix_to_iso(now))
        self.config.usage_records[rid] = ur; return ur.model_dump()

    @tool
    def get_usage_summary(self, subscription_item_id: str) -> dict:
        """Returns total usage for a metered subscription item in the current period.

        Args:
            subscription_item_id: Metered subscription item.

        Returns:
            Dictionary with total usage and item details.
        """
        si = self._get_subscription_item(subscription_item_id); sub = self._get_subscription(si.subscription_id)
        t = sum(ur.quantity for ur in self.config.usage_records.values() if ur.subscription_item_id == subscription_item_id and sub.current_period_start <= ur.timestamp <= sub.current_period_end)
        return {"subscription_item_id": subscription_item_id, "total_usage": t}

    @tool
    def preview_invoice(self, customer_id: str, subscription_id: str, items: Optional[List[Dict[str, str]]] = None, coupon_ids: Optional[List[str]] = None, proration_date: Optional[int] = None) -> dict:
        """Previews the upcoming invoice, optionally simulating subscription changes.

        Args:
            customer_id: Customer to preview for.
            subscription_id: Subscription to preview.
            items: Simulated item changes, same structure as update_subscription.
            coupon_ids: Simulated coupon changes.
            proration_date: Unix timestamp for proration calculation.

        Returns:
            Dictionary with the preview Invoice data.
        """
        sub = self._get_subscription(subscription_id); now = proration_date or self._now()
        lines = self._create_invoice_lines_for_sub(sub, sub.current_period_start, sub.current_period_end)
        lines.extend(self._usage_lines(sub, sub.current_period_start, sub.current_period_end))
        st = sum(li.amount for li in lines); ds = self._get_discounts_for_subscription(sub.subscription_id); td = self._apply_discounts_to_lines(lines, ds)
        return {"invoice_id": f"upcoming_in_{self.config.invoice_counter}", "customer_id": customer_id, "subscription_id": subscription_id, "status": "draft", "number": "upcoming", "currency": sub.currency, "subtotal": st, "total_discounts": td, "total_taxes": 0, "total": st - td, "amount_due": st - td, "amount_paid": 0, "amount_remaining": st - td, "collection_method": sub.collection_method, "billing_reason": "subscription_cycle", "period_start": sub.current_period_start, "period_end": sub.current_period_end, "line_items": [li.model_dump() for li in lines], "created_at": self._unix_to_iso(now)}

    @tool
    def finalize_invoice(self, invoice_id: str) -> dict:
        """Finalizes a draft invoice, transitioning it to open. Triggers payment attempt if auto_advance=true.

        Args:
            invoice_id: Invoice to finalize.

        Returns:
            Dictionary with the updated Invoice data.
        """
        inv = self._get_invoice(invoice_id)
        if inv.status != 'draft': raise ValueError(f"Invoice is in {inv.status} status, must be draft")
        inv.status = 'open'
        if inv.auto_advance and inv.collection_method == 'charge_automatically' and inv.amount_due > 0:
            sub = self._get_subscription(inv.subscription_id) if inv.subscription_id else None
            if random.random() < 0.9:
                inv.status = 'paid'; inv.amount_paid = inv.amount_due; inv.amount_remaining = 0; inv.paid_at = self._now()
                if sub: sub.status = 'active'; self._get_customer(inv.customer_id).delinquent = False
            else:
                if sub: self._get_customer(inv.customer_id).delinquent = True; sub.status = 'past_due'; self._process_dunning(inv, sub)
        return inv.model_dump()

    @tool
    def pay_invoice(self, invoice_id: str, payment_method: Optional[str] = None) -> dict:
        """Attempts to pay an open invoice. Simulates payment with 90% success rate.

        Args:
            invoice_id: Invoice to pay.
            payment_method: Payment method identifier (defaults to customer's default).

        Returns:
            Dictionary with the updated Invoice data.
        """
        inv = self._get_invoice(invoice_id)
        if inv.status != 'open': raise ValueError(f"Invoice is in {inv.status} status, must be open")
        if inv.amount_due <= 0: raise ValueError("Invoice amount due is zero or negative")
        sub = self._get_subscription(inv.subscription_id) if inv.subscription_id else None
        if sub and sub.status in ('canceled', 'unpaid', 'incomplete_expired'): raise ValueError(f"Subscription is in {sub.status} status, cannot pay invoice")
        now = self._now()
        if random.random() < 0.9:
            inv.status = 'paid'; inv.amount_paid = inv.amount_due; inv.amount_remaining = 0; inv.paid_at = now
            if sub and sub.status == 'past_due':
                sub.status = 'active'
                customer = self._get_customer(inv.customer_id)
                customer.delinquent = False
        return inv.model_dump()

    @tool
    def void_invoice(self, invoice_id: str) -> dict:
        """Voids an open invoice (marks as uncollectible without payment).

        Args:
            invoice_id: Invoice to void.

        Returns:
            Dictionary with the updated Invoice data.
        """
        inv = self._get_invoice(invoice_id)
        if inv.status != 'open': raise ValueError(f"Invoice is in {inv.status} status, must be open")
        inv.status = 'uncollectible'; inv.voided_at = self._now(); return inv.model_dump()

    @tool
    def retrieve_invoice(self, invoice_id: str) -> dict:
        """Returns full Invoice object with line items.

        Args:
            invoice_id: Invoice identifier.

        Returns:
            Dictionary with the Invoice data.
        """
        inv = self._get_invoice(invoice_id)
        r = inv.model_dump(); r['line_items'] = [li.model_dump() for li in inv.line_items]; return r

    @tool
    def list_invoices(self, customer_id: Optional[str] = None, subscription_id: Optional[str] = None, status: Optional[str] = None, date_from: Optional[str] = None, date_to: Optional[str] = None, limit: int = 20, starting_after: Optional[str] = None) -> dict:
        """Lists invoices with filters.

        Args:
            customer_id: Filter by customer.
            subscription_id: Filter by subscription.
            status: Filter by status.
            date_from: Start date (ISO 8601) for invoice creation.
            date_to: End date (ISO 8601) for invoice creation.
            limit: Maximum number to return, 1-100.
            starting_after: Cursor for pagination.

        Returns:
            Dictionary with invoices list.
        """
        if limit < 1 or limit > 100: raise ValueError("limit must be between 1 and 100")
        invs = list(self.config.invoices.values())
        if customer_id: invs = [i for i in invs if i.customer_id == customer_id]
        if subscription_id: invs = [i for i in invs if i.subscription_id == subscription_id]
        if status: invs = [i for i in invs if i.status == status]
        if date_from: invs = [i for i in invs if i.created_at >= date_from]
        if date_to: invs = [i for i in invs if i.created_at <= date_to]
        invs.sort(key=lambda i: i.invoice_id)
        if starting_after:
            idx = None
            for i, inv in enumerate(invs):
                if inv.invoice_id == starting_after: idx = i + 1; break
            if idx is not None: invs = invs[idx:]
        invs = invs[:limit]
        return {"data": [i.model_dump() for i in invs], "has_more": len(invs) == limit}

    @tool
    def apply_coupon_to_subscription(self, subscription_id: str, coupon_id: str) -> dict:
        """Applies a coupon to a subscription. Does not trigger proration by itself. Returns Discount object.

        Args:
            subscription_id: Subscription to apply.
            coupon_id: Coupon to apply.

        Returns:
            Dictionary with the created Discount data.
        """
        sub = self._get_subscription(subscription_id); coupon = self._get_coupon(coupon_id); now = self._now()
        self._validate_coupon_for_subscription(coupon, sub, now)
        coupon.times_redeemed += 1
        if coupon.max_redemptions is not None and coupon.times_redeemed >= coupon.max_redemptions: coupon.is_valid = False
        did = self._next_id('di_'); ed = None
        if coupon.duration == 'repeating' and coupon.duration_in_months: ed = now + coupon.duration_in_months * 2592000
        snap = {'coupon_id': coupon.coupon_id, 'percent_off': coupon.percent_off, 'amount_off': coupon.amount_off, 'currency': coupon.currency, 'duration': coupon.duration, 'duration_in_months': coupon.duration_in_months, 'applies_to_products': coupon.applies_to_products}
        d = Discount(discount_id=did, coupon_id=coupon_id, customer_id=sub.customer_id, subscription_id=subscription_id, start_date=now, end_date=ed, coupon_snapshot=snap)
        self.config.discounts[did] = d; return d.model_dump()

    @tool
    def remove_coupon_from_subscription(self, subscription_id: str, discount_id: str) -> dict:
        """Removes a discount from a subscription.

        Args:
            subscription_id: Subscription.
            discount_id: Discount to remove.

        Returns:
            Dictionary with success status.
        """
        d = self.config.discounts.get(discount_id)
        if not d: raise ValueError(f"Discount {discount_id} not found")
        if d.subscription_id != subscription_id: raise ValueError(f"Discount {discount_id} does not belong to subscription {subscription_id}")
        del self.config.discounts[discount_id]; return {"success": True, "discount_id": discount_id}

    @tool
    def get_dunning_attempts(self, invoice_id: str) -> dict:
        """Returns the dunning retry history for an invoice.

        Args:
            invoice_id: Invoice.

        Returns:
            Dictionary with dunning attempts list.
        """
        return {"data": sorted([a.model_dump() for a in self.config.dunning_attempts.values() if a.invoice_id == invoice_id], key=lambda a: a['attempt_number'])}

    @tool
    def retry_invoice(self, invoice_id: str) -> dict:
        """Manually triggers a retry attempt for a past_due invoice.

        Args:
            invoice_id: Past_due invoice.

        Returns:
            Dictionary with the updated Invoice data.
        """
        inv = self._get_invoice(invoice_id)
        if inv.status != 'open': raise ValueError(f"Invoice is in {inv.status} status, must be open")
        now = self._now(); sub = self._get_subscription(inv.subscription_id) if inv.subscription_id else None
        a = DunningAttempt(attempt_id=self._next_id('dun_'), invoice_id=invoice_id, subscription_id=inv.subscription_id or "", attempt_number=1, status='pending', scheduled_at=now, attempted_at=now, created_at=self._unix_to_iso(now))
        if random.random() < 0.9:
            a.status = 'succeeded'; inv.status = 'paid'; inv.amount_paid = inv.amount_due; inv.amount_remaining = 0; inv.paid_at = now
            if sub: sub.status = 'active'; self._get_customer(inv.customer_id).delinquent = False
        else: a.status = 'failed'; a.error_code = 'card_declined'
        self.config.dunning_attempts[a.attempt_id] = a; return inv.model_dump()

    @tool
    def advance_time(self, subscription_id: Optional[str] = None, days: int = 1, process_events: bool = True) -> dict:
        """Simulates time passing, triggering billing cycle events.

        Args:
            subscription_id: Specific subscription to advance (optional).
            days: Number of days to advance, 1-365.
            process_events: Whether to generate invoices and process dunning.

        Returns:
            Dictionary with results of time advancement.
        """
        if days < 1 or days > 365: raise ValueError("days must be between 1 and 365")
        now = self._now(); new_time = now + days * 86400
        self.config.current_time = self._unix_to_iso(new_time); results = []
        if process_events:
            subs = [self._get_subscription(subscription_id)] if subscription_id else list(self.config.subscriptions.values())
            for sub in subs:
                if sub.status in ('canceled', 'unpaid', 'incomplete_expired'): continue
                if sub.trial_end and now < sub.trial_end <= new_time and sub.status == 'trialing':
                    sub.status = 'paused' if sub.default_payment_method is None else 'active'
                    results.append({"subscription_id": sub.subscription_id, "event": "trial_ended", "status": sub.status})
                if sub.current_period_end <= new_time and sub.status in ('active', 'trialing', 'past_due', 'paused'):
                    sub.current_period_start = sub.current_period_end
                    items = [s for s in self.config.subscription_items.values() if s.subscription_id == sub.subscription_id]
                    if items:
                        pl = self._get_plan(items[0].plan_id); iv = self._seconds_in_interval(pl.interval, pl.interval_count)
                        sub.current_period_end = sub.current_period_start + iv
                        for si in items: si.current_period_start = sub.current_period_start; si.current_period_end = sub.current_period_end
                        if sub.cancel_at_period_end: sub.status = 'canceled'; sub.ended_at = new_time; results.append({"subscription_id": sub.subscription_id, "event": "canceled"})
                        elif sub.status != 'paused':
                            inv = self._generate_invoice(sub, 'subscription_cycle')
                            if sub.collection_method == 'charge_automatically' and inv.total > 0:
                                inv.status = 'open'
                                if random.random() < 0.9: inv.status = 'paid'; inv.amount_paid = inv.total; inv.amount_remaining = 0; inv.paid_at = new_time
                                else: sub.status = 'past_due'; self._get_customer(sub.customer_id).delinquent = True; self._process_dunning(inv, sub)
                            elif inv.total == 0: inv.status = 'paid'; inv.paid_at = new_time
                            results.append({"subscription_id": sub.subscription_id, "event": "billing_cycle", "invoice_id": inv.invoice_id})
                if sub.status == 'past_due':
                    for inv in self.config.invoices.values():
                        if inv.subscription_id == sub.subscription_id and inv.status == 'open': self._execute_dunning(inv, sub, new_time); break
        return {"advanced_days": days, "new_time": self.config.current_time, "events": results}


TOOL_CLASS = SubscriptionManagement
