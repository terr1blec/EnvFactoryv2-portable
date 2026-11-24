"""PiedmontStructural — structural review desk for the Athens Solarize 2026 program.

State module (Pydantic v2) plus the environment/tool class.  All state lives in
``self.config`` (a ``MainModel`` instance) so ``model_dump()`` captures it fully.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Dict, List, Literal, Optional, Tuple

from pydantic import BaseModel, Field
from src.utils.decorator import tool


# ---------------------------------------------------------------------------
# Constants / helpers
# ---------------------------------------------------------------------------

REQUEST_STATUS = Literal["SUBMITTED", "WITHDRAWN"]
BUILDING_TYPE = Literal["COMMERCIAL_LOW_RISE", "RESIDENTIAL", "MIXED_USE"]
ROOF_MATERIAL = Literal["STANDING_SEAM_METAL", "ASPHALT_SHINGLE", "TPO_MEMBRANE", "OTHER"]
ATTACHMENT_METHOD = Literal["CLAMP_TO_STANDING_SEAM", "BALLASTED", "PENETRATING", "RACKED"]
FRAMING_RESULT = Literal["ADEQUATE", "REINFORCEMENT_REQUIRED", "NOT_ASSESSABLE"]
REVIEW_STATUS = Literal["ACCEPTED", "REINFORCEMENT_REQUIRED", "REJECTED", "WITHDRAWN"]
RECIPIENT = Literal["AthensSolarWorks", "ClarkeCountyBuilding"]

RECIPIENTS: List[str] = ["AthensSolarWorks", "ClarkeCountyBuilding"]
WIRE_KEYS: List[str] = [
    "project_id",
    "site_id",
    "review_id",
    "review_version",
    "supersedes_version",
    "status",
    "request_id",
    "request_version",
    "roof_framing_result",
    "max_allowed_dead_load_psf",
    "required_reinforcement",
    "conditions",
    "reviewed_at",
    "engineer_license",
    "expires_on",
]

EASTERN = "America/New_York"
# America/New_York daylight-saving transitions: 2nd Sunday in March 07:00 UTC,
# 1st Sunday in November 06:00 UTC (valid for 2007-2037).
_UTC = timezone.utc


def _err(code: str, message: str, field: Optional[str] = None) -> dict:
    body = {"code": code, "message": message}
    if field is not None:
        body["field"] = field
    return {"error": body}


def _parse_ts(value: object) -> Optional[datetime]:
    """Parse an ISO-8601 timestamp into an aware UTC datetime; None if invalid."""
    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return None
    return parsed.astimezone(_UTC)


def _parse_date(value: object) -> Optional[date]:
    if not isinstance(value, str):
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        return None


def _ny_offset(dt_utc: datetime) -> timedelta:
    """UTC offset for America/New_York at a given UTC instant."""
    year = dt_utc.year
    # second Sunday in March
    march1 = datetime(year, 3, 1, tzinfo=_UTC)
    first_sunday_march = march1 + timedelta(days=(6 - march1.weekday()) % 7)
    dst_start = (first_sunday_march + timedelta(days=7)).replace(hour=7)
    # first Sunday in November
    nov1 = datetime(year, 11, 1, tzinfo=_UTC)
    first_sunday_nov = nov1 + timedelta(days=(6 - nov1.weekday()) % 7)
    dst_end = first_sunday_nov.replace(hour=6)
    if dst_start <= dt_utc < dst_end:
        return timedelta(hours=-4)
    return timedelta(hours=-5)


def _ny_date(dt_utc: datetime) -> date:
    return (dt_utc + _ny_offset(dt_utc)).date()


def _timestamp_for(value: object) -> Optional[str]:
    """Normalized ISO-8601 UTC representation without microseconds, or None."""
    parsed = _parse_ts(value)
    if parsed is None:
        return None
    parsed = parsed.replace(microsecond=0)
    return parsed.strftime("%Y-%m-%dT%H:%M:%SZ")


def _valid_finite(value: object) -> bool:
    if isinstance(value, bool):
        return False
    if not isinstance(value, (int, float)):
        return False
    try:
        f = float(value)
    except (TypeError, ValueError):
        return False
    return f == f and f not in (float("inf"), float("-inf"))


def _is_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


# ---------------------------------------------------------------------------
# Pydantic models
# ---------------------------------------------------------------------------


class StructuralReviewRequest(BaseModel):
    """Immutable peer-owned snapshot of one version of the contractor's request."""

    project_id: str = Field(description="Business project, e.g. SOL-2026-0042.")
    request_id: str = Field(description="Request document identity, e.g. SRR-2026-0017.")
    request_version: int = Field(ge=1, description="Per-document version, starting at 1.")
    supersedes_version: Optional[int] = Field(
        default=None, description="Prior request_version, null only on version 1."
    )
    status: REQUEST_STATUS = Field(description="SUBMITTED or WITHDRAWN as sent.")
    site_id: str = Field(description="Site key, e.g. SITE-ATH-118.")
    site_address: str = Field(description="Street address exactly as sent.")
    building_type: BUILDING_TYPE = Field(description="Building type as sent.")
    roof_material: ROOF_MATERIAL = Field(description="Roof material as sent.")
    roof_age_years: int = Field(ge=0, description="Existing roof age in whole years.")
    array_area_sqft: float = Field(gt=0, description="Array footprint in square feet.")
    module_count: int = Field(ge=1, description="Number of modules.")
    module_model: str = Field(description="Module model string as sent.")
    dead_load_psf: float = Field(gt=0, description="Added dead load to assess, lb/ft^2.")
    attachment_method: ATTACHMENT_METHOD = Field(description="Attachment method as sent.")
    requested_review_due: Optional[str] = Field(
        default=None, description="Requested due date YYYY-MM-DD, or null."
    )
    submitted_at: str = Field(description="ISO 8601 UTC instant of submission, verbatim.")
    notes: Optional[str] = Field(default=None, description="Producer note, or null.")


class RoofFramingAssessment(BaseModel):
    """Local, off-wire evidence behind a review letter."""

    assessment_id: str = Field(description="Local assessment identity, e.g. RFA-2026-0003.")
    request_id: str = Field(description="Request document assessed.")
    request_version: int = Field(ge=1, description="Exact request version assessed.")
    code_basis: str = Field(description="Codes and standards applied.")
    basic_wind_speed_mph: int = Field(ge=1, description="Basic wind speed in mph.")
    existing_capacity_psf: Optional[float] = Field(
        default=None, description="Assessed allowable added dead load, lb/ft^2, or null."
    )
    assessed_at: str = Field(description="ISO 8601 UTC instant the assessment completed.")


class StructuralReview(BaseModel):
    """One immutable, sealed, versioned structural review letter."""

    project_id: str = Field(description="Copied from the cited request version.")
    site_id: str = Field(description="Copied from the cited request version.")
    review_id: str = Field(description="Review document identity, e.g. STR-2026-0021.")
    review_version: int = Field(ge=1, description="Own version sequence, starting at 1.")
    supersedes_version: Optional[int] = Field(
        default=None, description="Prior review_version, null only on version 1."
    )
    status: REVIEW_STATUS = Field(description="ACCEPTED, REINFORCEMENT_REQUIRED, REJECTED or WITHDRAWN.")
    request_id: str = Field(description="Reviewed request document.")
    request_version: int = Field(ge=1, description="Exact reviewed request version.")
    roof_framing_result: FRAMING_RESULT = Field(description="Roof framing assessment result.")
    max_allowed_dead_load_psf: Optional[float] = Field(
        default=None, description="Assessed allowable added dead load, lb/ft^2, or null."
    )
    required_reinforcement: Optional[str] = Field(
        default=None, description="Required reinforcement, or null."
    )
    conditions: Optional[str] = Field(default=None, description="Advisory limitations or findings.")
    reviewed_at: str = Field(description="ISO 8601 UTC instant the opinion takes effect.")
    engineer_license: str = Field(description="Sealing engineer's program license identifier.")
    expires_on: Optional[str] = Field(default=None, description="Stance lapse date YYYY-MM-DD, or null.")
    assessment_id: Optional[str] = Field(
        default=None, description="Local provenance link to the cited assessment."
    )


class ReviewTransmission(BaseModel):
    """Local per-recipient delivery record for one review version."""

    review_id: str = Field(description="Review document transmitted.")
    review_version: int = Field(ge=1, description="Exact version transmitted.")
    recipient: RECIPIENT = Field(description="AthensSolarWorks or ClarkeCountyBuilding.")
    sent_at: str = Field(description="ISO 8601 UTC instant of the first transmission.")
    retransmission_count: int = Field(ge=0, description="Additional sends after the first.")


class FirmProfile(BaseModel):
    """Seeded firm identity, sealing license and review numbering state."""

    firm_id: str = Field(default="PS-GA-0031", description="Firm key.")
    firm_name: str = Field(default="Piedmont Structural Engineering", description="Firm name.")
    engineer_license: str = Field(default="GA-PE-041827", description="Program license identifier.")
    discipline: str = Field(default="structural", description="Engineering discipline.")
    review_sequence: int = Field(default=20, ge=0, description="Last used 2026 review number.")
    assessment_sequence: int = Field(default=0, ge=0, description="Last used assessment number.")


def _opening_requests() -> Dict[str, StructuralReviewRequest]:
    """The one request version PiedmontStructural holds at the shared opening."""
    row = StructuralReviewRequest(
        project_id="SOL-2026-0042",
        request_id="SRR-2026-0017",
        request_version=1,
        supersedes_version=None,
        status="SUBMITTED",
        site_id="SITE-ATH-118",
        site_address="118 Holly Hill Drive, Athens, GA 30605",
        building_type="COMMERCIAL_LOW_RISE",
        roof_material="STANDING_SEAM_METAL",
        roof_age_years=8,
        array_area_sqft=6120.0,
        module_count=156,
        module_model="REC405AA Pure-R",
        dead_load_psf=3.2,
        attachment_method="CLAMP_TO_STANDING_SEAM",
        requested_review_due="2026-05-18",
        submitted_at="2026-05-04T13:00:00Z",
        notes=(
            "Review 3.2 psf dead load on existing standing-seam roof; "
            "framing drawings in local project file."
        ),
    )
    return {"SRR-2026-0017#1": row}


class MainModel(BaseModel):
    """Complete environment state."""

    current_time: str = Field(
        default="2026-05-04T13:00:00+00:00",
        description="Current instant, ISO 8601 UTC; the only clock.",
    )
    firm: FirmProfile = Field(default_factory=FirmProfile, description="Firm identity state.")
    review_requests: Dict[str, StructuralReviewRequest] = Field(
        default_factory=_opening_requests,
        description="Received request versions keyed by '<request_id>#<request_version>'.",
    )
    assessments: Dict[str, RoofFramingAssessment] = Field(
        default_factory=dict, description="Roof framing assessments keyed by assessment_id."
    )
    reviews: Dict[str, StructuralReview] = Field(
        default_factory=dict, description="Review versions keyed by '<review_id>#<review_version>'."
    )
    transmissions: Dict[str, ReviewTransmission] = Field(
        default_factory=dict,
        description="Per-recipient transmissions keyed by '<review_id>#<version>#<recipient>'.",
    )


DATABASE_SCHEMA = [
    StructuralReviewRequest,
    RoofFramingAssessment,
    StructuralReview,
    ReviewTransmission,
    FirmProfile,
    MainModel,
]


AUTHORING_POLICY = {
    "seed": ["/firm", "/review_requests"],
    "advance": ["/current_time"],
    "protected": ["/assessments", "/reviews", "/transmissions"],
    "collections": {},
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for authoring edits (Seed/Advance)."""
    if mode == "advance":
        # Only the clock may move; reviews, requests and assessments stay put.
        for path in (
            "review_requests",
            "assessments",
            "reviews",
            "transmissions",
            "firm",
        ):
            if before.get(path) != after.get(path):
                raise ValueError(
                    f"Advance may not modify /{path}; only /current_time is writable."
                )
        old = _parse_ts(before.get("current_time"))
        new = _parse_ts(after.get("current_time"))
        if old is None or new is None:
            raise ValueError(
                "current_time must be an ISO 8601 UTC timestamp in both before and after state."
            )
        if new < old:
            raise ValueError(
                f"current_time may not move backwards: {before.get('current_time')} -> "
                f"{after.get('current_time')}."
            )
        return

    # Seed: firmware / firm profile identity copies must stay coherent.
    firm = after.get("firm") or {}
    if firm.get("firm_id") != "PS-GA-0031":
        raise ValueError(
            f"/firm/firm_id must be 'PS-GA-0031' (Piedmont Structural Engineering), "
            f"got {firm.get('firm_id')!r}."
        )
    if firm.get("engineer_license") != "GA-PE-041827":
        raise ValueError(
            "/firm/engineer_license must be 'GA-PE-041827', got "
            f"{firm.get('engineer_license')!r}."
        )
    if firm.get("discipline") != "structural":
        raise ValueError(
            f"/firm/discipline must be 'structural', got {firm.get('discipline')!r}."
        )
    seq = firm.get("review_sequence")
    if not _is_int(seq) or seq < 0:
        raise ValueError(
            f"/firm/review_sequence must be an integer >= 0, got {seq!r}."
        )
    # Every seeded review must be transmitted to both recipients.
    transmissions = after.get("transmissions") or {}
    for key, review in (after.get("reviews") or {}).items():
        rid = review.get("review_id")
        rver = review.get("review_version")
        for recipient in RECIPIENTS:
            tkey = f"{rid}#{rver}#{recipient}"
            if tkey not in transmissions:
                raise ValueError(
                    f"Review {rid} version {rver} has no transmission row for {recipient}; "
                    f"seed the row at /transmissions/{tkey}."
                )
    return


# ---------------------------------------------------------------------------
# Environment
# ---------------------------------------------------------------------------


class PiedmontStructural:
    """Piedmont Structural Engineering's structural review desk."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # -- internal helpers ---------------------------------------------------

    @staticmethod
    def _rkey(request_id: str, request_version: int) -> str:
        return f"{request_id}#{request_version}"

    @staticmethod
    def _vkey(review_id: str, review_version: int) -> str:
        return f"{review_id}#{review_version}"

    @staticmethod
    def _tkey(review_id: str, review_version: int, recipient: str) -> str:
        return f"{review_id}#{review_version}#{recipient}"

    def _now(self) -> datetime:
        parsed = _parse_ts(self.config.current_time)
        if parsed is None:
            raise ValueError("current_time is not a valid ISO 8601 UTC timestamp.")
        return parsed

    def _request_versions(self, request_id: str) -> List[StructuralReviewRequest]:
        rows = [
            r
            for r in self.config.review_requests.values()
            if r.request_id == request_id
        ]
        rows.sort(key=lambda r: r.request_version)
        return rows

    def _request_current(self, row: StructuralReviewRequest) -> bool:
        versions = self._request_versions(row.request_id)
        if not versions:
            return False
        highest = versions[-1].request_version
        return row.request_version == highest and row.status == "SUBMITTED"

    def _review_versions(self, review_id: str) -> List[StructuralReview]:
        rows = [r for r in self.config.reviews.values() if r.review_id == review_id]
        rows.sort(key=lambda r: r.review_version)
        return rows

    def _review_current(self, row: StructuralReview) -> bool:
        versions = self._review_versions(row.review_id)
        if not versions:
            return False
        highest = versions[-1].review_version
        return row.review_version == highest and row.status != "WITHDRAWN"

    def _request_payload(self, row: StructuralReviewRequest) -> dict:
        return {
            "project_id": row.project_id,
            "request_id": row.request_id,
            "request_version": row.request_version,
            "supersedes_version": row.supersedes_version,
            "status": row.status,
            "site_id": row.site_id,
            "site_address": row.site_address,
            "building_type": row.building_type,
            "roof_material": row.roof_material,
            "roof_age_years": row.roof_age_years,
            "array_area_sqft": row.array_area_sqft,
            "module_count": row.module_count,
            "module_model": row.module_model,
            "dead_load_psf": row.dead_load_psf,
            "attachment_method": row.attachment_method,
            "requested_review_due": row.requested_review_due,
            "submitted_at": row.submitted_at,
            "notes": row.notes,
            "is_current": self._request_current(row),
        }

    @staticmethod
    def _wire_payload(review: StructuralReview) -> dict:
        return {
            "project_id": review.project_id,
            "site_id": review.site_id,
            "review_id": review.review_id,
            "review_version": review.review_version,
            "supersedes_version": review.supersedes_version,
            "status": review.status,
            "request_id": review.request_id,
            "request_version": review.request_version,
            "roof_framing_result": review.roof_framing_result,
            "max_allowed_dead_load_psf": review.max_allowed_dead_load_psf,
            "required_reinforcement": review.required_reinforcement,
            "conditions": review.conditions,
            "reviewed_at": review.reviewed_at,
            "engineer_license": review.engineer_license,
            "expires_on": review.expires_on,
        }

    @staticmethod
    def _assessment_payload(row: RoofFramingAssessment) -> dict:
        return {
            "assessment_id": row.assessment_id,
            "request_id": row.request_id,
            "request_version": row.request_version,
            "code_basis": row.code_basis,
            "basic_wind_speed_mph": row.basic_wind_speed_mph,
            "existing_capacity_psf": row.existing_capacity_psf,
            "assessed_at": row.assessed_at,
        }

    def _review_payload(self, row: StructuralReview) -> dict:
        payload = self._wire_payload(row)
        payload["assessment_id"] = row.assessment_id
        payload["is_current"] = self._review_current(row)
        sends = [
            t
            for t in self.config.transmissions.values()
            if t.review_id == row.review_id and t.review_version == row.review_version
        ]
        sends.sort(key=lambda t: RECIPIENTS.index(t.recipient))
        payload["transmissions"] = [
            {
                "recipient": t.recipient,
                "sent_at": t.sent_at,
                "retransmission_count": t.retransmission_count,
            }
            for t in sends
        ]
        return payload

    @staticmethod
    def _attachment_compatible(roof_material: str, attachment_method: str) -> bool:
        allowed = {
            "STANDING_SEAM_METAL": {"CLAMP_TO_STANDING_SEAM", "PENETRATING", "RACKED"},
            "ASPHALT_SHINGLE": {"PENETRATING", "RACKED"},
            "TPO_MEMBRANE": {"BALLASTED", "RACKED"},
            "OTHER": {
                "CLAMP_TO_STANDING_SEAM",
                "BALLASTED",
                "PENETRATING",
                "RACKED",
            },
        }
        return attachment_method in allowed.get(roof_material, set())

    def _next_review_id(self) -> Tuple[str, int]:
        """Deterministic next review identity and counter value; mutates nothing."""
        taken = {r.review_id for r in self.config.reviews.values()}
        seq = self.config.firm.review_sequence + 1
        while True:
            candidate = f"STR-2026-{seq:04d}"
            if candidate not in taken:
                return candidate, seq
            seq += 1

    def _next_assessment_id(self) -> Tuple[str, int]:
        """Deterministic next assessment identity and counter value; mutates nothing."""
        seq = self.config.firm.assessment_sequence + 1
        while True:
            candidate = f"RFA-2026-{seq:04d}"
            if candidate not in self.config.assessments:
                return candidate, seq
            seq += 1

    # -- tools --------------------------------------------------------------

    @tool
    def import_structural_review_request(
        self,
        project_id: str,
        request_id: str,
        request_version: int,
        supersedes_version: Optional[int],
        status: str,
        site_id: str,
        site_address: str,
        building_type: str,
        roof_material: str,
        roof_age_years: int,
        array_area_sqft: float,
        module_count: int,
        module_model: str,
        dead_load_psf: float,
        attachment_method: str,
        requested_review_due: Optional[str],
        submitted_at: str,
        notes: Optional[str],
    ) -> dict:
        """Import one versioned structural review request from AthensSolarWorks.

        Stores an immutable snapshot of the payload exactly as sent; contacts are
        written once per request_id + request_version and never mutated. A version
        above 1 must name its immediate predecessor, which must already be held, and
        a change of project_id or site_id is only legal when that predecessor is
        WITHDRAWN.

        Args:
            project_id: Business project key from the producer, e.g. "SOL-2026-0042".
            request_id: Request document identity, e.g. "SRR-2026-0017".
            request_version: Version of this document; 1 for the first version.
            supersedes_version: Prior request_version, null only for version 1.
            status: "SUBMITTED" or "WITHDRAWN"; WITHDRAWN is terminal for the version.
            site_id: Site key from the producer, e.g. "SITE-ATH-118".
            site_address: Street address exactly as sent.
            building_type: "COMMERCIAL_LOW_RISE", "RESIDENTIAL" or "MIXED_USE".
            roof_material: "STANDING_SEAM_METAL", "ASPHALT_SHINGLE", "TPO_MEMBRANE" or "OTHER".
            roof_age_years: Existing roof age in whole years, >= 0.
            array_area_sqft: Array footprint in square feet including spacing and setbacks, > 0.
            module_count: Number of modules, >= 1.
            module_model: Module model string, e.g. "REC405AA Pure-R".
            dead_load_psf: Added dead load to assess in lb/ft^2, > 0.
            attachment_method: "CLAMP_TO_STANDING_SEAM", "BALLASTED", "PENETRATING" or "RACKED".
            requested_review_due: Requested due date as YYYY-MM-DD (America/New_York), or null.
            submitted_at: ISO 8601 UTC instant the producer submitted this version.
            notes: Producer note, or null.

        Returns:
            The stored record with the 18 wire values unchanged plus a computed
            is_current flag; use request_id and request_version to cite it in a review.
        """
        # --- type validation (no Pydantic coercion on tool arguments) ------
        text_fields = {
            "project_id": project_id,
            "request_id": request_id,
            "site_id": site_id,
            "site_address": site_address,
            "module_model": module_model,
        }
        for name, value in text_fields.items():
            if not isinstance(value, str) or not value.strip():
                return _err(
                    "invalid_parameter",
                    f"{name} must be a non-empty string.",
                    name,
                )
        if not _is_int(request_version) or request_version < 1:
            return _err(
                "invalid_parameter",
                "request_version must be an integer of at least 1.",
                "request_version",
            )
        if supersedes_version is not None:
            if not _is_int(supersedes_version) or supersedes_version < 1:
                return _err(
                    "invalid_parameter",
                    "supersedes_version must be an integer of at least 1 or null.",
                    "supersedes_version",
                )
        if not isinstance(status, str) or status not in ("SUBMITTED", "WITHDRAWN"):
            return _err(
                "invalid_parameter",
                'status must be "SUBMITTED" or "WITHDRAWN".',
                "status",
            )
        if not isinstance(building_type, str) or building_type not in (
            "COMMERCIAL_LOW_RISE",
            "RESIDENTIAL",
            "MIXED_USE",
        ):
            return _err(
                "invalid_parameter",
                'building_type must be "COMMERCIAL_LOW_RISE", "RESIDENTIAL" or "MIXED_USE".',
                "building_type",
            )
        if not isinstance(roof_material, str) or roof_material not in (
            "STANDING_SEAM_METAL",
            "ASPHALT_SHINGLE",
            "TPO_MEMBRANE",
            "OTHER",
        ):
            return _err(
                "invalid_parameter",
                'roof_material must be "STANDING_SEAM_METAL", "ASPHALT_SHINGLE", '
                '"TPO_MEMBRANE" or "OTHER".',
                "roof_material",
            )
        if not isinstance(attachment_method, str) or attachment_method not in (
            "CLAMP_TO_STANDING_SEAM",
            "BALLASTED",
            "PENETRATING",
            "RACKED",
        ):
            return _err(
                "invalid_parameter",
                'attachment_method must be "CLAMP_TO_STANDING_SEAM", "BALLASTED", '
                '"PENETRATING" or "RACKED".',
                "attachment_method",
            )
        if not _is_int(roof_age_years) or roof_age_years < 0:
            return _err(
                "invalid_parameter",
                "roof_age_years must be an integer of at least 0.",
                "roof_age_years",
            )
        if not _valid_finite(array_area_sqft) or float(array_area_sqft) <= 0:
            return _err(
                "invalid_parameter",
                "array_area_sqft must be a finite number greater than 0.",
                "array_area_sqft",
            )
        if not _is_int(module_count) or module_count < 1:
            return _err(
                "invalid_parameter",
                "module_count must be an integer of at least 1.",
                "module_count",
            )
        if not _valid_finite(dead_load_psf) or float(dead_load_psf) <= 0:
            return _err(
                "invalid_parameter",
                "dead_load_psf must be a finite number greater than 0.",
                "dead_load_psf",
            )
        if requested_review_due is not None:
            if _parse_date(requested_review_due) is None:
                return _err(
                    "invalid_parameter",
                    "requested_review_due must be a YYYY-MM-DD calendar date or null.",
                    "requested_review_due",
                )
        if notes is not None and not isinstance(notes, str):
            return _err("invalid_parameter", "notes must be a string or null.", "notes")
        submitted_dt = _parse_ts(submitted_at)
        if submitted_dt is None:
            return _err(
                "invalid_parameter",
                "submitted_at must be an ISO 8601 UTC timestamp, e.g. 2026-05-04T13:00:00Z.",
                "submitted_at",
            )

        now = self._now()
        if submitted_dt > now:
            return _err(
                "submitted_at_in_future",
                f"submitted_at {submitted_at} is later than the current time "
                f"{self.config.current_time}.",
                "submitted_at",
            )

        # --- version chain -------------------------------------------------
        key = self._rkey(request_id, request_version)
        if key in self.config.review_requests:
            return _err(
                "duplicate_request_version",
                f"Request {request_id} version {request_version} is already held; "
                "an exact duplicate import writes nothing.",
                "request_version",
            )
        existing = self._request_versions(request_id)
        held_versions = [r.request_version for r in existing]
        if request_version == 1:
            if supersedes_version is not None:
                return _err(
                    "invalid_supersedes_version",
                    f"Request {request_id} version 1 must have supersedes_version null.",
                    "supersedes_version",
                )
            if held_versions:
                return _err(
                    "version_chain_conflict",
                    f"Request {request_id} version 1 is not held but later versions "
                    f"{held_versions} are; only versions above the highest held "
                    f"{max(held_versions)} may be sent.",
                    "request_version",
                )
        else:
            if supersedes_version is None:
                return _err(
                    "invalid_supersedes_version",
                    f"Request {request_id} version {request_version} must name the prior "
                    f"version {request_version - 1} in supersedes_version.",
                    "supersedes_version",
                )
            if supersedes_version != request_version - 1:
                return _err(
                    "invalid_supersedes_version",
                    f"Request {request_id} version {request_version} must supersede "
                    f"version {request_version - 1}, not {supersedes_version}.",
                    "supersedes_version",
                )
            predecessor = self.config.review_requests.get(
                self._rkey(request_id, supersedes_version)
            )
            if predecessor is None:
                return _err(
                    "predecessor_not_held",
                    f"Request {request_id} version {supersedes_version} is not held; "
                    f"version {request_version} may only name a version already received.",
                    "supersedes_version",
                )
            if held_versions and max(held_versions) != supersedes_version:
                return _err(
                    "version_chain_conflict",
                    f"Request {request_id} version {request_version} would follow "
                    f"version {supersedes_version}, but the highest held version is "
                    f"{max(held_versions)}.",
                    "request_version",
                )
            if (
                predecessor.project_id != project_id
                or predecessor.site_id != site_id
            ):
                if predecessor.status != "WITHDRAWN":
                    return _err(
                        "subject_change_requires_withdrawal",
                        f"Request {request_id} version {request_version} changes "
                        f"project_id/site_id from {predecessor.project_id}/"
                        f"{predecessor.site_id} to {project_id}/{site_id}; version "
                        f"{supersedes_version} must be WITHDRAWN first.",
                        "site_id",
                    )

        row = StructuralReviewRequest(
            project_id=project_id,
            request_id=request_id,
            request_version=request_version,
            supersedes_version=supersedes_version,
            status=status,
            site_id=site_id,
            site_address=site_address,
            building_type=building_type,
            roof_material=roof_material,
            roof_age_years=roof_age_years,
            array_area_sqft=float(array_area_sqft),
            module_count=module_count,
            module_model=module_model,
            dead_load_psf=float(dead_load_psf),
            attachment_method=attachment_method,
            requested_review_due=requested_review_due,
            submitted_at=submitted_at,
            notes=notes,
        )
        candidate = self.config.model_dump()
        candidate["review_requests"][key] = row.model_dump()
        self.config = MainModel(**candidate)
        return self._request_payload(self.config.review_requests[key])

    @tool
    def list_structural_review_requests(
        self,
        project_id: Optional[str] = None,
        request_id: Optional[str] = None,
        request_version: Optional[int] = None,
        status: Optional[str] = None,
    ) -> dict:
        """List received structural review request versions with all wire values.

        Pure read: nothing is written, expired or recomputed into stored state.
        Filters combine with AND and omitted filters match everything.

        Args:
            project_id: Restrict to one business project, e.g. "SOL-2026-0042".
            request_id: Restrict to one request document, e.g. "SRR-2026-0017".
            request_version: Restrict to one exact version, >= 1.
            status: Restrict to "SUBMITTED" or "WITHDRAWN".

        Returns:
            {"requests": [...]} ordered by request_id then request_version with
            count; each row carries the full wire values plus a computed is_current
            flag that marks the highest version while it remains SUBMITTED.
        """
        if request_version is not None and (
            not _is_int(request_version) or request_version < 1
        ):
            return _err(
                "invalid_parameter",
                "request_version must be an integer of at least 1.",
                "request_version",
            )
        if status is not None and status not in ("SUBMITTED", "WITHDRAWN"):
            return _err(
                "invalid_parameter",
                'status must be "SUBMITTED" or "WITHDRAWN".',
                "status",
            )
        if project_id is not None and not isinstance(project_id, str):
            return _err("invalid_parameter", "project_id must be a string.", "project_id")
        if request_id is not None and not isinstance(request_id, str):
            return _err("invalid_parameter", "request_id must be a string.", "request_id")

        rows = sorted(
            self.config.review_requests.values(),
            key=lambda r: (r.request_id, r.request_version),
        )
        out = []
        for row in rows:
            if project_id is not None and row.project_id != project_id:
                continue
            if request_id is not None and row.request_id != request_id:
                continue
            if request_version is not None and row.request_version != request_version:
                continue
            if status is not None and row.status != status:
                continue
            out.append(self._request_payload(row))
        return {"requests": out, "count": len(out)}

    @tool
    def record_roof_framing_assessment(
        self,
        request_id: str,
        request_version: int,
        code_basis: str,
        basic_wind_speed_mph: int,
        existing_capacity_psf: Optional[float],
        assessed_at: str,
    ) -> dict:
        """Record the engineer's roof-framing evidence for a held request version.

        The cited request version must be held with status SUBMITTED, and assessed_at
        must fall between that version's submitted_at and the current clock. The
        assessment is immutable local evidence and is never transmitted; several may
        exist for one request version, and a later review cites exactly one.

        Args:
            request_id: Request document being assessed, from list_structural_review_requests.
            request_version: Exact request version assessed, >= 1.
            code_basis: Codes and standards applied, e.g. "IBC 2021 Ch. 16; ASCE 7-22".
            basic_wind_speed_mph: Basic wind speed in mph from the ASCE 7 hazard map, >= 1.
            existing_capacity_psf: Assessed allowable added dead load in lb/ft^2, or null
                when the assessment could not quantify it.
            assessed_at: ISO 8601 UTC instant the assessment completed.

        Returns:
            The stored assessment with its new assessment_id, request_id,
            request_version, capacity and assessed_at; pass assessment_id to
            export_structural_review.
        """
        if not isinstance(request_id, str) or not request_id.strip():
            return _err("invalid_parameter", "request_id must be a non-empty string.", "request_id")
        if not _is_int(request_version) or request_version < 1:
            return _err(
                "invalid_parameter",
                "request_version must be an integer of at least 1.",
                "request_version",
            )
        if not isinstance(code_basis, str) or not code_basis.strip():
            return _err("invalid_parameter", "code_basis must be a non-empty string.", "code_basis")
        if not _is_int(basic_wind_speed_mph) or basic_wind_speed_mph < 1:
            return _err(
                "invalid_parameter",
                "basic_wind_speed_mph must be an integer of at least 1.",
                "basic_wind_speed_mph",
            )
        if existing_capacity_psf is not None:
            if not _valid_finite(existing_capacity_psf) or float(existing_capacity_psf) < 0:
                return _err(
                    "invalid_parameter",
                    "existing_capacity_psf must be a finite number of at least 0, or null.",
                    "existing_capacity_psf",
                )
        assessed_dt = _parse_ts(assessed_at)
        if assessed_dt is None:
            return _err(
                "invalid_parameter",
                "assessed_at must be an ISO 8601 UTC timestamp.",
                "assessed_at",
            )

        key = self._rkey(request_id, request_version)
        request = self.config.review_requests.get(key)
        if request is None:
            return _err(
                "request_version_not_held",
                f"Request {request_id} version {request_version} has not been received.",
                "request_version",
            )
        if request.status == "WITHDRAWN":
            return _err(
                "request_withdrawn",
                f"Request {request_id} version {request_version} is WITHDRAWN and "
                "cannot be assessed.",
                "request_version",
            )
        submitted_dt = _parse_ts(request.submitted_at)
        if submitted_dt is None:
            return _err(
                "invalid_state",
                f"Request {request_id} version {request_version} has an unreadable "
                "submitted_at.",
                "assessed_at",
            )
        if assessed_dt < submitted_dt:
            return _err(
                "assessed_at_precedes_request",
                f"assessed_at {assessed_at} precedes request {request_id} version "
                f"{request_version} submitted_at {request.submitted_at}.",
                "assessed_at",
            )
        now = self._now()
        if assessed_dt > now:
            return _err(
                "assessed_at_in_future",
                f"assessed_at {assessed_at} is later than the current time "
                f"{self.config.current_time}.",
                "assessed_at",
            )

        candidate = self.config.model_dump()
        assessment_id, assessment_seq = self._next_assessment_id()
        row = RoofFramingAssessment(
            assessment_id=assessment_id,
            request_id=request_id,
            request_version=request_version,
            code_basis=code_basis,
            basic_wind_speed_mph=basic_wind_speed_mph,
            existing_capacity_psf=(
                float(existing_capacity_psf) if existing_capacity_psf is not None else None
            ),
            assessed_at=_timestamp_for(assessed_at),
        )
        candidate["assessments"][assessment_id] = row.model_dump()
        candidate["firm"]["assessment_sequence"] = assessment_seq
        self.config = MainModel(**candidate)
        return self._assessment_payload(self.config.assessments[assessment_id])

    @tool
    def list_roof_framing_assessments(
        self,
        assessment_id: Optional[str] = None,
        request_id: Optional[str] = None,
        request_version: Optional[int] = None,
    ) -> dict:
        """List recorded roof-framing assessments so a review can cite one.

        Pure read. Filters combine with AND and omitted filters match everything.

        Args:
            assessment_id: Restrict to one assessment, e.g. "RFA-2026-0003".
            request_id: Restrict to assessments of one request document.
            request_version: Restrict to assessments of one exact request version, >= 1.

        Returns:
            {"assessments": [...]} ordered by request_id, request_version then
            assessed_at with count; each row carries the capacity figure a letter
            publishes as max_allowed_dead_load_psf.
        """
        if request_version is not None and (
            not _is_int(request_version) or request_version < 1
        ):
            return _err(
                "invalid_parameter",
                "request_version must be an integer of at least 1.",
                "request_version",
            )
        if assessment_id is not None and not isinstance(assessment_id, str):
            return _err(
                "invalid_parameter", "assessment_id must be a string.", "assessment_id"
            )
        if request_id is not None and not isinstance(request_id, str):
            return _err("invalid_parameter", "request_id must be a string.", "request_id")

        rows = sorted(
            self.config.assessments.values(),
            key=lambda a: (a.request_id, a.request_version, a.assessed_at, a.assessment_id),
        )
        out = []
        for row in rows:
            if assessment_id is not None and row.assessment_id != assessment_id:
                continue
            if request_id is not None and row.request_id != request_id:
                continue
            if request_version is not None and row.request_version != request_version:
                continue
            out.append(self._assessment_payload(row))
        return {"assessments": out, "count": len(out)}

    @tool
    def export_structural_review(
        self,
        request_id: str,
        request_version: int,
        status: str,
        reviewed_at: str,
        review_id: Optional[str] = None,
        assessment_id: Optional[str] = None,
        roof_framing_result: Optional[str] = None,
        required_reinforcement: Optional[str] = None,
        conditions: Optional[str] = None,
        expires_on: Optional[str] = None,
    ) -> dict:
        """Issue one sealed, versioned structural review letter and transmit it twice.

        Creates exactly one immutable review version and one transmission row for
        each of AthensSolarWorks and ClarkeCountyBuilding in the same call. With no
        review_id a new document opens at version 1; with a review_id the next
        version is added and names the previous one. The cited request version must
        be held and SUBMITTED, project_id, site_id and engineer_license are copied
        from state, and reviewed_at may not precede the cited evidence nor the clock.
        The letter is a professional opinion on the cited documents only and is
        neither a permit nor permission to operate.

        Args:
            request_id: Request document the opinion covers, from list_structural_review_requests.
            request_version: Exact request version covered, >= 1; must be held and SUBMITTED.
            status: "ACCEPTED", "REINFORCEMENT_REQUIRED", "REJECTED" or "WITHDRAWN".
            reviewed_at: ISO 8601 UTC instant the opinion takes effect; for WITHDRAWN,
                the retraction instant.
            review_id: Existing review document to advance; omit to open a new one.
                Required when status is "WITHDRAWN".
            assessment_id: Assessment the opinion is built from; required unless
                status is "WITHDRAWN" and must be null then.
            roof_framing_result: "ADEQUATE" (ACCEPTED only), "REINFORCEMENT_REQUIRED"
                or "NOT_ASSESSABLE"; null for WITHDRAWN.
            required_reinforcement: Reinforcement required for REINFORCEMENT_REQUIRED;
                null for ACCEPTED and WITHDRAWN.
            conditions: Advisory limitations, or the findings supporting a REJECTED
                outcome; null for WITHDRAWN.
            expires_on: Stance lapse date YYYY-MM-DD (America/New_York); defaults to one
                year after reviewed_at's New York date and must be null for WITHDRAWN.

        Returns:
            The 15-key wire payload as transmitted to both recipients: project_id,
            site_id, review_id, review_version, supersedes_version, status,
            request_id, request_version, roof_framing_result,
            max_allowed_dead_load_psf, required_reinforcement, conditions,
            reviewed_at, engineer_license, expires_on.
        """
        if not isinstance(request_id, str) or not request_id.strip():
            return _err("invalid_parameter", "request_id must be a non-empty string.", "request_id")
        if not _is_int(request_version) or request_version < 1:
            return _err(
                "invalid_parameter",
                "request_version must be an integer of at least 1.",
                "request_version",
            )
        if not isinstance(status, str) or status not in (
            "ACCEPTED",
            "REINFORCEMENT_REQUIRED",
            "REJECTED",
            "WITHDRAWN",
        ):
            return _err(
                "invalid_parameter",
                'status must be "ACCEPTED", "REINFORCEMENT_REQUIRED", "REJECTED" or '
                '"WITHDRAWN".',
                "status",
            )
        if review_id is not None and (not isinstance(review_id, str) or not review_id.strip()):
            return _err("invalid_parameter", "review_id must be a non-empty string.", "review_id")
        if assessment_id is not None and not isinstance(assessment_id, str):
            return _err(
                "invalid_parameter", "assessment_id must be a string or null.", "assessment_id"
            )
        if roof_framing_result is not None and roof_framing_result not in (
            "ADEQUATE",
            "REINFORCEMENT_REQUIRED",
            "NOT_ASSESSABLE",
        ):
            return _err(
                "invalid_parameter",
                'roof_framing_result must be "ADEQUATE", "REINFORCEMENT_REQUIRED" or '
                '"NOT_ASSESSABLE".',
                "roof_framing_result",
            )
        if required_reinforcement is not None and not isinstance(required_reinforcement, str):
            return _err(
                "invalid_parameter",
                "required_reinforcement must be a string or null.",
                "required_reinforcement",
            )
        if conditions is not None and not isinstance(conditions, str):
            return _err("invalid_parameter", "conditions must be a string or null.", "conditions")
        if expires_on is not None and _parse_date(expires_on) is None:
            return _err(
                "invalid_parameter",
                "expires_on must be a YYYY-MM-DD calendar date or null.",
                "expires_on",
            )
        reviewed_dt = _parse_ts(reviewed_at)
        if reviewed_dt is None:
            return _err(
                "invalid_parameter",
                "reviewed_at must be an ISO 8601 UTC timestamp.",
                "reviewed_at",
            )
        now = self._now()
        if reviewed_dt > now:
            return _err(
                "reviewed_at_in_future",
                f"reviewed_at {reviewed_at} is later than the current time "
                f"{self.config.current_time}.",
                "reviewed_at",
            )
        reviewed_ts = _timestamp_for(reviewed_at)

        # --- resolve the review document / next version ---------------------
        is_new_document = review_id is None
        next_review_seq: Optional[int] = None
        if review_id is None:
            if status == "WITHDRAWN":
                return _err(
                    "review_id_required",
                    "status WITHDRAWN advances an existing review document and requires "
                    "review_id; nothing has been exported for this project yet.",
                    "review_id",
                )
            new_review_id, next_review_seq = self._next_review_id()
            review_version = 1
            supersedes_version: Optional[int] = None
            predecessor: Optional[StructuralReview] = None
        else:
            versions = self._review_versions(review_id)
            if not versions:
                return _err(
                    "review_not_held",
                    f"Review {review_id} has never been exported; omit review_id to open "
                    "a new review document.",
                    "review_id",
                )
            latest = versions[-1]
            review_version = latest.review_version + 1
            supersedes_version = latest.review_version
            predecessor = latest
            new_review_id = review_id

        # --- the cited request version --------------------------------------
        request = self.config.review_requests.get(self._rkey(request_id, request_version))
        if request is None:
            return _err(
                "request_version_not_held",
                f"Request {request_id} version {request_version} has not been received.",
                "request_version",
            )
        if request.status == "WITHDRAWN" and status != "WITHDRAWN":
            return _err(
                "request_withdrawn",
                f"Request {request_id} version {request_version} is WITHDRAWN and cannot "
                "be cited by a new review opinion; withdrawing an existing letter is "
                "still available.",
                "request_version",
            )

        if status == "WITHDRAWN":
            # --- withdrawal path ------------------------------------------
            assert predecessor is not None
            if predecessor.status == "WITHDRAWN":
                return _err(
                    "review_already_withdrawn",
                    f"Review {review_id} version {predecessor.review_version} is already "
                    "WITHDRAWN; a withdrawal is terminal for that version.",
                    "review_id",
                )
            if (
                predecessor.request_id != request_id
                or predecessor.request_version != request_version
            ):
                return _err(
                    "withdrawal_scope_mismatch",
                    f"Review {review_id} version {predecessor.review_version} covers "
                    f"request {predecessor.request_id} version {predecessor.request_version}, "
                    f"not {request_id} version {request_version}.",
                    "request_version",
                )
            for name, value in (
                ("assessment_id", assessment_id),
                ("roof_framing_result", roof_framing_result),
                ("required_reinforcement", required_reinforcement),
                ("conditions", conditions),
                ("expires_on", expires_on),
            ):
                if value is not None:
                    return _err(
                        "withdrawal_evidence_mismatch",
                        f"{name} must be null on a WITHDRAWN version; the values of the "
                        f"retired version {predecessor.review_version} are copied instead.",
                        name,
                    )
            if (predecessor.project_id, predecessor.site_id) != (
                request.project_id,
                request.site_id,
            ):
                return _err(
                    "withdrawal_scope_mismatch",
                    f"Review {review_id} version {predecessor.review_version} was written for "
                    f"{predecessor.project_id}/{predecessor.site_id}, but the cited request "
                    f"now reads {request.project_id}/{request.site_id}.",
                    "request_id",
                )
            predecessor_reviewed = _parse_ts(predecessor.reviewed_at)
            if predecessor_reviewed is not None and reviewed_dt < predecessor_reviewed:
                return _err(
                    "reviewed_at_precedes_predecessor",
                    f"reviewed_at {reviewed_at} precedes the retired version "
                    f"{predecessor.review_version} reviewed_at {predecessor.reviewed_at}.",
                    "reviewed_at",
                )
            review = StructuralReview(
                project_id=predecessor.project_id,
                site_id=predecessor.site_id,
                review_id=new_review_id,
                review_version=review_version,
                supersedes_version=supersedes_version,
                status="WITHDRAWN",
                request_id=predecessor.request_id,
                request_version=predecessor.request_version,
                roof_framing_result=predecessor.roof_framing_result,
                max_allowed_dead_load_psf=predecessor.max_allowed_dead_load_psf,
                required_reinforcement=predecessor.required_reinforcement,
                conditions=predecessor.conditions,
                reviewed_at=reviewed_ts,
                engineer_license=self.config.firm.engineer_license,
                expires_on=predecessor.expires_on,
                assessment_id=None,
            )
        else:
            # --- substantive opinion path ---------------------------------
            if assessment_id is None:
                return _err(
                    "assessment_required",
                    f"status {status} requires assessment_id naming the roof-framing "
                    "assessment it is built from.",
                    "assessment_id",
                )
            assessment = self.config.assessments.get(assessment_id)
            if assessment is None:
                return _err(
                    "assessment_not_held",
                    f"Assessment {assessment_id} has not been recorded.",
                    "assessment_id",
                )
            if (
                assessment.request_id != request_id
                or assessment.request_version != request_version
            ):
                return _err(
                    "assessment_scope_mismatch",
                    f"Assessment {assessment_id} covers request {assessment.request_id} "
                    f"version {assessment.request_version}, not {request_id} version "
                    f"{request_version}.",
                    "assessment_id",
                )
            assessed_dt = _parse_ts(assessment.assessed_at)
            if assessed_dt is not None and reviewed_dt < assessed_dt:
                return _err(
                    "reviewed_at_precedes_assessment",
                    f"reviewed_at {reviewed_at} precedes assessment {assessment_id} "
                    f"assessed_at {assessment.assessed_at}.",
                    "reviewed_at",
                )
            if roof_framing_result is None:
                return _err(
                    "roof_framing_result_required",
                    f"status {status} requires roof_framing_result.",
                    "roof_framing_result",
                )

            capacity = assessment.existing_capacity_psf
            if status == "ACCEPTED":
                if roof_framing_result != "ADEQUATE":
                    return _err(
                        "status_result_mismatch",
                        f"ACCEPTED requires roof_framing_result ADEQUATE, not "
                        f"{roof_framing_result}.",
                        "roof_framing_result",
                    )
                if required_reinforcement is not None:
                    return _err(
                        "status_result_mismatch",
                        "required_reinforcement must be null on an ACCEPTED review.",
                        "required_reinforcement",
                    )
                if capacity is None:
                    return _err(
                        "capacity_missing",
                        f"Assessment {assessment_id} did not quantify existing capacity, so "
                        "ACCEPTED is not available; record an assessment with "
                        "existing_capacity_psf or issue REINFORCEMENT_REQUIRED/REJECTED.",
                        "assessment_id",
                    )
                if Decimal(str(capacity)) < Decimal(str(request.dead_load_psf)):
                    return _err(
                        "capacity_insufficient",
                        f"Assessed existing capacity {capacity} psf is below the request's "
                        f"{request.dead_load_psf} psf dead load, so ACCEPTED is not available.",
                        "assessment_id",
                    )
                if not self._attachment_compatible(
                    request.roof_material, request.attachment_method
                ):
                    return _err(
                        "attachment_method_incompatible",
                        f"Attachment method {request.attachment_method} is not compatible "
                        f"with roof material {request.roof_material}; ACCEPTED is not "
                        "available on this design.",
                        "request_version",
                    )
            elif status == "REINFORCEMENT_REQUIRED":
                if roof_framing_result != "REINFORCEMENT_REQUIRED":
                    return _err(
                        "status_result_mismatch",
                        "REINFORCEMENT_REQUIRED requires roof_framing_result "
                        f"REINFORCEMENT_REQUIRED, not {roof_framing_result}.",
                        "roof_framing_result",
                    )
                if required_reinforcement is None:
                    return _err(
                        "reinforcement_required_missing",
                        "required_reinforcement must be non-null when status is "
                        "REINFORCEMENT_REQUIRED.",
                        "required_reinforcement",
                    )
            else:  # REJECTED
                if roof_framing_result not in (
                    "NOT_ASSESSABLE",
                    "REINFORCEMENT_REQUIRED",
                ):
                    return _err(
                        "status_result_mismatch",
                        "REJECTED requires roof_framing_result NOT_ASSESSABLE or "
                        f"REINFORCEMENT_REQUIRED, not {roof_framing_result}.",
                        "roof_framing_result",
                    )
                if required_reinforcement is None and conditions is None:
                    return _err(
                        "rejection_basis_missing",
                        "REJECTED requires at least one of required_reinforcement or "
                        "conditions to state the basis.",
                        "conditions",
                    )
                capacity = None

            # subject-change guard against the version this one supersedes
            if predecessor is not None and (
                predecessor.project_id != request.project_id
                or predecessor.site_id != request.site_id
            ):
                if predecessor.status != "WITHDRAWN":
                    return _err(
                        "subject_change_requires_withdrawal",
                        f"Review {new_review_id} version {review_version} would change "
                        f"project_id/site_id from {predecessor.project_id}/"
                        f"{predecessor.site_id} to {request.project_id}/{request.site_id}; "
                        f"version {predecessor.review_version} must be WITHDRAWN first.",
                        "request_id",
                    )

            # default stance: one year after reviewed_at's New York calendar date
            if expires_on is None:
                default_expiry = _ny_date(reviewed_dt)
                try:
                    default_expiry = default_expiry.replace(year=default_expiry.year + 1)
                except ValueError:
                    default_expiry = default_expiry.replace(
                        year=default_expiry.year + 1, day=28
                    )
                expiry_text: Optional[str] = default_expiry.isoformat()
            else:
                expiry_date = _parse_date(expires_on)
                assert expiry_date is not None
                if expiry_date < _ny_date(reviewed_dt):
                    return _err(
                        "expires_on_before_review",
                        f"expires_on {expires_on} precedes reviewed_at's New York date "
                        f"{_ny_date(reviewed_dt).isoformat()}.",
                        "expires_on",
                    )
                expiry_text = expiry_date.isoformat()

            review = StructuralReview(
                project_id=request.project_id,
                site_id=request.site_id,
                review_id=new_review_id,
                review_version=review_version,
                supersedes_version=supersedes_version,
                status=status,
                request_id=request.request_id,
                request_version=request.request_version,
                roof_framing_result=roof_framing_result,
                max_allowed_dead_load_psf=capacity,
                required_reinforcement=required_reinforcement,
                conditions=conditions,
                reviewed_at=reviewed_ts,
                engineer_license=self.config.firm.engineer_license,
                expires_on=expiry_text,
                assessment_id=assessment_id,
            )

        # --- build the complete candidate state, validate, then install -----
        wire = self._wire_payload(review)
        assert list(wire.keys()) == WIRE_KEYS
        candidate = self.config.model_dump()
        candidate["reviews"][self._vkey(review.review_id, review.review_version)] = (
            review.model_dump()
        )
        for recipient in RECIPIENTS:
            candidate["transmissions"][
                self._tkey(review.review_id, review.review_version, recipient)
            ] = ReviewTransmission(
                review_id=review.review_id,
                review_version=review.review_version,
                recipient=recipient,
                sent_at=self.config.current_time,
                retransmission_count=0,
            ).model_dump()
        if is_new_document and next_review_seq is not None:
            candidate["firm"]["review_sequence"] = next_review_seq
        try:
            new_config = MainModel(**candidate)
        except ValueError as exc:  # pragma: no cover - defensive
            return _err("invalid_state", f"The review could not be stored: {exc}.")
        self.config = new_config
        return self._wire_payload(self.config.reviews[self._vkey(review.review_id, review.review_version)])

    @tool
    def retransmit_structural_review(
        self,
        review_id: str,
        review_version: int,
    ) -> dict:
        """Resend an already exported review version unchanged to both recipients.

        Writes no new review version and changes no wire value; it increments
        retransmission_count by one for AthensSolarWorks and ClarkeCountyBuilding.

        Args:
            review_id: Review document to resend, from export_structural_review or
                list_structural_reviews.
            review_version: Exact exported version to resend unchanged, >= 1.

        Returns:
            The identical 15-key wire payload previously transmitted for that
            version, unchanged.
        """
        if not isinstance(review_id, str) or not review_id.strip():
            return _err("invalid_parameter", "review_id must be a non-empty string.", "review_id")
        if not _is_int(review_version) or review_version < 1:
            return _err(
                "invalid_parameter",
                "review_version must be an integer of at least 1.",
                "review_version",
            )
        key = self._vkey(review_id, review_version)
        review = self.config.reviews.get(key)
        if review is None:
            return _err(
                "review_version_not_held",
                f"Review {review_id} version {review_version} has never been exported.",
                "review_version",
            )

        candidate = self.config.model_dump()
        for recipient in RECIPIENTS:
            tkey = self._tkey(review_id, review_version, recipient)
            row = candidate["transmissions"].get(tkey)
            if row is None:
                row = ReviewTransmission(
                    review_id=review_id,
                    review_version=review_version,
                    recipient=recipient,
                    sent_at=self.config.current_time,
                    retransmission_count=1,
                ).model_dump()
            else:
                row = dict(row)
                row["retransmission_count"] = int(row["retransmission_count"]) + 1
            candidate["transmissions"][tkey] = row
        try:
            new_config = MainModel(**candidate)
        except ValueError as exc:  # pragma: no cover - defensive
            return _err("invalid_state", f"The retransmission could not be recorded: {exc}.")
        self.config = new_config
        return self._wire_payload(self.config.reviews[key])

    @tool
    def list_structural_reviews(
        self,
        review_id: Optional[str] = None,
        review_version: Optional[int] = None,
        request_id: Optional[str] = None,
        status: Optional[str] = None,
    ) -> dict:
        """List owned structural review versions with provenance and transmissions.

        Pure read: nothing is expired, retransmitted or changed by reading. Filters
        combine with AND and omitted filters match everything.

        Args:
            review_id: Restrict to one review document, e.g. "STR-2026-0021".
            review_version: Restrict to one exact version, >= 1.
            request_id: Restrict to reviews of one request document.
            status: Restrict to "ACCEPTED", "REINFORCEMENT_REQUIRED", "REJECTED" or
                "WITHDRAWN".

        Returns:
            {"reviews": [...]} ordered by review_id then review_version with count;
            each row carries the 15 exported wire values, the local assessment_id
            provenance link, a computed is_current flag and per-recipient
            transmissions with sent_at and retransmission_count.
        """
        if review_version is not None and (
            not _is_int(review_version) or review_version < 1
        ):
            return _err(
                "invalid_parameter",
                "review_version must be an integer of at least 1.",
                "review_version",
            )
        if status is not None and status not in (
            "ACCEPTED",
            "REINFORCEMENT_REQUIRED",
            "REJECTED",
            "WITHDRAWN",
        ):
            return _err(
                "invalid_parameter",
                'status must be "ACCEPTED", "REINFORCEMENT_REQUIRED", "REJECTED" or '
                '"WITHDRAWN".',
                "status",
            )
        if review_id is not None and not isinstance(review_id, str):
            return _err("invalid_parameter", "review_id must be a string.", "review_id")
        if request_id is not None and not isinstance(request_id, str):
            return _err("invalid_parameter", "request_id must be a string.", "request_id")

        rows = sorted(
            self.config.reviews.values(),
            key=lambda r: (r.review_id, r.review_version),
        )
        out = []
        for row in rows:
            if review_id is not None and row.review_id != review_id:
                continue
            if review_version is not None and row.review_version != review_version:
                continue
            if request_id is not None and row.request_id != request_id:
                continue
            if status is not None and row.status != status:
                continue
            out.append(self._review_payload(row))
        return {"reviews": out, "count": len(out)}


TOOL_CLASS = PiedmontStructural
