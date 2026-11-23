"""ClearSign brand-and-claim clearance desk for Cobalt Ledger's CL-2026-Q4 creative package."""

from datetime import datetime, timezone
from typing import Annotated, Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

REVIEWER_IDENTITY = "Brand and Compliance Reviewer, ClearSign"
SCOPE_CLIENT_ID = "CBL-0142"
SCOPE_CAMPAIGN_ID = "CL-2026-Q4"
SCOPE_SEGMENT_ID = "AUD-NE-MFG-01"
SCOPE_PACKAGE_ID = "CP-2026-0914"
INITIAL_TIME = "2026-08-24T13:00:00+00:00"
PACKAGE_STATUSES = ("FOR_REVIEW", "WITHDRAWN")
DECISIONS = ("APPROVED", "CHANGES_REQUIRED", "REJECTED", "WITHDRAWN")
OUTCOMES = ("PASS", "FAIL")
ASSET_TYPES = ("PAID_SOCIAL_IMAGE", "PAID_SEARCH_RESPONSIVE")
DECISION_STATUSES = ("CURRENT", "SUPERSEDED")
RULE_CATEGORIES = (
    "DISCLOSURE",
    "CLAIM_ABSOLUTE",
    "CLAIM_SUBSTANTIATION",
    "BRAND_NAME",
    "TESTIMONIAL_TYPICALITY",
    "ASSET_FORMAT",
)
RULE_SEVERITIES = ("HIGH", "MEDIUM", "LOW")
REFERENCE_TYPES = ("AGENCY", "CLIENT", "CAMPAIGN", "AUDIENCE_SEGMENT", "CREATIVE_PACKAGE", "REVIEWER")


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------
def _is_int(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _parse_instant(value) -> Optional[datetime]:
    """Return a timezone-aware UTC datetime, or None when the value is not an ISO 8601 instant with an offset."""
    if not isinstance(value, str) or not value:
        return None
    text = value
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        return None
    return parsed.astimezone(timezone.utc)


def _error(code: str, message: str, field: Optional[str] = None) -> dict:
    body: Dict[str, str] = {"code": code, "message": message}
    if field is not None:
        body["field"] = field
    return {"error": body}


# ---------------------------------------------------------------------------
# schema
# ---------------------------------------------------------------------------
class AssetItem(BaseModel):
    asset_id: str = Field(description="Manifest asset ID such as AST-001; stable across package versions while file names change.")
    asset_type: Literal["PAID_SOCIAL_IMAGE", "PAID_SEARCH_RESPONSIVE"] = Field(description="Asset type: PAID_SOCIAL_IMAGE or PAID_SEARCH_RESPONSIVE.")
    file_name: str = Field(description="Asset file name exactly as supplied on the wire.")
    asset_url: str = Field(description="Asset location exactly as supplied on the wire; ClearSign stores the reference, never the file.")


class CreativePackageVersion(BaseModel):
    package_key: str = Field(description="Local composite storage key '<package_id>:v<package_version>'; outside the wire.")
    package_id: str = Field(description="Shared package business ID; CP-2026-0914 for the CL-2026-Q4 campaign.")
    package_version: int = Field(ge=1, description="Version number at least 1; with package_id it identifies the immutable submission.")
    predecessor_version: Optional[int] = Field(default=None, description="Prior package version; null only at version 1, otherwise the immediately previous version.")
    brief_id: str = Field(description="NorthQuill brief business ID preserved verbatim; ClearSign does not import the brief itself.")
    brief_version: int = Field(ge=1, description="Brief version preserved verbatim from the wire.")
    campaign_id: str = Field(description="Campaign business ID; must be CL-2026-Q4 in ClearSign reference data.")
    audience_segment_id: str = Field(description="Audience segment business ID; must be AUD-NE-MFG-01 in ClearSign reference data.")
    asset_count: int = Field(ge=0, description="Non-negative asset count; equals the length of asset_manifest.")
    asset_manifest: List[AssetItem] = Field(default_factory=list, description="Asset references in submission order, stored verbatim.")
    claims_reviewed: List[str] = Field(default_factory=list, description="Producer-asserted claim strings; may be empty and is never treated as ClearSign evidence.")
    submitted_at: str = Field(description="Timezone-aware ISO 8601 source submission instant, preserved as received.")
    status: Literal["FOR_REVIEW", "WITHDRAWN"] = Field(description="Received submission status: FOR_REVIEW or WITHDRAWN.")
    received_at: str = Field(description="Local custody-transfer instant set to the state clock; outside the wire.")


class FindingSnapshot(BaseModel):
    finding_id: str = Field(description="Finding identifier captured at export time.")
    rule_id: str = Field(description="Brand or claim rule cited by the finding.")
    asset_id: Optional[str] = Field(default=None, description="Manifest asset the finding applied to, or null for a package-level finding.")
    claim_text: Optional[str] = Field(default=None, description="Claim string evaluated, or null when the finding is not claim-specific.")
    outcome: Literal["PASS", "FAIL"] = Field(description="Recorded finding outcome at export time.")
    note: str = Field(default="", description="Reviewer explanation captured at export time; may be empty.")
    required_change: Optional[str] = Field(default=None, description="Corrective wording captured at export time; null for PASS.")


class ReviewFinding(BaseModel):
    finding_id: str = Field(description="Generated local identifier in the form FND-nnnn.")
    package_id: str = Field(description="Subject package business ID.")
    package_version: int = Field(ge=1, description="Exact subject package version.")
    asset_id: Optional[str] = Field(default=None, description="Optional manifest asset ID; null means a package-level finding.")
    claim_text: Optional[str] = Field(default=None, description="Optional exact claim string evaluated; when present it is non-empty.")
    rule_id: str = Field(description="BrandClaimRule identifier such as BR-CBL-001.")
    outcome: Literal["PASS", "FAIL"] = Field(description="Finding outcome: PASS or FAIL.")
    note: str = Field(default="", description="Local explanation; may be empty and is never null.")
    required_change: Optional[str] = Field(default=None, description="Non-empty corrective wording for FAIL; null for PASS.")
    created_at: str = Field(description="Local creation instant set to the state clock.")
    updated_at: str = Field(description="Local last-replacement instant; used to keep decisions from preceding their evidence.")


class ReviewDecision(BaseModel):
    decision_key: str = Field(description="Local composite storage key '<review_id>:v<review_version>'; outside the wire.")
    review_id: str = Field(description="Stable review-cycle business ID generated as REV-{package_id}-{nn}.")
    review_version: int = Field(ge=1, description="Version number at least 1; increases by one when the same cycle is corrected or withdrawn.")
    predecessor_version: Optional[int] = Field(default=None, description="Prior review version; null only at review_version 1.")
    package_id: str = Field(description="Reviewed package business ID.")
    package_version: int = Field(ge=1, description="The exact reviewed package version; the decision authorizes nothing outside this value.")
    decision: Literal["APPROVED", "CHANGES_REQUIRED", "REJECTED", "WITHDRAWN"] = Field(description="Decision outcome sent to NorthQuill.")
    required_changes: List[str] = Field(default_factory=list, description="Array of strings; never null, non-empty only for CHANGES_REQUIRED.")
    reviewed_at: str = Field(description="Timezone-aware ISO 8601 decision instant, preserved as supplied.")
    reviewer: str = Field(default=REVIEWER_IDENTITY, description="Fixed reviewer identity: Brand and Compliance Reviewer, ClearSign.")
    status: Literal["CURRENT", "SUPERSEDED"] = Field(default="CURRENT", description="CURRENT or SUPERSEDED; a newer decision for the same package version supersedes the prior current one.")
    exported_at: str = Field(description="Local export instant set to the state clock; outside the wire.")
    findings_snapshot: List[FindingSnapshot] = Field(default_factory=list, description="Local audit snapshot of the findings seen at export time.")


class BrandClaimRule(BaseModel):
    rule_id: str = Field(description="Static rule identifier BR-CBL-001 through BR-CBL-006.")
    client_id: str = Field(description="Client scope, always CBL-0142 for these rows.")
    category: Literal["DISCLOSURE", "CLAIM_ABSOLUTE", "CLAIM_SUBSTANTIATION", "BRAND_NAME", "TESTIMONIAL_TYPICALITY", "ASSET_FORMAT"] = Field(description="Rule category.")
    severity: Literal["HIGH", "MEDIUM", "LOW"] = Field(description="Rule severity; every applicable HIGH row needs PASS coverage for an APPROVED decision.")
    rule_text: str = Field(description="The rule statement the reviewer applies.")
    disclosure_text: Optional[str] = Field(default=None, description="Verbatim mandatory disclosure where the rule requires one, otherwise null.")
    applies_to_asset_types: List[Literal["PAID_SOCIAL_IMAGE", "PAID_SEARCH_RESPONSIVE"]] = Field(default_factory=list, description="Asset types the rule covers.")
    required_change_template: Optional[str] = Field(default=None, description="Template for writing a FAIL finding's required_change; null when the rule has no standard correction.")


class SharedReference(BaseModel):
    reference_id: str = Field(description="Shared reference business ID such as CL-2026-Q4 or CP-2026-0914.")
    reference_type: Literal["AGENCY", "CLIENT", "CAMPAIGN", "AUDIENCE_SEGMENT", "CREATIVE_PACKAGE", "REVIEWER"] = Field(description="Kind of shared reference row.")
    display_name: str = Field(description="Human-readable reference name.")
    client_id: Optional[str] = Field(default=None, description="Client scope where applicable, otherwise null.")
    campaign_id: Optional[str] = Field(default=None, description="Campaign scope where applicable, otherwise null.")
    flight_start: Optional[str] = Field(default=None, description="America/New_York calendar date YYYY-MM-DD for the campaign flight start, otherwise null.")
    flight_end: Optional[str] = Field(default=None, description="America/New_York calendar date YYYY-MM-DD for the campaign flight end, otherwise null.")
    first_review_decision_due_at: Optional[str] = Field(default=None, description="timezone-aware instant of the first creative review decision deadline, otherwise null.")


def _default_shared_references() -> Dict[str, SharedReference]:
    rows = [
        SharedReference(reference_id="AGY-0031", reference_type="AGENCY", display_name="Lantern Studio"),
        SharedReference(reference_id="CBL-0142", reference_type="CLIENT", display_name="Cobalt Ledger, Inc.", client_id="CBL-0142"),
        SharedReference(
            reference_id="CL-2026-Q4",
            reference_type="CAMPAIGN",
            display_name="Close Faster Demand Campaign",
            client_id="CBL-0142",
            campaign_id="CL-2026-Q4",
            flight_start="2026-09-08",
            flight_end="2026-11-20",
            first_review_decision_due_at="2026-09-04T17:00:00Z",
        ),
        SharedReference(
            reference_id="AUD-NE-MFG-01",
            reference_type="AUDIENCE_SEGMENT",
            display_name="New England Manufacturing Finance Directors",
            client_id="CBL-0142",
            campaign_id="CL-2026-Q4",
        ),
        SharedReference(
            reference_id="CP-2026-0914",
            reference_type="CREATIVE_PACKAGE",
            display_name="Close Faster creative package",
            client_id="CBL-0142",
            campaign_id="CL-2026-Q4",
        ),
        SharedReference(reference_id="REV-014", reference_type="REVIEWER", display_name="ClearSign"),
    ]
    return {row.reference_id: row for row in rows}


def _default_brand_claim_rules() -> Dict[str, BrandClaimRule]:
    rows = [
        BrandClaimRule(
            rule_id="BR-CBL-001",
            client_id="CBL-0142",
            category="DISCLOSURE",
            severity="HIGH",
            rule_text="Mandatory product disclosure must appear clearly and conspicuously on every PAID_SOCIAL_IMAGE asset.",
            disclosure_text="Cobalt Ledger is a financial operations platform for mid-market manufacturers.",
            applies_to_asset_types=["PAID_SOCIAL_IMAGE"],
            required_change_template="Add the mandatory disclosure to {asset_ids}.",
        ),
        BrandClaimRule(
            rule_id="BR-CBL-002",
            client_id="CBL-0142",
            category="CLAIM_ABSOLUTE",
            severity="HIGH",
            rule_text="No absolute or guaranteed outcome claims; describe capability, not a promise.",
            disclosure_text=None,
            applies_to_asset_types=["PAID_SOCIAL_IMAGE", "PAID_SEARCH_RESPONSIVE"],
            required_change_template="Replace absolute or guaranteed wording with capability language.",
        ),
        BrandClaimRule(
            rule_id="BR-CBL-003",
            client_id="CBL-0142",
            category="CLAIM_SUBSTANTIATION",
            severity="HIGH",
            rule_text="Performance or efficiency claims require a substantiation reference on file before the flight.",
            disclosure_text=None,
            applies_to_asset_types=["PAID_SOCIAL_IMAGE", "PAID_SEARCH_RESPONSIVE"],
            required_change_template="Add the substantiation reference for the claim before the flight.",
        ),
        BrandClaimRule(
            rule_id="BR-CBL-004",
            client_id="CBL-0142",
            category="BRAND_NAME",
            severity="MEDIUM",
            rule_text="Product name and descriptor must match the approved form; no variant spellings.",
            disclosure_text=None,
            applies_to_asset_types=["PAID_SOCIAL_IMAGE", "PAID_SEARCH_RESPONSIVE"],
            required_change_template="Use the approved product name and descriptor.",
        ),
        BrandClaimRule(
            rule_id="BR-CBL-005",
            client_id="CBL-0142",
            category="TESTIMONIAL_TYPICALITY",
            severity="MEDIUM",
            rule_text="Customer quotes must reflect typical results or carry the generally expected result.",
            disclosure_text=None,
            applies_to_asset_types=["PAID_SOCIAL_IMAGE", "PAID_SEARCH_RESPONSIVE"],
            required_change_template="Add the generally expected result disclosure to the testimonial.",
        ),
        BrandClaimRule(
            rule_id="BR-CBL-006",
            client_id="CBL-0142",
            category="ASSET_FORMAT",
            severity="LOW",
            rule_text="PAID_SEARCH_RESPONSIVE headline and description assets must satisfy the mandatory disclosure slot in the brief.",
            disclosure_text=None,
            applies_to_asset_types=["PAID_SEARCH_RESPONSIVE"],
            required_change_template="Place the mandatory disclosure in the responsive asset slot.",
        ),
    ]
    return {row.rule_id: row for row in rows}


class ClearSignState(BaseModel):
    current_time: str = Field(default=INITIAL_TIME, description="Runtime-owned clock: the current instant in ISO 8601 with offset.")
    shared_references: Dict[str, SharedReference] = Field(default_factory=_default_shared_references, description="Static shared reference rows for AGY-0031, CBL-0142, CL-2026-Q4, AUD-NE-MFG-01, CP-2026-0914 and REV-014.")
    brand_claim_rules: Dict[str, BrandClaimRule] = Field(default_factory=_default_brand_claim_rules, description="Static CBL-0142 brand and claim rule rows owned by ClearSign.")
    creative_packages: Dict[str, CreativePackageVersion] = Field(default_factory=dict, description="Received creative-package versions keyed by '<package_id>:v<package_version>'.")
    review_findings: Dict[str, ReviewFinding] = Field(default_factory=dict, description="Local review evidence keyed by finding_id.")
    review_decisions: Dict[str, ReviewDecision] = Field(default_factory=dict, description="Sent review-decision versions keyed by '<review_id>:v<review_version>'.")


AUTHORING_POLICY = {
    "seed": [
        "/shared_references",
        "/brand_claim_rules",
        "/creative_packages",
        "/review_findings",
        "/review_decisions",
    ],
    "advance": [],
    "protected": [
        "/creative_packages/*/package_key",
        "/creative_packages/*/package_id",
        "/creative_packages/*/package_version",
        "/review_findings/*/finding_id",
        "/review_decisions/*/decision_key",
        "/review_decisions/*/review_id",
        "/review_decisions/*/review_version",
    ],
    "collections": {
        "/shared_references": {"key": "reference_id"},
        "/brand_claim_rules": {"key": "rule_id"},
        "/creative_packages": {"key": "package_key"},
        "/review_findings": {"key": "finding_id"},
        "/review_decisions": {"key": "decision_key"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance: reference links, version chains and committed history."""
    refs = after.get("shared_references") or {}
    packages = after.get("creative_packages") or {}
    rules = after.get("brand_claim_rules") or {}
    findings = after.get("review_findings") or {}
    decisions = after.get("review_decisions") or {}

    package_refs = [rid for rid, row in refs.items() if row.get("reference_type") == "CREATIVE_PACKAGE"]
    campaign_refs = [rid for rid, row in refs.items() if row.get("reference_type") == "CAMPAIGN"]
    segment_refs = [rid for rid, row in refs.items() if row.get("reference_type") == "AUDIENCE_SEGMENT"]

    for key, pkg in packages.items():
        label = f"creative package {pkg.get('package_id')} version {pkg.get('package_version')}"
        expected_key = f"{pkg.get('package_id')}:v{pkg.get('package_version')}"
        if key != expected_key:
            raise ValueError(f"{label}: storage key {key!r} must be {expected_key!r}.")
        if pkg.get("package_id") not in package_refs:
            raise ValueError(f"{label}: package_id {pkg.get('package_id')!r} is not a CREATIVE_PACKAGE reference row; accepted: {package_refs}.")
        if pkg.get("campaign_id") not in campaign_refs:
            raise ValueError(f"{label}: campaign_id {pkg.get('campaign_id')!r} is not a CAMPAIGN reference row; accepted: {campaign_refs}.")
        if pkg.get("audience_segment_id") not in segment_refs:
            raise ValueError(f"{label}: audience_segment_id {pkg.get('audience_segment_id')!r} is not an AUDIENCE_SEGMENT reference row; accepted: {segment_refs}.")
        manifest = pkg.get("asset_manifest") or []
        if pkg.get("asset_count") != len(manifest):
            raise ValueError(f"{label}: asset_count {pkg.get('asset_count')} must equal the manifest length {len(manifest)}.")
        version = pkg.get("package_version")
        predecessor = pkg.get("predecessor_version")
        if version == 1:
            if predecessor is not None:
                raise ValueError(f"{label}: predecessor_version must be null at version 1, got {predecessor!r}.")
        else:
            if predecessor != version - 1:
                raise ValueError(f"{label}: predecessor_version must be {version - 1}, got {predecessor!r}.")
            if f"{pkg.get('package_id')}:v{predecessor}" not in packages:
                raise ValueError(f"{label}: predecessor version {predecessor} of {pkg.get('package_id')} has not been received; import it first.")

    for finding_id, finding in findings.items():
        label = f"review finding {finding_id}"
        if finding.get("finding_id") != finding_id:
            raise ValueError(f"{label}: finding_id field {finding.get('finding_id')!r} must equal its key {finding_id!r}.")
        package_key = f"{finding.get('package_id')}:v{finding.get('package_version')}"
        pkg = packages.get(package_key)
        if pkg is None:
            raise ValueError(f"{label}: subject {package_key} has not been received; accepted packages: {sorted(packages)}.")
        rule = rules.get(finding.get("rule_id"))
        if rule is None:
            raise ValueError(f"{label}: rule_id {finding.get('rule_id')!r} is not a CBL-0142 rule row; accepted: {sorted(rules)}.")
        if finding.get("asset_id") is not None:
            asset = None
            for candidate in pkg.get("asset_manifest") or []:
                if candidate.get("asset_id") == finding.get("asset_id"):
                    asset = candidate
            if asset is None:
                raise ValueError(f"{label}: asset_id {finding.get('asset_id')!r} is not in the manifest of {package_key}.")
            if asset.get("asset_type") not in (rule.get("applies_to_asset_types") or []):
                raise ValueError(f"{label}: rule {finding.get('rule_id')} does not apply to asset type {asset.get('asset_type')}.")
        if finding.get("outcome") == "FAIL" and not finding.get("required_change"):
            raise ValueError(f"{label}: a FAIL finding needs non-empty required_change.")
        if finding.get("outcome") == "PASS" and finding.get("required_change") is not None:
            raise ValueError(f"{label}: a PASS finding must have required_change null.")

    cycles: Dict[str, List[dict]] = {}
    current_per_package: Dict[str, List[str]] = {}
    for key, decision in decisions.items():
        label = f"review decision {decision.get('review_id')} version {decision.get('review_version')}"
        expected_key = f"{decision.get('review_id')}:v{decision.get('review_version')}"
        if key != expected_key:
            raise ValueError(f"{label}: storage key {key!r} must be {expected_key!r}.")
        package_key = f"{decision.get('package_id')}:v{decision.get('package_version')}"
        if package_key not in packages:
            raise ValueError(f"{label}: subject {package_key} has not been received; accepted packages: {sorted(packages)}.")
        if decision.get("reviewer") != REVIEWER_IDENTITY:
            raise ValueError(f"{label}: reviewer must be {REVIEWER_IDENTITY!r}, got {decision.get('reviewer')!r}.")
        if decision.get("decision") == "CHANGES_REQUIRED":
            if not decision.get("required_changes"):
                raise ValueError(f"{label}: CHANGES_REQUIRED needs at least one required_changes entry.")
        elif decision.get("required_changes"):
            raise ValueError(f"{label}: required_changes must be empty for a {decision.get('decision')} decision.")
        cycles.setdefault(decision.get("review_id"), []).append(decision)
        if decision.get("status") == "CURRENT":
            current_per_package.setdefault(package_key, []).append(decision.get("review_id"))

    for package_key, review_ids in current_per_package.items():
        if len(review_ids) > 1:
            raise ValueError(f"package {package_key}: only one CURRENT review decision is allowed, found {sorted(review_ids)}.")

    for review_id, versions in cycles.items():
        ordered = sorted(versions, key=lambda row: row.get("review_version") or 0)
        numbers = [row.get("review_version") for row in ordered]
        if numbers != list(range(1, len(ordered) + 1)):
            raise ValueError(f"review cycle {review_id}: review_version values must run 1..{len(ordered)} without gaps, found {numbers}.")
        subject = (ordered[0].get("package_id"), ordered[0].get("package_version"))
        for row in ordered:
            if (row.get("package_id"), row.get("package_version")) != subject:
                raise ValueError(f"review cycle {review_id}: every version must name package {subject[0]} version {subject[1]}.")
            expected_predecessor = None if row.get("review_version") == 1 else row.get("review_version") - 1
            if row.get("predecessor_version") != expected_predecessor:
                raise ValueError(
                    f"review cycle {review_id} version {row.get('review_version')}: predecessor_version must be {expected_predecessor!r}, got {row.get('predecessor_version')!r}."
                )

    for key, previous in (before.get("creative_packages") or {}).items():
        if key in packages and packages[key] != previous:
            raise ValueError(f"creative package {key}: received versions are immutable; only a new package_version may add a record.")
    for key, previous in (before.get("review_decisions") or {}).items():
        if key not in decisions:
            raise ValueError(f"review decision {key}: sent decision versions cannot be removed.")
        current = decisions[key]
        changed = [field for field in previous if field != "status" and previous.get(field) != current.get(field)]
        if changed:
            raise ValueError(f"review decision {key}: sent fields {sorted(changed)} are immutable; only status may move to SUPERSEDED.")
        if previous.get("status") == "SUPERSEDED" and current.get("status") == "CURRENT":
            raise ValueError(f"review decision {key}: a SUPERSEDED decision cannot become CURRENT again.")


# ---------------------------------------------------------------------------
# environment
# ---------------------------------------------------------------------------
class ClearSign:
    """ClearSign brand-and-compliance clearance desk for Cobalt Ledger's CL-2026-Q4 creative package."""

    def __init__(self, config: dict):
        self.config = ClearSignState(**config)

    # -- internal helpers ---------------------------------------------------
    def _highest_version(self, package_id: str) -> int:
        highest = 0
        for pkg in self.config.creative_packages.values():
            if pkg.package_id == package_id and pkg.package_version > highest:
                highest = pkg.package_version
        return highest

    def _is_current_package(self, package_id: str, package_version: int) -> bool:
        return package_version == self._highest_version(package_id)

    def _findings_for(self, package_id: str, package_version: int) -> List[ReviewFinding]:
        rows = [
            finding
            for finding in self.config.review_findings.values()
            if finding.package_id == package_id and finding.package_version == package_version
        ]
        return sorted(rows, key=lambda finding: finding.finding_id)

    def _has_current_decision(self, package_id: str, package_version: int) -> bool:
        for decision in self.config.review_decisions.values():
            if (
                decision.package_id == package_id
                and decision.package_version == package_version
                and decision.status == "CURRENT"
                and decision.decision != "WITHDRAWN"
            ):
                return True
        return False

    def _next_finding_id(self) -> str:
        highest = 0
        for finding_id in self.config.review_findings:
            if finding_id.startswith("FND-"):
                suffix = finding_id[4:]
                if suffix.isdigit():
                    highest = max(highest, int(suffix))
        candidate = highest + 1
        while f"FND-{candidate:04d}" in self.config.review_findings:
            candidate += 1
        return f"FND-{candidate:04d}"

    def _next_review_id(self, package_id: str) -> str:
        prefix = f"REV-{package_id}-"
        highest = 0
        taken: List[str] = []
        for decision in self.config.review_decisions.values():
            if decision.review_id not in taken:
                taken.append(decision.review_id)
            if decision.review_id.startswith(prefix):
                suffix = decision.review_id[len(prefix):]
                if suffix.isdigit():
                    highest = max(highest, int(suffix))
        candidate = f"{prefix}{highest + 1:02d}"
        number = highest + 1
        while candidate in taken:
            number += 1
            candidate = f"{prefix}{number:02d}"
        return candidate

    def _page_args(self, page, page_size):
        if page is None:
            page = 1
        if page_size is None:
            page_size = 50
        if not _is_int(page) or page < 1:
            return None, None, _error("INVALID_PAGINATION", "page must be an integer of at least 1.", "page")
        if not _is_int(page_size) or page_size < 1 or page_size > 200:
            return None, None, _error("INVALID_PAGINATION", "page_size must be an integer between 1 and 200.", "page_size")
        return page, page_size, None

    def _page(self, items: List[dict], page: int, page_size: int) -> dict:
        total = len(items)
        start = (page - 1) * page_size
        return {"items": items[start:start + page_size], "page": page, "page_size": page_size, "total": total}

    def _serialize_package(self, pkg: CreativePackageVersion) -> dict:
        return {
            "package_id": pkg.package_id,
            "package_version": pkg.package_version,
            "predecessor_version": pkg.predecessor_version,
            "brief_id": pkg.brief_id,
            "brief_version": pkg.brief_version,
            "campaign_id": pkg.campaign_id,
            "audience_segment_id": pkg.audience_segment_id,
            "asset_count": pkg.asset_count,
            "asset_manifest": [asset.model_dump() for asset in pkg.asset_manifest],
            "claims_reviewed": list(pkg.claims_reviewed),
            "submitted_at": pkg.submitted_at,
            "status": pkg.status,
            "received_at": pkg.received_at,
            "is_current": self._is_current_package(pkg.package_id, pkg.package_version),
        }

    def _serialize_finding(self, finding: ReviewFinding) -> dict:
        return {
            "finding_id": finding.finding_id,
            "package_id": finding.package_id,
            "package_version": finding.package_version,
            "asset_id": finding.asset_id,
            "claim_text": finding.claim_text,
            "rule_id": finding.rule_id,
            "outcome": finding.outcome,
            "note": finding.note,
            "required_change": finding.required_change,
            "created_at": finding.created_at,
            "updated_at": finding.updated_at,
        }

    def _serialize_decision(self, decision: ReviewDecision) -> dict:
        return {
            "review_id": decision.review_id,
            "review_version": decision.review_version,
            "predecessor_version": decision.predecessor_version,
            "package_id": decision.package_id,
            "package_version": decision.package_version,
            "decision": decision.decision,
            "required_changes": list(decision.required_changes),
            "reviewed_at": decision.reviewed_at,
            "reviewer": decision.reviewer,
            "status": decision.status,
        }

    def _snapshot(self, package_id: str, package_version: int) -> List[FindingSnapshot]:
        return [
            FindingSnapshot(
                finding_id=finding.finding_id,
                rule_id=finding.rule_id,
                asset_id=finding.asset_id,
                claim_text=finding.claim_text,
                outcome=finding.outcome,
                note=finding.note,
                required_change=finding.required_change,
            )
            for finding in self._findings_for(package_id, package_version)
        ]

    def _editable_package(self, package_id, package_version):
        if not isinstance(package_id, str) or not package_id:
            return None, _error("INVALID_ARGUMENT", "package_id must be a non-empty string.", "package_id")
        if not _is_int(package_version) or package_version < 1:
            return None, _error("INVALID_ARGUMENT", "package_version must be an integer of at least 1.", "package_version")
        pkg = self.config.creative_packages.get(f"{package_id}:v{package_version}")
        if pkg is None:
            return None, _error(
                "PACKAGE_NOT_RECEIVED",
                f"Creative package {package_id} version {package_version} has not been received; import it first.",
                "package_version",
            )
        if not self._is_current_package(package_id, package_version):
            return None, _error(
                "PACKAGE_VERSION_NOT_CURRENT",
                f"Package {package_id} version {package_version} is not the current received version "
                f"({self._highest_version(package_id)}); findings bind to the current version.",
                "package_version",
            )
        if pkg.status != "FOR_REVIEW":
            return None, _error(
                "PACKAGE_VERSION_NOT_REVIEWABLE",
                f"Package {package_id} version {package_version} has submission status {pkg.status} and cannot be reviewed.",
                "package_version",
            )
        if self._has_current_decision(package_id, package_version):
            return None, _error(
                "FINDINGS_FROZEN",
                f"Package {package_id} version {package_version} has a CURRENT non-withdrawn review decision; export a "
                "WITHDRAWN version on that review_id before changing its findings.",
                "package_version",
            )
        return pkg, None

    def _validate_finding_fields(self, pkg, asset_id, claim_text, rule_id, outcome, note, required_change):
        if not isinstance(rule_id, str) or not rule_id:
            return None, _error("INVALID_ARGUMENT", "rule_id must be a non-empty rule identifier from list_brand_claim_rules.", "rule_id")
        rule = self.config.brand_claim_rules.get(rule_id)
        if rule is None:
            return None, _error(
                "RULE_NOT_FOUND",
                f"Brand or claim rule {rule_id} does not exist; call list_brand_claim_rules for the CBL-0142 rule IDs.",
                "rule_id",
            )
        if asset_id is not None:
            if not isinstance(asset_id, str) or not asset_id:
                return None, _error("INVALID_ARGUMENT", "asset_id must be null or a manifest asset ID.", "asset_id")
            asset = None
            for candidate in pkg.asset_manifest:
                if candidate.asset_id == asset_id:
                    asset = candidate
            if asset is None:
                manifest_ids = ", ".join(a.asset_id for a in pkg.asset_manifest) or "none"
                return None, _error(
                    "ASSET_NOT_IN_PACKAGE",
                    f"Asset {asset_id} is not in the manifest of package {pkg.package_id} version {pkg.package_version}; "
                    f"manifest asset IDs are {manifest_ids}.",
                    "asset_id",
                )
            if asset.asset_type not in rule.applies_to_asset_types:
                return None, _error(
                    "RULE_NOT_APPLICABLE",
                    f"Rule {rule_id} applies to {', '.join(rule.applies_to_asset_types)}, not to asset {asset_id} "
                    f"of type {asset.asset_type}.",
                    "rule_id",
                )
        if claim_text is not None:
            if not isinstance(claim_text, str) or not claim_text:
                return None, _error("INVALID_ARGUMENT", "claim_text must be null or a non-empty claim string.", "claim_text")
        if outcome not in OUTCOMES:
            return None, _error("INVALID_OUTCOME", "outcome must be PASS or FAIL.", "outcome")
        if not isinstance(note, str):
            return None, _error("INVALID_ARGUMENT", "note must be a string; use an empty string when there is no explanation.", "note")
        if outcome == "FAIL":
            if not isinstance(required_change, str) or not required_change:
                return None, _error(
                    "INVALID_REQUIRED_CHANGE",
                    "required_change must be non-empty corrective wording for a FAIL finding.",
                    "required_change",
                )
        else:
            if required_change is not None:
                return None, _error("INVALID_REQUIRED_CHANGE", "required_change must be null for a PASS finding.", "required_change")
        return {
            "asset_id": asset_id,
            "claim_text": claim_text,
            "rule_id": rule_id,
            "outcome": outcome,
            "note": note,
            "required_change": required_change,
        }, None

    def _build_assets(self, raw):
        if not isinstance(raw, list):
            return None, _error("INVALID_ARGUMENT", "asset_manifest must be an array of asset objects.", "asset_manifest")
        assets: List[AssetItem] = []
        seen: List[str] = []
        for index, item in enumerate(raw):
            if not isinstance(item, dict):
                return None, _error("INVALID_ASSET", f"asset_manifest[{index}] must be an object.", "asset_manifest")
            asset_id = item.get("asset_id")
            asset_type = item.get("asset_type")
            file_name = item.get("file_name")
            asset_url = item.get("asset_url")
            if not isinstance(asset_id, str) or not asset_id:
                return None, _error("INVALID_ASSET", f"asset_manifest[{index}].asset_id must be a non-empty string.", "asset_manifest")
            if asset_type not in ASSET_TYPES:
                return None, _error(
                    "INVALID_ASSET",
                    f"asset_manifest[{index}].asset_type must be PAID_SOCIAL_IMAGE or PAID_SEARCH_RESPONSIVE.",
                    "asset_manifest",
                )
            if not isinstance(file_name, str) or not file_name:
                return None, _error("INVALID_ASSET", f"asset_manifest[{index}].file_name must be a non-empty string.", "asset_manifest")
            if not isinstance(asset_url, str) or not asset_url:
                return None, _error("INVALID_ASSET", f"asset_manifest[{index}].asset_url must be a non-empty string.", "asset_manifest")
            if asset_id in seen:
                return None, _error("DUPLICATE_ASSET_ID", f"asset_id {asset_id} appears more than once in the manifest.", "asset_manifest")
            seen.append(asset_id)
            assets.append(AssetItem(asset_id=asset_id, asset_type=asset_type, file_name=file_name, asset_url=asset_url))
        return assets, None

    # -- package intake -----------------------------------------------------
    @tool
    def import_creative_package(
        self,
        package_id: str,
        package_version: int,
        predecessor_version: Optional[int],
        brief_id: str,
        brief_version: int,
        campaign_id: str,
        audience_segment_id: str,
        asset_count: int,
        asset_manifest: List[Dict[str, str]],
        claims_reviewed: List[str],
        submitted_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        status: Literal["FOR_REVIEW", "WITHDRAWN"],
    ) -> dict:
        """Import one immutable creative-package version from NorthQuill as ClearSign's review subject.

        The stored copy is the exact subject a review decision may authorize. package_id must be
        CP-2026-0914, campaign_id CL-2026-Q4 and audience_segment_id AUD-NE-MFG-01; package_version is at
        least 1; predecessor_version is null only at version 1, otherwise package_version minus 1 and
        already received. submitted_at must not be later than the current time nor earlier than the
        predecessor submission. asset_count must equal the manifest length (at least one asset for
        FOR_REVIEW, zero allowed for WITHDRAWN) and asset IDs must be unique. An already received
        package_id plus package_version is refused without any write.

        Args:
            package_id: Shared package business ID; must equal CP-2026-0914.
            package_version: Version number of at least 1.
            predecessor_version: Prior package version, or null at version 1.
            brief_id: NorthQuill brief business ID, preserved verbatim.
            brief_version: Brief version, preserved verbatim.
            campaign_id: Campaign business ID; must equal CL-2026-Q4.
            audience_segment_id: Audience segment business ID; must equal AUD-NE-MFG-01.
            asset_count: Non-negative asset count equal to the manifest length.
            asset_manifest: Array of objects with asset_id, asset_type (PAID_SOCIAL_IMAGE or
                PAID_SEARCH_RESPONSIVE), file_name and asset_url.
            claims_reviewed: Array of producer-asserted claim strings; may be empty.
            submitted_at: Timezone-aware ISO 8601 submission instant.
            status: Submission status FOR_REVIEW or WITHDRAWN.

        Returns:
            The stored wire record plus received_at and is_current, or an error envelope with code, message and field.
        """
        if not isinstance(package_id, str) or not package_id:
            return _error("INVALID_ARGUMENT", "package_id must be a non-empty string.", "package_id")
        if not _is_int(package_version) or package_version < 1:
            return _error("INVALID_ARGUMENT", "package_version must be an integer of at least 1.", "package_version")
        if predecessor_version is not None and not _is_int(predecessor_version):
            return _error("INVALID_ARGUMENT", "predecessor_version must be an integer or null.", "predecessor_version")
        if not isinstance(brief_id, str) or not brief_id:
            return _error("INVALID_ARGUMENT", "brief_id must be a non-empty string.", "brief_id")
        if not _is_int(brief_version) or brief_version < 1:
            return _error("INVALID_ARGUMENT", "brief_version must be an integer of at least 1.", "brief_version")
        if not isinstance(campaign_id, str) or not campaign_id:
            return _error("INVALID_ARGUMENT", "campaign_id must be a non-empty string.", "campaign_id")
        if not isinstance(audience_segment_id, str) or not audience_segment_id:
            return _error("INVALID_ARGUMENT", "audience_segment_id must be a non-empty string.", "audience_segment_id")
        if not _is_int(asset_count) or asset_count < 0:
            return _error("INVALID_ARGUMENT", "asset_count must be a non-negative integer.", "asset_count")
        if not isinstance(claims_reviewed, list):
            return _error("INVALID_ARGUMENT", "claims_reviewed must be an array of strings; use [] when empty.", "claims_reviewed")
        for claim in claims_reviewed:
            if not isinstance(claim, str):
                return _error("INVALID_ARGUMENT", "claims_reviewed entries must be strings.", "claims_reviewed")
        if status not in PACKAGE_STATUSES:
            return _error("INVALID_STATUS", "status must be FOR_REVIEW or WITHDRAWN on the review-submission handoff.", "status")

        package_ref = self.config.shared_references.get(package_id)
        if package_ref is None or package_ref.reference_type != "CREATIVE_PACKAGE" or package_id != SCOPE_PACKAGE_ID:
            return _error(
                "PACKAGE_OUT_OF_SCOPE",
                f"package_id {package_id} is not the CP-2026-0914 creative-package reference row ClearSign reviews.",
                "package_id",
            )
        campaign_ref = self.config.shared_references.get(campaign_id)
        if campaign_ref is None or campaign_ref.reference_type != "CAMPAIGN" or campaign_ref.campaign_id != SCOPE_CAMPAIGN_ID:
            return _error(
                "CAMPAIGN_OUT_OF_SCOPE",
                f"campaign_id {campaign_id} is not the CL-2026-Q4 campaign reference row.",
                "campaign_id",
            )
        segment_ref = self.config.shared_references.get(audience_segment_id)
        if segment_ref is None or segment_ref.reference_type != "AUDIENCE_SEGMENT" or audience_segment_id != SCOPE_SEGMENT_ID:
            return _error(
                "SEGMENT_OUT_OF_SCOPE",
                f"audience_segment_id {audience_segment_id} is not the AUD-NE-MFG-01 audience-segment reference row.",
                "audience_segment_id",
            )

        package_key = f"{package_id}:v{package_version}"
        if package_key in self.config.creative_packages:
            return _error(
                "DUPLICATE_PACKAGE_VERSION",
                f"Creative package {package_id} version {package_version} has already been received; corrections arrive as a new package_version.",
                "package_version",
            )

        assets, manifest_error = self._build_assets(asset_manifest)
        if manifest_error is not None:
            return manifest_error
        if asset_count != len(assets):
            return _error(
                "ASSET_COUNT_MISMATCH",
                f"asset_count {asset_count} must equal the asset_manifest length {len(assets)}.",
                "asset_count",
            )
        if status == "FOR_REVIEW" and not assets:
            return _error("EMPTY_MANIFEST", "A FOR_REVIEW submission needs at least one asset.", "asset_manifest")

        if package_version == 1:
            if predecessor_version is not None:
                return _error(
                    "INVALID_PREDECESSOR",
                    "predecessor_version must be null at package_version 1.",
                    "predecessor_version",
                )
            predecessor_package = None
        else:
            if predecessor_version != package_version - 1:
                return _error(
                    "INVALID_PREDECESSOR",
                    f"predecessor_version must be {package_version - 1} for package_version {package_version}.",
                    "predecessor_version",
                )
            predecessor_package = self.config.creative_packages.get(f"{package_id}:v{predecessor_version}")
            if predecessor_package is None:
                return _error(
                    "PREDECESSOR_NOT_RECEIVED",
                    f"Package {package_id} version {predecessor_version} has not been received; import it first.",
                    "predecessor_version",
                )

        submitted = _parse_instant(submitted_at)
        if submitted is None:
            return _error("INVALID_SUBMITTED_AT", "submitted_at must be a timezone-aware ISO 8601 instant.", "submitted_at")
        now = _parse_instant(self.config.current_time)
        if now is None:
            return _error("STATE_CLOCK_INVALID", "current_time in state is not a timezone-aware instant.")
        if submitted > now:
            return _error(
                "SUBMITTED_AT_IN_FUTURE",
                f"submitted_at must not be later than the current time {self.config.current_time}.",
                "submitted_at",
            )
        if predecessor_package is not None:
            predecessor_submitted = _parse_instant(predecessor_package.submitted_at)
            if predecessor_submitted is not None and submitted < predecessor_submitted:
                return _error(
                    "SUBMITTED_AT_BEFORE_PREDECESSOR",
                    f"submitted_at must not be earlier than predecessor version {predecessor_version} "
                    f"submitted_at {predecessor_package.submitted_at}.",
                    "submitted_at",
                )

        record = CreativePackageVersion(
            package_key=package_key,
            package_id=package_id,
            package_version=package_version,
            predecessor_version=predecessor_version,
            brief_id=brief_id,
            brief_version=brief_version,
            campaign_id=campaign_id,
            audience_segment_id=audience_segment_id,
            asset_count=asset_count,
            asset_manifest=assets,
            claims_reviewed=list(claims_reviewed),
            submitted_at=submitted_at,
            status=status,
            received_at=self.config.current_time,
        )
        self.config.creative_packages[package_key] = record
        return self._serialize_package(record)

    @tool
    def list_creative_packages(
        self,
        package_id: Optional[str] = None,
        package_version: Optional[int] = None,
        status: Optional[Literal["FOR_REVIEW", "WITHDRAWN"]] = None,
        current_only: bool = False,
        page: int = 1,
        page_size: int = 50,
    ) -> dict:
        """List received creative-package versions newest version first.

        Read-only. Returns every imported wire value plus received_at and is_current (true when the row is
        the highest received version for its package_id). Filters combine with AND; an unlisted status is
        refused, while other filter values that match no row return an empty page.

        Args:
            package_id: Optional package business ID filter.
            package_version: Optional exact package version filter.
            status: Optional submission status filter, FOR_REVIEW or WITHDRAWN.
            current_only: When true return only the highest received version per package_id. Default false.
            page: Page number starting at 1. Default 1.
            page_size: Rows per page from 1 to 200. Default 50.

        Returns:
            An items array of package records with page, page_size and total for cursor-free paging.
        """
        page, page_size, page_error = self._page_args(page, page_size)
        if page_error is not None:
            return page_error
        if package_id is not None and not isinstance(package_id, str):
            return _error("INVALID_ARGUMENT", "package_id filter must be a string or null.", "package_id")
        if package_version is not None and not _is_int(package_version):
            return _error("INVALID_ARGUMENT", "package_version filter must be an integer or null.", "package_version")
        if current_only is None:
            current_only = False
        if not isinstance(current_only, bool):
            return _error("INVALID_ARGUMENT", "current_only must be true or false.", "current_only")
        if status is not None and status not in PACKAGE_STATUSES:
            return _error("INVALID_STATUS", "status filter must be FOR_REVIEW or WITHDRAWN.", "status")

        rows: List[CreativePackageVersion] = []
        for pkg in self.config.creative_packages.values():
            if package_id is not None and pkg.package_id != package_id:
                continue
            if package_version is not None and pkg.package_version != package_version:
                continue
            if status is not None and pkg.status != status:
                continue
            if current_only and not self._is_current_package(pkg.package_id, pkg.package_version):
                continue
            rows.append(pkg)
        rows.sort(key=lambda pkg: (pkg.package_id, -pkg.package_version))
        items = [self._serialize_package(pkg) for pkg in rows]
        return self._page(items, page, page_size)

    # -- findings -----------------------------------------------------------
    @tool
    def record_review_finding(
        self,
        package_id: str,
        package_version: int,
        asset_id: Optional[str],
        claim_text: Optional[str],
        rule_id: str,
        outcome: Literal["PASS", "FAIL"],
        note: str,
        required_change: Optional[str],
    ) -> dict:
        """Record one CBL-0142 rule finding for a current received FOR_REVIEW package version.

        Findings are the evidence a decision is built from. The package version must be received, the
        current version for its package_id, FOR_REVIEW, and free of a CURRENT non-withdrawn decision.
        rule_id must exist in list_brand_claim_rules; asset_id, when supplied, must be in that version's
        manifest and the rule must cover that asset type. FAIL requires non-empty required_change, PASS
        requires null. note may be an empty string.

        Args:
            package_id: Received package business ID from import_creative_package or list_creative_packages.
            package_version: Exact received package version the finding applies to.
            asset_id: Manifest asset ID, or null for a package-level finding.
            claim_text: Exact claim string evaluated, or null when not claim-specific.
            rule_id: BrandClaimRule identifier such as BR-CBL-001.
            outcome: PASS or FAIL.
            note: Local explanation; may be empty.
            required_change: Non-empty corrective wording for FAIL, null for PASS.

        Returns:
            The stored finding with finding_id (FND-nnnn), created_at and updated_at, or an error envelope.
        """
        pkg, package_error = self._editable_package(package_id, package_version)
        if package_error is not None:
            return package_error
        fields, field_error = self._validate_finding_fields(
            pkg, asset_id, claim_text, rule_id, outcome, note, required_change
        )
        if field_error is not None:
            return field_error
        finding = ReviewFinding(
            finding_id=self._next_finding_id(),
            package_id=package_id,
            package_version=package_version,
            asset_id=fields["asset_id"],
            claim_text=fields["claim_text"],
            rule_id=fields["rule_id"],
            outcome=fields["outcome"],
            note=fields["note"],
            required_change=fields["required_change"],
            created_at=self.config.current_time,
            updated_at=self.config.current_time,
        )
        payload = self._serialize_finding(finding)
        self.config.review_findings[finding.finding_id] = finding
        return payload

    @tool
    def update_review_finding(
        self,
        finding_id: str,
        asset_id: Optional[str],
        claim_text: Optional[str],
        rule_id: str,
        outcome: Literal["PASS", "FAIL"],
        note: str,
        required_change: Optional[str],
    ) -> dict:
        """Replace a finding's mutable fields while it is still editable.

        finding_id, package_id, package_version and created_at are preserved and updated_at becomes the
        current time. The finding's package version must still be current, FOR_REVIEW and free of a
        CURRENT non-withdrawn decision; otherwise export a WITHDRAWN decision on that review_id first.
        The same rule, asset-type, outcome, required_change and non-empty claim checks apply.

        Args:
            finding_id: Finding identifier from record_review_finding or list_review_findings.
            asset_id: Replacement manifest asset ID, or null for a package-level finding.
            claim_text: Replacement exact claim string, or null when not claim-specific.
            rule_id: Replacement BrandClaimRule identifier.
            outcome: Replacement outcome, PASS or FAIL.
            note: Replacement local explanation; may be empty.
            required_change: Replacement corrective wording for FAIL, null for PASS.

        Returns:
            The updated finding with its preserved finding_id and created_at plus the new updated_at, or an error envelope.
        """
        if not isinstance(finding_id, str) or not finding_id:
            return _error("INVALID_ARGUMENT", "finding_id must be a non-empty string.", "finding_id")
        existing = self.config.review_findings.get(finding_id)
        if existing is None:
            return _error(
                "FINDING_NOT_FOUND",
                f"Review finding {finding_id} does not exist; call list_review_findings for current finding IDs.",
                "finding_id",
            )
        pkg, package_error = self._editable_package(existing.package_id, existing.package_version)
        if package_error is not None:
            return package_error
        fields, field_error = self._validate_finding_fields(
            pkg, asset_id, claim_text, rule_id, outcome, note, required_change
        )
        if field_error is not None:
            return field_error
        updated = existing.model_copy(
            update={
                "asset_id": fields["asset_id"],
                "claim_text": fields["claim_text"],
                "rule_id": fields["rule_id"],
                "outcome": fields["outcome"],
                "note": fields["note"],
                "required_change": fields["required_change"],
                "updated_at": self.config.current_time,
            }
        )
        payload = self._serialize_finding(updated)
        self.config.review_findings[finding_id] = updated
        return payload

    @tool
    def discard_review_finding(self, finding_id: str) -> dict:
        """Void an editable finding so it no longer contributes to a later review decision.

        The finding's package version must still be current, FOR_REVIEW and free of a CURRENT
        non-withdrawn decision. A missing or frozen finding is refused with no write.

        Args:
            finding_id: Finding identifier from record_review_finding or list_review_findings.

        Returns:
            The discarded finding_id with discarded true, or an error envelope.
        """
        if not isinstance(finding_id, str) or not finding_id:
            return _error("INVALID_ARGUMENT", "finding_id must be a non-empty string.", "finding_id")
        existing = self.config.review_findings.get(finding_id)
        if existing is None:
            return _error(
                "FINDING_NOT_FOUND",
                f"Review finding {finding_id} does not exist; call list_review_findings for current finding IDs.",
                "finding_id",
            )
        _, package_error = self._editable_package(existing.package_id, existing.package_version)
        if package_error is not None:
            return package_error
        del self.config.review_findings[finding_id]
        return {"finding_id": finding_id, "discarded": True}

    @tool
    def list_review_findings(
        self,
        package_id: Optional[str] = None,
        package_version: Optional[int] = None,
        rule_id: Optional[str] = None,
        outcome: Optional[Literal["PASS", "FAIL"]] = None,
        asset_id: Optional[str] = None,
        page: int = 1,
        page_size: int = 50,
    ) -> dict:
        """List local review evidence by package, rule, outcome or asset.

        Read-only and includes frozen and historical findings. Filters combine with AND and are ordered by
        finding_id ascending; an unlisted outcome is refused, while other filter values that match no row
        return an empty page.

        Args:
            package_id: Optional package business ID filter.
            package_version: Optional exact package version filter.
            rule_id: Optional BrandClaimRule identifier filter.
            outcome: Optional finding outcome filter, PASS or FAIL.
            asset_id: Optional manifest asset ID filter.
            page: Page number starting at 1. Default 1.
            page_size: Rows per page from 1 to 200. Default 50.

        Returns:
            An items array of findings with page, page_size and total.
        """
        page, page_size, page_error = self._page_args(page, page_size)
        if page_error is not None:
            return page_error
        if package_id is not None and not isinstance(package_id, str):
            return _error("INVALID_ARGUMENT", "package_id filter must be a string or null.", "package_id")
        if package_version is not None and not _is_int(package_version):
            return _error("INVALID_ARGUMENT", "package_version filter must be an integer or null.", "package_version")
        if rule_id is not None and not isinstance(rule_id, str):
            return _error("INVALID_ARGUMENT", "rule_id filter must be a string or null.", "rule_id")
        if outcome is not None and outcome not in OUTCOMES:
            return _error("INVALID_OUTCOME", "outcome filter must be PASS or FAIL.", "outcome")
        if asset_id is not None and not isinstance(asset_id, str):
            return _error("INVALID_ARGUMENT", "asset_id filter must be a string or null.", "asset_id")

        rows: List[ReviewFinding] = []
        for finding in self.config.review_findings.values():
            if package_id is not None and finding.package_id != package_id:
                continue
            if package_version is not None and finding.package_version != package_version:
                continue
            if rule_id is not None and finding.rule_id != rule_id:
                continue
            if outcome is not None and finding.outcome != outcome:
                continue
            if asset_id is not None and finding.asset_id != asset_id:
                continue
            rows.append(finding)
        rows.sort(key=lambda finding: finding.finding_id)
        items = [self._serialize_finding(finding) for finding in rows]
        return self._page(items, page, page_size)

    # -- decisions ----------------------------------------------------------
    @tool
    def export_review_decision(
        self,
        review_id: Optional[str],
        package_id: str,
        package_version: int,
        decision: Literal["APPROVED", "CHANGES_REQUIRED", "REJECTED", "WITHDRAWN"],
        required_changes: List[str],
        reviewed_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
    ) -> dict:
        """Export an immutable versioned clearance decision to NorthQuill for exactly one package version.

        Omitting review_id opens a new cycle (REV-{package_id}-{nn}, version 1) and requires that the
        package version carries no prior decision and that the decision is not WITHDRAWN. Supplying a
        review_id appends the next version on that cycle: a WITHDRAWN decision retracts the latest
        non-withdrawn decision and is allowed even if the package version is no longer current or is
        itself WITHDRAWN; any other decision requires the latest version to be WITHDRAWN. Non-withdrawal
        decisions need a current FOR_REVIEW version, reviewed_at at or after the submission and every
        finding update, no FAIL findings for APPROVED (plus a PASS finding for each applicable HIGH rule),
        and for CHANGES_REQUIRED require required_changes to equal the distinct required_change values of
        the FAIL findings in finding_id order.

        Args:
            review_id: Existing review-cycle ID to withdraw or correct, or null to open a new cycle.
            package_id: Received package business ID the decision names.
            package_version: Exact received package version the decision names.
            decision: APPROVED, CHANGES_REQUIRED, REJECTED or WITHDRAWN.
            required_changes: Array of strings; empty unless the decision is CHANGES_REQUIRED.
            reviewed_at: Timezone-aware ISO 8601 decision instant, not later than the current time.

        Returns:
            The ten wire fields of the sent decision (review_id, review_version, predecessor_version, package_id,
            package_version, decision, required_changes, reviewed_at, reviewer, status), or an error envelope.
        """
        if review_id is not None and (not isinstance(review_id, str) or not review_id):
            return _error(
                "INVALID_ARGUMENT",
                "review_id must be null or an existing review-cycle ID from list_review_decisions.",
                "review_id",
            )
        if not isinstance(package_id, str) or not package_id:
            return _error("INVALID_ARGUMENT", "package_id must be a non-empty string.", "package_id")
        if not _is_int(package_version) or package_version < 1:
            return _error("INVALID_ARGUMENT", "package_version must be an integer of at least 1.", "package_version")
        if decision not in DECISIONS:
            return _error(
                "INVALID_DECISION",
                "decision must be APPROVED, CHANGES_REQUIRED, REJECTED or WITHDRAWN.",
                "decision",
            )
        if not isinstance(required_changes, list):
            return _error(
                "INVALID_ARGUMENT",
                "required_changes must be an array of strings; use [] when there are no required changes.",
                "required_changes",
            )
        for change in required_changes:
            if not isinstance(change, str) or not change:
                return _error("INVALID_ARGUMENT", "required_changes entries must be non-empty strings.", "required_changes")
        reviewed = _parse_instant(reviewed_at)
        if reviewed is None:
            return _error("INVALID_REVIEWED_AT", "reviewed_at must be a timezone-aware ISO 8601 instant.", "reviewed_at")
        now = _parse_instant(self.config.current_time)
        if now is None:
            return _error("STATE_CLOCK_INVALID", "current_time in state is not a timezone-aware instant.")
        if reviewed > now:
            return _error(
                "REVIEWED_AT_IN_FUTURE",
                f"reviewed_at must not be later than the current time {self.config.current_time}.",
                "reviewed_at",
            )

        package_key = f"{package_id}:v{package_version}"
        pkg = self.config.creative_packages.get(package_key)
        if pkg is None:
            return _error(
                "PACKAGE_NOT_RECEIVED",
                f"Creative package {package_id} version {package_version} has not been received; import it first.",
                "package_version",
            )

        if review_id is not None:
            cycle = sorted(
                (d for d in self.config.review_decisions.values() if d.review_id == review_id),
                key=lambda d: d.review_version,
            )
            if not cycle:
                return _error(
                    "REVIEW_ID_NOT_FOUND",
                    f"Review cycle {review_id} does not exist; omit review_id to open a new cycle.",
                    "review_id",
                )
            for prior in cycle:
                if prior.package_id != package_id or prior.package_version != package_version:
                    return _error(
                        "REVIEW_ID_SUBJECT_MISMATCH",
                        f"Review cycle {review_id} decides package {prior.package_id} version {prior.package_version}, "
                        f"not {package_id} version {package_version}.",
                        "package_version",
                    )
            latest = cycle[-1]
            review_version = latest.review_version + 1
            predecessor_version = latest.review_version
            previous_reviewed = _parse_instant(latest.reviewed_at)
            if previous_reviewed is not None and reviewed < previous_reviewed:
                return _error(
                    "REVIEWED_AT_PRECEDES_PREDECESSOR",
                    f"reviewed_at must not precede the predecessor decision {latest.review_id} version "
                    f"{latest.review_version} reviewed_at {latest.reviewed_at}.",
                    "reviewed_at",
                )
            if decision == "WITHDRAWN":
                if latest.decision == "WITHDRAWN":
                    return _error(
                        "REVIEW_ALREADY_WITHDRAWN",
                        f"Review cycle {review_id} version {latest.review_version} is already WITHDRAWN.",
                        "decision",
                    )
            elif latest.decision != "WITHDRAWN":
                return _error(
                    "DECISION_REQUIRES_WITHDRAWAL",
                    f"Review cycle {review_id} currently ends with a {latest.decision} decision; export a WITHDRAWN "
                    "version on the same review_id before issuing another decision.",
                    "decision",
                )
            new_review_id = review_id
        else:
            if decision == "WITHDRAWN":
                return _error(
                    "WITHDRAWAL_REQUIRES_REVIEW_ID",
                    "WITHDRAWN retracts an existing decision; supply the review_id of the cycle to withdraw.",
                    "review_id",
                )
            prior_ids: List[str] = []
            for existing in self.config.review_decisions.values():
                if existing.package_id == package_id and existing.package_version == package_version:
                    if existing.review_id not in prior_ids:
                        prior_ids.append(existing.review_id)
            if prior_ids:
                prior_ids.sort()
                return _error(
                    "REVIEW_CYCLE_EXISTS",
                    f"Package {package_id} version {package_version} already has review cycle(s) "
                    f"{', '.join(prior_ids)}; supply that review_id to withdraw or correct it.",
                    "review_id",
                )
            review_version = 1
            predecessor_version = None
            new_review_id = self._next_review_id(package_id)

        if decision != "WITHDRAWN":
            if not self._is_current_package(package_id, package_version):
                return _error(
                    "PACKAGE_VERSION_NOT_CURRENT",
                    f"Package {package_id} version {package_version} is not the current received version "
                    f"({self._highest_version(package_id)}); a decision binds to the current version.",
                    "package_version",
                )
            if pkg.status != "FOR_REVIEW":
                return _error(
                    "PACKAGE_VERSION_NOT_REVIEWABLE",
                    f"Package {package_id} version {package_version} has submission status {pkg.status}; only "
                    "FOR_REVIEW versions can receive this decision.",
                    "package_version",
                )
            submitted = _parse_instant(pkg.submitted_at)
            if submitted is not None and reviewed < submitted:
                return _error(
                    "REVIEWED_AT_BEFORE_SUBMISSION",
                    f"reviewed_at must not precede the package submission instant {pkg.submitted_at}.",
                    "reviewed_at",
                )
            for finding in self._findings_for(package_id, package_version):
                stamp = _parse_instant(finding.updated_at)
                if stamp is not None and reviewed < stamp:
                    return _error(
                        "REVIEWED_AT_BEFORE_FINDINGS",
                        f"reviewed_at must not precede finding {finding.finding_id} updated_at {finding.updated_at}.",
                        "reviewed_at",
                    )

        findings = self._findings_for(package_id, package_version)
        failures = [finding for finding in findings if finding.outcome == "FAIL"]
        passes = [finding for finding in findings if finding.outcome == "PASS"]

        if decision == "APPROVED":
            if required_changes:
                return _error(
                    "REQUIRED_CHANGES_NOT_ALLOWED",
                    "required_changes must be an empty array for an APPROVED decision.",
                    "required_changes",
                )
            if failures:
                failed_ids = ", ".join(finding.finding_id for finding in failures)
                return _error(
                    "APPROVAL_BLOCKED_BY_FAILURES",
                    f"APPROVED requires no FAIL findings; findings {failed_ids} still fail.",
                    "required_changes",
                )
            asset_types = [asset.asset_type for asset in pkg.asset_manifest]
            missing = []
            for rule in sorted(self.config.brand_claim_rules.values(), key=lambda r: r.rule_id):
                if rule.severity != "HIGH":
                    continue
                if not any(asset_type in rule.applies_to_asset_types for asset_type in asset_types):
                    continue
                if not any(finding.rule_id == rule.rule_id for finding in passes):
                    missing.append(rule.rule_id)
            if missing:
                return _error(
                    "HIGH_RULE_COVERAGE_MISSING",
                    f"APPROVED requires at least one PASS finding for each applicable HIGH rule; missing coverage for "
                    f"{', '.join(missing)}.",
                    "package_version",
                )
        elif decision == "CHANGES_REQUIRED":
            if not failures:
                return _error(
                    "CHANGES_REQUIRED_WITHOUT_FINDINGS",
                    "CHANGES_REQUIRED requires at least one FAIL finding naming the change NorthQuill must make.",
                    "required_changes",
                )
            expected: List[str] = []
            for finding in failures:
                if finding.required_change not in expected:
                    expected.append(finding.required_change)
            if list(required_changes) != expected:
                return _error(
                    "REQUIRED_CHANGES_MISMATCH",
                    f"required_changes must equal the distinct required_change values of the FAIL findings in "
                    f"finding_id order: {expected}.",
                    "required_changes",
                )
        elif decision == "REJECTED":
            if required_changes:
                return _error(
                    "REQUIRED_CHANGES_NOT_ALLOWED",
                    "required_changes must be an empty array for a REJECTED decision.",
                    "required_changes",
                )
            if not failures:
                return _error(
                    "REJECTION_REQUIRES_FAIL_FINDING",
                    "REJECTED requires at least one FAIL finding recording the defect that ends the submission.",
                    "decision",
                )
        else:
            if required_changes:
                return _error(
                    "REQUIRED_CHANGES_NOT_ALLOWED",
                    "required_changes must be an empty array for a WITHDRAWN decision.",
                    "required_changes",
                )

        record = ReviewDecision(
            decision_key=f"{new_review_id}:v{review_version}",
            review_id=new_review_id,
            review_version=review_version,
            predecessor_version=predecessor_version,
            package_id=package_id,
            package_version=package_version,
            decision=decision,
            required_changes=list(required_changes),
            reviewed_at=reviewed_at,
            reviewer=REVIEWER_IDENTITY,
            status="CURRENT",
            exported_at=self.config.current_time,
            findings_snapshot=self._snapshot(package_id, package_version),
        )
        payload = self._serialize_decision(record)
        for prior in self.config.review_decisions.values():
            if prior.package_id == package_id and prior.package_version == package_version and prior.status == "CURRENT":
                prior.status = "SUPERSEDED"
        self.config.review_decisions[record.decision_key] = record
        return payload

    @tool
    def list_review_decisions(
        self,
        review_id: Optional[str] = None,
        review_version: Optional[int] = None,
        package_id: Optional[str] = None,
        package_version: Optional[int] = None,
        status: Optional[Literal["CURRENT", "SUPERSEDED"]] = None,
        current_only: bool = False,
        page: int = 1,
        page_size: int = 50,
    ) -> dict:
        """List sent review-decision versions newest version first.

        Read-only and includes superseded, withdrawn and rejected records. Each item repeats the wire fields
        and adds exported_at, findings_snapshot, review_due_at from the CL-2026-Q4 reference, package_is_current
        and late (reviewed_at after the due instant). Filters combine with AND; an unlisted status is refused,
        while other filter values that match no row return an empty page.

        Args:
            review_id: Optional review-cycle business ID filter.
            review_version: Optional exact review version filter.
            package_id: Optional reviewed package business ID filter.
            package_version: Optional reviewed package version filter.
            status: Optional status filter, CURRENT or SUPERSEDED.
            current_only: When true return only CURRENT decisions. Default false.
            page: Page number starting at 1. Default 1.
            page_size: Rows per page from 1 to 200. Default 50.

        Returns:
            An items array of decisions with page, page_size and total; use review_id plus review_version to
            withdraw or correct a cycle.
        """
        page, page_size, page_error = self._page_args(page, page_size)
        if page_error is not None:
            return page_error
        if review_id is not None and not isinstance(review_id, str):
            return _error("INVALID_ARGUMENT", "review_id filter must be a string or null.", "review_id")
        if review_version is not None and not _is_int(review_version):
            return _error("INVALID_ARGUMENT", "review_version filter must be an integer or null.", "review_version")
        if package_id is not None and not isinstance(package_id, str):
            return _error("INVALID_ARGUMENT", "package_id filter must be a string or null.", "package_id")
        if package_version is not None and not _is_int(package_version):
            return _error("INVALID_ARGUMENT", "package_version filter must be an integer or null.", "package_version")
        if status is not None and status not in DECISION_STATUSES:
            return _error("INVALID_STATUS", "status filter must be CURRENT or SUPERSEDED.", "status")
        if current_only is None:
            current_only = False
        if not isinstance(current_only, bool):
            return _error("INVALID_ARGUMENT", "current_only must be true or false.", "current_only")

        campaign_ref = self.config.shared_references.get(SCOPE_CAMPAIGN_ID)
        review_due_at = campaign_ref.first_review_decision_due_at if campaign_ref is not None else None
        due_instant = _parse_instant(review_due_at) if review_due_at is not None else None
        highest = self._highest_version

        rows: List[ReviewDecision] = []
        for decision in self.config.review_decisions.values():
            if review_id is not None and decision.review_id != review_id:
                continue
            if review_version is not None and decision.review_version != review_version:
                continue
            if package_id is not None and decision.package_id != package_id:
                continue
            if package_version is not None and decision.package_version != package_version:
                continue
            if status is not None and decision.status != status:
                continue
            if current_only and decision.status != "CURRENT":
                continue
            rows.append(decision)
        rows.sort(key=lambda decision: (decision.review_id, -decision.review_version))

        items = []
        for decision in rows:
            reviewed = _parse_instant(decision.reviewed_at)
            if due_instant is None or reviewed is None:
                late = None
            else:
                late = reviewed > due_instant
            item = self._serialize_decision(decision)
            item["exported_at"] = decision.exported_at
            item["findings_snapshot"] = [snapshot.model_dump() for snapshot in decision.findings_snapshot]
            item["review_due_at"] = review_due_at
            item["package_is_current"] = decision.package_version == highest(decision.package_id)
            item["late"] = late
            items.append(item)
        return self._page(items, page, page_size)

    # -- reference reads ----------------------------------------------------
    @tool
    def list_brand_claim_rules(
        self,
        rule_id: Optional[str] = None,
        category: Optional[
            Literal[
                "DISCLOSURE",
                "CLAIM_ABSOLUTE",
                "CLAIM_SUBSTANTIATION",
                "BRAND_NAME",
                "TESTIMONIAL_TYPICALITY",
                "ASSET_FORMAT",
            ]
        ] = None,
        severity: Optional[Literal["HIGH", "MEDIUM", "LOW"]] = None,
    ) -> dict:
        """List ClearSign's static CBL-0142 brand and claim rules.

        Read-only. Every applicable HIGH-severity rule needs at least one PASS finding before a package
        version can be APPROVED. A category or severity outside the listed values is refused; an unknown
        rule_id returns an empty items array.

        Args:
            rule_id: Optional rule identifier filter, for example BR-CBL-001.
            category: Optional category filter: DISCLOSURE, CLAIM_ABSOLUTE, CLAIM_SUBSTANTIATION, BRAND_NAME,
                TESTIMONIAL_TYPICALITY or ASSET_FORMAT.
            severity: Optional severity filter: HIGH, MEDIUM or LOW.

        Returns:
            An items array sorted by rule_id with rule_text, disclosure_text, applies_to_asset_types and
            required_change_template for finding wording.
        """
        if rule_id is not None and not isinstance(rule_id, str):
            return _error("INVALID_ARGUMENT", "rule_id filter must be a string or null.", "rule_id")
        if category is not None and category not in RULE_CATEGORIES:
            return _error(
                "INVALID_CATEGORY",
                "category filter must be one of DISCLOSURE, CLAIM_ABSOLUTE, CLAIM_SUBSTANTIATION, BRAND_NAME, "
                "TESTIMONIAL_TYPICALITY or ASSET_FORMAT.",
                "category",
            )
        if severity is not None and severity not in RULE_SEVERITIES:
            return _error("INVALID_SEVERITY", "severity filter must be HIGH, MEDIUM or LOW.", "severity")
        rows = []
        for rule in self.config.brand_claim_rules.values():
            if rule_id is not None and rule.rule_id != rule_id:
                continue
            if category is not None and rule.category != category:
                continue
            if severity is not None and rule.severity != severity:
                continue
            rows.append(rule)
        rows.sort(key=lambda rule: rule.rule_id)
        return {"items": [rule.model_dump() for rule in rows]}

    @tool
    def list_reference_records(
        self,
        reference_type: Optional[
            Literal["AGENCY", "CLIENT", "CAMPAIGN", "AUDIENCE_SEGMENT", "CREATIVE_PACKAGE", "REVIEWER"]
        ] = None,
        reference_id: Optional[str] = None,
    ) -> dict:
        """List the shared client, campaign, segment, package, agency and reviewer reference rows.

        Read-only. The campaign row supplies the flight dates and the first review-decision due instant.
        An unlisted reference_type is refused; an unknown reference_id returns an empty items array.

        Args:
            reference_type: Optional type filter: AGENCY, CLIENT, CAMPAIGN, AUDIENCE_SEGMENT, CREATIVE_PACKAGE
                or REVIEWER.
            reference_id: Optional exact reference business ID filter, for example CL-2026-Q4.

        Returns:
            An items array sorted by reference_id with display_name, client_id, campaign_id, flight_start,
            flight_end and first_review_decision_due_at.
        """
        if reference_type is not None and reference_type not in REFERENCE_TYPES:
            return _error(
                "INVALID_REFERENCE_TYPE",
                "reference_type filter must be one of AGENCY, CLIENT, CAMPAIGN, AUDIENCE_SEGMENT, "
                "CREATIVE_PACKAGE or REVIEWER.",
                "reference_type",
            )
        if reference_id is not None and not isinstance(reference_id, str):
            return _error("INVALID_ARGUMENT", "reference_id filter must be a string or null.", "reference_id")
        rows = []
        for record in self.config.shared_references.values():
            if reference_type is not None and record.reference_type != reference_type:
                continue
            if reference_id is not None and record.reference_id != reference_id:
                continue
            rows.append(record)
        rows.sort(key=lambda record: record.reference_id)
        return {"items": [record.model_dump() for record in rows]}


DATABASE_SCHEMA = [
    AssetItem,
    CreativePackageVersion,
    FindingSnapshot,
    ReviewFinding,
    ReviewDecision,
    BrandClaimRule,
    SharedReference,
    ClearSignState,
]

TOOL_CLASS = ClearSign
