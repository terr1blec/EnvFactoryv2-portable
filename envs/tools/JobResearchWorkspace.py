"""Personal job-research workspace for Kevin.

Reproduces the Ashby Job Posting API, Greenhouse Job Board API, Notion API,
and GitHub REST API operations needed to browse creative-tech listings,
manage a company/role/outreach/resume workspace, and scaffold a GitHub Pages
portfolio. All state lives in the single Pydantic model so model_dump()
captures the full scenario deterministically.
"""

import base64
import hashlib
import re
from datetime import datetime, timedelta
from typing import Dict, List, Optional, Tuple

from pydantic import BaseModel, Field

from src.utils.decorator import tool

# =========================================================================
# Ashby Job Posting API models
# =========================================================================


class AshbyAddress(BaseModel):
    """Structured locality/region/country used by Ashby addresses."""

    addressLocality: Optional[str] = Field(default=None, description="City or locality")
    addressRegion: Optional[str] = Field(default=None, description="State or region")
    addressCountry: Optional[str] = Field(default=None, description="Country")


class AshbySecondaryLocation(BaseModel):
    """A secondary location attached to an Ashby posting."""

    location: Optional[str] = Field(default=None, description="Secondary location name")
    address: Optional[AshbyAddress] = Field(default=None, description="Structured address")


class AshbyPostalAddress(BaseModel):
    """Postal address nested under an Ashby job address."""

    addressLocality: Optional[str] = Field(default=None, description="City")
    addressRegion: Optional[str] = Field(default=None, description="Region")
    addressCountry: Optional[str] = Field(default=None, description="Country")


class AshbyAddressObject(BaseModel):
    """Primary structured address for an Ashby posting."""

    postalAddress: Optional[AshbyPostalAddress] = Field(default=None, description="Structured primary address")


class AshbyCompComponent(BaseModel):
    """A compensation component (salary, equity, bonus...)."""

    id: str = Field(default="", description="Compensation component id")
    summary: Optional[str] = Field(default=None, description="Human-readable summary")
    compensationType: Optional[str] = Field(default=None, description="Compensation type")
    interval: Optional[str] = Field(default=None, description="Pay interval")
    currencyCode: Optional[str] = Field(default=None, description="Currency code")
    minValue: Optional[int] = Field(default=None, description="Minimum value")
    maxValue: Optional[int] = Field(default=None, description="Maximum value")


class AshbyCompTier(BaseModel):
    """A compensation tier for an Ashby job board."""

    id: str = Field(default="", description="Compensation tier id")
    tierSummary: Optional[str] = Field(default=None, description="Tier summary")
    title: Optional[str] = Field(default=None, description="Tier title")
    additionalInformation: Optional[str] = Field(default=None, description="Additional tier info")
    components: List[AshbyCompComponent] = Field(default_factory=list, description="Tier components")


class AshbyCompensation(BaseModel):
    """Top-level compensation object returned by the Ashby posting API."""

    compensationTierSummary: Optional[str] = Field(default=None, description="Summary string")
    scrapeableCompensationSalarySummary: Optional[str] = Field(default=None, description="Salary summary")
    compensationTiers: List[AshbyCompTier] = Field(default_factory=list, description="Compensation tiers")
    summaryComponents: List[AshbyCompComponent] = Field(default_factory=list, description="Summary components")


class JobPosting(BaseModel):
    """One published job on an Ashby job board (read-only listing)."""

    title: str = Field(..., description="Job title")
    location: Optional[str] = Field(default=None, description="Primary location")
    secondaryLocations: List[AshbySecondaryLocation] = Field(default_factory=list, description="Secondary locations")
    department: Optional[str] = Field(default=None, description="Department")
    team: Optional[str] = Field(default=None, description="Team")
    isListed: bool = Field(default=True, description="Listed on the public board")
    isRemote: bool = Field(default=False, description="Whether the role is remote")
    workplaceType: str = Field(default="OnSite", description="OnSite, Remote, or Hybrid")
    descriptionHtml: Optional[str] = Field(default=None, description="HTML job description")
    descriptionPlain: Optional[str] = Field(default=None, description="Plain-text job description")
    publishedAt: Optional[str] = Field(default=None, description="ISO 8601 publish time")
    employmentType: str = Field(default="FullTime", description="Employment type enum")
    address: Optional[AshbyAddressObject] = Field(default=None, description="Structured primary address")
    jobUrl: str = Field(..., description="Ashby job page URL")
    applyUrl: str = Field(..., description="Ashby apply URL")


# =========================================================================
# Greenhouse Job Board API models
# =========================================================================


class GHApiLocation(BaseModel):
    """Location object in a Greenhouse job."""

    id: int = Field(default=0, description="Location id")
    name: str = Field(default="", description="Location name")


class GHDepartment(BaseModel):
    """Department object in a Greenhouse job."""

    id: int = Field(default=0, description="Department id")
    name: str = Field(default="", description="Department name")


class GHOffice(BaseModel):
    """Office object in a Greenhouse job."""

    id: int = Field(default=0, description="Office id")
    name: str = Field(default="", description="Office name")


class GHMetadata(BaseModel):
    """Custom metadata item on a Greenhouse job."""

    id: int = Field(default=0, description="Metadata id")
    name: str = Field(default="", description="Metadata name")
    value: Optional[str] = Field(default=None, description="Metadata value")


class GreenhouseJob(BaseModel):
    """One published job on a Greenhouse board (read-only listing)."""

    id: int = Field(..., description="Greenhouse job ID")
    internal_job_id: int = Field(..., description="Internal Greenhouse job ID")
    title: str = Field(..., description="Job title")
    updated_at: str = Field(..., description="Last update timestamp")
    requisition_id: Optional[str] = Field(default=None, description="Requisition number")
    location: Optional[GHApiLocation] = Field(default=None, description="Primary location")
    absolute_url: str = Field(..., description="Public job posting URL")
    metadata: Optional[List[GHMetadata]] = Field(default=None, description="Custom metadata fields")
    content: str = Field(default="", description="Full HTML job description")
    departments: List[GHDepartment] = Field(default_factory=list, description="Departments")
    offices: List[GHOffice] = Field(default_factory=list, description="Offices")
    education: Optional[str] = Field(default=None, description="Education requirement text")
    employment_type: Optional[str] = Field(default=None, description="Employment type text")


# =========================================================================
# Notion API models
# =========================================================================


class NotionText(BaseModel):
    """Text object inside a rich text item."""

    content: str = Field(default="", description="Text content")
    link: Optional[str] = Field(default=None, description="Link URL")


class NotionRichText(BaseModel):
    """A rich text item."""

    type: str = Field(default="text", description="Rich text type")
    text: Optional[NotionText] = Field(default=None, description="Text object")
    plain_text: Optional[str] = Field(default=None, description="Plain text")


class NotionSelect(BaseModel):
    """A select/status option value."""

    name: str = Field(default="", description="Option name")
    color: str = Field(default="default", description="Option color")


class NotionDate(BaseModel):
    """A date property value."""

    start: Optional[str] = Field(default=None, description="Start date")
    end: Optional[str] = Field(default=None, description="End date")


class NotionRelation(BaseModel):
    """A relation property value pointing at another page."""

    id: str = Field(default="", description="Related page id")


class NotionUser(BaseModel):
    """Minimal Notion user object used by created_by/last_edited_by."""

    id: str = Field(default="", description="User id")
    name: Optional[str] = Field(default=None, description="User name")
    type: Optional[str] = Field(default=None, description="User type")


class NotionParent(BaseModel):
    """Parent of a database or page."""

    type: str = Field(default="database_id", description="Parent type")
    database_id: Optional[str] = Field(default=None, description="Database id")
    page_id: Optional[str] = Field(default=None, description="Page id")


class NotionPropertyValue(BaseModel):
    """A page property value shaped like the Notion API."""

    id: str = Field(default="", description="Property id")
    type: str = Field(default="", description="Property type")
    title: List[NotionRichText] = Field(default_factory=list, description="Title rich text")
    rich_text: List[NotionRichText] = Field(default_factory=list, description="Rich text items")
    select: Optional[NotionSelect] = Field(default=None, description="Select value")
    multi_select: List[NotionSelect] = Field(default_factory=list, description="Multi-select values")
    number: Optional[float] = Field(default=None, description="Number value")
    date: Optional[NotionDate] = Field(default=None, description="Date value")
    url: Optional[str] = Field(default=None, description="URL value")
    checkbox: Optional[bool] = Field(default=None, description="Checkbox value")
    relation: List[NotionRelation] = Field(default_factory=list, description="Relation values")
    status: Optional[NotionSelect] = Field(default=None, description="Status value")
    created_time: Optional[str] = Field(default=None, description="Created time value")
    last_edited_time: Optional[str] = Field(default=None, description="Last edited time value")


class NotionSelectOption(BaseModel):
    """A select/status/multi-select option in a database schema."""

    name: str = Field(default="", description="Option name")
    color: str = Field(default="default", description="Option color")


class NotionDatabaseProperty(BaseModel):
    """Compact database property schema stored in state."""

    id: str = Field(default="", description="Property id")
    type: str = Field(default="", description="Property type")
    options: List[NotionSelectOption] = Field(default_factory=list, description="Select/status/multi-select options")
    relation_database_id: Optional[str] = Field(default=None, description="Related database id")


class NotionDatabase(BaseModel):
    """A Notion database object."""

    id: str = Field(default="", description="Database id")
    parent: NotionParent = Field(default_factory=NotionParent, description="Parent")
    title: List[NotionRichText] = Field(default_factory=list, description="Database title")
    properties: Dict[str, NotionDatabaseProperty] = Field(default_factory=dict, description="Property schemas")
    url: str = Field(default="", description="Database URL")
    created_time: str = Field(default="", description="Created time")


class NotionPage(BaseModel):
    """A Notion page object."""

    id: str = Field(default="", description="Page id")
    created_time: str = Field(default="", description="Created time")
    last_edited_time: str = Field(default="", description="Last edited time")
    created_by: NotionUser = Field(default_factory=NotionUser, description="Creator")
    last_edited_by: NotionUser = Field(default_factory=NotionUser, description="Last editor")
    cover: Optional[str] = Field(default=None, description="Cover URL")
    icon: Optional[str] = Field(default=None, description="Icon")
    parent: NotionParent = Field(default_factory=NotionParent, description="Parent")
    archived: bool = Field(default=False, description="Archived flag")
    properties: Dict[str, NotionPropertyValue] = Field(default_factory=dict, description="Property values")
    url: str = Field(default="", description="Page URL")


class NotionBlockContent(BaseModel):
    """Content for text-style blocks (paragraph, headings, list items)."""

    rich_text: List[NotionRichText] = Field(default_factory=list, description="Rich text items")
    color: Optional[str] = Field(default=None, description="Text color")


class NotionTodoContent(BaseModel):
    """Content for a to-do block."""

    rich_text: List[NotionRichText] = Field(default_factory=list, description="Rich text items")
    checked: bool = Field(default=False, description="Checked state")


class NotionCalloutContent(BaseModel):
    """Content for a callout block."""

    rich_text: List[NotionRichText] = Field(default_factory=list, description="Rich text items")
    icon: Optional[str] = Field(default=None, description="Emoji icon")


class NotionDivider(BaseModel):
    """Empty content for a divider block."""


class NotionImageExternal(BaseModel):
    """External image source."""

    url: str = Field(default="", description="Image URL")


class NotionImage(BaseModel):
    """Content for an image block."""

    type: str = Field(default="external", description="Image source type")
    external: Optional[NotionImageExternal] = Field(default=None, description="External image")


class NotionChildPage(BaseModel):
    """Content for a child_page block."""

    title: str = Field(default="", description="Child page title")


class NotionBlock(BaseModel):
    """A Notion block object."""

    id: str = Field(default="", description="Block id")
    type: str = Field(default="", description="Block type")
    paragraph: Optional[NotionBlockContent] = Field(default=None, description="Paragraph content")
    heading_1: Optional[NotionBlockContent] = Field(default=None, description="Heading 1 content")
    heading_2: Optional[NotionBlockContent] = Field(default=None, description="Heading 2 content")
    heading_3: Optional[NotionBlockContent] = Field(default=None, description="Heading 3 content")
    bulleted_list_item: Optional[NotionBlockContent] = Field(default=None, description="Bulleted list content")
    numbered_list_item: Optional[NotionBlockContent] = Field(default=None, description="Numbered list content")
    to_do: Optional[NotionTodoContent] = Field(default=None, description="To-do content")
    callout: Optional[NotionCalloutContent] = Field(default=None, description="Callout content")
    divider: Optional[NotionDivider] = Field(default=None, description="Divider")
    image: Optional[NotionImage] = Field(default=None, description="Image content")
    child_page: Optional[NotionChildPage] = Field(default=None, description="Child page block")
    has_children: bool = Field(default=False, description="Has children")


# =========================================================================
# GitHub REST API models
# =========================================================================


class GitHubOwner(BaseModel):
    """Owner object of a GitHub repository."""

    login: str = Field(default="", description="Owner login")


class GitHubRepository(BaseModel):
    """A GitHub repository."""

    name: str = Field(default="", description="Repository name")
    full_name: str = Field(default="", description="Full name owner/name")
    owner: GitHubOwner = Field(default_factory=GitHubOwner, description="Owner")
    private: bool = Field(default=False, description="Private flag")
    description: str = Field(default="", description="Description")
    default_branch: str = Field(default="main", description="Default branch")
    html_url: str = Field(default="", description="Repository URL")
    clone_url: str = Field(default="", description="Clone URL")


class GitHubFile(BaseModel):
    """A file in a GitHub repository returned by the contents API."""

    path: str = Field(default="", description="File path")
    sha: str = Field(default="", description="File SHA")
    size: int = Field(default=0, description="File size in bytes")
    html_url: str = Field(default="", description="File HTML URL")
    download_url: str = Field(default="", description="Raw download URL")
    content: str = Field(default="", description="Base64-encoded content")


class GitHubPagesSource(BaseModel):
    """Source configuration for GitHub Pages."""

    branch: str = Field(default="main", description="Source branch")
    path: str = Field(default="/", description="Source path")


class GitHubPagesConfig(BaseModel):
    """GitHub Pages site configuration."""

    html_url: str = Field(default="", description="Published site URL")
    status: str = Field(default="", description="Build status")
    cname: Optional[str] = Field(default=None, description="Custom domain")
    source: GitHubPagesSource = Field(default_factory=GitHubPagesSource, description="Pages source")
    custom_404: bool = Field(default=False, description="Custom 404 flag")
    build_type: str = Field(default="legacy", description="Build type")
    protected_domain_state: Optional[str] = Field(default=None, description="Domain state")
    pending_domain_unverified_at: Optional[str] = Field(default=None, description="Pending domain")
    html_url_pending: Optional[str] = Field(default=None, description="Pending URL")


# =========================================================================
# Seed constants
# =========================================================================

HOME_PAGE_ID = "home-page"
DB_COMPANIES = "db-companies"
DB_ROLES = "db-roles"
DB_OUTREACH = "db-outreach"
DB_RESUME_DRAFTS = "db-resume-drafts"
SEED_TIME = "2025-01-15T00:00:00.000Z"

COMPANIES_SCHEMA = {
    "Name": {"type": "title"},
    "Board Source": {"type": "select", "options": [
        {"name": "Ashby", "color": "blue"}, {"name": "Greenhouse", "color": "green"},
        {"name": "Workday", "color": "orange"}, {"name": "Custom", "color": "purple"},
        {"name": "Manual", "color": "gray"}]},
    "Board Identifier": {"type": "rich_text"},
    "Career Page URL": {"type": "url"},
    "Creative-Tech Angle": {"type": "rich_text"},
    "Chicago Connection": {"type": "select", "options": [
        {"name": "Chicago HQ", "color": "red"}, {"name": "Chicago Office", "color": "red"},
        {"name": "Remote-friendly", "color": "green"}, {"name": "None", "color": "gray"}]},
    "Status": {"type": "select", "options": [
        {"name": "Researching", "color": "blue"}, {"name": "Applied", "color": "green"},
        {"name": "Interviewing", "color": "orange"}, {"name": "Offer", "color": "purple"},
        {"name": "Rejected", "color": "red"}, {"name": "Closed", "color": "gray"}]},
    "Website": {"type": "url"},
    "Notes": {"type": "rich_text"},
    "Created Time": {"type": "created_time"},
}

ROLES_SCHEMA = {
    "Title": {"type": "title"},
    "Company": {"type": "relation", "database_id": DB_COMPANIES},
    "Source": {"type": "select", "options": [
        {"name": "Ashby", "color": "blue"}, {"name": "Greenhouse", "color": "green"},
        {"name": "Manual", "color": "gray"}]},
    "External URL": {"type": "url"},
    "Location": {"type": "rich_text"},
    "Workplace": {"type": "select", "options": [
        {"name": "OnSite", "color": "red"}, {"name": "Remote", "color": "green"},
        {"name": "Hybrid", "color": "orange"}]},
    "Employment Type": {"type": "select", "options": [
        {"name": "FullTime", "color": "blue"}, {"name": "PartTime", "color": "orange"},
        {"name": "Intern", "color": "purple"}, {"name": "Contract", "color": "yellow"},
        {"name": "Temporary", "color": "gray"}]},
    "Level": {"type": "select", "options": [
        {"name": "Entry", "color": "green"}, {"name": "Mid", "color": "blue"},
        {"name": "Senior", "color": "orange"}, {"name": "Intern", "color": "purple"}]},
    "Function": {"type": "select", "options": [
        {"name": "Data", "color": "blue"}, {"name": "Product", "color": "purple"},
        {"name": "Engineering", "color": "orange"}, {"name": "Design", "color": "pink"},
        {"name": "Research", "color": "yellow"}, {"name": "Marketing", "color": "green"},
        {"name": "Other", "color": "gray"}]},
    "Flags": {"type": "multi_select", "options": [
        {"name": "Chicago-friendly", "color": "red"}, {"name": "Remote", "color": "green"},
        {"name": "Entry-level", "color": "blue"}, {"name": "Priority", "color": "orange"}]},
    "Posted Date": {"type": "date"},
    "Compensation": {"type": "rich_text"},
    "Status": {"type": "select", "options": [
        {"name": "Saved", "color": "blue"}, {"name": "Applied", "color": "green"},
        {"name": "Interviewing", "color": "orange"}, {"name": "Offer", "color": "purple"},
        {"name": "Rejected", "color": "red"}]},
}

OUTREACH_SCHEMA = {
    "Subject": {"type": "title"},
    "Company": {"type": "relation", "database_id": DB_COMPANIES},
    "Contact Name": {"type": "rich_text"},
    "Contact Channel": {"type": "select", "options": [
        {"name": "Email", "color": "blue"}, {"name": "LinkedIn", "color": "blue"}]},
    "Status": {"type": "select", "options": [
        {"name": "Draft", "color": "gray"}, {"name": "Ready to Send", "color": "yellow"},
        {"name": "Sent", "color": "blue"}, {"name": "Awaiting Reply", "color": "orange"},
        {"name": "Replied", "color": "green"}, {"name": "Meeting Booked", "color": "purple"},
        {"name": "Closed", "color": "gray"}]},
    "Sent Date": {"type": "date"},
    "Notes": {"type": "rich_text"},
}

RESUME_DRAFTS_SCHEMA = {
    "Name": {"type": "title"},
    "Target Company": {"type": "relation", "database_id": DB_COMPANIES},
    "Template": {"type": "select", "options": [
        {"name": "Data Analyst", "color": "blue"}, {"name": "Product", "color": "purple"},
        {"name": "Creative Technologist", "color": "green"}]},
    "Version": {"type": "number"},
    "Tailoring Notes": {"type": "rich_text"},
    "Status": {"type": "select", "options": [
        {"name": "Draft", "color": "gray"}, {"name": "In Review", "color": "yellow"},
        {"name": "Final", "color": "green"}]},
    "Created Time": {"type": "created_time"},
    "Last Edited Time": {"type": "last_edited_time"},
}

DATABASE_DEFS = [
    (DB_COMPANIES, "Companies", COMPANIES_SCHEMA),
    (DB_ROLES, "Roles", ROLES_SCHEMA),
    (DB_OUTREACH, "Outreach", OUTREACH_SCHEMA),
    (DB_RESUME_DRAFTS, "Resume Drafts", RESUME_DRAFTS_SCHEMA),
]

ASHBY_BOARD_NAMES = [
    "runway-ml", "openai", "anthropic", "elevenlabs", "linear", "notion",
    "descript", "luma-ai", "synthesia", "scale-ai",
]

COMPANY_ROWS = [
    {"name": "Adobe (Firefly)", "board_source": "Workday", "board_identifier": "", "career_page_url": "https://adobe.wd5.myworkdayjobs.com/external_experienced", "creative_tech_angle": "Generative AI image/video (Firefly) inside Creative Cloud", "chicago_connection": "Remote-friendly", "website": "https://www.adobe.com", "notes": ""},
    {"name": "Figma", "board_source": "Greenhouse", "board_identifier": "figma", "career_page_url": "https://job-boards.greenhouse.io/figma", "creative_tech_angle": "Collaborative design + AI design tooling", "chicago_connection": "Remote-friendly", "website": "https://www.figma.com", "notes": ""},
    {"name": "Canva", "board_source": "Custom", "board_identifier": "", "career_page_url": "https://www.lifeatcanva.com/en/jobs/", "creative_tech_angle": "Accessible design platform, AI-powered Magic Studio", "chicago_connection": "Remote-friendly", "website": "https://www.canva.com", "notes": ""},
    {"name": "Runway", "board_source": "Ashby", "board_identifier": "runway-ml", "career_page_url": "https://runwayml.com/careers", "creative_tech_angle": "Generative video models (Gen-3/Gen-4) + creative tools", "chicago_connection": "Remote-friendly", "website": "https://runwayml.com", "notes": ""},
    {"name": "Notion", "board_source": "Ashby", "board_identifier": "notion", "career_page_url": "https://www.notion.so/careers", "creative_tech_angle": "AI workspace + docs as creative canvas", "chicago_connection": "Remote-friendly", "website": "https://www.notion.so", "notes": ""},
    {"name": "Linear", "board_source": "Ashby", "board_identifier": "linear", "career_page_url": "https://linear.app/careers", "creative_tech_angle": "Product/dev tooling with AI triage", "chicago_connection": "Remote-friendly", "website": "https://linear.app", "notes": ""},
    {"name": "OpenAI", "board_source": "Ashby", "board_identifier": "openai", "career_page_url": "https://openai.com/careers", "creative_tech_angle": "Foundation models + creative applications (Sora, DALL·E)", "chicago_connection": "Remote-friendly", "website": "https://openai.com", "notes": ""},
    {"name": "Anthropic", "board_source": "Ashby", "board_identifier": "anthropic", "career_page_url": "https://www.anthropic.com/careers", "creative_tech_angle": "AI safety + Claude for creative workflows", "chicago_connection": "Remote-friendly", "website": "https://www.anthropic.com", "notes": ""},
    {"name": "ElevenLabs", "board_source": "Ashby", "board_identifier": "elevenlabs", "career_page_url": "https://elevenlabs.io/careers", "creative_tech_angle": "Voice/sound AI for media", "chicago_connection": "Remote-friendly", "website": "https://elevenlabs.io", "notes": ""},
    {"name": "Descript", "board_source": "Ashby", "board_identifier": "descript", "career_page_url": "https://www.descript.com/careers", "creative_tech_angle": "AI video/podcast editing", "chicago_connection": "Remote-friendly", "website": "https://www.descript.com", "notes": ""},
    {"name": "Luma AI", "board_source": "Ashby", "board_identifier": "luma-ai", "career_page_url": "https://lumalabs.ai/careers", "creative_tech_angle": "3D capture + Dream Machine video", "chicago_connection": "Remote-friendly", "website": "https://lumalabs.ai", "notes": ""},
    {"name": "Synthesia", "board_source": "Ashby", "board_identifier": "synthesia", "career_page_url": "https://www.synthesia.io/careers", "creative_tech_angle": "AI video avatars for enterprise", "chicago_connection": "Remote-friendly", "website": "https://www.synthesia.io", "notes": ""},
    {"name": "Art Institute of Chicago", "board_source": "Manual", "board_identifier": "", "career_page_url": "https://www.artic.edu/employment", "creative_tech_angle": "Digital collections, museum tech, creative education", "chicago_connection": "Chicago HQ", "website": "https://www.artic.edu", "notes": ""},
    {"name": "The Field Museum", "board_source": "Manual", "board_identifier": "", "career_page_url": "https://www.fieldmuseum.org/about/careers", "creative_tech_angle": "Museum informatics, exhibitions technology", "chicago_connection": "Chicago HQ", "website": "https://www.fieldmuseum.org", "notes": ""},
    {"name": "Museum of Science and Industry", "board_source": "Manual", "board_identifier": "", "career_page_url": "https://www.msichicago.org/explore/careers", "creative_tech_angle": "Interactive exhibits, ed-tech, visitor data", "chicago_connection": "Chicago HQ", "website": "https://www.msichicago.org", "notes": ""},
    {"name": "Duolingo", "board_source": "Greenhouse", "board_identifier": "duolingo", "career_page_url": "https://job-boards.greenhouse.io/duolingo", "creative_tech_angle": "Language learning + AI", "chicago_connection": "Remote-friendly", "website": "https://www.duolingo.com", "notes": ""},
]

ROLE_ROWS = [
    {"title": "Data Analyst", "company": ["company-002"], "source": "Greenhouse", "external_url": "https://job-boards.greenhouse.io/figma/jobs/5790585004", "location": "Remote", "workplace": "Remote", "employment_type": "FullTime", "level": "Entry", "function": "Data", "flags": ["Chicago-friendly", "Remote", "Entry-level"], "posted_date": "2024-12-01", "compensation": "", "status": "Saved"},
    {"title": "Product Analyst", "company": ["company-004"], "source": "Ashby", "external_url": "https://jobs.ashbyhq.com/runway-ml/product-analyst", "location": "Remote", "workplace": "Remote", "employment_type": "FullTime", "level": "Entry", "function": "Product", "flags": ["Chicago-friendly", "Remote", "Entry-level"], "posted_date": "2024-12-02", "compensation": "", "status": "Saved"},
    {"title": "Associate Product Manager", "company": ["company-003"], "source": "Manual", "external_url": "https://www.lifeatcanva.com/en/jobs/", "location": "Remote", "workplace": "Remote", "employment_type": "FullTime", "level": "Entry", "function": "Product", "flags": ["Chicago-friendly", "Remote", "Entry-level"], "posted_date": "2024-12-03", "compensation": "", "status": "Saved"},
    {"title": "Data Analyst, Digital Experience", "company": ["company-013"], "source": "Manual", "external_url": "https://www.artic.edu/employment", "location": "Chicago, IL", "workplace": "OnSite", "employment_type": "FullTime", "level": "Entry", "function": "Data", "flags": ["Chicago-friendly", "Entry-level"], "posted_date": "2024-12-04", "compensation": "", "status": "Saved"},
    {"title": "Museum Data Analyst", "company": ["company-014"], "source": "Manual", "external_url": "https://www.fieldmuseum.org/about/careers", "location": "Chicago, IL", "workplace": "OnSite", "employment_type": "FullTime", "level": "Entry", "function": "Data", "flags": ["Chicago-friendly", "Entry-level"], "posted_date": "2024-12-05", "compensation": "", "status": "Saved"},
    {"title": "Junior Data Analyst", "company": ["company-015"], "source": "Manual", "external_url": "https://www.msichicago.org/explore/careers", "location": "Chicago, IL", "workplace": "OnSite", "employment_type": "FullTime", "level": "Entry", "function": "Data", "flags": ["Chicago-friendly", "Entry-level"], "posted_date": "2024-12-06", "compensation": "", "status": "Saved"},
    {"title": "Business Intelligence Analyst", "company": ["company-016"], "source": "Greenhouse", "external_url": "https://job-boards.greenhouse.io/duolingo/jobs/6170328001", "location": "Remote", "workplace": "Remote", "employment_type": "FullTime", "level": "Entry", "function": "Data", "flags": ["Chicago-friendly", "Remote", "Entry-level"], "posted_date": "2024-12-07", "compensation": "", "status": "Saved"},
    {"title": "Data Analyst, Growth", "company": ["company-007"], "source": "Ashby", "external_url": "https://jobs.ashbyhq.com/openai/data-analyst-growth", "location": "Remote", "workplace": "Remote", "employment_type": "FullTime", "level": "Entry", "function": "Data", "flags": ["Chicago-friendly", "Remote", "Entry-level"], "posted_date": "2024-12-08", "compensation": "", "status": "Saved"},
    {"title": "Product Operations Analyst", "company": ["company-004"], "source": "Ashby", "external_url": "https://jobs.ashbyhq.com/runway-ml/product-operations-analyst", "location": "Remote", "workplace": "Remote", "employment_type": "FullTime", "level": "Entry", "function": "Product", "flags": ["Chicago-friendly", "Remote", "Entry-level"], "posted_date": "2024-12-09", "compensation": "", "status": "Saved"},
    {"title": "Junior Product Analyst", "company": ["company-005"], "source": "Ashby", "external_url": "https://jobs.ashbyhq.com/notion/junior-product-analyst", "location": "Remote", "workplace": "Remote", "employment_type": "FullTime", "level": "Entry", "function": "Product", "flags": ["Chicago-friendly", "Remote", "Entry-level"], "posted_date": "2024-12-10", "compensation": "", "status": "Saved"},
]

TEMPLATE_CONTENTS = {
    "page-tpl-data-analyst": [
        ("heading_2", "Summary"),
        ("paragraph", "Data analyst with 3+ years turning messy data into clear decisions for creative-tech teams. Comfortable in SQL, Python, and Tableau, and excited to apply analytics to products where art meets technology."),
        ("heading_2", "Skills"),
        ("bullet", "SQL, Python (pandas), Tableau, dbt"),
        ("bullet", "A/B testing, funnel analysis, cohort analysis"),
        ("bullet", "Dashboarding and executive storytelling"),
        ("heading_2", "Data Projects"),
        ("bullet", "Built a revenue dashboard tracking signups, activation, and churn for a creative SaaS product."),
        ("bullet", "Analyzed user engagement across a mobile app and presented weekly insights to product leadership."),
        ("heading_2", "Experience"),
        ("bullet", "Data Analyst, Creative Startup (2022-2024)"),
        ("heading_2", "Education"),
        ("bullet", "B.A. Data Science, University of Chicago"),
    ],
    "page-tpl-product": [
        ("heading_2", "Summary"),
        ("paragraph", "Product-minded analyst who loves defining problems, measuring impact, and shipping improvements to creative tools."),
        ("heading_2", "Product Experience"),
        ("bullet", "Shipped analytics features with product and engineering teams."),
        ("bullet", "Ran discovery and usability sessions with creative professionals."),
        ("heading_2", "Metrics & Impact"),
        ("bullet", "Improved activation by 12% through onboarding experiments."),
        ("heading_2", "Tools"),
        ("bullet", "SQL, Amplitude, Figma, Linear, Notion"),
        ("heading_2", "Education"),
        ("bullet", "B.A. Data Science, University of Chicago"),
    ],
    "page-tpl-product-data-analyst": [
        ("heading_2", "Summary"),
        ("paragraph", "Hybrid product/data analyst skilled in connecting user research, product metrics, and hands-on analysis for creative-tech companies."),
        ("heading_2", "Analysis & Product Projects"),
        ("bullet", "Modeled feature adoption to guide a product roadmap."),
        ("bullet", "Designed dashboards used by PMs and designers to make decisions."),
        ("heading_2", "Tech Stack"),
        ("bullet", "SQL, Python, Tableau, dbt, Amplitude"),
        ("heading_2", "Experience"),
        ("bullet", "Product Data Analyst, Design Platform (2023-2024)"),
        ("heading_2", "Education"),
        ("bullet", "B.A. Data Science, University of Chicago"),
    ],
    "page-tpl-creative-technologist": [
        ("heading_2", "Summary"),
        ("paragraph", "Creative technologist at the intersection of art, data, and product. Builds interactive experiences, prototypes with generative AI, and communicates technical ideas to non-technical collaborators."),
        ("heading_2", "Creative-Tech Projects"),
        ("bullet", "Prototyped a generative video tool using diffusion models."),
        ("bullet", "Built an interactive museum exhibit with touch and projection mapping."),
        ("heading_2", "Art/Tech Collaborations"),
        ("bullet", "Partnered with artists to turn datasets into generative visuals."),
        ("heading_2", "Skills"),
        ("bullet", "Python, p5.js, Three.js, Figma, Prompt Engineering"),
        ("heading_2", "Education"),
        ("bullet", "B.A. Data Science / Visual Arts, University of Chicago"),
    ],
}


# =========================================================================
# Seed builders (module-level so default_factory stays deterministic)
# =========================================================================


def _rt(content: str) -> NotionRichText:
    return NotionRichText(type="text", text=NotionText(content=content), plain_text=content)


def _rich_texts(*contents: str) -> List[NotionRichText]:
    return [_rt(c) for c in contents]


def _title_value(text: str) -> NotionPropertyValue:
    return NotionPropertyValue(id="title", type="title", title=_rich_texts(text))


def _number_value(value, pid: str) -> NotionPropertyValue:
    return NotionPropertyValue(id=pid, type="number", number=float(value))


def _date_value(start: str, pid: str, end: Optional[str] = None) -> NotionPropertyValue:
    return NotionPropertyValue(id=pid, type="date", date=NotionDate(start=start, end=end))


def _option_color(schema_prop: NotionDatabaseProperty, name: str) -> str:
    for opt in schema_prop.options:
        if opt.name == name:
            return opt.color
    return "default"


def _seed_select_value(ptype: str, pid: str, value, schema_prop: NotionDatabaseProperty) -> NotionPropertyValue:
    if value is None:
        return NotionPropertyValue(id=pid, type=ptype)
    return NotionPropertyValue(id=pid, type=ptype, **{ptype: NotionSelect(name=value, color=_option_color(schema_prop, value))})


def _seed_multi_value(pid: str, value, schema_prop: NotionDatabaseProperty) -> NotionPropertyValue:
    items = []
    for name in (value or []):
        items.append(NotionSelect(name=name, color=_option_color(schema_prop, name)))
    return NotionPropertyValue(id=pid, type="multi_select", multi_select=items)


def _seed_property_value(ptype: str, pid: str, value) -> NotionPropertyValue:
    if ptype == "title":
        return NotionPropertyValue(id=pid, type="title", title=_rich_texts(str(value or "")))
    if ptype == "rich_text":
        return NotionPropertyValue(id=pid, type="rich_text", rich_text=_rich_texts(str(value)) if value else [])
    if ptype == "number":
        return NotionPropertyValue(id=pid, type="number", number=float(value) if value is not None else None)
    if ptype == "date":
        if value is None:
            return NotionPropertyValue(id=pid, type="date", date=None)
        if isinstance(value, dict):
            return NotionPropertyValue(id=pid, type="date", date=NotionDate(start=value.get("start"), end=value.get("end")))
        return NotionPropertyValue(id=pid, type="date", date=NotionDate(start=value))
    if ptype == "url":
        return NotionPropertyValue(id=pid, type="url", url=value or None)
    if ptype == "checkbox":
        return NotionPropertyValue(id=pid, type="checkbox", checkbox=bool(value))
    if ptype == "relation":
        return NotionPropertyValue(id=pid, type="relation", relation=[NotionRelation(id=i) for i in (value or [])])
    if ptype == "created_time":
        return NotionPropertyValue(id=pid, type="created_time", created_time=value or None)
    if ptype == "last_edited_time":
        return NotionPropertyValue(id=pid, type="last_edited_time", last_edited_time=value or None)
    raise ValueError("unknown property type %s" % ptype)


def _page_properties(db: NotionDatabase, values: Dict[str, object]) -> Dict[str, NotionPropertyValue]:
    props = {}
    for name, schema_prop in db.properties.items():
        ptype = schema_prop.type
        pid = schema_prop.id
        value = values.get(name)
        if ptype in ("select", "status"):
            props[name] = _seed_select_value(ptype, pid, value, schema_prop)
        elif ptype == "multi_select":
            props[name] = _seed_multi_value(pid, value, schema_prop)
        else:
            props[name] = _seed_property_value(ptype, pid, value)
    return props


def _make_page(page_id: str, parent: NotionParent, properties: Dict[str, NotionPropertyValue],
               created_time: str, url_title: str) -> NotionPage:
    return NotionPage(
        id=page_id,
        created_time=created_time,
        last_edited_time=created_time,
        created_by=NotionUser(id="user-kevin", name="Kevin L"),
        last_edited_by=NotionUser(id="user-kevin", name="Kevin L"),
        cover=None,
        icon=None,
        parent=parent,
        archived=False,
        properties=properties,
        url="https://www.notion.so/%s-%s" % (url_title, page_id),
    )


def _child_page_block(bid: str, title: str) -> NotionBlock:
    return NotionBlock(id=bid, type="child_page", child_page=NotionChildPage(title=title), has_children=False)


def _template_block(bid: str, btype: str, text: str) -> NotionBlock:
    if btype == "heading_2":
        return NotionBlock(id=bid, type="heading_2", heading_2=NotionBlockContent(rich_text=_rich_texts(text)))
    if btype == "paragraph":
        return NotionBlock(id=bid, type="paragraph", paragraph=NotionBlockContent(rich_text=_rich_texts(text)))
    return NotionBlock(id=bid, type="bulleted_list_item", bulleted_list_item=NotionBlockContent(rich_text=_rich_texts(text)))


def _build_db_properties(schema: Dict[str, dict]) -> Dict[str, NotionDatabaseProperty]:
    props = {}
    for idx, (name, cfg) in enumerate(schema.items(), start=1):
        ptype = cfg["type"]
        pid = "title" if ptype == "title" else "p%d" % idx
        prop = NotionDatabaseProperty(id=pid, type=ptype)
        if ptype in ("select", "status", "multi_select"):
            for opt in cfg.get("options", []):
                prop.options.append(NotionSelectOption(name=opt["name"], color=opt.get("color", "default")))
        if ptype == "relation":
            prop.relation_database_id = cfg.get("database_id")
        props[name] = prop
    return props


def seed_notion_databases() -> Dict[str, NotionDatabase]:
    dbs = {}
    for db_id, title, schema in DATABASE_DEFS:
        dbs[db_id] = NotionDatabase(
            id=db_id,
            parent=NotionParent(type="page_id", page_id=HOME_PAGE_ID),
            title=_rich_texts(title),
            properties=_build_db_properties(schema),
            url="https://www.notion.so/%s" % db_id,
            created_time=SEED_TIME,
        )
    return dbs


def seed_notion_pages() -> Dict[str, NotionPage]:
    dbs = seed_notion_databases()
    db_companies = dbs[DB_COMPANIES]
    db_roles = dbs[DB_ROLES]
    pages = {}
    pages[HOME_PAGE_ID] = _make_page(
        HOME_PAGE_ID,
        NotionParent(type="workspace"),
        {"title": _title_value("Kevin's Job Research Workspace")},
        SEED_TIME,
        "Kevins-Job-Research-Workspace",
    )
    pages["page-resume-templates"] = _make_page(
        "page-resume-templates",
        NotionParent(type="page_id", page_id=HOME_PAGE_ID),
        {"title": _title_value("Resume Templates")},
        SEED_TIME,
        "Resume-Templates",
    )
    pages["page-portfolio-projects"] = _make_page(
        "page-portfolio-projects",
        NotionParent(type="page_id", page_id=HOME_PAGE_ID),
        {"title": _title_value("Portfolio Projects")},
        SEED_TIME,
        "Portfolio-Projects",
    )
    for tpl_id, title in [
        ("page-tpl-data-analyst", "Data Analyst"),
        ("page-tpl-product", "Product"),
        ("page-tpl-product-data-analyst", "Product Data Analyst"),
        ("page-tpl-creative-technologist", "Creative Technologist"),
    ]:
        pages[tpl_id] = _make_page(
            tpl_id,
            NotionParent(type="page_id", page_id="page-resume-templates"),
            {"title": _title_value(title)},
            SEED_TIME,
            title,
        )
    for idx, row in enumerate(COMPANY_ROWS, start=1):
        cid = "company-%03d" % idx
        values = {
            "Name": row["name"],
            "Board Source": row["board_source"],
            "Board Identifier": row["board_identifier"],
            "Career Page URL": row["career_page_url"],
            "Creative-Tech Angle": row["creative_tech_angle"],
            "Chicago Connection": row["chicago_connection"],
            "Status": "Researching",
            "Website": row["website"],
            "Notes": row["notes"],
            "Created Time": SEED_TIME,
        }
        pages[cid] = _make_page(
            cid,
            NotionParent(type="database_id", database_id=DB_COMPANIES),
            _page_properties(db_companies, values),
            SEED_TIME,
            row["name"],
        )
    for idx, row in enumerate(ROLE_ROWS, start=1):
        rid = "role-%03d" % idx
        values = {
            "Title": row["title"],
            "Company": row["company"],
            "Source": row["source"],
            "External URL": row["external_url"],
            "Location": row["location"],
            "Workplace": row["workplace"],
            "Employment Type": row["employment_type"],
            "Level": row["level"],
            "Function": row["function"],
            "Flags": row["flags"],
            "Posted Date": row["posted_date"],
            "Compensation": row["compensation"],
            "Status": "Saved",
        }
        pages[rid] = _make_page(
            rid,
            NotionParent(type="database_id", database_id=DB_ROLES),
            _page_properties(db_roles, values),
            SEED_TIME,
            row["title"],
        )
    return pages


def seed_notion_blocks() -> Dict[str, List[NotionBlock]]:
    blocks = {}
    blocks[HOME_PAGE_ID] = [
        _child_page_block("block-home-child-1", "Resume Templates"),
        _child_page_block("block-home-child-2", "Portfolio Projects"),
    ]
    blocks["page-resume-templates"] = [
        _child_page_block("block-tpl-child-1", "Data Analyst"),
        _child_page_block("block-tpl-child-2", "Product"),
        _child_page_block("block-tpl-child-3", "Product Data Analyst"),
        _child_page_block("block-tpl-child-4", "Creative Technologist"),
    ]
    for tpl_id, items in TEMPLATE_CONTENTS.items():
        lst = []
        for i, (btype, text) in enumerate(items, start=1):
            lst.append(_template_block("%s-block-%d" % (tpl_id, i), btype, text))
        blocks[tpl_id] = lst
    return blocks


def _ashby_job(board: str, title: str, location: str, department: str, team: str,
               is_remote: bool, workplace_type: str, employment_type: str,
               published_at: str, slug: str, description_plain: str, is_listed: bool = True) -> JobPosting:
    return JobPosting(
        title=title,
        location=location,
        department=department,
        team=team,
        isListed=is_listed,
        isRemote=is_remote,
        workplaceType=workplace_type,
        descriptionHtml="<p>%s</p>" % description_plain,
        descriptionPlain=description_plain,
        publishedAt=published_at,
        employmentType=employment_type,
        jobUrl="https://jobs.ashbyhq.com/%s/%s" % (board, slug),
        applyUrl="https://jobs.ashbyhq.com/%s/%s/apply" % (board, slug),
    )


def seed_ashby_boards() -> Dict[str, List[JobPosting]]:
    boards = {
        "runway-ml": [
            _ashby_job("runway-ml", "Product Analyst", "Remote", "Product", "Growth", True, "Remote", "FullTime", "2024-12-02T16:21:55.393+00:00", "product-analyst", "Own analytics across the product lifecycle and surface insights that shape creative tools."),
            _ashby_job("runway-ml", "Product Operations Analyst", "Remote", "Product", "Operations", True, "Remote", "FullTime", "2024-12-05T16:21:55.393+00:00", "product-operations-analyst", "Connect product, data, and operations to improve how the team ships generative video features."),
            _ashby_job("runway-ml", "Machine Learning Engineer", "Remote", "Engineering", "Research", True, "Remote", "FullTime", "2024-12-10T16:21:55.393+00:00", "ml-engineer", "Build and optimize generative video models and the infrastructure around them."),
            _ashby_job("runway-ml", "Creative Technologist", "Remote", "Design", "Creative Tools", True, "Remote", "FullTime", "2024-12-12T16:21:55.393+00:00", "creative-technologist", "Prototype expressive interfaces for generative media and bridge art and engineering."),
            _ashby_job("runway-ml", "Research Engineer (Direct Link)", "San Francisco", "Engineering", "Research", False, "OnSite", "FullTime", "2024-12-14T16:21:55.393+00:00", "research-engineer-internal", "Internal research engineering role not listed on the public board.", is_listed=False),
        ],
        "openai": [
            _ashby_job("openai", "Data Analyst, Growth", "Remote", "Data", "Growth", True, "Remote", "FullTime", "2024-12-01T16:21:55.393+00:00", "data-analyst-growth", "Turn growth metrics into experiments and insights for the applied AI roadmap."),
            _ashby_job("openai", "Sora Research Engineer", "Remote", "Engineering", "Sora", True, "Remote", "FullTime", "2024-12-08T16:21:55.393+00:00", "sora-research-engineer", "Work on video generation research and its creative applications."),
            _ashby_job("openai", "Design Engineer", "Remote", "Design", "Creative", True, "Remote", "FullTime", "2024-12-11T16:21:55.393+00:00", "design-engineer", "Design and build delightful creative interfaces on foundation models."),
        ],
        "anthropic": [
            _ashby_job("anthropic", "Applied AI Engineer", "Remote", "Engineering", "Applied AI", True, "Remote", "FullTime", "2024-12-03T16:21:55.393+00:00", "applied-ai-engineer", "Build reliable AI features for creative and knowledge workflows."),
            _ashby_job("anthropic", "Developer Relations", "Remote", "Marketing", "DevRel", True, "Remote", "FullTime", "2024-12-06T16:21:55.393+00:00", "developer-relations", "Help creators and developers build with Claude."),
            _ashby_job("anthropic", "Prompt Engineer", "Remote", "Research", "Research", True, "Remote", "FullTime", "2024-12-09T16:21:55.393+00:00", "prompt-engineer", "Design prompts and evals that make Claude useful for creative teams."),
        ],
        "elevenlabs": [
            _ashby_job("elevenlabs", "Machine Learning Engineer", "Remote", "Engineering", "Research", True, "Remote", "FullTime", "2024-12-04T16:21:55.393+00:00", "ml-engineer", "Improve speech synthesis models for media production."),
            _ashby_job("elevenlabs", "Product Designer", "Remote", "Design", "Product", True, "Remote", "FullTime", "2024-12-07T16:21:55.393+00:00", "product-designer", "Design voice AI experiences for storytellers and creators."),
        ],
        "linear": [
            _ashby_job("linear", "Software Engineer", "Remote", "Engineering", "Product", True, "Remote", "FullTime", "2024-12-02T16:21:55.393+00:00", "software-engineer", "Build fast, opinionated product tooling with AI triage."),
            _ashby_job("linear", "Product Designer", "Remote", "Design", "Product", True, "Remote", "FullTime", "2024-12-05T16:21:55.393+00:00", "product-designer", "Craft precise interfaces for software teams."),
        ],
        "notion": [
            _ashby_job("notion", "Junior Product Analyst", "Remote", "Product", "Analytics", True, "Remote", "FullTime", "2024-12-01T16:21:55.393+00:00", "junior-product-analyst", "Support product decisions with clear analyses and dashboards."),
            _ashby_job("notion", "Data Analyst", "Remote", "Data", "Analytics", True, "Remote", "FullTime", "2024-12-06T16:21:55.393+00:00", "data-analyst", "Own metrics for the workspace and AI features."),
            _ashby_job("notion", "Software Engineer", "Remote", "Engineering", "Product", True, "Remote", "FullTime", "2024-12-10T16:21:55.393+00:00", "software-engineer", "Build the next generation of the creative canvas."),
        ],
        "descript": [
            _ashby_job("descript", "AI Research Engineer", "Remote", "Engineering", "Research", True, "Remote", "FullTime", "2024-12-03T16:21:55.393+00:00", "ai-research-engineer", "Advance AI editing for video and podcast workflows."),
            _ashby_job("descript", "Creative Producer", "Remote", "Marketing", "Content", True, "Remote", "FullTime", "2024-12-08T16:21:55.393+00:00", "creative-producer", "Produce tutorials and stories that make editing feel magical."),
        ],
        "luma-ai": [
            _ashby_job("luma-ai", "Research Scientist", "Remote", "Research", "Research", True, "Remote", "FullTime", "2024-12-02T16:21:55.393+00:00", "research-scientist", "Push the frontier of 3D and video generation."),
            _ashby_job("luma-ai", "3D Artist", "Remote", "Design", "Creative", True, "Remote", "FullTime", "2024-12-09T16:21:55.393+00:00", "3d-artist", "Create reference assets and evaluate generative 3D outputs."),
        ],
        "synthesia": [
            _ashby_job("synthesia", "AI Researcher", "Remote", "Research", "Research", True, "Remote", "FullTime", "2024-12-04T16:21:55.393+00:00", "ai-researcher", "Improve avatar and video synthesis for enterprise communication."),
            _ashby_job("synthesia", "Solutions Engineer", "Remote", "Engineering", "Solutions", True, "Remote", "FullTime", "2024-12-10T16:21:55.393+00:00", "solutions-engineer", "Help teams ship AI video experiences."),
        ],
        "scale-ai": [
            _ashby_job("scale-ai", "Data Analyst", "Remote", "Data", "Analytics", True, "Remote", "FullTime", "2024-12-05T16:21:55.393+00:00", "data-analyst", "Analyze data quality pipelines for frontier model training."),
            _ashby_job("scale-ai", "Machine Learning Engineer", "Remote", "Engineering", "ML", True, "Remote", "FullTime", "2024-12-11T16:21:55.393+00:00", "ml-engineer", "Build evaluation and data tooling for generative AI."),
        ],
    }
    return boards


def seed_ashby_compensation() -> Dict[str, AshbyCompensation]:
    comp = AshbyCompensation(
        compensationTierSummary="$110K – $180K • 0.1% – 0.5% equity",
        scrapeableCompensationSalarySummary="$110K - $180K",
        compensationTiers=[
            AshbyCompTier(
                id="comp-tier-zone-a",
                tierSummary="Estimated based on experience $110K – $180K • 0.1% – 0.5% equity",
                title="Zone A",
                additionalInformation=None,
                components=[
                    AshbyCompComponent(
                        id="comp-component-salary",
                        summary="Estimated based on experience $110K – $180K",
                        compensationType="Salary",
                        interval="1 YEAR",
                        currencyCode="USD",
                        minValue=110000,
                        maxValue=180000,
                    )
                ],
            )
        ],
        summaryComponents=[
            AshbyCompComponent(
                compensationType="Salary",
                interval="1 YEAR",
                currencyCode="USD",
                minValue=110000,
                maxValue=180000,
            )
        ],
    )
    return {board: comp for board in ASHBY_BOARD_NAMES}


def _gh_job(board: str, job_id: int, title: str, location_name: str, dept: str, office: str,
            employment_type: str = "Full Time", updated_at: str = "2024-12-01T00:00:00Z",
            content: Optional[str] = None, education: Optional[str] = None,
            requisition_id: Optional[str] = None) -> GreenhouseJob:
    if content is None:
        content = "<h2>About the role</h2><p>%s at %s. We are looking for someone who cares deeply about craft, collaboration, and creative technology.</p><h3>What you will do</h3><p>Work with cross-functional teams to ship high-impact work.</p>" % (title, board)
    return GreenhouseJob(
        id=job_id,
        internal_job_id=job_id,
        title=title,
        updated_at=updated_at,
        requisition_id=requisition_id,
        location=GHApiLocation(id=job_id + 1000, name=location_name),
        absolute_url="https://job-boards.greenhouse.io/%s/jobs/%d" % (board, job_id),
        metadata=None,
        content=content,
        departments=[GHDepartment(id=job_id + 2000, name=dept)],
        offices=[GHOffice(id=job_id + 3000, name=office)],
        education=education,
        employment_type=employment_type,
    )


def seed_greenhouse_boards() -> Dict[str, List[GreenhouseJob]]:
    boards = {
        "figma": [
            _gh_job("figma", 5790585004, "Data Analyst", "Remote", "Data", "Remote", content="<h2>About the role</h2><p>Data Analyst at Figma. Help teams understand product usage, run experiments, and shape creative tooling with evidence.</p>"),
            _gh_job("figma", 5790585005, "Manager, Product Design", "San Francisco", "Design", "San Francisco", employment_type="Full Time"),
            _gh_job("figma", 5790585006, "Product Designer", "New York", "Design", "New York"),
            _gh_job("figma", 5790585007, "Software Engineer, Design Systems", "San Francisco", "Engineering", "San Francisco"),
        ],
        "stripe": [
            _gh_job("stripe", 5000000001, "Software Engineer", "Remote", "Engineering", "Remote"),
            _gh_job("stripe", 5000000002, "Product Designer", "Remote", "Design", "Remote"),
        ],
        "duolingo": [
            _gh_job("duolingo", 6170328001, "Business Intelligence Analyst", "Remote", "Data", "Pittsburgh", content="<h2>About the role</h2><p>Business Intelligence Analyst at Duolingo. Turn learner data into actionable insights for product and growth teams.</p>"),
            _gh_job("duolingo", 6170328002, "Data Scientist", "Pittsburgh", "Data", "Pittsburgh"),
        ],
        "mozilla": [
            _gh_job("mozilla", 4800000001, "Data Analyst", "Remote", "Data", "Remote"),
            _gh_job("mozilla", 4800000002, "Firefox UX Researcher", "Remote", "Design", "Remote"),
        ],
        "reddit": [
            _gh_job("reddit", 5200000001, "Data Scientist", "Remote", "Data", "Remote"),
        ],
        "pinterest": [
            _gh_job("pinterest", 5400000001, "Product Designer", "Remote", "Design", "Remote"),
        ],
        "airbnb": [
            _gh_job("airbnb", 5600000001, "Data Analyst", "Remote", "Data", "Remote"),
        ],
        "gitlab": [
            _gh_job("gitlab", 5800000001, "Product Manager", "Remote", "Product", "Remote"),
        ],
        "datadog": [
            _gh_job("datadog", 6000000001, "Data Analyst", "Remote", "Data", "Remote"),
        ],
        "dropbox": [
            _gh_job("dropbox", 6200000001, "Product Designer", "Remote", "Design", "Remote"),
        ],
    }
    return boards


# =========================================================================
# Main state model
# =========================================================================


class JobResearchWorkspaceState(BaseModel):
    """Complete state of the job-research workspace scenario."""

    current_time: str = Field(default=SEED_TIME, description="Current time as an ISO-8601 string")
    next_id: int = Field(default=1000, description="Deterministic ID counter for generated objects")
    github_owner: str = Field(default="kevinl", description="GitHub username of the authenticated user")
    ashby_boards: Dict[str, List[JobPosting]] = Field(default_factory=seed_ashby_boards, description="Ashby job boards by org slug")
    ashby_compensation: Dict[str, AshbyCompensation] = Field(default_factory=seed_ashby_compensation, description="Ashby compensation summaries by org slug")
    greenhouse_boards: Dict[str, List[GreenhouseJob]] = Field(default_factory=seed_greenhouse_boards, description="Greenhouse job boards by board token")
    notion_databases: Dict[str, NotionDatabase] = Field(default_factory=seed_notion_databases, description="Notion databases by id")
    notion_pages: Dict[str, NotionPage] = Field(default_factory=seed_notion_pages, description="Notion pages by id")
    notion_blocks: Dict[str, List[NotionBlock]] = Field(default_factory=seed_notion_blocks, description="Block children keyed by parent page/block id")
    github_repos: Dict[str, GitHubRepository] = Field(default_factory=dict, description="GitHub repositories by repo name")
    github_files: Dict[str, Dict[str, GitHubFile]] = Field(default_factory=dict, description="GitHub files by repo name then path")
    github_pages: Dict[str, GitHubPagesConfig] = Field(default_factory=dict, description="GitHub Pages configs by repo name")


DATABASE_SCHEMA = [
    AshbyAddress, AshbySecondaryLocation, AshbyPostalAddress, AshbyAddressObject,
    AshbyCompComponent, AshbyCompTier, AshbyCompensation, JobPosting,
    GHApiLocation, GHDepartment, GHOffice, GHMetadata, GreenhouseJob,
    NotionText, NotionRichText, NotionSelect, NotionDate, NotionRelation, NotionUser,
    NotionParent, NotionPropertyValue, NotionSelectOption, NotionDatabaseProperty,
    NotionDatabase, NotionPage, NotionBlockContent, NotionTodoContent, NotionCalloutContent,
    NotionDivider, NotionImageExternal, NotionImage, NotionChildPage, NotionBlock,
    GitHubOwner, GitHubRepository, GitHubFile, GitHubPagesSource, GitHubPagesConfig,
    JobResearchWorkspaceState,
]


# =========================================================================
# Environment class
# =========================================================================


class JobResearchWorkspace:
    """A personal job-research workspace for Kevin.

    All state lives in self.config; every agent-facing tool reads or mutates
    that single Pydantic model.
    """

    def __init__(self, config: dict):
        self.config = JobResearchWorkspaceState(**config)

    # ------------------------------------------------------------------
    # Deterministic time / id helpers
    # ------------------------------------------------------------------

    def _advance_time(self) -> None:
        dt = datetime.strptime(self.config.current_time, "%Y-%m-%dT%H:%M:%S.%fZ")
        dt += timedelta(hours=1)
        self.config.current_time = dt.strftime("%Y-%m-%dT%H:%M:%S.000Z")

    def _now(self) -> str:
        return self.config.current_time

    def _next_id(self) -> int:
        n = self.config.next_id
        self.config.next_id += 1
        return n

    # ------------------------------------------------------------------
    # Output shaping helpers
    # ------------------------------------------------------------------

    def _parent_to_dict(self, parent: NotionParent) -> dict:
        if parent.type == "workspace":
            return {"type": "workspace", "workspace": True}
        if parent.type == "database_id":
            return {"type": "database_id", "database_id": parent.database_id}
        return {"type": "page_id", "page_id": parent.page_id}

    def _property_to_dict(self, prop: NotionPropertyValue) -> dict:
        d = {"id": prop.id, "type": prop.type}
        if prop.type == "title":
            d["title"] = [rt.model_dump() for rt in prop.title]
        elif prop.type == "rich_text":
            d["rich_text"] = [rt.model_dump() for rt in prop.rich_text]
        elif prop.type == "select":
            d["select"] = prop.select.model_dump() if prop.select else None
        elif prop.type == "multi_select":
            d["multi_select"] = [o.model_dump() for o in prop.multi_select]
        elif prop.type == "number":
            d["number"] = prop.number
        elif prop.type == "date":
            d["date"] = prop.date.model_dump() if prop.date else None
        elif prop.type == "url":
            d["url"] = prop.url
        elif prop.type == "checkbox":
            d["checkbox"] = prop.checkbox
        elif prop.type == "relation":
            d["relation"] = [r.model_dump() for r in prop.relation]
        elif prop.type == "status":
            d["status"] = prop.status.model_dump() if prop.status else None
        elif prop.type == "created_time":
            d["created_time"] = prop.created_time
        elif prop.type == "last_edited_time":
            d["last_edited_time"] = prop.last_edited_time
        return d

    def _page_to_dict(self, page: NotionPage) -> dict:
        created_by = {"object": "user", "id": page.created_by.id}
        if page.created_by.name:
            created_by["name"] = page.created_by.name
        last_edited_by = {"object": "user", "id": page.last_edited_by.id}
        if page.last_edited_by.name:
            last_edited_by["name"] = page.last_edited_by.name
        return {
            "object": "page",
            "id": page.id,
            "created_time": page.created_time,
            "last_edited_time": page.last_edited_time,
            "created_by": created_by,
            "last_edited_by": last_edited_by,
            "cover": page.cover,
            "icon": page.icon,
            "parent": self._parent_to_dict(page.parent),
            "archived": page.archived,
            "properties": {name: self._property_to_dict(prop) for name, prop in page.properties.items()},
            "url": page.url,
        }

    def _database_property_to_dict(self, prop: NotionDatabaseProperty) -> dict:
        d = {"id": prop.id, "type": prop.type}
        if prop.type == "title":
            d["title"] = {}
        elif prop.type == "rich_text":
            d["rich_text"] = {}
        elif prop.type == "select":
            d["select"] = {"options": [o.model_dump() for o in prop.options]}
        elif prop.type == "multi_select":
            d["multi_select"] = {"options": [o.model_dump() for o in prop.options]}
        elif prop.type == "status":
            d["status"] = {"options": [o.model_dump() for o in prop.options]}
        elif prop.type == "number":
            d["number"] = {"format": "number"}
        elif prop.type == "date":
            d["date"] = {}
        elif prop.type == "url":
            d["url"] = {}
        elif prop.type == "checkbox":
            d["checkbox"] = {}
        elif prop.type == "relation":
            rel = {"type": "single", "single_property": {}}
            if prop.relation_database_id:
                rel["database_id"] = prop.relation_database_id
            d["relation"] = rel
        elif prop.type == "created_time":
            d["created_time"] = {}
        elif prop.type == "last_edited_time":
            d["last_edited_time"] = {}
        return d

    def _database_to_dict(self, db: NotionDatabase) -> dict:
        return {
            "object": "database",
            "id": db.id,
            "parent": self._parent_to_dict(db.parent),
            "title": [rt.model_dump() for rt in db.title],
            "properties": {name: self._database_property_to_dict(prop) for name, prop in db.properties.items()},
            "url": db.url,
            "created_time": db.created_time,
        }

    def _block_to_dict(self, block: NotionBlock) -> dict:
        d = {"object": "block", "id": block.id, "type": block.type, "has_children": block.has_children}
        content = getattr(block, block.type, None)
        if block.type == "divider":
            d["divider"] = {}
        elif block.type == "child_page":
            d["child_page"] = {"title": content.title if content else ""}
        elif block.type == "image":
            if content and content.external:
                d["image"] = {"type": content.type, "external": {"url": content.external.url}}
            else:
                d["image"] = {"type": "external", "external": {"url": ""}}
        elif block.type == "to_do":
            if content:
                d["to_do"] = {"rich_text": [rt.model_dump() for rt in content.rich_text], "checked": content.checked}
        elif block.type == "callout":
            if content:
                d["callout"] = {"rich_text": [rt.model_dump() for rt in content.rich_text]}
                if content.icon:
                    d["callout"]["icon"] = {"type": "emoji", "emoji": content.icon}
        elif content is not None:
            d[block.type] = {"rich_text": [rt.model_dump() for rt in content.rich_text]}
        return d

    def _repo_to_dict(self, repo: GitHubRepository) -> dict:
        return {
            "name": repo.name,
            "full_name": repo.full_name,
            "owner": {"login": repo.owner.login},
            "private": repo.private,
            "description": repo.description,
            "default_branch": repo.default_branch,
            "html_url": repo.html_url,
            "clone_url": repo.clone_url,
        }

    def _file_to_dict(self, file_obj: GitHubFile) -> dict:
        return {
            "path": file_obj.path,
            "sha": file_obj.sha,
            "size": file_obj.size,
            "html_url": file_obj.html_url,
            "download_url": file_obj.download_url,
            "content": file_obj.content,
        }

    def _pages_to_dict(self, cfg: GitHubPagesConfig) -> dict:
        return {
            "html_url": cfg.html_url,
            "status": cfg.status,
            "cname": cfg.cname,
            "protected_domain_state": cfg.protected_domain_state,
            "pending_domain_unverified_at": cfg.pending_domain_unverified_at,
            "source": {"branch": cfg.source.branch, "path": cfg.source.path},
            "custom_404": cfg.custom_404,
            "html_url_pending": cfg.html_url_pending,
            "build_type": cfg.build_type,
        }

    # ------------------------------------------------------------------
    # Property access helpers
    # ------------------------------------------------------------------

    def _page_title(self, page: NotionPage) -> str:
        for prop in page.properties.values():
            if prop.type == "title" and prop.title:
                return "".join(rt.plain_text or "" for rt in prop.title)
        return ""

    def _prop_text(self, page: NotionPage, name: str) -> str:
        prop = page.properties.get(name)
        if prop is None:
            return ""
        if prop.type == "title":
            return "".join(rt.plain_text or "" for rt in prop.title)
        if prop.type == "rich_text":
            return "".join(rt.plain_text or "" for rt in prop.rich_text)
        if prop.type == "url":
            return prop.url or ""
        if prop.type == "select":
            return prop.select.name if prop.select else ""
        if prop.type == "status":
            return prop.status.name if prop.status else ""
        if prop.type == "multi_select":
            return ", ".join(o.name for o in prop.multi_select)
        if prop.type == "number":
            return str(prop.number) if prop.number is not None else ""
        if prop.type == "date":
            if prop.date and prop.date.start:
                return prop.date.start + ((" - " + prop.date.end) if prop.date.end else "")
            return ""
        if prop.type == "relation":
            return ", ".join(r.id for r in prop.relation)
        if prop.type == "created_time":
            return prop.created_time or ""
        if prop.type == "last_edited_time":
            return prop.last_edited_time or ""
        return ""

    def _prop_select(self, page: NotionPage, name: str) -> Optional[str]:
        prop = page.properties.get(name)
        if prop is None:
            return None
        if prop.type == "select":
            return prop.select.name if prop.select else None
        if prop.type == "status":
            return prop.status.name if prop.status else None
        return None

    def _prop_multi(self, page: NotionPage, name: str) -> List[str]:
        prop = page.properties.get(name)
        if prop is None or prop.type != "multi_select":
            return []
        return [o.name for o in prop.multi_select]

    def _prop_relation(self, page: NotionPage, name: str) -> List[str]:
        prop = page.properties.get(name)
        if prop is None or prop.type != "relation":
            return []
        return [r.id for r in prop.relation]

    def _prop_number(self, page: NotionPage, name: str) -> Optional[float]:
        prop = page.properties.get(name)
        if prop is None or prop.type != "number":
            return None
        return prop.number

    def _prop_date(self, page: NotionPage, name: str) -> Optional[str]:
        prop = page.properties.get(name)
        if prop is None or prop.type != "date" or prop.date is None:
            return None
        return prop.date.start

    def _prop_checkbox(self, page: NotionPage, name: str) -> bool:
        prop = page.properties.get(name)
        if prop is None or prop.type != "checkbox":
            return False
        return bool(prop.checkbox)

    def _prop_select_from_props(self, props: Dict[str, NotionPropertyValue], name: str) -> Optional[str]:
        prop = props.get(name)
        if prop is None:
            return None
        if prop.type == "select":
            return prop.select.name if prop.select else None
        if prop.type == "status":
            return prop.status.name if prop.status else None
        return None

    def _prop_text_from_props(self, props: Dict[str, NotionPropertyValue], name: str) -> str:
        prop = props.get(name)
        if prop is None:
            return ""
        if prop.type == "rich_text":
            return "".join(rt.plain_text or "" for rt in prop.rich_text)
        if prop.type == "title":
            return "".join(rt.plain_text or "" for rt in prop.title)
        return self._prop_text_from_value(prop)

    def _prop_text_from_value(self, prop: NotionPropertyValue) -> str:
        if prop.type == "url":
            return prop.url or ""
        if prop.type == "select":
            return prop.select.name if prop.select else ""
        if prop.type == "status":
            return prop.status.name if prop.status else ""
        if prop.type == "number":
            return str(prop.number) if prop.number is not None else ""
        if prop.type == "date":
            return prop.date.start if prop.date and prop.date.start else ""
        if prop.type == "multi_select":
            return ", ".join(o.name for o in prop.multi_select)
        if prop.type == "relation":
            return ", ".join(r.id for r in prop.relation)
        return ""

    def _prop_relation_from_props(self, props: Dict[str, NotionPropertyValue], name: str) -> List[str]:
        prop = props.get(name)
        if prop is None or prop.type != "relation":
            return []
        return [r.id for r in prop.relation]

    def _prop_multi_from_props(self, props: Dict[str, NotionPropertyValue], name: str) -> List[str]:
        prop = props.get(name)
        if prop is None or prop.type != "multi_select":
            return []
        return [o.name for o in prop.multi_select]

    def _page_title_from_props(self, props: Dict[str, NotionPropertyValue]) -> str:
        for prop in props.values():
            if prop.type == "title" and prop.title:
                return "".join(rt.plain_text or "" for rt in prop.title)
        return ""

    def _has_title_text(self, title: List[NotionRichText]) -> bool:
        return any((rt.plain_text or "").strip() for rt in title)

    # ------------------------------------------------------------------
    # Parsing / validation helpers
    # ------------------------------------------------------------------

    def _parse_rich_text_array(self, raw) -> List[NotionRichText]:
        if raw is None:
            return []
        if not isinstance(raw, list):
            raise ValueError("rich_text must be a list")
        out = []
        for item in raw:
            if not isinstance(item, dict):
                continue
            content = None
            text_obj = item.get("text")
            if isinstance(text_obj, dict) and isinstance(text_obj.get("content"), str):
                content = text_obj["content"]
            elif isinstance(item.get("plain_text"), str):
                content = item["plain_text"]
            if content is None:
                continue
            out.append(_rt(content))
        return out

    def _parse_property_value(self, name: str, schema: NotionDatabaseProperty, raw) -> NotionPropertyValue:
        ptype = schema.type
        pid = schema.id
        if ptype == "title":
            title_raw = raw[ptype] if isinstance(raw, dict) and ptype in raw else raw
            title = self._parse_rich_text_array(title_raw)
            if not title or not self._has_title_text(title):
                raise ValueError("title property must have text")
            return NotionPropertyValue(id=pid, type="title", title=title)
        if ptype == "rich_text":
            rich_raw = raw[ptype] if isinstance(raw, dict) and ptype in raw else raw
            return NotionPropertyValue(id=pid, type="rich_text", rich_text=self._parse_rich_text_array(rich_raw))
        if ptype == "select":
            if raw is None:
                return NotionPropertyValue(id=pid, type="select")
            select_raw = raw[ptype] if isinstance(raw, dict) and ptype in raw else raw
            if select_raw is None:
                return NotionPropertyValue(id=pid, type="select")
            if not isinstance(select_raw, dict) or "name" not in select_raw:
                raise ValueError("select %s requires a name" % name)
            val = select_raw["name"]
            if val not in [o.name for o in schema.options]:
                raise ValueError("invalid select option '%s' for %s" % (val, name))
            return NotionPropertyValue(id=pid, type="select", select=NotionSelect(name=val, color=_option_color(schema, val)))
        if ptype == "status":
            if raw is None:
                return NotionPropertyValue(id=pid, type="status")
            status_raw = raw[ptype] if isinstance(raw, dict) and ptype in raw else raw
            if status_raw is None:
                return NotionPropertyValue(id=pid, type="status")
            if not isinstance(status_raw, dict) or "name" not in status_raw:
                raise ValueError("status %s requires a name" % name)
            val = status_raw["name"]
            if val not in [o.name for o in schema.options]:
                raise ValueError("invalid status option '%s' for %s" % (val, name))
            return NotionPropertyValue(id=pid, type="status", status=NotionSelect(name=val, color=_option_color(schema, val)))
        if ptype == "multi_select":
            multi_raw = raw[ptype] if isinstance(raw, dict) and ptype in raw else raw
            if multi_raw is None:
                return NotionPropertyValue(id=pid, type="multi_select")
            if not isinstance(multi_raw, list):
                raise ValueError("multi_select %s requires a list" % name)
            names = []
            for item in multi_raw:
                if isinstance(item, dict):
                    item_name = item.get("name")
                else:
                    item_name = item
                if not isinstance(item_name, str):
                    raise ValueError("invalid multi_select item for %s" % name)
                names.append(item_name)
            allowed = {o.name for o in schema.options}
            for item_name in names:
                if item_name not in allowed:
                    raise ValueError("invalid multi_select option '%s' for %s" % (item_name, name))
            return NotionPropertyValue(id=pid, type="multi_select", multi_select=[NotionSelect(name=n, color=_option_color(schema, n)) for n in names])
        if ptype == "number":
            num_raw = raw[ptype] if isinstance(raw, dict) and ptype in raw else raw
            if num_raw is None:
                return NotionPropertyValue(id=pid, type="number")
            if isinstance(num_raw, bool) or not isinstance(num_raw, (int, float)):
                raise ValueError("number %s must be numeric" % name)
            return NotionPropertyValue(id=pid, type="number", number=float(num_raw))
        if ptype == "date":
            date_raw = raw[ptype] if isinstance(raw, dict) and ptype in raw else raw
            if date_raw is None:
                return NotionPropertyValue(id=pid, type="date")
            if not isinstance(date_raw, dict) or "start" not in date_raw:
                raise ValueError("date %s requires start" % name)
            start = date_raw["start"]
            end = date_raw.get("end")
            if not isinstance(start, str) or (end is not None and not isinstance(end, str)):
                raise ValueError("date %s values must be strings" % name)
            return NotionPropertyValue(id=pid, type="date", date=NotionDate(start=start, end=end))
        if ptype == "url":
            url_raw = raw[ptype] if isinstance(raw, dict) and ptype in raw else raw
            if url_raw is None:
                return NotionPropertyValue(id=pid, type="url")
            if not isinstance(url_raw, str):
                raise ValueError("url %s must be a string" % name)
            return NotionPropertyValue(id=pid, type="url", url=url_raw)
        if ptype == "checkbox":
            cb_raw = raw[ptype] if isinstance(raw, dict) and ptype in raw else raw
            if cb_raw is not None and not isinstance(cb_raw, bool):
                raise ValueError("checkbox %s must be a boolean" % name)
            return NotionPropertyValue(id=pid, type="checkbox", checkbox=bool(cb_raw))
        if ptype == "relation":
            rel_raw = raw[ptype] if isinstance(raw, dict) and ptype in raw else raw
            if rel_raw is None:
                return NotionPropertyValue(id=pid, type="relation")
            if not isinstance(rel_raw, list):
                raise ValueError("relation %s requires a list" % name)
            targets = []
            for item in rel_raw:
                if isinstance(item, dict):
                    tid = item.get("id")
                else:
                    tid = item
                if not isinstance(tid, str) or not tid:
                    raise ValueError("relation %s requires valid page ids" % name)
                target = self.config.notion_pages.get(tid)
                if target is None or target.archived:
                    raise ValueError("relation %s target '%s' does not exist" % (name, tid))
                if schema.relation_database_id:
                    if target.parent.type != "database_id" or target.parent.database_id != schema.relation_database_id:
                        raise ValueError("relation %s target '%s' is not in the expected database" % (name, tid))
                targets.append(NotionRelation(id=tid))
            return NotionPropertyValue(id=pid, type="relation", relation=targets)
        if ptype in ("created_time", "last_edited_time"):
            raise ValueError("property %s is read-only" % name)
        raise ValueError("unsupported property type %s" % ptype)

    def _validate_properties_for_db(self, db: NotionDatabase, properties: dict,
                                    require_title: bool = False) -> Dict[str, NotionPropertyValue]:
        parsed = {}
        for prop_name, raw in properties.items():
            if not isinstance(prop_name, str):
                raise ValueError("property name must be a string")
            schema = db.properties.get(prop_name)
            if schema is None:
                raise ValueError("unknown property '%s' for database %s" % (prop_name, db.id))
            parsed[prop_name] = self._parse_property_value(prop_name, schema, raw)
        if require_title:
            if not any(p.type == "title" for p in parsed.values()):
                raise ValueError("the title property is required")
        return parsed

    def _build_database_properties(self, properties: dict) -> Dict[str, NotionDatabaseProperty]:
        supported = ["title", "rich_text", "select", "multi_select", "number", "date",
                     "url", "checkbox", "relation", "status", "created_time", "last_edited_time"]
        props = {}
        for name, raw in properties.items():
            if not isinstance(name, str) or not name.strip():
                raise ValueError("property name must be a non-empty string")
            if not isinstance(raw, dict):
                raise ValueError("property '%s' config must be an object" % name)
            present = [k for k in supported if k in raw]
            if len(present) != 1:
                raise ValueError("property '%s' must define exactly one supported type" % name)
            ptype = present[0]
            cfg = raw[ptype] or {}
            if not isinstance(cfg, dict):
                raise ValueError("property '%s' type config must be an object" % name)
            prop = NotionDatabaseProperty(type=ptype)
            if ptype in ("select", "status", "multi_select"):
                for opt in cfg.get("options", []):
                    if not isinstance(opt, dict) or not isinstance(opt.get("name"), str) or not opt["name"]:
                        raise ValueError("property '%s' has an invalid option" % name)
                    prop.options.append(NotionSelectOption(name=opt["name"], color=opt.get("color", "default")))
            if ptype == "relation":
                rid = cfg.get("database_id")
                if rid is not None and not isinstance(rid, str):
                    raise ValueError("property '%s' relation database_id must be a string" % name)
                if rid is not None and rid not in self.config.notion_databases:
                    raise ValueError("property '%s' relation database_id '%s' does not exist" % (name, rid))
                prop.relation_database_id = rid
            props[name] = prop
        for idx, name in enumerate(props.keys(), start=1):
            prop = props[name]
            prop.id = "title" if prop.type == "title" else "p%d" % idx
        return props

    def _validate_block_spec(self, raw) -> Tuple[str, dict]:
        if not isinstance(raw, dict):
            raise ValueError("block must be an object")
        btype = raw.get("type")
        if not isinstance(btype, str):
            raise ValueError("block requires a type")
        content_raw = raw.get(btype)
        if btype == "divider":
            return ("divider", {})
        if btype == "child_page":
            title = ""
            if content_raw is not None:
                if not isinstance(content_raw, dict):
                    raise ValueError("child_page content must be an object")
                title = content_raw.get("title", "")
            if not isinstance(title, str):
                raise ValueError("child_page title must be a string")
            return ("child_page", {"title": title})
        if btype == "image":
            if not isinstance(content_raw, dict):
                raise ValueError("image requires content")
            itype = content_raw.get("type", "external")
            if itype != "external":
                raise ValueError("unsupported image source type")
            ext = content_raw.get("external")
            if not isinstance(ext, dict):
                raise ValueError("image external must be an object")
            url = ext.get("url", "")
            if not isinstance(url, str):
                raise ValueError("image external url must be a string")
            return ("image", {"type": itype, "url": url})
        if btype == "to_do":
            if not isinstance(content_raw, dict):
                raise ValueError("to_do requires content")
            rich = self._parse_rich_text_array(content_raw.get("rich_text"))
            return ("to_do", {"rich_text": rich, "checked": bool(content_raw.get("checked", False))})
        if btype == "callout":
            if not isinstance(content_raw, dict):
                raise ValueError("callout requires content")
            rich = self._parse_rich_text_array(content_raw.get("rich_text"))
            icon = content_raw.get("icon")
            if isinstance(icon, dict):
                icon = icon.get("emoji")
            icon = icon if isinstance(icon, str) else None
            return ("callout", {"rich_text": rich, "icon": icon})
        if btype in ("paragraph", "heading_1", "heading_2", "heading_3",
                     "bulleted_list_item", "numbered_list_item"):
            if not isinstance(content_raw, dict):
                raise ValueError("%s requires content" % btype)
            rich = self._parse_rich_text_array(content_raw.get("rich_text"))
            return (btype, {"rich_text": rich})
        raise ValueError("unsupported block type %s" % btype)

    def _make_block(self, btype: str, bid: str, kwargs: dict) -> NotionBlock:
        if btype == "divider":
            return NotionBlock(id=bid, type="divider", divider=NotionDivider())
        if btype == "child_page":
            return NotionBlock(id=bid, type="child_page", child_page=NotionChildPage(title=kwargs.get("title", "")))
        if btype == "image":
            return NotionBlock(id=bid, type="image", image=NotionImage(type=kwargs.get("type", "external"),
                                                                      external=NotionImageExternal(url=kwargs.get("url", ""))))
        if btype == "to_do":
            return NotionBlock(id=bid, type="to_do", to_do=NotionTodoContent(rich_text=kwargs.get("rich_text", []),
                                                                             checked=kwargs.get("checked", False)))
        if btype == "callout":
            return NotionBlock(id=bid, type="callout", callout=NotionCalloutContent(rich_text=kwargs.get("rich_text", []),
                                                                                    icon=kwargs.get("icon")))
        return NotionBlock(id=bid, type=btype, **{btype: NotionBlockContent(rich_text=kwargs.get("rich_text", []))})

    # ------------------------------------------------------------------
    # Lifecycle helpers
    # ------------------------------------------------------------------

    def _company_has_applied_role(self, company_id: str) -> bool:
        for pid in sorted(self.config.notion_pages.keys()):
            page = self.config.notion_pages[pid]
            if page.archived or page.parent.type != "database_id" or page.parent.database_id != DB_ROLES:
                continue
            if company_id in self._prop_relation(page, "Company"):
                if self._prop_select(page, "Status") == "Applied":
                    return True
        return False

    def _recompute_role_flags(self, props: Dict[str, NotionPropertyValue]) -> None:
        db = self.config.notion_databases[DB_ROLES]
        flags_schema = db.properties["Flags"]
        workplace = self._prop_select_from_props(props, "Workplace")
        employment_type = self._prop_select_from_props(props, "Employment Type")
        level = self._prop_select_from_props(props, "Level")
        location = self._prop_text_from_props(props, "Location")
        company_ids = self._prop_relation_from_props(props, "Company")
        chicago_connection = None
        if company_ids:
            comp = self.config.notion_pages.get(company_ids[0])
            if comp is not None:
                chicago_connection = self._prop_select(comp, "Chicago Connection")
        flags = []
        if workplace == "Remote":
            flags.append("Remote")
        if level == "Entry" or employment_type == "Intern":
            flags.append("Entry-level")
        loc_lower = (location or "").lower()
        if "chicago" in loc_lower or " il" in loc_lower or loc_lower == "il" or loc_lower.endswith("il"):
            flags.append("Chicago-friendly")
        elif workplace in ("Remote", "Hybrid") and chicago_connection in ("Remote-friendly", "Chicago HQ", "Chicago Office"):
            flags.append("Chicago-friendly")
        provided = self._prop_multi_from_props(props, "Flags")
        if "Priority" in provided:
            flags.append("Priority")
        seen = set()
        unique = []
        for flag in flags:
            if flag not in seen:
                seen.add(flag)
                unique.append(flag)
        props["Flags"] = NotionPropertyValue(id=flags_schema.id, type="multi_select",
                                             multi_select=[NotionSelect(name=f) for f in unique])

    def _apply_creation_lifecycle(self, db: Optional[NotionDatabase],
                                  props: Dict[str, NotionPropertyValue]) -> None:
        if db is None:
            return
        if db.id == DB_COMPANIES:
            if self._prop_select_from_props(props, "Status") is None:
                status_schema = db.properties["Status"]
                props["Status"] = NotionPropertyValue(id=status_schema.id, type="select",
                                                      select=NotionSelect(name="Researching", color=_option_color(status_schema, "Researching")))
            if self._prop_select_from_props(props, "Status") == "Applied":
                raise ValueError("Company status can only be Applied after a linked Role is Applied")
        elif db.id == DB_ROLES:
            company_ids = self._prop_relation_from_props(props, "Company")
            if not company_ids:
                raise ValueError("Role requires a company relation")
            company_page = self.config.notion_pages.get(company_ids[0])
            if company_page is not None and self._prop_select(company_page, "Status") == "Closed":
                raise ValueError("Cannot create a role for a company with Closed status")
            if self._prop_select_from_props(props, "Status") is None:
                status_schema = db.properties["Status"]
                props["Status"] = NotionPropertyValue(id=status_schema.id, type="select",
                                                      select=NotionSelect(name="Saved", color=_option_color(status_schema, "Saved")))
            self._recompute_role_flags(props)
        elif db.id == DB_OUTREACH:
            company_ids = self._prop_relation_from_props(props, "Company")
            if not company_ids:
                raise ValueError("OutreachMessage requires a company relation")
            company_page = self.config.notion_pages.get(company_ids[0])
            if company_page is not None and self._prop_select(company_page, "Status") == "Closed":
                raise ValueError("Cannot create an outreach message for a company with Closed status")
            if self._prop_select_from_props(props, "Status") is None:
                status_schema = db.properties["Status"]
                props["Status"] = NotionPropertyValue(id=status_schema.id, type="select",
                                                      select=NotionSelect(name="Draft", color=_option_color(status_schema, "Draft")))
            status = self._prop_select_from_props(props, "Status")
            if status == "Sent":
                sent_schema = db.properties["Sent Date"]
                props["Sent Date"] = _date_value(self._now(), sent_schema.id)
            if status == "Replied" and not self._prop_text_from_props(props, "Notes"):
                raise ValueError("Outreach status Replied requires notes")
        elif db.id == DB_RESUME_DRAFTS:
            if self._prop_select_from_props(props, "Status") is None:
                status_schema = db.properties["Status"]
                props["Status"] = NotionPropertyValue(id=status_schema.id, type="select",
                                                      select=NotionSelect(name="Draft", color=_option_color(status_schema, "Draft")))
            if self._prop_number_from_props(props, "Version") is None:
                version_schema = db.properties["Version"]
                props["Version"] = _number_value(1, version_schema.id)

    def _prop_number_from_props(self, props: Dict[str, NotionPropertyValue], name: str) -> Optional[float]:
        prop = props.get(name)
        if prop is None or prop.type != "number":
            return None
        return prop.number

    def _apply_update_lifecycle(self, db: Optional[NotionDatabase], page: NotionPage,
                                updates: Dict[str, NotionPropertyValue],
                                new_props: Dict[str, NotionPropertyValue]) -> None:
        if db is None:
            return
        if db.id == DB_COMPANIES:
            current_status = self._prop_select(page, "Status")
            new_status = self._prop_select_from_props(new_props, "Status")
            if current_status == "Closed" and "Status" in updates and new_status != "Closed":
                raise ValueError("Company status is Closed and cannot be changed")
            if new_status == "Applied" and not self._company_has_applied_role(page.id):
                raise ValueError("Company status can only be Applied after a linked Role is Applied")
        elif db.id == DB_OUTREACH:
            current_status = self._prop_select(page, "Status")
            new_status = self._prop_select_from_props(new_props, "Status")
            if current_status == "Closed" and "Status" in updates and new_status != "Closed":
                raise ValueError("Outreach status is Closed and cannot be changed")
            if new_status == "Sent" and current_status != "Sent":
                sent_schema = db.properties["Sent Date"]
                new_props["Sent Date"] = _date_value(self._now(), sent_schema.id)
            if new_status == "Replied" and not self._prop_text_from_props(new_props, "Notes"):
                raise ValueError("Outreach status Replied requires notes")
        elif db.id == DB_ROLES:
            self._recompute_role_flags(new_props)
        elif db.id == DB_RESUME_DRAFTS:
            if "Version" in updates:
                raise ValueError("ResumeDraft version is immutable")

    def _block_exists(self, block_id: str) -> bool:
        for blist in self.config.notion_blocks.values():
            for block in blist:
                if block.id == block_id:
                    return True
        return False

    def _mark_has_children(self, block_id: str) -> None:
        for blist in self.config.notion_blocks.values():
            for block in blist:
                if block.id == block_id:
                    block.has_children = True
                    return

    def _parse_repo(self, repo: str) -> Optional[str]:
        if not isinstance(repo, str) or not repo:
            return None
        if "/" in repo:
            parts = repo.split("/")
            if parts[0] != self.config.github_owner:
                return None
            return parts[-1]
        return repo

    # ==================================================================
    # Tools
    # ==================================================================

    @tool
    def ashby_get_job_board(self, org: str, include_compensation: bool = False) -> dict:
        """Browse currently published Ashby postings for a creative-tech org.

        Args:
            org: Ashby job-board name, e.g. runway-ml.
            include_compensation: When true, include compensation summaries.

        Returns:
            Dictionary with apiVersion and the board's published jobs (plus
            compensation when requested).
        """
        if not isinstance(org, str) or not org or not re.fullmatch(r"[A-Za-z0-9_-]+", org):
            return {"message": "Bad Request"}
        board = self.config.ashby_boards.get(org)
        if board is None:
            return {"message": "Not Found"}
        jobs = [j.model_dump() for j in board if j.isListed]
        result = {"apiVersion": "1", "jobs": jobs}
        if include_compensation:
            comp = self.config.ashby_compensation.get(org)
            result["compensation"] = comp.model_dump() if comp else None
        return result

    @tool
    def greenhouse_list_jobs(self, board_token: str, page: int = 1, per_page: int = 100) -> dict:
        """Browse currently published Greenhouse jobs for a board.

        Args:
            board_token: Greenhouse board token, e.g. figma.
            page: Page number, >= 1.
            per_page: Results per page, 1-100.

        Returns:
            Dictionary with the job list and meta.total.
        """
        if not isinstance(board_token, str) or not board_token:
            return {"message": "Board not found"}
        board = self.config.greenhouse_boards.get(board_token)
        if board is None:
            return {"message": "Board not found"}
        if not isinstance(page, int) or isinstance(page, bool) or page < 1:
            return {"message": "Invalid page or per_page"}
        if not isinstance(per_page, int) or isinstance(per_page, bool) or per_page < 1 or per_page > 100:
            return {"message": "Invalid page or per_page"}
        start = (page - 1) * per_page
        jobs = [j.model_dump() for j in board[start:start + per_page]]
        return {"jobs": jobs, "meta": {"total": len(board)}}

    @tool
    def greenhouse_get_job(self, board_token: str, job_id: int) -> dict:
        """Read one Greenhouse listing's full content.

        Args:
            board_token: Greenhouse board token, e.g. figma.
            job_id: Greenhouse job ID from greenhouse_list_jobs.

        Returns:
            The full GreenhouseJob including HTML content.
        """
        if not isinstance(board_token, str) or not board_token:
            return {"message": "Job not found"}
        board = self.config.greenhouse_boards.get(board_token)
        if board is None:
            return {"message": "Job not found"}
        if not isinstance(job_id, int) or isinstance(job_id, bool):
            return {"message": "Job not found"}
        for job in board:
            if job.id == job_id:
                return job.model_dump()
        return {"message": "Job not found"}

    @tool
    def notion_search(self, query: str, filter_object: str = "page") -> dict:
        """Search Notion pages and databases by title.

        Args:
            query: Search text, e.g. Companies, Figma, kevin-portfolio.
            filter_object: page, database, or empty string to disable the filter.

        Returns:
            A Notion list response with matching pages/databases.
        """
        if filter_object not in ("page", "database", ""):
            return {"object": "error", "status": 400, "code": "validation_error", "message": "Invalid filter"}
        if not isinstance(query, str):
            return {"object": "error", "status": 400, "code": "validation_error", "message": "Invalid query"}
        q = (query or "").strip().lower()
        items = []
        if filter_object in ("page", ""):
            for pid in sorted(self.config.notion_pages.keys()):
                page = self.config.notion_pages[pid]
                if page.archived:
                    continue
                title = self._page_title(page)
                if q in title.lower():
                    items.append((title.lower(), pid, self._page_to_dict(page)))
        if filter_object in ("database", ""):
            for did in sorted(self.config.notion_databases.keys()):
                db = self.config.notion_databases[did]
                title = "".join(rt.plain_text or "" for rt in db.title)
                if q in title.lower():
                    items.append((title.lower(), did, self._database_to_dict(db)))
        items.sort(key=lambda x: (x[0], x[1]))
        return {"object": "list", "results": [item[2] for item in items], "has_more": False, "next_cursor": None}

    @tool
    def notion_create_database(self, parent_page_id: str, title: str, properties: dict) -> dict:
        """Create a Notion database under a parent page.

        Args:
            parent_page_id: ID of the workspace home page.
            title: Database title.
            properties: Property-name to type config.

        Returns:
            The created NotionDatabase with id and url.
        """
        if not isinstance(parent_page_id, str) or not parent_page_id:
            return {"object": "error", "status": 400, "code": "validation_error", "message": "Invalid parent_page_id"}
        parent = self.config.notion_pages.get(parent_page_id)
        if parent is None or parent.archived:
            return {"object": "error", "status": 404, "code": "object_not_found", "message": "Parent page not found"}
        if not isinstance(title, str) or not title.strip():
            return {"object": "error", "status": 400, "code": "validation_error", "message": "Title is required"}
        if not isinstance(properties, dict) or not properties:
            return {"object": "error", "status": 400, "code": "validation_error", "message": "Properties are required"}
        try:
            props = self._build_database_properties(properties)
        except ValueError as exc:
            return {"object": "error", "status": 400, "code": "validation_error", "message": str(exc)}
        title_count = sum(1 for p in props.values() if p.type == "title")
        if title_count != 1:
            return {"object": "error", "status": 400, "code": "validation_error",
                    "message": "A database must have exactly one title property"}
        now = self._now()
        did = "db-%d" % self._next_id()
        db = NotionDatabase(
            id=did,
            parent=NotionParent(type="page_id", page_id=parent_page_id),
            title=_rich_texts(title),
            properties=props,
            url="https://www.notion.so/%s" % did,
            created_time=now,
        )
        self.config.notion_databases[did] = db
        self._advance_time()
        return self._database_to_dict(db)

    @tool
    def notion_query_database(self, database_id: str, filter: dict = None, sorts: list = None,
                              page_size: int = 100, start_cursor: str = None) -> dict:
        """Query a Notion database with optional filter, sorts, and pagination.

        Args:
            database_id: Database ID from notion_create_database or notion_search.
            filter: Optional Notion filter object.
            sorts: Optional list of Notion sort objects.
            page_size: Maximum results, 1-100.
            start_cursor: Pagination cursor from a previous response.

        Returns:
            A Notion list response with result pages.
        """
        if not isinstance(database_id, str) or not database_id:
            return {"object": "error", "status": 404, "code": "object_not_found", "message": "Database not found"}
        db = self.config.notion_databases.get(database_id)
        if db is None:
            return {"object": "error", "status": 404, "code": "object_not_found", "message": "Database not found"}
        if not isinstance(page_size, int) or isinstance(page_size, bool) or page_size < 1 or page_size > 100:
            return {"object": "error", "status": 400, "code": "validation_error", "message": "Invalid page_size"}
        if filter is not None and not isinstance(filter, dict):
            return {"object": "error", "status": 400, "code": "validation_error", "message": "Invalid filter"}
        if sorts is not None and not isinstance(sorts, list):
            return {"object": "error", "status": 400, "code": "validation_error", "message": "Invalid sorts"}
        pages = []
        for pid in sorted(self.config.notion_pages.keys()):
            page = self.config.notion_pages[pid]
            if page.archived:
                continue
            if page.parent.type == "database_id" and page.parent.database_id == database_id:
                pages.append(page)
        if filter is not None:
            try:
                pages = [p for p in pages if self._matches_filter(p, filter, db)]
            except ValueError as exc:
                return {"object": "error", "status": 400, "code": "validation_error", "message": "Invalid filter: %s" % exc}
        if sorts:
            try:
                validated_sorts = []
                for sort in sorts:
                    if not isinstance(sort, dict):
                        raise ValueError("sort must be an object")
                    sort_prop = sort.get("property")
                    if not isinstance(sort_prop, str) or sort_prop not in db.properties:
                        raise ValueError("sort references an unknown property")
                    sort_direction = sort.get("direction", "ascending")
                    if sort_direction not in ("ascending", "descending"):
                        raise ValueError("sort direction must be ascending or descending")
                    validated_sorts.append(sort)
                for sort in reversed(validated_sorts):
                    pages.sort(key=lambda p: self._sort_key(p, sort, db),
                               reverse=(sort.get("direction", "ascending") == "descending"))
            except ValueError as exc:
                return {"object": "error", "status": 400, "code": "validation_error", "message": "Invalid sorts: %s" % exc}
        try:
            offset = int(start_cursor) if start_cursor is not None else 0
        except (TypeError, ValueError):
            return {"object": "error", "status": 400, "code": "validation_error", "message": "Invalid start_cursor"}
        if offset < 0:
            return {"object": "error", "status": 400, "code": "validation_error", "message": "Invalid start_cursor"}
        end = offset + page_size
        results = [self._page_to_dict(p) for p in pages[offset:end]]
        has_more = end < len(pages)
        next_cursor = str(end) if has_more else None
        return {"object": "list", "results": results, "has_more": has_more, "next_cursor": next_cursor}

    def _matches_filter(self, page: NotionPage, f: dict, db: NotionDatabase) -> bool:
        if not isinstance(f, dict):
            raise ValueError("filter must be an object")
        has_or = "or" in f
        has_and = "and" in f
        if has_or and has_and:
            raise ValueError("filter cannot have both or and and")
        if has_or:
            children = f["or"]
            if not isinstance(children, list) or not children:
                raise ValueError("or filter requires a non-empty list")
            return any(self._matches_filter(page, c, db) for c in children)
        if has_and:
            children = f["and"]
            if not isinstance(children, list) or not children:
                raise ValueError("and filter requires a non-empty list")
            return all(self._matches_filter(page, c, db) for c in children)
        prop_name = f.get("property")
        if not isinstance(prop_name, str) or prop_name not in db.properties:
            raise ValueError("filter references an unknown property")
        schema = db.properties[prop_name]
        ptype = schema.type
        cond = f.get(ptype)
        if cond is None or not isinstance(cond, dict):
            raise ValueError("filter condition must use the property type")
        if ptype in ("title", "rich_text", "url"):
            text = self._prop_text(page, prop_name)
            if "contains" in cond:
                val = cond["contains"]
                if not isinstance(val, str):
                    raise ValueError("contains requires a string")
                return val.lower() in text.lower()
            if "equals" in cond:
                if not isinstance(cond["equals"], str):
                    raise ValueError("equals requires a string")
                return text == cond["equals"]
            if "is_not_empty" in cond:
                return bool(text)
            if "is_empty" in cond:
                return not bool(text)
            raise ValueError("unsupported filter operator")
        if ptype in ("select", "status"):
            cur = self._prop_select(page, prop_name)
            if "equals" in cond:
                if not isinstance(cond["equals"], str):
                    raise ValueError("equals requires a string")
                return cur == cond["equals"]
            if "does_not_equal" in cond:
                if not isinstance(cond["does_not_equal"], str):
                    raise ValueError("does_not_equal requires a string")
                return cur != cond["does_not_equal"]
            if "is_empty" in cond:
                return cur is None
            if "is_not_empty" in cond:
                return cur is not None
            raise ValueError("unsupported filter operator")
        if ptype == "multi_select":
            cur = self._prop_multi(page, prop_name)
            if "contains" in cond:
                if not isinstance(cond["contains"], str):
                    raise ValueError("contains requires a string")
                return cond["contains"] in cur
            if "does_not_contain" in cond:
                if not isinstance(cond["does_not_contain"], str):
                    raise ValueError("does_not_contain requires a string")
                return cond["does_not_contain"] not in cur
            if "is_empty" in cond:
                return len(cur) == 0
            if "is_not_empty" in cond:
                return len(cur) > 0
            raise ValueError("unsupported filter operator")
        if ptype == "number":
            cur = self._prop_number(page, prop_name)
            for op in ("equals", "greater_than", "less_than", "greater_than_or_equal_to", "less_than_or_equal_to"):
                if op in cond and (isinstance(cond[op], bool) or not isinstance(cond[op], (int, float))):
                    raise ValueError("number filter values must be numeric")
            if "equals" in cond:
                return cur == cond["equals"]
            if "greater_than" in cond:
                return cur is not None and cur > cond["greater_than"]
            if "less_than" in cond:
                return cur is not None and cur < cond["less_than"]
            if "greater_than_or_equal_to" in cond:
                return cur is not None and cur >= cond["greater_than_or_equal_to"]
            if "less_than_or_equal_to" in cond:
                return cur is not None and cur <= cond["less_than_or_equal_to"]
            if "is_empty" in cond:
                return cur is None
            if "is_not_empty" in cond:
                return cur is not None
            raise ValueError("unsupported filter operator")
        if ptype == "date":
            cur = self._prop_date(page, prop_name)
            for op in ("equals", "on_or_before", "on_or_after"):
                if op in cond and not isinstance(cond[op], str):
                    raise ValueError("date filter values must be strings")
            if "equals" in cond:
                return cur == cond["equals"]
            if "on_or_before" in cond:
                return cur is not None and cur <= cond["on_or_before"]
            if "on_or_after" in cond:
                return cur is not None and cur >= cond["on_or_after"]
            if "is_empty" in cond:
                return cur is None
            if "is_not_empty" in cond:
                return cur is not None
            raise ValueError("unsupported filter operator")
        if ptype == "checkbox":
            if "equals" in cond:
                if not isinstance(cond["equals"], bool):
                    raise ValueError("equals requires a boolean")
                return self._prop_checkbox(page, prop_name) == cond["equals"]
            raise ValueError("unsupported filter operator")
        if ptype == "relation":
            cur = self._prop_relation(page, prop_name)
            if "contains" in cond:
                if not isinstance(cond["contains"], str):
                    raise ValueError("contains requires a string")
                return cond["contains"] in cur
            if "is_empty" in cond:
                return len(cur) == 0
            if "is_not_empty" in cond:
                return len(cur) > 0
            raise ValueError("unsupported filter operator")
        raise ValueError("unsupported filter type")

    def _sort_key(self, page: NotionPage, sort: dict, db: NotionDatabase):
        if not isinstance(sort, dict):
            raise ValueError("sort must be an object")
        prop_name = sort.get("property")
        direction = sort.get("direction", "ascending")
        if not isinstance(prop_name, str) or prop_name not in db.properties:
            raise ValueError("sort references an unknown property")
        if direction not in ("ascending", "descending"):
            raise ValueError("sort direction must be ascending or descending")
        prop = page.properties.get(prop_name)
        if prop is None:
            return ""
        ptype = prop.type
        if ptype in ("title", "rich_text", "url"):
            return self._prop_text(page, prop_name).lower()
        if ptype in ("select", "status"):
            return self._prop_select(page, prop_name) or ""
        if ptype == "multi_select":
            return "|".join(sorted(self._prop_multi(page, prop_name)))
        if ptype == "number":
            val = self._prop_number(page, prop_name)
            return val if val is not None else float("-inf")
        if ptype == "date":
            return self._prop_date(page, prop_name) or ""
        if ptype == "checkbox":
            return self._prop_checkbox(page, prop_name)
        if ptype == "relation":
            return "|".join(sorted(self._prop_relation(page, prop_name)))
        if ptype in ("created_time", "last_edited_time"):
            return prop.created_time or prop.last_edited_time or ""
        return ""

    @tool
    def notion_create_page(self, parent_type: str, parent_id: str, properties: dict, children: list = None) -> dict:
        """Create a Notion page in a database or under a page.

        Args:
            parent_type: database_id or page_id.
            parent_id: Database ID or parent page ID.
            properties: Property values shaped for the schema.
            children: Initial block children, max 100.

        Returns:
            The created NotionPage with id and url.
        """
        if children is None:
            children = []
        if parent_type not in ("database_id", "page_id"):
            return {"object": "error", "status": 400, "code": "validation_error", "message": "Invalid parent_type"}
        if not isinstance(parent_id, str) or not parent_id:
            return {"object": "error", "status": 404, "code": "object_not_found", "message": "Parent not found"}
        if not isinstance(properties, dict):
            return {"object": "error", "status": 400, "code": "validation_error", "message": "Invalid properties"}
        if not isinstance(children, list):
            return {"object": "error", "status": 400, "code": "validation_error", "message": "Invalid children"}
        if len(children) > 100:
            return {"object": "error", "status": 400, "code": "validation_error", "message": "Too many children"}
        db = None
        if parent_type == "database_id":
            db = self.config.notion_databases.get(parent_id)
            if db is None:
                return {"object": "error", "status": 404, "code": "object_not_found", "message": "Parent database not found"}
            try:
                parsed = self._validate_properties_for_db(db, properties, require_title=True)
            except ValueError as exc:
                return {"object": "error", "status": 400, "code": "validation_error", "message": "Invalid properties: %s" % exc}
            parent = NotionParent(type="database_id", database_id=parent_id)
        else:
            parent_page = self.config.notion_pages.get(parent_id)
            if parent_page is None or parent_page.archived:
                return {"object": "error", "status": 404, "code": "object_not_found", "message": "Parent page not found"}
            if "title" not in properties:
                return {"object": "error", "status": 400, "code": "validation_error",
                        "message": "A page under a page requires a title property"}
            if set(properties.keys()) != {"title"}:
                return {"object": "error", "status": 400, "code": "validation_error",
                        "message": "A page under a page only accepts a title property"}
            try:
                title_rich = self._parse_rich_text_array(properties["title"].get("title") if isinstance(properties["title"], dict) else properties["title"])
            except ValueError as exc:
                return {"object": "error", "status": 400, "code": "validation_error", "message": "Invalid properties: %s" % exc}
            if not title_rich or not self._has_title_text(title_rich):
                return {"object": "error", "status": 400, "code": "validation_error", "message": "Page title is required"}
            parsed = {"title": NotionPropertyValue(id="title", type="title", title=title_rich)}
            parent = NotionParent(type="page_id", page_id=parent_id)
        try:
            specs = [self._validate_block_spec(c) for c in children]
        except ValueError as exc:
            return {"object": "error", "status": 400, "code": "validation_error", "message": "Invalid children: %s" % exc}
        try:
            self._apply_creation_lifecycle(db, parsed)
        except ValueError as exc:
            return {"object": "error", "status": 400, "code": "validation_error", "message": "Invalid properties: %s" % exc}
        if db is not None and db.id == DB_RESUME_DRAFTS:
            version = self._prop_number_from_props(parsed, "Version")
            if version is not None:
                if version < 1 or version != int(version):
                    return {"object": "error", "status": 400, "code": "validation_error",
                            "message": "Invalid properties: ResumeDraft version must be a positive integer"}
                if version > 1 and not specs:
                    return {"object": "error", "status": 400, "code": "validation_error",
                            "message": "Invalid properties: ResumeDraft version 2+ must copy content blocks from the current draft"}
        now = self._now()
        pid = "page-%d" % self._next_id()
        title_text = self._page_title_from_props(parsed)
        page = NotionPage(
            id=pid,
            created_time=now,
            last_edited_time=now,
            created_by=NotionUser(id="user-kevin", name="Kevin L"),
            last_edited_by=NotionUser(id="user-kevin", name="Kevin L"),
            cover=None,
            icon=None,
            parent=parent,
            archived=False,
            properties=parsed,
            url="https://www.notion.so/%s-%s" % (title_text, pid),
        )
        self.config.notion_pages[pid] = page
        if specs:
            blocks = [self._make_block(btype, "block-%d" % self._next_id(), kwargs) for (btype, kwargs) in specs]
            self.config.notion_blocks[pid] = blocks
        self._advance_time()
        return self._page_to_dict(page)

    @tool
    def notion_update_page(self, page_id: str, properties: dict = None, archived: bool = None) -> dict:
        """Update a Notion page's properties or archive/restore it.

        Args:
            page_id: Page ID.
            properties: Property values to update; optional.
            archived: When true, archive; when false, restore.

        Returns:
            The updated NotionPage.
        """
        if not isinstance(page_id, str) or not page_id:
            return {"object": "error", "status": 404, "code": "object_not_found", "message": "Page not found"}
        page = self.config.notion_pages.get(page_id)
        if page is None:
            return {"object": "error", "status": 404, "code": "object_not_found", "message": "Page not found"}
        if properties is None and archived is None:
            return {"object": "error", "status": 400, "code": "validation_error", "message": "No updates provided"}
        if properties is not None and not isinstance(properties, dict):
            return {"object": "error", "status": 400, "code": "validation_error", "message": "Invalid properties"}
        if archived is not None and not isinstance(archived, bool):
            return {"object": "error", "status": 400, "code": "validation_error", "message": "Invalid archived"}
        db = None
        if page.parent.type == "database_id":
            db = self.config.notion_databases.get(page.parent.database_id)
        updates = {}
        if properties:
            try:
                if db is None:
                    for name, raw in properties.items():
                        if name not in ("title", "Name"):
                            raise ValueError("unknown property '%s' for page under a page" % name)
                        title_rich = self._parse_rich_text_array(raw.get("title") if isinstance(raw, dict) else raw)
                        if not title_rich or not self._has_title_text(title_rich):
                            raise ValueError("page title cannot be empty")
                        updates["title"] = NotionPropertyValue(id="title", type="title", title=title_rich)
                else:
                    for name, raw in properties.items():
                        if not isinstance(name, str):
                            raise ValueError("property name must be a string")
                        schema = db.properties.get(name)
                        if schema is None:
                            raise ValueError("unknown property '%s'" % name)
                        updates[name] = self._parse_property_value(name, schema, raw)
            except ValueError as exc:
                return {"object": "error", "status": 400, "code": "validation_error", "message": "Invalid properties: %s" % exc}
        new_props = dict(page.properties)
        for name, val in updates.items():
            new_props[name] = val
        try:
            self._apply_update_lifecycle(db, page, updates, new_props)
        except ValueError as exc:
            return {"object": "error", "status": 400, "code": "validation_error", "message": "Invalid update: %s" % exc}
        now = self._now()
        page.properties = new_props
        if archived is not None:
            page.archived = bool(archived)
        page.last_edited_time = now
        self._advance_time()
        return self._page_to_dict(page)

    @tool
    def notion_get_page(self, page_id: str) -> dict:
        """Get a Notion page by id.

        Args:
            page_id: Page ID.

        Returns:
            The NotionPage with current properties.
        """
        if not isinstance(page_id, str) or not page_id:
            return {"object": "error", "status": 404, "code": "object_not_found", "message": "Page not found"}
        page = self.config.notion_pages.get(page_id)
        if page is None or page.archived:
            return {"object": "error", "status": 404, "code": "object_not_found", "message": "Page not found"}
        return self._page_to_dict(page)

    @tool
    def notion_get_block_children(self, block_id: str, start_cursor: str = None) -> dict:
        """Read the children blocks of a page or block.

        Args:
            block_id: Page ID or block ID whose children to read.
            start_cursor: Pagination cursor from a previous response.

        Returns:
            A Notion list response with block children.
        """
        if not isinstance(block_id, str) or not block_id:
            return {"object": "error", "status": 404, "code": "object_not_found", "message": "Block not found"}
        blocks = self.config.notion_blocks.get(block_id)
        if blocks is None:
            return {"object": "error", "status": 404, "code": "object_not_found", "message": "Block not found"}
        try:
            offset = int(start_cursor) if start_cursor is not None else 0
        except (TypeError, ValueError):
            return {"object": "error", "status": 400, "code": "validation_error", "message": "Invalid cursor"}
        if offset < 0:
            return {"object": "error", "status": 400, "code": "validation_error", "message": "Invalid cursor"}
        results = [self._block_to_dict(b) for b in blocks[offset:offset + 100]]
        has_more = offset + 100 < len(blocks)
        next_cursor = str(offset + 100) if has_more else None
        return {"object": "list", "results": results, "has_more": has_more, "next_cursor": next_cursor}

    @tool
    def notion_append_block_children(self, block_id: str, children: list) -> dict:
        """Append block children to a page or block.

        Args:
            block_id: Page ID or block ID that receives the new children.
            children: Notion block objects to append, max 100.

        Returns:
            A Notion list response with the created blocks.
        """
        if not isinstance(block_id, str) or not block_id:
            return {"object": "error", "status": 404, "code": "object_not_found", "message": "Block not found"}
        if not isinstance(children, list):
            return {"object": "error", "status": 400, "code": "validation_error", "message": "Invalid block payload"}
        if len(children) > 100:
            return {"object": "error", "status": 400, "code": "validation_error", "message": "Invalid block payload or too many children"}
        exists = block_id in self.config.notion_pages or self._block_exists(block_id)
        if not exists:
            return {"object": "error", "status": 404, "code": "object_not_found", "message": "Block not found"}
        try:
            specs = [self._validate_block_spec(c) for c in children]
        except ValueError as exc:
            return {"object": "error", "status": 400, "code": "validation_error", "message": "Invalid block payload: %s" % exc}
        blocks = [self._make_block(btype, "block-%d" % self._next_id(), kwargs) for (btype, kwargs) in specs]
        current = self.config.notion_blocks.get(block_id, [])
        current.extend(blocks)
        self.config.notion_blocks[block_id] = current
        self._mark_has_children(block_id)
        self._advance_time()
        return {"object": "list", "results": [self._block_to_dict(b) for b in blocks], "has_more": False, "next_cursor": None}

    @tool
    def github_create_repo(self, name: str, description: str = "", private: bool = False, auto_init: bool = True) -> dict:
        """Create a GitHub repository for the authenticated user.

        Args:
            name: Lowercase repository name.
            description: Repository description.
            private: Repository visibility.
            auto_init: Create with an initial commit and default branch.

        Returns:
            The created GitHubRepository.
        """
        if not isinstance(name, str) or not re.fullmatch(r"[a-z0-9._-]+", name) or len(name) > 100:
            return {"message": "Validation Failed", "errors": [{"resource": "Repository", "field": "name", "code": "invalid"}]}
        if name.startswith(".") or name.endswith(".") or ".." in name or name.endswith(".git"):
            return {"message": "Validation Failed", "errors": [{"resource": "Repository", "field": "name", "code": "invalid"}]}
        if name in self.config.github_repos:
            return {"message": "Validation Failed", "errors": [{"resource": "Repository", "field": "name", "code": "already_exists"}]}
        if not isinstance(description, str):
            return {"message": "Validation Failed", "errors": [{"resource": "Repository", "field": "description", "code": "invalid"}]}
        if not isinstance(private, bool):
            return {"message": "Validation Failed", "errors": [{"resource": "Repository", "field": "private", "code": "invalid"}]}
        if not isinstance(auto_init, bool):
            return {"message": "Validation Failed", "errors": [{"resource": "Repository", "field": "auto_init", "code": "invalid"}]}
        owner = self.config.github_owner
        default_branch = "main" if auto_init else ""
        repo_obj = GitHubRepository(
            name=name,
            full_name="%s/%s" % (owner, name),
            owner=GitHubOwner(login=owner),
            private=bool(private),
            description=description or "",
            default_branch=default_branch,
            html_url="https://github.com/%s/%s" % (owner, name),
            clone_url="https://github.com/%s/%s.git" % (owner, name),
        )
        self.config.github_repos[name] = repo_obj
        self._advance_time()
        return self._repo_to_dict(repo_obj)

    @tool
    def github_create_or_update_file(self, repo: str, path: str, content: str, message: str, sha: str = None) -> dict:
        """Create or update a file in a GitHub repository.

        Args:
            repo: Repository in owner/name form.
            path: File path in the repo.
            content: Plain-text file content.
            message: Commit message.
            sha: Current file SHA, required when updating an existing file.

        Returns:
            The created/updated GitHubFile.
        """
        name = self._parse_repo(repo)
        repo_obj = self.config.github_repos.get(name) if name else None
        if repo_obj is None:
            return {"message": "Not Found", "documentation_url": "https://docs.github.com/rest"}
        if not repo_obj.default_branch:
            return {"message": "Validation Failed", "errors": [{"resource": "Repository", "field": "default_branch", "code": "invalid"}]}
        if not isinstance(path, str) or not path:
            return {"message": "Validation Failed", "errors": [{"resource": "File", "field": "path", "code": "invalid"}]}
        if not isinstance(content, str):
            return {"message": "Validation Failed", "errors": [{"resource": "File", "field": "content", "code": "invalid"}]}
        if not isinstance(message, str) or not message:
            return {"message": "Validation Failed", "errors": [{"resource": "File", "field": "message", "code": "invalid"}]}
        current = self.config.github_files.get(name, {}).get(path)
        if sha is None:
            if current is not None:
                return {"message": "Validation Failed", "errors": [{"resource": "File", "field": "path", "code": "already_exists"}]}
        else:
            if current is None:
                return {"message": "Not Found", "documentation_url": "https://docs.github.com/rest"}
            if current.sha != sha:
                return {"message": "Sha does not match current file content"}
        branch = repo_obj.default_branch or "main"
        new_sha = hashlib.sha1(("%s/%s\0%s" % (name, path, content)).encode("utf-8")).hexdigest()
        file_obj = GitHubFile(
            path=path,
            sha=new_sha,
            size=len(content.encode("utf-8")),
            html_url="https://github.com/%s/%s/blob/%s/%s" % (self.config.github_owner, name, branch, path),
            download_url="https://raw.githubusercontent.com/%s/%s/%s/%s" % (self.config.github_owner, name, branch, path),
            content=base64.b64encode(content.encode("utf-8")).decode("utf-8"),
        )
        self.config.github_files.setdefault(name, {})[path] = file_obj
        self._advance_time()
        return self._file_to_dict(file_obj)

    @tool
    def github_enable_pages(self, repo: str, source_branch: str = "main", source_path: str = "/") -> dict:
        """Enable GitHub Pages for a repository.

        Args:
            repo: Repository in owner/name form.
            source_branch: Branch used as Pages source.
            source_path: Path in the branch used as Pages source.

        Returns:
            The GitHubPagesConfig (status may be building).
        """
        name = self._parse_repo(repo)
        repo_obj = self.config.github_repos.get(name) if name else None
        if repo_obj is None:
            return {"message": "Not Found", "documentation_url": "https://docs.github.com/rest"}
        if name in self.config.github_pages:
            return {"message": "Pages already enabled"}
        if not source_branch or not repo_obj.default_branch or source_branch != repo_obj.default_branch:
            return {"message": "Validation Failed", "errors": [{"resource": "Pages", "field": "source", "code": "invalid"}]}
        if not isinstance(source_path, str):
            return {"message": "Validation Failed", "errors": [{"resource": "Pages", "field": "source", "code": "invalid"}]}
        if source_path and not source_path.startswith("/"):
            return {"message": "Validation Failed", "errors": [{"resource": "Pages", "field": "source", "code": "invalid"}]}
        cfg = GitHubPagesConfig(
            html_url="https://%s.github.io/%s/" % (self.config.github_owner, name),
            status="building",
            cname=None,
            source=GitHubPagesSource(branch=source_branch, path=source_path or "/"),
            custom_404=False,
            build_type="legacy",
        )
        self.config.github_pages[name] = cfg
        self._advance_time()
        return self._pages_to_dict(cfg)

    @tool
    def github_get_pages(self, repo: str) -> dict:
        """Get the GitHub Pages configuration and build status.

        Args:
            repo: Repository in owner/name form.

        Returns:
            The GitHubPagesConfig with html_url and status.
        """
        name = self._parse_repo(repo)
        repo_obj = self.config.github_repos.get(name) if name else None
        if repo_obj is None:
            return {"message": "Not Found", "documentation_url": "https://docs.github.com/rest"}
        cfg = self.config.github_pages.get(name)
        if cfg is None:
            return {"message": "Not Found", "documentation_url": "https://docs.github.com/rest"}
        if cfg.status == "building":
            cfg.status = "built"
            self.config.github_pages[name] = cfg
            self._advance_time()
        return self._pages_to_dict(cfg)


TOOL_CLASS = JobResearchWorkspace
