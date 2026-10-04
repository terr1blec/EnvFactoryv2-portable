"""ACH Origination & Exception Desk (ODFI).

Bank-side ACH origination and exception-management desk for one financial
institution and its commercial originator clients: NACHA file creation and edit
checks, Same Day windows and settlement, inbound returns R01-R85, Notifications
of Change C01-C12, dishonored/contested returns R61-R77, ODFI Request for Return
(R06), reversals, Reg E unauthorized-debit warranty work, and the Nacha
return-rate enforcement clocks, with every deadline derived on the Federal
Reserve banking-day calendar.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from decimal import Decimal, ROUND_HALF_UP
from typing import Dict, List, Optional, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# module level constants and deterministic helpers
# ---------------------------------------------------------------------------

RefValue = Union[str, int, float, bool]

FED_HOLIDAYS_2026: List[str] = [
    "2026-01-01", "2026-01-19", "2026-02-16", "2026-05-25", "2026-06-19",
    "2026-07-03", "2026-09-07", "2026-10-12", "2026-11-11", "2026-11-26",
    "2026-12-25",
]

CREDIT_CODES = {"22", "23", "24", "32", "33", "34", "42", "43", "44", "52", "53", "54"}
DEBIT_CODES = {"27", "28", "29", "37", "38", "39", "47", "48", "49", "55", "56"}
PRENOTE_CODES = {"23", "28", "33", "38", "43", "48", "53", "56"}
ZERO_DOLLAR_CODES = {"24", "29", "34", "39", "44", "49", "54"}
VALID_TRANSACTION_CODES = CREDIT_CODES | DEBIT_CODES

UNAUTHORIZED_CODES = {"R05", "R07", "R10", "R11", "R29", "R51"}
ADMINISTRATIVE_CODES = {"R02", "R03", "R04"}
EXTENDED_RETURN_CODES = {"R05", "R07", "R10", "R11", "R51"}
FORMAT_RETURN_CODES = {"R13", "R18", "R19", "R25", "R26", "R27", "R28", "R30",
                       "R32", "R34", "R35", "R36"}

VALID_SEC_CODES = ["PPD", "CCD", "CTX", "WEB", "TEL", "ARC", "BOC", "POP", "RCK",
                   "XCK", "IAT", "ENR", "TRC", "TRX", "COR", "MTE", "ADV"]
CONSUMER_DEBIT_SEC = {"PPD", "WEB", "TEL"}
SAME_DAY_INELIGIBLE_SEC = {"IAT", "ENR"}

SEC_TO_AUTH_TYPE = {
    "PPD": "written_consumer",
    "WEB": "web_e_sign",
    "TEL": "oral_recorded_tel",
    "CCD": "corporate_agreement",
    "CTX": "corporate_agreement",
}
AUTH_TYPE_TO_SEC = {
    "written_consumer": "PPD",
    "web_e_sign": "WEB",
    "oral_recorded_tel": "TEL",
    "corporate_agreement": "CCD",
}

VALID_RECEIVER_STATUSES = ["active", "needs_correction", "blocked_by_odfi",
                           "closed_by_rdfi", "requires_new_authorization"]
VALID_ORIGINATOR_STATUSES = ["active", "suspended_return_rate",
                             "suspended_exposure", "terminated"]
VALID_FILE_STATUSES = ["draft", "validated", "submitted", "originated",
                       "rejected", "settled", "partially_returned", "canceled"]

DIS_HONOR_CODES = ["R61", "R62", "R67", "R68", "R69", "R70", "R71", "R72"]
CONTEST_CODES = ["R73", "R74", "R75", "R76", "R77"]

REASON_TYPES = ["erroneous_entry", "duplicate_entry", "incorrect_amount",
                "wrong_receiver", "unauthorized_origination"]

NOC_CODE_FIELDS: Dict[str, List[str]] = {
    "C01": ["dfi_account_number"],
    "C02": ["routing_number"],
    "C03": ["routing_number", "dfi_account_number"],
    "C04": ["individual_id"],
    "C05": ["transaction_code"],
    "C06": ["routing_number", "dfi_account_number"],
    "C07": ["routing_number", "dfi_account_number", "transaction_code"],
    "C08": ["routing_number"],
    "C09": ["individual_id"],
    "C10": ["company_name"],
    "C11": ["company_identification"],
    "C12": ["company_name", "company_identification"],
}
NOC_CHANGE_TITLES = {
    "C01": "Incorrect bank account number",
    "C02": "Incorrect transit/routing number",
    "C03": "Incorrect transit/routing number and bank account number",
    "C04": "Bank account name change",
    "C05": "Incorrect payment code",
    "C06": "Incorrect bank account number and transit code",
    "C07": "Incorrect transit/routing number, bank account number and payment code",
    "C08": "Corrected foreign routing number",
    "C09": "Incorrect individual ID number",
    "C10": "Incorrect company name",
    "C11": "Incorrect company identification",
    "C12": "Incorrect company name and company ID",
}

RETURN_CODE_META: Dict[str, Dict[str, RefValue]] = {
    "R01": {"title": "Insufficient Funds", "time_frame": "2 banking days",
            "rate_category": "overall", "reinitiable": True,
            "max_reinitiations": 2, "reinitiation_window_days": 180},
    "R02": {"title": "Account Closed", "time_frame": "2 banking days",
            "rate_category": "administrative", "reinitiable": False,
            "note": "Corrected/new account details are required before any further entry."},
    "R03": {"title": "No Account / Unable to Locate Account",
            "time_frame": "2 banking days", "rate_category": "administrative",
            "reinitiable": False},
    "R04": {"title": "Invalid Account Number Structure",
            "time_frame": "2 banking days", "rate_category": "administrative",
            "reinitiable": False},
    "R05": {"title": "Unauthorized Debit to Consumer Account Using Corporate SEC Code",
            "time_frame": "60 calendar days", "rate_category": "unauthorized",
            "reinitiable": False},
    "R06": {"title": "ODFI Requested Return", "time_frame": "undefined",
            "rate_category": "none", "reinitiable": False},
    "R07": {"title": "Authorization Revoked by Customer",
            "time_frame": "60 calendar days", "rate_category": "unauthorized",
            "reinitiable": True, "max_reinitiations": 0,
            "requires_new_authorization": True},
    "R08": {"title": "Payment Stopped", "time_frame": "2 banking days",
            "rate_category": "overall", "reinitiable": True,
            "requires_new_authorization": True},
    "R09": {"title": "Uncollected Funds", "time_frame": "2 banking days",
            "rate_category": "overall", "reinitiable": True,
            "max_reinitiations": 2, "reinitiation_window_days": 180},
    "R10": {"title": "Originator Not Known and/or Not Authorized",
            "time_frame": "60 calendar days", "rate_category": "unauthorized",
            "reinitiable": False,
            "note": "Timely R10 leaves no further recovery path under Nacha rules; do not re-present."},
    "R11": {"title": "Entry Not in Accordance with Terms of Authorization",
            "time_frame": "60 calendar days", "rate_category": "unauthorized",
            "reinitiable": True, "max_reinitiations": 1,
            "reinitiation_window_days": 60, "requires_new_authorization": False},
    "R12": {"title": "Account Sold to Another DFI", "time_frame": "2 banking days",
            "rate_category": "overall", "reinitiable": True},
    "R13": {"title": "Invalid ACH Routing Number",
            "time_frame": "next file delivery time", "rate_category": "overall",
            "reinitiable": True},
    "R14": {"title": "Representative Payee Deceased", "time_frame": "2 banking days",
            "rate_category": "overall", "reinitiable": False},
    "R15": {"title": "Beneficiary or Account Holder Deceased",
            "time_frame": "2 banking days", "rate_category": "overall",
            "reinitiable": False},
    "R16": {"title": "Account Frozen / Returned per OFAC",
            "time_frame": "2 banking days", "rate_category": "overall",
            "reinitiable": False},
    "R17": {"title": "File Record Edit Criteria / Suspicious Entry",
            "time_frame": "2 banking days", "rate_category": "overall",
            "reinitiable": True},
    "R20": {"title": "Non-Transaction Account", "time_frame": "2 banking days",
            "rate_category": "overall", "reinitiable": False},
    "R24": {"title": "Duplicate Entry", "time_frame": "2 banking days",
            "rate_category": "overall", "reinitiable": False},
    "R29": {"title": "Corporate Customer Advises Not Authorized",
            "time_frame": "2 banking days", "rate_category": "unauthorized",
            "reinitiable": False},
}

RETURN_REASONS: Dict[str, str] = {
    "R01": "Insufficient Funds", "R02": "Account Closed",
    "R03": "No Account / Unable to Locate Account",
    "R04": "Invalid Account Number Structure",
    "R05": "Unauthorized Debit to Consumer Account Using Corporate SEC Code",
    "R06": "ODFI Requested Return", "R07": "Authorization Revoked by Customer",
    "R08": "Payment Stopped", "R09": "Uncollected Funds",
    "R10": "Originator Not Known and/or Not Authorized",
    "R11": "Entry Not in Accordance with Terms of Authorization",
    "R12": "Account Sold to Another DFI", "R13": "Invalid ACH Routing Number",
    "R14": "Representative Payee Deceased",
    "R15": "Beneficiary or Account Holder Deceased",
    "R16": "Account Frozen / Returned per OFAC",
    "R17": "File Record Edit Criteria / Suspicious Entry",
    "R20": "Non-Transaction Account", "R24": "Duplicate Entry",
    "R29": "Corporate Customer Advises Not Authorized",
    "R51": "Item Is Ineligible for the SEC Code Used",
}

DISHONOR_REASONS: Dict[str, str] = {
    "R61": "Misrouted Return", "R62": "Return of Erroneous or Reversing Debit",
    "R67": "Duplicate Return", "R68": "Untimely Return",
    "R69": "Field Error(s)",
    "R70": "Permissible Return Not Accepted / Not Requested by ODFI",
    "R71": "Misrouted Dishonored Return", "R72": "Untimely Dishonored Return",
    "R73": "Timely Original Return", "R74": "Corrected Return",
    "R75": "Return Not a Duplicate", "R76": "No Errors Found",
    "R77": "Non-Acceptance of R62 Dishonored Return",
}

SOURCE_NACHA_SDA = "https://www.nacha.org/rules/same-day-ach-moving-payments-faster-phase-1"
SOURCE_NACHA_RISK = "https://www.nacha.org/rules/ach-network-risk-and-enforcement-topics"
SOURCE_NACHA_UNAUTH = "https://www.nacha.org/rules/differentiating-unauthorized-return-reasons"
SOURCE_NACHA_REVERSAL = "https://www.nacha.org/rules/reversals-and-enforcement"
SOURCE_RETURNS = "https://eco.com/support/en/articles/17190468-ach-return-codes-the-complete-r01-to-r85-list-explained"
SOURCE_DISHONOR = "https://www.moderntreasury.com/learn/ach-return-code-reference"
SOURCE_NOC = "https://www.moderntreasury.com/learn/ach-notification-of-change"
SOURCE_EXPOSURE = "https://www.nacha.org/rules/ach-network-risk-and-enforcement-topics"

DEADLINE_CATEGORIES = [
    "window_cutoff", "origination_settlement", "return_response",
    "extended_return_response", "dishonor_window", "contest_window", "noc_apply",
    "request_return_response", "reinitiation_deadline",
    "corrective_resubmit_60_day", "reversal_window", "unauthorized_rate_inquiry",
    "rate_remediation_30_day", "rate_maintenance_180_day",
]

SAME_DAY_ENTRY_LIMITS: List[Dict[str, str]] = [
    {"effective_date": "2016-09-23", "entry_limit": "25000.00"},
    {"effective_date": "2020-03-20", "entry_limit": "100000.00"},
    {"effective_date": "2022-03-18", "entry_limit": "1000000.00"},
]

RETURN_RATE_THRESHOLD_VALUES = {"unauthorized": 0.005, "administrative": 0.03,
                                "overall": 0.15}


def _dec(value: Union[str, int, float, Decimal]) -> Decimal:
    """Parse a money-ish value into a Decimal."""
    return Decimal(str(value))


def _money(value: Union[str, int, float, Decimal]) -> str:
    """Render a money value as a 2-decimal string."""
    return str(_dec(value).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def _parse_date(value: str) -> date:
    """Parse the date portion of a date or ISO-8601 timestamp."""
    return datetime.strptime(str(value)[:10], "%Y-%m-%d").date()


def _is_banking_day(d: date, holidays: List[str]) -> bool:
    return d.weekday() < 5 and d.isoformat() not in set(holidays)


def _next_banking_day(d: date, holidays: List[str]) -> date:
    cur = d + timedelta(days=1)
    while not _is_banking_day(cur, holidays):
        cur += timedelta(days=1)
    return cur


def _banking_days_after(d: date, n: int, holidays: List[str]) -> date:
    cur = d
    for _ in range(n):
        cur = _next_banking_day(cur, holidays)
    return cur


def _bd_between(start: date, end: date, holidays: List[str]) -> int:
    """Signed count of banking days strictly after ``start`` up to ``end``."""
    hs = set(holidays)
    if end == start:
        return 0
    if end > start:
        c = 0
        cur = start
        while cur < end:
            cur += timedelta(days=1)
            if cur.weekday() < 5 and cur.isoformat() not in hs:
                c += 1
        return c
    c = 0
    cur = start
    while cur > end:
        if cur.weekday() < 5 and cur.isoformat() not in hs:
            c += 1
        cur -= timedelta(days=1)
    return -c


def _code_family(code: str) -> Optional[str]:
    """Map a NACHA transaction code to its account-family name."""
    if not code or code[0] not in "2345":
        return None
    return {"2": "checking", "3": "savings", "4": "general_ledger",
            "5": "loan"}[code[0]]


def _rate_category(code: str) -> str:
    if code in UNAUTHORIZED_CODES:
        return "unauthorized"
    if code in ADMINISTRATIVE_CODES:
        return "administrative"
    if code == "R06":
        return "none"
    return "overall"


def _return_deadline(code: str, original_settlement: date, holidays: List[str]) -> date:
    if code in EXTENDED_RETURN_CODES:
        return original_settlement + timedelta(days=60)
    if code in FORMAT_RETURN_CODES:
        return _banking_days_after(original_settlement, 1, holidays)
    return _banking_days_after(original_settlement, 2, holidays)


def _aba_valid(routing: str) -> bool:
    r = str(routing)
    if len(r) != 9 or not r.isdigit():
        return False
    d = [int(c) for c in r]
    return (3 * (d[0] + d[3] + d[6]) + 7 * (d[1] + d[4] + d[7]) + (d[2] + d[5] + d[8])) % 10 == 0


def _mask_account(account: str) -> str:
    a = str(account)
    if len(a) >= 4:
        return "****" + a[-4:]
    return "****"


def _effective_same_day_limit(today: date) -> str:
    chosen = SAME_DAY_ENTRY_LIMITS[0]["entry_limit"]
    for row in SAME_DAY_ENTRY_LIMITS:
        if _parse_date(row["effective_date"]) <= today:
            chosen = row["entry_limit"]
    return chosen


# ---------------------------------------------------------------------------
# seeded default data
# ---------------------------------------------------------------------------

def _default_windows() -> List["AchWindow"]:
    return [
        AchWindow(window_id="next_day", submission_deadline_local="16:45",
                  settlement_time_local=None, same_day=False),
        AchWindow(window_id="sda_1030", submission_deadline_local="10:30",
                  settlement_time_local="13:00", same_day=True),
        AchWindow(window_id="sda_1445", submission_deadline_local="14:45",
                  settlement_time_local="17:00", same_day=True),
        AchWindow(window_id="sda_1645", submission_deadline_local="16:45",
                  settlement_time_local="18:00", same_day=True),
    ]


def _default_desk_profile() -> "DeskProfile":
    return DeskProfile(
        desk_id="desk_odfi_021040029",
        institution_name="Harborline Bank, N.A.",
        routing_number="021040029",
        immediate_origin=" 021040029",
        city_state="Newark NJ",
        same_day_enabled=True,
        same_day_entry_limit="1000000.00",
        windows=_default_windows(),
        exposure_policy=ExposurePolicy(),
        policy_windows=PolicyWindows(),
        holiday_calendar=list(FED_HOLIDAYS_2026),
        today="2026-06-30",
        now_local_et="2026-06-30T11:12:00-04:00",
    )


def _default_originators() -> Dict[str, "Originator"]:
    northvale = Originator(
        originator_id="org_9f21c4",
        name="Northvale Payroll Services",
        company_identification="1234567890",
        originating_dfi_identification="02104002",
        funding_account=FundingAccount(routing_number="021040029",
                                       account_number_masked="****4471",
                                       account_type="checking"),
        permitted_sec_codes=["PPD", "CCD", "WEB", "TEL"],
        exposure_limit="2500000.00",
        current_exposure="666.99",
        return_rates=ReturnRates(window_start="2026-05-01", window_end="2026-06-30",
                                 debit_count=303, unauthorized_rate=0.0066,
                                 administrative_rate=0.0, overall_rate=0.0099,
                                 status="inquiry_open",
                                 inquiry_deadline_at="2026-07-30",
                                 maintenance_deadline_at="2027-01-26"),
        third_party_sender=True,
        agreement_on_file=True,
        status="active",
        debit_volume_baseline=300,
        created_at="2025-10-01T09:00:00-04:00",
        updated_at="2026-06-30T09:00:00-04:00",
    )
    cypress = Originator(
        originator_id="org_4b77d1",
        name="Cypress Utility Services",
        company_identification="9876543210",
        originating_dfi_identification="02104002",
        funding_account=FundingAccount(routing_number="021040029",
                                       account_number_masked="****8820",
                                       account_type="checking"),
        permitted_sec_codes=["PPD", "CCD"],
        exposure_limit="1200000.00",
        current_exposure="310.00",
        return_rates=ReturnRates(window_start="2026-05-01", window_end="2026-06-30"),
        third_party_sender=False,
        agreement_on_file=True,
        status="active",
        debit_volume_baseline=150,
        created_at="2025-11-15T09:00:00-04:00",
        updated_at="2026-06-30T09:00:00-04:00",
    )
    return {northvale.originator_id: northvale, cypress.originator_id: cypress}


def _default_receiver_accounts() -> Dict[str, "ReceiverAccount"]:
    rows = [
        ReceiverAccount(receiver_account_id="ra_55120", originator_id="org_9f21c4",
                        individual_name="Jules Jackson", receiver_reference="CUST-77120",
                        routing_number="121000248", account_number_masked="****2000",
                        account_type="checking", status="active",
                        prenote_on_file=True, prenote_settlement_date="2026-05-04",
                        created_at="2025-10-02T09:00:00-04:00",
                        updated_at="2026-06-30T09:00:00-04:00"),
        ReceiverAccount(receiver_account_id="ra_55121", originator_id="org_9f21c4",
                        individual_name="Marcus Webb", receiver_reference="CUST-77121",
                        routing_number="121000248", account_number_masked="****3311",
                        account_type="checking", status="active",
                        created_at="2025-10-02T09:00:00-04:00",
                        updated_at="2026-06-30T09:00:00-04:00"),
        ReceiverAccount(receiver_account_id="ra_55122", originator_id="org_9f21c4",
                        individual_name="Dana Ruiz", receiver_reference="CUST-77122",
                        routing_number="121000248", account_number_masked="****7745",
                        account_type="savings", status="active",
                        created_at="2025-10-02T09:00:00-04:00",
                        updated_at="2026-06-30T09:00:00-04:00"),
        ReceiverAccount(receiver_account_id="ra_55123", originator_id="org_4b77d1",
                        individual_name="Priya Nair", receiver_reference="CUST-88123",
                        routing_number="121000248", account_number_masked="****6612",
                        account_type="checking", status="active",
                        created_at="2025-11-16T09:00:00-04:00",
                        updated_at="2026-06-30T09:00:00-04:00"),
    ]
    return {r.receiver_account_id: r for r in rows}


def _default_authorizations() -> Dict[str, "ReceiverAuthorization"]:
    rows = [
        ReceiverAuthorization(authorization_id="auth_000001",
                              receiver_account_id="ra_55120", originator_id="org_9f21c4",
                              sec_code="WEB", authorization_type="web_e_sign",
                              signed_at="2025-11-02", amount_ceiling="199.00",
                              recurring=True, notice_days_advance=3,
                              evidence_ref="s3://auth-evidence/33219.pdf",
                              status="valid"),
        ReceiverAuthorization(authorization_id="auth_000002",
                              receiver_account_id="ra_55121", originator_id="org_9f21c4",
                              sec_code="PPD", authorization_type="written_consumer",
                              signed_at="2025-12-15", amount_ceiling="500.00",
                              recurring=True, notice_days_advance=0,
                              evidence_ref="s3://auth-evidence/33220.pdf",
                              status="valid"),
        ReceiverAuthorization(authorization_id="auth_000003",
                              receiver_account_id="ra_55122", originator_id="org_9f21c4",
                              sec_code="WEB", authorization_type="web_e_sign",
                              signed_at="2026-01-10", amount_ceiling="250.00",
                              recurring=True, notice_days_advance=0,
                              evidence_ref="s3://auth-evidence/33221.pdf",
                              status="valid"),
        ReceiverAuthorization(authorization_id="auth_000004",
                              receiver_account_id="ra_55123", originator_id="org_4b77d1",
                              sec_code="PPD", authorization_type="written_consumer",
                              signed_at="2026-02-01", amount_ceiling="400.00",
                              recurring=True, notice_days_advance=0,
                              evidence_ref="s3://auth-evidence/33222.pdf",
                              status="valid"),
    ]
    return {a.authorization_id: a for a in rows}


def _entry(eid: str, bid: str, ra: str, code: str, amount: str, name: str,
           ident: str) -> "AchEntry":
    routing = "121000248"
    return AchEntry(entry_id=eid, batch_id=bid, receiver_account_id=ra,
                    transaction_code=code, receiving_dfi_identification=routing[:8],
                    check_digit=routing[8], dfi_account_number="99441002",
                    amount=amount, identification_number=ident, individual_name=name,
                    addenda_indicator="0", trace_number="02104002" + eid[-7:],
                    status="originated", created_at="2026-06-01T09:00:00-04:00")


def _default_files() -> Dict[str, "AchFile"]:
    def mk_entry(eid, bid, ra, amount, name, ident):
        return _entry(eid, bid, ra, "27", amount, name, ident)

    f1 = AchFile(
        file_id="file_20260601_9f21c4_A", originator_id="org_9f21c4",
        file_id_modifier="A", immediate_destination=" 121000248",
        immediate_origin=" 021040029", file_creation_date="2026-06-01",
        file_creation_time="0900", same_day=False, effective_entry_date="2026-06-01",
        window="next_day", settlement_date="2026-06-01", status="originated",
        sec_code="WEB", service_class_code="225",
        company_entry_description="MONTHLY BILL", company_descriptive_date=None,
        batches=[
            AchBatch(batch_id="bat_00000001", file_id="file_20260601_9f21c4_A",
                     service_class_code="225", company_name="NORTHVALE PAYROLL",
                     company_identification="1234567890", sec_code="WEB",
                     company_entry_description="MONTHLY BILL",
                     effective_entry_date="2026-06-01", batch_number=1,
                     entries=[
                         mk_entry("ent_00000001", "bat_00000001", "ra_55120", "199.00",
                                  "Jules Jackson", "CUST-77120"),
                         mk_entry("ent_00000002", "bat_00000001", "ra_55121", "249.99",
                                  "Marcus Webb", "CUST-77121"),
                         mk_entry("ent_00000003", "bat_00000001", "ra_55122", "129.00",
                                  "Dana Ruiz", "CUST-77122"),
                     ]),
        ],
        total_debit_entry_dollar_amount="577.99",
        total_credit_entry_dollar_amount="0.00", batch_count=1, block_count=1,
        entry_addenda_count=3, entry_hash="0036300072", submitted_at="2026-06-01T10:00:00-04:00",
        originated_at="2026-06-01T10:05:00-04:00",
    )
    f2 = AchFile(
        file_id="file_20260615_9f21c4_A", originator_id="org_9f21c4",
        file_id_modifier="A", immediate_destination=" 121000248",
        immediate_origin=" 021040029", file_creation_date="2026-06-15",
        file_creation_time="0900", same_day=False, effective_entry_date="2026-06-15",
        window="next_day", settlement_date="2026-06-15", status="originated",
        sec_code="WEB", service_class_code="225",
        company_entry_description="MONTHLY BILL", company_descriptive_date=None,
        batches=[
            AchBatch(batch_id="bat_00000002", file_id="file_20260615_9f21c4_A",
                     service_class_code="225", company_name="NORTHVALE PAYROLL",
                     company_identification="1234567890", sec_code="WEB",
                     company_entry_description="MONTHLY BILL",
                     effective_entry_date="2026-06-15", batch_number=1,
                     entries=[
                         mk_entry("ent_00000004", "bat_00000002", "ra_55120", "89.00",
                                  "Jules Jackson", "CUST-77120"),
                     ]),
        ],
        total_debit_entry_dollar_amount="89.00",
        total_credit_entry_dollar_amount="0.00", batch_count=1, block_count=1,
        entry_addenda_count=1, entry_hash="0012100024", submitted_at="2026-06-15T10:00:00-04:00",
        originated_at="2026-06-15T10:05:00-04:00",
    )
    f3 = AchFile(
        file_id="file_20260605_4b77d1_A", originator_id="org_4b77d1",
        file_id_modifier="A", immediate_destination=" 121000248",
        immediate_origin=" 021040029", file_creation_date="2026-06-05",
        file_creation_time="0900", same_day=False, effective_entry_date="2026-06-05",
        window="next_day", settlement_date="2026-06-05", status="originated",
        sec_code="PPD", service_class_code="225",
        company_entry_description="UTILITY BILL", company_descriptive_date=None,
        batches=[
            AchBatch(batch_id="bat_00000003", file_id="file_20260605_4b77d1_A",
                     service_class_code="225", company_name="CYPRESS UTILITY",
                     company_identification="9876543210", sec_code="PPD",
                     company_entry_description="UTILITY BILL",
                     effective_entry_date="2026-06-05", batch_number=1,
                     entries=[
                         mk_entry("ent_00000005", "bat_00000003", "ra_55123", "310.00",
                                  "Priya Nair", "CUST-88123"),
                     ]),
        ],
        total_debit_entry_dollar_amount="310.00",
        total_credit_entry_dollar_amount="0.00", batch_count=1, block_count=1,
        entry_addenda_count=1, entry_hash="0012100024", submitted_at="2026-06-05T10:00:00-04:00",
        originated_at="2026-06-05T10:05:00-04:00",
    )
    return {f.file_id: f for f in (f1, f2, f3)}


def _default_returns() -> Dict[str, "ReturnEntry"]:
    r1 = ReturnEntry(
        return_id="ret_778201", file_id="file_20260601_9f21c4_A",
        entry_id="ent_00000001", trace_number="021040020000001", return_code="R07",
        reason="Authorization Revoked by Customer", role="receiving",
        rate_category="unauthorized", original_settlement_date="2026-06-01",
        return_settlement_date="2026-06-18", return_deadline_at="2026-07-31",
        timely=True, amount="199.00",
        addenda_99=ReturnAddenda(original_trace_number="021040020000001",
                                 return_reason_code="R07",
                                 original_receiving_dfi="12100024",
                                 addenda_information="AUTHORIZATION REVOKED"),
        status="received", received_at="2026-06-18T09:02:00-04:00")
    r2 = ReturnEntry(
        return_id="ret_778403", file_id="file_20260601_9f21c4_A",
        entry_id="ent_00000002", trace_number="021040020000002", return_code="R10",
        reason="Originator Not Known and/or Not Authorized", role="receiving",
        rate_category="unauthorized", original_settlement_date="2026-06-01",
        return_settlement_date="2026-06-20", return_deadline_at="2026-07-31",
        timely=True, amount="249.99",
        addenda_99=ReturnAddenda(original_trace_number="021040020000002",
                                 return_reason_code="R10",
                                 original_receiving_dfi="12100024",
                                 addenda_information="NOT AUTHORIZED"),
        status="received", received_at="2026-06-20T09:02:00-04:00")
    r3 = ReturnEntry(
        return_id="ret_778302", file_id="file_20260615_9f21c4_A",
        entry_id="ent_00000003", trace_number="021040020000003", return_code="R01",
        reason="Insufficient Funds", role="receiving", rate_category="overall",
        original_settlement_date="2026-06-15", return_settlement_date="2026-06-27",
        return_deadline_at="2026-06-17", timely=False, amount="129.00",
        addenda_99=ReturnAddenda(original_trace_number="021040020000003",
                                 return_reason_code="R01",
                                 original_receiving_dfi="12100024",
                                 addenda_information="INSUFFICIENT FUNDS"),
        status="received", received_at="2026-06-27T09:02:00-04:00")
    return {r.return_id: r for r in (r1, r2, r3)}


def _default_nocs() -> Dict[str, "NotificationOfChange"]:
    n = NotificationOfChange(
        noc_id="noc_45119", trace_number="021040020000001", entry_id="ent_00000001",
        receiver_account_id="ra_55120", change_code="C01",
        corrected_data=CorrectedData(dfi_account_number="99441887"),
        received_at="2026-06-29", apply_deadline_at="2026-07-08",
        status="received", noc_hold_until="2026-07-01")
    return {n.noc_id: n}


# ---------------------------------------------------------------------------
# schema
# ---------------------------------------------------------------------------

class AchWindow(BaseModel):
    """A NACHA file-delivery / Same Day submission window."""
    window_id: str = Field(..., description="Window key: next_day, sda_1030, sda_1445 or sda_1645")
    submission_deadline_local: str = Field(..., description="Window cutoff in ET (HH:MM)")
    settlement_time_local: Optional[str] = Field(default=None, description="Same Day settlement time in ET (HH:MM); null for next_day")
    same_day: bool = Field(default=False, description="Whether the window is a Same Day window")


class ExposurePolicy(BaseModel):
    """How the settlement-date debit exposure limit is computed."""
    basis: str = Field(default="settlement_date", description="Basis of the exposure computation")
    include_same_day: bool = Field(default=True, description="Whether Same Day debits count toward exposure")
    include_credits: bool = Field(default=False, description="Whether credit entries count toward exposure")


class PolicyWindows(BaseModel):
    """Banking-day policy values every derived deadline reads."""
    return_response_banking_days: int = Field(default=2, ge=0, description="Standard return time frame in banking days")
    extended_return_days: int = Field(default=60, ge=0, description="Extended (unauthorized) return window in calendar days")
    dishonor_banking_days: int = Field(default=5, ge=0, description="Dishonor window in banking days")
    contest_banking_days: int = Field(default=2, ge=0, description="Contest window in banking days")
    noc_apply_banking_days: int = Field(default=6, ge=0, description="NOC apply window in banking days")
    reversal_banking_days: int = Field(default=5, ge=0, description="Reversal transmission window in banking days")
    request_return_response_banking_days: int = Field(default=10, ge=0, description="R06 RDFI response window in banking days")
    retry_window_days: int = Field(default=180, ge=0, description="Reinitiation window in calendar days")
    rate_window_days: int = Field(default=60, ge=0, description="Return-rate rolling window in calendar days")
    rate_remediation_days: int = Field(default=30, ge=0, description="Rate remediation window in calendar days")
    rate_maintenance_days: int = Field(default=180, ge=0, description="Rate maintenance window in calendar days")
    prenote_wait_banking_days: int = Field(default=3, ge=0, description="Prenote wait window in banking days")


class DeskProfile(BaseModel):
    """The desk's account seed: clock, calendar, windows, limits and policy."""
    desk_id: str = Field(..., description="Desk primary key")
    institution_name: str = Field(..., description="ODFI legal name")
    routing_number: str = Field(..., description="The ODFI's own 9-digit ABA-valid routing number")
    immediate_origin: str = Field(..., description="NACHA file header field 4 (blank-prefixed routing)")
    city_state: str = Field(..., description="File-header origin city/state")
    same_day_enabled: bool = Field(default=True, description="Whether the desk offers Same Day ACH origination")
    same_day_entry_limit: str = Field(default="1000000.00", description="Per-entry Same Day limit in force")
    windows: List[AchWindow] = Field(default_factory=_default_windows, description="Submission windows")
    exposure_policy: ExposurePolicy = Field(default_factory=ExposurePolicy, description="Exposure computation policy")
    policy_windows: PolicyWindows = Field(default_factory=PolicyWindows, description="Banking-day policy values")
    holiday_calendar: List[str] = Field(default_factory=lambda: list(FED_HOLIDAYS_2026), description="Federal Reserve holiday dates")
    today: str = Field(default="2026-06-30", description="Simulated current date (YYYY-MM-DD)")
    now_local_et: str = Field(default="2026-06-30T11:12:00-04:00", description="Simulated current timestamp in ET")


class FundingAccount(BaseModel):
    """The originator's settlement account."""
    routing_number: str = Field(..., description="Settlement account routing number")
    account_number_masked: str = Field(..., description="Masked settlement account number")
    account_type: str = Field(default="checking", description="checking, savings, general_ledger or loan")


class RateThresholds(BaseModel):
    """Nacha enforcement thresholds for the rolling window."""
    unauthorized: float = Field(default=0.005, ge=0, description="Unauthorized debit return-rate ceiling")
    administrative: float = Field(default=0.03, ge=0, description="Administrative return-rate ceiling")
    overall: float = Field(default=0.15, ge=0, description="Overall return-rate ceiling")


class ReturnRates(BaseModel):
    """Derived 60-day rolling return rates for an originator."""
    window_start: str = Field(..., description="Start of the rolling window")
    window_end: str = Field(..., description="End of the rolling window")
    debit_count: int = Field(default=0, ge=0, description="Total debits in the window (returns + completed)")
    unauthorized_rate: float = Field(default=0.0, ge=0, description="Unauthorized return rate")
    administrative_rate: float = Field(default=0.0, ge=0, description="Administrative return rate")
    overall_rate: float = Field(default=0.0, ge=0, description="Overall return rate")
    thresholds: RateThresholds = Field(default_factory=RateThresholds, description="Enforcement thresholds")
    status: str = Field(default="within_thresholds", description="within_thresholds, inquiry_open or remediation")
    inquiry_deadline_at: Optional[str] = Field(default=None, description="30-day remediation deadline; nullable")
    maintenance_deadline_at: Optional[str] = Field(default=None, description="180-day maintenance deadline; nullable")


class Originator(BaseModel):
    """A commercial originator whose entries the desk originates."""
    originator_id: str = Field(..., description="Originator primary key")
    name: str = Field(..., description="Company name (at most 16 chars on the batch header)")
    company_identification: str = Field(..., description="10-char alphanumeric NACHA company ID")
    originating_dfi_identification: str = Field(..., description="8-digit ODFI identification")
    funding_account: FundingAccount = Field(..., description="Settlement account")
    permitted_sec_codes: List[str] = Field(default_factory=list, description="SEC codes the agreement allows")
    exposure_limit: str = Field(..., description="Maximum total debits for one settlement date")
    current_exposure: str = Field(default="0.00", description="Derived total live debits in flight")
    return_rates: ReturnRates = Field(default_factory=lambda: ReturnRates(window_start="", window_end=""), description="Derived 60-day rolling return rates")
    third_party_sender: bool = Field(default=False, description="Whether the originator acts as a TPS")
    agreement_on_file: bool = Field(default=True, description="Origination agreement and creditworthiness evidence on file")
    status: str = Field(default="active", description="active, suspended_return_rate, suspended_exposure or terminated")
    debit_volume_baseline: int = Field(default=0, ge=0, description="Completed debits in the rolling window (excluding returns)")
    created_at: str = Field(default="", description="Creation timestamp")
    updated_at: str = Field(default="", description="Last-mutation timestamp")


class ReceiverAccount(BaseModel):
    """A receiver counterparty as held in the originator's records."""
    receiver_account_id: str = Field(..., description="Account primary key")
    originator_id: str = Field(..., description="Owning originator")
    individual_name: str = Field(..., description="NACHA receiving name (at most 22 chars)")
    receiver_reference: str = Field(..., description="Originator's customer ID")
    routing_number: str = Field(..., description="Receiving DFI 9-digit ABA-valid routing number")
    account_number_masked: str = Field(..., description="DFI account number with only the last 4 visible")
    account_type: str = Field(default="checking", description="checking, savings, general_ledger or loan")
    status: str = Field(default="active", description="active, needs_correction, blocked_by_odfi, closed_by_rdfi or requires_new_authorization")
    ach_return_code: Optional[str] = Field(default=None, description="Return code that caused the status change; nullable")
    last_return_id: Optional[str] = Field(default=None, description="Most recent return against this account; nullable")
    noc_hold_until: Optional[str] = Field(default=None, description="Date until which stale data may not be re-originated; nullable")
    block_reason: Optional[str] = Field(default=None, description="Reason the account is blocked, held or requires new authorization; nullable")
    prenote_on_file: bool = Field(default=False, description="Whether a non-dollar prenotification has settled")
    prenote_settlement_date: Optional[str] = Field(default=None, description="Prenote settlement date; nullable")
    created_at: str = Field(default="", description="Creation timestamp")
    updated_at: str = Field(default="", description="Last-mutation timestamp")


class ReceiverAuthorization(BaseModel):
    """The written or recorded authorization the ODFI warrants to the network."""
    authorization_id: str = Field(..., description="Authorization primary key")
    receiver_account_id: str = Field(..., description="Authorized account")
    originator_id: str = Field(..., description="Party authorized to debit")
    sec_code: str = Field(..., description="PPD, WEB, TEL, CCD or CTX")
    authorization_type: str = Field(..., description="written_consumer, web_e_sign, oral_recorded_tel or corporate_agreement")
    signed_at: str = Field(..., description="Evidentiary date of the authorization")
    amount_ceiling: Optional[str] = Field(default=None, description="Maximum per-entry amount agreed; nullable")
    recurring: bool = Field(default=False, description="Whether the standing authorization covers multiple debits")
    notice_days_advance: int = Field(default=0, ge=0, description="Advance notice days promised to the receiver")
    evidence_ref: Optional[str] = Field(default=None, description="Pointer to stored written statement or SOUP evidence")
    revoked_at: Optional[str] = Field(default=None, description="Revocation timestamp; nullable")
    status: str = Field(default="valid", description="valid, revoked, superseded or expired")
    expires_at: Optional[str] = Field(default=None, description="Optional expiry date; nullable")


class Reinitiation(BaseModel):
    """Retry provenance for a re-presented entry."""
    is_retry: bool = Field(default=False, description="Whether the entry is a reinitiation")
    retry_count: int = Field(default=0, ge=0, description="Number of retries attempted")
    original_entry_id: Optional[str] = Field(default=None, description="The returned original entry")
    original_settlement_date: Optional[str] = Field(default=None, description="Settlement of the original entry")
    retry_label: Optional[str] = Field(default=None, description="Company entry description label used")


class AchEntry(BaseModel):
    """A single originated entry."""
    entry_id: str = Field(..., description="Entry primary key")
    batch_id: str = Field(..., description="Owning batch")
    receiver_account_id: str = Field(..., description="Receiver debited or credited")
    transaction_code: str = Field(..., description="NACHA transaction code")
    receiving_dfi_identification: str = Field(..., description="Blank-prefixed 8 digits of the receiver routing")
    check_digit: str = Field(..., description="Ninth digit of the receiver routing number")
    dfi_account_number: str = Field(..., description="Receiver's account number")
    amount: str = Field(default="0.00", description="Entry amount (0.00 for prenote/zero-dollar codes)")
    identification_number: str = Field(default="", description="Receiver reference (at most 15 chars)")
    individual_name: str = Field(default="", description="Receiver name (at most 22 chars)")
    addenda_indicator: str = Field(default="0", description="0 or 1, whether an addenda record follows")
    addenda_content: Optional[str] = Field(default=None, description="Addenda payload; nullable")
    trace_number: str = Field(..., description="15-digit trace (ODFI id + ascending sequence)")
    status: str = Field(default="draft", description="draft, originated, settled, returned, corrected or canceled")
    same_day: bool = Field(default=False, description="Derived from the file; Same Day entries are capped and may not be IAT/ENR")
    reinitiation: Reinitiation = Field(default_factory=Reinitiation, description="Reinitiation provenance")
    return_id: Optional[str] = Field(default=None, description="The return that closed the entry; nullable")
    created_at: str = Field(default="", description="Creation timestamp")


class AchBatch(BaseModel):
    """The SEC-code-scoped batch unit."""
    batch_id: str = Field(..., description="Batch primary key")
    file_id: str = Field(..., description="Owning file")
    service_class_code: str = Field(..., description="200 mixed, 220 credits only, 225 debits only or 280 advices")
    company_name: str = Field(..., description="Batch header field 5")
    company_identification: str = Field(..., description="Batch header field 6")
    sec_code: str = Field(..., description="Batch header field 8")
    company_entry_description: str = Field(..., description="Batch header field 10 (RETRY PYMT / REVERSAL labels)")
    company_descriptive_date: Optional[str] = Field(default=None, description="Optional SDHHMM Same Day intent indicator")
    effective_entry_date: str = Field(..., description="Batch header field 11")
    batch_number: int = Field(..., ge=1, description="1-based batch header field 12")
    entries: List[AchEntry] = Field(default_factory=list, description="Contained entries")


class ReturnSummary(BaseModel):
    """Derived return aggregate for a file."""
    return_count: int = Field(default=0, ge=0, description="Number of returns against the file")
    returned_amount: str = Field(default="0.00", description="Total returned amount")
    by_code: Dict[str, int] = Field(default_factory=dict, description="Return counts by return code")
    by_rate_category: Dict[str, int] = Field(default_factory=dict, description="Return counts by rate category")


class AchFile(BaseModel):
    """Aggregate root and state machine for one origination submission."""
    file_id: str = Field(..., description="File primary key")
    originator_id: str = Field(..., description="Owning originator")
    file_id_modifier: str = Field(..., description="Single uppercase letter/digit distinguishing same-day files")
    immediate_destination: str = Field(..., description="Blank-prefixed 9-digit routing of the receiving RDFI")
    immediate_origin: str = Field(..., description="Copied from the DeskProfile")
    file_creation_date: str = Field(..., description="File header creation date")
    file_creation_time: str = Field(..., description="File header creation time HHMM")
    same_day: bool = Field(default=False, description="Whether Same Day processing is requested")
    effective_entry_date: str = Field(..., description="Banking-day Effective Entry Date")
    window: Optional[str] = Field(default=None, description="next_day, sda_1030, sda_1445 or sda_1645; null while draft")
    submission_deadline_at: Optional[str] = Field(default=None, description="Window cutoff in ET")
    settlement_date: Optional[str] = Field(default=None, description="Inserted by the receiving ACH operator; nullable until originated")
    status: str = Field(default="draft", description="draft, validated, submitted, originated, rejected, settled, partially_returned or canceled")
    sec_code: str = Field(default="PPD", description="Batch SEC code for the single-batch file")
    service_class_code: str = Field(default="225", description="225 for debits, 220 for credits")
    company_entry_description: str = Field(default="", description="Batch header field 10 description")
    company_descriptive_date: Optional[str] = Field(default=None, description="Optional SDHHMM Same Day intent indicator")
    batches: List[AchBatch] = Field(default_factory=list, description="Contained batches")
    total_debit_entry_dollar_amount: str = Field(default="0.00", description="File control: sum of debit entries")
    total_credit_entry_dollar_amount: str = Field(default="0.00", description="File control: sum of credit entries")
    batch_count: int = Field(default=0, ge=0, description="File control: batch count")
    block_count: int = Field(default=0, ge=0, description="File control: block count")
    entry_addenda_count: int = Field(default=0, ge=0, description="File control: entry plus addenda count")
    entry_hash: str = Field(default="0000000000", description="File control: entry hash")
    return_summary: ReturnSummary = Field(default_factory=ReturnSummary, description="Derived return aggregate")
    submitted_at: Optional[str] = Field(default=None, description="Submission timestamp; nullable")
    originated_at: Optional[str] = Field(default=None, description="Origination timestamp; nullable")
    canceled_at: Optional[str] = Field(default=None, description="Cancellation timestamp; nullable")
    cancellation_reason: Optional[str] = Field(default=None, description="Cancellation reason; nullable")
    created_at: str = Field(default="", description="Creation timestamp")


class ReturnAddenda(BaseModel):
    """The return addenda (addenda 99) contents."""
    original_trace_number: str = Field(..., description="Trace of the original entry")
    return_reason_code: str = Field(..., description="The return reason code")
    date_of_death: Optional[str] = Field(default=None, description="Date of death for R14/R15; nullable")
    original_receiving_dfi: str = Field(..., description="Receiving DFI of the original entry")
    addenda_information: Optional[str] = Field(default=None, description="Free-text addenda information")


class ReturnActionPlan(BaseModel):
    """The derived action plan the desk follows for a return."""
    retry_allowed: bool = Field(default=False, description="Whether reinitiation is permitted")
    retry_count_remaining: int = Field(default=0, ge=0, description="Remaining retries permitted")
    retry_deadline_at: Optional[str] = Field(default=None, description="Latest retry date; nullable")
    new_authorization_required: bool = Field(default=False, description="Whether a new authorization is required")
    stop_initiation: bool = Field(default=False, description="Whether initiation to the receiver must stop")
    corrective_resubmit_deadline_at: Optional[str] = Field(default=None, description="60-day corrective resubmission deadline; nullable")
    dishonorable: bool = Field(default=False, description="Whether the return may be dishonored")
    dishonor_deadline_at: Optional[str] = Field(default=None, description="Latest dishonor date; nullable")
    receiver_account_status_after: Optional[str] = Field(default=None, description="Resulting receiver account status; nullable")


class ReturnEntry(BaseModel):
    """An inbound exception that drives the action plan and risk score."""
    return_id: str = Field(..., description="Return primary key")
    file_id: str = Field(..., description="Returned original file")
    entry_id: str = Field(..., description="Returned original entry")
    trace_number: str = Field(..., description="Trace of the returned entry")
    return_code: str = Field(..., description="R01-R85 code returned by the RDFI")
    reason: str = Field(default="", description="Human reason text")
    role: str = Field(default="receiving", description="receiving or originating")
    rate_category: str = Field(default="none", description="unauthorized, administrative, overall or none")
    original_settlement_date: str = Field(..., description="Settlement of the original entry")
    return_settlement_date: str = Field(..., description="Settlement of the return itself")
    return_deadline_at: str = Field(..., description="Derived latest timely return date")
    timely: bool = Field(default=True, description="Whether the return settled within its time frame")
    amount: str = Field(default="0.00", description="Returned amount")
    addenda_99: ReturnAddenda = Field(..., description="Return addenda contents")
    action_plan: ReturnActionPlan = Field(default_factory=ReturnActionPlan, description="Derived action plan")
    status: str = Field(default="received", description="received, processed, dishonored, contested or closed")
    received_at: str = Field(default="", description="Receipt timestamp")
    note: Optional[str] = Field(default=None, description="Processing note; nullable")
    dishonor_id: Optional[str] = Field(default=None, description="Dishonor raised against this return; nullable")


class DishonoredReturn(BaseModel):
    """The ODFI's counter-move against an improper return."""
    dishonor_id: str = Field(..., description="Dishonor primary key")
    return_id: str = Field(..., description="Return being dishonored")
    dishonor_code: str = Field(..., description="R61, R62, R67-R72")
    transmitted_at: str = Field(..., description="Transmission timestamp")
    dishonor_deadline_at: str = Field(..., description="Derived latest dishonor date")
    settlement_date: Optional[str] = Field(default=None, description="Dishonor settlement; nullable")
    contested_by_return_id: Optional[str] = Field(default=None, description="Contested dishonored return raised by the RDFI; nullable")
    contest_code: Optional[str] = Field(default=None, description="R73-R77 contest code; nullable")
    contested_at: Optional[str] = Field(default=None, description="Contest timestamp; nullable")
    status: str = Field(default="transmitted", description="transmitted, settled, contested or accepted")
    note: Optional[str] = Field(default=None, description="Free-text note; nullable")


class CorrectedData(BaseModel):
    """The corrected fields a Notification of Change carries."""
    routing_number: Optional[str] = Field(default=None, description="Corrected routing number; nullable")
    dfi_account_number: Optional[str] = Field(default=None, description="Corrected DFI account number; nullable")
    transaction_code: Optional[str] = Field(default=None, description="Corrected transaction code; nullable")
    individual_id: Optional[str] = Field(default=None, description="Corrected individual ID / receiver reference; nullable")
    company_name: Optional[str] = Field(default=None, description="Corrected company name; nullable")
    company_identification: Optional[str] = Field(default=None, description="Corrected company identification; nullable")


class NotificationOfChange(BaseModel):
    """A non-monetary correction the desk must apply within 6 banking days."""
    noc_id: str = Field(..., description="NOC primary key")
    trace_number: str = Field(..., description="Trace of the entry whose data was wrong")
    entry_id: str = Field(..., description="Entry whose data was wrong")
    receiver_account_id: str = Field(..., description="Receiver account whose data was wrong")
    change_code: str = Field(..., description="C01-C12")
    corrected_data: CorrectedData = Field(default_factory=CorrectedData, description="Corrected fields")
    received_at: str = Field(..., description="Receipt date")
    apply_deadline_at: str = Field(..., description="Derived apply-by date")
    status: str = Field(default="received", description="received, applied, rejected or overdue")
    applied_at: Optional[str] = Field(default=None, description="Apply timestamp; nullable")
    new_receiver_account_id: Optional[str] = Field(default=None, description="Account reseeded with corrected data; nullable")
    noc_hold_until: Optional[str] = Field(default=None, description="Stale-data hold date; nullable")


class RdfiResponse(BaseModel):
    """The RDFI's response to an ODFI R06 request."""
    response_code: Optional[str] = Field(default=None, description="Response return code; nullable")
    responded_at: Optional[str] = Field(default=None, description="Response timestamp; nullable")
    response_type: Optional[str] = Field(default=None, description="return or denial; nullable")
    note: Optional[str] = Field(default=None, description="Free-text note; nullable")


class ReturnRequest(BaseModel):
    """An ODFI R06 request that an RDFI return an entry."""
    request_id: str = Field(..., description="Request primary key")
    entry_id: str = Field(..., description="Entry being requested back")
    trace_number: str = Field(..., description="Trace of the requested entry")
    reason_code: str = Field(default="R06", description="Fixed R06")
    reason: str = Field(default="", description="Desk's stated reason")
    requested_at: str = Field(..., description="Request timestamp")
    response_deadline_at: str = Field(..., description="Derived RDFI response deadline")
    response: Optional[RdfiResponse] = Field(default=None, description="RDFI response; nullable")
    status: str = Field(default="pending", description="pending, responded, overdue or closed")


class ReversalEntry(BaseModel):
    """The desk's correction of its own erroneous origination."""
    reversal_id: str = Field(..., description="Reversal primary key")
    original_entry_id: str = Field(..., description="The erroneous entry")
    trace_number: str = Field(..., description="Trace of the original entry")
    file_id: str = Field(..., description="The reversing file")
    amount: str = Field(..., description="Must equal the original amount")
    reason_type: str = Field(..., description="erroneous_entry, duplicate_entry, incorrect_amount, wrong_receiver or unauthorized_origination")
    company_entry_description: str = Field(default="REVERSAL", description="Fixed REVERSAL")
    window_deadline_at: str = Field(..., description="Latest reversal transmission date")
    not_before_settlement_date: str = Field(..., description="A reversal may not settle before the original")
    status: str = Field(default="created", description="created, originated, settled or rejected")


class LedgerEvent(BaseModel):
    """An append-only audit-trail event."""
    event_id: str = Field(..., description="Event key")
    entity_type: str = Field(..., description="Entity the event concerns")
    entity_ref: str = Field(..., description="Id of the entity")
    type: str = Field(..., description="Event type, e.g. file.submitted")
    origin: str = Field(default="desk", description="desk, originator, fedach_operator or rdfi")
    created_at: str = Field(default="", description="Timestamp")
    payload_ref: Optional[str] = Field(default=None, description="Pointer to the payload; nullable")


class AchOriginationDeskState(BaseModel):
    """Complete desk state: profile, portfolio, ledgers and counters."""
    current_time: str = Field(default="2026-06-30T11:12:00-04:00", description="Simulated current ISO-8601 timestamp")
    desk_profile: DeskProfile = Field(default_factory=_default_desk_profile, description="The desk account seed")
    originators: Dict[str, Originator] = Field(default_factory=_default_originators, description="Originators keyed by id")
    receiver_accounts: Dict[str, ReceiverAccount] = Field(default_factory=_default_receiver_accounts, description="Receiver accounts keyed by id")
    receiver_authorizations: Dict[str, ReceiverAuthorization] = Field(default_factory=_default_authorizations, description="Receiver authorizations keyed by id")
    ach_files: Dict[str, AchFile] = Field(default_factory=_default_files, description="ACH files keyed by id")
    return_entries: Dict[str, ReturnEntry] = Field(default_factory=_default_returns, description="Inbound returns keyed by id")
    dishonored_returns: Dict[str, DishonoredReturn] = Field(default_factory=dict, description="Dishonored returns keyed by id")
    notifications_of_change: Dict[str, NotificationOfChange] = Field(default_factory=_default_nocs, description="Notifications of Change keyed by id")
    return_requests: Dict[str, ReturnRequest] = Field(default_factory=dict, description="R06 requests keyed by id")
    reversal_entries: Dict[str, ReversalEntry] = Field(default_factory=dict, description="Reversals keyed by id")
    ledger_events: Dict[str, LedgerEvent] = Field(default_factory=dict, description="Audit-trail events keyed by id")
    counters: Dict[str, int] = Field(
        default_factory=lambda: {
            "entry": 6, "batch": 4, "authorization": 5, "dishonor": 1,
            "request": 1, "reversal": 1, "event": 1, "receiver_account": 55124,
            "return": 4, "noc": 2, "receipt": 77120934,
        },
        description="Deterministic ID counters")


DATABASE_SCHEMA = [
    DeskProfile, Originator, ReceiverAccount, ReceiverAuthorization, AchFile,
    AchBatch, AchEntry, ReturnEntry, DishonoredReturn, NotificationOfChange,
    ReturnRequest, ReversalEntry, LedgerEvent, AchOriginationDeskState,
]

# ---------------------------------------------------------------------------
# reference tables (static controlled vocabulary)
# ---------------------------------------------------------------------------

REFERENCE_TABLES: Dict[str, List[Dict[str, RefValue]]] = {
    "sec_codes": [
        {"code": "PPD", "name": "Prearranged Payment and Deposit", "audience": "consumer",
         "monetary": "true", "key_rule": "written consumer authorization required"},
        {"code": "CCD", "name": "Cash Concentration or Disbursement", "audience": "corporate",
         "monetary": "true", "key_rule": "corporate agreement; R29/R05 exposure"},
        {"code": "CTX", "name": "Corporate Trade Exchange", "audience": "corporate",
         "monetary": "true", "key_rule": "addenda required (R25-class if missing)"},
        {"code": "WEB", "name": "Internet-Initiated/Mobile Entry", "audience": "consumer",
         "monetary": "true", "key_rule": "internet/e-sign authenticated authorization; R05/R07/R10 exposure"},
        {"code": "TEL", "name": "Telephone-Initiated Entry", "audience": "consumer",
         "monetary": "true", "key_rule": "oral authorization, recorded"},
        {"code": "ARC", "name": "Accounts Receivable Conversion", "audience": "consumer",
         "monetary": "true", "key_rule": "check conversion family"},
        {"code": "BOC", "name": "Back Office Conversion", "audience": "consumer",
         "monetary": "true", "key_rule": "check conversion family"},
        {"code": "POP", "name": "Point-of-Purchase", "audience": "consumer",
         "monetary": "true", "key_rule": "check conversion family"},
        {"code": "RCK", "name": "Re-presented Check", "audience": "consumer",
         "monetary": "true", "key_rule": "excluded from overall return-rate math"},
        {"code": "XCK", "name": "Destroyed Check", "audience": "consumer",
         "monetary": "true", "key_rule": "60-day return window"},
        {"code": "IAT", "name": "International ACH Transaction", "audience": "both",
         "monetary": "true", "key_rule": "cannot be a Same Day Entry; OFAC screening burden"},
        {"code": "ENR", "name": "Automated Enrollment Entry", "audience": "consumer",
         "monetary": "false", "key_rule": "cannot be a Same Day Entry; non-monetary"},
        {"code": "TRC", "name": "Truncated Check", "audience": "consumer",
         "monetary": "true", "key_rule": "ordinary SEC code for Same Day"},
        {"code": "TRX", "name": "Truncated Check (TRX)", "audience": "consumer",
         "monetary": "true", "key_rule": "ordinary SEC code for Same Day"},
        {"code": "COR", "name": "Automated Notification of Change", "audience": "both",
         "monetary": "false", "key_rule": "carries NOC addenda"},
        {"code": "MTE", "name": "Machine Transfer Entry", "audience": "consumer",
         "monetary": "true", "key_rule": "ATM-originated"},
        {"code": "ADV", "name": "Automated Accounting Advice", "audience": "corporate",
         "monetary": "false", "key_rule": "excludes from return-rate math"},
    ],
    "transaction_codes": [
        {"code": "22", "family": "checking", "direction": "credit", "kind": "standard"},
        {"code": "23", "family": "checking", "direction": "credit", "kind": "prenotification"},
        {"code": "24", "family": "checking", "direction": "credit", "kind": "zero_dollar"},
        {"code": "27", "family": "checking", "direction": "debit", "kind": "standard"},
        {"code": "28", "family": "checking", "direction": "debit", "kind": "prenotification"},
        {"code": "29", "family": "checking", "direction": "debit", "kind": "zero_dollar"},
        {"code": "32", "family": "savings", "direction": "credit", "kind": "standard"},
        {"code": "33", "family": "savings", "direction": "credit", "kind": "prenotification"},
        {"code": "34", "family": "savings", "direction": "credit", "kind": "zero_dollar"},
        {"code": "37", "family": "savings", "direction": "debit", "kind": "standard"},
        {"code": "38", "family": "savings", "direction": "debit", "kind": "prenotification"},
        {"code": "39", "family": "savings", "direction": "debit", "kind": "zero_dollar"},
        {"code": "52", "family": "loan", "direction": "credit", "kind": "standard"},
        {"code": "55", "family": "loan", "direction": "debit", "kind": "standard"},
    ],
    "service_class_codes": [
        {"code": "200", "name": "mixed debits and credits"},
        {"code": "220", "name": "credits only"},
        {"code": "225", "name": "debits only"},
        {"code": "280", "name": "automated accounting advices"},
    ],
    "return_codes": [
        {"code": code, **meta} for code, meta in RETURN_CODE_META.items()
    ],
    "dishonored_return_codes": [
        {"code": code, "title": DISHONOR_REASONS[code],
         "window": "5 banking days" if code in DIS_HONOR_CODES else "2 banking days",
         "group": "dishonor" if code in DIS_HONOR_CODES else "contest"}
        for code in DIS_HONOR_CODES + CONTEST_CODES
    ],
    "noc_change_codes": [
        {"code": code, "title": title} for code, title in NOC_CHANGE_TITLES.items()
    ],
    "same_day_windows": [
        {"window_id": "next_day", "submission_deadline_local": "16:45",
         "settlement_time_local": "", "same_day": "false"},
        {"window_id": "sda_1030", "submission_deadline_local": "10:30",
         "settlement_time_local": "13:00", "same_day": "true"},
        {"window_id": "sda_1445", "submission_deadline_local": "14:45",
         "settlement_time_local": "17:00", "same_day": "true"},
        {"window_id": "sda_1645", "submission_deadline_local": "16:45",
         "settlement_time_local": "18:00", "same_day": "true"},
    ],
    "same_day_entry_limits": [
        {"effective_date": row["effective_date"], "entry_limit": row["entry_limit"]}
        for row in SAME_DAY_ENTRY_LIMITS
    ],
    "return_rate_thresholds": [
        {"category": "unauthorized", "threshold": 0.005,
         "codes": "R05, R07, R10, R11, R29, R51"},
        {"category": "administrative", "threshold": 0.03, "codes": "R02, R03, R04"},
        {"category": "overall", "threshold": 0.15,
         "codes": "all debit returns excluding RCK"},
    ],
    "file_record_types": [
        {"record_type": "1", "name": "File Header",
         "fields": "immediate_destination, immediate_origin, file_creation_date, file_creation_time, file_id_modifier, record_size, blocking_factor, format_code"},
        {"record_type": "5", "name": "Company/Batch Header",
         "fields": "service_class_code, company_name, company_identification, sec_code, company_entry_description, company_descriptive_date, effective_entry_date, originating_dfi_identification, batch_number"},
        {"record_type": "6", "name": "Entry Detail",
         "fields": "transaction_code, receiving_dfi_identification, check_digit, dfi_account_number, amount, identification_number, individual_name, trace_number"},
        {"record_type": "7", "name": "Addenda", "fields": "addenda_type, addenda_information"},
        {"record_type": "8", "name": "Company/Batch Control",
         "fields": "entry_addenda_count, entry_hash, total_debit_entry_dollar_amount, total_credit_entry_dollar_amount"},
        {"record_type": "9", "name": "File Control",
         "fields": "batch_count, block_count, entry_addenda_count, entry_hash, total_debit_entry_dollar_amount, total_credit_entry_dollar_amount"},
    ],
    "deadline_categories": [{"category": c} for c in DEADLINE_CATEGORIES],
    "fed_holidays_2026": [{"date": d} for d in FED_HOLIDAYS_2026],
    "receiver_account_statuses": [{"status": s} for s in VALID_RECEIVER_STATUSES],
    "originator_statuses": [{"status": s} for s in VALID_ORIGINATOR_STATUSES],
}

# ---------------------------------------------------------------------------
# authoring policy
# ---------------------------------------------------------------------------

AUTHORING_POLICY = {
    "seed": [
        "/current_time", "/desk_profile", "/originators", "/receiver_accounts",
        "/receiver_authorizations", "/ach_files", "/return_entries",
        "/dishonored_returns", "/notifications_of_change", "/return_requests",
        "/reversal_entries", "/ledger_events", "/counters",
    ],
    "advance": [
        "/current_time", "/ach_files", "/return_entries", "/dishonored_returns",
        "/notifications_of_change", "/return_requests", "/reversal_entries",
        "/ledger_events", "/receiver_accounts", "/receiver_authorizations",
        "/originators", "/counters",
    ],
    "protected": [
        "/desk_profile/desk_id", "/desk_profile/routing_number",
        "/desk_profile/immediate_origin",
    ],
    "collections": {
        "/originators": {"key": "originator_id"},
        "/receiver_accounts": {"key": "receiver_account_id",
                               "counter": "/counters/receiver_account",
                               "counter_prefix": "ra_"},
        "/receiver_authorizations": {"key": "authorization_id",
                                     "counter": "/counters/authorization",
                                     "counter_prefix": "auth_"},
        "/ach_files": {"key": "file_id"},
        "/return_entries": {"key": "return_id", "counter": "/counters/return",
                            "counter_prefix": "ret_"},
        "/dishonored_returns": {"key": "dishonor_id",
                                "counter": "/counters/dishonor",
                                "counter_prefix": "dsh_"},
        "/notifications_of_change": {"key": "noc_id", "counter": "/counters/noc",
                                     "counter_prefix": "noc_"},
        "/return_requests": {"key": "request_id", "counter": "/counters/request",
                             "counter_prefix": "req_"},
        "/reversal_entries": {"key": "reversal_id",
                              "counter": "/counters/reversal",
                              "counter_prefix": "rev_"},
        "/ledger_events": {"key": "event_id", "counter": "/counters/event",
                           "counter_prefix": "evt_"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Validate domain invariants for authored seed/advance state.

    Raises ValueError for invalid links, conflicting identity copies,
    incomplete domain effects or changed committed history. Never mutates its
    inputs.
    """
    if mode not in ("seed", "advance"):
        raise ValueError("unknown authoring mode: %r" % (mode,))

    a_orgs = after.get("originators") or {}
    a_accounts = after.get("receiver_accounts") or {}
    a_auths = after.get("receiver_authorizations") or {}
    a_files = after.get("ach_files") or {}
    a_returns = after.get("return_entries") or {}
    a_nocs = after.get("notifications_of_change") or {}

    # referential integrity
    for aid, acct in a_accounts.items():
        if acct.get("originator_id") not in a_orgs:
            raise ValueError("receiver account %s references unknown originator" % aid)
    for auid, auth in a_auths.items():
        if auth.get("receiver_account_id") not in a_accounts:
            raise ValueError("authorization %s references unknown receiver account" % auid)
        if auth.get("originator_id") not in a_orgs:
            raise ValueError("authorization %s references unknown originator" % auid)
    for fid, f in a_files.items():
        if f.get("originator_id") not in a_orgs:
            raise ValueError("file %s references unknown originator" % fid)
        for batch in f.get("batches") or []:
            if batch.get("file_id") not in (None, fid):
                raise ValueError("batch %s links to a different file" % batch.get("batch_id"))
            for entry in batch.get("entries") or []:
                if entry.get("receiver_account_id") not in a_accounts:
                    raise ValueError("entry %s references unknown receiver account"
                                     % entry.get("entry_id"))
    for rid, ret in a_returns.items():
        if ret.get("entry_id") and ret.get("file_id") not in a_files:
            raise ValueError("return %s references unknown file" % rid)
    for nid, noc in a_nocs.items():
        if noc.get("receiver_account_id") and noc.get("receiver_account_id") not in a_accounts:
            raise ValueError("NOC %s references unknown receiver account" % nid)

    # ledger events are append-only
    before_events = set((before.get("ledger_events") or {}).keys())
    after_events = set((after.get("ledger_events") or {}).keys())
    if not before_events.issubset(after_events):
        raise ValueError("ledger events may not be removed")

    # committed return history may not be reverted or deleted
    before_returns = before.get("return_entries") or {}
    for rid, ret in before_returns.items():
        if ret.get("status") != "received":
            if rid not in a_returns:
                raise ValueError("committed return %s may not be deleted" % rid)
            if a_returns[rid].get("status") == "received":
                raise ValueError("committed return %s may not revert to received" % rid)

    # committed NOC history may not be reverted
    before_nocs = before.get("notifications_of_change") or {}
    for nid, noc in before_nocs.items():
        if noc.get("status") == "applied":
            if nid not in a_nocs:
                raise ValueError("applied NOC %s may not be deleted" % nid)
            if a_nocs[nid].get("status") != "applied":
                raise ValueError("applied NOC %s may not be un-applied" % nid)

    # protected desk identity
    b_desk = before.get("desk_profile") or {}
    a_desk = after.get("desk_profile") or {}
    for key in ("desk_id", "routing_number", "immediate_origin"):
        if key in b_desk and key in a_desk and b_desk[key] != a_desk[key]:
            raise ValueError("protected desk field %s may not change" % key)

    # reversals must equal the original amount
    for vid, rev in (after.get("reversal_entries") or {}).items():
        if rev.get("company_entry_description") != "REVERSAL":
            raise ValueError("reversal %s must carry the REVERSAL label" % vid)
        if rev.get("amount") is None or rev.get("trace_number") is None:
            raise ValueError("reversal %s is missing its amount or trace" % vid)


# ---------------------------------------------------------------------------
# environment
# ---------------------------------------------------------------------------

class AchOriginationExceptionDesk:
    """Bank-side ODFI ACH origination and exception-management desk."""

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = AchOriginationDeskState(**config)

    # ------------------------- private helpers -------------------------

    def _holidays(self) -> List[str]:
        return list(self.config.desk_profile.holiday_calendar)

    def _today(self) -> date:
        return _parse_date(self.config.desk_profile.today)

    def _now(self) -> str:
        return self.config.current_time

    def _now_hhmm(self) -> str:
        return self.config.current_time[11:16]

    def _offset(self) -> str:
        ts = self.config.current_time
        return ts[19:] if len(ts) > 19 else "-04:00"

    def _next_id(self, key: str, prefix: str, width: int) -> str:
        n = int(self.config.counters.get(key, 1))
        self.config.counters[key] = n + 1
        return "%s%0*d" % (prefix, width, n)

    def _alloc_seq(self, key: str) -> int:
        n = int(self.config.counters.get(key, 1))
        self.config.counters[key] = n + 1
        return n

    def _log(self, entity_type: str, entity_ref: str, type_: str,
             origin: str = "desk", payload_ref: Optional[str] = None) -> str:
        eid = self._next_id("event", "evt_", 8)
        self.config.ledger_events[eid] = LedgerEvent(
            event_id=eid, entity_type=entity_type, entity_ref=entity_ref,
            type=type_, origin=origin, created_at=self._now(), payload_ref=payload_ref)
        return eid

    def _window(self, window_id: str) -> Optional[AchWindow]:
        for w in self.config.desk_profile.windows:
            if w.window_id == window_id:
                return w
        return None

    def _cutoff_iso(self, window_id: str) -> Optional[str]:
        w = self._window(window_id)
        if w is None:
            return None
        return "%sT%s:00%s" % (self.config.desk_profile.today,
                               w.submission_deadline_local, self._offset())

    def _next_available_window(self) -> Optional[str]:
        now = self._now_hhmm()
        candidates = [w for w in self.config.desk_profile.windows if w.same_day]
        for w in sorted(candidates, key=lambda x: x.submission_deadline_local):
            if now < w.submission_deadline_local:
                return w.window_id
        return "next_day"

    def _iter_entries(self):
        for f in self.config.ach_files.values():
            for b in f.batches:
                for e in b.entries:
                    yield f, b, e

    def _find_entry(self, entry_id: str):
        for f, b, e in self._iter_entries():
            if e.entry_id == entry_id:
                return f, b, e
        return None, None, None

    def _find_batch(self, file: AchFile, batch_number: int) -> Optional[AchBatch]:
        for b in file.batches:
            if b.batch_number == batch_number:
                return b
        return None

    def _authorization_for(self, account_id: str, sec_code: str) -> Optional[ReceiverAuthorization]:
        best = None
        for a in self.config.receiver_authorizations.values():
            if a.receiver_account_id != account_id:
                continue
            if a.status != "valid":
                continue
            if a.sec_code != sec_code:
                continue
            best = a
        return best

    def _latest_authorization(self, account_id: str) -> Optional[ReceiverAuthorization]:
        found = None
        for aid in sorted(self.config.receiver_authorizations.keys()):
            a = self.config.receiver_authorizations[aid]
            if a.receiver_account_id == account_id:
                found = a
        return found

    def _applied_noc_routing(self, account_id: str) -> Optional[str]:
        latest = None
        for nid in sorted(self.config.notifications_of_change.keys()):
            n = self.config.notifications_of_change[nid]
            if n.receiver_account_id != account_id or n.status != "applied":
                continue
            if n.corrected_data.routing_number:
                latest = n.corrected_data.routing_number
        return latest

    def _applied_noc_hold(self, account_id: str) -> Optional[str]:
        """Latest noc_hold_until in force for an account with an applied NOC."""
        hold: Optional[str] = None
        account = self.config.receiver_accounts.get(account_id)
        if account is not None and account.noc_hold_until:
            try:
                _parse_date(account.noc_hold_until)
                hold = account.noc_hold_until
            except ValueError:
                hold = None
        for nid in sorted(self.config.notifications_of_change.keys()):
            n = self.config.notifications_of_change[nid]
            if n.receiver_account_id != account_id or n.status != "applied":
                continue
            if not n.noc_hold_until:
                continue
            try:
                _parse_date(n.noc_hold_until)
            except ValueError:
                continue
            if hold is None or n.noc_hold_until > hold:
                hold = n.noc_hold_until
        return hold

    def _refresh_noc_status(self) -> None:
        """Advance received NOCs past their apply deadline to overdue."""
        today = self._today()
        for nid in sorted(self.config.notifications_of_change.keys()):
            n = self.config.notifications_of_change[nid]
            if n.status != "received":
                continue
            try:
                due = _parse_date(n.apply_deadline_at)
            except ValueError:
                continue
            if today > due:
                n.status = "overdue"

    def _audit_trail(self, refs: List[str]) -> List[dict]:
        """Return the ledger events whose entity_ref is in refs, ordered by id."""
        wanted = list(refs)
        out: List[dict] = []
        for eid in sorted(self.config.ledger_events.keys()):
            ev = self.config.ledger_events[eid]
            if ev.entity_ref in wanted:
                out.append(ev.model_dump())
        return out

    def _recompute_control_totals(self, f: AchFile) -> None:
        debit = Decimal("0.00")
        credit = Decimal("0.00")
        entry_addenda = 0
        hash_sum = 0
        batch_count = 0
        for b in f.batches:
            batch_count += 1
            for e in b.entries:
                amt = _dec(e.amount)
                if e.transaction_code in DEBIT_CODES:
                    debit += amt
                elif e.transaction_code in CREDIT_CODES:
                    credit += amt
                entry_addenda += 1
                if e.addenda_indicator == "1":
                    entry_addenda += 1
                try:
                    hash_sum += int(e.receiving_dfi_identification or "0")
                except ValueError:
                    pass
        f.total_debit_entry_dollar_amount = _money(debit)
        f.total_credit_entry_dollar_amount = _money(credit)
        f.batch_count = batch_count
        f.entry_addenda_count = entry_addenda
        f.entry_hash = "%010d" % (hash_sum % 10 ** 10)
        records = 2 + (2 * batch_count) + entry_addenda
        f.block_count = (records + 9) // 10

    def _recompute_return_summary(self, f: AchFile) -> None:
        count = 0
        amount = Decimal("0.00")
        by_code: Dict[str, int] = {}
        by_cat: Dict[str, int] = {}
        for rid in sorted(self.config.return_entries.keys()):
            r = self.config.return_entries[rid]
            if r.file_id != f.file_id:
                continue
            count += 1
            amount += _dec(r.amount)
            by_code[r.return_code] = by_code.get(r.return_code, 0) + 1
            by_cat[r.rate_category] = by_cat.get(r.rate_category, 0) + 1
        f.return_summary = ReturnSummary(return_count=count, returned_amount=_money(amount),
                                         by_code=by_code, by_rate_category=by_cat)

    def _is_debit_entry(self, e: AchEntry) -> bool:
        return e.transaction_code in DEBIT_CODES

    def _live_file(self, f: AchFile) -> bool:
        return f.status in ("submitted", "originated", "partially_returned")

    def _recompute_exposure(self, originator_id: str) -> Decimal:
        total = Decimal("0.00")
        for f in self.config.ach_files.values():
            if f.originator_id != originator_id or not self._live_file(f):
                continue
            for b in f.batches:
                for e in b.entries:
                    if e.status == "originated" and self._is_debit_entry(e):
                        total += _dec(e.amount)
        org = self.config.originators.get(originator_id)
        if org is not None:
            org.current_exposure = _money(total)
        return total

    def _recompute_rates(self, originator_id: str) -> ReturnRates:
        org = self.config.originators[originator_id]
        pw = self.config.desk_profile.policy_windows
        today = self._today()
        start = today - timedelta(days=pw.rate_window_days)
        unauth = admin = total_returns = 0
        for r in self.config.return_entries.values():
            f, _b, _e = self._find_entry(r.entry_id)
            if f is None or f.originator_id != originator_id:
                continue
            if r.rate_category == "none":
                continue
            try:
                rsd = _parse_date(r.return_settlement_date)
            except ValueError:
                continue
            if not (start <= rsd <= today):
                continue
            total_returns += 1
            if r.rate_category == "unauthorized":
                unauth += 1
            elif r.rate_category == "administrative":
                admin += 1
        debits = max(1, org.debit_volume_baseline + total_returns)
        rates = ReturnRates(
            window_start=start.isoformat(), window_end=today.isoformat(),
            debit_count=debits,
            unauthorized_rate=round(unauth / debits, 6),
            administrative_rate=round(admin / debits, 6),
            overall_rate=round(total_returns / debits, 6),
        )
        breach = False
        if rates.unauthorized_rate > rates.thresholds.unauthorized:
            breach = True
        if rates.administrative_rate > rates.thresholds.administrative:
            breach = True
        if rates.overall_rate > rates.thresholds.overall:
            breach = True
        if breach:
            rates.status = "inquiry_open"
            rates.inquiry_deadline_at = (today + timedelta(days=pw.rate_remediation_days)).isoformat()
            rates.maintenance_deadline_at = (today + timedelta(days=pw.rate_maintenance_days)).isoformat()
        org.return_rates = rates
        return rates

    def _project_settlement(self, f: AchFile) -> date:
        today = self._today()
        holidays = self._holidays()
        base = _parse_date(f.effective_entry_date)
        if f.same_day:
            base = today
        same_day_push = False
        if f.same_day and f.sec_code in SAME_DAY_INELIGIBLE_SEC:
            same_day_push = True
        limit = _dec(self.config.desk_profile.same_day_entry_limit)
        for b in f.batches:
            for e in b.entries:
                if f.same_day and _dec(e.amount) > limit:
                    same_day_push = True
        if same_day_push:
            base = _next_banking_day(base, holidays)
        while not _is_banking_day(base, holidays):
            base = base + timedelta(days=1)
        return base

    def _validate_eed(self, is_credit: bool, same_day: bool, eed: str):
        """Return (ok, message, earliest, latest)."""
        holidays = self._holidays()
        today = self._today()
        try:
            parsed = _parse_date(eed)
        except ValueError:
            return False, "Effective Entry Date is not a valid date", None, None
        nbd = _next_banking_day(today, holidays)
        if same_day:
            if parsed != today:
                return (False, "Same Day Effective Entry Date must be the processing day",
                        today.isoformat(), today.isoformat())
            return True, "", today.isoformat(), today.isoformat()
        if is_credit:
            latest = _next_banking_day(nbd, holidays)
            if parsed not in (nbd, latest):
                return (False, "Credit Effective Entry Date must be 1 or 2 banking days after the processing date",
                        nbd.isoformat(), latest.isoformat())
            return True, "", nbd.isoformat(), latest.isoformat()
        if parsed != nbd:
            return (False, "Debit Effective Entry Date must be 1 banking day after the processing date",
                    nbd.isoformat(), nbd.isoformat())
        return True, "", nbd.isoformat(), nbd.isoformat()

    def _allocate_modifier(self, originator_id: str, creation_date: str, preferred: str) -> str:
        used = set()
        for f in self.config.ach_files.values():
            if f.originator_id == originator_id and f.file_creation_date == creation_date:
                used.add(f.file_id_modifier)
        if preferred not in used:
            return preferred
        for ch in "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789":
            if ch not in used:
                return ch
        return preferred

    def _unique_file_id(self, originator_id: str, creation_date: str, modifier: str) -> str:
        suffix = originator_id.replace("org_", "")
        base = "file_%s_%s_%s" % (creation_date.replace("-", ""), suffix, modifier)
        candidate = base
        n = 1
        while candidate in self.config.ach_files:
            n += 1
            candidate = base + str(n)
        return candidate

    def _originator_of_entry(self, entry_id: str) -> Optional[str]:
        f, _b, _e = self._find_entry(entry_id)
        return f.originator_id if f is not None else None

    def _deadline(self, category: str, entity_ref: str, obligation: str,
                  basis_field: str, basis_at: str, due_at: str, consequence: str,
                  source: str, originator_id: Optional[str] = None) -> dict:
        today = self._today()
        holidays = self._holidays()
        try:
            due_date = _parse_date(due_at)
        except ValueError:
            due_date = today
        days_remaining = (due_date - today).days
        bd_remaining = _bd_between(today, due_date, holidays)
        if days_remaining < 0:
            status = "overdue"
        elif days_remaining <= 3:
            status = "due_soon"
        else:
            status = "upcoming"
        return {
            "deadline_id": "DDL-%s-%s" % (str(entity_ref).upper(), category.upper()),
            "category": category,
            "entity_ref": entity_ref,
            "obligation": obligation,
            "basis_field": basis_field,
            "basis_at": basis_at,
            "due_at": due_at,
            "banking_days_remaining": bd_remaining,
            "days_remaining": days_remaining,
            "status": status,
            "consequence": consequence,
            "source": source,
            "_originator_id": originator_id,
        }

    def _all_deadlines(self) -> List[dict]:
        today = self._today()
        holidays = self._holidays()
        pw = self.config.desk_profile.policy_windows
        self._refresh_noc_status()
        out: List[dict] = []

        for fid in sorted(self.config.ach_files.keys()):
            f = self.config.ach_files[fid]
            if f.status in ("draft", "validated") and f.submission_deadline_at:
                out.append(self._deadline(
                    "window_cutoff", fid,
                    "Submit the file before the window closes or it settles next banking day",
                    "submission_deadline_at", f.submission_deadline_at,
                    f.submission_deadline_at,
                    "Effective Entry Date becomes stale; settlement moves to the next window",
                    SOURCE_NACHA_SDA, f.originator_id))
            if f.status in ("submitted", "originated", "partially_returned") and f.settlement_date:
                out.append(self._deadline(
                    "origination_settlement", fid,
                    "Funds settle for the originated file", "settlement_date",
                    f.settlement_date, f.settlement_date,
                    "The originator's settlement account must cover the file",
                    SOURCE_EXPOSURE, f.originator_id))

        for rid in sorted(self.config.return_entries.keys()):
            r = self.config.return_entries[rid]
            oid = self._originator_of_entry(r.entry_id)
            if r.status in ("received", "processed"):
                dishonor_due = _banking_days_after(_parse_date(r.return_settlement_date),
                                                   pw.dishonor_banking_days, holidays)
                if r.action_plan.dishonorable or not r.timely:
                    out.append(self._deadline(
                        "dishonor_window", rid,
                        "Dishonor the improper return within 5 banking days of its settlement",
                        "return_settlement_date", r.return_settlement_date,
                        dishonor_due.isoformat(),
                        "The improper return stands and the ODFI absorbs the loss",
                        SOURCE_DISHONOR, oid))
            if r.status == "received":
                out.append(self._deadline(
                    "return_response", rid,
                    "Process the inbound return and apply its action plan",
                    "received_at", r.received_at, r.return_settlement_date,
                    "The originator's return-rate clock keeps accruing",
                    SOURCE_RETURNS, oid))
                if r.return_code == "R11":
                    due = (_parse_date(r.original_settlement_date) + timedelta(days=60)).isoformat()
                    out.append(self._deadline(
                        "corrective_resubmit_60_day", rid,
                        "Correct the error and resubmit the R11 entry within 60 days",
                        "original_settlement_date", r.original_settlement_date, due,
                        "The one permitted R11 corrective resubmission is lost",
                        SOURCE_NACHA_UNAUTH, oid))
                if r.return_code in ("R01", "R09"):
                    due = (_parse_date(r.original_settlement_date)
                           + timedelta(days=pw.retry_window_days)).isoformat()
                    out.append(self._deadline(
                        "reinitiation_deadline", rid,
                        "Reinitiate within 180 days of the original settlement date",
                        "original_settlement_date", r.original_settlement_date, due,
                        "Retry rights expire", SOURCE_RETURNS, oid))

        for nid in sorted(self.config.notifications_of_change.keys()):
            n = self.config.notifications_of_change[nid]
            if n.status in ("received", "overdue"):
                oid = None
                f, _b, _e = self._find_entry(n.entry_id)
                if f is not None:
                    oid = f.originator_id
                out.append(self._deadline(
                    "noc_apply", nid, "Apply the Notification of Change to the receiver record",
                    "received_at", n.received_at, n.apply_deadline_at,
                    "The erroneous data may not be re-originated; continued use is a rules violation",
                    SOURCE_NOC, oid))

        for qid in sorted(self.config.return_requests.keys()):
            q = self.config.return_requests[qid]
            if q.status == "pending":
                oid = self._originator_of_entry(q.entry_id)
                out.append(self._deadline(
                    "request_return_response", qid,
                    "RDFI must respond to the R06 request within 10 banking days",
                    "requested_at", q.requested_at, q.response_deadline_at,
                    "Escalate to Nacha; the requested entry stays unsettled",
                    SOURCE_RETURNS, oid))

        for did in sorted(self.config.dishonored_returns.keys()):
            d = self.config.dishonored_returns[did]
            if d.status == "transmitted":
                basis = d.settlement_date or d.transmitted_at[:10]
                due = _banking_days_after(_parse_date(basis), pw.contest_banking_days, holidays)
                r = self.config.return_entries.get(d.return_id)
                oid = self._originator_of_entry(r.entry_id) if r else None
                out.append(self._deadline(
                    "contest_window", did,
                    "The RDFI's contest must arrive within 2 banking days of the dishonor settlement",
                    "settlement_date", basis, due.isoformat(),
                    "The dishonored return is accepted as final", SOURCE_DISHONOR, oid))

        for vid in sorted(self.config.reversal_entries.keys()):
            v = self.config.reversal_entries[vid]
            if v.status == "created":
                oid = self._originator_of_entry(v.original_entry_id)
                out.append(self._deadline(
                    "reversal_window", vid,
                    "Transmit the reversing entry within 5 banking days of the original settlement date",
                    "not_before_settlement_date", v.not_before_settlement_date,
                    v.window_deadline_at,
                    "The reversal is improper and no longer available",
                    SOURCE_NACHA_REVERSAL, oid))

        for oid in sorted(self.config.originators.keys()):
            rates = self._recompute_rates(oid)
            if rates.status == "inquiry_open" and rates.inquiry_deadline_at:
                out.append(self._deadline(
                    "unauthorized_rate_inquiry", oid,
                    "Reduce the return rate below its threshold",
                    "return_rates.unauthorized_rate",
                    "%.4f" % rates.unauthorized_rate, rates.inquiry_deadline_at,
                    "Case advances to the National System of Fines",
                    SOURCE_NACHA_RISK, oid))
                if rates.maintenance_deadline_at:
                    out.append(self._deadline(
                        "rate_maintenance_180_day", oid,
                        "Hold the reduced return rate for the maintenance window",
                        "return_rates.unauthorized_rate",
                        "%.4f" % rates.unauthorized_rate, rates.maintenance_deadline_at,
                        "Continued breach returns the case to the National System of Fines",
                        SOURCE_NACHA_RISK, oid))
        return out

    # ------------------------- profile & discovery -------------------------

    @tool
    def get_desk_profile(self) -> dict:
        """Read the desk profile: today, windows, limits, policy and calendar.

        Returns:
            Dictionary of the desk profile with today, now_local_et, the next
            banking day, the Same Day windows and limit, policy windows and the
            holiday calendar.
        """
        p = self.config.desk_profile
        today = self._today()
        nbd = _next_banking_day(today, self._holidays())
        data = p.model_dump()
        data["same_day_entry_limit"] = _effective_same_day_limit(today)
        data["today"] = today.isoformat()
        data["now_local_et"] = p.now_local_et
        data["next_banking_day"] = nbd.isoformat()
        return data

    @tool
    def get_reference_data(self, table: Optional[str] = None,
                           query: Optional[str] = None, limit: int = 50) -> dict:
        """Discover the legal inputs before any write.

        Args:
            table: Reference table name; null returns all shipped tables.
            query: Free-text filter over row values.
            limit: Maximum items returned.

        Returns:
            Dictionary with the table name, total results and item rows, or a
            refusal object for an unknown table.
        """
        if limit is None:
            limit = 50
        if limit < 1:
            return {"error": {"type": "invalid_request_error",
                              "code": "parameter_invalid",
                              "message": "Limit must be positive", "param": "limit"}}
        if table is not None and table not in REFERENCE_TABLES:
            return {"error": {"type": "invalid_request_error",
                              "code": "parameter_invalid",
                              "message": "Unknown table", "param": "table"}}
        q = (query or "").lower()

        def matches(row: Dict[str, RefValue]) -> bool:
            if not q:
                return True
            for key in sorted(row.keys()):
                if q in str(row[key]).lower():
                    return True
            return False

        if table is None:
            tables = {}
            for name in sorted(REFERENCE_TABLES.keys()):
                items = [r for r in REFERENCE_TABLES[name] if matches(r)]
                tables[name] = {"table": name, "total_results": len(items),
                                "items": items[:limit]}
            return {"table": None, "tables": tables}

        items = [r for r in REFERENCE_TABLES[table] if matches(r)]
        return {"table": table, "total_results": len(items), "items": items[:limit]}

    # ------------------------- originator administration -------------------------

    @tool
    def list_originators(self, status: Optional[str] = None,
                         sec_code: Optional[str] = None, query: Optional[str] = None,
                         limit: int = 25, offset: int = 0) -> dict:
        """List originators, optionally filtered and paginated.

        Args:
            status: Filter by originator status.
            sec_code: Filter to originators permitting this SEC code.
            query: Free-text filter over name and company identification.
            limit: Page size.
            offset: Page offset.

        Returns:
            Dictionary of originator summaries with total count and page info.
        """
        if limit is None or limit < 1 or limit > 100:
            return {"error": {"type": "invalid_request_error",
                              "code": "parameter_invalid",
                              "message": "Limit must be between 1 and 100", "param": "limit"}}
        if offset is None or offset < 0:
            return {"error": {"type": "invalid_request_error",
                              "code": "parameter_invalid",
                              "message": "Offset must be non-negative", "param": "offset"}}
        q = (query or "").lower()
        rows = []
        for oid in sorted(self.config.originators.keys()):
            o = self.config.originators[oid]
            if status is not None and o.status != status:
                continue
            if sec_code is not None and sec_code not in o.permitted_sec_codes:
                continue
            if q and q not in o.name.lower() and q not in o.company_identification.lower():
                continue
            self._recompute_exposure(oid)
            rows.append({
                "originator_id": o.originator_id, "name": o.name, "status": o.status,
                "permitted_sec_codes": list(o.permitted_sec_codes),
                "exposure_limit": o.exposure_limit,
                "current_exposure": o.current_exposure,
            })
        page = rows[offset:offset + limit]
        return {"originators": page, "total_elements": len(rows),
                "page": {"limit": limit, "offset": offset}}

    @tool
    def get_originator(self, originator_id: Optional[str] = None) -> dict:
        """Read one originator with its return-rate monitor and deadlines.

        Args:
            originator_id: Originator to read.

        Returns:
            Dictionary of the originator, or a refusal object when unknown.
        """
        if originator_id not in self.config.originators:
            return {"error": {"type": "invalid_request_error",
                              "code": "resource_missing",
                              "message": "No such originator", "param": "originator_id"}}
        self._recompute_exposure(originator_id)
        self._recompute_rates(originator_id)
        o = self.config.originators[originator_id]
        data = o.model_dump()
        deadlines = [self._public_deadline(d) for d in self._all_deadlines()
                     if d["_originator_id"] == originator_id]
        data["deadlines"] = deadlines
        refs = [originator_id]
        for fid in sorted(self.config.ach_files.keys()):
            if self.config.ach_files[fid].originator_id == originator_id:
                refs.append(fid)
        data["audit_trail"] = self._audit_trail(refs)
        return data

    @staticmethod
    def _public_deadline(d: dict) -> dict:
        out = dict(d)
        out.pop("_originator_id", None)
        return out

    @tool
    def update_originator_limits(self, originator_id: Optional[str] = None,
                                 exposure_limit: Optional[str] = None,
                                 permitted_sec_codes: Optional[List[str]] = None,
                                 status: Optional[str] = None,
                                 third_party_sender: Optional[bool] = None) -> dict:
        """Update an originator's limits, permitted SEC codes or status.

        Args:
            originator_id: Originator to update.
            exposure_limit: New settlement-date debit ceiling.
            permitted_sec_codes: Replacement list of permitted SEC codes.
            status: New status.
            third_party_sender: Whether the originator acts as a TPS.

        Returns:
            Dictionary of the updated originator, or a refusal object.
        """
        if originator_id not in self.config.originators:
            return {"error": {"type": "invalid_request_error",
                              "code": "resource_missing",
                              "message": "No such originator", "param": "originator_id"}}
        o = self.config.originators[originator_id]
        if permitted_sec_codes is not None:
            for code in permitted_sec_codes:
                if code not in VALID_SEC_CODES:
                    return {"success": False, "error": {
                        "code": 422, "type": "UNKNOWN_SEC_CODE",
                        "message": "SEC code %s is not a recognised NACHA code" % code,
                        "details": {"originator_id": originator_id, "sec_code": code}}}
        if status is not None and status not in VALID_ORIGINATOR_STATUSES:
            return {"success": False, "error": {
                "code": 422, "type": "INVALID_ORIGINATOR_STATUS",
                "message": "status must be one of %s" % ", ".join(VALID_ORIGINATOR_STATUSES),
                "details": {"originator_id": originator_id, "status": status}}}
        self._recompute_exposure(originator_id)
        if exposure_limit is not None:
            try:
                new_limit = _dec(exposure_limit)
            except Exception:
                return {"success": False, "error": {
                    "code": 422, "type": "INVALID_EXPOSURE_LIMIT",
                    "message": "exposure_limit must be a decimal string",
                    "details": {"requested_exposure_limit": exposure_limit}}}
            if new_limit < _dec(o.current_exposure):
                return {"success": False, "error": {
                    "code": 422, "type": "EXPOSURE_LIMIT_BELOW_OUTSTANDING",
                    "message": "exposure_limit %s is below the originator's current exposure %s"
                               % (_money(new_limit), o.current_exposure),
                    "details": {"originator_id": originator_id,
                                "current_exposure": o.current_exposure,
                                "requested_exposure_limit": _money(new_limit)}}}
            o.exposure_limit = _money(new_limit)
        if permitted_sec_codes is not None:
            seen = []
            for code in permitted_sec_codes:
                if code not in seen:
                    seen.append(code)
            o.permitted_sec_codes = seen
        if third_party_sender is not None:
            o.third_party_sender = bool(third_party_sender)
        if status is not None:
            if status == "terminated":
                unsettled = [f.file_id for f in self.config.ach_files.values()
                             if f.originator_id == originator_id
                             and f.status in ("submitted", "originated", "partially_returned")]
                if unsettled:
                    return {"success": False, "error": {
                        "code": 422, "type": "ORIGINATOR_HAS_UNSETTLED_FILES",
                        "message": "Cannot terminate an originator with unsettled originated files",
                        "details": {"originator_id": originator_id, "files": sorted(unsettled)}}}
            o.status = status
        o.updated_at = self._now()
        self._log("originator", originator_id, "originator.updated")
        return {"originator_id": o.originator_id, "exposure_limit": o.exposure_limit,
                "current_exposure": o.current_exposure,
                "permitted_sec_codes": list(o.permitted_sec_codes),
                "status": o.status, "third_party_sender": o.third_party_sender,
                "updated_at": o.updated_at}

    # ------------------------- receiver standing -------------------------

    @tool
    def list_receiver_accounts(self, originator_id: Optional[str] = None,
                               status: Optional[str] = None,
                               routing_number: Optional[str] = None,
                               query: Optional[str] = None,
                               limit: int = 25, offset: int = 0) -> dict:
        """List receiver accounts, optionally filtered and paginated.

        Args:
            originator_id: Owning originator filter.
            status: Filter by receiver account status.
            routing_number: Filter by routing number.
            query: Free-text filter over individual name and receiver reference.
            limit: Page size.
            offset: Page offset.

        Returns:
            Dictionary of receiver account summaries with total count and page info.
        """
        if limit is None or limit < 1 or limit > 100:
            return {"error": {"type": "invalid_request_error",
                              "code": "parameter_invalid",
                              "message": "Limit must be between 1 and 100", "param": "limit"}}
        if offset is None or offset < 0:
            return {"error": {"type": "invalid_request_error",
                              "code": "parameter_invalid",
                              "message": "Offset must be non-negative", "param": "offset"}}
        q = (query or "").lower()
        rows = []
        for rid in sorted(self.config.receiver_accounts.keys()):
            a = self.config.receiver_accounts[rid]
            if originator_id is not None and a.originator_id != originator_id:
                continue
            if status is not None and a.status != status:
                continue
            if routing_number is not None and a.routing_number != routing_number:
                continue
            if q and q not in a.individual_name.lower() and q not in a.receiver_reference.lower():
                continue
            rows.append({
                "receiver_account_id": a.receiver_account_id,
                "originator_id": a.originator_id,
                "individual_name": a.individual_name,
                "routing_number": a.routing_number,
                "account_type": a.account_type,
                "status": a.status,
                "ach_return_code": a.ach_return_code,
                "block_reason": a.block_reason,
            })
        page = rows[offset:offset + limit]
        return {"receiver_accounts": page, "total_elements": len(rows),
                "page": {"limit": limit, "offset": offset}}

    @tool
    def get_receiver_account(self, receiver_account_id: Optional[str] = None) -> dict:
        """Read a receiver account with its authorization and return history.

        Args:
            receiver_account_id: Receiver account to read.

        Returns:
            Dictionary of the receiver account, or a refusal object when unknown.
        """
        if receiver_account_id not in self.config.receiver_accounts:
            return {"error": {"type": "invalid_request_error",
                              "code": "resource_missing",
                              "message": "No such receiver account",
                              "param": "receiver_account_id"}}
        self._refresh_noc_status()
        a = self.config.receiver_accounts[receiver_account_id]
        data = a.model_dump()
        auth = self._latest_authorization(receiver_account_id)
        data["authorization"] = auth.model_dump() if auth else None
        last_return = None
        if a.last_return_id and a.last_return_id in self.config.return_entries:
            last_return = self.config.return_entries[a.last_return_id].model_dump()
        data["last_return"] = last_return
        nocs = []
        for nid in sorted(self.config.notifications_of_change.keys()):
            n = self.config.notifications_of_change[nid]
            if n.receiver_account_id == receiver_account_id:
                nocs.append(n.model_dump())
        data["notifications_of_change"] = nocs
        history = []
        for rid in sorted(self.config.return_entries.keys()):
            r = self.config.return_entries[rid]
            _f, _b, e = self._find_entry(r.entry_id)
            if e is not None and e.receiver_account_id == receiver_account_id:
                history.append({
                    "return_id": r.return_id, "return_code": r.return_code,
                    "original_settlement_date": r.original_settlement_date,
                    "return_settlement_date": r.return_settlement_date,
                    "rate_category": r.rate_category, "timely": r.timely,
                })
        data["return_history"] = history
        return data

    @tool
    def register_receiver_authorization(self, receiver_account_id: Optional[str] = None,
                                        sec_code: Optional[str] = None,
                                        authorization_type: Optional[str] = None,
                                        signed_at: Optional[str] = None,
                                        amount_ceiling: Optional[str] = None,
                                        recurring: bool = False,
                                        notice_days_advance: int = 0,
                                        evidence_ref: Optional[str] = None,
                                        expires_at: Optional[str] = None) -> dict:
        """Register a receiver authorization making a consumer debit lawful.

        Args:
            receiver_account_id: Account being authorized.
            sec_code: PPD, WEB, TEL, CCD or CTX.
            authorization_type: written_consumer, web_e_sign, oral_recorded_tel or corporate_agreement.
            signed_at: Evidentiary date; must not be in the future.
            amount_ceiling: Maximum per-entry amount agreed.
            recurring: Whether the standing authorization covers multiple debits.
            notice_days_advance: Advance notice days promised to the receiver.
            evidence_ref: Pointer to stored written statement or SOUP evidence.
            expires_at: Optional expiry date.

        Returns:
            Dictionary of the created authorization, or a refusal object.
        """
        if receiver_account_id not in self.config.receiver_accounts:
            return {"error": {"type": "invalid_request_error",
                              "code": "resource_missing",
                              "message": "No such receiver account",
                              "param": "receiver_account_id"}}
        if sec_code not in SEC_TO_AUTH_TYPE:
            return {"success": False, "error": {
                "code": 422, "type": "UNKNOWN_SEC_CODE",
                "message": "sec_code must be one of PPD, WEB, TEL, CCD, CTX",
                "details": {"sec_code": sec_code}}}
        if authorization_type != SEC_TO_AUTH_TYPE[sec_code]:
            return {"success": False, "error": {
                "code": 422, "type": "AUTHORIZATION_TYPE_MISMATCH",
                "message": "SEC code %s requires %s" % (sec_code, SEC_TO_AUTH_TYPE[sec_code]),
                "details": {"receiver_account_id": receiver_account_id,
                            "sec_code": sec_code,
                            "authorization_type": authorization_type}}}
        account = self.config.receiver_accounts[receiver_account_id]
        if account.status == "closed_by_rdfi":
            return {"success": False, "error": {
                "code": 422, "type": "ACCOUNT_CLOSED_BY_RDFI",
                "message": "Cannot register an authorization for an account closed by the RDFI",
                "details": {"receiver_account_id": receiver_account_id}}}
        if signed_at is None:
            return {"success": False, "error": {
                "code": 422, "type": "MISSING_SIGNED_AT",
                "message": "signed_at is required",
                "details": {"receiver_account_id": receiver_account_id}}}
        if _parse_date(signed_at) > self._today():
            return {"success": False, "error": {
                "code": 422, "type": "SIGNED_AT_IN_FUTURE",
                "message": "signed_at may not be in the future",
                "details": {"signed_at": signed_at, "today": self._today().isoformat()}}}
        if authorization_type != "corporate_agreement" and not evidence_ref:
            return {"success": False, "error": {
                "code": 422, "type": "EVIDENCE_REQUIRED",
                "message": "evidence_ref is required for consumer authorizations",
                "details": {"receiver_account_id": receiver_account_id,
                            "sec_code": sec_code}}}
        if amount_ceiling is not None:
            try:
                amount_ceiling = _money(amount_ceiling)
            except Exception:
                return {"success": False, "error": {
                    "code": 422, "type": "INVALID_AMOUNT_CEILING",
                    "message": "amount_ceiling must be a decimal string",
                    "details": {"amount_ceiling": amount_ceiling}}}
        auth_id = self._next_id("authorization", "auth_", 6)
        auth = ReceiverAuthorization(
            authorization_id=auth_id, receiver_account_id=receiver_account_id,
            originator_id=account.originator_id, sec_code=sec_code,
            authorization_type=authorization_type, signed_at=signed_at,
            amount_ceiling=amount_ceiling, recurring=bool(recurring),
            notice_days_advance=int(notice_days_advance or 0),
            evidence_ref=evidence_ref, status="valid", expires_at=expires_at)
        self.config.receiver_authorizations[auth_id] = auth
        self._log("authorization", auth_id, "authorization.registered")
        return auth.model_dump()

    @tool
    def revoke_receiver_authorization(self, receiver_account_id: Optional[str] = None,
                                      authorization_id: Optional[str] = None,
                                      revoked_at: Optional[str] = None,
                                      source: Optional[str] = None,
                                      reason: Optional[str] = None) -> dict:
        """Revoke a receiver authorization and stop initiation immediately.

        Args:
            receiver_account_id: Account whose authorization is revoked.
            authorization_id: Authorization to revoke.
            revoked_at: Revocation date.
            source: What triggered the revocation.
            reason: Free-text reason.

        Returns:
            Dictionary of the revocation result, or a refusal object.
        """
        if receiver_account_id not in self.config.receiver_accounts:
            return {"error": {"type": "invalid_request_error",
                              "code": "resource_missing",
                              "message": "No such receiver account",
                              "param": "receiver_account_id"}}
        auth = self.config.receiver_authorizations.get(authorization_id)
        if auth is None or auth.receiver_account_id != receiver_account_id:
            return {"error": {"type": "invalid_request_error",
                              "code": "resource_missing",
                              "message": "No such authorization",
                              "param": "authorization_id"}}
        if auth.status == "revoked":
            return {"success": False, "error": {
                "code": 422, "type": "AUTHORIZATION_ALREADY_REVOKED",
                "message": "Authorization %s is already revoked" % authorization_id,
                "details": {"authorization_id": authorization_id,
                            "revoked_at": auth.revoked_at}}}
        auth.status = "revoked"
        auth.revoked_at = revoked_at or self._today().isoformat()
        account = self.config.receiver_accounts[receiver_account_id]
        account.status = "requires_new_authorization"
        account.updated_at = self._now()
        self._log("authorization", authorization_id, "authorization.revoked")
        return {"authorization_id": authorization_id,
                "receiver_account_id": receiver_account_id, "status": "revoked",
                "revoked_at": auth.revoked_at, "source": source, "reason": reason,
                "receiver_account_status": account.status,
                "reinitiation_blocked": True}

    @tool
    def update_receiver_account(self, receiver_account_id: Optional[str] = None,
                                routing_number: Optional[str] = None,
                                account_number: Optional[str] = None,
                                account_type: Optional[str] = None,
                                individual_name: Optional[str] = None,
                                status: Optional[str] = None,
                                block_reason: Optional[str] = None) -> dict:
        """Apply corrected receiver data or change a receiver account's standing.

        Args:
            receiver_account_id: Account to update.
            routing_number: Corrected receiving DFI routing number.
            account_number: Corrected DFI account number.
            account_type: checking, savings, general_ledger or loan.
            individual_name: Corrected receiving name.
            status: New status.
            block_reason: Reason recorded when blocking.

        Returns:
            Dictionary of the updated account, or a refusal object.
        """
        if receiver_account_id not in self.config.receiver_accounts:
            return {"error": {"type": "invalid_request_error",
                              "code": "resource_missing",
                              "message": "No such receiver account",
                              "param": "receiver_account_id"}}
        account = self.config.receiver_accounts[receiver_account_id]
        if status is not None and status not in VALID_RECEIVER_STATUSES:
            return {"success": False, "error": {
                "code": 422, "type": "INVALID_RECEIVER_STATUS",
                "message": "status must be one of %s" % ", ".join(VALID_RECEIVER_STATUSES),
                "details": {"receiver_account_id": receiver_account_id, "status": status}}}
        if account_type is not None and account_type not in ("checking", "savings",
                                                             "general_ledger", "loan"):
            return {"success": False, "error": {
                "code": 422, "type": "INVALID_ACCOUNT_TYPE",
                "message": "account_type must be checking, savings, general_ledger or loan",
                "details": {"account_type": account_type}}}
        if routing_number is not None:
            if not _aba_valid(routing_number):
                return {"success": False, "error": {
                    "code": 422, "type": "ROUTING_NUMBER_CHECK_DIGIT",
                    "message": "routing_number %s fails the ABA check digit" % routing_number,
                    "details": {"receiver_account_id": receiver_account_id,
                                "routing_number": routing_number}}}
            applied = self._applied_noc_routing(receiver_account_id)
            if applied is not None and routing_number != applied:
                return {"success": False, "error": {
                    "code": 422, "type": "ROUTING_DIFFERS_FROM_APPLIED_NOC",
                    "message": "routing_number %s conflicts with the last applied NOC's corrected routing %s"
                               % (routing_number, applied),
                    "details": {"receiver_account_id": receiver_account_id,
                                "applied_noc_routing_number": applied,
                                "requested_routing_number": routing_number}}}
        if status == "active":
            has_valid = any(a.receiver_account_id == receiver_account_id and a.status == "valid"
                            for a in self.config.receiver_authorizations.values())
            if account.status == "requires_new_authorization" and not has_valid:
                return {"success": False, "error": {
                    "code": 422, "type": "NEW_AUTHORIZATION_REQUIRED",
                    "message": "Cannot restore active while no valid authorization exists",
                    "details": {"receiver_account_id": receiver_account_id,
                                "status": "requires_new_authorization"}}}
        if routing_number is not None:
            account.routing_number = routing_number
        if account_number is not None:
            account.account_number_masked = _mask_account(account_number)
        if account_type is not None:
            account.account_type = account_type
        if individual_name is not None:
            account.individual_name = individual_name
        if status is not None:
            account.status = status
            if status == "active":
                account.block_reason = None
            elif block_reason is not None:
                account.block_reason = block_reason
        account.updated_at = self._now()
        self._log("receiver_account", receiver_account_id, "receiver_account.updated")
        return account.model_dump()

    # ------------------------- origination -------------------------

    @tool
    def create_ach_file(self, originator_id: Optional[str] = None,
                        sec_code: Optional[str] = None,
                        effective_entry_date: Optional[str] = None,
                        same_day: bool = False,
                        company_entry_description: Optional[str] = None,
                        company_descriptive_date: Optional[str] = None,
                        file_id_modifier: Optional[str] = None,
                        service_class_code: Optional[str] = None) -> dict:
        """Open a draft ACH submission for an originator.

        Args:
            originator_id: Owning originator.
            sec_code: Batch SEC code for the file.
            effective_entry_date: Requested banking-day Effective Entry Date.
            same_day: Whether Same Day processing is requested.
            company_entry_description: Batch header field 10 description.
            company_descriptive_date: Optional SDHHMM Same Day intent indicator.
            file_id_modifier: Single uppercase letter/digit distinguishing same-day files.
            service_class_code: 225 for debits, 220 for credits.

        Returns:
            Dictionary of the draft file, or a refusal object.
        """
        if originator_id not in self.config.originators:
            return {"error": {"type": "invalid_request_error",
                              "code": "resource_missing",
                              "message": "No such originator", "param": "originator_id"}}
        org = self.config.originators[originator_id]
        if sec_code not in VALID_SEC_CODES:
            return {"success": False, "error": {
                "code": 422, "type": "UNKNOWN_SEC_CODE",
                "message": "sec_code %s is not a recognised NACHA code" % sec_code,
                "details": {"sec_code": sec_code}}}
        if sec_code not in org.permitted_sec_codes:
            return {"success": False, "error": {
                "code": 422, "type": "SEC_CODE_NOT_PERMITTED",
                "message": "SEC code %s is outside the originator's permitted SEC codes" % sec_code,
                "details": {"originator_id": originator_id, "sec_code": sec_code,
                            "permitted_sec_codes": list(org.permitted_sec_codes)}}}
        if service_class_code is None:
            service_class_code = "225"
        if service_class_code not in ("200", "220", "225", "280"):
            return {"success": False, "error": {
                "code": 422, "type": "INVALID_SERVICE_CLASS_CODE",
                "message": "service_class_code must be 200, 220, 225 or 280",
                "details": {"service_class_code": service_class_code}}}
        if not company_entry_description:
            return {"success": False, "error": {
                "code": 422, "type": "MISSING_ENTRY_DESCRIPTION",
                "message": "company_entry_description is required",
                "details": {"originator_id": originator_id}}}
        modifier = file_id_modifier or "A"
        if len(modifier) != 1 or not modifier.isalnum() or not modifier.isupper():
            return {"success": False, "error": {
                "code": 422, "type": "INVALID_FILE_ID_MODIFIER",
                "message": "file_id_modifier must be a single uppercase letter or digit",
                "details": {"file_id_modifier": file_id_modifier}}}
        today = self._today()
        today_iso = today.isoformat()
        # derive the window first so the Same Day rule is evaluated correctly
        use_same_day = False
        window_id = "next_day"
        if same_day:
            if not self.config.desk_profile.same_day_enabled:
                return {"success": False, "error": {
                    "code": 422, "type": "SAME_DAY_NOT_ENABLED",
                    "message": "The desk does not offer Same Day ACH origination",
                    "details": {"originator_id": originator_id}}}
            now = self._now_hhmm()
            available = [w for w in self.config.desk_profile.windows
                         if w.same_day and now < w.submission_deadline_local]
            if available:
                window_id = sorted(available,
                                   key=lambda w: w.submission_deadline_local)[0].window_id
                use_same_day = True
            else:
                window_id = "next_day"
                use_same_day = False
        is_credit = service_class_code == "220"
        ok, msg, earliest, latest = self._validate_eed(is_credit, use_same_day,
                                                       effective_entry_date or "")
        if not ok:
            return {"success": False, "error": {
                "code": 422, "type": "EFFECTIVE_ENTRY_DATE_INVALID",
                "message": msg,
                "details": {"effective_entry_date": effective_entry_date,
                            "earliest_allowed": earliest, "latest_allowed": latest}}}
        # duplicate-file edit
        for f in self.config.ach_files.values():
            if (f.originator_id == originator_id and f.file_creation_date == today_iso
                    and f.file_id_modifier == modifier):
                return {"success": False, "error": {
                    "code": 422, "type": "DUPLICATE_FILE_EDIT",
                    "message": "A file with modifier %s already exists for %s on %s"
                               % (modifier, originator_id, today_iso),
                    "details": {"originator_id": originator_id,
                                "file_creation_date": today_iso,
                                "file_id_modifier": modifier}}}
        file_id = self._unique_file_id(originator_id, today_iso, modifier)
        window = self._window(window_id)
        f = AchFile(
            file_id=file_id, originator_id=originator_id, file_id_modifier=modifier,
            immediate_destination="          ", immediate_origin=self.config.desk_profile.immediate_origin,
            file_creation_date=today_iso, file_creation_time=self._now_hhmm().replace(":", ""),
            same_day=use_same_day, effective_entry_date=effective_entry_date,
            window=window_id, submission_deadline_at=self._cutoff_iso(window_id),
            settlement_date=None, status="draft", sec_code=sec_code,
            service_class_code=service_class_code,
            company_entry_description=company_entry_description,
            company_descriptive_date=company_descriptive_date, batches=[],
            created_at=self._now())
        self.config.ach_files[file_id] = f
        self._log("ach_file", file_id, "file.created")
        data = f.model_dump()
        data["projected_settlement_date"] = self._project_settlement(f).isoformat()
        data["window"] = window_id
        return data

    @tool
    def set_file_entries(self, file_id: Optional[str] = None,
                         batch_number: Optional[int] = None,
                         entries: Optional[List[Dict[str, str]]] = None,
                         replace: bool = True) -> dict:
        """Populate or replace a batch's entries in a draft file.

        Args:
            file_id: Target file.
            batch_number: 1-based batch to fill.
            entries: Entry dicts with receiver_account_id, transaction_code, amount,
                identification_number, individual_name, addenda_indicator and
                addenda_content.
            replace: Whether to replace the batch's existing entries.

        Returns:
            Dictionary of the batch and control totals, or a refusal object.
        """
        f = self.config.ach_files.get(file_id)
        if f is None:
            return {"error": {"type": "invalid_request_error",
                              "code": "resource_missing",
                              "message": "No such file", "param": "file_id"}}
        if f.status not in ("draft", "validated"):
            return {"success": False, "error": {
                "code": 422, "type": "FILE_NOT_EDITABLE",
                "message": "Entries may only be set on draft or validated files",
                "details": {"file_id": file_id, "status": f.status}}}
        if batch_number is None or batch_number < 1:
            return {"success": False, "error": {
                "code": 422, "type": "INVALID_BATCH_NUMBER",
                "message": "batch_number must be a 1-based integer",
                "details": {"batch_number": batch_number}}}
        if not entries:
            return {"success": False, "error": {
                "code": 422, "type": "NO_ENTRIES",
                "message": "At least one entry is required",
                "details": {"file_id": file_id}}}
        org = self.config.originators[f.originator_id]
        # validate the complete request before the first write
        prepared = []
        for idx, raw in enumerate(entries):
            if not isinstance(raw, dict):
                return {"success": False, "error": {
                    "code": 422, "type": "MALFORMED_ENTRY",
                    "message": "Each entry must be an object",
                    "details": {"index": idx}}}
            ra_id = str(raw.get("receiver_account_id") or "")
            code = str(raw.get("transaction_code") or "")
            amount = raw.get("amount", "0.00")
            if ra_id not in self.config.receiver_accounts:
                return {"success": False, "error": {
                    "code": 422, "type": "UNKNOWN_RECEIVER_ACCOUNT",
                    "message": "receiver_account_id %s does not exist" % ra_id,
                    "details": {"index": idx, "receiver_account_id": ra_id}}}
            account = self.config.receiver_accounts[ra_id]
            if account.originator_id != f.originator_id:
                return {"success": False, "error": {
                    "code": 422, "type": "RECEIVER_ORIGINATOR_MISMATCH",
                    "message": "receiver account %s belongs to a different originator" % ra_id,
                    "details": {"index": idx, "receiver_account_id": ra_id}}}
            if code not in VALID_TRANSACTION_CODES:
                return {"success": False, "error": {
                    "code": 422, "type": "INVALID_TRANSACTION_CODE",
                    "message": "transaction_code %s is not a recognised NACHA code" % code,
                    "details": {"index": idx, "transaction_code": code}}}
            try:
                amt = _dec(amount)
            except Exception:
                return {"success": False, "error": {
                    "code": 422, "type": "INVALID_AMOUNT",
                    "message": "amount must be a decimal string",
                    "details": {"index": idx, "amount": amount}}}
            if amt < 0:
                return {"success": False, "error": {
                    "code": 422, "type": "NEGATIVE_AMOUNT",
                    "message": "amount must be non-negative",
                    "details": {"index": idx, "amount": amount}}}
            if code in PRENOTE_CODES or code in ZERO_DOLLAR_CODES:
                if amt != Decimal("0.00"):
                    return {"success": False, "error": {
                        "code": 422, "type": "PRENOTE_AMOUNT_NOT_ZERO",
                        "message": "Transaction code %s must carry amount 0.00" % code,
                        "details": {"index": idx, "transaction_code": code,
                                    "amount": _money(amt)}}}
            addenda = str(raw.get("addenda_indicator") or ("1" if raw.get("addenda_content") else "0"))
            if addenda not in ("0", "1"):
                return {"success": False, "error": {
                    "code": 422, "type": "INVALID_ADDENDA_INDICATOR",
                    "message": "addenda_indicator must be 0 or 1",
                    "details": {"index": idx, "addenda_indicator": addenda}}}
            routing = account.routing_number
            prepared.append({
                "receiver_account_id": ra_id, "transaction_code": code,
                "amount": _money(amt), "account": account,
                "identification_number": str(raw.get("identification_number")
                                             or account.receiver_reference),
                "individual_name": str(raw.get("individual_name")
                                       or account.individual_name),
                "addenda_indicator": addenda,
                "addenda_content": raw.get("addenda_content"),
                "receiving_dfi_identification": routing[:8],
                "check_digit": routing[8] if len(routing) == 9 else "0",
                "dfi_account_number": account.account_number_masked,
            })
        existing = self._find_batch(f, int(batch_number))
        if existing is not None and replace:
            batch = AchBatch(
                batch_id=existing.batch_id, file_id=f.file_id,
                service_class_code=f.service_class_code, company_name=org.name[:16],
                company_identification=org.company_identification, sec_code=f.sec_code,
                company_entry_description=f.company_entry_description,
                company_descriptive_date=f.company_descriptive_date,
                effective_entry_date=f.effective_entry_date,
                batch_number=int(batch_number), entries=[])
        else:
            batch_id = self._next_id("batch", "bat_", 8)
            batch = AchBatch(
                batch_id=batch_id, file_id=f.file_id,
                service_class_code=f.service_class_code, company_name=org.name[:16],
                company_identification=org.company_identification, sec_code=f.sec_code,
                company_entry_description=f.company_entry_description,
                company_descriptive_date=f.company_descriptive_date,
                effective_entry_date=f.effective_entry_date,
                batch_number=int(batch_number), entries=[])
        created = []
        for item in prepared:
            seq = self._alloc_seq("entry")
            entry_id = "ent_%08d" % seq
            trace = "%s%07d" % (org.originating_dfi_identification, seq)
            entry = AchEntry(
                entry_id=entry_id, batch_id=batch.batch_id,
                receiver_account_id=item["receiver_account_id"],
                transaction_code=item["transaction_code"],
                receiving_dfi_identification=item["receiving_dfi_identification"],
                check_digit=item["check_digit"],
                dfi_account_number=item["dfi_account_number"],
                amount=item["amount"], identification_number=item["identification_number"],
                individual_name=item["individual_name"],
                addenda_indicator=item["addenda_indicator"],
                addenda_content=item["addenda_content"], trace_number=trace,
                status="draft", same_day=f.same_day, created_at=self._now())
            batch.entries.append(entry)
            created.append(entry)
        if existing is not None and replace:
            for i, b in enumerate(f.batches):
                if b.batch_number == int(batch_number):
                    f.batches[i] = batch
                    break
        else:
            f.batches.append(batch)
        f.batches.sort(key=lambda b: b.batch_number)
        if created:
            f.immediate_destination = " " + created[0].receiving_dfi_identification[:8] + created[0].check_digit
        self._recompute_control_totals(f)
        self._log("ach_file", f.file_id, "file.entries_set")
        return {
            "file_id": f.file_id, "batch_number": batch.batch_number,
            "service_class_code": batch.service_class_code,
            "entries": [{"entry_id": e.entry_id, "transaction_code": e.transaction_code,
                         "trace_number": e.trace_number, "amount": e.amount,
                         "receiver_account_id": e.receiver_account_id,
                         "status": e.status} for e in created],
            "total_debit_entry_dollar_amount": f.total_debit_entry_dollar_amount,
            "total_credit_entry_dollar_amount": f.total_credit_entry_dollar_amount,
            "entry_addenda_count": f.entry_addenda_count, "entry_hash": f.entry_hash,
        }

    @tool
    def validate_file(self, file_id: Optional[str] = None) -> dict:
        """Run the NACHA edit checks on a file; a clean draft becomes validated.

        Args:
            file_id: File to edit-check.

        Returns:
            Dictionary with the file status, control totals, violations and
            warnings, or a refusal object when the file is unknown.
        """
        f = self.config.ach_files.get(file_id)
        if f is None:
            return {"error": {"type": "invalid_request_error",
                              "code": "resource_missing",
                              "message": "No such file", "param": "file_id"}}
        violations: List[dict] = []
        warnings: List[dict] = []
        org = self.config.originators.get(f.originator_id)
        holidays = self._holidays()
        today = self._today()
        limit = _dec(self.config.desk_profile.same_day_entry_limit)

        def vio(code, severity, message, entry_ref=None, source=SOURCE_RETURNS):
            item = {"code": code, "severity": severity, "message": message,
                    "entry_ref": entry_ref, "source": source}
            if severity == "error":
                violations.append(item)
            else:
                warnings.append(item)

        if org is None:
            vio("UNKNOWN_ORIGINATOR", "error", "The file's originator does not exist")
        else:
            if not org.company_identification.isalnum() or len(org.company_identification) != 10:
                vio("COMPANY_IDENTIFICATION_MALFORMED", "error",
                    "company_identification %s is not 10 alphanumeric characters"
                    % org.company_identification)
        if not f.batches:
            vio("NO_ENTRIES", "error", "The file has no batches or entries")
        seen_traces = {}
        debit_total = Decimal("0.00")
        for b in f.batches:
            if not b.entries:
                vio("EMPTY_BATCH", "error", "Batch %s has no entries" % b.batch_id)
            for e in b.entries:
                if e.transaction_code not in VALID_TRANSACTION_CODES:
                    vio("INVALID_TRANSACTION_CODE", "error",
                        "transaction_code %s is not a recognised NACHA code" % e.transaction_code,
                        e.entry_id)
                account = self.config.receiver_accounts.get(e.receiver_account_id)
                if account is None:
                    vio("UNKNOWN_RECEIVER_ACCOUNT", "error",
                        "receiver account %s does not exist" % e.receiver_account_id, e.entry_id)
                else:
                    if not _aba_valid(account.routing_number):
                        vio("ROUTING_NUMBER_CHECK_DIGIT", "error",
                            "Receiving DFI routing %s fails the ABA check digit (R28-class edit)"
                            % account.routing_number, e.entry_id, SOURCE_DISHONOR)
                    fam = _code_family(e.transaction_code)
                    if fam is not None and fam != account.account_type:
                        vio("SEC_TRANSACTION_CODE_MISMATCH", "error",
                            "transaction_code %s does not match account type %s"
                            % (e.transaction_code, account.account_type), e.entry_id)
                    if account.status != "active":
                        vio("BLOCKED_RECEIVER_ACCOUNT", "error",
                            "receiver account %s is %s and cannot be entered"
                            % (account.receiver_account_id, account.status), e.entry_id)
                    noc_hold = self._applied_noc_hold(account.receiver_account_id)
                    if noc_hold is not None and today <= _parse_date(noc_hold):
                        if (e.dfi_account_number != account.account_number_masked
                                or e.receiving_dfi_identification != account.routing_number[:8]):
                            vio("STALE_DATA_AFTER_NOC", "error",
                                "entry %s still carries pre-NOC DFI account/routing data" % e.entry_id,
                                e.entry_id, SOURCE_NOC)
                    if e.transaction_code in DEBIT_CODES and f.sec_code in CONSUMER_DEBIT_SEC:
                        auth = self._authorization_for(account.receiver_account_id, f.sec_code)
                        if auth is None:
                            vio("MISSING_CONSUMER_AUTHORIZATION", "error",
                                "%s debit for receiver account %s has no valid authorization"
                                % (f.sec_code, account.receiver_account_id), e.entry_id,
                                SOURCE_NACHA_UNAUTH)
                        else:
                            if auth.amount_ceiling is not None and _dec(e.amount) > _dec(auth.amount_ceiling):
                                vio("AUTHORIZATION_CEILING_EXCEEDED", "error",
                                    "entry amount %s exceeds the authorized ceiling %s"
                                    % (e.amount, auth.amount_ceiling), e.entry_id)
                            if auth.expires_at and _parse_date(auth.expires_at) < today:
                                vio("AUTHORIZATION_EXPIRED", "error",
                                    "authorization %s expired" % auth.authorization_id, e.entry_id)
                if not e.individual_name:
                    vio("INDIVIDUAL_NAME_MISSING", "error",
                        "entry %s has no individual name (R26-class edit)" % e.entry_id, e.entry_id)
                if f.sec_code == "CTX" and e.addenda_indicator != "1":
                    vio("CTX_ADDENDA_MISSING", "error",
                        "CTX entry %s requires an addenda record (R25-class edit)" % e.entry_id,
                        e.entry_id)
                if f.same_day and f.sec_code in SAME_DAY_INELIGIBLE_SEC:
                    vio("SAME_DAY_INELIGIBLE", "error",
                        "SEC code %s cannot be a Same Day Entry" % f.sec_code, e.entry_id,
                        SOURCE_NACHA_SDA)
                if f.same_day and _dec(e.amount) > limit:
                    vio("SAME_DAY_LIMIT_EXCEEDED", "error",
                        "Same Day entry %s amount %s exceeds the Same Day limit %s"
                        % (e.entry_id, e.amount, _money(limit)), e.entry_id, SOURCE_NACHA_SDA)
                if e.trace_number in seen_traces:
                    vio("DUPLICATE_TRACE_NUMBER", "error",
                        "trace_number %s is duplicated" % e.trace_number, e.entry_id)
                seen_traces[e.trace_number] = e.entry_id
                if e.transaction_code in DEBIT_CODES:
                    debit_total += _dec(e.amount)
            # service class vs entries
            dirs = set()
            for e in b.entries:
                if e.transaction_code in DEBIT_CODES:
                    dirs.add("debit")
                elif e.transaction_code in CREDIT_CODES:
                    dirs.add("credit")
            if b.service_class_code == "225" and "credit" in dirs:
                vio("SERVICE_CLASS_MISMATCH", "error",
                    "service class 225 is debits only but batch contains credits", b.batch_id)
            if b.service_class_code == "220" and "debit" in dirs:
                vio("SERVICE_CLASS_MISMATCH", "error",
                    "service class 220 is credits only but batch contains debits", b.batch_id)
        # effective entry date
        is_credit = f.service_class_code == "220"
        ok, msg, _e, _l = self._validate_eed(is_credit, f.same_day, f.effective_entry_date)
        if not ok:
            vio("EFFECTIVE_ENTRY_DATE_INVALID", "error", msg)
        # exposure
        if org is not None:
            live = self._recompute_exposure(f.originator_id)
            if self._live_file(f):
                projected = live
            else:
                projected = live + debit_total
            limit_amt = _dec(org.exposure_limit)
            if projected > limit_amt:
                vio("EXPOSURE_LIMIT_EXCEEDED", "error",
                    "Projected settlement-date debits %s exceed exposure_limit %s"
                    % (_money(projected), org.exposure_limit), None, SOURCE_EXPOSURE)
            elif limit_amt > 0 and projected > limit_amt * Decimal("0.9"):
                vio("EXPOSURE_NEAR_LIMIT", "warning",
                    "Projected settlement-date debits %s exceed 90%% of exposure_limit %s"
                    % (_money(projected), org.exposure_limit), None, SOURCE_EXPOSURE)
        self._recompute_control_totals(f)
        if not violations:
            if f.status == "draft":
                f.status = "validated"
            self._log("ach_file", f.file_id, "file.validated")
        elif f.status == "validated":
            f.status = "draft"
        return {
            "file_id": f.file_id, "status": f.status,
            "control_totals": {
                "batch_count": f.batch_count, "block_count": f.block_count,
                "entry_addenda_count": f.entry_addenda_count, "entry_hash": f.entry_hash,
                "total_debit_entry_dollar_amount": f.total_debit_entry_dollar_amount,
                "total_credit_entry_dollar_amount": f.total_credit_entry_dollar_amount,
            },
            "violations": violations, "warnings": warnings,
        }

    @tool
    def submit_file(self, file_id: Optional[str] = None,
                    window: Optional[str] = None,
                    confirm_total_debit: Optional[str] = None) -> dict:
        """Originate a validated file: assign the window and settle.

        Args:
            file_id: File to originate.
            window: next_day, sda_1030, sda_1445 or sda_1645; null keeps the derived window.
            confirm_total_debit: Caller's asserted total debit; must equal the control total.

        Returns:
            Dictionary of the originated file, or a refusal object.
        """
        f = self.config.ach_files.get(file_id)
        if f is None:
            return {"error": {"type": "invalid_request_error",
                              "code": "resource_missing",
                              "message": "No such file", "param": "file_id"}}
        if f.status != "validated":
            return {"success": False, "error": {
                "code": 422, "type": "FILE_NOT_VALIDATED",
                "message": "submit_file requires a validated file",
                "details": {"file_id": file_id, "status": f.status}}}
        org = self.config.originators.get(f.originator_id)
        if org is None:
            return {"success": False, "error": {
                "code": 422, "type": "UNKNOWN_ORIGINATOR",
                "message": "The file's originator does not exist",
                "details": {"file_id": file_id}}}
        if org.status != "active":
            return {"success": False, "error": {
                "code": 422, "type": "ORIGINATOR_NOT_ACTIVE",
                "message": "Originator status %s blocks origination" % org.status,
                "details": {"originator_id": org.originator_id, "status": org.status}}}
        requested_window = f.window or "next_day"
        if window is not None:
            if self._window(window) is None:
                return {"success": False, "error": {
                    "code": 422, "type": "UNKNOWN_WINDOW",
                    "message": "window must be next_day, sda_1030, sda_1445 or sda_1645",
                    "details": {"window": window}}}
            if f.same_day and window == "next_day":
                return {"success": False, "error": {
                    "code": 422, "type": "WINDOW_NOT_ACCEPTED",
                    "message": "A Same Day file cannot use the next_day window",
                    "details": {"file_id": file_id, "window": window}}}
            if not f.same_day and window != "next_day":
                return {"success": False, "error": {
                    "code": 422, "type": "WINDOW_NOT_ACCEPTED",
                    "message": "A non-Same Day file must use the next_day window",
                    "details": {"file_id": file_id, "window": window}}}
            requested_window = window
        if confirm_total_debit is not None:
            try:
                asserted = _money(confirm_total_debit)
            except Exception:
                return {"success": False, "error": {
                    "code": 422, "type": "INVALID_CONFIRM_TOTAL",
                    "message": "confirm_total_debit must be a decimal string",
                    "details": {"confirm_total_debit": confirm_total_debit}}}
            if asserted != f.total_debit_entry_dollar_amount:
                return {"success": False, "error": {
                    "code": 422, "type": "CONTROL_TOTAL_MISMATCH",
                    "message": "confirm_total_debit %s does not equal the file control total %s"
                               % (asserted, f.total_debit_entry_dollar_amount),
                    "details": {"file_id": file_id, "confirm_total_debit": asserted,
                                "total_debit_entry_dollar_amount": f.total_debit_entry_dollar_amount}}}
        # window cutoff
        w = self._window(requested_window)
        if w is not None and self._now_hhmm() >= w.submission_deadline_local:
            return {"success": False, "error": {
                "code": 422, "type": "WINDOW_CUTOFF_PASSED",
                "message": "The %s window cutoff %s has passed; next available window is %s"
                           % (w.window_id, w.submission_deadline_local,
                              self._next_available_window()),
                "details": {"file_id": file_id, "window": w.window_id,
                            "submission_deadline_local": w.submission_deadline_local,
                            "next_available_window": self._next_available_window()}}}
        # exposure
        debit_total = _dec(f.total_debit_entry_dollar_amount)
        live = self._recompute_exposure(f.originator_id)
        projected = live + debit_total
        if projected > _dec(org.exposure_limit):
            return {"success": False, "error": {
                "code": 422, "type": "EXPOSURE_LIMIT_EXCEEDED",
                "message": "Submission would put settlement-date debits at %s over exposure_limit %s"
                           % (_money(projected), org.exposure_limit),
                "details": {"originator_id": org.originator_id,
                            "projected_exposure": _money(projected),
                            "exposure_limit": org.exposure_limit,
                            "settlement_date": self._project_settlement(f).isoformat()}}}
        if window is not None:
            f.window = requested_window
            f.submission_deadline_at = self._cutoff_iso(requested_window)
        settlement = self._project_settlement(f)
        f.status = "submitted"
        f.submitted_at = self._now()
        f.status = "originated"
        f.originated_at = self._now()
        f.settlement_date = settlement.isoformat()
        for b in f.batches:
            for e in b.entries:
                e.status = "originated"
        receipt_id = "fedach_rcpt_%d" % int(self.config.counters.get("receipt", 77120934))
        self.config.counters["receipt"] = int(self.config.counters.get("receipt", 77120934)) + 1
        self._recompute_exposure(f.originator_id)
        self._log("ach_file", f.file_id, "file.submitted")
        self._log("ach_file", f.file_id, "file.originated")
        deadline = self._deadline(
            "origination_settlement", f.file_id,
            "Funds settle for the originated file", "settlement_date",
            f.settlement_date, f.settlement_date,
            "The originator's settlement account must cover the file",
            SOURCE_EXPOSURE, f.originator_id)
        return {
            "file_id": f.file_id, "status": f.status, "window": f.window,
            "submitted_at": f.submitted_at, "submission_deadline_at": f.submission_deadline_at,
            "effective_entry_date": f.effective_entry_date,
            "settlement_date": f.settlement_date, "file_id_modifier": f.file_id_modifier,
            "operator_receipt": {"accepted": True, "receipt_id": receipt_id,
                                 "accepted_at": self._now()},
            "control_totals": {
                "batch_count": f.batch_count, "entry_addenda_count": f.entry_addenda_count,
                "entry_hash": f.entry_hash,
                "total_debit_entry_dollar_amount": f.total_debit_entry_dollar_amount},
            "current_exposure": org.current_exposure, "exposure_limit": org.exposure_limit,
            "deadlines_created": [self._public_deadline(deadline)],
        }

    @tool
    def get_file(self, file_id: Optional[str] = None, include_entries: bool = False) -> dict:
        """Read a file's status, control totals, settlement and return summary.

        Args:
            file_id: File to read.
            include_entries: Whether to nest batches and entries.

        Returns:
            Dictionary of the file, or a refusal object when unknown.
        """
        f = self.config.ach_files.get(file_id)
        if f is None:
            return {"error": {"type": "invalid_request_error",
                              "code": "resource_missing",
                              "message": "No such file", "param": "file_id"}}
        self._recompute_return_summary(f)
        data = f.model_dump()
        data["file_control"] = {
            "batch_count": f.batch_count, "block_count": f.block_count,
            "entry_addenda_count": f.entry_addenda_count, "entry_hash": f.entry_hash,
            "total_debit_entry_dollar_amount": f.total_debit_entry_dollar_amount,
            "total_credit_entry_dollar_amount": f.total_credit_entry_dollar_amount,
        }
        data["settlement_date"] = f.settlement_date
        data["return_summary"] = f.return_summary.model_dump()
        if include_entries:
            batches = []
            for b in f.batches:
                batch = b.model_dump()
                bhash = 0
                for e in b.entries:
                    try:
                        bhash += int(e.receiving_dfi_identification or "0")
                    except ValueError:
                        pass
                bcred = Decimal("0.00")
                bdebit = Decimal("0.00")
                for e in b.entries:
                    if e.transaction_code in DEBIT_CODES:
                        bdebit += _dec(e.amount)
                    elif e.transaction_code in CREDIT_CODES:
                        bcred += _dec(e.amount)
                batch["batch_control"] = {
                    "entry_addenda_count": len(b.entries) + sum(
                        1 for e in b.entries if e.addenda_indicator == "1"),
                    "entry_hash": "%010d" % (bhash % 10 ** 10),
                    "total_debit_entry_dollar_amount": _money(bdebit),
                    "total_credit_entry_dollar_amount": _money(bcred),
                }
                batches.append(batch)
            data["batches"] = batches
        else:
            data["batches"] = []
        refs = [f.file_id]
        for b in f.batches:
            refs.append(b.batch_id)
            for e in b.entries:
                refs.append(e.entry_id)
        data["audit_trail"] = self._audit_trail(refs)
        return data

    @tool
    def list_files(self, originator_id: Optional[str] = None,
                   status: Optional[str] = None, sec_code: Optional[str] = None,
                   same_day: Optional[bool] = None,
                   effective_entry_date: Optional[str] = None,
                   settlement_date: Optional[str] = None,
                   limit: int = 25, offset: int = 0) -> dict:
        """List files, optionally filtered and paginated.

        Args:
            originator_id: Owning originator filter.
            status: File status filter.
            sec_code: SEC code filter.
            same_day: Filter to Same Day or non-Same Day files.
            effective_entry_date: Exact EED filter.
            settlement_date: Exact settlement date filter.
            limit: Page size.
            offset: Page offset.

        Returns:
            Dictionary of file summaries with total count and page info.
        """
        if limit is None or limit < 1 or limit > 100:
            return {"error": {"type": "invalid_request_error",
                              "code": "parameter_invalid",
                              "message": "Limit must be between 1 and 100", "param": "limit"}}
        if offset is None or offset < 0:
            return {"error": {"type": "invalid_request_error",
                              "code": "parameter_invalid",
                              "message": "Offset must be non-negative", "param": "offset"}}
        rows = []
        for fid in sorted(self.config.ach_files.keys()):
            f = self.config.ach_files[fid]
            if originator_id is not None and f.originator_id != originator_id:
                continue
            if status is not None and f.status != status:
                continue
            if sec_code is not None and f.sec_code != sec_code:
                continue
            if same_day is not None and bool(f.same_day) != bool(same_day):
                continue
            if effective_entry_date is not None and f.effective_entry_date != effective_entry_date:
                continue
            if settlement_date is not None and f.settlement_date != settlement_date:
                continue
            rows.append({
                "file_id": f.file_id, "originator_id": f.originator_id,
                "status": f.status, "sec_code": f.sec_code, "same_day": f.same_day,
                "effective_entry_date": f.effective_entry_date,
                "settlement_date": f.settlement_date,
                "total_debit_entry_dollar_amount": f.total_debit_entry_dollar_amount,
            })
        page = rows[offset:offset + limit]
        return {"files": page, "total_elements": len(rows),
                "page": {"limit": limit, "offset": offset}}

    @tool
    def cancel_file(self, file_id: Optional[str] = None,
                    reason: Optional[str] = None) -> dict:
        """Cancel a mis-built draft or validated file before submission.

        Args:
            file_id: File to cancel.
            reason: Free-text cancellation reason.

        Returns:
            Dictionary of the canceled file, or a refusal object.
        """
        f = self.config.ach_files.get(file_id)
        if f is None:
            return {"error": {"type": "invalid_request_error",
                              "code": "resource_missing",
                              "message": "No such file", "param": "file_id"}}
        if f.status not in ("draft", "validated"):
            return {"success": False, "error": {
                "code": 422, "type": "FILE_NOT_CANCELABLE",
                "message": "An originated file cannot be canceled; use originate_reversal",
                "details": {"file_id": file_id, "status": f.status}}}
        f.status = "canceled"
        f.canceled_at = self._now()
        f.cancellation_reason = reason
        for b in f.batches:
            for e in b.entries:
                e.status = "canceled"
        self._recompute_exposure(f.originator_id)
        org = self.config.originators.get(f.originator_id)
        self._log("ach_file", f.file_id, "file.canceled")
        return {"file_id": f.file_id, "status": f.status, "reason": reason,
                "current_exposure": org.current_exposure if org else "0.00",
                "canceled_at": f.canceled_at}

    @tool
    def originate_reversal(self, original_entry_id: Optional[str] = None,
                           reason_type: Optional[str] = None,
                           reason: Optional[str] = None,
                           same_day: bool = False) -> dict:
        """Create a reversing file/batch for an erroneous origination.

        Args:
            original_entry_id: The erroneous entry.
            reason_type: erroneous_entry, duplicate_entry, incorrect_amount, wrong_receiver or unauthorized_origination.
            reason: Free-text reason.
            same_day: Whether the reversal is originated Same Day.

        Returns:
            Dictionary of the reversal, or a refusal object.
        """
        f0, b0, e0 = self._find_entry(original_entry_id or "")
        if f0 is None:
            return {"error": {"type": "invalid_request_error",
                              "code": "resource_missing",
                              "message": "No such entry", "param": "original_entry_id"}}
        if reason_type not in REASON_TYPES:
            return {"success": False, "error": {
                "code": 422, "type": "INVALID_REASON_TYPE",
                "message": "reason_type must be one of %s" % ", ".join(REASON_TYPES),
                "details": {"reason_type": reason_type}}}
        if f0.settlement_date is None:
            return {"success": False, "error": {
                "code": 422, "type": "ORIGINAL_NOT_SETTLED",
                "message": "The original entry has not settled and cannot be reversed",
                "details": {"original_entry_id": original_entry_id, "file_id": f0.file_id}}}
        holidays = self._holidays()
        original_settlement = _parse_date(f0.settlement_date)
        window_deadline = _banking_days_after(original_settlement, 5, holidays)
        if self._today() > window_deadline:
            return {"success": False, "error": {
                "code": 422, "type": "REVERSAL_WINDOW_MISSED",
                "message": "A reversal must be transmitted within 5 banking days of the original settlement date",
                "details": {"original_settlement_date": f0.settlement_date,
                            "window_deadline_at": window_deadline.isoformat()}}}
        if e0.status == "returned" or e0.return_id:
            return {"success": False, "error": {
                "code": 422, "type": "ORIGINAL_ALREADY_RETURNED",
                "message": "The entry has already been returned and cannot be reversed",
                "details": {"original_entry_id": original_entry_id,
                            "return_id": e0.return_id}}}
        for v in self.config.reversal_entries.values():
            if v.trace_number == e0.trace_number:
                return {"success": False, "error": {
                    "code": 422, "type": "REVERSAL_ALREADY_EXISTS",
                    "message": "A reversal already exists for trace %s" % e0.trace_number,
                    "details": {"trace_number": e0.trace_number,
                                "reversal_id": v.reversal_id}}}
        org = self.config.originators[f0.originator_id]
        today = self._today()
        nbd = _next_banking_day(today, holidays)
        settle_target = nbd if nbd >= original_settlement else original_settlement
        modifier = self._allocate_modifier(org.originator_id, today.isoformat(), "R")
        file_id = self._unique_file_id(org.originator_id, today.isoformat(), modifier)
        rfile = AchFile(
            file_id=file_id, originator_id=org.originator_id, file_id_modifier=modifier,
            immediate_destination=" " + (e0.receiving_dfi_identification + e0.check_digit),
            immediate_origin=self.config.desk_profile.immediate_origin,
            file_creation_date=today.isoformat(), file_creation_time=self._now_hhmm().replace(":", ""),
            same_day=bool(same_day), effective_entry_date=settle_target.isoformat(),
            window="next_day", submission_deadline_at=self._cutoff_iso("next_day"),
            status="draft", sec_code=f0.sec_code, service_class_code=f0.service_class_code,
            company_entry_description="REVERSAL", company_descriptive_date=None,
            batches=[], created_at=self._now())
        seq = self._alloc_seq("entry")
        entry_id = "ent_%08d" % seq
        trace = "%s%07d" % (org.originating_dfi_identification, seq)
        batch_id = self._next_id("batch", "bat_", 8)
        rev_entry = AchEntry(
            entry_id=entry_id, batch_id=batch_id,
            receiver_account_id=e0.receiver_account_id,
            transaction_code=e0.transaction_code,
            receiving_dfi_identification=e0.receiving_dfi_identification,
            check_digit=e0.check_digit, dfi_account_number=e0.dfi_account_number,
            amount=e0.amount, identification_number=e0.identification_number,
            individual_name=e0.individual_name, addenda_indicator=e0.addenda_indicator,
            addenda_content=e0.addenda_content, trace_number=trace, status="draft",
            same_day=bool(same_day), created_at=self._now())
        rfile.batches.append(AchBatch(
            batch_id=batch_id, file_id=file_id, service_class_code=f0.service_class_code,
            company_name=org.name[:16], company_identification=org.company_identification,
            sec_code=f0.sec_code, company_entry_description="REVERSAL",
            company_descriptive_date=None, effective_entry_date=settle_target.isoformat(),
            batch_number=1, entries=[rev_entry]))
        self._recompute_control_totals(rfile)
        self.config.ach_files[file_id] = rfile
        rev_id = self._next_id("reversal", "rev_", 6)
        reversal = ReversalEntry(
            reversal_id=rev_id, original_entry_id=e0.entry_id, trace_number=e0.trace_number,
            file_id=file_id, amount=e0.amount, reason_type=reason_type,
            company_entry_description="REVERSAL", window_deadline_at=window_deadline.isoformat(),
            not_before_settlement_date=f0.settlement_date, status="created")
        self.config.reversal_entries[rev_id] = reversal
        self._log("reversal_entry", rev_id, "reversal.created")
        return {"reversal_id": rev_id, "original_entry_id": e0.entry_id,
                "trace_number": e0.trace_number, "file_id": file_id,
                "amount": e0.amount, "reason_type": reason_type, "reason": reason,
                "company_entry_description": "REVERSAL",
                "window_deadline_at": window_deadline.isoformat(),
                "not_before_settlement_date": f0.settlement_date, "status": "created"}

    # ------------------------- inbound exceptions -------------------------

    @tool
    def list_returns(self, originator_id: Optional[str] = None,
                     status: Optional[str] = None, return_code: Optional[str] = None,
                     rate_category: Optional[str] = None,
                     settlement_from: Optional[str] = None,
                     settlement_to: Optional[str] = None,
                     timely: Optional[bool] = None,
                     limit: int = 25, offset: int = 0) -> dict:
        """List inbound returns, optionally filtered and paginated.

        Args:
            originator_id: Originator filter.
            status: Return status filter.
            return_code: R-code filter.
            rate_category: unauthorized, administrative, overall or none filter.
            settlement_from: Return settlement date lower bound.
            settlement_to: Return settlement date upper bound.
            timely: Filter to timely or untimely returns.
            limit: Page size.
            offset: Page offset.

        Returns:
            Dictionary of return summaries with total count and page info.
        """
        if limit is None or limit < 1 or limit > 100:
            return {"error": {"type": "invalid_request_error",
                              "code": "parameter_invalid",
                              "message": "Limit must be between 1 and 100", "param": "limit"}}
        if offset is None or offset < 0:
            return {"error": {"type": "invalid_request_error",
                              "code": "parameter_invalid",
                              "message": "Offset must be non-negative", "param": "offset"}}
        if rate_category is not None and rate_category not in ("unauthorized",
                                                               "administrative",
                                                               "overall", "none"):
            return {"error": {"type": "invalid_request_error",
                              "code": "parameter_invalid",
                              "message": "Invalid rate_category",
                              "param": "rate_category"}}
        rows = []
        for rid in sorted(self.config.return_entries.keys()):
            r = self.config.return_entries[rid]
            oid = self._originator_of_entry(r.entry_id)
            if originator_id is not None and oid != originator_id:
                continue
            if status is not None and r.status != status:
                continue
            if return_code is not None and r.return_code != return_code:
                continue
            if rate_category is not None and r.rate_category != rate_category:
                continue
            if settlement_from is not None and r.return_settlement_date < settlement_from:
                continue
            if settlement_to is not None and r.return_settlement_date > settlement_to:
                continue
            if timely is not None and bool(r.timely) != bool(timely):
                continue
            rows.append({
                "return_id": r.return_id, "return_code": r.return_code,
                "rate_category": r.rate_category, "status": r.status,
                "timely": r.timely, "return_settlement_date": r.return_settlement_date,
                "amount": r.amount, "originator_id": oid,
            })
        page = rows[offset:offset + limit]
        return {"returns": page, "total_elements": len(rows),
                "page": {"limit": limit, "offset": offset}}

    @tool
    def get_return(self, return_id: Optional[str] = None,
                   include_addenda: bool = True) -> dict:
        """Read a return with its time frames, addenda and derived action plan.

        Args:
            return_id: Return to read.
            include_addenda: Whether to nest addenda_99 and status_history.

        Returns:
            Dictionary of the return, or a refusal object when unknown.
        """
        r = self.config.return_entries.get(return_id)
        if r is None:
            return {"error": {"type": "invalid_request_error",
                              "code": "resource_missing",
                              "message": "No such return", "param": "return_id"}}
        data = r.model_dump()
        data["object"] = "return"
        data["code"] = r.return_code
        data["status_history"] = [{"status": "received", "at": r.received_at}]
        if r.status != "received":
            data["status_history"].append({"status": r.status, "at": self._now()})
        if not include_addenda:
            data.pop("addenda_99", None)
            data.pop("status_history", None)
        return data

    @tool
    def process_inbound_return(self, return_id: Optional[str] = None,
                               action: Optional[str] = None,
                               note: Optional[str] = None) -> dict:
        """Process an inbound return and write its action plan.

        Args:
            return_id: Return to process.
            action: accept, dishonor or route_to_retry; null applies the code default.
            note: Free-text processing note.

        Returns:
            Dictionary of the processed return, or a refusal object.
        """
        r = self.config.return_entries.get(return_id)
        if r is None:
            return {"error": {"type": "invalid_request_error",
                              "code": "resource_missing",
                              "message": "No such return", "param": "return_id"}}
        if r.status != "received":
            return {"success": False, "error": {
                "code": 422, "type": "RETURN_ALREADY_PROCESSED",
                "message": "Return %s is already %s" % (return_id, r.status),
                "details": {"return_id": return_id, "status": r.status}}}
        if action is not None and action not in ("accept", "dishonor", "route_to_retry"):
            return {"success": False, "error": {
                "code": 422, "type": "INVALID_ACTION",
                "message": "action must be accept, dishonor or route_to_retry",
                "details": {"action": action}}}
        action = action or "accept"
        if not r.timely and action in ("accept", "route_to_retry"):
            return {"success": False, "error": {
                "code": 422, "type": "UNTIMELY_RETURN_MUST_BE_DISHONORED",
                "message": "Return %s settled after its deadline; accept is not available, dishonor with R68"
                           % return_id,
                "details": {"return_id": return_id,
                            "return_deadline_at": r.return_deadline_at,
                            "return_settlement_date": r.return_settlement_date}}}
        f, b, e = self._find_entry(r.entry_id)
        if f is None or e is None:
            return {"success": False, "error": {
                "code": 422, "type": "ORIGINAL_ENTRY_MISSING",
                "message": "The returned original entry no longer exists",
                "details": {"return_id": return_id, "entry_id": r.entry_id}}}
        holidays = self._holidays()
        today = self._today()
        dishonor_due = _banking_days_after(_parse_date(r.return_settlement_date), 5, holidays)
        plan = ReturnActionPlan(dishonorable=not r.timely)
        if plan.dishonorable:
            plan.dishonor_deadline_at = dishonor_due.isoformat()
        code = r.return_code
        status_after = None
        if code in ("R07", "R10"):
            plan.new_authorization_required = True
            plan.stop_initiation = True
            status_after = "requires_new_authorization"
        elif code == "R08":
            plan.new_authorization_required = True
            status_after = "requires_new_authorization"
        elif code == "R05":
            plan.stop_initiation = True
            status_after = "requires_new_authorization"
        elif code in ("R29", "R51"):
            plan.stop_initiation = True
            status_after = "blocked_by_odfi"
        elif code == "R02":
            status_after = "closed_by_rdfi"
        elif code in ("R03", "R04", "R13", "R28"):
            status_after = "needs_correction"
        if code in ("R01", "R09"):
            retry_count = 0
            for _f, _b, e2 in self._iter_entries():
                if e2.reinitiation.original_entry_id == r.entry_id:
                    retry_count += 1
            plan.retry_allowed = True
            plan.retry_count_remaining = max(0, 2 - retry_count)
            plan.retry_deadline_at = (_parse_date(r.original_settlement_date)
                                      + timedelta(days=180)).isoformat()
        elif code == "R11":
            plan.retry_allowed = True
            plan.retry_count_remaining = 1
            plan.corrective_resubmit_deadline_at = (_parse_date(r.original_settlement_date)
                                                    + timedelta(days=60)).isoformat()
        plan.receiver_account_status_after = status_after
        r.action_plan = plan
        r.status = "processed"
        r.note = note
        account = self.config.receiver_accounts.get(e.receiver_account_id) if e else None
        if account is not None:
            account.ach_return_code = code
            account.last_return_id = r.return_id
            if status_after is not None:
                account.status = status_after
            account.updated_at = self._now()
            if status_after == "requires_new_authorization":
                for a in self.config.receiver_authorizations.values():
                    if a.receiver_account_id == account.receiver_account_id and a.status == "valid":
                        a.status = "revoked"
                        a.revoked_at = today.isoformat()
        if e is not None:
            e.status = "returned"
            e.return_id = r.return_id
        if f is not None:
            f.status = "partially_returned"
            self._recompute_return_summary(f)
        rates = self._recompute_rates(f.originator_id)
        if rates.status == "inquiry_open":
            self._log("originator", f.originator_id, "rate.threshold_exceeded")
        self._recompute_exposure(f.originator_id)
        org = self.config.originators[f.originator_id]
        self._log("return_entry", r.return_id, "return.processed")
        return {
            "return_id": r.return_id, "status": r.status, "action": action,
            "receiver_account": {"receiver_account_id": account.receiver_account_id,
                                 "status": account.status,
                                 "ach_return_code": account.ach_return_code} if account else None,
            "return_rates": rates.model_dump(),
            "action_plan": plan.model_dump(),
            "current_exposure": org.current_exposure,
        }

    @tool
    def reinitiate_entry(self, return_id: Optional[str] = None,
                         effective_entry_date: Optional[str] = None,
                         company_entry_description: Optional[str] = None,
                         same_day: bool = False) -> dict:
        """Re-present a returned entry under the code-specific reinitiation position.

        Args:
            return_id: Return whose entry is re-presented.
            effective_entry_date: Banking-day Effective Entry Date for the retry file.
            company_entry_description: Must be RETRY PYMT for a reinitiation.
            same_day: Whether the retry is originated Same Day.

        Returns:
            Dictionary of the draft retry file and entry, or a refusal object.
        """
        r = self.config.return_entries.get(return_id)
        if r is None:
            return {"error": {"type": "invalid_request_error",
                              "code": "resource_missing",
                              "message": "No such return", "param": "return_id"}}
        f0, b0, e0 = self._find_entry(r.entry_id)
        if f0 is None or e0 is None:
            return {"success": False, "error": {
                "code": 422, "type": "ORIGINAL_ENTRY_MISSING",
                "message": "The returned original entry no longer exists",
                "details": {"return_id": return_id, "entry_id": r.entry_id}}}
        account = self.config.receiver_accounts.get(e0.receiver_account_id)
        code = r.return_code
        if code in ("R05", "R07", "R10", "R29", "R51"):
            return {"success": False, "error": {
                "code": 422, "type": "PROHIBITED_REINITIATION",
                "message": "Entries returned %s may not be re-presented; obtain a new receiver authorization before originating again."
                           % code,
                "source": SOURCE_NACHA_UNAUTH,
                "details": {"return_id": return_id, "return_code": code,
                            "trace_number": r.trace_number,
                            "receiver_account_id": e0.receiver_account_id,
                            "authorization_status": (self._latest_authorization(e0.receiver_account_id).status
                                                     if self._latest_authorization(e0.receiver_account_id) else None)}}}
        if code in ("R02", "R03", "R04"):
            return {"success": False, "error": {
                "code": 422, "type": "CORRECTED_ACCOUNT_REQUIRED",
                "message": "Entries returned %s require corrected or new account details before any further entry" % code,
                "details": {"return_id": return_id, "return_code": code}}}
        if account is not None and account.status in ("blocked_by_odfi",
                                                      "requires_new_authorization",
                                                      "closed_by_rdfi"):
            return {"success": False, "error": {
                "code": 422, "type": "RECEIVER_ACCOUNT_BLOCKED",
                "message": "receiver account %s is %s and cannot be reinitiated"
                           % (account.receiver_account_id, account.status),
                "details": {"return_id": return_id,
                            "receiver_account_id": account.receiver_account_id,
                            "status": account.status}}}
        today = self._today()
        holidays = self._holidays()
        original_settlement = _parse_date(r.original_settlement_date)
        retries = 0
        for _f, _b, e2 in self._iter_entries():
            if e2.reinitiation.original_entry_id == e0.entry_id:
                retries += 1
        if code in ("R01", "R09"):
            if retries >= 2:
                return {"success": False, "error": {
                    "code": 422, "type": "REINITIATION_LIMIT_EXCEEDED",
                    "message": "R01/R09 entries may be reinitiated at most twice",
                    "details": {"return_id": return_id, "return_code": code,
                                "retry_count": retries}}}
            if today > original_settlement + timedelta(days=180):
                return {"success": False, "error": {
                    "code": 422, "type": "RETRY_WINDOW_MISSED",
                    "message": "Reinitiation must occur within 180 days of the original settlement date",
                    "details": {"original_settlement_date": r.original_settlement_date}}}
        elif code == "R11":
            if retries >= 1:
                return {"success": False, "error": {
                    "code": 422, "type": "REINITIATION_LIMIT_EXCEEDED",
                    "message": "R11 permits a single corrective resubmission",
                    "details": {"return_id": return_id, "retry_count": retries}}}
            if today > original_settlement + timedelta(days=60):
                return {"success": False, "error": {
                    "code": 422, "type": "CORRECTIVE_RESUBMIT_WINDOW_MISSED",
                    "message": "R11 must be corrected and resubmitted within 60 days of the original settlement date",
                    "details": {"original_settlement_date": r.original_settlement_date}}}
        elif code == "R08":
            if account is not None:
                auth = self._authorization_for(account.receiver_account_id, f0.sec_code)
                if auth is None:
                    return {"success": False, "error": {
                        "code": 422, "type": "NEW_AUTHORIZATION_REQUIRED",
                        "message": "R08 requires a new valid receiver authorization",
                        "details": {"return_id": return_id,
                                    "receiver_account_id": account.receiver_account_id}}}
        if company_entry_description != "RETRY PYMT":
            return {"success": False, "error": {
                "code": 422, "type": "RETRY_LABEL_MISSING",
                "message": "A reinitiation must carry the RETRY PYMT company entry description",
                "details": {"return_id": return_id,
                            "company_entry_description": company_entry_description}}}
        is_credit = f0.service_class_code == "220"
        use_same_day = bool(same_day)
        ok, msg, earliest, latest = self._validate_eed(is_credit, use_same_day,
                                                       effective_entry_date or "")
        if not ok:
            return {"success": False, "error": {
                "code": 422, "type": "EFFECTIVE_ENTRY_DATE_INVALID", "message": msg,
                "details": {"effective_entry_date": effective_entry_date,
                            "earliest_allowed": earliest, "latest_allowed": latest}}}
        org = self.config.originators[f0.originator_id]
        modifier = self._allocate_modifier(org.originator_id, today.isoformat(), "B")
        file_id = self._unique_file_id(org.originator_id, today.isoformat(), modifier)
        rfile = AchFile(
            file_id=file_id, originator_id=org.originator_id, file_id_modifier=modifier,
            immediate_destination=" " + (e0.receiving_dfi_identification + e0.check_digit),
            immediate_origin=self.config.desk_profile.immediate_origin,
            file_creation_date=today.isoformat(),
            file_creation_time=self._now_hhmm().replace(":", ""),
            same_day=use_same_day, effective_entry_date=effective_entry_date,
            window="next_day" if not use_same_day else "sda_1645",
            submission_deadline_at=self._cutoff_iso("next_day" if not use_same_day else "sda_1645"),
            status="draft", sec_code=f0.sec_code, service_class_code=f0.service_class_code,
            company_entry_description="RETRY PYMT", company_descriptive_date=None,
            batches=[], created_at=self._now())
        seq = self._alloc_seq("entry")
        entry_id = "ent_%08d" % seq
        trace = "%s%07d" % (org.originating_dfi_identification, seq)
        batch_id = self._next_id("batch", "bat_", 8)
        new_entry = AchEntry(
            entry_id=entry_id, batch_id=batch_id,
            receiver_account_id=e0.receiver_account_id,
            transaction_code=e0.transaction_code,
            receiving_dfi_identification=e0.receiving_dfi_identification,
            check_digit=e0.check_digit, dfi_account_number=e0.dfi_account_number,
            amount=e0.amount, identification_number=e0.identification_number,
            individual_name=e0.individual_name, addenda_indicator=e0.addenda_indicator,
            addenda_content=e0.addenda_content, trace_number=trace, status="draft",
            same_day=use_same_day,
            reinitiation=Reinitiation(is_retry=True, retry_count=retries + 1,
                                      original_entry_id=e0.entry_id,
                                      original_settlement_date=r.original_settlement_date,
                                      retry_label="RETRY PYMT"),
            created_at=self._now())
        rfile.batches.append(AchBatch(
            batch_id=batch_id, file_id=file_id, service_class_code=f0.service_class_code,
            company_name=org.name[:16], company_identification=org.company_identification,
            sec_code=f0.sec_code, company_entry_description="RETRY PYMT",
            company_descriptive_date=None, effective_entry_date=effective_entry_date,
            batch_number=1, entries=[new_entry]))
        self._recompute_control_totals(rfile)
        self.config.ach_files[file_id] = rfile
        self._log("ach_file", file_id, "file.reinitiated")
        return {"file_id": file_id, "entry_id": entry_id, "trace_number": trace,
                "reinitiation": new_entry.reinitiation.model_dump(),
                "status": rfile.status}

    @tool
    def dishonor_return(self, return_id: Optional[str] = None,
                        dishonor_code: Optional[str] = None,
                        note: Optional[str] = None) -> dict:
        """Counter-move against an improper return within the 5-banking-day window.

        Args:
            return_id: Return being dishonored.
            dishonor_code: R61, R62, R67, R68, R69, R70, R71 or R72.
            note: Free-text note.

        Returns:
            Dictionary of the dishonored return, or a refusal object.
        """
        r = self.config.return_entries.get(return_id)
        if r is None:
            return {"error": {"type": "invalid_request_error",
                              "code": "resource_missing",
                              "message": "No such return", "param": "return_id"}}
        if r.dishonor_id is not None or r.status == "dishonored":
            return {"success": False, "error": {
                "code": 422, "type": "RETURN_ALREADY_DISHONORED",
                "message": "Return %s has already been dishonored" % return_id,
                "details": {"return_id": return_id, "dishonor_id": r.dishonor_id}}}
        if r.status not in ("received", "processed"):
            return {"success": False, "error": {
                "code": 422, "type": "RETURN_NOT_DISHONORABLE",
                "message": "Return %s is %s and cannot be dishonored" % (return_id, r.status),
                "details": {"return_id": return_id, "status": r.status}}}
        if dishonor_code not in DIS_HONOR_CODES:
            return {"success": False, "error": {
                "code": 422, "type": "INVALID_DISHONOR_CODE",
                "message": "dishonor_code must be one of %s" % ", ".join(DIS_HONOR_CODES),
                "details": {"dishonor_code": dishonor_code}}}
        holidays = self._holidays()
        deadline = _banking_days_after(_parse_date(r.return_settlement_date), 5, holidays)
        if self._today() > deadline:
            return {"success": False, "error": {
                "code": 422, "type": "DISHONOR_WINDOW_MISSED",
                "message": "The 5-banking-day dishonor window closed on %s" % deadline.isoformat(),
                "details": {"return_id": return_id,
                            "return_settlement_date": r.return_settlement_date,
                            "dishonor_deadline_at": deadline.isoformat()}}}
        if dishonor_code == "R68" and r.timely:
            return {"success": False, "error": {
                "code": 422, "type": "DISHONOR_CONDITION_UNMET",
                "message": "R68 (Untimely Return) may only be used against an untimely return",
                "details": {"return_id": return_id, "timely": r.timely}}}
        if dishonor_code == "R67":
            dup = any(other.return_id != r.return_id
                      and other.trace_number == r.trace_number
                      for other in self.config.return_entries.values())
            if not dup:
                return {"success": False, "error": {
                    "code": 422, "type": "DISHONOR_CONDITION_UNMET",
                    "message": "R67 (Duplicate Return) requires a duplicate return for the trace",
                    "details": {"return_id": return_id, "trace_number": r.trace_number}}}
        if dishonor_code == "R61":
            entry_rdfi = r.addenda_99.original_receiving_dfi
            _f, _b, e = self._find_entry(r.entry_id)
            if e is not None and entry_rdfi == e.receiving_dfi_identification:
                return {"success": False, "error": {
                    "code": 422, "type": "DISHONOR_CONDITION_UNMET",
                    "message": "R61 (Misrouted Return) requires a misrouted return",
                    "details": {"return_id": return_id,
                                "original_receiving_dfi": entry_rdfi}}}
        dishonor_id = self._next_id("dishonor", "dsh_", 6)
        d = DishonoredReturn(
            dishonor_id=dishonor_id, return_id=return_id, dishonor_code=dishonor_code,
            transmitted_at=self._now(), dishonor_deadline_at=deadline.isoformat(),
            settlement_date=None, status="transmitted", note=note)
        self.config.dishonored_returns[dishonor_id] = d
        r.status = "dishonored"
        r.dishonor_id = dishonor_id
        _f, _b, e = self._find_entry(r.entry_id)
        if e is not None:
            e.status = "originated"
        if _f is not None:
            _f.status = "originated"
        oid = self._originator_of_entry(r.entry_id)
        if oid:
            self._recompute_exposure(oid)
        self._log("dishonored_return", dishonor_id, "return.dishonored")
        return {
            "dishonor_id": dishonor_id, "return_id": return_id,
            "dishonor_code": dishonor_code, "reason": DISHONOR_REASONS.get(dishonor_code),
            "transmitted_at": d.transmitted_at,
            "dishonor_deadline_at": d.dishonor_deadline_at, "settlement_date": None,
            "status": "transmitted",
            "deadline": {"category": "dishonor_window", "due_at": d.dishonor_deadline_at,
                         "banking_days_remaining": _bd_between(self._today(), deadline, holidays),
                         "status": "due_soon",
                         "consequence": "The untimely return stands and the ODFI absorbs the loss"},
        }

    @tool
    def contest_dishonored_return(self, dishonor_id: Optional[str] = None,
                                  contest_code: Optional[str] = None,
                                  note: Optional[str] = None) -> dict:
        """Contest a dishonored return inside the 2-banking-day clock.

        Args:
            dishonor_id: Dishonor being contested.
            contest_code: R73, R74, R75, R76 or R77.
            note: Free-text note.

        Returns:
            Dictionary of the contested dishonor, or a refusal object.
        """
        d = self.config.dishonored_returns.get(dishonor_id)
        if d is None:
            return {"error": {"type": "invalid_request_error",
                              "code": "resource_missing",
                              "message": "No such dishonor", "param": "dishonor_id"}}
        if d.status == "contested" or d.contested_by_return_id is not None:
            return {"success": False, "error": {
                "code": 422, "type": "DISHONOR_ALREADY_CONTESTED",
                "message": "Dishonor %s has already been contested" % dishonor_id,
                "details": {"dishonor_id": dishonor_id,
                            "contested_by_return_id": d.contested_by_return_id}}}
        if contest_code not in CONTEST_CODES:
            return {"success": False, "error": {
                "code": 422, "type": "INVALID_CONTEST_CODE",
                "message": "contest_code must be one of %s" % ", ".join(CONTEST_CODES),
                "details": {"contest_code": contest_code}}}
        holidays = self._holidays()
        basis = d.settlement_date or d.transmitted_at[:10]
        deadline = _banking_days_after(_parse_date(basis), 2, holidays)
        if self._today() > deadline:
            return {"success": False, "error": {
                "code": 422, "type": "CONTEST_WINDOW_MISSED",
                "message": "A dishonored return must be contested within 2 banking days of its settlement date",
                "details": {"dishonor_id": dishonor_id, "settlement_date": basis,
                            "contest_deadline_at": deadline.isoformat()}}}
        ret_id = self._next_id("return", "ret_", 6)
        d.contested_by_return_id = ret_id
        d.contest_code = contest_code
        d.contested_at = self._now()
        d.status = "contested"
        d.note = note
        self._log("dishonored_return", dishonor_id, "dishonor.contested")
        return {"dishonor_id": dishonor_id, "return_id": d.return_id,
                "contest_code": contest_code, "status": "contested",
                "contested_at": d.contested_at, "contested_by_return_id": ret_id}

    # ------------------------- corrections -------------------------

    @tool
    def list_notifications_of_change(self, originator_id: Optional[str] = None,
                                     change_code: Optional[str] = None,
                                     status: Optional[str] = None,
                                     received_from: Optional[str] = None,
                                     received_to: Optional[str] = None,
                                     limit: int = 25, offset: int = 0) -> dict:
        """List Notifications of Change, optionally filtered and paginated.

        Args:
            originator_id: Originator filter.
            change_code: C01-C12 filter.
            status: received, applied, rejected or overdue filter.
            received_from: Received date lower bound.
            received_to: Received date upper bound.
            limit: Page size.
            offset: Page offset.

        Returns:
            Dictionary of NOC summaries with total count and page info.
        """
        if limit is None or limit < 1 or limit > 100:
            return {"error": {"type": "invalid_request_error",
                              "code": "parameter_invalid",
                              "message": "Limit must be between 1 and 100", "param": "limit"}}
        if offset is None or offset < 0:
            return {"error": {"type": "invalid_request_error",
                              "code": "parameter_invalid",
                              "message": "Offset must be non-negative", "param": "offset"}}
        if change_code is not None and change_code not in NOC_CODE_FIELDS:
            return {"error": {"type": "invalid_request_error",
                              "code": "parameter_invalid",
                              "message": "Invalid change_code", "param": "change_code"}}
        self._refresh_noc_status()
        rows = []
        for nid in sorted(self.config.notifications_of_change.keys()):
            n = self.config.notifications_of_change[nid]
            oid = None
            account = self.config.receiver_accounts.get(n.receiver_account_id)
            if account is not None:
                oid = account.originator_id
            if originator_id is not None and oid != originator_id:
                continue
            if change_code is not None and n.change_code != change_code:
                continue
            if status is not None and n.status != status:
                continue
            if received_from is not None and n.received_at < received_from:
                continue
            if received_to is not None and n.received_at > received_to:
                continue
            rows.append({"noc_id": n.noc_id, "trace_number": n.trace_number,
                         "change_code": n.change_code, "status": n.status,
                         "received_at": n.received_at,
                         "apply_deadline_at": n.apply_deadline_at,
                         "originator_id": oid})
        page = rows[offset:offset + limit]
        return {"notifications_of_change": page, "total_elements": len(rows),
                "page": {"limit": limit, "offset": offset}}

    @tool
    def apply_notification_of_change(self, noc_id: Optional[str] = None,
                                     corrected_data: Optional[Dict[str, str]] = None,
                                     create_new_account: bool = False) -> dict:
        """Apply a Notification of Change to the receiver or originator record.

        Args:
            noc_id: NOC to apply.
            corrected_data: Only the fields the change code authorizes; each optional.
            create_new_account: Whether to seed a new receiver account with the corrected data.

        Returns:
            Dictionary of the applied NOC, or a refusal object.
        """
        self._refresh_noc_status()
        n = self.config.notifications_of_change.get(noc_id)
        if n is None:
            return {"error": {"type": "invalid_request_error",
                              "code": "resource_missing",
                              "message": "No such Notification of Change",
                              "param": "noc_id"}}
        if n.status == "applied":
            return {"success": False, "error": {
                "code": 422, "type": "NOC_ALREADY_APPLIED",
                "message": "Notification of Change %s has already been applied" % noc_id,
                "details": {"noc_id": noc_id, "applied_at": n.applied_at}}}
        allowed = NOC_CODE_FIELDS.get(n.change_code)
        if allowed is None:
            return {"success": False, "error": {
                "code": 422, "type": "UNKNOWN_CHANGE_CODE",
                "message": "change_code %s is not a recognised C01-C12 code" % n.change_code,
                "details": {"noc_id": noc_id, "change_code": n.change_code}}}
        if corrected_data is not None and not isinstance(corrected_data, dict):
            return {"success": False, "error": {
                "code": 422, "type": "NOC_MALFORMED_CORRECTED_DATA",
                "message": "corrected_data must be an object",
                "details": {"noc_id": noc_id}}}
        supplied = {}
        for key, value in (corrected_data or {}).items():
            if value is None:
                continue
            if key not in allowed:
                return {"success": False, "error": {
                    "code": 422, "type": "NOC_FIELD_NOT_AUTHORIZED",
                    "message": "Change code %s does not authorize field %s"
                               % (n.change_code, key),
                    "details": {"noc_id": noc_id, "change_code": n.change_code,
                                "field": key, "authorized_fields": allowed}}}
            supplied[key] = value
        missing = [f for f in allowed if f not in supplied]
        if missing:
            return {"success": False, "error": {
                "code": 422, "type": "NOC_INCOMPLETE_CORRECTED_DATA",
                "message": "Change code %s requires %s" % (n.change_code, ", ".join(missing)),
                "details": {"noc_id": noc_id, "change_code": n.change_code,
                            "provided_fields": sorted(supplied.keys())}}}
        if "routing_number" in supplied and not _aba_valid(supplied["routing_number"]):
            return {"success": False, "error": {
                "code": 422, "type": "ROUTING_NUMBER_CHECK_DIGIT",
                "message": "corrected routing_number %s fails the ABA check digit"
                           % supplied["routing_number"],
                "details": {"noc_id": noc_id,
                            "routing_number": supplied["routing_number"]}}}
        if "transaction_code" in supplied and supplied["transaction_code"] not in VALID_TRANSACTION_CODES:
            return {"success": False, "error": {
                "code": 422, "type": "INVALID_TRANSACTION_CODE",
                "message": "corrected transaction_code %s is not recognised"
                           % supplied["transaction_code"],
                "details": {"noc_id": noc_id,
                            "transaction_code": supplied["transaction_code"]}}}
        account = self.config.receiver_accounts.get(n.receiver_account_id)
        originator = self.config.originators.get(account.originator_id) if account else None
        warnings = []
        if self._today() > _parse_date(n.apply_deadline_at):
            warnings.append({
                "code": "NOC_NOT_APPLIED_WITHIN_6_BANKING_DAYS",
                "severity": "warning",
                "message": "NOC %s applied after its %s deadline" % (noc_id, n.apply_deadline_at),
                "regulation_or_source": SOURCE_NOC, "entity_ref": noc_id})
        if account is not None:
            if "routing_number" in supplied:
                account.routing_number = supplied["routing_number"]
            if "dfi_account_number" in supplied:
                account.account_number_masked = _mask_account(supplied["dfi_account_number"])
            if "account_type" in supplied:
                account.account_type = supplied["account_type"]
            if "individual_id" in supplied:
                account.receiver_reference = supplied["individual_id"]
            account.updated_at = self._now()
        if originator is not None:
            if "company_name" in supplied:
                originator.name = supplied["company_name"][:16]
            if "company_identification" in supplied:
                originator.company_identification = supplied["company_identification"]
            originator.updated_at = self._now()
        hold_until = _banking_days_after(_parse_date(n.received_at), 2,
                                         self._holidays()).isoformat()
        n.corrected_data = CorrectedData(**supplied)
        n.status = "applied"
        n.applied_at = self._now()
        n.noc_hold_until = hold_until
        new_account_id = None
        if create_new_account and account is not None:
            new_id = "ra_%05d" % self._alloc_seq("receiver_account")
            new_account = ReceiverAccount(
                receiver_account_id=new_id, originator_id=account.originator_id,
                individual_name=account.individual_name,
                receiver_reference=account.receiver_reference,
                routing_number=supplied.get("routing_number", account.routing_number),
                account_number_masked=(
                    _mask_account(supplied["dfi_account_number"])
                    if "dfi_account_number" in supplied else account.account_number_masked),
                account_type=account.account_type, status="active",
                created_at=self._now(), updated_at=self._now())
            self.config.receiver_accounts[new_id] = new_account
            n.new_receiver_account_id = new_id
            new_account_id = new_id
        if account is not None:
            account.noc_hold_until = hold_until
        self._log("notification_of_change", noc_id, "noc.applied")
        return {"noc_id": noc_id, "trace_number": n.trace_number,
                "change_code": n.change_code,
                "corrected_data": n.corrected_data.model_dump(exclude_none=True),
                "received_at": n.received_at, "apply_deadline_at": n.apply_deadline_at,
                "status": n.status, "applied_at": n.applied_at,
                "receiver_account_id": n.receiver_account_id,
                "new_receiver_account_id": new_account_id,
                "noc_hold_until": hold_until, "warnings": warnings}

    @tool
    def request_return(self, entry_id: Optional[str] = None,
                       reason: Optional[str] = None, reason_code: str = "R06",
                       same_day: bool = False,
                       response_type: Optional[str] = None,
                       response_code: Optional[str] = None) -> dict:
        """Ask the RDFI to return an entry under R06 and record its response.

        Args:
            entry_id: Entry being requested back.
            reason: Desk's stated reason.
            reason_code: Fixed R06.
            same_day: Whether the request is sent Same Day.
            response_type: Optional RDFI response type (return or denial).
            response_code: Optional RDFI response return code.

        Returns:
            Dictionary of the return request, or a refusal object.
        """
        f, b, e = self._find_entry(entry_id or "")
        if f is None or e is None:
            return {"error": {"type": "invalid_request_error",
                              "code": "resource_missing",
                              "message": "No such entry", "param": "entry_id"}}
        if reason_code != "R06":
            return {"success": False, "error": {
                "code": 422, "type": "INVALID_REASON_CODE",
                "message": "reason_code is fixed at R06 (ODFI Requested Return)",
                "details": {"reason_code": reason_code}}}
        if e.status in ("draft", "canceled"):
            return {"success": False, "error": {
                "code": 422, "type": "ENTRY_NOT_REQUESTABLE",
                "message": "Entry %s is %s and cannot be requested back" % (entry_id, e.status),
                "details": {"entry_id": entry_id, "status": e.status}}}
        if e.status == "returned" or e.return_id is not None:
            return {"success": False, "error": {
                "code": 422, "type": "ENTRY_NOT_REQUESTABLE",
                "message": "Entry %s has already been returned and cannot be requested back" % entry_id,
                "details": {"entry_id": entry_id, "return_id": e.return_id}}}
        if f.settlement_date is None or _parse_date(f.settlement_date) > self._today():
            return {"success": False, "error": {
                "code": 422, "type": "ENTRY_NOT_REQUESTABLE",
                "message": "Entry %s has not settled and is outside the request window" % entry_id,
                "details": {"entry_id": entry_id, "settlement_date": f.settlement_date}}}
        for q in self.config.return_requests.values():
            if q.entry_id == entry_id and q.status == "pending":
                return {"success": False, "error": {
                    "code": 422, "type": "REQUEST_ALREADY_EXISTS",
                    "message": "A pending R06 request already exists for entry %s" % entry_id,
                    "details": {"entry_id": entry_id, "request_id": q.request_id}}}
        if response_type is not None and response_type not in ("return", "denial"):
            return {"success": False, "error": {
                "code": 422, "type": "INVALID_RESPONSE_TYPE",
                "message": "response_type must be return or denial",
                "details": {"response_type": response_type}}}
        deadline = _banking_days_after(self._today(), 10, self._holidays())
        req_id = self._next_id("request", "req_", 6)
        response = None
        status = "pending"
        if response_type is not None:
            response = RdfiResponse(response_code=response_code,
                                    responded_at=self._now(),
                                    response_type=response_type, note=None)
            status = "responded"
        req = ReturnRequest(
            request_id=req_id, entry_id=entry_id, trace_number=e.trace_number,
            reason_code="R06", reason=reason or "", requested_at=self._now(),
            response_deadline_at=deadline.isoformat(), response=response, status=status)
        self.config.return_requests[req_id] = req
        self._log("return_request", req_id, "request.created")
        return {"request_id": req_id, "entry_id": entry_id, "trace_number": e.trace_number,
                "reason_code": "R06", "reason": req.reason, "same_day": bool(same_day),
                "requested_at": req.requested_at,
                "response_deadline_at": req.response_deadline_at,
                "status": req.status,
                "response": response.model_dump() if response else None}

    # ------------------------- derived views -------------------------

    @tool
    def list_deadlines(self, scope: str = "desk", category: Optional[str] = None,
                       horizon_days: int = 30, include_overdue: bool = True) -> dict:
        """List the desk's dated obligation inventory.

        Args:
            scope: desk, or an originator_id, file_id or return_id.
            category: Deadline category filter.
            horizon_days: Forward window in days.
            include_overdue: Whether overdue deadlines are returned.

        Returns:
            Dictionary of deadlines, or a refusal object for an unknown scope.
        """
        if scope is None:
            scope = "desk"
        if scope != "desk" and scope not in self.config.originators \
                and scope not in self.config.ach_files \
                and scope not in self.config.return_entries:
            return {"error": {"type": "invalid_request_error",
                              "code": "resource_missing",
                              "message": "No such scope", "param": "scope"}}
        if category is not None and category not in DEADLINE_CATEGORIES:
            return {"error": {"type": "invalid_request_error",
                              "code": "parameter_invalid",
                              "message": "Unknown deadline category", "param": "category"}}
        today = self._today()
        all_deadlines = self._all_deadlines()
        out = []
        for d in all_deadlines:
            oid = d.get("_originator_id")
            if scope == "desk":
                pass
            elif scope in self.config.originators:
                if oid != scope and d["entity_ref"] != scope:
                    continue
            elif scope in self.config.ach_files:
                f = self.config.ach_files[scope]
                if d["entity_ref"] not in (scope, f.originator_id) and oid != f.originator_id:
                    continue
            elif scope in self.config.return_entries:
                r = self.config.return_entries[scope]
                if d["entity_ref"] not in (scope, r.entry_id, r.file_id) and oid != self._originator_of_entry(r.entry_id):
                    continue
            if category is not None and d["category"] != category:
                continue
            days_remaining = d["days_remaining"]
            if not include_overdue and days_remaining < 0:
                continue
            if days_remaining > horizon_days:
                continue
            out.append(self._public_deadline(d))
        out.sort(key=lambda x: (x["due_at"], x["deadline_id"]))
        return {"as_of": today.isoformat(), "scope": scope, "deadlines": out}

    @tool
    def check_compliance(self, originator_id: Optional[str] = None,
                         as_of: Optional[str] = None,
                         horizon_days: int = 30) -> dict:
        """Audit an originator's files, returns, NOCs and rate clocks.

        Args:
            originator_id: Originator to audit.
            as_of: Audit date; null uses the desk's today.
            horizon_days: Forward window in days.

        Returns:
            Dictionary of violations and warnings, or a refusal object.
        """
        if originator_id not in self.config.originators:
            return {"error": {"type": "invalid_request_error",
                              "code": "resource_missing",
                              "message": "No such originator", "param": "originator_id"}}
        org = self.config.originators[originator_id]
        self._refresh_noc_status()
        audit_date = _parse_date(as_of) if as_of else self._today()
        violations = []
        warnings = []

        def add(bucket, code, message, source, entity_ref, amount=None):
            bucket.append({"code": code, "message": message,
                           "regulation_or_source": source, "entity_ref": entity_ref,
                           "amount_affected": amount})

        rates = self._recompute_rates(originator_id)
        if rates.unauthorized_rate > rates.thresholds.unauthorized:
            add(violations, "UNAUTHORIZED_RETURN_RATE_EXCEEDED",
                "Unauthorized debit return rate %.2f%% exceeds the 0.5%% threshold over the %d-day window"
                % (rates.unauthorized_rate * 100, self.config.desk_profile.policy_windows.rate_window_days),
                SOURCE_NACHA_RISK, originator_id)
        if rates.administrative_rate > rates.thresholds.administrative:
            add(violations, "ADMINISTRATIVE_RETURN_RATE_EXCEEDED",
                "Administrative return rate %.2f%% exceeds the 3.0%% threshold"
                % (rates.administrative_rate * 100), SOURCE_NACHA_RISK, originator_id)
        if rates.overall_rate > rates.thresholds.overall:
            add(violations, "OVERALL_RETURN_RATE_EXCEEDED",
                "Overall return rate %.2f%% exceeds the 15.0%% threshold"
                % (rates.overall_rate * 100), SOURCE_NACHA_RISK, originator_id)
        if rates.inquiry_deadline_at:
            days = (_parse_date(rates.inquiry_deadline_at) - audit_date).days
            if 0 <= days <= horizon_days:
                add(warnings, "RETURN_RATE_INQUIRY_DEADLINE",
                    "Return-rate remediation deadline %s is %d days away"
                    % (rates.inquiry_deadline_at, days), SOURCE_NACHA_RISK, originator_id)

        exposure = self._recompute_exposure(originator_id)
        if exposure > _dec(org.exposure_limit):
            add(violations, "EXPOSURE_LIMIT_EXCEEDED",
                "Current exposure %s exceeds exposure_limit %s"
                % (org.current_exposure, org.exposure_limit), SOURCE_EXPOSURE, originator_id)

        for nid in sorted(self.config.notifications_of_change.keys()):
            n = self.config.notifications_of_change[nid]
            account = self.config.receiver_accounts.get(n.receiver_account_id)
            if account is None or account.originator_id != originator_id:
                continue
            if n.status in ("received", "overdue") and audit_date > _parse_date(n.apply_deadline_at):
                add(violations, "NOC_NOT_APPLIED_WITHIN_6_BANKING_DAYS",
                    "NOC %s was received %s and remains %s past its %s deadline"
                    % (nid, n.received_at, n.status, n.apply_deadline_at),
                    SOURCE_NOC, nid)

        for qid in sorted(self.config.return_requests.keys()):
            q = self.config.return_requests[qid]
            if self._originator_of_entry(q.entry_id) != originator_id:
                continue
            if q.status == "pending" and audit_date > _parse_date(q.response_deadline_at):
                add(violations, "REQUEST_RETURN_RESPONSE_OVERDUE",
                    "R06 request %s passed its %s response deadline" % (qid, q.response_deadline_at),
                    SOURCE_RETURNS, qid)

        for rid in sorted(self.config.return_entries.keys()):
            r = self.config.return_entries[rid]
            if self._originator_of_entry(r.entry_id) != originator_id:
                continue
            if not r.timely and r.status == "received":
                add(warnings, "UNTIMELY_RETURN_DISHONORABLE",
                    "Return %s settled %s after its %s deadline; a dishonor with R68 is available"
                    % (rid, r.return_settlement_date, r.return_deadline_at),
                    SOURCE_RETURNS, rid)
            if r.status in ("received", "processed"):
                ddl = _banking_days_after(_parse_date(r.return_settlement_date), 5, self._holidays())
                if audit_date > ddl and r.dishonor_id is None and (not r.timely):
                    add(warnings, "DISHONOR_WINDOW_MISSED",
                        "The dishonor window for return %s closed on %s" % (rid, ddl.isoformat()),
                        SOURCE_DISHONOR, rid)

        for did in sorted(self.config.dishonored_returns.keys()):
            d = self.config.dishonored_returns[did]
            r = self.config.return_entries.get(d.return_id)
            if r is None or self._originator_of_entry(r.entry_id) != originator_id:
                continue
            basis = d.settlement_date or d.transmitted_at[:10]
            ddl = _banking_days_after(_parse_date(basis), 2, self._holidays())
            if d.status == "transmitted" and audit_date > ddl:
                add(warnings, "CONTEST_WINDOW_MISSED",
                    "Dishonor %s was not contested by %s" % (did, ddl.isoformat()),
                    SOURCE_DISHONOR, did)

        for vid in sorted(self.config.reversal_entries.keys()):
            v = self.config.reversal_entries[vid]
            if self._originator_of_entry(v.original_entry_id) != originator_id:
                continue
            if v.status == "created" and audit_date > _parse_date(v.window_deadline_at):
                add(warnings, "REVERSAL_WINDOW_MISSED",
                    "Reversal %s passed its %s window" % (vid, v.window_deadline_at),
                    SOURCE_NACHA_REVERSAL, vid)

        seen_keys = {}
        for fid in sorted(self.config.ach_files.keys()):
            f = self.config.ach_files[fid]
            if f.originator_id != originator_id:
                continue
            key = (f.originator_id, f.file_creation_date, f.file_id_modifier)
            if key in seen_keys and f.status != "canceled":
                add(warnings, "DUPLICATE_FILE_EDIT",
                    "Files %s and %s share the same creation date and modifier"
                    % (seen_keys[key], fid), SOURCE_RETURNS, fid)
            seen_keys[key] = fid
            if f.status in ("draft", "validated"):
                for b in f.batches:
                    for e in b.entries:
                        if e.transaction_code in DEBIT_CODES and f.sec_code in CONSUMER_DEBIT_SEC:
                            if self._authorization_for(e.receiver_account_id, f.sec_code) is None:
                                add(violations, "MISSING_CONSUMER_AUTHORIZATION",
                                    "Entry %s has no valid %s authorization" % (e.entry_id, f.sec_code),
                                    SOURCE_NACHA_UNAUTH, e.entry_id)
                        if e.reinitiation.is_retry and b.company_entry_description != "RETRY PYMT":
                            add(violations, "RETRY_LABEL_MISSING",
                                "Retry entry %s is not labelled RETRY PYMT" % e.entry_id,
                                SOURCE_RETURNS, e.entry_id)
                is_credit = f.service_class_code == "220"
                ok, _m, _e, _l = self._validate_eed(is_credit, f.same_day, f.effective_entry_date)
                if not ok:
                    add(violations, "EFFECTIVE_ENTRY_DATE_INVALID",
                        "File %s has an invalid Effective Entry Date %s"
                        % (fid, f.effective_entry_date), SOURCE_NACHA_SDA, fid)
            if f.settlement_date and not _is_banking_day(_parse_date(f.settlement_date),
                                                        self._holidays()):
                add(violations, "HOLIDAY_SETTLEMENT_DATE",
                    "File %s would settle on a non-banking day %s" % (fid, f.settlement_date),
                    SOURCE_NACHA_SDA, fid)

        for rid in sorted(self.config.return_entries.keys()):
            r = self.config.return_entries[rid]
            _f, _b, e = self._find_entry(r.entry_id)
            if e is None:
                continue
            oid = self._originator_of_entry(r.entry_id)
            if oid != originator_id:
                continue
            if r.return_code in ("R05", "R07", "R10", "R29", "R51") and r.status == "processed":
                for _f2, _b2, e2 in self._iter_entries():
                    if e2.reinitiation.original_entry_id == e.entry_id:
                        add(violations, "PROHIBITED_REINITIATION",
                            "Entry %s was reinitiated after a %s return"
                            % (e.entry_id, r.return_code), SOURCE_NACHA_UNAUTH, e2.entry_id)
        return {"as_of": audit_date.isoformat(),
                "scope": {"originator_id": originator_id, "horizon_days": horizon_days},
                "violations": violations, "warnings": warnings}


TOOL_CLASS = AchOriginationExceptionDesk
