"""DLSE/ECU Electrician Certification Portal — single-candidate case simulation.

Mario Alvarado, an Electrician Trainee, maintains an OJT hour log, submits a
Certified General Electrician examination application based on on-the-job
experience, pays the non-refundable $175 fee, is placed on hold by ECU for a
supervisor-classification mismatch in the Reyes Electric entries, corrects the
log, responds to the hold notice, and eventually receives the ELIGIBILITY_NOTICE.

All state lives in the top-level Pydantic model. Time is a string in state and
advances only as an explicit tool effect (the ECU 30-day review window is
elapsed by ``track_review_status``). Everything is deterministic.
"""

from __future__ import annotations

import copy
import re
from datetime import date, datetime, timedelta
from typing import Dict, List, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Reference constants
# ---------------------------------------------------------------------------

# CCR Title 8 § 291.1(a)(2): General Electrician experience areas and caps.
AREA_CAPS: Dict[str, int] = {
    "stock_room_and_material_handling": 300,
    "residential_wiring": 3000,
    "commercial_wiring": 6000,
    "industrial_wiring": 6000,
    "voice_data_video_installation": 1500,
    "underground_conduit_installation": 750,
    "troubleshooting_and_maintenance": 1500,
    "finish_work_and_fixtures": 600,
    "fire_life_safety_nurse_call": 600,
}

# Fee schedule used by this single-exam scenario (CCR §291.2(a)).
APPLICATION_FEE_AMOUNT = 75.0
EXAM_FEE_AMOUNT = 100.0
TOTAL_FEE = APPLICATION_FEE_AMOUNT + EXAM_FEE_AMOUNT

MIN_EXPERIENCE_HOURS = 8000
ECU_REVIEW_DAYS = 30

ALLOWED_DOC_TYPES = {
    "SSA_7050",
    "EMPLOYMENT_VERIFICATION_LETTER",
    "RSI_TRANSCRIPT",
    "APPROVED_CURRICULUM_CERTIFICATE",
    "OTHER",
}

RESPONSE_REQUIRED_TYPES = {"HOLD_NOTICE", "DEFICIENCY_REQUEST"}


def _shift_date(value: str, days: int) -> str:
    """Add a number of days to an ISO date string, returning an ISO date."""
    return (date.fromisoformat(value) + timedelta(days=days)).isoformat()


def _shift_iso(value: str, days: int) -> str:
    """Add a number of days to an ISO-8601 datetime string."""
    return (datetime.fromisoformat(value) + timedelta(days=days)).isoformat()


def _one_year_later_date(value: str) -> str:
    """Return the ISO date one calendar year after an ISO-8601 datetime."""
    d = datetime.fromisoformat(value).date()
    try:
        nd = d.replace(year=d.year + 1)
    except ValueError:  # pragma: no cover - Feb 29 defensive clamp
        nd = d.replace(year=d.year + 1, day=28)
    return nd.isoformat()


def _human_reason(code: str) -> str:
    """Human-readable explanation for an ECU deficiency/hold reason code."""
    messages = {
        "INSUFFICIENT_HOURS": "The verified OJT total is below 8,000 hours.",
        "INSUFFICIENT_CATEGORY_SPREAD": "Verified experience must include two or more of the §291.1 work areas.",
        "AREA_CAP_EXCEEDED": "One or more §291.1 work areas exceed the maximum countable hours.",
        "SSA_REPORT_MISSING": "An SSA-7050 earnings report must be submitted with the application.",
        "UNVERIFIED_ENTRIES": "The OJT log contains entries that are not verified.",
        "SUPERVISOR_CREDENTIAL_MISMATCH": "OJT entries were verified by a supervisor who does not hold an active Certified General Electrician credential.",
    }
    return messages.get(code, code)


# ---------------------------------------------------------------------------
# Database schema
# ---------------------------------------------------------------------------


class MailingAddress(BaseModel):
    """US mailing address where DLSE and the test vendor send correspondence."""

    street: str = Field(default="", description="Street address, e.g., 1234 N. Fresno St")
    city: str = Field(default="", description="City")
    state: str = Field(default="CA", description="Two-letter state code")
    zip: str = Field(default="", description="ZIP code")


class Applicant(BaseModel):
    """The candidate identity record; must match the driver's license."""

    applicant_id: str = Field(default="M-1001", description="Portal key")
    first_name: str = Field(default="Mario", description="First name exactly as on the driver's license")
    middle_name: str = Field(default="", description="Middle name exactly as on the driver's license")
    last_name: str = Field(default="Alvarado", description="Last name exactly as on the driver's license")
    other_names_used: List[str] = Field(default_factory=list, description="Other names used as an electrician within five years")
    date_of_birth: str = Field(default="1985-06-14", description="ISO date of birth")
    driver_license_number: str = Field(default="F3348216", description="California driver's license/ID number")
    mailing_address: MailingAddress = Field(default_factory=MailingAddress, description="Mailing address")
    phone_day: str = Field(default="555-0100", description="Daytime telephone number")
    phone_evening: str = Field(default="", description="Evening telephone number")
    email: str = Field(default="mario.alvarado@example.com", description="Portal email")
    spanish_exam_requested: bool = Field(default=False, description="Request a Spanish language examination")


class ElectricianTraineeRegistration(BaseModel):
    """Mario's Electrician Trainee registration (legal basis to accumulate hours)."""

    et_registration_id: str = Field(default="ET-2024-88412", description="Trainee card/registration number")
    status: str = Field(default="ACTIVE", description="ACTIVE or INACTIVE; only ACTIVE permits starting an application")
    registered_on: str = Field(default="2022-06-01", description="Initial registration date")
    renewal_due: str = Field(default="2026-06-01", description="Annual renewal due date")
    school_code: str = Field(default="137", description="ECU-approved school code")
    curriculum_status: str = Field(default="ENROLLED", description="ENROLLED or COMPLETED_APPROVED_CURRICULUM")


class ApprovedSchool(BaseModel):
    """An ECU-approved school for RSI/enrollment proof."""

    school_code: str = Field(..., description="ECU-approved school code")
    school_name: str = Field(..., description="Name of the school")
    note: Optional[str] = Field(default=None, description="Published notice, if any")


class Employer(BaseModel):
    """A C-10 electrical contractor for whom OJT hours count."""

    employer_id: str = Field(..., description="Internal employer key")
    legal_name: str = Field(..., description="Legal name of the C-10 contractor")
    cslb_license_number: str = Field(..., description="Contractor's C-10 CSLB license number")
    address: str = Field(..., description="Employer location")
    employer_letter_of_verification: bool = Field(default=True, description="Employment verification letter on file")


class CertifiedElectrician(BaseModel):
    """Registry record for a supervising Certified Electrician."""

    cert_id: str = Field(..., description="Certification number printed on the card")
    full_name: str = Field(..., description="Certified electrician name")
    classification: str = Field(..., description="Certification classification")
    status: str = Field(..., description="ACTIVE, EXPIRED, or REVOKED")
    expiration_date: str = Field(..., description="Card expiration date")


class OjtLogEntry(BaseModel):
    """One row of Mario's on-the-job-training hour log."""

    entry_id: str = Field(..., description="Log row key")
    work_date: str = Field(..., description="ISO date the hours were performed")
    employer_id: str = Field(..., description="C-10 employer for whom the work was performed")
    site_description: Optional[str] = Field(default=None, description="Optional project/site description")
    work_area: str = Field(..., description="One of the nine §291.1(a)(2) work areas")
    hours: int = Field(..., gt=0, description="Positive whole hours claimed")
    supervisor_cert_id: str = Field(..., description="Certified Electrician who supervised the work")
    verified_on: Optional[str] = Field(default=None, description="ISO date of supervisor attestation; null until verified")
    verification_status: str = Field(default="PENDING", description="PENDING, VERIFIED, or REJECTED")
    ecn_rejection_reason: Optional[str] = Field(default=None, description="ECU reason when REJECTED; null otherwise")


class Document(BaseModel):
    """A proof attachment uploaded to the case/application."""

    document_id: str = Field(..., description="Document key")
    doc_type: str = Field(..., description="SSA_7050, EMPLOYMENT_VERIFICATION_LETTER, RSI_TRANSCRIPT, APPROVED_CURRICULUM_CERTIFICATE, or OTHER")
    file_name: str = Field(..., description="Uploaded file name")
    uploaded_at: Optional[str] = Field(default=None, description="ISO datetime of upload")
    status: str = Field(default="UPLOADED", description="UPLOADED or SUBMITTED")


class InvoiceLineItem(BaseModel):
    """A line item on a fee invoice."""

    code: str = Field(..., description="Line item code, e.g., APPLICATION_FEE")
    amount: float = Field(..., ge=0.0, description="Line item amount")


class FeeInvoice(BaseModel):
    """Non-refundable fee invoice that must be PAID before submission."""

    invoice_id: str = Field(..., description="Invoice key")
    application_id: str = Field(..., description="Application to which the invoice belongs")
    line_items: List[InvoiceLineItem] = Field(default_factory=list, description="APPLICATION_FEE $75.00 and EXAM_FEE $100.00")
    amount_due: float = Field(default=175.0, ge=0.0, description="Total amount due")
    status: str = Field(default="UNPAID", description="UNPAID or PAID")
    paid_at: Optional[str] = Field(default=None, description="ISO datetime when paid; null while unpaid")
    confirmation_number: Optional[str] = Field(default=None, description="Payment confirmation number")


class ExamApplication(BaseModel):
    """The Certification and Examination application, its status and proof."""

    application_id: str = Field(..., description="Application key")
    classification_requested: str = Field(default="GENERAL_ELECTRICIAN", description="Certification classification requested")
    basis_of_qualification: str = Field(default="ON_THE_JOB_EXPERIENCE", description="Proof pathway")
    applicant_snapshot: Applicant = Field(default_factory=Applicant, description="Copy of applicant identity as filed")
    document_ids: List[str] = Field(default_factory=list, description="Foreign keys into the top-level documents registry")
    invoice_id: str = Field(..., description="Linked fee invoice key")
    status: str = Field(default="DRAFT", description="DRAFT, SUBMITTED, UNDER_REVIEW, HOLD, or ELIGIBLE")
    hold_reasons: Optional[List[str]] = Field(default=None, description="ECU deficiency codes; null when not held")
    submitted_at: Optional[str] = Field(default=None, description="ISO datetime of submission")
    decision_at: Optional[str] = Field(default=None, description="ISO datetime of the most recent ECU review decision")
    expires_at: Optional[str] = Field(default=None, description="One year after an ELIGIBILITY_NOTICE")


class CaseMessage(BaseModel):
    """Posted ECU correspondence in the case file."""

    message_id: str = Field(..., description="Message key")
    message_type: str = Field(..., description="APPLICATION_ACKNOWLEDGED, DEFICIENCY_REQUEST, HOLD_NOTICE, ELIGIBILITY_NOTICE, or STATUS_UPDATE")
    subject: str = Field(..., description="Message header")
    body: str = Field(..., description="Letter text")
    posted_at: str = Field(..., description="ISO datetime the message arrived")
    read: bool = Field(default=False, description="False until opened with get_message")
    requires_response: bool = Field(default=False, description="True for DEFICIENCY_REQUEST and HOLD_NOTICE")
    status: str = Field(default="OPEN", description="OPEN, RESPONDED, or CLOSED")
    related_application_id: Optional[str] = Field(default=None, description="Application the message concerns")


# ---------------------------------------------------------------------------
# Default seed data builders (deterministic, fresh copies per construction)
# ---------------------------------------------------------------------------

_SCHOOL_ROWS = [
    ("105", "American River College", None),
    ("106", "Los Angeles Trade Technical College", None),
    ("108", "Western Electrical Contractors Association (WECA)", None),
    ("112", "San Joaquin Delta College", None),
    ("115", "Fresno City College", None),
    ("123", "Diablo Valley College", None),
    ("131", "Santa Rosa Junior College", "Inactive until further notice"),
    ("137", "Independent Training & Apprenticeship Program (I-TAP)", None),
    ("144", "Institute for Business Technology", None),
    ("151", "California Electrical Training Inc.", None),
    ("154", "Associated Builders & Contractors Northern California Chapter (ABC NorCal)", None),
    ("172", "Laney College", None),
    ("179", "San Mateo County Electrical JATC", None),
    ("181", "Los Angeles County Electrical JATC", None),
]


def _default_schools() -> Dict[str, ApprovedSchool]:
    schools: Dict[str, ApprovedSchool] = {}
    for code, name, note in _SCHOOL_ROWS:
        schools[code] = ApprovedSchool(school_code=code, school_name=name, note=note)
    return schools


def _default_employers() -> Dict[str, Employer]:
    return {
        "EMP-REYES": Employer(
            employer_id="EMP-REYES",
            legal_name="Reyes Electric, Inc.",
            cslb_license_number="C-10 #1003847",
            address="1234 Industrial Way, Fresno, CA",
            employer_letter_of_verification=True,
        ),
        "EMP-CVS": Employer(
            employer_id="EMP-CVS",
            legal_name="Central Valley Solar and Electric, Inc.",
            cslb_license_number="C-10 #1025190",
            address="5600 East Belmont Avenue, Fresno, CA",
            employer_letter_of_verification=True,
        ),
    }


def _default_certified_electricians() -> Dict[str, CertifiedElectrician]:
    return {
        "CGE-55891": CertifiedElectrician(
            cert_id="CGE-55891",
            full_name="D. R. Kowalski",
            classification="GENERAL_ELECTRICIAN",
            status="ACTIVE",
            expiration_date="2027-05-14",
        ),
        "CGE-41207": CertifiedElectrician(
            cert_id="CGE-41207",
            full_name="L. M. Ortega",
            classification="GENERAL_ELECTRICIAN",
            status="ACTIVE",
            expiration_date="2026-11-30",
        ),
        "CRE-73450": CertifiedElectrician(
            cert_id="CRE-73450",
            full_name="T. J. Nguyen",
            classification="RESIDENTIAL_ELECTRICIAN",
            status="ACTIVE",
            expiration_date="2026-08-22",
        ),
        "CGE-30118": CertifiedElectrician(
            cert_id="CGE-30118",
            full_name="P. A. Whitfield",
            classification="GENERAL_ELECTRICIAN",
            status="EXPIRED",
            expiration_date="2023-03-01",
        ),
        "CFL-22904": CertifiedElectrician(
            cert_id="CFL-22904",
            full_name="S. K. Rao",
            classification="FIRE_LIFE_SAFETY_TECH",
            status="ACTIVE",
            expiration_date="2027-01-19",
        ),
    }


def _default_ojt_log() -> Dict[str, OjtLogEntry]:
    """Build the pre-existing 204-row OJT log deterministically.

    Totals (all rows are VERIFIED at seed time):
      commercial_wiring ................ 6000 hours (at the §291.1 cap)
      residential_wiring ............... 1200 hours
      troubleshooting_and_maintenance ..  900 hours
    Grand total ........................ 8100 hours.

    LOG-0112 is the *Reyes Electric problem* row: 8 commercial-wiring hours at
    EMP-REYES verified by CRE-73450 (T. J. Nguyen, RESIDENTIAL_ELECTRICIAN).
    ECU review later rejects that row and places the application on hold.
    """
    log: Dict[str, OjtLogEntry] = {}
    counter = 0
    start = "2022-01-03"

    def make(work_date: str, employer_id: str, work_area: str, hours: int, supervisor_cert_id: str) -> None:
        nonlocal counter
        counter += 1
        eid = f"LOG-{counter:04d}"
        log[eid] = OjtLogEntry(
            entry_id=eid,
            work_date=work_date,
            employer_id=employer_id,
            site_description=None,
            work_area=work_area,
            hours=hours,
            supervisor_cert_id=supervisor_cert_id,
            verified_on=_shift_date(work_date, 7),
            verification_status="VERIFIED",
            ecn_rejection_reason=None,
        )

    # Commercial wiring, weeks 1..151 (150 weekly + one corrected 32-hour row).
    for i in range(1, 152):
        if i == 112:
            make(_shift_date(start, (i - 1) * 7), "EMP-REYES", "commercial_wiring", 8, "CRE-73450")
            continue
        employer_id = "EMP-REYES" if i % 2 == 0 else "EMP-CVS"
        supervisor = "CGE-41207" if i % 2 == 0 else "CGE-55891"
        hours = 32 if i == 150 else 40
        make(_shift_date(start, (i - 1) * 7), employer_id, "commercial_wiring", hours, supervisor)

    # Residential wiring, weeks 152..181 (30 rows x 40h = 1200h).
    for i in range(152, 182):
        supervisor = "CGE-55891" if i % 2 == 0 else "CGE-41207"
        make(_shift_date(start, (i - 1) * 7), "EMP-CVS", "residential_wiring", 40, supervisor)

    # Troubleshooting and maintenance, weeks 182..204 (22 x 40h + 20h = 900h).
    for i in range(182, 205):
        hours = 20 if i == 200 else 40
        supervisor = "CGE-55891" if i % 2 == 0 else "CGE-41207"
        make(_shift_date(start, (i - 1) * 7), "EMP-REYES", "troubleshooting_and_maintenance", hours, supervisor)

    return log


def _default_applicant() -> Applicant:
    applicant = Applicant()
    applicant.mailing_address = MailingAddress(
        street="1234 N. Fresno St", city="Fresno", state="CA", zip="93701"
    )
    applicant.phone_evening = "555-0199"
    return applicant


class DLSEPortalState(BaseModel):
    """Top-level scenario model holding the complete DLSE/ECU case state."""

    current_time: str = Field(default="2026-01-05T09:00:00-08:00", description="Current time as an ISO-8601 string")
    applicant: Applicant = Field(default_factory=_default_applicant, description="Candidate identity record")
    et_registration: ElectricianTraineeRegistration = Field(default_factory=ElectricianTraineeRegistration, description="Mario's ET registration")
    approved_schools: Dict[str, ApprovedSchool] = Field(default_factory=_default_schools, description="ECU-approved schools keyed by school code")
    employers: Dict[str, Employer] = Field(default_factory=_default_employers, description="C-10 employers keyed by employer_id")
    certified_electricians: Dict[str, CertifiedElectrician] = Field(default_factory=_default_certified_electricians, description="Certified electrician registry keyed by cert_id")
    ojt_log: Dict[str, OjtLogEntry] = Field(default_factory=_default_ojt_log, description="OJT hour log keyed by entry_id")
    documents: Dict[str, Document] = Field(default_factory=dict, description="Uploaded documents keyed by document_id")
    invoices: Dict[str, FeeInvoice] = Field(default_factory=dict, description="Fee invoices keyed by invoice_id")
    applications: Dict[str, ExamApplication] = Field(default_factory=dict, description="Exam applications keyed by application_id")
    messages: Dict[str, CaseMessage] = Field(default_factory=dict, description="Posted ECU messages keyed by message_id")


DATABASE_SCHEMA = [
    MailingAddress,
    Applicant,
    ElectricianTraineeRegistration,
    ApprovedSchool,
    Employer,
    CertifiedElectrician,
    OjtLogEntry,
    Document,
    InvoiceLineItem,
    FeeInvoice,
    ExamApplication,
    CaseMessage,
    DLSEPortalState,
]


# ---------------------------------------------------------------------------
# Environment class
# ---------------------------------------------------------------------------


class DLSEElectricianCertificationPortal:
    """Single-candidate DLSE/ECU Electrician Certification online portal."""

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = DLSEPortalState(**config)

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _error(code: str, message: str) -> dict:
        return {"error": {"code": code, "message": message}}

    def _next_number(self, keys: List[str], prefix: str) -> int:
        best = 0
        for key in keys:
            if key.startswith(prefix + "-"):
                tail = key[len(prefix) + 1:]
                if tail.isdigit():
                    best = max(best, int(tail))
        return best + 1

    def _active_application(self, application_id: Optional[str] = None):
        apps = self.config.applications
        if not apps:
            return None
        if application_id is not None:
            return apps.get(application_id)
        return apps[sorted(apps.keys())[0]]

    def _verified_totals(self) -> Dict[str, int]:
        totals: Dict[str, int] = {area: 0 for area in AREA_CAPS}
        for entry in self.config.ojt_log.values():
            if entry.verification_status == "VERIFIED" and entry.work_area in totals:
                totals[entry.work_area] += entry.hours
        return totals

    def _verified_hours_by_area(self) -> Dict[str, int]:
        totals = self._verified_totals()
        return {area: totals[area] for area in AREA_CAPS if totals[area] > 0}

    def _verified_total(self) -> int:
        return sum(self._verified_totals().values())

    def _documents_sorted(self, document_ids: List[str]) -> List[Document]:
        docs = [self.config.documents[did] for did in document_ids if did in self.config.documents]
        return sorted(docs, key=lambda d: (d.document_id,))

    def _entry_view(self, entry: OjtLogEntry) -> dict:
        employer = self.config.employers.get(entry.employer_id)
        supervisor = self.config.certified_electricians.get(entry.supervisor_cert_id)
        return {
            "entry_id": entry.entry_id,
            "work_date": entry.work_date,
            "employer_id": entry.employer_id,
            "employer_name": employer.legal_name if employer else None,
            "site_description": entry.site_description,
            "work_area": entry.work_area,
            "hours": entry.hours,
            "supervisor_cert_id": entry.supervisor_cert_id,
            "supervisor_name": supervisor.full_name if supervisor else None,
            "supervisor_classification": supervisor.classification if supervisor else None,
            "verification_status": entry.verification_status,
            "verified_on": entry.verified_on,
            "ecn_rejection_reason": entry.ecn_rejection_reason,
        }

    def _doc_view(self, doc: Document) -> dict:
        return {
            "document_id": doc.document_id,
            "doc_type": doc.doc_type,
            "file_name": doc.file_name,
            "uploaded_at": doc.uploaded_at,
            "status": doc.status,
        }

    def _invoice_view(self, invoice: FeeInvoice) -> dict:
        return {
            "invoice_id": invoice.invoice_id,
            "application_id": invoice.application_id,
            "line_items": [{"code": li.code, "amount": li.amount} for li in invoice.line_items],
            "amount_due": invoice.amount_due,
            "status": invoice.status,
            "paid_at": invoice.paid_at,
            "confirmation_number": invoice.confirmation_number,
        }

    def _snapshot_view(self, snapshot: Applicant) -> dict:
        addr = snapshot.mailing_address
        return {
            "first_name": snapshot.first_name,
            "middle_name": snapshot.middle_name,
            "last_name": snapshot.last_name,
            "other_names_used": list(snapshot.other_names_used),
            "date_of_birth": snapshot.date_of_birth,
            "driver_license_number": snapshot.driver_license_number,
            "mailing_address": {
                "street": addr.street,
                "city": addr.city,
                "state": addr.state,
                "zip": addr.zip,
            },
            "phone_day": snapshot.phone_day,
            "phone_evening": snapshot.phone_evening,
            "email": snapshot.email,
            "spanish_exam_requested": snapshot.spanish_exam_requested,
        }

    def _app_view(self, app: ExamApplication) -> dict:
        invoice = self.config.invoices.get(app.invoice_id)
        return {
            "application_id": app.application_id,
            "classification_requested": app.classification_requested,
            "basis_of_qualification": app.basis_of_qualification,
            "status": app.status,
            "hold_reasons": list(app.hold_reasons) if app.hold_reasons else None,
            "experience_totals": self._verified_hours_by_area(),
            "documents": [self._doc_view(d) for d in self._documents_sorted(app.document_ids)],
            "invoice": self._invoice_view(invoice) if invoice else None,
            "submitted_at": app.submitted_at,
            "decision_at": app.decision_at,
            "expires_at": app.expires_at,
            "applicant_snapshot": self._snapshot_view(app.applicant_snapshot),
        }

    def _message_summary(self, msg: CaseMessage, include_body: bool = False) -> dict:
        summary = {
            "message_id": msg.message_id,
            "message_type": msg.message_type,
            "posted_at": msg.posted_at,
            "subject": msg.subject,
            "requires_response": msg.requires_response,
            "status": msg.status,
            "read": msg.read,
            "related_application_id": msg.related_application_id,
        }
        if include_body:
            summary["body"] = msg.body
        return summary

    def _post_message(self, message_type: str, subject: str, body: str, requires_response: bool,
                      related_application_id: Optional[str]) -> CaseMessage:
        n = self._next_number(list(self.config.messages.keys()), "MSG")
        message_id = f"MSG-{n:04d}"
        msg = CaseMessage(
            message_id=message_id,
            message_type=message_type,
            subject=subject,
            body=body,
            posted_at=self.config.current_time,
            read=False,
            requires_response=requires_response,
            status="OPEN" if requires_response else "CLOSED",
            related_application_id=related_application_id,
        )
        self.config.messages[message_id] = msg
        return msg

    def _latest_message(self, application_id: str):
        related = [m for m in self.config.messages.values() if m.related_application_id == application_id]
        if not related:
            return None
        related.sort(key=lambda m: (m.posted_at, m.message_id))
        return self._message_summary(related[-1], include_body=True)

    def _is_ge_supervisor(self, cert_id: str) -> bool:
        cert = self.config.certified_electricians.get(cert_id)
        return bool(cert and cert.status == "ACTIVE" and cert.classification == "GENERAL_ELECTRICIAN")

    def _supervisor_validation_code(self, cert_id: str, require_ge: bool) -> Optional[str]:
        cert = self.config.certified_electricians.get(cert_id)
        if cert is None or cert.status != "ACTIVE":
            return "SUPERVISOR_INVALID"
        if require_ge and cert.classification != "GENERAL_ELECTRICIAN":
            return "SUPERVISOR_CLASSIFICATION_MISMATCH"
        return None

    def _proof_gate_failures(self, app: ExamApplication) -> List[str]:
        failures: List[str] = []
        totals = self._verified_totals()
        total = sum(totals.values())
        if total < MIN_EXPERIENCE_HOURS:
            failures.append("INSUFFICIENT_HOURS")
        active_areas = [area for area, hours in totals.items() if hours > 0]
        if len(active_areas) < 2:
            failures.append("INSUFFICIENT_CATEGORY_SPREAD")
        for area, hours in totals.items():
            if hours > AREA_CAPS[area]:
                failures.append("AREA_CAP_EXCEEDED")
                break
        docs = self._documents_sorted(app.document_ids)
        has_ssa = any(d.doc_type == "SSA_7050" and d.status in ("UPLOADED", "SUBMITTED") for d in docs)
        if not has_ssa:
            failures.append("SSA_REPORT_MISSING")
        rows = list(self.config.ojt_log.values())
        if any(e.verification_status == "PENDING" for e in rows):
            failures.append("UNVERIFIED_ENTRIES")
        if any(e.verification_status == "REJECTED" for e in rows):
            failures.append("SUPERVISOR_CREDENTIAL_MISMATCH")
        return failures

    def _ecu_audit_reject_bad_entries(self) -> List[str]:
        """Reject VERIFIED rows whose supervisor is not an ACTIVE General Electrician."""
        rejected: List[str] = []
        for entry in self.config.ojt_log.values():
            if entry.verification_status == "VERIFIED" and not self._is_ge_supervisor(entry.supervisor_cert_id):
                entry.verification_status = "REJECTED"
                entry.ecn_rejection_reason = "SUPERVISOR_CLASSIFICATION_MISMATCH"
                rejected.append(entry.entry_id)
        return sorted(rejected)

    def _rejected_entries_listing(self) -> str:
        rows = [e for e in self.config.ojt_log.values() if e.verification_status == "REJECTED"]
        rows.sort(key=lambda e: e.entry_id)
        parts = []
        for e in rows:
            emp = self.config.employers.get(e.employer_id)
            emp_name = emp.legal_name if emp else e.employer_id
            parts.append(
                f"{e.entry_id} ({emp_name}, {e.work_date}, {e.work_area}, verified by {e.supervisor_cert_id})"
            )
        return "; ".join(parts) if parts else "None"

    # ------------------------------------------------------------------
    # Discover / verify tools
    # ------------------------------------------------------------------

    @tool
    def get_case_file(self) -> dict:
        """Return the aggregated case dashboard for Mario.

        Args:
            None.

        Returns:
            Case overview with applicant footprint, current application,
            OJT log rollup, and unread message count.
        """
        app = self._active_application()
        log_rows = list(self.config.ojt_log.values())
        counts = {
            "entries": len(log_rows),
            "verified": sum(1 for e in log_rows if e.verification_status == "VERIFIED"),
            "pending": sum(1 for e in log_rows if e.verification_status == "PENDING"),
            "rejected": sum(1 for e in log_rows if e.verification_status == "REJECTED"),
        }
        et = self.config.et_registration
        applicant_summary = {
            "applicant_id": self.config.applicant.applicant_id,
            "first_name": self.config.applicant.first_name,
            "last_name": self.config.applicant.last_name,
            "driver_license_number": self.config.applicant.driver_license_number,
            "et_registration_id": et.et_registration_id,
            "et_status": et.status,
            "school_code": et.school_code,
            "curriculum_status": et.curriculum_status,
        }
        overview = {
            "applicant": applicant_summary,
            "application": self._app_view(app) if app else None,
            "ojt_log_summary": counts,
            "unread_messages": sum(1 for m in self.config.messages.values() if not m.read),
        }
        return overview

    @tool
    def list_messages(self, message_type: Optional[str] = None, unread_only: bool = False) -> dict:
        """List posted ECU correspondence in the case file.

        Args:
            message_type: Optional filter on message type.
            unread_only: When true, return only unread messages.

        Returns:
            Dictionary with a messages list and a total count.
        """
        msgs = [
            m for m in self.config.messages.values()
            if (message_type is None or m.message_type == message_type)
            and (not unread_only or not m.read)
        ]
        msgs.sort(key=lambda m: (m.posted_at, m.message_id))
        return {"messages": [self._message_summary(m) for m in msgs], "total": len(msgs)}

    @tool
    def get_message(self, message_id: str) -> dict:
        """Read the full text of one posted ECU message.

        Args:
            message_id: Identifier of the message to open.

        Returns:
            The full message object (marks the message read as a side effect).
        """
        msg = self.config.messages.get(message_id)
        if msg is None:
            return self._error("MESSAGE_NOT_FOUND", "No such case message exists.")
        if not msg.read:
            msg.read = True
        return self._message_summary(msg, include_body=True)

    @tool
    def get_exam_application(self, application_id: Optional[str] = None) -> dict:
        """Read the active or specified certification application.

        Args:
            application_id: Optional application identifier; defaults to active.

        Returns:
            Application object with status, hold reasons, live experience
            totals, documents, and payment state.
        """
        app = self._active_application(application_id)
        if app is None:
            return self._error("NO_APPLICATION", "No application exists.")
        return {"application": self._app_view(app)}

    @tool
    def list_ojt_entries(self, employer_id: Optional[str] = None, work_area: Optional[str] = None,
                         verification_status: Optional[str] = None) -> dict:
        """List Mario's OJT hour-log rows with a verified-hour rollup.

        Args:
            employer_id: Filter rows to one employer.
            work_area: Filter rows to one §291.1 work area.
            verification_status: Filter rows to PENDING, VERIFIED, or REJECTED.

        Returns:
            Dictionary with matching entries, verified hours by area, and the
            verified total across the whole log.
        """
        rows = [
            e for e in self.config.ojt_log.values()
            if (employer_id is None or e.employer_id == employer_id)
            and (work_area is None or e.work_area == work_area)
            and (verification_status is None or e.verification_status == verification_status)
        ]
        rows.sort(key=lambda e: e.entry_id)
        return {
            "entries": [self._entry_view(e) for e in rows],
            "verified_hours_by_area": self._verified_hours_by_area(),
            "verified_total": self._verified_total(),
        }

    @tool
    def get_ojt_entry(self, entry_id: str) -> dict:
        """Read one OJT log row with supervisor and ECU rejection details.

        Args:
            entry_id: Log row to read.

        Returns:
            The single OJT entry.
        """
        entry = self.config.ojt_log.get(entry_id)
        if entry is None:
            return self._error("ENTRY_NOT_FOUND", "No OJT log entry has that entry_id.")
        return self._entry_view(entry)

    @tool
    def lookup_certified_electrician(self, cert_id: str) -> dict:
        """Validate a supervisor certification credential like ECU's status search.

        Args:
            cert_id: Certification number to validate, e.g., CGE-55891.

        Returns:
            Verification statement for an ACTIVE certification.
        """
        cert = self.config.certified_electricians.get(cert_id)
        if cert is None:
            return self._error("CERT_NOT_FOUND", "That certification number is not in the ECU registry.")
        if cert.status == "EXPIRED":
            return self._error("CERT_EXPIRED", "That certification is expired.")
        if cert.status == "REVOKED":
            return self._error("CERT_REVOKED", "That certification has been revoked.")
        return {
            "cert_id": cert.cert_id,
            "full_name": cert.full_name,
            "classification": cert.classification,
            "status": cert.status,
            "expiration_date": cert.expiration_date,
        }

    @tool
    def list_approved_schools(self) -> dict:
        """Return the ECU-approved school reference list.

        Args:
            None.

        Returns:
            Dictionary containing the schools list.
        """
        schools = [self.config.approved_schools[k] for k in sorted(self.config.approved_schools.keys(), key=lambda s: int(s))]
        return {
            "schools": [
                {"school_code": s.school_code, "school_name": s.school_name, "note": s.note}
                for s in schools
            ]
        }

    # ------------------------------------------------------------------
    # Build & maintain the OJT hour log
    # ------------------------------------------------------------------

    @tool
    def add_ojt_entry(self, work_date: str, employer_id: str, work_area: str, hours: int,
                      site_description: Optional[str] = None, supervisor_cert_id: Optional[str] = None,
                      verified_on: Optional[str] = None) -> dict:
        """Add a new OJT hour-log row.

        Args:
            work_date: ISO date the work was performed.
            employer_id: C-10 employer key.
            work_area: One of the nine General Electrician work areas.
            hours: Positive whole hours claimed.
            site_description: Optional project/site description.
            supervisor_cert_id: Certified Electrician who supervised the work.
            verified_on: Optional ISO attestation date; when supplied the row is VERIFIED.

        Returns:
            The created OJT entry.
        """
        app = self._active_application()
        if app is not None and app.status in ("SUBMITTED", "UNDER_REVIEW", "ELIGIBLE"):
            return self._error(
                "ENTRY_AFTER_APPLICATION_LOCKED",
                "The OJT log is locked while the application is under review or eligible.",
            )
        if work_area not in AREA_CAPS:
            return self._error("INVALID_WORK_AREA", "That work area is not one of the §291.1(a)(2) areas.")
        if employer_id not in self.config.employers:
            return self._error("EMPLOYER_NOT_C10", "Hours only count for work performed for a C-10 contractor.")
        if not isinstance(hours, int) or hours <= 0:
            return self._error("INVALID_HOURS", "Hours must be a positive whole number.")
        code = self._supervisor_validation_code(supervisor_cert_id, require_ge=False)
        if code is not None:
            return self._error("SUPERVISOR_INVALID", "The supervisor certification is not ACTIVE or does not exist.")

        n = self._next_number(list(self.config.ojt_log.keys()), "LOG")
        entry_id = f"LOG-{n:04d}"
        if verified_on:
            entry = OjtLogEntry(
                entry_id=entry_id,
                work_date=work_date,
                employer_id=employer_id,
                site_description=site_description,
                work_area=work_area,
                hours=hours,
                supervisor_cert_id=supervisor_cert_id,
                verified_on=verified_on,
                verification_status="VERIFIED",
                ecn_rejection_reason=None,
            )
        else:
            entry = OjtLogEntry(
                entry_id=entry_id,
                work_date=work_date,
                employer_id=employer_id,
                site_description=site_description,
                work_area=work_area,
                hours=hours,
                supervisor_cert_id=supervisor_cert_id,
                verified_on=None,
                verification_status="PENDING",
                ecn_rejection_reason=None,
            )
        self.config.ojt_log[entry_id] = entry
        return self._entry_view(entry)

    @tool
    def verify_ojt_entry(self, entry_id: str, supervisor_cert_id: str, verified_on: str) -> dict:
        """Attest a PENDING (or REJECTED) OJT row as supervisor verification.

        Args:
            entry_id: Log row to attest.
            supervisor_cert_id: Valid, ACTIVE Certified Electrician cert number.
            verified_on: ISO attestation date.

        Returns:
            The updated OJT entry.
        """
        entry = self.config.ojt_log.get(entry_id)
        if entry is None:
            return self._error("ENTRY_NOT_FOUND", "No OJT log entry has that entry_id.")
        if entry.verification_status == "VERIFIED":
            return self._error("ENTRY_ALREADY_VERIFIED", "This entry is already verified.")
        app = self._active_application()
        require_ge = app is not None
        code = self._supervisor_validation_code(supervisor_cert_id, require_ge=require_ge)
        if code == "SUPERVISOR_INVALID":
            return self._error("SUPERVISOR_INVALID", "The supervisor certification is not ACTIVE or does not exist.")
        if code == "SUPERVISOR_CLASSIFICATION_MISMATCH":
            return self._error(
                "SUPERVISOR_CLASSIFICATION_MISMATCH",
                "This supervisor credential does not support General Electrician work.",
            )
        entry.supervisor_cert_id = supervisor_cert_id
        entry.verified_on = verified_on
        entry.verification_status = "VERIFIED"
        entry.ecn_rejection_reason = None
        return self._entry_view(entry)

    @tool
    def update_ojt_entry(self, entry_id: str, work_date: Optional[str] = None,
                         employer_id: Optional[str] = None, work_area: Optional[str] = None,
                         hours: Optional[int] = None, site_description: Optional[str] = None,
                         supervisor_cert_id: Optional[str] = None) -> dict:
        """Correct an OJT row during DRAFT or after an ECU hold.

        Args:
            entry_id: Log row whose record is being corrected.
            work_date: New date of work if changed.
            employer_id: New C-10 employer if changed.
            work_area: New §291.1 area if changed.
            hours: New claimed hour count if changed.
            site_description: New optional site description if changed.
            supervisor_cert_id: New supervisor cert number if changed.

        Returns:
            The updated OJT entry (returned PENDING for re-attestation).
        """
        entry = self.config.ojt_log.get(entry_id)
        if entry is None:
            return self._error("ENTRY_NOT_FOUND", "No OJT log entry has that entry_id.")
        app = self._active_application()
        if app is not None and app.status == "ELIGIBLE":
            return self._error("APPLICATION_IN_ELIGIBLE_STATE", "The OJT log is locked because the application is ELIGIBLE.")
        if app is not None and app.status in ("SUBMITTED", "UNDER_REVIEW"):
            return self._error(
                "ENTRY_AFTER_APPLICATION_LOCKED",
                "The OJT log is locked while the application is under review.",
            )

        changed = any(v is not None for v in (work_date, employer_id, work_area, hours, site_description, supervisor_cert_id))
        if not changed:
            return self._entry_view(entry)

        # Validate every supplied replacement value before any write.
        if work_area is not None and work_area not in AREA_CAPS:
            return self._error("INVALID_WORK_AREA", "That work area is not one of the §291.1(a)(2) areas.")
        if employer_id is not None and employer_id not in self.config.employers:
            return self._error("EMPLOYER_NOT_C10", "Hours only count for work performed for a C-10 contractor.")
        if hours is not None and (not isinstance(hours, int) or hours <= 0):
            return self._error("INVALID_HOURS", "Hours must be a positive whole number.")
        if supervisor_cert_id is not None:
            code = self._supervisor_validation_code(supervisor_cert_id, require_ge=False)
            if code is not None:
                return self._error("SUPERVISOR_INVALID", "The supervisor certification is not ACTIVE or does not exist.")

        if work_date is not None:
            entry.work_date = work_date
        if employer_id is not None:
            entry.employer_id = employer_id
        if work_area is not None:
            entry.work_area = work_area
        if hours is not None:
            entry.hours = hours
        if site_description is not None:
            entry.site_description = site_description
        if supervisor_cert_id is not None:
            entry.supervisor_cert_id = supervisor_cert_id

        # Changed evidence must be re-attested.
        entry.verification_status = "PENDING"
        entry.verified_on = None
        entry.ecn_rejection_reason = None
        return self._entry_view(entry)

    @tool
    def remove_ojt_entry(self, entry_id: str) -> dict:
        """Remove an OJT row that has not yet been locked into a submitted review.

        PENDING and REJECTED rows may be removed at any time, including while a
        held application awaits revalidation. A VERIFIED row may also be removed
        before an application is submitted for review (no application yet or a
        DRAFT), because it has not fed any submitted proof totals; once the
        application has left DRAFT, VERIFIED rows are locked.

        Args:
            entry_id: Log row to remove.

        Returns:
            Dictionary confirming removal.
        """
        entry = self.config.ojt_log.get(entry_id)
        if entry is None:
            return self._error("ENTRY_NOT_FOUND", "No OJT log entry has that entry_id.")
        app = self._active_application()
        if app is not None and app.status == "ELIGIBLE":
            return self._error("APPLICATION_IN_ELIGIBLE_STATE", "The OJT log is locked because the application is ELIGIBLE.")
        if entry.verification_status == "VERIFIED" and app is not None and app.status not in ("DRAFT",):
            # Once the application has been submitted for review, every VERIFIED
            # row has fed its proof totals and cannot be silently removed; only
            # PENDING/REJECTED rows may be corrected away during a hold (G3/G6).
            return self._error(
                "ENTRY_LOCKED",
                "A VERIFIED entry that has fed a submitted application cannot be silently removed.",
            )
        del self.config.ojt_log[entry_id]
        return {"entry_id": entry_id, "status": "REMOVED"}

    # ------------------------------------------------------------------
    # Build the application & documents
    # ------------------------------------------------------------------

    @tool
    def start_exam_application(self, classification_requested: str = "GENERAL_ELECTRICIAN",
                               basis_of_qualification: str = "ON_THE_JOB_EXPERIENCE",
                               spanish_exam: bool = False) -> dict:
        """Open a new Certified General Electrician exam application as DRAFT.

        Args:
            classification_requested: Certification classification (fixed to GENERAL_ELECTRICIAN).
            basis_of_qualification: Proof pathway (fixed to ON_THE_JOB_EXPERIENCE).
            spanish_exam: Request a Spanish language exam.

        Returns:
            The new DRAFT application with its UNPAID $175 invoice.
        """
        if self.config.applications:
            return self._error("APPLICATION_ALREADY_OPEN", "An active application already exists.")
        if self.config.et_registration.status != "ACTIVE":
            return self._error(
                "ET_REGISTRATION_INACTIVE",
                "An ACTIVE Electrician Trainee registration is required to apply.",
            )
        if classification_requested != "GENERAL_ELECTRICIAN" or basis_of_qualification != "ON_THE_JOB_EXPERIENCE":
            return self._error(
                "UNSUPPORTED_APPLICATION",
                "This environment supports only GENERAL_ELECTRICIAN certification by ON_THE_JOB_EXPERIENCE.",
            )

        year = self.config.current_time[:4]
        n = self._next_number(list(self.config.applications.keys()), f"APP-{year}")
        application_id = f"APP-{year}-{n:05d}"
        invoice_id = f"INV-{year}-{n:05d}"

        snapshot = copy.deepcopy(self.config.applicant)
        snapshot.spanish_exam_requested = bool(spanish_exam)

        app = ExamApplication(
            application_id=application_id,
            classification_requested="GENERAL_ELECTRICIAN",
            basis_of_qualification="ON_THE_JOB_EXPERIENCE",
            applicant_snapshot=snapshot,
            document_ids=[],
            invoice_id=invoice_id,
            status="DRAFT",
            hold_reasons=None,
            submitted_at=None,
            decision_at=None,
            expires_at=None,
        )
        invoice = FeeInvoice(
            invoice_id=invoice_id,
            application_id=application_id,
            line_items=[
                InvoiceLineItem(code="APPLICATION_FEE", amount=APPLICATION_FEE_AMOUNT),
                InvoiceLineItem(code="EXAM_FEE", amount=EXAM_FEE_AMOUNT),
            ],
            amount_due=TOTAL_FEE,
            status="UNPAID",
            paid_at=None,
            confirmation_number=None,
        )
        self.config.applications[application_id] = app
        self.config.invoices[invoice_id] = invoice
        return {"application": self._app_view(app)}

    @tool
    def update_application_details(self, application_id: str, other_names_used: Optional[list] = None,
                                   phone_day: Optional[str] = None, phone_evening: Optional[str] = None,
                                   mailing_address: Optional[dict] = None,
                                   spanish_exam: Optional[bool] = None) -> dict:
        """Fill or correct the pre-submission applicant snapshot on a DRAFT.

        Args:
            application_id: DRAFT application to update.
            other_names_used: Other names used as an electrician within five years.
            phone_day: Daytime phone on the snapshot.
            phone_evening: Evening phone on the snapshot.
            mailing_address: Partial mailing-address dictionary on the snapshot.
            spanish_exam: Whether the Spanish exam is requested.

        Returns:
            The updated application.
        """
        app = self.config.applications.get(application_id)
        if app is None or app.status != "DRAFT":
            return self._error("APPLICATION_LOCKED", "Application details can no longer be changed.")
        snap = app.applicant_snapshot
        if other_names_used is not None:
            snap.other_names_used = [str(n) for n in other_names_used]
        if phone_day is not None:
            snap.phone_day = str(phone_day)
        if phone_evening is not None:
            snap.phone_evening = str(phone_evening)
        if mailing_address is not None:
            for key in ("street", "city", "state", "zip"):
                if key in mailing_address and mailing_address[key] is not None:
                    setattr(snap.mailing_address, key, str(mailing_address[key]))
        if spanish_exam is not None:
            snap.spanish_exam_requested = bool(spanish_exam)
        return {"application": self._app_view(app)}

    @tool
    def upload_document(self, application_id: str, doc_type: str, file_name: str) -> dict:
        """Attach a proof file to the application.

        Args:
            application_id: Application receiving the document.
            doc_type: One of SSA_7050, EMPLOYMENT_VERIFICATION_LETTER, RSI_TRANSCRIPT, APPROVED_CURRICULUM_CERTIFICATE, or OTHER.
            file_name: Uploaded file name.

        Returns:
            The created document.
        """
        app = self.config.applications.get(application_id)
        if app is None or app.status not in ("DRAFT", "HOLD"):
            return self._error("APPLICATION_LOCKED", "No editable application is available for document upload.")
        if doc_type not in ALLOWED_DOC_TYPES:
            return self._error("INVALID_DOC_TYPE", "That document type is not accepted.")
        n = self._next_number(list(self.config.documents.keys()), "DOC")
        document_id = f"DOC-{n}"
        doc = Document(
            document_id=document_id,
            doc_type=doc_type,
            file_name=str(file_name),
            uploaded_at=self.config.current_time,
            status="UPLOADED",
        )
        self.config.documents[document_id] = doc
        app.document_ids.append(document_id)
        return self._doc_view(doc)

    @tool
    def remove_document(self, document_id: str) -> dict:
        """Drop an attachment that has not been submitted with an application.

        Args:
            document_id: Document to remove.

        Returns:
            Dictionary confirming removal.
        """
        doc = self.config.documents.get(document_id)
        if doc is None:
            return self._error("DOCUMENT_NOT_FOUND", "No such document is attached to the case.")
        if doc.status == "SUBMITTED":
            return self._error("DOCUMENT_SUBMITTED", "A submitted document cannot be removed from the application.")
        owner_app = None
        for app in self.config.applications.values():
            if document_id in app.document_ids:
                owner_app = app
                break
        if owner_app is not None and owner_app.status not in ("DRAFT", "HOLD"):
            return self._error(
                "DOCUMENT_SUBMITTED",
                "The document can no longer be removed once the application is submitted for review.",
            )
        if owner_app is not None and document_id in owner_app.document_ids:
            owner_app.document_ids.remove(document_id)
        del self.config.documents[document_id]
        return {"document_id": document_id, "status": "REMOVED"}

    # ------------------------------------------------------------------
    # Pay, submit, respond, track
    # ------------------------------------------------------------------

    @tool
    def pay_invoice(self, invoice_id: str, card_last4: str, card_expiry: str) -> dict:
        """Pay the non-refundable $175 application and examination fees online.

        Args:
            invoice_id: Invoice to pay.
            card_last4: Simulated last four card digits (four digits; "0000" is declined).
            card_expiry: Simulated card expiration in MM/YY format.

        Returns:
            Dictionary containing the paid invoice.
        """
        invoice = self.config.invoices.get(invoice_id)
        if invoice is None:
            return self._error("INVOICE_NOT_FOUND", "No such invoice exists.")
        if invoice.status == "PAID":
            return self._error("INVOICE_ALREADY_PAID", "This invoice has already been paid.")
        last4 = str(card_last4 or "")
        expiry = str(card_expiry or "")
        declined = (
            not re.fullmatch(r"\d{4}", last4)
            or not re.fullmatch(r"(0[1-9]|1[0-2])/\d{2}", expiry)
            or last4 == "0000"
        )
        if declined:
            return self._error("PAYMENT_DECLINED", "The simulated payment was declined; no state changed.")
        suffix = invoice_id.rsplit("-", 1)[-1]
        invoice.status = "PAID"
        invoice.paid_at = self.config.current_time
        invoice.confirmation_number = f"CONF-{int(suffix):05d}" if suffix.isdigit() else "CONF-00001"
        return {"invoice": self._invoice_view(invoice)}

    @tool
    def submit_application(self, application_id: str) -> dict:
        """Submit a complete DRAFT application to ECU for review.

        Args:
            application_id: DRAFT application to submit.

        Returns:
            The submitted application and the APPLICATION_ACKNOWLEDGED message.
        """
        app = self.config.applications.get(application_id)
        if app is None or app.status != "DRAFT":
            return self._error("APPLICATION_NOT_DRAFT", "Only a DRAFT application can be submitted.")
        invoice = self.config.invoices.get(app.invoice_id)
        if invoice is None or invoice.status != "PAID":
            return self._error("FEES_UNPAID", "Application fees must be paid before the application can be submitted.")
        failures = self._proof_gate_failures(app)
        if failures:
            code = failures[0]
            return self._error(code, _human_reason(code))
        app.status = "SUBMITTED"
        app.submitted_at = self.config.current_time
        app.hold_reasons = None
        for doc in self._documents_sorted(app.document_ids):
            doc.status = "SUBMITTED"
        msg = self._post_message(
            "APPLICATION_ACKNOWLEDGED",
            "Application Acknowledged - Under Review",
            (
                f"The Division of Labor Standards Enforcement has received your application for Electrician "
                f"Examination and Certification ({app.application_id}). Your application and fee have been "
                f"accepted and are under review. Within 30 days of receipt, ECU will inform you in writing "
                f"whether you are eligible to take the certification examination or whether your application "
                f"is deficient. If you have not received a response within 4-6 weeks, contact ECU at "
                f"(510) 286-3900."
            ),
            requires_response=False,
            related_application_id=app.application_id,
        )
        return {
            "application": self._app_view(app),
            "message": self._message_summary(msg),
        }

    @tool
    def respond_to_message(self, message_id: str, response_note: Optional[str] = None,
                           document_ids: Optional[list] = None,
                           reconfirm_entries: bool = False) -> dict:
        """Answer an ECU HOLD_NOTICE or DEFICIENCY_REQUEST with corrected proof.

        Args:
            message_id: HOLD_NOTICE or DEFICIENCY_REQUEST to answer.
            response_note: Optional candidate note on the response.
            document_ids: Identifiers of corrected proof documents to submit.
            reconfirm_entries: True when the corrected OJT log entries are reconfirmed as proof.

        Returns:
            Dictionary with the responded message, the application state, and
            the new ECU message posted by the portal.
        """
        msg = self.config.messages.get(message_id)
        if (
            msg is None
            or msg.status != "OPEN"
            or not msg.requires_response
            or msg.message_type not in RESPONSE_REQUIRED_TYPES
        ):
            return self._error(
                "MESSAGE_NOT_RESPONDABLE",
                "Only OPEN HOLD_NOTICE or DEFICIENCY_REQUEST messages can be responded to.",
            )
        app = self._active_application(msg.related_application_id)
        if app is None:
            return self._error("MESSAGE_NOT_RESPONDABLE", "The message does not reference a valid application.")
        doc_ids = list(document_ids) if document_ids else []
        has_body = bool(response_note and str(response_note).strip()) or bool(doc_ids) or bool(reconfirm_entries)
        if not has_body:
            return self._error(
                "MISSING_REQUIRED_DOCUMENT",
                "A response must include corrected documents, a response note, or reconfirmation of corrected OJT entries.",
            )
        for did in doc_ids:
            doc = self.config.documents.get(did)
            if doc is None or did not in app.document_ids:
                return self._error(
                    "MISSING_REQUIRED_DOCUMENT",
                    f"Document {did} is not attached to this application.",
                )
        # All preconditions validated: transition the message.
        msg.status = "RESPONDED"
        for did in doc_ids:
            doc = self.config.documents.get(did)
            if doc is not None and doc.status == "UPLOADED":
                doc.status = "SUBMITTED"
        failures = self._proof_gate_failures(app)
        if not failures:
            app.status = "UNDER_REVIEW"
            app.hold_reasons = None
            app.decision_at = self.config.current_time
            status_body = (
                f"ECU has received your response to the notice on application {app.application_id}. "
                f"Your corrected application has been returned to review. Within 30 days ECU will inform "
                f"you in writing whether you are eligible to take the certification examination or whether "
                f"your application remains deficient."
            )
            if response_note and str(response_note).strip():
                status_body += " Candidate response note: " + str(response_note).strip()
            new_msg = self._post_message(
                "STATUS_UPDATE",
                "Application Resubmitted and Under Review",
                status_body,
                requires_response=False,
                related_application_id=app.application_id,
            )
            return {
                "message": self._message_summary(msg),
                "application": {
                    "application_id": app.application_id,
                    "status": app.status,
                    "hold_reasons": app.hold_reasons,
                },
                "new_message": self._message_summary(new_msg),
            }
        # G7: a still-failing response is still accepted as a message transition.
        app.status = "HOLD"
        app.hold_reasons = failures
        app.decision_at = self.config.current_time
        reason_lines = "; ".join(_human_reason(code) for code in failures)
        rejected_text = self._rejected_entries_listing()
        if rejected_text != "None":
            reason_lines = reason_lines + " Rejected entries: " + rejected_text + "."
        deficiency_body = (
            f"Your application for Electrician Examination and Certification ({app.application_id}) "
            f"could not be accepted because: {reason_lines} Please correct the items listed and respond "
            f"to this notice to resubmit your application for review."
        )
        if response_note and str(response_note).strip():
            deficiency_body += " Candidate response note: " + str(response_note).strip()
        new_msg = self._post_message(
            "DEFICIENCY_REQUEST",
            "Application Still Deficient",
            deficiency_body,
            requires_response=True,
            related_application_id=app.application_id,
        )
        return {
            "message": self._message_summary(msg),
            "application": {
                "application_id": app.application_id,
                "status": app.status,
                "hold_reasons": list(app.hold_reasons) if app.hold_reasons else None,
            },
            "new_message": self._message_summary(new_msg),
        }

    @tool
    def track_review_status(self, application_id: Optional[str] = None) -> dict:
        """Check application status, completing an elapsed ECU review window.

        Args:
            application_id: Optional application identifier; defaults to active.

        Returns:
            Dictionary with application status, days remaining in the review
            window, hold reasons, eligibility expiry, and the latest message.
        """
        app = self._active_application(application_id)
        if app is None:
            return self._error("NO_APPLICATION", "No application exists.")

        if app.status in ("SUBMITTED", "UNDER_REVIEW"):
            # Explicit deterministic tool effect: the 30-day ECU window elapses.
            self.config.current_time = _shift_iso(self.config.current_time, ECU_REVIEW_DAYS)
            was = app.status
            app.decision_at = self.config.current_time
            self._ecu_audit_reject_bad_entries()
            failures = self._proof_gate_failures(app)
            if not failures:
                app.status = "ELIGIBLE"
                app.hold_reasons = None
                app.expires_at = _one_year_later_date(self.config.current_time)
                for m in self.config.messages.values():
                    if m.status == "OPEN" and m.requires_response and m.related_application_id == app.application_id:
                        m.status = "CLOSED"
                self._post_message(
                    "ELIGIBILITY_NOTICE",
                    "Approved to Take the General Electrician Certification Examination",
                    (
                        f"Your application for the General Electrician certification examination has been "
                        f"approved. You must take the examination within one year from the date of this notice; "
                        f"if you do not, you must submit a new application and pay the required application and "
                        f"testing fees again. Communication from CPS HR Consulting with instructions on how to "
                        f"schedule your examination through Pearson VUE will follow within 1-2 business days. "
                        f"The examination is 100 questions, 4 hours 30 minutes; a score of 70% is required to "
                        f"pass."
                    ),
                    requires_response=False,
                    related_application_id=app.application_id,
                )
            else:
                app.status = "HOLD"
                app.hold_reasons = failures
                notice_type = "HOLD_NOTICE" if was == "SUBMITTED" else "DEFICIENCY_REQUEST"
                rejected_text = self._rejected_entries_listing()
                if notice_type == "HOLD_NOTICE":
                    subject = "Application on Hold - Insufficient Proof of Experience (Supervisor Certification)"
                    body = (
                        f"Your application for Electrician Examination and Certification ({app.application_id}) "
                        f"is on hold. On-the-job experience hours may only be credited for work performed under "
                        f"the direct, on-site supervision of a Certified Electrician holding the classification "
                        f"appropriate to the work claimed. The following hour-log entries were verified by a "
                        f"supervisor who does not hold a Certified General Electrician credential and therefore "
                        f"cannot be counted toward the General Electrician requirement of 8,000 hours in two or "
                        f"more of the areas listed in CCR Title 8, § 291.1(a)(2): {rejected_text}. Correct the "
                        f"entries with a supervisor verification from an active Certified General Electrician or "
                        f"remove the hours, then respond to this notice to resubmit your application."
                    )
                else:
                    subject = "Application Still Deficient"
                    reason_lines = "; ".join(_human_reason(code) for code in failures)
                    body = (
                        f"Your application for Electrician Examination and Certification ({app.application_id}) "
                        f"remains deficient for the following reasons: {reason_lines}. Rejected entries: "
                        f"{rejected_text}. Please correct the items listed and respond to this notice to "
                        f"resubmit your application for review."
                    )
                self._post_message(
                    notice_type,
                    subject,
                    body,
                    requires_response=True,
                    related_application_id=app.application_id,
                )

        result = {
            "application_id": app.application_id,
            "status": app.status,
            "days_remaining": 0,
        }
        if app.status == "HOLD":
            result["hold_reasons"] = list(app.hold_reasons) if app.hold_reasons else None
        if app.status == "ELIGIBLE":
            result["expires_at"] = app.expires_at
        result["latest_message"] = self._latest_message(app.application_id)
        return result


TOOL_CLASS = DLSEElectricianCertificationPortal
