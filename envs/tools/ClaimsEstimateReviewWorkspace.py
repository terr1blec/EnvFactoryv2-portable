"""Claims Estimate Review & Coaching Workspace (XactAnalysis-style).

A property-claims estimate review workspace reproducing Verisk's XactAnalysis
Estimate Review Queue: junior adjusters return draft Xactimate-style estimates
and loss notes for desk review; XactXpert-style audit rules flag scoping and
coverage issues; a senior reviewer accepts the review, approves or rejects
items, leaves coaching annotations, and completes the review.

The environment is driven as a seeded actor: the caller is `current_user_id`
in the state config, and role-sensitive tools validate that actor against the
assignment or claim before mutating.
"""

from datetime import datetime, timedelta, timezone
from typing import Dict, List, Optional, Union
import random

from pydantic import BaseModel, Field

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Reference data (X12 codes, trade codes, price list, climate rules)
# ---------------------------------------------------------------------------
CAUSE_OF_LOSS = {
    "WND": "Windstorm",
    "HAL": "Hail",
    "FIR": "Fire",
    "LGT": "Lightning",
    "WTR": "Water/Steam",
    "FRZ": "Freezing",
    "THF": "Theft",
    "VMM": "Vandalism/Malicious Mischief",
    "EQK": "Earthquake",
    "FLD": "Flood",
    "SMK": "Smoke",
    "EXP": "Explosion",
}

LOSS_TYPES = {"property", "contents", "liability", "loss_of_use"}

COVERAGE_CODES = {
    "Dwell": "Dwelling (Coverage A)",
    "OS": "Other Structures (Coverage B)",
    "PP": "Personal Property (Coverage C - HO 1,2,3,5)",
    "LOU": "Loss of Use (Coverage D)",
    "PL": "Personal Liability (Coverage E)",
    "MEDPM": "Medical Payments (Coverage F)",
    "SEWER": "Water Backup of Sewers & Drains (HO208)",
    "BOLAWB": "Building Ordinance or Law Coverage (HO277)",
    "WINDX": "Windstorm Exclusion (HO194)",
    "THEFT": "Theft Extension (HO46)",
    "ERQK": "Earthquake (HO54, 55)",
    "SINKS": "Sinkhole Collapse (HO99)",
    "FVREP": "Full Value Replacement Cost",
    "PPREP": "Personal Property Replacement Cost (HO290, 299)",
}

TRADE_CODES = {
    "RFAR", "SDV", "SFG", "GUTTER", "DRY", "FCP", "FCW", "PNT", "PLB",
    "ELE", "WTR", "CLN", "DER", "DET", "FEE", "TEX", "WDN", "HVC",
}

UNITS = {"SF", "LF", "SQ", "EA", "HR", "MO", "Load"}

SETTLEMENT_BASIS = {
    "RCV": "Replacement Cost Value",
    "ACV": "Actual Cash Value",
    "GUA": "Guaranteed Replacement Cost",
}

DOC_KINDS = {"photo", "report", "sketch", "invoice"}
TARGET_TYPES = {"line_item", "document", "estimate", "loss_note"}
ANNOTATION_CATEGORIES = {"coverage_gap", "scoping_gap", "pricing", "documentation", "coaching_tip"}
SEVERITIES = {"info", "warning", "blocker"}
ANNOTATION_STATUSES = {"open", "addressed", "resolved"}

AUDIT_RULES = {
    "missing_op", "missing_starter", "missing_ridge_cap", "missing_drip_edge",
    "missing_ice_water_shield", "wrong_shingle_class", "no_waste_factor",
    "sublimit_exceeded", "contents_under_dwelling", "ordinance_law_not_covered",
    "peril_exclusion", "price_deviation", "deductible_not_applied",
}

REFERENCE_PRICES = {
    "RFG 240": 412.00,
    "RFG 3TAB": 380.00,
    "RFG STARTER": 2.85,
    "RFG RIDGC": 6.40,
    "RFG DRIP": 1.55,
    "RFG IWS": 8.50,
    "RFG FELT": 1.20,
    "RFG SYN": 2.10,
    "RFG STEEP": 25.00,
    "RFG HIGH": 30.00,
    "RFG DECK": 6.50,
    "DRY 1/2": 2.10,
    "PNT 2COAT": 1.85,
    "FCP CRPT": 2.60,
    "FCP PAD": 0.85,
    "WTR EXTR": 1.20,
    "WTR DRY": 45.00,
    "DER HAUL": 120.00,
}

DEPRECIATION_SCHEDULE = {
    "RFG 240": 0.20,
    "RFG 3TAB": 0.20,
}

COLD_CLIMATE_STATES = [
    "AK", "CO", "CT", "IA", "ID", "IL", "IN", "MA", "ME", "MI", "MN", "MT",
    "ND", "NH", "NJ", "NY", "OH", "PA", "RI", "SD", "UT", "VT", "WI", "WV",
    "WY",
]


# ---------------------------------------------------------------------------
# Database schema
# ---------------------------------------------------------------------------
class User(BaseModel):
    """A human participant with application rights."""

    id: str = Field(..., description="Unique user identifier")
    xactnet_address: str = Field(..., description="Network address used for assignment routing and notifications")
    name: str = Field(..., description="Display name")
    email: str = Field(..., description="Email address")
    role: str = Field(..., description="Application right: junior_adjuster, reviewer, review_admin, or claim_rep")


class Address(BaseModel):
    """A physical mailing address."""

    address_line1: str = Field(default="", description="Street address line 1")
    city: str = Field(default="", description="City")
    state: str = Field(default="", description="State code")
    postal_code: str = Field(default="", description="Postal code")


class InsuredContact(BaseModel):
    """The named insured contact on a claim."""

    display_name: str = Field(default="", description="Insured display name")
    primary_address: Address = Field(default_factory=Address, description="Primary mailing address")


class Claim(BaseModel):
    """A reported property loss and the top-level record of the workspace."""

    id: str = Field(..., description="ClaimCenter-style public ID")
    claim_number: str = Field(..., description="Displayed claim number; 9999 or Test prefix marks test assignments")
    policy_number: str = Field(..., description="Policy number on the claim")
    loss_date: str = Field(..., description="ISO 8601 date-time of loss")
    loss_cause: str = Field(..., description="X12 cause of loss code")
    loss_type: str = Field(..., description="Loss type: property, contents, liability, or loss_of_use")
    status: str = Field(default="open", description="File status: open, closed, or reopened")
    insured: InsuredContact = Field(default_factory=InsuredContact, description="Insured contact")
    desk_adjuster_id: Optional[str] = Field(default=None, description="Desk Adjuster user ID used by queue rules")
    cat_code: Optional[str] = Field(default=None, description="Catastrophe code used by queue rules")
    deductible: float = Field(default=0, ge=0, description="Claim deductible in dollars")


class Policy(BaseModel):
    """Seeded insurance policy that backs a claim's coverages."""

    id: str = Field(..., description="Policy object ID")
    policy_number: str = Field(..., description="Policy number")
    state: str = Field(default="", description="Risk state")
    postal_code: str = Field(default="", description="Risk postal code")
    policy_type: str = Field(default="HO3", description="Policy type")
    roof_class: Optional[str] = Field(default=None, description="Observed roof shingle class: laminated or 3-tab")
    coverage_ids: List[str] = Field(default=[], description="Coverage object IDs attached to the policy")


class Coverage(BaseModel):
    """Policy coverage terms used for coverage-gap checks."""

    id: str = Field(..., description="Coverage object ID")
    coverage_type: str = Field(..., description="X12 coverage code")
    name: str = Field(..., description="Human-readable coverage name")
    limit: float = Field(default=0, ge=0, description="Coverage limit in dollars")
    sublimit: Optional[Union[float, Dict[str, float]]] = Field(
        default=None, description="Single money sublimit or category-to-amount map"
    )
    settlement_basis: str = Field(default="RCV", description="RCV, ACV, or GUA")
    deductible: float = Field(default=0, ge=0, description="Deductible attached to this coverage")


class Assignment(BaseModel):
    """A unit of work sent to a junior adjuster and tracked through review."""

    id: str = Field(..., description="XactAnalysis assignment ID")
    claim_id: str = Field(..., description="Claim the assignment belongs to")
    estimate_id: Optional[str] = Field(default=None, description="Current estimate ID")
    assignee_id: str = Field(..., description="Junior adjuster user ID")
    peril: str = Field(..., description="X12 cause of loss carried for queue routing")
    coverage_type: str = Field(..., description="X12 coverage code carried for queue routing")
    sent_date: str = Field(..., description="ISO 8601 date-time the assignment was sent")
    received_date: str = Field(..., description="ISO 8601 date-time the assignment was received")
    status: str = Field(default="assignment_received", description="Lifecycle status")
    workflow_status: Optional[str] = Field(default=None, description="Workflow status: covered_loss, partial_denial, denied, attention_needed")
    review_status: str = Field(default="not_in_review", description="Review-queue status")
    is_test: bool = Field(default=False, description="True for test assignments excluded from analytics")
    reviewer_id: Optional[str] = Field(default=None, description="Assigned reviewer user ID")
    reviewer_assigned_at: Optional[str] = Field(default=None, description="ISO 8601 timestamp of reviewer assignment")


class OpPercent(BaseModel):
    """Overhead and profit percentages."""

    overhead: float = Field(default=10, ge=0, description="Overhead percent")
    profit: float = Field(default=10, ge=0, description="Profit percent")


class ClaimInfo(BaseModel):
    """Estimate-level claim settings."""

    deductible: float = Field(default=0, ge=0, description="Deductible used in the final value")
    coverage_type: str = Field(default="Dwell", description="X12 exposure coverage code")
    op_percent: OpPercent = Field(default_factory=OpPercent, description="Overhead and profit percents")
    tax_rate: float = Field(default=0.0, ge=0, description="Tax rate applied to the estimate")


class Totals(BaseModel):
    """Computed estimate totals."""

    subtotal: float = Field(default=0, ge=0, description="Sum of line item totals")
    op: float = Field(default=0, ge=0, description="Overhead and profit amount")
    tax: float = Field(default=0, ge=0, description="Tax amount")
    rcv: float = Field(default=0, ge=0, description="Replacement cost value = subtotal + op + tax")
    depreciation: float = Field(default=0, ge=0, description="Total depreciation")
    acv: float = Field(default=0, ge=0, description="Actual cash value = rcv - depreciation")
    final_value: float = Field(default=0, description="Final value = acv - deductible")


class Estimate(BaseModel):
    """A draft or corrected Xactimate-style estimate."""

    id: str = Field(..., description="Estimate ID")
    assignment_id: str = Field(..., description="Assignment that owns the estimate")
    estimate_number: str = Field(..., description="Unique estimate number")
    version: int = Field(default=1, ge=1, description="Version; increments on each corrected upload")
    price_list: str = Field(..., description="Price list name")
    claim_info: ClaimInfo = Field(default_factory=ClaimInfo, description="Estimate-level claim settings")
    totals: Totals = Field(default_factory=Totals, description="Computed totals")
    trades: List[str] = Field(default=[], description="Distinct X12 trade codes")
    line_item_ids: List[str] = Field(default=[], description="Line item IDs in display order")
    returned_at: Optional[str] = Field(default=None, description="ISO 8601 timestamp of the return upload")
    corrected_at: Optional[str] = Field(default=None, description="ISO 8601 timestamp of the latest corrected upload")


class LineItem(BaseModel):
    """A scoped estimate task and the unit of review decisions."""

    id: str = Field(..., description="Line item ID")
    estimate_id: str = Field(..., description="Owning estimate")
    sequence: int = Field(default=10, ge=0, description="Display order; increments by 10")
    category: str = Field(..., description="X12 trade code")
    selector: str = Field(..., description="Xactimate Cat/Sel code")
    description: str = Field(default="", description="Scope description")
    quantity: float = Field(default=0, ge=0, description="Quantity in the line item unit")
    unit: str = Field(..., description="Unit of measure")
    unit_price: float = Field(default=0, ge=0, description="Unit price in dollars")
    total: float = Field(default=0, ge=0, description="quantity x unit_price")
    tax: float = Field(default=0, ge=0, description="Per-item allocated tax")
    op: float = Field(default=0, ge=0, description="Per-item allocated overhead and profit")
    depreciation: float = Field(default=0, ge=0, description="Per-item depreciation")
    rcv: float = Field(default=0, ge=0, description="Per-item replacement cost value")
    acv: float = Field(default=0, ge=0, description="Per-item actual cash value")
    tag: List[str] = Field(default=[], description="Xactimate item tags")
    coverage: Optional[str] = Field(default=None, description="X12 coverage mapping")
    custom: bool = Field(default=False, description="True for items not in the reference price list")
    decision: str = Field(default="pending", description="Review decision: pending, approved, or rejected")


class LossNote(BaseModel):
    """An adjuster's loss description or observation."""

    id: str = Field(..., description="Note ID")
    assignment_id: str = Field(..., description="Owning assignment")
    author_id: str = Field(..., description="User ID that authored the note")
    created_at: str = Field(..., description="ISO 8601 timestamp")
    body: str = Field(..., description="Note text")
    visibility: str = Field(default="internal", description="internal or shared")


class Document(BaseModel):
    """Desk-audit evidence in the Documents/Photos/Sketches tabs."""

    id: str = Field(..., description="Document ID")
    assignment_id: str = Field(..., description="Owning assignment")
    kind: str = Field(..., description="photo, report, sketch, or invoice")
    name: str = Field(..., description="File or display name")
    uploaded_by: str = Field(..., description="User ID that uploaded the document")
    uploaded_at: str = Field(..., description="ISO 8601 timestamp")
    decision: str = Field(default="pending", description="pending, approved, or rejected")


class Review(BaseModel):
    """Tracks one reviewer's pass over a returned estimate."""

    id: str = Field(..., description="Review ID")
    assignment_id: str = Field(..., description="Owning assignment")
    reviewer_id: Optional[str] = Field(default=None, description="Assigned reviewer user ID")
    status: str = Field(default="not_yet_reviewed", description="Mirrors assignment.review_status")
    accepted_at: Optional[str] = Field(default=None, description="ISO 8601 acceptance timestamp")
    completed_at: Optional[str] = Field(default=None, description="ISO 8601 completion timestamp")
    outcome: Optional[str] = Field(default=None, description="reviewed, reviewed_with_exceptions, or rejected")


class CoachingAnnotation(BaseModel):
    """Reviewer coaching feedback targeted at a review object."""

    id: str = Field(..., description="Annotation ID")
    review_id: str = Field(..., description="Review that owns the annotation")
    author_id: str = Field(..., description="User ID that authored the annotation")
    created_at: str = Field(..., description="ISO 8601 creation timestamp")
    updated_at: str = Field(..., description="ISO 8601 last-update timestamp")
    target_type: str = Field(..., description="line_item, document, estimate, or loss_note")
    target_id: Optional[str] = Field(default=None, description="Target object ID; null when target_type is estimate")
    category: str = Field(..., description="Gap type")
    severity: str = Field(..., description="info, warning, or blocker")
    body: str = Field(..., description="Coaching text")
    status: str = Field(default="open", description="open, addressed, or resolved")
    reply: Optional[str] = Field(default=None, description="Adjuster reply when marking addressed")
    reference: Optional[Dict[str, str]] = Field(default=None, description="Code citation or policy coverage reference")


class AuditAlert(BaseModel):
    """Automated XactXpert-style scoping or coverage finding."""

    id: str = Field(..., description="Alert ID")
    estimate_id: str = Field(..., description="Estimate the alert applies to")
    rule: str = Field(..., description="Rule name")
    severity: str = Field(..., description="warning or error")
    description: str = Field(..., description="Human-readable finding")
    affected_line_item_ids: List[str] = Field(default=[], description="Implicated line item IDs")
    status: str = Field(default="open", description="open, bypassed, or resolved")


class QueueConditions(BaseModel):
    """ANDed conditions for an Estimate Review Queue rule."""

    peril: Optional[str] = Field(default=None, description="X12 cause of loss")
    coverage_type: Optional[str] = Field(default=None, description="X12 coverage code")
    policy_type: Optional[str] = Field(default=None, description="Policy type")
    cat_code: Optional[str] = Field(default=None, description="Catastrophe code")
    desk_adjuster: Optional[str] = Field(default=None, description="Desk adjuster user ID")
    postal_code: Optional[str] = Field(default=None, description="Risk postal code")
    estimate_value_min: Optional[float] = Field(default=None, ge=0, description="Minimum estimate value")
    estimate_value_max: Optional[float] = Field(default=None, ge=0, description="Maximum estimate value")
    op_required: Optional[bool] = Field(default=None, description="Require overhead and profit")
    min_trades: Optional[int] = Field(default=None, ge=0, description="Minimum distinct trades")
    audit_violation_count_min: Optional[int] = Field(default=None, ge=0, description="Minimum open audit violations")
    price_list_deviation: Optional[bool] = Field(default=None, description="Require price-list deviation")
    percentage_to_queue: Optional[int] = Field(default=None, ge=0, le=100, description="Percentage of matches to queue")
    random_1_of_n: Optional[int] = Field(default=None, ge=1, description="Queue 1 of every n matches")


class QueueRule(BaseModel):
    """Determines which returned estimates enter the review queue."""

    id: str = Field(..., description="Queue rule ID")
    name: str = Field(..., description="Rule name")
    description: str = Field(default="", description="Rule description")
    priority: str = Field(default="none", description="none, 1, or 2")
    conditions: QueueConditions = Field(default_factory=QueueConditions, description="ANDed conditions")
    auto_assign_reviewer_id: Optional[str] = Field(default=None, description="Reviewer to auto-assign on match")
    client_approval: str = Field(default="manual", description="manual or auto_approve")


class Notification(BaseModel):
    """Queued outbound notification to a user."""

    id: str = Field(..., description="Notification ID")
    assignment_id: str = Field(..., description="Owning assignment")
    recipient_id: str = Field(..., description="Recipient user ID")
    channel: str = Field(default="xactnet", description="Delivery channel")
    address: str = Field(default="", description="Delivery address")
    body: str = Field(default="", description="Notification text")
    created_at: str = Field(..., description="ISO 8601 timestamp")


# ---------------------------------------------------------------------------
# Seeded reference data factories
# ---------------------------------------------------------------------------
def _default_users() -> Dict[str, User]:
    return {
        "u:1": User(id="u:1", xactnet_address="xn://ava.torres", name="Ava Torres", email="ava.torres@carrier.example", role="review_admin"),
        "u:2": User(id="u:2", xactnet_address="xn://maya.chen", name="Maya Chen", email="maya.chen@carrier.example", role="claim_rep"),
        "u:3": User(id="u:3", xactnet_address="xn://sam.patel", name="Sam Patel", email="sam.patel@carrier.example", role="claim_rep"),
        "u:4": User(id="u:4", xactnet_address="xn://jordan.lee", name="Jordan Lee", email="jordan.lee@adjuster.example", role="junior_adjuster"),
        "u:5": User(id="u:5", xactnet_address="xn://riley.chen", name="Riley Chen", email="riley.chen@adjuster.example", role="junior_adjuster"),
        "u:6": User(id="u:6", xactnet_address="xn://casey.morgan", name="Casey Morgan", email="casey.morgan@adjuster.example", role="junior_adjuster"),
        "u:7": User(id="u:7", xactnet_address="xn://alex.rivera", name="Alex Rivera", email="alex.rivera@adjuster.example", role="junior_adjuster"),
        "u:8": User(id="u:8", xactnet_address="xn://robin.kim", name="Robin Kim", email="robin.kim@adjuster.example", role="junior_adjuster"),
        "u:9": User(id="u:9", xactnet_address="xn://dana.reyes", name="Dana Reyes", email="dana.reyes@reviewer.example", role="reviewer"),
        "u:10": User(id="u:10", xactnet_address="xn://taylor.brooks", name="Taylor Brooks", email="taylor.brooks@reviewer.example", role="reviewer"),
        "u:11": User(id="u:11", xactnet_address="xn://morgan.smith", name="Morgan Smith", email="morgan.smith@reviewer.example", role="reviewer"),
        "u:12": User(id="u:12", xactnet_address="xn://devon.kane", name="Devon Kane", email="devon.kane@adjuster.example", role="junior_adjuster"),
    }


def _default_coverages() -> Dict[str, Coverage]:
    return {
        "cc:7001": Coverage(id="cc:7001", coverage_type="Dwell", name="Dwelling (Coverage A)", limit=485000, sublimit=None, settlement_basis="RCV", deductible=2500),
        "cc:7002": Coverage(id="cc:7002", coverage_type="OS", name="Other Structures (Coverage B)", limit=48500, sublimit=None, settlement_basis="RCV", deductible=2500),
        "cc:7003": Coverage(id="cc:7003", coverage_type="PP", name="Personal Property (Coverage C - HO 1,2,3,5)", limit=242500, sublimit={"jewelry": 2500, "guns": 2500}, settlement_basis="RCV", deductible=2500),
        "cc:7004": Coverage(id="cc:7004", coverage_type="LOU", name="Loss of Use (Coverage D)", limit=97000, sublimit=None, settlement_basis="ACV", deductible=0),
        "cc:7005": Coverage(id="cc:7005", coverage_type="BOLAWB", name="Building Ordinance or Law Coverage (HO277)", limit=48500, sublimit=None, settlement_basis="RCV", deductible=2500),
        "cc:7006": Coverage(id="cc:7006", coverage_type="SEWER", name="Water Backup of Sewers & Drains (HO208)", limit=10000, sublimit=None, settlement_basis="RCV", deductible=2500),
        "cc:7101": Coverage(id="cc:7101", coverage_type="Dwell", name="Dwelling (Coverage A)", limit=320000, sublimit=None, settlement_basis="RCV", deductible=1000),
        "cc:7102": Coverage(id="cc:7102", coverage_type="OS", name="Other Structures (Coverage B)", limit=32000, sublimit=None, settlement_basis="RCV", deductible=1000),
        "cc:7103": Coverage(id="cc:7103", coverage_type="PP", name="Personal Property (Coverage C - HO 1,2,3,5)", limit=160000, sublimit=None, settlement_basis="RCV", deductible=1000),
        "cc:7104": Coverage(id="cc:7104", coverage_type="LOU", name="Loss of Use (Coverage D)", limit=96000, sublimit=None, settlement_basis="ACV", deductible=0),
        "cc:7105": Coverage(id="cc:7105", coverage_type="WINDX", name="Windstorm Exclusion (HO194)", limit=0, sublimit=None, settlement_basis="RCV", deductible=1000),
        "cc:7201": Coverage(id="cc:7201", coverage_type="Dwell", name="Dwelling (Coverage A)", limit=410000, sublimit=None, settlement_basis="RCV", deductible=3000),
        "cc:7202": Coverage(id="cc:7202", coverage_type="OS", name="Other Structures (Coverage B)", limit=41000, sublimit=None, settlement_basis="RCV", deductible=3000),
        "cc:7203": Coverage(id="cc:7203", coverage_type="PP", name="Personal Property (Coverage C - HO 1,2,3,5)", limit=205000, sublimit=None, settlement_basis="RCV", deductible=3000),
        "cc:7204": Coverage(id="cc:7204", coverage_type="LOU", name="Loss of Use (Coverage D)", limit=123000, sublimit=None, settlement_basis="ACV", deductible=0),
    }


def _default_policies() -> Dict[str, Policy]:
    return {
        "HOP-441-2290-11": Policy(
            id="pol:1", policy_number="HOP-441-2290-11", state="TX", postal_code="75024",
            policy_type="HO3", roof_class="laminated",
            coverage_ids=["cc:7001", "cc:7002", "cc:7003", "cc:7004", "cc:7005", "cc:7006"],
        ),
        "HOP-552-1800-77": Policy(
            id="pol:2", policy_number="HOP-552-1800-77", state="MN", postal_code="55401",
            policy_type="HO3", roof_class="3-tab",
            coverage_ids=["cc:7101", "cc:7102", "cc:7103", "cc:7104", "cc:7105"],
        ),
        "HOP-663-2200-99": Policy(
            id="pol:3", policy_number="HOP-663-2200-99", state="FL", postal_code="32801",
            policy_type="HO3", roof_class="laminated",
            coverage_ids=["cc:7201", "cc:7202", "cc:7203", "cc:7204"],
        ),
    }


class MainModel(BaseModel):
    """Top-level state model holding the full claims estimate review workspace."""

    current_user_id: str = Field(default="u:1", description="Seeded actor making the current call")
    current_time: str = Field(default="2025-06-20T00:00:00Z", description="Workspace clock; advances deterministically")
    users: Dict[str, User] = Field(default_factory=_default_users, description="Seeded users keyed by user ID")
    policies: Dict[str, Policy] = Field(default_factory=_default_policies, description="Seeded policies keyed by policy number")
    coverages: Dict[str, Coverage] = Field(default_factory=_default_coverages, description="Coverages keyed by coverage ID")
    claims: Dict[str, Claim] = Field(default={}, description="Claims keyed by claim ID")
    assignments: Dict[str, Assignment] = Field(default={}, description="Assignments keyed by assignment ID")
    estimates: Dict[str, Estimate] = Field(default={}, description="Estimates keyed by estimate ID")
    line_items: Dict[str, LineItem] = Field(default={}, description="Line items keyed by line item ID")
    loss_notes: Dict[str, LossNote] = Field(default={}, description="Loss notes keyed by note ID")
    documents: Dict[str, Document] = Field(default={}, description="Documents keyed by document ID")
    reviews: Dict[str, Review] = Field(default={}, description="Reviews keyed by review ID")
    annotations: Dict[str, CoachingAnnotation] = Field(default={}, description="Coaching annotations keyed by annotation ID")
    audit_alerts: Dict[str, AuditAlert] = Field(default={}, description="Audit alerts keyed by alert ID")
    queue_rules: Dict[str, QueueRule] = Field(default={}, description="Queue rules keyed by rule ID")
    notifications: List[Notification] = Field(default=[], description="Queued notifications")
    rejection_reasons: Dict[str, str] = Field(default={}, description="Stored rejection explanations keyed by item ID")
    reference_prices: Dict[str, float] = Field(default_factory=lambda: dict(REFERENCE_PRICES), description="Reference price list keyed by selector")
    depreciation_schedule: Dict[str, float] = Field(default_factory=lambda: dict(DEPRECIATION_SCHEDULE), description="Depreciation rates by selector")
    cold_climate_states: List[str] = Field(default_factory=lambda: list(COLD_CLIMATE_STATES), description="States requiring ice and water shield at eaves")
    price_deviation_threshold: float = Field(default=0.10, ge=0, description="Relative price-list deviation threshold")
    claim_seq: int = Field(default=8036, ge=0, description="Claim ID counter")
    assignment_seq: int = Field(default=1100, ge=0, description="Assignment ID counter")
    estimate_seq: int = Field(default=0, ge=0, description="Estimate ID counter")
    line_item_seq: int = Field(default=0, ge=0, description="Line item ID counter")
    loss_note_seq: int = Field(default=0, ge=0, description="Loss note ID counter")
    document_seq: int = Field(default=0, ge=0, description="Document ID counter")
    review_seq: int = Field(default=0, ge=0, description="Review ID counter")
    annotation_seq: int = Field(default=0, ge=0, description="Annotation ID counter")
    audit_alert_seq: int = Field(default=0, ge=0, description="Audit alert ID counter")
    queue_rule_seq: int = Field(default=0, ge=0, description="Queue rule ID counter")
    notification_seq: int = Field(default=0, ge=0, description="Notification ID counter")


DATABASE_SCHEMA = [
    User,
    Address,
    InsuredContact,
    Claim,
    Policy,
    Coverage,
    Assignment,
    OpPercent,
    ClaimInfo,
    Totals,
    Estimate,
    LineItem,
    LossNote,
    Document,
    Review,
    CoachingAnnotation,
    AuditAlert,
    QueueConditions,
    QueueRule,
    Notification,
    MainModel,
]


# ---------------------------------------------------------------------------
# Environment class
# ---------------------------------------------------------------------------
class ClaimsEstimateReviewWorkspace:
    """Reproduction of a property-claims estimate review and coaching workspace.

    Junior adjusters return draft estimates and loss notes; XactXpert-style
    audits flag scoping and coverage issues; a senior reviewer accepts the
    review, approves/rejects items, leaves coaching annotations, and completes
    the review. Calls are made as a seeded actor configured through
    `current_user_id` in the state.
    """

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = MainModel(**config)

    # ------------------------------------------------------------------ #
    # Internal helpers
    # ------------------------------------------------------------------ #
    @staticmethod
    def _err(status: str, title: str) -> dict:
        return {"errors": [{"status": status, "title": title}]}

    @staticmethod
    def _money(x: float) -> float:
        return round(float(x) + 1e-9, 2)

    @staticmethod
    def _id_number(ident: Optional[str]) -> int:
        try:
            return int(str(ident).rsplit(":", 1)[-1])
        except (TypeError, ValueError):
            return 0

    @staticmethod
    def _parse_iso(s: str) -> datetime:
        return datetime.fromisoformat(s.replace("Z", "+00:00"))

    @staticmethod
    def _format_iso(dt: datetime) -> str:
        return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    def _add_hours(self, s: str, hours: int) -> str:
        return self._format_iso(self._parse_iso(s) + timedelta(hours=hours))

    def _now(self) -> str:
        """Return the current workspace time and advance the clock by one hour."""
        t = self.config.current_time
        self.config.current_time = self._add_hours(t, 1)
        return t

    def _user_name(self, uid: Optional[str]) -> str:
        user = self.config.users.get(uid) if uid else None
        return user.name if user else (uid or "")

    def _policy_coverages(self, policy: Optional[Policy]) -> List[Coverage]:
        if not policy:
            return []
        return [self.config.coverages[cid] for cid in policy.coverage_ids if cid in self.config.coverages]

    def _coverage_by_type(self, policy: Optional[Policy], code: str) -> Optional[Coverage]:
        for cov in self._policy_coverages(policy):
            if cov.coverage_type == code:
                return cov
        return None

    def _filter_fields(self, attrs: dict, fields: Optional[str]) -> dict:
        if not fields or not isinstance(fields, str):
            return attrs
        wanted = {f.strip() for f in fields.split(",") if f.strip()}
        return {k: v for k, v in attrs.items() if k in wanted}

    def _add_note_raw(self, assignment_id: str, author_id: str, body: str, visibility: str, created_at: str) -> LossNote:
        self.config.loss_note_seq += 1
        nid = f"nt:{self.config.loss_note_seq}"
        note = LossNote(
            id=nid, assignment_id=assignment_id, author_id=author_id,
            created_at=created_at, body=body, visibility=visibility,
        )
        self.config.loss_notes[nid] = note
        return note

    def _add_document_raw(self, assignment_id: str, kind: str, name: str, uploaded_by: str, uploaded_at: str) -> Document:
        self.config.document_seq += 1
        did = f"doc:{self.config.document_seq}"
        doc = Document(
            id=did, assignment_id=assignment_id, kind=kind, name=name,
            uploaded_by=uploaded_by, uploaded_at=uploaded_at, decision="pending",
        )
        self.config.documents[did] = doc
        return doc

    def _add_notification(self, assignment_id: str, recipient_id: str, body: str, created_at: str) -> Notification:
        self.config.notification_seq += 1
        user = self.config.users.get(recipient_id)
        notif = Notification(
            id=f"n:{self.config.notification_seq}", assignment_id=assignment_id,
            recipient_id=recipient_id, channel="xactnet",
            address=user.xactnet_address if user else "",
            body=body, created_at=created_at,
        )
        self.config.notifications.append(notif)
        return notif

    def _assignment_notes(self, assignment_id: str) -> List[LossNote]:
        notes = [n for n in self.config.loss_notes.values() if n.assignment_id == assignment_id]
        notes.sort(key=lambda n: self._id_number(n.id))
        return notes

    def _assignment_documents(self, assignment_id: str) -> List[Document]:
        docs = [d for d in self.config.documents.values() if d.assignment_id == assignment_id]
        docs.sort(key=lambda d: self._id_number(d.id))
        return docs

    def _current_review(self, assignment_id: str) -> Optional[Review]:
        candidates = [r for r in self.config.reviews.values() if r.assignment_id == assignment_id]
        if not candidates:
            return None
        return max(candidates, key=lambda r: self._id_number(r.id))

    def _create_review(self, assignment: Assignment, status: str, reviewer_id: Optional[str]) -> Review:
        self.config.review_seq += 1
        rid = f"rv:{self.config.review_seq}"
        review = Review(id=rid, assignment_id=assignment.id, reviewer_id=reviewer_id, status=status)
        self.config.reviews[rid] = review
        return review

    # -- Estimate math --------------------------------------------------- #
    def _compute_line_columns(self, li: LineItem, est: Estimate) -> None:
        tax_rate = est.claim_info.tax_rate
        op_rate = (est.claim_info.op_percent.overhead + est.claim_info.op_percent.profit) / 200.0
        dep_rate = self.config.depreciation_schedule.get(li.selector, 0.0)
        li.total = self._money(li.quantity * li.unit_price)
        li.tax = self._money(li.total * tax_rate)
        li.op = self._money(li.total * op_rate)
        li.depreciation = self._money(li.total * dep_rate)
        li.rcv = li.total
        li.acv = self._money(li.total - li.depreciation)

    def _recompute_estimate(self, est: Estimate) -> None:
        items = [self.config.line_items[i] for i in est.line_item_ids]
        subtotal = sum(li.total for li in items)
        tax_rate = est.claim_info.tax_rate
        op_rate = (est.claim_info.op_percent.overhead + est.claim_info.op_percent.profit) / 200.0
        op = self._money(subtotal * op_rate)
        tax = self._money(subtotal * tax_rate)
        rcv = self._money(subtotal + op + tax)
        dep = self._money(sum(li.depreciation for li in items))
        acv = self._money(rcv - dep)
        final_value = self._money(acv - est.claim_info.deductible)
        est.totals = Totals(
            subtotal=self._money(subtotal), op=op, tax=tax, rcv=rcv,
            depreciation=dep, acv=acv, final_value=final_value,
        )
        est.trades = sorted({li.category for li in items})

    # -- Line item parsing ------------------------------------------------ #
    def _parse_line_item(self, item: dict):
        if not isinstance(item, dict):
            return False, self._err("400", "Invalid line item")
        category = item.get("category")
        selector = item.get("selector")
        unit = item.get("unit")
        quantity = item.get("quantity")
        unit_price = item.get("unit_price")
        custom = item.get("custom", False)
        if not isinstance(custom, bool):
            return False, self._err("400", "Invalid line item")
        if category not in TRADE_CODES:
            return False, self._err("400", "Invalid line item")
        if not isinstance(selector, str) or not selector.strip():
            return False, self._err("400", "Invalid line item")
        if unit not in UNITS:
            return False, self._err("400", "Invalid line item")
        if quantity is None:
            return False, self._err("400", "Invalid line item")
        try:
            qty = float(quantity)
        except (TypeError, ValueError):
            return False, self._err("400", "Invalid line item")
        if qty <= 0:
            return False, self._err("400", "Invalid line item")
        if unit_price is None:
            ref = self.config.reference_prices.get(selector)
            if ref is None:
                return False, self._err("400", "Invalid line item")
            price = ref
        else:
            try:
                price = float(unit_price)
            except (TypeError, ValueError):
                return False, self._err("400", "Invalid line item")
        if price < 0:
            return False, self._err("400", "Invalid line item")
        coverage = item.get("coverage")
        if coverage is not None and coverage not in COVERAGE_CODES:
            return False, self._err("400", "Invalid line item")
        description = item.get("description")
        if not isinstance(description, str) or not description.strip():
            description = selector
        tag = item.get("tag")
        if tag is None:
            tag = []
        if not isinstance(tag, list) or not all(isinstance(t, str) for t in tag):
            return False, self._err("400", "Invalid line item")
        return True, {
            "category": category,
            "selector": selector,
            "description": description,
            "quantity": qty,
            "unit": unit,
            "unit_price": price,
            "coverage": coverage,
            "tag": list(tag),
            "custom": custom,
        }

    def _validate_line_items(self, line_items):
        if not isinstance(line_items, list) or not line_items:
            return False, self._err("400", "Invalid line item")
        parsed = []
        for item in line_items:
            ok, result = self._parse_line_item(item)
            if not ok:
                return False, result
            parsed.append(result)
        return True, parsed

    # -- Audit rules ------------------------------------------------------- #
    def _add_alert(self, est: Estimate, rule: str, severity: str, description: str, affected_ids: List[str]) -> AuditAlert:
        for a in self.config.audit_alerts.values():
            if a.estimate_id == est.id and a.rule == rule and a.status == "open":
                return a
        self.config.audit_alert_seq += 1
        aid = f"al:{self.config.audit_alert_seq}"
        alert = AuditAlert(
            id=aid, estimate_id=est.id, rule=rule, severity=severity,
            description=description, affected_line_item_ids=list(affected_ids), status="open",
        )
        self.config.audit_alerts[aid] = alert
        return alert

    def _run_audit(self, est: Estimate, rules: Optional[List[str]] = None) -> List[AuditAlert]:
        assignment = self.config.assignments.get(est.assignment_id)
        claim = self.config.claims.get(assignment.claim_id) if assignment else None
        policy = self.config.policies.get(claim.policy_number) if claim else None
        items = [self.config.line_items[i] for i in est.line_item_ids]
        trades = est.trades
        effective_coverage = est.claim_info.coverage_type
        policy_coverages = self._policy_coverages(policy)
        requested = set(rules) if rules is not None else set(AUDIT_RULES)
        results: List[AuditAlert] = []

        def add(rule: str, severity: str, description: str, affected_ids: List[str]) -> None:
            results.append(self._add_alert(est, rule, severity, description, affected_ids))

        shingle_selectors = ("RFG 240", "RFG 3TAB")
        roof_items = [li for li in items if li.category == "RFAR" and li.selector in shingle_selectors]
        roof_ids = [li.id for li in roof_items]
        selectors = {li.selector for li in items}

        if "missing_op" in requested and len(trades) >= 3 and est.totals.op <= 0:
            add("missing_op", "error",
                f"{len(trades)} trades detected ({', '.join(trades)}); Overhead & Profit required by the three-trade rule.",
                [])

        if roof_items:
            if "missing_starter" in requested and "RFG STARTER" not in selectors:
                add("missing_starter", "warning", "Full roof R&R scoped without starter strip.", roof_ids)
            if "missing_ridge_cap" in requested and "RFG RIDGC" not in selectors:
                add("missing_ridge_cap", "warning", "Full roof R&R scoped without hip and ridge cap shingles.", roof_ids)
            if "missing_drip_edge" in requested and "RFG DRIP" not in selectors:
                add("missing_drip_edge", "warning",
                    "Full roof R&R scoped without drip edge; drip edge is a code item at eaves/rakes (IRC R905.2.8.5).",
                    roof_ids)
            if "missing_ice_water_shield" in requested and policy and policy.state in self.config.cold_climate_states and "RFG IWS" not in selectors:
                add("missing_ice_water_shield", "warning",
                    "Roof R&R scoped without ice and water shield required at eaves in a cold-climate jurisdiction.",
                    roof_ids)
            if "wrong_shingle_class" in requested:
                if "RFG 240" in selectors and "RFG 3TAB" in selectors:
                    add("wrong_shingle_class", "warning",
                        "Estimate scopes both laminated (RFG 240) and 3-tab (RFG 3TAB) shingles; shingle class is inconsistent.",
                        roof_ids)
                elif policy and policy.roof_class:
                    if policy.roof_class == "laminated" and "RFG 3TAB" in selectors:
                        add("wrong_shingle_class", "warning",
                            "Observed roof is laminated but the estimate scopes 3-tab shingles (RFG 3TAB).",
                            [li.id for li in roof_items if li.selector == "RFG 3TAB"])
                    elif policy.roof_class == "3-tab" and "RFG 240" in selectors:
                        add("wrong_shingle_class", "warning",
                            "Observed roof is 3-tab but the estimate scopes laminated shingles (RFG 240).",
                            [li.id for li in roof_items if li.selector == "RFG 240"])
            if "no_waste_factor" in requested:
                total_qty = sum(li.quantity for li in roof_items)
                has_waste = any("waste" in (t.lower() for t in li.tag) for li in items)
                if total_qty >= 15 and not has_waste:
                    add("no_waste_factor", "warning",
                        f"Complex roof scoped ({self._money(total_qty)} SQ) with no waste factor applied.",
                        roof_ids)

        if "contents_under_dwelling" in requested and effective_coverage == "Dwell":
            pp_items = [li for li in items if li.coverage == "PP"]
            if pp_items:
                add("contents_under_dwelling", "error",
                    f"Line item '{pp_items[0].id}' is tagged Personal Property (PP) but the estimate is attached to the Dwelling (Dwell) coverage.",
                    [li.id for li in pp_items])

        if "sublimit_exceeded" in requested:
            by_cov: Dict[str, List[LineItem]] = {}
            for li in items:
                code = li.coverage or effective_coverage
                by_cov.setdefault(code, []).append(li)
            for code in sorted(by_cov.keys()):
                lis = by_cov[code]
                cov = next((c for c in policy_coverages if c.coverage_type == code), None)
                if not cov:
                    continue
                total = sum(li.total for li in lis)
                if total > cov.limit:
                    add("sublimit_exceeded", "error",
                        f"Coverage {code} line items total {self._money(total)} exceed the coverage limit {self._money(cov.limit)}.",
                        [li.id for li in lis])
                if isinstance(cov.sublimit, (int, float)):
                    if total > cov.sublimit:
                        add("sublimit_exceeded", "error",
                            f"Coverage {code} line items total {self._money(total)} exceed the sublimit {self._money(cov.sublimit)}.",
                            [li.id for li in lis])
                elif isinstance(cov.sublimit, dict):
                    for key, amount in cov.sublimit.items():
                        tagged = [li for li in lis if key in li.tag]
                        if tagged:
                            stotal = sum(li.total for li in tagged)
                            if stotal > amount:
                                add("sublimit_exceeded", "error",
                                    f"Coverage {code} {key} items total {self._money(stotal)} exceed the sublimit {self._money(amount)}.",
                                    [li.id for li in tagged])

        if "ordinance_law_not_covered" in requested:
            code_upgrades = [li for li in items if li.selector in ("RFG DRIP", "RFG IWS")]
            has_bola = any(c.coverage_type == "BOLAWB" for c in policy_coverages)
            if code_upgrades and not has_bola:
                add("ordinance_law_not_covered", "warning",
                    "Code-upgrade items scoped (drip edge / ice & water shield) but the policy has no BOLAWB (Building Ordinance or Law) coverage.",
                    [li.id for li in code_upgrades])

        if "peril_exclusion" in requested:
            if assignment and policy and assignment.peril == "WND" and any(c.coverage_type == "WINDX" for c in policy_coverages):
                affected = [li.id for li in items if li.category == "RFAR"]
                add("peril_exclusion", "error",
                    "Estimate scopes wind-related roof work but the policy excludes windstorm (WINDX).",
                    affected)

        if "price_deviation" in requested:
            threshold = self.config.price_deviation_threshold
            dev_items = []
            for li in items:
                if li.custom:
                    continue
                ref = self.config.reference_prices.get(li.selector)
                if ref is None or ref == 0:
                    continue
                if abs(li.unit_price - ref) / ref > threshold:
                    dev_items.append(li)
            if dev_items:
                add("price_deviation", "warning",
                    f"{len(dev_items)} non-custom line item(s) deviate from the reference price list by more than {threshold * 100:.0f}%.",
                    [li.id for li in dev_items])

        if "deductible_not_applied" in requested:
            if claim and claim.deductible > 0 and est.claim_info.deductible <= 0:
                add("deductible_not_applied", "error",
                    "The claim carries a deductible but the estimate final value did not apply it.",
                    [])

        return results

    # -- Queue rules -------------------------------------------------------- #
    def _has_price_deviation(self, est: Estimate) -> bool:
        threshold = self.config.price_deviation_threshold
        for liid in est.line_item_ids:
            li = self.config.line_items[liid]
            if li.custom:
                continue
            ref = self.config.reference_prices.get(li.selector)
            if ref and ref != 0 and abs(li.unit_price - ref) / ref > threshold:
                return True
        return False

    def _rule_matches(self, rule: QueueRule, assignment: Assignment, est: Estimate, claim: Claim) -> bool:
        c = rule.conditions
        policy = self.config.policies.get(claim.policy_number)
        if c.peril is not None and assignment.peril != c.peril:
            return False
        if c.coverage_type is not None and est.claim_info.coverage_type != c.coverage_type:
            return False
        if c.policy_type is not None and (not policy or policy.policy_type != c.policy_type):
            return False
        if c.cat_code is not None and claim.cat_code != c.cat_code:
            return False
        if c.desk_adjuster is not None and claim.desk_adjuster_id != c.desk_adjuster:
            return False
        if c.postal_code is not None and (not policy or policy.postal_code != c.postal_code):
            return False
        rcv = est.totals.rcv
        if c.estimate_value_min is not None and rcv < c.estimate_value_min:
            return False
        if c.estimate_value_max is not None and rcv > c.estimate_value_max:
            return False
        if c.op_required is not None and c.op_required and est.totals.op <= 0:
            return False
        if c.min_trades is not None and len(est.trades) < c.min_trades:
            return False
        if c.audit_violation_count_min is not None:
            open_count = sum(1 for a in self.config.audit_alerts.values() if a.estimate_id == est.id and a.status == "open")
            if open_count < c.audit_violation_count_min:
                return False
        if c.price_list_deviation is not None and c.price_list_deviation and not self._has_price_deviation(est):
            return False
        if c.percentage_to_queue is not None:
            rng = random.Random(self._id_number(est.id))
            if rng.random() * 100 >= c.percentage_to_queue:
                return False
        if c.random_1_of_n is not None:
            rng = random.Random(self._id_number(est.id))
            if rng.randrange(c.random_1_of_n) != 0:
                return False
        return True

    def _evaluate_queue_rules(self, assignment: Assignment, est: Estimate, claim: Claim) -> Optional[QueueRule]:
        rules = [r for r in self.config.queue_rules.values() if r.priority in ("1", "2")]
        rules.sort(key=lambda r: (0 if r.priority == "1" else 1, self._id_number(r.id)))
        for rule in rules:
            if self._rule_matches(rule, assignment, est, claim):
                return rule
        return None

    def _apply_queue_rules(self, assignment: Assignment, est: Estimate, claim: Claim) -> None:
        rule = self._evaluate_queue_rules(assignment, est, claim)
        if rule is None:
            return
        if rule.client_approval == "auto_approve":
            now = self._now()
            review = self._create_review(assignment, "estimate_review_complete", rule.auto_assign_reviewer_id)
            review.outcome = "reviewed"
            review.accepted_at = now
            review.completed_at = now
            assignment.review_status = "estimate_review_complete"
        elif rule.auto_assign_reviewer_id:
            now = self._now()
            review = self._create_review(assignment, "review_pending", rule.auto_assign_reviewer_id)
            assignment.reviewer_id = rule.auto_assign_reviewer_id
            assignment.reviewer_assigned_at = now
            assignment.review_status = "review_pending"
        else:
            self._create_review(assignment, "not_yet_reviewed", None)
            assignment.review_status = "not_yet_reviewed"

    # -- Payload serialization ---------------------------------------------- #
    def _claim_payload(self, claim: Claim, fields: Optional[str] = None) -> dict:
        attrs = {
            "id": claim.id,
            "claimNumber": claim.claim_number,
            "policyNumber": claim.policy_number,
            "lossDate": claim.loss_date,
            "lossCause": {"code": claim.loss_cause, "name": CAUSE_OF_LOSS.get(claim.loss_cause, claim.loss_cause)},
            "lossType": claim.loss_type,
            "status": claim.status,
            "catCode": claim.cat_code,
            "deskAdjuster": ({"id": claim.desk_adjuster_id, "displayName": self._user_name(claim.desk_adjuster_id)}
                             if claim.desk_adjuster_id else None),
            "insured": {
                "displayName": claim.insured.display_name,
                "primaryAddress": {
                    "addressLine1": claim.insured.primary_address.address_line1,
                    "city": claim.insured.primary_address.city,
                    "state": claim.insured.primary_address.state,
                    "postalCode": claim.insured.primary_address.postal_code,
                },
            },
            "deductible": claim.deductible,
        }
        return {"data": {"attributes": self._filter_fields(attrs, fields)}}

    def _claim_summary(self, claim: Claim) -> dict:
        return {
            "id": claim.id,
            "claimNumber": claim.claim_number,
            "policyNumber": claim.policy_number,
            "lossDate": claim.loss_date,
            "lossCause": {"code": claim.loss_cause, "name": CAUSE_OF_LOSS.get(claim.loss_cause, claim.loss_cause)},
            "lossType": claim.loss_type,
            "status": claim.status,
            "deductible": claim.deductible,
        }

    def _coverage_payload(self, cov: Coverage, fields: Optional[str] = None) -> dict:
        attrs = {
            "id": cov.id,
            "coverageType": {"code": cov.coverage_type, "name": cov.name},
            "limit": cov.limit,
            "sublimit": cov.sublimit,
            "settlementBasis": {"code": cov.settlement_basis, "name": SETTLEMENT_BASIS.get(cov.settlement_basis, cov.settlement_basis)},
            "deductible": cov.deductible,
        }
        return self._filter_fields(attrs, fields)

    def _note_payload(self, note: LossNote) -> dict:
        return {
            "id": note.id, "assignmentId": note.assignment_id, "authorId": note.author_id,
            "createdAt": note.created_at, "body": note.body, "visibility": note.visibility,
        }

    def _doc_payload(self, doc: Document) -> dict:
        return {
            "id": doc.id, "assignmentId": doc.assignment_id, "kind": doc.kind, "name": doc.name,
            "uploadedBy": doc.uploaded_by, "uploadedAt": doc.uploaded_at, "decision": doc.decision,
        }

    def _line_payload(self, li: LineItem) -> dict:
        return {
            "id": li.id, "estimateId": li.estimate_id, "sequence": li.sequence,
            "category": li.category, "selector": li.selector, "description": li.description,
            "quantity": li.quantity, "unit": li.unit, "unitPrice": li.unit_price,
            "total": li.total, "tax": li.tax, "op": li.op, "depreciation": li.depreciation,
            "rcv": li.rcv, "acv": li.acv, "coverage": li.coverage, "tag": list(li.tag),
            "custom": li.custom, "decision": li.decision,
        }

    def _estimate_summary(self, est: Estimate) -> dict:
        return {
            "id": est.id, "version": est.version, "priceList": est.price_list,
            "totals": {
                "subtotal": est.totals.subtotal, "rcv": est.totals.rcv,
                "acv": est.totals.acv, "finalValue": est.totals.final_value,
            },
        }

    def _estimate_payload(self, est: Estimate, fields: Optional[str] = None) -> dict:
        attrs = {
            "id": est.id,
            "assignmentId": est.assignment_id,
            "estimateNumber": est.estimate_number,
            "version": est.version,
            "priceList": est.price_list,
            "claimInfo": {
                "deductible": est.claim_info.deductible,
                "coverageType": {"code": est.claim_info.coverage_type},
                "opPercent": {"overhead": est.claim_info.op_percent.overhead, "profit": est.claim_info.op_percent.profit},
                "taxRate": est.claim_info.tax_rate,
            },
            "returnedAt": est.returned_at,
            "correctedAt": est.corrected_at,
            "trades": list(est.trades),
            "lineItems": [self._line_payload(self.config.line_items[i]) for i in est.line_item_ids],
            "totals": {
                "subtotal": est.totals.subtotal,
                "op": est.totals.op,
                "tax": est.totals.tax,
                "rcv": est.totals.rcv,
                "depreciation": est.totals.depreciation,
                "acv": est.totals.acv,
                "finalValue": est.totals.final_value,
            },
        }
        return self._filter_fields(attrs, fields)

    def _assignment_payload(self, assignment: Assignment, fields: Optional[str] = None) -> dict:
        claim = self.config.claims.get(assignment.claim_id)
        est = self.config.estimates.get(assignment.estimate_id) if assignment.estimate_id else None
        reviewer = self.config.users.get(assignment.reviewer_id) if assignment.reviewer_id else None
        attrs = {
            "id": assignment.id,
            "claimId": assignment.claim_id,
            "claimNumber": claim.claim_number if claim else None,
            "assigneeId": assignment.assignee_id,
            "peril": assignment.peril,
            "coverageType": assignment.coverage_type,
            "status": assignment.status,
            "workflowStatus": assignment.workflow_status,
            "reviewStatus": assignment.review_status,
            "isTest": assignment.is_test,
            "sentDate": assignment.sent_date,
            "receivedDate": assignment.received_date,
            "estimateSummary": self._estimate_summary(est) if est else None,
            "reviewer": {"id": reviewer.id, "displayName": reviewer.name} if reviewer else None,
            "reviewerAssignedAt": assignment.reviewer_assigned_at,
            "documents": [self._doc_payload(d) for d in self._assignment_documents(assignment.id)],
            "lossNotes": [self._note_payload(n) for n in self._assignment_notes(assignment.id)],
        }
        return {"data": {"attributes": self._filter_fields(attrs, fields)}}

    def _annotation_payload(self, ann: CoachingAnnotation) -> dict:
        return {
            "id": ann.id, "reviewId": ann.review_id, "authorId": ann.author_id,
            "createdAt": ann.created_at, "updatedAt": ann.updated_at,
            "targetType": ann.target_type, "targetId": ann.target_id,
            "category": ann.category, "severity": ann.severity, "body": ann.body,
            "reference": ann.reference, "status": ann.status, "reply": ann.reply,
        }

    def _alert_payload(self, alert: AuditAlert) -> dict:
        return {
            "id": alert.id, "rule": alert.rule, "severity": alert.severity,
            "description": alert.description, "affectedLineItemIds": list(alert.affected_line_item_ids),
            "status": alert.status,
        }

    def _queue_rule_payload(self, rule: QueueRule) -> dict:
        conds = {k: v for k, v in rule.conditions.model_dump().items() if v is not None}
        return {
            "id": rule.id, "name": rule.name, "description": rule.description,
            "priority": rule.priority, "conditions": conds,
            "autoAssignReviewerId": rule.auto_assign_reviewer_id, "clientApproval": rule.client_approval,
        }

    def _validate_queue_conditions(self, conditions: dict):
        allowed = {
            "peril", "coverage_type", "policy_type", "cat_code", "desk_adjuster",
            "postal_code", "estimate_value_min", "estimate_value_max", "op_required",
            "min_trades", "audit_violation_count_min", "price_list_deviation",
            "percentage_to_queue", "random_1_of_n",
        }
        unknown = set(conditions.keys()) - allowed
        if unknown:
            return False, self._err("400", "Invalid queue rule condition")
        if "peril" in conditions and conditions["peril"] not in CAUSE_OF_LOSS:
            return False, self._err("400", "Invalid queue rule condition")
        if "coverage_type" in conditions and conditions["coverage_type"] not in COVERAGE_CODES:
            return False, self._err("400", "Invalid queue rule condition")
        for key in ("estimate_value_min", "estimate_value_max"):
            if key in conditions and (not isinstance(conditions[key], (int, float)) or conditions[key] < 0):
                return False, self._err("400", "Invalid queue rule condition")
        for key in ("op_required", "price_list_deviation"):
            if key in conditions and not isinstance(conditions[key], bool):
                return False, self._err("400", "Invalid queue rule condition")
        for key in ("min_trades", "audit_violation_count_min"):
            if key in conditions and (not isinstance(conditions[key], int) or conditions[key] < 0):
                return False, self._err("400", "Invalid queue rule condition")
        if "percentage_to_queue" in conditions:
            v = conditions["percentage_to_queue"]
            if not isinstance(v, int) or v < 0 or v > 100:
                return False, self._err("400", "Invalid queue rule condition")
        if "random_1_of_n" in conditions:
            v = conditions["random_1_of_n"]
            if not isinstance(v, int) or v < 1:
                return False, self._err("400", "Invalid queue rule condition")
        for key in ("policy_type", "cat_code", "desk_adjuster", "postal_code"):
            if key in conditions and (not isinstance(conditions[key], str) or not conditions[key].strip()):
                return False, self._err("400", "Invalid queue rule condition")
        return True, QueueConditions(**{k: conditions[k] for k in allowed if k in conditions})

    # ------------------------------------------------------------------ #
    # Claims & policy tools
    # ------------------------------------------------------------------ #
    @tool
    def create_claim(
        self,
        policy_number: str,
        insured: dict,
        loss_date: str,
        loss_cause: str,
        loss_type: str,
        deductible: float = 0,
        desk_adjuster_id: Optional[str] = None,
        cat_code: Optional[str] = None,
    ) -> dict:
        """Open a claim as the top-level record before assignments and estimates are created.

        Args:
            policy_number: Seeded policy number.
            insured: Insured contact with displayName and primaryAddress.
            loss_date: ISO 8601 date-time of loss.
            loss_cause: X12 cause of loss code.
            loss_type: property, contents, liability, or loss_of_use.
            deductible: Claim deductible in dollars.
            desk_adjuster_id: Optional Desk Adjuster user ID.
            cat_code: Optional catastrophe code.

        Returns:
            Created claim in a Guidewire-style envelope, or an errors envelope on refusal.
        """
        if policy_number not in self.config.policies:
            return self._err("422", "Missing or invalid policy")
        if loss_cause not in CAUSE_OF_LOSS:
            return self._err("400", "Invalid loss cause")
        if loss_type not in LOSS_TYPES:
            return self._err("400", "Invalid loss type")
        if not isinstance(loss_date, str):
            return self._err("400", "Invalid loss date")
        try:
            self._parse_iso(loss_date)
        except (ValueError, TypeError):
            return self._err("400", "Invalid loss date")
        if deductible is None:
            return self._err("400", "Invalid deductible")
        try:
            deductible_value = float(deductible)
        except (TypeError, ValueError):
            return self._err("400", "Invalid deductible")
        if deductible_value < 0:
            return self._err("400", "Invalid deductible")
        if not isinstance(insured, dict) or not isinstance(insured.get("displayName"), str) or not insured.get("displayName").strip():
            return self._err("400", "Invalid insured contact")
        if desk_adjuster_id is not None and desk_adjuster_id not in self.config.users:
            return self._err("400", "Unknown desk adjuster")
        if cat_code is not None and not isinstance(cat_code, str):
            return self._err("400", "Invalid cat code")
        pa = insured.get("primaryAddress")
        if pa is None:
            pa = {}
        if not isinstance(pa, dict):
            return self._err("400", "Invalid insured contact")
        for addr_key in ("addressLine1", "city", "state", "postalCode"):
            if pa.get(addr_key) is not None and not isinstance(pa.get(addr_key), str):
                return self._err("400", "Invalid insured contact")

        # Ensure workflow timestamps occur after the reported loss.
        self.config.current_time = self._max_time(self.config.current_time, self._add_hours(loss_date, 1))

        self.config.claim_seq += 1
        cid = f"demo_sample:{self.config.claim_seq}"
        claim_number = f"235-53-{373900 + (self.config.claim_seq - 8037)}"
        claim = Claim(
            id=cid,
            claim_number=claim_number,
            policy_number=policy_number,
            loss_date=loss_date,
            loss_cause=loss_cause,
            loss_type=loss_type,
            status="open",
            insured=InsuredContact(
                display_name=insured.get("displayName") or "",
                primary_address=Address(
                    address_line1=pa.get("addressLine1") or "",
                    city=pa.get("city") or "",
                    state=pa.get("state") or "",
                    postal_code=pa.get("postalCode") or "",
                ),
            ),
            desk_adjuster_id=desk_adjuster_id,
            cat_code=cat_code,
            deductible=deductible_value,
        )
        self.config.claims[cid] = claim
        return self._claim_payload(claim)

    @staticmethod
    def _max_time(a: str, b: str) -> str:
        return a if a >= b else b

    @tool
    def get_claim(self, claim_id: str, fields: Optional[str] = None) -> dict:
        """Read a single claim and its attributes.

        Args:
            claim_id: Claim public ID.
            fields: Optional comma-separated attribute subset.

        Returns:
            Claim detail, or a 404 errors envelope when the claim does not exist.
        """
        claim = self.config.claims.get(claim_id)
        if not claim:
            return self._err("404", "Claim not found")
        return self._claim_payload(claim, fields)

    @tool
    def list_claims(
        self,
        status: Optional[str] = None,
        loss_cause: Optional[str] = None,
        from_date: Optional[str] = None,
        to_date: Optional[str] = None,
        desk_adjuster_id: Optional[str] = None,
    ) -> dict:
        """Search claims by status, cause, date range, or desk adjuster.

        Args:
            status: Filter by claim.status.
            loss_cause: Filter by X12 cause code.
            from_date: Claims with loss_date at or after this ISO 8601 timestamp.
            to_date: Claims with loss_date at or before this ISO 8601 timestamp.
            desk_adjuster_id: Filter by desk adjuster user ID.

        Returns:
            A Guidewire-style collection envelope with data and meta.
        """
        result = []
        for c in sorted(self.config.claims.values(), key=lambda x: x.id):
            if status and c.status != status:
                continue
            if loss_cause and c.loss_cause != loss_cause:
                continue
            if from_date and c.loss_date < from_date:
                continue
            if to_date and c.loss_date > to_date:
                continue
            if desk_adjuster_id and c.desk_adjuster_id != desk_adjuster_id:
                continue
            result.append(self._claim_summary(c))
        return {"data": result, "meta": {"total": len(result), "offset": 0, "limit": 100}}

    @tool
    def get_policy_coverages(self, claim_id: str, fields: Optional[str] = None) -> dict:
        """Read the policy coverages attached to a claim for coverage-gap checks.

        Args:
            claim_id: Claim public ID.
            fields: Optional comma-separated coverage attribute subset.

        Returns:
            Policy coverages, or a 404 errors envelope when the claim has no policy.
        """
        claim = self.config.claims.get(claim_id)
        if not claim:
            return self._err("404", "Claim not found")
        policy = self.config.policies.get(claim.policy_number)
        if not policy:
            return self._err("404", "No policy found for claim")
        covs = [self._coverage_payload(c, fields) for c in self._policy_coverages(policy)]
        return {"data": {"attributes": {"coverages": covs}}}

    # ------------------------------------------------------------------ #
    # Assignment tools
    # ------------------------------------------------------------------ #
    @tool
    def send_assignment(
        self,
        claim_id: str,
        assignee_id: str,
        peril: str,
        coverage_type: str,
        notes: Optional[str] = None,
    ) -> dict:
        """Create and send a work assignment to a junior adjuster.

        Args:
            claim_id: Claim public ID.
            assignee_id: Junior adjuster user ID.
            peril: X12 cause of loss for the assignment.
            coverage_type: X12 coverage code for the exposure.
            notes: Optional instructions stored as an internal loss note.

        Returns:
            The created assignment, or an errors envelope on refusal.
        """
        claim = self.config.claims.get(claim_id)
        if not claim:
            return self._err("404", "Claim not found")
        assignee = self.config.users.get(assignee_id)
        if not assignee or assignee.role != "junior_adjuster":
            return self._err("400", "Unknown assignee")
        if peril not in CAUSE_OF_LOSS:
            return self._err("400", "Invalid peril")
        if coverage_type not in COVERAGE_CODES:
            return self._err("400", "Invalid coverage type")
        for a in self.config.assignments.values():
            if a.claim_id == claim_id and a.status not in ("file_closed", "cancelled", "rejected"):
                return self._err("409", "Claim is already assigned")
        if notes is not None and not isinstance(notes, str):
            return self._err("400", "Invalid notes")
        now = self._now()
        self.config.assignment_seq += 1
        aid = f"xn:{self.config.assignment_seq}"
        is_test = claim.claim_number.startswith("9999") or claim.claim_number.startswith("Test")
        assignment = Assignment(
            id=aid, claim_id=claim_id, assignee_id=assignee_id, peril=peril,
            coverage_type=coverage_type, sent_date=now, received_date=now,
            status="assignment_received", review_status="not_in_review", is_test=is_test,
        )
        self.config.assignments[aid] = assignment
        if notes and notes.strip():
            self._add_note_raw(aid, self.config.current_user_id, notes, "internal", now)
        return {
            "data": {
                "attributes": {
                    "id": aid, "claimId": claim_id, "assigneeId": assignee_id,
                    "peril": peril, "coverageType": coverage_type,
                    "status": "assignment_received", "reviewStatus": "not_in_review",
                    "isTest": is_test, "sentDate": now, "receivedDate": now,
                }
            }
        }

    @tool
    def get_assignment(self, assignment_id: str, fields: Optional[str] = None) -> dict:
        """Read assignment detail including status, estimate summary, reviewer, documents, and loss notes.

        Args:
            assignment_id: Assignment ID.
            fields: Optional comma-separated attribute subset.

        Returns:
            Assignment detail.
        """
        assignment = self.config.assignments.get(assignment_id)
        if not assignment:
            return self._err("404", "Assignment not found")
        return self._assignment_payload(assignment, fields)

    @tool
    def list_assignments(
        self,
        status: Optional[str] = None,
        review_status: Optional[str] = None,
        claim_id: Optional[str] = None,
        assignee_id: Optional[str] = None,
        reviewer_id: Optional[str] = None,
        from_date: Optional[str] = None,
        to_date: Optional[str] = None,
    ) -> dict:
        """Search assignments by lifecycle, review status, claim, assignee, reviewer, or date range.

        Args:
            status: Filter by assignment.status.
            review_status: Filter by assignment.review_status.
            claim_id: Filter by claim ID.
            assignee_id: Filter by junior adjuster.
            reviewer_id: Filter by assigned reviewer.
            from_date: Assignments sent at or after this ISO 8601 timestamp.
            to_date: Assignments sent at or before this ISO 8601 timestamp.

        Returns:
            A collection envelope with data and meta.
        """
        result = []
        for a in sorted(self.config.assignments.values(), key=lambda x: x.id):
            if status and a.status != status:
                continue
            if review_status and a.review_status != review_status:
                continue
            if claim_id and a.claim_id != claim_id:
                continue
            if assignee_id and a.assignee_id != assignee_id:
                continue
            if reviewer_id and a.reviewer_id != reviewer_id:
                continue
            if from_date and a.sent_date < from_date:
                continue
            if to_date and a.sent_date > to_date:
                continue
            claim = self.config.claims.get(a.claim_id)
            result.append({
                "id": a.id,
                "claimId": a.claim_id,
                "claimNumber": claim.claim_number if claim else None,
                "status": a.status,
                "reviewStatus": a.review_status,
                "assigneeId": a.assignee_id,
                "reviewerId": a.reviewer_id,
            })
        return {"data": result, "meta": {"total": len(result), "offset": 0, "limit": 100}}

    @tool
    def add_to_review_queue(self, assignment_id: str) -> dict:
        """Manually add a returned or corrected estimate to the Estimate Review Queue.

        Args:
            assignment_id: Assignment ID.

        Returns:
            The queue state and review object, or a 409 errors envelope when already queued.
        """
        assignment = self.config.assignments.get(assignment_id)
        if not assignment:
            return self._err("404", "Assignment not found")
        if assignment.status not in ("returned", "corrected"):
            return self._err("409", "Assignment is not in a returned or corrected state")
        if assignment.review_status != "not_in_review":
            return self._err("409", "Assignment is already in the review queue")
        review = self._create_review(assignment, "not_yet_reviewed", None)
        assignment.review_status = "not_yet_reviewed"
        return {
            "data": {
                "attributes": {
                    "assignmentId": assignment.id,
                    "reviewStatus": "not_yet_reviewed",
                    "review": {"id": review.id, "status": "not_yet_reviewed"},
                }
            }
        }

    @tool
    def assign_reviewer(self, assignment_id: str, reviewer_id: Optional[str] = None) -> dict:
        """Assign or unassign the Estimate Reviewer for a queued assignment.

        Args:
            assignment_id: Assignment ID.
            reviewer_id: Reviewer to assign; omit to unassign.

        Returns:
            The updated review state, or an errors envelope on refusal.
        """
        assignment = self.config.assignments.get(assignment_id)
        if not assignment:
            return self._err("404", "Assignment not found")
        if reviewer_id is not None:
            reviewer = self.config.users.get(reviewer_id)
            if not reviewer or reviewer.role != "reviewer":
                return self._err("400", "Reviewer does not have Estimate Reviewer rights")
            if assignment.review_status not in ("not_yet_reviewed", "review_pending"):
                return self._err("409", "Invalid review state for assignment")
            now = self._now()
            assignment.reviewer_id = reviewer_id
            assignment.reviewer_assigned_at = now
            assignment.review_status = "review_pending"
            review = self._current_review(assignment.id)
            if review:
                review.reviewer_id = reviewer_id
                review.status = "review_pending"
            return {
                "data": {
                    "attributes": {
                        "assignmentId": assignment.id,
                        "reviewStatus": "review_pending",
                        "reviewer": {"id": reviewer_id, "displayName": reviewer.name},
                        "reviewerAssignedAt": now,
                    }
                }
            }
        else:
            if assignment.review_status not in ("not_yet_reviewed", "review_pending"):
                return self._err("409", "Invalid review state for assignment")
            assignment.reviewer_id = None
            assignment.reviewer_assigned_at = None
            assignment.review_status = "not_yet_reviewed"
            review = self._current_review(assignment.id)
            if review:
                review.reviewer_id = None
                review.status = "not_yet_reviewed"
            return {
                "data": {
                    "attributes": {
                        "assignmentId": assignment.id,
                        "reviewStatus": "not_yet_reviewed",
                        "reviewer": None,
                        "reviewerAssignedAt": None,
                    }
                }
            }

    # ------------------------------------------------------------------ #
    # Estimate authoring tools
    # ------------------------------------------------------------------ #
    @tool
    def submit_estimate(
        self,
        assignment_id: str,
        price_list: str,
        line_items: list,
        loss_notes: Optional[list] = None,
        deductible: Optional[float] = None,
        coverage_type: Optional[str] = None,
        op_percent: Optional[dict] = None,
        tax_rate: float = 0.0,
        documents: Optional[list] = None,
    ) -> dict:
        """Junior adjuster returns the draft estimate, loss notes, and optional documents for review.

        Args:
            assignment_id: Assignment ID.
            price_list: Price list name, e.g. TXPL8X_JUN25.
            line_items: List of line item objects with category, selector, description, quantity, unit, unit_price, and optional coverage/tag/custom.
            loss_notes: Optional list of {body, visibility} notes authored by the assignee.
            deductible: Deductible used in final value; defaults to claim.deductible.
            coverage_type: Estimate exposure coverage code; defaults to assignment.coverage_type or Dwell.
            op_percent: Overhead and profit percents, default {overhead: 10, profit: 10}.
            tax_rate: Tax rate applied to the estimate, default 0.0.
            documents: Optional list of {kind, name} documents uploaded by the assignee.

        Returns:
            The created estimate, or an errors envelope on refusal.
        """
        assignment = self.config.assignments.get(assignment_id)
        if not assignment:
            return self._err("404", "Assignment not found")
        if assignment.status not in ("assignment_received", "delivered"):
            return self._err("409", "Assignment is not in a returnable state")
        claim = self.config.claims.get(assignment.claim_id)
        if not claim:
            return self._err("404", "Claim not found")
        if not isinstance(price_list, str) or not price_list.strip():
            return self._err("400", "Invalid price list")
        ok, parsed = self._validate_line_items(line_items)
        if not ok:
            return parsed
        deductible_value = None
        if deductible is not None:
            try:
                deductible_value = float(deductible)
            except (TypeError, ValueError):
                return self._err("400", "Invalid deductible")
            if deductible_value < 0:
                return self._err("400", "Invalid deductible")
        if coverage_type is not None and coverage_type not in COVERAGE_CODES:
            return self._err("400", "Invalid coverage type")
        if tax_rate is None:
            return self._err("400", "Invalid tax rate")
        try:
            tax_rate_value = float(tax_rate)
        except (TypeError, ValueError):
            return self._err("400", "Invalid tax rate")
        if tax_rate_value < 0:
            return self._err("400", "Invalid tax rate")
        if op_percent is not None and not isinstance(op_percent, dict):
            return self._err("400", "Invalid op percent")
        op = op_percent if isinstance(op_percent, dict) else {"overhead": 10, "profit": 10}
        try:
            overhead = float(op.get("overhead", 10))
            profit = float(op.get("profit", 10))
        except (TypeError, ValueError):
            return self._err("400", "Invalid op percent")
        if overhead < 0 or profit < 0:
            return self._err("400", "Invalid op percent")
        for note in (loss_notes or []):
            if not isinstance(note, dict) or not isinstance(note.get("body"), str) or not note.get("body").strip():
                return self._err("400", "Invalid loss note")
            if note.get("visibility", "shared") not in ("internal", "shared"):
                return self._err("400", "Invalid loss note")
        for doc in (documents or []):
            if not isinstance(doc, dict) or doc.get("kind") not in DOC_KINDS or not isinstance(doc.get("name"), str) or not doc.get("name").strip():
                return self._err("400", "Invalid document")

        now = self._now()
        self.config.estimate_seq += 1
        est_id = f"est:{self.config.estimate_seq}"
        eff_deductible = float(deductible_value) if deductible_value is not None else float(claim.deductible)
        eff_coverage = coverage_type or assignment.coverage_type or "Dwell"
        ci = ClaimInfo(
            deductible=eff_deductible,
            coverage_type=eff_coverage,
            op_percent=OpPercent(overhead=overhead, profit=profit),
            tax_rate=tax_rate_value,
        )
        est = Estimate(
            id=est_id, assignment_id=assignment.id,
            estimate_number=f"E-{100 + self.config.estimate_seq}",
            version=1, price_list=price_list, claim_info=ci,
            returned_at=now, corrected_at=None,
        )
        self.config.estimates[est_id] = est
        seq = 0
        for item in parsed:
            seq += 10
            self.config.line_item_seq += 1
            li_id = f"li:{self.config.line_item_seq}"
            li = LineItem(
                id=li_id, estimate_id=est_id, sequence=seq,
                category=item["category"], selector=item["selector"],
                description=item["description"], quantity=item["quantity"],
                unit=item["unit"], unit_price=item["unit_price"],
                coverage=item["coverage"] or eff_coverage,
                tag=item["tag"], custom=item["custom"], decision="pending",
            )
            self._compute_line_columns(li, est)
            self.config.line_items[li_id] = li
            est.line_item_ids.append(li_id)
        self._recompute_estimate(est)
        assignment.estimate_id = est_id
        assignment.status = "returned"
        for note in (loss_notes or []):
            self._add_note_raw(assignment.id, assignment.assignee_id, note.get("body", ""), note.get("visibility", "shared"), now)
        for doc in (documents or []):
            self._add_document_raw(assignment.id, doc.get("kind"), doc.get("name"), assignment.assignee_id, now)
        # Run audit rules (needed for queue conditions) and persist open alerts.
        self._run_audit(est, None)
        self._apply_queue_rules(assignment, est, claim)
        return {"data": {"attributes": self._estimate_payload(est)}}

    @tool
    def submit_corrected_estimate(
        self,
        assignment_id: str,
        line_items: list,
        price_list: Optional[str] = None,
        loss_notes: Optional[list] = None,
    ) -> dict:
        """Upload a corrected estimate after review feedback.

        Args:
            assignment_id: Assignment ID.
            line_items: Corrected line item objects, same shape as submit_estimate.
            price_list: Optional replacement price list.
            loss_notes: Optional additional loss notes authored by the assignee.

        Returns:
            The corrected estimate, or an errors envelope on refusal.
        """
        assignment = self.config.assignments.get(assignment_id)
        if not assignment:
            return self._err("404", "Assignment not found")
        if assignment.status not in ("returned", "corrected"):
            return self._err("409", "Assignment is not in returned or corrected state")
        est = self.config.estimates.get(assignment.estimate_id) if assignment.estimate_id else None
        if not est:
            return self._err("404", "Estimate not found")
        if price_list is not None and (not isinstance(price_list, str) or not price_list.strip()):
            return self._err("400", "Invalid price list")
        ok, parsed = self._validate_line_items(line_items)
        if not ok:
            return parsed
        for note in (loss_notes or []):
            if not isinstance(note, dict) or not isinstance(note.get("body"), str) or not note.get("body").strip():
                return self._err("400", "Invalid loss note")
            if note.get("visibility", "shared") not in ("internal", "shared"):
                return self._err("400", "Invalid loss note")

        now = self._now()
        est.version += 1
        if price_list is not None:
            est.price_list = price_list
        old_decisions = {}
        for liid in est.line_item_ids:
            li = self.config.line_items[liid]
            key = (li.category, li.selector, li.quantity, li.unit)
            old_decisions[key] = li.decision
        for liid in est.line_item_ids:
            self.config.line_items.pop(liid, None)
        est.line_item_ids = []
        seq = 0
        for item in parsed:
            seq += 10
            key = (item["category"], item["selector"], item["quantity"], item["unit"])
            decision = old_decisions.get(key, "pending")
            self.config.line_item_seq += 1
            li_id = f"li:{self.config.line_item_seq}"
            li = LineItem(
                id=li_id, estimate_id=est.id, sequence=seq,
                category=item["category"], selector=item["selector"],
                description=item["description"], quantity=item["quantity"],
                unit=item["unit"], unit_price=item["unit_price"],
                coverage=item["coverage"] or est.claim_info.coverage_type,
                tag=item["tag"], custom=item["custom"], decision=decision,
            )
            self._compute_line_columns(li, est)
            self.config.line_items[li_id] = li
            est.line_item_ids.append(li_id)
        self._recompute_estimate(est)
        est.corrected_at = now
        assignment.status = "corrected"
        assignment.review_status = "not_in_review"
        for note in (loss_notes or []):
            self._add_note_raw(assignment.id, assignment.assignee_id, note.get("body", ""), note.get("visibility", "shared"), now)
        return {"data": {"attributes": self._estimate_payload(est)}}

    @tool
    def get_estimate(self, estimate_id: str, fields: Optional[str] = None) -> dict:
        """Read an estimate with line items, totals, and trades.

        Args:
            estimate_id: Estimate ID.
            fields: Optional comma-separated attribute subset.

        Returns:
            The estimate, or a 404 errors envelope.
        """
        est = self.config.estimates.get(estimate_id)
        if not est:
            return self._err("404", "Estimate not found")
        return {"data": {"attributes": self._estimate_payload(est, fields)}}

    @tool
    def add_line_item(
        self,
        estimate_id: str,
        category: str,
        selector: str,
        description: str,
        quantity: float,
        unit: str,
        unit_price: Optional[float] = None,
        coverage: Optional[str] = None,
        custom: bool = False,
    ) -> dict:
        """Add a revised line item to a returned or corrected estimate before the next corrected upload.

        Args:
            estimate_id: Estimate ID.
            category: X12 trade code.
            selector: Xactimate Cat/Sel code.
            description: Scope description.
            quantity: Quantity.
            unit: Unit of measure.
            unit_price: Unit price; defaults to reference price when omitted.
            coverage: Optional X12 coverage code.
            custom: True for custom items not in the price list.

        Returns:
            The created line item, or an errors envelope.
        """
        est = self.config.estimates.get(estimate_id)
        if not est:
            return self._err("404", "Estimate not found")
        assignment = self.config.assignments.get(est.assignment_id)
        if not assignment or assignment.status not in ("returned", "corrected"):
            return self._err("409", "Estimate is not editable")
        ok, item = self._parse_line_item({
            "category": category, "selector": selector, "description": description,
            "quantity": quantity, "unit": unit, "unit_price": unit_price,
            "coverage": coverage, "custom": custom,
        })
        if not ok:
            return item
        max_seq = max((self.config.line_items[i].sequence for i in est.line_item_ids), default=0)
        self.config.line_item_seq += 1
        li_id = f"li:{self.config.line_item_seq}"
        li = LineItem(
            id=li_id, estimate_id=est.id, sequence=max_seq + 10,
            category=item["category"], selector=item["selector"],
            description=item["description"], quantity=item["quantity"],
            unit=item["unit"], unit_price=item["unit_price"],
            coverage=item["coverage"] or est.claim_info.coverage_type,
            tag=item["tag"], custom=item["custom"], decision="pending",
        )
        self._compute_line_columns(li, est)
        self.config.line_items[li_id] = li
        est.line_item_ids.append(li_id)
        self._recompute_estimate(est)
        return {"data": {"attributes": self._line_payload(li)}}

    @tool
    def update_line_item(
        self,
        line_item_id: str,
        quantity: Optional[float] = None,
        unit: Optional[str] = None,
        unit_price: Optional[float] = None,
        coverage: Optional[str] = None,
        tag: Optional[list] = None,
        description: Optional[str] = None,
    ) -> dict:
        """Edit quantity, unit, price, coverage, tag, or description of an existing line item.

        Args:
            line_item_id: Line item ID.
            quantity: New quantity.
            unit: New unit.
            unit_price: New unit price.
            coverage: New X12 coverage mapping.
            tag: Replacement tag set.
            description: New description.

        Returns:
            The updated line item, or an errors envelope.
        """
        li = self.config.line_items.get(line_item_id)
        if not li:
            return self._err("404", "Line item not found")
        if all(v is None for v in (quantity, unit, unit_price, coverage, tag, description)):
            return self._err("400", "At least one update field is required")
        est = self.config.estimates.get(li.estimate_id)
        if not est:
            return self._err("404", "Estimate not found")
        new_quantity = li.quantity
        new_unit = li.unit
        new_unit_price = li.unit_price
        new_coverage = li.coverage
        new_tag = list(li.tag)
        new_description = li.description
        if quantity is not None:
            try:
                q = float(quantity)
            except (TypeError, ValueError):
                return self._err("400", "Invalid value for line item")
            if q <= 0:
                return self._err("400", "Invalid value for line item")
            new_quantity = q
        if unit is not None:
            if unit not in UNITS:
                return self._err("400", "Invalid value for line item")
            new_unit = unit
        if unit_price is not None:
            try:
                p = float(unit_price)
            except (TypeError, ValueError):
                return self._err("400", "Invalid value for line item")
            if p < 0:
                return self._err("400", "Invalid value for line item")
            new_unit_price = p
        if coverage is not None:
            if coverage not in COVERAGE_CODES:
                return self._err("400", "Invalid value for line item")
            new_coverage = coverage
        if tag is not None:
            if not isinstance(tag, list) or not all(isinstance(t, str) for t in tag):
                return self._err("400", "Invalid value for line item")
            new_tag = list(tag)
        if description is not None:
            if not isinstance(description, str) or not description.strip():
                return self._err("400", "Invalid value for line item")
            new_description = description
        li.quantity = new_quantity
        li.unit = new_unit
        li.unit_price = new_unit_price
        li.coverage = new_coverage
        li.tag = new_tag
        li.description = new_description
        self._compute_line_columns(li, est)
        self._recompute_estimate(est)
        return {"data": {"attributes": self._line_payload(li)}}

    @tool
    def remove_line_item(self, line_item_id: str) -> dict:
        """Delete a line item from the estimate.

        Args:
            line_item_id: Line item ID.

        Returns:
            The removal summary, or an errors envelope.
        """
        li = self.config.line_items.get(line_item_id)
        if not li:
            return self._err("404", "Line item not found")
        est = self.config.estimates.get(li.estimate_id)
        if not est:
            return self._err("404", "Estimate not found")
        assignment = self.config.assignments.get(est.assignment_id)
        if li.decision != "pending" and assignment and assignment.review_status in ("not_yet_reviewed", "review_pending", "review_accepted"):
            return self._err("409", "Line item already decisioned in an active review")
        self.config.line_items.pop(line_item_id)
        est.line_item_ids = [i for i in est.line_item_ids if i != line_item_id]
        self._recompute_estimate(est)
        remaining = sum(self.config.line_items[i].total for i in est.line_item_ids)
        return {
            "data": {
                "attributes": {
                    "estimateId": est.id,
                    "removedLineItemId": line_item_id,
                    "remainingTotal": self._money(remaining),
                }
            }
        }

    @tool
    def add_loss_note(self, assignment_id: str, body: str, visibility: str = "internal") -> dict:
        """Append a loss note to an assignment.

        Args:
            assignment_id: Assignment ID.
            body: Note text.
            visibility: internal or shared.

        Returns:
            The created loss note, or an errors envelope.
        """
        assignment = self.config.assignments.get(assignment_id)
        if not assignment:
            return self._err("404", "Assignment not found")
        if not isinstance(body, str) or not body.strip():
            return self._err("400", "Note body is required")
        if visibility not in ("internal", "shared"):
            return self._err("400", "Invalid visibility")
        now = self._now()
        note = self._add_note_raw(assignment.id, self.config.current_user_id, body, visibility, now)
        return {"data": {"attributes": self._note_payload(note)}}

    @tool
    def list_loss_notes(self, assignment_id: str, visibility: Optional[str] = None) -> dict:
        """List loss notes for an assignment, optionally filtered by visibility.

        Args:
            assignment_id: Assignment ID.
            visibility: Filter by internal or shared.

        Returns:
            A simple data list of loss notes.
        """
        assignment = self.config.assignments.get(assignment_id)
        if not assignment:
            return self._err("404", "Assignment not found")
        notes = [n for n in self._assignment_notes(assignment.id) if visibility is None or n.visibility == visibility]
        return {"data": [{"attributes": self._note_payload(n)} for n in notes]}

    @tool
    def attach_document(self, assignment_id: str, kind: str, name: str) -> dict:
        """Upload a photo, report, sketch, or invoice for the desk audit.

        Args:
            assignment_id: Assignment ID.
            kind: photo, report, sketch, or invoice.
            name: File or display name.

        Returns:
            The created document, or an errors envelope.
        """
        assignment = self.config.assignments.get(assignment_id)
        if not assignment:
            return self._err("404", "Assignment not found")
        if kind not in DOC_KINDS:
            return self._err("400", "Invalid document kind")
        if not isinstance(name, str) or not name.strip():
            return self._err("400", "Invalid document name")
        now = self._now()
        doc = self._add_document_raw(assignment.id, kind, name, self.config.current_user_id, now)
        return {"data": {"attributes": self._doc_payload(doc)}}

    # ------------------------------------------------------------------ #
    # Audit tools
    # ------------------------------------------------------------------ #
    @tool
    def run_estimate_audit(self, estimate_id: str, rules: Optional[list] = None) -> dict:
        """Run XactXpert-style audit rules against an estimate and return open audit alerts.

        Args:
            estimate_id: Estimate ID.
            rules: Optional subset of rule names to run; when omitted, all applicable rules run.

        Returns:
            The grounded XactXpert-style alert body, or a 404 errors envelope.
        """
        est = self.config.estimates.get(estimate_id)
        if not est:
            return self._err("404", "Estimate not found")
        if rules is not None:
            if not isinstance(rules, list) or any(r not in AUDIT_RULES for r in rules):
                return self._err("400", "Unknown audit rule")
        alerts = self._run_audit(est, list(rules) if rules is not None else None)
        now = self.config.current_time
        return {
            "data": {"attributes": {"estimateId": est.id, "ruleRunAt": now}},
            "alerts": [self._alert_payload(a) for a in alerts],
        }

    @tool
    def list_audit_alerts(
        self,
        estimate_id: Optional[str] = None,
        status: Optional[str] = None,
        severity: Optional[str] = None,
    ) -> dict:
        """List audit alerts for an estimate, optionally filtered by status or severity.

        Args:
            estimate_id: Optional estimate filter.
            status: Optional status filter.
            severity: Optional severity filter.

        Returns:
            A collection envelope with alert data and meta.
        """
        alerts = [
            a for a in self.config.audit_alerts.values()
            if (estimate_id is None or a.estimate_id == estimate_id)
            and (status is None or a.status == status)
            and (severity is None or a.severity == severity)
        ]
        alerts.sort(key=lambda a: self._id_number(a.id))
        return {
            "data": [self._alert_payload(a) for a in alerts],
            "meta": {"total": len(alerts), "offset": 0, "limit": 100},
        }

    # ------------------------------------------------------------------ #
    # Review & coaching tools
    # ------------------------------------------------------------------ #
    @tool
    def accept_review(self, assignment_id: str, note: Optional[str] = None) -> dict:
        """Reviewer accepts an assigned review before approving or rejecting items.

        Args:
            assignment_id: Assignment ID.
            note: Optional acceptance note returned in the response.

        Returns:
            The accepted review, or a 409 errors envelope.
        """
        assignment = self.config.assignments.get(assignment_id)
        if not assignment:
            return self._err("404", "Assignment not found")
        if self.config.current_user_id != assignment.reviewer_id or assignment.review_status != "review_pending":
            return self._err("409", "Review not assigned to this reviewer or not review_pending")
        review = self._current_review(assignment.id)
        now = self._now()
        assignment.review_status = "review_accepted"
        if review:
            review.status = "review_accepted"
            review.accepted_at = now
            review.reviewer_id = assignment.reviewer_id
        return {
            "data": {
                "attributes": {
                    "id": review.id if review else None,
                    "assignmentId": assignment.id,
                    "reviewStatus": "review_accepted",
                    "acceptedAt": now,
                    "reviewerId": assignment.reviewer_id,
                    "note": note,
                }
            }
        }

    @tool
    def approve_item(self, assignment_id: str, item_ids: list) -> dict:
        """Approve checked line items or documents during review.

        Args:
            assignment_id: Assignment ID.
            item_ids: Line item and/or document IDs to approve.

        Returns:
            The item decisions, or an errors envelope.
        """
        assignment = self.config.assignments.get(assignment_id)
        if not assignment:
            return self._err("404", "Assignment not found")
        if self.config.current_user_id != assignment.reviewer_id or assignment.review_status != "review_accepted":
            return self._err("409", "Review is not accepted")
        if not isinstance(item_ids, list) or not item_ids:
            return self._err("400", "No items supplied")
        reviewable = []
        for iid in item_ids:
            li = self.config.line_items.get(iid)
            doc = self.config.documents.get(iid)
            if li:
                est = self.config.estimates.get(li.estimate_id)
                if not est or est.assignment_id != assignment.id:
                    return self._err("400", "Item not reviewable")
                reviewable.append((li, "line_item"))
            elif doc:
                if doc.assignment_id != assignment.id:
                    return self._err("400", "Item not reviewable")
                reviewable.append((doc, "document"))
            else:
                return self._err("400", "Item not reviewable")
        results = []
        for obj, typ in reviewable:
            obj.decision = "approved"
            results.append({"id": obj.id, "type": typ, "decision": "approved"})
        return {"data": {"attributes": {"assignmentId": assignment.id, "itemDecisions": results}}}

    @tool
    def reject_item(self, assignment_id: str, item_ids: list, reason: Optional[str] = None) -> dict:
        """Reject checked line items or documents; every rejected item must be explained.

        Args:
            assignment_id: Assignment ID.
            item_ids: Line item and/or document IDs to reject.
            reason: Optional rejection explanation satisfying the explanation requirement for all supplied item_ids.

        Returns:
            The item decisions, or a 422 errors envelope when an item lacks explanation.
        """
        assignment = self.config.assignments.get(assignment_id)
        if not assignment:
            return self._err("404", "Assignment not found")
        if self.config.current_user_id != assignment.reviewer_id or assignment.review_status != "review_accepted":
            return self._err("409", "Review is not accepted")
        if not isinstance(item_ids, list) or not item_ids:
            return self._err("400", "No items supplied")
        reviewable = []
        for iid in item_ids:
            li = self.config.line_items.get(iid)
            doc = self.config.documents.get(iid)
            if li:
                est = self.config.estimates.get(li.estimate_id)
                if not est or est.assignment_id != assignment.id:
                    return self._err("400", "Item not reviewable")
                reviewable.append((iid, "line_item"))
            elif doc:
                if doc.assignment_id != assignment.id:
                    return self._err("400", "Item not reviewable")
                reviewable.append((iid, "document"))
            else:
                return self._err("400", "Item not reviewable")
        if reason is not None and not isinstance(reason, str):
            return self._err("400", "Invalid reason")
        has_reason = bool(reason and str(reason).strip())
        review = self._current_review(assignment.id)
        review_id = review.id if review else None
        for iid, typ in reviewable:
            has_annotation = any(
                a.review_id == review_id and a.target_type == typ and a.target_id == iid
                for a in self.config.annotations.values()
            )
            if not has_reason and not has_annotation:
                return self._err("422", "Rejected items must have a reason or a referencing coaching annotation")
        for iid, typ in reviewable:
            if typ == "line_item":
                self.config.line_items[iid].decision = "rejected"
            else:
                self.config.documents[iid].decision = "rejected"
            if has_reason:
                self.config.rejection_reasons[iid] = str(reason).strip()
        results = [{"id": iid, "type": typ, "decision": "rejected"} for iid, typ in reviewable]
        return {"data": {"attributes": {"assignmentId": assignment.id, "itemDecisions": results}}}

    @tool
    def add_coaching_annotation(
        self,
        assignment_id: str,
        target_type: str,
        target_id: Optional[str] = None,
        category: Optional[str] = None,
        severity: Optional[str] = None,
        body: Optional[str] = None,
        reference: Optional[dict] = None,
    ) -> dict:
        """Post reviewer coaching feedback targeted at a line item, document, estimate, or loss note.

        Args:
            assignment_id: Assignment ID.
            target_type: line_item, document, estimate, or loss_note.
            target_id: Target ID; omit when target_type is estimate.
            category: coverage_gap, scoping_gap, pricing, documentation, or coaching_tip.
            severity: info, warning, or blocker.
            body: Coaching text.
            reference: Optional code citation or policy coverage reference.

        Returns:
            The created coaching annotation, or an errors envelope.
        """
        assignment = self.config.assignments.get(assignment_id)
        if not assignment:
            return self._err("404", "Assignment not found")
        if self.config.current_user_id != assignment.reviewer_id or assignment.review_status != "review_accepted":
            return self._err("409", "Review is not accepted")
        if target_type not in TARGET_TYPES:
            return self._err("400", "Unknown target")
        if category not in ANNOTATION_CATEGORIES:
            return self._err("400", "Invalid category")
        if severity not in SEVERITIES:
            return self._err("400", "Invalid severity")
        if not isinstance(body, str) or not body.strip():
            return self._err("422", "Coaching annotation body is required")
        if reference is not None:
            if not isinstance(reference, dict) or not all(
                isinstance(k, str) and isinstance(v, str) for k, v in reference.items()
            ):
                return self._err("400", "Invalid reference")
        if target_type == "estimate":
            target_id = None
            if not assignment.estimate_id or assignment.estimate_id not in self.config.estimates:
                return self._err("400", "Unknown target")
        elif target_type == "line_item":
            li = self.config.line_items.get(target_id or "")
            if not li:
                return self._err("400", "Unknown target")
            est = self.config.estimates.get(li.estimate_id)
            if not est or est.assignment_id != assignment.id:
                return self._err("400", "Unknown target")
        elif target_type == "document":
            doc = self.config.documents.get(target_id or "")
            if not doc or doc.assignment_id != assignment.id:
                return self._err("400", "Unknown target")
        elif target_type == "loss_note":
            note = self.config.loss_notes.get(target_id or "")
            if not note or note.assignment_id != assignment.id:
                return self._err("400", "Unknown target")
        review = self._current_review(assignment.id)
        if not review:
            return self._err("409", "No active review")
        now = self._now()
        self.config.annotation_seq += 1
        aid = f"ca:{self.config.annotation_seq}"
        ann = CoachingAnnotation(
            id=aid, review_id=review.id, author_id=self.config.current_user_id,
            created_at=now, updated_at=now, target_type=target_type, target_id=target_id,
            category=category, severity=severity, body=body,
            reference=reference, status="open",
        )
        self.config.annotations[aid] = ann
        return {"data": {"attributes": self._annotation_payload(ann)}}

    @tool
    def list_review_annotations(
        self,
        assignment_id: str,
        category: Optional[str] = None,
        status: Optional[str] = None,
    ) -> dict:
        """List coaching annotations on an assignment, optionally filtered by category or status.

        Args:
            assignment_id: Assignment ID.
            category: Optional category filter.
            status: Optional status filter.

        Returns:
            A simple data list of annotations.
        """
        assignment = self.config.assignments.get(assignment_id)
        if not assignment:
            return self._err("404", "Assignment not found")
        review_ids = {r.id for r in self.config.reviews.values() if r.assignment_id == assignment.id}
        anns = [
            a for a in self.config.annotations.values()
            if a.review_id in review_ids
            and (category is None or a.category == category)
            and (status is None or a.status == status)
        ]
        anns.sort(key=lambda a: self._id_number(a.id))
        return {"data": [{"attributes": self._annotation_payload(a)} for a in anns]}

    @tool
    def update_annotation_status(self, annotation_id: str, status: str, reply: Optional[str] = None) -> dict:
        """Advance a coaching annotation from open to addressed, then to resolved.

        Args:
            annotation_id: Annotation ID.
            status: Target status: addressed or resolved.
            reply: Adjuster reply; required when moving to addressed.

        Returns:
            The updated annotation summary, or a 409 errors envelope.
        """
        ann = self.config.annotations.get(annotation_id)
        if not ann:
            return self._err("404", "Annotation not found")
        review = self.config.reviews.get(ann.review_id)
        assignment = self.config.assignments.get(review.assignment_id) if review else None
        if not assignment:
            return self._err("404", "Assignment not found")
        if status == "addressed":
            if self.config.current_user_id != assignment.assignee_id:
                return self._err("409", "Invalid annotation status transition")
            if ann.status != "open":
                return self._err("409", "Invalid annotation status transition")
            if not isinstance(reply, str) or not reply.strip():
                return self._err("409", "Invalid annotation status transition")
            ann.status = "addressed"
            ann.reply = str(reply).strip()
        elif status == "resolved":
            if self.config.current_user_id != assignment.reviewer_id:
                return self._err("409", "Invalid annotation status transition")
            if ann.status != "addressed":
                return self._err("409", "Invalid annotation status transition")
            ann.status = "resolved"
        else:
            return self._err("409", "Invalid annotation status transition")
        ann.updated_at = self._now()
        return {
            "data": {
                "attributes": {
                    "id": ann.id,
                    "status": ann.status,
                    "updatedAt": ann.updated_at,
                    "reply": ann.reply,
                }
            }
        }

    @tool
    def complete_review(
        self,
        assignment_id: str,
        outcome: str,
        note: Optional[str] = None,
        notify_assignee: bool = True,
    ) -> dict:
        """Complete the review with an outcome of reviewed, reviewed with exceptions, or rejected.

        Args:
            assignment_id: Assignment ID.
            outcome: reviewed, reviewed_with_exceptions, or rejected.
            note: Optional completion note.
            notify_assignee: Whether to notify the assignee by XactNet address.

        Returns:
            The complete-review payload, or a 422 errors envelope when rejected items lack explanation.
        """
        assignment = self.config.assignments.get(assignment_id)
        if not assignment:
            return self._err("404", "Assignment not found")
        if self.config.current_user_id != assignment.reviewer_id or assignment.review_status != "review_accepted":
            return self._err("409", "Review is not accepted")
        if outcome not in ("reviewed", "reviewed_with_exceptions", "rejected"):
            return self._err("400", "Invalid outcome")
        review = self._current_review(assignment.id)
        if not review:
            return self._err("409", "No active review")
        rejected = []
        est = self.config.estimates.get(assignment.estimate_id) if assignment.estimate_id else None
        if est:
            for liid in est.line_item_ids:
                li = self.config.line_items[liid]
                if li.decision == "rejected":
                    rejected.append(liid)
        for doc in self.config.documents.values():
            if doc.assignment_id == assignment.id and doc.decision == "rejected":
                rejected.append(doc.id)
        for iid in rejected:
            has_reason = bool(self.config.rejection_reasons.get(iid, "").strip())
            has_annotation = any(
                a.review_id == review.id and a.target_type in ("line_item", "document") and a.target_id == iid
                for a in self.config.annotations.values()
            )
            if not has_reason and not has_annotation:
                return self._err("422", "Rejected items must have a reason or a referencing coaching annotation")
        now = self._now()
        status_map = {
            "reviewed": "estimate_review_complete",
            "reviewed_with_exceptions": "estimate_review_complete_with_exceptions",
            "rejected": "estimate_rejected",
        }
        new_status = status_map[outcome]
        assignment.review_status = new_status
        review.status = new_status
        review.outcome = outcome
        review.completed_at = now
        notified = []
        if notify_assignee:
            notified.append(assignment.assignee_id)
            self._add_notification(assignment.id, assignment.assignee_id, f"Review completed: {outcome}", now)
        open_anns = sum(1 for a in self.config.annotations.values() if a.review_id == review.id and a.status == "open")
        return {
            "data": {
                "attributes": {
                    "id": review.id,
                    "assignmentId": assignment.id,
                    "outcome": outcome,
                    "reviewStatus": new_status,
                    "completedAt": now,
                    "note": note,
                    "notifiedAssignees": notified,
                    "openAnnotations": open_anns,
                    "rejectedItems": len(rejected),
                }
            }
        }

    # ------------------------------------------------------------------ #
    # Administration & lifecycle tools
    # ------------------------------------------------------------------ #
    @tool
    def create_queue_rule(
        self,
        name: str,
        conditions: dict,
        priority: Optional[str] = None,
        auto_assign_reviewer_id: Optional[str] = None,
        client_approval: str = "manual",
    ) -> dict:
        """Define an Estimate Review Queue rule used on future estimate submissions.

        Args:
            name: Rule name.
            conditions: Condition map described in the QueueRule entity.
            priority: none, 1, or 2.
            auto_assign_reviewer_id: Optional reviewer to auto-assign.
            client_approval: manual or auto_approve.

        Returns:
            The created queue rule, or a 400 errors envelope.
        """
        if not isinstance(name, str) or not name.strip():
            return self._err("400", "Queue rule must have a name")
        if not isinstance(conditions, dict) or not conditions:
            return self._err("400", "Queue rule must have at least one condition")
        if priority not in (None, "none", "1", "2"):
            return self._err("400", "Invalid priority")
        if client_approval not in ("manual", "auto_approve"):
            return self._err("400", "Invalid client approval")
        ok, parsed = self._validate_queue_conditions(conditions)
        if not ok:
            return parsed
        if auto_assign_reviewer_id is not None:
            reviewer = self.config.users.get(auto_assign_reviewer_id)
            if not reviewer or reviewer.role != "reviewer":
                return self._err("400", "Auto-assign reviewer must have Estimate Reviewer rights")

        parts = []
        if parsed.peril is not None:
            parts.append(f"peril {parsed.peril}")
        if parsed.coverage_type is not None:
            parts.append(f"coverage {parsed.coverage_type}")
        if parsed.cat_code is not None:
            parts.append(f"cat code {parsed.cat_code}")
        if parsed.desk_adjuster is not None:
            parts.append(f"desk adjuster {parsed.desk_adjuster}")
        if parsed.min_trades is not None:
            parts.append(f"{parsed.min_trades}+ trades")
        if parsed.estimate_value_min is not None:
            parts.append(f"value >= {parsed.estimate_value_min}")
        if parsed.estimate_value_max is not None:
            parts.append(f"value <= {parsed.estimate_value_max}")
        if parsed.op_required:
            parts.append("O&P required")
        if parsed.audit_violation_count_min is not None:
            parts.append(f"{parsed.audit_violation_count_min}+ audit violations")
        if parsed.price_list_deviation:
            parts.append("price-list deviation")
        if parsed.percentage_to_queue is not None:
            parts.append(f"{parsed.percentage_to_queue}% to queue")
        if parsed.random_1_of_n is not None:
            parts.append(f"1 of {parsed.random_1_of_n}")
        description = f"Queue estimates matching {', '.join(parts)}." if parts else f"Queue estimates matching {name}."

        self.config.queue_rule_seq += 1
        qid = f"qr:{self.config.queue_rule_seq}"
        rule = QueueRule(
            id=qid, name=name, description=description,
            priority=priority or "none", conditions=parsed,
            auto_assign_reviewer_id=auto_assign_reviewer_id, client_approval=client_approval,
        )
        self.config.queue_rules[qid] = rule
        return {"data": {"attributes": self._queue_rule_payload(rule)}}

    @tool
    def update_assignment_status(
        self,
        assignment_id: str,
        status: str,
        note: Optional[str] = None,
    ) -> dict:
        """Record lifecycle and recovery statuses such as file closed, file reopened, cancel, or workflow denial status.

        Args:
            assignment_id: Assignment ID.
            status: file_closed, file_reopened, covered_loss, partial_denial, denied, or cancelled.
            note: Optional note returned in the response.

        Returns:
            The updated assignment state, or a 409 errors envelope.
        """
        assignment = self.config.assignments.get(assignment_id)
        if not assignment:
            return self._err("404", "Assignment not found")
        terminal_review = ("estimate_review_complete", "estimate_review_complete_with_exceptions", "estimate_rejected")
        if status == "file_closed":
            if assignment.review_status not in terminal_review:
                return self._err("409", "Invalid assignment status transition")
            assignment.status = "file_closed"
        elif status == "file_reopened":
            if assignment.status != "file_closed":
                return self._err("409", "Invalid assignment status transition")
            assignment.status = "file_reopened"
        elif status == "cancelled":
            if assignment.status in ("file_closed", "cancelled", "rejected"):
                return self._err("409", "Invalid assignment status transition")
            assignment.status = "cancelled"
        elif status in ("covered_loss", "partial_denial", "denied"):
            assignment.workflow_status = status
        else:
            return self._err("400", "Invalid status")
        return {
            "data": {
                "attributes": {
                    "id": assignment.id,
                    "status": assignment.status,
                    "workflowStatus": assignment.workflow_status,
                    "reviewStatus": assignment.review_status,
                    "note": note,
                }
            }
        }


TOOL_CLASS = ClaimsEstimateReviewWorkspace
