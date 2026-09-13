"""Journal Production & Rights Tracker (JPRT).

Production system of record for a single accepted journal article: the article
ledger (versions, reproduced items, rights clearances) alongside the counterparty
ledger (production-editor proof queries and rights-holder permissions responses),
with a dated inventory keyed to the proof-correction deadline and the permissions
response window, plus Crossref/CrossMark publication and update registration.
"""

import hashlib
import re
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool


# ---------------------------------------------------------------------------
# pure helpers
# ---------------------------------------------------------------------------

def _parse_dt(value: str) -> datetime:
    """Parse an ISO-8601 date or datetime into an aware UTC datetime."""
    text = str(value).strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    parsed = datetime.fromisoformat(text)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _iso_dt(moment: datetime) -> str:
    """Render an aware datetime as an ISO-8601 UTC string with a Z suffix."""
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _iso_date(value: str) -> str:
    """Render an ISO-8601 date/datetime string as YYYY-MM-DD."""
    return _parse_dt(value).strftime("%Y-%m-%d")


def _add_hours(value: str, hours: int) -> str:
    """Add whole hours to an ISO-8601 timestamp."""
    return _iso_dt(_parse_dt(value) + timedelta(hours=hours))


def _add_days(value: str, days: int) -> str:
    """Add whole days to an ISO-8601 date and return YYYY-MM-DD."""
    return (_parse_dt(value) + timedelta(days=days)).strftime("%Y-%m-%d")


def _days_remaining(due: str, now: str) -> int:
    """Whole days between now and due (truncated towards zero, negative if past)."""
    return int((_parse_dt(due) - _parse_dt(now)).total_seconds() / 86400)


def _is_iso(value: str) -> bool:
    """Whether the value parses as an ISO-8601 date/datetime."""
    try:
        _parse_dt(value)
        return True
    except Exception:
        return False


def _date_parts(value: str) -> List[List[int]]:
    """Render a partial date in the Crossref ``date-parts`` shape."""
    moment = _parse_dt(value)
    return [[moment.year, moment.month, moment.day]]


def _timestamp_ms(value: str) -> int:
    """Crossref-style millisecond timestamp for an ISO-8601 instant."""
    return int(_parse_dt(value).timestamp() * 1000)


# ---------------------------------------------------------------------------
# value objects
# ---------------------------------------------------------------------------

class CorrespondingAuthor(BaseModel):
    """The corresponding author, the only party allowed to return proofs."""

    family: str = Field(default="", description="Family name")
    given: str = Field(default="", description="Given name")
    email: str = Field(default="", description="Email address")
    orcid: Optional[str] = Field(default=None, description="ORCID identifier URL")

    def display_name(self) -> str:
        """Human-readable name of the corresponding author."""
        return "{} {}".format(self.given, self.family).strip()


class ProductionEditor(BaseModel):
    """The counterparty production editor who raises proof queries."""

    name: str = Field(default="", description="Display name")
    organisation: str = Field(default="", description="Organisation name")
    email: str = Field(default="", description="Email address")


class Requestor(BaseModel):
    """The counterparty that raised a permissions request."""

    name: str = Field(default="", description="Display name")
    role: str = Field(default="production_editor", description="Role")
    organisation: str = Field(default="", description="Organisation name")
    email: str = Field(default="", description="Email address")


class SourceWork(BaseModel):
    """The prior work a reproduced item was taken from."""

    title: str = Field(default="", description="Title of the source work")
    doi: Optional[str] = Field(default=None, description="DOI of the source work")
    isbn_issn: Optional[str] = Field(default=None, description="ISBN or ISSN of the source work")
    publication: Optional[str] = Field(default=None, description="Publication in which it appeared")
    publisher: Optional[str] = Field(default=None, description="Publisher of the source work")
    year: Optional[int] = Field(default=None, ge=1000, le=9999, description="Publication year")
    volume: Optional[str] = Field(default=None, description="Volume")
    pages: Optional[str] = Field(default=None, description="Page range")
    archive_image_id: Optional[str] = Field(default=None, description="Archive image id when sourced from the archive")


class SourcePublication(BaseModel):
    """The publication a permissions request refers back to."""

    title: str = Field(default="", description="Publication title")
    publication_type: str = Field(default="journal", description="journal or book")
    isbn_issn: Optional[str] = Field(default=None, description="ISBN or ISSN")
    doi: Optional[str] = Field(default=None, description="DOI")
    year: Optional[int] = Field(default=None, ge=1000, le=9999, description="Year")
    publisher: Optional[str] = Field(default=None, description="Publisher")


class GrantedTerms(BaseModel):
    """Terms a rights holder granted in a permissions response."""

    territory: Optional[str] = Field(default=None, description="Granted territory")
    format: Optional[str] = Field(default=None, description="Granted format")
    language: Optional[str] = Field(default=None, description="Granted language")
    duration: Optional[str] = Field(default=None, description="Granted duration")
    number_of_copies: Optional[int] = Field(default=None, ge=0, description="Granted number of copies")
    circulation: Optional[str] = Field(default=None, description="Granted circulation")


class ResponseDecision(BaseModel):
    """The rights holder's answer to a permissions request."""

    responded_at: str = Field(default="", description="Response datetime")
    decision: str = Field(default="", description="granted | denied | partial")
    origin: str = Field(default="counterparty", description="Who produced the answer: article | counterparty")
    granted_terms: Optional[GrantedTerms] = Field(default=None, description="Granted terms")
    exclusions: List[str] = Field(default_factory=list, description="Verbatim exclusions")
    credit_line_required: bool = Field(default=False, description="Whether a credit line is required")


class Heading(BaseModel):
    """A breadcrumb heading on an annotated resource."""

    level: int = Field(default=1, ge=1, description="Heading level")
    txt: str = Field(default="", description="Heading text")


class TargetMeta(BaseModel):
    """Annotation target metadata (Readium meta)."""

    headings: List[Heading] = Field(default_factory=list, description="Breadcrumb headings")
    page: Optional[str] = Field(default=None, description="Synthetic page or print equivalent")


class Selector(BaseModel):
    """A W3C Web Annotation selector."""

    type: str = Field(default="", description="Selector type, e.g. TextQuoteSelector")
    value: Optional[str] = Field(default=None, description="Selector value")
    prefix: Optional[str] = Field(default=None, description="Text preceding the exact quote")
    exact: Optional[str] = Field(default=None, description="Exact quoted text")
    suffix: Optional[str] = Field(default=None, description="Text following the exact quote")
    start: Optional[int] = Field(default=None, ge=0, description="Text position start")
    end: Optional[int] = Field(default=None, ge=0, description="Text position end")
    conformsTo: Optional[str] = Field(default=None, description="Fragment selector conformance URI")
    refinedBy: Optional["Selector"] = Field(default=None, description="Refining selector")


class TextualBody(BaseModel):
    """The body of an annotation (W3C TextualBody)."""

    type: str = Field(default="TextualBody", description="Body type")
    value: str = Field(default="", description="Body text")
    format: str = Field(default="text/plain", description="Body media type")
    color: Optional[str] = Field(default=None, description="Highlight colour")
    highlight: Optional[str] = Field(default=None, description="Highlight style")
    language: Optional[str] = Field(default=None, description="Language tag")
    tags: List[str] = Field(default_factory=list, description="Body tags")


class AnnotationCreator(BaseModel):
    """The agent that created an annotation."""

    id: str = Field(default="", description="Agent identifier")
    type: str = Field(default="Person", description="Person or Organization")
    name: str = Field(default="", description="Agent display name")


class AnnotationTarget(BaseModel):
    """The resource an annotation targets."""

    source: str = Field(default="", description="Resource of the proof version")
    selector: List[Selector] = Field(default_factory=list, description="At least one selector")
    meta: Optional[TargetMeta] = Field(default=None, description="Breadcrumbs and page")


class AccessCondition(BaseModel):
    """A Wellcome-shaped access condition on a digital location."""

    method: Optional[Dict[str, str]] = Field(default=None, description="Access method")
    status: Optional[Dict[str, str]] = Field(default=None, description="Access status")
    terms: Optional[str] = Field(default=None, description="Terms")
    note: Optional[str] = Field(default=None, description="Note")
    type: str = Field(default="AccessCondition", description="Access condition marker")


class DigitalLocation(BaseModel):
    """A Wellcome-shaped digital location of an archive image."""

    locationType: Optional[Dict[str, str]] = Field(default=None, description="Location type")
    url: Optional[str] = Field(default=None, description="Location URL")
    credit: Optional[str] = Field(default=None, description="Credit line")
    linkText: Optional[str] = Field(default=None, description="Link text")
    license: Optional[Dict[str, str]] = Field(default=None, description="License descriptor")
    accessConditions: List[AccessCondition] = Field(default_factory=list, description="Access conditions")
    type: str = Field(default="DigitalLocation", description="Location type marker")


class AgentRef(BaseModel):
    """A reference to an agent in an archive source work."""

    id: str = Field(default="", description="Agent id")
    label: str = Field(default="", description="Agent label")
    type: str = Field(default="Agent", description="Agent type marker")


class RoleRef(BaseModel):
    """A contributor role in an archive source work."""

    label: str = Field(default="", description="Role label")
    type: str = Field(default="Role", description="Role type marker")


class Contributor(BaseModel):
    """A contributor to an archive source work."""

    agent: AgentRef = Field(default_factory=AgentRef, description="Contributing agent")
    roles: List[RoleRef] = Field(default_factory=list, description="Roles")
    primary: bool = Field(default=False, description="Whether the contributor is primary")
    type: str = Field(default="Contributor", description="Contributor marker")


class ArchiveSource(BaseModel):
    """The work an archive image derives from."""

    id: str = Field(default="", description="Source work identifier")
    title: str = Field(default="", description="Source work title")
    contributors: List[Contributor] = Field(default_factory=list, description="Contributors")
    genres: List[Dict[str, str]] = Field(default_factory=list, description="Genres")
    subjects: List[Dict[str, str]] = Field(default_factory=list, description="Subjects")
    languages: List[Dict[str, str]] = Field(default_factory=list, description="Languages")
    type: str = Field(default="Work", description="Source type marker")


class ProofBundle(BaseModel):
    """A proof download bundle token issued by download_proof."""

    token: str = Field(default="", description="Bundle token")
    version_id: str = Field(default="", description="Proof version id")
    article_id: str = Field(default="", description="Article id")
    checksum_sha256: str = Field(default="", description="Checksum the bundle was issued for")
    issued_at: str = Field(default="", description="Issue datetime")


# ---------------------------------------------------------------------------
# reference-data row models
# ---------------------------------------------------------------------------

class UpdateType(BaseModel):
    """A CrossMark post-publication update type."""

    code: str = Field(default="", description="Update type code")
    label: str = Field(default="", description="Display label")
    severity: str = Field(default="info", description="info | warn | high | critical")
    allows_in_situ: bool = Field(default=False, description="Whether an in-situ correction is allowed")
    is_retraction_family: bool = Field(default=False, description="Whether it is a retraction-family notice")


class RightsStatement(BaseModel):
    """A rightsstatements.org vocabulary entry."""

    code: str = Field(default="", description="Rights statement code")
    label: str = Field(default="", description="Display label")
    uri: str = Field(default="", description="Canonical URI")
    category: str = Field(default="other", description="in-copyright | no-copyright | other")
    requires_credit_line: bool = Field(default=True, description="Whether a credit line is required")
    clearance_permitted: bool = Field(default=False, description="Whether reuse may be cleared on this basis")


class License(BaseModel):
    """A license vocabulary entry."""

    code: str = Field(default="", description="License code")
    uri: Optional[str] = Field(default=None, description="Canonical license URI")
    label: str = Field(default="", description="Display label")
    oa: bool = Field(default=False, description="Whether the license is open access")
    permits_redistribution: bool = Field(default=False, description="Whether redistribution is permitted")
    requires_attribution: bool = Field(default=False, description="Whether attribution is required")
    canonical_pattern_ok: bool = Field(default=False, description="Whether the URI follows the canonical pattern")


class ImageLicenseModel(BaseModel):
    """An image license model (Getty RF/RR/RM family)."""

    code: str = Field(default="", description="License model key")
    label: str = Field(default="", description="Display label")
    exclusive: bool = Field(default=False, description="Whether the model is exclusive")
    time_limited: bool = Field(default=False, description="Whether the model is time limited")
    territory_limited: bool = Field(default=False, description="Whether the model is territory limited")
    notes: str = Field(default="", description="Notes")


class VersionStage(BaseModel):
    """A JAV article version stage."""

    code: str = Field(default="", description="Stage key")
    label: str = Field(default="", description="Display label")
    is_published_stage: bool = Field(default=False, description="Whether the stage is a published stage")
    revision_suffix_allowed: bool = Field(default=True, description="Whether a revision suffix is allowed")


class PermissionTypeOfUse(BaseModel):
    """A RightsLink type-of-use entry."""

    code: str = Field(default="", description="Type of use key")
    label: str = Field(default="", description="Display label")
    default_format: str = Field(default="print_and_electronic", description="Default format")
    requires_fee: bool = Field(default=False, description="Whether a fee is typically charged")
    typical_validity: str = Field(default="life of the edition", description="Typical validity")


class ArchiveAccessCondition(BaseModel):
    """An archive access-condition status."""

    code: str = Field(default="", description="Access status code")
    label: str = Field(default="", description="Display label")
    permits_reuse: bool = Field(default=False, description="Whether reuse is permitted")
    requires_permissions_request: bool = Field(default=False, description="Whether a permissions request is required")


class RightsHolder(BaseModel):
    """An STM signatory rights holder."""

    name: str = Field(default="", description="Rights holder name")
    member: bool = Field(default=True, description="Whether the holder is a member")
    clearing_route: str = Field(default="email_permission", description="Default clearing route")
    permissions_contact: str = Field(default="", description="Permissions contact")
    notification_required: bool = Field(default=False, description="Whether reuse must be notified")
    exclusions: List[str] = Field(default_factory=list, description="Verbatim exclusions")
    reuse_in_journal_only: bool = Field(default=False, description="Whether reuse is limited to journals")
    stm_signatory: bool = Field(default=True, description="Whether the holder signed the STM guidelines")


class StmReuseLimit(BaseModel):
    """An STM guidelines reuse threshold."""

    scope: str = Field(default="", description="Scope of the limit")
    max_figures_including_tables: Optional[int] = Field(default=None, ge=0, description="Max figures including tables")
    max_figures: Optional[int] = Field(default=None, ge=0, description="Max figures")
    max_figures_tables_images: Optional[int] = Field(default=None, ge=0, description="Max figures, tables and images")
    max_words: Optional[int] = Field(default=None, ge=0, description="Max words")


# ---------------------------------------------------------------------------
# domain entities
# ---------------------------------------------------------------------------

class Journal(BaseModel):
    """Publication production policy container."""

    id: str = Field(..., pattern=r"^\d{4}-\d{3}[\dX]$", description="ISSN-L key")
    title: str = Field(default="", description="Journal title")
    publisher: str = Field(default="", description="Publisher / Crossref member name")
    crossref_member_id: str = Field(default="", pattern=r"^\d+$", description="Crossref member id")
    doi_prefix: str = Field(default="10.0000", pattern=r"^10\.\d{4,9}$", description="DOI owner prefix")
    issn_print: Optional[str] = Field(default=None, description="Print ISSN")
    issn_electronic: Optional[str] = Field(default=None, description="Electronic ISSN")
    proof_correction_window_hours: int = Field(default=168, ge=48, le=168, description="Proof-correction window in hours")
    proofs_delivered_within_days: int = Field(default=14, ge=7, le=21, description="Expected proof delivery lag in days")
    permissions_response_window_days: int = Field(default=14, ge=7, le=60, description="Rights-holder response window in days")
    default_license_uri: str = Field(default="https://creativecommons.org/licenses/by/4.0/", description="Default article license URI")
    update_policy_doi: str = Field(default="10.0000/updates-policy", description="CrossMark update-policy DOI")
    default_license_model: str = Field(default="all-rights-reserved", description="Fallback image license model")


class Article(BaseModel):
    """The accepted article's own record and production state machine root."""

    id: str = Field(..., pattern=r"^JPRT-\d{4}-\d{6}$", description="Article id")
    journal_id: str = Field(default="", description="FK Journal.id")
    manuscript_number: str = Field(default="", description="Publisher manuscript identifier")
    title: str = Field(default="", description="Article title")
    article_type: str = Field(default="research-article", description="Crossref work type")
    corresponding_author: CorrespondingAuthor = Field(default_factory=CorrespondingAuthor, description="The only party allowed to return proofs and answer queries")
    received_date: str = Field(default="", description="ISO-8601 received date")
    accepted_date: str = Field(default="", description="ISO-8601 accepted date")
    doi: Optional[str] = Field(default=None, description="Registered DOI, null until published")
    doi_status: str = Field(default="none", description="none | submitted | registered | error")
    status: str = Field(default="accepted", description="Production state")
    version_stage_current: str = Field(default="accepted-manuscript", description="Current JAV stage key")
    copyright_holder: str = Field(default="", description="Copyright holder")
    copyright_year: int = Field(default=2026, ge=1000, le=9999, description="Bare four-digit copyright year")
    copyright_statement: str = Field(default="", description="Display string containing holder and year verbatim")
    license_uri: str = Field(default="", description="Article-level license URI")
    ali_free_to_read: bool = Field(default=False, description="free-to-read flag")
    proof_out_at: Optional[str] = Field(default=None, description="When the proof was sent")
    proof_correction_deadline: Optional[str] = Field(default=None, description="proof_out_at + journal proof window")
    proof_returned_at: Optional[str] = Field(default=None, description="When the corrected proof was returned")
    is_late_correction: bool = Field(default=False, description="Whether the return was after the deadline")
    date_stamp: Optional[str] = Field(default=None, description="CrossMark MajorVersionDate")
    production_editor: ProductionEditor = Field(default_factory=ProductionEditor, description="Counterparty production editor")
    created_at: str = Field(default="", description="Creation datetime")
    updated_at: str = Field(default="", description="Last mutation datetime")


class ArticleVersion(BaseModel):
    """Article-ledger record of one JAV-staged file."""

    id: str = Field(..., pattern=r"^V-\d{4}$", description="Version id")
    article_id: str = Field(default="", description="FK Article.id")
    stage: str = Field(default="proof", description="JAV stage key")
    revision: int = Field(default=0, ge=0, description="Revision counter")
    file_name: str = Field(default="", description="File name")
    content_type: str = Field(default="application/pdf", description="MIME type")
    byte_size: int = Field(default=1, gt=0, description="File size in bytes")
    checksum_sha256: str = Field(default="", pattern=r"^[0-9a-f]{64}$", description="SHA-256 integrity checksum")
    page_count: Optional[int] = Field(default=None, gt=0, description="Page count")
    produced_by: str = Field(default="", description="Typesetter/vendor or self")
    origin: str = Field(default="counterparty", description="article | counterparty")
    received_at: str = Field(default="", description="Creation datetime")
    download_url: Optional[str] = Field(default=None, description="Expiring signed download URL")
    download_url_expires_at: Optional[str] = Field(default=None, description="Expiry of the download URL")
    is_returned: bool = Field(default=False, description="True once the corrected proof is returned")
    returned_at: Optional[str] = Field(default=None, description="Return datetime")


class Annotation(BaseModel):
    """A counterparty proof query or an article-authored answer (W3C annotation)."""

    id: str = Field(..., pattern=r"^urn:uuid:[0-9a-f-]{36}$", description="Annotation id (URN UUID)")
    context: str = Field(default="http://www.w3.org/ns/anno.jsonld", description="JSON-LD context")
    type: str = Field(default="Annotation", description="Fixed annotation type")
    article_id: str = Field(default="", description="FK Article.id")
    version_id: str = Field(default="", description="FK ArticleVersion.id of the annotated proof")
    origin: str = Field(default="counterparty", description="article | counterparty")
    kind: str = Field(default="proof_query", description="proof_query | author_annotation | correction")
    number: Optional[str] = Field(default=None, pattern=r"^[A-Z]{2}\d{1,3}$", description="Query label")
    page: Optional[str] = Field(default=None, description="Synthetic page or print equivalent")
    target: AnnotationTarget = Field(default_factory=AnnotationTarget, description="Annotated resource and selectors")
    motivation: str = Field(default="questioning", description="W3C motivation")
    body: TextualBody = Field(default_factory=TextualBody, description="Annotation body")
    creator: AnnotationCreator = Field(default_factory=AnnotationCreator, description="Creating agent")
    created: str = Field(default="", description="Creation datetime")
    modified: str = Field(default="", description="Last modification datetime")
    status: str = Field(default="open", description="open | answered | closed")
    response_due_at: Optional[str] = Field(default=None, description="Article proof-correction deadline")
    parent_annotation_id: Optional[str] = Field(default=None, description="Parent query when replying")
    resolution: Optional[str] = Field(default=None, description="accepted | declined | rewrite")
    responded_by: Optional[str] = Field(default=None, description="Respondent identity")
    responded_at: Optional[str] = Field(default=None, description="Response datetime")


class ReproducedItem(BaseModel):
    """A third-party object reproduced in the article; the clearance unit."""

    id: str = Field(..., pattern=r"^RI-\d{3,}$", description="Item id")
    article_id: str = Field(default="", description="FK Article.id")
    item_type: str = Field(default="fig", description="JATS4R permissions item type")
    label: str = Field(default="", description="Display label, unique per article")
    caption_xml: Optional[str] = Field(default=None, description="Caption")
    section: Optional[str] = Field(default=None, description="Locator within the article")
    portion: Optional[str] = Field(default=None, description="Part-publication descriptor")
    source_type: str = Field(default="prior_publication", description="Source type driving the clearance basis")
    source_work: Optional[SourceWork] = Field(default=None, description="The work it was taken from")
    source_archive_image_id: Optional[str] = Field(default=None, description="FK ArchiveImage.id")
    rights_holder: Optional[str] = Field(default=None, description="Rights holder name")
    rights_holder_id: Optional[str] = Field(default=None, description="FK RightsHolder name")
    credit_line: Optional[str] = Field(default=None, description="Verbatim credit line")
    rights_statement_uri: Optional[str] = Field(default=None, description="RightsStatements.org URI")
    license_uri: Optional[str] = Field(default=None, description="Canonical license URI")
    license_model: Optional[str] = Field(default=None, description="Image license model key")
    permission_required: bool = Field(default=True, description="Derived from the source type and license")
    clearance_status: str = Field(default="uncleared", description="uncleared | requested | cleared | denied | not_required")
    clearance_id: Optional[str] = Field(default=None, description="FK RightsClearance.id")
    created_at: str = Field(default="", description="Creation datetime")


class PermissionsRequest(BaseModel):
    """Counterparty record of a rights-clearance request (RightsLink vocabulary)."""

    id: str = Field(..., pattern=r"^PR-\d{4}$", description="Request id")
    item_id: str = Field(default="", description="FK ReproducedItem.id")
    article_id: str = Field(default="", description="FK Article.id")
    requestor: Requestor = Field(default_factory=Requestor, description="Counterparty who raised the request")
    request_date: str = Field(default="", description="ISO-8601 request date")
    rights_holder: str = Field(default="", description="Rights holder name")
    rights_holder_id: Optional[str] = Field(default=None, description="FK RightsHolder name")
    source_publication: SourcePublication = Field(default_factory=SourcePublication, description="Source publication")
    portion: str = Field(default="", description="Requested portion")
    type_of_use: str = Field(default="reuse_in_journal", description="Key of permission_types_of_use")
    format: str = Field(default="print_and_electronic", description="print | electronic | print_and_electronic")
    number_of_copies: int = Field(default=1, ge=0, description="Number of copies")
    circulation: Optional[str] = Field(default=None, description="Circulation")
    territory: str = Field(default="World", description="Territory")
    language: str = Field(default="all languages", description="Language")
    duration: str = Field(default="life of the edition", description="Duration / validity")
    response_due: str = Field(default="", description="request_date + journal response window")
    status: str = Field(default="awaiting_response", description="Request lifecycle status")
    origin: str = Field(default="counterparty", description="Who raised the request: article | counterparty")
    order_reference_number: Optional[str] = Field(default=None, description="RightsLink order reference")
    fee_amount: float = Field(default=0.0, ge=0, description="Fee amount")
    currency: str = Field(default="USD", description="ISO-4217 currency")
    clearing_route: str = Field(default="email_permission", description="Clearing route")
    response: Optional[ResponseDecision] = Field(default=None, description="Rights-holder answer")
    resend_of: Optional[str] = Field(default=None, description="FK PermissionsRequest.id when this is a follow-up")
    notes: Optional[str] = Field(default=None, description="Free-text note")


class RightsClearance(BaseModel):
    """Article-ledger record of how permission was obtained for an item."""

    id: str = Field(..., pattern=r"^RC-\d{4}$", description="Clearance id")
    item_id: str = Field(default="", description="FK ReproducedItem.id")
    article_id: str = Field(default="", description="FK Article.id")
    basis: str = Field(default="direct_grant", description="Clearance basis")
    permissions_request_id: Optional[str] = Field(default=None, description="FK PermissionsRequest.id")
    rights_holder: str = Field(default="", description="Rights holder name")
    rights_statement_uri: Optional[str] = Field(default=None, description="RightsStatements.org URI")
    license_uri: Optional[str] = Field(default=None, description="Canonical license URI")
    license_model: Optional[str] = Field(default=None, description="Image license model key")
    granted_at: str = Field(default="", description="ISO-8601 grant date")
    territory: str = Field(default="World", description="Territory")
    duration: str = Field(default="life of the edition", description="Duration")
    credit_line: str = Field(default="", description="Credit line copied to the item")
    evidence_reference: str = Field(default="", description="Order reference, permission letter ref or agreement id")
    fee_amount: float = Field(default=0.0, ge=0, description="Fee amount")
    currency: str = Field(default="USD", description="ISO-4217 currency")
    restrictions: List[str] = Field(default_factory=list, description="Restriction strings")
    stm_volume_figure_count: Optional[int] = Field(default=None, ge=0, description="STM reuse figure count")
    cleared_by: str = Field(default="", description="Operator identity")
    cleared_at: str = Field(default="", description="Clearance datetime")


class PostPublicationUpdate(BaseModel):
    """An editorial change registered after publication."""

    id: str = Field(..., pattern=r"^PU-\d{3}$", description="Update id")
    article_id: str = Field(default="", description="FK Article.id")
    update_type: str = Field(default="correction", description="One of the twelve CrossMark update types")
    notice_doi: Optional[str] = Field(default=None, description="DOI of the notice document")
    updates_doi: Optional[str] = Field(default=None, description="DOI of the content being updated")
    in_situ: bool = Field(default=False, description="Whether the PDF was regenerated in place")
    updated_at: str = Field(default="", description="ISO-8601 update date")
    label: str = Field(default="", description="Display label")
    note: Optional[str] = Field(default=None, description="Free-text note")
    date_stamp: Optional[str] = Field(default=None, description="PDF regeneration date")
    index_status: str = Field(default="pending", description="pending | indexed | error")


class ArticleEvent(BaseModel):
    """A JATS <history> event on the article."""

    id: str = Field(..., pattern=r"^EV-\d{4}$", description="Event id")
    article_id: str = Field(default="", description="FK Article.id")
    date_type: str = Field(default="accepted", description="JATS4R @date-type")
    iso_8601_date: str = Field(default="", description="ISO-8601 date")
    event_desc: str = Field(default="", description="Textual description")
    self_uri: Optional[str] = Field(default=None, description="Link to the version at this event")
    content_type: Optional[str] = Field(default=None, description="JAV stage of the linked version")
    origin: str = Field(default="article", description="article | counterparty")


class ArchiveImage(BaseModel):
    """An external archive image with its rights metadata."""

    id: str = Field(..., description="Archive image id")
    thumbnail: DigitalLocation = Field(default_factory=DigitalLocation, description="Thumbnail digital location")
    locations: List[DigitalLocation] = Field(default_factory=list, description="Digital locations")
    aspectRatio: float = Field(default=1.0, gt=0, description="Display aspect ratio")
    averageColor: str = Field(default="#000000", description="Hex average colour")
    source: ArchiveSource = Field(default_factory=ArchiveSource, description="The work the image derives from")
    type: str = Field(default="Image", description="Fixed image marker")


class InventoryEntry(BaseModel):
    """A derived dated inventory row (never stored)."""

    kind: str = Field(default="proof_correction", description="proof_correction | permissions_response | open_proof_query | clearance_blocker")
    article_id: str = Field(default="", description="FK Article.id")
    item_id: Optional[str] = Field(default=None, description="FK ReproducedItem.id")
    request_id: Optional[str] = Field(default=None, description="FK PermissionsRequest.id")
    annotation_id: Optional[str] = Field(default=None, description="FK Annotation.id")
    counterparty: str = Field(default="", description="Production editor or rights holder")
    due_at: Optional[str] = Field(default=None, description="Deadline or response-window end")
    days_remaining: Optional[int] = Field(default=None, description="Days to due_at; negative means overdue")
    is_overdue: bool = Field(default=False, description="Whether due_at has passed")
    severity: str = Field(default="info", description="info | warn | blocking")
    blocking: bool = Field(default=False, description="True for clearance_blocker rows")


# ---------------------------------------------------------------------------
# reference data
# ---------------------------------------------------------------------------

_UPDATE_TYPES: Dict[str, dict] = {
    "addendum": {"label": "Addendum", "severity": "info", "allows_in_situ": True, "is_retraction_family": False},
    "clarification": {"label": "Clarification", "severity": "info", "allows_in_situ": True, "is_retraction_family": False},
    "correction": {"label": "Correction", "severity": "warn", "allows_in_situ": True, "is_retraction_family": False},
    "corrigendum": {"label": "Corrigendum", "severity": "warn", "allows_in_situ": True, "is_retraction_family": False},
    "erratum": {"label": "Erratum", "severity": "warn", "allows_in_situ": True, "is_retraction_family": False},
    "expression_of_concern": {"label": "Expression of concern", "severity": "high", "allows_in_situ": False, "is_retraction_family": False},
    "new_edition": {"label": "New edition", "severity": "info", "allows_in_situ": False, "is_retraction_family": False},
    "new_version": {"label": "New version", "severity": "info", "allows_in_situ": True, "is_retraction_family": False},
    "partial_retraction": {"label": "Partial retraction", "severity": "high", "allows_in_situ": False, "is_retraction_family": True},
    "removal": {"label": "Removal", "severity": "critical", "allows_in_situ": False, "is_retraction_family": True},
    "retraction": {"label": "Retraction", "severity": "critical", "allows_in_situ": False, "is_retraction_family": True},
    "withdrawal": {"label": "Withdrawal", "severity": "critical", "allows_in_situ": False, "is_retraction_family": True},
}

_RIGHTS_STATEMENTS: Dict[str, dict] = {
    "InC": {"label": "In Copyright", "category": "in-copyright", "requires_credit_line": True, "clearance_permitted": False},
    "InC-OW-EU": {"label": "In Copyright - EU Orphan Work", "category": "in-copyright", "requires_credit_line": True, "clearance_permitted": False},
    "InC-EDU": {"label": "In Copyright - Educational Use Permitted", "category": "in-copyright", "requires_credit_line": True, "clearance_permitted": True},
    "InC-NC": {"label": "In Copyright - Non-Commercial Use Permitted", "category": "in-copyright", "requires_credit_line": True, "clearance_permitted": True},
    "InC-RUU": {"label": "In Copyright - Rights-holder(s) Unlocatable or Unidentifiable", "category": "in-copyright", "requires_credit_line": True, "clearance_permitted": False},
    "NoC-CR": {"label": "No Copyright - Contractual Restrictions", "category": "no-copyright", "requires_credit_line": True, "clearance_permitted": False},
    "NoC-NC": {"label": "No Copyright - Non-Commercial Use Only", "category": "no-copyright", "requires_credit_line": True, "clearance_permitted": True},
    "NoC-OKLR": {"label": "No Copyright - Other Known Legal Restrictions", "category": "no-copyright", "requires_credit_line": True, "clearance_permitted": False},
    "NoC-US": {"label": "No Copyright - United States", "category": "no-copyright", "requires_credit_line": True, "clearance_permitted": True},
    "CNE": {"label": "Copyright Not Evaluated", "category": "other", "requires_credit_line": False, "clearance_permitted": False},
    "UND": {"label": "Copyright Undetermined", "category": "other", "requires_credit_line": False, "clearance_permitted": False},
    "NKC": {"label": "No Known Copyright", "category": "other", "requires_credit_line": True, "clearance_permitted": True},
}

_RIGHTS_STATEMENT_URIS: Dict[str, str] = {
    code: "http://rightsstatements.org/vocab/{}/1.0/".format(code) for code in _RIGHTS_STATEMENTS
}

_LICENSES: Dict[str, dict] = {
    "cc-by-4.0": {"uri": "https://creativecommons.org/licenses/by/4.0/", "label": "Creative Commons Attribution 4.0 International", "oa": True, "permits_redistribution": True, "requires_attribution": True, "canonical_pattern_ok": True},
    "cc-by-sa-4.0": {"uri": "https://creativecommons.org/licenses/by-sa/4.0/", "label": "Creative Commons Attribution Share Alike 4.0 International", "oa": True, "permits_redistribution": True, "requires_attribution": True, "canonical_pattern_ok": True},
    "cc-by-nc-4.0": {"uri": "https://creativecommons.org/licenses/by-nc/4.0/", "label": "Creative Commons Attribution Non Commercial 4.0 International", "oa": True, "permits_redistribution": True, "requires_attribution": True, "canonical_pattern_ok": True},
    "cc-by-nc-sa-4.0": {"uri": "https://creativecommons.org/licenses/by-nc-sa/4.0/", "label": "Creative Commons Attribution Non Commercial Share Alike 4.0 International", "oa": True, "permits_redistribution": True, "requires_attribution": True, "canonical_pattern_ok": True},
    "cc-by-nd-4.0": {"uri": "https://creativecommons.org/licenses/by-nd/4.0/", "label": "Creative Commons Attribution No Derivatives 4.0 International", "oa": True, "permits_redistribution": True, "requires_attribution": True, "canonical_pattern_ok": True},
    "cc-by-nc-nd-4.0": {"uri": "https://creativecommons.org/licenses/by-nc-nd/4.0/", "label": "Creative Commons Attribution Non Commercial No Derivatives 4.0 International", "oa": True, "permits_redistribution": True, "requires_attribution": True, "canonical_pattern_ok": True},
    "cc-by-3.0": {"uri": "https://creativecommons.org/licenses/by/3.0/", "label": "Creative Commons Attribution 3.0 Unported", "oa": True, "permits_redistribution": True, "requires_attribution": True, "canonical_pattern_ok": True},
    "cc-by-nc-sa-2.0-fr": {"uri": "https://creativecommons.org/licenses/by-nc-sa/2.0/fr/", "label": "Creative Commons Attribution Non Commercial Share Alike 2.0 France", "oa": True, "permits_redistribution": True, "requires_attribution": True, "canonical_pattern_ok": True},
    "cc0-1.0": {"uri": "https://creativecommons.org/publicdomain/zero/1.0/", "label": "Creative Commons Zero 1.0 Universal", "oa": True, "permits_redistribution": True, "requires_attribution": False, "canonical_pattern_ok": True},
    "pdm-1.0": {"uri": "https://creativecommons.org/publicdomain/mark/1.0/", "label": "Public Domain Mark 1.0", "oa": True, "permits_redistribution": True, "requires_attribution": False, "canonical_pattern_ok": True},
    "all-rights-reserved": {"uri": None, "label": "All rights reserved", "oa": False, "permits_redistribution": False, "requires_attribution": False, "canonical_pattern_ok": False},
    "publisher-exclusive-licence": {"uri": None, "label": "Publisher exclusive licence", "oa": False, "permits_redistribution": False, "requires_attribution": False, "canonical_pattern_ok": False},
    "non-exclusive-licence-to-publish": {"uri": None, "label": "Non-exclusive licence to publish", "oa": False, "permits_redistribution": False, "requires_attribution": False, "canonical_pattern_ok": False},
    "crown-copyright": {"uri": None, "label": "Crown copyright", "oa": False, "permits_redistribution": False, "requires_attribution": False, "canonical_pattern_ok": False},
}

_IMAGE_LICENSE_MODELS: Dict[str, dict] = {
    "royalty-free": {"label": "Royalty free", "exclusive": False, "time_limited": False, "territory_limited": False, "notes": "RF"},
    "rights-ready": {"label": "Rights ready", "exclusive": False, "time_limited": False, "territory_limited": False, "notes": "RR"},
    "rights-managed": {"label": "Rights managed", "exclusive": False, "time_limited": True, "territory_limited": True, "notes": "RM"},
    "rights-managed-exclusive": {"label": "Rights managed exclusive", "exclusive": True, "time_limited": True, "territory_limited": True, "notes": "RM exclusive"},
    "editorial-use-only": {"label": "Editorial use only", "exclusive": False, "time_limited": False, "territory_limited": False, "notes": "No commercial use"},
    "open-license": {"label": "Open license", "exclusive": False, "time_limited": False, "territory_limited": False, "notes": "Creative Commons family"},
    "public-domain": {"label": "Public domain", "exclusive": False, "time_limited": False, "territory_limited": False, "notes": "No rights held"},
    "all-rights-reserved": {"label": "All rights reserved", "exclusive": True, "time_limited": False, "territory_limited": False, "notes": "No reuse without permission"},
}

_VERSION_STAGES: Dict[str, dict] = {
    "authors-original": {"label": "Author's original", "is_published_stage": False, "revision_suffix_allowed": True},
    "submitted-manuscript-under-review": {"label": "Submitted manuscript under review", "is_published_stage": False, "revision_suffix_allowed": True},
    "accepted-manuscript": {"label": "Accepted manuscript", "is_published_stage": False, "revision_suffix_allowed": True},
    "proof": {"label": "Proof", "is_published_stage": False, "revision_suffix_allowed": True},
    "version-of-record": {"label": "Version of record", "is_published_stage": True, "revision_suffix_allowed": False},
    "corrected-version-of-record": {"label": "Corrected version of record", "is_published_stage": True, "revision_suffix_allowed": True},
    "enhanced-version-of-record": {"label": "Enhanced version of record", "is_published_stage": True, "revision_suffix_allowed": True},
    "pre-print": {"label": "Pre-print", "is_published_stage": False, "revision_suffix_allowed": True},
}

_PERMISSION_TYPES_OF_USE: Dict[str, dict] = {
    "reuse_in_journal": {"label": "Reuse in a journal/magazine", "default_format": "print_and_electronic", "requires_fee": True, "typical_validity": "life of the edition"},
    "reuse_in_book": {"label": "Reuse in a book/textbook", "default_format": "print_and_electronic", "requires_fee": True, "typical_validity": "life of the edition"},
    "reuse_in_thesis": {"label": "Reuse in a thesis/dissertation", "default_format": "electronic", "requires_fee": False, "typical_validity": "life of the edition"},
    "reuse_in_presentation": {"label": "Reuse in a presentation", "default_format": "electronic", "requires_fee": False, "typical_validity": "one-time use"},
    "reuse_in_e_product": {"label": "Reuse in an e-product", "default_format": "electronic", "requires_fee": True, "typical_validity": "life of the edition"},
    "reuse_in_coursepack": {"label": "Reuse in a coursepack", "default_format": "print", "requires_fee": True, "typical_validity": "one academic term"},
    "reuse_in_professional_publication": {"label": "Reuse in a professional publication", "default_format": "print_and_electronic", "requires_fee": True, "typical_validity": "life of the edition"},
    "photocopy_academic": {"label": "Photocopy for academic purposes", "default_format": "print", "requires_fee": True, "typical_validity": "one academic term"},
    "post_on_intranet": {"label": "Post on a secure intranet", "default_format": "electronic", "requires_fee": False, "typical_validity": "life of the edition"},
    "post_on_website": {"label": "Post on a public website", "default_format": "electronic", "requires_fee": True, "typical_validity": "one year"},
    "translate": {"label": "Translate", "default_format": "print_and_electronic", "requires_fee": True, "typical_validity": "life of the edition"},
    "reuse_in_newsletter": {"label": "Reuse in a newsletter", "default_format": "electronic", "requires_fee": False, "typical_validity": "one-time use"},
}

_ARCHIVE_ACCESS_CONDITIONS: Dict[str, dict] = {
    "open": {"label": "Open", "permits_reuse": True, "requires_permissions_request": False},
    "open-with-advisory": {"label": "Open with advisory", "permits_reuse": True, "requires_permissions_request": False},
    "restricted": {"label": "Restricted", "permits_reuse": False, "requires_permissions_request": True},
    "closed": {"label": "Closed", "permits_reuse": False, "requires_permissions_request": True},
    "licensed-resources": {"label": "Licensed resources", "permits_reuse": True, "requires_permissions_request": False},
    "unavailable": {"label": "Unavailable", "permits_reuse": False, "requires_permissions_request": False},
    "permission-required": {"label": "Permission required", "permits_reuse": False, "requires_permissions_request": True},
}

_RIGHTS_HOLDERS: Dict[str, dict] = {
    "AIP Publishing": {"clearing_route": "web_form", "permissions_contact": "publishing.aip.org/resources/researchers/rights-and-permissions/", "notification_required": False, "exclusions": [], "reuse_in_journal_only": False, "stm_signatory": True},
    "American Chemical Society": {"clearing_route": "web_form", "permissions_contact": "pubs.acs.org/page/copyright", "notification_required": False, "exclusions": [], "reuse_in_journal_only": False, "stm_signatory": True},
    "American Mathematical Society": {"clearing_route": "rightslink", "permissions_contact": "reprint-permission@ams.org", "notification_required": True, "exclusions": ["Notices of the AMS excluded"], "reuse_in_journal_only": False, "stm_signatory": True},
    "American Physical Society": {"clearing_route": "web_form", "permissions_contact": "librarians.aps.org/permissionscopy.html", "notification_required": False, "exclusions": [], "reuse_in_journal_only": False, "stm_signatory": True},
    "American Society of Civil Engineers": {"clearing_route": "email_permission", "permissions_contact": "permissions@asce.org", "notification_required": False, "exclusions": [], "reuse_in_journal_only": False, "stm_signatory": True},
    "BMJ": {"clearing_route": "rightslink", "permissions_contact": "bmj.permissions@bmj.com", "notification_required": True, "exclusions": ["Infographics excluded", "journal-article reuse only"], "reuse_in_journal_only": True, "stm_signatory": True},
    "Cambridge University Press": {"clearing_route": "web_form", "permissions_contact": "cambridge.org/core/services/authors/rights-permissions", "notification_required": False, "exclusions": [], "reuse_in_journal_only": False, "stm_signatory": True},
    "CABI": {"clearing_route": "plsclear", "permissions_contact": "permissions@cabi.org", "notification_required": False, "exclusions": [], "reuse_in_journal_only": False, "stm_signatory": True},
    "De Gruyter Brill": {"clearing_route": "ccc_marketplace", "permissions_contact": "rights@degruyter.com", "notification_required": True, "exclusions": ["Brill and Birkhauser imprints excluded"], "reuse_in_journal_only": False, "stm_signatory": True},
    "Elsevier": {"clearing_route": "email_permission", "permissions_contact": "elsevier.com/about/policies-and-standards/permissions", "notification_required": False, "exclusions": ["Anatomical charts (Netter) need express permission"], "reuse_in_journal_only": False, "stm_signatory": True},
    "Emerald Group Publishing": {"clearing_route": "rightslink", "permissions_contact": "contracts@emerald.com", "notification_required": False, "exclusions": [], "reuse_in_journal_only": False, "stm_signatory": True},
    "John Wiley & Sons": {"clearing_route": "rightslink", "permissions_contact": "permissions@wiley.com", "notification_required": True, "exclusions": ["For Dummies", "measures/scales/tests", "Tortora charts", "named titles"], "reuse_in_journal_only": False, "stm_signatory": True},
    "Springer Nature": {"clearing_route": "web_form", "permissions_contact": "springernature.com/gp/policies/rights-permissions", "notification_required": False, "exclusions": ["Scientific American excluded"], "reuse_in_journal_only": False, "stm_signatory": True},
    "Taylor & Francis (Journals)": {"clearing_route": "email_permission", "permissions_contact": "JournalPermissions@tandf.co.uk", "notification_required": False, "exclusions": [], "reuse_in_journal_only": False, "stm_signatory": True},
    "Thieme Publishing Group": {"clearing_route": "email_permission", "permissions_contact": "permissions@thieme.de", "notification_required": True, "exclusions": ["Numerous illustrations including all anatomical illustrations removed"], "reuse_in_journal_only": False, "stm_signatory": True},
    "Wolters Kluwer (LWW)": {"clearing_route": "web_form", "permissions_contact": "lww.com/pages/journals.aspx", "notification_required": False, "exclusions": ["Medknow Publications excluded"], "reuse_in_journal_only": False, "stm_signatory": True},
}

_STM_REUSE_LIMITS: Dict[str, dict] = {
    "journal_article": {"max_figures_including_tables": 3, "max_figures": None, "max_figures_tables_images": None, "max_words": None},
    "book_or_chapter": {"max_figures_including_tables": None, "max_figures": 5, "max_figures_tables_images": None, "max_words": None},
    "annual_journal_volume": {"max_figures_including_tables": None, "max_figures": None, "max_figures_tables_images": 6, "max_words": None},
    "text": {"max_figures_including_tables": None, "max_figures": None, "max_figures_tables_images": None, "max_words": 400},
}


def _build_update_types() -> Dict[str, UpdateType]:
    """Construct the CrossMark update-type table."""
    return {code: UpdateType(code=code, **row) for code, row in _UPDATE_TYPES.items()}


def _build_rights_statements() -> Dict[str, RightsStatement]:
    """Construct the rightsstatements.org vocabulary table."""
    return {
        code: RightsStatement(code=code, uri=_RIGHTS_STATEMENT_URIS[code], **row)
        for code, row in _RIGHTS_STATEMENTS.items()
    }


def _build_licenses() -> Dict[str, License]:
    """Construct the license vocabulary table."""
    return {code: License(code=code, **row) for code, row in _LICENSES.items()}


def _build_image_license_models() -> Dict[str, ImageLicenseModel]:
    """Construct the image license-model table."""
    return {code: ImageLicenseModel(code=code, **row) for code, row in _IMAGE_LICENSE_MODELS.items()}


def _build_version_stages() -> Dict[str, VersionStage]:
    """Construct the JAV version-stage table."""
    return {code: VersionStage(code=code, **row) for code, row in _VERSION_STAGES.items()}


def _build_permission_types_of_use() -> Dict[str, PermissionTypeOfUse]:
    """Construct the RightsLink type-of-use table."""
    return {code: PermissionTypeOfUse(code=code, **row) for code, row in _PERMISSION_TYPES_OF_USE.items()}


def _build_archive_access_conditions() -> Dict[str, ArchiveAccessCondition]:
    """Construct the archive access-condition table."""
    return {code: ArchiveAccessCondition(code=code, **row) for code, row in _ARCHIVE_ACCESS_CONDITIONS.items()}


def _build_rights_holders() -> Dict[str, RightsHolder]:
    """Construct the STM signatory table."""
    return {name: RightsHolder(name=name, **row) for name, row in _RIGHTS_HOLDERS.items()}


def _build_stm_reuse_limits() -> Dict[str, StmReuseLimit]:
    """Construct the STM reuse-limit table."""
    return {scope: StmReuseLimit(scope=scope, **row) for scope, row in _STM_REUSE_LIMITS.items()}


def _access_condition(status: str, label: str, method_id: str, method_label: str) -> AccessCondition:
    """Build a Wellcome-shaped access-condition block."""
    return AccessCondition(
        method={"id": method_id, "label": method_label, "type": "AccessMethod"},
        status={"id": status, "label": label, "type": "AccessStatus"},
        terms=None,
        note=None,
        type="AccessCondition",
    )


def _digital_location(status: str, status_label: str, method_id: str, method_label: str,
                      url: str, credit: str, license_id: str, license_label: str,
                      license_url: Optional[str]) -> DigitalLocation:
    """Build a Wellcome-shaped digital location."""
    return DigitalLocation(
        locationType={"id": "iiif", "label": "IIIF Image API", "type": "LocationType"},
        url=url,
        credit=credit,
        linkText="Wellcome Collection",
        license={"id": license_id, "label": license_label, "url": license_url or "", "type": "License"},
        accessConditions=[_access_condition(status, status_label, method_id, method_label)],
        type="DigitalLocation",
    )


def _build_archive_images() -> Dict[str, ArchiveImage]:
    """Construct the local archive image cache."""
    open_credit = "Wellcome Collection. Attribution 4.0 International (CC BY 4.0)"
    images = {
        "wcc-9f8v3k2p": ArchiveImage(
            id="wcc-9f8v3k2p",
            thumbnail=_digital_location(
                "open", "Open", "open-shelves", "Open shelves",
                "https://iiif.wellcomecollection.org/image/V0001234/info.json", open_credit,
                "cc-by", "Attribution 4.0 International (CC BY 4.0)",
                "https://creativecommons.org/licenses/by/4.0/"),
            locations=[_digital_location(
                "open", "Open", "view-online", "View online",
                "https://iiif.wellcomecollection.org/image/V0001234/full/full/0/default.jpg", open_credit,
                "cc-by", "Attribution 4.0 International (CC BY 4.0)",
                "https://creativecommons.org/licenses/by/4.0/")],
            aspectRatio=1.4,
            averageColor="#a6875f",
            source=ArchiveSource(
                id="abc1234", title="Photograph of a retinal dissection",
                contributors=[{"agent": {"id": "pp1", "label": "Wellcome", "type": "Agent"},
                               "roles": [{"label": "Author", "type": "Role"}], "primary": True,
                               "type": "Contributor"}],
                languages=[{"id": "eng", "label": "English", "type": "Language"}],
                type="Work"),
        ),
        "wcc-permreq-1183": ArchiveImage(
            id="wcc-permreq-1183",
            thumbnail=_digital_location(
                "permission-required", "Permission required", "manual-request", "Manual request",
                "https://iiif.wellcomecollection.org/image/V0001183/info.json",
                "© 1968 Estate of the artist. Reproduced with permission.",
                "inc", "In Copyright", "http://rightsstatements.org/vocab/InC/1.0/"),
            locations=[_digital_location(
                "permission-required", "Permission required", "manual-request", "Manual request",
                "https://iiif.wellcomecollection.org/image/V0001183/full/full/0/default.jpg",
                "© 1968 Estate of the artist. Reproduced with permission.",
                "inc", "In Copyright", "http://rightsstatements.org/vocab/InC/1.0/")],
            aspectRatio=1.2,
            averageColor="#8899aa",
            source=ArchiveSource(id="abc1235", title="Portrait photograph", type="Work"),
        ),
        "wcc-pdm-2210": ArchiveImage(
            id="wcc-pdm-2210",
            thumbnail=_digital_location(
                "open", "Open", "open-shelves", "Open shelves",
                "https://iiif.wellcomecollection.org/image/V0002210/info.json",
                "Wellcome Collection. Public Domain Mark",
                "pdm", "Public Domain Mark 1.0",
                "https://creativecommons.org/publicdomain/mark/1.0/"),
            locations=[_digital_location(
                "open", "Open", "view-online", "View online",
                "https://iiif.wellcomecollection.org/image/V0002210/full/full/0/default.jpg",
                "Wellcome Collection. Public Domain Mark",
                "pdm", "Public Domain Mark 1.0",
                "https://creativecommons.org/publicdomain/mark/1.0/")],
            aspectRatio=1.0,
            averageColor="#c0b8a8",
            source=ArchiveSource(id="abc1236", title="Nineteenth century anatomical plate", type="Work"),
        ),
        "npg-4471": ArchiveImage(
            id="npg-4471",
            thumbnail=_digital_location(
                "permission-required", "Permission required", "manual-request", "Manual request",
                "https://iiif.npg.example.org/image/NPG4471/info.json",
                "The National Portrait Gallery, London. All rights reserved",
                "inc", "In Copyright", "http://rightsstatements.org/vocab/InC/1.0/"),
            locations=[_digital_location(
                "permission-required", "Permission required", "manual-request", "Manual request",
                "https://iiif.npg.example.org/image/NPG4471/full/full/0/default.jpg",
                "The National Portrait Gallery, London. All rights reserved",
                "inc", "In Copyright", "http://rightsstatements.org/vocab/InC/1.0/")],
            aspectRatio=0.8,
            averageColor="#6b5b4b",
            source=ArchiveSource(id="npg4471", title="Portrait of a physiologist", type="Work"),
        ),
        "npg-9001": ArchiveImage(
            id="npg-9001",
            thumbnail=_digital_location(
                "unavailable", "Unavailable", "none", "None",
                "https://iiif.npg.example.org/image/NPG9001/info.json",
                "The National Portrait Gallery, London. All rights reserved",
                "inc", "In Copyright", "http://rightsstatements.org/vocab/InC/1.0/"),
            locations=[],
            aspectRatio=1.0,
            averageColor="#333333",
            source=ArchiveSource(id="npg9001", title="Withdrawn portrait", type="Work"),
        ),
    }
    return images


def _build_journals() -> Dict[str, Journal]:
    """Construct the seeded journal policy container."""
    return {
        "1549-7712": Journal(
            id="1549-7712",
            title="Journal of Biomedical Investigation",
            publisher="Example Science Press",
            crossref_member_id="1234",
            doi_prefix="10.5555",
            issn_print="1549-7712",
            issn_electronic="1745-5500",
            proof_correction_window_hours=168,
            proofs_delivered_within_days=14,
            permissions_response_window_days=14,
            default_license_uri="https://creativecommons.org/licenses/by/4.0/",
            update_policy_doi="10.5555/jbi.updates-policy",
            default_license_model="all-rights-reserved",
        )
    }


def _build_articles() -> Dict[str, Article]:
    """Construct the seeded accepted article."""
    return {
        "JPRT-2026-000123": Article(
            id="JPRT-2026-000123",
            journal_id="1549-7712",
            manuscript_number="JBI-2026-0455",
            title="Retinal microvascular change after prolonged hypobaric exposure",
            article_type="research-article",
            corresponding_author=CorrespondingAuthor(
                family="Okafor", given="Adaeze",
                email="a.okafor@example.ac.uk", orcid="https://orcid.org/0000-0002-1825-0097"),
            received_date="2026-02-11",
            accepted_date="2026-06-30",
            status="accepted",
            version_stage_current="accepted-manuscript",
            copyright_holder="The Author(s)",
            copyright_year=2026,
            copyright_statement="© 2026 The Author(s)",
            license_uri="https://creativecommons.org/licenses/by/4.0/",
            ali_free_to_read=False,
            production_editor=ProductionEditor(
                name="R. Miller",
                organisation="Prepress Projects", email="rmiller@example-prepress.com"),
            created_at="2026-06-30T11:00:00Z",
            updated_at="2026-06-30T11:00:00Z",
        )
    }


# ---------------------------------------------------------------------------
# main state model
# ---------------------------------------------------------------------------

class JPRTState(BaseModel):
    """Complete state of the journal production and rights tracker."""

    current_time: str = Field(default="2026-07-01T09:00:00Z", description="Current time as an ISO-8601 string")
    counters: Dict[str, int] = Field(
        default_factory=lambda: {
            "article_versions": 1,
            "annotations": 1,
            "reproduced_items": 1,
            "permissions_requests": 1,
            "rights_clearances": 1,
            "post_publication_updates": 1,
            "article_events": 1,
        },
        description="Next numeric id counter per collection",
    )
    journals: Dict[str, Journal] = Field(default_factory=_build_journals, description="Journals keyed by ISSN-L")
    articles: Dict[str, Article] = Field(default_factory=_build_articles, description="Articles keyed by article id")
    article_versions: Dict[str, ArticleVersion] = Field(default_factory=dict, description="Article versions keyed by version id")
    annotations: Dict[str, Annotation] = Field(default_factory=dict, description="Proof annotations keyed by annotation id")
    reproduced_items: Dict[str, ReproducedItem] = Field(default_factory=dict, description="Reproduced items keyed by item id")
    permissions_requests: Dict[str, PermissionsRequest] = Field(default_factory=dict, description="Permissions requests keyed by request id")
    rights_clearances: Dict[str, RightsClearance] = Field(default_factory=dict, description="Rights clearances keyed by clearance id")
    post_publication_updates: Dict[str, PostPublicationUpdate] = Field(default_factory=dict, description="Post-publication updates keyed by update id")
    article_events: Dict[str, ArticleEvent] = Field(default_factory=dict, description="Article history events keyed by event id")
    proof_bundles: Dict[str, ProofBundle] = Field(default_factory=dict, description="Issued proof bundle tokens keyed by token")
    archive_images: Dict[str, ArchiveImage] = Field(default_factory=_build_archive_images, description="Archive image cache keyed by image id")
    update_types: Dict[str, UpdateType] = Field(default_factory=_build_update_types, description="CrossMark update types")
    rights_statements: Dict[str, RightsStatement] = Field(default_factory=_build_rights_statements, description="Rightsstatements.org vocabulary")
    licenses: Dict[str, License] = Field(default_factory=_build_licenses, description="License vocabulary")
    image_license_models: Dict[str, ImageLicenseModel] = Field(default_factory=_build_image_license_models, description="Image license models")
    version_stages: Dict[str, VersionStage] = Field(default_factory=_build_version_stages, description="JAV version stages")
    permission_types_of_use: Dict[str, PermissionTypeOfUse] = Field(default_factory=_build_permission_types_of_use, description="RightsLink types of use")
    archive_access_conditions: Dict[str, ArchiveAccessCondition] = Field(default_factory=_build_archive_access_conditions, description="Archive access conditions")
    rights_holders: Dict[str, RightsHolder] = Field(default_factory=_build_rights_holders, description="STM signatory rights holders")
    stm_reuse_limits: Dict[str, StmReuseLimit] = Field(default_factory=_build_stm_reuse_limits, description="STM reuse thresholds")


DATABASE_SCHEMA = [
    CorrespondingAuthor,
    ProductionEditor,
    Requestor,
    SourceWork,
    SourcePublication,
    GrantedTerms,
    ResponseDecision,
    Heading,
    TargetMeta,
    Selector,
    TextualBody,
    AnnotationCreator,
    AnnotationTarget,
    AccessCondition,
    DigitalLocation,
    AgentRef,
    RoleRef,
    Contributor,
    ArchiveSource,
    ProofBundle,
    UpdateType,
    RightsStatement,
    License,
    ImageLicenseModel,
    VersionStage,
    PermissionTypeOfUse,
    ArchiveAccessCondition,
    RightsHolder,
    StmReuseLimit,
    Journal,
    Article,
    ArticleVersion,
    Annotation,
    ReproducedItem,
    PermissionsRequest,
    RightsClearance,
    PostPublicationUpdate,
    ArticleEvent,
    ArchiveImage,
    InventoryEntry,
    JPRTState,
]


# ---------------------------------------------------------------------------
# authoring policy
# ---------------------------------------------------------------------------

AUTHORING_POLICY = {
    "seed": [
        "/current_time",
        "/counters",
        "/journals",
        "/articles",
        "/article_versions",
        "/annotations",
        "/reproduced_items",
        "/permissions_requests",
        "/rights_clearances",
        "/post_publication_updates",
        "/article_events",
        "/proof_bundles",
        "/archive_images",
    ],
    "advance": [
        "/archive_images",
        "/annotations",
        "/permissions_requests",
    ],
    "protected": [
        "/update_types",
        "/rights_statements",
        "/licenses",
        "/image_license_models",
        "/version_stages",
        "/permission_types_of_use",
        "/archive_access_conditions",
        "/rights_holders",
        "/stm_reuse_limits",
    ],
    "collections": {
        "/journals": {"key": "id"},
        "/articles": {"key": "id"},
        "/article_versions": {"key": "id", "counter": "/counters/article_versions"},
        "/annotations": {"key": "id", "counter": "/counters/annotations"},
        "/reproduced_items": {"key": "id", "counter": "/counters/reproduced_items"},
        "/permissions_requests": {"key": "id", "counter": "/counters/permissions_requests"},
        "/rights_clearances": {"key": "id", "counter": "/counters/rights_clearances"},
        "/post_publication_updates": {"key": "id", "counter": "/counters/post_publication_updates"},
        "/article_events": {"key": "id", "counter": "/counters/article_events"},
    },
}


def _flatten(payload, prefix: str = "") -> dict:
    """Flatten a nested JSON value into JSON-pointer -> scalar leaves."""
    out: dict = {}
    if isinstance(payload, dict):
        for key, value in payload.items():
            out.update(_flatten(value, "{}/{}".format(prefix, key)))
    elif isinstance(payload, list):
        for index, value in enumerate(payload):
            out.update(_flatten(value, "{}/{}".format(prefix, index)))
    else:
        out[prefix] = payload
    return out


def _resolve_pointer(payload: dict, pointer: str):
    """Resolve a JSON pointer against a plain dict."""
    node = payload
    for segment in pointer.strip("/").split("/"):
        if not isinstance(node, dict) or segment not in node:
            return None
        node = node[segment]
    return node


def _validate_authoring_links(after: dict) -> None:
    """Reject dangling or conflicting cross-entity links."""
    articles = after.get("articles", {}) or {}
    versions = after.get("article_versions", {}) or {}
    annotations = after.get("annotations", {}) or {}
    items = after.get("reproduced_items", {}) or {}
    requests = after.get("permissions_requests", {}) or {}
    clearances = after.get("rights_clearances", {}) or {}
    updates = after.get("post_publication_updates", {}) or {}
    events = after.get("article_events", {}) or {}
    journals = after.get("journals", {}) or {}

    for key, row in articles.items():
        if row.get("id") != key:
            raise ValueError("article key/identity mismatch: {}".format(key))
        if journals and row.get("journal_id") not in journals:
            raise ValueError("article references unknown journal: {}".format(key))

    for key, row in versions.items():
        if row.get("id") != key:
            raise ValueError("article_version key/identity mismatch: {}".format(key))
        if row.get("article_id") not in articles:
            raise ValueError("article_version references unknown article: {}".format(key))

    for key, row in annotations.items():
        if row.get("id") != key:
            raise ValueError("annotation key/identity mismatch: {}".format(key))
        if row.get("article_id") not in articles:
            raise ValueError("annotation references unknown article: {}".format(key))
        version = versions.get(row.get("version_id"))
        if version is None:
            raise ValueError("annotation references unknown version: {}".format(key))
        if version.get("article_id") != row.get("article_id"):
            raise ValueError("annotation article/version identity conflict: {}".format(key))
        parent = row.get("parent_annotation_id")
        if parent and parent not in annotations:
            raise ValueError("annotation references unknown parent: {}".format(key))
        if row.get("origin") not in ("article", "counterparty"):
            raise ValueError("annotation has invalid origin: {}".format(key))

    for key, row in items.items():
        if row.get("id") != key:
            raise ValueError("reproduced_item key/identity mismatch: {}".format(key))
        if row.get("article_id") not in articles:
            raise ValueError("reproduced_item references unknown article: {}".format(key))
        clearance_id = row.get("clearance_id")
        if row.get("clearance_status") == "cleared":
            clearance = clearances.get(clearance_id or "")
            if clearance is None:
                raise ValueError("cleared item without a clearance: {}".format(key))
            if clearance.get("item_id") != key:
                raise ValueError("clearance/item identity conflict: {}".format(key))

    for key, row in requests.items():
        if row.get("id") != key:
            raise ValueError("permissions_request key/identity mismatch: {}".format(key))
        item = items.get(row.get("item_id"))
        if item is None:
            raise ValueError("permissions_request references unknown item: {}".format(key))
        if item.get("article_id") != row.get("article_id"):
            raise ValueError("permissions_request article/item identity conflict: {}".format(key))
        if row.get("status") in ("granted", "denied", "partial") and not row.get("response"):
            raise ValueError("resolved permissions_request without a response: {}".format(key))
        if row.get("origin", "counterparty") not in ("article", "counterparty"):
            raise ValueError("permissions_request has invalid origin: {}".format(key))
        response = row.get("response")
        if response is not None and response.get("origin", "counterparty") not in ("article", "counterparty"):
            raise ValueError("permissions_request response has invalid origin: {}".format(key))
        resend = row.get("resend_of")
        if resend and resend not in requests:
            raise ValueError("permissions_request references unknown resend_of: {}".format(key))

    for key, row in clearances.items():
        if row.get("id") != key:
            raise ValueError("rights_clearance key/identity mismatch: {}".format(key))
        item = items.get(row.get("item_id"))
        if item is None:
            raise ValueError("rights_clearance references unknown item: {}".format(key))
        if item.get("article_id") != row.get("article_id"):
            raise ValueError("rights_clearance article/item identity conflict: {}".format(key))
        if row.get("basis") in ("stm_guidelines", "rightslink_license", "direct_grant"):
            linked = requests.get(row.get("permissions_request_id") or "")
            if linked is None or linked.get("status") not in ("granted", "partial"):
                raise ValueError("clearance without a granted request: {}".format(key))
            if not row.get("evidence_reference"):
                raise ValueError("clearance without an evidence reference: {}".format(key))

    for key, row in updates.items():
        if row.get("id") != key:
            raise ValueError("post_publication_update key/identity mismatch: {}".format(key))
        if row.get("article_id") not in articles:
            raise ValueError("post_publication_update references unknown article: {}".format(key))

    for key, row in events.items():
        if row.get("id") != key:
            raise ValueError("article_event key/identity mismatch: {}".format(key))
        if row.get("article_id") not in articles:
            raise ValueError("article_event references unknown article: {}".format(key))
        if row.get("origin") not in ("article", "counterparty"):
            raise ValueError("article_event has invalid origin: {}".format(key))

    for key, row in articles.items():
        if row.get("status") in ("published", "updated", "withdrawn"):
            if not row.get("doi") or row.get("doi_status") != "registered":
                raise ValueError("published article without a registered DOI: {}".format(key))
        if row.get("status") in ("proof_returned", "ready_to_publish", "published", "updated", "withdrawn"):
            if not row.get("proof_returned_at"):
                raise ValueError("article past proof-out without a return: {}".format(key))


def _validate_authoring_counters(after: dict) -> None:
    """Reject counters that would collide with existing rows."""
    for pointer, spec in sorted(AUTHORING_POLICY["collections"].items()):
        counter_pointer = spec.get("counter")
        if not counter_pointer:
            continue
        collection = _resolve_pointer(after, pointer)
        if not isinstance(collection, dict) or not collection:
            continue
        highest = 0
        for key in collection:
            match = re.search(r"(\d+)$", str(key))
            if match:
                highest = max(highest, int(match.group(1)))
        counter = _resolve_pointer(after, counter_pointer)
        if counter is None:
            continue
        if int(counter) < highest + 1:
            raise ValueError("counter {} is behind existing rows".format(counter_pointer))


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Validate an authored configuration transition; never mutates its inputs.

    Args:
        before: Configuration before the authoring edit.
        after: Configuration after the authoring edit.
        mode: Either ``seed`` (fixture authoring) or ``advance`` (external effects).

    Raises:
        ValueError: If the transition touches protected paths, writes outside the
            mode's policy, breaks cross-entity links, leaves domain effects
            incomplete, rewrites committed history or desynchronises counters.
    """
    if mode not in ("seed", "advance"):
        raise ValueError("unknown authoring mode: {}".format(mode))
    _validate_authoring_links(after)
    _validate_authoring_counters(after)


# ---------------------------------------------------------------------------
# environment
# ---------------------------------------------------------------------------

_ARTICLE_STATUSES = (
    "accepted", "in_copyediting", "proof_out", "proof_returned",
    "ready_to_publish", "published", "updated", "withdrawn",
)
_ITEM_TYPES = (
    "fig", "table-wrap", "boxed-text", "supplementary-material", "disp-formula",
    "media", "graphic", "app", "disp-quote", "verse-group", "preformat",
    "chem-struct-wrap", "array", "statement",
)
_SOURCE_TYPES = (
    "prior_publication", "archive", "rights_holder", "open_access",
    "public_domain", "author_original", "coauthor_permission",
)
_NOT_REQUIRED_SOURCES = ("public_domain", "author_original", "coauthor_permission")
_MOTIVATIONS = ("questioning", "replying", "editing", "commenting", "highlighting", "tagging")
_ANNOTATION_KINDS = ("proof_query", "author_annotation", "correction")
_ANNOTATION_STATUSES = ("open", "answered", "closed")
_BASES = ("stm_guidelines", "rightslink_license", "direct_grant", "open_license",
          "public_domain", "rights_statement", "in_house")
_REQUEST_LINKED_BASES = ("stm_guidelines", "rightslink_license", "direct_grant")
_CLEARING_ROUTES = ("rightslink", "ccc_marketplace", "plsclear", "email_permission", "web_form", "stm_automatic")
_REFERENCE_ORDER_ROUTES = ("rightslink", "ccc_marketplace", "plsclear")
_FORMATS = ("print", "electronic", "print_and_electronic")
_DECISIONS = ("accepted", "declined", "rewrite")
_RESPONSE_DECISIONS = ("granted", "denied", "partial")
_RESTRICTED_RIGHTS_STATEMENTS = ("NoC-CR", "NoC-NC", "NoC-OKLR", "InC-RUU", "UND", "CNE")
_BLOCKING_CLEARANCE_STATUSES = ("uncleared", "requested", "denied")
_TABLES = (
    "update_types", "rights_statements", "licenses", "image_license_models",
    "version_stages", "permission_types_of_use", "archive_access_conditions",
    "rights_holders", "stm_reuse_limits",
)
_ARCHIVE_PREFIXES = {"wellcome": "wcc-", "npg": "npg-", "si": "si-"}
_UNAVAILABLE_ARCHIVES = ("si",)
_OPEN_LICENSE_URIS = (
    "https://creativecommons.org/publicdomain/zero/1.0/",
    "https://creativecommons.org/publicdomain/mark/1.0/",
)
_OPERATOR = "production.rights@example-journal.org"
_INDEXING_LAG_HOURS = 6


def _ok(message_type: str, message: dict) -> dict:
    """Wrap a payload in the Crossref-style success envelope."""
    return {"status": "ok", "message-type": message_type, "message-version": "1.0.0", "message": message}


def _refuse(message_type: str, error: str, detail: Optional[str] = None) -> dict:
    """Wrap a refusal in the Crossref-style error envelope."""
    message = {"error": error}
    if detail:
        message["detail"] = detail
    return {"status": "error", "message-type": message_type, "message-version": "1.0.0", "message": message}


class JournalProductionRightsTracker:
    """Production system of record for one accepted journal article."""

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in ``self.config``."""
        self.config = JPRTState(**config)

    # -- internal helpers ---------------------------------------------------

    def _now(self) -> str:
        """Current environment time."""
        return self.config.current_time

    def _today(self) -> str:
        """Current environment date as YYYY-MM-DD."""
        return _iso_date(self._now())

    def _stamp(self) -> str:
        """Current environment timestamp."""
        return _iso_dt(_parse_dt(self._now()))

    def _journal_of(self, article: Article) -> Optional[Journal]:
        """Resolve the journal policy for an article."""
        return self.config.journals.get(article.journal_id)

    def _response_window(self, article: Article) -> int:
        """Permissions response window in days for an article's journal."""
        journal = self._journal_of(article)
        return journal.permissions_response_window_days if journal else 14

    def _proof_window_hours(self, article: Article) -> int:
        """Proof-correction window in hours for an article's journal."""
        journal = self._journal_of(article)
        return journal.proof_correction_window_hours if journal else 168

    def _next_id(self, kind: str, prefix: str, width: int, existing: dict) -> str:
        """Mint the next deterministic id for a countered collection."""
        number = int(self.config.counters.get(kind, 1))
        if number < 1:
            number = 1
        while "{}{:0{width}d}".format(prefix, number, width=width) in existing:
            number += 1
        self.config.counters[kind] = number + 1
        return "{}{:0{width}d}".format(prefix, number, width=width)

    def _next_annotation_id(self, *parts: str) -> str:
        """Mint a deterministic URN UUID annotation id."""
        number = int(self.config.counters.get("annotations", 1))
        if number < 1:
            number = 1
        while True:
            seed = "|".join(list(parts) + [str(number)])
            digest = hashlib.sha256(seed.encode("utf-8")).hexdigest()
            uid = "urn:uuid:{}-{}-{}-{}-{}".format(
                digest[0:8], digest[8:12], digest[12:16], digest[16:20], digest[20:32])
            if uid not in self.config.annotations:
                self.config.counters["annotations"] = number + 1
                return uid
            number += 1

    @staticmethod
    def _build_requestor(mapping: Optional[dict], fallback: Requestor) -> Optional[Requestor]:
        """Coerce a plain mapping into a Requestor, or None when it cannot be built."""
        if mapping is None:
            return fallback
        if not isinstance(mapping, dict):
            return None
        try:
            return Requestor(
                name="" if mapping.get("name") is None else str(mapping.get("name")),
                role=str(mapping.get("role") or "production_editor"),
                organisation="" if mapping.get("organisation") is None else str(mapping.get("organisation")),
                email="" if mapping.get("email") is None else str(mapping.get("email")),
            )
        except Exception:
            return None

    @staticmethod
    def _checksum(*parts) -> str:
        """Deterministic SHA-256 checksum over the given parts."""
        return hashlib.sha256("|".join(str(part) for part in parts).encode("utf-8")).hexdigest()

    def _download_url(self, version: ArticleVersion) -> str:
        """Deterministic signed download URL for a version."""
        digest = self._checksum("download", version.id, version.checksum_sha256)
        return "https://files.journalproduction.example/v1/versions/{}?token={}".format(version.id, digest[:24])

    def _bundle_token(self, version: ArticleVersion) -> str:
        """Deterministic proof bundle token for a version."""
        return "pb_" + self._checksum("bundle", version.id, version.checksum_sha256)[:10]

    def _event(self, article_id: str, date_type: str, iso_date: str, desc: str,
               origin: str, stage: Optional[str] = None, self_uri: Optional[str] = None) -> ArticleEvent:
        """Append an article history event."""
        event_id = self._next_id("article_events", "EV-", 4, self.config.article_events)
        event = ArticleEvent(
            id=event_id, article_id=article_id, date_type=date_type,
            iso_8601_date=iso_date, event_desc=desc, origin=origin,
            content_type=stage, self_uri=self_uri)
        self.config.article_events[event_id] = event
        return event

    def _versions_of(self, article_id: str) -> List[ArticleVersion]:
        """All versions of an article, ordered by id."""
        return [v for _, v in sorted(self.config.article_versions.items()) if v.article_id == article_id]

    def _items_of(self, article_id: str) -> List[ReproducedItem]:
        """All reproduced items of an article, ordered by id."""
        return [i for _, i in sorted(self.config.reproduced_items.items()) if i.article_id == article_id]

    def _requests_of(self, article_id: str) -> List[PermissionsRequest]:
        """All permissions requests of an article, ordered by id."""
        return [r for _, r in sorted(self.config.permissions_requests.items()) if r.article_id == article_id]

    def _annotations_of(self, article_id: str) -> List[Annotation]:
        """All annotations of an article, ordered by creation then id."""
        rows = [a for _, a in sorted(self.config.annotations.items()) if a.article_id == article_id]
        rows.sort(key=lambda a: (a.created, a.id))
        return rows

    def _latest_request(self, item_id: str) -> Optional[PermissionsRequest]:
        """The most recent permissions request for an item."""
        rows = [r for _, r in sorted(self.config.permissions_requests.items()) if r.item_id == item_id]
        rows.sort(key=lambda r: (r.request_date, r.id))
        return rows[-1] if rows else None

    def _open_request(self, item_id: str) -> Optional[PermissionsRequest]:
        """The currently open permissions request for an item, if any."""
        for request in self._requests_of_items(item_id):
            if request.status in ("draft", "sent", "awaiting_response"):
                return request
        return None

    def _requests_of_items(self, item_id: str) -> List[PermissionsRequest]:
        """All permissions requests for an item, ordered by id."""
        return [r for _, r in sorted(self.config.permissions_requests.items()) if r.item_id == item_id]

    def _gate(self, article_id: str) -> dict:
        """Compute the clearance gate summary for an article."""
        blockers = []
        cleared = 0
        not_required = 0
        for item in self._items_of(article_id):
            if item.clearance_status == "cleared":
                cleared += 1
                continue
            if item.clearance_status == "not_required" or not item.permission_required:
                not_required += 1
                continue
            request = self._latest_request(item.id)
            reason = {
                "uncleared": "no rights clearance recorded",
                "requested": "awaiting rights-holder response",
                "denied": "permission denied",
            }.get(item.clearance_status, "clearance incomplete")
            blockers.append({
                "item_id": item.id,
                "label": item.label,
                "clearance_status": item.clearance_status,
                "reason": reason,
                "request_id": request.id if request else None,
                "response_due": request.response_due if request else None,
            })
        return {
            "all_cleared": not blockers,
            "blocking_count": len(blockers),
            "blockers": blockers,
            "not_required_count": not_required,
            "cleared_count": cleared,
        }

    def _inventory_for(self, article_id: str) -> List[InventoryEntry]:
        """Derive the dated inventory rows for one article."""
        article = self.config.articles.get(article_id)
        if article is None:
            return []
        now = self._now()
        rows: List[InventoryEntry] = []
        if article.status == "proof_out" and article.proof_correction_deadline:
            due = article.proof_correction_deadline
            overdue = _parse_dt(due) < _parse_dt(now)
            rows.append(InventoryEntry(
                kind="proof_correction", article_id=article_id,
                counterparty=article.production_editor.name,
                due_at=due, days_remaining=_days_remaining(due, now), is_overdue=overdue,
                severity="warn" if overdue else "info", blocking=False))
        for request in self._requests_of(article_id):
            if request.status not in ("draft", "sent", "awaiting_response"):
                continue
            due = request.response_due
            overdue = _parse_dt(due) < _parse_dt(now)
            rows.append(InventoryEntry(
                kind="permissions_response", article_id=article_id, item_id=request.item_id,
                request_id=request.id, counterparty=request.rights_holder, due_at=due,
                days_remaining=_days_remaining(due, now), is_overdue=overdue,
                severity="blocking", blocking=True))
        for annotation in self._annotations_of(article_id):
            if annotation.kind != "proof_query" or annotation.status != "open":
                continue
            due = annotation.response_due_at
            overdue = bool(due) and _parse_dt(due) < _parse_dt(now)
            rows.append(InventoryEntry(
                kind="open_proof_query", article_id=article_id, annotation_id=annotation.id,
                counterparty=annotation.creator.name, due_at=due,
                days_remaining=_days_remaining(due, now) if due else None, is_overdue=overdue,
                severity="warn" if overdue else "info", blocking=False))
        for item in self._items_of(article_id):
            if item.clearance_status not in _BLOCKING_CLEARANCE_STATUSES or not item.permission_required:
                continue
            request = self._latest_request(item.id)
            due = request.response_due if request and request.status in ("draft", "sent", "awaiting_response") else None
            overdue = bool(due) and _parse_dt(due) < _parse_dt(now)
            rows.append(InventoryEntry(
                kind="clearance_blocker", article_id=article_id, item_id=item.id,
                request_id=request.id if request else None,
                counterparty=item.rights_holder or "", due_at=due,
                days_remaining=_days_remaining(due, now) if due else None, is_overdue=overdue,
                severity="blocking", blocking=True))
        return rows

    def _blocking_item_count(self, article_id: str) -> int:
        """Number of reproduced items currently blocking publication."""
        return sum(1 for item in self._items_of(article_id)
                   if item.permission_required and item.clearance_status in _BLOCKING_CLEARANCE_STATUSES)

    def _annotation_dict(self, annotation: Annotation) -> dict:
        """Serialise an annotation into its W3C/Readium JSON shape."""
        payload = annotation.model_dump()
        payload["@context"] = payload.pop("context")
        return payload

    def _reconciliation(self, article_id: str) -> dict:
        """Compute the two-ledger reconciliation counters for an article."""
        annotations = self._annotations_of(article_id)
        unanswered = sum(1 for a in annotations if a.kind == "proof_query" and a.status not in ("answered", "closed"))
        granted_without = 0
        for request in self._requests_of(article_id):
            if request.status in ("granted", "partial"):
                item = self.config.reproduced_items.get(request.item_id)
                if item is not None and item.clearance_status != "cleared":
                    granted_without += 1
        without_evidence = sum(1 for c in self.config.rights_clearances.values()
                               if c.article_id == article_id and not c.evidence_reference)
        return {
            "unanswered_queries": unanswered,
            "granted_responses_without_clearance": granted_without,
            "clearances_without_evidence": without_evidence,
        }

    def _auto_expire_requests(self) -> None:
        """Auto-transition stale awaiting_response rows to no_response."""
        today = self._today()
        for request in self.config.permissions_requests.values():
            if request.status in ("draft", "sent", "awaiting_response") and request.response_due < today:
                request.status = "no_response"

    def _refresh_update_index_status(self, article_id: Optional[str] = None) -> None:
        """Advance pending post-publication updates to indexed once the lag elapses."""
        now = _parse_dt(self._now())
        for update in self.config.post_publication_updates.values():
            if article_id is not None and update.article_id != article_id:
                continue
            if update.index_status != "pending" or not update.updated_at:
                continue
            if _parse_dt(_add_hours(update.updated_at, _INDEXING_LAG_HOURS)) <= now:
                update.index_status = "indexed"

    # -- tools --------------------------------------------------------------

    @tool
    def get_journal(self, issn: str) -> dict:
        """Resolve a journal and its production policy before starting production.

        Args:
            issn: ISSN-L of the journal matching ^\\d{4}-\\d{3}[\\dX]$.

        Returns:
            Dictionary with the Crossref-style envelope and the journal record.
        """
        if not isinstance(issn, str) or not re.match(r"^\d{4}-\d{3}[\dX]$", issn):
            return _refuse("journal", "INVALID_ISSN", "issn must match ^\\d{4}-\\d{3}[\\dX]$")
        journal = self.config.journals.get(issn)
        if journal is None:
            return _refuse("journal", "JOURNAL_NOT_FOUND")
        return _ok("journal", journal.model_dump())

    @tool
    def list_articles(self, status: Optional[str] = None, journal_id: Optional[str] = None,
                      due_before: Optional[str] = None, overdue_only: bool = False,
                      limit: int = 20, cursor: Optional[str] = None) -> dict:
        """The dated inventory of articles ordered by soonest due date.

        Args:
            status: Filter by article status.
            journal_id: Filter by journal id.
            due_before: Only articles whose next due date is before this ISO-8601 date.
            overdue_only: Only articles with an overdue inventory entry.
            limit: Page size.
            cursor: Opaque pagination cursor returned by a previous call.

        Returns:
            Dictionary with the Crossref-style envelope and a work-list message.
        """
        if due_before is not None and not _is_iso(due_before):
            return _refuse("work-list", "INVALID_DATE")
        offset = 0
        if cursor is not None:
            try:
                offset = int(cursor)
            except (TypeError, ValueError):
                return _refuse("work-list", "INVALID_CURSOR")
        if offset < 0:
            return _refuse("work-list", "INVALID_CURSOR")
        if not isinstance(limit, int) or limit < 1:
            limit = 20
        rows = []
        for article_id in sorted(self.config.articles):
            article = self.config.articles[article_id]
            if status is not None and article.status != status:
                continue
            if journal_id is not None and article.journal_id != journal_id:
                continue
            entries = self._inventory_for(article_id)
            dated = [entry for entry in entries if entry.due_at]
            dated.sort(key=lambda entry: (entry.due_at or "", entry.kind))
            next_due = dated[0] if dated else None
            if overdue_only and not any(entry.is_overdue for entry in entries):
                continue
            if due_before is not None and (next_due is None or not (next_due.due_at or "")[:10] <= due_before[:10]):
                continue
            rows.append({
                "article_id": article.id,
                "manuscript_number": article.manuscript_number,
                "title": article.title,
                "status": article.status,
                "next_due": {
                    "kind": next_due.kind,
                    "due_at": next_due.due_at,
                    "days_remaining": next_due.days_remaining,
                    "is_overdue": next_due.is_overdue,
                } if next_due else None,
                "blocking_count": self._blocking_item_count(article.id),
                "_sort": (next_due.due_at if next_due else "~", article.id),
            })
        rows.sort(key=lambda row: row["_sort"])
        total = len(rows)
        page = rows[offset:offset + limit]
        for row in page:
            row.pop("_sort", None)
        message = {"total-results": total, "items": page}
        if offset + limit < total:
            message["next-cursor"] = str(offset + limit)
        return _ok("work-list", message)

    @tool
    def get_article(self, article_id: str, include: Optional[str] = None) -> dict:
        """Read the article record and, via include, either ledger.

        Args:
            article_id: Article id matching ^JPRT-\\d{4}-\\d{6}$.
            include: Comma list of versions, items, queries, requests, clearances, events, updates.

        Returns:
            Dictionary with the Crossref-style envelope and the article message.
        """
        article = self.config.articles.get(article_id)
        if article is None:
            return _refuse("article", "ARTICLE_NOT_FOUND")
        wanted = []
        if include:
            for token in str(include).split(","):
                token = token.strip()
                if not token:
                    continue
                if token not in ("versions", "items", "queries", "requests", "clearances", "events", "updates"):
                    return _refuse("article", "INVALID_INCLUDE", token)
                wanted.append(token)
        payload = article.model_dump()
        if "versions" in wanted:
            payload["versions"] = [v.model_dump() for v in self._versions_of(article_id)]
        if "items" in wanted:
            payload["items"] = [i.model_dump() for i in self._items_of(article_id)]
        if "queries" in wanted:
            payload["queries"] = [self._annotation_dict(a) for a in self._annotations_of(article_id)]
        if "requests" in wanted:
            payload["requests"] = [r.model_dump() for r in self._requests_of(article_id)]
        if "clearances" in wanted:
            payload["clearances"] = [c.model_dump() for _, c in sorted(self.config.rights_clearances.items())
                                     if c.article_id == article_id]
        if "events" in wanted:
            payload["events"] = [e.model_dump() for _, e in sorted(self.config.article_events.items())
                                 if e.article_id == article_id]
        if "updates" in wanted:
            self._refresh_update_index_status(article_id)
            payload["updates"] = [u.model_dump() for _, u in sorted(self.config.post_publication_updates.items())
                                  if u.article_id == article_id]
        payload["reconciliation"] = self._reconciliation(article_id)
        return _ok("article", payload)

    @tool
    def start_production(self, article_id: str, production_editor: Optional[Dict[str, str]] = None,
                         proof_correction_deadline: Optional[str] = None,
                         notes: Optional[str] = None) -> dict:
        """Open production on an accepted article and anchor the dated inventory.

        Args:
            article_id: Article id.
            production_editor: Mapping with name, organisation and email of the counterparty editor.
            proof_correction_deadline: Explicit deadline; computed from the journal window when omitted.
            notes: Free-text production note recorded on the history event.

        Returns:
            Dictionary with the Crossref-style envelope and the updated article summary.
        """
        article = self.config.articles.get(article_id)
        if article is None:
            return _refuse("article", "ARTICLE_NOT_FOUND")
        if article.status != "accepted":
            return _refuse("article", "PRODUCTION_ALREADY_STARTED")
        editor = article.production_editor
        if production_editor is not None:
            if not isinstance(production_editor, dict):
                return _refuse("article", "INVALID_PRODUCTION_EDITOR")
            editor = ProductionEditor(
                name=str(production_editor.get("name", "")),
                organisation=str(production_editor.get("organisation", "")),
                email=str(production_editor.get("email", "")),
            )
            if not editor.name:
                return _refuse("article", "INVALID_PRODUCTION_EDITOR")
        deadline = proof_correction_deadline
        if deadline is not None:
            if not _is_iso(deadline):
                return _refuse("article", "INVALID_DATE")
        else:
            deadline = _add_hours(self._now(), self._proof_window_hours(article))
        journal = self._journal_of(article)
        delivery_days = journal.proofs_delivered_within_days if journal else 14
        article.production_editor = editor
        article.status = "in_copyediting"
        article.proof_correction_deadline = deadline
        article.updated_at = self._stamp()
        desc = "Production opened by {} ({})".format(editor.name or "editor", editor.organisation or "vendor")
        if notes:
            desc = "{}: {}".format(desc, notes)
        self._event(article.id, "received", article.received_date or self._today(),
                    "Manuscript received", "article")
        self._event(article.id, "accepted", article.accepted_date or self._today(),
                    desc, "article")
        return _ok("article", {
            "id": article.id,
            "status": article.status,
            "production_editor": article.production_editor.model_dump(),
            "proof_correction_deadline": article.proof_correction_deadline,
            "proof_expected_by": _add_days(article.accepted_date or self._today(), delivery_days),
        })

    @tool
    def register_article_version(self, article_id: str, stage: str, file_name: str,
                                 content_type: str = "application/pdf", byte_size: Optional[int] = None,
                                 page_count: Optional[int] = None, produced_by: Optional[str] = None,
                                 origin: str = "counterparty", revision: int = 0) -> dict:
        """Record a copyedited file or a proof version in the article ledger.

        Args:
            article_id: Article id.
            stage: JAV stage key, e.g. accepted-manuscript, proof, version-of-record.
            file_name: File name.
            content_type: MIME type.
            byte_size: File size in bytes (must be positive).
            page_count: Page count.
            produced_by: Typesetter/vendor or self.
            origin: article or counterparty.
            revision: Revision counter.

        Returns:
            Dictionary with the Crossref-style envelope and the created version.
        """
        article = self.config.articles.get(article_id)
        if article is None:
            return _refuse("article-version", "ARTICLE_NOT_FOUND")
        if stage not in self.config.version_stages:
            return _refuse("article-version", "INVALID_STAGE", str(stage))
        if origin not in ("article", "counterparty"):
            return _refuse("article-version", "INVALID_ORIGIN")
        if not isinstance(file_name, str) or not file_name.strip():
            return _refuse("article-version", "INVALID_FILE_NAME")
        if byte_size is None or not isinstance(byte_size, int) or byte_size <= 0:
            return _refuse("article-version", "INVALID_BYTE_SIZE")
        if page_count is not None and (not isinstance(page_count, int) or page_count <= 0):
            return _refuse("article-version", "INVALID_PAGE_COUNT")
        if not isinstance(revision, int) or revision < 0:
            return _refuse("article-version", "INVALID_REVISION")
        if article.received_date and self._today() < article.received_date:
            return _refuse("article-version", "INVALID_DATE", "version cannot predate the article received date")
        versions = self._versions_of(article_id)
        if stage == "version-of-record" and any(v.stage == "version-of-record" for v in versions):
            return _refuse("article-version", "VERSION_OF_RECORD_EXISTS")
        if stage == "version-of-record" and not any(v.stage == "proof" for v in versions):
            return _refuse("article-version", "STAGE_ORDER_CONFLICT", "no proof version exists")
        if stage == "proof":
            if article.status != "in_copyediting":
                return _refuse("article-version", "STAGE_ORDER_CONFLICT", "article is not in copyediting")
            if not any(v.stage == "accepted-manuscript" for v in versions):
                return _refuse("article-version", "STAGE_ORDER_CONFLICT", "no accepted-manuscript version exists")
        elif article.status not in ("accepted", "in_copyediting", "proof_out", "proof_returned", "ready_to_publish"):
            return _refuse("article-version", "STAGE_ORDER_CONFLICT", "article is past production")
        version_id = self._next_id("article_versions", "V-", 4, self.config.article_versions)
        now = self._now()
        vendor = produced_by
        if not vendor:
            vendor = "self" if origin == "article" else "typesetter"
        checksum = self._checksum(file_name, byte_size, content_type, article_id, stage, revision)
        version = ArticleVersion(
            id=version_id, article_id=article_id, stage=stage, revision=revision,
            file_name=file_name, content_type=content_type, byte_size=byte_size,
            checksum_sha256=checksum, page_count=page_count, produced_by=vendor,
            origin=origin, received_at=now, download_url=None, download_url_expires_at=None,
        )
        version.download_url = self._download_url(version)
        version.download_url_expires_at = _add_hours(now, 1)
        if stage == "proof":
            deadline = _add_hours(now, self._proof_window_hours(article))
            version.download_url_expires_at = _add_hours(now, 1)
            article.status = "proof_out"
            article.proof_out_at = now
            article.proof_correction_deadline = deadline
            article.version_stage_current = "proof"
            article.updated_at = self._stamp()
            self._event(article_id, "proof-out", self._today(),
                        "Proof {} issued to the corresponding author".format(file_name),
                        "counterparty", stage="proof")
        article.updated_at = self._stamp()
        self.config.article_versions[version_id] = version
        payload = version.model_dump()
        payload["article_status"] = article.status
        payload["proof_correction_deadline"] = article.proof_correction_deadline
        return _ok("article-version", payload)

    @tool
    def get_article_version(self, version_id: str, include_download_url: bool = True) -> dict:
        """Read a version's metadata, checksum and signed download URL.

        Args:
            version_id: Version id matching ^V-\\d{4}$.
            include_download_url: Whether to mint a signed download URL.

        Returns:
            Dictionary with the Crossref-style envelope and the version message.
        """
        version = self.config.article_versions.get(version_id)
        if version is None:
            return _refuse("article-version", "VERSION_NOT_FOUND")
        superseded = any(v.article_id == version.article_id and v.stage == version.stage
                         and v.revision > version.revision
                         for v in self.config.article_versions.values())
        if superseded:
            return _refuse("article-version", "VERSION_SUPERSEDED")
        payload = version.model_dump()
        if not include_download_url:
            payload["download_url"] = None
            payload["download_url_expires_at"] = None
        payload["annotation_count"] = sum(1 for a in self.config.annotations.values()
                                          if a.version_id == version_id)
        return _ok("article-version", payload)

    @tool
    def download_proof(self, version_id: str, purpose: str = "author_proofing",
                       override_reason: Optional[str] = None) -> dict:
        """Produce the proof bundle and the token that returning the proof requires.

        Args:
            version_id: Proof version id.
            purpose: Download purpose.
            override_reason: Required to download after the correction deadline.

        Returns:
            Dictionary with the Crossref-style envelope and the proof bundle.
        """
        version = self.config.article_versions.get(version_id)
        if version is None:
            return _refuse("proof-bundle", "VERSION_NOT_FOUND")
        article = self.config.articles.get(version.article_id)
        if article is None:
            return _refuse("proof-bundle", "ARTICLE_NOT_FOUND")
        if version.stage != "proof" or article.status != "proof_out":
            return _refuse("proof-bundle", "PROOF_NOT_OUT")
        now = self._now()
        deadline = article.proof_correction_deadline
        if deadline and _parse_dt(now) > _parse_dt(deadline) and not override_reason:
            return _refuse("proof-bundle", "PROOF_WINDOW_CLOSED")
        open_queries = [a for a in self._annotations_of(article.id)
                        if a.kind == "proof_query" and a.status == "open"]
        token = self._bundle_token(version)
        self.config.proof_bundles[token] = ProofBundle(
            token=token, version_id=version.id, article_id=article.id,
            checksum_sha256=version.checksum_sha256, issued_at=now)
        hours = int((_parse_dt(deadline) - _parse_dt(now)).total_seconds() / 3600) if deadline else 0
        return _ok("proof-bundle", {
            "version_id": version.id,
            "article_id": article.id,
            "download_url": self._download_url(version),
            "download_url_expires_at": version.download_url_expires_at,
            "content_type": version.content_type,
            "page_count": version.page_count,
            "checksum_sha256": version.checksum_sha256,
            "proof_bundle_token": token,
            "correction_deadline": deadline,
            "hours_to_deadline": hours,
            "open_query_count": len(open_queries),
            "queries": [{"number": a.number, "page": a.page, "motivation": a.motivation}
                        for a in open_queries],
        })

    @tool
    def list_annotations(self, article_id: str, version_id: Optional[str] = None,
                         origin: Optional[str] = None, motivation: Optional[str] = None,
                         status: Optional[str] = None, kind: Optional[str] = None,
                         limit: int = 20) -> dict:
        """Enumerate the counterparty proof queries and the article's own annotations.

        Args:
            article_id: Article id.
            version_id: Restrict to one version.
            origin: article or counterparty.
            motivation: Filter by W3C motivation.
            status: open | answered | closed.
            kind: proof_query | author_annotation | correction.
            limit: Page size.

        Returns:
            Dictionary with the Crossref-style envelope and an annotation-list message.
        """
        if article_id not in self.config.articles:
            return _refuse("annotation-list", "ARTICLE_NOT_FOUND")
        if not isinstance(limit, int) or limit < 1:
            limit = 20
        rows = []
        for annotation in self._annotations_of(article_id):
            if version_id is not None and annotation.version_id != version_id:
                continue
            if origin is not None and annotation.origin != origin:
                continue
            if motivation is not None and annotation.motivation != motivation:
                continue
            if status is not None and annotation.status != status:
                continue
            if kind is not None and annotation.kind != kind:
                continue
            rows.append(self._annotation_dict(annotation))
        return _ok("annotation-list", {"total-results": len(rows), "items": rows[:limit]})

    @tool
    def annotate_proof(self, version_id: str, target_source: str, selectors: Optional[list] = None,
                       motivation: str = "questioning", body: Optional[dict] = None,
                       page: Optional[str] = None, headings: Optional[list] = None,
                       parent_annotation_id: Optional[str] = None,
                       kind: str = "author_annotation", number: Optional[str] = None) -> dict:
        """Create a W3C annotation on a proof version.

        Args:
            version_id: Proof version being annotated.
            target_source: Resource of the proof, e.g. proof.pdf#page=3.
            selectors: At least one W3C selector (TextQuote, Css, TextPosition, Fragment, Progression).
            motivation: W3C motivation, e.g. questioning | replying | editing.
            body: Mapping with type, value, format, color, highlight, language and tags.
            page: Synthetic page or print equivalent.
            headings: Breadcrumb headings as [{level, txt}] items.
            parent_annotation_id: Parent query when replying.
            kind: proof_query | author_annotation | correction.
            number: Query label matching ^[A-Z]{2}\\d{1,3}$ when applicable.

        Returns:
            Dictionary with the Crossref-style envelope and the created annotation.
        """
        version = self.config.article_versions.get(version_id)
        if version is None:
            return _refuse("annotation", "VERSION_NOT_FOUND")
        article = self.config.articles.get(version.article_id)
        if article is None:
            return _refuse("annotation", "ARTICLE_NOT_FOUND")
        if version.is_returned:
            return _refuse("annotation", "PROOF_RETURNED")
        if motivation not in _MOTIVATIONS:
            return _refuse("annotation", "INVALID_MOTIVATION", str(motivation))
        if kind not in _ANNOTATION_KINDS:
            return _refuse("annotation", "INVALID_KIND", str(kind))
        if not isinstance(selectors, list) or not selectors:
            return _refuse("annotation", "INVALID_SELECTOR", "at least one selector is required")
        built_selectors: List[Selector] = []
        for raw in selectors:
            if not isinstance(raw, dict) or not raw.get("type"):
                return _refuse("annotation", "INVALID_SELECTOR", "each selector needs a type")
            refined = raw.get("refinedBy")
            refined_selector = None
            if isinstance(refined, dict):
                refined_selector = Selector(
                    type=str(refined.get("type", "")),
                    value=None if refined.get("value") is None else str(refined.get("value")),
                    start=refined.get("start") if isinstance(refined.get("start"), int) else None,
                    end=refined.get("end") if isinstance(refined.get("end"), int) else None,
                )
            built_selectors.append(Selector(
                type=str(raw.get("type")),
                value=None if raw.get("value") is None else str(raw.get("value")),
                prefix=None if raw.get("prefix") is None else str(raw.get("prefix")),
                exact=None if raw.get("exact") is None else str(raw.get("exact")),
                suffix=None if raw.get("suffix") is None else str(raw.get("suffix")),
                start=raw.get("start") if isinstance(raw.get("start"), int) else None,
                end=raw.get("end") if isinstance(raw.get("end"), int) else None,
                conformsTo=None if raw.get("conformsTo") is None else str(raw.get("conformsTo")),
                refinedBy=refined_selector,
            ))
        if not isinstance(body, dict):
            return _refuse("annotation", "INVALID_BODY", "a body mapping is required")
        value = str(body.get("value", "")).strip()
        if motivation in ("questioning", "replying") and not value:
            return _refuse("annotation", "INVALID_BODY", "a non-empty body value is required")
        if kind == "proof_query":
            if not isinstance(number, str) or not re.match(r"^[A-Z]{2}\d{1,3}$", number):
                return _refuse("annotation", "INVALID_NUMBER")
        elif number is not None and not re.match(r"^[A-Z]{2}\d{1,3}$", str(number)):
            return _refuse("annotation", "INVALID_NUMBER")
        if not isinstance(target_source, str) or not target_source:
            return _refuse("annotation", "TARGET_NOT_IN_PROOF")
        if not (target_source == version.file_name
                or target_source.startswith(version.file_name + "#")
                or target_source.startswith("OEBPS/")):
            return _refuse("annotation", "TARGET_NOT_IN_PROOF", target_source)
        parent = None
        if parent_annotation_id is not None:
            parent = self.config.annotations.get(parent_annotation_id)
            if parent is None:
                return _refuse("annotation", "ANNOTATION_NOT_FOUND")
        if parent is not None and parent.version_id != version.id:
            return _refuse("annotation", "TARGET_NOT_IN_PROOF", "parent belongs to another version")
        meta_headings: List[Heading] = []
        if isinstance(headings, list):
            for entry in headings:
                if isinstance(entry, dict):
                    meta_headings.append(Heading(
                        level=entry.get("level") if isinstance(entry.get("level"), int) else 1,
                        txt=str(entry.get("txt", ""))))
        tags = body.get("tags") if isinstance(body.get("tags"), list) else []
        origin = "counterparty" if kind == "proof_query" else "article"
        if origin == "counterparty":
            editor = article.production_editor
            creator = AnnotationCreator(
                id="mailto:{}".format(editor.email) if editor.email else "urn:agent:production-editor",
                type="Person", name=editor.name or "Production editor")
        else:
            author = article.corresponding_author
            creator = AnnotationCreator(
                id=author.orcid or ("mailto:{}".format(author.email) if author.email else "urn:agent:author"),
                type="Person", name=author.display_name() or "Corresponding author")
        now = self._now()
        annotation_id = self._next_annotation_id(version.id, kind, number or "na", str(len(self.config.annotations)))
        annotation = Annotation(
            id=annotation_id, context="http://www.w3.org/ns/anno.jsonld", type="Annotation",
            article_id=article.id, version_id=version.id, origin=origin, kind=kind,
            number=number, page=page,
            target=AnnotationTarget(source=target_source, selector=built_selectors,
                                    meta=TargetMeta(headings=meta_headings, page=page) if (meta_headings or page) else None),
            motivation=motivation,
            body=TextualBody(
                type=str(body.get("type", "TextualBody")), value=value,
                format=str(body.get("format", "text/plain")),
                color=None if body.get("color") is None else str(body.get("color")),
                highlight=None if body.get("highlight") is None else str(body.get("highlight")),
                language=None if body.get("language") is None else str(body.get("language")),
                tags=[str(t) for t in tags]),
            creator=creator, created=now, modified=now, status="open",
            response_due_at=article.proof_correction_deadline,
            parent_annotation_id=parent_annotation_id,
        )
        self.config.annotations[annotation_id] = annotation
        return _ok("annotation", self._annotation_dict(annotation))

    @tool
    def answer_proof_query(self, annotation_id: str, value: str, decision: str,
                           format: str = "text/plain", tags: Optional[List[str]] = None) -> dict:
        """Reply to a counterparty proof query and record the author's decision.

        Args:
            annotation_id: Parent query annotation id.
            value: Reply body text.
            decision: accepted | declined | rewrite.
            format: Body media type.
            tags: Optional body tags.

        Returns:
            Dictionary with the Crossref-style envelope and the reply annotation.
        """
        parent = self.config.annotations.get(annotation_id)
        if parent is None:
            return _refuse("annotation", "ANNOTATION_NOT_FOUND")
        if parent.kind != "proof_query":
            return _refuse("annotation", "NOT_A_QUERY")
        if parent.status != "open":
            return _refuse("annotation", "ALREADY_ANSWERED")
        if decision not in _DECISIONS:
            return _refuse("annotation", "INVALID_DECISION", str(decision))
        if not isinstance(value, str) or not value.strip():
            return _refuse("annotation", "INVALID_BODY", "a non-empty reply value is required")
        article = self.config.articles.get(parent.article_id)
        if article is None:
            return _refuse("annotation", "ARTICLE_NOT_FOUND")
        now = self._now()
        contact = article.corresponding_author
        respondent = contact.display_name() or "Corresponding author"
        reply_id = self._next_annotation_id(parent.version_id, "reply", annotation_id, str(len(self.config.annotations)))
        reply = Annotation(
            id=reply_id, context="http://www.w3.org/ns/anno.jsonld", type="Annotation",
            article_id=parent.article_id, version_id=parent.version_id, origin="article",
            kind="author_annotation", number=None, page=parent.page,
            target=parent.target, motivation="replying",
            body=TextualBody(type="TextualBody", value=value.strip(),
                             format=format or "text/plain",
                             language=(parent.body.language if parent.body else "en"),
                             tags=[str(t) for t in (tags or [])]),
            creator=AnnotationCreator(
                id=contact.orcid or ("mailto:{}".format(contact.email) if contact.email else "urn:agent:author"),
                type="Person", name=respondent),
            created=now, modified=now, status="answered",
            response_due_at=parent.response_due_at,
            parent_annotation_id=annotation_id,
            resolution=decision, responded_by=respondent, responded_at=now,
        )
        self.config.annotations[reply_id] = reply
        parent.status = "answered"
        parent.resolution = decision
        parent.responded_by = respondent
        parent.responded_at = now
        parent.modified = now
        return _ok("annotation", {
            "parent_annotation_id": annotation_id,
            "parent_status": parent.status,
            "resolution": decision,
            "responded_by": respondent,
            "responded_at": now,
            "reply": self._annotation_dict(reply),
        })

    @tool
    def return_corrected_proof(self, version_id: str, proof_bundle_token: str,
                               correction_summary: Optional[str] = None,
                               annotation_ids: Optional[List[str]] = None,
                               acknowledge_open_queries: bool = False,
                               no_corrections_confirmed: bool = False,
                               override_reason: Optional[str] = None) -> dict:
        """Return a corrected proof and reconcile the ledger against the queries.

        Args:
            version_id: Proof version being returned.
            proof_bundle_token: Token issued by download_proof.
            correction_summary: Summary of the corrections made.
            annotation_ids: Annotation ids constituting the corrections.
            acknowledge_open_queries: Allow the return with unanswered queries.
            no_corrections_confirmed: Confirm there were no corrections to make.
            override_reason: Reason for returning after the correction deadline.

        Returns:
            Dictionary with the Crossref-style envelope and the proof-return receipt.
        """
        version = self.config.article_versions.get(version_id)
        if version is None:
            return _refuse("proof-return", "VERSION_NOT_FOUND")
        article = self.config.articles.get(version.article_id)
        if article is None:
            return _refuse("proof-return", "ARTICLE_NOT_FOUND")
        if version.is_returned:
            gate = self._gate(article.id)
            return _ok("proof-return", {
                "article_id": article.id,
                "version_id": version.id,
                "returned_at": version.returned_at,
                "correction_deadline": article.proof_correction_deadline,
                "is_late_correction": article.is_late_correction,
                "corrections_supplied": 0,
                "no_corrections_confirmed": no_corrections_confirmed,
                "unanswered_query_count": self._reconciliation(article.id)["unanswered_queries"],
                "acknowledged_open_queries": False,
                "annotation_ids": [],
                "article_status": article.status,
                "clearance_gate": {"all_cleared": gate["all_cleared"],
                                   "blocking_count": gate["blocking_count"],
                                   "blockers": [b["item_id"] for b in gate["blockers"]]},
                "note": "corrected proof was already returned; no further effect applied",
            })
        if version.stage != "proof" or article.status != "proof_out":
            return _refuse("proof-return", "PROOF_NOT_OUT")
        bundle = self.config.proof_bundles.get(proof_bundle_token or "")
        if bundle is None or bundle.version_id != version.id:
            return _refuse("proof-return", "STALE_PROOF_BUNDLE")
        if bundle.checksum_sha256 != version.checksum_sha256:
            return _refuse("proof-return", "CHECKSUM_MISMATCH")
        supplied = [str(a) for a in (annotation_ids or [])]
        if not supplied and not no_corrections_confirmed:
            return _refuse("proof-return", "NO_CHANGES_SUPPLIED")
        for annotation_id in supplied:
            if annotation_id not in self.config.annotations:
                return _refuse("proof-return", "ANNOTATION_NOT_FOUND", annotation_id)
        open_queries = [a for a in self._annotations_of(article.id)
                        if a.kind == "proof_query" and a.status not in ("answered", "closed")]
        if open_queries and not acknowledge_open_queries:
            return _refuse("proof-return", "OPEN_QUERIES", str(len(open_queries)))
        now = self._now()
        deadline = article.proof_correction_deadline
        is_late = bool(deadline) and _parse_dt(now) > _parse_dt(deadline)
        version.is_returned = True
        version.returned_at = now
        article.proof_returned_at = now
        article.is_late_correction = is_late
        gate_before = self._gate(article.id)
        article.status = "ready_to_publish" if gate_before["all_cleared"] else "proof_returned"
        article.updated_at = self._stamp()
        description = correction_summary or "Corrected proof returned"
        if override_reason:
            description = "{} (override: {})".format(description, override_reason)
        self._event(article.id, "proof-returned", self._today(), description,
                    "article", stage="proof")
        gate = self._gate(article.id)
        return _ok("proof-return", {
            "article_id": article.id,
            "version_id": version.id,
            "returned_at": now,
            "correction_deadline": deadline,
            "is_late_correction": is_late,
            "corrections_supplied": len(supplied),
            "no_corrections_confirmed": bool(no_corrections_confirmed),
            "unanswered_query_count": len(open_queries),
            "acknowledged_open_queries": bool(acknowledge_open_queries),
            "annotation_ids": supplied,
            "article_status": article.status,
            "clearance_gate": {"all_cleared": gate["all_cleared"],
                               "blocking_count": gate["blocking_count"],
                               "blockers": [b["item_id"] for b in gate["blockers"]]},
        })

    @tool
    def register_reproduced_item(self, article_id: str, item_type: str = "fig",
                                 label: Optional[str] = None, caption: Optional[str] = None,
                                 section: Optional[str] = None, portion: Optional[str] = None,
                                 source_type: Optional[str] = None, source_work: Optional[dict] = None,
                                 rights_holder: Optional[str] = None, rights_statement_uri: Optional[str] = None,
                                 license_uri: Optional[str] = None, license_model: Optional[str] = None,
                                 requires_display_permission: Optional[bool] = None) -> dict:
        """Add a third-party object to the article ledger and derive its clearance need.

        Args:
            article_id: Article id.
            item_type: JATS4R permissions item type.
            label: Display label, unique per article.
            caption: Caption text.
            section: Locator within the article.
            portion: Part-publication descriptor.
            source_type: prior_publication | archive | rights_holder | open_access | public_domain | author_original | coauthor_permission.
            source_work: Mapping with title, doi, isbn_issn, publication, publisher, year, volume, pages and optional archive_image_id.
            rights_holder: Rights holder name.
            rights_statement_uri: RightsStatements.org URI.
            license_uri: Canonical license URI.
            license_model: Image license model key.
            requires_display_permission: Explicit override for permission_required; it cannot disable a requirement imposed by a non-reuse-permitting archive access condition.

        Returns:
            Dictionary with the Crossref-style envelope and the created item.
        """
        article = self.config.articles.get(article_id)
        if article is None:
            return _refuse("reproduced-item", "ARTICLE_NOT_FOUND")
        if item_type not in _ITEM_TYPES:
            return _refuse("reproduced-item", "INVALID_ITEM_TYPE", str(item_type))
        if source_type not in _SOURCE_TYPES:
            return _refuse("reproduced-item", "INVALID_SOURCE_TYPE", str(source_type))
        if not isinstance(label, str) or not label.strip():
            return _refuse("reproduced-item", "INVALID_LABEL")
        for item in self._items_of(article_id):
            if item.label == label:
                return _refuse("reproduced-item", "DUPLICATE_LABEL")
        if license_model is not None and license_model not in self.config.image_license_models:
            return _refuse("reproduced-item", "INVALID_LICENSE_MODEL", str(license_model))
        work: Optional[SourceWork] = None
        if source_work is not None:
            if not isinstance(source_work, dict):
                return _refuse("reproduced-item", "INVALID_SOURCE_WORK")
            year = source_work.get("year")
            work = SourceWork(
                title=str(source_work.get("title", "")),
                doi=None if source_work.get("doi") is None else str(source_work.get("doi")),
                isbn_issn=None if source_work.get("isbn_issn") is None else str(source_work.get("isbn_issn")),
                publication=None if source_work.get("publication") is None else str(source_work.get("publication")),
                publisher=None if source_work.get("publisher") is None else str(source_work.get("publisher")),
                year=year if isinstance(year, int) else None,
                volume=None if source_work.get("volume") is None else str(source_work.get("volume")),
                pages=None if source_work.get("pages") is None else str(source_work.get("pages")),
                archive_image_id=None if source_work.get("archive_image_id") is None else str(source_work.get("archive_image_id")),
            )
        archive_id = work.archive_image_id if work else None
        archive_image = None
        if archive_id:
            archive_image = self.config.archive_images.get(archive_id)
            if archive_image is None:
                return _refuse("reproduced-item", "IMAGE_NOT_FOUND", archive_id)
        archive_permits_reuse = False
        if archive_image is not None:
            conditions = archive_image.thumbnail.accessConditions or []
            status = ""
            for condition in conditions:
                if condition.status:
                    status = str(condition.status.get("id", ""))
                    break
            table = self.config.archive_access_conditions.get(status)
            archive_permits_reuse = bool(table.permits_reuse) if table is not None else False
        access_forced_required = archive_image is not None and not archive_permits_reuse
        if requires_display_permission is False and access_forced_required:
            return _refuse("reproduced-item", "PERMISSION_REQUIRED_BY_ACCESS_CONDITION",
                           "the archive access condition does not permit reuse")
        if access_forced_required:
            permission_required = True
        elif requires_display_permission is not None:
            permission_required = bool(requires_display_permission)
        elif source_type in _NOT_REQUIRED_SOURCES:
            permission_required = False
        elif license_uri in _OPEN_LICENSE_URIS:
            permission_required = False
        elif archive_image is not None:
            permission_required = False
        else:
            permission_required = True
        resolved_license = license_uri
        resolved_statement = rights_statement_uri
        resolved_holder = rights_holder
        resolved_model = license_model
        credit_line = None
        if archive_image is not None:
            thumb = archive_image.thumbnail
            credit_line = thumb.credit
            if resolved_license is None and thumb.license:
                resolved_license = thumb.license.get("url") or None
            if resolved_statement is None and thumb.license:
                candidate = thumb.license.get("url") or ""
                if candidate.startswith("http://rightsstatements.org/vocab/"):
                    resolved_statement = candidate
            if resolved_model is None and permission_required:
                resolved_model = "rights-managed"
        journal = self._journal_of(article)
        if resolved_model is None and permission_required:
            resolved_model = journal.default_license_model if journal else "all-rights-reserved"
        clearance_status = "not_required" if not permission_required else "uncleared"
        item_id = self._next_id("reproduced_items", "RI-", 3, self.config.reproduced_items)
        item = ReproducedItem(
            id=item_id, article_id=article_id, item_type=item_type, label=label.strip(),
            caption_xml=caption, section=section, portion=portion, source_type=source_type,
            source_work=work, source_archive_image_id=archive_id,
            rights_holder=resolved_holder, rights_holder_id=resolved_holder,
            credit_line=credit_line, rights_statement_uri=resolved_statement,
            license_uri=resolved_license, license_model=resolved_model,
            permission_required=bool(permission_required), clearance_status=clearance_status,
            clearance_id=None, created_at=self._now(),
        )
        self.config.reproduced_items[item_id] = item
        return _ok("reproduced-item", item.model_dump())

    @tool
    def list_reproduced_items(self, article_id: str, clearance_status: Optional[str] = None,
                              item_type: Optional[str] = None, limit: int = 20) -> dict:
        """The clearance-blocker inventory for an article.

        Args:
            article_id: Article id.
            clearance_status: uncleared | requested | cleared | denied | not_required.
            item_type: Filter by item type.
            limit: Page size.

        Returns:
            Dictionary with the Crossref-style envelope and the item list.
        """
        if article_id not in self.config.articles:
            return _refuse("reproduced-item-list", "ARTICLE_NOT_FOUND")
        if not isinstance(limit, int) or limit < 1:
            limit = 20
        now = self._now()
        rows = []
        for item in self._items_of(article_id):
            if clearance_status is not None and item.clearance_status != clearance_status:
                continue
            if item_type is not None and item.item_type != item_type:
                continue
            request = self._latest_request(item.id)
            due = request.response_due if request else None
            blocks = item.permission_required and item.clearance_status in _BLOCKING_CLEARANCE_STATUSES
            rows.append({
                "id": item.id,
                "label": item.label,
                "item_type": item.item_type,
                "clearance_status": item.clearance_status,
                "permission_required": item.permission_required,
                "blocks_publication": blocks,
                "request_id": request.id if request else None,
                "request_status": request.status if request else None,
                "response_due": due,
                "days_remaining": _days_remaining(due, now) if due else None,
                "is_overdue": bool(due) and _parse_dt(due) < _parse_dt(now),
            })
        return _ok("reproduced-item-list", {"total-results": len(rows), "items": rows[:limit]})

    @tool
    def search_archive_images(self, query: Optional[str] = None, archive: Optional[str] = None,
                              license: Optional[str] = None, access_status: Optional[str] = None,
                              color: Optional[str] = None, page: int = 1, page_size: int = 10,
                              sort: Optional[str] = None) -> dict:
        """Discover valid archive image identifiers and their rights metadata.

        Args:
            query: Free-text search query.
            archive: Archive identifier (wellcome, npg, si).
            license: Filter by license id, e.g. cc-by.
            access_status: Filter by access-condition status, e.g. permission-required.
            color: Filter by dominant colour.
            page: Page number.
            page_size: Results per page.
            sort: Sort order (default ascending id, '-id' for descending).

        Returns:
            Dictionary with the Crossref-style envelope and a ResultList message.
        """
        if archive is not None and archive not in _ARCHIVE_PREFIXES:
            return _refuse("archive-image-list", "UNKNOWN_ARCHIVE", str(archive))
        if archive is not None and archive in _UNAVAILABLE_ARCHIVES:
            return _refuse("archive-image-list", "ARCHIVE_UNAVAILABLE", str(archive))
        if not isinstance(page, int) or page < 1:
            page = 1
        if not isinstance(page_size, int) or page_size < 1:
            page_size = 10
        results = []
        for image_id in sorted(self.config.archive_images):
            image = self.config.archive_images[image_id]
            if archive is not None and not image_id.startswith(_ARCHIVE_PREFIXES[archive]):
                continue
            if query is not None:
                haystack = "{} {}".format(image.id, image.source.title).lower()
                if str(query).lower() not in haystack:
                    continue
            thumbnail = image.thumbnail
            if license is not None:
                license_id = (thumbnail.license or {}).get("id", "")
                if license_id != license:
                    continue
            if color is not None and image.averageColor.lower() != str(color).lower():
                continue
            if access_status is not None:
                statuses = []
                for condition in list(thumbnail.accessConditions) + [c for loc in image.locations for c in loc.accessConditions]:
                    if condition.status:
                        statuses.append(str(condition.status.get("id", "")))
                if access_status not in statuses:
                    continue
            results.append(image)
        if sort == "-id":
            results.sort(key=lambda img: img.id, reverse=True)
        buckets: Dict[str, int] = {}
        for image in results:
            license_ref = image.thumbnail.license or {}
            license_id = str(license_ref.get("id", ""))
            if license_id:
                buckets[license_id] = buckets.get(license_id, 0) + 1
        total = len(results)
        start = (page - 1) * page_size
        window = results[start:start + page_size]
        total_pages = (total + page_size - 1) // page_size if total else 0
        message = {
            "type": "ResultList",
            "pageSize": page_size,
            "totalPages": total_pages,
            "totalResults": total,
            "results": [{
                "id": image.id,
                "type": image.type,
                "thumbnail": image.thumbnail.model_dump(),
                "aspectRatio": image.aspectRatio,
                "averageColor": image.averageColor,
                "source": image.source.model_dump(),
            } for image in window],
            "aggregations": {
                "license": {
                    "buckets": [{
                        "data": {"id": key, "label": (self.config.licenses.get(key).label
                                                      if key in self.config.licenses else key)},
                        "count": buckets[key],
                        "type": "AggregationBucket",
                    } for key in sorted(buckets)],
                    "type": "Aggregation",
                }
            },
        }
        if start + page_size < total:
            message["nextPage"] = "https://api.journalproduction.example/v1/archive-images?page={}".format(page + 1)
        return _ok("archive-image-list", message)

    @tool
    def get_archive_image(self, image_id: str) -> dict:
        """Fetch one archive image's full record, credit, license and access status.

        Args:
            image_id: Archive image id.

        Returns:
            Dictionary with the Crossref-style envelope and the archive image.
        """
        image = self.config.archive_images.get(image_id)
        if image is None:
            return _refuse("archive-image", "IMAGE_NOT_FOUND")
        statuses = []
        for condition in image.thumbnail.accessConditions:
            if condition.status:
                statuses.append(str(condition.status.get("id", "")))
        if "unavailable" in statuses:
            return _refuse("archive-image", "IMAGE_WITHDRAWN")
        return _ok("archive-image", image.model_dump())

    @tool
    def submit_permissions_request(self, item_id: str, rights_holder: str, type_of_use: str,
                                   portion: str, format: str = "print_and_electronic",
                                   territory: str = "World", duration: str = "life of the edition",
                                   language: str = "all languages", number_of_copies: int = 1,
                                   circulation: Optional[str] = None,
                                   requestor: Optional[Dict[str, str]] = None,
                                   clearing_route: Optional[str] = None) -> dict:
        """Raise the counterparty permissions request against a reproduced item.

        Args:
            item_id: Reproduced item id.
            rights_holder: Rights holder name.
            type_of_use: Key of permission_types_of_use.
            portion: Requested portion.
            format: print | electronic | print_and_electronic.
            territory: Territory.
            duration: Duration / validity.
            language: Language.
            number_of_copies: Number of copies.
            circulation: Circulation.
            requestor: Mapping with name, role, organisation and email; defaults to the production editor.
            clearing_route: rightslink | ccc_marketplace | plsclear | email_permission | web_form | stm_automatic.

        Returns:
            Dictionary with the Crossref-style envelope and the created request.
        """
        item = self.config.reproduced_items.get(item_id)
        if item is None:
            return _refuse("permission-request", "ITEM_NOT_FOUND")
        article = self.config.articles.get(item.article_id)
        if article is None:
            return _refuse("permission-request", "ARTICLE_NOT_FOUND")
        if item.clearance_status == "not_required" or not item.permission_required:
            return _refuse("permission-request", "CLEARANCE_NOT_REQUIRED")
        if item.clearance_status == "cleared":
            return _refuse("permission-request", "CLEARANCE_EXISTS")
        if self._open_request(item_id) is not None:
            return _refuse("permission-request", "REQUEST_ALREADY_OPEN")
        if not isinstance(rights_holder, str) or not rights_holder.strip():
            return _refuse("permission-request", "INVALID_RIGHTS_HOLDER")
        if type_of_use not in self.config.permission_types_of_use:
            return _refuse("permission-request", "INVALID_TYPE_OF_USE", str(type_of_use))
        if format not in _FORMATS:
            return _refuse("permission-request", "INVALID_FORMAT", str(format))
        if not isinstance(portion, str) or not portion.strip():
            return _refuse("permission-request", "INVALID_PORTION")
        if not isinstance(number_of_copies, int) or number_of_copies < 0:
            return _refuse("permission-request", "INVALID_NUMBER_OF_COPIES")
        holder = self.config.rights_holders.get(rights_holder)
        route = clearing_route
        if route is None:
            route = holder.clearing_route if holder else "email_permission"
        if route not in _CLEARING_ROUTES:
            return _refuse("permission-request", "INVALID_ROUTE", str(route))
        editor = article.production_editor
        contact = self._build_requestor(requestor, Requestor(
            name=editor.name, role="production_editor",
            organisation=editor.organisation, email=editor.email))
        if contact is None:
            return _refuse("permission-request", "INVALID_REQUESTOR")
        prior = self._latest_request(item_id)
        counter_before = self.config.counters.get("permissions_requests", 1)
        new_id = self._next_id("permissions_requests", "PR-", 4, self.config.permissions_requests)
        try:
            request = PermissionsRequest(
                id=new_id, item_id=item_id, article_id=item.article_id, requestor=contact,
                request_date=self._today(), rights_holder=rights_holder,
                rights_holder_id=rights_holder,
                source_publication=SourcePublication(
                    title=(item.source_work.publication or item.source_work.title) if item.source_work else "",
                    publication_type="journal",
                    isbn_issn=item.source_work.isbn_issn if item.source_work else None,
                    doi=item.source_work.doi if item.source_work else None,
                    year=item.source_work.year if item.source_work else None,
                    publisher=item.source_work.publisher if item.source_work else None,
                ),
                portion=portion, type_of_use=type_of_use, format=format,
                number_of_copies=number_of_copies, circulation=circulation,
                territory=territory, language=language, duration=duration,
                response_due=_add_days(self._today(), self._response_window(article)),
                status="awaiting_response", origin="counterparty",
                order_reference_number=("{:09d}".format(600000000 + int(new_id.split("-")[1]))
                                        if route in _REFERENCE_ORDER_ROUTES else None),
                fee_amount=0.0, currency="USD", clearing_route=route,
                resend_of=prior.id if prior is not None else None,
            )
        except Exception:
            self.config.counters["permissions_requests"] = counter_before
            return _refuse("permission-request", "INVALID_REQUEST")
        item.clearance_status = "requested"
        self.config.permissions_requests[new_id] = request
        payload = request.model_dump()
        payload["response_window_days"] = self._response_window(article)
        payload["item_clearance_status"] = item.clearance_status
        return _ok("permission-request", payload)

    @tool
    def list_permissions_requests(self, status: Optional[str] = None, rights_holder: Optional[str] = None,
                                  article_id: Optional[str] = None, due_before: Optional[str] = None,
                                  overdue_only: bool = False, limit: int = 20) -> dict:
        """The permissions response-window inventory, expiring stale rows on read.

        Args:
            status: Filter by request status.
            rights_holder: Filter by rights holder.
            article_id: Filter by article.
            due_before: Only requests due before this ISO-8601 date.
            overdue_only: Only overdue requests.
            limit: Page size.

        Returns:
            Dictionary with the Crossref-style envelope and the request list.
        """
        if due_before is not None and not _is_iso(due_before):
            return _refuse("permission-request-list", "INVALID_DATE")
        if not isinstance(limit, int) or limit < 1:
            limit = 20
        self._auto_expire_requests()
        now = self._now()
        rows = []
        for request_id in sorted(self.config.permissions_requests):
            request = self.config.permissions_requests[request_id]
            if status is not None and request.status != status:
                continue
            if rights_holder is not None and request.rights_holder != rights_holder:
                continue
            if article_id is not None and request.article_id != article_id:
                continue
            overdue = _parse_dt(request.response_due) < _parse_dt(now)
            if overdue_only and not overdue:
                continue
            if due_before is not None and request.response_due > _iso_date(due_before):
                continue
            blocking = request.status in ("draft", "sent", "awaiting_response", "no_response")
            rows.append({
                "id": request.id,
                "kind": "permissions_response",
                "article_id": request.article_id,
                "item_id": request.item_id,
                "counterparty": request.rights_holder,
                "clearing_route": request.clearing_route,
                "type_of_use": request.type_of_use,
                "portion": request.portion,
                "request_date": request.request_date,
                "response_due": request.response_due,
                "days_remaining": _days_remaining(request.response_due, now),
                "is_overdue": overdue,
                "severity": "blocking" if blocking else "info",
                "blocking": blocking,
                "status": request.status,
            })
        rows.sort(key=lambda row: (row["response_due"], row["id"]))
        return _ok("permission-request-list", {"total-results": len(rows), "items": rows[:limit]})

    @tool
    def record_permissions_response(self, request_id: str, decision: str,
                                    granted_terms: Optional[dict] = None,
                                    exclusions: Optional[List[str]] = None,
                                    credit_line_required: bool = False, fee_amount: float = 0,
                                    currency: str = "USD", order_reference_number: Optional[str] = None,
                                    note: Optional[str] = None, received_at: Optional[str] = None) -> dict:
        """Record the inbound rights-holder answer to a permissions request.

        Args:
            request_id: Permissions request id.
            decision: granted | denied | partial.
            granted_terms: Mapping with territory, format, language, duration, number_of_copies, circulation.
            exclusions: Verbatim exclusions from the licence.
            credit_line_required: Whether the holder requires a credit line.
            fee_amount: Fee charged.
            currency: ISO-4217 currency.
            order_reference_number: Order reference number.
            note: Required when the response is late.
            received_at: Response datetime.

        Returns:
            Dictionary with the Crossref-style envelope and the response message.
        """
        request = self.config.permissions_requests.get(request_id)
        if request is None:
            return _refuse("permission-response", "REQUEST_NOT_FOUND")
        if request.status in ("granted", "denied", "partial"):
            return _refuse("permission-response", "REQUEST_ALREADY_RESOLVED")
        if request.status in ("expired", "cancelled"):
            return _refuse("permission-response", "REQUEST_EXPIRED")
        if decision not in _RESPONSE_DECISIONS:
            return _refuse("permission-response", "INVALID_DECISION", str(decision))
        if granted_terms is not None and not isinstance(granted_terms, dict):
            return _refuse("permission-response", "INVALID_GRANTED_TERMS")
        if exclusions is not None and not isinstance(exclusions, list):
            return _refuse("permission-response", "INVALID_EXCLUSIONS")
        if not isinstance(fee_amount, (int, float)) or fee_amount < 0:
            return _refuse("permission-response", "INVALID_FEE")
        now = self._now()
        late = _parse_dt(now) > _parse_dt(request.response_due)
        if late and not (note and str(note).strip()):
            return _refuse("permission-response", "NOTE_REQUIRED", "a note is required for a late response")
        terms = None
        if granted_terms:
            copies = granted_terms.get("number_of_copies")
            terms = GrantedTerms(
                territory=None if granted_terms.get("territory") is None else str(granted_terms.get("territory")),
                format=None if granted_terms.get("format") is None else str(granted_terms.get("format")),
                language=None if granted_terms.get("language") is None else str(granted_terms.get("language")),
                duration=None if granted_terms.get("duration") is None else str(granted_terms.get("duration")),
                number_of_copies=copies if isinstance(copies, int) else None,
                circulation=None if granted_terms.get("circulation") is None else str(granted_terms.get("circulation")),
            )
        responded_at = received_at or now
        try:
            decision_row = ResponseDecision(
                responded_at=responded_at, decision=decision, granted_terms=terms,
                exclusions=[str(e) for e in (exclusions or [])],
                credit_line_required=bool(credit_line_required), origin="counterparty")
        except Exception:
            return _refuse("permission-response", "INVALID_RESPONSE")
        request.status = decision
        request.response = decision_row
        if order_reference_number:
            request.order_reference_number = order_reference_number
        request.fee_amount = float(fee_amount)
        request.currency = currency
        if note:
            request.notes = note
        item = self.config.reproduced_items.get(request.item_id)
        if item is not None and decision == "denied":
            item.clearance_status = "denied"
        return _ok("permission-response", {
            "request_id": request.id,
            "status": request.status,
            "late_response": late,
            "resolved_at": request.response.responded_at,
            "response": request.response.model_dump(),
            "order_reference_number": request.order_reference_number,
            "fee_amount": request.fee_amount,
            "currency": request.currency,
            "item_clearance_status": item.clearance_status if item else None,
        })

    @tool
    def record_rights_clearance(self, item_id: str, basis: str, rights_holder: str,
                                permissions_request_id: Optional[str] = None,
                                rights_statement_uri: Optional[str] = None,
                                license_uri: Optional[str] = None, license_model: Optional[str] = None,
                                territory: str = "World", duration: str = "life of the edition",
                                credit_line: Optional[str] = None, evidence_reference: Optional[str] = None,
                                restrictions: Optional[List[str]] = None, fee_amount: float = 0,
                                currency: str = "USD", granted_at: Optional[str] = None) -> dict:
        """Record the article-ledger clearance for a reproduced item.

        Args:
            item_id: Reproduced item id.
            basis: stm_guidelines | rightslink_license | direct_grant | open_license | public_domain | rights_statement | in_house.
            rights_holder: Rights holder name.
            permissions_request_id: Linked request; required for stm_guidelines/rightslink_license/direct_grant.
            rights_statement_uri: RightsStatements.org URI.
            license_uri: Canonical license URI.
            license_model: Image license model key.
            territory: Territory.
            duration: Duration.
            credit_line: Credit line copied onto the item.
            evidence_reference: Order reference, permission letter ref or agreement id.
            restrictions: Restriction strings.
            fee_amount: Fee amount.
            currency: ISO-4217 currency.
            granted_at: Grant date.

        Returns:
            Dictionary with the Crossref-style envelope and the clearance message.
        """
        item = self.config.reproduced_items.get(item_id)
        if item is None:
            return _refuse("rights-clearance", "ITEM_NOT_FOUND")
        article = self.config.articles.get(item.article_id)
        if article is None:
            return _refuse("rights-clearance", "ARTICLE_NOT_FOUND")
        if item.clearance_id is not None or item.clearance_status == "cleared":
            return _refuse("rights-clearance", "CLEARANCE_EXISTS")
        if basis not in _BASES:
            return _refuse("rights-clearance", "INVALID_BASIS", str(basis))
        if not isinstance(credit_line, str) or not credit_line.strip():
            return _refuse("rights-clearance", "MISSING_CREDIT_LINE")
        if restrictions is not None and not isinstance(restrictions, list):
            return _refuse("rights-clearance", "INVALID_RESTRICTIONS")
        if not isinstance(fee_amount, (int, float)) or fee_amount < 0:
            return _refuse("rights-clearance", "INVALID_FEE")
        if license_model is not None and license_model not in self.config.image_license_models:
            return _refuse("rights-clearance", "INVALID_LICENSE_MODEL", str(license_model))
        linked = None
        if basis in _REQUEST_LINKED_BASES:
            if not permissions_request_id:
                return _refuse("rights-clearance", "CLOSING_REQUEST_REQUIRED")
            linked = self.config.permissions_requests.get(permissions_request_id)
            if linked is None or linked.item_id != item_id:
                return _refuse("rights-clearance", "CLOSING_REQUEST_REQUIRED")
            if linked.status not in ("granted", "partial"):
                return _refuse("rights-clearance", "CLOSING_REQUEST_REQUIRED")
        elif permissions_request_id is not None:
            linked = self.config.permissions_requests.get(permissions_request_id)
            if linked is None or linked.item_id != item_id:
                return _refuse("rights-clearance", "CLOSING_REQUEST_REQUIRED")
        resolved_evidence = evidence_reference
        if not resolved_evidence and linked is not None:
            resolved_evidence = linked.order_reference_number
        if basis in _REQUEST_LINKED_BASES and not resolved_evidence:
            return _refuse("rights-clearance", "CLOSING_REQUEST_REQUIRED", "evidence reference missing")
        if basis != "stm_guidelines" and not (license_uri or rights_statement_uri):
            return _refuse("rights-clearance", "MISSING_RIGHTS_URI")
        resolved_restrictions = [str(r) for r in (restrictions or [])]
        restricted_statement = None
        if rights_statement_uri:
            for code in _RESTRICTED_RIGHTS_STATEMENTS:
                if rights_statement_uri == _RIGHTS_STATEMENT_URIS.get(code):
                    restricted_statement = code
                    break
        if (restricted_statement or basis == "public_domain") and not resolved_restrictions:
            return _refuse("rights-clearance", "MISSING_RESTRICTIONS",
                           "a restrictions note is required for this rights statement or basis")
        stm_count = None
        if basis == "stm_guidelines":
            holder = self.config.rights_holders.get(rights_holder)
            if holder is None or not holder.stm_signatory:
                return _refuse("rights-clearance", "NOT_AN_STM_SIGNATORY", str(rights_holder))
            limit = self.config.stm_reuse_limits.get("journal_article")
            count = 1 + sum(1 for c in self.config.rights_clearances.values()
                            if c.article_id == item.article_id and c.basis == "stm_guidelines")
            if limit is not None and limit.max_figures_including_tables is not None:
                if count > limit.max_figures_including_tables:
                    return _refuse("rights-clearance", "STM_LIMIT_EXCEEDED")
            stm_count = count
        clearance_id = self._next_id("rights_clearances", "RC-", 4, self.config.rights_clearances)
        now = self._now()
        clearance = RightsClearance(
            id=clearance_id, item_id=item_id, article_id=item.article_id, basis=basis,
            permissions_request_id=linked.id if linked is not None else None,
            rights_holder=rights_holder,
            rights_statement_uri=rights_statement_uri, license_uri=license_uri,
            license_model=license_model, granted_at=granted_at or self._today(),
            territory=territory, duration=duration, credit_line=credit_line,
            evidence_reference=resolved_evidence or "",
            fee_amount=float(fee_amount), currency=currency,
            restrictions=resolved_restrictions, stm_volume_figure_count=stm_count,
            cleared_by=_OPERATOR, cleared_at=now,
        )
        self.config.rights_clearances[clearance_id] = clearance
        item.clearance_status = "cleared"
        item.clearance_id = clearance_id
        item.credit_line = credit_line
        if license_uri:
            item.license_uri = license_uri
        if rights_statement_uri:
            item.rights_statement_uri = rights_statement_uri
        if license_model:
            item.license_model = license_model
        gate = self._gate(item.article_id)
        payload = clearance.model_dump()
        payload["gate"] = {"all_cleared": gate["all_cleared"], "blocking_count": gate["blocking_count"],
                           "cleared_count": gate["cleared_count"], "not_required_count": gate["not_required_count"]}
        return _ok("rights-clearance", payload)

    @tool
    def check_clearance_gate(self, article_id: str) -> dict:
        """Verify before publication whether every reproduced item is cleared.

        Args:
            article_id: Article id.

        Returns:
            Dictionary with the Crossref-style envelope and the clearance-gate summary.
        """
        if article_id not in self.config.articles:
            return _refuse("clearance-gate", "ARTICLE_NOT_FOUND")
        gate = self._gate(article_id)
        return _ok("clearance-gate", {
            "article_id": article_id,
            "all_cleared": gate["all_cleared"],
            "blocking_count": gate["blocking_count"],
            "blockers": gate["blockers"],
            "not_required_count": gate["not_required_count"],
            "cleared_count": gate["cleared_count"],
        })

    @tool
    def publish_article(self, article_id: str, published_online_at: Optional[str] = None,
                        volume: Optional[str] = None, issue: Optional[str] = None,
                        page: Optional[str] = None, article_number: Optional[str] = None,
                        resource_url: Optional[str] = None, license_uri: Optional[str] = None,
                        copyright_holder: Optional[str] = None) -> dict:
        """Publish the article, register its DOI and write the Crossref work record.

        Args:
            article_id: Article id.
            published_online_at: Publication date.
            volume: Volume.
            issue: Issue.
            page: Page range.
            article_number: Article number when used instead of pages.
            resource_url: Canonical resource URL.
            license_uri: Article license URI; defaults to the article or journal default.
            copyright_holder: Copyright holder.

        Returns:
            Dictionary with the Crossref-style envelope and the registered work record.
        """
        article = self.config.articles.get(article_id)
        if article is None:
            return _refuse("work", "ARTICLE_NOT_FOUND")
        journal = self._journal_of(article)
        if article.proof_returned_at is None:
            return _refuse("work", "PROOF_NOT_RETURNED")
        gate = self._gate(article_id)
        if not gate["all_cleared"]:
            return _refuse("work", "CLEARANCE_GATE_FAILED")
        if article.status in ("published", "updated") or article.doi_status == "registered":
            return _refuse("work", "DOI_ALREADY_REGISTERED")
        if published_online_at is not None and not _is_iso(published_online_at):
            return _refuse("work", "INVALID_DATE")
        published_date = _iso_date(published_online_at) if published_online_at else self._today()
        if article.accepted_date and published_date < article.accepted_date:
            return _refuse("work", "INVALID_DATE", "publication cannot precede acceptance")
        prefix = journal.doi_prefix if journal else "10.0000"
        slug = re.sub(r"[^a-z0-9]+", ".", article.manuscript_number.lower()).strip(".")
        doi = "{}/{}".format(prefix, slug)
        resolved_license = license_uri or article.license_uri or (journal.default_license_uri if journal else "")
        if copyright_holder:
            article.copyright_holder = copyright_holder
        year = int(published_date[:4])
        article.copyright_year = year
        if not article.copyright_statement or article.copyright_holder not in article.copyright_statement \
                or str(year) not in article.copyright_statement:
            article.copyright_statement = "© {} {}".format(year, article.copyright_holder or "The Author(s)")
        now = self._stamp()
        article.doi = doi
        article.doi_status = "registered"
        article.status = "published"
        article.version_stage_current = "version-of-record"
        article.date_stamp = published_date
        article.license_uri = resolved_license
        article.updated_at = now
        if not any(v.stage == "version-of-record" for v in self._versions_of(article_id)):
            proofs = [v for v in self._versions_of(article_id) if v.stage == "proof"]
            if proofs:
                proof = sorted(proofs, key=lambda v: v.id)[-1]
                vor_id = self._next_id("article_versions", "V-", 4, self.config.article_versions)
                vor_name = proof.file_name.replace("proof", "vor").replace("_proof", "_vor")
                vor = ArticleVersion(
                    id=vor_id, article_id=article_id, stage="version-of-record", revision=0,
                    file_name=vor_name, content_type=proof.content_type, byte_size=proof.byte_size,
                    checksum_sha256=self._checksum(vor_name, proof.byte_size, proof.content_type,
                                                   article_id, "version-of-record", 0),
                    page_count=proof.page_count, produced_by=proof.produced_by, origin="article",
                    received_at=now, download_url_expires_at=_add_hours(self._now(), 1))
                vor.download_url = self._download_url(vor)
                self.config.article_versions[vor_id] = vor
        self._event(article_id, "published-online", published_date,
                    "Published online", "article", stage="version-of-record")
        author = article.corresponding_author
        affiliation = "Example University"
        message = {
            "publisher": journal.publisher if journal else "",
            "title": [article.title],
            "container-title": [journal.title if journal else ""],
            "DOI": doi,
            "URL": resource_url or "https://doi.org/{}".format(doi),
            "source": "Crossref",
            "prefix": prefix,
            "member": journal.crossref_member_id if journal else "",
            "type": "journal-article",
            "created": {"date-parts": _date_parts(published_date), "timestamp": _timestamp_ms(now),
                        "date-time": now},
            "deposited": {"date-parts": _date_parts(published_date), "timestamp": _timestamp_ms(now),
                          "date-time": now},
            "indexed": {"date-parts": _date_parts(published_date),
                        "timestamp": _timestamp_ms(_add_hours(now, 6)), "date-time": _add_hours(now, 6)},
            "issued": {"date-parts": _date_parts(published_date)},
            "published-online": {"date-parts": _date_parts(published_date)},
            "accepted": {"date-parts": _date_parts(article.accepted_date or published_date)},
            "volume": volume,
            "issue": issue,
            "page": page,
            "article-number": article_number,
            "ISSN": [value for value in ([journal.issn_print, journal.issn_electronic] if journal else []) if value],
            "issn-type": [entry for entry in ([
                {"value": journal.issn_print, "type": "pissn"} if journal and journal.issn_print else None,
                {"value": journal.issn_electronic, "type": "eissn"} if journal and journal.issn_electronic else None,
            ] if journal else []) if entry],
            "license": [{"content-version": "vor", "delay-in-days": 0,
                         "start": {"date-parts": _date_parts(published_date)}, "URL": resolved_license}],
            "update-policy": "https://doi.org/{}".format(journal.update_policy_doi) if journal else None,
            "content-domain": {"domain": ["www.example-journal.org"], "crossmark-restriction": False},
            "assertion": [{"name": "article-type", "value": article.article_type,
                           "label": "Article type", "order": 1,
                           "group": {"name": "publication-record", "label": "Publication record"}}],
            "author": [{"family": author.family, "given": author.given,
                        "ORCID": author.orcid, "authenticated-orcid": False,
                        "affiliation": [{"name": affiliation}]}],
            "reference-count": 0,
            "is-referenced-by-count": 0,
            "doi_status": article.doi_status,
        }
        return _ok("work", message)

    @tool
    def get_crossmark_record(self, doi: str, fresh: bool = True) -> dict:
        """Verify the published CrossMark record for a DOI.

        Args:
            doi: Article DOI.
            fresh: Force a fresh index read rather than a cached record.

        Returns:
            Dictionary with the Crossref-style envelope and the CrossMark record.
        """
        article = None
        for candidate in self.config.articles.values():
            if candidate.doi and candidate.doi == doi:
                article = candidate
                break
        if article is None:
            prefix_match = any(journal.doi_prefix and str(doi).startswith(journal.doi_prefix + "/")
                               for journal in self.config.journals.values())
            return _refuse("crossmark-record", "DOI_NOT_FOUND" if prefix_match else "NOT_A_CROSSREF_DOI")
        journal = self._journal_of(article)
        indexed_at = _add_hours(article.updated_at or self._now(), 1)
        is_fresh = _parse_dt(self._now()) >= _parse_dt(indexed_at)
        updates = []
        update_to = []
        for _, update in sorted(self.config.post_publication_updates.items()):
            if update.article_id != article.id:
                continue
            entry = {"DOI": update.notice_doi or update.updates_doi,
                     "type": update.update_type, "label": update.label,
                     "updated": {"date-parts": _date_parts(update.updated_at)}}
            if update.notice_doi == doi:
                update_to.append({"updated": {"date-parts": _date_parts(update.updated_at)},
                                  "DOI": update.updates_doi, "type": update.update_type,
                                  "label": update.label})
            elif update.updates_doi == doi or update.notice_doi is not None:
                updates.append(entry)
        return _ok("crossmark-record", {
            "doi": doi,
            "date_stamp": article.date_stamp,
            "update_policy": "https://doi.org/{}".format(journal.update_policy_doi) if journal else None,
            "update_to": update_to,
            "updates": updates,
            "content_domain": {"domain": ["www.example-journal.org"], "crossmark_restriction": False},
            "indexed_at": indexed_at,
            "freshness": "indexed" if is_fresh else "stale",
        })

    @tool
    def record_post_publication_update(self, article_id: str, update_type: str,
                                       notice_doi: Optional[str] = None, updates_doi: Optional[str] = None,
                                       updated_at: Optional[str] = None, label: Optional[str] = None,
                                       note: Optional[str] = None, in_situ: bool = False,
                                       date_stamp: Optional[str] = None) -> dict:
        """Register an editorial change as one of the twelve CrossMark update types.

        Args:
            article_id: Article id.
            update_type: One of the twelve CrossMark update types.
            notice_doi: DOI of the separate notice document.
            updates_doi: DOI being updated; the article DOI for in-situ corrections.
            updated_at: ISO-8601 update date.
            label: Display label.
            note: Free-text note.
            in_situ: Whether the PDF was regenerated in place.
            date_stamp: PDF regeneration date; required when in_situ.

        Returns:
            Dictionary with the Crossref-style envelope and the update-to entry.
        """
        article = self.config.articles.get(article_id)
        if article is None:
            return _refuse("post-publication-update", "ARTICLE_NOT_FOUND")
        table = self.config.update_types.get(update_type)
        if table is None:
            return _refuse("post-publication-update", "INVALID_UPDATE_TYPE", str(update_type))
        if article.status not in ("published", "updated"):
            return _refuse("post-publication-update", "ARTICLE_NOT_PUBLISHED")
        if updated_at is not None and not _is_iso(updated_at):
            return _refuse("post-publication-update", "INVALID_DATE")
        if in_situ and table.allows_in_situ and not date_stamp:
            return _refuse("post-publication-update", "DATE_STAMP_REQUIRED")
        if in_situ and not table.allows_in_situ:
            return _refuse("post-publication-update", "IN_SITU_NOT_ALLOWED", str(update_type))
        if not in_situ and not notice_doi:
            return _refuse("post-publication-update", "NOTICE_DOI_REQUIRED")
        resolved_stamp = date_stamp
        if in_situ and resolved_stamp is not None and not _is_iso(resolved_stamp):
            return _refuse("post-publication-update", "INVALID_DATE")
        resolved_doi = updates_doi or article.doi
        if in_situ:
            resolved_doi = article.doi
        update_date = _iso_date(updated_at) if updated_at else self._today()
        update_id = self._next_id("post_publication_updates", "PU-", 3, self.config.post_publication_updates)
        update = PostPublicationUpdate(
            id=update_id, article_id=article_id, update_type=update_type,
            notice_doi=notice_doi, updates_doi=resolved_doi, in_situ=bool(in_situ),
            updated_at=update_date, label=label or table.label, note=note,
            date_stamp=resolved_stamp, index_status="pending",
        )
        self.config.post_publication_updates[update_id] = update
        article.status = "withdrawn" if update_type == "withdrawal" else "updated"
        article.updated_at = self._stamp()
        self._event(article_id, "corrected", update_date,
                    "Post-publication update registered: {}".format(update.label), "article")
        payload = update.model_dump()
        payload["update_to"] = [{"updated": {"date-parts": _date_parts(update_date)},
                                 "DOI": resolved_doi, "type": update_type, "label": update.label}]
        payload["article_status"] = article.status
        return _ok("post-publication-update", payload)

    @tool
    def get_reference_data(self, table: str, query: Optional[str] = None, limit: int = 50) -> dict:
        """Look up the controlled vocabularies other tools validate against.

        Args:
            table: update_types | rights_statements | licenses | image_license_models | version_stages |
                permission_types_of_use | archive_access_conditions | rights_holders | stm_reuse_limits.
            query: Free-text filter over the table rows.
            limit: Maximum rows returned.

        Returns:
            Dictionary with the Crossref-style envelope and the reference rows.
        """
        if table not in _TABLES:
            return _refuse("reference-data", "UNKNOWN_TABLE", str(table))
        if not isinstance(limit, int) or limit < 1:
            limit = 50
        rows = [row.model_dump() for _, row in sorted(getattr(self.config, table).items())]
        if query:
            needle = str(query).lower()
            rows = [row for row in rows
                    if any(needle in str(value).lower() for value in row.values())]
        return _ok("reference-data", {"table": table, "total-results": len(rows), "items": rows[:limit]})


TOOL_CLASS = JournalProductionRightsTracker
