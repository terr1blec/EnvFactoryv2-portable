from pydantic import BaseModel, Field
from typing import Dict, List, Optional, Any
from enum import Enum
import random

from src.utils.decorator import tool

# ========== Database Schema ==========

class Customer(BaseModel):
    """A Stripe Customer."""
    id: str = Field(..., description="Unique identifier (prefix cus_)")
    email: str = Field(default="", description="Customer email address")
    name: str = Field(default="", description="Customer name")
    created: str = Field(default="2024-01-01T00:00:00Z", description="ISO 8601 creation timestamp")
    metadata: dict = Field(default={}, description="Key-value store, max 20 keys")


class PaymentMethod(BaseModel):
    """A Stripe PaymentMethod."""
    id: str = Field(..., description="Unique identifier (prefix pm_)")
    customer_id: str = Field(..., description="ID of the owning Customer")
    type: str = Field(default="card", description="Payment method type: 'card' or 'bank_account'")
    last4: str = Field(default="4242", description="Last 4 digits of card or account")
    created: str = Field(default="2024-01-01T00:00:00Z", description="ISO 8601 creation timestamp")
    metadata: dict = Field(default={}, description="Key-value store, max 20 keys")


class Product(BaseModel):
    """A Stripe Product."""
    id: str = Field(..., description="Unique identifier (prefix prod_)")
    name: str = Field(..., description="Product name (1-255 chars)")
    description: str = Field(default="", description="Product description (0-500 chars)")
    active: bool = Field(default=True, description="Whether available for purchase")
    default_price_id: str = Field(default="", description="ID of the default Price for this product")
    metadata: dict = Field(default={}, description="Key-value store, max 20 keys")
    created: str = Field(default="2024-01-01T00:00:00Z", description="ISO 8601 creation timestamp")


class Price(BaseModel):
    """A Stripe Price."""
    id: str = Field(..., description="Unique identifier (prefix price_)")
    product_id: str = Field(..., description="ID of the owning Product")
    active: bool = Field(default=True, description="Whether usable for new purchases")
    currency: str = Field(default="usd", description="ISO 4217 currency code (usd, eur, gbp)")
    unit_amount: int = Field(..., ge=1, description="Amount in smallest currency unit (>0 for paid)")
    type: str = Field(default="recurring", description="'one_time' or 'recurring'")
    recurring_interval: str = Field(default="month", description="Billing frequency: 'day','week','month','year'")
    recurring_interval_count: int = Field(default=1, ge=1, le=365, description="Number of intervals between bills (1-365)")
    recurring_usage_type: str = Field(default="licensed", description="'licensed' or 'metered'")
    trial_period_days: int = Field(default=0, ge=0, le=365, description="Number of trial days (0-365)")
    metadata: dict = Field(default={}, description="Key-value store, max 20 keys")
    created: str = Field(default="2024-01-01T00:00:00Z", description="ISO 8601 creation timestamp")


class SubscriptionItem(BaseModel):
    """A Stripe SubscriptionItem."""
    id: str = Field(..., description="Unique identifier (prefix si_)")
    subscription_id: str = Field(..., description="Parent Subscription ID")
    price_id: str = Field(..., description="ID of the Price")
    quantity: int = Field(default=1, ge=1, le=999999, description="Number of units (1-999999)")
    current_period_start: str = Field(default="2024-01-01T00:00:00Z", description="ISO 8601 current period start")
    current_period_end: str = Field(default="2024-02-01T00:00:00Z", description="ISO 8601 current period end")
    metadata: dict = Field(default={}, description="Key-value store, max 20 keys")
    created: str = Field(default="2024-01-01T00:00:00Z", description="ISO 8601 creation timestamp")


class Subscription(BaseModel):
    """A Stripe Subscription."""
    id: str = Field(..., description="Unique identifier (prefix sub_)")
    customer_id: str = Field(..., description="ID of the Customer")
    status: str = Field(default="incomplete", description="Lifecycle status: incomplete, incomplete_expired, trialing, active, past_due, unpaid, canceled, paused")
    collection_method: str = Field(default="charge_automatically", description="'charge_automatically' or 'send_invoice'")
    days_until_due: int = Field(default=0, ge=0, le=365, description="For send_invoice: days until due (1-365)")
    currency: str = Field(default="usd", description="ISO 4217 currency")
    current_period_start: str = Field(default="2024-01-01T00:00:00Z", description="ISO 8601 start of current billing period")
    current_period_end: str = Field(default="2024-02-01T00:00:00Z", description="ISO 8601 end of current billing period")
    start_date: str = Field(default="2024-01-01T00:00:00Z", description="ISO 8601 when subscription started")
    ended_at: str = Field(default="", description="ISO 8601 when ended, if applicable")
    trial_start: str = Field(default="", description="ISO 8601 trial period start")
    trial_end: str = Field(default="", description="ISO 8601 trial period end")
    latest_invoice_id: str = Field(default="", description="ID of the most recent Invoice")
    default_payment_method_id: str = Field(default="", description="ID of the default PaymentMethod")
    cancel_at_period_end: bool = Field(default=False, description="If true, cancels at period end")
    canceled_at: str = Field(default="", description="ISO 8601 when canceled")
    cancellation_reason: str = Field(default="", description="Reason for cancellation (max 500 chars)")
    metadata: dict = Field(default={}, description="Key-value store, max 20 keys")
    created: str = Field(default="2024-01-01T00:00:00Z", description="ISO 8601 creation timestamp")


class InvoiceItem(BaseModel):
    """A Stripe InvoiceItem (line item on an invoice)."""
    id: str = Field(..., description="Unique identifier (prefix ii_)")
    customer_id: str = Field(..., description="ID of the Customer")
    invoice_id: str = Field(default="", description="ID of the Invoice it belongs to (null = next invoice)")
    subscription_id: str = Field(default="", description="ID of the related Subscription (if any)")
    amount: int = Field(..., description="Amount in smallest currency unit (negative for credit)")
    currency: str = Field(default="usd", description="ISO 4217 currency")
    description: str = Field(default="", description="Line item description (0-500 chars)")
    discountable: bool = Field(default=True, description="Whether discounts can apply to this item")
    proration: bool = Field(default=False, description="Whether auto-created as a proration")
    period_start: str = Field(default="", description="ISO 8601 service period start")
    period_end: str = Field(default="", description="ISO 8601 service period end")
    metadata: dict = Field(default={}, description="Key-value store, max 20 keys")
    created: str = Field(default="2024-01-01T00:00:00Z", description="ISO 8601 creation timestamp")


class Invoice(BaseModel):
    """A Stripe Invoice."""
    id: str = Field(..., description="Unique identifier (prefix in_)")
    customer_id: str = Field(..., description="ID of the Customer")
    subscription_id: str = Field(default="", description="ID of the related Subscription (if any)")
    status: str = Field(default="draft", description="draft, open, paid, uncollectible, void")
    collection_method: str = Field(default="charge_automatically", description="'charge_automatically' or 'send_invoice'")
    currency: str = Field(default="usd", description="ISO 4217 currency")
    amount_due: int = Field(default=0, description="Total amount to collect")
    amount_paid: int = Field(default=0, description="How much has been paid")
    amount_remaining: int = Field(default=0, description="amount_due - amount_paid")
    subtotal: int = Field(default=0, description="Total before discounts")
    total: int = Field(default=0, description="Final total after discounts")
    attempt_count: int = Field(default=0, ge=0, le=99, description="Number of payment attempts (0-99)")
    attempted: bool = Field(default=False, description="Whether payment was attempted")
    next_payment_attempt: str = Field(default="", description="ISO 8601 next automatic retry time")
    auto_advance: bool = Field(default=False, description="Whether Stripe auto-advances collection")
    due_date: str = Field(default="", description="ISO 8601 due date for send_invoice")
    hosted_invoice_url: str = Field(default="", description="URL for customer to view/pay")
    invoice_pdf: str = Field(default="", description="PDF download URL")
    period_start: str = Field(default="", description="ISO 8601 billing period start")
    period_end: str = Field(default="", description="ISO 8601 billing period end")
    billing_reason: str = Field(default="manual", description="subscription_create, subscription_update, subscription_cycle, manual")
    metadata: dict = Field(default={}, description="Key-value store, max 20 keys")
    created: str = Field(default="2024-01-01T00:00:00Z", description="ISO 8601 creation timestamp")


class Coupon(BaseModel):
    """A Stripe Coupon."""
    id: str = Field(..., description="Unique identifier")
    name: str = Field(default="", description="Display name (0-40 chars)")
    percent_off: float = Field(default=0.0, ge=0.0, le=100.0, description="Percentage discount (0.0-100.0)")
    amount_off: int = Field(default=0, ge=0, description="Fixed amount discount (>0)")
    currency: str = Field(default="usd", description="Currency for amount_off")
    duration: str = Field(default="once", description="once, forever, repeating")
    duration_in_months: int = Field(default=0, ge=0, le=12, description="Required if duration=repeating (1-12); 0 means not applicable")
    max_redemptions: int = Field(default=0, ge=0, le=999999, description="Maximum total redemptions (1-999999)")
    redeem_by: str = Field(default="", description="ISO 8601 expiration timestamp")
    valid: bool = Field(default=True, description="Whether coupon is usable")
    times_redeemed: int = Field(default=0, ge=0, description="Number of times redeemed")
    metadata: dict = Field(default={}, description="Key-value store, max 20 keys")
    created: str = Field(default="2024-01-01T00:00:00Z", description="ISO 8601 creation timestamp")


class PromotionCode(BaseModel):
    """A Stripe PromotionCode."""
    id: str = Field(..., description="Unique identifier (prefix promo_)")
    code: str = Field(..., description="Customer-facing code, unique across active codes")
    coupon_id: str = Field(..., description="ID of the underlying Coupon")
    active: bool = Field(default=True, description="Whether this code can be redeemed")
    customer_id: str = Field(default="", description="Restrict to specific Customer")
    first_time_transaction: bool = Field(default=False, description="Only for customers with no previous payments")
    minimum_amount: int = Field(default=0, ge=0, le=999999, description="Minimum amount required (0-999999)")
    minimum_amount_currency: str = Field(default="usd", description="Currency for minimum amount")
    expires_at: str = Field(default="", description="ISO 8601 expiration")
    max_redemptions: int = Field(default=0, ge=0, le=999999, description="Max redemptions for this code (1-999999)")
    times_redeemed: int = Field(default=0, ge=0, description="Number of times redeemed")
    metadata: dict = Field(default={}, description="Key-value store, max 20 keys")
    created: str = Field(default="2024-01-01T00:00:00Z", description="ISO 8601 creation timestamp")


class Discount(BaseModel):
    """A discount applied to a subscription or invoice."""
    coupon_id: str = Field(..., description="ID of the Coupon applied")
    promotion_code_id: str = Field(default="", description="ID of the PromotionCode used (if any)")
    customer_id: str = Field(..., description="ID of the Customer who received the discount")
    subscription_id: str = Field(default="", description="ID of the Subscription this discount is on")
    start: str = Field(default="2024-01-01T00:00:00Z", description="ISO 8601 when the discount started applying")
    end: str = Field(default="", description="ISO 8601 when the discount ended (if applicable)")


class SubManagerConfig(BaseModel):
    """Top-level scenario model holding the full subscription management state."""
    current_time: str = Field(default="2024-01-01T00:00:00Z", description="Current time as an ISO-8601 string")
    customers: Dict[str, Customer] = Field(default={}, description="Customers keyed by ID")
    payment_methods: Dict[str, PaymentMethod] = Field(default={}, description="PaymentMethods keyed by ID")
    products: Dict[str, Product] = Field(default={}, description="Products keyed by ID")
    prices: Dict[str, Price] = Field(default={}, description="Prices keyed by ID")
    subscriptions: Dict[str, Subscription] = Field(default={}, description="Subscriptions keyed by ID")
    subscription_items: Dict[str, SubscriptionItem] = Field(default={}, description="SubscriptionItems keyed by ID")
    invoices: Dict[str, Invoice] = Field(default={}, description="Invoices keyed by ID")
    invoice_items: Dict[str, InvoiceItem] = Field(default={}, description="InvoiceItems keyed by ID")
    coupons: Dict[str, Coupon] = Field(default={}, description="Coupons keyed by ID")
    promotion_codes: Dict[str, PromotionCode] = Field(default={}, description="PromotionCodes keyed by ID")
    discounts: List[Discount] = Field(default=[], description="All discounts applied")
    id_counters: Dict[str, int] = Field(default={
        "cus": 1, "pm": 1, "prod": 1, "price": 1, "sub": 1, "si": 1, "in": 1, "ii": 1, "promo": 1, "coupon": 1
    }, description="Counters for generating IDs")
    payment_failure_rate: float = Field(default=0.0, ge=0.0, le=1.0, description="Probability (0-1) that a charge_automatically payment will fail")


DATABASE_SCHEMA = [
    Customer, PaymentMethod, Product, Price, Subscription, SubscriptionItem,
    Invoice, InvoiceItem, Coupon, PromotionCode, Discount, SubManagerConfig
]


# ========== Environment Class ==========

class SubManager:
    """Stripe Billing simulation for subscription management."""
    
    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = SubManagerConfig(**config)
    
    # ========== ID Generation Helpers ==========
    
    def _next_id(self, prefix: str) -> str:
        """Generate the next sequential ID for a given prefix."""
        counter = self.config.id_counters.get(prefix, 1)
        self.config.id_counters[prefix] = counter + 1
        return f"{prefix}_{counter}"
    
    def _now(self) -> str:
        """Return current time string."""
        return self.config.current_time
    
    def _increment_time(self, days: int = 3) -> str:
        """Advance current_time by the given number of days and return the new ISO string.
        Handles month/year rollover in a simplified manner."""
        date_part = self.config.current_time[:10]  # YYYY-MM-DD
        year, month, day = date_part.split("-")
        new_day = int(day) + days
        new_month = int(month)
        new_year = int(year)
        
        # Simplified month rollover
        days_in_month = {1: 31, 2: 28, 3: 31, 4: 30, 5: 31, 6: 30,
                         7: 31, 8: 31, 9: 30, 10: 31, 11: 30, 12: 31}
        while new_day > days_in_month.get(new_month, 31):
            new_day -= days_in_month.get(new_month, 31)
            new_month += 1
            if new_month > 12:
                new_month = 1
                new_year += 1
        
        time_part = self.config.current_time[11:]  # HH:MM:SSZ or similar
        return f"{new_year:04d}-{new_month:02d}-{new_day:02d}T{time_part}"
    
    # ========== Helper Methods ==========
    
    def _get_customer(self, customer_id: str) -> Customer:
        if customer_id not in self.config.customers:
            raise ValueError(f"Customer '{customer_id}' not found")
        return self.config.customers[customer_id]
    
    def _get_product(self, product_id: str) -> Product:
        if product_id not in self.config.products:
            raise ValueError(f"Product '{product_id}' not found")
        return self.config.products[product_id]
    
    def _get_price(self, price_id: str) -> Price:
        if price_id not in self.config.prices:
            raise ValueError(f"Price '{price_id}' not found")
        return self.config.prices[price_id]
    
    def _get_subscription(self, subscription_id: str) -> Subscription:
        if subscription_id not in self.config.subscriptions:
            raise ValueError(f"Subscription '{subscription_id}' not found")
        return self.config.subscriptions[subscription_id]
    
    def _get_invoice(self, invoice_id: str) -> Invoice:
        if invoice_id not in self.config.invoices:
            raise ValueError(f"Invoice '{invoice_id}' not found")
        return self.config.invoices[invoice_id]
    
    def _get_coupon(self, coupon_id: str) -> Coupon:
        if coupon_id not in self.config.coupons:
            raise ValueError(f"Coupon '{coupon_id}' not found")
        return self.config.coupons[coupon_id]
    
    def _get_promotion_code(self, promo_code_id: str) -> PromotionCode:
        if promo_code_id not in self.config.promotion_codes:
            raise ValueError(f"PromotionCode '{promo_code_id}' not found")
        return self.config.promotion_codes[promo_code_id]
    
    def _get_invoice_item(self, invoice_item_id: str) -> InvoiceItem:
        if invoice_item_id not in self.config.invoice_items:
            raise ValueError(f"InvoiceItem '{invoice_item_id}' not found")
        return self.config.invoice_items[invoice_item_id]
    
    def _get_subscription_item(self, si_id: str) -> SubscriptionItem:
        if si_id not in self.config.subscription_items:
            raise ValueError(f"SubscriptionItem '{si_id}' not found")
        return self.config.subscription_items[si_id]
    
    def _get_discounts_for_subscription(self, subscription_id: str) -> List[Discount]:
        """Get all active discounts for a subscription."""
        return [d for d in self.config.discounts if d.subscription_id == subscription_id and d.end == ""]
    
    def _calculate_discount_amount(self, subtotal: int, subscription_id: str, currency: str) -> int:
        """Calculate total discount amount for a subtotal given subscription discounts."""
        discounts = self._get_discounts_for_subscription(subscription_id)
        total_discount = 0
        remaining = subtotal
        for d in discounts:
            coupon = self._get_coupon(d.coupon_id)
            if not coupon.valid:
                continue
            if coupon.percent_off > 0:
                discount_amount = int(remaining * coupon.percent_off / 100)
                total_discount += discount_amount
                remaining -= discount_amount
            elif coupon.amount_off > 0 and coupon.currency == currency:
                discount_amount = min(coupon.amount_off, remaining)
                total_discount += discount_amount
                remaining -= discount_amount
        return total_discount
    
    def _calculate_invoice_totals(self, invoice: Invoice, line_items: List[InvoiceItem]) -> tuple:
        """Calculate subtotal and total for invoice based on line items and discounts."""
        subtotal = sum(item.amount for item in line_items)
        
        # Calculate discountable amount
        discountable_amount = sum(item.amount for item in line_items if item.discountable and item.amount > 0)
        
        total_discount = 0
        if discountable_amount > 0 and invoice.subscription_id:
            total_discount = self._calculate_discount_amount(discountable_amount, invoice.subscription_id, invoice.currency)
        
        total = subtotal - total_discount
        if total < 0:
            total = 0
        
        return subtotal, total_discount, total
    
    def _remove_once_discounts(self, subscription_id: str):
        """Remove 'once' duration discounts from a subscription after invoice finalization."""
        for d in self.config.discounts:
            if d.subscription_id == subscription_id and d.end == "":
                coupon = self._get_coupon(d.coupon_id)
                if coupon.duration == "once":
                    d.end = self._now()
    
    def _create_proration_items(self, subscription: Subscription, old_items: List[tuple], new_items: List[tuple], 
                                  proration_date: str, currency: str) -> List[InvoiceItem]:
        """Create proration invoice items for changes in subscription items.
        old_items and new_items are lists of (price_id, quantity) tuples.
        Returns list of InvoiceItem dicts ready to be saved.
        """
        proration_items = []
        
        # Map for old items by price_id
        old_map = {}
        for pid, qty in old_items:
            old_map[pid] = old_map.get(pid, 0) + qty
        
        new_map = {}
        for pid, qty in new_items:
            new_map[pid] = new_map.get(pid, 0) + qty
        
        # For each price in the union of old and new, calculate proration
        all_price_ids = set(list(old_map.keys()) + list(new_map.keys()))
        
        for price_id in all_price_ids:
            old_qty = old_map.get(price_id, 0)
            new_qty = new_map.get(price_id, 0)
            
            if old_qty == new_qty:
                continue
            
            price = self._get_price(price_id)
            diff_qty = new_qty - old_qty
            
            amount = price.unit_amount * abs(diff_qty)
            
            if diff_qty > 0:
                # Adding - charge
                proration_items.append(InvoiceItem(
                    id=self._next_id("ii"),
                    customer_id=subscription.customer_id,
                    invoice_id="",
                    subscription_id=subscription.id,
                    amount=amount,
                    currency=currency,
                    description=f"Proration for {price_id} (qty {old_qty} -> {new_qty})",
                    discountable=True,
                    proration=True,
                    period_start=proration_date,
                    period_end=subscription.current_period_end,
                    created=self._now()
                ))
            else:
                # Removing - credit (negative amount)
                proration_items.append(InvoiceItem(
                    id=self._next_id("ii"),
                    customer_id=subscription.customer_id,
                    invoice_id="",
                    subscription_id=subscription.id,
                    amount=-amount,
                    currency=currency,
                    description=f"Proration credit for {price_id} (qty {old_qty} -> {new_qty})",
                    discountable=True,
                    proration=True,
                    period_start=proration_date,
                    period_end=subscription.current_period_end,
                    created=self._now()
                ))
        
        return proration_items
    
    def _create_subscription_invoice(self, subscription: Subscription, billing_reason: str) -> Invoice:
        """Create an invoice for a subscription with its line items."""
        invoice_id = self._next_id("in")
        
        # Collect subscription items as line items
        line_items = []
        sub_items = [si for si in self.config.subscription_items.values() 
                     if si.subscription_id == subscription.id]
        
        for si in sub_items:
            price = self._get_price(si.price_id)
            line_items.append(InvoiceItem(
                id=self._next_id("ii"),
                customer_id=subscription.customer_id,
                invoice_id=invoice_id,
                subscription_id=subscription.id,
                amount=price.unit_amount * si.quantity,
                currency=subscription.currency,
                description=f"{price.product_id} - {price.id} (x{si.quantity})",
                discountable=True,
                proration=False,
                period_start=subscription.current_period_start,
                period_end=subscription.current_period_end,
                created=self._now()
            ))
        
        # Also collect pending invoice items (those without invoice_id)
        pending_items = [ii for ii in self.config.invoice_items.values() 
                         if ii.customer_id == subscription.customer_id and ii.invoice_id == ""]
        for ii in pending_items:
            ii.invoice_id = invoice_id
        
        all_items = line_items + pending_items
        
        subtotal, total_discount, total = self._calculate_invoice_totals(
            Invoice(id=invoice_id, customer_id=subscription.customer_id, currency=subscription.currency, 
                    subscription_id=subscription.id), 
            all_items
        )
        
        invoice = Invoice(
            id=invoice_id,
            customer_id=subscription.customer_id,
            subscription_id=subscription.id,
            status="draft",
            collection_method=subscription.collection_method,
            currency=subscription.currency,
            amount_due=total,
            amount_paid=0,
            amount_remaining=total,
            subtotal=subtotal,
            total=total,
            auto_advance=True,
            period_start=subscription.current_period_start,
            period_end=subscription.current_period_end,
            billing_reason=billing_reason,
            created=self._now()
        )
        
        self.config.invoices[invoice_id] = invoice
        
        # Save all line items
        for item in line_items:
            self.config.invoice_items[item.id] = item
        
        for item in pending_items:
            self.config.invoice_items[item.id] = item
        
        return invoice
    
    def _attempt_payment(self, invoice: Invoice) -> Invoice:
        """Attempt to pay an invoice.
        For charge_automatically, may succeed or fail depending on payment_failure_rate.
        Returns the updated invoice.
        """
        if invoice.collection_method == "charge_automatically":
            invoice.attempted = True
            invoice.attempt_count += 1
            
            # Determine if payment succeeds based on failure rate
            failure_rate = self.config.payment_failure_rate
            payment_fails = random.random() < failure_rate
            
            if payment_fails:
                # Payment failed - invoice stays open or transitions to past_due
                invoice.status = "open"
                invoice.next_payment_attempt = self._increment_time(3)  # Retry in 3 days
            else:
                # Payment succeeded
                invoice.status = "paid"
                invoice.amount_paid = invoice.total
                invoice.amount_remaining = 0
        else:
            # send_invoice - just mark as open
            invoice.status = "open"
        
        return invoice
    
    # ========== Product Tools ==========
    
    @tool
    def product_create(self, name: str, description: str = "", active: bool = True, metadata: dict = {}) -> dict:
        """Create a new Product.
        
        Args:
            name: Product name (1-255 chars).
            description: Product description (0-500 chars).
            active: Whether available for purchase.
            metadata: Key-value metadata (max 20 keys).
        
        Returns:
            The created Product object.
        """
        if not name or len(name) > 255:
            raise ValueError("Product name must be between 1 and 255 characters")
        if len(description) > 500:
            raise ValueError("Product description must be at most 500 characters")
        if len(metadata) > 20:
            raise ValueError("Metadata must have at most 20 keys")
        
        product_id = self._next_id("prod")
        product = Product(
            id=product_id,
            name=name,
            description=description,
            active=active,
            metadata=metadata,
            created=self._now()
        )
        self.config.products[product_id] = product
        return product.model_dump()
    
    @tool
    def product_retrieve(self, product_id: str) -> dict:
        """Retrieve a Product by ID.
        
        Args:
            product_id: ID of the product to retrieve.
        
        Returns:
            The Product object.
        """
        product = self._get_product(product_id)
        return product.model_dump()
    
    @tool
    def product_update(self, product_id: str, name: str = None, description: str = None, 
                       active: bool = None, metadata: dict = None) -> dict:
        """Update a Product.
        
        Args:
            product_id: ID of the product to update.
            name: New name.
            description: New description.
            active: New active status.
            metadata: New metadata.
        
        Returns:
            The updated Product object.
        """
        product = self._get_product(product_id)
        if name is not None:
            if not name or len(name) > 255:
                raise ValueError("Product name must be between 1 and 255 characters")
            product.name = name
        if description is not None:
            if len(description) > 500:
                raise ValueError("Product description must be at most 500 characters")
            product.description = description
        if active is not None:
            product.active = active
        if metadata is not None:
            if len(metadata) > 20:
                raise ValueError("Metadata must have at most 20 keys")
            product.metadata = metadata
        return product.model_dump()
    
    @tool
    def product_list(self, limit: int = 10, starting_after: str = None, ending_before: str = None) -> dict:
        """List Products with cursor-based pagination.
        
        Args:
            limit: Max items to return (1-100).
            starting_after: Cursor for pagination after this ID.
            ending_before: Cursor for pagination before this ID.
        
        Returns:
            Dictionary with data and has_more.
        """
        if limit < 1 or limit > 100:
            raise ValueError("limit must be between 1 and 100")
        
        items = list(self.config.products.values())
        items.sort(key=lambda x: x.id)
        
        if starting_after:
            items = [p for p in items if p.id > starting_after]
        if ending_before:
            items = [p for p in items if p.id < ending_before]
            items.reverse()
        
        has_more = len(items) > limit
        data = [p.model_dump() for p in items[:limit]]
        
        return {"data": data, "has_more": has_more}
    
    # ========== Price Tools ==========
    
    @tool
    def price_create(self, product_id: str, currency: str = "usd", unit_amount: int = None, 
                     type: str = "recurring", recurring_interval: str = "month", 
                     recurring_interval_count: int = 1, recurring_usage_type: str = "licensed",
                     trial_period_days: int = None, active: bool = True, metadata: dict = {}) -> dict:
        """Create a new Price for a Product.
        
        Args:
            product_id: ID of the Product.
            currency: ISO 4217 currency.
            unit_amount: Amount in smallest currency unit (>0 for paid).
            type: 'one_time' or 'recurring'.
            recurring_interval: Billing frequency: day/week/month/year.
            recurring_interval_count: Number of intervals between bills (1-365).
            recurring_usage_type: 'licensed' or 'metered'.
            trial_period_days: Number of trial days (0-365, only for recurring).
            active: Whether usable for new purchases.
            metadata: Key-value metadata.
        
        Returns:
            The created Price object.
        """
        product = self._get_product(product_id)
        
        if unit_amount is None or unit_amount <= 0:
            raise ValueError("unit_amount must be > 0")
        
        if type not in ("one_time", "recurring"):
            raise ValueError("type must be 'one_time' or 'recurring'")
        
        if type == "recurring":
            if recurring_interval not in ("day", "week", "month", "year"):
                raise ValueError("recurring_interval must be day, week, month, or year")
            if recurring_interval_count < 1 or recurring_interval_count > 365:
                raise ValueError("recurring_interval_count must be between 1 and 365")
            if recurring_usage_type not in ("licensed", "metered"):
                raise ValueError("recurring_usage_type must be 'licensed' or 'metered'")
        
        if trial_period_days is not None and type == "one_time":
            raise ValueError("trial_period_days is only for recurring prices")
        
        if trial_period_days is None:
            trial_period_days = 0
        elif trial_period_days < 0 or trial_period_days > 365:
            raise ValueError("trial_period_days must be between 0 and 365")
        
        if currency not in ("usd", "eur", "gbp"):
            raise ValueError("currency must be usd, eur, or gbp")
        
        price_id = self._next_id("price")
        price = Price(
            id=price_id,
            product_id=product_id,
            active=active,
            currency=currency,
            unit_amount=unit_amount,
            type=type,
            recurring_interval=recurring_interval,
            recurring_interval_count=recurring_interval_count,
            recurring_usage_type=recurring_usage_type,
            trial_period_days=trial_period_days,
            metadata=metadata,
            created=self._now()
        )
        self.config.prices[price_id] = price
        
        # If product doesn't have a default price yet, set it
        if not product.default_price_id:
            product.default_price_id = price_id
        
        return price.model_dump()
    
    @tool
    def price_retrieve(self, price_id: str) -> dict:
        """Retrieve a Price by ID.
        
        Args:
            price_id: ID of the price.
        
        Returns:
            The Price object.
        """
        price = self._get_price(price_id)
        return price.model_dump()
    
    @tool
    def price_update(self, price_id: str, active: bool = None, metadata: dict = None) -> dict:
        """Update a Price.
        
        Args:
            price_id: ID of the price.
            active: New active status.
            metadata: New metadata.
        
        Returns:
            The updated Price object.
        """
        price = self._get_price(price_id)
        if active is not None:
            price.active = active
        if metadata is not None:
            if len(metadata) > 20:
                raise ValueError("Metadata must have at most 20 keys")
            price.metadata = metadata
        return price.model_dump()
    
    @tool
    def price_list(self, limit: int = 10, starting_after: str = None, ending_before: str = None,
                   product_id: str = None, active: bool = None, type: str = None) -> dict:
        """List Prices with pagination and optional filtering.
        
        Args:
            limit: Max items to return (1-100).
            starting_after: Cursor for pagination after this ID.
            ending_before: Cursor for pagination before this ID.
            product_id: Filter by product ID.
            active: Filter by active status.
            type: Filter by type (one_time/recurring).
        
        Returns:
            Dictionary with data.
        """
        if limit < 1 or limit > 100:
            raise ValueError("limit must be between 1 and 100")
        
        items = list(self.config.prices.values())
        items.sort(key=lambda x: x.id)
        
        if product_id:
            items = [p for p in items if p.product_id == product_id]
        if active is not None:
            items = [p for p in items if p.active == active]
        if type:
            items = [p for p in items if p.type == type]
        
        if starting_after:
            items = [p for p in items if p.id > starting_after]
        if ending_before:
            items = [p for p in items if p.id < ending_before]
            items.reverse()
        
        data = [p.model_dump() for p in items[:limit]]
        return {"data": data}
    
    # ========== Subscription Tools ==========
    
    @tool
    def subscription_create(self, customer_id: str, items: list, currency: str = "usd",
                           collection_method: str = "charge_automatically", days_until_due: int = None,
                           default_payment_method_id: str = None, trial_period_days: int = None,
                           proration_behavior: str = "create_prorations", cancel_at_period_end: bool = False,
                           metadata: dict = {}) -> dict:
        """Create a subscription.
        
        Args:
            customer_id: ID of the Customer.
            items: List of {price_id (string), quantity (integer)}.
            currency: ISO 4217 currency.
            collection_method: 'charge_automatically' or 'send_invoice'.
            days_until_due: Days until due for send_invoice (1-365).
            default_payment_method_id: ID of default PaymentMethod.
            trial_period_days: Number of trial days (0-365).
            proration_behavior: create_prorations, always_invoice, none.
            cancel_at_period_end: If true, cancels at period end.
            metadata: Key-value metadata.
        
        Returns:
            Subscription object with items and latest_invoice.
        """
        customer = self._get_customer(customer_id)
        
        if not items or len(items) > 20:
            raise ValueError("Subscription must have between 1 and 20 items")
        
        if collection_method == "send_invoice" and (days_until_due is None or days_until_due < 1 or days_until_due > 365):
            raise ValueError("days_until_due is required (1-365) for send_invoice")
        
        # Create subscription
        sub_id = self._next_id("sub")
        
        # Determine trial and initial status
        has_trial = trial_period_days is not None and trial_period_days > 0
        initial_status = "trialing" if has_trial else "incomplete"
        
        now = self._now()
        
        # Calculate period dates
        period_start = now
        period_end = "2024-02-01T00:00:00Z"  # Simplified
        
        sub = Subscription(
            id=sub_id,
            customer_id=customer_id,
            status=initial_status,
            collection_method=collection_method,
            days_until_due=days_until_due or 0,
            currency=currency,
            current_period_start=period_start,
            current_period_end=period_end,
            start_date=now,
            default_payment_method_id=default_payment_method_id or "",
            cancel_at_period_end=cancel_at_period_end,
            metadata=metadata,
            created=now
        )
        
        if has_trial:
            sub.trial_start = now
            sub.trial_end = "2024-01-15T00:00:00Z"  # Simplified
        
        self.config.subscriptions[sub_id] = sub
        
        # Create subscription items
        created_items = []
        for item_data in items:
            price_id = item_data["price_id"]
            quantity = item_data.get("quantity", 1)
            price = self._get_price(price_id)
            
            if price.type != "recurring":
                raise ValueError(f"Price '{price_id}' must be recurring for subscriptions")
            
            si = SubscriptionItem(
                id=self._next_id("si"),
                subscription_id=sub_id,
                price_id=price_id,
                quantity=quantity,
                current_period_start=period_start,
                current_period_end=period_end,
                created=now
            )
            self.config.subscription_items[si.id] = si
            created_items.append(si)
        
        # Create initial invoice
        invoice = self._create_subscription_invoice(sub, "subscription_create")
        sub.latest_invoice_id = invoice.id
        
        # Finalize and attempt payment for charge_automatically
        if collection_method == "charge_automatically":
            invoice.status = "open"  # Finalize first
            invoice = self._attempt_payment(invoice)
            
            if invoice.status == "paid":
                sub.status = "active" if not has_trial else "trialing"
            else:
                # Payment failed – subscription stays incomplete per rubric 7
                sub.status = "incomplete"
        
        return {
            **sub.model_dump(),
            "items": [si.model_dump() for si in created_items],
            "latest_invoice": invoice.model_dump()
        }
    
    @tool
    def subscription_retrieve(self, subscription_id: str) -> dict:
        """Retrieve a Subscription by ID with nested items.
        
        Args:
            subscription_id: ID of the subscription.
        
        Returns:
            Subscription object with items.
        """
        sub = self._get_subscription(subscription_id)
        items = [si.model_dump() for si in self.config.subscription_items.values() 
                 if si.subscription_id == subscription_id]
        discounts = [d.model_dump() for d in self.config.discounts 
                     if d.subscription_id == subscription_id]
        
        return {**sub.model_dump(), "items": items, "discounts": discounts}
    
    @tool
    def subscription_update(self, subscription_id: str, items: list = None,
                           default_payment_method_id: str = None,
                           collection_method: str = None, days_until_due: int = None,
                           cancel_at_period_end: bool = None,
                           proration_behavior: str = "create_prorations",
                           proration_date: str = None, metadata: dict = None) -> dict:
        """Update a subscription.
        
        Args:
            subscription_id: ID of the subscription.
            items: List of {id? (optional for existing), price_id, quantity}.
            default_payment_method_id: New default payment method.
            collection_method: New collection method.
            days_until_due: New days until due.
            cancel_at_period_end: Set to true to cancel at period end.
            proration_behavior: create_prorations, always_invoice, none.
            proration_date: ISO 8601 date to use for proration calculation.
            metadata: New metadata.
        
        Returns:
            The updated Subscription object with items.
        """
        sub = self._get_subscription(subscription_id)
        
        # Cannot update canceled or incomplete_expired subscriptions
        if sub.status in ("canceled", "incomplete_expired"):
            raise ValueError(f"Cannot update subscription in '{sub.status}' status")
        
        # Update basic fields
        if default_payment_method_id is not None:
            sub.default_payment_method_id = default_payment_method_id
        if collection_method is not None:
            sub.collection_method = collection_method
        if days_until_due is not None:
            if days_until_due < 1 or days_until_due > 365:
                raise ValueError("days_until_due must be between 1 and 365")
            sub.days_until_due = days_until_due
        if cancel_at_period_end is not None:
            sub.cancel_at_period_end = cancel_at_period_end
        if metadata is not None:
            if len(metadata) > 20:
                raise ValueError("Metadata must have at most 20 keys")
            sub.metadata = metadata
        
        # Handle items changes
        if items is not None:
            # Validate count
            if len(items) > 20:
                raise ValueError("Subscription must have at most 20 items")
            
            # Get current items
            current_sis = [si for si in self.config.subscription_items.values() 
                          if si.subscription_id == subscription_id]
            
            old_items = [(si.price_id, si.quantity) for si in current_sis]
            
            # Process items - match by id if provided, otherwise create new
            new_price_quantities = []
            existing_ids_to_keep = set()
            
            for item_data in items:
                price_id = item_data["price_id"]
                quantity = item_data.get("quantity", 1)
                price = self._get_price(price_id)
                
                if price.type != "recurring":
                    raise ValueError(f"Price '{price_id}' must be recurring")
                
                new_price_quantities.append((price_id, quantity))
                
                # If an id is provided and it matches an existing item, update it
                if "id" in item_data and item_data["id"]:
                    si_id = item_data["id"]
                    if si_id in self.config.subscription_items:
                        si = self.config.subscription_items[si_id]
                        if si.subscription_id == subscription_id:
                            si.price_id = price_id
                            si.quantity = quantity
                            existing_ids_to_keep.add(si_id)
            
            # Remove subscription items not in the new list (if ids were specified)
            if any("id" in it and it.get("id") for it in items):
                for si in current_sis:
                    if si.id not in existing_ids_to_keep:
                        del self.config.subscription_items[si.id]
            
            # Check we have items
            remaining_items = [si for si in self.config.subscription_items.values() 
                              if si.subscription_id == subscription_id]
            if len(remaining_items) == 0:
                # Create new items for price_ids that don't have an existing item
                for price_id, qty in new_price_quantities:
                    si = SubscriptionItem(
                        id=self._next_id("si"),
                        subscription_id=subscription_id,
                        price_id=price_id,
                        quantity=qty,
                        current_period_start=sub.current_period_start,
                        current_period_end=sub.current_period_end,
                        created=self._now()
                    )
                    self.config.subscription_items[si.id] = si
                    remaining_items.append(si)
            
            if len(remaining_items) == 0:
                raise ValueError("Subscription must have at least one item")
            
            # Validate final item count
            if len(remaining_items) > 20:
                raise ValueError("Subscription must have at most 20 items")
            
            # Handle prorations
            if sub.status in ("active", "past_due", "trialing") and proration_behavior != "none":
                pr_date = proration_date or self._now()
                new_items = [(si.price_id, si.quantity) for si in remaining_items]
                
                proration_items = self._create_proration_items(
                    sub, old_items, new_items, pr_date, sub.currency
                )
                
                # Save proration items as pending invoice items
                for pi in proration_items:
                    self.config.invoice_items[pi.id] = pi
                
                if proration_behavior == "always_invoice" and proration_items:
                    prorated_total = sum(pi.amount for pi in proration_items)
                    if prorated_total != 0:
                        invoice_id = self._next_id("in")
                        inv = Invoice(
                            id=invoice_id,
                            customer_id=sub.customer_id,
                            subscription_id=subscription_id,
                            status="draft",
                            collection_method=sub.collection_method,
                            currency=sub.currency,
                            amount_due=prorated_total,
                            amount_paid=0,
                            amount_remaining=prorated_total,
                            subtotal=prorated_total,
                            total=prorated_total,
                            auto_advance=True,
                            period_start=sub.current_period_start,
                            period_end=sub.current_period_end,
                            billing_reason="subscription_update",
                            created=self._now()
                        )
                        self.config.invoices[invoice_id] = inv
                        sub.latest_invoice_id = invoice_id
                        
                        # Attach proration items to this invoice
                        for pi in proration_items:
                            pi.invoice_id = invoice_id
                        
                        if sub.collection_method == "charge_automatically":
                            inv = self._attempt_payment(inv)
                            if inv.status != "paid":
                                sub.status = "past_due"
        
        return self.subscription_retrieve(subscription_id)
    
    @tool
    def subscription_cancel(self, subscription_id: str, cancellation_reason: str = None,
                           cancel_at_period_end: bool = False, invoice_now: bool = False,
                           prorate: bool = True) -> dict:
        """Cancel a subscription.
        
        Args:
            subscription_id: ID of the subscription.
            cancellation_reason: Reason (max 500 chars).
            cancel_at_period_end: If true, cancel at period end, else immediately.
            invoice_now: If true, generate final invoice.
            prorate: If true, prorate final invoice.
        
        Returns:
            The canceled Subscription object.
        """
        sub = self._get_subscription(subscription_id)
        
        if cancellation_reason and len(cancellation_reason) > 500:
            raise ValueError("cancellation_reason must be at most 500 characters")
        
        if cancel_at_period_end:
            sub.cancel_at_period_end = True
            sub.canceled_at = self._now()
            if cancellation_reason:
                sub.cancellation_reason = cancellation_reason
        else:
            # Immediate cancellation
            if invoice_now:
                # Create final invoice
                invoice = self._create_subscription_invoice(sub, "manual")
                sub.latest_invoice_id = invoice.id
            
            sub.status = "canceled"
            sub.ended_at = self._now()
            sub.canceled_at = self._now()
            if cancellation_reason:
                sub.cancellation_reason = cancellation_reason
        
        return sub.model_dump()
    
    @tool
    def subscription_list(self, limit: int = 10, starting_after: str = None, 
                         ending_before: str = None, customer_id: str = None, 
                         status: str = None) -> dict:
        """List Subscriptions with pagination and optional filters.
        
        Args:
            limit: Max items to return (1-100).
            starting_after: Cursor for pagination after this ID.
            ending_before: Cursor for pagination before this ID.
            customer_id: Filter by customer.
            status: Filter by status.
        
        Returns:
            Dictionary with data.
        """
        if limit < 1 or limit > 100:
            raise ValueError("limit must be between 1 and 100")
        
        items = list(self.config.subscriptions.values())
        items.sort(key=lambda x: x.id)
        
        if customer_id:
            items = [s for s in items if s.customer_id == customer_id]
        if status:
            items = [s for s in items if s.status == status]
        
        if starting_after:
            items = [s for s in items if s.id > starting_after]
        if ending_before:
            items = [s for s in items if s.id < ending_before]
            items.reverse()
        
        data = [s.model_dump() for s in items[:limit]]
        return {"data": data}
    
    @tool
    def subscription_resume(self, subscription_id: str, billing_cycle_anchor: str = "now",
                           proration_behavior: str = "create_prorations") -> dict:
        """Resume a paused subscription.
        
        Args:
            subscription_id: ID of the subscription.
            billing_cycle_anchor: Either 'now' or a specific date.
            proration_behavior: create_prorations, always_invoice, none.
        
        Returns:
            The updated Subscription object.
        """
        sub = self._get_subscription(subscription_id)
        
        if sub.status != "paused":
            raise ValueError(f"Cannot resume subscription in '{sub.status}' status, must be 'paused'")
        
        if sub.collection_method != "charge_automatically":
            raise ValueError("Can only resume subscriptions with charge_automatically collection method")
        
        # Set status back to active
        sub.status = "active"
        
        # Create an invoice for the resumed period
        invoice = self._create_subscription_invoice(sub, "manual")
        sub.latest_invoice_id = invoice.id
        
        return sub.model_dump()
    
    @tool
    def subscription_item_update(self, subscription_item_id: str, quantity: int = None,
                                 price_id: str = None, metadata: dict = None) -> dict:
        """Update a subscription item's quantity or price.
        
        Args:
            subscription_item_id: ID of the subscription item.
            quantity: New quantity (1-999999).
            price_id: New price ID.
            metadata: New metadata.
        
        Returns:
            The updated SubscriptionItem.
        """
        si = self._get_subscription_item(subscription_item_id)
        
        if quantity is not None:
            if quantity < 1 or quantity > 999999:
                raise ValueError("quantity must be between 1 and 999999")
            si.quantity = quantity
        
        if price_id is not None:
            price = self._get_price(price_id)
            if price.type != "recurring":
                raise ValueError("Price must be recurring")
            si.price_id = price_id
        
        if metadata is not None:
            if len(metadata) > 20:
                raise ValueError("Metadata must have at most 20 keys")
            si.metadata = metadata
        
        return si.model_dump()
    
    @tool
    def subscription_item_delete(self, subscription_item_id: str, proration_behavior: str = "create_prorations") -> dict:
        """Delete a subscription item.
        
        Args:
            subscription_item_id: ID of the subscription item.
            proration_behavior: create_prorations, always_invoice, none.
        
        Returns:
            Deletion confirmation.
        """
        si = self._get_subscription_item(subscription_item_id)
        sub_id = si.subscription_id
        
        # Check if this is the last item
        remaining = [s for s in self.config.subscription_items.values() 
                    if s.subscription_id == sub_id and s.id != subscription_item_id]
        if len(remaining) == 0:
            raise ValueError("Cannot delete the last subscription item")
        
        # Handle prorations if needed
        sub = self._get_subscription(sub_id)
        if sub.status in ("active", "past_due", "trialing") and proration_behavior != "none":
            proration_items = self._create_proration_items(
                sub, [(si.price_id, si.quantity)], [], self._now(), sub.currency
            )
            for pi in proration_items:
                self.config.invoice_items[pi.id] = pi
        
        # Delete the item
        del self.config.subscription_items[subscription_item_id]
        
        return {"deleted": True, "id": subscription_item_id}
    
    # ========== Discount Tools ==========
    
    @tool
    def subscription_discount_create(self, subscription_id: str, coupon_id: str, 
                                     promotion_code_id: str = None) -> dict:
        """Apply a discount to a subscription.
        
        Args:
            subscription_id: ID of the Subscription.
            coupon_id: ID of the Coupon to apply.
            promotion_code_id: ID of the PromotionCode used (if any).
        
        Returns:
            The created Discount object.
        """
        sub = self._get_subscription(subscription_id)
        coupon = self._get_coupon(coupon_id)
        
        if not coupon.valid:
            raise ValueError("Coupon is no longer valid")
        
        # Check max redemptions on coupon
        if coupon.max_redemptions > 0 and coupon.times_redeemed >= coupon.max_redemptions:
            raise ValueError("Coupon has reached its maximum redemptions")
        
        # Check subscription discount limit (max 20)
        active_discounts = self._get_discounts_for_subscription(subscription_id)
        if len(active_discounts) >= 20:
            raise ValueError("Subscription already has the maximum of 20 discounts")
        
        discount = Discount(
            coupon_id=coupon_id,
            promotion_code_id=promotion_code_id or "",
            customer_id=sub.customer_id,
            subscription_id=subscription_id,
            start=self._now(),
            end=""
        )
        self.config.discounts.append(discount)
        
        # Increment times_redeemed on the coupon
        coupon.times_redeemed += 1
        
        return discount.model_dump()
    
    @tool
    def subscription_discount_delete(self, subscription_id: str, coupon_id: str) -> dict:
        """Remove a discount from a subscription.
        
        Args:
            subscription_id: ID of the Subscription.
            coupon_id: ID of the Coupon to remove.
        
        Returns:
            Deletion confirmation.
        """
        for d in self.config.discounts:
            if d.subscription_id == subscription_id and d.coupon_id == coupon_id and d.end == "":
                d.end = self._now()
                return {"deleted": True, "subscription_id": subscription_id, "coupon_id": coupon_id}
        
        raise ValueError(f"No active discount found for coupon '{coupon_id}' on subscription '{subscription_id}'")
    
    # ========== Invoice Tools ==========
    
    @tool
    def invoice_create(self, customer_id: str, subscription_id: str = None,
                      collection_method: str = "charge_automatically", days_until_due: int = None,
                      auto_advance: bool = False, metadata: dict = {}) -> dict:
        """Create a draft invoice for a customer.
        
        Args:
            customer_id: ID of the Customer.
            subscription_id: ID of the Subscription (optional).
            collection_method: 'charge_automatically' or 'send_invoice'.
            days_until_due: Due days for send_invoice.
            auto_advance: Whether to auto-advance on finalize.
            metadata: Key-value metadata.
        
        Returns:
            Invoice object (status=draft).
        """
        customer = self._get_customer(customer_id)
        
        if collection_method == "send_invoice" and (days_until_due is None or days_until_due < 1 or days_until_due > 365):
            raise ValueError("days_until_due is required (1-365) for send_invoice")
        
        invoice_id = self._next_id("in")
        
        # Collect pending invoice items
        pending_items = [ii for ii in self.config.invoice_items.values() 
                        if ii.customer_id == customer_id and ii.invoice_id == ""]
        
        # If subscription_id is provided, also add subscription items
        line_items = list(pending_items)
        sub = None
        if subscription_id:
            sub = self._get_subscription(subscription_id)
            sis = [si for si in self.config.subscription_items.values() 
                  if si.subscription_id == subscription_id]
            for si in sis:
                price = self._get_price(si.price_id)
                line_items.append(InvoiceItem(
                    id=self._next_id("ii"),
                    customer_id=customer_id,
                    invoice_id=invoice_id,
                    subscription_id=subscription_id,
                    amount=price.unit_amount * si.quantity,
                    currency=sub.currency,
                    description=f"{price.product_id} - {price.id} (x{si.quantity})",
                    discountable=True,
                    proration=False,
                    period_start=sub.current_period_start,
                    period_end=sub.current_period_end,
                    created=self._now()
                ))
        
        # Attach pending items to this invoice
        for pi in pending_items:
            pi.invoice_id = invoice_id
        
        if sub:
            subtotal, total_discount, total = self._calculate_invoice_totals(
                Invoice(id=invoice_id, customer_id=customer_id, currency=sub.currency, subscription_id=subscription_id),
                line_items
            )
            currency = sub.currency
        else:
            subtotal = sum(ii.amount for ii in line_items)
            total = subtotal
            currency = "usd"
        
        # Compute due_date as ISO string if days_until_due is provided
        due_date_str = ""
        if days_until_due is not None and days_until_due > 0:
            due_date_str = self._increment_time(days_until_due)
        
        invoice = Invoice(
            id=invoice_id,
            customer_id=customer_id,
            subscription_id=subscription_id or "",
            status="draft",
            collection_method=collection_method,
            currency=currency,
            amount_due=total,
            amount_paid=0,
            amount_remaining=total,
            subtotal=subtotal,
            total=total,
            auto_advance=auto_advance,
            due_date=due_date_str,
            billing_reason="manual",
            created=self._now()
        )
        
        self.config.invoices[invoice_id] = invoice
        
        # Save line items
        for item in line_items:
            self.config.invoice_items[item.id] = item
        
        return invoice.model_dump()
    
    @tool
    def invoice_retrieve(self, invoice_id: str) -> dict:
        """Retrieve an invoice by ID with line items.
        
        Args:
            invoice_id: ID of the invoice.
        
        Returns:
            Invoice object.
        """
        invoice = self._get_invoice(invoice_id)
        return invoice.model_dump()
    
    @tool
    def invoice_finalize(self, invoice_id: str, auto_advance: bool = None) -> dict:
        """Finalize a draft invoice -> open.
        
        Args:
            invoice_id: ID of the invoice.
            auto_advance: Override auto_advance flag.
        
        Returns:
            The updated Invoice object.
        """
        invoice = self._get_invoice(invoice_id)
        
        if invoice.status != "draft":
            raise ValueError(f"Cannot finalize invoice in '{invoice.status}' status")
        
        if auto_advance is not None:
            invoice.auto_advance = auto_advance
        
        # Recalculate totals
        invoice_items = [ii for ii in self.config.invoice_items.values() if ii.invoice_id == invoice_id]
        subtotal, total_discount, total = self._calculate_invoice_totals(invoice, invoice_items)
        invoice.subtotal = subtotal
        invoice.total = total
        invoice.amount_due = total
        invoice.amount_remaining = total
        
        invoice.status = "open"
        
        # Remove 'once' duration discounts upon finalization (regardless of payment)
        if invoice.subscription_id:
            self._remove_once_discounts(invoice.subscription_id)
        
        # If auto_advance and charge_automatically, attempt payment
        if invoice.auto_advance and invoice.collection_method == "charge_automatically":
            invoice = self._attempt_payment(invoice)
            
            # Handle subscription status updates
            if invoice.subscription_id:
                sub = self._get_subscription(invoice.subscription_id)
                if sub.status not in ("canceled", "incomplete_expired"):
                    if invoice.status == "paid":
                        # Payment succeeded, if subscription was incomplete make it active
                        if sub.status == "incomplete":
                            sub.status = "active"
                    else:
                        # Payment failed - subscription goes to past_due
                        sub.status = "past_due"
        
        return invoice.model_dump()
    
    @tool
    def invoice_pay(self, invoice_id: str) -> dict:
        """Attempt payment on an open invoice.
        
        Args:
            invoice_id: ID of the invoice.
        
        Returns:
            The updated Invoice object.
        """
        invoice = self._get_invoice(invoice_id)
        
        if invoice.status != "open":
            raise ValueError(f"Cannot pay invoice in '{invoice.status}' status")
        
        invoice.attempted = True
        invoice.attempt_count += 1
        
        # Determine if payment succeeds
        failure_rate = self.config.payment_failure_rate
        payment_fails = random.random() < failure_rate
        
        if payment_fails:
            # Payment failed
            invoice.status = "open"
            invoice.next_payment_attempt = self._increment_time(3)
            
            # If this is a charge_automatically invoice on a subscription, set status to past_due
            if invoice.subscription_id and invoice.collection_method == "charge_automatically":
                sub = self._get_subscription(invoice.subscription_id)
                if sub.status not in ("canceled", "incomplete_expired"):
                    sub.status = "past_due"
        else:
            # Payment succeeded
            invoice.status = "paid"
            invoice.amount_paid = invoice.total
            invoice.amount_remaining = 0
            
            # Remove 'once' duration discounts if not already removed
            if invoice.subscription_id:
                self._remove_once_discounts(invoice.subscription_id)
        
        return invoice.model_dump()
    
    @tool
    def invoice_void(self, invoice_id: str) -> dict:
        """Void an open invoice.
        
        Args:
            invoice_id: ID of the invoice.
        
        Returns:
            The updated Invoice object.
        """
        invoice = self._get_invoice(invoice_id)
        
        if invoice.status != "open":
            raise ValueError(f"Cannot void invoice in '{invoice.status}' status")
        
        invoice.status = "void"
        return invoice.model_dump()
    
    @tool
    def invoice_mark_uncollectible(self, invoice_id: str) -> dict:
        """Mark an open invoice as uncollectible.
        
        Args:
            invoice_id: ID of the invoice.
        
        Returns:
            The updated Invoice object.
        """
        invoice = self._get_invoice(invoice_id)
        
        if invoice.status != "open":
            raise ValueError(f"Cannot mark uncollectible invoice in '{invoice.status}' status")
        
        invoice.status = "uncollectible"
        return invoice.model_dump()
    
    @tool
    def invoice_list(self, limit: int = 10, starting_after: str = None, 
                    ending_before: str = None, customer_id: str = None,
                    subscription_id: str = None, status: str = None) -> dict:
        """List Invoices with pagination and optional filters.
        
        Args:
            limit: Max items to return (1-100).
            starting_after: Cursor for pagination after this ID.
            ending_before: Cursor for pagination before this ID.
            customer_id: Filter by customer.
            subscription_id: Filter by subscription.
            status: Filter by status.
        
        Returns:
            Dictionary with data.
        """
        if limit < 1 or limit > 100:
            raise ValueError("limit must be between 1 and 100")
        
        items = list(self.config.invoices.values())
        items.sort(key=lambda x: x.id)
        
        if customer_id:
            items = [i for i in items if i.customer_id == customer_id]
        if subscription_id:
            items = [i for i in items if i.subscription_id == subscription_id]
        if status:
            items = [i for i in items if i.status == status]
        
        if starting_after:
            items = [i for i in items if i.id > starting_after]
        if ending_before:
            items = [i for i in items if i.id < ending_before]
            items.reverse()
        
        data = [i.model_dump() for i in items[:limit]]
        return {"data": data}
    
    @tool
    def invoice_upcoming_preview(self, customer_id: str, subscription_id: str = None,
                                items: list = None, proration_date: str = None) -> dict:
        """Preview next invoice with optional prorations for items changes.
        
        Args:
            customer_id: ID of the Customer.
            subscription_id: ID of the Subscription.
            items: List of {price_id, quantity} to preview.
            proration_date: ISO 8601 date for proration.
        
        Returns:
            Preview Invoice object.
        """
        customer = self._get_customer(customer_id)
        
        if not subscription_id:
            raise ValueError("subscription_id is required")
        
        sub = self._get_subscription(subscription_id)
        
        # Build a simulated invoice
        preview_id = f"upcoming_in_{self.config.id_counters.get('in', 0)}"
        
        # Calculate line items from current subscription items
        current_sis = [si for si in self.config.subscription_items.values() 
                      if si.subscription_id == subscription_id]
        
        simulated_line_items = []
        subtotal = 0
        
        if items:
            # Use the provided items for preview
            for item_data in items:
                price_id = item_data["price_id"]
                quantity = item_data.get("quantity", 1)
                price = self._get_price(price_id)
                amount = price.unit_amount * quantity
                simulated_line_items.append({
                    "amount": amount,
                    "description": f"{price.product_id} - {price.id} (x{quantity})",
                    "discountable": True
                })
                subtotal += amount
            
            # Add proration items if items differ from current
            old_items = [(si.price_id, si.quantity) for si in current_sis]
            new_items = [(it["price_id"], it.get("quantity", 1)) for it in items]
            
            if old_items != new_items:
                pr_items = self._create_proration_items(
                    sub, old_items, new_items, proration_date or self._now(), sub.currency
                )
                for pi in pr_items:
                    simulated_line_items.append({
                        "amount": pi.amount,
                        "description": pi.description,
                        "discountable": pi.discountable
                    })
                    subtotal += pi.amount
        else:
            for si in current_sis:
                price = self._get_price(si.price_id)
                amount = price.unit_amount * si.quantity
                simulated_line_items.append({
                    "amount": amount,
                    "description": f"{price.product_id} - {price.id} (x{si.quantity})",
                    "discountable": True
                })
                subtotal += amount
        
        # Calculate discounts
        discountable_total = sum(li["amount"] for li in simulated_line_items if li["discountable"] and li["amount"] > 0)
        total_discount = 0
        if discountable_total > 0:
            total_discount = self._calculate_discount_amount(discountable_total, subscription_id, sub.currency)
        
        total = subtotal - total_discount
        if total < 0:
            total = 0
        
        preview = {
            "id": preview_id,
            "customer_id": customer_id,
            "subscription_id": subscription_id,
            "status": "draft",
            "currency": sub.currency,
            "amount_due": total,
            "amount_paid": 0,
            "amount_remaining": total,
            "subtotal": subtotal,
            "total": total,
            "lines": simulated_line_items,
            "billing_reason": "subscription_update",
            "created": self._now()
        }
        
        return preview
    
    # ========== Invoice Item Tools ==========
    
    @tool
    def invoice_item_create(self, customer_id: str, amount: int, currency: str = "usd",
                           invoice_id: str = None, subscription_id: str = None,
                           description: str = None, discountable: bool = True,
                           period_start: str = None, period_end: str = None,
                           metadata: dict = {}) -> dict:
        """Create a one-off invoice item.
        
        Args:
            customer_id: ID of the Customer.
            amount: Amount in smallest currency unit (negative for credit).
            currency: ISO 4217 currency.
            invoice_id: ID of a draft invoice to attach to.
            subscription_id: ID of related subscription.
            description: Line item description (0-500 chars).
            discountable: Whether discounts can apply.
            period_start: ISO 8601 service period start.
            period_end: ISO 8601 service period end.
            metadata: Key-value metadata.
        
        Returns:
            The created InvoiceItem.
        """
        customer = self._get_customer(customer_id)
        
        if description and len(description) > 500:
            raise ValueError("description must be at most 500 characters")
        
        if invoice_id:
            invoice = self._get_invoice(invoice_id)
            if invoice.status != "draft":
                raise ValueError("Can only add items to draft invoices")
        
        ii = InvoiceItem(
            id=self._next_id("ii"),
            customer_id=customer_id,
            invoice_id=invoice_id or "",
            subscription_id=subscription_id or "",
            amount=amount,
            currency=currency,
            description=description or "",
            discountable=discountable,
            proration=False,
            period_start=period_start or "",
            period_end=period_end or "",
            metadata=metadata,
            created=self._now()
        )
        self.config.invoice_items[ii.id] = ii
        
        # If attached to an invoice, recalc totals
        if invoice_id:
            invoice = self._get_invoice(invoice_id)
            invoice_items = [i for i in self.config.invoice_items.values() if i.invoice_id == invoice_id]
            subtotal, _, total = self._calculate_invoice_totals(invoice, invoice_items)
            invoice.subtotal = subtotal
            invoice.total = total
            invoice.amount_due = total
            invoice.amount_remaining = total
        
        return ii.model_dump()
    
    @tool
    def invoice_item_retrieve(self, invoice_item_id: str) -> dict:
        """Retrieve an invoice item by ID.
        
        Args:
            invoice_item_id: ID of the invoice item.
        
        Returns:
            The InvoiceItem.
        """
        ii = self._get_invoice_item(invoice_item_id)
        return ii.model_dump()
    
    @tool
    def invoice_item_update(self, invoice_item_id: str, amount: int = None,
                           description: str = None, period_start: str = None,
                           period_end: str = None, metadata: dict = None) -> dict:
        """Update an invoice item.
        
        Args:
            invoice_item_id: ID of the invoice item.
            amount: New amount.
            description: New description.
            period_start: New period start.
            period_end: New period end.
            metadata: New metadata.
        
        Returns:
            The updated InvoiceItem.
        """
        ii = self._get_invoice_item(invoice_item_id)
        
        if ii.invoice_id:
            invoice = self._get_invoice(ii.invoice_id)
            if invoice.status != "draft":
                raise ValueError("Can only update items on draft invoices")
        
        if amount is not None:
            ii.amount = amount
        if description is not None:
            if len(description) > 500:
                raise ValueError("description must be at most 500 characters")
            ii.description = description
        if period_start is not None:
            ii.period_start = period_start
        if period_end is not None:
            ii.period_end = period_end
        if metadata is not None:
            if len(metadata) > 20:
                raise ValueError("Metadata must have at most 20 keys")
            ii.metadata = metadata
        
        # Recalc invoice totals if attached
        if ii.invoice_id:
            invoice = self._get_invoice(ii.invoice_id)
            invoice_items = [i for i in self.config.invoice_items.values() if i.invoice_id == ii.invoice_id]
            subtotal, _, total = self._calculate_invoice_totals(invoice, invoice_items)
            invoice.subtotal = subtotal
            invoice.total = total
            invoice.amount_due = total
            invoice.amount_remaining = total
        
        return ii.model_dump()
    
    @tool
    def invoice_item_delete(self, invoice_item_id: str) -> dict:
        """Delete an invoice item.
        
        Args:
            invoice_item_id: ID of the invoice item.
        
        Returns:
            Deletion confirmation.
        """
        ii = self._get_invoice_item(invoice_item_id)
        
        if ii.invoice_id:
            invoice = self._get_invoice(ii.invoice_id)
            if invoice.status != "draft":
                raise ValueError("Can only delete items from draft invoices")
        
        invoice_id = ii.invoice_id
        del self.config.invoice_items[invoice_item_id]
        
        # Recalc invoice totals if attached
        if invoice_id:
            invoice = self._get_invoice(invoice_id)
            remaining = [i for i in self.config.invoice_items.values() if i.invoice_id == invoice_id]
            subtotal, _, total = self._calculate_invoice_totals(invoice, remaining)
            invoice.subtotal = subtotal
            invoice.total = total
            invoice.amount_due = total
            invoice.amount_remaining = total
        
        return {"deleted": True, "id": invoice_item_id}
    
    @tool
    def invoice_item_list(self, limit: int = 10, starting_after: str = None,
                         ending_before: str = None, customer_id: str = None,
                         invoice_id: str = None) -> dict:
        """List invoice items with pagination and optional filters.
        
        Args:
            limit: Max items to return (1-100).
            starting_after: Cursor for pagination after this ID.
            ending_before: Cursor for pagination before this ID.
            customer_id: Filter by customer.
            invoice_id: Filter by invoice.
        
        Returns:
            Dictionary with data.
        """
        if limit < 1 or limit > 100:
            raise ValueError("limit must be between 1 and 100")
        
        items = list(self.config.invoice_items.values())
        items.sort(key=lambda x: x.id)
        
        if customer_id:
            items = [i for i in items if i.customer_id == customer_id]
        if invoice_id:
            items = [i for i in items if i.invoice_id == invoice_id]
        
        if starting_after:
            items = [i for i in items if i.id > starting_after]
        if ending_before:
            items = [i for i in items if i.id < ending_before]
            items.reverse()
        
        data = [i.model_dump() for i in items[:limit]]
        return {"data": data}
    
    # ========== Coupon Tools ==========
    
    @tool
    def coupon_create(self, percent_off: float = None, amount_off: int = None,
                     currency: str = "usd", duration: str = "once",
                     duration_in_months: int = None, name: str = None,
                     max_redemptions: int = None, redeem_by: str = None,
                     metadata: dict = {}) -> dict:
        """Create a Coupon.
        
        Args:
            percent_off: Percentage discount (0.1-100).
            amount_off: Fixed amount discount (>0).
            currency: Currency for amount_off.
            duration: once, forever, repeating.
            duration_in_months: Required if duration=repeating (1-12).
            name: Display name (0-40 chars).
            max_redemptions: Maximum redemptions (1-999999).
            redeem_by: ISO 8601 expiration.
            metadata: Key-value metadata.
        
        Returns:
            The created Coupon.
        """
        if percent_off is not None and amount_off is not None:
            raise ValueError("Cannot set both percent_off and amount_off")
        if percent_off is None and amount_off is None:
            raise ValueError("Must set either percent_off or amount_off")
        
        if percent_off is not None:
            if percent_off < 0.1 or percent_off > 100:
                raise ValueError("percent_off must be between 0.1 and 100")
        if amount_off is not None:
            if amount_off <= 0:
                raise ValueError("amount_off must be > 0")
        
        if duration not in ("once", "forever", "repeating"):
            raise ValueError("duration must be once, forever, or repeating")
        
        if duration == "repeating":
            if duration_in_months is None or duration_in_months < 1 or duration_in_months > 12:
                raise ValueError("duration_in_months is required (1-12) for repeating duration")
        else:
            duration_in_months = 0
        
        if name and len(name) > 40:
            raise ValueError("name must be at most 40 characters")
        
        coupon_id = self._next_id("coupon")
        
        coupon = Coupon(
            id=coupon_id,
            name=name or "",
            percent_off=percent_off if percent_off is not None else 0.0,
            amount_off=amount_off if amount_off is not None else 0,
            currency=currency,
            duration=duration,
            duration_in_months=duration_in_months or 0,
            max_redemptions=max_redemptions or 0,
            redeem_by=redeem_by or "",
            valid=True,
            times_redeemed=0,
            metadata=metadata,
            created=self._now()
        )
        self.config.coupons[coupon_id] = coupon
        return coupon.model_dump()
    
    @tool
    def coupon_retrieve(self, coupon_id: str) -> dict:
        """Retrieve a Coupon by ID.
        
        Args:
            coupon_id: ID of the coupon.
        
        Returns:
            The Coupon.
        """
        coupon = self._get_coupon(coupon_id)
        return coupon.model_dump()
    
    @tool
    def coupon_update(self, coupon_id: str, name: str = None, metadata: dict = None) -> dict:
        """Update a Coupon.
        
        Args:
            coupon_id: ID of the coupon.
            name: New name.
            metadata: New metadata.
        
        Returns:
            The updated Coupon.
        """
        coupon = self._get_coupon(coupon_id)
        if name is not None:
            if len(name) > 40:
                raise ValueError("name must be at most 40 characters")
            coupon.name = name
        if metadata is not None:
            if len(metadata) > 20:
                raise ValueError("Metadata must have at most 20 keys")
            coupon.metadata = metadata
        return coupon.model_dump()
    
    @tool
    def coupon_list(self, limit: int = 10, starting_after: str = None, ending_before: str = None) -> dict:
        """List Coupons with pagination.
        
        Args:
            limit: Max items to return (1-100).
            starting_after: Cursor for pagination after this ID.
            ending_before: Cursor for pagination before this ID.
        
        Returns:
            Dictionary with data.
        """
        if limit < 1 or limit > 100:
            raise ValueError("limit must be between 1 and 100")
        
        items = list(self.config.coupons.values())
        items.sort(key=lambda x: x.id)
        
        if starting_after:
            items = [c for c in items if c.id > starting_after]
        if ending_before:
            items = [c for c in items if c.id < ending_before]
            items.reverse()
        
        data = [c.model_dump() for c in items[:limit]]
        return {"data": data}
    
    @tool
    def coupon_delete(self, coupon_id: str) -> dict:
        """Delete a Coupon.
        
        Args:
            coupon_id: ID of the coupon.
        
        Returns:
            Deletion confirmation.
        """
        coupon = self._get_coupon(coupon_id)
        coupon.valid = False
        return {"deleted": True, "id": coupon_id}
    
    # ========== Promotion Code Tools ==========
    
    @tool
    def promotion_code_create(self, coupon_id: str, code: str = None, active: bool = True,
                             customer_id: str = None, first_time_transaction: bool = False,
                             minimum_amount: int = None, minimum_amount_currency: str = None,
                             expires_at: str = None, max_redemptions: int = None,
                             metadata: dict = {}) -> dict:
        """Create a PromotionCode linked to a coupon.
        
        Args:
            coupon_id: ID of the Coupon.
            code: Customer-facing code (alphanumeric+dashes, 1-500 chars).
            active: Whether active.
            customer_id: Restrict to specific customer.
            first_time_transaction: Only for first-time customers.
            minimum_amount: Minimum amount required (0-999999).
            minimum_amount_currency: Currency for minimum amount.
            expires_at: ISO 8601 expiration.
            max_redemptions: Max redemptions for this code (1-999999).
            metadata: Key-value metadata.
        
        Returns:
            The created PromotionCode.
        """
        coupon = self._get_coupon(coupon_id)
        
        if not code:
            code = f"PROMO_{self._next_id('promo')}"
        
        if len(code) < 1 or len(code) > 500:
            raise ValueError("code must be between 1 and 500 characters")
        
        # Check uniqueness among active codes
        for pc in self.config.promotion_codes.values():
            if pc.code == code and pc.active:
                raise ValueError(f"Promotion code '{code}' already exists and is active")
        
        if minimum_amount is not None and (minimum_amount < 0 or minimum_amount > 999999):
            raise ValueError("minimum_amount must be between 0 and 999999")
        
        promo_id = self._next_id("promo")
        
        promo = PromotionCode(
            id=promo_id,
            code=code,
            coupon_id=coupon_id,
            active=active,
            customer_id=customer_id or "",
            first_time_transaction=first_time_transaction,
            minimum_amount=minimum_amount or 0,
            minimum_amount_currency=minimum_amount_currency or "",
            expires_at=expires_at or "",
            max_redemptions=max_redemptions or 0,
            times_redeemed=0,
            metadata=metadata,
            created=self._now()
        )
        self.config.promotion_codes[promo_id] = promo
        return promo.model_dump()
    
    @tool
    def promotion_code_retrieve(self, promotion_code_id: str) -> dict:
        """Retrieve a PromotionCode by ID.
        
        Args:
            promotion_code_id: ID of the promotion code.
        
        Returns:
            The PromotionCode.
        """
        promo = self._get_promotion_code(promotion_code_id)
        return promo.model_dump()
    
    @tool
    def promotion_code_update(self, promotion_code_id: str, active: bool = None,
                              metadata: dict = None) -> dict:
        """Update a PromotionCode.
        
        Args:
            promotion_code_id: ID of the promotion code.
            active: New active status.
            metadata: New metadata.
        
        Returns:
            The updated PromotionCode.
        """
        promo = self._get_promotion_code(promotion_code_id)
        if active is not None:
            promo.active = active
        if metadata is not None:
            if len(metadata) > 20:
                raise ValueError("Metadata must have at most 20 keys")
            promo.metadata = metadata
        return promo.model_dump()
    
    @tool
    def promotion_code_list(self, limit: int = 10, starting_after: str = None,
                           ending_before: str = None, coupon_id: str = None,
                           code: str = None, active: bool = None) -> dict:
        """List PromotionCodes with pagination and optional filters.
        
        Args:
            limit: Max items to return (1-100).
            starting_after: Cursor for pagination after this ID.
            ending_before: Cursor for pagination before this ID.
            coupon_id: Filter by coupon.
            code: Exact match on code.
            active: Filter by active status.
        
        Returns:
            Dictionary with data.
        """
        if limit < 1 or limit > 100:
            raise ValueError("limit must be between 1 and 100")
        
        items = list(self.config.promotion_codes.values())
        items.sort(key=lambda x: x.id)
        
        if coupon_id:
            items = [p for p in items if p.coupon_id == coupon_id]
        if code:
            items = [p for p in items if p.code == code]
        if active is not None:
            items = [p for p in items if p.active == active]
        
        if starting_after:
            items = [p for p in items if p.id > starting_after]
        if ending_before:
            items = [p for p in items if p.id < ending_before]
            items.reverse()
        
        data = [p.model_dump() for p in items[:limit]]
        return {"data": data}


TOOL_CLASS = SubManager
