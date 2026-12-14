"""ClearanceGate: the signed-in clearance-counsel console for PROD-2026-NOCTURNE.

Owns sync-license records, chain-of-title documents, the SOP-gated DCP mastering unlock,
release certificates, amendments, revocations and distribution holds. It consumes issued
QC and turnaround evidence from peer systems as references; it never recomputes their
timelines, schedules or render files.
"""

from __future__ import annotations

import math
from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Annotated, Dict, List, Literal, Optional, Tuple, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool

# --------------------------------------------------------------------------- constants

OPENING_INSTANT = "2026-08-10T16:00:00+00:00"
PRODUCTION_ID = "PROD-2026-NOCTURNE"
REEL_ID = "REEL-04"
CUT_ID = "CUT-R04-V2"
LICENSE_ID = "SYNC-LIC-2026-091"
CUE_ID = "CUE-MUS-774"
RIDER_ID = "RDR-EU-19"
REQUIRED_CAST_ID = "CAST-101"
LICENSED_DURATION_FRAMES = 1080
NATIVE_FPS = Decimal("24")
LOUDNESS_TARGET = Decimal("-24.0")
LOUDNESS_TOLERANCE = Decimal("1.0")
MIN_REST_SECONDS = 43200
TERRITORIES: Tuple[str, ...] = ("NorthAmerica", "EU")
MEDIA: Tuple[str, ...] = ("theatrical", "streaming")
TERRITORY_ORDER = {"NorthAmerica": 0, "EU": 1}
MEDIA_ORDER = {"theatrical": 0, "streaming": 1}
SUPERSESSION_REASONS = ("scope_narrowing", "scope_expansion", "territory_request", "cue_change", "evidence_refresh", "correction")
REVOCATION_REASONS = ("rights_withdrawn", "cue_duration_mismatch", "evidence_stale", "distribution_hold", "correction")
HOLD_REASONS = ("rider_not_executed", "cue_duration_mismatch", "certificate_revoked", "qc_unresolved")
RELEASE_REASON_FOR = {
    "rider_not_executed": "rider_executed",
    "cue_duration_mismatch": "cue_restored",
    "certificate_revoked": "certificate_reissued",
    "qc_unresolved": "qc_resolved",
}


# ------------------------------------------------------------------------------ helpers


def _refusal(code: str, message: str, field: Optional[str] = None) -> dict:
    error: Dict[str, object] = {"code": code, "message": message}
    if field is not None:
        error["field"] = field
    return {"error": error}


def _parse_instant(value: object) -> Optional[datetime]:
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text:
        return None
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        return None
    return parsed


def _fmt_instant(value: datetime) -> str:
    return value.isoformat()


def _sort_key_instant(value: object) -> datetime:
    parsed = _parse_instant(value)
    if parsed is None:
        return datetime.min.replace(tzinfo=timezone.utc)
    return parsed


def _decimal(value: object) -> Optional[Decimal]:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    if isinstance(value, float) and not math.isfinite(value):
        return None
    return Decimal(str(value))


def _is_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _parse_timecode(value: object) -> Optional[int]:
    if not isinstance(value, str):
        return None
    parts = value.split(":")
    if len(parts) != 4:
        return None
    if any((not part) or (not part.isdigit()) for part in parts):
        return None
    hours, minutes, seconds, frames = (int(part) for part in parts)
    if minutes > 59 or seconds > 59 or frames >= int(NATIVE_FPS):
        return None
    return ((hours * 3600 + minutes * 60 + seconds) * int(NATIVE_FPS)) + frames


def _exact_seconds(delta) -> Decimal:
    total = Decimal(delta.days * 86400 + delta.seconds)
    if delta.microseconds:
        total += Decimal(delta.microseconds) / Decimal(1000000)
    return total


def _scope_view(grants: List["Grant"]) -> List[dict]:
    return [{"territory": grant.territory, "media": grant.media} for grant in grants]


def _evidence_view(rec: "ClearanceEvidence") -> dict:
    return {
        "evidence_id": rec.evidence_id,
        "evidence_type": rec.evidence_type,
        "source_system": rec.source_system,
        "source_reference": rec.source_reference,
        "production_id": rec.production_id,
        "reel_id": rec.reel_id,
        "cut_id": rec.cut_id,
        "issued_at": rec.issued_at,
        "supersedes_evidence_id": rec.supersedes_evidence_id,
        "status": rec.status,
        "qc_cue_id": rec.qc_cue_id,
        "qc_cue_in": rec.qc_cue_in,
        "qc_cue_out": rec.qc_cue_out,
        "qc_fps": rec.qc_fps,
        "qc_duration_frames": rec.qc_duration_frames,
        "qc_duration_seconds": rec.qc_duration_seconds,
        "qc_measured_lufs": rec.qc_measured_lufs,
        "qc_target_lufs": rec.qc_target_lufs,
        "qc_tolerance_lu": rec.qc_tolerance_lu,
        "qc_loudness_compliant": rec.qc_loudness_compliant,
        "qc_cue_duration_match": rec.qc_cue_duration_match,
        "turnaround_call_sheet_id": rec.turnaround_call_sheet_id,
        "turnaround_cast_id": rec.turnaround_cast_id,
        "turnaround_wrap_at": rec.turnaround_wrap_at,
        "turnaround_call_at": rec.turnaround_call_at,
        "turnaround_rest_hours": rec.turnaround_rest_hours,
        "turnaround_rest_compliant": rec.turnaround_rest_compliant,
    }


def _unlock_view(unlock: "MasteringUnlock") -> dict:
    return {
        "unlock_id": unlock.unlock_id,
        "cut_id": unlock.cut_id,
        "license_id": unlock.license_id,
        "scope": _scope_view(unlock.scope),
        "evidence_ids": list(unlock.evidence_ids),
        "status": unlock.status,
        "created_at": unlock.created_at,
        "superseded_by_unlock_id": unlock.superseded_by_unlock_id,
    }


def _hold_view(hold: "DistributionHold") -> dict:
    return {
        "hold_id": hold.hold_id,
        "cut_id": hold.cut_id,
        "territory": hold.territory,
        "media": hold.media,
        "reason_code": hold.reason_code,
        "certificate_id": hold.certificate_id,
        "status": hold.status,
        "placed_at": hold.placed_at,
        "released_at": hold.released_at,
        "release_reason": hold.release_reason,
    }


def _same_value(left: object, right: object) -> bool:
    if isinstance(left, bool) != isinstance(right, bool):
        return False
    if isinstance(left, (int, float)) and isinstance(right, (int, float)):
        left_dec = _decimal(left)
        right_dec = _decimal(right)
        if left_dec is None or right_dec is None:
            return False
        return left_dec == right_dec
    return left == right


# ------------------------------------------------------------------------------- models


class Grant(BaseModel):
    """One territory x media rights grant."""

    territory: Literal["NorthAmerica", "EU"] = Field(description="Territory scope group label.")
    media: Literal["theatrical", "streaming"] = Field(description="Rights media.")


class SyncLicense(BaseModel):
    """The executed synchronization grant covering a music cue."""

    license_id: str = Field(description="License identifier, e.g. SYNC-LIC-2026-091.")
    licensor: str = Field(description="Licensing party name.")
    licensor_capacity: Literal["one_stop", "publisher", "label"] = Field(description="Capacity in which the licensor grants.")
    work_title: str = Field(description="Licensed work title.")
    cue_id: str = Field(description="Licensed music cue identifier.")
    fee_amount: float = Field(description="Flat fee amount in USD.")
    fee_basis: Literal["flat", "per_use", "mfn"] = Field(description="Fee basis.")
    grants: List[Grant] = Field(default_factory=list, description="Territory and media grants conveyed.")
    term_start: str = Field(description="Inclusive license term start date (YYYY-MM-DD).")
    term_end: str = Field(description="Inclusive license term end date (YYYY-MM-DD).")
    status: Literal["executed", "pending", "expired"] = Field(description="License status; only executed and in-term supports clearance.")
    rider_ids: List[str] = Field(default_factory=list, description="Referenced rider document identifiers.")


class MusicCue(BaseModel):
    """The as-used music placement whose SMPTE window must match the licence."""

    cue_id: str = Field(description="Music cue identifier.")
    title: str = Field(description="Cue title.")
    usage_type: Literal["visual_instrumental", "visual_vocal", "theme"] = Field(description="Usage category.")
    reel_id: str = Field(description="Reel identifier.")
    cut_id: str = Field(description="As-used cut identifier.")
    license_id: str = Field(description="License covering this placement.")
    in_timecode: str = Field(description="SMPTE non-drop in point HH:MM:SS:FF.")
    out_timecode: str = Field(description="SMPTE non-drop exclusive out point HH:MM:SS:FF.")
    fps: float = Field(description="Frame rate used for frame arithmetic.")
    duration_frames: int = Field(ge=0, description="Derived half-open duration in frames.")
    duration_seconds: float = Field(ge=0.0, description="Derived duration in seconds.")
    licensed_duration_frames: int = Field(ge=0, description="Licensed frame duration the as-used placement is checked against.")


class ChainOfTitleDocument(BaseModel):
    """One ownership-chain or rider link supporting a license."""

    document_id: str = Field(description="Document identifier.")
    license_id: str = Field(description="License supported by the document.")
    document_type: Literal["writer_agreement", "publisher_assignment", "master_use_license", "sync_license", "rider", "quitclaim"] = Field(description="Chain link type.")
    party_from: str = Field(description="Granting party in the chain link.")
    party_to: str = Field(description="Receiving party in the chain link.")
    execution_status: Literal["executed", "referenced_not_executed"] = Field(description="Whether the document is executed.")
    executed_at: Optional[str] = Field(default=None, description="Execution instant with explicit offset, or null.")
    grants: List[Grant] = Field(default_factory=list, description="Grants conveyed by the document.")


class ClearanceEvidence(BaseModel):
    """A locally held reference to an issued FrameProbe QC report or CallSheetOpt turnaround plan."""

    evidence_id: str = Field(description="Deterministic local evidence identifier.")
    evidence_type: Literal["qc_report", "turnaround_plan"] = Field(description="Evidence type.")
    source_system: Literal["FrameProbe", "CallSheetOpt"] = Field(description="Issuing upstream system.")
    source_reference: str = Field(description="Upstream report or plan identifier re-keyed by the counsel.")
    production_id: str = Field(description="Production identifier.")
    reel_id: str = Field(description="Reel identifier.")
    cut_id: str = Field(description="Cut supported by the evidence.")
    issued_at: str = Field(description="Upstream issue instant with explicit offset.")
    supersedes_evidence_id: Optional[str] = Field(default=None, description="Prior current evidence replaced by this record.")
    status: Literal["current", "superseded"] = Field(description="Only current evidence may support an unlock.")
    qc_cue_id: Optional[str] = Field(default=None, description="QC cue identifier.")
    qc_cue_in: Optional[str] = Field(default=None, description="QC SMPTE in point.")
    qc_cue_out: Optional[str] = Field(default=None, description="QC SMPTE exclusive out point.")
    qc_fps: Optional[float] = Field(default=None, description="QC frame rate; must be 24.0.")
    qc_duration_frames: Optional[int] = Field(default=None, description="Derived QC cue duration in frames.")
    qc_duration_seconds: Optional[float] = Field(default=None, description="Derived QC cue duration in seconds.")
    qc_measured_lufs: Optional[float] = Field(default=None, description="Measured integrated dialogue-stem loudness in LUFS.")
    qc_target_lufs: Optional[float] = Field(default=None, description="Target loudness in LUFS.")
    qc_tolerance_lu: Optional[float] = Field(default=None, description="Allowed tolerance in LU.")
    qc_loudness_compliant: Optional[bool] = Field(default=None, description="Derived loudness compliance.")
    qc_cue_duration_match: Optional[bool] = Field(default=None, description="Derived match against the licensed frame duration.")
    turnaround_call_sheet_id: Optional[str] = Field(default=None, description="Call-sheet identifier for a turnaround record.")
    turnaround_cast_id: Optional[str] = Field(default=None, description="Cast member identifier for a turnaround record.")
    turnaround_wrap_at: Optional[str] = Field(default=None, description="Wrap instant with explicit offset.")
    turnaround_call_at: Optional[str] = Field(default=None, description="Next call instant with explicit offset.")
    turnaround_rest_hours: Optional[float] = Field(default=None, description="Derived rest hours between wrap and call.")
    turnaround_rest_compliant: Optional[bool] = Field(default=None, description="Derived compliance with the 12.0-hour minimum rest.")


class MasteringUnlock(BaseModel):
    """The SOP-gated capability grant required before any release certificate."""

    unlock_id: str = Field(description="Deterministic unlock identifier.")
    cut_id: str = Field(description="Cut for which mastering is unlocked.")
    license_id: str = Field(description="License supporting the unlock.")
    scope: List[Grant] = Field(default_factory=list, description="Territory and media scope passing chain verification.")
    evidence_ids: List[str] = Field(default_factory=list, description="Current QC and turnaround evidence relied on.")
    status: Literal["active", "superseded"] = Field(description="Only active unlocks support certificates.")
    created_at: str = Field(description="Instant the unlock was created, with explicit offset.")
    superseded_by_unlock_id: Optional[str] = Field(default=None, description="Replacement unlock identifier when superseded.")


class ReleaseCertificate(BaseModel):
    """The citable release decision read by downstream DCP staging."""

    certificate_id: str = Field(description="Deterministic certificate identifier.")
    cut_id: str = Field(description="Cut covered by the certificate.")
    license_id: str = Field(description="License supporting the certificate.")
    unlock_id: str = Field(description="Mastering unlock relied on when this version was issued or refreshed.")
    scope: List[Grant] = Field(default_factory=list, description="Territory and media granted by this version.")
    status: Literal["granted", "amended", "revoked"] = Field(description="Certificate version status.")
    version: int = Field(ge=1, description="Incrementing certificate version.")
    supersedes_certificate_id: Optional[str] = Field(default=None, description="Prior version replaced by this version.")
    superseded_by_certificate_id: Optional[str] = Field(default=None, description="Later version that replaced this one.")
    issued_at: str = Field(description="Instant this version was issued, with explicit offset.")
    evidence_current: bool = Field(description="True only while the supporting unlock stays active on current evidence.")
    revoked_at: Optional[str] = Field(default=None, description="Revocation instant, or null.")
    revocation_reason: Optional[str] = Field(default=None, description="Revocation reason code, or null.")
    amendment_reason: Optional[str] = Field(default=None, description="Amendment reason code, or null.")


class DistributionHold(BaseModel):
    """A territory and media block on a cut."""

    hold_id: str = Field(description="Deterministic hold identifier.")
    cut_id: str = Field(description="Cut blocked by the hold.")
    territory: Literal["NorthAmerica", "EU"] = Field(description="Blocked territory.")
    media: Literal["theatrical", "streaming", "all"] = Field(description="Blocked media, or all.")
    reason_code: Literal["rider_not_executed", "cue_duration_mismatch", "certificate_revoked", "qc_unresolved"] = Field(description="Hold reason code.")
    certificate_id: Optional[str] = Field(default=None, description="Related certificate identifier, when any.")
    status: Literal["active", "released"] = Field(description="Hold status.")
    placed_at: str = Field(description="Instant the hold was placed, with explicit offset.")
    released_at: Optional[str] = Field(default=None, description="Instant the hold was released, or null.")
    release_reason: Optional[str] = Field(default=None, description="Cause-clearing code recorded on release, or null.")


# --------------------------------------------------------------------------- seed world


def _seed_licenses() -> Dict[str, "SyncLicense"]:
    primary = SyncLicense(
        license_id=LICENSE_ID,
        licensor="Blue Lantern Music",
        licensor_capacity="one_stop",
        work_title="Midnight Ferry",
        cue_id=CUE_ID,
        fee_amount=18500.0,
        fee_basis="flat",
        grants=[
            Grant(territory="NorthAmerica", media="theatrical"),
            Grant(territory="NorthAmerica", media="streaming"),
        ],
        term_start="2026-01-01",
        term_end="2036-12-31",
        status="executed",
        rider_ids=[RIDER_ID],
    )
    europe = SyncLicense(
        license_id="SYNC-LIC-2026-077",
        licensor="Harbor Lights Publishing",
        licensor_capacity="publisher",
        work_title="Lantern Waltz",
        cue_id="CUE-MUS-801",
        fee_amount=6750.0,
        fee_basis="per_use",
        grants=[Grant(territory="EU", media="streaming")],
        term_start="2026-01-01",
        term_end="2031-12-31",
        status="executed",
        rider_ids=[],
    )
    pending = SyncLicense(
        license_id="SYNC-LIC-2026-088",
        licensor="Redwood Archive Trust",
        licensor_capacity="label",
        work_title="Signal Fire",
        cue_id="CUE-MUS-802",
        fee_amount=4200.0,
        fee_basis="mfn",
        grants=[Grant(territory="NorthAmerica", media="theatrical")],
        term_start="2026-06-01",
        term_end="2030-12-31",
        status="pending",
        rider_ids=[],
    )
    return {item.license_id: item for item in (primary, europe, pending)}


def _seed_cues() -> Dict[str, "MusicCue"]:
    primary = MusicCue(
        cue_id=CUE_ID,
        title="Midnight Ferry",
        usage_type="visual_instrumental",
        reel_id=REEL_ID,
        cut_id=CUT_ID,
        license_id=LICENSE_ID,
        in_timecode="00:04:12:00",
        out_timecode="00:04:57:00",
        fps=24.0,
        duration_frames=1080,
        duration_seconds=45.0,
        licensed_duration_frames=1080,
    )
    lantern = MusicCue(
        cue_id="CUE-MUS-801",
        title="Lantern Waltz",
        usage_type="visual_vocal",
        reel_id="REEL-02",
        cut_id="CUT-R02-V4",
        license_id="SYNC-LIC-2026-077",
        in_timecode="00:01:10:00",
        out_timecode="00:01:58:00",
        fps=24.0,
        duration_frames=1152,
        duration_seconds=48.0,
        licensed_duration_frames=1152,
    )
    signal = MusicCue(
        cue_id="CUE-MUS-802",
        title="Signal Fire",
        usage_type="theme",
        reel_id="REEL-03",
        cut_id="CUT-R03-V1",
        license_id="SYNC-LIC-2026-088",
        in_timecode="00:02:00:00",
        out_timecode="00:02:30:00",
        fps=24.0,
        duration_frames=720,
        duration_seconds=30.0,
        licensed_duration_frames=720,
    )
    return {cue.cue_id: cue for cue in (primary, lantern, signal)}


def _seed_chain_documents() -> Dict[str, "ChainOfTitleDocument"]:
    north_america = [
        Grant(territory="NorthAmerica", media="theatrical"),
        Grant(territory="NorthAmerica", media="streaming"),
    ]
    documents = [
        ChainOfTitleDocument(
            document_id="COT-091-01",
            license_id=LICENSE_ID,
            document_type="writer_agreement",
            party_from="M. OKONKWO (composer)",
            party_to="BLUE-LANTERN-PUB",
            execution_status="executed",
            executed_at="2024-03-12T10:00:00-07:00",
            grants=[Grant(territory=g.territory, media=g.media) for g in north_america],
        ),
        ChainOfTitleDocument(
            document_id="COT-091-02",
            license_id=LICENSE_ID,
            document_type="publisher_assignment",
            party_from="BLUE-LANTERN-PUB",
            party_to="BLUE-LANTERN-MUSIC",
            execution_status="executed",
            executed_at="2024-05-02T10:00:00-07:00",
            grants=[Grant(territory=g.territory, media=g.media) for g in north_america],
        ),
        ChainOfTitleDocument(
            document_id="COT-091-03",
            license_id=LICENSE_ID,
            document_type="master_use_license",
            party_from="HALCYON-JAZZ-ENSEMBLE (master owner)",
            party_to="BLUE-LANTERN-MUSIC",
            execution_status="executed",
            executed_at="2024-06-18T10:00:00-07:00",
            grants=[Grant(territory=g.territory, media=g.media) for g in north_america],
        ),
        ChainOfTitleDocument(
            document_id="COT-091-04",
            license_id=LICENSE_ID,
            document_type="sync_license",
            party_from="BLUE-LANTERN-MUSIC",
            party_to="PACIFIC-FRAME",
            execution_status="executed",
            executed_at="2026-07-15T10:00:00-07:00",
            grants=[Grant(territory=g.territory, media=g.media) for g in north_america],
        ),
        ChainOfTitleDocument(
            document_id=RIDER_ID,
            license_id=LICENSE_ID,
            document_type="rider",
            party_from="BLUE-LANTERN-PUB",
            party_to="PACIFIC-FRAME",
            execution_status="referenced_not_executed",
            executed_at=None,
            grants=[Grant(territory="EU", media="theatrical")],
        ),
        ChainOfTitleDocument(
            document_id="COT-077-01",
            license_id="SYNC-LIC-2026-077",
            document_type="sync_license",
            party_from="HARBOR-LIGHTS-PUB",
            party_to="PACIFIC-FRAME",
            execution_status="executed",
            executed_at="2026-02-04T10:00:00-08:00",
            grants=[Grant(territory="EU", media="streaming")],
        ),
    ]
    return {document.document_id: document for document in documents}


class ClearanceGateState(BaseModel):
    """Complete ClearanceGate state."""

    current_time: str = Field(default=OPENING_INSTANT, description="Runtime clock instant, ISO-8601 with offset.")
    licenses: Dict[str, SyncLicense] = Field(default_factory=_seed_licenses, description="Sync licenses keyed by license_id.")
    cues: Dict[str, MusicCue] = Field(default_factory=_seed_cues, description="As-used cue placements keyed by cue_id.")
    chain_documents: Dict[str, ChainOfTitleDocument] = Field(default_factory=_seed_chain_documents, description="Chain-of-title documents keyed by document_id.")
    evidence: Dict[str, ClearanceEvidence] = Field(default_factory=dict, description="Referenced upstream evidence keyed by evidence_id.")
    unlocks: Dict[str, MasteringUnlock] = Field(default_factory=dict, description="Mastering unlocks keyed by unlock_id.")
    certificates: Dict[str, ReleaseCertificate] = Field(default_factory=dict, description="Release certificate versions keyed by certificate_id.")
    holds: Dict[str, DistributionHold] = Field(default_factory=dict, description="Distribution holds keyed by hold_id.")
    evidence_qc_seq: int = Field(default=0, description="QC evidence identifier counter.")
    evidence_ta_seq: int = Field(default=0, description="Turnaround evidence identifier counter.")
    unlock_seq: int = Field(default=0, description="Unlock identifier counter.")
    certificate_seq: int = Field(default=0, description="Certificate identifier counter.")
    hold_seq: int = Field(default=0, description="Hold identifier counter.")


AUTHORING_POLICY = {
    "seed": ["/licenses", "/cues", "/chain_documents"],
    "advance": [],
    "protected": [
        "/current_time",
        "/evidence",
        "/unlocks",
        "/certificates",
        "/holds",
        "/evidence_qc_seq",
        "/evidence_ta_seq",
        "/unlock_seq",
        "/certificate_seq",
        "/hold_seq",
    ],
    "collections": {
        "/licenses": {"key": "license_id"},
        "/cues": {"key": "cue_id"},
        "/chain_documents": {"key": "document_id"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance authoring of licenses, cues and chain documents."""
    licenses = after.get("licenses") or {}
    cues = after.get("cues") or {}
    documents = after.get("chain_documents") or {}
    for key, license_row in licenses.items():
        if license_row.get("license_id") != key:
            raise ValueError(f"licenses[{key}].license_id must equal its key; accepted value is {key!r}")
        for grant in license_row.get("grants") or []:
            if grant.get("territory") not in TERRITORIES or grant.get("media") not in MEDIA:
                raise ValueError(f"licenses[{key}].grants entry {grant!r} must use territory {TERRITORIES} and media {MEDIA}")
    for key, cue_row in cues.items():
        if cue_row.get("cue_id") != key:
            raise ValueError(f"cues[{key}].cue_id must equal its key; accepted value is {key!r}")
        if cue_row.get("license_id") not in licenses:
            raise ValueError(f"cues[{key}].license_id must name an existing license; accepted ids are {sorted(licenses)}")
        if not _is_int(cue_row.get("duration_frames")) or not _is_int(cue_row.get("licensed_duration_frames")):
            raise ValueError(f"cues[{key}].duration_frames and licensed_duration_frames must be integers")
    for key, document_row in documents.items():
        if document_row.get("document_id") != key:
            raise ValueError(f"chain_documents[{key}].document_id must equal its key; accepted value is {key!r}")
        if document_row.get("license_id") not in licenses:
            raise ValueError(f"chain_documents[{key}].license_id must name an existing license; accepted ids are {sorted(licenses)}")
    if mode != "seed":
        return
    previous_licenses = before.get("licenses") or {}
    for key, prior in previous_licenses.items():
        current = licenses.get(key)
        if current is None:
            raise ValueError(f"licenses[{key}] cannot be deleted; keep the existing license record")
        for field_name in ("cue_id", "licensor", "fee_amount", "fee_basis", "term_start", "term_end", "status"):
            if current.get(field_name) != prior.get(field_name):
                raise ValueError(f"licenses[{key}].{field_name} is immutable; keep {prior.get(field_name)!r}")
        if (current.get("grants") or []) != (prior.get("grants") or []):
            raise ValueError(f"licenses[{key}].grants is immutable; widen scope only through execute_license_rider")
    previous_cues = before.get("cues") or {}
    for key, prior in previous_cues.items():
        current = cues.get(key)
        if current is None:
            raise ValueError(f"cues[{key}] cannot be deleted; keep the existing as-used placement")
        for field_name in ("cut_id", "license_id", "in_timecode", "out_timecode", "licensed_duration_frames"):
            if current.get(field_name) != prior.get(field_name):
                raise ValueError(f"cues[{key}].{field_name} is immutable; keep {prior.get(field_name)!r}")
    previous_documents = before.get("chain_documents") or {}
    for key, prior in previous_documents.items():
        current = documents.get(key)
        if current is None:
            raise ValueError(f"chain_documents[{key}] cannot be deleted; keep the existing link")
        for field_name in ("execution_status", "executed_at", "grants", "party_from", "party_to"):
            if current.get(field_name) != prior.get(field_name):
                raise ValueError(f"chain_documents[{key}].{field_name} is immutable in Seed; execute a rider only through execute_license_rider")


# ---------------------------------------------------------------------------- environment


class ClearanceGate:
    """Clearance-counsel console for PROD-2026-NOCTURNE rights and mastering clearance."""

    def __init__(self, config: dict):
        self.config = ClearanceGateState(**config)

    # ------------------------------------------------------------------ internals

    def _now(self) -> datetime:
        parsed = _parse_instant(self.config.current_time)
        if parsed is None:
            return _sort_key_instant(OPENING_INSTANT)
        return parsed

    def _opening(self) -> datetime:
        parsed = _parse_instant(OPENING_INSTANT)
        return parsed if parsed is not None else self._now()

    def _in_term(self, license_row: SyncLicense) -> bool:
        try:
            start = date.fromisoformat(license_row.term_start)
            end = date.fromisoformat(license_row.term_end)
        except ValueError:
            return False
        today = self._now().date()
        return start <= today <= end

    def _allocate(self, prefix: str, counter_name: str, existing: Dict[str, object]) -> str:
        number = getattr(self.config, counter_name)
        while True:
            number += 1
            candidate = f"{prefix}{number:04d}"
            if candidate not in existing:
                break
        setattr(self.config, counter_name, number)
        return candidate

    def _cue_for_cut(self, cut_id: str) -> Optional[MusicCue]:
        rows = sorted([cue for cue in self.config.cues.values() if cue.cut_id == cut_id], key=lambda cue: cue.cue_id)
        return rows[0] if rows else None

    def _current_evidence(
        self,
        evidence_type: str,
        cut_id: Optional[str] = None,
        call_sheet_id: Optional[str] = None,
    ) -> Optional[ClearanceEvidence]:
        rows = []
        for record in self.config.evidence.values():
            if record.evidence_type != evidence_type or record.status != "current":
                continue
            if cut_id is not None and record.cut_id != cut_id:
                continue
            if call_sheet_id is not None and record.turnaround_call_sheet_id != call_sheet_id:
                continue
            rows.append(record)
        if not rows:
            return None
        rows.sort(key=lambda record: record.evidence_id)
        return rows[0]

    def _active_holds_for(self, cut_id: str) -> List[DistributionHold]:
        rows = [hold for hold in self.config.holds.values() if hold.cut_id == cut_id and hold.status == "active"]
        rows.sort(key=lambda hold: hold.hold_id)
        return rows

    def _hold_covering(self, cut_id: str, territory: str, media: str) -> Optional[DistributionHold]:
        for hold in self._active_holds_for(cut_id):
            if hold.territory == territory and hold.media in (media, "all"):
                return hold
        return None

    def _current_certificate(self, cut_id: str) -> Optional[ReleaseCertificate]:
        rows = [
            cert
            for cert in self.config.certificates.values()
            if cert.cut_id == cut_id and cert.superseded_by_certificate_id is None
        ]
        if not rows:
            return None
        rows.sort(key=lambda cert: (cert.version, cert.certificate_id))
        return rows[-1]

    def _certificate_evidence_current(self, cert: ReleaseCertificate) -> bool:
        unlock = self.config.unlocks.get(cert.unlock_id)
        if unlock is None or unlock.status != "active":
            return False
        for evidence_id in unlock.evidence_ids:
            record = self.config.evidence.get(evidence_id)
            if record is None or record.status != "current":
                return False
        return True

    def _certificate_view(self, cert: ReleaseCertificate) -> dict:
        return {
            "certificate_id": cert.certificate_id,
            "cut_id": cert.cut_id,
            "license_id": cert.license_id,
            "unlock_id": cert.unlock_id,
            "scope": _scope_view(cert.scope),
            "status": cert.status,
            "version": cert.version,
            "supersedes_certificate_id": cert.supersedes_certificate_id,
            "superseded_by_certificate_id": cert.superseded_by_certificate_id,
            "issued_at": cert.issued_at,
            "evidence_current": self._certificate_evidence_current(cert),
            "revoked_at": cert.revoked_at,
            "revocation_reason": cert.revocation_reason,
            "amendment_reason": cert.amendment_reason,
        }

    def _refresh_certificate_evidence(self) -> None:
        for cert in self.config.certificates.values():
            cert.evidence_current = self._certificate_evidence_current(cert)

    def _supersede_unlocks_citing(self, evidence_id: str) -> None:
        for unlock in self.config.unlocks.values():
            if unlock.status == "active" and evidence_id in unlock.evidence_ids:
                unlock.status = "superseded"
                unlock.superseded_by_unlock_id = None

    def _chain_verdict(self, license_row: SyncLicense, territory: str, media: str) -> Tuple[str, Optional[str], List[dict]]:
        documents = [
            document
            for document in self.config.chain_documents.values()
            if document.license_id == license_row.license_id
            and any(grant.territory == territory for grant in document.grants)
        ]
        documents.sort(key=lambda document: document.document_id)
        links: List[dict] = []
        for document in documents:
            covers = any(grant.territory == territory and grant.media == media for grant in document.grants)
            executed = document.execution_status == "executed" and document.executed_at is not None
            links.append(
                {
                    "document_id": document.document_id,
                    "document_type": document.document_type,
                    "party_from": document.party_from,
                    "party_to": document.party_to,
                    "execution_status": document.execution_status,
                    "executed_at": document.executed_at,
                    "covers_scope": covers,
                    "link_status": "verified" if (executed and covers) else "gap",
                }
            )
        if not links:
            return "gap", "missing_chain_documents", links
        rider = self.config.chain_documents.get(RIDER_ID)
        rider_needed = (
            territory == "EU"
            and media == "theatrical"
            and RIDER_ID in license_row.rider_ids
            and rider is not None
            and rider.license_id == license_row.license_id
        )
        if rider_needed and (rider.execution_status != "executed" or rider.executed_at is None):
            return "gap", f"rider_required:{RIDER_ID}", links
        unexecuted = [link for link in links if link["execution_status"] != "executed" or link["executed_at"] is None]
        if unexecuted:
            return "gap", f"unexecuted_link:{unexecuted[0]['document_id']}", links
        if not any(link["covers_scope"] for link in links):
            return "gap", "scope_not_conveyed", links
        return "verified", None, links

    def _clearance_check(
        self,
        cut_id: str,
        license_row: Optional[SyncLicense],
        cue: MusicCue,
        territory: str,
        media: str,
    ) -> dict:
        active_holds = self._active_holds_for(cut_id)
        current_qc = self._current_evidence("qc_report", cut_id=cut_id)
        if current_qc is not None and current_qc.qc_duration_frames is not None:
            duration_match = bool(current_qc.qc_cue_duration_match) and current_qc.qc_duration_frames == cue.licensed_duration_frames
        else:
            duration_match = cue.duration_frames == cue.licensed_duration_frames
        if license_row is None:
            return {
                "cut_id": cut_id,
                "license_id": None,
                "cue_id": cue.cue_id,
                "territory": territory,
                "media": media,
                "cleared": False,
                "reason": "license_not_found",
                "chain_status": "missing",
                "cue_duration_match": duration_match,
                "active_hold_ids": [hold.hold_id for hold in active_holds],
            }
        chain_status, gap_reason, _links = self._chain_verdict(license_row, territory, media)
        hold = self._hold_covering(cut_id, territory, media)
        cleared = True
        reason: Optional[str] = None
        if hold is not None:
            cleared, reason = False, f"distribution_hold:{hold.hold_id}"
        elif license_row.status != "executed":
            cleared, reason = False, "license_not_executed"
        elif not self._in_term(license_row):
            cleared, reason = False, "license_expired"
        elif chain_status != "verified":
            if gap_reason == f"rider_required:{RIDER_ID}":
                cleared, reason = False, gap_reason
            else:
                cleared, reason = False, f"chain_gap:{gap_reason}"
        elif not any(grant.territory == territory for grant in license_row.grants):
            cleared, reason = False, "territory_not_granted"
        elif not any(grant.territory == territory and grant.media == media for grant in license_row.grants):
            cleared, reason = False, "media_not_granted"
        elif not duration_match:
            cleared, reason = False, "cue_duration_mismatch"
        return {
            "cut_id": cut_id,
            "license_id": license_row.license_id,
            "cue_id": cue.cue_id,
            "territory": territory,
            "media": media,
            "cleared": cleared,
            "reason": reason,
            "chain_status": chain_status,
            "cue_duration_match": duration_match,
            "active_hold_ids": [item.hold_id for item in active_holds],
        }

    def _normalize_scope(self, scope: object) -> Tuple[Optional[List[Tuple[str, str]]], Optional[dict]]:
        if not isinstance(scope, list) or not scope:
            return None, _refusal("invalid_scope", "scope must be a non-empty array of {territory, media} objects", "scope")
        pairs: List[Tuple[str, str]] = []
        for item in scope:
            if not isinstance(item, dict):
                return None, _refusal("invalid_scope", "each scope entry must be an object with territory and media", "scope")
            territory = item.get("territory")
            media = item.get("media")
            if territory not in TERRITORIES:
                return None, _refusal("invalid_scope", "territory must be NorthAmerica or EU", "scope")
            if media not in MEDIA:
                return None, _refusal("invalid_scope", "media must be theatrical or streaming", "scope")
            pair = (str(territory), str(media))
            if pair not in pairs:
                pairs.append(pair)
        pairs.sort(key=lambda pair: (TERRITORY_ORDER[pair[0]], MEDIA_ORDER[pair[1]]))
        return pairs, None

    def _paginate(self, page: object, limit: object) -> Tuple[Optional[dict], Optional[dict]]:
        if not _is_int(page) or page < 1:
            return None, _refusal("invalid_page", "page must be an integer of at least 1", "page")
        if not _is_int(limit) or limit < 1 or limit > 100:
            return None, _refusal("invalid_limit", "limit must be an integer from 1 to 100", "limit")
        return {"page": int(page), "limit": int(limit)}, None

    @staticmethod
    def _page_slice(rows: List[dict], cursor: dict) -> List[dict]:
        start = (cursor["page"] - 1) * cursor["limit"]
        return rows[start : start + cursor["limit"]]

    # --------------------------------------------------------------------- reads

    @tool
    def search_sync_catalog(
        self,
        query: Optional[str] = None,
        media: Optional[Literal["theatrical", "streaming"]] = None,
        territory: Optional[Literal["NorthAmerica", "EU"]] = None,
        status: Optional[Literal["executed", "pending", "expired"]] = None,
        page: int = 1,
        limit: int = 20,
    ) -> dict:
        """Search sync-license records by free text, media, territory and license status.

        Read-only discovery. The default catalog returns SYNC-LIC-2026-091 for cue
        CUE-MUS-774; an empty items array is a valid answer meaning no license covers the
        request. Unknown filter values are refused.

        Args:
            query: Case-insensitive substring matched against license_id, cue_id, work_title and licensor.
            media: Filter to licenses granting this media (theatrical or streaming).
            territory: Filter to licenses granting this territory (NorthAmerica or EU).
            status: Filter by license status (executed, pending or expired).
            page: One-based result page. Defaults to 1.
            limit: Page size from 1 to 100. Defaults to 20.

        Returns:
            Dict with items (license_id, cue_id, work_title, licensor, licensor_capacity, fee_amount,
            fee_basis, status, grants, rider_ids, term_start, term_end) plus page, limit and total.
        """
        cursor, error = self._paginate(page, limit)
        if error is not None:
            return error
        if media is not None and media not in MEDIA:
            return _refusal("invalid_filter", "media must be theatrical or streaming", "media")
        if territory is not None and territory not in TERRITORIES:
            return _refusal("invalid_filter", "territory must be NorthAmerica or EU", "territory")
        if status is not None and status not in ("executed", "pending", "expired"):
            return _refusal("invalid_filter", "status must be executed, pending or expired", "status")
        needle = query.strip().lower() if isinstance(query, str) and query.strip() else None
        rows: List[dict] = []
        for license_row in sorted(self.config.licenses.values(), key=lambda item: item.license_id):
            if media is not None and not any(grant.media == media for grant in license_row.grants):
                continue
            if territory is not None and not any(grant.territory == territory for grant in license_row.grants):
                continue
            if status is not None and license_row.status != status:
                continue
            if needle is not None:
                haystack = " ".join(
                    [license_row.license_id, license_row.cue_id, license_row.work_title, license_row.licensor]
                ).lower()
                if needle not in haystack:
                    continue
            rows.append(
                {
                    "license_id": license_row.license_id,
                    "cue_id": license_row.cue_id,
                    "work_title": license_row.work_title,
                    "licensor": license_row.licensor,
                    "licensor_capacity": license_row.licensor_capacity,
                    "fee_amount": float(license_row.fee_amount),
                    "fee_basis": license_row.fee_basis,
                    "status": license_row.status,
                    "grants": _scope_view(license_row.grants),
                    "rider_ids": list(license_row.rider_ids),
                    "term_start": license_row.term_start,
                    "term_end": license_row.term_end,
                }
            )
        return {
            "items": self._page_slice(rows, cursor),
            "page": cursor["page"],
            "limit": cursor["limit"],
            "total": len(rows),
        }

    @tool
    def list_cue_placements(
        self,
        cut_id: Optional[str] = None,
        cue_id: Optional[str] = None,
        license_id: Optional[str] = None,
    ) -> dict:
        """List as-used music placements with their SMPTE windows, frame rate and licensed duration.

        Read-only. The returned cue_id and duration facts feed check_territory_clearance and
        unlock_mastering_capability. No filter returns every seeded placement.

        Args:
            cut_id: Exact cut identifier filter; CUT-R04-V2 is the opening placement.
            cue_id: Exact cue identifier filter; CUE-MUS-774 is the opening cue.
            license_id: Exact license identifier filter; SYNC-LIC-2026-091 covers the opening cue.

        Returns:
            Dict with items sorted by cue_id, each carrying cue_id, title, usage_type, reel_id, cut_id,
            license_id, in_timecode, out_timecode, fps, duration_frames, duration_seconds and
            licensed_duration_frames.
        """
        rows: List[dict] = []
        for cue in sorted(self.config.cues.values(), key=lambda item: item.cue_id):
            if cut_id is not None and cue.cut_id != cut_id:
                continue
            if cue_id is not None and cue.cue_id != cue_id:
                continue
            if license_id is not None and cue.license_id != license_id:
                continue
            rows.append(
                {
                    "cue_id": cue.cue_id,
                    "title": cue.title,
                    "usage_type": cue.usage_type,
                    "reel_id": cue.reel_id,
                    "cut_id": cue.cut_id,
                    "license_id": cue.license_id,
                    "in_timecode": cue.in_timecode,
                    "out_timecode": cue.out_timecode,
                    "fps": float(cue.fps),
                    "duration_frames": cue.duration_frames,
                    "duration_seconds": float(cue.duration_seconds),
                    "licensed_duration_frames": cue.licensed_duration_frames,
                }
            )
        return {"items": rows}

    @tool
    def verify_chain_of_title(
        self,
        license_id: str,
        territory: Literal["NorthAmerica", "EU"],
        media: Literal["theatrical", "streaming"],
    ) -> dict:
        """Walk the ownership and rider chain supporting a license for a requested territory and media.

        Read-only. Returns overall_status gap with gap_reason rider_required:RDR-EU-19 for EU
        theatrical while the rider is unexecuted; NorthAmerica theatrical and streaming verify
        against the executed base chain. Nothing is written.

        Args:
            license_id: License identifier from search_sync_catalog; SYNC-LIC-2026-091 is the opening record.
            territory: Requested territory scope group (NorthAmerica or EU).
            media: Requested media (theatrical or streaming).

        Returns:
            Dict with license_id, requested_scope, overall_status (verified or gap), gap_reason and links
            (document_id, document_type, party_from, party_to, execution_status, executed_at, covers_scope, link_status).
        """
        license_row = self.config.licenses.get(license_id)
        if license_row is None:
            return _refusal("unknown_license", f"no license {license_id} exists; use search_sync_catalog", "license_id")
        if territory not in TERRITORIES:
            return _refusal("invalid_territory", "territory must be NorthAmerica or EU", "territory")
        if media not in MEDIA:
            return _refusal("invalid_media", "media must be theatrical or streaming", "media")
        status, gap_reason, links = self._chain_verdict(license_row, territory, media)
        return {
            "license_id": license_row.license_id,
            "requested_scope": {"territory": territory, "media": media},
            "overall_status": status,
            "gap_reason": gap_reason,
            "links": links,
        }

    @tool
    def check_territory_clearance(
        self,
        cut_id: str,
        license_id: str,
        cue_id: str,
        territory: Literal["NorthAmerica", "EU"],
        media: Literal["theatrical", "streaming"],
    ) -> dict:
        """Adjudicate whether a cut is cleared for one territory and media pair under a license.

        Read-only. Checks active distribution holds, license status and term, chain-of-title
        gaps, missing grants and current QC cue-duration evidence in that order. Does not
        require an unlock or certificate and writes nothing.

        Args:
            cut_id: Cut to check; CUT-R04-V2 is the opening candidate.
            license_id: License identifier from search_sync_catalog.
            cue_id: Cue identifier from list_cue_placements; CUE-MUS-774 for the opening case.
            territory: Territory to check (NorthAmerica or EU).
            media: Media to check (theatrical or streaming).

        Returns:
            Dict with cut_id, license_id, cue_id, territory, media, cleared, reason, chain_status,
            cue_duration_match and active_hold_ids; cleared false names the blocking cause.
        """
        if territory not in TERRITORIES:
            return _refusal("invalid_territory", "territory must be NorthAmerica or EU", "territory")
        if media not in MEDIA:
            return _refusal("invalid_media", "media must be theatrical or streaming", "media")
        license_row = self.config.licenses.get(license_id)
        if license_row is None:
            return _refusal("unknown_license", f"no license {license_id} exists; use search_sync_catalog", "license_id")
        cue = self.config.cues.get(cue_id)
        if cue is None:
            return _refusal("unknown_cue", f"no cue placement {cue_id} exists; use list_cue_placements", "cue_id")
        if cue.cut_id != cut_id:
            return _refusal("cue_cut_mismatch", f"cue {cue_id} is placed on {cue.cut_id}, not {cut_id}", "cut_id")
        if cue.license_id != license_id:
            return _refusal("license_cue_mismatch", f"cue {cue_id} is covered by {cue.license_id}, not {license_id}", "license_id")
        return self._clearance_check(cut_id, license_row, cue, territory, media)

    @tool
    def list_clearance_evidence(
        self,
        cut_id: Optional[str] = None,
        evidence_type: Optional[Literal["qc_report", "turnaround_plan"]] = None,
        status: Literal["current", "superseded"] = "current",
        page: int = 1,
        limit: int = 20,
    ) -> dict:
        """List current or superseded upstream evidence records for a cut.

        Read-only. The returned evidence_id values are selected for unlock_mastering_capability
        and audited after a supersession. An empty items array is valid.

        Args:
            cut_id: Exact cut identifier filter; CUT-R04-V2 for the opening case.
            evidence_type: Filter by qc_report or turnaround_plan.
            status: Filter by evidence status (current or superseded). Defaults to current.
            page: One-based result page. Defaults to 1.
            limit: Page size from 1 to 100. Defaults to 20.

        Returns:
            Dict with items sorted by issued_at descending then evidence_id, each with evidence_id,
            evidence_type, source_system, source_reference, cut_id, issued_at, status,
            supersedes_evidence_id and the QC or turnaround derived flags, plus page, limit and total.
        """
        cursor, error = self._paginate(page, limit)
        if error is not None:
            return error
        if evidence_type is not None and evidence_type not in ("qc_report", "turnaround_plan"):
            return _refusal("invalid_filter", "evidence_type must be qc_report or turnaround_plan", "evidence_type")
        if status not in ("current", "superseded"):
            return _refusal("invalid_filter", "status must be current or superseded", "status")
        rows = [
            record
            for record in self.config.evidence.values()
            if record.status == status
            and (cut_id is None or record.cut_id == cut_id)
            and (evidence_type is None or record.evidence_type == evidence_type)
        ]
        rows.sort(key=lambda record: record.evidence_id)
        rows.sort(key=lambda record: _sort_key_instant(record.issued_at), reverse=True)
        items = [
            {
                "evidence_id": record.evidence_id,
                "evidence_type": record.evidence_type,
                "source_system": record.source_system,
                "source_reference": record.source_reference,
                "cut_id": record.cut_id,
                "issued_at": record.issued_at,
                "status": record.status,
                "supersedes_evidence_id": record.supersedes_evidence_id,
                "qc_loudness_compliant": record.qc_loudness_compliant,
                "qc_cue_duration_match": record.qc_cue_duration_match,
                "turnaround_rest_hours": record.turnaround_rest_hours,
                "turnaround_rest_compliant": record.turnaround_rest_compliant,
            }
            for record in rows
        ]
        return {
            "items": self._page_slice(items, cursor),
            "page": cursor["page"],
            "limit": cursor["limit"],
            "total": len(items),
        }

    @tool
    def list_release_certificates(
        self,
        cut_id: Optional[str] = None,
        status: Optional[Literal["granted", "amended", "revoked"]] = None,
        current_only: bool = False,
        page: int = 1,
        limit: int = 20,
    ) -> dict:
        """List release certificate versions, including revoked history, for audit and discovery.

        Read-only. Prior versions stay readable after amendment or revocation; current_only
        returns only versions no later version has replaced.

        Args:
            cut_id: Exact cut identifier filter; CUT-R04-V2 for the opening case.
            status: Filter by certificate status (granted, amended or revoked).
            current_only: When true return only versions with no superseding version. Defaults to false.
            page: One-based result page. Defaults to 1.
            limit: Page size from 1 to 100. Defaults to 20.

        Returns:
            Dict with items sorted by version descending carrying certificate_id, cut_id, license_id,
            unlock_id, scope, status, version, supersedes_certificate_id, superseded_by_certificate_id,
            issued_at, evidence_current and revoked_at, plus page, limit and total.
        """
        cursor, error = self._paginate(page, limit)
        if error is not None:
            return error
        if status is not None and status not in ("granted", "amended", "revoked"):
            return _refusal("invalid_filter", "status must be granted, amended or revoked", "status")
        if not isinstance(current_only, bool):
            return _refusal("invalid_filter", "current_only must be a boolean", "current_only")
        rows = [
            cert
            for cert in self.config.certificates.values()
            if (cut_id is None or cert.cut_id == cut_id)
            and (status is None or cert.status == status)
            and (not current_only or cert.superseded_by_certificate_id is None)
        ]
        rows.sort(key=lambda cert: cert.certificate_id)
        rows.sort(key=lambda cert: cert.version, reverse=True)
        items = [self._certificate_view(cert) for cert in rows]
        return {
            "items": self._page_slice(items, cursor),
            "page": cursor["page"],
            "limit": cursor["limit"],
            "total": len(items),
        }

    @tool
    def list_distribution_holds(
        self,
        cut_id: Optional[str] = None,
        territory: Optional[Literal["NorthAmerica", "EU"]] = None,
        status: Optional[Literal["active", "released"]] = None,
        page: int = 1,
        limit: int = 20,
    ) -> dict:
        """List active and released territory and media holds for audit and downstream reads.

        Read-only. Released holds remain readable so every restriction keeps its history.

        Args:
            cut_id: Exact cut identifier filter; CUT-R04-V2 for the opening case.
            territory: Filter by blocked territory (NorthAmerica or EU).
            status: Filter by hold status (active or released).
            page: One-based result page. Defaults to 1.
            limit: Page size from 1 to 100. Defaults to 20.

        Returns:
            Dict with items sorted by placed_at descending carrying hold_id, cut_id, territory, media,
            reason_code, certificate_id, status, placed_at, released_at and release_reason, plus page,
            limit and total.
        """
        cursor, error = self._paginate(page, limit)
        if error is not None:
            return error
        if territory is not None and territory not in TERRITORIES:
            return _refusal("invalid_filter", "territory must be NorthAmerica or EU", "territory")
        if status is not None and status not in ("active", "released"):
            return _refusal("invalid_filter", "status must be active or released", "status")
        rows = [
            hold
            for hold in self.config.holds.values()
            if (cut_id is None or hold.cut_id == cut_id)
            and (territory is None or hold.territory == territory)
            and (status is None or hold.status == status)
        ]
        rows.sort(key=lambda hold: hold.hold_id)
        rows.sort(key=lambda hold: _sort_key_instant(hold.placed_at), reverse=True)
        items = [_hold_view(hold) for hold in rows]
        return {
            "items": self._page_slice(items, cursor),
            "page": cursor["page"],
            "limit": cursor["limit"],
            "total": len(items),
        }

    @tool
    def read_release_status(
        self,
        cut_id: str,
        territory: Optional[Literal["NorthAmerica", "EU"]] = None,
        media: Optional[Literal["theatrical", "streaming"]] = None,
    ) -> dict:
        """Read the complete current release standing for a cut, including unlock, certificate and holds.

        Read-only confirmation of whether downstream DCP staging is permitted. Shows revoked
        certificates and active holds rather than hiding them and never mutates state.

        Args:
            cut_id: Cut to read; CUT-R04-V2.
            territory: Optional scope-check territory (NorthAmerica or EU); supply with media.
            media: Optional scope-check media (theatrical or streaming); supply with territory.

        Returns:
            Dict with cut_id, license_id, cue_id, current_unlock, current_certificate, active_holds,
            current_qc_evidence, current_turnaround_evidence and scope_checks (territory, media, cleared, reason).
        """
        cue = self._cue_for_cut(cut_id)
        if cue is None:
            return _refusal("unknown_cut", f"no cue placement exists for cut {cut_id}; use list_cue_placements", "cut_id")
        if (territory is None) != (media is None):
            return _refusal(
                "invalid_filter",
                "supply both territory and media or neither",
                "territory" if territory is None else "media",
            )
        if territory is not None and territory not in TERRITORIES:
            return _refusal("invalid_territory", "territory must be NorthAmerica or EU", "territory")
        if media is not None and media not in MEDIA:
            return _refusal("invalid_media", "media must be theatrical or streaming", "media")
        license_row = self.config.licenses.get(cue.license_id)
        unlock_rows = [
            unlock
            for unlock in self.config.unlocks.values()
            if unlock.status == "active" and unlock.cut_id == cut_id
        ]
        unlock_rows.sort(key=lambda unlock: (unlock.created_at, unlock.unlock_id))
        current_unlock = unlock_rows[-1] if unlock_rows else None
        current_cert = self._current_certificate(cut_id)
        current_qc = self._current_evidence("qc_report", cut_id=cut_id)
        turnaround_rows = [
            record
            for record in self.config.evidence.values()
            if record.evidence_type == "turnaround_plan"
            and record.status == "current"
            and record.cut_id == cut_id
            and record.turnaround_cast_id == REQUIRED_CAST_ID
        ]
        turnaround_rows.sort(key=lambda record: record.evidence_id)
        current_turnaround = turnaround_rows[0] if turnaround_rows else None
        if territory is not None and media is not None:
            pairs = [(str(territory), str(media))]
        else:
            pairs = [("NorthAmerica", "theatrical"), ("NorthAmerica", "streaming"), ("EU", "theatrical")]
        scope_checks = [self._clearance_check(cut_id, license_row, cue, pair[0], pair[1]) for pair in pairs]
        return {
            "cut_id": cut_id,
            "license_id": cue.license_id,
            "cue_id": cue.cue_id,
            "current_unlock": (
                {
                    "unlock_id": current_unlock.unlock_id,
                    "status": current_unlock.status,
                    "scope": _scope_view(current_unlock.scope),
                    "evidence_ids": list(current_unlock.evidence_ids),
                }
                if current_unlock is not None
                else None
            ),
            "current_certificate": (
                {
                    "certificate_id": current_cert.certificate_id,
                    "license_id": current_cert.license_id,
                    "unlock_id": current_cert.unlock_id,
                    "version": current_cert.version,
                    "status": current_cert.status,
                    "scope": _scope_view(current_cert.scope),
                    "issued_at": current_cert.issued_at,
                    "evidence_current": self._certificate_evidence_current(current_cert),
                    "revoked_at": current_cert.revoked_at,
                    "revocation_reason": current_cert.revocation_reason,
                }
                if current_cert is not None
                else None
            ),
            "active_holds": [
                {
                    "hold_id": hold.hold_id,
                    "territory": hold.territory,
                    "media": hold.media,
                    "reason_code": hold.reason_code,
                }
                for hold in self._active_holds_for(cut_id)
            ],
            "current_qc_evidence": (
                {
                    "evidence_id": current_qc.evidence_id,
                    "measured_lufs": current_qc.qc_measured_lufs,
                    "loudness_compliant": current_qc.qc_loudness_compliant,
                    "cue_duration_frames": current_qc.qc_duration_frames,
                    "cue_duration_match": current_qc.qc_cue_duration_match,
                }
                if current_qc is not None
                else None
            ),
            "current_turnaround_evidence": (
                {
                    "evidence_id": current_turnaround.evidence_id,
                    "cast_id": current_turnaround.turnaround_cast_id,
                    "rest_hours": current_turnaround.turnaround_rest_hours,
                    "rest_compliant": current_turnaround.turnaround_rest_compliant,
                }
                if current_turnaround is not None
                else None
            ),
            "scope_checks": [
                {
                    "territory": check["territory"],
                    "media": check["media"],
                    "cleared": check["cleared"],
                    "reason": check["reason"],
                }
                for check in scope_checks
            ],
        }

    # --------------------------------------------------------------------- writes

    @tool
    def record_clearance_evidence(
        self,
        evidence_type: Literal["qc_report", "turnaround_plan"],
        source_system: str,
        source_reference: str,
        production_id: str,
        reel_id: str,
        cut_id: str,
        issued_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        values: Dict[str, Union[str, int, float, bool]],
        supersedes_evidence_id: Optional[str] = None,
    ) -> dict:
        """Ingest an issued FrameProbe QC report or CallSheetOpt turnaround plan as citable evidence.

        Re-derives cue frames as ((hh*3600+mm*60+ss)*24)+ff over the half-open in/out window and
        rest hours from the offset wrap and call instants, refusing self-contradictory values.
        A replacement must cite the current evidence_id of the same QC cut or turnaround call
        sheet and supersedes it, which also supersedes any active unlock that cited it.

        Args:
            evidence_type: qc_report or turnaround_plan.
            source_system: FrameProbe for qc_report, CallSheetOpt for turnaround_plan.
            source_reference: Upstream report or plan identifier re-keyed by the counsel.
            production_id: Must be PROD-2026-NOCTURNE.
            reel_id: Must be REEL-04.
            cut_id: Cut the evidence supports; CUT-R04-V2 for the opening case.
            issued_at: Upstream issue instant with explicit offset, between the opening instant and current_time.
            values: qc_report requires cue_id, cue_in, cue_out, fps and measured_lufs with optional
                duration_frames, duration_seconds, target_lufs and tolerance_lu; turnaround_plan
                requires call_sheet_id, cast_id, wrap_at and call_at with optional rest_hours.
            supersedes_evidence_id: Current evidence_id this record replaces; required when one already exists.

        Returns:
            The stored evidence record with derived qc_duration_frames, qc_duration_seconds,
            qc_loudness_compliant, qc_cue_duration_match, turnaround_rest_hours and
            turnaround_rest_compliant, its evidence_id and status current.
        """
        if evidence_type not in ("qc_report", "turnaround_plan"):
            return _refusal("invalid_evidence_type", "evidence_type must be qc_report or turnaround_plan", "evidence_type")
        expected_system = "FrameProbe" if evidence_type == "qc_report" else "CallSheetOpt"
        if not isinstance(source_system, str) or source_system.strip() != expected_system:
            return _refusal("invalid_source_system", f"source_system must be {expected_system} for {evidence_type}", "source_system")
        if not isinstance(source_reference, str) or not source_reference.strip():
            return _refusal("invalid_source_reference", "source_reference must be a non-empty string", "source_reference")
        if not isinstance(production_id, str) or production_id.strip() != PRODUCTION_ID:
            return _refusal("invalid_production", f"production_id must be {PRODUCTION_ID}", "production_id")
        if not isinstance(reel_id, str) or reel_id.strip() != REEL_ID:
            return _refusal("invalid_reel", f"reel_id must be {REEL_ID}", "reel_id")
        if not isinstance(cut_id, str) or self._cue_for_cut(cut_id) is None:
            return _refusal("unknown_cut", f"cut_id must be a cut with an as-used cue placement such as {CUT_ID}", "cut_id")
        issued_dt = _parse_instant(issued_at)
        if issued_dt is None:
            return _refusal("invalid_issued_at", "issued_at must be an ISO-8601 instant with an explicit offset", "issued_at")
        if issued_dt < self._opening() or issued_dt > self._now():
            return _refusal(
                "issued_at_out_of_range",
                f"issued_at must fall between {OPENING_INSTANT} and current_time {self.config.current_time}",
                "issued_at",
            )
        if not isinstance(values, dict):
            return _refusal("invalid_values", "values must be an object of re-keyed upstream values", "values")

        fields: Dict[str, object] = {
            "evidence_type": evidence_type,
            "source_system": source_system.strip(),
            "source_reference": source_reference.strip(),
            "production_id": production_id.strip(),
            "reel_id": reel_id.strip(),
            "cut_id": cut_id,
            "issued_at": _fmt_instant(issued_dt),
            "supersedes_evidence_id": None,
            "status": "current",
            "qc_cue_id": None,
            "qc_cue_in": None,
            "qc_cue_out": None,
            "qc_fps": None,
            "qc_duration_frames": None,
            "qc_duration_seconds": None,
            "qc_measured_lufs": None,
            "qc_target_lufs": None,
            "qc_tolerance_lu": None,
            "qc_loudness_compliant": None,
            "qc_cue_duration_match": None,
            "turnaround_call_sheet_id": None,
            "turnaround_cast_id": None,
            "turnaround_wrap_at": None,
            "turnaround_call_at": None,
            "turnaround_rest_hours": None,
            "turnaround_rest_compliant": None,
        }

        if evidence_type == "qc_report":
            cue_id = values.get("cue_id")
            if not isinstance(cue_id, str) or not cue_id.strip():
                return _refusal("invalid_values", "values.cue_id must be a non-empty string", "values")
            cue = self.config.cues.get(cue_id.strip())
            if cue is None:
                return _refusal("unknown_cue", f"no cue placement {cue_id} exists; use list_cue_placements", "values")
            if cue.cut_id != cut_id:
                return _refusal("cue_cut_mismatch", f"cue {cue.cue_id} is placed on {cue.cut_id}, not {cut_id}", "values")
            cue_in = values.get("cue_in")
            cue_out = values.get("cue_out")
            in_frames = _parse_timecode(cue_in)
            out_frames = _parse_timecode(cue_out)
            if in_frames is None or out_frames is None:
                return _refusal(
                    "invalid_timecode",
                    "cue_in and cue_out must be non-drop HH:MM:SS:FF at 24 fps (frames 00-23)",
                    "values",
                )
            if out_frames <= in_frames:
                return _refusal("invalid_timecode", "cue_out must follow cue_in under the half-open out-point convention", "values")
            fps = _decimal(values.get("fps"))
            if fps is None or fps != NATIVE_FPS:
                return _refusal("unsupported_frame_rate", "values.fps must be 24.0 for this delivery spec", "values")
            measured = _decimal(values.get("measured_lufs"))
            if measured is None or not measured.is_finite():
                return _refusal("invalid_loudness", "values.measured_lufs must be a finite number", "values")
            if "target_lufs" in values:
                target = _decimal(values.get("target_lufs"))
                if target is None or target != LOUDNESS_TARGET:
                    return _refusal("invalid_target_lufs", "values.target_lufs must be -24.0 for this delivery spec", "values")
            target = LOUDNESS_TARGET
            if "tolerance_lu" in values:
                tolerance = _decimal(values.get("tolerance_lu"))
                if tolerance is None or tolerance != LOUDNESS_TOLERANCE:
                    return _refusal("invalid_tolerance", "values.tolerance_lu must be 1.0 for this delivery spec", "values")
            tolerance = LOUDNESS_TOLERANCE
            frames = out_frames - in_frames
            seconds = Decimal(frames) / NATIVE_FPS
            if "duration_frames" in values:
                supplied_frames = values.get("duration_frames")
                if not _is_int(supplied_frames) or Decimal(int(supplied_frames)) != Decimal(frames):
                    return _refusal(
                        "duration_mismatch",
                        f"values.duration_frames must equal the derived {frames} frames for the stated timecodes",
                        "values",
                    )
            if "duration_seconds" in values:
                supplied_seconds = _decimal(values.get("duration_seconds"))
                if supplied_seconds is None or supplied_seconds != seconds:
                    return _refusal(
                        "duration_mismatch",
                        f"values.duration_seconds must equal the derived {seconds} seconds for the stated timecodes",
                        "values",
                    )
            compliant = (measured - target).copy_abs() <= tolerance
            fields.update(
                {
                    "qc_cue_id": cue.cue_id,
                    "qc_cue_in": str(cue_in),
                    "qc_cue_out": str(cue_out),
                    "qc_fps": float(NATIVE_FPS),
                    "qc_duration_frames": frames,
                    "qc_duration_seconds": float(seconds),
                    "qc_measured_lufs": float(measured),
                    "qc_target_lufs": float(target),
                    "qc_tolerance_lu": float(tolerance),
                    "qc_loudness_compliant": bool(compliant),
                    "qc_cue_duration_match": bool(frames == cue.licensed_duration_frames),
                }
            )
        else:
            call_sheet_id = values.get("call_sheet_id")
            cast_id = values.get("cast_id")
            if not isinstance(call_sheet_id, str) or not call_sheet_id.strip():
                return _refusal("invalid_values", "values.call_sheet_id must be a non-empty string", "values")
            if not isinstance(cast_id, str) or not cast_id.strip():
                return _refusal("invalid_values", "values.cast_id must be a non-empty string", "values")
            wrap_dt = _parse_instant(values.get("wrap_at"))
            call_dt = _parse_instant(values.get("call_at"))
            if wrap_dt is None or call_dt is None:
                return _refusal(
                    "invalid_instants",
                    "values.wrap_at and values.call_at must be ISO-8601 instants with explicit offsets",
                    "values",
                )
            if call_dt <= wrap_dt:
                return _refusal("invalid_instants", "values.call_at must follow values.wrap_at", "values")
            rest_seconds = _exact_seconds(call_dt - wrap_dt)
            rest_hours = rest_seconds / Decimal(3600)
            if "rest_hours" in values:
                supplied_hours = _decimal(values.get("rest_hours"))
                if supplied_hours is None or supplied_hours != rest_hours:
                    return _refusal(
                        "rest_hours_mismatch",
                        f"values.rest_hours must equal the derived {rest_hours} hours between the stated instants",
                        "values",
                    )
            fields.update(
                {
                    "turnaround_call_sheet_id": call_sheet_id.strip(),
                    "turnaround_cast_id": cast_id.strip(),
                    "turnaround_wrap_at": _fmt_instant(wrap_dt),
                    "turnaround_call_at": _fmt_instant(call_dt),
                    "turnaround_rest_hours": float(rest_hours),
                    "turnaround_rest_compliant": bool(rest_seconds >= Decimal(MIN_REST_SECONDS)),
                }
            )

        # exact repeat receipt: type-checked values already, compare the full derived payload
        for existing in sorted(self.config.evidence.values(), key=lambda record: record.evidence_id):
            if (
                existing.source_system == fields["source_system"]
                and existing.source_reference == fields["source_reference"]
                and existing.issued_at == fields["issued_at"]
            ):
                compared = _evidence_view(existing)
                identical = True
                for name, value in fields.items():
                    if name == "supersedes_evidence_id":
                        continue
                    if not _same_value(compared.get(name), value):
                        identical = False
                        break
                if identical:
                    return _evidence_view(existing)
                return _refusal(
                    "conflicting_evidence",
                    f"evidence {existing.evidence_id} already exists for {existing.source_system} {existing.source_reference} at {existing.issued_at} with different values",
                    "values",
                )

        if evidence_type == "qc_report":
            current = self._current_evidence("qc_report", cut_id=cut_id)
        else:
            current = self._current_evidence("turnaround_plan", call_sheet_id=str(fields["turnaround_call_sheet_id"]))
        if current is not None:
            if supersedes_evidence_id is None or not isinstance(supersedes_evidence_id, str):
                return _refusal(
                    "supersession_required",
                    f"{current.evidence_id} is the current record for this subject; set supersedes_evidence_id to replace it",
                    "supersedes_evidence_id",
                )
            if supersedes_evidence_id != current.evidence_id:
                return _refusal(
                    "invalid_supersedes",
                    f"supersedes_evidence_id must name the current record {current.evidence_id}",
                    "supersedes_evidence_id",
                )
            if issued_dt < _sort_key_instant(current.issued_at):
                return _refusal(
                    "invalid_supersedes",
                    f"a replacement must not be issued before {current.issued_at}",
                    "issued_at",
                )
            fields["supersedes_evidence_id"] = current.evidence_id
        else:
            if supersedes_evidence_id is not None:
                return _refusal(
                    "invalid_supersedes",
                    "supersedes_evidence_id must be omitted because no current record exists for this subject",
                    "supersedes_evidence_id",
                )

        prefix = "EVD-QC-" if evidence_type == "qc_report" else "EVD-TA-"
        counter = "evidence_qc_seq" if evidence_type == "qc_report" else "evidence_ta_seq"
        evidence_id = self._allocate(prefix, counter, self.config.evidence)
        record = ClearanceEvidence(evidence_id=evidence_id, **fields)

        if current is not None:
            current.status = "superseded"
            self._supersede_unlocks_citing(current.evidence_id)
        self.config.evidence[evidence_id] = record
        self._refresh_certificate_evidence()
        return _evidence_view(record)

    @tool
    def unlock_mastering_capability(self, cut_id: str, license_id: str, evidence_ids: List[str]) -> dict:
        """Apply the SOP gate that creates the active mastering unlock required before any certificate.

        Requires a verified chain for at least one license grant, exactly one current QC report
        showing the licensed 1,080-frame / 45.0-second cue at 24 fps inside -25.0 to -23.0 LUFS,
        and exactly one current CAST-101 turnaround plan showing rest >= 12.0 hours. Missing,
        superseded or contradictory evidence is refused with no state change.

        Args:
            cut_id: Cut to unlock; CUT-R04-V2.
            license_id: License identifier from search_sync_catalog; SYNC-LIC-2026-091.
            evidence_ids: Exactly one current QC evidence_id and one current CAST-101 turnaround evidence_id
                from list_clearance_evidence.

        Returns:
            The unlock record with unlock_id, cut_id, license_id, scope, evidence_ids, status active and
            created_at; pass unlock_id to grant_release_certificate.
        """
        cue = self._cue_for_cut(cut_id)
        if cue is None:
            return _refusal("unknown_cut", f"no cue placement exists for cut {cut_id}; use list_cue_placements", "cut_id")
        license_row = self.config.licenses.get(license_id)
        if license_row is None:
            return _refusal("unknown_license", f"no license {license_id} exists; use search_sync_catalog", "license_id")
        if cue.license_id != license_id:
            return _refusal("license_cue_mismatch", f"cue {cue.cue_id} is covered by {cue.license_id}, not {license_id}", "license_id")
        if license_row.status != "executed":
            return _refusal("license_not_executed", f"license {license_id} is {license_row.status}; only an executed license can be unlocked", "license_id")
        if not self._in_term(license_row):
            return _refusal("license_expired", f"license {license_id} is out of term at {self.config.current_time}", "license_id")
        if not isinstance(evidence_ids, list) or not evidence_ids:
            return _refusal("invalid_evidence_set", "evidence_ids must list exactly one qc_report and one turnaround_plan", "evidence_ids")
        if any(not isinstance(item, str) for item in evidence_ids):
            return _refusal("invalid_evidence_set", "evidence_ids must be strings", "evidence_ids")
        if len(set(evidence_ids)) != len(evidence_ids):
            return _refusal("invalid_evidence_set", "evidence_ids must not repeat an identifier", "evidence_ids")
        records: List[ClearanceEvidence] = []
        for evidence_id in evidence_ids:
            record = self.config.evidence.get(evidence_id)
            if record is None:
                return _refusal("unknown_evidence", f"no evidence {evidence_id} exists; use list_clearance_evidence", "evidence_ids")
            records.append(record)
        qc_rows = [record for record in records if record.evidence_type == "qc_report"]
        turnaround_rows = [record for record in records if record.evidence_type == "turnaround_plan"]
        if len(qc_rows) != 1 or len(turnaround_rows) != 1:
            return _refusal(
                "invalid_evidence_set",
                "evidence_ids must contain exactly one qc_report and exactly one turnaround_plan",
                "evidence_ids",
            )
        qc = qc_rows[0]
        turnaround = turnaround_rows[0]
        if qc.status != "current":
            return _refusal("evidence_superseded", f"QC evidence {qc.evidence_id} is superseded; record or cite the current report", "evidence_ids")
        if qc.cut_id != cut_id:
            return _refusal("evidence_subject_mismatch", f"QC evidence {qc.evidence_id} covers {qc.cut_id}, not {cut_id}", "evidence_ids")
        if qc.qc_duration_frames is None or qc.qc_duration_frames != cue.licensed_duration_frames:
            return _refusal(
                "cue_duration_mismatch",
                f"QC evidence reports {qc.qc_duration_frames} frames but the licence covers {cue.licensed_duration_frames}",
                "evidence_ids",
            )
        qc_target = _decimal(qc.qc_target_lufs)
        qc_tolerance = _decimal(qc.qc_tolerance_lu)
        qc_measured = _decimal(qc.qc_measured_lufs)
        if qc_target is None or qc_tolerance is None or qc_measured is None:
            return _refusal("loudness_out_of_band", "QC evidence does not carry a measurable loudness reading", "evidence_ids")
        if qc_target != LOUDNESS_TARGET or qc_tolerance != LOUDNESS_TOLERANCE:
            return _refusal("loudness_out_of_band", "QC evidence target and tolerance do not match the -24.0 LUFS +/- 1.0 LU delivery spec", "evidence_ids")
        if (qc_measured - qc_target).copy_abs() > qc_tolerance:
            return _refusal(
                "loudness_out_of_band",
                f"QC evidence measures {float(qc_measured)} LUFS, outside the -25.0 to -23.0 LUFS band",
                "evidence_ids",
            )
        if turnaround.status != "current":
            return _refusal("evidence_superseded", f"turnaround evidence {turnaround.evidence_id} is superseded", "evidence_ids")
        if turnaround.cut_id != cut_id:
            return _refusal("evidence_subject_mismatch", f"turnaround evidence {turnaround.evidence_id} covers {turnaround.cut_id}, not {cut_id}", "evidence_ids")
        if turnaround.turnaround_cast_id != REQUIRED_CAST_ID:
            return _refusal("turnaround_cast_mismatch", f"turnaround evidence must cover {REQUIRED_CAST_ID}", "evidence_ids")
        wrap_dt = _parse_instant(turnaround.turnaround_wrap_at)
        call_dt = _parse_instant(turnaround.turnaround_call_at)
        if wrap_dt is None or call_dt is None or call_dt <= wrap_dt:
            return _refusal("turnaround_evidence_invalid", "turnaround evidence does not carry a usable wrap and call instant", "evidence_ids")
        rest_seconds = _exact_seconds(call_dt - wrap_dt)
        if rest_seconds < Decimal(MIN_REST_SECONDS):
            return _refusal(
                "turnaround_violation",
                f"turnaround evidence shows {float(rest_seconds / Decimal(3600))} hours rest, below the 12.0-hour minimum",
                "evidence_ids",
            )
        scope_pairs: List[Tuple[str, str]] = []
        for grant in license_row.grants:
            status, _gap, _links = self._chain_verdict(license_row, grant.territory, grant.media)
            if status == "verified":
                pair = (grant.territory, grant.media)
                if pair not in scope_pairs:
                    scope_pairs.append(pair)
        if not scope_pairs:
            return _refusal("chain_not_verified", f"no grant on {license_id} passed chain-of-title verification", "license_id")
        ordered_evidence = sorted(evidence_ids)
        for unlock in sorted(self.config.unlocks.values(), key=lambda item: item.unlock_id):
            if (
                unlock.status == "active"
                and unlock.cut_id == cut_id
                and unlock.license_id == license_id
                and sorted(unlock.evidence_ids) == ordered_evidence
                and [(grant.territory, grant.media) for grant in unlock.scope] == scope_pairs
            ):
                return _unlock_view(unlock)
        unlock_id = self._allocate("UNL-", "unlock_seq", self.config.unlocks)
        for unlock in self.config.unlocks.values():
            if unlock.status == "active" and unlock.cut_id == cut_id and unlock.license_id == license_id:
                unlock.status = "superseded"
                unlock.superseded_by_unlock_id = unlock_id
        new_unlock = MasteringUnlock(
            unlock_id=unlock_id,
            cut_id=cut_id,
            license_id=license_id,
            scope=[Grant(territory=pair[0], media=pair[1]) for pair in scope_pairs],
            evidence_ids=ordered_evidence,
            status="active",
            created_at=self.config.current_time,
            superseded_by_unlock_id=None,
        )
        self.config.unlocks[unlock_id] = new_unlock
        self._refresh_certificate_evidence()
        return _unlock_view(new_unlock)

    @tool
    def grant_release_certificate(self, cut_id: str, unlock_id: str, scope: List[Dict[str, str]]) -> dict:
        """Issue the first citable release certificate for a cut, only after an active mastering unlock exists.

        The requested territory and media scope must be inside the active unlock scope and must
        not be covered by an active distribution hold. A current non-revoked certificate blocks a
        second grant, which must go through amend_release_certificate; nothing is written on refusal.

        Args:
            cut_id: Cut to certify; CUT-R04-V2.
            unlock_id: Active unlock identifier returned by unlock_mastering_capability.
            scope: Non-empty array of {territory, media} grants; territory is NorthAmerica or EU and
                media is theatrical or streaming.

        Returns:
            The certificate record with certificate_id, cut_id, license_id, unlock_id, scope, status
            granted, version, issued_at and evidence_current, readable by downstream DCP staging.
        """
        pairs, error = self._normalize_scope(scope)
        if error is not None:
            return error
        unlock = self.config.unlocks.get(unlock_id)
        if unlock is None:
            return _refusal("unknown_unlock", f"no unlock {unlock_id} exists; call unlock_mastering_capability first", "unlock_id")
        if unlock.status != "active":
            return _refusal("unlock_not_active", f"unlock {unlock_id} is {unlock.status}; re-run unlock_mastering_capability", "unlock_id")
        if unlock.cut_id != cut_id:
            return _refusal("unlock_cut_mismatch", f"unlock {unlock_id} covers {unlock.cut_id}, not {cut_id}", "unlock_id")
        license_row = self.config.licenses.get(unlock.license_id)
        if license_row is None:
            return _refusal("unknown_license", f"no license {unlock.license_id} exists", "unlock_id")
        if license_row.status != "executed" or not self._in_term(license_row):
            return _refusal("license_not_executable", f"license {license_row.license_id} is not executed and in term", "unlock_id")
        unlocked = [(grant.territory, grant.media) for grant in unlock.scope]
        missing = [pair for pair in pairs if pair not in unlocked]
        if missing:
            return _refusal(
                "scope_not_unlocked",
                f"requested {missing[0][0]} {missing[0][1]} is outside the active unlock scope; a fresh unlock is required",
                "scope",
            )
        for pair in pairs:
            hold = self._hold_covering(cut_id, pair[0], pair[1])
            if hold is not None:
                return _refusal(
                    "distribution_hold_active",
                    f"hold {hold.hold_id} blocks {pair[0]} {pair[1]} until it is released",
                    "scope",
                )
        current = self._current_certificate(cut_id)
        supersedes: Optional[str] = None
        version = 1
        if current is not None:
            if current.status != "revoked":
                return _refusal(
                    "certificate_exists",
                    f"certificate {current.certificate_id} is current for {cut_id}; use amend_release_certificate",
                    "cut_id",
                )
            supersedes = current.certificate_id
            version = max([cert.version for cert in self.config.certificates.values() if cert.cut_id == cut_id], default=0) + 1
        certificate_id = self._allocate("CERT-", "certificate_seq", self.config.certificates)
        certificate = ReleaseCertificate(
            certificate_id=certificate_id,
            cut_id=cut_id,
            license_id=unlock.license_id,
            unlock_id=unlock_id,
            scope=[Grant(territory=pair[0], media=pair[1]) for pair in pairs],
            status="granted",
            version=version,
            supersedes_certificate_id=supersedes,
            superseded_by_certificate_id=None,
            issued_at=self.config.current_time,
            evidence_current=True,
            revoked_at=None,
            revocation_reason=None,
            amendment_reason=None,
        )
        if supersedes is not None:
            self.config.certificates[supersedes].superseded_by_certificate_id = certificate_id
        self.config.certificates[certificate_id] = certificate
        self._refresh_certificate_evidence()
        return self._certificate_view(certificate)

    @tool
    def amend_release_certificate(
        self,
        certificate_id: str,
        scope: List[Dict[str, str]],
        reason_code: Literal[
            "scope_narrowing",
            "scope_expansion",
            "territory_request",
            "cue_change",
            "evidence_refresh",
            "correction",
        ],
        unlock_id: Optional[str] = None,
    ) -> dict:
        """Create a new certificate version that supersedes the current one, preserving the prior version.

        Narrowing the scope is allowed without a new unlock. Adding scope requires an active unlock
        whose scope contains the new scope and is blocked by any active hold on an added pair, so EU
        theatrical needs executed RDR-EU-19 plus a fresh unlock. Equal scope needs a different active
        unlock_id as an evidence refresh. Revoked or superseded certificates cannot be amended.

        Args:
            certificate_id: Current certificate identifier from grant_release_certificate, list_release_certificates
                or read_release_status.
            scope: New non-empty array of {territory, media} grants.
            reason_code: scope_narrowing, scope_expansion, territory_request, cue_change, evidence_refresh or correction.
            unlock_id: Active unlock identifier for an expansion or evidence refresh; optional for narrowing.

        Returns:
            The new certificate record with a higher version, status amended, supersedes_certificate_id set
            and recalculated evidence_current; the prior version stays readable.
        """
        pairs, error = self._normalize_scope(scope)
        if error is not None:
            return error
        if reason_code not in SUPERSESSION_REASONS:
            return _refusal(
                "invalid_reason_code",
                "reason_code must be scope_narrowing, scope_expansion, territory_request, cue_change, evidence_refresh or correction",
                "reason_code",
            )
        cert = self.config.certificates.get(certificate_id)
        if cert is None:
            return _refusal("unknown_certificate", f"no certificate {certificate_id} exists; use list_release_certificates", "certificate_id")
        if cert.status == "revoked":
            return _refusal("certificate_revoked", f"certificate {certificate_id} is revoked; grant a new certificate instead", "certificate_id")
        if cert.superseded_by_certificate_id is not None:
            return _refusal("certificate_not_current", f"certificate {certificate_id} was superseded by {cert.superseded_by_certificate_id}", "certificate_id")
        current_pairs = [(grant.territory, grant.media) for grant in cert.scope]
        added = [pair for pair in pairs if pair not in current_pairs]
        narrowing = len(pairs) < len(current_pairs) and all(pair in current_pairs for pair in pairs)
        same = set(pairs) == set(current_pairs)
        chosen_id = unlock_id if unlock_id is not None else cert.unlock_id
        chosen = self.config.unlocks.get(chosen_id)
        if unlock_id is not None:
            if not isinstance(unlock_id, str):
                return _refusal("invalid_unlock", "unlock_id must be a string", "unlock_id")
            if chosen is None:
                return _refusal("unknown_unlock", f"no unlock {unlock_id} exists", "unlock_id")
            if chosen.status != "active":
                return _refusal("unlock_not_active", f"unlock {unlock_id} is {chosen.status}; re-run unlock_mastering_capability", "unlock_id")
            if chosen.cut_id != cert.cut_id:
                return _refusal("unlock_cut_mismatch", f"unlock {unlock_id} covers {chosen.cut_id}, not {cert.cut_id}", "unlock_id")
            unlocked = [(grant.territory, grant.media) for grant in chosen.scope]
            outside = [pair for pair in pairs if pair not in unlocked]
            if outside:
                return _refusal(
                    "scope_not_unlocked",
                    f"requested {outside[0][0]} {outside[0][1]} is outside unlock {chosen_id}",
                    "scope",
                )
            if same and chosen_id == cert.unlock_id:
                return _refusal(
                    "invalid_amendment",
                    "equal scope requires a different active unlock_id so the amendment is a genuine evidence refresh",
                    "unlock_id",
                )
        else:
            if not narrowing:
                return _refusal(
                    "unlock_required",
                    "equal or expanded scope requires an active unlock_id; only a strict narrowing needs no unlock",
                    "unlock_id",
                )
        if added:
            active = chosen if (chosen is not None and chosen.status == "active") else None
            if active is None:
                return _refusal("unlock_not_active", "adding scope requires an active mastering unlock", "unlock_id")
            unlocked = [(grant.territory, grant.media) for grant in active.scope]
            outside = [pair for pair in pairs if pair not in unlocked]
            if outside:
                return _refusal(
                    "scope_not_unlocked",
                    f"requested {outside[0][0]} {outside[0][1]} is outside unlock {active.unlock_id}",
                    "scope",
                )
            for pair in added:
                hold = self._hold_covering(cert.cut_id, pair[0], pair[1])
                if hold is not None:
                    return _refusal(
                        "distribution_hold_active",
                        f"hold {hold.hold_id} blocks adding {pair[0]} {pair[1]} until it is released",
                        "scope",
                    )
        new_id = self._allocate("CERT-", "certificate_seq", self.config.certificates)
        amended = ReleaseCertificate(
            certificate_id=new_id,
            cut_id=cert.cut_id,
            license_id=chosen.license_id if chosen is not None else cert.license_id,
            unlock_id=chosen_id,
            scope=[Grant(territory=pair[0], media=pair[1]) for pair in pairs],
            status="amended",
            version=cert.version + 1,
            supersedes_certificate_id=cert.certificate_id,
            superseded_by_certificate_id=None,
            issued_at=self.config.current_time,
            evidence_current=True,
            revoked_at=None,
            revocation_reason=None,
            amendment_reason=reason_code,
        )
        cert.superseded_by_certificate_id = new_id
        self.config.certificates[new_id] = amended
        self._refresh_certificate_evidence()
        return self._certificate_view(amended)

    @tool
    def revoke_release_certificate(
        self,
        certificate_id: str,
        reason_code: Literal["rights_withdrawn", "cue_duration_mismatch", "evidence_stale", "distribution_hold", "correction"],
    ) -> dict:
        """Terminally revoke the current certificate while preserving its audit record.

        Downstream staging reads the revoked status and must not treat the certificate as standing
        clearance. Revoking an already revoked certificate returns it unchanged; a superseded
        certificate is refused. Revocation does not place a hold or revoke the unlock.

        Args:
            certificate_id: Current certificate identifier from grant_release_certificate, list_release_certificates
                or read_release_status.
            reason_code: rights_withdrawn, cue_duration_mismatch, evidence_stale, distribution_hold or correction.

        Returns:
            The certificate record with status revoked, revoked_at, revocation_reason and its preserved
            scope and version history.
        """
        if reason_code not in REVOCATION_REASONS:
            return _refusal(
                "invalid_reason_code",
                "reason_code must be rights_withdrawn, cue_duration_mismatch, evidence_stale, distribution_hold or correction",
                "reason_code",
            )
        cert = self.config.certificates.get(certificate_id)
        if cert is None:
            return _refusal("unknown_certificate", f"no certificate {certificate_id} exists; use list_release_certificates", "certificate_id")
        if cert.status == "revoked":
            return self._certificate_view(cert)
        if cert.superseded_by_certificate_id is not None:
            return _refusal("certificate_not_current", f"certificate {certificate_id} was superseded by {cert.superseded_by_certificate_id}", "certificate_id")
        cert.status = "revoked"
        cert.revoked_at = self.config.current_time
        cert.revocation_reason = reason_code
        self._refresh_certificate_evidence()
        return self._certificate_view(cert)

    @tool
    def place_distribution_hold(
        self,
        cut_id: str,
        territory: Literal["NorthAmerica", "EU"],
        media: Literal["theatrical", "streaming", "all"],
        reason_code: Literal["rider_not_executed", "cue_duration_mismatch", "certificate_revoked", "qc_unresolved"],
        certificate_id: Optional[str] = None,
    ) -> dict:
        """Create an observable territory and media block on a cut for the alternate path.

        An active hold blocks check_territory_clearance, grant_release_certificate and any amendment
        that adds the covered scope, and is readable by downstream staging. certificate_id is required
        for reason_code certificate_revoked and must then name a revoked certificate for the same cut.
        An identical active hold returns the existing record.

        Args:
            cut_id: Cut to block; CUT-R04-V2.
            territory: Blocked territory (NorthAmerica or EU).
            media: Blocked media (theatrical, streaming or all).
            reason_code: rider_not_executed, cue_duration_mismatch, certificate_revoked or qc_unresolved.
            certificate_id: Related certificate identifier; required when the reason is certificate_revoked.

        Returns:
            The hold record with hold_id, cut_id, territory, media, reason_code, certificate_id, status
            active, placed_at and null release fields.
        """
        if territory not in TERRITORIES:
            return _refusal("invalid_territory", "territory must be NorthAmerica or EU", "territory")
        if media not in ("theatrical", "streaming", "all"):
            return _refusal("invalid_media", "media must be theatrical, streaming or all", "media")
        if reason_code not in HOLD_REASONS:
            return _refusal("invalid_reason_code", "reason_code must be rider_not_executed, cue_duration_mismatch, certificate_revoked or qc_unresolved", "reason_code")
        if self._cue_for_cut(cut_id) is None:
            return _refusal("unknown_cut", f"no cue placement exists for cut {cut_id}; use list_cue_placements", "cut_id")
        related: Optional[str] = None
        if certificate_id is not None:
            if not isinstance(certificate_id, str):
                return _refusal("invalid_certificate", "certificate_id must be a string", "certificate_id")
            cert = self.config.certificates.get(certificate_id)
            if cert is None or cert.cut_id != cut_id:
                return _refusal("unknown_certificate", f"no certificate {certificate_id} exists for {cut_id}", "certificate_id")
            if reason_code == "certificate_revoked" and cert.status != "revoked":
                return _refusal(
                    "certificate_not_revoked",
                    f"certificate {certificate_id} is {cert.status}; a certificate_revoked hold needs a revoked certificate",
                    "certificate_id",
                )
            related = cert.certificate_id
        elif reason_code == "certificate_revoked":
            return _refusal("certificate_required", "certificate_id is required when reason_code is certificate_revoked", "certificate_id")
        for hold in self._active_holds_for(cut_id):
            if (
                hold.territory == territory
                and hold.media == media
                and hold.reason_code == reason_code
                and hold.certificate_id == related
            ):
                return _hold_view(hold)
        hold_id = self._allocate("HOLD-", "hold_seq", self.config.holds)
        hold = DistributionHold(
            hold_id=hold_id,
            cut_id=cut_id,
            territory=territory,
            media=media,
            reason_code=reason_code,
            certificate_id=related,
            status="active",
            placed_at=self.config.current_time,
            released_at=None,
            release_reason=None,
        )
        self.config.holds[hold_id] = hold
        return _hold_view(hold)

    @tool
    def release_distribution_hold(
        self,
        hold_id: str,
        release_reason: Literal["rider_executed", "cue_restored", "certificate_reissued", "qc_resolved"],
    ) -> dict:
        """Release an active hold only after its stated cause is legitimately cleared.

        The release reason must match the hold cause, and the cause is re-checked: an executed
        RDR-EU-19 plus the license grant for the covered media, current QC evidence matching the
        licensed cue duration, or a current covering certificate on current evidence. A mismatch
        or uncleared cause is refused with no state change; released holds stay readable.

        Args:
            hold_id: Active hold identifier from place_distribution_hold, list_distribution_holds or read_release_status.
            release_reason: rider_executed, cue_restored, certificate_reissued or qc_resolved.

        Returns:
            The hold record with status released, released_at and release_reason.
        """
        hold = self.config.holds.get(hold_id)
        if hold is None:
            return _refusal("unknown_hold", f"no hold {hold_id} exists; use list_distribution_holds", "hold_id")
        if hold.status != "active":
            return _refusal("hold_not_active", f"hold {hold_id} is already {hold.status}", "hold_id")
        expected = RELEASE_REASON_FOR[hold.reason_code]
        if release_reason != expected:
            return _refusal(
                "release_reason_mismatch",
                f"hold {hold_id} has reason {hold.reason_code}; release_reason must be {expected}",
                "release_reason",
            )
        cue = self._cue_for_cut(hold.cut_id)
        if cue is None:
            return _refusal("unknown_cut", f"no cue placement exists for cut {hold.cut_id}", "hold_id")
        license_row = self.config.licenses.get(cue.license_id)
        covered_media = ["theatrical", "streaming"] if hold.media == "all" else [hold.media]
        cleared = False
        if hold.reason_code == "rider_not_executed":
            rider = self.config.chain_documents.get(RIDER_ID)
            rider_ok = rider is not None and rider.execution_status == "executed" and rider.executed_at is not None
            grants_ok = license_row is not None and all(
                any(grant.territory == hold.territory and grant.media == medium for grant in license_row.grants)
                for medium in covered_media
            )
            cleared = bool(rider_ok and grants_ok) if hold.territory == "EU" else bool(grants_ok)
        elif hold.reason_code == "cue_duration_mismatch":
            current_qc = self._current_evidence("qc_report", cut_id=hold.cut_id)
            cleared = (
                current_qc is not None
                and bool(current_qc.qc_cue_duration_match)
                and current_qc.qc_duration_frames == cue.licensed_duration_frames
            )
        elif hold.reason_code == "certificate_revoked":
            current_cert = self._current_certificate(hold.cut_id)
            if current_cert is not None and current_cert.status in ("granted", "amended") and self._certificate_evidence_current(current_cert):
                granted = [(grant.territory, grant.media) for grant in current_cert.scope]
                cleared = all((hold.territory, medium) in granted for medium in covered_media)
        elif hold.reason_code == "qc_unresolved":
            current_qc = self._current_evidence("qc_report", cut_id=hold.cut_id)
            cleared = (
                current_qc is not None
                and bool(current_qc.qc_loudness_compliant)
                and bool(current_qc.qc_cue_duration_match)
            )
        if not cleared:
            return _refusal(
                "hold_cause_not_cleared",
                f"the cause {hold.reason_code} is not cleared yet for {hold.territory} {hold.media}; resolve it before releasing {hold_id}",
                "hold_id",
            )
        hold.status = "released"
        hold.released_at = self.config.current_time
        hold.release_reason = release_reason
        return _hold_view(hold)

    @tool
    def execute_license_rider(
        self,
        rider_id: str,
        executed_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
    ) -> dict:
        """Record the execution of referenced rider RDR-EU-19 and add its EU theatrical grant to the license.

        The execution instant must fall between the opening instant and current_time. This does not
        unlock mastering, issue a certificate or release a hold: a fresh unlock and a certificate
        amendment are still required before EU theatrical may be granted. An already executed rider
        is returned unchanged.

        Args:
            rider_id: Rider document identifier; only RDR-EU-19 is defined.
            executed_at: Rider execution instant with explicit offset, between the opening instant and current_time.

        Returns:
            Dict with rider_id, license_id, execution_status executed, executed_at and license_grants
            (the full territory and media list after the rider grant is appended).
        """
        if not isinstance(rider_id, str) or rider_id.strip() != RIDER_ID:
            return _refusal("unknown_rider", f"only {RIDER_ID} is defined", "rider_id")
        document = self.config.chain_documents.get(RIDER_ID)
        if document is None:
            return _refusal("unknown_rider", f"no rider document {RIDER_ID} exists", "rider_id")
        license_row = self.config.licenses.get(document.license_id)
        if license_row is None:
            return _refusal("unknown_license", f"no license {document.license_id} exists", "rider_id")
        executed_dt = _parse_instant(executed_at)
        if executed_dt is None:
            return _refusal("invalid_executed_at", "executed_at must be an ISO-8601 instant with an explicit offset", "executed_at")
        if document.execution_status == "executed":
            return {
                "rider_id": document.document_id,
                "license_id": license_row.license_id,
                "execution_status": "executed",
                "executed_at": document.executed_at,
                "license_grants": _scope_view(license_row.grants),
            }
        if executed_dt < self._opening() or executed_dt > self._now():
            return _refusal(
                "executed_at_out_of_range",
                f"executed_at must fall between {OPENING_INSTANT} and current_time {self.config.current_time}",
                "executed_at",
            )
        document.execution_status = "executed"
        document.executed_at = _fmt_instant(executed_dt)
        for grant in document.grants:
            if not any(existing.territory == grant.territory and existing.media == grant.media for existing in license_row.grants):
                license_row.grants.append(Grant(territory=grant.territory, media=grant.media))
        return {
            "rider_id": document.document_id,
            "license_id": license_row.license_id,
            "execution_status": "executed",
            "executed_at": document.executed_at,
            "license_grants": _scope_view(license_row.grants),
        }


DATABASE_SCHEMA = [
    Grant,
    SyncLicense,
    MusicCue,
    ChainOfTitleDocument,
    ClearanceEvidence,
    MasteringUnlock,
    ReleaseCertificate,
    DistributionHold,
    ClearanceGateState,
]

TOOL_CLASS = ClearanceGate
