"""
SubscriptionManagement — A Stripe Billing-inspired subscription management platform.

Domain: finance
"""
import re
import random
from copy import deepcopy
from typing import Dict, List, Optional, Union, Any

from pydantic import BaseModel, Field, field_validator, model_validator
from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Database Schema — Pydantic v2 models
# ---------------------------------------------------------------------------

class Product(BaseModel):
    """A good or service that can be sold via subscription."""
    product_id: str = Field(..., description="Unique identifier, auto-generated with prefix 'prod_'")
    name: str = Field(..., max_length=200, description="Display name for the product")
    description: Optional[str] = Field(default=None, max_length=500, description="Description of the product")
    is_active: bool = Field(default=True, description="Whether the product can be used for new plans")
    metadata: Dict[str, str] = Field(default={}, description="Key-value pairs, max 20 keys")
    created_at: str = Field(..., description="Creation timestamp, ISO 8601")

class Plan(BaseModel):
    """Pricing model for a product."""
    plan_id: str = Field(..., description="Unique identifier, auto-generated with prefix 'plan_'")
    product_id: str = Field(..., description="Foreign key to Product")
    nickname: Optional[str] = Field(default=None, max_length=100, description="Internal description")
    currency: str = Field(default="usd", description="ISO 4217 lowercase currency")
    interval: str = Field(..., description="Billing frequency: day, week, month, year")
    interval_count: int = Field(default=1, ge=1, le=365, description="Number of intervals between billings")
    billing_scheme: str = Field(default="per_unit", description="per_unit or tiered")
    unit_amount: Optional[int] = Field(default=None, ge=0, description="Per-unit price in cents")
    tiers: Optional[List[dict]] = Field(default=None, description="Tiered pricing structure")
    tiers_mode: Optional[str] = Field(default=None, description="volume or graduated")
    usage_type: str = Field(default="licensed", description="licensed or metered")
    trial_period_days: int = Field(default=0, ge=0, le=730, description="Free trial days")
    is_active: bool = Field(default=True, description="Whether plan can be used for new subscriptions")
    metadata: Dict[str, str] = Field(default={}, description="Key-value pairs, max 20 keys")
    created_at: str = Field(..., description="Creation timestamp, ISO 8601")

class AddOn(BaseModel):
    """Optional extra charge attached to a subscription."""
    addon_id: str = Field(..., description="Unique identifier, auto-generated with prefix 'addon_'")
    plan_id: str = Field(..., description="Foreign key to Plan")
    name: str = Field(..., max_length=200, description="Display name")
    unit_amount: int = Field(..., ge=0, description="Price per unit in cents")
    currency: str = Field(..., description="ISO 4217 currency")
    billing_scheme: str = Field(default="per_unit", description="per_unit or tiered")
    tiers: Optional[List[dict]] = Field(default=None, description="Tiered pricing structure")
    quantity_default: int = Field(default=1, ge=0, description="Default quantity when added")
    quantity_min: int = Field(default=0, ge=0, description="Minimum quantity")
    quantity_max: Optional[int] = Field(default=None, ge=0, description="Maximum quantity")
    is_active: bool = Field(default=True, description="Whether add-on is available")
    created_at: str = Field(..., description="Creation timestamp, ISO 8601")

class Customer(BaseModel):
    """Entity that subscribes to plans and receives invoices."""
    customer_id: str = Field(..., description="Unique identifier, auto-generated with prefix 'cus_'")
    name: str = Field(..., max_length=256, description="Full name or business name")
    email: str = Field(..., max_length=512, description="Email address")
    phone: Optional[str] = Field(default=None, max_length=20, description="Phone number")
    balance: int = Field(default=0, description="Credit balance in cents (positive = credit owed to customer)")
    currency: str = Field(default="usd", description="Default currency")
    delinquent: bool = Field(default=False, description="Whether customer has an unpaid invoice")
    created_at: str = Field(..., description="Creation timestamp, ISO 8601")
    metadata: Dict[str, str] = Field(default={}, description="Key-value pairs, max 50 keys")

class Subscription(BaseModel):
    """Links a customer to a plan with recurring billing."""
    subscription_id: str = Field(..., description="Unique identifier, auto-generated with prefix 'sub_'")
    customer_id: str = Field(..., description="Foreign key to Customer")
    status: str = Field(..., description="Lifecycle status")
    currency: str = Field(default="usd", description="Billing currency")
    collection_method: str = Field(default="charge_automatically", description="charge_automatically or send_invoice")
    billing_cycle_anchor: int = Field(..., description="Unix timestamp of first billing period start")
    current_period_start: int = Field(..., description="Unix timestamp of current billing period start")
    current_period_end: int = Field(..., description="Unix timestamp of current billing period end")
    trial_start: Optional[int] = Field(default=None, description="Unix timestamp when trial started")
    trial_end: Optional[int] = Field(default=None, description="Unix timestamp when trial ends")
    cancel_at_period_end: bool = Field(default=False, description="Whether to cancel at period end")
    canceled_at: Optional[int] = Field(default=None, description="Unix timestamp when cancellation occurred")
    ended_at: Optional[int] = Field(default=None, description="Unix timestamp when subscription terminated")
    default_payment_method: Optional[str] = Field(default=None, description="Default payment method")
    latest_invoice_id: Optional[str] = Field(default=None, description="Most recent invoice ID")
    metadata: Dict[str, str] = Field(default={}, description="Key-value pairs, max 20 keys")
    created_at: str = Field(..., description="Creation timestamp, ISO 8601")

class SubscriptionItem(BaseModel):
    """A single line on a subscription linking a price/quantity to the subscription."""
    item_id: str = Field(..., description="Unique identifier, auto-generated with prefix 'si_'")
    subscription_id: str = Field(..., description="Foreign key to Subscription")
    plan_id: str = Field(..., description="Foreign key to Plan")
    addon_id: Optional[str] = Field(default=None, description="Foreign key to AddOn if this is an add-on")
    quantity: int = Field(default=1, ge=0, description="Number of units")
    current_period_start: int = Field(..., description="Unix timestamp of billing period start")
    current_period_end: int = Field(..., description="Unix timestamp of billing period end")
    metadata: Dict[str, str] = Field(default={}, description="Key-value pairs, max 20 keys")
    created_at: str = Field(..., description="Creation timestamp, ISO 8601")

class Coupon(BaseModel):
    """Discount logic applied to subscriptions or invoices."""
    coupon_id: str = Field(..., description="Unique identifier, readable code")
    name: Optional[str] = Field(default=None, max_length=40, description="Display name")
    percent_off: Optional[float] = Field(default=None, description="Percentage discount (0-100 exclusive)")
    amount_off: Optional[int] = Field(default=None, ge=1, description="Fixed amount discount in cents")
    currency: Optional[str] = Field(default=None, description="Required if amount_off")
    duration: str = Field(default="once", description="once, forever, or repeating")
    duration_in_months: Optional[int] = Field(default=None, ge=1, le=12, description="Months if repeating")
    max_redemptions: Optional[int] = Field(default=None, ge=0, description="Maximum times redeemable")
    redeem_by: Optional[int] = Field(default=None, description="Unix timestamp expiry")
    times_redeemed: int = Field(default=0, ge=0, description="Auto-tracked redemptions")
    applies_to_products: Optional[List[str]] = Field(default=None, description="Product IDs this applies to")
    is_valid: bool = Field(default=True, description="Whether coupon is valid")
    created_at: str = Field(..., description="Creation timestamp, ISO 8601")

class Discount(BaseModel):
    """Tracks application of a coupon to a customer or subscription."""
    discount_id: str = Field(..., description="Unique identifier, auto-generated with prefix 'di_'")
    coupon_id: str = Field(..., description="Foreign key to Coupon")
    customer_id: Optional[str] = Field(default=None, description="Customer-level discount")
    subscription_id: Optional[str] = Field(default=None, description="Subscription-level discount")
    start_date: int = Field(..., description="Unix timestamp when discount started")
    end_date: Optional[int] = Field(default=None, description="Unix timestamp when discount ends")
    coupon_snapshot: dict = Field(..., description="Copy of coupon attributes at time of application")

class Invoice(BaseModel):
    """A bill generated for a customer, typically by a subscription."""
    invoice_id: str = Field(..., description="Unique identifier, auto-generated with prefix 'in_'")
    customer_id: str = Field(..., description="Foreign key to Customer")
    subscription_id: Optional[str] = Field(default=None, description="Foreign key to Subscription")
    status: str = Field(default="draft", description="draft, open, paid, uncollectible, void")
    number: str = Field(..., description="Human-readable auto-incrementing invoice number")
    currency: str = Field(default="usd", description="ISO 4217 currency")
    subtotal: int = Field(default=0, description="Total before discounts and taxes")
    total_discounts: int = Field(default=0, description="Total discount amount")
    total_taxes: int = Field(default=0, description="Total tax amount")
    total: int = Field(default=0, description="Grand total")
    amount_due: int = Field(default=0, description="Amount remaining to be paid")
    amount_paid: int = Field(default=0, description="Amount already paid")
    amount_remaining: int = Field(default=0, description="Amount still owed")
    collection_method: str = Field(default="charge_automatically", description="charge_automatically or send_invoice")
    billing_reason: str = Field(..., description="Why this invoice was generated")
    period_start: int = Field(..., description="Unix timestamp of billing period start")
    period_end: int = Field(..., description="Unix timestamp of billing period end")
    auto_advance: bool = Field(default=True, description="Whether to auto-finalize and attempt payment")
    hosted_invoice_url: Optional[str] = Field(default=None, description="Customer payment page URL")
    invoice_pdf: Optional[str] = Field(default=None, description="PDF download URL")
    paid_at: Optional[int] = Field(default=None, description="Unix timestamp when paid")
    voided_at: Optional[int] = Field(default=None, description="Unix timestamp when voided")
    created_at: str = Field(..., description="Creation timestamp, ISO 8601")
    metadata: Dict[str, str] = Field(default={}, description="Key-value pairs, max 50 keys")

class InvoiceLineItem(BaseModel):
    """An individual line within an invoice."""
    line_item_id: str = Field(..., description="Unique identifier, auto-generated with prefix 'il_'")
    invoice_id: str = Field(..., description="Foreign key to Invoice")
    description: str = Field(..., max_length=500, description="What this line is for")
    amount: int = Field(default=0, description="Line amount in cents (can be negative)")
    currency: str = Field(default="usd", description="ISO 4217 currency")
    quantity: int = Field(default=1, ge=0, description="Unit count")
    unit_amount: int = Field(default=0, description="Per-unit price in cents")
    period_start: int = Field(..., description="Service period start timestamp")
    period_end: int = Field(..., description="Service period end timestamp")
    is_proration: bool = Field(default=False, description="Whether this is a proration adjustment")
    is_discountable: bool = Field(default=True, description="Whether discounts can apply")
    discount_amounts: List[dict] = Field(default=[], description="Discount allocations")
    plan_id: Optional[str] = Field(default=None, description="Foreign key to Plan")
    subscription_item_id: Optional[str] = Field(default=None, description="Foreign key to SubscriptionItem")
    type: str = Field(default="subscription", description="subscription, invoice_item, proration, adjustment")

class UsageRecord(BaseModel):
    """Reports customer consumption for metered billing."""
    record_id: str = Field(..., description="Unique identifier, auto-generated with prefix 'mbur_'")
    subscription_item_id: str = Field(..., description="Foreign key to SubscriptionItem")
    quantity: int = Field(..., ge=0, description="Usage quantity")
    timestamp: int = Field(..., description="Unix timestamp when usage occurred")
    action: str = Field(default="increment", description="increment or set")
    created_at: str = Field(..., description="Creation timestamp, ISO 8601")

class DunningAttempt(BaseModel):
    """Tracks retry attempts for failed invoice payments."""
    attempt_id: str = Field(..., description="Unique identifier, auto-generated with prefix 'dun_'")
    invoice_id: str = Field(..., description="Foreign key to Invoice")
    subscription_id: str = Field(..., description="Foreign key to Subscription")
    attempt_number: int = Field(..., ge=1, description="1-based retry attempt number")
    status: str = Field(default="pending", description="pending, succeeded, failed")
    scheduled_at: int = Field(..., description="Unix timestamp when attempt is scheduled")
    attempted_at: Optional[int] = Field(default=None, description="Unix timestamp when attempt was made")
    error_code: Optional[str] = Field(default=None, description="Reason for failure")
    created_at: str = Field(..., description="Creation timestamp, ISO 8601")


class SubscriptionManagementState(BaseModel):
    """Top-level state model holding the full subscription management system state."""
    current_time: int = Field(default=1700000000, description="Current time as a Unix timestamp")
    next_invoice_number: int = Field(default=1001, description="Next auto-incrementing invoice number")
    id_counter: int = Field(default=0, description="Monotonically increasing counter for deterministic ID generation")

    # Core entities
    products: Dict[str, Product] = Field(default={}, description="Products keyed by product_id")
    plans: Dict[str, Plan] = Field(default={}, description="Plans keyed by plan_id")
    addons: Dict[str, AddOn] = Field(default={}, description="AddOns keyed by addon_id")
    customers: Dict[str, Customer] = Field(default={}, description="Customers keyed by customer_id")
    subscriptions: Dict[str, Subscription] = Field(default={}, description="Subscriptions keyed by subscription_id")
    subscription_items: Dict[str, SubscriptionItem] = Field(default={}, description="SubscriptionItems keyed by item_id")
    coupons: Dict[str, Coupon] = Field(default={}, description="Coupons keyed by coupon_id")
    discounts: Dict[str, Discount] = Field(default={}, description="Discounts keyed by discount_id")
    invoices: Dict[str, Invoice] = Field(default={}, description="Invoices keyed by invoice_id")
    invoice_line_items: Dict[str, InvoiceLineItem] = Field(default={}, description="InvoiceLineItems keyed by line_item_id")
    usage_records: Dict[str, UsageRecord] = Field(default={}, description="UsageRecords keyed by record_id")
    dunning_attempts: Dict[str, DunningAttempt] = Field(default={}, description="DunningAttempts keyed by attempt_id")

    # Track which plans have been referenced by any subscription (for immutability)
    locked_plans: List[str] = Field(default_factory=list, description="List of plan_ids that have been used by subscriptions (locked)")

    # Track usage quantities per subscription item per period for metered items
    # Key: f"{item_id}:{period_start}", Value: total quantity
    usage_totals: Dict[str, int] = Field(default={}, description="Cached usage totals per item per period")


DATABASE_SCHEMA = [
    Product, Plan, AddOn, Customer, Subscription, SubscriptionItem,
    Coupon, Discount, Invoice, InvoiceLineItem, UsageRecord, DunningAttempt,
    SubscriptionManagementState
]


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _now(config: SubscriptionManagementState) -> int:
    """Return current time from state."""
    return config.current_time


def _new_id(config: SubscriptionManagementState, prefix: str) -> str:
    """Generate a deterministic unique ID."""
    config.id_counter += 1
    return f"{prefix}{config.id_counter}"


def _timestamp_str(config: SubscriptionManagementState) -> str:
    """Return ISO 8601 string representation of current time."""
    t = _now(config)
    from datetime import datetime, timezone
    return datetime.fromtimestamp(t, tz=timezone.utc).isoformat().replace("+00:00", "Z")


def _days_to_seconds(days: int) -> int:
    """Convert days to seconds (approximate, 86400 per day)."""
    return days * 86400


def _get_interval_seconds(interval: str, interval_count: int) -> int:
    """Return the number of seconds in a billing interval."""
    base = {"day": 86400, "week": 604800, "month": 2592000, "year": 31536000}
    return base.get(interval, 2592000) * interval_count


def _validate_email(email: str) -> bool:
    """Simple email validation."""
    return bool(re.match(r'^[^@\s]+@[^@\s]+\.[^@\s]+$', email))


def _get_plan_unit_amount(plan: Plan, quantity: int) -> int:
    """Calculate the total unit amount for a plan given quantity, considering tiered pricing."""
    if plan.billing_scheme == "per_unit":
        return plan.unit_amount or 0
    # Tiered pricing
    tiers = plan.tiers or []
    if not tiers:
        return 0
    if plan.tiers_mode == "volume":
        # Volume mode: the tier matching the quantity determines the unit amount for all units
        for tier in tiers:
            up_to = tier.get("up_to", "inf")
            if up_to == "inf" or quantity <= up_to:
                return tier.get("unit_amount", 0) * quantity + tier.get("flat_amount", 0)
        return 0
    else:
        # Graduated mode: each bracket priced separately, sum them
        total = 0
        remaining = quantity
        prev_up_to = 0
        for tier in tiers:
            up_to = tier.get("up_to", "inf")
            unit_amt = tier.get("unit_amount", 0)
            flat_amt = tier.get("flat_amount", 0)
            if up_to == "inf":
                total += remaining * unit_amt + flat_amt
                break
            bracket_size = up_to - prev_up_to
            count = min(remaining, bracket_size) if bracket_size > 0 else remaining
            total += count * unit_amt + flat_amt
            remaining -= count
            prev_up_to = up_to
            if remaining <= 0:
                break
        return total


def _apply_discount_to_amount(amount: int, coupon_snapshot: dict) -> int:
    """Apply a coupon discount to a raw amount. Returns the discounted amount."""
    percent_off = coupon_snapshot.get("percent_off")
    amount_off = coupon_snapshot.get("amount_off")
    if percent_off is not None:
        discount = int(amount * percent_off / 100.0)
        return amount - discount
    if amount_off is not None:
        return max(0, amount - amount_off)
    return amount


def _compute_proration_credit(
    subscription: Subscription,
    old_item: SubscriptionItem,
    new_quantity: int,
    plan: Plan,
    config: SubscriptionManagementState,
    now_ts: int
) -> int:
    """Compute the proration credit/charge when changing an item's quantity mid-period.
    Positive = customer owes money (upgrade). Negative = credit (downgrade).
    """
    period_start = subscription.current_period_start
    period_end = subscription.current_period_end
    total_duration = period_end - period_start
    if total_duration <= 0:
        return 0
    remaining_duration = period_end - now_ts

    old_total = _get_plan_unit_amount(plan, old_item.quantity)
    new_total = _get_plan_unit_amount(plan, new_quantity)

    # Refund unused portion of old price
    refund = old_total * remaining_duration // total_duration
    # Charge for remaining portion of new price
    charge = new_total * remaining_duration // total_duration

    return charge - refund


def _compute_metered_amount(item: SubscriptionItem, plan: Plan, config: SubscriptionManagementState) -> int:
    """Compute the total charge for a metered item based on usage records."""
    total_qty = 0
    for ur in config.usage_records.values():
        if ur.subscription_item_id == item.item_id and ur.timestamp >= item.current_period_start and ur.timestamp <= item.current_period_end:
            if ur.action == "set":
                total_qty = ur.quantity
            else:
                total_qty += ur.quantity
    return _get_plan_unit_amount(plan, total_qty)


def _compute_line_item_discount(
    line_amount: int,
    subscription: Subscription,
    config: SubscriptionManagementState,
    already_used_coupons: set
) -> tuple:
    """Compute discount allocation for a non-proration line item.
    Returns (discounted_amount, total_discount, discount_allocations, used_coupons_set).
    """
    total_discount = 0
    allocations = []
    used = set(already_used_coupons)

    # Find active discounts for this subscription
    for disc in config.discounts.values():
        if disc.subscription_id != subscription.subscription_id:
            continue
        if disc.end_date is not None and _now(config) > disc.end_date:
            continue
        if disc.discount_id in already_used_coupons:
            continue
        # Check if this discount has already been consumed
        # Duration=once: mark as used after first application
        snap = disc.coupon_snapshot
        remaining = line_amount - total_discount
        if remaining <= 0:
            break
        discounted = _apply_discount_to_amount(remaining, snap)
        disc_amount = remaining - discounted
        total_discount += disc_amount
        allocations.append({"discount_id": disc.discount_id, "amount": disc_amount})
        used.add(disc.discount_id)
        # For duration=once, we mark it as used (consumed on this invoice)
        if snap.get("duration") == "once":
            used.add(disc.discount_id)

    return line_amount - total_discount, total_discount, allocations, used


def _remove_consumed_coupons(subscription_id: str, config: SubscriptionManagementState, now_ts: int, used_discount_ids: list):
    """Remove or update discounts after an invoice uses them, based on coupon duration."""
    for disc_id in used_discount_ids:
        disc = config.discounts.get(disc_id)
        if not disc:
            continue
        snap = disc.coupon_snapshot
        dur = snap.get("duration")
        if dur == "once":
            # G2: Remove once coupon after first use
            del config.discounts[disc_id]
        elif dur == "repeating":
            # G19: Track usage - decrement remaining months
            remaining_months = snap.get("_remaining_months", snap.get("duration_in_months", 0))
            if remaining_months is not None and remaining_months > 0:
                snap["_remaining_months"] = remaining_months - 1
                if remaining_months - 1 <= 0:
                    del config.discounts[disc_id]


def _generate_invoice(
    subscription: Subscription,
    items: List[SubscriptionItem],
    reason: str,
    config: SubscriptionManagementState,
    now_ts: int,
    is_preview: bool = False
) -> Invoice:
    """Generate an invoice for the given subscription. If is_preview, don't persist."""
    prefix = "upcoming_in_" if is_preview else "in_"

    inv_id = _new_id(config, prefix) if not is_preview else f"upcoming_in_{config.id_counter}"
    if is_preview:
        config.id_counter += 1

    inv_number = str(config.next_invoice_number) if not is_preview else "preview"
    if not is_preview:
        config.next_invoice_number += 1

    line_items = []
    subtotal = 0
    period_start = subscription.current_period_start
    period_end = subscription.current_period_end

    for item in items:
        plan = config.plans.get(item.plan_id)
        if not plan:
            continue
        addon = None
        if item.addon_id:
            addon = config.addons.get(item.addon_id)

        unit_amount = plan.unit_amount or 0
        if addon:
            unit_amount = addon.unit_amount
        qty = item.quantity

        # For metered items, quantity is derived from usage records
        if plan.usage_type == "metered":
            total_usage = 0
            for ur in config.usage_records.values():
                if ur.subscription_item_id == item.item_id and ur.timestamp >= item.current_period_start and ur.timestamp <= item.current_period_end:
                    if ur.action == "set":
                        total_usage = ur.quantity
                    else:
                        total_usage += ur.quantity
            qty = total_usage

        if addon:
            amount = addon.unit_amount * qty
        else:
            amount = _get_plan_unit_amount(plan, qty)

        desc = plan.nickname or config.products.get(plan.product_id, Product(product_id="", name="", created_at="")).name if plan.product_id else "Plan"
        if addon:
            desc = addon.name

        li = InvoiceLineItem(
            line_item_id=_new_id(config, "il_"),
            invoice_id=inv_id,
            description=desc,
            amount=amount,
            currency=subscription.currency,
            quantity=qty,
            unit_amount=unit_amount,
            period_start=item.current_period_start,
            period_end=item.current_period_end,
            is_proration=False,
            is_discountable=True,
            discount_amounts=[],
            plan_id=item.plan_id,
            subscription_item_id=item.item_id,
            type="subscription"
        )
        line_items.append(li)
        subtotal += amount

    # Apply discounts to line items at the invoice level
    total_discounts = 0
    used_discounts = []

    # Collect active discounts for subscription, sorted by creation order
    active_discounts = []
    for disc in config.discounts.values():
        if disc.subscription_id == subscription.subscription_id:
            if disc.end_date is None or _now(config) <= disc.end_date:
                active_discounts.append(disc)
    # Sort by start_date for deterministic behavior
    active_discounts.sort(key=lambda d: d.start_date)

    # Apply each discount sequentially
    remaining_subtotal = subtotal
    for disc in active_discounts:
        if disc.discount_id in used_discounts:
            continue
        snap = disc.coupon_snapshot
        before = remaining_subtotal
        after = _apply_discount_to_amount(before, snap)
        disc_amount = before - after
        if disc_amount > 0:
            total_discounts += disc_amount
            remaining_subtotal = after
            used_discounts.append(disc.discount_id)

    total = remaining_subtotal
    amount_due = total

    inv = Invoice(
        invoice_id=inv_id,
        customer_id=subscription.customer_id,
        subscription_id=subscription.subscription_id,
        status="draft",
        number=inv_number,
        currency=subscription.currency,
        subtotal=subtotal,
        total_discounts=total_discounts,
        total_taxes=0,
        total=total,
        amount_due=amount_due,
        amount_paid=0,
        amount_remaining=amount_due,
        collection_method=subscription.collection_method,
        billing_reason=reason,
        period_start=period_start,
        period_end=period_end,
        auto_advance=True,
        created_at=_timestamp_str(config),
        metadata={}
    )

    # Store line items
    if not is_preview:
        for li in line_items:
            config.invoice_line_items[li.line_item_id] = li

        # G2 / G19: Handle coupon duration enforcement
        _remove_consumed_coupons(subscription.subscription_id, config, now_ts, used_discounts)

    return inv


def _create_invoice_and_finalize(
    subscription: Subscription,
    items: List[SubscriptionItem],
    reason: str,
    config: SubscriptionManagementState,
    now_ts: int
) -> Invoice:
    """Create an invoice for a subscription, persist it, and handle auto-advance."""
    inv = _generate_invoice(subscription, items, reason, config, now_ts, is_preview=False)
    config.invoices[inv.invoice_id] = inv

    # If auto_advance, finalize and attempt payment
    if inv.auto_advance and inv.collection_method == "charge_automatically":
        inv.status = "open"
        if inv.amount_due > 0:
            # Attempt payment with 90% success rate
            rng_seed = f"{subscription.subscription_id}_{inv.invoice_id}_{config.id_counter}"
            config.id_counter += 1
            rng = random.Random(rng_seed)
            if rng.random() < 0.9 and subscription.default_payment_method:
                inv.amount_paid = inv.total
                inv.amount_remaining = 0
                inv.status = "paid"
                inv.paid_at = now_ts
                if subscription.status == "past_due":
                    subscription.status = "active"
            else:
                # Payment failed
                if subscription.status in ("active", "trialing"):
                    subscription.status = "past_due"
                    # Schedule dunning
                    _schedule_dunning(inv, subscription, config, now_ts)
        else:
            # Zero amount invoice - auto-paid
            inv.amount_paid = 0
            inv.amount_remaining = 0
            inv.status = "paid"
            inv.paid_at = now_ts

    subscription.latest_invoice_id = inv.invoice_id
    return inv


def _schedule_dunning(invoice: Invoice, subscription: Subscription, config: SubscriptionManagementState, now_ts: int):
    """Schedule dunning attempts for a failed invoice."""
    days = [1, 3, 7, 14]
    for i, d in enumerate(days):
        attempt = DunningAttempt(
            attempt_id=_new_id(config, "dun_"),
            invoice_id=invoice.invoice_id,
            subscription_id=subscription.subscription_id,
            attempt_number=i + 1,
            status="pending",
            scheduled_at=now_ts + _days_to_seconds(d),
            created_at=_timestamp_str(config)
        )
        config.dunning_attempts[attempt.attempt_id] = attempt


def _apply_coupon_to_subscription_internal(
    subscription: Subscription,
    coupon: Coupon,
    config: SubscriptionManagementState,
    now_ts: int
) -> Discount:
    """Internal helper to apply a coupon to a subscription. Returns Discount."""
    # Validate
    if coupon.max_redemptions is not None and coupon.times_redeemed >= coupon.max_redemptions:
        raise ValueError("COUPON_EXHAUSTED")
    if coupon.redeem_by is not None and now_ts > coupon.redeem_by:
        raise ValueError("COUPON_EXPIRED")
    if coupon.applies_to_products is not None:
        # Check at least one plan's product matches
        items = [si for si in config.subscription_items.values() if si.subscription_id == subscription.subscription_id]
        plan_ids = [si.plan_id for si in items]
        plans = [config.plans.get(pid) for pid in plan_ids if config.plans.get(pid)]
        prod_ids = [p.product_id for p in plans if p]
        if not any(pid in coupon.applies_to_products for pid in prod_ids):
            raise ValueError("COUPON_EXPIRED")  # product mismatch

    # Check currency match for amount_off
    if coupon.amount_off is not None and coupon.currency and coupon.currency != subscription.currency:
        raise ValueError("COUPON_EXPIRED")

    # Check not already applied
    for disc in config.discounts.values():
        if disc.subscription_id == subscription.subscription_id and disc.coupon_id == coupon.coupon_id:
            if disc.end_date is None or now_ts <= disc.end_date:
                raise ValueError("COUPON_ALREADY_APPLIED")

    # Create discount
    snap = {
        "coupon_id": coupon.coupon_id,
        "percent_off": coupon.percent_off,
        "amount_off": coupon.amount_off,
        "currency": coupon.currency,
        "duration": coupon.duration,
        "duration_in_months": coupon.duration_in_months,
        "applies_to_products": coupon.applies_to_products,
    }

    end_date = None
    if coupon.duration == "repeating" and coupon.duration_in_months:
        end_date = now_ts + _days_to_seconds(coupon.duration_in_months * 30)

    disc = Discount(
        discount_id=_new_id(config, "di_"),
        coupon_id=coupon.coupon_id,
        subscription_id=subscription.subscription_id,
        start_date=now_ts,
        end_date=end_date,
        coupon_snapshot=snap
    )
    config.discounts[disc.discount_id] = disc
    coupon.times_redeemed += 1

    # Update coupon validity
    if coupon.max_redemptions is not None and coupon.times_redeemed >= coupon.max_redemptions:
        coupon.is_valid = False

    return disc


# ---------------------------------------------------------------------------
# Environment Class
# ---------------------------------------------------------------------------

class SubscriptionManagement:
    """A Stripe Billing-inspired subscription management platform.

    Simulates subscription lifecycle, recurring billing, invoicing, proration,
    coupons, usage-based billing, and dunning.
    """

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = SubscriptionManagementState(**config)
        # Seed reference data if not already seeded (check by looking for products)
        if not self.config.products:
            self._seed_reference_data()

    def _seed_reference_data(self):
        """Seed the reference data from the research report."""
        now = self.config.current_time
        ts = _timestamp_str(self.config)

        # Products
        products_data = [
            ("prod_pro", "Pro Plan", "Professional tier for small teams"),
            ("prod_basic", "Basic", "Entry-level individual plan"),
            ("prod_enterprise", "Enterprise", "Full-featured for organizations"),
            ("prod_storage", "Storage Add-on", "Extra storage space"),
            ("prod_api", "API Access", "Programmatic access tier"),
            ("prod_premium", "Premium", "All features including support"),
            ("prod_team", "Team Plan", "Collaborative team workspace"),
            ("prod_analytics", "Analytics Module", "Advanced reporting add-on"),
        ]
        for pid, name, desc in products_data:
            self.config.products[pid] = Product(
                product_id=pid, name=name, description=desc, created_at=ts
            )

        # Plans
        plans_data = [
            ("plan_basic_monthly", "prod_basic", "Basic Monthly", "usd", "month", 1, 999, "per_unit", "licensed", 14),
            ("plan_basic_yearly", "prod_basic", "Basic Yearly", "usd", "year", 1, 9990, "per_unit", "licensed", 14),
            ("plan_pro_monthly", "prod_pro", "Pro Monthly", "usd", "month", 1, 2999, "per_unit", "licensed", 14),
            ("plan_pro_yearly", "prod_pro", "Pro Yearly", "usd", "year", 1, 29990, "per_unit", "licensed", 14),
            ("plan_enterprise_monthly", "prod_enterprise", "Enterprise Monthly", "usd", "month", 1, 9999, "per_unit", "licensed", 0),
            ("plan_enterprise_yearly", "prod_enterprise", "Enterprise Yearly", "usd", "year", 1, 99990, "per_unit", "licensed", 0),
            ("plan_api_metered", "prod_api", "API Per-Request", "usd", "month", 1, 50, "per_unit", "metered", 30),
            ("plan_team_seat", "prod_team", "Team Per-Seat", "usd", "month", 1, 1500, "per_unit", "licensed", 7),
            ("plan_storage_tiered", "prod_storage", "Storage Tiered", "usd", "month", 1, 0, "tiered", "metered", 0),
            ("plan_premium_monthly", "prod_premium", "Premium Monthly", "usd", "month", 1, 4999, "per_unit", "licensed", 7),
            ("plan_analytics_addon", "prod_analytics", "Analytics Add-on", "usd", "month", 1, 1999, "per_unit", "licensed", 0),
        ]

        for pid, prod_id, nick, cur, interval, interval_count, unit_amt, billing_scheme, usage_type, trial_days in plans_data:
            tiers = None
            tiers_mode = None
            if pid == "plan_storage_tiered":
                tiers = [
                    {"up_to": 100, "unit_amount": 0},
                    {"up_to": 1000, "unit_amount": 100},
                    {"up_to": 10000, "unit_amount": 80},
                    {"up_to": "inf", "unit_amount": 50}
                ]
                tiers_mode = "graduated"

            self.config.plans[pid] = Plan(
                plan_id=pid, product_id=prod_id, nickname=nick,
                currency=cur, interval=interval, interval_count=interval_count,
                billing_scheme=billing_scheme,
                unit_amount=unit_amt if billing_scheme == "per_unit" else None,
                tiers=tiers, tiers_mode=tiers_mode,
                usage_type=usage_type, trial_period_days=trial_days,
                created_at=ts
            )

        # Storage tiered plan: unit_amount=0 but billing_scheme=tiered
        self.config.plans["plan_storage_tiered"].unit_amount = None

        # AddOns
        addon_list = [
            ("addon_extra_users_basic_m", "plan_basic_monthly", "Additional User", 500, 10),
            ("addon_extra_users_basic_y", "plan_basic_yearly", "Additional User", 5000, 10),
            ("addon_extra_users_pro_m", "plan_pro_monthly", "Additional User", 500, 50),
            ("addon_extra_users_pro_y", "plan_pro_yearly", "Additional User", 5000, 50),
            ("addon_premium_support_pro_m", "plan_pro_monthly", "Premium Support", 999, 1),
            ("addon_premium_support_pro_y", "plan_pro_yearly", "Premium Support", 9990, 1),
            ("addon_extra_storage_basic_m", "plan_basic_monthly", "Extra 10GB Storage", 299, 5),
            ("addon_extra_storage_basic_y", "plan_basic_yearly", "Extra 10GB Storage", 2990, 5),
            ("addon_audit_logs_ent_m", "plan_enterprise_monthly", "Audit Logs", 0, 1),
            ("addon_audit_logs_ent_y", "plan_enterprise_yearly", "Audit Logs", 0, 1),
        ]

        for addon_id, plan_id, name, unit_amt, qty_max in addon_list:
            plan = self.config.plans.get(plan_id)
            if plan:
                self.config.addons[addon_id] = AddOn(
                    addon_id=addon_id, plan_id=plan_id, name=name,
                    unit_amount=unit_amt, currency=plan.currency,
                    quantity_max=qty_max, created_at=ts
                )

        # Coupons
        coupons_data = [
            ("SUMMER25", "Summer Sale 25%", 25.0, None, None, "once", None, 1000, None, None),
            ("WELCOME10", "Welcome 10%", 10.0, None, None, "repeating", 3, None, None, ["prod_basic", "prod_pro"]),
            ("ANNUAL50", "Annual 50% Off", 50.0, None, None, "forever", None, None, None, None),
            ("FIVE_OFF", "$5 Discount", None, 500, "usd", "once", None, 500, None, None),
            ("STARTER20", "Starter 20%", 20.0, None, None, "forever", None, 100, None, ["prod_basic"]),
            ("TEAMFRIEND", "Team Discount $10", None, 1000, "usd", "once", None, 50, None, ["prod_team"]),
            ("MIGRATE50", "Migration 50% Year", 50.0, None, None, "repeating", 12, 200, None, ["prod_pro", "prod_enterprise"]),
            ("VIP100", "VIP Full Month Free", 100.0, None, None, "once", None, 10, None, None),
            ("ACADEMIC", "Academic 30% Off", 30.0, None, None, "forever", None, None, None, None),
            ("BLACKFRIDAY", "Black Friday 40%", 40.0, None, None, "once", None, 500, None, None),
        ]

        for cid, name, pct_off, amt_off, cur, duration, dur_months, max_red, redeem_by, applies_to in coupons_data:
            self.config.coupons[cid] = Coupon(
                coupon_id=cid, name=name,
                percent_off=pct_off, amount_off=amt_off, currency=cur,
                duration=duration, duration_in_months=dur_months,
                max_redemptions=max_red, redeem_by=redeem_by,
                applies_to_products=applies_to,
                created_at=ts
            )

    # -----------------------------------------------------------------------
    # Product & Plan Management
    # -----------------------------------------------------------------------

    @tool
    def create_product(self, name: str, description: Optional[str] = None, metadata: Optional[dict] = None) -> dict:
        """Creates a new product.

        Args:
            name: Display name for the product, max 200 chars.
            description: Description of the product, max 500 chars.
            metadata: Key-value pairs, max 20 keys.

        Returns:
            Product object as a dictionary.

        Raises:
            PRODUCT_NAME_EXISTS: A product with this name already exists.
        """
        if metadata is None:
            metadata = {}
        # Check for duplicate name
        for p in self.config.products.values():
            if p.name == name:
                raise ValueError("PRODUCT_NAME_EXISTS")
        now = _now(self.config)
        ts = _timestamp_str(self.config)
        pid = _new_id(self.config, "prod_")
        product = Product(
            product_id=pid, name=name,
            description=description, metadata=metadata,
            created_at=ts
        )
        self.config.products[pid] = product
        return product.model_dump()

    @tool
    def retrieve_product(self, product_id: str) -> dict:
        """Returns a single Product by ID.

        Args:
            product_id: ID of product.

        Returns:
            Product object as a dictionary.

        Raises:
            PRODUCT_NOT_FOUND: Product not found.
        """
        product = self.config.products.get(product_id)
        if not product:
            raise ValueError("PRODUCT_NOT_FOUND")
        return product.model_dump()

    @tool
    def list_products(self, is_active: Optional[bool] = None, limit: int = 20, starting_after: Optional[str] = None) -> dict:
        """Lists all products, optionally filtered by active status.

        Args:
            is_active: Filter by active status.
            limit: Max results (1-100).
            starting_after: Cursor for pagination.

        Returns:
            Dictionary with 'data' list and 'has_more' boolean.
        """
        limit = max(1, min(100, limit))
        items = list(self.config.products.values())
        if is_active is not None:
            items = [p for p in items if p.is_active == is_active]
        items.sort(key=lambda x: x.product_id)
        if starting_after:
            idx = 0
            for i, p in enumerate(items):
                if p.product_id == starting_after:
                    idx = i + 1
                    break
            items = items[idx:]
        has_more = len(items) > limit
        items = items[:limit]
        return {"data": [p.model_dump() for p in items], "has_more": has_more}

    @tool
    def create_plan(
        self,
        product_id: str,
        interval: str,
        nickname: Optional[str] = None,
        currency: str = "usd",
        interval_count: int = 1,
        billing_scheme: str = "per_unit",
        unit_amount: Optional[int] = None,
        tiers: Optional[list] = None,
        tiers_mode: Optional[str] = None,
        usage_type: str = "licensed",
        trial_period_days: int = 0,
        metadata: Optional[dict] = None
    ) -> dict:
        """Creates a pricing plan for a product.

        Args:
            product_id: ID of the product this plan prices.
            interval: Billing frequency (day, week, month, year).
            nickname: Internal description, max 100 chars.
            currency: ISO 4217 currency code.
            interval_count: Number of intervals between billings.
            billing_scheme: per_unit or tiered.
            unit_amount: Per-unit price in cents (required if per_unit).
            tiers: List of tier dicts (required if tiered).
            tiers_mode: volume or graduated (required if tiered).
            usage_type: licensed or metered.
            trial_period_days: Free trial days (0-730).
            metadata: Key-value pairs.

        Returns:
            Plan object as a dictionary.

        Raises:
            PRODUCT_NOT_FOUND: Product not found or inactive.
            INVALID_INTERVAL: Invalid interval value.
            MISSING_PRICING: per_unit without unit_amount.
            INVALID_TIER_STRUCTURE: Tiers not contiguous or missing inf.
        """
        if metadata is None:
            metadata = {}
        product = self.config.products.get(product_id)
        if not product or not product.is_active:
            raise ValueError("PRODUCT_NOT_FOUND")
        if interval not in ("day", "week", "month", "year"):
            raise ValueError("INVALID_INTERVAL")
        if billing_scheme == "per_unit" and unit_amount is None:
            raise ValueError("MISSING_PRICING")
        if billing_scheme == "tiered":
            if not tiers:
                raise ValueError("INVALID_TIER_STRUCTURE")
            if not tiers_mode:
                raise ValueError("INVALID_TIER_STRUCTURE")
            # Validate tiers: last must have up_to="inf"
            if tiers[-1].get("up_to") != "inf":
                raise ValueError("INVALID_TIER_STRUCTURE")
            # Validate contiguity
            prev = 0
            for t in tiers:
                up_to = t.get("up_to")
                if up_to != "inf" and up_to <= prev:
                    raise ValueError("INVALID_TIER_STRUCTURE")
                if up_to != "inf":
                    prev = up_to
        ts = _timestamp_str(self.config)
        pid = _new_id(self.config, "plan_")
        plan = Plan(
            plan_id=pid, product_id=product_id,
            nickname=nickname, currency=currency,
            interval=interval, interval_count=interval_count,
            billing_scheme=billing_scheme,
            unit_amount=unit_amount if billing_scheme == "per_unit" else None,
            tiers=tiers, tiers_mode=tiers_mode,
            usage_type=usage_type, trial_period_days=trial_period_days,
            metadata=metadata, created_at=ts
        )
        self.config.plans[pid] = plan
        return plan.model_dump()

    @tool
    def retrieve_plan(self, plan_id: str) -> dict:
        """Returns a single Plan by ID.

        Args:
            plan_id: ID of plan.

        Returns:
            Plan object as a dictionary.

        Raises:
            PLAN_NOT_FOUND: Plan not found.
        """
        plan = self.config.plans.get(plan_id)
        if not plan:
            raise ValueError("PLAN_NOT_FOUND")
        return plan.model_dump()

    @tool
    def update_plan(
        self,
        plan_id: str,
        is_active: Optional[bool] = None,
        nickname: Optional[str] = None,
        metadata: Optional[dict] = None
    ) -> dict:
        """Updates mutable plan fields.

        Args:
            plan_id: ID of plan to update.
            is_active: Whether plan can be used for new subscriptions.
            nickname: Internal description.
            metadata: Key-value pairs.

        Returns:
            Plan object as a dictionary.

        Raises:
            PLAN_NOT_FOUND: Plan not found.
            PLAN_LOCKED: Plan is locked (has been referenced by a subscription) — pricing fields cannot be changed.
        """
        plan = self.config.plans.get(plan_id)
        if not plan:
            raise ValueError("PLAN_NOT_FOUND")
        # Pricing fields cannot be changed at all through this tool
        if is_active is not None:
            plan.is_active = is_active
        if nickname is not None:
            plan.nickname = nickname
        if metadata is not None:
            plan.metadata = metadata
        return plan.model_dump()

    @tool
    def list_plans(
        self,
        product_id: Optional[str] = None,
        is_active: Optional[bool] = None,
        limit: int = 20
    ) -> dict:
        """Lists plans, optionally filtered by product or active status.

        Args:
            product_id: Filter by product.
            is_active: Filter by active status.
            limit: Max results (1-100).

        Returns:
            Dictionary with 'data' list and 'has_more' boolean.
        """
        limit = max(1, min(100, limit))
        items = list(self.config.plans.values())
        if product_id is not None:
            items = [p for p in items if p.product_id == product_id]
        if is_active is not None:
            items = [p for p in items if p.is_active == is_active]
        items.sort(key=lambda x: x.plan_id)
        has_more = len(items) > limit
        items = items[:limit]
        return {"data": [p.model_dump() for p in items], "has_more": has_more}

    @tool
    def create_addon(
        self,
        plan_id: str,
        name: str,
        unit_amount: int,
        currency: str,
        billing_scheme: str = "per_unit",
        tiers: Optional[list] = None,
        quantity_default: int = 1,
        quantity_min: int = 0,
        quantity_max: Optional[int] = None,
        metadata: Optional[dict] = None
    ) -> dict:
        """Creates an add-on for a plan.

        Args:
            plan_id: ID of the plan this add-on belongs to.
            name: Display name, max 200 chars.
            unit_amount: Price per unit in cents.
            currency: ISO 4217 currency.
            billing_scheme: per_unit or tiered.
            tiers: List of tier dicts for tiered pricing.
            quantity_default: Default quantity when added.
            quantity_min: Minimum quantity.
            quantity_max: Maximum quantity.
            metadata: Key-value pairs.

        Returns:
            AddOn object as a dictionary.

        Raises:
            PLAN_NOT_FOUND: Plan not found.
            INVALID_TIER_STRUCTURE: Invalid tier structure.
        """
        if metadata is None:
            metadata = {}
        plan = self.config.plans.get(plan_id)
        if not plan:
            raise ValueError("PLAN_NOT_FOUND")
        if billing_scheme == "tiered" and tiers:
            if tiers[-1].get("up_to") != "inf":
                raise ValueError("INVALID_TIER_STRUCTURE")
        ts = _timestamp_str(self.config)
        aid = _new_id(self.config, "addon_")
        addon = AddOn(
            addon_id=aid, plan_id=plan_id, name=name,
            unit_amount=unit_amount, currency=currency,
            billing_scheme=billing_scheme, tiers=tiers,
            quantity_default=quantity_default,
            quantity_min=quantity_min, quantity_max=quantity_max,
            metadata=metadata, created_at=ts
        )
        self.config.addons[aid] = addon
        return addon.model_dump()

    @tool
    def retrieve_addon(self, addon_id: str) -> dict:
        """Returns a single AddOn by ID.

        Args:
            addon_id: ID of add-on.

        Returns:
            AddOn object as a dictionary.

        Raises:
            ADDON_NOT_FOUND: AddOn not found.
        """
        addon = self.config.addons.get(addon_id)
        if not addon:
            raise ValueError("ADDON_NOT_FOUND")
        return addon.model_dump()

    # -----------------------------------------------------------------------
    # Customer Management
    # -----------------------------------------------------------------------

    @tool
    def create_customer(
        self,
        name: str,
        email: str,
        phone: Optional[str] = None,
        currency: str = "usd",
        metadata: Optional[dict] = None
    ) -> dict:
        """Creates a new customer.

        Args:
            name: Full name or business name, max 256 chars.
            email: Email address, max 512 chars.
            phone: Phone number, max 20 chars.
            currency: Default currency.
            metadata: Key-value pairs.

        Returns:
            Customer object as a dictionary.

        Raises:
            INVALID_EMAIL: Email format is invalid.
        """
        if metadata is None:
            metadata = {}
        if not _validate_email(email):
            raise ValueError("INVALID_EMAIL")
        ts = _timestamp_str(self.config)
        cid = _new_id(self.config, "cus_")
        customer = Customer(
            customer_id=cid, name=name, email=email,
            phone=phone, currency=currency,
            metadata=metadata, created_at=ts
        )
        self.config.customers[cid] = customer
        return customer.model_dump()

    @tool
    def update_customer(
        self,
        customer_id: str,
        name: Optional[str] = None,
        email: Optional[str] = None,
        phone: Optional[str] = None,
        metadata: Optional[dict] = None
    ) -> dict:
        """Updates customer fields.

        Args:
            customer_id: ID of customer.
            name: Full name.
            email: Email address.
            phone: Phone number.
            metadata: Key-value pairs.

        Returns:
            Customer object as a dictionary.

        Raises:
            CUSTOMER_NOT_FOUND: Customer not found.
        """
        customer = self.config.customers.get(customer_id)
        if not customer:
            raise ValueError("CUSTOMER_NOT_FOUND")
        if name is not None:
            customer.name = name
        if email is not None:
            if not _validate_email(email):
                raise ValueError("INVALID_EMAIL")
            customer.email = email
        if phone is not None:
            customer.phone = phone
        if metadata is not None:
            customer.metadata = metadata
        return customer.model_dump()

    @tool
    def retrieve_customer(self, customer_id: str) -> dict:
        """Returns Customer object by ID.

        Args:
            customer_id: ID of customer.

        Returns:
            Customer object as a dictionary.

        Raises:
            CUSTOMER_NOT_FOUND: Customer not found.
        """
        customer = self.config.customers.get(customer_id)
        if not customer:
            raise ValueError("CUSTOMER_NOT_FOUND")
        return customer.model_dump()

    @tool
    def list_customers(
        self,
        limit: int = 10,
        starting_after: Optional[str] = None,
        email: Optional[str] = None
    ) -> dict:
        """Lists customers with pagination.

        Args:
            limit: Max results (1-100).
            starting_after: Cursor for pagination.
            email: Filter by email.

        Returns:
            Dictionary with 'data' list and 'has_more' boolean.
        """
        limit = max(1, min(100, limit))
        items = list(self.config.customers.values())
        if email is not None:
            items = [c for c in items if c.email == email]
        items.sort(key=lambda x: x.customer_id)
        if starting_after:
            idx = 0
            for i, c in enumerate(items):
                if c.customer_id == starting_after:
                    idx = i + 1
                    break
            items = items[idx:]
        has_more = len(items) > limit
        items = items[:limit]
        return {"data": [c.model_dump() for c in items], "has_more": has_more}

    # -----------------------------------------------------------------------
    # Coupon Management
    # -----------------------------------------------------------------------

    @tool
    def create_coupon(
        self,
        percent_off: Optional[float] = None,
        amount_off: Optional[int] = None,
        currency: Optional[str] = None,
        name: Optional[str] = None,
        duration: str = "once",
        duration_in_months: Optional[int] = None,
        max_redemptions: Optional[int] = None,
        redeem_by: Optional[int] = None,
        applies_to_products: Optional[list] = None
    ) -> dict:
        """Creates a coupon with discount rules.

        Args:
            percent_off: Percentage discount (0-100 exclusive).
            amount_off: Fixed amount discount in cents.
            currency: Required if amount_off, ISO 4217.
            name: Display name, max 40 chars.
            duration: once, forever, repeating.
            duration_in_months: Required if repeating, 1-12.
            max_redemptions: Maximum times redeemable.
            redeem_by: Unix timestamp expiry.
            applies_to_products: List of product IDs coupon applies to.

        Returns:
            Coupon object as a dictionary.

        Raises:
            MISSING_DISCOUNT_VALUE: Neither percent_off nor amount_off provided.
            BOTH_DISCOUNT_VALUES: Both percent_off and amount_off provided.
            INVALID_CURRENCY: Currency required for amount_off.
        """
        if percent_off is None and amount_off is None:
            raise ValueError("MISSING_DISCOUNT_VALUE")
        if percent_off is not None and amount_off is not None:
            raise ValueError("BOTH_DISCOUNT_VALUES")
        if amount_off is not None and not currency:
            raise ValueError("INVALID_CURRENCY")
        if duration == "repeating" and duration_in_months is None:
            raise ValueError("INVALID_CURRENCY")  # Using as generic error
        ts = _timestamp_str(self.config)
        cid = _new_id(self.config, "CPN_")
        coupon = Coupon(
            coupon_id=cid, name=name,
            percent_off=percent_off, amount_off=amount_off,
            currency=currency, duration=duration,
            duration_in_months=duration_in_months,
            max_redemptions=max_redemptions, redeem_by=redeem_by,
            applies_to_products=applies_to_products,
            created_at=ts
        )
        self.config.coupons[cid] = coupon
        return coupon.model_dump()

    @tool
    def retrieve_coupon(self, coupon_id: str) -> dict:
        """Returns a single Coupon by ID.

        Args:
            coupon_id: ID of coupon.

        Returns:
            Coupon object as a dictionary.

        Raises:
            COUPON_NOT_FOUND: Coupon not found.
        """
        coupon = self.config.coupons.get(coupon_id)
        if not coupon:
            raise ValueError("COUPON_NOT_FOUND")
        return coupon.model_dump()

    @tool
    def update_coupon(
        self,
        coupon_id: str,
        name: Optional[str] = None,
        max_redemptions: Optional[int] = None,
        redeem_by: Optional[int] = None,
        metadata: Optional[dict] = None
    ) -> dict:
        """Updates mutable coupon fields.

        Args:
            coupon_id: ID of coupon.
            name: Display name.
            max_redemptions: Maximum redemptions.
            redeem_by: Expiry timestamp.
            metadata: Key-value pairs.

        Returns:
            Coupon object as a dictionary.

        Raises:
            COUPON_NOT_FOUND: Coupon not found.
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
        if metadata is not None:
            pass  # Not a field on Coupon - silently ignore
        return coupon.model_dump()

    @tool
    def list_coupons(
        self,
        is_valid: Optional[bool] = None,
        limit: int = 20
    ) -> dict:
        """Lists coupons with optional valid filter and pagination.

        Args:
            is_valid: Filter by validity.
            limit: Max results (1-100).

        Returns:
            Dictionary with 'data' list and 'has_more' boolean.
        """
        limit = max(1, min(100, limit))
        items = list(self.config.coupons.values())
        if is_valid is not None:
            items = [c for c in items if c.is_valid == is_valid]
        items.sort(key=lambda x: x.coupon_id)
        has_more = len(items) > limit
        items = items[:limit]
        return {"data": [c.model_dump() for c in items], "has_more": has_more}

    # -----------------------------------------------------------------------
    # Subscription Operations (Core)
    # -----------------------------------------------------------------------

    @tool
    def create_subscription(
        self,
        customer_id: str,
        items: list,
        currency: str = "usd",
        collection_method: str = "charge_automatically",
        trial_period_days: int = 0,
        trial_end: Optional[int] = None,
        billing_cycle_anchor: Optional[int] = None,
        coupon_ids: Optional[list] = None,
        metadata: Optional[dict] = None
    ) -> dict:
        """Creates a subscription for a customer on one or more plans.

        Args:
            customer_id: ID of customer.
            items: List of items: [{plan_id, addon_id?, quantity?}].
            currency: Billing currency.
            collection_method: charge_automatically or send_invoice.
            trial_period_days: Free trial days.
            trial_end: Unix timestamp for trial end.
            billing_cycle_anchor: Unix timestamp for first billing period start.
            coupon_ids: List of coupon IDs to apply.
            metadata: Key-value pairs.

        Returns:
            Subscription object as a dictionary.

        Raises:
            CUSTOMER_NOT_FOUND: Customer not found.
            PLAN_NOT_FOUND: Plan not found.
            PLAN_INACTIVE: Plan is inactive.
            MAX_SUBSCRIPTIONS_EXCEEDED: Too many active subscriptions.
            MAX_ITEMS_EXCEEDED: Too many items (>20).
            INVALID_COUPON: Coupon validation failed.
            METERED_REQUIRES_QUANTITY: Metered items must have quantity=0.
            INVALID_CURRENCY_MISMATCH: Currency mismatch.
        """
        if metadata is None:
            metadata = {}
        customer = self.config.customers.get(customer_id)
        if not customer:
            raise ValueError("CUSTOMER_NOT_FOUND")

        now = _now(self.config)
        ts = _timestamp_str(self.config)

        # Count active subscriptions
        active_subs = sum(1 for s in self.config.subscriptions.values()
                          if s.customer_id == customer_id and s.status in ("active", "trialing", "past_due", "incomplete"))
        if active_subs >= 500:
            raise ValueError("MAX_SUBSCRIPTIONS_EXCEEDED")

        if len(items) > 20:
            raise ValueError("MAX_ITEMS_EXCEEDED")

        # Validate items
        resolved_items = []
        for item_data in items:
            plan_id = item_data.get("plan_id")
            if isinstance(plan_id, dict):
                plan_id = plan_id.get("plan_id", plan_id.get("id"))
            plan = self.config.plans.get(plan_id)
            if not plan:
                raise ValueError("PLAN_NOT_FOUND")
            if not plan.is_active:
                raise ValueError("PLAN_INACTIVE")
            addon_id = item_data.get("addon_id")
            if addon_id:
                addon = self.config.addons.get(addon_id)
                if not addon or addon.plan_id != plan_id:
                    raise ValueError("ADDON_INVALID_FOR_PLAN")
            qty = item_data.get("quantity", 1)
            if plan.usage_type == "metered":
                qty = 0  # G16: Metered items set quantity to 0
            resolved_items.append({"plan": plan, "addon_id": addon_id, "quantity": qty, "plan_id": plan_id})

        # Check currency consistency
        for ri in resolved_items:
            if ri["plan"].currency != currency:
                raise ValueError("INVALID_CURRENCY_MISMATCH")

        # Lock plans BEFORE any entity creation (C6 fix)
        for ri in resolved_items:
            self.config.locked_plans.append(ri["plan_id"])

        # Determine trial parameters
        effective_trial_days = trial_period_days
        if trial_end is not None:
            effective_trial_seconds = max(0, trial_end - now)
            effective_trial_days = effective_trial_seconds // 86400

        # Set billing cycle anchor
        if billing_cycle_anchor is not None:
            anchor = billing_cycle_anchor
        else:
            anchor = now

        period_start = anchor
        if effective_trial_days > 0:
            # Trial period
            trial_end_ts = now + _days_to_seconds(effective_trial_days)
            period_start = trial_end_ts
        else:
            trial_end_ts = None

        # Calculate first period end
        # Use the plan's interval from the first item
        first_plan = resolved_items[0]["plan"]
        interval_seconds = _get_interval_seconds(first_plan.interval, first_plan.interval_count)
        period_end = period_start + interval_seconds

        # Status determination
        if effective_trial_days > 0:
            status = "trialing"
            trial_start_ts = now
        else:
            status = "incomplete"
            trial_start_ts = None
            trial_end_ts = None

        sub_id = _new_id(self.config, "sub_")
        sub = Subscription(
            subscription_id=sub_id,
            customer_id=customer_id,
            status=status,
            currency=currency,
            collection_method=collection_method,
            billing_cycle_anchor=anchor,
            current_period_start=period_start,
            current_period_end=period_end,
            trial_start=trial_start_ts,
            trial_end=trial_end_ts,
            created_at=ts,
            metadata=metadata
        )
        self.config.subscriptions[sub_id] = sub

        # Create subscription items
        created_items = []
        for ri in resolved_items:
            plan = ri["plan"]
            item_id = _new_id(self.config, "si_")
            si = SubscriptionItem(
                item_id=item_id,
                subscription_id=sub_id,
                plan_id=ri["plan_id"],
                addon_id=ri["addon_id"],
                quantity=ri["quantity"],
                current_period_start=period_start,
                current_period_end=period_end,
                created_at=ts
            )
            self.config.subscription_items[item_id] = si
            created_items.append(si)

        # Apply coupons
        if coupon_ids:
            for cid in coupon_ids:
                coupon = self.config.coupons.get(cid)
                if not coupon:
                    raise ValueError("INVALID_COUPON")
                try:
                    _apply_coupon_to_subscription_internal(sub, coupon, self.config, now)
                except ValueError as e:
                    raise ValueError(str(e))

        # Generate first invoice
        if effective_trial_days > 0:
            # Trial: generate $0 invoice
            inv = _generate_invoice(sub, created_items, "subscription_create", self.config, now, is_preview=False)
            inv.subtotal = 0
            inv.total = 0
            inv.amount_due = 0
            inv.amount_remaining = 0
            self.config.invoices[inv.invoice_id] = inv
            sub.latest_invoice_id = inv.invoice_id
            # For trial, invoice is auto-paid at $0
            inv.status = "paid"
            inv.amount_paid = 0
            inv.paid_at = now
        else:
            # No trial: generate invoice and attempt payment
            _create_invoice_and_finalize(sub, created_items, "subscription_create", self.config, now)

        return sub.model_dump()

    @tool
    def update_subscription(
        self,
        subscription_id: str,
        items: Optional[list] = None,
        coupon_ids: Optional[list] = None,
        trial_end: Optional[str] = None,
        proration_behavior: str = "create_prorations",
        collection_method: Optional[str] = None,
        cancel_at_period_end: Optional[bool] = None,
        metadata: Optional[dict] = None
    ) -> dict:
        """Updates subscription items, quantity, coupons, or settings.

        Args:
            subscription_id: ID of subscription.
            items: New item list: [{item_id?, plan_id?, addon_id?, quantity?}].
            coupon_ids: New list of coupon IDs (pass [] to remove all).
            trial_end: New trial end timestamp or 'now'.
            proration_behavior: create_prorations, always_invoice, none.
            collection_method: charge_automatically or send_invoice.
            cancel_at_period_end: Whether to cancel at period end.
            metadata: Key-value pairs.

        Returns:
            Subscription object as a dictionary.

        Raises:
            SUBSCRIPTION_NOT_FOUND: Subscription not found.
            SUBSCRIPTION_TERMINAL: Subscription is in terminal state.
            PLAN_NOT_FOUND: Plan not found.
            INVALID_PRORATION_BEHAVIOR: Invalid proration_behavior.
        """
        sub = self.config.subscriptions.get(subscription_id)
        if not sub:
            raise ValueError("SUBSCRIPTION_NOT_FOUND")
        if sub.status in ("canceled", "unpaid", "incomplete_expired"):
            raise ValueError("SUBSCRIPTION_TERMINAL")
        if proration_behavior not in ("create_prorations", "always_invoice", "none"):
            raise ValueError("INVALID_PRORATION_BEHAVIOR")

        now = _now(self.config)
        ts = _timestamp_str(self.config)

        if collection_method is not None:
            sub.collection_method = collection_method
        if cancel_at_period_end is not None:
            sub.cancel_at_period_end = cancel_at_period_end
        if metadata is not None:
            sub.metadata = metadata
        if trial_end is not None:
            if trial_end == "now":
                sub.trial_end = now
            else:
                try:
                    sub.trial_end = int(trial_end)
                except ValueError:
                    sub.trial_end = now

        # Handle coupon changes
        if coupon_ids is not None:
            # Remove existing discounts
            to_remove = [d for d in self.config.discounts.values() if d.subscription_id == subscription_id]
            for d in to_remove:
                del self.config.discounts[d.discount_id]
            # Apply new coupons
            for cid in coupon_ids:
                coupon = self.config.coupons.get(cid)
                if not coupon:
                    raise ValueError("INVALID_COUPON")
                _apply_coupon_to_subscription_internal(sub, coupon, self.config, now)

        # Handle items changes
        if items is not None:
            if len(items) > 20:
                raise ValueError("MAX_ITEMS_EXCEEDED")

            # Get current items
            current_items = [si for si in self.config.subscription_items.values()
                             if si.subscription_id == subscription_id]

            # Build new item list
            new_items = []
            for item_data in items:
                item_id = item_data.get("item_id")
                plan_id = item_data.get("plan_id")
                addon_id = item_data.get("addon_id")
                quantity = item_data.get("quantity", 1)

                if item_id:
                    si = self.config.subscription_items.get(item_id)
                    if si and si.subscription_id == subscription_id:
                        old_qty = si.quantity
                        plan = self.config.plans.get(si.plan_id)
                        if plan and plan.usage_type == "metered":
                            quantity = 0
                        # Proration
                        if proration_behavior != "none" and quantity != old_qty:
                            credit = _compute_proration_credit(sub, si, quantity, plan, self.config, now)
                            if credit != 0:
                                # Create proration line item
                                li_id = _new_id(self.config, "il_")
                                li = InvoiceLineItem(
                                    line_item_id=li_id,
                                    invoice_id="proration",
                                    description=f"Proration for {plan.nickname or plan_id}",
                                    amount=credit,
                                    currency=sub.currency,
                                    quantity=1,
                                    unit_amount=credit,
                                    period_start=sub.current_period_start,
                                    period_end=sub.current_period_end,
                                    is_proration=True,
                                    is_discountable=False,
                                    plan_id=plan_id,
                                    subscription_item_id=item_id,
                                    type="proration"
                                )
                                # If always_invoice, create invoice now
                                if proration_behavior == "always_invoice":
                                    inv = Invoice(
                                        invoice_id=_new_id(self.config, "in_"),
                                        customer_id=sub.customer_id,
                                        subscription_id=subscription_id,
                                        status="draft",
                                        number=str(self.config.next_invoice_number),
                                        currency=sub.currency,
                                        subtotal=credit,
                                        total=credit,
                                        amount_due=credit,
                                        amount_remaining=credit,
                                        collection_method=sub.collection_method,
                                        billing_reason="subscription_update",
                                        period_start=sub.current_period_start,
                                        period_end=sub.current_period_end,
                                        created_at=ts
                                    )
                                    self.config.next_invoice_number += 1
                                    self.config.invoices[inv.invoice_id] = inv
                                    li.invoice_id = inv.invoice_id
                                    self.config.invoice_line_items[li_id] = li
                                    inv.subtotal = credit
                                    inv.total = credit
                                    if credit <= 0:
                                        inv.amount_due = 0
                                        inv.amount_remaining = 0
                                        inv.status = "paid"
                        si.quantity = quantity
                        new_items.append(si)
                elif plan_id:
                    plan = self.config.plans.get(plan_id)
                    if not plan:
                        raise ValueError("PLAN_NOT_FOUND")
                    if plan.usage_type == "metered":
                        quantity = 0
                    # Check if already exists
                    existing = [si for si in current_items if si.plan_id == plan_id and si.addon_id == addon_id]
                    if existing:
                        si = existing[0]
                        old_qty = si.quantity
                        if proration_behavior != "none" and quantity != old_qty:
                            credit = _compute_proration_credit(sub, si, quantity, plan, self.config, now)
                            if credit != 0:
                                li_id = _new_id(self.config, "il_")
                                li = InvoiceLineItem(
                                    line_item_id=li_id,
                                    invoice_id="proration",
                                    description=f"Proration for {plan.nickname or plan_id}",
                                    amount=credit,
                                    currency=sub.currency,
                                    quantity=1,
                                    unit_amount=credit,
                                    period_start=sub.current_period_start,
                                    period_end=sub.current_period_end,
                                    is_proration=True,
                                    is_discountable=False,
                                    plan_id=plan_id,
                                    subscription_item_id=si.item_id,
                                    type="proration"
                                )
                        si.quantity = quantity
                        new_items.append(si)
                    else:
                        # Lock plan BEFORE creating entity (C6 fix)
                        self.config.locked_plans.append(plan_id)
                        # New item
                        si_id = _new_id(self.config, "si_")
                        si = SubscriptionItem(
                            item_id=si_id,
                            subscription_id=subscription_id,
                            plan_id=plan_id,
                            addon_id=addon_id,
                            quantity=quantity,
                            current_period_start=sub.current_period_start,
                            current_period_end=sub.current_period_end,
                            created_at=ts
                        )
                        self.config.subscription_items[si_id] = si
                        new_items.append(si)

            # Check last item guard
            if not new_items:
                raise ValueError("LAST_ITEM")

            # Remove items not in new list
            new_item_ids = {si.item_id for si in new_items if si.item_id}
            for si in current_items:
                if si.item_id not in new_item_ids:
                    del self.config.subscription_items[si.item_id]

        return sub.model_dump()

    @tool
    def cancel_subscription(
        self,
        subscription_id: str,
        cancel_at_period_end: bool = False,
        proration_behavior: str = "create_prorations",
        metadata: Optional[dict] = None
    ) -> dict:
        """Cancels a subscription.

        Args:
            subscription_id: ID of subscription.
            cancel_at_period_end: False = immediate, True = at period end.
            proration_behavior: Only for immediate: create_prorations, always_invoice, none.
            metadata: Key-value pairs.

        Returns:
            Subscription object as a dictionary.

        Raises:
            SUBSCRIPTION_NOT_FOUND: Subscription not found.
            SUBSCRIPTION_ALREADY_CANCELED: Subscription already canceled.
        """
        sub = self.config.subscriptions.get(subscription_id)
        if not sub:
            raise ValueError("SUBSCRIPTION_NOT_FOUND")
        if sub.status in ("canceled", "unpaid", "incomplete_expired"):
            raise ValueError("SUBSCRIPTION_ALREADY_CANCELED")

        now = _now(self.config)
        ts = _timestamp_str(self.config)

        if cancel_at_period_end:
            sub.cancel_at_period_end = True
            return sub.model_dump()

        # Immediate cancellation - G5: generate proration credit for unused time
        if proration_behavior != "none":
            items = [si for si in self.config.subscription_items.values() if si.subscription_id == subscription_id]
            for si in items:
                plan = self.config.plans.get(si.plan_id)
                if plan:
                    period_start = sub.current_period_start
                    period_end = sub.current_period_end
                    total_duration = period_end - period_start
                    if total_duration > 0:
                        remaining = period_end - now
                        old_total = _get_plan_unit_amount(plan, si.quantity)
                        credit = - (old_total * remaining // total_duration)
                        if credit < 0:
                            li_id = _new_id(self.config, "il_")
                            li = InvoiceLineItem(
                                line_item_id=li_id,
                                invoice_id="cancel_credit",
                                description=f"Credit for unused {plan.nickname or plan_id}",
                                amount=credit,
                                currency=sub.currency,
                                quantity=1,
                                unit_amount=credit,
                                period_start=period_start,
                                period_end=period_end,
                                is_proration=True,
                                is_discountable=False,
                                plan_id=si.plan_id,
                                subscription_item_id=si.item_id,
                                type="proration"
                            )
                            if proration_behavior == "always_invoice":
                                inv = Invoice(
                                    invoice_id=_new_id(self.config, "in_"),
                                    customer_id=sub.customer_id,
                                    subscription_id=subscription_id,
                                    status="draft",
                                    number=str(self.config.next_invoice_number),
                                    currency=sub.currency,
                                    subtotal=credit,
                                    total=credit,
                                    amount_due=credit,
                                    amount_remaining=credit,
                                    collection_method=sub.collection_method,
                                    billing_reason="subscription_update",
                                    period_start=period_start,
                                    period_end=period_end,
                                    created_at=ts
                                )
                                self.config.next_invoice_number += 1
                                self.config.invoices[inv.invoice_id] = inv
                                li.invoice_id = inv.invoice_id
                                self.config.invoice_line_items[li_id] = li
                                if credit <= 0:
                                    inv.amount_due = 0
                                    inv.amount_remaining = 0
                                    inv.status = "paid"

                                # G2 fix: Handle coupon lifecycle for cancellation-generated invoices
                                # Collect active discounts for this subscription and apply once removal
                                active_discounts = []
                                for disc in self.config.discounts.values():
                                    if disc.subscription_id == subscription_id:
                                        if disc.end_date is None or now <= disc.end_date:
                                            active_discounts.append(disc)
                                used_ids = [d.discount_id for d in active_discounts]
                                _remove_consumed_coupons(subscription_id, self.config, now, used_ids)

        sub.status = "canceled"
        sub.canceled_at = now
        sub.ended_at = now
        if metadata is not None:
            sub.metadata = metadata

        return sub.model_dump()

    @tool
    def retrieve_subscription(self, subscription_id: str) -> dict:
        """Returns full Subscription object with items.

        Args:
            subscription_id: ID of subscription.

        Returns:
            Subscription object as a dictionary.

        Raises:
            SUBSCRIPTION_NOT_FOUND: Subscription not found.
        """
        sub = self.config.subscriptions.get(subscription_id)
        if not sub:
            raise ValueError("SUBSCRIPTION_NOT_FOUND")
        result = sub.model_dump()
        items = [si.model_dump() for si in self.config.subscription_items.values()
                 if si.subscription_id == subscription_id]
        result["items"] = items
        return result

    @tool
    def list_subscriptions(
        self,
        customer_id: Optional[str] = None,
        status: Optional[str] = None,
        plan_id: Optional[str] = None,
        limit: int = 20,
        starting_after: Optional[str] = None
    ) -> dict:
        """Lists subscriptions with filters.

        Args:
            customer_id: Filter by customer.
            status: Filter by status.
            plan_id: Filter by plan.
            limit: Max results (1-100).
            starting_after: Cursor for pagination.

        Returns:
            Dictionary with 'data' list and 'has_more' boolean.
        """
        limit = max(1, min(100, limit))
        items = list(self.config.subscriptions.values())
        if customer_id is not None:
            items = [s for s in items if s.customer_id == customer_id]
        if status is not None:
            items = [s for s in items if s.status == status]
        if plan_id is not None:
            sub_ids_with_plan = {si.subscription_id for si in self.config.subscription_items.values()
                                 if si.plan_id == plan_id}
            items = [s for s in items if s.subscription_id in sub_ids_with_plan]
        items.sort(key=lambda x: x.subscription_id)
        if starting_after:
            idx = 0
            for i, s in enumerate(items):
                if s.subscription_id == starting_after:
                    idx = i + 1
                    break
            items = items[idx:]
        has_more = len(items) > limit
        items = items[:limit]
        return {"data": [s.model_dump() for s in items], "has_more": has_more}

    # -----------------------------------------------------------------------
    # Subscription Item Management
    # -----------------------------------------------------------------------

    @tool
    def add_subscription_item(
        self,
        subscription_id: str,
        plan_id: str,
        addon_id: Optional[str] = None,
        quantity: int = 1,
        proration_behavior: str = "create_prorations"
    ) -> dict:
        """Adds a new item (plan/add-on) to an existing subscription.

        Args:
            subscription_id: ID of subscription.
            plan_id: ID of plan.
            addon_id: ID of add-on.
            quantity: Number of units.
            proration_behavior: Proration mode.

        Returns:
            Updated Subscription object as a dictionary.

        Raises:
            SUBSCRIPTION_NOT_FOUND: Subscription not found.
            ITEM_LIMIT_EXCEEDED: Too many items (>=20).
        """
        sub = self.config.subscriptions.get(subscription_id)
        if not sub:
            raise ValueError("SUBSCRIPTION_NOT_FOUND")
        if sub.status in ("canceled", "unpaid", "incomplete_expired"):
            raise ValueError("SUBSCRIPTION_TERMINAL")

        current_count = sum(1 for si in self.config.subscription_items.values()
                            if si.subscription_id == subscription_id)
        if current_count >= 20:
            raise ValueError("ITEM_LIMIT_EXCEEDED")

        plan = self.config.plans.get(plan_id)
        if not plan:
            raise ValueError("PLAN_NOT_FOUND")

        ts = _timestamp_str(self.config)
        now = _now(self.config)

        if plan.usage_type == "metered":
            quantity = 0

        # Lock plan BEFORE creating entity (C6 fix)
        self.config.locked_plans.append(plan_id)

        si_id = _new_id(self.config, "si_")
        si = SubscriptionItem(
            item_id=si_id,
            subscription_id=subscription_id,
            plan_id=plan_id,
            addon_id=addon_id,
            quantity=quantity,
            current_period_start=sub.current_period_start,
            current_period_end=sub.current_period_end,
            created_at=ts
        )
        self.config.subscription_items[si_id] = si

        # Proration for adding a new item mid-period
        if proration_behavior != "none":
            period_start = sub.current_period_start
            period_end = sub.current_period_end
            total_duration = period_end - period_start
            if total_duration > 0:
                remaining = period_end - now
                new_total = _get_plan_unit_amount(plan, quantity)
                charge = new_total * remaining // total_duration
                if charge > 0:
                    li_id = _new_id(self.config, "il_")
                    li = InvoiceLineItem(
                        line_item_id=li_id,
                        invoice_id="proration",
                        description=f"Proration for adding {plan.nickname or plan_id}",
                        amount=charge,
                        currency=sub.currency,
                        quantity=1,
                        unit_amount=charge,
                        period_start=period_start,
                        period_end=period_end,
                        is_proration=True,
                        is_discountable=False,
                        plan_id=plan_id,
                        subscription_item_id=si_id,
                        type="proration"
                    )
                    if proration_behavior == "always_invoice":
                        inv = Invoice(
                            invoice_id=_new_id(self.config, "in_"),
                            customer_id=sub.customer_id,
                            subscription_id=subscription_id,
                            status="draft",
                            number=str(self.config.next_invoice_number),
                            currency=sub.currency,
                            subtotal=charge,
                            total=charge,
                            amount_due=charge,
                            amount_remaining=charge,
                            collection_method=sub.collection_method,
                            billing_reason="subscription_update",
                            period_start=period_start,
                            period_end=period_end,
                            created_at=ts
                        )
                        self.config.next_invoice_number += 1
                        self.config.invoices[inv.invoice_id] = inv
                        li.invoice_id = inv.invoice_id
                        self.config.invoice_line_items[li_id] = li

        return self.retrieve_subscription(subscription_id)

    @tool
    def update_subscription_item(
        self,
        item_id: str,
        quantity: Optional[int] = None,
        proration_behavior: str = "create_prorations"
    ) -> dict:
        """Changes quantity on a subscription item.

        Args:
            item_id: ID of subscription item.
            quantity: New quantity.
            proration_behavior: Proration mode.

        Returns:
            Updated Subscription object as a dictionary.

        Raises:
            ITEM_NOT_FOUND: Item not found.
            INVALID_QUANTITY: Invalid quantity.
        """
        si = self.config.subscription_items.get(item_id)
        if not si:
            raise ValueError("ITEM_NOT_FOUND")

        sub = self.config.subscriptions.get(si.subscription_id)
        if not sub:
            raise ValueError("SUBSCRIPTION_NOT_FOUND")

        plan = self.config.plans.get(si.plan_id)
        if plan and plan.usage_type == "metered":
            raise ValueError("INVALID_QUANTITY")

        if quantity is not None:
            old_qty = si.quantity
            si.quantity = quantity

            if proration_behavior != "none" and quantity != old_qty and plan:
                now = _now(self.config)
                ts = _timestamp_str(self.config)
                credit = _compute_proration_credit(sub, si, quantity, plan, self.config, now)
                if credit != 0:
                    li_id = _new_id(self.config, "il_")
                    li = InvoiceLineItem(
                        line_item_id=li_id,
                        invoice_id="proration",
                        description=f"Proration for {plan.nickname or si.plan_id}",
                        amount=credit,
                        currency=sub.currency,
                        quantity=1,
                        unit_amount=credit,
                        period_start=sub.current_period_start,
                        period_end=sub.current_period_end,
                        is_proration=True,
                        is_discountable=False,
                        plan_id=si.plan_id,
                        subscription_item_id=item_id,
                        type="proration"
                    )
                    if proration_behavior == "always_invoice":
                        inv = Invoice(
                            invoice_id=_new_id(self.config, "in_"),
                            customer_id=sub.customer_id,
                            subscription_id=si.subscription_id,
                            status="draft",
                            number=str(self.config.next_invoice_number),
                            currency=sub.currency,
                            subtotal=credit,
                            total=credit,
                            amount_due=credit,
                            amount_remaining=credit,
                            collection_method=sub.collection_method,
                            billing_reason="subscription_update",
                            period_start=sub.current_period_start,
                            period_end=sub.current_period_end,
                            created_at=ts
                        )
                        self.config.next_invoice_number += 1
                        self.config.invoices[inv.invoice_id] = inv
                        li.invoice_id = inv.invoice_id
                        self.config.invoice_line_items[li_id] = li

        return self.retrieve_subscription(si.subscription_id)

    @tool
    def remove_subscription_item(
        self,
        item_id: str,
        proration_behavior: str = "create_prorations"
    ) -> dict:
        """Removes an item from a subscription.

        Args:
            item_id: ID of subscription item.
            proration_behavior: Proration mode.

        Returns:
            Updated Subscription object as a dictionary.

        Raises:
            ITEM_NOT_FOUND: Item not found.
            LAST_ITEM: Cannot remove the last item.
        """
        si = self.config.subscription_items.get(item_id)
        if not si:
            raise ValueError("ITEM_NOT_FOUND")

        # Check if last item
        sub = self.config.subscriptions.get(si.subscription_id)
        if not sub:
            raise ValueError("SUBSCRIPTION_NOT_FOUND")

        remaining = [s for s in self.config.subscription_items.values()
                     if s.subscription_id == si.subscription_id and s.item_id != item_id]
        if not remaining:
            raise ValueError("LAST_ITEM")

        sub_id = si.subscription_id
        plan = self.config.plans.get(si.plan_id)

        # Proration credit for removed item
        if proration_behavior != "none" and plan:
            now = _now(self.config)
            ts = _timestamp_str(self.config)
            period_start = sub.current_period_start
            period_end = sub.current_period_end
            total_duration = period_end - period_start
            if total_duration > 0:
                remaining_sec = period_end - now
                old_total = _get_plan_unit_amount(plan, si.quantity)
                credit = - (old_total * remaining_sec // total_duration)
                if credit < 0:
                    li_id = _new_id(self.config, "il_")
                    li = InvoiceLineItem(
                        line_item_id=li_id,
                        invoice_id="proration",
                        description=f"Credit for removing {plan.nickname or si.plan_id}",
                        amount=credit,
                        currency=sub.currency,
                        quantity=1,
                        unit_amount=credit,
                        period_start=period_start,
                        period_end=period_end,
                        is_proration=True,
                        is_discountable=False,
                        plan_id=si.plan_id,
                        subscription_item_id=item_id,
                        type="proration"
                    )
                    if proration_behavior == "always_invoice":
                        inv = Invoice(
                            invoice_id=_new_id(self.config, "in_"),
                            customer_id=sub.customer_id,
                            subscription_id=sub_id,
                            status="draft",
                            number=str(self.config.next_invoice_number),
                            currency=sub.currency,
                            subtotal=credit,
                            total=credit,
                            amount_due=credit,
                            amount_remaining=credit,
                            collection_method=sub.collection_method,
                            billing_reason="subscription_update",
                            period_start=period_start,
                            period_end=period_end,
                            created_at=ts
                        )
                        self.config.next_invoice_number += 1
                        self.config.invoices[inv.invoice_id] = inv
                        li.invoice_id = inv.invoice_id
                        self.config.invoice_line_items[li_id] = li

        del self.config.subscription_items[item_id]
        return self.retrieve_subscription(sub_id)

    # -----------------------------------------------------------------------
    # Usage Recording
    # -----------------------------------------------------------------------

    @tool
    def create_usage_record(
        self,
        subscription_item_id: str,
        quantity: int,
        timestamp: Optional[int] = None,
        action: str = "increment"
    ) -> dict:
        """Records usage for a metered subscription item.

        Args:
            subscription_item_id: ID of metered subscription item.
            quantity: Usage quantity.
            timestamp: Unix timestamp of usage.
            action: increment or set.

        Returns:
            UsageRecord object as a dictionary.

        Raises:
            ITEM_NOT_FOUND: Item not found.
            ITEM_NOT_METERED: Item is not metered.
            TIMESTAMP_OUTSIDE_PERIOD: Timestamp outside billing period.
        """
        si = self.config.subscription_items.get(subscription_item_id)
        if not si:
            raise ValueError("ITEM_NOT_FOUND")

        plan = self.config.plans.get(si.plan_id)
        if not plan or plan.usage_type != "metered":
            raise ValueError("ITEM_NOT_METERED")  # G15

        now = _now(self.config)
        ts = timestamp if timestamp is not None else now

        if ts < si.current_period_start or ts > si.current_period_end:
            raise ValueError("TIMESTAMP_OUTSIDE_PERIOD")

        sub = self.config.subscriptions.get(si.subscription_id)
        if sub and sub.status not in ("active", "trialing"):
            raise ValueError("TIMESTAMP_OUTSIDE_PERIOD")

        ts_str = _timestamp_str(self.config)
        rid = _new_id(self.config, "mbur_")
        ur = UsageRecord(
            record_id=rid,
            subscription_item_id=subscription_item_id,
            quantity=quantity,
            timestamp=ts,
            action=action,
            created_at=ts_str
        )
        self.config.usage_records[rid] = ur
        return ur.model_dump()

    @tool
    def get_usage_summary(self, subscription_item_id: str) -> dict:
        """Returns total usage for a metered subscription item in the current period.

        Args:
            subscription_item_id: ID of metered subscription item.

        Returns:
            Dictionary with total_quantity, records_count, period_start, period_end.

        Raises:
            ITEM_NOT_FOUND: Item not found.
            ITEM_NOT_METERED: Item is not metered.
        """
        si = self.config.subscription_items.get(subscription_item_id)
        if not si:
            raise ValueError("ITEM_NOT_FOUND")

        plan = self.config.plans.get(si.plan_id)
        if not plan or plan.usage_type != "metered":
            raise ValueError("ITEM_NOT_METERED")

        total = 0
        count = 0
        for ur in self.config.usage_records.values():
            if ur.subscription_item_id == subscription_item_id and ur.timestamp >= si.current_period_start and ur.timestamp <= si.current_period_end:
                count += 1
                if ur.action == "set":
                    total = ur.quantity
                else:
                    total += ur.quantity

        return {
            "total_quantity": total,
            "records_count": count,
            "period_start": si.current_period_start,
            "period_end": si.current_period_end
        }

    # -----------------------------------------------------------------------
    # Invoice Operations
    # -----------------------------------------------------------------------

    @tool
    def preview_invoice(
        self,
        customer_id: Optional[str] = None,
        subscription_id: Optional[str] = None,
        items: Optional[list] = None,
        coupon_ids: Optional[list] = None,
        proration_date: Optional[int] = None
    ) -> dict:
        """Previews what the next invoice would look like.

        Args:
            customer_id: ID of customer.
            subscription_id: ID of subscription.
            items: Simulated item changes.
            coupon_ids: Simulated coupon IDs.
            proration_date: Unix timestamp for proration calculation.

        Returns:
            Simulated Invoice object as a dictionary (prefixed 'upcoming_in_').

        Raises:
            CUSTOMER_NOT_FOUND: Customer not found.
            SUBSCRIPTION_NOT_FOUND: Subscription not found.
        """
        if not subscription_id and not customer_id:
            raise ValueError("SUBSCRIPTION_NOT_FOUND")

        sub = self.config.subscriptions.get(subscription_id) if subscription_id else None
        if not sub:
            # Find first subscription for customer
            for s in self.config.subscriptions.values():
                if s.customer_id == customer_id:
                    sub = s
                    break
        if not sub:
            raise ValueError("SUBSCRIPTION_NOT_FOUND")

        # G17: Return simulated invoice
        now = _now(self.config)
        inv = _generate_invoice(sub, [si for si in self.config.subscription_items.values()
                                       if si.subscription_id == sub.subscription_id],
                                "subscription_cycle", self.config, now, is_preview=True)
        # Override ID to use upcoming prefix
        inv.invoice_id = f"upcoming_in_{self.config.id_counter}"
        self.config.id_counter += 1
        return inv.model_dump()

    @tool
    def finalize_invoice(self, invoice_id: str) -> dict:
        """Finalizes a draft invoice, transitioning it to 'open'.

        Args:
            invoice_id: ID of invoice.

        Returns:
            Invoice object as a dictionary.

        Raises:
            INVOICE_NOT_FOUND: Invoice not found.
            INVOICE_NOT_DRAFT: Invoice is not in draft status.
        """
        inv = self.config.invoices.get(invoice_id)
        if not inv:
            raise ValueError("INVOICE_NOT_FOUND")
        if inv.status != "draft":
            raise ValueError("INVOICE_NOT_DRAFT")

        inv.status = "open"

        # G14: If auto_advance and charge_automatically, attempt payment
        if inv.auto_advance and inv.collection_method == "charge_automatically" and inv.amount_due > 0:
            sub = self.config.subscriptions.get(inv.subscription_id) if inv.subscription_id else None
            rng_seed = f"finalize_{invoice_id}_{self.config.id_counter}"
            self.config.id_counter += 1
            rng = random.Random(rng_seed)
            if rng.random() < 0.9 and (sub is None or sub.default_payment_method):
                inv.amount_paid = inv.total
                inv.amount_remaining = 0
                inv.status = "paid"
                inv.paid_at = _now(self.config)
                if sub and sub.status == "past_due":
                    sub.status = "active"
            else:
                # Payment failed
                if sub:
                    sub.status = "past_due"
                    _schedule_dunning(inv, sub, self.config, _now(self.config))

        return inv.model_dump()

    @tool
    def pay_invoice(
        self,
        invoice_id: str,
        payment_method: Optional[str] = None
    ) -> dict:
        """Attempts to pay an open invoice.

        Args:
            invoice_id: ID of invoice.
            payment_method: Payment method id.

        Returns:
            Invoice object as a dictionary.

        Raises:
            INVOICE_NOT_FOUND: Invoice not found.
            INVOICE_NOT_OPEN: Invoice is not open.
            INVOICE_ALREADY_PAID: Invoice already paid.
            PAYMENT_FAILED: Payment failed.
            NO_PAYMENT_METHOD: No payment method.
        """
        inv = self.config.invoices.get(invoice_id)
        if not inv:
            raise ValueError("INVOICE_NOT_FOUND")
        if inv.status == "paid":
            raise ValueError("INVOICE_ALREADY_PAID")
        if inv.status != "open":
            raise ValueError("INVOICE_NOT_OPEN")

        sub = self.config.subscriptions.get(inv.subscription_id) if inv.subscription_id else None
        pm = payment_method or (sub.default_payment_method if sub else None)

        if not pm:
            raise ValueError("NO_PAYMENT_METHOD")

        # G13: 90% success rate
        rng_seed = f"pay_{invoice_id}_{self.config.id_counter}"
        self.config.id_counter += 1
        rng = random.Random(rng_seed)
        if rng.random() < 0.9:
            inv.amount_paid = inv.total
            inv.amount_remaining = 0
            inv.status = "paid"
            inv.paid_at = _now(self.config)
            if sub and sub.status == "past_due":
                sub.status = "active"
            return inv.model_dump()
        else:
            raise ValueError("PAYMENT_FAILED")

    @tool
    def void_invoice(self, invoice_id: str) -> dict:
        """Voids an open invoice.

        Args:
            invoice_id: ID of invoice.

        Returns:
            Invoice object as a dictionary.

        Raises:
            INVOICE_NOT_FOUND: Invoice not found.
            INVOICE_NOT_OPEN: Invoice is not open.
            INVOICE_ALREADY_PAID: Invoice already paid.
        """
        inv = self.config.invoices.get(invoice_id)
        if not inv:
            raise ValueError("INVOICE_NOT_FOUND")
        if inv.status == "paid":
            raise ValueError("INVOICE_ALREADY_PAID")
        if inv.status not in ("open", "draft", "uncollectible"):
            raise ValueError("INVOICE_NOT_OPEN")

        inv.status = "void"
        inv.voided_at = _now(self.config)
        return inv.model_dump()

    @tool
    def retrieve_invoice(self, invoice_id: str) -> dict:
        """Returns full Invoice object with line items.

        Args:
            invoice_id: ID of invoice.

        Returns:
            Invoice object as a dictionary with line_items.

        Raises:
            INVOICE_NOT_FOUND: Invoice not found.
        """
        inv = self.config.invoices.get(invoice_id)
        if not inv:
            raise ValueError("INVOICE_NOT_FOUND")
        result = inv.model_dump()
        line_items = [li.model_dump() for li in self.config.invoice_line_items.values()
                      if li.invoice_id == invoice_id]
        result["line_items"] = line_items
        return result

    @tool
    def list_invoices(
        self,
        customer_id: Optional[str] = None,
        subscription_id: Optional[str] = None,
        status: Optional[str] = None,
        date_from: Optional[str] = None,
        date_to: Optional[str] = None,
        limit: int = 20,
        starting_after: Optional[str] = None
    ) -> dict:
        """Lists invoices with filters.

        Args:
            customer_id: Filter by customer.
            subscription_id: Filter by subscription.
            status: Filter by status.
            date_from: Start date filter.
            date_to: End date filter.
            limit: Max results (1-100).
            starting_after: Cursor for pagination.

        Returns:
            Dictionary with 'data' list and 'has_more' boolean.
        """
        limit = max(1, min(100, limit))
        items = list(self.config.invoices.values())
        if customer_id is not None:
            items = [i for i in items if i.customer_id == customer_id]
        if subscription_id is not None:
            items = [i for i in items if i.subscription_id == subscription_id]
        if status is not None:
            items = [i for i in items if i.status == status]
        items.sort(key=lambda x: x.invoice_id)
        if starting_after:
            idx = 0
            for i, inv in enumerate(items):
                if inv.invoice_id == starting_after:
                    idx = i + 1
                    break
            items = items[idx:]
        has_more = len(items) > limit
        items = items[:limit]
        return {"data": [i.model_dump() for i in items], "has_more": has_more}

    # -----------------------------------------------------------------------
    # Discount Management
    # -----------------------------------------------------------------------

    @tool
    def apply_coupon_to_subscription(self, subscription_id: str, coupon_id: str) -> dict:
        """Applies a coupon to a subscription.

        Args:
            subscription_id: ID of subscription.
            coupon_id: ID of coupon.

        Returns:
            Discount object as a dictionary.

        Raises:
            SUBSCRIPTION_NOT_FOUND: Subscription not found.
            COUPON_NOT_FOUND: Coupon not found.
            COUPON_EXPIRED: Coupon expired.
            COUPON_EXHAUSTED: Coupon exhausted.
            COUPON_ALREADY_APPLIED: Coupon already applied.
        """
        sub = self.config.subscriptions.get(subscription_id)
        if not sub:
            raise ValueError("SUBSCRIPTION_NOT_FOUND")

        coupon = self.config.coupons.get(coupon_id)
        if not coupon:
            raise ValueError("COUPON_NOT_FOUND")

        now = _now(self.config)

        # G9: Max redemptions check
        if coupon.max_redemptions is not None and coupon.times_redeemed >= coupon.max_redemptions:
            raise ValueError("COUPON_EXHAUSTED")

        # G10: redeem_by check
        if coupon.redeem_by is not None and now > coupon.redeem_by:
            raise ValueError("COUPON_EXPIRED")

        # G11: applies_to_products check
        if coupon.applies_to_products is not None:
            items = [si for si in self.config.subscription_items.values() if si.subscription_id == subscription_id]
            plan_ids = [si.plan_id for si in items]
            plans = [self.config.plans.get(pid) for pid in plan_ids if self.config.plans.get(pid)]
            prod_ids = [p.product_id for p in plans if p]
            if not any(pid in coupon.applies_to_products for pid in prod_ids):
                raise ValueError("COUPON_EXPIRED")

        # G21: Currency check for amount_off
        if coupon.amount_off is not None and coupon.currency and coupon.currency != sub.currency:
            raise ValueError("COUPON_EXPIRED")

        # Check not already applied
        for disc in self.config.discounts.values():
            if disc.subscription_id == subscription_id and disc.coupon_id == coupon_id:
                if disc.end_date is None or now <= disc.end_date:
                    raise ValueError("COUPON_ALREADY_APPLIED")

        disc = _apply_coupon_to_subscription_internal(sub, coupon, self.config, now)
        return disc.model_dump()

    @tool
    def remove_coupon_from_subscription(self, subscription_id: str, discount_id: str) -> dict:
        """Removes a discount from a subscription.

        Args:
            subscription_id: ID of subscription.
            discount_id: ID of discount to remove.

        Returns:
            Status dictionary.

        Raises:
            SUBSCRIPTION_NOT_FOUND: Subscription not found.
            DISCOUNT_NOT_FOUND: Discount not found.
        """
        sub = self.config.subscriptions.get(subscription_id)
        if not sub:
            raise ValueError("SUBSCRIPTION_NOT_FOUND")

        disc = self.config.discounts.get(discount_id)
        if not disc or disc.subscription_id != subscription_id:
            raise ValueError("DISCOUNT_NOT_FOUND")

        del self.config.discounts[discount_id]
        return {"status": "removed", "discount_id": discount_id}

    # -----------------------------------------------------------------------
    # Dunning / Payment Recovery
    # -----------------------------------------------------------------------

    @tool
    def get_dunning_attempts(self, invoice_id: str) -> dict:
        """Returns dunning retry history for an invoice.

        Args:
            invoice_id: ID of invoice.

        Returns:
            Dictionary with 'data' list of DunningAttempt objects.

        Raises:
            INVOICE_NOT_FOUND: Invoice not found.
        """
        inv = self.config.invoices.get(invoice_id)
        if not inv:
            raise ValueError("INVOICE_NOT_FOUND")

        attempts = [a.model_dump() for a in self.config.dunning_attempts.values()
                    if a.invoice_id == invoice_id]
        attempts.sort(key=lambda x: x["attempt_number"])
        return {"data": attempts}

    @tool
    def retry_invoice(self, invoice_id: str) -> dict:
        """Manually triggers a retry attempt for a past_due invoice.

        Args:
            invoice_id: ID of invoice.

        Returns:
            Status dictionary.

        Raises:
            INVOICE_NOT_FOUND: Invoice not found.
            INVOICE_NOT_PAST_DUE: Invoice is not past due.
            MAX_RETRIES_EXCEEDED: Maximum retries exceeded.
        """
        inv = self.config.invoices.get(invoice_id)
        if not inv:
            raise ValueError("INVOICE_NOT_FOUND")

        sub = self.config.subscriptions.get(inv.subscription_id) if inv.subscription_id else None
        if not sub or sub.status != "past_due":
            raise ValueError("INVOICE_NOT_PAST_DUE")

        now = _now(self.config)
        existing = [a for a in self.config.dunning_attempts.values() if a.invoice_id == invoice_id]
        max_attempt = max([a.attempt_number for a in existing], default=0)

        # G12: Max 4 retries
        if max_attempt >= 4:
            raise ValueError("MAX_RETRIES_EXCEEDED")

        # Simulate retry
        next_num = max_attempt + 1
        rng_seed = f"retry_{invoice_id}_{next_num}_{self.config.id_counter}"
        self.config.id_counter += 1
        rng = random.Random(rng_seed)

        attempt = DunningAttempt(
            attempt_id=_new_id(self.config, "dun_"),
            invoice_id=invoice_id,
            subscription_id=sub.subscription_id,
            attempt_number=next_num,
            status="pending",
            scheduled_at=now,
            created_at=_timestamp_str(self.config)
        )

        if rng.random() < 0.3:  # 30% success on retry
            attempt.status = "succeeded"
            attempt.attempted_at = now
            inv.amount_paid = inv.total
            inv.amount_remaining = 0
            inv.status = "paid"
            inv.paid_at = now
            sub.status = "active"
        else:
            attempt.status = "failed"
            attempt.attempted_at = now
            attempt.error_code = "card_declined"

            # If 4th attempt failed, cancel
            if next_num >= 4:
                sub.status = "canceled"
                sub.canceled_at = now
                sub.ended_at = now

        self.config.dunning_attempts[attempt.attempt_id] = attempt
        return {"status": "retry_completed", "attempt_number": next_num, "attempt": attempt.model_dump()}

    # -----------------------------------------------------------------------
    # Simulation / Admin
    # -----------------------------------------------------------------------

    @tool
    def advance_time(
        self,
        days: int,
        subscription_id: Optional[str] = None,
        process_events: bool = True
    ) -> dict:
        """Simulates time passing, triggering billing cycle events.

        Args:
            days: Number of days to advance (1-365).
            subscription_id: If provided, advance only this subscription.
            process_events: Whether to generate invoices and process dunning.

        Returns:
            Status dictionary with events processed.
        """
        days = max(1, min(365, days))
        seconds = _days_to_seconds(days)
        old_time = self.config.current_time
        self.config.current_time += seconds
        now = self.config.current_time

        events = []

        if process_events:
            subs_to_process = []
            if subscription_id:
                sub = self.config.subscriptions.get(subscription_id)
                if sub:
                    subs_to_process = [sub]
            else:
                subs_to_process = list(self.config.subscriptions.values())

            for sub in subs_to_process:
                if sub.status in ("canceled", "unpaid", "incomplete_expired"):
                    continue

                # Check if trial has ended
                if sub.status == "trialing" and sub.trial_end and now >= sub.trial_end:
                    # G8: Trial ends - check payment method
                    if sub.default_payment_method:
                        sub.status = "active"
                        events.append(f"trial_ended: {sub.subscription_id} -> active")
                        # Generate first paid invoice
                        items = [si for si in self.config.subscription_items.values()
                                 if si.subscription_id == sub.subscription_id]
                        _create_invoice_and_finalize(sub, items, "subscription_cycle", self.config, now)
                        events.append(f"invoice_generated: {sub.subscription_id} (post-trial)")
                    else:
                        sub.status = "paused"
                        events.append(f"trial_ended: {sub.subscription_id} -> paused (no payment method)")

                # Check if billing period has ended
                if sub.status in ("active", "past_due") and now >= sub.current_period_end:
                    # Check cancel_at_period_end
                    if sub.cancel_at_period_end:
                        sub.status = "canceled"
                        sub.canceled_at = sub.current_period_end
                        sub.ended_at = sub.current_period_end
                        events.append(f"canceled_at_period_end: {sub.subscription_id}")
                        continue

                    # Advance period
                    interval_seconds = _get_interval_seconds(
                        "month", 1
                    )  # Default
                    # Try to get from first plan
                    items = [si for si in self.config.subscription_items.values()
                             if si.subscription_id == sub.subscription_id]
                    if items:
                        plan = self.config.plans.get(items[0].plan_id)
                        if plan:
                            interval_seconds = _get_interval_seconds(plan.interval, plan.interval_count)

                    sub.current_period_start = sub.current_period_end
                    sub.current_period_end = sub.current_period_start + interval_seconds

                    # Update subscription items periods
                    for si in items:
                        si.current_period_start = sub.current_period_start
                        si.current_period_end = sub.current_period_end

                    # Generate invoice for the new period
                    invoice = _create_invoice_and_finalize(sub, items, "subscription_cycle", self.config, now)
                    events.append(f"invoice_generated: {sub.subscription_id} (new period, {invoice.invoice_id})")

            # Process dunning - check scheduled attempts
            for attempt in list(self.config.dunning_attempts.values()):
                if attempt.status == "pending" and now >= attempt.scheduled_at:
                    inv = self.config.invoices.get(attempt.invoice_id)
                    if inv and inv.status == "open" and inv.amount_remaining > 0:
                        sub = self.config.subscriptions.get(attempt.subscription_id)
                        # Attempt payment
                        rng_seed = f"dunning_auto_{attempt.attempt_id}_{self.config.id_counter}"
                        self.config.id_counter += 1
                        rng = random.Random(rng_seed)
                        if rng.random() < 0.3:  # 30% success
                            attempt.status = "succeeded"
                            attempt.attempted_at = now
                            inv.amount_paid = inv.total
                            inv.amount_remaining = 0
                            inv.status = "paid"
                            inv.paid_at = now
                            if sub:
                                sub.status = "active"
                            events.append(f"dunning_success: {attempt.attempt_id}")
                        else:
                            attempt.status = "failed"
                            attempt.attempted_at = now
                            attempt.error_code = "card_declined"
                            events.append(f"dunning_failed: {attempt.attempt_id}")

                            # If last attempt, cancel
                            if attempt.attempt_number >= 4:
                                if sub:
                                    sub.status = "canceled"
                                    sub.canceled_at = now
                                    sub.ended_at = now
                                    events.append(f"subscription_canceled_after_dunning: {sub.subscription_id}")

        return {
            "old_time": old_time,
            "new_time": now,
            "days_advanced": days,
            "events": events
        }


TOOL_CLASS = SubscriptionManagement
