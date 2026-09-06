import base64
import re
from datetime import date, timedelta
from typing import Dict, List, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------
SPREADSHEET_ID = "1BxiMVs0XRA5nFMdKvBdBZjgmUUqptlbs74OgvE2upms_tcfm_rfi"
MAILBOX = "tcfm.procurement@traviscountytx.gov"
ENV_CLOCK = "2026-01-09"
DEFAULT_DUE_DATE = "2026-02-06"
BASE_INTERNAL_DATE = 1768053600000  # deterministic epoch-ms base for the RFI mail

VENDOR_IDS = ["ven_siemens", "ven_honeywell", "ven_bosch"]
FACILITY_IDS = ["fac_700lavaca", "fac_btcjc", "fac_elroy"]
CATEGORIES = ["sensors", "gateways", "cloud_subscription", "installation", "maintenance"]
REQUEST_CATEGORIES = ["capability_sheet", "gateway_interoperability", "ballpark_quote"]
DEVICE_CATEGORIES = ["sensor", "gateway", "cloud_platform", "control_unit", "system"]
PROTOCOLS = ["BACnet", "Modbus", "OPC UA", "SNMP", "MQTT", "REST API", "LonWorks", "S-Bus", "proprietary"]
UL_LISTINGS = ["UL 864", "UL 827", "UL 2524", "UL 294", "pending"]
PATHWAY_CLASSES = ["Class A", "Class B", "Class X", "Level 0", "Level 1", "Level 2", "Level 3"]
QUOTE_FREQUENCIES = ["one_time", "monthly", "annual"]

# ---------------------------------------------------------------------------
# Database Schema (Pydantic v2 models)
# ---------------------------------------------------------------------------
class VendorContact(BaseModel):
    """RFI recipient mailbox plus region/role."""
    id: str = Field(..., description="Primary key, e.g. vc_siemens_1")
    vendor_id: str = Field(..., description="Foreign key to Vendor.id")
    name: str = Field(..., description="Contact person name")
    role: str = Field(..., description="Role, e.g. Regional Sales Engineer — Fire Safety")
    email: str = Field(..., description="RFI recipient email address")


class Vendor(BaseModel):
    """Seeded read-only catalog of the solicited manufacturers."""
    id: str = Field(..., description="Primary key, one of ven_siemens, ven_honeywell, ven_bosch")
    name: str = Field(..., description="Manufacturer business name")
    product_lines: List[str] = Field(default_factory=list, description="Fire-safety product lines")
    gateway_models: List[str] = Field(default_factory=list, description="Gateway / IP communicator models")
    cloud_platform: str = Field(default="", description="Vendor cloud/remote platform")
    website: str = Field(default="", description="Official product or contact URL")
    contacts: List[VendorContact] = Field(default_factory=list, description="Embedded VendorContact objects")
    contact_count: int = Field(default=0, ge=0, description="Derived count of embedded contacts")


class Facility(BaseModel):
    """County facility scope for the RFI and cost benchmarking."""
    id: str = Field(..., description="Primary key, e.g. fac_700lavaca")
    name: str = Field(..., description="Facility name")
    total_square_feet: int = Field(..., ge=0, description="Gross square feet")
    floors: int = Field(..., ge=0, description="Number of floors")
    fmd_building_id: Optional[str] = Field(default=None, description="Cross-reference to TravisCountyFMD building inventory")


class RfiRecipient(BaseModel):
    """Per-vendor RFI status unit."""
    id: str = Field(..., description="Primary key, e.g. rrec_1")
    rfi_id: str = Field(..., description="Foreign key to Rfi.id")
    vendor_id: str = Field(..., description="Foreign key to Vendor.id")
    contact_id: str = Field(default="", description="Foreign key to VendorContact.id used for dispatch")
    thread_id: Optional[str] = Field(default=None, description="Gmail thread id set by send_rfi")
    status: str = Field(default="pending_send", description="pending_send, sent, acknowledged, responded, no_response")
    sent_at: Optional[str] = Field(default=None, description="Datetime when the RFI was dispatched")
    acknowledged_at: Optional[str] = Field(default=None, description="Datetime when an acknowledgment was processed")
    responded_at: Optional[str] = Field(default=None, description="Datetime when a response record was created")
    response_notes: Optional[str] = Field(default=None, description="Optional notes attached to the vendor response")


class Rfi(BaseModel):
    """Solicitation record anchoring vendor correspondence and responses."""
    id: str = Field(..., description="Primary key, e.g. rfi_2026_001")
    rfi_number: str = Field(..., description="Auto-generated solicitation number, e.g. RFI-2026-001")
    title: str = Field(..., description="Solicitation title")
    description: Optional[str] = Field(default=None, description="Free-text scope description")
    issue_date: str = Field(..., description="Environment-clock issue date")
    due_date: str = Field(..., description="Response due date")
    status: str = Field(default="draft", description="draft, sent, responses_open, responses_closed, evaluated")
    request_categories: List[str] = Field(default_factory=list, description="Requested response types")
    facility_ids: List[str] = Field(default_factory=list, description="Facilities in scope")
    mailbox: str = Field(default=MAILBOX, description="Procurement mailbox")
    recipients: List[RfiRecipient] = Field(default_factory=list, description="One RfiRecipient per vendor")
    notes: Optional[str] = Field(default=None, description="Optional procurement notes")


class CapabilitySheet(BaseModel):
    """Vendor capability/product documentation record (request category 1)."""
    id: str = Field(..., description="Primary key, e.g. cs_001")
    rfi_id: str = Field(..., description="Foreign key to Rfi.id")
    vendor_id: str = Field(..., description="Foreign key to Vendor.id")
    device_category: str = Field(..., description="sensor, gateway, cloud_platform, control_unit, system")
    document_title: str = Field(..., description="Document title")
    file_reference: str = Field(..., description="Attachment reference")
    received_date: str = Field(..., description="Date received")
    status: str = Field(default="received", description="received or reviewed")
    notes: Optional[str] = Field(default=None, description="Optional notes, including late flag when applicable")


class GatewayInterop(BaseModel):
    """Gateway interoperability details (request category 2)."""
    id: str = Field(..., description="Primary key, e.g. gi_002")
    rfi_id: str = Field(..., description="Foreign key to Rfi.id")
    vendor_id: str = Field(..., description="Foreign key to Vendor.id")
    gateway_model: str = Field(..., description="Gateway model name")
    protocols: List[str] = Field(default_factory=list, description="One or more allowed protocol enums")
    cloud_platform: str = Field(default="", description="Cloud platform associated with the gateway")
    api_documented: bool = Field(default=False, description="Whether the API is documented")
    ul_listings: List[str] = Field(default_factory=list, description="Allowed UL listing enums")
    nfpa_72_pathway_class: str = Field(default="", description="NFPA 72 pathway class / level")
    cybersecurity: str = Field(default="", description="Cybersecurity claim text")
    supervising_station_compatible: bool = Field(default=False, description="If true requires UL 827")
    received_date: str = Field(..., description="Date received")
    notes: Optional[str] = Field(default=None, description="Optional technical notes")


class Quote(BaseModel):
    """Vendor ballpark quote line (request category 3)."""
    id: str = Field(..., description="Primary key, e.g. qt_007")
    rfi_id: str = Field(..., description="Foreign key to Rfi.id")
    vendor_id: str = Field(..., description="Foreign key to Vendor.id")
    category: str = Field(..., description="sensors, gateways, cloud_subscription, installation, maintenance")
    item: str = Field(..., description="Quoted line item description")
    quantity: float = Field(..., gt=0, description="Positive quantity")
    unit_cost: float = Field(..., ge=0, description="Non-negative unit cost")
    frequency: str = Field(..., description="one_time, monthly, or annual")
    monthly_amount: float = Field(default=0.0, ge=0, description="Derived monthly cost")
    annual_amount: float = Field(default=0.0, ge=0, description="Derived monthly_amount * 12")
    currency: str = Field(default="USD", description="Currency code")
    status: str = Field(default="submitted", description="draft, submitted, evaluated, declined")
    submitted_date: str = Field(..., description="Date quote was recorded")
    valid_until: str = Field(..., description="Quote validity date")
    spreadsheet_range: str = Field(default="", description="Vendor Quotes sheet range containing this quote")
    declined_reason: Optional[str] = Field(default=None, description="Required when status transitions to declined")
    notes: Optional[str] = Field(default=None, description="Optional quote notes")


class CostBenchmark(BaseModel):
    """Seeded commercial fire alarm cost reference."""
    id: str = Field(..., description="Primary key, e.g. cb_2")
    benchmark: str = Field(..., description="Benchmark name")
    component: str = Field(..., description="Enum key used in filters, e.g. addressable_system_new_install")
    unit: str = Field(..., description="Unit, e.g. $/sf")
    low: float = Field(..., ge=0, description="Low end of the cost band")
    high: float = Field(..., ge=0, description="High end of the cost band")
    source: str = Field(..., description="Source citation")


class TypedValue(BaseModel):
    """One of stringValue/numberValue/boolValue/formulaValue (Google Sheets cell value)."""
    stringValue: Optional[str] = Field(default=None, description="String cell value")
    numberValue: Optional[float] = Field(default=None, description="Numeric cell value")
    boolValue: Optional[bool] = Field(default=None, description="Boolean cell value")
    formulaValue: Optional[str] = Field(default=None, description="Formula text starting with '=' ")


class CellValue(BaseModel):
    """A spreadsheet cell with user-entered, effective, and formatted values."""
    userEnteredValue: Optional[TypedValue] = Field(default=None, description="Value as entered by the user")
    effectiveValue: Optional[TypedValue] = Field(default=None, description="Computed effective value")
    formattedValue: Optional[str] = Field(default=None, description="Formatted display string")


class RowData(BaseModel):
    """A row of spreadsheet cell values."""
    values: List[CellValue] = Field(default_factory=list, description="Cell values in the row")


class SheetData(BaseModel):
    """Grid data for a sheet (data[0])."""
    rowData: List[RowData] = Field(default_factory=list, description="Rows of cell data")


class GridProperties(BaseModel):
    """Grid dimensions of a sheet."""
    rowCount: int = Field(default=0, ge=0, description="Number of rows")
    columnCount: int = Field(default=0, ge=0, description="Number of columns")
    frozenRowCount: int = Field(default=0, ge=0, description="Number of frozen rows")


class SheetProperties(BaseModel):
    """Properties of a sheet."""
    sheetId: int = Field(..., ge=0, description="Sheet id")
    title: str = Field(..., description="Sheet title")
    index: int = Field(..., ge=0, description="Sheet index")
    sheetType: str = Field(default="GRID", description="Sheet type")
    gridProperties: GridProperties = Field(default_factory=GridProperties, description="Grid dimensions")


class Sheet(BaseModel):
    """A single GRID sheet in the spreadsheet."""
    properties: SheetProperties = Field(..., description="Sheet properties")
    data: List[SheetData] = Field(default_factory=list, description="Sheet data (data[0] holds the grid)")


class GridRange(BaseModel):
    """A rectangular range on a sheet (0-indexed)."""
    sheetId: int = Field(..., ge=0, description="Sheet id")
    startRowIndex: int = Field(default=0, ge=0, description="Start row (inclusive)")
    endRowIndex: int = Field(default=0, ge=0, description="End row (exclusive)")
    startColumnIndex: int = Field(default=0, ge=0, description="Start column (inclusive)")
    endColumnIndex: int = Field(default=0, ge=0, description="End column (exclusive)")


class NamedRange(BaseModel):
    """A named range on the spreadsheet."""
    namedRangeId: str = Field(..., description="Named range id")
    name: str = Field(..., description="Named range name")
    range: GridRange = Field(..., description="Referenced grid range")


class SpreadsheetProperties(BaseModel):
    """Spreadsheet-level properties."""
    title: str = Field(default="TCFM IoT Detection Layer — RFI Cost Model", description="Spreadsheet title")
    locale: str = Field(default="en_US", description="Spreadsheet locale")
    timeZone: str = Field(default="America/Chicago", description="Spreadsheet time zone")
    autoRecalc: str = Field(default="ON_CHANGE", description="Auto-recalculation setting")


class Spreadsheet(BaseModel):
    """Faithful Google Sheets API v4 data model for the cost model."""
    spreadsheet_id: str = Field(default=SPREADSHEET_ID, description="Spreadsheet id (Google Sheets ID pattern)")
    properties: SpreadsheetProperties = Field(default_factory=SpreadsheetProperties, description="Spreadsheet properties")
    sheets: List[Sheet] = Field(default_factory=list, description="The five GRID sheets")
    namedRanges: List[NamedRange] = Field(default_factory=list, description="Named ranges")
    spreadsheetUrl: str = Field(default=f"https://docs.google.com/spreadsheets/d/{SPREADSHEET_ID}/edit", description="Edit URL")


class GmailHeader(BaseModel):
    """A Gmail message header."""
    name: str = Field(..., description="Header name, e.g. From")
    value: str = Field(..., description="Header value")


class GmailBody(BaseModel):
    """A Gmail message body part."""
    size: int = Field(default=0, ge=0, description="Body size")
    data: str = Field(default="", description="Base64-encoded body data")


class GmailPayload(BaseModel):
    """A Gmail message payload."""
    mimeType: str = Field(default="text/plain", description="MIME type")
    headers: List[GmailHeader] = Field(default_factory=list, description="Message headers")
    body: GmailBody = Field(default_factory=GmailBody, description="Message body")


class GmailMessage(BaseModel):
    """A Gmail message."""
    id: str = Field(..., description="Message id")
    threadId: str = Field(..., description="Thread id")
    labelIds: List[str] = Field(default_factory=list, description="Applied label ids")
    snippet: str = Field(default="", description="Message snippet")
    payload: GmailPayload = Field(default_factory=GmailPayload, description="Message payload")
    internalDate: str = Field(default="", description="Internal date in epoch millis")


class GmailThread(BaseModel):
    """A Gmail thread."""
    id: str = Field(..., description="Thread id")
    historyId: str = Field(default="", description="History id")
    messages: List[GmailMessage] = Field(default_factory=list, description="Messages in the thread")
    snippet: str = Field(default="", description="Thread snippet (last message snippet)")


class ProcurementState(BaseModel):
    """Top-level state model for the Travis County Fire Marshal procurement environment."""
    current_time: str = Field(default=ENV_CLOCK, description="Environment clock (ISO date)")
    next_rfi_seq: int = Field(default=1, ge=1, description="RFI id counter")
    next_recipient_seq: int = Field(default=1, ge=1, description="RfiRecipient id counter")
    next_capability_seq: int = Field(default=1, ge=1, description="CapabilitySheet id counter")
    next_gateway_seq: int = Field(default=1, ge=1, description="GatewayInterop id counter")
    next_quote_seq: int = Field(default=1, ge=1, description="Quote id counter")
    next_thread_seq: int = Field(default=1, ge=1, description="Gmail thread id counter")
    next_message_seq: int = Field(default=1, ge=1, description="Gmail message id counter")
    next_history_seq: int = Field(default=1, ge=1, description="Gmail history id counter")
    vendors: Dict[str, Vendor] = Field(default_factory=dict, description="Seeded vendor catalog keyed by id")
    facilities: Dict[str, Facility] = Field(default_factory=dict, description="Facility inventory keyed by id")
    rfis: Dict[str, Rfi] = Field(default_factory=dict, description="RFI records keyed by id")
    capability_sheets: Dict[str, CapabilitySheet] = Field(default_factory=dict, description="Capability sheet records keyed by id")
    gateway_interops: Dict[str, GatewayInterop] = Field(default_factory=dict, description="Gateway interop records keyed by id")
    quotes: Dict[str, Quote] = Field(default_factory=dict, description="Quote records keyed by id")
    cost_benchmarks: Dict[str, CostBenchmark] = Field(default_factory=dict, description="Cost benchmark table keyed by id")
    threads: Dict[str, GmailThread] = Field(default_factory=dict, description="Gmail threads keyed by thread id")
    spreadsheet: Spreadsheet = Field(default_factory=Spreadsheet, description="Google Sheets cost-model spreadsheet")


# ---------------------------------------------------------------------------
# Seed helpers
# ---------------------------------------------------------------------------
def _fmt_num(v: float) -> str:
    if abs(v - round(v)) < 1e-9:
        return f"{v:.0f}"
    return f"{v:.2f}"


def _fmt_money(v: float) -> str:
    return f"{v:.2f}"


def _mk_str(v: str) -> CellValue:
    return CellValue(userEnteredValue=TypedValue(stringValue=v), effectiveValue=TypedValue(stringValue=v), formattedValue=v)


def _mk_num(v: float) -> CellValue:
    return CellValue(userEnteredValue=TypedValue(numberValue=v), effectiveValue=TypedValue(numberValue=v), formattedValue=_fmt_num(v))


def _mk_bool(v: bool) -> CellValue:
    return CellValue(userEnteredValue=TypedValue(boolValue=v), effectiveValue=TypedValue(boolValue=v), formattedValue="TRUE" if v else "FALSE")


def _mk_formula(f: str) -> CellValue:
    return CellValue(userEnteredValue=TypedValue(formulaValue=f))


def _make_sheet(sheet_id: int, title: str, rows: List[list], row_count: int, col_count: int) -> Sheet:
    row_data = []
    for row in rows:
        values = []
        for v in row:
            if isinstance(v, str) and v.startswith("="):
                values.append(_mk_formula(v))
            elif isinstance(v, bool):
                values.append(_mk_bool(v))
            elif isinstance(v, (int, float)):
                values.append(_mk_num(float(v)))
            else:
                values.append(_mk_str(str(v)))
        row_data.append(RowData(values=values))
    while len(row_data) < row_count:
        row_data.append(RowData(values=[]))
    return Sheet(
        properties=SheetProperties(
            sheetId=sheet_id,
            title=title,
            index=sheet_id,
            sheetType="GRID",
            gridProperties=GridProperties(rowCount=row_count, columnCount=col_count, frozenRowCount=1),
        ),
        data=[SheetData(rowData=row_data)],
    )


LINE_ITEM_SEED = [
    ("li_001", "sensors", "Addressable photoelectric smoke detector", 1150, "ea", 92.0, "one_time"),
    ("li_002", "sensors", "Addressable heat detector", 320, "ea", 78.0, "one_time"),
    ("li_003", "sensors", "Duct smoke detector w/ relay", 45, "ea", 260.0, "one_time"),
    ("li_004", "sensors", "Manual pull station", 180, "ea", 150.0, "one_time"),
    ("li_005", "sensors", "Monitor/control module", 260, "ea", 65.0, "one_time"),
    ("li_006", "cloud_subscription", "Device cloud monitoring subscription", 1955, "ea", 0.85, "monthly"),
    ("li_007", "cloud_subscription", "Platform license", 3, "ea", 180.0, "monthly"),
    ("li_008", "gateways", "IoT gateway", 3, "ea", 1450.0, "one_time"),
    ("li_009", "gateways", "Cellular backup communicator", 3, "ea", 850.0, "one_time"),
    ("li_010", "gateways", "POE switch", 3, "ea", 1100.0, "one_time"),
    ("li_011", "installation", "Device installation labor", 1955, "ea", 55.0, "one_time"),
    ("li_012", "installation", "Cable/conduit", 962376, "sf", 0.12, "one_time"),
    ("li_013", "installation", "System commissioning", 3, "bldg", 4800.0, "one_time"),
    ("li_014", "maintenance", "NFPA 72 annual inspection & testing", 962376, "sf", 0.035, "annual"),
    ("li_015", "maintenance", "Preventive maintenance contract", 3, "bldg", 6500.0, "annual"),
    ("li_016", "maintenance", "Panel battery reserve", 9, "panel", 180.0, "annual"),
]

BENCHMARK_SEED = [
    ("cb_1", "Conventional fire alarm system, new install", "conventional_system_new_install", "$/sf", 0.55, 1.10),
    ("cb_2", "Addressable fire alarm system, new install", "addressable_system_new_install", "$/sf", 1.20, 2.50),
    ("cb_3", "Addressable w/ voice evacuation", "addressable_voice_new_install", "$/sf", 2.00, 4.00),
    ("cb_4", "Addressable retrofit / expansion", "addressable_retrofit", "$/sf", 0.75, 1.50),
    ("cb_5", "Aspirating (VESDA-class) detection", "aspirating_detection", "$/sf", 1.50, 3.00),
    ("cb_6", "Wireless initiating device add-on", "wireless_add_on", "$/device", 40.0, 90.0),
    ("cb_7", "Addressable smoke detector, installed", "smoke_detector_installed", "$/ea", 95.0, 160.0),
    ("cb_8", "Addressable heat detector, installed", "heat_detector_installed", "$/ea", 75.0, 120.0),
    ("cb_9", "Duct smoke detector w/ relay, installed", "duct_detector_installed", "$/ea", 180.0, 320.0),
    ("cb_10", "Manual pull station, installed", "pull_station_installed", "$/ea", 120.0, 220.0),
    ("cb_11", "Horn/strobe notification appliance, installed", "notification_installed", "$/ea", 70.0, 140.0),
    ("cb_12", "Addressable FACP control panel", "facp_addressable", "$/ea", 2500.0, 8000.0),
    ("cb_13", "IoT gateway / IP communicator", "iot_gateway", "$/ea", 600.0, 1800.0),
    ("cb_14", "Central station monitoring", "central_station_monitoring", "$/mo/system", 25.0, 60.0),
    ("cb_15", "NFPA 72 annual inspection & testing", "annual_inspection_testing", "$/sf/yr", 0.02, 0.06),
    ("cb_16", "Panel battery replacement cycle", "battery_replacement", "$/panel", 150.0, 400.0),
]

BENCHMARK_SOURCE = "RSMeans/Gordian commercial fire alarm cost data"


def _seed_vendors() -> Dict[str, Vendor]:
    vendors = {}
    siemens = Vendor(
        id="ven_siemens",
        name="Siemens Smart Infrastructure",
        product_lines=["Cerberus FIT", "Cerberus PRO", "Desigo Fire Safety", "Siemens Xcelerator / Cerberus Cloud"],
        gateway_models=["Cerberus FIT gateway", "OZW772 web server"],
        cloud_platform="Siemens Xcelerator / Cerberus Cloud",
        website="https://www.siemens.com/fire-safety",
        contacts=[
            VendorContact(id="vc_siemens_1", vendor_id="ven_siemens", name="Alex Rivera",
                          role="Regional Sales Engineer — Fire Safety", email="siemens.fire.quote.us@siemens.com")
        ],
    )
    siemens.contact_count = len(siemens.contacts)
    vendors[siemens.id] = siemens

    honeywell = Vendor(
        id="ven_honeywell",
        name="Honeywell Building Technologies",
        product_lines=["Notifier NFS2-3030", "Fire-Lite", "Gamewell-FCI", "Honeywell CLSS"],
        gateway_models=["CLSS Gateway", "IPGSM-DP"],
        cloud_platform="Honeywell Forge / CLSS cloud",
        website="https://www.honeywell.com/us/en/building-technologies",
        contacts=[
            VendorContact(id="vc_honeywell_1", vendor_id="ven_honeywell", name="Jordan Lee",
                          role="Quotes & Estimating", email="notifier.estimating@honeywell.com")
        ],
    )
    honeywell.contact_count = len(honeywell.contacts)
    vendors[honeywell.id] = honeywell

    bosch = Vendor(
        id="ven_bosch",
        name="Bosch Building Technologies",
        product_lines=["FPA-5000", "FPA-1200", "AVENAR detector 8000/9000", "BIS"],
        gateway_models=["BIS server gateway", "FMM-5000 Ethernet module"],
        cloud_platform="Bosch Remote Portal",
        website="https://www.boschsecurity.com",
        contacts=[
            VendorContact(id="vc_bosch_1", vendor_id="ven_bosch", name="Maya Chen",
                          role="Fire Alarm Systems Engineer", email="bosch.fire.us@bosch.com")
        ],
    )
    bosch.contact_count = len(bosch.contacts)
    vendors[bosch.id] = bosch
    return vendors


def _seed_facilities() -> Dict[str, Facility]:
    return {
        "fac_700lavaca": Facility(id="fac_700lavaca", name="700 Lavaca Administration Building",
                                  total_square_feet=366376, floors=15, fmd_building_id="bld_700lavaca"),
        "fac_btcjc": Facility(id="fac_btcjc", name="Blackwell-Thurman Criminal Justice Center",
                              total_square_feet=580000, floors=11, fmd_building_id="bld_btcjc"),
        "fac_elroy": Facility(id="fac_elroy", name="Elroy Community Library",
                              total_square_feet=16000, floors=1, fmd_building_id="bld_elroy"),
    }


def _seed_benchmarks() -> Dict[str, CostBenchmark]:
    result = {}
    for bid, bench, comp, unit, low, high in BENCHMARK_SEED:
        result[bid] = CostBenchmark(id=bid, benchmark=bench, component=comp, unit=unit, low=low, high=high, source=BENCHMARK_SOURCE)
    return result


def _build_line_items_sheet() -> Sheet:
    header = ["ID", "Category", "Item", "Qty", "Unit", "Unit Cost", "Frequency", "Monthly Cost", "Annual Cost", "Quote Source"]
    rows = [header]
    for i, (lid, cat, item, qty, unit, cost, freq) in enumerate(LINE_ITEM_SEED):
        r = i + 2
        rows.append([
            lid, cat, item, qty, unit, cost, freq,
            f'=IF(G{r}="monthly",D{r}*F{r},IF(G{r}="annual",D{r}*F{r}/12,IF(G{r}="one_time",D{r}*F{r}/12,0)))',
            f'=H{r}*12',
            "",
        ])
    return _make_sheet(0, "Line Items", rows, 40, 10)


def _build_vendor_quotes_sheet() -> Sheet:
    header = ["Quote ID", "Vendor", "Category", "Item", "Qty", "Unit Cost", "Frequency", "Monthly", "Annual", "Status", "Valid Until"]
    return _make_sheet(1, "Vendor Quotes", [header], 30, 11)


def _build_benchmarks_sheet() -> Sheet:
    header = ["Benchmark", "Component", "Unit", "Low", "High", "Source"]
    rows = [header]
    for bid, bench, comp, unit, low, high in BENCHMARK_SEED:
        rows.append([bench, comp, unit, low, high, BENCHMARK_SOURCE])
    return _make_sheet(2, "Benchmarks", rows, 20, 6)


def _build_monthly_rollup_sheet() -> Sheet:
    header = ["Category"] + ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"] + ["Annual", "$/sf"]
    rows = [header]
    for i, cat in enumerate(CATEGORIES):
        r = i + 2
        row = [cat,
               f"=SUMIF('Line Items'!$B$2:$B$17,\"{cat}\",'Line Items'!$H$2:$H$17)"]
        for _ in range(11):
            row.append(f"=B{r}")
        row.append(f"=SUM(B{r}:M{r})")
        row.append(f"=N{r}/SUM($B$12:$B$14)")
        rows.append(row)
    total_row = ["Total"]
    for col in ["B", "C", "D", "E", "F", "G", "H", "I", "J", "K", "L", "M"]:
        total_row.append(f"=SUM({col}2:{col}6)")
    total_row.append("=SUM(B7:M7)")
    total_row.append("=N7/SUM($B$12:$B$14)")
    rows.append(total_row)
    rows.append([])
    rows.append([])
    rows.append([])
    rows.append(["Facility", "Square Feet"])
    rows.append(["700 Lavaca Administration Building", 366376])
    rows.append(["Blackwell-Thurman Criminal Justice Center", 580000])
    rows.append(["Elroy Community Library", 16000])
    return _make_sheet(3, "Monthly Rollup", rows, 14, 15)


def _build_rfi_summary_sheet() -> Sheet:
    header = ["Vendor", "Recipient Status", "Capability Sheets", "Gateway Interops", "Quote Total (Annual)", "Protocols", "Pathway Class", "UL Listings"]
    rows = [header]
    for name in ["Siemens Smart Infrastructure", "Honeywell Building Technologies", "Bosch Building Technologies"]:
        rows.append([name, "pending_send", 0, 0, 0, "", "", ""])
    return _make_sheet(4, "RFI Summary", rows, 10, 8)


def _seed_spreadsheet() -> Spreadsheet:
    sheets = [
        _build_line_items_sheet(),
        _build_vendor_quotes_sheet(),
        _build_benchmarks_sheet(),
        _build_monthly_rollup_sheet(),
        _build_rfi_summary_sheet(),
    ]
    named_ranges = [
        NamedRange(namedRangeId="nr_1", name="LineItemsData", range=GridRange(sheetId=0, startRowIndex=0, endRowIndex=40, startColumnIndex=0, endColumnIndex=10)),
        NamedRange(namedRangeId="nr_2", name="VendorQuoteData", range=GridRange(sheetId=1, startRowIndex=0, endRowIndex=30, startColumnIndex=0, endColumnIndex=11)),
        NamedRange(namedRangeId="nr_3", name="BenchmarkData", range=GridRange(sheetId=2, startRowIndex=0, endRowIndex=20, startColumnIndex=0, endColumnIndex=6)),
        NamedRange(namedRangeId="nr_4", name="MonthlyRollupData", range=GridRange(sheetId=3, startRowIndex=0, endRowIndex=14, startColumnIndex=0, endColumnIndex=14)),
        NamedRange(namedRangeId="nr_5", name="FacilitySquareFeet", range=GridRange(sheetId=3, startRowIndex=11, endRowIndex=14, startColumnIndex=1, endColumnIndex=2)),
    ]
    return Spreadsheet(
        spreadsheet_id=SPREADSHEET_ID,
        properties=SpreadsheetProperties(title="TCFM IoT Detection Layer — RFI Cost Model"),
        sheets=sheets,
        namedRanges=named_ranges,
        spreadsheetUrl=f"https://docs.google.com/spreadsheets/d/{SPREADSHEET_ID}/edit",
    )


# ---------------------------------------------------------------------------
# Environment class
# ---------------------------------------------------------------------------
class TravisCountyFireMarshalProcurement:
    """Procurement + spreadsheet environment for Travis County Fire Marshal's Office."""

    def __init__(self, config: dict):
        self.config = ProcurementState(**config)
        if not self.config.vendors:
            self.config.vendors = _seed_vendors()
        if not self.config.facilities:
            self.config.facilities = _seed_facilities()
        if not self.config.cost_benchmarks:
            self.config.cost_benchmarks = _seed_benchmarks()
        if not self.config.spreadsheet.sheets:
            self.config.spreadsheet = _seed_spreadsheet()
        self._recompute_spreadsheet()

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------
    def _error(self, code: int, message: str, status: str) -> dict:
        return {"error": {"code": code, "message": message, "status": status, "details": []}}

    def _add_days(self, d: str, n: int) -> str:
        return (date.fromisoformat(d) + timedelta(days=n)).isoformat()

    def _days_between(self, d1: str, d2: str) -> int:
        try:
            return (date.fromisoformat(d2) - date.fromisoformat(d1)).days
        except ValueError:
            return 0

    def _flags_late(self, notes: Optional[str]) -> bool:
        return bool(notes) and "late" in notes.lower()

    def _col_to_idx(self, col_str: str) -> int:
        idx = 0
        for ch in col_str.upper():
            idx = idx * 26 + (ord(ch) - ord("A") + 1)
        return idx - 1

    def _col_letter(self, idx: int) -> str:
        s = ""
        idx += 1
        while idx > 0:
            idx, rem = divmod(idx - 1, 26)
            s = chr(ord("A") + rem) + s
        return s

    def _parse_cell_part(self, part: str):
        m = re.match(r"^([A-Za-z]+)(\d*)$", part.strip())
        if not m:
            raise ValueError(f"bad cell {part}")
        col = self._col_to_idx(m.group(1))
        row = int(m.group(2)) - 1 if m.group(2) else None
        return col, row

    def _parse_a1_range(self, s: str):
        s = s.strip()
        if "!" in s:
            sheet, rest = s.split("!", 1)
            if sheet.startswith("'") and sheet.endswith("'"):
                sheet = sheet[1:-1]
        else:
            sheet = self.config.spreadsheet.sheets[0].properties.title if self.config.spreadsheet.sheets else "Line Items"
            rest = s
        rest = rest.replace("$", "")
        sheet_obj = self._sheet_by_title(sheet)
        if sheet_obj is None:
            raise ValueError(f"unknown sheet {sheet}")
        if ":" not in rest and not re.search(r"\d", rest):
            # bare sheet name refers to the whole sheet
            grid = sheet_obj.properties.gridProperties
            return sheet, 0, 0, grid.rowCount - 1, grid.columnCount - 1
        if ":" in rest:
            left, right = rest.split(":", 1)
            c1, r1 = self._parse_cell_part(left)
            c2, r2 = self._parse_cell_part(right)
            grid = sheet_obj.properties.gridProperties
            r1 = r1 if r1 is not None else 0
            r2 = r2 if r2 is not None else grid.rowCount - 1
            if r2 < r1:
                r2 = r1
            if c2 < c1:
                c2 = c1
            return sheet, r1, c1, r2, c2
        c1, r1 = self._parse_cell_part(rest)
        if r1 is None:
            raise ValueError(f"bad anchor {rest}")
        return sheet, r1, c1, r1, c1

    def _sheet_by_title(self, title: str) -> Optional[Sheet]:
        for s in self.config.spreadsheet.sheets:
            if s.properties.title == title:
                return s
        return None

    def _sheet_by_id(self, sid: int) -> Optional[Sheet]:
        for s in self.config.spreadsheet.sheets:
            if s.properties.sheetId == sid:
                return s
        return None

    def _used_rows(self, sheet: Sheet) -> int:
        count = 0
        for row in sheet.data[0].rowData:
            if any(cell.userEnteredValue is not None and
                   (cell.userEnteredValue.stringValue is not None or cell.userEnteredValue.numberValue is not None
                    or cell.userEnteredValue.boolValue is not None or cell.userEnteredValue.formulaValue is not None)
                   for cell in row.values):
                count += 1
        return count

    def _used_cols(self, sheet: Sheet) -> int:
        max_col = 0
        for row in sheet.data[0].rowData:
            for idx, cell in enumerate(row.values):
                if cell.userEnteredValue is not None and (
                        cell.userEnteredValue.stringValue is not None or cell.userEnteredValue.numberValue is not None
                        or cell.userEnteredValue.boolValue is not None or cell.userEnteredValue.formulaValue is not None):
                    max_col = max(max_col, idx + 1)
        return max_col

    def _ensure_cell(self, sheet: Sheet, r: int, c: int):
        data = sheet.data[0]
        while len(data.rowData) <= r:
            data.rowData.append(RowData(values=[]))
        row = data.rowData[r]
        while len(row.values) <= c:
            row.values.append(CellValue())

    def _get_cell_or_none(self, sheet_title: str, r: int, c: int) -> Optional[CellValue]:
        sheet = self._sheet_by_title(sheet_title)
        if sheet is None or not sheet.data:
            return None
        data = sheet.data[0]
        if r < 0 or r >= len(data.rowData):
            return None
        row = data.rowData[r]
        if c < 0 or c >= len(row.values):
            return None
        return row.values[c]

    def _cell_value_at(self, sheet_title: str, r: int, c: int):
        cell = self._get_cell_or_none(sheet_title, r, c)
        if cell is None:
            return 0
        tv = cell.effectiveValue if cell.effectiveValue is not None else cell.userEnteredValue
        if tv is None:
            return 0
        if tv.numberValue is not None:
            return tv.numberValue
        if tv.boolValue is not None:
            return tv.boolValue
        if tv.stringValue is not None:
            return tv.stringValue
        if tv.formulaValue is not None:
            try:
                return self._eval_formula(sheet_title, tv.formulaValue)
            except Exception:
                return 0
        return 0

    def _cell_value_str(self, sheet_title: str, r: int, c: int) -> str:
        v = self._cell_value_at(sheet_title, r, c)
        if isinstance(v, str):
            return v
        if isinstance(v, bool):
            return "TRUE" if v else "FALSE"
        if v is None:
            return ""
        return str(v)

    def _cell_value_num(self, sheet_title: str, r: int, c: int) -> float:
        v = self._cell_value_at(sheet_title, r, c)
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            return float(v)
        if isinstance(v, bool):
            return 1.0 if v else 0.0
        try:
            return float(v)
        except (TypeError, ValueError):
            return 0.0

    # ---- formula evaluator -------------------------------------------------
    def _tokenize(self, s: str) -> list:
        tokens = []
        i = 0
        n = len(s)
        while i < n:
            ch = s[i]
            if ch.isspace():
                i += 1
                continue
            if ch == '"':
                j = i + 1
                while j < n and s[j] != '"':
                    j += 1
                tokens.append(("STRING", s[i + 1:j]))
                i = j + 1
                continue
            if ch == "'":
                j = i + 1
                while j < n and s[j] != "'":
                    j += 1
                tokens.append(("SHEET", s[i + 1:j]))
                i = j + 1
                continue
            if ch.isdigit() or (ch == "." and i + 1 < n and s[i + 1].isdigit()):
                j = i
                while j < n and (s[j].isdigit() or s[j] == "."):
                    j += 1
                tokens.append(("NUMBER", s[i:j]))
                i = j
                continue
            if ch == "$" or ch.isalpha() or ch == "_":
                j = i
                while j < n and (s[j].isalnum() or s[j] == "_" or s[j] == "." or s[j] == "$"):
                    j += 1
                tokens.append(("IDENT", s[i:j].replace("$", "")))
                i = j
                continue
            if ch == ":":
                tokens.append(("COLON", ch))
                i += 1
                continue
            two = s[i:i + 2]
            if two in ("<=", ">=", "<>"):
                tokens.append(("OP", two))
                i += 2
                continue
            if ch in "+-*/()=<>!,":
                tokens.append(("OP", ch))
                i += 1
                continue
            i += 1
        return tokens

    def _eval_formula(self, sheet_title: str, formula: str):
        s = formula.strip()
        if s.startswith("="):
            s = s[1:]
        tokens = self._tokenize(s)
        if not tokens:
            return 0
        try:
            val, _ = self._eval_expr(sheet_title, tokens, 0)
            return val
        except Exception:
            return 0

    def _eval_expr(self, sheet_title: str, tokens: list, pos: int):
        return self._eval_comparison(sheet_title, tokens, pos)

    def _eval_comparison(self, sheet_title: str, tokens: list, pos: int):
        left, pos = self._eval_additive(sheet_title, tokens, pos)
        if pos < len(tokens) and tokens[pos][0] == "OP" and tokens[pos][1] in ("=", "<", ">", "<=", ">=", "<>"):
            op = tokens[pos][1]
            right, pos = self._eval_additive(sheet_title, tokens, pos + 1)
            return self._compare(left, op, right), pos
        return left, pos

    def _eval_additive(self, sheet_title: str, tokens: list, pos: int):
        val, pos = self._eval_multiplicative(sheet_title, tokens, pos)
        while pos < len(tokens) and tokens[pos][0] == "OP" and tokens[pos][1] in ("+", "-"):
            op = tokens[pos][1]
            right, pos = self._eval_multiplicative(sheet_title, tokens, pos + 1)
            if op == "+":
                val = val + right
            else:
                val = val - right
        return val, pos

    def _eval_multiplicative(self, sheet_title: str, tokens: list, pos: int):
        val, pos = self._eval_unary(sheet_title, tokens, pos)
        while pos < len(tokens) and tokens[pos][0] == "OP" and tokens[pos][1] in ("*", "/"):
            op = tokens[pos][1]
            right, pos = self._eval_unary(sheet_title, tokens, pos + 1)
            if op == "*":
                val = val * right
            else:
                val = val / right if right != 0 else 0
        return val, pos

    def _eval_unary(self, sheet_title: str, tokens: list, pos: int):
        if pos < len(tokens) and tokens[pos][0] == "OP" and tokens[pos][1] == "-":
            val, pos = self._eval_unary(sheet_title, tokens, pos + 1)
            return -val, pos
        return self._eval_primary(sheet_title, tokens, pos)

    def _eval_primary(self, sheet_title: str, tokens: list, pos: int):
        tok_type, tok_val = tokens[pos]
        pos += 1
        if tok_type == "NUMBER":
            return float(tok_val), pos
        if tok_type == "STRING":
            return tok_val, pos
        if tok_type == "SHEET":
            ref_sheet = tok_val
            if pos < len(tokens) and tokens[pos] == ("OP", "!"):
                pos += 1
            name = tokens[pos][1]
            pos += 1
            return self._eval_ref(ref_sheet, name, tokens, pos)
        if tok_type == "IDENT":
            upper = tok_val.upper()
            if pos < len(tokens) and tokens[pos][0] == "OP" and tokens[pos][1] == "(":
                pos += 1
                args = []
                while pos < len(tokens) and not (tokens[pos][0] == "OP" and tokens[pos][1] == ")"):
                    arg, pos = self._eval_expr(sheet_title, tokens, pos)
                    args.append(arg)
                    if pos < len(tokens) and tokens[pos][0] == "OP" and tokens[pos][1] == ",":
                        pos += 1
                if pos < len(tokens) and tokens[pos][0] == "OP" and tokens[pos][1] == ")":
                    pos += 1
                return self._call_function(upper, args), pos
            return self._eval_ref(sheet_title, tok_val, tokens, pos)
        if tok_type == "OP" and tok_val == "(":
            val, pos = self._eval_expr(sheet_title, tokens, pos)
            if pos < len(tokens) and tokens[pos][0] == "OP" and tokens[pos][1] == ")":
                pos += 1
            return val, pos
        if tok_type == "OP" and tok_val == "-":
            val, pos = self._eval_primary(sheet_title, tokens, pos)
            return -val, pos
        return 0, pos

    def _eval_ref(self, sheet_title: str, name: str, tokens: list, pos: int):
        if pos < len(tokens) and tokens[pos][0] == "COLON":
            pos += 1
            right = tokens[pos][1]
            pos += 1
            return self._get_range_values(sheet_title, name, right), pos
        return self._get_cell_value(sheet_title, name), pos

    def _get_cell_value(self, sheet_title: str, name: str):
        m = re.match(r"^([A-Za-z]+)(\d+)$", name)
        if not m:
            return 0
        col = self._col_to_idx(m.group(1))
        row = int(m.group(2)) - 1
        return self._cell_value_at(sheet_title, row, col)

    def _get_range_values(self, sheet_title: str, left: str, right: str) -> list:
        lc, lr = self._parse_cell_part(left)
        rc, rr = self._parse_cell_part(right)
        sheet = self._sheet_by_title(sheet_title)
        if sheet is None:
            return []
        r1 = lr if lr is not None else 0
        r2 = rr if rr is not None else sheet.properties.gridProperties.rowCount - 1
        c1 = lc
        c2 = rc
        if r2 < r1:
            r2 = r1
        if c2 < c1:
            c2 = c1
        values = []
        for r in range(r1, r2 + 1):
            for c in range(c1, c2 + 1):
                values.append(self._cell_value_at(sheet_title, r, c))
        return values

    def _compare(self, left, op, right):
        if op == "=":
            return left == right
        if op == "<>":
            return left != right
        try:
            l = float(left)
            r = float(right)
        except (TypeError, ValueError):
            return False
        if op == "<":
            return l < r
        if op == ">":
            return l > r
        if op == "<=":
            return l <= r
        if op == ">=":
            return l >= r
        return False

    def _criteria_match(self, value, crit) -> bool:
        if isinstance(crit, str):
            crit_s = crit.strip()
            m = re.match(r"^(<=|>=|<>|=|<|>)(.*)$", crit_s)
            if m:
                op = m.group(1)
                target = m.group(2).strip()
                try:
                    return self._compare(value, op, float(target))
                except ValueError:
                    return self._compare(value, op, target)
            return value == crit_s
        return value == crit

    def _to_num(self, v) -> float:
        if isinstance(v, bool):
            return 1.0 if v else 0.0
        if isinstance(v, (int, float)):
            return float(v)
        if isinstance(v, str):
            try:
                return float(v)
            except ValueError:
                return 0.0
        if isinstance(v, list):
            return sum(self._to_num(x) for x in v)
        return 0.0

    def _call_function(self, name: str, args: list):
        if name == "IF":
            if len(args) < 2:
                return 0
            cond = args[0]
            return args[1] if bool(cond) else (args[2] if len(args) > 2 else 0)
        if name == "SUM":
            total = 0.0
            for a in args:
                if isinstance(a, list):
                    total += self._to_num(a)
                else:
                    total += self._to_num(a)
            return total
        if name == "SUMIF":
            rng = args[0] if args else []
            crit = args[1] if len(args) > 1 else ""
            sum_range = args[2] if len(args) > 2 else None
            total = 0.0
            if isinstance(rng, list):
                for i, x in enumerate(rng):
                    if self._criteria_match(x, crit):
                        if sum_range is not None and isinstance(sum_range, list) and i < len(sum_range):
                            total += self._to_num(sum_range[i])
                        else:
                            total += self._to_num(x)
            return total
        if name == "ROUND":
            if not args:
                return 0
            digits = int(self._to_num(args[1])) if len(args) > 1 else 0
            return round(self._to_num(args[0]), digits)
        return 0

    def _recompute_spreadsheet(self):
        ss = self.config.spreadsheet
        for sheet in ss.sheets:
            data = sheet.data[0]
            for r, row in enumerate(data.rowData):
                for c, cell in enumerate(row.values):
                    if cell.userEnteredValue is not None and cell.userEnteredValue.formulaValue is not None:
                        formula = cell.userEnteredValue.formulaValue
                        val = self._eval_formula(sheet.properties.title, formula)
                        if isinstance(val, bool):
                            cell.effectiveValue = TypedValue(boolValue=val)
                            cell.formattedValue = "TRUE" if val else "FALSE"
                        elif isinstance(val, (int, float)):
                            num = float(val)
                            cell.effectiveValue = TypedValue(numberValue=num)
                            cell.formattedValue = _fmt_money(num)
                        elif isinstance(val, str):
                            cell.effectiveValue = TypedValue(stringValue=val)
                            cell.formattedValue = val
                        else:
                            cell.effectiveValue = TypedValue(numberValue=0)
                            cell.formattedValue = "0"

    def _make_cell(self, v, option: str) -> CellValue:
        if v is None:
            return CellValue()
        if option == "USER_ENTERED":
            if isinstance(v, bool):
                return _mk_bool(v)
            if isinstance(v, (int, float)):
                return _mk_num(float(v))
            if isinstance(v, str):
                if v.startswith("="):
                    return _mk_formula(v)
                try:
                    f = float(v)
                    return _mk_num(f)
                except ValueError:
                    return _mk_str(v)
        else:
            if isinstance(v, bool):
                return _mk_bool(v)
            if isinstance(v, (int, float)):
                return _mk_num(float(v))
            return _mk_str(str(v))
        return _mk_str(str(v))

    def _write_cell(self, sheet: Sheet, r: int, c: int, v, option: str):
        cell = self._make_cell(v, option)
        self._ensure_cell(sheet, r, c)
        sheet.data[0].rowData[r].values[c] = cell
        if r >= sheet.properties.gridProperties.rowCount:
            sheet.properties.gridProperties.rowCount = r + 1
        if c >= sheet.properties.gridProperties.columnCount:
            sheet.properties.gridProperties.columnCount = c + 1

    def _write_values_to_grid(self, sheet_title: str, r1: int, c1: int, values: list, major_dimension: str, option: str):
        sheet = self._sheet_by_title(sheet_title)
        if sheet is None:
            return 0, 0, 0
        if major_dimension == "COLUMNS":
            cols = values
            rows_written = max((len(col) for col in cols), default=0)
            cols_written = len(cols)
            cells_written = sum(len(col) for col in cols)
            for j, col in enumerate(cols):
                for i, v in enumerate(col):
                    self._write_cell(sheet, r1 + i, c1 + j, v, option)
            return rows_written, cols_written, cells_written
        rows = values
        rows_written = len(rows)
        cols_written = max((len(row) for row in rows), default=0)
        cells_written = sum(len(row) for row in rows)
        for i, row in enumerate(rows):
            for j, v in enumerate(row):
                self._write_cell(sheet, r1 + i, c1 + j, v, option)
        return rows_written, cols_written, cells_written

    def _cell_resource(self, cell: CellValue) -> dict:
        res = {}
        if cell.userEnteredValue is not None:
            res["userEnteredValue"] = self._typed_value_resource(cell.userEnteredValue)
        if cell.effectiveValue is not None:
            res["effectiveValue"] = self._typed_value_resource(cell.effectiveValue)
        if cell.formattedValue is not None:
            res["formattedValue"] = cell.formattedValue
        return res

    def _typed_value_resource(self, tv: TypedValue) -> dict:
        d = {}
        if tv.stringValue is not None:
            d["stringValue"] = tv.stringValue
        if tv.numberValue is not None:
            d["numberValue"] = tv.numberValue
        if tv.boolValue is not None:
            d["boolValue"] = tv.boolValue
        if tv.formulaValue is not None:
            d["formulaValue"] = tv.formulaValue
        return d

    def _sheet_resource(self, sheet: Sheet, crop=None) -> dict:
        props = {
            "sheetId": sheet.properties.sheetId,
            "title": sheet.properties.title,
            "index": sheet.properties.index,
            "sheetType": sheet.properties.sheetType,
            "gridProperties": {
                "rowCount": sheet.properties.gridProperties.rowCount,
                "columnCount": sheet.properties.gridProperties.columnCount,
                "frozenRowCount": sheet.properties.gridProperties.frozenRowCount,
            },
        }
        data = sheet.data[0]
        row_data = []
        for r in range(sheet.properties.gridProperties.rowCount):
            if crop is not None and not (crop[0] <= r <= crop[2]):
                continue
            values = []
            for c in range(sheet.properties.gridProperties.columnCount):
                if crop is not None and not (crop[1] <= c <= crop[3]):
                    continue
                cell = self._get_cell_or_none(sheet.properties.title, r, c)
                values.append(self._cell_resource(cell if cell is not None else CellValue()))
            row_data.append({"values": values})
        return {"properties": props, "data": [{"rowData": row_data}]}

    def _spreadsheet_resource(self, ss: Spreadsheet, ranges: Optional[List[str]] = None) -> dict:
        if ranges is None:
            sheets = [self._sheet_resource(s) for s in ss.sheets]
        else:
            sheets = []
            seen = set()
            for rng in ranges:
                try:
                    sheet_title, r1, c1, r2, c2 = self._parse_a1_range(rng)
                except Exception:
                    continue
                s = self._sheet_by_title(sheet_title)
                if s is None:
                    continue
                key = (s.properties.sheetId, r1, c1, r2, c2)
                if key in seen:
                    continue
                seen.add(key)
                sheets.append(self._sheet_resource(s, (r1, c1, r2, c2)))
        return {
            "spreadsheetId": ss.spreadsheet_id,
            "properties": {
                "title": ss.properties.title,
                "locale": ss.properties.locale,
                "autoRecalc": ss.properties.autoRecalc,
                "timeZone": ss.properties.timeZone,
            },
            "sheets": sheets,
            "namedRanges": [
                {"namedRangeId": nr.namedRangeId, "name": nr.name, "range": nr.range.model_dump()}
                for nr in ss.namedRanges
            ],
            "spreadsheetUrl": ss.spreadsheetUrl,
        }

    def _value_for_read(self, sheet_title: str, r: int, c: int, option: str):
        cell = self._get_cell_or_none(sheet_title, r, c)
        if cell is None:
            return "" if option == "FORMATTED_VALUE" else None
        if option == "FORMULA":
            if cell.userEnteredValue is not None and cell.userEnteredValue.formulaValue is not None:
                return cell.userEnteredValue.formulaValue
            if cell.userEnteredValue is not None:
                if cell.userEnteredValue.numberValue is not None:
                    return cell.userEnteredValue.numberValue
                if cell.userEnteredValue.boolValue is not None:
                    return cell.userEnteredValue.boolValue
                if cell.userEnteredValue.stringValue is not None:
                    return cell.userEnteredValue.stringValue
            return None
        if option == "UNFORMATTED_VALUE":
            tv = cell.effectiveValue if cell.effectiveValue is not None else cell.userEnteredValue
            if tv is not None:
                if tv.numberValue is not None:
                    return tv.numberValue
                if tv.boolValue is not None:
                    return tv.boolValue
                if tv.stringValue is not None:
                    return tv.stringValue
            return None
        # FORMATTED_VALUE
        if cell.formattedValue is not None:
            return cell.formattedValue
        if cell.userEnteredValue is not None:
            if cell.userEnteredValue.numberValue is not None:
                return _fmt_num(cell.userEnteredValue.numberValue)
            if cell.userEnteredValue.boolValue is not None:
                return "TRUE" if cell.userEnteredValue.boolValue else "FALSE"
            if cell.userEnteredValue.stringValue is not None:
                return cell.userEnteredValue.stringValue
        return ""

    def _transpose(self, rows: list) -> list:
        if not rows:
            return []
        width = max(len(r) for r in rows)
        result = []
        for c in range(width):
            col = []
            for r in rows:
                col.append(r[c] if c < len(r) else None)
            result.append(col)
        return result

    # ---- procurement helpers ----------------------------------------------
    def _rfi_resource(self, rfi: Rfi) -> dict:
        return {
            "id": rfi.id,
            "rfi_number": rfi.rfi_number,
            "title": rfi.title,
            "description": rfi.description,
            "issue_date": rfi.issue_date,
            "due_date": rfi.due_date,
            "status": rfi.status,
            "request_categories": list(rfi.request_categories),
            "facility_ids": list(rfi.facility_ids),
            "mailbox": rfi.mailbox,
            "recipients": [rec.model_dump() for rec in rfi.recipients],
            "notes": rfi.notes,
        }

    def _vendor_resource(self, v: Vendor) -> dict:
        return {
            "id": v.id,
            "name": v.name,
            "product_lines": list(v.product_lines),
            "gateway_models": list(v.gateway_models),
            "cloud_platform": v.cloud_platform,
            "website": v.website,
            "contacts": [c.model_dump() for c in v.contacts],
        }

    def _recipient(self, rfi: Rfi, vendor_id: str) -> Optional[RfiRecipient]:
        for rec in rfi.recipients:
            if rec.vendor_id == vendor_id:
                return rec
        return None

    def _recipient_by_thread(self, thread_id: str) -> Optional[RfiRecipient]:
        for rfi in self.config.rfis.values():
            for rec in rfi.recipients:
                if rec.thread_id == thread_id:
                    return rec
        return None

    def _contact_email(self, rec: RfiRecipient) -> str:
        v = self.config.vendors.get(rec.vendor_id)
        if v is None:
            return ""
        for contact in v.contacts:
            if contact.id == rec.contact_id:
                return contact.email
        return v.contacts[0].email if v.contacts else ""

    def _mark_responded(self, rec: RfiRecipient, date_str: str):
        rec.status = "responded"
        rec.responded_at = f"{date_str}T14:00:00-06:00"

    def _effective_recipient_status(self, rec: RfiRecipient, rfi: Rfi) -> str:
        if rec.status in ("sent", "acknowledged") and self.config.current_time > rfi.due_date:
            return "no_response"
        return rec.status

    def _flag_no_response(self, rfi: Rfi):
        for rec in rfi.recipients:
            if rec.status in ("sent", "acknowledged"):
                rec.status = "no_response"

    def _evaluation_ready(self, rfi: Rfi) -> bool:
        for rc in rfi.request_categories:
            satisfied = False
            for rec in rfi.recipients:
                if rec.status != "responded":
                    continue
                if rc == "capability_sheet":
                    if any(cs.rfi_id == rfi.id and cs.vendor_id == rec.vendor_id for cs in self.config.capability_sheets.values()):
                        satisfied = True
                elif rc == "gateway_interoperability":
                    if any(gi.rfi_id == rfi.id and gi.vendor_id == rec.vendor_id for gi in self.config.gateway_interops.values()):
                        satisfied = True
                elif rc == "ballpark_quote":
                    if any(q.rfi_id == rfi.id and q.vendor_id == rec.vendor_id and q.status in ("submitted", "evaluated")
                           for q in self.config.quotes.values()):
                        satisfied = True
            if not satisfied:
                return False
        return True

    def _rfi_transition_allowed(self, rfi: Rfi, target: str) -> bool:
        current = rfi.status
        if target == current:
            return True
        if current == "draft":
            return False
        if current == "sent":
            return target == "responses_open"
        if current == "responses_open":
            return target == "responses_closed"
        if current == "responses_closed":
            if target == "responses_open":
                return self.config.current_time <= rfi.due_date
            if target == "evaluated":
                return self._evaluation_ready(rfi)
            return False
        if current == "evaluated":
            return False
        return False

    def _quote_amounts(self, quantity: float, unit_cost: float, frequency: str):
        if frequency == "monthly":
            monthly = quantity * unit_cost
        else:
            monthly = quantity * unit_cost / 12
        annual = monthly * 12
        return round(monthly, 2), round(annual, 2)

    def _quote_transition_allowed(self, current: str, target: str) -> bool:
        if target == current:
            return True
        if current == "draft":
            return target in ("submitted", "declined")
        if current == "submitted":
            return target in ("evaluated", "declined")
        return False

    def _next_thread_id(self) -> str:
        seq = self.config.next_thread_seq
        self.config.next_thread_seq += 1
        return f"{0x18ec3f1d9e1c4f00 + seq:016x}"

    def _next_message_id(self) -> str:
        seq = self.config.next_message_seq
        self.config.next_message_seq += 1
        return f"{0x0a1b2c3d4e5f6000 + seq:016x}"

    def _next_history_id(self) -> str:
        seq = self.config.next_history_seq
        self.config.next_history_seq += 1
        return str(12340 + seq)

    def _header_value(self, msg: GmailMessage, name: str) -> str:
        for h in msg.payload.headers:
            if h.name == name:
                return h.value
        return ""

    def _build_outbound_message(self, msg_id: str, thread_id: str, to_email: str, subject: str, body: str) -> GmailMessage:
        seq = self.config.next_message_seq
        self.config.next_message_seq += 1
        snippet = body if len(body) <= 120 else body[:117] + "..."
        date_str = date.fromisoformat(self.config.current_time).strftime("%a, %d %b %Y") + " 10:00:00 -0600"
        headers = [
            GmailHeader(name="From", value=MAILBOX),
            GmailHeader(name="To", value=to_email),
            GmailHeader(name="Subject", value=subject),
            GmailHeader(name="Date", value=date_str),
            GmailHeader(name="Message-ID", value=f"<{msg_id}@tcfm.traviscountytx.gov>"),
        ]
        payload = GmailPayload(
            mimeType="text/plain",
            headers=headers,
            body=GmailBody(size=len(body), data=base64.b64encode(body.encode("utf-8")).decode("ascii")),
        )
        return GmailMessage(id=msg_id, threadId=thread_id, labelIds=["SENT", "Label_1"], snippet=snippet,
                            payload=payload, internalDate=str(BASE_INTERNAL_DATE + (seq - 1) * 60000))

    def _build_reply_message(self, thread_id: str, to_email: str, subject: str, body: str, last_msg: GmailMessage) -> GmailMessage:
        seq = self.config.next_message_seq
        self.config.next_message_seq += 1
        msg_id = f"{0x0a1b2c3d4e5f6000 + seq:016x}"
        snippet = body if len(body) <= 120 else body[:117] + "..."
        date_str = date.fromisoformat(self.config.current_time).strftime("%a, %d %b %Y") + " 11:00:00 -0600"
        headers = [
            GmailHeader(name="From", value=MAILBOX),
            GmailHeader(name="To", value=to_email),
            GmailHeader(name="Subject", value=subject),
            GmailHeader(name="Date", value=date_str),
            GmailHeader(name="Message-ID", value=f"<{msg_id}@tcfm.traviscountytx.gov>"),
        ]
        if last_msg is not None:
            headers.append(GmailHeader(name="In-Reply-To", value=f"<{last_msg.id}@tcfm.traviscountytx.gov>"))
            refs = self._header_value(last_msg, "References")
            if refs:
                headers.append(GmailHeader(name="References", value=f"{refs} <{last_msg.id}@tcfm.traviscountytx.gov>"))
            else:
                headers.append(GmailHeader(name="References", value=f"<{last_msg.id}@tcfm.traviscountytx.gov>"))
        payload = GmailPayload(
            mimeType="text/plain",
            headers=headers,
            body=GmailBody(size=len(body), data=base64.b64encode(body.encode("utf-8")).decode("ascii")),
        )
        return GmailMessage(id=msg_id, threadId=thread_id, labelIds=["SENT", "Label_1"], snippet=snippet,
                            payload=payload, internalDate=str(BASE_INTERNAL_DATE + (seq - 1) * 60000))

    def _message_resource(self, msg: GmailMessage) -> dict:
        return msg.model_dump()

    def _thread_subject(self, t: GmailThread) -> str:
        for msg in t.messages:
            subj = self._header_value(msg, "Subject")
            if subj:
                return subj
        return ""

    def _is_acknowledgment(self, msg: GmailMessage) -> bool:
        sender = self._header_value(msg, "From")
        if sender and sender.lower().startswith(MAILBOX.split("@")[0].lower()):
            return False
        snippet_lower = (msg.snippet or "").lower()
        try:
            body_text = base64.b64decode(msg.payload.body.data).decode("utf-8", "ignore").lower()
        except Exception:
            body_text = ""
        return "acknowledg" in snippet_lower or "acknowledg" in body_text

    def _count_capability(self, rfi_id: str, vendor_id: str) -> int:
        return sum(1 for cs in self.config.capability_sheets.values() if cs.rfi_id == rfi_id and cs.vendor_id == vendor_id)

    def _count_gateway(self, rfi_id: str, vendor_id: str) -> int:
        return sum(1 for gi in self.config.gateway_interops.values() if gi.rfi_id == rfi_id and gi.vendor_id == vendor_id)

    def _count_quotes(self, rfi_id: str, vendor_id: str) -> int:
        return sum(1 for q in self.config.quotes.values() if q.rfi_id == rfi_id and q.vendor_id == vendor_id)

    def _append_vendor_quote_row(self, quote: Quote) -> tuple:
        sheet = self._sheet_by_title("Vendor Quotes")
        used = self._used_rows(sheet)
        start = used
        self._write_quote_row_at(sheet, start, quote)
        return start, used

    def _write_quote_row_at(self, sheet: Sheet, r: int, quote: Quote):
        vendor_name = self.config.vendors[quote.vendor_id].name if quote.vendor_id in self.config.vendors else quote.vendor_id
        row_no = r + 1
        values = [
            quote.id,
            vendor_name,
            quote.category,
            quote.item,
            quote.quantity,
            quote.unit_cost,
            quote.frequency,
            f'=IF(G{row_no}="monthly",E{row_no}*F{row_no},IF(G{row_no}="annual",E{row_no}*F{row_no}/12,IF(G{row_no}="one_time",E{row_no}*F{row_no}/12,0)))',
            f'=H{row_no}*12',
            quote.status,
            quote.valid_until,
        ]
        for j, v in enumerate(values):
            self._write_cell(sheet, r, j, v, "USER_ENTERED")

    def _write_quote_row(self, quote: Quote):
        sheet = self._sheet_by_title("Vendor Quotes")
        m = re.search(r"!A(\d+):", quote.spreadsheet_range)
        if m is None:
            return
        r = int(m.group(1)) - 1
        self._write_quote_row_at(sheet, r, quote)

    def _compute_cost_model_internal(self, facility_ids: List[str], benchmark_component: str) -> dict:
        self._recompute_spreadsheet()
        totals = {cat: 0.0 for cat in CATEGORIES}
        sheet = self._sheet_by_title("Line Items")
        if sheet is not None:
            for r in range(1, self._used_rows(sheet)):
                cat = self._cell_value_str(sheet.properties.title, r, 1)
                annual = self._cell_value_num(sheet.properties.title, r, 8)
                if cat in totals:
                    totals[cat] += annual
        by_category = []
        for cat in CATEGORIES:
            annual = round(totals[cat])
            monthly = round(annual / 12, 2)
            by_category.append({"category": cat, "monthly": monthly, "annual": float(annual)})
        total_annual = round(sum(totals[cat] for cat in CATEGORIES))
        total_sf = sum(self.config.facilities[fid].total_square_feet for fid in facility_ids if fid in self.config.facilities)
        per_sq_ft = round(total_annual / total_sf, 3) if total_sf else 0.0

        bench = None
        for b in self.config.cost_benchmarks.values():
            if b.component == benchmark_component:
                bench = b
                break
        benchmark_out = {
            "component": benchmark_component,
            "low": bench.low if bench else 0.0,
            "high": bench.high if bench else 0.0,
            "source": bench.source if bench else "",
        }
        comparison = "below"
        margin_pct = 0.0
        if bench is not None:
            low = bench.low
            high = bench.high
            if per_sq_ft < low:
                comparison = "below"
                margin_pct = round((low - per_sq_ft) / low * 100, 1) if low else 0.0
            elif per_sq_ft > high:
                comparison = "above"
                margin_pct = round((per_sq_ft - high) / high * 100, 1) if high else 0.0
            else:
                comparison = "within"
                margin_pct = 0.0

        vendor_totals = []
        for vid in VENDOR_IDS:
            total = 0.0
            any_q = False
            for q in self.config.quotes.values():
                if q.vendor_id == vid and q.status in ("submitted", "evaluated"):
                    total += q.annual_amount
                    any_q = True
            vendor_totals.append({"vendor_id": vid, "total_annual": round(total, 2) if any_q else None})

        return {
            "spreadsheet_id": self.config.spreadsheet.spreadsheet_id,
            "facility_scope": {"facilities": len(facility_ids), "total_square_feet": total_sf},
            "by_category": by_category,
            "total_annual": float(total_annual),
            "per_sq_ft_annual": per_sq_ft,
            "benchmark": benchmark_out,
            "comparison": comparison,
            "margin_pct": margin_pct,
            "vendor_quote_totals": vendor_totals,
        }

    # ------------------------------------------------------------------
    # RFI / procurement core tools
    # ------------------------------------------------------------------
    @tool
    def list_vendors(self) -> dict:
        """List the three solicited vendors with contact counts.

        Args:
            none.

        Returns:
            Dict with a vendors list containing id, name, product_lines,
            gateway_models, cloud_platform, website, and contact_count.
        """
        vendors = []
        for vid in VENDOR_IDS:
            v = self.config.vendors[vid]
            vendors.append({
                "id": v.id,
                "name": v.name,
                "product_lines": list(v.product_lines),
                "gateway_models": list(v.gateway_models),
                "cloud_platform": v.cloud_platform,
                "website": v.website,
                "contact_count": len(v.contacts),
            })
        return {"vendors": vendors}

    @tool
    def get_vendor(self, vendor_id: str) -> dict:
        """Retrieve a vendor profile with embedded contacts.

        Args:
            vendor_id: Vendor.id from list_vendors.

        Returns:
            Dict with the full vendor resource or a NOT_FOUND refusal.
        """
        v = self.config.vendors.get(vendor_id)
        if v is None:
            return self._error(404, "Vendor not found", "NOT_FOUND")
        return {"vendor": self._vendor_resource(v)}

    @tool
    def create_rfi(self, title: str = "IoT Detection Layer for County Facilities — Request for Information",
                   description: Optional[str] = None, due_date: str = DEFAULT_DUE_DATE,
                   facility_ids: Optional[List[str]] = None, request_categories: Optional[List[str]] = None,
                   notes: Optional[str] = None) -> dict:
        """Create an RFI draft with one pending_send recipient per vendor.

        Args:
            title: RFI title.
            description: Free-text scope.
            due_date: Response due date (ISO date).
            facility_ids: Facilities in scope.
            request_categories: capability_sheet, gateway_interoperability, and/or ballpark_quote.
            notes: Optional notes.

        Returns:
            Dict with the created Rfi or a validation_error refusal.
        """
        if facility_ids is None:
            facility_ids = list(FACILITY_IDS)
        if request_categories is None:
            request_categories = list(REQUEST_CATEGORIES)
        for fid in facility_ids:
            if fid not in self.config.facilities:
                return self._error(400, "Unknown facility or category", "INVALID_ARGUMENT")
        for rc in request_categories:
            if rc not in REQUEST_CATEGORIES:
                return self._error(400, "Unknown facility or category", "INVALID_ARGUMENT")
        if due_date < self.config.current_time:
            return self._error(400, "due_date must be on or after issue date", "INVALID_ARGUMENT")

        seq = self.config.next_rfi_seq
        rfi_id = f"rfi_2026_{seq:03d}"
        rfi_number = f"RFI-2026-{seq:03d}"
        recipients = []
        for vid in VENDOR_IDS:
            v = self.config.vendors[vid]
            contact = v.contacts[0] if v.contacts else None
            recipients.append(RfiRecipient(
                id=f"rrec_{self.config.next_recipient_seq}",
                rfi_id=rfi_id,
                vendor_id=vid,
                contact_id=contact.id if contact else "",
                status="pending_send",
            ))
            self.config.next_recipient_seq += 1
        rfi = Rfi(
            id=rfi_id,
            rfi_number=rfi_number,
            title=title,
            description=description,
            issue_date=self.config.current_time,
            due_date=due_date,
            status="draft",
            request_categories=list(request_categories),
            facility_ids=list(facility_ids),
            mailbox=MAILBOX,
            recipients=recipients,
            notes=notes,
        )
        self.config.rfis[rfi_id] = rfi
        self.config.next_rfi_seq += 1
        return {"rfi": self._rfi_resource(rfi)}

    @tool
    def get_rfi(self, rfi_id: str) -> dict:
        """Read a full RFI with recipients and per-vendor response counts.

        Args:
            rfi_id: Rfi.id from create_rfi.

        Returns:
            Dict with the Rfi resource and derived counts, or rfi_not_found.
        """
        rfi = self.config.rfis.get(rfi_id)
        if rfi is None:
            return self._error(404, "RFI not found", "NOT_FOUND")
        res = self._rfi_resource(rfi)
        res["capability_sheet_counts"] = {vid: self._count_capability(rfi_id, vid) for vid in VENDOR_IDS}
        res["gateway_interop_counts"] = {vid: self._count_gateway(rfi_id, vid) for vid in VENDOR_IDS}
        res["quote_counts"] = {vid: self._count_quotes(rfi_id, vid) for vid in VENDOR_IDS}
        return {"rfi": res}

    @tool
    def update_rfi(self, rfi_id: str, due_date: Optional[str] = None, description: Optional[str] = None,
                   notes: Optional[str] = None, status: Optional[str] = None) -> dict:
        """Edit mutable RFI fields and advance the RFI lifecycle.

        Args:
            rfi_id: Rfi.id.
            due_date: New due date.
            description: New description.
            notes: New notes.
            status: Target RFI lifecycle status.

        Returns:
            Dict with the updated Rfi or a state/validation refusal.
        """
        rfi = self.config.rfis.get(rfi_id)
        if rfi is None:
            return self._error(404, "RFI not found", "NOT_FOUND")
        if due_date is not None:
            if due_date < rfi.issue_date:
                return self._error(400, "due_date must be on or after issue date", "INVALID_ARGUMENT")
        if status is not None and status != rfi.status:
            if status == "evaluated" and not self._evaluation_ready(rfi):
                return self._error(409, "RFI cannot be evaluated until all requested categories have responses from a responding vendor", "FAILED_PRECONDITION")
            if not self._rfi_transition_allowed(rfi, status):
                return self._error(409, "Illegal RFI state transition", "FAILED_PRECONDITION")
            if status == "responses_closed":
                self._flag_no_response(rfi)
        if due_date is not None:
            rfi.due_date = due_date
        if description is not None:
            rfi.description = description
        if notes is not None:
            rfi.notes = notes
        if status is not None:
            rfi.status = status
        return {"rfi": self._rfi_resource(rfi)}

    @tool
    def send_rfi(self, rfi_id: str, vendor_ids: Optional[List[str]] = None, subject: Optional[str] = None,
                 body: Optional[str] = None, attach_quote_template: bool = True) -> dict:
        """Dispatch the RFI to selected vendor contacts through Gmail.

        Args:
            rfi_id: Rfi.id.
            vendor_ids: Vendors to dispatch to (default all).
            subject: Email subject.
            body: Email body; default template references the three request categories.
            attach_quote_template: Whether to append the ballpark quote template.

        Returns:
            Dict with rfi_id, status, sent threads/messages, and failures.
        """
        rfi = self.config.rfis.get(rfi_id)
        if rfi is None:
            return self._error(404, "RFI not found", "NOT_FOUND")
        if rfi.status != "draft":
            return self._error(400, "RFI must be in draft state", "FAILED_PRECONDITION")
        if vendor_ids is None:
            vendor_ids = list(VENDOR_IDS)
        if not vendor_ids:
            return self._error(400, "At least one vendor recipient is required", "FAILED_PRECONDITION")
        for vid in vendor_ids:
            if vid not in self.config.vendors:
                return self._error(404, "Vendor not found", "NOT_FOUND")
        if subject is None:
            subject = f"{rfi.rfi_number} — IoT Detection Layer for County Facilities"
        if body is None:
            body = (f"Request for Information {rfi.rfi_number}: capability sheets, gateway interoperability, "
                    f"ballpark quotes. Due {rfi.due_date}.")
        if attach_quote_template:
            body += ("\n\nQuote template: please provide line items with quantity, unit cost, and frequency "
                     "(one_time, monthly, or annual) for categories: sensors, gateways, cloud_subscription, "
                     "installation, maintenance.")

        sent = []
        for vid in vendor_ids:
            rec = self._recipient(rfi, vid)
            if rec is None:
                continue
            vendor = self.config.vendors[vid]
            contact_email = self._contact_email(rec)
            thread_id = self._next_thread_id()
            msg = self._build_outbound_message(thread_id, thread_id, contact_email, subject, body)
            self.config.threads[thread_id] = GmailThread(id=thread_id, historyId=self._next_history_id(), messages=[msg], snippet=msg.snippet)
            rec.thread_id = thread_id
            rec.status = "sent"
            rec.sent_at = f"{self.config.current_time}T10:00:00-06:00"
            sent.append({
                "vendor_id": vid,
                "contact": contact_email,
                "thread_id": thread_id,
                "message_id": msg.id,
                "message": self._message_resource(msg),
            })
        rfi.status = "sent"
        return {"rfi_id": rfi_id, "status": rfi.status, "sent": sent, "failures": []}

    @tool
    def list_rfi_threads(self, rfi_id: str, label_ids: Optional[List[str]] = None, max_results: int = 20) -> dict:
        """List Gmail threads scoped to a given RFI label.

        Args:
            rfi_id: Rfi.id.
            label_ids: Gmail label ids to filter by (default Label_1).
            max_results: Maximum number of threads to return.

        Returns:
            Dict with threads and resultSizeEstimate.
        """
        rfi = self.config.rfis.get(rfi_id)
        if rfi is None:
            return self._error(404, "RFI not found", "NOT_FOUND")
        if label_ids is None:
            label_ids = ["Label_1"]
        threads = []
        for t in self.config.threads.values():
            match = False
            for msg in t.messages:
                if any(lbl in msg.labelIds for lbl in label_ids):
                    match = True
                    break
            if match:
                threads.append(t)
        threads.sort(key=lambda t: t.id)
        result = threads[:max_results]
        return {
            "threads": [{"id": t.id, "snippet": t.snippet, "historyId": t.historyId} for t in result],
            "resultSizeEstimate": len(threads),
        }

    @tool
    def get_rfi_thread(self, thread_id: str) -> dict:
        """Read a full Gmail thread, including headers and payload.

        Args:
            thread_id: Thread id from send_rfi or list_rfi_threads.

        Returns:
            Dict with the thread and its messages, or thread_not_found.
        """
        t = self.config.threads.get(thread_id)
        if t is None:
            return self._error(404, "Thread not found", "NOT_FOUND")
        return {
            "id": t.id,
            "historyId": t.historyId,
            "messages": [self._message_resource(m) for m in t.messages],
        }

    @tool
    def send_rfi_reply(self, thread_id: str, body: Optional[str] = None, subject: Optional[str] = None) -> dict:
        """Send a Gmail reply in the existing RFI thread.

        Args:
            thread_id: Thread id from send_rfi/list_rfi_threads.
            body: Reply body.
            subject: Reply subject (defaults to Re: prefix).

        Returns:
            Dict with the created Message or thread_not_found.
        """
        t = self.config.threads.get(thread_id)
        if t is None:
            return self._error(404, "Thread not found", "NOT_FOUND")
        if body is None:
            body = "Thank you for acknowledging RFI-2026-001."
        last = t.messages[-1] if t.messages else None
        if subject is None:
            base_subject = self._thread_subject(t)
            subject = base_subject if base_subject.startswith("Re:") else "Re: " + base_subject
        rec = self._recipient_by_thread(thread_id)
        to_email = self._contact_email(rec) if rec is not None else ""
        msg = self._build_reply_message(thread_id, to_email, subject, body, last)
        t.messages.append(msg)
        t.snippet = msg.snippet
        if rec is not None and rec.status == "sent" and last is not None and self._is_acknowledgment(last):
            rec.status = "acknowledged"
            rec.acknowledged_at = f"{self.config.current_time}T11:00:00-06:00"
        return self._message_resource(msg)

    @tool
    def record_capability_sheet(self, rfi_id: str, vendor_id: str, device_category: str, document_title: str,
                                file_reference: str, received_date: Optional[str] = None, status: str = "received",
                                notes: Optional[str] = None) -> dict:
        """Log a vendor capability sheet as the response to request category 1.

        Args:
            rfi_id: Rfi.id.
            vendor_id: Vendor.id.
            device_category: sensor, gateway, cloud_platform, control_unit, or system.
            document_title: Document title.
            file_reference: Attachment reference.
            received_date: Date received (defaults to environment clock).
            status: received or reviewed.
            notes: Optional notes, including a late flag when applicable.

        Returns:
            Dict with the CapabilitySheet or a state/validation refusal.
        """
        rfi = self.config.rfis.get(rfi_id)
        if rfi is None:
            return self._error(404, "RFI not found", "NOT_FOUND")
        if vendor_id not in self.config.vendors:
            return self._error(404, "Vendor not found", "NOT_FOUND")
        rec = self._recipient(rfi, vendor_id)
        if rec is None or rec.status not in ("sent", "acknowledged", "responded"):
            return self._error(409, "Recipient has not been sent the RFI", "FAILED_PRECONDITION")
        if device_category not in DEVICE_CATEGORIES:
            return self._error(400, "Invalid device category", "INVALID_ARGUMENT")
        if status not in ("received", "reviewed"):
            return self._error(400, "Invalid status", "INVALID_ARGUMENT")
        if received_date is None:
            received_date = self.config.current_time
        if received_date > rfi.due_date and not self._flags_late(notes):
            return self._error(400, "received_date must be on or before the RFI due date", "INVALID_ARGUMENT")
        cs = CapabilitySheet(
            id=f"cs_{self.config.next_capability_seq:03d}",
            rfi_id=rfi_id,
            vendor_id=vendor_id,
            device_category=device_category,
            document_title=document_title,
            file_reference=file_reference,
            received_date=received_date,
            status=status,
            notes=notes,
        )
        self.config.next_capability_seq += 1
        self.config.capability_sheets[cs.id] = cs
        self._mark_responded(rec, received_date)
        return {"capability_sheet": cs.model_dump()}

    @tool
    def list_capability_sheets(self, rfi_id: Optional[str] = None, vendor_id: Optional[str] = None,
                               device_category: Optional[str] = None, status: Optional[str] = None) -> dict:
        """Read back capability sheet records.

        Args:
            rfi_id: Rfi.id filter.
            vendor_id: Vendor.id filter.
            device_category: Device category filter.
            status: received or reviewed filter.

        Returns:
            Dict with a capability_sheets list.
        """
        result = []
        for cs in self.config.capability_sheets.values():
            if rfi_id is not None and cs.rfi_id != rfi_id:
                continue
            if vendor_id is not None and cs.vendor_id != vendor_id:
                continue
            if device_category is not None and cs.device_category != device_category:
                continue
            if status is not None and cs.status != status:
                continue
            result.append(cs.model_dump())
        result.sort(key=lambda x: x["id"])
        return {"capability_sheets": result}

    @tool
    def record_gateway_interop(self, rfi_id: str, vendor_id: str, gateway_model: str, protocols: Optional[List[str]] = None,
                               cloud_platform: str = "", api_documented: bool = False, ul_listings: Optional[List[str]] = None,
                               nfpa_72_pathway_class: str = "", cybersecurity: str = "",
                               supervising_station_compatible: bool = False, received_date: Optional[str] = None,
                               notes: Optional[str] = None) -> dict:
        """Log vendor gateway interoperability details (request category 2).

        Args:
            rfi_id: Rfi.id.
            vendor_id: Vendor.id.
            gateway_model: Gateway model name.
            protocols: One or more allowed protocol enums.
            cloud_platform: Cloud platform associated with the gateway.
            api_documented: Whether the API is documented.
            ul_listings: Allowed UL listing enums.
            nfpa_72_pathway_class: NFPA 72 pathway class/level.
            cybersecurity: Cybersecurity claim text.
            supervising_station_compatible: If true requires UL 827.
            received_date: Date received (defaults to environment clock).
            notes: Optional technical notes.

        Returns:
            Dict with the GatewayInterop or a validation/state refusal.
        """
        rfi = self.config.rfis.get(rfi_id)
        if rfi is None:
            return self._error(404, "RFI not found", "NOT_FOUND")
        if vendor_id not in self.config.vendors:
            return self._error(404, "Vendor not found", "NOT_FOUND")
        rec = self._recipient(rfi, vendor_id)
        if rec is None or rec.status not in ("responded", "acknowledged"):
            return self._error(409, "Recipient must have responded before gateway interop can be recorded", "FAILED_PRECONDITION")
        if protocols is None:
            protocols = []
        if ul_listings is None:
            ul_listings = []
        if not protocols:
            return self._error(400, "At least one protocol is required", "INVALID_ARGUMENT")
        for p in protocols:
            if p not in PROTOCOLS:
                return self._error(400, "Invalid protocol or UL listing enum", "INVALID_ARGUMENT")
        for u in ul_listings:
            if u not in UL_LISTINGS:
                return self._error(400, "Invalid protocol or UL listing enum", "INVALID_ARGUMENT")
        if nfpa_72_pathway_class not in PATHWAY_CLASSES:
            return self._error(400, "Invalid NFPA 72 pathway class", "INVALID_ARGUMENT")
        if supervising_station_compatible and "UL 827" not in ul_listings:
            return self._error(400, "supervising_station_compatible requires UL 827", "INVALID_ARGUMENT")
        if received_date is None:
            received_date = self.config.current_time
        if received_date > rfi.due_date and not self._flags_late(notes):
            return self._error(400, "received_date must be on or before the RFI due date", "INVALID_ARGUMENT")
        gi = GatewayInterop(
            id=f"gi_{self.config.next_gateway_seq:03d}",
            rfi_id=rfi_id,
            vendor_id=vendor_id,
            gateway_model=gateway_model,
            protocols=list(protocols),
            cloud_platform=cloud_platform,
            api_documented=api_documented,
            ul_listings=list(ul_listings),
            nfpa_72_pathway_class=nfpa_72_pathway_class,
            cybersecurity=cybersecurity,
            supervising_station_compatible=supervising_station_compatible,
            received_date=received_date,
            notes=notes,
        )
        self.config.next_gateway_seq += 1
        self.config.gateway_interops[gi.id] = gi
        self._mark_responded(rec, received_date)
        return {"gateway_interop": gi.model_dump()}

    @tool
    def list_gateway_interops(self, rfi_id: Optional[str] = None, vendor_id: Optional[str] = None,
                              protocols: Optional[List[str]] = None) -> dict:
        """Read back gateway interoperability records.

        Args:
            rfi_id: Rfi.id filter.
            vendor_id: Vendor.id filter.
            protocols: Protocol filter.

        Returns:
            Dict with a gateway_interops list.
        """
        result = []
        for gi in self.config.gateway_interops.values():
            if rfi_id is not None and gi.rfi_id != rfi_id:
                continue
            if vendor_id is not None and gi.vendor_id != vendor_id:
                continue
            if protocols:
                if not any(p in gi.protocols for p in protocols):
                    continue
            result.append(gi.model_dump())
        result.sort(key=lambda x: x["id"])
        return {"gateway_interops": result}

    @tool
    def record_quote(self, rfi_id: str, vendor_id: str, category: str, item: str, quantity: float, unit_cost: float,
                     frequency: str, currency: str = "USD", status: str = "submitted", valid_until: Optional[str] = None,
                     notes: Optional[str] = None) -> dict:
        """Enter a vendor ballpark quote line and append it to the Vendor Quotes sheet.

        Args:
            rfi_id: Rfi.id.
            vendor_id: Vendor.id.
            category: sensors, gateways, cloud_subscription, installation, or maintenance.
            item: Quoted line item description.
            quantity: Positive quantity.
            unit_cost: Non-negative unit cost.
            frequency: one_time, monthly, or annual.
            currency: Currency code.
            status: Initial quote status (submitted or draft).
            valid_until: Quote validity date (defaults to due date + 90 days).
            notes: Optional quote notes.

        Returns:
            Dict with the quote and the sheets append response, or a refusal.
        """
        rfi = self.config.rfis.get(rfi_id)
        if rfi is None:
            return self._error(404, "RFI not found", "NOT_FOUND")
        if vendor_id not in self.config.vendors:
            return self._error(404, "Vendor not found", "NOT_FOUND")
        rec = self._recipient(rfi, vendor_id)
        if rec is None or rec.status not in ("responded", "acknowledged"):
            return self._error(409, "Recipient must have responded before a quote can be recorded", "FAILED_PRECONDITION")
        if category not in CATEGORIES:
            return self._error(400, "Invalid quote quantity, unit_cost, or category", "INVALID_ARGUMENT")
        if frequency not in QUOTE_FREQUENCIES:
            return self._error(400, "Invalid quote frequency", "INVALID_ARGUMENT")
        if status not in ("submitted", "draft"):
            return self._error(400, "Invalid quote status", "INVALID_ARGUMENT")
        if quantity is None or quantity <= 0:
            return self._error(400, "Invalid quote quantity, unit_cost, or category", "INVALID_ARGUMENT")
        if unit_cost is None or unit_cost < 0:
            return self._error(400, "Invalid quote quantity, unit_cost, or category", "INVALID_ARGUMENT")
        if valid_until is None:
            valid_until = self._add_days(rfi.due_date, 90)

        seq = self.config.next_quote_seq
        quote_id = f"qt_{seq:03d}"
        self.config.next_quote_seq += 1
        monthly, annual = self._quote_amounts(quantity, unit_cost, frequency)
        quote = Quote(
            id=quote_id,
            rfi_id=rfi_id,
            vendor_id=vendor_id,
            category=category,
            item=item,
            quantity=quantity,
            unit_cost=unit_cost,
            frequency=frequency,
            monthly_amount=monthly,
            annual_amount=annual,
            currency=currency,
            status=status,
            submitted_date=self.config.current_time,
            valid_until=valid_until,
            spreadsheet_range="",
            notes=notes,
        )

        superseded = []
        for q in self.config.quotes.values():
            if q.vendor_id == vendor_id and q.category == category and q.status == "submitted":
                q.status = "declined"
                q.declined_reason = f"Superseded by {quote_id}"
                superseded.append(q)

        start, used = self._append_vendor_quote_row(quote)
        quote.spreadsheet_range = f"Vendor Quotes!A{start + 1}:K{start + 1}"
        self.config.quotes[quote.id] = quote
        for q in superseded:
            self._write_quote_row(q)
        self._recompute_spreadsheet()
        self._mark_responded(rec, self.config.current_time)

        append_response = {
            "spreadsheetId": self.config.spreadsheet.spreadsheet_id,
            "tableRange": f"Vendor Quotes!A1:K{used}",
            "updates": {
                "spreadsheetId": self.config.spreadsheet.spreadsheet_id,
                "updatedRange": quote.spreadsheet_range,
                "updatedRows": 1,
                "updatedColumns": 11,
                "updatedCells": 11,
            },
        }
        return {"quote": quote.model_dump(), "append_response": append_response}

    @tool
    def update_quote(self, quote_id: str, status: Optional[str] = None, quantity: Optional[float] = None,
                     unit_cost: Optional[float] = None, frequency: Optional[str] = None, valid_until: Optional[str] = None,
                     declined_reason: Optional[str] = None) -> dict:
        """Revise quote status or amounts and sync the change to the Vendor Quotes sheet.

        Args:
            quote_id: Quote.id from record_quote/list_quotes.
            status: Target quote status.
            quantity: New quantity.
            unit_cost: New unit cost.
            frequency: New frequency.
            valid_until: New validity date.
            declined_reason: Required when transitioning to declined.

        Returns:
            Dict with the updated quote and update response, or a refusal.
        """
        q = self.config.quotes.get(quote_id)
        if q is None:
            return self._error(404, "Quote not found", "NOT_FOUND")
        if quantity is not None and quantity <= 0:
            return self._error(400, "Invalid quote quantity", "INVALID_ARGUMENT")
        if unit_cost is not None and unit_cost < 0:
            return self._error(400, "Invalid quote unit_cost", "INVALID_ARGUMENT")
        if frequency is not None and frequency not in QUOTE_FREQUENCIES:
            return self._error(400, "Invalid quote frequency", "INVALID_ARGUMENT")
        if status is not None and status != q.status:
            if not self._quote_transition_allowed(q.status, status):
                return self._error(409, "Illegal quote state transition", "FAILED_PRECONDITION")
            if status == "declined":
                if not declined_reason:
                    return self._error(400, "declined_reason is required to decline a quote", "INVALID_ARGUMENT")
                q.declined_reason = declined_reason
            if status == "evaluated" and q.annual_amount is None:
                return self._error(409, "Quote must have an annual amount to be evaluated", "FAILED_PRECONDITION")
        if quantity is not None:
            q.quantity = quantity
        if unit_cost is not None:
            q.unit_cost = unit_cost
        if frequency is not None:
            q.frequency = frequency
        q.monthly_amount, q.annual_amount = self._quote_amounts(q.quantity, q.unit_cost, q.frequency)
        if valid_until is not None:
            q.valid_until = valid_until
        if status is not None:
            q.status = status
        if not q.spreadsheet_range:
            start, _ = self._append_vendor_quote_row(q)
            q.spreadsheet_range = f"Vendor Quotes!A{start + 1}:K{start + 1}"
        else:
            self._write_quote_row(q)
        self._recompute_spreadsheet()
        update_response = {
            "spreadsheetId": self.config.spreadsheet.spreadsheet_id,
            "updatedRange": q.spreadsheet_range,
            "updatedRows": 1,
            "updatedColumns": 11,
            "updatedCells": 11,
        }
        return {"quote": q.model_dump(), "update_response": update_response}

    @tool
    def list_quotes(self, rfi_id: Optional[str] = None, vendor_id: Optional[str] = None,
                    category: Optional[str] = None, status: Optional[str] = None) -> dict:
        """Read back quote records and derived amounts.

        Args:
            rfi_id: Rfi.id filter.
            vendor_id: Vendor.id filter.
            category: Category filter.
            status: Status filter.

        Returns:
            Dict with a quotes list.
        """
        result = []
        for q in self.config.quotes.values():
            if rfi_id is not None and q.rfi_id != rfi_id:
                continue
            if vendor_id is not None and q.vendor_id != vendor_id:
                continue
            if category is not None and q.category != category:
                continue
            if status is not None and q.status != status:
                continue
            result.append(q.model_dump())
        result.sort(key=lambda x: x["id"])
        return {"quotes": result}

    @tool
    def get_rfi_dashboard(self, rfi_id: str) -> dict:
        """Return a live per-vendor status rollup for the RFI.

        Args:
            rfi_id: Rfi.id.

        Returns:
            Dict with per-vendor status, counts, quote totals, and days remaining.
        """
        rfi = self.config.rfis.get(rfi_id)
        if rfi is None:
            return self._error(404, "RFI not found", "NOT_FOUND")
        days_remaining = self._days_between(self.config.current_time, rfi.due_date)
        vendors = []
        for rec in rfi.recipients:
            vendor = self.config.vendors[rec.vendor_id]
            effective_status = self._effective_recipient_status(rec, rfi)
            cs_count = self._count_capability(rfi.id, rec.vendor_id)
            gi_count = self._count_gateway(rfi.id, rec.vendor_id)
            by_category = {}
            for q in self.config.quotes.values():
                if q.rfi_id == rfi.id and q.vendor_id == rec.vendor_id and q.status in ("submitted", "evaluated"):
                    if q.category not in by_category:
                        by_category[q.category] = {"category": q.category, "count": 0, "total_annual": 0.0}
                    by_category[q.category]["count"] += 1
                    by_category[q.category]["total_annual"] += q.annual_amount
            vendors.append({
                "vendor": {"id": vendor.id, "name": vendor.name},
                "recipient_status": effective_status,
                "sent_at": rec.sent_at,
                "responded_at": rec.responded_at,
                "capability_sheets_count": cs_count,
                "gateway_interops_count": gi_count,
                "quotes": {"by_category": by_category},
                "all_responded": effective_status == "responded",
            })
        return {"rfi_id": rfi.id, "due_date": rfi.due_date, "days_remaining": days_remaining, "vendors": vendors}

    # ------------------------------------------------------------------
    # Spreadsheet (Google Sheets API v4) tools
    # ------------------------------------------------------------------
    @tool
    def get_spreadsheet(self, spreadsheet_id: str = SPREADSHEET_ID, ranges: Optional[List[str]] = None) -> dict:
        """Read the full Google Sheets Spreadsheet resource.

        Args:
            spreadsheet_id: Spreadsheet id.
            ranges: Optional A1 ranges to read.

        Returns:
            Dict with the Spreadsheet resource or spreadsheet_not_found.
        """
        if spreadsheet_id != self.config.spreadsheet.spreadsheet_id:
            return self._error(404, "Spreadsheet not found", "NOT_FOUND")
        self._recompute_spreadsheet()
        return self._spreadsheet_resource(self.config.spreadsheet, ranges)

    @tool
    def get_values(self, spreadsheet_id: str = SPREADSHEET_ID, a1_range: Optional[str] = None,
                   major_dimension: str = "ROWS", value_render_option: str = "FORMATTED_VALUE") -> dict:
        """Read a range of spreadsheet values.

        Args:
            spreadsheet_id: Spreadsheet id.
            a1_range: A1 range, e.g. Line Items!A1:I16.
            major_dimension: ROWS or COLUMNS.
            value_render_option: FORMATTED_VALUE, UNFORMATTED_VALUE, or FORMULA.

        Returns:
            Dict with a ValueRange, or invalid_range.
        """
        if spreadsheet_id != self.config.spreadsheet.spreadsheet_id:
            return self._error(404, "Spreadsheet not found", "NOT_FOUND")
        if a1_range is None:
            return self._error(400, "Unable to parse range", "INVALID_ARGUMENT")
        try:
            sheet_title, r1, c1, r2, c2 = self._parse_a1_range(a1_range)
        except Exception:
            return self._error(400, "Unable to parse range", "INVALID_ARGUMENT")
        if self._sheet_by_title(sheet_title) is None:
            return self._error(400, "Unable to parse range", "INVALID_ARGUMENT")
        self._recompute_spreadsheet()
        rows = []
        for r in range(r1, r2 + 1):
            row = []
            for c in range(c1, c2 + 1):
                row.append(self._value_for_read(sheet_title, r, c, value_render_option))
            rows.append(row)
        if major_dimension == "COLUMNS":
            rows = self._transpose(rows)
        return {
            "range": f"{sheet_title}!{self._col_letter(c1)}{r1 + 1}:{self._col_letter(c2)}{r2 + 1}",
            "majorDimension": major_dimension,
            "values": rows,
        }

    @tool
    def update_values(self, spreadsheet_id: str = SPREADSHEET_ID, range: Optional[str] = None,
                      values: Optional[list] = None, major_dimension: str = "ROWS",
                      value_input_option: str = "USER_ENTERED") -> dict:
        """Write values into a spreadsheet range.

        Args:
            spreadsheet_id: Spreadsheet id.
            range: A1 range to write.
            values: Row/column values to write.
            major_dimension: ROWS or COLUMNS.
            value_input_option: USER_ENTERED or RAW.

        Returns:
            Dict with an UpdateValuesResponse, or a refusal.
        """
        if spreadsheet_id != self.config.spreadsheet.spreadsheet_id:
            return self._error(404, "Spreadsheet not found", "NOT_FOUND")
        if range is None or values is None:
            return self._error(400, "Unable to parse range", "INVALID_ARGUMENT")
        if not isinstance(values, list) or not all(isinstance(row, list) for row in values):
            return self._error(400, "Invalid value at 'data.values' (TYPE_MISMATCH)", "INVALID_ARGUMENT")
        for row in values:
            for v in row:
                if v is not None and not isinstance(v, (str, int, float, bool)):
                    return self._error(400, "Invalid value at 'data.values' (TYPE_MISMATCH)", "INVALID_ARGUMENT")
        try:
            sheet_title, r1, c1, r2, c2 = self._parse_a1_range(range)
        except Exception:
            return self._error(400, "Unable to parse range", "INVALID_ARGUMENT")
        if self._sheet_by_title(sheet_title) is None:
            return self._error(400, "Unable to parse range", "INVALID_ARGUMENT")
        rows_written, cols_written, cells_written = self._write_values_to_grid(
            sheet_title, r1, c1, values, major_dimension, value_input_option)
        self._recompute_spreadsheet()
        if cols_written == 0 or rows_written == 0:
            updated_range = f"{sheet_title}!{self._col_letter(c1)}{r1 + 1}"
        else:
            updated_range = f"{sheet_title}!{self._col_letter(c1)}{r1 + 1}:{self._col_letter(c1 + cols_written - 1)}{r1 + rows_written}"
        return {
            "spreadsheetId": spreadsheet_id,
            "updatedRange": updated_range,
            "updatedRows": rows_written,
            "updatedColumns": cols_written,
            "updatedCells": cells_written,
        }

    @tool
    def append_values(self, spreadsheet_id: str = SPREADSHEET_ID, range: Optional[str] = None,
                      values: Optional[list] = None, major_dimension: str = "ROWS",
                      value_input_option: str = "USER_ENTERED") -> dict:
        """Append rows to a spreadsheet sheet.

        Args:
            spreadsheet_id: Spreadsheet id.
            range: A1 anchor range, e.g. Line Items!A1.
            values: Rows to append.
            major_dimension: ROWS or COLUMNS.
            value_input_option: USER_ENTERED or RAW.

        Returns:
            Dict with an AppendValuesResponse, or invalid_range.
        """
        if spreadsheet_id != self.config.spreadsheet.spreadsheet_id:
            return self._error(404, "Spreadsheet not found", "NOT_FOUND")
        if range is None or values is None:
            return self._error(400, "Unable to parse range", "INVALID_ARGUMENT")
        if not isinstance(values, list) or not all(isinstance(row, list) for row in values):
            return self._error(400, "Unable to parse range", "INVALID_ARGUMENT")
        for row in values:
            for v in row:
                if v is not None and not isinstance(v, (str, int, float, bool)):
                    return self._error(400, "Invalid value at 'data.values' (TYPE_MISMATCH)", "INVALID_ARGUMENT")
        try:
            sheet_title, r1, c1, r2, c2 = self._parse_a1_range(range)
        except Exception:
            return self._error(400, "Unable to parse range", "INVALID_ARGUMENT")
        sheet = self._sheet_by_title(sheet_title)
        if sheet is None:
            return self._error(400, "Unable to parse range", "INVALID_ARGUMENT")
        used = self._used_rows(sheet)
        used_cols = self._used_cols(sheet)
        if major_dimension == "COLUMNS":
            write_values = self._transpose(values)
        else:
            write_values = values
        start = used
        rows_written = len(write_values)
        cols_written = max((len(row) for row in write_values), default=0)
        cells_written = sum(len(row) for row in write_values)
        for i, row in enumerate(write_values):
            for j, v in enumerate(row):
                self._write_cell(sheet, start + i, c1 + j, v, value_input_option)
        self._recompute_spreadsheet()
        if used == 0:
            table_range = f"{sheet_title}!A1:{self._col_letter(max(used_cols, 1) - 1)}1"
        else:
            table_range = f"{sheet_title}!A1:{self._col_letter(used_cols - 1)}{used}"
        if cols_written == 0 or rows_written == 0:
            updated_range = f"{sheet_title}!{self._col_letter(c1)}{start + 1}"
        else:
            updated_range = f"{sheet_title}!{self._col_letter(c1)}{start + 1}:{self._col_letter(c1 + cols_written - 1)}{start + rows_written}"
        return {
            "spreadsheetId": spreadsheet_id,
            "tableRange": table_range,
            "updates": {
                "spreadsheetId": spreadsheet_id,
                "updatedRange": updated_range,
                "updatedRows": rows_written,
                "updatedColumns": cols_written,
                "updatedCells": cells_written,
            },
        }

    @tool
    def batch_update_values(self, spreadsheet_id: str = SPREADSHEET_ID, data: Optional[list] = None,
                            value_input_option: str = "USER_ENTERED") -> dict:
        """Batch-write multiple spreadsheet ranges atomically.

        Args:
            spreadsheet_id: Spreadsheet id.
            data: List of ValueRange objects {range, majorDimension, values}.
            value_input_option: USER_ENTERED or RAW.

        Returns:
            Dict with a BatchUpdateValuesResponse, or a refusal.
        """
        if spreadsheet_id != self.config.spreadsheet.spreadsheet_id:
            return self._error(404, "Spreadsheet not found", "NOT_FOUND")
        if not isinstance(data, list) or not data:
            return self._error(400, "Invalid value at 'data'", "INVALID_ARGUMENT")
        parsed = []
        for vr in data:
            if not isinstance(vr, dict) or "range" not in vr or "values" not in vr:
                return self._error(400, "Invalid value at 'data' (TYPE_MISMATCH)", "INVALID_ARGUMENT")
            vals = vr["values"]
            if not isinstance(vals, list) or not all(isinstance(row, list) for row in vals):
                return self._error(400, "Invalid value at 'data.values' (TYPE_MISMATCH)", "INVALID_ARGUMENT")
            for row in vals:
                for v in row:
                    if v is not None and not isinstance(v, (str, int, float, bool)):
                        return self._error(400, "Invalid value at 'data.values' (TYPE_MISMATCH)", "INVALID_ARGUMENT")
            md = vr.get("majorDimension", "ROWS")
            try:
                sheet_title, r1, c1, r2, c2 = self._parse_a1_range(vr["range"])
            except Exception:
                return self._error(400, "Unable to parse range", "INVALID_ARGUMENT")
            if self._sheet_by_title(sheet_title) is None:
                return self._error(400, "Unable to parse range", "INVALID_ARGUMENT")
            parsed.append((sheet_title, r1, c1, vals, md))

        responses = []
        distinct_rows = set()
        distinct_cols = set()
        distinct_sheets = set()
        total_cells = 0
        for sheet_title, r1, c1, vals, md in parsed:
            rows_w, cols_w, cells_w = self._write_values_to_grid(sheet_title, r1, c1, vals, md, value_input_option)
            if cols_w == 0 or rows_w == 0:
                updated_range = f"{sheet_title}!{self._col_letter(c1)}{r1 + 1}"
            else:
                updated_range = f"{sheet_title}!{self._col_letter(c1)}{r1 + 1}:{self._col_letter(c1 + cols_w - 1)}{r1 + rows_w}"
            responses.append({
                "spreadsheetId": spreadsheet_id,
                "updatedRange": updated_range,
                "updatedRows": rows_w,
                "updatedColumns": cols_w,
                "updatedCells": cells_w,
            })
            total_cells += cells_w
            for i in range(rows_w):
                distinct_rows.add(r1 + i)
            for j in range(cols_w):
                distinct_cols.add(c1 + j)
            distinct_sheets.add(sheet_title)
        self._recompute_spreadsheet()
        return {
            "spreadsheetId": spreadsheet_id,
            "totalUpdatedCells": total_cells,
            "totalUpdatedRows": len(distinct_rows),
            "totalUpdatedColumns": len(distinct_cols),
            "totalUpdatedSheets": len(distinct_sheets),
            "responses": responses,
        }

    def _parse_cell_resource(self, v: dict) -> CellValue:
        if not isinstance(v, dict):
            return CellValue()
        uev = v.get("userEnteredValue") or {}
        tv = TypedValue()
        if isinstance(uev, dict):
            if "stringValue" in uev:
                tv.stringValue = uev["stringValue"]
            if "numberValue" in uev:
                tv.numberValue = uev["numberValue"]
            if "boolValue" in uev:
                tv.boolValue = uev["boolValue"]
            if "formulaValue" in uev:
                tv.formulaValue = uev["formulaValue"]
        return CellValue(userEnteredValue=tv)

    @tool
    def batch_update_sheet(self, spreadsheet_id: str = SPREADSHEET_ID, requests: Optional[list] = None,
                           include_spreadsheet_in_response: bool = False) -> dict:
        """Apply structural, formula, filter, named-range, or validation requests.

        Args:
            spreadsheet_id: Spreadsheet id.
            requests: List of batchUpdate request objects.
            include_spreadsheet_in_response: Whether to include the updated spreadsheet.

        Returns:
            Dict with a BatchUpdateSpreadsheetResponse, or invalid_request.
        """
        if spreadsheet_id != self.config.spreadsheet.spreadsheet_id:
            return self._error(404, "Spreadsheet not found", "NOT_FOUND")
        if not isinstance(requests, list):
            return self._error(400, "Invalid request", "INVALID_ARGUMENT")
        total_cells = 0
        total_rows = 0
        total_cols = 0
        sheets_touched = set()
        for req in requests:
            if not isinstance(req, dict):
                return self._error(400, "Invalid request", "INVALID_ARGUMENT")
            if "updateCells" in req:
                uc = req["updateCells"]
                rng = uc.get("range", {})
                sheet = self._sheet_by_id(rng.get("sheetId"))
                if sheet is None:
                    return self._error(400, "Invalid request", "INVALID_ARGUMENT")
                start_row = rng.get("startRowIndex", 0)
                end_row = rng.get("endRowIndex", start_row + 1)
                start_col = rng.get("startColumnIndex", 0)
                end_col = rng.get("endColumnIndex", start_col + 1)
                rows = uc.get("rows", [])
                cells = 0
                for i, row in enumerate(rows):
                    vals = row.get("values", []) if isinstance(row, dict) else []
                    for j, v in enumerate(vals):
                        if start_row + i < end_row and start_col + j < end_col:
                            self._ensure_cell(sheet, start_row + i, start_col + j)
                            sheet.data[0].rowData[start_row + i].values[start_col + j] = self._parse_cell_resource(v)
                            cells += 1
                total_cells += cells
                total_rows += (end_row - start_row)
                total_cols += (end_col - start_col)
                sheets_touched.add(sheet.properties.title)
            elif "appendCells" in req:
                ac = req["appendCells"]
                sheet = self._sheet_by_id(ac.get("sheetId"))
                if sheet is None:
                    return self._error(400, "Invalid request", "INVALID_ARGUMENT")
                start = self._used_rows(sheet)
                rows = ac.get("rows", [])
                row_heights = []
                for i, row in enumerate(rows):
                    vals = row.get("values", []) if isinstance(row, dict) else []
                    row_heights.append(len(vals))
                    for j, v in enumerate(vals):
                        self._ensure_cell(sheet, start + i, j)
                        sheet.data[0].rowData[start + i].values[j] = self._parse_cell_resource(v)
                total_cells += sum(row_heights)
                total_rows += len(rows)
                total_cols += max(row_heights, default=0)
                sheets_touched.add(sheet.properties.title)
            elif "repeatCell" in req:
                rc = req["repeatCell"]
                rng = rc.get("range", {})
                sheet = self._sheet_by_id(rng.get("sheetId"))
                if sheet is None:
                    return self._error(400, "Invalid request", "INVALID_ARGUMENT")
                start_row = rng.get("startRowIndex", 0)
                end_row = rng.get("endRowIndex", start_row + 1)
                start_col = rng.get("startColumnIndex", 0)
                end_col = rng.get("endColumnIndex", start_col + 1)
                cell = self._parse_cell_resource(rc.get("cell", {}))
                for r in range(start_row, end_row):
                    for c in range(start_col, end_col):
                        self._ensure_cell(sheet, r, c)
                        sheet.data[0].rowData[r].values[c] = CellValue(userEnteredValue=cell.userEnteredValue)
                cells = (end_row - start_row) * (end_col - start_col)
                total_cells += cells
                total_rows += (end_row - start_row)
                total_cols += (end_col - start_col)
                sheets_touched.add(sheet.properties.title)
            elif "addNamedRange" in req:
                nr = (req["addNamedRange"] or {}).get("namedRange", {})
                if not isinstance(nr, dict) or "range" not in nr:
                    return self._error(400, "Invalid request", "INVALID_ARGUMENT")
                rg = nr["range"]
                nr_obj = NamedRange(
                    namedRangeId=nr.get("namedRangeId", f"nr_{len(self.config.spreadsheet.namedRanges) + 1}"),
                    name=nr.get("name", ""),
                    range=GridRange(
                        sheetId=rg.get("sheetId", 0),
                        startRowIndex=rg.get("startRowIndex", 0),
                        endRowIndex=rg.get("endRowIndex", 0),
                        startColumnIndex=rg.get("startColumnIndex", 0),
                        endColumnIndex=rg.get("endColumnIndex", 0),
                    ),
                )
                self.config.spreadsheet.namedRanges.append(nr_obj)
            elif "setBasicFilter" in req or "setDataValidation" in req:
                pass
            else:
                return self._error(400, "Invalid request", "INVALID_ARGUMENT")
        self._recompute_spreadsheet()
        resp = {
            "spreadsheetId": spreadsheet_id,
            "totalUpdatedCells": total_cells,
            "totalUpdatedRows": total_rows,
            "totalUpdatedColumns": total_cols,
            "totalUpdatedSheets": len(sheets_touched),
            "responses": [],
        }
        if include_spreadsheet_in_response:
            resp["updatedSpreadsheet"] = self._spreadsheet_resource(self.config.spreadsheet)
        return resp

    # ------------------------------------------------------------------
    # Analysis tools
    # ------------------------------------------------------------------
    @tool
    def get_benchmarks(self, component: Optional[str] = None, category: Optional[str] = None) -> dict:
        """Read the seeded commercial fire alarm benchmark table.

        Args:
            component: Benchmark component enum filter.
            category: Optional benchmark category/substring filter.

        Returns:
            Dict with a benchmarks list, or invalid_component.
        """
        if component is not None and component not in [b.component for b in self.config.cost_benchmarks.values()]:
            return self._error(400, "Invalid benchmark component", "INVALID_ARGUMENT")
        result = []
        for b in self.config.cost_benchmarks.values():
            if component is not None and b.component != component:
                continue
            if category is not None and category not in b.component:
                continue
            result.append(b.model_dump())
        result.sort(key=lambda x: x["id"])
        return {"benchmarks": result}

    @tool
    def compute_cost_model(self, spreadsheet_id: str = SPREADSHEET_ID, facility_ids: Optional[List[str]] = None,
                           benchmark_component: str = "addressable_system_new_install") -> dict:
        """Derive the 12-month cost model from the Line Items sheet.

        Args:
            spreadsheet_id: Spreadsheet id.
            facility_ids: Facilities whose square footage forms the divisor.
            benchmark_component: Benchmark component to compare against.

        Returns:
            Dict with category totals, per-square-foot comparison, and vendor quote totals.
        """
        if spreadsheet_id != self.config.spreadsheet.spreadsheet_id:
            return self._error(404, "Spreadsheet not found", "NOT_FOUND")
        if facility_ids is None:
            facility_ids = list(FACILITY_IDS)
        for fid in facility_ids:
            if fid not in self.config.facilities:
                return self._error(400, "Unknown facility", "INVALID_ARGUMENT")
        return self._compute_cost_model_internal(facility_ids, benchmark_component)

    @tool
    def generate_rfi_report(self, rfi_id: str, include_cost_model: bool = True, format: str = "markdown") -> dict:
        """Produce the consolidated RFI deliverable with the cost model.

        Args:
            rfi_id: Rfi.id.
            include_cost_model: Whether to include the 12-month cost model.
            format: Report format.

        Returns:
            Dict with the report object, or rfi_not_found.
        """
        rfi = self.config.rfis.get(rfi_id)
        if rfi is None:
            return self._error(404, "RFI not found", "NOT_FOUND")
        vendors = []
        for rec in rfi.recipients:
            effective_status = self._effective_recipient_status(rec, rfi)
            cs_list = [cs for cs in self.config.capability_sheets.values() if cs.rfi_id == rfi.id and cs.vendor_id == rec.vendor_id]
            gi_list = [gi for gi in self.config.gateway_interops.values() if gi.rfi_id == rfi.id and gi.vendor_id == rec.vendor_id]
            active_quotes = [q for q in self.config.quotes.values() if q.rfi_id == rfi.id and q.vendor_id == rec.vendor_id and q.status in ("submitted", "evaluated")]
            quotes_by_category = {}
            quote_total = 0.0
            for q in active_quotes:
                quotes_by_category[q.category] = quotes_by_category.get(q.category, 0.0) + q.annual_amount
                quote_total += q.annual_amount
            vendors.append({
                "vendor_id": rec.vendor_id,
                "recipient_status": effective_status,
                "capability_sheets": [
                    {"id": c.id, "device_category": c.device_category, "document_title": c.document_title, "status": c.status}
                    for c in cs_list
                ],
                "gateway_interops": [
                    {
                        "gateway_model": g.gateway_model,
                        "protocols": list(g.protocols),
                        "ul_listings": list(g.ul_listings),
                        "pathway_class": g.nfpa_72_pathway_class,
                    }
                    for g in gi_list
                ],
                "quotes_by_category": quotes_by_category,
                "quote_total_annual": round(quote_total, 2),
            })
        report = {
            "rfi_number": rfi.rfi_number,
            "title": rfi.title,
            "issue_date": rfi.issue_date,
            "due_date": rfi.due_date,
            "status": rfi.status,
            "vendors": vendors,
            "recommendation": None,
        }
        if include_cost_model:
            cm = self._compute_cost_model_internal(list(FACILITY_IDS), "addressable_system_new_install")
            report["cost_model"] = {
                "by_category": cm["by_category"],
                "total_annual": cm["total_annual"],
                "per_sq_ft_annual": cm["per_sq_ft_annual"],
                "benchmark_comparison": cm["comparison"],
            }
        return {"report": report}


DATABASE_SCHEMA = [
    VendorContact,
    Vendor,
    Facility,
    RfiRecipient,
    Rfi,
    CapabilitySheet,
    GatewayInterop,
    Quote,
    CostBenchmark,
    TypedValue,
    CellValue,
    RowData,
    SheetData,
    GridProperties,
    SheetProperties,
    Sheet,
    GridRange,
    NamedRange,
    SpreadsheetProperties,
    Spreadsheet,
    GmailHeader,
    GmailBody,
    GmailPayload,
    GmailMessage,
    GmailThread,
    ProcurementState,
]

TOOL_CLASS = TravisCountyFireMarshalProcurement
