from datetime import date, timedelta
from typing import Dict, List, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

# =========================== Database Schema ===========================

class MSBProfile(BaseModel):
    """Singleton seed holding MSB identity, thresholds, filing windows, and retention."""
    msb_id: str = Field(..., description="Unique identifier for the MSB.")
    msb_name: str = Field(default="GLOBALWIRE REMITTANCE CO", description="Legal name of the MSB.")
    finCen_msb_registration_number: str = Field(default="31000012345678", description="FinCEN MSB registration number.")
    primary_state_license_id: str = Field(default="MT-2241-CA", description="Primary state money transmitter license.")
    record_retention_years: int = Field(default=5, ge=1, description="Retention period in years.")
    ctr_filing_days: int = Field(default=15, ge=1, description="Filing window in days for a CTR.")
    sar_detection_days: int = Field(default=30, ge=1, description="Filing window in days from detection for a SAR.")
    sar_no_suspect_extension_days: int = Field(default=30, ge=1, description="Extra days granted when no suspect is identified.")
    sar_ongoing_extension_days: int = Field(default=30, ge=1, description="Extra days granted for ongoing criminal activity.")
    monetary_instrument_log_min_usd: int = Field(default=3000, ge=0, description="Lower threshold for logging a monetary instrument purchase.")
    monetary_instrument_log_max_usd: int = Field(default=10000, ge=0, description="Upper threshold for logging a monetary instrument purchase.")
    ctr_threshold_usd: int = Field(default=10000, ge=0, description="Aggregation threshold requiring a CTR.")
    travel_rule_threshold_usd: int = Field(default=3000, ge=0, description="Threshold above which a transmittal requires travel-rule retention.")
    ofac_screen_required: bool = Field(default=True, description="Whether OFAC screening is mandatory.")
    holiday_calendar: Dict[str, List[str]] = Field(
        default={"holidays": ["2030-07-04", "2030-12-25"]},
        description="Holiday calendar used for business-date derivations.",
    )


class Customer(BaseModel):
    """The transacting counterparty onboarded with CIP and CDD."""
    customer_id: str = Field(..., description="Unique customer identifier.")
    customer_type: str = Field(..., description="individual | legal_entity.")
    legal_name: str = Field(..., description="Legal name on record.")
    dba_name: Optional[str] = Field(default=None, description="Doing-business-as name, if any.")
    id_document_type: str = Field(..., description="CIP ID document type.")
    id_number_masked: str = Field(..., description="Masked ID document number.")
    id_expiry: str = Field(..., description="ID document expiry date.")
    address_country: str = Field(..., description="ISO country code of the address.")
    tin_masked: str = Field(..., description="Masked tax identification number.")
    cip_status: str = Field(default="not_verified", description="not_verified | verified.")
    cip_verified_at: Optional[str] = Field(default=None, description="Date CIP verification was recorded.")
    beneficial_ownership_captured: bool = Field(default=False, description="Whether legal-entity beneficial ownership is captured.")
    ofac_status: str = Field(default="pending", description="pending | cleared | blocked.")
    ofac_cleared_at: Optional[str] = Field(default=None, description="Date the customer last cleared OFAC.")
    status: str = Field(default="active", description="active | blocked | closed.")


class CashTransaction(BaseModel):
    """One cash movement (cash in/out or purchase of a monetary instrument)."""
    cash_txn_id: str = Field(..., description="Unique cash transaction identifier.")
    customer_id: str = Field(..., description="Customer who conducted the transaction.")
    txn_type: str = Field(..., description="cash_in | cash_out | cash_purchase_monetary_instrument | foreign_exchange.")
    amount_usd: float = Field(..., ge=0, description="Transaction amount in USD equivalent.")
    currency: str = Field(..., description="ISO currency code of the transaction.")
    effective_date: str = Field(..., description="Business date of the transaction.")
    method: str = Field(..., description="Method of cash movement.")
    monetary_instrument_log_required: bool = Field(default=False, description="True for cash MI purchases between $3,000 and $10,000.")
    travel_rule_required: bool = Field(default=False, description="True for transmittals >= $3,000.")
    ctr_eligible: bool = Field(default=False, description="True when aggregatable toward CTR threshold.")
    status: str = Field(default="recorded", description="recorded | aggregated | reported.")
    ctr_id: Optional[str] = Field(default=None, description="CTR that reported this transaction.")
    ofac_frozen: bool = Field(default=False, description="True when frozen pending OFAC adjudication.")


class DailyAggregate(BaseModel):
    """Computed same-day same-customer cash aggregation across currencies."""
    aggregate_id: str = Field(..., description="Unique aggregate identifier.")
    customer_id: str = Field(..., description="Customer aggregated.")
    aggregate_date: str = Field(..., description="Business date of the aggregation.")
    aggregate_amount_usd: float = Field(..., ge=0, description="Sum of same-day same-customer cash in USD.")
    transaction_ids: List[str] = Field(default=[], description="Cash transaction IDs included in the aggregate.")
    result: str = Field(..., description="below_threshold | ctr_required.")
    ctr_id: Optional[str] = Field(default=None, description="CTR created from this aggregate.")
    computed_at: str = Field(..., description="Date the aggregation was computed.")


class CTRCustomer(BaseModel):
    """Nested customer record inside a CTR."""
    name: str = Field(..., description="Customer name.")
    tin_masked: str = Field(..., description="Masked TIN.")
    id_type: str = Field(..., description="ID document type.")
    address: Optional[str] = Field(default=None, description="Customer address.")


class CurrencyTransactionReport(BaseModel):
    """FinCEN Form 112 filed when same-day cash activity exceeds $10,000."""
    ctr_id: str = Field(..., description="Unique CTR identifier.")
    form_type: str = Field(default="FinCEN FORM 112", description="Always 'FinCEN FORM 112'.")
    customers: List[CTRCustomer] = Field(default=[], description="Nested customer list.")
    transaction_date: str = Field(..., description="Date the reportable transaction occurred.")
    aggregate_amount_usd: float = Field(..., ge=0, description="Aggregate amount reported in USD.")
    multiple_transactions: bool = Field(default=False, description="True when the CTR aggregates multiple transactions.")
    currency: str = Field(default="USD", description="Currency of the reported transaction.")
    transaction_type: str = Field(..., description="From ctr_transaction_types.")
    status: str = Field(default="draft", description="draft | filed.")
    due_date: str = Field(..., description="transaction_date + 15 calendar days.")
    filed_at: Optional[str] = Field(default=None, description="Date the CTR was filed.")
    bsa_id: Optional[str] = Field(default=None, description="FinCEN BSA confirmation ID.")
    filer_name: str = Field(..., description="MSB legal name.")
    filer_id: str = Field(..., description="FinCEN MSB registration number.")
    retained_until: Optional[str] = Field(default=None, description="filed_at + 5 years retention.")


class MonetaryInstrumentLog(BaseModel):
    """Retained record of cash sales of monetary instruments $3,000-$10,000."""
    mil_id: str = Field(..., description="Unique monetary instrument log identifier.")
    customer_id: str = Field(..., description="Purchasing customer.")
    instrument_type: str = Field(..., description="From mil_instrument_types.")
    instrument_serial_masked: str = Field(..., description="Masked serial number.")
    amount_usd: float = Field(..., ge=0, description="Purchase amount in USD.")
    purchase_date: str = Field(..., description="Date of purchase.")
    payee_name: str = Field(..., description="Name of the payee.")
    payee_address: str = Field(..., description="Address of the payee.")
    retained_until: str = Field(..., description="purchase_date + 5 years retention.")
    status: str = Field(default="logged", description="Always 'logged'.")


class MonitoringAlert(BaseModel):
    """A scenario-detected event requiring review."""
    alert_id: str = Field(..., description="Unique alert identifier.")
    customer_id: str = Field(..., description="Subject customer.")
    scenario_code: str = Field(..., description="From monitoring_scenario_codes.")
    trigger_summary: str = Field(..., description="Free-text summary of detected activity.")
    amount_usd: float = Field(..., ge=0, description="Amount involved in the detected activity.")
    detected_date: str = Field(..., description="Date the alert was detected (SAR detection moment).")
    status: str = Field(default="open", description="open | filed | cleared.")
    sar_id: Optional[str] = Field(default=None, description="SAR created from this alert.")
    reviewed_by: Optional[str] = Field(default=None, description="Officer who reviewed/cleared/filed.")


class SARSubject(BaseModel):
    """Nested subject info inside a SAR."""
    name_masked: str = Field(..., description="Masked subject name.")
    address: Optional[str] = Field(default=None, description="Subject address.")
    id_masked: Optional[str] = Field(default=None, description="Masked subject ID.")
    customer_id: Optional[str] = Field(default=None, description="Optional subject customer id.")


class Amounts(BaseModel):
    """Nested suspicious amounts inside a SAR."""
    currency: str = Field(..., description="Currency of the amount.")
    amount: float = Field(..., ge=0, description="Amount.")
    type: str = Field(..., description="Type (e.g. CASH).")


class DateRange(BaseModel):
    """Nested transaction date range inside a SAR."""
    start: str = Field(..., description="Start date.")
    end: str = Field(..., description="End date.")


class SuspiciousActivityReport(BaseModel):
    """FinCEN Form 111 filed on suspicious activity."""
    sar_id: str = Field(..., description="Unique SAR identifier.")
    form_type: str = Field(default="FinCEN FORM 111", description="Always 'FinCEN FORM 111'.")
    filing_type: str = Field(default="initial", description="initial | corrective | joint.")
    subject: SARSubject = Field(..., description="Nested subject info.")
    activity_types: List[str] = Field(default=[], description="From sar_activity_types Part V codes.")
    character_of_activity: str = Field(..., description="From sar_character_codes Part VI code.")
    amounts: Amounts = Field(..., description="Currency, amount, and type of suspicious amounts.")
    transaction_date_range: DateRange = Field(..., description="Start/end date range of related transactions.")
    narrative_text_ref: str = Field(..., description="Reference to the narrative text.")
    detection_date: str = Field(..., description="Date detected (SAR clock starts here).")
    status: str = Field(default="open", description="open | extended | filed.")
    filing_due_date: str = Field(..., description="detection_date + 30 days.")
    extension_type: str = Field(default="none", description="none | no_suspect | ongoing.")
    extended_due_date: Optional[str] = Field(default=None, description="detection_date + 60 or +90 days.")
    filed_at: Optional[str] = Field(default=None, description="Date filed.")
    fincen_control_number: Optional[str] = Field(default=None, description="FinCEN control number.")
    retained_until: Optional[str] = Field(default=None, description="filed_at + 5 years retention.")


class A314aRequest(BaseModel):
    """Inbound FinCEN 314(a) information-sharing notice."""
    request_id: str = Field(..., description="Unique 314(a) request identifier.")
    fincen_notice_number: str = Field(..., description="FinCEN notice number.")
    received_date: str = Field(..., description="Date the notice was received.")
    expedited: bool = Field(default=False, description="True -> response due within 24 hours.")
    subject_keywords: List[str] = Field(default=[], description="Names/IDs to search records against.")
    status: str = Field(default="received", description="received | searched | responded.")
    response_due_at: str = Field(..., description="received_date + 14 days or +24h.")
    responded_at: Optional[str] = Field(default=None, description="Date the response was transmitted.")
    response_summary: Optional[str] = Field(default=None, description="Summarizes searched records.")


class OFACScreeningHit(BaseModel):
    """A sanctions match on a customer or cash transaction."""
    hit_id: str = Field(..., description="Unique hit identifier.")
    subject_type: str = Field(..., description="customer | cash_transaction.")
    subject_id: str = Field(..., description="ID of the matched subject.")
    sdn_reference: str = Field(..., description="OFAC SDN reference entry.")
    sdn_name_masked: str = Field(..., description="Masked SDN name.")
    match_type: str = Field(..., description="exact | fuzzy_strong | fuzzy_weak.")
    status: str = Field(default="open", description="open | blocked | released.")
    decision_at: Optional[str] = Field(default=None, description="Date adjudicated.")
    decision_by: Optional[str] = Field(default=None, description="Officer who adjudicated.")


class ReferenceTable(BaseModel):
    """Shipped controlled vocabulary."""
    table_name: str = Field(..., description="Name of the reference table.")
    values: List[str] = Field(..., description="List of valid enum values for the table.")


class ComplianceSummary(BaseModel):
    """Per-obligation compliance status summary."""
    ctr_complete: bool = Field(default=False, description="Whether all ctr_required aggregates have a filed CTR.")
    sar_complete: bool = Field(default=False, description="Whether all alerts are reviewed/SAR clock honored.")
    ofac_hits_open: int = Field(default=0, ge=0, description="Number of open OFAC hits.")
    retention_complete: bool = Field(default=False, description="Whether all logs are retained.")
    outstanding_314a: int = Field(default=0, ge=0, description="Number of unanswered 314(a) requests.")


class Deadline(BaseModel):
    """Derived dated-obligation inventory row (never stored)."""
    deadline_id: str = Field(..., description="Unique derived deadline identifier.")
    kind: str = Field(..., description="ctr_filing | sar_filing | 314a_response | ofac_hit_aging | retention.")
    subject_type: str = Field(..., description="Type of subject record.")
    subject_id: str = Field(..., description="ID of the subject record.")
    obligation: str = Field(..., description="Human-readable obligation description.")
    basis_at: str = Field(..., description="Date the obligation is measured from.")
    due_at: str = Field(..., description="Statutory due date.")
    days_remaining: int = Field(..., description="Days remaining until due (can be negative).")
    status: str = Field(..., description="pending | overdue | satisfied.")
    consequence: str = Field(..., description="Penalty consequence on failure.")
    regulation: str = Field(..., description="Regulation citation.")


class ComplianceReport(BaseModel):
    """Audit report produced by check_compliance."""
    summary: ComplianceSummary = Field(..., description="Per-obligation compliance summary.")
    violations: List[str] = Field(default=[], description="List of compliance violations.")
    as_of: str = Field(..., description="Date of the audit.")
    citations: Dict[str, str] = Field(..., description="Regulation citations.")


class MSBComplianceDeskWorld(BaseModel):
    """Top-level scenario model holding the full compliance desk state."""
    current_time: str = Field(default="2030-03-12T00:00:00Z", description="Current time as ISO-8601 string.")
    msb_profile: MSBProfile = Field(default_factory=lambda: MSBProfile(msb_id="msb_01"), description="Singleton MSB profile.")
    customers: Dict[str, Customer] = Field(default={}, description="Customers keyed by customer_id.")
    cash_transactions: Dict[str, CashTransaction] = Field(default={}, description="Cash transactions keyed by cash_txn_id.")
    daily_aggregates: Dict[str, DailyAggregate] = Field(default={}, description="Daily aggregates keyed by aggregate_id.")
    ctrs: Dict[str, CurrencyTransactionReport] = Field(default={}, description="CTRs keyed by ctr_id.")
    mils: Dict[str, MonetaryInstrumentLog] = Field(default={}, description="Monetary instrument logs keyed by mil_id.")
    monitoring_alerts: Dict[str, MonitoringAlert] = Field(default={}, description="Monitoring alerts keyed by alert_id.")
    sars: Dict[str, SuspiciousActivityReport] = Field(default={}, description="SARs keyed by sar_id.")
    a314a_requests: Dict[str, A314aRequest] = Field(default={}, description="314(a) requests keyed by request_id.")
    ofac_hits: Dict[str, OFACScreeningHit] = Field(default={}, description="OFAC hits keyed by hit_id.")
    reference_tables: Dict[str, ReferenceTable] = Field(default={}, description="Reference tables keyed by table_name.")
    fx_rates: Dict[str, float] = Field(default={
        "USD": 1.0, "EUR": 1.09, "GBP": 1.27, "CAD": 0.74, "MXN": 0.058, "CNY": 0.14,
        "JPY": 0.0068, "AED": 0.27, "SAR": 0.27, "KWD": 3.25, "NGN": 0.0011, "KES": 0.008,
        "TRY": 0.031, "INR": 0.012,
    }, description="Fixed FX rates to USD equivalent.")
    customer_seq: int = Field(default=0, ge=0, description="Customer ID sequence counter.")
    txn_seq: int = Field(default=0, ge=0, description="Cash transaction ID sequence counter.")
    aggregate_seq: int = Field(default=0, ge=0, description="Aggregate ID sequence counter.")
    ctr_seq: int = Field(default=0, ge=0, description="CTR ID sequence counter.")
    mil_seq: int = Field(default=0, ge=0, description="Monetary instrument log ID sequence counter.")
    alert_seq: int = Field(default=0, ge=0, description="Alert ID sequence counter.")
    sar_seq: int = Field(default=0, ge=0, description="SAR ID sequence counter.")
    req_seq: int = Field(default=0, ge=0, description="314(a) request ID sequence counter.")
    hit_seq: int = Field(default=0, ge=0, description="OFAC hit ID sequence counter.")
    control_seq: int = Field(default=0, ge=0, description="Filing counter for unique FinCEN control numbers.")


# Reference tables
CUSTOMER_TYPES = ["individual", "legal_entity"]
CIP_ID_DOCUMENT_TYPES = ["DL", "PASSPORT", "STATE_ID", "ALIEN_REGISTRATION", "OTHER_GOVT_ISSUED"]
CIP_STATUSES = ["not_verified", "verified"]
TXN_TYPES = ["cash_in", "cash_out", "cash_purchase_monetary_instrument", "foreign_exchange"]
MONITORING_SCENARIO_CODES = [
    "STRUCT_AVOIDANCE", "RAPID_PAYOUT", "FOREIGN_EXCHANGE_ROUND_TRIP", "RAPID_CDD_CHANGE",
    "GEO_RISK", "HIGH_RISK_OCCUPATION", "AMOUNT_MISMATCH", "PEER_TO_PEER_CONCENTRATION",
    "TRAVEL_RULE_NONCOMPLIANCE", "SANCTIONED_JURISDICTION_LINK",
]
SAR_ACTIVITY_TYPES = [
    "FRAUD", "MONEY_LAUNDERING", "TERRORIST_FINANCING", "STRUCTURING", "IDENTITY_THEFT",
    "ELDER_FINANCIAL_EXPLOITATION", "UNLICENSED_MONEY_SERVICES", "BULK_CASH_SMUGGLING",
    "CYBER_EVENT", "OTHER",
]
SAR_CHARACTER_CODES = [
    "SUSPICIOUS", "CONCEALMENT", "EVASION", "DECEPTION", "FICTITIOUS", "FRAUD",
    "TERRORIST_FINANCING", "MONEY_LAUNDERING", "OTHER",
]
MIL_INSTRUMENT_TYPES = ["MONEY_ORDER", "TRAVELERS_CHECK", "CASHIERS_CHECK", "FOREIGN_DRAFT", "OFFICIAL_BANK_CHECK"]
OFAC_MATCH_TYPES = ["exact", "fuzzy_strong", "fuzzy_weak"]
CTR_TRANSACTION_TYPES = ["DEPOSIT", "WITHDRAWAL", "CASH_PURCHASE", "EXCHANGE", "PAYMENT", "OTHER"]
CTR_STATUSES = ["draft", "filed"]
SAR_STATUSES = ["open", "extended", "filed"]
A314A_STATUSES = ["received", "searched", "responded"]
USD_CURRENCY_ISO = ["USD", "EUR", "GBP", "CAD", "MXN", "CNY", "JPY", "AED", "SAR", "KWD", "NGN", "KES", "TRY", "INR"]
ERROR_CODES = [
    "CUSTOMER_BLOCKED", "CIP_NOT_VERIFIED", "BENEFICIAL_OWNERSHIP_REQUIRED", "OFAC_OPEN_HIT",
    "AGGREGATION_TOO_LOW", "SAR_ALREADY_FILED", "CTR_ALREADY_FILED", "SAR_OUTSIDE_EXTENSION",
]
OFAC_SDN_SEEDS = [
    "AL_BASSAM_TRADING", "NORD_STREAM_FINANCE", "HADIYAT_AL_IKHLAS", "DAR_AL_HIKMA",
    "JAMAL_KHAN_IMPORT", "BLUEHARBOR_ASSETMGMT", "QATAR_AL_AHLI_BANK", "IRIS_SHIPPING_LTD",
    "GLOBAL_RELIEF_NETWORK", "SUDAN_MERCANTILE", "VOSTOK_DYNAMICS", "MANSOUR_AL_RAHMAN",
    "YEMENI_COMMERCE_HOUSE", "CRESTLINE_FINANCIAL", "PACIFIC_ORION_TRADING", "GOLDENMORNING_EXCHANGE",
]

REFERENCE_TABLES = {
    "customer_types": ReferenceTable(table_name="customer_types", values=CUSTOMER_TYPES),
    "cip_id_document_types": ReferenceTable(table_name="cip_id_document_types", values=CIP_ID_DOCUMENT_TYPES),
    "cip_statuses": ReferenceTable(table_name="cip_statuses", values=CIP_STATUSES),
    "txn_types": ReferenceTable(table_name="txn_types", values=TXN_TYPES),
    "monitoring_scenario_codes": ReferenceTable(table_name="monitoring_scenario_codes", values=MONITORING_SCENARIO_CODES),
    "sar_activity_types": ReferenceTable(table_name="sar_activity_types", values=SAR_ACTIVITY_TYPES),
    "sar_character_codes": ReferenceTable(table_name="sar_character_codes", values=SAR_CHARACTER_CODES),
    "mil_instrument_types": ReferenceTable(table_name="mil_instrument_types", values=MIL_INSTRUMENT_TYPES),
    "ofac_match_types": ReferenceTable(table_name="ofac_match_types", values=OFAC_MATCH_TYPES),
    "ctr_transaction_types": ReferenceTable(table_name="ctr_transaction_types", values=CTR_TRANSACTION_TYPES),
    "ctr_statuses": ReferenceTable(table_name="ctr_statuses", values=CTR_STATUSES),
    "sar_statuses": ReferenceTable(table_name="sar_statuses", values=SAR_STATUSES),
    "314a_statuses": ReferenceTable(table_name="314a_statuses", values=A314A_STATUSES),
    "usd_currency_iso": ReferenceTable(table_name="usd_currency_iso", values=USD_CURRENCY_ISO),
    "error_codes": ReferenceTable(table_name="error_codes", values=ERROR_CODES),
    "ofac_sdn_seeds": ReferenceTable(table_name="ofac_sdn_seeds", values=OFAC_SDN_SEEDS),
}

DATABASE_SCHEMA = [
    MSBProfile, Customer, CashTransaction, DailyAggregate, CTRCustomer, CurrencyTransactionReport,
    MonetaryInstrumentLog, MonitoringAlert, SARSubject, Amounts, DateRange, SuspiciousActivityReport,
    A314aRequest, OFACScreeningHit, ReferenceTable, Deadline, ComplianceSummary, ComplianceReport,
    MSBComplianceDeskWorld,
]

AUTHORING_POLICY = {
    "seed": [
        "/msb_profile", "/customers", "/cash_transactions", "/daily_aggregates", "/ctrs",
        "/mils", "/monitoring_alerts", "/sars", "/a314a_requests", "/ofac_hits",
        "/reference_tables", "/fx_rates",
    ],
    "advance": [],
    "protected": ["/msb_profile/msb_id"],
    "collections": {
        "/customers": {"key": "customer_id", "counter": "/customer_seq"},
        "/cash_transactions": {"key": "cash_txn_id", "counter": "/txn_seq"},
        "/daily_aggregates": {"key": "aggregate_id", "counter": "/aggregate_seq"},
        "/ctrs": {"key": "ctr_id", "counter": "/ctr_seq"},
        "/mils": {"key": "mil_id", "counter": "/mil_seq"},
        "/monitoring_alerts": {"key": "alert_id", "counter": "/alert_seq"},
        "/sars": {"key": "sar_id", "counter": "/sar_seq"},
        "/a314a_requests": {"key": "request_id", "counter": "/req_seq"},
        "/ofac_hits": {"key": "hit_id", "counter": "/hit_seq"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Enforce domain invariants for world-authoring edits.

    Rejects invalid links, conflicting identity copies, incomplete domain effects,
    and changed committed history. Must not mutate inputs.
    """
    if mode not in ("seed", "advance"):
        return

    after_customers = after.get("customers", {})

    if mode == "seed":
        after_sars = after.get("sars", {})
        after_mils = after.get("mils", {})
        after_txns = after.get("cash_transactions", {})
        for sar in after_sars.values():
            subj = sar.get("subject", {})
            if not subj.get("name_masked"):
                raise ValueError(_auth_err("sar", sar.get("sar_id"), "subject",
                                           "each SAR subject needs a name_masked"))
        for mil in after_mils.values():
            if mil.get("customer_id") not in after_customers:
                raise ValueError(_auth_err("monetary_instrument_log", mil.get("mil_id"), "customer_id",
                                           f"unknown customer {mil.get('customer_id')}"))
        for txn in after_txns.values():
            if txn.get("customer_id") not in after_customers:
                raise ValueError(_auth_err("cash_transaction", txn.get("cash_txn_id"), "customer_id",
                                           f"unknown customer {txn.get('customer_id')}"))
            cust = after_customers.get(txn.get("customer_id"))
            if cust is not None and cust.get("status") == "blocked" and not txn.get("ofac_frozen", False):
                raise ValueError(_auth_err("cash_transaction", txn.get("cash_txn_id"), "status",
                                           "recorded transaction for a blocked customer must be ofac_frozen"))

    # Committed (filed) reports must have retained_until set.
    for cid, ctr in before.get("ctrs", {}).items():
        if ctr.get("status") == "filed":
            new_ctr = after.get("ctrs", {}).get(cid)
            if new_ctr is None or not new_ctr.get("retained_until"):
                raise ValueError(_auth_err("ctr", cid, "retained_until",
                                           "filed CTR must carry a retained_until"))
    for sid, sar in before.get("sars", {}).items():
        if sar.get("status") == "filed":
            new_sar = after.get("sars", {}).get(sid)
            if new_sar is None or not new_sar.get("retained_until"):
                raise ValueError(_auth_err("sar", sid, "retained_until",
                                           "filed SAR must carry a retained_until"))


def _auth_err(entity: str, record_id, field: str, expected: str) -> str:
    """Compose a domain-authoring violation message."""
    return (f"Authoring policy violation on {entity} {record_id}: field {field} "
            f"must satisfy [{expected}].")


# =========================== Helpers ===========================

def _parse_date(value: str) -> date:
    """Parse an ISO date-only or ISO-8601 datetime string into a date object.

    Accepts both the date-only form used by CTR/SAR/OFAC/retention deadlines
    (e.g. '2026-08-04') and the ISO-8601 datetime form carried by some records
    such as a 314(a) response_due_at (e.g. '2026-08-04T00:00:00Z'), returning
    the date portion. A string that is neither raises ValueError.
    """
    text = value.strip() if isinstance(value, str) else str(value).strip()
    try:
        return date.fromisoformat(text)
    except ValueError:
        pass
    for separator in ("T", " "):
        if separator in text:
            head = text.split(separator, 1)[0].strip()
            try:
                return date.fromisoformat(head)
            except ValueError:
                continue
    raise ValueError(f"Invalid isoformat string: {value!r}")


def _fmt(d: date) -> str:
    """Format a date object as ISO string."""
    return d.isoformat()


def _add_days(value: str, days: int) -> str:
    """Add days to an ISO date string."""
    return _fmt(_parse_date(value) + timedelta(days=days))


# =========================== Environment Class ===========================

class BSAComplianceDesk:
    """FinCEN Bank Secrecy Act compliance desk for a money services business."""

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        state = dict(config)
        state.setdefault("reference_tables", REFERENCE_TABLES)
        self.config = MSBComplianceDeskWorld(**state)

    # ---------- private helpers ----------

    def _today(self) -> str:
        """Return the current business date from the environment clock."""
        return self.config.current_time[:10]

    def _err(self, code: str, message: str, field: str, regulation: str) -> dict:
        """Compose a native error envelope."""
        return {
            "error": {
                "object": "error",
                "code": code,
                "message": message,
                "field": field,
                "regulation": regulation,
                "request_id": f"req_{self.config.req_seq + 1:04d}",
            }
        }

    def _next_customer_id(self) -> str:
        self.config.customer_seq += 1
        return f"cu_{self.config.customer_seq}"

    def _next_txn_id(self) -> str:
        self.config.txn_seq += 1
        return f"ct_{self.config.txn_seq}"

    def _next_aggregate_id(self) -> str:
        self.config.aggregate_seq += 1
        return f"agg_{self.config.aggregate_seq}"

    def _next_ctr_id(self) -> str:
        self.config.ctr_seq += 1
        return f"ctr_{self.config.ctr_seq - 1:012x}"

    def _next_mil_id(self) -> str:
        self.config.mil_seq += 1
        return f"mil_{self.config.mil_seq}"

    def _next_alert_id(self) -> str:
        self.config.alert_seq += 1
        return f"alert_aa{self.config.alert_seq:02d}"

    def _next_sar_id(self) -> str:
        self.config.sar_seq += 1
        return f"sar_aa{self.config.sar_seq:02d}"

    def _next_request_id(self) -> str:
        self.config.req_seq += 1
        return f"req_314a_{self.config.req_seq:02d}"

    def _next_hit_id(self) -> str:
        self.config.hit_seq += 1
        return f"ofac_hit_{self.config.hit_seq}"

    def _generate_bsa_id(self) -> str:
        m = self.config.msb_profile.finCen_msb_registration_number
        digits = "".join(ch for ch in m if ch.isdigit())
        n = (int(digits) + self.config.ctr_seq) % 1000000
        return f"B{n:06d}FINCEN123456"

    def _generate_control_number(self) -> str:
        digits = "".join(ch for ch in self.config.msb_profile.finCen_msb_registration_number if ch.isdigit())
        n = (int(digits) + self.config.control_seq) % 100000000
        return f"FINCEN-{n:08d}"

    def _sdn_definitions(self):
        """Return deterministic SDN reference/name pairs for the shipped seed list."""
        return {
            "AL_BASSAM_TRADING": ("SDN-5512", "AL-BASSAM TRADING"),
            "NORD_STREAM_FINANCE": ("SDN-3311", "NORD STREAM FINANCE"),
            "HADIYAT_AL_IKHLAS": ("SDN-4401", "HADIYAT AL IKHLAS"),
            "DAR_AL_HIKMA": ("SDN-2204", "DAR AL HIKMA"),
            "JAMAL_KHAN_IMPORT": ("SDN-7788", "JAMAL KHAN IMPORT"),
            "BLUEHARBOR_ASSETMGMT": ("SDN-6644", "BLUEHARBOR ASSET MANAGEMENT"),
            "QATAR_AL_AHLI_BANK": ("SDN-9912", "QATAR AL AHLI BANK"),
            "IRIS_SHIPPING_LTD": ("SDN-3322", "IRIS SHIPPING LTD"),
            "GLOBAL_RELIEF_NETWORK": ("SDN-5544", "GLOBAL RELIEF NETWORK"),
            "SUDAN_MERCANTILE": ("SDN-6611", "SUDAN MERCANTILE"),
            "VOSTOK_DYNAMICS": ("SDN-8877", "VOSTOK DYNAMICS"),
            "MANSOUR_AL_RAHMAN": ("SDN-1102", "MANSOUR AL RAHMAN"),
            "YEMENI_COMMERCE_HOUSE": ("SDN-3344", "YEMENI COMMERCE HOUSE"),
            "CRESTLINE_FINANCIAL": ("SDN-5566", "CRESTLINE FINANCIAL"),
            "PACIFIC_ORION_TRADING": ("SDN-7789", "PACIFIC ORION TRADING"),
            "GOLDENMORNING_EXCHANGE": ("SDN-8899", "GOLDENMORNING EXCHANGE"),
        }

    def _screen_name(self, name: str):
        """Screen a subject name against the SDN list.

        Returns (sdn_key, match_type) or (None, None) when no match.
        """
        if not name:
            return None, None
        def norm(s: str) -> str:
            return " ".join(s.strip().upper().replace("-", " ").split())
        target = norm(name)
        target_tokens = set(target.split())
        definitions = self._sdn_definitions()
        for key, (ref, sdn_name) in definitions.items():
            if norm(sdn_name) == target:
                return key, "exact"
        for key, (ref, sdn_name) in definitions.items():
            sdn_tokens = set(norm(sdn_name).split())
            for tok in sdn_tokens:
                if len(tok) >= 6 and tok in target_tokens:
                    return key, "fuzzy_strong"
        return None, None

    def _customer_has_open_hit_with_type(self, customer_id: str):
        for hit in self.config.ofac_hits.values():
            if hit.subject_type == "customer" and hit.subject_id == customer_id and hit.status == "open":
                return hit
        return None

    def _detect_scenario(self, customer_id: str, txn_type: str, amount_usd: float,
                         effective_date: str) -> Optional[tuple]:
        """Detect a monitoring scenario on a recorded transaction."""
        threshold = float(self.config.msb_profile.ctr_threshold_usd)
        customer_txns = [
            t for t in self.config.cash_transactions.values()
            if t.customer_id == customer_id and t.effective_date == effective_date
        ]
        same_day_sub_threshold_cash_ins = [
            t for t in customer_txns
            if t.txn_type == "cash_in" and t.ctr_eligible and t.amount_usd < threshold
        ]
        if len(same_day_sub_threshold_cash_ins) >= 3:
            total = sum(t.amount_usd for t in same_day_sub_threshold_cash_ins)
            return ("STRUCT_AVOIDANCE",
                    f"{len(same_day_sub_threshold_cash_ins)} sub-threshold cash ins within one day totaling ${total:,.2f}")
        if txn_type == "cash_out":
            recent_in = [
                t for t in self.config.cash_transactions.values()
                if t.customer_id == customer_id and t.txn_type == "cash_in" and t.effective_date <= effective_date
            ]
            if recent_in:
                latest = max(_parse_date(t.effective_date) for t in recent_in)
                if (_parse_date(effective_date) - latest).days <= 1:
                    return ("RAPID_PAYOUT", "Cash in then swift cash out within 1 day")
        if txn_type == "foreign_exchange" and amount_usd >= 5000:
            return ("FOREIGN_EXCHANGE_ROUND_TRIP", f"Foreign exchange round trip of ${amount_usd:,.2f}")
        return None

    def _apply_scenario_alert(self, customer_id: str, txn_type: str, amount_usd: float,
                              effective_date: str, today: str) -> None:
        detected = self._detect_scenario(customer_id, txn_type, amount_usd, effective_date)
        if detected is not None:
            scenario, summary = detected
            alert = MonitoringAlert(
                alert_id=self._next_alert_id(),
                customer_id=customer_id,
                scenario_code=scenario,
                trigger_summary=summary,
                amount_usd=amount_usd,
                detected_date=today,
                status="open",
            )
            self.config.monitoring_alerts[alert.alert_id] = alert

    def _screen_and_create_hit(self, subject_type: str, subject_id: str, name: str, regulation: str):
        """Screen a subject name; create an open hit on exact/strong match."""
        sdn_key, match_type = self._screen_name(name)
        if sdn_key is None:
            return None
        ref, sdn_name = self._sdn_definitions()[sdn_key]
        hit = OFACScreeningHit(
            hit_id=self._next_hit_id(),
            subject_type=subject_type,
            subject_id=subject_id,
            sdn_reference=ref,
            sdn_name_masked=sdn_name,
            match_type=match_type,
            status="open",
        )
        self.config.ofac_hits[hit.hit_id] = hit
        return hit

    def _paginate(self, rows: List[dict], id_key: str, cursor: Optional[str], limit: int) -> dict:
        """Build a standardized paginated list envelope."""
        if limit is None:
            limit = 25
        if limit < 1:
            limit = 1
        start = 0
        if cursor is not None:
            for i, r in enumerate(rows):
                if r.get(id_key) == cursor:
                    start = i + 1
                    break
        page = rows[start:start + limit]
        has_more = start + limit < len(rows)
        next_cursor = None
        if has_more and page:
            next_cursor = rows[start + limit - 1].get(id_key)
        return {
            "object": "list",
            "data": page,
            "has_more": has_more,
            "next_cursor": next_cursor,
            "total_count": len(rows),
        }

    # ---------- profile & reference ----------

    @tool
    def get_msb_profile(self) -> dict:
        """Read the singleton MSBProfile seed with today's date and thresholds.

        Returns:
            The full MSBProfile record with current today from the environment clock.
        """
        p = self.config.msb_profile
        return {
            "object": "msb_profile",
            "msb_id": p.msb_id,
            "msb_name": p.msb_name,
            "finCen_msb_registration_number": p.finCen_msb_registration_number,
            "primary_state_license_id": p.primary_state_license_id,
            "record_retention_years": p.record_retention_years,
            "ctr_filing_days": p.ctr_filing_days,
            "sar_detection_days": p.sar_detection_days,
            "sar_no_suspect_extension_days": p.sar_no_suspect_extension_days,
            "sar_ongoing_extension_days": p.sar_ongoing_extension_days,
            "monetary_instrument_log_min_usd": p.monetary_instrument_log_min_usd,
            "monetary_instrument_log_max_usd": p.monetary_instrument_log_max_usd,
            "ctr_threshold_usd": p.ctr_threshold_usd,
            "travel_rule_threshold_usd": p.travel_rule_threshold_usd,
            "ofac_screen_required": p.ofac_screen_required,
            "today": self._today(),
            "holiday_calendar": p.holiday_calendar,
        }

    @tool
    def get_reference_data(self, table_name: Optional[str] = None) -> dict:
        """Resolve controlled vocabularies for the desk.

        Args:
            table_name: Optional specific reference table to return.

        Returns:
            reference_data object, either the one requested table or all tables.
        """
        if table_name is not None:
            table = self.config.reference_tables.get(table_name)
            if table is None:
                return self._err("INVALID_REFERENCE_TABLE",
                                 f"Unknown reference table {table_name}.", "table_name", "31 CFR 1010")
            return {"object": "reference_data", "table_name": table.table_name, "values": table.values}
        payload = {"object": "reference_data"}
        for name, table in sorted(self.config.reference_tables.items()):
            payload[name] = table.values
        return payload

    # ---------- customers ----------

    @tool
    def list_customers(self, cip_status: Optional[str] = None, ofac_status: Optional[str] = None,
                       status: Optional[str] = None, cursor: Optional[str] = None, limit: int = 25) -> dict:
        """List customers with optional filters.

        Args:
            cip_status: Filter by not_verified | verified.
            ofac_status: Filter by pending | cleared | blocked.
            status: Filter by active | blocked | closed.
            cursor: Pagination cursor.
            limit: Page size.

        Returns:
            Paginated list of customers.
        """
        rows = [c.model_dump() for c in self.config.customers.values()]
        if cip_status is not None:
            rows = [r for r in rows if r["cip_status"] == cip_status]
        if ofac_status is not None:
            rows = [r for r in rows if r["ofac_status"] == ofac_status]
        if status is not None:
            rows = [r for r in rows if r["status"] == status]
        rows.sort(key=lambda r: r["customer_id"])
        return self._paginate(rows, "customer_id", cursor, limit)

    @tool
    def get_customer(self, customer_id: str) -> dict:
        """Inspect a single customer.

        Args:
            customer_id: Customer to retrieve.

        Returns:
            The customer record or an error.
        """
        customer = self.config.customers.get(customer_id)
        if customer is None:
            return self._err("CUSTOMER_NOT_FOUND", f"Customer {customer_id} does not exist.",
                             "customer_id", "31 CFR 1022.210")
        return {"object": "customer", **customer.model_dump()}

    @tool
    def create_customer(self, legal_name: str, customer_type: str, id_document_type: str,
                        id_number_masked: str, id_expiry: str, address_country: str, tin_masked: str,
                        dba_name: Optional[str] = None) -> dict:
        """Onboard a new customer with CIP identity fields.

        Args:
            legal_name: Legal name of the customer.
            customer_type: individual | legal_entity.
            id_document_type: CIP ID document type.
            id_number_masked: Masked ID document number.
            id_expiry: ID document expiry date.
            address_country: ISO country code of address.
            tin_masked: Masked TIN.
            dba_name: DBA name (optional).

        Returns:
            The created customer and any initial OFAC hit.
        """
        if customer_type not in CUSTOMER_TYPES:
            return self._err("INVALID_CUSTOMER_TYPE",
                             f"customer_type must be one of {CUSTOMER_TYPES}.", "customer_type", "31 CFR 1022.210")
        if id_document_type not in CIP_ID_DOCUMENT_TYPES:
            return self._err("INVALID_ID_DOCUMENT_TYPE",
                             f"id_document_type must be one of {CIP_ID_DOCUMENT_TYPES}.", "id_document_type", "31 CFR 1022.210")
        try:
            _parse_date(id_expiry)
        except ValueError:
            return self._err("INVALID_DATE",
                             f"id_expiry {id_expiry} is not a valid date.", "id_expiry", "31 CFR 1022.210")

        customer_id = self._next_customer_id()
        customer = Customer(
            customer_id=customer_id,
            customer_type=customer_type,
            legal_name=legal_name,
            dba_name=dba_name,
            id_document_type=id_document_type,
            id_number_masked=id_number_masked,
            id_expiry=id_expiry,
            address_country=address_country,
            tin_masked=tin_masked,
            cip_status="not_verified",
            ofac_status="pending",
            status="active",
        )
        self.config.customers[customer_id] = customer

        hit = self._screen_and_create_hit("customer", customer_id, legal_name, "31 CFR 1010.220/1022.210")
        result = {"object": "customer", **customer.model_dump()}
        if hit is not None:
            result["ofac_hit"] = {"object": "ofac_screening_hit", **hit.model_dump()}
        return result

    @tool
    def record_cip_verification(self, customer_id: str) -> dict:
        """Record identity document verification at account opening.

        Args:
            customer_id: Customer to verify.

        Returns:
            The updated customer.
        """
        customer = self.config.customers.get(customer_id)
        if customer is None:
            return self._err("CUSTOMER_NOT_FOUND", f"Customer {customer_id} does not exist.",
                             "customer_id", "31 CFR 1022.210")
        if customer.cip_status == "verified":
            return self._err("CIP_NOT_VERIFIED", f"Customer {customer_id} is already CIP-verified.",
                             "customer_id", "31 CFR 1022.210")
        customer.cip_status = "verified"
        customer.cip_verified_at = self._today()
        return {"object": "customer", **customer.model_dump()}

    @tool
    def record_beneficial_ownership(self, customer_id: str, beneficial_owners: List) -> dict:
        """Capture legal-entity beneficial ownership (31 CFR 1010.230).

        Args:
            customer_id: Legal-entity customer.
            beneficial_owners: List of 4 beneficial owner records.

        Returns:
            The updated customer.
        """
        customer = self.config.customers.get(customer_id)
        if customer is None:
            return self._err("CUSTOMER_NOT_FOUND", f"Customer {customer_id} does not exist.",
                             "customer_id", "31 CFR 1010.230")
        if customer.customer_type != "legal_entity":
            return self._err("BENEFICIAL_OWNERSHIP_NOT_APPLICABLE",
                             "Beneficial ownership is only applicable to legal_entity customers.",
                             "customer_id", "31 CFR 1010.230")
        if customer.beneficial_ownership_captured:
            return self._err("BENEFICIAL_OWNERSHIP_ALREADY_CAPTURED",
                             f"Customer {customer_id} already has beneficial ownership captured.",
                             "customer_id", "31 CFR 1010.230")
        if beneficial_owners is None or len(beneficial_owners) != 4:
            return self._err("BENEFICIAL_OWNERS_REQUIRED",
                             "Exactly 4 beneficial owner records are required for a legal entity.",
                             "beneficial_owners", "31 CFR 1010.230")
        for owner in beneficial_owners:
            if not isinstance(owner, dict) or "name" not in owner:
                return self._err("BENEFICIAL_OWNERS_REQUIRED",
                                 "Each beneficial owner record must be a dict with a name.",
                                 "beneficial_owners", "31 CFR 1010.230")
        customer.beneficial_ownership_captured = True
        return {"object": "customer", **customer.model_dump()}

    # ---------- OFAC ----------

    @tool
    def screen_for_ofac(self, subject_type: str, subject_id: str) -> dict:
        """Run a sanctions screen against a subject.

        Args:
            subject_type: customer | cash_transaction.
            subject_id: ID of the subject to screen.

        Returns:
            The created hit (if matched) or the cleared subject.
        """
        if subject_type == "customer":
            customer = self.config.customers.get(subject_id)
            if customer is None:
                return self._err("SUBJECT_NOT_FOUND", f"Customer {subject_id} does not exist.",
                                 "subject_id", "31 CFR 1010.220")
            if customer.status == "blocked":
                return self._err("CUSTOMER_BLOCKED",
                                 f"Customer {subject_id} is blocked; screening is not permitted.",
                                 "subject_id", "31 CFR 1010.220")
            existing_open = self._customer_has_open_hit_with_type(subject_id)
            if existing_open is not None:
                return {"object": "ofac_screening_hit", **existing_open.model_dump()}
            hit = self._screen_and_create_hit("customer", subject_id, customer.legal_name, "31 CFR 1010.220")
            if hit is not None:
                return {"object": "ofac_screening_hit", **hit.model_dump()}
            customer.ofac_status = "cleared"
            customer.ofac_cleared_at = self._today()
            return {"object": "customer", **customer.model_dump()}
        elif subject_type == "cash_transaction":
            txn = self.config.cash_transactions.get(subject_id)
            if txn is None:
                return self._err("SUBJECT_NOT_FOUND", f"Cash transaction {subject_id} does not exist.",
                                 "subject_id", "31 CFR 1010.220")
            customer = self.config.customers.get(txn.customer_id)
            name = customer.legal_name if customer else txn.customer_id
            hit = self._screen_and_create_hit("cash_transaction", subject_id, name, "31 CFR 1010.220")
            if hit is not None:
                txn.ofac_frozen = True
                return {"object": "ofac_screening_hit", **hit.model_dump()}
            return {"object": "cash_transaction", **txn.model_dump()}
        return self._err("INVALID_SUBJECT_TYPE", "subject_type must be customer | cash_transaction.",
                         "subject_type", "31 CFR 1010.220")

    @tool
    def adjudicate_ofac_hit(self, hit_id: str, decision: str, decision_by: str) -> dict:
        """Adjudicate an open OFAC hit: block freezes, release permits.

        Args:
            hit_id: The open OFAC hit to adjudicate.
            decision: blocked | released.
            decision_by: Officer making the decision.

        Returns:
            The updated hit.
        """
        hit = self.config.ofac_hits.get(hit_id)
        if hit is None:
            return self._err("OFAC_HIT_NOT_FOUND", f"Hit {hit_id} does not exist.",
                             "hit_id", "31 CFR 1010.220")
        if hit.status != "open":
            return self._err("OFAC_HIT_NOT_OPEN", f"Hit {hit_id} has already been adjudicated.",
                             "hit_id", "31 CFR 1010.220")
        if decision not in ("blocked", "released"):
            return self._err("INVALID_DECISION", "decision must be blocked | released.",
                             "decision", "31 CFR 1010.220")
        hit.status = decision
        hit.decision_at = self._today()
        hit.decision_by = decision_by
        if hit.subject_type == "customer":
            customer = self.config.customers.get(hit.subject_id)
            if customer is not None:
                if decision == "blocked":
                    customer.status = "blocked"
                    customer.ofac_status = "blocked"
                else:
                    customer.ofac_status = "cleared"
                    customer.ofac_cleared_at = self._today()
        elif hit.subject_type == "cash_transaction":
            txn = self.config.cash_transactions.get(hit.subject_id)
            if txn is not None:
                txn.ofac_frozen = decision == "blocked"
        return {"object": "ofac_screening_hit", **hit.model_dump()}

    # ---------- cash transactions ----------

    @tool
    def record_cash_transaction(self, customer_id: str, txn_type: str, amount_usd: float,
                                currency: str, effective_date: str, method: str) -> dict:
        """Post a cash movement with mandatory OFAC screen and scenario detection.

        Args:
            customer_id: Customer transacting.
            txn_type: cash_in | cash_out | cash_purchase_monetary_instrument | foreign_exchange.
            amount_usd: Transaction amount in USD.
            currency: ISO currency code.
            effective_date: Business date of transaction.
            method: Method of cash movement.

        Returns:
            The created CashTransaction.
        """
        profile = self.config.msb_profile
        if txn_type not in TXN_TYPES:
            return self._err("INVALID_TXN_TYPE", f"txn_type must be one of {TXN_TYPES}.",
                             "txn_type", "31 CFR 1010.311")
        if currency not in USD_CURRENCY_ISO:
            return self._err("INVALID_CURRENCY", f"currency must be one of {USD_CURRENCY_ISO}.",
                             "currency", "31 CFR 1010.311")
        if amount_usd < 0:
            return self._err("INVALID_AMOUNT", "amount_usd must be non-negative.",
                             "amount_usd", "31 CFR 1010.311")
        try:
            _parse_date(effective_date)
        except ValueError:
            return self._err("INVALID_DATE", f"effective_date {effective_date} is not a valid date.",
                             "effective_date", "31 CFR 1010.311")

        customer = self.config.customers.get(customer_id)
        if customer is None:
            return self._err("CUSTOMER_NOT_FOUND", f"Customer {customer_id} does not exist.",
                             "customer_id", "31 CFR 1022.210")
        if customer.status == "blocked":
            hit = self._customer_has_open_hit_with_type(customer_id)
            hit_desc = f" (hit {hit.hit_id})" if hit else ""
            return self._err("CUSTOMER_BLOCKED",
                             f"Customer {customer_id} is under an OFAC block{hit_desc}; no cash transaction may be recorded.",
                             "customer_id", "31 CFR 1010.220 / 1010.311")
        if customer.cip_status != "verified":
            return self._err("CIP_NOT_VERIFIED",
                             f"Customer {customer_id} has not been CIP-verified; verify before transacting.",
                             "customer_id", "31 CFR 1022.210")
        if customer.customer_type == "legal_entity" and not customer.beneficial_ownership_captured:
            return self._err("BENEFICIAL_OWNERSHIP_REQUIRED",
                             f"Customer {customer_id} is a legal entity without captured beneficial ownership.",
                             "customer_id", "31 CFR 1010.230")
        open_hit = self._customer_has_open_hit_with_type(customer_id)
        if open_hit is not None:
            return self._err("OFAC_OPEN_HIT",
                             f"Customer {customer_id} has an open OFAC hit {open_hit.hit_id}; adjudicate before transacting.",
                             "customer_id", "31 CFR 1010.220")

        mi_log_required = (
            txn_type == "cash_purchase_monetary_instrument"
            and profile.monetary_instrument_log_min_usd <= amount_usd < profile.monetary_instrument_log_max_usd
        )
        travel_rule_required = amount_usd >= profile.travel_rule_threshold_usd
        ctr_eligible = txn_type in ("cash_in", "cash_out", "cash_purchase_monetary_instrument", "foreign_exchange")

        txn_id = self._next_txn_id()
        txn = CashTransaction(
            cash_txn_id=txn_id,
            customer_id=customer_id,
            txn_type=txn_type,
            amount_usd=amount_usd,
            currency=currency,
            effective_date=effective_date,
            method=method,
            monetary_instrument_log_required=mi_log_required,
            travel_rule_required=travel_rule_required,
            ctr_eligible=ctr_eligible,
            status="recorded",
        )
        self.config.cash_transactions[txn_id] = txn

        hit = self._screen_and_create_hit("cash_transaction", txn_id, customer.legal_name, "31 CFR 1010.220")
        if hit is not None:
            txn.ofac_frozen = True

        self._apply_scenario_alert(customer_id, txn_type, amount_usd, effective_date, self._today())

        result = {"object": "cash_transaction", **txn.model_dump()}
        if hit is not None:
            result["ofac_hit"] = {"object": "ofac_screening_hit", **hit.model_dump()}
        return result

    @tool
    def list_cash_transactions(self, customer_id: Optional[str] = None, date_from: Optional[str] = None,
                               date_to: Optional[str] = None, txn_type: Optional[str] = None,
                               cursor: Optional[str] = None, limit: int = 25) -> dict:
        """Read the cash ledger.

        Args:
            customer_id: Filter by customer.
            date_from: Show transactions on/after this date.
            date_to: Show transactions on/before this date.
            txn_type: Filter by transaction type.
            cursor: Pagination cursor.
            limit: Page size.

        Returns:
            Paginated list of cash transactions.
        """
        rows = []
        for t in self.config.cash_transactions.values():
            d = t.model_dump()
            if customer_id is not None and d["customer_id"] != customer_id:
                continue
            if date_from is not None and d["effective_date"] < date_from:
                continue
            if date_to is not None and d["effective_date"] > date_to:
                continue
            if txn_type is not None and d["txn_type"] != txn_type:
                continue
            rows.append(d)
        rows.sort(key=lambda r: (r["effective_date"], r["cash_txn_id"]))
        return self._paginate(rows, "cash_txn_id", cursor, limit)

    # ---------- aggregation & CTR ----------

    @tool
    def compute_daily_aggregate(self, customer_id: str, aggregate_date: str) -> dict:
        """Aggregate same-day same-customer cash activity (31 CFR 1010.311).

        Args:
            customer_id: Customer to aggregate.
            aggregate_date: Business date of the aggregation.

        Returns:
            The computed daily aggregate.
        """
        customer = self.config.customers.get(customer_id)
        if customer is None:
            return self._err("CUSTOMER_NOT_FOUND", f"Customer {customer_id} does not exist.",
                             "customer_id", "31 CFR 1010.311")
        try:
            _parse_date(aggregate_date)
        except ValueError:
            return self._err("INVALID_DATE", f"aggregate_date {aggregate_date} is not a valid date.",
                             "aggregate_date", "31 CFR 1010.311")

        eligible = [
            t for t in self.config.cash_transactions.values()
            if t.customer_id == customer_id
            and t.effective_date == aggregate_date
            and t.ctr_eligible
            and not t.ofac_frozen
        ]
        eligible.sort(key=lambda t: t.cash_txn_id)
        total = sum(t.amount_usd for t in eligible)
        txn_ids = [t.cash_txn_id for t in eligible]

        existing = None
        for agg in self.config.daily_aggregates.values():
            if agg.customer_id == customer_id and agg.aggregate_date == aggregate_date:
                existing = agg
                break

        result = "ctr_required" if total > self.config.msb_profile.ctr_threshold_usd else "below_threshold"
        today = self._today()
        if existing is not None:
            existing.transaction_ids = txn_ids
            existing.aggregate_amount_usd = total
            existing.result = result
            existing.computed_at = today
            return {"object": "daily_aggregate", **existing.model_dump()}
        agg = DailyAggregate(
            aggregate_id=self._next_aggregate_id(),
            customer_id=customer_id,
            aggregate_date=aggregate_date,
            aggregate_amount_usd=total,
            transaction_ids=txn_ids,
            result=result,
            computed_at=today,
        )
        self.config.daily_aggregates[agg.aggregate_id] = agg
        return {"object": "daily_aggregate", **agg.model_dump()}

    @tool
    def create_ctr(self, aggregate_id: str) -> dict:
        """Draft a Form 112 CTR from a ctr_required DailyAggregate.

        Args:
            aggregate_id: The ctr_required daily aggregate to file a CTR for.

        Returns:
            The draft CTR.
        """
        profile = self.config.msb_profile
        agg = self.config.daily_aggregates.get(aggregate_id)
        if agg is None:
            return self._err("AGGREGATE_NOT_FOUND", f"Aggregate {aggregate_id} does not exist.",
                             "aggregate_id", "31 CFR 1010.311")
        if agg.result != "ctr_required":
            return self._err("AGGREGATION_TOO_LOW",
                             f"Aggregate {aggregate_id} is ${agg.aggregate_amount_usd:,.0f}, below the ${profile.ctr_threshold_usd:,} CTR threshold.",
                             "aggregate_id", "31 CFR 1010.311")
        if agg.ctr_id is not None:
            return self._err("CTR_ALREADY_FILED",
                             f"A CTR already exists for aggregate {aggregate_id}.",
                             "aggregate_id", "31 CFR 1010.306")

        customer = self.config.customers.get(agg.customer_id)
        txn_types = set()
        for tid in agg.transaction_ids:
            t = self.config.cash_transactions.get(tid)
            if t is not None:
                txn_types.add(t.txn_type)
        txn_type_map = {
            "cash_in": "DEPOSIT",
            "cash_out": "WITHDRAWAL",
            "cash_purchase_monetary_instrument": "CASH_PURCHASE",
            "foreign_exchange": "EXCHANGE",
        }
        mapped = [txn_type_map.get(tt) for tt in txn_types if txn_type_map.get(tt)]
        transaction_type = mapped[0] if mapped else "OTHER"

        ctr_customers = []
        if customer is not None:
            ctr_customers.append(CTRCustomer(
                name=customer.legal_name,
                tin_masked=customer.tin_masked,
                id_type=customer.id_document_type,
            ))

        ctr_id = self._next_ctr_id()
        due_date = _add_days(agg.aggregate_date, profile.ctr_filing_days)
        ctr = CurrencyTransactionReport(
            ctr_id=ctr_id,
            customers=ctr_customers,
            transaction_date=agg.aggregate_date,
            aggregate_amount_usd=agg.aggregate_amount_usd,
            multiple_transactions=len(agg.transaction_ids) > 1,
            currency="USD",
            transaction_type=transaction_type,
            status="draft",
            due_date=due_date,
            filer_name=profile.msb_name,
            filer_id=profile.finCen_msb_registration_number,
        )
        self.config.ctrs[ctr_id] = ctr
        agg.ctr_id = ctr_id
        for tid in agg.transaction_ids:
            t = self.config.cash_transactions.get(tid)
            if t is not None:
                t.status = "aggregated"
                t.ctr_id = ctr_id
        return {"object": "currency_transaction_report", **ctr.model_dump()}

    @tool
    def update_ctr(self, ctr_id: str, customers: Optional[List] = None,
                   transaction_type: Optional[str] = None) -> dict:
        """Amend a draft Form 112 CTR before filing.

        Args:
            ctr_id: The draft CTR to amend.
            customers: Updated nested customer list.
            transaction_type: Updated transaction type.

        Returns:
            The updated draft CTR.
        """
        ctr = self.config.ctrs.get(ctr_id)
        if ctr is None:
            return self._err("CTR_NOT_FOUND", f"CTR {ctr_id} does not exist.",
                             "ctr_id", "31 CFR 1010.306")
        if ctr.status == "filed":
            return self._err("CTR_ALREADY_FILED",
                             f"CTR {ctr_id} has already been filed and cannot be amended.",
                             "ctr_id", "31 CFR 1010.306")
        if transaction_type is not None and transaction_type not in CTR_TRANSACTION_TYPES:
            return self._err("INVALID_TRANSACTION_TYPE",
                             f"transaction_type must be one of {CTR_TRANSACTION_TYPES}.",
                             "transaction_type", "31 CFR 1010.306")
        if customers is not None:
            for c in customers:
                if not isinstance(c, dict) or not isinstance(c.get("name"), str):
                    return self._err("INVALID_CUSTOMER",
                                     "each customer entry must be a dict with a name.",
                                     "customers", "31 CFR 1010.306")
        if transaction_type is not None:
            ctr.transaction_type = transaction_type
        if customers is not None:
            new_customers = []
            for c in customers:
                new_customers.append(CTRCustomer(
                    name=c.get("name", ""),
                    tin_masked=c.get("tin_masked", ""),
                    id_type=c.get("id_type", ""),
                    address=c.get("address"),
                ))
            ctr.customers = new_customers
        return {"object": "currency_transaction_report", **ctr.model_dump()}

    @tool
    def file_ctr(self, ctr_id: str) -> dict:
        """Submit the Form 112 to FinCEN (terminal).

        Args:
            ctr_id: The draft CTR to file.

        Returns:
            The filed CTR with BSA confirmation.
        """
        profile = self.config.msb_profile
        ctr = self.config.ctrs.get(ctr_id)
        if ctr is None:
            return self._err("CTR_NOT_FOUND", f"CTR {ctr_id} does not exist.",
                             "ctr_id", "31 CFR 1010.306")
        if ctr.status == "filed":
            return self._err("CTR_ALREADY_FILED", f"CTR {ctr_id} has already been filed.",
                             "ctr_id", "31 CFR 1010.306")
        today = self._today()
        bsa_id = self._generate_bsa_id()
        ctr.status = "filed"
        ctr.filed_at = today
        ctr.bsa_id = bsa_id
        ctr.retained_until = _add_days(today, profile.record_retention_years * 365)
        for agg in self.config.daily_aggregates.values():
            if agg.ctr_id == ctr_id:
                for tid in agg.transaction_ids:
                    t = self.config.cash_transactions.get(tid)
                    if t is not None:
                        t.status = "reported"
        return {"object": "currency_transaction_report", **ctr.model_dump()}

    @tool
    def list_ctrs(self, status: Optional[str] = None, date_from: Optional[str] = None,
                  date_to: Optional[str] = None, cursor: Optional[str] = None, limit: int = 25) -> dict:
        """Audit the CTR ledger.

        Args:
            status: Filter by draft | filed.
            date_from: Show CTRs with transaction_date on/after.
            date_to: Show CTRs with transaction_date on/before.
            cursor: Pagination cursor.
            limit: Page size.

        Returns:
            Paginated list of CTRs.
        """
        rows = []
        for ctr in self.config.ctrs.values():
            d = ctr.model_dump()
            if status is not None and d["status"] != status:
                continue
            if date_from is not None and d["transaction_date"] < date_from:
                continue
            if date_to is not None and d["transaction_date"] > date_to:
                continue
            rows.append(d)
        rows.sort(key=lambda r: r["ctr_id"])
        return self._paginate(rows, "ctr_id", cursor, limit)

    @tool
    def get_ctr(self, ctr_id: str) -> dict:
        """Verify a CTR filing.

        Args:
            ctr_id: CTR to retrieve.

        Returns:
            The CTR record.
        """
        ctr = self.config.ctrs.get(ctr_id)
        if ctr is None:
            return self._err("CTR_NOT_FOUND", f"CTR {ctr_id} does not exist.",
                             "ctr_id", "31 CFR 1010.306")
        return {"object": "currency_transaction_report", **ctr.model_dump()}

    # ---------- monetary instrument log ----------

    @tool
    def log_monetary_instrument(self, cash_txn_id: str, instrument_type: str,
                                instrument_serial_masked: str, payee_name: str, payee_address: str) -> dict:
        """Record a $3,000-$10,000 cash monetary-instrument purchase into the retained log.

        Args:
            cash_txn_id: The source cash purchase transaction.
            instrument_type: From mil_instrument_types.
            instrument_serial_masked: Masked serial number.
            payee_name: Payee name.
            payee_address: Payee address.

        Returns:
            The created monetary instrument log record.
        """
        profile = self.config.msb_profile
        txn = self.config.cash_transactions.get(cash_txn_id)
        if txn is None:
            return self._err("CASH_TXN_NOT_FOUND", f"Cash transaction {cash_txn_id} does not exist.",
                             "cash_txn_id", "31 CFR 1022.410(b)")
        if txn.txn_type != "cash_purchase_monetary_instrument":
            return self._err("NOT_MONETARY_INSTRUMENT_PURCHASE",
                             f"Transaction {cash_txn_id} is not a monetary instrument purchase.",
                             "cash_txn_id", "31 CFR 1022.410(b)")
        if instrument_type not in MIL_INSTRUMENT_TYPES:
            return self._err("INVALID_INSTRUMENT_TYPE",
                             f"instrument_type must be one of {MIL_INSTRUMENT_TYPES}.",
                             "instrument_type", "31 CFR 1022.410(b)")
        if not (profile.monetary_instrument_log_min_usd <= txn.amount_usd < profile.monetary_instrument_log_max_usd):
            if txn.amount_usd >= profile.monetary_instrument_log_max_usd:
                return self._err("AMOUNT_OUT_OF_RANGE",
                                 "Monetary instrument sales at or above $10,000 must be reported via the CTR path, not the log.",
                                 "cash_txn_id", "31 CFR 1022.410(b)")
            return self._err("AMOUNT_OUT_OF_RANGE",
                             "Monetary instrument purchases below $3,000 do not require a log entry.",
                             "cash_txn_id", "31 CFR 1022.410(b)")

        customer = self.config.customers.get(txn.customer_id)
        if customer is None or customer.status != "active":
            return self._err("CUSTOMER_BLOCKED",
                             f"Customer {txn.customer_id} is not active; cannot log the purchase.",
                             "customer_id", "31 CFR 1022.410(b)")

        today = self._today()
        mil = MonetaryInstrumentLog(
            mil_id=self._next_mil_id(),
            customer_id=txn.customer_id,
            instrument_type=instrument_type,
            instrument_serial_masked=instrument_serial_masked,
            amount_usd=txn.amount_usd,
            purchase_date=today,
            payee_name=payee_name,
            payee_address=payee_address,
            retained_until=_add_days(today, profile.record_retention_years * 365),
            status="logged",
        )
        self.config.mils[mil.mil_id] = mil
        return {"object": "monetary_instrument_log", **mil.model_dump()}

    @tool
    def list_monetary_instrument_logs(self, customer_id: Optional[str] = None,
                                      date_from: Optional[str] = None, date_to: Optional[str] = None,
                                      cursor: Optional[str] = None, limit: int = 25) -> dict:
        """Read back the retained monetary instrument log.

        Args:
            customer_id: Filter by customer.
            date_from: Show log entries with purchase_date on/after.
            date_to: Show log entries with purchase_date on/before.
            cursor: Pagination cursor.
            limit: Page size.

        Returns:
            Paginated list of monetary instrument logs.
        """
        rows = []
        for m in self.config.mils.values():
            d = m.model_dump()
            if customer_id is not None and d["customer_id"] != customer_id:
                continue
            if date_from is not None and d["purchase_date"] < date_from:
                continue
            if date_to is not None and d["purchase_date"] > date_to:
                continue
            rows.append(d)
        rows.sort(key=lambda r: r["mil_id"])
        return self._paginate(rows, "mil_id", cursor, limit)

    # ---------- monitoring alerts & SAR ----------

    @tool
    def list_monitoring_alerts(self, status: Optional[str] = None, customer_id: Optional[str] = None,
                               cursor: Optional[str] = None, limit: int = 25) -> dict:
        """Read the monitoring alert queue.

        Args:
            status: Filter by open | filed | cleared.
            customer_id: Filter by customer.
            cursor: Pagination cursor.
            limit: Page size.

        Returns:
            Paginated list of monitoring alerts.
        """
        rows = []
        for a in self.config.monitoring_alerts.values():
            d = a.model_dump()
            if status is not None and d["status"] != status:
                continue
            if customer_id is not None and d["customer_id"] != customer_id:
                continue
            rows.append(d)
        rows.sort(key=lambda r: r["alert_id"])
        return self._paginate(rows, "alert_id", cursor, limit)

    @tool
    def review_monitoring_alert(self, alert_id: str, decision: str, reviewed_by: str,
                                activity_types: Optional[List] = None,
                                character_of_activity: Optional[str] = None) -> dict:
        """Review a detected alert: clear it or open a SAR.

        Args:
            alert_id: The open alert to review.
            decision: clear | file_sar.
            reviewed_by: Officer reviewing.
            activity_types: SAR activity types (Part V) when filing.
            character_of_activity: SAR character code (Part VI) when filing.

        Returns:
            The updated alert and (when filing) the created SAR.
        """
        profile = self.config.msb_profile
        alert = self.config.monitoring_alerts.get(alert_id)
        if alert is None:
            return self._err("ALERT_NOT_FOUND", f"Alert {alert_id} does not exist.",
                             "alert_id", "31 CFR 1022.320")
        if alert.status != "open":
            return self._err("ALERT_NOT_OPEN", f"Alert {alert_id} has already been reviewed.",
                             "alert_id", "31 CFR 1022.320")
        if decision not in ("clear", "file_sar"):
            return self._err("INVALID_DECISION", "decision must be clear | file_sar.",
                             "decision", "31 CFR 1022.320")

        customer = self.config.customers.get(alert.customer_id)
        if decision == "clear":
            alert.status = "cleared"
            alert.reviewed_by = reviewed_by
            return {"object": "monitoring_alert", **alert.model_dump()}

        if not activity_types:
            return self._err("SAR_ACTIVITY_TYPES_REQUIRED",
                             "activity_types are required when filing a SAR.",
                             "activity_types", "31 CFR 1022.320")
        for at in activity_types:
            if at not in SAR_ACTIVITY_TYPES:
                return self._err("INVALID_ACTIVITY_TYPE",
                                 f"activity_types must be from {SAR_ACTIVITY_TYPES}.",
                                 "activity_types", "31 CFR 1022.320")
        if character_of_activity not in SAR_CHARACTER_CODES:
            return self._err("INVALID_CHARACTER_CODE",
                             f"character_of_activity must be from {SAR_CHARACTER_CODES}.",
                             "character_of_activity", "31 CFR 1022.320")

        detection_date = alert.detected_date
        due_date = _add_days(detection_date, profile.sar_detection_days)
        subject_name = customer.legal_name if customer else alert.customer_id
        sar = SuspiciousActivityReport(
            sar_id=self._next_sar_id(),
            filing_type="initial",
            subject=SARSubject(
                name_masked=_mask_name(subject_name),
                id_masked=customer.id_number_masked if customer else None,
                customer_id=alert.customer_id,
            ),
            activity_types=list(activity_types),
            character_of_activity=character_of_activity,
            amounts=Amounts(currency="USD", amount=alert.amount_usd, type="CASH"),
            transaction_date_range=DateRange(
                start=_add_days(detection_date, -30),
                end=detection_date,
            ),
            narrative_text_ref=f"narr_{self.config.sar_seq:02d}",
            detection_date=detection_date,
            status="open",
            filing_due_date=due_date,
        )
        self.config.sars[sar.sar_id] = sar
        alert.status = "filed"
        alert.sar_id = sar.sar_id
        alert.reviewed_by = reviewed_by
        return {"object": "monitoring_alert", **alert.model_dump(),
                "sar": {"object": "suspicious_activity_report", **sar.model_dump()}}

    @tool
    def create_sar(self, subject_customer_id: str, activity_types: List, character_of_activity: str,
                   amount_usd: float, detected_date: str, filing_type: str = "initial") -> dict:
        """Open a SAR directly (used when no alert exists).

        Args:
            subject_customer_id: Subject customer.
            activity_types: SAR activity types (Part V).
            character_of_activity: SAR character code (Part VI).
            amount_usd: Suspicious amount in USD.
            detected_date: Detection date (SAR clock starts here).
            filing_type: initial | corrective | joint.

        Returns:
            The created SAR.
        """
        profile = self.config.msb_profile
        customer = self.config.customers.get(subject_customer_id)
        if customer is None:
            return self._err("CUSTOMER_NOT_FOUND", f"Customer {subject_customer_id} does not exist.",
                             "subject_customer_id", "31 CFR 1022.320")
        if amount_usd < 0:
            return self._err("INVALID_AMOUNT", "amount_usd must be non-negative.",
                             "amount_usd", "31 CFR 1022.320")
        for at in activity_types:
            if at not in SAR_ACTIVITY_TYPES:
                return self._err("INVALID_ACTIVITY_TYPE",
                                 f"activity_types must be from {SAR_ACTIVITY_TYPES}.",
                                 "activity_types", "31 CFR 1022.320")
        if character_of_activity not in SAR_CHARACTER_CODES:
            return self._err("INVALID_CHARACTER_CODE",
                             f"character_of_activity must be from {SAR_CHARACTER_CODES}.",
                             "character_of_activity", "31 CFR 1022.320")
        if filing_type not in ("initial", "corrective", "joint"):
            return self._err("INVALID_FILING_TYPE", "filing_type must be initial | corrective | joint.",
                             "filing_type", "31 CFR 1022.320")
        try:
            _parse_date(detected_date)
        except ValueError:
            return self._err("INVALID_DATE", f"detected_date {detected_date} is not a valid date.",
                             "detected_date", "31 CFR 1022.320")

        due_date = _add_days(detected_date, profile.sar_detection_days)
        sar = SuspiciousActivityReport(
            sar_id=self._next_sar_id(),
            filing_type=filing_type,
            subject=SARSubject(
                name_masked=_mask_name(customer.legal_name),
                id_masked=customer.id_number_masked,
                customer_id=subject_customer_id,
            ),
            activity_types=list(activity_types),
            character_of_activity=character_of_activity,
            amounts=Amounts(currency="USD", amount=amount_usd, type="CASH"),
            transaction_date_range=DateRange(start=_add_days(detected_date, -30), end=detected_date),
            narrative_text_ref=f"narr_{self.config.sar_seq:02d}",
            detection_date=detected_date,
            status="open",
            filing_due_date=due_date,
        )
        self.config.sars[sar.sar_id] = sar
        return {"object": "suspicious_activity_report", **sar.model_dump()}

    @tool
    def extend_sar(self, sar_id: str, extension_type: str) -> dict:
        """Extend the SAR filing clock.

        Args:
            sar_id: The open SAR to extend.
            extension_type: no_suspect | ongoing.

        Returns:
            The updated SAR.
        """
        profile = self.config.msb_profile
        sar = self.config.sars.get(sar_id)
        if sar is None:
            return self._err("SAR_NOT_FOUND", f"SAR {sar_id} does not exist.",
                             "sar_id", "31 CFR 1022.320")
        if sar.status == "filed":
            return self._err("SAR_ALREADY_FILED", f"SAR {sar_id} has already been filed and cannot be withdrawn.",
                             "sar_id", "31 CFR 1022.320")
        if extension_type not in ("no_suspect", "ongoing"):
            return self._err("SAR_OUTSIDE_EXTENSION",
                             "extension_type must be no_suspect | ongoing.",
                             "extension_type", "31 CFR 1022.320")
        if extension_type == "no_suspect":
            if sar.status == "extended":
                return self._err("SAR_OUTSIDE_EXTENSION",
                                 f"SAR {sar_id} is already extended.",
                                 "extension_type", "31 CFR 1022.320")
            sar.extension_type = "no_suspect"
            sar.extended_due_date = _add_days(sar.detection_date, profile.sar_detection_days + profile.sar_no_suspect_extension_days)
            sar.status = "extended"
        else:  # ongoing
            if sar.extension_type != "no_suspect":
                return self._err("SAR_OUTSIDE_EXTENSION",
                                 "Ongoing extension requires a prior no_suspect extension.",
                                 "extension_type", "31 CFR 1022.320")
            sar.extension_type = "ongoing"
            sar.extended_due_date = _add_days(sar.detection_date, profile.sar_detection_days + profile.sar_no_suspect_extension_days + profile.sar_ongoing_extension_days)
            sar.status = "extended"
        return {"object": "suspicious_activity_report", **sar.model_dump()}

    @tool
    def file_sar(self, sar_id: str) -> dict:
        """File the Form 111 SAR (terminal).

        Args:
            sar_id: The open/extended SAR to file.

        Returns:
            The filed SAR with FinCEN control number.
        """
        profile = self.config.msb_profile
        sar = self.config.sars.get(sar_id)
        if sar is None:
            return self._err("SAR_NOT_FOUND", f"SAR {sar_id} does not exist.",
                             "sar_id", "31 CFR 1022.320")
        if sar.status == "filed":
            return self._err("SAR_ALREADY_FILED", f"SAR {sar_id} has already been filed and cannot be withdrawn.",
                             "sar_id", "31 CFR 1022.320")
        today = self._today()
        self.config.control_seq += 1
        sar.status = "filed"
        sar.filed_at = today
        sar.fincen_control_number = self._generate_control_number()
        sar.retained_until = _add_days(today, profile.record_retention_years * 365)
        return {"object": "suspicious_activity_report", **sar.model_dump()}

    @tool
    def list_sars(self, status: Optional[str] = None, customer_id: Optional[str] = None,
                  cursor: Optional[str] = None, limit: int = 25) -> dict:
        """Audit the SAR ledger.

        Args:
            status: Filter by open | extended | filed.
            customer_id: Filter by subject customer.
            cursor: Pagination cursor.
            limit: Page size.

        Returns:
            Paginated list of SARs.
        """
        rows = []
        for sar in self.config.sars.values():
            d = sar.model_dump()
            if status is not None and d["status"] != status:
                continue
            if customer_id is not None and d["subject"].get("customer_id") != customer_id:
                continue
            rows.append(d)
        rows.sort(key=lambda r: r["sar_id"])
        return self._paginate(rows, "sar_id", cursor, limit)

    @tool
    def get_sar(self, sar_id: str) -> dict:
        """Inspect a SAR.

        Args:
            sar_id: SAR to retrieve.

        Returns:
            The SAR record.
        """
        sar = self.config.sars.get(sar_id)
        if sar is None:
            return self._err("SAR_NOT_FOUND", f"SAR {sar_id} does not exist.",
                             "sar_id", "31 CFR 1022.320")
        return {"object": "suspicious_activity_report", **sar.model_dump()}

    # ---------- 314(a) ----------

    @tool
    def receive_314a_request(self, fincen_notice_number: str, received_date: str,
                             expedited: bool = False, subject_keywords: Optional[List] = None) -> dict:
        """Accept an inbound FinCEN 314(a) notice.

        Args:
            fincen_notice_number: FinCEN notice number.
            received_date: Date the notice was served.
            expedited: True -> response due within 24 hours.
            subject_keywords: Names/IDs to search records against.

        Returns:
            The created 314(a) request.
        """
        try:
            _parse_date(received_date)
        except ValueError:
            return self._err("INVALID_DATE", f"received_date {received_date} is not a valid date.",
                             "received_date", "31 CFR 1010.520")
        if subject_keywords is None:
            subject_keywords = []
        if expedited:
            response_due_at = _add_days(received_date, 1)
        else:
            response_due_at = _add_days(received_date, 14)
        req = A314aRequest(
            request_id=self._next_request_id(),
            fincen_notice_number=fincen_notice_number,
            received_date=received_date,
            expedited=expedited,
            subject_keywords=list(subject_keywords),
            status="received",
            response_due_at=response_due_at,
        )
        self.config.a314a_requests[req.request_id] = req
        return {"object": "314a_request", **req.model_dump()}

    @tool
    def respond_314a_request(self, request_id: str, matched_records: Optional[List] = None) -> dict:
        """Search records and transmit the consolidated 314(a) response.

        Args:
            request_id: The 314(a) request to respond to.
            matched_records: Optional list of matched record IDs/summaries.

        Returns:
            The updated 314(a) request.
        """
        req = self.config.a314a_requests.get(request_id)
        if req is None:
            return self._err("314A_NOT_FOUND", f"Request {request_id} does not exist.",
                             "request_id", "31 CFR 1010.520")
        if req.status == "responded":
            return self._err("314A_ALREADY_RESPONDED", f"Request {request_id} has already been responded.",
                             "request_id", "31 CFR 1010.520")
        today = self._today()
        if matched_records:
            names = []
            for rec in matched_records:
                if isinstance(rec, dict):
                    nm = rec.get("name", "")
                    names.append(_mask_name(nm) if nm else str(rec.get("id", "")))
                else:
                    names.append(str(rec))
            summary = f"Matched {len(matched_records)} record(s): " + "; ".join(names) + "."
        else:
            summary = "No records found."
        req.status = "responded"
        req.responded_at = today
        req.response_summary = summary
        return {"object": "314a_request", **req.model_dump()}

    @tool
    def list_314a_requests(self, status: Optional[str] = None, cursor: Optional[str] = None,
                           limit: int = 25) -> dict:
        """Read the 314(a) response queue.

        Args:
            status: Filter by received | searched | responded.
            cursor: Pagination cursor.
            limit: Page size.

        Returns:
            Paginated list of 314(a) requests.
        """
        rows = []
        for r in self.config.a314a_requests.values():
            d = r.model_dump()
            if status is not None and d["status"] != status:
                continue
            rows.append(d)
        rows.sort(key=lambda r: r["request_id"])
        return self._paginate(rows, "request_id", cursor, limit)

    # ---------- deadlines & compliance ----------

    def _deadlines(self) -> List[dict]:
        """Compute all derived deadline rows against today (no state change)."""
        today = self._today()
        rows = []
        today_d = _parse_date(today)
        for ctr in self.config.ctrs.values():
            if ctr.status == "draft":
                due_d = _parse_date(ctr.due_date)
                days = (due_d - today_d).days
                status = "overdue" if days < 0 else "pending"
                rows.append({
                    "deadline_id": f"dl_ctr_{ctr.ctr_id}",
                    "kind": "ctr_filing",
                    "subject_type": "currency_transaction_report",
                    "subject_id": ctr.ctr_id,
                    "obligation": f"File FinCEN Form 112 (CTR {ctr.ctr_id})",
                    "basis_at": ctr.transaction_date,
                    "due_at": ctr.due_date,
                    "days_remaining": days,
                    "status": status,
                    "consequence": "BSA civil penalty",
                    "regulation": "31 CFR 1010.306",
                })
        for sar in self.config.sars.values():
            if sar.status in ("open", "extended"):
                due = sar.extended_due_date or sar.filing_due_date
                due_d = _parse_date(due)
                days = (due_d - today_d).days
                status = "overdue" if days < 0 else "pending"
                rows.append({
                    "deadline_id": f"dl_sar_{sar.sar_id}",
                    "kind": "sar_filing",
                    "subject_type": "suspicious_activity_report",
                    "subject_id": sar.sar_id,
                    "obligation": f"File FinCEN Form 111 (SAR {sar.sar_id})",
                    "basis_at": sar.detection_date,
                    "due_at": due,
                    "days_remaining": days,
                    "status": status,
                    "consequence": "BSA civil penalty",
                    "regulation": "31 CFR 1022.320",
                })
        for req in self.config.a314a_requests.values():
            if req.status != "responded":
                due_d = _parse_date(req.response_due_at)
                days = (due_d - today_d).days
                status = "overdue" if days < 0 else "pending"
                rows.append({
                    "deadline_id": f"dl_314a_{req.request_id}",
                    "kind": "314a_response",
                    "subject_type": "314a_request",
                    "subject_id": req.request_id,
                    "obligation": f"Respond to FinCEN 314(a) notice {req.fincen_notice_number}",
                    "basis_at": req.received_date,
                    "due_at": req.response_due_at,
                    "days_remaining": days,
                    "status": status,
                    "consequence": "BSA civil penalty",
                    "regulation": "31 CFR 1010.520",
                })
        for hit in self.config.ofac_hits.values():
            if hit.status == "open":
                rows.append({
                    "deadline_id": f"dl_ofac_{hit.hit_id}",
                    "kind": "ofac_hit_aging",
                    "subject_type": "ofac_screening_hit",
                    "subject_id": hit.hit_id,
                    "obligation": f"Adjudicate OFAC hit for {hit.subject_type} {hit.subject_id}",
                    "basis_at": today,
                    "due_at": today,
                    "days_remaining": 0,
                    "status": "pending",
                    "consequence": "Continued sanctions exposure",
                    "regulation": "31 CFR 1010.220",
                })
        for ctr in self.config.ctrs.values():
            if ctr.status == "filed" and ctr.retained_until:
                due_d = _parse_date(ctr.retained_until)
                days = (due_d - today_d).days
                status = "satisfied" if days >= 0 else "overdue"
                rows.append({
                    "deadline_id": f"dl_ret_ctr_{ctr.ctr_id}",
                    "kind": "retention",
                    "subject_type": "currency_transaction_report",
                    "subject_id": ctr.ctr_id,
                    "obligation": f"Retain CTR {ctr.ctr_id} records",
                    "basis_at": ctr.filed_at,
                    "due_at": ctr.retained_until,
                    "days_remaining": days,
                    "status": status,
                    "consequence": "Record-keeping violation",
                    "regulation": "31 CFR 1010.430",
                })
        for sar in self.config.sars.values():
            if sar.status == "filed" and sar.retained_until:
                due_d = _parse_date(sar.retained_until)
                days = (due_d - today_d).days
                status = "satisfied" if days >= 0 else "overdue"
                rows.append({
                    "deadline_id": f"dl_ret_sar_{sar.sar_id}",
                    "kind": "retention",
                    "subject_type": "suspicious_activity_report",
                    "subject_id": sar.sar_id,
                    "obligation": f"Retain SAR {sar.sar_id} supporting records",
                    "basis_at": sar.filed_at,
                    "due_at": sar.retained_until,
                    "days_remaining": days,
                    "status": status,
                    "consequence": "Record-keeping violation",
                    "regulation": "31 CFR 1010.430",
                })
        for mil in self.config.mils.values():
            due_d = _parse_date(mil.retained_until)
            days = (due_d - today_d).days
            status = "satisfied" if days >= 0 else "overdue"
            rows.append({
                "deadline_id": f"dl_ret_mil_{mil.mil_id}",
                "kind": "retention",
                "subject_type": "monetary_instrument_log",
                "subject_id": mil.mil_id,
                "obligation": f"Retain monetary instrument log {mil.mil_id}",
                "basis_at": mil.purchase_date,
                "due_at": mil.retained_until,
                "days_remaining": days,
                "status": status,
                "consequence": "Record-keeping violation",
                "regulation": "31 CFR 1010.430",
            })
        rows.sort(key=lambda r: r["due_at"])
        return rows

    @tool
    def list_deadlines(self, status: Optional[str] = None, kind: Optional[str] = None,
                       cursor: Optional[str] = None, limit: int = 50) -> dict:
        """Inventory every derived dated obligation.

        Args:
            status: Filter by pending | overdue | satisfied.
            kind: Filter by ctr_filing | sar_filing | 314a_response | ofac_hit_aging | retention.
            cursor: Pagination cursor.
            limit: Page size.

        Returns:
            Paginated list of deadlines.
        """
        rows = self._deadlines()
        if status is not None:
            rows = [r for r in rows if r["status"] == status]
        if kind is not None:
            rows = [r for r in rows if r["kind"] == kind]
        rows.sort(key=lambda r: r["due_at"])
        return self._paginate(rows, "deadline_id", cursor, limit)

    @tool
    def check_compliance(self) -> dict:
        """Audit gate sweeping CTR/SAR/314(a)/OFAC/retention completeness.

        Returns:
            A compliance report with per-obligation status and citations.
        """
        today = self._today()
        violations = []
        today_d = _parse_date(today)

        ctr_complete = True
        for agg in self.config.daily_aggregates.values():
            if agg.result == "ctr_required":
                ctr = self.config.ctrs.get(agg.ctr_id) if agg.ctr_id else None
                if ctr is None or ctr.status != "filed":
                    ctr_complete = False
                    violations.append(
                        f"CTR required for aggregate {agg.aggregate_id} (customer {agg.customer_id}, "
                        f"${agg.aggregate_amount_usd:,.2f}) but not filed; 31 CFR 1010.311")

        open_alerts = [a for a in self.config.monitoring_alerts.values() if a.status == "open"]
        sar_complete = len(open_alerts) == 0
        for a in open_alerts:
            violations.append(
                f"Open monitoring alert {a.alert_id} (scenario {a.scenario_code}, customer {a.customer_id}) "
                f"unreviewed; 31 CFR 1022.320")
        for sar in self.config.sars.values():
            if sar.status in ("open", "extended"):
                due = sar.extended_due_date or sar.filing_due_date
                if _parse_date(due) < today_d:
                    violations.append(
                        f"SAR {sar.sar_id} filing overdue (due {due}); 31 CFR 1022.320")

        open_reqs = [r for r in self.config.a314a_requests.values() if r.status != "responded"]
        outstanding_314a = len(open_reqs)
        for r in open_reqs:
            if _parse_date(r.response_due_at) < today_d:
                violations.append(
                    f"314(a) request {r.request_id} response overdue (due {r.response_due_at}); 31 CFR 1010.520")

        ofac_hits_open = len([h for h in self.config.ofac_hits.values() if h.status == "open"])
        for h in self.config.ofac_hits.values():
            if h.status == "open":
                violations.append(
                    f"Open OFAC hit {h.hit_id} on {h.subject_type} {h.subject_id} unadjudicated; 31 CFR 1010.220")

        retention_complete = True
        for mil in self.config.mils.values():
            if _parse_date(mil.retained_until) < today_d:
                retention_complete = False
                violations.append(
                    f"Monetary instrument log {mil.mil_id} past retention period; 31 CFR 1010.430")

        report = ComplianceReport(
            summary=ComplianceSummary(
                ctr_complete=ctr_complete,
                sar_complete=sar_complete,
                ofac_hits_open=ofac_hits_open,
                retention_complete=retention_complete,
                outstanding_314a=outstanding_314a,
            ),
            violations=violations,
            as_of=today,
            citations={
                "ctr": "31 CFR 1010.306/1010.311",
                "sar": "31 CFR 1022.320",
                "314a": "31 CFR 1010.520",
                "ofac": "31 CFR 1010.220",
                "retention": "31 CFR 1010.430",
            },
        )
        return {"object": "compliance_report", **report.model_dump()}


def _mask_name(name: str) -> str:
    """Produce a masked subject name like 'M. ALFARO'."""
    parts = name.strip().split()
    if not parts:
        return name
    if len(parts) == 1:
        return parts[0][0] + "." if parts[0] else ""
    first = parts[0]
    last = parts[-1]
    if len(first) == 1:
        return f"{first}. {last}"
    return f"{first[0]}. {last}"


TOOL_CLASS = BSAComplianceDesk