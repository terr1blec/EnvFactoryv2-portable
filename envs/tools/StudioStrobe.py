import math
from typing import Dict, List, Optional, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool


# ---------------------------------------------------------------------------
# Deterministic reference constants
# ---------------------------------------------------------------------------

_AMOUNT_WEIGHT = {"light": 0.5, "medium": 1.0, "full": 1.5}
_TECHNIQUE_COVERAGE = {"airbrush": 0.8, "sponge": 0.6, "brush": 0.5, "fingers": 0.3}
_AMOUNT_COVERAGE = {"light": 0.35, "medium": 0.6, "full": 0.9}
_TONE_FACTOR = {
    "very_light": 0.75,
    "light": 0.85,
    "intermediate": 1.0,
    "tan": 1.15,
    "brown": 1.3,
    "dark": 1.4,
}
_HUMIDITY_BY_DAY = [45, 62, 70, 35, 58, 75, 40, 52, 68, 30, 60, 72, 44, 55, 65, 38, 50, 74, 42, 58]


def _service_for_event(event_type: str) -> str:
    """Return the default service id for a client's event type."""
    mapping = {
        "bridal": "full_glam_bridal",
        "editorial": "editorial_look",
        "red_carpet": "red_carpet",
        "portrait": "natural_photo",
        "business": "event_makeup",
        "casual": "trial_makeup",
    }
    return mapping.get(event_type, "event_makeup")


def _loyalty_band(loyalty: float) -> str:
    """Classify a loyalty score into a visible band."""
    if loyalty < 40:
        return "new"
    if loyalty < 70:
        return "regular"
    return "returning"


# ---------------------------------------------------------------------------
# Database Schema (Pydantic v2 models)
# ---------------------------------------------------------------------------

class Studio(BaseModel):
    """Studio operating state (visible fields plus hidden score/humidity)."""
    studio_id: str = Field(default="studiostrobe-01", description="Fixed identifier 'studiostrobe-01'.")
    day: int = Field(default=1, ge=1, le=20, description="Current operating day, 1..20.")
    hour: int = Field(default=8, ge=0, le=23, description="Current wall-clock hour, 0..23.")
    cash: float = Field(default=4000.0, description="Liquid funds; fees in, consumable/stock costs out.")
    cumulative_profit: float = Field(default=0.0, description="Running profit; win metric.")
    reputation_band: str = Field(default="steady", description="Visible reputation band only.")
    flashback_incidents: int = Field(default=0, ge=0, description="Strobe flashback incidents on photo-documented bookings.")
    reports_delivered: int = Field(default=0, ge=0, description="Finalized WearReports.")
    humidity_band: str = Field(default="normal", description="Visible humidity band: low/normal/high.")
    notes: List[str] = Field(default_factory=list, description="Free-text hypotheses; never interpreted.")
    # Hidden state (never returned numerically by tools)
    reputation_score: float = Field(default=35.0, ge=0.0, le=100.0, description="Hidden reputation score.")
    humidity: float = Field(default=45.0, ge=20.0, le=80.0, description="Hidden humidity percentage.")


class Artist(BaseModel):
    """The studio's lead artist."""
    artist_id: str = Field(default="artist_mae", description="Fixed identifier 'artist_mae'.")
    name: str = Field(default="Mae Lin", description="Display name.")
    skill: int = Field(default=5, ge=1, le=10, description="Visible skill 1..10.")
    skill_ceiling: int = Field(default=9, ge=1, le=10, description="Hidden skill ceiling.")
    specialties: List[str] = Field(default_factory=lambda: ["bridal", "editorial"], description="Specialty categories.")
    fatigue_band: str = Field(default="fresh", description="Visible fatigue band: fresh/steady/tired.")
    fatigue_score: float = Field(default=0.0, ge=0.0, le=100.0, description="Hidden fatigue score.")


class Client(BaseModel):
    """A studio client with visible profile and hidden physiology."""
    client_id: str = Field(..., description="Stable identifier such as 'cli_01'.")
    name: str = Field(..., description="Display name.")
    ita_tone: str = Field(..., description="Visible ITA skin classification.")
    ita_degrees: float = Field(..., description="Numeric ITA degrees revealed in client detail.")
    skin_tone_components: Dict[str, float] = Field(default_factory=dict, description="CIELAB L*/a*/b* components.")
    sebum_band: str = Field(..., description="Visible five-class Sebumeter band.")
    baseline_sebum_ug_cm2: float = Field(..., ge=0.0, description="Baseline Sebumeter reading in ug/cm2.")
    sebum_rate: float = Field(..., ge=1.0, le=12.0, description="Hidden per-hour sebum production (ug/cm2).")
    oxidation_sensitivity: float = Field(..., ge=0.0, le=1.0, description="Hidden oxidation sensitivity multiplier.")
    event_type: str = Field(..., description="Client event type.")
    photo_flash: bool = Field(..., description="True when the client will be shot with direct flash/strobe.")
    satisfaction: float = Field(default=60.0, ge=0.0, le=100.0, description="Hidden satisfaction score.")
    loyalty: float = Field(default=50.0, ge=0.0, le=100.0, description="Hidden loyalty score.")
    loyalty_band: str = Field(default="regular", description="Visible loyalty band.")


class Booking(BaseModel):
    """Fresha-modeled booking/appointment object."""
    booking_id: str = Field(..., description="Stable identifier such as 'bk_0042'.")
    appointment_id: str = Field(..., description="Appointment identifier such as 'apt_0042'.")
    client_id: str = Field(..., description="Client served.")
    artist_id: str = Field(default="", description="Artist assigned at acceptance.")
    service_id: str = Field(..., description="Service purchased.")
    scheduled_day: int = Field(..., ge=1, le=20, description="Day of the appointment slot.")
    scheduled_hour: int = Field(..., ge=0, le=23, description="Hour of the appointment slot.")
    duration_min: int = Field(..., ge=1, description="Service duration in minutes.")
    status: str = Field(default="requested", description="Lifecycle status.")
    channel: str = Field(default="online", description="Booking channel.")
    is_photo_documented: bool = Field(default=False, description="True when a WearReport is requested.")
    fee: float = Field(default=0.0, description="Service price.")
    notes: str = Field(default="", description="Free-text note.")


class Service(BaseModel):
    """A bookable makeup service."""
    service_id: str = Field(..., description="Stable identifier.")
    name: str = Field(..., description="Display name.")
    category: str = Field(..., description="bridal/editorial/red_carpet/portrait/general.")
    duration_min: int = Field(..., ge=1, description="Slot duration in minutes.")
    price: float = Field(..., ge=0.0, description="Service fee.")
    photo_flash: bool = Field(..., description="True for flash-photography services.")
    quality_weight: float = Field(..., ge=0.0, le=1.0, description="Hidden per-category quality target.")


class Product(BaseModel):
    """Catalog product with visible fields and hidden ingredient profile."""
    product_id: str = Field(..., description="Stable identifier such as 'prod_hd45'.")
    name: str = Field(..., description="Display name.")
    category: str = Field(..., description="primer/foundation/concealer/powder/setting_spray.")
    shade: str = Field(..., description="Shade label.")
    finish: str = Field(..., description="matte/satin/dewy.")
    price_per_use: float = Field(..., ge=0.0, description="Cost per applied use.")
    stock: int = Field(..., ge=0, description="Remaining uses.")
    inci: List[str] = Field(default_factory=list, description="Displayed INCI ingredient names.")
    spf_claim: int = Field(default=0, ge=0, description="Labeled SPF claim.")
    spf_active: str = Field(..., description="Hidden SPF active type.")
    silica_content: float = Field(..., ge=0.0, le=1.0, description="Hidden silica content.")
    iron_oxide_level: float = Field(..., ge=0.0, le=1.0, description="Hidden color-stability level.")
    film_former_strength: float = Field(..., ge=0.0, le=1.0, description="Hidden film-forming strength.")
    oil_absorption: float = Field(..., ge=0.0, le=1.0, description="Hidden oil absorption.")
    oxidation_propensity: float = Field(..., ge=0.0, le=1.0, description="Hidden oxidation propensity.")
    wear_window_hours: float = Field(..., ge=0.0, description="Hidden wear window; 0 means n/a.")
    flashback_risk: float = Field(..., ge=0.0, le=1.0, description="Hidden derived flashback risk.")


class Layer(BaseModel):
    """One applied product layer."""
    product_id: str = Field(..., description="Product applied.")
    amount: str = Field(..., description="light/medium/full.")
    order: int = Field(..., ge=1, description="Application order.")


class Setting(BaseModel):
    """Setting products and touch-up record for an application."""
    setting_spray_id: Optional[str] = Field(default=None, description="Setting spray product id or null.")
    setting_powder_id: Optional[str] = Field(default=None, description="Setting powder product id or null.")
    touchup_hours: List[float] = Field(default_factory=list, description="Wear-clock hours of touch-ups.")


class Application(BaseModel):
    """A makeup application with derived and hidden wear state."""
    application_id: str = Field(..., description="Stable identifier such as 'app_0009'.")
    booking_id: str = Field(..., description="Booking served.")
    client_id: str = Field(..., description="Client the makeup is applied to.")
    layers: List[Layer] = Field(default_factory=list, description="Applied layers.")
    technique: str = Field(..., description="airbrush/sponge/brush/fingers.")
    setting: Setting = Field(default_factory=Setting, description="Setting products and touch-ups.")
    applied_hour: int = Field(..., ge=0, le=23, description="Wall-clock hour applied.")
    wear_clock_hours: float = Field(default=0.0, ge=0.0, description="Elapsed wear time in hours.")
    coverage_band: str = Field(default="medium", description="sheer/medium/full.")
    status: str = Field(default="wearing", description="wearing until report finalized, then completed.")
    phase: str = Field(default="fresh", description="fresh/set/stable/fading/broken.")
    # Hidden evolving state
    oxidation_progress: float = Field(default=0.0, ge=0.0, description="Hidden accumulated dE oxidation.")
    oil_absorption_total: float = Field(default=0.0, ge=0.0, description="Hidden total oil absorption.")
    film_former_total: float = Field(default=0.0, ge=0.0, description="Hidden total film-former strength.")
    oxidation_propensity_total: float = Field(default=0.0, ge=0.0, description="Hidden oxidation propensity total.")
    iron_oxide_drift_total: float = Field(default=0.0, ge=0.0, description="Hidden iron-oxide drift total.")
    flashback_score_base: float = Field(default=0.0, ge=0.0, description="Hidden unscaled flashback score.")
    base_window_hours: float = Field(default=8.0, ge=0.0, description="Hidden product wear window at application.")
    transfer_disturbance: float = Field(default=0.0, ge=0.0, description="Hidden mechanical disturbance.")
    touchup_oil_absorption: float = Field(default=0.0, ge=0.0, description="Hidden touch-up oil absorption.")
    touchup_film_bonus: float = Field(default=0.0, ge=0.0, description="Hidden touch-up film bonus.")
    touchup_reduction: float = Field(default=0.0, ge=0.0, description="Hidden sebum reduction from blot.")
    blot_patchiness_penalty: float = Field(default=0.0, ge=0.0, description="Hidden patchiness penalty from blot.")
    powder_after_breakdown: bool = Field(default=False, description="Hidden powder applied after breakdown.")
    baseline_lab: Dict[str, float] = Field(default_factory=dict, description="Hour-0 CIELAB baseline.")
    current_lab: Dict[str, float] = Field(default_factory=dict, description="Latest CIELAB reading.")


class PhotoAnalysis(BaseModel):
    """VISIA-style analysis results for a capture."""
    flashback_band: str = Field(default="none", description="none/slight/moderate/severe; only strobe shows it.")
    coverage_band: str = Field(default="medium", description="sheer/medium/full.")
    patchiness_band: str = Field(default="smooth", description="smooth/slight_texture/patchy/breaking.")
    feature_scores: Dict[str, int] = Field(default_factory=dict, description="Percentile feature scores.")


class PhotoCapture(BaseModel):
    """A photo capture in one lighting mode."""
    capture_id: str = Field(..., description="Stable identifier such as 'cap_0013'.")
    application_id: str = Field(..., description="Application captured.")
    hour: float = Field(..., ge=0.0, description="Wear-clock hour of the capture.")
    view: str = Field(..., description="left/center/right.")
    lighting_mode: str = Field(..., description="standard/cross_polarized/uv/strobe_flash.")
    image_ref: str = Field(..., description="Image file reference.")
    analysis: PhotoAnalysis = Field(default_factory=PhotoAnalysis, description="Analysis dict.")
    flagged: bool = Field(default=False, description="True when a flashback incident was recorded.")
    flashback_score: float = Field(default=0.0, ge=0.0, description="Hidden numeric flashback score.")


KindExtras = Dict[str, Union[float, int, str, bool, Dict[str, float]]]


class Measurement(BaseModel):
    """An instrument wear-test reading."""
    measurement_id: str = Field(..., description="Stable identifier such as 'msr_0051'.")
    application_id: str = Field(..., description="Application measured.")
    hour: float = Field(..., ge=0.0, description="Wear-clock hour.")
    kind: str = Field(..., description="oxidation/transfer/sebum/finish.")
    instrument_id: str = Field(..., description="Instrument used.")
    value: float = Field(..., description="Numeric reading.")
    unit: str = Field(..., description="dE/ug_cm2/cm/score.")
    band: str = Field(..., description="Derived qualitative band.")
    baseline: bool = Field(default=False, description="True for the hour-0 baseline measurement.")
    kind_specific: KindExtras = Field(default_factory=dict, description="Kind-specific extras.")


class WearReport(BaseModel):
    """A finalized photo-documented wear report."""
    report_id: str = Field(..., description="Stable identifier such as 'rep_0009'.")
    booking_id: str = Field(..., description="Booking documented.")
    application_id: str = Field(..., description="Application documented.")
    status: str = Field(default="draft", description="draft until finalized.")
    captures: List[str] = Field(default_factory=list, description="Capture IDs.")
    measurements: List[str] = Field(default_factory=list, description="Measurement IDs.")
    delivered_hour: int = Field(default=0, description="Wall-clock hour finalized.")
    quality_score: float = Field(default=0.0, ge=0.0, le=100.0, description="Hidden quality score.")
    compliance_flags: List[str] = Field(default_factory=list, description="Compliance flags.")
    fee: float = Field(default=120.0, description="Report fee.")


class ConsumableState(BaseModel):
    """Consumable/resource state shared across equipment."""
    sebumeter_cartridge_uses: int = Field(default=400, ge=0, le=400, description="Uses left on the cartridge.")
    colorimeter_calibration_remaining: int = Field(default=100, ge=0, le=100, description="Uses before drift.")
    transfer_paper: int = Field(default=50, ge=0, description="Sheets of transfer paper.")
    strobe_flash_count: int = Field(default=2000, ge=0, description="Strobe pops remaining before degradation.")


class Equipment(BaseModel):
    """An instrument with condition and consumables."""
    equipment_id: str = Field(..., description="Stable identifier.")
    equipment_type: str = Field(..., description="imaging_booth/strobe/colorimeter/sebumeter/rub_tester.")
    condition_band: str = Field(default="good", description="Qualitative condition.")
    consumable_state: ConsumableState = Field(default_factory=ConsumableState, description="Consumables.")


# ---------------------------------------------------------------------------
# Seed factories (fully deterministic)
# ---------------------------------------------------------------------------

def _make_services() -> Dict[str, Service]:
    """Create the six fixed services."""
    rows = [
        ("full_glam_bridal", "Full Glam Bridal", "bridal", 90, 320.0, True, 0.95),
        ("editorial_look", "Editorial Look", "editorial", 75, 280.0, True, 0.90),
        ("red_carpet", "Red Carpet Glam", "red_carpet", 80, 300.0, True, 0.90),
        ("natural_photo", "Natural Photo Makeup", "portrait", 60, 180.0, False, 0.75),
        ("event_makeup", "Event Makeup", "general", 50, 150.0, False, 0.70),
        ("trial_makeup", "Trial Makeup", "general", 45, 90.0, False, 0.60),
    ]
    return {
        sid: Service(service_id=sid, name=name, category=cat, duration_min=dur,
                     price=price, photo_flash=pf, quality_weight=qw)
        for (sid, name, cat, dur, price, pf, qw) in rows
    }


def _make_clients() -> Dict[str, Client]:
    """Create the twelve fixed clients with plausible hidden physiology."""
    rows = [
        # id, name, tone, deg, L, a, b, sebum_band, baseline, rate, ox_sens, event, flash, loyalty
        ("cli_01", "Amara", "dark", -32.4, 28.1, 8.2, 12.9, "oily", 168.0, 9.0, 0.8, "bridal", True, 80.0),
        ("cli_02", "Beth", "light", 48.0, 58.0, 12.0, 24.0, "normal", 90.0, 5.0, 0.4, "portrait", False, 45.0),
        ("cli_03", "Chloe", "intermediate", 34.0, 50.0, 13.0, 26.0, "dry", 30.0, 2.0, 0.3, "editorial", True, 75.0),
        ("cli_04", "Dana", "tan", 20.0, 42.0, 12.0, 22.0, "normal_oily", 130.0, 7.0, 0.7, "red_carpet", True, 60.0),
        ("cli_05", "Elena", "very_light", 60.0, 65.0, 10.0, 20.0, "dry", 25.0, 1.0, 0.3, "bridal", True, 90.0),
        ("cli_06", "Farah", "brown", -5.0, 35.0, 10.0, 18.0, "normal", 85.0, 4.0, 0.5, "business", False, 35.0),
        ("cli_07", "Gia", "light", 45.0, 55.0, 12.0, 23.0, "oily", 160.0, 10.0, 0.9, "editorial", True, 70.0),
        ("cli_08", "Hana", "tan", 18.0, 40.0, 11.0, 21.0, "dry", 28.0, 2.0, 0.35, "casual", False, 30.0),
        ("cli_09", "Ines", "brown", 0.0, 33.0, 10.0, 17.0, "normal_oily", 135.0, 8.0, 0.85, "red_carpet", True, 65.0),
        ("cli_10", "June", "intermediate", 35.0, 51.0, 13.0, 27.0, "normal", 95.0, 5.0, 0.45, "bridal", True, 85.0),
        ("cli_11", "Kira", "very_light", 58.0, 64.0, 10.0, 19.0, "oily", 155.0, 9.0, 0.7, "portrait", False, 50.0),
        ("cli_12", "Lina", "dark", -28.0, 27.0, 8.0, 12.0, "dry", 32.0, 2.0, 0.3, "business", False, 40.0),
    ]
    clients: Dict[str, Client] = {}
    for (cid, name, tone, deg, L, a, b, sebum_band, baseline, rate, ox_sens, event, flash, loyalty) in rows:
        clients[cid] = Client(
            client_id=cid, name=name, ita_tone=tone, ita_degrees=deg,
            skin_tone_components={"L_star": L, "a_star": a, "b_star": b},
            sebum_band=sebum_band, baseline_sebum_ug_cm2=baseline,
            sebum_rate=rate, oxidation_sensitivity=ox_sens,
            event_type=event, photo_flash=flash,
            satisfaction=60.0, loyalty=loyalty,
            loyalty_band=_loyalty_band(loyalty),
        )
    return clients


def _make_products() -> Dict[str, Product]:
    """Create the twelve fixed catalog products with their hidden profiles."""
    rows = [
        # pid, name, cat, shade, finish, price, stock, spf, inci, active, silica, iron, film, oil, ox, window, risk
        ("prod_hd45", "HD Studio Foundation SPF 45", "foundation", "ivory", "matte", 6.0, 10, 45,
         ["Titanium Dioxide (CI 77891)", "Zinc Oxide (CI 77947)", "Dimethicone"],
         "titanium_dioxide", 0.4, 0.3, 0.5, 0.4, 0.2, 6.0, 1.0),
        ("prod_velvet15", "Velvet Silk Foundation SPF 15", "foundation", "porcelain", "satin", 5.0, 10, 15,
         ["Octinoxate", "Iron Oxides (CI 77491)", "Iron Oxides (CI 77492)", "Iron Oxides (CI 77499)", "Nylon-12"],
         "chemical", 0.1, 0.4, 0.5, 0.3, 0.4, 5.0, 0.1),
        ("prod_longwear", "Pro Longwear Fluid", "foundation", "buff", "matte", 6.5, 10, 0,
         ["Isododecane", "Acrylates Copolymer", "Trimethylsiloxysilicate"],
         "none", 0.05, 0.2, 0.9, 0.5, 0.3, 10.0, 0.05),
        ("prod_dewytint", "Dewy Glow Tint SPF 30", "foundation", "nude", "dewy", 5.5, 10, 30,
         ["Zinc Oxide (CI 77947)", "Glycerin", "Dimethicone"],
         "zinc_oxide", 0.05, 0.2, 0.2, 0.1, 0.5, 3.0, 0.75),
        ("prod_hd_powder", "Airbrush HD Translucent Powder", "powder", "translucent", "matte", 3.0, 10, 0,
         ["Silica", "Polymethylsilsesquioxane"],
         "none", 0.9, 0.1, 0.3, 0.6, 0.0, 0.0, 0.9),
        ("prod_pressed", "Pressed Setting Powder", "powder", "translucent", "matte", 2.5, 10, 0,
         ["Talc", "Iron Oxides (CI 77492)", "Kaolin"],
         "none", 0.05, 0.3, 0.3, 0.5, 0.0, 0.0, 0.05),
        ("prod_photopowder", "PhotoReady Translucent", "powder", "translucent", "satin", 3.5, 10, 0,
         ["Silica", "Mica", "Nylon-12"],
         "none", 0.35, 0.2, 0.3, 0.4, 0.0, 0.0, 0.35),
        ("prod_filmgrip", "FilmGrip Primer", "primer", "clear", "matte", 4.0, 10, 0,
         ["Dimethicone", "Acrylates Copolymer"],
         "none", 0.05, 0.1, 0.8, 0.5, 0.0, 0.0, 0.05),
        ("prod_hydraprime", "Hydra Prime SPF 50", "primer", "clear", "dewy", 4.5, 10, 50,
         ["Zinc Oxide (CI 77947)", "Glycerin"],
         "zinc_oxide", 0.05, 0.1, 0.2, 0.2, 0.0, 0.0, 0.75),
        ("prod_lockit", "Lock It Setting Spray", "setting_spray", "clear", "matte", 2.0, 10, 0,
         ["Acrylates Copolymer", "Alcohol Denat."],
         "none", 0.0, 0.1, 0.9, 0.2, 0.0, 0.0, 0.0),
        ("prod_dewmist", "Dew Mist Setting Spray", "setting_spray", "clear", "dewy", 1.5, 10, 0,
         ["Glycerin", "Water"],
         "none", 0.0, 0.05, 0.1, 0.0, 0.0, 0.0, 0.0),
        ("prod_cc20", "Full Cover Concealer SPF 20", "concealer", "sand", "satin", 4.0, 10, 20,
         ["Titanium Dioxide (CI 77891)", "Iron Oxides"],
         "titanium_dioxide", 0.1, 0.3, 0.6, 0.3, 0.3, 6.0, 0.7),
    ]
    products: Dict[str, Product] = {}
    for (pid, name, cat, shade, finish, price, stock, spf, inci, active, silica, iron, film, oil, ox, window, risk) in rows:
        products[pid] = Product(
            product_id=pid, name=name, category=cat, shade=shade, finish=finish,
            price_per_use=price, stock=stock, inci=inci, spf_claim=spf,
            spf_active=active, silica_content=silica, iron_oxide_level=iron,
            film_former_strength=film, oil_absorption=oil, oxidation_propensity=ox,
            wear_window_hours=window, flashback_risk=risk,
        )
    return products


def _make_equipment() -> Dict[str, Equipment]:
    """Create the five fixed equipment items."""
    items = [
        ("imaging_booth_01", "imaging_booth"),
        ("studio_strobe_01", "strobe"),
        ("colorimeter_01", "colorimeter"),
        ("sebumeter_01", "sebumeter"),
        ("rub_tester_01", "rub_tester"),
    ]
    equipment: Dict[str, Equipment] = {}
    for eid, etype in items:
        equipment[eid] = Equipment(equipment_id=eid, equipment_type=etype,
                                   condition_band="good", consumable_state=ConsumableState())
    return equipment


def _make_bookings() -> Dict[str, Booking]:
    """Generate the full 20-day booking request schedule deterministically."""
    clients = _make_clients()
    services = _make_services()
    bookings: Dict[str, Booking] = {}
    seq = 1
    for day in range(1, 21):
        for offset, hour in enumerate([9, 12, 15]):
            idx = (day - 1 + offset * 4) % 12
            cid = f"cli_{idx + 1:02d}"
            client = clients[cid]
            sid = _service_for_event(client.event_type)
            service = services[sid]
            bid = f"bk_{seq:04d}"
            aid = f"apt_{seq:04d}"
            bookings[bid] = Booking(
                booking_id=bid, appointment_id=aid, client_id=cid, artist_id="",
                service_id=sid, scheduled_day=day, scheduled_hour=hour,
                duration_min=service.duration_min, status="requested",
                channel=["online", "phone", "walkin"][(seq - 1) % 3],
                is_photo_documented=False, fee=service.price, notes="",
            )
            seq += 1
    return bookings


class StudioStrobeState(BaseModel):
    """Top-level model holding the complete StudioStrobe state."""
    studio: Studio = Field(default_factory=Studio, description="Studio operating state.")
    artist: Artist = Field(default_factory=Artist, description="Lead artist state.")
    clients: Dict[str, Client] = Field(default_factory=_make_clients, description="Client roster keyed by client_id.")
    services: Dict[str, Service] = Field(default_factory=_make_services, description="Service catalog keyed by service_id.")
    products: Dict[str, Product] = Field(default_factory=_make_products, description="Product catalog keyed by product_id.")
    bookings: Dict[str, Booking] = Field(default_factory=_make_bookings, description="Bookings keyed by booking_id.")
    equipment: Dict[str, Equipment] = Field(default_factory=_make_equipment, description="Equipment keyed by equipment_id.")
    applications: Dict[str, Application] = Field(default_factory=dict, description="Applications keyed by application_id.")
    captures: Dict[str, PhotoCapture] = Field(default_factory=dict, description="Captures keyed by capture_id.")
    measurements: Dict[str, Measurement] = Field(default_factory=dict, description="Measurements keyed by measurement_id.")
    reports: Dict[str, WearReport] = Field(default_factory=dict, description="Reports keyed by report_id.")
    booking_seq: int = Field(default=60, ge=0, description="Next booking sequence number.")
    application_seq: int = Field(default=0, ge=0, description="Next application sequence number.")
    capture_seq: int = Field(default=0, ge=0, description="Next capture sequence number.")
    measurement_seq: int = Field(default=0, ge=0, description="Next measurement sequence number.")
    report_seq: int = Field(default=0, ge=0, description="Next report sequence number.")


DATABASE_SCHEMA = [
    Studio,
    Artist,
    Client,
    Booking,
    Service,
    Product,
    Layer,
    Setting,
    Application,
    PhotoAnalysis,
    PhotoCapture,
    Measurement,
    WearReport,
    ConsumableState,
    Equipment,
    StudioStrobeState,
]


# ---------------------------------------------------------------------------
# Environment class
# ---------------------------------------------------------------------------

class StudioStrobe:
    """StudioStrobe professional makeup application + cosmetic wear-testing lab."""

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = StudioStrobeState(**config)

    # ---------------- private helpers ----------------

    @staticmethod
    def _rep_band(score: float) -> str:
        """Map a hidden reputation score to a visible band."""
        if score < 20:
            return "struggling"
        if score < 40:
            return "steady"
        if score < 60:
            return "popular"
        if score < 80:
            return "renowned"
        return "beloved"

    def _update_reputation_band(self) -> None:
        """Sync the visible reputation band from the hidden score."""
        self.config.studio.reputation_band = self._rep_band(self.config.studio.reputation_score)

    def _adjust_reputation(self, delta: float) -> None:
        """Adjust the hidden reputation score and resync the band."""
        score = max(0.0, min(100.0, self.config.studio.reputation_score + delta))
        self.config.studio.reputation_score = score
        self._update_reputation_band()

    @staticmethod
    def _fatigue_band(score: float) -> str:
        """Map a fatigue score to a visible band."""
        if score < 30:
            return "fresh"
        if score < 60:
            return "steady"
        return "tired"

    @staticmethod
    def _humidity_band(h: float) -> str:
        """Map a humidity percentage to a visible band."""
        if h < 40:
            return "low"
        if h <= 60:
            return "normal"
        return "high"

    @staticmethod
    def _coverage_band(score: float) -> str:
        """Map a numeric coverage score to a band."""
        if score < 0.45:
            return "sheer"
        if score < 0.7:
            return "medium"
        return "full"

    @staticmethod
    def _phase(t: float, window: float) -> str:
        """Derive the wear phase from elapsed time and the effective window."""
        if window <= 0:
            return "stable"
        ratio = t / window
        if ratio <= 0.25:
            return "fresh"
        if ratio <= 0.6:
            return "set"
        if ratio <= 1.0:
            return "stable"
        if ratio <= 1.25:
            return "fading"
        return "broken"

    @staticmethod
    def _sebum_band(value: float) -> str:
        """Classify a Sebumeter reading into a band."""
        if value < 60:
            return "dry"
        if value <= 140:
            return "normal"
        return "oily"

    @staticmethod
    def _ox_band(value: float) -> str:
        """Classify a CIELAB dE value into a band."""
        if value < 2:
            return "stable"
        if value <= 5:
            return "noticeable"
        return "shifted"

    @staticmethod
    def _transfer_band(value: float) -> str:
        """Classify a transfer score into a band."""
        if value < 0.35:
            return "none"
        if value < 0.6:
            return "slight"
        if value < 0.85:
            return "moderate"
        return "heavy"

    @staticmethod
    def _flashback_band(score: float) -> str:
        """Classify a flashback score into a band."""
        if score < 30:
            return "none"
        if score < 50:
            return "slight"
        if score < 70:
            return "moderate"
        return "severe"

    def _eff_window(self, app: Application) -> float:
        """Effective wear window after humidity adjustment (0 when n/a)."""
        base = app.base_window_hours
        if base <= 0:
            return 0.0
        if self.config.studio.humidity_band == "high":
            return base * 0.7
        return base

    def _sebum_reading(self, app: Application) -> float:
        """Compute the current Sebumeter reading for an application."""
        client = self.config.clients[app.client_id]
        t = app.wear_clock_hours
        absorbed = (app.oil_absorption_total * 60.0 + app.touchup_oil_absorption * 50.0) * (1.0 - math.exp(-t / 3.0))
        value = client.baseline_sebum_ug_cm2 + client.sebum_rate * t - absorbed - app.touchup_reduction
        return max(0.0, min(200.0, value))

    def _breakdown_band(self, app: Application) -> str:
        """Compute the finish breakdown band for an application."""
        eff = self._eff_window(app)
        t = app.wear_clock_hours
        if eff <= 0 or t <= eff:
            return "intact"
        excess = (t - eff) / max(0.5, eff)
        sebum = self._sebum_reading(app)
        sebum_pen = 0.0 if sebum < 60 else (0.15 if sebum <= 140 else 0.3)
        score = (
            excess * (1.4 if self.config.studio.humidity_band == "high" else 1.0)
            + sebum_pen
            + app.transfer_disturbance
            + (0.35 if app.powder_after_breakdown else 0.0)
        )
        if score < 0.5:
            return "minor"
        if score < 1.0:
            return "moderate"
        return "severe"

    def _patchiness_band(self, app: Application, breakdown: str) -> str:
        """Derive the patchiness band from breakdown and touch-up penalties."""
        order = ["smooth", "slight_texture", "patchy", "breaking"]
        if breakdown == "intact":
            idx = 0
        elif breakdown == "minor":
            idx = 1
        elif breakdown == "moderate":
            idx = 2
        else:
            idx = 3
        if app.blot_patchiness_penalty > 0:
            idx = min(3, idx + 1)
        return order[idx]

    def _sheen_band(self, app: Application) -> str:
        """Derive the sheen band from oil and foundation finish."""
        if self._sebum_reading(app) > 140:
            return "oily_shine"
        finish = "matte"
        for layer in app.layers:
            prod = self.config.products[layer.product_id]
            if prod.category == "foundation":
                finish = prod.finish
                break
        if finish == "dewy":
            return "natural"
        return "matte"

    def _active_application(self) -> Optional[Application]:
        """Return the most recently created wearing application, if any."""
        wearing = [a for a in self.config.applications.values() if a.status == "wearing"]
        if not wearing:
            return None
        return max(wearing, key=lambda a: a.application_id)

    def _compute_application_quality(self, app: Application) -> float:
        """Hidden application quality from artist, technique, coverage and layers."""
        artist = self.config.artist
        booking = self.config.bookings.get(app.booking_id)
        service = self.config.services.get(booking.service_id) if booking else None
        q = 30.0 + artist.skill * 5.0
        if artist.fatigue_band == "tired":
            q -= 10.0
        elif artist.fatigue_band == "steady":
            q -= 4.0
        if service and service.category in artist.specialties:
            q += 10.0
        q += {"airbrush": 8, "sponge": 5, "brush": 3, "fingers": 0}.get(app.technique, 3)
        if service:
            target = "full" if service.category in ("bridal", "red_carpet", "editorial") else "medium"
            if app.coverage_band == target:
                q += 10.0
            elif app.coverage_band == "full" and target == "medium":
                q += 3.0
        q += min(10.0, 2.0 * len(app.layers))
        return max(0.0, min(100.0, q))

    def _report_quality(self, app: Application) -> float:
        """Hidden final report quality including wear penalties."""
        q = self._compute_application_quality(app)
        q -= {"intact": 0, "minor": 5, "moderate": 12, "severe": 20}[self._breakdown_band(app)]
        ox = app.oxidation_progress
        if ox > 5:
            q -= 8.0
        elif ox > 2:
            q -= 4.0
        sebum = self._sebum_reading(app)
        if sebum > 140:
            q -= 6.0
        elif sebum > 60:
            q -= 2.0
        if any(c.flagged for c in self.config.captures.values() if c.application_id == app.application_id):
            q -= 15.0
        return max(0.0, min(100.0, q))

    @staticmethod
    def _quality_band(q: float) -> str:
        """Map a hidden report quality score to a visible band."""
        if q < 60:
            return "below_standard"
        if q < 70:
            return "standard"
        if q < 80:
            return "good"
        if q < 90:
            return "excellent"
        return "outstanding"

    @staticmethod
    def _booking_dict(b: Booking) -> dict:
        """Serialize a booking to the Fresha-modeled output shape."""
        return {
            "booking_id": b.booking_id,
            "appointment_id": b.appointment_id,
            "client_id": b.client_id,
            "artist_id": b.artist_id,
            "service_id": b.service_id,
            "scheduled_day": b.scheduled_day,
            "scheduled_hour": b.scheduled_hour,
            "duration_min": b.duration_min,
            "status": b.status,
            "channel": b.channel,
            "is_photo_documented": b.is_photo_documented,
            "fee": b.fee,
        }

    def _setting_spray_film(self, app: Application) -> float:
        """Film-forming strength of the application's setting spray, if any."""
        sid = app.setting.setting_spray_id
        if sid:
            return self.config.products[sid].film_former_strength
        return 0.0

    def _feature_scores(self, app: Application) -> Dict[str, int]:
        """Deterministic VISIA-style percentile feature scores."""
        t = app.wear_clock_hours
        idx = int(app.application_id.split("_")[-1]) % 10
        oily = 1 if self._sebum_reading(app) > 140 else 0
        spots = max(0, min(100, int(25 + t * 4 + idx * 2)))
        texture = max(0, min(100, int(30 + t * 3 + oily * 10)))
        pores = max(0, min(100, int(35 + t * 3 + oily * 8)))
        return {"spots": spots, "texture": texture, "pores": pores}

    def _restock(self) -> None:
        """Restock all products at the fixed daily cost."""
        for prod in self.config.products.values():
            prod.stock = 10
        self.config.studio.cash -= 50.0
        self.config.studio.cumulative_profit -= 50.0

    def _roll_humidity(self) -> None:
        """Set the day's humidity deterministically and its band."""
        s = self.config.studio
        if 1 <= s.day <= 20:
            s.humidity = _HUMIDITY_BY_DAY[s.day - 1]
        s.humidity_band = self._humidity_band(s.humidity)

    def _complete_booking(self, booking: Booking) -> None:
        """Complete a booking: credit fee, update satisfaction and fatigue."""
        booking.status = "completed"
        s = self.config.studio
        s.cash += booking.fee
        s.cumulative_profit += booking.fee
        client = self.config.clients[booking.client_id]
        apps = sorted(self.config.applications.values(), key=lambda a: a.application_id)
        app = next((a for a in apps if a.booking_id == booking.booking_id), None)
        if app is not None:
            quality = self._compute_application_quality(app)
            client.satisfaction = max(0.0, min(100.0, client.satisfaction * 0.4 + quality * 0.6))
            if client.satisfaction >= 70:
                self._adjust_reputation(3.0)
            else:
                self._adjust_reputation(-1.0)
        self.config.artist.fatigue_score = min(100.0, self.config.artist.fatigue_score + 15.0)
        self.config.artist.fatigue_band = self._fatigue_band(self.config.artist.fatigue_score)

    def _process_bookings(self) -> None:
        """Process booking lifecycle transitions at the current wall-clock time."""
        s = self.config.studio
        # A confirmed booking becomes in_progress at its scheduled hour.
        for b in self.config.bookings.values():
            if b.status == "confirmed" and b.scheduled_day == s.day and b.scheduled_hour == s.hour:
                b.status = "in_progress"
        # Resolve bookings whose slot has passed.
        for b in sorted(self.config.bookings.values(), key=lambda x: x.booking_id):
            if b.status not in ("confirmed", "in_progress"):
                continue
            passed = (b.scheduled_day < s.day) or (b.scheduled_day == s.day and b.scheduled_hour < s.hour)
            if not passed:
                continue
            apps = sorted(self.config.applications.values(), key=lambda a: a.application_id)
            app = next((a for a in apps if a.booking_id == b.booking_id), None)
            if app is not None:
                self._complete_booking(b)
            else:
                b.status = "no_show"
                self._adjust_reputation(-4.0)

    def _advance_application_hour(self, app: Application) -> None:
        """Advance one application's wear clock by one hour and evolve hidden state."""
        t_prev = app.wear_clock_hours
        t_new = t_prev + 1.0
        app.wear_clock_hours = t_new
        client = self.config.clients[app.client_id]
        ox_inc = (
            app.oxidation_propensity_total
            * (math.sqrt(t_new) - math.sqrt(t_prev))
            * (1.0 + 0.8 * client.oxidation_sensitivity)
            * 1.2
        )
        ox_inc += client.sebum_rate * 0.03
        ox_inc += app.iron_oxide_drift_total * 0.02
        app.oxidation_progress += ox_inc
        app.phase = self._phase(t_new, self._eff_window(app))

    def _wear_snapshot(self) -> dict:
        """Build the bands-only wear snapshot returned by advance_hours."""
        app = self._active_application()
        if app is None:
            return {
                "application_id": None,
                "wear_clock_hours": None,
                "phase": None,
                "sebum_band": None,
                "coverage_band": None,
                "patchiness_band": None,
                "sheen_band": None,
                "notable_events": [],
            }
        breakdown = self._breakdown_band(app)
        patchiness = self._patchiness_band(app, breakdown)
        sheen = self._sheen_band(app)
        sebum_band = self._sebum_band(self._sebum_reading(app))
        events: List[str] = []
        if sebum_band == "oily":
            events.append("oil_breakthrough_detected")
        if breakdown != "intact":
            events.append("finish_breaking_down")
        if app.phase == "broken":
            events.append("film_broken")
        return {
            "application_id": app.application_id,
            "wear_clock_hours": app.wear_clock_hours,
            "phase": app.phase,
            "sebum_band": sebum_band,
            "coverage_band": app.coverage_band,
            "patchiness_band": patchiness,
            "sheen_band": sheen,
            "notable_events": events,
        }

    # ---------------- agent tools ----------------

    @tool
    def view_dashboard(self) -> dict:
        """Return the current studio dashboard.

        Args:
            None.

        Returns:
            Dictionary with studio id, day, hour, cash, profit, reputation band,
            flashback incidents, delivered reports, humidity band, and pending booking count.
        """
        s = self.config.studio
        pending = sum(1 for b in self.config.bookings.values() if b.status == "requested")
        return {
            "studio_id": s.studio_id,
            "day": s.day,
            "hour": s.hour,
            "cash": round(s.cash, 2),
            "cumulative_profit": round(s.cumulative_profit, 2),
            "reputation_band": s.reputation_band,
            "flashback_incidents": s.flashback_incidents,
            "reports_delivered": s.reports_delivered,
            "humidity_band": s.humidity_band,
            "pending_bookings": pending,
        }

    @tool
    def view_booking_requests(self) -> list:
        """List pending booking requests.

        Args:
            None.

        Returns:
            List of pending bookings with client, service, event, photo_flash,
            preferred day/hour, and fee.
        """
        reqs = [b for b in self.config.bookings.values() if b.status == "requested"]
        reqs.sort(key=lambda b: (b.scheduled_day, b.scheduled_hour, b.booking_id))
        out = []
        for b in reqs:
            client = self.config.clients[b.client_id]
            out.append({
                "booking_id": b.booking_id,
                "client_id": b.client_id,
                "client_name": client.name,
                "service_id": b.service_id,
                "event_type": client.event_type,
                "photo_flash": client.photo_flash,
                "preferred_day": b.scheduled_day,
                "preferred_hour": b.scheduled_hour,
                "fee": b.fee,
            })
        return out

    @tool
    def accept_booking(self, booking_id: str, artist_id: str = "artist_mae",
                       require_photo_documentation: bool = False) -> dict:
        """Accept and confirm a pending booking.

        Args:
            booking_id: Booking to accept.
            artist_id: Artist assigned; defaults to 'artist_mae'.
            require_photo_documentation: When true, sets is_photo_documented.

        Returns:
            The confirmed Fresha-modeled booking, or a refusal dict.
        """
        b = self.config.bookings.get(booking_id)
        if b is None or b.status != "requested":
            return {"error": "NOT_REQUESTED"}
        artist = self.config.artist
        if artist_id != artist.artist_id:
            return {"error": "UNKNOWN_ARTIST"}
        if artist.fatigue_band == "tired":
            return {"error": "ARTIST_FATIGUED"}
        end = b.scheduled_hour + b.duration_min / 60.0
        for other in self.config.bookings.values():
            if other.booking_id == b.booking_id:
                continue
            if other.status not in ("confirmed", "in_progress"):
                continue
            if other.scheduled_day != b.scheduled_day:
                continue
            other_end = other.scheduled_hour + other.duration_min / 60.0
            if b.scheduled_hour < other_end and other.scheduled_hour < end:
                return {"error": "SLOT_BUSY"}
        b.status = "confirmed"
        b.artist_id = artist_id
        b.is_photo_documented = require_photo_documentation
        if b.scheduled_day == self.config.studio.day and b.scheduled_hour == self.config.studio.hour:
            b.status = "in_progress"
        return self._booking_dict(b)

    @tool
    def decline_booking(self, booking_id: str) -> dict:
        """Decline a pending booking.

        Args:
            booking_id: Booking to decline.

        Returns:
            Dictionary with booking id and status, or a refusal dict.
        """
        b = self.config.bookings.get(booking_id)
        if b is None or b.status != "requested":
            return {"error": "NOT_REQUESTED"}
        b.status = "cancelled"
        self._adjust_reputation(-2.0)
        return {"booking_id": b.booking_id, "status": b.status}

    @tool
    def view_clients(self) -> list:
        """List the client roster with visible profile fields.

        Args:
            None.

        Returns:
            List of visible client profile dictionaries.
        """
        clients = sorted(self.config.clients.values(), key=lambda c: c.client_id)
        return [
            {
                "client_id": c.client_id,
                "name": c.name,
                "ita_tone": c.ita_tone,
                "sebum_band": c.sebum_band,
                "event_type": c.event_type,
                "photo_flash": c.photo_flash,
                "loyalty_band": c.loyalty_band,
            }
            for c in clients
        ]

    @tool
    def view_client(self, client_id: str) -> dict:
        """View one client's full visible detail.

        Args:
            client_id: Client to view.

        Returns:
            Visible client detail (never hidden numerics), or a refusal dict.
        """
        c = self.config.clients.get(client_id)
        if c is None:
            return {"error": "UNKNOWN_CLIENT"}
        return {
            "client_id": c.client_id,
            "name": c.name,
            "ita_tone": c.ita_tone,
            "ita_degrees": c.ita_degrees,
            "skin_tone_components": dict(c.skin_tone_components),
            "sebum_band": c.sebum_band,
            "baseline_sebum_ug_cm2": c.baseline_sebum_ug_cm2,
            "event_type": c.event_type,
            "photo_flash": c.photo_flash,
            "loyalty_band": c.loyalty_band,
        }

    @tool
    def view_products(self, category: Optional[str] = None) -> list:
        """List the product catalog, optionally filtered by category.

        Args:
            category: Optional filter by product category.

        Returns:
            List of visible product dictionaries (no hidden numeric profiles).
        """
        prods = sorted(self.config.products.values(), key=lambda p: p.product_id)
        if category is not None:
            prods = [p for p in prods if p.category == category]
        return [
            {
                "product_id": p.product_id,
                "name": p.name,
                "category": p.category,
                "shade": p.shade,
                "finish": p.finish,
                "price_per_use": p.price_per_use,
                "stock": p.stock,
                "spf_claim": p.spf_claim,
                "inci": list(p.inci),
            }
            for p in prods
        ]

    @tool
    def view_product(self, product_id: str) -> dict:
        """View one product's visible detail plus qualitative flags.

        Args:
            product_id: Product to view.

        Returns:
            Visible product detail with qualitative flags, or a refusal dict.
        """
        p = self.config.products.get(product_id)
        if p is None:
            return {"error": "UNKNOWN_PRODUCT"}
        flags: List[str] = []
        if p.spf_active in ("titanium_dioxide", "zinc_oxide"):
            flags.append("Contains physical sunscreen actives (Titanium Dioxide, Zinc Oxide)")
        if p.silica_content > 0.3:
            flags.append("High silica content (HD-style powder)")
        if p.film_former_strength > 0.7:
            flags.append("Strong film-forming polymer network")
        if p.oil_absorption > 0.5:
            flags.append("High oil absorption")
        if p.oxidation_propensity > 0.4:
            flags.append("Higher oxidation tendency")
        if p.wear_window_hours >= 8:
            flags.append("Long wear window")
        return {
            "product_id": p.product_id,
            "name": p.name,
            "category": p.category,
            "shade": p.shade,
            "finish": p.finish,
            "price_per_use": p.price_per_use,
            "stock": p.stock,
            "spf_claim": p.spf_claim,
            "inci": list(p.inci),
            "qualitative_flags": flags,
        }

    @tool
    def apply_makeup(self, booking_id: str, layers: List[Dict[str, str]], technique: str,
                     setting_spray_id: Optional[str] = None,
                     setting_powder_id: Optional[str] = None) -> dict:
        """Apply makeup for a confirmed or in-progress booking.

        Args:
            booking_id: Booking receiving the makeup.
            layers: List of {product_id, amount} dicts applied in order.
            technique: airbrush/sponge/brush/fingers.
            setting_spray_id: Optional setting spray product id.
            setting_powder_id: Optional setting powder product id.

        Returns:
            Created application dictionary, or a refusal dict.
        """
        booking = self.config.bookings.get(booking_id)
        if booking is None or booking.status not in ("confirmed", "in_progress"):
            return {"error": "BOOKING_NOT_APPLICABLE"}
        if not layers:
            return {"error": "LAYER_CONFLICT"}
        valid_amounts = ("light", "medium", "full")
        foundation_count = 0
        for layer in layers:
            if layer.get("amount") not in valid_amounts:
                return {"error": "LAYER_CONFLICT"}
            prod = self.config.products.get(layer.get("product_id", ""))
            if prod is None:
                return {"error": "LAYER_CONFLICT"}
            if prod.category == "foundation":
                foundation_count += 1
        if foundation_count > 1:
            return {"error": "LAYER_CONFLICT"}
        if technique not in _TECHNIQUE_COVERAGE:
            technique = "brush"
        all_ids = [l["product_id"] for l in layers]
        if setting_spray_id:
            all_ids.append(setting_spray_id)
        if setting_powder_id:
            all_ids.append(setting_powder_id)
        for pid in all_ids:
            prod = self.config.products.get(pid)
            if prod is None or prod.stock <= 0:
                return {"error": "STOCK_EMPTY"}
        # Consume stock and deduct cost.
        cost = 0.0
        for pid in all_ids:
            prod = self.config.products[pid]
            prod.stock -= 1
            cost += prod.price_per_use
        self.config.studio.cash -= cost
        self.config.studio.cumulative_profit -= cost
        # Build layer models and coverage.
        layer_models = [Layer(product_id=l["product_id"], amount=l["amount"], order=i + 1)
                        for i, l in enumerate(layers)]
        coverage_score = _TECHNIQUE_COVERAGE[technique]
        found_foundation = False
        for lm in layer_models:
            prod = self.config.products[lm.product_id]
            if prod.category == "foundation" and not found_foundation:
                coverage_score = max(coverage_score, _AMOUNT_COVERAGE[lm.amount])
                found_foundation = True
            elif prod.category == "concealer":
                coverage_score += 0.1
            elif prod.category == "powder":
                coverage_score += 0.05
        coverage_band = self._coverage_band(coverage_score)
        # Hidden profile totals.
        oil_total = 0.0
        film_total = 0.0
        ox_total = 0.0
        iron_total = 0.0
        fb_base = 0.0
        base_window = 0.0
        for lm in layer_models:
            prod = self.config.products[lm.product_id]
            w = _AMOUNT_WEIGHT[lm.amount]
            oil_total += prod.oil_absorption * w
            film_total += prod.film_former_strength * w
            fb_base += prod.flashback_risk * w
            if prod.category in ("foundation", "concealer"):
                ox_total += prod.oxidation_propensity * w
                iron_total += prod.iron_oxide_level * w
                if prod.category == "foundation":
                    base_window = prod.wear_window_hours if base_window == 0 else min(base_window, prod.wear_window_hours)
        if setting_powder_id:
            sp = self.config.products[setting_powder_id]
            oil_total += sp.oil_absorption * 0.5
            film_total += sp.film_former_strength * 0.5
            fb_base += sp.flashback_risk * 0.8
        if setting_spray_id:
            ss = self.config.products[setting_spray_id]
            oil_total += ss.oil_absorption * 0.3
            film_total += ss.film_former_strength * 1.0
            fb_base += ss.flashback_risk * 0.5
        if base_window <= 0:
            base_window = 8.0
        self.config.application_seq += 1
        app = Application(
            application_id=f"app_{self.config.application_seq:04d}",
            booking_id=booking_id,
            client_id=booking.client_id,
            layers=layer_models,
            technique=technique,
            setting=Setting(setting_spray_id=setting_spray_id, setting_powder_id=setting_powder_id),
            applied_hour=self.config.studio.hour,
            wear_clock_hours=0.0,
            coverage_band=coverage_band,
            status="wearing",
            phase="fresh",
            oil_absorption_total=oil_total,
            film_former_total=film_total,
            oxidation_propensity_total=ox_total,
            iron_oxide_drift_total=iron_total,
            flashback_score_base=fb_base,
            base_window_hours=base_window,
        )
        self.config.applications[app.application_id] = app
        return {
            "application_id": app.application_id,
            "booking_id": app.booking_id,
            "client_id": app.client_id,
            "layers": [{"product_id": l.product_id, "amount": l.amount, "order": l.order} for l in app.layers],
            "technique": app.technique,
            "setting": {
                "setting_spray_id": app.setting.setting_spray_id,
                "setting_powder_id": app.setting.setting_powder_id,
                "touchup_hours": list(app.setting.touchup_hours),
            },
            "applied_hour": app.applied_hour,
            "wear_clock_hours": app.wear_clock_hours,
            "coverage_band": app.coverage_band,
            "status": app.status,
        }

    @tool
    def capture_photo(self, application_id: str, lighting_mode: str, view: str = "center") -> dict:
        """Capture a VISIA-style photo in the requested lighting mode.

        Args:
            application_id: Application to capture.
            lighting_mode: standard/cross_polarized/uv/strobe_flash.
            view: left/center/right; defaults to center.

        Returns:
            Capture dictionary with analysis, or a refusal dict.
        """
        app = self.config.applications.get(application_id)
        if app is None or app.status != "wearing":
            return {"error": "NO_APPLICATION"}
        if lighting_mode not in ("standard", "cross_polarized", "uv", "strobe_flash"):
            return {"error": "UNKNOWN_LIGHTING"}
        if view not in ("left", "center", "right"):
            view = "center"
        self.config.capture_seq += 1
        cap_id = f"cap_{self.config.capture_seq:04d}"
        strobe = self.config.equipment["studio_strobe_01"]
        flashback_score = 0.0
        flashback_band = "none"
        flagged = False
        if lighting_mode == "strobe_flash":
            count = strobe.consumable_state.strobe_flash_count
            sensitivity = min(1.0, count / 2000.0)
            strobe.consumable_state.strobe_flash_count = max(0, count - 1)
            client = self.config.clients[app.client_id]
            flashback_score = app.flashback_score_base * 25.0 * _TONE_FACTOR[client.ita_tone] * sensitivity
            flashback_band = self._flashback_band(flashback_score)
            if flashback_band in ("moderate", "severe"):
                booking = self.config.bookings.get(app.booking_id)
                if booking is not None and booking.is_photo_documented and client.photo_flash:
                    flagged = True
                    self.config.studio.flashback_incidents += 1
                    client.satisfaction = max(0.0, min(100.0, client.satisfaction - 25.0))
                    self._adjust_reputation(-5.0)
        breakdown = self._breakdown_band(app)
        analysis = PhotoAnalysis(
            flashback_band=flashback_band,
            coverage_band=app.coverage_band,
            patchiness_band=self._patchiness_band(app, breakdown),
            feature_scores=self._feature_scores(app),
        )
        capture = PhotoCapture(
            capture_id=cap_id,
            application_id=app.application_id,
            hour=app.wear_clock_hours,
            view=view,
            lighting_mode=lighting_mode,
            image_ref=f"{cap_id}_{view}_{lighting_mode}.jpg",
            analysis=analysis,
            flagged=flagged,
            flashback_score=flashback_score,
        )
        self.config.captures[cap_id] = capture
        return {
            "capture_id": capture.capture_id,
            "application_id": capture.application_id,
            "hour": capture.hour,
            "view": capture.view,
            "lighting_mode": capture.lighting_mode,
            "image_ref": capture.image_ref,
            "analysis": {
                "flashback_band": capture.analysis.flashback_band,
                "coverage_band": capture.analysis.coverage_band,
                "patchiness_band": capture.analysis.patchiness_band,
                "feature_scores": dict(capture.analysis.feature_scores),
            },
            "flagged": capture.flagged,
        }

    @tool
    def measure_color(self, application_id: str) -> dict:
        """Take a colorimeter CIELAB reading and compare to the hour-0 baseline.

        Args:
            application_id: Application to measure.

        Returns:
            Oxidation measurement dictionary, or a refusal dict.
        """
        app = self.config.applications.get(application_id)
        if app is None or app.status != "wearing":
            return {"error": "NO_APPLICATION"}
        colorimeter = self.config.equipment["colorimeter_01"]
        drift = colorimeter.consumable_state.colorimeter_calibration_remaining <= 0
        colorimeter.consumable_state.colorimeter_calibration_remaining = max(
            0, colorimeter.consumable_state.colorimeter_calibration_remaining - 1
        )
        self.config.measurement_seq += 1
        msr_id = f"msr_{self.config.measurement_seq:04d}"
        client = self.config.clients[app.client_id]
        if not app.baseline_lab:
            app.baseline_lab = dict(client.skin_tone_components)
            app.current_lab = dict(client.skin_tone_components)
            lab = dict(client.skin_tone_components)
            value = 0.0
            band = "stable"
            baseline = True
        else:
            base = app.baseline_lab
            progress = app.oxidation_progress
            if drift:
                progress *= 1.05
            lab = {
                "L_star": base["L_star"] - 0.7 * progress,
                "a_star": base["a_star"] + 0.4 * progress,
                "b_star": base["b_star"] + 0.4 * progress,
            }
            app.current_lab = lab
            value = progress
            band = self._ox_band(value)
            baseline = False
        msr = Measurement(
            measurement_id=msr_id,
            application_id=app.application_id,
            hour=app.wear_clock_hours,
            kind="oxidation",
            instrument_id="colorimeter_01",
            value=round(value, 2),
            unit="dE",
            band=band,
            baseline=baseline,
            kind_specific={"lab": dict(lab), "baseline_lab": dict(app.baseline_lab)},
        )
        self.config.measurements[msr_id] = msr
        return {
            "measurement_id": msr.measurement_id,
            "kind": msr.kind,
            "instrument_id": msr.instrument_id,
            "hour": msr.hour,
            "value": msr.value,
            "unit": msr.unit,
            "lab": dict(lab),
            "baseline_lab": dict(app.baseline_lab),
            "band": msr.band,
        }

    @tool
    def measure_sebum(self, application_id: str) -> dict:
        """Take a Sebumeter oil reading.

        Args:
            application_id: Application to measure.

        Returns:
            Sebum measurement dictionary, or a refusal dict.
        """
        app = self.config.applications.get(application_id)
        if app is None or app.status != "wearing":
            return {"error": "NO_APPLICATION"}
        sebumeter = self.config.equipment["sebumeter_01"]
        if sebumeter.consumable_state.sebumeter_cartridge_uses <= 0:
            return {"error": "CARTRIDGE_EMPTY"}
        sebumeter.consumable_state.sebumeter_cartridge_uses -= 1
        self.config.measurement_seq += 1
        msr_id = f"msr_{self.config.measurement_seq:04d}"
        reading = self._sebum_reading(app)
        band = self._sebum_band(reading)
        msr = Measurement(
            measurement_id=msr_id,
            application_id=app.application_id,
            hour=app.wear_clock_hours,
            kind="sebum",
            instrument_id="sebumeter_01",
            value=round(reading, 1),
            unit="ug_cm2",
            band=band,
            baseline=False,
            kind_specific={"cartridge_uses_remaining": sebumeter.consumable_state.sebumeter_cartridge_uses},
        )
        self.config.measurements[msr_id] = msr
        return {
            "measurement_id": msr.measurement_id,
            "kind": msr.kind,
            "instrument_id": msr.instrument_id,
            "hour": msr.hour,
            "value": msr.value,
            "unit": msr.unit,
            "band": msr.band,
            "cartridge_uses_remaining": sebumeter.consumable_state.sebumeter_cartridge_uses,
        }

    @tool
    def run_transfer_test(self, application_id: str, pressure_g_cm2: int = 500,
                          duration_s: int = 5, speed_cm_s: int = 8) -> dict:
        """Run the rub-transfer test on transfer paper.

        Args:
            application_id: Application to test.
            pressure_g_cm2: Rub pressure in g/cm2 (100-2000).
            duration_s: Rub duration in seconds (1-20).
            speed_cm_s: Rub speed in cm/s (1-15).

        Returns:
            Transfer measurement dictionary, or a refusal dict.
        """
        app = self.config.applications.get(application_id)
        if app is None or app.status != "wearing":
            return {"error": "NO_APPLICATION"}
        rub = self.config.equipment["rub_tester_01"]
        if rub.consumable_state.transfer_paper <= 0:
            return {"error": "NO_TRANSFER_PAPER"}
        pressure = max(100, min(2000, pressure_g_cm2))
        duration = max(1, min(20, duration_s))
        speed = max(1, min(15, speed_cm_s))
        rub.consumable_state.transfer_paper -= 1
        self.config.measurement_seq += 1
        msr_id = f"msr_{self.config.measurement_seq:04d}"
        film_resistance = min(1.0, app.film_former_total * 0.55 + 0.2)
        sebum = self._sebum_reading(app)
        sebum_pen = 0.0 if sebum < 60 else (0.12 if sebum <= 140 else 0.3)
        finish = "matte"
        for layer in app.layers:
            prod = self.config.products[layer.product_id]
            if prod.category == "foundation":
                finish = prod.finish
                break
        finish_pen = {"dewy": 0.35, "satin": 0.2, "matte": 0.05}.get(finish, 0.15)
        hour_pen = min(0.4, app.wear_clock_hours * 0.035)
        mechanical = pressure / 2000.0 * 0.12 + duration / 20.0 * 0.1 + speed / 15.0 * 0.08
        setting_bonus = app.touchup_film_bonus * 0.3 + self._setting_spray_film(app) * 0.15
        score = max(0.0, (1.0 - film_resistance) + sebum_pen + finish_pen + hour_pen + mechanical - setting_bonus)
        band = self._transfer_band(score)
        trail = round(score * 4.0, 1)
        residual = {"none": "none", "slight": "light", "moderate": "partial", "heavy": "partial"}[band]
        app.transfer_disturbance += 0.08
        msr = Measurement(
            measurement_id=msr_id,
            application_id=app.application_id,
            hour=app.wear_clock_hours,
            kind="transfer",
            instrument_id="rub_tester_01",
            value=round(score, 2),
            unit="score",
            band=band,
            baseline=False,
            kind_specific={
                "pressure_g_cm2": pressure,
                "duration_s": duration,
                "speed_cm_s": speed,
                "residual_product_band": residual,
                "trail_length_cm": trail,
                "transfer_paper_remaining": rub.consumable_state.transfer_paper,
            },
        )
        self.config.measurements[msr_id] = msr
        return {
            "measurement_id": msr.measurement_id,
            "kind": msr.kind,
            "instrument_id": msr.instrument_id,
            "hour": msr.hour,
            "pressure_g_cm2": pressure,
            "duration_s": duration,
            "speed_cm_s": speed,
            "transfer_index_band": band,
            "residual_product_band": residual,
            "trail_length_cm": trail,
            "transfer_paper_remaining": rub.consumable_state.transfer_paper,
        }

    @tool
    def assess_finish(self, application_id: str) -> dict:
        """Run image analysis on the most recent capture to assess finish.

        Args:
            application_id: Application to assess.

        Returns:
            Finish assessment dictionary, or a refusal dict.
        """
        app = self.config.applications.get(application_id)
        if app is None or app.status != "wearing":
            return {"error": "NO_APPLICATION"}
        captures = [c for c in self.config.captures.values() if c.application_id == app.application_id]
        if not captures:
            return {"error": "NO_CAPTURE"}
        breakdown = self._breakdown_band(app)
        patchiness = self._patchiness_band(app, breakdown)
        sheen = self._sheen_band(app)
        eff = self._eff_window(app)
        t = app.wear_clock_hours
        if eff <= 0 or t <= eff:
            score = 0.0
        else:
            excess = (t - eff) / max(0.5, eff)
            sebum = self._sebum_reading(app)
            sebum_pen = 0.0 if sebum < 60 else (0.15 if sebum <= 140 else 0.3)
            score = (
                excess * (1.4 if self.config.studio.humidity_band == "high" else 1.0)
                + sebum_pen
                + app.transfer_disturbance
                + (0.35 if app.powder_after_breakdown else 0.0)
            )
        self.config.measurement_seq += 1
        msr_id = f"msr_{self.config.measurement_seq:04d}"
        msr = Measurement(
            measurement_id=msr_id,
            application_id=app.application_id,
            hour=app.wear_clock_hours,
            kind="finish",
            instrument_id="imaging_booth_01",
            value=round(score, 2),
            unit="score",
            band=breakdown,
            baseline=False,
            kind_specific={},
        )
        self.config.measurements[msr_id] = msr
        return {
            "application_id": app.application_id,
            "hour": app.wear_clock_hours,
            "patchiness_band": patchiness,
            "sheen_band": sheen,
            "breakdown_band": breakdown,
        }

    @tool
    def advance_hours(self, hours: int) -> dict:
        """Advance the studio clock and the active application's wear clock.

        Args:
            hours: Number of hours to advance (must be positive).

        Returns:
            Bands-only wear snapshot, or a refusal dict.
        """
        if hours <= 0:
            return {"error": "INVALID_HOURS"}
        s = self.config.studio
        for _ in range(hours):
            if s.day >= 20 and s.hour >= 23:
                break
            s.hour += 1
            if s.hour >= 24:
                s.hour = 0
                s.day += 1
                self._restock()
                self._roll_humidity()
                self.config.artist.fatigue_score = max(0.0, self.config.artist.fatigue_score - 20.0)
                self.config.artist.fatigue_band = self._fatigue_band(self.config.artist.fatigue_score)
            self._process_bookings()
            wearing = [a for a in self.config.applications.values() if a.status == "wearing"]
            wearing.sort(key=lambda a: a.application_id)
            for app in wearing:
                self._advance_application_hour(app)
        return self._wear_snapshot()

    @tool
    def touch_up(self, application_id: str, action: str) -> dict:
        """Perform an in-wear touch-up.

        Args:
            application_id: Application to touch up.
            action: blot/powder/spray/reset.

        Returns:
            Touch-up result dictionary, or a refusal dict.
        """
        app = self.config.applications.get(application_id)
        if app is None or app.status != "wearing":
            return {"error": "NO_APPLICATION"}
        if action == "reset":
            return {"error": "RESET_DISALLOWED"}
        if action not in ("blot", "powder", "spray"):
            return {"error": "INVALID_ACTION"}
        events: List[str] = []
        app.setting.touchup_hours.append(app.wear_clock_hours)
        if action == "blot":
            app.touchup_reduction += 20.0
            app.blot_patchiness_penalty = max(app.blot_patchiness_penalty, 0.1)
            events.append("sebum_reduced")
        elif action == "powder":
            app.touchup_oil_absorption += 0.3
            powder_id = app.setting.setting_powder_id or "prod_pressed"
            prod = self.config.products[powder_id]
            app.flashback_score_base += prod.flashback_risk * 0.5
            if self._breakdown_band(app) != "intact":
                app.powder_after_breakdown = True
                app.blot_patchiness_penalty = max(app.blot_patchiness_penalty, 0.2)
            events.append("oil_absorption_added")
        elif action == "spray":
            app.touchup_film_bonus += 0.3
            spray_id = app.setting.setting_spray_id or "prod_lockit"
            prod = self.config.products[spray_id]
            if prod.silica_content > 0.3:
                app.flashback_score_base += prod.flashback_risk * 0.5
                events.append("flashback_risk_added")
            events.append("film_strengthened")
        breakdown = self._breakdown_band(app)
        patchiness = self._patchiness_band(app, breakdown)
        return {
            "application_id": app.application_id,
            "wear_clock_hours": app.wear_clock_hours,
            "action": action,
            "sebum_band": self._sebum_band(self._sebum_reading(app)),
            "patchiness_band": patchiness,
            "notable_events": events,
        }

    @tool
    def generate_report(self, application_id: str) -> dict:
        """Generate and finalize a WearReport for an application.

        Args:
            application_id: Application whose report is generated.

        Returns:
            Finalized report dictionary, or a refusal dict.
        """
        app = self.config.applications.get(application_id)
        if app is None:
            return {"error": "NO_APPLICATION"}
        if app.status != "wearing":
            return {"error": "ALREADY_REPORTED"}
        captures = [c for c in self.config.captures.values() if c.application_id == app.application_id]
        distinct_hours = sorted({c.hour for c in captures})
        if len(distinct_hours) < 3 or not any(c.lighting_mode == "strobe_flash" for c in captures):
            return {"error": "MISSING_PHOTOS"}
        measurements = [m for m in self.config.measurements.values() if m.application_id == app.application_id]
        kinds = {m.kind for m in measurements}
        required = {"oxidation", "sebum", "transfer", "finish"}
        if not required.issubset(kinds):
            return {"error": "MISSING_MEASUREMENTS"}
        self.config.report_seq += 1
        report_id = f"rep_{self.config.report_seq:04d}"
        cap_ids = sorted([c.capture_id for c in captures], key=lambda cid: (self.config.captures[cid].hour, cid))
        msr_ids = sorted([m.measurement_id for m in measurements], key=lambda mid: (self.config.measurements[mid].hour, mid))
        flags: List[str] = []
        if any(c.flagged for c in captures):
            flags.append("flashback_incident")
        if self._breakdown_band(app) != "intact" and app.wear_clock_hours < app.base_window_hours:
            flags.append("early_breakdown")
        q = self._report_quality(app)
        report = WearReport(
            report_id=report_id,
            booking_id=app.booking_id,
            application_id=app.application_id,
            status="finalized",
            captures=cap_ids,
            measurements=msr_ids,
            delivered_hour=self.config.studio.hour,
            quality_score=round(q, 2),
            compliance_flags=flags,
            fee=120.0,
        )
        self.config.reports[report_id] = report
        self.config.studio.reports_delivered += 1
        self.config.studio.cash += 120.0
        self.config.studio.cumulative_profit += 120.0
        app.status = "completed"
        app.phase = self._phase(app.wear_clock_hours, self._eff_window(app))
        booking = self.config.bookings.get(app.booking_id)
        if booking is not None and booking.status in ("confirmed", "in_progress"):
            self._complete_booking(booking)
        client = self.config.clients[app.client_id]
        client.satisfaction = max(0.0, min(100.0, client.satisfaction + 5.0))
        self._adjust_reputation(1.0)
        return {
            "report_id": report.report_id,
            "booking_id": report.booking_id,
            "application_id": report.application_id,
            "status": report.status,
            "captures": list(report.captures),
            "measurements": list(report.measurements),
            "compliance_flags": list(report.compliance_flags),
            "quality_score_band": self._quality_band(report.quality_score),
            "delivered_hour": report.delivered_hour,
            "fee": report.fee,
        }

    @tool
    def maintain_equipment(self, equipment_id: str, action: str) -> dict:
        """Maintain equipment consumables or condition.

        Args:
            equipment_id: Equipment to maintain.
            action: replace_sebumeter_cartridge/calibrate_colorimeter/replace_flash_tubes/service.

        Returns:
            Equipment state dictionary, or a refusal dict.
        """
        eq = self.config.equipment.get(equipment_id)
        if eq is None:
            return {"error": "UNKNOWN_EQUIPMENT"}
        costs = {
            "replace_sebumeter_cartridge": 50.0,
            "calibrate_colorimeter": 40.0,
            "replace_flash_tubes": 120.0,
            "service": 30.0,
        }
        if action not in costs:
            return {"error": "UNKNOWN_ACTION"}
        state = eq.consumable_state
        if action == "replace_sebumeter_cartridge":
            if state.sebumeter_cartridge_uses >= 400:
                return {"error": "NOT_NEEDED"}
        elif action == "calibrate_colorimeter":
            if state.colorimeter_calibration_remaining >= 100:
                return {"error": "NOT_NEEDED"}
        elif action == "replace_flash_tubes":
            if state.strobe_flash_count >= 2000:
                return {"error": "NOT_NEEDED"}
        elif action == "service":
            if eq.condition_band == "good":
                return {"error": "NOT_NEEDED"}
        cost = costs[action]
        if self.config.studio.cash < cost:
            return {"error": "INSUFFICIENT_CASH"}
        self.config.studio.cash -= cost
        self.config.studio.cumulative_profit -= cost
        if action == "replace_sebumeter_cartridge":
            state.sebumeter_cartridge_uses = 400
        elif action == "calibrate_colorimeter":
            state.colorimeter_calibration_remaining = 100
        elif action == "replace_flash_tubes":
            state.strobe_flash_count = 2000
        elif action == "service":
            eq.condition_band = "good"
        relevant: Dict[str, int] = {}
        if eq.equipment_type == "sebumeter":
            relevant = {"sebumeter_cartridge_uses": state.sebumeter_cartridge_uses}
        elif eq.equipment_type == "colorimeter":
            relevant = {"colorimeter_calibration_remaining": state.colorimeter_calibration_remaining}
        elif eq.equipment_type == "strobe":
            relevant = {"strobe_flash_count": state.strobe_flash_count}
        elif eq.equipment_type == "rub_tester":
            relevant = {"transfer_paper": state.transfer_paper}
        return {
            "equipment_id": eq.equipment_id,
            "equipment_type": eq.equipment_type,
            "condition_band": eq.condition_band,
            "consumable_state": relevant,
        }

    @tool
    def record_hypothesis(self, text: str) -> dict:
        """Record a free-text hypothesis in the studio notes.

        Args:
            text: Hypothesis text to record.

        Returns:
            Dictionary with the updated notes list.
        """
        self.config.studio.notes.append(text)
        return {"notes": list(self.config.studio.notes)}

    @tool
    def submit_results(self) -> dict:
        """Evaluate the win condition and return the final scorecard.

        Args:
            None.

        Returns:
            Scorecard dictionary with each metric and the win verdict.
        """
        s = self.config.studio
        reports = [r for r in self.config.reports.values() if r.status == "finalized"]
        avg_q = round(sum(r.quality_score for r in reports) / len(reports), 2) if reports else 0.0
        win = (
            s.day >= 20
            and s.cumulative_profit >= 4000.0
            and s.reputation_band in ("popular", "renowned", "beloved")
            and s.flashback_incidents == 0
            and s.reports_delivered >= 5
            and avg_q >= 70.0
        )
        return {
            "day": s.day,
            "cumulative_profit": round(s.cumulative_profit, 2),
            "reputation_band": s.reputation_band,
            "flashback_incidents": s.flashback_incidents,
            "reports_delivered": s.reports_delivered,
            "average_report_quality_score": avg_q,
            "win": win,
        }


TOOL_CLASS = StudioStrobe
