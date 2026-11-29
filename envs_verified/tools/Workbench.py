"""Workbench: the analyst's analysis workspace at Bellwether Data Workshop.

One working directory per engagement case holding the files the analyst places
there, plus a synchronous runner that executes the simulated analysis program in
that directory and returns its real exit status, stdout, stderr and the files it
created, changed or deleted.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import re
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

# --------------------------------------------------------------------------- #
# Constants
# --------------------------------------------------------------------------- #

MAX_FILE_BYTES = 1_048_576
MAX_CAPTURE_BYTES = 20_000
CAPTURE_SLICE = 4_000
CAPTURE_MARKER = "... [truncated] ..."

MEDIA_TYPES = ("text/csv", "text/x-python", "image/png", "application/json", "text/plain", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", "application/pdf")
VOID_REASON_CODES = ("wrong_input_file", "wrong_case_reference", "superseded_by_rerun", "abandoned_premise")

RUNNABLE_COMMAND = "python3"
DEFAULT_PROGRAM = "analyze.py"
DEFAULT_INPUT = "input/dwell_by_terminal_reason.csv"
DEFAULT_OUT_DIR = "out"
REQUIRED_COLUMNS = ("terminal", "reason_code", "dwell_hours", "shipment_count")
BLANK_REASON_LABEL = "(blank)"
OUTPUT_CSV = "dwell_by_terminal.csv"
LOG_FILE = "analyze.log"
PNG_MAGIC = b"\x89PNG\r\n\x1a\n"

OPENING_TIME = "2026-07-20T14:00:00+00:00"

ContentKind = Literal["text", "base64"]
XLSX_MEDIA_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
PDF_MEDIA_TYPE = "application/pdf"
MediaType = Literal["text/csv", "text/x-python", "image/png", "application/json", "text/plain", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", "application/pdf"]
Origin = Literal["placed", "generated"]
FileStatus = Literal["placed", "used", "voided"]
RunStatus = Literal["succeeded", "failed", "timed_out"]
ChangeKind = Literal["added", "modified", "deleted"]
StreamName = Literal["stdout", "stderr"]
VoidReasonCode = Literal[
    "wrong_input_file", "wrong_case_reference", "superseded_by_rerun", "abandoned_premise"
]
EventKind = Literal["run_finished", "run_voided", "run_superseded", "file_revision_voided"]


# --------------------------------------------------------------------------- #
# Small pure helpers
# --------------------------------------------------------------------------- #

def _error(code: str, message: str, field: Optional[str] = None) -> dict:
    """Build the native refusal envelope."""
    body: Dict[str, str] = {"code": code, "message": message}
    if field is not None:
        body["field"] = field
    return {"error": body}


def _parse_dt(value: str) -> datetime:
    """Parse an ISO-8601 instant, defaulting to the shared opening instant."""
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (ValueError, TypeError):
        dt = datetime(2026, 7, 20, 14, 0, 0, tzinfo=timezone.utc)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _fmt_dt(dt: datetime) -> str:
    """Render an instant as ISO-8601 UTC with millisecond precision."""
    dt = dt.astimezone(timezone.utc)
    return dt.strftime("%Y-%m-%dT%H:%M:%S.") + "%03dZ" % (dt.microsecond // 1000)


def _sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _clean_path(path: str) -> Optional[str]:
    """Return a clean workspace-relative path, or None when it escapes the root."""
    if not isinstance(path, str):
        return None
    if path == "" or path.startswith("/") or path.endswith("/"):
        return None
    if "\\" in path:
        return None
    segments = path.split("/")
    for segment in segments:
        if segment in ("", ".", ".."):
            return None
    return path


def _infer_media_type(path: str) -> str:
    lowered = path.lower()
    if lowered.endswith(".py"):
        return "text/x-python"
    if lowered.endswith(".csv"):
        return "text/csv"
    if lowered.endswith(".png"):
        return "image/png"
    if lowered.endswith(".json"):
        return "application/json"
    if lowered.endswith(".xlsx"):
        return XLSX_MEDIA_TYPE
    if lowered.endswith(".pdf"):
        return PDF_MEDIA_TYPE
    return "text/plain"


def _fmt_decimal(value: Decimal) -> str:
    """Render a decimal with at most four places and at least two, HALF_UP."""
    quantized = value.quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)
    text = format(quantized, "f")
    if "." in text:
        text = text.rstrip("0")
        if text.endswith("."):
            text += "00"
        elif len(text.split(".")[1]) == 1:
            text += "0"
    return text


def _truncate(text: str):
    """Return (retained text, full byte count, truncated flag)."""
    full = text.encode("utf-8")
    count = len(full)
    if count <= MAX_CAPTURE_BYTES:
        return text, count, False
    return text[:CAPTURE_SLICE] + CAPTURE_MARKER + text[-CAPTURE_SLICE:], count, True


def _as_int(value, field: str, low: int, high: int) -> Optional[int]:
    """Strict integer coercion: bools, strings and floats are refused."""
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    if value < low or value > high:
        return None
    return value


# --------------------------------------------------------------------------- #
# State models
# --------------------------------------------------------------------------- #

class CaseWorkspace(BaseModel):
    case_reference: str = Field(description="Opaque engagement case reference issued by the brief desk.")
    workspace_root: str = Field(description="Path label of the case directory, always cases/<case_reference>/.")
    created_at: str = Field(description="ISO-8601 UTC instant the workspace was created.")
    last_modified_at: str = Field(description="ISO-8601 UTC instant of the most recent placement, run or void.")
    file_count: int = Field(default=0, ge=0, description="Number of paths that currently hold a current, non-voided file.")
    run_count: int = Field(default=0, ge=0, description="Number of analysis runs recorded for the case.")
    last_run_reference: Optional[str] = Field(default=None, description="Most recent run reference, null before the first run.")


class WorkspaceFile(BaseModel):
    file_revision_reference: str = Field(description="Immutable revision identifier in fr_000001 form.")
    case_reference: str = Field(description="Case whose workspace holds the file.")
    relative_path: str = Field(description="Path inside the workspace root.")
    revision_number: int = Field(ge=1, description="1-based revision counter per relative path within the case.")
    content_kind: ContentKind = Field(description="text (UTF-8 text) or base64 (encoded bytes).")
    media_type: MediaType = Field(description="Declared media type of the stored bytes.")
    size_bytes: int = Field(ge=0, description="Decoded byte length of the stored content.")
    sha256: str = Field(description="Hex SHA-256 of the decoded content.")
    content: str = Field(description="Stored bytes as text or base64 per content_kind.")
    origin: Origin = Field(description="placed (written by place_file) or generated (written by a run).")
    source_reference: Optional[str] = Field(default=None, description="Upstream query/calculation reference carried verbatim.")
    status: FileStatus = Field(description="placed, used or voided.")
    is_current: bool = Field(description="True for the newest non-voided revision of a path the workspace still holds.")
    placed_at: str = Field(description="ISO-8601 UTC instant the revision was created.")
    void_reason_code: Optional[VoidReasonCode] = Field(default=None, description="Reason code when voided, else null.")
    voided_at: Optional[str] = Field(default=None, description="ISO-8601 UTC instant of the void, else null.")
    void_note: Optional[str] = Field(default=None, description="Operator note stored with the void, else null.")


class InputManifestEntry(BaseModel):
    relative_path: str = Field(description="Path of the input file inside the workspace root.")
    file_revision_reference: str = Field(description="Revision the run consumed.")
    sha256: str = Field(description="Checksum of that revision at run start.")
    source_reference: Optional[str] = Field(default=None, description="Upstream reference cited by that revision, if any.")


class AnalysisRun(BaseModel):
    run_reference: str = Field(description="Run identifier in run_000001 form, assigned globally in creation order.")
    case_reference: str = Field(description="Case whose workspace was run.")
    attempt_number: int = Field(ge=1, description="1-based position of the run among the case's runs.")
    command_line: str = Field(description="Command plus arguments joined by single spaces.")
    command: str = Field(description="Executable as supplied.")
    args: List[str] = Field(default_factory=list, description="Argument strings as supplied.")
    working_directory: str = Field(description="Always the workspace root cases/<case_reference>/.")
    status: RunStatus = Field(description="succeeded, failed or timed_out.")
    exit_code: int = Field(description="Integer exit status of the finished run.")
    started_at: str = Field(description="ISO-8601 UTC instant the run started.")
    ended_at: str = Field(description="ISO-8601 UTC instant the run finished.")
    duration_ms: int = Field(ge=0, description="Whole milliseconds between start and end.")
    input_manifest: List[InputManifestEntry] = Field(default_factory=list, description="Frozen snapshot of the files the run consumed, ordered by relative_path.")
    change_count: int = Field(default=0, ge=0, description="Number of entries in the run's changed-file list.")
    output_truncated: bool = Field(default=False, description="True when either capture exceeded the retained limit.")
    supersedes_run_reference: Optional[str] = Field(default=None, description="Run this run was intended to replace.")
    superseded_by_run_reference: Optional[str] = Field(default=None, description="Run that actually replaced this one, set only on success.")
    superseded_at: Optional[str] = Field(default=None, description="ISO-8601 UTC instant of supersession, else null.")
    voided: bool = Field(default=False, description="True once void_run retires the run; the record stays readable.")
    void_reason_code: Optional[VoidReasonCode] = Field(default=None, description="Reason code when voided, else null.")
    voided_at: Optional[str] = Field(default=None, description="ISO-8601 UTC instant of the void, else null.")
    void_note: Optional[str] = Field(default=None, description="Operator note stored with the void, else null.")


class RunOutputCapture(BaseModel):
    run_reference: str = Field(description="Run whose output this is.")
    case_reference: str = Field(description="Case of the run.")
    stream: StreamName = Field(description="stdout or stderr.")
    text: str = Field(description="Retained capture text, head and tail when truncated.")
    byte_count: int = Field(ge=0, description="Full byte length of the original stream before truncation.")
    line_count: int = Field(ge=0, description="Number of newline-terminated lines in the original stream.")
    truncated: bool = Field(description="True when byte_count exceeded the retained limit.")
    captured_at: str = Field(description="ISO-8601 UTC instant equal to the run's ended_at.")


class RunFileChange(BaseModel):
    run_reference: str = Field(description="Run that produced the change.")
    relative_path: str = Field(description="Path inside the workspace root.")
    change_kind: ChangeKind = Field(description="added, modified or deleted.")
    size_bytes_after: int = Field(ge=0, description="Byte size after the run, 0 for a deleted path.")
    sha256_after: Optional[str] = Field(default=None, description="SHA-256 after the run, null for a deleted path.")
    file_revision_reference: Optional[str] = Field(default=None, description="Revision created for an added or modified path.")


class RunEvent(BaseModel):
    event_reference: str = Field(description="Event identifier in ev_000001 form.")
    case_reference: str = Field(description="Case the event belongs to.")
    run_reference: Optional[str] = Field(default=None, description="Run the event concerns, if any.")
    event_kind: EventKind = Field(description="What happened.")
    at: str = Field(description="ISO-8601 UTC instant of the event.")
    actor: str = Field(description="Who caused the event.")
    reason_code: Optional[str] = Field(default=None, description="Reason code carried by the event, if any.")
    note: Optional[str] = Field(default=None, description="Free-text note carried by the event, if any.")


class MainModel(BaseModel):
    current_time: str = Field(default=OPENING_TIME, description="Environment clock, ISO-8601 UTC.")
    file_seq: int = Field(default=0, ge=0, description="Last issued file revision sequence number.")
    run_seq: int = Field(default=0, ge=0, description="Last issued run sequence number.")
    event_seq: int = Field(default=0, ge=0, description="Last issued event sequence number.")
    workspaces: Dict[str, CaseWorkspace] = Field(default_factory=dict, description="Case workspaces keyed by case reference.")
    files: Dict[str, WorkspaceFile] = Field(default_factory=dict, description="File revisions keyed by revision reference.")
    runs: Dict[str, AnalysisRun] = Field(default_factory=dict, description="Analysis runs keyed by run reference.")
    captures: Dict[str, RunOutputCapture] = Field(default_factory=dict, description="Captured streams keyed by run and stream.")
    changes: Dict[str, RunFileChange] = Field(default_factory=dict, description="Run file changes keyed by run and path.")
    events: Dict[str, RunEvent] = Field(default_factory=dict, description="Append-only run and revision audit events.")


AUTHORING_POLICY = {
    "seed": ["/workspaces", "/files"],
    "advance": [],
    "protected": ["/runs", "/captures", "/changes", "/events"],
    "collections": {
        "/workspaces": {"key": "case_reference"},
        "/files": {"key": "file_revision_reference", "counter": "/file_seq", "counter_prefix": "fr_"},
        "/runs": {"key": "run_reference", "counter": "/run_seq", "counter_prefix": "run_"},
        "/events": {"key": "event_reference", "counter": "/event_seq", "counter_prefix": "ev_"},
    },
}


# --------------------------------------------------------------------------- #
# Environment
# --------------------------------------------------------------------------- #

class Workbench:
    """The analyst's analysis workspace for Bellwether Data Workshop cases."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)
        self._running_cases: List[str] = []

    # ----------------------------------------------------------- clock
    def _now(self) -> datetime:
        return _parse_dt(self.config.current_time)

    def _now_iso(self) -> str:
        return _fmt_dt(self._now())

    # ----------------------------------------------------------- lookups
    def _ws(self, cfg: MainModel, case_reference: str) -> Optional[CaseWorkspace]:
        return cfg.workspaces.get(case_reference)

    def _files_of(self, cfg: MainModel, case_reference: str) -> List[WorkspaceFile]:
        return [f for f in cfg.files.values() if f.case_reference == case_reference]

    def _current_map(self, cfg: MainModel, case_reference: str) -> Dict[str, WorkspaceFile]:
        current: Dict[str, WorkspaceFile] = {}
        for f in self._files_of(cfg, case_reference):
            if f.is_current and f.status != "voided":
                current[f.relative_path] = f
        return current

    def _current(self, cfg: MainModel, case_reference: str, path: str) -> Optional[WorkspaceFile]:
        return self._current_map(cfg, case_reference).get(path)

    def _recompute_file_count(self, cfg: MainModel, case_reference: str) -> int:
        count = len(self._current_map(cfg, case_reference))
        ws = self._ws(cfg, case_reference)
        if ws is not None:
            ws.file_count = count
        return count

    # ----------------------------------------------------------- allocators
    def _next_file_ref(self, cfg: MainModel) -> str:
        n = cfg.file_seq
        while True:
            n += 1
            ref = "fr_%06d" % n
            if ref not in cfg.files:
                break
        cfg.file_seq = n
        return ref

    def _next_run_ref(self, cfg: MainModel) -> str:
        n = cfg.run_seq
        while True:
            n += 1
            ref = "run_%06d" % n
            if ref not in cfg.runs:
                break
        cfg.run_seq = n
        return ref

    def _next_event_ref(self, cfg: MainModel) -> str:
        n = cfg.event_seq
        while True:
            n += 1
            ref = "ev_%06d" % n
            if ref not in cfg.events:
                break
        cfg.event_seq = n
        return ref

    def _add_event(self, cfg: MainModel, case_reference: str, run_reference: Optional[str],
                   kind: str, at: str, reason_code: Optional[str] = None,
                   note: Optional[str] = None) -> None:
        ref = self._next_event_ref(cfg)
        cfg.events[ref] = RunEvent(
            event_reference=ref,
            case_reference=case_reference,
            run_reference=run_reference,
            event_kind=kind,
            at=at,
            actor="analyst",
            reason_code=reason_code,
            note=note,
        )

    # ----------------------------------------------------------- derived pointers
    def _current_successful(self, cfg: MainModel, case_reference: str) -> Optional[str]:
        candidates = [
            r for r in cfg.runs.values()
            if r.case_reference == case_reference
            and r.status == "succeeded"
            and not r.voided
            and r.superseded_by_run_reference is None
        ]
        candidates.sort(key=lambda r: r.attempt_number, reverse=True)
        for run in candidates:
            ok = True
            for entry in run.input_manifest:
                rev = cfg.files.get(entry.file_revision_reference)
                if rev is None:
                    ok = False
                    break
                if rev.origin == "placed" and (not rev.is_current or rev.status == "voided"):
                    ok = False
                    break
            if ok:
                return run.run_reference
        return None

    # ----------------------------------------------------------- serializers
    def _file_view(self, f: WorkspaceFile) -> dict:
        return {
            "file_revision_reference": f.file_revision_reference,
            "case_reference": f.case_reference,
            "relative_path": f.relative_path,
            "revision_number": f.revision_number,
            "content_kind": f.content_kind,
            "media_type": f.media_type,
            "size_bytes": f.size_bytes,
            "sha256": f.sha256,
            "origin": f.origin,
            "source_reference": f.source_reference,
            "status": f.status,
            "is_current": f.is_current,
            "placed_at": f.placed_at,
            "void_reason_code": f.void_reason_code,
            "voided_at": f.voided_at,
            "void_note": f.void_note,
        }

    def _workspace_view(self, cfg: MainModel, ws: CaseWorkspace) -> dict:
        current = self._current_map(cfg, ws.case_reference)
        files = []
        for path in sorted(current):
            rev = current[path]
            files.append({
                "name": path.split("/")[-1],
                "relative_path": path,
                "type": "file",
                "size_bytes": rev.size_bytes,
                "media_type": rev.media_type,
                "sha256": rev.sha256,
                "revision_number": rev.revision_number,
                "file_revision_reference": rev.file_revision_reference,
                "origin": rev.origin,
                "source_reference": rev.source_reference,
                "status": rev.status,
                "placed_at": rev.placed_at,
                "last_modified_at": rev.placed_at,
            })
        return {
            "case_reference": ws.case_reference,
            "workspace_root": ws.workspace_root,
            "created_at": ws.created_at,
            "last_modified_at": ws.last_modified_at,
            "file_count": len(current),
            "run_count": ws.run_count,
            "last_run_reference": ws.last_run_reference,
            "current_successful_run_reference": self._current_successful(cfg, ws.case_reference),
            "files": files,
        }

    def _changes_of(self, cfg: MainModel, run_reference: str) -> List[RunFileChange]:
        rows = [c for c in cfg.changes.values() if c.run_reference == run_reference]
        rows.sort(key=lambda c: c.relative_path)
        return rows

    def _capture_of(self, cfg: MainModel, run_reference: str, stream: str) -> Optional[RunOutputCapture]:
        return cfg.captures.get("%s:%s" % (run_reference, stream))

    def _capture_meta(self, cfg: MainModel, run_reference: str) -> List[dict]:
        metas = []
        for stream in ("stdout", "stderr"):
            cap = self._capture_of(cfg, run_reference, stream)
            if cap is None:
                metas.append({"stream": stream, "byte_count": 0, "line_count": 0, "truncated": False})
            else:
                metas.append({
                    "stream": cap.stream,
                    "byte_count": cap.byte_count,
                    "line_count": cap.line_count,
                    "truncated": cap.truncated,
                })
        return metas

    def _run_view(self, cfg: MainModel, run: AnalysisRun, with_captures: bool = True) -> dict:
        view = {
            "run_reference": run.run_reference,
            "case_reference": run.case_reference,
            "attempt_number": run.attempt_number,
            "command_line": run.command_line,
            "command": run.command,
            "args": list(run.args),
            "working_directory": run.working_directory,
            "status": run.status,
            "exit_code": run.exit_code,
            "started_at": run.started_at,
            "ended_at": run.ended_at,
            "duration_ms": run.duration_ms,
            "input_manifest": [
                {
                    "relative_path": e.relative_path,
                    "file_revision_reference": e.file_revision_reference,
                    "sha256": e.sha256,
                    "source_reference": e.source_reference,
                }
                for e in run.input_manifest
            ],
            "changes": [
                {
                    "relative_path": c.relative_path,
                    "change_kind": c.change_kind,
                    "size_bytes_after": c.size_bytes_after,
                    "sha256_after": c.sha256_after,
                    "file_revision_reference": c.file_revision_reference,
                }
                for c in self._changes_of(cfg, run.run_reference)
            ],
            "change_count": run.change_count,
            "output_truncated": run.output_truncated,
            "supersedes_run_reference": run.supersedes_run_reference,
            "superseded_by_run_reference": run.superseded_by_run_reference,
            "superseded_at": run.superseded_at,
            "voided": run.voided,
            "void_reason_code": run.void_reason_code,
            "voided_at": run.voided_at,
            "void_note": run.void_note,
        }
        if with_captures:
            view["captures"] = self._capture_meta(cfg, run.run_reference)
        return view

    # ----------------------------------------------------------- case validation
    def _case_refusal(self, case_reference) -> Optional[dict]:
        if not isinstance(case_reference, str) or case_reference.strip() == "":
            return _error(
                "case_reference_invalid",
                "A non-blank case reference issued by the brief desk is required.",
                "case_reference",
            )
        return None

    def _workspace_refusal(self, cfg: MainModel, case_reference: str) -> Optional[dict]:
        if self._ws(cfg, case_reference) is None:
            return _error(
                "workspace_not_found",
                "No workspace exists for case reference %s." % case_reference,
                "case_reference",
            )
        return None

    # =====================================================================
    # Discovery and reads
    # =====================================================================
    @tool
    def list_workspaces(
        self,
        case_reference_prefix: Optional[str] = None,
        limit: int = 20,
    ) -> dict:
        """Lists the case working directories that exist in this workspace registry.

        Args:
            case_reference_prefix: Case-insensitive prefix filter on case_reference,
                e.g. "HAL-"; omitted or empty matches every workspace.
            limit: Maximum workspaces returned, 1-100; default 20.

        Returns:
            ``workspaces`` sorted by created_at ascending, each with its root path,
            counters, last run and derived current successful run, plus
            ``total_count`` of matches before the limit.
        """
        bounded = _as_int(limit, "limit", 1, 100)
        if bounded is None:
            return _error("invalid_argument", "limit must be an integer from 1 to 100.", "limit")
        if case_reference_prefix is not None and not isinstance(case_reference_prefix, str):
            return _error("invalid_argument", "case_reference_prefix must be a string.", "case_reference_prefix")

        cfg = self.config
        prefix = (case_reference_prefix or "").lower()
        matched = [
            ws for ws in cfg.workspaces.values()
            if ws.case_reference.lower().startswith(prefix)
        ]
        matched.sort(key=lambda w: (w.created_at, w.case_reference))
        rows = []
        for ws in matched[:bounded]:
            view = self._workspace_view(cfg, ws)
            rows.append({
                "case_reference": view["case_reference"],
                "workspace_root": view["workspace_root"],
                "created_at": view["created_at"],
                "last_modified_at": view["last_modified_at"],
                "file_count": view["file_count"],
                "run_count": view["run_count"],
                "last_run_reference": view["last_run_reference"],
                "current_successful_run_reference": view["current_successful_run_reference"],
            })
        return {"workspaces": rows, "total_count": len(matched)}

    @tool
    def get_workspace(self, case_reference: str) -> dict:
        """Reads one case working directory and the current revision of every file in it.

        Args:
            case_reference: Opaque case reference issued by the brief desk, e.g.
                HAL-2026-Q2-001; the workspace key.

        Returns:
            The workspace root, counters, last run and derived
            ``current_successful_run_reference``, plus ``files`` listing the current
            revision per relative path that a run would consume.
        """
        refusal = self._case_refusal(case_reference)
        if refusal is not None:
            return refusal
        cfg = self.config
        refusal = self._workspace_refusal(cfg, case_reference)
        if refusal is not None:
            return refusal
        return self._workspace_view(cfg, cfg.workspaces[case_reference])

    @tool
    def place_file(
        self,
        case_reference: str,
        relative_path: str,
        content: str,
        content_kind: Literal["text", "base64"] = "text",
        media_type: Optional[Literal["text/csv", "text/x-python", "image/png", "application/json", "text/plain", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", "application/pdf"]] = None,
        source_reference: Optional[str] = None,
    ) -> dict:
        """Writes an analyst-supplied file into the case directory, appending a revision.

        Creates the workspace on first use and never overwrites an earlier revision:
        placing the same relative_path again adds revision_number max+1 and makes it
        current, so a run that consumed an earlier revision keeps its own manifest.

        Args:
            case_reference: Case reference the file belongs to; the workspace is
                created under cases/<case_reference>/ if absent.
            relative_path: Path inside the workspace root, e.g. analyze.py or
                input/dwell_by_terminal_reason.csv; forward slashes, no leading slash,
                no '..'.
            content: File bytes as UTF-8 text when content_kind is text, base64 when it
                is base64.
            content_kind: text or base64; default text.
            media_type: One of text/csv, text/x-python, image/png, application/json,
                text/plain; omitted infers it from the extension.
            source_reference: Upstream reference the values came from, e.g. a query
                version or calculator reference; carried verbatim into run manifests.

        Returns:
            ``workspace_created``, ``previous_revision_number`` and the new ``file``
            revision with its sha256, size, media type and status ``placed``.
        """
        refusal = self._case_refusal(case_reference)
        if refusal is not None:
            return refusal
        path = _clean_path(relative_path)
        if path is None:
            return _error(
                "path_outside_workspace",
                "relative_path must be a non-empty path inside the workspace root with no leading slash, trailing slash or '..' segment.",
                "relative_path",
            )
        if content_kind not in ("text", "base64"):
            return _error("invalid_argument", "content_kind must be text or base64.", "content_kind")
        if not isinstance(content, str):
            return _error("invalid_argument", "content must be a string.", "content")
        if content == "":
            return _error("invalid_argument", "content must not be empty.", "content")
        if media_type is not None and media_type not in MEDIA_TYPES:
            return _error(
                "invalid_argument",
                "media_type must be one of text/csv, text/x-python, image/png, application/json, text/plain, application/vnd.openxmlformats-officedocument.spreadsheetml.sheet, application/pdf.",
                "media_type",
            )
        if source_reference is not None and not isinstance(source_reference, str):
            return _error("invalid_argument", "source_reference must be a string when supplied.", "source_reference")

        if content_kind == "text":
            data = content.encode("utf-8")
        else:
            try:
                data = base64.b64decode(content.encode("ascii"), validate=True)
            except (binascii.Error, ValueError, UnicodeEncodeError):
                return _error("invalid_argument", "content is not valid base64 for content_kind base64.", "content")
            if not data:
                return _error("invalid_argument", "content must not be empty.", "content")
        if len(data) > MAX_FILE_BYTES:
            return _error(
                "output_limit_exceeded",
                "Decoded content is %d bytes; the per-file limit is %d bytes." % (len(data), MAX_FILE_BYTES),
                "content",
            )

        cfg = self.config.model_copy(deep=True)
        now = self._now_iso()
        created = False
        ws = cfg.workspaces.get(case_reference)
        if ws is None:
            created = True
            ws = CaseWorkspace(
                case_reference=case_reference,
                workspace_root="cases/%s/" % case_reference,
                created_at=now,
                last_modified_at=now,
                file_count=0,
                run_count=0,
                last_run_reference=None,
            )
            cfg.workspaces[case_reference] = ws

        existing = [f for f in self._files_of(cfg, case_reference) if f.relative_path == path]
        previous_revision = max((f.revision_number for f in existing), default=0)
        for f in existing:
            if f.is_current:
                f.is_current = False

        ref = self._next_file_ref(cfg)
        revision = WorkspaceFile(
            file_revision_reference=ref,
            case_reference=case_reference,
            relative_path=path,
            revision_number=previous_revision + 1,
            content_kind=content_kind,
            media_type=media_type or _infer_media_type(path),
            size_bytes=len(data),
            sha256=_sha256_hex(data),
            content=content,
            origin="placed",
            source_reference=source_reference,
            status="placed",
            is_current=True,
            placed_at=now,
        )
        cfg.files[ref] = revision
        ws.last_modified_at = now
        self._recompute_file_count(cfg, case_reference)

        MainModel(**cfg.model_dump())
        self.config = cfg
        return {
            "workspace_created": created,
            "previous_revision_number": previous_revision if previous_revision else None,
            "file": self._file_view(revision),
        }

    @tool
    def get_file(
        self,
        case_reference: str,
        relative_path: str,
        revision_number: Optional[int] = None,
    ) -> dict:
        """Reads one file revision's content and metadata, current revision by default.

        Args:
            case_reference: Case whose workspace holds the file.
            relative_path: Path inside the workspace root, e.g. analyze.py or
                out/dwell_by_terminal.csv.
            revision_number: Specific revision to read, 1-based; omitted reads the
                current revision.

        Returns:
            The revision's ``content`` in its stored kind (text or base64) with size,
            sha256, media type, origin, source_reference, status, is_current and, when
            the revision was voided, its void reason and ``void_note``.
        """
        refusal = self._case_refusal(case_reference)
        if refusal is not None:
            return refusal
        path = _clean_path(relative_path)
        if path is None:
            return _error(
                "path_outside_workspace",
                "relative_path must be a path inside the workspace root.",
                "relative_path",
            )
        cfg = self.config
        refusal = self._workspace_refusal(cfg, case_reference)
        if refusal is not None:
            return refusal
        if revision_number is not None:
            number = _as_int(revision_number, "revision_number", 1, 10 ** 9)
            if number is None:
                return _error("invalid_argument", "revision_number must be an integer of at least 1.", "revision_number")
            revisions = [
                f for f in self._files_of(cfg, case_reference)
                if f.relative_path == path and f.revision_number == number
            ]
            if not revisions:
                if not [f for f in self._files_of(cfg, case_reference) if f.relative_path == path]:
                    return _error("file_not_found", "No file exists at %s in this workspace." % path, "relative_path")
                return _error(
                    "revision_not_found",
                    "No revision %d exists for %s; use list_file_revisions to see the revisions that do." % (number, path),
                    "revision_number",
                )
            revision = revisions[0]
        else:
            revision = self._current(cfg, case_reference, path)
            if revision is None:
                return _error("file_not_found", "No current file exists at %s in this workspace." % path, "relative_path")
        view = self._file_view(revision)
        view["content"] = revision.content
        return view

    @tool
    def list_file_revisions(self, case_reference: str, relative_path: str) -> dict:
        """Lists every revision ever placed or generated at one path, newest first.

        Args:
            case_reference: Case whose workspace holds the file.
            relative_path: Path whose revision history is requested, e.g.
                input/dwell_by_terminal_reason.csv.

        Returns:
            ``revisions`` newest first with status, origin, sha256, size, source
            reference, placed_at, void reason code, ``void_note``, a ``superseded`` flag
            and ``revision_count``.
        """
        refusal = self._case_refusal(case_reference)
        if refusal is not None:
            return refusal
        path = _clean_path(relative_path)
        if path is None:
            return _error(
                "path_outside_workspace",
                "relative_path must be a path inside the workspace root.",
                "relative_path",
            )
        cfg = self.config
        refusal = self._workspace_refusal(cfg, case_reference)
        if refusal is not None:
            return refusal
        revisions = [f for f in self._files_of(cfg, case_reference) if f.relative_path == path]
        if not revisions:
            return _error("file_not_found", "No file exists at %s in this workspace." % path, "relative_path")
        revisions.sort(key=lambda f: f.revision_number, reverse=True)
        rows = []
        for rev in revisions:
            rows.append({
                "revision_number": rev.revision_number,
                "file_revision_reference": rev.file_revision_reference,
                "sha256": rev.sha256,
                "size_bytes": rev.size_bytes,
                "content_kind": rev.content_kind,
                "media_type": rev.media_type,
                "origin": rev.origin,
                "source_reference": rev.source_reference,
                "status": rev.status,
                "is_current": rev.is_current,
                "superseded": not rev.is_current,
                "void_reason_code": rev.void_reason_code,
                "voided_at": rev.voided_at,
                "void_note": rev.void_note,
                "placed_at": rev.placed_at,
            })
        return {
            "case_reference": case_reference,
            "relative_path": path,
            "revision_count": len(rows),
            "revisions": rows,
        }

    @tool
    def void_file_revision(
        self,
        case_reference: str,
        relative_path: str,
        revision_number: int,
        reason_code: Literal["wrong_input_file", "wrong_case_reference", "superseded_by_rerun", "abandoned_premise"],
        note: Optional[str] = None,
    ) -> dict:
        """Voids one placed file revision that no run has consumed yet, with a reason.

        Args:
            case_reference: Case whose workspace holds the revision.
            relative_path: Path of the revision to void.
            revision_number: 1-based revision number to void.
            reason_code: wrong_input_file, wrong_case_reference, superseded_by_rerun or
                abandoned_premise.
            note: Optional operator note stored with the void, e.g. 'Superior rows
                carried DUL'.

        Returns:
            The voided revision's status, void reason and instant, plus
            ``current_revision_number`` for that path (null when nothing is current).
        """
        refusal = self._case_refusal(case_reference)
        if refusal is not None:
            return refusal
        path = _clean_path(relative_path)
        if path is None:
            return _error(
                "path_outside_workspace",
                "relative_path must be a path inside the workspace root.",
                "relative_path",
            )
        number = _as_int(revision_number, "revision_number", 1, 10 ** 9)
        if number is None:
            return _error("invalid_argument", "revision_number must be an integer of at least 1.", "revision_number")
        if reason_code not in VOID_REASON_CODES:
            return _error(
                "invalid_argument",
                "reason_code must be one of wrong_input_file, wrong_case_reference, superseded_by_rerun, abandoned_premise.",
                "reason_code",
            )
        if note is not None and not isinstance(note, str):
            return _error("invalid_argument", "note must be a string when supplied.", "note")
        cfg = self.config
        refusal = self._workspace_refusal(cfg, case_reference)
        if refusal is not None:
            return refusal
        target = None
        for f in self._files_of(cfg, case_reference):
            if f.relative_path == path and f.revision_number == number:
                target = f
                break
        if target is None:
            if not [f for f in self._files_of(cfg, case_reference) if f.relative_path == path]:
                return _error("file_not_found", "No file exists at %s in this workspace." % path, "relative_path")
            return _error(
                "revision_not_found",
                "No revision %d exists for %s." % (number, path),
                "revision_number",
            )
        if target.origin == "generated" or target.status == "used":
            return _error(
                "revision_immutable",
                "Revision %d of %s has been consumed by a run and is immutable; place a new revision and run again." % (number, path),
                "revision_number",
            )
        if target.status == "voided":
            return _error(
                "revision_already_voided",
                "Revision %d of %s is already voided." % (number, path),
                "revision_number",
            )

        work = cfg.model_copy(deep=True)
        now = self._now_iso()
        rev = None
        for f in work.files.values():
            if f.file_revision_reference == target.file_revision_reference:
                rev = f
                break
        rev.status = "voided"
        rev.is_current = False
        rev.void_reason_code = reason_code
        rev.voided_at = now
        rev.void_note = note
        ws = work.workspaces[case_reference]
        ws.last_modified_at = now
        self._recompute_file_count(work, case_reference)
        self._add_event(work, case_reference, None, "file_revision_voided", now, reason_code, note)

        MainModel(**work.model_dump())
        self.config = work
        current = self._current(work, case_reference, path)
        return {
            "case_reference": case_reference,
            "relative_path": path,
            "revision_number": rev.revision_number,
            "file_revision_reference": rev.file_revision_reference,
            "status": rev.status,
            "is_current": rev.is_current,
            "void_reason_code": rev.void_reason_code,
            "voided_at": rev.voided_at,
            "note": note,
            "current_revision_number": current.revision_number if current else None,
        }

    # =====================================================================
    # Simulated analysis program
    # =====================================================================
    @staticmethod
    def _file_bytes(rev: WorkspaceFile) -> bytes:
        if rev.content_kind == "base64":
            try:
                return base64.b64decode(rev.content.encode("ascii"), validate=True)
            except (binascii.Error, ValueError, UnicodeEncodeError):
                return b""
        return rev.content.encode("utf-8")

    @staticmethod
    def _slug(terminal: str) -> str:
        cleaned = re.sub(r"[^A-Za-z0-9_-]", "_", terminal)
        return cleaned or "blank"

    @staticmethod
    def _outcome(exit_code: int, stdout: str, stderr: str, duration_ms: int,
                 generated: Optional[Dict[str, tuple]] = None,
                 deleted: Optional[List[str]] = None) -> dict:
        return {
            "exit_code": exit_code,
            "stdout": stdout,
            "stderr": stderr,
            "duration_ms": duration_ms,
            "generated": generated or {},
            "deleted": sorted(deleted or []),
        }

    @staticmethod
    def _wmean(total: Decimal, count: int) -> Decimal:
        if count <= 0:
            return Decimal(0)
        return total / Decimal(count)

    def _simulate(self, current: Dict[str, WorkspaceFile], run_ref: str, program: str,
                  option_args: List[str], timeout_seconds: int, started_iso: str) -> dict:
        """Run the documented analysis-program contract over the frozen snapshot."""
        input_path = DEFAULT_INPUT
        out_dir = DEFAULT_OUT_DIR
        fail_on_empty = False
        i = 0
        while i < len(option_args):
            token = option_args[i]
            if token in ("--input", "--out-dir"):
                if i + 1 >= len(option_args):
                    return self._outcome(
                        2, "", "%s: option %s requires a value\n" % (program, token), 300)
                value = option_args[i + 1]
                cleaned = _clean_path(value)
                if cleaned is None:
                    return self._outcome(
                        2, "",
                        "%s: option %s value '%s' is not a path inside the workspace root\n" % (program, token, value),
                        300)
                if token == "--input":
                    input_path = cleaned
                else:
                    out_dir = cleaned
                i += 2
            elif token == "--fail-on-empty":
                fail_on_empty = True
                i += 1
            else:
                return self._outcome(
                    2, "", "%s: unknown option '%s'\n" % (program, token), 300)

        source = current.get(input_path)
        if source is None:
            return self._outcome(
                2, "",
                "%s: cannot open input file '%s': No such file or directory\n" % (program, input_path),
                300)
        try:
            text = self._file_bytes(source).decode("utf-8")
        except UnicodeDecodeError:
            return self._outcome(
                3, "", "%s: input '%s' is not valid UTF-8 text\n" % (program, input_path), 300)

        lines = [ln.rstrip("\r") for ln in text.split("\n")]
        while lines and lines[-1] == "":
            lines.pop()
        if not lines:
            return self._outcome(
                1, "",
                "%s: missing required column 'terminal' in '%s' (the input is empty)\n" % (program, input_path),
                300)
        header = [h.strip() for h in lines[0].split(",")]
        for column in REQUIRED_COLUMNS:
            if column not in header:
                return self._outcome(
                    1, "",
                    "%s: missing required column '%s' in '%s' (found: %s)\n" % (
                        program, column, input_path, ",".join(header)),
                    300)

        positions = {name: header.index(name) for name in REQUIRED_COLUMNS}
        rows: List[tuple] = []
        for offset, raw in enumerate(lines[1:], start=2):
            if raw.strip() == "":
                continue
            fields = raw.split(",")

            def pick(name: str) -> str:
                pos = positions[name]
                return fields[pos].strip() if pos < len(fields) else ""

            terminal = pick("terminal")
            reason = pick("reason_code")
            dwell_raw = pick("dwell_hours")
            count_raw = pick("shipment_count")
            parsed = 300 + 40 * len(rows)
            if terminal == "":
                return self._outcome(
                    3, "", "%s: line %d: terminal is blank\n" % (program, offset), parsed)
            try:
                dwell = Decimal(dwell_raw)
                if not dwell.is_finite():
                    raise InvalidOperation
            except (InvalidOperation, ValueError, ArithmeticError):
                return self._outcome(
                    3, "",
                    "%s: line %d: dwell_hours '%s' is not a number\n" % (program, offset, dwell_raw),
                    parsed)
            try:
                count_dec = Decimal(count_raw)
                if not count_dec.is_finite() or count_dec != count_dec.to_integral_value() or count_dec < 0:
                    raise InvalidOperation
            except (InvalidOperation, ValueError, ArithmeticError):
                return self._outcome(
                    3, "",
                    "%s: line %d: shipment_count '%s' is not a non-negative integer\n" % (
                        program, offset, count_raw),
                    parsed)
            rows.append((terminal, reason or BLANK_REASON_LABEL, dwell, int(count_dec)))

        if not rows and fail_on_empty:
            return self._outcome(
                2, "",
                "%s: input '%s' has no data rows and --fail-on-empty was requested\n" % (program, input_path),
                300)

        group_sums: Dict[tuple, List] = {}
        for terminal, reason, dwell, count in rows:
            key = (terminal, reason)
            if key not in group_sums:
                group_sums[key] = [Decimal(0), 0]
            group_sums[key][0] = group_sums[key][0] + dwell * count
            group_sums[key][1] = group_sums[key][1] + count

        terminal_sums: Dict[str, List] = {}
        for (terminal, _reason), (weighted, total) in group_sums.items():
            if terminal not in terminal_sums:
                terminal_sums[terminal] = [Decimal(0), 0]
            terminal_sums[terminal][0] = terminal_sums[terminal][0] + weighted
            terminal_sums[terminal][1] = terminal_sums[terminal][1] + total

        csv_lines = ["terminal,reason_code,dwell_hours,shipment_count,weighted_dwell_hours"]
        for key in sorted(group_sums):
            terminal, reason = key
            weighted, total = group_sums[key]
            terminal_weighted, terminal_total = terminal_sums[terminal]
            csv_lines.append("%s,%s,%s,%d,%s" % (
                terminal,
                reason,
                _fmt_decimal(self._wmean(weighted, total)),
                total,
                _fmt_decimal(self._wmean(terminal_weighted, terminal_total)),
            ))

        generated: Dict[str, tuple] = {}
        csv_text = "\n".join(csv_lines) + "\n"
        generated["%s/%s" % (out_dir, OUTPUT_CSV)] = (csv_text.encode("utf-8"), "text/csv")

        terminals = sorted(terminal_sums)
        for terminal in terminals:
            weighted, total = terminal_sums[terminal]
            payload = ("PNG chart terminal=%s weighted_dwell_hours=%s shipments=%d\n" % (
                terminal, _fmt_decimal(self._wmean(weighted, total)), total)).encode("utf-8")
            generated["%s/dwell_%s.png" % (out_dir, self._slug(terminal))] = (
                PNG_MAGIC + b"IHDR" + payload, "image/png")

        log_path = "%s/%s" % (out_dir, LOG_FILE)
        prior = ""
        if log_path in current:
            try:
                prior = self._file_bytes(current[log_path]).decode("utf-8")
            except UnicodeDecodeError:
                prior = ""
        xlsx_path = "%s/dwell_summary.xlsx" % out_dir
        xlsx_bytes = b"PK\x03\x04" + ("XLSX workbook run=%s terminals=%s\n%s" % (run_ref, ",".join(terminals), csv_text)).encode("utf-8")
        generated[xlsx_path] = (xlsx_bytes, XLSX_MEDIA_TYPE)
        pdf_path = "%s/dwell_report.pdf" % out_dir
        pdf_bytes = ("%%PDF-1.4\n%% Dwell report run=%s terminals=%s rows=%d\n%%%%EOF\n" % (run_ref, ",".join(terminals), len(rows))).encode("utf-8")
        generated[pdf_path] = (pdf_bytes, PDF_MEDIA_TYPE)

        log_line = "[%s] %s program=%s input=%s rows=%d\n" % (
            started_iso, run_ref, program, input_path, len(rows))
        generated[log_path] = ((prior + log_line).encode("utf-8"), "text/plain")

        deleted = [
            path for path in current
            if path.startswith(out_dir + "/dwell_") and path.endswith(".png") and path not in generated
        ]

        stdout_lines = ["parsed %d rows from %s" % (len(rows), input_path)]
        stdout_lines.append("wrote %s/%s (%d rows)" % (out_dir, OUTPUT_CSV, len(csv_lines) - 1))
        for terminal in terminals:
            stdout_lines.append("wrote %s/dwell_%s.png" % (out_dir, self._slug(terminal)))
        stdout_lines.append("wrote %s" % xlsx_path)
        stdout_lines.append("wrote %s" % pdf_path)
        stdout = "\n".join(stdout_lines) + "\n"

        duration_ms = 300 + 40 * len(rows)
        return self._outcome(0, stdout, "", duration_ms, generated, deleted)

    # =====================================================================
    # Runs
    # =====================================================================
    def _store_capture(self, cfg: MainModel, run_reference: str, case_reference: str,
                       stream: str, text: str, captured_at: str) -> bool:
        retained, byte_count, truncated = _truncate(text)
        cfg.captures["%s:%s" % (run_reference, stream)] = RunOutputCapture(
            run_reference=run_reference,
            case_reference=case_reference,
            stream=stream,
            text=retained,
            byte_count=byte_count,
            line_count=text.count("\n"),
            truncated=truncated,
            captured_at=captured_at,
        )
        return truncated

    @tool
    def run_analysis(
        self,
        case_reference: str,
        command: str,
        args: List[str],
        timeout_seconds: int = 60,
        supersedes_run_reference: Optional[str] = None,
    ) -> dict:
        """Runs the analysis program in the case working directory and returns the finished run.

        The run freezes the case's current file revisions as its input manifest, then
        executes synchronously: exit 0 writes out/dwell_by_terminal.csv plus one
        dwell_<TERMINAL>.png per terminal and appends out/analyze.log; a missing or
        renamed expected column exits 1 with the column named on stderr; a missing
        input or unknown option exits 2; a malformed data row exits 3; a command other
        than python3 is recorded as a failed run with exit 127. A run whose derived
        duration exceeds timeout_seconds is recorded as timed_out with exit 124, writes
        no files and its capture says so.

        Args:
            case_reference: Case whose workspace is the working directory.
            command: Executable; only python3 runs the simulated analysis program, any
                other value is recorded as a failed run with exit 127.
            args: Arguments after the executable; the first is the program file inside
                the workspace, e.g. ["analyze.py", "--input",
                "input/dwell_by_terminal_reason.csv", "--out-dir", "out"]. Only
                --input, --out-dir and --fail-on-empty are accepted.
            timeout_seconds: Simulated run budget in seconds, 1-600; a run whose derived
                duration exceeds it is recorded as timed_out with exit 124. Default 60.
            supersedes_run_reference: Earlier run of the same case this attempt
                replaces; it is marked superseded only if this run succeeds.

        Returns:
            The finished run with status, exit_code, timings, input manifest, stdout and
            stderr text, the changed-file list and its supersession links.
        """
        refusal = self._case_refusal(case_reference)
        if refusal is not None:
            return refusal
        budget = _as_int(timeout_seconds, "timeout_seconds", 1, 600)
        if budget is None:
            return _error(
                "invalid_argument",
                "timeout_seconds must be an integer from 1 to 600.",
                "timeout_seconds",
            )
        if not isinstance(command, str) or command.strip() == "":
            return _error("invalid_argument", "command must be a non-empty string.", "command")
        if not isinstance(args, list) or any(not isinstance(a, str) for a in args):
            return _error("invalid_argument", "args must be a list of strings.", "args")
        if supersedes_run_reference is not None and not isinstance(supersedes_run_reference, str):
            return _error(
                "invalid_argument",
                "supersedes_run_reference must be a string when supplied.",
                "supersedes_run_reference",
            )

        cfg = self.config
        refusal = self._workspace_refusal(cfg, case_reference)
        if refusal is not None:
            return refusal
        if case_reference in self._running_cases:
            return _error(
                "run_in_progress",
                "Another analysis run for case %s is still executing." % case_reference,
                "case_reference",
            )
        if supersedes_run_reference is not None:
            prior = cfg.runs.get(supersedes_run_reference)
            if prior is None or prior.case_reference != case_reference:
                return _error(
                    "invalid_argument",
                    "supersedes_run_reference must name an existing run of this case.",
                    "supersedes_run_reference",
                )

        program = args[0] if args else DEFAULT_PROGRAM
        program_path = _clean_path(program)
        runnable = command == RUNNABLE_COMMAND
        if runnable:
            if program_path is None:
                return _error(
                    "path_outside_workspace",
                    "The program path must be a path inside the workspace root.",
                    "args",
                )
            if program_path not in self._current_map(cfg, case_reference):
                return _error(
                    "command_not_found",
                    "No current file exists at %s in workspace %s; place the program file before running it." % (
                        program_path, case_reference),
                    "args",
                )

        work = cfg.model_copy(deep=True)
        ws = work.workspaces[case_reference]
        started = self._now()
        started_iso = _fmt_dt(started)
        current = self._current_map(work, case_reference)
        manifest = [
            InputManifestEntry(
                relative_path=path,
                file_revision_reference=current[path].file_revision_reference,
                sha256=current[path].sha256,
                source_reference=current[path].source_reference,
            )
            for path in sorted(current)
        ]
        run_ref = self._next_run_ref(work)

        self._running_cases.append(case_reference)
        try:
            if runnable:
                outcome = self._simulate(current, run_ref, program_path, list(args[1:]), budget, started_iso)
            else:
                outcome = self._outcome(
                    127, "", "%s: command not found\n" % command, 0)
        finally:
            if case_reference in self._running_cases:
                self._running_cases.remove(case_reference)

        exit_code = outcome["exit_code"]
        duration_ms = outcome["duration_ms"]
        stdout_text = outcome["stdout"]
        stderr_text = outcome["stderr"]
        timed_out = duration_ms > budget * 1000
        if timed_out:
            duration_ms = budget * 1000
            exit_code = 124
            # A killed run writes nothing, so no write-success line may survive in
            # the capture: the text has to agree with the empty changed-file list.
            kept = [ln for ln in stdout_text.splitlines() if not ln.startswith("wrote ")]
            stdout_text = ("\n".join(kept) + "\n") if kept else ""
            stderr_text = stderr_text + (
                "timeout: analysis exceeded %d seconds and was killed (exit 124); no files were written\n" % budget)
        status = "succeeded" if exit_code == 0 else ("timed_out" if timed_out else "failed")

        ended_iso = _fmt_dt(started + timedelta(milliseconds=duration_ms))
        prior_attempts = [r.attempt_number for r in work.runs.values() if r.case_reference == case_reference]
        attempt = max(prior_attempts + [ws.run_count]) + 1
        ws.run_count = attempt
        ws.last_run_reference = run_ref
        ws.last_modified_at = ended_iso

        changes: List[RunFileChange] = []
        if runnable:
            for rev in work.files.values():
                if rev.case_reference != case_reference:
                    continue
                if rev.file_revision_reference in {e.file_revision_reference for e in manifest} and rev.status == "placed":
                    rev.status = "used"

        if exit_code == 0 and not timed_out:
            for path in sorted(outcome["generated"]):
                data, media = outcome["generated"][path]
                was_current = path in current
                siblings = [f for f in work.files.values()
                            if f.case_reference == case_reference and f.relative_path == path]
                prev_number = max((f.revision_number for f in siblings), default=0)
                for f in siblings:
                    if f.is_current:
                        f.is_current = False
                if media in ("text/csv", "text/plain", "application/json"):
                    try:
                        kind = "text"
                        body = data.decode("utf-8")
                    except UnicodeDecodeError:
                        kind = "base64"
                        body = base64.b64encode(data).decode("ascii")
                else:
                    kind = "base64"
                    body = base64.b64encode(data).decode("ascii")
                ref = self._next_file_ref(work)
                rev = WorkspaceFile(
                    file_revision_reference=ref,
                    case_reference=case_reference,
                    relative_path=path,
                    revision_number=prev_number + 1,
                    content_kind=kind,
                    media_type=media,
                    size_bytes=len(data),
                    sha256=_sha256_hex(data),
                    content=body,
                    origin="generated",
                    source_reference=None,
                    status="placed",
                    is_current=True,
                    placed_at=ended_iso,
                )
                work.files[ref] = rev
                changes.append(RunFileChange(
                    run_reference=run_ref,
                    relative_path=path,
                    change_kind="modified" if was_current else "added",
                    size_bytes_after=len(data),
                    sha256_after=rev.sha256,
                    file_revision_reference=ref,
                ))
            for path in outcome["deleted"]:
                for f in work.files.values():
                    if f.case_reference == case_reference and f.relative_path == path:
                        f.is_current = False
                changes.append(RunFileChange(
                    run_reference=run_ref,
                    relative_path=path,
                    change_kind="deleted",
                    size_bytes_after=0,
                    sha256_after=None,
                    file_revision_reference=None,
                ))

        truncated_stdout = self._store_capture(work, run_ref, case_reference, "stdout", stdout_text, ended_iso)
        truncated_stderr = self._store_capture(work, run_ref, case_reference, "stderr", stderr_text, ended_iso)

        changes.sort(key=lambda c: c.relative_path)
        for change in changes:
            work.changes["%s:%s" % (run_ref, change.relative_path)] = change

        run = AnalysisRun(
            run_reference=run_ref,
            case_reference=case_reference,
            attempt_number=attempt,
            command_line=" ".join([command] + list(args)),
            command=command,
            args=list(args),
            working_directory=ws.workspace_root,
            status=status,
            exit_code=exit_code,
            started_at=started_iso,
            ended_at=ended_iso,
            duration_ms=duration_ms,
            input_manifest=manifest,
            change_count=len(changes),
            output_truncated=truncated_stdout or truncated_stderr,
            supersedes_run_reference=supersedes_run_reference,
        )
        work.runs[run_ref] = run
        self._recompute_file_count(work, case_reference)
        self._add_event(work, case_reference, run_ref, "run_finished", ended_iso,
                        None, "exit_code=%d" % exit_code)

        if supersedes_run_reference is not None and status == "succeeded":
            target = work.runs[supersedes_run_reference]
            target.superseded_by_run_reference = run_ref
            target.superseded_at = ended_iso
            self._add_event(work, case_reference, target.run_reference, "run_superseded",
                            ended_iso, "superseded_by_rerun", run_ref)

        MainModel(**work.model_dump())
        self.config = work
        view = self._run_view(work, run, with_captures=False)
        view["stdout"] = self._capture_of(work, run_ref, "stdout").text
        view["stderr"] = self._capture_of(work, run_ref, "stderr").text
        return view

    @tool
    def get_run(self, case_reference: str, run_reference: str) -> dict:
        """Reads one run in full: command, inputs, status, exit code, timings and changes.

        Args:
            case_reference: Case the run belongs to.
            run_reference: Run identifier such as run_000002, from run_analysis or
                list_runs.

        Returns:
            The run with its input manifest, changed-file list, capture metadata for
            stdout and stderr, its supersession links and, when voided, its void reason
            and ``void_note``; capture text comes from read_run_output.
        """
        refusal = self._case_refusal(case_reference)
        if refusal is not None:
            return refusal
        if not isinstance(run_reference, str) or run_reference.strip() == "":
            return _error("run_not_found", "A run reference is required.", "run_reference")
        cfg = self.config
        run = cfg.runs.get(run_reference)
        if run is None or run.case_reference != case_reference:
            return _error(
                "run_not_found",
                "No run %s exists for case %s." % (run_reference, case_reference),
                "run_reference",
            )
        return self._run_view(cfg, run)

    @tool
    def list_runs(
        self,
        case_reference: str,
        filter_status: Optional[Literal["succeeded", "failed", "timed_out"]] = None,
        limit: int = 20,
    ) -> dict:
        """Lists a case's runs newest first, including failed, voided and superseded ones.

        Args:
            case_reference: Case whose runs are listed.
            filter_status: Optional status filter: succeeded, failed or timed_out;
                omitted lists every run.
            limit: Maximum runs returned, 1-100; default 20.

        Returns:
            ``runs`` ordered by attempt_number descending with status, exit code,
            change count and supersession/void links, plus ``total_count`` of matches
            before the limit.
        """
        refusal = self._case_refusal(case_reference)
        if refusal is not None:
            return refusal
        bounded = _as_int(limit, "limit", 1, 100)
        if bounded is None:
            return _error("invalid_argument", "limit must be an integer from 1 to 100.", "limit")
        if filter_status is not None and filter_status not in ("succeeded", "failed", "timed_out"):
            return _error(
                "invalid_argument",
                "filter_status must be succeeded, failed or timed_out when supplied.",
                "filter_status",
            )
        cfg = self.config
        refusal = self._workspace_refusal(cfg, case_reference)
        if refusal is not None:
            return refusal
        runs = [r for r in cfg.runs.values() if r.case_reference == case_reference]
        if filter_status is not None:
            runs = [r for r in runs if r.status == filter_status]
        runs.sort(key=lambda r: r.attempt_number, reverse=True)
        rows = []
        for run in runs[:bounded]:
            rows.append({
                "run_reference": run.run_reference,
                "attempt_number": run.attempt_number,
                "command_line": run.command_line,
                "status": run.status,
                "exit_code": run.exit_code,
                "started_at": run.started_at,
                "duration_ms": run.duration_ms,
                "change_count": run.change_count,
                "supersedes_run_reference": run.supersedes_run_reference,
                "superseded_by_run_reference": run.superseded_by_run_reference,
                "voided": run.voided,
                "void_reason_code": run.void_reason_code,
            })
        return {"case_reference": case_reference, "total_count": len(runs), "runs": rows}

    @tool
    def read_run_output(
        self,
        case_reference: str,
        run_reference: str,
        stream: Literal["stdout", "stderr"] = "stdout",
    ) -> dict:
        """Returns the real stdout or stderr text of one run with counts and truncation.

        Args:
            case_reference: Case the run belongs to.
            run_reference: Run whose capture is read, e.g. run_000001.
            stream: stdout or stderr; default stdout.

        Returns:
            The retained ``text`` with ``byte_count`` and ``line_count`` of the original
            stream and ``truncated``; an empty stream returns empty text and zero counts.
        """
        refusal = self._case_refusal(case_reference)
        if refusal is not None:
            return refusal
        if stream not in ("stdout", "stderr"):
            return _error("invalid_argument", "stream must be stdout or stderr.", "stream")
        cfg = self.config
        run = cfg.runs.get(run_reference) if isinstance(run_reference, str) else None
        if run is None or run.case_reference != case_reference:
            return _error(
                "run_not_found",
                "No run %s exists for case %s." % (run_reference, case_reference),
                "run_reference",
            )
        cap = self._capture_of(cfg, run.run_reference, stream)
        if cap is None:
            return {
                "run_reference": run.run_reference,
                "case_reference": case_reference,
                "stream": stream,
                "text": "",
                "byte_count": 0,
                "line_count": 0,
                "truncated": False,
                "captured_at": run.ended_at,
            }
        return {
            "run_reference": cap.run_reference,
            "case_reference": cap.case_reference,
            "stream": cap.stream,
            "text": cap.text,
            "byte_count": cap.byte_count,
            "line_count": cap.line_count,
            "truncated": cap.truncated,
            "captured_at": cap.captured_at,
        }

    @tool
    def void_run(
        self,
        case_reference: str,
        run_reference: str,
        reason_code: Literal["wrong_input_file", "wrong_case_reference", "superseded_by_rerun", "abandoned_premise"],
        note: Optional[str] = None,
    ) -> dict:
        """Retires a run with a stated reason; the run, its captures and changes stay readable.

        Args:
            case_reference: Case the run belongs to.
            run_reference: Run to retire, e.g. run_000003.
            reason_code: wrong_input_file, wrong_case_reference, superseded_by_rerun or
                abandoned_premise.
            note: Optional operator note stored with the void.

        Returns:
            The run's status, exit code and void fields, plus the workspace's
            ``current_successful_run_reference`` after the void.
        """
        refusal = self._case_refusal(case_reference)
        if refusal is not None:
            return refusal
        if reason_code not in VOID_REASON_CODES:
            return _error(
                "invalid_argument",
                "reason_code must be one of wrong_input_file, wrong_case_reference, superseded_by_rerun, abandoned_premise.",
                "reason_code",
            )
        if note is not None and not isinstance(note, str):
            return _error("invalid_argument", "note must be a string when supplied.", "note")
        cfg = self.config
        run = cfg.runs.get(run_reference) if isinstance(run_reference, str) else None
        if run is None or run.case_reference != case_reference:
            return _error(
                "run_not_found",
                "No run %s exists for case %s." % (run_reference, case_reference),
                "run_reference",
            )
        if run.voided:
            return _error("run_already_voided", "Run %s is already voided." % run.run_reference, "run_reference")

        work = cfg.model_copy(deep=True)
        now = self._now_iso()
        target = work.runs[run.run_reference]
        target.voided = True
        target.void_reason_code = reason_code
        target.voided_at = now
        target.void_note = note
        ws = work.workspaces[case_reference]
        ws.last_modified_at = now
        self._add_event(work, case_reference, target.run_reference, "run_voided", now, reason_code, note)

        MainModel(**work.model_dump())
        self.config = work
        return {
            "run_reference": target.run_reference,
            "case_reference": case_reference,
            "status": target.status,
            "exit_code": target.exit_code,
            "voided": target.voided,
            "void_reason_code": target.void_reason_code,
            "voided_at": target.voided_at,
            "note": note,
            "current_successful_run_reference": self._current_successful(work, case_reference),
        }


# --------------------------------------------------------------------------- #
# Authoring validation
# --------------------------------------------------------------------------- #

def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Check the domain invariants an authored state must still satisfy."""
    workspaces = after.get("workspaces") or {}
    files = after.get("files") or {}
    runs = after.get("runs") or {}
    captures = after.get("captures") or {}
    changes = after.get("changes") or {}

    for key, ws in workspaces.items():
        if key != ws.get("case_reference"):
            raise ValueError(
                "workspaces[%s].case_reference must equal its key; got %r." % (key, ws.get("case_reference"))
            )
        expected_root = "cases/%s/" % key
        if ws.get("workspace_root") != expected_root:
            raise ValueError(
                "workspaces[%s].workspace_root must be %r; got %r." % (key, expected_root, ws.get("workspace_root"))
            )

    before_files = before.get("files") or {}
    current_by_path: Dict[str, int] = {}
    for key, rev in files.items():
        if key != rev.get("file_revision_reference"):
            raise ValueError(
                "files[%s].file_revision_reference must equal its key; got %r." % (key, rev.get("file_revision_reference"))
            )
        case = rev.get("case_reference")
        if case not in workspaces:
            raise ValueError(
                "files[%s].case_reference %r has no workspace; create the workspace record first." % (key, case)
            )
        path = rev.get("relative_path")
        if not isinstance(path, str) or path.startswith("/") or ".." in path.split("/"):
            raise ValueError(
                "files[%s].relative_path %r must be relative and stay inside the workspace root." % (key, path)
            )
        if rev.get("origin") not in ("placed", "generated"):
            raise ValueError("files[%s].origin must be placed or generated; got %r." % (key, rev.get("origin")))
        if rev.get("status") not in ("placed", "used", "voided"):
            raise ValueError("files[%s].status must be placed, used or voided; got %r." % (key, rev.get("status")))
        if rev.get("status") == "voided" and rev.get("void_reason_code") not in VOID_REASON_CODES:
            raise ValueError(
                "files[%s].void_reason_code must be one of %s when the revision is voided; got %r." % (
                    key, ", ".join(VOID_REASON_CODES), rev.get("void_reason_code"))
            )
        if rev.get("content_kind") not in ("text", "base64"):
            raise ValueError("files[%s].content_kind must be text or base64; got %r." % (key, rev.get("content_kind")))
        if rev.get("media_type") not in MEDIA_TYPES:
            raise ValueError(
                "files[%s].media_type must be one of %s; got %r." % (key, ", ".join(MEDIA_TYPES), rev.get("media_type"))
            )
        try:
            raw = rev.get("content") or ""
            if rev.get("content_kind") == "base64":
                data = base64.b64decode(raw.encode("ascii"), validate=True)
            else:
                data = raw.encode("utf-8")
        except (binascii.Error, ValueError, UnicodeEncodeError):
            raise ValueError("files[%s].content is not valid for content_kind %r." % (key, rev.get("content_kind")))
        if len(data) != rev.get("size_bytes"):
            raise ValueError(
                "files[%s].size_bytes %r does not match its decoded content length %d." % (
                    key, rev.get("size_bytes"), len(data))
            )
        if _sha256_hex(data) != rev.get("sha256"):
            raise ValueError(
                "files[%s].sha256 does not match its content; accepted value is %s." % (key, _sha256_hex(data))
            )
        if rev.get("is_current") and rev.get("status") != "voided":
            slot = "%s|%s" % (case, path)
            current_by_path[slot] = current_by_path.get(slot, 0) + 1
        old = before_files.get(key)
        if old is not None and old.get("status") == "used":
            for field in ("content", "sha256", "size_bytes", "revision_number", "relative_path", "case_reference", "status"):
                if old.get(field) != rev.get(field):
                    raise ValueError(
                        "files[%s].%s cannot change once a run has consumed the revision (was %r, would become %r)." % (
                            key, field, old.get(field), rev.get(field))
                    )

    for slot, count in current_by_path.items():
        if count > 1:
            raise ValueError(
                "Path %s has %d current revisions in case %s; only one revision per path may be current." % (
                    slot.split("|")[1], count, slot.split("|")[0])
            )

    for key, ws in workspaces.items():
        expected = sum(1 for slot in current_by_path if slot.startswith(ws["case_reference"] + "|"))
        if ws.get("file_count") != expected:
            raise ValueError(
                "workspaces[%s].file_count must equal the %d current revisions of that case; got %r." % (
                    key, expected, ws.get("file_count"))
            )

    for key, run in runs.items():
        if key != run.get("run_reference"):
            raise ValueError("runs[%s].run_reference must equal its key; got %r." % (key, run.get("run_reference")))
        case = run.get("case_reference")
        if case not in workspaces:
            raise ValueError("runs[%s].case_reference %r has no workspace." % (key, case))
        if run.get("status") not in ("succeeded", "failed", "timed_out"):
            raise ValueError("runs[%s].status must be succeeded, failed or timed_out; got %r." % (key, run.get("status")))
        expected_status = "succeeded" if run.get("exit_code") == 0 else run.get("status")
        if run.get("status") == "succeeded" and run.get("exit_code") != 0:
            raise ValueError("runs[%s] is succeeded but exit_code is %r; a successful run must exit 0." % (key, run.get("exit_code")))
        if run.get("status") != "succeeded" and run.get("exit_code") == 0:
            raise ValueError("runs[%s] has exit_code 0 but status %r." % (key, run.get("status")))
        if run.get("voided") and run.get("void_reason_code") not in VOID_REASON_CODES:
            raise ValueError(
                "runs[%s].void_reason_code must be one of %s when the run is voided; got %r." % (
                    key, ", ".join(VOID_REASON_CODES), run.get("void_reason_code"))
            )
        prior = run.get("supersedes_run_reference")
        if prior is not None:
            target = runs.get(prior)
            if target is None or target.get("case_reference") != case:
                raise ValueError(
                    "runs[%s].supersedes_run_reference %r must name a run of the same case." % (key, prior)
                )
        for entry in run.get("input_manifest") or []:
            rev = files.get(entry.get("file_revision_reference"))
            if rev is None or rev.get("case_reference") != case:
                raise ValueError(
                    "runs[%s].input_manifest names revision %r, which does not exist in case %s." % (
                        key, entry.get("file_revision_reference"), case)
                )
            if rev.get("sha256") != entry.get("sha256") or rev.get("relative_path") != entry.get("relative_path"):
                raise ValueError(
                    "runs[%s].input_manifest entry for %r does not match revision %s (checksum or path differs)." % (
                        key, entry.get("relative_path"), entry.get("file_revision_reference"))
                )
        old = (before.get("runs") or {}).get(key)
        if old is not None:
            for field in ("command_line", "command", "args", "working_directory", "exit_code", "started_at", "ended_at", "input_manifest"):
                if old.get(field) != run.get(field):
                    raise ValueError(
                        "runs[%s].%s is committed run evidence and cannot be rewritten." % (key, field)
                    )

    for key, cap in captures.items():
        run = runs.get(cap.get("run_reference"))
        if run is None:
            raise ValueError("captures[%s].run_reference %r has no run record." % (key, cap.get("run_reference")))
        if cap.get("stream") not in ("stdout", "stderr"):
            raise ValueError("captures[%s].stream must be stdout or stderr; got %r." % (key, cap.get("stream")))
        if key != "%s:%s" % (cap.get("run_reference"), cap.get("stream")):
            raise ValueError(
                "captures[%s] key must be '<run_reference>:<stream>'; got run %r stream %r." % (
                    key, cap.get("run_reference"), cap.get("stream"))
            )
        old = (before.get("captures") or {}).get(key)
        if old is not None and old.get("text") != cap.get("text"):
            raise ValueError("captures[%s].text is an immutable capture and cannot be rewritten." % key)

    for key, change in changes.items():
        run = runs.get(change.get("run_reference"))
        if run is None:
            raise ValueError("changes[%s].run_reference %r has no run record." % (key, change.get("run_reference")))
        if change.get("change_kind") not in ("added", "modified", "deleted"):
            raise ValueError(
                "changes[%s].change_kind must be added, modified or deleted; got %r." % (key, change.get("change_kind"))
            )
        ref = change.get("file_revision_reference")
        if ref is not None and ref not in files:
            raise ValueError("changes[%s].file_revision_reference %r does not exist." % (key, ref))
        if change.get("change_kind") == "deleted" and ref is not None:
            raise ValueError("changes[%s] is a deletion and must not name a created revision." % key)

    for key, run in runs.items():
        expected_changes = sum(1 for c in changes.values() if c.get("run_reference") == key)
        if run.get("change_count") != expected_changes:
            raise ValueError(
                "runs[%s].change_count must equal its %d change rows; got %r." % (key, expected_changes, run.get("change_count"))
            )


DATABASE_SCHEMA = [
    CaseWorkspace,
    WorkspaceFile,
    InputManifestEntry,
    AnalysisRun,
    RunOutputCapture,
    RunFileChange,
    RunEvent,
    MainModel,
]

TOOL_CLASS = Workbench
