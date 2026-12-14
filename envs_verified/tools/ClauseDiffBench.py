"""ClauseDiffBench — regulatory and environmental counsel console.

Willamette Basin Water Authority & Environmental Compliance Counsel, Salem, Oregon.
Case MON-2026-0824: two-stage regulatory index, structural renumbering-aware clause
diffing, statutory deadline computation, and numbered compliance stipulations.
"""

from __future__ import annotations

import re
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Annotated, Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool


# ---------------------------------------------------------------------------
# Constants / helpers
# ---------------------------------------------------------------------------

LOCAL_TZ = timezone(timedelta(hours=-7))  # America/Los_Angeles, PDT for the case window
MATCHER_VERSION = "structural-v1"
RULESET_VERSION = "2026.1"
CALENDAR_VERSION = "2026"
MG_PER_L_IN_UG = Decimal("1000")


def _parse_instant(value: str) -> datetime:
    """Parse an ISO 8601 instant, requiring an explicit offset."""
    text = value.strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    dt = datetime.fromisoformat(text)
    if dt.tzinfo is None:
        raise ValueError("instant must carry an explicit UTC offset such as -07:00")
    return dt


def _require_date(value: str, field: str) -> str:
    """Parse a strict YYYY-MM-DD calendar date and require exact serialization."""
    parsed = datetime.strptime(value.strip(), "%Y-%m-%d").date()
    if parsed.isoformat() != value.strip():
        raise ValueError(f"{field} must be a YYYY-MM-DD calendar date")
    return parsed.isoformat()


def _two_dp(value: Decimal) -> Decimal:
    return value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _num_out(value: Decimal) -> float:
    return float(_two_dp(value))


_ASSESSMENT_KEYS = (
    "assessment_id",
    "version",
    "case_ref",
    "projected_concentration",
    "unit",
    "projected_arrival",
)


def _assessment_model(ref: dict) -> "AssessmentRef":
    """Build the stored assessment ref, ignoring unrelated peer fields."""
    return AssessmentRef(**{k: ref[k] for k in _ASSESSMENT_KEYS})


# ---------------------------------------------------------------------------
# Shared sub-models
# ---------------------------------------------------------------------------


class SectionRef(BaseModel):
    doc_id: str
    section_id: str
    effective_date: str


class ThresholdValue(BaseModel):
    value: float
    unit: Literal["ug/L", "mg/L"]
    display: str


class Paragraph(BaseModel):
    label: str
    text: str


class RegulatoryDocument(BaseModel):
    doc_id: str
    citation: str
    title: str
    doc_type: Literal[
        "consent_decree", "supplemental_order", "administrative_rule", "statute"
    ]
    issuing_authority: Literal["OR-DEQ", "US-EPA", "court"]
    jurisdiction: Literal["OR", "US-EPA", "US-FED"]
    effective_date: str
    docket_number: Optional[str] = None
    supersedes: List[SectionRef] = Field(default_factory=list)
    superseded_by: List[SectionRef] = Field(default_factory=list)
    amends: List[SectionRef] = Field(default_factory=list)
    source_note: str
    subject_terms: List[str] = Field(default_factory=list)


class RegulationSection(BaseModel):
    doc_id: str
    section_id: str
    citation: str
    heading: str
    body: List[Paragraph]
    ordinal: int
    effective_date: str
    source_note: str
    supersedes: List[SectionRef] = Field(default_factory=list)
    superseded_by: List[SectionRef] = Field(default_factory=list)
    amends: List[SectionRef] = Field(default_factory=list)
    threshold: Optional[ThresholdValue] = None
    comparison_operator: Optional[Literal[">", ">="]] = None
    obligation_codes: List[str] = Field(default_factory=list)


class ContractClause(BaseModel):
    clause_label: str
    heading: str
    text: str


class ContractDocument(BaseModel):
    contract_id: str
    version: int
    counterparty: str
    title: str
    effective_date: str
    currency: str
    clauses: List[ContractClause]


class DiffSide(BaseModel):
    ref_type: Literal["regulation_document", "contract_version"]
    doc_id: Optional[str] = None
    contract_id: Optional[str] = None
    version: Optional[int] = None


class OperandChange(BaseModel):
    kind: Literal["numeric", "duration", "unit", "text"]
    left: str
    right: str


class DiffRow(BaseModel):
    outcome: Literal["unchanged_renumbered", "modified", "added", "removed"]
    left_label: Optional[str] = None
    right_label: Optional[str] = None
    similarity: float
    operand_changes: List[OperandChange] = Field(default_factory=list)
    note: Optional[str] = None


class AmbiguousPairing(BaseModel):
    left_label: str
    candidate_right_labels: List[str]
    reason: str


class ClauseDiffReport(BaseModel):
    diff_id: str
    left: DiffSide
    right: DiffSide
    baseline: Literal["left", "right"]
    matcher_version: str
    similarity_threshold: float
    rows: List[DiffRow]
    ambiguous: List[AmbiguousPairing] = Field(default_factory=list)
    created_at: str


class DeadlineTrigger(BaseModel):
    instant: str
    event_type: str


class DeadlineDuration(BaseModel):
    value: int
    unit: Literal["hours", "days"]


class DeadlineAdjustment(BaseModel):
    applied: bool
    reason: Optional[str] = None
    holiday_code: Optional[str] = None
    rolled_to: Optional[str] = None


class HolidayHit(BaseModel):
    code: str
    name: str
    date: str
    observed_date: Optional[str] = None


class LegalDeadline(BaseModel):
    deadline_id: str
    trigger: DeadlineTrigger
    duration: DeadlineDuration
    jurisdiction: Literal["OR", "US-FED", "US-EPA"]
    ruleset_version: str
    calendar_version: str
    raw_due_instant: str
    final_due_instant: str
    day_of_week: str
    adjustment: DeadlineAdjustment
    holiday_hits: List[HolidayHit] = Field(default_factory=list)
    next_business_day: str
    rules_applied: List[str] = Field(default_factory=list)
    citing_section: Optional[str] = None
    created_at: str


class StatutoryCalendarEntry(BaseModel):
    jurisdiction: Literal["OR", "US-FED"]
    year: int
    code: str
    name: str
    date: str
    observed_date: Optional[str] = None
    legal_basis: str


class AssessmentRef(BaseModel):
    assessment_id: str
    version: int
    case_ref: str
    projected_concentration: float
    unit: Literal["ug/L", "mg/L"]
    projected_arrival: str


class ControllingRef(BaseModel):
    doc_id: str
    section_id: str
    citation: str
    effective_date: str


class SupersededComparison(BaseModel):
    doc_id: str
    section_id: str
    citation: str
    threshold: ThresholdValue
    effective_date: str


class ComplianceStipulation(BaseModel):
    stipulation_id: str
    version: int
    status: Literal["draft", "final", "superseded"]
    case_ref: str
    assessment_ref: AssessmentRef
    controlling: ControllingRef
    superseded_comparison: Optional[SupersededComparison] = None
    diff_ref: Optional[str] = None
    deadline_ref: Optional[str] = None
    threshold: ThresholdValue
    measured: ThresholdValue
    comparison_operator: Literal[">", ">="]
    exceedance: bool
    obligations: List[str] = Field(default_factory=list)
    rationale: str
    supersedes_stipulation_id: Optional[str] = None
    superseded_by_stipulation_id: Optional[str] = None
    supersession_reason: Optional[str] = None
    created_at: str
    finalized_at: Optional[str] = None


# ---------------------------------------------------------------------------
# Main model
# ---------------------------------------------------------------------------


class MainModel(BaseModel):
    current_time: str = "2026-08-24T15:00:00+00:00"
    regulatory_documents: Dict[str, RegulatoryDocument] = Field(
        default_factory=lambda: _opening_documents()
    )
    regulation_sections: Dict[str, RegulationSection] = Field(
        default_factory=lambda: _opening_sections()
    )
    contract_documents: Dict[str, ContractDocument] = Field(
        default_factory=lambda: _opening_contracts()
    )
    clause_diff_reports: Dict[str, ClauseDiffReport] = Field(default_factory=dict)
    legal_deadlines: Dict[str, LegalDeadline] = Field(default_factory=dict)
    compliance_stipulations: Dict[str, ComplianceStipulation] = Field(default_factory=dict)
    statutory_calendar: List[StatutoryCalendarEntry] = Field(
        default_factory=lambda: _opening_calendar()
    )
    diff_seq: int = 0
    deadline_seq: int = 0
    stipulation_seq: int = 0


# ---------------------------------------------------------------------------
# Fixtures / opening world
# ---------------------------------------------------------------------------

_DEC_SOURCE = (
    "Scenario-local consent decree; section 4.2 superseded by SUPP-2026-OR-04 "
    "section 5.1 effective 2026-07-01."
)
_SUPP_SOURCE = (
    "Scenario-local supplemental order; supersedes section 4.2 of DEC-2024-OR-11."
)

_BYPASS_HEADING = "Intake Bypass and DEQ Notification"


def _threshold(value: str) -> ThresholdValue:
    dec = Decimal(value)
    return ThresholdValue(value=_num_out(dec), unit="ug/L", display=f"{_two_dp(dec)} ug/L")


def _clause_body(threshold_display: str, operator_word: str) -> List[Paragraph]:
    return [
        Paragraph(
            label="(a)",
            text=(
                "If the projected 1,4-dioxane concentration at any municipal intake "
                f"{operator_word} {threshold_display}, the permittee shall engage intake "
                "bypass at that intake and submit a written notice to DEQ within 24 hours "
                "of the determination."
            ),
        ),
        Paragraph(
            label="(b)",
            text=(
                "The 24-hour notice period is computed from the determination instant "
                "under the time-computation rules of the forum; the notice shall cite the "
                "controlling section and the supporting intake projection."
            ),
        ),
        Paragraph(
            label="(c)",
            text=(
                "Bypass shall remain engaged until a confirmation sample demonstrates that "
                "the intake concentration has cleared the applicable threshold."
            ),
        ),
    ]


def _opening_documents() -> Dict[str, RegulatoryDocument]:
    dec = RegulatoryDocument(
        doc_id="DEC-2024-OR-11",
        citation="DEC-2024-OR-11",
        title="2024 Consent Decree, Willamette Basin Water Authority",
        doc_type="consent_decree",
        issuing_authority="court",
        jurisdiction="OR",
        effective_date="2024-01-01",
        docket_number="OR-DEQ-2024-CV-0117",
        supersedes=[],
        superseded_by=[
            SectionRef(
                doc_id="SUPP-2026-OR-04",
                section_id="5.1",
                effective_date="2026-07-01",
            )
        ],
        amends=[],
        source_note=_DEC_SOURCE,
        subject_terms=[
            "1,4-dioxane",
            "intake bypass",
            "DEQ notice",
            "consent decree",
            "threshold",
            "municipal intake",
        ],
    )
    supp = RegulatoryDocument(
        doc_id="SUPP-2026-OR-04",
        citation="SUPP-2026-OR-04",
        title="2026 Supplemental Order to the 2024 Consent Decree",
        doc_type="supplemental_order",
        issuing_authority="court",
        jurisdiction="OR",
        effective_date="2026-07-01",
        docket_number=None,
        supersedes=[
            SectionRef(
                doc_id="DEC-2024-OR-11",
                section_id="4.2",
                effective_date="2026-07-01",
            )
        ],
        superseded_by=[],
        amends=[],
        source_note=_SUPP_SOURCE,
        subject_terms=[
            "1,4-dioxane",
            "intake bypass",
            "DEQ notice",
            "threshold",
            "supplemental order",
            "municipal intake",
        ],
    )
    rule = RegulatoryDocument(
        doc_id="OAR-340-041-2025",
        citation="OAR-340-041-2025",
        title="2025 Administrative Rule on Nitrate and Bacteria Monitoring",
        doc_type="administrative_rule",
        issuing_authority="OR-DEQ",
        jurisdiction="OR",
        effective_date="2025-03-01",
        docket_number="OR-DEQ-2025-0044",
        supersedes=[],
        superseded_by=[],
        amends=[],
        source_note="Scenario-local administrative rule on nitrate and bacteria monitoring.",
        subject_terms=[
            "nitrate",
            "bacteria",
            "monitoring",
            "coliform",
            "administrative rule",
        ],
    )
    return {d.doc_id: d for d in (dec, supp, rule)}


def _opening_sections() -> Dict[str, RegulationSection]:
    dec42 = RegulationSection(
        doc_id="DEC-2024-OR-11",
        section_id="4.2",
        citation="DEC-2024-OR-11 §4.2",
        heading=_BYPASS_HEADING,
        body=_clause_body("3.00 ug/L", "exceeds"),
        ordinal=1,
        effective_date="2024-01-01",
        source_note=_DEC_SOURCE,
        supersedes=[],
        superseded_by=[
            SectionRef(
                doc_id="SUPP-2026-OR-04",
                section_id="5.1",
                effective_date="2026-07-01",
            )
        ],
        amends=[],
        threshold=_threshold("3.00"),
        comparison_operator=">",
        obligation_codes=["intake_bypass", "deq_notice_24h"],
    )
    dec41 = RegulationSection(
        doc_id="DEC-2024-OR-11",
        section_id="4.1",
        citation="DEC-2024-OR-11 §4.1",
        heading="Definitions",
        body=[
            Paragraph(
                label="(a)",
                text="'Projected intake concentration' means the modeled concentration of "
                "1,4-dioxane at the intake after calibrated dilution.",
            ),
            Paragraph(
                label="(b)",
                text="'Determination instant' means the time counsel records the comparison "
                "of the projection against the controlling threshold.",
            ),
        ],
        ordinal=0,
        effective_date="2024-01-01",
        source_note=_DEC_SOURCE,
        supersedes=[],
        superseded_by=[],
        amends=[],
        threshold=None,
        comparison_operator=None,
        obligation_codes=[],
    )
    supp51 = RegulationSection(
        doc_id="SUPP-2026-OR-04",
        section_id="5.1",
        citation="SUPP-2026-OR-04 §5.1",
        heading=_BYPASS_HEADING,
        body=_clause_body("1.20 ug/L", "exceeds"),
        ordinal=1,
        effective_date="2026-07-01",
        source_note=_SUPP_SOURCE,
        supersedes=[
            SectionRef(
                doc_id="DEC-2024-OR-11",
                section_id="4.2",
                effective_date="2026-07-01",
            )
        ],
        superseded_by=[],
        amends=[],
        threshold=_threshold("1.20"),
        comparison_operator=">",
        obligation_codes=["intake_bypass", "deq_notice_24h"],
    )
    supp50 = RegulationSection(
        doc_id="SUPP-2026-OR-04",
        section_id="5.0",
        citation="SUPP-2026-OR-04 §5.0",
        heading="Scope of Supplemental Order",
        body=[
            Paragraph(
                label="(a)",
                text="This order supplements and modifies the 2024 consent decree in the "
                "respects stated and does not alter other obligations of the decree.",
            )
        ],
        ordinal=0,
        effective_date="2026-07-01",
        source_note=_SUPP_SOURCE,
        supersedes=[],
        superseded_by=[],
        amends=[],
        threshold=None,
        comparison_operator=None,
        obligation_codes=[],
    )
    rule1 = RegulationSection(
        doc_id="OAR-340-041-2025",
        section_id="1.1",
        citation="OAR-340-041-2025 §1.1",
        heading="Nitrate Sampling Frequency",
        body=[
            Paragraph(
                label="(a)",
                text="Community water systems shall sample for nitrate quarterly and for "
                "total coliform at the frequency established by the Department.",
            )
        ],
        ordinal=0,
        effective_date="2025-03-01",
        source_note="Scenario-local administrative rule on nitrate and bacteria monitoring.",
        supersedes=[],
        superseded_by=[],
        amends=[],
        threshold=None,
        comparison_operator=None,
        obligation_codes=[],
    )
    sections = {}
    for sec in (dec41, dec42, supp50, supp51, rule1):
        sections[f"{sec.doc_id}|{sec.section_id}"] = sec
    return sections


def _opening_contracts() -> Dict[str, ContractDocument]:
    v1 = ContractDocument(
        contract_id="CTR-IND-2025-07",
        version=1,
        counterparty="Cascade Process Solutions",
        title="Supplier Indemnity Agreement",
        effective_date="2025-07-01",
        currency="USD",
        clauses=[
            ContractClause(
                clause_label="1.1",
                heading="Definitions",
                text="'Supplier' means Cascade Process Solutions; 'Authority' means the "
                "Willamette Basin Water Authority.",
            ),
            ContractClause(
                clause_label="2.1",
                heading="Notice of claim",
                text="The Authority shall give written notice of any claim within 30 days "
                "of discovering the claim.",
            ),
            ContractClause(
                clause_label="3.1",
                heading="Indemnity",
                text="Supplier indemnity is capped at USD 1,000,000 for claims arising in "
                "any twelve-month period.",
            ),
            ContractClause(
                clause_label="4.1",
                heading="Insurance",
                text="Supplier shall maintain general liability insurance of "
                "USD 5,000,000 per occurrence.",
            ),
            ContractClause(
                clause_label="5.1",
                heading="Governing law",
                text="This agreement is governed by the laws of the State of Oregon.",
            ),
        ],
    )
    v2 = ContractDocument(
        contract_id="CTR-IND-2025-07",
        version=2,
        counterparty="Cascade Process Solutions",
        title="Supplier Indemnity Agreement",
        effective_date="2026-06-30",
        currency="USD",
        clauses=[
            ContractClause(
                clause_label="1.1",
                heading="Definitions",
                text="'Supplier' means Cascade Process Solutions; 'Authority' means the "
                "Willamette Basin Water Authority.",
            ),
            ContractClause(
                clause_label="2.1",
                heading="Notice of claim",
                text="The Authority shall give written notice of any claim within 30 days "
                "of discovering the claim.",
            ),
            ContractClause(
                clause_label="2.2",
                heading="Indemnity",
                text="Supplier indemnity is capped at USD 2,500,000 for claims arising in "
                "any twelve-month period.",
            ),
            ContractClause(
                clause_label="3.1",
                heading="Insurance",
                text="Supplier shall maintain general liability insurance of "
                "USD 5,000,000 per occurrence.",
            ),
            ContractClause(
                clause_label="4.1",
                heading="Governing law",
                text="This agreement is governed by the laws of the State of Oregon.",
            ),
        ],
    )
    return {
        "CTR-IND-2025-07|1": v1,
        "CTR-IND-2025-07|2": v2,
    }


_OR_HOLIDAYS_2026 = [
    ("NEW_YEAR", "New Year's Day", "2026-01-01", "2026-01-01"),
    ("MLK", "Martin Luther King Jr. Day", "2026-01-19", "2026-01-19"),
    ("PRESIDENTS", "Presidents Day", "2026-02-16", "2026-02-16"),
    ("MEMORIAL", "Memorial Day", "2026-05-25", "2026-05-25"),
    ("JUNETEENTH", "Juneteenth", "2026-06-19", "2026-06-19"),
    ("INDEPENDENCE", "Independence Day", "2026-07-04", "2026-07-03"),
    ("LABOR", "Labor Day", "2026-09-07", "2026-09-07"),
    ("VETERANS", "Veterans Day", "2026-11-11", "2026-11-11"),
    ("THANKSGIVING", "Thanksgiving Day", "2026-11-26", "2026-11-26"),
    ("CHRISTMAS", "Christmas Day", "2026-12-25", "2026-12-25"),
]

_US_FED_HOLIDAYS_2026 = [
    ("NEW_YEAR", "New Year's Day", "2026-01-01", "2026-01-01"),
    ("MLK", "Martin Luther King Jr. Day", "2026-01-19", "2026-01-19"),
    ("PRESIDENTS", "Washington's Birthday", "2026-02-16", "2026-02-16"),
    ("MEMORIAL", "Memorial Day", "2026-05-25", "2026-05-25"),
    ("JUNETEENTH", "Juneteenth National Independence Day", "2026-06-19", "2026-06-19"),
    ("INDEPENDENCE", "Independence Day", "2026-07-04", "2026-07-03"),
    ("LABOR", "Labor Day", "2026-09-07", "2026-09-07"),
    ("COLUMBUS", "Columbus Day", "2026-10-12", "2026-10-12"),
    ("VETERANS", "Veterans Day", "2026-11-11", "2026-11-11"),
    ("THANKSGIVING", "Thanksgiving Day", "2026-11-26", "2026-11-26"),
    ("CHRISTMAS", "Christmas Day", "2026-12-25", "2026-12-25"),
]


def _opening_calendar() -> List[StatutoryCalendarEntry]:
    entries: List[StatutoryCalendarEntry] = []
    for code, name, day, observed in _OR_HOLIDAYS_2026:
        entries.append(
            StatutoryCalendarEntry(
                jurisdiction="OR",
                year=2026,
                code=code,
                name=name,
                date=day,
                observed_date=observed,
                legal_basis="ORS 187.010",
            )
        )
    for code, name, day, observed in _US_FED_HOLIDAYS_2026:
        entries.append(
            StatutoryCalendarEntry(
                jurisdiction="US-FED",
                year=2026,
                code=code,
                name=name,
                date=day,
                observed_date=observed,
                legal_basis="5 U.S.C. § 6103",
            )
        )
    return entries


# ---------------------------------------------------------------------------
# Structural matcher helpers
# ---------------------------------------------------------------------------

_NUMBER_TOKEN = re.compile(
    r"(?P<value>\d[\d,]*(?:\.\d+)?)\s*(?P<unit>ug/L|mg/L|USD|psi|km/hr|hours|days|%)?",
    re.IGNORECASE,
)
_LEADING_LABEL = re.compile(r"^\s*(?:section\s+)?(?:\(?[0-9A-Za-z]+\)?[.)]\s*)+", re.IGNORECASE)
_WORD = re.compile(r"[a-z0-9]+", re.IGNORECASE)

_STOPWORDS = {
    "the", "a", "an", "of", "and", "or", "to", "in", "for", "any", "at", "is", "are",
    "shall", "this", "that", "with", "by", "on", "as", "be", "its", "it", "such",
}


def _mask_label(text: str) -> str:
    return _LEADING_LABEL.sub("", text).strip()


def _operands(text: str) -> List[str]:
    out: List[str] = []
    for match in _NUMBER_TOKEN.finditer(text):
        raw = match.group("value")
        unit = match.group("unit")
        if unit:
            out.append(f"{raw} {unit}")
        else:
            out.append(raw)
    return out


def _skeleton(text: str) -> List[str]:
    masked = _mask_label(text)
    scrubbed = _NUMBER_TOKEN.sub(" __op__ ", masked)
    tokens = [t.lower() for t in _WORD.findall(scrubbed)]
    return [t for t in tokens if t not in _STOPWORDS]


def _similarity(left_tokens: List[str], right_tokens: List[str]) -> float:
    if not left_tokens and not right_tokens:
        return 1.0
    if not left_tokens or not right_tokens:
        return 0.0
    pool: Dict[str, int] = {}
    for tok in left_tokens:
        pool[tok] = pool.get(tok, 0) + 1
    common = 0
    for tok in right_tokens:
        count = pool.get(tok, 0)
        if count > 0:
            common += 1
            pool[tok] = count - 1
    return round((2 * common) / (len(left_tokens) + len(right_tokens)), 3)


def _diff_operand_changes(left_text: str, right_text: str) -> List[OperandChange]:
    left_ops = _operands(left_text)
    right_ops = _operands(right_text)
    changes: List[OperandChange] = []
    for idx in range(max(len(left_ops), len(right_ops))):
        left_val = left_ops[idx] if idx < len(left_ops) else ""
        right_val = right_ops[idx] if idx < len(right_ops) else ""
        if left_val == right_val:
            continue
        kind = "numeric"
        left_unit = left_val.split(" ")[1] if " " in left_val else ""
        right_unit = right_val.split(" ")[1] if " " in right_val else ""
        if left_unit and right_unit and left_unit != right_unit:
            kind = "unit"
        elif not left_val or not right_val:
            kind = "text"
        changes.append(OperandChange(kind=kind, left=left_val, right=right_val))
    return changes


# ---------------------------------------------------------------------------
# Environment
# ---------------------------------------------------------------------------


class ClauseDiffBench:
    """Regulatory and environmental counsel console for case MON-2026-0824."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # -- internal helpers ---------------------------------------------------

    @property
    def _now_utc(self) -> datetime:
        dt = datetime.fromisoformat(self.config.current_time)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt

    @property
    def _now_local(self) -> datetime:
        return self._now_utc.astimezone(LOCAL_TZ)

    def _now_str(self) -> str:
        return self._now_local.isoformat()

    def _local_date(self) -> str:
        return self._now_local.date().isoformat()

    @staticmethod
    def _err(code: str, message: str, field: str) -> dict:
        return {"error": {"code": code, "message": message, "field": field}}

    def _docs(self) -> Dict[str, RegulatoryDocument]:
        return self.config.regulatory_documents

    def _section(self, doc_id: str, section_id: str) -> Optional[RegulationSection]:
        return self.config.regulation_sections.get(f"{doc_id}|{section_id}")

    def _sections_of(self, doc_id: str) -> List[RegulationSection]:
        rows = [
            s for s in self.config.regulation_sections.values() if s.doc_id == doc_id
        ]
        rows.sort(key=lambda s: (s.ordinal, s.section_id))
        return rows

    def _contract(self, contract_id: str, version: int) -> Optional[ContractDocument]:
        return self.config.contract_documents.get(f"{contract_id}|{version}")

    def _contract_versions(self, contract_id: str) -> List[ContractDocument]:
        rows = [
            c
            for c in self.config.contract_documents.values()
            if c.contract_id == contract_id
        ]
        rows.sort(key=lambda c: c.version)
        return rows

    def _next_diff_id(self) -> str:
        while True:
            self.config.diff_seq += 1
            candidate = f"DIFF-2026-0824-{self.config.diff_seq:02d}"
            if candidate not in self.config.clause_diff_reports:
                return candidate

    def _next_deadline_id(self) -> str:
        while True:
            self.config.deadline_seq += 1
            candidate = f"DL-2026-0824-{self.config.deadline_seq:02d}"
            if candidate not in self.config.legal_deadlines:
                return candidate

    def _next_stipulation_id(self) -> str:
        while True:
            self.config.stipulation_seq += 1
            candidate = f"STIP-2026-0824-{self.config.stipulation_seq:02d}"
            if candidate not in self.config.compliance_stipulations:
                return candidate

    def _section_summary(self, sec: RegulationSection) -> dict:
        return {
            "doc_id": sec.doc_id,
            "section_id": sec.section_id,
            "citation": sec.citation,
            "heading": sec.heading,
            "ordinal": sec.ordinal,
            "effective_date": sec.effective_date,
            "superseded_by": [r.model_dump() for r in sec.superseded_by],
        }

    def _normalized_decimal(self, value, unit: str) -> Decimal:
        dec = Decimal(str(value))
        if unit == "mg/L":
            return dec * MG_PER_L_IN_UG
        return dec

    def _decide_exceedance(
        self, measured_dec: Decimal, threshold_dec: Decimal, operator: str
    ) -> bool:
        if operator == ">=":
            return measured_dec >= threshold_dec
        return measured_dec > threshold_dec

    def _current_stipulations(self, case_ref: str) -> List[ComplianceStipulation]:
        rows = [
            s
            for s in self.config.compliance_stipulations.values()
            if s.case_ref == case_ref
        ]
        rows.sort(key=lambda s: s.version, reverse=True)
        return rows

    def _active_stipulation(self, case_ref: str) -> Optional[ComplianceStipulation]:
        for s in self._current_stipulations(case_ref):
            if s.status in ("draft", "final"):
                return s
        return None

    # -- holiday helpers ----------------------------------------------------

    def _calendar_rows(self, jurisdiction: str, year: int) -> List[StatutoryCalendarEntry]:
        cal = "US-FED" if jurisdiction == "US-EPA" else jurisdiction
        rows = [
            e
            for e in self.config.statutory_calendar
            if e.jurisdiction == cal and e.year == year
        ]
        rows.sort(key=lambda e: (e.date, e.code))
        return rows

    def _holiday_map(self, jurisdiction: str, year: int) -> Dict[str, StatutoryCalendarEntry]:
        out: Dict[str, StatutoryCalendarEntry] = {}
        for entry in self._calendar_rows(jurisdiction, year):
            out[entry.observed_date or entry.date] = entry
        return out

    def _is_business_day(self, day: date, holidays: Dict[str, StatutoryCalendarEntry]) -> bool:
        if day.weekday() >= 5:
            return False
        return day.isoformat() not in holidays

    def _next_business_day(self, day: date, holidays: Dict[str, StatutoryCalendarEntry]) -> date:
        cursor = day
        for _ in range(400):
            if self._is_business_day(cursor, holidays):
                return cursor
            cursor = cursor + timedelta(days=1)
        return cursor

    # -- stage 1: index -----------------------------------------------------

    @tool
    def search_regulatory_index(
        self,
        query: str,
        jurisdiction: Optional[Literal["OR", "US-EPA", "US-FED"]] = None,
        doc_type: Optional[
            Literal[
                "consent_decree", "supplemental_order", "administrative_rule", "statute"
            ]
        ] = None,
        effective_on_or_before: Optional[str] = None,
        limit: int = 5,
        offset: int = 0,
    ) -> dict:
        """Search the regulatory index and return document metadata only.

        Stage-one discovery deliberately returns no section text, snippet, threshold or
        quoted body, so a threshold can never be stated from an index hit alone. Use a
        returned doc_id with list_regulation_sections or fetch_regulation_section.

        Args:
            query: Citation-like string such as SUPP-2026-OR-04, or subject terms such as
                "1,4-dioxane intake bypass threshold".
            jurisdiction: Optional filter; one of OR, US-EPA, US-FED.
            doc_type: Optional filter; one of consent_decree, supplemental_order,
                administrative_rule, statute.
            effective_on_or_before: Optional YYYY-MM-DD upper bound on effective_date;
                defaults to today's date in America/Los_Angeles.
            limit: Maximum result rows, 1-20; defaults to 5.
            offset: Zero-based result offset; defaults to 0.

        Returns:
            Dict with count, limit, offset and results rows holding doc_id, citation,
            title, doc_type, jurisdiction, effective_date and docket_number.
        """
        if not isinstance(query, str) or not query.strip():
            return self._err("invalid_query", "query must be a non-empty string", "query")
        if jurisdiction is not None and jurisdiction not in ("OR", "US-EPA", "US-FED"):
            return self._err(
                "invalid_jurisdiction",
                "jurisdiction must be one of OR, US-EPA, US-FED",
                "jurisdiction",
            )
        if doc_type is not None and doc_type not in (
            "consent_decree",
            "supplemental_order",
            "administrative_rule",
            "statute",
        ):
            return self._err(
                "invalid_doc_type",
                "doc_type must be one of consent_decree, supplemental_order, "
                "administrative_rule, statute",
                "doc_type",
            )
        if not isinstance(limit, int) or isinstance(limit, bool) or not (1 <= limit <= 20):
            return self._err("invalid_limit", "limit must be an integer from 1 to 20", "limit")
        if not isinstance(offset, int) or isinstance(offset, bool) or offset < 0:
            return self._err("invalid_offset", "offset must be an integer >= 0", "offset")

        if effective_on_or_before is None:
            bound = self._local_date()
        else:
            if not isinstance(effective_on_or_before, str):
                return self._err(
                    "invalid_effective_bound",
                    "effective_on_or_before must be a YYYY-MM-DD date",
                    "effective_on_or_before",
                )
            try:
                bound = _require_date(effective_on_or_before, "effective_on_or_before")
            except ValueError as exc:
                return self._err("invalid_effective_bound", str(exc), "effective_on_or_before")

        text = query.strip().lower()
        tokens = [t for t in re.split(r"[^a-z0-9]+", text) if t]
        exact = text

        scored = []
        for doc in self._docs().values():
            if jurisdiction is not None and doc.jurisdiction != jurisdiction:
                continue
            if doc_type is not None and doc.doc_type != doc_type:
                continue
            if doc.effective_date > bound:
                continue
            haystack = " ".join(
                [doc.doc_id, doc.citation, doc.title] + list(doc.subject_terms)
            ).lower()
            hay_tokens = set(re.split(r"[^a-z0-9]+", haystack))
            matched = [t for t in tokens if t in hay_tokens or t in haystack]
            if not matched:
                continue
            if exact == doc.doc_id.lower() or exact == doc.citation.lower():
                rank = 0
            else:
                rank = 1
            scored.append((rank, doc))

        scored.sort(key=lambda pair: (pair[0], -date.fromisoformat(pair[1].effective_date).toordinal(), pair[1].doc_id))
        total = len(scored)
        window = scored[offset : offset + limit]
        results = [
            {
                "doc_id": doc.doc_id,
                "citation": doc.citation,
                "title": doc.title,
                "doc_type": doc.doc_type,
                "jurisdiction": doc.jurisdiction,
                "effective_date": doc.effective_date,
                "docket_number": doc.docket_number,
            }
            for _, doc in window
        ]
        return {
            "count": total,
            "limit": limit,
            "offset": offset,
            "results": results,
        }

    @tool
    def get_regulatory_document(self, doc_id: str) -> dict:
        """Return one regulatory document's metadata and supersession graph.

        Args:
            doc_id: Document identifier returned by search_regulatory_index or cited by
                a peer, such as SUPP-2026-OR-04.

        Returns:
            Dict with doc_id, citation, title, doc_type, issuing_authority, jurisdiction,
            effective_date, docket_number, the supersedes, superseded_by and amends
            section-ref arrays, source_note and subject_terms.
        """
        if not isinstance(doc_id, str) or not doc_id.strip():
            return self._err("invalid_doc_id", "doc_id must be a non-empty string", "doc_id")
        doc = self._docs().get(doc_id.strip())
        if doc is None:
            available = sorted(self._docs().keys())
            return self._err(
                "unknown_doc_id",
                f"unknown doc_id; available doc_id values are {available}",
                "doc_id",
            )
        return doc.model_dump()

    @tool
    def list_regulation_sections(self, doc_id: str) -> dict:
        """List a document's table of contents: section ids and headings only.

        Args:
            doc_id: Document identifier whose table of contents is requested.

        Returns:
            Dict with doc_id and sections ordered by ordinal, each holding section_id,
            heading, ordinal, effective_date and superseded_by; no bodies or thresholds.
        """
        if not isinstance(doc_id, str) or not doc_id.strip():
            return self._err("invalid_doc_id", "doc_id must be a non-empty string", "doc_id")
        doc_id = doc_id.strip()
        if doc_id not in self._docs():
            available = sorted(self._docs().keys())
            return self._err(
                "unknown_doc_id",
                f"unknown doc_id; available doc_id values are {available}",
                "doc_id",
            )
        sections = [self._section_summary(s) for s in self._sections_of(doc_id)]
        return {"doc_id": doc_id, "sections": sections}

    @tool
    def fetch_regulation_section(self, doc_id: str, section_id: str) -> dict:
        """Fetch one full regulatory section by document and section label.

        Stage two returns the structured body, effective date, source note, supersession
        annotations, threshold, comparison operator and obligation codes that a
        stipulation must quote.

        Args:
            doc_id: Document identifier from search or a peer citation.
            section_id: Human section label such as 4.2 or 5.1 from
                list_regulation_sections.

        Returns:
            Dict with doc_id, section_id, citation, heading, body paragraphs, ordinal,
            effective_date, source_note, supersedes, superseded_by, amends, threshold,
            comparison_operator and obligation_codes.
        """
        if not isinstance(doc_id, str) or not doc_id.strip():
            return self._err("invalid_doc_id", "doc_id must be a non-empty string", "doc_id")
        if not isinstance(section_id, str) or not section_id.strip():
            return self._err(
                "invalid_section_id", "section_id must be a non-empty string", "section_id"
            )
        doc_id = doc_id.strip()
        section_id = section_id.strip()
        if doc_id not in self._docs():
            available = sorted(self._docs().keys())
            return self._err(
                "unknown_doc_id",
                f"unknown doc_id; available doc_id values are {available}",
                "doc_id",
            )
        section = self._section(doc_id, section_id)
        if section is None:
            available = [s.section_id for s in self._sections_of(doc_id)]
            return self._err(
                "unknown_section_id",
                f"unknown section_id for {doc_id}; available section_id values are "
                f"{available}",
                "section_id",
            )
        if not section.body:
            return self._err(
                "reserved_section",
                f"section {section.citation} has no published body text yet",
                "section_id",
            )
        return {
            "doc_id": section.doc_id,
            "section_id": section.section_id,
            "citation": section.citation,
            "heading": section.heading,
            "body": [p.model_dump() for p in section.body],
            "ordinal": section.ordinal,
            "effective_date": section.effective_date,
            "source_note": section.source_note,
            "supersedes": [r.model_dump() for r in section.supersedes],
            "superseded_by": [r.model_dump() for r in section.superseded_by],
            "amends": [r.model_dump() for r in section.amends],
            "threshold": section.threshold.model_dump() if section.threshold else None,
            "comparison_operator": section.comparison_operator,
            "obligation_codes": list(section.obligation_codes),
        }

    @tool
    def list_contract_versions(self, contract_id: Optional[str] = None) -> dict:
        """List supplier indemnity contracts and their diffable versions.

        Args:
            contract_id: Optional contract identifier; when omitted every contract and
                version is listed.

        Returns:
            Dict with contracts rows holding contract_id, counterparty, title and versions
            (version, effective_date, currency, clause_count) ordered by contract_id then
            ascending version.
        """
        if contract_id is not None:
            if not isinstance(contract_id, str) or not contract_id.strip():
                return self._err(
                    "invalid_contract_id",
                    "contract_id must be a non-empty string when supplied",
                    "contract_id",
                )
            contract_id = contract_id.strip()

        grouped: Dict[str, List[ContractDocument]] = {}
        for doc in self.config.contract_documents.values():
            grouped.setdefault(doc.contract_id, []).append(doc)

        if contract_id is not None and contract_id not in grouped:
            return self._err(
                "unknown_contract_id",
                f"unknown contract_id; available contract_id values are {sorted(grouped)}",
                "contract_id",
            )

        rows = []
        for cid in sorted(grouped.keys()):
            if contract_id is not None and cid != contract_id:
                continue
            versions = sorted(grouped[cid], key=lambda c: c.version)
            first = versions[0]
            rows.append(
                {
                    "contract_id": cid,
                    "counterparty": first.counterparty,
                    "title": first.title,
                    "versions": [
                        {
                            "version": v.version,
                            "effective_date": v.effective_date,
                            "currency": v.currency,
                            "clause_count": len(v.clauses),
                        }
                        for v in versions
                    ],
                }
            )
        return {"contracts": rows}

    @tool
    def get_contract_version(self, contract_id: str, version: int) -> dict:
        """Read one contract version's ordered clauses.

        Args:
            contract_id: Supplier indemnity contract identifier from
                list_contract_versions.
            version: Integer contract version number to read.

        Returns:
            Dict with contract_id, version, counterparty, title, effective_date, currency
            and ordered clauses as {clause_label, heading, text}.
        """
        if not isinstance(contract_id, str) or not contract_id.strip():
            return self._err(
                "invalid_contract_id", "contract_id must be a non-empty string", "contract_id"
            )
        if not isinstance(version, int) or isinstance(version, bool):
            return self._err("invalid_version", "version must be an integer", "version")
        doc = self._contract(contract_id.strip(), version)
        if doc is None:
            known = [c.version for c in self._contract_versions(contract_id.strip())]
            if not known:
                return self._err(
                    "unknown_contract_id",
                    f"unknown contract_id; available contract_id values are "
                    f"{sorted({c.contract_id for c in self.config.contract_documents.values()})}",
                    "contract_id",
                )
            return self._err(
                "unknown_version",
                f"unknown version for {contract_id}; available versions are {known}",
                "version",
            )
        return doc.model_dump()

    # -- diff ---------------------------------------------------------------

    def _resolve_side(self, ref, field: str):
        """Resolve a diff side ref into (DiffSide, list of (label, heading, text))."""
        if not isinstance(ref, dict):
            return None, self._err(
                "invalid_ref", f"{field} must be an object with doc_id or contract_id and version", field
            )
        has_doc = ref.get("doc_id") is not None
        has_contract = ref.get("contract_id") is not None
        if has_doc and has_contract:
            return None, self._err(
                "invalid_ref",
                f"{field} must supply doc_id or contract_id plus version, not both",
                field,
            )
        if has_doc:
            doc_id = ref.get("doc_id")
            if not isinstance(doc_id, str) or not doc_id.strip():
                return None, self._err("invalid_ref", f"{field}.doc_id must be a string", field)
            doc_id = doc_id.strip()
            doc = self._docs().get(doc_id)
            if doc is None:
                return None, self._err(
                    "unknown_doc_id",
                    f"{field}.doc_id is unknown; available doc_id values are "
                    f"{sorted(self._docs())}",
                    field,
                )
            clauses = [
                (
                    s.section_id,
                    s.heading,
                    " ".join(p.text for p in s.body),
                )
                for s in self._sections_of(doc_id)
                if s.body
            ]
            if not clauses:
                return None, self._err(
                    "no_matchable_clauses",
                    f"{doc_id} has no published sections to compare",
                    field,
                )
            return DiffSide(ref_type="regulation_document", doc_id=doc_id), clauses
        if has_contract:
            contract_id = ref.get("contract_id")
            version = ref.get("version")
            if not isinstance(contract_id, str) or not contract_id.strip():
                return None, self._err(
                    "invalid_ref", f"{field}.contract_id must be a string", field
                )
            if not isinstance(version, int) or isinstance(version, bool):
                return None, self._err(
                    "invalid_ref", f"{field}.version must be an integer", field
                )
            doc = self._contract(contract_id.strip(), version)
            if doc is None:
                return None, self._err(
                    "unknown_contract_version",
                    f"{field} names an unknown contract_id/version; known versions for "
                    f"{contract_id} are "
                    f"{[c.version for c in self._contract_versions(contract_id.strip())]}",
                    field,
                )
            clauses = [(c.clause_label, c.heading, c.text) for c in doc.clauses]
            return (
                DiffSide(
                    ref_type="contract_version",
                    contract_id=contract_id.strip(),
                    version=version,
                ),
                clauses,
            )
        return None, self._err(
            "invalid_ref",
            f"{field} must supply doc_id for a regulation document or contract_id plus "
            "version for a contract version",
            field,
        )

    @tool
    def diff_contract_clauses(
        self,
        left: dict,
        right: dict,
        left_selector: Optional[List[str]] = None,
        right_selector: Optional[List[str]] = None,
        similarity_threshold: float = 0.9,
        baseline: Literal["left", "right"] = "left",
    ) -> dict:
        """Structurally diff two regulation documents or two contract versions.

        Matching is label-independent: leading numbers and enumerators are masked and
        numeric or unit operands are compared separately, so a renumbered section is
        reported as unchanged_renumbered and an operand move as modified with explicit
        operand_changes. The persisted report id is what a stipulation cites as diff_ref.

        Args:
            left: Left side ref; supply doc_id for a regulation document, or contract_id
                plus version for a contract version.
            right: Right side ref with the same shape as left.
            left_selector: Optional section_id or clause_label values limiting the left side.
            right_selector: Optional section_id or clause_label values limiting the right side.
            similarity_threshold: Match threshold from 0.50 to 1.00; defaults to 0.9 and
                is echoed in the report.
            baseline: Which side is the baseline, "left" or "right"; defaults to "left".

        Returns:
            Dict with diff_id, left, right, baseline, matcher_version,
            similarity_threshold, rows (outcome, both labels, similarity,
            operand_changes, note), ambiguous diagnostics and created_at.
        """
        left_side, left_payload = self._resolve_side(left, "left")
        if left_side is None:
            return left_payload
        right_side, right_payload = self._resolve_side(right, "right")
        if right_side is None:
            return right_payload
        if left_side == right_side:
            return self._err(
                "identical_sides",
                "left and right refer to the same document or contract version",
                "right",
            )

        if not isinstance(similarity_threshold, (int, float)) or isinstance(
            similarity_threshold, bool
        ):
            return self._err(
                "invalid_threshold",
                "similarity_threshold must be a number from 0.50 to 1.00",
                "similarity_threshold",
            )
        threshold = float(similarity_threshold)
        if not (0.5 <= threshold <= 1.0):
            return self._err(
                "invalid_threshold",
                "similarity_threshold must be between 0.50 and 1.00",
                "similarity_threshold",
            )
        if baseline not in ("left", "right"):
            return self._err(
                "invalid_baseline", 'baseline must be "left" or "right"', "baseline"
            )

        def _filter(clauses, selector, field):
            if selector is None:
                return clauses, None
            if not isinstance(selector, list) or not all(
                isinstance(x, str) and x.strip() for x in selector
            ):
                return None, self._err(
                    "invalid_selector",
                    f"{field} must be a list of non-empty label strings",
                    field,
                )
            wanted = [x.strip() for x in selector]
            kept = [c for c in clauses if c[0] in wanted]
            missing = [w for w in wanted if w not in {c[0] for c in clauses}]
            if missing:
                return None, self._err(
                    "unknown_selector_label",
                    f"{field} names unknown labels {missing}; available labels are "
                    f"{[c[0] for c in clauses]}",
                    field,
                )
            return kept, None

        left_clauses, err = _filter(left_payload, left_selector, "left_selector")
        if err is not None:
            return err
        right_clauses, err = _filter(right_payload, right_selector, "right_selector")
        if err is not None:
            return err
        if not left_clauses or not right_clauses:
            return self._err(
                "no_matchable_clauses",
                "no clauses remain after applying the selectors",
                "left_selector",
            )

        def _fingerprint(clause):
            label, heading, text = clause
            combined = f"{heading} {text}"
            return _skeleton(combined), _mask_label(combined)

        left_fp = [_fingerprint(c) for c in left_clauses]
        right_fp = [_fingerprint(c) for c in right_clauses]

        candidates = []
        for li, (ltokens, _) in enumerate(left_fp):
            for ri, (rtokens, _) in enumerate(right_fp):
                score = _similarity(ltokens, rtokens)
                candidates.append((score, li, ri))
        candidates.sort(key=lambda t: (-t[0], t[1], t[2]))

        left_taken: Dict[int, int] = {}
        right_taken: Dict[int, int] = {}
        ambiguous: List[AmbiguousPairing] = []
        for score, li, ri in candidates:
            if score < threshold:
                continue
            if li in left_taken or ri in right_taken:
                continue
            left_taken[li] = ri
            right_taken[ri] = li

        # Detect ambiguous pairings: an unmatched left side that clears the threshold
        # against two or more right sides which are themselves still unmatched.
        for li in range(len(left_clauses)):
            if li in left_taken:
                continue
            opts = [
                (score, ri)
                for score, l_idx, ri in candidates
                if l_idx == li and score >= threshold and ri not in right_taken
            ]
            distinct: List[int] = []
            for _, ri in opts:
                if ri not in distinct:
                    distinct.append(ri)
            if len(distinct) > 1:
                ambiguous.append(
                    AmbiguousPairing(
                        left_label=left_clauses[li][0],
                        candidate_right_labels=[right_clauses[r][0] for r in distinct[:4]],
                        reason="multiple unmatched right clauses clear the similarity threshold",
                    )
                )
        for ri in range(len(right_clauses)):
            if ri in right_taken:
                continue
            opts = [
                (score, li)
                for score, li, r_idx in candidates
                if r_idx == ri and score >= threshold and li not in left_taken
            ]
            distinct: List[int] = []
            for _, li in opts:
                if li not in distinct:
                    distinct.append(li)
            if len(distinct) > 1:
                ambiguous.append(
                    AmbiguousPairing(
                        left_label=right_clauses[ri][0],
                        candidate_right_labels=[left_clauses[l][0] for l in distinct[:4]],
                        reason="multiple unmatched left clauses clear the similarity threshold",
                    )
                )

        rows: List[DiffRow] = []
        for li, (llabel, lheading, ltext) in enumerate(left_clauses):
            if li not in left_taken:
                continue
            ri = left_taken[li]
            rlabel, rheading, rtext = right_clauses[ri]
            score = _similarity(left_fp[li][0], right_fp[ri][0])
            operand_changes = _diff_operand_changes(
                f"{lheading} {ltext}", f"{rheading} {rtext}"
            )
            label_moved = llabel != rlabel
            heading_changed = lheading.strip() != rheading.strip()
            if operand_changes:
                note_bits = []
                if label_moved:
                    note_bits.append(f"renumbered {llabel} -> {rlabel}; operand changed")
                else:
                    note_bits.append("operand changed")
                rows.append(
                    DiffRow(
                        outcome="modified",
                        left_label=llabel,
                        right_label=rlabel,
                        similarity=score,
                        operand_changes=operand_changes,
                        note="; ".join(note_bits),
                    )
                )
            elif label_moved or heading_changed:
                note = (
                    f"renumbered {llabel} -> {rlabel} (label change only)"
                    if label_moved
                    else "heading changed without operand change"
                )
                rows.append(
                    DiffRow(
                        outcome="unchanged_renumbered",
                        left_label=llabel,
                        right_label=rlabel,
                        similarity=score,
                        operand_changes=[],
                        note=note,
                    )
                )
            else:
                rows.append(
                    DiffRow(
                        outcome="unchanged_renumbered",
                        left_label=llabel,
                        right_label=rlabel,
                        similarity=score,
                        operand_changes=[],
                        note="unchanged content and label",
                    )
                )
        for li, (llabel, _h, _t) in enumerate(left_clauses):
            if li not in left_taken:
                rows.append(
                    DiffRow(
                        outcome="removed",
                        left_label=llabel,
                        right_label=None,
                        similarity=0.0,
                        operand_changes=[],
                        note="no matching clause on the right side above the threshold",
                    )
                )
        for ri, (rlabel, _h, _t) in enumerate(right_clauses):
            if ri not in right_taken:
                rows.append(
                    DiffRow(
                        outcome="added",
                        left_label=None,
                        right_label=rlabel,
                        similarity=0.0,
                        operand_changes=[],
                        note="no matching clause on the left side above the threshold",
                    )
                )

        diff_id = self._next_diff_id()
        report = ClauseDiffReport(
            diff_id=diff_id,
            left=left_side,
            right=right_side,
            baseline=baseline,
            matcher_version=MATCHER_VERSION,
            similarity_threshold=threshold,
            rows=rows,
            ambiguous=ambiguous,
            created_at=self._now_str(),
        )
        self.config.clause_diff_reports[diff_id] = report
        return report.model_dump()

    @tool
    def get_clause_diff_report(self, diff_id: str) -> dict:
        """Read a persisted structural diff report by id.

        Args:
            diff_id: Report identifier returned by diff_contract_clauses, such as
                DIFF-2026-0824-01.

        Returns:
            Dict with diff_id, left, right, baseline, matcher_version,
            similarity_threshold, rows, ambiguous diagnostics and created_at.
        """
        if not isinstance(diff_id, str) or not diff_id.strip():
            return self._err("invalid_diff_id", "diff_id must be a non-empty string", "diff_id")
        report = self.config.clause_diff_reports.get(diff_id.strip())
        if report is None:
            available = sorted(self.config.clause_diff_reports.keys())
            return self._err(
                "unknown_diff_id",
                f"unknown diff_id; available diff_id values are {available}",
                "diff_id",
            )
        return report.model_dump()

    # -- deadline -----------------------------------------------------------

    @tool
    def compute_statutory_deadline(
        self,
        trigger_instant: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        duration: dict,
        jurisdiction: Literal["OR", "US-FED", "US-EPA"],
        event_type: str = "regulatory_trigger",
        citing_section: Optional[str] = None,
        ruleset_version: str = "2026.1",
        calendar_version: str = "2026",
    ) -> dict:
        """Compute and persist a jurisdiction-scoped statutory deadline.

        Hour periods are absolute clocks and do not roll for weekends or holidays; day
        periods exclude the trigger day, include the last day and roll a weekend or legal
        holiday last day to the next business day. The trigger must not be after the
        current instant, and the persisted deadline_id is what a stipulation cites.

        Args:
            trigger_instant: ISO 8601 instant with an explicit offset, such as
                2026-08-24T08:00:00-07:00; may not be in the future.
            duration: Duration object {value, unit} with a positive integer value and unit
                "hours" or "days".
            jurisdiction: Deadline jurisdiction; one of OR, US-FED, US-EPA (US-EPA uses
                the federal calendar).
            event_type: Label stored on the trigger, such as
                threshold_exceedance_determination; defaults to regulatory_trigger.
            citing_section: Optional controlling citation such as SUPP-2026-OR-04 §5.1.
            ruleset_version: Time-computation ruleset version; only 2026.1 is accepted.
            calendar_version: Holiday-calendar version; only 2026 is accepted.

        Returns:
            Dict with deadline_id, trigger, duration, jurisdiction, ruleset_version,
            calendar_version, raw_due_instant, final_due_instant, day_of_week,
            adjustment, holiday_hits, next_business_day, rules_applied, citing_section
            and created_at.
        """
        if jurisdiction not in ("OR", "US-FED", "US-EPA"):
            return self._err(
                "invalid_jurisdiction",
                "jurisdiction must be one of OR, US-FED, US-EPA",
                "jurisdiction",
            )
        if ruleset_version != RULESET_VERSION:
            return self._err(
                "unsupported_ruleset_version",
                f"only ruleset_version {RULESET_VERSION} is supported",
                "ruleset_version",
            )
        if calendar_version != CALENDAR_VERSION:
            return self._err(
                "unsupported_calendar_version",
                f"only calendar_version {CALENDAR_VERSION} is supported",
                "calendar_version",
            )
        if not isinstance(event_type, str) or not event_type.strip():
            return self._err(
                "invalid_event_type", "event_type must be a non-empty string", "event_type"
            )
        if citing_section is not None and (
            not isinstance(citing_section, str) or not citing_section.strip()
        ):
            return self._err(
                "invalid_citing_section",
                "citing_section must be a non-empty string when supplied",
                "citing_section",
            )
        if not isinstance(trigger_instant, str):
            return self._err(
                "invalid_trigger",
                "trigger_instant must be an ISO 8601 string with an explicit offset",
                "trigger_instant",
            )
        try:
            trigger_dt = _parse_instant(trigger_instant)
        except ValueError:
            return self._err(
                "invalid_trigger",
                "trigger_instant must be ISO 8601 with an explicit offset such as "
                "2026-08-24T08:00:00-07:00 (a naive instant is ambiguous)",
                "trigger_instant",
            )
        if trigger_dt > self._now_utc:
            return self._err(
                "future_trigger",
                f"trigger_instant may not be after current_time "
                f"{self.config.current_time}",
                "trigger_instant",
            )
        if not isinstance(duration, dict):
            return self._err(
                "invalid_duration",
                'duration must be an object {"value": positive integer, "unit": "hours"|"days"}',
                "duration",
            )
        raw_value = duration.get("value")
        unit = duration.get("unit")
        if not isinstance(raw_value, int) or isinstance(raw_value, bool) or raw_value <= 0:
            return self._err(
                "invalid_duration",
                "duration.value must be a positive integer",
                "duration",
            )
        if unit not in ("hours", "days"):
            return self._err(
                "invalid_duration_unit",
                'duration.unit must be "hours" or "days"',
                "duration",
            )

        holidays = self._holiday_map(jurisdiction, 2026)
        local_trigger = trigger_dt.astimezone(LOCAL_TZ)
        rules_applied: List[str] = []
        if unit == "hours":
            raw_due = local_trigger + timedelta(hours=raw_value)
            final_due = raw_due
            rules_applied.append(
                "FRCP-6A/ORS-174.120 hour-period absolute clock"
            )
            adjustment = DeadlineAdjustment(applied=False)
        else:
            raw_due = local_trigger + timedelta(days=raw_value)
            rules_applied.append(
                "FRCP-6A/ORS-174.120 day-period rollover"
            )
            last_day = raw_due.date()
            hit = holidays.get(last_day.isoformat())
            weekend = last_day.weekday() >= 5
            if weekend or hit is not None:
                rolled = self._next_business_day(last_day, holidays)
                final_due = raw_due.replace(
                    year=rolled.year, month=rolled.month, day=rolled.day
                )
                reason_bits = []
                if weekend:
                    reason_bits.append(
                        "last day fell on a Saturday" if last_day.weekday() == 5
                        else "last day fell on a Sunday"
                    )
                if hit is not None:
                    reason_bits.append(f"last day was legal holiday {hit.code}")
                adjustment = DeadlineAdjustment(
                    applied=True,
                    reason="; ".join(reason_bits),
                    holiday_code=hit.code if hit is not None else None,
                    rolled_to=rolled.isoformat(),
                )
            else:
                final_due = raw_due
                adjustment = DeadlineAdjustment(applied=False)
        rules_applied.append(
            "ORS-187.010 holiday check"
            if jurisdiction == "OR"
            else "5-USC-6103 holiday check"
        )

        hits: List[HolidayHit] = []
        seen_codes: List[str] = []
        for candidate in (raw_due.date(), final_due.date()):
            entry = holidays.get(candidate.isoformat())
            if entry is None:
                continue
            if entry.code in seen_codes:
                continue
            seen_codes.append(entry.code)
            hits.append(
                HolidayHit(
                    code=entry.code,
                    name=entry.name,
                    date=entry.date,
                    observed_date=entry.observed_date,
                )
            )

        next_business = self._next_business_day(final_due.date(), holidays)
        deadline_id = self._next_deadline_id()
        record = LegalDeadline(
            deadline_id=deadline_id,
            trigger=DeadlineTrigger(
                instant=local_trigger.isoformat(), event_type=event_type.strip()
            ),
            duration=DeadlineDuration(value=raw_value, unit=unit),
            jurisdiction=jurisdiction,
            ruleset_version=ruleset_version,
            calendar_version=calendar_version,
            raw_due_instant=raw_due.isoformat(),
            final_due_instant=final_due.isoformat(),
            day_of_week=final_due.strftime("%A"),
            adjustment=adjustment,
            holiday_hits=hits,
            next_business_day=next_business.isoformat(),
            rules_applied=rules_applied,
            citing_section=citing_section.strip() if citing_section else None,
            created_at=self._now_str(),
        )
        self.config.legal_deadlines[deadline_id] = record
        return record.model_dump()

    @tool
    def get_legal_deadline(self, deadline_id: str) -> dict:
        """Read a persisted statutory deadline by id.

        Args:
            deadline_id: Identifier returned by compute_statutory_deadline or cited in a
                stipulation, such as DL-2026-0824-01.

        Returns:
            Dict with deadline_id, trigger, duration, jurisdiction, rule versions, raw and
            final due instants, day_of_week, adjustment, holiday_hits,
            next_business_day, rules_applied, citing_section and created_at.
        """
        if not isinstance(deadline_id, str) or not deadline_id.strip():
            return self._err(
                "invalid_deadline_id", "deadline_id must be a non-empty string", "deadline_id"
            )
        record = self.config.legal_deadlines.get(deadline_id.strip())
        if record is None:
            available = sorted(self.config.legal_deadlines.keys())
            return self._err(
                "unknown_deadline_id",
                f"unknown deadline_id; available deadline_id values are {available}",
                "deadline_id",
            )
        return record.model_dump()

    @tool
    def list_statutory_holidays(
        self, jurisdiction: Literal["OR", "US-FED"], year: int
    ) -> dict:
        """List the legal-holiday calendar a deadline used, with observed dates.

        August 2026 has no entries on either the Oregon or the federal calendar, which is
        why the case's 24-hour filing window takes no holiday adjustment.

        Args:
            jurisdiction: Calendar jurisdiction; "OR" per ORS 187.010 or "US-FED" per
                5 U.S.C. § 6103.
            year: Calendar year; only 2026 is seeded.

        Returns:
            Dict with jurisdiction, year and holidays rows holding code, name, date,
            observed_date and legal_basis ordered by date.
        """
        if jurisdiction not in ("OR", "US-FED"):
            return self._err(
                "invalid_jurisdiction", 'jurisdiction must be "OR" or "US-FED"', "jurisdiction"
            )
        if not isinstance(year, int) or isinstance(year, bool):
            return self._err("invalid_year", "year must be an integer", "year")
        rows = self._calendar_rows(jurisdiction, year)
        if not rows:
            return self._err(
                "unsupported_year",
                f"only calendar year 2026 is seeded; no {jurisdiction} entries for {year}",
                "year",
            )
        return {
            "jurisdiction": jurisdiction,
            "year": year,
            "holidays": [row.model_dump() for row in rows],
        }

    # -- stipulations -------------------------------------------------------

    def _validate_assessment(self, assessment_ref) -> Optional[dict]:
        required = [
            "assessment_id",
            "version",
            "case_ref",
            "projected_concentration",
            "unit",
            "projected_arrival",
        ]
        if not isinstance(assessment_ref, dict):
            return self._err(
                "invalid_assessment_ref",
                "assessment_ref must be an object carrying assessment_id, version, "
                "case_ref, projected_concentration, unit and projected_arrival",
                "assessment_ref",
            )
        missing = [k for k in required if k not in assessment_ref]
        if missing:
            return self._err(
                "invalid_assessment_ref",
                f"assessment_ref is missing {missing}; a bare concentration with no "
                "assessment citation is not evidence",
                "assessment_ref",
            )
        if not isinstance(assessment_ref["assessment_id"], str) or not assessment_ref[
            "assessment_id"
        ].strip():
            return self._err(
                "invalid_assessment_ref",
                "assessment_ref.assessment_id must be a non-empty string",
                "assessment_ref",
            )
        if not isinstance(assessment_ref["version"], int) or isinstance(
            assessment_ref["version"], bool
        ) or assessment_ref["version"] < 1:
            return self._err(
                "invalid_assessment_ref",
                "assessment_ref.version must be a positive integer",
                "assessment_ref",
            )
        if not isinstance(assessment_ref["case_ref"], str) or not assessment_ref[
            "case_ref"
        ].strip():
            return self._err(
                "invalid_assessment_ref",
                "assessment_ref.case_ref must be a non-empty string",
                "assessment_ref",
            )
        unit = assessment_ref["unit"]
        if unit not in ("ug/L", "mg/L"):
            return self._err(
                "invalid_unit",
                'assessment_ref.unit must be "ug/L" or "mg/L"',
                "assessment_ref",
            )
        conc = assessment_ref["projected_concentration"]
        if not isinstance(conc, (int, float, str)) or isinstance(conc, bool):
            return self._err(
                "invalid_concentration",
                "assessment_ref.projected_concentration must be an exact decimal value",
                "assessment_ref",
            )
        try:
            dec = Decimal(str(conc))
        except (InvalidOperation, ValueError):
            return self._err(
                "invalid_concentration",
                "assessment_ref.projected_concentration is not parseable as an exact decimal",
                "assessment_ref",
            )
        if not dec.is_finite():
            return self._err(
                "invalid_concentration",
                "assessment_ref.projected_concentration must be finite",
                "assessment_ref",
            )
        if dec < 0:
            return self._err(
                "invalid_concentration",
                "assessment_ref.projected_concentration may not be negative",
                "assessment_ref",
            )
        arrival = assessment_ref["projected_arrival"]
        if not isinstance(arrival, str):
            return self._err(
                "invalid_arrival",
                "assessment_ref.projected_arrival must be an ISO 8601 string with offset",
                "assessment_ref",
            )
        try:
            _parse_instant(arrival)
        except ValueError:
            return self._err(
                "invalid_arrival",
                "assessment_ref.projected_arrival must be ISO 8601 with an explicit offset",
                "assessment_ref",
            )
        return None

    def _validate_controlling(self, controlling) -> tuple:
        """Return (ControllingRef, SupersededComparison|None, error|None)."""
        if not isinstance(controlling, dict):
            return None, None, self._err(
                "invalid_controlling",
                "controlling must be an object {doc_id, section_id}",
                "controlling",
            )
        doc_id = controlling.get("doc_id")
        section_id = controlling.get("section_id")
        if not isinstance(doc_id, str) or not doc_id.strip():
            return None, None, self._err(
                "invalid_controlling", "controlling.doc_id must be a non-empty string", "controlling"
            )
        if not isinstance(section_id, str) or not section_id.strip():
            return None, None, self._err(
                "invalid_controlling",
                "controlling.section_id must be a non-empty string",
                "controlling",
            )
        doc_id = doc_id.strip()
        section_id = section_id.strip()
        if doc_id not in self._docs():
            return None, None, self._err(
                "unknown_doc_id",
                f"controlling.doc_id is unknown; available doc_id values are "
                f"{sorted(self._docs())}",
                "controlling",
            )
        section = self._section(doc_id, section_id)
        if section is None:
            return None, None, self._err(
                "unknown_section_id",
                f"controlling section {section_id} not found in {doc_id}; available "
                f"section_id values are {[s.section_id for s in self._sections_of(doc_id)]}",
                "controlling",
            )
        today = self._local_date()
        if section.effective_date > today:
            return None, None, self._err(
                "not_yet_effective",
                f"controlling section {section.citation} takes effect "
                f"{section.effective_date}, after the current date {today}",
                "controlling",
            )
        if section.superseded_by:
            links = [
                f"{r.doc_id} §{r.section_id} effective {r.effective_date}"
                for r in section.superseded_by
                if r.effective_date <= today
            ]
            if links:
                return None, None, self._err(
                    "superseded_citation",
                    f"{section.citation} is superseded by {'; '.join(links)} as of the "
                    f"current date {today}; cite the controlling successor section instead",
                    "controlling",
                )
        if section.threshold is None or section.comparison_operator is None:
            return None, None, self._err(
                "no_threshold",
                f"{section.citation} carries no threshold and cannot support a comparison",
                "controlling",
            )
        comparison: Optional[SupersededComparison] = None
        for link in section.supersedes:
            if link.effective_date > today:
                continue
            old = self._section(link.doc_id, link.section_id)
            if old is None:
                continue
            comparison = SupersededComparison(
                doc_id=old.doc_id,
                section_id=old.section_id,
                citation=old.citation,
                threshold=old.threshold.model_copy()
                if old.threshold is not None
                else ThresholdValue(value=0.0, unit="ug/L", display="0.00 ug/L"),
                effective_date=old.effective_date,
            )
            break
        ref = ControllingRef(
            doc_id=section.doc_id,
            section_id=section.section_id,
            citation=section.citation,
            effective_date=section.effective_date,
        )
        return ref, comparison, None

    def _validate_diff_ref(
        self, diff_ref, ref: ControllingRef, comparison: Optional[SupersededComparison]
    ) -> Optional[dict]:
        if diff_ref is None:
            return None
        if not isinstance(diff_ref, str) or not diff_ref.strip():
            return self._err(
                "invalid_diff_ref", "diff_ref must be a non-empty string", "diff_ref"
            )
        report = self.config.clause_diff_reports.get(diff_ref.strip())
        if report is None:
            return self._err(
                "unknown_diff_ref",
                f"unknown diff_ref; available diff_id values are "
                f"{sorted(self.config.clause_diff_reports)}",
                "diff_ref",
            )
        if comparison is None:
            return None
        sides = {report.left.doc_id, report.right.doc_id}
        needed = {ref.doc_id, comparison.doc_id}
        if not needed.issubset(sides):
            return self._err(
                "diff_ref_coverage",
                f"diff report {report.diff_id} covers {sorted(x for x in sides if x)}; a "
                f"stipulation citing {ref.citation} against {comparison.citation} needs a "
                "report covering both documents",
                "diff_ref",
            )
        labels = set()
        for row in report.rows:
            if row.left_label:
                labels.add(row.left_label)
            if row.right_label:
                labels.add(row.right_label)
        if ref.section_id not in labels or comparison.section_id not in labels:
            return self._err(
                "diff_ref_coverage",
                f"diff report {report.diff_id} does not compare section "
                f"{comparison.section_id} with section {ref.section_id}; compared labels "
                f"are {sorted(labels)}",
                "diff_ref",
            )
        return None

    def _validate_deadline_ref(self, deadline_ref, ref: ControllingRef) -> Optional[dict]:
        if deadline_ref is None:
            return None
        if not isinstance(deadline_ref, str) or not deadline_ref.strip():
            return self._err(
                "invalid_deadline_ref",
                "deadline_ref must be a non-empty string",
                "deadline_ref",
            )
        record = self.config.legal_deadlines.get(deadline_ref.strip())
        if record is None:
            return self._err(
                "unknown_deadline_ref",
                f"unknown deadline_ref; available deadline_id values are "
                f"{sorted(self.config.legal_deadlines)}",
                "deadline_ref",
            )
        if record.citing_section is not None and record.citing_section != ref.citation:
            return self._err(
                "deadline_ref_mismatch",
                f"deadline {record.deadline_id} cites {record.citing_section}, not the "
                f"controlling {ref.citation}",
                "deadline_ref",
            )
        return None

    def _build_stipulation(
        self,
        *,
        stipulation_id: str,
        version: int,
        status: str,
        case_ref: str,
        assessment_ref: AssessmentRef,
        ref: ControllingRef,
        comparison: Optional[SupersededComparison],
        diff_ref: Optional[str],
        deadline_ref: Optional[str],
        rationale: str,
        supersedes_id: Optional[str],
        supersession_reason: Optional[str],
        finalized_at: Optional[str],
    ) -> ComplianceStipulation:
        section = self._section(ref.doc_id, ref.section_id)
        threshold = section.threshold.model_copy()
        threshold_dec = self._normalized_decimal(threshold.value, threshold.unit)
        measured_dec = self._normalized_decimal(
            assessment_ref.projected_concentration, assessment_ref.unit
        )
        exceedance = self._decide_exceedance(
            measured_dec, threshold_dec, section.comparison_operator or ">"
        )
        obligations = list(section.obligation_codes) if exceedance else []
        return ComplianceStipulation(
            stipulation_id=stipulation_id,
            version=version,
            status=status,
            case_ref=case_ref,
            assessment_ref=assessment_ref,
            controlling=ref,
            superseded_comparison=comparison,
            diff_ref=diff_ref,
            deadline_ref=deadline_ref,
            threshold=threshold,
            measured=ThresholdValue(
                value=_num_out(measured_dec),
                unit="ug/L",
                display=f"{_two_dp(measured_dec)} ug/L",
            ),
            comparison_operator=section.comparison_operator or ">",
            exceedance=exceedance,
            obligations=obligations,
            rationale=rationale,
            supersedes_stipulation_id=supersedes_id,
            superseded_by_stipulation_id=None,
            supersession_reason=supersession_reason,
            created_at=self._now_str(),
            finalized_at=finalized_at,
        )

    @tool
    def draft_compliance_stipulation(
        self,
        case_ref: str,
        assessment_ref: dict,
        controlling: dict,
        rationale: str,
        superseded_comparison: Optional[dict] = None,
        diff_ref: Optional[str] = None,
        deadline_ref: Optional[str] = None,
    ) -> dict:
        """Create version 1 of a draft counsel determination for a case.

        The tool re-reads the controlling section in force at the current instant, derives
        the threshold, comparison operator, obligations and auto superseded comparison,
        and restates the projected concentration from the cited assessment reference as an
        exact normalized decimal. A raw probe reading with no saved assessment is refused.

        Args:
            case_ref: Case reference, MON-2026-0824 for the opening matter.
            assessment_ref: Cited HydroPlumeCalc assessment object with assessment_id,
                version, case_ref, projected_concentration, unit (ug/L or mg/L) and
                projected_arrival (ISO 8601 with offset).
            controlling: Controlling section ref {doc_id, section_id}; must exist and be
                in force now.
            rationale: Counsel's stated basis for the determination; stored and returned.
            superseded_comparison: Optional superseded section ref {doc_id, section_id};
                when omitted it is derived from the controlling section's supersedes link.
            diff_ref: Optional persisted diff_id that covers both the controlling and the
                superseded sections.
            deadline_ref: Optional persisted deadline_id whose citing_section is null or
                matches the controlling citation.

        Returns:
            Dict of the stored draft with stipulation_id, version, status, cited refs,
            threshold, measured, comparison_operator, exceedance and obligations.
        """
        if not isinstance(case_ref, str) or not case_ref.strip():
            return self._err("invalid_case_ref", "case_ref must be a non-empty string", "case_ref")
        case_ref = case_ref.strip()
        if not isinstance(rationale, str) or not rationale.strip():
            return self._err(
                "invalid_rationale", "rationale must be a non-empty string", "rationale"
            )
        problem = self._validate_assessment(assessment_ref)
        if problem is not None:
            return problem
        if assessment_ref["case_ref"].strip() != case_ref:
            return self._err(
                "assessment_case_mismatch",
                f"assessment_ref.case_ref {assessment_ref['case_ref']} does not match "
                f"case_ref {case_ref}",
                "assessment_ref",
            )

        ref, derived_comparison, problem = self._validate_controlling(controlling)
        if problem is not None:
            return problem

        comparison = derived_comparison
        if superseded_comparison is not None:
            if not isinstance(superseded_comparison, dict):
                return self._err(
                    "invalid_superseded_comparison",
                    "superseded_comparison must be an object {doc_id, section_id}",
                    "superseded_comparison",
                )
            sdoc = superseded_comparison.get("doc_id")
            ssec = superseded_comparison.get("section_id")
            if not isinstance(sdoc, str) or not isinstance(ssec, str):
                return self._err(
                    "invalid_superseded_comparison",
                    "superseded_comparison.doc_id and section_id must be strings",
                    "superseded_comparison",
                )
            if derived_comparison is None:
                return self._err(
                    "unsupported_comparison",
                    f"controlling section {ref.citation} supersedes no earlier section, so "
                    "no superseded_comparison may be recorded",
                    "superseded_comparison",
                )
            if (
                sdoc.strip() != derived_comparison.doc_id
                or ssec.strip() != derived_comparison.section_id
            ):
                return self._err(
                    "comparison_mismatch",
                    f"controlling section {ref.citation} supersedes "
                    f"{derived_comparison.citation}; supplied superseded_comparison "
                    f"{sdoc.strip()} §{ssec.strip()} does not match that link",
                    "superseded_comparison",
                )

        problem = self._validate_diff_ref(diff_ref, ref, comparison)
        if problem is not None:
            return problem
        problem = self._validate_deadline_ref(deadline_ref, ref)
        if problem is not None:
            return problem

        if self._active_stipulation(case_ref) is not None:
            existing = self._active_stipulation(case_ref)
            return self._err(
                "active_stipulation_exists",
                f"case {case_ref} already has an active stipulation "
                f"{existing.stipulation_id} (version {existing.version}); revise it with "
                "supersede_compliance_stipulation instead of drafting a second one",
                "case_ref",
            )

        stip_id = self._next_stipulation_id()
        record = self._build_stipulation(
            stipulation_id=stip_id,
            version=1,
            status="draft",
            case_ref=case_ref,
            assessment_ref=_assessment_model(assessment_ref),
            ref=ref,
            comparison=comparison,
            diff_ref=diff_ref.strip() if isinstance(diff_ref, str) else None,
            deadline_ref=deadline_ref.strip() if isinstance(deadline_ref, str) else None,
            rationale=rationale.strip(),
            supersedes_id=None,
            supersession_reason=None,
            finalized_at=None,
        )
        self.config.compliance_stipulations[stip_id] = record
        return record.model_dump()

    @tool
    def finalize_compliance_stipulation(self, stipulation_id: str) -> dict:
        """Promote a draft stipulation to final; final records become immutable.

        Args:
            stipulation_id: Draft stipulation identifier returned by
                draft_compliance_stipulation or listed by list_compliance_stipulations.

        Returns:
            The updated record with status "final", finalized_at set and all cited refs,
            threshold, measured, exceedance and obligations unchanged.
        """
        if not isinstance(stipulation_id, str) or not stipulation_id.strip():
            return self._err(
                "invalid_stipulation_id",
                "stipulation_id must be a non-empty string",
                "stipulation_id",
            )
        record = self.config.compliance_stipulations.get(stipulation_id.strip())
        if record is None:
            return self._err(
                "unknown_stipulation_id",
                f"unknown stipulation_id; available values are "
                f"{sorted(self.config.compliance_stipulations)}",
                "stipulation_id",
            )
        if record.status != "draft":
            return self._err(
                "not_draftable",
                f"{record.stipulation_id} is already {record.status} and cannot be finalized",
                "stipulation_id",
            )
        today = self._local_date()
        section = self._section(record.controlling.doc_id, record.controlling.section_id)
        if section is None:
            return self._err(
                "controlling_missing",
                f"controlling section {record.controlling.citation} is no longer available",
                "stipulation_id",
            )
        if section.effective_date > today or any(
            link.effective_date <= today for link in section.superseded_by
        ):
            return self._err(
                "controlling_superseded",
                f"controlling section {record.controlling.citation} is no longer in force "
                f"as of {today}; supersede the stipulation with the proper citation",
                "stipulation_id",
            )
        updated = record.model_copy(
            update={"status": "final", "finalized_at": self._now_str()}
        )
        self.config.compliance_stipulations[record.stipulation_id] = updated
        return updated.model_dump()

    @tool
    def supersede_compliance_stipulation(
        self,
        stipulation_id: str,
        reason: str,
        rationale: str,
        assessment_ref: Optional[dict] = None,
        controlling: Optional[dict] = None,
        diff_ref: Optional[str] = None,
        deadline_ref: Optional[str] = None,
    ) -> dict:
        """Replace a stipulation with the next numbered version, preserving the prior one.

        The prior version is retained as status "superseded" and remains readable; at
        least one basis field must actually change. Threshold, operator, exceedance and
        obligations are recomputed from the controlling section exactly as a draft is.

        Args:
            stipulation_id: Existing stipulation version to replace.
            reason: Non-empty reason for the supersession, stored on the new version.
            rationale: New counsel rationale stored on the replacement version.
            assessment_ref: Optional new cited assessment object; omitted inherits the
                prior one. When supplied it must carry the same keys as a draft.
            controlling: Optional new controlling section ref {doc_id, section_id}.
            diff_ref: Optional replacement diff_id.
            deadline_ref: Optional replacement deadline_id.

        Returns:
            The new numbered version with status, supersedes_stipulation_id,
            supersession_reason, recomputed exceedance and obligations; the prior version
            is retrievable by its own stipulation_id.
        """
        if not isinstance(stipulation_id, str) or not stipulation_id.strip():
            return self._err(
                "invalid_stipulation_id",
                "stipulation_id must be a non-empty string",
                "stipulation_id",
            )
        prior = self.config.compliance_stipulations.get(stipulation_id.strip())
        if prior is None:
            return self._err(
                "unknown_stipulation_id",
                f"unknown stipulation_id; available values are "
                f"{sorted(self.config.compliance_stipulations)}",
                "stipulation_id",
            )
        if prior.status == "superseded":
            return self._err(
                "already_superseded",
                f"{prior.stipulation_id} was already superseded by "
                f"{prior.superseded_by_stipulation_id}; supersede the current version "
                "instead",
                "stipulation_id",
            )
        if not isinstance(reason, str) or not reason.strip():
            return self._err("invalid_reason", "reason must be a non-empty string", "reason")
        if not isinstance(rationale, str) or not rationale.strip():
            return self._err(
                "invalid_rationale", "rationale must be a non-empty string", "rationale"
            )

        changed = False
        if assessment_ref is not None:
            problem = self._validate_assessment(assessment_ref)
            if problem is not None:
                return problem
            if assessment_ref["case_ref"].strip() != prior.case_ref:
                return self._err(
                    "assessment_case_mismatch",
                    f"assessment_ref.case_ref {assessment_ref['case_ref']} does not match "
                    f"case_ref {prior.case_ref}",
                    "assessment_ref",
                )
            new_assessment = _assessment_model(assessment_ref)
            if new_assessment != prior.assessment_ref:
                changed = True
        else:
            new_assessment = prior.assessment_ref

        if controlling is not None:
            ref, comparison, problem = self._validate_controlling(controlling)
            if problem is not None:
                return problem
            if ref != prior.controlling:
                changed = True
        else:
            ref, comparison, problem = self._validate_controlling(
                {
                    "doc_id": prior.controlling.doc_id,
                    "section_id": prior.controlling.section_id,
                }
            )
            if problem is not None:
                return problem

        if diff_ref is not None:
            if not isinstance(diff_ref, str) or not diff_ref.strip():
                return self._err(
                    "invalid_diff_ref", "diff_ref must be a non-empty string", "diff_ref"
                )
            problem = self._validate_diff_ref(diff_ref, ref, comparison)
            if problem is not None:
                return problem
            if diff_ref.strip() != (prior.diff_ref or ""):
                changed = True
            new_diff_ref = diff_ref.strip()
        else:
            new_diff_ref = prior.diff_ref

        if deadline_ref is not None:
            if not isinstance(deadline_ref, str) or not deadline_ref.strip():
                return self._err(
                    "invalid_deadline_ref",
                    "deadline_ref must be a non-empty string",
                    "deadline_ref",
                )
            problem = self._validate_deadline_ref(deadline_ref, ref)
            if problem is not None:
                return problem
            if deadline_ref.strip() != (prior.deadline_ref or ""):
                changed = True
            new_deadline_ref = deadline_ref.strip()
        else:
            new_deadline_ref = prior.deadline_ref

        problem = self._validate_diff_ref(new_diff_ref, ref, comparison)
        if problem is not None:
            return problem
        problem = self._validate_deadline_ref(new_deadline_ref, ref)
        if problem is not None:
            return problem

        if not changed:
            return self._err(
                "no_changed_basis",
                "provide at least one changed assessment_ref, controlling, diff_ref or "
                "deadline_ref; re-saving an identical basis is not a supersession",
                "reason",
            )

        new_id = self._next_stipulation_id()
        new_status = "final" if prior.status == "final" else "draft"
        record = self._build_stipulation(
            stipulation_id=new_id,
            version=prior.version + 1,
            status=new_status,
            case_ref=prior.case_ref,
            assessment_ref=new_assessment,
            ref=ref,
            comparison=comparison,
            diff_ref=new_diff_ref,
            deadline_ref=new_deadline_ref,
            rationale=rationale.strip(),
            supersedes_id=prior.stipulation_id,
            supersession_reason=reason.strip(),
            finalized_at=self._now_str() if new_status == "final" else None,
        )
        prior_updated = prior.model_copy(
            update={
                "status": "superseded",
                "superseded_by_stipulation_id": new_id,
            }
        )
        self.config.compliance_stipulations[prior.stipulation_id] = prior_updated
        self.config.compliance_stipulations[new_id] = record
        return record.model_dump()

    @tool
    def get_compliance_stipulation(self, stipulation_id: str) -> dict:
        """Read one stipulation version by id.

        Args:
            stipulation_id: Identifier from draft, supersede, finalize or list, such as
                STIP-2026-0824-01.

        Returns:
            Dict with stipulation_id, version, status, case_ref, assessment_ref,
            controlling, superseded_comparison, diff_ref, deadline_ref, threshold,
            measured, comparison_operator, exceedance, obligations, rationale,
            supersession links and timestamps.
        """
        if not isinstance(stipulation_id, str) or not stipulation_id.strip():
            return self._err(
                "invalid_stipulation_id",
                "stipulation_id must be a non-empty string",
                "stipulation_id",
            )
        record = self.config.compliance_stipulations.get(stipulation_id.strip())
        if record is None:
            return self._err(
                "unknown_stipulation_id",
                f"unknown stipulation_id; available values are "
                f"{sorted(self.config.compliance_stipulations)}",
                "stipulation_id",
            )
        return record.model_dump()

    @tool
    def list_compliance_stipulations(self, case_ref: Optional[str] = None) -> dict:
        """List stipulation versions and status for a case, newest version first.

        Args:
            case_ref: Optional case reference filter such as MON-2026-0824; omit to list
                every case.

        Returns:
            Dict with stipulations rows holding stipulation_id, version, status,
            is_current, controlling_citation, threshold, measured, exceedance,
            obligations, superseded_by_stipulation_id and created_at.
        """
        if case_ref is not None:
            if not isinstance(case_ref, str) or not case_ref.strip():
                return self._err(
                    "invalid_case_ref",
                    "case_ref must be a non-empty string when supplied",
                    "case_ref",
                )
            case_ref = case_ref.strip()
            known = {s.case_ref for s in self.config.compliance_stipulations.values()}
            if case_ref not in known:
                return self._err(
                    "unknown_case_ref",
                    f"no stipulations exist for case_ref {case_ref}; known case_ref values "
                    f"are {sorted(known)}",
                    "case_ref",
                )

        rows = []
        grouped: Dict[str, List[ComplianceStipulation]] = {}
        for record in self.config.compliance_stipulations.values():
            if case_ref is not None and record.case_ref != case_ref:
                continue
            grouped.setdefault(record.case_ref, []).append(record)
        for cid in sorted(grouped.keys()):
            versions = sorted(grouped[cid], key=lambda s: s.version, reverse=True)
            current = next(
                (v for v in versions if v.status in ("draft", "final")), None
            )
            for record in versions:
                rows.append(
                    {
                        "stipulation_id": record.stipulation_id,
                        "version": record.version,
                        "status": record.status,
                        "is_current": current is not None
                        and record.stipulation_id == current.stipulation_id,
                        "controlling_citation": record.controlling.citation,
                        "threshold": record.threshold.model_dump(),
                        "measured": record.measured.model_dump(),
                        "exceedance": record.exceedance,
                        "obligations": list(record.obligations),
                        "superseded_by_stipulation_id": record.superseded_by_stipulation_id,
                        "created_at": record.created_at,
                    }
                )
        return {"stipulations": rows}


# ---------------------------------------------------------------------------
# Authoring policy
# ---------------------------------------------------------------------------

AUTHORING_POLICY = {
    "seed": [
        "/current_time",
        "/regulatory_documents",
        "/regulation_sections",
        "/contract_documents",
        "/statutory_calendar",
        "/clause_diff_reports",
        "/legal_deadlines",
        "/compliance_stipulations",
    ],
    "advance": ["/current_time"],
    "protected": [
        "/diff_seq",
        "/deadline_seq",
        "/stipulation_seq",
    ],
    "collections": {
        "/regulatory_documents": {"key": "doc_id"},
        "/clause_diff_reports": {"key": "diff_id"},
        "/legal_deadlines": {"key": "deadline_id"},
        "/compliance_stipulations": {"key": "stipulation_id"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed and Advance authors."""
    if not isinstance(after, dict):
        raise ValueError("authored state must be a JSON object")

    docs = after.get("regulatory_documents") or {}
    sections = after.get("regulation_sections") or {}

    if not docs:
        raise ValueError("/regulatory_documents must keep the seeded regulatory documents")

    for key, doc in docs.items():
        if not isinstance(doc, dict):
            raise ValueError(f"regulatory_documents[{key}] must be an object")
        if doc.get("doc_id") != key:
            raise ValueError(
                f"regulatory_documents[{key}].doc_id must equal its key, got "
                f"{doc.get('doc_id')!r}"
            )
        eff = doc.get("effective_date")
        try:
            parsed = datetime.strptime(str(eff), "%Y-%m-%d").date()
        except ValueError as exc:
            raise ValueError(
                f"regulatory_documents[{key}].effective_date must be YYYY-MM-DD, got {eff!r}"
            ) from exc
        if parsed.isoformat() != str(eff):
            raise ValueError(
                f"regulatory_documents[{key}].effective_date must be a padded YYYY-MM-DD date"
            )
        for side_key in ("supersedes", "superseded_by", "amends"):
            for link in doc.get(side_key) or []:
                if not isinstance(link, dict):
                    raise ValueError(
                        f"regulatory_documents[{key}].{side_key} entries must be objects"
                    )
                target = link.get("doc_id")
                if target is not None and target != key and target not in docs:
                    raise ValueError(
                        f"regulatory_documents[{key}].{side_key} references unknown doc_id "
                        f"{target!r}; known doc_ids are {sorted(docs)}"
                    )

    for key, sec in sections.items():
        if not isinstance(sec, dict):
            raise ValueError(f"regulation_sections[{key}] must be an object")
        doc_id = sec.get("doc_id")
        section_id = sec.get("section_id")
        if key != f"{doc_id}|{section_id}":
            raise ValueError(
                f"regulation_sections[{key}] must be keyed '<doc_id>|<section_id>', got "
                f"doc_id={doc_id!r} section_id={section_id!r}"
            )
        if doc_id not in docs:
            raise ValueError(
                f"regulation_sections[{key}].doc_id {doc_id!r} has no regulatory document; "
                f"known doc_ids are {sorted(docs)}"
            )
        if docs[doc_id].get("effective_date") != sec.get("effective_date"):
            raise ValueError(
                f"regulation_sections[{key}].effective_date {sec.get('effective_date')!r} "
                f"must match its document effective_date "
                f"{docs[doc_id].get('effective_date')!r}"
            )
        for side_key in ("supersedes", "superseded_by", "amends"):
            for link in sec.get(side_key) or []:
                if not isinstance(link, dict):
                    raise ValueError(
                        f"regulation_sections[{key}].{side_key} entries must be objects"
                    )
                target_doc = link.get("doc_id")
                target_sec = link.get("section_id")
                if target_doc == doc_id and target_sec == section_id:
                    continue
                if f"{target_doc}|{target_sec}" not in sections:
                    raise ValueError(
                        f"regulation_sections[{key}].{side_key} references unknown section "
                        f"{target_doc} §{target_sec}; it is not present in "
                        "/regulation_sections"
                    )

    # Supersession must be recorded symmetrically so the trap is discoverable from
    # either entry point.
    for key, sec in sections.items():
        for link in sec.get("superseded_by") or []:
            target_key = f"{link.get('doc_id')}|{link.get('section_id')}"
            target = sections.get(target_key)
            if target is None:
                continue
            back = {
                (r.get("doc_id"), r.get("section_id"))
                for r in target.get("supersedes") or []
            }
            if (sec.get("doc_id"), sec.get("section_id")) not in back:
                raise ValueError(
                    f"regulation_sections[{key}] is superseded_by {target_key}, so "
                    f"regulation_sections[{target_key}].supersedes must list "
                    f"{sec.get('doc_id')} §{sec.get('section_id')}"
                )

    contracts = after.get("contract_documents") or {}
    for key, doc in contracts.items():
        if not isinstance(doc, dict):
            raise ValueError(f"contract_documents[{key}] must be an object")
        if key != f"{doc.get('contract_id')}|{doc.get('version')}":
            raise ValueError(
                f"contract_documents[{key}] must be keyed '<contract_id>|<version>', got "
                f"contract_id={doc.get('contract_id')!r} version={doc.get('version')!r}"
            )

    return None


# ---------------------------------------------------------------------------
# Schema attribution
# ---------------------------------------------------------------------------

DATABASE_SCHEMA = [
    SectionRef,
    ThresholdValue,
    Paragraph,
    RegulatoryDocument,
    RegulationSection,
    ContractClause,
    ContractDocument,
    DiffSide,
    OperandChange,
    DiffRow,
    AmbiguousPairing,
    ClauseDiffReport,
    DeadlineTrigger,
    DeadlineDuration,
    DeadlineAdjustment,
    HolidayHit,
    LegalDeadline,
    StatutoryCalendarEntry,
    AssessmentRef,
    ControllingRef,
    SupersededComparison,
    ComplianceStipulation,
    MainModel,
]

TOOL_CLASS = ClauseDiffBench
