"""The Kicking Keg - match-day UK pub operations environment.

A single module containing the Pydantic v2 database schema (all entities) and the
environment class exposing the agent tools. All state lives in ``self.config``
(an instance of :class:`TheKickingKegState`) so ``model_dump()`` captures it in full.
"""

from datetime import date
from typing import Dict, List, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

# Reference "today" for best-before calculations (delivery day).
TODAY = "2026-04-12"
TODAY_DATE = date.fromisoformat(TODAY)


# ---------------------------------------------------------------------------
# Database schema
# ---------------------------------------------------------------------------

class Condition(BaseModel):
    """Inspection flags discovered on a delivery line."""
    damaged: bool = Field(default=False, description="Whether the shipment is physically damaged")
    leaking: bool = Field(default=False, description="Whether the packaging/carton is leaking")
    dented: bool = Field(default=False, description="Whether the keg/case is dented")
    frozen: bool = Field(default=False, description="Whether the product was frozen in transit")


class ComplianceIncident(BaseModel):
    """A logged compliance incident (hidden until end of day unless queried)."""
    time: str = Field(..., description="Clock time the incident was recorded, HH:MM")
    type: str = Field(..., description="Incident category, e.g. BLACKOUT_VIOLATION, EHO_CELLAR_BREACH, UNLICENSED_SCREENING")
    detail: str = Field(..., description="Human-readable detail of the incident")


class ServingTemp(BaseModel):
    """Target serving temperature band in Celsius."""
    min_c: float = Field(default=3.0, ge=-10, le=30, description="Lower bound of the serving temperature band")
    max_c: float = Field(default=8.0, ge=-10, le=30, description="Upper bound of the serving temperature band")


class Pub(BaseModel):
    """Global pub ledger and clock."""
    pub_id: str = Field(default="pub_kicking_keg", description="Fixed venue identifier")
    name: str = Field(default="The Kicking Keg", description="Fixed venue display name")
    buyer_guid: str = Field(default="6c594bb1-xxxx-xxxx-xxxx-4e0b90b30df2", description="MarketMan BuyerGuid")
    cash: float = Field(default=4500.0, ge=0, description="Operating cash in GBP")
    reputation: float = Field(default=70.0, ge=0, le=100, description="Reputation score 0-100")
    quality_score: float = Field(default=0.0, ge=0, le=100, description="Computed end-of-day quality score")
    clock_minute: int = Field(default=540, ge=0, le=1439, description="Absolute time-of-day in minutes (540 = 09:00)")
    phase: str = Field(default="receiving", description="Current phase: receiving, prep, service, closed")
    compliance_incidents: List[ComplianceIncident] = Field(default_factory=list, description="Logged compliance incidents")
    waste_ullage: float = Field(default=0.0, ge=0, description="Litres of beer lost to fobbing, expiry and spills")
    delivery_invoice_total: float = Field(default=0.0, ge=0, description="Accrued cost of accepted delivery lines")
    revenue_today: float = Field(default=0.0, ge=0, description="Accumulated service revenue in GBP")
    notes: List[str] = Field(default_factory=list, description="Free-text notes appended by record_note")
    quality_penalty: float = Field(default=0.0, ge=0, description="Hidden accumulator of quality deductions")


class Supplier(BaseModel):
    """A drinks wholesaler that sends deliveries."""
    supplier_id: str = Field(..., description="Identifier, prefix sup_")
    name: str = Field(..., description="Wholesaler display name")
    vendor_guid: str = Field(..., description="MarketMan VendorGuid")
    reliability: float = Field(default=0.95, ge=0, le=1, description="Hidden probability a line ships exactly as ordered")
    credit_policy: str = Field(default="full_credit_on_reject", description="Credit policy for rejected lines")


class PoLine(BaseModel):
    """One ordered product line on a purchase order."""
    product_id: str = Field(..., description="FK to Product")
    ordered_qty: int = Field(default=0, ge=0, description="Quantity ordered")


class PurchaseOrder(BaseModel):
    """The order the delivery fulfils."""
    po_number: str = Field(default="PO-2026-0412", description="Order reference")
    supplier_id: str = Field(default="sup_meridian", description="FK to Supplier")
    placed_at: str = Field(default="Tue 09:00", description="Placement time")
    delivery_date: str = Field(default="Sat", description="Delivery weekday")
    status: str = Field(default="shipped", description="placed -> shipped -> received -> closed")
    lines: List[PoLine] = Field(default_factory=list, description="Ordered items as {product_id, ordered_qty}")


class DeliveryLine(BaseModel):
    """One product line on the Advance Ship Notice."""
    line_id: str = Field(..., description="Line reference, e.g. LN-001")
    product_id: str = Field(..., description="FK to Product")
    upc: str = Field(..., description="LIN02 UPC/GTIN")
    qty_shipped: int = Field(default=0, ge=0, description="SN1 quantity shipped per the ASN")
    qty_received: int = Field(default=0, ge=0, description="Physical dock count, revealed by inspection")
    accepted_qty: int = Field(default=0, ge=0, description="Quantity accepted by accept_line")
    pack_sscc: str = Field(default="", description="MAN SSCC-18 carton/pallet id")
    lot_number: str = Field(default="", description="Batch/lot id for traceability")
    best_before: str = Field(default=TODAY, description="YYYY-MM-DD sell-by date")
    arrival_temp_c: float = Field(default=18.0, ge=-30, le=55, description="Hidden arrival temperature in Celsius")
    condition: Condition = Field(default_factory=Condition, description="Inspection flags")
    status: str = Field(default="pending", description="pending -> inspected -> accepted | rejected | short")
    reject_reason: str = Field(default="", description="damaged | short | expired | wrong_product | warm")
    checked: bool = Field(default=False, description="True after inspect_delivery_line")


class DeliveryNote(BaseModel):
    """The inbound shipment notice (EDI 856 ASN)."""
    asn_id: str = Field(default="SH-2026-0412-01", description="BSN02 shipment id")
    bsn_purpose: str = Field(default="00", description="BSN01 purpose code")
    supplier_id: str = Field(default="sup_meridian", description="FK to Supplier")
    bol_number: str = Field(default="BOL-041201", description="REF BM bill of lading")
    carrier: str = Field(default="BrewLine Logistics", description="TD5 carrier")
    eta: str = Field(default="09:00", description="DTM 017 estimated delivery")
    driver_wait_minutes: int = Field(default=60, ge=0, description="Minutes the driver waits until 10:00")
    status: str = Field(default="arrived", description="expected -> arrived -> in_check -> signed | auto_closed")
    sopi_hierarchy: Dict[str, Dict[str, List[str]]] = Field(default_factory=dict, description="Pack -> item line mapping")
    lines: List[DeliveryLine] = Field(default_factory=list, description="DeliveryLine objects for the shipment")


class Product(BaseModel):
    """A catalog item with storage and serving characteristics."""
    product_id: str = Field(..., description="Identifier, prefix prd_")
    sku: str = Field(..., description="Stable SKU/barcode")
    name: str = Field(..., description="Display name")
    category: str = Field(..., description="keg_lager | cask_ale | keg_stout | cider | bottled_beer | canned_beer | soft_drink | snack")
    unit_type: str = Field(..., description="each | case | keg | firkin")
    pack_quantity: int = Field(default=1, ge=1, description="Units per case")
    storage_location: str = Field(..., description="cellar | chiller | shelf")
    sell_by_rule_days: int = Field(default=5, ge=1, description="Shelf life once on sale")
    unit_cost: float = Field(default=0.0, ge=0, description="Wholesale cost per sellable unit")
    retail_price: float = Field(default=0.0, ge=0, description="Sale price per serving")
    serving_temp_c: ServingTemp = Field(default_factory=ServingTemp, description="Target serving temperature band")
    gas_mix: str = Field(default="co2", description="co2 | n2_co2; '-' for packaged")
    settle_minutes: int = Field(default=0, ge=0, description="Cask settle time after stillage")


class StockLot(BaseModel):
    """Received inventory with lot traceability."""
    lot_id: str = Field(..., description="Identifier, prefix lot_")
    product_id: str = Field(..., description="FK to Product")
    quantity: float = Field(default=0.0, ge=0, description="Sellable units (pints for kegs/casks, units for cases)")
    best_before: str = Field(default=TODAY, description="YYYY-MM-DD inherited from DeliveryLine")
    location_id: str = Field(default="dock", description="FK to StorageLocation")
    received_at: str = Field(default="09:00", description="HH:MM time of intake")
    temp_c: float = Field(default=18.0, ge=-30, le=55, description="Current product temperature")
    conditioned: bool = Field(default=False, description="True when within +/-1C of location target and settled")
    state: str = Field(default="in_transit", description="in_transit | stored | on_tap | empty | expired | wasted")
    minutes_in_location: int = Field(default=0, ge=0, description="Minutes spent in the current location")


class StorageLocation(BaseModel):
    """Physical storage with temperature and capacity."""
    location_id: str = Field(..., description="dock | cellar | chiller | back_bar_shelf | store_shelf")
    name: str = Field(..., description="Display name")
    target_temp_c: float = Field(default=12.0, ge=-10, le=30, description="Ideal temperature in Celsius")
    current_temp_c: float = Field(default=12.0, ge=-10, le=30, description="Current temperature in Celsius")
    capacity: Optional[int] = Field(default=None, ge=1, description="Slots; None for the dock")
    load: int = Field(default=0, ge=0, description="Current occupancy")
    door_open: bool = Field(default=False, description="Whether the cellar door is open")
    sensor_id: Optional[int] = Field(default=None, description="FK to Sensor (Monnit-style)")
    cooler_target_c: Optional[float] = Field(default=None, ge=4, le=20, description="Cooler setpoint for cooled locations")
    lot_order: List[str] = Field(default_factory=list, description="Lot ids in front-to-back order (FIFO)")
    time_above_14: int = Field(default=0, ge=0, description="Accumulated minutes above 14C (cellar breach)")
    breach_logged: bool = Field(default=False, description="Whether an EHO breach has been logged for this location")
    recent_warm_loads: int = Field(default=0, ge=0, description="Warm units loaded in the current 15-minute window")
    warm_load_window_minute: int = Field(default=0, ge=0, description="Clock minute the warm-load window started")


class TapLine(BaseModel):
    """A draft tap line on the dispense system."""
    tap_line_id: str = Field(..., description="TAP-1 .. TAP-6")
    name: str = Field(..., description="Display name")
    product_id: Optional[str] = Field(default=None, description="Nullable FK to Product until a keg is connected")
    lot_id: Optional[str] = Field(default=None, description="Nullable FK to the connected StockLot")
    gas_mix: str = Field(default="co2", description="co2 | n2_co2")
    pressure_psi: float = Field(default=36.0, ge=0, description="Gas pressure in psi")
    days_since_cleaned: float = Field(default=8.0, ge=0, description="Days since the line was last cleaned")
    is_cask_line: bool = Field(default=False, description="True for cask ale lines (7-day cleaning window)")
    status: str = Field(default="idle", description="idle | ready | pouring | fobbing | out")


class SensorReading(BaseModel):
    """Monnit SensorDataMessages envelope for one reading."""
    DataMessageGUID: str = Field(..., description="Message GUID")
    SensorID: int = Field(..., description="Monnit SensorID")
    MessageDate: str = Field(..., description="Message date, /Date(ms)/ format")
    State: int = Field(default=18, description="Sensor state code")
    SignalStrength: int = Field(default=68, ge=0, le=100, description="Signal strength")
    Voltage: float = Field(default=3.12, ge=0, description="Battery voltage")
    Battery: int = Field(default=100, ge=0, le=100, description="Battery percent")
    Data: str = Field(..., description="Data value as string")
    DisplayData: str = Field(..., description="Display string, e.g. 12.6 deg C")
    PlotValue: str = Field(..., description="Plot value as string")
    MetNotificationRequirements: bool = Field(default=False, description="Notification flag")
    GatewayID: int = Field(default=995495, description="Gateway id")
    DataValues: str = Field(..., description="Data values string")
    DataTypes: str = Field(default="TemperatureData", description="Data type name")
    PlotValues: str = Field(..., description="Plot values string")
    PlotLabels: str = Field(default="Celsius", description="Plot label")


class Sensor(BaseModel):
    """A Monnit-style temperature telemetry sensor."""
    sensor_id: int = Field(..., description="Monnit SensorID, e.g. 861001")
    sensor_name: str = Field(..., description="Display name")
    application_id: int = Field(default=2, description="Monnit application id (temperature = 2)")
    data_types: str = Field(default="TemperatureData", description="Data type name")
    plot_labels: str = Field(default="Celsius", description="Plot label")
    last_reading: SensorReading = Field(..., description="Most recent SensorDataMessages reading")


class SignalSource(BaseModel):
    """A broadcast source (satellite, streaming or signage)."""
    source_id: str = Field(..., description="sky_sat_box | stream_box | signage_player")
    source_type: str = Field(..., description="satellite | streaming | signage")
    channel_id: Optional[str] = Field(default=None, description="Nullable FK to Broadcast")
    state: str = Field(default="off", description="off | booting | no_signal | ready | streaming | buffering | syncing")
    bandwidth_mbps: float = Field(default=0.0, ge=0, description="Current WAN usage")
    licensed: Optional[bool] = Field(default=None, description="Commercial-subscription flag; None for signage")
    stream_key: Optional[str] = Field(default=None, description="IVS-style stream key")
    playback_url: Optional[str] = Field(default=None, description="IVS-style playback URL")
    state_since_minute: int = Field(default=0, ge=0, description="Clock minute the current state began")


class AvDevice(BaseModel):
    """A screen or audio endpoint in the venue."""
    device_id: str = Field(..., description="main_bar_screen | lounge_screen | corner_screen | beer_garden_tv")
    zone_id: str = Field(..., description="FK to VenueZone")
    current_source: Optional[str] = Field(default=None, description="Nullable FK to SignalSource")
    input: str = Field(default="HDMI1", description="HDMI input number")
    state: str = Field(default="off", description="off | on | test_pattern | no_signal | playing")
    has_speakers: bool = Field(default=True, description="Hidden; beer_garden has no speakers")
    aspect_ok: bool = Field(default=True, description="False for screens with overscan/zoom issues")


class Broadcast(BaseModel):
    """A fixture of the day (Sky/TNT/foreign feed)."""
    broadcast_id: str = Field(..., description="BRD-001 .. BRD-003")
    fixture: str = Field(..., description="Match name")
    provider: str = Field(..., description="Sky Sports | TNT Sports | Amazon Prime | (foreign feed)")
    kickoff: str = Field(..., description="HH:MM kickoff time")
    blackout_applies: bool = Field(default=False, description="True iff kickoff inside Sat 14:45-17:15")
    channel_state: str = Field(default="pre_roll", description="pre_roll | live | off_air")


class VenueZone(BaseModel):
    """A physical area with audio routing."""
    zone_id: str = Field(..., description="bar | lounge | beer_garden")
    speakers: bool = Field(default=True, description="Presence of audio endpoints")
    gain_db: float = Field(default=-12.0, ge=-60, le=12, description="Q-SYS output gain in dB")
    mute: bool = Field(default=False, description="Whether zone audio is muted")
    demand_multiplier: float = Field(default=1.0, ge=0, description="Customer demand coefficient")


# ---------------------------------------------------------------------------
# Reference data builders
# ---------------------------------------------------------------------------

def _build_products() -> Dict[str, Product]:
    """Build the 16-product MarketMan catalog."""
    products: Dict[str, Product] = {}

    def add(pid: str, sku: str, name: str, category: str, unit_type: str, pack: int,
            storage: str, sell_by: int, cost: float, retail: float,
            smin: float, smax: float, gas: str, settle: int) -> None:
        products[pid] = Product(
            product_id=pid, sku=sku, name=name, category=category, unit_type=unit_type,
            pack_quantity=pack, storage_location=storage, sell_by_rule_days=sell_by,
            unit_cost=cost, retail_price=retail, serving_temp_c=ServingTemp(min_c=smin, max_c=smax),
            gas_mix=gas, settle_minutes=settle,
        )

    add("prd_lager50", "5012345678901", "Premium Lager 50L Keg", "keg_lager", "keg", 1, "cellar", 5, 118.00, 5.20, 3.0, 5.0, "co2", 0)
    add("prd_lager30", "5012345678902", "Standard Lager 30L Keg", "keg_lager", "keg", 1, "cellar", 5, 72.00, 4.80, 3.0, 5.0, "co2", 0)
    add("prd_cask", "5012345678903", "Golden Bitter 9gal Firkin", "cask_ale", "firkin", 1, "cellar", 3, 96.00, 4.60, 11.0, 13.0, "co2", 120)
    add("prd_stout", "5012345678904", "Irish Stout 50L Keg", "keg_stout", "keg", 1, "cellar", 5, 124.00, 5.40, 5.0, 8.0, "n2_co2", 0)
    add("prd_cider", "5012345678905", "Apple Cider 30L Keg", "cider", "keg", 1, "cellar", 5, 68.00, 4.90, 5.0, 8.0, "co2", 0)
    add("prd_bbottled", "5012345678906", "Bottled Lager 24x330ml", "bottled_beer", "case", 24, "shelf", 90, 18.50, 3.20, 4.0, 10.0, "-", 0)
    add("prd_abottled", "5012345678907", "Bottled Ale 12x500ml", "bottled_beer", "case", 12, "shelf", 120, 16.00, 3.60, 8.0, 13.0, "-", 0)
    add("prd_cans", "5012345678908", "Craft Cans 24x440ml", "canned_beer", "case", 24, "shelf", 60, 19.00, 3.40, 4.0, 10.0, "-", 0)
    add("prd_cola_syrup", "5012345678909", "Cola Post-Mix Syrup", "soft_drink", "each", 1, "shelf", 180, 22.00, 0.40, 2.0, 6.0, "-", 0)
    add("prd_lemonade", "5012345678910", "Lemonade 12x1L", "soft_drink", "case", 12, "shelf", 45, 9.00, 1.80, 2.0, 6.0, "-", 0)
    add("prd_tonic", "5012345678911", "Tonic 12x1L", "soft_drink", "case", 12, "shelf", 45, 8.00, 1.80, 2.0, 6.0, "-", 0)
    add("prd_crisps", "5012345678912", "Crisps 24x45g", "snack", "case", 24, "shelf", 30, 7.50, 1.20, 10.0, 20.0, "-", 0)
    add("prd_nuts", "5012345678913", "Peanuts 12x150g", "snack", "case", 12, "shelf", 60, 6.00, 1.50, 10.0, 20.0, "-", 0)
    add("prd_chiller_white", "5012345678914", "Chilled White Wine 6x75cl", "bottled_beer", "case", 6, "chiller", 365, 21.00, 5.00, 4.0, 8.0, "-", 0)
    add("prd_chiller_prosecco", "5012345678915", "Prosecco 6x75cl", "bottled_beer", "case", 6, "chiller", 365, 24.00, 5.50, 4.0, 8.0, "-", 0)
    add("prd_keg_extra", "5012345678916", "Extra Cold Lager 30L Keg", "keg_lager", "keg", 1, "cellar", 5, 76.00, 5.00, 1.0, 3.0, "co2", 0)
    return products


PRODUCT_CATALOG = _build_products()


def _default_products() -> Dict[str, Product]:
    return dict(PRODUCT_CATALOG)


def _default_suppliers() -> Dict[str, Supplier]:
    return {
        "sup_meridian": Supplier(supplier_id="sup_meridian", name="Meridian Drinks Wholesale",
                                 vendor_guid="vnd_8f3a91", reliability=0.97, credit_policy="full_credit_on_reject"),
        "sup_orchard": Supplier(supplier_id="sup_orchard", name="Orchard Cider Co.",
                                vendor_guid="vnd_2c44b8", reliability=0.90, credit_policy="full_credit_on_reject"),
    }


def _default_locations() -> Dict[str, StorageLocation]:
    return {
        "dock": StorageLocation(location_id="dock", name="Loading Dock", target_temp_c=18.0, current_temp_c=18.0, capacity=None, load=0, door_open=False, sensor_id=None, cooler_target_c=None),
        "cellar": StorageLocation(location_id="cellar", name="Cellar (stillage + keg rack)", target_temp_c=12.0, current_temp_c=12.0, capacity=16, load=0, door_open=False, sensor_id=861001, cooler_target_c=12.0),
        "chiller": StorageLocation(location_id="chiller", name="Under-counter chiller", target_temp_c=4.0, current_temp_c=4.0, capacity=40, load=0, door_open=False, sensor_id=861002, cooler_target_c=4.0),
        "back_bar_shelf": StorageLocation(location_id="back_bar_shelf", name="Back-bar shelf", target_temp_c=18.0, current_temp_c=18.0, capacity=30, load=0, door_open=False, sensor_id=None, cooler_target_c=None),
        "store_shelf": StorageLocation(location_id="store_shelf", name="Store room shelf", target_temp_c=18.0, current_temp_c=18.0, capacity=50, load=0, door_open=False, sensor_id=None, cooler_target_c=None),
    }


def _default_tap_lines() -> Dict[str, TapLine]:
    def add(tid: str, name: str, gas: str, psi: float, cask: bool = False) -> TapLine:
        return TapLine(tap_line_id=tid, name=name, gas_mix=gas, pressure_psi=psi, days_since_cleaned=8.0, is_cask_line=cask)

    return {
        "TAP-1": add("TAP-1", "Main bar premium lager", "co2", 36.0, False),
        "TAP-2": add("TAP-2", "Main bar standard lager", "co2", 36.0, False),
        "TAP-3": add("TAP-3", "Cask ale 1", "co2", 10.0, True),
        "TAP-4": add("TAP-4", "Cask ale 2", "co2", 10.0, True),
        "TAP-5": add("TAP-5", "Stout", "n2_co2", 38.0, False),
        "TAP-6": add("TAP-6", "Cider", "co2", 30.0, False),
    }


def _build_reading(sensor_id: int, temp_c: float, clock_minute: int) -> SensorReading:
    """Build a deterministic Monnit-shaped reading for a sensor."""
    base_ts = 1649721221000
    ts = base_ts + (clock_minute - 540) * 60000
    temp_str = f"{temp_c:.1f}"
    return SensorReading(
        DataMessageGUID=f"15e0e4b7-4a67-40a1-bab2-{sensor_id:012d}",
        SensorID=sensor_id,
        MessageDate=f"/Date({ts})/",
        State=18,
        SignalStrength=68,
        Voltage=3.12,
        Battery=100,
        Data=temp_str,
        DisplayData=f"{temp_str} deg C",
        PlotValue=temp_str,
        MetNotificationRequirements=False,
        GatewayID=995495,
        DataValues=temp_str,
        DataTypes="TemperatureData",
        PlotValues=temp_str,
        PlotLabels="Celsius",
    )


def _default_sensors() -> Dict[int, Sensor]:
    return {
        861001: Sensor(sensor_id=861001, sensor_name="Cellar - main", last_reading=_build_reading(861001, 12.0, 540)),
        861002: Sensor(sensor_id=861002, sensor_name="Chiller - undercounter", last_reading=_build_reading(861002, 4.0, 540)),
        861003: Sensor(sensor_id=861003, sensor_name="Keg font - bar", last_reading=_build_reading(861003, 12.0, 540)),
    }


def _default_sources() -> Dict[str, SignalSource]:
    return {
        "sky_sat_box": SignalSource(source_id="sky_sat_box", source_type="satellite", licensed=True),
        "stream_box": SignalSource(source_id="stream_box", source_type="streaming", licensed=True),
        "signage_player": SignalSource(source_id="signage_player", source_type="signage", licensed=None),
    }


def _default_devices() -> Dict[str, AvDevice]:
    return {
        "main_bar_screen": AvDevice(device_id="main_bar_screen", zone_id="bar", input="HDMI1", state="off", has_speakers=True, aspect_ok=False),
        "lounge_screen": AvDevice(device_id="lounge_screen", zone_id="lounge", input="HDMI1", state="off", has_speakers=True, aspect_ok=True),
        "corner_screen": AvDevice(device_id="corner_screen", zone_id="bar", input="HDMI1", state="off", has_speakers=True, aspect_ok=True),
        "beer_garden_tv": AvDevice(device_id="beer_garden_tv", zone_id="beer_garden", input="HDMI1", state="off", has_speakers=False, aspect_ok=True),
    }


def _default_broadcasts() -> Dict[str, Broadcast]:
    return {
        "BRD-001": Broadcast(broadcast_id="BRD-001", fixture="United vs City (Premier League)", provider="Sky Sports", kickoff="17:30", blackout_applies=False),
        "BRD-002": Broadcast(broadcast_id="BRD-002", fixture="County League: Albion v Rovers", provider="TNT Sports", kickoff="12:30", blackout_applies=False),
        "BRD-003": Broadcast(broadcast_id="BRD-003", fixture="Arsenal vs Liverpool", provider="(foreign feed)", kickoff="15:00", blackout_applies=True),
    }


def _default_zones() -> Dict[str, VenueZone]:
    return {
        "bar": VenueZone(zone_id="bar", speakers=True, gain_db=-12.0, mute=False, demand_multiplier=1.0),
        "lounge": VenueZone(zone_id="lounge", speakers=True, gain_db=-12.0, mute=False, demand_multiplier=1.0),
        "beer_garden": VenueZone(zone_id="beer_garden", speakers=False, gain_db=-12.0, mute=False, demand_multiplier=1.0),
    }


def _default_delivery_lines() -> List[DeliveryLine]:
    """Build the default 11-line ASN with hidden discrepancies and defects."""
    lines: List[DeliveryLine] = []

    def add(line_id: str, product_id: str, shipped: int, received: int, best_before: str,
            temp: float, sscc: str, lot: str, damaged: bool = False) -> None:
        product = PRODUCT_CATALOG[product_id]
        lines.append(DeliveryLine(
            line_id=line_id, product_id=product_id, upc=product.sku,
            qty_shipped=shipped, qty_received=received, accepted_qty=0,
            pack_sscc=sscc, lot_number=lot, best_before=best_before,
            arrival_temp_c=temp, condition=Condition(damaged=damaged),
            status="pending", reject_reason="", checked=False,
        ))

    add("LN-001", "prd_lager50", 2, 2, "2026-05-03", 16.5, "000123456789012345", "LOT-0412-01")
    add("LN-002", "prd_lager30", 2, 1, "2026-05-03", 17.0, "000123456789012345", "LOT-0412-02")
    add("LN-003", "prd_cask", 2, 2, "2026-05-10", 18.0, "000123456789012346", "LOT-0412-03", damaged=True)
    add("LN-004", "prd_stout", 1, 1, "2026-05-03", 17.5, "000123456789012346", "LOT-0412-04")
    add("LN-005", "prd_cider", 1, 2, "2026-05-03", 16.0, "000123456789012347", "LOT-0412-05")
    add("LN-006", "prd_bbottled", 2, 2, "2026-06-01", 18.0, "000123456789012347", "LOT-0412-06")
    add("LN-007", "prd_cans", 2, 1, "2026-05-15", 18.5, "000123456789012347", "LOT-0412-07")
    add("LN-008", "prd_crisps", 3, 3, "2026-06-15", 18.0, "000123456789012348", "LOT-0412-08")
    add("LN-009", "prd_chiller_white", 1, 1, "2026-09-01", 18.0, "000123456789012348", "LOT-0412-09")
    add("LN-010", "prd_keg_extra", 1, 1, "2026-04-25", 16.5, "000123456789012348", "LOT-0412-10")
    add("LN-011", "prd_lemonade", 1, 1, "2026-06-10", 18.0, "000123456789012348", "LOT-0412-11")
    return lines


def _default_delivery_note() -> DeliveryNote:
    return DeliveryNote(
        asn_id="SH-2026-0412-01",
        bsn_purpose="00",
        supplier_id="sup_meridian",
        bol_number="BOL-041201",
        carrier="BrewLine Logistics",
        eta="09:00",
        driver_wait_minutes=60,
        status="arrived",
        sopi_hierarchy={
            "SH-2026-0412-01": {
                "PAL-1": ["LN-001", "LN-002"],
                "PAL-2": ["LN-003", "LN-004"],
                "PAL-3": ["LN-005", "LN-006", "LN-007"],
                "PAL-4": ["LN-008", "LN-009", "LN-010", "LN-011"],
            }
        },
        lines=_default_delivery_lines(),
    )


def _default_purchase_order() -> PurchaseOrder:
    lines: List[PoLine] = []
    for line in _default_delivery_lines():
        lines.append(PoLine(product_id=line.product_id, ordered_qty=line.qty_shipped))
    return PurchaseOrder(po_number="PO-2026-0412", supplier_id="sup_meridian", placed_at="Tue 09:00",
                         delivery_date="Sat", status="shipped", lines=lines)


class TheKickingKegState(BaseModel):
    """Top-level scenario model holding the complete pub state."""
    pub: Pub = Field(default_factory=Pub, description="Global pub ledger and clock")
    suppliers: Dict[str, Supplier] = Field(default_factory=_default_suppliers, description="Wholesale suppliers by id")
    purchase_order: PurchaseOrder = Field(default_factory=_default_purchase_order, description="Today's purchase order")
    delivery_note: DeliveryNote = Field(default_factory=_default_delivery_note, description="Today's Advance Ship Notice")
    products: Dict[str, Product] = Field(default_factory=_default_products, description="Catalog products by id")
    stock_lots: Dict[str, StockLot] = Field(default_factory=dict, description="Received inventory lots by id")
    locations: Dict[str, StorageLocation] = Field(default_factory=_default_locations, description="Storage locations by id")
    tap_lines: Dict[str, TapLine] = Field(default_factory=_default_tap_lines, description="Draft tap lines by id")
    sensors: Dict[int, Sensor] = Field(default_factory=_default_sensors, description="Monnit sensors by id")
    signal_sources: Dict[str, SignalSource] = Field(default_factory=_default_sources, description="Broadcast sources by id")
    av_devices: Dict[str, AvDevice] = Field(default_factory=_default_devices, description="Screens by id")
    broadcasts: Dict[str, Broadcast] = Field(default_factory=_default_broadcasts, description="Fixtures by id")
    zones: Dict[str, VenueZone] = Field(default_factory=_default_zones, description="Venue zones by id")
    lot_counter: int = Field(default=0, ge=0, description="Deterministic lot id counter")
    kickoff_captured: bool = Field(default=False, description="Whether kickoff metrics have been captured")
    taps_at_kickoff: int = Field(default=0, ge=0, description="Taps pouring at the 17:30 kickoff")
    screens_at_kickoff: int = Field(default=0, ge=0, description="Screens live with audio at the 17:30 kickoff")
    overhead: float = Field(default=450.0, ge=0, description="Fixed daily operating overhead")
    qrc_id: int = Field(default=100, ge=0, description="QRC JSON-RPC id counter")


DATABASE_SCHEMA = [
    Condition, ComplianceIncident, ServingTemp, Pub, Supplier, PoLine, PurchaseOrder,
    DeliveryLine, DeliveryNote, Product, StockLot, StorageLocation, TapLine,
    SensorReading, Sensor, SignalSource, AvDevice, Broadcast, VenueZone,
    TheKickingKegState,
]


# ---------------------------------------------------------------------------
# Environment class
# ---------------------------------------------------------------------------

class TheKickingKeg:
    """Match-day operations environment for The Kicking Keg pub."""

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = TheKickingKegState(**config)

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _fmt(minute: int) -> str:
        h = minute // 60
        m = minute % 60
        return f"{h:02d}:{m:02d}"

    def _tick(self, minutes: int) -> List[str]:
        """Advance the clock in 5-minute steps applying continuous dynamics."""
        events: List[str] = []
        remaining = minutes
        while remaining > 0:
            step = min(5, remaining)
            self.config.pub.clock_minute += step
            remaining -= step
            self._step_dynamics(step, events)
        return events

    def _step_dynamics(self, step: int, events: List[str]) -> None:
        pub = self.config.pub
        cfg = self.config
        clock = pub.clock_minute

        # --- Storage temperatures ---
        for loc in cfg.locations.values():
            if loc.capacity is None:
                continue
            if loc.location_id == "cellar" and loc.door_open:
                loc.current_temp_c = round(loc.current_temp_c + 0.5 * (step / 5.0), 2)
            target = loc.cooler_target_c if loc.cooler_target_c is not None else loc.target_temp_c
            diff = target - loc.current_temp_c
            rate = 0.05 if loc.current_temp_c > 14.0 else 0.12
            loc.current_temp_c = round(loc.current_temp_c + diff * rate * (step / 5.0), 2)

        # --- EHO cellar breach tracking ---
        cellar = cfg.locations.get("cellar")
        if cellar is not None:
            if cellar.current_temp_c > 14.0:
                cellar.time_above_14 += step
                if cellar.time_above_14 >= 30 and not cellar.breach_logged:
                    cellar.breach_logged = True
                    pub.compliance_incidents.append(ComplianceIncident(
                        time=self._fmt(clock),
                        type="EHO_CELLAR_BREACH",
                        detail="Cellar temperature above 14 deg C for more than 30 minutes.",
                    ))
                    pub.reputation = max(0.0, pub.reputation - 5)
                    pub.quality_penalty += 15
                    events.append("EHO cellar breach logged: temperature above 14 deg C for 30 minutes.")
            else:
                cellar.time_above_14 = 0

        # --- Stock lot temperatures ---
        for lot in cfg.stock_lots.values():
            if lot.location_id in cfg.locations:
                loc = cfg.locations[lot.location_id]
                if loc.capacity is not None:
                    diff = loc.current_temp_c - lot.temp_c
                    lot.temp_c = round(lot.temp_c + diff * 0.08 * (step / 5.0), 2)
                    lot.minutes_in_location += step
            self._update_conditioning(lot)

        # --- Line fouling ---
        for line in cfg.tap_lines.values():
            line.days_since_cleaned = round(line.days_since_cleaned + step / 1440.0, 4)

        # --- Sensor telemetry ---
        self._refresh_sensors()

        # --- Delivery auto-finalize at 10:00 ---
        if clock >= 600 and cfg.delivery_note.status not in ("signed", "auto_closed"):
            self._finalize_delivery(auto=True)
            events.append("Delivery auto-finalized: driver left at 10:00 and all lines were accepted as-is.")

        # --- Phase transitions ---
        if pub.phase == "receiving" and clock >= 600:
            pub.phase = "prep"
            events.append("Receiving closed; prep phase begins.")
        if pub.phase == "prep" and clock >= 960:
            pub.phase = "service"
            events.append("Doors opened at 16:00 - demand simulation running.")
        if pub.phase == "service" and clock >= 1200:
            pub.phase = "closed"
            events.append("Day closed at 20:00.")

        # --- Sources / devices / bandwidth ---
        self._refresh_sources_devices()

        # --- Expired stock write-off ---
        for lot in list(cfg.stock_lots.values()):
            if lot.state in ("stored", "in_transit", "on_tap") and lot.best_before < TODAY:
                pub.waste_ullage = round(pub.waste_ullage + self._lot_litres(lot), 2)
                lot.state = "wasted"
                pub.quality_penalty += 8
                events.append(f"StockLot {lot.lot_id} expired and was written off as waste.")

        # --- Service simulation ---
        if pub.phase == "service" and clock < 1200:
            self._simulate_service_step(step, events)

        # --- Kickoff metric capture ---
        if not cfg.kickoff_captured and clock >= 1050:
            cfg.taps_at_kickoff = self._count_taps_pouring()
            cfg.screens_at_kickoff = self._count_screens_live()
            cfg.kickoff_captured = True
            events.append(f"Kick-off at 17:30 - {cfg.taps_at_kickoff} taps pouring, "
                          f"{cfg.screens_at_kickoff} screens live with audio.")

    def _update_conditioning(self, lot: StockLot) -> None:
        loc = self.config.locations.get(lot.location_id)
        if loc is None or loc.capacity is None:
            return
        product = self.config.products.get(lot.product_id)
        if product is None:
            return
        required = product.settle_minutes if product.settle_minutes > 0 else 90
        if abs(lot.temp_c - loc.target_temp_c) <= 1.0 and lot.minutes_in_location >= required:
            lot.conditioned = True

    def _refresh_sensors(self) -> None:
        loc_by_sensor = {loc.sensor_id: loc for loc in self.config.locations.values() if loc.sensor_id is not None}
        for sensor in self.config.sensors.values():
            loc = loc_by_sensor.get(sensor.sensor_id)
            temp = loc.current_temp_c if loc is not None else 12.0
            sensor.last_reading = _build_reading(sensor.sensor_id, temp, self.config.pub.clock_minute)

    def _refresh_sources_devices(self) -> None:
        sources = self.config.signal_sources
        stream = sources.get("stream_box")
        signage = sources.get("signage_player")
        devices = self.config.av_devices

        signage_used = any(d.current_source == "signage_player" for d in devices.values())
        if signage_used:
            signage.state = "syncing"
            signage.bandwidth_mbps = 18.0
        else:
            signage.state = "off"
            signage.bandwidth_mbps = 0.0

        if stream is not None:
            if stream.state == "booting" and self.config.pub.clock_minute - stream.state_since_minute >= 15:
                stream.state = "streaming"
            stream.bandwidth_mbps = 12.0 if stream.state in ("streaming", "buffering") else 0.0
            total_bandwidth = stream.bandwidth_mbps + signage.bandwidth_mbps
            if stream.state == "streaming" and signage_used and total_bandwidth > 25:
                stream.state = "buffering"
            elif stream.state == "buffering" and not (signage_used and total_bandwidth > 25):
                stream.state = "streaming"

        for device in devices.values():
            if device.current_source is None:
                continue
            src = sources.get(device.current_source)
            if src is None:
                continue
            if src.state in ("ready", "streaming", "syncing"):
                device.state = "playing"
            else:
                device.state = "no_signal"

    def _simulate_service_step(self, step: int, events: List[str]) -> None:
        pub = self.config.pub
        cfg = self.config
        chunks = step / 5.0

        screen_zones = set()
        audio_zones = set()
        for device in cfg.av_devices.values():
            if device.state != "playing" or device.current_source is None:
                continue
            src = cfg.signal_sources.get(device.current_source)
            if src is None or not src.channel_id or src.channel_id not in cfg.broadcasts:
                continue
            brd = cfg.broadcasts[src.channel_id]
            if brd.blackout_applies:
                if not any(i.type == "BLACKOUT_VIOLATION" and "shown during service" in i.detail for i in pub.compliance_incidents):
                    self._record_incident("BLACKOUT_VIOLATION", "Blacked-out fixture shown during service.", 10)
            if src.licensed is False:
                if not any(i.type == "UNLICENSED_SCREENING" for i in pub.compliance_incidents):
                    self._record_incident("UNLICENSED_SCREENING", f"Match shown from unlicensed source {src.source_id}.", 10)
            zone = cfg.zones.get(device.zone_id)
            if zone is None:
                continue
            screen_zones.add(device.zone_id)
            if zone.speakers and not zone.mute and device.has_speakers:
                audio_zones.add(device.zone_id)

        demand_mult = 1.0 + len(screen_zones) * 1.0 + len(audio_zones) * 0.15
        taps = self._count_taps_pouring()
        if taps >= 4:
            taps_factor = 1.2
        elif taps >= 2:
            taps_factor = 1.0
        else:
            taps_factor = 0.6
        rep_mult = self._reputation_multiplier()
        customers = max(0, round(2.0 * demand_mult * taps_factor * rep_mult * chunks))
        avg_spend = 5.0 if taps >= 2 else 3.6
        revenue = customers * avg_spend
        pub.revenue_today = round(pub.revenue_today + revenue, 2)
        pub.cash = round(pub.cash + revenue, 2)

        # Draft depletion (65% of customers drink draft)
        draft_pints = int(round(customers * 0.65))
        remaining = draft_pints
        on_tap_lots = sorted(
            [lot for lot in cfg.stock_lots.values() if lot.state == "on_tap" and lot.quantity > 0],
            key=lambda l: (l.best_before, l.lot_id),
        )
        for lot in on_tap_lots:
            if remaining <= 0:
                break
            take = min(remaining, int(lot.quantity))
            lot.quantity = round(lot.quantity - take, 2)
            remaining -= take
            if lot.quantity <= 0:
                lot.state = "empty"
                for line in cfg.tap_lines.values():
                    if line.lot_id == lot.lot_id:
                        line.status = "out"
                pub.reputation = max(0.0, pub.reputation - 2)
                events.append(f"{lot.lot_id} ran dry - an 86 on the bar.")
        if remaining > 0:
            pub.reputation = max(0.0, pub.reputation - 1)
            events.append("Draft demand exceeded supply - customers left disappointed.")

        # Packaged depletion (25% of customers buy packaged)
        bottle_units = int(round(customers * 0.25))
        remaining_b = bottle_units
        shelf_lots = sorted(
            [lot for lot in cfg.stock_lots.values()
             if lot.state == "stored" and lot.location_id in ("back_bar_shelf", "store_shelf") and lot.quantity > 0],
            key=lambda l: (l.best_before, l.lot_id),
        )
        for lot in shelf_lots:
            if remaining_b <= 0:
                break
            take = min(remaining_b, int(lot.quantity))
            lot.quantity = round(lot.quantity - take, 2)
            remaining_b -= take
            if lot.quantity <= 0:
                lot.state = "empty"

        # Fobbing/waste from bad lines
        for line in cfg.tap_lines.values():
            if line.lot_id is None or line.status in ("out", "idle"):
                continue
            lot = cfg.stock_lots.get(line.lot_id)
            if lot is None or lot.quantity <= 0:
                continue
            if self._line_is_bad(line):
                line.status = "fobbing"
                pub.waste_ullage = round(pub.waste_ullage + 0.2 * chunks, 2)
                pub.quality_penalty += 0.5 * chunks
            elif line.status in ("ready", "fobbing"):
                line.status = "pouring"

        # Per-zone demand multipliers for visibility
        for zone in cfg.zones.values():
            zs = 1.0
            if zone.zone_id in screen_zones:
                zs += 1.0
            if zone.zone_id in audio_zones:
                zs += 0.15
            zone.demand_multiplier = round(zs, 2)

    def _count_taps_pouring(self) -> int:
        count = 0
        for line in self.config.tap_lines.values():
            if line.lot_id is None:
                continue
            lot = self.config.stock_lots.get(line.lot_id)
            if lot is not None and lot.quantity > 0 and line.status in ("ready", "pouring"):
                count += 1
        return count

    def _count_screens_live(self) -> int:
        count = 0
        for device in self.config.av_devices.values():
            if device.state != "playing" or device.current_source is None:
                continue
            src = self.config.signal_sources.get(device.current_source)
            if src is None or not src.channel_id or src.channel_id not in self.config.broadcasts:
                continue
            zone = self.config.zones.get(device.zone_id)
            if zone is not None and zone.speakers and not zone.mute and device.has_speakers:
                count += 1
        return count

    def _reputation_band(self) -> str:
        r = self.config.pub.reputation
        if r < 40:
            return "struggling"
        if r < 60:
            return "acceptable"
        if r < 80:
            return "popular"
        if r < 90:
            return "renowned"
        return "legendary"

    def _reputation_multiplier(self) -> float:
        return {"struggling": 0.6, "acceptable": 0.8, "popular": 1.0, "renowned": 1.15, "legendary": 1.3}[self._reputation_band()]

    def _record_incident(self, itype: str, detail: str, rep_loss: float) -> None:
        pub = self.config.pub
        pub.compliance_incidents.append(ComplianceIncident(time=self._fmt(pub.clock_minute), type=itype, detail=detail))
        pub.reputation = max(0.0, pub.reputation - rep_loss)

    def _finalize_delivery(self, auto: bool) -> int:
        note = self.config.delivery_note
        pub = self.config.pub
        created = 0
        total = 0.0
        if auto:
            for line in note.lines:
                qty = line.qty_shipped
                product = self.config.products[line.product_id]
                total += qty * product.unit_cost
                for _ in range(qty):
                    self._create_lot(line)
                    created += 1
                line.accepted_qty = qty
                line.status = "accepted"
            note.status = "auto_closed"
            for line in note.lines:
                if line.condition.damaged or line.condition.leaking or line.condition.dented:
                    pub.waste_ullage = round(pub.waste_ullage + 2.0 * line.qty_shipped, 2)
        else:
            for line in note.lines:
                if line.accepted_qty > 0:
                    product = self.config.products[line.product_id]
                    total += line.accepted_qty * product.unit_cost
                    for _ in range(line.accepted_qty):
                        self._create_lot(line)
                        created += 1
            note.status = "signed"
        pub.delivery_invoice_total = round(total, 2)
        pub.cash = round(pub.cash - pub.delivery_invoice_total, 2)
        self.config.purchase_order.status = "received"
        return created

    def _create_lot(self, line: DeliveryLine) -> StockLot:
        product = self.config.products[line.product_id]
        self.config.lot_counter += 1
        lot_id = f"lot_{self.config.lot_counter:03d}"
        quantity = self._sellable_units(product, 1)
        lot = StockLot(
            lot_id=lot_id,
            product_id=line.product_id,
            quantity=float(quantity),
            best_before=line.best_before,
            location_id="dock",
            received_at=self._fmt(self.config.pub.clock_minute),
            temp_c=line.arrival_temp_c,
            conditioned=False,
            state="in_transit",
            minutes_in_location=0,
        )
        self.config.stock_lots[lot_id] = lot
        dock = self.config.locations.get("dock")
        if dock is not None and lot_id not in dock.lot_order:
            dock.lot_order.append(lot_id)
        return lot

    def _sellable_units(self, product: Product, qty: int) -> float:
        if product.unit_type == "firkin":
            per = 72.0
        elif product.unit_type == "keg":
            per = 88.0 if "50L" in product.name else 52.0
        elif product.unit_type == "case":
            per = float(product.pack_quantity)
        else:
            per = 1.0
        return per * qty

    def _lot_litres(self, lot: StockLot) -> float:
        product = self.config.products.get(lot.product_id)
        if product is not None and product.unit_type in ("keg", "firkin"):
            return lot.quantity * 0.568
        return lot.quantity * 0.5

    def _allowed_locations(self, product: Product) -> List[str]:
        if product.storage_location == "cellar":
            return ["cellar"]
        if product.storage_location == "chiller":
            return ["chiller"]
        return ["back_bar_shelf", "store_shelf"]

    def _band(self, loc: StorageLocation) -> str:
        if loc.capacity is None:
            return "ambient"
        if abs(loc.current_temp_c - loc.target_temp_c) <= 1.0:
            return "within range"
        if loc.current_temp_c < loc.target_temp_c - 1.0:
            return "too cold"
        if loc.current_temp_c <= loc.target_temp_c + 2.0:
            return "too warm"
        return "breach risk"

    def _line_window(self, line: TapLine) -> int:
        return 7 if line.is_cask_line else 14

    def _line_is_bad(self, line: TapLine) -> bool:
        if line.lot_id is None:
            return False
        lot = self.config.stock_lots.get(line.lot_id)
        if lot is None:
            return False
        product = self.config.products.get(lot.product_id)
        if line.days_since_cleaned > self._line_window(line):
            return True
        if lot.best_before < TODAY:
            return True
        if product is not None and line.gas_mix != product.gas_mix:
            return True
        loc = self.config.locations.get(lot.location_id)
        if loc is not None and lot.temp_c > loc.target_temp_c + 1.0:
            return True
        return False

    def _pour_report(self, line: TapLine) -> dict:
        lot = self.config.stock_lots[line.lot_id]
        product = self.config.products[lot.product_id]
        dirty = line.days_since_cleaned > self._line_window(line)
        gas_ok = line.gas_mix == product.gas_mix
        loc = self.config.locations.get(lot.location_id)
        temp_ok = lot.conditioned and (loc is None or lot.temp_c <= loc.target_temp_c + 1.0)
        expired = lot.best_before < TODAY

        temperature = "chilled" if temp_ok else "warm"
        clarity = "bright" if (not dirty and not expired and lot.conditioned) else "hazy"
        head = "good" if (gas_ok and line.pressure_psi >= 10.0) else "thin"
        fobbing = "clean" if (gas_ok and temp_ok and not dirty and not expired) else "fobbing"

        hints = []
        if dirty:
            hints.append("dirty line")
        if not gas_ok:
            hints.append("wrong gas mix")
        if not temp_ok:
            hints.append("warm keg")
        if expired:
            hints.append("expired stock")
        quality_hint = "ok" if not hints else "; ".join(hints)

        return {
            "tap_line_id": line.tap_line_id,
            "temperature": temperature,
            "clarity": clarity,
            "head": head,
            "fobbing": fobbing,
            "quality_hint": quality_hint,
        }

    def _fifo_warning(self, loc: StorageLocation, lot: StockLot) -> Optional[str]:
        if lot.lot_id not in loc.lot_order:
            return None
        idx = loc.lot_order.index(lot.lot_id)
        for other_id in loc.lot_order[idx + 1:]:
            other = self.config.stock_lots.get(other_id)
            if other is not None and other.best_before < lot.best_before:
                return "Old stock behind new stock"
        return None

    def _compute_quality_score(self) -> int:
        pub = self.config.pub
        score = 100.0 - pub.quality_penalty - int(pub.waste_ullage * 1.5)
        return max(0, min(100, int(round(score))))

    def _raw_edi(self, note: DeliveryNote) -> str:
        parts = [
            "ISA*00* *00* *ZZ*SENDERID *ZZ*RECEIVERID *240101*1200*U*00401*000000001*0*T*:~",
            "GS*SH*SENDERID*RECEIVERID*20240101*1200*1*X*004010~",
            "ST*856*0001~",
            f"BSN*00*{note.asn_id}*20240101*1200*0001~",
            "HL*1**S~",
            "TD5**2*UPSN*U*UPS~",
            f"REF*BM*{note.bol_number}~",
            "DTM*011*20240101~",
            "HL*2*1*O~",
            f"PRF*{self.config.purchase_order.po_number}~",
        ]
        hl = 2
        packs = note.sopi_hierarchy.get(note.asn_id, {})
        for pack, line_ids in packs.items():
            hl += 1
            parts.append(f"HL*{hl}*2*P~")
            sscc = ""
            for lid in line_ids:
                line = next((l for l in note.lines if l.line_id == lid), None)
                if line is not None:
                    sscc = line.pack_sscc
                    break
            parts.append(f"MAN*GM*{sscc}~")
            for lid in line_ids:
                line = next((l for l in note.lines if l.line_id == lid), None)
                if line is None:
                    continue
                hl += 1
                parts.append(f"HL*{hl}*3*I~")
                parts.append(f"LIN*{hl}*UP*{line.upc}~")
                parts.append(f"SN1*1*{line.qty_shipped}*EA~")
        parts.append(f"CTT*{hl}~")
        parts.append("SE*16*0001~GE*1*1~IEA*1*000000001~")
        return "".join(parts)

    # ------------------------------------------------------------------
    # Delivery intake tools
    # ------------------------------------------------------------------

    @tool
    def get_delivery_manifest(self) -> dict:
        """Return the current ASN header and every delivery line.

        Read-only; reveals the SOPI hierarchy and raw EDI-856 payload. Hidden
        quantities (qty_received) are not shown until inspected.

        Returns:
            Dictionary with the ASN header, delivery lines and raw EDI payload.
        """
        note = self.config.delivery_note
        supplier = self.config.suppliers[note.supplier_id]
        lines = []
        for line in note.lines:
            product = self.config.products[line.product_id]
            lines.append({
                "line_id": line.line_id,
                "product_id": line.product_id,
                "product_name": product.name,
                "upc": line.upc,
                "qty_shipped": line.qty_shipped,
                "pack_sscc": line.pack_sscc,
                "best_before": line.best_before,
                "status": line.status,
                "checked": line.checked,
            })
        remaining_wait = max(0, 600 - self.config.pub.clock_minute)
        result = {
            "asn_id": note.asn_id,
            "supplier_id": note.supplier_id,
            "supplier_name": supplier.name,
            "bol_number": note.bol_number,
            "carrier": note.carrier,
            "eta": note.eta,
            "driver_wait_minutes": remaining_wait,
            "status": note.status,
            "sopi_hierarchy": note.sopi_hierarchy,
            "lines": lines,
            "raw_edi_856": self._raw_edi(note),
        }
        self._tick(5)
        return result

    @tool
    def inspect_delivery_line(self, line_id: str) -> dict:
        """Physically check one delivery line.

        Reveals the hidden qty_received, arrival_temp_c, condition flags and
        whether best-before meets the cask 14-day / lager-keg 21-day floor.

        Args:
            line_id: Delivery line to inspect, e.g. LN-001.

        Returns:
            Dictionary with the inspection results, or an error dict.
        """
        note = self.config.delivery_note
        if note.status == "expected":
            return {"error": "Delivery has not arrived."}
        line = next((l for l in note.lines if l.line_id == line_id), None)
        if line is None:
            return {"error": "Unknown delivery line."}
        product = self.config.products[line.product_id]
        line.checked = True
        line.status = "inspected"
        if note.status == "arrived":
            note.status = "in_check"
        bb_date = date.fromisoformat(line.best_before)
        days_left = (bb_date - TODAY_DATE).days
        floor = 14 if product.unit_type == "firkin" else 21
        best_before_ok = days_left >= floor
        result = {
            "line_id": line.line_id,
            "product_id": line.product_id,
            "product_name": product.name,
            "qty_shipped": line.qty_shipped,
            "qty_received": line.qty_received,
            "arrival_temp_c": line.arrival_temp_c,
            "condition": line.condition.model_dump(),
            "best_before": line.best_before,
            "best_before_ok": best_before_ok,
            "status": line.status,
            "checked": line.checked,
        }
        self._tick(5)
        return result

    @tool
    def accept_line(self, line_id: str, qty: int) -> dict:
        """Accept all or part of an inspected line's received quantity.

        Args:
            line_id: Delivery line to accept.
            qty: Quantity to accept, between 1 and qty_received.

        Returns:
            Dictionary with the accepted line status and invoice total, or an error dict.
        """
        note = self.config.delivery_note
        if note.status in ("signed", "auto_closed"):
            return {"error": "Delivery has been finalized."}
        line = next((l for l in note.lines if l.line_id == line_id), None)
        if line is None:
            return {"error": "Unknown delivery line."}
        if not line.checked:
            return {"error": "Inspect the line before accepting."}
        if qty > line.qty_received:
            return {"error": "Cannot accept more than received."}
        if qty <= 0:
            return {"error": "Quantity must be positive."}
        product = self.config.products[line.product_id]
        line.accepted_qty = qty
        line.status = "accepted" if qty == line.qty_received else "short"
        self.config.pub.delivery_invoice_total = round(
            self.config.pub.delivery_invoice_total + qty * product.unit_cost, 2)
        if note.status == "arrived":
            note.status = "in_check"
        result = {
            "line_id": line.line_id,
            "status": line.status,
            "qty_accepted": qty,
            "delivery_invoice_total": self.config.pub.delivery_invoice_total,
        }
        self._tick(5)
        return result

    @tool
    def reject_line(self, line_id: str, reason: str) -> dict:
        """Reject an inspected line for damaged, short, expired, wrong_product or warm.

        Args:
            line_id: Delivery line to reject.
            reason: One of damaged | short | expired | wrong_product | warm.

        Returns:
            Dictionary with the rejected line and credit policy, or an error dict.
        """
        valid = {"damaged", "short", "expired", "wrong_product", "warm"}
        note = self.config.delivery_note
        if note.status in ("signed", "auto_closed"):
            return {"error": "Delivery has been finalized."}
        line = next((l for l in note.lines if l.line_id == line_id), None)
        if line is None:
            return {"error": "Unknown delivery line."}
        if not line.checked:
            return {"error": "Inspect the line before rejecting."}
        if reason not in valid:
            return {"error": "Invalid reject reason."}
        line.status = "rejected"
        line.reject_reason = reason
        line.accepted_qty = 0
        if note.status == "arrived":
            note.status = "in_check"
        result = {
            "line_id": line.line_id,
            "status": "rejected",
            "reason": reason,
            "credit": self.config.suppliers[note.supplier_id].credit_policy,
            "delivery_invoice_total": self.config.pub.delivery_invoice_total,
        }
        self._tick(5)
        return result

    @tool
    def sign_delivery_note(self) -> dict:
        """Finalize intake before the driver leaves (before 10:00).

        Creates dock StockLots for accepted quantities, deducts the invoice from
        cash and closes the ASN as signed.

        Returns:
            Dictionary with the signed status and created lot count, or an error dict.
        """
        note = self.config.delivery_note
        if note.status == "auto_closed":
            return {"error": "Delivery was auto-finalized when the driver left."}
        if self.config.pub.clock_minute >= 600:
            return {"error": "Delivery was auto-finalized when the driver left."}
        created = self._finalize_delivery(auto=False)
        result = {
            "status": "signed",
            "lots_created": created,
            "delivery_invoice_total": round(self.config.pub.delivery_invoice_total, 2),
            "cash": round(self.config.pub.cash, 2),
            "po_status": "received",
        }
        self._tick(5)
        return result

    # ------------------------------------------------------------------
    # Stock shelving & keg chilling tools
    # ------------------------------------------------------------------

    @tool
    def get_stock_report(self) -> dict:
        """Inventory summary by location with FIFO warnings.

        Read-only; each lot's product, quantity, best-before, state and any
        'Old stock behind new stock' warning.

        Returns:
            Dictionary of locations with their lots.
        """
        result = {"locations": []}
        for loc in self.config.locations.values():
            lots = []
            for lot_id in loc.lot_order:
                lot = self.config.stock_lots.get(lot_id)
                if lot is None or lot.state in ("empty", "wasted"):
                    continue
                product = self.config.products[lot.product_id]
                lots.append({
                    "lot_id": lot.lot_id,
                    "product_id": lot.product_id,
                    "product_name": product.name,
                    "quantity": lot.quantity,
                    "best_before": lot.best_before,
                    "state": lot.state,
                    "fifo_warning": self._fifo_warning(loc, lot),
                })
            result["locations"].append({
                "location_id": loc.location_id,
                "name": loc.name,
                "lots": lots,
            })
        self._tick(5)
        return result

    @tool
    def get_cellar_status(self) -> dict:
        """Status of every storage location.

        Read-only; target/current temperature, load/capacity, door state and a
        qualitative temperature band.

        Returns:
            Dictionary of locations with temperature and occupancy.
        """
        result = {"locations": []}
        for loc in self.config.locations.values():
            entry = {
                "location_id": loc.location_id,
                "name": loc.name,
                "current_temp_c": loc.current_temp_c,
                "band": self._band(loc),
                "load": loc.load,
                "capacity": loc.capacity,
                "door_open": loc.door_open,
            }
            if loc.location_id in ("cellar", "chiller"):
                entry["target_temp_c"] = loc.target_temp_c
                entry["sensor_id"] = loc.sensor_id
            if loc.location_id == "cellar":
                entry["cooler_target_c"] = loc.cooler_target_c
            result["locations"].append(entry)
        self._tick(5)
        return result

    @tool
    def read_sensor(self, sensor_id: int) -> dict:
        """Read Monnit-style temperature telemetry for a sensor.

        Args:
            sensor_id: Monnit SensorID, e.g. 861001.

        Returns:
            SensorDataMessages envelope with the current reading, or an error dict.
        """
        sensor = self.config.sensors.get(sensor_id)
        if sensor is None:
            return {"error": "Unknown sensor."}
        result = {"Method": "SensorDataMessages", "Result": [sensor.last_reading.model_dump()]}
        self._tick(5)
        return result

    @tool
    def set_cellar_cooler(self, target_temp_c: float) -> dict:
        """Set the cellar cooler target temperature (4-20 deg C).

        Args:
            target_temp_c: Desired cellar cooler target in deg C.

        Returns:
            Dictionary with the cooler target and temperature band, or an error dict.
        """
        if not (4.0 <= target_temp_c <= 20.0):
            return {"error": "Cooler target out of range (4-20 deg C)."}
        cellar = self.config.locations["cellar"]
        cellar.cooler_target_c = target_temp_c
        result = {
            "location_id": "cellar",
            "cooler_target_c": target_temp_c,
            "band": self._band(cellar),
        }
        self._tick(5)
        return result

    @tool
    def put_away(self, lot_id: str, location_id: str) -> dict:
        """Move an accepted StockLot from the dock to a storage location.

        Args:
            lot_id: Accepted StockLot to move, e.g. lot_001.
            location_id: Destination location: cellar | chiller | back_bar_shelf | store_shelf.

        Returns:
            Dictionary with the stored lot and location load, or an error dict.
        """
        lot = self.config.stock_lots.get(lot_id)
        if lot is None:
            return {"error": "Unknown lot."}
        if lot.state == "wasted":
            return {"error": "Lot has been written off."}
        if lot.location_id != "dock" or lot.state != "in_transit":
            return {"error": "Lot is not on the dock."}
        loc = self.config.locations.get(location_id)
        if loc is None or loc.capacity is None:
            return {"error": "Unknown storage location."}
        product = self.config.products[lot.product_id]
        allowed = self._allowed_locations(product)
        if location_id not in allowed:
            return {"error": f"{product.name} must be stored in {product.storage_location}."}
        if loc.load >= loc.capacity:
            return {"error": "Location is full."}

        dock = self.config.locations["dock"]
        if lot.lot_id in dock.lot_order:
            dock.lot_order.remove(lot.lot_id)
        loc.lot_order.append(lot.lot_id)
        lot.location_id = location_id
        lot.state = "stored"
        lot.minutes_in_location = 0
        loc.load += 1
        self._apply_warm_load(loc, lot)

        result = {
            "lot_id": lot.lot_id,
            "product_id": lot.product_id,
            "location_id": location_id,
            "state": "stored",
            "load": loc.load,
            "capacity": loc.capacity,
        }
        self._tick(5)
        return result

    def _apply_warm_load(self, loc: StorageLocation, lot: StockLot) -> None:
        if loc.location_id != "cellar":
            return
        product = self.config.products.get(lot.product_id)
        if product is None or product.storage_location != "cellar":
            return
        if lot.temp_c <= loc.target_temp_c + 1.0:
            return
        if self.config.pub.clock_minute - loc.warm_load_window_minute > 15:
            loc.recent_warm_loads = 0
        loc.recent_warm_loads += 1
        loc.warm_load_window_minute = self.config.pub.clock_minute
        rise = 0.25
        if loc.recent_warm_loads > 3:
            rise += 0.4
        loc.current_temp_c = round(loc.current_temp_c + rise, 2)

    @tool
    def connect_keg(self, tap_line_id: str, lot_id: str) -> dict:
        """Connect a conditioned keg/cask lot to a tap line.

        Args:
            tap_line_id: Tap line to connect, e.g. TAP-1.
            lot_id: Conditioned StockLot to connect, e.g. lot_001.

        Returns:
            Dictionary with the connected tap line, or an error dict.
        """
        line = self.config.tap_lines.get(tap_line_id)
        lot = self.config.stock_lots.get(lot_id)
        if line is None or lot is None:
            return {"error": "Unknown tap line or lot."}
        if lot.state == "on_tap":
            return {"error": "Lot is already on a tap line."}
        product = self.config.products[lot.product_id]
        if not lot.conditioned:
            return {"error": "Keg is still too warm - give it time to settle."}
        if line.days_since_cleaned > self._line_window(line):
            return {"error": "Line has not been cleaned - clean lines first."}
        if line.gas_mix != product.gas_mix:
            return {"error": "Gas mix mismatch - set the correct gas first."}
        if lot.best_before < TODAY:
            return {"error": "Lot is past best-before."}
        line.product_id = lot.product_id
        line.lot_id = lot.lot_id
        line.status = "ready"
        lot.state = "on_tap"
        result = {
            "tap_line_id": tap_line_id,
            "product_id": lot.product_id,
            "lot_id": lot.lot_id,
            "status": "ready",
            "gas_mix": line.gas_mix,
            "pressure_psi": line.pressure_psi,
        }
        self._tick(5)
        return result

    @tool
    def clean_tap_lines(self, line_ids: List[str]) -> dict:
        """Clean the listed tap lines with line cleaner.

        Resets days_since_cleaned to 0, advances the clock 15 sim-minutes, and
        flushes a small amount of beer from connected lines.

        Args:
            line_ids: Tap line IDs to clean, e.g. ["TAP-1", "TAP-2"].

        Returns:
            Dictionary with the cleaned lines and flushed waste.
        """
        cleaned = []
        flush_waste = 0.0
        for lid in line_ids:
            line = self.config.tap_lines.get(lid)
            if line is None:
                continue
            line.days_since_cleaned = 0.0
            cleaned.append(lid)
            if line.lot_id is not None:
                flush_waste += 0.25
        if flush_waste:
            self.config.pub.waste_ullage = round(self.config.pub.waste_ullage + flush_waste, 2)
        self._tick(15)
        return {"cleaned_lines": cleaned, "days_since_cleaned": 0, "waste_ullage_l": round(flush_waste, 2)}

    @tool
    def set_gas_pressure(self, tap_line_id: str, gas_mix: str, pressure_psi: float) -> dict:
        """Set a tap line's gas supply (co2 or n2_co2) and pressure.

        Args:
            tap_line_id: Tap line to configure.
            gas_mix: co2 or n2_co2.
            pressure_psi: Gas pressure in psi.

        Returns:
            Dictionary with the line's gas settings, or an error dict.
        """
        line = self.config.tap_lines.get(tap_line_id)
        if line is None:
            return {"error": "Unknown tap line."}
        if gas_mix not in ("co2", "n2_co2"):
            return {"error": "Invalid gas mix."}
        line.gas_mix = gas_mix
        line.pressure_psi = pressure_psi
        result = {"tap_line_id": tap_line_id, "gas_mix": gas_mix, "pressure_psi": pressure_psi}
        self._tick(5)
        return result

    @tool
    def pour_test(self, tap_line_id: str) -> dict:
        """Pour a test pint and report qualitative quality bands.

        Args:
            tap_line_id: Tap line to test.

        Returns:
            Dictionary with temperature, clarity, head, fobbing and a quality hint,
            or an error dict.
        """
        line = self.config.tap_lines.get(tap_line_id)
        if line is None:
            return {"error": "Unknown tap line."}
        if line.lot_id is None:
            return {"error": "Line has no keg."}
        report = self._pour_report(line)
        if report["fobbing"] == "fobbing":
            self.config.pub.waste_ullage = round(self.config.pub.waste_ullage + 0.5, 2)
            self.config.pub.quality_penalty += 8
        if report["clarity"] == "hazy":
            self.config.pub.quality_penalty += 5
        if report["temperature"] == "warm":
            self.config.pub.quality_penalty += 4
        if report["head"] == "thin":
            self.config.pub.quality_penalty += 3
        self._tick(5)
        return report

    # ------------------------------------------------------------------
    # Venue AV/streaming tools
    # ------------------------------------------------------------------

    @tool
    def get_av_status(self) -> dict:
        """Full AV table: devices, sources, zones and broadcasts.

        Read-only; reveals hidden facts such as zones without speakers and
        current bandwidth usage.

        Returns:
            Dictionary with devices, sources, zones and broadcasts.
        """
        self._refresh_sources_devices()
        self._recompute_zone_demand()
        devices = []
        for device in self.config.av_devices.values():
            devices.append({
                "device_id": device.device_id,
                "zone_id": device.zone_id,
                "current_source": device.current_source,
                "input": device.input,
                "state": device.state,
                "has_speakers": device.has_speakers,
                "aspect_ok": device.aspect_ok,
            })
        sources = []
        for source in self.config.signal_sources.values():
            sources.append({
                "source_id": source.source_id,
                "source_type": source.source_type,
                "state": source.state,
                "licensed": source.licensed,
                "bandwidth_mbps": source.bandwidth_mbps,
                "channel_id": source.channel_id,
            })
        zones = []
        for zone in self.config.zones.values():
            zones.append({
                "zone_id": zone.zone_id,
                "speakers": zone.speakers,
                "gain_db": zone.gain_db,
                "mute": zone.mute,
                "demand_multiplier": zone.demand_multiplier,
            })
        broadcasts = []
        for brd in self.config.broadcasts.values():
            broadcasts.append({
                "broadcast_id": brd.broadcast_id,
                "fixture": brd.fixture,
                "provider": brd.provider,
                "kickoff": brd.kickoff,
                "blackout_applies": brd.blackout_applies,
                "channel_state": brd.channel_state,
            })
        result = {"devices": devices, "sources": sources, "zones": zones, "broadcasts": broadcasts}
        self._tick(5)
        return result

    def _recompute_zone_demand(self) -> None:
        screen_zones = set()
        audio_zones = set()
        for device in self.config.av_devices.values():
            if device.state != "playing" or device.current_source is None:
                continue
            src = self.config.signal_sources.get(device.current_source)
            if src is None or not src.channel_id or src.channel_id not in self.config.broadcasts:
                continue
            zone = self.config.zones.get(device.zone_id)
            if zone is None:
                continue
            screen_zones.add(device.zone_id)
            if zone.speakers and not zone.mute and device.has_speakers:
                audio_zones.add(device.zone_id)
        for zone in self.config.zones.values():
            zs = 1.0
            if zone.zone_id in screen_zones:
                zs += 1.0
            if zone.zone_id in audio_zones:
                zs += 0.15
            zone.demand_multiplier = round(zs, 2)

    @tool
    def route_signal(self, device_id: str, source_id: str) -> dict:
        """Route a SignalSource to an AvDevice input.

        Args:
            device_id: Screen to route to, e.g. main_bar_screen.
            source_id: SignalSource to route, e.g. sky_sat_box.

        Returns:
            Dictionary with the routed device state, or an error dict.
        """
        device = self.config.av_devices.get(device_id)
        source = self.config.signal_sources.get(source_id)
        if device is None or source is None:
            return {"error": "Unknown device or source."}
        if source.state == "off" and source.source_type != "signage":
            return {"error": "Source is off."}
        if source.channel_id and source.channel_id in self.config.broadcasts:
            brd = self.config.broadcasts[source.channel_id]
            if brd.blackout_applies:
                self._record_incident(
                    "BLACKOUT_VIOLATION",
                    f"Attempted to route blacked-out fixture {brd.broadcast_id} ({brd.fixture}).",
                    10,
                )
                return {"error": "Blackout violation: no live football may be shown between 14:45 and 17:15 on Saturdays."}
        if source.channel_id and source.licensed is False:
            self._record_incident(
                "UNLICENSED_SCREENING",
                f"Routed match from unlicensed source {source.source_id}.",
                10,
            )
        if source.source_type == "signage":
            source.state = "syncing"
            source.bandwidth_mbps = 18.0
        device.current_source = source_id
        if source.state in ("ready", "streaming", "syncing"):
            device.state = "playing"
        else:
            device.state = "no_signal"
        result = {
            "device_id": device_id,
            "source_id": source_id,
            "current_source": source_id,
            "state": device.state,
        }
        self._tick(5)
        return result

    @tool
    def set_audio(self, zone_id: str, gain_db: float, mute: bool) -> dict:
        """Set a VenueZone's gain and mute via the Q-SYS mixer model.

        Args:
            zone_id: Zone to configure: bar | lounge | beer_garden.
            gain_db: Output gain in dB.
            mute: Whether to mute the zone.

        Returns:
            QRC Component.Set-shaped response, or an error dict.
        """
        zone = self.config.zones.get(zone_id)
        if zone is None:
            return {"error": "Unknown zone."}
        zone.gain_db = gain_db
        zone.mute = mute
        qrc_id = self.config.qrc_id
        self.config.qrc_id += 1
        value = int(gain_db) if float(gain_db).is_integer() else gain_db
        result = {
            "jsonrpc": "2.0",
            "result": [{
                "Component": "Gain",
                "Name": "gain",
                "String": f"{gain_db:.1f}dB",
                "Value": value,
                "Position": 0.75,
            }],
            "id": qrc_id,
        }
        self._tick(5)
        return result

    @tool
    def test_signal(self, device_id: str) -> dict:
        """Verify a routed source produces picture on a screen.

        Args:
            device_id: Screen to test, e.g. main_bar_screen.

        Returns:
            Dictionary with the test result and aspect status.
        """
        device = self.config.av_devices.get(device_id)
        if device is None:
            return {"error": "Unknown device."}
        device.state = "test_pattern"
        result = "no_signal"
        if device.current_source is not None:
            src = self.config.signal_sources.get(device.current_source)
            if src is not None and src.state in ("ready", "streaming", "syncing"):
                result = "playing"
                device.state = "playing"
            else:
                device.state = "no_signal"
        else:
            device.state = "no_signal"
        entry = {"device_id": device_id, "result": result, "aspect_ok": device.aspect_ok}
        if device.device_id == "main_bar_screen" and result == "playing":
            entry["note"] = "Overscan offset: match source resolution to clear."
        else:
            entry["note"] = None
        self._tick(5)
        return entry

    @tool
    def activate_channel(self, broadcast_id: str) -> dict:
        """Authorize a broadcast for display.

        For a streaming source returns an AWS IVS CreateChannel-shaped object;
        for satellite verifies the commercial licence. Blacked-out broadcasts are
        refused and log a compliance incident.

        Args:
            broadcast_id: Broadcast to activate, e.g. BRD-001.

        Returns:
            Dictionary with the channel/stream-key or verification, or an error dict.
        """
        brd = self.config.broadcasts.get(broadcast_id)
        if brd is None:
            return {"error": "Unknown broadcast."}
        if brd.blackout_applies:
            self._record_incident(
                "BLACKOUT_VIOLATION",
                f"Attempted to activate blacked-out fixture {brd.broadcast_id} ({brd.fixture}).",
                10,
            )
            return {"error": "Blackout: this broadcast cannot be activated."}
        if brd.provider == "Sky Sports":
            source = self.config.signal_sources["sky_sat_box"]
            if source.licensed is False:
                return {"error": "Unlicensed source."}
            source.channel_id = broadcast_id
            source.state = "ready"
            source.state_since_minute = self.config.pub.clock_minute
            result = {
                "source_id": "sky_sat_box",
                "channel_id": broadcast_id,
                "fixture": brd.fixture,
                "licensed": True,
                "state": "ready",
            }
        else:
            source = self.config.signal_sources["stream_box"]
            if source.licensed is False:
                return {"error": "Unlicensed source."}
            source.channel_id = broadcast_id
            source.state = "booting"
            source.state_since_minute = self.config.pub.clock_minute
            token = broadcast_id.lower().replace("-", "")
            source.stream_key = f"sk_us-west-2_{token}abcd1234efgh5678ijkl"
            source.playback_url = (
                f"https://b37c565f6d79.us-west-2.playback.live-video.net/api/video/v1/"
                f"aws.ivs.us-west-2.123456789.channel.{token}oU4OKS4LA1Dz.m3u8"
            )
            result = {
                "channel": {
                    "name": "kickoff-stream",
                    "authorized": True,
                    "latencyMode": "LOW",
                    "ingestEndpoint": "jds34ksdg3las.global-contribute.live-video.net",
                    "playbackUrl": source.playback_url,
                    "arn": f"arn:aws:ivs:us-west-2:123456789:channel/{token}-fbc789c1-2c56-4ce6-a30a-d99275dc4481",
                },
                "streamKey": {
                    "arn": f"arn:aws:ivs:us-west-2:123456789:stream-key/{token}-62f15f1b-fe31-4127-b252-0666ac7f55a7",
                    "channelArn": f"arn:aws:ivs:us-west-2:123456789:channel/{token}-fbc789c1-2c56-4ce6-a30a-d99275dc4481",
                    "value": source.stream_key,
                    "tags": {},
                },
            }
        self._tick(5)
        return result

    @tool
    def check_broadcast(self, broadcast_id: str) -> dict:
        """Check a broadcast's kickoff and FA 3 pm blackout status.

        Args:
            broadcast_id: Broadcast to check, e.g. BRD-003.

        Returns:
            Dictionary with the broadcast's blackout status and notice.
        """
        brd = self.config.broadcasts.get(broadcast_id)
        if brd is None:
            return {"error": "Unknown broadcast."}
        result = {
            "broadcast_id": brd.broadcast_id,
            "kickoff": brd.kickoff,
            "provider": brd.provider,
            "blackout_applies": brd.blackout_applies,
            "channel_state": brd.channel_state,
        }
        if brd.blackout_applies:
            result["notice"] = (
                "No live football may be shown between 14:45 and 17:15 on Saturdays in the UK; "
                "it is illegal for pubs to stream 3 pm games."
            )
        self._tick(5)
        return result

    # ------------------------------------------------------------------
    # Time & service tools
    # ------------------------------------------------------------------

    @tool
    def advance_time(self, minutes: int) -> dict:
        """Advance the clock by 5-30 sim-minutes.

        Applies continuous dynamics: stock temperatures, cellar drift, line
        fouling, stream buffering, sensor telemetry and service simulation.

        Args:
            minutes: Minutes to advance, 5-30.

        Returns:
            Dictionary with the new clock time, phase and event narrative.
        """
        m = max(5, min(30, minutes))
        events = self._tick(m)
        return {
            "clock_minute": self.config.pub.clock_minute,
            "time": self._fmt(self.config.pub.clock_minute),
            "phase": self.config.pub.phase,
            "events": events,
        }

    @tool
    def start_service(self) -> dict:
        """Open the doors and begin demand simulation.

        Returns:
            Dictionary confirming the service phase, or an error dict.
        """
        if self.config.pub.clock_minute < 960:
            return {"error": "Doors open at 16:00."}
        self.config.pub.phase = "service"
        result = {"phase": "service", "message": "Doors open. Demand simulation running."}
        self._tick(5)
        return result

    @tool
    def run_match(self) -> dict:
        """Simulate service through full-time and close the day.

        Returns the MatchDayReport with profit, quality, compliance and kickoff
        readiness metrics.

        Returns:
            Dictionary with the full match-day report.
        """
        now = self.config.pub.clock_minute
        if now < 1200:
            self._tick(1200 - now)
        self.config.pub.phase = "closed"
        quality = self._compute_quality_score()
        self.config.pub.quality_score = quality
        pub = self.config.pub
        profit = round(pub.revenue_today - pub.delivery_invoice_total - self.config.overhead, 2)
        incidents = [i.model_dump() for i in pub.compliance_incidents]
        taps = self.config.taps_at_kickoff
        screens = self.config.screens_at_kickoff
        targets = {"profit_min": 800, "quality_min": 75, "incidents_max": 0, "taps_min": 4, "screens_min": 3}
        win = bool(profit >= 800 and quality >= 75 and len(incidents) == 0
                   and taps >= 4 and screens >= 3)
        return {
            "phase": "closed",
            "revenue_today": round(pub.revenue_today, 2),
            "delivery_invoice_total": round(pub.delivery_invoice_total, 2),
            "overhead": self.config.overhead,
            "match_day_profit": profit,
            "reputation": self._reputation_band(),
            "quality_score": quality,
            "compliance_incidents": incidents,
            "waste_ullage_l": round(pub.waste_ullage, 2),
            "taps_pouring_at_kickoff": taps,
            "screens_live_at_kickoff": screens,
            "win": win,
            "targets": targets,
        }

    @tool
    def record_note(self, text: str) -> dict:
        """Append free text to the pub's notes.

        Args:
            text: Free-text note to append.

        Returns:
            Dictionary with the notes list and count.
        """
        self.config.pub.notes.append(text)
        result = {"notes": list(self.config.pub.notes), "count": len(self.config.pub.notes)}
        self._tick(5)
        return result


TOOL_CLASS = TheKickingKeg
