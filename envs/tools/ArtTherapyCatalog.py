"""Art therapy and expressive-arts certificate catalog environment.

A course-catalog and comparison environment for non-clinical art-therapy /
expressive-arts certificate programs, built so an evening-only working adult
can filter, compare, and shortlist options by cost, length, and schedule fit.
"""

from typing import Dict, List, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool


# ---------------------------------------------------------------------------
# Database schema
# ---------------------------------------------------------------------------

class Fee(BaseModel):
    """A required fee attached to a program."""
    name: str = Field(..., description="Name of the fee, e.g. Application fee.")
    amount_usd: float = Field(..., ge=0, description="Fee amount in US dollars.")
    frequency: Optional[str] = Field(
        default=None,
        description="Optional frequency, e.g. 'per e-term' or 'per term'.",
    )


class StartDate(BaseModel):
    """An admission term entry with optional start date and deadline note."""
    term: str = Field(..., description="Admission term label, e.g. 'Fall 2026'.")
    date: Optional[str] = Field(default=None, description="Optional start date.")
    deadline_note: Optional[str] = Field(
        default=None,
        description="Application deadline explanation.",
    )


class Provider(BaseModel):
    """An institution offering one or more catalog programs."""
    provider_id: str = Field(..., description="Slug primary key, e.g. meca, husson, aata.")
    name: str = Field(..., description="Legal or display name of the institution.")
    provider_type: str = Field(
        ...,
        pattern="^(university|professional_association|ce_provider|institute)$",
        description="Category of provider.",
    )
    location: str = Field(..., description="Campus city/region plus delivery note when relevant.")
    accreditation: List[str] = Field(
        default=[],
        description="Accreditations sourced from the program page; empty when none published.",
    )
    website: str = Field(..., description="Official provider or program URL.")
    description: str = Field(..., description="One to two sentence institution description.")


class Program(BaseModel):
    """A certificate or continuing-education program in the catalog."""
    program_id: str = Field(..., description="Slug primary key, e.g. meca-expressive-arts.")
    provider_id: str = Field(..., description="Slug of the owning provider; links to get_provider and list_providers.")
    name: str = Field(..., description="Certificate/course display name.")
    program_type: str = Field(
        ...,
        pattern="^(undergraduate_certificate|graduate_certificate|post_masters_certificate|continuing_education|professional_training)$",
        description="Academic level / audience type.",
    )
    modality: str = Field(
        ...,
        pattern="^(online_asynchronous|online_live|hybrid_low_residency|in_person|hybrid_online_inperson)$",
        description="How content is delivered.",
    )
    meeting_pattern: str = Field(
        ...,
        pattern="^(self_paced|live_weekday_evening|live_weekend|weekend_immersion|intensive_residency|in_person_courses)$",
        description="When required sessions occur.",
    )
    evening_compatible: str = Field(
        ...,
        pattern="^(yes|partial|no)$",
        description="yes = fully self-paced/asynchronous; partial = some live/immersion commitments; no = fixed daytime commitments.",
    )
    evening_note: str = Field(default="", description="Verbatim or short schedule explanation.")
    credits: Optional[int] = Field(default=None, ge=0, description="Credit hours required; null when not credit-based.")
    credit_cost_usd: Optional[float] = Field(default=None, gt=0, description="Per-credit tuition; null when not published.")
    total_cost_usd: Optional[float] = Field(
        default=None,
        ge=0,
        description="Published total cost or derived total; null when no single published total and no credits-by-rate basis exists, or when only a range is published.",
    )
    fees: List[Fee] = Field(default=[], description="Required fees, each with name, amount_usd, and optional frequency.")
    duration_min_months: float = Field(..., gt=0, description="Fastest published completion length in months.")
    duration_max_months: Optional[float] = Field(default=None, gt=0, description="Slowest published completion length in months; null when only a single length is known.")
    total_hours: Optional[int] = Field(default=None, ge=0, description="Contact or training hours for CE-style programs; null for credit-based programs.")
    ce_credits: int = Field(default=0, ge=0, description="CE hours awarded; 0 for non-CE programs.")
    weekly_commitment_hours: int = Field(..., ge=0, description="Estimated typical hours per week; flagged as estimated in notes when not published.")
    clinical_track: bool = Field(default=False, description="True only if the program can satisfy ATCB/state-licensure requirements.")
    credential_path: str = Field(
        default="none",
        pattern="^(none|reat|atr|ce_only)$",
        description="Credential a graduate may pursue after this certificate.",
    )
    start_dates: List[StartDate] = Field(default=[], description="Admission terms with term and deadline_note entries.")
    admission_requirements: List[str] = Field(default=[], description="Published admission requirements; empty when none are listed.")
    website: str = Field(..., description="Program page URL.")
    notes: str = Field(default="", description="Caveats and data-source flags, including non-clinical licensure notes.")


class Credential(BaseModel):
    """Reference glossary entry for a professional designation."""
    credential_id: str = Field(..., pattern="^(atr_p|atr|atr_bc|atcs|reat|ce)$", description="Stable credential id.")
    name: str = Field(..., description="Display name of the professional designation.")
    issuer: str = Field(..., description="Issuing body, e.g. ATCB, IEATA, NBCC/NYS.")
    requires_clinical_masters: bool = Field(..., description="Whether a master's-level clinical degree is required.")
    certificates_can_lead_to: bool = Field(..., description="Whether catalog certificates can satisfy this credential.")
    description: str = Field(..., description="Requirements summary verbatim-sourced from the issuing body.")
    source_url: str = Field(..., description="Authority page URL.")


# ---------------------------------------------------------------------------
# Static catalog order (deterministic; never rely on dict iteration order)
# ---------------------------------------------------------------------------

_PROVIDER_ORDER = [
    "meca", "husson", "meridian", "adler", "prescott", "appstate",
    "salve", "summit", "create", "tamalpa", "aata", "pesi",
]

_PROGRAM_ORDER = [
    "meca-expressive-arts", "husson-expressive-arts", "meridian-expressive-arts",
    "adler-exat", "prescott-eat", "appstate-eat", "salve-eca", "summit-ti-cat",
    "create-three-year", "tamalpa-level2", "aata-online-academy", "pesi-art-therapy",
]

_CREDENTIAL_ORDER = ["atr_p", "atr", "atr_bc", "atcs", "reat", "ce"]


# ---------------------------------------------------------------------------
# Seed reference data
# ---------------------------------------------------------------------------

def _seed_providers() -> Dict[str, Provider]:
    return {
        "meca": Provider(
            provider_id="meca",
            name="Maine College of Art & Design",
            provider_type="university",
            location="Portland, ME (fully online)",
            accreditation=["NECHE"],
            website="https://online.meca.edu/graduatecertificate/art-therapy",
            description="Maine College of Art & Design offers an online Graduate Certificate in Expressive Arts Therapy through accelerated eight-week e-terms.",
        ),
        "husson": Provider(
            provider_id="husson",
            name="Husson University",
            provider_type="university",
            location="Bangor, ME (online)",
            accreditation=[],
            website="https://www.husson.edu/online/online-degrees/undergraduate-certificate-in-expressive-arts-therapy",
            description="Husson University (a NC-SARA participant) offers an online Undergraduate Certificate in Expressive Arts Therapy.",
        ),
        "meridian": Provider(
            provider_id="meridian",
            name="Meridian University",
            provider_type="university",
            location="Santa Monica/Petaluma, CA (online)",
            accreditation=["WSCUC"],
            website="https://meridianuniversity.edu/public-programs/certificate-programs/expressive-arts-therapy",
            description="Meridian University offers graduate certificate programs in expressive arts therapy with live online evening classes.",
        ),
        "adler": Provider(
            provider_id="adler",
            name="Adler Graduate School",
            provider_type="university",
            location="Richfield, MN (online)",
            accreditation=[],
            website="https://www.alfredadler.edu/program/post-masters-certificate-in-expressive-arts-therapy/",
            description="Adler Graduate School offers a post-master's certificate in expressive arts therapy with live online evening classes.",
        ),
        "prescott": Provider(
            provider_id="prescott",
            name="Prescott College",
            provider_type="university",
            location="Prescott, AZ",
            accreditation=["CACREP (MS in Counseling)", "HLC"],
            website="https://prescott.edu/area-of-study/expressive-arts-therapy/",
            description="Prescott College offers graduate-level expressive arts therapy education with hybrid low-residency and clinical-track options.",
        ),
        "appstate": Provider(
            provider_id="appstate",
            name="Appalachian State University",
            provider_type="university",
            location="Boone, NC",
            accreditation=[],
            website="https://www.appstate.edu/academics/gradcerts/id/expressive-arts-therapy-certificate",
            description="Appalachian State University (an R2 Carnegie institution) offers a graduate certificate in expressive arts therapy on campus.",
        ),
        "salve": Provider(
            provider_id="salve",
            name="Salve Regina University",
            provider_type="university",
            location="Newport, RI",
            accreditation=[],
            website="https://salve.edu/academics/find-your-program/expressive-and-creative-arts-certificate",
            description="Salve Regina University offers a graduate expressive and creative arts certificate with low-residency weekend immersion.",
        ),
        "summit": Provider(
            provider_id="summit",
            name="Expressive Therapies Summit",
            provider_type="ce_provider",
            location="Kingston, NY + virtual",
            accreditation=["NBCC ACEP No. 7486", "NYS SW CPE #0730"],
            website="https://www.expressivetherapiessummit.com/ti-cat",
            description="The Expressive Therapies Summit is a continuing-education provider offering live and virtual trainings approved for CE credit.",
        ),
        "create": Provider(
            provider_id="create",
            name="The CREATE Institute",
            provider_type="institute",
            location="Toronto, ON",
            accreditation=[],
            website="https://www.thecreateinstitute.org/admissions.html",
            description="The CREATE Institute in Toronto offers professional expressive arts therapy training programs.",
        ),
        "tamalpa": Provider(
            provider_id="tamalpa",
            name="Tamalpa Institute",
            provider_type="institute",
            location="Kentfield, CA",
            accreditation=[],
            website="https://tamalpa.org/professional-training/",
            description="Tamalpa Institute (CA BPPE-registered) offers professional training in the Tamalpa Life/Art Process.",
        ),
        "aata": Provider(
            provider_id="aata",
            name="American Art Therapy Association",
            provider_type="professional_association",
            location="Alexandria, VA",
            accreditation=[],
            website="https://arttherapy.org/aata-online-learning-academy/",
            description="The American Art Therapy Association offers an online learning academy of self-study CE courses accepted by ATCB.",
        ),
        "pesi": Provider(
            provider_id="pesi",
            name="PESI",
            provider_type="ce_provider",
            location="Eau Claire, WI",
            accreditation=[],
            website="https://www.pesi.com/category/art-therapy",
            description="PESI is a continuing-education provider offering online self-study courses in art therapy.",
        ),
    }


def _seed_programs() -> Dict[str, Program]:
    return {
        "meca-expressive-arts": Program(
            program_id="meca-expressive-arts",
            provider_id="meca",
            name="Graduate Certificate in Expressive Arts Therapy",
            program_type="graduate_certificate",
            modality="online_asynchronous",
            meeting_pattern="self_paced",
            evening_compatible="yes",
            evening_note="Courses are delivered asynchronously in accelerated eight-week e-terms, with five e-terms offered each year; 'the asynchronous online format allows you to complete coursework when it fits your schedule.'",
            credits=12,
            credit_cost_usd=720.0,
            total_cost_usd=8640.0,
            fees=[Fee(name="Application fee", amount_usd=70.0), Fee(name="Technology fee", amount_usd=100.0, frequency="per e-term")],
            duration_min_months=5.0,
            duration_max_months=10.0,
            total_hours=None,
            ce_credits=0,
            weekly_commitment_hours=10,
            clinical_track=False,
            credential_path="none",
            start_dates=[
                StartDate(term="Fall 2026", deadline_note="Priority July 1, 2026; FINAL August 1, 2026"),
                StartDate(term="Spring 2027", deadline_note="Priority December 1, 2026"),
            ],
            admission_requirements=[
                "Online application ($70)",
                "Personal statement (max 750 words)",
                "Two professional references",
                "Résumé or CV",
                "Transcripts; cumulative GPA 3.0 or higher",
                "No GRE required",
            ],
            website="https://online.meca.edu/graduatecertificate/art-therapy",
            notes="Four courses (one core + three electives). Does not lead to professional art therapy licensure (ATCB). Credits may transfer into the online MA in Education. Verified from provider page, 2026 cycle.",
        ),
        "husson-expressive-arts": Program(
            program_id="husson-expressive-arts",
            provider_id="husson",
            name="Undergraduate Certificate in Expressive Arts Therapy",
            program_type="undergraduate_certificate",
            modality="online_asynchronous",
            meeting_pattern="self_paced",
            evening_compatible="yes",
            evening_note="Three online courses; asynchronous with rolling enrollment, so it fits an evening schedule.",
            credits=9,
            credit_cost_usd=448.0,
            total_cost_usd=4032.0,
            fees=[],
            duration_min_months=6.0,
            duration_max_months=12.0,
            total_hours=None,
            ce_credits=0,
            weekly_commitment_hours=8,
            clinical_track=False,
            credential_path="none",
            start_dates=[],
            admission_requirements=[],
            website="https://www.husson.edu/online/online-degrees/undergraduate-certificate-in-expressive-arts-therapy",
            notes="Three courses; completion time estimated at 6-12 months. Does not lead to professional art therapy licensure (ATCB). Weekly commitment is estimated.",
        ),
        "meridian-expressive-arts": Program(
            program_id="meridian-expressive-arts",
            provider_id="meridian",
            name="Certificate in Expressive Arts Therapy",
            program_type="graduate_certificate",
            modality="online_live",
            meeting_pattern="live_weekday_evening",
            evening_compatible="partial",
            evening_note="Live video sessions on weekday evenings; a webcam is required.",
            credits=16,
            credit_cost_usd=476.0,
            total_cost_usd=7616.0,
            fees=[Fee(name="Application fee", amount_usd=50.0)],
            duration_min_months=6.0,
            duration_max_months=12.0,
            total_hours=None,
            ce_credits=0,
            weekly_commitment_hours=8,
            clinical_track=False,
            credential_path="none",
            start_dates=[],
            admission_requirements=["Bachelor's degree", "Application and interview"],
            website="https://meridianuniversity.edu/public-programs/certificate-programs/expressive-arts-therapy",
            notes="16 credits at $476/credit (stated total $7,616). Live weekday-evening video sessions require a webcam; not fully self-paced. Does not lead to professional art therapy licensure (ATCB). Verified from provider page, 2026 cycle.",
        ),
        "adler-exat": Program(
            program_id="adler-exat",
            provider_id="adler",
            name="Post-Master's Certificate in Expressive Arts Therapy (EXAT)",
            program_type="post_masters_certificate",
            modality="online_live",
            meeting_pattern="live_weekday_evening",
            evening_compatible="partial",
            evening_note="Live online evening classes plus supervised field experience.",
            credits=24,
            credit_cost_usd=779.0,
            total_cost_usd=None,
            fees=[Fee(name="Technology fee", amount_usd=194.0, frequency="per term")],
            duration_min_months=12.0,
            duration_max_months=24.0,
            total_hours=None,
            ce_credits=0,
            weekly_commitment_hours=10,
            clinical_track=False,
            credential_path="reat",
            start_dates=[
                StartDate(term="Fall 2026", deadline_note="Rolling admission"),
                StartDate(term="Winter 2027", deadline_note="Rolling admission"),
                StartDate(term="Spring 2027", deadline_note="Rolling admission"),
            ],
            admission_requirements=[
                "Master's degree in a mental health discipline (Pathway I)",
                "Application and interview (Pathway II)",
            ],
            website="https://www.alfredadler.edu/program/post-masters-certificate-in-expressive-arts-therapy/",
            notes="Pathway I: 12-18 credits; Pathway II: 24 credits. Tuition range $9,348-$18,696 at $779/credit plus a $194/term technology fee; 200-hour field experience (500 hours for REAT Category C). Meets IEATA REAT Categories B and C. Does not lead to professional art therapy licensure (ATCB). Verified from provider page, 2026 cycle.",
        ),
        "prescott-eat": Program(
            program_id="prescott-eat",
            provider_id="prescott",
            name="Expressive Arts Therapy Certificate (Post-Master's, Clinical Track)",
            program_type="post_masters_certificate",
            modality="hybrid_online_inperson",
            meeting_pattern="intensive_residency",
            evening_compatible="no",
            evening_note="Summer Institute residency plus online coursework; not evening-compatible.",
            credits=30,
            credit_cost_usd=830.0,
            total_cost_usd=24900.0,
            fees=[],
            duration_min_months=24.0,
            duration_max_months=None,
            total_hours=None,
            ce_credits=0,
            weekly_commitment_hours=15,
            clinical_track=True,
            credential_path="atr",
            start_dates=[],
            admission_requirements=["Master's degree in counseling or a related clinical field"],
            website="https://prescott.edu/area-of-study/expressive-arts-therapy/",
            notes="Clinical-track program: can satisfy ATCB/state-licensure requirements with practicum, internship, and capstone. 30 credits at $830/credit. The only clinical-track program in this catalog.",
        ),
        "appstate-eat": Program(
            program_id="appstate-eat",
            provider_id="appstate",
            name="Expressive Arts Therapy Certificate",
            program_type="graduate_certificate",
            modality="in_person",
            meeting_pattern="in_person_courses",
            evening_compatible="partial",
            evening_note="On-campus graduate courses; some may be offered late afternoon or evening.",
            credits=15,
            credit_cost_usd=None,
            total_cost_usd=None,
            fees=[],
            duration_min_months=12.0,
            duration_max_months=24.0,
            total_hours=None,
            ce_credits=0,
            weekly_commitment_hours=10,
            clinical_track=False,
            credential_path="none",
            start_dates=[
                StartDate(term="Spring 2026", deadline_note="Application deadline November 1"),
                StartDate(term="Fall 2026", deadline_note="Application deadline July 1"),
            ],
            admission_requirements=["Bachelor's degree", "Graduate school application"],
            website="https://www.appstate.edu/academics/gradcerts/id/expressive-arts-therapy-certificate",
            notes="9 required credits plus 6 elective credits. Tuition is set by the UNC system per-credit rate; see https://www.appstate.edu/costs/. Does not lead to professional art therapy licensure (ATCB). Weekly commitment is estimated.",
        ),
        "salve-eca": Program(
            program_id="salve-eca",
            provider_id="salve",
            name="Expressive and Creative Arts Certificate",
            program_type="graduate_certificate",
            modality="hybrid_low_residency",
            meeting_pattern="weekend_immersion",
            evening_compatible="partial",
            evening_note="Low-residency hybrid with weekend immersion sessions.",
            credits=15,
            credit_cost_usd=800.0,
            total_cost_usd=12000.0,
            fees=[],
            duration_min_months=12.0,
            duration_max_months=24.0,
            total_hours=None,
            ce_credits=0,
            weekly_commitment_hours=10,
            clinical_track=False,
            credential_path="none",
            start_dates=[],
            admission_requirements=["Bachelor's degree", "Application materials"],
            website="https://salve.edu/academics/find-your-program/expressive-and-creative-arts-certificate",
            notes="15 credits at $800/credit (stated total $12,000). Weekend immersion weekends are required. Does not lead to professional art therapy licensure (ATCB). Verified from provider page, 2026 cycle.",
        ),
        "summit-ti-cat": Program(
            program_id="summit-ti-cat",
            provider_id="summit",
            name="Trauma-Informed Care and Art Therapy Certificate",
            program_type="continuing_education",
            modality="online_live",
            meeting_pattern="live_weekend",
            evening_compatible="no",
            evening_note="Six Saturday sessions, Sept 19–Dec 12, 2026, live online or in-person.",
            credits=None,
            credit_cost_usd=None,
            total_cost_usd=1197.0,
            fees=[],
            duration_min_months=3.0,
            duration_max_months=None,
            total_hours=30,
            ce_credits=30,
            weekly_commitment_hours=5,
            clinical_track=False,
            credential_path="ce_only",
            start_dates=[
                StartDate(term="Fall 2026", date="2026-09-19", deadline_note="Fixed Saturday sessions: Sept 19–Dec 12, 2026 (6 Saturdays)"),
            ],
            admission_requirements=[],
            website="https://www.expressivetherapiessummit.com/ti-cat",
            notes="Flat fee $1,197; 30 CE hours (NBCC ACEP No. 7486, NYS SW CPE #0730). Saturday daytime sessions are not evening-compatible. CE-only; does not create a new credential.",
        ),
        "create-three-year": Program(
            program_id="create-three-year",
            provider_id="create",
            name="Three-Year Expressive Arts Therapy Training",
            program_type="professional_training",
            modality="in_person",
            meeting_pattern="live_weekday_evening",
            evening_compatible="partial",
            evening_note="Evening sessions in Toronto plus additional training hours.",
            credits=None,
            credit_cost_usd=None,
            total_cost_usd=22110.0,
            fees=[],
            duration_min_months=36.0,
            duration_max_months=None,
            total_hours=None,
            ce_credits=0,
            weekly_commitment_hours=10,
            clinical_track=False,
            credential_path="reat",
            start_dates=[],
            admission_requirements=["Application and interview"],
            website="https://www.thecreateinstitute.org/admissions.html",
            notes="Three-year professional training; $7,370/year domestic ($22,110 total; international $8,690/year). REAT-aligned training. Does not lead to professional art therapy licensure (ATCB). Weekly commitment is estimated.",
        ),
        "tamalpa-level2": Program(
            program_id="tamalpa-level2",
            provider_id="tamalpa",
            name="Tamalpa Life/Art Process Level 2 Training",
            program_type="professional_training",
            modality="in_person",
            meeting_pattern="intensive_residency",
            evening_compatible="no",
            evening_note="Six days in-person plus one-on-one sessions; not evening-compatible.",
            credits=None,
            credit_cost_usd=None,
            total_cost_usd=5000.0,
            fees=[
                Fee(name="Materials fee", amount_usd=50.0),
                Fee(name="Certificate registration", amount_usd=350.0),
            ],
            duration_min_months=1.0,
            duration_max_months=None,
            total_hours=None,
            ce_credits=0,
            weekly_commitment_hours=8,
            clinical_track=False,
            credential_path="none",
            start_dates=[],
            admission_requirements=["Prerequisite: Level 1 training or equivalent"],
            website="https://tamalpa.org/professional-training/",
            notes="Per level; 6 days in-person plus one-on-one sessions. $5,000 tuition plus $50 materials and $350 certificate registration. CA BPPE-registered. Does not lead to professional art therapy licensure (ATCB).",
        ),
        "aata-online-academy": Program(
            program_id="aata-online-academy",
            provider_id="aata",
            name="AATA Online Learning Academy",
            program_type="continuing_education",
            modality="online_asynchronous",
            meeting_pattern="self_paced",
            evening_compatible="yes",
            evening_note="Self-paced online CE courses; 290+ courses available on demand.",
            credits=None,
            credit_cost_usd=None,
            total_cost_usd=None,
            fees=[],
            duration_min_months=1.0,
            duration_max_months=None,
            total_hours=None,
            ce_credits=1,
            weekly_commitment_hours=2,
            clinical_track=False,
            credential_path="ce_only",
            start_dates=[],
            admission_requirements=[],
            website="https://arttherapy.org/aata-online-learning-academy/",
            notes="Priced per course (~$20/CEU; member discount); no fixed total. CE accepted by ATCB. CE-only; maintains existing licenses.",
        ),
        "pesi-art-therapy": Program(
            program_id="pesi-art-therapy",
            provider_id="pesi",
            name="Art Therapy: Creative Interventions",
            program_type="continuing_education",
            modality="online_asynchronous",
            meeting_pattern="self_paced",
            evening_compatible="yes",
            evening_note="Self-paced online course; 6h5m of video.",
            credits=None,
            credit_cost_usd=None,
            total_cost_usd=599.99,
            fees=[],
            duration_min_months=0.5,
            duration_max_months=1.0,
            total_hours=None,
            ce_credits=6,
            weekly_commitment_hours=4,
            clinical_track=False,
            credential_path="ce_only",
            start_dates=[],
            admission_requirements=[],
            website="https://www.pesi.com/category/art-therapy",
            notes="List price $1,099.97; on sale $599.99. 6h5m video course; 6 CE credits. CE-only; maintains existing licenses.",
        ),
    }


def _seed_credentials() -> Dict[str, Credential]:
    return {
        "atr_p": Credential(
            credential_id="atr_p",
            name="Provisional Registered Art Therapist (ATR-P)",
            issuer="Art Therapy Credentials Board (ATCB)",
            requires_clinical_masters=True,
            certificates_can_lead_to=False,
            description="Supports individuals completing post-graduate supervision.",
            source_url="https://atcb.org/",
        ),
        "atr": Credential(
            credential_id="atr",
            name="Registered Art Therapist (ATR)",
            issuer="Art Therapy Credentials Board (ATCB)",
            requires_clinical_masters=True,
            certificates_can_lead_to=False,
            description="Requires a master's degree from an AATA-approved/CAAHEP-accredited art therapy program, graduate coursework (creative process, psychological development, group therapy, art therapy assessment, psychodiagnostics, research methods, multicultural competency), minimum 100 hours supervised practicum and 600 hours supervised clinical internship, plus post-graduate supervised experience per ATCB. Catalog certificates are non-clinical and do not satisfy ATR requirements.",
            source_url="https://atcb.org/",
        ),
        "atr_bc": Credential(
            credential_id="atr_bc",
            name="Board Certified Registered Art Therapist (ATR-BC)",
            issuer="Art Therapy Credentials Board (ATCB)",
            requires_clinical_masters=True,
            certificates_can_lead_to=False,
            description="ATR plus passing the national board exam; depends on an active ATR.",
            source_url="https://atcb.org/",
        ),
        "atcs": Credential(
            credential_id="atcs",
            name="Art Therapy Credentialed Supervisor (ATCS)",
            issuer="Art Therapy Credentials Board (ATCB)",
            requires_clinical_masters=True,
            certificates_can_lead_to=False,
            description="Recognizes qualified supervisors meeting ATCB requirements.",
            source_url="https://atcb.org/",
        ),
        "reat": Credential(
            credential_id="reat",
            name="Registered Expressive Arts Therapist (REAT)",
            issuer="International Expressive Arts Therapy Association (IEATA)",
            requires_clinical_masters=False,
            certificates_can_lead_to=True,
            description="Training, education, and supervised experience per REAT standards (categories A-C); annual CE required. Catalog certificates such as Adler EXAT meet Categories B and C.",
            source_url="https://www.ieata.org/what-is-reat/",
        ),
        "ce": Credential(
            credential_id="ce",
            name="Continuing Education credit",
            issuer="NBCC / NYS / ATCB-AATCEP",
            requires_clinical_masters=False,
            certificates_can_lead_to=True,
            description="Continuing education hours for license maintenance (e.g., NBCC ACEP No. 7486, NYS SW CPE #0730; ATCB content areas 1-7). Maintains existing credentials; does not create new ones.",
            source_url="https://www.expressivetherapiessummit.com/ti-cat",
        ),
    }


class ArtTherapyState(BaseModel):
    """Top-level scenario model holding the complete catalog and session state."""
    providers: Dict[str, Provider] = Field(
        default_factory=_seed_providers,
        description="Static provider reference data, keyed by provider_id.",
    )
    programs: Dict[str, Program] = Field(
        default_factory=_seed_programs,
        description="Static program catalog, keyed by program_id.",
    )
    credentials: Dict[str, Credential] = Field(
        default_factory=_seed_credentials,
        description="Static credential glossary, keyed by credential_id.",
    )
    wishlist: List[str] = Field(default=[], description="Single-session wishlist of saved program ids.")


DATABASE_SCHEMA = [Fee, StartDate, Provider, Program, Credential, ArtTherapyState]


# ---------------------------------------------------------------------------
# Display overrides for a small number of program-specific published labels
# ---------------------------------------------------------------------------

_LENGTH_DISPLAY_OVERRIDES = {
    "summit-ti-cat": "Sept 19–Dec 12, 2026 (6 Saturdays)",
}

_MODALITY_DISPLAY_OVERRIDES = {
    "summit-ti-cat": "online_live / in-person",
}

_SHORTEST_DISPLAY_OVERRIDES = {
    "summit-ti-cat": "12 weeks",
}

_PACE_NOTE_OVERRIDES = {
    "meridian-expressive-arts": "6 months at 8 credits/quarter (fastest) or 12 months at 4 credits/quarter (standard). Source: meridianuniversity.edu",
}


# ---------------------------------------------------------------------------
# Environment class
# ---------------------------------------------------------------------------

class ArtTherapyCatalog:
    """Catalog and comparison environment for art-therapy certificates."""

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = ArtTherapyState(**config)

    # -- helpers ------------------------------------------------------------

    def _fmt_num(self, value: float) -> str:
        """Format a number, dropping a trailing .0 on whole values."""
        if float(value).is_integer():
            return str(int(value))
        return f"{value:g}"

    def _fmt_duration_limit(self, value: float) -> str:
        """Format a duration limit like 6.0 -> '6-month limit'."""
        return f"{self._fmt_num(value)}-month limit"

    def _fee_dict(self, fee: Fee) -> dict:
        """Serialise a Fee, omitting the optional frequency when absent."""
        out = {"name": fee.name, "amount_usd": fee.amount_usd}
        if fee.frequency is not None:
            out["frequency"] = fee.frequency
        return out

    def _start_date_dict(self, sd: StartDate) -> dict:
        """Serialise a StartDate, omitting optional fields when absent."""
        out = {"term": sd.term}
        if sd.date is not None:
            out["date"] = sd.date
        if sd.deadline_note is not None:
            out["deadline_note"] = sd.deadline_note
        return out

    def _provider_summary(self, prov: Provider) -> dict:
        """Nested provider object used inside get_program responses."""
        return {
            "provider_id": prov.provider_id,
            "name": prov.name,
            "provider_type": prov.provider_type,
            "location": prov.location,
            "accreditation": list(prov.accreditation),
            "website": prov.website,
        }

    def _program_summary(self, program_id: str) -> dict:
        """Search/get_provider style summary for one program."""
        prog = self.config.programs[program_id]
        prov = self.config.providers[prog.provider_id]
        return {
            "program_id": program_id,
            "name": prog.name,
            "provider": prov.name,
            "program_type": prog.program_type,
            "modality": prog.modality,
            "total_cost_usd": prog.total_cost_usd,
            "credits": prog.credits,
            "duration_min_months": prog.duration_min_months,
            "duration_max_months": prog.duration_max_months,
            "weekly_commitment_hours": prog.weekly_commitment_hours,
            "evening_compatible": prog.evening_compatible,
            "credential_path": prog.credential_path,
            "ce_credits": prog.ce_credits,
        }

    def _length_display(self, prog: Program) -> str:
        """Published length label, falling back to duration derivation."""
        if prog.program_id in _LENGTH_DISPLAY_OVERRIDES:
            return _LENGTH_DISPLAY_OVERRIDES[prog.program_id]
        if prog.duration_max_months is not None:
            return f"{self._fmt_num(prog.duration_min_months)}–{self._fmt_num(prog.duration_max_months)} months"
        return f"{self._fmt_num(prog.duration_min_months)} months"

    def _modality_display(self, prog: Program) -> str:
        """Modality label, allowing a published compound display for summit."""
        return _MODALITY_DISPLAY_OVERRIDES.get(prog.program_id, prog.modality)

    def _evening_desc(self, prog: Program) -> str:
        """Short description of a program's evening/schedule posture."""
        if prog.meeting_pattern in ("self_paced", "online_asynchronous"):
            return "fully self-paced"
        if prog.meeting_pattern == "live_weekday_evening":
            return "live weekday evenings"
        if prog.meeting_pattern == "live_weekend":
            return "weekend daytime sessions"
        if prog.meeting_pattern == "weekend_immersion":
            return "weekend immersions"
        if prog.meeting_pattern == "intensive_residency":
            return "intensive residencies"
        if prog.meeting_pattern == "in_person_courses":
            return "in-person courses"
        return prog.evening_compatible

    def _schedule_desc(self, prog: Program) -> str:
        """Descriptive schedule wording used in comparison notes."""
        if prog.meeting_pattern == "live_weekend":
            return "Saturday daytime sessions"
        if prog.meeting_pattern == "weekend_immersion":
            return "weekend immersion blocks"
        if prog.meeting_pattern == "intensive_residency":
            return "intensive residency blocks"
        if prog.meeting_pattern == "in_person_courses":
            return "in-person courses (weekday daytime)"
        return self._evening_desc(prog)

    def _schedule_status(self, prog: Program, evenings_only: bool) -> str:
        """Return pass/partial/fail for the schedule gate."""
        if prog.meeting_pattern in ("self_paced", "online_asynchronous"):
            return "pass"
        if prog.meeting_pattern == "live_weekday_evening":
            return "pass"
        if prog.meeting_pattern in ("live_weekend", "weekend_immersion", "intensive_residency", "in_person_courses"):
            return "fail" if evenings_only else "partial"
        return "partial"

    def _schedule_ok_reason(self, prog: Program) -> str:
        if prog.meeting_pattern == "live_weekday_evening":
            return "Schedule OK: live weekday evening sessions."
        return "Schedule OK: fully self-paced/asynchronous."

    def _schedule_caveat_reason(self, prog: Program) -> str:
        if prog.meeting_pattern == "live_weekend":
            return "Schedule caveat: requires weekend daytime sessions."
        if prog.meeting_pattern == "weekend_immersion":
            return "Schedule caveat: requires weekend immersion blocks."
        if prog.meeting_pattern == "intensive_residency":
            return "Schedule caveat: requires intensive residency blocks."
        if prog.meeting_pattern == "in_person_courses":
            return "Schedule caveat: requires in-person courses (weekday daytime)."
        return "Schedule caveat: some live or daytime commitments required."

    def _schedule_fail_reason(self, prog: Program) -> str:
        if prog.meeting_pattern == "live_weekend":
            return "Schedule conflict: required live sessions are Saturdays (daytime), not evenings."
        if prog.meeting_pattern == "weekend_immersion":
            return "Schedule conflict: requires weekend immersion blocks, not evening-only."
        if prog.meeting_pattern == "intensive_residency":
            return "Schedule conflict: requires intensive residency blocks, not evening-only."
        if prog.meeting_pattern == "in_person_courses":
            return "Schedule conflict: requires in-person courses, not evening-only."
        return "Schedule conflict: fixed daytime commitments, not evenings."

    def _duration_display(self, prog: Program) -> str:
        if prog.program_id == "summit-ti-cat":
            return "12-week span"
        return self._length_display(prog)

    def _pace_note(self, program_id: str) -> str:
        note = _PACE_NOTE_OVERRIDES.get(program_id)
        if note:
            return note
        prog = self.config.programs[program_id]
        if prog.total_cost_usd is not None:
            return f"Published total; source: {prog.website}"
        return "Derived from published credits x per-credit rate plus published fees."

    def _cost_not_published_message(self, program_id: str) -> str:
        if program_id == "appstate-eat":
            return "Tuition is set by the UNC system per-credit rate; see https://www.appstate.edu/costs/."
        if program_id == "aata-online-academy":
            return "AATA Online Learning Academy courses are priced individually (~$20/CEU, member discount); see https://arttherapy.org/aata-online-learning-academy/."
        prog = self.config.programs[program_id]
        return f"No published total and no credit-rate basis; see {prog.website}."

    def _failed_gates(self, prog: Program, weekly_hours_available: int, evenings_only: bool,
                      max_duration_months: Optional[float], budget_usd: Optional[float]) -> set:
        failed = set()
        if self._schedule_status(prog, evenings_only) == "fail":
            failed.add("schedule")
        if prog.weekly_commitment_hours > weekly_hours_available:
            failed.add("weekly")
        if max_duration_months is not None and prog.duration_min_months > max_duration_months:
            failed.add("duration")
        if budget_usd is not None and prog.total_cost_usd is not None and prog.total_cost_usd > budget_usd:
            failed.add("budget")
        return failed

    def _fit_label(self, prog: Program, weekly_hours_available: int, evenings_only: bool,
                   max_duration_months: Optional[float], budget_usd: Optional[float]) -> str:
        failed = self._failed_gates(prog, weekly_hours_available, evenings_only, max_duration_months, budget_usd)
        if failed:
            return "low"
        if self._schedule_status(prog, evenings_only) == "partial":
            return "medium"
        return "high"

    def _alt_reason(self, prog: Program) -> str:
        cost = f"${prog.total_cost_usd:,.0f} total" if prog.total_cost_usd is not None else "cost varies"
        if prog.meeting_pattern in ("self_paced", "online_asynchronous"):
            sched = "Self-paced/asynchronous"
        elif prog.meeting_pattern == "live_weekday_evening":
            sched = "Live weekday evenings"
        else:
            sched = self._evening_desc(prog)
        return f"{sched}; {cost}."

    def _evening_alternatives(self, target_id: str, weekly_hours_available: int, evenings_only: bool,
                              max_duration_months: Optional[float], budget_usd: Optional[float]) -> List[dict]:
        target = self.config.programs[target_id]
        target_failed = self._failed_gates(target, weekly_hours_available, evenings_only, max_duration_months, budget_usd)
        candidates = []
        for pid in _PROGRAM_ORDER:
            if pid == target_id:
                continue
            prog = self.config.programs[pid]
            if prog.clinical_track and not target.clinical_track:
                continue
            cand_failed = self._failed_gates(prog, weekly_hours_available, evenings_only, max_duration_months, budget_usd)
            if target_failed and (target_failed & cand_failed):
                continue
            fit = self._fit_label(prog, weekly_hours_available, evenings_only, max_duration_months, budget_usd)
            candidates.append((pid, prog, fit))
        fit_rank = {"high": 0, "medium": 1, "low": 2}
        candidates.sort(
            key=lambda x: (
                fit_rank.get(x[2], 2),
                x[1].total_cost_usd is None,
                x[1].total_cost_usd if x[1].total_cost_usd is not None else 0.0,
                x[0],
            )
        )
        return [
            {"program_id": pid, "fit": fit, "reason": self._alt_reason(prog)}
            for pid, prog, fit in candidates[:3]
        ]

    def _compare_summary(self, program_ids: List[str], programs: List[Program]) -> str:
        pairs = list(zip(program_ids, programs))
        evening_rank = {"yes": 2, "partial": 1, "no": 0}

        priced = [(pid, prog) for pid, prog in pairs if prog.total_cost_usd is not None]
        parts = []
        if priced:
            cheapest = min(priced, key=lambda x: x[1].total_cost_usd)
            parts.append(f"Cheapest: {cheapest[0]} (${cheapest[1].total_cost_usd:,.0f}).")
        else:
            parts.append("No published total costs.")

        shortest = min(pairs, key=lambda x: x[1].duration_min_months)
        shortest_display = _SHORTEST_DISPLAY_OVERRIDES.get(
            shortest[0], f"{self._fmt_num(shortest[1].duration_min_months)} months"
        )
        parts.append(f"Shortest calendar span: {shortest[0]} ({shortest_display}).")

        most_evening = max(pairs, key=lambda x: evening_rank.get(x[1].evening_compatible, 0))
        parts.append(f"Most evening-friendly: {most_evening[0]} ({self._evening_desc(most_evening[1])}).")

        clinical = [pid for pid, prog in pairs if prog.clinical_track]
        if clinical:
            parts.append(f"Note: {clinical[0]} is clinical-track and can satisfy ATCB licensure requirements.")
        else:
            worst_evening = min(pairs, key=lambda x: evening_rank.get(x[1].evening_compatible, 0))
            if worst_evening[1].evening_compatible == "no":
                note = f"Note: {worst_evening[0]} requires {self._schedule_desc(worst_evening[1])}"
                if worst_evening[1].credential_path == "ce_only":
                    note += " and is CE-only."
                else:
                    note += "."
                parts.append(note)
        return " ".join(parts)

    # -- tools --------------------------------------------------------------

    @tool
    def search_programs(
        self,
        query: Optional[str] = None,
        provider_id: Optional[str] = None,
        program_type: Optional[List[str]] = None,
        modality: Optional[List[str]] = None,
        max_total_cost_usd: Optional[float] = None,
        max_duration_months: Optional[float] = None,
        min_ce_credits: Optional[int] = None,
        evening_compatible: str = "any",
        clinical_track: bool = False,
        credential_path: Optional[List[str]] = None,
        sort_by: str = "relevance",
        max_results: int = 20,
    ) -> dict:
        """Discover and filter the certificate catalog.

        Args:
            query: Free-text search across program name, provider name, and notes.
            provider_id: Restrict to one provider slug from list_providers.
            program_type: Include programs whose program_type is in the list.
            modality: Include programs whose modality is in the list.
            max_total_cost_usd: Return only programs with total_cost_usd at or below this amount.
            max_duration_months: Return only programs with duration_min_months at or below this value.
            min_ce_credits: Return only programs with ce_credits at or above this value.
            evening_compatible: Filter by evening compatibility; yes, partial, or any.
            clinical_track: When false, hides clinical-track programs; set true to include them.
            credential_path: Include programs whose credential_path is in the list.
            sort_by: total_cost_usd, duration_min_months, weekly_commitment_hours, or relevance.
            max_results: Maximum number of results to return.

        Returns:
            Dictionary with count, filters_applied, and matching program summaries.
        """
        allowed_types = {"undergraduate_certificate", "graduate_certificate", "post_masters_certificate", "continuing_education", "professional_training"}
        allowed_modalities = {"online_asynchronous", "online_live", "hybrid_low_residency", "in_person", "hybrid_online_inperson"}
        allowed_paths = {"none", "reat", "atr", "ce_only"}
        allowed_sorts = {"total_cost_usd", "duration_min_months", "weekly_commitment_hours", "relevance"}
        allowed_evening = {"yes", "partial", "any"}

        if provider_id is not None and provider_id not in self.config.providers:
            return {"error": "INVALID_FILTER", "message": "Unknown provider_id or unsupported enum value."}
        if evening_compatible not in allowed_evening:
            return {"error": "INVALID_FILTER", "message": "Unknown provider_id or unsupported enum value."}
        if sort_by not in allowed_sorts:
            return {"error": "INVALID_FILTER", "message": "Unknown provider_id or unsupported enum value."}
        if program_type is not None and not set(program_type).issubset(allowed_types):
            return {"error": "INVALID_FILTER", "message": "Unknown provider_id or unsupported enum value."}
        if modality is not None and not set(modality).issubset(allowed_modalities):
            return {"error": "INVALID_FILTER", "message": "Unknown provider_id or unsupported enum value."}
        if credential_path is not None and not set(credential_path).issubset(allowed_paths):
            return {"error": "INVALID_FILTER", "message": "Unknown provider_id or unsupported enum value."}
        if max_total_cost_usd is not None and max_total_cost_usd < 0:
            return {"error": "INVALID_FILTER", "message": "Unknown provider_id or unsupported enum value."}
        if max_duration_months is not None and max_duration_months <= 0:
            return {"error": "INVALID_FILTER", "message": "Unknown provider_id or unsupported enum value."}
        if min_ce_credits is not None and min_ce_credits < 0:
            return {"error": "INVALID_FILTER", "message": "Unknown provider_id or unsupported enum value."}
        if max_results < 1:
            return {"error": "INVALID_FILTER", "message": "Unknown provider_id or unsupported enum value."}

        matched = []
        for pid in _PROGRAM_ORDER:
            prog = self.config.programs[pid]
            prov = self.config.providers[prog.provider_id]
            if query is not None:
                haystack = f"{prog.name} {prov.name} {prog.notes}".lower()
                if query.lower() not in haystack:
                    continue
            if provider_id is not None and prog.provider_id != provider_id:
                continue
            if program_type is not None and prog.program_type not in program_type:
                continue
            if modality is not None and prog.modality not in modality:
                continue
            if max_total_cost_usd is not None:
                if prog.total_cost_usd is None or prog.total_cost_usd > max_total_cost_usd:
                    continue
            if max_duration_months is not None and prog.duration_min_months > max_duration_months:
                continue
            if min_ce_credits is not None and prog.ce_credits < min_ce_credits:
                continue
            if evening_compatible == "yes" and prog.evening_compatible != "yes":
                continue
            if evening_compatible == "partial" and prog.evening_compatible not in ("yes", "partial"):
                continue
            if not clinical_track and prog.clinical_track:
                continue
            if credential_path is not None and prog.credential_path not in credential_path:
                continue
            matched.append(pid)

        if sort_by == "total_cost_usd":
            matched.sort(key=lambda pid: (self.config.programs[pid].total_cost_usd is None, self.config.programs[pid].total_cost_usd if self.config.programs[pid].total_cost_usd is not None else 0.0))
        elif sort_by == "duration_min_months":
            matched.sort(key=lambda pid: self.config.programs[pid].duration_min_months)
        elif sort_by == "weekly_commitment_hours":
            matched.sort(key=lambda pid: self.config.programs[pid].weekly_commitment_hours)

        final = matched[:max_results]

        filters_applied = {
            "evening_compatible": evening_compatible,
            "clinical_track": clinical_track,
            "sort_by": sort_by if sort_by == "relevance" else f"{sort_by}:asc",
        }
        if query is not None:
            filters_applied["query"] = query
        if provider_id is not None:
            filters_applied["provider_id"] = provider_id
        if program_type is not None:
            filters_applied["program_type"] = list(program_type)
        if modality is not None:
            filters_applied["modality"] = list(modality)
        if max_total_cost_usd is not None:
            filters_applied["max_total_cost_usd"] = max_total_cost_usd
        if max_duration_months is not None:
            filters_applied["max_duration_months"] = max_duration_months
        if min_ce_credits is not None:
            filters_applied["min_ce_credits"] = min_ce_credits
        if credential_path is not None:
            filters_applied["credential_path"] = list(credential_path)
        if max_results != 20:
            filters_applied["max_results"] = max_results

        return {
            "count": len(final),
            "filters_applied": filters_applied,
            "results": [self._program_summary(pid) for pid in final],
        }

    @tool
    def get_program(self, program_id: str) -> dict:
        """Return the full catalog record for one program.

        Args:
            program_id: Slug of the program to fetch.

        Returns:
            Dictionary with every program field and the owning provider nested.
        """
        if program_id not in self.config.programs:
            return {"error": "UNKNOWN_PROGRAM", "program_id": program_id}
        prog = self.config.programs[program_id]
        prov = self.config.providers[prog.provider_id]
        return {
            "program_id": prog.program_id,
            "name": prog.name,
            "provider": self._provider_summary(prov),
            "program_type": prog.program_type,
            "modality": prog.modality,
            "meeting_pattern": prog.meeting_pattern,
            "evening_compatible": prog.evening_compatible,
            "evening_note": prog.evening_note,
            "credits": prog.credits,
            "credit_cost_usd": prog.credit_cost_usd,
            "total_cost_usd": prog.total_cost_usd,
            "fees": [self._fee_dict(fee) for fee in prog.fees],
            "duration_min_months": prog.duration_min_months,
            "duration_max_months": prog.duration_max_months,
            "total_hours": prog.total_hours,
            "ce_credits": prog.ce_credits,
            "weekly_commitment_hours": prog.weekly_commitment_hours,
            "clinical_track": prog.clinical_track,
            "credential_path": prog.credential_path,
            "start_dates": [self._start_date_dict(sd) for sd in prog.start_dates],
            "admission_requirements": list(prog.admission_requirements),
            "website": prog.website,
            "notes": prog.notes,
        }

    @tool
    def list_providers(self) -> dict:
        """Discover valid provider slugs and program counts.

        Args:
            None.

        Returns:
            Dictionary with a count and a providers list including program_count.
        """
        providers = []
        for pid in _PROVIDER_ORDER:
            prov = self.config.providers[pid]
            program_count = sum(1 for prog_id in _PROGRAM_ORDER if self.config.programs[prog_id].provider_id == pid)
            providers.append({
                "provider_id": pid,
                "name": prov.name,
                "provider_type": prov.provider_type,
                "location": prov.location,
                "program_count": program_count,
            })
        return {"count": len(providers), "providers": providers}

    @tool
    def get_provider(self, provider_id: str) -> dict:
        """Return a provider's full record and all its programs.

        Args:
            provider_id: Slug of the provider to fetch.

        Returns:
            Dictionary with the full provider object and program summaries.
        """
        if provider_id not in self.config.providers:
            return {"error": "UNKNOWN_PROVIDER", "provider_id": provider_id}
        prov = self.config.providers[provider_id]
        programs = [
            self._program_summary(prog_id)
            for prog_id in _PROGRAM_ORDER
            if self.config.programs[prog_id].provider_id == provider_id
        ]
        return {"provider": prov.model_dump(), "programs": programs}

    @tool
    def list_credentials(self) -> dict:
        """Discover the full credential glossary.

        Args:
            None.

        Returns:
            Dictionary with a count and all credential glossary entries.
        """
        return {
            "count": len(_CREDENTIAL_ORDER),
            "credentials": [self.config.credentials[cid].model_dump() for cid in _CREDENTIAL_ORDER],
        }

    @tool
    def get_credential(self, credential_id: str) -> dict:
        """Return one credential's full requirements.

        Args:
            credential_id: Slug of the credential to fetch.

        Returns:
            Dictionary with the full credential object.
        """
        if credential_id not in self.config.credentials:
            return {"error": "UNKNOWN_CREDENTIAL", "credential_id": credential_id}
        return self.config.credentials[credential_id].model_dump()

    @tool
    def compare_programs(self, program_ids: List[str]) -> dict:
        """Put 1 to 5 programs side by side and summarize the comparison.

        Args:
            program_ids: 1 to 5 program slugs to compare.

        Returns:
            Dictionary with a comparison table and a narrative summary.
        """
        if len(program_ids) > 5:
            return {"error": "TOO_MANY_PROGRAMS", "message": "Compare at most 5 programs."}
        if not program_ids:
            return {"error": "INVALID_PARAMETER", "message": "Provide at least 1 program."}
        for pid in program_ids:
            if pid not in self.config.programs:
                return {"error": "UNKNOWN_PROGRAM", "program_id": pid}

        programs = [self.config.programs[pid] for pid in program_ids]
        table = {
            "Provider": [self.config.providers[p.provider_id].name for p in programs],
            "Type": [p.program_type for p in programs],
            "Modality": [self._modality_display(p) for p in programs],
            "Credits": [p.credits for p in programs],
            "Total cost (USD)": [p.total_cost_usd for p in programs],
            "Length": [self._length_display(p) for p in programs],
            "CE hours": [p.ce_credits for p in programs],
            "Evening compatible": [p.evening_compatible for p in programs],
            "Credential path": [p.credential_path for p in programs],
        }
        return {
            "programs": list(program_ids),
            "table": table,
            "summary": self._compare_summary(program_ids, programs),
        }

    @tool
    def estimate_total_cost(self, program_id: str, pace: str = "standard") -> dict:
        """Project total, fees, duration, and effective monthly cost for a program.

        Args:
            program_id: Slug of the program to estimate.
            pace: fastest, standard, or extended; selects the duration for monthly cost.

        Returns:
            Dictionary with tuition, fees, estimated total, duration, and monthly cost.
        """
        if program_id not in self.config.programs:
            return {"error": "UNKNOWN_PROGRAM", "program_id": program_id}
        if pace not in ("fastest", "standard", "extended"):
            return {"error": "INVALID_PARAMETER", "message": "pace must be fastest, standard, or extended."}

        prog = self.config.programs[program_id]
        tuition = None
        if prog.total_cost_usd is not None:
            tuition = prog.total_cost_usd
        elif prog.credits is not None and prog.credit_cost_usd is not None:
            tuition = prog.credits * prog.credit_cost_usd
        else:
            return {
                "error": "PROGRAM_COST_NOT_PUBLISHED",
                "message": self._cost_not_published_message(program_id),
            }

        fees = sum(fee.amount_usd for fee in prog.fees)
        estimated_total = round(tuition + fees, 2)
        if pace == "fastest":
            duration = prog.duration_min_months
        else:
            duration = prog.duration_max_months if prog.duration_max_months is not None else prog.duration_min_months
        effective_monthly = round(estimated_total / duration, 2)

        return {
            "program_id": program_id,
            "pace": pace,
            "tuition_usd": round(tuition, 2),
            "fees_usd": round(fees, 2),
            "estimated_total_usd": estimated_total,
            "duration_months": duration,
            "effective_monthly_usd": effective_monthly,
            "pace_note": self._pace_note(program_id),
        }

    @tool
    def check_evening_fit(
        self,
        program_id: str,
        weekly_hours_available: int,
        evenings_only: bool = True,
        max_duration_months: Optional[float] = None,
        budget_usd: Optional[float] = None,
    ) -> dict:
        """Evaluate one program against an evening-only adult's constraints.

        Args:
            program_id: Slug of the program to evaluate.
            weekly_hours_available: Hours per week the user can commit; must be greater than 0.
            evenings_only: Whether the user can only study in the evening.
            max_duration_months: Maximum acceptable completion length in months; optional.
            budget_usd: Maximum acceptable total cost; optional.

        Returns:
            Dictionary with fit, reasons, and up to 3 alternative suggestions.
        """
        if program_id not in self.config.programs or weekly_hours_available <= 0:
            return {"error": "INVALID_PARAMETER", "message": "Invalid program_id or non-positive weekly_hours_available."}
        if max_duration_months is not None and max_duration_months <= 0:
            return {"error": "INVALID_PARAMETER", "message": "Invalid program_id or non-positive weekly_hours_available."}
        if budget_usd is not None and budget_usd < 0:
            return {"error": "INVALID_PARAMETER", "message": "Invalid program_id or non-positive weekly_hours_available."}

        prog = self.config.programs[program_id]
        reasons = []
        hard_fail = False
        schedule_partial = False

        schedule_status = self._schedule_status(prog, evenings_only)
        if schedule_status == "fail":
            hard_fail = True
            reasons.append(self._schedule_fail_reason(prog))
        elif schedule_status == "partial":
            schedule_partial = True
            reasons.append(self._schedule_caveat_reason(prog))
        else:
            reasons.append(self._schedule_ok_reason(prog))

        if prog.weekly_commitment_hours > weekly_hours_available:
            hard_fail = True
            reasons.append(
                f"Weekly load conflict: requires {prog.weekly_commitment_hours} hrs/week, "
                f"more than the {weekly_hours_available} available."
            )

        if max_duration_months is not None:
            if prog.duration_min_months > max_duration_months:
                hard_fail = True
                reasons.append(
                    f"Duration conflict: minimum {self._fmt_num(prog.duration_min_months)} months "
                    f"exceeds {self._fmt_duration_limit(max_duration_months)}."
                )
            else:
                reasons.append(
                    f"Duration OK: {self._duration_display(prog)} within {self._fmt_duration_limit(max_duration_months)}."
                )

        if budget_usd is not None:
            if prog.total_cost_usd is not None and prog.total_cost_usd > budget_usd:
                hard_fail = True
                reasons.append(
                    f"Budget conflict: ${prog.total_cost_usd:,.0f} exceeds ${budget_usd:,.0f} budget."
                )
            elif prog.total_cost_usd is not None:
                reasons.append(
                    f"Budget OK: ${prog.total_cost_usd:,.0f} within ${budget_usd:,.0f} budget."
                )
            else:
                reasons.append("Budget OK: no fixed published total.")

        if hard_fail:
            fit = "low"
        elif schedule_partial:
            fit = "medium"
        else:
            fit = "high"

        alternatives = self._evening_alternatives(
            program_id, weekly_hours_available, evenings_only, max_duration_months, budget_usd
        )
        return {
            "program_id": program_id,
            "fit": fit,
            "reasons": reasons,
            "alternatives": alternatives,
        }

    @tool
    def save_program(self, program_id: str) -> dict:
        """Add a program to the single-session wishlist.

        Args:
            program_id: Slug of the program to save.

        Returns:
            Dictionary with the updated wishlist and a note.
        """
        if program_id not in self.config.programs:
            return {"error": "UNKNOWN_PROGRAM", "program_id": program_id}
        if program_id in self.config.wishlist:
            return {"saved": list(self.config.wishlist), "note": "Already in wishlist (no change)."}
        self.config.wishlist.append(program_id)
        return {"saved": list(self.config.wishlist), "note": "Added to wishlist."}

    @tool
    def list_saved_programs(self) -> dict:
        """Verify the current wishlist and get live program details.

        Args:
            None.

        Returns:
            Dictionary with the saved list of live program summaries.
        """
        saved = []
        for pid in self.config.wishlist:
            prog = self.config.programs[pid]
            saved.append({
                "program_id": pid,
                "name": prog.name,
                "provider": self.config.providers[prog.provider_id].name,
                "total_cost_usd": prog.total_cost_usd,
                "evening_compatible": prog.evening_compatible,
                "clinical_track": prog.clinical_track,
            })
        return {"saved": saved}

    @tool
    def remove_saved_program(self, program_id: str) -> dict:
        """Remove a saved program from the wishlist.

        Args:
            program_id: Slug of the program to remove.

        Returns:
            Dictionary with the updated wishlist and a note.
        """
        if program_id not in self.config.wishlist:
            return {"error": "PROGRAM_NOT_IN_WISHLIST", "program_id": program_id}
        self.config.wishlist = [pid for pid in self.config.wishlist if pid != program_id]
        return {"saved": list(self.config.wishlist), "note": "Removed from wishlist."}


TOOL_CLASS = ArtTherapyCatalog
