"""StatuteShelf — the Clearwater Community Legal Clinic legal research librarian's source index.

Indexed statutes, regulations, court rules and case digests with stable identifiers and
version chains, version-scoped anchors and citation links, and dated per-matter source notes
that stay readable when superseded or withdrawn.
"""

from datetime import date, datetime, timedelta, timezone
from typing import Annotated, Dict, List, Literal, Optional
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field

from src.utils.decorator import tool


CLINIC_NAME = "Clearwater Community Legal Clinic"
CLINIC_TZ = "America/New_York"

try:  # tzdata may be unavailable in a slim runtime; EDT is UTC-4
    CLINIC_ZONE = ZoneInfo(CLINIC_TZ)
except Exception:  # pragma: no cover - fallback clock zone
    CLINIC_ZONE = timezone(timedelta(hours=-4))

SOURCE_KINDS = ["statute", "regulation", "court_rule", "case_digest"]
ANCHOR_TYPES = ["section", "subsection", "paragraph", "subparagraph", "headnote", "opinion_paragraph"]
LINK_TYPES = [
    "part_of",
    "cross_reference",
    "annotated_by_case",
    "cites",
    "subsequent_history",
    "adopted_under",
    "amended_by_law",
]
NOTE_STATUSES = ["current", "superseded", "withdrawn"]
VERSION_STATUSES = ["current", "superseded"]
SOURCE_STATUSES = ["active", "retired"]
SUPERSESSION_REASON_CODES = ["amended", "repealed_and_reenacted", "corrected_text", "reissued"]
NOTE_WITHDRAWAL_REASON_CODES = [
    "mis_keyed_matter",
    "wrong_source",
    "wrong_version",
    "wrong_anchor",
    "proposition_not_supported",
    "duplicate",
    "source_retracted",
    "other",
]
SOURCE_RETIREMENT_REASON_CODES = ["wrong_source", "duplicate", "source_retracted", "other"]
STANDING_OBSERVED = ["current", "flagged"]
JURISDICTIONS = ["Florida", "United States"]

KIND_CODES = {
    "statute": "STAT",
    "regulation": "REG",
    "court_rule": "RULE",
    "case_digest": "CASE",
}
JURIS_CODES = {"Florida": "FL", "United States": "US"}

ANCHOR_TEXT_PREVIEW_LIMIT = 280


# ---------------------------------------------------------------------------
# Pydantic v2 state models
# ---------------------------------------------------------------------------


class SourceVersion(BaseModel):
    """One immutable indexed version of a source."""

    source_identifier: str = Field(description="Owning source identifier.")
    version_number: int = Field(description="Monotonic version number per source, starting at 1.")
    edition_label: str = Field(description="Display label of the edition, e.g. 2025 Florida Statutes.")
    effective_date: str = Field(description="Calendar date the version takes effect, YYYY-MM-DD.")
    published_date: str = Field(description="Calendar date the version was published, YYYY-MM-DD.")
    amendment_citation: Optional[str] = Field(
        default=None, description="History-note citation as printed, or null for an original act."
    )
    change_summary: Optional[str] = Field(
        default=None, description="Short description of what changed; null on version 1."
    )
    status: Literal["current", "superseded"] = Field(description="current | superseded.")
    superseded_at: Optional[str] = Field(default=None, description="ISO 8601 timestamp of supersession.")
    superseded_by_version_number: Optional[int] = Field(
        default=None, description="Version number that replaced this one."
    )
    supersession_reason_code: Optional[
        Literal["amended", "repealed_and_reenacted", "corrected_text", "reissued"]
    ] = Field(default=None, description="Why this version was superseded.")
    indexed_at: str = Field(description="ISO 8601 timestamp the version was indexed.")


class SourceAnchor(BaseModel):
    """One openable, citable text unit of a single version."""

    source_identifier: str = Field(description="Owning source.")
    version_number: int = Field(description="Owning version number.")
    anchor_path: str = Field(description="Anchor path as printed, e.g. 83.56(3).")
    anchor_type: Literal[
        "section", "subsection", "paragraph", "subparagraph", "headnote", "opinion_paragraph"
    ] = Field(description="Kind of text unit.")
    heading: str = Field(description="Catchline or heading of the unit.")
    text: str = Field(description="Full text of the unit for this version.")
    order_index: int = Field(ge=1, description="Position of the anchor within the version.")


class SourceLink(BaseModel):
    """A version-scoped directed citation link between indexed sources."""

    from_source_identifier: str = Field(description="Source the link leaves from.")
    from_version_number: int = Field(description="Version the link hangs off.")
    from_anchor_path: Optional[str] = Field(default=None, description="Anchor the link leaves from.")
    to_source_identifier: str = Field(description="Target source identifier.")
    to_anchor_path: Optional[str] = Field(default=None, description="Target anchor path, if specific.")
    link_type: Literal[
        "part_of",
        "cross_reference",
        "annotated_by_case",
        "cites",
        "subsequent_history",
        "adopted_under",
        "amended_by_law",
    ] = Field(description="Kind of citation relationship.")
    as_printed_citation: str = Field(description="Citation exactly as printed at the link site.")
    description: str = Field(description="One-line statement of what the link asserts.")


class NoteEvent(BaseModel):
    """One entry in a source note's event trail."""

    event: str = Field(description="Event name, e.g. opened, saved, superseded, withdrawn.")
    at: str = Field(description="ISO 8601 timestamp of the event.")
    detail: Optional[str] = Field(default=None, description="Optional supporting detail.")


class MatterKeyChange(BaseModel):
    """One append-only matter-key correction."""

    prior_matter_reference: str = Field(description="Matter reference replaced by the correction.")
    corrected_at: str = Field(description="ISO 8601 timestamp of the correction.")
    reason: str = Field(description="Librarian's stated reason for the correction.")


class SourceNote(BaseModel):
    """The librarian's dated proposition record, bound to one matter and one source version."""

    note_reference: str = Field(description="Minted note reference, NOTE-0001 upward.")
    matter_reference: str = Field(description="Opaque clinic matter reference carried from MatterDesk.")
    source_identifier: str = Field(description="Source the proposition rests on.")
    version_number: int = Field(description="Exact version noted.")
    anchor_path: str = Field(description="Anchor the proposition was read at.")
    proposition: str = Field(description="The single proposition taken from that anchor.")
    note_date: str = Field(description="Clinic business date stamped at save, YYYY-MM-DD.")
    standing_observed: Literal["current", "flagged"] = Field(
        description="CiteWatch standing read for this exact version before saving."
    )
    notice_reference: Optional[str] = Field(default=None, description="CiteWatch notice reference when flagged.")
    notice_effective_date: Optional[str] = Field(
        default=None, description="Calendar date the observed notice takes effect."
    )
    status: Literal["current", "superseded", "withdrawn"] = Field(description="current | superseded | withdrawn.")
    superseded_by_note_reference: Optional[str] = Field(
        default=None, description="Replacement note reference once superseded."
    )
    replaces_note_reference: Optional[str] = Field(
        default=None, description="Note this one replaced, set at supersession."
    )
    withdrawal_reason_code: Optional[
        Literal[
            "mis_keyed_matter",
            "wrong_source",
            "wrong_version",
            "wrong_anchor",
            "proposition_not_supported",
            "duplicate",
            "source_retracted",
            "other",
        ]
    ] = Field(default=None, description="Why the note was withdrawn.")
    withdrawal_note: Optional[str] = Field(default=None, description="Explanation retained with a withdrawn note.")
    matter_reference_history: List[MatterKeyChange] = Field(
        default_factory=list, description="Append-only matter-key corrections."
    )
    saved_at: str = Field(description="ISO 8601 timestamp the note was saved.")
    withdrawn_at: Optional[str] = Field(default=None, description="ISO 8601 timestamp of withdrawal.")
    superseded_at: Optional[str] = Field(default=None, description="ISO 8601 timestamp of supersession.")
    events: List[NoteEvent] = Field(default_factory=list, description="Event trail.")


class SourceOpenEvent(BaseModel):
    """Internal record that a version was opened at an anchor range."""

    source_identifier: str = Field(description="Source that was opened.")
    version_number: int = Field(description="Exact version opened.")
    anchor_from: str = Field(description="First anchor path in the opened range.")
    anchor_to: str = Field(description="Last anchor path in the opened range.")
    opened_at: str = Field(description="ISO 8601 timestamp of the open call.")


class LegalSource(BaseModel):
    """One indexed work anchoring a version chain."""

    source_identifier: str = Field(description="Stable opaque identifier minted by register_source.")
    source_kind: Literal["statute", "regulation", "court_rule", "case_digest"] = Field(description="Kind of work.")
    jurisdiction: Literal["Florida", "United States"] = Field(description="Jurisdiction of the work.")
    title: str = Field(description="Short work title as published.")
    official_citation: str = Field(description="Citation as printed under Fla. R. App. P. 9.800 conventions.")
    issuing_body: str = Field(description="Body that issued the work.")
    structural_path: str = Field(description="Official publication hierarchy as printed.")
    topic_terms: List[str] = Field(description="Search topic labels.")
    status: Literal["active", "retired"] = Field(description="active | retired.")
    current_version_number: int = Field(ge=1, description="Newest indexed version number.")
    indexed_at: str = Field(description="ISO 8601 timestamp of registration or last versioning.")
    retirement_reason_code: Optional[
        Literal["wrong_source", "duplicate", "source_retracted", "other"]
    ] = Field(default=None, description="Why the source was retired.")
    retirement_reason: Optional[str] = Field(default=None, description="Librarian's retirement explanation.")
    retired_at: Optional[str] = Field(default=None, description="ISO 8601 timestamp of retirement.")


class MainModel(BaseModel):
    """Complete StatuteShelf state."""

    current_time: str = Field(default="2026-07-20T14:00:00+00:00", description="Current instant, ISO 8601.")
    note_sequence: int = Field(default=0, ge=0, description="Last issued source note number.")
    sources: Dict[str, LegalSource] = Field(default_factory=dict, description="Indexed sources by identifier.")
    versions: Dict[str, SourceVersion] = Field(
        default_factory=dict, description="Source versions keyed source_identifier#version_number."
    )
    anchors: Dict[str, SourceAnchor] = Field(
        default_factory=dict, description="Anchors keyed source_identifier#version_number#anchor_path."
    )
    links: Dict[str, SourceLink] = Field(default_factory=dict, description="Version-scoped links keyed by link id.")
    notes: Dict[str, SourceNote] = Field(default_factory=dict, description="Source notes by note reference.")
    open_events: Dict[str, SourceOpenEvent] = Field(
        default_factory=dict, description="Source open events keyed by event id."
    )


# ---------------------------------------------------------------------------
# Seed corpus
# ---------------------------------------------------------------------------

OPENING_TIME = "2026-07-20T14:00:00+00:00"

SEED_SOURCES = [
    {
        "source_identifier": "SRC-FL-STAT-83.56",
        "source_kind": "statute",
        "jurisdiction": "Florida",
        "title": "Termination of rental agreement",
        "official_citation": "Fla. Stat. § 83.56",
        "issuing_body": "Florida Legislature",
        "structural_path": "Florida Statutes, Title VI, ch. 83, Part II, § 83.56",
        "topic_terms": ["landlord-tenant", "termination", "notice", "past-due-rent"],
        "edition_label": "2025 Florida Statutes",
        "effective_date": "2025-07-01",
        "published_date": "2025-05-30",
        "amendment_citation": "s. 1, ch. 2013-136, Laws of Fla.",
        "anchors": [
            {
                "anchor_path": "83.56(1)",
                "anchor_type": "subsection",
                "heading": "Grounds for termination",
                "text": (
                    "If the tenant materially fails to comply with s. 83.52 or material provisions of the "
                    "rental agreement, other than a failure to pay rent, or reasonable rules or regulations, "
                    "the landlord may terminate the rental agreement."
                ),
            },
            {
                "anchor_path": "83.56(2)",
                "anchor_type": "subsection",
                "heading": "Notice for cause",
                "text": (
                    "If the tenant's noncompliance is of a nature that the tenant should not be given an "
                    "opportunity to cure it, the landlord may terminate the rental agreement by giving the "
                    "tenant written notice of the noncompliance and of the landlord's intention to terminate."
                ),
            },
            {
                "anchor_path": "83.56(3)",
                "anchor_type": "subsection",
                "heading": "Notice for past-due rent",
                "text": (
                    "If the tenant fails to pay rent when due and the default continues for 3 days, "
                    "excluding Saturday, Sunday, and legal holidays, after delivery of written notice by the "
                    "landlord to the tenant demanding payment of the rent or possession of the premises, the "
                    "landlord may terminate the rental agreement. Legal holidays for purposes of this "
                    "subsection are court holidays as defined in s. 683.01."
                ),
            },
            {
                "anchor_path": "83.56(4)",
                "anchor_type": "subsection",
                "heading": "Waiver of notice",
                "text": (
                    "The notice described in this section is waived if the tenant pays the rent due or "
                    "written notice of noncompliance is not given to the tenant within the time period."
                ),
            },
        ],
    },
    {
        "source_identifier": "SRC-FL-STAT-83.57",
        "source_kind": "statute",
        "jurisdiction": "Florida",
        "title": "Termination of tenancy without specific term",
        "official_citation": "Fla. Stat. § 83.57",
        "issuing_body": "Florida Legislature",
        "structural_path": "Florida Statutes, Title VI, ch. 83, Part II, § 83.57",
        "topic_terms": ["landlord-tenant", "termination", "notice"],
        "edition_label": "2025 Florida Statutes",
        "effective_date": "2025-07-01",
        "published_date": "2025-05-30",
        "amendment_citation": None,
        "anchors": [
            {
                "anchor_path": "83.57",
                "anchor_type": "section",
                "heading": "Termination of tenancy without specific term",
                "text": (
                    "A tenancy without a specific duration may be terminated by either party giving written "
                    "notice: 7 days for a week-to-week tenancy, 15 days for a month-to-month tenancy, 30 days "
                    "for a quarter-to-quarter tenancy and 60 days for a year-to-year tenancy."
                ),
            },
        ],
    },
    {
        "source_identifier": "SRC-FL-STAT-83.59",
        "source_kind": "statute",
        "jurisdiction": "Florida",
        "title": "Right of action for possession",
        "official_citation": "Fla. Stat. § 83.59",
        "issuing_body": "Florida Legislature",
        "structural_path": "Florida Statutes, Title VI, ch. 83, Part II, § 83.59",
        "topic_terms": ["landlord-tenant", "possession", "eviction"],
        "edition_label": "2025 Florida Statutes",
        "effective_date": "2025-07-01",
        "published_date": "2025-05-30",
        "amendment_citation": None,
        "anchors": [
            {
                "anchor_path": "83.59(1)",
                "anchor_type": "subsection",
                "heading": "Action for possession",
                "text": (
                    "If the rental agreement is terminated and the tenant does not vacate the premises, the "
                    "landlord may recover possession of the dwelling unit as provided in this section."
                ),
            },
        ],
    },
    {
        "source_identifier": "SRC-FL-STAT-83.60",
        "source_kind": "statute",
        "jurisdiction": "Florida",
        "title": "Defenses to action for rent or possession",
        "official_citation": "Fla. Stat. § 83.60",
        "issuing_body": "Florida Legislature",
        "structural_path": "Florida Statutes, Title VI, ch. 83, Part II, § 83.60",
        "topic_terms": ["landlord-tenant", "defenses", "court-registry"],
        "edition_label": "2025 Florida Statutes",
        "effective_date": "2025-07-01",
        "published_date": "2025-05-30",
        "amendment_citation": "s. 2, ch. 2013-136, Laws of Fla.",
        "anchors": [
            {
                "anchor_path": "83.60(2)",
                "anchor_type": "subsection",
                "heading": "Rent paid into the court registry",
                "text": (
                    "In an action by the landlord for possession of a dwelling unit based upon nonpayment of "
                    "rent, the tenant may defend upon the ground of a material noncompliance with s. 83.51(1), "
                    "or may raise any other defense, and the tenant must pay into the court registry the amount "
                    "alleged in the complaint to be due, or file a motion to determine the amount of rent to be "
                    "paid into the court registry, on or before the date the answer is due."
                ),
            },
        ],
    },
    {
        "source_identifier": "SRC-FL-STAT-83.49",
        "source_kind": "statute",
        "jurisdiction": "Florida",
        "title": "Deposit money or advance rent",
        "official_citation": "Fla. Stat. § 83.49",
        "issuing_body": "Florida Legislature",
        "structural_path": "Florida Statutes, Title VI, ch. 83, Part II, § 83.49",
        "topic_terms": ["landlord-tenant", "security-deposit"],
        "edition_label": "2025 Florida Statutes",
        "effective_date": "2025-07-01",
        "published_date": "2025-05-30",
        "amendment_citation": None,
        "anchors": [
            {
                "anchor_path": "83.49(3)",
                "anchor_type": "subsection",
                "heading": "Return of deposit; notice of claim",
                "text": (
                    "Upon the vacating of the premises for termination of the lease, if the landlord does not "
                    "intend to impose a claim on the security deposit, the landlord shall have 15 days to return "
                    "the security deposit together with interest, or the landlord shall have 30 days to give the "
                    "tenant written notice by certified mail of the intention to impose a claim."
                ),
            },
        ],
    },
    {
        "source_identifier": "SRC-FL-STAT-683.01",
        "source_kind": "statute",
        "jurisdiction": "Florida",
        "title": "Legal holidays",
        "official_citation": "Fla. Stat. § 683.01",
        "issuing_body": "Florida Legislature",
        "structural_path": "Florida Statutes, Title XLVIII, ch. 683, § 683.01",
        "topic_terms": ["legal-holidays", "time-computation", "landlord-tenant"],
        "edition_label": "2025 Florida Statutes",
        "effective_date": "2025-07-01",
        "published_date": "2025-05-30",
        "amendment_citation": None,
        "anchors": [
            {
                "anchor_path": "683.01(1)",
                "anchor_type": "subsection",
                "heading": "Legal holidays enumerated",
                "text": (
                    "The legal holidays in this state are: Sunday, the second Monday in January, the third "
                    "Monday in January, February 15, the last Monday in May, July 4, the first Monday in "
                    "September, the second Monday in October, November 11, the fourth Thursday in November, "
                    "and December 25."
                ),
            },
        ],
    },
    {
        "source_identifier": "SRC-FL-RULE-2.514",
        "source_kind": "court_rule",
        "jurisdiction": "Florida",
        "title": "Computation and extension of time",
        "official_citation": "Fla. R. Jud. Admin. 2.514",
        "issuing_body": "Florida Supreme Court",
        "structural_path": "Florida Rules of Judicial Administration, Rule 2.514",
        "topic_terms": ["time-computation", "deadlines", "court-rules"],
        "edition_label": "2025 Florida Rules of Judicial Administration",
        "effective_date": "2025-01-01",
        "published_date": "2024-12-01",
        "amendment_citation": None,
        "anchors": [
            {
                "anchor_path": "2.514(a)(1)",
                "anchor_type": "subparagraph",
                "heading": "Computing time — exclude the day of the event",
                "text": (
                    "When a period of time is stated in days, the day of the event that triggers the period is "
                    "excluded and the last day of the period is included."
                ),
            },
            {
                "anchor_path": "2.514(a)(2)",
                "anchor_type": "subparagraph",
                "heading": "Computing time — periods less than 7 days",
                "text": (
                    "When the period of time is stated in days and is less than 7 days, intermediate Saturdays, "
                    "Sundays, and legal holidays are excluded from the computation."
                ),
            },
            {
                "anchor_path": "2.514(a)(3)",
                "anchor_type": "subparagraph",
                "heading": "Computing time — last day on a weekend or holiday",
                "text": (
                    "If the last day of the period is a Saturday, Sunday, or legal holiday, the period "
                    "continues to run until the end of the next day that is not a Saturday, Sunday, or legal "
                    "holiday."
                ),
            },
        ],
    },
    {
        "source_identifier": "SRC-FL-RULE-1.090",
        "source_kind": "court_rule",
        "jurisdiction": "Florida",
        "title": "Time",
        "official_citation": "Fla. R. Civ. P. 1.090",
        "issuing_body": "Florida Supreme Court",
        "structural_path": "Florida Rules of Civil Procedure, Rule 1.090",
        "topic_terms": ["time-computation", "deadlines", "court-rules"],
        "edition_label": "2025 Florida Rules of Civil Procedure",
        "effective_date": "2025-01-01",
        "published_date": "2024-12-01",
        "amendment_citation": None,
        "anchors": [
            {
                "anchor_path": "1.090(a)",
                "anchor_type": "subsection",
                "heading": "Computation of time",
                "text": (
                    "The day of the act, event, or default from which the designated period of time begins to "
                    "run is not included. The last day of the period is included unless it is a Saturday, "
                    "Sunday, or legal holiday, in which event the period runs until the end of the next day "
                    "which is neither a Saturday, Sunday, nor a legal holiday."
                ),
            },
        ],
    },
    {
        "source_identifier": "SRC-US-CFR-982.310",
        "source_kind": "regulation",
        "jurisdiction": "United States",
        "title": "Eviction by owner",
        "official_citation": "24 C.F.R. § 982.310",
        "issuing_body": "U.S. Department of Housing and Urban Development",
        "structural_path": "24 C.F.R. Part 982, § 982.310",
        "topic_terms": ["housing-choice-voucher", "eviction", "notice"],
        "edition_label": "2025 C.F.R. Title 24",
        "effective_date": "2025-01-01",
        "published_date": "2024-12-31",
        "amendment_citation": None,
        "anchors": [
            {
                "anchor_path": "982.310(e)",
                "anchor_type": "paragraph",
                "heading": "Owner termination of tenancy",
                "text": (
                    "The owner may terminate the tenancy only for serious or repeated violation of the terms "
                    "and conditions of the lease, violation of applicable federal, state or local law, criminal "
                    "activity by the family, or other good cause, and must give the tenant written notice "
                    "specifying the grounds for termination."
                ),
            },
        ],
    },
    {
        "source_identifier": "SRC-US-CASE-535-US-125",
        "source_kind": "case_digest",
        "jurisdiction": "United States",
        "title": "Department of Housing and Urban Development v. Rucker",
        "official_citation": "535 U.S. 125 (2002)",
        "issuing_body": "Supreme Court of the United States",
        "structural_path": "United States Reports, vol. 535, p. 125",
        "topic_terms": ["housing-choice-voucher", "termination", "one-strike"],
        "edition_label": "United States Reports, vol. 535",
        "effective_date": "2002-03-26",
        "published_date": "2002-03-26",
        "amendment_citation": None,
        "anchors": [
            {
                "anchor_path": "para. 1",
                "anchor_type": "opinion_paragraph",
                "heading": "Holding",
                "text": (
                    "The statute authorizing the eviction of tenants who violate drug-related criminal "
                    "activity does not require the public housing agency to know of the drug-related activity; "
                    "the lease provision permits termination of assistance for the criminal activity of a "
                    "household member or guest, whether or not the tenant knew of it."
                ),
            },
        ],
    },
]

SEED_LINKS = [
    {
        "from_source_identifier": "SRC-FL-STAT-83.56",
        "from_version_number": 1,
        "from_anchor_path": "83.56(3)",
        "to_source_identifier": "SRC-FL-STAT-683.01",
        "to_anchor_path": "683.01(1)",
        "link_type": "cross_reference",
        "as_printed_citation": "s. 683.01, Fla. Stat.",
        "description": "§ 83.56(3) excludes legal holidays as defined in § 683.01.",
    },
    {
        "from_source_identifier": "SRC-FL-STAT-83.56",
        "from_version_number": 1,
        "from_anchor_path": None,
        "to_source_identifier": "SRC-FL-STAT-83.59",
        "to_anchor_path": "83.59(1)",
        "link_type": "cross_reference",
        "as_printed_citation": "s. 83.59, Fla. Stat.",
        "description": "Termination of the rental agreement supports the action for possession in § 83.59.",
    },
    {
        "from_source_identifier": "SRC-FL-STAT-83.57",
        "from_version_number": 1,
        "from_anchor_path": None,
        "to_source_identifier": "SRC-FL-STAT-83.56",
        "to_anchor_path": None,
        "link_type": "cross_reference",
        "as_printed_citation": "s. 83.56, Fla. Stat.",
        "description": "Termination notice content is governed by § 83.56.",
    },
    {
        "from_source_identifier": "SRC-FL-STAT-83.60",
        "from_version_number": 1,
        "from_anchor_path": "83.60(2)",
        "to_source_identifier": "SRC-FL-RULE-1.090",
        "to_anchor_path": "1.090(a)",
        "link_type": "cross_reference",
        "as_printed_citation": "Fla. R. Civ. P. 1.090",
        "description": "The answer date used by § 83.60(2) is computed under Fla. R. Civ. P. 1.090.",
    },
    {
        "from_source_identifier": "SRC-FL-RULE-1.090",
        "from_version_number": 1,
        "from_anchor_path": "1.090(a)",
        "to_source_identifier": "SRC-FL-STAT-683.01",
        "to_anchor_path": "683.01(1)",
        "link_type": "cross_reference",
        "as_printed_citation": "s. 683.01, Fla. Stat.",
        "description": "Legal holidays excluded by Rule 1.090(a) are defined in § 683.01.",
    },
    {
        "from_source_identifier": "SRC-FL-RULE-2.514",
        "from_version_number": 1,
        "from_anchor_path": None,
        "to_source_identifier": "SRC-FL-STAT-683.01",
        "to_anchor_path": "683.01(1)",
        "link_type": "cross_reference",
        "as_printed_citation": "s. 683.01, Fla. Stat.",
        "description": "Rule 2.514 uses the legal holidays defined in § 683.01.",
    },
    {
        "from_source_identifier": "SRC-US-CFR-982.310",
        "from_version_number": 1,
        "from_anchor_path": "982.310(e)",
        "to_source_identifier": "SRC-US-CASE-535-US-125",
        "to_anchor_path": "para. 1",
        "link_type": "annotated_by_case",
        "as_printed_citation": "HUD v. Rucker, 535 U.S. 125 (2002)",
        "description": "The one-strike termination holding of Rucker annotates the owner termination rule.",
    },
    {
        "from_source_identifier": "SRC-US-CASE-535-US-125",
        "from_version_number": 1,
        "from_anchor_path": "para. 1",
        "to_source_identifier": "SRC-US-CFR-982.310",
        "to_anchor_path": "982.310(e)",
        "link_type": "cites",
        "as_printed_citation": "24 C.F.R. § 982.310(e)",
        "description": "Rucker construes the owner termination regulation at § 982.310(e).",
    },
]

AUTHORING_POLICY = {
    "seed": [
        "/sources",
        "/versions",
        "/anchors",
        "/links",
        "/notes",
    ],
    "advance": [],
    "protected": [
        "/current_time",
        "/note_sequence",
        "/open_events",
        "/sources/*/source_identifier",
        "/sources/*/indexed_at",
    ],
    "collections": {
        "/sources": {"key": "source_identifier"},
        "/notes": {
            "key": "note_reference",
            "counter": "/note_sequence",
            "counter_prefix": "NOTE-",
            "counter_offset": 0,
        },
    },
}


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _parse_iso(value: str) -> datetime:
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    parsed = datetime.fromisoformat(text)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def _business_date(current_time: str) -> str:
    return _parse_iso(current_time).astimezone(CLINIC_ZONE).date().isoformat()


def _parse_calendar_date(value: str, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} must be a calendar date as YYYY-MM-DD.")
    text = value.strip()
    try:
        parsed = date.fromisoformat(text)
    except ValueError:
        raise ValueError(f"{field} must be a calendar date as YYYY-MM-DD.")
    if parsed.isoformat() != text:
        raise ValueError(f"{field} must be a calendar date as YYYY-MM-DD.")
    return text


def _refusal(code: str, message: str, field: Optional[str] = None) -> dict:
    error = {"code": code, "message": message}
    if field is not None:
        error["field"] = field
    return {"success": False, "error": error}


def _version_key(source_identifier: str, version_number: int) -> str:
    return f"{source_identifier}#{version_number}"


def _anchor_key(source_identifier: str, version_number: int, anchor_path: str) -> str:
    return f"{source_identifier}#{version_number}#{anchor_path}"


def _slug(text: str) -> str:
    out = []
    for ch in text:
        if ch.isalnum():
            out.append(ch)
        elif ch in (".", "-"):
            out.append(ch)
        else:
            out.append(".")
    slug = "".join(out).strip(".")
    while ".." in slug:
        slug = slug.replace("..", ".")
    return slug


def _source_identifier_for(kind: str, jurisdiction: str, official_citation: str) -> str:
    return f"SRC-{JURIS_CODES[jurisdiction]}-{KIND_CODES[kind]}-{_slug(official_citation)}"


def _is_blank(value: Optional[str]) -> bool:
    return not isinstance(value, str) or value.strip() == ""


def _preview(text: str) -> str:
    if len(text) <= ANCHOR_TEXT_PREVIEW_LIMIT:
        return text
    return text[:ANCHOR_TEXT_PREVIEW_LIMIT].rstrip() + "..."


def _bool_flag(value, default: bool) -> bool:
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    raise ValueError("must be a boolean")


def _req_str(value, field: str, allow_blank: bool = False) -> str:
    if not isinstance(value, str):
        raise ValueError(f"{field} must be a string.")
    if not allow_blank and value.strip() == "":
        raise ValueError(f"{field} must not be blank.")
    return value


def _opt_str(value, field: str, allow_blank: bool = False) -> Optional[str]:
    if value is None:
        return None
    return _req_str(value, field, allow_blank=allow_blank)


def _req_int(value, field: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{field} must be an integer.")
    return value


def _opt_int(
    value,
    field: str,
    default: Optional[int] = None,
    minimum: Optional[int] = None,
    maximum: Optional[int] = None,
) -> Optional[int]:
    if value is None:
        return default
    number = _req_int(value, field)
    if minimum is not None and number < minimum:
        raise ValueError(f"{field} must be at least {minimum}.")
    if maximum is not None and number > maximum:
        raise ValueError(f"{field} must be at most {maximum}.")
    return number


def _opt_dict(value, field: str) -> Optional[dict]:
    if value is None:
        return None
    if not isinstance(value, dict):
        raise ValueError(f"{field} must be an object.")
    return value


def _opt_list(value, field: str) -> List[dict]:
    if value is None:
        return []
    if not isinstance(value, list):
        raise ValueError(f"{field} must be an array of objects.")
    rows = []
    for position, item in enumerate(value):
        if not isinstance(item, dict):
            raise ValueError(f"{field}[{position}] must be an object.")
        rows.append(item)
    return rows


def _norm_citation(text: str) -> str:
    return " ".join(text.split()).lower()


class StatuteShelf:
    """The Clearwater Community Legal Clinic legal research librarian's source index."""

    def __init__(self, config: dict) -> None:
        self.config = MainModel(**config)
        self._seed()

    # -- internal helpers -------------------------------------------------

    def _now(self) -> str:
        return self.config.current_time

    def _today(self) -> str:
        return _business_date(self.config.current_time)

    def _in_effect(self, effective_date: str) -> bool:
        return effective_date <= self._today()

    def _versions_for(self, source_identifier: str) -> List[SourceVersion]:
        rows = [v for v in self.config.versions.values() if v.source_identifier == source_identifier]
        rows.sort(key=lambda v: v.version_number)
        return rows

    def _anchors_for(self, source_identifier: str, version_number: int) -> List[SourceAnchor]:
        rows = [
            a
            for a in self.config.anchors.values()
            if a.source_identifier == source_identifier and a.version_number == version_number
        ]
        rows.sort(key=lambda a: a.order_index)
        return rows

    def _links_from(self, source_identifier: str, version_number: int) -> List[SourceLink]:
        rows = [
            l
            for l in self.config.links.values()
            if l.from_source_identifier == source_identifier and l.from_version_number == version_number
        ]
        rows.sort(key=lambda l: (l.link_type, l.from_anchor_path or "", l.to_source_identifier))
        return rows

    def _links_to(self, source_identifier: str) -> List[SourceLink]:
        rows = [
            l
            for l in self.config.links.values()
            if l.to_source_identifier == source_identifier
            and self._is_current_link_source(l.from_source_identifier, l.from_version_number)
        ]
        rows.sort(key=lambda l: (l.from_source_identifier, l.from_anchor_path or "", l.link_type))
        return rows

    def _is_current_link_source(self, source_identifier: str, version_number: int) -> bool:
        source = self.config.sources.get(source_identifier)
        if source is None:
            return False
        return source.current_version_number == version_number

    def _notes_for_source(self, source_identifier: str) -> List[SourceNote]:
        return [n for n in self.config.notes.values() if n.source_identifier == source_identifier]

    def _note_counts(self, source_identifier: str) -> dict:
        counts = {"current": 0, "superseded": 0, "withdrawn": 0}
        for note in self._notes_for_source(source_identifier):
            counts[note.status] += 1
        return counts

    def _note_counts_for_version(self, source_identifier: str, version_number: int) -> dict:
        counts = {"current": 0, "superseded": 0, "withdrawn": 0}
        for note in self._notes_for_source(source_identifier):
            if note.version_number == version_number:
                counts[note.status] += 1
        return counts

    def _next_note_reference(self) -> str:
        candidate = self.config.note_sequence
        while True:
            candidate += 1
            ref = f"NOTE-{candidate:04d}"
            if ref not in self.config.notes:
                self.config.note_sequence = candidate
                return ref

    def _next_event_id(self, prefix: str) -> str:
        index = len(self.config.open_events) + 1
        while True:
            key = f"{prefix}-{index:06d}"
            if key not in self.config.open_events:
                return key
            index += 1

    def _next_link_id(self) -> str:
        index = len(self.config.links) + 1
        while True:
            key = f"LINK-{index:06d}"
            if key not in self.config.links:
                return key
            index += 1

    def _version_payload(self, version: SourceVersion) -> dict:
        return {
            "version_number": version.version_number,
            "edition_label": version.edition_label,
            "effective_date": version.effective_date,
            "published_date": version.published_date,
            "amendment_citation": version.amendment_citation,
            "change_summary": version.change_summary,
            "status": version.status,
            "superseded_at": version.superseded_at,
            "superseded_by_version_number": version.superseded_by_version_number,
            "supersession_reason_code": version.supersession_reason_code,
            "anchor_count": len(self._anchors_for(version.source_identifier, version.version_number)),
            "indexed_at": version.indexed_at,
        }

    def _anchor_payload(self, anchor: SourceAnchor, with_text: bool) -> dict:
        payload = {
            "anchor_path": anchor.anchor_path,
            "anchor_type": anchor.anchor_type,
            "heading": anchor.heading,
            "order_index": anchor.order_index,
        }
        if with_text:
            payload["text"] = anchor.text
        return payload

    def _link_payload(self, link: SourceLink) -> dict:
        target = self.config.sources.get(link.to_source_identifier)
        return {
            "link_type": link.link_type,
            "from_source_identifier": link.from_source_identifier,
            "from_version_number": link.from_version_number,
            "from_anchor_path": link.from_anchor_path,
            "to_source_identifier": link.to_source_identifier,
            "to_anchor_path": link.to_anchor_path,
            "to_title": target.title if target else None,
            "to_official_citation": target.official_citation if target else None,
            "as_printed_citation": link.as_printed_citation,
            "description": link.description,
        }

    def _bound_version_payload(self, note: SourceNote) -> dict:
        version = self.config.versions.get(_version_key(note.source_identifier, note.version_number))
        if version is None:
            return {"version_number": note.version_number, "status": "superseded", "effective_date": None, "in_effect": False}
        return {
            "version_number": version.version_number,
            "status": version.status,
            "effective_date": version.effective_date,
            "in_effect": self._in_effect(version.effective_date),
        }

    def _note_payload(self, note: SourceNote) -> dict:
        source = self.config.sources.get(note.source_identifier)
        return {
            "note_reference": note.note_reference,
            "matter_reference": note.matter_reference,
            "source_identifier": note.source_identifier,
            "version_number": note.version_number,
            "official_citation": source.official_citation if source else None,
            "anchor_path": note.anchor_path,
            "proposition": note.proposition,
            "note_date": note.note_date,
            "standing_observed": note.standing_observed,
            "notice_reference": note.notice_reference,
            "notice_effective_date": note.notice_effective_date,
            "status": note.status,
            "superseded_by_note_reference": note.superseded_by_note_reference,
            "replaces_note_reference": note.replaces_note_reference,
            "withdrawal_reason_code": note.withdrawal_reason_code,
            "withdrawal_note": note.withdrawal_note,
            "matter_reference_history": [h.model_dump() for h in note.matter_reference_history],
            "source_status": source.status if source else None,
            "bound_version": self._bound_version_payload(note),
            "saved_at": note.saved_at,
            "superseded_at": note.superseded_at,
            "withdrawn_at": note.withdrawn_at,
            "events": [e.model_dump() for e in note.events],
        }

    def _note_row(self, note: SourceNote) -> dict:
        source = self.config.sources.get(note.source_identifier)
        version = self.config.versions.get(_version_key(note.source_identifier, note.version_number))
        return {
            "note_reference": note.note_reference,
            "matter_reference": note.matter_reference,
            "source_identifier": note.source_identifier,
            "version_number": note.version_number,
            "official_citation": source.official_citation if source else None,
            "anchor_path": note.anchor_path,
            "proposition": note.proposition,
            "note_date": note.note_date,
            "standing_observed": note.standing_observed,
            "status": note.status,
            "bound_version_status": version.status if version else None,
            "superseded_by_note_reference": note.superseded_by_note_reference,
        }

    def _source_summary(self, source: LegalSource) -> dict:
        return {
            "source_identifier": source.source_identifier,
            "source_kind": source.source_kind,
            "jurisdiction": source.jurisdiction,
            "title": source.title,
            "official_citation": source.official_citation,
            "structural_path": source.structural_path,
            "topic_terms": list(source.topic_terms),
            "status": source.status,
            "current_version_number": source.current_version_number,
        }

    def _source_detail(self, source: LegalSource) -> dict:
        versions = self._versions_for(source.source_identifier)
        return {
            "source_identifier": source.source_identifier,
            "source_kind": source.source_kind,
            "jurisdiction": source.jurisdiction,
            "title": source.title,
            "official_citation": source.official_citation,
            "issuing_body": source.issuing_body,
            "structural_path": source.structural_path,
            "topic_terms": list(source.topic_terms),
            "status": source.status,
            "retirement_reason_code": source.retirement_reason_code,
            "retirement_reason": source.retirement_reason,
            "retired_at": source.retired_at,
            "current_version_number": source.current_version_number,
            "indexed_at": source.indexed_at,
            "versions": [self._version_payload(v) for v in versions],
            "link_counts": {
                "outbound_current_version": len(
                    self._links_from(source.source_identifier, source.current_version_number)
                ),
                "inbound_current_version": len(self._links_to(source.source_identifier)),
            },
            "note_counts": self._note_counts(source.source_identifier),
        }

    # -- seed bootstrap ---------------------------------------------------

    # -- tool internals --------------------------------------------------

    def _require_source(self, source_identifier: str) -> LegalSource:
        source = self.config.sources.get(source_identifier)
        if source is None:
            raise LookupError(f"No indexed source with identifier {source_identifier}.")
        return source

    def _require_version(self, source: LegalSource, version_number: int) -> SourceVersion:
        version = self.config.versions.get(_version_key(source.source_identifier, version_number))
        if version is None:
            numbers = [v.version_number for v in self._versions_for(source.source_identifier)]
            raise LookupError(
                f"{source.source_identifier} has versions {', '.join(str(n) for n in numbers)}; "
                f"version {version_number} does not exist."
            )
        return version

    def _anchor_paths(self, source_identifier: str, version_number: int) -> List[str]:
        return [a.anchor_path for a in self._anchors_for(source_identifier, version_number)]

    def _open_covers(self, source_identifier: str, version_number: int, anchor_path: str) -> bool:
        target = self.config.anchors.get(_anchor_key(source_identifier, version_number, anchor_path))
        if target is None:
            return False
        for event in self.config.open_events.values():
            if event.source_identifier != source_identifier:
                continue
            if event.version_number != version_number:
                continue
            start = self.config.anchors.get(
                _anchor_key(source_identifier, version_number, event.anchor_from)
            )
            end = self.config.anchors.get(_anchor_key(source_identifier, version_number, event.anchor_to))
            if start is None or end is None:
                continue
            if start.order_index <= target.order_index <= end.order_index:
                return True
        return False

    def _search_haystack(self, source: LegalSource) -> str:
        parts = [source.title, source.official_citation, source.structural_path, " ".join(source.topic_terms)]
        for anchor in self._anchors_for(source.source_identifier, source.current_version_number):
            parts.append(anchor.heading)
            parts.append(anchor.text)
        return " \n ".join(parts).lower()

    def _build_links(
        self,
        from_source_identifier: str,
        from_version_number: int,
        link_rows: List[dict],
        from_anchor_paths: List[str],
        forbid_self_target: bool,
    ) -> List[SourceLink]:
        built: List[SourceLink] = []
        for position, row in enumerate(link_rows):
            where = f"links[{position}]"
            to_source_identifier = _req_str(row.get("to_source_identifier"), f"{where}.to_source_identifier")
            link_type = _req_str(row.get("link_type"), f"{where}.link_type")
            if link_type not in LINK_TYPES:
                raise ValueError(
                    f"{where}.link_type must be one of {', '.join(LINK_TYPES)}; got {link_type!r}."
                )
            as_printed = _req_str(row.get("as_printed_citation"), f"{where}.as_printed_citation")
            description = _req_str(row.get("description"), f"{where}.description")
            target = self.config.sources.get(to_source_identifier)
            if target is None:
                raise ValueError(
                    f"{where}.to_source_identifier: {to_source_identifier!r} is not an indexed source; "
                    f"register the target before linking to it."
                )
            if forbid_self_target and to_source_identifier == from_source_identifier:
                raise ValueError(
                    f"{where}.to_source_identifier: a new version may not link back to its own source "
                    f"{from_source_identifier}; the predecessor it supersedes is not a target."
                )
            from_anchor_path = _opt_str(row.get("from_anchor_path"), f"{where}.from_anchor_path")
            if from_anchor_path is not None and from_anchor_path not in from_anchor_paths:
                raise ValueError(
                    f"{where}.from_anchor_path: {from_anchor_path!r} is not an anchor of version "
                    f"{from_version_number} of {from_source_identifier}; "
                    f"existing anchors: {', '.join(from_anchor_paths)}."
                )
            to_anchor_path = _opt_str(row.get("to_anchor_path"), f"{where}.to_anchor_path")
            if to_anchor_path is not None:
                target_paths = self._anchor_paths(target.source_identifier, target.current_version_number)
                if to_anchor_path not in target_paths:
                    raise ValueError(
                        f"{where}.to_anchor_path: {to_anchor_path!r} is not an anchor of version "
                        f"{target.current_version_number} of {target.source_identifier}; "
                        f"existing anchors: {', '.join(target_paths)}."
                    )
            built.append(
                SourceLink(
                    from_source_identifier=from_source_identifier,
                    from_version_number=from_version_number,
                    from_anchor_path=from_anchor_path,
                    to_source_identifier=to_source_identifier,
                    to_anchor_path=to_anchor_path,
                    link_type=link_type,
                    as_printed_citation=as_printed,
                    description=description,
                )
            )
        return built

    def _build_anchors(
        self, source_identifier: str, version_number: int, anchor_rows: List[dict]
    ) -> List[SourceAnchor]:
        if not anchor_rows:
            raise ValueError("anchors must contain at least one anchor object.")
        built: List[SourceAnchor] = []
        seen: List[str] = []
        for position, row in enumerate(anchor_rows):
            where = f"anchors[{position}]"
            anchor_path = _req_str(row.get("anchor_path"), f"{where}.anchor_path")
            anchor_type = _req_str(row.get("anchor_type"), f"{where}.anchor_type")
            if anchor_type not in ANCHOR_TYPES:
                raise ValueError(
                    f"{where}.anchor_type must be one of {', '.join(ANCHOR_TYPES)}; got {anchor_type!r}."
                )
            heading = _req_str(row.get("heading"), f"{where}.heading")
            text = _req_str(row.get("text"), f"{where}.text")
            if anchor_path in seen:
                raise ValueError(
                    f"{where}.anchor_path: {anchor_path!r} is duplicated in this anchor set; "
                    f"each anchor_path may appear once per version."
                )
            seen.append(anchor_path)
            built.append(
                SourceAnchor(
                    source_identifier=source_identifier,
                    version_number=version_number,
                    anchor_path=anchor_path,
                    anchor_type=anchor_type,
                    heading=heading,
                    text=text,
                    order_index=position + 1,
                )
            )
        return built

    def _seed(self) -> None:
        if self.config.sources:
            return
        for row in SEED_SOURCES:
            source_identifier = row["source_identifier"]
            self.config.sources[source_identifier] = LegalSource(
                source_identifier=source_identifier,
                source_kind=row["source_kind"],
                jurisdiction=row["jurisdiction"],
                title=row["title"],
                official_citation=row["official_citation"],
                issuing_body=row["issuing_body"],
                structural_path=row["structural_path"],
                topic_terms=list(row["topic_terms"]),
                status="active",
                current_version_number=1,
                indexed_at=OPENING_TIME,
            )
            self.config.versions[_version_key(source_identifier, 1)] = SourceVersion(
                source_identifier=source_identifier,
                version_number=1,
                edition_label=row["edition_label"],
                effective_date=row["effective_date"],
                published_date=row["published_date"],
                amendment_citation=row["amendment_citation"],
                change_summary=None,
                status="current",
                indexed_at=OPENING_TIME,
            )
            for index, anchor in enumerate(row["anchors"], start=1):
                self.config.anchors[_anchor_key(source_identifier, 1, anchor["anchor_path"])] = SourceAnchor(
                    source_identifier=source_identifier,
                    version_number=1,
                    anchor_path=anchor["anchor_path"],
                    anchor_type=anchor["anchor_type"],
                    heading=anchor["heading"],
                    text=anchor["text"],
                    order_index=index,
                )
        for link in SEED_LINKS:
            key = self._next_link_id()
            self.config.links[key] = SourceLink(**link)


    # -- discovery and reading -------------------------------------------

    @tool
    def search_sources(
        self,
        query: Optional[str] = None,
        source_kind: Optional[str] = None,
        jurisdiction: Optional[str] = None,
        official_citation_contains: Optional[str] = None,
        topic_term: Optional[str] = None,
        include_retired: Optional[bool] = None,
        limit: Optional[int] = None,
        offset: Optional[int] = None,
    ) -> dict:
        """Search the indexed corpus of statutes, regulations, court rules and case digests.

        Free text matches the title, printed citation, structural path, topic terms and the anchor
        headings and text of each source's current version; every supplied filter must match. Rows
        carry no anchor text, so open the chosen source with get_source and open_source_anchor next.

        Args:
            query: Free text; omitted or empty means no text filter.
            source_kind: statute, regulation, court_rule or case_digest.
            jurisdiction: Florida or United States.
            official_citation_contains: Case-insensitive substring of the printed citation, e.g. "83.56".
            topic_term: Exact topic label from the source's topic_terms, e.g. "landlord-tenant".
            include_retired: Include sources with status retired. Default false.
            limit: Page size 1-50. Default 20.
            offset: Zero-based row offset. Default 0.

        Returns:
            {count, limit, offset, results:[{source_identifier, source_kind, jurisdiction, title,
            official_citation, structural_path, topic_terms, status, current_version_number}]}.
        """
        try:
            if source_kind is not None:
                kind = _req_str(source_kind, "source_kind")
                if kind not in SOURCE_KINDS:
                    return _refusal(
                        "invalid_source_kind",
                        f"source_kind must be one of {', '.join(SOURCE_KINDS)}.",
                        "source_kind",
                    )
            if jurisdiction is not None:
                juris = _req_str(jurisdiction, "jurisdiction")
                if juris not in JURISDICTIONS:
                    return _refusal(
                        "invalid_jurisdiction",
                        f"jurisdiction must be one of {', '.join(JURISDICTIONS)}.",
                        "jurisdiction",
                    )
            text_query = _opt_str(query, "query", allow_blank=True)
            citation_fragment = _opt_str(
                official_citation_contains, "official_citation_contains", allow_blank=True
            )
            topic = _opt_str(topic_term, "topic_term", allow_blank=True)
            page_limit = _opt_int(limit, "limit", default=20, minimum=1, maximum=50)
            page_offset = _opt_int(offset, "offset", default=0, minimum=0)
            retired_flag = _bool_flag(include_retired, False)
        except ValueError as exc:
            return _refusal("invalid_argument", str(exc))

        tokens = [t for t in (text_query or "").lower().split() if t]
        rows: List[dict] = []
        for source in self.config.sources.values():
            if not retired_flag and source.status == "retired":
                continue
            if source_kind is not None and source.source_kind != source_kind:
                continue
            if jurisdiction is not None and source.jurisdiction != jurisdiction:
                continue
            if topic is not None and topic not in source.topic_terms:
                continue
            if citation_fragment and citation_fragment.strip().lower() not in source.official_citation.lower():
                continue
            if tokens:
                haystack = self._search_haystack(source)
                if not all(token in haystack for token in tokens):
                    continue
            rows.append(self._source_summary(source))
        rows.sort(key=lambda r: (r["source_kind"], r["source_identifier"]))
        total = len(rows)
        window = rows[page_offset : page_offset + page_limit]
        return {"count": total, "limit": page_limit, "offset": page_offset, "results": window}

    @tool
    def get_source(self, source_identifier: str) -> dict:
        """Read one indexed source with its whole version chain and dependent counts.

        Use it after search_sources to see whether the work has been amended, which version is
        current, and how many notes depend on it before opening or noting.

        Args:
            source_identifier: Identifier from search_sources or register_source, e.g. SRC-FL-STAT-83.56.

        Returns:
            The source metadata plus versions oldest-first (status, effective date, supersession link,
            reason code, anchor_count), link_counts and note_counts; unknown identifiers are refused.
        """
        try:
            identifier = _req_str(source_identifier, "source_identifier")
        except ValueError as exc:
            return _refusal("invalid_argument", str(exc), "source_identifier")
        source = self.config.sources.get(identifier)
        if source is None:
            return _refusal(
                "source_not_found",
                f"No indexed source with identifier {identifier}.",
                "source_identifier",
            )
        return self._source_detail(source)

    @tool
    def get_source_version(self, source_identifier: str, version_number: int) -> dict:
        """Read one indexed version's metadata and anchor inventory by path, type and heading.

        Anchor text is not returned here; open the version with open_source_anchor to read it and to
        authorise a note. Use this to plan an open range or confirm which anchors exist after a renumbering.

        Args:
            source_identifier: Identifier from search_sources, e.g. SRC-FL-STAT-83.56.
            version_number: Version number from the chain returned by get_source, starting at 1.

        Returns:
            Version metadata (edition label, effective and published dates, amendment citation, change
            summary, status, supersession fields), ordered anchors without text, link_counts and note_counts.
        """
        try:
            identifier = _req_str(source_identifier, "source_identifier")
            number = _req_int(version_number, "version_number")
        except ValueError as exc:
            return _refusal("invalid_argument", str(exc))
        source = self.config.sources.get(identifier)
        if source is None:
            return _refusal(
                "source_not_found",
                f"No indexed source with identifier {identifier}.",
                "source_identifier",
            )
        version = self.config.versions.get(_version_key(identifier, number))
        if version is None:
            numbers = [v.version_number for v in self._versions_for(identifier)]
            return _refusal(
                "version_not_found",
                f"{identifier} has versions {', '.join(str(n) for n in numbers)} only; "
                f"version {number} does not exist.",
                "version_number",
            )
        payload = self._version_payload(version)
        payload.pop("anchor_count", None)
        payload["source_identifier"] = identifier
        payload["official_citation"] = source.official_citation
        payload["source_status"] = source.status
        payload["anchors"] = [
            self._anchor_payload(a, with_text=False) for a in self._anchors_for(identifier, number)
        ]
        payload["link_counts"] = {
            "outbound": len(self._links_from(identifier, number)),
            "inbound": len([l for l in self._links_to(identifier) if l.from_version_number == number])
            if number == source.current_version_number
            else 0,
        }
        payload["note_counts"] = self._note_counts_for_version(identifier, number)
        return payload

    @tool
    def open_source_anchor(
        self,
        source_identifier: str,
        version_number: int,
        anchor_from: str,
        anchor_to: Optional[str] = None,
    ) -> dict:
        """Open one exact version at an anchor range and read its text; the open authorises a later note.

        Superseded versions and retired sources stay openable so their text remains explainable, but a
        retired source still cannot be noted. Each call records one open event at the current time.

        Args:
            source_identifier: Identifier from search_sources, e.g. SRC-FL-STAT-83.56.
            version_number: Exact version to read, from the chain in get_source.
            anchor_from: First anchor path as printed, e.g. "83.56(3)" or "para. 12".
            anchor_to: Last anchor path of the inclusive range; omit to open anchor_from alone.

        Returns:
            The opened anchors in order with full text, heading-only neighbouring anchors, version status and
            effective_date, in_effect as of the clinic business date, source status and opened_at.
        """
        try:
            identifier = _req_str(source_identifier, "source_identifier")
            number = _req_int(version_number, "version_number")
            first = _req_str(anchor_from, "anchor_from")
            last = _opt_str(anchor_to, "anchor_to")
        except ValueError as exc:
            return _refusal("invalid_argument", str(exc))
        source = self.config.sources.get(identifier)
        if source is None:
            return _refusal(
                "source_not_found",
                f"No indexed source with identifier {identifier}.",
                "source_identifier",
            )
        version = self.config.versions.get(_version_key(identifier, number))
        if version is None:
            numbers = [v.version_number for v in self._versions_for(identifier)]
            return _refusal(
                "version_not_found",
                f"{identifier} has versions {', '.join(str(n) for n in numbers)} only; "
                f"version {number} does not exist.",
                "version_number",
            )
        anchors = self._anchors_for(identifier, number)
        existing = [a.anchor_path for a in anchors]
        start = next((a for a in anchors if a.anchor_path == first), None)
        if start is None:
            return _refusal(
                "anchor_not_found",
                f"Anchor {first} is not present in version {number} of {identifier}. "
                f"Existing anchors: {', '.join(existing[:10])}.",
                "anchor_from",
            )
        end = start
        if last is not None:
            end = next((a for a in anchors if a.anchor_path == last), None)
            if end is None:
                return _refusal(
                    "anchor_not_found",
                    f"Anchor {last} is not present in version {number} of {identifier}. "
                    f"Existing anchors: {', '.join(existing[:10])}.",
                    "anchor_to",
                )
            if end.order_index < start.order_index:
                return _refusal(
                    "anchor_range_reversed",
                    f"anchor_to {last} (position {end.order_index}) precedes anchor_from {first} "
                    f"(position {start.order_index}) in version {number} of {identifier}.",
                    "anchor_to",
                )
        opened = [a for a in anchors if start.order_index <= a.order_index <= end.order_index]
        previous = next((a for a in anchors if a.order_index == start.order_index - 1), None)
        following = next((a for a in anchors if a.order_index == end.order_index + 1), None)
        opened_at = self._now()
        event = SourceOpenEvent(
            source_identifier=identifier,
            version_number=number,
            anchor_from=start.anchor_path,
            anchor_to=end.anchor_path,
            opened_at=opened_at,
        )
        self.config.open_events[self._next_event_id("OPEN")] = event
        return {
            "source_identifier": identifier,
            "source_status": source.status,
            "version_number": number,
            "official_citation": source.official_citation,
            "edition_label": version.edition_label,
            "effective_date": version.effective_date,
            "in_effect": self._in_effect(version.effective_date),
            "version_status": version.status,
            "anchors": [self._anchor_payload(a, with_text=True) for a in opened],
            "neighbouring_anchors": {
                "previous": None
                if previous is None
                else {"anchor_path": previous.anchor_path, "heading": previous.heading},
                "next": None
                if following is None
                else {"anchor_path": following.anchor_path, "heading": following.heading},
            },
            "opened_at": opened_at,
        }

    @tool
    def follow_source_links(
        self,
        source_identifier: str,
        version_number: int,
        from_anchor_path: Optional[str] = None,
        direction: Optional[str] = None,
        link_type: Optional[str] = None,
    ) -> dict:
        """Follow version-scoped citation links out of a version, or inbound to a source from current versions.

        Outbound answers for the version actually being read, so a superseded version's annotations never
        leak into the current answer. Inbound is defined against the current version and refuses an explicit
        superseded version_number.

        Args:
            source_identifier: Source the walk starts (outbound) or lands (inbound) at.
            version_number: Version whose links are read; inbound requires the source's current version.
            from_anchor_path: Restrict outbound results to links leaving this anchor, e.g. "83.56(3)".
            direction: outbound (default) or inbound.
            link_type: part_of, cross_reference, annotated_by_case, cites, subsequent_history, adopted_under
                or amended_by_law; omit for all types.

        Returns:
            {source_identifier, version_number, direction, count, results:[{link_type, from_anchor_path,
            to_source_identifier, to_anchor_path, to_title, to_official_citation, as_printed_citation,
            description}]} in a stable order.
        """
        try:
            identifier = _req_str(source_identifier, "source_identifier")
            number = _req_int(version_number, "version_number")
            anchor_filter = _opt_str(from_anchor_path, "from_anchor_path")
            mode = _opt_str(direction, "direction") or "outbound"
            if mode not in ("outbound", "inbound"):
                return _refusal(
                    "invalid_direction", "direction must be one of outbound, inbound.", "direction"
                )
            kind_filter = _opt_str(link_type, "link_type")
            if kind_filter is not None and kind_filter not in LINK_TYPES:
                return _refusal(
                    "invalid_link_type",
                    f"link_type must be one of {', '.join(LINK_TYPES)}.",
                    "link_type",
                )
        except ValueError as exc:
            return _refusal("invalid_argument", str(exc))
        source = self.config.sources.get(identifier)
        if source is None:
            return _refusal(
                "source_not_found",
                f"No indexed source with identifier {identifier}.",
                "source_identifier",
            )
        version = self.config.versions.get(_version_key(identifier, number))
        if version is None:
            numbers = [v.version_number for v in self._versions_for(identifier)]
            return _refusal(
                "version_not_found",
                f"{identifier} has versions {', '.join(str(n) for n in numbers)} only; "
                f"version {number} does not exist.",
                "version_number",
            )
        if mode == "inbound":
            if number != source.current_version_number:
                return _refusal(
                    "inbound_requires_current_version",
                    f"Inbound links are answered for the current version {source.current_version_number} of "
                    f"{identifier}; version {number} is {version.status}.",
                    "version_number",
                )
            rows = self._links_to(identifier)
        else:
            rows = self._links_from(identifier, number)
            if anchor_filter is not None:
                rows = [l for l in rows if (l.from_anchor_path or "") == anchor_filter]
        if kind_filter is not None:
            rows = [l for l in rows if l.link_type == kind_filter]
        return {
            "source_identifier": identifier,
            "version_number": number,
            "direction": mode,
            "count": len(rows),
            "results": [self._link_payload(l) for l in rows],
        }

    @tool
    def list_source_notes(
        self,
        matter_reference: Optional[str] = None,
        source_identifier: Optional[str] = None,
        version_number: Optional[int] = None,
        status: Optional[str] = None,
        date_from: Optional[str] = None,
        date_to: Optional[str] = None,
        limit: Optional[int] = None,
        offset: Optional[int] = None,
    ) -> dict:
        """List source notes for the per-matter handoff or the stale-note queue.

        Every supplied filter must match. Notes bound to superseded versions are not hidden when status is
        omitted, so they can be found and replaced.

        Args:
            matter_reference: Exact opaque clinic matter reference carried from MatterDesk.
            source_identifier: Restrict to notes on one source, e.g. SRC-FL-STAT-83.56.
            version_number: Restrict to notes bound to one version; supply with source_identifier.
            status: current, superseded or withdrawn; omit for all statuses.
            date_from: Inclusive lower bound on note_date as YYYY-MM-DD.
            date_to: Inclusive upper bound on note_date as YYYY-MM-DD.
            limit: Page size 1-50. Default 20.
            offset: Zero-based row offset. Default 0.

        Returns:
            {count, limit, offset, results:[{note_reference, matter_reference, source_identifier,
            version_number, official_citation, anchor_path, proposition, note_date, standing_observed,
            status, bound_version_status, superseded_by_note_reference}]}, newest note first.
        """
        try:
            matter = _opt_str(matter_reference, "matter_reference", allow_blank=True)
            source_filter = _opt_str(source_identifier, "source_identifier", allow_blank=True)
            version_filter = _opt_int(version_number, "version_number")
            status_filter = _opt_str(status, "status")
            if status_filter is not None and status_filter not in NOTE_STATUSES:
                return _refusal(
                    "invalid_status",
                    f"status must be one of {', '.join(NOTE_STATUSES)}.",
                    "status",
                )
            low = None if date_from is None else _parse_calendar_date(date_from, "date_from")
            high = None if date_to is None else _parse_calendar_date(date_to, "date_to")
            if low is not None and high is not None and low > high:
                return _refusal(
                    "invalid_date_range",
                    f"date_from {low} is after date_to {high}.",
                    "date_from",
                )
            page_limit = _opt_int(limit, "limit", default=20, minimum=1, maximum=50)
            page_offset = _opt_int(offset, "offset", default=0, minimum=0)
        except ValueError as exc:
            return _refusal("invalid_argument", str(exc))
        rows = []
        for note in self.config.notes.values():
            if matter is not None and note.matter_reference != matter:
                continue
            if source_filter is not None and note.source_identifier != source_filter:
                continue
            if version_filter is not None and note.version_number != version_filter:
                continue
            if status_filter is not None and note.status != status_filter:
                continue
            if low is not None and note.note_date < low:
                continue
            if high is not None and note.note_date > high:
                continue
            rows.append(self._note_row(note))
        rows.sort(key=lambda r: (r["note_date"], r["note_reference"]), reverse=True)
        total = len(rows)
        return {
            "count": total,
            "limit": page_limit,
            "offset": page_offset,
            "results": rows[page_offset : page_offset + page_limit],
        }

    @tool
    def get_source_note(self, note_reference: str) -> dict:
        """Read one source note by its reference — the read AuthorityDesk performs.

        Withdrawn and superseded notes stay fully readable, with their anchor, proposition, note date and
        reason, and the bound version's status is reported so currency can be recomputed downstream.

        Args:
            note_reference: Note reference such as NOTE-0001, from list_source_notes or save_source_note.

        Returns:
            The note with its anchor heading and bounded text preview, the standing snapshot, supersession
            and withdrawal links, matter-key history, bound_version status and in_effect, and its event trail.
        """
        try:
            reference = _req_str(note_reference, "note_reference")
        except ValueError as exc:
            return _refusal("invalid_argument", str(exc), "note_reference")
        note = self.config.notes.get(reference)
        if note is None:
            return _refusal(
                "note_not_found",
                f"No source note with reference {reference}.",
                "note_reference",
            )
        anchor = self.config.anchors.get(
            _anchor_key(note.source_identifier, note.version_number, note.anchor_path)
        )
        payload = self._note_payload(note)
        payload["anchor_heading"] = anchor.heading if anchor else None
        payload["anchor_type"] = anchor.anchor_type if anchor else None
        payload["anchor_text_preview"] = _preview(anchor.text) if anchor else None
        trail: List[dict] = []
        for event in self.config.open_events.values():
            if event.source_identifier != note.source_identifier:
                continue
            if event.version_number != note.version_number:
                continue
            if event.opened_at > note.saved_at:
                continue
            trail.append(
                {
                    "event": "opened",
                    "at": event.opened_at,
                    "detail": f"{event.anchor_from}..{event.anchor_to}",
                }
            )
        trail.sort(key=lambda e: (e["at"], e["event"]))
        trail.extend([e.model_dump() for e in note.events])
        payload["events"] = trail
        return payload

    @tool
    def get_reference_data(self) -> dict:
        """Read every closed vocabulary this index accepts plus the clinic clock and business date.

        Use it to supply valid source_kind, anchor_type, link_type, status and reason-code values, and to see
        the clinic business date a new note will carry.

        Returns:
            {clinic, time_zone, current_time, clinic_business_date, source_kind, anchor_type, link_type,
            note_status, version_status, source_status, supersession_reason_code,
            note_withdrawal_reason_code, source_retirement_reason_code, standing_observed, jurisdiction}.
        """
        return {
            "clinic": CLINIC_NAME,
            "time_zone": CLINIC_TZ,
            "current_time": self.config.current_time,
            "clinic_business_date": self._today(),
            "source_kind": list(SOURCE_KINDS),
            "anchor_type": list(ANCHOR_TYPES),
            "link_type": list(LINK_TYPES),
            "note_status": list(NOTE_STATUSES),
            "version_status": list(VERSION_STATUSES),
            "source_status": list(SOURCE_STATUSES),
            "supersession_reason_code": list(SUPERSESSION_REASON_CODES),
            "note_withdrawal_reason_code": list(NOTE_WITHDRAWAL_REASON_CODES),
            "source_retirement_reason_code": list(SOURCE_RETIREMENT_REASON_CODES),
            "standing_observed": list(STANDING_OBSERVED),
            "jurisdiction": list(JURISDICTIONS),
        }

    # -- writes -----------------------------------------------------------

    @tool
    def register_source(
        self,
        source_kind: str,
        jurisdiction: str,
        title: str,
        official_citation: str,
        issuing_body: str,
        structural_path: str,
        topic_terms: List[str],
        edition_label: str,
        effective_date: str,
        published_date: str,
        anchors: List[Dict[str, str]],
        amendment_citation: Optional[str] = None,
        links: Optional[List[Dict[str, str]]] = None,
    ) -> dict:
        """Index a previously unheld statute, regulation, court rule or case digest with its version 1.

        Mints the source_identifier that peers carry and creates version 1 with the supplied anchors in array
        order. Links may only target an already indexed source. A refusal stores nothing.

        Args:
            source_kind: statute, regulation, court_rule or case_digest.
            jurisdiction: Florida or United States.
            title: Short work title as published.
            official_citation: Citation as printed, unique within the jurisdiction.
            issuing_body: Body that issued the work.
            structural_path: Official publication hierarchy as printed.
            topic_terms: Topic labels used by search_sources, e.g. ["landlord-tenant", "notice"].
            edition_label: Display label of version 1, e.g. "2025 Florida Statutes".
            effective_date: Calendar date version 1 takes effect, YYYY-MM-DD; may be in the future.
            published_date: Calendar date version 1 was published, YYYY-MM-DD.
            anchors: Ordered anchors, each {anchor_path, anchor_type, heading, text}.
            amendment_citation: History-note citation as printed; omit for an original act.
            links: Optional links, each {to_source_identifier, link_type, as_printed_citation, description,
                from_anchor_path?, to_anchor_path?}.

        Returns:
            The created source with its version 1 summary, anchor_count and links_created, so the operator can
            open an anchor and save a note next.
        """
        try:
            kind = _req_str(source_kind, "source_kind")
            if kind not in SOURCE_KINDS:
                return _refusal(
                    "invalid_source_kind",
                    f"source_kind must be one of {', '.join(SOURCE_KINDS)}.",
                    "source_kind",
                )
            juris = _req_str(jurisdiction, "jurisdiction")
            if juris not in JURISDICTIONS:
                return _refusal(
                    "invalid_jurisdiction",
                    f"jurisdiction must be one of {', '.join(JURISDICTIONS)}.",
                    "jurisdiction",
                )
            title_text = _req_str(title, "title")
            citation = _req_str(official_citation, "official_citation")
            body = _req_str(issuing_body, "issuing_body")
            path = _req_str(structural_path, "structural_path")
            label = _req_str(edition_label, "edition_label")
            effective = _parse_calendar_date(effective_date, "effective_date")
            published = _parse_calendar_date(published_date, "published_date")
            amendment = _opt_str(amendment_citation, "amendment_citation")
            if not isinstance(topic_terms, list) or not topic_terms:
                raise ValueError("topic_terms must be a non-empty array of topic labels.")
            topics: List[str] = []
            for position, term in enumerate(topic_terms):
                topics.append(_req_str(term, f"topic_terms[{position}]"))
            anchor_rows = _opt_list(anchors, "anchors")
            link_rows = _opt_list(links, "links")
        except ValueError as exc:
            return _refusal("invalid_argument", str(exc))

        for existing in self.config.sources.values():
            if existing.jurisdiction != juris:
                continue
            if _norm_citation(existing.official_citation) == _norm_citation(citation):
                return _refusal(
                    "duplicate_citation",
                    f"{citation} is already indexed for {juris} as {existing.source_identifier}; register a "
                    f"distinct source only when the citation form itself differs.",
                    "official_citation",
                )

        base_identifier = _source_identifier_for(kind, juris, citation)
        source_identifier = base_identifier
        suffix = 1
        while source_identifier in self.config.sources:
            suffix += 1
            source_identifier = f"{base_identifier}-{suffix}"

        try:
            new_anchors = self._build_anchors(source_identifier, 1, anchor_rows)
            new_links = self._build_links(
                source_identifier,
                1,
                link_rows,
                [a.anchor_path for a in new_anchors],
                forbid_self_target=True,
            )
        except ValueError as exc:
            return _refusal("invalid_argument", str(exc))

        now = self._now()
        source = LegalSource(
            source_identifier=source_identifier,
            source_kind=kind,
            jurisdiction=juris,
            title=title_text,
            official_citation=citation,
            issuing_body=body,
            structural_path=path,
            topic_terms=topics,
            status="active",
            current_version_number=1,
            indexed_at=now,
        )
        version = SourceVersion(
            source_identifier=source_identifier,
            version_number=1,
            edition_label=label,
            effective_date=effective,
            published_date=published,
            amendment_citation=amendment,
            change_summary=None,
            status="current",
            indexed_at=now,
        )

        self.config.sources[source_identifier] = source
        self.config.versions[_version_key(source_identifier, 1)] = version
        for anchor in new_anchors:
            self.config.anchors[
                _anchor_key(source_identifier, 1, anchor.anchor_path)
            ] = anchor
        for link in new_links:
            self.config.links[self._next_link_id()] = link

        return {
            "source_identifier": source_identifier,
            "source_kind": source.source_kind,
            "jurisdiction": source.jurisdiction,
            "title": source.title,
            "official_citation": source.official_citation,
            "issuing_body": source.issuing_body,
            "structural_path": source.structural_path,
            "topic_terms": list(source.topic_terms),
            "status": source.status,
            "current_version_number": source.current_version_number,
            "indexed_at": source.indexed_at,
            "versions": [
                {
                    "version_number": 1,
                    "edition_label": version.edition_label,
                    "effective_date": version.effective_date,
                    "published_date": version.published_date,
                    "amendment_citation": version.amendment_citation,
                    "status": version.status,
                    "anchor_count": len(new_anchors),
                }
            ],
            "anchors": [self._anchor_payload(a, with_text=False) for a in new_anchors],
            "links_created": len(new_links),
        }

    @tool
    def record_source_version(
        self,
        source_identifier: str,
        supersession_reason_code: str,
        edition_label: str,
        effective_date: str,
        published_date: str,
        amendment_citation: str,
        change_summary: str,
        anchors: List[Dict[str, str]],
        links: Optional[List[Dict[str, str]]] = None,
    ) -> dict:
        """Index an amended, re-enacted, corrected or reissued version, superseding the predecessor.

        The version number is derived as current_version_number + 1 and cannot be supplied. The new anchor set
        is authoritative for the new version; the predecessor keeps its own anchors and notes and becomes
        superseded in the same call, so a fresh note may then rest on the new version.

        Args:
            source_identifier: Source being versioned, from search_sources or get_source.
            supersession_reason_code: amended, repealed_and_reenacted, corrected_text or reissued.
            edition_label: Display label of the new version, e.g. "2026 Florida Statutes".
            effective_date: Calendar date the new version takes effect, YYYY-MM-DD; not before the predecessor.
            published_date: Calendar date the new version was published, YYYY-MM-DD.
            amendment_citation: History-note citation as printed, e.g. "s. 4, ch. 2026-21, Laws of Fla.".
            change_summary: What changed relative to the predecessor.
            anchors: Complete anchor set for the new version, each {anchor_path, anchor_type, heading, text}.
            links: Optional links hanging off the new version, same shape as register_source links.

        Returns:
            The new version summary, the superseded predecessor with its successor link and reason code, and
            links_created.
        """
        try:
            identifier = _req_str(source_identifier, "source_identifier")
            reason = _req_str(supersession_reason_code, "supersession_reason_code")
            if reason not in SUPERSESSION_REASON_CODES:
                return _refusal(
                    "invalid_supersession_reason_code",
                    f"supersession_reason_code must be one of {', '.join(SUPERSESSION_REASON_CODES)}.",
                    "supersession_reason_code",
                )
            label = _req_str(edition_label, "edition_label")
            effective = _parse_calendar_date(effective_date, "effective_date")
            published = _parse_calendar_date(published_date, "published_date")
            amendment = _req_str(amendment_citation, "amendment_citation")
            summary = _req_str(change_summary, "change_summary")
            anchor_rows = _opt_list(anchors, "anchors")
            link_rows = _opt_list(links, "links")
        except ValueError as exc:
            return _refusal("invalid_argument", str(exc))

        source = self.config.sources.get(identifier)
        if source is None:
            return _refusal(
                "source_not_found",
                f"No indexed source with identifier {identifier}.",
                "source_identifier",
            )
        if source.status == "retired":
            return _refusal(
                "source_retired",
                f"{identifier} is retired ({source.retirement_reason_code}); a retired source accepts no new "
                f"version. Register the correct document separately.",
                "source_identifier",
            )
        predecessor = self._require_version(source, source.current_version_number)
        if effective < predecessor.effective_date:
            return _refusal(
                "effective_date_precedes_predecessor",
                f"effective_date {effective} precedes the effective_date {predecessor.effective_date} of "
                f"version {predecessor.version_number} of {identifier}.",
                "effective_date",
            )

        new_number = source.current_version_number + 1
        try:
            new_anchors = self._build_anchors(identifier, new_number, anchor_rows)
            new_links = self._build_links(
                identifier,
                new_number,
                link_rows,
                [a.anchor_path for a in new_anchors],
                forbid_self_target=True,
            )
        except ValueError as exc:
            return _refusal("invalid_argument", str(exc))

        now = self._now()
        version = SourceVersion(
            source_identifier=identifier,
            version_number=new_number,
            edition_label=label,
            effective_date=effective,
            published_date=published,
            amendment_citation=amendment,
            change_summary=summary,
            status="current",
            indexed_at=now,
        )

        self.config.versions[_version_key(identifier, new_number)] = version
        for anchor in new_anchors:
            self.config.anchors[_anchor_key(identifier, new_number, anchor.anchor_path)] = anchor
        for link in new_links:
            self.config.links[self._next_link_id()] = link

        predecessor.status = "superseded"
        predecessor.superseded_at = now
        predecessor.superseded_by_version_number = new_number
        predecessor.supersession_reason_code = reason
        source.current_version_number = new_number
        source.indexed_at = now

        return {
            "source_identifier": identifier,
            "current_version_number": source.current_version_number,
            "new_version": {
                "version_number": new_number,
                "edition_label": version.edition_label,
                "effective_date": version.effective_date,
                "published_date": version.published_date,
                "amendment_citation": version.amendment_citation,
                "change_summary": version.change_summary,
                "status": version.status,
                "anchor_count": len(new_anchors),
                "in_effect": self._in_effect(version.effective_date),
            },
            "superseded_version": {
                "version_number": predecessor.version_number,
                "status": predecessor.status,
                "superseded_at": predecessor.superseded_at,
                "superseded_by_version_number": predecessor.superseded_by_version_number,
                "supersession_reason_code": predecessor.supersession_reason_code,
            },
            "links_created": len(new_links),
        }

    @tool
    def save_source_note(
        self,
        matter_reference: str,
        source_identifier: str,
        version_number: int,
        anchor_path: str,
        proposition: str,
        standing_observed: str,
        notice_reference: Optional[str] = None,
        notice_effective_date: Optional[str] = None,
    ) -> dict:
        """Save one dated source note for one clinic matter, binding a source version, anchor and proposition.

        The note carries the CiteWatch standing the librarian read for that exact version; StatuteShelf stores
        it and never re-adjudicates it later. A note may only rest on the current version of an active source,
        at an anchor previously opened in that same version, so open the anchor first.

        Args:
            matter_reference: Opaque clinic matter reference carried from MatterDesk, e.g. CLM-2026-0417.
            source_identifier: Source noted, e.g. SRC-FL-STAT-83.56.
            version_number: Exact version noted; must be the source's current version.
            anchor_path: Anchor read and noted, e.g. "83.56(3)"; must have been opened in that version.
            proposition: The single proposition taken from that anchor, in the librarian's words.
            standing_observed: current or flagged — the CiteWatch standing read immediately before saving.
            notice_reference: Opaque CiteWatch notice reference; required when flagged, otherwise omit.
            notice_effective_date: Calendar date the observed notice takes effect, YYYY-MM-DD; required when
                flagged, otherwise omit.

        Returns:
            {note_reference, matter_reference, source_identifier, version_number, official_citation, anchor_path,
            proposition, note_date, standing_observed, notice_reference, notice_effective_date, status,
            bound_version, saved_at}; bound_version.in_effect is false for a not-yet-effective version.
        """
        try:
            matter = _req_str(matter_reference, "matter_reference")
            identifier = _req_str(source_identifier, "source_identifier")
            number = _req_int(version_number, "version_number")
            anchor_path_value = _req_str(anchor_path, "anchor_path")
            statement = _req_str(proposition, "proposition")
            standing = _req_str(standing_observed, "standing_observed")
            if standing not in STANDING_OBSERVED:
                return _refusal(
                    "invalid_standing_observed",
                    f"standing_observed must be one of {', '.join(STANDING_OBSERVED)}.",
                    "standing_observed",
                )
            notice_ref = _opt_str(notice_reference, "notice_reference")
            notice_date = (
                None
                if notice_effective_date is None
                else _parse_calendar_date(notice_effective_date, "notice_effective_date")
            )
            if standing == "current":
                if notice_ref is not None or notice_date is not None:
                    return _refusal(
                        "notice_not_allowed",
                        "notice_reference and notice_effective_date must be omitted when standing_observed is "
                        "current; supply them only when the version is already flagged.",
                        "notice_reference",
                    )
            else:
                if notice_ref is None or notice_date is None:
                    return _refusal(
                        "notice_required",
                        "standing_observed flagged requires both notice_reference and notice_effective_date as "
                        "read from CiteWatch for this exact version.",
                        "notice_reference",
                    )
        except ValueError as exc:
            return _refusal("invalid_argument", str(exc))

        source = self.config.sources.get(identifier)
        if source is None:
            return _refusal(
                "source_not_found",
                f"No indexed source with identifier {identifier}.",
                "source_identifier",
            )
        if source.status == "retired":
            return _refusal(
                "source_retired",
                f"{identifier} is retired ({source.retirement_reason_code}); no new note may rest on it. "
                f"Register the correct document and note that instead.",
                "source_identifier",
            )
        version = self.config.versions.get(_version_key(identifier, number))
        if version is None:
            numbers = [v.version_number for v in self._versions_for(identifier)]
            return _refusal(
                "version_not_found",
                f"{identifier} has versions {', '.join(str(n) for n in numbers)} only; version {number} does "
                f"not exist.",
                "version_number",
            )
        if number != source.current_version_number or version.status != "current":
            return _refusal(
                "version_not_current",
                f"Version {number} of {identifier} is {version.status}; notes must bind the current version "
                f"{source.current_version_number}. Record the amended version first, then note that.",
                "version_number",
            )
        anchor = self.config.anchors.get(_anchor_key(identifier, number, anchor_path_value))
        if anchor is None:
            return _refusal(
                "anchor_not_found",
                f"Anchor {anchor_path_value} is not present in version {number} of {identifier}. "
                f"Existing anchors: {', '.join(self._anchor_paths(identifier, number)[:10])}.",
                "anchor_path",
            )
        if not self._open_covers(identifier, number, anchor_path_value):
            return _refusal(
                "anchor_not_opened",
                f"Anchor {anchor_path_value} of version {number} of {identifier} has not been opened by "
                f"open_source_anchor; read the text in this exact version before noting it.",
                "anchor_path",
            )
        for existing in self.config.notes.values():
            if (
                existing.status == "current"
                and existing.matter_reference == matter
                and existing.source_identifier == identifier
                and existing.version_number == number
                and existing.anchor_path == anchor_path_value
                and existing.proposition == statement
            ):
                return _refusal(
                    "duplicate_note",
                    f"{existing.note_reference} already holds this proposition for matter {matter} on "
                    f"{identifier} version {number} at {anchor_path_value}; hand that reference on instead of "
                    f"saving it twice.",
                    "proposition",
                )

        now = self._now()
        reference = self._next_note_reference()
        note = SourceNote(
            note_reference=reference,
            matter_reference=matter,
            source_identifier=identifier,
            version_number=number,
            anchor_path=anchor_path_value,
            proposition=statement,
            note_date=self._today(),
            standing_observed=standing,
            notice_reference=notice_ref,
            notice_effective_date=notice_date,
            status="current",
            saved_at=now,
            events=[NoteEvent(event="saved", at=now, detail=f"standing observed: {standing}")],
        )
        self.config.notes[reference] = note
        return {
            "note_reference": note.note_reference,
            "matter_reference": note.matter_reference,
            "source_identifier": note.source_identifier,
            "version_number": note.version_number,
            "official_citation": source.official_citation,
            "anchor_path": note.anchor_path,
            "proposition": note.proposition,
            "note_date": note.note_date,
            "standing_observed": note.standing_observed,
            "notice_reference": note.notice_reference,
            "notice_effective_date": note.notice_effective_date,
            "status": note.status,
            "superseded_by_note_reference": note.superseded_by_note_reference,
            "replaces_note_reference": note.replaces_note_reference,
            "bound_version": self._bound_version_payload(note),
            "saved_at": note.saved_at,
        }

    @tool
    def supersede_source_note(self, note_reference: str, replacement_note_reference: str) -> dict:
        """Retire a note in favour of a fresher note on the current version of the same matter.

        The stale note keeps its wording, anchor and date and stops being citable; the replacement records the
        reference it replaced. Both notes must be current, name the same matter, and the replacement must rest
        on a version that is still current.

        Args:
            note_reference: The current note being retired, e.g. NOTE-0001.
            replacement_note_reference: The current note taking its place for the same matter, e.g. NOTE-0004.

        Returns:
            Both notes with their resulting statuses and bound version statuses, including the replacement's
            replaces_note_reference.
        """
        try:
            old_ref = _req_str(note_reference, "note_reference")
            new_ref = _req_str(replacement_note_reference, "replacement_note_reference")
        except ValueError as exc:
            return _refusal("invalid_argument", str(exc))
        if old_ref == new_ref:
            return _refusal(
                "same_note_reference",
                "replacement_note_reference must differ from note_reference.",
                "replacement_note_reference",
            )
        old_note = self.config.notes.get(old_ref)
        if old_note is None:
            return _refusal(
                "note_not_found", f"No source note with reference {old_ref}.", "note_reference"
            )
        new_note = self.config.notes.get(new_ref)
        if new_note is None:
            return _refusal(
                "note_not_found",
                f"No source note with reference {new_ref}.",
                "replacement_note_reference",
            )
        if old_note.status != "current":
            return _refusal(
                "note_not_current",
                f"{old_ref} is {old_note.status}; only a current note can be superseded.",
                "note_reference",
            )
        if new_note.status != "current":
            return _refusal(
                "replacement_not_current",
                f"{new_ref} is {new_note.status}; a replacement must itself be current.",
                "replacement_note_reference",
            )
        if old_note.matter_reference != new_note.matter_reference:
            return _refusal(
                "matter_mismatch",
                f"{old_ref} belongs to matter {old_note.matter_reference} but {new_ref} belongs to "
                f"{new_note.matter_reference}; a replacement must name the same matter.",
                "replacement_note_reference",
            )
        replacement_source = self.config.sources.get(new_note.source_identifier)
        replacement_version = self.config.versions.get(
            _version_key(new_note.source_identifier, new_note.version_number)
        )
        if replacement_source is None or replacement_version is None:
            return _refusal(
                "replacement_version_missing",
                f"{new_ref} is not bound to an indexed version.",
                "replacement_note_reference",
            )
        if (
            replacement_version.status != "current"
            or replacement_version.version_number != replacement_source.current_version_number
        ):
            return _refusal(
                "replacement_not_current",
                f"{new_ref} is bound to {replacement_version.status} version "
                f"{replacement_version.version_number} of {new_note.source_identifier}; a replacement must rest "
                f"on the current version {replacement_source.current_version_number}.",
                "replacement_note_reference",
            )

        now = self._now()
        old_note.status = "superseded"
        old_note.superseded_by_note_reference = new_ref
        old_note.superseded_at = now
        old_note.events.append(NoteEvent(event="superseded", at=now, detail=f"replaced by {new_ref}"))
        new_note.replaces_note_reference = old_ref
        new_note.events.append(NoteEvent(event="replaces", at=now, detail=f"replaces {old_ref}"))

        old_version = self.config.versions.get(
            _version_key(old_note.source_identifier, old_note.version_number)
        )
        return {
            "note_reference": old_note.note_reference,
            "status": old_note.status,
            "superseded_by_note_reference": old_note.superseded_by_note_reference,
            "superseded_at": old_note.superseded_at,
            "bound_version": {
                "version_number": old_note.version_number,
                "status": old_version.status if old_version else None,
            },
            "replacement_note_reference": new_note.note_reference,
            "replacement_status": new_note.status,
            "replacement_replaces_note_reference": new_note.replaces_note_reference,
            "replacement_bound_version": {
                "version_number": new_note.version_number,
                "status": replacement_version.status,
            },
        }

    @tool
    def withdraw_source_note(
        self,
        note_reference: str,
        reason_code: str,
        withdrawal_note: Optional[str] = None,
    ) -> dict:
        """Terminally retract a note recorded in error, keeping its anchor, proposition and reason readable.

        Allowed from current or superseded so a proposition itself found wrong can still be retracted. Recovery
        is a fresh note, never an edit or reinstatement.

        Args:
            note_reference: Note to retract, e.g. NOTE-0002.
            reason_code: mis_keyed_matter, wrong_source, wrong_version, wrong_anchor,
                proposition_not_supported, duplicate, source_retracted or other.
            withdrawal_note: Short explanation retained with the note; required when reason_code is other.

        Returns:
            The withdrawn note's reference, status, reason code and note, unchanged anchor, proposition and
            note date, its bound version status and withdrawn_at.
        """
        try:
            reference = _req_str(note_reference, "note_reference")
            reason = _req_str(reason_code, "reason_code")
            if reason not in NOTE_WITHDRAWAL_REASON_CODES:
                return _refusal(
                    "invalid_reason_code",
                    f"reason_code must be one of {', '.join(NOTE_WITHDRAWAL_REASON_CODES)}.",
                    "reason_code",
                )
            explanation = _opt_str(withdrawal_note, "withdrawal_note", allow_blank=True)
            if reason == "other" and (explanation is None or explanation.strip() == ""):
                return _refusal(
                    "withdrawal_note_required",
                    "withdrawal_note is required when reason_code is other.",
                    "withdrawal_note",
                )
        except ValueError as exc:
            return _refusal("invalid_argument", str(exc))
        note = self.config.notes.get(reference)
        if note is None:
            return _refusal(
                "note_not_found", f"No source note with reference {reference}.", "note_reference"
            )
        if note.status == "withdrawn":
            return _refusal(
                "note_already_withdrawn", f"{reference} is already withdrawn.", "note_reference"
            )
        now = self._now()
        note.status = "withdrawn"
        note.withdrawal_reason_code = reason
        note.withdrawal_note = explanation
        note.withdrawn_at = now
        note.events.append(NoteEvent(event="withdrawn", at=now, detail=reason))
        version = self.config.versions.get(_version_key(note.source_identifier, note.version_number))
        return {
            "note_reference": note.note_reference,
            "status": note.status,
            "withdrawal_reason_code": note.withdrawal_reason_code,
            "withdrawal_note": note.withdrawal_note,
            "source_identifier": note.source_identifier,
            "anchor_path": note.anchor_path,
            "proposition": note.proposition,
            "note_date": note.note_date,
            "bound_version": {
                "version_number": note.version_number,
                "status": version.status if version else None,
            },
            "withdrawn_at": note.withdrawn_at,
        }

    @tool
    def correct_note_matter_reference(
        self, note_reference: str, corrected_matter_reference: str, reason: str
    ) -> dict:
        """Append-only correction of a mis-keyed clinic matter reference on a current note.

        Only the matter key changes: the source, version, anchor and proposition are never correctable here, and
        every earlier value stays readable in the note's history. Superseded or withdrawn notes are refused
        because recovery there is a fresh note.

        Args:
            note_reference: Note whose matter key is wrong, e.g. NOTE-0003.
            corrected_matter_reference: The correct opaque clinic matter reference, e.g. CLM-2026-0417.
            reason: Why the original key was wrong.

        Returns:
            The note with its new matter_reference, the appended matter_reference_history and unchanged
            research fields.
        """
        try:
            reference = _req_str(note_reference, "note_reference")
            corrected = _req_str(corrected_matter_reference, "corrected_matter_reference")
            why = _req_str(reason, "reason")
        except ValueError as exc:
            return _refusal("invalid_argument", str(exc))
        note = self.config.notes.get(reference)
        if note is None:
            return _refusal(
                "note_not_found", f"No source note with reference {reference}.", "note_reference"
            )
        if note.status != "current":
            return _refusal(
                "note_not_correctable",
                f"{reference} is {note.status}; a matter key on a {note.status} note is not correctable — save "
                f"a fresh note instead.",
                "note_reference",
            )
        source = self.config.sources.get(note.source_identifier)
        if source is None or source.status != "active":
            return _refusal(
                "source_not_active",
                f"{note.source_identifier} is not active; a matter key on a note resting on a retired source is "
                f"not correctable.",
                "note_reference",
            )
        if corrected == note.matter_reference:
            return _refusal(
                "matter_reference_unchanged",
                f"{reference} already names matter {corrected}; supply the corrected reference.",
                "corrected_matter_reference",
            )
        now = self._now()
        prior = note.matter_reference
        note.matter_reference_history.append(
            MatterKeyChange(prior_matter_reference=prior, corrected_at=now, reason=why)
        )
        note.matter_reference = corrected
        note.events.append(
            NoteEvent(event="matter_key_corrected", at=now, detail=f"{prior} -> {corrected}")
        )
        return {
            "note_reference": note.note_reference,
            "matter_reference": note.matter_reference,
            "matter_reference_history": [h.model_dump() for h in note.matter_reference_history],
            "source_identifier": note.source_identifier,
            "version_number": note.version_number,
            "anchor_path": note.anchor_path,
            "proposition": note.proposition,
            "note_date": note.note_date,
            "status": note.status,
        }

    @tool
    def retire_source(
        self, source_identifier: str, reason_code: str, reason: Optional[str] = None
    ) -> dict:
        """Terminally withdraw a wrongly indexed or retracted source so it can never be cited again.

        Versions, anchors, links and existing notes stay readable, and new versions and new notes are blocked.
        Existing notes are not withdrawn automatically.

        Args:
            source_identifier: Source to retire, e.g. SRC-FL-STAT-83.59.
            reason_code: wrong_source, duplicate, source_retracted or other.
            reason: Short explanation retained on the retired source; required when reason_code is other.

        Returns:
            The retired source with its status, reason code and reason, retired_at, current_version_number, the
            version chain statuses and dependent note_counts.
        """
        try:
            identifier = _req_str(source_identifier, "source_identifier")
            code = _req_str(reason_code, "reason_code")
            if code not in SOURCE_RETIREMENT_REASON_CODES:
                return _refusal(
                    "invalid_reason_code",
                    f"reason_code must be one of {', '.join(SOURCE_RETIREMENT_REASON_CODES)}.",
                    "reason_code",
                )
            explanation = _opt_str(reason, "reason", allow_blank=True)
            if code == "other" and (explanation is None or explanation.strip() == ""):
                return _refusal(
                    "reason_required",
                    "reason is required when reason_code is other.",
                    "reason",
                )
        except ValueError as exc:
            return _refusal("invalid_argument", str(exc))
        source = self.config.sources.get(identifier)
        if source is None:
            return _refusal(
                "source_not_found",
                f"No indexed source with identifier {identifier}.",
                "source_identifier",
            )
        if source.status == "retired":
            return _refusal(
                "source_already_retired", f"{identifier} is already retired.", "source_identifier"
            )
        now = self._now()
        source.status = "retired"
        source.retirement_reason_code = code
        source.retirement_reason = explanation
        source.retired_at = now
        return {
            "source_identifier": source.source_identifier,
            "status": source.status,
            "retirement_reason_code": source.retirement_reason_code,
            "retirement_reason": source.retirement_reason,
            "retired_at": source.retired_at,
            "current_version_number": source.current_version_number,
            "versions": [
                {"version_number": v.version_number, "status": v.status}
                for v in self._versions_for(identifier)
            ],
            "note_counts": self._note_counts(identifier),
        }


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Validate domain invariants for Seed/Advance authoring."""
    if mode == "advance":
        return
    before_model = MainModel(**before)
    after_model = MainModel(**after)

    for key, source in after_model.sources.items():
        if key != source.source_identifier:
            raise ValueError(
                f"sources/{key}: row identifier field source_identifier must equal {key}, "
                f"got {source.source_identifier!r}."
            )
        versions = [
            v for v in after_model.versions.values() if v.source_identifier == source.source_identifier
        ]
        if not versions:
            raise ValueError(
                f"sources/{key}: source must have at least one version row in /versions with "
                f"source_identifier {source.source_identifier!r}."
            )
        numbers = sorted(v.version_number for v in versions)
        if numbers != list(range(1, len(numbers) + 1)):
            raise ValueError(
                f"sources/{key}: version numbers must run 1..n without gaps, got {numbers}."
            )
        if source.current_version_number not in numbers:
            raise ValueError(
                f"sources/{key}/current_version_number: {source.current_version_number} is not an indexed "
                f"version; accepted versions are {numbers}."
            )
        for version in versions:
            anchors = [
                a
                for a in after_model.anchors.values()
                if a.source_identifier == source.source_identifier and a.version_number == version.version_number
            ]
            if not anchors:
                raise ValueError(
                    f"sources/{key}: version {version.version_number} must carry at least one anchor row in "
                    f"/anchors with source_identifier {source.source_identifier!r} and that version_number."
                )
            orders = sorted(a.order_index for a in anchors)
            if orders != list(range(1, len(orders) + 1)):
                raise ValueError(
                    f"sources/{key}: version {version.version_number} anchor order_index values must run 1..n, "
                    f"got {orders}."
                )
        prior = before_model.sources.get(key)
        if prior is not None:
            if prior.source_identifier != source.source_identifier:
                raise ValueError(f"sources/{key}/source_identifier: identifier is immutable.")
            if prior.indexed_at != source.indexed_at and mode == "seed":
                raise ValueError(f"sources/{key}/indexed_at: registration timestamp is immutable.")

    for key, version in after_model.versions.items():
        source = after_model.sources.get(version.source_identifier)
        if source is None:
            raise ValueError(
                f"versions/{key}: source_identifier {version.source_identifier!r} does not exist in /sources."
            )
        if version.status == "current" and version.version_number != source.current_version_number:
            raise ValueError(
                f"versions/{key}/status: only version {source.current_version_number} of "
                f"{version.source_identifier} may be current; got {version.version_number}."
            )
        if version.status == "superseded" and version.superseded_by_version_number is None:
            raise ValueError(
                f"versions/{key}/superseded_by_version_number: a superseded version must name its successor."
            )
        if version.status == "superseded" and version.supersession_reason_code is None:
            raise ValueError(
                f"versions/{key}/supersession_reason_code: a superseded version must record a reason code."
            )

    for key, anchor in after_model.anchors.items():
        if _anchor_key(anchor.source_identifier, anchor.version_number, anchor.anchor_path) != key:
            raise ValueError(
                f"anchors/{key}: key must be {anchor.source_identifier}#{anchor.version_number}#"
                f"{anchor.anchor_path}."
            )
        if _version_key(anchor.source_identifier, anchor.version_number) not in after_model.versions:
            raise ValueError(
                f"anchors/{key}: version {anchor.version_number} of {anchor.source_identifier} is not indexed "
                f"in /versions."
            )

    for key, link in after_model.links.items():
        if _version_key(link.from_source_identifier, link.from_version_number) not in after_model.versions:
            raise ValueError(
                f"links/{key}/from_version_number: version {link.from_version_number} of "
                f"{link.from_source_identifier} is not indexed."
            )
        if link.to_source_identifier not in after_model.sources:
            raise ValueError(
                f"links/{key}/to_source_identifier: {link.to_source_identifier!r} is not indexed in /sources."
            )

    for key, note in after_model.notes.items():
        if key != note.note_reference:
            raise ValueError(f"notes/{key}: key must equal note_reference {note.note_reference!r}.")
        version = after_model.versions.get(_version_key(note.source_identifier, note.version_number))
        if version is None:
            raise ValueError(
                f"notes/{key}/version_number: version {note.version_number} of {note.source_identifier} is not "
                f"indexed in /versions."
            )
        anchor = after_model.anchors.get(
            _anchor_key(note.source_identifier, note.version_number, note.anchor_path)
        )
        if anchor is None:
            raise ValueError(
                f"notes/{key}/anchor_path: {note.anchor_path!r} is not an anchor of version "
                f"{note.version_number} of {note.source_identifier}."
            )
        if note.status == "superseded" and not note.superseded_by_note_reference:
            raise ValueError(
                f"notes/{key}/superseded_by_note_reference: a superseded note must name its replacement."
            )
        if note.status == "withdrawn" and not note.withdrawal_reason_code:
            raise ValueError(
                f"notes/{key}/withdrawal_reason_code: a withdrawn note must record a reason code."
            )
        prior_note = before_model.notes.get(key)
        if prior_note is not None and mode == "seed":
            for field_name in ("source_identifier", "version_number", "anchor_path", "proposition", "note_date"):
                if getattr(prior_note, field_name) != getattr(note, field_name):
                    raise ValueError(
                        f"notes/{key}/{field_name}: research fields are immutable once saved."
                    )


DATABASE_SCHEMA = [
    SourceVersion,
    SourceAnchor,
    SourceLink,
    NoteEvent,
    MatterKeyChange,
    SourceNote,
    SourceOpenEvent,
    LegalSource,
    MainModel,
]


TOOL_CLASS = StatuteShelf
