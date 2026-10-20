from pydantic import BaseModel, Field
from typing import Dict, List, Optional, Union
from datetime import datetime

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Database Schema
# ---------------------------------------------------------------------------

class PolicyWindows(BaseModel):
    """Network response and arbitration windows in days."""
    presentment_limit_days: int = Field(default=120, description="Max days after transaction date a chargeback may be presented")
    visa_first_response_days: int = Field(default=30, description="Visa representment response window in days")
    mastercard_first_response_days: int = Field(default=45, description="Mastercard representment response window in days")
    mastercard_prearb_response_days: int = Field(default=20, description="Mastercard pre-arbitration response window in days")
    arbitration_filing_days: int = Field(default=45, description="Arbitration filing window in days")


class DeskProfile(BaseModel):
    """The platform's acquiring identity and the seed for every derived deadline."""
    profile_id: str = Field(default="acct_1MbQn92eZvKYlo2C", description="Desk identifier")
    platform_name: str = Field(default="Acme Payments", description="PSP or merchant-of-record name")
    default_currency: str = Field(default="usd", description="Default currency code")
    merchant_id: str = Field(default="MERCHANT-001", description="Acquirer merchant descriptor reference")
    policy_windows: PolicyWindows = Field(default_factory=PolicyWindows, description="Response and arbitration windows in days")


class BillingDetails(BaseModel):
    """Billing address/contact information on a charge."""
    name: str = Field(default="", description="Billing name")
    email: str = Field(default="", description="Billing email")
    phone: str = Field(default="", description="Billing phone")
    address: Dict[str, str] = Field(default={}, description="Billing address")


class PaymentMethodDetails(BaseModel):
    """Card payment method details on a charge."""
    brand: str = Field(default="visa", description="Card brand")
    last4: str = Field(default="4242", description="Card last four digits")
    exp_month: int = Field(default=4, description="Card expiry month")
    exp_year: int = Field(default=2025, description="Card expiry year")
    network: str = Field(default="visa", description="Card network (visa | mastercard)")
    funding: str = Field(default="credit", description="Card funding")
    country: str = Field(default="US", description="Card country")


class Charge(BaseModel):
    """The paid card transaction the dispute hangs off; a read-mostly projection."""
    id: str = Field(..., description="Charge id")
    object: str = Field(default="charge", description="Constant 'charge'")
    amount: int = Field(..., ge=0, description="Transaction amount in cents")
    currency: str = Field(default="usd", description="Currency code")
    created: int = Field(..., ge=0, description="Unix timestamp of charge creation")
    payment_intent_id: str = Field(..., description="PaymentIntent id")
    customer: str = Field(default="", description="Customer reference id")
    customer_email: str = Field(default="", description="Customer email")
    customer_name: str = Field(default="", description="Customer name")
    billing_details: BillingDetails = Field(default_factory=BillingDetails, description="Billing details")
    payment_method_details: PaymentMethodDetails = Field(default_factory=PaymentMethodDetails, description="Payment method details")
    captured: bool = Field(default=True, description="Whether funds were captured")
    amount_captured: int = Field(default=0, ge=0, description="Captured amount in cents")
    refunded: bool = Field(default=False, description="Whether the charge was refunded")
    amount_refunded: int = Field(default=0, ge=0, description="Refunded amount in cents")
    status: str = Field(default="succeeded", description="Charge status: succeeded or refunded")
    dispute_ids: List[str] = Field(default=[], description="Dispute ids presented against this charge")
    metadata: Dict[str, str] = Field(default={}, description="Arbitrary key-value metadata")


class Evidence(BaseModel):
    """The representment payload attached to a Dispute."""
    product_description: Optional[str] = Field(default=None, description="Free-text product description")
    product_type: Optional[str] = Field(default=None, description="'service' or 'product'")
    customer_name: Optional[str] = Field(default=None, description="Customer name")
    customer_email_address: Optional[str] = Field(default=None, description="Customer email")
    customer_purchase_ip: Optional[str] = Field(default=None, description="Customer purchase IP address")
    customer_signature: Optional[str] = Field(default=None, description="Customer signature text")
    billing_address: Optional[str] = Field(default=None, description="Billing address text")
    shipping_address: Optional[str] = Field(default=None, description="Shipping address text")
    shipping_carrier: Optional[str] = Field(default=None, description="Carrier name")
    shipping_tracking_number: Optional[str] = Field(default=None, description="Tracking number")
    shipping_date: Optional[str] = Field(default=None, description="Shipping date text")
    shipping_documentation: Optional[str] = Field(default=None, description="File id of shipping documentation")
    receipt: Optional[str] = Field(default=None, description="File id of the receipt")
    service_date: Optional[str] = Field(default=None, description="Service date text")
    service_documentation: Optional[str] = Field(default=None, description="File id of service documentation")
    cancellation_policy: Optional[str] = Field(default=None, description="Cancellation policy text")
    cancellation_policy_disclosure: Optional[str] = Field(default=None, description="Cancellation policy disclosure text")
    cancellation_rebuttal: Optional[str] = Field(default=None, description="Cancellation rebuttal text")
    refund_policy: Optional[str] = Field(default=None, description="Refund policy text")
    refund_policy_disclosure: Optional[str] = Field(default=None, description="Refund policy disclosure text")
    refund_refusal_explanation: Optional[str] = Field(default=None, description="Explanation of refused refund")
    customer_communication: Optional[str] = Field(default=None, description="File id of customer emails/chat log")
    duplicate_charge_id: Optional[str] = Field(default=None, description="Id of the duplicate charge")
    duplicate_charge_explanation: Optional[str] = Field(default=None, description="Explanation of the duplicate charge")
    duplicate_charge_documentation: Optional[str] = Field(default=None, description="File id of duplicate documentation")
    access_activity_log: Optional[str] = Field(default=None, description="File id of access log")
    uncategorized_file: Optional[str] = Field(default=None, description="File id of an uncategorized document")
    uncategorized_text: Optional[str] = Field(default=None, description="Free-text supporting claim")


# Substantive evidence fields (single discipline source of truth)
SUBSTANTIVE_FIELDS = [
    "product_description", "customer_name", "customer_email_address", "customer_purchase_ip",
    "customer_signature", "billing_address", "shipping_address", "shipping_carrier",
    "shipping_tracking_number", "shipping_date", "shipping_documentation", "receipt",
    "service_date", "service_documentation", "cancellation_policy", "cancellation_policy_disclosure",
    "cancellation_rebuttal", "refund_policy", "refund_policy_disclosure", "refund_refusal_explanation",
    "customer_communication", "duplicate_charge_id", "duplicate_charge_explanation",
    "duplicate_charge_documentation", "access_activity_log", "uncategorized_file", "uncategorized_text",
    "product_type",
]

# Fields that accept a file id (vs plain text)
FILE_FIELDS = {
    "shipping_documentation", "receipt", "service_documentation", "customer_communication",
    "duplicate_charge_documentation", "access_activity_log", "uncategorized_file",
}


class EvidenceDetails(BaseModel):
    """The response-clock and submission-state container nested in Dispute."""
    due_by: int = Field(default=0, ge=0, description="Unix timestamp of the network response deadline")
    has_evidence: bool = Field(default=False, description="Whether any substantive evidence field is populated")
    past_due: bool = Field(default=False, description="True when today > due_by with submission_count == 0")
    submission_count: int = Field(default=0, ge=0, description="Number of representments submitted")
    submission_status: str = Field(default="not_specified", description="not_specified | submitted | verified")


class Dispute(BaseModel):
    """The central chargeback state machine."""
    id: str = Field(..., description="Dispute id")
    object: str = Field(default="dispute", description="Constant 'dispute'")
    amount: int = Field(..., ge=0, description="Disputed amount in cents")
    currency: str = Field(default="usd", description="Currency code")
    charge: str = Field(..., description="Charge id the dispute is against")
    payment: str = Field(..., description="PaymentIntent id")
    created: int = Field(..., ge=0, description="Unix timestamp of presentment")
    reason: str = Field(..., description="Chargeback reason")
    status: str = Field(..., description="needs_response | under_review | won | lost | warning_needs_response | warning_closed | charge_refunded | pre_arbitration | arbitration")
    cycle: int = Field(default=1, ge=1, description="Dispute cycle")
    network: str = Field(default="visa", description="Card network (visa | mastercard)")
    evidence: Evidence = Field(default_factory=Evidence, description="Nested Evidence object")
    evidence_details: EvidenceDetails = Field(default_factory=EvidenceDetails, description="Nested EvidenceDetails object")
    is_charge_refundable: bool = Field(default=True, description="True while disputed funds are recoverable on a win")
    balance_transaction_ids: List[str] = Field(default=[], description="Ids of chargeback and chargeback_reversal balance transactions")
    livemode: bool = Field(default=False, description="Constant false")
    metadata: Dict[str, str] = Field(default={}, description="Arbitrary key-value metadata")


class FileRecord(BaseModel):
    """An uploaded evidence document referenced by the Evidence object."""
    id: str = Field(..., description="File id")
    object: str = Field(default="file", description="Constant 'file'")
    created: int = Field(..., ge=0, description="Unix timestamp of upload")
    filename: str = Field(..., description="File name")
    purpose: str = Field(default="dispute_evidence", description="File purpose")
    size: int = Field(..., ge=0, description="File size in bytes")
    type: str = Field(..., description="pdf | png | jpg")
    title: str = Field(default="", description="Human-readable title")
    url: str = Field(..., description="Downloadable reference URL")


class DisputeBalanceTransaction(BaseModel):
    """The funds ledger movement (chargeback debit or chargeback reversal)."""
    id: str = Field(..., description="Balance transaction id")
    object: str = Field(default="balance_transaction", description="Constant 'balance_transaction'")
    type: str = Field(..., description="chargeback | chargeback_reversal")
    amount: int = Field(..., description="Signed cents; negative debit, positive reversal")
    fee: int = Field(default=0, ge=0, description="Network/chargeback fee in cents")
    currency: str = Field(default="usd", description="Currency code")
    net: int = Field(..., description="Net amount = amount + fee")
    status: str = Field(default="available", description="available | pending")
    report_category: str = Field(default="chargeback_with_fee", description="Accounting classification")
    dispute_id: str = Field(..., description="Link to the dispute")
    created: int = Field(..., ge=0, description="Unix timestamp")


class DisputeEvent(BaseModel):
    """Append-only ledger mirroring every dispute transition."""
    event_id: str = Field(..., description="Event identifier")
    type: str = Field(..., description="Event type")
    created: int = Field(..., ge=0, description="Unix timestamp of the event")
    dispute_id: str = Field(..., description="Linked dispute id")
    data: Dict[str, Union[str, int, bool]] = Field(default={}, description="Event payload")


class MainModel(BaseModel):
    """Top-level scenario model holding the full dispute desk state."""
    current_time: str = Field(default="2022-11-06T12:00:00Z", description="Current time as an ISO-8601 string")
    profile: DeskProfile = Field(default_factory=DeskProfile, description="Desk profile")
    charges: Dict[str, Charge] = Field(default_factory=lambda: {
        "ch_1MbQn92eZvKYlo2CwX0jR6pE": Charge(
            id="ch_1MbQn92eZvKYlo2CwX0jR6pE",
            amount=150000,
            currency="usd",
            created=1665000000,
            payment_intent_id="pi_1MbQn92eZvKYlo2CwX0jR6pE",
            customer="cus_123",
            customer_email="c.reyes@example.com",
            customer_name="Carlos Reyes",
            billing_details=BillingDetails(name="Carlos Reyes", email="c.reyes@example.com"),
            payment_method_details=PaymentMethodDetails(
                brand="visa", last4="4242", exp_month=4, exp_year=2025,
                network="visa", funding="credit", country="US",
            ),
            captured=True,
            amount_captured=150000,
            status="succeeded",
        ),
        "ch_1MbQnAMD2eZvKYlo2Co3q7sF": Charge(
            id="ch_1MbQnAMD2eZvKYlo2Co3q7sF",
            amount=45000,
            currency="usd",
            created=1665300000,
            payment_intent_id="pi_1MbQnAMD2eZvKYlo2Co3q7sF",
            customer="cus_456",
            customer_email="a.kim@example.com",
            customer_name="Aiko Kim",
            billing_details=BillingDetails(name="Aiko Kim", email="a.kim@example.com"),
            payment_method_details=PaymentMethodDetails(
                brand="mastercard", last4="5555", exp_month=8, exp_year=2026,
                network="mastercard", funding="credit", country="US",
            ),
            captured=True,
            amount_captured=45000,
            status="succeeded",
        ),
    }, description="Charges keyed by charge id")
    disputes: Dict[str, Dispute] = Field(default={}, description="Disputes keyed by dispute id")
    files: Dict[str, FileRecord] = Field(default={}, description="Evidence files keyed by file id")
    balance_transactions: Dict[str, DisputeBalanceTransaction] = Field(default={}, description="Balance transactions keyed by bt id")
    dispute_events: Dict[str, DisputeEvent] = Field(default={}, description="Events keyed by event id")


DATABASE_SCHEMA = [
    PolicyWindows, DeskProfile, BillingDetails, PaymentMethodDetails, Charge,
    Evidence, EvidenceDetails, Dispute, FileRecord, DisputeBalanceTransaction,
    DisputeEvent, MainModel,
]

# ---------------------------------------------------------------------------
# Reference Data
# ---------------------------------------------------------------------------

DISPUTE_REASONS = [
    {"id": "bank_cannot_process", "visa_code": "12.1", "mastercard_code": "4831"},
    {"id": "check_returned", "visa_code": "76.1", "mastercard_code": "4834"},
    {"id": "credit_not_processed", "visa_code": "30.1", "mastercard_code": "4854"},
    {"id": "customer_initiated", "visa_code": "10.2", "mastercard_code": "4853"},
    {"id": "debit_not_authorized", "visa_code": "12.3", "mastercard_code": "4837"},
    {"id": "duplicate", "visa_code": "12.5", "mastercard_code": "4835"},
    {"id": "fraudulent", "visa_code": "10.4", "mastercard_code": "4863"},
    {"id": "general", "visa_code": "02.0", "mastercard_code": "4808"},
    {"id": "incorrect_account_details", "visa_code": "13.5", "mastercard_code": "4840"},
    {"id": "insufficient_funds", "visa_code": "05.1", "mastercard_code": "4849"},
    {"id": "product_not_received", "visa_code": "13.1", "mastercard_code": "4855"},
    {"id": "product_unacceptable", "visa_code": "13.6", "mastercard_code": "4853"},
    {"id": "subscription_canceled", "visa_code": "13.7", "mastercard_code": "4841"},
    {"id": "unrecognized", "visa_code": "10.4", "mastercard_code": "4863"},
    {"id": "data_store_deficient", "visa_code": "13.5", "mastercard_code": "4841"},
]

DISPUTE_STATUSES = [
    "charge_refunded", "lost", "needs_response", "under_review", "warning_closed",
    "warning_needs_response", "won", "pre_arbitration", "arbitration",
]

EVIDENCE_SUBMISSION_STATUS = ["not_specified", "submitted", "verified"]

FILE_PURPOSES = [
    "dispute_evidence", "account_requirement", "company_logo", "customer_signature",
    "identity_document", "pci_document", "tax_document_user_upload",
]

EVIDENCE_FIELDS = [
    {"name": "product_description", "type": "text"},
    {"name": "product_type", "type": "text"},
    {"name": "customer_name", "type": "text"},
    {"name": "customer_email_address", "type": "text"},
    {"name": "customer_purchase_ip", "type": "text"},
    {"name": "customer_signature", "type": "text"},
    {"name": "billing_address", "type": "text"},
    {"name": "shipping_address", "type": "text"},
    {"name": "shipping_carrier", "type": "text"},
    {"name": "shipping_tracking_number", "type": "text"},
    {"name": "shipping_date", "type": "text"},
    {"name": "shipping_documentation", "type": "file"},
    {"name": "receipt", "type": "file"},
    {"name": "service_date", "type": "text"},
    {"name": "service_documentation", "type": "file"},
    {"name": "cancellation_policy", "type": "text"},
    {"name": "cancellation_policy_disclosure", "type": "text"},
    {"name": "cancellation_rebuttal", "type": "text"},
    {"name": "refund_policy", "type": "text"},
    {"name": "refund_policy_disclosure", "type": "text"},
    {"name": "refund_refusal_explanation", "type": "text"},
    {"name": "customer_communication", "type": "file"},
    {"name": "duplicate_charge_id", "type": "text"},
    {"name": "duplicate_charge_explanation", "type": "text"},
    {"name": "duplicate_charge_documentation", "type": "file"},
    {"name": "access_activity_log", "type": "file"},
    {"name": "uncategorized_file", "type": "file"},
    {"name": "uncategorized_text", "type": "text"},
]

NETWORK_RESPONSE_WINDOWS = {
    "presentment_limit_days": 120,
    "visa_first_response_days": 30,
    "mastercard_first_response_days": 45,
    "mastercard_prearb_response_days": 20,
    "arbitration_filing_days": 45,
}

CHARGEBACK_REASON_CODES = [
    {"network": "visa", "code": "10.4", "label": "No Cardholder Authorization"},
    {"network": "visa", "code": "13.1", "label": "Merchandise/Services Not Received"},
    {"network": "visa", "code": "13.6", "label": "Not As Described or Defective"},
    {"network": "visa", "code": "30.1", "label": "Credit Not Processed"},
    {"network": "visa", "code": "12.3", "label": "Debit Not Authorized"},
    {"network": "mastercard", "code": "4837", "label": "No Cardholder Authorization"},
    {"network": "mastercard", "code": "4853", "label": "Cardholder Dispute - not as described/defective"},
    {"network": "mastercard", "code": "4841", "label": "Cancelled Recurring Transaction"},
    {"network": "mastercard", "code": "4863", "label": "Cardholder Does Not Recognize - potential fraud"},
    {"network": "mastercard", "code": "4855", "label": "Goods/Services Not Provided"},
]

EVENT_TYPES = [
    "charge.dispute.created", "charge.dispute.updated", "charge.dispute.funds_withdrawn",
    "charge.dispute.funds_reinstated", "charge.dispute.closed", "charge.dispute.won",
    "charge.dispute.lost",
]

ERROR_CODES = [
    {"code": "resource_missing", "message": "No such resource"},
    {"code": "dispute_evidence_invalid", "message": "Invalid evidence field value"},
    {"code": "dispute_evidence_missing", "message": "Evidence missing required submit condition"},
    {"code": "charge_already_disputed", "message": "This charge already has an open dispute in the current cycle"},
    {"code": "presentment_window_expired", "message": "Charge is outside the presentment window"},
    {"code": "invalid_parameter", "message": "Invalid parameter value"},
    {"code": "dispute_not_submittable", "message": "Dispute is not in a submittable state"},
    {"code": "dispute_past_due", "message": "Dispute is past due and auto-lost"},
    {"code": "invalid_outcome", "message": "Invalid network outcome for dispute state"},
]

REFERENCE_TABLES = {
    "dispute_reasons": DISPUTE_REASONS,
    "dispute_statuses": [{"id": s} for s in DISPUTE_STATUSES],
    "evidence_submission_status": [{"id": s} for s in EVIDENCE_SUBMISSION_STATUS],
    "file_purposes": [{"id": p} for p in FILE_PURPOSES],
    "evidence_fields": EVIDENCE_FIELDS,
    "network_response_windows": [{"key": k, "days": v} for k, v in NETWORK_RESPONSE_WINDOWS.items()],
    "chargeback_reason_codes": CHARGEBACK_REASON_CODES,
    "event_types": [{"id": t} for t in EVENT_TYPES],
    "error_codes": ERROR_CODES,
}

# Authoring policy for the host WorldAuthor (domain invariants live in validate_authoring).
AUTHORING_POLICY = {
    "seed": ["/charges", "/files", "/profile/merchant_id"],
    "advance": ["/current_time"],
    "protected": [
        "/disputes/*/id", "/disputes/*/object", "/disputes/*/charge", "/disputes/*/payment",
        "/disputes/*/created", "/charges/*/id", "/charges/*/payment_intent_id",
        "/balance_transactions/*/id", "/dispute_events/*/event_id", "/files/*/id",
    ],
    "collections": {
        "/charges": {"key": "id"},
        "/files": {"key": "id"},
        "/balance_transactions": {"key": "id"},
        "/dispute_events": {"key": "event_id"},
    },
}

# ---------------------------------------------------------------------------
# Environment Class
# ---------------------------------------------------------------------------

class DisputeDesk:
    """An acquiring-side card-network chargeback and representment desk."""

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = MainModel(**config)

    # ---------------- helpers ----------------

    def _unix(self, iso: str) -> int:
        """Convert an ISO-8601 string to a unix timestamp."""
        return int(datetime.fromisoformat(iso.replace("Z", "+00:00")).timestamp())

    def _now(self) -> int:
        return self._unix(self.config.current_time)

    def _profile_today(self) -> int:
        return self._now()

    def _error(self, code: str, message: str, param: str = None, doc_url: str = None) -> dict:
        err = {"code": code, "message": message, "type": "invalid_request_error"}
        if doc_url:
            err["doc_url"] = doc_url
        if param:
            err["param"] = param
        return {"error": err}

    def _err(self, code: str, msg: str, param: str = None, doc_url: str = None) -> dict:
        return self._error(code, msg, param, doc_url)

    def _next_id(self, prefix: str, existing_ids: Dict[str, object]) -> str:
        """Allocate a deterministic unique id not present in the given collection."""
        last = 0
        for eid in existing_ids.keys():
            if isinstance(eid, str) and eid.startswith(prefix):
                suffix = eid[len(prefix):]
                if suffix.isdigit():
                    last = max(last, int(suffix))
        candidate = prefix + str(last + 1)
        while candidate in existing_ids:
            last += 1
            candidate = prefix + str(last + 1)
        return candidate

    def _next_bt_id(self, dispute_id: str) -> str:
        """Allocate a unique balance-transaction id."""
        return self._next_id("txn_", self.config.balance_transactions)

    def _next_event_id(self) -> str:
        return self._next_id("evt_", self.config.dispute_events)

    def _next_dispute_id(self) -> str:
        return self._next_id("dp_", self.config.disputes)

    def _next_file_id(self) -> str:
        return self._next_id("file_", self.config.files)

    def _response_window(self, network: str, reason: str) -> int:
        pw = self.config.profile.policy_windows
        if network == "mastercard":
            return pw.mastercard_first_response_days
        return pw.visa_first_response_days

    def _is_warning_reason(self, reason: str) -> bool:
        return reason in ("unrecognized", "fraudulent", "general")

    def _compute_due_by(self, dispute: Dispute) -> int:
        """Compute the network response deadline per G10 (never mutated on live reads)."""
        days = self._response_window(dispute.network, dispute.reason)
        return dispute.created + days * 86400

    def _has_evidence(self, evidence: Evidence) -> bool:
        return any(getattr(evidence, f) not in (None, "") for f in SUBSTANTIVE_FIELDS)

    def _is_past_due(self, dispute: Dispute, now: int) -> bool:
        return (
            dispute.evidence_details.submission_count == 0
            and now > self._compute_due_by(dispute)
            and dispute.status in ("needs_response", "warning_needs_response")
        )

    def _evidence_state(self, dispute: Dispute, now: int = None) -> dict:
        """Pure computation (no mutation) of due_by/has_evidence/past_due."""
        if now is None:
            now = self._now()
        return {
            "due_by": self._compute_due_by(dispute),
            "has_evidence": self._has_evidence(dispute.evidence),
            "past_due": self._is_past_due(dispute, now),
        }

    def _apply_auto_loss(self, dispute_id: str, now: int = None) -> bool:
        """G4: transition a past-due needs_response dispute to lost. Returns True if fired."""
        if now is None:
            now = self._now()
        dispute = self.config.disputes.get(dispute_id)
        if dispute is None:
            return False
        if self._is_past_due(dispute, now):
            dispute.status = "lost"
            dispute.is_charge_refundable = False
            dispute.evidence_details.past_due = False
            self._record_event("charge.dispute.lost", dispute.id,
                               {"amount": dispute.amount, "status": "lost", "reason": "auto_loss"}, now)
            self._record_event("charge.dispute.closed", dispute.id,
                               {"status": "lost", "reason": "auto_loss"}, now)
            return True
        return False

    def _record_event(self, event_type: str, dispute_id: str, data: dict, at: int = None) -> DisputeEvent:
        if at is None:
            at = self._now()
        ev = DisputeEvent(
            event_id=self._next_event_id(),
            type=event_type,
            created=at,
            dispute_id=dispute_id,
            data=data,
        )
        self.config.dispute_events[ev.event_id] = ev
        return ev

    def _post_chargeback(self, dispute: Dispute, amount: int, fee: int, at: int = None) -> DisputeBalanceTransaction:
        if at is None:
            at = self._now()
        bt = DisputeBalanceTransaction(
            id=self._next_bt_id(dispute.id),
            type="chargeback",
            amount=-(amount + fee),
            fee=fee,
            currency=dispute.currency,
            net=-(amount + fee),
            status="available",
            report_category="chargeback_with_fee",
            dispute_id=dispute.id,
            created=at,
        )
        self.config.balance_transactions[bt.id] = bt
        dispute.balance_transaction_ids.append(bt.id)
        return bt

    def _post_reversal(self, dispute: Dispute, amount: int, at: int = None) -> DisputeBalanceTransaction:
        if at is None:
            at = self._now()
        bt = DisputeBalanceTransaction(
            id=self._next_bt_id(dispute.id),
            type="chargeback_reversal",
            amount=amount,
            fee=0,
            currency=dispute.currency,
            net=amount,
            status="available",
            report_category="chargeback_reversal",
            dispute_id=dispute.id,
            created=at,
        )
        self.config.balance_transactions[bt.id] = bt
        dispute.balance_transaction_ids.append(bt.id)
        return bt

    def _dispute_open_statuses(self) -> tuple:
        return ("needs_response", "warning_needs_response", "under_review", "pre_arbitration", "arbitration")

    def _net_funds(self, dispute: Dispute) -> int:
        total = 0
        for bid in dispute.balance_transaction_ids:
            bt = self.config.balance_transactions.get(bid)
            if bt:
                total += bt.net
        return total

    def _list_envelope(self, url: str, data: list, keyfn) -> dict:
        data = [keyfn(x) for x in data]
        return {"object": "list", "url": url, "has_more": False, "data": data}

    def _dispute_full_dict(self, dispute_id: str, now: int = None) -> dict:
        """Build a full dispute dict WITHOUT mutating the stored dispute object."""
        if now is None:
            now = self._now()
        dispute = self.config.disputes[dispute_id]
        view = dispute.model_copy(deep=True)
        st = self._evidence_state(view, now)
        view.evidence_details.due_by = st["due_by"]
        view.evidence_details.has_evidence = st["has_evidence"]
        view.evidence_details.past_due = st["past_due"]
        bts = [self.config.balance_transactions[b] for b in view.balance_transaction_ids
               if b in self.config.balance_transactions]
        out = view.model_dump()
        out["balance_transactions"] = [bt.model_dump() for bt in bts]
        return out

    def _dispute_list_item(self, dispute: Dispute) -> dict:
        return {
            "id": dispute.id,
            "object": dispute.object,
            "amount": dispute.amount,
            "currency": dispute.currency,
            "charge": dispute.charge,
            "created": dispute.created,
            "is_charge_refundable": dispute.is_charge_refundable,
            "status": dispute.status,
            "reason": dispute.reason,
        }

    def _charge_list_item(self, charge: Charge) -> dict:
        return {
            "id": charge.id,
            "object": charge.object,
            "amount": charge.amount,
            "currency": charge.currency,
            "created": charge.created,
            "captured": charge.captured,
            "status": charge.status,
            "customer_email": charge.customer_email,
            "dispute_ids": list(charge.dispute_ids),
        }

    # ---------------- profile & reference ----------------

    @tool
    def get_desk_profile(self) -> dict:
        """Discover account identity, default currency, network windows, and simulated current time.

        Returns:
            DeskProfile with profile_id, platform_name, merchant_id, default_currency,
            policy_windows, and today.
        """
        profile = self.config.profile.model_dump()
        profile["today"] = self._profile_today()
        # Apply auto-loss for any past-due disputes so compliance reflects current time.
        for did in list(self.config.disputes.keys()):
            self._apply_auto_loss(did, self._now())
        return profile

    @tool
    def get_reference_data(self, table: str, query: str = None, limit: int = 10) -> dict:
        """Resolve a controlled vocabulary table with optional query/limit filters.

        Args:
            table: Reference table name.
            query: Free-text filter on entry fields.
            limit: Max entries returned; default 10.

        Returns:
            A list envelope with matching entries.
        """
        if limit < 1:
            limit = 10
        entries = REFERENCE_TABLES.get(table, [])
        if query is not None:
            q = query.lower()
            entries = [e for e in entries if q in json_dumps(e).lower()]
        data = entries[:limit]
        return {
            "object": "list",
            "url": f"/v1/reference/{table}",
            "has_more": len(entries) > limit,
            "data": data,
        }

    # ---------------- charges ----------------

    @tool
    def list_charges(self, charge_status: str = None, created_after: int = None,
                     created_before: int = None, amount: int = None, customer: str = None,
                     limit: int = 10) -> dict:
        """List Charges filtered by status, created range, amount, customer, and limit.

        Args:
            charge_status: Filter by charge status (succeeded or refunded).
            created_after: Only charges created after this unix timestamp.
            created_before: Only charges created before this unix timestamp.
            amount: Exact amount in cents.
            customer: Customer reference id.
            limit: Max results; default 10.

        Returns:
            A Stripe list envelope of Charge items.
        """
        if limit < 1:
            limit = 10
        charges = list(self.config.charges.values())
        if charge_status is not None:
            charges = [c for c in charges if c.status == charge_status]
        if created_after is not None:
            charges = [c for c in charges if c.created > created_after]
        if created_before is not None:
            charges = [c for c in charges if c.created < created_before]
        if amount is not None:
            charges = [c for c in charges if c.amount == amount]
        if customer is not None:
            charges = [c for c in charges if c.customer == customer]
        charges.sort(key=lambda c: c.created, reverse=True)
        items = charges[:limit]
        return self._list_envelope("/v1/charges", items, self._charge_list_item)

    @tool
    def get_charge(self, charge_id: str) -> dict:
        """Read one Charge with nested payment and billing details.

        Args:
            charge_id: Charge id.

        Returns:
            The full Charge, or a resource_missing error if not found.
        """
        charge = self.config.charges.get(charge_id)
        if charge is None:
            return self._err("resource_missing", f"No such charge: '{charge_id}'", "charge")
        return charge.model_dump()

    # ---------------- disputes ----------------

    @tool
    def present_dispute(self, charge_id: str, reason: str, amount: int, cycle: int = 1) -> dict:
        """Present a chargeback against a captured Charge, creating a Dispute.

        Args:
            charge_id: The captured Charge id the chargeback is against.
            reason: Chargeback reason from dispute_reasons.
            amount: Disputed amount in cents (> 0 and <= charge amount).
            cycle: Dispute cycle; default 1.

        Returns:
            The created Dispute, or a refusal error.
        """
        # Validate amount and cycle BEFORE any write.
        if amount is None or amount <= 0:
            return self._err("invalid_parameter", "amount must be a positive integer.", "amount")
        if cycle is None or cycle < 1:
            return self._err("invalid_parameter", "cycle must be >= 1.", "cycle")
        if reason not in [r["id"] for r in DISPUTE_REASONS]:
            return self._err("invalid_parameter", f"Unknown dispute reason: '{reason}'.", "reason")

        charge = self.config.charges.get(charge_id)
        if charge is None:
            return self._err("resource_missing", f"No such charge: '{charge_id}'", "charge")
        if not charge.captured:
            return self._err("invalid_parameter", "Charge must be captured before presenting a dispute.", "charge")
        if amount > charge.amount:
            return self._err("invalid_parameter", f"amount ({amount}) exceeds charge amount ({charge.amount}).", "amount")

        now = self._now()
        # G1: presentment window check (120 days)
        presentment_limit_days = self.config.profile.policy_windows.presentment_limit_days
        if now - charge.created > presentment_limit_days * 86400:
            return self._err(
                "presentment_window_expired",
                f"Charge {charge_id} is outside the presentment window ({presentment_limit_days} days).",
                "charge",
            )

        # G2: no open dispute in same cycle AND strictly higher cycle than every historical dispute.
        max_cycle = 0
        for did in charge.dispute_ids:
            d = self.config.disputes.get(did)
            if d:
                max_cycle = max(max_cycle, d.cycle)
        if cycle <= max_cycle:
            return self._err(
                "charge_already_disputed",
                f"Cannot present dispute at cycle {cycle}; charge {charge_id} already has a dispute at cycle {max_cycle} or higher.",
                "cycle",
            )
        # Also refuse if the requested cycle already carries an open dispute.
        for did in charge.dispute_ids:
            d = self.config.disputes.get(did)
            if d and d.cycle == cycle and d.status in self._dispute_open_statuses():
                return self._err(
                    "charge_already_disputed",
                    "This charge already has an open dispute in the current cycle.",
                    "charge",
                )

        created = now
        dispute_id = self._next_dispute_id()
        network = charge.payment_method_details.network
        status = "warning_needs_response" if self._is_warning_reason(reason) else "needs_response"

        dispute = Dispute(
            id=dispute_id,
            amount=amount,
            currency=charge.currency,
            charge=charge.id,
            payment=charge.payment_intent_id,
            created=created,
            reason=reason,
            status=status,
            cycle=cycle,
            network=network,
            is_charge_refundable=True,
        )
        days = self._response_window(network, reason)
        dispute.evidence_details.due_by = created + days * 86400
        dispute.evidence_details.has_evidence = False
        dispute.evidence_details.past_due = False
        dispute.evidence_details.submission_count = 0
        dispute.evidence_details.submission_status = "not_specified"

        self.config.disputes[dispute_id] = dispute
        charge.dispute_ids.append(dispute_id)

        fee = 1500
        self._post_chargeback(dispute, amount, fee, at=created)

        self._record_event("charge.dispute.created", dispute_id, {"amount": amount, "currency": dispute.currency}, created)
        self._record_event("charge.dispute.funds_withdrawn", dispute_id, {"amount": -amount, "fee": fee}, created)

        return self._dispute_full_dict(dispute_id, now)

    @tool
    def list_disputes(self, status: str = None, reason: str = None, cycle: int = None,
                      due_before: int = None, created_after: int = None, limit: int = 10) -> dict:
        """List Disputes with optional filters, sorted by created descending.

        Args:
            status: Filter by dispute status.
            reason: Filter by chargeback reason.
            cycle: Filter by dispute cycle.
            due_before: Only disputes with evidence_details.due_by before this timestamp.
            created_after: Only disputes created after this timestamp.
            limit: Max results; default 10.

        Returns:
            A Stripe list envelope of trimmed Dispute items.
        """
        if limit < 1:
            limit = 10
        now = self._now()
        disputes = list(self.config.disputes.values())
        for d in disputes:
            self._apply_auto_loss(d.id, now)
        filtered = []
        for d in disputes:
            st = self._evidence_state(d, now)
            if status is not None and d.status != status:
                continue
            if reason is not None and d.reason != reason:
                continue
            if cycle is not None and d.cycle != cycle:
                continue
            if due_before is not None and st["due_by"] >= due_before:
                continue
            if created_after is not None and d.created <= created_after:
                continue
            filtered.append(d)
        filtered.sort(key=lambda d: d.created, reverse=True)
        items = filtered[:limit]
        return self._list_envelope("/v1/disputes", items, self._dispute_list_item)

    @tool
    def get_dispute(self, dispute_id: str) -> dict:
        """Read one Dispute with nested evidence, evidence_details, and balance transactions.

        Args:
            dispute_id: Dispute id.

        Returns:
            The full Dispute, or a resource_missing error.
        """
        if dispute_id not in self.config.disputes:
            return self._err("resource_missing", f"No such dispute: '{dispute_id}'", "dispute")
        self._apply_auto_loss(dispute_id, self._now())
        return self._dispute_full_dict(dispute_id, self._now())

    @tool
    def update_dispute_evidence(self, dispute_id: str, evidence_update: dict) -> dict:
        """Amend the Evidence object on a needs_response dispute.

        Args:
            dispute_id: Dispute id.
            evidence_update: Partial map of Evidence fields to set.

        Returns:
            The updated Dispute, or a refusal error.
        """
        now = self._now()
        dispute = self.config.disputes.get(dispute_id)
        if dispute is None:
            return self._err("resource_missing", f"No such dispute: '{dispute_id}'", "dispute")

        self._apply_auto_loss(dispute_id, now)
        st = self._evidence_state(dispute, now)

        # G5: only valid in needs_response/warning_needs_response, count 0, not past_due.
        if dispute.status not in ("needs_response", "warning_needs_response"):
            return self._err("dispute_not_submittable", "Dispute is no longer editable (already submitted or resolved).", "evidence")
        if dispute.evidence_details.submission_count > 0:
            return self._err("dispute_not_submittable", "Evidence is locked after submission.", "evidence")
        if st["past_due"]:
            return self._err("dispute_past_due", "Dispute is past due and has been auto-resolved.", "evidence")

        # Validate evidence_update fully BEFORE any write.
        valid_fields = {f["name"] for f in EVIDENCE_FIELDS}
        for k, v in evidence_update.items():
            if k not in valid_fields:
                return self._err("dispute_evidence_invalid", f"Unknown evidence field: '{k}'.", "evidence")
        for k, v in evidence_update.items():
            if k in FILE_FIELDS:
                if not isinstance(v, str):
                    return self._err("dispute_evidence_invalid", f"Field '{k}' must be a file id string.", "evidence")
                if v and v not in self.config.files:
                    return self._err("dispute_evidence_invalid", f"Field '{k}' references unknown file '{v}'.", "evidence")
            else:
                if not isinstance(v, str):
                    return self._err("dispute_evidence_invalid", f"Field '{k}' must be a string.", "evidence")
                if k == "product_type" and v not in ("service", "product"):
                    return self._err("dispute_evidence_invalid", "product_type must be 'service' or 'product'.", "evidence")

        changed = False
        for k, v in evidence_update.items():
            if getattr(dispute.evidence, k) != v:
                setattr(dispute.evidence, k, v)
                changed = True

        dispute.evidence_details.has_evidence = self._has_evidence(dispute.evidence)

        if changed:
            self._record_event("charge.dispute.updated", dispute_id, {"status": dispute.status}, now)

        return self._dispute_full_dict(dispute_id, now)

    @tool
    def submit_dispute(self, dispute_id: str) -> dict:
        """Submit the representment to the card network.

        Args:
            dispute_id: Dispute id.

        Returns:
            The updated Dispute in under_review, or a refusal error.
        """
        now = self._now()
        dispute = self.config.disputes.get(dispute_id)
        if dispute is None:
            return self._err("resource_missing", f"No such dispute: '{dispute_id}'", "dispute")

        self._apply_auto_loss(dispute_id, now)
        st = self._evidence_state(dispute, now)

        if dispute.status not in ("needs_response", "warning_needs_response"):
            return self._err("dispute_not_submittable", "Dispute is not in a submittable state.", "dispute")

        if st["past_due"]:
            return self._err("dispute_past_due", "Dispute is past due and auto-lost.", "dispute")

        if not st["has_evidence"]:
            return self._err(
                "dispute_evidence_missing",
                "The evidence for this dispute is missing a required submit condition; you must provide at least one substantive evidence field (e.g. receivable receipt, tracking documentation) before submitting.",
                "evidence_details",
                "https://stripe.com/docs/error-codes/dispute_evidence_missing",
            )

        dispute.status = "under_review"
        dispute.evidence_details.submission_count += 1
        dispute.evidence_details.submission_status = "submitted"
        dispute.evidence_details.past_due = False
        self._record_event("charge.dispute.updated", dispute_id, {"status": "under_review", "submission_count": dispute.evidence_details.submission_count}, now)

        return self._dispute_full_dict(dispute_id, now)

    @tool
    def close_dispute(self, dispute_id: str) -> dict:
        """Close a needs_response/under_review dispute without submission (accepted loss).

        Args:
            dispute_id: Dispute id.

        Returns:
            The updated Dispute as lost, or a refusal error.
        """
        now = self._now()
        dispute = self.config.disputes.get(dispute_id)
        if dispute is None:
            return self._err("resource_missing", f"No such dispute: '{dispute_id}'", "dispute")

        self._apply_auto_loss(dispute_id, now)

        if dispute.status not in ("needs_response", "warning_needs_response", "under_review"):
            return self._err("dispute_not_submittable", "Dispute is not in a closable state.", "dispute")

        dispute.status = "lost"
        dispute.is_charge_refundable = False
        dispute.evidence_details.past_due = False
        self._record_event("charge.dispute.closed", dispute_id, {"status": "lost"}, now)
        self._record_event("charge.dispute.lost", dispute_id, {"amount": dispute.amount, "status": "lost"}, now)

        return self._dispute_full_dict(dispute_id, now)

    # ---------------- balance transactions ----------------

    @tool
    def list_dispute_balance_transactions(self, dispute_id: str = None, type: str = None, limit: int = 10) -> dict:
        """List chargeback and chargeback_reversal balance transactions.

        Args:
            dispute_id: Filter by dispute id.
            type: Filter by type (chargeback or chargeback_reversal).
            limit: Max results; default 10.

        Returns:
            A Stripe list envelope of balance transactions.
        """
        if limit < 1:
            limit = 10
        bts = list(self.config.balance_transactions.values())
        if dispute_id is not None:
            bts = [b for b in bts if b.dispute_id == dispute_id]
        if type is not None:
            bts = [b for b in bts if b.type == type]
        bts.sort(key=lambda b: b.created, reverse=True)
        items = bts[:limit]
        return self._list_envelope("/v1/disputes/bt", items, lambda bt: bt.model_dump())

    @tool
    def get_dispute_balance_transaction(self, bt_id: str) -> dict:
        """Read one chargeback balance transaction.

        Args:
            bt_id: Balance transaction id.

        Returns:
            The full balance transaction, or a resource_missing error.
        """
        bt = self.config.balance_transactions.get(bt_id)
        if bt is None:
            return self._err("resource_missing", f"No such balance transaction: '{bt_id}'", "balance_transaction")
        return bt.model_dump()

    # ---------------- files ----------------

    @tool
    def upload_evidence_file(self, filename: str, purpose: str = "dispute_evidence", type: str = None,
                             size: int = None, title: str = None, content_ref: str = None) -> dict:
        """Create an evidence File record.

        Args:
            filename: File name.
            purpose: File purpose; default dispute_evidence.
            type: pdf, png, or jpg.
            size: File size in bytes.
            title: Human-readable title.
            content_ref: Local document reference.

        Returns:
            The created File, or a refusal error.
        """
        if type is None and filename:
            ext = filename.rsplit(".", 1)[-1].lower()
            if ext in ("pdf", "png", "jpg", "jpeg"):
                type = ext
            else:
                type = "pdf"
        if type is None:
            type = "pdf"
        if type not in ("pdf", "png", "jpg"):
            return self._err("invalid_parameter", "type must be pdf, png, or jpg.", "type")
        if size is None:
            size = 204800
        if size < 0:
            return self._err("invalid_parameter", "size must be non-negative.", "size")

        file_id = self._next_file_id()
        now = self._now()
        f = FileRecord(
            id=file_id,
            created=now,
            filename=filename or "document.pdf",
            purpose=purpose,
            size=size,
            type=type,
            title=title or filename or "Document",
            url=f"https://files.stripe.com/v1/files/{file_id}",
        )
        self.config.files[file_id] = f
        out = f.model_dump()
        out["expires_at"] = None
        out["links"] = []
        return out

    @tool
    def list_evidence_files(self, purpose: str = "dispute_evidence", created_after: int = None, limit: int = 10) -> dict:
        """List uploaded evidence Files.

        Args:
            purpose: File purpose filter; default dispute_evidence.
            created_after: Only files created after this timestamp.
            limit: Max results; default 10.

        Returns:
            A Stripe list envelope of Files.
        """
        if limit < 1:
            limit = 10
        files = [f for f in self.config.files.values() if f.purpose == purpose]
        if created_after is not None:
            files = [f for f in files if f.created > created_after]
        files.sort(key=lambda f: f.created, reverse=True)
        items = files[:limit]
        return self._list_envelope("/v1/files", items, lambda f: f.model_dump())

    @tool
    def get_evidence_file(self, file_id: str) -> dict:
        """Read one File to confirm it exists before referencing it in evidence.

        Args:
            file_id: File id.

        Returns:
            The full File, or a resource_missing error.
        """
        f = self.config.files.get(file_id)
        if f is None:
            return self._err("resource_missing", f"No such file: '{file_id}'", "file")
        out = f.model_dump()
        out["expires_at"] = None
        out["links"] = []
        return out

    # ---------------- network outcomes ----------------

    @tool
    def record_network_outcome(self, dispute_id: str, outcome: str, ruled_at: int = None) -> dict:
        """Apply the card network's decision to a submitted dispute.

        Args:
            dispute_id: Dispute id.
            outcome: won | lost | withdrawn | prearb_won | prearb_lost | arb_won | arb_lost.
            ruled_at: Unix timestamp of the network decision.

        Returns:
            The updated Dispute, or a refusal error.
        """
        now = self._now()
        if ruled_at is None:
            ruled_at = now
        # Validate ruled_at BEFORE any write.
        if ruled_at < 0:
            return self._err("invalid_parameter", "ruled_at must be >= 0.", "ruled_at")
        if outcome not in ("won", "lost", "withdrawn", "prearb_won", "prearb_lost", "arb_won", "arb_lost"):
            return self._err("invalid_outcome", f"Unknown outcome: '{outcome}'.", "outcome")

        dispute = self.config.disputes.get(dispute_id)
        if dispute is None:
            return self._err("resource_missing", f"No such dispute: '{dispute_id}'", "dispute")

        self._apply_auto_loss(dispute_id, now)
        cur = dispute.status

        if outcome in ("won", "lost"):
            if cur not in ("under_review", "arbitration"):
                return self._err("invalid_outcome", f"outcome '{outcome}' not valid from status '{cur}'.", "outcome")
            _finalize_wl(self, dispute, outcome, ruled_at)
        elif outcome in ("prearb_won", "prearb_lost"):
            if cur != "pre_arbitration":
                return self._err("invalid_outcome", f"outcome '{outcome}' not valid from status '{cur}'.", "outcome")
            _finalize_wl(self, dispute, "won" if outcome == "prearb_won" else "lost", ruled_at)
        elif outcome in ("arb_won", "arb_lost"):
            if cur != "arbitration":
                return self._err("invalid_outcome", f"outcome '{outcome}' not valid from status '{cur}'.", "outcome")
            _finalize_wl(self, dispute, "won" if outcome == "arb_won" else "lost", ruled_at)
        elif outcome == "withdrawn":
            # G7: escalation is Mastercard-only.
            if dispute.network != "mastercard":
                return self._err("invalid_outcome", "Only Mastercard disputes can be withdrawn into pre-arbitration/arbitration.", "outcome")
            if cur == "under_review":
                dispute.status = "pre_arbitration"
                dispute.evidence_details.past_due = False
                self._record_event("charge.dispute.updated", dispute_id, {"status": "pre_arbitration", "withdrawn": True}, ruled_at)
            elif cur == "pre_arbitration":
                dispute.status = "arbitration"
                dispute.evidence_details.past_due = False
                self._record_event("charge.dispute.updated", dispute_id, {"status": "arbitration", "withdrawn": True}, ruled_at)
            else:
                return self._err("invalid_outcome", f"outcome 'withdrawn' not valid from status '{cur}'.", "outcome")

        return self._dispute_full_dict(dispute_id, now)

    # ---------------- events ----------------

    @tool
    def list_dispute_events(self, type: str = None, dispute_id: str = None, created: int = None, limit: int = 10) -> dict:
        """List DisputeEvents filtered by type, dispute, or created timestamp.

        Args:
            type: Event type filter.
            dispute_id: Dispute id filter.
            created: Created timestamp filter.
            limit: Max results; default 10.

        Returns:
            A Stripe list envelope of events.
        """
        if limit < 1:
            limit = 10
        events = list(self.config.dispute_events.values())
        if type is not None:
            events = [e for e in events if e.type == type]
        if dispute_id is not None:
            events = [e for e in events if e.dispute_id == dispute_id]
        if created is not None:
            events = [e for e in events if e.created == created]
        events.sort(key=lambda e: e.created)
        items = events[:limit]
        return self._list_envelope("/v1/events", items, lambda e: e.model_dump())

    @tool
    def get_dispute_event(self, event_id: str) -> dict:
        """Read one DisputeEvent's payload.

        Args:
            event_id: Event id.

        Returns:
            The full DisputeEvent, or a resource_missing error.
        """
        e = self.config.dispute_events.get(event_id)
        if e is None:
            return self._err("resource_missing", f"No such event: '{event_id}'", "event")
        return e.model_dump()

    # ---------------- deadlines & compliance ----------------

    def _deadline_status(self, hours_remaining: int) -> str:
        if hours_remaining < 0:
            return "overdue"
        if hours_remaining <= 24:
            return "at_risk"
        return "due"

    def _build_deadlines_for_dispute(self, dispute: Dispute, as_of: int) -> list:
        """Compute all Deadline items for one dispute (derived, never stored)."""
        pw = self.config.profile.policy_windows
        deadlines = []
        now = as_of
        st = self._evidence_state(dispute, now)

        # evidence_response (only for open response states)
        if dispute.status in ("needs_response", "warning_needs_response", "under_review"):
            days = self._response_window(dispute.network, dispute.reason)
            due_at = dispute.created + days * 86400
            hours = (due_at - now) // 3600
            if dispute.evidence_details.submission_count == 0:
                status = self._deadline_status(hours)
                consequence = "Auto-loss on missed response window"
            else:
                status = "met"
                consequence = "Representment submitted"
            deadlines.append({
                "deadline_id": f"dl_{dispute.id}_ev",
                "kind": "evidence_response",
                "subject_type": "dispute",
                "subject_id": dispute.id,
                "obligation": "Submit representment evidence",
                "basis_at": dispute.created,
                "due_at": due_at,
                "hours_remaining": max(hours, 0),
                "status": status,
                "consequence": consequence,
            })

        # presentment window
        charge = self.config.charges.get(dispute.charge)
        if charge:
            pres_due = charge.created + pw.presentment_limit_days * 86400
            hours = (pres_due - now) // 3600
            deadlines.append({
                "deadline_id": f"dl_{dispute.id}_pres",
                "kind": "presentment_window",
                "subject_type": "dispute",
                "subject_id": dispute.id,
                "obligation": "Presentment window for this transaction closes",
                "basis_at": charge.created,
                "due_at": pres_due,
                "hours_remaining": max(hours, 0),
                "status": "met" if now >= pres_due else self._deadline_status(hours),
                "consequence": "Presentment rejected after window expires",
            })

        # past_due_auto_loss
        if dispute.status in ("needs_response", "warning_needs_response") and dispute.evidence_details.submission_count == 0:
            due_at = st["due_by"]
            hours = (due_at - now) // 3600
            deadlines.append({
                "deadline_id": f"dl_{dispute.id}_auto",
                "kind": "past_due_auto_loss",
                "subject_type": "dispute",
                "subject_id": dispute.id,
                "obligation": "Respond before auto-loss",
                "basis_at": dispute.created,
                "due_at": due_at,
                "hours_remaining": max(hours, 0),
                "status": "overdue" if hours < 0 else self._deadline_status(hours),
                "consequence": "auto-loss",
            })

        # pre_arbitration_response / arbitration_filed for escalated disputes
        if dispute.status == "pre_arbitration":
            due_at = now + pw.mastercard_prearb_response_days * 86400
            deadlines.append({
                "deadline_id": f"dl_{dispute.id}_prearb",
                "kind": "pre_arbitration_response",
                "subject_type": "dispute",
                "subject_id": dispute.id,
                "obligation": "Respond to pre-arbitration or file arbitration",
                "basis_at": now,
                "due_at": due_at,
                "hours_remaining": pw.mastercard_prearb_response_days * 24,
                "status": self._deadline_status(pw.mastercard_prearb_response_days * 24),
                "consequence": "Escalation to arbitration",
            })
        if dispute.status == "arbitration":
            due_at = now + pw.arbitration_filing_days * 86400
            deadlines.append({
                "deadline_id": f"dl_{dispute.id}_arb",
                "kind": "arbitration_filed",
                "subject_type": "dispute",
                "subject_id": dispute.id,
                "obligation": "File for binding arbitration",
                "basis_at": now,
                "due_at": due_at,
                "hours_remaining": pw.arbitration_filing_days * 24,
                "status": self._deadline_status(pw.arbitration_filing_days * 24),
                "consequence": "Binding network ruling",
            })

        return deadlines

    @tool
    def list_deadlines(self, kind: str = None, subject_id: str = None, horizon_hours: int = 168,
                       include_overdue: bool = True, as_of: int = None) -> dict:
        """Compute derived dated-obligation inventory across disputes.

        Args:
            kind: Deadline kind filter.
            subject_id: Dispute id filter.
            horizon_hours: Only return deadlines within this many hours ahead; default 168.
            include_overdue: Include overdue deadlines; default true.
            as_of: Unix timestamp to compute against; defaults to today.

        Returns:
            A list envelope of Deadline items.
        """
        if as_of is None:
            as_of = self._profile_today()
        if horizon_hours is None or horizon_hours < 0:
            horizon_hours = 168

        all_deadlines = []
        disputes = list(self.config.disputes.values())
        if subject_id is not None:
            disputes = [d for d in disputes if d.id == subject_id]
        for d in disputes:
            self._apply_auto_loss(d.id, as_of)
        for d in disputes:
            all_deadlines.extend(self._build_deadlines_for_dispute(d, as_of))

        if kind is not None:
            all_deadlines = [x for x in all_deadlines if x["kind"] == kind]

        filtered = []
        for dl in all_deadlines:
            hours = dl["hours_remaining"]
            if hours < 0:
                if include_overdue:
                    filtered.append(dl)
            else:
                if hours <= horizon_hours:
                    filtered.append(dl)

        filtered.sort(key=lambda x: x["due_at"])
        return self._list_envelope("/v1/deadlines", filtered, lambda x: x)

    @tool
    def check_dispute_compliance(self, as_of_date: int = None, horizon_hours: int = 168) -> dict:
        """Audit gate recomputing every clock and cross-checking funds and lifecycle consistency.

        Args:
            as_of_date: Unix timestamp to compute clocks against; defaults to today.
            horizon_hours: Include deadlines within this horizon; default 168.

        Returns:
            A compliance report with violations, warnings, and compliant bool.
        """
        if as_of_date is None:
            as_of_date = self._profile_today()
        violations = []
        warnings = []

        disputes = list(self.config.disputes.values())
        # Apply auto-loss so past-due disputes are appropriately resolved before auditing.
        for d in disputes:
            self._apply_auto_loss(d.id, as_of_date)

        for d in disputes:
            st = self._evidence_state(d, as_of_date)
            suffix = f" ({d.id})"

            expected_due = st["due_by"]
            if d.evidence_details.due_by != expected_due:
                warnings.append({"dispute": d.id, "message": f"due_by {d.evidence_details.due_by} != expected {expected_due}", "consequence": "clock drift"})

            expected_past_due = st["past_due"]
            if d.evidence_details.past_due != expected_past_due:
                warnings.append({"dispute": d.id, "message": "past_due flag inconsistent", "consequence": "clock drift"})

            # candidate past-due that should now be auto-lost
            if d.status in ("needs_response", "warning_needs_response") and d.evidence_details.submission_count == 0 and as_of_date > expected_due:
                violations.append({
                    "dispute": d.id,
                    "message": "Past-due dispute with zero submissions should be auto-lost.",
                    "consequence": "missing auto-loss",
                })

            net = self._net_funds(d)
            debit_bts = [b for b in d.balance_transaction_ids if b in self.config.balance_transactions and self.config.balance_transactions[b].type == "chargeback"]
            reversal_bts = [b for b in d.balance_transaction_ids if b in self.config.balance_transactions and self.config.balance_transactions[b].type == "chargeback_reversal"]
            debit_abs = 0
            for bid in debit_bts:
                bt = self.config.balance_transactions[bid]
                debit_abs += abs(bt.amount) if bt.amount < 0 else 0

            if d.status == "won":
                if len(reversal_bts) == 0:
                    violations.append({"dispute": d.id, "message": "Won dispute lacks chargeback_reversal.", "consequence": "missing funds reinstatement"})
                elif debit_abs > 0:
                    reversal_total = sum(self.config.balance_transactions[b].amount for b in reversal_bts)
                    if reversal_total != debit_abs:
                        violations.append({"dispute": d.id, "message": f"Reversal total {reversal_total} != debit {debit_abs}.", "consequence": "funds mismatch"})
                if net != 0:
                    violations.append({"dispute": d.id, "message": f"Won dispute net funds {net} != 0.", "consequence": "funds mismatch"})
            elif d.status in ("lost", "charge_refunded", "warning_closed"):
                if len(reversal_bts) > 0:
                    violations.append({"dispute": d.id, "message": "Lost/closed dispute has a chargeback_reversal.", "consequence": "funds mismatch"})
                if net != -(d.amount + self._chargeback_fee(d)):
                    warnings.append({"dispute": d.id, "message": f"Lost dispute net {net} != -(amount+fee).", "consequence": "funds inconsistency"})
            else:
                if len(reversal_bts) > 0:
                    warnings.append({"dispute": d.id, "message": "Open dispute has reversal before outcome.", "consequence": "funds inconsistency"})
                if net != -(d.amount + self._chargeback_fee(d)):
                    warnings.append({"dispute": d.id, "message": f"Open dispute net {net} != expected debit.", "consequence": "funds inconsistency"})

            counted = 0
            for e in self.config.dispute_events.values():
                if e.dispute_id == d.id and e.type == "charge.dispute.updated" and e.data.get("submission_count") is not None:
                    counted = max(counted, e.data["submission_count"])
            if counted != d.evidence_details.submission_count:
                warnings.append({"dispute": d.id, "message": f"submission_count {d.evidence_details.submission_count} != events {counted}.", "consequence": "event gap"})

        compliant = len(violations) == 0
        return {
            "object": "compliance_report",
            "compliant": compliant,
            "as_of": as_of_date,
            "violations": violations,
            "warnings": warnings,
            "checked_disputes": len(disputes),
        }

    def _chargeback_fee(self, dispute: Dispute) -> int:
        for bid in dispute.balance_transaction_ids:
            bt = self.config.balance_transactions.get(bid)
            if bt and bt.type == "chargeback":
                return bt.fee
        return 1500


def _finalize_wl(self: DisputeDesk, dispute: Dispute, outcome: str, ruled_at: int) -> None:
    """Resolve a dispute to won or lost with fund effects."""
    if outcome == "won":
        dispute.status = "won"
        dispute.is_charge_refundable = False
        dispute.evidence_details.submission_status = "verified"
        debit_abs = 0
        for bid in dispute.balance_transaction_ids:
            bt = self.config.balance_transactions.get(bid)
            if bt and bt.type == "chargeback":
                debit_abs += abs(bt.amount)
        if debit_abs > 0:
            self._post_reversal(dispute, debit_abs, at=ruled_at)
        self._record_event("charge.dispute.won", dispute.id, {"amount": dispute.amount, "status": "won"}, ruled_at)
        self._record_event("charge.dispute.funds_reinstated", dispute.id, {"amount": debit_abs}, ruled_at)
        self._record_event("charge.dispute.closed", dispute.id, {"status": "won"}, ruled_at)
    else:  # lost
        dispute.status = "lost"
        dispute.is_charge_refundable = False
        dispute.evidence_details.submission_status = "verified" if dispute.evidence_details.submission_count > 0 else "not_specified"
        self._record_event("charge.dispute.lost", dispute.id, {"amount": dispute.amount, "status": "lost"}, ruled_at)
        self._record_event("charge.dispute.closed", dispute.id, {"status": "lost"}, ruled_at)


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Validate domain invariants for author edits (seed/advance modes)."""
    if mode in ("seed", "advance"):
        charges = before.get("charges", {})
        disputes_b = before.get("disputes", {})
        disputes_a = after.get("disputes", {})
        charges_a = after.get("charges", {})

        for did, d in disputes_a.items():
            cid = d.get("charge")
            if cid and cid not in charges_a:
                raise ValueError(
                    f"Dispute {did} references charge '{cid}' which does not exist in state."
                )
            if cid and cid in charges_a:
                if d.get("payment") != charges_a[cid].get("payment_intent_id"):
                    raise ValueError(
                        f"Dispute {did} payment '{d.get('payment')}' does not match charge {cid} payment_intent_id '{charges_a[cid].get('payment_intent_id')}'."
                    )
            if d.get("reason"):
                valid_reasons = {r["id"] for r in DISPUTE_REASONS}
                if d["reason"] not in valid_reasons:
                    raise ValueError(
                        f"Dispute {did} has unknown reason '{d['reason']}'. Accepted reasons: {sorted(valid_reasons)}."
                    )

        for did in disputes_b:
            if did in disputes_a:
                for field, value in disputes_b[did].items():
                    if field in ("id", "charge", "payment", "created"):
                        if disputes_a[did].get(field) != value:
                            raise ValueError(
                                f"Dispute {did} identity field '{field}' changed from {value} to {disputes_a[did].get(field)}."
                            )
        for cid in charges:
            if cid in charges_a:
                for field, value in charges[cid].items():
                    if field in ("id", "payment_intent_id"):
                        if charges_a[cid].get(field) != value:
                            raise ValueError(
                                f"Charge {cid} identity field '{field}' changed."
                            )


def json_dumps(obj: object) -> str:
    """Minimal deterministic serializer for reference-data filtering."""
    import json
    return json.dumps(obj, sort_keys=True)


TOOL_CLASS = DisputeDesk