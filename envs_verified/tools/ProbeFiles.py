"""ProbeFiles: the audit-evidence attachment repository of the City of Larkspur
Office of Internal Audit.

The records custodian resolves an exact nested folder pointer supplied by the
Reimbursement Review Committee minutes, opens the exact packet title inside that
folder, inspects the immutable version history (CURRENT versus SUPERSEDED) and
releases the printed text of one exact discovered version.  The tree, the packet
family and both renditions are immutable for this audit: every tool here is a
pure read.
"""

from __future__ import annotations

import hashlib
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, Field, model_validator

from src.utils.decorator import tool

DENVER_OFFSET = timezone(timedelta(hours=-6))


# ---------------------------------------------------------------------------
# small pure helpers
# ---------------------------------------------------------------------------
def _sections_bytes(sections: List["ContentSection"]) -> bytes:
    """Canonical UTF-8 rendering of an ordered list of content sections."""
    chunks: List[str] = []
    for section in sections:
        chunks.append(section.heading)
        chunks.extend(section.lines)
    return "\n".join(chunks).encode("utf-8")


def _digest(sections: List["ContentSection"]) -> str:
    return hashlib.sha256(_sections_bytes(sections)).hexdigest()


def _display_ts(value: Optional[str]) -> Optional[str]:
    """Render a stored instant as RFC 3339 with the -06:00 (MDT) display offset."""
    if not value:
        return value
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return value
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(DENVER_OFFSET).isoformat()


def _error(code: str, message: str, field: str) -> dict:
    return {"error": {"code": code, "message": message, "field": field}}


# ---------------------------------------------------------------------------
# models
# ---------------------------------------------------------------------------
class ContentSection(BaseModel):
    """One rendered block of a filed rendition (a heading plus printed lines)."""

    heading: str = Field(description="Section heading exactly as printed in the packet.")
    lines: List[str] = Field(default_factory=list, description="Ordered printed lines of the block.")


class EvidenceFolder(BaseModel):
    """One node of the immutable Larkspur audit-evidence tree."""

    folder_ref: str = Field(description="Opaque stable folder identifier returned by navigate_folder.")
    name: str = Field(description="Exact case-sensitive path segment of this folder.")
    parent_ref: Optional[str] = Field(default=None, description="Parent folder reference; null for the root.")
    path: List[str] = Field(description="Ordered canonical segment list from root 'Audit Evidence' to this folder.")
    depth: int = Field(ge=1, le=8, description="Number of segments in path, 1 to 8.")
    classification_code: Literal["INTERNAL_AUDIT_EVIDENCE", "PUBLIC_AGENDA"] = Field(
        default="INTERNAL_AUDIT_EVIDENCE", description="Record classification of the folder node."
    )
    created_at: str = Field(description="RFC 3339 timestamp with -06:00 offset recording folder creation.")
    subfolder_count: int = Field(default=0, ge=0, description="Immediate child folder count (non-enumerating).")
    attachment_count: int = Field(default=0, ge=0, description="Attachment families filed directly in the folder.")


class EvidenceAttachment(BaseModel):
    """A document family such as the Spring Conference Exception Packet."""

    attachment_ref: str = Field(description="Opaque family identifier returned by open_attachment.")
    title: str = Field(description="Exact case-sensitive packet title, unique inside its folder.")
    folder_ref: str = Field(description="Folder holding this family.")
    record_type: Literal["TRAVEL_EXCEPTION_PACKET", "EXPENSE_SUMMARY"] = Field(
        description="Family record type."
    )
    classification_code: Literal["INTERNAL_AUDIT_EVIDENCE"] = Field(
        default="INTERNAL_AUDIT_EVIDENCE", description="Record classification of the family."
    )
    retention_code: str = Field(default="LG_AUDIT_WORKING_PAPERS", description="Retention schedule code.")
    created_at: str = Field(description="RFC 3339 timestamp with -06:00 offset when the family was filed.")
    current_version_ref: str = Field(description="Version reference of the single CURRENT rendition.")
    version_count: int = Field(default=1, ge=1, description="Number of immutable renditions in the family.")


class AttachmentVersion(BaseModel):
    """One immutable rendition of an attachment family."""

    version_ref: str = Field(description="Opaque immutable rendition identifier discovered from history.")
    attachment_ref: str = Field(description="Family to which this rendition belongs.")
    version_number: int = Field(ge=1, description="Monotonic rendition number starting at 1.")
    state: Literal["CURRENT", "SUPERSEDED"] = Field(description="CURRENT or SUPERSEDED; one CURRENT per family.")
    created_at: str = Field(description="RFC 3339 timestamp with -06:00 offset when the rendition was filed.")
    prepared_by_role: str = Field(description="Business role that filed the rendition.")
    supersedes_version_ref: Optional[str] = Field(default=None, description="Rendition this one replaced.")
    superseded_by_version_ref: Optional[str] = Field(default=None, description="Rendition that replaced this one.")
    superseded_at: Optional[str] = Field(default=None, description="When this rendition was superseded.")
    change_reason_code: Optional[
        Literal["TRAVELLER_IDENTIFICATION_CORRECTION", "SUPPORTING_VOUCHER_LIST_CORRECTION", "PAGE_REPLACED"]
    ] = Field(default=None, description="Why this rendition was filed, null on the first rendition.")
    byte_size: int = Field(default=0, ge=0, description="UTF-8 byte length of the rendered sections.")
    sha256: str = Field(default="", description="Lowercase SHA-256 digest of the rendered sections.")
    sections: List[ContentSection] = Field(default_factory=list, description="Ordered printed blocks of this rendition.")

    @model_validator(mode="after")
    def _stamp_digest(self) -> "AttachmentVersion":
        payload = _sections_bytes(self.sections)
        self.byte_size = len(payload)
        self.sha256 = hashlib.sha256(payload).hexdigest()
        return self


# ---------------------------------------------------------------------------
# opening fixtures - immutable evidence tree dated before the opening instant
# ---------------------------------------------------------------------------
def _folder(ref, name, parent, path, depth, created, sub, att):
    return EvidenceFolder(
        folder_ref=ref,
        name=name,
        parent_ref=parent,
        path=path,
        depth=depth,
        classification_code="INTERNAL_AUDIT_EVIDENCE",
        created_at=created,
        subfolder_count=sub,
        attachment_count=att,
    )


def _default_folders() -> Dict[str, EvidenceFolder]:
    rows = [
        _folder("FDR-AUD1", "Audit Evidence", None, ["Audit Evidence"], 1,
                "2024-01-08T09:00:00-06:00", 1, 0),
        _folder("FDR-Y2026", "2026", "FDR-AUD1", ["Audit Evidence", "2026"], 2,
                "2026-01-02T08:30:00-06:00", 2, 0),
        _folder("FDR-MAY26", "May", "FDR-Y2026", ["Audit Evidence", "2026", "May"], 3,
                "2026-05-01T09:10:00-06:00", 1, 0),
        _folder("FDR-RRCMAY", "Reimbursement Review Committee", "FDR-MAY26",
                ["Audit Evidence", "2026", "May", "Reimbursement Review Committee"], 4,
                "2026-05-01T09:12:00-06:00", 1, 0),
        _folder("FDR-5C8M", "2026-05-21", "FDR-RRCMAY",
                ["Audit Evidence", "2026", "May", "Reimbursement Review Committee", "2026-05-21"], 5,
                "2026-05-22T11:05:00-06:00", 0, 1),
        _folder("FDR-JUN26", "June", "FDR-Y2026", ["Audit Evidence", "2026", "June"], 3,
                "2026-06-01T09:05:00-06:00", 1, 0),
        _folder("FDR-RRCJUN", "Reimbursement Review Committee", "FDR-JUN26",
                ["Audit Evidence", "2026", "June", "Reimbursement Review Committee"], 4,
                "2026-06-01T09:07:00-06:00", 1, 0),
        _folder("FDR-6T2Q", "2026-06-18", "FDR-RRCJUN",
                ["Audit Evidence", "2026", "June", "Reimbursement Review Committee", "2026-06-18"], 5,
                "2026-06-19T15:20:00-06:00", 0, 1),
    ]
    return {row.folder_ref: row for row in rows}


def _default_attachments() -> Dict[str, EvidenceAttachment]:
    rows = [
        EvidenceAttachment(
            attachment_ref="ATT-9C4L",
            title="Spring Conference Exception Packet",
            folder_ref="FDR-6T2Q",
            record_type="TRAVEL_EXCEPTION_PACKET",
            retention_code="LG_AUDIT_WORKING_PAPERS",
            created_at="2026-06-23T16:40:00-06:00",
            current_version_ref="VER-2B7N",
            version_count=2,
        ),
        EvidenceAttachment(
            attachment_ref="ATT-4K7D",
            title="Spring Conference Expense Summary",
            folder_ref="FDR-5C8M",
            record_type="EXPENSE_SUMMARY",
            retention_code="LG_AUDIT_WORKING_PAPERS",
            created_at="2026-05-22T11:20:00-06:00",
            current_version_ref="VER-8M1P",
            version_count=1,
        ),
    ]
    return {row.attachment_ref: row for row in rows}


def _packet_heading() -> dict:
    return {
        "heading": "Packet heading",
        "lines": [
            "City of Larkspur - Office of Internal Audit",
            "Spring Conference Exception Packet",
            "Reimbursement Review Committee - June 18, 2026 - Item 4",
        ],
    }


def _default_versions() -> Dict[str, AttachmentVersion]:
    v1_sections = [
        _packet_heading(),
        {
            "heading": "Traveller identification",
            "lines": [
                "Name: Jordyn Alvarez",
                "Department: Parks & Recreation",
                "Staff ID: EMP-10519",
                "Travel dates: 2026-06-09 to 2026-06-12",
            ],
        },
        {
            "heading": "Supporting voucher",
            "lines": ["Voucher reference: TRV-2026-05-0148", "Expense category: LODGING"],
        },
        {
            "heading": "Preparer and approval",
            "lines": ["Prepared by: Committee Secretary", "Approved by: RRC Chair, 2026-06-23"],
        },
    ]
    v2_sections = [
        _packet_heading(),
        {
            "heading": "Traveller identification",
            "lines": [
                "Name: Jordan A. Alvarez",
                "Department: Public Works Fleet Services",
                "Staff ID: EMP-10472",
                "Travel dates: 2026-05-19 to 2026-05-22",
            ],
        },
        {
            "heading": "Supporting voucher",
            "lines": ["Voucher reference: TRV-2026-05-0187", "Expense category: LODGING"],
        },
        {
            "heading": "Preparer and approval",
            "lines": ["Prepared by: Committee Secretary", "Approved by: RRC Chair, 2026-06-30"],
        },
    ]
    summary_sections = [
        {
            "heading": "Summary heading",
            "lines": [
                "City of Larkspur - Office of Internal Audit",
                "Spring Conference Expense Summary",
                "Reimbursement Review Committee - May 21, 2026 - Item 2",
            ],
        },
        {
            "heading": "Summary scope",
            "lines": [
                "Scope: April 2026 departmental training expenses reimbursed to Public Works",
                "No exception items recorded in this summary",
            ],
        },
        {
            "heading": "Preparer and approval",
            "lines": ["Prepared by: Committee Secretary", "Approved by: RRC Chair, 2026-05-22"],
        },
    ]
    rows = [
        AttachmentVersion(
            version_ref="VER-1A3F",
            attachment_ref="ATT-9C4L",
            version_number=1,
            state="SUPERSEDED",
            created_at="2026-06-23T16:40:00-06:00",
            prepared_by_role="COMMITTEE_SECRETARY",
            supersedes_version_ref=None,
            superseded_by_version_ref="VER-2B7N",
            superseded_at="2026-06-30T09:15:00-06:00",
            change_reason_code=None,
            sections=v1_sections,
        ),
        AttachmentVersion(
            version_ref="VER-2B7N",
            attachment_ref="ATT-9C4L",
            version_number=2,
            state="CURRENT",
            created_at="2026-06-30T09:15:00-06:00",
            prepared_by_role="COMMITTEE_SECRETARY",
            supersedes_version_ref="VER-1A3F",
            superseded_by_version_ref=None,
            superseded_at=None,
            change_reason_code="TRAVELLER_IDENTIFICATION_CORRECTION",
            sections=v2_sections,
        ),
        AttachmentVersion(
            version_ref="VER-8M1P",
            attachment_ref="ATT-4K7D",
            version_number=1,
            state="CURRENT",
            created_at="2026-05-22T11:20:00-06:00",
            prepared_by_role="COMMITTEE_SECRETARY",
            supersedes_version_ref=None,
            superseded_by_version_ref=None,
            superseded_at=None,
            change_reason_code=None,
            sections=summary_sections,
        ),
    ]
    return {row.version_ref: row for row in rows}


AUTHORING_POLICY = {
    "seed": ["/folders", "/attachments", "/versions"],
    "advance": [],
    "protected": [],
    "collections": {},
}


# ---------------------------------------------------------------------------
# authoring invariants (Seed / Advance)
# ---------------------------------------------------------------------------
def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Validate tree links, version history integrity and immutable filed history."""
    if not isinstance(after, dict):
        raise ValueError("authoring payload must be an object with folders, attachments and versions")

    folders = after.get("folders") or {}
    attachments = after.get("attachments") or {}
    versions = after.get("versions") or {}
    prev_folders = before.get("folders") or {}
    prev_attachments = before.get("attachments") or {}
    prev_versions = before.get("versions") or {}

    paths: Dict[tuple, str] = {}
    children: Dict[tuple, str] = {}
    for ref, folder in folders.items():
        path = list(folder.get("path") or [])
        name = folder.get("name")
        parent = folder.get("parent_ref")
        if not 1 <= len(path) <= 8 or folder.get("depth") != len(path):
            raise ValueError(
                f"folder {ref} field depth must equal its path length between 1 and 8 for path {path}"
            )
        if not path or path[-1] != name:
            raise ValueError(f"folder {ref} field name must equal the last path segment of {path}")
        key = tuple(path)
        if key in paths:
            raise ValueError(f"folder {ref} field path duplicates the path of folder {paths[key]}")
        paths[key] = ref
        if len(path) == 1:
            if parent is not None:
                raise ValueError(f"folder {ref} field parent_ref must be null for the root folder")
        else:
            if parent not in folders:
                raise ValueError(
                    f"folder {ref} field parent_ref {parent!r} must be an existing folder reference"
                )
            if list(folders[parent].get("path") or []) != path[:-1]:
                raise ValueError(
                    f"folder {ref} field path {path} must extend parent {parent} path "
                    f"{folders[parent].get('path')}"
                )
        child_key = (parent, name)
        if child_key in children:
            raise ValueError(
                f"folder {ref} field name {name!r} duplicates folder {children[child_key]} "
                f"under parent {parent!r}; sibling names must be unique"
            )
        children[child_key] = ref

    titles: Dict[tuple, str] = {}
    for ref, attachment in attachments.items():
        folder_ref = attachment.get("folder_ref")
        if folder_ref not in folders:
            raise ValueError(
                f"attachment {ref} field folder_ref {folder_ref!r} must be an existing folder reference"
            )
        title_key = (folder_ref, attachment.get("title"))
        if title_key in titles:
            raise ValueError(
                f"attachment {ref} field title duplicates {titles[title_key]} in folder {folder_ref}; "
                "titles must be unique inside a folder"
            )
        titles[title_key] = ref

    numbers: Dict[tuple, str] = {}
    per_family: Dict[str, List[dict]] = {}
    for ref, version in versions.items():
        aid = version.get("attachment_ref")
        if aid not in attachments:
            raise ValueError(f"version {ref} field attachment_ref {aid!r} must be an existing attachment family")
        number_key = (aid, version.get("version_number"))
        if number_key in numbers:
            raise ValueError(
                f"version {ref} field version_number duplicates {numbers[number_key]} in family {aid}"
            )
        numbers[number_key] = ref
        per_family.setdefault(aid, []).append(version)
        nxt = version.get("superseded_by_version_ref")
        prev = version.get("supersedes_version_ref")
        if nxt is not None:
            if versions.get(nxt, {}).get("attachment_ref") != aid:
                raise ValueError(
                    f"version {ref} field superseded_by_version_ref {nxt!r} must be a version of family {aid}"
                )
        if prev is not None:
            if versions.get(prev, {}).get("attachment_ref") != aid:
                raise ValueError(
                    f"version {ref} field supersedes_version_ref {prev!r} must be a version of family {aid}"
                )
        if version.get("state") == "CURRENT":
            if nxt is not None or version.get("superseded_at") is not None:
                raise ValueError(
                    f"version {ref} field state CURRENT requires null superseded_by_version_ref and superseded_at"
                )
        elif nxt is None or version.get("superseded_at") is None:
            raise ValueError(
                f"version {ref} field state SUPERSEDED requires superseded_by_version_ref and superseded_at"
            )

    for aid, rows in per_family.items():
        current = [v for v in rows if v.get("state") == "CURRENT"]
        if len(current) != 1:
            raise ValueError(
                f"attachment {aid} field current_version_ref requires exactly one CURRENT version, found {len(current)}"
            )
        attachment = attachments[aid]
        if attachment.get("current_version_ref") not in versions or \
                versions[attachment["current_version_ref"]].get("state") != "CURRENT" or \
                versions[attachment["current_version_ref"]].get("attachment_ref") != aid:
            raise ValueError(
                f"attachment {aid} field current_version_ref must reference its CURRENT version "
                f"{current[0].get('version_ref')}"
            )
        if attachment.get("version_count") != len(rows):
            raise ValueError(
                f"attachment {aid} field version_count must equal the {len(rows)} filed versions"
            )

    for ref, version in versions.items():
        prior = prev_versions.get(ref)
        if not prior:
            continue
        if list(prior.get("sections") or []) != list(version.get("sections") or []):
            raise ValueError(
                f"version {ref} field sections is filed history and cannot be edited; file a new rendition instead"
            )
        for field in ("attachment_ref", "version_number", "version_ref", "created_at"):
            if prior.get(field) != version.get(field):
                raise ValueError(f"version {ref} field {field} is immutable once filed")

    for ref, attachment in attachments.items():
        prior = prev_attachments.get(ref)
        if not prior:
            continue
        for field in ("folder_ref", "title", "attachment_ref", "created_at"):
            if prior.get(field) != attachment.get(field):
                raise ValueError(f"attachment {ref} field {field} is immutable once filed")

    for ref, folder in folders.items():
        prior = prev_folders.get(ref)
        if not prior:
            continue
        for field in ("path", "name", "parent_ref", "folder_ref"):
            if prior.get(field) != folder.get(field):
                raise ValueError(f"folder {ref} field {field} is immutable once filed")


# ---------------------------------------------------------------------------
# main state
# ---------------------------------------------------------------------------
class MainModel(BaseModel):
    """Complete ProbeFiles state: the evidence tree, families and renditions."""

    current_time: str = Field(
        default="2026-07-20T14:00:00+00:00",
        description="Current instant in state; tools read it and never advance it.",
    )
    folders: Dict[str, EvidenceFolder] = Field(default_factory=_default_folders)
    attachments: Dict[str, EvidenceAttachment] = Field(default_factory=_default_attachments)
    versions: Dict[str, AttachmentVersion] = Field(default_factory=_default_versions)


DATABASE_SCHEMA = [EvidenceFolder, EvidenceAttachment, AttachmentVersion, MainModel]


# ---------------------------------------------------------------------------
# environment
# ---------------------------------------------------------------------------
class ProbeFiles:
    """Audit-evidence attachment repository for the Office of Internal Audit.

    Exact-path navigation, exact-title family resolution, immutable version
    history and single-version content release over one read-only evidence tree.
    """

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # -- private helpers ---------------------------------------------------
    def _folder_by_path(self, segments: List[str]) -> Optional[EvidenceFolder]:
        for folder in self.config.folders.values():
            if folder.path == segments:
                return folder
        return None

    def _versions_of(self, attachment_ref: str) -> List[AttachmentVersion]:
        rows = [v for v in self.config.versions.values() if v.attachment_ref == attachment_ref]
        rows.sort(key=lambda v: (-v.version_number, v.version_ref))
        return rows

    def _folder_descriptor(self, folder: EvidenceFolder) -> dict:
        subfolders = sum(1 for f in self.config.folders.values() if f.parent_ref == folder.folder_ref)
        families = sum(1 for a in self.config.attachments.values() if a.folder_ref == folder.folder_ref)
        return {
            "folder_ref": folder.folder_ref,
            "name": folder.name,
            "path": list(folder.path),
            "depth": folder.depth,
            "classification_code": folder.classification_code,
            "created_at": _display_ts(folder.created_at),
            "subfolder_count": subfolders,
            "attachment_count": families,
        }

    def _attachment_descriptor(self, attachment: EvidenceAttachment) -> dict:
        versions = self._versions_of(attachment.attachment_ref)
        current = next((v for v in versions if v.state == "CURRENT"), None)
        return {
            "attachment_ref": attachment.attachment_ref,
            "title": attachment.title,
            "folder_ref": attachment.folder_ref,
            "record_type": attachment.record_type,
            "classification_code": attachment.classification_code,
            "retention_code": attachment.retention_code,
            "created_at": _display_ts(attachment.created_at),
            "current_version_ref": current.version_ref if current else attachment.current_version_ref,
            "version_count": len(versions),
        }

    def _version_descriptor(self, version: AttachmentVersion) -> dict:
        return {
            "version_ref": version.version_ref,
            "attachment_ref": version.attachment_ref,
            "version_number": version.version_number,
            "state": version.state,
            "created_at": _display_ts(version.created_at),
            "prepared_by_role": version.prepared_by_role,
            "supersedes_version_ref": version.supersedes_version_ref,
            "superseded_by_version_ref": version.superseded_by_version_ref,
            "superseded_at": _display_ts(version.superseded_at),
            "change_reason_code": version.change_reason_code,
            "byte_size": len(_sections_bytes(version.sections)),
            "sha256": _digest(version.sections),
        }

    # -- public tools ------------------------------------------------------
    @tool
    def navigate_folder(self, path_segments: List[str]) -> dict:
        """Resolve one exact ordered folder path inside the audit-evidence tree.

        Read-only: no folder is created, moved, renamed or deleted. Every segment
        must match a child name exactly and case-sensitively; wildcards, query
        characters, blanks and surrounding whitespace are rejected, and a miss
        names no sibling, near match or corrected segment. The returned folder_ref
        is the first half of the attachment lookup.

        Args:
            path_segments: Ordered exact path rooted at "Audit Evidence", 1 to 8
                segment names, taken from the committee minutes attachment pointer.

        Returns:
            Folder descriptor with folder_ref, canonical path, depth, classification,
            created_at and non-enumerating subfolder_count/attachment_count, or an
            error object with code, message and field.
        """
        if not isinstance(path_segments, list) or not 1 <= len(path_segments) <= 8:
            return _error(
                "invalid_path_segment",
                "path_segments must be an array of 1 to 8 exact folder-name strings.",
                "path_segments",
            )
        for segment in path_segments:
            if not isinstance(segment, str):
                return _error(
                    "invalid_path_segment",
                    "Every path segment must be a string folder name.",
                    "path_segments",
                )
            if not segment or segment.strip() != segment:
                return _error(
                    "invalid_path_segment",
                    "Path segments cannot be blank or carry leading or trailing whitespace.",
                    "path_segments",
                )
            if any(char in segment for char in ("/", "*", "?")):
                return _error(
                    "invalid_path_segment",
                    "Path segments are single exact names: '/', '*' and '?' are not accepted.",
                    "path_segments",
                )
        folder = self._folder_by_path(list(path_segments))
        if folder is None:
            return _error(
                "folder_not_found",
                "No folder matches the exact path segments supplied.",
                "path_segments",
            )
        return self._folder_descriptor(folder)

    @tool
    def open_attachment(self, folder_ref: str, title: str) -> dict:
        """Open one attachment family by exact folder reference and exact title.

        Read-only: families are never created, renamed or deleted. The title is
        matched case-sensitively among the families filed directly in folder_ref,
        so a near title or an unrelated folder returns a neutral miss that names no
        other family. The returned attachment_ref addresses the version history.

        Args:
            folder_ref: Opaque folder reference returned by navigate_folder.
            title: Exact packet title from the minutes attachment pointer; no blank,
                wildcard, prefix or surrounding whitespace.

        Returns:
            Family descriptor with attachment_ref, record_type, classification_code,
            retention_code, created_at, current_version_ref and version_count, or an
            error object with code, message and field.
        """
        if not isinstance(folder_ref, str) or not folder_ref:
            return _error(
                "folder_not_found",
                "folder_ref must be a folder reference returned by navigate_folder.",
                "folder_ref",
            )
        if folder_ref not in self.config.folders:
            return _error(
                "folder_not_found",
                "No folder matches the exact reference supplied.",
                "folder_ref",
            )
        if not isinstance(title, str) or not title or title.strip() != title:
            return _error(
                "invalid_exact_title",
                "title must be a non-blank exact attachment title without surrounding whitespace.",
                "title",
            )
        if any(char in title for char in ("*", "?")):
            return _error(
                "invalid_exact_title",
                "title is an exact attachment title: '*' and '?' are not accepted.",
                "title",
            )
        for attachment in self.config.attachments.values():
            if attachment.folder_ref == folder_ref and attachment.title == title:
                return self._attachment_descriptor(attachment)
        return _error(
            "attachment_not_found",
            "No attachment with that exact title exists in the folder.",
            "title",
        )

    @tool
    def list_attachment_versions(self, attachment_ref: str) -> dict:
        """List the immutable version history of one attachment family.

        Read-only: reading history never alters a version state. Versions are
        returned newest first, each with its CURRENT or SUPERSEDED marker and its
        superseded_by_version_ref, which is the neutral recovery pointer from a
        stale rendition to its successor; no marker carries the corrected business
        values. There is no pagination because a family is bounded.

        Args:
            attachment_ref: Opaque family reference returned by open_attachment.

        Returns:
            Object with attachment_ref, current_version_ref, version_count and a
            versions array of version_ref, version_number, state, timestamps,
            supersedes/superseded_by pointers, change_reason_code, byte_size and
            sha256, or an error object with code, message and field.
        """
        if not isinstance(attachment_ref, str) or not attachment_ref:
            return _error(
                "attachment_not_found",
                "attachment_ref must be a family reference returned by open_attachment.",
                "attachment_ref",
            )
        attachment = self.config.attachments.get(attachment_ref)
        if attachment is None:
            return _error(
                "attachment_not_found",
                "No attachment family matches the exact reference supplied.",
                "attachment_ref",
            )
        versions = self._versions_of(attachment_ref)
        current = next((v for v in versions if v.state == "CURRENT"), None)
        return {
            "attachment_ref": attachment_ref,
            "title": attachment.title,
            "record_type": attachment.record_type,
            "current_version_ref": current.version_ref if current else attachment.current_version_ref,
            "version_count": len(versions),
            "versions": [self._version_descriptor(v) for v in versions],
        }

    @tool
    def release_version_content(self, version_ref: str) -> dict:
        """Release the printed text of exactly one discovered attachment version.

        Read-only: the release is computed from current_time and nothing is
        persisted. Only a version_ref returned by list_attachment_versions is
        accepted; a family reference, a bare version number, a blank or a wildcard
        is refused without naming an alternative. A SUPERSEDED rendition releases
        its own stored text and is never upgraded to the current text. Packet text
        prints the traveller identity, travel dates, voucher reference and expense
        category only - never ledger amounts, posting states, tip text or tip source.

        Args:
            version_ref: Opaque version reference from list_attachment_versions;
                never a title, family reference or version number.

        Returns:
            Object with version_ref, attachment_ref, version_number, state at read
            time, superseded_by_version_ref, released_at, byte_size, sha256 and the
            ordered sections (heading plus printed lines), or an error object with
            code, message and field.
        """
        if not isinstance(version_ref, str) or not version_ref:
            return _error(
                "version_not_found",
                "version_ref must be an exact version reference returned by list_attachment_versions.",
                "version_ref",
            )
        if version_ref.strip() != version_ref or any(char in version_ref for char in ("*", "?")):
            return _error(
                "version_not_found",
                "version_ref must be an exact version reference: wildcards, query characters and surrounding whitespace are not accepted.",
                "version_ref",
            )
        version = self.config.versions.get(version_ref)
        if version is None:
            if version_ref in self.config.attachments or version_ref.isdigit():
                return _error(
                    "exact_version_reference_required",
                    "An exact attachment version reference from list_attachment_versions is required; "
                    "a family reference or a version number cannot address a release.",
                    "version_ref",
                )
            return _error(
                "version_not_found",
                "No attachment version matches the exact reference supplied.",
                "version_ref",
            )
        return {
            "version_ref": version.version_ref,
            "attachment_ref": version.attachment_ref,
            "version_number": version.version_number,
            "state": version.state,
            "superseded_by_version_ref": version.superseded_by_version_ref,
            "released_at": _display_ts(self.config.current_time),
            "byte_size": len(_sections_bytes(version.sections)),
            "sha256": _digest(version.sections),
            "sections": [
                {"heading": section.heading, "lines": list(section.lines)}
                for section in version.sections
            ],
        }


TOOL_CLASS = ProbeFiles
