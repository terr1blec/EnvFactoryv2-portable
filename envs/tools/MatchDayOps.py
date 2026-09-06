"""
MatchDayOps — venue-side event operations environment for The Hurlers' Rest pub.

The agent plays Events & Operations Manager preparing a GAA All-Ireland Final
screening day: create/advance an Event through a sales lifecycle, build
time-blocked Functions, book external Contractors and Equipment, run
commissioning tests and BS 7909 power certification, and survive lead-time,
reliability and weather mechanics before the Day 30 kickoff.

All state lives in `self.config` (a MatchDayState pydantic model) so that
`model_dump()` captures it in full and the same tool calls on the same state
always produce the same result.
"""

from pydantic import BaseModel, Field
from typing import Dict, List, Optional

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Deterministic helpers
# ---------------------------------------------------------------------------


def _digest(s: str) -> int:
    """Small deterministic string digest (never builtin hash, which is salted)."""
    total = 0
    for i, ch in enumerate(s):
        total = (total * 31 + (i + 1) * ord(ch)) % 1000003
    return total


def _date_for_day(day: int):
    """Map simulation day to (month, day) with Day 0 = 2026-06-30."""
    if day <= 0:
        return 6, 30
    if day <= 31:
        return 7, day
    return 8, day - 31


def _fmt_date(day: int) -> str:
    m, d = _date_for_day(day)
    return f"{m:02d}/{d:02d}/2026"


def _iso_date(day: int) -> str:
    m, d = _date_for_day(day)
    return f"2026-{m:02d}-{d:02d}"


def _min_to_hm(minute: int) -> str:
    minute = max(0, int(minute))
    h = (minute // 60) % 24
    m = minute % 60
    return f"{h:02d}:{m:02d}"


def _fmt_event_time(day: int, time_str: str) -> str:
    h, m = map(int, time_str.split(":"))
    ampm = "AM" if h < 12 else "PM"
    h12 = h % 12
    if h12 == 0:
        h12 = 12
    return f"{_fmt_date(day)} {h12:02d}:{m:02d} {ampm}"


def _iso_event_time(day: int, time_str: str) -> str:
    return f"{_iso_date(day)}T{time_str}:00+01:00"


def _fmt_ts(day: int, minute: int) -> str:
    return f"{_iso_date(day)}T{_min_to_hm(minute)}:00Z"


SERVICE_TO_ROLE = {
    "projector_setup": "av_tech",
    "flatscreen_setup": "av_tech",
    "sound_setup": "sound_tech",
    "gaa_plus_setup": "av_tech",
    "power_install": "electrician",
    "power_cert": "electrician",
    "screen_rig": "rigger",
    "marquee_install": "marquee_crew",
    "marquee_derig": "marquee_crew",
}

RELIABILITY_RESPONSE_DAYS = {"high": 1, "medium": 2, "low": 3}
RELIABILITY_ACCEPT_PCT = {"high": 95, "medium": 80, "low": 60}
RELIABILITY_NO_SHOW_PCT = {"high": 5, "medium": 15, "low": 30}
RELIABILITY_HINT = {"high": "reliable history", "medium": "mixed feedback", "low": "no reviews"}

CONDITION_HINTS = {
    "eq_projector_4k": "lamp hours unknown, suggest test",
    "eq_screen_24": "in good condition, suggest test",
    "eq_flatscreen_55": "one unit shows signs of wear, suggest test",
    "eq_pa_sound": "audio channels unknown, suggest test",
    "eq_big_screen": "cast support unknown, suggest test",
    "eq_outdoor_screen": "rigging integrity unknown, inspect before rig",
    "eq_marquee_6x4": "ballast condition unknown, inspect before rig",
    "eq_distro_32a": "in good condition, suggest test",
    "eq_cable_kit": "in good condition",
    "eq_generator_6kva": "in good condition",
    "eq_casting_kit": "in good condition",
    "eq_gaa_plus_pass": "subscription must be activated before match day",
    "eq_4g_backup": "in good condition",
}


# ---------------------------------------------------------------------------
# Database schema (pydantic v2)
# ---------------------------------------------------------------------------


class Venue(BaseModel):
    """Global state container for the venue and the episode."""

    venue_id: str = Field(default="hurlers_rest_001", description="Fixed venue identifier.")
    day: int = Field(default=0, ge=0, description="Current simulation day 0..32; advance_day increments it.")
    cash: float = Field(default=20000.0, ge=0, description="Venue funds in euros; costs reduce it, revenue increases it.")
    cumulative_profit: float = Field(default=0.0, description="Running net profit; winning requires >= 2500.")
    reputation_band: str = Field(default="steady", description="Visible reputation band only: struggling, steady, popular, renowned.")
    event_id: Optional[str] = Field(default=None, description="Active Match Day event id, or null when no event exists.")
    budget_allocation: float = Field(default=6500.0, ge=0, description="Total committed contractor + equipment budget allocation.")
    budget_remaining: float = Field(default=6500.0, ge=0, description="Euro remaining in the committed contractor + equipment budget.")
    incident_count: int = Field(default=0, ge=0, description="Safety/quality incidents; must be 0 to win.")
    notes: List[str] = Field(default_factory=list, description="Free-text hypotheses via record_hypothesis; never interpreted.")
    marquee_installed: bool = Field(default=False, description="Whether the marquee is currently erected.")
    outdoor_screen_installed: bool = Field(default=False, description="Whether the outdoor LED screen is currently rigged.")
    marquee_rigged_safely: bool = Field(default=False, description="Marquee rig completed without damage.")
    outdoor_screen_rigged_safely: bool = Field(default=False, description="Outdoor screen rig completed without damage.")
    marquee_derigged: bool = Field(default=False, description="Marquee de-rigged without damage.")
    outdoor_screen_derigged: bool = Field(default=False, description="Outdoor screen de-rigged without damage.")


class Space(BaseModel):
    """A bookable area within the venue."""

    space_id: str = Field(..., description="Bookable area id: function_room, beer_garden, or foyer.")
    name: str = Field(..., description="Display name of the space.")
    capacity: int = Field(..., ge=0, description="Maximum patron capacity.")
    outdoor: bool = Field(default=False, description="True for outdoor spaces exposed to MUTA weather gates.")
    mains_amps: int = Field(..., ge=0, description="Building supply amperage (32A or 16A).")
    power_system_id: Optional[str] = Field(default=None, description="Linked PowerSystem record id, or null.")


class Event(BaseModel):
    """The Match Day event with a Tripleseat-style sales lifecycle."""

    event_id: str = Field(..., description="Stable event id.")
    name: str = Field(..., description="Display name of the event.")
    status: str = Field(default="prospect", description="prospect|tentative|definite|closed|lost.")
    event_date: int = Field(default=30, ge=0, description="Day number of the event (30).")
    event_start: str = Field(default="15:00", description="Kickoff time HH:MM.")
    event_end: str = Field(default="19:00", description="Scheduled end time HH:MM.")
    setup_time: int = Field(default=60, ge=0, description="Setup buffer in minutes before event_start.")
    teardown_time: int = Field(default=60, ge=0, description="Teardown buffer in minutes after event_end.")
    guest_count: int = Field(default=0, ge=0, description="Visible booked headcount.")
    expected_attendance: int = Field(default=0, ge=0, description="Attendance used for revenue; raised by commissioning tests.")
    definite_by_day: int = Field(default=26, ge=0, description="Hidden deadline by which the event must be DEFINITE.")
    kickoff_min: int = Field(default=900, ge=0, description="Kickoff in minutes from midnight (15:00).")
    event_style: str = Field(default="Sports Screening", description="Constant event style.")
    location_id: int = Field(default=901, ge=0, description="Tripleseat-style location id.")
    account_id: int = Field(default=702, ge=0, description="Tripleseat-style account id.")


class Function(BaseModel):
    """A time-blocked work package inside the event (Ungerboeck/Momentus style)."""

    function_id: str = Field(..., description="Stable function id.")
    event_id: str = Field(..., description="Parent Event id.")
    name: str = Field(..., description="Display name.")
    function_type: str = Field(..., description="setup|power_install|av_test|rig|sound_check|screening|teardown.")
    space_id: Optional[str] = Field(default=None, description="Space id, or null for event-wide functions.")
    start_day: int = Field(..., ge=0, description="Day the function starts.")
    start_min: int = Field(..., ge=0, description="Start time in minutes from midnight.")
    end_min: int = Field(..., ge=0, description="End time in minutes from midnight.")
    status: str = Field(default="planning", description="planning|ready|canceled|completed.")
    required_roles: List[str] = Field(default_factory=list, description="Contractor roles needed.")
    required_equipment: List[str] = Field(default_factory=list, description="Equipment item ids that must be on site.")
    required_power_cert: bool = Field(default=False, description="True when execution is blocked until power is certified.")
    weather_gated: bool = Field(default=False, description="True for marquee/outdoor rig functions gated by MUTA weather.")
    agreed_attendance: int = Field(default=0, ge=0, description="Expected patrons at that function.")


class Contractor(BaseModel):
    """External supplier directory entry (Rentman/Ungerboeck style)."""

    contractor_id: str = Field(..., description="Stable contractor id.")
    name: str = Field(..., description="Display name.")
    category: str = Field(..., description="av_tech|electrician|rigging|marquee|sound.")
    services: List[str] = Field(default_factory=list, description="Service codes offered.")
    rates: Dict[str, float] = Field(default_factory=dict, description="Per-role rates in euros.")
    working_hours: Dict[str, int] = Field(default_factory=dict, description="{start, end} daily availability in hours.")
    certifications: List[str] = Field(default_factory=list, description="Certification codes.")
    lead_time_days: int = Field(default=0, ge=0, description="Hidden minimum notice in days.")
    reliability_band: str = Field(default="medium", description="Hidden reliability band.")
    on_site_today: bool = Field(default=False, description="True while a confirmed booking is in progress today.")


class ContractorBooking(BaseModel):
    """A crew assignment to a function (Rentman ProjectCrew/Invitation style)."""

    booking_id: str = Field(..., description="Stable booking id.")
    contractor_id: str = Field(..., description="FK to Contractor.")
    function_id: str = Field(..., description="FK to Function.")
    role: str = Field(..., description="Role performed.")
    start_day: int = Field(..., ge=0, description="Planned start day.")
    start_min: int = Field(..., ge=0, description="Planned start time in minutes from midnight.")
    end_min: int = Field(..., ge=0, description="Planned end time in minutes from midnight.")
    rate: float = Field(default=0.0, description="Effective rate for the booking (includes surcharge/premium).")
    quote_total: float = Field(default=0.0, description="Total quote amount in euros.")
    deposit_amount: float = Field(default=0.0, description="Required deposit amount in euros.")
    status: str = Field(default="requested", description="requested|confirmed|declined|on_site|completed|cancelled.")
    quote_ref: str = Field(default="", description="Quote id from request_contractor_quote.")
    deposit_paid: bool = Field(default=False, description="True when a required deposit has been paid.")
    no_show: bool = Field(default=False, description="Hidden flag set by advance_day for no-shows.")


class EquipmentItem(BaseModel):
    """Rental catalogue entry (Rentman Equipment style)."""

    item_id: str = Field(..., description="Stable item id.")
    name: str = Field(..., description="Display name.")
    category: str = Field(..., description="projector|flatscreen|sound|big_screen|marquee|outdoor_screen|power|network|pass.")
    stock: int = Field(..., ge=0, description="Units owned by the supplier.")
    daily_rate: float = Field(..., ge=0, description="Rental rate in euros per day.")
    deposit_pct: float = Field(default=0.0, ge=0, le=1, description="Deposit fraction due at confirmation.")
    power_draw_kw: float = Field(default=0.0, ge=0, description="Power draw in kilowatts.")
    specs: Dict[str, object] = Field(default_factory=dict, description="Visible specs.")
    condition: Dict[str, object] = Field(default_factory=dict, description="Hidden latent condition, revealed only by tests.")
    in_repair: bool = Field(default=False, description="Hidden flag; when true the unit is unavailable.")
    repair_until_day: Optional[int] = Field(default=None, description="Hidden day repairs complete.")


class PlanPoint(BaseModel):
    """A single day/minute time point (Rentman plan period)."""

    day: int = Field(..., ge=0, description="Day number.")
    min: int = Field(..., ge=0, description="Minute from midnight.")


class EquipmentBooking(BaseModel):
    """Equipment planned on the event (Rentman ProjectEquipment style)."""

    booking_id: str = Field(..., description="Stable booking id.")
    item_id: str = Field(..., description="FK to EquipmentItem.")
    quantity: int = Field(..., ge=0, description="Planned units.")
    planperiod_start: PlanPoint = Field(..., description="Plan period start.")
    planperiod_end: PlanPoint = Field(..., description="Plan period end.")
    unit_price: float = Field(default=0.0, ge=0, description="Agreed daily rate.")
    status: str = Field(default="pending", description="pending|confirmed|delivered|returned|cancelled.")
    has_missings: bool = Field(default=False, description="True when quantity exceeds available stock.")
    warehouse_reservations: int = Field(default=0, ge=0, description="Stock units reserved after confirmation.")
    subrent_of: Optional[str] = Field(default=None, description="Set when a shortage is resolved by sub-renting.")
    subrent_reservations: int = Field(default=0, ge=0, description="Units sub-rented from the hidden pool.")
    serial_numbers: List[str] = Field(default_factory=list, description="Delivered unit serials.")
    delivered_on_day: Optional[int] = Field(default=None, description="Day the units arrived.")
    function_id: Optional[str] = Field(default=None, description="Function the booking is assigned to.")
    num_days: int = Field(default=0, ge=0, description="Number of rental days in the plan period.")
    total_cost: float = Field(default=0.0, description="Total committed rental cost.")
    remaining_cost: float = Field(default=0.0, description="Cost remaining to be invoiced (after deposit).")
    deposit_paid: bool = Field(default=False, description="True when the item deposit was paid at confirmation.")


class ChecklistItem(BaseModel):
    """A commissioning/test task in the readiness checklist."""

    task_id: str = Field(..., description="Stable task id.")
    name: str = Field(..., description="Display name.")
    function_id: Optional[str] = Field(default=None, description="Owning Function id, bound when the function is created.")
    requires_equipment: List[str] = Field(default_factory=list, description="Equipment item ids that must be delivered.")
    requires_role: Optional[str] = Field(default=None, description="Contractor role that must be on site.")
    requires_power_cert: bool = Field(default=False, description="Blocked until the space power system is certified.")
    weather_gated: bool = Field(default=False, description="Blocked until MUTA weather gates are safe.")
    duration_min: int = Field(default=60, ge=0, description="How long the task takes on site in minutes.")
    status: str = Field(default="pending", description="pending|ready|passed|failed.")
    critical: bool = Field(default=False, description="Critical tasks must pass for the event to run safely.")
    result: Optional[Dict[str, object]] = Field(default=None, description="Result populated by tests/inspections.")
    seed_function_type: str = Field(default="", description="Hidden: function type that owns this task.")
    seed_space_id: Optional[str] = Field(default=None, description="Hidden: space hint used when binding to a function.")


class PowerSystem(BaseModel):
    """Temporary electrical installation per space (BS 7909)."""

    power_system_id: str = Field(..., description="Stable power system id.")
    space_id: str = Field(..., description="FK to Space.")
    design_status: str = Field(default="none", description="none|designed.")
    installed: bool = Field(default=False, description="Distribution installed by an electrician.")
    load_kw: float = Field(default=0.0, ge=0, description="Computed connected load in kilowatts.")
    capacity_kw: float = Field(default=3.7, ge=0, description="Derived supply capacity in kilowatts.")
    upgraded: bool = Field(default=False, description="True when a 32A distro or generator is hired and installed.")
    tested: bool = Field(default=False, description="RCD/earth loop tests run.")
    certified: bool = Field(default=False, description="BS 7909 completion certificate issued.")
    certificate_ref: Optional[str] = Field(default=None, description="Issued certificate reference.")


class Invoice(BaseModel):
    """Cost/income ledger entry."""

    invoice_id: str = Field(..., description="Stable invoice id.")
    kind: str = Field(..., description="contractor|equipment|deposit|penalty|revenue.")
    amount: float = Field(..., description="Euro amount.")
    status: str = Field(default="open", description="open|paid|void.")
    day: int = Field(..., ge=0, description="Day the invoice was created.")
    notes: str = Field(default="", description="Free-text note.")


class Weather(BaseModel):
    """Daily weather reading (exact values hidden)."""

    day: int = Field(..., ge=0, description="Day for the weather reading.")
    wind_mph: float = Field(..., ge=0, description="Hidden exact wind speed in mph.")
    rain_mm: float = Field(..., ge=0, description="Hidden exact rainfall in mm.")
    temp_c: float = Field(..., description="Hidden exact temperature in Celsius.")
    forecast_band: str = Field(..., description="Visible forecast band.")


class Counters(BaseModel):
    """Deterministic id counters."""

    function_seq: int = Field(default=0, ge=0, description="Function id counter.")
    contractor_booking_seq: int = Field(default=0, ge=0, description="Contractor booking id counter.")
    equipment_booking_seq: int = Field(default=0, ge=0, description="Equipment booking id counter.")
    quote_seq: int = Field(default=0, ge=0, description="Quote id counter.")
    invoice_seq: int = Field(default=0, ge=0, description="Invoice id counter.")
    cert_seq: int = Field(default=0, ge=0, description="Certificate ref counter.")


# ---------------------------------------------------------------------------
# Default seed data
# ---------------------------------------------------------------------------


def _default_spaces() -> Dict[str, Space]:
    return {
        "function_room": Space(space_id="function_room", name="Function Room", capacity=80, outdoor=False, mains_amps=32, power_system_id="ps_function_room"),
        "beer_garden": Space(space_id="beer_garden", name="Beer Garden", capacity=60, outdoor=True, mains_amps=16, power_system_id="ps_beer_garden"),
        "foyer": Space(space_id="foyer", name="Foyer", capacity=20, outdoor=False, mains_amps=16, power_system_id=None),
    }


def _default_power_systems() -> Dict[str, PowerSystem]:
    return {
        "ps_function_room": PowerSystem(power_system_id="ps_function_room", space_id="function_room", design_status="none", capacity_kw=7.3),
        "ps_beer_garden": PowerSystem(power_system_id="ps_beer_garden", space_id="beer_garden", design_status="none", capacity_kw=3.7),
    }


def _default_contractors() -> Dict[str, Contractor]:
    return {
        "con_emerald_av": Contractor(
            contractor_id="con_emerald_av", name="Emerald AV Solutions", category="av_tech",
            services=["projector_setup", "flatscreen_setup", "sound_setup", "gaa_plus_setup"],
            rates={"av_tech": 85, "spr_work": 60}, working_hours={"start": 8, "end": 18},
            certifications=["public_liability", "pat_testing", "spr_qualified"],
            lead_time_days=3, reliability_band="high",
        ),
        "con_bigscreen": Contractor(
            contractor_id="con_bigscreen", name="BigScreen Hire Ltd", category="av_tech",
            services=["projector_setup", "flatscreen_setup", "gaa_plus_setup"],
            rates={"av_tech": 120}, working_hours={"start": 8, "end": 18},
            certifications=["public_liability", "pat_testing"],
            lead_time_days=3, reliability_band="high",
        ),
        "con_kk_rigging": Contractor(
            contractor_id="con_kk_rigging", name="Kilkenny Rigging Co.", category="rigging",
            services=["screen_rig", "marquee_install", "marquee_derig"],
            rates={"rigger": 150, "marquee_crew": 150}, working_hours={"start": 8, "end": 18},
            certifications=["public_liability", "working_at_height", "mewp"],
            lead_time_days=5, reliability_band="high",
        ),
        "con_paddy_power": Contractor(
            contractor_id="con_paddy_power", name="Paddy Power & Light", category="electrician",
            services=["power_install", "power_cert"],
            rates={"electrician": 95, "spr_work": 60}, working_hours={"start": 8, "end": 18},
            certifications=["public_liability", "pat_testing", "spr_qualified"],
            lead_time_days=4, reliability_band="high",
        ),
        "con_westmeath_marquee": Contractor(
            contractor_id="con_westmeath_marquee", name="Westmeath Marquee Hire", category="marquee",
            services=["marquee_install", "marquee_derig"],
            rates={"marquee_crew": 400}, working_hours={"start": 8, "end": 18},
            certifications=["public_liability"],
            lead_time_days=7, reliability_band="medium",
        ),
        "con_budget_tech": Contractor(
            contractor_id="con_budget_tech", name="Budget Tech Bros", category="av_tech",
            services=["projector_setup", "flatscreen_setup"],
            rates={"av_tech": 45}, working_hours={"start": 8, "end": 18},
            certifications=["public_liability"],
            lead_time_days=1, reliability_band="low",
        ),
        "con_donal_sound": Contractor(
            contractor_id="con_donal_sound", name="Donal's Sound Systems", category="sound",
            services=["sound_setup"],
            rates={"sound_tech": 80}, working_hours={"start": 8, "end": 18},
            certifications=["public_liability", "pat_testing"],
            lead_time_days=2, reliability_band="medium",
        ),
    }


def _default_equipment() -> Dict[str, EquipmentItem]:
    return {
        "eq_projector_4k": EquipmentItem(item_id="eq_projector_4k", name="4K laser projector", category="projector", stock=1, daily_rate=180.0, deposit_pct=0.0, power_draw_kw=0.8, specs={"resolution": "4K", "lamp_hours_unknown": True}, condition={"lamp_hours": 4200}),
        "eq_screen_24": EquipmentItem(item_id="eq_screen_24", name="2.4 m projector screen", category="projector", stock=1, daily_rate=45.0, deposit_pct=0.0, power_draw_kw=0.0, specs={"size_m": 2.4}, condition={}),
        "eq_flatscreen_55": EquipmentItem(item_id="eq_flatscreen_55", name='55" flatscreen', category="flatscreen", stock=3, daily_rate=40.0, deposit_pct=0.0, power_draw_kw=0.15, specs={"size_inch": 55}, condition={"dead_pixels": 1, "hdmi_ports_ok": False}),
        "eq_pa_sound": EquipmentItem(item_id="eq_pa_sound", name="PA + mixer (2x15\")", category="sound", stock=1, daily_rate=150.0, deposit_pct=0.0, power_draw_kw=1.2, specs={"speakers": '2x15"'}, condition={"channel_dropout": True}),
        "eq_big_screen": EquipmentItem(item_id="eq_big_screen", name="3x2 m LED big screen", category="big_screen", stock=1, daily_rate=350.0, deposit_pct=0.0, power_draw_kw=3.5, specs={"size_m": "3x2", "power": "32A"}, condition={"cast_ok": True}),
        "eq_outdoor_screen": EquipmentItem(item_id="eq_outdoor_screen", name="2x1.5 m outdoor LED + stand", category="outdoor_screen", stock=1, daily_rate=220.0, deposit_pct=0.5, power_draw_kw=2.8, specs={"wind_rating_mph": 30, "ip_rating": "IP54"}, condition={"rigging_integrity": True}),
        "eq_marquee_6x4": EquipmentItem(item_id="eq_marquee_6x4", name="6x4 m marquee", category="marquee", stock=1, daily_rate=300.0, deposit_pct=0.5, power_draw_kw=0.0, specs={"wind_rating_mph": 38, "size_m": "6x4"}, condition={"ballast_ok": True}),
        "eq_distro_32a": EquipmentItem(item_id="eq_distro_32a", name="32A distro + RCD board", category="power", stock=1, daily_rate=60.0, deposit_pct=0.0, power_draw_kw=0.0, specs={"amps": 32}, condition={}),
        "eq_cable_kit": EquipmentItem(item_id="eq_cable_kit", name="16A cable/extension kit", category="power", stock=4, daily_rate=15.0, deposit_pct=0.0, power_draw_kw=0.0, specs={"amps": 16}, condition={}),
        "eq_generator_6kva": EquipmentItem(item_id="eq_generator_6kva", name="6 kVA generator", category="power", stock=1, daily_rate=180.0, deposit_pct=0.0, power_draw_kw=0.0, specs={"kva": 6}, condition={}),
        "eq_casting_kit": EquipmentItem(item_id="eq_casting_kit", name="Chromecast/Apple TV kit", category="network", stock=1, daily_rate=10.0, deposit_pct=0.0, power_draw_kw=0.0, specs={"cast_support": True}, condition={}),
        "eq_gaa_plus_pass": EquipmentItem(item_id="eq_gaa_plus_pass", name="GAA+ match-day pass + venue login", category="pass", stock=1, daily_rate=25.0, deposit_pct=0.0, power_draw_kw=0.0, specs={"streaming": "GAA+"}, condition={"subscription_active": False}),
        "eq_4g_backup": EquipmentItem(item_id="eq_4g_backup", name="4G backup router", category="network", stock=1, daily_rate=25.0, deposit_pct=0.0, power_draw_kw=0.0, specs={"bandwidth_mbps": 22}, condition={}),
    }


def _default_checklist() -> Dict[str, ChecklistItem]:
    return {
        "t_power_install": ChecklistItem(task_id="t_power_install", name="Power distribution install (Function Room)", function_id=None, requires_equipment=[], requires_role="electrician", requires_power_cert=False, weather_gated=False, duration_min=120, status="pending", critical=False, seed_function_type="power_install", seed_space_id="function_room"),
        "t_power_install_bg": ChecklistItem(task_id="t_power_install_bg", name="Power distribution install (Beer Garden)", function_id=None, requires_equipment=[], requires_role="electrician", requires_power_cert=False, weather_gated=False, duration_min=120, status="pending", critical=False, seed_function_type="power_install", seed_space_id="beer_garden"),
        "t_power_cert": ChecklistItem(task_id="t_power_cert", name="BS 7909 power certification (Function Room)", function_id=None, requires_equipment=[], requires_role="electrician", requires_power_cert=False, weather_gated=False, duration_min=90, status="pending", critical=True, seed_function_type="power_install", seed_space_id="function_room"),
        "t_power_cert_bg": ChecklistItem(task_id="t_power_cert_bg", name="BS 7909 power certification (Beer Garden)", function_id=None, requires_equipment=[], requires_role="electrician", requires_power_cert=False, weather_gated=False, duration_min=90, status="pending", critical=False, seed_function_type="power_install", seed_space_id="beer_garden"),
        "t_proj_test": ChecklistItem(task_id="t_proj_test", name="Projector test", function_id=None, requires_equipment=["eq_projector_4k"], requires_role="av_tech", requires_power_cert=True, weather_gated=False, duration_min=45, status="pending", critical=False, seed_function_type="av_test", seed_space_id="function_room"),
        "t_flat_test": ChecklistItem(task_id="t_flat_test", name="Flatscreen test (x3 units)", function_id=None, requires_equipment=["eq_flatscreen_55"], requires_role="av_tech", requires_power_cert=True, weather_gated=False, duration_min=45, status="pending", critical=False, seed_function_type="av_test", seed_space_id="function_room"),
        "t_sound_test": ChecklistItem(task_id="t_sound_test", name="Sound system test", function_id=None, requires_equipment=["eq_pa_sound"], requires_role="sound_tech", requires_power_cert=True, weather_gated=False, duration_min=45, status="pending", critical=False, seed_function_type="av_test", seed_space_id="function_room"),
        "t_gaa_plus_test": ChecklistItem(task_id="t_gaa_plus_test", name="GAA+ app test on big screen", function_id=None, requires_equipment=["eq_big_screen", "eq_casting_kit", "eq_gaa_plus_pass"], requires_role="av_tech", requires_power_cert=True, weather_gated=False, duration_min=60, status="pending", critical=True, seed_function_type="av_test", seed_space_id="function_room"),
        "t_marquee_rig": ChecklistItem(task_id="t_marquee_rig", name="Marquee rig (Beer Garden)", function_id=None, requires_equipment=["eq_marquee_6x4"], requires_role="marquee_crew", requires_power_cert=False, weather_gated=True, duration_min=240, status="pending", critical=False, seed_function_type="rig", seed_space_id="beer_garden"),
        "t_outdoor_rig": ChecklistItem(task_id="t_outdoor_rig", name="Outdoor screen rig (Beer Garden)", function_id=None, requires_equipment=["eq_outdoor_screen"], requires_role="rigger", requires_power_cert=False, weather_gated=True, duration_min=240, status="pending", critical=False, seed_function_type="rig", seed_space_id="beer_garden"),
        "t_sound_check": ChecklistItem(task_id="t_sound_check", name="Sound check (Beer Garden)", function_id=None, requires_equipment=["eq_pa_sound"], requires_role="sound_tech", requires_power_cert=True, weather_gated=False, duration_min=45, status="pending", critical=False, seed_function_type="sound_check", seed_space_id="beer_garden"),
        "t_screening": ChecklistItem(task_id="t_screening", name="Screening readiness", function_id=None, requires_equipment=["eq_big_screen"], requires_role=None, requires_power_cert=True, weather_gated=False, duration_min=0, status="pending", critical=True, seed_function_type="screening", seed_space_id="function_room"),
        "t_teardown": ChecklistItem(task_id="t_teardown", name="Indoor teardown", function_id=None, requires_equipment=[], requires_role=None, requires_power_cert=False, weather_gated=False, duration_min=180, status="pending", critical=False, seed_function_type="teardown", seed_space_id="function_room"),
        "t_derig": ChecklistItem(task_id="t_derig", name="Marquee and outdoor screen de-rig", function_id=None, requires_equipment=["eq_marquee_6x4", "eq_outdoor_screen"], requires_role="marquee_crew", requires_power_cert=False, weather_gated=True, duration_min=240, status="pending", critical=False, seed_function_type="teardown", seed_space_id="beer_garden"),
    }


def _default_weather() -> Dict[int, Weather]:
    result: Dict[int, Weather] = {}
    for day in range(0, 33):
        if day in (26, 27):
            wind, rain, band = 10.0, 0.0, "calm / dry"
        elif day == 28:
            wind, rain, band = 22.0, 3.0, "breezy / light_rain"
        elif day == 29:
            wind, rain, band = 26.0, 0.0, "windy / dry"
        elif day == 30:
            wind, rain, band = 18.0, 0.0, "breezy / dry"
        elif day >= 31:
            wind, rain, band = 8.0, 0.0, "calm / dry"
        else:
            wind, rain, band = float(8 + (day % 5)), 0.0, "calm / dry"
        result[day] = Weather(day=day, wind_mph=wind, rain_mm=rain, temp_c=14.0, forecast_band=band)
    return result


class MatchDayState(BaseModel):
    """Top-level scenario model holding the complete venue/event state."""

    venue: Venue = Field(default_factory=Venue, description="Global venue state.")
    episode_seed: int = Field(default=7, ge=0, description="Episode seed used for hidden deterministic rolls.")
    spend_per_head: float = Field(default=70.0, ge=0, description="Bar spend per attending patron.")
    spaces: Dict[str, Space] = Field(default_factory=_default_spaces, description="Bookable spaces by space_id.")
    event: Optional[Event] = Field(default=None, description="The active Match Day event.")
    functions: Dict[str, Function] = Field(default_factory=dict, description="Functions by function_id.")
    contractors: Dict[str, Contractor] = Field(default_factory=_default_contractors, description="Contractor directory.")
    contractor_bookings: Dict[str, ContractorBooking] = Field(default_factory=dict, description="Contractor bookings by booking_id.")
    equipment: Dict[str, EquipmentItem] = Field(default_factory=_default_equipment, description="Equipment catalogue.")
    equipment_bookings: Dict[str, EquipmentBooking] = Field(default_factory=dict, description="Equipment bookings by booking_id.")
    checklist: Dict[str, ChecklistItem] = Field(default_factory=_default_checklist, description="Commissioning checklist by task_id.")
    power_systems: Dict[str, PowerSystem] = Field(default_factory=_default_power_systems, description="Power systems by power_system_id.")
    invoices: Dict[str, Invoice] = Field(default_factory=dict, description="Invoices by invoice_id.")
    weather: Dict[int, Weather] = Field(default_factory=_default_weather, description="Daily hidden weather by day.")
    counters: Counters = Field(default_factory=Counters, description="Deterministic id counters.")


DATABASE_SCHEMA = [
    Venue,
    Space,
    Event,
    Function,
    Contractor,
    ContractorBooking,
    EquipmentItem,
    EquipmentBooking,
    ChecklistItem,
    PowerSystem,
    Invoice,
    Weather,
    PlanPoint,
    Counters,
    MatchDayState,
]


# ---------------------------------------------------------------------------
# Environment class
# ---------------------------------------------------------------------------


class MatchDayOps:
    """Venue-side event operations environment for The Hurlers' Rest."""

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = MatchDayState(**config)

    # -- helpers ---------------------------------------------------------

    def _event_obj(self) -> dict:
        e = self.config.event
        return {
            "id": e.event_id,
            "name": e.name,
            "event_date": _fmt_date(e.event_date),
            "event_date_iso8601": _iso_date(e.event_date),
            "status": e.status.upper(),
            "event_start": _fmt_event_time(e.event_date, e.event_start),
            "event_end": _fmt_event_time(e.event_date, e.event_end),
            "event_start_iso8601": _iso_event_time(e.event_date, e.event_start),
            "event_end_iso8601": _iso_event_time(e.event_date, e.event_end),
            "setup_time": e.setup_time,
            "teardown_time": e.teardown_time,
            "event_style": e.event_style,
            "guest_count": e.guest_count,
            "location_id": e.location_id,
            "account_id": e.account_id,
        }

    def _function_obj(self, fn: Function) -> dict:
        return {
            "function_id": fn.function_id,
            "event_id": fn.event_id,
            "name": fn.name,
            "function_type": fn.function_type,
            "space_id": fn.space_id,
            "start_day": fn.start_day,
            "start_min": fn.start_min,
            "end_min": fn.end_min,
            "status": fn.status,
            "required_roles": list(fn.required_roles),
            "required_equipment": list(fn.required_equipment),
            "required_power_cert": fn.required_power_cert,
            "weather_gated": fn.weather_gated,
            "agreed_attendance": fn.agreed_attendance,
        }

    def _power_system_obj(self, ps: PowerSystem) -> dict:
        return {
            "power_system_id": ps.power_system_id,
            "space_id": ps.space_id,
            "design_status": ps.design_status,
            "installed": ps.installed,
            "load_kw": ps.load_kw,
            "capacity_kw": ps.capacity_kw,
            "upgraded": ps.upgraded,
            "tested": ps.tested,
            "certified": ps.certified,
            "certificate_ref": ps.certificate_ref,
        }

    def _ps_for_space(self, space_id: str) -> Optional[PowerSystem]:
        for ps in self.config.power_systems.values():
            if ps.space_id == space_id:
                return ps
        return None

    def _new_invoice(self, kind: str, amount: float, day: int, notes: str, status: str = "open") -> Invoice:
        self.config.counters.invoice_seq += 1
        inv = Invoice(
            invoice_id=f"inv_{self.config.counters.invoice_seq:03d}",
            kind=kind,
            amount=round(float(amount), 2),
            status=status,
            day=day,
            notes=notes,
        )
        self.config.invoices[inv.invoice_id] = inv
        return inv

    def _offered_roles(self, contractor: Contractor) -> set:
        roles = set()
        for s in contractor.services:
            r = SERVICE_TO_ROLE.get(s)
            if r:
                roles.add(r)
        return roles

    def _contractor_deposit_required(self, contractor: Contractor) -> bool:
        return contractor.category in ("marquee", "rigging")

    def _equipment_available(self, item_id: str, start_day: int, end_day: int) -> int:
        item = self.config.equipment.get(item_id)
        if item is None:
            return 0
        if item.in_repair:
            return 0
        booked = 0
        for b in self.config.equipment_bookings.values():
            if b.item_id == item_id and b.status in ("pending", "confirmed", "delivered"):
                if b.planperiod_start.day <= end_day and start_day <= b.planperiod_end.day:
                    booked += b.quantity
        return max(0, item.stock - booked)

    def _item_subrented(self, item_id: str) -> bool:
        for b in self.config.equipment_bookings.values():
            if b.item_id == item_id and b.subrent_reservations > 0 and b.status in ("confirmed", "delivered", "returned"):
                return True
        return False

    def _equipment_on_site(self, item_id: str, day: int) -> bool:
        for b in self.config.equipment_bookings.values():
            if b.item_id == item_id and b.status == "delivered":
                if b.delivered_on_day is not None and b.delivered_on_day <= day:
                    return True
        return False

    def _role_on_site(self, function_id: str, role: str, day: int) -> bool:
        for b in self.config.contractor_bookings.values():
            if b.function_id == function_id and b.role == role and b.status in ("confirmed", "on_site", "completed") and b.start_day == day and not b.no_show:
                return True
        return False

    def _spr_electrician_on_site(self, space_id: str, day: int) -> Optional[Contractor]:
        for b in self.config.contractor_bookings.values():
            if b.start_day == day and not b.no_show and b.status in ("confirmed", "on_site", "completed"):
                c = self.config.contractors.get(b.contractor_id)
                if c and c.category == "electrician" and "spr_qualified" in c.certifications:
                    fn = self.config.functions.get(b.function_id)
                    if fn and fn.space_id == space_id:
                        return c
        return None

    def _load_kw(self, ps: PowerSystem) -> float:
        total = 0.0
        for b in self.config.equipment_bookings.values():
            if b.status in ("confirmed", "delivered", "returned") and b.function_id:
                fn = self.config.functions.get(b.function_id)
                if fn and fn.space_id == ps.space_id:
                    item = self.config.equipment.get(b.item_id)
                    if item:
                        total += item.power_draw_kw * b.quantity
        return round(total, 2)

    def _capacity_kw(self, ps: PowerSystem) -> float:
        has_distro = False
        has_gen = False
        for b in self.config.equipment_bookings.values():
            if b.status in ("confirmed", "delivered", "returned") and b.function_id:
                fn = self.config.functions.get(b.function_id)
                if fn and fn.space_id == ps.space_id:
                    if b.item_id == "eq_distro_32a":
                        has_distro = True
                    if b.item_id == "eq_generator_6kva":
                        has_gen = True
        ps.upgraded = has_distro or has_gen
        if has_gen:
            cap = 9.0
        elif has_distro:
            cap = 7.3
        else:
            cap = ps.capacity_kw
        ps.capacity_kw = cap
        return cap

    def _weather_ok_for_task(self, task: ChecklistItem, day: int) -> bool:
        w = self.config.weather.get(day)
        if w is None:
            return True
        if task.task_id == "t_marquee_rig":
            return w.wind_mph <= 25 and w.rain_mm < 5
        if task.task_id == "t_outdoor_rig":
            return w.wind_mph <= 20
        return True

    def _bandwidth_mbps(self, day: int) -> float:
        if self._equipment_on_site("eq_4g_backup", day):
            return 22.0
        if day == 30:
            return 9.0
        return 18.0

    def _quality_factor(self) -> float:
        critical_total = sum(1 for t in self.config.checklist.values() if t.critical)
        critical_passed = sum(1 for t in self.config.checklist.values() if t.critical and t.status == "passed")
        base = 0.6 + 0.15 * critical_passed
        if critical_total > 0:
            base = min(base, 1.0)
        base = max(0.2, base - 0.2 * self.config.venue.incident_count)
        return round(base, 2)

    def _function_ready(self, fn: Function) -> bool:
        for role in fn.required_roles:
            found = False
            for b in self.config.contractor_bookings.values():
                if b.function_id == fn.function_id and b.role == role and b.status == "confirmed":
                    found = True
                    break
            if not found:
                return False
        for item_id in fn.required_equipment:
            found = False
            for b in self.config.equipment_bookings.values():
                if b.function_id == fn.function_id and b.item_id == item_id and b.status == "confirmed":
                    found = True
                    break
            if not found:
                return False
        return True

    def _can_execute(self, fn: Function, day: int) -> bool:
        if fn.status != "ready":
            return False
        if fn.start_day > day:
            return False
        # Rig functions are executed explicitly via run_av_test.
        if fn.function_type == "rig":
            return False
        # Weather gate
        if fn.weather_gated:
            w = self.config.weather.get(day)
            if w is None:
                return False
            need_marquee_gate = any(i == "eq_marquee_6x4" for i in fn.required_equipment)
            need_outdoor_gate = any(i == "eq_outdoor_screen" for i in fn.required_equipment)
            if fn.function_type == "teardown" and fn.space_id == "beer_garden":
                need_marquee_gate = need_marquee_gate or self.config.venue.marquee_installed
                need_outdoor_gate = need_outdoor_gate or self.config.venue.outdoor_screen_installed
            if need_marquee_gate and not (w.wind_mph <= 25 and w.rain_mm < 5):
                return False
            if need_outdoor_gate and not (w.wind_mph <= 20):
                return False
        # Power cert gate
        if fn.required_power_cert:
            ps = self._ps_for_space(fn.space_id) if fn.space_id else None
            if not ps or not ps.certified:
                return False
        # Roles on site
        for role in fn.required_roles:
            if not self._role_on_site(fn.function_id, role, day):
                return False
        # Equipment delivered
        for item_id in fn.required_equipment:
            if not self._equipment_on_site(item_id, day):
                return False
        return True

    def _invoice_contractor_booking(self, b: ContractorBooking, day: int) -> None:
        amount = b.quote_total - (b.deposit_amount if b.deposit_paid else 0)
        if amount > 0:
            c = self.config.contractors.get(b.contractor_id)
            name = c.name if c else b.contractor_id
            inv = self._new_invoice("contractor", amount, day, f"{name} - {b.role}")
            self.config.venue.cumulative_profit -= amount
            return inv
        return None

    def _serial_numbers(self, b: EquipmentBooking) -> List[str]:
        prefix = {
            "eq_projector_4k": "PRJ", "eq_screen_24": "SCR", "eq_flatscreen_55": "FL",
            "eq_pa_sound": "PA", "eq_big_screen": "LED", "eq_outdoor_screen": "OS",
            "eq_marquee_6x4": "MQ", "eq_distro_32a": "DS", "eq_cable_kit": "CB",
            "eq_generator_6kva": "GN", "eq_casting_kit": "CS", "eq_gaa_plus_pass": "GP",
            "eq_4g_backup": "4G",
        }.get(b.item_id, "EQ")
        return [f"{prefix}-{1000 + i}" for i in range(b.quantity)]

    def _execute_function(self, fn: Function, day: int, events: List[dict]) -> None:
        v = self.config.venue
        fn.status = "completed"
        # Complete contractor bookings and invoice contractor time.
        for b in self.config.contractor_bookings.values():
            if b.function_id == fn.function_id and b.status == "on_site" and b.start_day == day and not b.no_show:
                b.status = "completed"
                c = self.config.contractors.get(b.contractor_id)
                if c:
                    c.on_site_today = True
                inv = self._invoice_contractor_booking(b, day)
                if inv is not None:
                    events.append({"type": "invoice", "invoice_id": inv.invoice_id, "kind": "contractor", "amount": inv.amount, "status": inv.status})
        # Power install completes installation and its tasks.
        if fn.function_type == "power_install" and fn.space_id:
            ps = self._ps_for_space(fn.space_id)
            if ps:
                ps.installed = True
            for task in self.config.checklist.values():
                if task.function_id == fn.function_id and task.task_id.startswith("t_power_install"):
                    task.status = "passed"
        # Screening: accrue bar revenue and mark screening readiness.
        if fn.function_type == "screening":
            critical_failed = any(t.critical and t.task_id != "t_screening" and t.status != "passed" for t in self.config.checklist.values())
            if critical_failed:
                v.incident_count += 1
                cost = 500.0
                v.cash -= cost
                v.cumulative_profit -= cost
                events.append({"type": "incident", "detail": "Unfixed critical task at screening", "cost": cost})
            quality = self._quality_factor()
            expected = max(0, self.config.event.expected_attendance if self.config.event else 0)
            revenue = round(expected * self.config.spend_per_head * quality, 2)
            v.cash += revenue
            v.cumulative_profit += revenue
            inv = self._new_invoice("revenue", revenue, day, "Bar revenue at screening", status="paid")
            events.append({"type": "revenue", "invoice_id": inv.invoice_id, "amount": revenue, "quality_factor": quality})
            for task in self.config.checklist.values():
                if task.function_id == fn.function_id and task.seed_function_type == "screening":
                    task.status = "passed"
        # Teardown / de-rig.
        if fn.function_type == "teardown":
            if fn.space_id == "beer_garden":
                if v.marquee_installed:
                    v.marquee_installed = False
                    v.marquee_derigged = True
                if v.outdoor_screen_installed:
                    v.outdoor_screen_installed = False
                    v.outdoor_screen_derigged = True
                for task in self.config.checklist.values():
                    if task.function_id == fn.function_id and task.seed_function_type == "teardown" and task.seed_space_id == "beer_garden":
                        task.status = "passed"
            else:
                for task in self.config.checklist.values():
                    if task.function_id == fn.function_id and task.seed_function_type == "teardown" and task.seed_space_id != "beer_garden":
                        task.status = "passed"

    def _resolve_task(self, task: ChecklistItem, fn: Function, day: int) -> Dict[str, object]:
        w = self.config.weather.get(day)
        if task.task_id == "t_proj_test":
            if self._item_subrented("eq_projector_4k"):
                return {"verdict": "PASSED", "symptoms": ["4K projector displays test pattern correctly", "Replacement unit lamp hours within spec", "No flicker after 30-minute warm-up"], "likely_fix": None}
            lamp = int(self.config.equipment["eq_projector_4k"].condition.get("lamp_hours", 0))
            if lamp >= 4000:
                return {"verdict": "FAILED", "symptoms": ["Image flickers after ~20 minutes warm-up", f"Lamp hours near end of life ({lamp} hrs reported)"], "likely_fix": "Replace the projector lamp or sub a replacement projector unit", "incident_risk": "REQUIRED if unfixed by kickoff"}
            return {"verdict": "PASSED", "symptoms": ["4K projector displays test pattern correctly", "No flicker"], "likely_fix": None}
        if task.task_id == "t_flat_test":
            if self._item_subrented("eq_flatscreen_55"):
                return {"verdict": "PASSED", "symptoms": ["All three screens display test pattern correctly", "Replacement unit supplied for worn unit"], "likely_fix": None}
            item = self.config.equipment["eq_flatscreen_55"]
            if item.condition.get("hdmi_ports_ok", True) is False or int(item.condition.get("dead_pixels", 0)) > 0:
                return {"verdict": "FAILED", "symptoms": ["Unit #2 shows a dead pixel cluster", "Unit #2 HDMI port 2 is dead"], "likely_fix": "Sub a replacement flatscreen", "incident_risk": "REQUIRED if unfixed by kickoff"}
            return {"verdict": "PASSED", "symptoms": ["All three screens display test pattern correctly"], "likely_fix": None}
        if task.task_id in ("t_sound_test", "t_sound_check"):
            if self._item_subrented("eq_pa_sound"):
                return {"verdict": "PASSED", "symptoms": ["PA and mixer pass a full-range sweep", "All channels clean"], "likely_fix": None}
            item = self.config.equipment["eq_pa_sound"]
            if item.condition.get("channel_dropout", False):
                return {"verdict": "FAILED", "symptoms": ["Channel 3 drops out intermittently at moderate volume"], "likely_fix": "Sub a replacement PA or service the mixer", "incident_risk": "REQUIRED if unfixed by kickoff"}
            return {"verdict": "PASSED", "symptoms": ["PA and mixer pass a full-range sweep"], "likely_fix": None}
        if task.task_id == "t_gaa_plus_test":
            bandwidth = self._bandwidth_mbps(day)
            if bandwidth >= 15:
                return {"verdict": "PASSED", "symptoms": ["GAA+ signed in on venue account (pass active)", f"Stream plays cleanly; bandwidth measured {bandwidth:.0f} Mbps at test time (threshold 15 Mbps)", "Casting stable across 15-minute test"], "likely_fix": None}
            return {"verdict": "FAILED", "symptoms": ["GAA+ signed in on venue account (pass active)", "Stream plays for ~40s then buffers; casting drops to home screen twice", f"Bandwidth measured {bandwidth:.0f} Mbps at test time (threshold 15 Mbps)"], "likely_fix": "Retest later in the day or add network capacity (4G backup router item)", "incident_risk": "CRITICAL if unfixed by kickoff"}
        if task.task_id == "t_marquee_rig":
            item = self.config.equipment["eq_marquee_6x4"]
            ballast_ok = item.condition.get("ballast_ok", True)
            if ballast_ok:
                wind = w.wind_mph if w else 0
                return {"verdict": "PASSED", "symptoms": ["Marquee frame erected and anchored", "Ballast checked per MUTA guidance", f"Wind at site {wind:.0f} mph within 25 mph limit"] , "likely_fix": None}
            return {"verdict": "FAILED", "symptoms": ["Ballast insufficient for forecast wind"], "likely_fix": "Add ballast and re-inspect", "incident_risk": "STRUCTURE if rigged unfixed"}
        if task.task_id == "t_outdoor_rig":
            item = self.config.equipment["eq_outdoor_screen"]
            ok = item.condition.get("rigging_integrity", True)
            if ok:
                wind = w.wind_mph if w else 0
                return {"verdict": "PASSED", "symptoms": ["Outdoor screen rigged on MEWP-rated stand", "Wind at site {:.0f} mph within 20 mph limit".format(wind), "Clamps torqued and safety lanyards fitted"], "likely_fix": None}
            return {"verdict": "FAILED", "symptoms": ["Rigging integrity suspect on stand clamps"], "likely_fix": "Re-torque clamps and re-inspect", "incident_risk": "STRUCTURE if rigged unfixed"}
        # Fallback for tasks resolved by other flows.
        return {"verdict": "PASSED", "symptoms": [f"{task.name} completed"], "likely_fix": None}

    # -- tools -------------------------------------------------------------

    @tool
    def view_dashboard(self) -> dict:
        """Read-only global snapshot of the venue and event.

        Returns:
            Dictionary with day, cash, cumulative profit, reputation band,
            event status, budget remaining, incident count, pending quotes,
            and tasks due today.
        """
        v = self.config.venue
        event = self.config.event
        if v.incident_count > 0:
            band = "struggling"
        else:
            critical_passed = sum(1 for t in self.config.checklist.values() if t.critical and t.status == "passed")
            if critical_passed >= 3:
                band = "renowned"
            elif critical_passed >= 2:
                band = "popular"
            else:
                band = "steady"
        pending = sorted(b.quote_ref for b in self.config.contractor_bookings.values() if b.status == "requested" and b.quote_ref)
        due = []
        for t in self.config.checklist.values():
            if t.status == "pending" and t.function_id and t.function_id in self.config.functions:
                fn = self.config.functions[t.function_id]
                if fn.start_day == v.day and fn.status in ("planning", "ready"):
                    due.append(t.task_id)
        due.sort()
        return {
            "day": v.day,
            "cash": v.cash,
            "cumulative_profit": v.cumulative_profit,
            "reputation_band": band,
            "event_status": event.status.upper() if event else None,
            "budget_remaining": v.budget_remaining,
            "incident_count": v.incident_count,
            "pending_quotes": pending,
            "tasks_due_today": due,
        }

    @tool
    def create_event(self, name: Optional[str] = None, event_date: int = 30, kickoff: str = "15:00") -> dict:
        """Create the Match Day event with status PROSPECT.

        Args:
            name: Display name for the event.
            event_date: Day number for the event (default 30).
            kickoff: Kickoff time as HH:MM (default 15:00).

        Returns:
            Tripleseat-style Event object.
        """
        v = self.config.venue
        if v.event_id is not None:
            return {"error": "EVENT_EXISTS", "message": "An active Match Day event already exists."}
        evt = Event(
            event_id="evt_matchday_001",
            name=name if name else "All-Ireland Final Match Day",
            status="prospect",
            event_date=event_date,
            event_start=kickoff,
            event_end="19:00",
        )
        self.config.event = evt
        v.event_id = evt.event_id
        return self._event_obj()

    @tool
    def update_event(self, event_id: str, status: Optional[str] = None, guest_count: Optional[int] = None) -> dict:
        """Advance the event lifecycle and optionally update guest_count.

        Args:
            event_id: Event to update.
            status: Target status (tentative, definite, or closed).
            guest_count: New booked headcount, if provided.

        Returns:
            Updated Tripleseat-style Event object.
        """
        event = self.config.event
        if event is None or event.event_id != event_id:
            return {"error": "EVENT_NOT_FOUND", "event_id": event_id}
        if status:
            target = status.lower()
            order = {"prospect": 0, "tentative": 1, "definite": 2, "closed": 3, "lost": -1}
            cur = order.get(event.status, 0)
            nxt = order.get(target, 0)
            if target in ("prospect", "lost"):
                return {"error": "INVALID_STATUS_TRANSITION", "from": event.status.upper(), "to": target.upper()}
            if target == "closed":
                teardown_tasks = [t for t in self.config.checklist.values() if t.seed_function_type == "teardown"]
                if event.status != "definite" or not teardown_tasks or not all(t.status == "passed" for t in teardown_tasks):
                    return {"error": "INVALID_STATUS_TRANSITION", "from": event.status.upper(), "to": "CLOSED"}
                event.status = "closed"
            elif target == "definite":
                if event.status != "tentative":
                    return {"error": "INVALID_STATUS_TRANSITION", "from": event.status.upper(), "to": "DEFINITE"}
                if self.config.venue.day > event.definite_by_day:
                    return {"error": "LOST_AFTER_DEADLINE", "message": "The event must be DEFINITE by Day 26."}
                event.status = "definite"
            elif target == "tentative":
                if event.status != "prospect":
                    return {"error": "INVALID_STATUS_TRANSITION", "from": event.status.upper(), "to": "TENTATIVE"}
                event.status = "tentative"
            else:
                return {"error": "INVALID_STATUS_TRANSITION", "from": event.status.upper(), "to": target.upper()}
        if guest_count is not None:
            event.guest_count = max(0, int(guest_count))
            if event.expected_attendance < event.guest_count:
                event.expected_attendance = event.guest_count
        return self._event_obj()

    @tool
    def view_event(self, event_id: str) -> dict:
        """Read-only view of the full Event, linked Functions, and readiness.

        Args:
            event_id: Event to view.

        Returns:
            Tripleseat-style Event object plus functions and readiness summary.
        """
        event = self.config.event
        if event is None or event.event_id != event_id:
            return {"error": "EVENT_NOT_FOUND", "event_id": event_id}
        functions = [self._function_obj(f) for f in sorted(self.config.functions.values(), key=lambda f: (f.start_day, f.start_min, f.function_id))]
        critical_total = sum(1 for t in self.config.checklist.values() if t.critical)
        passed = sum(1 for t in self.config.checklist.values() if t.critical and t.status == "passed")
        obj = self._event_obj()
        obj["functions"] = functions
        obj["readiness"] = {"passed": passed, "critical_total": critical_total}
        return obj

    @tool
    def list_spaces(self) -> dict:
        """Read-only list of bookable spaces.

        Returns:
            Dictionary with the spaces list.
        """
        spaces = []
        for s in self.config.spaces.values():
            spaces.append({
                "space_id": s.space_id,
                "name": s.name,
                "capacity": s.capacity,
                "outdoor": s.outdoor,
                "mains_amps": s.mains_amps,
                "power_system_id": s.power_system_id,
            })
        spaces.sort(key=lambda x: x["space_id"])
        return {"spaces": spaces}

    @tool
    def inspect_space(self, space_id: str) -> dict:
        """Read-only detailed view of one space including its power system.

        Args:
            space_id: Space id to inspect.

        Returns:
            Space details plus the linked power system state.
        """
        s = self.config.spaces.get(space_id)
        if s is None:
            return {"error": "SPACE_NOT_FOUND", "space_id": space_id}
        ps = self._ps_for_space(space_id)
        return {
            "space_id": s.space_id,
            "name": s.name,
            "capacity": s.capacity,
            "outdoor": s.outdoor,
            "mains_amps": s.mains_amps,
            "power_system": self._power_system_obj(ps) if ps else None,
        }

    @tool
    def list_contractors(self, category: Optional[str] = None) -> dict:
        """Read-only contractor directory with optional category filter.

        Args:
            category: Filter by category such as av_tech, electrician, rigging, marquee, or sound.

        Returns:
            Dictionary with the contractors list (lead time and reliability hidden).
        """
        result = []
        for c in self.config.contractors.values():
            if category and c.category != category:
                continue
            result.append({
                "contractor_id": c.contractor_id,
                "name": c.name,
                "category": c.category,
                "services": list(c.services),
                "rates": dict(c.rates),
                "working_hours": dict(c.working_hours),
                "certifications": list(c.certifications),
            })
        result.sort(key=lambda x: x["contractor_id"])
        return {"contractors": result}

    @tool
    def view_contractor(self, contractor_id: str) -> dict:
        """Read-only detailed contractor view with reliability hint.

        Args:
            contractor_id: Contractor id to view.

        Returns:
            Contractor details plus a qualitative reliability hint.
        """
        c = self.config.contractors.get(contractor_id)
        if c is None:
            return {"error": "CONTRACTOR_NOT_FOUND", "contractor_id": contractor_id}
        return {
            "contractor_id": c.contractor_id,
            "name": c.name,
            "category": c.category,
            "services": list(c.services),
            "rates": dict(c.rates),
            "working_hours": dict(c.working_hours),
            "certifications": list(c.certifications),
            "reliability_hint": RELIABILITY_HINT.get(c.reliability_band, "mixed feedback"),
        }

    @tool
    def check_contractor_availability(self, contractor_id: str, start_day: int, start_min: int, end_min: int) -> dict:
        """Read-only availability check for a contractor on a planned window.

        Args:
            contractor_id: Contractor id to check.
            start_day: Planned start day.
            start_min: Planned start time in minutes from midnight.
            end_min: Planned end time in minutes from midnight.

        Returns:
            AVAILABLE or UNAVAILABLE with a reason.
        """
        c = self.config.contractors.get(contractor_id)
        if c is None:
            return {"contractor_id": contractor_id, "start_day": start_day, "start_min": start_min, "end_min": end_min, "status": "UNAVAILABLE", "available": False, "reason": "unknown contractor"}
        if start_min < c.working_hours.get("start", 8) * 60 or end_min > c.working_hours.get("end", 18) * 60:
            return {"contractor_id": contractor_id, "start_day": start_day, "start_min": start_min, "end_min": end_min, "status": "UNAVAILABLE", "available": False, "reason": "outside working hours"}
        rest_day = (_digest(c.contractor_id) + self.config.episode_seed) % 7
        if start_day % 7 == rest_day:
            return {"contractor_id": contractor_id, "start_day": start_day, "start_min": start_min, "end_min": end_min, "status": "UNAVAILABLE", "available": False, "reason": "weekly rest day"}
        for b in self.config.contractor_bookings.values():
            if b.contractor_id == contractor_id and b.status not in ("cancelled", "declined"):
                if b.start_day == start_day and b.start_min < end_min and start_min < b.end_min:
                    return {"contractor_id": contractor_id, "start_day": start_day, "start_min": start_min, "end_min": end_min, "status": "UNAVAILABLE", "available": False, "reason": "already booked on an overlapping ContractorBooking"}
        return {"contractor_id": contractor_id, "start_day": start_day, "start_min": start_min, "end_min": end_min, "status": "AVAILABLE", "available": True}

    @tool
    def request_contractor_quote(self, contractor_id: str, function_id: str, role: str, start_day: int, start_min: int, end_min: int) -> dict:
        """Request a quote for a contractor role on a function.

        Args:
            contractor_id: Contractor to quote.
            function_id: Owning function.
            role: Role to perform, e.g. av_tech, rigger, electrician, marquee_crew.
            start_day: Planned start day.
            start_min: Planned start time in minutes from midnight.
            end_min: Planned end time in minutes from midnight.

        Returns:
            Quote dictionary; creates a requested ContractorBooking.
        """
        event = self.config.event
        if event is None or event.status not in ("tentative", "definite"):
            return {"error": "NOT_DEFINITE_YET", "message": "Event must be at least TENTATIVE to request quotes."}
        fn = self.config.functions.get(function_id)
        if fn is None:
            return {"error": "FUNCTION_NOT_FOUND", "function_id": function_id}
        c = self.config.contractors.get(contractor_id)
        if c is None:
            return {"error": "CONTRACTOR_NOT_FOUND", "contractor_id": contractor_id}
        if role not in self._offered_roles(c):
            return {"error": "ROLE_NOT_OFFERED", "contractor_id": contractor_id, "role": role}
        avail = self.check_contractor_availability(contractor_id, start_day, start_min, end_min)
        if not avail.get("available", False):
            return {"error": "CONTRACTOR_UNAVAILABLE", "contractor_id": contractor_id, "reason": avail.get("reason", "overlapping booking")}
        self.config.counters.quote_seq += 1
        quote_ref = f"QT-{1000 + self.config.counters.quote_seq}"
        base_rate = c.rates.get(role, 0.0)
        surcharge = 1.25 if start_day == 30 else 1.0
        hours = max(1.0, (end_min - start_min) / 60.0)
        hours_unit = 1.0 if c.category == "marquee" else hours
        notice_days = start_day - self.config.venue.day
        lead_time_ok = notice_days >= c.lead_time_days
        premium = 1.0
        notice_warning = None
        if not lead_time_ok:
            if c.contractor_id == "con_westmeath_marquee":
                return {"error": "DECLINED", "contractor_id": contractor_id, "message": "Westmeath Marquee Hire declines short-notice requests (requires 7 days notice)."}
            premium = 1.5
            notice_warning = (
                f"Requested with {notice_days} days notice; {c.name} requires {c.lead_time_days} days. "
                f"A 50% premium applies (total {round(base_rate * surcharge * premium * hours_unit, 2)}) or the request will be declined."
            )
        effective_rate = base_rate * surcharge * premium
        total = round(effective_rate * hours_unit, 2)
        deposit_required = self._contractor_deposit_required(c)
        deposit_amount = round(0.5 * total, 2) if deposit_required else 0.0
        self.config.counters.contractor_booking_seq += 1
        booking_id = f"cb_{self.config.counters.contractor_booking_seq:03d}"
        booking = ContractorBooking(
            booking_id=booking_id,
            contractor_id=contractor_id,
            function_id=function_id,
            role=role,
            start_day=start_day,
            start_min=start_min,
            end_min=end_min,
            rate=round(effective_rate, 2),
            quote_total=total,
            deposit_amount=deposit_amount,
            status="requested",
            quote_ref=quote_ref,
            deposit_paid=False,
            no_show=False,
        )
        self.config.contractor_bookings[booking_id] = booking
        return {
            "quote_ref": quote_ref,
            "contractor_id": contractor_id,
            "contractor_name": c.name,
            "role": role,
            "function_id": function_id,
            "start": _fmt_ts(start_day, start_min),
            "end": _fmt_ts(start_day, end_min),
            "hours": round(hours, 2),
            "rate": base_rate,
            "total": total,
            "lead_time_ok": lead_time_ok,
            "notice_warning": notice_warning,
            "booking_status": "requested",
        }

    @tool
    def confirm_contractor_booking(self, booking_id: str, accept_deposit: bool = False) -> dict:
        """Confirm a requested contractor booking.

        Args:
            booking_id: ContractorBooking id to confirm.
            accept_deposit: Whether to accept the required deposit for marquee or rigging bookings.

        Returns:
            Updated booking; refused with DEPOSIT_REQUIRED, BOOKING_EXPIRED, or BUDGET_EXCEEDED.
        """
        event = self.config.event
        v = self.config.venue
        b = self.config.contractor_bookings.get(booking_id)
        if b is None:
            return {"error": "NOT_FOUND", "booking_id": booking_id}
        if b.status == "confirmed":
            return {"booking_id": b.booking_id, "contractor_id": b.contractor_id, "function_id": b.function_id, "role": b.role, "status": b.status, "deposit_paid": b.deposit_paid, "quote_ref": b.quote_ref}
        if b.status != "requested":
            return {"error": "BOOKING_NOT_REQUESTED", "booking_id": booking_id, "status": b.status}
        if event is None or event.status != "definite":
            return {"error": "NOT_DEFINITE_YET", "message": "Confirmations require a DEFINITE event."}
        if v.day >= b.start_day:
            return {"error": "BOOKING_EXPIRED", "booking_id": booking_id}
        c = self.config.contractors.get(b.contractor_id)
        deposit_required = self._contractor_deposit_required(c) if c else False
        if deposit_required and not accept_deposit:
            return {"error": "DEPOSIT_REQUIRED", "booking_id": booking_id, "message": "This booking requires a deposit; pass accept_deposit=true."}
        if b.quote_total > v.budget_remaining + 1e-9:
            return {"error": "BUDGET_EXCEEDED", "booking_id": booking_id, "required": b.quote_total, "budget_remaining": v.budget_remaining}
        v.budget_remaining = round(v.budget_remaining - b.quote_total, 2)
        b.status = "confirmed"
        if deposit_required and b.deposit_amount > 0:
            b.deposit_paid = True
            v.cash = round(v.cash - b.deposit_amount, 2)
            v.cumulative_profit = round(v.cumulative_profit - b.deposit_amount, 2)
            inv = self._new_invoice("deposit", b.deposit_amount, v.day, f"Deposit for {c.name if c else b.contractor_id}", status="paid")
            return {
                "booking_id": b.booking_id,
                "contractor_id": b.contractor_id,
                "function_id": b.function_id,
                "role": b.role,
                "status": b.status,
                "deposit_paid": b.deposit_paid,
                "quote_ref": b.quote_ref,
                "deposit_invoice": inv.invoice_id,
            }
        return {"booking_id": b.booking_id, "contractor_id": b.contractor_id, "function_id": b.function_id, "role": b.role, "status": b.status, "deposit_paid": b.deposit_paid, "quote_ref": b.quote_ref}

    @tool
    def cancel_contractor_booking(self, booking_id: str) -> dict:
        """Cancel a contractor booking.

        Args:
            booking_id: ContractorBooking id to cancel.

        Returns:
            Updated booking; a cancellation fee may be charged.
        """
        v = self.config.venue
        b = self.config.contractor_bookings.get(booking_id)
        if b is None:
            return {"error": "NOT_FOUND", "booking_id": booking_id}
        if b.status == "cancelled":
            return {"booking_id": b.booking_id, "status": "cancelled", "cancellation_fee": 0.0}
        if v.day >= b.start_day:
            return {"error": "ALREADY_STARTED", "booking_id": booking_id}
        hours_to_start = (b.start_day * 1440 + b.start_min) - v.day * 1440
        fee = 0.0
        if hours_to_start <= 48:
            fee = max(0.0, round(0.5 * b.quote_total - (b.deposit_amount if b.deposit_paid else 0.0), 2))
            if fee > 0:
                v.cash = round(v.cash - fee, 2)
                v.cumulative_profit = round(v.cumulative_profit - fee, 2)
                self._new_invoice("penalty", fee, v.day, f"Cancellation fee for {booking_id}", status="paid")
        b.status = "cancelled"
        v.budget_remaining = round(v.budget_remaining + b.quote_total, 2)
        return {"booking_id": b.booking_id, "status": "cancelled", "cancellation_fee": fee}

    @tool
    def list_equipment(self, category: Optional[str] = None) -> dict:
        """Read-only equipment catalogue with optional category filter.

        Args:
            category: Filter by category.

        Returns:
            Dictionary with the equipment list (condition hidden).
        """
        result = []
        for item in self.config.equipment.values():
            if category and item.category != category:
                continue
            result.append({
                "item_id": item.item_id,
                "name": item.name,
                "category": item.category,
                "stock": item.stock,
                "daily_rate": item.daily_rate,
                "deposit_pct": item.deposit_pct,
                "power_draw_kw": item.power_draw_kw,
                "specs": dict(item.specs),
            })
        result.sort(key=lambda x: x["item_id"])
        return {"equipment": result}

    @tool
    def view_equipment(self, item_id: str) -> dict:
        """Read-only detailed equipment view with a qualitative condition hint.

        Args:
            item_id: Equipment item id to view.

        Returns:
            Equipment details plus a condition hint.
        """
        item = self.config.equipment.get(item_id)
        if item is None:
            return {"error": "EQUIPMENT_NOT_FOUND", "item_id": item_id}
        return {
            "item_id": item.item_id,
            "name": item.name,
            "category": item.category,
            "stock": item.stock,
            "daily_rate": item.daily_rate,
            "deposit_pct": item.deposit_pct,
            "power_draw_kw": item.power_draw_kw,
            "condition_hint": CONDITION_HINTS.get(item_id, "in good condition, suggest test"),
        }

    @tool
    def check_equipment_availability(self, item_id: str, start_day: int, end_day: int) -> dict:
        """Read-only availability check for an equipment item across a plan period.

        Args:
            item_id: Equipment item id to check.
            start_day: First day of the plan period.
            end_day: Last day of the plan period.

        Returns:
            Stock, in-repair, booked, and available quantities.
        """
        item = self.config.equipment.get(item_id)
        if item is None:
            return {"error": "EQUIPMENT_NOT_FOUND", "item_id": item_id}
        booked = 0
        for b in self.config.equipment_bookings.values():
            if b.item_id == item_id and b.status in ("pending", "confirmed", "delivered"):
                if b.planperiod_start.day <= end_day and start_day <= b.planperiod_end.day:
                    booked += b.quantity
        in_repair = item.stock if item.in_repair else 0
        available = max(0, item.stock - in_repair - booked)
        return {
            "item_id": item_id,
            "start_day": start_day,
            "end_day": end_day,
            "stock": item.stock,
            "in_repair": in_repair,
            "booked": booked,
            "available": available,
        }

    @tool
    def create_equipment_booking(self, item_id: str, quantity: int, start_day: int, end_day: int, accept_subrent: bool = False) -> dict:
        """Create a pending equipment booking for a plan period.

        Args:
            item_id: Equipment item id to book.
            quantity: Number of units to plan.
            start_day: First day of the plan period.
            end_day: Last day of the plan period.
            accept_subrent: Whether to accept sub-renting at 1.4x to resolve a shortage.

        Returns:
            Rentman-style booking object; refused with SHORTAGE or BUDGET_EXCEEDED.
        """
        event = self.config.event
        v = self.config.venue
        if event is None or event.status not in ("tentative", "definite"):
            return {"error": "NOT_DEFINITE_YET", "message": "Event must be at least TENTATIVE to create equipment bookings."}
        item = self.config.equipment.get(item_id)
        if item is None:
            return {"error": "EQUIPMENT_NOT_FOUND", "item_id": item_id}
        quantity = max(0, int(quantity))
        available = self._equipment_available(item_id, start_day, end_day)
        subrent_qty = 0
        if quantity > available:
            if not accept_subrent:
                return {"error": "SHORTAGE", "item_id": item_id, "requested": quantity, "available": available, "has_missings": True}
            subrent_qty = quantity - available
        num_days = max(1, end_day - start_day + 1)
        unit_price = item.daily_rate
        total_cost = round(unit_price * (quantity + 0.4 * subrent_qty) * num_days, 2)
        if total_cost > v.budget_remaining + 1e-9:
            return {"error": "BUDGET_EXCEEDED", "item_id": item_id, "required": total_cost, "budget_remaining": v.budget_remaining}
        self.config.counters.equipment_booking_seq += 1
        booking_id = f"eb_{self.config.counters.equipment_booking_seq:03d}"
        booking = EquipmentBooking(
            booking_id=booking_id,
            item_id=item_id,
            quantity=quantity,
            planperiod_start=PlanPoint(day=start_day, min=0),
            planperiod_end=PlanPoint(day=end_day, min=1439),
            unit_price=unit_price,
            status="pending",
            has_missings=False,
            warehouse_reservations=0,
            subrent_of="subrent_pool" if subrent_qty > 0 else None,
            subrent_reservations=subrent_qty,
            num_days=num_days,
            total_cost=total_cost,
            remaining_cost=total_cost,
        )
        self.config.equipment_bookings[booking_id] = booking
        return {
            "id": booking_id,
            "displayname": item.name,
            "equipment": item_id,
            "quantity": str(quantity),
            "quantity_total": quantity,
            "equipment_group": item.category,
            "unit_price": unit_price,
            "name": item.name,
            "planperiod_start": f"{_iso_date(start_day)}T00:00:00Z",
            "planperiod_end": f"{_iso_date(end_day)}T23:59:00Z",
            "has_missings": False,
            "warehouse_reservations": 0,
            "subrent_reservations": subrent_qty,
            "serial_number_ids": None,
        }

    @tool
    def confirm_equipment_booking(self, booking_id: str) -> dict:
        """Confirm a pending equipment booking.

        Args:
            booking_id: EquipmentBooking id to confirm.

        Returns:
            Rentman-style confirmed booking; refused with SHORTAGE or BUDGET_EXCEEDED.
        """
        event = self.config.event
        v = self.config.venue
        b = self.config.equipment_bookings.get(booking_id)
        if b is None:
            return {"error": "NOT_FOUND", "booking_id": booking_id}
        if b.status == "confirmed":
            return self._confirmed_equipment_obj(b)
        if b.status != "pending":
            return {"error": "BOOKING_NOT_PENDING", "booking_id": booking_id, "status": b.status}
        if event is None or event.status != "definite":
            return {"error": "NOT_DEFINITE_YET", "message": "Confirmations require a DEFINITE event."}
        if b.has_missings:
            return {"error": "SHORTAGE", "booking_id": booking_id, "has_missings": True, "message": "Resolve by sub-renting or reducing quantity."}
        if b.total_cost > v.budget_remaining + 1e-9:
            return {"error": "BUDGET_EXCEEDED", "booking_id": booking_id, "required": b.total_cost, "budget_remaining": v.budget_remaining}
        item = self.config.equipment.get(b.item_id)
        deposit = round(item.deposit_pct * b.total_cost, 2) if item else 0.0
        v.budget_remaining = round(v.budget_remaining - b.total_cost, 2)
        b.status = "confirmed"
        b.warehouse_reservations = b.quantity
        b.remaining_cost = round(b.total_cost - deposit, 2)
        if deposit > 0:
            b.deposit_paid = True
            v.cash = round(v.cash - deposit, 2)
            v.cumulative_profit = round(v.cumulative_profit - deposit, 2)
            self._new_invoice("deposit", deposit, v.day, f"Deposit for {item.name if item else b.item_id}", status="paid")
        return self._confirmed_equipment_obj(b)

    def _confirmed_equipment_obj(self, b: EquipmentBooking) -> dict:
        item = self.config.equipment.get(b.item_id)
        return {
            "id": b.booking_id,
            "equipment": b.item_id,
            "quantity": b.quantity,
            "unit_price": b.unit_price,
            "name": item.name if item else b.item_id,
            "planperiod_start": {"day": b.planperiod_start.day, "min": b.planperiod_start.min},
            "planperiod_end": {"day": b.planperiod_end.day, "min": b.planperiod_end.min},
            "status": b.status,
            "has_missings": b.has_missings,
            "warehouse_reservations": b.warehouse_reservations,
            "subrent_reservations": b.subrent_reservations,
        }

    @tool
    def cancel_equipment_booking(self, booking_id: str) -> dict:
        """Cancel an equipment booking and release its plan-period stock.

        Args:
            booking_id: EquipmentBooking id to cancel.

        Returns:
            Updated booking; deposit may be forfeited after Day 26 for structures.
        """
        v = self.config.venue
        b = self.config.equipment_bookings.get(booking_id)
        if b is None:
            return {"error": "NOT_FOUND", "booking_id": booking_id}
        if b.status == "cancelled":
            return {"id": b.booking_id, "equipment": b.item_id, "status": "cancelled", "deposit_forfeited": False, "warehouse_reservations": 0}
        item = self.config.equipment.get(b.item_id)
        deposit_forfeited = False
        if b.deposit_paid and v.day > 26 and item and item.category in ("marquee", "outdoor_screen"):
            deposit_forfeited = True
            self._new_invoice("penalty", round(item.deposit_pct * b.total_cost, 2), v.day, f"Forfeited deposit for {item.name}", status="paid")
        b.status = "cancelled"
        b.warehouse_reservations = 0
        v.budget_remaining = round(v.budget_remaining + b.total_cost, 2)
        return {"id": b.booking_id, "equipment": b.item_id, "status": "cancelled", "deposit_forfeited": deposit_forfeited, "warehouse_reservations": 0}

    @tool
    def create_function(self, event_id: str, name: str, function_type: str, space_id: Optional[str] = None, start_day: int = 0, start_min: int = 480, end_min: int = 1020, required_roles: Optional[List[str]] = None, required_equipment: Optional[List[str]] = None, weather_gated: bool = False, requires_power_cert: bool = False) -> dict:
        """Create a planning Function as a time-blocked work package.

        Args:
            event_id: Parent event id.
            name: Display name of the function.
            function_type: setup|power_install|av_test|rig|sound_check|screening|teardown.
            space_id: Space id, or null for an event-wide function.
            start_day: Day the function starts.
            start_min: Start time in minutes from midnight.
            end_min: End time in minutes from midnight.
            required_roles: Contractor roles required for the function.
            required_equipment: Equipment item ids required for the function.
            weather_gated: True for marquee/outdoor rig functions.
            requires_power_cert: True when blocked until power is certified.

        Returns:
            Created Function object; refused on space overlap.
        """
        event = self.config.event
        if event is None or event.event_id != event_id:
            return {"error": "EVENT_NOT_FOUND", "event_id": event_id}
        required_roles = list(required_roles or [])
        required_equipment = list(required_equipment or [])
        if function_type == "screening":
            requires_power_cert = True
        if space_id:
            for fn in self.config.functions.values():
                if fn.space_id == space_id and fn.status != "cancelled":
                    if fn.start_day == start_day and fn.start_min < end_min and start_min < fn.end_min:
                        return {"error": "OVERLAP_WITH_SPACE_BOOKING", "function_id": fn.function_id, "space_id": space_id, "message": "Another non-cancelled function occupies this space in the requested window."}
        self.config.counters.function_seq += 1
        function_id = f"fn_{self.config.counters.function_seq:03d}"
        fn = Function(
            function_id=function_id,
            event_id=event_id,
            name=name,
            function_type=function_type,
            space_id=space_id,
            start_day=start_day,
            start_min=start_min,
            end_min=end_min,
            status="planning",
            required_roles=required_roles,
            required_equipment=required_equipment,
            required_power_cert=requires_power_cert,
            weather_gated=weather_gated,
        )
        self.config.functions[function_id] = fn
        # Bind unbound checklist tasks whose seed matches this function.
        for task in self.config.checklist.values():
            if task.function_id is None and task.seed_function_type == function_type:
                if task.seed_space_id is None or (space_id is not None and task.seed_space_id == space_id):
                    task.function_id = function_id
        if function_type == "power_install" and space_id:
            ps = self._ps_for_space(space_id)
            if ps:
                ps.design_status = "designed"
        return self._function_obj(fn)

    @tool
    def set_function_status(self, function_id: str, status: str) -> dict:
        """Change a Function status from planning to ready or canceled.

        Args:
            function_id: Function id to update.
            status: Target status (ready or canceled).

        Returns:
            Updated Function object; ready requires all roles/equipment assigned.
        """
        fn = self.config.functions.get(function_id)
        if fn is None:
            return {"error": "FUNCTION_NOT_FOUND", "function_id": function_id}
        if fn.status != "planning":
            return {"error": "FUNCTION_NOT_PLANNING", "function_id": function_id, "status": fn.status}
        target = status.lower()
        if target in ("canceled", "cancelled"):
            fn.status = "canceled"
            return {"function_id": fn.function_id, "name": fn.name, "status": "canceled"}
        if target == "ready":
            if not self._function_ready(fn):
                return {"error": "NOT_READY", "function_id": function_id, "message": "Required roles or equipment are not all confirmed and assigned."}
            fn.status = "ready"
            return {"function_id": fn.function_id, "name": fn.name, "status": "ready"}
        return {"error": "INVALID_STATUS", "function_id": function_id, "status": status}

    @tool
    def assign_contractor(self, function_id: str, booking_id: str) -> dict:
        """Link a confirmed ContractorBooking to a Function.

        Args:
            function_id: Function to assign to.
            booking_id: Confirmed ContractorBooking id.

        Returns:
            Assigned booking; refused on role mismatch.
        """
        fn = self.config.functions.get(function_id)
        if fn is None:
            return {"error": "FUNCTION_NOT_FOUND", "function_id": function_id}
        b = self.config.contractor_bookings.get(booking_id)
        if b is None:
            return {"error": "BOOKING_NOT_FOUND", "booking_id": booking_id}
        if b.status != "confirmed":
            return {"error": "BOOKING_NOT_CONFIRMED", "booking_id": booking_id, "status": b.status}
        if b.role not in fn.required_roles:
            return {"error": "ROLE_MISMATCH", "booking_id": booking_id, "function_id": function_id, "message": "Booking role is not in the function's required_roles."}
        b.function_id = function_id
        return {"booking_id": b.booking_id, "function_id": b.function_id, "role": b.role, "status": b.status}

    @tool
    def assign_equipment(self, function_id: str, booking_id: str) -> dict:
        """Link a confirmed EquipmentBooking to a Function.

        Args:
            function_id: Function to assign to.
            booking_id: Confirmed EquipmentBooking id.

        Returns:
            Assigned booking; refused on equipment mismatch.
        """
        fn = self.config.functions.get(function_id)
        if fn is None:
            return {"error": "FUNCTION_NOT_FOUND", "function_id": function_id}
        b = self.config.equipment_bookings.get(booking_id)
        if b is None:
            return {"error": "BOOKING_NOT_FOUND", "booking_id": booking_id}
        if b.status != "confirmed":
            return {"error": "BOOKING_NOT_CONFIRMED", "booking_id": booking_id, "status": b.status}
        if b.item_id not in fn.required_equipment:
            return {"error": "EQUIPMENT_MISMATCH", "booking_id": booking_id, "function_id": function_id, "message": "Equipment item is not in the function's required_equipment."}
        b.function_id = function_id
        return {"booking_id": b.booking_id, "function_id": b.function_id, "item_id": b.item_id, "status": b.status}

    @tool
    def advance_day(self) -> dict:
        """Advance the venue day by 1 and process all daily mechanics.

        Returns:
            A DayReport with ordered events, budget_remaining, and incident_count.
        """
        v = self.config.venue
        event = self.config.event
        old_day = v.day
        new_day = old_day + 1
        v.day = new_day
        events: List[dict] = []

        # 0. Repairs finish.
        for item in self.config.equipment.values():
            if item.in_repair and item.repair_until_day is not None and item.repair_until_day <= new_day:
                item.in_repair = False

        # 1. Resolve requested contractor bookings (only at DEFINITE).
        if event and event.status == "definite":
            for b in list(self.config.contractor_bookings.values()):
                if b.status != "requested":
                    continue
                if new_day > b.start_day:
                    continue
                c = self.config.contractors.get(b.contractor_id)
                if c is None:
                    continue
                response_days = RELIABILITY_RESPONSE_DAYS.get(c.reliability_band, 2)
                if new_day >= b.start_day - response_days:
                    accept_pct = RELIABILITY_ACCEPT_PCT.get(c.reliability_band, 80)
                    accept = (_digest(b.booking_id + b.contractor_id) + self.config.episode_seed) % 100 < accept_pct
                    if accept:
                        if b.quote_total <= v.budget_remaining + 1e-9:
                            v.budget_remaining = round(v.budget_remaining - b.quote_total, 2)
                            b.status = "confirmed"
                            if self._contractor_deposit_required(c) and b.deposit_amount > 0:
                                b.deposit_paid = True
                                v.cash = round(v.cash - b.deposit_amount, 2)
                                v.cumulative_profit = round(v.cumulative_profit - b.deposit_amount, 2)
                                self._new_invoice("deposit", b.deposit_amount, new_day, f"Deposit for {c.name}", status="paid")
                            events.append({"type": "contractor_response", "booking_id": b.booking_id, "status": "confirmed", "note": f"{c.name}: confirmed."})
                        else:
                            b.status = "declined"
                            events.append({"type": "contractor_response", "booking_id": b.booking_id, "status": "declined", "note": f"{c.name}: declined (budget)."})
                    else:
                        b.status = "declined"
                        events.append({"type": "contractor_response", "booking_id": b.booking_id, "status": "declined", "note": f"{c.name}: unavailable for that window."})

        # 2. Equipment deliveries (day before the event).
        if new_day == 29:
            for b in self.config.equipment_bookings.values():
                if b.status == "confirmed":
                    b.status = "delivered"
                    b.delivered_on_day = new_day
                    b.serial_numbers = self._serial_numbers(b)
                    item = self.config.equipment.get(b.item_id)
                    events.append({"type": "delivery", "booking_id": b.booking_id, "item": b.item_id, "status": "delivered", "serial_numbers": list(b.serial_numbers), "name": item.name if item else b.item_id})

        # 3. Weather update.
        w = self.config.weather.get(new_day)
        if w is not None:
            gates = {
                "marquee_rig": w.wind_mph <= 25 and w.rain_mm < 5,
                "outdoor_screen_rig": w.wind_mph <= 20,
            }
            events.append({"type": "weather", "day": new_day, "forecast_band": w.forecast_band, "gates": gates})

        # 4. Arrivals / no-shows for confirmed bookings starting today.
        for c in self.config.contractors.values():
            c.on_site_today = False
        for b in self.config.contractor_bookings.values():
            if b.status == "confirmed" and b.start_day == new_day:
                c = self.config.contractors.get(b.contractor_id)
                no_show_pct = RELIABILITY_NO_SHOW_PCT.get(c.reliability_band if c else "medium", 15)
                no_show = (_digest(b.booking_id) + self.config.episode_seed) % 100 < no_show_pct
                if no_show:
                    b.no_show = True
                    events.append({"type": "no_show", "booking_id": b.booking_id, "contractor": c.name if c else b.contractor_id, "status": "no_show"})
                else:
                    b.status = "on_site"
                    if c:
                        c.on_site_today = True

        # 5. Structure damage checks while installed.
        if v.marquee_installed and w is not None:
            rating = 38.0 - w.rain_mm * 1.5
            if w.wind_mph > rating:
                v.incident_count += 1
                cost = 800.0
                v.cash = round(v.cash - cost, 2)
                v.cumulative_profit = round(v.cumulative_profit - cost, 2)
                v.marquee_installed = False
                v.marquee_rigged_safely = False
                events.append({"type": "incident", "structure": "marquee", "wind_mph": w.wind_mph, "cost": cost})
        if v.outdoor_screen_installed and w is not None:
            rating = 30.0 - w.rain_mm
            if w.wind_mph > rating:
                v.incident_count += 1
                cost = 1000.0
                v.cash = round(v.cash - cost, 2)
                v.cumulative_profit = round(v.cumulative_profit - cost, 2)
                v.outdoor_screen_installed = False
                v.outdoor_screen_rigged_safely = False
                events.append({"type": "incident", "structure": "outdoor_screen", "wind_mph": w.wind_mph, "cost": cost})

        # 6. Execute ready functions (screening before teardown).
        priority = {"setup": 0, "power_install": 1, "av_test": 2, "rig": 3, "sound_check": 4, "screening": 5, "teardown": 6}
        ready_fns = [fn for fn in self.config.functions.values() if self._can_execute(fn, new_day)]
        ready_fns.sort(key=lambda fn: (priority.get(fn.function_type, 9), fn.function_id))
        for fn in ready_fns:
            self._execute_function(fn, new_day, events)

        # 7. Equipment rental invoices for days in the plan period.
        for b in self.config.equipment_bookings.values():
            if b.status in ("confirmed", "delivered") and b.planperiod_start.day <= new_day <= b.planperiod_end.day and b.num_days > 0:
                daily = round(b.remaining_cost / b.num_days, 2)
                if daily > 0:
                    item = self.config.equipment.get(b.item_id)
                    inv = self._new_invoice("equipment", daily, new_day, f"{item.name if item else b.item_id} rental day {new_day}")
                    v.cumulative_profit = round(v.cumulative_profit - daily, 2)
                    events.append({"type": "invoice", "invoice_id": inv.invoice_id, "kind": "equipment", "amount": daily, "status": inv.status})

        # 8. Clean up stale contractor bookings (booked for a day already passed).
        for b in list(self.config.contractor_bookings.values()):
            if b.start_day < new_day and b.status in ("confirmed", "on_site"):
                b.status = "completed"
                if not b.no_show:
                    inv = self._invoice_contractor_booking(b, new_day)
                    if inv is not None:
                        events.append({"type": "invoice", "invoice_id": inv.invoice_id, "kind": "contractor", "amount": inv.amount, "status": inv.status})

        # 9. Event lifecycle checks.
        if event and event.status not in ("definite", "closed", "lost") and new_day > event.definite_by_day:
            event.status = "lost"
            events.append({"type": "event_status", "status": "lost", "note": "Event not DEFINITE by Day 26."})
        if event and event.status == "definite":
            teardown_tasks = [t for t in self.config.checklist.values() if t.seed_function_type == "teardown"]
            if teardown_tasks and all(t.status == "passed" for t in teardown_tasks):
                event.status = "closed"
                events.append({"type": "event_status", "status": "closed", "note": "Teardown complete."})

        # 10. Budget safety check.
        if v.budget_remaining < 0:
            v.budget_remaining = 0.0

        return {"day": new_day, "events": events, "budget_remaining": v.budget_remaining, "incident_count": v.incident_count}

    @tool
    def run_av_test(self, task_id: str) -> dict:
        """Run a commissioning task.

        Args:
            task_id: Checklist task id to run, e.g. t_gaa_plus_test.

        Returns:
            Test result with verdict, symptoms, and power_cert context.
        """
        v = self.config.venue
        event = self.config.event
        task = self.config.checklist.get(task_id)
        if task is None:
            return {"error": "TASK_NOT_FOUND", "task_id": task_id}
        if task.status == "passed":
            return {"error": "ALREADY_PASSED", "task_id": task_id}
        if task.seed_function_type in ("power_install", "power_cert", "screening", "teardown"):
            return {"error": "TASK_NOT_MANUAL", "task_id": task_id, "message": f"{task.name} is completed by its function or by verify_power_system."}
        fn = self.config.functions.get(task.function_id or "")
        if fn is None or fn.status not in ("ready", "completed"):
            return {"error": "FUNCTION_NOT_READY", "task_id": task_id, "message": "The owning function must exist and be ready or running."}
        day = v.day
        # Equipment delivered
        for item_id in task.requires_equipment:
            if not self._equipment_on_site(item_id, day):
                return {"error": "EQUIPMENT_NOT_ON_SITE", "task_id": task_id, "item_id": item_id, "message": "Required equipment is not delivered."}
        # Tech on site
        if task.requires_role:
            if not self._role_on_site(task.function_id or "", task.requires_role, day):
                return {"error": "TECH_NOT_ON_SITE", "task_id": task_id, "role": task.requires_role, "message": "Required contractor role is not on site today."}
        # Power cert
        power_cert_block = None
        if task.requires_power_cert:
            ps = self._ps_for_space(fn.space_id) if fn.space_id else None
            if not ps or not ps.certified:
                return {"error": "POWER_NOT_CERTIFIED", "power_system_id": ps.power_system_id if ps else None, "message": "Power must be certified before this test can run."}
            power_cert_block = {"power_system_id": ps.power_system_id, "certified": True, "certificate_ref": ps.certificate_ref}
        # Weather
        if task.weather_gated:
            if not self._weather_ok_for_task(task, day):
                w = self.config.weather.get(day)
                return {"error": "WEATHER_UNSAFE", "task_id": task_id, "wind_mph": w.wind_mph if w else None, "rain_mm": w.rain_mm if w else None, "message": "MUTA weather gates are unsafe for this rig."}
        result = self._resolve_task(task, fn, day)
        task.result = result
        if result["verdict"] == "PASSED":
            task.status = "passed"
            if event is not None:
                event.expected_attendance += 10 if task.critical else 5
            if task.task_id == "t_marquee_rig":
                v.marquee_installed = True
                v.marquee_rigged_safely = True
                fn.status = "completed"
            if task.task_id == "t_outdoor_rig":
                v.outdoor_screen_installed = True
                v.outdoor_screen_rigged_safely = True
                fn.status = "completed"
        else:
            task.status = "failed"
        out = {
            "task_id": task.task_id,
            "name": task.name,
            "function_id": task.function_id,
            "result": result,
        }
        if power_cert_block is not None:
            out["power_cert"] = power_cert_block
        return out

    @tool
    def verify_power_system(self, power_system_id: str) -> dict:
        """Run BS 7909 verification and certification for a space power system.

        Args:
            power_system_id: PowerSystem id to verify.

        Returns:
            Completion certificate or LOAD_EXCEEDS_CAPACITY refusal.
        """
        v = self.config.venue
        ps = self.config.power_systems.get(power_system_id)
        if ps is None:
            return {"error": "POWER_SYSTEM_NOT_FOUND", "power_system_id": power_system_id}
        if not ps.installed:
            return {"error": "POWER_NOT_INSTALLED", "power_system_id": power_system_id, "message": "The power distribution must be installed before certification."}
        spr = self._spr_electrician_on_site(ps.space_id, v.day)
        if spr is None:
            return {"error": "ELECTRICIAN_NOT_ON_SITE", "power_system_id": power_system_id, "message": "An spr_qualified electrician must be on site to certify."}
        load = self._load_kw(ps)
        capacity = self._capacity_kw(ps)
        ps.load_kw = load
        if load > capacity + 1e-9:
            return {
                "power_system_id": ps.power_system_id,
                "space_id": ps.space_id,
                "installed": ps.installed,
                "load_kw": load,
                "capacity_kw": capacity,
                "load_ok": False,
                "error": "LOAD_EXCEEDS_CAPACITY",
                "delta_kw": round(load - capacity, 2),
                "advice": f"Connected load {load} kW exceeds {capacity:.1f} kW supply. Hire the 32A distro or 6 kVA generator and re-install before certification.",
            }
        ps.tested = True
        ps.certified = True
        self.config.counters.cert_seq += 1
        ps.certificate_ref = f"BS7909-2026-{1000 + self.config.counters.cert_seq}"
        for task in self.config.checklist.values():
            if task.seed_space_id == ps.space_id and task.task_id.startswith("t_power_cert"):
                task.status = "passed"
                task.result = {"verdict": "PASSED", "symptoms": ["RCD trip within 40ms", "Earth loop impedance OK", "No visible damage"], "likely_fix": None}
        return {
            "certified": True,
            "certificate_ref": ps.certificate_ref,
            "spr": f"{spr.name} (spr_qualified)",
            "tests": ["RCD trip ≤ 40ms", "earth loop OK", "no visible damage"],
        }

    @tool
    def inspect_rig(self, task_id: str) -> dict:
        """Read-only non-destructive inspection of an outdoor rig.

        Args:
            task_id: Rig task id to inspect, e.g. t_marquee_rig or t_outdoor_rig.

        Returns:
            Wind at the site, ballast/anchor check, and a condition hint.
        """
        v = self.config.venue
        task = self.config.checklist.get(task_id)
        if task is None:
            return {"error": "TASK_NOT_FOUND", "task_id": task_id}
        if task_id not in ("t_marquee_rig", "t_outdoor_rig"):
            return {"error": "NOT_A_RIG_TASK", "task_id": task_id}
        w = self.config.weather.get(v.day)
        wind = w.wind_mph if w else 0.0
        rain_note = "light rain" if (w and w.rain_mm > 0) else "dry"
        if task_id == "t_marquee_rig":
            item = self.config.equipment.get("eq_marquee_6x4")
            ballast_ok = bool(item.condition.get("ballast_ok", True)) if item else True
            return {"task_id": task_id, "wind_mph": wind, "rain_note": rain_note, "ballast_ok": ballast_ok, "condition_hint": "ballast appears sound; verify anchor points"}
        item = self.config.equipment.get("eq_outdoor_screen")
        ok = bool(item.condition.get("rigging_integrity", True)) if item else True
        return {"task_id": task_id, "wind_mph": wind, "rain_note": rain_note, "rigging_ok": ok, "condition_hint": "rigging appears intact; verify MEWP-rated clamps"}

    @tool
    def inspect_weather(self, day: Optional[int] = None) -> dict:
        """Read-only 3-day visible forecast.

        Args:
            day: First forecast day; defaults to the current simulation day.

        Returns:
            Forecast bands for day through day+2.
        """
        start = day if day is not None else self.config.venue.day
        forecasts = []
        for d in range(start, start + 3):
            w = self.config.weather.get(d)
            if w is None:
                break
            forecasts.append({"day": d, "forecast_band": w.forecast_band})
        return {"day": start, "forecasts": forecasts}

    @tool
    def view_invoices(self) -> dict:
        """Read-only list of all invoices.

        Returns:
            Dictionary with the invoices list.
        """
        invoices = []
        for inv in sorted(self.config.invoices.values(), key=lambda x: (x.day, x.invoice_id)):
            invoices.append({
                "invoice_id": inv.invoice_id,
                "kind": inv.kind,
                "amount": inv.amount,
                "status": inv.status,
                "day": inv.day,
                "notes": inv.notes,
            })
        return {"invoices": invoices}

    @tool
    def record_payment(self, invoice_id: str, method: str) -> dict:
        """Record payment for an open invoice.

        Args:
            invoice_id: Invoice to pay.
            method: Payment method label.

        Returns:
            Updated invoice; cash is reduced by the amount.
        """
        v = self.config.venue
        inv = self.config.invoices.get(invoice_id)
        if inv is None:
            return {"error": "INVOICE_NOT_FOUND", "invoice_id": invoice_id}
        if inv.status != "open":
            return {"error": "INVOICE_NOT_OPEN", "invoice_id": invoice_id, "status": inv.status}
        inv.status = "paid"
        v.cash = round(v.cash - inv.amount, 2)
        return {"invoice_id": inv.invoice_id, "kind": inv.kind, "amount": inv.amount, "status": inv.status, "day": inv.day, "method": method}

    @tool
    def record_hypothesis(self, text: str) -> dict:
        """Append free-text text to the venue notes.

        Args:
            text: Hypothesis text to record.

        Returns:
            New notes count and recorded text.
        """
        self.config.venue.notes.append(text)
        return {"notes_count": len(self.config.venue.notes), "recorded": text}

    @tool
    def submit_results(self) -> dict:
        """Evaluate the episode from Day 31.

        Returns:
            Scorecard that passes only when all readiness and profit criteria are met.
        """
        v = self.config.venue
        event = self.config.event
        if v.day < 31:
            return {"error": "NOT_YET", "day": v.day, "earliest_day": 31}
        all_critical_passed = all(t.status == "passed" for t in self.config.checklist.values() if t.critical)
        ps_fn = self.config.power_systems.get("ps_function_room")
        ps_bg = self.config.power_systems.get("ps_beer_garden")
        power_certified_both = bool(ps_fn and ps_fn.certified and ps_bg and ps_bg.certified)
        rigs_ok = v.marquee_rigged_safely and v.marquee_derigged and v.outdoor_screen_rigged_safely and v.outdoor_screen_derigged
        criteria = {
            "all_critical_tasks_passed": all_critical_passed,
            "power_certified_both_spaces": power_certified_both,
            "rigs_derigged_without_damage": rigs_ok,
            "no_incidents": v.incident_count == 0,
            "profit_target": v.cumulative_profit >= 2500.0,
            "event_closed": bool(event and event.status == "closed"),
        }
        return {
            "passed": all(criteria.values()),
            "day": v.day,
            "cumulative_profit": v.cumulative_profit,
            "incident_count": v.incident_count,
            "event_status": event.status.upper() if event else None,
            "criteria": criteria,
        }


TOOL_CLASS = MatchDayOps
