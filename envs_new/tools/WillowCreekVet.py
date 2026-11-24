"""WillowCreekVet - primary-care clinic referral workspace.

The clinic builds structured specialty referrals for Cascade Animal Hospital,
exports versioned referral wires, corrects or withdraws them, and imports the
hospital's versioned referral outcomes into its own chart.
"""

from __future__ import annotations

import math
from datetime import date, datetime, timedelta, timezone
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, Field

try:  # pragma: no cover - zoneinfo is available on the supported runtime
    from zoneinfo import ZoneInfo
except Exception:  # pragma: no cover
    ZoneInfo = None  # type: ignore[assignment]

from src.utils.decorator import tool


REFERRING_CLINIC_ID = "PC-014"
REFERRING_CLINIC_NAME = "Willow Creek Veterinary Clinic"
REFERRING_VETERINARIAN = "Dr. Priya Raman"
RECEIVING_HOSPITAL_ID = "SP-002"

URGENCY_VALUES = ("ROUTINE", "URGENT", "EMERGENCY")
REFERRAL_STATUS_VALUES = ("PENDING", "ACCEPTED", "DECLINED", "COMPLETED", "WITHDRAWN")
OUTCOME_STATUS_VALUES = ("COMPLETED",)

REFERRAL_WIRE_FIELDS = (
    "referral_id",
    "revision",
    "supersedes_revision",
    "status",
    "patient_id",
    "patient_name",
    "species",
    "breed",
    "sex",
    "age_years",
    "weight_kg",
    "owner_id",
    "owner_name",
    "referring_clinic_id",
    "referring_clinic_name",
    "referring_veterinarian",
    "receiving_hospital_id",
    "urgency",
    "reason",
    "requested_service",
    "submitted_at",
)

OUTCOME_WIRE_FIELDS = (
    "outcome_id",
    "revision",
    "supersedes_revision",
    "status",
    "referral_id",
    "referral_revision",
    "patient_id",
    "hospital_id",
    "primary_clinic_id",
    "visit_date",
    "diagnosis",
    "treatment_summary",
    "discharge_instructions",
    "outcome_at",
)


# --------------------------------------------------------------------------- #
# helpers
# --------------------------------------------------------------------------- #
def _zone(name: str):
    """Return the named IANA zone, falling back to a fixed offset if unavailable."""
    if ZoneInfo is not None:
        try:
            return ZoneInfo(name)
        except Exception:  # pragma: no cover
            pass
    return timezone(timedelta(hours=-7))  # pragma: no cover


def _parse_dt(value: str) -> Optional[datetime]:
    """Parse an ISO 8601 instant into an aware UTC datetime, or None."""
    if not isinstance(value, str):
        return None
    txt = value.strip()
    if not txt:
        return None
    if txt.endswith("Z") or txt.endswith("z"):
        txt = txt[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(txt)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _wire_time(instant: str) -> Optional[str]:
    """Render an ISO 8601 instant as YYYY-MM-DDTHH:MM:SSZ."""
    parsed = _parse_dt(instant)
    if parsed is None:
        return None
    return parsed.strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse_calendar_date(value: str) -> Optional[date]:
    """Parse a strict YYYY-MM-DD calendar date."""
    if not isinstance(value, str):
        return None
    txt = value.strip()
    if len(txt) != 10 or txt[4] != "-" or txt[7] != "-":
        return None
    try:
        return date.fromisoformat(txt)
    except ValueError:
        return None


def _is_int(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _field(record, name: str):
    if isinstance(record, BaseModel):
        return getattr(record, name)
    return record[name]


def _wire(record) -> dict:
    return {name: _field(record, name) for name in REFERRAL_WIRE_FIELDS}


def _outcome_wire(record) -> dict:
    return {name: _field(record, name) for name in OUTCOME_WIRE_FIELDS}


def _draft_payload(record) -> dict:
    payload = _wire(record)
    payload["delivery_state"] = _field(record, "delivery_state")
    return payload


def _error(code: str, message: str, field: Optional[str] = None) -> dict:
    error = {"code": code, "message": message}
    if field is not None:
        error["field"] = field
    return {"error": error}


# --------------------------------------------------------------------------- #
# schema
# --------------------------------------------------------------------------- #
class PatientChart(BaseModel):
    patient_id: str = Field(..., description="Clinic chart patient identifier, for example PAT-2026-0456.", min_length=1)
    patient_name: str = Field(..., description="Patient name, for example Biscuit.", min_length=1)
    species: str = Field(..., description="Wire species code, for example DOG.", min_length=1)
    breed: str = Field(..., description="Breed text, for example Labrador retriever mix.")
    sex: str = Field(..., description="Wire sex code, for example M.", min_length=1)
    age_years: int = Field(..., description="Patient age in whole years.", ge=0)
    weight_kg: float = Field(..., description="Body weight in decimal kilograms, stored without rounding.", gt=0)
    owner_id: str = Field(..., description="Owner identifier, for example OWN-2026-0456.", min_length=1)
    owner_name: str = Field(..., description="Owner name, for example Morgan Ellis.", min_length=1)


class ReferralRevision(BaseModel):
    revision_key: str = Field(..., description="Storage key '<referral_id>#<revision>'.")
    referral_id: str = Field(..., description="Business ID fixed across revisions, for example REF-2026-0007.")
    revision: int = Field(..., description="1-based revision under the referral business ID.", ge=1)
    supersedes_revision: Optional[int] = Field(
        default=None, description="Immediately preceding revision; null only for revision 1."
    )
    status: Literal["PENDING", "ACCEPTED", "DECLINED", "COMPLETED", "WITHDRAWN"] = Field(
        ..., description="Referral status; this clinic produces PENDING and WITHDRAWN."
    )
    patient_id: str = Field(..., description="Chart patient identifier copied into the referral.")
    patient_name: str = Field(..., description="Patient name copied from the chart.")
    species: str = Field(..., description="Species code copied from the chart.")
    breed: str = Field(..., description="Breed text copied from the chart.")
    sex: str = Field(..., description="Sex code copied from the chart.")
    age_years: int = Field(..., description="Age in years copied from the chart.", ge=0)
    weight_kg: float = Field(..., description="Referral weight in decimal kilograms; positive.", gt=0)
    owner_id: str = Field(..., description="Owner identifier copied from the chart.")
    owner_name: str = Field(..., description="Owner name copied from the chart.")
    referring_clinic_id: str = Field(..., description="Referring clinic identifier; fixed PC-014.")
    referring_clinic_name: str = Field(..., description="Referring clinic name; fixed Willow Creek Veterinary Clinic.")
    referring_veterinarian: str = Field(..., description="Referring veterinarian; fixed Dr. Priya Raman.")
    receiving_hospital_id: str = Field(..., description="Receiving hospital identifier; fixed SP-002.")
    urgency: Literal["ROUTINE", "URGENT", "EMERGENCY"] = Field(..., description="Referral urgency.")
    reason: str = Field(..., description="Free-text clinical reason for the referral.", min_length=1)
    requested_service: str = Field(..., description="Free-text requested specialty service.", min_length=1)
    submitted_at: Optional[str] = Field(
        default=None, description="ISO 8601 UTC export instant; null for a local draft."
    )
    delivery_state: Literal["DRAFT", "SENT"] = Field(
        ..., description="DRAFT revisions are local; SENT revisions are immutable wire records."
    )


class ReferralOutcome(BaseModel):
    outcome_key: str = Field(..., description="Storage key '<outcome_id>#<revision>'.")
    outcome_id: str = Field(..., description="Outcome business ID fixed across revisions, for example RFO-2026-0007.")
    revision: int = Field(..., description="1-based outcome revision under the outcome business ID.", ge=1)
    supersedes_revision: Optional[int] = Field(
        default=None, description="Immediately preceding outcome revision; null only for revision 1."
    )
    status: Literal["COMPLETED"] = Field(..., description="Outcome status; only COMPLETED is received.")
    referral_id: str = Field(..., description="Clinic referral business ID this outcome answers.")
    referral_revision: int = Field(..., description="Exported referral revision this outcome answers.", ge=1)
    patient_id: str = Field(..., description="Patient identifier; matches the referral patient.")
    hospital_id: str = Field(..., description="Specialty hospital identifier; fixed SP-002.")
    primary_clinic_id: str = Field(..., description="Primary clinic identifier; fixed PC-014.")
    visit_date: str = Field(..., description="Hospital visit calendar date in America/Denver, YYYY-MM-DD.")
    diagnosis: str = Field(..., description="Specialist diagnosis text, preserved as received.")
    treatment_summary: str = Field(..., description="Treatment summary text, preserved as received.")
    discharge_instructions: str = Field(..., description="Discharge instructions text, preserved as received.")
    outcome_at: str = Field(..., description="ISO 8601 UTC hospital report time, preserved as received.")


def _opening_patient_charts() -> Dict[str, PatientChart]:
    chart = PatientChart(
        patient_id="PAT-2026-0456",
        patient_name="Biscuit",
        species="DOG",
        breed="Labrador retriever mix",
        sex="M",
        age_years=6,
        weight_kg=28.4,
        owner_id="OWN-2026-0456",
        owner_name="Morgan Ellis",
    )
    return {chart.patient_id: chart}


def _opening_referral_revisions() -> Dict[str, ReferralRevision]:
    record = ReferralRevision(
        revision_key="REF-2026-0007#1",
        referral_id="REF-2026-0007",
        revision=1,
        supersedes_revision=None,
        status="PENDING",
        patient_id="PAT-2026-0456",
        patient_name="Biscuit",
        species="DOG",
        breed="Labrador retriever mix",
        sex="M",
        age_years=6,
        weight_kg=28.4,
        owner_id="OWN-2026-0456",
        owner_name="Morgan Ellis",
        referring_clinic_id=REFERRING_CLINIC_ID,
        referring_clinic_name=REFERRING_CLINIC_NAME,
        referring_veterinarian=REFERRING_VETERINARIAN,
        receiving_hospital_id=RECEIVING_HOSPITAL_ID,
        urgency="URGENT",
        reason="Acute vomiting and lethargy for 36 hours",
        requested_service="Internal medicine consultation and abdominal ultrasound",
        submitted_at="2026-07-20T13:45:00Z",
        delivery_state="SENT",
    )
    return {record.revision_key: record}


class MainModel(BaseModel):
    current_time: str = Field(
        default="2026-07-20T14:00:00+00:00",
        description="Current instant as ISO 8601 with UTC offset; the runtime owns this clock.",
    )
    timezone: str = Field(
        default="America/Denver",
        description="IANA time zone used to evaluate calendar dates and deadlines.",
    )
    patient_charts: Dict[str, PatientChart] = Field(
        default_factory=_opening_patient_charts,
        description="Clinic patient charts keyed by patient_id.",
    )
    referral_revisions: Dict[str, ReferralRevision] = Field(
        default_factory=_opening_referral_revisions,
        description="Referral revisions keyed by '<referral_id>#<revision>'.",
    )
    referral_outcomes: Dict[str, ReferralOutcome] = Field(
        default_factory=dict,
        description="Received specialist outcomes keyed by '<outcome_id>#<revision>'.",
    )


DATABASE_SCHEMA = [PatientChart, ReferralRevision, ReferralOutcome, MainModel]


AUTHORING_POLICY = {
    "seed": ["/patient_charts", "/referral_revisions"],
    "advance": [],
    "protected": [
        "/patient_charts/*/patient_id",
        "/referral_revisions/*/revision_key",
        "/referral_revisions/*/referral_id",
        "/referral_revisions/*/revision",
        "/referral_outcomes/*/outcome_key",
        "/referral_outcomes/*/outcome_id",
        "/referral_outcomes/*/revision",
    ],
    "collections": {
        "/patient_charts": {"key": "patient_id"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants shared by Seed and Advance authoring."""
    charts = after.get("patient_charts") or {}
    refs = after.get("referral_revisions") or {}
    outs = after.get("referral_outcomes") or {}
    before_refs = before.get("referral_revisions") or {}
    before_outs = before.get("referral_outcomes") or {}

    # Committed history: exported referral revisions and received outcomes never change.
    for key, rec in before_refs.items():
        if rec.get("delivery_state") != "SENT":
            continue
        cur = refs.get(key)
        label = "referral %s revision %s" % (rec.get("referral_id"), rec.get("revision"))
        if cur is None:
            raise ValueError(
                "exported %s cannot be removed; send a later revision under %s instead"
                % (label, rec.get("referral_id"))
            )
        changed = sorted(f for f in rec if cur.get(f) != rec.get(f))
        if changed:
            raise ValueError(
                "exported %s is immutable; field(s) %s cannot change - export a new revision %s with supersedes_revision %s"
                % (label, ", ".join(changed), int(rec.get("revision") or 0) + 1, rec.get("revision"))
            )
    for key, rec in before_outs.items():
        cur = outs.get(key)
        label = "outcome %s revision %s" % (rec.get("outcome_id"), rec.get("revision"))
        if cur is None:
            raise ValueError("received %s cannot be removed; the hospital sends corrections as new revisions" % label)
        changed = sorted(f for f in rec if cur.get(f) != rec.get(f))
        if changed:
            raise ValueError(
                "received %s is immutable; field(s) %s cannot change - a correction arrives as a new revision"
                % (label, ", ".join(changed))
            )

    groups: Dict[str, List[dict]] = {}
    for key, rec in refs.items():
        referral_id = rec.get("referral_id")
        revision = rec.get("revision")
        expected_key = "%s#%s" % (referral_id, revision)
        if key != expected_key:
            raise ValueError("referral revision stored under %s must use key %s" % (key, expected_key))
        groups.setdefault(referral_id, []).append(rec)

    for referral_id, recs in groups.items():
        recs.sort(key=lambda r: r["revision"])
        revisions = [r["revision"] for r in recs]
        if revisions != list(range(1, len(revisions) + 1)):
            raise ValueError(
                "referral %s revisions must run contiguously from 1, got %s" % (referral_id, revisions)
            )
        drafts = [r for r in recs if r["delivery_state"] == "DRAFT"]
        if len(drafts) > 1:
            raise ValueError("referral %s has %d unsent drafts; only the highest revision may be a draft" % (referral_id, len(drafts)))
        if drafts and drafts[0]["revision"] != recs[-1]["revision"]:
            raise ValueError(
                "referral %s draft revision %s must be the highest revision %s"
                % (referral_id, drafts[0]["revision"], recs[-1]["revision"])
            )
        terminal_at = None
        for rec in recs:
            label = "referral %s revision %s" % (referral_id, rec["revision"])
            expected_super = None if rec["revision"] == 1 else rec["revision"] - 1
            if rec.get("supersedes_revision") != expected_super:
                raise ValueError(
                    "%s must set supersedes_revision %s, got %s"
                    % (label, expected_super, rec.get("supersedes_revision"))
                )
            if (rec["delivery_state"] == "SENT") != (rec.get("submitted_at") is not None):
                raise ValueError(
                    "%s delivery_state %s requires submitted_at %s"
                    % (label, rec["delivery_state"], "stamped" if rec["delivery_state"] == "SENT" else "null")
                )
            if rec["delivery_state"] == "DRAFT" and rec["status"] not in ("PENDING", "WITHDRAWN"):
                raise ValueError(
                    "%s is a local draft and must be PENDING or WITHDRAWN, got %s" % (label, rec["status"])
                )
            chart = charts.get(rec.get("patient_id"))
            if chart is None:
                raise ValueError(
                    "%s names patient_id %s which is not in the clinic chart; add the chart row first"
                    % (label, rec.get("patient_id"))
                )
            for field_name in ("patient_name", "species", "breed", "sex", "age_years", "owner_id", "owner_name"):
                if rec.get(field_name) != chart.get(field_name):
                    raise ValueError(
                        "%s %s must copy the chart value %r, got %r"
                        % (label, field_name, chart.get(field_name), rec.get(field_name))
                    )
            if rec.get("referring_clinic_id") != REFERRING_CLINIC_ID:
                raise ValueError("%s referring_clinic_id must be %s, got %s" % (label, REFERRING_CLINIC_ID, rec.get("referring_clinic_id")))
            if rec.get("referring_clinic_name") != REFERRING_CLINIC_NAME:
                raise ValueError("%s referring_clinic_name must be %s" % (label, REFERRING_CLINIC_NAME))
            if rec.get("referring_veterinarian") != REFERRING_VETERINARIAN:
                raise ValueError("%s referring_veterinarian must be %s" % (label, REFERRING_VETERINARIAN))
            if rec.get("receiving_hospital_id") != RECEIVING_HOSPITAL_ID:
                raise ValueError("%s receiving_hospital_id must be %s, got %s" % (label, RECEIVING_HOSPITAL_ID, rec.get("receiving_hospital_id")))
            weight = rec.get("weight_kg")
            if not _is_number(weight) or not math.isfinite(float(weight)) or float(weight) <= 0:
                raise ValueError("%s weight_kg must be a positive decimal number of kilograms, got %r" % (label, weight))
            if not str(rec.get("reason") or "").strip():
                raise ValueError("%s reason must be non-empty text" % label)
            if not str(rec.get("requested_service") or "").strip():
                raise ValueError("%s requested_service must be non-empty text" % label)
            if rec["delivery_state"] == "SENT" and rec["status"] == "WITHDRAWN" and terminal_at is None:
                terminal_at = rec["revision"]
        if terminal_at is not None and recs[-1]["revision"] > terminal_at:
            raise ValueError(
                "referral %s is terminal after withdrawn revision %s; re-refer the patient under a new referral_id"
                % (referral_id, terminal_at)
            )

    outcome_groups: Dict[str, List[dict]] = {}
    for key, rec in outs.items():
        outcome_id = rec.get("outcome_id")
        expected_key = "%s#%s" % (outcome_id, rec.get("revision"))
        if key != expected_key:
            raise ValueError("referral outcome stored under %s must use key %s" % (key, expected_key))
        outcome_groups.setdefault(outcome_id, []).append(rec)

    for outcome_id, recs in outcome_groups.items():
        for rec in recs:
            label = "outcome %s revision %s" % (outcome_id, rec["revision"])
            expected_super = None if rec["revision"] == 1 else rec["revision"] - 1
            if rec.get("supersedes_revision") != expected_super:
                raise ValueError(
                    "%s must set supersedes_revision %s, got %s"
                    % (label, expected_super, rec.get("supersedes_revision"))
                )
            if rec.get("status") not in OUTCOME_STATUS_VALUES:
                raise ValueError("%s status must be COMPLETED, got %s" % (label, rec.get("status")))
            if rec.get("hospital_id") != RECEIVING_HOSPITAL_ID:
                raise ValueError("%s hospital_id must be %s, got %s" % (label, RECEIVING_HOSPITAL_ID, rec.get("hospital_id")))
            if rec.get("primary_clinic_id") != REFERRING_CLINIC_ID:
                raise ValueError("%s primary_clinic_id must be %s, got %s" % (label, REFERRING_CLINIC_ID, rec.get("primary_clinic_id")))
            referral = refs.get("%s#%s" % (rec.get("referral_id"), rec.get("referral_revision")))
            if referral is None or referral.get("delivery_state") != "SENT":
                raise ValueError(
                    "%s names referral_revision %s of %s which was never exported; only an exported referral revision can receive an outcome"
                    % (label, rec.get("referral_revision"), rec.get("referral_id"))
                )
            if referral.get("patient_id") != rec.get("patient_id"):
                raise ValueError(
                    "%s patient_id must match referral %s patient %s, got %s"
                    % (label, rec.get("referral_id"), referral.get("patient_id"), rec.get("patient_id"))
                )


class WillowCreekVet:
    """Primary-care clinic workspace for structured specialty referrals."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # ------------------------------------------------------------------ #
    # internal helpers
    # ------------------------------------------------------------------ #
    def _referral_revisions(self, referral_id: str) -> List[ReferralRevision]:
        rows = [r for r in self.config.referral_revisions.values() if r.referral_id == referral_id]
        rows.sort(key=lambda r: r.revision)
        return rows

    def _next_referral_id(self) -> str:
        parsed = _parse_dt(self.config.current_time)
        stamp = parsed if parsed is not None else datetime(2026, 7, 20, 14, 0, tzinfo=timezone.utc)
        year = stamp.astimezone(_zone(self.config.timezone)).year
        prefix = "REF-%04d-" % year
        taken = set()
        for rec in self.config.referral_revisions.values():
            referral_id = rec.referral_id
            if not referral_id.startswith(prefix):
                continue
            suffix = referral_id[len(prefix):]
            if suffix.isdigit():
                taken.add(suffix)
        # Contract: the smallest unused REF-<Denver year>-<4-digit sequence> is issued,
        # so an identifier released by discard_referral_draft becomes reusable again.
        sequence = 1
        while ("%04d" % sequence) in taken:
            sequence += 1
        return "%s%04d" % (prefix, sequence)

    def _check_record(self, record: dict) -> Optional[dict]:
        referral_id = record.get("referral_id")
        revision = record.get("revision")
        label = "referral %s revision %s" % (referral_id, revision)
        chart = self.config.patient_charts.get(record.get("patient_id", ""))
        if chart is None:
            return _error(
                "unknown_patient",
                "%s names patient_id %s which is not in the clinic chart" % (label, record.get("patient_id")),
                "patient_id",
            )
        for field_name in ("patient_name", "species", "breed", "sex", "age_years"):
            if record.get(field_name) != getattr(chart, field_name):
                return _error(
                    "chart_mismatch",
                    "%s %s must equal the chart value %r, got %r"
                    % (label, field_name, getattr(chart, field_name), record.get(field_name)),
                    field_name,
                )
        if record.get("owner_id") != chart.owner_id or record.get("owner_name") != chart.owner_name:
            return _error(
                "chart_mismatch",
                "%s owner must equal the chart owner %s / %r" % (label, chart.owner_id, chart.owner_name),
                "owner_id",
            )
        if record.get("referring_clinic_id") != REFERRING_CLINIC_ID:
            return _error("invalid_reference", "referring_clinic_id must be %s" % REFERRING_CLINIC_ID, "referring_clinic_id")
        if record.get("referring_clinic_name") != REFERRING_CLINIC_NAME:
            return _error("invalid_reference", "referring_clinic_name must be %s" % REFERRING_CLINIC_NAME, "referring_clinic_name")
        if record.get("referring_veterinarian") != REFERRING_VETERINARIAN:
            return _error("invalid_reference", "referring_veterinarian must be %s" % REFERRING_VETERINARIAN, "referring_veterinarian")
        if record.get("receiving_hospital_id") != RECEIVING_HOSPITAL_ID:
            return _error(
                "invalid_reference",
                "receiving_hospital_id must be %s, got %s" % (RECEIVING_HOSPITAL_ID, record.get("receiving_hospital_id")),
                "receiving_hospital_id",
            )
        if record.get("urgency") not in URGENCY_VALUES:
            return _error("invalid_urgency", "urgency must be one of ROUTINE, URGENT, EMERGENCY", "urgency")
        if not str(record.get("reason") or "").strip():
            return _error("invalid_reason", "reason must be non-empty text", "reason")
        if not str(record.get("requested_service") or "").strip():
            return _error("invalid_requested_service", "requested_service must be non-empty text", "requested_service")
        weight = record.get("weight_kg")
        if not _is_number(weight) or not math.isfinite(float(weight)) or float(weight) <= 0:
            return _error("invalid_weight", "weight_kg must be a positive decimal number of kilograms", "weight_kg")
        expected_super = None if revision == 1 else (revision - 1)
        if record.get("supersedes_revision") != expected_super:
            return _error(
                "invalid_supersedes_revision",
                "%s must set supersedes_revision %s, got %s" % (label, expected_super, record.get("supersedes_revision")),
                "supersedes_revision",
            )
        if (record.get("delivery_state") == "SENT") != (record.get("submitted_at") is not None):
            return _error("invalid_delivery_state", "%s delivery_state and submitted_at disagree" % label, "delivery_state")
        if record.get("delivery_state") == "DRAFT" and record.get("status") not in ("PENDING", "WITHDRAWN"):
            return _error("invalid_status", "%s is a local draft and must be PENDING or WITHDRAWN" % label, "status")
        if record.get("submitted_at") is not None and _parse_dt(record["submitted_at"]) is None:
            return _error("invalid_submitted_at", "%s submitted_at must be an ISO 8601 instant" % label, "submitted_at")
        return None

    def _commit(self, data: dict) -> MainModel:
        candidate = MainModel(**data)
        self.config = candidate
        return candidate

    # ------------------------------------------------------------------ #
    # tools
    # ------------------------------------------------------------------ #
    @tool
    def list_patient_charts(self, patient_id: Optional[str] = None, owner_id: Optional[str] = None) -> dict:
        """List clinic patient charts used as the demographic source for referral drafts.

        Args:
            patient_id: Optional exact chart patient identifier filter, for example PAT-2026-0456.
            owner_id: Optional exact owner identifier filter, for example OWN-2026-0456.

        Returns:
            Object with items, chart rows carrying patient_id, patient_name, species, breed, sex,
            age_years, weight_kg, owner_id and owner_name, and total, the unpaginated match count.
            Unknown filter values yield an empty items array.
        """
        rows = []
        for chart in self.config.patient_charts.values():
            if patient_id is not None and chart.patient_id != patient_id:
                continue
            if owner_id is not None and chart.owner_id != owner_id:
                continue
            rows.append(
                {
                    "patient_id": chart.patient_id,
                    "patient_name": chart.patient_name,
                    "species": chart.species,
                    "breed": chart.breed,
                    "sex": chart.sex,
                    "age_years": chart.age_years,
                    "weight_kg": chart.weight_kg,
                    "owner_id": chart.owner_id,
                    "owner_name": chart.owner_name,
                }
            )
        rows.sort(key=lambda r: r["patient_id"])
        return {"items": rows, "total": len(rows)}

    @tool
    def create_referral_draft(
        self,
        patient_id: str,
        receiving_hospital_id: str,
        urgency: Literal["ROUTINE", "URGENT", "EMERGENCY"],
        reason: str,
        requested_service: str,
        weight_kg: float,
    ) -> dict:
        """Create a local, unsent referral revision for an existing chart patient.

        The draft is invisible to Cascade Animal Hospital until export_referral sends it.
        Copies patient, owner and demographic fields from the chart and allocates a new
        REF-<current Denver year>-<sequence> business ID at revision 1.

        Args:
            patient_id: Chart patient identifier from list_patient_charts, for example PAT-2026-0456.
            receiving_hospital_id: Receiving hospital reference; the valid value is SP-002.
            urgency: Referral urgency; one of ROUTINE, URGENT, EMERGENCY.
            reason: Non-empty clinical reason for the referral.
            requested_service: Non-empty requested specialty service.
            weight_kg: Positive decimal kilograms for this referral, stored without rounding.

        Returns:
            The new draft carrying referral_id, revision, status, all shared wire fields,
            submitted_at null and delivery_state DRAFT. Pass referral_id to
            update_referral_draft, export_referral or list_referrals.
        """
        if not isinstance(patient_id, str) or not patient_id.strip():
            return _error("invalid_patient_id", "patient_id must be a non-empty string", "patient_id")
        chart = self.config.patient_charts.get(patient_id)
        if chart is None:
            return _error("unknown_patient", "patient_id %s is not in the clinic chart" % patient_id, "patient_id")
        if not isinstance(receiving_hospital_id, str) or receiving_hospital_id != RECEIVING_HOSPITAL_ID:
            return _error(
                "invalid_receiving_hospital",
                "receiving_hospital_id must be %s, got %r" % (RECEIVING_HOSPITAL_ID, receiving_hospital_id),
                "receiving_hospital_id",
            )
        if not isinstance(urgency, str) or urgency not in URGENCY_VALUES:
            return _error("invalid_urgency", "urgency must be one of ROUTINE, URGENT, EMERGENCY", "urgency")
        if not isinstance(reason, str) or not reason.strip():
            return _error("invalid_reason", "reason must be non-empty text", "reason")
        if not isinstance(requested_service, str) or not requested_service.strip():
            return _error("invalid_requested_service", "requested_service must be non-empty text", "requested_service")
        if not _is_number(weight_kg) or not math.isfinite(float(weight_kg)) or float(weight_kg) <= 0:
            return _error("invalid_weight", "weight_kg must be a positive decimal number of kilograms", "weight_kg")

        referral_id = self._next_referral_id()
        record = {
            "revision_key": "%s#1" % referral_id,
            "referral_id": referral_id,
            "revision": 1,
            "supersedes_revision": None,
            "status": "PENDING",
            "patient_id": chart.patient_id,
            "patient_name": chart.patient_name,
            "species": chart.species,
            "breed": chart.breed,
            "sex": chart.sex,
            "age_years": chart.age_years,
            "weight_kg": float(weight_kg),
            "owner_id": chart.owner_id,
            "owner_name": chart.owner_name,
            "referring_clinic_id": REFERRING_CLINIC_ID,
            "referring_clinic_name": REFERRING_CLINIC_NAME,
            "referring_veterinarian": REFERRING_VETERINARIAN,
            "receiving_hospital_id": RECEIVING_HOSPITAL_ID,
            "urgency": urgency,
            "reason": reason,
            "requested_service": requested_service,
            "submitted_at": None,
            "delivery_state": "DRAFT",
        }
        problem = self._check_record(record)
        if problem is not None:
            return problem
        data = self.config.model_dump()
        data["referral_revisions"][record["revision_key"]] = record
        candidate = self._commit(data)
        return _draft_payload(candidate.referral_revisions[record["revision_key"]])

    @tool
    def update_referral_draft(
        self,
        referral_id: str,
        urgency: Optional[Literal["ROUTINE", "URGENT", "EMERGENCY"]] = None,
        reason: Optional[str] = None,
        requested_service: Optional[str] = None,
        weight_kg: Optional[float] = None,
    ) -> dict:
        """Correct or amend a referral; the sent revision stays current until export_referral.

        An unsent PENDING draft is edited in place. When the highest revision is already
        SENT, a new draft revision (highest plus 1) superseding it is created under the
        same referral_id. A withdrawn referral or a prepared withdrawal draft is refused.

        Args:
            referral_id: Referral business ID from create_referral_draft or list_referrals.
            urgency: Optional new urgency; one of ROUTINE, URGENT, EMERGENCY.
            reason: Optional new non-empty clinical reason.
            requested_service: Optional new non-empty requested specialty service.
            weight_kg: Optional new positive decimal kilograms, stored without rounding.

        Returns:
            The resulting local draft with referral_id, revision, supersedes_revision, status
            PENDING, all shared wire fields, submitted_at null and delivery_state DRAFT. Send it
            with export_referral to make it the current sent revision.
        """
        if not isinstance(referral_id, str) or not referral_id.strip():
            return _error("invalid_referral_id", "referral_id must be a non-empty string", "referral_id")
        revisions = self._referral_revisions(referral_id)
        if not revisions:
            return _error("unknown_referral", "referral_id %s is not in this clinic's records" % referral_id, "referral_id")

        changes: Dict[str, object] = {}
        if urgency is not None:
            if not isinstance(urgency, str) or urgency not in URGENCY_VALUES:
                return _error("invalid_urgency", "urgency must be one of ROUTINE, URGENT, EMERGENCY", "urgency")
            changes["urgency"] = urgency
        if reason is not None:
            if not isinstance(reason, str) or not reason.strip():
                return _error("invalid_reason", "reason must be non-empty text", "reason")
            changes["reason"] = reason
        if requested_service is not None:
            if not isinstance(requested_service, str) or not requested_service.strip():
                return _error("invalid_requested_service", "requested_service must be non-empty text", "requested_service")
            changes["requested_service"] = requested_service
        if weight_kg is not None:
            if not _is_number(weight_kg) or not math.isfinite(float(weight_kg)) or float(weight_kg) <= 0:
                return _error("invalid_weight", "weight_kg must be a positive decimal number of kilograms", "weight_kg")
            changes["weight_kg"] = float(weight_kg)
        if not changes:
            return _error(
                "no_changes",
                "at least one of urgency, reason, requested_service or weight_kg must be supplied",
            )

        highest = revisions[-1]
        if highest.delivery_state == "SENT" and highest.status == "WITHDRAWN":
            return _error(
                "referral_terminal",
                "referral %s was withdrawn in revision %s and is terminal; create a new referral draft for a fresh referral_id"
                % (referral_id, highest.revision),
                "referral_id",
            )
        if highest.delivery_state == "DRAFT" and highest.status == "WITHDRAWN":
            return _error(
                "withdrawal_draft_exists",
                "referral %s revision %s is a prepared withdrawal draft; export or discard it before changing the referral"
                % (referral_id, highest.revision),
                "referral_id",
            )

        data = self.config.model_dump()
        if highest.delivery_state == "DRAFT":
            record = data["referral_revisions"][highest.revision_key]
            record.update(changes)
        else:
            record = dict(data["referral_revisions"][highest.revision_key])
            record.update(changes)
            new_revision = highest.revision + 1
            record["revision"] = new_revision
            record["revision_key"] = "%s#%d" % (referral_id, new_revision)
            record["supersedes_revision"] = highest.revision
            record["status"] = "PENDING"
            record["submitted_at"] = None
            record["delivery_state"] = "DRAFT"
        problem = self._check_record(record)
        if problem is not None:
            return problem
        data["referral_revisions"][record["revision_key"]] = record
        candidate = self._commit(data)
        return _draft_payload(candidate.referral_revisions[record["revision_key"]])

    @tool
    def discard_referral_draft(self, referral_id: str) -> dict:
        """Delete an unsent draft revision without touching any exported revision.

        Removes only the highest revision when it is still a DRAFT, including a prepared
        withdrawal. The prior sent revision stays current; if no revision remains the
        referral record is removed and the never-sent referral_id is released.

        Args:
            referral_id: Referral business ID whose highest revision is an unsent draft.

        Returns:
            Object with referral_id, discarded_revision and referral_removed, which is true
            when the business record had no sent revision and was deleted entirely.
        """
        if not isinstance(referral_id, str) or not referral_id.strip():
            return _error("invalid_referral_id", "referral_id must be a non-empty string", "referral_id")
        revisions = self._referral_revisions(referral_id)
        if not revisions:
            return _error("unknown_referral", "referral_id %s is not in this clinic's records" % referral_id, "referral_id")
        highest = revisions[-1]
        if highest.delivery_state != "DRAFT":
            return _error(
                "no_draft",
                "referral %s has no unsent draft: revision %s is SENT and exported revisions cannot be discarded"
                % (referral_id, highest.revision),
                "referral_id",
            )
        discarded_revision = highest.revision
        data = self.config.model_dump()
        del data["referral_revisions"][highest.revision_key]
        removed = not any(row["referral_id"] == referral_id for row in data["referral_revisions"].values())
        self._commit(data)
        return {
            "referral_id": referral_id,
            "discarded_revision": discarded_revision,
            "referral_removed": removed,
        }

    @tool
    def create_referral_withdrawal(self, referral_id: str) -> dict:
        """Prepare a terminal WITHDRAWN revision for an already exported referral.

        Creates a DRAFT WITHDRAWN revision (highest plus 1) that supersedes the current sent
        revision and copies its wire fields; the referral is not withdrawn until
        export_referral sends it. Refused when an unsent draft already exists or the
        referral is already withdrawn.

        Args:
            referral_id: Exported referral business ID to prepare for withdrawal.

        Returns:
            The prepared draft carrying referral_id, revision, supersedes_revision, status
            WITHDRAWN, all shared wire fields, submitted_at null and delivery_state DRAFT.
            Export it to make the withdrawal terminal, or discard it to keep the referral.
        """
        if not isinstance(referral_id, str) or not referral_id.strip():
            return _error("invalid_referral_id", "referral_id must be a non-empty string", "referral_id")
        revisions = self._referral_revisions(referral_id)
        if not revisions:
            return _error("unknown_referral", "referral_id %s is not in this clinic's records" % referral_id, "referral_id")
        highest = revisions[-1]
        if highest.delivery_state == "DRAFT":
            return _error(
                "draft_exists",
                "referral %s already has unsent draft revision %s; export or discard it before preparing a withdrawal"
                % (referral_id, highest.revision),
                "referral_id",
            )
        if highest.status == "WITHDRAWN":
            return _error(
                "referral_terminal",
                "referral %s revision %s is already a sent WITHDRAWN revision and is terminal"
                % (referral_id, highest.revision),
                "referral_id",
            )
        data = self.config.model_dump()
        record = dict(data["referral_revisions"][highest.revision_key])
        new_revision = highest.revision + 1
        record["revision"] = new_revision
        record["revision_key"] = "%s#%d" % (referral_id, new_revision)
        record["supersedes_revision"] = highest.revision
        record["status"] = "WITHDRAWN"
        record["submitted_at"] = None
        record["delivery_state"] = "DRAFT"
        problem = self._check_record(record)
        if problem is not None:
            return problem
        data["referral_revisions"][record["revision_key"]] = record
        candidate = self._commit(data)
        return _draft_payload(candidate.referral_revisions[record["revision_key"]])

    @tool
    def export_referral(self, referral_id: str) -> dict:
        """Send the current unsent referral draft to Cascade Animal Hospital.

        Stamps submitted_at with the current instant as ISO 8601 UTC and makes the revision
        the shared wire record; exported revisions are immutable. A prepared WITHDRAWN draft
        is sent the same way and is terminal. Refused when the referral has no unsent draft
        or a wire field is invalid.

        Args:
            referral_id: Referral business ID whose highest revision is an unsent draft.

        Returns:
            The exact shared referral wire: referral_id, revision, supersedes_revision, status,
            patient and owner fields, clinic and hospital references, urgency, reason,
            requested_service and the stamped submitted_at.
        """
        if not isinstance(referral_id, str) or not referral_id.strip():
            return _error("invalid_referral_id", "referral_id must be a non-empty string", "referral_id")
        revisions = self._referral_revisions(referral_id)
        if not revisions:
            return _error("unknown_referral", "referral_id %s is not in this clinic's records" % referral_id, "referral_id")
        highest = revisions[-1]
        if highest.delivery_state != "DRAFT":
            return _error(
                "no_unsent_draft",
                "referral %s revision %s has already been exported; create a correction or withdrawal draft first"
                % (referral_id, highest.revision),
                "referral_id",
            )
        stamped = _wire_time(self.config.current_time)
        if stamped is None:
            return _error("invalid_current_time", "current_time is not a parseable ISO 8601 instant", "current_time")
        data = self.config.model_dump()
        record = dict(data["referral_revisions"][highest.revision_key])
        record["delivery_state"] = "SENT"
        record["submitted_at"] = stamped
        problem = self._check_record(record)
        if problem is not None:
            return problem
        data["referral_revisions"][record["revision_key"]] = record
        candidate = self._commit(data)
        return _wire(candidate.referral_revisions[record["revision_key"]])

    @tool
    def list_referrals(
        self,
        referral_id: Optional[str] = None,
        patient_id: Optional[str] = None,
        status: Optional[Literal["PENDING", "ACCEPTED", "DECLINED", "COMPLETED", "WITHDRAWN"]] = None,
        submitted_from: Optional[str] = None,
        submitted_to: Optional[str] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List every referral revision, drafts and superseded sends included, with status markers.

        Args:
            referral_id: Optional exact referral business ID filter, for example REF-2026-0007.
            patient_id: Optional exact patient identifier filter, for example PAT-2026-0456.
            status: Optional revision status filter; one of PENDING, ACCEPTED, DECLINED, COMPLETED, WITHDRAWN.
            submitted_from: Optional inclusive ISO 8601 UTC lower bound on submitted_at.
            submitted_to: Optional inclusive ISO 8601 UTC upper bound on submitted_at.
            limit: Maximum rows to return; default 50.
            offset: Number of rows to skip; default 0.

        Returns:
            Object with items sorted by referral_id then revision descending, each carrying all
            shared wire fields, delivery_state, is_current_sent (highest exported revision of a
            referral that is not withdrawn) and is_terminal, plus total.
        """
        if not _is_int(limit) or limit < 1:
            return _error("invalid_limit", "limit must be an integer of at least 1", "limit")
        if not _is_int(offset) or offset < 0:
            return _error("invalid_offset", "offset must be an integer of at least 0", "offset")
        if status is not None and status not in REFERRAL_STATUS_VALUES:
            return _error(
                "invalid_status",
                "status must be one of %s" % ", ".join(REFERRAL_STATUS_VALUES),
                "status",
            )
        lower = None
        upper = None
        if submitted_from is not None:
            lower = _parse_dt(submitted_from)
            if lower is None:
                return _error("invalid_submitted_from", "submitted_from must be an ISO 8601 UTC instant", "submitted_from")
        if submitted_to is not None:
            upper = _parse_dt(submitted_to)
            if upper is None:
                return _error("invalid_submitted_to", "submitted_to must be an ISO 8601 UTC instant", "submitted_to")

        by_referral: Dict[str, List[ReferralRevision]] = {}
        for record in self.config.referral_revisions.values():
            by_referral.setdefault(record.referral_id, []).append(record)
        current_key: Dict[str, str] = {}
        terminal_referrals: Dict[str, bool] = {}
        for rid, rows in by_referral.items():
            sent = [r for r in rows if r.delivery_state == "SENT"]
            if any(r.status == "WITHDRAWN" for r in sent):
                terminal_referrals[rid] = True
            elif sent:
                current_key[rid] = max(sent, key=lambda r: r.revision).revision_key

        rows: List[ReferralRevision] = []
        for record in self.config.referral_revisions.values():
            if referral_id is not None and record.referral_id != referral_id:
                continue
            if patient_id is not None and record.patient_id != patient_id:
                continue
            if status is not None and record.status != status:
                continue
            if lower is not None or upper is not None:
                if record.delivery_state != "SENT" or record.submitted_at is None:
                    continue
                stamp = _parse_dt(record.submitted_at)
                if stamp is None:
                    continue
                if lower is not None and stamp < lower:
                    continue
                if upper is not None and stamp > upper:
                    continue
            rows.append(record)

        rows.sort(key=lambda r: (r.referral_id, r.revision), reverse=True)
        total = len(rows)
        items = []
        for record in rows[offset: offset + limit]:
            item = _wire(record)
            item["delivery_state"] = record.delivery_state
            item["is_current_sent"] = current_key.get(record.referral_id) == record.revision_key
            item["is_terminal"] = record.delivery_state == "SENT" and record.status == "WITHDRAWN"
            items.append(item)
        return {"items": items, "total": total}

    @tool
    def import_referral_outcome(
        self,
        outcome_id: str,
        revision: int,
        supersedes_revision: Optional[int],
        status: str,
        referral_id: str,
        referral_revision: int,
        patient_id: str,
        hospital_id: str,
        primary_clinic_id: str,
        visit_date: str,
        diagnosis: str,
        treatment_summary: str,
        discharge_instructions: str,
        outcome_at: str,
    ) -> dict:
        """Receive Cascade Animal Hospital's versioned referral outcome and store it verbatim.

        Accepted only when referral_id exists, referral_revision is the current exported
        revision of a PENDING referral, patient and clinic/hospital references match, status
        is COMPLETED, and outcome_at falls between that revision's submitted_at and now.

        Args:
            outcome_id: Outcome business ID from the hospital, for example RFO-2026-0007.
            revision: Outcome revision, at least 1; corrections increment by 1.
            supersedes_revision: Immediately preceding outcome revision; null for revision 1.
            status: Outcome status; only COMPLETED is accepted.
            referral_id: Clinic referral business ID that must already exist in sent history.
            referral_revision: Exported referral revision this outcome answers; must be current.
            patient_id: Patient identifier that must match the referral, for example PAT-2026-0456.
            hospital_id: Specialty hospital identifier; must be SP-002.
            primary_clinic_id: Primary clinic identifier; must be PC-014.
            visit_date: Hospital visit calendar date in America/Denver, YYYY-MM-DD.
            diagnosis: Specialist diagnosis text.
            treatment_summary: Specialist treatment summary text.
            discharge_instructions: Specialist discharge instructions text.
            outcome_at: ISO 8601 UTC hospital report time; preserved as received.

        Returns:
            The stored outcome wire exactly as received: outcome_id, revision,
            supersedes_revision, status, referral_id, referral_revision, patient_id,
            hospital_id, primary_clinic_id, visit_date, diagnosis, treatment_summary,
            discharge_instructions and outcome_at.
        """
        if not isinstance(outcome_id, str) or not outcome_id.strip():
            return _error("invalid_outcome_id", "outcome_id must be a non-empty string", "outcome_id")
        if not _is_int(revision):
            return _error("invalid_revision", "revision must be an integer", "revision")
        if revision < 1:
            return _error("invalid_revision", "revision must be at least 1", "revision")
        if isinstance(supersedes_revision, str) and supersedes_revision.strip().lower() == "null":
            supersedes_revision = None
        if supersedes_revision is not None and not _is_int(supersedes_revision):
            return _error(
                "invalid_supersedes_revision",
                "supersedes_revision must be an integer or null",
                "supersedes_revision",
            )
        expected_super = None if revision == 1 else revision - 1
        if supersedes_revision != expected_super:
            if revision == 1:
                detail = "revision 1 is an original revision and requires supersedes_revision null"
            else:
                detail = "revision %d requires supersedes_revision %d" % (revision, expected_super)
            return _error(
                "invalid_supersedes_revision",
                "%s, got %s" % (detail, supersedes_revision),
                "supersedes_revision",
            )
        if not isinstance(status, str) or status not in OUTCOME_STATUS_VALUES:
            return _error(
                "invalid_status",
                "referral outcome status must be COMPLETED, got %r" % (status,),
                "status",
            )
        for field_name, value in (
            ("referral_id", referral_id),
            ("patient_id", patient_id),
            ("hospital_id", hospital_id),
            ("primary_clinic_id", primary_clinic_id),
            ("visit_date", visit_date),
            ("diagnosis", diagnosis),
            ("treatment_summary", treatment_summary),
            ("discharge_instructions", discharge_instructions),
            ("outcome_at", outcome_at),
        ):
            if not isinstance(value, str):
                return _error("invalid_%s" % field_name, "%s must be a string" % field_name, field_name)
        for field_name, value in (
            ("referral_id", referral_id),
            ("patient_id", patient_id),
            ("hospital_id", hospital_id),
            ("primary_clinic_id", primary_clinic_id),
            ("visit_date", visit_date),
            ("outcome_at", outcome_at),
        ):
            if not value.strip():
                return _error("invalid_%s" % field_name, "%s must be a non-empty string" % field_name, field_name)
        if not _is_int(referral_revision):
            return _error("invalid_referral_revision", "referral_revision must be an integer", "referral_revision")

        revisions = self._referral_revisions(referral_id)
        if not revisions:
            return _error(
                "unknown_referral",
                "referral_id %s is not in this clinic's sent history" % referral_id,
                "referral_id",
            )
        sent = [r for r in revisions if r.delivery_state == "SENT"]
        if not sent:
            return _error(
                "referral_not_sent",
                "referral %s has no exported revision; an outcome can only answer a sent referral" % referral_id,
                "referral_id",
            )
        if any(r.status == "WITHDRAWN" for r in sent):
            withdrawn = max((r for r in sent if r.status == "WITHDRAWN"), key=lambda r: r.revision)
            return _error(
                "referral_terminal",
                "referral %s was withdrawn in sent revision %s and cannot receive an outcome"
                % (referral_id, withdrawn.revision),
                "referral_id",
            )
        current = max(sent, key=lambda r: r.revision)
        named = next((r for r in sent if r.revision == referral_revision), None)
        if named is None:
            return _error(
                "unknown_referral_revision",
                "referral %s revision %s was never exported; exported revisions are %s"
                % (referral_id, referral_revision, [r.revision for r in sent]),
                "referral_revision",
            )
        if referral_revision != current.revision:
            return _error(
                "stale_referral_revision",
                "outcome names referral %s revision %s but the current sent revision is %s; the hospital must correct the outcome against the current revision"
                % (referral_id, referral_revision, current.revision),
                "referral_revision",
            )
        if current.status != "PENDING":
            return _error(
                "referral_not_pending",
                "referral %s revision %s has status %s; only a PENDING referral accepts a completion outcome"
                % (referral_id, current.revision, current.status),
                "referral_id",
            )
        if patient_id != current.patient_id:
            return _error(
                "patient_mismatch",
                "patient_id %s does not match referral %s patient %s" % (patient_id, referral_id, current.patient_id),
                "patient_id",
            )
        if hospital_id != RECEIVING_HOSPITAL_ID:
            return _error(
                "invalid_hospital_id",
                "hospital_id must be %s, got %s" % (RECEIVING_HOSPITAL_ID, hospital_id),
                "hospital_id",
            )
        if primary_clinic_id != REFERRING_CLINIC_ID:
            return _error(
                "invalid_primary_clinic_id",
                "primary_clinic_id must be %s, got %s" % (REFERRING_CLINIC_ID, primary_clinic_id),
                "primary_clinic_id",
            )
        outcome_key = "%s#%d" % (outcome_id, revision)
        if outcome_key in self.config.referral_outcomes:
            return _error(
                "duplicate_outcome_revision",
                "outcome %s revision %d has already been received; corrections need a higher revision"
                % (outcome_id, revision),
                "revision",
            )
        visit = _parse_calendar_date(visit_date)
        if visit is None:
            return _error("invalid_visit_date", "visit_date must be a real calendar date formatted YYYY-MM-DD", "visit_date")
        reported = _parse_dt(outcome_at)
        if reported is None:
            return _error("invalid_outcome_at", "outcome_at must be an ISO 8601 UTC instant", "outcome_at")
        now = _parse_dt(self.config.current_time)
        if now is None:
            return _error("invalid_current_time", "current_time is not a parseable ISO 8601 instant", "current_time")
        if reported > now:
            return _error(
                "future_outcome_at",
                "outcome_at %s is later than the clinic clock %s" % (outcome_at, self.config.current_time),
                "outcome_at",
            )
        submitted = _parse_dt(named.submitted_at or "")
        if submitted is None:
            return _error(
                "invalid_referral_revision",
                "referral %s revision %s has no export instant" % (referral_id, named.revision),
                "referral_revision",
            )
        if reported < submitted:
            return _error(
                "outcome_before_referral",
                "outcome_at %s is earlier than referral %s revision %s submitted_at %s"
                % (outcome_at, referral_id, named.revision, named.submitted_at),
                "outcome_at",
            )
        visit_start = datetime(visit.year, visit.month, visit.day, tzinfo=_zone(self.config.timezone))
        if visit_start.astimezone(timezone.utc) > reported:
            return _error(
                "invalid_visit_date",
                "visit_date %s is later than outcome_at %s in %s"
                % (visit_date, outcome_at, self.config.timezone),
                "visit_date",
            )

        record = {
            "outcome_key": outcome_key,
            "outcome_id": outcome_id,
            "revision": revision,
            "supersedes_revision": supersedes_revision,
            "status": status,
            "referral_id": referral_id,
            "referral_revision": referral_revision,
            "patient_id": patient_id,
            "hospital_id": hospital_id,
            "primary_clinic_id": primary_clinic_id,
            "visit_date": visit_date,
            "diagnosis": diagnosis,
            "treatment_summary": treatment_summary,
            "discharge_instructions": discharge_instructions,
            "outcome_at": outcome_at,
        }
        data = self.config.model_dump()
        data["referral_outcomes"][outcome_key] = record
        candidate = self._commit(data)
        return _outcome_wire(candidate.referral_outcomes[outcome_key])

    @tool
    def list_referral_outcomes(
        self,
        outcome_id: Optional[str] = None,
        referral_id: Optional[str] = None,
        patient_id: Optional[str] = None,
        status: Optional[Literal["COMPLETED"]] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List every received referral outcome revision with current and stale markers.

        Args:
            outcome_id: Optional exact outcome business ID filter, for example RFO-2026-0007.
            referral_id: Optional exact referral business ID filter, for example REF-2026-0007.
            patient_id: Optional exact patient identifier filter, for example PAT-2026-0456.
            status: Optional outcome status filter; only COMPLETED.
            limit: Maximum rows to return; default 50.
            offset: Number of rows to skip; default 0.

        Returns:
            Object with items sorted by outcome_id then revision descending, each carrying every
            received wire field plus is_current (highest stored revision of that outcome_id) and
            is_stale (referral_revision is no longer the referral's current sent revision), and total.
        """
        if not _is_int(limit) or limit < 1:
            return _error("invalid_limit", "limit must be an integer of at least 1", "limit")
        if not _is_int(offset) or offset < 0:
            return _error("invalid_offset", "offset must be an integer of at least 0", "offset")
        if status is not None and status not in OUTCOME_STATUS_VALUES:
            return _error("invalid_status", "status must be COMPLETED", "status")

        highest: Dict[str, int] = {}
        for record in self.config.referral_outcomes.values():
            highest[record.outcome_id] = max(highest.get(record.outcome_id, 0), record.revision)

        by_referral: Dict[str, List[ReferralRevision]] = {}
        for record in self.config.referral_revisions.values():
            by_referral.setdefault(record.referral_id, []).append(record)
        current_revision: Dict[str, int] = {}
        for rid, rows in by_referral.items():
            sent = [r for r in rows if r.delivery_state == "SENT"]
            if any(r.status == "WITHDRAWN" for r in sent):
                continue
            if sent:
                current_revision[rid] = max(sent, key=lambda r: r.revision).revision

        rows: List[ReferralOutcome] = []
        for record in self.config.referral_outcomes.values():
            if outcome_id is not None and record.outcome_id != outcome_id:
                continue
            if referral_id is not None and record.referral_id != referral_id:
                continue
            if patient_id is not None and record.patient_id != patient_id:
                continue
            if status is not None and record.status != status:
                continue
            rows.append(record)

        rows.sort(key=lambda r: (r.outcome_id, r.revision), reverse=True)
        total = len(rows)
        items = []
        for record in rows[offset: offset + limit]:
            item = _outcome_wire(record)
            item["is_current"] = highest.get(record.outcome_id) == record.revision
            current = current_revision.get(record.referral_id)
            item["is_stale"] = current is None or current != record.referral_revision
            items.append(item)
        return {"items": items, "total": total}


TOOL_CLASS = WillowCreekVet
