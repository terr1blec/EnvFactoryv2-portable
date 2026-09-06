import re
from datetime import date, datetime, timedelta
from typing import Dict, List, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool


# ---------------------------------------------------------------------------
# Database schema
# ---------------------------------------------------------------------------

class PriceSource(BaseModel):
    """A distributor price citation for a communicator product."""
    distributor: str = Field(..., description="Distributor name")
    sku: Optional[str] = Field(default=None, description="Distributor SKU when known")
    unit_price: Optional[float] = Field(default=None, ge=0, description="Unit price in USD; null when unavailable")
    note: Optional[str] = Field(default=None, description="Availability or pricing note")


class CountySite(BaseModel):
    """A county location involved in the retrofit workflow."""
    site_id: str = Field(..., description="Unique site key, e.g. site_tcad")
    name: str = Field(..., description="Site display name")
    street: str = Field(..., description="Street address")
    city_state_zip: str = Field(..., description="City, state ZIP")
    site_type: str = Field(..., description="office or workshop")
    legacy_panel: Optional[str] = Field(default=None, description="FK to FireLitePanel on workshop sites")
    ahj: str = Field(default="Travis County Fire Marshal's Office", description="Authority having jurisdiction")


class CommunicatorProduct(BaseModel):
    """A UL 864-listed cellular fire alarm communicator candidate."""
    product_id: str = Field(..., description="Unique product key")
    manufacturer: str = Field(..., description="Manufacturer name")
    model: str = Field(..., description="Model name")
    mfr_part_no: str = Field(..., description="Manufacturer part number")
    upc: Optional[str] = Field(default=None, description="UPC code when known")
    network: str = Field(..., description="Cellular network description")
    ul_listing: str = Field(..., description="UL 864 listing statement")
    nfpa_compliance: str = Field(..., description="NFPA 72 compliance statement")
    path_modes: List[str] = Field(default=[], description="Supported path modes")
    supervision_intervals: List[str] = Field(default=[], description="Supervision plan intervals")
    formats: List[str] = Field(default=[], description="Alarm reporting formats")
    encryption: Optional[str] = Field(default=None, description="Encryption note")
    power: str = Field(..., description="Power requirements")
    enclosure: str = Field(..., description="Enclosure description")
    lte_m_coverage_notes: str = Field(..., description="LTE-M coverage guidance")
    status: str = Field(default="active", description="active or unavailable")
    price_sources: List[PriceSource] = Field(default=[], description="Distributor price citations")
    radio: Optional[str] = Field(default=None, description="Radio/antenna description")
    certifications: List[str] = Field(default=[], description="FCC and other certification marks")
    led_diagnostics: Optional[str] = Field(default=None, description="LED diagnostics notes")


class VendorQuote(BaseModel):
    """A per-unit distributor quote for one product."""
    quote_id: str = Field(..., description="Unique quote key, e.g. QT-FAC-48291")
    distributor_id: str = Field(..., description="FK to Distributor")
    product_id: str = Field(..., description="FK to CommunicatorProduct")
    unit_price: Optional[float] = Field(default=None, ge=0, description="Quote unit price; null while pending/unavailable")
    quantity: int = Field(default=1, ge=1, description="Sample quantity")
    valid_until: str = Field(..., description="Quote validity date (YYYY-MM-DD)")
    status: str = Field(default="pending", description="pending, accepted, declined, or expired")
    notes: Optional[str] = Field(default=None, description="Distributor notes")


class Distributor(BaseModel):
    """A seeded distributor who carries the candidate communicators."""
    distributor_id: str = Field(..., description="Unique distributor key")
    name: str = Field(..., description="Distributor display name")
    phone: Optional[str] = Field(default=None, description="Contact phone")
    payment_methods: List[str] = Field(default=[], description="Accepted payment methods")
    processing_days: str = Field(..., description="Processing time description")


class POLineItem(BaseModel):
    """A snapshot line on a purchase order or distributor order."""
    product_id: str = Field(..., description="FK to CommunicatorProduct")
    mfr_part_no: str = Field(..., description="Manufacturer part number")
    qty: int = Field(..., ge=1, description="Quantity")
    unit_price: float = Field(..., ge=0, description="Unit price")
    line_total: float = Field(..., ge=0, description="qty x unit_price")


class PurchaseOrder(BaseModel):
    """A county purchase order created from an accepted quote."""
    po_id: str = Field(..., description="Unique PO key, e.g. PO-TC-2026-0142")
    quote_id: str = Field(..., description="FK to accepted VendorQuote")
    distributor_id: str = Field(..., description="FK to Distributor")
    line_items: List[POLineItem] = Field(default=[], description="Snapshot lines")
    total: float = Field(..., ge=0, description="Sum of line totals")
    bill_to: str = Field(default="Travis County Facilities Management, 1010 Lavaca St Ste 400, Austin TX 78701", description="County billing address")
    ship_to: str = Field(default="Travis County Fire Alarm Workshop, Austin TX 78701", description="Sample destination")
    status: str = Field(default="draft", description="draft, issued, or cancelled")
    issued_at: Optional[str] = Field(default=None, description="Datetime when issued; null until issued")


class ShipmentEvent(BaseModel):
    """A timestamped tracking event on a distributor order."""
    status: str = Field(..., description="processing, shipped, out_for_delivery, or delivered")
    at: str = Field(..., description="Event datetime")
    location: Optional[str] = Field(default=None, description="Location when known")
    note: Optional[str] = Field(default=None, description="Free-text note")


class DistributorOrder(BaseModel):
    """The order placed against a PO; carries shipment tracking."""
    order_id: str = Field(..., description="Unique order key, e.g. ORD-FAC-910234")
    po_id: str = Field(..., description="FK to backing PurchaseOrder")
    distributor_id: str = Field(..., description="FK to Distributor")
    items: List[POLineItem] = Field(default=[], description="Snapshot of PO line items")
    status: str = Field(default="processing", description="processing, shipped, out_for_delivery, delivered, or cancelled")
    carrier: Optional[str] = Field(default=None, description="Carrier, e.g. UPS; null until shipped")
    tracking_number: Optional[str] = Field(default=None, description="UPS tracking number; null until shipped")
    shipment_events: List[ShipmentEvent] = Field(default=[], description="Tracking timeline")
    delivered_at: Optional[str] = Field(default=None, description="Datetime of delivery; null until delivered")
    placed_at: str = Field(..., description="Datetime the order was placed")
    serial_number: Optional[str] = Field(default=None, description="Digital serial of the unit on this order")


class TelguardDealerAccount(BaseModel):
    """The county dealer account at the Telguard 24/7 dealer portal."""
    dealer_number: str = Field(..., description="Unique dealer number, e.g. TC987654")
    company: str = Field(default="Travis County Facilities Management", description="Dealer company name")
    contact_name: str = Field(..., description="Technician/account contact")
    installer_number: str = Field(..., description="Personal installer number (up to 8 digits)")
    status: str = Field(default="pending_credit", description="pending_credit or active")
    created_at: str = Field(..., description="Datetime the account request was submitted")


class CommunicatorRegistration(BaseModel):
    """The TCC registration record created in the dealer portal."""
    registration_id: str = Field(..., description="Unique registration key")
    serial_number: str = Field(..., description="Telguard digital serial number")
    account_id: str = Field(..., description="FK to MonitoringTestAccount")
    mode: str = Field(default="cellular_only", description="cellular_only, cellular_primary_telco_backup, or telco_primary_cellular_backup")
    line_security: bool = Field(default=True, description="Standard Line Security")
    link_supervision: bool = Field(default=True, description="Link Supervision")
    stc_strategy: str = Field(default="Fire trouble -> FACP Zone", description="Programmable supervisory trip output strategy")
    status: str = Field(default="draft", description="draft, registered, activated, or activation_failed")
    registered_at: Optional[str] = Field(default=None, description="Datetime of registration; null until registered")


class MonitoringTestAccount(BaseModel):
    """The central-station test account programmed into the DACT."""
    account_id: str = Field(..., description="Unique 4-digit Contact ID account code, e.g. 1042")
    account_name: str = Field(default="TCAD FIRE TEST", description="Subscriber name")
    receiver_1: str = Field(..., description="Primary receiver number (fictional 555 range)")
    receiver_2: str = Field(..., description="Secondary receiver number (fictional 555 range)")
    alarm_format: str = Field(default="Contact ID", description="Format from registration")
    supervision: str = Field(default="60_min", description="5_min, 60_min, 6_hour, or 24_hour")
    test_schedule: str = Field(default="Daily + 60-min", description="Automatic self-test schedule")
    status: str = Field(default="created", description="created, awaiting_device, registered, activated, or verified")


class FireLitePanel(BaseModel):
    """The retired bench Fire-Lite MS-10UD conventional FACP."""
    panel_id: str = Field(..., description="Unique panel key, e.g. fl-ms10ud-003")
    model: str = Field(default="Fire-Lite MS-10UD", description="Retired conventional FACP model")
    zones: int = Field(default=10, ge=0, description="Style B IDC zones")
    built_in_dact: bool = Field(default=True, description="Built-in Digital Alarm Communicator/Transmitter")
    telco_interface: str = Field(default="RJ31X, REN 0.0B, AC impedance 10 MOhm, FCC Part 68", description="Phone circuitry")
    supervision_threshold: str = Field(default="loss of phone line voltage for 2 minutes", description="Phone line supervision")
    lcd: str = Field(default="", description="80-char LCD text")
    powered: bool = Field(default=False, description="Panel powered on at bench-test start")


class WorkshopBenchTest(BaseModel):
    """The bench-test session state machine."""
    bench_test_id: str = Field(..., description="Unique bench test key, e.g. bt-2026-01")
    product_id: str = Field(..., description="FK to CommunicatorProduct under test")
    panel_id: str = Field(..., description="FK to FireLitePanel")
    order_id: str = Field(..., description="FK to delivered DistributorOrder whose unit is unboxed")
    step: str = Field(default="not_started", description="not_started, wired, powered, registered, activated, or verified")
    wiring_ok: bool = Field(default=False, description="DACT-to-black-RJ-45 wiring mechanically protected and <=20 ft")
    wiring_length_ft: int = Field(default=14, ge=0, le=100, description="Wiring run length in feet")
    rssi_dbm: Optional[float] = Field(default=None, description="Measured RSSI in dBm; null until measured")
    rssi_led_count: Optional[int] = Field(default=None, ge=0, le=5, description="RSSI mode LED count 1..5")
    activation_leds: Optional[str] = Field(default=None, description="LED state during activation")
    antenna_grounded: bool = Field(default=False, description="True if antenna earth-grounded while panel-powered")
    started_at: str = Field(..., description="Session start datetime")
    completed_at: Optional[str] = Field(default=None, description="Session completion datetime; null until complete")
    activated_at: Optional[str] = Field(default=None, description="Datetime of TCC activation; null until activated")


class BenchEvent(BaseModel):
    """An event triggered on the bench panel and its transmission."""
    event_id: str = Field(..., description="Unique event key, e.g. be-01")
    bench_test_id: str = Field(..., description="FK to owning WorkshopBenchTest")
    event_type: str = Field(..., description="alarm, trouble, supervisory, or test")
    zone: str = Field(..., description="Bench zone label")
    panel_lcd: str = Field(..., description="FACP LCD text at trigger")
    cid_code: int = Field(..., ge=0, description="Contact ID code")
    transmitted_at: Optional[str] = Field(default=None, description="Datetime of transmission; null until transmitted")
    portal_event_id: Optional[str] = Field(default=None, description="FK to MonitoringPortalEvent when verified")
    delivered_to_portal: bool = Field(default=False, description="True once verified in the monitoring portal")


class MonitoringPortalEvent(BaseModel):
    """A signal as it appears in the cloud monitoring portal."""
    portal_event_id: str = Field(..., description="Unique portal event key, e.g. EVT-001284")
    account_id: str = Field(..., description="FK to MonitoringTestAccount")
    received_at: str = Field(..., description="Datetime the central station received the signal")
    path: str = Field(default="cellular (Verizon LTE-M)", description="cellular, ip, or tcc_relay")
    cid_code: int = Field(..., ge=0, description="Contact ID code")
    cid_description: str = Field(..., description="Contact ID description")
    zone: Optional[str] = Field(default=None, description="Zone from the DACT when present")
    signal_strength_dbm: Optional[float] = Field(default=None, description="QOS-style signal strength in dBm")
    status: str = Field(default="received", description="received, acknowledged, or kiss_off")


class PilotPlan(BaseModel):
    """The county pilot approval document."""
    pilot_plan_id: str = Field(..., description="Unique plan key, e.g. pp-2026-tcad")
    site_id: str = Field(default="site_tcad", description="FK to CountySite")
    product_id: str = Field(..., description="FK to recommended CommunicatorProduct")
    scope: str = Field(..., description="Pilot scope statement")
    bench_test_id: Optional[str] = Field(default=None, description="FK to bench-test evidence source")
    evidence_attached: bool = Field(default=False, description="True once a passing bench report is attached")
    submitted_at: Optional[str] = Field(default=None, description="Datetime of submission; null until submitted")
    status: str = Field(default="draft", description="draft, submitted, in_review, needs_revision, approved, or rejected")
    install_schedule_id: Optional[str] = Field(default=None, description="FK to InstallSchedule when scheduled")


class ApprovalDecision(BaseModel):
    """A reviewer decision in the county approval chain."""
    decision_id: str = Field(..., description="Unique decision key")
    pilot_plan_id: str = Field(..., description="FK to target PilotPlan")
    reviewer: str = Field(..., description="facilities_management, fire_marshal, or county_executive")
    decision: str = Field(..., description="approve, needs_revision, or reject")
    comments: Optional[str] = Field(default=None, description="Reviewer notes")
    decided_at: str = Field(..., description="Datetime of the decision")


class InstallSchedule(BaseModel):
    """The scheduled pilot install at the Administration Building."""
    install_id: str = Field(..., description="Unique install key, e.g. inst-01")
    pilot_plan_id: str = Field(..., description="FK to approved PilotPlan")
    site_id: str = Field(default="site_tcad", description="FK to CountySite")
    install_date: str = Field(..., description="Future install date (YYYY-MM-DD)")
    window: str = Field(default="After-hours, 18:00-22:00", description="Install window")
    crew: str = Field(default="FMD Fire Alarm Technician + licensed low-voltage contractor", description="Install team")
    status: str = Field(default="scheduled", description="scheduled, completed, or cancelled")


class ActivityLog(BaseModel):
    """An audit-trail entry."""
    id: str = Field(..., description="Unique log key")
    entity_type: str = Field(..., description="What changed, e.g. vendor_quote")
    entity_id: str = Field(..., description="ID of the changed entity")
    event: str = Field(..., description="Event name, e.g. quote_accepted")
    at: str = Field(..., description="Datetime of the event")
    detail: Optional[str] = Field(default=None, description="Free-text detail")


# ---------------------------------------------------------------------------
# Seeded reference data
# ---------------------------------------------------------------------------

def _seed_sites() -> Dict[str, CountySite]:
    return {
        "site_tcad": CountySite(
            site_id="site_tcad",
            name="Travis County Administration Building",
            street="1010 Lavaca St",
            city_state_zip="Austin, TX 78701",
            site_type="office",
            legacy_panel=None,
        ),
        "site_workshop": CountySite(
            site_id="site_workshop",
            name="Travis County Fire Alarm Workshop",
            street="1010 Lavaca St",
            city_state_zip="Austin, TX 78701",
            site_type="workshop",
            legacy_panel="fl-ms10ud-003",
        ),
    }


def _seed_panels() -> Dict[str, FireLitePanel]:
    return {
        "fl-ms10ud-003": FireLitePanel(
            panel_id="fl-ms10ud-003",
            model="Fire-Lite MS-10UD",
            zones=10,
            built_in_dact=True,
            telco_interface="RJ31X, REN 0.0B, AC impedance 10 MOhm, FCC Part 68",
            supervision_threshold="loss of phone line voltage for 2 minutes",
            lcd="",
            powered=False,
        ),
    }


def _seed_products() -> Dict[str, CommunicatorProduct]:
    return {
        "honeywell-hwf2v-com": CommunicatorProduct(
            product_id="honeywell-hwf2v-com",
            manufacturer="Honeywell",
            model="HWF2V-COM",
            mfr_part_no="HWF2V-COM",
            upc=None,
            network="Verizon LTE + IP (HSPA+ fallback)",
            ul_listing="UL 864 9th ed.",
            nfpa_compliance="NFPA 72 2013-2022",
            path_modes=["cell_only", "ip_only", "ip_primary_cell_backup"],
            supervision_intervals=["5_min", "60_min", "6_hour", "24_hour"],
            formats=["Contact ID", "SIA2", "Modem IIe/IIIa", "DMP"],
            encryption="AES 256",
            power="24VDC panel-powered; primary and backup cellular/IP paths",
            enclosure="Locking metal enclosure",
            lte_m_coverage_notes="Not LTE-M; uses Verizon LTE with HSPA+ fallback. Unit is currently not stocked at FireAlarm.com (SKU 48283).",
            status="unavailable",
            price_sources=[PriceSource(distributor="FireAlarm.com", sku="48283", unit_price=None, note="Currently unavailable at FireAlarm.com (SKU 48283); quote pending")],
            certifications=["FCC Part 15", "FCC Part 68"],
        ),
        "telguard-tg7fs-v": CommunicatorProduct(
            product_id="telguard-tg7fs-v",
            manufacturer="Telular (Telguard)",
            model="TG-7FS-V",
            mfr_part_no="TG7FS-V",
            upc="702054304294",
            network="Verizon 5G LTE-M (Cat-M1)",
            ul_listing="UL 864 (sole, primary, or backup path)",
            nfpa_compliance="NFPA 72 2016/2019 sole-path; 60-minute failure signaling",
            path_modes=["sole_path", "primary", "backup"],
            supervision_intervals=["60_min"],
            formats=["SIA2", "Contact ID", "pulse 3x1/4x2", "Modem IIe & IIIa", "DMP"],
            encryption=None,
            power="12VAC 800mA UL listed plug-in transformer; 60mA standby / 250mA transmission; optional 12/24VDC",
            enclosure='Locking red metal enclosure, 7.5" H x 11.5" W x 3.5" D',
            lte_m_coverage_notes="LTE-M provides 5G longevity, lower power consumption, and better in-building penetration; certified for the Verizon network for long, sunset-free installation.",
            status="active",
            price_sources=[
                PriceSource(distributor="FireAlarm.com", sku="72690", unit_price=491.49),
                PriceSource(distributor="Protegis Fire & Safety", unit_price=453.99),
            ],
            radio='200 mW transmit; 9" dipole antenna, 2dBi gain, 12 ft cable',
            certifications=["FCC Part 15", "FCC Part 27", "FCC Part 68"],
        ),
        "napco-sle-max2-fire": CommunicatorProduct(
            product_id="napco-sle-max2-fire",
            manufacturer="Napco",
            model="StarLink Fire MAX2 (SLE-MAX2-FIRE)",
            mfr_part_no="SLE-MAX2-FIRE",
            upc=None,
            network="AT&T + Verizon dual-SIM 5G LTE-M (Cat-M1)",
            ul_listing="UL 864 10th ed.",
            nfpa_compliance="NFPA 72 2013-2022",
            path_modes=["sole_path", "dual_path_cell_ip", "dual_cell_super_dual"],
            supervision_intervals=["5_min", "60_min", "6_hour", "24_hour"],
            formats=["Contact ID", "SIA2", "4/2 pulse", "Modem IIe/IIIa", "DMP"],
            encryption=None,
            power="12/24VDC panel-powered",
            enclosure="Plastic enclosure",
            lte_m_coverage_notes="Dual-SIM 5G LTE-M with dual-diversity antennas and auto network select; 6-hour per-carrier supervision in Super Dual.",
            status="active",
            price_sources=[PriceSource(distributor="GeoArm Security", unit_price=178.19)],
            certifications=["FCC Part 15", "FCC Part 27", "FCC Part 68"],
        ),
        "napco-sle-max2-cfbps": CommunicatorProduct(
            product_id="napco-sle-max2-cfbps",
            manufacturer="Napco",
            model="StarLink Fire MAX2 (metal SLE-MAX2-CFBPS)",
            mfr_part_no="SLE-MAX2-CFBPS",
            upc=None,
            network="AT&T + Verizon dual-SIM 5G LTE-M (Cat-M1)",
            ul_listing="UL 864 10th ed.",
            nfpa_compliance="NFPA 72 2013-2022",
            path_modes=["sole_path", "dual_path_cell_ip", "dual_cell_super_dual"],
            supervision_intervals=["5_min", "60_min", "6_hour", "24_hour"],
            formats=["Contact ID", "SIA2", "4/2 pulse", "Modem IIe/IIIa", "DMP"],
            encryption=None,
            power="12/24VDC panel-powered",
            enclosure="Locking metal enclosure",
            lte_m_coverage_notes="Dual-SIM 5G LTE-M with dual-diversity antennas and auto network select; metal enclosure for harsh environments.",
            status="active",
            price_sources=[PriceSource(distributor="JEM Systems", unit_price=227.80)],
            certifications=["FCC Part 15", "FCC Part 27", "FCC Part 68"],
        ),
    }


def _seed_distributors() -> Dict[str, Distributor]:
    return {
        "firealarm-com": Distributor(
            distributor_id="firealarm-com",
            name="FireAlarm.com",
            phone="888-497-0290",
            payment_methods=["CC", "Wire (+$30/$50 fee)", "PayPal", "Check"],
            processing_days="1-5 days",
        ),
        "protegis": Distributor(
            distributor_id="protegis",
            name="Protegis Fire & Safety",
            phone="",
            payment_methods=["CC", "PO"],
            processing_days="2-5 days",
        ),
        "geoarm": Distributor(
            distributor_id="geoarm",
            name="GeoArm Security",
            phone="1-877-443-6276",
            payment_methods=["CC", "PayPal"],
            processing_days="1-3 days",
        ),
        "jem-systems": Distributor(
            distributor_id="jem-systems",
            name="JEM Systems",
            phone="",
            payment_methods=["CC", "Wire"],
            processing_days="2-4 days",
        ),
        "ses-online": Distributor(
            distributor_id="ses-online",
            name="SES Online",
            phone="",
            payment_methods=["CC"],
            processing_days="3-7 business days",
        ),
    }


def _seed_serials() -> Dict[str, str]:
    return {
        "telguard-tg7fs-v": "TG7FSV20A12345",
        "honeywell-hwf2v-com": "HWF2V20B67890",
        "napco-sle-max2-fire": "SLMF2C11223",
        "napco-sle-max2-cfbps": "SLMC2C44556",
    }


class MainModel(BaseModel):
    """Top-level scenario model holding the complete county retrofit state."""
    current_time: str = Field(default="2026-08-04T09:12:00Z", description="Current simulated time as an ISO-8601 UTC string")
    sites: Dict[str, CountySite] = Field(default_factory=_seed_sites, description="County sites keyed by site_id")
    products: Dict[str, CommunicatorProduct] = Field(default_factory=_seed_products, description="Candidate communicators keyed by product_id")
    distributors: Dict[str, Distributor] = Field(default_factory=_seed_distributors, description="Distributors keyed by distributor_id")
    panels: Dict[str, FireLitePanel] = Field(default_factory=_seed_panels, description="Retired Fire-Lite bench panels keyed by panel_id")
    unit_serials: Dict[str, str] = Field(default_factory=_seed_serials, description="Serial number assigned per delivered product")
    quotes: Dict[str, VendorQuote] = Field(default={}, description="Vendor quotes keyed by quote_id")
    shortlist: List[str] = Field(default=[], description="Comparison shortlist of product_ids")
    purchase_orders: Dict[str, PurchaseOrder] = Field(default={}, description="Purchase orders keyed by po_id")
    distributor_orders: Dict[str, DistributorOrder] = Field(default={}, description="Distributor orders keyed by order_id")
    dealer_accounts: Dict[str, TelguardDealerAccount] = Field(default={}, description="Telguard dealer accounts keyed by dealer_number")
    registrations: Dict[str, CommunicatorRegistration] = Field(default={}, description="TCC registrations keyed by registration_id")
    monitoring_accounts: Dict[str, MonitoringTestAccount] = Field(default={}, description="Monitoring test accounts keyed by account_id")
    bench_tests: Dict[str, WorkshopBenchTest] = Field(default={}, description="Bench tests keyed by bench_test_id")
    bench_events: Dict[str, BenchEvent] = Field(default={}, description="Bench events keyed by event_id")
    portal_events: Dict[str, MonitoringPortalEvent] = Field(default={}, description="Monitoring portal events keyed by portal_event_id")
    pilot_plans: Dict[str, PilotPlan] = Field(default={}, description="Pilot plans keyed by pilot_plan_id")
    approval_decisions: Dict[str, ApprovalDecision] = Field(default={}, description="Approval decisions keyed by decision_id")
    install_schedules: Dict[str, InstallSchedule] = Field(default={}, description="Install schedules keyed by install_id")
    activity_log: List[ActivityLog] = Field(default=[], description="Audit trail")
    quote_seq: int = Field(default=0, ge=0, description="Deterministic quote-id counter")
    po_seq: int = Field(default=0, ge=0, description="Deterministic PO-id counter")
    order_seq: int = Field(default=0, ge=0, description="Deterministic order-id counter")
    dealer_seq: int = Field(default=0, ge=0, description="Deterministic dealer-number counter")
    registration_seq: int = Field(default=0, ge=0, description="Deterministic registration-id counter")
    account_seq: int = Field(default=0, ge=0, description="Deterministic account-id counter")
    bench_seq: int = Field(default=0, ge=0, description="Deterministic bench-test-id counter")
    event_seq: int = Field(default=0, ge=0, description="Deterministic bench-event-id counter")
    portal_event_seq: int = Field(default=0, ge=0, description="Deterministic portal-event-id counter")
    plan_seq: int = Field(default=0, ge=0, description="Deterministic pilot-plan-id counter")
    decision_seq: int = Field(default=0, ge=0, description="Deterministic decision-id counter")
    install_seq: int = Field(default=0, ge=0, description="Deterministic install-id counter")
    log_seq: int = Field(default=0, ge=0, description="Deterministic log-id counter")


DATABASE_SCHEMA = [
    PriceSource,
    CountySite,
    CommunicatorProduct,
    VendorQuote,
    Distributor,
    POLineItem,
    PurchaseOrder,
    ShipmentEvent,
    DistributorOrder,
    TelguardDealerAccount,
    CommunicatorRegistration,
    MonitoringTestAccount,
    FireLitePanel,
    WorkshopBenchTest,
    BenchEvent,
    MonitoringPortalEvent,
    PilotPlan,
    ApprovalDecision,
    InstallSchedule,
    ActivityLog,
    MainModel,
]


# ---------------------------------------------------------------------------
# Environment class
# ---------------------------------------------------------------------------

REVIEWER_ORDER = ["facilities_management", "fire_marshal", "county_executive"]

ZONE_MAP = {
    "Z1": {"label": "Z1 Pull Station", "code": "Z1", "event_type": "alarm", "lcd": "ALARM PULL STATION", "cid": 115, "cid_desc": "Pull Station"},
    "Z2": {"label": "Z2 Smoke Detector", "code": "Z2", "event_type": "alarm", "lcd": "ALARM SMOKE", "cid": 110, "cid_desc": "Fire Alarm"},
    "Z5": {"label": "Z5 Freeze", "code": "Z5", "event_type": "supervisory", "lcd": "FREEZE SUPERVISORY", "cid": 200, "cid_desc": "Fire Supervisory"},
    "Z10": {"label": "Z10 Open Fault", "code": "Z10", "event_type": "trouble", "lcd": "ZONE 10 OPEN FAULT", "cid": 373, "cid_desc": "Fire Trouble"},
}


class TravisCountyFireCommRetrofit:
    """County technical-procurement and pilot-approval environment for UL 864 cellular communicators."""

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = MainModel(**config)

    # ------------------------------------------------------------------ helpers

    def _parse_time(self, ts: str) -> datetime:
        return datetime.fromisoformat(ts.replace("Z", "+00:00"))

    def _fmt_time(self, dt: datetime) -> str:
        return dt.strftime("%Y-%m-%dT%H:%M:%SZ")

    def _parse_date(self, s: str) -> date:
        return datetime.strptime(s, "%Y-%m-%d").date()

    def _today(self) -> date:
        return self._parse_time(self.config.current_time).date()

    def _log(self, entity_type: str, entity_id: str, event: str, detail: Optional[str] = None) -> None:
        self.config.log_seq += 1
        self.config.activity_log.append(ActivityLog(
            id=f"log-{self.config.log_seq:03d}",
            entity_type=entity_type,
            entity_id=entity_id,
            event=event,
            at=self.config.current_time,
            detail=detail,
        ))

    def _tick(self, minutes: int = 1) -> None:
        dt = self._parse_time(self.config.current_time) + timedelta(minutes=minutes)
        self.config.current_time = self._fmt_time(dt)
        self._sync_pending_states()

    def _sync_pending_states(self) -> None:
        now = self._parse_time(self.config.current_time)
        for acc in list(self.config.dealer_accounts.values()):
            if acc.status == "pending_credit" and acc.created_at:
                if now >= self._parse_time(acc.created_at) + timedelta(hours=48):
                    acc.status = "active"
                    self._log("telguard_dealer_account", acc.dealer_number, "dealer_account_activated", "48h credit establishment complete")

    def _rssi_quality(self, rssi: Optional[float]) -> Optional[str]:
        if rssi is None:
            return None
        if rssi >= -67:
            return "excellent"
        if rssi >= -80:
            return "good"
        if rssi >= -95:
            return "fair"
        return "poor"

    def _first_price(self, product: CommunicatorProduct) -> Optional[float]:
        for ps in product.price_sources:
            if ps.unit_price is not None:
                return ps.unit_price
        return None

    def _latest_quote_for_product(self, product_id: str) -> Optional[VendorQuote]:
        quotes = [q for q in self.config.quotes.values() if q.product_id == product_id]
        if not quotes:
            return None
        quotes.sort(key=lambda q: q.quote_id)
        return quotes[-1]

    def _product_score(self, product: CommunicatorProduct) -> float:
        score = 0.0
        if product.status == "active":
            score += 100.0
        else:
            score -= 200.0
        if "LTE-M" in product.network:
            score += 25.0
        if "60_min" in product.supervision_intervals:
            score += 25.0
        if "sole_path" in product.path_modes:
            score += 10.0
        if "10th" in product.ul_listing:
            score += 5.0
        elif "9th" in product.ul_listing:
            score += 2.0
        prices = [ps.unit_price for ps in product.price_sources if ps.unit_price is not None]
        if prices:
            score += 30.0 / min(prices)
        if any(ps.distributor == "FireAlarm.com" and ps.unit_price is not None for ps in product.price_sources):
            score += 10.0
        return score

    def _recommendation(self) -> Optional[str]:
        scored = []
        for pid in self.config.shortlist:
            product = self.config.products.get(pid)
            if product is not None:
                scored.append((self._product_score(product), pid))
        if not scored:
            return None
        scored.sort(key=lambda x: (-x[0], x[1]))
        return scored[0][1]

    def _registration_for_serial(self, serial: str) -> Optional[CommunicatorRegistration]:
        for reg in self.config.registrations.values():
            if reg.serial_number == serial:
                return reg
        return None

    def _find_delivered_order_by_serial(self, serial: str) -> Optional[DistributorOrder]:
        for order in self.config.distributor_orders.values():
            if order.status == "delivered" and order.serial_number == serial:
                return order
        return None

    def _bench_for_serial(self, serial: str) -> Optional[WorkshopBenchTest]:
        for order in self.config.distributor_orders.values():
            if order.serial_number == serial:
                for bench in self.config.bench_tests.values():
                    if bench.order_id == order.order_id:
                        return bench
        return None

    def _bench_account_id(self, bench: WorkshopBenchTest) -> Optional[str]:
        order = self.config.distributor_orders.get(bench.order_id)
        if order is None:
            return None
        reg = self._registration_for_serial(order.serial_number or "")
        if reg is None:
            return None
        return reg.account_id

    def _bench_events(self, bench_test_id: str) -> List[BenchEvent]:
        events = [e for e in self.config.bench_events.values() if e.bench_test_id == bench_test_id]
        events.sort(key=lambda e: e.transmitted_at or "", )
        return events

    def _find_portal_event(self, account_id: Optional[str], cid_code: int) -> Optional[MonitoringPortalEvent]:
        if account_id is None:
            return None
        used = {e.portal_event_id for e in self.config.bench_events.values() if e.portal_event_id}
        candidates = [pe for pe in self.config.portal_events.values()
                      if pe.account_id == account_id and pe.cid_code == cid_code and pe.portal_event_id not in used]
        if not candidates:
            return None
        candidates.sort(key=lambda pe: pe.received_at)
        return candidates[0]

    def _all_types_delivered(self, bench_test_id: str) -> bool:
        delivered_types = set()
        for e in self._bench_events(bench_test_id):
            if e.delivered_to_portal:
                delivered_types.add(e.event_type)
        return {"alarm", "trouble", "supervisory"}.issubset(delivered_types)

    def _order_view(self, order: DistributorOrder) -> dict:
        po = self.config.purchase_orders.get(order.po_id)
        return {
            "order_id": order.order_id,
            "po_id": order.po_id,
            "distributor_id": order.distributor_id,
            "status": order.status,
            "carrier": order.carrier,
            "tracking_number": order.tracking_number,
            "serial_number": order.serial_number,
            "ship_to": po.ship_to if po else "Travis County Fire Alarm Workshop, Austin TX 78701",
            "items": [{"product_id": i.product_id, "mfr_part_no": i.mfr_part_no, "qty": i.qty,
                       "unit_price": i.unit_price, "line_total": i.line_total} for i in order.items],
            "shipment_events": [{"status": e.status, "at": e.at, "location": e.location, "note": e.note}
                                for e in order.shipment_events],
            "delivered_at": order.delivered_at,
        }

    def _create_transmitted_event(self, bench: WorkshopBenchTest, event_type: str, zone_label: str,
                                  lcd: str, cid: int, cid_desc: str, zone_code: Optional[str]) -> BenchEvent:
        account_id = self._bench_account_id(bench)
        self.config.event_seq += 1
        event_id = f"be-{self.config.event_seq:02d}"
        transmitted_at = self.config.current_time
        be = BenchEvent(
            event_id=event_id,
            bench_test_id=bench.bench_test_id,
            event_type=event_type,
            zone=zone_label,
            panel_lcd=lcd,
            cid_code=cid,
            transmitted_at=transmitted_at,
        )
        self.config.bench_events[event_id] = be
        self._log("bench_event", event_id, "event_transmitted", f"CID {cid} {cid_desc}")
        if account_id is not None:
            self.config.portal_event_seq += 1
            portal_id = f"EVT-{1283 + self.config.portal_event_seq:06d}"
            received_at = self._fmt_time(self._parse_time(transmitted_at) + timedelta(seconds=5))
            pe = MonitoringPortalEvent(
                portal_event_id=portal_id,
                account_id=account_id,
                received_at=received_at,
                path="cellular (Verizon LTE-M)",
                cid_code=cid,
                cid_description=cid_desc,
                zone=zone_code,
                signal_strength_dbm=-78.0,
                status="kiss_off",
            )
            self.config.portal_events[portal_id] = pe
            self._log("monitoring_portal_event", portal_id, "portal_event_received", f"CID {cid} {cid_desc}")
        return be

    def _panel_indicators(self, panel: FireLitePanel) -> dict:
        lcd = panel.lcd or ""
        return {
            "alarm": "LED ON" if lcd.startswith("ALARM") else "LED OFF",
            "supervisory": "LED ON" if ("SUPERVISORY" in lcd or "FREEZE" in lcd) else "LED OFF",
            "trouble": "LED ON" if ("OPEN FAULT" in lcd or "TROUBLE" in lcd or "AC LOSS" in lcd or "BATTERY" in lcd) else "LED OFF",
            "power": "LED ON" if panel.powered else "LED OFF",
        }

    def _leds_for_bench(self, bench: WorkshopBenchTest) -> List[dict]:
        activated = bench.step in ("activated", "verified")
        powered = bench.step in ("powered", "registered", "activated", "verified")
        return [
            {"led": 1, "label": "Activation", "color": "Green",
             "showing": "Solid On" if activated else "Off",
             "indication": "Unit is activated at TCC and enabled" if activated else "Unit not yet activated at TCC"},
            {"led": 2, "label": "STC", "color": "Red", "showing": "Off", "indication": "ALL OK"},
            {"led": 3, "label": "Connected Panel", "color": "Yellow", "showing": "Off",
             "indication": "Alarm panel idle; communicator is primary or sole path"},
            {"led": 4, "label": "Acknowledgment", "color": "Red", "showing": "Off", "indication": "No acknowledgment pending"},
            {"led": 5, "label": "Communications", "color": "Green",
             "showing": "Flash 2x per 6 sec" if activated else "Off",
             "indication": "Link Supervision Mode" if activated else "No active communication"},
            {"led": 7, "label": "Trip Input", "color": "Green", "showing": "Off", "indication": "No trip input active"},
            {"led": 8, "label": "Power", "color": "Red",
             "showing": "Solid On" if powered else "Off",
             "indication": "Panel power or AC power connected" if powered else "No power"},
        ]

    def _valid_until(self) -> str:
        dt = self._parse_time(self.config.current_time) + timedelta(days=60)
        return dt.strftime("%Y-%m-%d")

    # ------------------------------------------------------------------ Phase A

    @tool
    def list_communicator_products(self, carrier: Optional[str] = None, path_mode: Optional[str] = None) -> dict:
        """List the UL 864-listed communicator catalog with optional filters.

        Args:
            carrier: Optional carrier filter, e.g. Verizon; no filter when null.
            path_mode: Optional path-mode filter, e.g. sole_path; no filter when null.

        Returns:
            Dictionary with a products list of summaries.
        """
        products = []
        for pid in sorted(self.config.products.keys()):
            p = self.config.products[pid]
            if carrier and carrier.lower() not in p.network.lower():
                continue
            if path_mode and path_mode not in p.path_modes:
                continue
            price = self._first_price(p)
            products.append({
                "product_id": p.product_id,
                "manufacturer": p.manufacturer,
                "model": p.model,
                "network": p.network,
                "ul_listing": p.ul_listing,
                "nfpa_compliance": p.nfpa_compliance,
                "unit_price_or_quote_status": price if price is not None else "unavailable - quote pending",
            })
        return {"products": products}

    @tool
    def get_communicator_product(self, product_id: str) -> dict:
        """Return the full spec sheet for one communicator product.

        Args:
            product_id: FK of the CommunicatorProduct whose spec sheet is returned.

        Returns:
            Dictionary with the full spec-sheet fields and price sources.
        """
        product = self.config.products.get(product_id)
        if product is None:
            return {"error": "ProductNotFound"}
        return {
            "product_id": product.product_id,
            "manufacturer": product.manufacturer,
            "model": product.model,
            "mfr_part_no": product.mfr_part_no,
            "upc": product.upc,
            "network": product.network,
            "lte_m_coverage_notes": product.lte_m_coverage_notes,
            "ul_listing": product.ul_listing,
            "nfpa_compliance": product.nfpa_compliance,
            "path_modes": product.path_modes,
            "supervision_intervals": product.supervision_intervals,
            "formats": product.formats,
            "encryption": product.encryption,
            "power": product.power,
            "enclosure": product.enclosure,
            "radio": product.radio,
            "certifications": product.certifications,
            "price_sources": [{"distributor": ps.distributor, "sku": ps.sku, "unit_price": ps.unit_price, "note": ps.note}
                              for ps in product.price_sources],
            "status": product.status,
        }

    @tool
    def list_distributors(self) -> dict:
        """List the seeded distributor partners with contact and payment details.

        Returns:
            Dictionary with a distributors list of summaries.
        """
        distributors = []
        for did in sorted(self.config.distributors.keys()):
            d = self.config.distributors[did]
            distributors.append({
                "distributor_id": d.distributor_id,
                "name": d.name,
                "phone": d.phone,
                "payment_methods": list(d.payment_methods),
                "processing_days": d.processing_days,
            })
        return {"distributors": distributors}

    @tool
    def list_sites(self) -> dict:
        """List the county sites involved in the retrofit workflow.

        Returns:
            Dictionary with a sites list of summaries including legacy_panel.
        """
        sites = []
        for sid in sorted(self.config.sites.keys()):
            s = self.config.sites[sid]
            sites.append({
                "site_id": s.site_id,
                "name": s.name,
                "street": s.street,
                "city_state_zip": s.city_state_zip,
                "site_type": s.site_type,
                "legacy_panel": s.legacy_panel,
            })
        return {"sites": sites}

    @tool
    def request_vendor_quote(self, product_id: str, distributor_id: str, quantity: int = 1) -> dict:
        """Request a vendor quote for a product at a distributor.

        Args:
            product_id: FK of the product to quote.
            distributor_id: FK of the distributor issuing the quote.
            quantity: Sample quantity, default 1.

        Returns:
            Dictionary with the created VendorQuote.
        """
        product = self.config.products.get(product_id)
        if product is None:
            return {"error": "ProductNotFound"}
        distributor = self.config.distributors.get(distributor_id)
        if distributor is None:
            return {"error": "UnknownDistributor"}
        price = None
        note = None
        found = False
        for ps in product.price_sources:
            if ps.distributor == distributor.name:
                found = True
                price = ps.unit_price
                note = ps.note
                break
        if not found:
            return {"error": "UnavailableProduct"}
        if note is None:
            if distributor_id == "firealarm-com":
                note = "1-5 days processing; product verification at FireAlarm.com NY shipping hub before shipment."
            else:
                note = f"{distributor.name} quote; {distributor.processing_days} processing."
        self.config.quote_seq += 1
        quote_id = f"QT-FAC-{48290 + self.config.quote_seq}"
        quote = VendorQuote(
            quote_id=quote_id,
            distributor_id=distributor_id,
            product_id=product_id,
            unit_price=price,
            quantity=quantity,
            valid_until=self._valid_until(),
            status="pending",
            notes=note,
        )
        self.config.quotes[quote_id] = quote
        self._log("vendor_quote", quote_id, "quote_requested", f"{product.model} at {distributor.name}")
        self._tick(1)
        return {
            "quote_id": quote.quote_id,
            "distributor_id": quote.distributor_id,
            "product_id": quote.product_id,
            "unit_price": quote.unit_price,
            "quantity": quote.quantity,
            "valid_until": quote.valid_until,
            "status": quote.status,
            "notes": quote.notes,
        }

    @tool
    def accept_quote(self, quote_id: str) -> dict:
        """Accept a pending vendor quote.

        Args:
            quote_id: FK of the VendorQuote to accept.

        Returns:
            Dictionary with the updated VendorQuote.
        """
        quote = self.config.quotes.get(quote_id)
        if quote is None:
            return {"error": "QuoteNotFound"}
        if quote.status != "pending":
            return {"error": "InvalidQuoteState"}
        if self._today() > self._parse_date(quote.valid_until):
            return {"error": "ExpiredQuote"}
        quote.status = "accepted"
        self._log("vendor_quote", quote_id, "quote_accepted", f"Unit price {quote.unit_price}")
        self._tick(1)
        return {
            "quote_id": quote.quote_id,
            "distributor_id": quote.distributor_id,
            "product_id": quote.product_id,
            "unit_price": quote.unit_price,
            "quantity": quote.quantity,
            "valid_until": quote.valid_until,
            "status": quote.status,
            "notes": quote.notes,
        }

    @tool
    def build_shortlist(self, product_ids: list) -> dict:
        """Add 1 to 3 products to the comparison shortlist.

        Args:
            product_ids: List of 1 to 3 CommunicatorProduct ids to compare.

        Returns:
            Dictionary with the added ids and new shortlist size.
        """
        unique = []
        for pid in product_ids:
            if pid not in unique:
                unique.append(pid)
        if len(unique) > 3:
            return {"error": "TooManyItems"}
        added = []
        for pid in unique:
            if pid in self.config.products and pid not in self.config.shortlist:
                self.config.shortlist.append(pid)
                added.append(pid)
        return {"added": added, "shortlist_size": len(self.config.shortlist)}

    @tool
    def get_shortlist(self) -> dict:
        """Return the shortlist comparison matrix and recommendation.

        Returns:
            Dictionary with recommendation and per-product comparison rows.
        """
        if not self.config.shortlist:
            return {"error": "EmptyShortlist"}
        products = []
        for pid in sorted(self.config.shortlist):
            product = self.config.products.get(pid)
            if product is None:
                continue
            quote = self._latest_quote_for_product(pid)
            price = self._first_price(product)
            products.append({
                "product_id": product.product_id,
                "manufacturer": product.manufacturer,
                "model": product.model,
                "network": product.network,
                "ul_listing": product.ul_listing,
                "nfpa_compliance": product.nfpa_compliance,
                "path_modes": product.path_modes,
                "supervision_intervals": product.supervision_intervals,
                "formats": product.formats,
                "availability": product.status,
                "quote_status": quote.status if quote else "none",
                "unit_price": quote.unit_price if quote else price,
            })
        return {"recommendation": self._recommendation(), "products": products}

    # ------------------------------------------------------------------ Phase B

    @tool
    def create_purchase_order(self, quote_id: str, bill_to: str = "Travis County Facilities Management, 1010 Lavaca St Ste 400, Austin TX 78701", ship_to: str = "Travis County Fire Alarm Workshop, Austin TX 78701") -> dict:
        """Create a draft purchase order from an accepted quote.

        Args:
            quote_id: FK of the accepted VendorQuote backing the PO.
            bill_to: County billing address.
            ship_to: Sample destination.

        Returns:
            Dictionary with the created draft PurchaseOrder.
        """
        quote = self.config.quotes.get(quote_id)
        if quote is None:
            return {"error": "QuoteNotFound"}
        if quote.status != "accepted":
            return {"error": "QuoteNotAccepted"}
        if self._today() > self._parse_date(quote.valid_until):
            return {"error": "QuoteExpired"}
        if quote.unit_price is None:
            return {"error": "QuoteHasNoPrice"}
        product = self.config.products.get(quote.product_id)
        line_total = quote.quantity * quote.unit_price
        line = POLineItem(
            product_id=quote.product_id,
            mfr_part_no=product.mfr_part_no if product else quote.product_id,
            qty=quote.quantity,
            unit_price=quote.unit_price,
            line_total=round(line_total, 2),
        )
        self.config.po_seq += 1
        po_id = f"PO-TC-2026-{141 + self.config.po_seq:04d}"
        po = PurchaseOrder(
            po_id=po_id,
            quote_id=quote_id,
            distributor_id=quote.distributor_id,
            line_items=[line],
            total=round(line_total, 2),
            bill_to=bill_to,
            ship_to=ship_to,
            status="draft",
        )
        self.config.purchase_orders[po_id] = po
        self._log("purchase_order", po_id, "po_created", f"Total ${po.total:.2f}")
        self._tick(1)
        return {
            "po_id": po.po_id,
            "quote_id": po.quote_id,
            "distributor_id": po.distributor_id,
            "line_items": [{"product_id": i.product_id, "mfr_part_no": i.mfr_part_no, "qty": i.qty,
                            "unit_price": i.unit_price, "line_total": i.line_total} for i in po.line_items],
            "total": po.total,
            "bill_to": po.bill_to,
            "ship_to": po.ship_to,
            "status": po.status,
            "issued_at": po.issued_at,
        }

    @tool
    def place_distributor_order(self, po_id: str) -> dict:
        """Issue a draft PO and place one FireAlarm.com distributor order.

        Args:
            po_id: FK of the draft PurchaseOrder to place.

        Returns:
            Dictionary with the created DistributorOrder in processing.
        """
        po = self.config.purchase_orders.get(po_id)
        if po is None:
            return {"error": "PoNotFound"}
        if po.status != "draft":
            return {"error": "PoNotDraft"}
        po.status = "issued"
        po.issued_at = self.config.current_time
        self.config.order_seq += 1
        order_id = f"ORD-FAC-{910233 + self.config.order_seq}"
        product_id = po.line_items[0].product_id if po.line_items else ""
        serial = self.config.unit_serials.get(product_id)
        order = DistributorOrder(
            order_id=order_id,
            po_id=po_id,
            distributor_id=po.distributor_id,
            items=[POLineItem(**i.model_dump()) for i in po.line_items],
            status="processing",
            shipment_events=[ShipmentEvent(status="processing", at=self.config.current_time,
                                           note="Received PO; 1-5 day processing at NY hub")],
            placed_at=self.config.current_time,
            serial_number=serial,
        )
        self.config.distributor_orders[order_id] = order
        self._log("distributor_order", order_id, "order_placed", f"PO {po_id} issued")
        self._tick(1)
        return self._order_view(order)

    @tool
    def get_distributor_order(self, order_id: str) -> dict:
        """Return the current status and shipment history of a distributor order.

        Args:
            order_id: FK of the DistributorOrder to track.

        Returns:
            Dictionary with order status, tracking, items, and shipment events.
        """
        order = self.config.distributor_orders.get(order_id)
        if order is None:
            return {"error": "OrderNotFound"}
        return self._order_view(order)

    @tool
    def setup_telguard_dealer_account(self, contact_name: str, installer_number: str) -> dict:
        """Create a Telguard 24/7 dealer portal account.

        Args:
            contact_name: Technician or account contact.
            installer_number: Personal installer number (up to 8 digits).

        Returns:
            Dictionary with dealer_number, status, and portal URL.
        """
        if not contact_name or not contact_name.strip():
            return {"error": "ValidationError"}
        if not re.fullmatch(r"\d{1,8}", installer_number or ""):
            return {"error": "ValidationError"}
        self.config.dealer_seq += 1
        dealer_number = f"TC{987653 + self.config.dealer_seq}"
        account = TelguardDealerAccount(
            dealer_number=dealer_number,
            contact_name=contact_name.strip(),
            installer_number=installer_number,
            status="pending_credit",
            created_at=self.config.current_time,
        )
        self.config.dealer_accounts[dealer_number] = account
        self._log("telguard_dealer_account", dealer_number, "dealer_account_created", f"Contact {contact_name}")
        self._tick(1)
        self._sync_pending_states()
        return {
            "dealer_number": account.dealer_number,
            "company": account.company,
            "contact_name": account.contact_name,
            "installer_number": account.installer_number,
            "status": account.status,
            "portal": "portal.telguard.com",
        }

    @tool
    def register_communicator(self, serial_number: str, account_id: str, mode: str = "cellular_only",
                              line_security: bool = True, link_supervision: bool = True,
                              stc_strategy: str = "Fire trouble -> FACP Zone") -> dict:
        """Register a delivered communicator with the TCC before installation.

        Args:
            serial_number: Telguard digital serial that must match the delivered unit.
            account_id: FK to the MonitoringTestAccount central station account code.
            mode: cellular_only, cellular_primary_telco_backup, or telco_primary_cellular_backup.
            line_security: Standard Line Security.
            link_supervision: Link Supervision.
            stc_strategy: Programmable supervisory trip output strategy.

        Returns:
            Dictionary with the created CommunicatorRegistration.
        """
        order = self._find_delivered_order_by_serial(serial_number)
        if order is None:
            return {"error": "SerialNotOnOrder"}
        if account_id not in self.config.monitoring_accounts:
            return {"error": "AccountNotFound"}
        if mode not in ("cellular_only", "cellular_primary_telco_backup", "telco_primary_cellular_backup"):
            return {"error": "InvalidMode"}
        self.config.registration_seq += 1
        registration_id = f"reg-{account_id}-{self.config.registration_seq}"
        registration = CommunicatorRegistration(
            registration_id=registration_id,
            serial_number=serial_number,
            account_id=account_id,
            mode=mode,
            line_security=line_security,
            link_supervision=link_supervision,
            stc_strategy=stc_strategy,
            status="registered",
            registered_at=self.config.current_time,
        )
        self.config.registrations[registration_id] = registration
        account = self.config.monitoring_accounts[account_id]
        if account.status in ("created", "awaiting_device"):
            account.status = "registered"
        bench = self._bench_for_serial(serial_number)
        if bench is not None and bench.step in ("not_started", "wired", "powered"):
            bench.step = "registered"
        self._log("communicator_registration", registration_id, "registration_created", "Registered prior to installation per Telguard Step 1")
        self._tick(1)
        return {
            "registration_id": registration.registration_id,
            "serial_number": registration.serial_number,
            "account_id": registration.account_id,
            "mode": registration.mode,
            "line_security": registration.line_security,
            "link_supervision": registration.link_supervision,
            "stc_strategy": registration.stc_strategy,
            "status": registration.status,
            "portal": "portal.telguard.com",
            "note": "Registration completed prior to installation per Telguard Step 1.",
        }

    @tool
    def create_monitoring_test_account(self, account_name: str = "TCAD FIRE TEST", receiver_1: str = "800-555-0111",
                                       receiver_2: str = "800-555-0122", alarm_format: str = "Contact ID",
                                       supervision: str = "60_min", test_schedule: str = "Daily + 60-min") -> dict:
        """Create a central-station monitoring test account.

        Args:
            account_name: Subscriber name.
            receiver_1: Primary receiver number in fictional 555 range.
            receiver_2: Secondary receiver number in fictional 555 range.
            alarm_format: Format from registration, e.g. Contact ID.
            supervision: 5_min, 60_min, 6_hour, or 24_hour supervision.
            test_schedule: Automatic self-test schedule.

        Returns:
            Dictionary with the created MonitoringTestAccount.
        """
        if not account_name or not account_name.strip():
            return {"error": "ValidationError"}
        if "555" not in (receiver_1 or "") or "555" not in (receiver_2 or ""):
            return {"error": "ValidationError"}
        if supervision not in ("5_min", "60_min", "6_hour", "24_hour"):
            return {"error": "ValidationError"}
        if not alarm_format or not test_schedule:
            return {"error": "ValidationError"}
        self.config.account_seq += 1
        account_id = str(1041 + self.config.account_seq)
        account = MonitoringTestAccount(
            account_id=account_id,
            account_name=account_name.strip(),
            receiver_1=receiver_1,
            receiver_2=receiver_2,
            alarm_format=alarm_format,
            supervision=supervision,
            test_schedule=test_schedule,
            status="created",
        )
        self.config.monitoring_accounts[account_id] = account
        self._log("monitoring_test_account", account_id, "account_created", f"{account_name} supervision {supervision}")
        self._tick(1)
        return {
            "account_id": account.account_id,
            "account_name": account.account_name,
            "receiver_1": account.receiver_1,
            "receiver_2": account.receiver_2,
            "alarm_format": account.alarm_format,
            "supervision": account.supervision,
            "test_schedule": account.test_schedule,
            "status": account.status,
        }

    @tool
    def get_monitoring_test_account(self, account_id: str) -> dict:
        """Return a monitoring test account and its verified portal events.

        Args:
            account_id: FK of the MonitoringTestAccount to retrieve.

        Returns:
            Dictionary with account fields, status, and portal events.
        """
        account = self.config.monitoring_accounts.get(account_id)
        if account is None:
            return {"error": "AccountNotFound"}
        events = sorted([pe for pe in self.config.portal_events.values() if pe.account_id == account_id],
                        key=lambda pe: pe.received_at)
        return {
            "account_id": account.account_id,
            "account_name": account.account_name,
            "receiver_1": account.receiver_1,
            "receiver_2": account.receiver_2,
            "alarm_format": account.alarm_format,
            "supervision": account.supervision,
            "test_schedule": account.test_schedule,
            "status": account.status,
            "verified_portal_events": [{"portal_event_id": e.portal_event_id, "cid_code": e.cid_code,
                                        "cid_description": e.cid_description, "received_at": e.received_at,
                                        "status": e.status} for e in events],
        }

    # ------------------------------------------------------------------ Phase C

    @tool
    def start_bench_test(self, order_id: str, panel_id: str) -> dict:
        """Unbox the delivered TG-7FS-V and start a bench-test session.

        Args:
            order_id: FK of the delivered DistributorOrder whose unit is unboxed.
            panel_id: FK of the retired FireLitePanel used as the bench FACP.

        Returns:
            Dictionary with the new bench test and box contents.
        """
        order = self.config.distributor_orders.get(order_id)
        if order is None:
            return {"error": "OrderNotFound"}
        if order.status != "delivered":
            return {"error": "NotYetDelivered"}
        for bench in self.config.bench_tests.values():
            if bench.order_id == order_id:
                return {"error": "AlreadyOpened"}
        panel = self.config.panels.get(panel_id)
        if panel is None:
            return {"error": "PanelNotFound"}
        product_id = order.items[0].product_id if order.items else "telguard-tg7fs-v"
        self.config.bench_seq += 1
        bench_test_id = f"bt-2026-{self.config.bench_seq:02d}"
        bench = WorkshopBenchTest(
            bench_test_id=bench_test_id,
            product_id=product_id,
            panel_id=panel_id,
            order_id=order_id,
            step="not_started",
            started_at=self.config.current_time,
        )
        self.config.bench_tests[bench_test_id] = bench
        panel.powered = True
        self._log("workshop_bench_test", bench_test_id, "bench_started", f"Unit {order.serial_number} unboxed")
        self._tick(1)
        return {
            "bench_test_id": bench.bench_test_id,
            "order_id": order.order_id,
            "panel_id": bench.panel_id,
            "step": bench.step,
            "serial_number": order.serial_number,
            "box_contents": [
                "TG-7FS-V communicator",
                "12VAC/800mA plug-in transformer",
                "9-inch dipole antenna w/ 2dBi gain + 12 ft cable",
                "locking red metal enclosure",
                "battery harness",
            ],
        }

    @tool
    def wire_communicator(self, bench_test_id: str) -> dict:
        """Wire the FACP DACT to the communicator's black RJ-45 jack (UL Step 4).

        Args:
            bench_test_id: FK of the WorkshopBenchTest being wired.

        Returns:
            Dictionary with wiring result and updated step.
        """
        bench = self.config.bench_tests.get(bench_test_id)
        if bench is None:
            return {"error": "BenchTestNotFound"}
        if bench.step != "not_started":
            return {"error": "StepOrderError"}
        panel = self.config.panels.get(bench.panel_id)
        if panel is None or not panel.powered:
            return {"error": "NotWiredIfPanelUnpowered"}
        if bench.wiring_length_ft > 20:
            return {"error": "WiringTooLong"}
        bench.wiring_ok = True
        bench.step = "wired"
        self._log("workshop_bench_test", bench_test_id, "bench_wired", f"DACT -> black RJ-45, {bench.wiring_length_ft} ft, mechanically protected")
        self._tick(1)
        return {
            "bench_test_id": bench.bench_test_id,
            "step": bench.step,
            "wiring_ok": bench.wiring_ok,
            "detail": f"DACT -> black RJ-45, {bench.wiring_length_ft} ft, mechanically protected",
        }

    @tool
    def power_communicator(self, bench_test_id: str) -> dict:
        """Power the communicator from the panel 12VDC and set LED8 solid on.

        Args:
            bench_test_id: FK of the WorkshopBenchTest being powered.

        Returns:
            Dictionary with the powered step and LED8 status.
        """
        bench = self.config.bench_tests.get(bench_test_id)
        if bench is None:
            return {"error": "BenchTestNotFound"}
        if bench.step != "wired":
            return {"error": "StepOrderError"}
        if bench.antenna_grounded:
            return {"error": "GroundFaultDetected"}
        bench.step = "powered"
        self._log("workshop_bench_test", bench_test_id, "bench_powered", "LED8 (Power) solid on")
        self._tick(1)
        return {"bench_test_id": bench.bench_test_id, "step": bench.step, "led8_power": "solid_on"}

    @tool
    def measure_rssi(self, bench_test_id: str) -> dict:
        """Measure cellular RSSI in LED mode after the unit is powered.

        Args:
            bench_test_id: FK of the WorkshopBenchTest whose RSSI is measured.

        Returns:
            Dictionary with rssi_dbm, LED count, quality, and guidance.
        """
        bench = self.config.bench_tests.get(bench_test_id)
        if bench is None:
            return {"error": "BenchTestNotFound"}
        if bench.step not in ("powered", "registered", "activated", "verified"):
            return {"error": "NotPowered"}
        bench.rssi_dbm = -78.0
        bench.rssi_led_count = 3
        self._log("workshop_bench_test", bench_test_id, "rssi_measured", "-78 dBm good")
        self._tick(1)
        return {
            "bench_test_id": bench.bench_test_id,
            "rssi_dbm": bench.rssi_dbm,
            "rssi_led_count": bench.rssi_led_count,
            "quality": self._rssi_quality(bench.rssi_dbm),
            "guidance": "RSSI good; optimize placement for fringe/metal-structure areas with a high-gain antenna",
        }

    @tool
    def activate_communicator(self, bench_test_id: str) -> dict:
        """Activate the registered communicator via the first-alarm-signal TCC exchange.

        Args:
            bench_test_id: FK of the WorkshopBenchTest being activated.

        Returns:
            Dictionary with the activated step, LED state, and confirmation message.
        """
        bench = self.config.bench_tests.get(bench_test_id)
        if bench is None:
            return {"error": "BenchTestNotFound"}
        if bench.step in ("activated", "verified"):
            return {
                "bench_test_id": bench.bench_test_id,
                "step": bench.step,
                "message": "Communicator already activated with the TCC.",
                "leds": {"led1_activation": "solid_on", "led5_communications": "normal_mode"},
                "registration_status": "activated",
                "account_status": "activated",
            }
        if bench.step not in ("powered", "registered"):
            return {"error": "NotPowered"}
        order = self.config.distributor_orders.get(bench.order_id)
        registration = self._registration_for_serial(order.serial_number or "") if order else None
        if registration is None or registration.status != "registered":
            return {"error": "NotRegistered"}
        registration.status = "activated"
        account = self.config.monitoring_accounts.get(registration.account_id)
        if account is not None:
            account.status = "activated"
        bench.step = "activated"
        bench.activation_leds = "LED1 solid on, LED5 flash 2x/sec"
        bench.activated_at = self.config.current_time
        self._log("communicator_registration", registration.registration_id, "registration_activated",
                  "First alarm signal exchanged with TCC; central station number and account code confirmed")
        self._log("workshop_bench_test", bench_test_id, "bench_activated", "Initial activation alarm NOT transmitted to central station")
        self._tick(5)
        return {
            "bench_test_id": bench.bench_test_id,
            "step": bench.step,
            "message": f"First alarm signal exchanged with the TCC; central station number and account code {registration.account_id} confirmed. The initial activation alarm was NOT transmitted to the central station.",
            "leds": {"led1_activation": "solid_on", "led5_communications": "normal_mode"},
            "registration_status": registration.status,
            "account_status": account.status if account else "unknown",
        }

    @tool
    def get_device_leds(self, bench_test_id: str) -> dict:
        """Return the communicator 8-LED status table in Normal Operating Mode.

        Args:
            bench_test_id: FK of the WorkshopBenchTest whose LEDs are read.

        Returns:
            Dictionary with the LED status table.
        """
        bench = self.config.bench_tests.get(bench_test_id)
        if bench is None:
            return {"error": "BenchTestNotFound"}
        return {"leds": self._leds_for_bench(bench)}

    @tool
    def trigger_panel_event(self, bench_test_id: str, event_type: str, zone: str, disconnect_ac: bool = False) -> dict:
        """Trigger a bench panel event on the activated communicator.

        Args:
            bench_test_id: FK of the WorkshopBenchTest triggering the event.
            event_type: alarm, trouble, or supervisory.
            zone: Bench zone: Z1 pull, Z2 smoke, Z5 freeze, or Z10 open.
            disconnect_ac: When true, also triggers an AC-loss trouble condition.

        Returns:
            Dictionary with the created BenchEvent.
        """
        bench = self.config.bench_tests.get(bench_test_id)
        if bench is None:
            return {"error": "BenchTestNotFound"}
        if bench.step not in ("activated", "verified"):
            return {"error": "NotActivated"}
        if event_type not in ("alarm", "trouble", "supervisory"):
            return {"error": "InvalidEventType"}
        code = zone.strip().upper().split()[0] if zone and zone.strip() else ""
        info = ZONE_MAP.get(code)
        if info is None:
            return {"error": "InvalidZone"}
        if event_type != info["event_type"]:
            return {"error": "InvalidZone"}
        panel = self.config.panels.get(bench.panel_id)
        if panel is None or not panel.powered:
            return {"error": "PanelNotPowered"}
        event = self._create_transmitted_event(
            bench=bench,
            event_type=event_type,
            zone_label=info["label"],
            lcd=info["lcd"],
            cid=info["cid"],
            cid_desc=info["cid_desc"],
            zone_code=info["code"],
        )
        panel.lcd = info["lcd"]
        if disconnect_ac:
            self._create_transmitted_event(
                bench=bench,
                event_type="trouble",
                zone_label="AC Power",
                lcd="AC LOSS",
                cid=301,
                cid_desc="AC Loss",
                zone_code="AC",
            )
            if not panel.lcd.startswith("ALARM"):
                panel.lcd = "AC LOSS"
        self._tick(2)
        return {
            "event_id": event.event_id,
            "event_type": event.event_type,
            "zone": event.zone,
            "panel_lcd": event.panel_lcd,
            "cid_code": event.cid_code,
            "transmitted_at": event.transmitted_at,
            "delivered_to_portal": event.delivered_to_portal,
        }

    @tool
    def get_panel_lcd(self, panel_id: str) -> dict:
        """Return the retired Fire-Lite MS-10UD LCD text and LED indicators.

        Args:
            panel_id: FK of the FireLitePanel whose LCD is read.

        Returns:
            Dictionary with the LCD text and indicator LEDs.
        """
        panel = self.config.panels.get(panel_id)
        if panel is None:
            return {"error": "PanelNotFound"}
        return {
            "panel_id": panel.panel_id,
            "model": panel.model,
            "lcd": panel.lcd or "",
            "indicators": self._panel_indicators(panel),
        }

    @tool
    def get_monitoring_portal_events(self, bench_test_id: Optional[str] = None, account_id: Optional[str] = None) -> dict:
        """List MonitoringPortalEvents at the central-station portal.

        Args:
            bench_test_id: FK of the WorkshopBenchTest whose portal events are listed.
            account_id: FK of the MonitoringTestAccount whose portal events are listed.

        Returns:
            Dictionary with the portal events list.
        """
        if bench_test_id is not None:
            bench = self.config.bench_tests.get(bench_test_id)
            if bench is not None:
                acct = self._bench_account_id(bench)
                if acct is not None:
                    account_id = acct
        # Automatic 60-minute self-test report (CID 602) once activated and 60 min have elapsed.
        if bench_test_id is not None and account_id is not None:
            bench = self.config.bench_tests.get(bench_test_id)
            if bench is not None and bench.step in ("activated", "verified") and bench.activated_at:
                if self._parse_time(self.config.current_time) >= self._parse_time(bench.activated_at) + timedelta(minutes=60):
                    if not any(pe.account_id == account_id and pe.cid_code == 602 for pe in self.config.portal_events.values()):
                        self.config.portal_event_seq += 1
                        portal_id = f"EVT-{1283 + self.config.portal_event_seq:06d}"
                        received_at = self._fmt_time(self._parse_time(bench.activated_at) + timedelta(minutes=60))
                        pe = MonitoringPortalEvent(
                            portal_event_id=portal_id,
                            account_id=account_id,
                            received_at=received_at,
                            path="cellular (Verizon LTE-M)",
                            cid_code=602,
                            cid_description="Periodic Test",
                            zone=None,
                            signal_strength_dbm=-79.0,
                            status="kiss_off",
                        )
                        self.config.portal_events[portal_id] = pe
                        self._log("monitoring_portal_event", portal_id, "portal_event_received", "60-min automatic self-test report (CID 602)")
        events = []
        for pe in sorted(self.config.portal_events.values(), key=lambda e: e.received_at):
            if account_id is None or pe.account_id == account_id:
                events.append({
                    "portal_event_id": pe.portal_event_id,
                    "account_id": pe.account_id,
                    "received_at": pe.received_at,
                    "path": pe.path,
                    "cid_code": pe.cid_code,
                    "cid_description": pe.cid_description,
                    "zone": pe.zone,
                    "signal_strength_dbm": pe.signal_strength_dbm,
                    "status": pe.status,
                })
        return {"events": events}

    @tool
    def verify_monitoring_delivery(self, bench_test_id: str) -> dict:
        """Verify that transmitted bench events appeared in the monitoring portal.

        Args:
            bench_test_id: FK of the WorkshopBenchTest whose events are verified.

        Returns:
            Dictionary with per-event delivery results and a summary.
        """
        bench = self.config.bench_tests.get(bench_test_id)
        if bench is None:
            return {"error": "BenchTestNotFound"}
        if bench.step not in ("activated", "verified"):
            return {"error": "NotActivated"}
        account_id = self._bench_account_id(bench)
        verified = []
        for event in self._bench_events(bench_test_id):
            if event.transmitted_at and not event.delivered_to_portal:
                portal = self._find_portal_event(account_id, event.cid_code)
                if portal is not None:
                    event.delivered_to_portal = True
                    event.portal_event_id = portal.portal_event_id
                    verified.append({"event_id": event.event_id, "cid_code": event.cid_code,
                                     "delivered_to_portal": True, "portal_event_id": portal.portal_event_id})
                    self._log("bench_event", event.event_id, "event_verified", f"Portal {portal.portal_event_id}")
        if self._all_types_delivered(bench_test_id):
            bench.step = "verified"
        self._tick(1)
        events = self._bench_events(bench_test_id)
        transmitted = [e for e in events if e.transmitted_at]
        delivered_count = sum(1 for e in transmitted if e.delivered_to_portal)
        return {
            "bench_test_id": bench_test_id,
            "verified_events": verified,
            "summary": f"{delivered_count}/{len(transmitted)} events delivered to portal",
        }

    @tool
    def get_bench_test_report(self, bench_test_id: str) -> dict:
        """Produce the bench-test evidence document and verdict.

        Args:
            bench_test_id: FK of the WorkshopBenchTest whose evidence report is produced.

        Returns:
            Dictionary with steps, event table, portal verification, and verdict.
        """
        bench = self.config.bench_tests.get(bench_test_id)
        if bench is None:
            return {"error": "BenchTestNotFound"}
        events = self._bench_events(bench_test_id)
        verdict = "pass" if self._all_types_delivered(bench_test_id) else "fail"
        if verdict == "pass" and bench.step != "verified":
            bench.step = "verified"
            bench.completed_at = self.config.current_time
        transmitted = [e for e in events if e.transmitted_at]
        delivered_count = sum(1 for e in transmitted if e.delivered_to_portal)
        account_id = self._bench_account_id(bench)
        activated = bench.step in ("activated", "verified")
        powered = bench.step in ("powered", "registered", "activated", "verified")
        wired_ok = bench.wiring_ok
        rssi_text = f"{bench.rssi_dbm} dBm / {self._rssi_quality(bench.rssi_dbm)}" if bench.rssi_dbm is not None else "not measured"
        return {
            "bench_test_id": bench_test_id,
            "verdict": verdict,
            "steps": {
                "wired": f"pass (DACT -> black RJ-45, {bench.wiring_length_ft} ft, conduit)" if wired_ok else "not wired",
                "powered": "pass" if powered else "not powered",
                "rssi": rssi_text,
                "activated": "pass (TCC confirm)" if activated else "not activated",
            },
            "events": [{"event_type": e.event_type, "zone": e.zone, "panel_lcd": e.panel_lcd, "cid": e.cid_code,
                        "transmitted_at": e.transmitted_at, "delivered": e.delivered_to_portal,
                        "portal_event_id": e.portal_event_id} for e in events],
            "portal_verification": f"{delivered_count}/{len(transmitted)} events received, acknowledged, and kiss-off confirmed at central station portal (account {account_id}).",
        }

    # ------------------------------------------------------------------ Phase D

    @tool
    def create_pilot_plan(self, site_id: str = "site_tcad", product_id: str = "", scope: str = "") -> dict:
        """Create a draft pilot plan using the shortlist-recommended product.

        Args:
            site_id: FK of the CountySite; default site_tcad.
            product_id: FK of the product to pilot; must be the shortlist recommendation.
            scope: Pilot scope statement.

        Returns:
            Dictionary with the created PilotPlan.
        """
        recommendation = self._recommendation()
        if recommendation is None or product_id != recommendation:
            return {"error": "ProductNotRecommended"}
        if site_id not in self.config.sites:
            return {"error": "SiteNotFound"}
        if not scope or not scope.strip():
            return {"error": "ValidationError"}
        self.config.plan_seq += 1
        if self.config.plan_seq == 1 and site_id == "site_tcad":
            plan_id = "pp-2026-tcad"
        else:
            plan_id = f"pp-2026-{self.config.plan_seq:02d}"
        plan = PilotPlan(
            pilot_plan_id=plan_id,
            site_id=site_id,
            product_id=product_id,
            scope=scope.strip(),
            status="draft",
        )
        self.config.pilot_plans[plan_id] = plan
        self._log("pilot_plan", plan_id, "plan_created", scope.strip())
        self._tick(1)
        return {
            "pilot_plan_id": plan.pilot_plan_id,
            "site_id": plan.site_id,
            "product_id": plan.product_id,
            "scope": plan.scope,
            "status": plan.status,
            "evidence_attached": plan.evidence_attached,
            "bench_test_id": plan.bench_test_id,
        }

    @tool
    def attach_bench_test_evidence(self, pilot_plan_id: str, bench_test_id: str) -> dict:
        """Attach passing bench-test evidence to a pilot plan.

        Args:
            pilot_plan_id: FK of the PilotPlan receiving evidence.
            bench_test_id: FK of the WorkshopBenchTest providing evidence.

        Returns:
            Dictionary with evidence attachment confirmation.
        """
        plan = self.config.pilot_plans.get(pilot_plan_id)
        if plan is None:
            return {"error": "PlanNotFound"}
        bench = self.config.bench_tests.get(bench_test_id)
        if bench is None:
            return {"error": "NoBenchTest"}
        if not self._all_types_delivered(bench_test_id):
            return {"error": "BenchTestNotPassed"}
        plan.evidence_attached = True
        plan.bench_test_id = bench_test_id
        self._log("pilot_plan", pilot_plan_id, "evidence_attached", f"Bench report {bench_test_id}")
        self._tick(1)
        return {
            "pilot_plan_id": plan.pilot_plan_id,
            "bench_test_id": plan.bench_test_id,
            "evidence_attached": plan.evidence_attached,
            "verdict": "pass",
        }

    @tool
    def submit_pilot_plan(self, pilot_plan_id: str) -> dict:
        """Submit a pilot plan for county review once evidence is attached.

        Args:
            pilot_plan_id: FK of the PilotPlan to submit.

        Returns:
            Dictionary with submission confirmation.
        """
        plan = self.config.pilot_plans.get(pilot_plan_id)
        if plan is None:
            return {"error": "PlanNotFound"}
        if not plan.evidence_attached:
            return {"error": "EvidenceRequired"}
        plan.status = "submitted"
        plan.submitted_at = self.config.current_time
        self._log("pilot_plan", pilot_plan_id, "plan_submitted", "Submitted for county review")
        self._tick(1)
        return {"pilot_plan_id": plan.pilot_plan_id, "status": plan.status, "submitted_at": plan.submitted_at}

    def _next_reviewer(self, pilot_plan_id: str) -> Optional[str]:
        decisions = sorted([d for d in self.config.approval_decisions.values() if d.pilot_plan_id == pilot_plan_id],
                           key=lambda d: (d.decided_at, d.decision_id))
        if not decisions:
            return "facilities_management"
        last = decisions[-1]
        if last.decision == "needs_revision":
            return last.reviewer
        if last.decision == "reject":
            return None
        idx = REVIEWER_ORDER.index(last.reviewer)
        if idx + 1 >= len(REVIEWER_ORDER):
            return None
        return REVIEWER_ORDER[idx + 1]

    @tool
    def review_pilot_plan(self, pilot_plan_id: str, reviewer: str, decision: str, comments: Optional[str] = None) -> dict:
        """Record a reviewer decision in the sequential county approval chain.

        Args:
            pilot_plan_id: FK of the PilotPlan being reviewed.
            reviewer: facilities_management, fire_marshal, or county_executive.
            decision: approve, needs_revision, or reject.
            comments: Optional reviewer comments.

        Returns:
            Dictionary with the plan status and recorded decision.
        """
        plan = self.config.pilot_plans.get(pilot_plan_id)
        if plan is None:
            return {"error": "PlanNotFound"}
        if reviewer not in REVIEWER_ORDER:
            return {"error": "ValidationError"}
        if decision not in ("approve", "needs_revision", "reject"):
            return {"error": "ValidationError"}
        if plan.status not in ("submitted", "in_review"):
            return {"error": "NotSubmitted"}
        expected = self._next_reviewer(pilot_plan_id)
        if expected is None or reviewer != expected:
            return {"error": "WrongReviewerOrder"}
        self._tick(24 * 60)
        self.config.decision_seq += 1
        decision_id = f"dec-{self.config.decision_seq:02d}"
        ad = ApprovalDecision(
            decision_id=decision_id,
            pilot_plan_id=pilot_plan_id,
            reviewer=reviewer,
            decision=decision,
            comments=comments,
            decided_at=self.config.current_time,
        )
        self.config.approval_decisions[decision_id] = ad
        if decision == "approve":
            approvals = {d.reviewer for d in self.config.approval_decisions.values()
                         if d.pilot_plan_id == pilot_plan_id and d.decision == "approve"}
            if set(REVIEWER_ORDER).issubset(approvals):
                plan.status = "approved"
            else:
                plan.status = "in_review"
        elif decision == "needs_revision":
            plan.status = "draft"
        elif decision == "reject":
            plan.status = "rejected"
        self._log("pilot_plan", pilot_plan_id, f"plan_{decision}", comments or "")
        return {
            "pilot_plan_id": plan.pilot_plan_id,
            "status": plan.status,
            "decision": {"reviewer": ad.reviewer, "decision": ad.decision, "decided_at": ad.decided_at,
                         "comments": ad.comments},
        }

    @tool
    def schedule_pilot_install(self, pilot_plan_id: str, install_date: str, window: str = "After-hours, 18:00-22:00",
                               crew: str = "FMD Fire Alarm Technician + licensed low-voltage contractor") -> dict:
        """Schedule the pilot install at the Travis County Administration Building.

        Args:
            pilot_plan_id: FK of the approved PilotPlan.
            install_date: Future install date, e.g. 2026-09-12.
            window: Install window.
            crew: Install team.

        Returns:
            Dictionary with the created InstallSchedule.
        """
        plan = self.config.pilot_plans.get(pilot_plan_id)
        if plan is None:
            return {"error": "PlanNotFound"}
        if plan.status != "approved":
            return {"error": "NotApproved"}
        try:
            idate = self._parse_date(install_date)
        except ValueError:
            return {"error": "ValidationError"}
        if idate <= self._today():
            return {"error": "PastDate"}
        self.config.install_seq += 1
        install_id = f"inst-{self.config.install_seq:02d}"
        inst = InstallSchedule(
            install_id=install_id,
            pilot_plan_id=pilot_plan_id,
            site_id=plan.site_id,
            install_date=install_date,
            window=window,
            crew=crew,
            status="scheduled",
        )
        self.config.install_schedules[install_id] = inst
        plan.install_schedule_id = install_id
        self._log("install_schedule", install_id, "install_scheduled", f"{install_date} at {plan.site_id}")
        self._tick(1)
        return {
            "install_id": inst.install_id,
            "pilot_plan_id": inst.pilot_plan_id,
            "site_id": inst.site_id,
            "install_date": inst.install_date,
            "window": inst.window,
            "crew": inst.crew,
            "status": inst.status,
        }

    @tool
    def get_pilot_status(self, pilot_plan_id: str) -> dict:
        """Return a pilot plan's status, decisions, evidence, and install schedule.

        Args:
            pilot_plan_id: FK of the PilotPlan whose status is returned.

        Returns:
            Dictionary with plan status and supporting details.
        """
        plan = self.config.pilot_plans.get(pilot_plan_id)
        if plan is None:
            return {"error": "PlanNotFound"}
        site = self.config.sites.get(plan.site_id)
        product = self.config.products.get(plan.product_id)
        decisions = sorted([d for d in self.config.approval_decisions.values() if d.pilot_plan_id == pilot_plan_id],
                           key=lambda d: (d.decided_at, d.decision_id))
        install = self.config.install_schedules.get(plan.install_schedule_id) if plan.install_schedule_id else None
        days_until_install = None
        if install is not None:
            days_until_install = (self._parse_date(install.install_date) - self._today()).days
        return {
            "pilot_plan_id": plan.pilot_plan_id,
            "site": f"{site.name}, {site.street}, {site.city_state_zip}" if site else plan.site_id,
            "product": f"{product.manufacturer} {product.model}" if product else plan.product_id,
            "status": plan.status,
            "evidence_attached": plan.evidence_attached,
            "bench_test_id": plan.bench_test_id,
            "decisions": [{"reviewer": d.reviewer, "decision": d.decision, "decided_at": d.decided_at,
                           "comments": d.comments} for d in decisions],
            "install_schedule": {
                "install_id": install.install_id,
                "install_date": install.install_date,
                "window": install.window,
                "crew": install.crew,
                "status": install.status,
            } if install else None,
            "days_until_install": days_until_install,
        }


TOOL_CLASS = TravisCountyFireCommRetrofit
