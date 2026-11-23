"""NorthQuill creative-production console (CL-2026-Q4 Close Faster campaign)."""

from datetime import datetime
from typing import Annotated, Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

PACKAGE_ID = "CP-2026-0914"
INITIAL_TIME = "2026-08-24T13:00:00+00:00"

AssetType = Literal["PAID_SOCIAL_IMAGE", "PAID_SEARCH_RESPONSIVE"]
ReviewDecisionValue = Literal["APPROVED", "CHANGES_REQUIRED", "REJECTED", "WITHDRAWN"]

ASSET_TYPES = ("PAID_SOCIAL_IMAGE", "PAID_SEARCH_RESPONSIVE")
REVIEW_DECISIONS = ("APPROVED", "CHANGES_REQUIRED", "REJECTED", "WITHDRAWN")


# --------------------------------------------------------------------------- #
# helpers
# --------------------------------------------------------------------------- #
def _parse_instant(value: str) -> datetime:
    text = value[:-1] + "+00:00" if value.endswith("Z") else value
    moment = datetime.fromisoformat(text)
    if moment.tzinfo is None:
        raise ValueError("naive")
    return moment


class _Refusal(Exception):
    def __init__(self, code: str, message: str, field: Optional[str] = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field

    def envelope(self) -> Dict[str, str]:
        error = {"code": self.code, "message": self.message}
        if self.field is not None:
            error["field"] = self.field
        return {"error": error}


def _require_str(value, field: str, allow_empty: bool = False) -> str:
    if not isinstance(value, str):
        raise _Refusal("INVALID_INPUT", f"{field} must be a string; received {type(value).__name__}.", field)
    if not allow_empty and value == "":
        raise _Refusal("INVALID_INPUT", f"{field} must not be empty.", field)
    return value


def _require_int(value, field: str, minimum: Optional[int] = None) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise _Refusal("INVALID_INPUT", f"{field} must be an integer; received {type(value).__name__}.", field)
    if minimum is not None and value < minimum:
        raise _Refusal("INVALID_INPUT", f"{field} must be at least {minimum}; received {value}.", field)
    return value


def _require_bool(value, field: str) -> bool:
    if not isinstance(value, bool):
        raise _Refusal("INVALID_INPUT", f"{field} must be a boolean; received {type(value).__name__}.", field)
    return value


def _require_str_list(value, field: str) -> List[str]:
    if not isinstance(value, list):
        raise _Refusal("INVALID_INPUT", f"{field} must be an array of strings.", field)
    out: List[str] = []
    for index, item in enumerate(value):
        if not isinstance(item, str):
            raise _Refusal("INVALID_INPUT", f"{field}[{index}] must be a string; received {type(item).__name__}.", field)
        out.append(item)
    return out


# --------------------------------------------------------------------------- #
# schema
# --------------------------------------------------------------------------- #
class BriefDeliverable(BaseModel):
    asset_type: AssetType = Field(default="PAID_SOCIAL_IMAGE", description="PAID_SOCIAL_IMAGE or PAID_SEARCH_RESPONSIVE.")
    quantity: int = Field(default=0, ge=0, description="Non-negative count of assets of this type and aspect ratio.")
    aspect_ratio: str = Field(default="", description="Aspect ratio string from the brief, such as 1:1 or 1.91:1; preserved verbatim.")


class DraftAsset(BaseModel):
    asset_id: str = Field(default="", description="Creative slot identifier, stable across revisions, unique within a draft.")
    asset_type: AssetType = Field(default="PAID_SOCIAL_IMAGE", description="PAID_SOCIAL_IMAGE or PAID_SEARCH_RESPONSIVE.")
    aspect_ratio: str = Field(default="", description="Aspect ratio of the produced asset, preserved from the brief deliverable.")
    file_name: str = Field(default="", description="Display file name of the produced asset.")
    asset_url: str = Field(default="", description="Locator URL of the produced asset; not a binary upload.")


class ManifestAsset(BaseModel):
    asset_id: str = Field(default="", description="Creative slot identifier carried on the wire.")
    asset_type: AssetType = Field(default="PAID_SOCIAL_IMAGE", description="PAID_SOCIAL_IMAGE or PAID_SEARCH_RESPONSIVE.")
    file_name: str = Field(default="", description="Display file name carried on the wire.")
    asset_url: str = Field(default="", description="Asset locator URL carried on the wire.")


class CreativeBriefVersion(BaseModel):
    brief_id: str = Field(default="", description="Stable brief identifier from Lantern Studio, such as CL-CREATIVE-BRIEF-01.")
    brief_version: int = Field(default=1, ge=1, description="Integer version number; the highest version for a brief_id is current.")
    predecessor_version: Optional[int] = Field(default=None, description="Prior brief_version; null only at version 1.")
    campaign_id: str = Field(default="", description="Campaign identifier copied verbatim from the wire.")
    plan_id: str = Field(default="", description="Plan identifier cited by the brief; copied verbatim, never decided here.")
    plan_version: int = Field(default=1, description="Plan version cited by the brief; copied verbatim.")
    audience_segment_id: str = Field(default="", description="Audience segment ID copied verbatim; eligibility and consent stay with the client.")
    deliverables: List[BriefDeliverable] = Field(default_factory=list, description="Required production set: asset_type, quantity and aspect_ratio.")
    key_message: str = Field(default="", description="Lead claim or message that must appear in claims_reviewed at review export.")
    mandatory_disclosure: str = Field(default="", description="Disclosure text from the brief; stored for production and reviewer use.")
    due_at: str = Field(default="", description="Production target instant; a later submission is accepted and flagged late, never refused.")
    status: Literal["SENT", "WITHDRAWN"] = Field(default="SENT", description="SENT or WITHDRAWN as received; a withdrawal is a new version.")
    sent_at: str = Field(default="", description="Instant the agency sent this version; no package may be submitted before it.")


class CreativeDraft(BaseModel):
    draft_id: str = Field(default="", description="Local draft identifier returned by create_creative_draft.")
    package_id: str = Field(default=PACKAGE_ID, description="Shared package business ID CP-2026-0914 for this campaign's lineage.")
    brief_id: str = Field(default="", description="Imported brief identifier the draft is built against.")
    brief_version: int = Field(default=1, ge=1, description="Imported brief version the draft is built against.")
    predecessor_version: Optional[int] = Field(default=None, description="Null for the first package version; otherwise the package version being revised.")
    campaign_id: str = Field(default="", description="Campaign identifier derived from the selected brief.")
    audience_segment_id: str = Field(default="", description="Audience segment ID derived from the selected brief and copied verbatim.")
    claims_reviewed: List[str] = Field(default_factory=list, description="Claims to submit for review; export requires the brief key message.")
    assets: List[DraftAsset] = Field(default_factory=list, description="Produced assets with a unique asset_id per draft.")
    status: Literal["DRAFT", "EXPORTED", "DISCARDED"] = Field(default="DRAFT", description="Only DRAFT drafts are editable and exportable.")
    exported_package_version: Optional[int] = Field(default=None, description="Package version allocated by export_creative_package; null until submitted.")


class PackageVersion(BaseModel):
    package_id: str = Field(default=PACKAGE_ID, description="Shared package business ID CP-2026-0914.")
    package_version: int = Field(default=1, ge=1, description="Integer version number; the highest package_version is current.")
    predecessor_version: Optional[int] = Field(default=None, description="Prior package_version; null only at version 1.")
    handoff: Literal["REVIEW_SUBMISSION", "FINAL_DELIVERY"] = Field(default="REVIEW_SUBMISSION", description="Local discriminator for which handoff wire this row is.")
    brief_id: str = Field(default="", description="Brief identifier the version was built against.")
    brief_version: int = Field(default=1, ge=1, description="Brief version the version was built against.")
    campaign_id: str = Field(default="", description="Campaign identifier copied from the brief.")
    audience_segment_id: str = Field(default="", description="Audience segment identifier copied from the brief.")
    asset_count: int = Field(default=0, ge=0, description="Asset count equal to the manifest length and the brief deliverable total.")
    asset_manifest: List[ManifestAsset] = Field(default_factory=list, description="Exact manifest sent on this handoff.")
    claims_reviewed: List[str] = Field(default_factory=list, description="Review-submission rows only; non-empty and containing the brief key message.")
    submitted_at: Optional[str] = Field(default=None, description="Review-submission rows only; instant stamped from current_time at export.")
    review_id: Optional[str] = Field(default=None, description="Final-delivery rows only; cited ClearSign review identifier.")
    review_version: Optional[int] = Field(default=None, description="Final-delivery rows only; cited ClearSign review version.")
    review_decision: Optional[ReviewDecisionValue] = Field(default=None, description="Final-delivery rows only; APPROVED for FINAL, repeated on a retraction.")
    approved_at: Optional[str] = Field(default=None, description="Final-delivery rows only; equal to the cited review decision's reviewed_at.")
    status: Literal["FOR_REVIEW", "FINAL", "SUPERSEDED", "WITHDRAWN"] = Field(default="FOR_REVIEW", description="Lifecycle snapshot for this send.")
    late_vs_brief_due: bool = Field(default=False, description="Review-submission rows only; true when submitted_at is after the cited brief due_at.")


class ReviewDecision(BaseModel):
    review_id: str = Field(default="", description="Stable ClearSign review-round identifier, such as REV-CP-2026-0914-01.")
    review_version: int = Field(default=1, ge=1, description="Integer version number for the review_id; the highest is current when its status is CURRENT.")
    predecessor_version: Optional[int] = Field(default=None, description="Prior review_version; null only at version 1.")
    package_id: str = Field(default=PACKAGE_ID, description="Package business ID reviewed.")
    package_version: int = Field(default=1, ge=1, description="Exact package version reviewed; the decision authorizes only this version.")
    decision: ReviewDecisionValue = Field(default="APPROVED", description="APPROVED, CHANGES_REQUIRED, REJECTED or WITHDRAWN as received.")
    required_changes: List[str] = Field(default_factory=list, description="Change instructions; may be empty, never null.")
    reviewed_at: str = Field(default="", description="Instant the decision was reviewed; never after current_time.")
    reviewer: str = Field(default="", description="Reviewer role or name from ClearSign.")
    status: Literal["CURRENT", "SUPERSEDED"] = Field(default="CURRENT", description="CURRENT or SUPERSEDED exactly as received.")


class MainModel(BaseModel):
    current_time: str = Field(default=INITIAL_TIME, description="Current world instant in ISO 8601; tools stamp new records from it.")
    briefs: Dict[str, CreativeBriefVersion] = Field(default_factory=dict, description="Received creative brief versions keyed by brief_id and version.")
    drafts: Dict[str, CreativeDraft] = Field(default_factory=dict, description="Local creative drafts keyed by draft_id.")
    package_versions: Dict[str, PackageVersion] = Field(default_factory=dict, description="Immutable sent package wires keyed by package version and handoff.")
    review_decisions: Dict[str, ReviewDecision] = Field(default_factory=dict, description="Received ClearSign review decisions keyed by review_id and version.")
    draft_seq: int = Field(default=0, ge=0, description="Last issued local draft sequence number.")


DATABASE_SCHEMA = [
    BriefDeliverable,
    DraftAsset,
    ManifestAsset,
    CreativeBriefVersion,
    CreativeDraft,
    PackageVersion,
    ReviewDecision,
    MainModel,
]


AUTHORING_POLICY = {
    "seed": ["/briefs", "/drafts", "/package_versions", "/review_decisions"],
    "advance": ["/review_decisions"],
    "protected": ["/current_time", "/draft_seq"],
    "collections": {
        "/drafts": {"key": "draft_id", "counter": "/draft_seq", "counter_prefix": "DRAFT-"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance edits to the NorthQuill state."""

    def rows(state: dict, key: str) -> dict:
        value = state.get(key) or {}
        return value if isinstance(value, dict) else {}

    def version_of(row: dict, label: str, key: str) -> int:
        value = row.get(key)
        if isinstance(value, bool) or not isinstance(value, int) or value < 1:
            raise ValueError(f"{label} field {key} must be a positive integer, got {value!r}")
        return value

    for key, row in rows(after, "briefs").items():
        version = version_of(row, f"brief {key}", "brief_version")
        predecessor = row.get("predecessor_version")
        if version == 1:
            if predecessor is not None:
                raise ValueError(f"brief {key} field predecessor_version must be null at version 1, got {predecessor!r}")
        elif predecessor != version - 1:
            raise ValueError(f"brief {key} field predecessor_version must equal {version - 1}, got {predecessor!r}")

    for key, row in rows(after, "review_decisions").items():
        version = version_of(row, f"review decision {key}", "review_version")
        predecessor = row.get("predecessor_version")
        if version == 1:
            if predecessor is not None:
                raise ValueError(f"review decision {key} field predecessor_version must be null at version 1, got {predecessor!r}")
        elif predecessor != version - 1:
            raise ValueError(f"review decision {key} field predecessor_version must equal {version - 1}, got {predecessor!r}")

    for key, row in rows(after, "package_versions").items():
        version = version_of(row, f"package wire {key}", "package_version")
        predecessor = row.get("predecessor_version")
        if version == 1:
            if predecessor is not None:
                raise ValueError(f"package wire {key} field predecessor_version must be null at version 1, got {predecessor!r}")
        elif predecessor != version - 1:
            raise ValueError(f"package wire {key} field predecessor_version must equal {version - 1}, got {predecessor!r}")
        manifest = row.get("asset_manifest") or []
        if row.get("asset_count") != len(manifest):
            raise ValueError(
                f"package wire {key} field asset_count must equal the {len(manifest)} manifest entries, got {row.get('asset_count')!r}"
            )

    for draft_id, row in rows(after, "drafts").items():
        exported = row.get("status") == "EXPORTED"
        if exported != (row.get("exported_package_version") is not None):
            raise ValueError(
                f"draft {draft_id} field exported_package_version must be an integer exactly when status is EXPORTED"
            )

    if mode == "advance":
        for collection in ("briefs", "review_decisions", "package_versions"):
            previous = rows(before, collection)
            for key, row in rows(after, collection).items():
                if key in previous and previous[key] != row:
                    raise ValueError(
                        f"{collection} entry {key} is an immutable committed wire and cannot be rewritten; send a new version instead"
                    )


# --------------------------------------------------------------------------- #
# environment
# --------------------------------------------------------------------------- #
class NorthQuill:
    """Creative-production console for NorthQuill's CL-2026-Q4 creative work."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # -------------------------- internal helpers -------------------------- #
    @staticmethod
    def _instant(value: str, field: str) -> datetime:
        if not isinstance(value, str):
            raise _Refusal("INVALID_TIMESTAMP", f"{field} must be an ISO 8601 date-time string.", field)
        try:
            return _parse_instant(value)
        except ValueError:
            raise _Refusal(
                "INVALID_TIMESTAMP",
                f"{field} must be a timezone-aware ISO 8601 instant such as 2026-09-01T17:00:00Z; received {value!r}.",
                field,
            )

    def _now(self) -> datetime:
        return self._instant(self.config.current_time, "current_time")

    @staticmethod
    def _brief_key(brief_id: str, version: int) -> str:
        return f"{brief_id}#{version:04d}"

    @staticmethod
    def _review_key(review_id: str, version: int) -> str:
        return f"{review_id}#{version:04d}"

    @staticmethod
    def _wire_key(version: int, handoff: str) -> str:
        return f"{PACKAGE_ID}#{version:04d}#{handoff}"

    def _brief(self, brief_id: str, version: int) -> Optional[CreativeBriefVersion]:
        return self.config.briefs.get(self._brief_key(brief_id, version))

    def _brief_versions(self, brief_id: str) -> List[int]:
        return sorted(
            row.brief_version for row in self.config.briefs.values() if row.brief_id == brief_id
        )

    def _current_brief(self, brief_id: str) -> Optional[CreativeBriefVersion]:
        versions = self._brief_versions(brief_id)
        if not versions:
            return None
        return self._brief(brief_id, versions[-1])

    def _review(self, review_id: str, version: int) -> Optional[ReviewDecision]:
        return self.config.review_decisions.get(self._review_key(review_id, version))

    def _review_versions(self, review_id: str) -> List[int]:
        return sorted(
            row.review_version for row in self.config.review_decisions.values() if row.review_id == review_id
        )

    def _review_current(self, row: ReviewDecision) -> bool:
        versions = self._review_versions(row.review_id)
        return bool(versions) and row.review_version == versions[-1] and row.status == "CURRENT"

    def _current_reviews_for(self, package_version: int) -> List[ReviewDecision]:
        return [
            row
            for row in self.config.review_decisions.values()
            if self._review_current(row)
            and row.package_id == PACKAGE_ID
            and row.package_version == package_version
        ]

    def _versions(self) -> List[int]:
        return sorted(
            row.package_version for row in self.config.package_versions.values() if row.package_id == PACKAGE_ID
        )

    def _submission(self, version: int) -> Optional[PackageVersion]:
        return self.config.package_versions.get(self._wire_key(version, "REVIEW_SUBMISSION"))

    def _final(self, version: int) -> Optional[PackageVersion]:
        return self.config.package_versions.get(self._wire_key(version, "FINAL_DELIVERY"))

    def _current_wire(self) -> Optional[PackageVersion]:
        versions = self._versions()
        if not versions:
            return None
        highest = versions[-1]
        final_wire = self._final(highest)
        if final_wire is not None:
            return final_wire
        return self._submission(highest)

    # ---------------------------- serializers ---------------------------- #
    @staticmethod
    def _brief_wire(row: CreativeBriefVersion) -> dict:
        return {
            "brief_id": row.brief_id,
            "brief_version": row.brief_version,
            "predecessor_version": row.predecessor_version,
            "campaign_id": row.campaign_id,
            "plan_id": row.plan_id,
            "plan_version": row.plan_version,
            "audience_segment_id": row.audience_segment_id,
            "deliverables": [item.model_dump() for item in row.deliverables],
            "key_message": row.key_message,
            "mandatory_disclosure": row.mandatory_disclosure,
            "due_at": row.due_at,
            "status": row.status,
            "sent_at": row.sent_at,
        }

    @staticmethod
    def _draft_wire(row: CreativeDraft) -> dict:
        return {
            "draft_id": row.draft_id,
            "package_id": row.package_id,
            "brief_id": row.brief_id,
            "brief_version": row.brief_version,
            "predecessor_version": row.predecessor_version,
            "campaign_id": row.campaign_id,
            "audience_segment_id": row.audience_segment_id,
            "claims_reviewed": list(row.claims_reviewed),
            "assets": [item.model_dump() for item in row.assets],
            "status": row.status,
            "exported_package_version": row.exported_package_version,
        }

    @staticmethod
    def _review_wire(row: ReviewDecision) -> dict:
        return {
            "review_id": row.review_id,
            "review_version": row.review_version,
            "predecessor_version": row.predecessor_version,
            "package_id": row.package_id,
            "package_version": row.package_version,
            "decision": row.decision,
            "required_changes": list(row.required_changes),
            "reviewed_at": row.reviewed_at,
            "reviewer": row.reviewer,
            "status": row.status,
        }

    @staticmethod
    def _submission_wire(row: PackageVersion) -> dict:
        return {
            "package_id": row.package_id,
            "package_version": row.package_version,
            "predecessor_version": row.predecessor_version,
            "brief_id": row.brief_id,
            "brief_version": row.brief_version,
            "campaign_id": row.campaign_id,
            "audience_segment_id": row.audience_segment_id,
            "asset_count": row.asset_count,
            "asset_manifest": [item.model_dump() for item in row.asset_manifest],
            "claims_reviewed": list(row.claims_reviewed),
            "submitted_at": row.submitted_at,
            "status": row.status,
        }

    @staticmethod
    def _final_wire(row: PackageVersion) -> dict:
        return {
            "package_id": row.package_id,
            "package_version": row.package_version,
            "predecessor_version": row.predecessor_version,
            "brief_id": row.brief_id,
            "brief_version": row.brief_version,
            "campaign_id": row.campaign_id,
            "audience_segment_id": row.audience_segment_id,
            "review_id": row.review_id,
            "review_version": row.review_version,
            "review_decision": row.review_decision,
            "asset_count": row.asset_count,
            "asset_manifest": [item.model_dump() for item in row.asset_manifest],
            "approved_at": row.approved_at,
            "status": row.status,
        }

    # -------------------------- parsing helpers -------------------------- #
    def _parse_deliverables(self, raw) -> List[BriefDeliverable]:
        if not isinstance(raw, list):
            raise _Refusal("INVALID_INPUT", "deliverables must be an array of objects.", "deliverables")
        parsed: List[BriefDeliverable] = []
        for index, item in enumerate(raw):
            if not isinstance(item, dict):
                raise _Refusal("INVALID_INPUT", f"deliverables[{index}] must be an object.", "deliverables")
            asset_type = item.get("asset_type")
            if asset_type not in ASSET_TYPES:
                raise _Refusal(
                    "INVALID_ASSET_TYPE",
                    f"deliverables[{index}].asset_type must be PAID_SOCIAL_IMAGE or PAID_SEARCH_RESPONSIVE; received {asset_type!r}.",
                    "deliverables",
                )
            quantity = item.get("quantity")
            if isinstance(quantity, bool) or not isinstance(quantity, int) or quantity < 0:
                raise _Refusal(
                    "INVALID_INPUT",
                    f"deliverables[{index}].quantity must be a non-negative integer; received {quantity!r}.",
                    "deliverables",
                )
            aspect_ratio = item.get("aspect_ratio")
            if not isinstance(aspect_ratio, str) or aspect_ratio == "":
                raise _Refusal(
                    "INVALID_INPUT",
                    f"deliverables[{index}].aspect_ratio must be a non-empty string such as 1:1.",
                    "deliverables",
                )
            parsed.append(
                BriefDeliverable(asset_type=asset_type, quantity=quantity, aspect_ratio=aspect_ratio)
            )
        return parsed

    def _parse_assets(self, raw, field: str = "assets") -> List[DraftAsset]:
        if not isinstance(raw, list):
            raise _Refusal("INVALID_INPUT", f"{field} must be an array of objects.", field)
        parsed: List[DraftAsset] = []
        seen: List[str] = []
        for index, item in enumerate(raw):
            if not isinstance(item, dict):
                raise _Refusal("INVALID_INPUT", f"{field}[{index}] must be an object.", field)
            asset_id = item.get("asset_id")
            if not isinstance(asset_id, str) or asset_id == "":
                raise _Refusal("INVALID_INPUT", f"{field}[{index}].asset_id must be a non-empty string.", field)
            if asset_id in seen:
                raise _Refusal(
                    "DUPLICATE_ASSET_ID",
                    f"{field}[{index}].asset_id {asset_id} is already used in this package; every asset_id must be unique.",
                    field,
                )
            seen.append(asset_id)
            asset_type = item.get("asset_type")
            if asset_type not in ASSET_TYPES:
                raise _Refusal(
                    "INVALID_ASSET_TYPE",
                    f"{field}[{index}].asset_type must be PAID_SOCIAL_IMAGE or PAID_SEARCH_RESPONSIVE; received {asset_type!r}.",
                    field,
                )
            aspect_ratio = item.get("aspect_ratio")
            if not isinstance(aspect_ratio, str) or aspect_ratio == "":
                raise _Refusal("INVALID_INPUT", f"{field}[{index}].aspect_ratio must be a non-empty string such as 1:1.", field)
            file_name = item.get("file_name")
            if not isinstance(file_name, str) or file_name == "":
                raise _Refusal("INVALID_INPUT", f"{field}[{index}].file_name must be a non-empty string.", field)
            asset_url = item.get("asset_url")
            if not isinstance(asset_url, str) or asset_url == "":
                raise _Refusal("INVALID_INPUT", f"{field}[{index}].asset_url must be a non-empty string.", field)
            parsed.append(
                DraftAsset(
                    asset_id=asset_id,
                    asset_type=asset_type,
                    aspect_ratio=aspect_ratio,
                    file_name=file_name,
                    asset_url=asset_url,
                )
            )
        return parsed

    @staticmethod
    def _coverage(assets: List[DraftAsset]) -> Dict[tuple, int]:
        counts: Dict[tuple, int] = {}
        for asset in assets:
            key = (asset.asset_type, asset.aspect_ratio)
            counts[key] = counts.get(key, 0) + 1
        return counts

    @staticmethod
    def _required_coverage(deliverables: List[BriefDeliverable]) -> Dict[tuple, int]:
        counts: Dict[tuple, int] = {}
        for item in deliverables:
            key = (item.asset_type, item.aspect_ratio)
            counts[key] = counts.get(key, 0) + item.quantity
        return counts

    def _check_coverage(self, brief: CreativeBriefVersion, assets: List[DraftAsset]) -> None:
        required = self._required_coverage(brief.deliverables)
        produced = self._coverage(assets)
        keys = sorted(set(required) | set(produced))
        mismatch = [key for key in keys if required.get(key, 0) != produced.get(key, 0)]
        if mismatch:
            expected = ", ".join(f"{key[0]} {key[1]} x{required.get(key, 0)}" for key in keys)
            actual = ", ".join(f"{key[0]} {key[1]} x{produced.get(key, 0)}" for key in keys)
            raise _Refusal(
                "DELIVERABLE_MISMATCH",
                f"Package assets do not match the brief deliverables. Brief requires: {expected}. Draft contains: {actual}.",
                "assets",
            )
        if len(assets) != sum(item.quantity for item in brief.deliverables):
            raise _Refusal(
                "DELIVERABLE_MISMATCH",
                f"Package has {len(assets)} assets but the brief requires {sum(item.quantity for item in brief.deliverables)}.",
                "assets",
            )

    def _check_revision_basis(self, predecessor: int, brief: CreativeBriefVersion) -> int:
        versions = self._versions()
        if not versions:
            raise _Refusal(
                "NO_PACKAGE",
                f"Package {PACKAGE_ID} has no sent version yet; predecessor_version must be null for version 1.",
                "predecessor_version",
            )
        highest = versions[-1]
        if predecessor != highest:
            raise _Refusal(
                "INVALID_PREDECESSOR",
                f"predecessor_version {predecessor} is not the highest sent package version {highest}.",
                "predecessor_version",
            )
        submission = self._submission(predecessor)
        if submission is None or submission.status != "FOR_REVIEW":
            raise _Refusal(
                "INVALID_PREDECESSOR",
                f"Package version {predecessor} has no FOR_REVIEW review submission; only a version awaiting review can be revised.",
                "predecessor_version",
            )
        if self._final(predecessor) is not None:
            raise _Refusal(
                "INVALID_PREDECESSOR",
                f"Package version {predecessor} already has a final delivery wire and cannot be revised.",
                "predecessor_version",
            )
        current = self._current_reviews_for(predecessor)
        changes = any(row.decision in ("CHANGES_REQUIRED", "REJECTED") for row in current)
        new_round = any(row.decision == "APPROVED" for row in current) and (
            brief.brief_id,
            brief.brief_version,
        ) != (submission.brief_id, submission.brief_version)
        if not changes and not new_round:
            raise _Refusal(
                "REVISION_NOT_AUTHORIZED",
                (
                    f"No current received review decision authorizes revising package version {predecessor}; "
                    "a current CHANGES_REQUIRED or REJECTED decision naming it is required "
                    "(or an APPROVED decision when a newer brief version opened a new review round)."
                ),
                "predecessor_version",
            )
        return predecessor + 1

    def _alloc_draft_id(self, state: dict) -> str:
        sequence = int(state.get("draft_seq") or 0)
        existing = state.get("drafts") or {}
        while True:
            sequence += 1
            candidate = f"DRAFT-{sequence:04d}"
            if candidate not in existing:
                state["draft_seq"] = sequence
                return candidate

    # ------------------------------- tools ------------------------------- #
    @tool
    def import_creative_brief(
        self,
        brief_id: str,
        brief_version: int,
        predecessor_version: Optional[int],
        campaign_id: str,
        plan_id: str,
        plan_version: int,
        audience_segment_id: str,
        deliverables: List[dict],
        key_message: str,
        mandatory_disclosure: str,
        due_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        status: Literal["SENT", "WITHDRAWN"],
        sent_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
    ) -> dict:
        """Receive and store one versioned creative brief from Lantern Studio.

        The received version becomes current when it is the highest brief_version for its brief_id;
        earlier versions stay readable. A WITHDRAWN version, a version gap, a predecessor sent later
        than this version, a sent_at after current_time, or an exact duplicate is refused with no write.

        Args:
            brief_id: Stable brief identifier from Lantern Studio, e.g. CL-CREATIVE-BRIEF-01.
            brief_version: Version number >= 1; the highest for the brief_id becomes current.
            predecessor_version: Prior brief_version; must be null at version 1 and otherwise equal the current highest version.
            campaign_id: Campaign identifier copied verbatim, e.g. CL-2026-Q4.
            plan_id: Plan identifier cited by the brief; copied verbatim.
            plan_version: Plan version cited by the brief; copied verbatim.
            audience_segment_id: Audience segment ID copied verbatim; not validated here.
            deliverables: Array of {asset_type, quantity, aspect_ratio} defining the required production set.
            key_message: Lead claim that must appear in claims_reviewed at review export.
            mandatory_disclosure: Disclosure text stored for production and reviewer use.
            due_at: Timezone-aware ISO 8601 production target; late submissions are accepted and flagged.
            status: SENT or WITHDRAWN; a withdrawal arrives as a new version.
            sent_at: Timezone-aware ISO 8601 instant the agency sent this version; not after current_time.

        Returns:
            The stored brief wire with all received fields unchanged, or an error envelope when the version is refused.
            Use list_creative_briefs to confirm the current brief version before drafting.
        """
        try:
            _require_str(brief_id, "brief_id")
            _require_int(brief_version, "brief_version", minimum=1)
            _require_str(campaign_id, "campaign_id")
            _require_str(plan_id, "plan_id")
            _require_int(plan_version, "plan_version")
            _require_str(audience_segment_id, "audience_segment_id")
            _require_str(key_message, "key_message", allow_empty=True)
            _require_str(mandatory_disclosure, "mandatory_disclosure", allow_empty=True)
            if status not in ("SENT", "WITHDRAWN"):
                raise _Refusal("INVALID_INPUT", f"status must be SENT or WITHDRAWN; received {status!r}.", "status")
            parsed_deliverables = self._parse_deliverables(deliverables)
            due_moment = self._instant(due_at, "due_at")
            sent_moment = self._instant(sent_at, "sent_at")
            if sent_moment > self._now():
                raise _Refusal(
                    "FUTURE_TIMESTAMP",
                    f"sent_at {sent_at} is after current_time {self.config.current_time}.",
                    "sent_at",
                )
            if predecessor_version is not None:
                _require_int(predecessor_version, "predecessor_version", minimum=1)

            existing = self._brief_versions(brief_id)
            if brief_version in existing:
                raise _Refusal(
                    "DUPLICATE_IMPORT",
                    f"Creative brief {brief_id} version {brief_version} has already been received.",
                    "brief_version",
                )
            if brief_version == 1:
                if predecessor_version is not None:
                    raise _Refusal(
                        "VERSION_CHAIN_INVALID",
                        f"brief {brief_id} version 1 must carry predecessor_version null; received {predecessor_version}.",
                        "predecessor_version",
                    )
                if existing:
                    raise _Refusal(
                        "VERSION_CHAIN_INVALID",
                        f"brief {brief_id} already has versions {existing}; version 1 can no longer be imported.",
                        "brief_version",
                    )
            else:
                if not existing:
                    raise _Refusal(
                        "VERSION_CHAIN_INVALID",
                        f"brief {brief_id} has no earlier version; only version 1 with predecessor_version null can open the chain.",
                        "predecessor_version",
                    )
                highest = existing[-1]
                if predecessor_version != highest:
                    raise _Refusal(
                        "VERSION_CHAIN_INVALID",
                        f"brief {brief_id} predecessor_version must be the current highest version {highest}; received {predecessor_version}.",
                        "predecessor_version",
                    )
                if brief_version != highest + 1:
                    raise _Refusal(
                        "VERSION_CHAIN_INVALID",
                        f"brief {brief_id} version must be {highest + 1} after version {highest}; received {brief_version}.",
                        "brief_version",
                    )
                previous = self._brief(brief_id, highest)
                if previous is not None and self._instant(previous.sent_at, "sent_at") > sent_moment:
                    raise _Refusal(
                        "TIMESTAMP_ORDER",
                        f"sent_at {sent_at} precedes the predecessor version's sent_at {previous.sent_at}.",
                        "sent_at",
                    )

            record = CreativeBriefVersion(
                brief_id=brief_id,
                brief_version=brief_version,
                predecessor_version=predecessor_version,
                campaign_id=campaign_id,
                plan_id=plan_id,
                plan_version=plan_version,
                audience_segment_id=audience_segment_id,
                deliverables=parsed_deliverables,
                key_message=key_message,
                mandatory_disclosure=mandatory_disclosure,
                due_at=due_at,
                status=status,
                sent_at=sent_at,
            )
            _ = due_moment

            state = self.config.model_dump()
            state["briefs"][self._brief_key(brief_id, brief_version)] = record.model_dump()
            self.config = MainModel(**state)
            return self._brief_wire(record)
        except _Refusal as refusal:
            return refusal.envelope()

    @tool
    def list_creative_briefs(
        self,
        brief_id: Optional[str] = None,
        brief_version: Optional[int] = None,
        current_only: bool = False,
    ) -> dict:
        """List imported creative brief versions with every received wire field.

        Read-only. Rows are ordered by brief_id then brief_version ascending and are not paginated.

        Args:
            brief_id: Optional exact brief_id filter.
            brief_version: Optional exact brief_version filter.
            current_only: When true, return only rows whose is_current flag is true; defaults to false.

        Returns:
            {briefs: [...], count: n} where each brief carries its wire fields plus local is_current (true for the
            highest brief_version of its brief_id). An empty array means nothing matched.
        """
        try:
            if brief_id is not None:
                _require_str(brief_id, "brief_id")
            if brief_version is not None:
                _require_int(brief_version, "brief_version", minimum=1)
            _require_bool(current_only, "current_only")

            rows: List[dict] = []
            for record in sorted(
                self.config.briefs.values(), key=lambda item: (item.brief_id, item.brief_version)
            ):
                if brief_id is not None and record.brief_id != brief_id:
                    continue
                if brief_version is not None and record.brief_version != brief_version:
                    continue
                versions = self._brief_versions(record.brief_id)
                is_current = bool(versions) and record.brief_version == versions[-1]
                if current_only and not is_current:
                    continue
                row = self._brief_wire(record)
                row["is_current"] = is_current
                rows.append(row)
            return {"briefs": rows, "count": len(rows)}
        except _Refusal as refusal:
            return refusal.envelope()

    @tool
    def create_creative_draft(
        self,
        brief_id: str,
        brief_version: int,
        claims_reviewed: List[str],
        assets: List[dict],
        predecessor_version: Optional[int] = None,
    ) -> dict:
        """Create an unsent local creative draft against the current imported brief.

        No package version is allocated until the draft is exported. The brief must be imported, current
        and not WITHDRAWN. Omit predecessor_version for the first package version; otherwise it must be the
        highest sent package version awaiting review and authorised by a current received review decision.
        The draft may be incomplete; deliverable and claim checks run at export.

        Args:
            brief_id: Imported brief_id, e.g. CL-CREATIVE-BRIEF-01.
            brief_version: Imported brief_version that must be the current, non-WITHDRAWN version.
            claims_reviewed: Array of claim strings to submit; may be empty until export.
            assets: Array of {asset_id, asset_type, aspect_ratio, file_name, asset_url}; asset_id unique per draft.
            predecessor_version: Null for the first package version, otherwise the package version being revised.

        Returns:
            The stored draft: draft_id (local DRAFT-#### handle), package_id CP-2026-0914, brief and campaign
            fields copied from the brief, assets, claims_reviewed, status DRAFT and exported_package_version null.
        """
        try:
            _require_str(brief_id, "brief_id")
            _require_int(brief_version, "brief_version", minimum=1)
            parsed_claims = _require_str_list(claims_reviewed, "claims_reviewed")
            parsed_assets = self._parse_assets(assets, "assets")
            if predecessor_version is not None:
                _require_int(predecessor_version, "predecessor_version", minimum=1)

            brief = self._brief(brief_id, brief_version)
            if brief is None:
                raise _Refusal(
                    "BRIEF_NOT_FOUND",
                    f"Creative brief {brief_id} version {brief_version} has not been imported; use list_creative_briefs.",
                    "brief_version",
                )
            current = self._current_brief(brief_id)
            if current is None or current.brief_version != brief_version:
                current_version = current.brief_version if current is not None else "none"
                raise _Refusal(
                    "BRIEF_NOT_CURRENT",
                    f"Brief {brief_id} version {current_version} is current; build the draft against the current version.",
                    "brief_version",
                )
            if brief.status == "WITHDRAWN":
                raise _Refusal(
                    "BRIEF_WITHDRAWN",
                    f"Brief {brief_id} version {brief_version} is WITHDRAWN and cannot be used for a draft.",
                    "brief_version",
                )
            if predecessor_version is None:
                if self._versions():
                    raise _Refusal(
                        "PREDECESSOR_REQUIRED",
                        f"Package {PACKAGE_ID} version {self._versions()[-1]} already exists; a new draft must name predecessor_version.",
                        "predecessor_version",
                    )
            else:
                self._check_revision_basis(predecessor_version, brief)

            state = self.config.model_dump()
            draft_id = self._alloc_draft_id(state)
            draft = CreativeDraft(
                draft_id=draft_id,
                package_id=PACKAGE_ID,
                brief_id=brief.brief_id,
                brief_version=brief.brief_version,
                predecessor_version=predecessor_version,
                campaign_id=brief.campaign_id,
                audience_segment_id=brief.audience_segment_id,
                claims_reviewed=parsed_claims,
                assets=parsed_assets,
                status="DRAFT",
                exported_package_version=None,
            )
            state["drafts"][draft_id] = draft.model_dump()
            self.config = MainModel(**state)
            return self._draft_wire(draft)
        except _Refusal as refusal:
            return refusal.envelope()

    @tool
    def update_creative_draft(
        self,
        draft_id: str,
        claims_reviewed: Optional[List[str]] = None,
        assets: Optional[List[dict]] = None,
    ) -> dict:
        """Replace the claims or assets of an unsent draft before export.

        The draft must exist with status DRAFT. Supplied arrays replace the prior value; the brief and
        predecessor are immutable on a draft. An update that supplies neither array is refused with no write.

        Args:
            draft_id: Local draft handle from create_creative_draft or list_creative_drafts.
            claims_reviewed: Optional replacement array of claim strings; may be empty.
            assets: Optional replacement array of {asset_id, asset_type, aspect_ratio, file_name, asset_url}; asset_id unique per draft.

        Returns:
            The updated draft with its draft_id, brief and campaign fields, claims_reviewed, assets, status DRAFT
            and exported_package_version null.
        """
        try:
            _require_str(draft_id, "draft_id")
            if claims_reviewed is None and assets is None:
                raise _Refusal(
                    "EMPTY_UPDATE",
                    "Supply claims_reviewed and/or assets to replace; both were omitted.",
                    "claims_reviewed",
                )
            state = self.config.model_dump()
            record = self.config.drafts.get(draft_id)
            if record is None:
                raise _Refusal(
                    "DRAFT_NOT_FOUND",
                    f"Draft {draft_id} does not exist; use list_creative_drafts to find a DRAFT draft_id.",
                    "draft_id",
                )
            if record.status != "DRAFT":
                raise _Refusal(
                    "DRAFT_NOT_EDITABLE",
                    f"Draft {draft_id} has status {record.status}; only DRAFT drafts can be updated.",
                    "draft_id",
                )
            updated = CreativeDraft(**record.model_dump())
            if claims_reviewed is not None:
                updated.claims_reviewed = _require_str_list(claims_reviewed, "claims_reviewed")
            if assets is not None:
                updated.assets = self._parse_assets(assets, "assets")
            state["drafts"][draft_id] = updated.model_dump()
            self.config = MainModel(**state)
            return self._draft_wire(updated)
        except _Refusal as refusal:
            return refusal.envelope()

    @tool
    def discard_creative_draft(self, draft_id: str) -> dict:
        """Discard an unsent draft without creating or consuming a package version.

        The draft must exist with status DRAFT; it is set to DISCARDED and can no longer be updated or
        exported. No peer wire is created.

        Args:
            draft_id: Local draft handle from create_creative_draft or list_creative_drafts.

        Returns:
            The discarded draft with status DISCARDED, its assets, claims_reviewed and exported_package_version null.
        """
        try:
            _require_str(draft_id, "draft_id")
            state = self.config.model_dump()
            record = self.config.drafts.get(draft_id)
            if record is None:
                raise _Refusal(
                    "DRAFT_NOT_FOUND",
                    f"Draft {draft_id} does not exist; use list_creative_drafts to find a DRAFT draft_id.",
                    "draft_id",
                )
            if record.status != "DRAFT":
                raise _Refusal(
                    "DRAFT_NOT_EDITABLE",
                    f"Draft {draft_id} has status {record.status}; only DRAFT drafts can be discarded.",
                    "draft_id",
                )
            discarded = CreativeDraft(**record.model_dump())
            discarded.status = "DISCARDED"
            state["drafts"][draft_id] = discarded.model_dump()
            self.config = MainModel(**state)
            return self._draft_wire(discarded)
        except _Refusal as refusal:
            return refusal.envelope()

    @tool
    def list_creative_drafts(
        self,
        status: Optional[Literal["DRAFT", "EXPORTED", "DISCARDED"]] = None,
        brief_id: Optional[str] = None,
    ) -> dict:
        """List local creative drafts with their assets, claims and status.

        Read-only; drafts are ordered by draft_id ascending and are not paginated.

        Args:
            status: Optional status filter: DRAFT, EXPORTED or DISCARDED.
            brief_id: Optional exact brief_id filter.

        Returns:
            {drafts: [...], count: n} with all draft fields including draft_id, predecessor_version, assets,
            claims_reviewed, status and exported_package_version. Empty array when nothing matches.
        """
        try:
            if status is not None and status not in ("DRAFT", "EXPORTED", "DISCARDED"):
                raise _Refusal(
                    "INVALID_INPUT",
                    f"status must be DRAFT, EXPORTED or DISCARDED; received {status!r}.",
                    "status",
                )
            if brief_id is not None:
                _require_str(brief_id, "brief_id")
            rows: List[dict] = []
            for record in sorted(self.config.drafts.values(), key=lambda item: item.draft_id):
                if status is not None and record.status != status:
                    continue
                if brief_id is not None and record.brief_id != brief_id:
                    continue
                rows.append(self._draft_wire(record))
            return {"drafts": rows, "count": len(rows)}
        except _Refusal as refusal:
            return refusal.envelope()

    @tool
    def export_creative_package(
        self,
        draft_id: Optional[str] = None,
        withdraw_package_version: Optional[int] = None,
    ) -> dict:
        """Submit a draft as the next package version to ClearSign, or void the open review submission.

        Supply exactly one argument. For draft_id the draft must be DRAFT, its brief current and not
        WITHDRAWN, current_time at or after the brief sent_at, assets exactly covering the brief deliverables
        with unique asset_ids, and claims_reviewed non-empty and containing the brief key_message. A late
        submission is accepted and flagged. For withdraw_package_version the highest version must be an open
        FOR_REVIEW submission; a new WITHDRAWN version closes the lineage.

        Args:
            draft_id: Draft to submit; from create_creative_draft or list_creative_drafts.
            withdraw_package_version: Highest FOR_REVIEW package_version to void; from list_package_versions.

        Returns:
            The exact review-submission wire: package_id, package_version, predecessor_version, brief_id,
            brief_version, campaign_id, audience_segment_id, asset_count, asset_manifest, claims_reviewed,
            submitted_at and status FOR_REVIEW (or WITHDRAWN).
        """
        try:
            if (draft_id is None) == (withdraw_package_version is None):
                raise _Refusal(
                    "INVALID_INPUT",
                    "Supply exactly one of draft_id or withdraw_package_version.",
                    "draft_id",
                )
            state = self.config.model_dump()
            now = self._now()

            if draft_id is not None:
                _require_str(draft_id, "draft_id")
                draft = self.config.drafts.get(draft_id)
                if draft is None:
                    raise _Refusal(
                        "DRAFT_NOT_FOUND",
                        f"Draft {draft_id} does not exist; use list_creative_drafts to find a DRAFT draft_id.",
                        "draft_id",
                    )
                if draft.status != "DRAFT":
                    raise _Refusal(
                        "DRAFT_NOT_EDITABLE",
                        f"Draft {draft_id} has status {draft.status}; only DRAFT drafts can be exported.",
                        "draft_id",
                    )
                brief = self._brief(draft.brief_id, draft.brief_version)
                if brief is None:
                    raise _Refusal(
                        "BRIEF_NOT_FOUND",
                        f"Brief {draft.brief_id} version {draft.brief_version} is not held; re-import it before exporting.",
                        "brief_version",
                    )
                current_brief = self._current_brief(draft.brief_id)
                if current_brief is None or current_brief.brief_version != draft.brief_version:
                    raise _Refusal(
                        "BRIEF_NOT_CURRENT",
                        (
                            f"Brief {draft.brief_id} version {draft.brief_version} is no longer current "
                            f"(current is {current_brief.brief_version if current_brief else 'none'}); rebuild the draft."
                        ),
                        "brief_version",
                    )
                if brief.status == "WITHDRAWN":
                    raise _Refusal(
                        "BRIEF_WITHDRAWN",
                        f"Brief {draft.brief_id} version {draft.brief_version} is WITHDRAWN; no package can be submitted against it.",
                        "brief_version",
                    )
                if now < self._instant(brief.sent_at, "sent_at"):
                    raise _Refusal(
                        "TIMESTAMP_ORDER",
                        f"current_time {self.config.current_time} precedes the brief sent_at {brief.sent_at}.",
                        "sent_at",
                    )
                if draft.predecessor_version is None:
                    if self._versions():
                        raise _Refusal(
                            "PREDECESSOR_REQUIRED",
                            f"Package {PACKAGE_ID} version {self._versions()[-1]} already exists; the draft must name predecessor_version.",
                            "predecessor_version",
                        )
                    version = 1
                else:
                    version = self._check_revision_basis(draft.predecessor_version, brief)

                self._check_coverage(brief, draft.assets)
                if not draft.claims_reviewed:
                    raise _Refusal(
                        "MISSING_CLAIMS",
                        "claims_reviewed must list at least one claim (including the brief key_message) before export.",
                        "claims_reviewed",
                    )
                if brief.key_message not in draft.claims_reviewed:
                    raise _Refusal(
                        "MISSING_KEY_MESSAGE_CLAIM",
                        f"claims_reviewed must include the brief key_message {brief.key_message!r}.",
                        "claims_reviewed",
                    )

                wire = PackageVersion(
                    package_id=PACKAGE_ID,
                    package_version=version,
                    predecessor_version=draft.predecessor_version,
                    handoff="REVIEW_SUBMISSION",
                    brief_id=brief.brief_id,
                    brief_version=brief.brief_version,
                    campaign_id=brief.campaign_id,
                    audience_segment_id=brief.audience_segment_id,
                    asset_count=len(draft.assets),
                    asset_manifest=[
                        ManifestAsset(
                            asset_id=asset.asset_id,
                            asset_type=asset.asset_type,
                            file_name=asset.file_name,
                            asset_url=asset.asset_url,
                        )
                        for asset in draft.assets
                    ],
                    claims_reviewed=list(draft.claims_reviewed),
                    submitted_at=self.config.current_time,
                    status="FOR_REVIEW",
                    late_vs_brief_due=now > self._instant(brief.due_at, "due_at"),
                )
                state["package_versions"][self._wire_key(version, "REVIEW_SUBMISSION")] = wire.model_dump()
                state["drafts"][draft_id]["status"] = "EXPORTED"
                state["drafts"][draft_id]["exported_package_version"] = version
                self.config = MainModel(**state)
                return self._submission_wire(wire)

            _require_int(withdraw_package_version, "withdraw_package_version", minimum=1)
            versions = self._versions()
            if not versions or withdraw_package_version != versions[-1]:
                raise _Refusal(
                    "NOT_WITHDRAWABLE",
                    f"withdraw_package_version must be the highest sent package version {versions[-1] if versions else 'none'}; "
                    f"received {withdraw_package_version}.",
                    "withdraw_package_version",
                )
            target_version = versions[-1]
            target = self._submission(target_version)
            if target is None or target.status != "FOR_REVIEW":
                raise _Refusal(
                    "NOT_WITHDRAWABLE",
                    f"Package version {target_version} has no open FOR_REVIEW review submission.",
                    "withdraw_package_version",
                )
            if self._final(target_version) is not None:
                raise _Refusal(
                    "NOT_WITHDRAWABLE",
                    f"Package version {target_version} already has a final delivery wire; retract it through export_final_creative_package.",
                    "withdraw_package_version",
                )
            brief = self._brief(target.brief_id, target.brief_version)
            late = False
            if brief is not None:
                late = now > self._instant(brief.due_at, "due_at")
            wire = PackageVersion(
                package_id=PACKAGE_ID,
                package_version=target_version + 1,
                predecessor_version=target_version,
                handoff="REVIEW_SUBMISSION",
                brief_id=target.brief_id,
                brief_version=target.brief_version,
                campaign_id=target.campaign_id,
                audience_segment_id=target.audience_segment_id,
                asset_count=target.asset_count,
                asset_manifest=[ManifestAsset(**item.model_dump()) for item in target.asset_manifest],
                claims_reviewed=list(target.claims_reviewed),
                submitted_at=self.config.current_time,
                status="WITHDRAWN",
                late_vs_brief_due=late,
            )
            state["package_versions"][self._wire_key(wire.package_version, "REVIEW_SUBMISSION")] = wire.model_dump()
            self.config = MainModel(**state)
            return self._submission_wire(wire)
        except _Refusal as refusal:
            return refusal.envelope()

    @tool
    def import_review_decision(
        self,
        review_id: str,
        review_version: int,
        predecessor_version: Optional[int],
        package_id: str,
        package_version: int,
        decision: Literal["APPROVED", "CHANGES_REQUIRED", "REJECTED", "WITHDRAWN"],
        required_changes: List[str],
        reviewed_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        reviewer: str,
        status: Literal["CURRENT", "SUPERSEDED"],
    ) -> dict:
        """Receive and store one versioned ClearSign review decision.

        The highest review_version for a review_id is current when its wire status is CURRENT. A decision
        naming a package version NorthQuill never sent is retained as evidence but authorises nothing.
        required_changes may be empty and is never null. An exact duplicate, a version gap, a changed package
        reference on a correction, a reviewed_at before its predecessor, or a reviewed_at after current_time
        is refused with no write.

        Args:
            review_id: ClearSign review-round identifier, e.g. REV-CP-2026-0914-01.
            review_version: Version number >= 1 for the review_id.
            predecessor_version: Prior review_version; null at version 1 and otherwise the current highest version.
            package_id: Package business ID reviewed, e.g. CP-2026-0914.
            package_version: Exact package version reviewed; the decision authorises only this version.
            decision: APPROVED, CHANGES_REQUIRED, REJECTED or WITHDRAWN.
            required_changes: Array of change strings from the reviewer; may be empty.
            reviewed_at: Timezone-aware ISO 8601 review instant; not after current_time.
            reviewer: Reviewer role or name from ClearSign.
            status: CURRENT or SUPERSEDED exactly as received.

        Returns:
            The stored review wire unchanged (review_id, review_version, predecessor_version, package_id,
            package_version, decision, required_changes, reviewed_at, reviewer, status).
        """
        try:
            _require_str(review_id, "review_id")
            _require_int(review_version, "review_version", minimum=1)
            _require_str(package_id, "package_id")
            _require_int(package_version, "package_version", minimum=1)
            if decision not in REVIEW_DECISIONS:
                raise _Refusal(
                    "INVALID_INPUT",
                    f"decision must be APPROVED, CHANGES_REQUIRED, REJECTED or WITHDRAWN; received {decision!r}.",
                    "decision",
                )
            changes = _require_str_list(required_changes, "required_changes")
            _require_str(reviewer, "reviewer", allow_empty=True)
            if status not in ("CURRENT", "SUPERSEDED"):
                raise _Refusal(
                    "INVALID_INPUT",
                    f"status must be CURRENT or SUPERSEDED; received {status!r}.",
                    "status",
                )
            reviewed_moment = self._instant(reviewed_at, "reviewed_at")
            if reviewed_moment > self._now():
                raise _Refusal(
                    "FUTURE_TIMESTAMP",
                    f"reviewed_at {reviewed_at} is after current_time {self.config.current_time}.",
                    "reviewed_at",
                )
            if predecessor_version is not None:
                _require_int(predecessor_version, "predecessor_version", minimum=1)

            existing = self._review_versions(review_id)
            if review_version in existing:
                raise _Refusal(
                    "DUPLICATE_IMPORT",
                    f"Review decision {review_id} version {review_version} has already been received.",
                    "review_version",
                )
            if review_version == 1:
                if predecessor_version is not None:
                    raise _Refusal(
                        "VERSION_CHAIN_INVALID",
                        f"review {review_id} version 1 must carry predecessor_version null; received {predecessor_version}.",
                        "predecessor_version",
                    )
                if existing:
                    raise _Refusal(
                        "VERSION_CHAIN_INVALID",
                        f"review {review_id} already has versions {existing}; version 1 can no longer be imported.",
                        "review_version",
                    )
            else:
                if not existing:
                    raise _Refusal(
                        "VERSION_CHAIN_INVALID",
                        f"review {review_id} has no earlier version; only version 1 with predecessor_version null can open the chain.",
                        "predecessor_version",
                    )
                highest = existing[-1]
                if predecessor_version != highest:
                    raise _Refusal(
                        "VERSION_CHAIN_INVALID",
                        f"review {review_id} predecessor_version must be the current highest version {highest}; received {predecessor_version}.",
                        "predecessor_version",
                    )
                if review_version != highest + 1:
                    raise _Refusal(
                        "VERSION_CHAIN_INVALID",
                        f"review {review_id} version must be {highest + 1} after version {highest}; received {review_version}.",
                        "review_version",
                    )
                previous = self._review(review_id, highest)
                if previous is not None:
                    if previous.package_id != package_id or previous.package_version != package_version:
                        raise _Refusal(
                            "VERSION_CHAIN_INVALID",
                            (
                                f"review {review_id} correction must keep package {previous.package_id} version "
                                f"{previous.package_version}; received {package_id} version {package_version}."
                            ),
                            "package_version",
                        )
                    if reviewed_moment < self._instant(previous.reviewed_at, "reviewed_at"):
                        raise _Refusal(
                            "TIMESTAMP_ORDER",
                            f"reviewed_at {reviewed_at} precedes the predecessor version's reviewed_at {previous.reviewed_at}.",
                            "reviewed_at",
                        )

            record = ReviewDecision(
                review_id=review_id,
                review_version=review_version,
                predecessor_version=predecessor_version,
                package_id=package_id,
                package_version=package_version,
                decision=decision,
                required_changes=changes,
                reviewed_at=reviewed_at,
                reviewer=reviewer,
                status=status,
            )
            state = self.config.model_dump()
            state["review_decisions"][self._review_key(review_id, review_version)] = record.model_dump()
            self.config = MainModel(**state)
            return self._review_wire(record)
        except _Refusal as refusal:
            return refusal.envelope()

    @tool
    def list_review_decisions(
        self,
        review_id: Optional[str] = None,
        review_version: Optional[int] = None,
        package_id: Optional[str] = None,
        package_version: Optional[int] = None,
        current_only: bool = False,
    ) -> dict:
        """List imported ClearSign review decisions with every received wire field.

        Read-only; rows are ordered by review_id then review_version ascending and are not paginated.

        Args:
            review_id: Optional exact review_id filter.
            review_version: Optional exact review_version filter.
            package_id: Optional exact package_id filter.
            package_version: Optional exact package_version filter.
            current_only: When true, return only rows whose is_current flag is true; defaults to false.

        Returns:
            {review_decisions: [...], count: n} where each row carries its wire fields plus local is_current
            (true only for the highest review_version of its review_id whose wire status is CURRENT).
        """
        try:
            if review_id is not None:
                _require_str(review_id, "review_id")
            if review_version is not None:
                _require_int(review_version, "review_version", minimum=1)
            if package_id is not None:
                _require_str(package_id, "package_id")
            if package_version is not None:
                _require_int(package_version, "package_version", minimum=1)
            _require_bool(current_only, "current_only")

            rows: List[dict] = []
            for record in sorted(
                self.config.review_decisions.values(), key=lambda item: (item.review_id, item.review_version)
            ):
                if review_id is not None and record.review_id != review_id:
                    continue
                if review_version is not None and record.review_version != review_version:
                    continue
                if package_id is not None and record.package_id != package_id:
                    continue
                if package_version is not None and record.package_version != package_version:
                    continue
                is_current = self._review_current(record)
                if current_only and not is_current:
                    continue
                row = self._review_wire(record)
                row["is_current"] = is_current
                rows.append(row)
            return {"review_decisions": rows, "count": len(rows)}
        except _Refusal as refusal:
            return refusal.envelope()

    @tool
    def list_package_versions(
        self,
        package_version: Optional[int] = None,
        handoff: Optional[Literal["REVIEW_SUBMISSION", "FINAL_DELIVERY"]] = None,
        current_only: bool = False,
    ) -> dict:
        """List immutable sent package wires with all handoff fields.

        Read-only; rows are ordered by package_version then handoff and are not paginated. Each row carries
        the exact wire fields of its handoff plus local handoff, is_current and, for review submissions,
        late_vs_brief_due.

        Args:
            package_version: Optional exact package_version filter.
            handoff: Optional handoff filter: REVIEW_SUBMISSION or FINAL_DELIVERY.
            current_only: When true, return only the row whose is_current flag is true; defaults to false.

        Returns:
            {package_versions: [...], count: n}. is_current is true only for the latest wire of the highest
            package version. An empty array means no package version has been sent.
        """
        try:
            if package_version is not None:
                _require_int(package_version, "package_version", minimum=1)
            if handoff is not None and handoff not in ("REVIEW_SUBMISSION", "FINAL_DELIVERY"):
                raise _Refusal(
                    "INVALID_INPUT",
                    f"handoff must be REVIEW_SUBMISSION or FINAL_DELIVERY; received {handoff!r}.",
                    "handoff",
                )
            _require_bool(current_only, "current_only")

            current = self._current_wire()
            wires = sorted(
                self.config.package_versions.values(),
                key=lambda item: (item.package_version, 0 if item.handoff == "REVIEW_SUBMISSION" else 1),
            )
            rows: List[dict] = []
            for record in wires:
                if package_version is not None and record.package_version != package_version:
                    continue
                if handoff is not None and record.handoff != handoff:
                    continue
                is_current = current is not None and record is current
                if current_only and not is_current:
                    continue
                if record.handoff == "REVIEW_SUBMISSION":
                    row = self._submission_wire(record)
                    row["late_vs_brief_due"] = record.late_vs_brief_due
                else:
                    row = self._final_wire(record)
                row["handoff"] = record.handoff
                row["is_current"] = is_current
                rows.append(row)
            return {"package_versions": rows, "count": len(rows)}
        except _Refusal as refusal:
            return refusal.envelope()

    @tool
    def export_final_creative_package(
        self,
        package_version: int,
        withdraw: bool,
        review_id: Optional[str] = None,
        review_version: Optional[int] = None,
    ) -> dict:
        """Deliver the reviewed package version to Lantern Studio as FINAL, or retract a FINAL version.

        Without withdrawal, review_id and review_version must identify a current imported APPROVED decision
        naming exactly this highest package version, reviewed between the submission and current_time, with
        the brief still current and not WITHDRAWN and no other current decision blocking the version. The
        final manifest repeats the reviewed manifest exactly. With withdraw true, omit the review reference;
        the highest FINAL version is retracted by a new WITHDRAWN version that closes the lineage.

        Args:
            package_version: Reviewed package version to finalize, or FINAL package version to retract.
            withdraw: False finalizes the reviewed version as FINAL; true retracts an already FINAL version.
            review_id: Current APPROVED review_id citing the target version; omit when withdraw is true.
            review_version: Current APPROVED review_version; omit when withdraw is true.

        Returns:
            The exact final-delivery wire: package_id, package_version, predecessor_version, brief_id,
            brief_version, campaign_id, audience_segment_id, review_id, review_version, review_decision,
            asset_count, asset_manifest, approved_at and status FINAL (or WITHDRAWN).
        """
        try:
            _require_int(package_version, "package_version", minimum=1)
            _require_bool(withdraw, "withdraw")
            versions = self._versions()
            highest = versions[-1] if versions else None
            if highest is None or package_version != highest:
                raise _Refusal(
                    "PACKAGE_NOT_CURRENT",
                    f"package_version must be the highest sent package version {highest if highest is not None else 'none'}; "
                    f"received {package_version}.",
                    "package_version",
                )
            state = self.config.model_dump()
            now = self._now()

            if withdraw:
                if review_id is not None or review_version is not None:
                    raise _Refusal(
                        "INVALID_INPUT",
                        "review_id and review_version must be omitted when withdraw is true.",
                        "review_id",
                    )
                target = self._final(package_version)
                if target is None or target.status != "FINAL":
                    raise _Refusal(
                        "NOT_FINAL",
                        f"Package version {package_version} has no FINAL final-delivery wire to retract.",
                        "package_version",
                    )
                wire = PackageVersion(
                    package_id=PACKAGE_ID,
                    package_version=package_version + 1,
                    predecessor_version=package_version,
                    handoff="FINAL_DELIVERY",
                    brief_id=target.brief_id,
                    brief_version=target.brief_version,
                    campaign_id=target.campaign_id,
                    audience_segment_id=target.audience_segment_id,
                    asset_count=target.asset_count,
                    asset_manifest=[ManifestAsset(**item.model_dump()) for item in target.asset_manifest],
                    claims_reviewed=[],
                    submitted_at=None,
                    review_id=target.review_id,
                    review_version=target.review_version,
                    review_decision=target.review_decision,
                    approved_at=target.approved_at,
                    status="WITHDRAWN",
                    late_vs_brief_due=False,
                )
                state["package_versions"][self._wire_key(wire.package_version, "FINAL_DELIVERY")] = wire.model_dump()
                self.config = MainModel(**state)
                return self._final_wire(wire)

            if review_id is None or review_version is None:
                raise _Refusal(
                    "REVIEW_REQUIRED",
                    "review_id and review_version are required to finalise a package version.",
                    "review_id",
                )
            _require_str(review_id, "review_id")
            _require_int(review_version, "review_version", minimum=1)
            review = self._review(review_id, review_version)
            if review is None:
                raise _Refusal(
                    "REVIEW_NOT_FOUND",
                    f"Review decision {review_id} version {review_version} has not been imported; use list_review_decisions.",
                    "review_id",
                )
            if not self._review_current(review):
                raise _Refusal(
                    "REVIEW_NOT_CURRENT",
                    f"Review decision {review_id} version {review_version} is not the current version of that review round.",
                    "review_id",
                )
            if review.decision != "APPROVED":
                raise _Refusal(
                    "REVIEW_NOT_APPROVED",
                    f"Review decision {review_id} version {review_version} has decision {review.decision}; only APPROVED authorises final delivery.",
                    "review_id",
                )
            if review.package_id != PACKAGE_ID or review.package_version != package_version:
                raise _Refusal(
                    "REVIEW_MISMATCH",
                    (
                        f"Review decision {review_id} version {review_version} names package {review.package_id} version "
                        f"{review.package_version}; it does not authorise package version {package_version}."
                    ),
                    "review_id",
                )
            submission = self._submission(package_version)
            if submission is None or submission.status != "FOR_REVIEW":
                raise _Refusal(
                    "PACKAGE_NOT_FINALIZABLE",
                    f"Package version {package_version} has no open FOR_REVIEW review submission.",
                    "package_version",
                )
            if self._final(package_version) is not None:
                raise _Refusal(
                    "ALREADY_FINAL",
                    f"Package version {package_version} already has a final delivery wire.",
                    "package_version",
                )
            brief = self._brief(submission.brief_id, submission.brief_version)
            current_brief = self._current_brief(submission.brief_id)
            if brief is None or current_brief is None or current_brief.brief_version != brief.brief_version:
                raise _Refusal(
                    "BRIEF_NOT_CURRENT",
                    (
                        f"Package version {package_version} was built on brief {submission.brief_id} version "
                        f"{submission.brief_version}, which is no longer current; revise it before final delivery."
                    ),
                    "package_version",
                )
            if brief.status == "WITHDRAWN":
                raise _Refusal(
                    "BRIEF_WITHDRAWN",
                    f"Brief {brief.brief_id} version {brief.brief_version} is WITHDRAWN; no final delivery is possible.",
                    "package_version",
                )
            reviewed_moment = self._instant(review.reviewed_at, "reviewed_at")
            if reviewed_moment > now:
                raise _Refusal(
                    "FUTURE_TIMESTAMP",
                    f"reviewed_at {review.reviewed_at} is after current_time {self.config.current_time}.",
                    "reviewed_at",
                )
            if reviewed_moment < self._instant(submission.submitted_at, "submitted_at"):
                raise _Refusal(
                    "TIMESTAMP_ORDER",
                    f"reviewed_at {review.reviewed_at} precedes the package submitted_at {submission.submitted_at}.",
                    "reviewed_at",
                )
            for other in self._current_reviews_for(package_version):
                if other.review_id == review.review_id and other.review_version == review.review_version:
                    continue
                if other.decision != "APPROVED":
                    raise _Refusal(
                        "REVIEW_BLOCKED",
                        (
                            f"Current review decision {other.review_id} version {other.review_version} has decision "
                            f"{other.decision} for package version {package_version} and blocks final delivery."
                        ),
                        "review_id",
                    )

            wire = PackageVersion(
                package_id=PACKAGE_ID,
                package_version=package_version,
                predecessor_version=submission.predecessor_version,
                handoff="FINAL_DELIVERY",
                brief_id=submission.brief_id,
                brief_version=submission.brief_version,
                campaign_id=submission.campaign_id,
                audience_segment_id=submission.audience_segment_id,
                asset_count=submission.asset_count,
                asset_manifest=[ManifestAsset(**item.model_dump()) for item in submission.asset_manifest],
                claims_reviewed=[],
                submitted_at=None,
                review_id=review.review_id,
                review_version=review.review_version,
                review_decision="APPROVED",
                approved_at=review.reviewed_at,
                status="FINAL",
                late_vs_brief_due=False,
            )
            state["package_versions"][self._wire_key(package_version, "FINAL_DELIVERY")] = wire.model_dump()
            self.config = MainModel(**state)
            return self._final_wire(wire)
        except _Refusal as refusal:
            return refusal.envelope()


def advance(state: dict, new_time: str) -> dict:
    """Move the NorthQuill clock forward; no record changes are time-driven here."""
    try:
        moment = _parse_instant(new_time)
    except (ValueError, TypeError):
        return state
    config = MainModel(**state)
    try:
        if moment < _parse_instant(config.current_time):
            return state
    except ValueError:
        return state
    config.current_time = new_time
    return config.model_dump()


TOOL_CLASS = NorthQuill
