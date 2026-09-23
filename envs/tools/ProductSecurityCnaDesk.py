"""ProductSecurityCnaDesk — vendor PSIRT / CNA vulnerability disclosure, CVE publication
and exploitation-driven remediation desk.

The module exposes one Pydantic v2 state model plus the tool class that mutates it.
Every piece of state lives in ``ProductSecurityCnaDesk.config``.
"""

import re
from datetime import date, datetime, timedelta
from math import floor
from typing import Dict, List, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

# --------------------------------------------------------------------------------------
# Controlled vocabularies and reference tables (module constants, not state)
# --------------------------------------------------------------------------------------

REPORT_STATES = [
    "received",
    "acknowledged",
    "triaged_valid",
    "triaged_duplicate",
    "triaged_informational",
    "triaged_out_of_scope",
    "withdrawn",
]
TRIAGE_DECISIONS = ["valid", "duplicate", "informational", "out_of_scope", "withdrawn"]
TRIAGE_STATE_BY_DECISION = {
    "valid": "triaged_valid",
    "duplicate": "triaged_duplicate",
    "informational": "triaged_informational",
    "out_of_scope": "triaged_out_of_scope",
    "withdrawn": "withdrawn",
}
CVE_STATES = ["RESERVED", "PUBLISHED", "REJECTED"]
ADVISORY_STATES = ["triage", "draft", "published", "closed", "withdrawn"]
SEVERITIES = ["critical", "high", "medium", "low"]
CHANNELS = [
    "web_form",
    "email",
    "bug_bounty",
    "partner",
    "coordinating_cna",
    "internal_discovery",
]
EXPLOITATION_STATUSES = [
    "none",
    "proof_of_concept",
    "weaponized",
    "actively_exploited",
    "unknown",
]
CREDIT_TYPES = [
    "analyst",
    "finder",
    "reporter",
    "coordinator",
    "remediation_developer",
    "remediation_reviewer",
    "remediation_verifier",
    "tool",
    "sponsor",
    "other",
]
CREDIT_STATES = ["accepted", "declined", "pending"]
ECOSYSTEMS = [
    "rubygems",
    "npm",
    "pip",
    "maven",
    "nuget",
    "composer",
    "go",
    "rust",
    "erlang",
    "actions",
    "pub",
    "other",
    "swift",
]
OSV_ECOSYSTEM_MAP = {
    "pip": "PyPI",
    "go": "Go",
    "rust": "crates.io",
    "rubygems": "RubyGems",
    "composer": "Packagist",
    "erlang": "Hex",
    "actions": "GitHub Actions",
}
REFERENCE_TAGS = [
    "advisory",
    "article",
    "bug",
    "exploit",
    "fix",
    "mailing-list",
    "mitigation",
    "tool",
    "press",
]
CVE_TAGS = [
    "disputed",
    "unsupported-when-assigned",
    "exclusively-hosted-service",
    "insecure-default-config",
]
COUNTERPARTY_ROLES = [
    "reporter",
    "upstream_supplier",
    "coordinating_cna",
    "parent_root",
    "cisa",
    "internal_team",
    "downstream_consumer",
]
EMBARGO_PERMITTED_ROLES = [
    "reporter",
    "internal_team",
    "coordinating_cna",
    "parent_root",
    "upstream_supplier",
    "cisa",
]
VERIFICATION_METHODS = [
    "reproduction_attempt",
    "unit_test",
    "vendor_attestation",
    "independent_research",
]
TASK_STATUSES = ["open", "fix_in_progress", "fix_released", "verified", "exception"]
SLA_BASES = ["vendor_policy", "kev", "pci_dss"]
KW_REPORT = "^VR-[0-9]{4}-[0-9]{4}$"
KW_CVE = "^CVE-[0-9]{4}-[0-9]{4,19}$"

RE_CVE_ID = re.compile(r"^CVE-[0-9]{4}-[0-9]{4,19}$")
RE_CWE = re.compile(r"^CWE-[0-9]+$")
RE_CVSS = re.compile(r"^(CVSS:3\.[01]|CVSS:4\.0)/")
RE_DATE = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$")

CVSS_SEVERITY_BANDS = [
    {"score": "0.0", "rating": "None"},
    {"score": "0.1-3.9", "rating": "Low"},
    {"score": "4.0-6.9", "rating": "Medium"},
    {"score": "7.0-8.9", "rating": "High"},
    {"score": "9.0-10.0", "rating": "Critical"},
]

CWE_TABLE = [
    {"cwe_id": "CWE-79", "name": "Improper Neutralization of Input During Web Page Generation ('Cross-site Scripting')", "top25_2025": "rank 1"},
    {"cwe_id": "CWE-89", "name": "Improper Neutralization of Special Elements used in an SQL Command ('SQL Injection')", "top25_2025": "rank 2"},
    {"cwe_id": "CWE-787", "name": "Out-of-bounds Write", "top25_2025": "member"},
    {"cwe_id": "CWE-352", "name": "Cross-Site Request Forgery (CSRF)", "top25_2025": "member"},
    {"cwe_id": "CWE-22", "name": "Improper Limitation of a Pathname to a Restricted Directory ('Path Traversal')", "top25_2025": "member"},
    {"cwe_id": "CWE-125", "name": "Out-of-bounds Read", "top25_2025": "member"},
    {"cwe_id": "CWE-78", "name": "Improper Neutralization of Special Elements used in an OS Command ('OS Command Injection')", "top25_2025": "member"},
    {"cwe_id": "CWE-416", "name": "Use After Free", "top25_2025": "member"},
    {"cwe_id": "CWE-862", "name": "Missing Authorization", "top25_2025": "member"},
    {"cwe_id": "CWE-434", "name": "Unrestricted Upload of File with Dangerous Type", "top25_2025": "member"},
    {"cwe_id": "CWE-94", "name": "Improper Control of Generation of Code ('Code Injection')", "top25_2025": "member"},
    {"cwe_id": "CWE-20", "name": "Improper Input Validation", "top25_2025": "member"},
    {"cwe_id": "CWE-77", "name": "Improper Neutralization of Special Elements used in a Command ('Command Injection')", "top25_2025": "member"},
    {"cwe_id": "CWE-287", "name": "Improper Authentication", "top25_2025": "member"},
    {"cwe_id": "CWE-269", "name": "Improper Privilege Management", "top25_2025": "member"},
    {"cwe_id": "CWE-502", "name": "Deserialization of Untrusted Data", "top25_2025": "member"},
    {"cwe_id": "CWE-190", "name": "Integer Overflow or Wraparound", "top25_2025": "member"},
    {"cwe_id": "CWE-798", "name": "Use of Hard-coded Credentials", "top25_2025": "member"},
    {"cwe_id": "CWE-918", "name": "Server-Side Request Forgery (SSRF)", "top25_2025": "member"},
    {"cwe_id": "CWE-306", "name": "Missing Authentication for Critical Function", "top25_2025": "member"},
    {"cwe_id": "CWE-121", "name": "Stack-based Buffer Overflow", "top25_2025": "member"},
    {"cwe_id": "CWE-122", "name": "Heap-based Buffer Overflow", "top25_2025": "member"},
    {"cwe_id": "CWE-276", "name": "Incorrect Default Permissions", "top25_2025": "member"},
    {"cwe_id": "CWE-362", "name": "Race Condition", "top25_2025": "member"},
    {"cwe_id": "CWE-648", "name": "Incorrect Use of Privileged APIs", "top25_2025": "member"},
    {"cwe_id": "CWE-693", "name": "Protection Mechanism Failure", "top25_2025": "member"},
    {"cwe_id": "CWE-754", "name": "Improper Check for Unusual or Exceptional Conditions", "top25_2025": "member"},
    {"cwe_id": "CWE-863", "name": "Incorrect Authorization", "top25_2025": "member"},
    {"cwe_id": "CWE-88", "name": "Improper Neutralization of Argument Delimiters in a Command ('Argument Injection')", "top25_2025": "member"},
    {"cwe_id": "CWE-96", "name": "Improper Neutralization of Directives in Statically Saved Code ('Static Code Injection')", "top25_2025": "member"},
    {"cwe_id": "CWE-908", "name": "Use of Uninitialized Resource", "top25_2025": "member"},
]

DISCLOSURE_POLICIES = [
    {"policy": "aisle.com (CNA)", "acknowledgement": "5 business days", "assessment": "10 business days initial assessment", "disclosure": "negotiated; CVSS v4.0 for scoring"},
    {"policy": "Erlang Ecosystem Foundation (CNA)", "acknowledgement": "2 business days", "assessment": "assessment after ack", "disclosure": "coordinated"},
    {"policy": "Cloud Security Alliance labs", "acknowledgement": "5 business days", "assessment": "status updates every 30 days", "disclosure": "remediation or coordinated disclosure within 90 days"},
    {"policy": "CERT/CC CVD guidance (general range)", "acknowledgement": "24-48 hours common", "assessment": "ongoing communication", "disclosure": "45-90 days common, extendable by up to 90 more"},
]

PATCH_SLAS = [
    {"sla_basis": "vendor_policy", "critical": 30, "high": 60, "medium": 90, "low": 180},
    {"sla_basis": "pci_dss", "critical": 30, "high": 30},
    {"sla_basis": "kev", "window": "the catalog row's dueDate"},
]

KEV_VOCABULARY = {
    "knownRansomwareCampaignUse": ["Known", "Unknown"],
    "required_fields": [
        "cveID",
        "vendorProject",
        "product",
        "vulnerabilityName",
        "dateAdded",
        "shortDescription",
        "requiredAction",
        "dueDate",
        "knownRansomwareCampaignUse",
        "notes",
        "cwes",
    ],
}

REFERENCE_DATA = {
    "cvss_severity": CVSS_SEVERITY_BANDS,
    "cwe": CWE_TABLE,
    "cve_states": CVE_STATES,
    "cve_tags": CVE_TAGS,
    "reference_tags": REFERENCE_TAGS,
    "credit_types": CREDIT_TYPES,
    "ecosystems": ECOSYSTEMS,
    "kev_vocabulary": KEV_VOCABULARY,
    "disclosure_policies": DISCLOSURE_POLICIES,
    "patch_slas": PATCH_SLAS,
}
REFERENCE_CATEGORIES = list(REFERENCE_DATA.keys()) + ["all"]

DEFAULT_HOLIDAYS = [
    "2026-01-01", "2026-01-19", "2026-02-16", "2026-05-25", "2026-06-19",
    "2026-07-03", "2026-09-07", "2026-10-12", "2026-11-11", "2026-11-26",
    "2026-12-25",
    "2027-01-01", "2027-01-18", "2027-02-15", "2027-05-31", "2027-06-18",
    "2027-07-05", "2027-09-06", "2027-10-11", "2027-11-11", "2027-11-25",
    "2027-12-24",
]

GHSA_ALPHABET = "23456789abcdefghjkmnpqrstvwxyz"


# --------------------------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------------------------

def _fmt(dt: datetime) -> str:
    """Render a datetime as an ISO-8601 UTC second-precision string."""
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse_ts(value: str) -> datetime:
    """Parse an ISO-8601 timestamp, tolerating a trailing Z and fractional seconds."""
    text = str(value).strip().replace("Z", "")
    if "." in text:
        text = text.split(".", 1)[0]
    for fmt in ("%Y-%m-%dT%H:%M:%S", "%Y-%m-%dT%H:%M", "%Y-%m-%d"):
        try:
            return datetime.strptime(text, fmt)
        except ValueError:
            continue
    raise ValueError("unparseable timestamp: %s" % value)


def _roundup(x: float) -> float:
    """CVSS 3.1 roundup to one decimal."""
    i = int(round(x * 100000))
    if i % 10000 == 0:
        return i / 100000.0
    return (floor(i / 10000) + 1) / 10.0


def _cvss3_score(vector: str) -> Optional[float]:
    """Compute a CVSS v3.0/v3.1 base score from a vector string."""
    if not vector or not vector.startswith("CVSS:3."):
        return None
    metrics = {}
    for part in vector.split("/")[1:]:
        if ":" in part:
            key, value = part.split(":", 1)
            metrics[key] = value
    try:
        av = {"N": 0.85, "A": 0.62, "L": 0.55, "P": 0.2}[metrics["AV"]]
        ac = {"L": 0.77, "H": 0.44}[metrics["AC"]]
        ui = {"N": 0.85, "R": 0.62}[metrics["UI"]]
        scope_changed = metrics["S"] == "C"
        pr_table = {"N": 0.85, "L": 0.68 if scope_changed else 0.62, "H": 0.5 if scope_changed else 0.27}
        pr = pr_table[metrics["PR"]]
        cia_table = {"H": 0.56, "L": 0.22, "N": 0.0}
        conf = cia_table[metrics["C"]]
        integ = cia_table[metrics["I"]]
        avail = cia_table[metrics["A"]]
    except KeyError:
        return None
    iss = 1 - (1 - conf) * (1 - integ) * (1 - avail)
    if scope_changed:
        impact = 7.52 * (iss - 0.029) - 3.25 * (iss - 0.02) ** 15
    else:
        impact = 6.42 * iss
    exploitability = 8.22 * av * ac * pr * ui
    if impact <= 0:
        return 0.0
    if scope_changed:
        raw = min(1.08 * (impact + exploitability), 10.0)
    else:
        raw = min(impact + exploitability, 10.0)
    return _roundup(raw)


def _severity_from_score(score: float) -> str:
    """Map a CVSS base score onto the qualitative severity band."""
    if score >= 9.0:
        return "critical"
    if score >= 7.0:
        return "high"
    if score >= 4.0:
        return "medium"
    if score > 0.0:
        return "low"
    return "none"


def _ver_tuple(value: str) -> tuple:
    """Extract a comparable numeric tuple from a version string."""
    parts = re.findall(r"[0-9]+", value or "")
    if not parts:
        return (0,)
    return tuple(int(p) for p in parts[:5])


def _ghsa_id(number: int) -> str:
    """Derive a deterministic GHSA-shaped identifier from a sequence number."""
    value = number
    chars = []
    for _ in range(12):
        chars.append(GHSA_ALPHABET[value % len(GHSA_ALPHABET)])
        value //= len(GHSA_ALPHABET)
    body = "".join(chars)
    return "GHSA-%s-%s-%s" % (body[0:4], body[4:8], body[8:12])


# --------------------------------------------------------------------------------------
# Nested value models
# --------------------------------------------------------------------------------------

class Product(BaseModel):
    """A product covered by the CNA Scope Definition."""

    product_key: str = Field(..., description="Stable key used by intake, reservation and remediation")
    name: str = Field(default="", description="Human readable product name")
    version_scheme: str = Field(default="semver", description="Versioning scheme, e.g. semver")
    eol: bool = Field(default=False, description="True when the product no longer receives fixes")


class CveIdQuota(BaseModel):
    """Per-year CVE ID quota counters."""

    year: str = Field(default="2026", description="Quota year (four digits)")
    allocated: int = Field(default=120, ge=0, description="CVE IDs allocated for the year")
    reserved: int = Field(default=0, ge=0, description="IDs currently reserved and unpublished")
    published: int = Field(default=0, ge=0, description="IDs published this year")
    available: int = Field(default=120, ge=0, description="IDs still available for reservation")


class PatchSla(BaseModel):
    """Vendor patch windows by severity band, in days."""

    critical: int = Field(default=30, ge=0, description="Days allowed to patch a critical issue")
    high: int = Field(default=60, ge=0, description="Days allowed to patch a high issue")
    medium: int = Field(default=90, ge=0, description="Days allowed to patch a medium issue")
    low: int = Field(default=180, ge=0, description="Days allowed to patch a low issue")


class PsirtProfile(BaseModel):
    """Singleton desk configuration: CNA identity, scope, SLAs and quota."""

    org_id: str = Field(
        default="b3f2c0a4-6d31-4a92-9f18-2f4c9a6b7d10",
        description="CNA organisational UUID v4 (assignerOrgId / providerMetadata.orgId)",
    )
    short_name: str = Field(default="ExampleSoft", description="CNA short name (2-32 characters)")
    cve_scope_definition: str = Field(
        default="ExampleSoft products listed below are in scope for CVE ID assignment (CNA Rules 3.1.1).",
        description="Prose Scope Definition of the products the CNA may assign CVE IDs for",
    )
    products: List[Product] = Field(
        default_factory=lambda: [
            Product(product_key="confighub", name="ConfigHub", version_scheme="semver", eol=False),
            Product(product_key="flowdesk", name="FlowDesk", version_scheme="semver", eol=False),
            Product(product_key="legacyedge", name="LegacyEdge", version_scheme="semver", eol=True),
        ],
        description="Covered products; product_key gates intake, reservation and remediation",
    )
    disclosure_policy_url: str = Field(
        default="https://examplesoft.example/security/policy",
        description="Published CVE-ID-assignment and coordinated-disclosure policy URL",
    )
    distribution_point_url: str = Field(
        default="https://examplesoft.example/security/advisories",
        description="Public, login-free advisory distribution point",
    )
    parent_root: str = Field(default="Root-X", description="Root/TL-Root short name used for escalation")
    acknowledgement_sla_business_days: int = Field(
        default=3, ge=1, le=10, description="Business days allowed to acknowledge an inbound report"
    )
    assessment_sla_business_days: int = Field(
        default=10, ge=3, le=30, description="Business days allowed to triage after acknowledgement"
    )
    disclosure_window_days: int = Field(
        default=90, ge=30, le=180, description="Coordinated embargo length counted from acknowledgement"
    )
    extension_max_days: int = Field(default=90, ge=0, le=90, description="Single permitted embargo extension")
    patch_sla_days: PatchSla = Field(default_factory=PatchSla, description="Vendor patch windows by severity band")
    cve_id_quota: CveIdQuota = Field(default_factory=CveIdQuota, description="Per-year CVE ID quota counters")
    next_serial_floor: int = Field(default=1, ge=1, description="Serial applied to newly published records")


class Reporter(BaseModel):
    """Reporter identity attached to an inbound vulnerability report."""

    name: str = Field(default="", description="Reporter name")
    email: str = Field(default="", description="Reporter email (required for intake)")
    organization: str = Field(default="", description="Reporter organisation")
    credit_preference: str = Field(default="undecided", description="named | anonymous | undecided")


class AffectedVersionStatement(BaseModel):
    """A normalised version statement."""

    version: str = Field(default="", description="Version the statement starts at")
    status: str = Field(default="affected", description="affected | unaffected | unknown")
    less_than: Optional[str] = Field(default=None, description="Upper exclusive bound")
    less_than_or_equal: Optional[str] = Field(default=None, description="Upper inclusive bound")
    version_type: Optional[str] = Field(default="semver", description="Version scheme of the statement")


class RejectReason(BaseModel):
    """A localised rejection reason."""

    lang: str = Field(default="en", description="Language of the reason")
    value: str = Field(default="", description="Human readable reason")


# -- CVE JSON 5.1 record sub-objects ---------------------------------------------------

class SupportingMedia(BaseModel):
    """Supporting media attached to a description."""

    type: str = Field(default="text/markdown", description="Media type")
    base64: bool = Field(default=False, description="True when value is base64 encoded")
    value: str = Field(default="", description="Media content")


class CnaDescription(BaseModel):
    """A localised CVE description."""

    lang: str = Field(default="en", description="Language code, e.g. en")
    value: str = Field(default="", description="Description prose")
    supporting_media: List[SupportingMedia] = Field(default_factory=list, description="Supporting media blocks")


class CveVersionStatement(BaseModel):
    """A version statement inside containers.cna.affected[].versions[]."""

    version: str = Field(default="", description="Version value")
    status: str = Field(default="affected", description="affected | unaffected | unknown")
    less_than: Optional[str] = Field(default=None, description="Upper exclusive bound")
    less_than_or_equal: Optional[str] = Field(default=None, description="Upper inclusive bound")
    version_type: Optional[str] = Field(default=None, description="Version scheme")


class ProgramRoutine(BaseModel):
    """An affected program routine."""

    name: str = Field(default="", description="Routine name")


class AffectedProduct(BaseModel):
    """One entry of containers.cna.affected[]."""

    vendor: str = Field(default="", description="Vendor or organisation")
    product: str = Field(default="", description="Product name")
    collection_url: Optional[str] = Field(default=None, description="Package collection URL")
    package_name: Optional[str] = Field(default=None, description="Package identifier")
    versions: List[CveVersionStatement] = Field(default_factory=list, description="Version statements")
    default_status: Optional[str] = Field(default=None, description="Status for versions not listed")
    modules: List[str] = Field(default_factory=list, description="Affected modules")
    program_files: List[str] = Field(default_factory=list, description="Affected program files")
    program_routines: List[ProgramRoutine] = Field(default_factory=list, description="Affected routines")
    platforms: List[str] = Field(default_factory=list, description="Platform constraints")
    cpes: List[str] = Field(default_factory=list, description="CPE names")
    repo: Optional[str] = Field(default=None, description="Source repository URL")


class ProblemTypeDescription(BaseModel):
    """A CWE description inside containers.cna.problemTypes[]."""

    lang: str = Field(default="en", description="Language of the description")
    description: str = Field(default="", description="Weakness name")
    cwe_id: Optional[str] = Field(default=None, description="CWE identifier")
    type: str = Field(default="CWE", description="Classification system, normally CWE")


class ProblemType(BaseModel):
    """One problemTypes entry."""

    descriptions: List[ProblemTypeDescription] = Field(
        default_factory=list, description="Localised weakness descriptions"
    )


class CveReference(BaseModel):
    """A reference inside containers.cna.references[]."""

    url: str = Field(..., description="Public URL")
    name: Optional[str] = Field(default=None, description="Reference name")
    tags: List[str] = Field(default_factory=list, description="Reference tags")


class CvssMetric(BaseModel):
    """A CVSS metric block."""

    version: str = Field(default="3.1", description="CVSS version")
    vector_string: str = Field(default="", description="CVSS vector string")
    base_score: Optional[float] = Field(default=None, description="Base score")
    base_severity: Optional[str] = Field(default=None, description="Qualitative severity band")


class OtherMetric(BaseModel):
    """A non-CVSS metric block."""

    type: str = Field(default="ssvc", description="Metric type")
    content: str = Field(default="", description="Metric content")


class MetricsEntry(BaseModel):
    """One containers.cna.metrics[] entry."""

    cvss_v3_1: Optional[CvssMetric] = Field(default=None, description="CVSS v3.1 metric")
    cvss_v4_0: Optional[CvssMetric] = Field(default=None, description="CVSS v4.0 metric")
    other: Optional[OtherMetric] = Field(default=None, description="Other metric system")


class TimelineEntry(BaseModel):
    """A dated event in containers.cna.timeline[]."""

    time: str = Field(..., description="Event instant")
    lang: str = Field(default="en", description="Language")
    value: str = Field(default="", description="Event description")


class CveCredit(BaseModel):
    """A credit entry in containers.cna.credits[]."""

    lang: str = Field(default="en", description="Language")
    user: str = Field(..., description="Privacy-preserving user/org UUID")
    type: str = Field(..., description="Credit type")


class LocalizedValue(BaseModel):
    """A localised free-text block (solutions, workarounds, rejection reasons)."""

    lang: str = Field(default="en", description="Language")
    value: str = Field(default="", description="Text value")


class CnaContainer(BaseModel):
    """The containers.cna payload of a CVE JSON 5.1 record."""

    title: Optional[str] = Field(default=None, description="Record headline")
    date_assigned: Optional[str] = Field(default=None, description="ID-assignment instant")
    date_public: Optional[str] = Field(default=None, description="Public disclosure instant")
    descriptions: List[CnaDescription] = Field(default_factory=list, description="Descriptions, at least one English")
    affected: List[AffectedProduct] = Field(default_factory=list, description="Affected products")
    problem_types: List[ProblemType] = Field(default_factory=list, description="Weakness classifications")
    references: List[CveReference] = Field(default_factory=list, description="Public references")
    metrics: List[MetricsEntry] = Field(default_factory=list, description="CVSS metrics")
    timeline: List[TimelineEntry] = Field(default_factory=list, description="Dated events")
    credits: List[CveCredit] = Field(default_factory=list, description="Credit list")
    solutions: List[LocalizedValue] = Field(default_factory=list, description="Fix guidance")
    workarounds: List[LocalizedValue] = Field(default_factory=list, description="Mitigations")
    source_discovery: Optional[str] = Field(default="EXTERNAL", description="Discovery source enum")
    tags: List[str] = Field(default_factory=list, description="Record tags")
    rejected_reasons: List[LocalizedValue] = Field(default_factory=list, description="Rejection reasons")
    replaced_by: List[str] = Field(default_factory=list, description="Superseding CVE IDs")


CNA_KEY_MAP = {
    "dateAssigned": "date_assigned",
    "datePublic": "date_public",
    "problemTypes": "problem_types",
    "rejectedReasons": "rejected_reasons",
    "replacedBy": "replaced_by",
}
CNA_FIELDS = [
    "title",
    "date_assigned",
    "date_public",
    "descriptions",
    "affected",
    "problem_types",
    "references",
    "metrics",
    "timeline",
    "credits",
    "solutions",
    "workarounds",
    "source_discovery",
    "tags",
    "rejected_reasons",
    "replaced_by",
]
DESCRIPTION_KEY_MAP = {"supportingMedia": "supporting_media"}
AFFECTED_KEY_MAP = {
    "collectionURL": "collection_url",
    "packageName": "package_name",
    "defaultStatus": "default_status",
    "programFiles": "program_files",
    "programRoutines": "program_routines",
}
VERSION_KEY_MAP = {
    "lessThan": "less_than",
    "lessThanOrEqual": "less_than_or_equal",
    "versionType": "version_type",
}
PROBLEM_TYPE_KEY_MAP = {"cweId": "cwe_id"}
METRIC_KEY_MAP = {"cvssV3_1": "cvss_v3_1", "cvssV4_0": "cvss_v4_0"}
CVSS_METRIC_KEY_MAP = {"vectorString": "vector_string", "baseScore": "base_score", "baseSeverity": "base_severity"}


class CveRecord(BaseModel):
    """The CVE JSON 5.1 record owned by the desk for one CVE ID."""

    cve_id: str = Field(..., description="CVE identifier the record describes")
    data_type: str = Field(default="CVE_RECORD", description="Always CVE_RECORD")
    data_version: str = Field(default="5.1.0", description="CVE JSON schema version")
    state: str = Field(default="RESERVED", description="RESERVED | PUBLISHED | REJECTED")
    requester_user_id: str = Field(
        default="1f9d5c82-7a44-4e0f-b0cf-77a1c3d9e5aa", description="Reserving user UUID"
    )
    date_reserved: Optional[str] = Field(default=None, description="Reservation instant")
    date_published: Optional[str] = Field(default=None, description="First publication instant")
    date_updated: Optional[str] = Field(default=None, description="Server-set update instant")
    serial: Optional[int] = Field(default=None, ge=1, description="Record revision serial")
    cna_container: CnaContainer = Field(default_factory=CnaContainer, description="containers.cna payload")


class CveIdReservation(BaseModel):
    """An owned CVE identifier and its reservation state."""

    cve_id: str = Field(..., description="Assigned identifier CVE-YYYY-NNNN+")
    cve_year: str = Field(default="2026", description="Four digit year part")
    owning_cna: str = Field(default="ExampleSoft", description="Owning CNA short name")
    state: str = Field(default="RESERVED", description="RESERVED | PUBLISHED | REJECTED")
    batch_type: str = Field(default="sequential", description="sequential | nonsequential")
    reserved_at: str = Field(default="", description="Reservation instant")
    date_assigned: Optional[str] = Field(default=None, description="containers.cna.dateAssigned")
    date_published: Optional[str] = Field(default=None, description="cveMetadata.datePublished")
    serial: Optional[int] = Field(default=None, ge=1, description="Record revision serial once published")
    report_id: Optional[str] = Field(default=None, description="Originating report, a 1:1 link")
    reject_reasons: List[RejectReason] = Field(default_factory=list, description="Rejection reasons")
    replaced_by: List[str] = Field(default_factory=list, description="Superseding CVE IDs")
    public_disclosed_at: Optional[str] = Field(
        default=None, description="Instant the CVE ID became public while the record was still RESERVED"
    )


# -- Advisory --------------------------------------------------------------------------

class AdvisoryPackage(BaseModel):
    """The package affected by an advisory entry."""

    ecosystem: str = Field(default="other", description="GitHub advisory ecosystem enum")
    name: str = Field(default="", description="Package name")


class AdvisoryVulnerability(BaseModel):
    """One affected package entry of an advisory."""

    package: AdvisoryPackage = Field(default_factory=AdvisoryPackage, description="Affected package")
    vulnerable_version_range: str = Field(default="", description="Vulnerable version range")
    patched_versions: Optional[str] = Field(default=None, description="Patched version(s)")
    vulnerable_functions: List[str] = Field(default_factory=list, description="Vulnerable functions")


class AdvisoryCredit(BaseModel):
    """A credit entry of an advisory."""

    user: str = Field(default="", description="Credit login or name")
    type: str = Field(default="reporter", description="Credit type enum")
    state: str = Field(default="pending", description="accepted | declined | pending")


class AdvisoryIdentifier(BaseModel):
    """A cross-registry identifier."""

    type: str = Field(..., description="GHSA | CVE")
    value: str = Field(..., description="Identifier value")


class CvssInfo(BaseModel):
    """A CVSS vector plus score."""

    vector_string: Optional[str] = Field(default=None, description="CVSS vector string")
    score: Optional[float] = Field(default=None, ge=0.0, le=10.0, description="Base score 0.0-10.0")


class CvssSeverities(BaseModel):
    """Per-version CVSS scores."""

    cvss_v3: Optional[CvssInfo] = Field(default=None, description="CVSS v3 vector and score")
    cvss_v4: Optional[CvssInfo] = Field(default=None, description="CVSS v4 vector and score")


class PrivateFork(BaseModel):
    """A temporary private collaboration fork."""

    fork_id: str = Field(..., description="Fork identifier")
    url: str = Field(default="", description="Fork URL")
    created_at: str = Field(default="", description="Fork creation instant")


class Submission(BaseModel):
    """Downstream database acceptance of an advisory."""

    accepted: bool = Field(default=False, description="True once the downstream database accepted the advisory")


class Advisory(BaseModel):
    """A vendor/repository security advisory."""

    advisory_id: str = Field(..., description="GHSA-shaped advisory identifier")
    cve_id: Optional[str] = Field(default=None, description="Linked CVE ID owned by this CNA")
    state: str = Field(default="triage", description="triage | draft | published | closed | withdrawn")
    summary: str = Field(default="", description="Advisory headline")
    description: str = Field(default="", description="Detailed description")
    severity: Optional[str] = Field(default=None, description="critical | high | medium | low")
    cvss: CvssInfo = Field(default_factory=CvssInfo, description="CVSS vector and score")
    cvss_severities: CvssSeverities = Field(default_factory=CvssSeverities, description="Per-version scores")
    cwe_ids: List[str] = Field(default_factory=list, description="CWE identifiers")
    vulnerabilities: List[AdvisoryVulnerability] = Field(default_factory=list, description="Affected package entries")
    credits: List[AdvisoryCredit] = Field(default_factory=list, description="Credit entries")
    identifiers: List[AdvisoryIdentifier] = Field(default_factory=list, description="Cross-registry identifiers")
    created_at: str = Field(default="", description="Creation instant")
    updated_at: Optional[str] = Field(default=None, description="Last edit instant")
    published_at: Optional[str] = Field(default=None, description="Publication instant")
    withdrawn_at: Optional[str] = Field(default=None, description="Withdrawal instant")
    closed_at: Optional[str] = Field(default=None, description="Closure instant")
    private_fork: Optional[PrivateFork] = Field(default=None, description="Temporary private fork, if any")
    submission: Optional[Submission] = Field(default=None, description="Downstream acceptance, set at publication")


# -- Remediation / KEV / coordination --------------------------------------------------

class RemediationTask(BaseModel):
    """A fix obligation for a product/CVE pair."""

    task_id: str = Field(..., description="Desk identifier FD-YYYY-NNNN")
    cve_id: Optional[str] = Field(default=None, description="Obligation subject CVE ID")
    advisory_id: Optional[str] = Field(default=None, description="Obligation subject advisory")
    product_key: str = Field(default="", description="Affected product key")
    owning_team: str = Field(default="", description="Team accountable for the fix")
    severity: str = Field(default="medium", description="critical | high | medium | low")
    sla_basis: str = Field(default="vendor_policy", description="vendor_policy | kev | pci_dss")
    due_date: Optional[str] = Field(default=None, description="Remediation deadline (YYYY-MM-DD)")
    status: str = Field(default="open", description="open | fix_in_progress | fix_released | verified | exception")
    patched_version: Optional[str] = Field(default=None, description="Fix version once released")
    exception_reason: Optional[str] = Field(default=None, description="Required for an exception")
    notes: Optional[str] = Field(default=None, description="Latest free-text progress note")
    verified_at: Optional[str] = Field(default=None, description="Independent verification instant")
    verification_method: Optional[str] = Field(default=None, description="Verification method used")
    evidence_url: Optional[str] = Field(default=None, description="Verification evidence URL")


class KevListing(BaseModel):
    """An observed CISA KEV catalog row, stored verbatim."""

    cve_id: str = Field(..., description="Feed cveID")
    vendor_project: str = Field(default="", description="Feed vendorProject")
    product: str = Field(default="", description="Feed product")
    vulnerability_name: str = Field(default="", description="Feed vulnerabilityName")
    date_added: str = Field(default="", description="Feed dateAdded")
    short_description: str = Field(default="", description="Feed shortDescription")
    required_action: str = Field(default="", description="Feed requiredAction")
    due_date: str = Field(default="", description="Feed dueDate")
    known_ransomware_campaign_use: str = Field(default="Unknown", description="Known | Unknown")
    notes: str = Field(default="", description="Feed notes")
    cwes: List[str] = Field(default_factory=list, description="Feed cwes array")
    forensic_triage_required: bool = Field(default=False, description="BOD 26-04 forensic triage flag")
    observed_at: str = Field(default="", description="Instant the catalog row was observed")
    cve_owned_by_desk: bool = Field(default=False, description="True when this CNA owns the CVE ID")
    upstream_coordination_required: bool = Field(
        default=False, description="True when an upstream supplier must be notified"
    )


class Counterparty(BaseModel):
    """The counterparty of a coordination message."""

    name: str = Field(default="", description="Counterparty name")
    email: str = Field(default="", description="Counterparty email")
    organization: str = Field(default="", description="Counterparty organisation")
    role: str = Field(default="reporter", description="Counterparty role enum")


class CoordinationMessage(BaseModel):
    """An inbound or outbound coordination message."""

    message_id: str = Field(..., description="Desk identifier MSG-YYYY-NNNN")
    report_id: Optional[str] = Field(default=None, description="Linked report")
    cve_id: Optional[str] = Field(default=None, description="Linked CVE ID")
    direction: str = Field(default="outbound", description="inbound | outbound")
    counterparty: Counterparty = Field(default_factory=Counterparty, description="Counterparty details")
    subject: str = Field(default="", description="Message subject")
    body: str = Field(default="", description="Message body")
    sent_at: Optional[str] = Field(default=None, description="Send instant for outbound messages")
    received_at: Optional[str] = Field(default=None, description="Receipt instant for inbound messages")
    read_at: Optional[str] = Field(default=None, description="Read instant")
    status: str = Field(default="sent", description="draft | sent | received | read")
    embargo_safe: bool = Field(default=True, description="True when the body is safe for the recipient")


class VulnerabilityReport(BaseModel):
    """An inbound vulnerability report and its disclosure clocks."""

    report_id: str = Field(..., description="Desk identifier VR-YYYY-NNNN")
    channel: str = Field(default="web_form", description="Intake channel enum")
    reporter: Reporter = Field(default_factory=Reporter, description="Reporter identity")
    product_key: str = Field(default="", description="Affected product key")
    affected_version: str = Field(default="", description="Reporter supplied version")
    summary: str = Field(default="", description="One-line issue summary")
    description: str = Field(default="", description="Details and impact narrative")
    reproduction_steps: Optional[str] = Field(default=None, description="Steps to reproduce")
    proof_of_concept_url: Optional[str] = Field(default=None, description="Embargo-controlled PoC location")
    suggested_cvss_vector: Optional[str] = Field(default=None, description="Reporter proposed CVSS vector")
    exploitation_status: str = Field(default="unknown", description="Exploitation status enum")
    received_at: str = Field(default="", description="Intake instant; starts all clocks")
    acknowledged_at: Optional[str] = Field(default=None, description="Acknowledgement instant")
    triaged_at: Optional[str] = Field(default=None, description="Triage instant")
    state: str = Field(default="received", description="Report state machine value")
    severity: Optional[str] = Field(default=None, description="CNA determined severity band")
    cwe_ids: List[str] = Field(default_factory=list, description="Problem type identifiers")
    affected_versions: List[AffectedVersionStatement] = Field(
        default_factory=list, description="Normalised version statements"
    )
    cve_needed: bool = Field(default=False, description="Whether a CVE ID must be assigned")
    duplicate_of_report_id: Optional[str] = Field(default=None, description="Duplicate linkage")
    referral_short_name: Optional[str] = Field(default=None, description="CNA the report was referred to")
    cve_id: Optional[str] = Field(default=None, description="Linked CVE ID (at most one)")
    advisory_id: Optional[str] = Field(default=None, description="Linked advisory identifier")
    triage_rationale: Optional[str] = Field(default=None, description="Recorded triage reasoning")
    acknowledge_due_at: Optional[str] = Field(default=None, description="Derived acknowledgement deadline")
    assessment_due_at: Optional[str] = Field(default=None, description="Derived assessment deadline")
    disclosure_deadline: Optional[str] = Field(default=None, description="Derived coordinated disclosure target")
    public_disclosed_at: Optional[str] = Field(default=None, description="Instant the vulnerability became public")


# --------------------------------------------------------------------------------------
# Main state model
# --------------------------------------------------------------------------------------

class PsirtDeskState(BaseModel):
    """Complete state of the ProductSecurityCnaDesk environment."""

    current_time: str = Field(default="2026-03-05T12:00:00Z", description="Desk simulated now, ISO-8601 UTC")
    psirt_profile: PsirtProfile = Field(default_factory=PsirtProfile, description="Singleton desk configuration")
    holidays: List[str] = Field(
        default_factory=lambda: list(DEFAULT_HOLIDAYS), description="Non-working ISO dates used by business-day arithmetic"
    )
    reports: Dict[str, VulnerabilityReport] = Field(
        default_factory=dict, description="Inbound vulnerability reports keyed by report_id"
    )
    cve_reservations: Dict[str, CveIdReservation] = Field(
        default_factory=dict, description="Owned CVE IDs keyed by cve_id"
    )
    cve_records: Dict[str, CveRecord] = Field(
        default_factory=dict, description="CVE JSON 5.1 records keyed by cve_id"
    )
    advisories: Dict[str, Advisory] = Field(
        default_factory=dict, description="Vendor advisories keyed by advisory_id"
    )
    remediation_tasks: Dict[str, RemediationTask] = Field(
        default_factory=dict, description="Remediation obligations keyed by task_id"
    )
    kev_listings: Dict[str, KevListing] = Field(
        default_factory=dict, description="Observed CISA KEV catalog rows keyed by cve_id"
    )
    coordination_messages: Dict[str, CoordinationMessage] = Field(
        default_factory=dict, description="Counterparty ledger keyed by message_id"
    )
    report_counter: int = Field(default=0, ge=0, description="Last issued report sequence number")
    task_counter: int = Field(default=0, ge=0, description="Last issued remediation task sequence number")
    message_counter: int = Field(default=0, ge=0, description="Last issued coordination message sequence number")
    advisory_counter: int = Field(default=0, ge=0, description="Last issued advisory sequence number")
    cve_id_counter: int = Field(default=48216, ge=0, description="Last issued CVE ID number part")


# --------------------------------------------------------------------------------------
# Authoring policy
# --------------------------------------------------------------------------------------

AUTHORING_POLICY = {
    "seed": [
        "/current_time",
        "/holidays",
        "/psirt_profile/products",
        "/psirt_profile/cve_scope_definition",
        "/psirt_profile/patch_sla_days",
        "/psirt_profile/cve_id_quota",
        "/reports",
        "/cve_reservations",
        "/cve_records",
        "/advisories",
        "/remediation_tasks",
        "/kev_listings",
        "/coordination_messages",
        "/report_counter",
        "/task_counter",
        "/message_counter",
        "/advisory_counter",
        "/cve_id_counter",
    ],
    "advance": [
        "/reports",
        "/cve_reservations",
        "/cve_records",
        "/advisories",
        "/remediation_tasks",
        "/kev_listings",
        "/coordination_messages",
        "/report_counter",
        "/task_counter",
        "/message_counter",
        "/advisory_counter",
        "/cve_id_counter",
    ],
    "protected": [
        "/psirt_profile/org_id",
        "/psirt_profile/short_name",
        "/psirt_profile/acknowledgement_sla_business_days",
        "/psirt_profile/assessment_sla_business_days",
        "/psirt_profile/disclosure_window_days",
    ],
    "collections": {
        "/reports": {"key": "report_id"},
        "/cve_reservations": {"key": "cve_id"},
        "/cve_records": {"key": "cve_id"},
        "/advisories": {"key": "advisory_id"},
        "/remediation_tasks": {"key": "task_id"},
        "/kev_listings": {"key": "cve_id"},
        "/coordination_messages": {"key": "message_id"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Validate a seed/advance authoring edit against the desk's domain invariants.

    Args:
        before: State snapshot before the edit.
        after: State snapshot after the edit.
        mode: Either ``seed`` or ``advance``.

    Returns:
        None. Raises ValueError when an invariant is violated.
    """
    if mode not in ("seed", "advance"):
        raise ValueError("unknown authoring mode: %s" % mode)
    if not isinstance(after, dict):
        raise ValueError("authored state must be a mapping")

    reports = after.get("reports") or {}
    reservations = after.get("cve_reservations") or {}
    records = after.get("cve_records") or {}
    advisories = after.get("advisories") or {}
    tasks = after.get("remediation_tasks") or {}
    kev_rows = after.get("kev_listings") or {}
    messages = after.get("coordination_messages") or {}

    for report_id, report in reports.items():
        if report.get("report_id") != report_id:
            raise ValueError("report key %s does not match report_id" % report_id)
        cve_id = report.get("cve_id")
        if cve_id and cve_id not in reservations:
            raise ValueError("report %s links unknown CVE %s" % (report_id, cve_id))
        advisory_id = report.get("advisory_id")
        if advisory_id and advisory_id not in advisories:
            raise ValueError("report %s links unknown advisory %s" % (report_id, advisory_id))
        if report.get("state") == "triaged_duplicate" and not report.get("duplicate_of_report_id"):
            raise ValueError("duplicate report %s needs duplicate_of_report_id" % report_id)
        if report.get("state") == "triaged_out_of_scope" and not report.get("referral_short_name"):
            raise ValueError("out-of-scope report %s needs referral_short_name" % report_id)
        if report.get("state") == "triaged_valid" and not report.get("severity"):
            raise ValueError("valid report %s needs a severity" % report_id)

    for cve_id, reservation in reservations.items():
        if reservation.get("cve_id") != cve_id:
            raise ValueError("reservation key %s does not match cve_id" % cve_id)
        report_id = reservation.get("report_id")
        if report_id and report_id not in reports:
            raise ValueError("reservation %s links unknown report %s" % (cve_id, report_id))
        if reservation.get("state") == "REJECTED" and not reservation.get("reject_reasons"):
            raise ValueError("rejected reservation %s needs reject_reasons" % cve_id)
        if reservation.get("state") == "PUBLISHED" and cve_id not in records:
            raise ValueError("published CVE %s needs a record" % cve_id)

    for cve_id, record in records.items():
        if cve_id not in reservations:
            raise ValueError("record %s has no reservation owned by this CNA" % cve_id)
        cna = record.get("cna_container") or {}
        if record.get("state") == "REJECTED" and not cna.get("rejected_reasons"):
            raise ValueError("rejected record %s needs rejected_reasons" % cve_id)
        if record.get("state") == "PUBLISHED":
            if not cna.get("affected"):
                raise ValueError("published record %s needs affected entries" % cve_id)
            if not any((d.get("lang") or "").startswith("en") for d in cna.get("descriptions") or []):
                raise ValueError("published record %s needs an English description" % cve_id)
            if not cna.get("problem_types"):
                raise ValueError("published record %s needs problemTypes" % cve_id)
            if not cna.get("references"):
                raise ValueError("published record %s needs at least one reference" % cve_id)

    for task_id, task in tasks.items():
        if task.get("task_id") != task_id:
            raise ValueError("task key %s does not match task_id" % task_id)
        if task.get("status") in ("fix_released", "verified") and not task.get("patched_version"):
            raise ValueError("task %s needs a patched_version" % task_id)
        if task.get("status") == "verified" and not task.get("verified_at"):
            raise ValueError("verified task %s needs verified_at" % task_id)
        if task.get("status") == "exception" and not task.get("exception_reason"):
            raise ValueError("exception task %s needs exception_reason" % task_id)
        cve_id = task.get("cve_id")
        if cve_id and cve_id not in reservations and cve_id not in kev_rows:
            raise ValueError("task %s references unknown CVE %s" % (task_id, cve_id))

    for cve_id, row in kev_rows.items():
        if row.get("cve_id") != cve_id:
            raise ValueError("KEV key %s does not match cve_id" % cve_id)
        added = row.get("date_added")
        due = row.get("due_date")
        if added and due and due < added:
            raise ValueError("KEV row %s has dueDate before dateAdded" % cve_id)
        if row.get("cve_owned_by_desk") is False and not any(
            (m.get("cve_id") == cve_id and (m.get("counterparty") or {}).get("role") == "upstream_supplier")
            for m in messages.values()
        ):
            raise ValueError("KEV row %s for a foreign CVE needs an upstream supplier message" % cve_id)

    for message_id, message in messages.items():
        if message.get("message_id") != message_id:
            raise ValueError("message key %s does not match message_id" % message_id)
        report_id = message.get("report_id")
        if report_id and report_id not in reports:
            raise ValueError("message %s links unknown report %s" % (message_id, report_id))

    if mode == "advance":
        before_reports = before.get("reports") or {}
        for report_id, report in before_reports.items():
            current = reports.get(report_id)
            if current is None:
                raise ValueError("advance may not delete committed report %s" % report_id)
            if (report.get("state") or "").startswith("triaged") and current.get("state") != report.get("state"):
                raise ValueError("advance may not change committed triage state of %s" % report_id)
            if report.get("cve_id") and current.get("cve_id") != report.get("cve_id"):
                raise ValueError("advance may not change the CVE link of %s" % report_id)
        before_records = before.get("cve_records") or {}
        for cve_id, record in before_records.items():
            current = records.get(cve_id)
            if current is None:
                raise ValueError("advance may not delete committed record %s" % cve_id)
            if record.get("state") == "PUBLISHED" and current.get("state") != "PUBLISHED":
                raise ValueError("advance may not unpublish record %s" % cve_id)
            if record.get("date_published") and current.get("date_published") != record.get("date_published"):
                raise ValueError("advance may not change datePublished of %s" % cve_id)
            if (record.get("serial") or 0) > (current.get("serial") or 0):
                raise ValueError("advance may not regress the serial of %s" % cve_id)
        before_tasks = before.get("remediation_tasks") or {}
        for task_id, task in before_tasks.items():
            current = tasks.get(task_id)
            if current is None:
                raise ValueError("advance may not delete committed task %s" % task_id)
            if task.get("status") == "verified" and current.get("status") != "verified":
                raise ValueError("advance may not un-verify task %s" % task_id)


DATABASE_SCHEMA = [
    Product,
    CveIdQuota,
    PatchSla,
    PsirtProfile,
    Reporter,
    AffectedVersionStatement,
    RejectReason,
    SupportingMedia,
    CnaDescription,
    CveVersionStatement,
    ProgramRoutine,
    AffectedProduct,
    ProblemTypeDescription,
    ProblemType,
    CveReference,
    CvssMetric,
    OtherMetric,
    MetricsEntry,
    TimelineEntry,
    CveCredit,
    LocalizedValue,
    CnaContainer,
    CveRecord,
    CveIdReservation,
    AdvisoryPackage,
    AdvisoryVulnerability,
    AdvisoryCredit,
    AdvisoryIdentifier,
    CvssInfo,
    CvssSeverities,
    PrivateFork,
    Submission,
    Advisory,
    RemediationTask,
    KevListing,
    Counterparty,
    CoordinationMessage,
    VulnerabilityReport,
    PsirtDeskState,
]


# --------------------------------------------------------------------------------------
# Environment
# --------------------------------------------------------------------------------------

class ProductSecurityCnaDesk:
    """Vendor PSIRT desk that is also a CVE Numbering Authority."""

    def __init__(self, config: dict):
        """Initialise the environment; all state lives in ``self.config``.

        Args:
            config: Partial or complete state mapping.

        Returns:
            None.
        """
        self.config = PsirtDeskState(**config)

    # ------------------------------------------------------------------ internals

    def _now(self) -> str:
        return self.config.current_time

    def _now_dt(self) -> datetime:
        return _parse_ts(self.config.current_time)

    def _today(self) -> date:
        return self._now_dt().date()

    def _year(self) -> str:
        return self._now_dt().strftime("%Y")

    def _err(self, code: str, message: str, status: int = 422, rule: Optional[str] = None,
             pointer: Optional[str] = None, remedy: Optional[str] = None, **extra) -> dict:
        payload = {
            "error": code,
            "message": message,
            "schema_pointer": pointer,
            "rule": rule,
            "http_status": status,
            "remedy": remedy,
        }
        payload.update(extra)
        return payload

    def _product(self, product_key: str) -> Optional[Product]:
        for product in self.config.psirt_profile.products:
            if product.product_key == product_key:
                return product
        return None

    def _is_business_day(self, day: date) -> bool:
        return day.weekday() < 5 and day.isoformat() not in self.config.holidays

    def _due_business(self, start: date, days: int) -> str:
        current = start
        added = 0
        while added < days:
            current = current + timedelta(days=1)
            if self._is_business_day(current):
                added += 1
        return "%sT23:59:59Z" % current.isoformat()

    def _due_calendar(self, start: date, days: int) -> str:
        return "%sT23:59:59Z" % (start + timedelta(days=days)).isoformat()

    def _days_from_now(self, when: str) -> int:
        delta = _parse_ts(when) - self._now_dt()
        return int(delta.total_seconds() // 86400)

    def _next_report_id(self) -> str:
        self.config.report_counter += 1
        return "VR-%s-%04d" % (self._year(), self.config.report_counter)

    def _next_task_id(self) -> str:
        self.config.task_counter += 1
        return "FD-%s-%04d" % (self._year(), self.config.task_counter)

    def _next_message_id(self) -> str:
        self.config.message_counter += 1
        return "MSG-%s-%04d" % (self._year(), self.config.message_counter)

    def _next_advisory_id(self) -> str:
        self.config.advisory_counter += 1
        return _ghsa_id(self.config.advisory_counter)

    def _timestamp(self, value) -> Optional[str]:
        if value is None:
            return None
        if isinstance(value, str):
            _parse_ts(value)
            return value
        raise ValueError("bad timestamp")

    def _prepare_cna_patch(self, patch: dict) -> dict:
        """Translate a CVE JSON (camelCase) or snake_case cna patch into model kwargs."""
        if not isinstance(patch, dict):
            raise ValueError("cna_container must be an object")
        out = {}
        for key, value in patch.items():
            field = CNA_KEY_MAP.get(key, key)
            if field == "providerMetadata" or field == "provider_metadata":
                continue
            if field not in CNA_FIELDS:
                raise ValueError("unknown containers.cna field: %s" % key)
            out[field] = self._prepare_cna_field(field, value)
        return out

    def _prepare_cna_field(self, field: str, value):
        if field == "descriptions":
            return [self._relabel(item, DESCRIPTION_KEY_MAP) for item in value]
        if field == "affected":
            prepared = []
            for item in value:
                item = self._relabel(item, AFFECTED_KEY_MAP)
                if isinstance(item, dict) and isinstance(item.get("versions"), list):
                    item["versions"] = [self._relabel(v, VERSION_KEY_MAP) for v in item["versions"]]
                prepared.append(item)
            return prepared
        if field == "problem_types":
            prepared = []
            for item in value:
                item = self._relabel(item, {})
                if isinstance(item, dict) and isinstance(item.get("descriptions"), list):
                    item["descriptions"] = [self._relabel(d, PROBLEM_TYPE_KEY_MAP) for d in item["descriptions"]]
                prepared.append(item)
            return prepared
        if field == "metrics":
            prepared = []
            for item in value:
                item = self._relabel(item, METRIC_KEY_MAP)
                if isinstance(item, dict):
                    for key in ("cvss_v3_1", "cvss_v4_0"):
                        if isinstance(item.get(key), dict):
                            item[key] = self._relabel(item[key], CVSS_METRIC_KEY_MAP)
                prepared.append(item)
            return prepared
        if field == "source_discovery":
            if isinstance(value, dict):
                return value.get("discovery")
            return value
        if field == "replaced_by":
            return list(value) if isinstance(value, list) else value
        return value

    @staticmethod
    def _relabel(value, mapping):
        if not isinstance(value, dict):
            return value
        return {mapping.get(key, key): item for key, item in value.items()}

    def _merge_cna(self, container: CnaContainer, patch: Optional[dict]):
        """Merge a partial cna patch into a container; returns (container, error_dict)."""
        if patch is None:
            return container, None
        try:
            prepared = self._prepare_cna_patch(patch)
        except ValueError as exc:
            return None, self._err(
                "SCHEMA_VALIDATION_FAILED",
                str(exc),
                status=422,
                rule="CVE JSON 5.1 schema",
                remedy="update_cve_record",
            )
        merged = container.model_dump()
        merged.update(prepared)
        try:
            return CnaContainer(**merged), None
        except Exception as exc:  # pydantic ValidationError
            pointer = None
            errors = getattr(exc, "errors", None)
            if callable(errors):
                try:
                    first = errors()[0]
                    pointer = "/containers/cna/" + "/".join(str(p) for p in first.get("loc", ()))
                except Exception:
                    pointer = None
            return None, self._err(
                "SCHEMA_VALIDATION_FAILED",
                str(exc),
                status=422,
                rule="CVE JSON 5.1 schema",
                pointer=pointer,
                remedy="update_cve_record",
            )

    def _record_output(self, cve_id: str, force_full: bool = False) -> dict:
        reservation = self.config.cve_reservations[cve_id]
        record = self.config.cve_records.get(cve_id)
        profile = self.config.psirt_profile
        requester = record.requester_user_id if record else "1f9d5c82-7a44-4e0f-b0cf-77a1c3d9e5aa"
        if reservation.state == "RESERVED" and not force_full:
            return {
                "dataType": "CVE_RECORD",
                "dataVersion": record.data_version if record else "5.1.0",
                "cveMetadata": {
                    "cveId": cve_id,
                    "assignerOrgId": profile.org_id,
                    "assignerShortName": profile.short_name,
                    "requesterUserId": requester,
                    "dateReserved": reservation.reserved_at,
                    "dateUpdated": (record.date_updated if record and record.date_updated else reservation.reserved_at),
                    "state": "RESERVED",
                },
                "containers": {},
            }
        record = self.config.cve_records[cve_id]
        container = record.cna_container
        metadata = {
            "cveId": cve_id,
            "assignerOrgId": profile.org_id,
            "assignerShortName": profile.short_name,
            "requesterUserId": record.requester_user_id,
            "dateReserved": record.date_reserved or reservation.reserved_at,
            "dateUpdated": record.date_updated,
            "state": record.state,
            "serial": record.serial,
        }
        if record.state == "PUBLISHED":
            metadata["datePublished"] = record.date_published
        cna = {
            "providerMetadata": {
                "orgId": profile.org_id,
                "shortName": profile.short_name,
                "dateUpdated": record.date_updated,
            },
            "dateAssigned": container.date_assigned,
            "datePublic": container.date_public,
            "title": container.title,
            "descriptions": [
                {
                    "lang": item.lang,
                    "value": item.value,
                    "supportingMedia": [
                        {"type": media.type, "base64": media.base64, "value": media.value}
                        for media in item.supporting_media
                    ],
                }
                for item in container.descriptions
            ],
            "affected": [
                {
                    "vendor": item.vendor,
                    "product": item.product,
                    "collectionURL": item.collection_url,
                    "packageName": item.package_name,
                    "versions": [
                        {
                            "version": version.version,
                            "status": version.status,
                            "lessThan": version.less_than,
                            "lessThanOrEqual": version.less_than_or_equal,
                            "versionType": version.version_type,
                        }
                        for version in item.versions
                    ],
                    "defaultStatus": item.default_status,
                    "modules": list(item.modules),
                    "programFiles": list(item.program_files),
                    "programRoutines": [{"name": routine.name} for routine in item.program_routines],
                    "platforms": list(item.platforms),
                    "cpes": list(item.cpes),
                    "repo": item.repo,
                }
                for item in container.affected
            ],
            "problemTypes": [
                {
                    "descriptions": [
                        {
                            "lang": desc.lang,
                            "description": desc.description,
                            "cweId": desc.cwe_id,
                            "type": desc.type,
                        }
                        for desc in entry.descriptions
                    ]
                }
                for entry in container.problem_types
            ],
            "references": [
                {"url": ref.url, "name": ref.name, "tags": list(ref.tags)} for ref in container.references
            ],
            "metrics": [entry.model_dump() for entry in container.metrics],
            "timeline": [
                {"time": item.time, "lang": item.lang, "value": item.value} for item in container.timeline
            ],
            "credits": [
                {"lang": item.lang, "user": item.user, "type": item.type} for item in container.credits
            ],
            "solutions": [{"lang": item.lang, "value": item.value} for item in container.solutions],
            "workarounds": [{"lang": item.lang, "value": item.value} for item in container.workarounds],
            "source": {"discovery": container.source_discovery},
            "tags": list(container.tags),
            "rejectedReasons": [
                {"lang": item.lang, "value": item.value} for item in container.rejected_reasons
            ],
            "replacedBy": list(container.replaced_by),
        }
        cna = {key: value for key, value in cna.items() if value not in (None, [], {})}
        cna.setdefault("tags", [])
        cna.setdefault("source", {"discovery": "EXTERNAL"})
        return {
            "dataType": record.data_type,
            "dataVersion": record.data_version,
            "cveMetadata": metadata,
            "containers": {"cna": cna},
        }

    def _validate_publishable(self, cve_id: str, container: CnaContainer) -> Optional[dict]:
        """Validate the mandatory CNA content required before publication."""
        if not container.affected:
            return self._err(
                "MISSING_REQUIRED_CNA_FIELD",
                "containers.cna.affected requires at least one entry",
                rule="CNA Rules 5.1",
                pointer="/oneOf/0/containers/cna/required",
                remedy="update_cve_record",
            )
        for index, item in enumerate(container.affected):
            has_names = bool(item.vendor) and bool(item.product)
            has_package = bool(item.package_name) and bool(item.collection_url)
            if not (has_names or has_package):
                return self._err(
                    "MISSING_REQUIRED_CNA_FIELD",
                    "containers.cna.affected[%d] requires vendor+product or packageName+collectionURL" % index,
                    rule="CNA Rules 5.1",
                    pointer="/oneOf/0/containers/cna/affected/items/anyOf",
                    remedy="update_cve_record",
                )
            if item.versions and not item.default_status:
                return self._err(
                    "MISSING_REQUIRED_CNA_FIELD",
                    "containers.cna.affected[%d].defaultStatus is required when versions is present" % index,
                    rule="CVE JSON 5.1 schema; CNA Rules 5.1",
                    pointer="/oneOf/0/containers/cna/affected/items/allOf/1/anyOf/1/required",
                    remedy="update_cve_record",
                )
        if not any((item.lang or "").startswith("en") and item.value for item in container.descriptions):
            return self._err(
                "MISSING_REQUIRED_CNA_FIELD",
                "containers.cna.descriptions requires at least one English entry",
                rule="CNA Rules 5.1",
                pointer="/oneOf/0/containers/cna/required",
                remedy="update_cve_record",
            )
        has_cwe = False
        for entry in container.problem_types:
            for desc in entry.descriptions:
                if desc.cwe_id:
                    has_cwe = True
        if not has_cwe:
            return self._err(
                "MISSING_REQUIRED_CNA_FIELD",
                "containers.cna.problemTypes requires a CWE description",
                rule="CNA Rules 5.1",
                pointer="/oneOf/0/containers/cna/required",
                remedy="update_cve_record",
            )
        if not any(ref.url for ref in container.references):
            return self._err(
                "MISSING_REQUIRED_CNA_FIELD",
                "containers.cna.references requires at least one public URL",
                rule="CNA Rules 5.3",
                pointer="/oneOf/0/containers/cna/required",
                remedy="update_cve_record",
            )
        return None

    def _report_summary(self, report: VulnerabilityReport) -> dict:
        return {
            "report_id": report.report_id,
            "state": report.state,
            "product_key": report.product_key,
            "severity": report.severity,
            "cve_id": report.cve_id,
            "received_at": report.received_at,
            "acknowledge_due_at": report.acknowledge_due_at,
            "assessment_due_at": report.assessment_due_at,
            "disclosure_deadline": report.disclosure_deadline,
        }

    def _deadline_status(self, due_at: str, met: bool = False) -> dict:
        if met:
            return {"status": "met", "days_remaining": None}
        remaining = self._days_from_now(due_at)
        if remaining < 0:
            return {"status": "overdue", "days_remaining": remaining}
        if remaining <= 3:
            return {"status": "due_soon", "days_remaining": remaining}
        return {"status": "upcoming", "days_remaining": remaining}

    def _build_deadlines(self) -> List[dict]:
        rows: List[dict] = []
        profile = self.config.psirt_profile

        for report_id in sorted(self.config.reports):
            report = self.config.reports[report_id]
            if report.state == "received" and report.acknowledge_due_at:
                rows.append({
                    "kind": "acknowledge",
                    "subject_ref": report_id,
                    "due_at": report.acknowledge_due_at,
                    "basis": "CNA Rules 3.2.4.3 + desk policy (%d business days)"
                             % profile.acknowledgement_sla_business_days,
                })
            if report.state == "acknowledged" and report.assessment_due_at:
                rows.append({
                    "kind": "assess",
                    "subject_ref": report_id,
                    "due_at": report.assessment_due_at,
                    "basis": "CNA Rules 3.2.4.3 + desk policy (%d business days)"
                             % profile.assessment_sla_business_days,
                })
            if report.disclosure_deadline and report.public_disclosed_at is None and report.state != "withdrawn":
                rows.append({
                    "kind": "disclosure_window",
                    "subject_ref": report_id,
                    "due_at": report.disclosure_deadline,
                    "basis": "desk coordinated disclosure window (%d days from acknowledgement)"
                             % profile.disclosure_window_days,
                })

        for cve_id in sorted(self.config.cve_reservations):
            reservation = self.config.cve_reservations[cve_id]
            if reservation.state != "RESERVED":
                continue
            if reservation.public_disclosed_at:
                disclosed = _parse_ts(reservation.public_disclosed_at)
                rows.append({
                    "kind": "publish_within_24h",
                    "subject_ref": cve_id,
                    "due_at": _fmt(disclosed + timedelta(hours=24)),
                    "basis": "CNA Rules 4.5.1.3 (SHOULD publish within 24 hours of public disclosure)",
                })
                rows.append({
                    "kind": "publish_within_72h",
                    "subject_ref": cve_id,
                    "due_at": _fmt(disclosed + timedelta(hours=72)),
                    "basis": "CNA Rules 4.5.1.4 (MUST publish within 72 hours of public disclosure)",
                })
            if reservation.reserved_at:
                reject_due = _parse_ts(reservation.reserved_at) + timedelta(days=90)
                report = self.config.reports.get(reservation.report_id) if reservation.report_id else None
                if not (report and report.state == "triaged_valid"):
                    rows.append({
                        "kind": "reject_unused_id",
                        "subject_ref": cve_id,
                        "due_at": _fmt(reject_due),
                        "basis": "CNA Rules 4.5.3.5 (MUST reject unused CVE IDs) + desk 90-day rule",
                    })

        for task_id in sorted(self.config.remediation_tasks):
            task = self.config.remediation_tasks[task_id]
            if not task.due_date:
                continue
            due_at = "%sT23:59:59Z" % task.due_date
            if task.status == "verified":
                rows.append({
                    "kind": "patch_sla",
                    "subject_ref": task_id,
                    "due_at": due_at,
                    "basis": "%s %s (PCI DSS 4.0 req 6.3.3 alignment)" % (task.sla_basis, task.severity),
                    "met": True,
                })
                continue
            if task.sla_basis == "kev":
                rows.append({
                    "kind": "kev_remediate",
                    "subject_ref": task_id,
                    "due_at": due_at,
                    "basis": "CISA KEV dueDate + BOD 26-04",
                })
            else:
                rows.append({
                    "kind": "patch_sla",
                    "subject_ref": task_id,
                    "due_at": due_at,
                    "basis": "%s %s = %d days" % (
                        task.sla_basis, task.severity,
                        self._sla_days(task.sla_basis, task.severity) or 0,
                    ),
                })

        reset = date(int(self._year()) + 1, 1, 1)
        rows.append({
            "kind": "quota_year_end",
            "subject_ref": "CVE-%s" % self._year(),
            "due_at": "%sT00:00:00Z" % reset.isoformat(),
            "basis": "CNA Rules 4.2.19 (CVE ID quota resets each 1 January)",
        })

        for index, row in enumerate(rows, start=1):
            row["deadline_id"] = "DL-%06d" % index
            row.update(self._deadline_status(row["due_at"], met=row.pop("met", False)))
        rows.sort(key=lambda item: (item["due_at"], item["kind"], item["subject_ref"]))
        for index, row in enumerate(rows, start=1):
            row["deadline_id"] = "DL-%06d" % index
        return rows

    def _sla_days(self, sla_basis: str, severity: str) -> Optional[int]:
        if sla_basis == "pci_dss":
            if severity in ("critical", "high"):
                return 30
            return getattr(self.config.psirt_profile.patch_sla_days, severity, None)
        return getattr(self.config.psirt_profile.patch_sla_days, severity, None)

    def _sla_status(self, task: RemediationTask) -> dict:
        if task.status == "verified":
            return {"sla_status": "met", "days_remaining": None}
        if not task.due_date:
            return {"sla_status": "on_track", "days_remaining": None}
        remaining = (date.fromisoformat(task.due_date) - self._today()).days
        if remaining < 0:
            status = "overdue"
        elif remaining <= 3:
            status = "due_soon"
        else:
            status = "on_track"
        return {"sla_status": status, "days_remaining": remaining}

    def _task_output(self, task: RemediationTask) -> dict:
        payload = task.model_dump()
        payload.update(self._sla_status(task))
        payload["kev_listed"] = task.cve_id in self.config.kev_listings if task.cve_id else False
        return payload

    def _advisory_output(self, advisory: Advisory, include_osv: bool = False) -> dict:
        cwes = []
        for cwe_id in advisory.cwe_ids:
            name = next((row["name"] for row in CWE_TABLE if row["cwe_id"] == cwe_id), "")
            cwes.append({"cwe_id": cwe_id, "name": name})
        payload = {
            "advisory_id": advisory.advisory_id,
            "ghsa_id": advisory.advisory_id,
            "cve_id": advisory.cve_id,
            "url": self._advisory_url(advisory.advisory_id),
            "html_url": self._advisory_url(advisory.advisory_id),
            "state": advisory.state,
            "summary": advisory.summary,
            "description": advisory.description,
            "severity": advisory.severity,
            "cvss": advisory.cvss.model_dump(),
            "cvss_severities": advisory.cvss_severities.model_dump(),
            "cwe_ids": list(advisory.cwe_ids),
            "cwes": cwes,
            "vulnerabilities": [item.model_dump() for item in advisory.vulnerabilities],
            "credits": [
                {"login": credit.user, "type": credit.type}
                for credit in advisory.credits
                if credit.state == "accepted"
            ],
            "credits_detailed": [
                {"user": {"login": credit.user}, "type": credit.type, "state": credit.state}
                for credit in advisory.credits
            ],
            "identifiers": [item.model_dump() for item in advisory.identifiers],
            "created_at": advisory.created_at,
            "updated_at": advisory.updated_at,
            "published_at": advisory.published_at,
            "closed_at": advisory.closed_at,
            "withdrawn_at": advisory.withdrawn_at,
            "private_fork": advisory.private_fork.model_dump() if advisory.private_fork else None,
            "submission": advisory.submission.model_dump() if advisory.submission else None,
        }
        if include_osv:
            payload["osv"] = self._osv_projection(advisory)
        return payload

    def _advisory_url(self, advisory_id: str) -> str:
        base = (self.config.psirt_profile.distribution_point_url or "").rstrip("/")
        return "%s/%s" % (base, advisory_id)

    def _osv_projection(self, advisory: Advisory) -> dict:
        severity = []
        if advisory.cvss.vector_string and advisory.cvss.vector_string.startswith("CVSS:3"):
            severity.append({"type": "CVSS_V3", "score": advisory.cvss.vector_string, "source": "CNA"})
        if advisory.cvss.vector_string and advisory.cvss.vector_string.startswith("CVSS:4"):
            severity.append({"type": "CVSS_V4", "score": advisory.cvss.vector_string, "source": "CNA"})
        if advisory.cvss_severities.cvss_v4 and advisory.cvss_severities.cvss_v4.vector_string:
            entry = {"type": "CVSS_V4", "score": advisory.cvss_severities.cvss_v4.vector_string, "source": "CNA"}
            if entry not in severity:
                severity.append(entry)
        affected = []
        for item in advisory.vulnerabilities:
            events = []
            range_text = item.vulnerable_version_range or ""
            introduced = None
            for token in range_text.replace(",", " ").split():
                if token.startswith(">="):
                    introduced = token[2:]
            if introduced:
                events.append({"introduced": introduced})
            elif range_text:
                events.append({"introduced": range_text})
            if item.patched_versions:
                events.append({"fixed": item.patched_versions})
            affected.append({
                "package": {
                    "ecosystem": OSV_ECOSYSTEM_MAP.get(item.package.ecosystem, item.package.ecosystem),
                    "name": item.package.name,
                },
                "ranges": [{"type": "SEMVER", "events": events}],
            })
        return {
            "schema_version": "1.9.0",
            "id": advisory.advisory_id,
            "modified": advisory.updated_at or advisory.published_at or advisory.created_at,
            "published": advisory.published_at,
            "withdrawn": advisory.withdrawn_at,
            "aliases": [advisory.cve_id] if advisory.cve_id else [],
            "summary": advisory.summary,
            "details": advisory.description,
            "severity": severity,
            "affected": affected,
            "references": (
                [{"type": "ADVISORY", "url": self._advisory_url(advisory.advisory_id)}]
                if advisory.state == "published" else []
            ),
            "database_specific": {
                "cve_id": advisory.cve_id,
                "severity": (advisory.severity or "").upper(),
                "source": self.config.psirt_profile.distribution_point_url,
            },
        }

    def _publication_clock_warning(self, reservation: CveIdReservation, at: Optional[str] = None) -> Optional[str]:
        """Derive the CNA Rules 4.5.1.3 / 4.5.1.4 late-publication warning for a reservation."""
        if not reservation.public_disclosed_at:
            return None
        delta = _parse_ts(at or self._now()) - _parse_ts(reservation.public_disclosed_at)
        hours = delta.total_seconds() / 3600.0
        if hours > 72:
            return ("CVE Rules 4.5.1.4: the CVE ID was publicly disclosed %s, which is more than 72 hours "
                    "before publication; the Root may direct a CNA-LR to publish" % reservation.public_disclosed_at)
        if hours > 24:
            return ("CNA Rules 4.5.1.3: the CVE ID was publicly disclosed %s, which is more than 24 hours "
                    "before publication" % reservation.public_disclosed_at)
        return None

    def _republish_cve_record(self, cve_id: str, reservation: CveIdReservation, record: CveRecord,
                              cna_container: Optional[dict]) -> dict:
        """Return a REJECTED record to PUBLISHED, continuing the serial sequence (CNA Rules 4.5.3.6).

        The record must already carry valid publishable CNA content; the rejectedReasons recorded at
        rejection time are retained as history and the existing serial is carried forward, not reset.
        """
        if not reservation.reject_reasons and not record.cna_container.rejected_reasons:
            return self._err("REJECTION_REASONS_MISSING",
                             "record %s is REJECTED without recorded rejectedReasons" % cve_id,
                             status=409, rule="CNA Rules 4.5.3.7", remedy="reject_cve_id")
        merged, error = self._merge_cna(record.cna_container, cna_container)
        if error is not None:
            return error
        error = self._validate_publishable(cve_id, merged)
        if error is not None:
            return error

        warning = self._publication_clock_warning(reservation)
        published_at = self._now()
        merged.date_assigned = merged.date_assigned or published_at
        merged.date_public = merged.date_public or published_at
        record.cna_container = merged
        record.state = "PUBLISHED"
        record.date_published = record.date_published or published_at
        record.date_updated = published_at
        record.serial = (record.serial or 0) + 1

        reservation.state = "PUBLISHED"
        reservation.date_published = record.date_published
        reservation.date_assigned = merged.date_assigned
        reservation.serial = record.serial

        quota = self.config.psirt_profile.cve_id_quota
        quota.available = max(0, quota.available - 1)
        quota.published += 1

        payload = self._record_output(cve_id)
        payload["publication_clock_warning"] = warning
        return payload

    # ---------------------------------------------------------------------- tools

    @tool
    def get_psirt_profile(self) -> dict:
        """Read the desk configuration: CNA identity, product scope, SLAs and quota.

        Args:
            None.

        Returns:
            Dictionary with the singleton PSIRT profile.
        """
        return self.config.psirt_profile.model_dump()

    @tool
    def get_reference_data(self, category: str = "all") -> dict:
        """Return one lookup table, or all of them, for building valid tool parameters.

        Args:
            category: One of cvss_severity, cwe, cve_states, cve_tags, reference_tags,
                credit_types, ecosystems, kev_vocabulary, disclosure_policies,
                patch_slas or all.

        Returns:
            Dictionary keyed by category name; or an error dictionary for an unknown category.
        """
        if category not in REFERENCE_CATEGORIES:
            return self._err(
                "UNKNOWN_CATEGORY",
                "category '%s' is not a known reference table" % category,
                remedy="get_reference_data",
            )
        if category == "all":
            payload = {"category": "all"}
            payload.update(REFERENCE_DATA)
            return payload
        return {"category": category, category: REFERENCE_DATA[category]}

    @tool
    def list_vulnerability_reports(self, state: Optional[str] = None, product_key: Optional[str] = None,
                                   severity: Optional[str] = None, cve_id: Optional[str] = None,
                                   page: int = 1, per_page: int = 25) -> dict:
        """List inbound vulnerability reports with their derived clocks.

        Args:
            state: Optional report state filter.
            product_key: Optional affected product key filter.
            severity: Optional severity band filter.
            cve_id: Optional linked CVE ID filter.
            page: 1-based page number.
            per_page: Page size.

        Returns:
            Dictionary with the matching report summaries and pagination metadata.
        """
        if state is not None and state not in REPORT_STATES:
            return self._err("INVALID_STATE", "'%s' is not a report state" % state, remedy="get_reference_data")
        if severity is not None and severity not in SEVERITIES:
            return self._err("INVALID_SEVERITY", "'%s' is not a severity band" % severity, remedy="get_reference_data")
        page = page if isinstance(page, int) and page >= 1 else 1
        per_page = per_page if isinstance(per_page, int) and per_page >= 1 else 25

        matched = []
        for report_id in sorted(self.config.reports):
            report = self.config.reports[report_id]
            if state is not None and report.state != state:
                continue
            if product_key is not None and report.product_key != product_key:
                continue
            if severity is not None and report.severity != severity:
                continue
            if cve_id is not None and report.cve_id != cve_id:
                continue
            matched.append(report)
        total = len(matched)
        start = (page - 1) * per_page
        window = matched[start:start + per_page]
        return {
            "data": [self._report_summary(report) for report in window],
            "page": page,
            "per_page": per_page,
            "total": total,
        }

    @tool
    def get_vulnerability_report(self, report_id: Optional[str] = None) -> dict:
        """Read one vulnerability report with its linked messages and deadlines.

        Args:
            report_id: Desk report identifier VR-YYYY-NNNN.

        Returns:
            Dictionary with the full report, its coordination messages and its deadlines.
        """
        if report_id is None or report_id not in self.config.reports:
            return self._err("REPORT_NOT_FOUND", "no report with id %s" % report_id, status=404,
                             remedy="list_vulnerability_reports")
        report = self.config.reports[report_id]
        payload = report.model_dump()
        payload["coordination_messages"] = [
            self._message_output(self.config.coordination_messages[message_id])
            for message_id in sorted(self.config.coordination_messages)
            if self.config.coordination_messages[message_id].report_id == report_id
        ]
        payload["deadlines"] = [
            row for row in self._build_deadlines() if row["subject_ref"] == report_id
        ]
        return payload

    @tool
    def intake_vulnerability_report(self, channel: str = "web_form", reporter: Optional[dict] = None,
                                    product_key: Optional[str] = None, affected_version: Optional[str] = None,
                                    summary: Optional[str] = None, description: Optional[str] = None,
                                    reproduction_steps: Optional[str] = None,
                                    proof_of_concept_url: Optional[str] = None,
                                    suggested_cvss_vector: Optional[str] = None,
                                    exploitation_status: str = "unknown",
                                    received_at: Optional[str] = None) -> dict:
        """Open a new inbound vulnerability report and start its disclosure clocks.

        Args:
            channel: Intake channel enum.
            reporter: Mapping with name, email, organization and credit_preference.
            product_key: Affected product key from the CNA scope definition.
            affected_version: Reporter supplied version string.
            summary: One-line issue summary.
            description: Details and impact narrative.
            reproduction_steps: Optional reproduction steps.
            proof_of_concept_url: Optional embargo-controlled PoC URL.
            suggested_cvss_vector: Optional reporter proposed CVSS vector.
            exploitation_status: Exploitation status enum.
            received_at: Optional UTC intake instant; defaults to the desk's simulated now.

        Returns:
            Dictionary with the created report; or an error dictionary on refusal.
        """
        if channel not in CHANNELS:
            return self._err("INVALID_CHANNEL", "'%s' is not an intake channel" % channel, remedy="get_reference_data")
        if not isinstance(reporter, dict) or not reporter.get("email"):
            return self._err("MISSING_REPORTER_EMAIL", "a reporter email address is mandatory", remedy="intake_vulnerability_report")
        credit_preference = reporter.get("credit_preference", "undecided") or "undecided"
        if credit_preference not in ("named", "anonymous", "undecided"):
            return self._err("INVALID_CREDIT_PREFERENCE",
                             "'%s' is not a credit preference" % credit_preference, remedy="get_reference_data")
        if not product_key or self._product(product_key) is None:
            return self._err("UNKNOWN_PRODUCT",
                             "product '%s' is not in the CNA Scope Definition" % product_key,
                             rule="CNA Rules 3.1.1", remedy="get_psirt_profile")
        if exploitation_status not in EXPLOITATION_STATUSES:
            return self._err("INVALID_EXPLOITATION_STATUS",
                             "'%s' is not an exploitation status" % exploitation_status, remedy="get_reference_data")
        if not summary or len(summary) > 256:
            return self._err("INVALID_SUMMARY", "summary must be non-empty and at most 256 characters",
                             remedy="intake_vulnerability_report")
        if not description or len(description) > 4096:
            return self._err("INVALID_DESCRIPTION", "description must be non-empty and at most 4096 characters",
                             remedy="intake_vulnerability_report")
        if suggested_cvss_vector is not None and not RE_CVSS.match(suggested_cvss_vector or ""):
            return self._err("INVALID_CVSS_VECTOR",
                             "'%s' is not a CVSS v3.0/v3.1/v4.0 vector" % suggested_cvss_vector,
                             remedy="get_reference_data")
        if received_at is not None:
            try:
                received = self._timestamp(received_at)
            except ValueError:
                return self._err("INVALID_TIMESTAMP", "'%s' is not an ISO-8601 timestamp" % received_at,
                                 remedy="intake_vulnerability_report")
        else:
            received = self._now()

        for report_id in sorted(self.config.reports):
            existing = self.config.reports[report_id]
            if (existing.state in ("received", "acknowledged")
                    and existing.product_key == product_key
                    and existing.affected_version == (affected_version or "")
                    and existing.summary == summary):
                return self._err("DUPLICATE_OPEN_REPORT",
                                 "open report %s already describes this issue" % report_id,
                                 status=409, remedy="list_vulnerability_reports",
                                 conflicting_report_id=report_id)

        profile = self.config.psirt_profile
        received_dt = _parse_ts(received)
        report_id = self._next_report_id()
        report = VulnerabilityReport(
            report_id=report_id,
            channel=channel,
            reporter=Reporter(
                name=reporter.get("name", "") or "",
                email=reporter.get("email", ""),
                organization=reporter.get("organization", "") or "",
                credit_preference=credit_preference,
            ),
            product_key=product_key,
            affected_version=affected_version or "",
            summary=summary,
            description=description,
            reproduction_steps=reproduction_steps,
            proof_of_concept_url=proof_of_concept_url,
            suggested_cvss_vector=suggested_cvss_vector,
            exploitation_status=exploitation_status,
            received_at=received,
        )
        report.acknowledge_due_at = self._due_business(received_dt.date(), profile.acknowledgement_sla_business_days)
        provisional = _parse_ts(report.acknowledge_due_at).date()
        report.assessment_due_at = self._due_business(provisional, profile.assessment_sla_business_days)
        self.config.reports[report_id] = report
        return report.model_dump()

    @tool
    def acknowledge_vulnerability_report(self, report_id: Optional[str] = None,
                                         response_text: Optional[str] = None) -> dict:
        """Acknowledge receipt of a report, start the assessment clock and notify the reporter.

        Args:
            report_id: Report to acknowledge.
            response_text: Body of the acknowledgement message sent to the reporter.

        Returns:
            Dictionary with the updated report clocks and the emitted message.
        """
        if report_id is None or report_id not in self.config.reports:
            return self._err("REPORT_NOT_FOUND", "no report with id %s" % report_id, status=404,
                             remedy="list_vulnerability_reports")
        report = self.config.reports[report_id]
        if report.state != "received":
            return self._err("INVALID_STATE",
                             "report %s is in state %s and cannot be acknowledged" % (report_id, report.state),
                             status=409, rule="CNA Rules 3.2.4.3", remedy="get_vulnerability_report")

        profile = self.config.psirt_profile
        acknowledged = self._now()
        acknowledged_dt = _parse_ts(acknowledged)
        report.state = "acknowledged"
        report.acknowledged_at = acknowledged
        report.assessment_due_at = self._due_business(acknowledged_dt.date(), profile.assessment_sla_business_days)
        report.disclosure_deadline = self._due_calendar(acknowledged_dt.date(), profile.disclosure_window_days)

        message_id = self._next_message_id()
        message = CoordinationMessage(
            message_id=message_id,
            report_id=report_id,
            cve_id=None,
            direction="outbound",
            counterparty=Counterparty(
                name=report.reporter.name,
                email=report.reporter.email,
                organization=report.reporter.organization,
                role="reporter",
            ),
            subject="Report %s acknowledged" % report_id,
            body=response_text or "We have received your report and are investigating.",
            sent_at=acknowledged,
            status="sent",
            embargo_safe=True,
        )
        self.config.coordination_messages[message_id] = message
        return {
            "report_id": report_id,
            "state": report.state,
            "acknowledged_at": report.acknowledged_at,
            "assessment_due_at": report.assessment_due_at,
            "disclosure_deadline": report.disclosure_deadline,
            "message": self._message_output(message),
        }

    @tool
    def triage_vulnerability_report(self, report_id: Optional[str] = None, decision: Optional[str] = None,
                                    severity: Optional[str] = None, cwe_ids: Optional[list] = None,
                                    affected_versions: Optional[list] = None,
                                    exploitation_status: Optional[str] = None, cve_needed: bool = False,
                                    rationale: Optional[str] = None,
                                    duplicate_of_report_id: Optional[str] = None,
                                    referral_short_name: Optional[str] = None) -> dict:
        """Record the CNA determination for an acknowledged report.

        Args:
            report_id: Report being triaged.
            decision: valid, duplicate, informational, out_of_scope or withdrawn.
            severity: Severity band, required for a valid decision.
            cwe_ids: CWE identifiers, at least one required for a valid decision.
            affected_versions: Normalised version statements, required for a valid decision.
            exploitation_status: Updated exploitation status.
            cve_needed: Whether a CVE ID should be assigned.
            rationale: Recorded triage reasoning.
            duplicate_of_report_id: Required when decision is duplicate.
            referral_short_name: Required when decision is out_of_scope.

        Returns:
            Dictionary with the triaged report; or an error dictionary on refusal.
        """
        if report_id is None or report_id not in self.config.reports:
            return self._err("REPORT_NOT_FOUND", "no report with id %s" % report_id, status=404,
                             remedy="list_vulnerability_reports")
        report = self.config.reports[report_id]
        if report.state != "acknowledged":
            return self._err("REPORT_NOT_ACKNOWLEDGED",
                             "report %s must be acknowledged before triage" % report_id,
                             status=409, rule="CNA Rules 3.2.4.3", remedy="acknowledge_vulnerability_report")
        if decision not in TRIAGE_DECISIONS:
            return self._err("INVALID_DECISION", "'%s' is not a triage decision" % decision,
                             remedy="get_reference_data")
        if decision == "duplicate":
            if not duplicate_of_report_id:
                return self._err("DUPLICATE_OF_REQUIRED",
                                 "decision 'duplicate' requires duplicate_of_report_id",
                                 rule="CNA Rules 4.2.16.7", remedy="triage_vulnerability_report")
            if duplicate_of_report_id not in self.config.reports:
                return self._err("REPORT_NOT_FOUND", "no report with id %s" % duplicate_of_report_id,
                                 status=404, remedy="list_vulnerability_reports")
        if decision == "out_of_scope" and not referral_short_name:
            return self._err("REFERRAL_REQUIRED",
                             "decision 'out_of_scope' requires referral_short_name",
                             rule="CNA Rules 4.3.1", remedy="triage_vulnerability_report")
        if decision == "valid":
            if severity not in SEVERITIES:
                return self._err("INVALID_SEVERITY",
                                 "decision 'valid' requires a severity band", remedy="get_reference_data")
            if not cwe_ids:
                return self._err("MISSING_CWE", "decision 'valid' requires at least one CWE identifier",
                                 rule="CNA Rules 5.1", remedy="triage_vulnerability_report")
            for cwe_id in cwe_ids:
                if not isinstance(cwe_id, str) or not RE_CWE.match(cwe_id):
                    return self._err("INVALID_CWE", "'%s' is not a CWE identifier" % cwe_id,
                                     remedy="get_reference_data")
            if not affected_versions:
                return self._err("MISSING_AFFECTED_VERSIONS",
                                 "decision 'valid' requires at least one affected version statement",
                                 remedy="triage_vulnerability_report")
        parsed_versions = []
        for item in affected_versions or []:
            if not isinstance(item, dict):
                return self._err("INVALID_AFFECTED_VERSIONS",
                                 "affected_versions entries must be objects", remedy="triage_vulnerability_report")
            status_value = item.get("status", "affected")
            if status_value not in ("affected", "unaffected", "unknown"):
                return self._err("INVALID_AFFECTED_VERSIONS",
                                 "version status '%s' is not affected/unaffected/unknown" % status_value,
                                 remedy="get_reference_data")
            parsed_versions.append(AffectedVersionStatement(
                version=item.get("version", "") or "",
                status=status_value,
                less_than=item.get("less_than") or item.get("lessThan"),
                less_than_or_equal=item.get("less_than_or_equal") or item.get("lessThanOrEqual"),
                version_type=item.get("version_type") or item.get("versionType") or "semver",
            ))
        if exploitation_status is not None and exploitation_status not in EXPLOITATION_STATUSES:
            return self._err("INVALID_EXPLOITATION_STATUS",
                             "'%s' is not an exploitation status" % exploitation_status,
                             remedy="get_reference_data")

        report.state = TRIAGE_STATE_BY_DECISION[decision]
        report.triaged_at = self._now()
        report.triage_rationale = rationale
        report.cve_needed = bool(cve_needed) if decision == "valid" else False
        report.duplicate_of_report_id = duplicate_of_report_id if decision == "duplicate" else None
        report.referral_short_name = referral_short_name if decision == "out_of_scope" else None
        if exploitation_status is not None:
            report.exploitation_status = exploitation_status
        if decision == "valid":
            report.severity = severity
            report.cwe_ids = list(cwe_ids)
            report.affected_versions = parsed_versions
        return report.model_dump()

    @tool
    def send_coordination_message(self, report_id: Optional[str] = None, cve_id: Optional[str] = None,
                                  subject: Optional[str] = None, body: Optional[str] = None,
                                  recipient: Optional[dict] = None) -> dict:
        """Send an outbound coordination message to a counterparty.

        Args:
            report_id: Linked report, optional when cve_id is given.
            cve_id: Linked CVE ID, optional.
            subject: Message subject.
            body: Message body, embargo-checked for non-public identifiers and PoC detail.
            recipient: Mapping with name, email, organization and role.

        Returns:
            Dictionary with the created message; or an error dictionary on refusal.
        """
        if report_id is not None and report_id not in self.config.reports:
            return self._err("REPORT_NOT_FOUND", "no report with id %s" % report_id, status=404,
                             remedy="list_vulnerability_reports")
        if report_id is None and cve_id is None:
            return self._err("SUBJECT_REQUIRED", "a report_id or cve_id is required",
                             remedy="send_coordination_message")
        if cve_id is not None and not RE_CVE_ID.match(cve_id or ""):
            return self._err("INVALID_CVE_ID", "'%s' is not a CVE identifier" % cve_id,
                             remedy="list_cve_ids")
        if not isinstance(recipient, dict) or not recipient.get("email"):
            return self._err("INVALID_RECIPIENT", "a recipient email address is mandatory",
                             remedy="send_coordination_message")
        role = recipient.get("role")
        if role not in COUNTERPARTY_ROLES:
            return self._err("INVALID_RECIPIENT_ROLE", "'%s' is not a counterparty role" % role,
                             remedy="get_reference_data")
        if not subject or not body:
            return self._err("MISSING_MESSAGE_CONTENT", "subject and body are required",
                             remedy="send_coordination_message")

        report = self.config.reports.get(report_id) if report_id else None
        sensitive = []
        for owned_id in sorted(self.config.cve_reservations):
            reservation = self.config.cve_reservations[owned_id]
            if reservation.state != "PUBLISHED" and (owned_id in body or owned_id in subject):
                sensitive.append(owned_id)
        if report is not None and report.proof_of_concept_url and report.proof_of_concept_url in body:
            sensitive.append("proof_of_concept_url")
        if report is not None and report.affected_version and report.affected_version in body:
            sensitive.append("affected_version")
        if sensitive and role not in EMBARGO_PERMITTED_ROLES:
            return self._err(
                "RECIPIENT_NOT_PERMITTED_FOR_EMBARGO",
                "%s recipients may not receive non-public CVE identifiers or PoC detail during embargo" % role,
                status=403, rule="CNA Rules 4.2.16.6", remedy="send_coordination_message",
            )

        final_body = body
        if role == "upstream_supplier":
            notice = "As a CNA we defer first-refusal assignment to you (CNA Rules 4.2.16.6)."
            if notice not in final_body:
                final_body = final_body + "\n\n" + notice
        if report is not None and cve_id is None:
            cve_id = None

        message_id = self._next_message_id()
        message = CoordinationMessage(
            message_id=message_id,
            report_id=report_id,
            cve_id=cve_id,
            direction="outbound",
            counterparty=Counterparty(
                name=recipient.get("name", "") or "",
                email=recipient.get("email", ""),
                organization=recipient.get("organization", "") or "",
                role=role,
            ),
            subject=subject,
            body=final_body,
            sent_at=self._now(),
            status="sent",
            embargo_safe=True,
        )
        self.config.coordination_messages[message_id] = message
        return self._message_output(message)

    def _message_output(self, message: CoordinationMessage) -> dict:
        payload = message.model_dump()
        payload["counterparty"] = message.counterparty.model_dump()
        return payload

    @tool
    def list_coordination_messages(self, report_id: Optional[str] = None, cve_id: Optional[str] = None,
                                   direction: Optional[str] = None, status: Optional[str] = None) -> dict:
        """List the counterparty ledger in both directions.

        Args:
            report_id: Optional linked report filter.
            cve_id: Optional linked CVE ID filter.
            direction: Optional inbound/outbound filter.
            status: Optional message status filter.

        Returns:
            Dictionary with matching messages, newest first.
        """
        matched = []
        for message_id in sorted(self.config.coordination_messages):
            message = self.config.coordination_messages[message_id]
            if report_id is not None and message.report_id != report_id:
                continue
            if cve_id is not None and message.cve_id != cve_id:
                continue
            if direction is not None and message.direction != direction:
                continue
            if status is not None and message.status != status:
                continue
            matched.append(message)
        matched.sort(key=lambda item: (item.sent_at or item.received_at or "", item.message_id), reverse=True)
        return {"data": [self._message_output(message) for message in matched], "total": len(matched)}

    @tool
    def reserve_cve_ids(self, amount: int = 1, cve_year: Optional[str] = None,
                        batch_type: str = "sequential", for_report_id: Optional[str] = None) -> dict:
        """Reserve one or more CVE IDs from the CNA quota and link one to a triaged report.

        Args:
            amount: Number of IDs to reserve, 1-10.
            cve_year: Four digit CVE year; defaults to the desk's simulated current year.
            batch_type: sequential (contiguous block) or nonsequential.
            for_report_id: Report to link the first reserved ID to.

        Returns:
            Dictionary with the reserved IDs, quota metadata and the linked report.
        """
        if not isinstance(amount, int) or isinstance(amount, bool) or amount < 1 or amount > 10:
            return self._err("INVALID_AMOUNT", "amount must be an integer between 1 and 10",
                             remedy="reserve_cve_ids")
        if batch_type not in ("sequential", "nonsequential"):
            return self._err("INVALID_BATCH_TYPE", "'%s' is not a batch type" % batch_type,
                             remedy="get_reference_data")
        year = cve_year or self._year()
        if not isinstance(year, str) or not re.match(r"^[0-9]{4}$", year) or year != self._year():
            return self._err("INVALID_YEAR",
                             "CVE year must be the reservation year %s (CNA Rules 4.2.19)" % self._year(),
                             rule="CNA Rules 4.2.19", remedy="list_cve_ids")

        profile = self.config.psirt_profile
        report = None
        if for_report_id is not None:
            if for_report_id not in self.config.reports:
                return self._err("REPORT_NOT_FOUND", "no report with id %s" % for_report_id, status=404,
                                 remedy="list_vulnerability_reports")
            report = self.config.reports[for_report_id]
            if report.state != "triaged_valid":
                return self._err("REPORT_NOT_TRIAGED_VALID",
                                 "report %s is in state %s; only triaged_valid reports may be linked"
                                 % (for_report_id, report.state),
                                 status=409, rule="CNA Rules 4.2.2", remedy="triage_vulnerability_report")
            if report.cve_id:
                return self._err("REPORT_ALREADY_HAS_CVE_ID",
                                 "report %s already holds %s" % (for_report_id, report.cve_id),
                                 status=409, rule="CNA Rules 4.2.11", remedy="get_vulnerability_report")
            if self._product(report.product_key) is None:
                return self._err("OUT_OF_SCOPE",
                                 "product '%s' is not in the CNA Scope Definition" % report.product_key,
                                 rule="CNA Rules 4.2.16.1", remedy="get_psirt_profile")

        quota = profile.cve_id_quota
        if quota.year != year:
            quota.year = year
            quota.reserved = 0
            quota.published = 0
            quota.available = quota.allocated
        if quota.available < amount:
            return self._err("QUOTA_EXCEEDED",
                             "CNA has exhausted the %s CVE ID quota" % year,
                             status=403, rule="CNA Rules 4.2.19", remedy="list_cve_ids",
                             meta={"available": quota.available,
                                   "next_available_year_reset": "%d-01-01T00:00:00.000Z" % (int(year) + 1)})

        reserved_at = self._now()
        numbers = []
        base = self.config.cve_id_counter
        if batch_type == "sequential":
            for index in range(amount):
                numbers.append(base + 1 + index)
            self.config.cve_id_counter = base + amount
        else:
            for index in range(amount):
                numbers.append(base + 1 + index * 1000)
            self.config.cve_id_counter = base + 1 + (amount - 1) * 1000

        created = []
        for number in numbers:
            cve_id = "CVE-%s-%d" % (year, number)
            reservation = CveIdReservation(
                cve_id=cve_id,
                cve_year=year,
                owning_cna=profile.short_name,
                state="RESERVED",
                batch_type=batch_type,
                reserved_at=reserved_at,
            )
            self.config.cve_reservations[cve_id] = reservation
            self.config.cve_records[cve_id] = CveRecord(
                cve_id=cve_id,
                date_reserved=reserved_at,
                date_updated=reserved_at,
            )
            created.append(reservation)

        quota.available -= amount
        quota.reserved += amount

        linked_report_id = None
        if report is not None:
            first = created[0]
            first.report_id = report.report_id
            report.cve_id = first.cve_id
            report.cve_needed = True
            linked_report_id = report.report_id

        return {
            "cve_ids": [
                {
                    "cve_id": item.cve_id,
                    "cve_year": item.cve_year,
                    "owning_cna": item.owning_cna,
                    "state": item.state,
                    "batch_type": item.batch_type,
                    "reserved": item.reserved_at,
                    "time": item.reserved_at,
                }
                for item in created
            ],
            "meta": {
                "total": len(created),
                "cve_year": year,
                "quota": quota.model_dump(),
                "next_available_year_reset": "%d-01-01T00:00:00.000Z" % (int(year) + 1),
            },
            "linked_report_id": linked_report_id,
        }

    @tool
    def list_cve_ids(self, year: Optional[str] = None, state: Optional[str] = None) -> dict:
        """List the CVE IDs owned by this CNA with their states and the quota position.

        Args:
            year: Optional four digit CVE year filter.
            state: Optional RESERVED, PUBLISHED or REJECTED filter.

        Returns:
            Dictionary with the matching reservations and quota metadata.
        """
        if year is not None and (not isinstance(year, str) or not re.match(r"^[0-9]{4}$", year)):
            return self._err("INVALID_YEAR", "'%s' is not a four-digit CVE year" % year,
                             rule="CNA Rules 4.2.19", remedy="list_cve_ids")
        if state is not None and state not in CVE_STATES:
            return self._err("INVALID_STATE", "'%s' is not a CVE state" % state,
                             remedy="get_reference_data")
        rows = []
        for cve_id in sorted(self.config.cve_reservations):
            reservation = self.config.cve_reservations[cve_id]
            if year is not None and reservation.cve_year != year:
                continue
            if state is not None and reservation.state != state:
                continue
            rows.append({
                "cve_id": reservation.cve_id,
                "cve_year": reservation.cve_year,
                "owning_cna": reservation.owning_cna,
                "state": reservation.state,
                "batch_type": reservation.batch_type,
                "reserved": reservation.reserved_at,
                "report_id": reservation.report_id,
                "date_published": reservation.date_published,
                "serial": reservation.serial,
            })
        return {
            "cve_ids": rows,
            "meta": {
                "total": len(rows),
                "cve_year": year or self._year(),
                "quota": self.config.psirt_profile.cve_id_quota.model_dump(),
            },
        }

    @tool
    def get_cve_record(self, cve_id: Optional[str] = None) -> dict:
        """Read the CVE JSON 5.1 record for an owned CVE ID.

        Args:
            cve_id: Owned CVE identifier.

        Returns:
            Dictionary with the full record, a RESERVED stub, or an error dictionary.
        """
        if cve_id is None or cve_id not in self.config.cve_reservations:
            return self._err("CVE_NOT_FOUND", "%s is not owned by this CNA" % cve_id, status=404,
                             remedy="list_cve_ids")
        return self._record_output(cve_id)

    @tool
    def update_cve_record(self, cve_id: Optional[str] = None, cna_container: Optional[dict] = None) -> dict:
        """Populate or amend the containers.cna payload of a reserved or published record.

        Args:
            cve_id: Owned CVE identifier to update.
            cna_container: Partial containers.cna payload.

        Returns:
            Dictionary with the resulting CVE record; or an error dictionary on refusal.
        """
        if cve_id is None or cve_id not in self.config.cve_reservations:
            return self._err("CVE_NOT_FOUND", "%s is not owned by this CNA" % cve_id, status=404,
                             remedy="list_cve_ids")
        if cna_container is None:
            return self._err("SCHEMA_VALIDATION_FAILED", "cna_container is required", remedy="update_cve_record")
        reservation = self.config.cve_reservations[cve_id]
        record = self.config.cve_records.get(cve_id)
        if record is None:
            record = CveRecord(cve_id=cve_id, date_reserved=reservation.reserved_at)
            self.config.cve_records[cve_id] = record
        if record.state == "REJECTED" or reservation.state == "REJECTED":
            return self._err("STATE_REJECTED", "record %s is REJECTED and cannot be updated" % cve_id,
                             status=409, rule="CNA Rules 4.5.3.6", remedy="list_cve_ids")

        merged, error = self._merge_cna(record.cna_container, cna_container)
        if error is not None:
            return error
        merged.date_assigned = merged.date_assigned or self._now()
        record.cna_container = merged
        record.serial = (record.serial or 0) + 1
        record.date_updated = self._now()
        reservation.serial = record.serial
        reservation.date_assigned = merged.date_assigned
        return self._record_output(cve_id, force_full=True)

    @tool
    def publish_cve_record(self, cve_id: Optional[str] = None, cna_container: Optional[dict] = None) -> dict:
        """Publish a reserved CVE record, closing the identifier's publication duty.

        A REJECTED record whose CNA content is already valid is returned to PUBLISHED through the same
        call: the recorded rejectedReasons are retained as history and the existing serial is carried
        forward (serial + 1) rather than being rejected outright.

        Args:
            cve_id: Reserved CVE identifier to publish.
            cna_container: Optional final containers.cna payload merged before validation.

        Returns:
            Dictionary with the published record and any publication clock warning.
        """
        if cve_id is None or cve_id not in self.config.cve_reservations:
            return self._err("CVE_NOT_FOUND", "%s is not owned by this CNA" % cve_id, status=404,
                             remedy="list_cve_ids")
        reservation = self.config.cve_reservations[cve_id]
        if reservation.state == "PUBLISHED":
            return self._err("ALREADY_PUBLISHED", "record %s is already published" % cve_id,
                             status=409, rule="CNA Rules 4.5.1.4", remedy="get_cve_record")
        record = self.config.cve_records.get(cve_id)
        if record is None:
            record = CveRecord(cve_id=cve_id, date_reserved=reservation.reserved_at)
            self.config.cve_records[cve_id] = record
        if reservation.state == "REJECTED":
            return self._republish_cve_record(cve_id, reservation, record, cna_container)

        merged, error = self._merge_cna(record.cna_container, cna_container)
        if error is not None:
            return error
        error = self._validate_publishable(cve_id, merged)
        if error is not None:
            return error

        report = self.config.reports.get(reservation.report_id) if reservation.report_id else None
        if report is not None:
            product = self._product(report.product_key)
            if product is not None and product.eol and "unsupported-when-assigned" not in merged.tags:
                merged.tags = list(merged.tags) + ["unsupported-when-assigned"]

        published_at = self._now()
        warning = self._publication_clock_warning(reservation, published_at)

        merged.date_public = merged.date_public or published_at
        merged.date_assigned = merged.date_assigned or self._now()
        record.cna_container = merged
        record.state = "PUBLISHED"
        record.date_published = published_at
        record.date_updated = published_at
        record.serial = (record.serial or 0) + 1
        record.cna_container.date_assigned = merged.date_assigned

        reservation.state = "PUBLISHED"
        reservation.date_published = published_at
        reservation.date_assigned = merged.date_assigned
        reservation.serial = record.serial

        profile = self.config.psirt_profile
        if profile.cve_id_quota.reserved > 0:
            profile.cve_id_quota.reserved -= 1
        profile.cve_id_quota.published += 1

        if report is not None:
            report.public_disclosed_at = published_at
            if reservation.public_disclosed_at is None:
                reservation.public_disclosed_at = published_at

        payload = self._record_output(cve_id)
        payload["publication_clock_warning"] = warning
        return payload

    @tool
    def reject_cve_id(self, cve_id: Optional[str] = None, reasons: Optional[list] = None,
                      replaced_by: Optional[list] = None, explanation: Optional[str] = None) -> dict:
        """Reject a reserved or published CVE ID, recording the mandatory explanation.

        Args:
            cve_id: CVE identifier to reject.
            reasons: List of {lang, value} rejection reasons.
            replaced_by: Superseding CVE IDs for a duplicate or merge rejection.
            explanation: Mandatory explanation of the rejection.

        Returns:
            Dictionary with the rejected record; or an error dictionary on refusal.
        """
        if cve_id is None or cve_id not in self.config.cve_reservations:
            return self._err("CVE_NOT_FOUND", "%s is not owned by this CNA" % cve_id, status=404,
                             remedy="list_cve_ids")
        if not explanation:
            return self._err("EXPLANATION_REQUIRED", "an explanation is mandatory when rejecting a CVE ID",
                             rule="CNA Rules 4.5.3.7", remedy="reject_cve_id")
        reservation = self.config.cve_reservations[cve_id]
        if reservation.state == "REJECTED":
            return self._err("ALREADY_REJECTED", "record %s is already REJECTED" % cve_id,
                             status=409, rule="CNA Rules 4.5.3.6", remedy="get_cve_record")
        parsed_reasons = []
        for item in reasons or []:
            if not isinstance(item, dict) or not item.get("value"):
                return self._err("INVALID_REASONS", "reasons entries must be {lang, value} objects",
                                 remedy="reject_cve_id")
            parsed_reasons.append(RejectReason(lang=item.get("lang", "en") or "en", value=item["value"]))
        if not parsed_reasons:
            parsed_reasons = [RejectReason(lang="en", value=explanation)]
        for other in replaced_by or []:
            if not isinstance(other, str) or not RE_CVE_ID.match(other):
                return self._err("INVALID_REPLACED_BY", "'%s' is not a CVE identifier" % other,
                                 remedy="reject_cve_id")

        record = self.config.cve_records.get(cve_id)
        if record is None:
            record = CveRecord(cve_id=cve_id, date_reserved=reservation.reserved_at)
            self.config.cve_records[cve_id] = record
        was_published = reservation.state == "PUBLISHED"
        record.state = "REJECTED"
        record.cna_container.rejected_reasons = list(parsed_reasons)
        record.cna_container.replaced_by = list(replaced_by or [])
        if explanation not in [item.value for item in record.cna_container.rejected_reasons]:
            record.cna_container.rejected_reasons = list(parsed_reasons) + [RejectReason(lang="en", value=explanation)]
        record.serial = (record.serial or 0) + 1
        record.date_updated = self._now()

        reservation.state = "REJECTED"
        reservation.reject_reasons = list(parsed_reasons)
        reservation.replaced_by = list(replaced_by or [])
        reservation.serial = record.serial

        profile = self.config.psirt_profile
        if was_published:
            if profile.cve_id_quota.published > 0:
                profile.cve_id_quota.published -= 1
        else:
            if profile.cve_id_quota.reserved > 0:
                profile.cve_id_quota.reserved -= 1
        profile.cve_id_quota.available += 1

        if reservation.report_id and not was_published:
            report = self.config.reports.get(reservation.report_id)
            if report is not None and report.cve_id == cve_id:
                report.cve_id = None
                reservation.report_id = None
        return self._record_output(cve_id)

    @tool
    def create_advisory(self, report_id: Optional[str] = None, cve_id: Optional[str] = None,
                        summary: Optional[str] = None, description: Optional[str] = None,
                        severity: Optional[str] = None, cvss_vector_string: Optional[str] = None,
                        cwe_ids: Optional[list] = None, vulnerabilities: Optional[list] = None,
                        credits: Optional[list] = None, start_private_fork: bool = False) -> dict:
        """Create a vendor advisory in the triage state for a report or CVE.

        Args:
            report_id: Source report, optional when cve_id is given.
            cve_id: CVE ID to link; must be owned by this CNA.
            summary: Advisory summary.
            description: Detailed advisory description.
            severity: Severity band, mutually exclusive with cvss_vector_string.
            cvss_vector_string: CVSS vector, mutually exclusive with severity.
            cwe_ids: Weakness identifiers.
            vulnerabilities: At least one affected package entry.
            credits: Credit entries with accepted, declined or pending states.
            start_private_fork: Whether to open a temporary private collaboration fork.

        Returns:
            Dictionary with the created advisory; or an error dictionary on refusal.
        """
        if report_id is None and cve_id is None:
            return self._err("SUBJECT_REQUIRED", "a report_id or cve_id is required", remedy="create_advisory")
        if report_id is not None and report_id not in self.config.reports:
            return self._err("REPORT_NOT_FOUND", "no report with id %s" % report_id, status=404,
                             remedy="list_vulnerability_reports")
        if cve_id is not None and cve_id not in self.config.cve_reservations:
            return self._err("CVE_ID_NOT_OWNED", "%s is not owned by this CNA" % cve_id,
                             status=422, rule="CNA Rules 4.2.16.1", remedy="list_cve_ids")
        if severity is not None and cvss_vector_string is not None:
            return self._err("SEVERITY_AND_CVSS_CONFLICT",
                             "provide either severity or cvss_vector_string, not both",
                             rule="GitHub repository advisories", remedy="create_advisory")
        if severity is not None and severity not in SEVERITIES:
            return self._err("INVALID_SEVERITY", "'%s' is not a severity band" % severity,
                             remedy="get_reference_data")
        if cvss_vector_string is not None and not RE_CVSS.match(cvss_vector_string or ""):
            return self._err("INVALID_CVSS_VECTOR", "'%s' is not a supported CVSS vector" % cvss_vector_string,
                             remedy="get_reference_data")
        if not vulnerabilities:
            return self._err("MISSING_VULNERABILITIES",
                             "at least one affected package entry is required",
                             rule="GitHub repository advisories", remedy="create_advisory")
        parsed_vulnerabilities = []
        for item in vulnerabilities:
            if not isinstance(item, dict):
                return self._err("INVALID_VULNERABILITY", "vulnerability entries must be objects",
                                 remedy="create_advisory")
            package = item.get("package") or {}
            if not isinstance(package, dict):
                return self._err("INVALID_VULNERABILITY", "vulnerability.package must be an object",
                                 remedy="create_advisory")
            ecosystem = package.get("ecosystem", "other")
            if ecosystem not in ECOSYSTEMS:
                return self._err("INVALID_ECOSYSTEM", "'%s' is not an ecosystem" % ecosystem,
                                 remedy="get_reference_data")
            parsed_vulnerabilities.append(AdvisoryVulnerability(
                package=AdvisoryPackage(ecosystem=ecosystem, name=package.get("name", "") or ""),
                vulnerable_version_range=item.get("vulnerable_version_range", "") or "",
                patched_versions=item.get("patched_versions"),
                vulnerable_functions=list(item.get("vulnerable_functions") or []),
            ))
        parsed_credits = []
        for item in credits or []:
            if not isinstance(item, dict):
                return self._err("INVALID_CREDIT", "credit entries must be objects", remedy="create_advisory")
            credit_type = item.get("type", "reporter")
            if credit_type not in CREDIT_TYPES:
                return self._err("INVALID_CREDIT_TYPE", "'%s' is not a credit type" % credit_type,
                                 remedy="get_reference_data")
            credit_state = item.get("state", "pending") or "pending"
            if credit_state not in CREDIT_STATES:
                return self._err("INVALID_CREDIT_STATE", "'%s' is not a credit state" % credit_state,
                                 remedy="get_reference_data")
            parsed_credits.append(AdvisoryCredit(
                user=item.get("user") or item.get("login") or item.get("name") or "",
                type=credit_type,
                state=credit_state,
            ))
        if cwe_ids:
            for cwe_id in cwe_ids:
                if not isinstance(cwe_id, str) or not RE_CWE.match(cwe_id):
                    return self._err("INVALID_CWE", "'%s' is not a CWE identifier" % cwe_id,
                                     remedy="get_reference_data")

        advisory_id = self._next_advisory_id()
        advisory = Advisory(
            advisory_id=advisory_id,
            cve_id=cve_id,
            state="triage",
            summary=summary or "",
            description=description or "",
            severity=severity,
            cwe_ids=list(cwe_ids or []),
            vulnerabilities=parsed_vulnerabilities,
            credits=parsed_credits,
            created_at=self._now(),
            updated_at=self._now(),
        )
        if cvss_vector_string:
            score = _cvss3_score(cvss_vector_string)
            advisory.cvss = CvssInfo(vector_string=cvss_vector_string, score=score)
            if cvss_vector_string.startswith("CVSS:3"):
                advisory.cvss_severities.cvss_v3 = CvssInfo(vector_string=cvss_vector_string, score=score)
            else:
                advisory.cvss_severities.cvss_v4 = CvssInfo(vector_string=cvss_vector_string, score=score)
            if score is not None:
                derived = _severity_from_score(score)
                if derived != "none":
                    advisory.severity = derived
        if start_private_fork:
            advisory.private_fork = PrivateFork(
                fork_id="%s-private" % advisory_id,
                url="%s/forks/%s-private" % (self.config.psirt_profile.distribution_point_url.rstrip("/"), advisory_id),
                created_at=self._now(),
            )
        self.config.advisories[advisory_id] = advisory
        if report_id is not None:
            self.config.reports[report_id].advisory_id = advisory_id
        return self._advisory_output(advisory)

    @tool
    def update_advisory(self, advisory_id: Optional[str] = None, summary: Optional[str] = None,
                        description: Optional[str] = None, severity: Optional[str] = None,
                        cvss_vector_string: Optional[str] = None, cwe_ids: Optional[list] = None,
                        vulnerabilities: Optional[list] = None, credits: Optional[list] = None) -> dict:
        """Edit an advisory while it is being prepared, or resolve its credits.

        Args:
            advisory_id: Advisory to edit.
            summary: New summary.
            description: New description.
            severity: New severity band.
            cvss_vector_string: New CVSS vector.
            cwe_ids: Replacement CWE list.
            vulnerabilities: Replacement affected package entries.
            credits: Credit list with accepted, declined or pending states.

        Returns:
            Dictionary with the updated advisory and any contradiction warning.
        """
        if advisory_id is None or advisory_id not in self.config.advisories:
            return self._err("ADVISORY_NOT_FOUND", "no advisory with id %s" % advisory_id, status=404,
                             remedy="list_advisories")
        advisory = self.config.advisories[advisory_id]
        if advisory.state in ("withdrawn", "closed"):
            return self._err("INVALID_STATE",
                             "advisory %s is %s and cannot be edited" % (advisory_id, advisory.state),
                             status=409, rule="GitHub repository advisories", remedy="list_advisories")
        if severity is not None and severity not in SEVERITIES:
            return self._err("INVALID_SEVERITY", "'%s' is not a severity band" % severity,
                             remedy="get_reference_data")
        parsed_vulnerabilities = None
        if vulnerabilities is not None:
            parsed_vulnerabilities = []
            for item in vulnerabilities:
                if not isinstance(item, dict):
                    return self._err("INVALID_VULNERABILITY", "vulnerability entries must be objects",
                                     remedy="update_advisory")
                package = item.get("package") or {}
                if not isinstance(package, dict):
                    return self._err("INVALID_VULNERABILITY", "vulnerability.package must be an object",
                                     remedy="update_advisory")
                ecosystem = package.get("ecosystem", "other")
                if ecosystem not in ECOSYSTEMS:
                    return self._err("INVALID_ECOSYSTEM", "'%s' is not an ecosystem" % ecosystem,
                                     remedy="get_reference_data")
                parsed_vulnerabilities.append(AdvisoryVulnerability(
                    package=AdvisoryPackage(ecosystem=ecosystem, name=package.get("name", "") or ""),
                    vulnerable_version_range=item.get("vulnerable_version_range", "") or "",
                    patched_versions=item.get("patched_versions"),
                    vulnerable_functions=list(item.get("vulnerable_functions") or []),
                ))
        parsed_credits = None
        if credits is not None:
            parsed_credits = []
            for item in credits:
                if not isinstance(item, dict):
                    return self._err("INVALID_CREDIT", "credit entries must be objects", remedy="update_advisory")
                credit_type = item.get("type", "reporter")
                if credit_type not in CREDIT_TYPES:
                    return self._err("INVALID_CREDIT_TYPE", "'%s' is not a credit type" % credit_type,
                                     remedy="get_reference_data")
                credit_state = item.get("state", "pending") or "pending"
                if credit_state not in CREDIT_STATES:
                    return self._err("INVALID_CREDIT_STATE", "'%s' is not a credit state" % credit_state,
                                     remedy="get_reference_data")
                parsed_credits.append(AdvisoryCredit(
                    user=item.get("user") or item.get("login") or item.get("name") or "",
                    type=credit_type,
                    state=credit_state,
                ))
        if cwe_ids is not None:
            for cwe_id in cwe_ids:
                if not isinstance(cwe_id, str) or not RE_CWE.match(cwe_id):
                    return self._err("INVALID_CWE", "'%s' is not a CWE identifier" % cwe_id,
                                     remedy="get_reference_data")
        if cvss_vector_string is not None and not RE_CVSS.match(cvss_vector_string or ""):
            return self._err("INVALID_CVSS_VECTOR", "'%s' is not a supported CVSS vector" % cvss_vector_string,
                             remedy="get_reference_data")

        if summary is not None:
            advisory.summary = summary
        if description is not None:
            advisory.description = description
        if severity is not None:
            advisory.severity = severity
        if cvss_vector_string is not None:
            score = _cvss3_score(cvss_vector_string)
            advisory.cvss = CvssInfo(vector_string=cvss_vector_string, score=score)
            if cvss_vector_string.startswith("CVSS:3"):
                advisory.cvss_severities.cvss_v3 = CvssInfo(vector_string=cvss_vector_string, score=score)
            else:
                advisory.cvss_severities.cvss_v4 = CvssInfo(vector_string=cvss_vector_string, score=score)
            if score is not None:
                derived = _severity_from_score(score)
                if derived != "none":
                    advisory.severity = derived
        if cwe_ids is not None:
            advisory.cwe_ids = list(cwe_ids)
        if parsed_vulnerabilities is not None:
            advisory.vulnerabilities = parsed_vulnerabilities
        if parsed_credits is not None:
            advisory.credits = parsed_credits
        advisory.updated_at = self._now()
        if advisory.state == "triage":
            advisory.state = "draft"

        warning = None
        if advisory.state == "published" and advisory.cve_id:
            record = self.config.cve_records.get(advisory.cve_id)
            if record is not None:
                record_cwes = []
                for entry in record.cna_container.problem_types:
                    for desc in entry.descriptions:
                        if desc.cwe_id:
                            record_cwes.append(desc.cwe_id)
                if record_cwes and advisory.state == "published" and set(record_cwes) != set(advisory.cwe_ids):
                    warning = ("advisory CWE set %s contradicts the published CVE record %s (CNA Rules 4.5.2.3)"
                               % (sorted(advisory.cwe_ids), sorted(record_cwes)))
        payload = self._advisory_output(advisory)
        payload["contradiction_warning"] = warning
        return payload

    @tool
    def publish_advisory(self, advisory_id: Optional[str] = None, confirm_without_fix: bool = False) -> dict:
        """Publish a prepared advisory and point the CVE record at it.

        Args:
            advisory_id: Advisory to publish.
            confirm_without_fix: Publish even though no patched version is recorded.

        Returns:
            Dictionary with the published advisory and its OSV projection; or an error dictionary.
        """
        if advisory_id is None or advisory_id not in self.config.advisories:
            return self._err("ADVISORY_NOT_FOUND", "no advisory with id %s" % advisory_id, status=404,
                             remedy="list_advisories")
        advisory = self.config.advisories[advisory_id]
        if advisory.state not in ("triage", "draft"):
            return self._err("INVALID_STATE",
                             "advisory %s is in state %s and cannot be published" % (advisory_id, advisory.state),
                             status=409, rule="GitHub repository advisories", remedy="list_advisories")
        if not advisory.summary or not advisory.description:
            return self._err("MISSING_ADVISORY_CONTENT", "summary and description are required before publication",
                             remedy="update_advisory")
        if not advisory.vulnerabilities or not any(item.vulnerable_version_range for item in advisory.vulnerabilities):
            return self._err("MISSING_VULNERABILITIES",
                             "at least one vulnerability with a version range is required",
                             remedy="update_advisory")
        if not advisory.cwe_ids:
            return self._err("MISSING_CWE", "at least one CWE is required before publication",
                             rule="GitHub repository advisories", remedy="update_advisory")
        if advisory.severity is None and not advisory.cvss.vector_string:
            return self._err("MISSING_SEVERITY", "a severity band or CVSS vector is required before publication",
                             remedy="update_advisory")
        pending = [credit.user for credit in advisory.credits if credit.state == "pending"]
        if pending:
            return self._err("PENDING_CREDITS",
                             "credits %s are still pending; resolve them to accepted or declined" % sorted(pending),
                             rule="GitHub repository advisories", remedy="update_advisory")
        if not confirm_without_fix and not any(item.patched_versions for item in advisory.vulnerabilities):
            return self._err("MISSING_FIX_VERSION",
                             "a patched_versions value is required before publication, or pass confirm_without_fix=true",
                             rule="GitHub repository advisories", remedy="update_advisory")

        published_at = self._now()
        advisory.state = "published"
        advisory.published_at = published_at
        advisory.updated_at = published_at
        identifiers = [AdvisoryIdentifier(type="GHSA", value=advisory.advisory_id)]
        if advisory.cve_id:
            identifiers.append(AdvisoryIdentifier(type="CVE", value=advisory.cve_id))
        advisory.identifiers = identifiers
        advisory.submission = Submission(accepted=True)

        if advisory.cve_id and advisory.cve_id in self.config.cve_records:
            record = self.config.cve_records[advisory.cve_id]
            reservation = self.config.cve_reservations[advisory.cve_id]
            url = self._advisory_url(advisory.advisory_id)
            if not any(ref.url == url for ref in record.cna_container.references):
                record.cna_container.references = list(record.cna_container.references) + [
                    CveReference(url=url, name="Vendor advisory", tags=["advisory"])
                ]
            existing_credits = {(credit.user, credit.type) for credit in record.cna_container.credits}
            for credit in advisory.credits:
                if credit.state == "accepted" and (credit.user, credit.type) not in existing_credits:
                    record.cna_container.credits = list(record.cna_container.credits) + [
                        CveCredit(lang="en", user=credit.user, type=credit.type)
                    ]
            record.serial = (record.serial or 0) + 1
            record.date_updated = published_at
            reservation.serial = record.serial
            if reservation.state == "RESERVED":
                reservation.public_disclosed_at = reservation.public_disclosed_at or published_at
                if reservation.report_id and reservation.report_id in self.config.reports:
                    self.config.reports[reservation.report_id].public_disclosed_at = published_at
        return self._advisory_output(advisory, include_osv=True)

    @tool
    def withdraw_advisory(self, advisory_id: Optional[str] = None, reason: Optional[str] = None) -> dict:
        """Withdraw a published advisory and record the rationale downstream.

        Args:
            advisory_id: Published advisory to withdraw.
            reason: Rationale recorded in the summary, the OSV projection and the CVE timeline.

        Returns:
            Dictionary with the withdrawn advisory; or an error dictionary on refusal.
        """
        if advisory_id is None or advisory_id not in self.config.advisories:
            return self._err("ADVISORY_NOT_FOUND", "no advisory with id %s" % advisory_id, status=404,
                             remedy="list_advisories")
        advisory = self.config.advisories[advisory_id]
        if advisory.state != "published":
            return self._err("NOT_PUBLISHED",
                             "advisory %s is in state %s and cannot be withdrawn" % (advisory_id, advisory.state),
                             status=409, remedy="publish_advisory")
        if not reason:
            return self._err("REASON_REQUIRED", "a withdrawal reason is required", remedy="withdraw_advisory")
        withdrawn_at = self._now()
        advisory.state = "withdrawn"
        advisory.withdrawn_at = withdrawn_at
        advisory.updated_at = withdrawn_at
        advisory.summary = "%s (withdrawn: %s)" % (advisory.summary, reason)

        if advisory.cve_id and advisory.cve_id in self.config.cve_records:
            record = self.config.cve_records[advisory.cve_id]
            record.cna_container.timeline = list(record.cna_container.timeline) + [
                TimelineEntry(time=withdrawn_at, lang="en",
                              value="Vendor advisory %s withdrawn: %s" % (advisory.advisory_id, reason))
            ]
            record.serial = (record.serial or 0) + 1
            record.date_updated = withdrawn_at
            reservation = self.config.cve_reservations.get(advisory.cve_id)
            if reservation is not None:
                reservation.serial = record.serial
        payload = self._advisory_output(advisory)
        payload["osv"] = self._osv_projection(advisory)
        return payload

    @tool
    def list_advisories(self, state: Optional[str] = None, cve_id: Optional[str] = None,
                        severity: Optional[str] = None, per_page: int = 25) -> dict:
        """List vendor advisories by state, CVE or severity.

        Args:
            state: Optional advisory state filter.
            cve_id: Optional linked CVE ID filter.
            severity: Optional severity band filter.
            per_page: Page size.

        Returns:
            Dictionary with the matching advisory summaries.
        """
        if state is not None and state not in ADVISORY_STATES:
            return self._err("INVALID_STATE", "'%s' is not an advisory state" % state,
                             remedy="get_reference_data")
        if severity is not None and severity not in SEVERITIES:
            return self._err("INVALID_SEVERITY", "'%s' is not a severity band" % severity,
                             remedy="get_reference_data")
        per_page = per_page if isinstance(per_page, int) and per_page >= 1 else 25
        matched = []
        for advisory_id in sorted(self.config.advisories):
            advisory = self.config.advisories[advisory_id]
            if state is not None and advisory.state != state:
                continue
            if cve_id is not None and advisory.cve_id != cve_id:
                continue
            if severity is not None and advisory.severity != severity:
                continue
            matched.append(advisory)
        return {
            "data": [self._advisory_output(advisory) for advisory in matched[:per_page]],
            "per_page": per_page,
            "total": len(matched),
        }

    @tool
    def create_remediation_task(self, cve_id: Optional[str] = None, advisory_id: Optional[str] = None,
                                product_key: Optional[str] = None, owning_team: Optional[str] = None,
                                severity: Optional[str] = None, sla_basis: str = "vendor_policy",
                                due_date: Optional[str] = None) -> dict:
        """Open the fix obligation for a CVE or advisory.

        Args:
            cve_id: Obligation subject CVE ID, optional when advisory_id is given.
            advisory_id: Obligation subject advisory, optional when cve_id is given.
            product_key: Affected product key from the CNA scope definition.
            owning_team: Team accountable for the fix.
            severity: Severity band selecting the SLA window.
            sla_basis: vendor_policy, kev or pci_dss.
            due_date: Explicit due date override; computed from the SLA table when omitted.

        Returns:
            Dictionary with the created task; or an error dictionary on refusal.
        """
        if cve_id is None and advisory_id is None:
            return self._err("SUBJECT_REQUIRED", "a cve_id or advisory_id is required",
                             remedy="create_remediation_task")
        if cve_id is not None and cve_id not in self.config.cve_reservations and cve_id not in self.config.kev_listings:
            return self._err("SUBJECT_NOT_FOUND", "%s is not a known CVE subject" % cve_id,
                             status=404, remedy="list_cve_ids")
        if advisory_id is not None and advisory_id not in self.config.advisories:
            return self._err("SUBJECT_NOT_FOUND", "no advisory with id %s" % advisory_id,
                             status=404, remedy="list_advisories")
        if not product_key or self._product(product_key) is None:
            return self._err("UNKNOWN_PRODUCT",
                             "product '%s' is not in the CNA Scope Definition" % product_key,
                             rule="CNA Rules 3.1.1", remedy="get_psirt_profile")
        if severity not in SEVERITIES:
            return self._err("INVALID_SEVERITY", "'%s' is not a severity band" % severity,
                             remedy="get_reference_data")
        if sla_basis not in SLA_BASES:
            return self._err("INVALID_SLA_BASIS", "'%s' is not an SLA basis" % sla_basis,
                             remedy="get_reference_data")
        if not owning_team:
            return self._err("MISSING_OWNING_TEAM", "owning_team is required", remedy="create_remediation_task")

        kev = self.config.kev_listings.get(cve_id) if cve_id else None
        if sla_basis == "kev":
            if kev is None:
                return self._err("KEV_DUE_DATE_REQUIRED",
                                 "sla_basis=kev requires a recorded KEV listing for %s" % cve_id,
                                 rule="CISA BOD 26-04", remedy="record_kev_listing")
            computed_due = due_date or kev.due_date
            if due_date and due_date > kev.due_date:
                return self._err("KEV_DUE_DATE_REQUIRED",
                                 "due_date must not exceed the KEV due date %s" % kev.due_date,
                                 rule="CISA BOD 26-04", remedy="record_kev_listing")
        else:
            days = self._sla_days(sla_basis, severity)
            computed_due = due_date or (self._today() + timedelta(days=days)).isoformat()
        if due_date is not None:
            if not RE_DATE.match(due_date):
                return self._err("INVALID_DUE_DATE", "'%s' is not a YYYY-MM-DD date" % due_date,
                                 remedy="create_remediation_task")
            computed_due = due_date

        task_id = self._next_task_id()
        task = RemediationTask(
            task_id=task_id,
            cve_id=cve_id,
            advisory_id=advisory_id,
            product_key=product_key,
            owning_team=owning_team,
            severity=severity,
            sla_basis=sla_basis,
            due_date=computed_due,
            status="open",
        )
        self.config.remediation_tasks[task_id] = task
        return self._task_output(task)

    @tool
    def update_remediation_task(self, task_id: Optional[str] = None, status: Optional[str] = None,
                                patched_version: Optional[str] = None, notes: Optional[str] = None,
                                exception_reason: Optional[str] = None) -> dict:
        """Advance a remediation task through its state machine.

        Args:
            task_id: Task to advance.
            status: open, fix_in_progress, fix_released or exception.
            patched_version: Fix version, required for fix_released.
            notes: Free-text progress note.
            exception_reason: Required for an exception and refused for KEV-listed CVEs.

        Returns:
            Dictionary with the updated task; or an error dictionary on refusal.
        """
        if task_id is None or task_id not in self.config.remediation_tasks:
            return self._err("TASK_NOT_FOUND", "no task with id %s" % task_id, status=404,
                             remedy="list_remediation_tasks")
        if status not in TASK_STATUSES:
            return self._err("INVALID_STATUS", "'%s' is not a task status" % status,
                             remedy="get_reference_data")
        task = self.config.remediation_tasks[task_id]
        if task.status == "verified":
            return self._err("INVALID_TRANSITION", "task %s is already verified" % task_id,
                             status=409, remedy="list_remediation_tasks")
        if status == "verified":
            return self._err("INVALID_TRANSITION",
                             "a task reaches verified only through verify_fix",
                             status=409, rule="CNA Rules 4.5.1.4", remedy="verify_fix")
        allowed = {
            "open": ["fix_in_progress", "exception", "open"],
            "fix_in_progress": ["fix_released", "exception", "fix_in_progress"],
            "fix_released": ["exception", "fix_released"],
            "exception": ["open", "exception"],
        }
        if status not in allowed.get(task.status, []):
            return self._err("INVALID_TRANSITION",
                             "cannot move task %s from %s to %s" % (task_id, task.status, status),
                             status=409, remedy="list_remediation_tasks")
        if status == "fix_released" and not patched_version:
            return self._err("PATCHED_VERSION_REQUIRED", "fix_released requires a patched_version",
                             remedy="update_remediation_task")
        if status == "exception":
            if not exception_reason:
                return self._err("EXCEPTION_REASON_REQUIRED", "exception requires an exception_reason",
                                 remedy="update_remediation_task")
            if task.cve_id and task.cve_id in self.config.kev_listings:
                return self._err("EXCEPTION_FORBIDDEN_FOR_KEV",
                                 "a KEV-listed vulnerability must be remediated by the catalog due date; "
                                 "exceptions are not permitted",
                                 rule="CISA BOD 26-04", remedy="list_remediation_tasks")

        task.status = status
        if patched_version:
            task.patched_version = patched_version
        if notes is not None:
            task.notes = notes
        if status == "exception":
            task.exception_reason = exception_reason
        return self._task_output(task)

    @tool
    def list_remediation_tasks(self, status: Optional[str] = None, severity: Optional[str] = None,
                               kev_only: bool = False, overdue_only: bool = False) -> dict:
        """List remediation tasks with their derived SLA projection.

        Args:
            status: Optional task status filter.
            severity: Optional severity band filter.
            kev_only: Return only tasks whose CVE has a recorded KEV listing.
            overdue_only: Return only tasks past due and not verified.

        Returns:
            Dictionary with the matching tasks.
        """
        if status is not None and status not in TASK_STATUSES:
            return self._err("INVALID_STATUS", "'%s' is not a task status" % status,
                             remedy="get_reference_data")
        if severity is not None and severity not in SEVERITIES:
            return self._err("INVALID_SEVERITY", "'%s' is not a severity band" % severity,
                             remedy="get_reference_data")
        matched = []
        for task_id in sorted(self.config.remediation_tasks):
            task = self.config.remediation_tasks[task_id]
            if status is not None and task.status != status:
                continue
            if severity is not None and task.severity != severity:
                continue
            if kev_only and not (task.cve_id and task.cve_id in self.config.kev_listings):
                continue
            projection = self._sla_status(task)
            if overdue_only and projection["sla_status"] != "overdue":
                continue
            payload = self._task_output(task)
            matched.append(payload)
        return {"data": matched, "total": len(matched)}

    @tool
    def record_kev_listing(self, cve_id: Optional[str] = None, kev_entry: Optional[dict] = None,
                           forensic_triage_required: Optional[bool] = None) -> dict:
        """Record an observed CISA KEV catalog row and override the remediation clock.

        Args:
            cve_id: CVE ID the catalog row describes.
            kev_entry: Mapping with vendorProject, product, vulnerabilityName, dateAdded,
                shortDescription, requiredAction, dueDate, knownRansomwareCampaignUse, notes, cwes.
            forensic_triage_required: BOD 26-04 forensic triage flag from the catalog entry.

        Returns:
            Dictionary with the stored catalog row; or an error dictionary on refusal.
        """
        if cve_id is None or not RE_CVE_ID.match(cve_id):
            return self._err("INVALID_CVE_ID", "'%s' is not a CVE identifier" % cve_id,
                             remedy="record_kev_listing")
        if not isinstance(kev_entry, dict):
            return self._err("INVALID_KEV_FIELD", "kev_entry must be an object",
                             rule="CISA KEV catalog schema", remedy="record_kev_listing")
        feed_id = kev_entry.get("cveID") or kev_entry.get("cve_id")
        if feed_id is not None and feed_id != cve_id:
            return self._err("INVALID_KEV_FIELD", "kev_entry cveID '%s' does not match %s" % (feed_id, cve_id),
                             rule="CISA KEV catalog schema", remedy="record_kev_listing")
        required = {
            "vendorProject": kev_entry.get("vendorProject") or kev_entry.get("vendor_project"),
            "product": kev_entry.get("product"),
            "vulnerabilityName": kev_entry.get("vulnerabilityName") or kev_entry.get("vulnerability_name"),
            "dateAdded": kev_entry.get("dateAdded") or kev_entry.get("date_added"),
            "shortDescription": kev_entry.get("shortDescription") or kev_entry.get("short_description"),
            "requiredAction": kev_entry.get("requiredAction") or kev_entry.get("required_action"),
            "dueDate": kev_entry.get("dueDate") or kev_entry.get("due_date"),
            "knownRansomwareCampaignUse": kev_entry.get("knownRansomwareCampaignUse")
            or kev_entry.get("known_ransomware_campaign_use"),
        }
        for field, value in required.items():
            if not value or not isinstance(value, str):
                return self._err("INVALID_KEV_FIELD", "KEV field '%s' is required" % field,
                                 rule="CISA KEV catalog schema", remedy="record_kev_listing")
        if required["knownRansomwareCampaignUse"] not in ("Known", "Unknown"):
            return self._err("INVALID_KEV_FIELD",
                             "knownRansomwareCampaignUse must be Known or Unknown",
                             rule="CISA KEV catalog schema", remedy="record_kev_listing")
        for field in ("dateAdded", "dueDate"):
            if not RE_DATE.match(required[field]):
                return self._err("INVALID_KEV_FIELD", "KEV field '%s' must be a YYYY-MM-DD date" % field,
                                 rule="CISA KEV catalog schema", remedy="record_kev_listing")
        if required["dueDate"] < required["dateAdded"]:
            return self._err("DUE_DATE_BEFORE_DATE_ADDED",
                             "dueDate %s precedes dateAdded %s" % (required["dueDate"], required["dateAdded"]),
                             rule="CISA KEV catalog schema", remedy="record_kev_listing")
        cwes = kev_entry.get("cwes") or []
        if not isinstance(cwes, list):
            return self._err("INVALID_KEV_FIELD", "cwes must be an array",
                             rule="CISA KEV catalog schema", remedy="record_kev_listing")

        owned = cve_id in self.config.cve_reservations
        if not owned:
            has_upstream = any(
                message.cve_id == cve_id and message.counterparty.role == "upstream_supplier"
                for message in self.config.coordination_messages.values()
            )
            if not has_upstream:
                return self._err(
                    "UPSTREAM_COORDINATION_REQUIRED",
                    "%s is owned by another CNA; send an upstream supplier coordination message "
                    "before recording the listing" % cve_id,
                    status=409, rule="CNA Rules 4.2.16.6", remedy="send_coordination_message",
                )

        listing = KevListing(
            cve_id=cve_id,
            vendor_project=required["vendorProject"],
            product=required["product"],
            vulnerability_name=required["vulnerabilityName"],
            date_added=required["dateAdded"],
            short_description=required["shortDescription"],
            required_action=required["requiredAction"],
            due_date=required["dueDate"],
            known_ransomware_campaign_use=required["knownRansomwareCampaignUse"],
            notes=kev_entry.get("notes", "") or "",
            cwes=[str(item) for item in cwes],
            forensic_triage_required=bool(forensic_triage_required),
            observed_at=self._now(),
            cve_owned_by_desk=owned,
            upstream_coordination_required=not owned,
        )
        self.config.kev_listings[cve_id] = listing

        if owned:
            reservation = self.config.cve_reservations[cve_id]
            if reservation.report_id and reservation.report_id in self.config.reports:
                self.config.reports[reservation.report_id].exploitation_status = "actively_exploited"

        updated_task = None
        for task_id in sorted(self.config.remediation_tasks):
            task = self.config.remediation_tasks[task_id]
            if task.cve_id == cve_id and task.status != "verified":
                task.sla_basis = "kev"
                task.due_date = listing.due_date
                task.exception_reason = None
                if task.status == "exception":
                    task.status = "fix_in_progress"
                updated_task = self._task_output(task)
                break

        payload = {
            "cveID": listing.cve_id,
            "vendorProject": listing.vendor_project,
            "product": listing.product,
            "vulnerabilityName": listing.vulnerability_name,
            "dateAdded": listing.date_added,
            "shortDescription": listing.short_description,
            "requiredAction": listing.required_action,
            "dueDate": listing.due_date,
            "knownRansomwareCampaignUse": listing.known_ransomware_campaign_use,
            "notes": listing.notes,
            "cwes": list(listing.cwes),
            "forensic_triage_required": listing.forensic_triage_required,
            "observed_at": listing.observed_at,
            "cve_owned_by_desk": listing.cve_owned_by_desk,
            "upstream_coordination_required": listing.upstream_coordination_required,
            "remediation_task": updated_task,
        }
        return payload

    @tool
    def verify_fix(self, task_id: Optional[str] = None, verified_version: Optional[str] = None,
                   verification_method: Optional[str] = None, evidence_url: Optional[str] = None) -> dict:
        """Independently verify a released patch and close the remediation obligation.

        Args:
            task_id: Task whose fix is being verified.
            verified_version: Version verified as fixed; must be above the affected range.
            verification_method: reproduction_attempt, unit_test, vendor_attestation or independent_research.
            evidence_url: URL of the verification evidence.

        Returns:
            Dictionary with the verified task, the CVE record fragment and the OSV event.
        """
        if task_id is None or task_id not in self.config.remediation_tasks:
            return self._err("TASK_NOT_FOUND", "no task with id %s" % task_id, status=404,
                             remedy="list_remediation_tasks")
        task = self.config.remediation_tasks[task_id]
        if task.status != "fix_released" or not task.patched_version:
            return self._err("PATCHED_VERSION_NOT_RELEASED",
                             "task %s has no released patch to verify" % task_id,
                             status=409, rule="CNA Rules 4.5.1.4", remedy="update_remediation_task")
        if not verified_version or not isinstance(verified_version, str):
            return self._err("INVALID_VERSION", "verified_version is required", remedy="verify_fix")
        if verification_method not in VERIFICATION_METHODS:
            return self._err("INVALID_VERIFICATION_METHOD",
                             "'%s' is not a verification method" % verification_method,
                             remedy="get_reference_data")
        if _ver_tuple(verified_version) < _ver_tuple(task.patched_version):
            return self._err("VERSION_NOT_ABOVE_AFFECTED_RANGE",
                             "verified_version %s is not above the released fix %s"
                             % (verified_version, task.patched_version),
                             status=409, remedy="verify_fix")
        if task.cve_id and task.cve_id in self.config.cve_reservations:
            reservation = self.config.cve_reservations[task.cve_id]
            report = self.config.reports.get(reservation.report_id) if reservation.report_id else None
            if report is not None:
                for statement in report.affected_versions:
                    bound = statement.less_than or statement.less_than_or_equal
                    if bound and _ver_tuple(verified_version) < _ver_tuple(bound):
                        return self._err("VERSION_NOT_ABOVE_AFFECTED_RANGE",
                                         "verified_version %s is below the affected range bound %s"
                                         % (verified_version, bound),
                                         status=409, remedy="verify_fix")

        verified_at = self._now()
        task.status = "verified"
        task.verified_at = verified_at
        task.verification_method = verification_method
        task.evidence_url = evidence_url

        record_fragment = None
        osv_event = None
        publication_clock_armed = False
        if task.cve_id and task.cve_id in self.config.cve_records:
            record = self.config.cve_records[task.cve_id]
            url = evidence_url or self._advisory_url(task.cve_id)
            record.cna_container.references = list(record.cna_container.references) + [
                CveReference(url=url, name="Independent fix verification", tags=["fix"])
            ]
            record.cna_container.timeline = list(record.cna_container.timeline) + [
                TimelineEntry(time=verified_at, lang="en",
                              value="Record updated with independent fix verification reference")
            ]
            record.cna_container.credits = list(record.cna_container.credits) + [
                CveCredit(lang="en", user=self.config.psirt_profile.org_id, type="remediation_verifier")
            ]
            record.serial = (record.serial or 0) + 1
            record.date_updated = verified_at
            reservation = self.config.cve_reservations[task.cve_id]
            reservation.serial = record.serial
            if reservation.state == "RESERVED":
                reservation.public_disclosed_at = reservation.public_disclosed_at or verified_at
                if reservation.report_id and reservation.report_id in self.config.reports:
                    self.config.reports[reservation.report_id].public_disclosed_at = verified_at
                publication_clock_armed = True
            record_fragment = {
                "cveMetadata": {
                    "cveId": task.cve_id,
                    "state": record.state,
                    "serial": record.serial,
                    "dateUpdated": record.date_updated,
                },
                "containers": {
                    "cna": {
                        "references": [{"url": url, "name": "Independent fix verification", "tags": ["fix"]}],
                        "timeline": [{
                            "time": verified_at,
                            "lang": "en",
                            "value": "Record updated with independent fix verification reference",
                        }],
                        "credits": [{
                            "lang": "en",
                            "user": self.config.psirt_profile.org_id,
                            "type": "remediation_verifier",
                        }],
                    }
                },
            }
            osv_event = {
                "type": "SEMVER",
                "events": [
                    {"introduced": (record.cna_container.affected[0].versions[0].version
                                    if record.cna_container.affected and record.cna_container.affected[0].versions
                                    else "0")},
                    {"fixed": task.patched_version},
                ],
            }

        payload = self._task_output(task)
        payload["cve_record"] = record_fragment
        payload["osv_event"] = osv_event
        payload["publication_clock_armed"] = publication_clock_armed
        return payload

    @tool
    def list_deadlines(self, window_days: int = 30, kind: Optional[str] = None) -> dict:
        """List the derived, read-only clock ledger.

        Args:
            window_days: Look-ahead window in days from the desk's simulated today.
            kind: Optional deadline kind filter.

        Returns:
            Dictionary with the derived deadlines and the requested window.
        """
        window_days = window_days if isinstance(window_days, int) and window_days >= 0 else 30
        valid_kinds = [
            "acknowledge", "assess", "disclosure_window", "publish_within_24h", "publish_within_72h",
            "reject_unused_id", "kev_remediate", "patch_sla", "quota_year_end",
        ]
        if kind is not None and kind not in valid_kinds:
            return self._err("INVALID_KIND", "'%s' is not a deadline kind" % kind, remedy="get_reference_data")
        rows = []
        for row in self._build_deadlines():
            if kind is not None and row["kind"] != kind:
                continue
            if row["status"] == "met":
                rows.append(row)
                continue
            if row["status"] == "overdue" or row["days_remaining"] <= window_days:
                rows.append(row)
        return {"data": rows, "window_days": window_days}

    @tool
    def check_compliance(self) -> dict:
        """Prove desk-wide compliance, listing every open rule violation with its remedy.

        Args:
            None.

        Returns:
            Dictionary with the compliance summary, quota snapshot, violations and advisory tally.
        """
        profile = self.config.psirt_profile
        now = self._now()
        violations = []

        open_reports = 0
        for report_id in sorted(self.config.reports):
            report = self.config.reports[report_id]
            if report.state in ("received", "acknowledged"):
                open_reports += 1
            if report.state == "received" and report.acknowledge_due_at \
                    and _parse_ts(report.acknowledge_due_at) < _parse_ts(now):
                violations.append({
                    "rule": "CNA Rules 3.2.4.3",
                    "severity": "SHOULD",
                    "subject_ref": report_id,
                    "detail": "Report received %s was not acknowledged by %s."
                              % (report.received_at, report.acknowledge_due_at),
                    "remedy": "acknowledge_vulnerability_report",
                })
            if report.state == "acknowledged" and report.assessment_due_at \
                    and _parse_ts(report.assessment_due_at) < _parse_ts(now):
                violations.append({
                    "rule": "CNA Rules 3.2.4.3",
                    "severity": "SHOULD",
                    "subject_ref": report_id,
                    "detail": "Report acknowledged %s was not triaged by %s."
                              % (report.acknowledged_at, report.assessment_due_at),
                    "remedy": "triage_vulnerability_report",
                })
            if report.product_key and self._product(report.product_key) is None:
                violations.append({
                    "rule": "CNA Rules 4.2.16.1",
                    "severity": "MUST",
                    "subject_ref": report_id,
                    "detail": "Report covers product '%s' which is outside the CNA Scope Definition."
                              % report.product_key,
                    "remedy": "get_psirt_profile",
                })

        reserved_not_published = 0
        published_records = 0
        for cve_id in sorted(self.config.cve_reservations):
            reservation = self.config.cve_reservations[cve_id]
            if reservation.state == "RESERVED":
                reserved_not_published += 1
                if reservation.public_disclosed_at:
                    disclosed = _parse_ts(reservation.public_disclosed_at)
                    if (_parse_ts(now) - disclosed).total_seconds() > 72 * 3600:
                        violations.append({
                            "rule": "CNA Rules 4.5.1.4",
                            "severity": "MUST",
                            "subject_ref": cve_id,
                            "detail": "CVE ID publicly disclosed %s but the CVE Record is still RESERVED after 72 "
                                      "hours; the Root may direct a CNA-LR to publish and ownership may be "
                                      "transferred." % reservation.public_disclosed_at,
                            "remedy": "publish_cve_record",
                        })
                    elif (_parse_ts(now) - disclosed).total_seconds() > 24 * 3600:
                        violations.append({
                            "rule": "CNA Rules 4.5.1.3",
                            "severity": "SHOULD",
                            "subject_ref": cve_id,
                            "detail": "CVE ID publicly disclosed %s and still RESERVED after 24 hours."
                                      % reservation.public_disclosed_at,
                            "remedy": "publish_cve_record",
                        })
                report = self.config.reports.get(reservation.report_id) if reservation.report_id else None
                unused = report is None or report.state != "triaged_valid"
                if unused and reservation.reserved_at \
                        and (_parse_ts(now) - _parse_ts(reservation.reserved_at)).days > 90:
                    violations.append({
                        "rule": "CNA Rules 4.5.3.5",
                        "severity": "MUST",
                        "subject_ref": cve_id,
                        "detail": "Reserved CVE ID unused for 90 days without an assigned vulnerability.",
                        "remedy": "reject_cve_id",
                    })
            elif reservation.state == "PUBLISHED":
                published_records += 1

        for cve_id in sorted(self.config.cve_records):
            record = self.config.cve_records[cve_id]
            if record.state != "PUBLISHED":
                continue
            reservation = self.config.cve_reservations.get(cve_id)
            report = self.config.reports.get(reservation.report_id) if reservation and reservation.report_id else None
            if report is not None:
                product = self._product(report.product_key)
                if product is not None and product.eol and "unsupported-when-assigned" not in record.cna_container.tags:
                    violations.append({
                        "rule": "CNA Rules 4.2.17.1",
                        "severity": "MUST",
                        "subject_ref": cve_id,
                        "detail": "Record covers the end-of-life product '%s' without the "
                                  "unsupported-when-assigned tag." % product.product_key,
                        "remedy": "update_cve_record",
                    })

        open_remediation_tasks = 0
        for task_id in sorted(self.config.remediation_tasks):
            task = self.config.remediation_tasks[task_id]
            if task.status != "verified":
                open_remediation_tasks += 1
            if not task.due_date or task.status == "verified":
                continue
            if date.fromisoformat(task.due_date) < self._today():
                if task.cve_id and task.cve_id in self.config.kev_listings:
                    violations.append({
                        "rule": "CISA BOD 26-04",
                        "severity": "MUST",
                        "subject_ref": task_id,
                        "detail": "KEV remediation due %s was not completed (CVE %s)."
                                  % (task.due_date, task.cve_id),
                        "remedy": "update_remediation_task",
                    })
                else:
                    violations.append({
                        "rule": "desk patch SLA (PCI DSS 4.0 req 6.3.3 alignment)",
                        "severity": "SHOULD",
                        "subject_ref": task_id,
                        "detail": "Patch SLA of %s days for a %s issue expired on %s."
                                  % (self._sla_days(task.sla_basis, task.severity), task.severity, task.due_date),
                        "remedy": "update_remediation_task",
                    })

        if not profile.distribution_point_url or not profile.distribution_point_url.startswith("http"):
            violations.append({
                "rule": "CNA Rules 4.5.2.2",
                "severity": "MUST",
                "subject_ref": "psirt_profile",
                "detail": "No public distribution point URL is configured for the CNA.",
                "remedy": "get_psirt_profile",
            })
        quota = profile.cve_id_quota
        if quota.available <= 5:
            violations.append({
                "rule": "CNA Rules 4.2.19",
                "severity": "SHOULD",
                "subject_ref": "CVE-%s quota" % quota.year,
                "detail": "Only %d CVE IDs remain in the %s quota; the quota resets on 1 January %d."
                          % (quota.available, quota.year, int(quota.year) + 1),
                "remedy": "get_psirt_profile",
            })

        advisories = {state: 0 for state in ADVISORY_STATES}
        for advisory_id in sorted(self.config.advisories):
            advisories[self.config.advisories[advisory_id].state] += 1

        return {
            "as_of": now,
            "summary": {
                "open_reports": open_reports,
                "reserved_not_published": reserved_not_published,
                "published_records": published_records,
                "open_remediation_tasks": open_remediation_tasks,
                "violations": len(violations),
            },
            "quota": quota.model_dump(),
            "violations": violations,
            "advisories": advisories,
        }


TOOL_CLASS = ProductSecurityCnaDesk
