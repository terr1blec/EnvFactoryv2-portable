from datetime import date, datetime, timedelta
from typing import Dict, List, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Reference Data
# ---------------------------------------------------------------------------

REASONS_FOR_CONTROL = [
    {"code": "AT", "name": "Anti-terrorism", "statutory_basis": "EAR 742.15"},
    {"code": "NS", "name": "National security", "statutory_basis": "EAR 742.4"},
    {"code": "CB", "name": "Chemical & biological", "statutory_basis": "EAR 742.7"},
    {"code": "NP", "name": "Nuclear nonproliferation", "statutory_basis": "EAR 742.3"},
    {"code": "MT", "name": "Missile technology", "statutory_basis": "EAR 742.5"},
    {"code": "EI", "name": "Encryption items", "statutory_basis": "EAR 742.15"},
    {"code": "CC", "name": "Crime control", "statutory_basis": "EAR 742.7"},
    {"code": "RS", "name": "Regional stability", "statutory_basis": "EAR 742.6"},
    {"code": "SS", "name": "Short supply", "statutory_basis": "EAR 742.11"},
    {"code": "FC", "name": "Firearms/Convention", "statutory_basis": "EAR 742.11"},
    {"code": "UN", "name": "UN/other embargo", "statutory_basis": "EAR 742.8"},
]

LICENSE_EXCEPTIONS = [
    {"code": "GFT", "name": "Gift parcels / humanitarian donations", "statutory_basis": "EAR 740.12"},
    {"code": "LVS", "name": "Limited value", "statutory_basis": "EAR 740.3"},
    {"code": "TMP", "name": "Temporary exports", "statutory_basis": "EAR 740.9"},
    {"code": "ENC", "name": "Encryption commodities/software", "statutory_basis": "EAR 740.17"},
    {"code": "STA", "name": "Strategic trade authorization", "statutory_basis": "EAR 740.20"},
    {"code": "GBS", "name": "Group B countries", "statutory_basis": "EAR 740.4"},
    {"code": "TSU", "name": "Unrestricted technology/software", "statutory_basis": "EAR 740.13"},
    {"code": "APR", "name": "Additional permissive reexports", "statutory_basis": "EAR 740.7"},
    {"code": "BAG", "name": "Baggage", "statutory_basis": "EAR 740.14"},
    {"code": "RPL", "name": "Replacement parts", "statutory_basis": "EAR 740.6"},
]

ECCN_SEEDS = [
    {"eccn": "1C450", "category": 1, "product_group": "C",
     "description": "Toxic chemicals and toxic chemical precursors, including brominated organic intermediates, not controlled under 1C350.",
     "reasons_for_control": ["CB"],
     "license_exceptions_applicable": ["TMP"]},
    {"eccn": "1C350", "category": 1, "product_group": "C",
     "description": "Chemicals, other than those controlled by 1C450, usable as precursors for toxic chemical agents.",
     "reasons_for_control": ["CB", "AT"],
     "license_exceptions_applicable": ["TMP"]},
    {"eccn": "1C995", "category": 1, "product_group": "C",
     "description": "Mixtures and preparations containing controlled chemicals, not elsewhere specified.",
     "reasons_for_control": ["CB"],
     "license_exceptions_applicable": ["LVS", "TMP"]},
    {"eccn": "3A001", "category": 3, "product_group": "A",
     "description": "Electronic equipment and components not controlled under 3A002.",
     "reasons_for_control": ["AT", "NS", "MT", "NP"],
     "license_exceptions_applicable": ["GBS", "TSU", "CIV"]},
    {"eccn": "3A991", "category": 3, "product_group": "A",
     "description": "Electronic equipment NOT controlled by 3A001.",
     "reasons_for_control": ["AT"],
     "license_exceptions_applicable": ["LVS", "GBS"]},
    {"eccn": "3A611", "category": 3, "product_group": "A",
     "description": "Military electronic equipment (600 series).",
     "reasons_for_control": ["NS", "AT", "RS", "UN"],
     "license_exceptions_applicable": []},
    {"eccn": "4A003", "category": 4, "product_group": "A",
     "description": "Digital computers with a composite theoretical performance above specified level.",
     "reasons_for_control": ["AT", "NS", "CC"],
     "license_exceptions_applicable": ["GBS", "TSU"]},
    {"eccn": "4A994", "category": 4, "product_group": "A",
     "description": "Digital computers and related equipment NOT controlled by 4A003.",
     "reasons_for_control": ["AT"],
     "license_exceptions_applicable": ["LVS", "GBS"]},
    {"eccn": "5A002", "category": 5, "product_group": "A",
     "description": "Information security systems and components.",
     "reasons_for_control": ["NS", "EI", "AT"],
     "license_exceptions_applicable": ["ENC"]},
    {"eccn": "5A992", "category": 5, "product_group": "A",
     "description": "Information security equipment NOT controlled by 5A002.",
     "reasons_for_control": ["AT"],
     "license_exceptions_applicable": ["LVS", "GBS"]},
    {"eccn": "5D002", "category": 5, "product_group": "D",
     "description": "Information security software.",
     "reasons_for_control": ["NS", "EI", "AT"],
     "license_exceptions_applicable": ["ENC"]},
    {"eccn": "7A103", "category": 7, "product_group": "A",
     "description": "Navigation and avionics equipment (MT).",
     "reasons_for_control": ["MT", "AT"],
     "license_exceptions_applicable": []},
    {"eccn": "9A610", "category": 9, "product_group": "A",
     "description": "Military aircraft and related commodities (600 series).",
     "reasons_for_control": ["NS", "MT", "AT", "UN"],
     "license_exceptions_applicable": []},
]

SCHEDULE_B_SEEDS = [
    {"schedule_b_code": "8471.30.0100", "description": "Digital processing units (portable, <=10 kg)", "unit_of_measure": "NO"},
    {"schedule_b_code": "8471.41.0110", "description": "Digital processing units with a computer", "unit_of_measure": "NO"},
    {"schedule_b_code": "8471.49.0000", "description": "Digital processing units presented in the form of systems", "unit_of_measure": "NO"},
    {"schedule_b_code": "8517.62.0010", "description": "Machines for reception/conversion of voice/images", "unit_of_measure": "NO"},
    {"schedule_b_code": "8517.62.0090", "description": "Other machines for reception/conversion", "unit_of_measure": "NO"},
    {"schedule_b_code": "9001.90.0000", "description": "Lenses and optical elements", "unit_of_measure": "NO"},
    {"schedule_b_code": "8473.30.1180", "description": "Parts of automatic data processing machines", "unit_of_measure": "KG"},
    {"schedule_b_code": "9503.00.0090", "description": "Other toys (models, recreational)", "unit_of_measure": "NO"},
    {"schedule_b_code": "6309.00.0010", "description": "Worn clothing and articles", "unit_of_measure": "KG"},
    {"schedule_b_code": "8802.11.0000", "description": "Helicopters, unladen weight <= 2000 kg", "unit_of_measure": "NO"},
]

SCREENING_LISTS = [
    {"code": "DPL", "name": "Denied Persons List", "agency": "BIS"},
    {"code": "ENTITY", "name": "Entity List", "agency": "BIS"},
    {"code": "UNVERIFIED", "name": "Unverified List", "agency": "BIS"},
    {"code": "SDN", "name": "Specially Designated Nationals", "agency": "OFAC"},
    {"code": "NONPROLIF", "name": "Nonproliferation Sanctions", "agency": "State"},
    {"code": "DEBARRED", "name": "Debarred List", "agency": "DDTC"},
]

EEI_STATUS_CODES = [
    {"code": "draft", "name": "Draft filing not yet transmitted"},
    {"code": "submitted", "name": "Submitted to AES"},
    {"code": "accepted", "name": "Accepted; ITN issued"},
    {"code": "rejected", "name": "Rejected; requires correction"},
    {"code": "corrected", "name": "Corrected; new ITN issued"},
    {"code": "cancelled", "name": "Cancelled"},
]

EXPORT_INFORMATION_CODES = [
    {"code": "DU", "name": "Domestic export", "description": "Goods of US origin exported for consumption"},
    {"code": "FC", "name": "Foreign export", "description": "Foreign-origin goods exported from the US"},
    {"code": "MV", "name": "Moving vessel", "description": "Vessel/aircraft movement"},
    {"code": "XP", "name": "Deemed export", "description": "Deemed export/release of technology"},
    {"code": "ZZ", "name": "Other", "description": "Other export information"},
]

# Commerce Country Chart: reason code -> [countries for which column is checked]
COUNTRY_CHART = {
    "AT": ["CN", "IR", "KP", "SY", "CU"],
    "NS": ["CN", "IR", "KP", "SY", "CU"],
    "MT": ["CN", "IR", "KP", "SY", "CU"],
    "NP": ["CN", "IR", "KP", "SY", "CU"],
    "EI": ["CN", "IR", "KP", "SY", "CU"],
    "CC": ["CN", "IR", "KP", "SY", "CU"],
    "CB": ["CN", "IR", "KP", "SY", "CU"],
    "RS": ["CN", "IR", "KP", "SY", "CU"],
    "SS": ["CN", "IR", "KP", "SY", "CU"],
    "FC": ["IR", "KP", "SY", "CU"],
    "UN": ["IR", "KP", "SY", "CU"],
}

COUNTRIES = [
    {"code": "CA", "name": "Canada", "embargoed": False},
    {"code": "GB", "name": "United Kingdom", "embargoed": False},
    {"code": "DE", "name": "Germany", "embargoed": False},
    {"code": "FR", "name": "France", "embargoed": False},
    {"code": "SG", "name": "Singapore", "embargoed": False},
    {"code": "JP", "name": "Japan", "embargoed": False},
    {"code": "AU", "name": "Australia", "embargoed": False},
    {"code": "MX", "name": "Mexico", "embargoed": False},
    {"code": "KR", "name": "South Korea", "embargoed": False},
    {"code": "CN", "name": "China", "embargoed": False},
    {"code": "IR", "name": "Iran", "embargoed": True},
    {"code": "KP", "name": "North Korea", "embargoed": True},
    {"code": "SY", "name": "Syria", "embargoed": True},
    {"code": "CU", "name": "Cuba", "embargoed": True},
]

# LVS value ceilings by country (in USD) - sample
LVS_CEILINGS = {
    "CA": 700000, "GB": 700000, "DE": 700000, "FR": 700000, "SG": 700000,
    "JP": 700000, "AU": 700000, "MX": 700000, "KR": 700000,
}

# Reference table registry (deterministic insertion order)
REFERENCE_TABLES = {
    "reasons_for_control": REASONS_FOR_CONTROL,
    "license_exceptions": LICENSE_EXCEPTIONS,
    "eccn_seeds": ECCN_SEEDS,
    "schedule_b_seeds": SCHEDULE_B_SEEDS,
    "screening_lists": SCREENING_LISTS,
    "eei_status_codes": EEI_STATUS_CODES,
    "export_information_codes": EXPORT_INFORMATION_CODES,
    "countries": COUNTRIES,
}

# A few shipped screening hit entries used to make screen_party deterministic
SCREEN_HITS = {
    "SILICON TECH LTD": {"screen_list": "Entity List", "detail": "Entry No. 1835"},
    "IRAN COMMERCE GROUP": {"screen_list": "Denied Persons List", "detail": "DPL citation"},
    "NORDPRO CORP": {"screen_list": "Specially Designated Nationals", "detail": "SDN entry"},
}

# Map of screening_list name used in ref table for hit output
SCREEN_LIST_NAME_MAP = {
    "DPL": "Denied Persons List",
    "ENTITY": "Entity List",
    "UNVERIFIED": "Unverified List",
    "SDN": "Specially Designated Nationals",
    "NONPROLIF": "Nonproliferation Sanctions",
    "DEBARRED": "Debarred List",
}
LIST_BY_NAME = {
    "Denied Persons List": "DPL",
    "Entity List": "ENTITY",
    "Unverified List": "UNVERIFIED",
    "Specially Designated Nationals": "SDN",
    "Nonproliferation Sanctions": "NONPROLIF",
    "Debarred List": "DEBARRED",
}

# AES license code by license requirement
LICENSE_CODE_MAP = {
    "license": "C35",
    "license_exception": "E40",
    "no_license": "NO",
}

US_FEDERAL_HOLIDAYS_2025 = {
    date(2025, 1, 1), date(2025, 1, 20), date(2025, 2, 17), date(2025, 5, 26),
    date(2025, 7, 4), date(2025, 9, 1), date(2025, 10, 13), date(2025, 11, 11),
    date(2025, 11, 27), date(2025, 12, 25), date(2026, 1, 1), date(2026, 1, 19),
    date(2026, 2, 16), date(2026, 5, 25), date(2026, 7, 3), date(2026, 9, 7),
    date(2026, 10, 12), date(2026, 11, 11), date(2026, 11, 26), date(2026, 12, 25),
    date(2027, 1, 1), date(2027, 1, 18), date(2027, 2, 15), date(2027, 5, 31),
    date(2027, 7, 5), date(2027, 9, 6), date(2027, 10, 11), date(2027, 11, 11),
    date(2027, 11, 25), date(2027, 12, 24), date(2027, 12, 31),
}

ALL_FEDERAL_HOLIDAYS = US_FEDERAL_HOLIDAYS_2025


# ---------------------------------------------------------------------------
# Database Schema
# ---------------------------------------------------------------------------

class DeskProfile(BaseModel):
    """USPPI identity and AES filing configuration."""
    desk_id: str = Field(default="EXPDESK001", description="Exporter identity, fixed 'EXPDESK001'.")
    exporter_name: str = Field(default="ACME EXPORTS INC", description="Legal name of the USPPI / exporter of record.")
    ein_masked: str = Field(default="12-3456789", description="USPPI EIN masked to 9 digits as reported on the EEI.")
    aes_filer_code: str = Field(default="AES-DIRECT", description="Census-assigned filer identifier used on the EEI.")
    filing_method: str = Field(default="automated", description="automated or manual; drives which filing window applies")
    automated_filing_window_days: int = Field(default=4, ge=0, description="Constant 4; automated EEI window in calendar days after departure.")
    eei_value_threshold: int = Field(default=2500, ge=0, description="Constant 2500; EEI exemption threshold $2,500 or less per Schedule B.")
    today: str = Field(default="2025-05-14", description="Simulated current date all windows are derived against.")
    business_day_holidays: List[str] = Field(
        default=["New Year's Day", "Martin Luther King Jr. Day", "Memorial Day", "Independence Day",
                 "Labor Day", "Thanksgiving Day", "Christmas Day"],
        description="US federal holidays used for business-day computations.",
    )


class Product(BaseModel):
    """A commodity the exporter sells abroad; unites Schedule B and ECCN classification."""
    product_id: str = Field(default="", description="Internal product identity.")
    sku: str = Field(default="", description="Exporter's own part number.")
    description: str = Field(default="", description="Commercial description of the good.")
    schedule_b_code: str = Field(default="", description="Census Schedule B classification, 10-digit.")
    schedule_b_description: str = Field(default="", description="Text of the Schedule B line.")
    unit_of_measure: str = Field(default="NO", description="Quantity unit reported on the EEI (NO, KG, M, ...).")
    eccn: str = Field(default="EAR99", description="BIS classification: an ECCN on the CCL, or EAR99.")
    classification_status: str = Field(default="unclassified", description="unclassified, ear99, or eccn.")
    reasons_for_control: List[str] = Field(default=[], description="CCL reasons (AT, NS, ...) shown for an ECCN.")
    license_exceptions_applicable: List[str] = Field(default=[], description="§740 codes that may apply.")
    is_technology_or_software: bool = Field(default=False, description="Marks D-software / E-technology lines.")


class Party(BaseModel):
    """A consignee, end user, or intermediate consignee screened against the CSL."""
    party_id: str = Field(default="", description="Counterparty identity.")
    name: str = Field(default="", description="Legal name.")
    address_city_country: str = Field(default="", description="City and country of destination.")
    country: str = Field(default="", description="ISO2 destination country.")
    party_type: str = Field(default="end_user", description="consignee, end_user, or intermediate_consignee.")
    screen_status: str = Field(default="not_screened", description="not_screened, clear, or hit.")
    screen_list: Optional[str] = Field(default=None, description="Which list a hit matched.")
    screen_detail: Optional[str] = Field(default=None, description="Matching name / entry cited.")
    screen_date: Optional[str] = Field(default=None, description="When the screening ran.")
    active: bool = Field(default=True, description="Blocked parties are inactivated for new shipments.")


class ExportShipment(BaseModel):
    """One outbound transaction for which a license determination is made and EEI is (or is not) filed."""
    shipment_id: str = Field(default="", description="Transaction identity.")
    product_ids: List[str] = Field(default=[], description="Commodities on the shipment.")
    consignee_id: str = Field(default="", description="The consignee.")
    end_user_id: str = Field(default="", description="The end user; drives §744 checks.")
    destination_country: str = Field(default="", description="ISO2 country of ultimate destination.")
    commodity_value_usd: float = Field(default=0.0, ge=0, description="Total value; compared to the $2,500 threshold.")
    quantity: float = Field(default=0.0, ge=0, description="Quantity per Schedule B classification and unit.")
    departure_date: str = Field(default="", description="Actual date of departure; anchors the filing window.")
    departure_state: str = Field(default="", description="State of original export location.")
    port_of_export: str = Field(default="", description="US port from which the goods departed.")
    transport_mode: str = Field(default="air", description="vessel, air, rail, truck, or mail.")
    license_requirement: Optional[str] = Field(default=None, description="no_license, license_exception, or license.")
    license_exception_code: Optional[str] = Field(default=None, description="Applied §740 exception when one is used.")
    license_id: Optional[str] = Field(default=None, description="Validated license covering the shipment when required.")
    itn: Optional[str] = Field(default=None, description="ITN from an accepted EEI.")
    status: str = Field(default="draft", description="draft, ready, filed, or blocked.")


class EeiFiling(BaseModel):
    """The Electronically filed record sent to AES; the central state machine of the desk."""
    filing_id: str = Field(default="", description="The filing identity.")
    shipment_id: str = Field(default="", description="The transaction it reports.")
    itn: Optional[str] = Field(default=None, description="Internal Transaction Number (AES X...) issued on acceptance.")
    usppi: str = Field(default="", description="USPPI name reported on the filing.")
    schedule_b_code: str = Field(default="", description="Schedule B classification reported (10-digit).")
    commodity_value_usd: float = Field(default=0.0, ge=0, description="Value reported in dollars.")
    quantity: float = Field(default=0.0, ge=0, description="Quantity reported.")
    unit_of_measure: str = Field(default="NO", description="Unit of measure reported.")
    country_of_destination: str = Field(default="", description="ISO2 country of ultimate destination.")
    export_information_code: str = Field(default="DU", description="e.g. DU, FC, XP, ZZ.")
    license_code: Optional[str] = Field(default=None, description="AES license code for the shipment (C35, E40, ...).")
    license_exception_code: Optional[str] = Field(default=None, description="License exception code when applied.")
    license_number: Optional[str] = Field(default=None, description="Validated license number when used.")
    filing_method: str = Field(default="automated", description="automated or manual — governs the filing window.")
    departure_date: str = Field(default="", description="Anchors the filing deadline.")
    filing_deadline: str = Field(default="", description="Due date under §30.4 derived from departure_date and filing_method.")
    filed_at: Optional[str] = Field(default=None, description="When the filing was transmitted.")
    status: str = Field(default="draft", description="draft, submitted, accepted, rejected, corrected, cancelled.")
    response_code: Optional[str] = Field(default=None, description="AES response/status code.")
    response_message: Optional[str] = Field(default=None, description="AES acceptance or rejection narrative.")
    timely: bool = Field(default=False, description="Filed on/before filing_deadline.")


class ExportLicense(BaseModel):
    """A BIS individual validated export license (SNAP-R application model) covering shipments."""
    license_id: str = Field(default="", description="Application identity.")
    license_number: Optional[str] = Field(default=None, description="BIS-issued license number on approval.")
    application_type: str = Field(default="individual", description="single or individual — license scope (§750).")
    product_ids: List[str] = Field(default=[], description="Commodities authorized.")
    consignee_id: str = Field(default="", description="Authorized consignee.")
    end_user_id: str = Field(default="", description="Authorized end user.")
    destination_country: str = Field(default="", description="Authorized ultimate destination (ISO2).")
    value_usd: float = Field(default=0.0, ge=0, description="Licensed value authorization.")
    issue_date: Optional[str] = Field(default=None, description="Date of approval.")
    expiration_date: Optional[str] = Field(default=None, description="Validated licenses expire; shipments must clear before expiry.")
    conditions: Optional[str] = Field(default=None, description="License conditions/restrictions.")
    submitted_at: Optional[str] = Field(default=None, description="When the application was submitted to BIS.")
    status: str = Field(default="draft", description="draft, submitted, under_review, approved, denied, or returned_without_action.")


class AgencyDecision(BaseModel):
    """A BIS decision on a submitted application, issued by the agency (environment-owned)."""
    decision_id: str = Field(default="", description="Decision identity.")
    license_id: str = Field(default="", description="Application the agency decided.")
    outcome: str = Field(default="approved", description="approved, denied, or returned_without_action.")
    issued_at: Optional[str] = Field(default=None, description="Date the agency issued the decision.")


class ExportComplianceDeskState(BaseModel):
    """Top-level state model holding the entire export compliance desk state."""
    current_time: str = Field(default="2025-05-14T09:12:03Z", description="Current time as an ISO-8601 string")
    desk: DeskProfile = Field(default=DeskProfile(), description="The USPPI identity and AES filing configuration.")
    products: Dict[str, Product] = Field(default={}, description="Product records keyed by product_id.")
    parties: Dict[str, Party] = Field(default={}, description="Party records keyed by party_id.")
    shipments: Dict[str, ExportShipment] = Field(default={}, description="Export shipment records by shipment_id.")
    eeifilings: Dict[str, EeiFiling] = Field(default={}, description="EEI filing records by filing_id.")
    licenses: Dict[str, ExportLicense] = Field(default={}, description="Export license records by license_id.")
    agency_decisions: Dict[str, AgencyDecision] = Field(default={}, description="BIS decisions by decision_id; an approval needs one.")
    product_seq: int = Field(default=104, ge=0, description="Next product id sequence suffix.")
    party_seq: int = Field(default=105, ge=0, description="Next party id sequence suffix.")
    shipment_seq: int = Field(default=211, ge=0, description="Next shipment id sequence suffix.")
    filing_seq: int = Field(default=89, ge=0, description="Next filing id sequence suffix.")
    license_seq: int = Field(default=71, ge=0, description="Next license id sequence suffix.")
    deadline_seq: int = Field(default=32, ge=0, description="Next deadline id sequence suffix.")


DATABASE_SCHEMA = [
    DeskProfile, Product, Party, ExportShipment, EeiFiling, ExportLicense, AgencyDecision,
    ExportComplianceDeskState,
]


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariant checks for Seed/Advance authoring."""
    # Counter fields are runtime-owned; host maintains them. No domain invariant to add here.
    return None


AUTHORING_POLICY = {
    "seed": ["/desk", "/products", "/parties", "/shipments", "/eeifilings", "/licenses", "/agency_decisions"],
    "advance": ["/agency_decisions"],
    "protected": ["/desk/desk_id", "/desk/automated_filing_window_days", "/desk/eei_value_threshold"],
    "collections": {
        "/products": {"key": "product_id", "counter": "/product_seq"},
        "/parties": {"key": "party_id", "counter": "/party_seq"},
        "/shipments": {"key": "shipment_id", "counter": "/shipment_seq"},
        "/eeifilings": {"key": "filing_id", "counter": "/filing_seq"},
        "/licenses": {"key": "license_id", "counter": "/license_seq"},
        "/agency_decisions": {"key": "decision_id"},
    },
}


# ---------------------------------------------------------------------------
# Environment Class
# ---------------------------------------------------------------------------

class ExportComplianceDesk:
    """U.S. exporter-of-record's export control and AES EEI filing desk."""

    def __init__(self, config: dict):
        self.config = ExportComplianceDeskState(**config)
        # Build the model from the given config unchanged: current_time is the authoritative
        # clock and must never be overwritten on load (advance() keeps desk.today in sync).
        self._seed_fixture()

    # -- helpers ------------------------------------------------------------

    def _seed_fixture(self):
        """Plant reference products/parties/licenses/shipments if collections are empty so
        that the environment is usable out of the box."""
        today = self._today()

        if not self.config.products:
            seed_rows = [
                ("PRD-000101", "ACA-3000", "Signal processor", "8471.30.0100", "NO", "3A001",
                 "eccn", ["AT", "NS", "MT", "NP"], ["GBS", "TSU", "CIV"], False),
                ("PRD-000102", "ACA-8400", "All-purpose computer", "8471.41.0110", "NO", "4A994",
                 "eccn", ["AT"], ["LVS", "GBS"], False),
                ("PRD-000103", "ACA-1000", "Toys (models)", "9503.00.0090", "NO", "EAR99",
                 "ear99", [], [], False),
            ]
            for pid, sku, desc, sb, uom, eccn, status, reasons, lex, tech in seed_rows:
                self.config.products[pid] = Product(
                    product_id=pid, sku=sku, description=desc, schedule_b_code=sb,
                    schedule_b_description=next(
                        (s["description"] for s in SCHEDULE_B_SEEDS if s["schedule_b_code"] == sb), desc),
                    unit_of_measure=uom, eccn=eccn, classification_status=status,
                    reasons_for_control=reasons, license_exceptions_applicable=lex,
                    is_technology_or_software=tech,
                )

        if not self.config.parties:
            seed_parties = [
                ("PTY-000105", "NORDTECH GMBH", "Munich, DE", "DE", "end_user", "clear"),
                ("PTY-000040", "TECHNIK AG", "Berlin, DE", "DE", "consignee", "clear"),
                ("PTY-000088", "SILICON TECH LTD", "Beijing, CN", "CN", "end_user", "hit"),
                ("PTY-000042", "SILICON TECH LTD", "Beijing, CN", "CN", "end_user", "hit"),
            ]
            for pid, name, city_country, country, ptype, status in seed_parties:
                self.config.parties[pid] = Party(
                    party_id=pid, name=name, address_city_country=city_country, country=country,
                    party_type=ptype, screen_status=status,
                    screen_list="Entity List" if status == "hit" else None,
                    screen_detail="Entry No. 1835" if status == "hit" else None,
                    screen_date=today.isoformat() if status != "not_screened" else None,
                    active=(status != "hit"),
                )

        if not self.config.licenses:
            self.config.licenses["LIC-000071"] = ExportLicense(
                license_id="LIC-000071", license_number="LSN-2025-004411", application_type="individual",
                product_ids=["PRD-000101"], consignee_id="PTY-000040", end_user_id="PTY-000105",
                destination_country="DE", value_usd=250000.0, issue_date="2025-05-14",
                expiration_date="2027-05-14", status="approved",
            )

    def _today(self) -> date:
        # clock authority is current_time, not the display-only desk.today
        return _parse_date(self.config.current_time)

    def _now(self) -> str:
        return self.config.current_time

    def _next_id(self, seq_field: str):
        seq = getattr(self.config, seq_field) + 1
        setattr(self.config, seq_field, seq)
        return seq

    def _allocate_id(self, seq_field: str, prefix: str, collection: dict) -> str:
        while True:
            seq = getattr(self.config, seq_field) + 1
            setattr(self.config, seq_field, seq)
            candidate = f"{prefix}{seq:06d}"
            if candidate not in collection:
                return candidate

    def _next_product_id(self) -> str:
        return self._allocate_id("product_seq", "PRD", self.config.products)

    def _next_party_id(self) -> str:
        return self._allocate_id("party_seq", "PTY", self.config.parties)

    def _next_shipment_id(self) -> str:
        return self._allocate_id("shipment_seq", "SHP", self.config.shipments)

    def _next_filing_id(self) -> str:
        return self._allocate_id("filing_seq", "EEI", self.config.eeifilings)

    def _next_license_id(self) -> str:
        return self._allocate_id("license_seq", "LIC", self.config.licenses)

    def _next_deadline_id(self) -> str:
        return f"DLD-{self._next_id('deadline_seq'):06d}"

    def _itn(self) -> str:
        return f"AES X202505141122{self.config.filing_seq:05d}"

    def _get_product(self, product_id: str):
        return self.config.products.get(product_id)

    def _get_party(self, party_id: str):
        return self.config.parties.get(party_id)

    def _get_shipment(self, shipment_id: str):
        return self.config.shipments.get(shipment_id)

    def _get_filing(self, filing_id: str):
        return self.config.eeifilings.get(filing_id)

    def _get_license(self, license_id: str):
        return self.config.licenses.get(license_id)

    def _filing_deadline(self, departure_date: str, filing_method: str) -> str:
        dep = _parse_date(departure_date)
        method = filing_method or self.config.desk.filing_method
        if method == "manual":
            return _fifth_business_day_next_month(dep, ALL_FEDERAL_HOLIDAYS).isoformat()
        return (dep + timedelta(days=4)).isoformat()

    def _timely(self, filed_at: str, deadline: str) -> bool:
        return _parse_datetime(filed_at).date() <= _parse_date(deadline)

    def _eei_required(self, shipment) -> bool:
        # value per Schedule B > threshold OR license/license-exception required
        value_req = shipment.commodity_value_usd > self.config.desk.eei_value_threshold
        lic_req = shipment.license_requirement in ("license", "license_exception")
        return value_req or lic_req

    def _country_is_embargoed(self, country: str) -> bool:
        for c in COUNTRIES:
            if c["code"] == country:
                return c["embargoed"]
        return False

    def _validate_authorized_license_for_shipment(self, shipment, license_rec) -> Optional[dict]:
        """Returns None if valid, else an error dict."""
        today = self._today()
        if license_rec is None or license_rec.status != "approved" or not license_rec.license_number:
            return {"type": "license_block",
                    "message": "Shipper cannot proceed: required validated license is absent or expired.",
                    "license_id": license_rec.license_id if license_rec else None,
                    "shipment_id": shipment.shipment_id, "code": "EAR_BLOCK_LICENSE"}
        if license_rec.expiration_date and _parse_date(license_rec.expiration_date) < today:
            return {"type": "license_block",
                    "message": "Shipper cannot proceed: required validated license is absent or expired.",
                    "license_id": license_rec.license_id, "shipment_id": shipment.shipment_id,
                    "code": "EAR_BLOCK_LICENSE"}
        # scope checks
        authorized_product_ids = sorted(license_rec.product_ids)
        unauthorized_product_ids = sorted(
            pid for pid in shipment.product_ids if pid not in license_rec.product_ids)
        if unauthorized_product_ids:
            return {"type": "license_block",
                    "message": (f"License {license_rec.license_id} does not authorize all products on the shipment. "
                                f"Authorized product ids: {authorized_product_ids}. "
                                f"Unauthorized shipment product ids: {unauthorized_product_ids}."),
                    "license_id": license_rec.license_id, "shipment_id": shipment.shipment_id,
                    "authorized_product_ids": authorized_product_ids,
                    "unauthorized_product_ids": unauthorized_product_ids,
                    "code": "EAR_BLOCK_LICENSE"}
        if shipment.end_user_id != license_rec.end_user_id:
            return {"type": "license_block",
                    "message": f"License {license_rec.license_id} does not authorize the end user.",
                    "license_id": license_rec.license_id, "shipment_id": shipment.shipment_id,
                    "code": "EAR_BLOCK_LICENSE"}
        if shipment.destination_country != license_rec.destination_country:
            return {"type": "license_block",
                    "message": f"License {license_rec.license_id} does not authorize the destination.",
                    "license_id": license_rec.license_id, "shipment_id": shipment.shipment_id,
                    "code": "EAR_BLOCK_LICENSE"}
        if shipment.commodity_value_usd > license_rec.value_usd:
            return {"type": "license_block",
                    "message": f"Shipment value exceeds the authorized value of license {license_rec.license_id}.",
                    "license_id": license_rec.license_id, "shipment_id": shipment.shipment_id,
                    "code": "EAR_BLOCK_LICENSE"}
        return None

    def _denied_party_err(self, party, shipment) -> dict:
        return {
            "type": "denied_party_block",
            "message": f"Shipper cannot proceed: {party.party_type} matches the {party.screen_list or 'screening list'}.",
            "party_id": party.party_id, "screen_list": party.screen_list,
            "screen_detail": party.screen_detail, "statutory_basis": "15 CFR 744",
            "shipment_id": shipment.shipment_id, "code": "EAR_BLOCK_744",
        }

    def _check_parties_block(self, shipment) -> Optional[dict]:
        for pid in (shipment.consignee_id, shipment.end_user_id):
            party = self._get_party(pid)
            if party and (party.screen_status == "hit" or (party.screen_status == "not_screened" and not party.active)):
                return self._denied_party_err(party, shipment)
        return None

    def _validate_schedule_b_unit(self, schedule_b_code: str, unit_of_measure: str) -> bool:
        # AES rejects when unit_of_measure is inconsistent with Schedule B (KG vs NO)
        sb = next((s for s in SCHEDULE_B_SEEDS if s["schedule_b_code"] == schedule_b_code), None)
        if sb is None:
            return True  # unknown schedule b cannot be validated
        # Schedule B entries beginning with 8473/6309 measure in KG by default; NO units are inconsistent with them
        if schedule_b_code.startswith(("8473", "6309")) and unit_of_measure == "NO":
            return False
        return True

    def _product_classification_error(self, shipment) -> Optional[dict]:
        for pid in shipment.product_ids:
            prod = self._get_product(pid)
            if prod is None:
                return {"type": "product_not_found", "message": f"Product {pid} not found.", "code": "PRD_NOT_FOUND"}
            if prod.classification_status == "unclassified":
                return {"type": "unclassified_product",
                        "message": f"Product {pid} is unclassified; classify before determining license requirement.",
                        "code": "PRD_UNCLASSIFIED"}
        return None

    def _advance_hook(self):
        pass

    # -- Classification -----------------------------------------------------

    @tool
    def get_desk_profile(self) -> dict:
        """Returns the USPPI identity, filing_method, the $2,500 threshold, and today.

        Returns:
            The full DeskProfile record.
        """
        return self.config.desk.model_dump()

    @tool
    def get_reference_data(self, table: str, filter: Optional[str] = None) -> dict:
        """Returns a shipped code table from the reference data.

        Args:
            table: Name of the reference table.
            filter: Optional substring filter on entry keys/codes.

        Returns:
            Dictionary with the table name and matched entries.
        """
        if table not in REFERENCE_TABLES:
            valid = ", ".join(REFERENCE_TABLES.keys())
            return {"error": {"type": "invalid_table", "message": f"Unknown reference table '{table}'. Valid tables: {valid}.", "code": "REF_INVALID_TABLE"}}
        rows = REFERENCE_TABLES[table]
        if filter:
            filtered = []
            for row in rows:
                code = row.get("code") or row.get("eccn") or row.get("schedule_b_code")
                if code and filter.lower() in str(code).lower():
                    filtered.append(row)
                elif any(filter.lower() in str(v).lower() for v in row.values()):
                    filtered.append(row)
            rows = filtered
        return {"table": table, "entries": rows}

    @tool
    def search_ccl(self, query: Optional[str] = None, eccn_contains: Optional[str] = None,
                   limit: int = 20) -> dict:
        """Searches the Commerce Control List for candidate ECCNs.

        Args:
            query: Free-text search on the CCL description.
            eccn_contains: Substring filter on the ECCN code.
            limit: Maximum number of results returned.

        Returns:
            A paginated list of records carrying only the matching eccn id; call get_eccn with
            each eccn to resolve its description, category, and product_group.
        """
        if limit < 0:
            limit = 20
        matches = []
        for row in ECCN_SEEDS:
            if eccn_contains and eccn_contains.lower() not in row["eccn"].lower():
                continue
            if query and query.lower() not in row["description"].lower():
                continue
            matches.append({"eccn": row["eccn"]})
        page = matches[:limit]
        return {"data": page, "has_more": len(matches) > limit, "total_count": len(matches)}

    @tool
    def get_eccn(self, eccn: str) -> dict:
        """Returns one ECCN with its category/group, reasons-for-control, and notes.

        Args:
            eccn: The ECCN code to look up.

        Returns:
            The CCL entry, or EAR99 guidance if not on the CCL.
        """
        for row in ECCN_SEEDS:
            if row["eccn"] == eccn:
                return row
        return {
            "eccn": eccn,
            "classified_as": "EAR99",
            "message": "ECCN not found on the Commerce Control List; item is EAR99 unless subject to §744 end-user/embargo rules.",
            "code": "CCL_NOT_FOUND",
        }

    @tool
    def list_products(self, q: Optional[str] = None, classification_status: Optional[str] = None,
                      limit: int = 20) -> dict:
        """Lists matching product ids, filterable by query and classification_status.

        Args:
            q: Free-text filter on sku or description.
            classification_status: Filter by classification_status.
            limit: Maximum number of results returned.

        Returns:
            A paginated list of records carrying only product_id; call get_product with each
            product_id to resolve sku, description, schedule_b_code, eccn, and classification_status.
        """
        if limit < 0:
            limit = 20
        matches = []
        for pid in sorted(self.config.products.keys()):
            prod = self.config.products[pid]
            if classification_status and prod.classification_status != classification_status:
                continue
            if q and q.lower() not in prod.sku.lower() and q.lower() not in prod.description.lower():
                continue
            matches.append({"product_id": prod.product_id})
        page = matches[:limit]
        return {"object": "list", "data": page, "has_more": len(matches) > limit, "total_count": len(matches)}

    @tool
    def get_product(self, product_id: str) -> dict:
        """Returns one product record.

        Args:
            product_id: The product id.

        Returns:
            Full product fields.
        """
        prod = self._get_product(product_id)
        if prod is None:
            return {"error": {"type": "not_found", "message": f"Product {product_id} not found.", "code": "PRD_NOT_FOUND"}}
        return prod.model_dump()

    @tool
    def create_product(self, sku: str, description: str, schedule_b_code: str, unit_of_measure: str,
                       eccn: Optional[str] = "EAR99") -> dict:
        """Registers a commodity with a Schedule B code, unit of measure, and optional ECCN.

        Args:
            sku: Exporter's part number.
            description: Commercial description of the good.
            schedule_b_code: 10-digit Census Schedule B code.
            unit_of_measure: Quantity unit (NO, KG, M, ...).
            eccn: Optional ECCN; default EAR99.

        Returns:
            The created product record.
        """
        sb = next((s for s in SCHEDULE_B_SEEDS if s["schedule_b_code"] == schedule_b_code), None)
        if sb is None:
            return {"error": {"type": "invalid_schedule_b", "message": f"Schedule B code {schedule_b_code} is not a valid 10-digit code.", "code": "SCHEDULE_B_INVALID"}}
        eccn = eccn or "EAR99"
        if not (eccn == "EAR99" or any(r["eccn"] == eccn for r in ECCN_SEEDS)):
            return {"error": {"type": "invalid_eccn", "message": f"ECCN {eccn} is not on the Commerce Control List.", "code": "ECCN_INVALID"}}
        product_id = self._next_product_id()
        reasons = []
        lex = []
        if eccn != "EAR99":
            row = next(r for r in ECCN_SEEDS if r["eccn"] == eccn)
            reasons = list(row["reasons_for_control"])
            lex = list(row["license_exceptions_applicable"])
            classification_status = "unclassified"
        else:
            classification_status = "unclassified"
        self.config.products[product_id] = Product(
            product_id=product_id, sku=sku, description=description, schedule_b_code=schedule_b_code,
            schedule_b_description=sb["description"], unit_of_measure=unit_of_measure,
            eccn=eccn, classification_status=classification_status,
            reasons_for_control=reasons, license_exceptions_applicable=lex,
        )
        return self.config.products[product_id].model_dump()

    @tool
    def classify_product(self, product_id: str, eccn: str) -> dict:
        """Assigns a final ECCN or EAR99, populating reasons_for_control from the CCL seed.

        Args:
            product_id: Product id.
            eccn: Final ECCN code or EAR99.

        Returns:
            The updated product record.
        """
        prod = self._get_product(product_id)
        if prod is None:
            return {"error": {"type": "not_found", "message": f"Product {product_id} not found.", "code": "PRD_NOT_FOUND"}}
        if not (eccn == "EAR99" or any(r["eccn"] == eccn for r in ECCN_SEEDS)):
            return {"error": {"type": "invalid_eccn", "message": f"ECCN {eccn} is not on the Commerce Control List.", "code": "ECCN_INVALID"}}
        reasons = []
        lex = []
        classification_status = "ear99"
        if eccn != "EAR99":
            row = next(r for r in ECCN_SEEDS if r["eccn"] == eccn)
            reasons = list(row["reasons_for_control"])
            lex = list(row["license_exceptions_applicable"])
            classification_status = "eccn"
            embargo_reasons = {"UN"}
            dest_embargoed = self._country_is_embargoed(prod.country if hasattr(prod, "country") else "XX")
            # end-use flag check: technology/software with UN reason
            if prod.is_technology_or_software and (set(reasons) & embargo_reasons):
                return {"error": {"type": "end_use_flag",
                                  "message": f"Controlled ECCN {eccn} is flagged for deemed/re-export end-use review; classification requires additional information.",
                                  "code": "EAR_END_USE_FLAG"}}
        prod.eccn = eccn
        prod.reasons_for_control = reasons
        prod.license_exceptions_applicable = lex
        prod.classification_status = classification_status
        return prod.model_dump()

    # -- Screening ----------------------------------------------------------

    @tool
    def search_parties(self, name: Optional[str] = None, country: Optional[str] = None,
                       limit: int = 20) -> dict:
        """Finds party ids by consignee/end-user name or destination country.

        Args:
            name: Free-text filter on party name.
            country: ISO2 filter on destination country.
            limit: Maximum number of results returned.

        Returns:
            A paginated list of party ids with their screening status; call get_party for the
            full record of a listed party_id.
        """
        if limit < 0:
            limit = 20
        matches = []
        for pid in sorted(self.config.parties.keys()):
            party = self.config.parties[pid]
            if country and party.country != country:
                continue
            if name and name.lower() not in party.name.lower():
                continue
            matches.append({"party_id": party.party_id, "screen_status": party.screen_status})
        page = matches[:limit]
        return {"object": "list", "data": page, "has_more": len(matches) > limit, "total_count": len(matches)}

    @tool
    def get_party(self, party_id: str) -> dict:
        """Returns one full party record: identity, destination, type, and screening details.

        Args:
            party_id: The party id, as returned by search_parties or create_party.

        Returns:
            The full Party record (party_id, name, address_city_country, country, party_type,
            screen_status, screen_list, screen_detail, screen_date, active), or a not_found
            error for an unknown id.
        """
        party = self._get_party(party_id)
        if party is None:
            return {"error": {"type": "not_found", "message": f"Party {party_id} not found.", "code": "PTY_NOT_FOUND"}}
        return party.model_dump()

    @tool
    def create_party(self, name: str, city: str, country: str, party_type: str = "end_user") -> dict:
        """Registers a counterparty in not_screened state.

        Args:
            name: Legal name.
            city: City of destination.
            country: ISO2 destination country.
            party_type: consignee, end_user, or intermediate_consignee.

        Returns:
            The party record.
        """
        party_id = self._next_party_id()
        self.config.parties[party_id] = Party(
            party_id=party_id, name=name, address_city_country=f"{city}, {country}",
            country=country, party_type=party_type, screen_status="not_screened", active=True,
        )
        return self.config.parties[party_id].model_dump()

    @tool
    def screen_party(self, party_id: str) -> dict:
        """Runs the party against the Consolidated Screening List.

        Args:
            party_id: The party id.

        Returns:
            The party record with screen_status updated.
        """
        party = self._get_party(party_id)
        if party is None:
            return {"error": {"type": "not_found", "message": f"Party {party_id} not found.", "code": "PTY_NOT_FOUND"}}
        hit = SCREEN_HITS.get(party.name.upper())
        today = self._today().isoformat()
        if hit:
            party.screen_status = "hit"
            party.screen_list = hit["screen_list"]
            party.screen_detail = hit["detail"]
        else:
            party.screen_status = "clear"
            party.screen_list = None
            party.screen_detail = None
        party.screen_date = today
        return party.model_dump()

    @tool
    def adjudicate_screen_hit(self, party_id: str, decision: str, rationale: str) -> dict:
        """Resolves a screening hit as true_match (blocked) or false_positive (clear).

        Args:
            party_id: The party with screen_status=hit.
            decision: true_match or false_positive.
            rationale: Reason for the decision.

        Returns:
            The updated party record.
        """
        party = self._get_party(party_id)
        if party is None:
            return {"error": {"type": "not_found", "message": f"Party {party_id} not found.", "code": "PTY_NOT_FOUND"}}
        if party.screen_status != "hit":
            return {"error": {"type": "not_a_hit", "message": f"Party {party_id} is already clear; cannot adjudicate.", "code": "PTY_NOT_HIT"}}
        if decision == "true_match":
            party.screen_status = "hit"
            party.active = False
        elif decision == "false_positive":
            party.screen_status = "clear"
            party.screen_list = None
            party.screen_detail = None
            party.active = True
        else:
            return {"error": {"type": "invalid_decision", "message": f"decision must be true_match or false_positive.", "code": "PTY_INVALID_DECISION"}}
        result = party.model_dump()
        result["adjudication"] = decision
        return result

    # -- License determination & licensing ----------------------------------

    @tool
    def determine_license_requirement(self, shipment_id: str) -> dict:
        """Applies EAR §732/§738 to set the shipment's license_requirement.

        Args:
            shipment_id: The shipment id.

        Returns:
            The determination result (success) or a denied-party/embargo block.
        """
        shipment = self._get_shipment(shipment_id)
        if shipment is None:
            return {"error": {"type": "not_found", "message": f"Shipment {shipment_id} not found.", "code": "SHP_NOT_FOUND"}}
        class_err = self._product_classification_error(shipment)
        if class_err:
            return {"error": class_err}
        # §744 denied party / end user
        block = self._check_parties_block(shipment)
        if block:
            return {"error": block}
        # EAR99 to embargoed country -> blocked
        embargoed = self._country_is_embargoed(shipment.destination_country)
        for pid in shipment.product_ids:
            prod = self._get_product(pid)
            if prod and prod.eccn == "EAR99" and embargoed:
                return {"error": {"type": "embargo_block",
                                  "message": f"EAR99 shipment to embargoed destination {shipment.destination_country} is prohibited.",
                                  "shipment_id": shipment.shipment_id, "code": "EAR_BLOCK_EMBARGO"}}
        # Commerce Country Chart
        license_required = False
        rationale_parts = []
        for pid in shipment.product_ids:
            prod = self._get_product(pid)
            if prod is None or prod.eccn == "EAR99":
                continue
            for reason in prod.reasons_for_control:
                checked = COUNTRY_CHART.get(reason, [])
                if shipment.destination_country in checked:
                    license_required = True
                    rationale_parts.append(
                        f"ECCN {prod.eccn} has reason {reason}; destination {shipment.destination_country} checked on Commerce Country Chart.")
        shipment.license_requirement = "license" if license_required else "no_license"
        shipment.status = "ready"
        rationale = "; ".join(rationale_parts) if rationale_parts else "No ECCN reason checked for the destination country."
        return {
            "shipment_id": shipment.shipment_id, "license_requirement": shipment.license_requirement,
            "status": shipment.status, "rationale": rationale, "statutory_basis": "EAR 738",
        }

    @tool
    def apply_license_exception(self, shipment_id: str, exception_code: str, product_id: str,
                                value_usd: float) -> dict:
        """Records a §740 exception on a shipment.

        Args:
            shipment_id: Shipment id.
            exception_code: §740 exception code.
            product_id: Product being exported under the exception.
            value_usd: Value of the shipment using the exception.

        Returns:
            The updated shipment summary.
        """
        shipment = self._get_shipment(shipment_id)
        if shipment is None:
            return {"error": {"type": "not_found", "message": f"Shipment {shipment_id} not found.", "code": "SHP_NOT_FOUND"}}
        if product_id not in shipment.product_ids:
            return {"error": {"type": "product_not_on_shipment", "message": f"Product {product_id} not on shipment.", "code": "PRD_NOT_ON_SHIPMENT"}}
        prod = self._get_product(product_id)
        if prod is None:
            return {"error": {"type": "not_found", "message": f"Product {product_id} not found.", "code": "PRD_NOT_FOUND"}}
        if exception_code not in prod.license_exceptions_applicable:
            return {"error": {"type": "exception_not_applicable",
                              "message": f"License exception {exception_code} is not applicable to ECCN {prod.eccn}.",
                              "code": "EAR_EXCEPTION_INVALID"}}
        if exception_code == "LVS":
            ceiling = LVS_CEILINGS.get(shipment.destination_country, 0)
            if value_usd > ceiling:
                return {"error": {"type": "lvs_value_exceeded",
                                  "message": f"LVS value {value_usd} exceeds the ceiling {ceiling} for {shipment.destination_country}.",
                                  "code": "EAR_LVS_CEILING"}}
        shipment.license_requirement = "license_exception"
        shipment.license_exception_code = exception_code
        shipment.commodity_value_usd = value_usd
        if shipment.status == "draft":
            shipment.status = "ready"
        return {
            "shipment_id": shipment.shipment_id, "product_id": product_id,
            "license_requirement": shipment.license_requirement, "license_exception_code": exception_code,
            "value_usd": value_usd, "status": shipment.status,
        }

    @tool
    def create_export_license(self, product_ids: list, consignee_id: str, end_user_id: str,
                              destination_country: str, value_usd: float,
                              application_type: str = "individual") -> dict:
        """Opens a draft BIS license application.

        Args:
            product_ids: Commodities authorized by the application.
            consignee_id: Authorized consignee party_id.
            end_user_id: Authorized end user party_id.
            destination_country: ISO2 authorized ultimate destination.
            value_usd: Licensed value authorization.
            application_type: single or individual.

        Returns:
            The created license record.
        """
        if value_usd < 0:
            return {"error": {"type": "invalid_value",
                              "message": "value_usd must be >= 0.", "code": "LIC_INVALID_VALUE"}}
        for pid in product_ids:
            if self._get_product(pid) is None:
                return {"error": {"type": "not_found", "message": f"Product {pid} not found.", "code": "PRD_NOT_FOUND"}}
        for pid in (consignee_id, end_user_id):
            if self._get_party(pid) is None:
                return {"error": {"type": "not_found", "message": f"Party {pid} not found.", "code": "PTY_NOT_FOUND"}}
        license_id = self._next_license_id()
        self.config.licenses[license_id] = ExportLicense(
            license_id=license_id, application_type=application_type,
            product_ids=list(product_ids), consignee_id=consignee_id, end_user_id=end_user_id,
            destination_country=destination_country, value_usd=value_usd, status="draft",
        )
        return self.config.licenses[license_id].model_dump()

    @tool
    def submit_license_application(self, license_id: str, submitted_at: str) -> dict:
        """Submits the license application to BIS.

        Args:
            license_id: License application id.
            submitted_at: Submission timestamp.

        Returns:
            The submitted license summary.
        """
        lic = self._get_license(license_id)
        if lic is None:
            return {"error": {"type": "not_found", "message": f"License {license_id} not found.", "code": "LIC_NOT_FOUND"}}
        missing = []
        if not lic.product_ids:
            missing.append("product_ids")
        if not lic.consignee_id:
            missing.append("consignee_id")
        if not lic.end_user_id:
            missing.append("end_user_id")
        if not lic.destination_country:
            missing.append("destination_country")
        if missing:
            return {"error": {"type": "incomplete_application",
                              "message": "Cannot submit: application missing " + ", ".join(missing) + ".",
                              "code": "LIC_INCOMPLETE"}}
        if lic.status != "draft":
            return {"error": {"type": "already_submitted", "message": f"Application {license_id} is not in draft status.", "code": "LIC_NOT_DRAFT"}}
        try:
            _parse_datetime(submitted_at)
        except (TypeError, ValueError):
            return {"error": {"type": "invalid_datetime",
                              "message": f"submitted_at {submitted_at} is not a valid timestamp.",
                              "code": "LIC_INVALID_DATETIME"}}
        lic.status = "submitted"
        lic.submitted_at = submitted_at
        return {"license_id": lic.license_id, "status": lic.status, "submitted_at": submitted_at}

    @tool
    def record_license_decision(self, license_id: str, outcome: str, issued_at: str) -> dict:
        """Posts the inbound BIS decision on a submitted application.

        Args:
            license_id: License application id.
            outcome: approved, denied, or returned_without_action.
            issued_at: Decision date.

        Returns:
            The updated license record.
        """
        lic = self._get_license(license_id)
        if lic is None:
            return {"error": {"type": "not_found", "message": f"License {license_id} not found.", "code": "LIC_NOT_FOUND"}}
        if lic.status != "submitted":
            return {"error": {"type": "not_submitted", "message": f"Cannot record decision: application {license_id} is not in submitted status.", "code": "LIC_NOT_SUBMITTED"}}
        if outcome == "approved":
            # An approval is the agency's act: it must already be on record in the environment.
            if not any(d.license_id == license_id and d.outcome == "approved"
                       for d in self.config.agency_decisions.values()):
                return {"error": {"type": "no_agency_decision",
                                  "message": f"No BIS approval on record for application {license_id}; "
                                             "the agency has not issued one.",
                                  "code": "LIC_NO_AGENCY_DECISION"}}
            try:
                issue = _parse_date(issued_at)
            except (TypeError, ValueError):
                return {"error": {"type": "invalid_date",
                                  "message": f"issued_at {issued_at} is not a valid date.",
                                  "code": "LIC_INVALID_DATE"}}
            lic.status = "approved"
            # Derive a unique license number from the numeric portion of this license's own id
            # (e.g. LIC-000074 or LIC000076 -> 000074 / 000076) rather than from the shared
            # allocator counter, so concurrently-approved licenses never collide regardless of
            # dashed or non-dashed id format.
            digits = "".join(ch for ch in lic.license_id if ch.isdigit())
            suffix = int(digits) if digits else self.config.license_seq
            lic.license_number = f"LSN-{issue.year}-{suffix:06d}"
            lic.issue_date = issue.isoformat()
            lic.expiration_date = (issue + timedelta(days=730)).isoformat()
        elif outcome == "denied":
            lic.status = "denied"
        elif outcome == "returned_without_action":
            lic.status = "returned_without_action"
        else:
            return {"error": {"type": "invalid_outcome", "message": "outcome must be approved, denied, or returned_without_action.", "code": "LIC_INVALID_OUTCOME"}}
        return lic.model_dump()

    @tool
    def list_licenses(self, status: Optional[str] = None, destination_country: Optional[str] = None,
                      limit: int = 20) -> dict:
        """Lists the license inventory.

        Args:
            status: Filter by application status.
            destination_country: ISO2 filter on destination.
            limit: Maximum number of results returned.

        Returns:
            A paginated list of license records.
        """
        if limit < 0:
            limit = 20
        matches = []
        for lid in sorted(self.config.licenses.keys()):
            lic = self.config.licenses[lid]
            if status and lic.status != status:
                continue
            if destination_country and lic.destination_country != destination_country:
                continue
            matches.append({
                "license_id": lic.license_id, "license_number": lic.license_number, "status": lic.status,
                "destination_country": lic.destination_country, "expiration_date": lic.expiration_date,
                "value_usd": lic.value_usd,
            })
        page = matches[:limit]
        return {"object": "list", "data": page, "has_more": len(matches) > limit, "total_count": len(matches)}

    @tool
    def get_license(self, license_id: str) -> dict:
        """Returns one license record.

        Args:
            license_id: License id.

        Returns:
            Full license fields.
        """
        lic = self._get_license(license_id)
        if lic is None:
            return {"error": {"type": "not_found", "message": f"License {license_id} not found.", "code": "LIC_NOT_FOUND"}}
        return lic.model_dump()

    # -- Licensing workflow ------------------------------------------------

    @tool
    def assign_license_to_shipment(self, shipment_id: str, license_id: str) -> dict:
        """Binds an approved validated license to a shipment so it can be filed.

        Args:
            shipment_id: Shipment id.
            license_id: Approved license id to bind.

        Returns:
            The updated shipment summary, or a refusal.
        """
        shipment = self._get_shipment(shipment_id)
        if shipment is None:
            return {"error": {"type": "not_found", "message": f"Shipment {shipment_id} not found.", "code": "SHP_NOT_FOUND"}}
        lic = self._get_license(license_id)
        if lic is None:
            return {"error": {"type": "not_found", "message": f"License {license_id} not found.", "code": "LIC_NOT_FOUND"}}
        if lic.status != "approved" or not lic.license_number:
            return {"error": {"type": "license_not_approved",
                              "message": f"License {license_id} is not approved or has no number; cannot bind.",
                              "code": "EAR_BLOCK_LICENSE"}}
        err = self._validate_authorized_license_for_shipment(shipment, lic)
        if err:
            return {"error": err}
        shipment.license_id = license_id
        return {"shipment_id": shipment.shipment_id, "license_id": shipment.license_id,
                "license_requirement": shipment.license_requirement, "status": shipment.status}

    # -- EEI filing ---------------------------------------------------------

    @tool
    def create_export_shipment(self, product_ids: list, consignee_id: str, end_user_id: str,
                               destination_country: str, commodity_value_usd: float, quantity: float,
                               departure_date: str, departure_state: str, port_of_export: str,
                               transport_mode: str, license_id: Optional[str] = None) -> dict:
        """Opens the transaction tying products, parties, and destination.

        Args:
            product_ids: Commodities on the shipment.
            consignee_id: Consignee party_id.
            end_user_id: End user party_id.
            destination_country: ISO2 country of ultimate destination.
            commodity_value_usd: Total value.
            quantity: Quantity.
            departure_date: Actual date of departure.
            departure_state: State of original export location.
            port_of_export: US port code.
            transport_mode: vessel, air, rail, truck, or mail.
            license_id: Optional approved license to bind to the shipment.

        Returns:
            The created shipment record.
        """
        try:
            dep = _parse_date(departure_date)
        except ValueError:
            return {"error": {"type": "invalid_date", "message": f"Departure date {departure_date} is not a valid date.", "code": "SHP_INVALID_DATE"}}
        if dep < self._today():
            return {"error": {"type": "future_departure", "message": "Departure date cannot be before today.", "code": "SHP_DEPARTURE_FUTURE"}}
        for pid in product_ids:
            if self._get_product(pid) is None:
                return {"error": {"type": "not_found", "message": f"Product {pid} not found.", "code": "PRD_NOT_FOUND"}}
        for pid in (consignee_id, end_user_id):
            if self._get_party(pid) is None:
                return {"error": {"type": "not_found", "message": f"Party {pid} not found.", "code": "PTY_NOT_FOUND"}}
        if commodity_value_usd <= 0 or quantity <= 0:
            return {"error": {"type": "invalid_value", "message": "commodity_value_usd and quantity must be > 0.", "code": "SHP_INVALID_VALUE"}}
        allowed_modes = {"vessel", "air", "rail", "truck", "mail"}
        if transport_mode not in allowed_modes:
            return {"error": {"type": "invalid_transport_mode",
                              "message": f"transport_mode must be one of {sorted(allowed_modes)}.",
                              "code": "SHP_INVALID_MODE"}}
        if license_id:
            lic = self._get_license(license_id)
            if lic is None:
                return {"error": {"type": "not_found", "message": f"License {license_id} not found.", "code": "LIC_NOT_FOUND"}}
            if lic.status != "approved" or not lic.license_number:
                return {"error": {"type": "license_not_approved",
                                  "message": f"License {license_id} is not approved and cannot be bound.",
                                  "code": "EAR_BLOCK_LICENSE"}}
        shipment_id = self._next_shipment_id()
        self.config.shipments[shipment_id] = ExportShipment(
            shipment_id=shipment_id, product_ids=list(product_ids), consignee_id=consignee_id,
            end_user_id=end_user_id, destination_country=destination_country,
            commodity_value_usd=commodity_value_usd, quantity=quantity, departure_date=departure_date,
            departure_state=departure_state, port_of_export=port_of_export, transport_mode=transport_mode,
            license_id=license_id, status="draft",
        )
        return self.config.shipments[shipment_id].model_dump()

    @tool
    def get_shipment(self, shipment_id: str) -> dict:
        """Returns one shipment record.

        Args:
            shipment_id: Shipment id.

        Returns:
            Full shipment fields.
        """
        shipment = self._get_shipment(shipment_id)
        if shipment is None:
            return {"error": {"type": "not_found", "message": f"Shipment {shipment_id} not found.", "code": "SHP_NOT_FOUND"}}
        return shipment.model_dump()

    @tool
    def list_shipments(self, status: Optional[str] = None, consignee_id: Optional[str] = None,
                       destination_country: Optional[str] = None, limit: int = 20) -> dict:
        """Lists shipment ids in the work queue, filterable by status, consignee, and destination.

        Args:
            status: Filter by shipment status (draft, ready, filed, blocked).
            consignee_id: Filter by consignee party_id.
            destination_country: ISO2 filter on destination country.
            limit: Maximum number of results returned.

        Returns:
            A paginated list of records carrying only shipment_id; call get_shipment with each
            shipment_id to resolve product_ids, consignee_id, end_user_id, destination_country,
            commodity_value_usd, quantity, departure_date, departure_state, port_of_export,
            transport_mode, license_requirement, license_exception_code, license_id, itn, and status.
        """
        if limit < 0:
            limit = 20
        matches = []
        for sid in sorted(self.config.shipments.keys()):
            ship = self.config.shipments[sid]
            if status and ship.status != status:
                continue
            if consignee_id and ship.consignee_id != consignee_id:
                continue
            if destination_country and ship.destination_country != destination_country:
                continue
            matches.append({"shipment_id": ship.shipment_id})
        page = matches[:limit]
        return {"object": "list", "data": page,
                "has_more": len(matches) > limit, "total_count": len(matches)}

    @tool
    def compute_eei_requirement(self, shipment_id: str) -> dict:
        """Returns whether EEI must be filed and which filing window applies.

        Args:
            shipment_id: Shipment id.

        Returns:
            The EEI applicability determination.
        """
        shipment = self._get_shipment(shipment_id)
        if shipment is None:
            return {"error": {"type": "not_found", "message": f"Shipment {shipment_id} not found.", "code": "SHP_NOT_FOUND"}}
        eei_required = self._eei_required(shipment)
        filing_method = self.config.desk.filing_method
        deadline = self._filing_deadline(shipment.departure_date, filing_method)
        reasons = []
        if shipment.commodity_value_usd > self.config.desk.eei_value_threshold:
            reasons.append("Value per Schedule B exceeds $2,500")
        if shipment.license_requirement in ("license", "license_exception"):
            reasons.append("License/license-exception required")
        reason = " and ".join(reasons) if reasons else "Value per Schedule B at or below $2,500 with no license."
        return {
            "shipment_id": shipment.shipment_id, "eei_required": eei_required, "reason": reason,
            "filing_method": filing_method, "filing_deadline": deadline,
            "statutory_basis": "15 CFR 30.2(c), 30.4(b)(1) if automated; 30.4(b)(2) if manual",
        }

    @tool
    def file_eei(self, shipment_id: str, filing_method: Optional[str] = None,
                 submit_immediately: bool = True) -> dict:
        """Transmits the EEI to AES, or performs a validation dry-run.

        Args:
            shipment_id: Shipment id.
            filing_method: automated or manual.
            submit_immediately: When False, validation dry-run only.

        Returns:
            The accepted/rejected filing, or a block/refusal.
        """
        shipment = self._get_shipment(shipment_id)
        if shipment is None:
            return {"error": {"type": "not_found", "message": f"Shipment {shipment_id} not found.", "code": "SHP_NOT_FOUND"}}
        method = filing_method or self.config.desk.filing_method

        # --- validation ---
        block = self._check_parties_block(shipment)
        if block:
            return {"error": block}

        if shipment.status == "blocked":
            return {"error": {"type": "shipment_blocked", "message": "Shipment is blocked; cannot file EEI.", "shipment_id": shipment_id, "code": "SHP_BLOCKED"}}
        if shipment.status == "filed":
            return {"error": {"type": "already_filed", "message": f"Shipment {shipment_id} already has an accepted EEI.", "code": "SHP_ALREADY_FILED"}}
        if shipment.status != "ready":
            return {"error": {"type": "invalid_state", "message": f"Shipment is {shipment.status}; must be ready to file.", "code": "SHP_NOT_READY"}}

        class_err = self._product_classification_error(shipment)
        if class_err:
            return {"error": class_err}

        # EEI applicability: do not create filing if no EEI required
        eei_required = self._eei_required(shipment)
        if not eei_required:
            # G3/G6: a valid no-filing determination closes the cycle at filed with no filing created.
            shipment.status = "filed"
            return {
                "shipment_id": shipment.shipment_id, "eei_required": False, "status": shipment.status,
                "message": "EEI not required: value per Schedule B is at or below $2,500 and no license is required. Shipment closes without filing.",
            }

        # license validation if required
        license_rec = None
        if shipment.license_requirement == "license":
            if shipment.license_id:
                license_rec = self._get_license(shipment.license_id)
            lic_err = self._validate_authorized_license_for_shipment(shipment, license_rec)
            if lic_err:
                return {"error": lic_err}

        prod = self._get_product(shipment.product_ids[0]) if shipment.product_ids else None
        unit_ok = self._validate_schedule_b_unit(prod.schedule_b_code if prod else "", prod.unit_of_measure if prod else "NO")
        if not unit_ok:
            # data error -> rejection rather than hard block
            if not submit_immediately:
                return {"error": {"type": "aes_validation", "response_code": "AES-ERR-0152",
                                  "message": "Quantity/unit of measure inconsistent with Schedule B. Refile after correction.",
                                  "shipment_id": shipment_id, "code": "AES_REJECT"}}
            filing_id = self._next_filing_id()
            deadline = self._filing_deadline(shipment.departure_date, method)
            filed_at = self._now()
            self.config.eeifilings[filing_id] = EeiFiling(
                filing_id=filing_id, shipment_id=shipment_id, usppi=self.config.desk.exporter_name,
                schedule_b_code=prod.schedule_b_code if prod else "", commodity_value_usd=shipment.commodity_value_usd,
                quantity=shipment.quantity, unit_of_measure=prod.unit_of_measure if prod else "NO",
                country_of_destination=shipment.destination_country, export_information_code="DU",
                license_code=self._license_code_for(shipment), license_exception_code=shipment.license_exception_code,
                license_number=self._license_number_for(shipment, license_rec), filing_method=method,
                departure_date=shipment.departure_date, filing_deadline=deadline, filed_at=filed_at,
                status="rejected", response_code="AES-ERR-0152",
                response_message="Quantity/unit of measure inconsistent with Schedule B. Refile after correction.",
                timely=self._timely(filed_at, deadline),
            )
            return self.config.eeifilings[filing_id].model_dump()

        if not submit_immediately:
            return self._dry_run(shipment, method)

        # --- submit ---
        filing_id = self._next_filing_id()
        deadline = self._filing_deadline(shipment.departure_date, method)
        filed_at = self._now()
        accepted = True
        response_code = "AES-ACCEPT"
        response_message = "Accepted. Internal Transaction Number (ITN) issued."
        itn = self._itn()
        status = "accepted"
        filing = EeiFiling(
            filing_id=filing_id, shipment_id=shipment_id, itn=itn, usppi=self.config.desk.exporter_name,
            schedule_b_code=prod.schedule_b_code if prod else "", commodity_value_usd=shipment.commodity_value_usd,
            quantity=shipment.quantity, unit_of_measure=prod.unit_of_measure if prod else "NO",
            country_of_destination=shipment.destination_country, export_information_code="DU",
            license_code=self._license_code_for(shipment), license_exception_code=shipment.license_exception_code,
            license_number=self._license_number_for(shipment, license_rec), filing_method=method,
            departure_date=shipment.departure_date, filing_deadline=deadline, filed_at=filed_at,
            status=status, response_code=response_code, response_message=response_message,
            timely=self._timely(filed_at, deadline),
        )
        self.config.eeifilings[filing_id] = filing
        shipment.itn = itn
        shipment.status = "filed"
        return filing.model_dump()

    def _dry_run(self, shipment, method) -> dict:
        checks = {
            "shipment_id": shipment.shipment_id,
            "filing_method": method,
            "party_screening": "clear",
            "license_ok": None,
            "schedule_b_unit_ok": True,
            "validations": [],
        }
        block = self._check_parties_block(shipment)
        if block:
            checks["party_screening"] = "blocked"
            checks["validations"].append(block)
        else:
            checks["party_screening"] = "clear"
        if shipment.license_requirement == "license":
            lic = self._get_license(shipment.license_id) if shipment.license_id else None
            lic_err = self._validate_authorized_license_for_shipment(shipment, lic)
            checks["license_ok"] = lic_err is None
            if lic_err:
                checks["validations"].append(lic_err)
        prod = self._get_product(shipment.product_ids[0]) if shipment.product_ids else None
        if prod and not self._validate_schedule_b_unit(prod.schedule_b_code, prod.unit_of_measure):
            checks["schedule_b_unit_ok"] = False
            checks["validations"].append({"type": "aes_rejection", "response_code": "AES-ERR-0152",
                                          "message": "Quantity/unit of measure inconsistent with Schedule B.", "code": "AES_REJECT"})
        deadline = self._filing_deadline(shipment.departure_date, method)
        checks["filing_deadline"] = deadline
        checks["eei_required"] = self._eei_required(shipment)
        checks["ready_to_submit"] = not checks["validations"] and checks.get("license_ok", True) is not False
        checks["dry_run"] = True
        return checks

    def _license_code_for(self, shipment) -> Optional[str]:
        if shipment.license_requirement == "license":
            return "C35"
        if shipment.license_requirement == "license_exception":
            return "E40"
        return None

    def _license_number_for(self, shipment, license_rec) -> Optional[str]:
        if shipment.license_requirement == "license" and license_rec:
            return license_rec.license_number
        return None

    @tool
    def get_eei(self, filing_id: Optional[str] = None, itn: Optional[str] = None) -> dict:
        """Returns one EEI filing by filing_id or ITN.

        Args:
            filing_id: Filing id.
            itn: ITN from an accepted filing.

        Returns:
            The full filing record.
        """
        if filing_id:
            filing = self._get_filing(filing_id)
            if filing is None:
                return {"error": {"type": "not_found", "message": f"Filing {filing_id} not found.", "code": "EEI_NOT_FOUND"}}
            return filing.model_dump()
        if itn:
            for fid in self.config.eeifilings:
                if self.config.eeifilings[fid].itn == itn:
                    return self.config.eeifilings[fid].model_dump()
            return {"error": {"type": "not_found", "message": f"Filing with ITN {itn} not found.", "code": "EEI_NOT_FOUND"}}
        return {"error": {"type": "missing_param", "message": "Provide filing_id or itn.", "code": "EEI_MISSING_PARAM"}}

    @tool
    def list_eei_filings(self, shipment_id: Optional[str] = None, status: Optional[str] = None,
                         timely: Optional[bool] = None, limit: int = 20) -> dict:
        """Lists the filing queue.

        Args:
            shipment_id: Filter by owning shipment.
            status: Filter by filing status.
            timely: Filter by timeliness.
            limit: Maximum number of results returned.

        Returns:
            A paginated list of filing records.
        """
        if limit < 0:
            limit = 20
        matches = []
        for fid in sorted(self.config.eeifilings.keys()):
            filing = self.config.eeifilings[fid]
            if shipment_id and filing.shipment_id != shipment_id:
                continue
            if status and filing.status != status:
                continue
            if timely is not None and filing.timely != timely:
                continue
            matches.append(filing)
        data = []
        for f in matches[:limit]:
            d = {
                "filing_id": f.filing_id, "shipment_id": f.shipment_id, "itn": f.itn, "status": f.status,
                "filing_deadline": f.filing_deadline, "timely": f.timely,
            }
            if f.response_code:
                d["response_code"] = f.response_code
            if f.response_message:
                d["response_message"] = f.response_message
            data.append(d)
        return {"object": "list", "data": data, "has_more": len(matches) > limit, "total_count": len(matches)}

    @tool
    def correct_eei(self, filing_id: str, changes: dict) -> dict:
        """Files an AES correction to an accepted or rejected filing.

        Args:
            filing_id: Filing id.
            changes: Corrected fields.

        Returns:
            The corrected filing, or a refusal.
        """
        filing = self._get_filing(filing_id)
        if filing is None:
            return {"error": {"type": "not_found", "message": f"Filing {filing_id} not found.", "code": "EEI_NOT_FOUND"}}
        if filing.status == "cancelled":
            return {"error": {"type": "cannot_correct", "message": f"Cannot correct filing {filing_id}: it is already cancelled.", "code": "EEI_CANCELLED"}}
        if filing.status == "corrected":
            return {"error": {"type": "cannot_correct", "message": f"Cannot correct filing {filing_id}: it is already corrected.", "code": "EEI_CORRECTED"}}
        if filing.status not in ("accepted", "rejected"):
            return {"error": {"type": "cannot_correct", "message": f"Cannot correct filing {filing_id}: status {filing.status} is not correctable.", "code": "EEI_NOT_CORRECTABLE"}}

        # apply changes
        allowed = {"commodity_value_usd", "quantity", "unit_of_measure", "license_code",
                   "license_exception_code", "license_number", "schedule_b_code",
                   "export_information_code", "country_of_destination"}
        for k, v in (changes or {}).items():
            if k in allowed:
                setattr(filing, k, v)
        if "commodity_value_usd" in (changes or {}) and (changes or {}).get("commodity_value_usd") is not None:
            filing.commodity_value_usd = float(changes["commodity_value_usd"])
        if "quantity" in (changes or {}) and (changes or {}).get("quantity") is not None:
            filing.quantity = float(changes["quantity"])

        # re-validate
        unit_ok = self._validate_schedule_b_unit(filing.schedule_b_code, filing.unit_of_measure)
        if not unit_ok:
            filing.status = "rejected"
            filing.response_code = "AES-ERR-0152"
            filing.response_message = "Quantity/unit of measure inconsistent with Schedule B. Refile after correction."
            return filing.model_dump()

        # re-accept
        old_itn = filing.itn
        request_seq = self.config.filing_seq + 1
        self.config.filing_seq = request_seq
        filing.itn = f"AES X202505141122{request_seq:05d}"
        filing.status = "corrected"
        filing.response_code = "AES-ACCEPT"
        filing.response_message = "Correction accepted. New ITN issued."
        filing.filed_at = self._now()
        filing.timely = self._timely(filing.filed_at, filing.filing_deadline)

        # update shipment
        shipment = self._get_shipment(filing.shipment_id)
        if shipment:
            shipment.itn = filing.itn
            shipment.status = "filed"
        return filing.model_dump()

    @tool
    def cancel_eei(self, filing_id: str, reason: str) -> dict:
        """Files an AES cancellation.

        Args:
            filing_id: Filing id.
            reason: Reason for the cancellation.

        Returns:
            The cancelled filing.
        """
        filing = self._get_filing(filing_id)
        if filing is None:
            return {"error": {"type": "not_found", "message": f"Filing {filing_id} not found.", "code": "EEI_NOT_FOUND"}}
        if filing.status == "cancelled":
            return {"error": {"type": "cannot_cancel", "message": f"Cannot cancel filing {filing_id}: it is already cancelled.", "code": "EEI_CANCELLED"}}
        if filing.status not in ("accepted", "rejected", "corrected"):
            return {"error": {"type": "cannot_cancel", "message": f"Cannot cancel filing {filing_id}: status {filing.status} is not cancellable.", "code": "EEI_NOT_CANCELLABLE"}}
        filing.status = "cancelled"
        return {"filing_id": filing.filing_id, "shipment_id": filing.shipment_id, "status": filing.status, "reason": reason}

    # -- Compliance ---------------------------------------------------------

    @tool
    def list_deadlines(self, kind: Optional[str] = None, subject_id: Optional[str] = None,
                       due_from: Optional[str] = None, due_to: Optional[str] = None,
                       status: Optional[str] = None, horizon_days: int = 30, limit: int = 20) -> dict:
        """Derives the whole dated obligation inventory.

        Args:
            kind: Filter by obligation kind.
            subject_id: Filter by owning record id.
            due_from: Include deadlines on or after this date.
            due_to: Include deadlines on or before this date.
            status: Filter by status.
            horizon_days: Include deadlines within this many days from today.
            limit: Maximum number of results returned.

        Returns:
            A paginated list of Deadline records.
        """
        if limit < 0:
            limit = 20
        today = self._today()
        deadlines = []

        # automated EEI filing due from active filings with deadlines
        for fid in self.config.eeifilings:
            filing = self.config.eeifilings[fid]
            if filing.status == "cancelled":
                continue
            if not filing.filing_deadline:
                continue
            due = _parse_date(filing.filing_deadline)
            stat = _deadline_status(due, today, met_for_filing=filing.filed_at is not None)
            deadlines.append({
                "kind": "eei_filing_due",
                "subject_type": "EeiFiling", "subject_id": fid, "due_date": due.isoformat(),
                "status": stat, "statutory_basis": "15 CFR 30.4(b)(1)",
                "exposure_usd": filing.commodity_value_usd,
            })

        # manual EEI deadlines: for manual filings use manual basis without hardcoding
        # (kind manual_eei_due derived for manual method filings)
        for fid in self.config.eeifilings:
            filing = self.config.eeifilings[fid]
            if filing.status == "cancelled":
                continue
            if not filing.filing_deadline:
                continue
            due = _parse_date(filing.filing_deadline)
            if filing.filing_method == "manual":
                stat = _deadline_status(due, today, met_for_filing=filing.filed_at is not None)
                deadlines.append({
                    "kind": "manual_eei_due",
                    "subject_type": "EeiFiling", "subject_id": fid, "due_date": due.isoformat(),
                    "status": stat, "statutory_basis": "15 CFR 30.4(b)(2)",
                    "exposure_usd": filing.commodity_value_usd,
                })

        # license expiry
        for lid in self.config.licenses:
            lic = self.config.licenses[lid]
            if lic.status == "approved" and lic.expiration_date:
                due = _parse_date(lic.expiration_date)
                stat = _deadline_status(due, today, met_for_filing=False)
                deadlines.append({
                    "kind": "license_expiry",
                    "subject_type": "ExportLicense", "subject_id": lid, "due_date": due.isoformat(),
                    "status": stat, "statutory_basis": "EAR 750.4",
                    "exposure_usd": lic.value_usd,
                })

        # filters
        if kind:
            deadlines = [d for d in deadlines if d["kind"] == kind]
        if subject_id:
            deadlines = [d for d in deadlines if d["subject_id"] == subject_id]
        if due_from:
            try:
                df = _parse_date(due_from)
            except ValueError:
                return {"error": {"type": "invalid_date",
                                  "message": f"due_from {due_from} is not a valid date.",
                                  "code": "DLD_INVALID_DATE"}}
            deadlines = [d for d in deadlines if _parse_date(d["due_date"]) >= df]
        if due_to:
            try:
                dt = _parse_date(due_to)
            except ValueError:
                return {"error": {"type": "invalid_date",
                                  "message": f"due_to {due_to} is not a valid date.",
                                  "code": "DLD_INVALID_DATE"}}
            deadlines = [d for d in deadlines if _parse_date(d["due_date"]) <= dt]
        if status:
            deadlines = [d for d in deadlines if d["status"] == status]
        if horizon_days is not None:
            deadline = today + timedelta(days=horizon_days)
            deadlines = [d for d in deadlines if _parse_date(d["due_date"]) <= deadline or _parse_date(d["due_date"]) < today]

        for i, d in enumerate(deadlines):
            d["deadline_id"] = f"DLD-{i + 1:06d}"
        deadlines.sort(key=lambda d: d["due_date"])
        page = deadlines[:limit]
        return {"object": "list", "data": page, "has_more": len(deadlines) > limit, "total_count": len(deadlines)}

    @tool
    def check_compliance(self, as_of_date: Optional[str] = None, shipment_id: Optional[str] = None) -> dict:
        """Desk sweep recomputing every window and cross-checking compliance.

        Args:
            as_of_date: Date to evaluate compliance against.
            shipment_id: Restrict the sweep to one shipment.

        Returns:
            Violations with statutory basis and civil-penalty exposure.
        """
        if as_of_date:
            try:
                as_of = _parse_date(as_of_date)
            except ValueError:
                return {"error": {"type": "invalid_date",
                                  "message": f"as_of_date {as_of_date} is not a valid date.",
                                  "code": "CMP_INVALID_DATE"}}
        else:
            as_of = self._today()
        violations = []
        ocean_threshold = self.config.desk.eei_value_threshold

        shipment_ids = [shipment_id] if shipment_id else sorted(self.config.shipments.keys())

        for sid in shipment_ids:
            if sid is None:
                continue
            ship = self._get_shipment(sid)
            if ship is None:
                continue
            # denied parties
            for pid in (ship.consignee_id, ship.end_user_id):
                party = self._get_party(pid)
                if party and (party.screen_status == "hit" or not party.active):
                    violations.append({
                        "type": "denied_party", "severity": "critical", "subject_type": "Party",
                        "subject_id": pid, "statutory_basis": "15 CFR 744",
                        "exposure_usd": ship.commodity_value_usd,
                        "message": f"Shipment {sid} involves denied/uncleared party {party.name}.",
                    })
            # unclassified on ready/filed
            if ship.status in ("ready", "filed"):
                for pid in ship.product_ids:
                    prod = self._get_product(pid)
                    if prod and prod.classification_status == "unclassified":
                        violations.append({
                            "type": "unclassified_product", "severity": "high", "subject_type": "Product",
                            "subject_id": pid, "statutory_basis": "EAR 732",
                            "exposure_usd": ship.commodity_value_usd,
                            "message": f"Product {pid} on shipment {sid} is unclassified.",
                        })
            # required-but-missing/expired license
            if ship.license_requirement == "license":
                lic = self._get_license(ship.license_id) if ship.license_id else None
                if lic is None or lic.status != "approved" or (lic.expiration_date and _parse_date(lic.expiration_date) < as_of):
                    violations.append({
                        "type": "license_missing_or_expired", "severity": "high", "subject_type": "Shipment",
                        "subject_id": sid, "statutory_basis": "EAR 750.4",
                        "exposure_usd": ship.commodity_value_usd,
                        "message": f"Shipment {sid} requires a validated license that is missing or expired.",
                    })
            # EEI due but not filed
            if self._eei_required(ship):
                has_accepted = any(
                    f.shipment_id == sid and f.status == "accepted" for f in self.config.eeifilings.values())
                if not has_accepted and ship.status != "filed":
                    deadline = self._filing_deadline(ship.departure_date, self.config.desk.filing_method)
                    d = _parse_date(deadline)
                    if d < as_of:
                        violations.append({
                            "type": "eei_missed_filing", "severity": "high", "subject_type": "Shipment",
                            "subject_id": sid, "statutory_basis": "15 CFR 30.4(b)(1)",
                            "exposure_usd": ship.commodity_value_usd,
                            "message": f"EEI for shipment {sid} was due {deadline} and has not been filed.",
                        })
            # late filings
            for fid in self.config.eeifilings:
                f = self.config.eeifilings[fid]
                if f.shipment_id != sid:
                    continue
                if f.filed_at and not f.timely:
                    violations.append({
                        "type": "eei_late_filing", "severity": "high", "subject_type": "EeiFiling",
                        "subject_id": fid, "statutory_basis": "15 CFR 30.4(b)(1)",
                        "exposure_usd": f.commodity_value_usd,
                        "message": f"EEI filed after the automated 4-calendar-day window.",
                    })

        total_exposure = round(sum(v["exposure_usd"] for v in violations), 2)
        return {"as_of_date": as_of.isoformat(), "violations": violations, "total_exposure_usd": total_exposure}


def _parse_date(s: str) -> date:
    return datetime.strptime(s[:10], "%Y-%m-%d").date()


def _parse_datetime(s: str) -> datetime:
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00"))
    except Exception:
        return datetime.strptime(s[:10], "%Y-%m-%d")


def _fifth_business_day_next_month(dep: date, holidays) -> date:
    """5th US business day of the month following departure."""
    # month following departure
    if dep.month == 12:
        nm = 1
        ny = dep.year + 1
    else:
        nm = dep.month + 1
        ny = dep.year
    business_days = 0
    day = date(ny, nm, 1)
    while True:
        if day.weekday() < 5 and day not in holidays:
            business_days += 1
            if business_days == 5:
                return day
        day += timedelta(days=1)


def _deadline_status(due: date, today: date, met_for_filing: bool, met_means_obligation_done: bool = True) -> str:
    if met_for_filing:
        return "met"
    if due < today:
        return "missed"
    if due == today:
        return "due_today"
    return "open"


def advance(state: dict, new_time: str) -> dict:
    """Advance the simulated clock, syncing the desk profile's today date (module-level hook)."""
    if isinstance(state, dict) and isinstance(state.get("desk"), dict):
        state["desk"]["today"] = new_time[:10]
    return state


TOOL_CLASS = ExportComplianceDesk