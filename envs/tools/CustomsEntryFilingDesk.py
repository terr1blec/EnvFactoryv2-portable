
"""CustomsEntryFilingDesk — a licensed US customs broker's ACE/ABI entry-filing and
post-entry compliance desk.

All state lives in one Pydantic v2 model (``CustomsEntryFilingDeskState``); every
agent-facing operation is a ``@tool`` method on :class:`CustomsEntryFilingDesk`.
Nothing is derived from a real clock or from randomness: "now" is the ISO-8601
string kept in ``config.current_time`` and every identifier comes from a counter
held in the same state.
"""

import re
from datetime import date, timedelta
from typing import Dict, List, Optional

from pydantic import BaseModel, Field, ValidationError

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Reference data
# ---------------------------------------------------------------------------

DEFAULT_FISCAL_YEAR = 2026

FEE_TABLES: Dict[int, Dict[str, float]] = {
    2025: {
        "fiscal_year": 2025,
        "mpf_rate": 0.3464,
        "mpf_min_usd": 32.71,
        "mpf_max_usd": 634.62,
        "mpf_manual_surcharge_usd": 4.03,
        "hmf_rate": 0.00125,
        "informal_entry_fee_usd": 8.06,
    },
    2026: {
        "fiscal_year": 2026,
        "mpf_rate": 0.3464,
        "mpf_min_usd": 33.58,
        "mpf_max_usd": 651.50,
        "mpf_manual_surcharge_usd": 4.03,
        "hmf_rate": 0.00125,
        "informal_entry_fee_usd": 8.06,
    },
}

ENTRY_TYPES = [
    {"code": "01", "description": "Consumption"},
    {"code": "02", "description": "Consumption Quota/Visa"},
    {"code": "03", "description": "Consumption - Antidumping/Countervailing Duty"},
    {"code": "06", "description": "Consumption - Foreign Trade Zone"},
    {"code": "07", "description": "Consumption AD/CVD and Quota/Visa Combination"},
    {"code": "08", "description": "Duty Deferral"},
    {"code": "09", "description": "Reconciliation Summary"},
    {"code": "11", "description": "Informal"},
    {"code": "12", "description": "Informal Quota/Visa (other than textiles)"},
    {"code": "21", "description": "Warehouse"},
    {"code": "22", "description": "Re Warehouse"},
    {"code": "23", "description": "Temporary Importation Bond"},
    {"code": "31", "description": "Warehouse Withdrawal Consumption"},
    {"code": "32", "description": "Warehouse Withdrawal Quota"},
    {"code": "34", "description": "Warehouse Withdrawal - AD/CVD"},
    {"code": "38", "description": "Warehouse Withdrawal AD/CVD and Quota/Visa Combination"},
    {"code": "47", "description": "Drawback"},
    {"code": "51", "description": "Defense Contract Administration Service Region"},
    {"code": "52", "description": "Government - Dutiable"},
]

VALID_ENTRY_TYPES = {row["code"] for row in ENTRY_TYPES}
ADCVD_ENTRY_TYPES = {"03", "07", "34", "38"}
FIRMS_ENTRY_TYPES = {"06", "21", "22", "31", "32", "34", "38"}
ESTIMATED_DATE_ENTRY_TYPES = {"31", "32", "34", "38"}
IMPORT_DATE_ENTRY_TYPES = {"21", "23"}
NO_IMMEDIATE_DELIVERY_ENTRY_TYPES = {"21", "22"}
INFORMAL_ENTRY_TYPES = {"11", "12"}
FTZ_ENTRY_TYPE = "06"

PGA_AGENCIES = [
    {"code": "AMS", "description": "Agricultural Marketing Service"},
    {"code": "APHIS", "description": "Animal and Plant Health Inspection Service (incl. Lacey Act)"},
    {"code": "ATF", "description": "Bureau of Alcohol, Tobacco, Firearms and Explosives"},
    {"code": "CPSC", "description": "Consumer Product Safety Commission"},
    {"code": "DDTC", "description": "Directorate of Defense Trade Controls"},
    {"code": "DEA", "description": "Drug Enforcement Administration"},
    {"code": "EPA", "description": "Environmental Protection Agency"},
    {"code": "FWS", "description": "Fish and Wildlife Service"},
    {"code": "FDA", "description": "Food and Drug Administration"},
    {"code": "NHTSA", "description": "National Highway Traffic Safety Administration"},
    {"code": "NMFS", "description": "National Marine Fisheries Service"},
    {"code": "OMC", "description": "Office of Marine Conservation"},
    {"code": "TTB", "description": "Alcohol and Tobacco Tax and Trade Bureau"},
    {"code": "FSIS", "description": "Food Safety and Inspection Service"},
]

# Verbatim narrative text from the CBP ACE CATAIR Error Dictionary.
CONDITION_DETAILS: Dict[str, List[str]] = {
    "127": ["fatal", "IMPORT DATE MISSING",
            "Date of importation is required for entry types 21 and 23 and for NAFTA reconciliation claims."],
    "135": ["fatal", "DEFERRED TAX NOT ALLOWED FOR INFORMAL",
            "Deferred tax indicator 2 is not allowed for informal entry types 11 and 12."],
    "136": ["fatal", "FTZ IDENTIFIER NOT ALLOWED FOR ENT TYPE",
            "An FTZ identifier may be transmitted only on entry type 06."],
    "142": ["fatal", "SURETY CANCELLED",
            "The surety code transmitted has been cancelled by CBP; a new bond must be filed."],
    "143": ["fatal", "SURETY REVOKED",
            "The surety code transmitted has been revoked by CBP; a new bond must be filed."],
    "164": ["fatal", "MODE OF TRANSPORTATION REQUIRED",
            "Mode of transportation is required for entry types 01, 02, 03, 07, 21, 23, 51 and 52."],
    "173": ["fatal", "FIRMS REQUIRED FOR ENTRY TYPE",
            "A FIRMS code is required for entry types 06, 21, 22 and 31 through 38."],
    "208": ["fatal", "PERIODIC STATEMENT REQUIRES CONTINUOUS BOND",
            "A periodic monthly statement requires a continuous bond on file for the importer of record."],
    "337": ["fatal", "PMS NOT ALLOWED - IOR ON SANCTION",
            "Periodic monthly statement processing is not allowed when the importer of record appears on a CBP sanction list; daily payment remains available."],
    "340": ["fatal", "IMMEDIATE DELIVERY NOT ALLOWED FOR ENTRY TYPE",
            "Immediate delivery may not be combined with warehouse entry types 21 and 22."],
    "465": ["informational", "Article May Be Subject to AD/CVD",
            "ACE will scan the transmitted tariff numbers and country of origin to determine if there is an active, valid AD or CVD case for those tariff number/c/o combinations. If so, and there is no 53 record included in the AE, this message will result."],
    "548": ["informational", "HTS NOT ON AD/CVD CASE SCOPE",
            "The line tariff number is not included in the scope of the referenced AD/CVD case."],
    "572": ["fatal", "Zero-Rate Case; Qual Must Be A",
            "When both the ad valorem and the specific cash deposit rates are zero the case type qualifier must be A."],
    "604": ["fatal", "HTS Not Allowed for Entry Type",
            "The tariff number transmitted is not permitted for the entry type on the summary."],
    "624": ["fatal", "EST DUTY/CALC'D DUTY MISMATCH - LINE",
            "The duty calculated for the entry summary line item does not match the estimated duty as reported on the line. Each line on the entry summary should reflect the exact duty amount due based on the duty rate applicable to the tariff number. However, CBP systems allow a difference per entry summary line of up to $2.99 between the calculated duty and the amount reported by the filer."],
    "657": ["fatal", "Fee Required for Article",
            "The article is subject to an Agricultural Marketing Service or cotton fee and no fee class code and amount was transmitted."],
    "669": ["fatal", "EST OTHER REVENUE/CALC'D MISMATCH",
            "The estimated other revenue reported on the line does not match the calculated other revenue within the $3.00 tolerance."],
    "698": ["fatal", "OTHER REVENUE MISMATCH",
            "The other revenue reported on the line does not match the calculated other revenue within the $3.00 tolerance."],
    "706": ["fatal", "At Least One Line Requires AD/CVD Case",
            "At least one line of an AD/CVD entry type must report an AD/CVD case number."],
    "771": ["fatal", "TRFF ADJSTMNT HTS OR EXCLSN MISSING",
            "The article, found to be subject to a remedy or other measure (e.g., a Section 232 or Section 301 measure), is missing either the required remedy HTS (50-Record) or an indication of an 'exclusion' (e.g., a 54-Record Product Exclusion Identifier)."],
    "772": ["fatal", "TRFF ADJSTMNT EXCPTN/EXCLSN CONFLICT",
            "A remedy HTS and a product exclusion identifier may not both be reported for the same line."],
    "776": ["fatal", "PRDCT EXCLSN ID UNKNOWN",
            "The product exclusion identifier transmitted is not a valid exclusion for the remedy programme cited."],
    "780": ["fatal", "PRDCT EXCLSN IOR MISMATCH",
            "The product exclusion identified belongs to a different importer of record than the one on the entry."],
    "B59": ["fatal", "PSC Not Allowed - Under CBP Review",
            "An entry summary under CBP review cannot be changed by a Post Summary Correction."],
    "B60": ["fatal", "PSC NOT ALLOWED - SUSPENDED",
            "If an ACE conventional summary has been suspended (other than for AD/CVD reasons 43, 44, 45) a PSC cannot be filed for that entry."],
    "B69": ["fatal", "PSC NOT ALLOWED - TIB CLOSED",
            "A Post Summary Correction cannot be filed for a temporary importation bond entry whose bond period has closed."],
    "B71": ["fatal", "PSC NOT ALLOWED - ADDITIONAL DUTY FOUND",
            "A Post Summary Correction cannot be filed for an entry summary that carries non-standard additional duty such as marking duty or an AD/CVD deposit."],
    "B78": ["fatal", "District/Port of Entry Inactive",
            "The district or port of entry transmitted is not active in the CATAIR port file."],
    "S01": ["fatal", "ISF DATA ELEMENT MISSING",
            "A required ISF data element listed in 19 CFR 149.3 was not transmitted."],
    "S07": ["informational", "ISF transaction accepted with warning",
            "The ISF transaction was accepted within the 24-hour pre-lading deadline."],
    "S08": ["informational", "ISF transaction accepted after the 24-hour deadline",
            "The ISF transaction was accepted after the 24-hour pre-lading deadline and may expose the filer to liquidated damages of 5,000 USD per violation."],
    "S09": ["informational", "ISF transaction updated",
            "The ISF transaction was updated before the shipment arrived (19 CFR 149.2(d))."],
}

CHAPTER99_REMEDIES = [
    {"code": "9903.01.20", "description": "IEEPA tariff programme - additional duty on listed articles"},
    {"code": "9903.45.29", "description": "Section 201 bi-facial solar exclusion"},
    {"code": "9903.80.01", "description": "Section 232 aluminium articles - additional duty"},
    {"code": "9903.80.02", "description": "Section 232 derivative aluminium articles - additional duty"},
    {"code": "9903.85.02", "description": "Section 232 steel articles - additional duty"},
    {"code": "9903.85.08", "description": "Section 232 derivative steel articles - additional duty"},
    {"code": "9903.88.03", "description": "Section 301 List 1 articles - additional duty"},
    {"code": "9903.91.01", "description": "Section 301 tranche (post-September 2024) - additional duty"},
]

FEE_ROWS = [
    {"code": "mpf_rate", "description": "Merchandise processing fee rate of entered value (formal entry)"},
    {"code": "mpf_min_usd", "description": "Merchandise processing fee minimum per formal entry"},
    {"code": "mpf_max_usd", "description": "Merchandise processing fee maximum per formal entry"},
    {"code": "mpf_manual_surcharge_usd", "description": "Additional fee for a manually prepared formal entry"},
    {"code": "hmf_rate", "description": "Harbor maintenance fee rate on vessel imports"},
    {"code": "informal_entry_fee_usd", "description": "Per-shipment fee for an automated informal entry"},
    {"code": "fy2025", "description": "MPF band 32.71 - 634.62 for fiscal year 2025 (from 1 October 2024)"},
    {"code": "fy2026", "description": "MPF band 33.58 - 651.50 for fiscal year 2026 (from 1 October 2025)"},
]

COUNTRIES = [
    {"code": "CN", "description": "China"}, {"code": "VN", "description": "Viet Nam"},
    {"code": "MX", "description": "Mexico"}, {"code": "CA", "description": "Canada"},
    {"code": "DE", "description": "Germany"}, {"code": "JP", "description": "Japan"},
    {"code": "KR", "description": "Korea, South"}, {"code": "TW", "description": "Taiwan"},
    {"code": "IN", "description": "India"}, {"code": "TH", "description": "Thailand"},
    {"code": "MY", "description": "Malaysia"}, {"code": "KH", "description": "Cambodia"},
    {"code": "ID", "description": "Indonesia"}, {"code": "IT", "description": "Italy"},
    {"code": "FR", "description": "France"}, {"code": "GB", "description": "United Kingdom"},
    {"code": "BR", "description": "Brazil"}, {"code": "TR", "description": "Turkey"},
    {"code": "US", "description": "United States"},
]

UOM_CODES = [
    {"code": "kg", "description": "kilogram"}, {"code": "t", "description": "metric ton"},
    {"code": "g", "description": "gram"}, {"code": "No.", "description": "number"},
    {"code": "doz", "description": "dozen"}, {"code": "prs", "description": "pairs"},
    {"code": "m", "description": "metre"}, {"code": "m2", "description": "square metre"},
    {"code": "m3", "description": "cubic metre"}, {"code": "L", "description": "litre"},
    {"code": "carat", "description": "carat"}, {"code": "ctn", "description": "carton"},
    {"code": "MWh", "description": "megawatt hour"}, {"code": "Btu", "description": "British thermal unit"},
]

MODES_OF_TRANSPORT = [
    {"code": "10", "description": "Vessel, non-containerized"},
    {"code": "11", "description": "Vessel, containerized"},
    {"code": "20", "description": "Rail, containerized"},
    {"code": "30", "description": "Truck, containerized"},
    {"code": "40", "description": "Air, containerized"},
    {"code": "50", "description": "Mail"},
    {"code": "60", "description": "Passenger, hand-carried"},
    {"code": "70", "description": "Pipeline"},
    {"code": "80", "description": "Other"},
]

PORT_ROWS = [
    {"code": "1001", "description": "New York, NY", "active": True},
    {"code": "1101", "description": "Philadelphia, PA", "active": True},
    {"code": "1303", "description": "Baltimore, MD", "active": True},
    {"code": "1401", "description": "Norfolk, VA", "active": True},
    {"code": "1601", "description": "Charleston, SC", "active": True},
    {"code": "1704", "description": "Savannah, GA", "active": True},
    {"code": "1803", "description": "Jacksonville, FL", "active": True},
    {"code": "2002", "description": "New Orleans, LA", "active": True},
    {"code": "2301", "description": "Laredo, TX", "active": True},
    {"code": "2704", "description": "Los Angeles, CA", "active": True},
    {"code": "2709", "description": "Long Beach, CA", "active": True},
    {"code": "2809", "description": "San Francisco, CA", "active": True},
    {"code": "3001", "description": "Seattle, WA", "active": True},
    {"code": "3901", "description": "Chicago, IL", "active": True},
    {"code": "4601", "description": "Newark, NJ", "active": True},
    {"code": "5201", "description": "Miami, FL", "active": True},
    {"code": "5301", "description": "Houston, TX", "active": True},
    {"code": "1499", "description": "Closed port (district/port inactive)", "active": False},
]

ACTIVE_PORTS = {row["code"] for row in PORT_ROWS if row["active"]}
KNOWN_PORTS = {row["code"] for row in PORT_ROWS}

VALID_SURETY_CODES = {"SUR", "GRE", "ATL", "PIA", "WST"}
CANCELLED_SURETY_CODES = {"CNL"}
REVOKED_SURETY_CODES = {"RVK"}

VALID_RIDERS = ["reconciliation", "isf", "drawback_decrementing"]
VALID_IMPORTER_TYPES = ["corporation", "partnership", "sole_proprietorship", "individual", "government", "other"]
VALID_BOND_TYPE_CODES = {"8", "1", "2", "3", "4"}
KNOWN_PRODUCT_EXCLUSIONS = {"EX-232-2025-0001", "EX-232-2026-0007", "EX-301-2024-0042"}

REMARK_SCOPE_PREFIXES = ("72", "73", "76")
AMS_FEE_HTS_PREFIXES = ("0806", "0808", "0809", "0810", "5201", "5202", "5203")

ADDITIONAL_DECLARATION_FIELDS = [
    "product_exclusion_id",
    "importer_of_record_number",
    "cbma_claim_code",
    "ad_cvd_certification",
    "aluminium_smelt_country",
    "aluminium_cast_country",
]

DUTY_RATE_TYPES = ["ad_valorem", "specific", "compound", "free"]
ISF_CHANGE_FIELDS = [
    "seller", "buyer", "importer_of_record_number", "consignee_number",
    "manufacturer_supplier", "ship_to_party", "country_of_origin",
    "commodity_htsus_number", "container_stuffing_location", "consolidator_stuffer",
    "booking_party", "foreign_port_of_unlading", "place_of_delivery",
]

ANNUAL_INTEREST_RATE = 0.05
LATE_ENTRY_DAMAGES_CODE = "entry_summary_deadline_missed"

REFERENCE_TABLES: Dict[str, List[dict]] = {
    "entry_types": ENTRY_TYPES,
    "pga_agencies": PGA_AGENCIES,
    "condition_codes": [
        {"code": code, "description": details[1], "severity": details[0]}
        for code, details in sorted(CONDITION_DETAILS.items())
    ],
    "chapter99_remedies": CHAPTER99_REMEDIES,
    "fees": FEE_ROWS,
    "countries": COUNTRIES,
    "uom": UOM_CODES,
    "modes_of_transport": MODES_OF_TRANSPORT,
    "ports": PORT_ROWS,
}


# ---------------------------------------------------------------------------
# Pydantic v2 state models
# ---------------------------------------------------------------------------


class ConditionCode(BaseModel):
    """A single ACE/ABI condition code returned by CBP with its severity."""

    condition_code: str = Field(default="", description="ACE condition code such as 624, 706 or B59")
    severity: str = Field(default="fatal", description="Severity of the condition: fatal or informational")
    narrative_text: str = Field(default="", description="Narrative text of the condition as published in the ACE Error Dictionary")
    explanation: Optional[str] = Field(default=None, description="Longer explanation returned with the condition")
    line_number: Optional[int] = Field(default=None, ge=1, description="Entry summary line the condition applies to, when line specific")


class DeskProfile(BaseModel):
    """The broker's own ABI filing identity."""

    filer_code: str = Field(default="ABC", min_length=3, max_length=3, description="3-character CBP-assigned entry filer code prefixed to every entry number (19 CFR 142.3a(b)(1))")
    broker_name: str = Field(default="Pacific Rim Customs Brokers, Inc.", description="Licensed customs broker name")
    broker_license_number: str = Field(default="21147", description="Broker licence number under 19 CFR Part 111")
    permit_ports: List[str] = Field(default_factory=lambda: ["2704", "2709", "3001"], description="Schedule D port codes covered by the broker's permits")
    achi_payer_unit_number: str = Field(default="ACH-99110432", description="ACH payer unit used for ACH debit duty payment")
    ddp_profile_active: bool = Field(default=True, description="Daily-draw payment profile active; required for periodic monthly statements")
    statement_days: List[int] = Field(default_factory=lambda: [1, 15], description="Periodic monthly statement day schedule (1-7) in the broker profile")
    fiscal_year: int = Field(default=DEFAULT_FISCAL_YEAR, description="Fiscal year whose MPF/HMF user-fee table is in force; bands switch on 1 October")


class Importer(BaseModel):
    """A CBP Form 5106 importer of record record."""

    importer_number: str = Field(default="", description="EIN, SSN or CBP-assigned importer of record number")
    importer_name: str = Field(default="", description="Legal name of the importer of record")
    dba_name: Optional[str] = Field(default=None, description="Doing-business-as name, null when not used")
    address_line: str = Field(default="", description="Street address line of the 5106 address block")
    city: str = Field(default="", description="City of the 5106 address block")
    state: str = Field(default="", description="State or province of the 5106 address block")
    postal_code: str = Field(default="", description="Postal code of the 5106 address block")
    country_code: str = Field(default="US", description="ISO 3166-1 alpha-2 country of the address")
    contact_email: Optional[str] = Field(default=None, description="5106 contact email, null when not supplied")
    contact_phone: Optional[str] = Field(default=None, description="5106 contact phone, null when not supplied")
    importer_type: str = Field(default="corporation", description="5106 entity type: corporation, partnership, sole_proprietorship, individual, government or other")
    sanctioned: bool = Field(default=False, description="Read-only CBP sanction flag; blocks periodic monthly statements (ACE condition 337)")
    bond_id: Optional[str] = Field(default=None, description="Identifier of the bond currently on file, null when none")
    status: str = Field(default="active", description="5106 record state: active, inactive or deleted")
    unliquidated_entry_count: int = Field(default=0, ge=0, description="Derived count of the importer's entries not yet liquidated (19 CFR 24.5 deletion guard)")


class Bond(BaseModel):
    """A continuous or single-entry customs bond."""

    bond_id: str = Field(default="", description="Bond identifier cited on entries and statements")
    importer_number: str = Field(default="", description="Importer of record the bond covers")
    bond_type_code: str = Field(default="8", description="One-character bond type code transmitted in the 31-record; 8 is continuous (ACE condition 208)")
    surety_code: str = Field(default="", description="3-character surety code (31-record pos 6-8)")
    bond_amount_usd: float = Field(default=0.0, ge=0.0, description="Bond amount; continuous bonds require at least 50,000 USD (19 CFR 113.13)")
    coverage_basis_usd: float = Field(default=0.0, ge=0.0, description="Prior-12-month duties, taxes and fees used in the 10 percent bond amount formula")
    effective_date: str = Field(default="", description="Bond term start date (YYYY-MM-DD)")
    expiration_date: str = Field(default="", description="Bond term end date, later than the effective date")
    riders: List[str] = Field(default_factory=list, description="Attached riders: reconciliation, isf or drawback_decrementing")
    surety_status: str = Field(default="on_file", description="on_file, cancelled or revoked; a cancelled or revoked surety blocks filing and PMS")


class Shipment(BaseModel):
    """Arriving cargo at bill-of-lading level."""

    shipment_id: str = Field(default="", description="Desk identifier for the shipment")
    bill_of_lading: str = Field(default="", description="Master or house bill of lading number; unique across shipments")
    carrier_scac: str = Field(default="", description="4-character carrier SCAC")
    vessel_name: str = Field(default="", description="Vessel name")
    voyage_number: str = Field(default="", description="Voyage number")
    port_of_unlading: str = Field(default="", description="Schedule D US port of unlading")
    foreign_port_of_lading: str = Field(default="", description="UN/LOCODE of the foreign load port")
    lading_date: str = Field(default="", description="Date laden aboard vessel; anchors the 24-hour pre-lading ISF deadline")
    arrival_date: str = Field(default="", description="US arrival date, on or after the lading date")
    mode_of_transportation: str = Field(default="10", description="CATAIR mode of transportation code (10-record pos 36-37)")
    container_count: int = Field(default=0, ge=0, description="Number of containers; zero marks non-containerized bulk cargo")
    isf_required: bool = Field(default=True, description="Derived; false for bulk cargo exempt under 19 CFR 149.4(a)")
    isf_deadline: str = Field(default="", description="Derived deadline datetime: lading date minus 24 hours")
    isf_number: Optional[str] = Field(default=None, description="Identifier of the ISF filing linked to this bill of lading")
    entry_number: Optional[str] = Field(default=None, description="Entry opened against this shipment")


class Party(BaseModel):
    """A named party in an ISF filing (name and address or accepted identifier)."""

    name: str = Field(default="", description="Party name or accepted identifier")
    address: str = Field(default="", description="Party address")


class IsfFiling(BaseModel):
    """An Importer Security Filing (19 CFR 149.3)."""

    isf_number: str = Field(default="", description="CBP-assigned ISF transaction identifier returned on acceptance")
    filing_type: str = Field(default="ISF-10", description="ISF-10 for entered or FTZ shipments, ISF-5 for FROB, IE and T&E")
    bill_of_lading: str = Field(default="", description="Bill of lading linkage to the shipment")
    seller: Party = Field(default_factory=Party, description="Seller party, 149.3(a)(1)")
    buyer: Party = Field(default_factory=Party, description="Buyer party, 149.3(a)(2)")
    importer_of_record_number: str = Field(default="", description="11-digit importer of record number, 149.3(a)(3)")
    consignee_number: str = Field(default="", description="Consignee number, 149.3(a)(4)")
    manufacturer_supplier: Party = Field(default_factory=Party, description="Manufacturer or supplier party, 149.3(a)(5)")
    ship_to_party: Party = Field(default_factory=Party, description="Ship-to party, 149.3(a)(6)")
    country_of_origin: str = Field(default="", description="ISO 3166-1 alpha-2 country of origin, 149.3(a)(7)")
    commodity_htsus_number: str = Field(default="", description="6 to 10 digit HTSUS number, 149.3(a)(8)")
    container_stuffing_location: str = Field(default="", description="Container stuffing location, 149.3(a)(9)")
    consolidator_stuffer: str = Field(default="", description="Consolidator or stuffer, 149.3(a)(10)")
    booking_party: Optional[str] = Field(default=None, description="ISF-5 booking party, 149.3(b)(1)")
    foreign_port_of_unlading: Optional[str] = Field(default=None, description="ISF-5 foreign port of unlading, 149.3(b)(2)")
    place_of_delivery: Optional[str] = Field(default=None, description="ISF-5 place of delivery, 149.3(b)(3)")
    filing_deadline: str = Field(default="", description="Computed deadline datetime anchored on the lading date")
    filed_at: str = Field(default="", description="Timestamp the filing was transmitted")
    timely: bool = Field(default=True, description="Whether the filing was made at or before the deadline")
    status: str = Field(default="draft", description="Filing state: draft, accepted, accepted_late, rejected, updated or withdrawn")
    condition_codes: List[ConditionCode] = Field(default_factory=list, description="Appendix S ISF condition codes with severity and narrative text")
    exposure_usd: float = Field(default=0.0, ge=0.0, description="Liquidated-damages exposure; 5,000 USD per violation")


class LineCharges(BaseModel):
    """Value additions reported on a 7501 line."""

    freight_usd: float = Field(default=0.0, ge=0.0, description="Freight charge added to the customs value")
    insurance_usd: float = Field(default=0.0, ge=0.0, description="Insurance charge added to the customs value")
    other_usd: float = Field(default=0.0, ge=0.0, description="Other value additions")


class FeePair(BaseModel):
    """A 61/62-record class code and amount pair such as an AMS or cotton fee."""

    class_code: str = Field(default="", description="Fee class code, e.g. AMS or COTTON")
    amount_usd: float = Field(default=0.0, ge=0.0, description="Fee amount in US dollars")


class PgaRecord(BaseModel):
    """A PGA Message Set record for a partner government agency."""

    agency_code: str = Field(default="", description="Agency code such as FDA, APHIS, EPA, NHTSA, CPSC or TTB")
    program_code: str = Field(default="", description="Agency programme code")
    dis_identifier: str = Field(default="", description="Document image system or programme identifier")


class AdditionalDeclaration(BaseModel):
    """A 54-record importer additional declaration."""

    product_exclusion_id: Optional[str] = Field(default=None, description="Product exclusion identifier for a Chapter 99 remedy")
    importer_of_record_number: Optional[str] = Field(default=None, description="Importer of record the exclusion was issued to")
    cbma_claim_code: Optional[str] = Field(default=None, description="CBMA / aluminium smelt and cast claim code")
    ad_cvd_certification: Optional[str] = Field(default=None, description="AD/CVD certification code")
    aluminium_smelt_country: Optional[str] = Field(default=None, description="Country where the aluminium was smelted")
    aluminium_cast_country: Optional[str] = Field(default=None, description="Country where the aluminium was cast")


class EntryLine(BaseModel):
    """A CBP Form 7501 entry summary line item."""

    entry_number: str = Field(default="", description="Entry the line belongs to")
    line_number: int = Field(default=1, ge=1, description="Line sequence, unique within the entry")
    line_item_identifier: str = Field(default="", description="Line identifier transmitted without an asterisk (condition 822)")
    hts_number: str = Field(default="", description="10-digit or 8-digit statistical HTSUS number (50-record pos 3-12)")
    hts_remedy_number: Optional[str] = Field(default=None, description="Chapter 99 remedy code required for Section 232/301/IEEPA articles")
    description: str = Field(default="", description="Goods description")
    country_of_origin: str = Field(default="", description="ISO 3166-1 alpha-2 country of origin (40-record pos 9-10)")
    country_of_export: str = Field(default="", description="ISO 3166-1 alpha-2 country of export")
    manufacturer_id: Optional[str] = Field(default=None, description="Manufacturer identification number (MID format)")
    gross_weight: float = Field(default=0.0, ge=0.0, description="Gross weight in the HTS reference unit")
    net_quantity: float = Field(default=0.0, ge=0.0, description="Net quantity in the HTS reference unit of measure")
    unit_of_measure: str = Field(default="", description="HTS reference unit of measure code, e.g. kg, No., m2, L")
    entered_value_usd: float = Field(default=0.0, ge=0.0, description="Customs value of the line")
    charges: LineCharges = Field(default_factory=LineCharges, description="Value additions: freight, insurance and other")
    duty_rate_type: str = Field(default="ad_valorem", description="ad_valorem, specific, compound or free (Appendix F)")
    duty_rate: float = Field(default=0.0, ge=0.0, description="Duty rate as a fraction of value or dollars per unit")
    rate_source: str = Field(default="hts", description="hts when the rate was resolved from the HTS record, explicit when the filer asserted it")
    estimated_duty_usd: float = Field(default=0.0, ge=0.0, description="Duty asserted by the filer; within 2.99 USD of the computed duty (condition 624)")
    computed_duty_usd: float = Field(default=0.0, ge=0.0, description="Duty derived from the line data and the HTS rate")
    special_program_claim: Optional[str] = Field(default=None, description="Preferential programme claim code (40-record pos 25-26), e.g. USMCA S")
    product_claim_code: Optional[str] = Field(default=None, description="Secondary product claim code C, F, G, H or M (condition 417)")
    importer_additional_declaration: Optional[AdditionalDeclaration] = Field(default=None, description="54-record declaration for the line")
    ad_cvd_case_number: Optional[str] = Field(default=None, description="Commerce case number such as A-570-979 or C-570-980 (53-record)")
    ad_cvd_duty_usd: float = Field(default=0.0, ge=0.0, description="AD/CVD cash deposit or duty amount for the line")
    non_reimbursement_statement: bool = Field(default=False, description="Permitted only on AD/CVD entry types (conditions 463, 452)")
    visa_number: Optional[str] = Field(default=None, description="Visa number from the 51-record")
    license_number: Optional[str] = Field(default=None, description="Licence, certificate or permit number from the 52-record")
    fee_pairs: List[FeePair] = Field(default_factory=list, description="61/62-record class code and amount pairs such as AMS or cotton fee")
    other_revenue: float = Field(default=0.0, ge=0.0, description="Derived non-duty revenue total for the line")
    pga_data: List[PgaRecord] = Field(default_factory=list, description="PGA Message Set records for partner agencies")


class EntryTotals(BaseModel):
    """Computed totals for an entry summary."""

    entered_value_usd: float = Field(default=0.0, ge=0.0, description="Sum of the entered value of the lines")
    duty_usd: float = Field(default=0.0, ge=0.0, description="Sum of the computed duty of the lines")
    merchandise_processing_fee_usd: float = Field(default=0.0, ge=0.0, description="MPF charged once per formal entry, clamped to the fiscal-year band")
    harbor_maintenance_fee_usd: float = Field(default=0.0, ge=0.0, description="HMF on vessel imports")
    ad_cvd_deposit_usd: float = Field(default=0.0, ge=0.0, description="Sum of the AD/CVD deposits on the lines")
    other_revenue_usd: float = Field(default=0.0, ge=0.0, description="Sum of the other revenue (fees) on the lines")
    net_amount_due_usd: float = Field(default=0.0, ge=0.0, description="Duty plus MPF, HMF, AD/CVD and other revenue")


class StatementLink(BaseModel):
    """Statement assignment recorded on an accepted entry summary."""

    statement_type: str = Field(default="daily", description="daily or periodic_monthly")
    statement_month: Optional[str] = Field(default=None, description="Statement month YYYY-MM for a periodic monthly statement")


class Entry(BaseModel):
    """A CBP Form 7501 entry and entry summary header."""

    entry_number: str = Field(default="", description="Filer code plus 7-digit serial and check digit (XXX-NNNNNNN-N)")
    entry_type_code: str = Field(default="01", description="ACE entry type code: 01, 02, 03, 06, 07, 08, 09, 11, 12, 21, 22, 23, 31, 32, 34, 38, 47, 51 or 52")
    port_of_entry: str = Field(default="", description="4-character Schedule D port of entry; inactive ports are refused (condition B78)")
    entry_date: str = Field(default="", description="Time of entry; anchor for the 10-working-day and liquidation clocks")
    date_of_importation: Optional[str] = Field(default=None, description="Date of importation; required for types 21 and 23 (condition 127)")
    estimated_entry_date: Optional[str] = Field(default=None, description="Estimated entry date for warehouse withdrawal types 31-38 (condition 124)")
    carrier_scac: str = Field(default="", description="Carrier SCAC for the routing")
    voyage: str = Field(default="", description="Vessel voyage identifier")
    shipment_id: Optional[str] = Field(default=None, description="Shipment whose bill of lading this entry covers")
    importer_number: str = Field(default="", description="Importer of record whose bond and sanction status govern this entry")
    bond_id: Optional[str] = Field(default=None, description="Bond charged with the entry and with any liquidated damages")
    ftz_identifier: Optional[str] = Field(default=None, description="FTZ identifier, allowed only for entry type 06 (conditions 136, 288)")
    firms_code: Optional[str] = Field(default=None, description="FIRMS code required for types 06, 21, 22 and 31-38 (condition 173)")
    immediate_delivery: bool = Field(default=False, description="Immediate delivery indicator; not allowed for types 21 and 22 (condition 340)")
    consolidated_summary_indicator: bool = Field(default=False, description="Consolidated summary indicator (conditions 230, 784)")
    deferred_tax_indicator: str = Field(default="0", description="Deferred tax indicator 0, 1 or 2; 2 not allowed for types 11 and 12")
    preliminary_statement_print_date: Optional[str] = Field(default=None, description="Preliminary statement scheduling date")
    status: str = Field(default="draft", description="draft, filed, accepted, rejected, under_cbp_review, suspended, psc_filed, liquidated or deemed_liquidated")
    entry_summary_deadline: str = Field(default="", description="Derived entry date plus 10 working days (19 CFR 142.12(b))")
    filed_within_deadline: bool = Field(default=True, description="Whether the accepted filing met entry_summary_deadline")
    liquidated_damages_usd: float = Field(default=0.0, ge=0.0, description="Liquidated damages raised for a late entry summary filing (19 CFR 142.15)")
    totals: EntryTotals = Field(default_factory=EntryTotals, description="Computed totals for the entry summary")
    scheduled_liquidation_date: str = Field(default="", description="Entry date plus 314 days (19 U.S.C. 1504(a))")
    deemed_liquidation_date: str = Field(default="", description="Entry date plus 1 year (19 CFR 159.11(a))")
    submitted_at: Optional[str] = Field(default=None, description="Timestamp of entry-summary transmission")
    accepted_at: Optional[str] = Field(default=None, description="Timestamp of ACE acceptance")
    condition_codes: List[ConditionCode] = Field(default_factory=list, description="ACE condition codes returned on the last successful validation")
    statement: Optional[StatementLink] = Field(default=None, description="Statement linkage assigned on acceptance")


class AdcvdCase(BaseModel):
    """A Commerce AD/CVD case with cash-deposit rates and suspension status."""

    case_number: str = Field(default="", description="Commerce case number A-###-### (AD) or C-###-### (CVD)")
    case_type_qualifier: str = Field(default="A", description="A, S or R; A is required when both rates are zero (condition 572)")
    country_code: str = Field(default="", description="ISO 3166-1 alpha-2 subject country")
    commodity: str = Field(default="", description="Case scope description")
    ad_valorem_rate: float = Field(default=0.0, ge=0.0, description="Company or rate-segment ad valorem cash deposit rate")
    specific_rate: float = Field(default=0.0, ge=0.0, description="Specific cash deposit rate")
    all_others_rate: float = Field(default=0.0, ge=0.0, description="All-others cash deposit rate")
    effective_from: str = Field(default="", description="Start of the rate period")
    effective_to: Optional[str] = Field(default=None, description="End of the rate period")
    suspension_active: bool = Field(default=False, description="Liquidation is suspended while the case is pending")
    hts_numbers: List[str] = Field(default_factory=list, description="Tariff numbers within the case scope")


class LineChange(BaseModel):
    """A line-level delta carried by a Post Summary Correction."""

    line_number: int = Field(default=0, ge=0, description="Entry summary line being corrected")
    hts_number: Optional[str] = Field(default=None, description="Corrected HTSUS number")
    hts_remedy_number: Optional[str] = Field(default=None, description="Corrected Chapter 99 remedy number")
    country_of_origin: Optional[str] = Field(default=None, description="Corrected country of origin")
    entered_value_usd: Optional[float] = Field(default=None, ge=0.0, description="Corrected entered value")
    net_quantity: Optional[float] = Field(default=None, ge=0.0, description="Corrected net quantity")
    estimated_duty_usd: Optional[float] = Field(default=None, ge=0.0, description="Corrected estimated duty")
    ad_cvd_case_number: Optional[str] = Field(default=None, description="Corrected AD/CVD case number")
    ad_cvd_duty_usd: Optional[float] = Field(default=None, ge=0.0, description="Corrected AD/CVD deposit")
    product_exclusion_id: Optional[str] = Field(default=None, description="Corrected 54-record product exclusion identifier")


class Psc(BaseModel):
    """A Post Summary Correction."""

    psc_id: str = Field(default="", description="Desk identifier returned by file_psc")
    entry_number: str = Field(default="", description="Entry being corrected")
    filed_at: str = Field(default="", description="Timestamp the correction was transmitted")
    changes: List[LineChange] = Field(default_factory=list, description="Line-level deltas carried by the correction")
    duty_increase_usd: float = Field(default=0.0, ge=0.0, description="Net duty increase carried by the correction")
    duty_decrease_usd: float = Field(default=0.0, ge=0.0, description="Net duty decrease carried by the correction")
    payment_required: bool = Field(default=False, description="Whether an ACH payment of the increase must accompany the PSC")
    filed_within_300_days: bool = Field(default=True, description="Whether the filing is within 300 days of the entry date")
    status: str = Field(default="draft", description="draft, transmitted, accepted or rejected")
    condition_codes: List[ConditionCode] = Field(default_factory=list, description="Rejection conditions such as B59, B60, B69 or B71")


class Liquidation(BaseModel):
    """The statutory liquidation record for an entry."""

    liquidation_id: str = Field(default="", description="Identifier of the liquidation record")
    entry_number: str = Field(default="", description="Entry being liquidated")
    scheduled_liquidation_date: str = Field(default="", description="Entry date plus 314 days")
    deemed_liquidation_date: str = Field(default="", description="Entry date plus 1 year (19 CFR 159.11(a))")
    absolute_deemed_date: str = Field(default="", description="Entry date plus 4 years (19 CFR 159.12(f))")
    extension_months: int = Field(default=0, ge=0, le=36, description="Total liquidation extension in months, capped at 36 (19 CFR 159.12(e))")
    extension_reason: Optional[str] = Field(default=None, description="Reason for the extension, null when not extended")
    suspended: bool = Field(default=False, description="Liquidation suspended by statute, court order or a pending AD/CVD case")
    outcome: str = Field(default="pending", description="pending, liquidated, deemed_liquidated or reliquidated")
    liquidation_date: Optional[str] = Field(default=None, description="Date the outcome was reached; anchors the 180-day protest window")
    liquidated_duty_usd: Optional[float] = Field(default=None, ge=0.0, description="Final duty determined on liquidation")
    estimated_duty_deposited_usd: float = Field(default=0.0, ge=0.0, description="Duty deposited at entry, used for the net difference")
    net_difference_usd: Optional[float] = Field(default=None, description="Liquidated duty minus the estimated duty deposited")
    disregarded_under_20: bool = Field(default=False, description="True when the absolute net difference is under 20 USD (19 CFR 159.6(a))")
    endorsement: Optional[str] = Field(default=None, description="Endorsement applied when the net difference is disregarded")
    notice_posted_at: Optional[str] = Field(default=None, description="Date the liquidation notice was posted on cbp.gov (19 CFR 159.9(c))")
    protest_due_date: Optional[str] = Field(default=None, description="Liquidation date plus 180 days (19 CFR 159.9(c)(2))")
    citations: List[str] = Field(default_factory=list, description="Governing citations returned with the record")


class Protest(BaseModel):
    """A protest of a liquidation decision."""

    protest_id: str = Field(default="", description="Protest identifier returned by file_protest")
    entry_number: str = Field(default="", description="Liquidated entry being protested")
    liquidation_date: str = Field(default="", description="Liquidated or deemed-liquidated date copied from the liquidation record")
    protest_due_date: str = Field(default="", description="Liquidation date plus 180 days (19 CFR 159.9(c)(2))")
    grounds: str = Field(default="classification", description="classification, valuation, rate_of_duty, charges or other")
    claimed_amount_usd: float = Field(default=0.0, ge=0.0, description="Refund sought by the protest")
    statement_of_facts: str = Field(default="", description="Narrative statement of facts supporting the protest")
    legal_arguments: str = Field(default="", description="Legal arguments supporting the protest")
    status: str = Field(default="draft", description="draft, filed, under_review, allowed or denied")
    reliquidation_outcome: Optional[str] = Field(default=None, description="Allowed or denied result with the reliquidated duty, null until CBP acts")


class DrawbackClaim(BaseModel):
    """A modernized drawback claim recovering 99 percent of duties, taxes and fees."""

    claim_id: str = Field(default="", description="Identifier returned by submit_drawback_claim")
    claim_type: str = Field(default="unused_merchandise", description="manufacturing, unused_merchandise or rejected_merchandise")
    import_entry_number: str = Field(default="", description="Entry of the designated imported merchandise")
    import_date: str = Field(default="", description="Date of importation of the designated merchandise; anchor of the 5-year window")
    export_date: Optional[str] = Field(default=None, description="Exportation date evidenced by the claim")
    destruction_date: Optional[str] = Field(default=None, description="Destruction date evidenced by the claim")
    designated_duty_usd: float = Field(default=0.0, ge=0.0, description="Duties, taxes and fees being claimed")
    claim_due_date: str = Field(default="", description="Import date plus 5 years (19 CFR 190.51)")
    refund_rate: float = Field(default=0.99, ge=0.0, le=1.0, description="Drawback payable rate, 0.99")
    refund_amount_usd: float = Field(default=0.0, ge=0.0, description="Computed refund, 99 percent of the designated duty")
    status: str = Field(default="draft", description="draft, transmitted, accepted or liquidated")
    citations: List[str] = Field(default_factory=list, description="Governing citations, e.g. 19 CFR Part 190")


class Statement(BaseModel):
    """A daily or periodic monthly statement of duties and fees."""

    statement_number: str = Field(default="", description="Statement identifier needed by record_duty_payment")
    statement_type: str = Field(default="daily", description="daily or periodic_monthly")
    statement_month: Optional[str] = Field(default=None, description="Statement month YYYY-MM for periodic monthly statements")
    preliminary_print_date: Optional[str] = Field(default=None, description="Preliminary PMS generation date, by the 11th calendar day of the following month")
    due_date: str = Field(default="", description="Payment due date (PMS: 15th business day of the month following release)")
    total_estimated_duty: float = Field(default=0.0, ge=0.0, description="Sum of duty for the entries on the statement")
    total_mpf: float = Field(default=0.0, ge=0.0, description="Sum of merchandise processing fees on the statement")
    total_hmf: float = Field(default=0.0, ge=0.0, description="Sum of harbor maintenance fees on the statement")
    total_ad_cvd: float = Field(default=0.0, ge=0.0, description="Sum of AD/CVD deposits on the statement")
    total_other_revenue: float = Field(default=0.0, ge=0.0, description="Sum of other revenue fees on the statement")
    paid_amount_usd: float = Field(default=0.0, ge=0.0, description="Amount already debited against the statement")
    interest_usd: float = Field(default=0.0, ge=0.0, description="Underpayment interest accrued on late payment")
    status: str = Field(default="open", description="open, paid, paid_late or dishonored")
    entry_numbers: List[str] = Field(default_factory=list, description="Entries assigned to the statement")


class CsmsMessage(BaseModel):
    """An inbound CBP Cargo Systems Messaging Service message."""

    csms_number: str = Field(default="", description="Message identifier, legacy NN-NNNNNN form or long integer")
    title: str = Field(default="", description="Message title as published by CBP")
    published_at: str = Field(default="", description="Publication date (YYYY-MM-DD)")
    category: str = Field(default="system", description="tariff_program, system, entry_summary, cargo_release, isf, drawback or pga")
    body: str = Field(default="", description="Message text")
    affected_programs: List[str] = Field(default_factory=list, description="Affected Chapter 99 codes or HTS chapters")
    action_required: bool = Field(default=False, description="Whether filers must act on the message")


class HtsNumber(BaseModel):
    """A USITC HTSUS classification record."""

    htsno: str = Field(default="", description="HTSUS number as published, e.g. 8541.43.0010")
    description: str = Field(default="", description="Article description at the statistical level")
    general: str = Field(default="", description="Column 1 general rate, e.g. Free or 8.35%")
    special: str = Field(default="", description="Column 1 special programme rates")
    other: str = Field(default="", description="Column 2 rate for non-normal-trade-relations countries")
    units: List[str] = Field(default_factory=list, description="Reference units of measure for the number")


HTS_SEED = [
    HtsNumber(htsno="0101.30.00.00", description="Asses", general="6.8%",
              special="Free (A+,AU,BH,CL,CO,D,E,IL,JO,KR,MA,MX,OM,P,PA,PE,SG)", other="35%", units=["No."]),
    HtsNumber(htsno="0806.10.4000", description="Grapes, fresh, imported during the period 15 February to 31 March",
              general="Free", special="Free (A+,AU,BH,CL,CO,D,E,IL,JO,KR,MA,MX,OM,P,PA,PE,SG)", other="35%", units=["kg"]),
    HtsNumber(htsno="0810.10.2000", description="Strawberries, fresh", general="1.1\u00a2/kg",
              special="Free (A+,AU,BH,CL,CO,D,E,IL,JO,KR,MA,MX,OM,P,PA,PE,SG)", other="25%", units=["kg"]),
    HtsNumber(htsno="0901.21.0040", description="Coffee, roasted, not decaffeinated", general="Free",
              special="Free (A+,AU,BH,CL,CO,D,E,IL,JO,KR,MA,MX,OM,P,PA,PE,SG)", other="20%", units=["kg"]),
    HtsNumber(htsno="3304.99.5000", description="Beauty or make-up preparations and preparations for the care of the skin: other",
              general="Free", special="Free (A+,AU,BH,CL,CO,D,E,IL,JO,KR,MA,MX,OM,P,PA,PE,SG)", other="75%", units=["kg"]),
    HtsNumber(htsno="3926.90.9989", description="Other articles of plastics and articles of other materials: other",
              general="5.3%", special="Free (A+,AU,BH,CL,CO,D,E,IL,JO,KR,MA,MX,OM,P,PA,PE,SG)", other="80%", units=["kg"]),
    HtsNumber(htsno="6109.10.0012", description="T-shirts, singlets and other vests, of cotton: men's",
              general="16.5%", special="Free (A+,AU,BH,CL,CO,D,E,IL,JO,KR,MA,MX,OM,P,PA,PE,SG)", other="45%", units=["doz", "kg"]),
    HtsNumber(htsno="6403.99.9065", description="Footwear with outer soles of rubber, plastics or leather and uppers of leather: other",
              general="8.5%", special="Free (A+,AU,BH,CL,CO,D,E,IL,JO,KR,MA,MX,OM,P,PA,PE,SG)", other="35%", units=["prs"]),
    HtsNumber(htsno="7208.51.0030", description="Flat-rolled products of iron or nonalloy steel, hot-rolled, of a thickness exceeding 10 mm",
              general="Free", special="Free (A,AU,BH,CL,CO,D,E,IL,JO,KR,MA,MX,OM,P,PA,PE,SG)", other="25%", units=["kg"]),
    HtsNumber(htsno="7308.90.9590", description="Other structures and parts of structures of iron or steel",
              general="Free", special="Free (A,AU,BH,CL,CO,D,E,IL,JO,KR,MA,MX,OM,P,PA,PE,SG)", other="35%", units=["kg"]),
    HtsNumber(htsno="7604.21.0010", description="Aluminium profiles, hollow", general="Free",
              special="Free (A+,AU,BH,CL,CO,D,E,IL,JO,KR,MA,MX,OM,P,PA,PE,SG)", other="25%", units=["kg"]),
    HtsNumber(htsno="8471.30.0100", description="Portable automatic data processing machines weighing not more than 10 kg",
              general="Free", special="Free (A+,AU,BH,CL,CO,D,E,IL,JO,KR,MA,MX,OM,P,PA,PE,SG)", other="35%", units=["No."]),
    HtsNumber(htsno="8501.31.4000", description="DC motors of an output not exceeding 750 W: other",
              general="2.8%", special="Free (A+,AU,BH,CL,CO,D,E,IL,JO,KR,MA,MX,OM,P,PA,PE,SG)", other="35%", units=["No."]),
    HtsNumber(htsno="8517.62.0090", description="Machines for the reception, conversion and transmission or regeneration of voice, images or other data: other",
              general="Free", special="Free (A+,AU,BH,CL,CO,D,E,IL,JO,KR,MA,MX,OM,P,PA,PE,SG)", other="35%", units=["No."]),
    HtsNumber(htsno="8541.43.0010", description="Photosensitive semiconductor devices: solar cells assembled in modules or made up into panels",
              general="8.35%", special="Free (A+,AU,BH,CL,CO,D,E,IL,JO,KR,MA,MX,OM,P,PA,PE,SG)", other="35%", units=["No."]),
    HtsNumber(htsno="8708.29.5060", description="Other parts and accessories of bodies for motor vehicles",
              general="2.5%", special="Free (A+,AU,BH,CL,CO,D,E,IL,JO,KR,MA,MX,OM,P,PA,PE,SG)", other="35%", units=["kg", "No."]),
    HtsNumber(htsno="9403.60.8081", description="Other wooden furniture", general="Free",
              special="Free (A+,AU,BH,CL,CO,D,E,IL,JO,KR,MA,MX,OM,P,PA,PE,SG)", other="40%", units=["No."]),
    HtsNumber(htsno="9903.01.20", description="IEEPA tariff programme: additional duty on articles of listed countries",
              general="10%", special="None", other="10%", units=[]),
    HtsNumber(htsno="9903.80.01", description="Section 232 additional duty on aluminium articles",
              general="25%", special="None", other="25%", units=[]),
    HtsNumber(htsno="9903.85.02", description="Section 232 additional duty on steel articles",
              general="25%", special="None", other="25%", units=[]),
    HtsNumber(htsno="9903.88.03", description="Section 301 additional duty on List 1 articles",
              general="25%", special="None", other="25%", units=[]),
]

ADCVD_SEED = [
    AdcvdCase(case_number="A-570-979", case_type_qualifier="A", country_code="CN",
              commodity="Crystalline silicon photovoltaic cells and modules",
              ad_valorem_rate=0.0, specific_rate=0.0, all_others_rate=0.0,
              effective_from="2022-12-01", effective_to=None, suspension_active=True,
              hts_numbers=["8541.43.0010"]),
    AdcvdCase(case_number="C-570-980", case_type_qualifier="A", country_code="CN",
              commodity="Crystalline silicon photovoltaic cells and modules",
              ad_valorem_rate=0.0, specific_rate=0.0, all_others_rate=0.1524,
              effective_from="2022-12-01", effective_to=None, suspension_active=True,
              hts_numbers=["8541.43.0010"]),
    AdcvdCase(case_number="A-570-046", case_type_qualifier="A", country_code="CN",
              commodity="Steel wire garment hangers",
              ad_valorem_rate=0.1185, specific_rate=0.0, all_others_rate=0.1185,
              effective_from="2020-01-01", effective_to=None, suspension_active=False,
              hts_numbers=["7326.20.0020"]),
    AdcvdCase(case_number="A-533-898", case_type_qualifier="A", country_code="IN",
              commodity="Certain hot-rolled carbon steel flat products",
              ad_valorem_rate=0.0, specific_rate=0.0, all_others_rate=0.048,
              effective_from="2021-06-01", effective_to=None, suspension_active=False,
              hts_numbers=["7208.51.0030"]),
    AdcvdCase(case_number="C-533-899", case_type_qualifier="A", country_code="IN",
              commodity="Certain hot-rolled carbon steel flat products",
              ad_valorem_rate=0.0, specific_rate=0.0, all_others_rate=0.0361,
              effective_from="2021-06-01", effective_to=None, suspension_active=False,
              hts_numbers=["7208.51.0030"]),
]

CSMS_SEED = [
    CsmsMessage(
        csms_number="69813688",
        title="Update to Ocean CAMIR Export Manifest \u2013 Input to Customs and Border Protection Implementation Guide (IG)",
        published_at="2026-02-11",
        category="system",
        body="CBP has published an updated Ocean CAMIR Export Manifest Implementation Guide. Filers should review the revised record layouts before the next certification cycle.",
        affected_programs=[],
        action_required=False,
    ),
    CsmsMessage(
        csms_number="25-000742",
        title="Section 232 Aluminium Derivative Articles \u2013 Additional Duty Rate Increase",
        published_at="2026-01-15",
        category="tariff_program",
        body="Effective with entries filed on or after 1 February 2026, aluminium derivative articles listed in Chapter 99 subheading 9903.80.02 are subject to an increased additional duty. Filers must transmit the Chapter 99 remedy number with the 50-record for affected lines.",
        affected_programs=["9903.80.01", "9903.80.02"],
        action_required=True,
    ),
    CsmsMessage(
        csms_number="25-000810",
        title="ACE Deployment: Entry Summary Create/Update Product Exclusion Identifier Validation",
        published_at="2026-02-02",
        category="entry_summary",
        body="ACE now validates the 54-record product exclusion identifier against the importer of record on the entry summary. Invalid or mismatched identifiers return condition codes 776 and 780.",
        affected_programs=["9903.88.03"],
        action_required=True,
    ),
]


def _default_hts() -> Dict[str, HtsNumber]:
    """Build the shipped HTSUS table keyed by published number."""
    return {row.htsno: row for row in HTS_SEED}


def _default_adcvd() -> Dict[str, AdcvdCase]:
    """Build the seeded AD/CVD case table keyed by Commerce case number."""
    return {row.case_number: row for row in ADCVD_SEED}


def _default_csms() -> Dict[str, CsmsMessage]:
    """Build the seeded CSMS feed keyed by message number."""
    return {row.csms_number: row for row in CSMS_SEED}


# ---------------------------------------------------------------------------
# Sanction fixture. ``Importer.sanctioned`` is a read-only CBP flag, so the only
# way the desk reaches a sanctioned importer of record is through seed/authored
# data. This fixture carries a sanctioned importer whose periodic monthly
# statement was generated before the sanction was posted, which is exactly the
# state ACE condition 337 governs: PMS is blocked, daily payment is not. The
# shipped counters start above these identifiers so a generated record can never
# collide with the fixture.
# ---------------------------------------------------------------------------

SANCTIONED_IMPORTER_NUMBER = "941177650"
SANCTIONED_BOND_ID = "CB-900001"
SANCTIONED_ENTRY_NUMBER = "ABC7654321-8"
SANCTIONED_STATEMENT_NUMBER = "STMT-PMS-2026-02"


def _default_importers() -> Dict[str, Importer]:
    """Build the seeded 5106 importer records, including the sanction fixture."""
    return {
        SANCTIONED_IMPORTER_NUMBER: Importer(
            importer_number=SANCTIONED_IMPORTER_NUMBER,
            importer_name="Meridian Global Trading, Inc.",
            dba_name="Meridian Global",
            address_line="1200 Harbour Street",
            city="Los Angeles",
            state="CA",
            postal_code="90021",
            country_code="US",
            contact_email="brokerage@meridian.example",
            importer_type="corporation",
            sanctioned=True,
            bond_id=SANCTIONED_BOND_ID,
            status="active",
        )
    }


def _default_bonds() -> Dict[str, Bond]:
    """Build the seeded customs bonds, including the sanction fixture's bond."""
    return {
        SANCTIONED_BOND_ID: Bond(
            bond_id=SANCTIONED_BOND_ID,
            importer_number=SANCTIONED_IMPORTER_NUMBER,
            bond_type_code="8",
            surety_code="SUR",
            bond_amount_usd=250000.0,
            coverage_basis_usd=25000.0,
            effective_date="2025-01-01",
            expiration_date="2027-12-31",
            riders=["reconciliation"],
            surety_status="on_file",
        )
    }


def _default_entries() -> Dict[str, Entry]:
    """Build the seeded entry summaries, including the sanction fixture's entry."""
    entry_date = date(2026, 2, 3)
    return {
        SANCTIONED_ENTRY_NUMBER: Entry(
            entry_number=SANCTIONED_ENTRY_NUMBER,
            entry_type_code="01",
            port_of_entry="2704",
            entry_date=entry_date.isoformat(),
            importer_number=SANCTIONED_IMPORTER_NUMBER,
            bond_id=SANCTIONED_BOND_ID,
            status="accepted",
            entry_summary_deadline="2026-02-17",
            filed_within_deadline=True,
            submitted_at="2026-02-05T15:00:00Z",
            accepted_at="2026-02-05T15:00:00Z",
            scheduled_liquidation_date=(entry_date + timedelta(days=314)).isoformat(),
            deemed_liquidation_date=date(2027, 2, 3).isoformat(),
            statement=StatementLink(
                statement_type="periodic_monthly", statement_month="2026-02"
            ),
        )
    }


def _default_statements() -> Dict[str, Statement]:
    """Build the seeded statements, including the sanction fixture's PMS."""
    return {
        SANCTIONED_STATEMENT_NUMBER: Statement(
            statement_number=SANCTIONED_STATEMENT_NUMBER,
            statement_type="periodic_monthly",
            statement_month="2026-02",
            preliminary_print_date="2026-03-11",
            due_date="2026-03-20",
            status="open",
            entry_numbers=[SANCTIONED_ENTRY_NUMBER],
        )
    }


class CustomsEntryFilingDeskState(BaseModel):
    """Complete state of the customs entry filing desk."""

    current_time: str = Field(default="2026-03-05T09:00:00Z", description="Current time as an ISO-8601 string; the desk clock")

    desk_profile: DeskProfile = Field(default_factory=DeskProfile, description="The broker's ABI filing identity")
    importers: Dict[str, Importer] = Field(default_factory=_default_importers, description="Importer of record records keyed by importer number")
    bonds: Dict[str, Bond] = Field(default_factory=_default_bonds, description="Customs bonds keyed by bond identifier")
    shipments: Dict[str, Shipment] = Field(default_factory=dict, description="Arriving shipments keyed by shipment identifier")
    isf_filings: Dict[str, IsfFiling] = Field(default_factory=dict, description="Importer Security Filings keyed by ISF number")
    entries: Dict[str, Entry] = Field(default_factory=_default_entries, description="Entry summaries keyed by entry number")
    entry_lines: Dict[str, EntryLine] = Field(default_factory=dict, description="7501 line items keyed by entry number and line number")
    adcvd_cases: Dict[str, AdcvdCase] = Field(default_factory=_default_adcvd, description="Commerce AD/CVD cases keyed by case number")
    pscs: Dict[str, Psc] = Field(default_factory=dict, description="Post Summary Corrections keyed by PSC identifier")
    liquidations: Dict[str, Liquidation] = Field(default_factory=dict, description="Liquidation records keyed by liquidation identifier")
    protests: Dict[str, Protest] = Field(default_factory=dict, description="Protests keyed by protest identifier")
    drawback_claims: Dict[str, DrawbackClaim] = Field(default_factory=dict, description="Drawback claims keyed by claim identifier")
    statements: Dict[str, Statement] = Field(default_factory=_default_statements, description="Daily and periodic monthly statements keyed by statement number")
    csms_messages: Dict[str, CsmsMessage] = Field(default_factory=_default_csms, description="CBP CSMS messages keyed by message number")
    hts_numbers: Dict[str, HtsNumber] = Field(default_factory=_default_hts, description="HTSUS classification records keyed by published number")

    entry_serial_counter: int = Field(default=7654322, ge=1, description="Next 7-digit entry serial to allocate")
    isf_counter: int = Field(default=471, ge=1, description="Next ISF transaction sequence number to allocate")
    psc_counter: int = Field(default=312, ge=1, description="Next PSC sequence number to allocate")
    protest_counter: int = Field(default=144, ge=1, description="Next protest sequence number to allocate")
    drawback_counter: int = Field(default=918, ge=1, description="Next drawback claim sequence number to allocate")
    bond_counter: int = Field(default=900002, ge=1, description="Next bond sequence number to allocate")
    shipment_counter: int = Field(default=417, ge=1, description="Next shipment sequence number to allocate")
    liquidation_counter: int = Field(default=1, ge=1, description="Next liquidation sequence number to allocate")


DATABASE_SCHEMA = [
    ConditionCode,
    DeskProfile,
    Importer,
    Bond,
    Shipment,
    Party,
    IsfFiling,
    LineCharges,
    FeePair,
    PgaRecord,
    AdditionalDeclaration,
    EntryLine,
    EntryTotals,
    StatementLink,
    Entry,
    AdcvdCase,
    LineChange,
    Psc,
    Liquidation,
    Protest,
    DrawbackClaim,
    Statement,
    CsmsMessage,
    HtsNumber,
    CustomsEntryFilingDeskState,
]


# ---------------------------------------------------------------------------
# Authoring policy and domain validator
# ---------------------------------------------------------------------------

AUTHORING_POLICY = {
    "seed": [
        "/desk_profile",
        "/importers",
        "/bonds",
        "/shipments",
        "/isf_filings",
        "/entries",
        "/entry_lines",
        "/adcvd_cases",
        "/pscs",
        "/liquidations",
        "/protests",
        "/drawback_claims",
        "/statements",
        "/csms_messages",
        "/hts_numbers",
    ],
    "advance": [
        "/current_time",
        "/liquidations",
        "/csms_messages",
    ],
    "protected": [
        "/desk_profile/filer_code",
        "/desk_profile/broker_license_number",
    ],
    "collections": {
        "/importers": {"key": "importer_number"},
        "/bonds": {"key": "bond_id", "counter": "/bond_counter", "counter_prefix": "CB-",
                   "counter_base": 10, "counter_offset": 1},
        "/shipments": {"key": "shipment_id", "counter": "/shipment_counter",
                       "counter_pattern": r"^SHP-\d{4}-(\d{4})$", "counter_base": 10, "counter_offset": 1},
        "/isf_filings": {"key": "isf_number", "counter": "/isf_counter", "counter_prefix": "ISF-ABC-",
                         "counter_base": 10, "counter_offset": 1},
        "/entries": {"key": "entry_number", "counter": "/entry_serial_counter",
                     "counter_pattern": r"^ABC(\d{7})-\d$", "counter_base": 10, "counter_offset": 1},
        "/entry_lines": {"key": "line_item_identifier"},
        "/pscs": {"key": "psc_id", "counter": "/psc_counter",
                  "counter_pattern": r"^PSC-\d{4}-(\d{6})$", "counter_base": 10, "counter_offset": 1},
        "/liquidations": {"key": "liquidation_id", "counter": "/liquidation_counter",
                          "counter_pattern": r"^LIQ-(\d{6})$", "counter_base": 10, "counter_offset": 1},
        "/protests": {"key": "protest_id", "counter": "/protest_counter",
                      "counter_pattern": r"^PRO-\d{4}-(\d{6})$", "counter_base": 10, "counter_offset": 1},
        "/drawback_claims": {"key": "claim_id", "counter": "/drawback_counter",
                             "counter_pattern": r"^DBK-\d{4}-(\d{6})$", "counter_base": 10, "counter_offset": 1},
        "/statements": {"key": "statement_number"},
        "/adcvd_cases": {"key": "case_number"},
        "/hts_numbers": {"key": "htsno"},
        "/csms_messages": {"key": "csms_number"},
    },
}

_KEYED_COLLECTIONS = {
    "/importers": "importer_number",
    "/bonds": "bond_id",
    "/shipments": "shipment_id",
    "/isf_filings": "isf_number",
    "/entries": "entry_number",
    "/pscs": "psc_id",
    "/liquidations": "liquidation_id",
    "/protests": "protest_id",
    "/drawback_claims": "claim_id",
    "/statements": "statement_number",
    "/adcvd_cases": "case_number",
    "/hts_numbers": "htsno",
    "/csms_messages": "csms_number",
}

COMMITTED_COLLECTIONS = [
    "importers", "bonds", "shipments", "isf_filings", "entries", "entry_lines",
    "pscs", "protests", "drawback_claims", "statements",
]


def _coll(state: dict, name: str) -> dict:
    """Return a collection from a raw state dict, tolerating a missing key."""
    value = state.get(name)
    if isinstance(value, dict):
        return value
    return {}


def _digits(value: str) -> str:
    """Strip every non-digit character from a tariff-style identifier."""
    return re.sub(r"\D", "", str(value))


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Validate a proposed authored state against the desk's domain invariants.

    Args:
        before: The state before the authored edit.
        after: The proposed state after the authored edit.
        mode: The authoring mode, ``seed`` or ``advance``.

    Raises:
        ValueError: When identifiers, links, identity copies, committed history or
            domain effects are inconsistent. Inputs are never mutated.
    """
    if not isinstance(after, dict):
        raise ValueError("authored state must be a mapping")

    # 1. Row identity: a collection key must equal the row's own identifier field.
    for pointer, id_field in sorted(_KEYED_COLLECTIONS.items()):
        coll = _coll(after, pointer.lstrip("/"))
        for key in sorted(coll):
            row = coll[key]
            if not isinstance(row, dict):
                raise ValueError(f"{pointer}[{key}] is not an object")
            if str(row.get(id_field, "")) != str(key):
                raise ValueError(
                    f"{pointer}[{key}] has conflicting identity copy in '{id_field}'"
                )

    importers = _coll(after, "importers")
    bonds = _coll(after, "bonds")
    shipments = _coll(after, "shipments")
    entries = _coll(after, "entries")
    lines = _coll(after, "entry_lines")
    isfs = _coll(after, "isf_filings")
    pscs = _coll(after, "pscs")
    liquidations = _coll(after, "liquidations")
    protests = _coll(after, "protests")
    claims = _coll(after, "drawback_claims")
    statements = _coll(after, "statements")

    bol_owner: Dict[str, str] = {}
    for key in sorted(shipments):
        bol = str(shipments[key].get("bill_of_lading", ""))
        if bol:
            if bol in bol_owner:
                raise ValueError(f"duplicate bill of lading {bol}")
            bol_owner[bol] = key

    # 2. Referential integrity of every foreign key.
    for key in sorted(bonds):
        owner = str(bonds[key].get("importer_number", ""))
        if owner and owner not in importers:
            raise ValueError(f"bond {key} references unknown importer {owner}")
    for key in sorted(importers):
        bid = importers[key].get("bond_id")
        if bid:
            if bid not in bonds:
                raise ValueError(f"importer {key} references unknown bond {bid}")
            if str(bonds[bid].get("importer_number", "")) != str(key):
                raise ValueError(f"bond {bid} is not the bond of importer {key}")
    for key in sorted(entries):
        entry = entries[key]
        imp = str(entry.get("importer_number", ""))
        if imp and imp not in importers:
            raise ValueError(f"entry {key} references unknown importer {imp}")
        bid = entry.get("bond_id")
        if bid and bid not in bonds:
            raise ValueError(f"entry {key} references unknown bond {bid}")
        ship = entry.get("shipment_id")
        if ship and ship not in shipments:
            raise ValueError(f"entry {key} references unknown shipment {ship}")
    for key in sorted(lines):
        entry_number = str(lines[key].get("entry_number", ""))
        if entry_number and entry_number not in entries:
            raise ValueError(f"entry line {key} references unknown entry {entry_number}")
    for key in sorted(isfs):
        bol = str(isfs[key].get("bill_of_lading", ""))
        if bol and bol not in bol_owner:
            raise ValueError(f"ISF {key} references unknown bill of lading {bol}")
    for key in sorted(pscs):
        if str(pscs[key].get("entry_number", "")) not in entries:
            raise ValueError(f"PSC {key} references unknown entry")
    for key in sorted(liquidations):
        if str(liquidations[key].get("entry_number", "")) not in entries:
            raise ValueError(f"liquidation {key} references unknown entry")
    for key in sorted(protests):
        entry_number = str(protests[key].get("entry_number", ""))
        if entry_number not in entries:
            raise ValueError(f"protest {key} references unknown entry")
        if not any(str(row.get("entry_number", "")) == entry_number for row in liquidations.values()):
            raise ValueError(f"protest {key} has no liquidation record")
    for key in sorted(claims):
        if str(claims[key].get("import_entry_number", "")) not in entries:
            raise ValueError(f"drawback claim {key} references unknown import entry")
    for key in sorted(statements):
        for entry_number in statements[key].get("entry_numbers", []) or []:
            if entry_number not in entries:
                raise ValueError(f"statement {key} references unknown entry {entry_number}")

    # 3. Completeness of domain effects already recorded.
    for key in sorted(liquidations):
        row = liquidations[key]
        if str(row.get("outcome", "pending")) != "pending":
            if not row.get("liquidation_date") or row.get("liquidated_duty_usd") is None:
                raise ValueError(f"liquidation {key} is complete but lacks a date or duty")
    for key in sorted(isfs):
        if str(isfs[key].get("status", "draft")) in ("accepted", "accepted_late", "updated"):
            if not isfs[key].get("filed_at"):
                raise ValueError(f"ISF {key} is accepted but has no filed_at timestamp")
    for key in sorted(statements):
        if str(statements[key].get("status", "open")) in ("paid", "paid_late"):
            if float(statements[key].get("paid_amount_usd", 0.0) or 0.0) <= 0.0:
                raise ValueError(f"statement {key} is settled but records no payment")

    # 4. Advance may write external effects only; committed history is immutable.
    if str(mode) == "advance":
        for name in COMMITTED_COLLECTIONS:
            if _coll(before, name) != _coll(after, name):
                raise ValueError(f"advance may not rewrite committed history in '{name}'")
        before_liq_keys = set(_coll(before, "liquidations").keys())
        after_liq_keys = set(liquidations.keys())
        if not before_liq_keys.issubset(after_liq_keys):
            raise ValueError("advance may not delete committed liquidation records")


# ---------------------------------------------------------------------------
# Environment
# ---------------------------------------------------------------------------


class CustomsEntryFilingDesk:
    """The broker's ACE/ABI entry filing and post-entry compliance desk."""

    def __init__(self, config: dict):
        """Initialise the desk; all state lives in ``self.config``."""
        self.config = CustomsEntryFilingDeskState(**config)

    # -- private helpers ---------------------------------------------------

    def _now(self) -> str:
        """Return the desk clock as an ISO-8601 timestamp string."""
        raw = str(self.config.current_time or "")
        if len(raw) == 10:
            return raw + "T00:00:00Z"
        return raw

    def _today(self) -> date:
        """Return the desk clock's calendar date."""
        raw = str(self.config.current_time or "")[:10]
        try:
            return date.fromisoformat(raw)
        except ValueError:
            return date(2026, 3, 5)

    @staticmethod
    def _parse_date(value) -> Optional[date]:
        """Parse an ISO date or timestamp string, returning None on failure."""
        if not value:
            return None
        text = str(value)[:10]
        try:
            return date.fromisoformat(text)
        except ValueError:
            return None

    @staticmethod
    def _finite_number(value) -> Optional[float]:
        """Coerce a JSON scalar to a finite float, or None when it is malformed."""
        try:
            parsed = float(value)
        except (TypeError, ValueError):
            return None
        if parsed != parsed or parsed in (float("inf"), float("-inf")):
            return None
        return parsed

    @staticmethod
    def _plus_days(start: date, days: int) -> date:
        """Add calendar days to a date."""
        return start + timedelta(days=days)

    @staticmethod
    def _plus_years(start: date, years: int) -> date:
        """Add years to a date, clamping 29 February to 28 February."""
        try:
            return start.replace(year=start.year + years)
        except ValueError:
            return start.replace(year=start.year + years, day=28)

    @staticmethod
    def _add_working_days(start: date, count: int) -> date:
        """Advance a date by a number of Monday-to-Friday working days."""
        current = start
        added = 0
        while added < count:
            current = current + timedelta(days=1)
            if current.weekday() < 5:
                added += 1
        return current

    @staticmethod
    def _business_day_of_month(year: int, month: int, ordinal: int) -> date:
        """Return the nth working day of a month."""
        current = date(year, month, 1)
        seen = 0
        while True:
            if current.weekday() < 5:
                seen += 1
                if seen == ordinal:
                    return current
            current = current + timedelta(days=1)

    @staticmethod
    def _next_month(year: int, month: int) -> tuple:
        """Return the year and month following the given one."""
        if month == 12:
            return year + 1, 1
        return year, month + 1

    def _fee_table(self, on_date: str) -> Dict[str, float]:
        """Return the user-fee table in force for a date (bands switch 1 October)."""
        parsed = self._parse_date(on_date)
        if parsed is None:
            parsed = self._today()
        fiscal_year = parsed.year + 1 if parsed.month >= 10 else parsed.year
        table = FEE_TABLES.get(fiscal_year)
        if table is None:
            table = FEE_TABLES.get(
                int(self.config.desk_profile.fiscal_year), FEE_TABLES[DEFAULT_FISCAL_YEAR]
            )
        return table

    @staticmethod
    def _make_condition(code: str, line_number: Optional[int] = None) -> ConditionCode:
        """Build a ConditionCode from the published error dictionary."""
        details = CONDITION_DETAILS.get(code, ["fatal", code, None])
        return ConditionCode(
            condition_code=code,
            severity=details[0],
            narrative_text=details[1],
            explanation=details[2],
            line_number=line_number,
        )

    @staticmethod
    def _cond_dict(code: str, line_number: Optional[int] = None) -> dict:
        """Build a plain condition dictionary for a tool response."""
        return CustomsEntryFilingDesk._make_condition(code, line_number).model_dump()

    def _find_hts(self, hts_number: str) -> Optional[HtsNumber]:
        """Resolve an HTSUS number to its record, allowing shorter prefixes."""
        if not hts_number:
            return None
        wanted = _digits(hts_number)
        if not wanted:
            return None
        for key in sorted(self.config.hts_numbers):
            if _digits(key) == wanted:
                return self.config.hts_numbers[key]
        for key in sorted(self.config.hts_numbers):
            if _digits(key).startswith(wanted):
                return self.config.hts_numbers[key]
        return None

    @staticmethod
    def _parse_general_rate(text: str) -> Optional[float]:
        """Parse a Column 1 general rate string into a value fraction, if ad valorem."""
        if not text:
            return None
        cleaned = str(text).strip().lower()
        if cleaned in ("free", "free.", "none"):
            return 0.0
        if cleaned.endswith("%"):
            try:
                return float(cleaned[:-1]) / 100.0
            except ValueError:
                return None
        return None

    def _parse_rate_type(self, text: str) -> str:
        """Classify a published rate string as ad_valorem or free."""
        parsed = self._parse_general_rate(text)
        if parsed == 0.0:
            return "free"
        if parsed is not None:
            return "ad_valorem"
        return "ad_valorem"

    def _entry_lines(self, entry_number: str) -> List[EntryLine]:
        """Return the lines of an entry in deterministic line order."""
        rows = [
            row for row in self.config.entry_lines.values() if row.entry_number == entry_number
        ]
        rows.sort(key=lambda row: (row.line_number, row.line_item_identifier))
        return rows

    def _entry_pscs(self, entry_number: str) -> List[Psc]:
        """Return the PSC history of an entry in deterministic order."""
        rows = [row for row in self.config.pscs.values() if row.entry_number == entry_number]
        rows.sort(key=lambda row: (row.filed_at, row.psc_id))
        return rows

    def _quote_pair(self, text: str) -> tuple:
        """Split a party dictionary into a name and address pair."""
        if text is None:
            return None
        if isinstance(text, str):
            return (text, "")
        if isinstance(text, dict):
            return (str(text.get("name", "")), str(text.get("address", "")))
        return None

    @staticmethod
    def _party_dict(party: Party) -> dict:
        """Render a party model as a plain dictionary."""
        return {"name": party.name, "address": party.address}

    def _line_duty(self, line: EntryLine) -> float:
        """Recompute the duty of a line from its data and current HTS rate."""
        if line.duty_rate_type == "free":
            return 0.0
        if line.duty_rate_type == "specific":
            return round(line.duty_rate * line.net_quantity, 2)
        if line.duty_rate_type == "compound":
            base = line.entered_value_usd * line.duty_rate
            return round(base + line.duty_rate * line.net_quantity, 2)
        rate = line.duty_rate
        if line.rate_source == "hts":
            record = self._find_hts(line.hts_number)
            if record is not None:
                parsed = self._parse_general_rate(record.general)
                if parsed is not None:
                    rate = parsed
        return round(line.entered_value_usd * rate, 2)

    def _line_in_remedy_scope(self, hts_number: str) -> bool:
        """Return whether a tariff number falls in a Section 232 remedy chapter."""
        digits = _digits(hts_number)
        return len(digits) >= 2 and digits[:2] in REMARK_SCOPE_PREFIXES

    def _matching_cases(self, hts_number: str, country: str) -> List[AdcvdCase]:
        """Return the AD/CVD cases matching a tariff number and country."""
        wanted = _digits(hts_number)
        matches = []
        for key in sorted(self.config.adcvd_cases):
            case = self.config.adcvd_cases[key]
            if country and case.country_code and case.country_code != country:
                continue
            if not wanted:
                matches.append(case)
                continue
            for scope in case.hts_numbers:
                if _digits(scope) == wanted or _digits(scope).startswith(wanted) or wanted.startswith(_digits(scope)):
                    matches.append(case)
                    break
        return matches

    def _entry_conditions(self, entry: Entry):
        """Return the ACE conditions for an entry and the recomputed line duties."""
        conditions: List[ConditionCode] = []
        computed: Dict[str, float] = {}
        lines = self._entry_lines(entry.entry_number)

        if entry.port_of_entry and entry.port_of_entry not in ACTIVE_PORTS:
            conditions.append(self._make_condition("B78"))

        for line in lines:
            duty = self._line_duty(line)
            computed[line.line_item_identifier] = duty
            if abs(round(line.estimated_duty_usd - duty, 2)) > 2.99:
                conditions.append(self._make_condition("624", line.line_number))

            computed_other = round(sum(pair.amount_usd for pair in line.fee_pairs), 2)
            if line.other_revenue and abs(round(line.other_revenue - computed_other, 2)) > 3.00:
                conditions.append(self._make_condition("669", line.line_number))
            if _digits(line.hts_number)[:4] in AMS_FEE_HTS_PREFIXES and not line.fee_pairs:
                conditions.append(self._make_condition("657", line.line_number))

            declaration = line.importer_additional_declaration
            exclusion = declaration.product_exclusion_id if declaration else None
            if self._line_in_remedy_scope(line.hts_number):
                if line.hts_remedy_number and exclusion:
                    conditions.append(self._make_condition("772", line.line_number))
                elif not line.hts_remedy_number and not exclusion:
                    conditions.append(self._make_condition("771", line.line_number))
            if exclusion:
                if exclusion not in KNOWN_PRODUCT_EXCLUSIONS:
                    conditions.append(self._make_condition("776", line.line_number))
                elif (
                    declaration is not None
                    and declaration.importer_of_record_number
                    and declaration.importer_of_record_number != entry.importer_number
                ):
                    conditions.append(self._make_condition("780", line.line_number))

            if line.ad_cvd_case_number:
                case = self.config.adcvd_cases.get(line.ad_cvd_case_number)
                if case is not None and case.hts_numbers:
                    in_scope = any(
                        _digits(scope) == _digits(line.hts_number)
                        or _digits(line.hts_number).startswith(_digits(scope))
                        for scope in case.hts_numbers
                    )
                    if not in_scope:
                        conditions.append(self._make_condition("548", line.line_number))
            elif self._matching_cases(line.hts_number, line.country_of_origin):
                conditions.append(self._make_condition("465", line.line_number))

        if entry.entry_type_code in ADCVD_ENTRY_TYPES:
            if not any(line.ad_cvd_case_number for line in lines):
                conditions.append(self._make_condition("706"))

        return conditions, computed

    def _totals_for(self, entry: Entry, lines: List[EntryLine], computed: Dict[str, float]) -> EntryTotals:
        """Compute the entry totals from the lines and the fiscal-year fee table."""
        entered = round(sum(line.entered_value_usd for line in lines), 2)
        duty = round(sum(computed.get(line.line_item_identifier, 0.0) for line in lines), 2)
        ad_cvd = round(sum(line.ad_cvd_duty_usd for line in lines), 2)
        other = round(sum(line.other_revenue for line in lines), 2)
        table = self._fee_table(entry.entry_date)
        if entry.entry_type_code in INFORMAL_ENTRY_TYPES:
            mpf = round(float(table["informal_entry_fee_usd"]), 2)
        else:
            mpf = entered * float(table["mpf_rate"])
            mpf = min(max(mpf, float(table["mpf_min_usd"])), float(table["mpf_max_usd"]))
            mpf = round(mpf, 2)
        hmf = 0.0
        shipment = self.config.shipments.get(entry.shipment_id) if entry.shipment_id else None
        if shipment is not None and shipment.mode_of_transportation in ("10", "11"):
            hmf = round(entered * float(table["hmf_rate"]), 2)
        net = round(duty + mpf + hmf + ad_cvd + other, 2)
        return EntryTotals(
            entered_value_usd=entered,
            duty_usd=duty,
            merchandise_processing_fee_usd=mpf,
            harbor_maintenance_fee_usd=hmf,
            ad_cvd_deposit_usd=ad_cvd,
            other_revenue_usd=other,
            net_amount_due_usd=net,
        )

    def _line_view(self, line: EntryLine) -> dict:
        """Render a line as a plain dictionary."""
        return {
            "line_number": line.line_number,
            "hts_number": line.hts_number,
            "hts_remedy_number": line.hts_remedy_number,
            "description": line.description,
            "country_of_origin": line.country_of_origin,
            "country_of_export": line.country_of_export,
            "entered_value_usd": line.entered_value_usd,
            "net_quantity": line.net_quantity,
            "unit_of_measure": line.unit_of_measure,
            "duty_rate_type": line.duty_rate_type,
            "duty_rate": line.duty_rate,
            "estimated_duty_usd": line.estimated_duty_usd,
            "computed_duty_usd": line.computed_duty_usd,
            "ad_cvd_case_number": line.ad_cvd_case_number,
            "ad_cvd_duty_usd": line.ad_cvd_duty_usd,
            "other_revenue": line.other_revenue,
        }

    def _bond_view(self, bond: Optional[Bond]) -> Optional[dict]:
        """Render a bond as a plain dictionary."""
        if bond is None:
            return None
        return bond.model_dump()

    def _entry_view(self, entry: Entry) -> dict:
        """Render an entry with its lines, bond summary and PSC history."""
        bond = self.config.bonds.get(entry.bond_id) if entry.bond_id else None
        payload = {
            "entry_number": entry.entry_number,
            "entry_type_code": entry.entry_type_code,
            "port_of_entry": entry.port_of_entry,
            "entry_date": entry.entry_date,
            "date_of_importation": entry.date_of_importation,
            "estimated_entry_date": entry.estimated_entry_date,
            "importer_number": entry.importer_number,
            "shipment_id": entry.shipment_id,
            "carrier_scac": entry.carrier_scac,
            "voyage": entry.voyage,
            "status": entry.status,
            "entry_summary_deadline": entry.entry_summary_deadline,
            "filed_within_deadline": entry.filed_within_deadline,
            "liquidated_damages_usd": entry.liquidated_damages_usd,
            "bond": self._bond_view(bond),
            "totals": entry.totals.model_dump(),
            "lines": [self._line_view(line) for line in self._entry_lines(entry.entry_number)],
            "psc_history": [
                {
                    "psc_id": psc.psc_id,
                    "filed_at": psc.filed_at,
                    "status": psc.status,
                    "duty_increase_usd": psc.duty_increase_usd,
                    "duty_decrease_usd": psc.duty_decrease_usd,
                }
                for psc in self._entry_pscs(entry.entry_number)
            ],
            "scheduled_liquidation_date": entry.scheduled_liquidation_date,
            "deemed_liquidation_date": entry.deemed_liquidation_date,
            "submitted_at": entry.submitted_at,
            "accepted_at": entry.accepted_at,
            "statement": entry.statement.model_dump() if entry.statement else None,
            "condition_codes": [row.model_dump() for row in entry.condition_codes],
        }
        return payload

    def _isf_view(self, filing: IsfFiling) -> dict:
        """Render an ISF filing as a plain dictionary."""
        payload = filing.model_dump()
        payload["seller"] = self._party_dict(filing.seller)
        payload["buyer"] = self._party_dict(filing.buyer)
        payload["manufacturer_supplier"] = self._party_dict(filing.manufacturer_supplier)
        payload["ship_to_party"] = self._party_dict(filing.ship_to_party)
        return payload

    def _shipment_view(self, shipment: Shipment) -> dict:
        """Render a shipment as a plain dictionary."""
        return shipment.model_dump()

    def _statement_view(self, statement: Statement) -> dict:
        """Render a statement with its remaining balance."""
        payload = statement.model_dump()
        payload["unpaid_amount_usd"] = self._statement_balance(statement)
        return payload

    @staticmethod
    def _statement_charges(statement: Statement) -> float:
        """Return the total charges carried by a statement."""
        return round(
            statement.total_estimated_duty
            + statement.total_mpf
            + statement.total_hmf
            + statement.total_ad_cvd
            + statement.total_other_revenue,
            2,
        )

    def _statement_balance(self, statement: Statement) -> float:
        """Return the outstanding balance of a statement including interest."""
        balance = self._statement_charges(statement) + statement.interest_usd - statement.paid_amount_usd
        return round(max(balance, 0.0), 2)

    def _liquidation_for(self, entry: Entry, create: bool = True) -> Optional[Liquidation]:
        """Return the stored liquidation record for an entry, creating it when asked."""
        for key in sorted(self.config.liquidations):
            row = self.config.liquidations[key]
            if row.entry_number == entry.entry_number:
                return row
        if not create:
            return None
        row = Liquidation(
            liquidation_id=f"LIQ-{self.config.liquidation_counter:06d}",
            entry_number=entry.entry_number,
            scheduled_liquidation_date=entry.scheduled_liquidation_date,
            deemed_liquidation_date=entry.deemed_liquidation_date,
            absolute_deemed_date=(
                self._plus_years(self._parse_date(entry.entry_date), 4).isoformat()
                if self._parse_date(entry.entry_date) else ""
            ),
        )
        self.config.liquidation_counter += 1
        self.config.liquidations[row.liquidation_id] = row
        return row

    def _materialise_liquidation(self, entry: Entry, create: bool = True) -> Optional[Liquidation]:
        """Advance a liquidation record to the outcome its clocks dictate."""
        record = self._liquidation_for(entry, create=create)
        if record is None:
            return None
        today = self._today()
        entry_date = self._parse_date(entry.entry_date)
        if entry_date is None:
            return record

        record.scheduled_liquidation_date = self._plus_days(entry_date, 314).isoformat()
        record.deemed_liquidation_date = self._plus_years(entry_date, 1).isoformat()
        record.absolute_deemed_date = self._plus_years(entry_date, 4).isoformat()
        record.suspended = record.suspended or entry.status == "suspended"

        if record.outcome != "pending":
            return record

        if entry.status not in (
            "accepted", "filed", "psc_filed", "under_cbp_review", "suspended",
            "liquidated", "deemed_liquidated",
        ):
            return record

        if record.suspended:
            return record

        scheduled = self._parse_date(record.scheduled_liquidation_date)
        if record.extension_months:
            scheduled = self._plus_days(scheduled, 30 * record.extension_months)
        deemed = self._parse_date(record.deemed_liquidation_date)
        absolute = self._parse_date(record.absolute_deemed_date)

        outcome = "pending"
        liquidation_date = None
        if absolute is not None and today >= absolute:
            outcome = "deemed_liquidated"
            liquidation_date = absolute
        elif deemed is not None and today >= deemed:
            outcome = "deemed_liquidated"
            liquidation_date = deemed
        elif scheduled is not None and today >= scheduled:
            outcome = "liquidated"
            liquidation_date = scheduled

        if outcome == "pending":
            return record

        deposited = round(
            entry.totals.duty_usd + entry.totals.ad_cvd_deposit_usd, 2
        )
        record.outcome = outcome
        record.liquidation_date = liquidation_date.isoformat()
        record.estimated_duty_deposited_usd = deposited
        if record.liquidated_duty_usd is None:
            record.liquidated_duty_usd = deposited
        record.net_difference_usd = round(record.liquidated_duty_usd - deposited, 2)
        record.disregarded_under_20 = abs(record.net_difference_usd) < 20.0
        if record.disregarded_under_20:
            record.endorsement = "as entered"
        record.notice_posted_at = self._plus_days(liquidation_date, 2).isoformat()
        record.protest_due_date = self._plus_days(liquidation_date, 180).isoformat()
        record.citations = [
            "19 CFR 159.11(a)",
            "19 CFR 159.12(f)",
            "19 CFR 159.6(a)",
            "19 CFR 159.9(c)(2)",
        ]
        entry.status = outcome
        return record

    def _liquidation_view(self, record: Liquidation) -> dict:
        """Render a liquidation record as a plain dictionary."""
        payload = record.model_dump()
        return payload

    def _deadlines(self, as_of: str) -> List[dict]:
        """Re-derive every statutory deadline as of a date."""
        today = self._parse_date(as_of) or self._today()
        rows: List[dict] = []

        for key in sorted(self.config.shipments):
            shipment = self.config.shipments[key]
            if not shipment.isf_required:
                continue
            due = self._parse_date(shipment.isf_deadline)
            filing = self.config.isf_filings.get(shipment.isf_number) if shipment.isf_number else None
            met = bool(
                filing is not None
                and filing.status in ("accepted", "updated")
                and filing.timely
            )
            if filing is not None and filing.status == "accepted_late":
                met = False
                missed_already = True
            else:
                missed_already = False
            due = due or self._parse_date(shipment.lading_date)
            status = "missed" if missed_already else self._deadline_status(due, met, today)
            rows.append({
                "kind": "isf_filing",
                "subject_type": "shipment",
                "subject_id": shipment.bill_of_lading,
                "due_date": due.isoformat() if due else "",
                "status": status,
                "statutory_basis": "19 CFR 149.2(b)(1)",
                "exposure_usd": 5000.0,
            })

        for key in sorted(self.config.entries):
            entry = self.config.entries[key]
            entry_date = self._parse_date(entry.entry_date)
            if entry_date is None:
                continue
            bond = self.config.bonds.get(entry.bond_id) if entry.bond_id else None
            bond_amount = bond.bond_amount_usd if bond is not None else 0.0
            filed = entry.status in (
                "accepted", "filed", "psc_filed", "under_cbp_review", "suspended",
                "liquidated", "deemed_liquidated",
            )
            met = filed and entry.filed_within_deadline
            exposure = entry.liquidated_damages_usd or bond_amount
            due = self._parse_date(entry.entry_summary_deadline)
            rows.append({
                "kind": "entry_summary_filing",
                "subject_type": "entry",
                "subject_id": entry.entry_number,
                "due_date": due.isoformat() if due else "",
                "status": self._deadline_status(due, met, today),
                "statutory_basis": "19 CFR 142.12(b)",
                "exposure_usd": exposure,
            })

            scheduled = self._parse_date(entry.scheduled_liquidation_date)
            psc_deadline = None
            if scheduled is not None:
                candidates = [self._plus_days(entry_date, 300), self._plus_days(scheduled, -15)]
                psc_deadline = min(candidates)
            psc_met = entry.status in ("liquidated", "deemed_liquidated") or any(
                row.status == "accepted" for row in self._entry_pscs(entry.entry_number)
            )
            rows.append({
                "kind": "psc_window",
                "subject_type": "entry",
                "subject_id": entry.entry_number,
                "due_date": psc_deadline.isoformat() if psc_deadline else "",
                "status": self._deadline_status(psc_deadline, psc_met, today),
                "statutory_basis": "CBP PSC filing window (300 days / 15 days before scheduled liquidation)",
                "exposure_usd": 0.0,
            })

            liquidated = entry.status in ("liquidated", "deemed_liquidated")
            rows.append({
                "kind": "scheduled_liquidation",
                "subject_type": "entry",
                "subject_id": entry.entry_number,
                "due_date": entry.scheduled_liquidation_date,
                "status": self._deadline_status(scheduled, liquidated, today),
                "statutory_basis": "19 U.S.C. 1504(a)",
                "exposure_usd": 0.0,
            })
            rows.append({
                "kind": "deemed_liquidation",
                "subject_type": "entry",
                "subject_id": entry.entry_number,
                "due_date": entry.deemed_liquidation_date,
                "status": self._deadline_status(
                    self._parse_date(entry.deemed_liquidation_date), liquidated, today
                ),
                "statutory_basis": "19 CFR 159.11(a)",
                "exposure_usd": 0.0,
            })
            if liquidated:
                record = self._liquidation_for(entry, create=False)
                due = self._parse_date(record.protest_due_date) if record else None
                protested = any(
                    row.entry_number == entry.entry_number for row in self.config.protests.values()
                )
                rows.append({
                    "kind": "protest",
                    "subject_type": "entry",
                    "subject_id": entry.entry_number,
                    "due_date": due.isoformat() if due else "",
                    "status": self._deadline_status(due, protested, today),
                    "statutory_basis": "19 CFR 159.9(c)(2)",
                    "exposure_usd": 0.0,
                })

        for key in sorted(self.config.drawback_claims):
            claim = self.config.drawback_claims[key]
            due = self._parse_date(claim.claim_due_date)
            met = claim.status in ("transmitted", "accepted", "liquidated")
            rows.append({
                "kind": "drawback",
                "subject_type": "claim",
                "subject_id": claim.claim_id,
                "due_date": due.isoformat() if due else "",
                "status": self._deadline_status(due, met, today),
                "statutory_basis": "19 CFR 190.51",
                "exposure_usd": claim.refund_amount_usd,
            })

        for key in sorted(self.config.statements):
            statement = self.config.statements[key]
            due = self._parse_date(statement.due_date)
            met = statement.status in ("paid", "paid_late")
            rows.append({
                "kind": "statement_payment",
                "subject_type": "statement",
                "subject_id": statement.statement_number,
                "due_date": due.isoformat() if due else "",
                "status": self._deadline_status(due, met, today),
                "statutory_basis": "19 CFR 24.25",
                "exposure_usd": self._statement_balance(statement),
            })

        rows.sort(key=lambda row: (row["due_date"], row["kind"], row["subject_id"]))
        for index, row in enumerate(rows, start=1):
            row["deadline_id"] = f"DL-{index:04d}"
        return rows

    @staticmethod
    def _deadline_status(due: Optional[date], met: bool, today: date) -> str:
        """Classify a deadline relative to the sweep date."""
        if due is None:
            return "upcoming"
        if met:
            return "met"
        days = (due - today).days
        if days < 0:
            return "missed"
        if days <= 3:
            return "at_risk"
        if days <= 10:
            return "due_soon"
        return "upcoming"

    def _psc_window(self, entry: Entry, filed_at: str) -> dict:
        """Compute the PSC filing window for an entry."""
        entry_date = self._parse_date(entry.entry_date)
        scheduled = self._parse_date(entry.scheduled_liquidation_date)
        three_hundred = self._plus_days(entry_date, 300) if entry_date else None
        block_start = self._plus_days(scheduled, -15) if scheduled else None
        latest = None
        if three_hundred and block_start:
            latest = min(three_hundred, block_start)
        elif three_hundred:
            latest = three_hundred
        elif block_start:
            latest = block_start
        filed = self._parse_date(filed_at)
        within = bool(latest and filed and filed <= latest)
        return {
            "entry_date": entry.entry_date,
            "three_hundred_day_limit": three_hundred.isoformat() if three_hundred else "",
            "scheduled_liquidation_date": entry.scheduled_liquidation_date,
            "fifteen_day_liquidation_block_start": block_start.isoformat() if block_start else "",
            "latest_permitted_filing": latest.isoformat() if latest else "",
            "within_window": within,
        }

    def _check_digit(self, serial: int) -> int:
        """Derive the check digit of a generated entry number deterministically."""
        total = 0
        for index, char in enumerate(str(self.config.desk_profile.filer_code).upper()):
            if char.isalpha():
                total += (ord(char) - 64) * (index + 1)
        for index, char in enumerate(f"{serial:07d}"):
            total += int(char) * (index + 1)
        return total % 10

    # -- tools -------------------------------------------------------------

    @tool
    def get_desk_profile(self) -> dict:
        """Return the broker's ABI filing identity and the user-fee table in force.

        Returns:
            Dictionary with the filer code, broker licence, permit ports, ACH payer
            unit, statement day schedule, fiscal year and the MPF/HMF fee table that
            set_entry_lines uses.
        """
        profile = self.config.desk_profile
        table = FEE_TABLES.get(profile.fiscal_year, FEE_TABLES[DEFAULT_FISCAL_YEAR])
        return {
            "filer_code": profile.filer_code,
            "broker_name": profile.broker_name,
            "broker_license_number": profile.broker_license_number,
            "permit_ports": list(profile.permit_ports),
            "achi_payer_unit_number": profile.achi_payer_unit_number,
            "ddp_profile_active": profile.ddp_profile_active,
            "statement_days": list(profile.statement_days),
            "fiscal_year": profile.fiscal_year,
            "fee_table": dict(table),
        }

    @tool
    def get_reference_data(self, table: Optional[str] = None, filter: Optional[str] = None) -> dict:
        """Return a shipped reference table, optionally narrowed by a text filter.

        Args:
            table: Table to return: entry_types, pga_agencies, condition_codes,
                chapter99_remedies, fees, countries, uom, modes_of_transport or ports.
            filter: Optional case-insensitive substring applied to code and description.

        Returns:
            Dictionary with the requested table name, the filter and the matching rows,
            or an unknown_table refusal.
        """
        name = str(table or "")
        rows = REFERENCE_TABLES.get(name)
        if rows is None:
            return {"error": "unknown_table", "table": name}
        needle = str(filter or "").strip().lower()
        if needle:
            rows = [
                row for row in rows
                if needle in str(row.get("code", "")).lower()
                or needle in str(row.get("description", "")).lower()
            ]
        return {"table": name, "filter": filter, "rows": [dict(row) for row in rows]}

    @tool
    def search_hts(self, query: Optional[str] = None, offset: int = 0, limit: int = 20) -> dict:
        """Search the HTSUS table for classification candidates.

        Args:
            query: Free-text search over the HTS number and the article description.
            offset: Zero-based result offset.
            limit: Maximum rows returned, 20 by default and never more than 500.

        Returns:
            Dictionary with the HTSDetails list of matching classification records,
            or an invalid_query refusal when the query is empty.
        """
        needle = str(query or "").strip().lower()
        if not needle:
            return {"error": "invalid_query", "detail": "query must be a non-empty string"}
        start = max(int(offset or 0), 0)
        count = min(max(int(limit or 0), 1), 500)
        matches = []
        for key in sorted(self.config.hts_numbers):
            record = self.config.hts_numbers[key]
            if needle in record.htsno.lower() or needle in record.description.lower():
                matches.append({
                    "htsno": record.htsno,
                    "description": record.description,
                    "general": record.general,
                    "special": record.special,
                    "other": record.other,
                    "units": list(record.units),
                })
        return {
            "HTSDetails": matches[start:start + count],
            "offset": start,
            "limit": count,
            "total": len(matches),
        }

    @tool
    def get_hts_number(self, hts_number: Optional[str] = None) -> dict:
        """Verify a single classification and its rates and units.

        Args:
            hts_number: 4, 6, 8 or 10 digit HTSUS number to verify.

        Returns:
            The single-number detail record with htsno, description, general, special,
            other and units, or an invalid_hts_number_format / hts_not_found refusal.
        """
        raw = str(hts_number or "")
        digits = _digits(raw)
        if not digits or len(digits) not in (4, 6, 8, 10):
            return {
                "error": "invalid_hts_number_format",
                "hts_number": raw,
                "detail": "HTSUS numbers must contain 4, 6, 8 or 10 digits",
            }
        record = self._find_hts(raw)
        if record is None:
            return {"error": "hts_not_found", "hts_number": raw}
        return {
            "htsno": record.htsno,
            "description": record.description,
            "general": record.general,
            "special": record.special,
            "other": record.other,
            "units": list(record.units),
        }

    @tool
    def list_importers(self, name_contains: Optional[str] = None,
                       importer_number: Optional[str] = None, limit: int = 25) -> dict:
        """Locate existing 5106 importer records.

        Args:
            name_contains: Case-insensitive substring matched against the legal and DBA name.
            importer_number: Exact importer of record number.
            limit: Maximum importer summaries returned.

        Returns:
            Dictionary with the matching importer summaries.
        """
        needle = str(name_contains or "").strip().lower()
        wanted = str(importer_number or "").strip()
        count = max(int(limit or 0), 1)
        results = []
        for key in sorted(self.config.importers):
            importer = self.config.importers[key]
            if wanted and importer.importer_number != wanted:
                continue
            if needle:
                haystack = f"{importer.importer_name} {importer.dba_name or ''}".lower()
                if needle not in haystack:
                    continue
            results.append({
                "importer_number": importer.importer_number,
                "importer_name": importer.importer_name,
                "city": importer.city,
                "state": importer.state,
                "status": importer.status,
                "sanctioned": importer.sanctioned,
                "bond_id": importer.bond_id,
            })
        return {"importers": results[:count]}

    @tool
    def get_importer(self, importer_number: Optional[str] = None) -> dict:
        """Return a full 5106 importer record with its bond and sanction status.

        Args:
            importer_number: Importer of record number to retrieve.

        Returns:
            The full importer record including the bond on file and the derived
            unliquidated entry count, or an importer_not_found refusal.
        """
        key = str(importer_number or "")
        importer = self.config.importers.get(key)
        if importer is None:
            return {"error": "importer_not_found", "importer_number": key}
        unliquidated = [
            row for row in self.config.entries.values()
            if row.importer_number == key and row.status not in ("liquidated", "deemed_liquidated")
        ]
        importer.unliquidated_entry_count = len(unliquidated)
        payload = importer.model_dump()
        bond = self.config.bonds.get(importer.bond_id) if importer.bond_id else None
        payload["bond"] = self._bond_view(bond)
        return payload

    @tool
    def create_importer(self, importer_name: Optional[str] = None, importer_number: Optional[str] = None,
                        dba_name: Optional[str] = None, address_line: Optional[str] = None,
                        city: Optional[str] = None, state: Optional[str] = None,
                        postal_code: Optional[str] = None, country_code: Optional[str] = None,
                        contact_email: Optional[str] = None, contact_phone: Optional[str] = None,
                        importer_type: str = "corporation") -> dict:
        """Create a CBP Form 5106 importer of record record.

        Args:
            importer_name: Legal name of the importer.
            importer_number: EIN, SSN or CBP-assigned importer number.
            dba_name: Doing-business-as name.
            address_line: Street address line.
            city: City.
            state: State or province.
            postal_code: Postal code.
            country_code: ISO 3166-1 alpha-2 country.
            contact_email: Contact email.
            contact_phone: Contact phone.
            importer_type: corporation, partnership, sole_proprietorship, individual,
                government or other.

        Returns:
            The created importer record, or an importer_number_invalid / importer_exists
            / importer_name_required / invalid_importer_type refusal.
        """
        number = str(importer_number or "").strip()
        name = str(importer_name or "").strip()
        if not name:
            return {"error": "importer_name_required"}
        if len(_digits(number)) < 9:
            return {
                "error": "importer_number_invalid",
                "importer_number": number,
                "detail": "an importer number must contain at least 9 digits (EIN, SSN or CBP-assigned)",
            }
        if number in self.config.importers:
            return {"error": "importer_exists", "importer_number": number}
        entity_type = str(importer_type or "corporation")
        if entity_type not in VALID_IMPORTER_TYPES:
            return {"error": "invalid_importer_type", "importer_type": entity_type}
        record = Importer(
            importer_number=number,
            importer_name=name,
            dba_name=dba_name,
            address_line=str(address_line or ""),
            city=str(city or ""),
            state=str(state or ""),
            postal_code=str(postal_code or ""),
            country_code=str(country_code or "US"),
            contact_email=contact_email,
            contact_phone=contact_phone,
            importer_type=entity_type,
            status="active",
        )
        self.config.importers[number] = record
        return record.model_dump()

    @tool
    def set_importer_bond(self, importer_number: Optional[str] = None, bond_type_code: Optional[str] = None,
                          bond_amount_usd: Optional[float] = None, surety_code: Optional[str] = None,
                          effective_date: Optional[str] = None, expiration_date: Optional[str] = None,
                          riders: Optional[List[str]] = None) -> dict:
        """Attach a continuous or single-entry bond to an importer of record.

        Args:
            importer_number: Importer the bond covers.
            bond_type_code: Bond type code, 8 for a continuous bond (ACE condition 208).
            bond_amount_usd: Bond amount; continuous bonds need at least 50,000 USD.
            surety_code: 3-character surety code.
            effective_date: Bond term start date (YYYY-MM-DD).
            expiration_date: Bond term end date, later than the effective date.
            riders: Riders to attach: reconciliation, isf or drawback_decrementing.

        Returns:
            The bond on file, or a refusal such as surety_revoked, surety_cancelled,
            bond_amount_below_minimum or continuous_bond_required_for_pms.
        """
        key = str(importer_number or "")
        importer = self.config.importers.get(key)
        if importer is None:
            return {"error": "importer_not_found", "importer_number": key}
        surety = str(surety_code or "")
        if not surety:
            return {"error": "surety_code_required"}
        if surety in REVOKED_SURETY_CODES:
            return {"error": "surety_revoked", "condition_code": "143",
                    "severity": "fatal", "narrative_text": "SURETY REVOKED"}
        if surety in CANCELLED_SURETY_CODES:
            return {"error": "surety_cancelled", "condition_code": "142",
                    "severity": "fatal", "narrative_text": "SURETY CANCELLED"}
        if surety not in VALID_SURETY_CODES:
            return {"error": "unknown_surety_code", "surety_code": surety}
        bond_type = str(bond_type_code or "8")
        if bond_type not in VALID_BOND_TYPE_CODES:
            return {"error": "invalid_bond_type_code", "bond_type_code": bond_type}
        try:
            amount = round(float(bond_amount_usd or 0.0), 2)
        except (TypeError, ValueError):
            return {"error": "invalid_bond_amount", "bond_amount_usd": bond_amount_usd}
        if bond_type == "8" and amount < 50000.0:
            return {
                "error": "bond_amount_below_minimum",
                "condition_code": None,
                "detail": "continuous bond minimum is 50,000 USD (19 CFR 113.13)",
            }
        if amount <= 0.0:
            return {"error": "bond_amount_below_minimum", "detail": "bond amount must be positive"}
        has_pms = any(
            row.statement_type == "periodic_monthly" and row.status == "open"
            for row in self.config.statements.values()
            if any(
                (self.config.entries.get(number) is not None
                 and self.config.entries[number].importer_number == key)
                for number in row.entry_numbers
            )
        )
        if bond_type != "8" and has_pms:
            return {"error": "continuous_bond_required_for_pms", "condition_code": "208",
                    "severity": "fatal",
                    "narrative_text": "PERIODIC STATEMENT REQUIRES CONTINUOUS BOND"}
        effective = self._parse_date(effective_date)
        expiration = self._parse_date(expiration_date)
        if effective is None or expiration is None or expiration <= effective:
            return {
                "error": "invalid_bond_term",
                "detail": "effective_date and expiration_date are required and expiration must follow effective",
            }
        chosen_riders = [str(rider) for rider in (riders or [])]
        for rider in chosen_riders:
            if rider not in VALID_RIDERS:
                return {"error": "invalid_rider", "rider": rider}

        coverage = round(
            sum(
                row.totals.net_amount_due_usd
                for row in self.config.entries.values()
                if row.importer_number == key
            ),
            2,
        )
        if coverage <= 0.0:
            coverage = round(amount * 10.0, 2)
        bond_id = f"CB-{self.config.bond_counter:06d}"
        self.config.bond_counter += 1
        bond = Bond(
            bond_id=bond_id,
            importer_number=key,
            bond_type_code=bond_type,
            surety_code=surety,
            bond_amount_usd=amount,
            coverage_basis_usd=coverage,
            effective_date=effective.isoformat(),
            expiration_date=expiration.isoformat(),
            riders=chosen_riders,
            surety_status="on_file",
        )
        self.config.bonds[bond_id] = bond
        importer.bond_id = bond_id
        return bond.model_dump()

    @tool
    def list_shipments(self, bill_of_lading: Optional[str] = None, arrival_from: Optional[str] = None,
                       arrival_to: Optional[str] = None, isf_status: Optional[str] = None,
                       limit: int = 25) -> dict:
        """List arriving shipments with their computed ISF deadlines.

        Args:
            bill_of_lading: Exact bill of lading number.
            arrival_from: Earliest arrival date (YYYY-MM-DD).
            arrival_to: Latest arrival date (YYYY-MM-DD).
            isf_status: none, draft, accepted, accepted_late, rejected or updated.
            limit: Maximum shipment summaries returned.

        Returns:
            Dictionary with the matching shipment summaries.
        """
        bol = str(bill_of_lading or "").strip()
        start = self._parse_date(arrival_from)
        end = self._parse_date(arrival_to)
        wanted_status = str(isf_status or "").strip()
        count = max(int(limit or 0), 1)
        results = []
        for key in sorted(self.config.shipments):
            shipment = self.config.shipments[key]
            if bol and shipment.bill_of_lading != bol:
                continue
            arrival = self._parse_date(shipment.arrival_date)
            if start and (arrival is None or arrival < start):
                continue
            if end and (arrival is None or arrival > end):
                continue
            filing = self.config.isf_filings.get(shipment.isf_number) if shipment.isf_number else None
            status = filing.status if filing is not None else "none"
            if wanted_status and status != wanted_status:
                continue
            results.append({
                "shipment_id": shipment.shipment_id,
                "bill_of_lading": shipment.bill_of_lading,
                "vessel_name": shipment.vessel_name,
                "voyage_number": shipment.voyage_number,
                "port_of_unlading": shipment.port_of_unlading,
                "lading_date": shipment.lading_date,
                "arrival_date": shipment.arrival_date,
                "isf_required": shipment.isf_required,
                "isf_deadline": shipment.isf_deadline,
                "isf_status": status,
                "entry_number": shipment.entry_number,
            })
        return {"shipments": results[:count]}

    @tool
    def get_shipment(self, shipment_id: Optional[str] = None) -> dict:
        """Return a shipment with its 24-hour ISF countdown and linked records.

        Args:
            shipment_id: Desk shipment identifier.

        Returns:
            The full shipment record with the linked ISF number and entry number,
            or a shipment_not_found refusal.
        """
        key = str(shipment_id or "")
        shipment = self.config.shipments.get(key)
        if shipment is None:
            return {"error": "shipment_not_found", "shipment_id": key}
        payload = self._shipment_view(shipment)
        payload["hours_to_isf_deadline"] = self._hours_until(shipment.isf_deadline)
        return payload

    def _hours_until(self, deadline: str) -> Optional[float]:
        """Return the whole hours between the desk clock and a deadline."""
        if not deadline:
            return None
        try:
            when = deadline.replace("Z", "+00:00")
            now = self._now().replace("Z", "+00:00")
            from datetime import datetime
            delta = datetime.fromisoformat(when) - datetime.fromisoformat(now)
            return round(delta.total_seconds() / 3600.0, 2)
        except ValueError:
            return None

    @tool
    def create_shipment(self, bill_of_lading: Optional[str] = None, carrier_scac: Optional[str] = None,
                        vessel_name: Optional[str] = None, voyage_number: Optional[str] = None,
                        port_of_unlading: Optional[str] = None, foreign_port_of_lading: Optional[str] = None,
                        lading_date: Optional[str] = None, arrival_date: Optional[str] = None,
                        mode_of_transportation: str = "10", container_count: int = 0) -> dict:
        """Register arriving cargo and derive its ISF deadline.

        Args:
            bill_of_lading: Master or house bill of lading number.
            carrier_scac: 4-character carrier SCAC.
            vessel_name: Vessel name.
            voyage_number: Voyage number.
            port_of_unlading: Schedule D US port of unlading.
            foreign_port_of_lading: UN/LOCODE of the foreign load port.
            lading_date: Date laden aboard vessel (YYYY-MM-DD).
            arrival_date: US arrival date, on or after the lading date.
            mode_of_transportation: CATAIR mode of transportation code.
            container_count: Number of containers; 0 marks non-containerized bulk cargo,
                which is exempt from ISF filing under 19 CFR 149.4(a).

        Returns:
            The created shipment with its computed isf_deadline, or a refusal such as
            invalid_port_of_unlading, lading_date_after_arrival_date,
            lading_date_required or duplicate_bill_of_lading.
        """
        bol = str(bill_of_lading or "").strip()
        if not bol:
            return {"error": "bill_of_lading_required"}
        port = str(port_of_unlading or "").strip()
        if port and port not in KNOWN_PORTS:
            return {"error": "invalid_port_of_unlading", "port_of_unlading": port}
        lading = self._parse_date(lading_date)
        arrival = self._parse_date(arrival_date)
        if lading is None:
            return {"error": "lading_date_required"}
        if arrival is None:
            return {"error": "arrival_date_required"}
        if lading > arrival:
            return {"error": "lading_date_after_arrival_date",
                    "lading_date": lading.isoformat(), "arrival_date": arrival.isoformat()}
        for key in sorted(self.config.shipments):
            if self.config.shipments[key].bill_of_lading == bol:
                return {"error": "duplicate_bill_of_lading", "bill_of_lading": bol}

        try:
            containers = max(int(container_count or 0), 0)
        except (TypeError, ValueError):
            return {"error": "invalid_container_count", "container_count": container_count}
        city_year = (lading or self._today()).year
        shipment = Shipment(
            shipment_id=f"SHP-{city_year}-{self.config.shipment_counter:04d}",
            bill_of_lading=bol,
            carrier_scac=str(carrier_scac or ""),
            vessel_name=str(vessel_name or ""),
            voyage_number=str(voyage_number or ""),
            port_of_unlading=port,
            foreign_port_of_lading=str(foreign_port_of_lading or ""),
            lading_date=lading.isoformat(),
            arrival_date=arrival.isoformat(),
            mode_of_transportation=str(mode_of_transportation or "10"),
            container_count=containers,
            isf_required=containers > 0,
            isf_deadline=(self._plus_days(lading, -1)).isoformat() + "T23:59:59Z",
        )
        self.config.shipment_counter += 1
        self.config.shipments[shipment.shipment_id] = shipment
        return self._shipment_view(shipment)

    @tool
    def file_isf(self, shipment_id: Optional[str] = None, filing_type: str = "ISF-10",
                 seller: Optional[dict] = None, buyer: Optional[dict] = None,
                 importer_of_record_number: Optional[str] = None, consignee_number: Optional[str] = None,
                 manufacturer_supplier: Optional[dict] = None, ship_to_party: Optional[dict] = None,
                 country_of_origin: Optional[str] = None, commodity_htsus_number: Optional[str] = None,
                 container_stuffing_location: Optional[str] = None, consolidator_stuffer: Optional[str] = None,
                 booking_party: Optional[str] = None, foreign_port_of_unlading: Optional[str] = None,
                 place_of_delivery: Optional[str] = None) -> dict:
        """File an Importer Security Filing for a shipment before lading.

        Args:
            shipment_id: Shipment the filing covers.
            filing_type: ISF-10 for entered or FTZ shipments, ISF-5 for FROB, IE and T&E.
            seller: Seller party (149.3(a)(1)).
            buyer: Buyer party (149.3(a)(2)).
            importer_of_record_number: 11-digit importer of record number (149.3(a)(3)).
            consignee_number: Consignee number (149.3(a)(4)).
            manufacturer_supplier: Manufacturer or supplier party (149.3(a)(5)).
            ship_to_party: Ship-to party (149.3(a)(6)).
            country_of_origin: ISO 3166-1 alpha-2 country of origin (149.3(a)(7)).
            commodity_htsus_number: 6 to 10 digit HTSUS number (149.3(a)(8)).
            container_stuffing_location: Container stuffing location (149.3(a)(9)).
            consolidator_stuffer: Consolidator or stuffer (149.3(a)(10)).
            booking_party: ISF-5 booking party (149.3(b)(1)).
            foreign_port_of_unlading: ISF-5 foreign port of unlading (149.3(b)(2)).
            place_of_delivery: ISF-5 place of delivery (149.3(b)(3)).

        Returns:
            The accepted filing with its deadline, timeliness flag, condition codes and
            exposure - accepted_late with 5,000 USD exposure when the 24-hour deadline
            has passed - or a refusal such as bulk_cargo_exempt, bond_required,
            invalid_htsus_level or isf_already_filed.
        """
        key = str(shipment_id or "")
        shipment = self.config.shipments.get(key)
        if shipment is None:
            return {"error": "shipment_not_found", "shipment_id": key}
        if not shipment.isf_required:
            return {
                "error": "bulk_cargo_exempt",
                "detail": "bulk cargo is exempt from ISF filing (19 CFR 149.4(a))",
                "condition_codes": [],
            }
        if shipment.isf_number:
            return {"error": "isf_already_filed", "isf_number": shipment.isf_number,
                    "bill_of_lading": shipment.bill_of_lading}

        kind = str(filing_type or "ISF-10")
        if kind not in ("ISF-10", "ISF-5"):
            return {"error": "invalid_filing_type", "filing_type": kind}

        parties: Dict[str, Optional[tuple]] = {}
        for name, value in sorted({
            "seller": seller,
            "buyer": buyer,
            "manufacturer_supplier": manufacturer_supplier,
            "ship_to_party": ship_to_party,
        }.items()):
            pair = self._quote_pair(value)
            if value is not None and pair is None:
                return {"error": "invalid_party", "party": name}
            parties[name] = pair

        htsus = str(commodity_htsus_number or "").strip()
        digits = _digits(htsus)
        if digits and not (6 <= len(digits) <= 10):
            return {
                "error": "invalid_htsus_level",
                "commodity_htsus_number": htsus,
                "detail": "the ISF commodity HTSUS number must contain 6 to 10 digits",
            }

        missing = []
        if kind == "ISF-10":
            for field, value in [
                ("seller", seller), ("buyer", buyer),
                ("importer_of_record_number", importer_of_record_number),
                ("consignee_number", consignee_number),
                ("manufacturer_supplier", manufacturer_supplier),
                ("ship_to_party", ship_to_party),
                ("country_of_origin", country_of_origin),
                ("commodity_htsus_number", commodity_htsus_number),
            ]:
                if not value or (isinstance(value, dict) and not (value.get("name") or value.get("address"))):
                    missing.append(field)
        else:
            for field, value in [
                ("booking_party", booking_party),
                ("foreign_port_of_unlading", foreign_port_of_unlading),
                ("place_of_delivery", place_of_delivery),
            ]:
                if not value:
                    missing.append(field)
        if missing:
            return {
                "error": "isf_incomplete",
                "detail": "missing ISF-10 data elements" if kind == "ISF-10" else "missing ISF-5 data elements",
                "missing_elements": missing,
                "condition_codes": [self._cond_dict("S01")],
            }

        ior = str(importer_of_record_number or "")
        if kind == "ISF-10":
            importer = self.config.importers.get(ior)
            if importer is None:
                return {"error": "importer_not_found", "importer_number": ior}
            bond = self.config.bonds.get(importer.bond_id) if importer.bond_id else None
            if bond is None or bond.surety_status != "on_file":
                return {
                    "error": "bond_required",
                    "detail": "an ISF filer must have a customs bond on file (19 CFR 149.5(b))",
                    "importer_number": ior,
                }

        deadline = shipment.isf_deadline
        timely = self._now() <= deadline
        conditions = [
            self._make_condition("S07" if timely else "S08")
        ]
        filing = IsfFiling(
            isf_number=f"ISF-{self.config.desk_profile.filer_code}-{self.config.isf_counter:07d}",
            filing_type=kind,
            bill_of_lading=shipment.bill_of_lading,
            seller=Party(name=(parties["seller"] or ("", ""))[0], address=(parties["seller"] or ("", ""))[1]),
            buyer=Party(name=(parties["buyer"] or ("", ""))[0], address=(parties["buyer"] or ("", ""))[1]),
            importer_of_record_number=ior,
            consignee_number=str(consignee_number or ""),
            manufacturer_supplier=Party(name=(parties["manufacturer_supplier"] or ("", ""))[0],
                                       address=(parties["manufacturer_supplier"] or ("", ""))[1]),
            ship_to_party=Party(name=(parties["ship_to_party"] or ("", ""))[0],
                                address=(parties["ship_to_party"] or ("", ""))[1]),
            country_of_origin=str(country_of_origin or ""),
            commodity_htsus_number=htsus,
            container_stuffing_location=str(container_stuffing_location or ""),
            consolidator_stuffer=str(consolidator_stuffer or ""),
            booking_party=str(booking_party) if booking_party else None,
            foreign_port_of_unlading=str(foreign_port_of_unlading) if foreign_port_of_unlading else None,
            place_of_delivery=str(place_of_delivery) if place_of_delivery else None,
            filing_deadline=deadline,
            filed_at=self._now(),
            timely=timely,
            status="accepted" if timely else "accepted_late",
            condition_codes=conditions,
            exposure_usd=0.0 if timely else 5000.0,
        )
        self.config.isf_counter += 1
        self.config.isf_filings[filing.isf_number] = filing
        shipment.isf_number = filing.isf_number
        payload = self._isf_view(filing)
        return payload

    @tool
    def update_isf(self, isf_number: Optional[str] = None, changes: Optional[dict] = None,
                   reason: Optional[str] = None) -> dict:
        """Update an accepted ISF filing before the shipment arrives (19 CFR 149.2(d)).

        Args:
            isf_number: ISF transaction to revise.
            changes: Element name to new value map, e.g. consignee_number or
                container_stuffing_location.
            reason: Reason for the change recorded with the filing.

        Returns:
            The refreshed filing with status updated, or an isf_not_found,
            invalid_change_field or isf_accepted_after_arrival refusal.
        """
        key = str(isf_number or "")
        filing = self.config.isf_filings.get(key)
        if filing is None:
            return {"error": "isf_not_found", "isf_number": key}
        shipment = None
        for row in self.config.shipments.values():
            if row.bill_of_lading == filing.bill_of_lading:
                shipment = row
                break
        if shipment is not None:
            arrival = self._parse_date(shipment.arrival_date)
            if arrival is not None and self._today() > arrival:
                return {"error": "isf_accepted_after_arrival", "isf_number": key}
        supplied = changes if isinstance(changes, dict) else {}
        if not supplied:
            return {"error": "changes_required", "isf_number": key}
        for field in sorted(supplied):
            if field not in ISF_CHANGE_FIELDS:
                return {"error": "invalid_change_field", "field": field}

        staged: Dict[str, object] = {}
        for field in sorted(supplied):
            value = supplied[field]
            if field in ("seller", "buyer", "manufacturer_supplier", "ship_to_party"):
                pair = self._quote_pair(value)
                if pair is None:
                    return {"error": "invalid_party", "party": field}
                staged[field] = Party(name=pair[0], address=pair[1])
            else:
                staged[field] = str(value)

        for field in sorted(staged):
            setattr(filing, field, staged[field])
        filing.status = "updated"
        filing.condition_codes = list(filing.condition_codes) + [
            ConditionCode(
                condition_code="S09",
                severity="informational",
                narrative_text="ISF transaction updated",
                explanation=str(reason or ""),
            )
        ]
        return self._isf_view(filing)

    @tool
    def get_isf(self, isf_number: Optional[str] = None, bill_of_lading: Optional[str] = None) -> dict:
        """Return an ISF filing's status, condition codes and deadline compliance.

        Args:
            isf_number: ISF transaction identifier.
            bill_of_lading: Bill of lading whose filing is wanted.

        Returns:
            The filing record, or an isf_not_found refusal.
        """
        filing = None
        if isf_number:
            filing = self.config.isf_filings.get(str(isf_number))
        if filing is None and bill_of_lading:
            bol = str(bill_of_lading)
            for key in sorted(self.config.isf_filings):
                if self.config.isf_filings[key].bill_of_lading == bol:
                    filing = self.config.isf_filings[key]
                    break
        if filing is None:
            return {
                "error": "isf_not_found",
                "isf_number": isf_number,
                "bill_of_lading": bill_of_lading,
            }
        payload = self._isf_view(filing)
        payload["deadline_met"] = filing.timely
        return payload

    @tool
    def search_adcvd_cases(self, hts_number: Optional[str] = None, country_of_origin: Optional[str] = None,
                           case_number: Optional[str] = None, company: Optional[str] = None) -> dict:
        """Find the AD/CVD cases that may cover a line before filing entry types 03/07/34/38.

        Args:
            hts_number: Line HTS number tested against the case scope.
            country_of_origin: ISO 3166-1 alpha-2 country of origin.
            case_number: Exact Commerce case number such as A-570-979 or C-570-980.
            company: Exporter or producer name for company-specific rate segments.

        Returns:
            Dictionary with the matching cases and any informational condition codes,
            or a case_not_found refusal when an exact case number does not exist.
        """
        wanted_case = str(case_number or "").strip()
        if wanted_case:
            case = self.config.adcvd_cases.get(wanted_case)
            if case is None:
                return {"error": "case_not_found", "case_number": wanted_case}
            return {"cases": [case.model_dump()], "condition_codes": []}

        country = str(country_of_origin or "").strip()
        matches = self._matching_cases(str(hts_number or ""), country)
        if company:
            needle = str(company).lower()
            matches = [
                case for case in matches
                if needle in case.commodity.lower() or needle in case.case_number.lower()
            ]
        return {"cases": [case.model_dump() for case in matches], "condition_codes": []}

    @tool
    def create_entry(self, entry_type_code: Optional[str] = None, port_of_entry: Optional[str] = None,
                     entry_date: Optional[str] = None, importer_number: Optional[str] = None,
                     date_of_importation: Optional[str] = None, estimated_entry_date: Optional[str] = None,
                     shipment_id: Optional[str] = None, carrier_scac: Optional[str] = None,
                     voyage: Optional[str] = None, bond_id: Optional[str] = None,
                     ftz_identifier: Optional[str] = None, firms_code: Optional[str] = None,
                     immediate_delivery: bool = False, deferred_tax_indicator: str = "0",
                     preliminary_statement_print_date: Optional[str] = None) -> dict:
        """Open a draft CBP Form 7501 entry and entry summary header.

        Args:
            entry_type_code: ACE entry type code from get_reference_data entry_types.
            port_of_entry: Schedule D port of entry.
            entry_date: Time of entry (YYYY-MM-DD); defaults to the desk clock's date.
            importer_number: Importer of record whose bond and sanction state govern the entry.
            date_of_importation: Date of importation, required for types 21 and 23.
            estimated_entry_date: Estimated entry date for warehouse withdrawal types 31-38.
            shipment_id: Shipment whose bill of lading the cargo arrived under.
            carrier_scac: Carrier SCAC for the routing.
            voyage: Vessel voyage identifier.
            bond_id: Bond to charge; defaults to the importer's bond on file.
            ftz_identifier: FTZ identifier, allowed only for entry type 06.
            firms_code: FIRMS code required for types 06, 21, 22 and 31-38.
            immediate_delivery: Immediate delivery indicator, not allowed for types 21 and 22.
            deferred_tax_indicator: Deferred tax indicator 0, 1 or 2.
            preliminary_statement_print_date: Preliminary statement scheduling date.

        Returns:
            The draft entry with its generated entry_number and 10-working-day
            entry_summary_deadline, or a refusal carrying the governing ACE condition
            code such as 136, 173, 340, 135, 127, 124 or B78.
        """
        entry_type = str(entry_type_code or "")
        if entry_type not in VALID_ENTRY_TYPES:
            return {"error": "invalid_entry_type_code", "entry_type_code": entry_type}
        port = str(port_of_entry or "")
        if not port:
            return {"error": "port_of_entry_required"}
        if port not in ACTIVE_PORTS:
            return {"error": "inactive_port_of_entry", "condition_code": "B78",
                    "severity": "fatal", "narrative_text": "District/Port of Entry Inactive",
                    "port_of_entry": port}
        importer = self.config.importers.get(str(importer_number or ""))
        if importer is None:
            return {"error": "importer_not_found", "importer_number": importer_number}
        if importer.status != "active":
            return {"error": "importer_not_active", "importer_number": importer.importer_number,
                    "status": importer.status}

        if entry_type == FTZ_ENTRY_TYPE:
            if not ftz_identifier:
                return {"error": "ftz_identifier_missing", "condition_code": "288",
                        "severity": "fatal", "narrative_text": "FTZ IDENTIFIER REQUIRED FOR ENTRY TYPE 06"}
        elif ftz_identifier:
            return {"error": "ftz_identifier_not_allowed_for_entry_type", "condition_code": "136",
                    "severity": "fatal", "narrative_text": "FTZ Identifier Not Allowed for Ent Type"}
        if entry_type in FIRMS_ENTRY_TYPES and not firms_code:
            return {"error": "firms_code_required", "condition_code": "173",
                    "severity": "fatal", "narrative_text": "FIRMS Required for Entry Type"}
        if immediate_delivery and entry_type in NO_IMMEDIATE_DELIVERY_ENTRY_TYPES:
            return {"error": "immediate_delivery_not_allowed_for_entry_type", "condition_code": "340",
                    "severity": "fatal",
                    "narrative_text": "Immediate Delivery Not Allowed for Entry Type"}
        if str(deferred_tax_indicator) == "2" and entry_type in INFORMAL_ENTRY_TYPES:
            return {"error": "deferred_tax_not_allowed_for_informal", "condition_code": "135",
                    "severity": "fatal",
                    "narrative_text": "Deferred Tax Indicator 2 Not Allowed for Informal Entry Type"}
        if entry_type in IMPORT_DATE_ENTRY_TYPES and not self._parse_date(date_of_importation):
            return {"error": "import_date_missing", "condition_code": "127",
                    "severity": "fatal", "narrative_text": "IMPORT DATE MISSING"}
        if entry_type in ESTIMATED_DATE_ENTRY_TYPES and not self._parse_date(estimated_entry_date):
            return {"error": "estimated_entry_date_missing", "condition_code": "124",
                    "severity": "fatal", "narrative_text": "ESTIMATED ENTRY DATE MISSING"}

        shipment = None
        if shipment_id:
            shipment = self.config.shipments.get(str(shipment_id))
            if shipment is None:
                return {"error": "shipment_not_found", "shipment_id": shipment_id}

        when = self._parse_date(entry_date) or self._today()
        chosen_bond_id = str(bond_id or importer.bond_id or "")
        bond = self.config.bonds.get(chosen_bond_id) if chosen_bond_id else None
        if bond is None:
            return {
                "error": "bond_required",
                "importer_number": importer.importer_number,
                "detail": "an entry may not be filed without a bond on file for the importer (19 CFR 142.19)",
            }
        if str(bond.importer_number) != str(importer.importer_number):
            return {
                "error": "foreign_bond",
                "bond_id": bond.bond_id,
                "importer_number": importer.importer_number,
                "bond_importer_number": bond.importer_number,
                "detail": "the bond charged must belong to the importer of record on the entry (19 CFR 142.19)",
            }
        if bond.surety_status != "on_file":
            return {"error": "bond_not_on_file", "bond_id": bond.bond_id,
                    "surety_status": bond.surety_status}
        expiration = self._parse_date(bond.expiration_date)
        if expiration is not None and expiration < when:
            return {
                "error": "bond_expired",
                "bond_id": bond.bond_id,
                "expiration_date": bond.expiration_date,
                "entry_date": when.isoformat(),
                "detail": "the bond on file expired before the time of entry (19 CFR 113.13)",
            }

        serial = self.config.entry_serial_counter
        self.config.entry_serial_counter += 1
        entry_number = (
            f"{self.config.desk_profile.filer_code}{serial:07d}-{self._check_digit(serial)}"
        )
        deadline = self._add_working_days(when, 10)
        entry = Entry(
            entry_number=entry_number,
            entry_type_code=entry_type,
            port_of_entry=port,
            entry_date=when.isoformat(),
            date_of_importation=(
                self._parse_date(date_of_importation).isoformat() if self._parse_date(date_of_importation) else None
            ),
            estimated_entry_date=(
                self._parse_date(estimated_entry_date).isoformat() if self._parse_date(estimated_entry_date) else None
            ),
            carrier_scac=str(carrier_scac or (shipment.carrier_scac if shipment else "")),
            voyage=str(voyage or (shipment.voyage_number if shipment else "")),
            shipment_id=shipment.shipment_id if shipment else None,
            importer_number=importer.importer_number,
            bond_id=bond.bond_id,
            ftz_identifier=ftz_identifier,
            firms_code=firms_code,
            immediate_delivery=bool(immediate_delivery),
            deferred_tax_indicator=str(deferred_tax_indicator or "0"),
            preliminary_statement_print_date=(
                self._parse_date(preliminary_statement_print_date).isoformat()
                if self._parse_date(preliminary_statement_print_date) else None
            ),
            status="draft",
            entry_summary_deadline=deadline.isoformat(),
            scheduled_liquidation_date=self._plus_days(when, 314).isoformat(),
            deemed_liquidation_date=self._plus_years(when, 1).isoformat(),
        )
        self.config.entries[entry_number] = entry
        if shipment is not None:
            shipment.entry_number = entry_number
        return {
            "entry_number": entry_number,
            "entry_type_code": entry.entry_type_code,
            "port_of_entry": entry.port_of_entry,
            "entry_date": entry.entry_date,
            "date_of_importation": entry.date_of_importation,
            "status": entry.status,
            "entry_summary_deadline": entry.entry_summary_deadline,
            "bond_id": entry.bond_id,
            "totals": entry.totals.model_dump(),
        }

    @tool
    def set_entry_lines(self, entry_number: Optional[str] = None, lines: Optional[List[dict]] = None,
                        ad_cvd_cases: Optional[List[dict]] = None,
                        pga_data: Optional[List[dict]] = None) -> dict:
        """Set the 7501 lines and compute duty, fees, remedies and AD/CVD deposits.

        Args:
            entry_number: Draft entry to receive the lines.
            lines: 7501 line items with hts_number, country_of_origin, entered_value_usd,
                charges, duty_rate_type, duty_rate, estimated_duty_usd, remedy, fee and
                PGA fields.
            ad_cvd_cases: Case numbers with deposits to attach to lines, from
                search_adcvd_cases; each entry takes line_number, case_number and duty_usd.
            pga_data: PGA Message Set records keyed to line numbers with agency_code,
                program_code and dis_identifier.

        Returns:
            The stored entry totals and per-line computed duty with any informational
            conditions, or a refusal that leaves the entry unchanged: either an error
            object such as hts_not_found, or the ACE rejection shape with status
            rejected and the fatal condition codes.
        """
        key = str(entry_number or "")
        entry = self.config.entries.get(key)
        if entry is None:
            return {"error": "entry_not_found", "entry_number": key}
        if entry.status != "draft":
            return {"error": "entry_not_editable", "entry_number": key, "status": entry.status}
        if not lines:
            return {"error": "entry_lines_required", "entry_number": key}

        # Guard the nested numeric inputs the staging loop coerces, so a malformed
        # line yields a refusal and the entry is left untouched.
        for index, raw in enumerate(lines):
            if not isinstance(raw, dict):
                return {"error": "invalid_line", "detail": "each line must be an object"}
            for field, code in (("gross_weight", "invalid_gross_weight"),
                                ("net_quantity", "invalid_net_quantity"),
                                ("ad_cvd_duty_usd", "invalid_ad_cvd_duty")):
                value = raw.get(field)
                if value is None or isinstance(value, bool):
                    continue
                if self._finite_number(value) is None:
                    return {"error": code, "field": field, "line": index + 1}
            charges_raw = raw.get("charges") or {}
            if not isinstance(charges_raw, dict):
                return {"error": "invalid_charges", "detail": "charges must be an object",
                        "line": index + 1}
            for field in ("freight_usd", "freight", "insurance_usd", "insurance",
                          "other_usd", "other"):
                value = charges_raw.get(field)
                if value is None or isinstance(value, bool):
                    continue
                if self._finite_number(value) is None:
                    return {"error": "invalid_charges", "field": field, "line": index + 1}
            for pair in (raw.get("fee_pairs") or []):
                if not isinstance(pair, dict):
                    return {"error": "invalid_fee_pair",
                            "detail": "each fee pair must be an object", "line": index + 1}
                value = pair.get("amount_usd")
                if value is None or isinstance(value, bool):
                    continue
                if self._finite_number(value) is None:
                    return {"error": "invalid_fee_pair", "line": index + 1}

        staged: List[EntryLine] = []
        fatal: List[ConditionCode] = []
        informational: List[ConditionCode] = []
        case_lookup = {row.case_number: row for row in self.config.adcvd_cases.values()}

        case_assignments: Dict[int, dict] = {}
        for raw_case in (ad_cvd_cases or []):
            if not isinstance(raw_case, dict):
                return {"error": "invalid_ad_cvd_case", "detail": "each AD/CVD case entry must be an object"}
            number = str(raw_case.get("case_number", ""))
            if number not in case_lookup:
                return {"error": "case_not_found", "case_number": number}
            line_no = raw_case.get("line_number")
            if not isinstance(line_no, int) or line_no < 1:
                return {"error": "invalid_ad_cvd_case", "detail": "line_number is required"}
            duty = raw_case.get("duty_usd")
            if duty is not None and not isinstance(duty, bool) and self._finite_number(duty) is None:
                return {"error": "invalid_ad_cvd_case", "detail": "duty_usd must be a number"}
            case_assignments[line_no] = raw_case

        pga_assignments: Dict[int, List[dict]] = {}
        for raw_pga in (pga_data or []):
            if not isinstance(raw_pga, dict):
                return {"error": "invalid_pga_data", "detail": "each PGA record must be an object"}
            line_no = raw_pga.get("line_number")
            if not isinstance(line_no, int) or line_no < 1:
                return {"error": "invalid_pga_data", "detail": "line_number is required"}
            pga_assignments.setdefault(line_no, []).append(raw_pga)

        for index, raw in enumerate(lines):
            if not isinstance(raw, dict):
                return {"error": "invalid_line", "detail": "each line must be an object"}
            hts_raw = str(raw.get("hts_number") or "")
            record = self._find_hts(hts_raw)
            if record is None:
                return {"error": "hts_not_found", "hts_number": hts_raw, "line": index + 1}
            line_number = raw.get("line_number", index + 1)
            if not isinstance(line_number, int) or line_number < 1:
                return {"error": "invalid_line_number", "line": index + 1}
            value = raw.get("entered_value_usd", 0) or 0
            try:
                value = round(float(value), 2)
            except (TypeError, ValueError):
                return {"error": "invalid_entered_value", "line": line_number}
            if value < 0:
                return {"error": "invalid_entered_value", "line": line_number}
            rate_type = str(raw.get("duty_rate_type") or "ad_valorem")
            if rate_type not in DUTY_RATE_TYPES:
                return {"error": "invalid_duty_rate_type", "line": line_number,
                        "duty_rate_type": rate_type}

            rate_source = "hts"
            rate = 0.0
            if raw.get("duty_rate") is not None:
                try:
                    rate = round(float(raw.get("duty_rate")), 6)
                except (TypeError, ValueError):
                    return {"error": "invalid_duty_rate", "line": line_number}
                if rate < 0:
                    return {"error": "invalid_duty_rate", "line": line_number}
                rate_source = "explicit"
            else:
                parsed = self._parse_general_rate(record.general)
                rate = round(parsed, 6) if parsed is not None else 0.0

            charges_raw = raw.get("charges") or {}
            if not isinstance(charges_raw, dict):
                return {"error": "invalid_charges", "line": line_number}
            charges = LineCharges(
                freight_usd=float(charges_raw.get("freight_usd", charges_raw.get("freight", 0)) or 0),
                insurance_usd=float(charges_raw.get("insurance_usd", charges_raw.get("insurance", 0)) or 0),
                other_usd=float(charges_raw.get("other_usd", charges_raw.get("other", 0)) or 0),
            )

            fee_pairs: List[FeePair] = []
            for pair in (raw.get("fee_pairs") or []):
                if not isinstance(pair, dict):
                    return {"error": "invalid_fee_pair", "line": line_number}
                fee_pairs.append(FeePair(
                    class_code=str(pair.get("class_code", "")),
                    amount_usd=float(pair.get("amount_usd", 0) or 0),
                ))
            other_revenue = round(sum(pair.amount_usd for pair in fee_pairs), 2)

            declaration = None
            declared = raw.get("importer_additional_declaration")
            if declared is not None:
                if not isinstance(declared, dict):
                    return {"error": "invalid_additional_declaration", "line": line_number}
                for field in sorted(declared):
                    if field not in ADDITIONAL_DECLARATION_FIELDS:
                        return {"error": "invalid_additional_declaration", "field": field,
                                "line": line_number}
                declaration = AdditionalDeclaration(**{
                    field: (str(declared[field]) if declared.get(field) is not None else None)
                    for field in ADDITIONAL_DECLARATION_FIELDS
                })

            pga_records: List[PgaRecord] = []
            for raw_pga in pga_assignments.get(line_number, []):
                agency = str(raw_pga.get("agency_code", ""))
                if agency and agency not in {row["code"] for row in PGA_AGENCIES}:
                    return {"error": "invalid_pga_agency", "agency_code": agency, "line": line_number}
                pga_records.append(PgaRecord(
                    agency_code=agency,
                    program_code=str(raw_pga.get("program_code", "")),
                    dis_identifier=str(raw_pga.get("dis_identifier", "")),
                ))

            case_number = raw.get("ad_cvd_case_number")
            case_duty = float(raw.get("ad_cvd_duty_usd", 0) or 0)
            assigned = case_assignments.get(line_number)
            if assigned is not None:
                case_number = str(assigned.get("case_number", case_number or ""))
                case_duty = float(assigned.get("duty_usd", case_duty) or 0)
            if case_number:
                case = self.config.adcvd_cases.get(str(case_number))
                if case is None:
                    return {"error": "case_not_found", "case_number": case_number}

            line_id = str(raw.get("line_item_identifier") or f"{key}:{line_number}")
            if "*" in line_id:
                return {"error": "invalid_line_item_identifier", "condition_code": "822",
                        "line": line_number}

            line = EntryLine(
                entry_number=key,
                line_number=line_number,
                line_item_identifier=line_id,
                hts_number=record.htsno,
                hts_remedy_number=(str(raw.get("hts_remedy_number"))
                                   if raw.get("hts_remedy_number") else None),
                description=str(raw.get("description") or record.description),
                country_of_origin=str(raw.get("country_of_origin") or ""),
                country_of_export=str(raw.get("country_of_export") or raw.get("country_of_origin") or ""),
                manufacturer_id=(str(raw.get("manufacturer_id")) if raw.get("manufacturer_id") else None),
                gross_weight=float(raw.get("gross_weight", 0) or 0),
                net_quantity=float(raw.get("net_quantity", 0) or 0),
                unit_of_measure=str(raw.get("unit_of_measure") or (record.units[0] if record.units else "")),
                entered_value_usd=value,
                charges=charges,
                duty_rate_type=rate_type,
                duty_rate=rate,
                rate_source=rate_source,
                estimated_duty_usd=0.0,
                computed_duty_usd=0.0,
                special_program_claim=(str(raw.get("special_program_claim"))
                                       if raw.get("special_program_claim") else None),
                product_claim_code=(str(raw.get("product_claim_code"))
                                    if raw.get("product_claim_code") else None),
                importer_additional_declaration=declaration,
                ad_cvd_case_number=str(case_number) if case_number else None,
                ad_cvd_duty_usd=round(case_duty, 2),
                non_reimbursement_statement=bool(raw.get("non_reimbursement_statement", False)),
                visa_number=(str(raw.get("visa_number")) if raw.get("visa_number") else None),
                license_number=(str(raw.get("license_number")) if raw.get("license_number") else None),
                fee_pairs=fee_pairs,
                other_revenue=other_revenue,
                pga_data=pga_records,
            )
            if line.non_reimbursement_statement and entry.entry_type_code not in ADCVD_ENTRY_TYPES:
                return {"error": "non_reimbursement_not_allowed", "condition_code": "463",
                        "line": line_number}

            duty = self._line_duty(line)
            line.computed_duty_usd = duty
            declared_duty = raw.get("estimated_duty_usd")
            if declared_duty is None:
                line.estimated_duty_usd = duty
            else:
                try:
                    line.estimated_duty_usd = round(float(declared_duty), 2)
                except (TypeError, ValueError):
                    return {"error": "invalid_estimated_duty", "line": line_number}
                if abs(round(line.estimated_duty_usd - duty, 2)) > 2.99:
                    fatal.append(self._make_condition("624", line_number))
            declared_other = raw.get("other_revenue")
            if declared_other is not None:
                try:
                    declared_other = round(float(declared_other), 2)
                except (TypeError, ValueError):
                    return {"error": "invalid_other_revenue", "line": line_number}
                if abs(round(declared_other - other_revenue, 2)) > 3.00:
                    fatal.append(self._make_condition("669", line_number))
            staged.append(line)

        identifiers = [line.line_item_identifier for line in staged]
        if len(set(identifiers)) != len(identifiers):
            return {"error": "duplicate_line_identifier", "entry_number": key}
        numbers = [line.line_number for line in staged]
        if len(set(numbers)) != len(numbers):
            return {"error": "duplicate_line_number", "entry_number": key}

        if entry.entry_type_code in ADCVD_ENTRY_TYPES:
            if not any(line.ad_cvd_case_number for line in staged):
                fatal.append(self._make_condition("706"))

        for line in staged:
            declaration = line.importer_additional_declaration
            exclusion = declaration.product_exclusion_id if declaration else None
            if self._line_in_remedy_scope(line.hts_number):
                if line.hts_remedy_number and exclusion:
                    fatal.append(self._make_condition("772", line.line_number))
                elif not line.hts_remedy_number and not exclusion:
                    fatal.append(self._make_condition("771", line.line_number))
            if exclusion:
                if exclusion not in KNOWN_PRODUCT_EXCLUSIONS:
                    fatal.append(self._make_condition("776", line.line_number))
                elif declaration is not None and declaration.importer_of_record_number \
                        and declaration.importer_of_record_number != entry.importer_number:
                    fatal.append(self._make_condition("780", line.line_number))
            computed_other = round(sum(pair.amount_usd for pair in line.fee_pairs), 2)
            if _digits(line.hts_number)[:4] in AMS_FEE_HTS_PREFIXES and not line.fee_pairs:
                fatal.append(self._make_condition("657", line.line_number))
            if line.ad_cvd_case_number is None and self._matching_cases(
                    line.hts_number, line.country_of_origin):
                informational.append(self._make_condition("465", line.line_number))
            if line.ad_cvd_case_number:
                case = self.config.adcvd_cases.get(line.ad_cvd_case_number)
                if case is not None and case.hts_numbers:
                    in_scope = any(
                        _digits(scope) == _digits(line.hts_number)
                        or _digits(line.hts_number).startswith(_digits(scope))
                        for scope in case.hts_numbers
                    )
                    if not in_scope:
                        informational.append(self._make_condition("548", line.line_number))

        if fatal:
            return {
                "entry_number": key,
                "status": "rejected",
                "condition_codes": [row.model_dump() for row in (fatal + informational)],
            }

        computed = {line.line_item_identifier: line.computed_duty_usd for line in staged}
        for old_key in sorted(self.config.entry_lines):
            if self.config.entry_lines[old_key].entry_number == key:
                del self.config.entry_lines[old_key]
        for line in staged:
            self.config.entry_lines[f"{key}:{line.line_number}"] = line
        entry.totals = self._totals_for(entry, staged, computed)
        entry.condition_codes = informational
        return {
            "entry_number": key,
            "status": entry.status,
            "totals": entry.totals.model_dump(),
            "lines": [self._line_view(line) for line in staged],
            "condition_codes": [row.model_dump() for row in informational],
        }

    @tool
    def validate_entry(self, entry_number: Optional[str] = None, scope: str = "all") -> dict:
        """Dry-run the ACE validation of an entry summary without filing it.

        Args:
            entry_number: Entry summary to validate.
            scope: all, fatal_only or informational.

        Returns:
            Dictionary with every condition and its severity, the fatal and
            informational counts, or an entry_not_found refusal.
        """
        key = str(entry_number or "")
        entry = self.config.entries.get(key)
        if entry is None:
            return {"error": "entry_not_found", "entry_number": key}
        conditions, _ = self._entry_conditions(entry)
        chosen = str(scope or "all")
        if chosen == "fatal_only":
            conditions = [row for row in conditions if row.severity == "fatal"]
        elif chosen == "informational":
            conditions = [row for row in conditions if row.severity == "informational"]
        fatal = [row for row in conditions if row.severity == "fatal"]
        return {
            "entry_number": key,
            "scope": chosen,
            "condition_codes": [row.model_dump() for row in conditions],
            "fatal_count": len(fatal),
            "informational_count": len(conditions) - len(fatal),
            "ok": len(fatal) == 0,
        }

    @tool
    def file_entry_summary(self, entry_number: Optional[str] = None,
                           submit_immediately: bool = True) -> dict:
        """Transmit the entry summary, or validate it without transmitting.

        Args:
            entry_number: Entry summary to transmit or validate.
            submit_immediately: True transmits the AE transaction; false performs
                validation only and leaves the entry draft.

        Returns:
            With submit_immediately false, the validation report. With true, the
            accepted entry with accepted_at, filed_within_deadline, the statement
            linkage and any informational conditions, or the ACE rejection object
            with status rejected when a fatal condition is present. A late filing is
            still accepted but raises liquidated damages under 19 CFR 142.15.
        """
        key = str(entry_number or "")
        entry = self.config.entries.get(key)
        if entry is None:
            return {"error": "entry_not_found", "entry_number": key}
        conditions, computed = self._entry_conditions(entry)
        fatal = [row for row in conditions if row.severity == "fatal"]
        informational = [row for row in conditions if row.severity == "informational"]

        if not submit_immediately:
            return {
                "entry_number": key,
                "status": "validated",
                "submitted": False,
                "condition_codes": [row.model_dump() for row in conditions],
                "fatal_count": len(fatal),
                "informational_count": len(informational),
                "ok": len(fatal) == 0,
            }

        if entry.status != "draft":
            return {"error": "entry_already_filed", "entry_number": key, "status": entry.status}
        if not self._entry_lines(key):
            return {"error": "entry_lines_missing", "entry_number": key}
        if fatal:
            return {
                "entry_number": key,
                "status": "rejected",
                "condition_codes": [row.model_dump() for row in conditions],
            }

        importer = self.config.importers.get(entry.importer_number)
        bond = self.config.bonds.get(entry.bond_id) if entry.bond_id else None
        if importer is None or bond is None:
            return {"error": "bond_insufficient", "entry_number": key,
                    "detail": "bond on file does not cover the entry (19 CFR 142.19)"}
        if str(bond.importer_number) != str(entry.importer_number):
            return {"error": "foreign_bond", "entry_number": key,
                    "bond_id": bond.bond_id,
                    "bond_importer_number": bond.importer_number,
                    "importer_number": entry.importer_number,
                    "detail": "the bond charged must belong to the importer of record on the entry (19 CFR 142.19)"}
        if bond.surety_status != "on_file" or bond.expiration_date < entry.entry_date:
            return {"error": "bond_insufficient", "entry_number": key,
                    "detail": "the bond on file is expired or no longer valid"}
        if bond.bond_amount_usd < entry.totals.net_amount_due_usd:
            return {"error": "bond_insufficient", "entry_number": key,
                    "detail": "bond amount does not cover the amount due on the entry (19 CFR 142.19)"}

        lines = self._entry_lines(key)
        for line in lines:
            line.computed_duty_usd = computed.get(line.line_item_identifier, line.computed_duty_usd)

        now = self._now()
        deadline = self._parse_date(entry.entry_summary_deadline)
        timely = deadline is None or self._today() <= deadline
        damages = 0.0
        if not timely:
            damages = round(bond.bond_amount_usd, 2)
            informational = informational + [
                ConditionCode(
                    condition_code=LATE_ENTRY_DAMAGES_CODE,
                    severity="informational",
                    narrative_text="ENTRY SUMMARY FILED AFTER THE 10-WORKING-DAY DEADLINE",
                    explanation=(
                        "A failure to file the entry summary within 10 working days after the time of entry "
                        "results in an immediate demand for liquidated damages in the entire amount of the bond "
                        "(19 CFR 142.15)."
                    ),
                )
            ]

        entry.status = "accepted"
        entry.submitted_at = now
        entry.accepted_at = now
        entry.filed_within_deadline = timely
        entry.liquidated_damages_usd = damages
        entry.totals = self._totals_for(entry, lines, computed)
        entry.condition_codes = informational

        month = self._today().strftime("%Y-%m")
        if entry.statement is None:
            continuous = (
                bond.bond_type_code == "8"
                and self.config.desk_profile.ddp_profile_active
                and not importer.sanctioned
            )
            if continuous:
                statement_number = f"STMT-PMS-{month}"
                statement_type = "periodic_monthly"
                year, following = self._next_month(self._today().year, self._today().month)
                preliminary = date(year, following, 11).isoformat()
                due = self._business_day_of_month(year, following, 15).isoformat()
            else:
                statement_number = f"STMT-DLY-{self._today().isoformat()}"
                statement_type = "daily"
                preliminary = self._today().isoformat()
                due = self._add_working_days(self._today(), 10).isoformat()
            statement = self.config.statements.get(statement_number)
            if statement is None:
                statement = Statement(
                    statement_number=statement_number,
                    statement_type=statement_type,
                    statement_month=month if statement_type == "periodic_monthly" else None,
                    preliminary_print_date=preliminary,
                    due_date=due,
                )
                self.config.statements[statement_number] = statement
            if entry.entry_number not in statement.entry_numbers:
                statement.entry_numbers = sorted(statement.entry_numbers + [entry.entry_number])
                statement.total_estimated_duty = round(
                    statement.total_estimated_duty + entry.totals.duty_usd, 2)
                statement.total_mpf = round(
                    statement.total_mpf + entry.totals.merchandise_processing_fee_usd, 2)
                statement.total_hmf = round(
                    statement.total_hmf + entry.totals.harbor_maintenance_fee_usd, 2)
                statement.total_ad_cvd = round(
                    statement.total_ad_cvd + entry.totals.ad_cvd_deposit_usd, 2)
                statement.total_other_revenue = round(
                    statement.total_other_revenue + entry.totals.other_revenue_usd, 2)
                if statement.status != "open":
                    # A settled statement must not hide the new charge, exactly as in
                    # file_psc: reopen it so record_duty_payment and check_compliance
                    # surface the resulting balance instead of leaving an unpayable
                    # remainder on a paid/paid_late statement.
                    statement.status = "open"
            entry.statement = StatementLink(
                statement_type=statement_type,
                statement_month=month if statement_type == "periodic_monthly" else None,
            )
        else:
            statement_number = None
            for candidate in sorted(self.config.statements):
                if entry.entry_number in self.config.statements[candidate].entry_numbers:
                    statement_number = candidate
                    break

        self._liquidation_for(entry, create=True)

        payload = self._entry_view(entry)
        payload["filed_within_deadline"] = entry.filed_within_deadline
        payload["statement_number"] = statement_number
        return payload

    @tool
    def list_entries(self, status: Optional[str] = None, importer_number: Optional[str] = None,
                     port_of_entry: Optional[str] = None, entry_date_from: Optional[str] = None,
                     entry_date_to: Optional[str] = None, unliquidated_only: bool = False,
                     limit: int = 25) -> dict:
        """List entry summaries as a work queue with their open deadlines.

        Args:
            status: Filter by entry status such as draft, accepted, psc_filed or liquidated.
            importer_number: Filter by importer of record.
            port_of_entry: Filter by Schedule D port of entry.
            entry_date_from: Earliest entry date.
            entry_date_to: Latest entry date.
            unliquidated_only: Return only entries not yet liquidated.
            limit: Maximum entry summaries returned.

        Returns:
            Dictionary with the matching entry summaries, each carrying its scheduled
            liquidation date and open deadlines.
        """
        wanted_status = str(status or "").strip()
        wanted_importer = str(importer_number or "").strip()
        wanted_port = str(port_of_entry or "").strip()
        start = self._parse_date(entry_date_from)
        end = self._parse_date(entry_date_to)
        count = max(int(limit or 0), 1)
        deadlines = self._deadlines(self._today().isoformat())
        results = []
        for key in sorted(self.config.entries):
            entry = self.config.entries[key]
            if wanted_status and entry.status != wanted_status:
                continue
            if wanted_importer and entry.importer_number != wanted_importer:
                continue
            if wanted_port and entry.port_of_entry != wanted_port:
                continue
            when = self._parse_date(entry.entry_date)
            if start and (when is None or when < start):
                continue
            if end and (when is None or when > end):
                continue
            if unliquidated_only and entry.status in ("liquidated", "deemed_liquidated"):
                continue
            open_deadlines = [
                {"kind": row["kind"], "due_date": row["due_date"], "status": row["status"]}
                for row in deadlines
                if row["subject_id"] == entry.entry_number and row["status"] != "met"
            ]
            results.append({
                "entry_number": entry.entry_number,
                "entry_type_code": entry.entry_type_code,
                "importer_number": entry.importer_number,
                "port_of_entry": entry.port_of_entry,
                "entry_date": entry.entry_date,
                "status": entry.status,
                "net_amount_due_usd": entry.totals.net_amount_due_usd,
                "scheduled_liquidation_date": entry.scheduled_liquidation_date,
                "open_deadlines": open_deadlines,
            })
        return {"entries": results[:count]}

    @tool
    def get_entry(self, entry_number: Optional[str] = None) -> dict:
        """Return the full state of an entry summary.

        Args:
            entry_number: Entry to retrieve.

        Returns:
            The complete entry including lines, totals, condition history, PSC history
            and the statement and liquidation linkage, or an entry_not_found refusal.
        """
        key = str(entry_number or "")
        entry = self.config.entries.get(key)
        if entry is None:
            return {"error": "entry_not_found", "entry_number": key}
        return self._entry_view(entry)

    @tool
    def file_psc(self, entry_number: Optional[str] = None, changes: Optional[List[dict]] = None,
                 ach_payment_authorized: bool = True) -> dict:
        """File a Post Summary Correction against an accepted entry summary.

        Args:
            entry_number: Accepted entry summary to correct.
            changes: Line-level deltas with corrected HTS, value, quantity, remedy or
                54-record declaration fields.
            ach_payment_authorized: Whether the ACH payment of any duty increase goes
                with the PSC.

        Returns:
            The accepted PSC with its duty delta, payment requirement and window, or a
            refused PSC with status rejected and the blocking condition codes (B59, B60,
            B69 or B71) while the entry status is unchanged.
        """
        key = str(entry_number or "")
        entry = self.config.entries.get(key)
        if entry is None:
            return {"error": "entry_not_found", "entry_number": key}
        now = self._now()
        window = self._psc_window(entry, now)

        blocks: List[ConditionCode] = []
        if entry.status == "under_cbp_review":
            blocks.append(self._make_condition("B59"))
        if entry.status == "suspended":
            blocks.append(self._make_condition("B60"))
        if not blocks and entry.status not in ("accepted", "filed", "psc_filed"):
            return {"error": "entry_not_eligible_for_psc", "entry_number": key,
                    "status": entry.status}
        lines = self._entry_lines(key)
        if any(line.ad_cvd_duty_usd > 0 or line.hts_remedy_number for line in lines):
            blocks.append(self._make_condition("B71"))
        if entry.entry_type_code == "23":
            entry_date = self._parse_date(entry.entry_date)
            if entry_date is not None and self._today() > self._plus_years(entry_date, 2):
                blocks.append(self._make_condition("B69"))
        if not window["within_window"]:
            blocks.append(self._make_condition("psc_window_expired"))

        if blocks:
            return {
                "entry_number": key,
                "status": "rejected",
                "condition_codes": [row.model_dump() for row in blocks],
                "psc_window": dict(window, filed_at=now),
            }

        staged_changes: List[LineChange] = []
        for raw in (changes or []):
            if not isinstance(raw, dict):
                return {"error": "invalid_change", "detail": "each change must be an object"}
            for field in sorted(raw):
                if field not in LineChange.model_fields:
                    return {"error": "invalid_change_field", "field": field}
            try:
                staged_changes.append(LineChange(**raw))
            except (TypeError, ValueError, ValidationError):
                return {"error": "invalid_change",
                        "detail": "a change carries a malformed value"}
        if not staged_changes:
            return {"error": "changes_required", "entry_number": key}

        by_number = {line.line_number: line for line in lines}
        for change in staged_changes:
            if change.line_number not in by_number:
                return {"error": "line_not_found", "line_number": change.line_number, "entry_number": key}
            if change.hts_number is not None:
                if self._find_hts(change.hts_number) is None:
                    return {"error": "hts_not_found", "hts_number": change.hts_number}
            if change.ad_cvd_case_number is not None and change.ad_cvd_case_number not in self.config.adcvd_cases:
                return {"error": "case_not_found", "case_number": change.ad_cvd_case_number}

        # Stage every delta on deep copies so a refusal can never touch the entry.
        staged_lines = [line.model_copy(deep=True) for line in lines]
        staged_by_number = {line.line_number: line for line in staged_lines}
        old_duty = round(sum(line.computed_duty_usd for line in lines), 2)
        for change in staged_changes:
            line = staged_by_number[change.line_number]
            if change.hts_number is not None:
                record = self._find_hts(change.hts_number)
                line.hts_number = record.htsno
                if line.rate_source == "hts":
                    parsed = self._parse_general_rate(record.general)
                    if parsed is not None:
                        line.duty_rate = round(parsed, 6)
            if change.hts_remedy_number is not None:
                line.hts_remedy_number = change.hts_remedy_number
            if change.country_of_origin is not None:
                line.country_of_origin = change.country_of_origin
            if change.entered_value_usd is not None:
                line.entered_value_usd = round(change.entered_value_usd, 2)
            if change.net_quantity is not None:
                line.net_quantity = change.net_quantity
            if change.ad_cvd_case_number is not None:
                line.ad_cvd_case_number = change.ad_cvd_case_number
            if change.ad_cvd_duty_usd is not None:
                line.ad_cvd_duty_usd = round(change.ad_cvd_duty_usd, 2)
            if change.product_exclusion_id is not None:
                declaration = line.importer_additional_declaration or AdditionalDeclaration()
                declaration.product_exclusion_id = change.product_exclusion_id
                declaration.importer_of_record_number = entry.importer_number
                line.importer_additional_declaration = declaration
            duty = self._line_duty(line)
            line.computed_duty_usd = duty
            if change.estimated_duty_usd is not None:
                line.estimated_duty_usd = round(change.estimated_duty_usd, 2)
            else:
                line.estimated_duty_usd = duty

        new_duty = round(sum(line.computed_duty_usd for line in staged_lines), 2)
        delta = round(new_duty - old_duty, 2)
        increase = max(delta, 0.0)
        decrease = max(-delta, 0.0)
        if increase > 0 and not ach_payment_authorized:
            return {"error": "ach_not_authorized", "entry_number": key,
                    "detail": "a duty increase carried by a PSC must be paid by ACH with the filing"}

        # Every gate has passed: commit the staged lines and recompute the totals.
        for line in staged_lines:
            self.config.entry_lines[f"{key}:{line.line_number}"] = line
        entry.status = "psc_filed"
        computed = {line.line_item_identifier: line.computed_duty_usd for line in staged_lines}
        entry.totals = self._totals_for(entry, staged_lines, computed)

        record = Psc(
            psc_id=f"PSC-{self._today().year}-{self.config.psc_counter:06d}",
            entry_number=key,
            filed_at=now,
            changes=staged_changes,
            duty_increase_usd=round(increase, 2),
            duty_decrease_usd=round(decrease, 2),
            payment_required=increase > 0,
            filed_within_300_days=window["within_window"],
            status="accepted",
        )
        self.config.psc_counter += 1
        self.config.pscs[record.psc_id] = record
        if increase > 0:
            for candidate in sorted(self.config.statements):
                statement = self.config.statements[candidate]
                if key in statement.entry_numbers:
                    if statement.status != "open":
                        # A settled statement must not hide the new charge: reopen it so
                        # record_duty_payment and check_compliance surface the balance.
                        statement.status = "open"
                    statement.total_estimated_duty = round(
                        statement.total_estimated_duty + increase, 2)

        payload = record.model_dump()
        payload["psc_window"] = dict(window, filed_at=now)
        return payload

    @tool
    def get_liquidation(self, entry_number: Optional[str] = None) -> dict:
        """Materialise and return the liquidation record and the protest clock.

        Args:
            entry_number: Entry whose liquidation record is wanted.

        Returns:
            The liquidation record with its scheduled, deemed and absolute dates, the
            extension and suspension state, the net duty difference with the
            disregarded_under_20 flag and the 180-day protest due date, or an
            entry_not_found refusal.
        """
        key = str(entry_number or "")
        entry = self.config.entries.get(key)
        if entry is None:
            return {"error": "entry_not_found", "entry_number": key}
        record = self._materialise_liquidation(entry)
        return self._liquidation_view(record)

    @tool
    def file_protest(self, entry_number: Optional[str] = None, grounds: str = "classification",
                     claimed_amount_usd: float = 0.0, statement_of_facts: Optional[str] = None,
                     legal_arguments: Optional[str] = None) -> dict:
        """Protest a liquidation decision electronically within 180 days.

        Args:
            entry_number: Liquidated entry being protested.
            grounds: classification, valuation, rate_of_duty, charges or other.
            claimed_amount_usd: Refund sought.
            statement_of_facts: Statement of facts supporting the protest.
            legal_arguments: Legal arguments supporting the protest.

        Returns:
            The filed protest with its id and due date, or a refusal such as
            entry_not_liquidated, protest_window_expired, duplicate_protest_on_grounds
            or invalid_protest_grounds.
        """
        key = str(entry_number or "")
        entry = self.config.entries.get(key)
        if entry is None:
            return {"error": "entry_not_found", "entry_number": key}
        valid_grounds = ("classification", "valuation", "rate_of_duty", "charges", "other")
        chosen = str(grounds or "classification")
        if chosen not in valid_grounds:
            return {"error": "invalid_protest_grounds", "grounds": chosen}
        record = self._materialise_liquidation(entry)
        if record.outcome not in ("liquidated", "deemed_liquidated", "reliquidated"):
            return {"error": "entry_not_liquidated", "entry_number": key,
                    "outcome": record.outcome}
        due = self._parse_date(record.protest_due_date)
        if due is not None and self._today() > due:
            return {"error": "protest_window_expired", "entry_number": key,
                    "protest_due_date": record.protest_due_date}
        for existing in self.config.protests.values():
            if existing.entry_number == key and existing.grounds == chosen:
                return {"error": "duplicate_protest_on_grounds", "entry_number": key,
                        "grounds": chosen, "protest_id": existing.protest_id}

        try:
            claimed = round(float(claimed_amount_usd or 0.0), 2)
        except (TypeError, ValueError):
            return {"error": "invalid_claimed_amount", "claimed_amount_usd": claimed_amount_usd}
        if claimed < 0.0:
            return {"error": "invalid_claimed_amount", "claimed_amount_usd": claimed_amount_usd}
        protest = Protest(
            protest_id=f"PRO-{self._today().year}-{self.config.protest_counter:06d}",
            entry_number=key,
            liquidation_date=record.liquidation_date or "",
            protest_due_date=record.protest_due_date or "",
            grounds=chosen,
            claimed_amount_usd=claimed,
            statement_of_facts=str(statement_of_facts or ""),
            legal_arguments=str(legal_arguments or ""),
            status="filed",
        )
        self.config.protest_counter += 1
        self.config.protests[protest.protest_id] = protest
        return protest.model_dump()

    @tool
    def list_protests(self, entry_number: Optional[str] = None, status: Optional[str] = None,
                      due_within_days: Optional[int] = None, limit: int = 25) -> dict:
        """List protests with their status and remaining window.

        Args:
            entry_number: Filter by protested entry.
            status: Filter by draft, filed, under_review, allowed or denied.
            due_within_days: Only protests whose due date falls within this many days.
            limit: Maximum protests returned.

        Returns:
            Dictionary with the matching protests, each carrying the days remaining.
        """
        wanted_entry = str(entry_number or "").strip()
        wanted_status = str(status or "").strip()
        horizon = due_within_days
        count = max(int(limit or 0), 1)
        today = self._today()
        results = []
        for key in sorted(self.config.protests):
            protest = self.config.protests[key]
            if wanted_entry and protest.entry_number != wanted_entry:
                continue
            if wanted_status and protest.status != wanted_status:
                continue
            due = self._parse_date(protest.protest_due_date)
            days = (due - today).days if due else None
            if horizon is not None and days is not None and days > int(horizon):
                continue
            results.append({
                "protest_id": protest.protest_id,
                "entry_number": protest.entry_number,
                "grounds": protest.grounds,
                "claimed_amount_usd": protest.claimed_amount_usd,
                "status": protest.status,
                "liquidation_date": protest.liquidation_date,
                "protest_due_date": protest.protest_due_date,
                "days_remaining": days,
            })
        return {"protests": results[:count]}

    @tool
    def submit_drawback_claim(self, claim_type: str = "unused_merchandise",
                              import_entry_number: Optional[str] = None,
                              export_date: Optional[str] = None, destruction_date: Optional[str] = None,
                              designated_duty_usd: float = 0.0) -> dict:
        """Submit a drawback claim on designated imported merchandise.

        Args:
            claim_type: manufacturing, unused_merchandise or rejected_merchandise.
            import_entry_number: Designated import entry whose duty is claimed.
            export_date: Exportation date evidenced by the claim.
            destruction_date: Destruction date evidenced by the claim.
            designated_duty_usd: Duties, taxes and fees claimed; defaults to the
                designated entry's liquidated duty or the duty deposited.

        Returns:
            The accepted claim with its refund amount and five-year claim due date, or a
            refusal such as import_entry_not_found, drawback_window_expired or
            invalid_claim_type.
        """
        key = str(import_entry_number or "")
        entry = self.config.entries.get(key)
        if entry is None:
            return {"error": "import_entry_not_found", "import_entry_number": key}
        kind = str(claim_type or "unused_merchandise")
        if kind not in ("manufacturing", "unused_merchandise", "rejected_merchandise"):
            return {"error": "invalid_claim_type", "claim_type": kind}
        import_date = self._parse_date(entry.date_of_importation) or self._parse_date(entry.entry_date)
        if import_date is None:
            return {"error": "import_entry_not_found", "import_entry_number": key}
        due = self._plus_years(import_date, 5)
        if self._today() > due:
            return {"error": "drawback_window_expired", "import_entry_number": key,
                    "claim_due_date": due.isoformat()}

        try:
            basis = round(float(designated_duty_usd or 0.0), 2)
        except (TypeError, ValueError):
            return {"error": "invalid_designated_duty", "designated_duty_usd": designated_duty_usd}
        if basis <= 0.0:
            record = self._liquidation_for(entry, create=False)
            if record is not None and record.liquidated_duty_usd:
                basis = round(record.liquidated_duty_usd, 2)
            else:
                basis = round(entry.totals.duty_usd + entry.totals.ad_cvd_deposit_usd, 2)
        claim = DrawbackClaim(
            claim_id=f"DBK-{self._today().year}-{self.config.drawback_counter:06d}",
            claim_type=kind,
            import_entry_number=key,
            import_date=import_date.isoformat(),
            export_date=(self._parse_date(export_date).isoformat()
                         if self._parse_date(export_date) else None),
            destruction_date=(self._parse_date(destruction_date).isoformat()
                              if self._parse_date(destruction_date) else None),
            designated_duty_usd=basis,
            claim_due_date=due.isoformat(),
            refund_rate=0.99,
            refund_amount_usd=round(basis * 0.99, 2),
            status="accepted",
            citations=["19 CFR Part 190", "19 CFR 190.51"],
        )
        self.config.drawback_counter += 1
        self.config.drawback_claims[claim.claim_id] = claim
        return claim.model_dump()

    @tool
    def list_statements(self, statement_type: Optional[str] = None, statement_month: Optional[str] = None,
                        status: Optional[str] = None, due_before: Optional[str] = None,
                        limit: int = 25) -> dict:
        """List duty statements with their due dates and unpaid balances.

        Args:
            statement_type: daily or periodic_monthly.
            statement_month: Statement month YYYY-MM.
            status: open, paid, paid_late or dishonored.
            due_before: Only statements due on or before this date.
            limit: Maximum statements returned.

        Returns:
            Dictionary with the matching statements and their unpaid amounts.
        """
        wanted_type = str(statement_type or "").strip()
        wanted_month = str(statement_month or "").strip()
        wanted_status = str(status or "").strip()
        cutoff = self._parse_date(due_before)
        count = max(int(limit or 0), 1)
        results = []
        for key in sorted(self.config.statements):
            statement = self.config.statements[key]
            if wanted_type and statement.statement_type != wanted_type:
                continue
            if wanted_month and (statement.statement_month or "") != wanted_month:
                continue
            if wanted_status and statement.status != wanted_status:
                continue
            due = self._parse_date(statement.due_date)
            if cutoff and (due is None or due > cutoff):
                continue
            results.append(self._statement_view(statement))
        return {"statements": results[:count]}

    @tool
    def record_duty_payment(self, statement_number: Optional[str] = None,
                            payment_amount_usd: Optional[float] = None,
                            ach_debit_authorized: bool = True,
                            paid_at: Optional[str] = None) -> dict:
        """Settle a duty statement by ACH debit and accrue late interest.

        Args:
            statement_number: Statement to settle.
            payment_amount_usd: Amount debited; may be partial and leaves a balance.
            ach_debit_authorized: Whether ACH debit of the desk's payer unit is authorized.
            paid_at: Payment timestamp, defaults to the desk clock; later than the due
                date triggers interest.

        Returns:
            The statement status, remaining balance, interest and payment time, or a
            refusal such as statement_not_found, statement_already_paid,
            ach_not_authorized, continuous_bond_required (208) or
            pms_not_allowed_ior_sanctioned (337).
        """
        key = str(statement_number or "")
        statement = self.config.statements.get(key)
        if statement is None:
            return {"error": "statement_not_found", "statement_number": key}
        if statement.status != "open":
            return {"error": "statement_already_paid", "statement_number": key,
                    "status": statement.status}
        if not ach_debit_authorized:
            return {"error": "ach_not_authorized", "statement_number": key}

        importer = None
        for entry_number in statement.entry_numbers:
            entry = self.config.entries.get(entry_number)
            if entry is not None:
                importer = self.config.importers.get(entry.importer_number)
                break
        if statement.statement_type == "periodic_monthly":
            if importer is not None and importer.sanctioned:
                return {"error": "pms_not_allowed_ior_sanctioned", "condition_code": "337",
                        "severity": "fatal",
                        "narrative_text": "PMS NOT ALLOWED \u2013 IOR ON SANCTION"}
            bond = self.config.bonds.get(importer.bond_id) if importer and importer.bond_id else None
            if bond is None or bond.bond_type_code != "8" or bond.surety_status != "on_file":
                return {"error": "continuous_bond_required", "condition_code": "208",
                        "severity": "fatal",
                        "narrative_text": "Periodic statement requires continuous bond"}

        stamp = str(paid_at or self._now())
        when = self._parse_date(stamp)
        if when is None:
            return {"error": "invalid_payment_timestamp", "paid_at": stamp}
        due = self._parse_date(statement.due_date)
        balance_before = self._statement_balance(statement)
        amount = payment_amount_usd
        try:
            if amount is None or float(amount) <= 0.0:
                amount = balance_before
            amount = round(float(amount), 2)
        except (TypeError, ValueError):
            return {"error": "invalid_payment_amount", "statement_number": key,
                    "payment_amount_usd": payment_amount_usd}

        days_late = (when - due).days if due is not None and when > due else 0
        interest = 0.0
        if days_late > 0:
            interest = round(amount * ANNUAL_INTEREST_RATE * days_late / 365.0, 2)
        statement.interest_usd = round(statement.interest_usd + interest, 2)
        statement.paid_amount_usd = round(statement.paid_amount_usd + amount, 2)
        balance_after = self._statement_balance(statement)
        if balance_after <= 0.0:
            statement.status = "paid_late" if days_late > 0 else "paid"
        return {
            "statement_number": statement.statement_number,
            "status": statement.status,
            "payment_amount_usd": amount,
            "remaining_balance_usd": balance_after,
            "interest_usd": interest,
            "paid_at": stamp,
        }

    @tool
    def list_csms_messages(self, published_from: Optional[str] = None, published_to: Optional[str] = None,
                           category: Optional[str] = None, affected_hts_prefix: Optional[str] = None,
                           limit: int = 25) -> dict:
        """List inbound CBP CSMS guidance messages.

        Args:
            published_from: Earliest publication date.
            published_to: Latest publication date.
            category: tariff_program, system, entry_summary, cargo_release, isf, drawback or pga.
            affected_hts_prefix: Filter to messages affecting this HTS or Chapter 99 prefix.
            limit: Maximum messages returned.

        Returns:
            Dictionary with the matching messages and their action_required flags.
        """
        start = self._parse_date(published_from)
        end = self._parse_date(published_to)
        wanted_category = str(category or "").strip()
        prefix = str(affected_hts_prefix or "").strip()
        count = max(int(limit or 0), 1)
        results = []
        for key in sorted(self.config.csms_messages):
            message = self.config.csms_messages[key]
            published = self._parse_date(message.published_at)
            if start and (published is None or published < start):
                continue
            if end and (published is None or published > end):
                continue
            if wanted_category and message.category != wanted_category:
                continue
            if prefix and not any(
                str(program).startswith(prefix) or prefix.startswith(str(program))
                for program in message.affected_programs
            ):
                continue
            results.append(message.model_dump())
        return {"messages": results[:count]}

    @tool
    def list_deadlines(self, kind: Optional[str] = None, due_from: Optional[str] = None,
                       due_to: Optional[str] = None, status: Optional[str] = None,
                       subject_id: Optional[str] = None, limit: int = 25) -> dict:
        """List the derived dated obligations across every entity.

        Args:
            kind: isf_filing, entry_summary_filing, psc_window, scheduled_liquidation,
                deemed_liquidation, protest, drawback or statement_payment.
            due_from: Earliest due date.
            due_to: Latest due date.
            status: upcoming, due_soon, met, missed or at_risk.
            subject_id: Shipment, entry, claim or statement identifier.
            limit: Maximum deadlines returned.

        Returns:
            Dictionary with the sweep date and the matching deadlines, each with its
            statutory basis and exposure.
        """
        as_of = self._today().isoformat()
        rows = self._deadlines(as_of)
        wanted_kind = str(kind or "").strip()
        wanted_status = str(status or "").strip()
        wanted_subject = str(subject_id or "").strip()
        start = self._parse_date(due_from)
        end = self._parse_date(due_to)
        count = max(int(limit or 0), 1)
        results = []
        for row in rows:
            if wanted_kind and row["kind"] != wanted_kind:
                continue
            if wanted_status and row["status"] != wanted_status:
                continue
            if wanted_subject and row["subject_id"] != wanted_subject:
                continue
            due = self._parse_date(row["due_date"])
            if start and (due is None or due < start):
                continue
            if end and (due is None or due > end):
                continue
            results.append(row)
        return {"as_of_date": as_of, "deadlines": results[:count]}

    @tool
    def check_compliance(self, as_of_date: Optional[str] = None) -> dict:
        """Run the desk-level compliance sweep and report missed or at-risk obligations.

        Args:
            as_of_date: Date the sweep is run for, defaulting to the desk clock's date.

        Returns:
            Dictionary with the violations (code, subject, message, citations, remedy
            and exposure), the checks that passed and the deadline totals.
        """
        as_of = str(as_of_date or self._today().isoformat())
        today = self._parse_date(as_of) or self._today()
        violations: List[dict] = []
        failed = set()

        for key in sorted(self.config.shipments):
            shipment = self.config.shipments[key]
            if not shipment.isf_required:
                continue
            filing = self.config.isf_filings.get(shipment.isf_number) if shipment.isf_number else None
            accepted = filing is not None and filing.status in ("accepted", "updated")
            due = self._parse_date(shipment.isf_deadline) or self._parse_date(shipment.lading_date)
            if not accepted and due is not None and today > due:
                failed.add("isf_filings")
                violations.append({
                    "code": "ISF_MISSING",
                    "subject_id": shipment.bill_of_lading,
                    "message": "Vessel shipment lacks an accepted ISF-10 and the 24-hour pre-lading deadline has passed.",
                    "citations": ["19 CFR 149.2(b)", "19 CFR 149.3(a)"],
                    "remedy": "file_isf",
                    "exposure_usd": 5000.0,
                })
            elif filing is not None and filing.status == "accepted_late":
                failed.add("isf_filings")
                violations.append({
                    "code": "ISF_LATE",
                    "subject_id": shipment.bill_of_lading,
                    "message": "The ISF was accepted after the 24-hour pre-lading deadline.",
                    "citations": ["19 CFR 149.2(b)(1)"],
                    "remedy": "update_isf",
                    "exposure_usd": 5000.0,
                })

        for key in sorted(self.config.entries):
            entry = self.config.entries[key]
            bond = self.config.bonds.get(entry.bond_id) if entry.bond_id else None
            importer = self.config.importers.get(entry.importer_number)
            filed = entry.status in (
                "accepted", "filed", "psc_filed", "under_cbp_review", "suspended",
                "liquidated", "deemed_liquidated",
            )
            due = self._parse_date(entry.entry_summary_deadline)
            overdue_draft = (not filed) and due is not None and today > due
            filed_late = filed and not entry.filed_within_deadline
            if overdue_draft or filed_late:
                failed.add("entry_summary_filings")
                violations.append({
                    "code": "ENTRY_SUMMARY_LATE",
                    "subject_id": entry.entry_number,
                    "message": (
                        "The entry summary was filed after the 10-working-day deadline."
                        if filed_late else
                        "The entry summary was not filed within 10 working days after the time of entry."
                    ),
                    "citations": ["19 CFR 142.12(b)", "19 CFR 142.15"],
                    "remedy": "file_entry_summary",
                    "exposure_usd": (
                        entry.liquidated_damages_usd
                        if filed_late and entry.liquidated_damages_usd
                        else (bond.bond_amount_usd if bond else 0.0)
                    ),
                })
            if bond is None or bond.surety_status != "on_file" or (
                bond.expiration_date and entry.entry_date and bond.expiration_date < entry.entry_date
            ):
                failed.add("bond_sufficiency")
                violations.append({
                    "code": "BOND_MISSING",
                    "subject_id": entry.entry_number,
                    "message": "The entry has no unexpired, unrevoked bond on file for its importer of record.",
                    "citations": ["19 CFR 142.19", "19 CFR 113.13"],
                    "remedy": "set_importer_bond",
                    "exposure_usd": bond.bond_amount_usd if bond else 0.0,
                })
            if importer is not None and importer.sanctioned and entry.statement is not None \
                    and entry.statement.statement_type == "periodic_monthly":
                failed.add("statement_payments")
                violations.append({
                    "code": "PMS_IOR_SANCTIONED",
                    "subject_id": entry.entry_number,
                    "message": "A periodic monthly statement is assigned to a sanctioned importer of record.",
                    "citations": ["ACE condition 337"],
                    "remedy": "record_duty_payment",
                    "exposure_usd": entry.totals.net_amount_due_usd,
                })
            lines = self._entry_lines(entry.entry_number)
            if entry.entry_type_code in ADCVD_ENTRY_TYPES and not any(
                line.ad_cvd_case_number for line in lines
            ):
                failed.add("ad_cvd_cases")
                violations.append({
                    "code": "AD_CVD_CASE_REQUIRED",
                    "subject_id": entry.entry_number,
                    "message": f"Entry type {entry.entry_type_code} has lines with no AD/CVD case reported.",
                    "citations": ["ACE Error Dictionary condition 706"],
                    "remedy": "set_entry_lines",
                    "exposure_usd": 0.0,
                })
            for line in lines:
                declaration = line.importer_additional_declaration
                exclusion = declaration.product_exclusion_id if declaration else None
                if self._line_in_remedy_scope(line.hts_number) and not line.hts_remedy_number and not exclusion:
                    failed.add("remedy_pairing")
                    violations.append({
                        "code": "REMEDY_HTS_OR_EXCLUSION_MISSING",
                        "subject_id": entry.entry_number,
                        "message": f"Line {line.line_number} is subject to a Chapter 99 remedy and reports neither a remedy HTS nor an exclusion.",
                        "citations": ["ACE Error Dictionary condition 771"],
                        "remedy": "set_entry_lines",
                        "exposure_usd": 0.0,
                    })
            record = self._materialise_liquidation(entry, create=False)
            if record is not None and record.outcome in ("liquidated", "deemed_liquidated"):
                protest_due = self._parse_date(record.protest_due_date)
                protested = any(row.entry_number == entry.entry_number
                                for row in self.config.protests.values())
                if protest_due is not None and today > protest_due and not protested:
                    failed.add("protest_windows")
                    violations.append({
                        "code": "PROTEST_WINDOW_MISSED",
                        "subject_id": entry.entry_number,
                        "message": "The 180-day protest window expired with no protest filed.",
                        "citations": ["19 CFR 159.9(c)(2)", "19 U.S.C. 1514"],
                        "remedy": "file_protest",
                        "exposure_usd": abs(record.net_difference_usd or 0.0),
                    })

        for key in sorted(self.config.drawback_claims):
            claim = self.config.drawback_claims[key]
            due = self._parse_date(claim.claim_due_date)
            if claim.status == "draft" and due is not None and today > due:
                failed.add("drawback_windows")
                violations.append({
                    "code": "DRAWBACK_WINDOW_MISSED",
                    "subject_id": claim.claim_id,
                    "message": "The five-year drawback claim window expired before the claim was transmitted.",
                    "citations": ["19 CFR 190.51"],
                    "remedy": "submit_drawback_claim",
                    "exposure_usd": claim.refund_amount_usd,
                })

        for key in sorted(self.config.statements):
            statement = self.config.statements[key]
            due = self._parse_date(statement.due_date)
            if statement.status == "open" and due is not None and today > due:
                failed.add("statement_payments")
                violations.append({
                    "code": "STATEMENT_OVERDUE",
                    "subject_id": statement.statement_number,
                    "message": "The duty statement payment is past its due date.",
                    "citations": ["19 CFR 24.25"],
                    "remedy": "record_duty_payment",
                    "exposure_usd": self._statement_balance(statement),
                })

        deadlines = self._deadlines(as_of)
        checks = [
            "isf_filings", "entry_summary_filings", "bond_sufficiency", "remedy_pairing",
            "ad_cvd_cases", "liquidation_clocks", "protest_windows", "drawback_windows",
            "statement_payments",
        ]
        totals = {
            "open_deadlines": sum(1 for row in deadlines if row["status"] != "met"),
            "at_risk": sum(1 for row in deadlines if row["status"] == "at_risk"),
            "missed": sum(1 for row in deadlines if row["status"] == "missed"),
            "exposure_usd": round(sum(row["exposure_usd"] for row in violations), 2),
        }
        return {
            "as_of_date": as_of,
            "violations": violations,
            "ok": [name for name in checks if name not in failed],
            "totals": totals,
        }


TOOL_CLASS = CustomsEntryFilingDesk
