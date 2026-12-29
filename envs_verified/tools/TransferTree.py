"""TransferTree — HR records console for shared transfer case folders and dated slips."""

from __future__ import annotations

import re
from datetime import date
from typing import Dict, List, Literal

from pydantic import BaseModel, Field

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Static reference data (closed vocabularies / shared opening facts)
# ---------------------------------------------------------------------------

OPENING_TIME = "2026-07-20T14:00:00+00:00"
CASE_REFERENCE = "HR-TRF-26-0716-042"
FOLDER_ID = "TRF-26-0716-042"
ROOT_PATH = "Transfers/2026/HR-TRF-26-0716-042"
CURRENT_SLIP_PATH = ROOT_PATH + "/current/2026-07-16/transfer-slip.txt"
SUPERSEDED_SLIP_PATH = ROOT_PATH + "/superseded/2026-06-18/transfer-slip.txt"

BRANCHES: List[str] = ["current", "superseded"]
DOCUMENT_NAME = "transfer-slip.txt"

_CASE_REFERENCE_RE = re.compile(r"^HR-TRF-(\d{2})-(\d{2})(\d{2})-(\d{3})$")
_FOLDER_ID_RE = re.compile(r"^TRF-(\d{2})-(\d{2})(\d{2})-(\d{3})$")
_PATH_CASE_RE = re.compile(r"^HR-TRF-(\d{2})-(\d{4})-(\d{3})$", re.IGNORECASE)
_YEAR_RE = re.compile(r"^\d{4}$")
_ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

AUTHORING_POLICY = {
    "seed": ["/folders", "/slips"],
    "advance": [],
    "protected": ["/current_time"],
    "collections": {},
}


def _refusal(code: str, message: str, field: str, value: str) -> dict:
    return {"success": False, "error": {"code": code, "message": message, "field": field, "value": value}}


def _valid_embedded_date(year_suffix: str, month_day: str) -> bool:
    try:
        date(2000 + int(year_suffix), int(month_day[:2]), int(month_day[2:]))
    except (TypeError, ValueError):
        return False
    return True


def _valid_iso_date(value: str) -> bool:
    if not isinstance(value, str) or not _ISO_DATE_RE.match(value):
        return False
    try:
        parsed = date.fromisoformat(value)
    except ValueError:
        return False
    return parsed.isoformat() == value


def _slip_body(
    case_reference: str,
    staff_key: str,
    staff_name: str,
    post: str,
    department: str,
    origin_site: str,
    destination_site: str,
    effective_date: str,
    status: str,
    slip_date: str,
) -> str:
    return (
        "TRANSFER SLIP\n"
        f"Case: {case_reference}\n"
        f"Staff key: {staff_key}\n"
        f"Name: {staff_name}\n"
        f"Post: {post}\n"
        f"Department: {department}\n"
        f"Origin: {origin_site}\n"
        f"Destination: {destination_site}\n"
        f"Effective date: {effective_date}\n"
        f"Version: {status} - signed {slip_date}\n"
    )


def _opening_folders() -> Dict[str, "CaseFolder"]:
    return {
        CASE_REFERENCE: CaseFolder(
            folder_id=FOLDER_ID,
            case_reference=CASE_REFERENCE,
            root_path=ROOT_PATH,
            branches=[
                BranchFolder(
                    branch="current",
                    path=ROOT_PATH + "/current",
                    entries=[
                        SlipEntry(
                            entry_path=CURRENT_SLIP_PATH,
                            slip_date="2026-07-16",
                            status="CURRENT",
                        )
                    ],
                ),
                BranchFolder(
                    branch="superseded",
                    path=ROOT_PATH + "/superseded",
                    entries=[
                        SlipEntry(
                            entry_path=SUPERSEDED_SLIP_PATH,
                            slip_date="2026-06-18",
                            status="SUPERSEDED",
                        )
                    ],
                ),
            ],
        )
    }


def _opening_slips() -> Dict[str, "TransferSlipDocument"]:
    return {
        CURRENT_SLIP_PATH: TransferSlipDocument(
            entry_path=CURRENT_SLIP_PATH,
            case_reference=CASE_REFERENCE,
            slip_date="2026-07-16",
            status="CURRENT",
            staff_key="SN-2849176",
            staff_name="Priya Raman",
            post="Senior Physiotherapist",
            department="Physiotherapy",
            origin_site="North Quay",
            destination_site="Elmfield",
            effective_date="2026-08-03",
            body=_slip_body(
                CASE_REFERENCE,
                "SN-2849176",
                "Priya Raman",
                "Senior Physiotherapist",
                "Physiotherapy",
                "North Quay",
                "Elmfield",
                "2026-08-03",
                "CURRENT",
                "2026-07-16",
            ),
        ),
        SUPERSEDED_SLIP_PATH: TransferSlipDocument(
            entry_path=SUPERSEDED_SLIP_PATH,
            case_reference=CASE_REFERENCE,
            slip_date="2026-06-18",
            status="SUPERSEDED",
            staff_key="SN-2849176",
            staff_name="Priya Raman",
            post="Senior Physiotherapist",
            department="Physiotherapy",
            origin_site="North Quay",
            destination_site="Elmfield",
            effective_date="2026-07-20",
            body=_slip_body(
                CASE_REFERENCE,
                "SN-2849176",
                "Priya Raman",
                "Senior Physiotherapist",
                "Physiotherapy",
                "North Quay",
                "Elmfield",
                "2026-07-20",
                "SUPERSEDED",
                "2026-06-18",
            ),
        ),
    }


# ---------------------------------------------------------------------------
# Database schema
# ---------------------------------------------------------------------------


class SlipEntry(BaseModel):
    """One dated slip reference inside a branch folder of the case index."""

    entry_path: str = Field(
        description="Exact case-sensitive document path of the dated slip, "
        "`Transfers/<YYYY>/<case_reference>/<branch>/<slip_date>/transfer-slip.txt`."
    )
    slip_date: str = Field(
        pattern=r"^\d{4}-\d{2}-\d{2}$",
        description="ISO date of the dated slip folder, `YYYY-MM-DD`; not a timestamp.",
    )
    status: Literal["CURRENT", "SUPERSEDED"] = Field(
        description="Authority marker of the version: `CURRENT` is operative, `SUPERSEDED` is retained evidence."
    )


class BranchFolder(BaseModel):
    """A branch of the case folder: `current` holds the operative slip, `superseded` the replaced one."""

    branch: Literal["current", "superseded"] = Field(description="Closed branch name.")
    path: str = Field(description="`Transfers/<YYYY>/<case_reference>/<branch>`.")
    entries: List[SlipEntry] = Field(
        default_factory=list, description="Dated slip entries present under this branch."
    )


class CaseFolder(BaseModel):
    """Case-scoped root folder addressed by the case reference or its folder id."""

    folder_id: str = Field(description="Exact folder identifier `TRF-YY-MMDD-NNN` for this case.")
    case_reference: str = Field(description="Exact case reference `HR-TRF-YY-MMDD-NNN`, the cross-member join key.")
    root_path: str = Field(description="`Transfers/<YYYY>/<case_reference>`; deepest addressable prefix.")
    branches: List[BranchFolder] = Field(
        default_factory=list, description="Branch folders, in the order `current`, `superseded`."
    )


class TransferSlipDocument(BaseModel):
    """Immutable dated transfer slip; the only carrier of the staff key and effective date."""

    entry_path: str = Field(description="Exact case-sensitive document path of this slip.")
    case_reference: str = Field(description="Case the slip belongs to.")
    slip_date: str = Field(
        pattern=r"^\d{4}-\d{2}-\d{2}$", description="ISO date of the dated slip folder and of signing."
    )
    status: Literal["CURRENT", "SUPERSEDED"] = Field(
        description="`CURRENT` for the operative slip, `SUPERSEDED` for the replaced draft."
    )
    staff_key: str = Field(
        pattern=r"^SN-\d{7}$", description="Staff key `SN-#######` printed on the slip."
    )
    staff_name: str = Field(description="Name printed on the slip; not a lookup key in this member.")
    post: str = Field(description="Post printed on the slip, used in the selective composite join.")
    department: str = Field(description="Department printed on the slip, used in the selective composite join.")
    origin_site: str = Field(description="Origin site printed on the slip.")
    destination_site: str = Field(description="Destination site printed on the slip.")
    effective_date: str = Field(
        pattern=r"^\d{4}-\d{2}-\d{2}$", description="ISO date the transfer takes effect on this version."
    )
    document_type: Literal["transfer-slip"] = Field(
        default="transfer-slip", description="Document classification."
    )
    content_type: Literal["text/plain; charset=utf-8"] = Field(
        default="text/plain; charset=utf-8", description="Media type of the plain-text body."
    )
    body: str = Field(description="Immutable plain-text slip body, one field per line, trailing newline.")


class TransferTreeState(BaseModel):
    """Complete TransferTree state: the opening clock, one case folder and its dated slips."""

    current_time: str = Field(
        default=OPENING_TIME, description="ISO-8601 instant tools read as now; runtime-owned."
    )
    folders: Dict[str, CaseFolder] = Field(
        default_factory=_opening_folders, description="Case folders keyed by case reference."
    )
    slips: Dict[str, TransferSlipDocument] = Field(
        default_factory=_opening_slips, description="Transfer slip documents keyed by their exact entry path."
    )


DATABASE_SCHEMA = [SlipEntry, BranchFolder, CaseFolder, TransferSlipDocument, TransferTreeState]


# ---------------------------------------------------------------------------
# Authoring hook (domain invariants only; the host owns path permissions)
# ---------------------------------------------------------------------------


def _require_date(value: str, label: str) -> None:
    if not _valid_iso_date(value):
        raise ValueError(f"{label} must be an exact ISO date 'YYYY-MM-DD', got '{value}'")


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    if not isinstance(after, dict):
        raise ValueError("authoring payload must be a JSON object")
    if mode == "advance":
        for key in ("folders", "slips"):
            if after.get(key) != before.get(key):
                raise ValueError(
                    f"/{key} is read-only: TransferTree has no write tool, so advance may not change folders or slips"
                )
    folders = after.get("folders") or {}
    slips = after.get("slips") or {}
    if not isinstance(folders, dict) or not isinstance(slips, dict):
        raise ValueError("/folders and /slips must be JSON objects keyed by their identifier")
    prior_slips = before.get("slips") or {}

    for path, slip in slips.items():
        if slip.get("entry_path") != path:
            raise ValueError(
                f"slip key '{path}' must equal its entry_path field, got '{slip.get('entry_path')}'"
            )
        _require_date(slip.get("slip_date"), f"slip '{path}' field slip_date")
        _require_date(slip.get("effective_date"), f"slip '{path}' field effective_date")
        if slip.get("case_reference") not in folders:
            raise ValueError(
                f"slip '{path}' field case_reference '{slip.get('case_reference')}' has no case folder; "
                f"add /folders/{slip.get('case_reference')}"
            )
        body = slip.get("body") or ""
        for line, value in (
            ("Case", slip.get("case_reference")),
            ("Staff key", slip.get("staff_key")),
            ("Effective date", slip.get("effective_date")),
        ):
            if f"{line}: {value}" not in body:
                raise ValueError(
                    f"slip '{path}' field body must contain the line '{line}: {value}' to match its typed fields"
                )
        prior = prior_slips.get(path)
        if isinstance(prior, dict):
            for field_name, value in prior.items():
                if slip.get(field_name) != value:
                    raise ValueError(
                        f"slip '{path}' field '{field_name}' is immutable (stored '{value}', "
                        f"would become '{slip.get(field_name)}'); file a new dated slip instead"
                    )

    referenced: Dict[str, str] = {}
    current_by_case: Dict[str, str] = {}
    for case_ref, folder in folders.items():
        if folder.get("case_reference") != case_ref:
            raise ValueError(
                f"case folder key '{case_ref}' must equal its case_reference field, "
                f"got '{folder.get('case_reference')}'"
            )
        match = _CASE_REFERENCE_RE.match(case_ref)
        if not match:
            raise ValueError(f"case folder '{case_ref}' is not a case reference 'HR-TRF-YY-MMDD-NNN'")
        expected_folder_id = "TRF-" + case_ref[len("HR-TRF-"):]
        if folder.get("folder_id") != expected_folder_id:
            raise ValueError(
                f"case folder '{case_ref}' field folder_id must be '{expected_folder_id}', "
                f"got '{folder.get('folder_id')}'"
            )
        expected_root = f"Transfers/{2000 + int(match.group(1))}/{case_ref}"
        if folder.get("root_path") != expected_root:
            raise ValueError(
                f"case folder '{case_ref}' field root_path must be '{expected_root}', "
                f"got '{folder.get('root_path')}'"
            )
        seen_branches: List[str] = []
        for branch in folder.get("branches") or []:
            name = branch.get("branch")
            if name not in BRANCHES:
                raise ValueError(
                    f"case folder '{case_ref}' branch '{name}' must be one of {BRANCHES}"
                )
            if name in seen_branches:
                raise ValueError(f"case folder '{case_ref}' repeats branch '{name}'")
            seen_branches.append(name)
            branch_path = f"{expected_root}/{name}"
            if branch.get("path") != branch_path:
                raise ValueError(
                    f"case folder '{case_ref}' branch '{name}' field path must be '{branch_path}', "
                    f"got '{branch.get('path')}'"
                )
            expected_status = "CURRENT" if name == "current" else "SUPERSEDED"
            for entry in branch.get("entries") or []:
                entry_path = entry.get("entry_path")
                slip_date = entry.get("slip_date")
                _require_date(slip_date, f"folder '{case_ref}' entry slip_date")
                expected_entry = f"{branch_path}/{slip_date}/{DOCUMENT_NAME}"
                if entry_path != expected_entry:
                    raise ValueError(
                        f"folder '{case_ref}' entry_path must be '{expected_entry}', got '{entry_path}'"
                    )
                if entry.get("status") != expected_status:
                    raise ValueError(
                        f"folder '{case_ref}' entry '{entry_path}' status in branch '{name}' "
                        f"must be '{expected_status}'"
                    )
                if entry_path in referenced:
                    raise ValueError(
                        f"entry_path '{entry_path}' is listed in more than one branch entry"
                    )
                referenced[entry_path] = case_ref
                slip = slips.get(entry_path)
                if not isinstance(slip, dict):
                    raise ValueError(
                        f"folder '{case_ref}' entry '{entry_path}' has no stored slip; "
                        f"add /slips/{entry_path}"
                    )
                if (
                    slip.get("case_reference") != case_ref
                    or slip.get("slip_date") != slip_date
                    or slip.get("status") != expected_status
                ):
                    raise ValueError(
                        f"slip '{entry_path}' must match its index entry: case_reference "
                        f"'{case_ref}', slip_date '{slip_date}', status '{expected_status}'"
                    )
                if expected_status == "CURRENT":
                    if case_ref in current_by_case:
                        raise ValueError(
                            f"case folder '{case_ref}' has more than one CURRENT slip "
                            f"('{current_by_case[case_ref]}' and '{entry_path}'); keep exactly one"
                        )
                    current_by_case[case_ref] = entry_path

    for path in slips:
        if path not in referenced:
            raise ValueError(
                f"slip '{path}' is not listed in any case folder index entry; add it under "
                f"/folders/<case_reference>/branches or remove it"
            )


# ---------------------------------------------------------------------------
# Environment
# ---------------------------------------------------------------------------


class TransferTree:
    """HR records console for shared transfer case folders and their dated transfer slips."""

    def __init__(self, config: dict) -> None:
        self.config = TransferTreeState(**config)

    @tool
    def open_case_folder(self, case_key: str) -> dict:
        """Open the index of one exact transfer case folder.

        Shows which dated slip versions exist for the case, in which branch, and with which
        status, so a stale correspondence path can be recovered by reading the current entry.
        Refusals never list other cases or other entries.

        Args:
            case_key: One exact case identifier: the case reference `HR-TRF-YY-MMDD-NNN` from the
                HR correspondence, or the folder id `TRF-YY-MMDD-NNN` for that same case. No
                blanks, wildcards, paths, person names or staff keys.

        Returns:
            The folder index with `folder_id`, `case_reference`, `root_path` and `branches`
            (`current` then `superseded`), each branch giving its `path` and dated `entries` as
            `entry_path`, `slip_date`, `status`. Pass an `entry_path` to read_transfer_slip; the
            index carries no staff key or effective date.
        """
        if not isinstance(case_key, str):
            return _refusal(
                "INVALID_ARGUMENT",
                "case_key must be one exact case reference or folder id string.",
                "case_key",
                str(case_key),
            )
        raw = case_key
        invalid = _refusal(
            "INVALID_ARGUMENT",
            "case_key must be one exact case reference 'HR-TRF-YY-MMDD-NNN' or folder id "
            "'TRF-YY-MMDD-NNN': no blanks, wildcards, path separators, names or staff keys.",
            "case_key",
            raw,
        )
        if not raw.strip() or raw != raw.strip():
            return invalid
        if any(ch in raw for ch in "*?%") or "/" in raw or "\\" in raw:
            return invalid
        reference = raw
        if raw.startswith("TRF-"):
            reference = "HR-" + raw
        match = _CASE_REFERENCE_RE.match(reference)
        if match is None or not _valid_embedded_date(match.group(1), match.group(2) + match.group(3)):
            return invalid
        folder = self.config.folders.get(reference)
        if folder is None:
            return _refusal(
                "CASE_NOT_FOUND",
                "The specified case folder does not exist.",
                "case_key",
                raw,
            )
        branches: List[dict] = []
        for name in BRANCHES:
            for branch in folder.branches:
                if branch.branch != name:
                    continue
                entries = sorted(branch.entries, key=lambda entry: entry.slip_date)
                branches.append(
                    {
                        "branch": branch.branch,
                        "path": branch.path,
                        "entries": [
                            {
                                "entry_path": entry.entry_path,
                                "slip_date": entry.slip_date,
                                "status": entry.status,
                            }
                            for entry in entries
                        ],
                    }
                )
        return {
            "folder_id": folder.folder_id,
            "case_reference": folder.case_reference,
            "root_path": folder.root_path,
            "branches": branches,
        }

    @tool
    def read_transfer_slip(self, entry_path: str) -> dict:
        """Read one immutable transfer slip at its exact case-sensitive document path.

        Returns the slip's typed fields, its version status and its raw text body. A path whose
        dated folder holds no slip is refused as absent, and a superseded slip reports its own
        older effective date with no pointer to the replacement.

        Args:
            entry_path: One exact document path
                `Transfers/<YYYY>/<case_reference>/<branch>/<slip_date>/transfer-slip.txt`,
                taken from a correspondence lead or from an `entries[].entry_path` of
                open_case_folder. `branch` is `current` or `superseded`. No blanks, wildcards,
                folder paths, prefixes or traversal segments.

        Returns:
            The slip record with `entry_path`, `case_reference`, `slip_date`, `status`, `staff_key`,
            `staff_name`, `post`, `department`, `origin_site`, `destination_site`,
            `effective_date`, `document_type`, `content_type`, `size_bytes` and `body`. Reopening
            the case folder index recovers the current path after a stale lead.
        """
        if not isinstance(entry_path, str):
            return _refusal(
                "INVALID_PATH",
                "entry_path must be one exact transfer slip document path string.",
                "entry_path",
                str(entry_path),
            )
        raw = entry_path
        invalid = _refusal(
            "INVALID_PATH",
            "entry_path must be exactly "
            "'Transfers/<YYYY>/<case_reference>/<branch>/<slip_date>/transfer-slip.txt' with branch "
            "'current' or 'superseded' and a real ISO slip date: no blanks, wildcards, folder paths, "
            "prefixes, traversal or duplicate slashes.",
            "entry_path",
            raw,
        )
        if not raw.strip() or raw != raw.strip():
            return invalid
        if any(ch in raw for ch in "*?%") or "\\" in raw:
            return invalid
        if raw.startswith("/") or raw.endswith("/") or "//" in raw:
            return invalid
        segments = raw.split("/")
        if len(segments) != 6:
            return invalid
        if any(segment in ("", ".", "..") for segment in segments):
            return invalid
        storage_root, year, case_reference, branch, slip_date, document_name = segments
        if storage_root.lower() != "transfers" or _YEAR_RE.match(year) is None:
            return invalid
        case_match = _PATH_CASE_RE.match(case_reference)
        if case_match is None or not _valid_embedded_date(case_match.group(1), case_match.group(2)):
            return invalid
        if branch.lower() not in BRANCHES:
            return invalid
        if not _valid_iso_date(slip_date):
            return invalid
        if document_name.lower() != DOCUMENT_NAME:
            return invalid
        slip = self.config.slips.get(raw)
        if slip is None:
            return _refusal(
                "NO_ENTRY",
                "The specified entry does not exist.",
                "entry_path",
                raw,
            )
        return {
            "entry_path": slip.entry_path,
            "case_reference": slip.case_reference,
            "slip_date": slip.slip_date,
            "status": slip.status,
            "staff_key": slip.staff_key,
            "staff_name": slip.staff_name,
            "post": slip.post,
            "department": slip.department,
            "origin_site": slip.origin_site,
            "destination_site": slip.destination_site,
            "effective_date": slip.effective_date,
            "document_type": slip.document_type,
            "content_type": slip.content_type,
            "size_bytes": len(slip.body.encode("utf-8")),
            "body": slip.body,
        }


TOOL_CLASS = TransferTree
