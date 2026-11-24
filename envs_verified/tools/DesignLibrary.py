"""DesignLibrary — the asset-and-export desk of Northlight Studio."""

from __future__ import annotations

import functools
import math
import re
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

LOCAL_TZ = timezone(timedelta(hours=-4))
SIGNED_IN_DESIGNER = "Nadia Okafor"

ASSET_TYPES: List[str] = [
    "logo_lockup",
    "brand_guidelines",
    "packaging",
    "web_banner",
    "social_kit",
    "print_flyer",
]
EXPORT_FORMATS: List[str] = ["pdf", "png"]
EXPORT_STATUSES: List[str] = ["pending", "completed", "failed", "superseded"]
EXPORT_ERROR_CODES: List[str] = [
    "render_timeout",
    "unsupported_content",
    "render_engine_error",
    "output_too_large",
    "source_unavailable",
]

AssetType = Literal[
    "logo_lockup",
    "brand_guidelines",
    "packaging",
    "web_banner",
    "social_kit",
    "print_flyer",
]
ExportFormat = Literal["pdf", "png"]
ExportStatus = Literal["pending", "completed", "failed", "superseded"]
ExportErrorCode = Literal[
    "render_timeout",
    "unsupported_content",
    "render_engine_error",
    "output_too_large",
    "source_unavailable",
]

CHECKSUM_PATTERN = re.compile(r"[0-9a-f]{64}")


# --------------------------------------------------------------------------- #
# instants
# --------------------------------------------------------------------------- #
def _parse_instant(value: str) -> datetime:
    if not isinstance(value, str):
        raise ValueError("instant must be an ISO-8601 string")
    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError(f"{value!r} is not an ISO-8601 instant") from exc
    if parsed.tzinfo is None:
        raise ValueError(f"{value!r} must carry a UTC offset")
    return parsed


def _to_local(value: str) -> str:
    return _parse_instant(value).astimezone(LOCAL_TZ).isoformat()


# --------------------------------------------------------------------------- #
# refusals
# --------------------------------------------------------------------------- #
class _Refusal(Exception):
    def __init__(self, code: str, message: str, field: Optional[str] = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field


def _error_response(exc: _Refusal) -> dict:
    error: Dict[str, str] = {"code": exc.code, "message": exc.message}
    if exc.field:
        error["field"] = exc.field
    return {"error": error}


def _guarded(fn):
    @functools.wraps(fn)
    def wrapper(self, *args, **kwargs):
        try:
            return fn(self, *args, **kwargs)
        except _Refusal as exc:
            return _error_response(exc)

    return wrapper


def _require_text(value, field: str) -> str:
    if not isinstance(value, str):
        raise _Refusal("invalid_request", f"{field} must be a string", field)
    return value


def _require_clean_text(value, field: str) -> str:
    text = _require_text(value, field).strip()
    if not text:
        raise _Refusal("invalid_request", f"{field} must not be blank", field)
    return text


def _require_int(value, field: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise _Refusal("invalid_request", f"{field} must be an integer", field)
    return value


def _instant_or_refuse(value, field: str) -> datetime:
    try:
        return _parse_instant(value)
    except ValueError as exc:
        raise _Refusal("invalid_request", str(exc), field) from exc


def _page(limit, offset) -> tuple:
    page_size = 20 if limit is None else _require_int(limit, "limit")
    if page_size < 1 or page_size > 100:
        raise _Refusal("invalid_request", "limit must be between 1 and 100", "limit")
    skip = 0 if offset is None else _require_int(offset, "offset")
    if skip < 0:
        raise _Refusal("invalid_request", "offset must be zero or greater", "offset")
    return page_size, skip


def _rev_key(asset_reference: str, revision_number: int) -> str:
    return f"{asset_reference}#{revision_number}"


# --------------------------------------------------------------------------- #
# schema
# --------------------------------------------------------------------------- #
class ClientProject(BaseModel):
    project_reference: str = Field(description="Stable studio identifier in the form PRJ-####.")
    client_business_name: str = Field(description="Client business display name.")
    contact_name: str = Field(description="Primary client contact name.")
    project_type: AssetType = Field(description="Closed studio project type.")
    status: Literal["active", "archived"] = Field(
        description="active while new assets may be created; archived afterwards."
    )
    created_at: str = Field(description="Creation instant, ISO-8601 with the studio offset.")


class Asset(BaseModel):
    asset_reference: str = Field(description="Stable studio identifier in the form AST-####.")
    project_reference: str = Field(description="Owning ClientProject reference.")
    name: str = Field(description="Designer-facing asset name.")
    asset_type: AssetType = Field(description="Closed studio asset type.")
    current_revision_number: int = Field(ge=1, description="Newest saved revision number.")
    status: Literal["editable", "archived"] = Field(
        description="editable while revisions and export requests are allowed."
    )
    created_at: str = Field(description="Creation instant, ISO-8601 with the studio offset.")
    updated_at: str = Field(description="Instant of the latest revision save or archive action.")


class AssetRevision(BaseModel):
    asset_reference: str = Field(description="Owning Asset reference.")
    revision_number: int = Field(ge=1, description="Sequential revision number per asset.")
    created_at: str = Field(description="Instant the revision was saved.")
    created_by: str = Field(description="Name of the designer who saved the revision.")
    change_note: str = Field(description="Designer-supplied note describing the revision.")
    status: Literal["current", "superseded"] = Field(
        description="current for the newest revision of the asset; superseded otherwise."
    )


class ExportError(BaseModel):
    code: ExportErrorCode = Field(description="Studio export error code.")
    message: str = Field(description="Human-readable failure message.")


class ExportRequest(BaseModel):
    export_reference: str = Field(description="Studio identifier in the form EXP-####.")
    asset_reference: str = Field(description="Asset that was exported.")
    asset_revision_number: int = Field(ge=1, description="Exact asset revision rendered.")
    format: ExportFormat = Field(description="Export format, pdf or png.")
    scale: Optional[float] = Field(
        default=None, description="PNG scale from 0.5 to 4; null for pdf."
    )
    status: ExportStatus = Field(description="pending, completed, failed or superseded.")
    requested_at: str = Field(description="Instant the export was requested.")
    requested_by: str = Field(description="Name of the designer who requested the export.")
    completed_at: Optional[str] = Field(default=None, description="Instant a completed export finished.")
    file_name: Optional[str] = Field(default=None, description="Delivered file name when completed.")
    file_size_bytes: Optional[int] = Field(
        default=None, description="Delivered file size in bytes when completed."
    )
    file_checksum: Optional[str] = Field(
        default=None, description="Lowercase SHA-256 checksum of the delivered file."
    )
    download_url: Optional[str] = Field(default=None, description="Temporary download URL when completed.")
    error: Optional[ExportError] = Field(default=None, description="Failure object {code, message}.")
    superseded_by: Optional[str] = Field(default=None, description="Replacement export reference.")
    supersede_reason: Optional[str] = Field(default=None, description="Reason the export was retired.")


# --------------------------------------------------------------------------- #
# opening world
# --------------------------------------------------------------------------- #
def _opening_projects() -> Dict[str, ClientProject]:
    project = ClientProject(
        project_reference="PRJ-1042",
        client_business_name="Fox Point Coffee Roasters",
        contact_name="Marisol Vega",
        project_type="logo_lockup",
        status="active",
        created_at="2026-07-20T09:40:00-04:00",
    )
    return {project.project_reference: project}


def _opening_assets() -> Dict[str, Asset]:
    asset = Asset(
        asset_reference="AST-2211",
        project_reference="PRJ-1042",
        name="Fox Point Logo Lockup",
        asset_type="logo_lockup",
        current_revision_number=1,
        status="editable",
        created_at="2026-07-20T09:52:00-04:00",
        updated_at="2026-07-20T09:52:00-04:00",
    )
    return {asset.asset_reference: asset}


def _opening_revisions() -> Dict[str, AssetRevision]:
    revision = AssetRevision(
        asset_reference="AST-2211",
        revision_number=1,
        created_at="2026-07-20T09:52:00-04:00",
        created_by=SIGNED_IN_DESIGNER,
        change_note="Initial lockup draft",
        status="current",
    )
    return {_rev_key(revision.asset_reference, revision.revision_number): revision}


class DesignLibraryState(BaseModel):
    current_time: str = Field(
        default="2026-07-20T14:00:00+00:00",
        description="Studio clock as an ISO-8601 instant; the runtime advances it.",
    )
    project_seq: int = Field(default=1042, description="Last issued PRJ numeric suffix.")
    asset_seq: int = Field(default=2211, description="Last issued AST numeric suffix.")
    export_seq: int = Field(default=0, description="Last issued EXP numeric suffix.")
    client_projects: Dict[str, ClientProject] = Field(
        default_factory=_opening_projects, description="Client projects keyed by project_reference."
    )
    assets: Dict[str, Asset] = Field(
        default_factory=_opening_assets, description="Assets keyed by asset_reference."
    )
    asset_revisions: Dict[str, AssetRevision] = Field(
        default_factory=_opening_revisions,
        description="Asset revisions keyed by 'asset_reference#revision_number'.",
    )
    export_requests: Dict[str, ExportRequest] = Field(
        default_factory=dict, description="Export requests keyed by export_reference."
    )


DATABASE_SCHEMA = [ClientProject, Asset, AssetRevision, ExportError, ExportRequest, DesignLibraryState]

AUTHORING_POLICY = {
    "seed": ["/client_projects", "/assets", "/asset_revisions"],
    "advance": [],
    "protected": [
        "/client_projects/*/project_reference",
        "/assets/*/asset_reference",
        "/asset_revisions/*/revision_number",
        "/asset_revisions/*/created_at",
        "/asset_revisions/*/created_by",
        "/asset_revisions/*/change_note",
        "/asset_revisions/*/status",
        "/export_requests/*/export_reference",
    ],
    "collections": {
        "/client_projects": {
            "key": "project_reference",
            "counter": "/project_seq",
            "counter_prefix": "PRJ-",
            "counter_base": 10,
            "counter_offset": 0,
        },
        "/assets": {
            "key": "asset_reference",
            "counter": "/asset_seq",
            "counter_prefix": "AST-",
            "counter_base": 10,
            "counter_offset": 0,
        },
        "/export_requests": {
            "key": "export_reference",
            "counter": "/export_seq",
            "counter_prefix": "EXP-",
            "counter_base": 10,
            "counter_offset": 0,
        },
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants a Seed or Advance edit must keep."""
    projects = after.get("client_projects") or {}
    assets = after.get("assets") or {}
    revisions = after.get("asset_revisions") or {}
    exports = after.get("export_requests") or {}

    for key, project in projects.items():
        if project.get("project_reference") != key:
            raise ValueError(
                f"client_projects[{key}].project_reference is "
                f"{project.get('project_reference')!r}; the row key must equal the reference"
            )
    for key, asset in assets.items():
        if asset.get("asset_reference") != key:
            raise ValueError(
                f"assets[{key}].asset_reference is {asset.get('asset_reference')!r}; "
                "the row key must equal the reference"
            )
        owner = asset.get("project_reference")
        if owner not in projects:
            raise ValueError(
                f"assets[{key}].project_reference is {owner!r}; it must name an existing "
                f"client project such as {sorted(projects)[:1]}"
            )

    for key, revision in revisions.items():
        owner = revision.get("asset_reference")
        if owner not in assets:
            raise ValueError(
                f"asset_revisions[{key}].asset_reference is {owner!r}; it must name an "
                "existing asset"
            )

    for key, asset in assets.items():
        numbers = sorted(
            revision["revision_number"]
            for revision in revisions.values()
            if revision.get("asset_reference") == key
        )
        current = asset.get("current_revision_number")
        if numbers != list(range(1, int(current) + 1)):
            raise ValueError(
                f"assets[{key}].current_revision_number is {current!r}; asset {key} must "
                f"carry contiguous revisions 1..{current}, found {numbers}"
            )
        currents = [
            revision
            for revision in revisions.values()
            if revision.get("asset_reference") == key and revision.get("status") == "current"
        ]
        if len(currents) != 1 or currents[0]["revision_number"] != current:
            raise ValueError(
                f"assets[{key}].current_revision_number is {current!r}; exactly one revision "
                f"of asset {key} must be current at that number"
            )

    previous_assets = (before or {}).get("assets") or {}
    for key, asset in assets.items():
        if key in previous_assets:
            old_owner = previous_assets[key].get("project_reference")
            if old_owner != asset.get("project_reference"):
                raise ValueError(
                    f"assets[{key}].project_reference is {asset.get('project_reference')!r}; "
                    f"it was {old_owner!r} and an asset is never re-parented"
                )

    for key, export in exports.items():
        owner = export.get("asset_reference")
        if owner not in assets:
            raise ValueError(
                f"export_requests[{key}].asset_reference is {owner!r}; it must name an "
                "existing asset"
            )
        number = export.get("asset_revision_number")
        if _rev_key(owner, number) not in revisions:
            raise ValueError(
                f"export_requests[{key}].asset_revision_number is {number!r}; asset {owner} "
                "has no such revision"
            )
        if export.get("status") == "completed" and not (
            export.get("file_checksum")
            and export.get("file_size_bytes")
            and export.get("completed_at")
        ):
            raise ValueError(
                f"export_requests[{key}] is completed but is missing file_checksum, "
                "file_size_bytes or completed_at"
            )


# --------------------------------------------------------------------------- #
# environment
# --------------------------------------------------------------------------- #
class DesignLibrary:
    def __init__(self, config: dict):
        self.config = DesignLibraryState(**config)

    # ---------------------------- helpers ---------------------------- #
    def _now(self) -> str:
        return _to_local(self.config.current_time)

    def _now_instant(self) -> datetime:
        return _parse_instant(self.config.current_time)

    def _commit(self, candidate: DesignLibraryState) -> None:
        self.config = DesignLibraryState.model_validate(candidate.model_dump())

    def _project(self, reference: str) -> ClientProject:
        project = self.config.client_projects.get(reference)
        if project is None:
            raise _Refusal(
                "not_found", f"No client project with reference {reference}", "project_reference"
            )
        return project

    def _asset(self, reference: str) -> Asset:
        asset = self.config.assets.get(reference)
        if asset is None:
            raise _Refusal("not_found", f"No asset with reference {reference}", "asset_reference")
        return asset

    def _export(self, reference: str) -> ExportRequest:
        export = self.config.export_requests.get(reference)
        if export is None:
            raise _Refusal(
                "not_found", f"No export with reference {reference}", "export_reference"
            )
        return export

    def _asset_revisions(self, asset_reference: str) -> List[AssetRevision]:
        rows = [
            revision
            for revision in self.config.asset_revisions.values()
            if revision.asset_reference == asset_reference
        ]
        rows.sort(key=lambda revision: revision.revision_number)
        return rows

    def _revision(self, asset_reference: str, revision_number: int) -> AssetRevision:
        revision = self.config.asset_revisions.get(_rev_key(asset_reference, revision_number))
        if revision is None:
            raise _Refusal(
                "not_found",
                f"Asset {asset_reference} has no revision {revision_number}",
                "revision_number",
            )
        return revision

    def _asset_exports(self, asset_reference: str) -> List[ExportRequest]:
        rows = [
            export
            for export in self.config.export_requests.values()
            if export.asset_reference == asset_reference
        ]
        rows.sort(key=lambda export: (export.requested_at, export.export_reference))
        return rows

    def _asset_count(self, project_reference: str) -> int:
        return sum(
            1 for asset in self.config.assets.values() if asset.project_reference == project_reference
        )

    def _export_count(self, asset_reference: str) -> int:
        return sum(
            1 for export in self.config.export_requests.values()
            if export.asset_reference == asset_reference
        )

    def _is_citable(self, export: ExportRequest) -> bool:
        asset = self.config.assets.get(export.asset_reference)
        if asset is None or asset.status != "editable":
            return False
        if export.status != "completed":
            return False
        if export.asset_revision_number != asset.current_revision_number:
            return False
        return bool(
            export.file_checksum
            and export.file_size_bytes
            and export.file_size_bytes > 0
            and export.completed_at
        )

    def _alloc(self, candidate: DesignLibraryState, seq_field: str, prefix: str, taken) -> str:
        seq = getattr(candidate, seq_field)
        while True:
            seq += 1
            reference = f"{prefix}{seq:04d}"
            if reference not in taken:
                break
        setattr(candidate, seq_field, seq)
        return reference

    def _revision_row(self, revision: AssetRevision) -> dict:
        return revision.model_dump()

    def _export_row(self, export: ExportRequest, citable: Optional[bool] = None) -> dict:
        """Public export record; the failure object is published as `failure`."""
        row = {
            "export_reference": export.export_reference,
            "asset_reference": export.asset_reference,
            "asset_revision_number": export.asset_revision_number,
            "format": export.format,
            "scale": export.scale,
            "status": export.status,
            "requested_at": export.requested_at,
            "requested_by": export.requested_by,
            "completed_at": export.completed_at,
            "file_name": export.file_name,
            "file_size_bytes": export.file_size_bytes,
            "file_checksum": export.file_checksum,
            "download_url": export.download_url,
            "failure": export.error.model_dump() if export.error else None,
            "superseded_by": export.superseded_by,
            "supersede_reason": export.supersede_reason,
        }
        if citable is not None:
            row["citable"] = citable
        return row

    def _project_row(self, project: ClientProject) -> dict:
        return {
            "project_reference": project.project_reference,
            "client_business_name": project.client_business_name,
            "contact_name": project.contact_name,
            "project_type": project.project_type,
            "status": project.status,
            "created_at": project.created_at,
            "asset_count": self._asset_count(project.project_reference),
        }

    def _latest_export_status(self, asset_reference: str) -> Optional[str]:
        rows = self._asset_exports(asset_reference)
        if not rows:
            return None
        return rows[-1].status

    # ---------------------------- reads ---------------------------- #
    @tool
    @_guarded
    def get_reference_data(self) -> dict:
        """Return the closed studio catalogues and constants used to validate a write.

        Returns:
            The export formats, asset/project types, export statuses, export error
            codes and the studio block (timezone, offset, hours, PNG scale band,
            default PNG scale, checksum algorithm).
        """
        return {
            "export_formats": list(EXPORT_FORMATS),
            "asset_types": list(ASSET_TYPES),
            "project_types": list(ASSET_TYPES),
            "export_statuses": list(EXPORT_STATUSES),
            "export_error_codes": list(EXPORT_ERROR_CODES),
            "studio": {
                "timezone": "America/New_York",
                "utc_offset": "-04:00",
                "studio_hours": "09:00-17:30",
                "png_scale_min": 0.5,
                "png_scale_max": 4.0,
                "png_scale_default": 1.0,
                "checksum_algorithm": "sha256",
            },
        }

    @tool
    @_guarded
    def list_client_projects(
        self,
        client_name: Optional[str] = None,
        status: Optional[Literal["active", "archived"]] = None,
    ) -> dict:
        """Locate client projects by business-name fragment and/or status.

        Args:
            client_name: Case-insensitive substring of the client business name; omit
                to list every project.
            status: Filter by project status; omit to include both active and archived.

        Returns:
            items (project_reference, client_business_name, contact_name, project_type,
            status, created_at, asset_count) sorted by created_at ascending, plus total.
            An unmatched filter yields an empty items list.
        """
        if status is not None and status not in ("active", "archived"):
            raise _Refusal(
                "invalid_request", "status must be active or archived", "status"
            )
        fragment = None
        if client_name is not None:
            fragment = _require_text(client_name, "client_name").strip().lower()
        rows = []
        for project in self.config.client_projects.values():
            if status is not None and project.status != status:
                continue
            if fragment is not None and fragment not in project.client_business_name.lower():
                continue
            rows.append(project)
        rows.sort(key=lambda project: (project.created_at, project.project_reference))
        return {"items": [self._project_row(p) for p in rows], "total": len(rows)}

    @tool
    @_guarded
    def get_client_project(self, project_reference: str) -> dict:
        """Read one client project with its assets and each asset's latest export status.

        Args:
            project_reference: Project identifier such as PRJ-1042, from
                list_client_projects or create_client_project.

        Returns:
            The project header (reference, business, contact, type, status, created_at)
            and assets sorted by asset_reference, each with current_revision_number,
            revision_count and latest_export_status (null when never exported).
        """
        reference = _require_text(project_reference, "project_reference")
        project = self._project(reference)
        assets = sorted(
            (
                asset
                for asset in self.config.assets.values()
                if asset.project_reference == reference
            ),
            key=lambda asset: asset.asset_reference,
        )
        rows = [
            {
                "asset_reference": asset.asset_reference,
                "name": asset.name,
                "asset_type": asset.asset_type,
                "status": asset.status,
                "current_revision_number": asset.current_revision_number,
                "revision_count": len(self._asset_revisions(asset.asset_reference)),
                "latest_export_status": self._latest_export_status(asset.asset_reference),
            }
            for asset in assets
        ]
        header = self._project_row(project)
        header.pop("asset_count")
        header["assets"] = rows
        return header

    @tool
    @_guarded
    def create_client_project(
        self,
        client_business_name: str,
        contact_name: str,
        project_type: AssetType,
    ) -> dict:
        """File a new active client project so assets and exports can be catalogued on it.

        Args:
            client_business_name: Client business display name; trimmed and nonblank.
            contact_name: Primary client contact name; trimmed and nonblank.
            project_type: One of logo_lockup, brand_guidelines, packaging, web_banner,
                social_kit, print_flyer.

        Returns:
            The new project record (project_reference, business, contact, project_type,
            status active, created_at, asset_count 0); quote project_reference in
            create_asset. A second active project for the same business and type is
            refused.
        """
        business = _require_clean_text(client_business_name, "client_business_name")
        contact = _require_clean_text(contact_name, "contact_name")
        if project_type not in ASSET_TYPES:
            raise _Refusal(
                "invalid_request",
                "project_type must be one of " + ", ".join(ASSET_TYPES),
                "project_type",
            )
        for existing in self.config.client_projects.values():
            if (
                existing.status == "active"
                and existing.client_business_name == business
                and existing.project_type == project_type
            ):
                raise _Refusal(
                    "duplicate_project",
                    f"An active project for {business} / {project_type} already exists: "
                    f"{existing.project_reference}",
                    "client_business_name",
                )
        candidate = self.config.model_copy(deep=True)
        reference = self._alloc(
            candidate, "project_seq", "PRJ-", candidate.client_projects
        )
        project = ClientProject(
            project_reference=reference,
            client_business_name=business,
            contact_name=contact,
            project_type=project_type,
            status="active",
            created_at=self._now(),
        )
        candidate.client_projects[reference] = project
        self._commit(candidate)
        return self._project_row(self.config.client_projects[reference])

    @tool
    @_guarded
    def search_assets(
        self,
        query: Optional[str] = None,
        asset_type: Optional[AssetType] = None,
        status: Optional[Literal["editable", "archived"]] = None,
        limit: Optional[int] = None,
        offset: Optional[int] = None,
    ) -> dict:
        """Find editable assets by free text, asset type and/or asset status.

        Args:
            query: Case-insensitive text matched against asset name, owning client
                business name and project type; omit to list every asset.
            asset_type: One of logo_lockup, brand_guidelines, packaging, web_banner,
                social_kit, print_flyer; omit for all types.
            status: editable or archived; omit for both.
            limit: Page size 1-100; default 20.
            offset: Number of matches to skip; default 0.

        Returns:
            items (asset_reference, name, asset_type, project_reference,
            client_business_name, status, current_revision_number, has_citable_export)
            sorted by asset_reference, plus total, limit and offset for the next page.
        """
        if asset_type is not None and asset_type not in ASSET_TYPES:
            raise _Refusal(
                "invalid_request",
                "asset_type must be one of " + ", ".join(ASSET_TYPES),
                "asset_type",
            )
        if status is not None and status not in ("editable", "archived"):
            raise _Refusal(
                "invalid_request", "status must be editable or archived", "status"
            )
        page_size, skip = _page(limit, offset)
        needle = None
        if query is not None:
            needle = _require_text(query, "query").strip().lower()
        rows = []
        for asset in sorted(self.config.assets.values(), key=lambda a: a.asset_reference):
            if asset_type is not None and asset.asset_type != asset_type:
                continue
            if status is not None and asset.status != status:
                continue
            project = self.config.client_projects.get(asset.project_reference)
            business = project.client_business_name if project else ""
            if needle is not None:
                haystack = " ".join(
                    [asset.name, business, asset.asset_type]
                ).lower()
                if needle not in haystack:
                    continue
            rows.append((asset, business))
        items = []
        for asset, business in rows[skip : skip + page_size]:
            citable = any(
                self._is_citable(export) for export in self._asset_exports(asset.asset_reference)
            )
            items.append(
                {
                    "asset_reference": asset.asset_reference,
                    "name": asset.name,
                    "asset_type": asset.asset_type,
                    "project_reference": asset.project_reference,
                    "client_business_name": business,
                    "status": asset.status,
                    "current_revision_number": asset.current_revision_number,
                    "has_citable_export": citable,
                }
            )
        return {"items": items, "total": len(rows), "limit": page_size, "offset": skip}

    @tool
    @_guarded
    def get_asset(self, asset_reference: str) -> dict:
        """Read one asset header, its current revision and the newest export per format.

        Args:
            asset_reference: Asset identifier such as AST-2211, from search_assets,
                get_client_project or create_asset.

        Returns:
            The asset header with client_business_name, current_revision_number,
            revision_count, created_at, updated_at, the current revision object and
            latest_exports (newest export per format with its citable flag).
        """
        reference = _require_text(asset_reference, "asset_reference")
        asset = self._asset(reference)
        project = self.config.client_projects.get(asset.project_reference)
        revisions = self._asset_revisions(reference)
        current = self.config.asset_revisions.get(
            _rev_key(reference, asset.current_revision_number)
        )
        exports = self._asset_exports(reference)
        latest = []
        for fmt in EXPORT_FORMATS:
            matching = [export for export in exports if export.format == fmt]
            if not matching:
                continue
            newest = matching[-1]
            latest.append(
                {
                    "export_reference": newest.export_reference,
                    "asset_revision_number": newest.asset_revision_number,
                    "status": newest.status,
                    "file_checksum": newest.file_checksum,
                    "citable": self._is_citable(newest),
                }
            )
        return {
            "asset_reference": asset.asset_reference,
            "project_reference": asset.project_reference,
            "client_business_name": project.client_business_name if project else None,
            "name": asset.name,
            "asset_type": asset.asset_type,
            "status": asset.status,
            "current_revision_number": asset.current_revision_number,
            "revision_count": len(revisions),
            "created_at": asset.created_at,
            "updated_at": asset.updated_at,
            "current_revision": self._revision_row(current) if current else None,
            "latest_exports": latest,
        }

    @tool
    @_guarded
    def get_asset_revision(self, asset_reference: str, revision_number: int) -> dict:
        """Read one exact asset revision with its exports and their citable flags.

        Args:
            asset_reference: Asset identifier, e.g. AST-2211.
            revision_number: Asset revision number to read, starting at 1.

        Returns:
            The revision record (number, created_at, created_by, change_note, status),
            the asset's current_revision_number, is_current, and exports for that
            revision newest first with export_reference, format, scale, status,
            completed_at, file_checksum and citable.
        """
        reference = _require_text(asset_reference, "asset_reference")
        number = _require_int(revision_number, "revision_number")
        asset = self._asset(reference)
        revision = self._revision(reference, number)
        exports = [
            export
            for export in self._asset_exports(reference)
            if export.asset_revision_number == number
        ]
        exports.reverse()
        rows = [
            {
                "export_reference": export.export_reference,
                "format": export.format,
                "scale": export.scale,
                "status": export.status,
                "completed_at": export.completed_at,
                "file_checksum": export.file_checksum,
                "citable": self._is_citable(export),
            }
            for export in exports
        ]
        return {
            "asset_reference": revision.asset_reference,
            "revision_number": revision.revision_number,
            "created_at": revision.created_at,
            "created_by": revision.created_by,
            "change_note": revision.change_note,
            "status": revision.status,
            "current_revision_number": asset.current_revision_number,
            "is_current": revision.revision_number == asset.current_revision_number,
            "exports": rows,
        }

    @tool
    @_guarded
    def list_asset_revisions(self, asset_reference: str) -> dict:
        """List an asset's revision history newest first.

        Args:
            asset_reference: Asset whose revision history is read, e.g. AST-2211.

        Returns:
            asset_reference, current_revision_number, total and items (revision_number,
            created_at, created_by, change_note, status) newest first; archived assets
            stay fully readable.
        """
        reference = _require_text(asset_reference, "asset_reference")
        asset = self._asset(reference)
        revisions = self._asset_revisions(reference)
        revisions.reverse()
        return {
            "asset_reference": asset.asset_reference,
            "current_revision_number": asset.current_revision_number,
            "total": len(revisions),
            "items": [self._revision_row(revision) for revision in revisions],
        }

    # ---------------------------- writes ---------------------------- #
    @tool
    @_guarded
    def create_asset(
        self,
        project_reference: str,
        name: str,
        asset_type: AssetType,
        change_note: str,
    ) -> dict:
        """File a new editable asset on a client project and establish its revision 1.

        Args:
            project_reference: Owning project, from list_client_projects,
                get_client_project or create_client_project; must be active.
            name: Asset name shown to designers; trimmed and nonblank.
            asset_type: One of logo_lockup, brand_guidelines, packaging, web_banner,
                social_kit, print_flyer.
            change_note: Note describing revision 1; trimmed and nonblank.

        Returns:
            The new asset header with asset_reference, project_reference, status editable,
            current_revision_number 1 and the revision 1 object; quote asset_reference in
            request_asset_export. Archived projects cannot receive new assets.
        """
        project_ref = _require_text(project_reference, "project_reference")
        asset_name = _require_clean_text(name, "name")
        note = _require_clean_text(change_note, "change_note")
        if asset_type not in ASSET_TYPES:
            raise _Refusal(
                "invalid_request",
                "asset_type must be one of " + ", ".join(ASSET_TYPES),
                "asset_type",
            )
        project = self._project(project_ref)
        if project.status != "active":
            raise _Refusal(
                "invalid_state",
                f"Project {project_ref} is archived and cannot receive new assets",
                "project_reference",
            )
        candidate = self.config.model_copy(deep=True)
        reference = self._alloc(candidate, "asset_seq", "AST-", candidate.assets)
        now = self._now()
        asset = Asset(
            asset_reference=reference,
            project_reference=project_ref,
            name=asset_name,
            asset_type=asset_type,
            current_revision_number=1,
            status="editable",
            created_at=now,
            updated_at=now,
        )
        revision = AssetRevision(
            asset_reference=reference,
            revision_number=1,
            created_at=now,
            created_by=SIGNED_IN_DESIGNER,
            change_note=note,
            status="current",
        )
        candidate.assets[reference] = asset
        candidate.asset_revisions[_rev_key(reference, 1)] = revision
        self._commit(candidate)
        stored = self.config.assets[reference]
        return {
            "asset_reference": stored.asset_reference,
            "project_reference": stored.project_reference,
            "name": stored.name,
            "asset_type": stored.asset_type,
            "status": stored.status,
            "current_revision_number": stored.current_revision_number,
            "created_at": stored.created_at,
            "updated_at": stored.updated_at,
            "current_revision": self._revision_row(
                self.config.asset_revisions[_rev_key(reference, 1)]
            ),
        }

    @tool
    @_guarded
    def save_asset_revision(self, asset_reference: str, change_note: str) -> dict:
        """Save the designer's edit as the asset's next revision and retire earlier exports.

        Args:
            asset_reference: Asset being revised, e.g. AST-2211; must be editable.
            change_note: What changed in this revision; trimmed and nonblank.

        Returns:
            asset_reference, current_revision_number, previous_revision_number,
            updated_at, the new revision object and superseded_exports (references of the
            pending/completed exports retired with reason "asset revised"). Failed and
            already-superseded exports keep their recorded status.
        """
        reference = _require_text(asset_reference, "asset_reference")
        note = _require_clean_text(change_note, "change_note")
        asset = self._asset(reference)
        if asset.status != "editable":
            raise _Refusal(
                "invalid_state",
                f"Asset {reference} is archived and cannot receive new revisions",
                "asset_reference",
            )
        candidate = self.config.model_copy(deep=True)
        previous = asset.current_revision_number
        number = previous + 1
        now = self._now()
        old_revision = candidate.asset_revisions.get(_rev_key(reference, previous))
        if old_revision is not None:
            old_revision.status = "superseded"
        candidate.asset_revisions[_rev_key(reference, number)] = AssetRevision(
            asset_reference=reference,
            revision_number=number,
            created_at=now,
            created_by=SIGNED_IN_DESIGNER,
            change_note=note,
            status="current",
        )
        target = candidate.assets[reference]
        target.current_revision_number = number
        target.updated_at = now
        superseded: List[str] = []
        for export in candidate.export_requests.values():
            if export.asset_reference != reference:
                continue
            if export.asset_revision_number > previous:
                continue
            if export.status not in ("pending", "completed"):
                continue
            export.status = "superseded"
            export.supersede_reason = "asset revised"
            export.superseded_by = None
            superseded.append(export.export_reference)
        self._commit(candidate)
        superseded.sort()
        return {
            "asset_reference": reference,
            "current_revision_number": number,
            "previous_revision_number": previous,
            "updated_at": self.config.assets[reference].updated_at,
            "revision": self._revision_row(
                self.config.asset_revisions[_rev_key(reference, number)]
            ),
            "superseded_exports": superseded,
        }

    @tool
    @_guarded
    def request_asset_export(
        self,
        asset_reference: str,
        asset_revision_number: int,
        format: ExportFormat,
        scale: Optional[float] = None,
    ) -> dict:
        """Request a PDF or PNG export of one exact asset revision.

        Args:
            asset_reference: Asset to export, e.g. AST-2211; must be editable.
            asset_revision_number: Exact revision to render; must equal the asset's
                current revision (never defaulted to current).
            format: pdf or png.
            scale: PNG raster scale from 0.5 to 4; default 1. Omit for pdf.

        Returns:
            The pending export record (export_reference, asset_revision_number, format,
            scale, status pending, requested_at, requested_by and null completion,
            failure and supersede fields). Check it later with get_export; a superseded
            revision cannot be exported.
        """
        reference = _require_text(asset_reference, "asset_reference")
        number = _require_int(asset_revision_number, "asset_revision_number")
        if format not in EXPORT_FORMATS:
            raise _Refusal(
                "invalid_request", "format must be one of pdf, png", "format"
            )
        resolved_scale: Optional[float] = None
        if format == "pdf":
            if scale is not None:
                raise _Refusal(
                    "invalid_request",
                    "scale applies to png exports only; omit it for pdf",
                    "scale",
                )
        else:
            if scale is None:
                resolved_scale = 1.0
            else:
                if isinstance(scale, bool) or not isinstance(scale, (int, float)):
                    raise _Refusal("invalid_request", "scale must be a number", "scale")
                value = float(scale)
                if not math.isfinite(value):
                    raise _Refusal("invalid_request", "scale must be finite", "scale")
                if value < 0.5 or value > 4.0:
                    raise _Refusal(
                        "invalid_request",
                        "scale must be between 0.5 and 4 for png exports",
                        "scale",
                    )
                resolved_scale = value
        asset = self._asset(reference)
        if asset.status != "editable":
            raise _Refusal(
                "invalid_state",
                f"Asset {reference} is archived and cannot be exported",
                "asset_reference",
            )
        if _rev_key(reference, number) not in self.config.asset_revisions:
            raise _Refusal(
                "not_found",
                f"Asset {reference} has no revision {number}",
                "asset_revision_number",
            )
        if number != asset.current_revision_number:
            raise _Refusal(
                "stale_revision",
                f"Asset {reference} is at revision {asset.current_revision_number}; "
                f"revision {number} is superseded and cannot be exported",
                "asset_revision_number",
            )
        candidate = self.config.model_copy(deep=True)
        export_ref = self._alloc(
            candidate, "export_seq", "EXP-", candidate.export_requests
        )
        export = ExportRequest(
            export_reference=export_ref,
            asset_reference=reference,
            asset_revision_number=number,
            format=format,
            scale=resolved_scale,
            status="pending",
            requested_at=self._now(),
            requested_by=SIGNED_IN_DESIGNER,
        )
        candidate.export_requests[export_ref] = export
        self._commit(candidate)
        return self._export_row(self.config.export_requests[export_ref])

    @tool
    @_guarded
    def record_export_result(
        self,
        export_reference: str,
        file_name: Optional[str] = None,
        file_size_bytes: Optional[int] = None,
        file_checksum: Optional[str] = None,
        download_url: Optional[str] = None,
        completed_at: Optional[str] = None,
        error_code: Optional[ExportErrorCode] = None,
        error_message: Optional[str] = None,
    ) -> dict:
        """Record the renderer's observed outcome for a pending export.

        Args:
            export_reference: Pending export to resolve, e.g. EXP-0007.
            file_name: Delivered file name; completion form only.
            file_size_bytes: Delivered file size in bytes, positive integer; completion
                form only.
            file_checksum: Lowercase 64-character SHA-256 checksum; completion form only.
            download_url: Temporary download URL returned by the renderer; completion
                form only.
            completed_at: ISO-8601 instant with the studio offset when the render
                finished, at or after requested_at and not after the current clock.
            error_code: One of render_timeout, unsupported_content, render_engine_error,
                output_too_large, source_unavailable; failure form only.
            error_message: Human-readable failure message; required with error_code.

        Returns:
            The resolved export record: completed with file_name, file_size_bytes,
            file_checksum, download_url and completed_at, or failed with failure
            {code, message} and no completion facts. Supplying both forms or a partial
            form is refused.
        """
        reference = _require_text(export_reference, "export_reference")
        export = self._export(reference)
        if export.status != "pending":
            raise _Refusal(
                "invalid_state",
                f"Export {reference} is {export.status} and cannot be resolved again",
                "export_reference",
            )
        completion = [file_name, file_size_bytes, file_checksum, download_url, completed_at]
        failure = [error_code, error_message]
        has_completion = any(value is not None for value in completion)
        has_failure = any(value is not None for value in failure)
        if has_completion and has_failure:
            raise _Refusal(
                "invalid_request",
                "Supply either completion facts or failure facts, not both",
                "export_reference",
            )
        if not has_completion and not has_failure:
            raise _Refusal(
                "invalid_request",
                "Supply completion facts (file_name, file_size_bytes, file_checksum, "
                "download_url, completed_at) or failure facts (error_code, error_message)",
                "export_reference",
            )

        candidate = self.config.model_copy(deep=True)
        target = candidate.export_requests[reference]
        if has_completion:
            if any(value is None for value in completion):
                raise _Refusal(
                    "invalid_request",
                    "Completion requires file_name, file_size_bytes, file_checksum, "
                    "download_url and completed_at together",
                    "export_reference",
                )
            name = _require_clean_text(file_name, "file_name")
            size = _require_int(file_size_bytes, "file_size_bytes")
            if size <= 0:
                raise _Refusal(
                    "invalid_request", "file_size_bytes must be a positive integer",
                    "file_size_bytes",
                )
            checksum = _require_text(file_checksum, "file_checksum").strip()
            if not CHECKSUM_PATTERN.fullmatch(checksum):
                raise _Refusal(
                    "invalid_request",
                    "file_checksum must be 64 lowercase hexadecimal characters",
                    "file_checksum",
                )
            url = _require_clean_text(download_url, "download_url")
            finished = _instant_or_refuse(completed_at, "completed_at")
            requested = _instant_or_refuse(target.requested_at, "requested_at")
            if finished < requested:
                raise _Refusal(
                    "invalid_request",
                    f"completed_at {completed_at} is before requested_at {target.requested_at}",
                    "completed_at",
                )
            if finished > self._now_instant():
                raise _Refusal(
                    "invalid_request",
                    f"completed_at {completed_at} is after the current clock",
                    "completed_at",
                )
            target.status = "completed"
            target.file_name = name
            target.file_size_bytes = size
            target.file_checksum = checksum
            target.download_url = url
            target.completed_at = _to_local(completed_at)
        else:
            if error_code is None or error_message is None:
                raise _Refusal(
                    "invalid_request",
                    "Failure requires both error_code and error_message",
                    "error_message" if error_code is not None else "error_code",
                )
            if error_code not in EXPORT_ERROR_CODES:
                raise _Refusal(
                    "invalid_request",
                    "error_code must be one of " + ", ".join(EXPORT_ERROR_CODES),
                    "error_code",
                )
            message = _require_clean_text(error_message, "error_message")
            target.status = "failed"
            target.error = ExportError(code=error_code, message=message)
        self._commit(candidate)
        return self._export_row(self.config.export_requests[reference])

    @tool
    @_guarded
    def get_export(self, export_reference: str) -> dict:
        """Check one export result: status, exact revision, completion facts or failure.

        Args:
            export_reference: Export identifier such as EXP-0007, from
                request_asset_export or list_asset_exports.

        Returns:
            The full export record (reference, asset_reference, asset_revision_number,
            format, scale, status, requested_at, requested_by, completed_at, file_name,
            file_size_bytes, file_checksum, download_url, failure {code, message} or
            null, superseded_by, supersede_reason) plus citable, true only for a
            completed export on the asset's current revision with checksum, size and
            completion time present.
        """
        reference = _require_text(export_reference, "export_reference")
        export = self._export(reference)
        return self._export_row(export, citable=self._is_citable(export))

    @tool
    @_guarded
    def list_asset_exports(
        self,
        asset_reference: str,
        asset_revision_number: Optional[int] = None,
        limit: Optional[int] = None,
        offset: Optional[int] = None,
    ) -> dict:
        """List an asset's export history newest first, including failed and superseded rows.

        Args:
            asset_reference: Asset whose exports are listed, e.g. AST-2211.
            asset_revision_number: Optional asset revision number to narrow to; must
                exist for that asset.
            limit: Page size 1-100; default 20.
            offset: Number of exports to skip; default 0.

        Returns:
            asset_reference, total, limit, offset and items newest first with
            export_reference, asset_revision_number, format, scale, status,
            requested_at, completed_at, file_checksum, failure {code, message} or null,
            and supersede_reason.
        """
        reference = _require_text(asset_reference, "asset_reference")
        page_size, skip = _page(limit, offset)
        self._asset(reference)
        number = None
        if asset_revision_number is not None:
            number = _require_int(asset_revision_number, "asset_revision_number")
            self._revision(reference, number)
        rows = self._asset_exports(reference)
        if number is not None:
            rows = [row for row in rows if row.asset_revision_number == number]
        rows.reverse()
        items = [
            {
                "export_reference": row.export_reference,
                "asset_revision_number": row.asset_revision_number,
                "format": row.format,
                "scale": row.scale,
                "status": row.status,
                "requested_at": row.requested_at,
                "completed_at": row.completed_at,
                "file_checksum": row.file_checksum,
                "failure": row.error.model_dump() if row.error else None,
                "supersede_reason": row.supersede_reason,
            }
            for row in rows[skip : skip + page_size]
        ]
        return {
            "asset_reference": reference,
            "total": len(rows),
            "limit": page_size,
            "offset": skip,
            "items": items,
        }

    @tool
    @_guarded
    def supersede_export(
        self,
        export_reference: str,
        reason: str,
        replacement_export_reference: Optional[str] = None,
    ) -> dict:
        """Retire an export that must not be cited while keeping it readable for audit.

        Args:
            export_reference: Export to retire, e.g. EXP-0007; must be pending,
                completed or failed.
            reason: Why the export is retired, e.g. wrong format or corrupted output;
                trimmed and nonblank.
            replacement_export_reference: Optional existing export reference of the same
                asset that replaces this one.

        Returns:
            The retired export record with status superseded, its recorded checksum and
            timestamps preserved, supersede_reason set and superseded_by set when a
            replacement was named. A replacement is always a new request_asset_export.
        """
        reference = _require_text(export_reference, "export_reference")
        note = _require_clean_text(reason, "reason")
        export = self._export(reference)
        if export.status == "superseded":
            raise _Refusal(
                "invalid_state",
                f"Export {reference} is already superseded",
                "export_reference",
            )
        replacement = None
        if replacement_export_reference is not None:
            replacement = _require_text(
                replacement_export_reference, "replacement_export_reference"
            )
            if replacement == reference:
                raise _Refusal(
                    "invalid_request",
                    "replacement_export_reference must name a different export",
                    "replacement_export_reference",
                )
            other = self._export(replacement)
            if other.asset_reference != export.asset_reference:
                raise _Refusal(
                    "invalid_request",
                    f"Export {replacement} belongs to asset {other.asset_reference}, not "
                    f"{export.asset_reference}",
                    "replacement_export_reference",
                )
        candidate = self.config.model_copy(deep=True)
        target = candidate.export_requests[reference]
        target.status = "superseded"
        target.supersede_reason = note
        target.superseded_by = replacement
        self._commit(candidate)
        return self._export_row(self.config.export_requests[reference])

    @tool
    @_guarded
    def verify_export_checksum(self, export_reference: str, checksum: str) -> dict:
        """Compare a checksum the designer holds against a completed export's file checksum.

        Args:
            export_reference: Completed export being verified, e.g. EXP-0007.
            checksum: SHA-256 checksum (64 hex characters) of the file the designer holds;
                compared case-insensitively.

        Returns:
            export_reference, match (true or false), recorded_checksum and checked_checksum.
            A mismatch changes nothing; supersede the export and request a replacement.
            Pending, failed and superseded exports are refused.
        """
        reference = _require_text(export_reference, "export_reference")
        held = _require_text(checksum, "checksum").strip()
        export = self._export(reference)
        if export.status != "completed":
            raise _Refusal(
                "invalid_state",
                f"Export {reference} is {export.status} and has no delivered file to verify",
                "export_reference",
            )
        recorded = export.file_checksum or ""
        return {
            "export_reference": reference,
            "match": bool(recorded) and recorded.lower() == held.lower(),
            "recorded_checksum": recorded,
            "checked_checksum": held,
        }

    @tool
    @_guarded
    def archive_asset(self, asset_reference: str) -> dict:
        """Retire an asset so it can no longer be revised or exported.

        Args:
            asset_reference: Asset to archive, e.g. AST-2212; must be editable.

        Returns:
            The archived asset header (asset_reference, project_reference, name,
            asset_type, status archived, current_revision_number, revision_count,
            export_count, created_at, updated_at). Revisions and export records stay
            readable but every export of the asset becomes non-citable.
        """
        reference = _require_text(asset_reference, "asset_reference")
        asset = self._asset(reference)
        if asset.status == "archived":
            raise _Refusal(
                "invalid_state",
                f"Asset {reference} is already archived",
                "asset_reference",
            )
        candidate = self.config.model_copy(deep=True)
        target = candidate.assets[reference]
        target.status = "archived"
        target.updated_at = self._now()
        self._commit(candidate)
        stored = self.config.assets[reference]
        return {
            "asset_reference": stored.asset_reference,
            "project_reference": stored.project_reference,
            "name": stored.name,
            "asset_type": stored.asset_type,
            "status": stored.status,
            "current_revision_number": stored.current_revision_number,
            "revision_count": len(self._asset_revisions(reference)),
            "export_count": self._export_count(reference),
            "created_at": stored.created_at,
            "updated_at": stored.updated_at,
        }

    @tool
    @_guarded
    def archive_client_project(self, project_reference: str) -> dict:
        """Retire a client project so no new assets may be filed under it.

        Args:
            project_reference: Project to archive, e.g. PRJ-1043; must be active.

        Returns:
            The archived project header (project_reference, client_business_name,
            contact_name, project_type, status archived, created_at, asset_count). Its
            assets, revisions and exports stay readable; the same business and type may
            then be filed again with create_client_project.
        """
        reference = _require_text(project_reference, "project_reference")
        project = self._project(reference)
        if project.status == "archived":
            raise _Refusal(
                "invalid_state",
                f"Client project {reference} is already archived",
                "project_reference",
            )
        candidate = self.config.model_copy(deep=True)
        candidate.client_projects[reference].status = "archived"
        self._commit(candidate)
        return self._project_row(self.config.client_projects[reference])


def advance(state: dict, new_time: str) -> dict:
    """Move the studio clock forward; no design-library effect is time driven."""
    candidate = DesignLibraryState(**state)
    candidate.current_time = new_time
    return candidate.model_dump()


TOOL_CLASS = DesignLibrary
