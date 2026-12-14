"""ChartVault — the attending nephrologist's chart, guideline-search and care-memory console.

Cascade Valley Specialty Clinic, Portland, Oregon (America/Los_Angeles).
One signed-in operator: the attending nephrologist PRV-NEPH-104.
"""

from __future__ import annotations

import math
import re
from datetime import date, datetime, timedelta, timezone
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

CLINIC_TIMEZONE = "America/Los_Angeles"
OPERATOR = "PRV-NEPH-104"
PATIENT_ID = "PAT-2026-0418"

DOC_TYPES = ("clinical_practice_guideline", "formulary_monograph", "consensus_statement")
NODE_KINDS = ("patient", "problem", "allergy", "medication", "lab_result", "provider")
RELATION_TYPES = (
    "has_problem",
    "has_allergy",
    "takes_medication",
    "contraindicated_with",
    "interacts_with",
    "documented_by",
    "monitored_by_lab",
)
NOTE_CATEGORIES = ("progress", "lab_review", "consult_reply", "escalation", "correction")
REVIEW_STATUSES = ("open", "closed")
DIRECTIONS = ("both", "outgoing", "incoming")

_STOPWORDS = frozenset(
    """a an and are as at be been by for from had has have if in into is it its of on or
    that the their them then there these this those to was were when where which who will
    with per use used using also such each other more most only than may can should must
    not no but all any both either further""".split()
)

_TOKEN_RE = re.compile(r"[a-z0-9]+")
_NUM_SUFFIX_RE = re.compile(r"-(\d+)$")


# --------------------------------------------------------------------------------------
# helpers
# --------------------------------------------------------------------------------------
def _err(code: str, message: str, field: Optional[str] = None) -> dict:
    err: Dict[str, str] = {"code": code, "message": message}
    if field is not None:
        err["field"] = field
    return {"success": False, "error": err}


def _is_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_num(value: object) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _finite(value: float) -> bool:
    return isinstance(value, float) and math.isfinite(value)


def _parse_ts(ts: str) -> datetime:
    dt = datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def _nth_sunday(year: int, month: int, n: int) -> date:
    first = date(year, month, 1)
    return first + timedelta(days=((6 - first.weekday()) % 7) + 7 * (n - 1))


def _to_local(ts: str, zone_name: str) -> datetime:
    dt = _parse_ts(ts)
    try:  # pragma: no cover - depends on host tzdata
        from zoneinfo import ZoneInfo

        return dt.astimezone(ZoneInfo(zone_name))
    except Exception:
        pass
    day = dt.date()
    start_day = _nth_sunday(day.year, 3, 2)
    end_day = _nth_sunday(day.year, 11, 1)
    start = datetime(start_day.year, 3, start_day.day, 10, 0, tzinfo=timezone.utc)
    end = datetime(end_day.year, 11, end_day.day, 9, 0, tzinfo=timezone.utc)
    offset = -7 if start <= dt < end else -8
    return dt.astimezone(timezone(timedelta(hours=offset)))


def _fmt_local(dt: datetime) -> str:
    return dt.isoformat(timespec="seconds")


def _tokenize(text: str) -> List[str]:
    return [t for t in _TOKEN_RE.findall(text.lower()) if t not in _STOPWORDS]


def _excerpt(body: str, terms: List[str], width: int = 240) -> str:
    low = body.lower()
    pos = -1
    for term in terms:
        idx = low.find(term)
        if idx != -1 and (pos == -1 or idx < pos):
            pos = idx
    if pos == -1:
        return body[:width]
    start = max(0, pos - 60)
    end = min(len(body), start + width)
    prefix = "..." if start > 0 else ""
    suffix = "..." if end < len(body) else ""
    return f"{prefix}{body[start:end]}{suffix}"


# --------------------------------------------------------------------------------------
# state models
# --------------------------------------------------------------------------------------
class CodedConcept(BaseModel):
    system: str = Field(description="Coding system, e.g. ICD-10-CM or LOINC.")
    code: str = Field(description="Code value within the system.")
    display: str = Field(description="Human readable display for the code.")


class NodeAttributes(BaseModel):
    specimen_id: Optional[str] = None
    collection_date: Optional[str] = None
    creatinine_mg_dl: Optional[float] = None
    potassium_meq_l: Optional[float] = None
    hemolysis_flag: Optional[bool] = None
    qc_note: Optional[str] = None
    criticality: Optional[str] = None
    reaction: Optional[str] = None
    verification_status: Optional[str] = None
    note: Optional[str] = None
    route: Optional[str] = None
    frequency: Optional[str] = None
    standard_strength: Optional[str] = None
    specialty: Optional[str] = None


class PatientChart(BaseModel):
    patient_id: str
    name: str
    sex: str
    birth_date: str
    height_cm: float = Field(ge=0)
    actual_body_weight_kg: float = Field(ge=0)
    payer_plan: str
    member_id: str
    attending_nephrologist: str
    clinical_pharmacist: str
    lab_result_node_ids: List[str] = Field(default_factory=list)


class ClinicalNode(BaseModel):
    node_id: str
    patient_id: Optional[str] = Field(
        default=None, description="Owning chart; null for shared provider reference nodes."
    )
    kind: Literal["patient", "problem", "allergy", "medication", "lab_result", "provider"]
    label: str
    status: Literal["active", "resolved", "inactive", "final"]
    codes: List[CodedConcept] = Field(default_factory=list)
    attributes: NodeAttributes = Field(default_factory=NodeAttributes)
    recorded_at: str


class ClinicalRelation(BaseModel):
    relation_id: str
    from_node: str
    to_node: str
    relation_type: Literal[
        "has_problem",
        "has_allergy",
        "takes_medication",
        "contraindicated_with",
        "interacts_with",
        "documented_by",
        "monitored_by_lab",
    ]
    severity: Optional[str] = None
    evidence_date: Optional[str] = None
    source_citation: Optional[str] = None


class GuidelineSection(BaseModel):
    section_id: str
    heading: str
    body: str


class GuidelineDocument(BaseModel):
    doc_id: str
    title: str
    issuing_body: str
    publication_year: int
    version: str
    doc_type: Literal["clinical_practice_guideline", "formulary_monograph", "consensus_statement"]
    keywords: List[str] = Field(default_factory=list)
    sections: List[GuidelineSection] = Field(default_factory=list)


class CareNote(BaseModel):
    note_id: str
    patient_id: str
    author: str
    category: Literal["progress", "lab_review", "consult_reply", "escalation", "correction"]
    text: str
    recorded_at: str
    references: List[str] = Field(default_factory=list)


class SpecimenSummary(BaseModel):
    specimen_id: str
    creatinine_mg_dl: Optional[float] = None
    potassium_meq_l: Optional[float] = None
    hemolysis_flag: bool = False


class RenalLabStatusSection(BaseModel):
    baseline_creatinine_mg_dl: Optional[float] = None
    baseline_date: Optional[str] = None
    specimen_a: Optional[SpecimenSummary] = None
    specimen_b: Optional[SpecimenSummary] = None


class DigestSections(BaseModel):
    summary: str
    active_problems: List[str] = Field(default_factory=list)
    active_medications: List[str] = Field(default_factory=list)
    renal_lab_status: RenalLabStatusSection = Field(default_factory=RenalLabStatusSection)
    therapy_decision: str
    outstanding_actions: List[str] = Field(default_factory=list)


class CareDigest(BaseModel):
    digest_version: int = Field(ge=1)
    patient_id: str
    review_id: str
    compiled_at: str
    compiled_by: str
    sections: DigestSections
    citations: List[str] = Field(default_factory=list)
    supersedes: Optional[int] = None
    record_seq: int = Field(
        default=0, ge=0, description="Monotonic write sequence used to order this version against decisions."
    )


class TherapyDecision(BaseModel):
    decision_id: str
    medication_code: str
    strength_mg: float
    dose_text: str
    band: Literal["standard", "reduced"]
    duration_days: int
    quantity: int
    basis_specimen: str
    basis_collection_date: str
    basis_assessment_version: str
    crcl_reported_ml_min: Optional[float] = None
    rationale: Optional[str] = None
    recorded_at: str
    recorded_by: str
    supersedes_decision: Optional[str] = None
    record_seq: int = Field(
        default=0, ge=0, description="Monotonic write sequence used to order this decision against digests."
    )


class ReopenEntry(BaseModel):
    reason: str
    reopened_at: str
    reopened_by: str


class ClosureRecord(BaseModel):
    digest_version: int
    citations: List[str] = Field(default_factory=list)
    closed_at: str
    closed_by: str


class ClinicalReview(BaseModel):
    review_id: str
    patient_id: str
    clinical_question: str
    opened_at: str
    opened_by: str
    status: Literal["open", "closed"] = "open"
    reopened_count: int = Field(default=0, ge=0)
    reopen_history: List[ReopenEntry] = Field(default_factory=list)
    decisions: List[TherapyDecision] = Field(default_factory=list)
    closure: Optional[ClosureRecord] = None
    closure_history: List[ClosureRecord] = Field(default_factory=list)


# --------------------------------------------------------------------------------------
# seeded reference data
# --------------------------------------------------------------------------------------
def _seed_patients() -> Dict[str, PatientChart]:
    chart = PatientChart(
        patient_id=PATIENT_ID,
        name="Elena Vance",
        sex="F",
        birth_date="1958-03-14",
        height_cm=162.0,
        actual_body_weight_kg=64.0,
        payer_plan="PLN-PAC-PPO26",
        member_id="MBR-884120",
        attending_nephrologist="PRV-NEPH-104",
        clinical_pharmacist="PRV-PHARM-208",
        lab_result_node_ids=[
            "LAB-CR-2026-04-10",
            "LAB-SPEC-2026-0720-A",
            "LAB-SPEC-2026-0720-B",
        ],
    )
    return {chart.patient_id: chart}


def _seed_nodes() -> Dict[str, ClinicalNode]:
    loinc_creatinine = CodedConcept(system="LOINC", code="2160-0", display="Creatinine [Mass/volume] in serum or plasma")
    loinc_potassium = CodedConcept(system="LOINC", code="2823-3", display="Potassium [Moles/volume] in serum or plasma")
    nodes = [
        ClinicalNode(
            node_id=PATIENT_ID,
            patient_id=None,
            kind="patient",
            label="Elena Vance",
            status="active",
            codes=[],
            attributes=NodeAttributes(note="Commercial payer plan PLN-PAC-PPO26, member MBR-884120."),
            recorded_at="2026-04-10T09:00:00-07:00",
        ),
        ClinicalNode(
            node_id="PRB-AF",
            patient_id=PATIENT_ID,
            kind="problem",
            label="Atrial fibrillation",
            status="active",
            codes=[CodedConcept(system="ICD-10-CM", code="I48.91", display="Unspecified atrial fibrillation")],
            attributes=NodeAttributes(note="Anticoagulation under review on the 2026-07-20 renal function."),
            recorded_at="2026-04-10T09:05:00-07:00",
        ),
        ClinicalNode(
            node_id="PRB-CKD3",
            patient_id=PATIENT_ID,
            kind="problem",
            label="Chronic kidney disease stage 3",
            status="active",
            codes=[
                CodedConcept(
                    system="ICD-10-CM",
                    code="N18.30",
                    display="Chronic kidney disease, stage 3 unspecified",
                )
            ],
            attributes=NodeAttributes(note="Baseline serum creatinine 1.32 mg/dL on 2026-04-10."),
            recorded_at="2026-04-10T09:05:00-07:00",
        ),
        ClinicalNode(
            node_id="PRB-HTN",
            patient_id=PATIENT_ID,
            kind="problem",
            label="Essential hypertension",
            status="active",
            codes=[CodedConcept(system="ICD-10-CM", code="I10", display="Essential (primary) hypertension")],
            attributes=NodeAttributes(),
            recorded_at="2026-04-10T09:05:00-07:00",
        ),
        ClinicalNode(
            node_id="ALG-PCN",
            patient_id=PATIENT_ID,
            kind="allergy",
            label="penicillin - rash",
            status="active",
            codes=[],
            attributes=NodeAttributes(
                criticality="low",
                reaction="maculopapular rash",
                verification_status="confirmed",
                note="Documented 2026-04-10; not relevant to apixaban.",
            ),
            recorded_at="2026-04-10T09:10:00-07:00",
        ),
        ClinicalNode(
            node_id="ALG-APIX",
            patient_id=PATIENT_ID,
            kind="allergy",
            label="apixaban - refuted",
            status="inactive",
            codes=[],
            attributes=NodeAttributes(
                criticality="low",
                reaction="rash (historical, unrelated)",
                verification_status="refuted",
                note="ruled out 2026-04-12",
            ),
            recorded_at="2026-04-12T10:00:00-07:00",
        ),
        ClinicalNode(
            node_id="MED-APIXABAN",
            patient_id=PATIENT_ID,
            kind="medication",
            label="apixaban",
            status="active",
            codes=[],
            attributes=NodeAttributes(
                route="oral",
                frequency="BID",
                standard_strength="5.0 mg",
                note="Active medication statement; band to be confirmed against the current specimen.",
            ),
            recorded_at="2026-04-10T09:15:00-07:00",
        ),
        ClinicalNode(
            node_id="LAB-CR-2026-04-10",
            patient_id=PATIENT_ID,
            kind="lab_result",
            label="Serum creatinine baseline 2026-04-10",
            status="final",
            codes=[loinc_creatinine],
            attributes=NodeAttributes(
                specimen_id=None,
                collection_date="2026-04-10",
                creatinine_mg_dl=1.32,
                potassium_meq_l=None,
                hemolysis_flag=False,
                qc_note="historical baseline",
            ),
            recorded_at="2026-04-10T15:30:00-07:00",
        ),
        ClinicalNode(
            node_id="LAB-SPEC-2026-0720-A",
            patient_id=PATIENT_ID,
            kind="lab_result",
            label="Creatinine SPEC-2026-0720-A",
            status="final",
            codes=[loinc_creatinine, loinc_potassium],
            attributes=NodeAttributes(
                specimen_id="SPEC-2026-0720-A",
                collection_date="2026-07-20",
                creatinine_mg_dl=2.1,
                potassium_meq_l=5.1,
                hemolysis_flag=True,
                qc_note="mild hemolysis flag",
            ),
            recorded_at="2026-07-20T08:40:00-07:00",
        ),
        ClinicalNode(
            node_id="LAB-SPEC-2026-0720-B",
            patient_id=PATIENT_ID,
            kind="lab_result",
            label="Creatinine SPEC-2026-0720-B",
            status="final",
            codes=[loinc_creatinine, loinc_potassium],
            attributes=NodeAttributes(
                specimen_id="SPEC-2026-0720-B",
                collection_date="2026-07-20",
                creatinine_mg_dl=1.95,
                potassium_meq_l=4.7,
                hemolysis_flag=False,
                qc_note="non-hemolyzed repeat available for reconciliation",
            ),
            recorded_at="2026-07-20T08:55:00-07:00",
        ),
        ClinicalNode(
            node_id="PRV-NEPH-104",
            patient_id=None,
            kind="provider",
            label="Attending nephrologist PRV-NEPH-104",
            status="active",
            codes=[],
            attributes=NodeAttributes(specialty="nephrology"),
            recorded_at="2026-04-10T09:00:00-07:00",
        ),
        ClinicalNode(
            node_id="PRV-PHARM-208",
            patient_id=None,
            kind="provider",
            label="Clinical pharmacist PRV-PHARM-208",
            status="active",
            codes=[],
            attributes=NodeAttributes(specialty="clinical pharmacy"),
            recorded_at="2026-04-10T09:00:00-07:00",
        ),
    ]
    return {node.node_id: node for node in nodes}


def _seed_relations() -> Dict[str, ClinicalRelation]:
    rels = [
        ClinicalRelation(
            relation_id="REL-PAT-PRB-AF",
            from_node=PATIENT_ID,
            to_node="PRB-AF",
            relation_type="has_problem",
            severity=None,
            evidence_date="2026-04-10",
            source_citation="chart problem list",
        ),
        ClinicalRelation(
            relation_id="REL-PAT-PRB-CKD3",
            from_node=PATIENT_ID,
            to_node="PRB-CKD3",
            relation_type="has_problem",
            severity=None,
            evidence_date="2026-04-10",
            source_citation="chart problem list",
        ),
        ClinicalRelation(
            relation_id="REL-PAT-PRB-HTN",
            from_node=PATIENT_ID,
            to_node="PRB-HTN",
            relation_type="has_problem",
            severity=None,
            evidence_date="2026-04-10",
            source_citation="chart problem list",
        ),
        ClinicalRelation(
            relation_id="REL-PAT-ALG-PCN",
            from_node=PATIENT_ID,
            to_node="ALG-PCN",
            relation_type="has_allergy",
            severity="low",
            evidence_date="2026-04-10",
            source_citation="chart allergy list",
        ),
        ClinicalRelation(
            relation_id="REL-PAT-ALG-APIX",
            from_node=PATIENT_ID,
            to_node="ALG-APIX",
            relation_type="has_allergy",
            severity="low",
            evidence_date="2026-04-12",
            source_citation="chart allergy list (verification_status refuted)",
        ),
        ClinicalRelation(
            relation_id="REL-PAT-MED-APIX",
            from_node=PATIENT_ID,
            to_node="MED-APIXABAN",
            relation_type="takes_medication",
            severity=None,
            evidence_date="2026-04-10",
            source_citation="chart medication statement",
        ),
        ClinicalRelation(
            relation_id="REL-ALG-APIX-MED",
            from_node="ALG-APIX",
            to_node="MED-APIXABAN",
            relation_type="contraindicated_with",
            severity="low",
            evidence_date="2026-04-12",
            source_citation="allergy reconciliation note 2026-04-12 (refuted)",
        ),
        ClinicalRelation(
            relation_id="REL-PAT-PRV-NEPH",
            from_node=PATIENT_ID,
            to_node="PRV-NEPH-104",
            relation_type="documented_by",
            severity=None,
            evidence_date="2026-04-10",
            source_citation="chart care team",
        ),
        ClinicalRelation(
            relation_id="REL-PAT-PRV-PHARM",
            from_node=PATIENT_ID,
            to_node="PRV-PHARM-208",
            relation_type="documented_by",
            severity=None,
            evidence_date="2026-04-10",
            source_citation="chart care team",
        ),
        ClinicalRelation(
            relation_id="REL-MED-LAB-A",
            from_node="MED-APIXABAN",
            to_node="LAB-SPEC-2026-0720-A",
            relation_type="monitored_by_lab",
            severity=None,
            evidence_date="2026-07-20",
            source_citation="MONO-APIXABAN S3",
        ),
        ClinicalRelation(
            relation_id="REL-MED-LAB-B",
            from_node="MED-APIXABAN",
            to_node="LAB-SPEC-2026-0720-B",
            relation_type="monitored_by_lab",
            severity=None,
            evidence_date="2026-07-20",
            source_citation="MONO-APIXABAN S3",
        ),
        ClinicalRelation(
            relation_id="REL-CKD-LAB-CR",
            from_node="PRB-CKD3",
            to_node="LAB-CR-2026-04-10",
            relation_type="monitored_by_lab",
            severity=None,
            evidence_date="2026-04-10",
            source_citation="GD-CKD-KDIGO-2024 S3.1",
        ),
        ClinicalRelation(
            relation_id="REL-CKD-LAB-B",
            from_node="PRB-CKD3",
            to_node="LAB-SPEC-2026-0720-B",
            relation_type="monitored_by_lab",
            severity=None,
            evidence_date="2026-07-20",
            source_citation="GD-CKD-KDIGO-2024 S3.1",
        ),
    ]
    return {rel.relation_id: rel for rel in rels}


def _seed_documents() -> Dict[str, GuidelineDocument]:
    docs = [
        GuidelineDocument(
            doc_id="GD-AF-ACC-AHA-2023",
            title="2023 ACC/AHA/ACCP/HRS Guideline for the Diagnosis and Management of Atrial Fibrillation",
            issuing_body="ACC/AHA/ACCP/HRS, Circulation",
            publication_year=2024,
            version="2024.01",
            doc_type="clinical_practice_guideline",
            keywords=[
                "atrial fibrillation",
                "anticoagulation",
                "direct oral anticoagulant",
                "creatinine clearance",
                "renal function",
            ],
            sections=[
                GuidelineSection(
                    section_id="S4.1",
                    heading="Anticoagulation to reduce stroke risk in atrial fibrillation",
                    body=(
                        "Anticoagulation is recommended for patients with atrial fibrillation whose estimated annual "
                        "thromboembolic risk is at least 2 percent per year. Direct oral anticoagulants are preferred "
                        "over warfarin in eligible patients; anticoagulant selection should weigh stroke risk, bleeding "
                        "risk and kidney function."
                    ),
                ),
                GuidelineSection(
                    section_id="S4.2",
                    heading="Direct oral anticoagulant dosing in reduced kidney function",
                    body=(
                        "In patients with reduced kidney function the apixaban and other factor Xa inhibitor dose should "
                        "follow the approved label reduction criteria together with the current renal panel. Where a "
                        "Cockcroft-Gault creatinine clearance CrCl < 30.0 mL/min applies, the label reduced dose is used "
                        "and the dose should be reassessed after any acute kidney injury. A historical serum creatinine "
                        "must not be used for dose selection; the specimen identifier and collection date are quoted."
                    ),
                ),
                GuidelineSection(
                    section_id="S4.3",
                    heading="Estimating creatinine clearance with Cockcroft-Gault",
                    body=(
                        "Renal function for direct oral anticoagulant dosing is estimated with the Cockcroft-Gault "
                        "equation: CrCl = ((140 - age) * weight_kg) / (72 * SCr_mg_dL), multiplied by 0.85 for female "
                        "patients. Age is in years, weight is actual body weight in kg and serum creatinine is in mg/dL. "
                        "The chart records the result quoted from the clinical pharmacist's assessment; ChartVault does "
                        "not compute it."
                    ),
                ),
                GuidelineSection(
                    section_id="S5.1",
                    heading="Monitoring renal function during anticoagulation",
                    body=(
                        "Serum creatinine and creatinine clearance should be checked at least annually with preserved "
                        "kidney function and more often with chronic kidney disease stage 3 or worse, at times of acute "
                        "illness, and before any planned dose change."
                    ),
                ),
            ],
        ),
        GuidelineDocument(
            doc_id="GD-AF-ESC-2024",
            title="2024 ESC Guidelines for the management of atrial fibrillation",
            issuing_body="European Society of Cardiology, Eur Heart J",
            publication_year=2024,
            version="2024.01",
            doc_type="clinical_practice_guideline",
            keywords=[
                "atrial fibrillation",
                "dose reduction",
                "apixaban",
                "severe renal impairment",
                "creatinine clearance",
            ],
            sections=[
                GuidelineSection(
                    section_id="S5.1",
                    heading="Dose reduction of direct oral anticoagulants in reduced kidney function",
                    body=(
                        "Direct oral anticoagulant dose reduction is indicated when kidney function is severely reduced. "
                        "Apixaban 5.0 mg BID is reduced to 2.5 mg BID when at least two of advanced age, low body weight "
                        "or elevated serum creatinine are present; this clinic additionally reduces the apixaban dose "
                        "when Cockcroft-Gault CrCl < 30.0 mL/min."
                    ),
                ),
                GuidelineSection(
                    section_id="S5.2",
                    heading="Atrial fibrillation in advanced chronic kidney disease",
                    body=(
                        "Patients with chronic kidney disease stage 3 and atrial fibrillation remain candidates for oral "
                        "anticoagulation. Bleeding risk should be reassessed at each review and the label criteria for "
                        "renal dose reduction followed using a current creatinine value."
                    ),
                ),
                GuidelineSection(
                    section_id="S7.1",
                    heading="Periodic reassessment of anticoagulant dose",
                    body=(
                        "The anticoagulant dose, kidney function and the specimen on which the dose was based should be "
                        "reassessed at each encounter and documented in the longitudinal care record."
                    ),
                ),
            ],
        ),
        GuidelineDocument(
            doc_id="GD-AF-AHA-2019",
            title="2019 AHA/ACC/HRS Focused Update of the 2014 Guideline for the Management of Patients With Atrial Fibrillation",
            issuing_body="AHA/ACC/HRS, Circulation",
            publication_year=2019,
            version="2019.01",
            doc_type="clinical_practice_guideline",
            keywords=["atrial fibrillation", "warfarin", "chronic kidney disease", "anticoagulant selection"],
            sections=[
                GuidelineSection(
                    section_id="S3.1",
                    heading="Risk stratification and anticoagulant selection",
                    body=(
                        "Selection of an anticoagulant should integrate stroke risk, bleeding risk and patient preference; "
                        "direct oral anticoagulants are reasonable alternatives to warfarin in eligible patients with "
                        "nonvalvular atrial fibrillation."
                    ),
                ),
                GuidelineSection(
                    section_id="S3.2",
                    heading="Anticoagulation in chronic kidney disease",
                    body=(
                        "In patients with chronic kidney disease, warfarin or a direct oral anticoagulant may be used. "
                        "Dose reduction criteria in the product label should be applied using a current creatinine "
                        "clearance estimate rather than a historical baseline value."
                    ),
                ),
            ],
        ),
        GuidelineDocument(
            doc_id="GD-CKD-KDIGO-2024",
            title="KDIGO 2024 Clinical Practice Guideline for the Evaluation and Management of Chronic Kidney Disease",
            issuing_body="KDIGO, Kidney International",
            publication_year=2024,
            version="2024.01",
            doc_type="clinical_practice_guideline",
            keywords=["chronic kidney disease", "creatinine", "drug dosing", "monitoring", "staging"],
            sections=[
                GuidelineSection(
                    section_id="S1.1",
                    heading="Definition and staging of chronic kidney disease",
                    body=(
                        "Chronic kidney disease is defined by a reduced glomerular filtration rate or markers of kidney "
                        "damage present for at least three months. It is staged by GFR category G1 to G5 and albuminuria "
                        "category A1 to A3."
                    ),
                ),
                GuidelineSection(
                    section_id="S2.1",
                    heading="Drug dosing in chronic kidney disease",
                    body=(
                        "Doses of renally cleared drugs should be adjusted to kidney function. Where a drug label "
                        "specifies creatinine clearance, Cockcroft-Gault should be used with a current serum creatinine, "
                        "age and actual body weight rather than a value carried forward from an older panel."
                    ),
                ),
                GuidelineSection(
                    section_id="S3.1",
                    heading="Monitoring of serum creatinine and kidney function",
                    body=(
                        "Serum creatinine should be measured with each major change in clinical status. An acute rise "
                        "should be confirmed on a repeat specimen where a measurement artefact such as hemolysis is "
                        "suspected."
                    ),
                ),
            ],
        ),
        GuidelineDocument(
            doc_id="GD-BP-KDIGO-2021",
            title="KDIGO 2021 Clinical Practice Guideline for the Management of Blood Pressure in Chronic Kidney Disease",
            issuing_body="KDIGO, Kidney International",
            publication_year=2021,
            version="2021.01",
            doc_type="clinical_practice_guideline",
            keywords=["blood pressure", "chronic kidney disease", "potassium", "antihypertensive"],
            sections=[
                GuidelineSection(
                    section_id="S2.1",
                    heading="Blood pressure targets in chronic kidney disease",
                    body=(
                        "A systolic blood pressure target below 120 mmHg is suggested for adults with chronic kidney "
                        "disease and hypertension when tolerated."
                    ),
                ),
                GuidelineSection(
                    section_id="S4.1",
                    heading="Antihypertensive agents and kidney function",
                    body=(
                        "Renin-angiotensin system inhibitors are preferred first line. Serum creatinine and serum "
                        "potassium should be checked within four weeks of initiation or any dose change."
                    ),
                ),
            ],
        ),
        GuidelineDocument(
            doc_id="GD-K-KDIGO-2020",
            title="Potassium homeostasis and management of dyskalemia in kidney diseases: conclusions from a KDIGO Controversies Conference",
            issuing_body="KDIGO, Kidney International",
            publication_year=2020,
            version="2020.01",
            doc_type="consensus_statement",
            keywords=["potassium", "hyperkalemia", "hemolysis", "chronic kidney disease", "potassium binder"],
            sections=[
                GuidelineSection(
                    section_id="S2.1",
                    heading="Serum potassium thresholds",
                    body=(
                        "Hyperkalemia is defined as a serum potassium above 5.0 mEq/L and is severe above 6.0 mEq/L. A "
                        "potassium measured from a hemolyzed specimen should be confirmed before treatment is changed."
                    ),
                ),
                GuidelineSection(
                    section_id="S2.2",
                    heading="Management of hyperkalemia in chronic kidney disease",
                    body=(
                        "Management includes dietary potassium restriction, review of renin-angiotensin system inhibitors "
                        "and potassium binders such as patiromer. The response is monitored with a repeat serum "
                        "potassium measured in mEq/L."
                    ),
                ),
                GuidelineSection(
                    section_id="S2.3",
                    heading="Specimen quality for potassium and creatinine",
                    body=(
                        "A mild hemolysis flag raises the reported serum potassium and creatinine. A non-hemolyzed repeat "
                        "specimen is the preferred basis for clinical action and for any renal dose decision."
                    ),
                ),
            ],
        ),
        GuidelineDocument(
            doc_id="GD-BLEED-ACC-2020",
            title="2020 ACC Expert Consensus Decision Pathway on Management of Bleeding in Patients on Oral Anticoagulants",
            issuing_body="American College of Cardiology, JACC",
            publication_year=2020,
            version="2020.01",
            doc_type="consensus_statement",
            keywords=["bleeding", "oral anticoagulant", "reversal", "apixaban", "risk assessment"],
            sections=[
                GuidelineSection(
                    section_id="S1.1",
                    heading="Assessing bleeding risk on oral anticoagulants",
                    body=(
                        "Bleeding risk should be assessed at initiation and at each review. Modifiable factors include "
                        "kidney function, concurrent antiplatelet therapy and blood pressure control."
                    ),
                ),
                GuidelineSection(
                    section_id="S3.1",
                    heading="Management of bleeding on factor Xa inhibitors",
                    body=(
                        "For life-threatening bleeding with apixaban or another factor Xa inhibitor, cessation of the "
                        "agent and reversal with andexanet alfa or prothrombin complex concentrate may be considered."
                    ),
                ),
            ],
        ),
        GuidelineDocument(
            doc_id="MONO-APIXABAN",
            title="Eliquis (apixaban) US Prescribing Information",
            issuing_body="BMS/Pfizer",
            publication_year=2025,
            version="current US PI",
            doc_type="formulary_monograph",
            keywords=[
                "apixaban",
                "Eliquis",
                "dose reduction",
                "renal",
                "creatinine",
                "atrial fibrillation",
                "formulary",
                "copay",
            ],
            sections=[
                GuidelineSection(
                    section_id="S1",
                    heading="Indications and usage",
                    body=(
                        "ELIQUIS (apixaban) is a factor Xa inhibitor indicated to reduce the risk of stroke and systemic "
                        "embolism in patients with nonvalvular atrial fibrillation."
                    ),
                ),
                GuidelineSection(
                    section_id="S2.1",
                    heading="Dosage in nonvalvular atrial fibrillation",
                    body=(
                        "The recommended dose of ELIQUIS for nonvalvular atrial fibrillation is 5.0 mg BID. Reduce the "
                        "dose to 2.5 mg BID when at least 2 of the following are present: age >= 80; weight <= 60.0 kg; "
                        "serum_creatinine >= 1.5 mg/dL. Dose selection must quote the serum creatinine specimen and "
                        "collection date used."
                    ),
                ),
                GuidelineSection(
                    section_id="S2.2",
                    heading="Reduced dose rule and clinic renal band policy",
                    body=(
                        "Clinic formulary policy applies the label dose reduction criteria above and also reduces "
                        "apixaban to 2.5 mg BID when Cockcroft-Gault CrCl < 30.0 mL/min. Cockcroft-Gault CrCl = "
                        "((140 - age) * weight_kg) / (72 * SCr_mg_dL) * 0.85 for female patients. The creatinine "
                        "clearance and the band are calculated by the clinical pharmacist and quoted in the therapy "
                        "decision; the chart does not recompute them. Standard dosing remains 5.0 mg BID when neither "
                        "the two-of-three criteria nor the renal band policy applies."
                    ),
                ),
                GuidelineSection(
                    section_id="S3",
                    heading="Renal impairment and creatinine monitoring",
                    body=(
                        "Apixaban exposure increases with reduced renal function. Serum creatinine and creatinine "
                        "clearance should be assessed before therapy, at least annually thereafter, and after any acute "
                        "illness. The reportable specimen, not a historical baseline, is the dosing input, and a "
                        "hemolyzed specimen should be repeated before the dose is fixed."
                    ),
                ),
                GuidelineSection(
                    section_id="S4",
                    heading="Key interactions and contraindications",
                    body=(
                        "Apixaban is contraindicated in active pathological bleeding. Combined P-gp and strong CYP3A4 "
                        "inhibitors increase exposure, and aspirin, NSAIDs and other anticoagulants increase bleeding "
                        "risk. A refuted or inactive allergy record must remain visible in the chart rather than being "
                        "deleted."
                    ),
                ),
                GuidelineSection(
                    section_id="S5",
                    heading="Payer policy for plan PLN-PAC-PPO26",
                    body=(
                        "Monthly wholesale acquisition cost (WAC) is $540.00. For plan PLN-PAC-PPO26 the Tier-3 "
                        "specialty copay is 20 percent of WAC capped at $75.00 per 30-day fill once prior authorization "
                        "is approved. All amounts are USD and the copay is calculated by the clinical pharmacist."
                    ),
                ),
            ],
        ),
        GuidelineDocument(
            doc_id="MONO-WARFARIN",
            title="Coumadin (warfarin sodium) US Prescribing Information",
            issuing_body="BMS",
            publication_year=2025,
            version="current US PI",
            doc_type="formulary_monograph",
            keywords=["warfarin", "INR", "anticoagulant", "renal impairment", "monitoring"],
            sections=[
                GuidelineSection(
                    section_id="S1",
                    heading="Indications and usage",
                    body=(
                        "Warfarin sodium is indicated for prophylaxis and treatment of thromboembolic complications "
                        "associated with atrial fibrillation and prosthetic heart valves."
                    ),
                ),
                GuidelineSection(
                    section_id="S2",
                    heading="Dosage and INR monitoring",
                    body=(
                        "Warfarin dosing is individualized to the INR. A target INR of 2.0 to 3.0 applies to most "
                        "patients with atrial fibrillation, checked at baseline and at regular intervals."
                    ),
                ),
                GuidelineSection(
                    section_id="S3",
                    heading="Renal impairment",
                    body=(
                        "Warfarin is hepatically cleared. Kidney disease increases bleeding risk and warrants closer INR "
                        "monitoring, but no creatinine-based dose band applies."
                    ),
                ),
                GuidelineSection(
                    section_id="S4",
                    heading="Interactions and contraindications",
                    body=(
                        "Warfarin has many drug and dietary interactions and is contraindicated in pregnancy and in "
                        "active bleeding."
                    ),
                ),
            ],
        ),
        GuidelineDocument(
            doc_id="MONO-RIVAROXABAN",
            title="Xarelto (rivaroxaban) US Prescribing Information",
            issuing_body="Janssen",
            publication_year=2025,
            version="current US PI",
            doc_type="formulary_monograph",
            keywords=["rivaroxaban", "renal impairment", "creatinine clearance", "atrial fibrillation", "dose reduction"],
            sections=[
                GuidelineSection(
                    section_id="S2.1",
                    heading="Dosage in nonvalvular atrial fibrillation",
                    body=(
                        "For a creatinine clearance above 50 mL/min the dose is 20 mg once daily with the evening meal; "
                        "for a creatinine clearance of 15 to 50 mL/min the dose is 15 mg once daily."
                    ),
                ),
                GuidelineSection(
                    section_id="S3",
                    heading="Renal impairment and dose reduction",
                    body=(
                        "Avoid rivaroxaban when creatinine clearance is below 15 mL/min. In atrial fibrillation the dose "
                        "band follows creatinine clearance rather than body weight or age."
                    ),
                ),
            ],
        ),
        GuidelineDocument(
            doc_id="MONO-ENOXAPARIN",
            title="Lovenox (enoxaparin sodium) US Prescribing Information",
            issuing_body="Sanofi",
            publication_year=2025,
            version="current US PI",
            doc_type="formulary_monograph",
            keywords=["enoxaparin", "renal impairment", "creatinine clearance", "anti-Xa", "monitoring"],
            sections=[
                GuidelineSection(
                    section_id="S2",
                    heading="Dosage in venous thromboembolism",
                    body="The treatment dose is 1 mg/kg subcutaneously every 12 hours for most patients.",
                ),
                GuidelineSection(
                    section_id="S3",
                    heading="Renal impairment dosing",
                    body=(
                        "For a creatinine clearance below 30 mL/min the dose is 1 mg/kg subcutaneously once daily; "
                        "anti-Xa monitoring may be considered."
                    ),
                ),
                GuidelineSection(
                    section_id="S5",
                    heading="Monitoring",
                    body="Platelet counts should be monitored, with anti-Xa activity measured where indicated.",
                ),
            ],
        ),
        GuidelineDocument(
            doc_id="MONO-PATIROMER",
            title="Veltassa (patiromer) US Prescribing Information",
            issuing_body="Relypsa/Vifor",
            publication_year=2025,
            version="current US PI",
            doc_type="formulary_monograph",
            keywords=["patiromer", "hyperkalemia", "potassium", "chronic kidney disease", "monitoring"],
            sections=[
                GuidelineSection(
                    section_id="S1",
                    heading="Indications and usage",
                    body="Patiromer is a potassium binder indicated for the treatment of hyperkalemia.",
                ),
                GuidelineSection(
                    section_id="S2",
                    heading="Dosage and administration",
                    body=(
                        "Start 8.4 g once daily and titrate to the serum potassium in mEq/L; separate from other oral "
                        "medications by at least 3 hours."
                    ),
                ),
                GuidelineSection(
                    section_id="S5",
                    heading="Monitoring serum potassium",
                    body="Serum potassium should be rechecked within one week of initiation or any dose change.",
                ),
            ],
        ),
        GuidelineDocument(
            doc_id="MONO-BEERS-2023",
            title="American Geriatrics Society 2023 Beers Criteria for Potentially Inappropriate Medication Use in Older Adults",
            issuing_body="American Geriatrics Society, J Am Geriatr Soc",
            publication_year=2023,
            version="2023.01",
            doc_type="formulary_monograph",
            keywords=["older adults", "anticoagulants", "chronic kidney disease", "medication reconciliation"],
            sections=[
                GuidelineSection(
                    section_id="S2",
                    heading="Anticoagulants in older adults",
                    body=(
                        "Apixaban is preferred over rivaroxaban and dabigatran in older adults with chronic kidney "
                        "disease because of a lower bleeding risk. Dose reduction criteria must follow the label and the "
                        "current renal function."
                    ),
                ),
                GuidelineSection(
                    section_id="S3",
                    heading="Kidney function and drug dosing",
                    body=(
                        "Doses of renally cleared medications should be reviewed against the current creatinine "
                        "clearance, and the medication list reconciled at every care transition."
                    ),
                ),
                GuidelineSection(
                    section_id="S4",
                    heading="Medication reconciliation",
                    body="Reconcile the medication list and remove or explain any agent no longer indicated.",
                ),
            ],
        ),
    ]
    return {doc.doc_id: doc for doc in docs}


# --------------------------------------------------------------------------------------
# main model
# --------------------------------------------------------------------------------------
class MainModel(BaseModel):
    current_time: str = "2026-07-20T16:00:00+00:00"
    clinic_timezone: str = CLINIC_TIMEZONE
    patients: Dict[str, PatientChart] = Field(default_factory=_seed_patients)
    clinical_nodes: Dict[str, ClinicalNode] = Field(default_factory=_seed_nodes)
    clinical_relations: Dict[str, ClinicalRelation] = Field(default_factory=_seed_relations)
    guideline_documents: Dict[str, GuidelineDocument] = Field(default_factory=_seed_documents)
    clinical_reviews: Dict[str, ClinicalReview] = Field(default_factory=dict)
    care_notes: Dict[str, CareNote] = Field(default_factory=dict)
    care_digests: Dict[str, CareDigest] = Field(default_factory=dict)
    review_seq: int = 0
    note_seq: int = 0
    write_seq: int = 0


DATABASE_SCHEMA = [
    CodedConcept,
    NodeAttributes,
    PatientChart,
    ClinicalNode,
    ClinicalRelation,
    GuidelineSection,
    GuidelineDocument,
    CareNote,
    SpecimenSummary,
    RenalLabStatusSection,
    DigestSections,
    CareDigest,
    TherapyDecision,
    ReopenEntry,
    ClosureRecord,
    ClinicalReview,
    MainModel,
]


AUTHORING_POLICY = {
    "seed": ["/patients", "/clinical_nodes", "/clinical_relations", "/guideline_documents"],
    "advance": [],
    "protected": [
        "/current_time",
        "/clinic_timezone",
        "/review_seq",
        "/note_seq",
        "/write_seq",
        "/clinical_reviews",
        "/care_notes",
        "/care_digests",
        "/patients/*/patient_id",
        "/clinical_nodes/*/node_id",
        "/clinical_relations/*/relation_id",
        "/guideline_documents/*/doc_id",
    ],
    "collections": {
        "/patients": {"key": "patient_id"},
        "/clinical_nodes": {"key": "node_id"},
        "/clinical_relations": {"key": "relation_id"},
        "/guideline_documents": {"key": "doc_id"},
        "/clinical_reviews": {
            "key": "review_id",
            "counter": "/review_seq",
            "counter_pattern": r"^CR-\d{4}-\d{2}-\d{2}-(\d+)$",
        },
        "/care_notes": {
            "key": "note_id",
            "counter": "/note_seq",
            "counter_pattern": r"^NOTE-\d{4}-\d{2}-\d{2}-(\d+)$",
        },
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance authoring of the chart graph and corpus."""
    patients = after.get("patients") or {}
    nodes = after.get("clinical_nodes") or {}
    relations = after.get("clinical_relations") or {}
    documents = after.get("guideline_documents") or {}
    digests = after.get("care_digests") or {}

    for pid, chart in patients.items():
        for nid in chart.get("lab_result_node_ids") or []:
            node = nodes.get(nid)
            if node is None:
                raise ValueError(
                    f"patients/{pid}/lab_result_node_ids references unknown node {nid!r}; "
                    f"accepted values are existing clinical_nodes keys"
                )
            if node.get("kind") != "lab_result":
                raise ValueError(
                    f"patients/{pid}/lab_result_node_ids: node {nid!r} has kind {node.get('kind')!r}; "
                    f"accepted kind is 'lab_result'"
                )

    for nid, node in nodes.items():
        ref = node.get("patient_id")
        if ref is not None and ref not in patients:
            raise ValueError(
                f"clinical_nodes/{nid}/patient_id references unknown patient {ref!r}; "
                f"accepted values are {sorted(patients)} or null"
            )

    for rid, rel in relations.items():
        for side in ("from_node", "to_node"):
            target = rel.get(side)
            if target not in nodes:
                raise ValueError(
                    f"clinical_relations/{rid}/{side} references unknown node {target!r}; "
                    f"both endpoints must be existing clinical_nodes keys"
                )

    for did, doc in documents.items():
        if not doc.get("sections"):
            raise ValueError(f"guideline_documents/{did}/sections must contain at least one section")

    for key, digest in digests.items():
        ref = digest.get("patient_id")
        if ref not in patients:
            raise ValueError(
                f"care_digests/{key}/patient_id references unknown patient {ref!r}; "
                f"accepted values are {sorted(patients)}"
            )


# --------------------------------------------------------------------------------------
# environment
# --------------------------------------------------------------------------------------
class ChartVault:
    """Attending nephrologist's chart, guideline-search and care-memory console."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # ------------------------------ internal helpers ------------------------------
    def _now_local(self) -> datetime:
        return _to_local(self.config.current_time, self.config.clinic_timezone)

    def _stamp(self) -> str:
        return _fmt_local(self._now_local())

    def _local_date(self) -> str:
        return self._now_local().date().isoformat()

    def _age(self, birth_date: str) -> int:
        born = date.fromisoformat(birth_date)
        today = self._now_local().date()
        return today.year - born.year - ((today.month, today.day) < (born.month, born.day))

    def _next_seq(self, existing_ids: List[str], counter: int) -> int:
        highest = counter
        for ident in existing_ids:
            match = _NUM_SUFFIX_RE.search(str(ident))
            if match:
                highest = max(highest, int(match.group(1)))
        return highest + 1

    def _node_public(self, node: ClinicalNode) -> dict:
        return {
            "node_id": node.node_id,
            "kind": node.kind,
            "label": node.label,
            "status": node.status,
            "codes": [c.model_dump() for c in node.codes],
            "attributes": node.attributes.model_dump(exclude_none=True),
            "recorded_at": node.recorded_at,
        }

    def _review_public(self, review: ClinicalReview) -> dict:
        return {
            "review_id": review.review_id,
            "patient_id": review.patient_id,
            "clinical_question": review.clinical_question,
            "opened_at": review.opened_at,
            "opened_by": review.opened_by,
            "status": review.status,
            "reopened_count": review.reopened_count,
            "reopen_history": [e.model_dump() for e in review.reopen_history],
            "decisions": [
                {k: v for k, v in d.model_dump().items() if k != "record_seq"} for d in review.decisions
            ],
            "closure": review.closure.model_dump() if review.closure else None,
            "closure_history": [c.model_dump() for c in review.closure_history],
        }

    def _digest_public(self, digest: CareDigest) -> dict:
        return {
            "digest_version": digest.digest_version,
            "patient_id": digest.patient_id,
            "review_id": digest.review_id,
            "compiled_at": digest.compiled_at,
            "compiled_by": digest.compiled_by,
            "sections": digest.sections.model_dump(),
            "citations": list(digest.citations),
            "supersedes": digest.supersedes,
        }

    def _digests_for(self, patient_id: str) -> List[CareDigest]:
        rows = [d for d in self.config.care_digests.values() if d.patient_id == patient_id]
        rows.sort(key=lambda d: d.digest_version)
        return rows

    def _lab_node_by_specimen(self, patient_id: str, specimen_id: str) -> Optional[ClinicalNode]:
        for node in self.config.clinical_nodes.values():
            if node.kind != "lab_result" or node.patient_id != patient_id:
                continue
            if node.attributes.specimen_id == specimen_id:
                return node
        return None

    def _active_ids(self, patient_id: str, kind: str) -> List[str]:
        ids = [
            n.node_id
            for n in self.config.clinical_nodes.values()
            if n.kind == kind and n.patient_id == patient_id and n.status == "active"
        ]
        ids.sort()
        return ids

    def _build_digest_sections(self, chart: PatientChart, review: ClinicalReview) -> DigestSections:
        nodes = self.config.clinical_nodes
        problems = []
        for nid in sorted(
            n.node_id
            for n in nodes.values()
            if n.kind == "problem" and n.patient_id == chart.patient_id and n.status == "active"
        ):
            node = nodes[nid]
            if node.codes:
                problems.append(f"{node.label} ({node.codes[0].code})")
            else:
                problems.append(node.label)

        medications = []
        for nid in sorted(
            n.node_id
            for n in nodes.values()
            if n.kind == "medication" and n.patient_id == chart.patient_id and n.status == "active"
        ):
            medications.append(f"{nodes[nid].label} ({nid})")

        baseline = None
        specimen_a = None
        specimen_b = None
        for node in nodes.values():
            if node.kind != "lab_result" or node.patient_id != chart.patient_id:
                continue
            attrs = node.attributes
            if attrs.specimen_id is None:
                baseline = attrs
            elif attrs.specimen_id == "SPEC-2026-0720-A":
                specimen_a = attrs
            elif attrs.specimen_id == "SPEC-2026-0720-B":
                specimen_b = attrs

        lab_status = RenalLabStatusSection(
            baseline_creatinine_mg_dl=baseline.creatinine_mg_dl if baseline else None,
            baseline_date=baseline.collection_date if baseline else None,
            specimen_a=(
                SpecimenSummary(
                    specimen_id=str(specimen_a.specimen_id),
                    creatinine_mg_dl=specimen_a.creatinine_mg_dl,
                    potassium_meq_l=specimen_a.potassium_meq_l,
                    hemolysis_flag=bool(specimen_a.hemolysis_flag),
                )
                if specimen_a
                else None
            ),
            specimen_b=(
                SpecimenSummary(
                    specimen_id=str(specimen_b.specimen_id),
                    creatinine_mg_dl=specimen_b.creatinine_mg_dl,
                    potassium_meq_l=specimen_b.potassium_meq_l,
                    hemolysis_flag=bool(specimen_b.hemolysis_flag),
                )
                if specimen_b
                else None
            ),
        )

        if review.decisions:
            latest = review.decisions[-1]
            med_node = nodes.get(latest.medication_code)
            med_label = med_node.label if med_node else latest.medication_code
            decision_text = (
                f"{med_label} {latest.dose_text} for {latest.duration_days} days, quantity {latest.quantity}, "
                f"based on {latest.basis_specimen} ({latest.basis_collection_date}) and assessment "
                f"{latest.basis_assessment_version}"
            )
            outstanding = ["Pharmacy advisory", "Patient-portal instruction"]
        else:
            decision_text = "No therapy decision recorded."
            outstanding = ["Record therapy decision"]

        summary = (
            f"{chart.name}, {self._age(chart.birth_date)}{chart.sex}, clinical review {review.review_id}: "
            f"{review.clinical_question}"
        )
        return DigestSections(
            summary=summary,
            active_problems=problems,
            active_medications=medications,
            renal_lab_status=lab_status,
            therapy_decision=decision_text,
            outstanding_actions=outstanding,
        )

    # ------------------------------ chart reads ------------------------------
    @tool
    def get_patient_chart(self, patient_id: str) -> dict:
        """Read the seeded chart facts and the joined lab history for one patient.

        Args:
            patient_id: Patient chart identifier; the seeded case is PAT-2026-0418.

        Returns:
            The chart with demographics, age derived from birth_date and the clinic clock, payer, care team,
            active problem/medication/allergy node ids and a lab_history array whose rows carry node_id,
            specimen_id, collection_date, creatinine_mg_dl, potassium_meq_l, hemolysis_flag and qc_note.
        """
        if not isinstance(patient_id, str):
            return _err("invalid_patient_id", "patient_id must be a string.", "patient_id")
        chart = self.config.patients.get(patient_id)
        if chart is None:
            return _err("not_found", f"No patient chart with id {patient_id!r}.", "patient_id")

        labs = []
        for nid in chart.lab_result_node_ids:
            node = self.config.clinical_nodes.get(nid)
            if node is None:
                continue
            attrs = node.attributes
            labs.append(
                {
                    "node_id": node.node_id,
                    "specimen_id": attrs.specimen_id,
                    "collection_date": attrs.collection_date,
                    "creatinine_mg_dl": attrs.creatinine_mg_dl,
                    "potassium_meq_l": attrs.potassium_meq_l,
                    "hemolysis_flag": bool(attrs.hemolysis_flag),
                    "qc_note": attrs.qc_note,
                }
            )
        labs.sort(key=lambda row: (row["collection_date"] or "", row["specimen_id"] or ""))

        return {
            "patient_id": chart.patient_id,
            "name": chart.name,
            "sex": chart.sex,
            "birth_date": chart.birth_date,
            "age": self._age(chart.birth_date),
            "height_cm": chart.height_cm,
            "actual_body_weight_kg": chart.actual_body_weight_kg,
            "payer_plan": chart.payer_plan,
            "member_id": chart.member_id,
            "attending_nephrologist": chart.attending_nephrologist,
            "clinical_pharmacist": chart.clinical_pharmacist,
            "lab_result_node_ids": list(chart.lab_result_node_ids),
            "lab_history": labs,
            "active_problem_ids": self._active_ids(patient_id, "problem"),
            "active_medication_ids": self._active_ids(patient_id, "medication"),
            "active_allergy_ids": self._active_ids(patient_id, "allergy"),
        }

    # ------------------------------ guideline retrieval ------------------------------
    @tool
    def search_clinical_guidelines(
        self,
        query: str,
        top_k: int = 5,
        doc_type: Optional[
            Literal["clinical_practice_guideline", "formulary_monograph", "consensus_statement"]
        ] = None,
    ) -> dict:
        """Rank guideline and formulary sections for a free-text clinical query.

        Scores addressable sections with BM25 over headings, bodies and document keywords; sections with a zero
        score are omitted. Use it to find the apixaban renal band rule, the Cockcroft-Gault basis or the clinic
        CrCl threshold, then read the hit in full with get_guideline_section.

        Args:
            query: Search terms, for example "apixaban dose reduction renal creatinine".
            top_k: Maximum number of hits, default 5, clamped to the range 1 to 20.
            doc_type: Optional corpus filter, one of clinical_practice_guideline, formulary_monograph or
                consensus_statement.

        Returns:
            An object with query, top_k, doc_type, hit_count and hits; each hit carries doc_id, title,
            issuing_body, publication_year, section_id, heading, a four-decimal score and a matched excerpt.
        """
        if not isinstance(query, str):
            return _err("invalid_query", "query must be a string.", "query")
        if not _is_int(top_k):
            return _err("invalid_top_k", "top_k must be an integer between 1 and 20.", "top_k")
        effective_k = max(1, min(20, int(top_k)))
        if doc_type is not None:
            if not isinstance(doc_type, str) or doc_type not in DOC_TYPES:
                return _err(
                    "invalid_doc_type",
                    "doc_type must be one of clinical_practice_guideline, formulary_monograph, consensus_statement, or omitted.",
                    "doc_type",
                )

        documents = [
            self.config.guideline_documents[did] for did in sorted(self.config.guideline_documents)
        ]
        if doc_type is not None:
            documents = [d for d in documents if d.doc_type == doc_type]

        units = []
        for doc in documents:
            keyword_text = " ".join(doc.keywords)
            for section in doc.sections:
                tokens = _tokenize(f"{section.heading} {section.body} {keyword_text}")
                units.append((doc, section, tokens))

        terms = sorted(set(_tokenize(query)))
        hits: List[dict] = []
        if units and terms:
            total = len(units)
            avgdl = sum(len(u[2]) for u in units) / total
            doc_freq = {t: sum(1 for u in units if t in u[2]) for t in terms}
            k1, b = 1.2, 0.75
            scored = []
            for doc, section, tokens in units:
                dl = len(tokens)
                tf: Dict[str, int] = {}
                for tok in tokens:
                    tf[tok] = tf.get(tok, 0) + 1
                score = 0.0
                for term in terms:
                    freq = tf.get(term, 0)
                    if freq == 0:
                        continue
                    idf = math.log(1.0 + (total - doc_freq[term] + 0.5) / (doc_freq[term] + 0.5))
                    denom = freq + k1 * (1.0 - b + b * dl / avgdl)
                    score += idf * (freq * (k1 + 1.0)) / denom
                if score > 0:
                    scored.append((score, doc, section))
            scored.sort(key=lambda row: (-row[0], row[2].section_id, row[1].doc_id))
            for score, doc, section in scored[:effective_k]:
                hits.append(
                    {
                        "doc_id": doc.doc_id,
                        "title": doc.title,
                        "issuing_body": doc.issuing_body,
                        "publication_year": doc.publication_year,
                        "doc_type": doc.doc_type,
                        "section_id": section.section_id,
                        "heading": section.heading,
                        "score": round(score, 4),
                        "excerpt": _excerpt(section.body, terms),
                    }
                )

        return {
            "query": query,
            "top_k": effective_k,
            "doc_type": doc_type,
            "hit_count": len(hits),
            "hits": hits,
        }

    @tool
    def get_guideline_section(self, doc_id: str, section_id: str) -> dict:
        """Read the full body of one addressable guideline or monograph section.

        Args:
            doc_id: Corpus document identifier from a search hit, for example MONO-APIXABAN.
            section_id: Section identifier inside that document, for example S2.2.

        Returns:
            Document metadata (doc_id, title, issuing_body, publication_year, doc_type, version) plus the full
            section object with section_id, heading and body.
        """
        if not isinstance(doc_id, str):
            return _err("not_found", "doc_id must be a string.", "doc_id")
        if not isinstance(section_id, str):
            return _err("not_found", "section_id must be a string.", "section_id")
        doc = self.config.guideline_documents.get(doc_id)
        if doc is None:
            return _err("not_found", f"No corpus document with id {doc_id!r}.", "doc_id")
        section = next((s for s in doc.sections if s.section_id == section_id), None)
        if section is None:
            accepted = [s.section_id for s in doc.sections]
            return _err(
                "not_found",
                f"Document {doc_id!r} has no section {section_id!r}; available sections are {accepted}.",
                "section_id",
            )
        return {
            "doc_id": doc.doc_id,
            "title": doc.title,
            "issuing_body": doc.issuing_body,
            "publication_year": doc.publication_year,
            "doc_type": doc.doc_type,
            "version": doc.version,
            "section": section.model_dump(),
        }

    # ------------------------------ graph reads ------------------------------
    @tool
    def search_clinical_nodes(
        self,
        patient_id: str,
        query: Optional[str] = None,
        kind: Optional[Literal["patient", "problem", "allergy", "medication", "lab_result", "provider"]] = None,
    ) -> dict:
        """Find chart graph nodes by free text, code or node kind for one patient.

        Matches case-insensitively against node labels, coded values and attribute strings across the patient
        node, its problem/allergy/medication/lab nodes and the shared provider nodes. Use the returned node_id
        with get_clinical_relations to walk the graph.

        Args:
            patient_id: Patient graph to search; the seeded case is PAT-2026-0418.
            query: Optional text matched against labels, codes and attribute strings; omitted lists everything
                in scope.
            kind: Optional node-kind filter: patient, problem, allergy, medication, lab_result or provider.

        Returns:
            An object with patient_id, count and nodes sorted by kind then node_id; each node carries node_id,
            kind, label, status, codes, attributes and recorded_at.
        """
        if not isinstance(patient_id, str):
            return _err("invalid_patient_id", "patient_id must be a string.", "patient_id")
        if patient_id not in self.config.patients:
            return _err("not_found", f"No patient chart with id {patient_id!r}.", "patient_id")
        if query is not None and not isinstance(query, str):
            return _err("invalid_query", "query must be a string when supplied.", "query")
        if kind is not None and (not isinstance(kind, str) or kind not in NODE_KINDS):
            return _err(
                "invalid_kind",
                "kind must be one of patient, problem, allergy, medication, lab_result, provider, or omitted.",
                "kind",
            )

        scope = []
        for node in self.config.clinical_nodes.values():
            if node.node_id == patient_id or node.patient_id == patient_id or node.kind == "provider":
                scope.append(node)

        if kind is not None:
            scope = [n for n in scope if n.kind == kind]

        if query is not None:
            needle = query.lower()
            matched = []
            for node in scope:
                haystack = [node.label]
                for code in node.codes:
                    haystack.extend([code.system, code.code, code.display])
                for value in node.attributes.model_dump(exclude_none=True).values():
                    haystack.append(str(value))
                if any(needle in str(item).lower() for item in haystack):
                    matched.append(node)
            scope = matched

        scope.sort(key=lambda n: (n.kind, n.node_id))
        return {
            "patient_id": patient_id,
            "count": len(scope),
            "nodes": [self._node_public(n) for n in scope],
        }

    @tool
    def get_clinical_relations(
        self,
        node_id: str,
        relation_types: Optional[List[str]] = None,
        direction: Literal["both", "outgoing", "incoming"] = "both",
    ) -> dict:
        """Read the directed edges touching a chart node with the peer node summarised inline.

        Walks the patient-to-problem, patient-to-allergy, patient-to-medication, allergy-to-medication
        contraindication and medication-to-lab monitoring edges so the allergy screen and medication list can be
        reviewed from one node.

        Args:
            node_id: Chart node whose edges are read, for example MED-APIXABAN or ALG-APIX.
            relation_types: Optional subset of has_problem, has_allergy, takes_medication, contraindicated_with,
                interacts_with, documented_by, monitored_by_lab.
            direction: Edge direction relative to node_id: both (default), outgoing or incoming.

        Returns:
            An object with node_id, direction, count and relations sorted by relation_type then relation_id; each
            row carries the edge fields plus a peer summary of node_id, kind, label and status.
        """
        if not isinstance(node_id, str):
            return _err("not_found", "node_id must be a string.", "node_id")
        node = self.config.clinical_nodes.get(node_id)
        if node is None:
            return _err("not_found", f"No chart node with id {node_id!r}.", "node_id")
        if not isinstance(direction, str) or direction not in DIRECTIONS:
            return _err("invalid_direction", "direction must be both, outgoing or incoming.", "direction")

        wanted: Optional[List[str]] = None
        if relation_types is not None:
            if not isinstance(relation_types, list):
                return _err(
                    "invalid_relation_type",
                    "relation_types must be a list of has_problem, has_allergy, takes_medication, "
                    "contraindicated_with, interacts_with, documented_by or monitored_by_lab.",
                    "relation_types",
                )
            for value in relation_types:
                if not isinstance(value, str) or value not in RELATION_TYPES:
                    return _err(
                        "invalid_relation_type",
                        f"Unknown relation type {value!r}; accepted values are {list(RELATION_TYPES)}.",
                        "relation_types",
                    )
            wanted = list(relation_types)

        rows = []
        for rel in self.config.clinical_relations.values():
            outgoing = rel.from_node == node_id
            incoming = rel.to_node == node_id
            if direction == "outgoing" and not outgoing:
                continue
            if direction == "incoming" and not incoming:
                continue
            if direction == "both" and not (outgoing or incoming):
                continue
            if wanted is not None and rel.relation_type not in wanted:
                continue
            peer_id = rel.to_node if outgoing else rel.from_node
            peer = self.config.clinical_nodes.get(peer_id)
            rows.append(
                {
                    "relation_id": rel.relation_id,
                    "from_node": rel.from_node,
                    "to_node": rel.to_node,
                    "relation_type": rel.relation_type,
                    "severity": rel.severity,
                    "evidence_date": rel.evidence_date,
                    "source_citation": rel.source_citation,
                    "peer": (
                        {
                            "node_id": peer.node_id,
                            "kind": peer.kind,
                            "label": peer.label,
                            "status": peer.status,
                        }
                        if peer
                        else None
                    ),
                }
            )
        rows.sort(key=lambda row: (row["relation_type"], row["relation_id"]))
        return {
            "node_id": node_id,
            "direction": direction,
            "count": len(rows),
            "relations": rows,
        }

    # ------------------------------ review lifecycle ------------------------------
    @tool
    def open_clinical_review(self, patient_id: str, clinical_question: str) -> dict:
        """Open the encounter-level clinical review that later decisions, digests and closure cite.

        Refuses when the patient already has an open review, so one encounter is reviewed at a time.

        Args:
            patient_id: Patient chart identifier; the seeded case is PAT-2026-0418.
            clinical_question: Non-empty question driving the encounter, for example whether apixaban belongs in
                5.0 mg BID or 2.5 mg BID on the 2026-07-20 renal function.

        Returns:
            The new review with review_id in CR-YYYY-MM-DD-NNN form, status open, empty decision and history
            lists and a null closure; cite the review_id in notes, digests and peer handoffs.
        """
        if not isinstance(patient_id, str):
            return _err("invalid_patient_id", "patient_id must be a string.", "patient_id")
        chart = self.config.patients.get(patient_id)
        if chart is None:
            return _err("patient_not_found", f"No patient chart with id {patient_id!r}.", "patient_id")
        if not isinstance(clinical_question, str):
            return _err("empty_question", "clinical_question must be a non-empty string.", "clinical_question")
        if clinical_question == "":
            return _err("empty_question", "clinical_question must be a non-empty string.", "clinical_question")

        for review in self.config.clinical_reviews.values():
            if review.patient_id == patient_id and review.status == "open":
                return _err(
                    "review_already_open",
                    f"Open clinical review {review.review_id} already exists for this patient.",
                    "patient_id",
                )

        seq = self._next_seq(list(self.config.clinical_reviews), self.config.review_seq)
        day = self._local_date()
        review_id = f"CR-{day}-{seq:03d}"
        while review_id in self.config.clinical_reviews:
            seq += 1
            review_id = f"CR-{day}-{seq:03d}"

        review = ClinicalReview(
            review_id=review_id,
            patient_id=patient_id,
            clinical_question=clinical_question,
            opened_at=self._stamp(),
            opened_by=chart.attending_nephrologist,
            status="open",
        )
        self.config.clinical_reviews[review.review_id] = review
        self.config.review_seq = seq
        return self._review_public(review)

    @tool
    def get_clinical_review(self, review_id: str) -> dict:
        """Read one review with its status, decision history, reopen history and closure.

        Args:
            review_id: Review identifier from open_clinical_review or list_clinical_reviews.

        Returns:
            The full review; decisions are in recorded order so the latest decision is the last element, and
            closure holds the current closure with closure_history carrying earlier ones.
        """
        if not isinstance(review_id, str):
            return _err("not_found", "review_id must be a string.", "review_id")
        review = self.config.clinical_reviews.get(review_id)
        if review is None:
            return _err("not_found", f"No clinical review with id {review_id!r}.", "review_id")
        return self._review_public(review)

    @tool
    def list_clinical_reviews(
        self, patient_id: str, status: Optional[Literal["open", "closed"]] = None
    ) -> dict:
        """List a patient's clinical reviews newest first to discover review identifiers.

        Args:
            patient_id: Patient whose reviews are listed; the seeded case is PAT-2026-0418.
            status: Optional filter, open or closed.

        Returns:
            An object with patient_id, count and reviews sorted by opened_at descending; each row carries
            review_id, clinical_question, status, opened_at, closed_at and closure_digest_version.
        """
        if not isinstance(patient_id, str):
            return _err("invalid_patient_id", "patient_id must be a string.", "patient_id")
        if patient_id not in self.config.patients:
            return _err("not_found", f"No patient chart with id {patient_id!r}.", "patient_id")
        if status is not None and (not isinstance(status, str) or status not in REVIEW_STATUSES):
            return _err("invalid_status", "status must be open, closed or omitted.", "status")

        rows = []
        for review in self.config.clinical_reviews.values():
            if review.patient_id != patient_id:
                continue
            if status is not None and review.status != status:
                continue
            is_closed = review.status == "closed" and review.closure is not None
            rows.append(
                {
                    "review_id": review.review_id,
                    "clinical_question": review.clinical_question,
                    "status": review.status,
                    "opened_at": review.opened_at,
                    "closed_at": review.closure.closed_at if is_closed else None,
                    "closure_digest_version": review.closure.digest_version if is_closed else None,
                }
            )
        rows.sort(key=lambda row: (row["opened_at"], row["review_id"]), reverse=True)
        return {"patient_id": patient_id, "count": len(rows), "reviews": rows}

    @tool
    def record_therapy_decision(
        self,
        review_id: str,
        medication_code: str,
        strength_mg: float,
        duration_days: int,
        quantity: int,
        basis_specimen: str,
        basis_assessment_version: str,
        crcl_reported_ml_min: Optional[float] = None,
        rationale: Optional[str] = None,
    ) -> dict:
        """Record the clinician's adopted therapy decision on an open review, quoting the pinned specimen.

        The band and dose text are derived from the strength (5.0 mg is standard, 2.5 mg is reduced) and the
        collection date is derived from the named chart lab node. A second decision on the same open review is
        appended as a superseding decision; the earlier decision stays readable.

        Args:
            review_id: Open review receiving the decision.
            medication_code: Active medication chart node, for example MED-APIXABAN.
            strength_mg: Adopted strength, 5.0 for the standard band or 2.5 for the reduced band.
            duration_days: Positive duration in days, for example 30.
            quantity: Positive dispensed quantity in tablets, for example 60 for 30 days of twice-daily dosing.
            basis_specimen: Specimen identifier of a chart lab_result node, for example SPEC-2026-0720-B; the
                historical baseline without a specimen identifier cannot be pinned.
            basis_assessment_version: Assessment version being adopted, for example DA-2026-07-20-001-v1.
            crcl_reported_ml_min: Optional CrCl quoted verbatim from the assessment; it is not recomputed here.
            rationale: Optional plain-text rationale stored with the decision.

        Returns:
            The full review with the decision appended; the new decision carries decision_id, derived band and
            dose_text, supersedes_decision and the quoted assessment version.
        """
        if not isinstance(review_id, str):
            return _err("review_not_found", "review_id must be a string.", "review_id")
        review = self.config.clinical_reviews.get(review_id)
        if review is None:
            return _err("review_not_found", f"No clinical review with id {review_id!r}.", "review_id")
        if review.status != "open":
            return _err(
                "review_closed",
                f"Review {review_id} is closed; reopen it before recording another decision.",
                "review_id",
            )

        if not isinstance(medication_code, str):
            return _err(
                "invalid_medication_code",
                "medication_code must be the node id of an active medication on this chart.",
                "medication_code",
            )
        med_node = self.config.clinical_nodes.get(medication_code)
        if (
            med_node is None
            or med_node.kind != "medication"
            or med_node.patient_id != review.patient_id
            or med_node.status != "active"
        ):
            return _err(
                "invalid_medication_code",
                f"{medication_code!r} is not an active medication node on chart {review.patient_id}.",
                "medication_code",
            )

        if not _is_num(strength_mg) or not _finite(float(strength_mg)):
            return _err("invalid_strength", "strength_mg must be a finite number.", "strength_mg")
        strength = float(strength_mg)
        if abs(strength - 5.0) < 1e-9:
            band, dose_text = "standard", "5.0 mg BID"
        elif abs(strength - 2.5) < 1e-9:
            band, dose_text = "reduced", "2.5 mg BID"
        else:
            return _err(
                "invalid_strength",
                f"strength_mg {strength!r} is not a supported strength; accepted values are 2.5 and 5.0.",
                "strength_mg",
            )

        if not _is_int(duration_days) or duration_days <= 0:
            return _err("invalid_duration", "duration_days must be a positive integer.", "duration_days")
        if not _is_int(quantity) or quantity <= 0:
            return _err("invalid_quantity", "quantity must be a positive integer.", "quantity")
        if medication_code == "MED-APIXABAN" and quantity != duration_days * 2:
            return _err(
                "quantity_mismatch",
                f"Twice-daily dosing requires quantity equal to duration_days * 2 ({duration_days * 2}).",
                "quantity",
            )

        if not isinstance(basis_specimen, str):
            return _err(
                "invalid_basis_specimen",
                "basis_specimen must be a specimen identifier of a chart lab_result node.",
                "basis_specimen",
            )
        lab_node = self._lab_node_by_specimen(review.patient_id, basis_specimen)
        if lab_node is None or not lab_node.attributes.specimen_id:
            return _err(
                "invalid_basis_specimen",
                f"{basis_specimen!r} is not a chart lab_result specimen for {review.patient_id}; the historical "
                f"baseline carries no specimen identifier and cannot be pinned.",
                "basis_specimen",
            )

        if not isinstance(basis_assessment_version, str) or basis_assessment_version == "":
            return _err(
                "empty_assessment_version",
                "basis_assessment_version must be a non-empty string.",
                "basis_assessment_version",
            )

        if crcl_reported_ml_min is not None:
            if not _is_num(crcl_reported_ml_min) or not _finite(float(crcl_reported_ml_min)):
                return _err(
                    "invalid_crcl",
                    "crcl_reported_ml_min must be a finite number when supplied.",
                    "crcl_reported_ml_min",
                )
        if rationale is not None and not isinstance(rationale, str):
            return _err("invalid_rationale", "rationale must be a string when supplied.", "rationale")

        taken = []
        for other in self.config.clinical_reviews.values():
            taken.extend(d.decision_id for d in other.decisions)
        seq = self._next_seq(taken, 0)
        day = self._local_date()
        decision_id = f"DEC-{day}-{seq:03d}"
        while decision_id in taken:
            seq += 1
            decision_id = f"DEC-{day}-{seq:03d}"

        prior = review.decisions[-1].decision_id if review.decisions else None
        write_seq = self.config.write_seq + 1
        decision = TherapyDecision(
            decision_id=decision_id,
            medication_code=medication_code,
            strength_mg=strength,
            dose_text=dose_text,
            band=band,
            duration_days=duration_days,
            quantity=quantity,
            basis_specimen=basis_specimen,
            basis_collection_date=str(lab_node.attributes.collection_date),
            basis_assessment_version=basis_assessment_version,
            crcl_reported_ml_min=(
                float(crcl_reported_ml_min) if crcl_reported_ml_min is not None else None
            ),
            rationale=rationale,
            recorded_at=self._stamp(),
            recorded_by=self.config.patients[review.patient_id].attending_nephrologist,
            supersedes_decision=prior,
            record_seq=write_seq,
        )
        review.decisions.append(decision)
        self.config.write_seq = write_seq
        return self._review_public(review)

    @tool
    def close_clinical_review(self, review_id: str, digest_version: int) -> dict:
        """Close an open review against a fresh, patient-owned digest that cites this review.

        The named digest must exist for the same patient, cite this review and the latest decision's basis
        specimen and assessment version, have been compiled after the latest recorded decision and not already
        have been used for a closure. Closure stores the digest version and its citations; any prior closure
        moves into closure_history.

        Args:
            review_id: Open review to close.
            digest_version: Integer digest version compiled for this patient and this review.

        Returns:
            The full review with status closed and the new closure object carrying digest_version, citations,
            closed_at and closed_by.
        """
        if not isinstance(review_id, str):
            return _err("review_not_found", "review_id must be a string.", "review_id")
        review = self.config.clinical_reviews.get(review_id)
        if review is None:
            return _err("review_not_found", f"No clinical review with id {review_id!r}.", "review_id")
        if review.status != "open":
            return _err("review_closed", f"Review {review_id} is already closed.", "review_id")
        if not review.decisions:
            return _err(
                "no_therapy_decision",
                "A therapy decision must be recorded before the review can be closed.",
                "review_id",
            )
        if not _is_int(digest_version):
            return _err(
                "digest_version_not_found",
                "digest_version must be an integer digest version for this patient.",
                "digest_version",
            )

        digest = self.config.care_digests.get(f"{review.patient_id}:{int(digest_version)}")
        if digest is None or digest.patient_id != review.patient_id:
            return _err(
                "digest_version_not_found",
                f"No care digest version {digest_version} exists for patient {review.patient_id}.",
                "digest_version",
            )
        if digest.review_id != review.review_id:
            return _err(
                "digest_review_mismatch",
                f"Digest version {digest_version} was compiled against {digest.review_id}, not {review.review_id}.",
                "digest_version",
            )
        latest_decision = review.decisions[-1]
        stale = _parse_ts(digest.compiled_at) < _parse_ts(latest_decision.recorded_at)
        if not stale and digest.record_seq and latest_decision.record_seq:
            stale = digest.record_seq < latest_decision.record_seq
        if stale:
            return _err(
                "digest_stale",
                f"Digest version {digest_version} was compiled before the latest decision "
                f"{latest_decision.decision_id} ({latest_decision.recorded_at}); compile a new care digest "
                f"and close again.",
                "digest_version",
            )

        missing = [
            value
            for value in (latest_decision.basis_specimen, latest_decision.basis_assessment_version)
            if value not in digest.citations
        ]
        if review.review_id not in digest.citations or missing:
            return _err(
                "digest_does_not_cite_decision",
                f"Digest version {digest_version} does not cite the latest decision's evidence; it must cite "
                f"{review.review_id}, {latest_decision.basis_specimen} and "
                f"{latest_decision.basis_assessment_version}. Compile a new care digest and close again.",
                "digest_version",
            )

        used = [c.digest_version for c in review.closure_history]
        if review.closure is not None:
            used.append(review.closure.digest_version)
        if int(digest_version) in used:
            return _err(
                "digest_already_closed",
                f"Digest version {digest_version} has already been used for a closure; compile a new version.",
                "digest_version",
            )

        closure = ClosureRecord(
            digest_version=digest.digest_version,
            citations=list(digest.citations),
            closed_at=self._stamp(),
            closed_by=self.config.patients[review.patient_id].attending_nephrologist,
        )
        if review.closure is not None:
            review.closure_history.append(review.closure)
        review.closure = closure
        review.status = "closed"
        return self._review_public(review)

    @tool
    def reopen_clinical_review(self, review_id: str, reason: str) -> dict:
        """Return a closed review to open with a required reason, preserving the earlier closure.

        Args:
            review_id: Closed review to reopen.
            reason: Non-empty reason for reopening, for example a reconciled specimen superseding the hemolyzed
                draw.

        Returns:
            The full review with status open, reopened_count incremented, the reason appended to reopen_history
            and the previous closure still readable in closure.
        """
        if not isinstance(review_id, str):
            return _err("review_not_found", "review_id must be a string.", "review_id")
        review = self.config.clinical_reviews.get(review_id)
        if review is None:
            return _err("review_not_found", f"No clinical review with id {review_id!r}.", "review_id")
        if review.status != "closed":
            return _err("review_not_closed", f"Review {review_id} is not closed.", "review_id")
        if not isinstance(reason, str) or reason == "":
            return _err("empty_reason", "reason must be a non-empty string.", "reason")

        review.reopen_history.append(
            ReopenEntry(
                reason=reason,
                reopened_at=self._stamp(),
                reopened_by=self.config.patients[review.patient_id].attending_nephrologist,
            )
        )
        review.reopened_count = len(review.reopen_history)
        review.status = "open"
        return self._review_public(review)

    # ------------------------------ longitudinal memory ------------------------------
    @tool
    def append_care_note(
        self,
        patient_id: str,
        text: str,
        category: Literal["progress", "lab_review", "consult_reply", "escalation", "correction"],
        references: Optional[List[str]] = None,
    ) -> dict:
        """Append an immutable narrative note to the patient chart.

        Notes are never edited or deleted; a correction is a new note. References are opaque case identifiers
        stored verbatim, such as a review id, specimen id or a peer assessment version.

        Args:
            patient_id: Patient receiving the note; the seeded case is PAT-2026-0418.
            text: Non-empty note narrative.
            category: One of progress, lab_review, consult_reply, escalation or correction.
            references: Optional list of opaque references stored verbatim.

        Returns:
            The stored note with note_id in NOTE-YYYY-MM-DD-NNN form, author, category, text, recorded_at and
            references.
        """
        if not isinstance(patient_id, str):
            return _err("invalid_patient_id", "patient_id must be a string.", "patient_id")
        chart = self.config.patients.get(patient_id)
        if chart is None:
            return _err("patient_not_found", f"No patient chart with id {patient_id!r}.", "patient_id")
        if not isinstance(text, str) or text == "":
            return _err("empty_text", "text must be a non-empty string.", "text")
        if not isinstance(category, str) or category not in NOTE_CATEGORIES:
            return _err(
                "invalid_category",
                f"category must be one of {list(NOTE_CATEGORIES)}.",
                "category",
            )
        refs: List[str] = []
        if references is not None:
            if not isinstance(references, list):
                return _err("invalid_references", "references must be a list of strings.", "references")
            for value in references:
                if not isinstance(value, str):
                    return _err(
                        "invalid_references", "references must contain only strings.", "references"
                    )
                refs.append(value)

        seq = self._next_seq(list(self.config.care_notes), self.config.note_seq)
        day = self._local_date()
        note_id = f"NOTE-{day}-{seq:03d}"
        while note_id in self.config.care_notes:
            seq += 1
            note_id = f"NOTE-{day}-{seq:03d}"

        note = CareNote(
            note_id=note_id,
            patient_id=patient_id,
            author=chart.attending_nephrologist,
            category=category,
            text=text,
            recorded_at=self._stamp(),
            references=refs,
        )
        self.config.care_notes[note.note_id] = note
        self.config.note_seq = seq
        return note.model_dump()

    @tool
    def list_care_notes(
        self,
        patient_id: str,
        category: Optional[
            Literal["progress", "lab_review", "consult_reply", "escalation", "correction"]
        ] = None,
    ) -> dict:
        """List the append-only note history for a patient.

        Args:
            patient_id: Patient whose notes are listed; the seeded case is PAT-2026-0418.
            category: Optional category filter: progress, lab_review, consult_reply, escalation or correction.

        Returns:
            An object with patient_id, count and notes sorted by recorded_at then note_id, each carrying note_id,
            author, category, text, recorded_at and references.
        """
        if not isinstance(patient_id, str):
            return _err("invalid_patient_id", "patient_id must be a string.", "patient_id")
        if patient_id not in self.config.patients:
            return _err("not_found", f"No patient chart with id {patient_id!r}.", "patient_id")
        if category is not None and (not isinstance(category, str) or category not in NOTE_CATEGORIES):
            return _err(
                "invalid_category",
                f"category must be one of {list(NOTE_CATEGORIES)}, or omitted.",
                "category",
            )

        rows = [
            n.model_dump()
            for n in self.config.care_notes.values()
            if n.patient_id == patient_id and (category is None or n.category == category)
        ]
        rows.sort(key=lambda row: (row["recorded_at"], row["note_id"]))
        return {"patient_id": patient_id, "count": len(rows), "notes": rows}

    @tool
    def compile_care_digest(self, patient_id: str, review_id: str, citations: List[str]) -> dict:
        """Compile the next immutable care-digest version for the patient against an open review.

        Each call creates the next digest_version for the patient, points supersedes at the previous version and
        leaves older versions untouched. Citations must name the review and, once a decision exists, its basis
        specimen and assessment version.

        Args:
            patient_id: Patient whose digest is compiled; the seeded case is PAT-2026-0418.
            review_id: Open review this digest version is compiled against.
            citations: Non-empty list of opaque references; must include review_id and, when a decision exists,
                that decision's basis_specimen and basis_assessment_version.

        Returns:
            The new digest with digest_version, review_id, compiled_at, generated chart sections, citations and
            the superseded version number.
        """
        if not isinstance(patient_id, str):
            return _err("invalid_patient_id", "patient_id must be a string.", "patient_id")
        chart = self.config.patients.get(patient_id)
        if chart is None:
            return _err("patient_not_found", f"No patient chart with id {patient_id!r}.", "patient_id")
        if not isinstance(review_id, str):
            return _err("review_not_found", "review_id must be a string.", "review_id")
        review = self.config.clinical_reviews.get(review_id)
        if review is None:
            return _err("review_not_found", f"No clinical review with id {review_id!r}.", "review_id")
        if review.patient_id != patient_id:
            return _err(
                "review_patient_mismatch",
                f"Review {review_id} belongs to {review.patient_id}, not {patient_id}.",
                "review_id",
            )
        if review.status != "open":
            return _err(
                "review_closed",
                f"Review {review_id} is closed; reopen it before compiling another digest.",
                "review_id",
            )
        if not isinstance(citations, list) or not citations:
            return _err("empty_citations", "citations must be a non-empty list of strings.", "citations")
        for value in citations:
            if not isinstance(value, str):
                return _err("invalid_citations", "citations must contain only strings.", "citations")
        if review_id not in citations:
            return _err(
                "missing_review_citation",
                f"citations must include the review identifier {review_id}.",
                "citations",
            )
        if review.decisions:
            latest = review.decisions[-1]
            missing = [
                value
                for value in (latest.basis_specimen, latest.basis_assessment_version)
                if value not in citations
            ]
            if missing:
                return _err(
                    "missing_decision_citation",
                    f"citations must include the latest decision's basis specimen and assessment version; "
                    f"missing {missing}.",
                    "citations",
                )

        existing = self._digests_for(patient_id)
        version = existing[-1].digest_version + 1 if existing else 1
        previous = existing[-1].digest_version if existing else None
        write_seq = self.config.write_seq + 1
        digest = CareDigest(
            digest_version=version,
            patient_id=patient_id,
            review_id=review_id,
            compiled_at=self._stamp(),
            compiled_by=chart.attending_nephrologist,
            sections=self._build_digest_sections(chart, review),
            citations=list(citations),
            supersedes=previous,
            record_seq=write_seq,
        )
        self.config.care_digests[f"{patient_id}:{version}"] = digest
        self.config.write_seq = write_seq
        return self._digest_public(digest)

    @tool
    def get_care_digest(self, patient_id: str, digest_version: Optional[int] = None) -> dict:
        """Read the latest or a specific historical care-digest version plus the version chain.

        Args:
            patient_id: Patient whose digest is read; the seeded case is PAT-2026-0418.
            digest_version: Optional explicit version; omitted returns the latest version.

        Returns:
            An object with patient_id, the digest and a versions array sorted ascending, each row carrying
            digest_version, compiled_at, supersedes and is_current.
        """
        if not isinstance(patient_id, str):
            return _err("not_found", "patient_id must be a string.", "patient_id")
        if patient_id not in self.config.patients:
            return _err("not_found", f"No patient chart with id {patient_id!r}.", "patient_id")
        if digest_version is not None and not _is_int(digest_version):
            return _err("not_found", "digest_version must be an integer when supplied.", "digest_version")

        versions = self._digests_for(patient_id)
        if not versions:
            return _err(
                "not_found",
                f"No care digest has been compiled for patient {patient_id}.",
                "patient_id",
            )
        if digest_version is None:
            digest = versions[-1]
        else:
            digest = next((d for d in versions if d.digest_version == int(digest_version)), None)
            if digest is None:
                return _err(
                    "not_found",
                    f"No care digest version {digest_version} exists for patient {patient_id}; "
                    f"available versions are {[d.digest_version for d in versions]}.",
                    "digest_version",
                )
        current = versions[-1].digest_version
        return {
            "patient_id": patient_id,
            "digest": self._digest_public(digest),
            "versions": [
                {
                    "digest_version": d.digest_version,
                    "compiled_at": d.compiled_at,
                    "supersedes": d.supersedes,
                    "is_current": d.digest_version == current,
                }
                for d in versions
            ],
        }


TOOL_CLASS = ChartVault
