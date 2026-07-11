from pydantic import BaseModel, Field
from typing import Dict, List, Optional, Any
from src.utils.decorator import tool
import random
import re
from datetime import datetime, timezone

# ---------------------------------------------------------------------------
# Database Schema – Pydantic v2 models
# ---------------------------------------------------------------------------

class Product(BaseModel):
    product_id: str = Field(..., description="Unique identifier (prefix prod_)")
    name: str = Field(..., max_length=200, description="Display name")
    description: Optional[str] = Field(default=None, max_length=500, description="Free-text description")
    is_active: bool = Field(default=True, description="Whether product can be used for new plans")
    metadata: Dict[str, str] = Field(default={}, description="Key-value store, max 20 keys")
    created_at: str = Field(..., description="ISO 8601 creation timestamp")


class Plan(BaseModel):
    plan_id: str = Field(..., description="Unique identifier (prefix plan_)")
    product_id: str = Field(..., description="FK to Product")
    nickname: Optional[str] = Field(default=None, max_length=100, description="Internal description")
    currency: str = Field(default="usd", description="ISO 4217 currency code, lowercase")
    interval: str = Field(..., description="Billing frequency: day/week/month/year")
    interval_count: int = Field(default=1, ge=1, le=365, description="Number of intervals between billings")
    billing_scheme: str = Field(default="per_unit", description="per_unit or tiered")
    unit_amount: Optional[int] = Field(default=None, ge=0, description="Per-unit price in cents (if per_unit)")
    tiers: Optional[List[Dict[str, Any]]] = Field(default=None, description="Tier boundaries")
    tiers_mode: Optional[str] = Field(default=None, description="volume or graduated")
    usage_type: str = Field(default="licensed", description="licensed or metered")
    trial_period_days: int = Field(default=0, ge=0, le=730, description="Free trial days")
    is_active: bool = Field(default=True, description="Whether plan can be used for new subscriptions")
    metadata: Dict[str, str] = Field(default={}, description="Key-value store, max 20 keys")
    created_at: str = Field(..., description="ISO 8601 creation timestamp")


class AddOn(BaseModel):
    addon_id: str = Field(..., description="Unique identifier (prefix addon_)")
    plan_id: str = Field(..., description="FK to Plan")
    name: str = Field(..., max_length=200, description="Display name")
    unit_amount: int = Field(..., ge=0, description="Price per unit in cents")
    currency: str = Field(..., description="ISO 4217 currency")
    billing_scheme: str = Field(default="per_unit", description="per_unit or tiered")
    tiers: Optional[List[Dict[str, Any]]] = Field(default=None, description="Tier boundaries if tiered")
    quantity_default: int = Field(default=1, ge=0, description="Default quantity")
    quantity_min: int = Field(default=0, ge=0, description="Minimum quantity")
    quantity_max: Optional[int] = Field(default=None, ge=0, description="Maximum quantity")
    is_active: bool = Field(default=True, description="Whether add-on is available")
    created_at: str = Field(..., description="ISO 8601 creation timestamp")


class Customer(BaseModel):
    customer_id: str = Field(..., description="Unique identifier (prefix cus_)")
    name: str = Field(..., max_length=256, description="Full name or business name")
    email: str = Field(..., max_length=512, description="Email address")
    phone: Optional[str] = Field(default=None, max_length=20, description="Phone number")
    balance: int = Field(default=0, description="Credit balance in cents (positive = credit)")
    currency: str = Field(default="usd", description="Default currency")
    delinquent: bool = Field(default=False, description="Whether customer has unpaid invoice")
    created_at: str = Field(..., description="ISO 8601 creation timestamp")
    metadata: Dict[str, str] = Field(default={}, description="Key-value store, max 50 keys")


class SubscriptionItem(BaseModel):
    item_id: str = Field(..., description="Unique identifier (prefix si_)")
    subscription_id: str = Field(..., description="FK to Subscription")
    plan_id: str = Field(..., description="FK to Plan")
    addon_id: Optional[str] = Field(default=None, description="FK to AddOn")
    quantity: int = Field(default=1, ge=0, description="Number of units")
    current_period_start: int = Field(..., description="Unix timestamp of billing period start")
    current_period_end: int = Field(..., description="Unix timestamp of billing period end")
    metadata: Dict[str, str] = Field(default={}, description="Key-value store, max 20 keys")
    created_at: str = Field(..., description="ISO 8601 creation timestamp")


class Subscription(BaseModel):
    subscription_id: str = Field(..., description="Unique identifier (prefix sub_)")
    customer_id: str = Field(..., description="FK to Customer")
    status: str = Field(..., description="Lifecycle status")
    currency: str = Field(default="usd", description="Billing currency")
    collection_method: str = Field(default="charge_automatically", description="charge_automatically or send_invoice")
    billing_cycle_anchor: int = Field(..., description="Unix timestamp of first billing period start")
    current_period_start: int = Field(..., description="Unix timestamp of current billing period start")
    current_period_end: int = Field(..., description="Unix timestamp of current billing period end")
    trial_start: Optional[int] = Field(default=None, description="Unix timestamp when trial started")
    trial_end: Optional[int] = Field(default=None, description="Unix timestamp when trial ends")
    cancel_at_period_end: bool = Field(default=False, description="Whether to cancel at period end")
    canceled_at: Optional[int] = Field(default=None, description="Unix timestamp of cancellation")
    ended_at: Optional[int] = Field(default=None, description="Unix timestamp of termination")
    default_payment_method: Optional[str] = Field(default=None, description="Default payment method")
    latest_invoice_id: Optional[str] = Field(default=None, description="FK to most recent Invoice")
    metadata: Dict[str, str] = Field(default={}, description="Key-value store, max 20 keys")
    created_at: str = Field(..., description="ISO 8601 creation timestamp")


class Coupon(BaseModel):
    coupon_id: str = Field(..., description="Unique readable code")
    name: Optional[str] = Field(default=None, max_length=40, description="Display name")
    percent_off: Optional[float] = Field(default=None, description="Percentage discount (0-100 exclusive)")
    amount_off: Optional[int] = Field(default=None, ge=0, description="Fixed discount in cents")
    currency: Optional[str] = Field(default=None, description="Currency for amount_off")
    duration: str = Field(default="once", description="once, forever, or repeating")
    duration_in_months: Optional[int] = Field(default=None, ge=1, le=12, description="Months if repeating")
    max_redemptions: Optional[int] = Field(default=None, ge=0, description="Maximum redemptions")
    redeem_by: Optional[int] = Field(default=None, description="Unix timestamp expiry")
    times_redeemed: int = Field(default=0, ge=0, description="Auto-tracked use count")
    applies_to_products: Optional[List[str]] = Field(default=None, description="Product IDs this applies to")
    is_valid: bool = Field(default=True, description="Whether coupon is still valid")
    created_at: str = Field(..., description="ISO 8601 creation timestamp")


class Discount(BaseModel):
    discount_id: str = Field(..., description="Unique identifier (prefix di_)")
    coupon_id: str = Field(..., description="FK to Coupon")
    customer_id: Optional[str] = Field(default=None, description="FK to Customer")
    subscription_id: Optional[str] = Field(default=None, description="FK to Subscription")
    start_date: int = Field(..., description="Unix timestamp when discount started")
    end_date: Optional[int] = Field(default=None, description="Unix timestamp when discount ends")
    coupon_snapshot: Dict[str, Any] = Field(..., description="Copy of coupon attributes at application")


class InvoiceLineItem(BaseModel):
    line_item_id: str = Field(..., description="Unique identifier (prefix il_)")
    invoice_id: str = Field(..., description="FK to Invoice")
    description: str = Field(..., max_length=500, description="What this line is for")
    amount: int = Field(default=0, description="Line amount in cents (can be negative)")
    currency: str = Field(default="usd", description="ISO 4217 currency")
    quantity: int = Field(default=1, ge=0, description="Unit count")
    unit_amount: int = Field(default=0, description="Per-unit price in cents")
    period_start: int = Field(..., description="Unix timestamp of service period start")
    period_end: int = Field(..., description="Unix timestamp of service period end")
    is_proration: bool = Field(default=False, description="Whether this line is a proration")
    is_discountable: bool = Field(default=True, description="Whether discounts can apply")
    discount_amounts: List[Dict[str, Any]] = Field(default=[], description="Discount allocations")
    plan_id: Optional[str] = Field(default=None, description="FK to Plan")
    subscription_item_id: Optional[str] = Field(default=None, description="FK to SubscriptionItem")
    type: str = Field(default="subscription", description="subscription, invoice_item, proration, adjustment")


class Invoice(BaseModel):
    invoice_id: str = Field(..., description="Unique identifier (prefix in_)")
    customer_id: str = Field(..., description="FK to Customer")
    subscription_id: Optional[str] = Field(default=None, description="FK to Subscription")
    status: str = Field(default="draft", description="draft, open, paid, uncollectible, void")
    number: str = Field(..., description="Auto-incrementing invoice number")
    currency: str = Field(default="usd", description="ISO 4217 currency")
    subtotal: int = Field(default=0, description="Total before discounts and taxes")
    total_discounts: int = Field(default=0, description="Total discount amount")
    total_taxes: int = Field(default=0, description="Total tax amount")
    total: int = Field(default=0, description="Grand total")
    amount_due: int = Field(default=0, description="Amount remaining to be paid")
    amount_paid: int = Field(default=0, description="Amount already paid")
    amount_remaining: int = Field(default=0, description="Amount still owed")
    collection_method: str = Field(default="charge_automatically", description="How payment is handled")
    billing_reason: str = Field(..., description="Why this invoice was generated")
    period_start: int = Field(..., description="Unix timestamp of billing period start")
    period_end: int = Field(..., description="Unix timestamp of billing period end")
    auto_advance: bool = Field(default=True, description="Whether to auto-finalize and attempt payment")
    hosted_invoice_url: Optional[str] = Field(default=None, description="URL for customer payment page")
    invoice_pdf: Optional[str] = Field(default=None, description="PDF download URL")
    paid_at: Optional[int] = Field(default=None, description="Unix timestamp when paid")
    voided_at: Optional[int] = Field(default=None, description="Unix timestamp when voided")
    created_at: str = Field(..., description="ISO 8601 creation timestamp")
    metadata: Dict[str, str] = Field(default={}, description="Key-value store, max 50 keys")


class UsageRecord(BaseModel):
    record_id: str = Field(..., description="Unique identifier (prefix mbur_)")
    subscription_item_id: str = Field(..., description="FK to SubscriptionItem (must be metered)")
    quantity: int = Field(..., ge=0, description="Usage quantity")
    timestamp: int = Field(..., description="Unix timestamp when usage occurred")
    action: str = Field(default="increment", description="increment or set")
    created_at: str = Field(..., description="ISO 8601 creation timestamp")


class DunningAttempt(BaseModel):
    attempt_id: str = Field(..., description="Unique identifier (prefix dun_)")
    invoice_id: str = Field(..., description="FK to Invoice")
    subscription_id: str = Field(..., description="FK to Subscription")
    attempt_number: int = Field(..., ge=1, description="1-based retry number")
    status: str = Field(default="pending", description="pending, succeeded, or failed")
    scheduled_at: int = Field(..., description="Unix timestamp when scheduled")
    attempted_at: Optional[int] = Field(default=None, description="Unix timestamp when attempted")
    error_code: Optional[str] = Field(default=None, description="Failure reason")
    created_at: str = Field(..., description="ISO 8601 creation timestamp")


# ---------------------------------------------------------------------------
# Main config model
# ---------------------------------------------------------------------------

class SubscriptionManagementConfig(BaseModel):
    current_time: int = Field(default=1700000000, description="Current Unix timestamp (simulated clock)")
    next_invoice_number: int = Field(default=1, description="Next auto-incrementing invoice number")
    id_counters: Dict[str, int] = Field(default={}, description="ID generation counters per prefix")

    products: Dict[str, Product] = Field(default={}, description="Products keyed by product_id")
    plans: Dict[str, Plan] = Field(default={}, description="Plans keyed by plan_id")
    addons: Dict[str, AddOn] = Field(default={}, description="AddOns keyed by addon_id")
    customers: Dict[str, Customer] = Field(default={}, description="Customers keyed by customer_id")
    subscriptions: Dict[str, Subscription] = Field(default={}, description="Subscriptions keyed by subscription_id")
    subscription_items: Dict[str, SubscriptionItem] = Field(default={}, description="SubscriptionItems keyed by item_id")
    coupons: Dict[str, Coupon] = Field(default={}, description="Coupons keyed by coupon_id")
    discounts: Dict[str, Discount] = Field(default={}, description="Discounts keyed by discount_id")
    invoices: Dict[str, Invoice] = Field(default={}, description="Invoices keyed by invoice_id")
    invoice_line_items: Dict[str, InvoiceLineItem] = Field(default={}, description="Line items keyed by line_item_id")
    pending_prorations: Dict[str, List[Dict[str, Any]]] = Field(default={}, description="Pending proration line items by subscription_id")
    usage_records: Dict[str, UsageRecord] = Field(default={}, description="UsageRecords keyed by record_id")
    dunning_attempts: Dict[str, DunningAttempt] = Field(default={}, description="DunningAttempts keyed by attempt_id")


DATABASE_SCHEMA = [
    Product, Plan, AddOn, Customer, Subscription, SubscriptionItem,
    Coupon, Discount, Invoice, InvoiceLineItem, UsageRecord, DunningAttempt,
    SubscriptionManagementConfig,
]


# ---------------------------------------------------------------------------
# Environment class
# ---------------------------------------------------------------------------

class SubscriptionManagement:
    """A simulated Stripe Billing / Recurly / Chargebee-style subscription billing platform."""

    def __init__(self, config: dict):
        self.config = SubscriptionManagementConfig(**config)
        if not self.config.products:
            self._load_reference_data()

    # ── helpers ──────────────────────────────────────────────────────────

    def _load_reference_data(self):
        now = "2024-01-01T00:00:00Z"
        ts = 1704067200  # 2024-01-01

        products = {
            "prod_pro": Product(product_id="prod_pro", name="Pro Plan", description="Professional tier for small teams", created_at=now),
            "prod_basic": Product(product_id="prod_basic", name="Basic", description="Entry-level individual plan", created_at=now),
            "prod_enterprise": Product(product_id="prod_enterprise", name="Enterprise", description="Full-featured for organizations", created_at=now),
            "prod_storage": Product(product_id="prod_storage", name="Storage Add-on", description="Extra storage space", created_at=now),
            "prod_api": Product(product_id="prod_api", name="API Access", description="Programmatic access tier", created_at=now),
            "prod_premium": Product(product_id="prod_premium", name="Premium", description="All features including support", created_at=now),
            "prod_team": Product(product_id="prod_team", name="Team Plan", description="Collaborative team workspace", created_at=now),
            "prod_analytics": Product(product_id="prod_analytics", name="Analytics Module", description="Advanced reporting add-on", created_at=now),
        }

        plans = {
            "plan_basic_monthly": Plan(plan_id="plan_basic_monthly", product_id="prod_basic", nickname="Basic Monthly", currency="usd", interval="month", interval_count=1, unit_amount=999, created_at=now, trial_period_days=14),
            "plan_basic_yearly": Plan(plan_id="plan_basic_yearly", product_id="prod_basic", nickname="Basic Yearly", currency="usd", interval="year", interval_count=1, unit_amount=9990, created_at=now, trial_period_days=14),
            "plan_pro_monthly": Plan(plan_id="plan_pro_monthly", product_id="prod_pro", nickname="Pro Monthly", currency="usd", interval="month", interval_count=1, unit_amount=2999, created_at=now, trial_period_days=14),
            "plan_pro_yearly": Plan(plan_id="plan_pro_yearly", product_id="prod_pro", nickname="Pro Yearly", currency="usd", interval="year", interval_count=1, unit_amount=29990, created_at=now, trial_period_days=14),
            "plan_enterprise_monthly": Plan(plan_id="plan_enterprise_monthly", product_id="prod_enterprise", nickname="Enterprise Monthly", currency="usd", interval="month", interval_count=1, unit_amount=9999, created_at=now),
            "plan_enterprise_yearly": Plan(plan_id="plan_enterprise_yearly", product_id="prod_enterprise", nickname="Enterprise Yearly", currency="usd", interval="year", interval_count=1, unit_amount=99990, created_at=now),
            "plan_api_metered": Plan(plan_id="plan_api_metered", product_id="prod_api", nickname="API Per-Request", currency="usd", interval="month", interval_count=1, unit_amount=50, usage_type="metered", trial_period_days=30, created_at=now),
            "plan_team_seat": Plan(plan_id="plan_team_seat", product_id="prod_team", nickname="Team Per-Seat", currency="usd", interval="month", interval_count=1, unit_amount=1500, trial_period_days=7, created_at=now),
            "plan_storage_tiered": Plan(plan_id="plan_storage_tiered", product_id="prod_storage", nickname="Storage Tiered", currency="usd", interval="month", interval_count=1, unit_amount=0, billing_scheme="tiered", tiers=[
                {"up_to": 100, "unit_amount": 0},
                {"up_to": 1000, "unit_amount": 100},
                {"up_to": 10000, "unit_amount": 80},
                {"up_to": "inf", "unit_amount": 50},
            ], tiers_mode="volume", usage_type="metered", created_at=now),
            "plan_premium_monthly": Plan(plan_id="plan_premium_monthly", product_id="prod_premium", nickname="Premium Monthly", currency="usd", interval="month", interval_count=1, unit_amount=4999, trial_period_days=7, created_at=now),
            "plan_analytics_addon": Plan(plan_id="plan_analytics_addon", product_id="prod_analytics", nickname="Analytics Add-on", currency="usd", interval="month", interval_count=1, unit_amount=1999, created_at=now),
        }

        addons = {
            "addon_extra_users_basic_monthly": AddOn(addon_id="addon_extra_users_basic_monthly", plan_id="plan_basic_monthly", name="Additional User", unit_amount=500, currency="usd", quantity_max=10, created_at=now),
            "addon_extra_users_basic_yearly": AddOn(addon_id="addon_extra_users_basic_yearly", plan_id="plan_basic_yearly", name="Additional User", unit_amount=5000, currency="usd", quantity_max=10, created_at=now),
            "addon_extra_users_pro_monthly": AddOn(addon_id="addon_extra_users_pro_monthly", plan_id="plan_pro_monthly", name="Additional User", unit_amount=500, currency="usd", quantity_max=50, created_at=now),
            "addon_extra_users_pro_yearly": AddOn(addon_id="addon_extra_users_pro_yearly", plan_id="plan_pro_yearly", name="Additional User", unit_amount=5000, currency="usd", quantity_max=50, created_at=now),
            "addon_premium_support_pro_monthly": AddOn(addon_id="addon_premium_support_pro_monthly", plan_id="plan_pro_monthly", name="Premium Support", unit_amount=999, currency="usd", quantity_max=1, created_at=now),
            "addon_premium_support_pro_yearly": AddOn(addon_id="addon_premium_support_pro_yearly", plan_id="plan_pro_yearly", name="Premium Support", unit_amount=9990, currency="usd", quantity_max=1, created_at=now),
            "addon_extra_storage_basic_monthly": AddOn(addon_id="addon_extra_storage_basic_monthly", plan_id="plan_basic_monthly", name="Extra 10GB Storage", unit_amount=299, currency="usd", quantity_max=5, created_at=now),
            "addon_extra_storage_basic_yearly": AddOn(addon_id="addon_extra_storage_basic_yearly", plan_id="plan_basic_yearly", name="Extra 10GB Storage", unit_amount=2990, currency="usd", quantity_max=5, created_at=now),
            "addon_audit_logs_enterprise_monthly": AddOn(addon_id="addon_audit_logs_enterprise_monthly", plan_id="plan_enterprise_monthly", name="Audit Logs", unit_amount=0, currency="usd", quantity_max=1, created_at=now),
            "addon_audit_logs_enterprise_yearly": AddOn(addon_id="addon_audit_logs_enterprise_yearly", plan_id="plan_enterprise_yearly", name="Audit Logs", unit_amount=0, currency="usd", quantity_max=1, created_at=now),
        }

        coupons = {
            "SUMMER25": Coupon(coupon_id="SUMMER25", name="Summer Sale 25%", percent_off=25.0, duration="once", max_redemptions=1000, created_at=now),
            "WELCOME10": Coupon(coupon_id="WELCOME10", name="Welcome 10%", percent_off=10.0, duration="repeating", duration_in_months=3, applies_to_products=["prod_basic", "prod_pro"], created_at=now),
            "ANNUAL50": Coupon(coupon_id="ANNUAL50", name="Annual 50% Off", percent_off=50.0, duration="forever", created_at=now),
            "FIVE_OFF": Coupon(coupon_id="FIVE_OFF", name="$5 Discount", amount_off=500, currency="usd", duration="once", max_redemptions=500, created_at=now),
            "STARTER20": Coupon(coupon_id="STARTER20", name="Starter 20%", percent_off=20.0, duration="forever", max_redemptions=100, applies_to_products=["prod_basic"], created_at=now),
            "TEAMFRIEND": Coupon(coupon_id="TEAMFRIEND", name="Team Discount $10", amount_off=1000, currency="usd", duration="once", max_redemptions=50, applies_to_products=["prod_team"], created_at=now),
            "MIGRATE50": Coupon(coupon_id="MIGRATE50", name="Migration 50% Year", percent_off=50.0, duration="repeating", duration_in_months=12, max_redemptions=200, applies_to_products=["prod_pro", "prod_enterprise"], created_at=now),
            "VIP100": Coupon(coupon_id="VIP100", name="VIP Full Month Free", percent_off=100.0, duration="once", max_redemptions=10, created_at=now),
            "ACADEMIC": Coupon(coupon_id="ACADEMIC", name="Academic 30% Off", percent_off=30.0, duration="forever", created_at=now),
            "BLACKFRIDAY": Coupon(coupon_id="BLACKFRIDAY", name="Black Friday 40%", percent_off=40.0, duration="once", max_redemptions=500, created_at=now),
        }

        self.config.products = products
        self.config.plans = plans
        self.config.addons = addons
        self.config.coupons = coupons

    def _next_id(self, prefix: str) -> str:
        self.config.id_counters[prefix] = self.config.id_counters.get(prefix, 0) + 1
        return f"{prefix}{self.config.id_counters[prefix]}"

    def _now_ts(self) -> int:
        return self.config.current_time

    def _now_str(self) -> str:
        return datetime.fromtimestamp(self._now_ts(), tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    def _seconds_in_interval(self, interval: str, interval_count: int) -> int:
        mapping = {"day": 86400, "week": 604800, "month": 2592000, "year": 31536000}
        base = mapping.get(interval, 2592000)
        return base * interval_count

    def _is_terminal_status(self, status: str) -> bool:
        return status in ("canceled", "unpaid", "incomplete_expired")

    def _compute_item_amount(self, plan: Plan, quantity: int) -> int:
        """Compute the amount in cents for a plan with given quantity."""
        if plan.billing_scheme == "tiered" and plan.tiers:
            return self._compute_tiered_price(plan.tiers, plan.tiers_mode or "volume", quantity)
        return (plan.unit_amount or 0) * quantity

    def _compute_tiered_price(self, tiers: List[Dict[str, Any]], tiers_mode: str, quantity: int) -> int:
        """Compute price for tiered billing."""
        total = 0
        remaining = quantity
        prev_up_to = 0

        for tier in tiers:
            up_to = tier.get("up_to", "inf")
            unit = tier.get("unit_amount", 0)
            flat = tier.get("flat_amount", 0)

            if up_to == "inf":
                if tiers_mode == "volume":
                    return unit * quantity + flat
                else:
                    total += unit * remaining + flat
                    break

            tier_units = int(up_to) - prev_up_to
            if tiers_mode == "volume":
                if quantity <= int(up_to):
                    return unit * quantity + flat
            else:
                units_in_tier = min(remaining, tier_units)
                total += unit * units_in_tier + flat
                remaining -= units_in_tier
                if remaining <= 0:
                    break

            prev_up_to = int(up_to)

        return total

    def _get_plan(self, plan_id: str) -> Optional[Plan]:
        return self.config.plans.get(plan_id)

    def _get_customer(self, customer_id: str) -> Optional[Customer]:
        return self.config.customers.get(customer_id)

    def _get_subscription(self, subscription_id: str) -> Optional[Subscription]:
        return self.config.subscriptions.get(subscription_id)

    def _get_items_for_subscription(self, subscription_id: str) -> List[SubscriptionItem]:
        return [si for si in self.config.subscription_items.values() if si.subscription_id == subscription_id]

    def _get_addons_for_plan(self, plan_id: str) -> List[AddOn]:
        return [a for a in self.config.addons.values() if a.plan_id == plan_id]

    def _plan_is_referenced(self, plan_id: str) -> bool:
        for si in self.config.subscription_items.values():
            if si.plan_id == plan_id:
                return True
        return False

    def _active_subscription_count(self, customer_id: str) -> int:
        count = 0
        for sub in self.config.subscriptions.values():
            if sub.customer_id == customer_id and sub.status in ("trialing", "active", "past_due", "incomplete"):
                count += 1
        return count

    def _validate_tiers(self, tiers: List[Dict[str, Any]]) -> bool:
        if not tiers:
            return False
        if tiers[-1].get("up_to") != "inf":
            return False
        prev = 0
        for i, t in enumerate(tiers):
            up_to = t.get("up_to")
            if up_to == "inf":
                return True
            try:
                val = int(up_to)
            except (ValueError, TypeError):
                return False
            if val <= prev:
                return False
            prev = val
        return True

    def _validate_coupon_for_subscription(self, coupon: Coupon, subscription: Optional[Subscription],
                                         plan_ids: Optional[List[str]] = None) -> Optional[str]:
        """Returns error message if coupon cannot be applied, else None."""
        if not coupon.is_valid:
            return "INVALID_COUPON"
        if coupon.redeem_by is not None and self._now_ts() > coupon.redeem_by:
            return "COUPON_EXPIRED"
        if coupon.max_redemptions is not None and coupon.times_redeemed >= coupon.max_redemptions:
            return "COUPON_EXHAUSTED"
        if coupon.applies_to_products is not None:
            check_plan_ids = set()
            if subscription:
                items = self._get_items_for_subscription(subscription.subscription_id)
                check_plan_ids.update(si.plan_id for si in items)
            if plan_ids:
                check_plan_ids.update(plan_ids)
            valid = False
            for pid in check_plan_ids:
                plan = self._get_plan(pid)
                if plan and plan.product_id in coupon.applies_to_products:
                    valid = True
                    break
            if not valid:
                return "INVALID_COUPON"
        return None

    def _payment_succeeds(self, invoice_id: str) -> bool:
        """Deterministic 90% payment success."""
        total = sum(ord(c) for c in invoice_id)
        return total % 10 < 9

    def _create_invoice(self, customer_id: str, subscription_id: Optional[str], billing_reason: str,
                        period_start: int, period_end: int, collection_method: str,
                        auto_advance: bool, line_items_data: List[Dict[str, Any]],
                        coupons_to_apply: Optional[List[Coupon]] = None,
                        subscription: Optional[Subscription] = None) -> Invoice:
        """Create an invoice with line items, compute totals, apply discounts."""
        invoice_id = self._next_id("in_")
        number = f"INV-{self.config.next_invoice_number:05d}"
        self.config.next_invoice_number += 1
        now_str = self._now_str()

        invoice = Invoice(
            invoice_id=invoice_id,
            customer_id=customer_id,
            subscription_id=subscription_id,
            status="draft",
            number=number,
            currency="usd",
            collection_method=collection_method,
            billing_reason=billing_reason,
            period_start=period_start,
            period_end=period_end,
            auto_advance=auto_advance,
            created_at=now_str,
        )

        # Create line items
        line_items = []
        subtotal = 0

        for data in line_items_data:
            li_id = self._next_id("il_")
            li = InvoiceLineItem(
                line_item_id=li_id,
                invoice_id=invoice_id,
                **{k: v for k, v in data.items() if k in (
                    "description", "amount", "currency", "quantity", "unit_amount",
                    "period_start", "period_end", "is_proration", "is_discountable",
                    "plan_id", "subscription_item_id", "type"
                )}
            )
            if li.is_proration:
                li.is_discountable = False
            line_items.append(li)
            subtotal += li.amount

        invoice.subtotal = subtotal

        # Apply discounts if coupons provided
        total_discounts = 0
        if coupons_to_apply and subscription:
            discountable_amount = sum(li.amount for li in line_items if li.is_discountable and li.amount > 0)
            for coup in coupons_to_apply:
                if coup.percent_off is not None:
                    disc_amt = int(discountable_amount * coup.percent_off / 100)
                elif coup.amount_off is not None:
                    disc_amt = min(coup.amount_off, discountable_amount)
                else:
                    continue

                if disc_amt > 0 and discountable_amount > 0:
                    for li in line_items:
                        if li.is_discountable and li.amount > 0:
                            ratio = li.amount / discountable_amount
                            li_disc = int(disc_amt * ratio)
                            if li_disc > 0:
                                li.discount_amounts.append({"discount_id": "", "amount": li_disc, "coupon_id": coup.coupon_id})
                                total_discounts += li_disc

        invoice.total_discounts = total_discounts
        invoice.total_taxes = 0
        invoice.total = subtotal - total_discounts
        invoice.amount_due = invoice.total
        invoice.amount_remaining = invoice.total

        self.config.invoices[invoice_id] = invoice
        for li in line_items:
            self.config.invoice_line_items[li.line_item_id] = li

        return invoice

    def _try_process_payment(self, invoice: Invoice) -> str:
        """Attempt payment on an invoice. Returns 'success' or 'failure'."""
        if self._payment_succeeds(invoice.invoice_id):
            invoice.status = "paid"
            invoice.amount_paid = invoice.amount_due
            invoice.amount_remaining = 0
            invoice.paid_at = self._now_ts()
            if invoice.subscription_id:
                sub = self._get_subscription(invoice.subscription_id)
                if sub and sub.status == "past_due":
                    sub.status = "active"
            return "success"
        else:
            # Payment failed
            if invoice.subscription_id:
                sub = self._get_subscription(invoice.subscription_id)
                if sub and sub.status in ("active", "incomplete"):
                    if sub.status == "active":
                        sub.status = "past_due"
                    self._schedule_dunning(invoice, sub)
            return "failure"

    def _schedule_dunning(self, invoice: Invoice, subscription: Subscription):
        """Schedule dunning attempts for a failed payment."""
        days_delay = [1, 3, 7, 14]
        now = self._now_ts()
        for i, days in enumerate(days_delay):
            attempt_id = self._next_id("dun_")
            attempt = DunningAttempt(
                attempt_id=attempt_id,
                invoice_id=invoice.invoice_id,
                subscription_id=subscription.subscription_id,
                attempt_number=i + 1,
                status="pending",
                scheduled_at=now + days * 86400,
                created_at=self._now_str(),
            )
            self.config.dunning_attempts[attempt_id] = attempt

    def _finalize_invoice(self, invoice: Invoice) -> Invoice:
        """Finalize a draft invoice."""
        if invoice.status != "draft":
            raise ValueError("INVOICE_NOT_DRAFT")
        invoice.status = "open"
        invoice.hosted_invoice_url = f"https://pay.example.com/invoice/{invoice.invoice_id}"
        invoice.invoice_pdf = f"https://pay.example.com/invoice/{invoice.invoice_id}.pdf"

        if invoice.auto_advance and invoice.collection_method == "charge_automatically" and invoice.amount_due > 0:
            self._try_process_payment(invoice)
        elif invoice.amount_due == 0:
            invoice.status = "paid"
            invoice.amount_paid = 0
            invoice.amount_remaining = 0
            invoice.paid_at = self._now_ts()

        return invoice

    def _get_period_usage(self, subscription_item_id: str, period_start: int, period_end: int) -> int:
        """Compute total usage for a metered item in a period, respecting action type."""
        records = []
        for ur in self.config.usage_records.values():
            if ur.subscription_item_id == subscription_item_id and period_start <= ur.timestamp <= period_end:
                records.append(ur)
        records.sort(key=lambda r: r.timestamp)
        total = 0
        for r in records:
            if r.action == "set":
                total = r.quantity
            else:
                total += r.quantity
        return total

    def _generate_period_line_items(self, subscription: Subscription, items: List[SubscriptionItem],
                                    period_start: int, period_end: int) -> List[Dict[str, Any]]:
        """Generate regular billing line items for subscription items."""
        line_items = []
        for si in items:
            plan = self._get_plan(si.plan_id)
            if not plan:
                continue
            if plan.usage_type == "metered":
                total_qty = self._get_period_usage(si.item_id, period_start, period_end)
                amount = self._compute_item_amount(plan, total_qty)
                desc = f"{plan.nickname or plan.plan_id} - usage ({total_qty} units)"
            else:
                amount = self._compute_item_amount(plan, si.quantity)
                desc = f"{plan.nickname or plan.plan_id} - {si.quantity} x {plan.unit_amount}¢"

            line_items.append({
                "description": desc,
                "amount": amount,
                "currency": subscription.currency,
                "quantity": si.quantity if plan.usage_type != "metered" else 0,
                "unit_amount": plan.unit_amount or 0,
                "period_start": period_start,
                "period_end": period_end,
                "is_proration": False,
                "is_discountable": True,
                "plan_id": plan.plan_id,
                "subscription_item_id": si.item_id,
                "type": "subscription",
            })
        return line_items

    def _compute_proration(self, old_item: SubscriptionItem, new_plan_id: Optional[str],
                           new_quantity: Optional[int], proration_date: int) -> Dict[str, Any]:
        """Compute proration line items for a change."""
        old_plan = self._get_plan(old_item.plan_id)
        period_seconds = old_item.current_period_end - old_item.current_period_start
        remaining_seconds = old_item.current_period_end - proration_date

        if period_seconds <= 0:
            return {"amount": 0, "description": "No proration (empty period)"}

        old_amount = self._compute_item_amount(old_plan, old_item.quantity) if old_plan else 0
        credit = -int(old_amount * remaining_seconds / period_seconds)

        new_plan = self._get_plan(new_plan_id) if new_plan_id else old_plan
        new_qty = new_quantity if new_quantity is not None else old_item.quantity
        new_amount = self._compute_item_amount(new_plan, new_qty) if new_plan else 0
        charge = int(new_amount * remaining_seconds / period_seconds)

        net = charge + credit

        return {
            "amount": net,
            "description": f"Proration: {old_plan.nickname or old_plan.plan_id if old_plan else old_item.plan_id} \u2192 {new_plan.nickname or new_plan.plan_id if new_plan else new_plan_id}",
        }

    # ── Tools ─────────────────────────────────────────────────────────────

    @tool
    def create_product(self, name: str, description: Optional[str] = None, metadata: Optional[Dict[str, str]] = None) -> dict:
        """Creates a new Product entity.

        Args:
            name: Display name (max 200 chars).
            description: Product description (max 500 chars).
            metadata: Key-value pairs (max 20 keys).

        Returns:
            Product object as dict.
        """
        for p in self.config.products.values():
            if p.name == name:
                raise ValueError("PRODUCT_NAME_EXISTS")

        product_id = self._next_id("prod_")
        now = self._now_str()
        product = Product(
            product_id=product_id,
            name=name,
            description=description,
            is_active=True,
            metadata=metadata or {},
            created_at=now,
        )
        self.config.products[product_id] = product
        return product.model_dump()

    @tool
    def list_products(self, is_active: Optional[bool] = None, limit: int = 20, starting_after: Optional[str] = None) -> list:
        """Lists products with optional filtering.

        Args:
            is_active: Filter by active status.
            limit: Max items to return (1-100).
            starting_after: Cursor for pagination.

        Returns:
            List of Product dicts.
        """
        items = list(self.config.products.values())
        if is_active is not None:
            items = [p for p in items if p.is_active == is_active]
        items.sort(key=lambda p: p.product_id)

        if starting_after:
            idx = 0
            for i, p in enumerate(items):
                if p.product_id == starting_after:
                    idx = i + 1
                    break
            items = items[idx:]

        limit = max(1, min(limit, 100))
        return [p.model_dump() for p in items[:limit]]

    @tool
    def create_plan(self, product_id: str, nickname: Optional[str] = None, currency: str = "usd",
                    interval: str = "month", interval_count: int = 1, billing_scheme: str = "per_unit",
                    unit_amount: Optional[int] = None, tiers: Optional[list] = None,
                    tiers_mode: Optional[str] = None, usage_type: str = "licensed",
                    trial_period_days: int = 0, metadata: Optional[Dict[str, str]] = None) -> dict:
        """Creates a pricing plan for a product.

        Args:
            product_id: Product ID.
            nickname: Internal description.
            currency: ISO 4217 code lowercase.
            interval: Billing frequency: day/week/month/year.
            interval_count: Number of intervals between billings (1-365).
            billing_scheme: per_unit or tiered.
            unit_amount: Per-unit price in cents (required if per_unit).
            tiers: List of tier dicts (required if tiered).
            tiers_mode: volume or graduated (required if tiered).
            usage_type: licensed or metered.
            trial_period_days: Free trial days (0-730).
            metadata: Key-value pairs.

        Returns:
            Plan object as dict.
        """
        if product_id not in self.config.products:
            raise ValueError("PRODUCT_NOT_FOUND")

        if interval not in ("day", "week", "month", "year"):
            raise ValueError("INVALID_INTERVAL")

        if billing_scheme == "per_unit" and unit_amount is None:
            raise ValueError("per_unit billing requires unit_amount")

        if billing_scheme == "tiered":
            if not tiers or not tiers_mode:
                raise ValueError("INVALID_TIER_STRUCTURE")
            if not self._validate_tiers(tiers):
                raise ValueError("INVALID_TIER_STRUCTURE")

        plan_id = self._next_id("plan_")
        now = self._now_str()
        plan = Plan(
            plan_id=plan_id,
            product_id=product_id,
            nickname=nickname,
            currency=currency,
            interval=interval,
            interval_count=interval_count,
            billing_scheme=billing_scheme,
            unit_amount=unit_amount,
            tiers=tiers,
            tiers_mode=tiers_mode,
            usage_type=usage_type,
            trial_period_days=trial_period_days,
            is_active=True,
            metadata=metadata or {},
            created_at=now,
        )
        self.config.plans[plan_id] = plan
        return plan.model_dump()

    @tool
    def update_plan(self, plan_id: str, is_active: Optional[bool] = None,
                    nickname: Optional[str] = None, metadata: Optional[Dict[str, str]] = None) -> dict:
        """Updates mutable plan fields.

        Args:
            plan_id: Plan ID.
            is_active: Whether plan can be used for new subscriptions.
            nickname: Internal description.
            metadata: Key-value pairs (replaces existing).

        Returns:
            Updated Plan object as dict.
        """
        plan = self.config.plans.get(plan_id)
        if not plan:
            raise ValueError("PLAN_NOT_FOUND")

        # Pricing fields (unit_amount, tiers, billing_scheme, interval, interval_count, currency, usage_type)
        # are immutable once any subscription references this plan. Only is_active, nickname,
        # and metadata are mutable.
        if is_active is not None:
            plan.is_active = is_active
        if nickname is not None:
            plan.nickname = nickname
        if metadata is not None:
            plan.metadata = metadata

        return plan.model_dump()

    @tool
    def list_plans(self, product_id: Optional[str] = None, is_active: Optional[bool] = None,
                   limit: int = 20) -> list:
        """Lists plans with optional filtering.

        Args:
            product_id: Filter by product.
            is_active: Filter by active status.
            limit: Max items to return (1-100).

        Returns:
            List of Plan dicts.
        """
        items = list(self.config.plans.values())
        if product_id is not None:
            items = [p for p in items if p.product_id == product_id]
        if is_active is not None:
            items = [p for p in items if p.is_active == is_active]
        items.sort(key=lambda p: p.plan_id)
        limit = max(1, min(limit, 100))
        return [p.model_dump() for p in items[:limit]]

    @tool
    def list_addons(self, plan_id: Optional[str] = None, is_active: Optional[bool] = None,
                    limit: int = 20) -> list:
        """Lists add-ons with optional filtering.

        Args:
            plan_id: Filter by plan.
            is_active: Filter by active status.
            limit: Max items to return (1-100).

        Returns:
            List of AddOn dicts.
        """
        items = list(self.config.addons.values())
        if plan_id is not None:
            items = [a for a in items if a.plan_id == plan_id]
        if is_active is not None:
            items = [a for a in items if a.is_active == is_active]
        items.sort(key=lambda a: a.addon_id)
        limit = max(1, min(limit, 100))
        return [a.model_dump() for a in items[:limit]]

    @tool
    def create_addon(self, plan_id: str, name: str, unit_amount: int, currency: str,
                     billing_scheme: str = "per_unit", tiers: Optional[list] = None,
                     quantity_default: int = 1, quantity_min: int = 0,
                     quantity_max: Optional[int] = None,
                     metadata: Optional[Dict[str, str]] = None) -> dict:
        """Creates an AddOn for a plan.

        Args:
            plan_id: Plan ID.
            name: Display name (max 200).
            unit_amount: Price per unit in cents.
            currency: ISO 4217 currency.
            billing_scheme: per_unit or tiered.
            tiers: Tier boundaries if tiered.
            quantity_default: Default quantity.
            quantity_min: Minimum quantity.
            quantity_max: Maximum quantity.
            metadata: Key-value pairs.

        Returns:
            AddOn object as dict.
        """
        if plan_id not in self.config.plans:
            raise ValueError("PLAN_NOT_FOUND")

        if billing_scheme == "tiered":
            if not tiers or not self._validate_tiers(tiers):
                raise ValueError("INVALID_TIER_STRUCTURE")

        addon_id = self._next_id("addon_")
        now = self._now_str()
        addon = AddOn(
            addon_id=addon_id,
            plan_id=plan_id,
            name=name,
            unit_amount=unit_amount,
            currency=currency,
            billing_scheme=billing_scheme,
            tiers=tiers,
            quantity_default=quantity_default,
            quantity_min=quantity_min,
            quantity_max=quantity_max,
            is_active=True,
            created_at=now,
            metadata=metadata or {},
        )
        self.config.addons[addon_id] = addon
        return addon.model_dump()

    @tool
    def create_customer(self, name: str, email: str, phone: Optional[str] = None,
                        currency: str = "usd",
                        metadata: Optional[Dict[str, str]] = None) -> dict:
        """Creates a new Customer.

        Args:
            name: Full name or business name (max 256).
            email: Email address (max 512).
            phone: Phone number (max 20).
            currency: Default currency.
            metadata: Key-value pairs (max 50 keys).

        Returns:
            Customer object as dict.
        """
        if not re.match(r'^[^@\s]+@[^@\s]+\.[^@\s]+$', email):
            raise ValueError("INVALID_EMAIL")

        customer_id = self._next_id("cus_")
        now = self._now_str()
        customer = Customer(
            customer_id=customer_id,
            name=name,
            email=email,
            phone=phone,
            balance=0,
            currency=currency,
            delinquent=False,
            created_at=now,
            metadata=metadata or {},
        )
        self.config.customers[customer_id] = customer
        return customer.model_dump()

    @tool
    def update_customer(self, customer_id: str, name: Optional[str] = None,
                        email: Optional[str] = None, phone: Optional[str] = None,
                        metadata: Optional[Dict[str, str]] = None) -> dict:
        """Updates mutable fields of a Customer.

        Args:
            customer_id: Customer ID.
            name: New name.
            email: New email.
            phone: New phone.
            metadata: Replaces existing metadata.

        Returns:
            Updated Customer object as dict.
        """
        customer = self.config.customers.get(customer_id)
        if not customer:
            raise ValueError("CUSTOMER_NOT_FOUND")

        if name is not None:
            customer.name = name
        if email is not None:
            if not re.match(r'^[^@\s]+@[^@\s]+\.[^@\s]+$', email):
                raise ValueError("INVALID_EMAIL")
            customer.email = email
        if phone is not None:
            customer.phone = phone
        if metadata is not None:
            customer.metadata = metadata

        return customer.model_dump()

    @tool
    def retrieve_customer(self, customer_id: str) -> dict:
        """Retrieves a single Customer by ID.

        Args:
            customer_id: Customer ID.

        Returns:
            Customer object as dict.
        """
        customer = self.config.customers.get(customer_id)
        if not customer:
            raise ValueError("CUSTOMER_NOT_FOUND")
        return customer.model_dump()

    @tool
    def list_customers(self, limit: int = 10, starting_after: Optional[str] = None,
                       email: Optional[str] = None) -> list:
        """Lists customers with optional email filter and pagination.

        Args:
            limit: Max items (1-100).
            starting_after: Cursor (customer_id).
            email: Filter by email.

        Returns:
            List of Customer dicts.
        """
        items = list(self.config.customers.values())
        if email is not None:
            items = [c for c in items if c.email == email]
        items.sort(key=lambda c: c.customer_id)

        if starting_after:
            idx = 0
            for i, c in enumerate(items):
                if c.customer_id == starting_after:
                    idx = i + 1
                    break
            items = items[idx:]

        limit = max(1, min(limit, 100))
        return [c.model_dump() for c in items[:limit]]

    @tool
    def create_coupon(self, percent_off: Optional[float] = None, amount_off: Optional[int] = None,
                      currency: Optional[str] = None, name: Optional[str] = None,
                      duration: str = "once", duration_in_months: Optional[int] = None,
                      max_redemptions: Optional[int] = None, redeem_by: Optional[int] = None,
                      applies_to_products: Optional[list] = None) -> dict:
        """Creates a coupon with discount rules.

        Args:
            percent_off: Percentage discount (0-100 exclusive).
            amount_off: Fixed discount in cents.
            currency: Currency if amount_off.
            name: Display name (max 40).
            duration: once, forever, repeating.
            duration_in_months: Months if repeating (1-12).
            max_redemptions: Max redemptions.
            redeem_by: Unix timestamp expiry.
            applies_to_products: List of product IDs.

        Returns:
            Coupon object as dict.
        """
        if percent_off is not None and amount_off is not None:
            raise ValueError("BOTH_DISCOUNT_VALUES")
        if percent_off is None and amount_off is None:
            raise ValueError("MISSING_DISCOUNT_VALUE")
        if amount_off is not None and not currency:
            raise ValueError("INVALID_CURRENCY")
        if duration == "repeating" and duration_in_months is None:
            raise ValueError("repeating duration requires duration_in_months")

        if name:
            coupon_id = name.upper().replace(" ", "_")[:20]
            if coupon_id in self.config.coupons:
                coupon_id = coupon_id + "_" + str(self.config.id_counters.get("coupon", 0) + 1)
        else:
            coupon_id = self._next_id("CPN_")

        now = self._now_str()
        coupon = Coupon(
            coupon_id=coupon_id,
            name=name,
            percent_off=percent_off,
            amount_off=amount_off,
            currency=currency,
            duration=duration,
            duration_in_months=duration_in_months,
            max_redemptions=max_redemptions,
            redeem_by=redeem_by,
            times_redeemed=0,
            applies_to_products=applies_to_products,
            is_valid=True,
            created_at=now,
        )
        self.config.coupons[coupon_id] = coupon
        return coupon.model_dump()

    @tool
    def update_coupon(self, coupon_id: str, name: Optional[str] = None,
                      max_redemptions: Optional[int] = None,
                      redeem_by: Optional[int] = None) -> dict:
        """Updates mutable coupon fields.

        Args:
            coupon_id: Coupon ID.
            name: New name.
            max_redemptions: New max redemptions.
            redeem_by: New expiry timestamp.

        Returns:
            Updated Coupon object as dict.
        """
        coupon = self.config.coupons.get(coupon_id)
        if not coupon:
            raise ValueError("COUPON_NOT_FOUND")
        if name is not None:
            coupon.name = name
        if max_redemptions is not None:
            coupon.max_redemptions = max_redemptions
        if redeem_by is not None:
            coupon.redeem_by = redeem_by
        return coupon.model_dump()

    @tool
    def list_coupons(self, is_valid: Optional[bool] = None, limit: int = 20) -> list:
        """Lists coupons with optional validity filter.

        Args:
            is_valid: Filter by validity.
            limit: Max items (1-100).

        Returns:
            List of Coupon dicts.
        """
        items = list(self.config.coupons.values())
        if is_valid is not None:
            items = [c for c in items if c.is_valid == is_valid]
        items.sort(key=lambda c: c.coupon_id)
        limit = max(1, min(limit, 100))
        return [c.model_dump() for c in items[:limit]]

    @tool
    def create_subscription(self, customer_id: str, items: list, currency: str = "usd",
                            collection_method: str = "charge_automatically",
                            trial_period_days: int = 0, trial_end: Optional[int] = None,
                            billing_cycle_anchor: Optional[int] = None,
                            default_payment_method: Optional[str] = None,
                            coupon_ids: Optional[list] = None,
                            metadata: Optional[Dict[str, str]] = None) -> dict:
        """Creates a Subscription for a customer on one or more plans.

        Args:
            customer_id: Customer ID.
            items: List of item dicts: [{plan_id, addon_id?, quantity?}].
            currency: Billing currency.
            collection_method: charge_automatically or send_invoice.
            trial_period_days: Override plan trial days (0-730).
            trial_end: Unix timestamp for trial end.
            billing_cycle_anchor: Unix timestamp for first period start.
            default_payment_method: Default payment method for the subscription.
            coupon_ids: List of coupon IDs to apply.
            metadata: Key-value pairs.

        Returns:
            Subscription object as dict.
        """
        customer = self._get_customer(customer_id)
        if not customer:
            raise ValueError("CUSTOMER_NOT_FOUND")

        if self._active_subscription_count(customer_id) >= 500:
            raise ValueError("MAX_SUBSCRIPTIONS_EXCEEDED")

        if len(items) > 20:
            raise ValueError("MAX_ITEMS_EXCEEDED")

        # Validate plans and items
        validated_items = []
        for it in items:
            plan_id = it.get("plan_id")
            plan = self._get_plan(plan_id)
            if not plan:
                raise ValueError("PLAN_NOT_FOUND")
            if not plan.is_active:
                raise ValueError("PLAN_INACTIVE")

            addon_id = it.get("addon_id")
            if addon_id:
                addon = self.config.addons.get(addon_id)
                if not addon or addon.plan_id != plan_id:
                    raise ValueError("ADDON_INVALID_FOR_PLAN")

            qty = it.get("quantity", 1)
            if plan.usage_type == "metered":
                qty = 0

            validated_items.append({"plan": plan, "addon_id": addon_id, "quantity": qty, "plan_id": plan_id})

        # Validate coupons
        coupons_to_apply = []
        if coupon_ids:
            for cid in coupon_ids:
                coup = self.config.coupons.get(cid)
                if not coup:
                    raise ValueError("INVALID_COUPON")
                plan_ids_for_coupon = [vi["plan_id"] for vi in validated_items]
                err = self._validate_coupon_for_subscription(coup, None, plan_ids_for_coupon)
                if err:
                    raise ValueError(err)
                coupons_to_apply.append(coup)

        # Currency consistency check: all plans must share the same currency
        first_plan = validated_items[0]["plan"]
        for vi in validated_items:
            p = vi["plan"]
            if p.currency != first_plan.currency:
                raise ValueError("INVALID_CURRENCY_MISMATCH")

        # Determine trial end
        now_ts = self._now_ts()
        use_trial = trial_period_days > 0 or trial_end is not None
        if trial_end is not None:
            actual_trial_end = trial_end
            actual_trial_start = now_ts
        elif trial_period_days > 0:
            actual_trial_end = now_ts + trial_period_days * 86400
            actual_trial_start = now_ts
        else:
            actual_trial_end = None
            actual_trial_start = None

        # Determine billing cycle anchor
        if billing_cycle_anchor is not None:
            anchor = billing_cycle_anchor
        else:
            anchor = now_ts

        # Create subscription
        sub_id = self._next_id("sub_")
        now_str = self._now_str()

        if use_trial:
            initial_status = "trialing"
            period_start = anchor
            period_end = actual_trial_end if actual_trial_end else anchor + 2592000
        else:
            initial_status = "incomplete"
            period_start = anchor
            first_plan = validated_items[0]["plan"]
            period_end = anchor + self._seconds_in_interval(first_plan.interval, first_plan.interval_count)

        sub = Subscription(
            subscription_id=sub_id,
            customer_id=customer_id,
            status=initial_status,
            currency=currency,
            collection_method=collection_method,
            billing_cycle_anchor=anchor,
            current_period_start=period_start,
            current_period_end=period_end,
            trial_start=actual_trial_start,
            trial_end=actual_trial_end,
            cancel_at_period_end=False,
            default_payment_method=default_payment_method,
            created_at=now_str,
            metadata=metadata or {},
        )
        self.config.subscriptions[sub_id] = sub

        # Create subscription items
        sub_items = []
        for vi in validated_items:
            si_id = self._next_id("si_")
            si = SubscriptionItem(
                item_id=si_id,
                subscription_id=sub_id,
                plan_id=vi["plan_id"],
                addon_id=vi.get("addon_id"),
                quantity=vi["quantity"],
                current_period_start=period_start,
                current_period_end=period_end,
                created_at=now_str,
            )
            self.config.subscription_items[si_id] = si
            sub_items.append(si)

        # Apply coupons (create Discount records)
        applied_coupons = []
        for coup in coupons_to_apply:
            coup.times_redeemed += 1
            disc_id = self._next_id("di_")
            disc = Discount(
                discount_id=disc_id,
                coupon_id=coup.coupon_id,
                customer_id=customer_id,
                subscription_id=sub_id,
                start_date=now_ts,
                end_date=None,
                coupon_snapshot={
                    "percent_off": coup.percent_off,
                    "amount_off": coup.amount_off,
                    "currency": coup.currency,
                    "duration": coup.duration,
                    "duration_in_months": coup.duration_in_months,
                },
            )
            self.config.discounts[disc_id] = disc
            applied_coupons.append(coup)

        # Generate first invoice
        if use_trial:
            line_items_data = self._generate_period_line_items(sub, sub_items, period_start, period_end)
            for li in line_items_data:
                li["amount"] = 0

            invoice = self._create_invoice(
                customer_id=customer_id,
                subscription_id=sub_id,
                billing_reason="subscription_create",
                period_start=period_start,
                period_end=period_end,
                collection_method=collection_method,
                auto_advance=True,
                line_items_data=line_items_data,
                coupons_to_apply=applied_coupons if applied_coupons else None,
                subscription=sub,
            )
            invoice.status = "paid"
            invoice.amount_due = 0
            invoice.amount_paid = 0
            invoice.amount_remaining = 0
            invoice.paid_at = now_ts
            invoice.total = 0
            invoice.subtotal = 0
            invoice.total_discounts = 0

            sub.latest_invoice_id = invoice.invoice_id
            sub.status = "trialing"
        else:
            line_items_data = self._generate_period_line_items(sub, sub_items, period_start, period_end)

            invoice = self._create_invoice(
                customer_id=customer_id,
                subscription_id=sub_id,
                billing_reason="subscription_create",
                period_start=period_start,
                period_end=period_end,
                collection_method=collection_method,
                auto_advance=(collection_method == "charge_automatically"),
                line_items_data=line_items_data,
                coupons_to_apply=applied_coupons if applied_coupons else None,
                subscription=sub,
            )

            sub.latest_invoice_id = invoice.invoice_id

            if collection_method == "charge_automatically":
                self._finalize_invoice(invoice)
                if invoice.status == "paid":
                    sub.status = "active"
                else:
                    sub.status = "incomplete"
            else:
                sub.status = "incomplete"

            # Handle coupon duration=once: auto-remove after first real invoice (not trial)
            if not use_trial:
                for coup in applied_coupons:
                    if coup.duration == "once":
                        for d in list(self.config.discounts.values()):
                            if d.subscription_id == sub_id and d.coupon_id == coup.coupon_id:
                                self.config.discounts.pop(d.discount_id, None)
                                break

        return sub.model_dump()

    @tool
    def update_subscription(self, subscription_id: str, items: Optional[list] = None,
                            coupon_ids: Optional[list] = None,
                            trial_end: Optional[str] = None,
                            default_payment_method: Optional[str] = None,
                            proration_behavior: str = "create_prorations",
                            collection_method: Optional[str] = None,
                            cancel_at_period_end: Optional[bool] = None,
                            metadata: Optional[Dict[str, str]] = None) -> dict:
        """Changes subscription items, quantities, coupons, or settings.

        Args:
            subscription_id: Subscription ID.
            items: List of item changes: [{item_id?, plan_id?, addon_id?, quantity?}].
            coupon_ids: New set of coupon IDs ([] removes all).
            trial_end: Unix timestamp or 'now' to end trial.
            default_payment_method: Default payment method for the subscription.
            proration_behavior: create_prorations, always_invoice, none.
            collection_method: New collection method.
            cancel_at_period_end: Whether to cancel at period end.
            metadata: Replaces existing metadata.

        Returns:
            Updated Subscription object as dict.
        """
        sub = self._get_subscription(subscription_id)
        if not sub:
            raise ValueError("SUBSCRIPTION_NOT_FOUND")
        if self._is_terminal_status(sub.status):
            raise ValueError("SUBSCRIPTION_TERMINAL")

        now_ts = self._now_ts()
        now_str = self._now_str()

        # Handle trial_end
        if trial_end is not None:
            if trial_end == "now":
                if sub.trial_end and sub.status == "trialing":
                    sub.trial_end = now_ts
                    sub.status = "active" if sub.default_payment_method else "paused"
            else:
                try:
                    te = int(trial_end)
                except ValueError:
                    raise ValueError("INVALID_TRIAL_END")
                sub.trial_end = te

        # Handle collection_method
        if collection_method is not None:
            sub.collection_method = collection_method

        # Handle cancel_at_period_end
        if cancel_at_period_end is not None:
            sub.cancel_at_period_end = cancel_at_period_end

        if default_payment_method is not None:
            sub.default_payment_method = default_payment_method

        # Handle metadata
        if metadata is not None:
            sub.metadata = metadata

        # Handle items change (triggers proration)
        if items is not None:
            current_items = self._get_items_for_subscription(subscription_id)

            # Accumulate proration line items across all item changes
            proration_lines = []

            for item_change in items:
                item_id = item_change.get("item_id")
                plan_id = item_change.get("plan_id")
                new_quantity = item_change.get("quantity")

                if item_id:
                    # Update existing item
                    existing = self.config.subscription_items.get(item_id)
                    if not existing or existing.subscription_id != subscription_id:
                        raise ValueError("ITEM_NOT_FOUND")
                    if new_quantity is not None:
                        if new_quantity < 0:
                            raise ValueError("INVALID_QUANTITY")

                    # Compute proration BEFORE mutating quantity
                    if proration_behavior != "none":
                        old_plan = self._get_plan(existing.plan_id)
                        if old_plan:
                            period_sec = existing.current_period_end - existing.current_period_start
                            remain_sec = existing.current_period_end - now_ts
                            if period_sec > 0:
                                old_qty = existing.quantity
                                new_qty = new_quantity if new_quantity is not None else old_qty
                                new_pid = plan_id or existing.plan_id
                                new_plan = self._get_plan(new_pid)
                                if new_plan:
                                    old_amt = self._compute_item_amount(old_plan, old_qty)
                                    new_amt = self._compute_item_amount(new_plan, new_qty)
                                    credit = -int(old_amt * remain_sec / period_sec)
                                    charge = int(new_amt * remain_sec / period_sec)
                                    net = charge + credit
                                    if net != 0:
                                        proration_lines.append({
                                            "amount": net,
                                            "description": f"Proration: {old_plan.nickname or old_plan.plan_id} \u2192 {new_plan.nickname or new_plan.plan_id}",
                                        })

                    # Now safe to update quantity
                    if new_quantity is not None:
                        existing.quantity = new_quantity
                elif plan_id:
                    # Add new item
                    if len(current_items) >= 20:
                        raise ValueError("ITEM_LIMIT_EXCEEDED")
                    plan = self._get_plan(plan_id)
                    if not plan:
                        raise ValueError("PLAN_NOT_FOUND")
                    addon_id = item_change.get("addon_id")
                    qty = item_change.get("quantity", 1)
                    if plan.usage_type == "metered":
                        qty = 0

                    # Proration for adding new item (charge for remaining time)
                    if proration_behavior != "none":
                        period_sec = sub.current_period_end - sub.current_period_start
                        remain_sec = sub.current_period_end - now_ts
                        if period_sec > 0:
                            new_amt = self._compute_item_amount(plan, qty)
                            charge = int(new_amt * remain_sec / period_sec)
                            if charge > 0:
                                proration_lines.append({
                                    "amount": charge,
                                    "description": f"Proration for new {plan.nickname or plan.plan_id}",
                                })

                    si_id = self._next_id("si_")
                    si = SubscriptionItem(
                        item_id=si_id,
                        subscription_id=subscription_id,
                        plan_id=plan_id,
                        addon_id=addon_id,
                        quantity=qty,
                        current_period_start=sub.current_period_start,
                        current_period_end=sub.current_period_end,
                        created_at=now_str,
                    )
                    self.config.subscription_items[si_id] = si
                    current_items.append(si)

            # Build proration invoice(s) from accumulated lines
            if proration_lines:
                line_items_data = []
                for pr in proration_lines:
                    line_items_data.append({
                        "description": pr["description"],
                        "amount": pr["amount"],
                        "currency": sub.currency,
                        "quantity": 1,
                        "unit_amount": pr["amount"],
                        "period_start": sub.current_period_start,
                        "period_end": sub.current_period_end,
                        "is_proration": True,
                        "is_discountable": False,
                        "plan_id": None,
                        "subscription_item_id": None,
                        "type": "proration",
                    })
                if proration_behavior == "always_invoice":
                    inv = self._create_invoice(
                        customer_id=sub.customer_id,
                        subscription_id=subscription_id,
                        billing_reason="subscription_update",
                        period_start=sub.current_period_start,
                        period_end=sub.current_period_end,
                        collection_method=sub.collection_method,
                        auto_advance=False,
                        line_items_data=line_items_data,
                        subscription=sub,
                    )
                    self._finalize_invoice(inv)
                    if inv.amount_due < 0:
                        inv.status = "paid"
                        inv.amount_paid = 0
                        inv.amount_remaining = 0
                        inv.paid_at = now_ts
                else:
                    # create_prorations: store pending for next invoice
                    pending = self.config.pending_prorations.get(subscription_id, [])
                    pending.extend(line_items_data)
                    self.config.pending_prorations[subscription_id] = pending

        # Handle coupon change
        if coupon_ids is not None:
            # Remove existing discounts for this subscription
            for d in list(self.config.discounts.values()):
                if d.subscription_id == subscription_id:
                    self.config.discounts.pop(d.discount_id, None)

            # Apply new coupons
            for cid in coupon_ids:
                coup = self.config.coupons.get(cid)
                if not coup:
                    raise ValueError("INVALID_COUPON")
                err = self._validate_coupon_for_subscription(coup, sub)
                if err:
                    raise ValueError(err)
                coup.times_redeemed += 1
                disc_id = self._next_id("di_")
                disc = Discount(
                    discount_id=disc_id,
                    coupon_id=cid,
                    customer_id=sub.customer_id,
                    subscription_id=subscription_id,
                    start_date=now_ts,
                    coupon_snapshot={
                        "percent_off": coup.percent_off,
                        "amount_off": coup.amount_off,
                        "currency": coup.currency,
                        "duration": coup.duration,
                        "duration_in_months": coup.duration_in_months,
                    },
                )
                self.config.discounts[disc_id] = disc

        return sub.model_dump()

    @tool
    def cancel_subscription(self, subscription_id: str, cancel_at_period_end: bool = False,
                            proration_behavior: str = "create_prorations",
                            metadata: Optional[Dict[str, str]] = None) -> dict:
        """Cancels a subscription.

        Args:
            subscription_id: Subscription ID.
            cancel_at_period_end: If true, cancel at period end; if false, cancel now.
            proration_behavior: Proration behavior for immediate cancel.
            metadata: Additional metadata.

        Returns:
            Updated Subscription object as dict.
        """
        sub = self._get_subscription(subscription_id)
        if not sub:
            raise ValueError("SUBSCRIPTION_NOT_FOUND")
        if sub.status == "canceled":
            raise ValueError("SUBSCRIPTION_ALREADY_CANCELED")

        now_ts = self._now_ts()

        if cancel_at_period_end:
            sub.cancel_at_period_end = True
        else:
            # Immediate cancel with proration
            if proration_behavior != "none":
                items = self._get_items_for_subscription(subscription_id)
                proration_lines = []
                for si in items:
                    plan = self._get_plan(si.plan_id)
                    if not plan:
                        continue
                    period_seconds = si.current_period_end - si.current_period_start
                    remaining_seconds = si.current_period_end - now_ts
                    if period_seconds > 0:
                        amount = self._compute_item_amount(plan, si.quantity)
                        credit = -int(amount * remaining_seconds / period_seconds)
                        if credit < 0:
                            proration_lines.append({
                                "description": f"Credit for unused {plan.nickname or plan.plan_id}",
                                "amount": credit,
                                "currency": sub.currency,
                                "quantity": 1,
                                "unit_amount": credit,
                                "period_start": now_ts,
                                "period_end": si.current_period_end,
                                "is_proration": True,
                                "is_discountable": False,
                                "plan_id": plan.plan_id,
                                "subscription_item_id": si.item_id,
                                "type": "proration",
                            })

                if proration_lines and proration_behavior == "always_invoice":
                    inv = self._create_invoice(
                        customer_id=sub.customer_id,
                        subscription_id=subscription_id,
                        billing_reason="subscription_update",
                        period_start=sub.current_period_start,
                        period_end=sub.current_period_end,
                        collection_method=sub.collection_method,
                        auto_advance=False,
                        line_items_data=proration_lines,
                        subscription=sub,
                    )
                    self._finalize_invoice(inv)

            sub.status = "canceled"
            sub.canceled_at = now_ts
            sub.ended_at = now_ts

        if metadata:
            sub.metadata.update(metadata)

        return sub.model_dump()

    @tool
    def retrieve_subscription(self, subscription_id: str) -> dict:
        """Retrieves a single Subscription with its items.

        Args:
            subscription_id: Subscription ID.

        Returns:
            Subscription object as dict with items.
        """
        sub = self._get_subscription(subscription_id)
        if not sub:
            raise ValueError("SUBSCRIPTION_NOT_FOUND")
        result = sub.model_dump()
        result["items"] = [si.model_dump() for si in self._get_items_for_subscription(subscription_id)]
        return result

    @tool
    def list_subscriptions(self, customer_id: Optional[str] = None, status: Optional[str] = None,
                           plan_id: Optional[str] = None, limit: int = 20,
                           starting_after: Optional[str] = None) -> list:
        """Lists subscriptions with optional filters.

        Args:
            customer_id: Filter by customer.
            status: Filter by status.
            plan_id: Filter by plan (via items).
            limit: Max items (1-100).
            starting_after: Cursor (subscription_id).

        Returns:
            List of Subscription dicts.
        """
        items = list(self.config.subscriptions.values())
        if customer_id is not None:
            items = [s for s in items if s.customer_id == customer_id]
        if status is not None:
            items = [s for s in items if s.status == status]
        if plan_id is not None:
            matching_ids = set(si.subscription_id for si in self.config.subscription_items.values() if si.plan_id == plan_id)
            items = [s for s in items if s.subscription_id in matching_ids]

        items.sort(key=lambda s: s.subscription_id)

        if starting_after:
            idx = 0
            for i, s in enumerate(items):
                if s.subscription_id == starting_after:
                    idx = i + 1
                    break
            items = items[idx:]

        limit = max(1, min(limit, 100))
        return [s.model_dump() for s in items[:limit]]

    @tool
    def add_subscription_item(self, subscription_id: str, plan_id: str,
                              addon_id: Optional[str] = None, quantity: int = 1,
                              proration_behavior: str = "create_prorations") -> dict:
        """Adds a new item to an existing subscription.

        Args:
            subscription_id: Subscription ID.
            plan_id: Plan ID.
            addon_id: Add-on ID (optional).
            quantity: Quantity for new item.
            proration_behavior: create_prorations, always_invoice, none.

        Returns:
            Updated Subscription object as dict.
        """
        sub = self._get_subscription(subscription_id)
        if not sub:
            raise ValueError("SUBSCRIPTION_NOT_FOUND")
        if self._is_terminal_status(sub.status):
            raise ValueError("SUBSCRIPTION_TERMINAL")

        current_items = self._get_items_for_subscription(subscription_id)
        if len(current_items) >= 20:
            raise ValueError("ITEM_LIMIT_EXCEEDED")

        plan = self._get_plan(plan_id)
        if not plan:
            raise ValueError("PLAN_NOT_FOUND")

        now_str = self._now_str()
        si_id = self._next_id("si_")
        qty = 0 if plan.usage_type == "metered" else quantity

        si = SubscriptionItem(
            item_id=si_id,
            subscription_id=subscription_id,
            plan_id=plan_id,
            addon_id=addon_id,
            quantity=qty,
            current_period_start=sub.current_period_start,
            current_period_end=sub.current_period_end,
            created_at=now_str,
        )
        self.config.subscription_items[si_id] = si

        # Proration
        if proration_behavior != "none":
            now_ts = self._now_ts()
            new_amount = self._compute_item_amount(plan, qty)
            period_seconds = sub.current_period_end - sub.current_period_start
            remaining_seconds = sub.current_period_end - now_ts
            if period_seconds > 0:
                charge = int(new_amount * remaining_seconds / period_seconds)
                if charge > 0:
                    pr_line = {
                        "description": f"Proration for new {plan.nickname or plan.plan_id}",
                        "amount": charge,
                        "currency": sub.currency,
                        "quantity": 1,
                        "unit_amount": charge,
                        "period_start": now_ts,
                        "period_end": sub.current_period_end,
                        "is_proration": True,
                        "is_discountable": False,
                        "plan_id": plan_id,
                        "subscription_item_id": si_id,
                        "type": "proration",
                    }
                    if proration_behavior == "always_invoice":
                        inv = self._create_invoice(
                            customer_id=sub.customer_id,
                            subscription_id=subscription_id,
                            billing_reason="subscription_update",
                            period_start=sub.current_period_start,
                            period_end=sub.current_period_end,
                            collection_method=sub.collection_method,
                            auto_advance=False,
                            line_items_data=[pr_line],
                            subscription=sub,
                        )
                        self._finalize_invoice(inv)
                    else:
                        # create_prorations: store pending for next invoice
                        pending = self.config.pending_prorations.get(subscription_id, [])
                        pending.append(pr_line)
                        self.config.pending_prorations[subscription_id] = pending

        return sub.model_dump()

    @tool
    def update_subscription_item(self, item_id: str, quantity: Optional[int] = None,
                                 proration_behavior: str = "create_prorations") -> dict:
        """Changes quantity on an existing subscription item.

        Args:
            item_id: SubscriptionItem ID.
            quantity: New quantity.
            proration_behavior: create_prorations, always_invoice, none.

        Returns:
            Updated Subscription object as dict.
        """
        si = self.config.subscription_items.get(item_id)
        if not si:
            raise ValueError("ITEM_NOT_FOUND")

        sub = self._get_subscription(si.subscription_id)
        if not sub:
            raise ValueError("SUBSCRIPTION_NOT_FOUND")

        if quantity is not None:
            if quantity < 0:
                raise ValueError("INVALID_QUANTITY")
            old_qty = si.quantity
            si.quantity = quantity

            # Proration
            if proration_behavior != "none" and old_qty != quantity:
                now_ts = self._now_ts()
                plan = self._get_plan(si.plan_id)
                if plan:
                    old_amount = self._compute_item_amount(plan, old_qty)
                    new_amount = self._compute_item_amount(plan, quantity)
                    period_seconds = si.current_period_end - si.current_period_start
                    remaining_seconds = si.current_period_end - now_ts
                    if period_seconds > 0:
                        credit = -int(old_amount * remaining_seconds / period_seconds)
                        charge = int(new_amount * remaining_seconds / period_seconds)
                        net = charge + credit
                        if net != 0:
                            pr_line = {
                                "description": f"Proration for {plan.nickname or plan.plan_id} qty change",
                                "amount": net,
                                "currency": sub.currency,
                                "quantity": 1,
                                "unit_amount": net,
                                "period_start": now_ts,
                                "period_end": si.current_period_end,
                                "is_proration": True,
                                "is_discountable": False,
                                "plan_id": si.plan_id,
                                "subscription_item_id": item_id,
                                "type": "proration",
                            }
                            if proration_behavior == "always_invoice":
                                inv = self._create_invoice(
                                    customer_id=sub.customer_id,
                                    subscription_id=si.subscription_id,
                                    billing_reason="subscription_update",
                                    period_start=sub.current_period_start,
                                    period_end=sub.current_period_end,
                                    collection_method=sub.collection_method,
                                    auto_advance=False,
                                    line_items_data=[pr_line],
                                    subscription=sub,
                                )
                                self._finalize_invoice(inv)
                            else:
                                # create_prorations: store pending for next invoice
                                pending = self.config.pending_prorations.get(si.subscription_id, [])
                                pending.append(pr_line)
                                self.config.pending_prorations[si.subscription_id] = pending

        return sub.model_dump()

    @tool
    def remove_subscription_item(self, item_id: str,
                                 proration_behavior: str = "create_prorations") -> dict:
        """Removes a subscription item.

        Args:
            item_id: SubscriptionItem ID.
            proration_behavior: create_prorations, always_invoice, none.

        Returns:
            Updated Subscription object as dict.
        """
        si = self.config.subscription_items.get(item_id)
        if not si:
            raise ValueError("ITEM_NOT_FOUND")

        sub = self._get_subscription(si.subscription_id)
        if not sub:
            raise ValueError("SUBSCRIPTION_NOT_FOUND")

        current_items = self._get_items_for_subscription(si.subscription_id)
        if len(current_items) <= 1:
            raise ValueError("LAST_ITEM")

        # Proration credit (computed BEFORE removing the item)
        if proration_behavior != "none":
            now_ts = self._now_ts()
            plan = self._get_plan(si.plan_id)
            if plan:
                amount = self._compute_item_amount(plan, si.quantity)
                period_seconds = si.current_period_end - si.current_period_start
                remaining_seconds = si.current_period_end - now_ts
                if period_seconds > 0:
                    credit = -int(amount * remaining_seconds / period_seconds)
                    if credit < 0:
                        pr_line = {
                            "description": f"Credit for removed {plan.nickname or plan.plan_id}",
                            "amount": credit,
                            "currency": sub.currency,
                            "quantity": 1,
                            "unit_amount": credit,
                            "period_start": now_ts,
                            "period_end": si.current_period_end,
                            "is_proration": True,
                            "is_discountable": False,
                            "plan_id": si.plan_id,
                            "subscription_item_id": item_id,
                            "type": "proration",
                        }
                        if proration_behavior == "always_invoice":
                            inv = self._create_invoice(
                                customer_id=sub.customer_id,
                                subscription_id=si.subscription_id,
                                billing_reason="subscription_update",
                                period_start=sub.current_period_start,
                                period_end=sub.current_period_end,
                                collection_method=sub.collection_method,
                                auto_advance=False,
                                line_items_data=[pr_line],
                                subscription=sub,
                            )
                            self._finalize_invoice(inv)
                        else:
                            # create_prorations: store pending for next invoice
                            pending = self.config.pending_prorations.get(si.subscription_id, [])
                            pending.append(pr_line)
                            self.config.pending_prorations[si.subscription_id] = pending

        # Remove the item
        self.config.subscription_items.pop(item_id, None)

        return sub.model_dump()

    @tool
    def create_usage_record(self, subscription_item_id: str, quantity: int,
                            timestamp: Optional[int] = None,
                            action: str = "increment") -> dict:
        """Records usage for a metered subscription item.

        Args:
            subscription_item_id: SubscriptionItem ID.
            quantity: Usage quantity.
            timestamp: Unix timestamp (default now).
            action: increment or set.

        Returns:
            UsageRecord object as dict.
        """
        si = self.config.subscription_items.get(subscription_item_id)
        if not si:
            raise ValueError("ITEM_NOT_FOUND")

        plan = self._get_plan(si.plan_id)
        if not plan or plan.usage_type != "metered":
            raise ValueError("ITEM_NOT_METERED")

        sub = self._get_subscription(si.subscription_id)
        if not sub or sub.status not in ("active", "trialing"):
            raise ValueError("SUBSCRIPTION_NOT_ACTIVE")

        ts = timestamp if timestamp is not None else self._now_ts()
        if ts < si.current_period_start or ts > si.current_period_end:
            raise ValueError("TIMESTAMP_OUTSIDE_PERIOD")

        now_str = self._now_str()
        record_id = self._next_id("mbur_")
        record = UsageRecord(
            record_id=record_id,
            subscription_item_id=subscription_item_id,
            quantity=quantity,
            timestamp=ts,
            action=action,
            created_at=now_str,
        )
        self.config.usage_records[record_id] = record
        return record.model_dump()

    @tool
    def get_usage_summary(self, subscription_item_id: str) -> dict:
        """Returns total usage for a metered subscription item in the current period.

        Args:
            subscription_item_id: SubscriptionItem ID.

        Returns:
            Dict with total_quantity, records_count, period_start, period_end.
        """
        si = self.config.subscription_items.get(subscription_item_id)
        if not si:
            raise ValueError("ITEM_NOT_FOUND")

        plan = self._get_plan(si.plan_id)
        if not plan or plan.usage_type != "metered":
            raise ValueError("ITEM_NOT_METERED")

        records = []
        for ur in self.config.usage_records.values():
            if ur.subscription_item_id == subscription_item_id and si.current_period_start <= ur.timestamp <= si.current_period_end:
                records.append(ur)
        records.sort(key=lambda r: r.timestamp)
        total_qty = 0
        for r in records:
            if r.action == "set":
                total_qty = r.quantity
            else:
                total_qty += r.quantity
        records_count = len(records)

        return {
            "total_quantity": total_qty,
            "records_count": records_count,
            "period_start": si.current_period_start,
            "period_end": si.current_period_end,
        }

    @tool
    def preview_invoice(self, customer_id: Optional[str] = None,
                        subscription_id: Optional[str] = None,
                        items: Optional[list] = None,
                        coupon_ids: Optional[list] = None,
                        proration_date: Optional[int] = None) -> dict:
        """Previews the upcoming invoice, optionally simulating changes.

        Args:
            customer_id: Customer ID.
            subscription_id: Subscription ID.
            items: Simulated item changes.
            coupon_ids: Simulated coupon set.
            proration_date: Unix timestamp for proration anchor.

        Returns:
            Invoice object (prefixed 'upcoming_in_') as dict.
        """
        if subscription_id:
            sub = self._get_subscription(subscription_id)
            if not sub:
                raise ValueError("SUBSCRIPTION_NOT_FOUND")
            customer_id = sub.customer_id
        elif customer_id:
            cust = self._get_customer(customer_id)
            if not cust:
                raise ValueError("CUSTOMER_NOT_FOUND")
        else:
            raise ValueError("Either customer_id or subscription_id required")

        preview_id = "upcoming_" + self._next_id("in_")
        now_ts = self._now_ts()
        now_str = self._now_str()

        # Determine period
        if subscription_id:
            sub = self._get_subscription(subscription_id)
            period_start = sub.current_period_start if sub else now_ts
            period_end = sub.current_period_end if sub else (now_ts + 2592000)
        else:
            period_start = now_ts
            period_end = now_ts + 2592000

        # Build line items from subscription items
        line_items_data = []
        if subscription_id and not items:
            sub_items = self._get_items_for_subscription(subscription_id)
            line_items_data = self._generate_period_line_items(
                sub, sub_items, period_start, period_end
            )

        # Compute totals
        subtotal = sum(li.get("amount", 0) for li in line_items_data)

        # Apply discounts if coupon_ids provided
        total_discounts = 0
        if coupon_ids:
            discountable_amount = sum(li["amount"] for li in line_items_data
                                      if li.get("is_discountable", True) and li["amount"] > 0)
            for cid in coupon_ids:
                coup = self.config.coupons.get(cid)
                if not coup:
                    continue
                if coup.percent_off is not None:
                    disc_amt = int(discountable_amount * coup.percent_off / 100)
                elif coup.amount_off is not None:
                    disc_amt = min(coup.amount_off, discountable_amount)
                else:
                    continue
                total_discounts += disc_amt

        total = subtotal - total_discounts

        inv = Invoice(
            invoice_id=preview_id,
            customer_id=customer_id or "",
            subscription_id=subscription_id,
            status="draft",
            number="upcoming",
            currency="usd",
            subtotal=subtotal,
            total_discounts=total_discounts,
            total=total,
            amount_due=total,
            amount_remaining=total,
            billing_reason="subscription_cycle",
            period_start=period_start,
            period_end=period_end,
            created_at=now_str,
        )
        result = inv.model_dump()
        result["line_items"] = line_items_data
        return result

    @tool
    def finalize_invoice(self, invoice_id: str) -> dict:
        """Finalizes a draft invoice, transitioning it to 'open'.

        Args:
            invoice_id: Invoice ID.

        Returns:
            Updated Invoice object as dict.
        """
        invoice = self.config.invoices.get(invoice_id)
        if not invoice:
            raise ValueError("INVOICE_NOT_FOUND")
        if invoice.status != "draft":
            raise ValueError("INVOICE_NOT_DRAFT")

        self._finalize_invoice(invoice)
        return invoice.model_dump()

    @tool
    def pay_invoice(self, invoice_id: str) -> dict:
        """Attempts to pay an open invoice.

        Args:
            invoice_id: Invoice ID.

        Returns:
            Updated Invoice object as dict.
        """
        invoice = self.config.invoices.get(invoice_id)
        if not invoice:
            raise ValueError("INVOICE_NOT_FOUND")
        if invoice.status == "paid":
            raise ValueError("INVOICE_ALREADY_PAID")
        if invoice.status != "open":
            raise ValueError("INVOICE_NOT_OPEN")
        if invoice.amount_due <= 0:
            invoice.status = "paid"
            invoice.amount_paid = 0
            invoice.amount_remaining = 0
            invoice.paid_at = self._now_ts()
            return invoice.model_dump()

        result = self._try_process_payment(invoice)
        if result == "failure":
            raise ValueError("PAYMENT_FAILED")

        return invoice.model_dump()

    @tool
    def void_invoice(self, invoice_id: str) -> dict:
        """Voids an open invoice.

        Args:
            invoice_id: Invoice ID.

        Returns:
            Updated Invoice object as dict.
        """
        invoice = self.config.invoices.get(invoice_id)
        if not invoice:
            raise ValueError("INVOICE_NOT_FOUND")
        if invoice.status == "paid":
            raise ValueError("INVOICE_ALREADY_PAID")
        if invoice.status != "open":
            raise ValueError("INVOICE_NOT_OPEN")

        invoice.status = "void"
        invoice.voided_at = self._now_ts()
        return invoice.model_dump()

    @tool
    def retrieve_invoice(self, invoice_id: str) -> dict:
        """Retrieves a single Invoice with its line items.

        Args:
            invoice_id: Invoice ID.

        Returns:
            Invoice object as dict with line_items.
        """
        invoice = self.config.invoices.get(invoice_id)
        if not invoice:
            raise ValueError("INVOICE_NOT_FOUND")

        result = invoice.model_dump()
        line_items = [li.model_dump() for li in self.config.invoice_line_items.values()
                      if li.invoice_id == invoice_id]
        result["line_items"] = line_items
        return result

    @tool
    def list_invoices(self, customer_id: Optional[str] = None,
                      subscription_id: Optional[str] = None,
                      status: Optional[str] = None,
                      date_from: Optional[str] = None,
                      date_to: Optional[str] = None,
                      limit: int = 20,
                      starting_after: Optional[str] = None) -> list:
        """Lists invoices with filters.

        Args:
            customer_id: Filter by customer.
            subscription_id: Filter by subscription.
            status: Filter by status.
            date_from: Start date (ISO 8601).
            date_to: End date (ISO 8601).
            limit: Max items (1-100).
            starting_after: Cursor (invoice_id).

        Returns:
            List of Invoice dicts.
        """
        items = list(self.config.invoices.values())
        if customer_id is not None:
            items = [inv for inv in items if inv.customer_id == customer_id]
        if subscription_id is not None:
            items = [inv for inv in items if inv.subscription_id == subscription_id]
        if status is not None:
            items = [inv for inv in items if inv.status == status]

        items.sort(key=lambda inv: inv.invoice_id)

        if starting_after:
            idx = 0
            for i, inv in enumerate(items):
                if inv.invoice_id == starting_after:
                    idx = i + 1
                    break
            items = items[idx:]

        limit = max(1, min(limit, 100))
        return [inv.model_dump() for inv in items[:limit]]

    @tool
    def list_discounts(self, customer_id: Optional[str] = None,
                       subscription_id: Optional[str] = None) -> list:
        """Lists discounts with optional filtering.

        Args:
            customer_id: Filter by customer.
            subscription_id: Filter by subscription.

        Returns:
            List of Discount dicts.
        """
        items = list(self.config.discounts.values())
        if customer_id is not None:
            items = [d for d in items if d.customer_id == customer_id]
        if subscription_id is not None:
            items = [d for d in items if d.subscription_id == subscription_id]
        items.sort(key=lambda d: d.discount_id)
        return [d.model_dump() for d in items]

    @tool
    def apply_coupon_to_subscription(self, subscription_id: str, coupon_id: str) -> dict:
        """Applies a coupon to a subscription.

        Args:
            subscription_id: Subscription ID.
            coupon_id: Coupon ID.

        Returns:
            Discount object as dict.
        """
        sub = self._get_subscription(subscription_id)
        if not sub:
            raise ValueError("SUBSCRIPTION_NOT_FOUND")

        coup = self.config.coupons.get(coupon_id)
        if not coup:
            raise ValueError("COUPON_NOT_FOUND")

        # Check already applied
        for d in self.config.discounts.values():
            if d.subscription_id == subscription_id and d.coupon_id == coupon_id:
                raise ValueError("COUPON_ALREADY_APPLIED")

        err = self._validate_coupon_for_subscription(coup, sub)
        if err:
            raise ValueError(err)

        coup.times_redeemed += 1
        now_ts = self._now_ts()
        disc_id = self._next_id("di_")
        disc = Discount(
            discount_id=disc_id,
            coupon_id=coupon_id,
            customer_id=sub.customer_id,
            subscription_id=subscription_id,
            start_date=now_ts,
            coupon_snapshot={
                "percent_off": coup.percent_off,
                "amount_off": coup.amount_off,
                "currency": coup.currency,
                "duration": coup.duration,
                "duration_in_months": coup.duration_in_months,
            },
        )
        self.config.discounts[disc_id] = disc
        return disc.model_dump()

    @tool
    def remove_coupon_from_subscription(self, subscription_id: str, discount_id: str) -> dict:
        """Removes a discount from a subscription.

        Args:
            subscription_id: Subscription ID.
            discount_id: Discount ID to remove.

        Returns:
            Success message.
        """
        sub = self._get_subscription(subscription_id)
        if not sub:
            raise ValueError("SUBSCRIPTION_NOT_FOUND")

        disc = self.config.discounts.get(discount_id)
        if not disc or disc.subscription_id != subscription_id:
            raise ValueError("DISCOUNT_NOT_FOUND")

        self.config.discounts.pop(discount_id, None)
        return {"status": "removed", "discount_id": discount_id}

    @tool
    def get_dunning_attempts(self, invoice_id: str) -> list:
        """Gets the dunning retry history for an invoice.

        Args:
            invoice_id: Invoice ID.

        Returns:
            List of DunningAttempt dicts.
        """
        invoice = self.config.invoices.get(invoice_id)
        if not invoice:
            raise ValueError("INVOICE_NOT_FOUND")

        attempts = [a for a in self.config.dunning_attempts.values() if a.invoice_id == invoice_id]
        attempts.sort(key=lambda a: a.attempt_number)
        return [a.model_dump() for a in attempts]

    @tool
    def retry_invoice(self, invoice_id: str) -> dict:
        """Manually triggers a retry attempt for a past_due invoice.

        Args:
            invoice_id: Invoice ID.

        Returns:
            DunningAttempt object as dict.
        """
        invoice = self.config.invoices.get(invoice_id)
        if not invoice:
            raise ValueError("INVOICE_NOT_FOUND")

        if invoice.status != "open":
            raise ValueError("INVOICE_NOT_PAST_DUE")

        # Check existing attempts
        existing = [a for a in self.config.dunning_attempts.values() if a.invoice_id == invoice_id]
        if len(existing) >= 4:
            raise ValueError("MAX_RETRIES_EXCEEDED")

        now_ts = self._now_ts()
        attempt_number = len(existing) + 1
        attempt_id = self._next_id("dun_")

        attempt = DunningAttempt(
            attempt_id=attempt_id,
            invoice_id=invoice_id,
            subscription_id=invoice.subscription_id or "",
            attempt_number=attempt_number,
            status="pending",
            scheduled_at=now_ts,
            attempted_at=now_ts,
            created_at=self._now_str(),
        )

        # Simulate payment attempt
        if self._payment_succeeds(invoice_id + "_retry_" + str(attempt_number)):
            attempt.status = "succeeded"
            invoice.status = "paid"
            invoice.amount_paid = invoice.amount_due
            invoice.amount_remaining = 0
            invoice.paid_at = now_ts

            if invoice.subscription_id:
                sub = self._get_subscription(invoice.subscription_id)
                if sub and sub.status == "past_due":
                    sub.status = "active"
        else:
            attempt.status = "failed"
            attempt.error_code = "card_declined"

            # If this was the last attempt, transition subscription to unpaid
            if attempt_number >= 4:
                if invoice.subscription_id:
                    sub = self._get_subscription(invoice.subscription_id)
                    if sub:
                        sub.status = "unpaid"
                        sub.canceled_at = now_ts
                        sub.ended_at = now_ts

        self.config.dunning_attempts[attempt_id] = attempt
        return attempt.model_dump()

    @tool
    def advance_time(self, subscription_id: Optional[str] = None, days: int = 1,
                     process_events: bool = True) -> dict:
        """Simulates time passing, triggering billing cycle events.

        Args:
            subscription_id: Specific subscription to advance.
            days: Number of days to advance (1-365).
            process_events: Whether to process billing events.

        Returns:
            Summary of changes.
        """
        if days < 1 or days > 365:
            raise ValueError("days must be 1-365")

        now_ts = self._now_ts()
        new_ts = now_ts + days * 86400
        self.config.current_time = new_ts

        events_processed = []

        if process_events:
            # Expire incomplete subscriptions (unpaid for > 1 day)
            for sub in list(self.config.subscriptions.values()):
                if sub.status == "incomplete" and days >= 1:
                    sub.status = "incomplete_expired"
                    sub.ended_at = self._now_ts()
                    events_processed.append(f"Subscription {sub.subscription_id} expired (incomplete)")

            # Process subscriptions
            subs_to_check = []
            if subscription_id:
                sub = self._get_subscription(subscription_id)
                if sub:
                    subs_to_check = [sub]
            else:
                subs_to_check = list(self.config.subscriptions.values())

            for sub in subs_to_check:
                # Check trial endings
                if sub.status == "trialing" and sub.trial_end and new_ts >= sub.trial_end:
                    if sub.default_payment_method:
                        sub.status = "active"
                        # Generate first real invoice
                        items = self._get_items_for_subscription(sub.subscription_id)
                        line_items = self._generate_period_line_items(sub, items, sub.trial_end, sub.current_period_end)
                        inv = self._create_invoice(
                            customer_id=sub.customer_id,
                            subscription_id=sub.subscription_id,
                            billing_reason="subscription_cycle",
                            period_start=sub.trial_end,
                            period_end=sub.current_period_end,
                            collection_method=sub.collection_method,
                            auto_advance=(sub.collection_method == "charge_automatically"),
                            line_items_data=line_items,
                            subscription=sub,
                        )
                        sub.latest_invoice_id = inv.invoice_id
                        if sub.collection_method == "charge_automatically":
                            self._finalize_invoice(inv)
                        events_processed.append(f"Trial ended for {sub.subscription_id}")
                    else:
                        sub.status = "paused"
                        events_processed.append(f"Trial ended, no payment method - paused {sub.subscription_id}")

                # Check billing cycles
                if sub.status in ("active", "trialing") and new_ts >= sub.current_period_end:
                    # Generate renewal invoice
                    old_start = sub.current_period_start
                    old_end = sub.current_period_end
                    new_start = old_end
                    plan = None
                    items = self._get_items_for_subscription(sub.subscription_id)
                    if items:
                        first_item = items[0]
                        plan = self._get_plan(first_item.plan_id)

                    if plan:
                        new_end = new_start + self._seconds_in_interval(plan.interval, plan.interval_count)
                    else:
                        new_end = new_start + 2592000

                    sub.current_period_start = new_start
                    sub.current_period_end = new_end

                    # Update items' periods
                    for si in items:
                        si.current_period_start = new_start
                        si.current_period_end = new_end

                    # Check cancel_at_period_end
                    if sub.cancel_at_period_end:
                        sub.status = "canceled"
                        sub.canceled_at = new_ts
                        sub.ended_at = new_ts
                        events_processed.append(f"Subscription {sub.subscription_id} canceled at period end")
                        continue

                    # Include pending prorations
                    pending = self.config.pending_prorations.pop(sub.subscription_id, [])
                    line_items = self._generate_period_line_items(sub, items, new_start, new_end)
                    line_items.extend(pending)

                    inv = self._create_invoice(
                        customer_id=sub.customer_id,
                        subscription_id=sub.subscription_id,
                        billing_reason="subscription_cycle",
                        period_start=new_start,
                        period_end=new_end,
                        collection_method=sub.collection_method,
                        auto_advance=(sub.collection_method == "charge_automatically"),
                        line_items_data=line_items,
                        subscription=sub,
                    )
                    sub.latest_invoice_id = inv.invoice_id

                    if sub.collection_method == "charge_automatically":
                        self._finalize_invoice(inv)

                    # Handle coupon duration expiry
                    for d in list(self.config.discounts.values()):
                        if d.subscription_id == sub.subscription_id:
                            coup = self.config.coupons.get(d.coupon_id)
                            if not coup:
                                continue
                            if coup.duration == "once":
                                self.config.discounts.pop(d.discount_id, None)
                            elif coup.duration == "repeating" and coup.duration_in_months:
                                # Count billing cycles elapsed (all invoices regardless of status)
                                cycle_count = sum(
                                    1 for inv in self.config.invoices.values()
                                    if inv.subscription_id == sub.subscription_id
                                    and inv.billing_reason == "subscription_cycle"
                                )
                                if cycle_count >= coup.duration_in_months:
                                    self.config.discounts.pop(d.discount_id, None)

                    events_processed.append(f"Billing cycle for {sub.subscription_id}")

                # Check dunning
                if sub.status == "past_due":
                    for attempt in list(self.config.dunning_attempts.values()):
                        if attempt.subscription_id == sub.subscription_id and attempt.status == "pending" and new_ts >= attempt.scheduled_at:
                            # Execute dunning attempt
                            attempt.attempted_at = new_ts
                            invoice = self.config.invoices.get(attempt.invoice_id)
                            if invoice and self._payment_succeeds(invoice.invoice_id + "_dun_" + str(attempt.attempt_number)):
                                attempt.status = "succeeded"
                                invoice.status = "paid"
                                invoice.amount_paid = invoice.amount_due
                                invoice.amount_remaining = 0
                                invoice.paid_at = new_ts
                                sub.status = "active"
                                events_processed.append(f"Dunning succeeded for {sub.subscription_id} (attempt {attempt.attempt_number})")
                            else:
                                attempt.status = "failed"
                                attempt.error_code = "card_declined"
                                events_processed.append(f"Dunning failed for {sub.subscription_id} (attempt {attempt.attempt_number})")

                                if attempt.attempt_number >= 4:
                                    sub.status = "unpaid"
                                    sub.ended_at = new_ts
                                    events_processed.append(f"Subscription {sub.subscription_id} marked unpaid after max dunning")

        return {
            "advanced_days": days,
            "new_time": new_ts,
            "events_processed": events_processed,
        }


TOOL_CLASS = SubscriptionManagement