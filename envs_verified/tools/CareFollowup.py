"""CareFollowup - fictional follow-up and prescription record reconciliation console.

Ridgeway Community Clinic, Portland, Oregon (America/Los_Angeles). A follow-up
reconciliation clerk reads Nora Whitfield's supplied monthly visit records for the
spring 2026 follow-up episode, marks each prescription and allergy line
Continued / Amended / Withdrawn against the keyed facts the operator supplies from
CareFacts, flags stale printouts and unmatched facts, and publishes an atomic dated
reconciliation outcome that the summary coordinator cites.
All content is a fictional record transcription; no medical advice is produced.
"""

from __future__ import annotations

import re
from datetime import date, datetime, timezone
from typing import Dict, List, Literal, Optional
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field

from src.utils.decorator import tool

PACIFIC = ZoneInfo("America/Los_Angeles")

MONTH_PATTERN = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")

EPISODE_REF = "nora-whitfield-spring-2026-follow-up"
JUNE_PRINTOUT_ID = "june-2026-visit-printout"
PRIOR_ALLERGY_NOTE = "penicillin - rash after a course of oral penicillin in 2019"
REWORDED_ALLERGY_NOTE = "penicillin - rash documented after an oral penicillin course in 2019"

EntryStateWord = Literal["Active", "Amended", "Withdrawn"]
LineOutcomeWord = Literal["Continued", "Amended", "Withdrawn"]
VisitOutcomeWord = Literal["Completed", "Rescheduled", "Not attended"]
FlagTypeWord = Literal[
    "stale_printout",
    "fact_not_in_records",
    "record_not_in_facts",
    "state_conflict",
    "date_mismatch",
]
ReconStatusWord = Literal["draft", "published", "superseded"]

STATE_TO_OUTCOME = {"Active": "Continued", "Amended": "Amended", "Withdrawn": "Withdrawn"}
BLOCKING_FLAG_TYPES = ("state_conflict", "date_mismatch", "fact_not_in_records", "record_not_in_facts")


# --------------------------------------------------------------------------- dates
def _parse_iso_date(text: str) -> Optional[date]:
    """Parse a strict YYYY-MM-DD calendar date, rejecting padded or rewritten forms."""
    if not isinstance(text, str) or text != text.strip():
        return None
    try:
        parsed = date.fromisoformat(text)
    except ValueError:
        return None
    if parsed.isoformat() != text:
        return None
    return parsed


def _parse_instant(text: str) -> Optional[datetime]:
    if not isinstance(text, str):
        return None
    raw = text.strip()
    if raw.endswith("Z"):
        raw = raw[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(raw)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def _instant_local_date(text: str) -> Optional[date]:
    parsed = _parse_instant(text)
    if parsed is None:
        return None
    return parsed.astimezone(PACIFIC).date()


# --------------------------------------------------------------------------- models
class Episode(BaseModel):
    patient_name: str = Field(description='Patient display name, exactly "Nora Whitfield".')
    episode_label: str = Field(description='Episode label, exactly "spring 2026 follow-up".')
    period_start: str = Field(description="First date of the episode, 2026-03-01 (Pacific local date).")
    period_end: str = Field(description="Last date of the episode, 2026-07-15 (Pacific local date).")
    clinic_name: str = Field(description='Recording clinic, "Ridgeway Community Clinic".')
    time_zone: str = Field(description='Clinic time zone, "America/Los_Angeles".')
    supplied_months: List[str] = Field(
        description="Month labels that have a supplied monthly follow-up: 2026-04, 2026-05, 2026-06, 2026-07."
    )


class MonthlyFollowUp(BaseModel):
    month_label: str = Field(description="Month of the visit as YYYY-MM, e.g. 2026-06.")
    visit_date: str = Field(description="Pacific local visit date, e.g. 2026-06-10.")
    outcome: VisitOutcomeWord = Field(description="Transcribed visit outcome: Completed, Rescheduled or Not attended.")
    source_document: str = Field(description='Title of the source document, e.g. "June 2026 visit printout".')
    note: str = Field(description="Short transcribed note from the visit record; no advice or interpretation.")


class PrescriptionLine(BaseModel):
    line_ref: str = Field(description="Stable local line reference month/prescription/label.")
    medication_label: str = Field(description="Medication key label as supplied upstream, e.g. amlodipine.")
    printed_dose_text: str = Field(description="Dose text copied verbatim from the source document.")
    printed_state_text: Optional[str] = Field(
        default=None, description="State wording printed on the document, or null when the document shows none."
    )
    source_document: str = Field(description="Title of the source document the line was transcribed from.")


class AllergyLine(BaseModel):
    line_ref: str = Field(description="Stable local line reference month/allergy/label.")
    allergen_label: str = Field(description="Allergy key label, e.g. penicillin.")
    note_text: str = Field(description="Allergy wording copied verbatim from the source document.")
    source_document: str = Field(description="Title of the source document the wording was transcribed from.")


class CapturedPrintout(BaseModel):
    capture_id: str = Field(description="Capture identifier, e.g. june-2026-visit-printout.")
    title: str = Field(description='Document title shown to the clerk, e.g. "June 2026 visit printout".')
    month_label: str = Field(description="Month the capture belongs to, e.g. 2026-06.")
    captured_at: str = Field(description="Instant the document was captured, stored in UTC.")
    captured_lines: List[str] = Field(description="Verbatim printed lines, e.g. 'amlodipine 5 mg daily'.")


class KeySnapshotEntry(BaseModel):
    key_type: Literal["medication", "allergy"] = Field(description="medication or allergy.")
    key_label: str = Field(description="Upstream key label as read from CareFacts.")
    state: EntryStateWord = Field(description="Active, Amended or Withdrawn as supplied.")
    value_text: str = Field(description="Verbatim keyed value, e.g. '10 mg daily' or the reworded allergy note.")
    effective_date: Optional[str] = Field(
        default=None, description="Pacific local date the keyed state took effect, or null for an unchanged Active fact."
    )
    read_at: str = Field(description="Instant this snapshot was supplied.")


class SnapshotVersion(BaseModel):
    snapshot_version: int = Field(description="Sequence number of this supplied snapshot inside the reconciliation.")
    read_at: str = Field(description="Instant the snapshot was supplied.")
    replacement_reason: Optional[str] = Field(default=None, description="Why the snapshot was replaced, or null.")
    entries: List[KeySnapshotEntry] = Field(description="Keyed facts supplied in this snapshot version.")


class LineOutcome(BaseModel):
    line_ref: str = Field(description="The in-scope record line being reconciled.")
    key_label: str = Field(description="Key label the line was matched to.")
    line_type: Literal["prescription", "allergy"] = Field(description="prescription or allergy.")
    source_month: str = Field(description="Month label of the record the line came from, e.g. 2026-06.")
    outcome: LineOutcomeWord = Field(description="Continued, Amended or Withdrawn.")
    effective_date: Optional[str] = Field(
        default=None, description="Pacific local effective date taken from the snapshot entry, or null."
    )
    clerk_note: Optional[str] = Field(default=None, description="Optional short transcription note.")


class MonthConfirmation(BaseModel):
    month_label: str = Field(description="Month label the clerk attested, e.g. 2026-06.")
    visit_date: str = Field(description="Pacific local visit date of the attested record.")
    outcome: VisitOutcomeWord = Field(description="Visit outcome the clerk attested, matching the transcribed record.")
    source_document: str = Field(description="Title of the source document the clerk verified.")
    confirmed_at: str = Field(description="Instant the month was attested.")


class Flag(BaseModel):
    flag_id: str = Field(description="Local identifier of the flag within its reconciliation version.")
    flag_type: FlagTypeWord = Field(description="stale_printout, fact_not_in_records, record_not_in_facts, state_conflict or date_mismatch.")
    line_ref: Optional[str] = Field(default=None, description="Line the flag is attached to, or null.")
    month_label: Optional[str] = Field(default=None, description="Month the flag targets when no single line is involved, or null.")
    key_label: Optional[str] = Field(
        default=None, description="Keyed fact label a fact_not_in_records flag documents, or null."
    )
    detail: str = Field(description="Free text citing the conflicting values and dates.")
    raised_at: str = Field(description="Instant the flag was raised.")
    status: Literal["open", "documented"] = Field(description="open or documented.")
    resolution_note: Optional[str] = Field(default=None, description="Note recorded when the flag was documented.")
    documented_at: Optional[str] = Field(default=None, description="Instant the flag was documented, or null.")


class Reconciliation(BaseModel):
    episode_ref: str = Field(description="Internal link to the episode this version belongs to.")
    version: int = Field(description="Per-episode sequence number, 1 for the seeded April+May publication.")
    status: ReconStatusWord = Field(description="draft, published or superseded.")
    scope_months: List[str] = Field(description="Month labels this version reconciles.")
    snapshots: List[SnapshotVersion] = Field(description="Supplied snapshots, oldest first; the last one governs.")
    line_outcomes: Dict[str, LineOutcome] = Field(description="Line outcomes keyed by line_ref.")
    month_confirmations: List[MonthConfirmation] = Field(description="Attested month outcomes; empty on a draft.")
    flags: Dict[str, Flag] = Field(description="Variance flags keyed by flag_id.")
    created_at: str = Field(description="Instant the draft version was opened.")
    confirmed_at: Optional[str] = Field(default=None, description="Publication instant, or null while a draft.")
    confirmed_local_date: Optional[str] = Field(default=None, description="Pacific local date of confirmed_at.")
    confirmed_by_role: Optional[str] = Field(default=None, description="Attesting role once published, else null.")
    supersedes_version: Optional[int] = Field(default=None, description="Published version this draft replaces, or null.")
    superseded_by_version: Optional[int] = Field(default=None, description="Version that replaced this one, or null.")


# ------------------------------------------------------------------------ fixtures
def _opening_episodes() -> Dict[str, Episode]:
    return {
        EPISODE_REF: Episode(
            patient_name="Nora Whitfield",
            episode_label="spring 2026 follow-up",
            period_start="2026-03-01",
            period_end="2026-07-15",
            clinic_name="Ridgeway Community Clinic",
            time_zone="America/Los_Angeles",
            supplied_months=["2026-04", "2026-05", "2026-06", "2026-07"],
        )
    }


def _opening_followups() -> Dict[str, MonthlyFollowUp]:
    return {
        "2026-04": MonthlyFollowUp(
            month_label="2026-04",
            visit_date="2026-04-08",
            outcome="Completed",
            source_document="April 2026 visit note",
            note="Monthly follow-up.",
        ),
        "2026-05": MonthlyFollowUp(
            month_label="2026-05",
            visit_date="2026-05-06",
            outcome="Completed",
            source_document="May 2026 visit note",
            note="Monthly follow-up.",
        ),
        "2026-06": MonthlyFollowUp(
            month_label="2026-06",
            visit_date="2026-06-10",
            outcome="Completed",
            source_document="June 2026 visit printout",
            note="Monthly follow-up; printed medication list filed with the visit.",
        ),
        "2026-07": MonthlyFollowUp(
            month_label="2026-07",
            visit_date="2026-07-08",
            outcome="Completed",
            source_document="July 2026 visit note",
            note="Monthly follow-up.",
        ),
    }


def _opening_prescription_lines() -> Dict[str, PrescriptionLine]:
    rows = [
        ("2026-04", "metformin", "500 mg twice daily", "April 2026 visit note"),
        ("2026-04", "amlodipine", "5 mg daily", "April 2026 visit note"),
        ("2026-05", "metformin", "500 mg twice daily", "May 2026 visit note"),
        ("2026-05", "amlodipine", "5 mg daily", "May 2026 visit note"),
        ("2026-06", "metformin", "500 mg twice daily", "June 2026 visit printout"),
        ("2026-06", "amlodipine", "5 mg daily", "June 2026 visit printout"),
        ("2026-06", "omeprazole", "20 mg daily", "June 2026 visit printout"),
        ("2026-07", "metformin", "500 mg twice daily", "July 2026 visit note"),
        ("2026-07", "amlodipine", "10 mg daily", "July 2026 visit note"),
    ]
    lines: Dict[str, PrescriptionLine] = {}
    for month, label, dose, doc in rows:
        ref = f"{month}/prescription/{label}"
        lines[ref] = PrescriptionLine(
            line_ref=ref,
            medication_label=label,
            printed_dose_text=dose,
            printed_state_text=None,
            source_document=doc,
        )
    return lines


def _opening_allergy_lines() -> Dict[str, AllergyLine]:
    rows = [
        ("2026-04", PRIOR_ALLERGY_NOTE, "April 2026 visit note"),
        ("2026-05", PRIOR_ALLERGY_NOTE, "May 2026 visit note"),
        ("2026-06", PRIOR_ALLERGY_NOTE, "June 2026 visit printout"),
        ("2026-07", REWORDED_ALLERGY_NOTE, "July 2026 visit note"),
    ]
    lines: Dict[str, AllergyLine] = {}
    for month, note, doc in rows:
        ref = f"{month}/allergy/penicillin"
        lines[ref] = AllergyLine(
            line_ref=ref,
            allergen_label="penicillin",
            note_text=note,
            source_document=doc,
        )
    return lines


def _opening_captured_printouts() -> Dict[str, CapturedPrintout]:
    return {
        JUNE_PRINTOUT_ID: CapturedPrintout(
            capture_id=JUNE_PRINTOUT_ID,
            title="June 2026 visit printout",
            month_label="2026-06",
            captured_at="2026-06-10T17:20:00Z",
            captured_lines=["amlodipine 5 mg daily", "omeprazole 20 mg daily", "metformin 500 mg twice daily"],
        )
    }


def _opening_reconciliations() -> Dict[str, Reconciliation]:
    read_at = "2026-05-12T16:05:00Z"
    entries = [
        KeySnapshotEntry(
            key_type="medication",
            key_label="metformin",
            state="Active",
            value_text="500 mg twice daily",
            effective_date=None,
            read_at=read_at,
        ),
        KeySnapshotEntry(
            key_type="medication",
            key_label="amlodipine",
            state="Active",
            value_text="5 mg daily",
            effective_date=None,
            read_at=read_at,
        ),
        KeySnapshotEntry(
            key_type="allergy",
            key_label="penicillin",
            state="Active",
            value_text=PRIOR_ALLERGY_NOTE,
            effective_date=None,
            read_at=read_at,
        ),
    ]
    outcomes: Dict[str, LineOutcome] = {}
    for month in ("2026-04", "2026-05"):
        for label in ("metformin", "amlodipine"):
            ref = f"{month}/prescription/{label}"
            outcomes[ref] = LineOutcome(
                line_ref=ref,
                key_label=label,
                line_type="prescription",
                source_month=month,
                outcome="Continued",
                effective_date=None,
                clerk_note=None,
            )
        ref = f"{month}/allergy/penicillin"
        outcomes[ref] = LineOutcome(
            line_ref=ref,
            key_label="penicillin",
            line_type="allergy",
            source_month=month,
            outcome="Continued",
            effective_date=None,
            clerk_note=None,
        )
    confirmations = [
        MonthConfirmation(
            month_label="2026-04",
            visit_date="2026-04-08",
            outcome="Completed",
            source_document="April 2026 visit note",
            confirmed_at="2026-05-20T17:00:00Z",
        ),
        MonthConfirmation(
            month_label="2026-05",
            visit_date="2026-05-06",
            outcome="Completed",
            source_document="May 2026 visit note",
            confirmed_at="2026-05-20T17:00:00Z",
        ),
    ]
    seeded = Reconciliation(
        episode_ref=EPISODE_REF,
        version=1,
        status="published",
        scope_months=["2026-04", "2026-05"],
        snapshots=[
            SnapshotVersion(
                snapshot_version=1,
                read_at=read_at,
                replacement_reason=None,
                entries=entries,
            )
        ],
        line_outcomes=outcomes,
        month_confirmations=confirmations,
        flags={},
        created_at=read_at,
        confirmed_at="2026-05-20T17:00:00Z",
        confirmed_local_date="2026-05-20",
        confirmed_by_role="follow-up reconciliation clerk",
        supersedes_version=None,
        superseded_by_version=None,
    )
    return {"1": seeded}


# --------------------------------------------------------------------- main model
class MainModel(BaseModel):
    current_time: str = Field(
        default="2026-07-20T14:00:00+00:00",
        description="Clinic clock instant (UTC) stamped on every new record.",
    )
    episodes: Dict[str, Episode] = Field(default_factory=_opening_episodes)
    followups: Dict[str, MonthlyFollowUp] = Field(default_factory=_opening_followups)
    prescription_lines: Dict[str, PrescriptionLine] = Field(default_factory=_opening_prescription_lines)
    allergy_lines: Dict[str, AllergyLine] = Field(default_factory=_opening_allergy_lines)
    captured_printouts: Dict[str, CapturedPrintout] = Field(default_factory=_opening_captured_printouts)
    reconciliations: Dict[str, Reconciliation] = Field(default_factory=_opening_reconciliations)


DATABASE_SCHEMA = [
    Episode,
    MonthlyFollowUp,
    PrescriptionLine,
    AllergyLine,
    CapturedPrintout,
    KeySnapshotEntry,
    SnapshotVersion,
    LineOutcome,
    MonthConfirmation,
    Flag,
    Reconciliation,
    MainModel,
]


AUTHORING_POLICY = {
    "seed": [
        "/episodes",
        "/followups",
        "/prescription_lines",
        "/allergy_lines",
        "/captured_printouts",
        "/reconciliations",
    ],
    "advance": [],
    "protected": [
        "/episodes/*/patient_name",
        "/episodes/*/episode_label",
        "/episodes/*/period_start",
        "/episodes/*/period_end",
        "/followups/*/visit_date",
        "/followups/*/outcome",
        "/followups/*/source_document",
        "/prescription_lines/*/printed_dose_text",
        "/allergy_lines/*/note_text",
        "/captured_printouts/*/captured_lines",
        "/captured_printouts/*/captured_at",
    ],
    "collections": {},
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance authoring; the host owns paths and the clock."""
    episodes = after.get("episodes") or {}
    followups = after.get("followups") or {}
    prescriptions = after.get("prescription_lines") or {}
    allergies = after.get("allergy_lines") or {}
    printouts = after.get("captured_printouts") or {}
    reconciliations = after.get("reconciliations") or {}
    before_recons = (before or {}).get("reconciliations") or {}

    supplied = set()
    for ref, episode in episodes.items():
        for month in episode.get("supplied_months") or []:
            supplied.add(month)

    for month, record in followups.items():
        if record.get("month_label") != month:
            raise ValueError(
                f"followups['{month}'].month_label is '{record.get('month_label')}'; the key and month_label must both be the YYYY-MM month, e.g. '2026-06'."
            )
        if month not in supplied:
            raise ValueError(
                f"followups['{month}'].month_label is not listed in any episode supplied_months ({sorted(supplied)}); add the month to supplied_months or drop the record."
            )
        if _parse_iso_date(record.get("visit_date")) is None:
            raise ValueError(
                f"followups['{month}'].visit_date is '{record.get('visit_date')}'; accepted form is a Pacific local YYYY-MM-DD date such as '2026-06-10'."
            )

    for ref, line in prescriptions.items():
        month = ref.split("/")[0]
        expected = f"{month}/prescription/{line.get('medication_label')}"
        if ref != expected:
            raise ValueError(
                f"prescription_lines['{ref}'].line_ref is '{line.get('line_ref')}'; the key and line_ref must both be '{expected}' (month/prescription/medication_label)."
            )
        if month not in followups:
            raise ValueError(
                f"prescription_lines['{ref}'].line_ref points at month '{month}', which has no supplied follow-up record ({sorted(followups)})."
            )

    for ref, line in allergies.items():
        month = ref.split("/")[0]
        expected = f"{month}/allergy/{line.get('allergen_label')}"
        if ref != expected:
            raise ValueError(
                f"allergy_lines['{ref}'].line_ref is '{line.get('line_ref')}'; the key and line_ref must both be '{expected}' (month/allergy/allergen_label)."
            )
        if month not in followups:
            raise ValueError(
                f"allergy_lines['{ref}'].line_ref points at month '{month}', which has no supplied follow-up record ({sorted(followups)})."
            )

    for cid, printout in printouts.items():
        if printout.get("month_label") not in followups:
            raise ValueError(
                f"captured_printouts['{cid}'].month_label is '{printout.get('month_label')}'; accepted values are supplied months {sorted(followups)}."
            )

    for vid, recon in reconciliations.items():
        if str(recon.get("version")) != vid:
            raise ValueError(
                f"reconciliations['{vid}'].version is {recon.get('version')}; the key and version must both be the integer version number."
            )
        if recon.get("episode_ref") not in episodes:
            raise ValueError(
                f"reconciliations['{vid}'].episode_ref is '{recon.get('episode_ref')}'; it must be one of {sorted(episodes)}."
            )
        for month in recon.get("scope_months") or []:
            if month not in followups:
                raise ValueError(
                    f"reconciliations['{vid}'].scope_months contains '{month}', which has no supplied follow-up record ({sorted(followups)})."
                )
        for ref in recon.get("line_outcomes") or {}:
            if ref not in prescriptions and ref not in allergies:
                raise ValueError(
                    f"reconciliations['{vid}'].line_outcomes has key '{ref}', which is neither a prescription line nor an allergy line."
                )
        for fid, flag in (recon.get("flags") or {}).items():
            if flag.get("flag_id") != fid:
                raise ValueError(
                    f"reconciliations['{vid}'].flags['{fid}'].flag_id is '{flag.get('flag_id')}'; the key and flag_id must match, e.g. 'f-{vid}-1'."
                )
        if recon.get("status") == "published" and not recon.get("confirmed_at"):
            raise ValueError(
                f"reconciliations['{vid}'] is published but confirmed_at is null; set confirmed_at to the publication instant."
            )
        previous = before_recons.get(vid)
        if previous is not None and previous.get("status") in ("published", "superseded") and previous != recon:
            raise ValueError(
                f"reconciliations['{vid}'] is a committed {previous.get('status')} version and cannot be changed in place; open a new draft with start_reconciliation(supersedes_version={vid}) instead."
            )

    for vid, previous in before_recons.items():
        if previous.get("status") in ("published", "superseded") and vid not in reconciliations:
            raise ValueError(
                f"reconciliations['{vid}'] is a committed {previous.get('status')} version and must be retained for readback; it cannot be deleted."
            )


# ------------------------------------------------------------------ environment
class CareFollowup:
    """Fictional follow-up and prescription record reconciliation console."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # ------------------------------------------------------------------ helpers
    def _now(self) -> str:
        return self.config.current_time

    def _now_local_date(self) -> date:
        parsed = _instant_local_date(self.config.current_time)
        if parsed is None:
            return date(2026, 7, 20)
        return parsed

    @staticmethod
    def _error(
        code: str,
        message: str,
        field: Optional[str] = None,
        errors: Optional[List[Dict[str, str]]] = None,
    ) -> dict:
        payload = {"code": code, "message": message}
        if field is not None:
            payload["field"] = field
        if errors is not None:
            payload["errors"] = errors
        return {"success": False, "error": payload}

    @staticmethod
    def _is_text(value: object) -> bool:
        return isinstance(value, str)

    def _episode_ref(self, patient_name: str, episode_label: str) -> Optional[str]:
        wanted_name = patient_name.strip().casefold()
        wanted_label = episode_label.strip().casefold()
        for ref, episode in self.config.episodes.items():
            if (
                episode.patient_name.strip().casefold() == wanted_name
                and episode.episode_label.strip().casefold() == wanted_label
            ):
                return ref
        return None

    def _episode_error(self, patient_name: str, episode_label: str) -> dict:
        return self._error(
            "episode_not_found",
            f"No episode matches patient_name '{patient_name}' with episode_label '{episode_label}'; "
            f"accepted values are patient_name 'Nora Whitfield' with episode_label 'spring 2026 follow-up'.",
            "patient_name",
        )

    def _versions(self, cfg: MainModel, episode_ref: str) -> List[Reconciliation]:
        rows = [r for r in cfg.reconciliations.values() if r.episode_ref == episode_ref]
        return sorted(rows, key=lambda r: r.version)

    def _open_draft(self, cfg: MainModel, episode_ref: str) -> Optional[Reconciliation]:
        drafts = [r for r in cfg.reconciliations.values() if r.episode_ref == episode_ref and r.status == "draft"]
        if not drafts:
            return None
        return sorted(drafts, key=lambda r: r.version)[-1]

    def _latest_published(self, cfg: MainModel, episode_ref: str) -> Optional[Reconciliation]:
        published = [r for r in cfg.reconciliations.values() if r.episode_ref == episode_ref and r.status == "published"]
        if not published:
            return None
        return sorted(published, key=lambda r: r.version)[-1]

    def _published_covering(self, cfg: MainModel, episode_ref: str, month: str) -> Optional[Reconciliation]:
        covering = [
            r
            for r in cfg.reconciliations.values()
            if r.episode_ref == episode_ref and r.status == "published" and month in r.scope_months
        ]
        if not covering:
            return None
        return sorted(covering, key=lambda r: r.version)[-1]

    def _current_version_for_month(
        self, cfg: MainModel, episode_ref: str, month: str
    ) -> Optional[Reconciliation]:
        draft = self._open_draft(cfg, episode_ref)
        if draft is not None and month in draft.scope_months:
            return draft
        return self._published_covering(cfg, episode_ref, month)

    def _line_lookup(self, cfg: MainModel, line_ref: str):
        prescription = cfg.prescription_lines.get(line_ref)
        if prescription is not None:
            return "prescription", prescription
        allergy = cfg.allergy_lines.get(line_ref)
        if allergy is not None:
            return "allergy", allergy
        return None, None

    @staticmethod
    def _line_text(kind: str, line) -> str:
        return line.printed_dose_text if kind == "prescription" else line.note_text

    @staticmethod
    def _line_label(kind: str, line) -> str:
        return line.medication_label if kind == "prescription" else line.allergen_label

    def _line_refs_in_scope(self, cfg: MainModel, scope_months: List[str]) -> List[str]:
        scope = set(scope_months)
        refs = [ref for ref in cfg.prescription_lines if ref.split("/")[0] in scope]
        refs.extend(ref for ref in cfg.allergy_lines if ref.split("/")[0] in scope)
        return sorted(refs)

    @staticmethod
    def _entry_type_for(kind: str) -> str:
        return "medication" if kind == "prescription" else "allergy"

    @staticmethod
    def _find_entry(snapshot: SnapshotVersion, key_label: str, key_type: str) -> Optional[KeySnapshotEntry]:
        wanted = key_label.strip().casefold()
        for entry in snapshot.entries:
            if entry.key_type == key_type and entry.key_label.strip().casefold() == wanted:
                return entry
        return None

    def _documented_line_exemptions(self, rec: Reconciliation) -> set:
        exempt = set()
        for flag in rec.flags.values():
            if flag.flag_type == "record_not_in_facts" and flag.status == "documented" and flag.line_ref:
                exempt.add(flag.line_ref)
        return exempt

    def _documented_label_exemptions(self, rec: Reconciliation) -> set:
        exempt = set()
        for flag in rec.flags.values():
            if flag.flag_type == "fact_not_in_records" and flag.status == "documented":
                if isinstance(flag.key_label, str) and flag.key_label.strip():
                    exempt.add(flag.key_label.strip().casefold())
        return exempt

    def _open_blocking_flags(self, rec: Reconciliation) -> int:
        count = 0
        for flag in rec.flags.values():
            if flag.status == "open" and flag.flag_type in BLOCKING_FLAG_TYPES:
                count += 1
        return count

    def _open_line_refs(self, cfg: MainModel, rec: Reconciliation) -> List[str]:
        exempt = self._documented_line_exemptions(rec)
        return [
            ref
            for ref in self._line_refs_in_scope(cfg, rec.scope_months)
            if ref not in rec.line_outcomes and ref not in exempt
        ]

    # -------------------------------------------------------------- serializers
    @staticmethod
    def _entry_payload(entry: KeySnapshotEntry) -> dict:
        return {
            "key_type": entry.key_type,
            "key_label": entry.key_label,
            "state": entry.state,
            "value_text": entry.value_text,
            "effective_date": entry.effective_date,
            "read_at": entry.read_at,
        }

    @staticmethod
    def _outcome_payload(outcome: LineOutcome) -> dict:
        return {
            "line_ref": outcome.line_ref,
            "key_label": outcome.key_label,
            "line_type": outcome.line_type,
            "source_month": outcome.source_month,
            "outcome": outcome.outcome,
            "effective_date": outcome.effective_date,
            "clerk_note": outcome.clerk_note,
        }

    @staticmethod
    def _confirmation_payload(confirmation: MonthConfirmation) -> dict:
        return {
            "month_label": confirmation.month_label,
            "visit_date": confirmation.visit_date,
            "outcome": confirmation.outcome,
            "source_document": confirmation.source_document,
            "confirmed_at": confirmation.confirmed_at,
        }

    @staticmethod
    def _flag_payload(flag: Flag) -> dict:
        return {
            "flag_id": flag.flag_id,
            "flag_type": flag.flag_type,
            "line_ref": flag.line_ref,
            "month_label": flag.month_label,
            "key_label": flag.key_label,
            "detail": flag.detail,
            "raised_at": flag.raised_at,
            "status": flag.status,
            "resolution_note": flag.resolution_note,
            "documented_at": flag.documented_at,
        }

    def _recon_payload(self, rec: Reconciliation) -> dict:
        snapshot = None
        if rec.snapshots:
            newest = rec.snapshots[-1]
            earlier = [
                {
                    "snapshot_version": item.snapshot_version,
                    "read_at": item.read_at,
                    "replacement_reason": item.replacement_reason,
                    "entries": [self._entry_payload(e) for e in item.entries],
                }
                for item in rec.snapshots[:-1]
            ]
            snapshot = {
                "snapshot_version": newest.snapshot_version,
                "read_at": newest.read_at,
                "replacement_reason": newest.replacement_reason,
                "entries": [self._entry_payload(e) for e in newest.entries],
                "earlier_snapshots": earlier,
            }
        confirmations = sorted(rec.month_confirmations, key=lambda m: (m.visit_date, m.month_label))
        return {
            "version": rec.version,
            "status": rec.status,
            "scope_months": list(rec.scope_months),
            "supersedes_version": rec.supersedes_version,
            "superseded_by_version": rec.superseded_by_version,
            "created_at": rec.created_at,
            "confirmed_at": rec.confirmed_at,
            "confirmed_local_date": rec.confirmed_local_date,
            "confirmed_by_role": rec.confirmed_by_role,
            "snapshot": snapshot,
            "line_outcomes": [self._outcome_payload(rec.line_outcomes[ref]) for ref in sorted(rec.line_outcomes)],
            "month_confirmations": [self._confirmation_payload(m) for m in confirmations],
            "flags": [self._flag_payload(rec.flags[fid]) for fid in sorted(rec.flags)],
        }

    def _history_index(self, cfg: MainModel, episode_ref: str, exclude_version: int) -> List[dict]:
        rows = []
        for rec in self._versions(cfg, episode_ref):
            if rec.version == exclude_version:
                continue
            rows.append(
                {
                    "version": rec.version,
                    "status": rec.status,
                    "scope_months": list(rec.scope_months),
                    "confirmed_at": rec.confirmed_at,
                    "supersedes_version": rec.supersedes_version,
                    "superseded_by_version": rec.superseded_by_version,
                }
            )
        return rows

    # ------------------------------------------------------------------ plumbing
    def _validated_scope(
        self, episode: Episode, scope_months: object
    ) -> "tuple[Optional[List[str]], Optional[dict]]":
        if not isinstance(scope_months, list) or not scope_months:
            return None, self._error(
                "invalid_month",
                "scope_months must be a non-empty list of YYYY-MM month labels, e.g. ['2026-06', '2026-07'].",
                "scope_months",
            )
        low = episode.period_start[:7]
        high = episode.period_end[:7]
        selected: List[str] = []
        for month in scope_months:
            if not isinstance(month, str) or not MONTH_PATTERN.match(month):
                return None, self._error(
                    "invalid_month",
                    f"{month!r} is not a YYYY-MM month label; accepted form is e.g. '2026-06'.",
                    "scope_months",
                )
            if month < low or month > high:
                return None, self._error(
                    "month_outside_period",
                    f"Month {month} falls outside the episode period {episode.period_start} to {episode.period_end}.",
                    "scope_months",
                )
            if month not in episode.supplied_months:
                return None, self._error(
                    "month_not_supplied",
                    f"No supplied monthly follow-up record exists for {month}; supplied months are "
                    f"{', '.join(episode.supplied_months)}.",
                    "scope_months",
                )
            if month not in selected:
                selected.append(month)
        return sorted(selected), None

    def _validated_snapshot(self, key_snapshot: object) -> "tuple[Optional[List[KeySnapshotEntry]], Optional[dict]]":
        if not isinstance(key_snapshot, list) or not key_snapshot:
            return None, self._error(
                "empty_snapshot",
                "key_snapshot must be a non-empty list of keyed facts read from CareFacts.",
                "key_snapshot",
            )
        today = self._now_local_date()
        entries: List[KeySnapshotEntry] = []
        seen = set()
        for index, raw in enumerate(key_snapshot):
            field = f"key_snapshot[{index}]"
            if not isinstance(raw, dict):
                return None, self._error(
                    "invalid_snapshot_entry",
                    f"{field} must be an object with key_type, key_label, state, value_text and effective_date.",
                    field,
                )
            key_type = raw.get("key_type")
            key_label = raw.get("key_label")
            state = raw.get("state")
            value_text = raw.get("value_text")
            effective_date = raw.get("effective_date")
            if key_type not in ("medication", "allergy"):
                return None, self._error(
                    "invalid_snapshot_entry",
                    f"{field}.key_type must be 'medication' or 'allergy'; got {key_type!r}.",
                    f"{field}.key_type",
                )
            if not isinstance(key_label, str) or not key_label.strip():
                return None, self._error(
                    "invalid_snapshot_entry",
                    f"{field}.key_label must be the non-blank key label read from CareFacts, e.g. 'amlodipine'.",
                    f"{field}.key_label",
                )
            if state not in ("Active", "Amended", "Withdrawn"):
                return None, self._error(
                    "invalid_snapshot_entry",
                    f"{field}.state must be Active, Amended or Withdrawn; got {state!r}.",
                    f"{field}.state",
                )
            if not isinstance(value_text, str):
                return None, self._error(
                    "invalid_snapshot_entry",
                    f"{field}.value_text must be the verbatim keyed value as a string, e.g. '10 mg daily'.",
                    f"{field}.value_text",
                )
            if effective_date is not None:
                if not isinstance(effective_date, str) or _parse_iso_date(effective_date) is None:
                    return None, self._error(
                        "invalid_effective_date",
                        f"{field}.effective_date must be a Pacific local YYYY-MM-DD date such as '2026-06-10', or null for an unchanged Active fact.",
                        f"{field}.effective_date",
                    )
                if _parse_iso_date(effective_date) > today:
                    return None, self._error(
                        "future_effective_date",
                        f"{field}.effective_date {effective_date} is later than the current clinic date {today.isoformat()}; a future keyed state cannot be reconciled yet.",
                        f"{field}.effective_date",
                    )
            if state in ("Amended", "Withdrawn") and effective_date is None:
                return None, self._error(
                    "invalid_effective_date",
                    f"{field}.effective_date is required for a {state} keyed fact; supply the effective date read from CareFacts.",
                    f"{field}.effective_date",
                )
            marker = key_label.strip().casefold()
            if marker in seen:
                return None, self._error(
                    "duplicate_key",
                    f"{field}.key_label '{key_label}' appears more than once in key_snapshot; supply exactly one entry per key label.",
                    f"{field}.key_label",
                )
            seen.add(marker)
            entries.append(
                KeySnapshotEntry(
                    key_type=key_type,
                    key_label=key_label,
                    state=state,
                    value_text=value_text,
                    effective_date=effective_date,
                    read_at=self._now(),
                )
            )
        return entries, None

    @staticmethod
    def _find_entry_in(entries: List[KeySnapshotEntry], key_label: str, key_type: str) -> Optional[KeySnapshotEntry]:
        wanted = key_label.strip().casefold()
        for entry in entries:
            if entry.key_type == key_type and entry.key_label.strip().casefold() == wanted:
                return entry
        return None

    def _reconciled_stamp(self, rec: Optional[Reconciliation], line_ref: str) -> Optional[dict]:
        if rec is None:
            return None
        outcome = rec.line_outcomes.get(line_ref)
        if outcome is None:
            return None
        return {
            "version": rec.version,
            "status": rec.status,
            "outcome": outcome.outcome,
            "effective_date": outcome.effective_date,
        }

    def _prune_outcomes(
        self,
        cfg: MainModel,
        outcomes: Dict[str, LineOutcome],
        entries: List[KeySnapshotEntry],
        scope: List[str],
    ) -> "tuple[Dict[str, LineOutcome], List[str]]":
        kept: Dict[str, LineOutcome] = {}
        unset: List[str] = []
        for ref in sorted(outcomes):
            outcome = outcomes[ref]
            kind, line = self._line_lookup(cfg, ref)
            if line is None or ref.split("/")[0] not in scope:
                unset.append(ref)
                continue
            entry = self._find_entry_in(entries, self._line_label(kind, line), self._entry_type_for(kind))
            if entry is None:
                unset.append(ref)
                continue
            expected = STATE_TO_OUTCOME[entry.state]
            if outcome.outcome != expected:
                unset.append(ref)
                continue
            if expected in ("Amended", "Withdrawn"):
                if outcome.effective_date != entry.effective_date:
                    unset.append(ref)
                    continue
            elif outcome.effective_date is not None and outcome.effective_date != entry.effective_date:
                unset.append(ref)
                continue
            kept[ref] = LineOutcome(
                line_ref=ref,
                key_label=self._line_label(kind, line),
                line_type=kind,
                source_month=ref.split("/")[0],
                outcome=outcome.outcome,
                effective_date=outcome.effective_date,
                clerk_note=outcome.clerk_note,
            )
        return kept, unset

    # ------------------------------------------------------------------- tools
    @tool
    def list_monthly_records(
        self, patient_name: str, episode_label: str, months: Optional[List[str]] = None
    ) -> dict:
        """Read the supplied monthly follow-up records and their verbatim lines for one episode.

        Args:
            patient_name: Patient display name as held by the episode, "Nora Whitfield"; matched trimmed and case-insensitively together with episode_label.
            episode_label: Episode label, "spring 2026 follow-up".
            months: Optional month labels in YYYY-MM form (2026-04, 2026-05, 2026-06, 2026-07) restricting the records returned; omit for all supplied months.

        Returns:
            The matched episode block with per-month reconciliation status and open_draft_version, plus each requested visit record with its
            prescription and allergy lines (verbatim printed text and the reconciled_outcome from the open draft or current published version,
            or null) and its captured printouts. Read-only; unknown patient or label returns an episode_not_found refusal.
        """
        if not isinstance(patient_name, str) or not patient_name.strip():
            return self._error(
                "invalid_argument",
                "patient_name must be a non-blank patient display name, e.g. 'Nora Whitfield'.",
                "patient_name",
            )
        if not isinstance(episode_label, str) or not episode_label.strip():
            return self._error(
                "invalid_argument",
                "episode_label must be a non-blank episode label, e.g. 'spring 2026 follow-up'.",
                "episode_label",
            )
        episode_ref = self._episode_ref(patient_name, episode_label)
        if episode_ref is None:
            return self._episode_error(patient_name, episode_label)
        cfg = self.config
        episode = cfg.episodes[episode_ref]
        if months is None:
            selected = list(episode.supplied_months)
        else:
            if not isinstance(months, list):
                return self._error(
                    "invalid_argument",
                    "months must be a list of YYYY-MM month labels, or omitted to return all supplied months.",
                    "months",
                )
            selected = []
            for month in months:
                if not isinstance(month, str) or not MONTH_PATTERN.match(month):
                    return self._error(
                        "invalid_month",
                        f"{month!r} is not a YYYY-MM month label; accepted form is e.g. '2026-06'.",
                        "months",
                    )
                if month not in episode.supplied_months:
                    return self._error(
                        "month_not_supplied",
                        f"No supplied monthly follow-up record exists for {month}; supplied months are "
                        f"{', '.join(episode.supplied_months)}.",
                        "months",
                    )
                if month not in selected:
                    selected.append(month)
            if not selected:
                return self._error(
                    "invalid_month",
                    "months must name at least one supplied month, e.g. ['2026-06'].",
                    "months",
                )
        selected = sorted(selected)
        draft = self._open_draft(cfg, episode_ref)
        statuses = []
        for month in episode.supplied_months:
            published = self._published_covering(cfg, episode_ref, month)
            if draft is not None and month in draft.scope_months:
                statuses.append(
                    {"month": month, "state": "draft", "version": draft.version, "confirmed_at": None}
                )
            elif published is not None:
                statuses.append(
                    {
                        "month": month,
                        "state": "published",
                        "version": published.version,
                        "confirmed_at": published.confirmed_at,
                    }
                )
            else:
                statuses.append({"month": month, "state": "unreconciled", "version": None, "confirmed_at": None})
        records = []
        for month in selected:
            followup = cfg.followups[month]
            current = self._current_version_for_month(cfg, episode_ref, month)
            prescription_lines = []
            for ref in sorted(cfg.prescription_lines):
                line = cfg.prescription_lines[ref]
                if ref.split("/")[0] != month:
                    continue
                prescription_lines.append(
                    {
                        "line_ref": line.line_ref,
                        "medication_label": line.medication_label,
                        "printed_dose_text": line.printed_dose_text,
                        "printed_state_text": line.printed_state_text,
                        "source_document": line.source_document,
                        "reconciled_outcome": self._reconciled_stamp(current, line.line_ref),
                    }
                )
            allergy_lines = []
            for ref in sorted(cfg.allergy_lines):
                line = cfg.allergy_lines[ref]
                if ref.split("/")[0] != month:
                    continue
                allergy_lines.append(
                    {
                        "line_ref": line.line_ref,
                        "allergen_label": line.allergen_label,
                        "note_text": line.note_text,
                        "source_document": line.source_document,
                        "reconciled_outcome": self._reconciled_stamp(current, line.line_ref),
                    }
                )
            printouts = []
            for cid in sorted(cfg.captured_printouts):
                printout = cfg.captured_printouts[cid]
                if printout.month_label != month:
                    continue
                printouts.append(
                    {
                        "capture_id": printout.capture_id,
                        "title": printout.title,
                        "month_label": printout.month_label,
                        "captured_at": printout.captured_at,
                        "captured_lines": list(printout.captured_lines),
                    }
                )
            records.append(
                {
                    "month_label": followup.month_label,
                    "visit_date": followup.visit_date,
                    "outcome": followup.outcome,
                    "source_document": followup.source_document,
                    "note": followup.note,
                    "prescription_lines": prescription_lines,
                    "allergy_lines": allergy_lines,
                    "captured_printouts": printouts,
                }
            )
        return {
            "success": True,
            "episode": {
                "patient_name": episode.patient_name,
                "episode_label": episode.episode_label,
                "period_start": episode.period_start,
                "period_end": episode.period_end,
                "clinic_name": episode.clinic_name,
                "time_zone": episode.time_zone,
                "supplied_months": list(episode.supplied_months),
                "reconciliation_status": statuses,
                "open_draft_version": draft.version if draft is not None else None,
            },
            "records": records,
        }

    @tool
    def get_reconciliation(
        self, patient_name: str, episode_label: str, version: Optional[int] = None
    ) -> dict:
        """Read one reconciliation version in full for cold independent readback.

        Args:
            patient_name: Patient display name, "Nora Whitfield".
            episode_label: Episode label, "spring 2026 follow-up".
            version: Version number to read, e.g. 1 for the seeded April+May publication; omit to read the open draft if one exists, otherwise the latest version.

        Returns:
            The reconciliation with status, scope months, latest snapshot entries plus earlier snapshot versions, line outcomes (label, outcome
            word, effective date, source month), attested month outcomes, flags, publication facts, and a history index of every other version.
            Read-only; an unknown version returns a version_not_found refusal.
        """
        if not isinstance(patient_name, str) or not patient_name.strip():
            return self._error(
                "invalid_argument",
                "patient_name must be a non-blank patient display name, e.g. 'Nora Whitfield'.",
                "patient_name",
            )
        if not isinstance(episode_label, str) or not episode_label.strip():
            return self._error(
                "invalid_argument",
                "episode_label must be a non-blank episode label, e.g. 'spring 2026 follow-up'.",
                "episode_label",
            )
        episode_ref = self._episode_ref(patient_name, episode_label)
        if episode_ref is None:
            return self._episode_error(patient_name, episode_label)
        cfg = self.config
        versions = self._versions(cfg, episode_ref)
        if version is None:
            draft = self._open_draft(cfg, episode_ref)
            if draft is not None:
                chosen = draft
            elif versions:
                chosen = versions[-1]
            else:
                return self._error(
                    "version_not_found",
                    "No reconciliation version exists for this episode yet; open one with start_reconciliation.",
                    "version",
                )
        else:
            if isinstance(version, bool) or not isinstance(version, int):
                return self._error(
                    "invalid_argument",
                    "version must be an integer version number such as 1, or omitted to read the open draft or latest version.",
                    "version",
                )
            matches = [item for item in versions if item.version == version]
            if not matches:
                available = ", ".join(str(item.version) for item in versions) if versions else "none"
                return self._error(
                    "version_not_found",
                    f"Reconciliation version {version} does not exist for this episode; available versions: {available}.",
                    "version",
                )
            chosen = matches[0]
        return {
            "success": True,
            "reconciliation": self._recon_payload(chosen),
            "history": self._history_index(cfg, episode_ref, chosen.version),
        }

    @tool
    def start_reconciliation(
        self,
        patient_name: str,
        episode_label: str,
        scope_months: List[str],
        key_snapshot: List[Dict[str, Optional[str]]],
        supersedes_version: Optional[int] = None,
    ) -> dict:
        """Open the reconciliation draft for chosen supplied months and store the keyed facts read from CareFacts.

        Args:
            patient_name: Patient display name, "Nora Whitfield".
            episode_label: Episode label, "spring 2026 follow-up".
            scope_months: Month labels in YYYY-MM form this version reconciles, e.g. ["2026-06", "2026-07"]; each must lie inside 2026-03-01 to 2026-07-15 and have a supplied visit record.
            key_snapshot: Non-empty list of keyed facts transcribed from CareFacts, each an object with key_type (medication|allergy), key_label (e.g. amlodipine), state (Active|Amended|Withdrawn), value_text (verbatim, e.g. "10 mg daily") and effective_date (YYYY-MM-DD; required for Amended and Withdrawn, null for unchanged Active). One entry per key label; no effective date may be in the future.
            supersedes_version: Optional published version this draft replaces; omit for months not yet reconciled.

        Returns:
            The draft version with its stored snapshot and the open_line_refs still needing an outcome, plus unset_line_refs when copied outcomes no
            longer matched the new snapshot. Refusals: draft_already_open, published_version_exists, unknown_supersede_version, scope_mismatch,
            month_outside_period, month_not_supplied, empty_snapshot, duplicate_key, future_effective_date. Nothing is published.
        """
        if not isinstance(patient_name, str) or not patient_name.strip():
            return self._error(
                "invalid_argument",
                "patient_name must be a non-blank patient display name, e.g. 'Nora Whitfield'.",
                "patient_name",
            )
        if not isinstance(episode_label, str) or not episode_label.strip():
            return self._error(
                "invalid_argument",
                "episode_label must be a non-blank episode label, e.g. 'spring 2026 follow-up'.",
                "episode_label",
            )
        episode_ref = self._episode_ref(patient_name, episode_label)
        if episode_ref is None:
            return self._episode_error(patient_name, episode_label)
        cfg = self.config
        episode = cfg.episodes[episode_ref]
        scope, scope_error = self._validated_scope(episode, scope_months)
        if scope_error is not None:
            return scope_error
        entries, snapshot_error = self._validated_snapshot(key_snapshot)
        if snapshot_error is not None:
            return snapshot_error
        if supersedes_version is not None and (
            isinstance(supersedes_version, bool) or not isinstance(supersedes_version, int)
        ):
            return self._error(
                "invalid_argument",
                "supersedes_version must be an integer published version number, or omitted.",
                "supersedes_version",
            )
        draft = self._open_draft(cfg, episode_ref)
        if draft is not None:
            return self._error(
                "draft_already_open",
                f"Draft version {draft.version} is already open for this episode; read it with get_reconciliation "
                "instead of opening another.",
                "scope_months",
            )
        versions = self._versions(cfg, episode_ref)
        next_version = versions[-1].version + 1 if versions else 1
        predecessor: Optional[Reconciliation] = None
        if supersedes_version is not None:
            matches = [v for v in versions if v.version == supersedes_version and v.status == "published"]
            latest = self._latest_published(cfg, episode_ref)
            if not matches or latest is None or latest.version != matches[0].version:
                latest_text = f"version {latest.version}" if latest is not None else "none"
                return self._error(
                    "unknown_supersede_version",
                    f"Version {supersedes_version} is not the latest published version for this episode; the latest "
                    f"published version is {latest_text}.",
                    "supersedes_version",
                )
            predecessor = matches[0]
            if sorted(predecessor.scope_months) != scope:
                return self._error(
                    "scope_mismatch",
                    f"Version {predecessor.version} reconciles months {', '.join(predecessor.scope_months)}; a "
                    f"replacement draft must use exactly those months, not {', '.join(scope)}.",
                    "scope_months",
                )
        else:
            for month in scope:
                covering = self._published_covering(cfg, episode_ref, month)
                if covering is not None:
                    return self._error(
                        "published_version_exists",
                        f"Month {month} is already covered by published version {covering.version}; to correct it, "
                        f"open a replacement draft with supersedes_version {covering.version} and the same scope months.",
                        "scope_months",
                    )
        outcomes: Dict[str, LineOutcome] = {}
        unset: List[str] = []
        if predecessor is not None:
            outcomes, unset = self._prune_outcomes(cfg, predecessor.line_outcomes, entries, scope)
        created = self._now()
        candidate = Reconciliation(
            episode_ref=episode_ref,
            version=next_version,
            status="draft",
            scope_months=scope,
            snapshots=[
                SnapshotVersion(
                    snapshot_version=1,
                    read_at=created,
                    replacement_reason=None,
                    entries=entries,
                )
            ],
            line_outcomes=outcomes,
            month_confirmations=[],
            flags={},
            created_at=created,
            supersedes_version=predecessor.version if predecessor is not None else None,
            superseded_by_version=None,
        )
        state = cfg.model_dump()
        state["reconciliations"][str(next_version)] = candidate.model_dump()
        new_cfg = MainModel(**state)
        new_rec = new_cfg.reconciliations[str(next_version)]
        response = {
            "success": True,
            "reconciliation": self._recon_payload(new_rec),
            "open_line_refs": self._open_line_refs(new_cfg, new_rec),
        }
        if unset:
            response["unset_line_refs"] = unset
        self.config = new_cfg
        return response

    @tool
    def replace_key_snapshot(
        self,
        patient_name: str,
        episode_label: str,
        key_snapshot: List[Dict[str, Optional[str]]],
        replacement_reason: str,
    ) -> dict:
        """Re-supply the keyed facts after CareFacts corrects or reinstates a fact, keeping the earlier snapshot readable.

        Args:
            patient_name: Patient display name, "Nora Whitfield".
            episode_label: Episode label, "spring 2026 follow-up".
            key_snapshot: Complete replacement set of keyed facts, same object shape as start_reconciliation (key_type, key_label, state, value_text, effective_date); it fully replaces the previous snapshot rather than merging with it.
            replacement_reason: Why the snapshot is being replaced, e.g. that CareFacts amended a dose or reinstated a withdrawn medication; kept with the snapshot version.

        Returns:
            The draft with the new snapshot version, unset_line_refs whose previous outcome no longer matched the new facts (removed, not
            rewritten) and the remaining open_line_refs. Earlier snapshot versions stay readable through get_reconciliation.
        """
        if not isinstance(patient_name, str) or not patient_name.strip():
            return self._error(
                "invalid_argument",
                "patient_name must be a non-blank patient display name, e.g. 'Nora Whitfield'.",
                "patient_name",
            )
        if not isinstance(episode_label, str) or not episode_label.strip():
            return self._error(
                "invalid_argument",
                "episode_label must be a non-blank episode label, e.g. 'spring 2026 follow-up'.",
                "episode_label",
            )
        episode_ref = self._episode_ref(patient_name, episode_label)
        if episode_ref is None:
            return self._episode_error(patient_name, episode_label)
        cfg = self.config
        draft = self._open_draft(cfg, episode_ref)
        if draft is None:
            return self._error(
                "no_open_draft",
                "No draft is open for this episode; start a reconciliation first with start_reconciliation.",
                "patient_name",
            )
        if not isinstance(replacement_reason, str) or not replacement_reason.strip():
            return self._error(
                "missing_replacement_reason",
                "replacement_reason must say why the keyed snapshot is being replaced, e.g. that CareFacts reinstated omeprazole.",
                "replacement_reason",
            )
        entries, snapshot_error = self._validated_snapshot(key_snapshot)
        if snapshot_error is not None:
            return snapshot_error
        kept, unset = self._prune_outcomes(cfg, draft.line_outcomes, entries, draft.scope_months)
        now = self._now()
        snapshot = SnapshotVersion(
            snapshot_version=len(draft.snapshots) + 1,
            read_at=now,
            replacement_reason=replacement_reason,
            entries=entries,
        )
        state = cfg.model_dump()
        recon_state = state["reconciliations"][str(draft.version)]
        recon_state["snapshots"].append(snapshot.model_dump())
        recon_state["line_outcomes"] = {ref: kept[ref].model_dump() for ref in kept}
        new_cfg = MainModel(**state)
        new_rec = new_cfg.reconciliations[str(draft.version)]
        self.config = new_cfg
        return {
            "success": True,
            "reconciliation": self._recon_payload(new_rec),
            "unset_line_refs": unset,
            "open_line_refs": self._open_line_refs(new_cfg, new_rec),
        }

    @tool
    def set_line_outcome(
        self,
        patient_name: str,
        episode_label: str,
        line_ref: str,
        outcome: Literal["Continued", "Amended", "Withdrawn"],
        effective_date: Optional[str] = None,
        clerk_note: Optional[str] = None,
    ) -> dict:
        """Mark one in-scope record line Continued, Amended or Withdrawn on the open draft.

        Args:
            patient_name: Patient display name, "Nora Whitfield".
            episode_label: Episode label, "spring 2026 follow-up".
            line_ref: Line to reconcile exactly as returned by list_monthly_records, e.g. "2026-06/prescription/amlodipine"; its month must be in the draft scope.
            outcome: One of Continued, Amended, Withdrawn; it must match the supplied keyed fact state (Active to Continued, Amended to Amended, Withdrawn to Withdrawn).
            effective_date: Pacific local effective date YYYY-MM-DD taken from the supplied keyed fact; required for Amended and Withdrawn, optional for Continued.
            clerk_note: Optional short transcription note about the dated line, or null; no advice or dose verdict.

        Returns:
            The stored line_outcome (key label, line type, source month, outcome word, effective date) and the remaining open_line_refs.
            Refusals: no_open_draft, line_not_in_scope, fact_not_in_records, state_conflict, date_mismatch, invalid_effective_date.
        """
        if not isinstance(patient_name, str) or not patient_name.strip():
            return self._error(
                "invalid_argument",
                "patient_name must be a non-blank patient display name, e.g. 'Nora Whitfield'.",
                "patient_name",
            )
        if not isinstance(episode_label, str) or not episode_label.strip():
            return self._error(
                "invalid_argument",
                "episode_label must be a non-blank episode label, e.g. 'spring 2026 follow-up'.",
                "episode_label",
            )
        if not isinstance(line_ref, str) or not line_ref.strip():
            return self._error(
                "invalid_argument",
                "line_ref must be a line reference returned by list_monthly_records, e.g. '2026-06/prescription/amlodipine'.",
                "line_ref",
            )
        if outcome not in ("Continued", "Amended", "Withdrawn"):
            return self._error(
                "invalid_argument",
                "outcome must be Continued, Amended or Withdrawn.",
                "outcome",
            )
        if clerk_note is not None and not isinstance(clerk_note, str):
            return self._error(
                "invalid_argument",
                "clerk_note must be a string or null.",
                "clerk_note",
            )
        episode_ref = self._episode_ref(patient_name, episode_label)
        if episode_ref is None:
            return self._episode_error(patient_name, episode_label)
        cfg = self.config
        draft = self._open_draft(cfg, episode_ref)
        if draft is None:
            return self._error(
                "no_open_draft",
                "No draft is open for this episode; start a reconciliation first with start_reconciliation.",
                "patient_name",
            )
        kind, line = self._line_lookup(cfg, line_ref)
        if line is None:
            return self._error(
                "line_not_in_scope",
                f"{line_ref} is not a record line for this episode; pass a line_ref returned by list_monthly_records.",
                "line_ref",
            )
        source_month = line_ref.split("/")[0]
        if source_month not in draft.scope_months:
            return self._error(
                "line_not_in_scope",
                f"Line {line_ref} belongs to month {source_month}, which is not in the draft's scope months "
                f"({', '.join(draft.scope_months)}).",
                "line_ref",
            )
        key_label = self._line_label(kind, line)
        key_type = self._entry_type_for(kind)
        snapshot = draft.snapshots[-1]
        entry = self._find_entry_in(snapshot.entries, key_label, key_type)
        if entry is None:
            return self._error(
                "fact_not_in_records",
                f"The supplied key snapshot has no {key_type} fact labelled '{key_label}', so {line_ref} cannot be "
                "marked; re-supply the snapshot from CareFacts or raise and document a record_not_in_facts flag.",
                "line_ref",
            )
        expected = STATE_TO_OUTCOME[entry.state]
        if outcome != expected:
            date_text = f" effective {entry.effective_date}" if entry.effective_date else ""
            return self._error(
                "state_conflict",
                f"{outcome} is not allowed for {key_label}: the supplied keyed fact is {entry.state}{date_text}, "
                f"which maps to {expected}.",
                "outcome",
            )
        if expected in ("Amended", "Withdrawn"):
            if effective_date is None:
                return self._error(
                    "invalid_effective_date",
                    f"effective_date is required for {expected} {key_label}; supply the effective date from the keyed "
                    f"fact ({entry.effective_date}).",
                    "effective_date",
                )
            parsed = _parse_iso_date(effective_date) if isinstance(effective_date, str) else None
            if parsed is None:
                return self._error(
                    "invalid_effective_date",
                    f"effective_date must be a Pacific local YYYY-MM-DD date such as '{entry.effective_date}'.",
                    "effective_date",
                )
            if entry.effective_date is None or parsed.isoformat() != entry.effective_date:
                return self._error(
                    "date_mismatch",
                    f"effective_date {parsed.isoformat()} does not match the supplied keyed effective date "
                    f"{entry.effective_date} for {key_label}; withdrawal and amendment dates come only from the "
                    "keyed facts.",
                    "effective_date",
                )
            stored_date = entry.effective_date
        else:
            stored_date = None
            if effective_date is not None:
                parsed = _parse_iso_date(effective_date) if isinstance(effective_date, str) else None
                if parsed is None:
                    return self._error(
                        "invalid_effective_date",
                        "effective_date must be a Pacific local YYYY-MM-DD date, or omitted for Continued.",
                        "effective_date",
                    )
                if entry.effective_date is None or parsed.isoformat() != entry.effective_date:
                    return self._error(
                        "date_mismatch",
                        f"effective_date {parsed.isoformat()} does not match the supplied keyed effective date "
                        f"{entry.effective_date} for {key_label}.",
                        "effective_date",
                    )
                stored_date = entry.effective_date
        if expected == "Continued":
            texts = {}
            for ref in self._line_refs_in_scope(cfg, draft.scope_months):
                other_kind, other = self._line_lookup(cfg, ref)
                if other is None or self._line_label(other_kind, other) != key_label:
                    continue
                if other_kind != kind:
                    continue
                texts[ref] = self._line_text(other_kind, other)
            if len(set(texts.values())) > 1:
                detail = ", ".join(f"{ref} '{texts[ref]}'" for ref in sorted(texts))
                return self._error(
                    "state_conflict",
                    f"Continued is not allowed for {key_label}: in-scope lines carry differing transcribed text "
                    f"({detail}).",
                    "outcome",
                )
        stored = LineOutcome(
            line_ref=line_ref,
            key_label=key_label,
            line_type=kind,
            source_month=source_month,
            outcome=outcome,
            effective_date=stored_date,
            clerk_note=clerk_note,
        )
        state = cfg.model_dump()
        recon_state = state["reconciliations"][str(draft.version)]
        recon_state["line_outcomes"][line_ref] = stored.model_dump()
        new_cfg = MainModel(**state)
        new_rec = new_cfg.reconciliations[str(draft.version)]
        self.config = new_cfg
        return {
            "success": True,
            "line_outcome": self._outcome_payload(new_rec.line_outcomes[line_ref]),
            "open_line_refs": self._open_line_refs(new_cfg, new_rec),
        }

    @tool
    def flag_variance(
        self,
        patient_name: str,
        episode_label: str,
        flag_type: Literal[
            "stale_printout",
            "fact_not_in_records",
            "record_not_in_facts",
            "state_conflict",
            "date_mismatch",
        ],
        detail: str,
        line_ref: Optional[str] = None,
        month_label: Optional[str] = None,
        key_label: Optional[str] = None,
    ) -> dict:
        """Record a variance observed on the open draft instead of editing the source evidence.

        Args:
            patient_name: Patient display name, "Nora Whitfield".
            episode_label: Episode label, "spring 2026 follow-up".
            flag_type: One of stale_printout, fact_not_in_records, record_not_in_facts, state_conflict, date_mismatch; all except stale_printout block confirmation while open.
            detail: Required free text citing the conflicting values and dates, e.g. "June 2026 visit printout records amlodipine 5 mg daily; keyed value is 10 mg daily effective 2026-06-10."
            line_ref: Optional line the variance is attached to, e.g. "2026-06/prescription/amlodipine"; required when no month_label is given.
            month_label: Optional in-scope month label when the variance concerns the month rather than one line.
            key_label: Optional keyed fact label a fact_not_in_records variance documents, so confirmation can exempt that fact from the completeness check once the flag is documented.

        Returns:
            The created flag with its flag_id, status open, raised_at, and the number of open blocking flags. Refusals: no_open_draft,
            invalid_flag_type, missing_detail, missing_target, line_not_in_scope, month_not_in_scope.
        """
        if not isinstance(patient_name, str) or not patient_name.strip():
            return self._error(
                "invalid_argument",
                "patient_name must be a non-blank patient display name, e.g. 'Nora Whitfield'.",
                "patient_name",
            )
        if not isinstance(episode_label, str) or not episode_label.strip():
            return self._error(
                "invalid_argument",
                "episode_label must be a non-blank episode label, e.g. 'spring 2026 follow-up'.",
                "episode_label",
            )
        if flag_type not in (
            "stale_printout",
            "fact_not_in_records",
            "record_not_in_facts",
            "state_conflict",
            "date_mismatch",
        ):
            return self._error(
                "invalid_flag_type",
                "flag_type must be stale_printout, fact_not_in_records, record_not_in_facts, state_conflict or date_mismatch.",
                "flag_type",
            )
        if not isinstance(detail, str) or not detail.strip():
            return self._error(
                "missing_detail",
                "detail must cite the conflicting values and dates you observed.",
                "detail",
            )
        if key_label is not None and not isinstance(key_label, str):
            return self._error(
                "invalid_argument",
                "key_label must be a keyed fact label such as 'omeprazole', or omitted.",
                "key_label",
            )
        if line_ref is not None and not isinstance(line_ref, str):
            return self._error(
                "invalid_argument",
                "line_ref must be a line reference as returned by list_monthly_records, or omitted.",
                "line_ref",
            )
        if month_label is not None and not isinstance(month_label, str):
            return self._error(
                "invalid_argument",
                "month_label must be a YYYY-MM month label, or omitted.",
                "month_label",
            )
        episode_ref = self._episode_ref(patient_name, episode_label)
        if episode_ref is None:
            return self._episode_error(patient_name, episode_label)
        cfg = self.config
        draft = self._open_draft(cfg, episode_ref)
        if draft is None:
            return self._error(
                "no_open_draft",
                "No draft is open for this episode; start a reconciliation first with start_reconciliation.",
                "patient_name",
            )
        month_value: Optional[str] = None
        if line_ref is not None:
            kind, line = self._line_lookup(cfg, line_ref)
            if line is None:
                return self._error(
                    "line_not_in_scope",
                    f"{line_ref} is not a record line for this episode; pass a line_ref returned by list_monthly_records.",
                    "line_ref",
                )
            source_month = line_ref.split("/")[0]
            if source_month not in draft.scope_months:
                return self._error(
                    "line_not_in_scope",
                    f"Line {line_ref} belongs to month {source_month}, which is not in the draft's scope months "
                    f"({', '.join(draft.scope_months)}).",
                    "line_ref",
                )
        if month_label is not None:
            if month_label not in draft.scope_months:
                return self._error(
                    "month_not_in_scope",
                    f"Month {month_label} is not in the draft's scope months ({', '.join(draft.scope_months)}).",
                    "month_label",
                )
            month_value = month_label
        if line_ref is None and month_value is None:
            return self._error(
                "missing_target",
                "Supply a line_ref, a month_label, or both so the variance is attached to the record it concerns.",
                "line_ref",
            )
        number = 1
        while f"f-{draft.version}-{number}" in draft.flags:
            number += 1
        flag = Flag(
            flag_id=f"f-{draft.version}-{number}",
            flag_type=flag_type,
            line_ref=line_ref,
            month_label=month_value,
            key_label=key_label.strip() if isinstance(key_label, str) and key_label.strip() else None,
            detail=detail,
            raised_at=self._now(),
            status="open",
            resolution_note=None,
            documented_at=None,
        )
        state = cfg.model_dump()
        recon_state = state["reconciliations"][str(draft.version)]
        recon_state["flags"][flag.flag_id] = flag.model_dump()
        new_cfg = MainModel(**state)
        new_rec = new_cfg.reconciliations[str(draft.version)]
        self.config = new_cfg
        return {
            "success": True,
            "flag": self._flag_payload(new_rec.flags[flag.flag_id]),
            "open_blocking_flags": self._open_blocking_flags(new_rec),
        }

    @tool
    def document_flag(
        self, patient_name: str, episode_label: str, flag_id: str, resolution_note: str
    ) -> dict:
        """Close out a variance you have documented so it no longer blocks confirmation.

        Args:
            patient_name: Patient display name, "Nora Whitfield".
            episode_label: Episode label, "spring 2026 follow-up".
            flag_id: Flag to document, e.g. "f-2-1", as returned by flag_variance or read from get_reconciliation.
            resolution_note: What you did or checked to account for the variance; kept with the flag for later readers.

        Returns:
            The flag with status documented, its resolution_note and documented_at, and the remaining open blocking flag count.
            Refusals: no_open_draft, flag_not_found, missing_resolution_note, flag_not_open.
        """
        if not isinstance(patient_name, str) or not patient_name.strip():
            return self._error(
                "invalid_argument",
                "patient_name must be a non-blank patient display name, e.g. 'Nora Whitfield'.",
                "patient_name",
            )
        if not isinstance(episode_label, str) or not episode_label.strip():
            return self._error(
                "invalid_argument",
                "episode_label must be a non-blank episode label, e.g. 'spring 2026 follow-up'.",
                "episode_label",
            )
        if not isinstance(flag_id, str) or not flag_id.strip():
            return self._error(
                "invalid_argument",
                "flag_id must be a flag identifier returned by flag_variance, e.g. 'f-2-1'.",
                "flag_id",
            )
        if not isinstance(resolution_note, str) or not resolution_note.strip():
            return self._error(
                "missing_resolution_note",
                "resolution_note must record what you checked or did about the variance.",
                "resolution_note",
            )
        episode_ref = self._episode_ref(patient_name, episode_label)
        if episode_ref is None:
            return self._episode_error(patient_name, episode_label)
        cfg = self.config
        draft = self._open_draft(cfg, episode_ref)
        if draft is None:
            return self._error(
                "no_open_draft",
                "No draft is open for this episode; start a reconciliation first with start_reconciliation.",
                "patient_name",
            )
        flag = draft.flags.get(flag_id)
        if flag is None:
            return self._error(
                "flag_not_found",
                f"No flag {flag_id} exists in draft version {draft.version}; use a flag_id from flag_variance or "
                "get_reconciliation.",
                "flag_id",
            )
        if flag.status != "open":
            return self._error(
                "flag_not_open",
                f"Flag {flag_id} is already documented; its resolution note is '{flag.resolution_note}'.",
                "flag_id",
            )
        state = cfg.model_dump()
        flag_state = state["reconciliations"][str(draft.version)]["flags"][flag_id]
        flag_state["status"] = "documented"
        flag_state["resolution_note"] = resolution_note
        flag_state["documented_at"] = self._now()
        new_cfg = MainModel(**state)
        new_rec = new_cfg.reconciliations[str(draft.version)]
        self.config = new_cfg
        return {
            "success": True,
            "flag": self._flag_payload(new_rec.flags[flag_id]),
            "open_blocking_flags": self._open_blocking_flags(new_rec),
        }

    def _supplied_confirmations_match(self, rec: Reconciliation, month_confirmations: object) -> bool:
        if not isinstance(month_confirmations, list) or len(month_confirmations) != len(rec.month_confirmations):
            return False
        supplied = []
        for raw in month_confirmations:
            if not isinstance(raw, dict):
                return False
            month = raw.get("month_label")
            outcome = raw.get("outcome")
            source = raw.get("source_document")
            if not isinstance(month, str) or outcome not in ("Completed", "Rescheduled", "Not attended"):
                return False
            if not isinstance(source, str):
                return False
            supplied.append((month, outcome, source.strip()))
        existing = [(m.month_label, m.outcome, m.source_document) for m in rec.month_confirmations]
        return sorted(supplied) == sorted(existing)

    @tool
    def confirm_reconciliation(
        self,
        patient_name: str,
        episode_label: str,
        month_confirmations: List[Dict[str, Optional[str]]],
    ) -> dict:
        """Publish the dated reconciliation outcome atomically, freezing every line outcome and attesting each month.

        Args:
            patient_name: Patient display name, "Nora Whitfield".
            episode_label: Episode label, "spring 2026 follow-up".
            month_confirmations: One object per in-scope month covering every in-scope month exactly once: month_label (YYYY-MM), outcome (Completed|Rescheduled|Not attended, matching the transcribed record) and source_document (the document title you verified, e.g. "June 2026 visit printout").

        Returns:
            The published version with confirmed_at, confirmed_local_date, the attested month outcomes, the per-line outcome words with effective
            dates and source months, and the flags, plus the version history index. On any unmet requirement nothing is written and a
            confirmation_refused refusal lists every unmet requirement; a repeat call matching the latest publication writes nothing and returns it.
        """
        if not isinstance(patient_name, str) or not patient_name.strip():
            return self._error(
                "invalid_argument",
                "patient_name must be a non-blank patient display name, e.g. 'Nora Whitfield'.",
                "patient_name",
            )
        if not isinstance(episode_label, str) or not episode_label.strip():
            return self._error(
                "invalid_argument",
                "episode_label must be a non-blank episode label, e.g. 'spring 2026 follow-up'.",
                "episode_label",
            )
        if not isinstance(month_confirmations, list):
            return self._error(
                "invalid_argument",
                "month_confirmations must be a list of objects with month_label, outcome and source_document.",
                "month_confirmations",
            )
        episode_ref = self._episode_ref(patient_name, episode_label)
        if episode_ref is None:
            return self._episode_error(patient_name, episode_label)
        cfg = self.config
        draft = self._open_draft(cfg, episode_ref)
        if draft is None:
            latest = self._latest_published(cfg, episode_ref)
            if latest is not None and self._supplied_confirmations_match(latest, month_confirmations):
                return {
                    "success": True,
                    "reconciliation": self._recon_payload(latest),
                    "history": self._history_index(cfg, episode_ref, latest.version),
                }
            return self._error(
                "no_open_draft",
                "No draft is open for this episode, so there is nothing to publish; open one with start_reconciliation.",
                "patient_name",
            )
        errors: List[Dict[str, str]] = []
        asserted: Dict[str, Dict[str, str]] = {}
        reported_months = set()
        if not month_confirmations:
            errors.append(
                {
                    "field": "month_confirmations",
                    "code": "month_confirmation_incomplete",
                    "message": f"Attest one visit outcome for every in-scope month "
                    f"({', '.join(draft.scope_months)}); the supplied list is empty.",
                }
            )
        for index, raw in enumerate(month_confirmations):
            field = f"month_confirmations[{index}]"
            if not isinstance(raw, dict):
                errors.append(
                    {
                        "field": field,
                        "code": "month_confirmation_incomplete",
                        "message": f"{field} must be an object with month_label, outcome and source_document.",
                    }
                )
                continue
            month = raw.get("month_label")
            outcome = raw.get("outcome")
            source = raw.get("source_document")
            if not isinstance(month, str) or not MONTH_PATTERN.match(month):
                errors.append(
                    {
                        "field": f"{field}.month_label",
                        "code": "month_confirmation_incomplete",
                        "message": f"{field}.month_label must be a YYYY-MM month label such as '2026-06'.",
                    }
                )
                continue
            if month not in draft.scope_months:
                errors.append(
                    {
                        "field": f"{field}.month_label",
                        "code": "month_not_in_scope",
                        "message": f"Month {month} is not in the draft's scope months "
                        f"({', '.join(draft.scope_months)}).",
                    }
                )
                continue
            if month in asserted or month in reported_months:
                errors.append(
                    {
                        "field": f"{field}.month_label",
                        "code": "month_confirmation_incomplete",
                        "message": f"Month {month} is attested more than once; attest each in-scope month exactly once.",
                    }
                )
                reported_months.add(month)
                continue
            if outcome not in ("Completed", "Rescheduled", "Not attended"):
                errors.append(
                    {
                        "field": f"{field}.outcome",
                        "code": "outcome_mismatch",
                        "message": f"{field}.outcome must be Completed, Rescheduled or Not attended as transcribed for "
                        f"{month}.",
                    }
                )
                reported_months.add(month)
                continue
            if not isinstance(source, str) or not source.strip():
                errors.append(
                    {
                        "field": f"{field}.source_document",
                        "code": "source_document_mismatch",
                        "message": f"{field}.source_document must name the document you verified for {month}, e.g. "
                        f"'{cfg.followups[month].source_document}'.",
                    }
                )
                reported_months.add(month)
                continue
            asserted[month] = {"outcome": outcome, "source_document": source}
        for month in draft.scope_months:
            if month in asserted or month in reported_months:
                continue
            errors.append(
                {
                    "field": "month_confirmations",
                    "code": "month_confirmation_incomplete",
                    "message": f"No visit outcome attested for in-scope month {month}; attest it against "
                    f"'{cfg.followups[month].source_document}'.",
                }
            )
        for month in draft.scope_months:
            if month not in asserted:
                continue
            followup = cfg.followups[month]
            if asserted[month]["outcome"] != followup.outcome:
                errors.append(
                    {
                        "field": f"month_confirmations[{month}].outcome",
                        "code": "outcome_mismatch",
                        "message": f"Month {month} is transcribed as {followup.outcome} in '{followup.source_document}'; "
                        f"{asserted[month]['outcome']} contradicts the record.",
                    }
                )
            if asserted[month]["source_document"].strip() != followup.source_document:
                errors.append(
                    {
                        "field": f"month_confirmations[{month}].source_document",
                        "code": "source_document_mismatch",
                        "message": f"Month {month}'s transcribed source document is '{followup.source_document}', not "
                        f"'{asserted[month]['source_document']}'.",
                    }
                )
        in_scope = self._line_refs_in_scope(cfg, draft.scope_months)
        line_exempt = self._documented_line_exemptions(draft)
        for ref in in_scope:
            if ref not in draft.line_outcomes and ref not in line_exempt:
                errors.append(
                    {
                        "field": "line_outcomes",
                        "code": "incomplete_lines",
                        "message": f"No outcome recorded for {ref}; mark it Continued, Amended or Withdrawn, or document a "
                        "record_not_in_facts flag for that line.",
                    }
                )
        snapshot = draft.snapshots[-1]
        label_exempt = self._documented_label_exemptions(draft)
        for entry in snapshot.entries:
            matched = False
            for ref in in_scope:
                kind, line = self._line_lookup(cfg, ref)
                if line is None or self._entry_type_for(kind) != entry.key_type:
                    continue
                if self._line_label(kind, line).strip().casefold() == entry.key_label.strip().casefold():
                    matched = True
                    break
            if not matched and entry.key_label.strip().casefold() not in label_exempt:
                errors.append(
                    {
                        "field": "snapshot",
                        "code": "unmatched_facts",
                        "message": f"Supplied keyed {entry.key_type} fact '{entry.key_label}' has no in-scope record line; "
                        "re-supply a corrected snapshot or raise and document a fact_not_in_records flag naming it.",
                    }
                )
        for flag_id in sorted(draft.flags):
            flag = draft.flags[flag_id]
            if flag.status == "open" and flag.flag_type in BLOCKING_FLAG_TYPES:
                errors.append(
                    {
                        "field": f"flags[{flag_id}]",
                        "code": "open_blocking_flags",
                        "message": f"Flag {flag_id} ({flag.flag_type}) is still open; document it with document_flag "
                        "before publishing.",
                    }
                )
        for ref in in_scope:
            kind, line = self._line_lookup(cfg, ref)
            if line is None or kind != "prescription":
                continue
            entry = self._find_entry_in(snapshot.entries, line.medication_label, "medication")
            if entry is None or entry.state != "Amended" or line.printed_dose_text == entry.value_text:
                continue
            has_stale = any(
                flag.flag_type == "stale_printout" and flag.line_ref == ref for flag in draft.flags.values()
            )
            if not has_stale:
                errors.append(
                    {
                        "field": "flags",
                        "code": "missing_stale_flag",
                        "message": f"No stale_printout flag recorded for {ref} (printed '{line.printed_dose_text}' vs keyed "
                        f"'{entry.value_text}' effective {entry.effective_date}); the printed dose differs from the "
                        "amended keyed value, so record the variance.",
                    }
                )
        for ref in sorted(draft.line_outcomes):
            outcome = draft.line_outcomes[ref]
            if ref not in in_scope:
                errors.append(
                    {
                        "field": f"line_outcomes[{ref}]",
                        "code": "line_not_in_scope",
                        "message": f"Line {ref} is not in the draft's scope months "
                        f"({', '.join(draft.scope_months)}).",
                    }
                )
                continue
            kind, line = self._line_lookup(cfg, ref)
            if line is None:
                errors.append(
                    {
                        "field": f"line_outcomes[{ref}]",
                        "code": "record_not_in_facts",
                        "message": f"Line {ref} no longer exists in the supplied records; re-open the draft.",
                    }
                )
                continue
            label = self._line_label(kind, line)
            entry = self._find_entry_in(snapshot.entries, label, self._entry_type_for(kind))
            if entry is None:
                errors.append(
                    {
                        "field": f"line_outcomes[{ref}]",
                        "code": "fact_not_in_records",
                        "message": f"The newest supplied snapshot has no keyed fact labelled '{label}' for {ref}; "
                        "re-supply the snapshot from CareFacts or raise and document a record_not_in_facts flag.",
                    }
                )
                continue
            expected = STATE_TO_OUTCOME[entry.state]
            state_text = f"{entry.state}" + (f" effective {entry.effective_date}" if entry.effective_date else "")
            if outcome.outcome != expected:
                errors.append(
                    {
                        "field": f"line_outcomes[{ref}].outcome",
                        "code": "state_conflict",
                        "message": f"{ref} is recorded as {outcome.outcome}, but the newest supplied keyed fact for "
                        f"{label} is {state_text}, which requires {expected}.",
                    }
                )
                continue
            if expected in ("Amended", "Withdrawn"):
                if outcome.effective_date != entry.effective_date:
                    errors.append(
                        {
                            "field": f"line_outcomes[{ref}].effective_date",
                            "code": "date_mismatch",
                            "message": f"{ref} carries effective date {outcome.effective_date}; the supplied keyed "
                            f"effective date for {label} is {entry.effective_date}.",
                        }
                    )
                    continue
            elif outcome.effective_date is not None and outcome.effective_date != entry.effective_date:
                errors.append(
                    {
                        "field": f"line_outcomes[{ref}].effective_date",
                        "code": "date_mismatch",
                        "message": f"{ref} carries effective date {outcome.effective_date}; the supplied keyed "
                        f"effective date for {label} is {entry.effective_date}.",
                    }
                )
                continue
            if expected == "Continued":
                texts = {}
                for other_ref in in_scope:
                    other_kind, other = self._line_lookup(cfg, other_ref)
                    if other is None or other_kind != kind:
                        continue
                    if self._line_label(other_kind, other) != label:
                        continue
                    texts[other_ref] = self._line_text(other_kind, other)
                if len(set(texts.values())) > 1:
                    listing = ", ".join(f"{item_ref} '{texts[item_ref]}'" for item_ref in sorted(texts))
                    errors.append(
                        {
                            "field": f"line_outcomes[{ref}].outcome",
                            "code": "state_conflict",
                            "message": f"Continued is not allowed for {label}: in-scope lines carry differing "
                            f"transcribed text ({listing}).",
                        }
                    )
                    continue
        now_local = self._now_local_date()
        visit_dates = []
        for month in draft.scope_months:
            parsed_visit = _parse_iso_date(cfg.followups[month].visit_date)
            if parsed_visit is not None:
                visit_dates.append(parsed_visit)
        if visit_dates:
            latest_visit = max(visit_dates)
            if now_local < latest_visit:
                errors.append(
                    {
                        "field": "confirmed_at",
                        "code": "confirmation_before_visit",
                        "message": f"The clinic date {now_local.isoformat()} precedes the latest in-scope visit date "
                        f"{latest_visit.isoformat()}; a reconciliation cannot be published before the visit it reports.",
                    }
                )
        for entry in snapshot.entries:
            if entry.effective_date is None:
                continue
            parsed_effective = _parse_iso_date(entry.effective_date)
            if parsed_effective is not None and now_local < parsed_effective:
                errors.append(
                    {
                        "field": "snapshot",
                        "code": "confirmation_before_effective_date",
                        "message": f"Keyed fact '{entry.key_label}' takes effect {entry.effective_date}, later than the "
                        f"clinic date {now_local.isoformat()}.",
                    }
                )
        if errors:
            return self._error(
                "confirmation_refused",
                f"Reconciliation version {draft.version} was not published; {len(errors)} requirement(s) remain unmet "
                "and nothing was saved.",
                None,
                errors,
            )
        now = self._now()
        confirmations = []
        for month in sorted(draft.scope_months):
            followup = cfg.followups[month]
            confirmations.append(
                MonthConfirmation(
                    month_label=month,
                    visit_date=followup.visit_date,
                    outcome=followup.outcome,
                    source_document=followup.source_document,
                    confirmed_at=now,
                ).model_dump()
            )
        state = cfg.model_dump()
        recon_state = state["reconciliations"][str(draft.version)]
        recon_state["status"] = "published"
        recon_state["confirmed_at"] = now
        recon_state["confirmed_local_date"] = now_local.isoformat()
        recon_state["confirmed_by_role"] = "follow-up reconciliation clerk"
        recon_state["month_confirmations"] = confirmations
        if draft.supersedes_version is not None:
            predecessor_key = str(draft.supersedes_version)
            if predecessor_key in state["reconciliations"]:
                state["reconciliations"][predecessor_key]["status"] = "superseded"
                state["reconciliations"][predecessor_key]["superseded_by_version"] = draft.version
        new_cfg = MainModel(**state)
        new_rec = new_cfg.reconciliations[str(draft.version)]
        self.config = new_cfg
        return {
            "success": True,
            "reconciliation": self._recon_payload(new_rec),
            "history": self._history_index(new_cfg, episode_ref, new_rec.version),
        }


TOOL_CLASS = CareFollowup

