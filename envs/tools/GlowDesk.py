from pydantic import BaseModel, Field
from typing import Dict, List, Optional
import random

from src.utils.decorator import tool


# =====================================================================
# Database schema (Pydantic v2)
# =====================================================================

class Salon(BaseModel):
    """Top-level salon global state."""
    salon_id: str = Field(default="glowdesk-001", description="Fixed salon identifier.")
    day: int = Field(default=0, ge=0, description="Current operating day (0..30).")
    cash: float = Field(default=2500.0, description="Liquid funds; if negative at day end the salon closes.")
    cumulative_profit: float = Field(default=0.0, description="Running sum of daily net profit; win metric.")
    reputation: float = Field(default=60.0, ge=0, le=100, description="Hidden numeric reputation 0-100.")
    hygiene_score: float = Field(default=80.0, ge=0, le=100, description="Hidden numeric hygiene score 0-100.")
    receivables_total: float = Field(default=160.0, description="Sum of all open invoice balances; visible.")
    incident_count: int = Field(default=0, ge=0, description="Equipment breakdowns / liability events; must be <= 1.")
    last_inspection_day: int = Field(default=-5, description="Hidden day of last health inspection.")
    next_inspection_day: int = Field(default=6, description="Hidden day of the next health inspection.")
    last_inspection_grade: Optional[str] = Field(default=None, description="Grade (A/B/C/D) of the last inspection.")
    forced_closure_days: int = Field(default=0, ge=0, description="Remaining forced-closure days after a grade-D inspection.")
    notes: List[str] = Field(default_factory=list, description="Free-text hypotheses recorded by record_hypothesis.")


class Service(BaseModel):
    """Reference data for a salon service."""
    service_id: str = Field(..., description="Service identifier.")
    name: str = Field(..., description="Display name.")
    category: str = Field(..., description="hair, nails, skin, or body.")
    duration_min: int = Field(..., ge=0, description="Scheduled duration in minutes.")
    price: float = Field(..., ge=0, description="List price.")
    role_required: str = Field(..., description="Staff role: stylist, nail_tech, esthetician, or therapist.")
    equipment_required: List[str] = Field(default_factory=list, description="Equipment types the service uses.")
    consumable_cost: float = Field(default=0.0, ge=0, description="Hidden consumable cost per service.")
    deposit_pct: float = Field(default=0.0, ge=0, le=100, description="Hidden deposit percentage for the category.")
    notice_hours: int = Field(default=24, ge=0, description="Hidden rescheduling notice window in hours.")
    wear_points: Dict[str, float] = Field(default_factory=dict, description="Hidden wear added per equipment type.")
    visit_weight: float = Field(default=1.0, ge=0, description="Hidden contract visits consumed by one service.")
    requires_patch_test: bool = Field(default=False, description="True for chemical services with new clients.")


class StaffMember(BaseModel):
    """A staff member."""
    staff_id: str = Field(..., description="Stable id.")
    name: str = Field(..., description="Display name.")
    role: str = Field(..., description="stylist, nail_tech, esthetician, or therapist; immutable.")
    visible_skill: float = Field(..., ge=0, le=10, description="Visible skill 1-10 (float to allow +0.5 training).")
    skill_ceiling: int = Field(..., ge=0, le=10, description="Hidden maximum trainable skill.")
    license: List[str] = Field(default_factory=list, description="Hidden licenses such as chemical or lashes.")
    wage_daily: float = Field(..., ge=0, description="Daily wage deducted when the staff member works.")
    fatigue: float = Field(default=15.0, ge=0, le=100, description="Hidden fatigue 0-100.")
    loyalty: float = Field(default=70.0, ge=0, le=100, description="Hidden loyalty 0-100.")
    shifts_worked: int = Field(default=0, ge=0, description="Consecutive days worked.")
    status: str = Field(default="working", description="working, rest, or sick.")
    rest_days: List[int] = Field(default_factory=list, description="Days scheduled for rest.")


class Equipment(BaseModel):
    """A physical equipment unit."""
    equipment_id: str = Field(..., description="Stable id.")
    equipment_type: str = Field(..., description="dryer, clipper, sterilizer, nail_lamp, steamer, table, chair, basin, or warmer.")
    usage_count: int = Field(default=0, ge=0, description="Visible count of service uses.")
    wear: float = Field(default=0.0, ge=0, le=100, description="Hidden aggregate wear 0-100.")
    failure_threshold: float = Field(..., ge=0, le=100, description="Hidden wear at which the next use fails.")
    effective_threshold: float = Field(..., ge=0, le=100, description="Hidden threshold reduced by a latent defect.")
    latent_defect: Optional[str] = Field(default=None, description="Hidden defect such as cracked_heating_element.")
    sub_components: Dict[str, float] = Field(default_factory=dict, description="Hidden 0-100 sub-component values.")
    out_of_service: bool = Field(default=False, description="True after a mid-service failure until repaired.")
    part_required: Optional[str] = Field(default=None, description="Part id required to repair the unit.")
    test_modes: List[str] = Field(default_factory=list, description="Stress-test modes applicable to this unit.")


class Client(BaseModel):
    """A salon client."""
    client_id: str = Field(..., description="Stable id.")
    name: str = Field(..., description="Display name.")
    tier: str = Field(default="new", description="new, regular, or vip; visible.")
    loyalty_score: float = Field(default=40.0, ge=0, le=100, description="Hidden loyalty 0-100.")
    no_show_count: int = Field(default=0, ge=0, description="Visible count of no-shows / late cancels in term.")
    no_show_rate: float = Field(default=0.15, ge=0, le=0.4, description="Hidden per-client no-show propensity.")
    balance_due: float = Field(default=0.0, ge=0, description="Visible unpaid invoice total.")
    credit_limit: float = Field(default=60.0, ge=0, description="Hidden credit limit by tier.")
    on_file_card: bool = Field(default=False, description="Whether the client has a card on file.")
    preferred_staff: Optional[str] = Field(default=None, description="Preferred staff id, if the client insists.")
    sensitivity: Optional[str] = Field(default=None, description="Hidden sensitivity such as dye_sensitive.")
    satisfaction: float = Field(default=70.0, ge=0, le=100, description="Hidden moving average satisfaction.")
    contract_id: Optional[str] = Field(default=None, description="Active contract id, if any.")


class Appointment(BaseModel):
    """A scheduled appointment."""
    appointment_id: str = Field(..., description="Stable id.")
    client_id: str = Field(..., description="Client served.")
    staff_id: str = Field(..., description="Assigned staff member.")
    service_id: str = Field(..., description="Service performed.")
    day: int = Field(..., ge=0, description="Day of service.")
    start_min: int = Field(..., ge=0, description="Start minutes after 10:00.")
    duration_min: int = Field(..., ge=0, description="Scheduled duration.")
    status: str = Field(default="confirmed", description="requested, confirmed, checked_in, completed, no_show, cancelled, declined.")
    deposit_paid: bool = Field(default=False, description="True once a deposit is collected; locks the booking.")
    deposit_amount: float = Field(default=0.0, ge=0, description="Amount collected as a deposit.")
    payment_status: str = Field(default="unpaid", description="unpaid, partial, paid, or waived.")
    fee_assessed: float = Field(default=0.0, ge=0, description="No-show / cancellation fee assessed.")
    satisfaction: float = Field(default=0.0, ge=0, le=100, description="Hidden satisfaction outcome.")
    delay_min: int = Field(default=0, ge=0, description="Hidden lateness in minutes.")
    notes: str = Field(default="", description="Free-text notes.")


class BookingRequest(BaseModel):
    """A pending booking request."""
    request_id: str = Field(..., description="Stable id.")
    client_id: str = Field(..., description="Requesting client.")
    service_id: str = Field(..., description="Requested service.")
    preferred_day: int = Field(..., ge=0, description="Day the client prefers.")
    preferred_slot: int = Field(..., ge=0, description="Preferred start minute after 10:00.")
    source: str = Field(default="online", description="online, phone, or walkin.")
    status: str = Field(default="pending", description="pending, accepted, declined, or expired.")
    expires_day: int = Field(..., ge=0, description="Day the request expires if unhandled.")
    requires_deposit: bool = Field(default=False, description="Hidden flag derived from the service category.")
    on_hold_reason: Optional[str] = Field(default=None, description="Set when the client is on balance hold.")


class ContractPlan(BaseModel):
    """Reference data for a membership contract plan."""
    plan_id: str = Field(..., description="Plan identifier.")
    name: str = Field(..., description="Display name.")
    monthly_price: float = Field(..., ge=0, description="Monthly billing amount (or one-time price for a pack).")
    term_months: int = Field(..., ge=0, description="Contract term length.")
    commitment_months: int = Field(..., ge=0, description="Commitment length.")
    early_cancel_fee_months: int = Field(default=0, ge=0, description="Early-cancel fee in months of the monthly price.")
    cooling_off_days: int = Field(default=3, ge=0, description="Days after creation during which cancellation is free.")
    included_services: List[str] = Field(default_factory=list, description="Services covered by the plan.")
    visits_per_period: int = Field(default=0, ge=0, description="Entitled visits per billing period (0 = unlimited).")
    rollover_limit: int = Field(default=0, ge=0, description="Hidden maximum unused visits that roll into the next period.")
    fair_use_cap: Optional[int] = Field(default=None, description="Hidden cap on included services per period.")
    discount_pct: float = Field(default=0.0, ge=0, le=100, description="Discount on non-covered services.")
    billing_cycle_days: int = Field(default=30, ge=0, description="Length of one billing cycle in days.")
    amend_limit_per_term: int = Field(default=2, ge=0, description="Maximum amendments allowed per term.")


class PendingAmendment(BaseModel):
    """A staged contract amendment waiting for the next billing cycle."""
    plan_id: Optional[str] = Field(default=None, description="New plan id, if changing plans.")
    add_service: Optional[str] = Field(default=None, description="Service to add to the contract.")
    remove_service: Optional[str] = Field(default=None, description="Service to remove from the contract.")
    auto_renew: Optional[str] = Field(default=None, description="String 'true'/'false' for the auto_renew change.")
    effective_day: int = Field(default=0, description="Day the amendment takes effect.")


class Contract(BaseModel):
    """A client's active or historical contract."""
    contract_id: str = Field(..., description="Stable id.")
    client_id: str = Field(..., description="Owning client.")
    plan_id: str = Field(..., description="Selected plan.")
    status: str = Field(default="active", description="active, grace, suspended, cancelled, or expired.")
    start_day: int = Field(..., ge=-100, description="Day contract began.")
    current_period_start: int = Field(..., ge=-100, description="Start of the current billing period.")
    next_billing_day: int = Field(..., ge=-100, description="Next scheduled billing day.")
    term_end_day: int = Field(..., ge=-100, description="End of the full term.")
    commitment_end_day: int = Field(..., ge=-100, description="End of the commitment period.")
    auto_renew: bool = Field(default=True, description="Whether the contract bills and renews automatically.")
    payment_method: str = Field(default="card", description="Payment method on file for billing.")
    visits_used: int = Field(default=0, ge=0, description="Entitlement visits used this period.")
    visits_entitled: int = Field(default=0, ge=0, description="Entitlement visits permitted this period.")
    accrued_visits: int = Field(default=0, ge=0, description="Banked unused visits.")
    rollover_used: int = Field(default=0, ge=0, description="Rollover visits used this period.")
    pending_amendment: Optional[PendingAmendment] = Field(default=None, description="Staged amendment, if any.")
    amendments_this_term: int = Field(default=0, ge=0, description="Amendments applied during the current term.")
    payment_fail_count: int = Field(default=0, ge=0, description="Consecutive failed payments.")
    grace_start_day: Optional[int] = Field(default=None, description="Day the contract entered grace, if any.")
    added_services: List[str] = Field(default_factory=list, description="Services added to the plan by amendment.")
    removed_services: List[str] = Field(default_factory=list, description="Services removed from the plan by amendment.")
    notes: str = Field(default="", description="Free-text notes.")


class Invoice(BaseModel):
    """An invoice."""
    invoice_id: str = Field(..., description="Stable id.")
    client_id: str = Field(..., description="Billed client.")
    appointment_id: Optional[str] = Field(default=None, description="Related appointment, if any.")
    contract_id: Optional[str] = Field(default=None, description="Related contract, if any.")
    type: str = Field(..., description="appointment, contract, fee, amendment, or deposit.")
    amount: float = Field(..., ge=0, description="Original invoice amount.")
    balance: float = Field(..., ge=0, description="Remaining unpaid balance.")
    status: str = Field(default="open", description="draft, open, paid, void, or past_due.")
    due_day: int = Field(..., ge=-100, description="Day payment is due.")
    created_day: int = Field(..., ge=-100, description="Day the invoice was created.")
    paid_day: Optional[int] = Field(default=None, description="Day the invoice was fully paid, if any.")
    payment_method: Optional[str] = Field(default=None, description="Method used or expected to pay.")
    notes: str = Field(default="", description="Free-text notes.")


class Payment(BaseModel):
    """A recorded payment."""
    payment_id: str = Field(..., description="Stable id.")
    invoice_id: str = Field(..., description="Invoice the payment applies to.")
    amount: float = Field(..., ge=0, description="Amount paid.")
    method: str = Field(default="card", description="card, cash, gift_card, or deposit.")
    date: int = Field(..., ge=-100, description="Day the payment was recorded.")
    kind: str = Field(default="checkout", description="checkout, deposit, autopay, no_show_fee, cancel_fee, amendment_fee, or waiver.")


class Part(BaseModel):
    """A repair part that can be ordered."""
    part_id: str = Field(..., description="Stable id.")
    name: str = Field(..., description="Display name.")
    for_type: str = Field(..., description="Equipment type the part repairs.")
    price: float = Field(..., ge=0, description="Cost to order.")
    delivery_delay_days: int = Field(..., ge=0, description="Hidden number of days before the part arrives.")


class Order(BaseModel):
    """A part order waiting for delivery."""
    part_id: str = Field(..., description="Ordered part id.")
    arrives_day: int = Field(..., ge=0, description="Day the part arrives.")


# =====================================================================
# Reference data builders
# =====================================================================

def _default_services() -> Dict[str, Service]:
    data = [
        ("womens_cut", "Women's Cut", "hair", 45, 65.0, "stylist", ["chair"], 4.0, 0.0, 24, {"chair": 1.0}, 1.0, False),
        ("mens_cut", "Men's Cut", "hair", 30, 35.0, "stylist", ["chair", "clipper"], 3.0, 0.0, 24, {"chair": 1.0, "clipper": 3.0}, 1.0, False),
        ("blowout", "Blowout", "hair", 30, 45.0, "stylist", ["chair", "dryer"], 3.0, 0.0, 24, {"chair": 1.0, "dryer": 4.0}, 1.0, False),
        ("balayage", "Balayage", "hair", 150, 185.0, "stylist", ["chair", "dryer"], 12.0, 50.0, 48, {"chair": 2.0, "dryer": 6.0}, 3.0, True),
        ("full_color", "Full Color", "hair", 120, 150.0, "stylist", ["chair", "dryer"], 12.0, 50.0, 48, {"chair": 2.0, "dryer": 6.0}, 3.0, True),
        ("keratin", "Keratin Treatment", "hair", 90, 220.0, "stylist", ["chair", "dryer"], 18.0, 50.0, 48, {"chair": 2.0, "dryer": 5.0}, 3.0, True),
        ("mani_classic", "Classic Manicure", "nails", 45, 35.0, "nail_tech", ["sterilizer"], 4.0, 0.0, 24, {"sterilizer": 1.0}, 1.0, False),
        ("gel_manicure", "Gel Manicure", "nails", 60, 55.0, "nail_tech", ["sterilizer", "nail_lamp"], 6.0, 0.0, 24, {"nail_lamp": 2.0, "sterilizer": 1.0}, 1.0, False),
        ("pedicure_deluxe", "Deluxe Pedicure", "nails", 75, 75.0, "nail_tech", ["sterilizer", "basin"], 8.0, 0.0, 24, {"basin": 2.0, "sterilizer": 1.0}, 1.0, False),
        ("signature_facial", "Signature Facial", "skin", 60, 95.0, "esthetician", ["sterilizer", "steamer"], 8.0, 25.0, 24, {"steamer": 5.0, "sterilizer": 1.0}, 1.0, False),
        ("deep_tissue", "Deep Tissue Massage", "body", 60, 110.0, "therapist", ["table"], 6.0, 25.0, 24, {"table": 4.0}, 1.0, False),
        ("lash_ext", "Lash Extensions", "skin", 120, 160.0, "esthetician", ["sterilizer"], 10.0, 50.0, 48, {"sterilizer": 2.0}, 2.0, True),
        ("brow_wax", "Brow Wax", "hair", 15, 25.0, "esthetician", ["warmer"], 2.0, 0.0, 24, {"warmer": 2.0}, 1.0, False),
        ("bridal_updo", "Bridal Updo", "hair", 90, 150.0, "stylist", ["chair", "dryer"], 10.0, 50.0, 72, {"chair": 2.0, "dryer": 4.0}, 2.0, False),
        ("spa_package", "Day Spa Package", "body", 240, 350.0, "therapist", ["table", "basin", "steamer"], 25.0, 100.0, 72, {"table": 4.0, "basin": 2.0, "steamer": 5.0}, 3.0, False),
    ]
    out = {}
    for sid, name, cat, dur, price, role, eq, cost, dep, notice, wear, weight, patch in data:
        out[sid] = Service(
            service_id=sid, name=name, category=cat, duration_min=dur, price=price,
            role_required=role, equipment_required=list(eq), consumable_cost=cost,
            deposit_pct=dep, notice_hours=notice, wear_points=dict(wear),
            visit_weight=weight, requires_patch_test=patch,
        )
    return out


def _default_staff() -> Dict[str, StaffMember]:
    data = [
        ("staff_sasha", "Sasha", "stylist", 8.0, 8, ["chemical", "lashes"], 150.0, 20.0, 80),
        ("staff_marcus", "Marcus", "stylist", 6.0, 9, ["chemical"], 140.0, 15.0, 75),
        ("staff_tessa", "Tessa", "stylist", 4.0, 7, [], 90.0, 10.0, 70),
        ("staff_yuki", "Yuki", "nail_tech", 7.0, 8, [], 120.0, 15.0, 75),
        ("staff_priya", "Priya", "esthetician", 6.0, 7, ["lashes"], 130.0, 12.0, 72),
        ("staff_jonas", "Jonas", "therapist", 5.0, 6, [], 130.0, 10.0, 70),
    ]
    out = {}
    for sid, name, role, skill, ceiling, lic, wage, fatigue, loyalty in data:
        out[sid] = StaffMember(
            staff_id=sid, name=name, role=role, visible_skill=skill, skill_ceiling=ceiling,
            license=list(lic), wage_daily=wage, fatigue=float(fatigue), loyalty=float(loyalty),
        )
    return out


def _default_equipment() -> Dict[str, Equipment]:
    def mk(eid, etype, comps, modes, threshold, defect=None, eff=None, values=None):
        vals = values if values is not None else {}
        sc = {}
        for i, comp in enumerate(comps):
            sc[comp] = float(vals.get(comp, [6.0, 10.0, 8.0, 12.0][i % 4]))
        return Equipment(
            equipment_id=eid, equipment_type=etype, sub_components=sc,
            test_modes=list(modes), failure_threshold=float(threshold),
            effective_threshold=float(eff if eff is not None else threshold),
            latent_defect=defect,
        )
    out = {}
    out["hood_dryer_a"] = mk("hood_dryer_a", "dryer", ["motor_wear", "heating_element_health", "filter_clog"], ["visual", "electrical", "thermal"], 85, None, None, {"motor_wear": 6.0, "heating_element_health": 5.0, "filter_clog": 8.0})
    out["hood_dryer_b"] = mk("hood_dryer_b", "dryer", ["motor_wear", "heating_element_health", "filter_clog"], ["visual", "electrical", "thermal"], 85, "cracked_heating_element", 60, {"motor_wear": 10.0, "heating_element_health": 8.0, "filter_clog": 6.0})
    out["clipper_kit"] = mk("clipper_kit", "clipper", ["motor_wear", "blade_wear"], ["visual", "electrical", "blade"], 80, "dull_blade", 65, {"motor_wear": 8.0, "blade_wear": 10.0})
    out["autoclave"] = mk("autoclave", "sterilizer", ["seal_integrity", "heating_element_health"], ["visual", "pressure", "thermal"], 90, "seal_fatigue", 80, {"seal_integrity": 12.0, "heating_element_health": 10.0})
    out["uv_lamp"] = mk("uv_lamp", "nail_lamp", ["bulb_life", "electrical_health"], ["visual", "electrical"], 80, None, None, {"bulb_life": 15.0, "electrical_health": 8.0})
    out["facial_steamer"] = mk("facial_steamer", "steamer", ["heating_element_health", "seal_integrity"], ["visual", "thermal", "pressure"], 85, None, None, {"heating_element_health": 8.0, "seal_integrity": 10.0})
    out["massage_table"] = mk("massage_table", "table", ["structural_fatigue"], ["visual", "load"], 75, None, None, {"structural_fatigue": 10.0})
    out["styling_chair_a"] = mk("styling_chair_a", "chair", ["structural_fatigue", "hydraulic_wear"], ["visual", "load"], 80, "worn_hydraulic", 60, {"structural_fatigue": 8.0, "hydraulic_wear": 6.0})
    out["pedicure_basin"] = mk("pedicure_basin", "basin", ["structural_fatigue", "hydraulic_wear"], ["visual", "load"], 85, None, None, {"structural_fatigue": 10.0, "hydraulic_wear": 8.0})
    out["wax_warmer"] = mk("wax_warmer", "warmer", ["heating_element_health"], ["visual", "thermal"], 90, None, None, {"heating_element_health": 8.0})
    for e in out.values():
        e.wear = round(sum(e.sub_components.values()) / len(e.sub_components), 2)
    return out


def _default_clients() -> Dict[str, Client]:
    data = [
        ("cli_01", "Maya Chen", "vip", 90.0, 0, 0.05, 0.0, 250.0, True, "staff_sasha", None, 85.0, "ctr_001"),
        ("cli_02", "Olivia Reed", "regular", 70.0, 0, 0.15, 0.0, 150.0, True, None, "dye_sensitive", 78.0, "ctr_002"),
        ("cli_03", "Grace Alvarez", "new", 40.0, 0, 0.20, 0.0, 60.0, False, None, None, 65.0, None),
        ("cli_04", "Priya Patel", "regular", 55.0, 0, 0.30, 120.0, 150.0, True, None, None, 60.0, None),
        ("cli_05", "Sofia Rossi", "vip", 85.0, 0, 0.05, 0.0, 250.0, True, None, "acne_prone", 82.0, "ctr_003"),
        ("cli_06", "Emma Liu", "new", 30.0, 0, 0.25, 0.0, 60.0, True, None, None, 55.0, None),
        ("cli_07", "Noah Kim", "regular", 65.0, 0, 0.10, 0.0, 150.0, True, None, None, 75.0, "ctr_004"),
        ("cli_08", "Ava Johnson", "new", 20.0, 0, 0.35, 0.0, 60.0, False, None, None, 40.0, None),
        ("cli_09", "Mia Garcia", "regular", 68.0, 0, 0.10, 0.0, 150.0, True, None, None, 74.0, "ctr_005"),
        ("cli_10", "Layla Brown", "new", 35.0, 0, 0.15, 40.0, 60.0, True, None, None, 52.0, None),
    ]
    out = {}
    for cid, name, tier, loyalty, nsc, rate, bal, limit, card, pref, sens, sat, ctr in data:
        out[cid] = Client(
            client_id=cid, name=name, tier=tier, loyalty_score=loyalty, no_show_count=nsc,
            no_show_rate=rate, balance_due=bal, credit_limit=limit, on_file_card=card,
            preferred_staff=pref, sensitivity=sens, satisfaction=sat, contract_id=ctr,
        )
    return out


def _default_contract_plans() -> Dict[str, ContractPlan]:
    data = [
        ("glow_member", "Glow Member", 89.0, 12, 12, 2, 3, ["womens_cut", "mens_cut", "blowout", "brow_wax"], 1, 1, None, 5.0, 30, 2),
        ("unlimited_blowout", "Unlimited Blowout", 129.0, 6, 6, 2, 3, ["blowout"], 0, 0, 10, 10.0, 30, 2),
        ("color_club", "Color Club", 159.0, 12, 12, 2, 3, ["full_color", "balayage", "keratin"], 1, 1, None, 10.0, 30, 2),
        ("nails_pro", "Nails Pro", 79.0, 12, 12, 2, 3, ["mani_classic", "gel_manicure", "pedicure_deluxe"], 2, 1, None, 10.0, 30, 2),
        ("spa_escape", "Spa Escape", 199.0, 12, 6, 2, 3, ["signature_facial", "deep_tissue"], 2, 1, None, 15.0, 30, 2),
        ("signature_12", "Signature 12-Pack", 600.0, 12, 0, 0, 3, ["womens_cut", "mens_cut", "blowout"], 12, 1, None, 0.0, 30, 2),
    ]
    out = {}
    for pid, name, price, term, commit, early, cool, incl, visits, roll, cap, disc, cycle, amend in data:
        out[pid] = ContractPlan(
            plan_id=pid, name=name, monthly_price=price, term_months=term,
            commitment_months=commit, early_cancel_fee_months=early, cooling_off_days=cool,
            included_services=list(incl), visits_per_period=visits, rollover_limit=roll,
            fair_use_cap=cap, discount_pct=disc, billing_cycle_days=cycle, amend_limit_per_term=amend,
        )
    return out


def _default_parts() -> Dict[str, Part]:
    data = [
        ("part_filter", "Dryer Filter", "dryer", 18.0, 2),
        ("part_blades", "Clipper Blades", "clipper", 45.0, 3),
        ("part_seal", "Autoclave Seal", "sterilizer", 30.0, 2),
        ("part_bulb", "UV Bulb", "nail_lamp", 25.0, 2),
        ("part_piston", "Hydraulic Piston", "chair", 60.0, 4),
        ("part_element", "Heating Element", "dryer", 50.0, 3),
    ]
    out = {}
    for pid, name, ftype, price, delay in data:
        out[pid] = Part(part_id=pid, name=name, for_type=ftype, price=price, delivery_delay_days=delay)
    return out


def _default_contracts() -> Dict[str, Contract]:
    plans = _default_contract_plans()
    client_plan = [
        ("ctr_001", "cli_01", "glow_member"),
        ("ctr_002", "cli_02", "color_club"),
        ("ctr_003", "cli_05", "spa_escape"),
        ("ctr_004", "cli_07", "signature_12"),
        ("ctr_005", "cli_09", "unlimited_blowout"),
    ]
    out = {}
    for cid, cli, pid in client_plan:
        plan = plans[pid]
        if pid == "signature_12":
            nb = 9999
        else:
            nb = 25
        out[cid] = Contract(
            contract_id=cid, client_id=cli, plan_id=pid, status="active",
            start_day=-5, current_period_start=-5, next_billing_day=nb,
            term_end_day=-5 + 30 * plan.term_months,
            commitment_end_day=-5 + 30 * plan.commitment_months,
            auto_renew=(pid != "signature_12"), payment_method="card",
            visits_used=0, visits_entitled=plan.visits_per_period,
            accrued_visits=0, rollover_used=0, amendments_this_term=0, payment_fail_count=0,
        )
    return out


def _default_invoices() -> Dict[str, Invoice]:
    inv1 = Invoice(invoice_id="inv_0001", client_id="cli_04", type="fee", amount=120.0, balance=120.0,
                   status="open", due_day=0, created_day=-1, notes="Outstanding cancellation fee.")
    inv2 = Invoice(invoice_id="inv_0002", client_id="cli_10", type="fee", amount=40.0, balance=40.0,
                   status="open", due_day=0, created_day=-1, notes="Outstanding cancellation fee.")
    return {"inv_0001": inv1, "inv_0002": inv2}


def _default_appointments() -> Dict[str, Appointment]:
    data = [
        ("appt_001", "cli_01", "staff_sasha", "womens_cut", 0, 0),
        ("appt_002", "cli_06", "staff_marcus", "blowout", 0, 60),
        ("appt_003", "cli_07", "staff_yuki", "mani_classic", 0, 0),
        ("appt_004", "cli_05", "staff_priya", "signature_facial", 0, 0),
        ("appt_005", "cli_09", "staff_tessa", "blowout", 0, 90),
        ("appt_006", "cli_10", "staff_priya", "brow_wax", 0, 120),
        ("appt_007", "cli_02", "staff_sasha", "full_color", 1, 0),
        ("appt_008", "cli_03", "staff_marcus", "mens_cut", 1, 0),
        ("appt_009", "cli_04", "staff_yuki", "pedicure_deluxe", 1, 60),
        ("appt_010", "cli_06", "staff_yuki", "gel_manicure", 1, 150),
        ("appt_011", "cli_08", "staff_priya", "brow_wax", 1, 0),
        ("appt_012", "cli_05", "staff_jonas", "deep_tissue", 1, 0),
        ("appt_013", "cli_07", "staff_tessa", "womens_cut", 1, 0),
    ]
    out = {}
    for aid, cli, staff, svc, day, start in data:
        dur = _default_services()[svc].duration_min
        out[aid] = Appointment(
            appointment_id=aid, client_id=cli, staff_id=staff, service_id=svc,
            day=day, start_min=start, duration_min=dur, status="confirmed",
        )
    return out


class GlowDeskState(BaseModel):
    """Main model holding the complete GlowDesk simulation state."""
    salon: Salon = Field(default_factory=Salon, description="Global salon state.")
    services: Dict[str, Service] = Field(default_factory=_default_services, description="Service reference data.")
    staff: Dict[str, StaffMember] = Field(default_factory=_default_staff, description="Staff members.")
    equipment: Dict[str, Equipment] = Field(default_factory=_default_equipment, description="Equipment units.")
    clients: Dict[str, Client] = Field(default_factory=_default_clients, description="Clients.")
    appointments: Dict[str, Appointment] = Field(default_factory=_default_appointments, description="Appointments.")
    booking_requests: Dict[str, BookingRequest] = Field(default_factory=dict, description="Booking requests.")
    contract_plans: Dict[str, ContractPlan] = Field(default_factory=_default_contract_plans, description="Contract plan reference data.")
    contracts: Dict[str, Contract] = Field(default_factory=_default_contracts, description="Client contracts.")
    invoices: Dict[str, Invoice] = Field(default_factory=_default_invoices, description="Invoices.")
    payments: Dict[str, Payment] = Field(default_factory=dict, description="Payments.")
    parts: Dict[str, Part] = Field(default_factory=_default_parts, description="Repair part reference data.")
    orders: List[Order] = Field(default_factory=list, description="Outstanding part orders.")
    parts_inventory: Dict[str, int] = Field(default_factory=dict, description="Delivered parts not yet used.")
    sterile_batches: int = Field(default=24, ge=0, description="Remaining sterile-tool batches.")
    seed: int = Field(default=20240501, description="Deterministic RNG seed.")
    rng_counter: int = Field(default=0, ge=0, description="RNG draw counter for reproducibility.")
    next_appointment_id: int = Field(default=14, ge=0, description="Next appointment id counter.")
    next_request_id: int = Field(default=1, ge=0, description="Next booking request id counter.")
    next_invoice_id: int = Field(default=3, ge=0, description="Next invoice id counter.")
    next_payment_id: int = Field(default=1, ge=0, description="Next payment id counter.")
    next_contract_id: int = Field(default=6, ge=0, description="Next contract id counter.")
    closed: bool = Field(default=False, description="True once the salon closes (cash < 0 at day end).")


DATABASE_SCHEMA = [
    Salon, Service, StaffMember, Equipment, Client, Appointment, BookingRequest,
    ContractPlan, PendingAmendment, Contract, Invoice, Payment, Part, Order, GlowDeskState,
]


# =====================================================================
# Environment class
# =====================================================================

class GlowDesk:
    """A beauty-salon management simulation over 30 operating days."""

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = GlowDeskState(**config)
        self._sync_receivables()
        for client in self.config.clients.values():
            self._update_client_balance(client.client_id)

    # ---------------------------------------------------------------
    # Deterministic RNG helpers
    # ---------------------------------------------------------------

    def _rand(self):
        """Return a fresh seeded Random and advance the draw counter."""
        rng = random.Random(self.config.seed + self.config.rng_counter)
        self.config.rng_counter += 1
        return rng

    def _rand_choice(self, seq):
        """Deterministic choice from a list/tuple using the seeded RNG."""
        rng = self._rand()
        return seq[rng.randrange(len(seq))]

    def _rand_choice_dict(self, d):
        keys = sorted(d.keys())
        return d[self._rand_choice(keys)]

    # ---------------------------------------------------------------
    # Band helpers (visible qualitative views of hidden numerics)
    # ---------------------------------------------------------------

    def _reputation_band(self, rep: float) -> str:
        if rep < 40:
            return "struggling"
        if rep < 60:
            return "steady"
        if rep < 75:
            return "popular"
        if rep < 90:
            return "renowned"
        return "beloved"

    def _hygiene_band(self, h: float) -> str:
        if h >= 85:
            return "sparkling"
        if h >= 70:
            return "clean"
        if h >= 55:
            return "acceptable"
        if h >= 40:
            return "questionable"
        return "poor"

    def _energy_band(self, f: float) -> str:
        if f < 26:
            return "energized"
        if f < 51:
            return "fresh"
        if f < 61:
            return "steady"
        if f < 81:
            return "tired"
        return "worn out"

    def _condition_band(self, w: float) -> str:
        if w < 30:
            return "excellent"
        if w < 55:
            return "good"
        if w < 70:
            return "showing signs of wear"
        if w < 85:
            return "worn"
        return "failing"

    def _sub_band(self, v: float) -> str:
        if v < 30:
            return "low"
        if v < 55:
            return "medium"
        if v < 70:
            return "elevated"
        return "high"

    def _remaining_life(self, w: float) -> str:
        if w < 40:
            return "high"
        if w < 60:
            return "medium"
        if w < 80:
            return "low"
        return "critical"

    def _sat_band(self, q: float) -> str:
        if q >= 85:
            return "delighted"
        if q >= 70:
            return "happy"
        if q >= 55:
            return "neutral"
        if q >= 40:
            return "unhappy"
        return "upset"

    def _fmt_time(self, minutes: int) -> str:
        total = 600 + int(minutes)
        return f"{total // 60:02d}:{total % 60:02d}"

    # ---------------------------------------------------------------
    # Ledger helpers
    # ---------------------------------------------------------------

    def _adjust_cash(self, delta: float):
        self.config.salon.cash = round(self.config.salon.cash + delta, 2)
        self.config.salon.cumulative_profit = round(self.config.salon.cumulative_profit + delta, 2)

    def _adjust_reputation(self, delta: float):
        self.config.salon.reputation = round(max(0.0, min(100.0, self.config.salon.reputation + delta)), 2)

    def _sync_receivables(self):
        total = sum(i.balance for i in self.config.invoices.values() if i.status in ("open", "past_due"))
        self.config.salon.receivables_total = round(total, 2)

    def _update_client_balance(self, client_id: str):
        client = self.config.clients[client_id]
        total = sum(i.balance for i in self.config.invoices.values()
                    if i.client_id == client_id and i.status in ("open", "past_due"))
        client.balance_due = round(total, 2)

    def _create_invoice(self, client_id: str, inv_type: str, amount: float,
                        appointment_id: Optional[str] = None, contract_id: Optional[str] = None,
                        due_day: Optional[int] = None, method: Optional[str] = None,
                        notes: str = "") -> Invoice:
        inv_id = f"inv_{self.config.next_invoice_id:04d}"
        self.config.next_invoice_id += 1
        day = self.config.salon.day
        inv = Invoice(
            invoice_id=inv_id, client_id=client_id, appointment_id=appointment_id,
            contract_id=contract_id, type=inv_type, amount=round(amount, 2),
            balance=round(amount, 2), status="open", due_day=due_day if due_day is not None else day,
            created_day=day, paid_day=None, payment_method=method, notes=notes,
        )
        self.config.invoices[inv_id] = inv
        self._update_client_balance(client_id)
        self._sync_receivables()
        return inv

    def _pay_invoice(self, invoice: Invoice, amount: float, method: str, kind: str) -> Payment:
        amount = round(amount, 2)
        pay_id = f"pay_{self.config.next_payment_id:04d}"
        self.config.next_payment_id += 1
        payment = Payment(payment_id=pay_id, invoice_id=invoice.invoice_id, amount=amount,
                          method=method, date=self.config.salon.day, kind=kind)
        self.config.payments[pay_id] = payment
        if amount >= invoice.balance - 0.001:
            invoice.balance = 0.0
            invoice.status = "paid"
            invoice.paid_day = self.config.salon.day
            invoice.payment_method = method
        else:
            invoice.balance = round(invoice.balance - amount, 2)
        self._adjust_cash(amount)
        self._update_client_balance(invoice.client_id)
        self._sync_receivables()
        return payment

    def _charge_and_collect(self, client_id: str, amount: float, method: str, kind: str,
                            inv_type: str, appointment_id: Optional[str] = None,
                            contract_id: Optional[str] = None) -> Optional[Invoice]:
        if amount <= 0:
            return None
        inv = self._create_invoice(client_id, inv_type, amount, appointment_id, contract_id, method=method)
        self._pay_invoice(inv, amount, method, kind)
        return inv

    # ---------------------------------------------------------------
    # Equipment helpers
    # ---------------------------------------------------------------

    def _recompute_wear(self, unit: Equipment):
        if unit.sub_components:
            unit.wear = round(sum(unit.sub_components.values()) / len(unit.sub_components), 2)
        else:
            unit.wear = 0.0

    def _apply_equipment_wear(self, unit: Equipment, points: float):
        if points <= 0:
            return
        mapping = {
            "dryer": [("motor_wear", 0.5), ("filter_clog", 0.5)],
            "clipper": [("blade_wear", 0.6), ("motor_wear", 0.4)],
            "sterilizer": [("seal_integrity", 0.5), ("heating_element_health", 0.5)],
            "nail_lamp": [("bulb_life", 0.6), ("electrical_health", 0.4)],
            "steamer": [("heating_element_health", 0.6), ("seal_integrity", 0.4)],
            "table": [("structural_fatigue", 1.0)],
            "chair": [("structural_fatigue", 0.5), ("hydraulic_wear", 0.5)],
            "basin": [("structural_fatigue", 0.6), ("hydraulic_wear", 0.4)],
            "warmer": [("heating_element_health", 1.0)],
        }
        for comp, frac in mapping.get(unit.equipment_type, []):
            if comp in unit.sub_components:
                unit.sub_components[comp] = min(100.0, unit.sub_components[comp] + points * frac)
        self._recompute_wear(unit)

    def _add_to_component(self, eq: Equipment, names, amount: float):
        present = [n for n in names if n in eq.sub_components]
        if not present:
            if eq.sub_components:
                first = list(eq.sub_components.keys())[0]
                eq.sub_components[first] = min(100.0, eq.sub_components[first] + amount)
            return
        share = amount / len(present)
        for n in present:
            eq.sub_components[n] = min(100.0, eq.sub_components[n] + share)

    def _apply_test_wear(self, eq: Equipment, mode: str, wear_add: float):
        if mode == "visual":
            if eq.sub_components:
                share = wear_add / len(eq.sub_components)
                for k in eq.sub_components:
                    eq.sub_components[k] = min(100.0, eq.sub_components[k] + share)
        elif mode == "electrical":
            self._add_to_component(eq, ["motor_wear", "electrical_health"], wear_add)
        elif mode == "thermal":
            self._add_to_component(eq, ["heating_element_health"], round(wear_add * 0.6, 2))
            self._add_to_component(eq, ["filter_clog"], round(wear_add * 0.4, 2))
        elif mode == "load":
            self._add_to_component(eq, ["structural_fatigue"], round(wear_add * 0.6, 2))
            self._add_to_component(eq, ["hydraulic_wear"], round(wear_add * 0.4, 2))
        elif mode == "pressure":
            self._add_to_component(eq, ["seal_integrity"], wear_add)
        elif mode == "blade":
            self._add_to_component(eq, ["blade_wear"], wear_add)
        self._recompute_wear(eq)

    def _test_reveal(self, eq: Equipment, mode: str) -> Dict[str, str]:
        reveal_map = {
            "visual": list(eq.sub_components.keys()),
            "electrical": ["motor_wear", "electrical_health"],
            "thermal": ["heating_element_health", "filter_clog"],
            "load": ["structural_fatigue", "hydraulic_wear"],
            "pressure": ["seal_integrity"],
            "blade": ["blade_wear"],
        }
        revealed = {}
        for name in reveal_map.get(mode, []):
            if name in eq.sub_components:
                revealed[name] = self._sub_band(eq.sub_components[name])
        return revealed

    def _defect_for_mode(self, mode: str) -> Optional[str]:
        return {
            "thermal": "cracked_heating_element",
            "load": "worn_hydraulic",
            "blade": "dull_blade",
            "pressure": "seal_fatigue",
        }.get(mode)

    def _part_for_type(self, etype: str) -> str:
        return {
            "dryer": "part_filter",
            "clipper": "part_blades",
            "sterilizer": "part_seal",
            "nail_lamp": "part_bulb",
            "steamer": "part_element",
            "warmer": "part_element",
            "table": "part_piston",
            "chair": "part_piston",
            "basin": "part_piston",
        }.get(etype, "part_filter")

    def _symptom_prose(self, eq: Equipment) -> str:
        if eq.wear < 30:
            return "Runs smoothly; no issues noticed."
        comps = eq.sub_components
        worst = max(comps, key=lambda k: comps[k])
        worst_val = comps[worst]
        t = eq.equipment_type
        if t == "dryer":
            if worst == "filter_clog":
                if worst_val >= 70:
                    return "Smells faintly of burnt dust."
                return "Wheezing, as if struggling to pull air."
            if worst == "heating_element_health":
                return "Heats unevenly; temperature fluctuates."
            return "The motor runs noisily."
        if t == "chair":
            return "Creaks and wobbles under load."
        if t == "clipper":
            return "Blades pull and snag on hair."
        if t == "sterilizer":
            return "Door seal looks dry and cracked."
        if t == "nail_lamp":
            return "Bulbs look dim; curing takes longer."
        if t == "steamer":
            return "Steam output is weak and sputtering."
        if t == "table":
            return "The frame creaks under pressure."
        if t == "basin":
            return "The basin wobbles; jets sputter."
        if t == "warmer":
            return "Wax heats unevenly."
        return "Shows signs of wear."

    def _equipment_units_of_type(self, etype: str) -> List[Equipment]:
        return sorted([u for u in self.config.equipment.values() if u.equipment_type == etype],
                      key=lambda u: u.equipment_id)

    def _missing_equipment(self, service: Service) -> Optional[str]:
        for etype in service.equipment_required:
            if not any(not u.out_of_service for u in self._equipment_units_of_type(etype)):
                return etype
        return None

    def _equipment_available(self, service: Service) -> bool:
        return self._missing_equipment(service) is None

    def _choose_equipment(self, service: Service) -> Dict[str, Equipment]:
        chosen = {}
        for etype in service.equipment_required:
            units = [u for u in self._equipment_units_of_type(etype) if not u.out_of_service]
            if units:
                chosen[etype] = min(units, key=lambda u: (u.wear, u.equipment_id))
        return chosen

    def _deliver_part(self, part_id: str) -> Optional[str]:
        for unit in sorted(self.config.equipment.values(), key=lambda u: u.equipment_id):
            if unit.out_of_service and unit.part_required == part_id:
                self._repair_unit(unit, part_id)
                return unit.equipment_id
        self.config.parts_inventory[part_id] = self.config.parts_inventory.get(part_id, 0) + 1
        return None

    def _repair_unit(self, unit: Equipment, part_id: str):
        sub_reduction = {
            "part_filter": "filter_clog",
            "part_blades": "blade_wear",
            "part_seal": "seal_integrity",
            "part_bulb": "bulb_life",
            "part_piston": "hydraulic_wear",
            "part_element": "heating_element_health",
        }
        target = sub_reduction.get(part_id)
        if target and target in unit.sub_components:
            unit.sub_components[target] = max(0.0, unit.sub_components[target] - 35.0)
        else:
            unit.sub_components["structural_fatigue"] = max(
                0.0, unit.sub_components.get("structural_fatigue", 0.0) - 35.0)
        self._recompute_wear(unit)
        unit.out_of_service = False
        unit.part_required = None

    # ---------------------------------------------------------------
    # Staff / scheduling helpers
    # ---------------------------------------------------------------

    def _service_license(self, service: Service) -> Optional[str]:
        if service.service_id in ("balayage", "full_color", "keratin"):
            return "chemical"
        if service.service_id == "lash_ext":
            return "lashes"
        return None

    def _staff_busy(self, staff_id: str, day: int, start_min: int, duration_min: int) -> bool:
        for a in self.config.appointments.values():
            if a.staff_id != staff_id or a.day != day:
                continue
            if a.status not in ("confirmed", "requested", "checked_in"):
                continue
            if start_min < a.start_min + a.duration_min and a.start_min < start_min + duration_min:
                return True
        return False

    def _staff_booked_minutes(self, staff_id: str, day: int) -> int:
        total = 0
        for a in self.config.appointments.values():
            if a.staff_id == staff_id and a.day == day and a.status in ("confirmed", "requested", "checked_in"):
                total += a.duration_min
        return total

    def _pick_staff(self, service: Service, day: int, slot: int) -> Optional[str]:
        lic = self._service_license(service)
        candidates = []
        for s in self.config.staff.values():
            if s.role != service.role_required:
                continue
            if s.status == "sick":
                continue
            if s.fatigue > 80:
                continue
            if lic and lic not in s.license:
                continue
            if self._staff_busy(s.staff_id, day, slot, service.duration_min):
                continue
            candidates.append((self._staff_booked_minutes(s.staff_id, day), s.staff_id))
        if not candidates:
            return None
        candidates.sort(key=lambda x: (x[0], x[1]))
        return candidates[0][1]

    def _staff_hold_reason(self, client: Client) -> Optional[str]:
        if client.balance_due > client.credit_limit + 0.001:
            return f"Client has an outstanding balance of ${client.balance_due:.2f} — collect before booking."
        if client.contract_id and client.contract_id in self.config.contracts:
            c = self.config.contracts[client.contract_id]
            if c.status in ("grace", "suspended"):
                return "Membership benefits are paused until the outstanding balance is resolved."
        return None

    # ---------------------------------------------------------------
    # Contract helpers
    # ---------------------------------------------------------------

    def _effective_included(self, contract: Contract) -> List[str]:
        plan = self.config.contract_plans[contract.plan_id]
        included = list(plan.included_services) + list(contract.added_services)
        for svc in contract.removed_services:
            if svc in included:
                included.remove(svc)
        return included

    def _visits_available(self, contract: Contract, plan: ContractPlan, weight: float) -> bool:
        if plan.visits_per_period == 0:
            if plan.fair_use_cap is not None:
                return contract.visits_used + weight <= plan.fair_use_cap
            return True
        return (plan.visits_per_period - contract.visits_used) + contract.accrued_visits >= weight

    def _consume_visit(self, contract: Contract, plan: ContractPlan, weight: float):
        if plan.visits_per_period == 0:
            contract.visits_used += int(weight)
            return
        remaining = plan.visits_per_period - contract.visits_used
        use_period = min(int(weight), max(0, remaining))
        contract.visits_used += use_period
        use_accrued = int(weight) - use_period
        if use_accrued > 0:
            use_accrued = min(use_accrued, contract.accrued_visits)
            contract.accrued_visits -= use_accrued
            contract.rollover_used += use_accrued

    def _apply_amendment(self, contract: Contract, changes: dict):
        st = self.config
        if "plan_id" in changes:
            old_plan = st.contract_plans[contract.plan_id]
            new_plan = st.contract_plans[changes["plan_id"]]
            contract.plan_id = new_plan.plan_id
            if new_plan.monthly_price > old_plan.monthly_price:
                contract.commitment_end_day += 90
                prorated = round((new_plan.monthly_price - old_plan.monthly_price) * 0.5, 2)
                if prorated > 0:
                    self._create_invoice(contract.client_id, "amendment", prorated, contract_id=contract.contract_id)
        if changes.get("add_service"):
            if changes["add_service"] not in contract.added_services:
                contract.added_services.append(changes["add_service"])
        if changes.get("remove_service"):
            if changes["remove_service"] not in contract.removed_services:
                contract.removed_services.append(changes["remove_service"])
        if "auto_renew" in changes:
            contract.auto_renew = bool(changes["auto_renew"])

    def _apply_pending_amendment(self, contract: Contract):
        pa = contract.pending_amendment
        if not pa:
            return
        changes = {}
        if pa.plan_id:
            changes["plan_id"] = pa.plan_id
        if pa.add_service:
            changes["add_service"] = pa.add_service
        if pa.remove_service:
            changes["remove_service"] = pa.remove_service
        if pa.auto_renew is not None:
            changes["auto_renew"] = (pa.auto_renew == "true")
        self._apply_amendment(contract, changes)
        contract.amendments_this_term += 1
        contract.pending_amendment = None

    # ---------------------------------------------------------------
    # Tools
    # ---------------------------------------------------------------

    @tool
    def view_dashboard(self) -> dict:
        """Show the salon dashboard summary.

        Args:
            None.

        Returns:
            Dictionary with day, cash, cumulative profit, reputation band, hygiene band,
            incident count, receivables total, active contracts and pending requests.
        """
        st = self.config
        active = sum(1 for c in st.contracts.values() if c.status == "active")
        pending = sum(1 for r in st.booking_requests.values() if r.status == "pending")
        return {
            "day": st.salon.day,
            "cash": st.salon.cash,
            "cumulative_profit": st.salon.cumulative_profit,
            "reputation_band": self._reputation_band(st.salon.reputation),
            "hygiene_band": self._hygiene_band(st.salon.hygiene_score),
            "incident_count": st.salon.incident_count,
            "receivables_total": st.salon.receivables_total,
            "active_contracts": active,
            "pending_requests": pending,
        }

    @tool
    def view_calendar(self, day: Optional[int] = None) -> dict:
        """List appointments and per-staff booked minutes for a day.

        Args:
            day: Day to inspect; defaults to the current day.

        Returns:
            Dictionary with the day, appointment list and staff booked minutes.
        """
        st = self.config
        d = day if day is not None else st.salon.day
        appts = sorted([a for a in st.appointments.values() if a.day == d],
                       key=lambda a: (a.start_min, a.appointment_id))
        items = []
        staff_minutes: Dict[str, int] = {}
        for a in appts:
            client = st.clients[a.client_id].name
            service = st.services[a.service_id].name
            staff = st.staff[a.staff_id].name
            items.append({
                "appointment_id": a.appointment_id,
                "client": client,
                "service": service,
                "staff": staff,
                "start_min": a.start_min,
                "start_time": self._fmt_time(a.start_min),
                "status": a.status,
            })
            staff_minutes[staff] = staff_minutes.get(staff, 0) + a.duration_min
        return {"day": d, "appointments": items, "staff_booked_minutes": staff_minutes}

    @tool
    def view_booking_requests(self) -> dict:
        """List pending booking requests with hold reasons.

        Args:
            None.

        Returns:
            Dictionary with pending requests.
        """
        st = self.config
        pending = sorted([r for r in st.booking_requests.values() if r.status == "pending"],
                         key=lambda r: r.request_id)
        items = []
        for r in pending:
            client = st.clients[r.client_id]
            items.append({
                "request_id": r.request_id,
                "client": client.name,
                "tier": client.tier,
                "service": st.services[r.service_id].name,
                "preferred_day": r.preferred_day,
                "preferred_slot": r.preferred_slot,
                "source": r.source,
                "expires_day": r.expires_day,
                "on_hold_reason": self._staff_hold_reason(client),
            })
        return {"requests": items}

    @tool
    def accept_request(self, request_id: str, staff_id: Optional[str] = None,
                       require_deposit: bool = False) -> dict:
        """Accept a pending booking request and create a confirmed appointment.

        Args:
            request_id: Booking request to accept.
            staff_id: Optional staff member to assign.
            require_deposit: If true, attempt to collect the hidden deposit.

        Returns:
            Dictionary with success flag and appointment details or refusal.
        """
        st = self.config
        req = st.booking_requests.get(request_id)
        if not req or req.status != "pending":
            return {"success": False, "message": "This booking request is no longer pending."}
        if req.expires_day < st.salon.day:
            req.status = "expired"
            return {"success": False, "message": "This request has expired."}
        if req.preferred_day < st.salon.day:
            return {"success": False, "message": "The preferred day for this request has already passed."}
        client = st.clients[req.client_id]
        service = st.services[req.service_id]

        hold = self._staff_hold_reason(client)
        if hold:
            return {"success": False, "message": hold}

        preferred = client.preferred_staff
        if preferred:
            if staff_id is not None and staff_id != preferred:
                pname = st.staff[preferred].name
                return {"success": False, "message": f"This client only books with {pname}."}
            staff_id = preferred

        if require_deposit and not client.on_file_card:
            return {"success": False,
                    "message": f"Deposit could not be collected — {client.name} has no card on file. Booking remains pending."}

        if staff_id is None:
            staff_id = self._pick_staff(service, req.preferred_day, req.preferred_slot)
            if staff_id is None:
                return {"success": False, "message": f"No available {service.role_required} at that time."}
        staff = st.staff[staff_id]
        if staff.status == "sick":
            return {"success": False, "message": f"{staff.name} is out sick and cannot be scheduled."}
        if staff.fatigue > 80:
            return {"success": False, "message": f"Cannot schedule {staff.name} — they need rest."}
        if self._staff_busy(staff_id, req.preferred_day, req.preferred_slot, service.duration_min):
            return {"success": False, "message": f"{staff.name} is already booked at that time."}
        lic = self._service_license(service)
        if lic and lic not in staff.license:
            return {"success": False, "message": f"{staff.name} is not licensed for {lic} services."}
        missing = self._missing_equipment(service)
        if missing:
            return {"success": False, "message": f"No available {missing} for this service."}

        appt_id = f"appt_{st.next_appointment_id:03d}"
        st.next_appointment_id += 1
        deposit_paid = False
        deposit_amount = 0.0
        payment_status = "unpaid"
        if require_deposit:
            deposit_amount = round(service.price * service.deposit_pct / 100.0, 2)
            if deposit_amount > 0:
                self._charge_and_collect(client.client_id, deposit_amount, "card", "deposit", "deposit")
                deposit_paid = True
                payment_status = "paid"
        appt = Appointment(
            appointment_id=appt_id, client_id=req.client_id, staff_id=staff_id,
            service_id=req.service_id, day=req.preferred_day, start_min=req.preferred_slot,
            duration_min=service.duration_min, status="confirmed",
            deposit_paid=deposit_paid, deposit_amount=deposit_amount, payment_status=payment_status,
        )
        st.appointments[appt_id] = appt
        req.status = "accepted"
        return {
            "success": True,
            "appointment_id": appt_id,
            "client": client.name,
            "service": service.name,
            "staff": staff.name,
            "day": appt.day,
            "start_time": self._fmt_time(appt.start_min),
            "deposit_paid": deposit_paid,
            "deposit_amount": deposit_amount,
            "payment_status": payment_status,
        }

    @tool
    def decline_request(self, request_id: str) -> dict:
        """Decline a pending booking request.

        Args:
            request_id: Booking request to decline.

        Returns:
            Dictionary with confirmation or refusal.
        """
        req = self.config.booking_requests.get(request_id)
        if not req or req.status != "pending":
            return {"success": False, "message": "This booking request is no longer pending."}
        req.status = "declined"
        return {"success": True, "message": f"Request {request_id} declined."}

    @tool
    def reschedule_appointment(self, appointment_id: str, new_day: int, new_slot: int) -> dict:
        """Move an appointment to a new day and slot.

        Args:
            appointment_id: Appointment to move.
            new_day: New operating day.
            new_slot: New start minute after 10:00.

        Returns:
            Dictionary with new appointment details or refusal.
        """
        st = self.config
        appt = st.appointments.get(appointment_id)
        if not appt or appt.status not in ("confirmed", "requested"):
            return {"success": False, "message": "Only confirmed appointments can be rescheduled."}
        service = st.services[appt.service_id]
        if appt.deposit_paid:
            hours = self._hours_between(appt.day, appt.start_min, new_day, new_slot)
            if hours <= service.notice_hours:
                return {"success": False,
                        "message": f"This appointment is secured by a deposit; it cannot be moved within {service.notice_hours} hours of its start."}
        staff = st.staff[appt.staff_id]
        if self._staff_busy(appt.staff_id, new_day, new_slot, service.duration_min):
            return {"success": False, "message": f"{staff.name} is already booked at that time."}
        missing = self._missing_equipment(service)
        if missing:
            return {"success": False, "message": f"No available {missing} for this service."}
        appt.day = new_day
        appt.start_min = new_slot
        return {
            "success": True,
            "appointment_id": appt.appointment_id,
            "client": st.clients[appt.client_id].name,
            "service": service.name,
            "staff": staff.name,
            "day": appt.day,
            "start_time": self._fmt_time(appt.start_min),
        }

    def _hours_between(self, old_day: int, old_min: int, new_day: int, new_min: int) -> float:
        old_total = old_day * 24 * 60 + old_min
        new_total = new_day * 24 * 60 + new_min
        return abs(new_total - old_total) / 60.0

    @tool
    def cancel_appointment(self, appointment_id: str, reason: str) -> dict:
        """Cancel a confirmed appointment for a salon-side reason.

        Args:
            appointment_id: Appointment to cancel.
            reason: Reason for cancellation.

        Returns:
            Dictionary with confirmation.
        """
        st = self.config
        appt = st.appointments.get(appointment_id)
        if not appt or appt.status not in ("confirmed", "requested"):
            return {"success": False, "message": "Only confirmed appointments can be cancelled."}
        client = st.clients[appt.client_id]
        appt.status = "cancelled"
        appt.notes = f"Salon cancel: {reason}"
        return {
            "success": True,
            "message": f"Appointment cancelled. {client.name} has been offered a free reschedule.",
            "appointment_id": appt.appointment_id,
        }

    @tool
    def assign_staff(self, appointment_id: str, staff_id: str) -> dict:
        """Change the assigned staff member of an appointment.

        Args:
            appointment_id: Appointment to update.
            staff_id: Staff member to assign.

        Returns:
            Dictionary with confirmation or refusal.
        """
        st = self.config
        appt = st.appointments.get(appointment_id)
        if not appt or appt.status not in ("confirmed", "requested"):
            return {"success": False, "message": "Only confirmed appointments can be reassigned."}
        if appt.deposit_paid:
            return {"success": False,
                    "message": "This appointment is secured by a deposit; its details can no longer be changed."}
        staff = st.staff.get(staff_id)
        if not staff:
            return {"success": False, "message": "Unknown staff member."}
        service = st.services[appt.service_id]
        if staff.role != service.role_required:
            return {"success": False, "message": f"{staff.name} does not perform {service.name}."}
        if staff.status == "sick":
            return {"success": False, "message": f"{staff.name} is out sick and cannot be scheduled."}
        if staff.fatigue > 80:
            return {"success": False, "message": f"Cannot schedule {staff.name} — they need rest."}
        if self._staff_busy(staff_id, appt.day, appt.start_min, service.duration_min):
            return {"success": False, "message": f"{staff.name} is already booked at that time."}
        lic = self._service_license(service)
        if lic and lic not in staff.license:
            return {"success": False, "message": f"{staff.name} is not licensed for {lic} services."}
        appt.staff_id = staff_id
        return {
            "success": True,
            "message": f"Assigned {staff.name} to appointment {appointment_id}.",
            "appointment_id": appt.appointment_id,
            "staff": staff.name,
        }

    @tool
    def view_staff(self, staff_id: Optional[str] = None) -> dict:
        """View staff roster or a single staff member's details.

        Args:
            staff_id: Optional staff member to inspect in detail.

        Returns:
            Dictionary with staff information.
        """
        st = self.config
        if staff_id is None:
            roster = []
            for s in sorted(st.staff.values(), key=lambda x: x.staff_id):
                roster.append({
                    "staff_id": s.staff_id,
                    "name": s.name,
                    "role": s.role,
                    "visible_skill": s.visible_skill,
                    "wage_daily": s.wage_daily,
                    "status": s.status,
                    "energy_band": self._energy_band(s.fatigue),
                })
            return {"staff": roster}
        s = st.staff.get(staff_id)
        if not s:
            return {"success": False, "message": "Unknown staff member."}
        if s.visible_skill >= s.skill_ceiling:
            note = "is hitting a training plateau"
        elif s.fatigue > 60:
            note = "seems near their limit"
        else:
            note = "in good form"
        return {
            "staff_id": s.staff_id,
            "name": s.name,
            "role": s.role,
            "visible_skill": s.visible_skill,
            "skill_ceiling": s.skill_ceiling,
            "license": list(s.license),
            "wage_daily": s.wage_daily,
            "status": s.status,
            "energy_band": self._energy_band(s.fatigue),
            "note": f"{s.name} {note}.",
        }

    @tool
    def train_staff(self, staff_id: str) -> dict:
        """Train a staff member for $50, raising skill toward the hidden ceiling.

        Args:
            staff_id: Staff member to train.

        Returns:
            Dictionary with confirmation or plateau message.
        """
        st = self.config
        s = st.staff.get(staff_id)
        if not s:
            return {"success": False, "message": "Unknown staff member."}
        if st.salon.cash < 50:
            return {"success": False, "message": "Insufficient cash for training."}
        self._adjust_cash(-50.0)
        if s.visible_skill < s.skill_ceiling:
            s.visible_skill = round(min(s.skill_ceiling, s.visible_skill + 0.5), 1)
            return {"success": True, "message": f"{s.name}'s skill is now {s.visible_skill:.1f}."}
        return {"success": True, "message": "No further improvement seems possible."}

    @tool
    def schedule_rest(self, staff_id: str, day: int) -> dict:
        """Schedule a rest day for a staff member.

        Args:
            staff_id: Staff member to rest.
            day: Day to rest.

        Returns:
            Dictionary with confirmation or refusal.
        """
        st = self.config
        s = st.staff.get(staff_id)
        if not s:
            return {"success": False, "message": "Unknown staff member."}
        if day < st.salon.day:
            return {"success": False, "message": "Cannot schedule rest in the past."}
        confirmed = [a for a in st.appointments.values()
                     if a.staff_id == staff_id and a.day == day and a.status == "confirmed"]
        if confirmed:
            return {"success": False,
                    "message": f"{s.name} has confirmed appointments that day — cancel them before scheduling rest."}
        if day not in s.rest_days:
            s.rest_days.append(day)
        return {"success": True, "message": f"{s.name} is scheduled to rest on day {day}."}

    @tool
    def inspect_equipment(self, equipment_id: str) -> dict:
        """Inspect an equipment unit's visible condition and symptoms.

        Args:
            equipment_id: Equipment unit to inspect.

        Returns:
            Dictionary with usage count, condition band, symptom prose and required part.
        """
        st = self.config
        eq = st.equipment.get(equipment_id)
        if not eq:
            return {"success": False, "message": "Unknown equipment unit."}
        return {
            "equipment_id": eq.equipment_id,
            "equipment_type": eq.equipment_type,
            "usage_count": eq.usage_count,
            "condition": self._condition_band(eq.wear),
            "symptom": self._symptom_prose(eq),
            "out_of_service": eq.out_of_service,
            "part_required": eq.part_required,
        }

    @tool
    def run_stress_test(self, equipment_id: str, mode: str) -> dict:
        """Run a diagnostic stress test on an equipment unit.

        Args:
            equipment_id: Equipment unit to test.
            mode: Diagnostic mode (visual, electrical, thermal, load, pressure, blade).

        Returns:
            Dictionary with revealed bands, remaining life and possible latent defect.
        """
        st = self.config
        eq = st.equipment.get(equipment_id)
        if not eq:
            return {"success": False, "message": "Unknown equipment unit."}
        mode_costs = {
            "visual": (10.0, 1.0),
            "electrical": (20.0, 3.0),
            "thermal": (30.0, 5.0),
            "load": (40.0, 6.0),
            "pressure": (25.0, 4.0),
            "blade": (15.0, 2.0),
        }
        if mode not in mode_costs:
            return {"success": False, "message": f"Unknown test mode {mode}."}
        if mode not in eq.test_modes:
            return {"success": False, "message": f"This test is not applicable to {eq.equipment_id}."}
        cost, wear_add = mode_costs[mode]
        if st.salon.cash < cost:
            return {"success": False, "message": "Insufficient cash for this test."}
        self._adjust_cash(-cost)
        eq.usage_count += 1
        self._apply_test_wear(eq, mode, wear_add)
        remaining = self._remaining_life(eq.wear)
        if eq.latent_defect:
            if eq.latent_defect == self._defect_for_mode(mode):
                revealed = self._test_reveal(eq, mode)
                return {
                    "success": True,
                    "equipment_id": eq.equipment_id,
                    "mode": mode,
                    "revealed": revealed,
                    "remaining_life": remaining,
                    "latent_defect": eq.latent_defect,
                    "message": f"Latent defect detected: {eq.latent_defect}.",
                }
            return {
                "success": True,
                "equipment_id": eq.equipment_id,
                "mode": mode,
                "message": "No anomalies found.",
                "remaining_life": remaining,
            }
        revealed = self._test_reveal(eq, mode)
        return {
            "success": True,
            "equipment_id": eq.equipment_id,
            "mode": mode,
            "revealed": revealed,
            "remaining_life": remaining,
        }

    @tool
    def perform_maintenance(self, equipment_id: str, action: str) -> dict:
        """Perform a maintenance action on an equipment unit.

        Args:
            equipment_id: Equipment unit to maintain.
            action: Maintenance action.

        Returns:
            Dictionary with confirmation or a warning.
        """
        st = self.config
        eq = st.equipment.get(equipment_id)
        if not eq:
            return {"success": False, "message": "Unknown equipment unit."}
        costs = {
            "clean_filter": 20.0,
            "lubricate": 20.0,
            "descale": 25.0,
            "replace_filter": 30.0,
            "replace_blades": 45.0,
            "replace_heating_element": 50.0,
            "replace_seal": 30.0,
            "professional_service": 60.0,
            "tighten": 20.0,
        }
        if action not in costs:
            return {"success": False, "message": f"Unknown maintenance action {action}."}
        cost = costs[action]
        if st.salon.cash < cost:
            return {"success": False, "message": "Insufficient cash for this maintenance."}
        self._adjust_cash(-cost)
        correct, harmful, target, amount = self._maintenance_effect(eq, action)
        if harmful:
            self._add_to_component(eq, [target], amount)
            self._recompute_wear(eq)
            return {"success": True,
                    "message": "The maintenance was performed, but it doesn't seem to have addressed anything."}
        if correct:
            if target is None:
                for k in eq.sub_components:
                    eq.sub_components[k] = max(0.0, eq.sub_components[k] - amount)
            else:
                eq.sub_components[target] = max(0.0, eq.sub_components[target] - amount)
            self._recompute_wear(eq)
            return {"success": True, "message": f"Maintenance complete — {eq.equipment_id} seems smoother."}
        return {"success": True,
                "message": "The maintenance was performed, but it doesn't seem to have addressed anything."}

    def _maintenance_effect(self, eq: Equipment, action: str):
        t = eq.equipment_type
        if action == "clean_filter":
            if t in ("dryer", "steamer"):
                target = "filter_clog" if "filter_clog" in eq.sub_components else "heating_element_health"
                return (True, False, target, 12.0)
            return (False, False, None, 0.0)
        if action == "lubricate":
            if t == "clipper":
                return (True, False, "blade_wear", 8.0)
            if t in ("chair", "basin"):
                return (True, False, "hydraulic_wear", 6.0)
            if t == "dryer":
                return (False, True, "motor_wear", 8.0)
            return (False, False, None, 0.0)
        if action == "descale":
            if t in ("steamer", "sterilizer"):
                return (True, False, "heating_element_health", 10.0)
            return (False, False, None, 0.0)
        if action == "replace_filter":
            if t == "dryer":
                return (True, False, "filter_clog", 25.0)
            return (False, False, None, 0.0)
        if action == "replace_blades":
            if t == "clipper":
                return (True, False, "blade_wear", 25.0)
            return (False, False, None, 0.0)
        if action == "replace_heating_element":
            if t in ("dryer", "steamer", "warmer", "sterilizer"):
                return (True, False, "heating_element_health", 30.0)
            return (False, False, None, 0.0)
        if action == "replace_seal":
            if t in ("sterilizer", "steamer"):
                return (True, False, "seal_integrity", 20.0)
            return (False, False, None, 0.0)
        if action == "professional_service":
            return (True, False, None, 10.0)
        if action == "tighten":
            if t in ("table", "chair", "basin"):
                return (True, False, "structural_fatigue", 10.0)
            return (False, False, None, 0.0)
        return (False, False, None, 0.0)

    @tool
    def order_part(self, part_id: str) -> dict:
        """Order a repair part; it arrives after a hidden delivery delay.

        Args:
            part_id: Part to order.

        Returns:
            Dictionary with expected delivery day.
        """
        st = self.config
        part = st.parts.get(part_id)
        if not part:
            return {"success": False, "message": "Unknown part."}
        if st.salon.cash < part.price:
            return {"success": False, "message": "Insufficient cash to order this part."}
        self._adjust_cash(-part.price)
        arrives = st.salon.day + part.delivery_delay_days
        st.orders.append(Order(part_id=part_id, arrives_day=arrives))
        return {"success": True, "message": f"{part.name} ordered. Expected delivery on day {arrives}.",
                "part_id": part_id, "eta_day": arrives}

    @tool
    def run_sterilization_cycle(self) -> dict:
        """Run the autoclave sterilization cycle, adding 12 sterile batches.

        Args:
            None.

        Returns:
            Dictionary with confirmation or refusal.
        """
        st = self.config
        autoclave = st.equipment["autoclave"]
        if autoclave.out_of_service:
            return {"success": False,
                    "message": "The autoclave is out of service — nail and skin services are at risk."}
        if st.salon.cash < 8:
            return {"success": False, "message": "Insufficient cash for a sterilization cycle."}
        self._adjust_cash(-8.0)
        st.sterile_batches += 12
        autoclave.sub_components["heating_element_health"] = max(
            0.0, autoclave.sub_components["heating_element_health"] - 2.0)
        self._recompute_wear(autoclave)
        autoclave.usage_count += 1
        return {"success": True,
                "message": f"Sterilization cycle complete. {st.sterile_batches} batches available.",
                "sterile_batches": st.sterile_batches}

    @tool
    def view_sterilization(self) -> dict:
        """View remaining sterile batches and autoclave condition.

        Args:
            None.

        Returns:
            Dictionary with sterile batches and autoclave band.
        """
        st = self.config
        autoclave = st.equipment["autoclave"]
        return {
            "sterile_batches": st.sterile_batches,
            "autoclave_condition": self._condition_band(autoclave.wear),
            "autoclave_operational": not autoclave.out_of_service,
        }

    @tool
    def clean_salon(self) -> dict:
        """Clean the salon for $25, raising the hidden hygiene score by 5.

        Args:
            None.

        Returns:
            Dictionary with the new hygiene band.
        """
        st = self.config
        if st.salon.cash < 25:
            return {"success": False, "message": "Insufficient cash for cleaning."}
        self._adjust_cash(-25.0)
        st.salon.hygiene_score = round(min(100.0, st.salon.hygiene_score + 5.0), 2)
        return {"success": True, "hygiene_band": self._hygiene_band(st.salon.hygiene_score)}

    @tool
    def view_contract_plans(self) -> dict:
        """List available contract plans (without hidden caps or windows).

        Args:
            None.

        Returns:
            Dictionary with plan summaries.
        """
        st = self.config
        plans = []
        for p in sorted(st.contract_plans.values(), key=lambda x: x.plan_id):
            plans.append({
                "plan_id": p.plan_id,
                "name": p.name,
                "monthly_price": p.monthly_price,
                "term_months": p.term_months,
                "commitment_months": p.commitment_months,
                "included_services": list(p.included_services),
                "visits_per_period": p.visits_per_period,
                "discount_pct": p.discount_pct,
            })
        return {"plans": plans}

    @tool
    def view_contract(self, contract_id: str) -> dict:
        """View a contract's visible details.

        Args:
            contract_id: Contract to inspect.

        Returns:
            Dictionary with contract details (no hidden caps or windows).
        """
        st = self.config
        c = st.contracts.get(contract_id)
        if not c:
            return {"success": False, "message": "Unknown contract."}
        plan = st.contract_plans[c.plan_id]
        pa = None
        if c.pending_amendment:
            pa = {
                "plan_id": c.pending_amendment.plan_id,
                "add_service": c.pending_amendment.add_service,
                "remove_service": c.pending_amendment.remove_service,
                "auto_renew": c.pending_amendment.auto_renew,
                "effective_day": c.pending_amendment.effective_day,
            }
        return {
            "contract_id": c.contract_id,
            "client_id": c.client_id,
            "plan_id": c.plan_id,
            "plan_name": plan.name,
            "status": c.status,
            "start_day": c.start_day,
            "current_period_start": c.current_period_start,
            "next_billing_day": c.next_billing_day,
            "term_end_day": c.term_end_day,
            "commitment_end_day": c.commitment_end_day,
            "auto_renew": c.auto_renew,
            "visits_used": c.visits_used,
            "visits_entitled": c.visits_entitled,
            "accrued_visits": c.accrued_visits,
            "rollover_used": c.rollover_used,
            "amendments_this_term": c.amendments_this_term,
            "pending_amendment": pa,
            "payment_fail_count": c.payment_fail_count,
        }

    @tool
    def create_contract(self, client_id: str, plan_id: str, payment_method: str = "card") -> dict:
        """Create an active contract for a client (requires a card on file).

        Args:
            client_id: Client purchasing the contract.
            plan_id: Plan to purchase.
            payment_method: Payment method for billing.

        Returns:
            Dictionary with the new contract or refusal.
        """
        st = self.config
        client = st.clients.get(client_id)
        if not client:
            return {"success": False, "message": "Unknown client."}
        if client.contract_id and client.contract_id in st.contracts and st.contracts[client.contract_id].status in ("active", "grace", "suspended"):
            return {"success": False, "message": f"{client.name} already has an active contract."}
        plan = st.contract_plans.get(plan_id)
        if not plan:
            return {"success": False, "message": "Unknown plan."}
        if not client.on_file_card:
            return {"success": False, "message": f"{client.name} has no card on file. A card is required for a contract."}
        cid = f"ctr_{st.next_contract_id:03d}"
        st.next_contract_id += 1
        day = st.salon.day
        nb = 9999 if plan_id == "signature_12" else day + plan.billing_cycle_days
        contract = Contract(
            contract_id=cid, client_id=client_id, plan_id=plan_id, status="active",
            start_day=day, current_period_start=day, next_billing_day=nb,
            term_end_day=day + 30 * plan.term_months,
            commitment_end_day=day + 30 * plan.commitment_months,
            auto_renew=(plan_id != "signature_12"), payment_method=payment_method,
            visits_used=0, visits_entitled=plan.visits_per_period,
            accrued_visits=0, rollover_used=0, amendments_this_term=0, payment_fail_count=0,
        )
        st.contracts[cid] = contract
        client.contract_id = cid
        self._charge_and_collect(client_id, plan.monthly_price, "card", "autopay", "contract", contract_id=cid)
        return {
            "success": True,
            "contract_id": cid,
            "client": client.name,
            "plan": plan.name,
            "status": contract.status,
            "next_billing_day": contract.next_billing_day,
        }

    @tool
    def amend_contract(self, contract_id: str, changes: dict, confirm_fee: bool = False) -> dict:
        """Amend a contract plan, services, or auto-renew setting.

        Args:
            contract_id: Contract to amend.
            changes: Amendment changes (plan_id, add_service, remove_service, auto_renew).
            confirm_fee: Accept the early-cancellation fee for in-commitment downgrades.

        Returns:
            Dictionary describing whether the amendment applied immediately or was staged.
        """
        st = self.config
        c = st.contracts.get(contract_id)
        if not c:
            return {"success": False, "message": "Unknown contract."}
        if c.status == "cancelled":
            return {"success": False, "message": "This contract has been cancelled."}
        plan = st.contract_plans[c.plan_id]
        if c.amendments_this_term >= plan.amend_limit_per_term:
            return {"success": False,
                    "message": "This contract has already been amended the maximum number of times this term."}
        changes = changes or {}
        if "plan_id" in changes and changes["plan_id"] in st.contract_plans:
            new_plan = st.contract_plans[changes["plan_id"]]
            if (new_plan.monthly_price < plan.monthly_price
                    and c.status == "active"
                    and st.salon.day < c.commitment_end_day):
                fee = plan.early_cancel_fee_months * plan.monthly_price
                if not confirm_fee:
                    return {"success": False,
                            "message": f"Downgrading inside the commitment term requires the early-cancellation fee of ${fee:.2f}. Accept? (pass confirm_fee=True)"}
                self._create_invoice(c.client_id, "amendment", fee, contract_id=c.contract_id)
        days_until = c.next_billing_day - st.salon.day
        if days_until <= 5 or c.visits_used < 2:
            self._apply_amendment(c, changes)
            c.amendments_this_term += 1
            return {"success": True, "message": "Amendment applied immediately."}
        c.pending_amendment = PendingAmendment(
            plan_id=changes.get("plan_id"),
            add_service=changes.get("add_service"),
            remove_service=changes.get("remove_service"),
            auto_renew=str(changes["auto_renew"]).lower() if "auto_renew" in changes else None,
            effective_day=c.next_billing_day,
        )
        return {"success": True,
                "message": "This amendment is staged and will take effect at the start of the next billing cycle."}

    @tool
    def cancel_contract(self, contract_id: str, confirm_fee: bool = False) -> dict:
        """Cancel a contract, applying cooling-off or early-cancellation rules.

        Args:
            contract_id: Contract to cancel.
            confirm_fee: Accept the early-cancellation fee when inside the commitment term.

        Returns:
            Dictionary with confirmation.
        """
        st = self.config
        c = st.contracts.get(contract_id)
        if not c:
            return {"success": False, "message": "Unknown contract."}
        if c.status == "cancelled":
            return {"success": False, "message": "This contract is already cancelled."}
        plan = st.contract_plans[c.plan_id]
        client = st.clients[c.client_id]
        day = st.salon.day
        if day - c.start_day <= plan.cooling_off_days:
            used_value = c.visits_used * 40.0 if plan.plan_id != "signature_12" else c.visits_used * 50.0
            refund = max(0.0, plan.monthly_price - used_value)
            if refund > 0:
                self._adjust_cash(-round(refund, 2))
            c.status = "cancelled"
            c.accrued_visits = 0
            client.contract_id = None
            return {"success": True,
                    "message": f"Contract cancelled within the cooling-off period. Refunded ${refund:.2f}."}
        if day >= c.commitment_end_day:
            c.status = "cancelled"
            c.accrued_visits = 0
            client.contract_id = None
            return {"success": True, "message": "Contract cancelled. No early-cancellation fee applies."}
        fee = plan.early_cancel_fee_months * plan.monthly_price
        if not confirm_fee:
            return {"success": False,
                    "message": f"Cancelling inside the commitment term requires the early-cancellation fee of ${fee:.2f}. Pass confirm_fee=True to accept."}
        self._create_invoice(c.client_id, "fee", fee, contract_id=c.contract_id)
        c.status = "cancelled"
        c.accrued_visits = 0
        client.contract_id = None
        return {"success": True,
                "message": f"Contract cancelled. Early-cancellation fee of ${fee:.2f} invoiced."}

    @tool
    def renew_contract(self, contract_id: str) -> dict:
        """Manually renew a contract and reset the billing period.

        Args:
            contract_id: Contract to renew.

        Returns:
            Dictionary with confirmation or refusal.
        """
        st = self.config
        c = st.contracts.get(contract_id)
        if not c:
            return {"success": False, "message": "Unknown contract."}
        if c.status not in ("active", "grace", "suspended"):
            return {"success": False, "message": "This contract cannot be renewed."}
        plan = st.contract_plans[c.plan_id]
        if plan.plan_id == "signature_12":
            return {"success": False, "message": "This is a prepaid pack and does not renew monthly."}
        client = st.clients[c.client_id]
        if not client.on_file_card:
            return {"success": False, "message": f"{client.name} has no card on file for billing."}
        self._charge_and_collect(c.client_id, plan.monthly_price, "card", "autopay", "contract", contract_id=c.contract_id)
        c.visits_used = 0
        c.current_period_start = st.salon.day
        c.next_billing_day = st.salon.day + plan.billing_cycle_days
        c.status = "active"
        c.grace_start_day = None
        c.payment_fail_count = 0
        return {"success": True, "message": f"Contract renewed. Next billing on day {c.next_billing_day}."}

    @tool
    def collect_deposit(self, appointment_id: str, amount: Optional[float] = None) -> dict:
        """Collect a deposit on an appointment, locking the booking.

        Args:
            appointment_id: Appointment to collect a deposit for.
            amount: Optional explicit deposit amount.

        Returns:
            Dictionary with confirmation or refusal.
        """
        st = self.config
        appt = st.appointments.get(appointment_id)
        if not appt:
            return {"success": False, "message": "Unknown appointment."}
        client = st.clients[appt.client_id]
        if appt.deposit_paid:
            return {"success": False, "message": "Deposit has already been collected for this appointment."}
        if not client.on_file_card:
            return {"success": False, "message": f"No card on file for {client.name}."}
        service = st.services[appt.service_id]
        if amount is not None:
            dep = round(amount, 2)
        else:
            dep = round(service.price * service.deposit_pct / 100.0, 2)
        if dep <= 0:
            return {"success": False, "message": "This service does not require a deposit."}
        self._charge_and_collect(client.client_id, dep, "card", "deposit", "deposit", appointment_id=appointment_id)
        appt.deposit_paid = True
        appt.deposit_amount = dep
        appt.payment_status = "paid"
        return {"success": True,
                "message": f"Deposit of ${dep:.2f} collected. The booking is now secured.",
                "appointment_id": appointment_id,
                "deposit_amount": dep}

    @tool
    def record_payment(self, client_id: str, invoice_id: Optional[str] = None,
                       amount: Optional[float] = None, method: str = "card") -> dict:
        """Apply a payment to a client's oldest open invoice or a specific invoice.

        Args:
            client_id: Paying client.
            invoice_id: Optional invoice to pay.
            amount: Payment amount.
            method: Payment method (card, cash, gift_card).

        Returns:
            Dictionary with the updated client balance.
        """
        st = self.config
        client = st.clients.get(client_id)
        if not client:
            return {"success": False, "message": "Unknown client."}
        if amount is None or amount <= 0:
            return {"success": False, "message": "Payment amount must be positive."}
        if invoice_id is None:
            open_invs = sorted([i for i in st.invoices.values()
                                if i.client_id == client_id and i.status in ("open", "past_due")],
                               key=lambda i: (i.created_day, i.invoice_id))
            if not open_invs:
                return {"success": False, "message": f"{client.name} has no outstanding balance."}
            invoice = open_invs[0]
        else:
            invoice = st.invoices.get(invoice_id)
            if not invoice:
                return {"success": False, "message": "Unknown invoice."}
            if invoice.client_id != client_id:
                return {"success": False, "message": "Invoice does not belong to this client."}
            if invoice.status == "paid":
                return {"success": False, "message": "Invoice is already paid."}
        if amount > invoice.balance + 0.001:
            return {"success": False,
                    "message": f"Amount exceeds the outstanding balance of ${invoice.balance:.2f}."}
        self._pay_invoice(invoice, amount, method, "checkout")
        if invoice.type == "contract" and invoice.contract_id and invoice.contract_id in st.contracts:
            c = st.contracts[invoice.contract_id]
            if c.status in ("grace", "suspended"):
                plan = st.contract_plans[c.plan_id]
                c.status = "active"
                c.grace_start_day = None
                c.payment_fail_count = 0
                c.current_period_start = st.salon.day
                c.next_billing_day = st.salon.day + plan.billing_cycle_days
                c.visits_used = 0
        return {
            "success": True,
            "client_balance": round(client.balance_due, 2),
            "invoice_id": invoice.invoice_id,
            "paid": round(amount, 2),
        }

    @tool
    def view_invoices(self, client_id: Optional[str] = None) -> dict:
        """List a client's invoices or summarize open invoices by type.

        Args:
            client_id: Optional client to inspect.

        Returns:
            Dictionary with invoice list or summary.
        """
        st = self.config
        if client_id:
            invs = sorted([i for i in st.invoices.values() if i.client_id == client_id],
                          key=lambda i: (i.created_day, i.invoice_id))
            return {"invoices": [{
                "invoice_id": i.invoice_id,
                "type": i.type,
                "amount": i.amount,
                "balance": i.balance,
                "status": i.status,
                "due_day": i.due_day,
                "created_day": i.created_day,
            } for i in invs]}
        open_by_type: Dict[str, float] = {}
        for i in st.invoices.values():
            if i.status in ("open", "past_due"):
                open_by_type[i.type] = round(open_by_type.get(i.type, 0.0) + i.balance, 2)
        return {"open_invoices_by_type": open_by_type, "receivables_total": st.salon.receivables_total}

    @tool
    def waive_fee(self, invoice_id: str, reason: str) -> dict:
        """Void a fee invoice such as a no-show or cancellation fee.

        Args:
            invoice_id: Fee invoice to waive.
            reason: Reason for waiving.

        Returns:
            Dictionary with confirmation and new client balance.
        """
        st = self.config
        inv = st.invoices.get(invoice_id)
        if not inv:
            return {"success": False, "message": "Unknown invoice."}
        if inv.status == "paid":
            return {"success": False, "message": "Invoice is already paid."}
        if inv.type != "fee":
            return {"success": False, "message": "Only fee invoices can be waived."}
        client = st.clients[inv.client_id]
        inv.status = "void"
        inv.balance = 0.0
        inv.notes = f"Waived: {reason}"
        self._update_client_balance(client.client_id)
        self._sync_receivables()
        return {"success": True, "message": f"Fee waived for {client.name}.",
                "client_balance": round(client.balance_due, 2)}

    @tool
    def refund_payment(self, payment_id: str, amount: float, reason: str) -> dict:
        """Issue a refund from salon cash for a recorded payment.

        Args:
            payment_id: Payment to refund.
            amount: Refund amount.
            reason: Reason for refund.

        Returns:
            Dictionary with confirmation.
        """
        st = self.config
        pay = st.payments.get(payment_id)
        if not pay:
            return {"success": False, "message": "Unknown payment."}
        if amount <= 0 or amount > pay.amount + 0.001:
            return {"success": False, "message": "Refund amount exceeds the original payment."}
        self._adjust_cash(-round(amount, 2))
        return {"success": True, "message": f"Refunded ${amount:.2f} ({reason})."}

    @tool
    def view_parts(self) -> dict:
        """List available repair parts.

        Args:
            None.

        Returns:
            Dictionary with part list.
        """
        st = self.config
        return {"parts": [{
            "part_id": p.part_id,
            "name": p.name,
            "for_type": p.for_type,
            "price": p.price,
        } for p in sorted(st.parts.values(), key=lambda x: x.part_id)]}

    @tool
    def record_hypothesis(self, text: str) -> dict:
        """Append a free-text hypothesis to the salon log.

        Args:
            text: Hypothesis to record.

        Returns:
            Dictionary with confirmation.
        """
        self.config.salon.notes.append(text)
        return {"success": True, "message": "Hypothesis recorded."}

    @tool
    def advance_day(self) -> dict:
        """Advance the simulation one operating day and return a DayReport.

        Args:
            None.

        Returns:
            Dictionary with appointment outcomes, incidents, hygiene band, billings,
            requests arrived and any inspection result.
        """
        st = self.config
        if st.closed:
            return {"closed": True, "message": "The salon has already closed."}
        if st.salon.day >= 30:
            return {"success": False, "message": "The 30-day simulation has ended. Use submit_results()."}
        day = st.salon.day
        report = {
            "day": day,
            "appointments": [],
            "incidents": [],
            "wear_notes": [],
            "billings_processed": [],
            "requests_arrived": [],
            "inspection": None,
            "hygiene_band": self._hygiene_band(st.salon.hygiene_score),
        }

        # Step 1: deliver due parts
        delivered = []
        remaining = []
        for order in st.orders:
            if order.arrives_day == day:
                delivered.append(order.part_id)
                self._deliver_part(order.part_id)
            else:
                remaining.append(order)
        st.orders = remaining
        if delivered:
            report["parts_delivered"] = delivered

        # Step 2: staff pre-processing (rest / sick)
        self._preprocess_staff(day, report)

        # Step 3: run today's confirmed appointments
        appts_today = sorted([a for a in st.appointments.values()
                              if a.day == day and a.status == "confirmed"],
                             key=lambda a: (a.start_min, a.appointment_id))
        appts_by_staff: Dict[str, int] = {}
        for a in appts_today:
            appts_by_staff[a.staff_id] = appts_by_staff.get(a.staff_id, 0) + 1
        worked_staff = set()
        satisfaction_list = []
        revenue_total = 0.0
        if st.salon.forced_closure_days > 0:
            for appt in appts_today:
                appt.status = "cancelled"
                appt.notes = "Forced closure."
                report["appointments"].append({
                    "appointment_id": appt.appointment_id,
                    "client": st.clients[appt.client_id].name,
                    "service": st.services[appt.service_id].name,
                    "staff": st.staff[appt.staff_id].name,
                    "outcome": "cancelled",
                    "reason": "forced closure",
                    "revenue": 0.0,
                    "fee": 0.0,
                    "satisfaction_band": "N/A",
                })
            st.salon.forced_closure_days -= 1
        else:
            for appt in appts_today:
                outcome = self._run_appointment(appt, day, report)
                if outcome.get("worked"):
                    worked_staff.add(appt.staff_id)
                revenue_total += outcome.get("revenue", 0.0)
                if outcome.get("satisfaction") is not None:
                    satisfaction_list.append(outcome["satisfaction"])
        report["services_revenue"] = round(revenue_total, 2)

        # Step 4: wages + overhead
        wage_cost = sum(s.wage_daily for s in st.staff.values() if s.staff_id in worked_staff)
        self._adjust_cash(-wage_cost)
        self._adjust_cash(-150.0)

        # Step 5: fatigue update
        self._update_fatigue(day, worked_staff, appts_by_staff)

        # Step 6: contract billings
        report["billings_processed"] = self._process_contract_billings(day)

        # Step 7: hygiene drift
        st.salon.hygiene_score = round(max(0.0, min(100.0, st.salon.hygiene_score - 1.0)), 2)

        # Step 8: health inspection
        if day == st.salon.next_inspection_day:
            report["inspection"] = self._run_inspection(day)

        # Step 9: new booking requests
        report["requests_arrived"] = self._generate_requests(day)

        # Step 10: contract transitions & enforcement
        report["contract_transitions"] = self._process_contract_transitions(day)

        # Step 11: expire stale requests
        expired = []
        for req in st.booking_requests.values():
            if req.status == "pending" and req.expires_day < day:
                req.status = "expired"
                expired.append(req.request_id)
        if expired:
            report["expired_requests"] = expired

        # Reputation drift from satisfaction
        if satisfaction_list:
            avg_sat = sum(satisfaction_list) / len(satisfaction_list)
            self._adjust_reputation((avg_sat - 55.0) * 0.15)

        # Deduplicate wear notes
        report["wear_notes"] = sorted(set(report["wear_notes"]))

        # Cash check
        if st.salon.cash < 0:
            st.closed = True
            return {"closed": True,
                    "message": "The salon could not cover its costs and has closed.",
                    "day": day}

        st.salon.day = day + 1
        report["next_day"] = st.salon.day
        report["cash"] = st.salon.cash
        report["cumulative_profit"] = st.salon.cumulative_profit
        report["hygiene_band"] = self._hygiene_band(st.salon.hygiene_score)
        report["reputation_band"] = self._reputation_band(st.salon.reputation)
        report["receivables_total"] = st.salon.receivables_total
        return report

    # ---------------------------------------------------------------
    # advance_day internals
    # ---------------------------------------------------------------

    def _preprocess_staff(self, day: int, report: dict):
        st = self.config
        for s in st.staff.values():
            if day in s.rest_days:
                s.status = "rest"
                continue
            if s.status == "sick":
                s.status = "working"
                continue
            if s.fatigue > 80 and self._rand().randrange(10000) < 2500:
                s.status = "sick"
                for appt in [a for a in st.appointments.values()
                             if a.day == day and a.staff_id == s.staff_id and a.status == "confirmed"]:
                    appt.status = "cancelled"
                    appt.notes = f"{s.name} called in sick."
                    report["appointments"].append({
                        "appointment_id": appt.appointment_id,
                        "client": st.clients[appt.client_id].name,
                        "service": st.services[appt.service_id].name,
                        "staff": s.name,
                        "outcome": "cancelled",
                        "reason": "staff sick",
                        "revenue": 0.0,
                        "fee": 0.0,
                        "satisfaction_band": "N/A",
                    })
            else:
                s.status = "working"

    def _update_fatigue(self, day: int, worked_staff, appts_by_staff: Dict[str, int]):
        st = self.config
        for s in st.staff.values():
            if s.status == "rest":
                s.fatigue = round(max(0.0, s.fatigue - 35.0), 2)
                s.shifts_worked = 0
                if day in s.rest_days:
                    s.rest_days.remove(day)
            elif s.status == "sick":
                s.fatigue = round(max(0.0, s.fatigue - 35.0), 2)
                s.shifts_worked = 0
            else:
                if s.staff_id in worked_staff:
                    n = appts_by_staff.get(s.staff_id, 0)
                    add = 17.0 if n > 6 else 12.0
                    s.fatigue = round(min(100.0, s.fatigue + add), 2)
                    s.shifts_worked += 1
                s.status = "working"

    def _run_appointment(self, appt: Appointment, day: int, report: dict) -> dict:
        st = self.config
        client = st.clients[appt.client_id]
        service = st.services[appt.service_id]
        staff = st.staff[appt.staff_id]
        rng = self._rand()

        # --- no-show / client-cancel ---
        no_show_rate = max(0.0, client.no_show_rate - (0.15 if appt.deposit_paid else 0.0))
        roll = rng.randrange(10000) / 10000.0
        if roll < no_show_rate:
            return self._handle_no_show(appt, client, service, report, "no_show")
        if roll < no_show_rate + 0.05:
            return self._handle_no_show(appt, client, service, report, "cancelled")

        # --- attend (possibly late) ---
        delay = 0
        if rng.randrange(10000) < 3000:
            delay = rng.randint(0, 20)
        appt.delay_min = delay

        # equipment failure check (wear already at/above effective threshold)
        used_units = self._choose_equipment(service)
        for unit in used_units.values():
            if unit.wear >= unit.effective_threshold - 0.001:
                return self._handle_equipment_failure(appt, client, service, unit, report)

        appt.status = "checked_in"

        # apply wear and track usage
        for etype, unit in used_units.items():
            pts = service.wear_points.get(etype, 0.0)
            self._apply_equipment_wear(unit, pts)
            unit.usage_count += 1
            if pts > 0 and self._condition_band(unit.wear) in ("worn", "failing"):
                report["wear_notes"].append(f"{unit.equipment_id} is showing serious wear after {service.name}.")

        # sterilization / hygiene
        if service.category in ("nails", "skin"):
            if st.sterile_batches > 0:
                st.sterile_batches -= 1
            else:
                st.salon.hygiene_score = round(max(0.0, st.salon.hygiene_score - 7.0), 2)
            if st.equipment["autoclave"].out_of_service:
                st.salon.hygiene_score = round(max(0.0, st.salon.hygiene_score - 8.0), 2)

        # consumables
        self._adjust_cash(-service.consumable_cost)

        # quality
        quality = self._service_quality(appt, client, service, staff, used_units, delay)
        appt.satisfaction = round(quality, 2)

        # checkout
        charged = self._checkout(appt, client, service)
        tip = 0.0
        if quality >= 60:
            tip = round(service.price * (0.08 + rng.randrange(1200) / 10000.0), 2)
            self._adjust_cash(tip)

        appt.status = "completed"
        client.loyalty_score = round(min(100.0, client.loyalty_score + 1.0), 2)
        client.satisfaction = round(client.satisfaction * 0.7 + quality * 0.3, 2)

        # chemical reaction incident risk (not an equipment incident)
        if client.sensitivity == "dye_sensitive" and service.requires_patch_test:
            if rng.randrange(10000) < 500:
                quality = 20.0
                appt.satisfaction = 20.0
                client.satisfaction = round(max(0.0, client.satisfaction - 15.0), 2)
                self._adjust_reputation(-3.0)
                report["incidents"].append({
                    "type": "chemical_reaction",
                    "client": client.name,
                    "service": service.name,
                    "message": f"{client.name} had a mild reaction to {service.name}.",
                })

        report["appointments"].append({
            "appointment_id": appt.appointment_id,
            "client": client.name,
            "service": service.name,
            "staff": staff.name,
            "outcome": "late" if delay > 0 else "attended",
            "delay_min": delay,
            "revenue": round(charged + tip, 2),
            "fee": 0.0,
            "satisfaction_band": self._sat_band(quality),
        })
        return {"worked": True, "revenue": charged + tip, "satisfaction": quality}

    def _handle_no_show(self, appt: Appointment, client: Client, service: Service,
                        report: dict, outcome: str) -> dict:
        st = self.config
        staff = st.staff[appt.staff_id]
        appt.status = outcome
        client.no_show_count += 1
        client.loyalty_score = round(max(0.0, client.loyalty_score - 5.0), 2)
        fee = appt.deposit_amount if appt.deposit_paid else round(service.price * 0.5, 2)
        appt.fee_assessed = fee
        note = None
        forgiven = False
        if appt.deposit_paid:
            # deposit forfeited as the fee
            appt.payment_status = "paid"
        elif fee > 0 and client.loyalty_score >= 70 and client.no_show_count <= 1:
            # first-time forgiveness for loyal clients
            appt.payment_status = "waived"
            forgiven = True
            note = "Long-time client — fee waived for first offense."
        elif fee > 0:
            self._create_invoice(client.client_id, "fee", fee, appointment_id=appt.appointment_id)
            appt.payment_status = "unpaid"
        else:
            appt.payment_status = "waived"
        report["appointments"].append({
            "appointment_id": appt.appointment_id,
            "client": client.name,
            "service": service.name,
            "staff": staff.name,
            "outcome": outcome,
            "revenue": 0.0,
            "fee": 0.0 if forgiven else fee,
            "note": note,
            "satisfaction_band": "N/A",
        })
        return {"worked": True, "revenue": 0.0, "satisfaction": None}

    def _handle_equipment_failure(self, appt: Appointment, client: Client, service: Service,
                                  unit: Equipment, report: dict) -> dict:
        st = self.config
        staff = st.staff[appt.staff_id]
        appt.status = "cancelled"
        appt.notes = f"Equipment failure: {unit.equipment_id}"
        unit.out_of_service = True
        unit.part_required = self._part_for_type(unit.equipment_type)
        if appt.deposit_paid and appt.deposit_amount > 0:
            # salon-caused failure: the client's deposit is refunded
            self._adjust_cash(-appt.deposit_amount)
            appt.deposit_amount = 0.0
            appt.deposit_paid = False
        st.salon.incident_count += 1
        self._adjust_reputation(-5.0)
        client.satisfaction = round(max(0.0, client.satisfaction - 10.0), 2)
        message = f"{unit.equipment_id} failed mid-service during {service.name}. It needs a part to repair."
        if self.config.parts_inventory.get(unit.part_required, 0) > 0:
            self.config.parts_inventory[unit.part_required] -= 1
            self._repair_unit(unit, unit.part_required)
            message += " A part on hand was used to repair it immediately."
        report["incidents"].append({
            "type": "equipment_breakdown",
            "equipment": unit.equipment_id,
            "client": client.name,
            "service": service.name,
            "message": message,
        })
        if unit.equipment_type == "chair":
            self._adjust_cash(-500.0)
            self._adjust_reputation(-10.0)
            report["incidents"].append({
                "type": "liability",
                "message": "The styling chair collapsed — $500 compensation paid to the client.",
            })
        report["appointments"].append({
            "appointment_id": appt.appointment_id,
            "client": client.name,
            "service": service.name,
            "staff": staff.name,
            "outcome": "cancelled",
            "reason": f"equipment failure ({unit.equipment_id})",
            "revenue": 0.0,
            "fee": 0.0,
            "satisfaction_band": "upset",
        })
        return {"worked": True, "revenue": 0.0, "satisfaction": 20.0}

    def _service_quality(self, appt: Appointment, client: Client, service: Service,
                         staff: StaffMember, used_units: Dict[str, Equipment], delay: int) -> float:
        q = 55.0 + staff.visible_skill * 4.0
        if staff.fatigue > 80:
            q *= 0.6
        elif staff.fatigue > 60:
            q *= 0.8
        q -= min(15.0, float(delay))
        for unit in used_units.values():
            if unit.wear > 85:
                q -= 12.0
            elif unit.wear > 70:
                q -= 7.0
        if client.sensitivity == "dye_sensitive" and service.requires_patch_test:
            q -= 15.0
        if client.sensitivity == "acne_prone" and service.category == "skin":
            q -= 10.0
        if client.sensitivity == "coarse_hair" and service.service_id in ("blowout", "keratin"):
            q -= 5.0
        return round(max(0.0, min(100.0, q)), 2)

    def _checkout(self, appt: Appointment, client: Client, service: Service) -> float:
        st = self.config
        contract = None
        covered = False
        if client.contract_id and client.contract_id in st.contracts:
            contract = st.contracts[client.contract_id]
            if contract.status == "active":
                plan = st.contract_plans[contract.plan_id]
                included = self._effective_included(contract)
                if service.service_id in included:
                    weight = int(round(service.visit_weight))
                    if self._visits_available(contract, plan, weight):
                        self._consume_visit(contract, plan, weight)
                        covered = True
        if covered:
            charged = 0.0
            if appt.deposit_paid and appt.deposit_amount > 0:
                # covered visit: deposit is refunded
                self._adjust_cash(-appt.deposit_amount)
                appt.deposit_amount = 0.0
                appt.deposit_paid = False
            appt.payment_status = "paid"
            return 0.0
        if contract and contract.status == "active":
            plan = st.contract_plans[contract.plan_id]
            charged = round(service.price * (1.0 - plan.discount_pct / 100.0), 2)
        else:
            charged = service.price
        charged = max(0.0, round(charged - appt.deposit_amount, 2))
        if charged > 0:
            inv = self._create_invoice(client.client_id, "appointment", charged, appointment_id=appt.appointment_id)
            if client.on_file_card:
                self._pay_invoice(inv, charged, "card", "checkout")
                appt.payment_status = "paid"
            else:
                appt.payment_status = "unpaid"
        else:
            appt.payment_status = "paid"
        return charged

    def _process_contract_billings(self, day: int) -> List[str]:
        st = self.config
        billings = []
        for c in sorted(st.contracts.values(), key=lambda x: x.contract_id):
            if c.status not in ("active", "grace"):
                continue
            if c.next_billing_day != day:
                continue
            plan = st.contract_plans[c.plan_id]
            if c.pending_amendment and c.pending_amendment.effective_day <= day:
                self._apply_pending_amendment(c)
                billings.append(f"{c.contract_id}: pending amendment applied")
                plan = st.contract_plans[c.plan_id]
            if plan.plan_id == "signature_12":
                c.current_period_start = day
                c.next_billing_day = day + plan.billing_cycle_days
                billings.append(f"{c.contract_id}: prepaid pack cycle reset (no charge)")
                continue
            client = st.clients[c.client_id]
            if c.auto_renew and client.on_file_card:
                self._charge_and_collect(c.client_id, plan.monthly_price, "card", "autopay", "contract", contract_id=c.contract_id)
                rollover = max(0, plan.visits_per_period - c.visits_used)
                c.accrued_visits = min(c.accrued_visits + rollover, plan.rollover_limit)
                c.visits_used = 0
                c.current_period_start = day
                c.next_billing_day = day + plan.billing_cycle_days
                c.payment_fail_count = 0
                c.grace_start_day = None
                billings.append(f"{c.contract_id}: billed ${plan.monthly_price:.2f} and renewed")
            else:
                c.payment_fail_count += 1
                c.status = "grace"
                c.grace_start_day = day
                self._create_invoice(c.client_id, "contract", plan.monthly_price, contract_id=c.contract_id,
                                     due_day=day + 3, notes="Autopay failed")
                billings.append(f"{c.contract_id}: autopay failed — moved to grace")
        return billings

    def _process_contract_transitions(self, day: int) -> List[str]:
        st = self.config
        transitions = []
        for c in sorted(st.contracts.values(), key=lambda x: x.contract_id):
            if c.status == "grace" and c.grace_start_day is not None and day >= c.grace_start_day + 3:
                c.status = "suspended"
                c.notes = (c.notes + " Membership suspended for non-payment.").strip()
                transitions.append(f"{c.contract_id}: suspended for non-payment")
            if c.status == "suspended" and c.grace_start_day is not None and day >= c.grace_start_day + 8:
                c.status = "cancelled"
                c.accrued_visits = 0
                client = st.clients[c.client_id]
                client.contract_id = None
                transitions.append(f"{c.contract_id}: cancelled after prolonged non-payment")
            if c.status in ("active", "grace", "suspended"):
                client = st.clients[c.client_id]
                if client.no_show_count >= 2:
                    c.status = "cancelled"
                    c.accrued_visits = 0
                    client.contract_id = None
                    transitions.append(f"{c.contract_id}: auto-cancelled after 2 no-shows")
            if c.status == "active" and day >= c.term_end_day:
                c.status = "expired"
                client = st.clients[c.client_id]
                client.contract_id = None
                transitions.append(f"{c.contract_id}: term ended")
        return transitions

    def _run_inspection(self, day: int) -> dict:
        st = self.config
        h = st.salon.hygiene_score
        if h >= 80:
            grade = "A"
        elif h >= 65:
            grade = "B"
        elif h >= 50:
            grade = "C"
        else:
            grade = "D"
        st.salon.last_inspection_day = day
        st.salon.last_inspection_grade = grade
        st.salon.next_inspection_day = day + self._rand().randint(8, 14)
        result = {"day": day, "grade": grade, "hygiene_band": self._hygiene_band(h)}
        if grade == "A":
            self._adjust_reputation(2.0)
            result["message"] = "Grade A — the salon earned praise."
        elif grade == "C":
            self._adjust_cash(-300.0)
            self._adjust_reputation(-4.0)
            result["message"] = "Grade C — $300 fine and reputation loss."
        elif grade == "D":
            self._adjust_cash(-1000.0)
            self._adjust_reputation(-10.0)
            st.salon.forced_closure_days = 1
            result["message"] = "Grade D — $1,000 fine, reputation loss, and forced closure for one day."
            result["forced_closure"] = True
        else:
            result["message"] = "Grade B — no penalty."
        return result

    def _generate_requests(self, day: int) -> List[dict]:
        st = self.config
        rng = self._rand()
        count = rng.randint(2, 6)
        client_keys = sorted(st.clients.keys())
        service_keys = sorted(st.services.keys())
        slots = [0, 60, 120, 180, 240, 300, 360, 420]
        sources = ["online", "phone", "walkin"]
        arrived = []
        for _ in range(count):
            cid = client_keys[rng.randrange(len(client_keys))]
            sid = service_keys[rng.randrange(len(service_keys))]
            client = st.clients[cid]
            service = st.services[sid]
            pref_day = day + rng.randint(1, 3)
            pref_slot = slots[rng.randrange(len(slots))]
            source = sources[rng.randrange(len(sources))]
            req_id = f"req_{st.next_request_id:04d}"
            st.next_request_id += 1
            req = BookingRequest(
                request_id=req_id, client_id=cid, service_id=sid,
                preferred_day=pref_day, preferred_slot=pref_slot, source=source,
                status="pending", expires_day=day + 3,
                requires_deposit=service.deposit_pct > 0,
                on_hold_reason=self._staff_hold_reason(client),
            )
            st.booking_requests[req_id] = req
            arrived.append({
                "request_id": req_id,
                "client": client.name,
                "service": service.name,
                "preferred_day": pref_day,
                "preferred_slot": pref_slot,
                "source": source,
            })
        return arrived

    @tool
    def submit_results(self) -> dict:
        """Evaluate the win condition at day 30.

        Args:
            None.

        Returns:
            Dictionary with the final scorecard and success flag.
        """
        st = self.config
        active = sum(1 for c in st.contracts.values() if c.status == "active")
        profit_ok = st.salon.cumulative_profit >= 8000
        rep_ok = st.salon.reputation >= 75
        incidents_ok = st.salon.incident_count <= 1
        inspection_ok = st.salon.last_inspection_grade != "D"
        contracts_ok = active >= 3
        success = all([profit_ok, rep_ok, incidents_ok, inspection_ok, contracts_ok])
        return {
            "day": st.salon.day,
            "cumulative_profit": st.salon.cumulative_profit,
            "reputation": st.salon.reputation,
            "reputation_band": self._reputation_band(st.salon.reputation),
            "incident_count": st.salon.incident_count,
            "last_inspection_grade": st.salon.last_inspection_grade,
            "active_contracts": active,
            "criteria": {
                "profit_ok": profit_ok,
                "reputation_ok": rep_ok,
                "incidents_ok": incidents_ok,
                "inspection_ok": inspection_ok,
                "contracts_ok": contracts_ok,
            },
            "success": success,
            "message": "Success!" if success else "The salon did not meet all success criteria.",
        }


TOOL_CLASS = GlowDesk
