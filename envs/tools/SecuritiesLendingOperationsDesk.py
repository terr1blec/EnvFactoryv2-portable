from __future__ import annotations

import json
from datetime import date, datetime, timedelta
from typing import Dict, List, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Database Schema
# ---------------------------------------------------------------------------


class DeskProfile(BaseModel):
    """Singleton desk identity and policy seed from which every derivation is computed."""
    desk_id: str = Field(default="SLD-0001", description="Unique desk identifier.")
    firm_name: str = Field(default="Meridian Prime Services", description="Desk legal name.")
    role: str = Field(default="AGENT_LENDER", description="AGENT_LENDER or PRINCIPAL.")
    gmsla_version: str = Field(default="2010", description="GMSLA version.")
    default_currency: str = Field(default="USD", description="Default currency.")
    valuation_currency: str = Field(default="USD", description="Valuation currency.")
    valuation_time: str = Field(default="16:00:00-05:00", description="SIFMA mark time.")
    interest_benchmark: str = Field(default="SOFR", description="Cash-collateral rebate benchmark.")
    benchmark_rate_bps: int = Field(default=532, description="SOFR proxy in basis points.")
    margin_ratios: Dict[str, str] = Field(default={
        "CASH": "100.00%",
        "GOV_DEBT": "102.00%",
        "EQUITY": "105.00%",
    }, description="Map of collateral type to margin ratio.")
    cash_collateral_loan_value_pct: str = Field(default="100.00%", description="Cash collateral loan value percentage.")
    min_margin_topup_amount_minor: int = Field(default=25000, ge=0, description="Floor under a margin top-up amount.")
    policy_windows: Dict[str, int] = Field(default={
        "manufactured_payment_settlement_days": 0,
        "return_settlement_days": 1,
        "margin_call_settlement_hours": 24,
        "buyin_dispute_days": 5,
        "recall_settlement_days": 1,
    }, description="Map of policy windows.")
    holiday_calendar: List[str] = Field(default=["2024-06-19", "2024-07-04"], description="SIFMA/US business-day calendar.")


class Instrument(BaseModel):
    """Lendable listed-equity reference record."""
    instrument_id: str = Field(..., description="Unique instrument id, ins_... format.")
    symbol: str = Field(..., description="Ticker symbol.")
    issuer: str = Field(..., description="Issuer legal name.")
    isin: str = Field(..., description="ISIN identifier.")
    cusip: str = Field(..., description="CUSIP identifier.")
    asset_class: str = Field(default="EQUITY", description="Asset class.")
    listed_exchange: str = Field(..., description="NASDAQ or NYSE.")
    lendable_status: str = Field(default="LENDABLE", description="LENDABLE or NOT_LENDABLE.")
    available_quantity: int = Field(..., ge=0, description="Shares available to lend.")
    demand_classification: str = Field(..., description="GC, BENCHMARK, or HTB.")
    fee_rate_bps: int = Field(..., description="Non-cash borrow fee in basis points.")
    rebate_rate_bps: int = Field(..., description="Cash-collateral rebate in basis points.")
    utilization_pct: int = Field(default=0, ge=0, description="Percentage of lendable inventory out on loan.")
    current_price_minor: int = Field(..., ge=0, description="Current price in USD cents.")
    price_currency: str = Field(default="USD", description="Price currency.")
    collateral_eligible: bool = Field(default=True, description="Whether the instrument can serve as collateral.")
    corporate_actions: List[str] = Field(default=[], description="IDs of associated corporate actions.")


class Counterparty(BaseModel):
    """Beneficial-owner lender, borrower, or custodian on the desk."""
    counterparty_id: str = Field(..., description="Unique id, cpy_... format.")
    name: str = Field(..., description="Counterparty legal name.")
    type: str = Field(..., description="BORROWER, LENDER_OWNER, or CUSTODIAN.")
    sector: str = Field(default="", description="Industry sector.")
    legal_entity: str = Field(default="", description="Legal entity identifier.")
    credit_rating: str = Field(default="AA-", description="S&P/Moody's rating.")
    agreement_type: str = Field(default="GMSLA_2010", description="GMSLA_2010 or MSLA.")
    agreement_date: str = Field(default="2020-01-01", description="Agreement effective date.")
    base_currency: str = Field(default="USD", description="Base currency.")
    default_margin_ratio: str = Field(default="105.00%", description="Applied when the loan does not override it.")
    sanctioned: bool = Field(default=False, description="Whether sanctioned.")
    status: str = Field(default="ACTIVE", description="ACTIVE or SUSPENDED.")


class CollateralPosition(BaseModel):
    """A tranche of posted collateral (cash or securities) securing a loan."""
    collateral_id: str = Field(..., description="Unique id, col_... format.")
    loan_id: str = Field(..., description="Parent loan id.")
    collateral_type: str = Field(..., description="CASH, GOV_DEBT, or EQUITY.")
    instrument_id: Optional[str] = Field(default=None, description="Non-cash instrument id.")
    quantity: int = Field(default=0, ge=0, description="Quantity for non-cash collateral.")
    unit_price_minor: int = Field(default=0, ge=0, description="Unit price in USD cents.")
    value_minor: int = Field(default=0, ge=0, description="Market value before haircut.")
    haircut_bps: int = Field(default=0, ge=0, description="Haircut in bp.")
    accounted_value_minor: int = Field(default=0, ge=0, description="Value after haircut.")
    margin_ratio: str = Field(default="100.00%", description="Ratio applied.")
    status: str = Field(default="POSTED", description="POSTED or RETURNED.")
    posted_at: str = Field(..., description="Posting timestamp.")


class Valuation(BaseModel):
    """Daily mark of the security and collateral legs on each Valuation Date."""
    valuation_id: str = Field(..., description="Unique id, val_... format.")
    loan_id: str = Field(..., description="Parent loan id.")
    valuation_date: str = Field(..., description="Date of the mark.")
    security_price_minor: int = Field(..., ge=0, description="Marked security price in USD cents.")
    security_value_minor: int = Field(..., ge=0, description="Marked security value.")
    collateral_value_minor: int = Field(..., ge=0, description="Marked collateral value.")
    margin_required_minor: int = Field(..., ge=0, description="Computed required margin.")
    margin_shortfall_minor: int = Field(default=0, description="Positive = under-collateralized.")
    status: str = Field(..., description="COLLATERAL_OK, UNDER_COLLATERALIZED, or OVER_COLLATERALIZED.")
    created_at: str = Field(..., description="Creation timestamp.")


class MarginCall(BaseModel):
    """A demand to top up (or instruction to return) variation margin."""
    margin_call_id: str = Field(..., description="Unique id, mcl_... format.")
    loan_id: str = Field(..., description="Parent loan id.")
    valuation_date: str = Field(..., description="Date the shortfall was identified.")
    amount_due_minor: int = Field(..., ge=0, description="Amount demanded.")
    amount_covered_minor: int = Field(default=0, ge=0, description="Amount covered on response.")
    amount_uncovered_minor: int = Field(default=0, ge=0, description="Remaining uncovered shortfall.")
    status: str = Field(default="ISSUED", description="ISSUED, COVERED, or DEFAULTED.")
    issue_time: str = Field(..., description="Time the call was issued.")
    due_by: str = Field(..., description="24h settlement deadline.")
    responded_at: Optional[str] = Field(default=None, description="Response timestamp.")


class CorporateAction(BaseModel):
    """Inbound issuer event on a lendable instrument."""
    corporate_action_id: str = Field(..., description="Unique id, ca_... format.")
    instrument_id: str = Field(..., description="Instrument id.")
    symbol: str = Field(..., description="Ticker symbol.")
    type: str = Field(..., description="CASH_DIVIDEND, STOCK_DIVIDEND, SPLIT, MERGER, or RIGHTS.")
    ex_date: str = Field(..., description="Ex-date.")
    record_date: str = Field(..., description="Record date.")
    pay_date: str = Field(..., description="Payment date.")
    amount_per_share_minor: Optional[int] = Field(default=None, ge=0, description="Cash dividend per share in USD cents.")
    ratio: Optional[str] = Field(default=None, description="Split ratio, e.g. 2:1.")
    status: str = Field(default="ANNOUNCED", description="ANNOUNCED, APPLIED, or PROCESSED.")
    on_loan_impact: str = Field(default="NONE", description="NONE, MANUFACTURED_PAYMENT, or MANDATORY_RETURN.")
    description: str = Field(default="", description="Human-readable description.")


class ManufacturedPayment(BaseModel):
    """Equivalent distribution the borrower must deliver to the lender."""
    mp_id: str = Field(..., description="Unique id, mpr_... format.")
    loan_id: str = Field(..., description="Parent loan id.")
    corporate_action_id: str = Field(..., description="Source corporate action.")
    type: str = Field(default="DIVIDEND", description="DIVIDEND, INTEREST, or OTHER.")
    gross_amount_minor: int = Field(..., ge=0, description="Gross amount in USD cents.")
    tax_withheld_minor: int = Field(default=0, ge=0, description="Tax withheld.")
    net_amount_minor: int = Field(..., ge=0, description="Net payable amount.")
    ex_date: str = Field(..., description="Ex-date.")
    record_date: str = Field(..., description="Record date.")
    pay_date: str = Field(..., description="Payment date.")
    status: str = Field(default="CALCULATED", description="CALCULATED, DUE, or PAID.")
    paid_at: Optional[str] = Field(default=None, description="Settlement timestamp.")


class ReturnInstruction(BaseModel):
    """A request/order to return loaned securities."""
    return_id: str = Field(..., description="Unique id, ret_... format.")
    loan_id: str = Field(..., description="Parent loan id.")
    type: str = Field(..., description="PARTIAL, FULL, RECALL, TERM_END, or CORP_ACTION.")
    quantity: int = Field(..., ge=0, description="Quantity to return.")
    status: str = Field(default="PENDING", description="PENDING, DUE, SETTLED, or FAILED.")
    requested_date: str = Field(..., description="Date requested.")
    due_date: str = Field(..., description="T+1 due date.")
    returned_at: Optional[str] = Field(default=None, description="Settlement timestamp.")


class BuyIn(BaseModel):
    """A market purchase of equivalent securities after a return fail."""
    buy_in_id: str = Field(..., description="Unique id, buy_... format.")
    loan_id: str = Field(..., description="Parent loan id.")
    quantity: int = Field(..., ge=0, description="Quantity to purchase.")
    trigger: str = Field(..., description="RETURN_FAIL or CORP_ACTION_FAIL.")
    purchase_price_minor: Optional[int] = Field(default=None, ge=0, description="Purchase price in USD cents.")
    amount_minor: Optional[int] = Field(default=None, ge=0, description="Total purchase amount.")
    difference_minor: Optional[int] = Field(default=None, description="Extra cost owed by borrower.")
    status: str = Field(default="INITIATED", description="INITIATED, FILLED, or SETTLED.")
    initiated_at: str = Field(..., description="Initiation timestamp.")
    settled_at: Optional[str] = Field(default=None, description="Settlement timestamp.")


class CashTransaction(BaseModel):
    """The desk cash journal entry."""
    cash_txn_id: str = Field(..., description="Unique id, ctx_... format.")
    loan_id: str = Field(..., description="Parent loan id.")
    type: str = Field(..., description="FEE, REBATE, MANUFACTURED_PAYMENT, or VARIATION_MARGIN.")
    amount_minor: int = Field(..., ge=0, description="Amount in USD cents.")
    currency: str = Field(default="USD", description="Currency.")
    direction: str = Field(..., description="CREDIT or DEBIT.")
    booked_at: str = Field(..., description="Booking timestamp.")


class DeskEvent(BaseModel):
    """Append-only audit ledger entry."""
    event_id: str = Field(..., description="Unique id.")
    action: str = Field(..., description="Action performed.")
    loan_id: Optional[str] = Field(default=None, description="Related loan id.")
    detail: Dict = Field(default={}, description="Free-form detail of the change.")
    occurred_at: str = Field(..., description="Timestamp.")


class SecuritiesLoan(BaseModel):
    """The central aggregate record of record governing the borrowing and its collateral, fees, entitlements, and returns."""
    loan_id: str = Field(..., description="Unique id, slo_... format.")
    loan_reference: str = Field(..., description="Short desk reference.")
    borrower_id: str = Field(..., description="Counterparty id of borrower.")
    lender_id: str = Field(..., description="Counterparty id of lender.")
    custodian_id: Optional[str] = Field(default=None, description="Counterparty id of custodian.")
    instrument_id: str = Field(..., description="Instrument id.")
    symbol: str = Field(..., description="Ticker symbol.")
    loan_type: str = Field(..., description="OPEN or TERM.")
    qty: int = Field(..., ge=0, description="Booked quantity.")
    remaining_qty: int = Field(..., ge=0, description="Quantity still out on loan.")
    returned_qty: int = Field(default=0, ge=0, description="Cumulative quantity returned.")
    loaned_value_minor: int = Field(default=0, ge=0, description="Current market value of loaned securities.")
    collateral_type: str = Field(..., description="CASH or NON_CASH.")
    fee_rate_bps: int = Field(default=0, description="Borrow fee in basis points.")
    rebate_rate_bps: int = Field(default=0, description="Cash-collateral rebate in basis points.")
    negotiated_rate_bps: Optional[int] = Field(default=None, description="Negotiated rate override.")
    open_date: str = Field(..., description="Loan open date.")
    settlement_date: str = Field(..., description="T+1 settlement date.")
    return_date: Optional[str] = Field(default=None, description="Full return date.")
    term_end_date: Optional[str] = Field(default=None, description="TERM loan maturity.")
    status: str = Field(..., description="Loan status.")
    collateral_value_minor: int = Field(default=0, ge=0, description="Accounted collateral value.")
    margin_required_minor: int = Field(default=0, ge=0, description="Required margin.")
    margin_shortfall_minor: int = Field(default=0, description="Pos shortfall.")
    gross_amount_minor: int = Field(default=0, ge=0, description="Gross fee/rebate amount.")
    net_amount_minor: int = Field(default=0, ge=0, description="Net amount after tax.")
    cumulative_fee_minor: int = Field(default=0, ge=0, description="Accumulated fee/rebate settled.")
    collateral_positions: List[CollateralPosition] = Field(default=[], description="CollateralPosition entities.")
    manufactured_payments: List[ManufacturedPayment] = Field(default=[], description="ManufacturedPayment entities.")
    returns: List[ReturnInstruction] = Field(default=[], description="ReturnInstruction entities.")
    margin_calls: List[MarginCall] = Field(default=[], description="MarginCall entities.")
    valuations: List[Valuation] = Field(default=[], description="Valuation entities.")
    buy_ins: List[BuyIn] = Field(default=[], description="BuyIn entities.")
    cash_transactions: List[CashTransaction] = Field(default=[], description="CashTransaction entities.")
    corporate_action_status: str = Field(default="NONE", description="NONE, PENDING_RETURN, or MANUFACTURED_PAYMENT.")
    created_at: str = Field(..., description="Creation timestamp.")
    updated_at: str = Field(..., description="Last modification timestamp.")


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Validate that an authoring transition preserves domain invariants.

    The host owns path permissions, protected fields, clock ownership, and counter
    maintenance. This hook owns only domain invariants: no invalid links, no
    conflicting identity copies, no incomplete domain effects, no changed committed
    history. It must not mutate inputs.
    """
    import copy

    def dget(root, ptr):
        node = root
        for part in ptr:
            if isinstance(node, dict) and part in node:
                node = node[part]
            else:
                return None
        return node

    b_loans = dget(before, "loans".split("/")) or {}
    a_loans = dget(after, "loans".split("/")) or {}
    b_insts = dget(before, "instruments".split("/")) or {}
    a_insts = dget(after, "instruments".split("/")) or {}
    b_cps = dget(before, "counterparties".split("/")) or {}
    a_cps = dget(after, "counterparties".split("/")) or {}

    # Every loan must reference existing instruments and counterparties in BOTH states.
    for state_loans, state_insts, state_cps in ((b_loans, b_insts, b_cps), (a_loans, a_insts, a_cps)):
        for lid, loan in state_loans.items():
            if not isinstance(loan, dict):
                continue
            for key, pool, label in (
                ("instrument_id", state_insts, "instrument"),
                ("borrower_id", state_cps, "borrower"),
                ("lender_id", state_cps, "lender"),
            ):
                ref = loan.get(key)
                if ref is not None and ref not in pool:
                    raise ValueError(f"Loan {lid} references unknown {label} {ref}.")

    # Instrument identity and symbol are immutable (protected); enforce copies match.
    for iid, inst in b_insts.items():
        a_inst = a_insts.get(iid)
        if a_inst is not None and isinstance(inst, dict) and isinstance(a_inst, dict):
            if inst.get("instrument_id") != a_inst.get("instrument_id"):
                raise ValueError(f"Instrument identity copy changed for {iid}.")
            if inst.get("symbol") != a_inst.get("symbol"):
                raise ValueError(f"Instrument symbol changed for {iid}.")

    # Committed event history is append-only in authoring modes.
    b_events = dget(before, "events".split("/")) or []
    a_events = dget(after, "events".split("/")) or []
    if isinstance(b_events, list) and isinstance(a_events, list):
        if a_events[:len(b_events)] != b_events:
            raise ValueError("Committed event history was modified; only appends permitted.")


def default_instruments() -> Dict[str, Instrument]:
    """Seed the standard lendable instrument universe."""
    specs = [
        ("ins_aapl", "AAPL", "Apple Inc.", "US0378331005", "037833100", "NASDAQ", 4900000, "GC",
         13, 30, 0, 210000),
        ("ins_msft", "MSFT", "Microsoft Corp", "US5949181045", "594918104", "NASDAQ", 4200000, "GC",
         13, 30, 0, 415000),
        ("ins_nvda", "NVDA", "NVIDIA Corp", "US67066G1040", "67066G104", "NASDAQ", 800000, "BENCHMARK",
         25, 15, 0, 950000),
        ("ins_tsla", "TSLA", "Tesla Inc", "US88160R1014", "88160R101", "NASDAQ", 1200000, "BENCHMARK",
         30, 12, 0, 254000),
        ("ins_amzn", "AMZN", "Amazon.com Inc", "US0231351067", "023135106", "NASDAQ", 3000000, "GC",
         15, 28, 0, 186000),
        ("ins_googl", "GOOGL", "Alphabet Inc", "US02079K3059", "02079K305", "NASDAQ", 2800000, "GC",
         14, 29, 0, 174000),
        ("ins_gme", "GME", "GameStop Corp", "US36467W1099", "36467W109", "NYSE", 60000, "HTB",
         750, -200, 0, 250500),
        ("ins_amc", "AMC", "AMC Entertainment", "US00165C1043", "00165C104", "NYSE", 45000, "HTB",
         900, -250, 0, 342000),
        ("ins_pltr", "PLTR", "Palantir Technologies", "US69608A1088", "69608A108", "NYSE", 900000, "BENCHMARK",
         40, 8, 0, 218000),
        ("ins_jpm", "JPM", "JPMorgan Chase", "US46625H1005", "46625H100", "NYSE", 2200000, "GC",
         12, 31, 0, 205000),
    ]
    return {
        spec[0]: Instrument(
            instrument_id=spec[0], symbol=spec[1], issuer=spec[2], isin=spec[3], cusip=spec[4],
            listed_exchange=spec[5], available_quantity=spec[6], demand_classification=spec[7],
            fee_rate_bps=spec[8], rebate_rate_bps=spec[9], utilization_pct=spec[10],
            current_price_minor=spec[11], collateral_eligible=True,
        )
        for spec in specs
    }


def default_counterparties() -> Dict[str, Counterparty]:
    """Seed borrower, lender-owner, and custodian counterparties."""
    rows = [
        ("cpy_brw_01", "Alpha Hedge Fund", "BORROWER", "Hedge Fund", "Alpha HF LP", "AA-", "GMSLA_2010",
         "2020-01-01", "105.00%", False, "ACTIVE"),
        ("cpy_brw_02", "Beta Capital Partners", "BORROWER", "Hedge Fund", "Beta CP LLC", "A+", "GMSLA_2010",
         "2019-03-15", "105.00%", False, "ACTIVE"),
        ("cpy_brw_03", "Gamma Volatility Fund", "BORROWER", "Hedge Fund", "Gamma VF LP", "BBB+", "MSLA",
         "2021-07-01", "102.00%", False, "ACTIVE"),
        ("cpy_ldr_01", "Meridian Large-Cap Fund", "LENDER_OWNER", "Mutual Fund", "MLCF Trust", "AAA",
         "GMSLA_2010", "2018-05-10", "100.00%", False, "ACTIVE"),
        ("cpy_ldr_02", "Aurora Pension Trust", "LENDER_OWNER", "Pension Fund", "APT Plan", "AA",
         "GMSLA_2010", "2017-11-20", "100.00%", False, "ACTIVE"),
        ("cpy_ldr_03", "Summit Global Equity Fund", "LENDER_OWNER", "Mutual Fund", "SGEF", "AA+",
         "GMSLA_2010", "2020-09-05", "100.00%", False, "ACTIVE"),
        ("cpy_ldr_04", "Harbor Index Fund", "LENDER_OWNER", "ETF", "HIF", "AAA", "GMSLA_2010",
         "2019-01-01", "100.00%", False, "ACTIVE"),
        ("cpy_cst_01", "PrimeCo Custody LLC", "CUSTODIAN", "Custody", "PCC", "AA", "GMSLA_2010",
         "2018-01-01", "100.00%", False, "ACTIVE"),
        ("cpy_cst_02", "Securitas Global Custody", "CUSTODIAN", "Custody", "SGC", "AA+", "GMSLA_2010",
         "2019-06-01", "100.00%", False, "ACTIVE"),
    ]
    return {
        row[0]: Counterparty(
            counterparty_id=row[0], name=row[1], type=row[2], sector=row[3], legal_entity=row[4],
            credit_rating=row[5], agreement_type=row[6], agreement_date=row[7], default_margin_ratio=row[8],
            sanctioned=row[9], status=row[10],
        )
        for row in rows
    }


def default_loans() -> Dict[str, SecuritiesLoan]:
    """Seed one settled, over-collateralized CASH loan so collateral tools are reachable."""
    loan_id = "slo_0001"
    qty = 100000
    price = 210000
    loaned = qty * price
    collar_value = int(loaned * 1.10)
    margin_required = loaned
    loan = SecuritiesLoan(
        loan_id=loan_id, loan_reference="SL-2024-00001",
        borrower_id="cpy_brw_01", lender_id="cpy_ldr_01", custodian_id="cpy_cst_01",
        instrument_id="ins_aapl", symbol="AAPL", loan_type="OPEN",
        qty=qty, remaining_qty=qty, returned_qty=0,
        loaned_value_minor=loaned, collateral_type="CASH",
        fee_rate_bps=13, rebate_rate_bps=30, negotiated_rate_bps=None,
        open_date="2024-06-13", settlement_date="2024-06-14",
        term_end_date=None, status="SETTLED",
        collateral_value_minor=collar_value, margin_required_minor=margin_required,
        margin_shortfall_minor=margin_required - collar_value,
        created_at="2024-06-13T16:00:00-04:00", updated_at="2024-06-13T16:00:00-04:00",
    )
    loan.collateral_positions.append(CollateralPosition(
        collateral_id="col_0001", loan_id=loan_id, collateral_type="CASH",
        value_minor=collar_value, accounted_value_minor=collar_value,
        haircut_bps=0, margin_ratio="100.00%", status="POSTED",
        posted_at="2024-06-13T16:00:00-04:00",
    ))
    return {loan_id: loan}


class SecuritiesLendingState(BaseModel):
    """Top-level scenario model holding the full securities-lending desk state."""
    current_time: str = Field(default="2024-06-17T09:00:00-04:00", description="Current time as an ISO-8601 string.")
    desk_profile: DeskProfile = Field(default_factory=DeskProfile, description="Desk identity and policy.")
    instruments: Dict[str, Instrument] = Field(default_factory=default_instruments, description="Instruments keyed by instrument_id.")
    counterparties: Dict[str, Counterparty] = Field(default_factory=default_counterparties, description="Counterparties keyed by counterparty_id.")
    loans: Dict[str, SecuritiesLoan] = Field(default_factory=default_loans, description="Loans keyed by loan_id.")
    corporate_actions: Dict[str, CorporateAction] = Field(default={}, description="Corporate actions keyed by id.")
    events: List[DeskEvent] = Field(default=[], description="Append-only audit ledger.")
    loan_seq: int = Field(default=1, ge=0, description="Counter for loan IDs.")
    loan_ref_seq: int = Field(default=1, ge=0, description="Counter for loan references.")
    collateral_seq: int = Field(default=1, ge=0, description="Counter for collateral IDs.")
    valuation_seq: int = Field(default=0, ge=0, description="Counter for valuation IDs.")
    margin_call_seq: int = Field(default=0, ge=0, description="Counter for margin call IDs.")
    return_seq: int = Field(default=0, ge=0, description="Counter for return IDs.")
    buy_in_seq: int = Field(default=0, ge=0, description="Counter for buy-in IDs.")
    cash_txn_seq: int = Field(default=0, ge=0, description="Counter for cash transaction IDs.")
    manufactured_payment_seq: int = Field(default=0, ge=0, description="Counter for manufactured payment IDs.")
    event_seq: int = Field(default=0, ge=0, description="Counter for event IDs.")
    deadline_seq: int = Field(default=0, ge=0, description="Counter for deadline IDs.")


DATABASE_SCHEMA = [
    DeskProfile, Instrument, Counterparty, CollateralPosition, Valuation, MarginCall,
    CorporateAction, ManufacturedPayment, ReturnInstruction, BuyIn, CashTransaction,
    DeskEvent, SecuritiesLoan, SecuritiesLendingState,
]

AUTHORING_POLICY = {
    "seed": [
        "/desk_profile", "/instruments", "/counterparties", "/corporate_actions",
        "/current_time",
    ],
    "advance": [
        "/current_time",
    ],
    "protected": [
        "/desk_profile/desk_id",
        "/instruments/*/instrument_id",
        "/counterparties/*/counterparty_id",
        "/instruments/*/symbol",
        "/instruments/*/demand_classification",
        "/instruments/*/fee_rate_bps",
        "/instruments/*/rebate_rate_bps",
        "/instruments/*/current_price_minor",
    ],
    "collections": {
        "/loans": {"key": "loan_id", "counter": "/loan_seq"},
        "/instruments": {"key": "instrument_id"},
        "/counterparties": {"key": "counterparty_id"},
        "/corporate_actions": {"key": "corporate_action_id"},
        "/events": {"key": "event_id", "counter": "/event_seq"},
    },
}


# ---------------------------------------------------------------------------
# Environment Class
# ---------------------------------------------------------------------------


class SecuritiesLendingOperationsDesk:
    """Prime-brokerage securities-lending and collateral-management desk (GMSLA 2010, Reg SHO)."""

    def __init__(self, config: dict):
        """Initialize environment; all state lives in self.config."""
        self.config = SecuritiesLendingState(**config)

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    def _ts(self) -> str:
        return self.config.current_time

    def _err(self, code: str, message: str, status: int = 409, loan_id=None) -> dict:
        e = {"code": code, "message": message, "status": status}
        if loan_id is not None:
            e["loan_id"] = loan_id
        return {"error": e}

    def _add_event(self, action: str, loan_id=None, detail: dict = None) -> None:
        self.config.event_seq += 1
        self.config.events.append(DeskEvent(
            event_id=f"ev_{self.config.event_seq:04d}", action=action, loan_id=loan_id,
            detail=detail or {}, occurred_at=self._ts(),
        ))

    def _ratio_float(self, ratio: str) -> float:
        return float(ratio.replace("%", "")) / 100.0

    def _next_business_day(self, d: date) -> date:
        nd = d + timedelta(days=1)
        while nd.isoformat() in self.config.desk_profile.holiday_calendar or nd.weekday() >= 5:
            nd += timedelta(days=1)
        return nd

    def _business_days(self, start: date, end: date) -> int:
        days = 0
        d = start
        while d < end:
            d = self._next_business_day(d)
            days += 1
        return days

    def _today(self) -> date:
        return date.fromisoformat(self.config.current_time[:10])

    def _instrument_by_id_or_symbol(self, key: str) -> Optional[Instrument]:
        inst = self.config.instruments.get(key)
        if inst is None:
            for i in self.config.instruments.values():
                if i.symbol == key:
                    return i
        return inst

    def _get_loan(self, loan_id: str) -> Optional[SecuritiesLoan]:
        return self.config.loans.get(loan_id)

    def _update_loan_meta(self, loan: SecuritiesLoan) -> None:
        loan.updated_at = self._ts()

    def _accounted_collateral(self, loan: SecuritiesLoan) -> int:
        return sum(cp.accounted_value_minor for cp in loan.collateral_positions if cp.status == "POSTED")

    def _market_collateral(self, loan: SecuritiesLoan) -> int:
        total = 0
        for cp in loan.collateral_positions:
            if cp.status != "POSTED":
                continue
            if cp.collateral_type == "CASH":
                total += cp.value_minor
            else:
                inst = self.config.instruments.get(cp.instrument_id)
                price = inst.current_price_minor if inst else cp.unit_price_minor
                mv = cp.quantity * price
                haircut = 1.0 - (cp.haircut_bps / 10000.0)
                total += int(mv * haircut)
        return total

    def _recompute_margin(self, loan: SecuritiesLoan, security_value: int) -> None:
        ratio = self._ratio_float(self._margin_ratio_for_loan(loan))
        required = int(security_value * ratio)
        collateral = self._accounted_collateral(loan)
        loan.loaned_value_minor = security_value
        loan.margin_required_minor = required
        loan.collateral_value_minor = collateral
        loan.margin_shortfall_minor = required - collateral

    def _margin_ratio_for_loan(self, loan: SecuritiesLoan) -> str:
        if loan.collateral_type == "CASH":
            return self.config.desk_profile.margin_ratios.get("CASH", "100.00%")
        cp = self.config.counterparties.get(loan.borrower_id)
        if cp is not None:
            return cp.default_margin_ratio
        return self.config.desk_profile.margin_ratios.get("EQUITY", "105.00%")

    def _fee_spread(self, loan: SecuritiesLoan) -> int:
        if loan.negotiated_rate_bps is not None:
            return loan.negotiated_rate_bps
        if loan.collateral_type == "CASH":
            return self.config.desk_profile.benchmark_rate_bps - loan.rebate_rate_bps
        return loan.fee_rate_bps

    def _days_for_fee(self, loan: SecuritiesLoan, as_of: date) -> int:
        start = date.fromisoformat(loan.settlement_date)
        if as_of <= start:
            return 0
        return self._business_days(start, as_of)

    def _accrued_fee(self, loan: SecuritiesLoan, as_of: date) -> int:
        days = self._days_for_fee(loan, as_of)
        spread = self._fee_spread(loan)
        return int(loan.loaned_value_minor * spread / 10000.0 * days / 360.0)

    def _top_loaned_value(self, loan: SecuritiesLoan) -> int:
        inst = self.config.instruments.get(loan.instrument_id)
        if inst is not None:
            return loan.remaining_qty * inst.current_price_minor
        return loan.loaned_value_minor

    def _peek_col_seq(self) -> int:
        return self.config.collateral_seq + 1

    def _utilization_pct(self, inst: Instrument) -> int:
        out = 0
        for loan in self.config.loans.values():
            if loan.instrument_id == inst.instrument_id and loan.status not in (
                "RETURNED", "CLOSED", "CANCELED", "BUY_IN"):
                out += loan.remaining_qty
        total = out + inst.available_quantity
        if total == 0:
            return 0
        return int(out * 100.0 / (out + inst.available_quantity))

    def _next_deadline(self, loan: SecuritiesLoan) -> Optional[dict]:
        today = self._today()
        cands = []
        if loan.status in ("SETTLED", "ON_CALL") and loan.remaining_qty > 0:
            basis = date.fromisoformat(loan.settlement_date)
            due = self._next_business_day(basis)
            cands.append({
                "kind": "RETURN", "subject": "Any-party open-return window",
                "basis_date": basis.isoformat(), "due_date": due.isoformat(),
                "days_remaining": (due - today).days,
            })
        for mc in loan.margin_calls:
            if mc.status == "ISSUED":
                due = date.fromisoformat(mc.due_by[:10])
                cands.append({
                    "kind": "MARGIN_CALL", "subject": f"MarginCall {mc.margin_call_id} due",
                    "basis_date": mc.valuation_date, "due_date": mc.due_by[:10],
                    "days_remaining": (due - today).days,
                })
        for mp in loan.manufactured_payments:
            if mp.status != "PAID":
                due = date.fromisoformat(mp.pay_date)
                cands.append({
                    "kind": "MANUFACTURED_PAYMENT", "subject": f"MP {mp.mp_id} due",
                    "basis_date": today.isoformat(), "due_date": mp.pay_date,
                    "days_remaining": (due - today).days,
                })
        for rt in loan.returns:
            if rt.status in ("PENDING", "DUE"):
                due = date.fromisoformat(rt.due_date)
                cands.append({
                    "kind": "RECALL" if rt.type in ("RECALL", "CORP_ACTION") else "RETURN",
                    "subject": f"{rt.type} return {rt.return_id} due",
                    "basis_date": rt.requested_date, "due_date": rt.due_date,
                    "days_remaining": (due - today).days,
                })
        if not cands:
            return None
        cands.sort(key=lambda c: c["due_date"])
        c = cands[0]
        days = (date.fromisoformat(c["due_date"]) - today).days
        c["days_remaining"] = days
        if days < 0:
            c["status"] = "OVERDUE"
        elif days <= 1:
            c["status"] = "DUE"
        else:
            c["status"] = "PENDING"
        return c

    def _loan_view(self, loan: SecuritiesLoan) -> dict:
        return loan.model_dump()

    # ------------------------------------------------------------------
    # Discovery / context
    # ------------------------------------------------------------------

    @tool
    def get_desk_profile(self) -> dict:
        """Load the desk identity, margin ratios, benchmark, policy windows, and holiday calendar.

        Returns:
            The singleton DeskProfile.
        """
        return self.config.desk_profile.model_dump()

    @tool
    def get_reference_data(self, table: str, query: Optional[str] = None, limit: int = 50) -> dict:
        """Return a controlled vocabulary table.

        Args:
            table: Name of the vocabulary table to fetch.
            query: Optional substring filter on row names.
            limit: Max rows to return; default 50.

        Returns:
            Envelope {table, rows}.
        """
        if limit < 1:
            limit = 50
        tables = {
            "collateral_types": [
                {"code": "CASH", "margin_ratio": "100.00%"},
                {"code": "GOV_DEBT", "margin_ratio": "102.00%"},
                {"code": "EQUITY", "margin_ratio": "105.00%"},
            ],
            "loan_statuses": [
                {"code": s} for s in ["PENDING_SETTLEMENT", "SETTLED", "MARGIN_CALL_PENDING", "ON_CALL",
                                      "RETURNED_PARTIAL", "RETURNED", "CLOSED", "BUY_IN", "CANCELED"]
            ],
            "corporate_action_types": [
                {"code": t} for t in ["CASH_DIVIDEND", "STOCK_DIVIDEND", "SPLIT", "MERGER", "RIGHTS"]
            ],
            "demand_classes": [{"code": c} for c in ["GC", "BENCHMARK", "HTB"]],
            "loan_terms": [{"code": t} for t in ["OPEN", "TERM"]],
            "return_types": [{"code": t} for t in ["PARTIAL", "FULL", "RECALL", "TERM_END", "CORP_ACTION"]],
            "buy_in_triggers": [{"code": t} for t in ["RETURN_FAIL", "CORP_ACTION_FAIL"]],
            "deadline_kinds": [{"code": k} for k in ["MARGIN_CALL", "MANUFACTURED_PAYMENT", "RETURN", "RECALL",
                                                     "TERM_END", "BUY_IN", "13F2_REPORT"]],
            "counterparty_types": [{"code": c} for c in ["BORROWER", "LENDER_OWNER", "CUSTODIAN"]],
            "instruments": [
                {
                    "instrument_id": i.instrument_id, "symbol": i.symbol,
                    "demand_classification": i.demand_classification,
                    "fee_rate_bps": i.fee_rate_bps, "rebate_rate_bps": i.rebate_rate_bps,
                    "current_price_minor": i.current_price_minor, "available_quantity": i.available_quantity,
                }
                for i in self.config.instruments.values()
            ],
        }
        if table not in tables:
            valid_tables = ", ".join(tables.keys())
            return self._err("ENTITY_NOT_FOUND",
                             f"Unknown reference table '{table}'. Valid tables: {valid_tables}.", 404)
        rows = tables[table]
        if query:
            q = query.lower()
            rows = [r for r in rows if q in json.dumps(r, sort_keys=True).lower()]
        return {"table": table, "rows": rows[:limit]}

    @tool
    def search_instruments(self, symbol: Optional[str] = None, demand_classification: Optional[str] = None,
                           lendable_status: Optional[str] = None, limit: int = 50) -> dict:
        """Discover lendable symbols by filters.

        Args:
            symbol: Exact ticker to filter on.
            demand_classification: GC, BENCHMARK, or HTB.
            lendable_status: LENDABLE or NOT_LENDABLE.
            limit: Max rows; default 50.

        Returns:
            Envelope {data, meta}.
        """
        results = []
        for i in self.config.instruments.values():
            if symbol and i.symbol != symbol:
                continue
            if demand_classification and i.demand_classification != demand_classification:
                continue
            if lendable_status and i.lendable_status != lendable_status:
                continue
            results.append(i)
        results.sort(key=lambda i: i.symbol)
        if not results:
            return self._err("ENTITY_NOT_FOUND", "No instruments match the given filters.", 404)
        return {
            "data": [i.model_dump() for i in results[:limit]],
            "meta": {"total_results": len(results), "page": 1, "limit": limit},
        }

    @tool
    def get_instrument(self, instrument_id_or_symbol: str) -> dict:
        """Read one instrument including available_quantity and current_price.

        Args:
            instrument_id_or_symbol: Instrument id or ticker.

        Returns:
            The instrument.
        """
        inst = self._instrument_by_id_or_symbol(instrument_id_or_symbol)
        if inst is None:
            return self._err("ENTITY_NOT_FOUND", "Instrument not found.", 404)
        return inst.model_dump()

    @tool
    def list_counterparties(self, type: Optional[str] = None, status: Optional[str] = None, limit: int = 50) -> dict:
        """List counterparties filtered by type, status, and limit.

        Args:
            type: BORROWER, LENDER_OWNER, or CUSTODIAN.
            status: ACTIVE or SUSPENDED.
            limit: Max rows; default 50.

        Returns:
            Envelope {data, meta}.
        """
        rows = []
        for cp in self.config.counterparties.values():
            if type and cp.type != type:
                continue
            if status and cp.status != status:
                continue
            rows.append(cp)
        rows.sort(key=lambda c: c.counterparty_id)
        return {
            "data": [c.model_dump() for c in rows[:limit]],
            "meta": {"total_results": len(rows), "page": 1, "limit": limit},
        }

    @tool
    def get_counterparty(self, counterparty_id: str) -> dict:
        """Read one counterparty including credit_rating and status.

        Args:
            counterparty_id: Counterparty id, cpy_... format.

        Returns:
            The counterparty.
        """
        cp = self.config.counterparties.get(counterparty_id)
        if cp is None:
            return self._err("ENTITY_NOT_FOUND", "Counterparty not found.", 404)
        return cp.model_dump()

    # ------------------------------------------------------------------
    # Loan lifecycle
    # ------------------------------------------------------------------

    @tool
    def open_loan(self, instrument_id: str, borrower_id: str, lender_id: str, custodian_id: Optional[str] = None,
                  loan_type: str = "OPEN", quantity: int = 0, collateral_type: str = "CASH",
                  fee_rate_bps: Optional[int] = None, rebate_rate_bps: Optional[int] = None,
                  negotiated_rate_bps: Optional[int] = None, term_end_date: Optional[str] = None) -> dict:
        """Book a securities loan after validating lendable status, Reg SHO locate, counterparty status, and collateral.

        Args:
            instrument_id: Instrument id from search_instruments/get_instrument.
            borrower_id: Counterparty id of borrower.
            lender_id: Counterparty id of lender owner.
            custodian_id: Counterparty id of custodian.
            loan_type: OPEN or TERM.
            quantity: Shares to borrow.
            collateral_type: CASH or NON_CASH.
            fee_rate_bps: Borrow fee; default from instrument.
            rebate_rate_bps: Cash rebate; default from instrument.
            negotiated_rate_bps: Negotiated rate override.
            term_end_date: Required for TERM loans.

        Returns:
            The new SecuritiesLoan in PENDING_SETTLEMENT.
        """
        if loan_type not in ("OPEN", "TERM"):
            return self._err("INVALID_PARAMETER", "loan_type must be OPEN or TERM.", 422)
        if collateral_type not in ("CASH", "NON_CASH"):
            return self._err("INVALID_PARAMETER", "collateral_type must be CASH or NON_CASH.", 422)
        if quantity <= 0:
            return self._err("INVALID_PARAMETER", "quantity must be positive.", 422)
        if loan_type == "TERM":
            if not term_end_date:
                return self._err("INVALID_PARAMETER", "term_end_date is required for TERM loans.", 422)
            try:
                date.fromisoformat(term_end_date)
            except ValueError:
                return self._err("INVALID_PARAMETER", f"Invalid term_end_date '{term_end_date}'.", 422)

        inst = self.config.instruments.get(instrument_id)
        if inst is None:
            return self._err("INVALID_PARAMETER", f"Instrument {instrument_id} not found.", 422)
        if inst.lendable_status != "LENDABLE":
            return self._err("INSTRUMENT_NOT_LENDABLE", f"Instrument {inst.symbol} is not lendable.", 422)
        if quantity > inst.available_quantity:
            return self._err("LOAN_LOCATE_UNAVAILABLE",
                             f"Requested {quantity} shares of {inst.symbol} exceed available lendable quantity "
                             f"{inst.available_quantity}; Reg SHO locate cannot be satisfied.", 422)
        borrower = self.config.counterparties.get(borrower_id)
        lender = self.config.counterparties.get(lender_id)
        if borrower is None or borrower.type != "BORROWER":
            return self._err("INVALID_PARAMETER", f"Borrower {borrower_id} not found.", 422)
        if lender is None or lender.type != "LENDER_OWNER":
            return self._err("INVALID_PARAMETER", f"Lender {lender_id} not found.", 422)
        if borrower.status != "ACTIVE":
            return self._err("COUNTERPARTY_INACTIVE", f"Borrower {borrower_id} is not ACTIVE.", 422)
        if lender.status != "ACTIVE":
            return self._err("COUNTERPARTY_INACTIVE", f"Lender {lender_id} is not ACTIVE.", 422)
        if custodian_id:
            cust = self.config.counterparties.get(custodian_id)
            if cust is None or cust.type != "CUSTODIAN":
                return self._err("INVALID_PARAMETER", f"Custodian {custodian_id} not found.", 422)
            if cust.status != "ACTIVE":
                return self._err("COUNTERPARTY_INACTIVE", f"Custodian {custodian_id} is not ACTIVE.", 422)

        loaned_value = quantity * inst.current_price_minor
        fee_rate = fee_rate_bps if fee_rate_bps is not None else inst.fee_rate_bps
        rebate_rate = rebate_rate_bps if rebate_rate_bps is not None else inst.rebate_rate_bps
        if collateral_type == "CASH":
            ratio_str = self.config.desk_profile.margin_ratios.get("CASH", "100.00%")
            collateral_value = int(loaned_value * self._ratio_float(ratio_str))
            accounted_collateral = collateral_value
        else:
            ratio_str = self.config.desk_profile.margin_ratios.get("EQUITY", "105.00%")
            collateral_value = int(loaned_value * self._ratio_float(ratio_str))
            accounted_collateral = 0

        today = self._today()
        open_date = today.isoformat()
        settlement_date = self._next_business_day(today).isoformat()

        self.config.loan_seq += 1
        self.config.loan_ref_seq += 1
        loan_id = f"slo_{self.config.loan_seq:04d}"
        ref = f"SL-{today.year}-{self.config.loan_ref_seq:05d}"

        loan = SecuritiesLoan(
            loan_id=loan_id, loan_reference=ref,
            borrower_id=borrower_id, lender_id=lender_id, custodian_id=custodian_id,
            instrument_id=inst.instrument_id, symbol=inst.symbol, loan_type=loan_type,
            qty=quantity, remaining_qty=quantity, returned_qty=0,
            loaned_value_minor=loaned_value, collateral_type=collateral_type,
            fee_rate_bps=fee_rate, rebate_rate_bps=rebate_rate, negotiated_rate_bps=negotiated_rate_bps,
            open_date=open_date, settlement_date=settlement_date,
            term_end_date=term_end_date if loan_type == "TERM" else None,
            status="PENDING_SETTLEMENT",
            collateral_value_minor=accounted_collateral,
            margin_required_minor=collateral_value,
            margin_shortfall_minor=0,
            created_at=self._ts(), updated_at=self._ts(),
        )
        if collateral_type == "CASH":
            collateral_id = f"col_{self._peek_col_seq():04d}"
            loan.collateral_positions.append(CollateralPosition(
                collateral_id=collateral_id, loan_id=loan_id, collateral_type="CASH",
                value_minor=collateral_value, accounted_value_minor=collateral_value,
                haircut_bps=0, margin_ratio=ratio_str, status="POSTED", posted_at=self._ts(),
            ))
            self.config.collateral_seq += 1

        inst.available_quantity -= quantity
        inst.utilization_pct = self._utilization_pct(inst)

        self.config.loans[loan_id] = loan
        self._add_event("OPEN_LOAN", loan_id, {"quantity": quantity, "symbol": inst.symbol})
        return self._loan_view(loan)

    @tool
    def get_loan(self, loan_id: str) -> dict:
        """Read the full loan aggregate with nested collateral, manufactured payments, and returns.

        Args:
            loan_id: Loan id, slo_... format.

        Returns:
            The SecuritiesLoan.
        """
        loan = self._get_loan(loan_id)
        if loan is None:
            return self._err("ENTITY_NOT_FOUND", "Loan not found.", 404)
        return self._loan_view(loan)

    @tool
    def list_loans(self, status: Optional[str] = None, symbol: Optional[str] = None,
                   borrower_id: Optional[str] = None, lender_id: Optional[str] = None,
                   from_date: Optional[str] = None, to_date: Optional[str] = None, limit: int = 50) -> dict:
        """Discovery queue of loans with next_deadline.

        Args:
            status: Filter by loan status.
            symbol: Filter by ticker.
            borrower_id: Filter by borrower counterparty id.
            lender_id: Filter by lender counterparty id.
            from_date: Inclusive open-date lower bound.
            to_date: Inclusive open-date upper bound.
            limit: Max rows; default 50.

        Returns:
            Envelope {data, meta}.
        """
        rows = []
        for loan in self.config.loans.values():
            if status and loan.status != status:
                continue
            if symbol and loan.symbol != symbol:
                continue
            if borrower_id and loan.borrower_id != borrower_id:
                continue
            if lender_id and loan.lender_id != lender_id:
                continue
            if from_date and loan.open_date < from_date:
                continue
            if to_date and loan.open_date > to_date:
                continue
            rows.append(loan)
        rows.sort(key=lambda l: l.loan_id)
        data = []
        for loan in rows[:limit]:
            data.append({
                "loan_id": loan.loan_id, "symbol": loan.symbol, "status": loan.status,
                "collateral_type": loan.collateral_type, "next_deadline": self._next_deadline(loan),
            })
        return {
            "data": data,
            "meta": {"total_results": len(rows), "page": 1, "limit": limit,
                     "valuation_date": self._today().isoformat()},
        }

    @tool
    def settle_loan(self, loan_id: str, settled_at: Optional[str] = None) -> dict:
        """Settle a loan at T+1, moving securities and posting initially required collateral.

        Args:
            loan_id: Loan id, slo_... format.
            settled_at: Optional settlement timestamp.

        Returns:
            {loan_id, status, settlement_date, updated_at}.
        """
        loan = self._get_loan(loan_id)
        if loan is None:
            return self._err("ENTITY_NOT_FOUND", "Loan not found.", 404, loan_id)
        if loan.status != "PENDING_SETTLEMENT":
            return self._err("INVALID_STATE", "Loan must be PENDING_SETTLEMENT to settle.", 409, loan_id)
        loan.status = "SETTLED"
        self._update_loan_meta(loan)
        self._add_event("SETTLE_LOAN", loan_id)
        return {"loan_id": loan_id, "status": "SETTLED", "settlement_date": loan.settlement_date,
                "updated_at": loan.updated_at}

    @tool
    def cancel_loan(self, loan_id: str, reason: str) -> dict:
        """Cancel a loan before settlement.

        Args:
            loan_id: Loan id, slo_... format.
            reason: Cancellation reason.

        Returns:
            {loan_id, status, reason, updated_at}.
        """
        loan = self._get_loan(loan_id)
        if loan is None:
            return self._err("ENTITY_NOT_FOUND", "Loan not found.", 404, loan_id)
        if loan.status != "PENDING_SETTLEMENT":
            return self._err("INVALID_STATE", "Loan already settled; cannot cancel.", 409, loan_id)
        inst = self.config.instruments.get(loan.instrument_id)
        if inst is not None:
            inst.available_quantity += loan.remaining_qty
            inst.utilization_pct = self._utilization_pct(inst)
        loan.status = "CANCELED"
        self._update_loan_meta(loan)
        self._add_event("CANCEL_LOAN", loan_id, {"reason": reason})
        return {"loan_id": loan_id, "status": "CANCELED", "reason": reason, "updated_at": loan.updated_at}

    @tool
    def request_loan_return(self, loan_id: str, quantity: Optional[int] = None, type: str = "PARTIAL",
                            due_date: Optional[str] = None) -> dict:
        """Issue a return instruction (partial or full) on behalf of a party.

        Args:
            loan_id: Loan id, slo_... format.
            quantity: Quantity to return; defaults to remaining for FULL.
            type: PARTIAL, FULL, RECALL, TERM_END, or CORP_ACTION.
            due_date: Overrides the T+1 default due date.

        Returns:
            The ReturnInstruction.
        """
        if type not in ("PARTIAL", "FULL", "RECALL", "TERM_END", "CORP_ACTION"):
            return self._err("INVALID_PARAMETER", f"Invalid return type '{type}'.", 422)
        loan = self._get_loan(loan_id)
        if loan is None:
            return self._err("ENTITY_NOT_FOUND", "Loan not found.", 404, loan_id)
        if loan.status not in ("SETTLED", "ON_CALL"):
            return self._err("INVALID_STATE", f"Loan {loan_id} is not returnable in state {loan.status}.", 409, loan_id)
        if loan.remaining_qty <= 0:
            return self._err("INVALID_STATE", "Loan has no remaining quantity to return.", 409, loan_id)
        if quantity is None:
            quantity = loan.remaining_qty if type == "FULL" else 0
        if type == "FULL":
            quantity = loan.remaining_qty
        if quantity <= 0:
            return self._err("INVALID_PARAMETER", "quantity must be positive.", 422)
        if quantity > loan.remaining_qty:
            return self._err("QUANTITY_EXCEEDS_REMAINING",
                             f"Requested {quantity} exceeds remaining {loan.remaining_qty}.", 422)
        if loan.loan_type == "TERM" and loan.term_end_date:
            if self._today() < date.fromisoformat(loan.term_end_date):
                return self._err("INVALID_STATE",
                                 f"TERM loan not returnable before term_end {loan.term_end_date}.", 409, loan_id)
        requested = self._today()
        if due_date:
            try:
                default_due = date.fromisoformat(due_date)
            except ValueError:
                return self._err("INVALID_PARAMETER", f"Invalid due_date '{due_date}'.", 422)
        else:
            default_due = self._next_business_day(requested)
        self.config.return_seq += 1
        ret = ReturnInstruction(
            return_id=f"ret_{self.config.return_seq:04d}", loan_id=loan_id, type=type, quantity=quantity,
            status="PENDING", requested_date=requested.isoformat(), due_date=default_due.isoformat(),
        )
        loan.returns.append(ret)
        if type == "RECALL":
            loan.status = "ON_CALL"
        self._update_loan_meta(loan)
        self._add_event("REQUEST_RETURN", loan_id, {"return_id": ret.return_id, "quantity": quantity, "type": type})
        return ret.model_dump()

    @tool
    def record_loan_return(self, return_id: str, quantity_received: int, received_at: Optional[str] = None) -> dict:
        """Record physical delivery of returned shares.

        Args:
            return_id: Return instruction id, ret_... format.
            quantity_received: Quantity actually received.
            received_at: Optional delivery timestamp.

        Returns:
            {return_id, status, loan_id, remaining_qty, loan_status, returned_at}.
        """
        ret = None
        loan = None
        for l in self.config.loans.values():
            for r in l.returns:
                if r.return_id == return_id:
                    ret = r
                    loan = l
                    break
            if ret:
                break
        if ret is None:
            return self._err("ENTITY_NOT_FOUND", "Return not found.", 404)
        if ret.status not in ("PENDING", "DUE"):
            return self._err("INVALID_STATE", f"Return {return_id} not in a deliverable state ({ret.status}).", 409, loan.loan_id)
        if quantity_received <= 0:
            return self._err("QUANTITY_MISMATCH", "quantity_received must be positive.", 422)
        if quantity_received > ret.quantity:
            return self._err("QUANTITY_MISMATCH",
                             f"quantity_received {quantity_received} exceeds instruction quantity {ret.quantity}.", 422)
        if quantity_received > loan.remaining_qty:
            return self._err("QUANTITY_MISMATCH",
                             f"quantity_received {quantity_received} exceeds remaining {loan.remaining_qty}.", 422)
        if received_at is not None:
            try:
                datetime.fromisoformat(received_at)
            except ValueError:
                return self._err("INVALID_PARAMETER", f"Invalid received_at '{received_at}'.", 422, loan.loan_id)

        ret.status = "SETTLED"
        ret.returned_at = received_at or self._ts()
        loan.remaining_qty -= quantity_received
        loan.returned_qty += quantity_received

        ratio = quantity_received / loan.qty
        for cp in loan.collateral_positions:
            if cp.status == "POSTED":
                if cp.collateral_type == "CASH":
                    ret_val = int(cp.value_minor * ratio)
                    cp.value_minor -= ret_val
                    cp.accounted_value_minor -= ret_val
                else:
                    ret_qty = int(cp.quantity * ratio)
                    cp.quantity -= ret_qty
                    cp.value_minor = cp.quantity * cp.unit_price_minor
                    cp.accounted_value_minor = int(cp.value_minor * (1 - cp.haircut_bps / 10000.0))
                if cp.accounted_value_minor <= 0:
                    cp.status = "RETURNED"

        inst = self.config.instruments.get(loan.instrument_id)
        cur_price = inst.current_price_minor if inst else (loan.loaned_value_minor // max(loan.qty, 1))
        new_loaned = loan.remaining_qty * cur_price
        self._recompute_margin(loan, new_loaned)
        if inst is not None:
            inst.available_quantity += quantity_received
            inst.utilization_pct = self._utilization_pct(inst)

        if loan.remaining_qty == 0:
            loan.status = "RETURNED"
            loan.return_date = self._today().isoformat()
        elif loan.status in ("ON_CALL", "MARGIN_CALL_PENDING"):
            loan.status = "SETTLED"
        else:
            loan.status = "SETTLED"
        self._update_loan_meta(loan)
        self._add_event("RECORD_RETURN", loan.loan_id, {"return_id": return_id, "quantity": quantity_received})
        return {"return_id": return_id, "status": "SETTLED", "loan_id": loan.loan_id,
                "remaining_qty": loan.remaining_qty, "loan_status": loan.status,
                "returned_at": ret.returned_at}

    @tool
    def recall_loan(self, loan_id: str, reason: Optional[str] = None) -> dict:
        """Lender-directed mandatory return; creates a RECALL ReturnInstruction due T+1.

        Args:
            loan_id: Loan id, slo_... format.
            reason: Recall rationale.

        Returns:
            {return_id, loan_id, type, quantity, status, due_date, loan_status}.
        """
        loan = self._get_loan(loan_id)
        if loan is None:
            return self._err("ENTITY_NOT_FOUND", "Loan not found.", 404, loan_id)
        if loan.status != "SETTLED":
            return self._err("INVALID_STATE", "Loan must be SETTLED to issue a recall.", 409, loan_id)
        if loan.remaining_qty <= 0:
            return self._err("INVALID_STATE", "No remaining quantity to recall.", 409, loan_id)
        requested = self._today()
        due = self._next_business_day(requested)
        self.config.return_seq += 1
        ret = ReturnInstruction(
            return_id=f"ret_{self.config.return_seq:04d}", loan_id=loan_id, type="RECALL",
            quantity=loan.remaining_qty, status="PENDING", requested_date=requested.isoformat(),
            due_date=due.isoformat(),
        )
        loan.returns.append(ret)
        loan.status = "ON_CALL"
        self._update_loan_meta(loan)
        self._add_event("RECALL_LOAN", loan_id, {"reason": reason})
        return {"return_id": ret.return_id, "loan_id": loan_id, "type": "RECALL", "quantity": ret.quantity,
                "status": "PENDING", "due_date": due.isoformat(), "loan_status": "ON_CALL"}

    @tool
    def close_loan(self, loan_id: str, reason: str) -> dict:
        """Fully close a RETURNED loan after fee and manufactured-payment settlement.

        Args:
            loan_id: Loan id, slo_... format.
            reason: Closing reason.

        Returns:
            {loan_id, status, reason, updated_at}.
        """
        loan = self._get_loan(loan_id)
        if loan is None:
            return self._err("ENTITY_NOT_FOUND", "Loan not found.", 404, loan_id)
        if loan.status != "RETURNED":
            return self._err("INVALID_STATE", f"Loan must be RETURNED to close (current {loan.status}).", 409, loan_id)
        for mp in loan.manufactured_payments:
            if mp.status != "PAID":
                return self._err("OUTSTANDING_OBLIGATION",
                                 f"Manufactured payment {mp.mp_id} still {mp.status}; close blocked.", 409, loan_id)
        for mc in loan.margin_calls:
            if mc.status == "ISSUED":
                return self._err("OUTSTANDING_OBLIGATION",
                                 f"Margin call {mc.margin_call_id} still outstanding; close blocked.", 409, loan_id)
        for bi in loan.buy_ins:
            if bi.status != "SETTLED":
                return self._err("OUTSTANDING_OBLIGATION",
                                 f"Buy-in {bi.buy_in_id} not settled; close blocked.", 409, loan_id)
        loan.status = "CLOSED"
        self._update_loan_meta(loan)
        self._add_event("CLOSE_LOAN", loan_id, {"reason": reason})
        return {"loan_id": loan_id, "status": "CLOSED", "reason": reason, "updated_at": loan.updated_at}

    # ------------------------------------------------------------------
    # Collateral & valuation
    # ------------------------------------------------------------------

    @tool
    def post_collateral(self, loan_id: str, collateral_type: str, instrument_id: Optional[str] = None,
                        quantity: Optional[int] = None, amount_minor: Optional[int] = None) -> dict:
        """Post additional cash or securities collateral.

        Args:
            loan_id: Loan id, slo_... format.
            collateral_type: CASH, GOV_DEBT, or EQUITY.
            instrument_id: Required for non-cash collateral.
            quantity: Required for non-cash collateral.
            amount_minor: Required for cash collateral.

        Returns:
            The CollateralPosition plus loan margin update.
        """
        if collateral_type not in ("CASH", "GOV_DEBT", "EQUITY"):
            return self._err("INVALID_PARAMETER", f"Invalid collateral_type '{collateral_type}'.", 422)
        loan = self._get_loan(loan_id)
        if loan is None:
            return self._err("ENTITY_NOT_FOUND", "Loan not found.", 404, loan_id)
        if loan.status not in ("SETTLED", "MARGIN_CALL_PENDING", "ON_CALL"):
            return self._err("INVALID_STATE", f"Loan {loan_id} cannot post collateral in state {loan.status}.", 409, loan_id)

        haircut = {"CASH": 0, "GOV_DEBT": 200, "EQUITY": 500}[collateral_type]
        ratio_str = self.config.desk_profile.margin_ratios.get(collateral_type, "100.00%")

        if collateral_type == "CASH":
            if amount_minor is None or amount_minor <= 0:
                return self._err("INVALID_PARAMETER", "amount_minor required for cash collateral.", 422)
            value_minor = amount_minor
            accounted = int(value_minor * (1 - haircut / 10000.0))
            unit_price = 0
            qty = 0
            inst = None
        else:
            if instrument_id is None or quantity is None or quantity <= 0:
                return self._err("INVALID_PARAMETER", "instrument_id and quantity required for non-cash collateral.", 422)
            inst = self.config.instruments.get(instrument_id)
            if inst is None:
                return self._err("INVALID_PARAMETER", f"Instrument {instrument_id} not found.", 422)
            if not inst.collateral_eligible:
                return self._err("INVALID_PARAMETER", f"Instrument {inst.symbol} not collateral-eligible.", 422)
            unit_price = inst.current_price_minor
            value_minor = quantity * unit_price
            accounted = int(value_minor * (1 - haircut / 10000.0))
            qty = quantity

        if accounted <= 0:
            return self._err("INSUFFICIENT_COLLATERAL_VALUE", "Collateral value is zero after haircut.", 422)

        self.config.collateral_seq += 1
        cp = CollateralPosition(
            collateral_id=f"col_{self.config.collateral_seq:04d}", loan_id=loan_id,
            collateral_type=collateral_type, instrument_id=inst.instrument_id if inst else None, quantity=qty,
            unit_price_minor=unit_price, value_minor=value_minor, haircut_bps=haircut,
            accounted_value_minor=accounted, margin_ratio=ratio_str, status="POSTED", posted_at=self._ts(),
        )
        loan.collateral_positions.append(cp)

        self._recompute_margin(loan, self._top_loaned_value(loan))
        self._update_loan_meta(loan)
        self._add_event("POST_COLLATERAL", loan_id, {"collateral_id": cp.collateral_id})
        return {
            **cp.model_dump(),
            "collateral_value_minor": loan.collateral_value_minor,
            "margin_shortfall_minor": loan.margin_shortfall_minor,
        }

    @tool
    def return_collateral(self, collateral_id: str, reason: str) -> dict:
        """Return excess or matched collateral to the borrower.

        Args:
            collateral_id: Collateral position id, col_... format.
            reason: Return rationale.

        Returns:
            {collateral_id, status, loan_id, collateral_value_minor, margin_shortfall_minor, reason}.
        """
        cp = None
        loan = None
        for l in self.config.loans.values():
            for c in l.collateral_positions:
                if c.collateral_id == collateral_id:
                    cp = c
                    loan = l
                    break
            if cp:
                break
        if cp is None:
            return self._err("ENTITY_NOT_FOUND", "Collateral position not found.", 404)
        if cp.status != "POSTED":
            return self._err("INVALID_STATE", f"Collateral {collateral_id} not POSTED.", 409, loan.loan_id)
        if loan.margin_shortfall_minor > 0:
            return self._err("MARGIN_SHORTFALL_OUTSTANDING",
                             f"Cannot return collateral while shortfall {loan.margin_shortfall_minor} is outstanding.",
                             409, loan.loan_id)
        cp.status = "RETURNED"
        cp.accounted_value_minor = 0
        if cp.collateral_type == "CASH":
            cp.value_minor = 0
        else:
            cp.quantity = 0
            cp.value_minor = 0
        self._recompute_margin(loan, self._top_loaned_value(loan))
        self._update_loan_meta(loan)
        self._add_event("RETURN_COLLATERAL", loan.loan_id, {"collateral_id": collateral_id, "reason": reason})
        return {"collateral_id": collateral_id, "status": "RETURNED", "loan_id": loan.loan_id,
                "collateral_value_minor": loan.collateral_value_minor,
                "margin_shortfall_minor": loan.margin_shortfall_minor, "reason": reason}

    @tool
    def run_daily_valuation(self, loan_id: str, security_price_minor: Optional[int] = None,
                            as_of: Optional[str] = None) -> dict:
        """Mark both the security and collateral legs at valuation_time.

        Args:
            loan_id: Loan id, slo_... format.
            security_price_minor: Override price in USD cents.
            as_of: Valuation date; default today.

        Returns:
            The Valuation.
        """
        loan = self._get_loan(loan_id)
        if loan is None:
            return self._err("ENTITY_NOT_FOUND", "Loan not found.", 404, loan_id)
        if loan.status not in ("SETTLED", "ON_CALL", "MARGIN_CALL_PENDING"):
            return self._err("INVALID_STATE", "Loan must be SETTLED to run valuation.", 409, loan_id)
        inst = self.config.instruments.get(loan.instrument_id)
        price = security_price_minor if security_price_minor is not None else (inst.current_price_minor if inst else 0)
        if price <= 0:
            return self._err("INVALID_PARAMETER", "security_price_minor must be positive.", 422)
        security_value = price * loan.remaining_qty
        ratio = self._ratio_float(self._margin_ratio_for_loan(loan))
        margin_required = int(security_value * ratio)
        collateral_value = self._market_collateral(loan)
        shortfall = margin_required - collateral_value

        valuation_date = as_of or self._today().isoformat()
        try:
            date.fromisoformat(valuation_date)
        except ValueError:
            return self._err("INVALID_PARAMETER", f"Invalid as_of date '{valuation_date}'.", 422)

        status = "COLLATERAL_OK" if shortfall == 0 else ("UNDER_COLLATERALIZED" if shortfall > 0 else "OVER_COLLATERALIZED")
        self.config.valuation_seq += 1
        val = Valuation(
            valuation_id=f"val_{self.config.valuation_seq:04d}", loan_id=loan_id, valuation_date=valuation_date,
            security_price_minor=price, security_value_minor=security_value,
            collateral_value_minor=collateral_value, margin_required_minor=margin_required,
            margin_shortfall_minor=shortfall, status=status, created_at=self._ts(),
        )
        loan.valuations.append(val)
        loan.loaned_value_minor = security_value
        loan.margin_required_minor = margin_required
        loan.collateral_value_minor = collateral_value
        loan.margin_shortfall_minor = shortfall
        if security_price_minor is not None and inst is not None:
            inst.current_price_minor = security_price_minor
        self._update_loan_meta(loan)
        self._add_event("RUN_VALUATION", loan_id, {"valuation_id": val.valuation_id, "status": status})
        return val.model_dump()

    def _add_hours(self, iso_dt: str, hours: int) -> str:
        try:
            dt = datetime.fromisoformat(iso_dt)
        except ValueError:
            dt = datetime.fromisoformat(iso_dt + "+00:00")
        if dt.tzinfo is None:
            base_dt = dt + timedelta(hours=hours)
            return base_dt.isoformat()
        naive = dt.replace(tzinfo=None) + timedelta(hours=hours)
        off = dt.utcoffset()
        off_str = ""
        if off is not None:
            total = int(off.total_seconds())
            sign = "+" if total >= 0 else "-"
            total = abs(total)
            off_str = f"{sign}{total // 3600:02d}:{total % 3600 // 60:02d}"
        return naive.isoformat() + off_str

    @tool
    def issue_margin_call(self, loan_id: str, amount_due_minor: Optional[int] = None) -> dict:
        """Raise a MarginCall for the current shortfall with a 24-hour due_by window.

        Args:
            loan_id: Loan id, slo_... format.
            amount_due_minor: Optional override of the shortfall amount.

        Returns:
            The MarginCall.
        """
        loan = self._get_loan(loan_id)
        if loan is None:
            return self._err("ENTITY_NOT_FOUND", "Loan not found.", 404, loan_id)
        if loan.status not in ("SETTLED", "ON_CALL", "RETURNED_PARTIAL"):
            return self._err("INVALID_STATE", f"Loan {loan_id} cannot issue a margin call in state {loan.status}.", 409, loan_id)
        for mc in loan.margin_calls:
            if mc.status == "ISSUED":
                return self._err("MARGIN_CALL_ALREADY_ISSUED",
                                 f"A margin call {mc.margin_call_id} is already outstanding.", 409, loan_id)
        amount = amount_due_minor if amount_due_minor is not None else loan.margin_shortfall_minor
        if amount <= 0:
            return self._err("NO_SHORTFALL", "No margin shortfall to call.", 422, loan_id)
        if amount < self.config.desk_profile.min_margin_topup_amount_minor:
            return self._err("NO_SHORTFALL",
                             f"Shortfall {amount} below floor {self.config.desk_profile.min_margin_topup_amount_minor}.",
                             422, loan_id)
        issue_time = self._ts()
        due_by = self._add_hours(issue_time, self.config.desk_profile.policy_windows.get("margin_call_settlement_hours", 24))
        self.config.margin_call_seq += 1
        mc = MarginCall(
            margin_call_id=f"mcl_{self.config.margin_call_seq:04d}", loan_id=loan_id,
            valuation_date=self._today().isoformat(), amount_due_minor=amount,
            amount_covered_minor=0, amount_uncovered_minor=amount, status="ISSUED",
            issue_time=issue_time, due_by=due_by, responded_at=None,
        )
        loan.margin_calls.append(mc)
        loan.status = "MARGIN_CALL_PENDING"
        self._update_loan_meta(loan)
        self._add_event("ISSUE_MARGIN_CALL", loan_id, {"margin_call_id": mc.margin_call_id, "amount": amount})
        return mc.model_dump()

    @tool
    def respond_to_margin_call(self, margin_call_id: str, amount_covered_minor: int,
                               collateral_id: Optional[str] = None) -> dict:
        """Borrower covers a margin call.

        Args:
            margin_call_id: Margin call id, mcl_... format.
            amount_covered_minor: Amount covered by the borrower.
            collateral_id: Optional collateral position applied to the cover.

        Returns:
            Cover result.
        """
        mc = None
        loan = None
        for l in self.config.loans.values():
            for c in l.margin_calls:
                if c.margin_call_id == margin_call_id:
                    mc = c
                    loan = l
                    break
            if mc:
                break
        if mc is None:
            return self._err("ENTITY_NOT_FOUND", "Margin call not found.", 404)
        if mc.status != "ISSUED":
            return self._err("INVALID_STATE", f"Margin call {margin_call_id} not ISSUED.", 409, loan.loan_id)
        now = self._now()
        if now > mc.due_by:
            mc.status = "DEFAULTED"
            self._update_loan_meta(loan)
            return self._err("INVALID_STATE", f"Margin call {margin_call_id} window elapsed; DEFAULTED.", 409, loan.loan_id)
        if amount_covered_minor <= 0:
            return self._err("INSUFFICIENT_COVER", "amount_covered_minor must be positive.", 422, loan.loan_id)
        if collateral_id:
            cp = None
            for c in loan.collateral_positions:
                if c.collateral_id == collateral_id:
                    cp = c
                    break
            if cp is None or cp.status != "POSTED":
                return self._err("INVALID_STATE", f"Collateral {collateral_id} not available.", 409, loan.loan_id)
        cover = amount_covered_minor
        # Determine effective uncollateralized amount
        uncollateralized = mc.amount_uncovered_minor
        new_uncovered = uncollateralized - cover
        if new_uncovered > 0:
            return self._err("INSUFFICIENT_COVER",
                             f"Cover {cover} is less than the {uncollateralized} outstanding.", 422, loan.loan_id)

        mc.amount_covered_minor = amount_covered_minor
        mc.amount_uncovered_minor = 0
        mc.status = "COVERED"
        mc.responded_at = self._now()
        loan.margin_shortfall_minor = 0
        loan.collateral_value_minor += cover
        loan.status = "SETTLED"
        self._post_cash(loan, "VARIATION_MARGIN", amount_covered_minor, "CREDIT")
        self._update_loan_meta(loan)
        self._add_event("RESPOND_MARGIN_CALL", loan.loan_id, {"margin_call_id": margin_call_id, "cover": cover})
        return {"margin_call_id": margin_call_id, "status": "COVERED", "amount_covered_minor": amount_covered_minor,
                "amount_uncovered_minor": 0, "loan_id": loan.loan_id, "loan_status": "SETTLED",
                "responded_at": mc.responded_at}

    def _now(self) -> str:
        return self.config.current_time

    def _post_cash(self, loan: SecuritiesLoan, ctype: str, amount: int, direction: str) -> None:
        self.config.cash_txn_seq += 1
        loan.cash_transactions.append(CashTransaction(
            cash_txn_id=f"ctx_{self.config.cash_txn_seq:04d}", loan_id=loan.loan_id, type=ctype,
            amount_minor=amount, currency="USD", direction=direction, booked_at=self._ts(),
        ))

    # ------------------------------------------------------------------
    # Corporate actions & entitlements
    # ------------------------------------------------------------------

    @tool
    def announce_corporate_action(self, instrument_id: str, type: str, ex_date: str, record_date: str,
                                  pay_date: str, amount_per_share_minor: Optional[int] = None,
                                  ratio: Optional[str] = None, description: str = "") -> dict:
        """Announce (ingest) an inbound issuer corporate action on a lendable instrument.

        Args:
            instrument_id: Instrument id the action applies to.
            type: CASH_DIVIDEND, STOCK_DIVIDEND, SPLIT, MERGER, or RIGHTS.
            ex_date: Ex-date.
            record_date: Record date.
            pay_date: Payment date.
            amount_per_share_minor: Cash dividend per share in USD cents (CASH_DIVIDEND).
            ratio: Split ratio, e.g. 2:1.
            description: Human-readable description.

        Returns:
            The new CorporateAction in ANNOUNCED status.
        """
        if type not in ("CASH_DIVIDEND", "STOCK_DIVIDEND", "SPLIT", "MERGER", "RIGHTS"):
            return self._err("INVALID_PARAMETER", f"Invalid corporate action type '{type}'.", 422)
        inst = self.config.instruments.get(instrument_id)
        if inst is None:
            return self._err("INVALID_PARAMETER", f"Instrument {instrument_id} not found.", 422)
        try:
            ex_d = date.fromisoformat(ex_date)
            rec_d = date.fromisoformat(record_date)
            pay_d = date.fromisoformat(pay_date)
        except ValueError:
            return self._err("INVALID_PARAMETER", "Invalid ex_date, record_date, or pay_date.", 422)
        if not (ex_d <= rec_d and rec_d <= pay_d):
            return self._err("INVALID_PARAMETER", "Dates must satisfy ex_date <= record_date <= pay_date.", 422)
        if type == "CASH_DIVIDEND":
            if amount_per_share_minor is None or amount_per_share_minor < 0:
                return self._err("INVALID_PARAMETER", "amount_per_share_minor required for CASH_DIVIDEND.", 422)
        elif ratio is None:
            return self._err("INVALID_PARAMETER", "ratio required for non-dividend corporate actions.", 422)

        ca_id = f"ca_{len(self.config.corporate_actions) + 1:03d}"
        n = 1
        while ca_id in self.config.corporate_actions:
            ca_id = f"ca_{len(self.config.corporate_actions) + 1 + n:03d}"
            n += 1
        ca = CorporateAction(
            corporate_action_id=ca_id, instrument_id=inst.instrument_id, symbol=inst.symbol, type=type,
            ex_date=ex_d.isoformat(), record_date=rec_d.isoformat(), pay_date=pay_d.isoformat(),
            amount_per_share_minor=amount_per_share_minor, ratio=ratio, status="ANNOUNCED",
            description=description,
        )
        self.config.corporate_actions[ca_id] = ca
        self._add_event("ANNOUNCE_CORP_ACTION", None, {"corporate_action_id": ca_id, "type": type})
        return ca.model_dump()

    @tool
    def mark_return_failed(self, return_id: str, reason: str = "") -> dict:
        """Mark a PENDING/DUE return as FAILED, permitting buy-in recovery.

        Typically invoked when a return passes its due_date without delivery.

        Args:
            return_id: Return instruction id, ret_... format.
            reason: Failure rationale.

        Returns:
            {return_id, status, due_date, loan_id}.
        """
        ret = None
        loan = None
        for l in self.config.loans.values():
            for r in l.returns:
                if r.return_id == return_id:
                    ret = r
                    loan = l
                    break
            if ret:
                break
        if ret is None:
            return self._err("ENTITY_NOT_FOUND", "Return not found.", 404)
        if ret.status not in ("PENDING", "DUE"):
            return self._err("INVALID_STATE", f"Return {return_id} in state {ret.status}; only PENDING/DUE can fail.", 409, loan.loan_id)
        ret.status = "FAILED"
        self._update_loan_meta(loan)
        self._add_event("RETURN_FAIL", loan.loan_id, {"return_id": return_id, "reason": reason})
        return {"return_id": return_id, "status": "FAILED", "due_date": ret.due_date, "loan_id": loan.loan_id}

    @tool
    def list_corporate_actions(self, instrument_id: Optional[str] = None, type: Optional[str] = None,
                               status: Optional[str] = None, from_ex_date: Optional[str] = None,
                               to_ex_date: Optional[str] = None) -> dict:
        """Inbound issuer announcements to apply to lendable instruments.

        Args:
            instrument_id: Filter by instrument.
            type: Filter by corporate action type.
            status: Filter by status.
            from_ex_date: Inclusive ex-date lower bound.
            to_ex_date: Inclusive ex-date upper bound.

        Returns:
            Envelope {data, meta}.
        """
        rows = []
        for ca in self.config.corporate_actions.values():
            if instrument_id and ca.instrument_id != instrument_id:
                continue
            if type and ca.type != type:
                continue
            if status and ca.status != status:
                continue
            if from_ex_date and ca.ex_date < from_ex_date:
                continue
            if to_ex_date and ca.ex_date > to_ex_date:
                continue
            rows.append(ca)
        rows.sort(key=lambda c: c.ex_date)
        return {"data": [c.model_dump() for c in rows], "meta": {"total_results": len(rows)}}

    @tool
    def apply_corporate_action(self, corporate_action_id: str) -> dict:
        """Apply an inbound issuer announcement to the instrument and any open loans.

        Args:
            corporate_action_id: Corporate action id, ca_... format.

        Returns:
            Apply result.
        """
        ca = self.config.corporate_actions.get(corporate_action_id)
        if ca is None:
            return self._err("ENTITY_NOT_FOUND", "Corporate action not found.", 404)
        if ca.status != "ANNOUNCED":
            return self._err("INVALID_STATE", f"Corporate action {corporate_action_id} not ANNOUNCED.", 409)
        open_loans = [l for l in self.config.loans.values()
                      if l.instrument_id == ca.instrument_id and l.status not in
                      ("RETURNED", "CLOSED", "CANCELED") and l.remaining_qty > 0]
        if not open_loans:
            return self._err("NO_OPEN_LOAN", f"No open loan on instrument {ca.instrument_id}; action not applied.", 409)

        if ca.type == "CASH_DIVIDEND":
            ca.on_loan_impact = "MANUFACTURED_PAYMENT"
            return_id = None
            for loan in open_loans:
                loan.corporate_action_status = "MANUFACTURED_PAYMENT"
                self._update_loan_meta(loan)
        else:
            ca.on_loan_impact = "MANDATORY_RETURN"
            return_id = None
            record_date = date.fromisoformat(ca.record_date)
            for loan in open_loans:
                loan.corporate_action_status = "PENDING_RETURN"
                requested = self._today()
                self.config.return_seq += 1
                ret = ReturnInstruction(
                    return_id=f"ret_{self.config.return_seq:04d}", loan_id=loan.loan_id, type="CORP_ACTION",
                    quantity=loan.remaining_qty, status="PENDING", requested_date=requested.isoformat(),
                    due_date=record_date.isoformat(),
                )
                loan.returns.append(ret)
                if loan.status in ("SETTLED", "MARGIN_CALL_PENDING"):
                    loan.status = "ON_CALL"
                self._update_loan_meta(loan)
                return_id = ret.return_id

        ca.status = "APPLIED"
        inst = self.config.instruments.get(ca.instrument_id)
        if inst is not None and ca.corporate_action_id not in inst.corporate_actions:
            inst.corporate_actions.append(ca.corporate_action_id)
        first_loan = open_loans[0]
        self._add_event("APPLY_CORP_ACTION", first_loan.loan_id,
                        {"corporate_action_id": corporate_action_id, "impact": ca.on_loan_impact})
        return {"corporate_action_id": corporate_action_id, "instrument_id": ca.instrument_id,
                "status": "APPLIED", "on_loan_impact": ca.on_loan_impact, "loan_id": first_loan.loan_id,
                "return_id": return_id}

    @tool
    def calculate_manufactured_payment(self, loan_id: str, corporate_action_id: str) -> dict:
        """Compute the gross, withheld, and net manufactured payment.

        Args:
            loan_id: Loan id, slo_... format.
            corporate_action_id: Corporate action id, ca_... format.

        Returns:
            The ManufacturedPayment.
        """
        loan = self._get_loan(loan_id)
        if loan is None:
            return self._err("ENTITY_NOT_FOUND", "Loan not found.", 404, loan_id)
        ca = self.config.corporate_actions.get(corporate_action_id)
        if ca is None:
            return self._err("ENTITY_NOT_FOUND", "Corporate action not found.", 404)
        if ca.type != "CASH_DIVIDEND":
            return self._err("INVALID_STATE", "Manufactured payments only for CASH_DIVIDEND.", 409, loan_id)
        if ca.status != "APPLIED":
            return self._err("INVALID_STATE", f"Corporate action {corporate_action_id} not APPLIED.", 409, loan_id)
        if loan.instrument_id != ca.instrument_id:
            return self._err("NO_ENTITLEMENT", "Loan is on a different instrument.", 409, loan_id)
        if loan.remaining_qty <= 0:
            return self._err("NO_ENTITLEMENT", "Loan has no on-loan quantity.", 409, loan_id)
        for mp in loan.manufactured_payments:
            if mp.corporate_action_id == corporate_action_id:
                return self._err("INVALID_STATE", f"Manufactured payment {mp.mp_id} already calculated.", 409, loan_id)
        amount_per_share = ca.amount_per_share_minor or 0
        gross = amount_per_share * loan.remaining_qty
        tax = int(gross * 0.25)
        net = gross - tax
        self.config.manufactured_payment_seq += 1
        mp = ManufacturedPayment(
            mp_id=f"mpr_{self.config.manufactured_payment_seq:04d}", loan_id=loan_id,
            corporate_action_id=corporate_action_id, type="DIVIDEND", gross_amount_minor=gross,
            tax_withheld_minor=tax, net_amount_minor=net, ex_date=ca.ex_date, record_date=ca.record_date,
            pay_date=ca.pay_date, status="CALCULATED", paid_at=None,
        )
        loan.manufactured_payments.append(mp)
        loan.corporate_action_status = "MANUFACTURED_PAYMENT"
        self._update_loan_meta(loan)
        self._add_event("CALCULATE_MP", loan_id, {"mp_id": mp.mp_id, "net": net})
        return mp.model_dump()

    @tool
    def process_manufactured_payment(self, mp_id: str, net_amount_received: Optional[int] = None,
                                     paid_at: Optional[str] = None) -> dict:
        """Record the borrower delivering the manufactured payment on pay_date.

        Args:
            mp_id: Manufactured payment id, mpr_... format.
            net_amount_received: Optional net amount received override.
            paid_at: Optional payment timestamp.

        Returns:
            Process result.
        """
        mp = None
        loan = None
        for l in self.config.loans.values():
            for m in l.manufactured_payments:
                if m.mp_id == mp_id:
                    mp = m
                    loan = l
                    break
            if mp:
                break
        if mp is None:
            return self._err("ENTITY_NOT_FOUND", "Manufactured payment not found.", 404)
        if mp.status == "PAID":
            return self._err("INVALID_STATE", f"Manufactured payment {mp_id} already PAID.", 409, loan.loan_id)
        if mp.status not in ("CALCULATED", "DUE"):
            return self._err("INVALID_STATE", f"Manufactured payment {mp_id} in state {mp.status}.", 409, loan.loan_id)
        window = self.config.desk_profile.policy_windows.get("manufactured_payment_settlement_days", 0)
        pay = date.fromisoformat(mp.pay_date)
        due_date = pay + timedelta(days=window)
        if self._today() > due_date:
            return self._err("PAYMENT_OVERDUE", "Manufactured payment is overdue; cannot process.", 409, loan.loan_id)
        net = net_amount_received if net_amount_received is not None else mp.net_amount_minor
        if net is None or net <= 0:
            return self._err("INVALID_PARAMETER", "net_amount_received must be positive.", 422, loan.loan_id)
        if paid_at is not None:
            try:
                datetime.fromisoformat(paid_at)
            except ValueError:
                return self._err("INVALID_PARAMETER", f"Invalid paid_at '{paid_at}'.", 422, loan.loan_id)
        mp.status = "PAID"
        mp.paid_at = paid_at or self._ts()
        mp.net_amount_minor = net
        self._post_cash(loan, "MANUFACTURED_PAYMENT", net, "CREDIT")
        self._update_loan_meta(loan)
        self._add_event("PROCESS_MP", loan.loan_id, {"mp_id": mp_id, "net": net})
        return {"mp_id": mp_id, "status": "PAID", "net_amount_minor": net, "paid_at": mp.paid_at,
                "cash_txn_id": loan.cash_transactions[-1].cash_txn_id}

    # ------------------------------------------------------------------
    # Fees & settlement
    # ------------------------------------------------------------------

    @tool
    def compute_loan_fee(self, loan_id: str, as_of: Optional[str] = None) -> dict:
        """Accrue the fee or rebate on a loan up to an as-of date.

        Args:
            loan_id: Loan id, slo_... format.
            as_of: Accrual end date; default today.

        Returns:
            {loan_id, gross_amount_minor, net_amount_minor, cumulative_fee_minor, as_of, days}.
        """
        loan = self._get_loan(loan_id)
        if loan is None:
            return self._err("ENTITY_NOT_FOUND", "Loan not found.", 404, loan_id)
        if loan.status in ("PENDING_SETTLEMENT", "CANCELED"):
            return self._err("INVALID_STATE", "Loan not in a fee-accruing state.", 409, loan_id)
        if as_of:
            try:
                as_of_date = date.fromisoformat(as_of)
            except ValueError:
                return self._err("INVALID_PARAMETER", f"Invalid as_of date '{as_of}'.", 422)
        else:
            as_of_date = self._today()
        days = self._days_for_fee(loan, as_of_date)
        gross = self._accrued_fee(loan, as_of_date)
        return {
            "loan_id": loan_id, "gross_amount_minor": gross, "net_amount_minor": gross,
            "cumulative_fee_minor": loan.cumulative_fee_minor + gross, "as_of": as_of_date.isoformat(), "days": days,
        }

    @tool
    def record_fee_settlement(self, loan_id: str, amount_minor: Optional[int] = None,
                              paid_at: Optional[str] = None) -> dict:
        """Post a FEE or REBATE CashTransaction and update cumulative_fee_minor.

        Args:
            loan_id: Loan id, slo_... format.
            amount_minor: Amount to settle; default accrued amount.
            paid_at: Optional settlement timestamp.

        Returns:
            Settlement result.
        """
        loan = self._get_loan(loan_id)
        if loan is None:
            return self._err("ENTITY_NOT_FOUND", "Loan not found.", 404, loan_id)
        if loan.status in ("PENDING_SETTLEMENT", "CANCELED"):
            return self._err("INVALID_STATE", "Loan not in a fee-settling state.", 409, loan_id)
        accrued = self._accrued_fee(loan, self._today())
        amount = amount_minor if amount_minor is not None else accrued
        if amount < 0:
            return self._err("INVALID_PARAMETER", "amount_minor must be non-negative.", 422, loan_id)
        if amount != accrued:
            return self._err("INVALID_STATE", f"Amount {amount} does not match accrued fee {accrued}.", 409, loan_id)
        spread = self._fee_spread(loan)
        ctype = "FEE" if spread > 0 else "REBATE"
        self._post_cash(loan, ctype, amount, "CREDIT")
        loan.cumulative_fee_minor += amount
        self._update_loan_meta(loan)
        self._add_event("SETTLE_FEE", loan_id, {"amount": amount, "type": ctype})
        ctx = loan.cash_transactions[-1]
        return {"cash_txn_id": ctx.cash_txn_id, "loan_id": loan_id, "type": ctype, "amount_minor": amount,
                "direction": "CREDIT", "cumulative_fee_minor": loan.cumulative_fee_minor, "booked_at": ctx.booked_at}

    # ------------------------------------------------------------------
    # Buy-in recovery
    # ------------------------------------------------------------------

    @tool
    def create_buy_in(self, return_id: Optional[str] = None, loan_id: Optional[str] = None,
                      quantity: Optional[int] = None, reason: str = "") -> dict:
        """Initiate a market purchase after a return fail on its due_date.

        Args:
            return_id: Failed return id to buy in against.
            loan_id: Loan id, slo_... format; required if return_id omitted.
            quantity: Quantity to buy in.
            reason: Buy-in rationale.

        Returns:
            The BuyIn.
        """
        ret = None
        loan = None
        if return_id:
            for l in self.config.loans.values():
                for r in l.returns:
                    if r.return_id == return_id:
                        ret = r
                        loan = l
                        break
                if ret:
                    break
            if ret is None:
                return self._err("ENTITY_NOT_FOUND", "Return not found.", 404)
            if ret.status != "FAILED":
                return self._err("RETURN_NOT_FAILED", f"Return {return_id} is not in FAILED state.", 409, loan.loan_id)
            buy_qty = quantity if quantity is not None else ret.quantity
            trigger = "CORP_ACTION_FAIL" if ret.type == "CORP_ACTION" else "RETURN_FAIL"
        else:
            if loan_id is None:
                return self._err("INVALID_PARAMETER", "loan_id required when return_id omitted.", 422)
            loan = self._get_loan(loan_id)
            if loan is None:
                return self._err("ENTITY_NOT_FOUND", "Loan not found.", 404, loan_id)
            if quantity is None or quantity <= 0:
                return self._err("INVALID_PARAMETER", "quantity required when return_id omitted.", 422)
            failed = [r for r in loan.returns if r.status == "FAILED"]
            if not failed:
                return self._err("RETURN_NOT_FAILED", "No FAILED return on loan.", 409, loan_id)
            ret = failed[0]
            buy_qty = quantity
            trigger = "CORP_ACTION_FAIL" if ret.type == "CORP_ACTION" else "RETURN_FAIL"

        if loan.status not in ("ON_CALL", "RETURNED_PARTIAL", "SETTLED", "MARGIN_CALL_PENDING"):
            return self._err("INVALID_STATE", f"Loan {loan.loan_id} cannot enter buy-in from {loan.status}.", 409, loan.loan_id)
        if buy_qty <= 0 or buy_qty > loan.remaining_qty:
            return self._err("INVALID_PARAMETER",
                             f"buy-in quantity {buy_qty} invalid (remaining {loan.remaining_qty}).", 422, loan.loan_id)
        self.config.buy_in_seq += 1
        bi = BuyIn(
            buy_in_id=f"buy_{self.config.buy_in_seq:04d}", loan_id=loan.loan_id, quantity=buy_qty,
            trigger=trigger, status="INITIATED", initiated_at=self._ts(),
        )
        loan.buy_ins.append(bi)
        loan.status = "BUY_IN"
        self._update_loan_meta(loan)
        self._add_event("CREATE_BUY_IN", loan.loan_id, {"buy_in_id": bi.buy_in_id, "quantity": buy_qty})
        return bi.model_dump()

    @tool
    def resolve_buy_in(self, buy_in_id: str, purchase_price_minor: int, settled_at: Optional[str] = None) -> dict:
        """Record the purchase price, compute difference owed by borrower, and settle the buy-in.

        Args:
            buy_in_id: Buy-in id, buy_... format.
            purchase_price_minor: Price paid in USD cents.
            settled_at: Optional settlement timestamp.

        Returns:
            Resolve result.
        """
        bi = None
        loan = None
        for l in self.config.loans.values():
            for b in l.buy_ins:
                if b.buy_in_id == buy_in_id:
                    bi = b
                    loan = l
                    break
            if bi:
                break
        if bi is None:
            return self._err("ENTITY_NOT_FOUND", "Buy-in not found.", 404)
        if bi.status != "INITIATED":
            return self._err("INVALID_STATE", "Buy-in must be INITIATED to resolve.", 409, loan.loan_id)
        if purchase_price_minor <= 0:
            return self._err("INVALID_PARAMETER", "purchase_price_minor must be positive.", 422, loan.loan_id)
        if settled_at is not None:
            try:
                datetime.fromisoformat(settled_at)
            except ValueError:
                return self._err("INVALID_PARAMETER", f"Invalid settled_at '{settled_at}'.", 422, loan.loan_id)
        inst = self.config.instruments.get(loan.instrument_id)
        loan_price = inst.current_price_minor if inst else (loan.loaned_value_minor // max(loan.qty, 1))
        amount = bi.quantity * purchase_price_minor
        located_amount = bi.quantity * loan_price
        difference = max(0, amount - located_amount)
        bi.purchase_price_minor = purchase_price_minor
        bi.amount_minor = amount
        bi.difference_minor = difference
        bi.status = "SETTLED"
        bi.settled_at = settled_at or self._ts()
        loan.remaining_qty = max(0, loan.remaining_qty - bi.quantity)
        loan.returned_qty += bi.quantity
        if inst is not None:
            inst.available_quantity += bi.quantity
        if loan.remaining_qty == 0:
            loan.return_date = self._today().isoformat()
        loan.status = "RETURNED"
        loan.return_date = loan.return_date or self._today().isoformat()
        self._update_loan_meta(loan)
        self._add_event("RESOLVE_BUY_IN", loan.loan_id, {"buy_in_id": buy_in_id, "difference": difference})
        return {"buy_in_id": buy_in_id, "status": "SETTLED", "purchase_price_minor": purchase_price_minor,
                "amount_minor": amount, "difference_minor": difference, "settled_at": bi.settled_at}

    # ------------------------------------------------------------------
    # Compliance & deadlines
    # ------------------------------------------------------------------

    def _month_end_report_due(self, today: date) -> date:
        if today.month == 12:
            year, month = today.year + 1, 1
        else:
            year, month = today.year, today.month + 1
        month_end = date(year, month, 1) - timedelta(days=1)
        return month_end + timedelta(days=14)

    def _derive_deadlines(self, include_overdue: bool = True) -> List[dict]:
        today = self._today()
        cnt = self.config.deadline_seq
        deadlines = []
        for loan in self.config.loans.values():
            lid = loan.loan_id
            for mc in loan.margin_calls:
                if mc.status == "ISSUED":
                    due = date.fromisoformat(mc.due_by[:10])
                    days = (due - today).days
                    cnt += 1
                    deadlines.append({
                        "deadline_id": f"dl_{cnt:04d}", "kind": "MARGIN_CALL", "loan_id": lid,
                        "subject": f"MarginCall {mc.margin_call_id} due", "basis_date": mc.valuation_date,
                        "due_date": mc.due_by[:10], "days_remaining": days, "status": _dl_status(days),
                        "consequence": "Borrower default event; desk may close loan and buy in collateral",
                    })
            for mp in loan.manufactured_payments:
                if mp.status != "PAID":
                    due = date.fromisoformat(mp.pay_date)
                    days = (due - today).days
                    cnt += 1
                    deadlines.append({
                        "deadline_id": f"dl_{cnt:04d}", "kind": "MANUFACTURED_PAYMENT", "loan_id": lid,
                        "subject": f"MP {mp.mp_id} due", "basis_date": today.isoformat(), "due_date": mp.pay_date,
                        "days_remaining": days, "status": _dl_status(days),
                        "consequence": "Borrower must deliver on pay_date; else compliance violation",
                    })
            for rt in loan.returns:
                if rt.status in ("PENDING", "DUE", "FAILED"):
                    due = date.fromisoformat(rt.due_date)
                    days = (due - today).days
                    kind = "RECALL" if rt.type in ("RECALL", "CORP_ACTION") else "RETURN"
                    cnt += 1
                    deadlines.append({
                        "deadline_id": f"dl_{cnt:04d}", "kind": kind, "loan_id": lid,
                        "subject": f"{rt.type} return {rt.return_id} due", "basis_date": rt.requested_date,
                        "due_date": rt.due_date, "days_remaining": days, "status": _dl_status(days),
                        "consequence": "Failed return permits buy-in and compliance violation",
                    })
            for bi in loan.buy_ins:
                if bi.status != "SETTLED":
                    days = self.config.desk_profile.policy_windows.get("buyin_dispute_days", 5)
                    cnt += 1
                    deadlines.append({
                        "deadline_id": f"dl_{cnt:04d}", "kind": "BUY_IN", "loan_id": lid,
                        "subject": f"Buy-in {bi.buy_in_id} dispute window", "basis_date": today.isoformat(),
                        "due_date": (today + timedelta(days=days)).isoformat(), "days_remaining": days,
                        "status": "PENDING", "consequence": "Buy-in must be settled before loan closes",
                    })
            if loan.loan_type == "TERM" and loan.term_end_date:
                due = date.fromisoformat(loan.term_end_date)
                days = (due - today).days
                cnt += 1
                deadlines.append({
                    "deadline_id": f"dl_{cnt:04d}", "kind": "TERM_END", "loan_id": lid,
                    "subject": f"TERM loan {lid} maturity", "basis_date": loan.open_date, "due_date": loan.term_end_date,
                    "days_remaining": days, "status": _dl_status(days),
                    "consequence": "Term end requires return; overdue triggers buy-in",
                })
        report_due = self._month_end_report_due(today)
        days = (report_due - today).days
        cnt += 1
        deadlines.append({
            "deadline_id": f"dl_{cnt:04d}", "kind": "13F2_REPORT", "loan_id": None,
            "subject": "Monthly Form SH short-position report", "basis_date": today.isoformat(),
            "due_date": report_due.isoformat(), "days_remaining": days, "status": _dl_status(days),
            "consequence": "Filing within 14 calendar days of month end, else SEC violation",
        })
        if not include_overdue:
            deadlines = [d for d in deadlines if d["status"] != "OVERDUE"]
        return deadlines

    @tool
    def list_deadlines(self, kind: Optional[str] = None, loan_id: Optional[str] = None,
                       from_due: Optional[str] = None, to_due: Optional[str] = None,
                       horizon_days: int = 14, include_overdue: bool = True) -> dict:
        """Derived obligation inventory across margin calls, manufactured payments, returns, term ends, buy-ins, and 13f-2.

        Args:
            kind: Deadline kind filter.
            loan_id: Filter by loan.
            from_due: Inclusive due-date lower bound.
            to_due: Inclusive due-date upper bound.
            horizon_days: Include only deadlines within N calendar days.
            include_overdue: Include OVERDUE deadlines.

        Returns:
            Envelope {data, meta}.
        """
        all_dl = self._derive_deadlines(include_overdue=include_overdue)
        today = self._today()
        rows = []
        for d in all_dl:
            if kind and d["kind"] != kind:
                continue
            if loan_id and d["loan_id"] != loan_id:
                continue
            if from_due and d["due_date"] < from_due:
                continue
            if to_due and d["due_date"] > to_due:
                continue
            if horizon_days is not None:
                due = date.fromisoformat(d["due_date"])
                if abs((due - today).days) > horizon_days:
                    continue
            rows.append(d)
        rows.sort(key=lambda d: d["due_date"])
        return {"data": rows, "meta": {"total_results": len(rows), "horizon_days": horizon_days}}

    @tool
    def check_compliance(self, loan_id: Optional[str] = None, as_of_date: Optional[str] = None,
                         horizon_days: int = 14) -> dict:
        """Audit gate verifying locates, manufactured payments, margin calls, returns, and 13f-2.

        Args:
            loan_id: Restrict audit to one loan.
            as_of_date: Audit date; default today.
            horizon_days: Look-ahead for upcoming obligations.

        Returns:
            {violations, as_of_date}.
        """
        as_of = as_of_date or self._today().isoformat()
        violations = []
        loans = [self._get_loan(loan_id)] if loan_id else list(self.config.loans.values())
        for loan in loans:
            if loan is None:
                continue
            lid = loan.loan_id
            if loan.status not in ("RETURNED", "CLOSED", "CANCELED"):
                inst = self.config.instruments.get(loan.instrument_id)
                if inst is None:
                    violations.append({
                        "rule": "Reg SHO 203(b)(1)", "loan_id": lid, "severity": "SEVERE",
                        "finding": f"Instrument not found for loan {lid}",
                        "consequence": "Locate cannot be verified",
                    })
                elif loan.remaining_qty > inst.available_quantity:
                    violations.append({
                        "rule": "Reg SHO 203(b)(1)", "loan_id": lid, "severity": "SEVERE",
                        "finding": f"Loan {lid} has {loan.remaining_qty} outstanding against available {inst.available_quantity}",
                        "consequence": "Locate no longer sufficient; close out required",
                    })
            for mc in loan.margin_calls:
                if mc.status == "ISSUED":
                    violations.append({
                        "rule": "GMSLA-2010 Margin", "loan_id": lid, "severity": "SEVERE",
                        "finding": f"MarginCall {mc.margin_call_id} outstanding; loan is UNDER_COLLATERALIZED",
                        "consequence": "Borrower default event; desk may close loan and buy in collateral",
                    })
            for mp in loan.manufactured_payments:
                if mp.status != "PAID" and self._today() > date.fromisoformat(mp.pay_date):
                    violations.append({
                        "rule": "GMSLA para 15", "loan_id": lid, "severity": "SEVERE",
                        "finding": f"Manufactured payment {mp.mp_id} not delivered by pay_date {mp.pay_date}",
                        "consequence": "Borrower must compensate lender; compliance violation",
                    })
            for ca in self.config.corporate_actions.values():
                if ca.on_loan_impact == "MANDATORY_RETURN" and ca.instrument_id == loan.instrument_id \
                        and ca.status != "PROCESSED":
                    for rt in loan.returns:
                        if rt.type == "CORP_ACTION" and rt.status in ("PENDING", "DUE", "FAILED") \
                                and rt.due_date > ca.record_date:
                            violations.append({
                                "rule": "GMSLA-2010 Entitlement", "loan_id": lid, "severity": "SEVERE",
                                "finding": f"Return {rt.return_id} due {rt.due_date} after record date {ca.record_date}",
                                "consequence": "Entitlement may be compromised; buy-in eligible",
                            })
        report_due = self._month_end_report_due(self._today())
        if self._today() >= report_due:
            violations.append({
                "rule": "SEC Rule 13f-2", "loan_id": None, "severity": "WARNING",
                "finding": f"Monthly Form SH filing due {report_due} not confirmed",
                "consequence": "SEC filing delinquency",
            })
        return {"violations": violations, "as_of_date": as_of}


def _dl_status(days: int) -> str:
    if days < 0:
        return "OVERDUE"
    if days <= 1:
        return "DUE"
    return "PENDING"


TOOL_CLASS = SecuritiesLendingOperationsDesk