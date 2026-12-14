"""ForensicBox - the diagnostics and forensics engineer's captured-workspace console.

An immutable capture tree for the usw2-prod-01 / checkout-edge incident beside a
writable remediation work area, POSIX-like listing / search / reading, a genuine
deterministic pipeline runner over the current file contents, and grant-gated
staging of remediation patches.
"""

from __future__ import annotations

import difflib
import fnmatch
import hashlib
import json
import re
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from typing import Dict, List, Literal, Optional, Tuple

from pydantic import BaseModel, Field

from src.utils.decorator import tool

# --------------------------------------------------------------------------------------
# Opening facts fixed by the shared setting
# --------------------------------------------------------------------------------------

ROOT = "/incidents/2026-07-20/usw2-prod-01"

CAPTURE_DIR = ROOT + "/capture"
REMEDIATION_DIR = ROOT + "/remediation"
PATCH_DIR = REMEDIATION_DIR + "/patches"

LIVE_BUNDLE_DIR = CAPTURE_DIR + "/gateway/config-bundles/CFG-2026-0720A"
PRIOR_BUNDLE_DIR = CAPTURE_DIR + "/gateway/config-bundles/CFG-2026-0719F"
LIVE_ROUTES_PATH = LIVE_BUNDLE_DIR + "/routes.yaml"
PRIOR_ROUTES_PATH = PRIOR_BUNDLE_DIR + "/routes.yaml"
LOG_DIR = CAPTURE_DIR + "/logs/checkout-edge"
ACCESS_LOG_PATH = LOG_DIR + "/access-2026-07-20T1542Z-1600Z.jsonl"
ERROR_LOG_PATH = LOG_DIR + "/error-2026-07-20T1542Z-1600Z.jsonl"
CANDIDATE_PATH = CAPTURE_DIR + "/candidates/routes.retry-budget.candidate.yaml"
MANIFEST_PATH = CAPTURE_DIR + "/notes/capture-manifest.md"

OPENING_INSTANT = "2026-07-20T16:00:00+00:00"
CAPTURE_WINDOW_START = "2026-07-20T15:42:00Z"
CAPTURE_WINDOW_END = "2026-07-20T16:00:00Z"

LIVE_ROUTES = """\
# CascadePay checkout-edge routing bundle
# bundle: CFG-2026-0720A
# cluster: usw2-prod-01
# service: checkout-edge
# rolled_out: 2026-07-20T08:42:00-07:00
# previous_bundle: CFG-2026-0719F
bundle_id: CFG-2026-0720A
cluster: usw2-prod-01
service: checkout-edge
routes:
  - path: /v1/checkout/authorize
    upstream: edge-upstream-b
    methods:
      - POST
    rate_limit:
      requests_per_second: 1200
      burst: 2400
    retry:
      max_attempts: 5
      backoff_ms: 50
      budget_ratio: 1.0
    upstream_health:
      failure_threshold: 20
      window_seconds: 30
  - path: /v1/checkout/capture
    upstream: edge-upstream-a
    methods:
      - POST
    rate_limit:
      requests_per_second: 400
      burst: 800
    retry:
      max_attempts: 4
      backoff_ms: 80
      budget_ratio: 1.0
    upstream_health:
      failure_threshold: 15
      window_seconds: 30
"""

PRIOR_ROUTES = """\
# CascadePay checkout-edge routing bundle
# bundle: CFG-2026-0719F
# cluster: usw2-prod-01
# service: checkout-edge
# rolled_out: 2026-07-19T09:15:00-07:00
# previous_bundle: none
bundle_id: CFG-2026-0719F
cluster: usw2-prod-01
service: checkout-edge
routes:
  - path: /v1/checkout/authorize
    upstream: edge-upstream-b
    methods:
      - POST
    rate_limit:
      requests_per_second: 1000
      burst: 2000
    retry:
      max_attempts: 3
      backoff_ms: 250
      budget_ratio: 0.1
    upstream_health:
      failure_threshold: 20
      window_seconds: 30
  - path: /v1/checkout/capture
    upstream: edge-upstream-a
    methods:
      - POST
    rate_limit:
      requests_per_second: 400
      burst: 800
    retry:
      max_attempts: 2
      backoff_ms: 250
      budget_ratio: 0.1
    upstream_health:
      failure_threshold: 15
      window_seconds: 30
"""

CANDIDATE_ROUTES = """\
# CascadePay checkout-edge routing bundle - candidate remediation
# authored against: CFG-2026-0720A
# change: bound the retry budget on /v1/checkout/authorize
bundle_id: CFG-2026-0720A
cluster: usw2-prod-01
service: checkout-edge
routes:
  - path: /v1/checkout/authorize
    upstream: edge-upstream-b
    methods:
      - POST
    rate_limit:
      requests_per_second: 1500
      burst: 3000
    retry:
      max_attempts: 3
      backoff_ms: 250
      budget_ratio: 0.1
    upstream_health:
      failure_threshold: 10
      window_seconds: 30
  - path: /v1/checkout/capture
    upstream: edge-upstream-a
    methods:
      - POST
    rate_limit:
      requests_per_second: 400
      burst: 800
    retry:
      max_attempts: 4
      backoff_ms: 80
      budget_ratio: 1.0
    upstream_health:
      failure_threshold: 15
      window_seconds: 30
"""

MANIFEST = """\
# Capture manifest - usw2-prod-01 / checkout-edge

- incident: INC-2026-0720-01
- service: checkout-edge
- cluster: usw2-prod-01
- bundle: CFG-2026-0720A (rolled out 2026-07-20T08:42:00-07:00)
- previous_bundle: CFG-2026-0719F
- capture window (UTC): 2026-07-20T15:42:00Z .. 2026-07-20T16:00:00Z
- captured by: diagnostics and forensics engineer on call
- zone capture/: immutable evidence, read only
- zone remediation/: writable work area for staged patches

Notes:
- access and error logs are JSON Lines, one object per line
- timestamps inside the window carry the -07:00 local offset
- successful 2xx access rows carry error_class null
- writes require an active AccessGate grant citation covering the destination
"""


# --------------------------------------------------------------------------------------
# Fixture builders (deterministic; no wall clock, no randomness)
# --------------------------------------------------------------------------------------

_ERROR_PRINCIPALS = ("MRC-API-0419", "MRC-API-0102", "MRC-API-0287")


def _json_line(payload: dict) -> str:
    return json.dumps(payload, ensure_ascii=False, separators=(",", ":"))


def _build_capture_logs() -> Tuple[str, str]:
    """Build the 15:42Z-16:00Z access and error JSONL logs deterministically."""

    access: List[str] = []
    errors: List[str] = []
    request_seq = 0
    for minute in range(18):
        local_minute = 42 + minute
        total = 20
        rate_limited = min(minute, 10)
        unavailable = max(0, minute - 6)
        ok_rows = total - rate_limited - unavailable
        for row in range(total):
            if row < ok_rows:
                status_code = 200
                error_class = None
                retry_count = 0
            elif row < ok_rows + rate_limited:
                status_code = 429
                error_class = "HTTP_429_RATE_LIMIT"
                retry_count = 2 + (minute % 3)
            else:
                status_code = 503
                error_class = "HTTP_503_UPSTREAM_UNAVAILABLE"
                retry_count = 3 + (minute % 4)
            request_seq += 1
            second = (row * 60) // total
            ts = "2026-07-20T08:%02d:%02d-07:00" % (local_minute, second)
            route = "/v1/checkout/capture" if request_seq % 7 == 0 else "/v1/checkout/authorize"
            upstream = "edge-upstream-a" if request_seq % 5 == 0 else "edge-upstream-b"
            if error_class is None:
                principal = "MRC-API-0419" if request_seq % 6 == 0 else _ERROR_PRINCIPALS[request_seq % 3]
                latency_ms = 120 + minute * 6 + (row % 17)
            elif status_code == 429:
                principal = "MRC-API-0419" if (row % 3) != 2 else "MRC-API-0102"
                latency_ms = 900 + minute * 50 + (row % 23)
            else:
                principal = _ERROR_PRINCIPALS[row % 3]
                latency_ms = 1800 + minute * 60 + (row % 31)
            access.append(
                _json_line(
                    {
                        "ts": ts,
                        "request_id": "req_%06d" % request_seq,
                        "principal_id": principal,
                        "route": route,
                        "method": "POST",
                        "status_code": status_code,
                        "error_class": error_class,
                        "latency_ms": latency_ms,
                        "upstream": upstream,
                        "retry_count": retry_count,
                        "bytes_out": 512 if status_code == 200 else 256,
                    }
                )
            )
            if error_class is not None:
                errors.append(
                    _json_line(
                        {
                            "ts": ts,
                            "level": "ERROR",
                            "error_class": error_class,
                            "principal_id": principal,
                            "route": route,
                            "upstream": upstream,
                            "latency_ms": latency_ms,
                            "message": "retry budget exceeded"
                            if status_code == 429
                            else "upstream connection reset",
                        }
                    )
                )
    return "\n".join(access) + "\n", "\n".join(errors) + "\n"


ACCESS_LOG, ERROR_LOG = _build_capture_logs()


def _split_lines(text: str) -> List[str]:
    """Split text into logical lines; a trailing unterminated fragment is kept."""

    if text == "":
        return []
    parts = text.split("\n")
    if parts and parts[-1] == "":
        parts.pop()
    return parts


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _mk_file(path: str, zone: str, content: str, mtime: str):
    return WorkspaceNode(
        path=path,
        kind="file",
        zone=zone,
        size_bytes=len(content.encode("utf-8")),
        lines=len(_split_lines(content)),
        sha256=_sha256(content),
        mtime=mtime,
        version=1,
        authorizing_grant_reference=None,
        content=content,
    )


def _mk_dir(path: str, zone: str, mtime: str):
    return WorkspaceNode(
        path=path,
        kind="directory",
        zone=zone,
        size_bytes=0,
        lines=0,
        sha256=None,
        mtime=mtime,
        version=1,
        authorizing_grant_reference=None,
        content="",
    )


def _default_nodes() -> Dict[str, "WorkspaceNode"]:
    nodes: List[WorkspaceNode] = [
        _mk_dir(ROOT, "root", CAPTURE_WINDOW_END),
        _mk_dir(CAPTURE_DIR, "capture", CAPTURE_WINDOW_END),
        _mk_dir(CAPTURE_DIR + "/gateway", "capture", CAPTURE_WINDOW_END),
        _mk_dir(CAPTURE_DIR + "/gateway/config-bundles", "capture", CAPTURE_WINDOW_END),
        _mk_dir(LIVE_BUNDLE_DIR, "capture", "2026-07-20T15:42:00Z"),
        _mk_dir(PRIOR_BUNDLE_DIR, "capture", "2026-07-19T16:15:00Z"),
        _mk_dir(CAPTURE_DIR + "/logs", "capture", CAPTURE_WINDOW_END),
        _mk_dir(LOG_DIR, "capture", CAPTURE_WINDOW_END),
        _mk_dir(CAPTURE_DIR + "/candidates", "capture", CAPTURE_WINDOW_END),
        _mk_dir(CAPTURE_DIR + "/notes", "capture", CAPTURE_WINDOW_END),
        _mk_dir(REMEDIATION_DIR, "remediation", CAPTURE_WINDOW_END),
        _mk_dir(PATCH_DIR, "remediation", CAPTURE_WINDOW_END),
        _mk_file(LIVE_ROUTES_PATH, "capture", LIVE_ROUTES, "2026-07-20T15:42:00Z"),
        _mk_file(PRIOR_ROUTES_PATH, "capture", PRIOR_ROUTES, "2026-07-19T16:15:00Z"),
        _mk_file(ACCESS_LOG_PATH, "capture", ACCESS_LOG, CAPTURE_WINDOW_END),
        _mk_file(ERROR_LOG_PATH, "capture", ERROR_LOG, CAPTURE_WINDOW_END),
        _mk_file(CANDIDATE_PATH, "capture", CANDIDATE_ROUTES, CAPTURE_WINDOW_END),
        _mk_file(MANIFEST_PATH, "capture", MANIFEST, CAPTURE_WINDOW_END),
    ]
    return {node.path: node for node in nodes}


# --------------------------------------------------------------------------------------
# Local exceptions and small helpers
# --------------------------------------------------------------------------------------


class _Refusal(Exception):
    def __init__(self, code: str, message: str, field: Optional[str] = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field

    def envelope(self) -> dict:
        error = {"code": self.code, "message": self.message}
        if self.field:
            error["field"] = self.field
        return {"error": error}


class _StageFailure(Exception):
    def __init__(self, status: int, message: str, partial: str = ""):
        super().__init__(message)
        self.status = status
        self.message = message
        self.partial = partial


def _parse_instant(value: str) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise ValueError("instant must be a non-empty ISO 8601 string")
    text = value.strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    parsed = datetime.fromisoformat(text)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _as_bool(value, name: str, default: bool) -> bool:
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    raise _Refusal("invalid_parameter", f"{name} must be true or false", name)


def _as_int(value, name: str, default: Optional[int] = None) -> Optional[int]:
    if value is None:
        return default
    if isinstance(value, bool) or not isinstance(value, int):
        raise _Refusal("invalid_parameter", f"{name} must be an integer", name)
    return value


def _as_str(value, name: str) -> str:
    if not isinstance(value, str):
        raise _Refusal("invalid_parameter", f"{name} must be a string", name)
    return value


def _covers(prefix: str, path: str) -> bool:
    base = prefix.rstrip("/")
    if base == "":
        return path.startswith("/")
    return path == base or path.startswith(base + "/")


_NUMBER_RX = re.compile(r"[-+]?\d+(?:\.\d+)?")


def _decimal(value) -> Optional[Decimal]:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        return Decimal(str(value))
    return None


def _fmt_decimal(value: Decimal) -> str:
    if value == value.to_integral_value():
        return str(int(value))
    return format(value.normalize(), "f")


def _cell(value) -> str:
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)


def _nrange(start: int, end: int) -> str:
    if end - start == 1:
        return str(start + 1)
    return f"{start + 1},{end}"


def _make_diff(
    left_content: str,
    right_content: str,
    left_label: str,
    right_label: str,
    context: int,
    fmt: str,
) -> Tuple[str, int, int]:
    if left_content == right_content:
        return "", 0, 0
    left = _split_lines(left_content)
    right = _split_lines(right_content)
    matcher = difflib.SequenceMatcher(None, left, right, autojunk=False)
    out: List[str] = []
    added = 0
    removed = 0
    if fmt == "unified":
        out.append("--- " + left_label)
        out.append("+++ " + right_label)
        for group in matcher.get_grouped_opcodes(context):
            i1, i2 = group[0][1], group[-1][2]
            j1, j2 = group[0][3], group[-1][4]
            out.append(f"@@ -{i1 + 1},{i2 - i1} +{j1 + 1},{j2 - j1} @@")
            for tag, a1, a2, b1, b2 in group:
                if tag == "equal":
                    out.extend(" " + line for line in left[a1:a2])
                elif tag == "replace":
                    out.extend("-" + line for line in left[a1:a2])
                    removed += a2 - a1
                    out.extend("+" + line for line in right[b1:b2])
                    added += b2 - b1
                elif tag == "delete":
                    out.extend("-" + line for line in left[a1:a2])
                    removed += a2 - a1
                else:
                    out.extend("+" + line for line in right[b1:b2])
                    added += b2 - b1
    else:
        for tag, a1, a2, b1, b2 in matcher.get_opcodes():
            if tag == "equal":
                continue
            if tag == "replace":
                out.append(f"{_nrange(a1, a2)}c{_nrange(b1, b2)}")
                out.extend("< " + line for line in left[a1:a2])
                out.append("---")
                out.extend("> " + line for line in right[b1:b2])
                removed += a2 - a1
                added += b2 - b1
            elif tag == "delete":
                out.append(f"{_nrange(a1, a2)}d{b1}")
                out.extend("< " + line for line in left[a1:a2])
                removed += a2 - a1
            else:
                out.append(f"{a1}a{_nrange(b1, b2)}")
                out.extend("> " + line for line in right[b1:b2])
                added += b2 - b1
    return ("\n".join(out) + "\n" if out else ""), added, removed


def _tokenize(text: str) -> List[Tuple[str, bool]]:
    """Quote-aware tokenizer; unquoted '|' is returned as its own token."""

    tokens: List[Tuple[str, bool]] = []
    buffer: List[str] = []
    in_token = False
    quoted = False
    quote: Optional[str] = None
    index = 0
    length = len(text)
    while index < length:
        char = text[index]
        if quote is not None:
            if char == "\\" and quote == '"' and index + 1 < length and text[index + 1] in ('"', "\\"):
                buffer.append(text[index + 1])
                in_token = True
                index += 2
                continue
            if char == quote:
                quote = None
                index += 1
                continue
            buffer.append(char)
            in_token = True
            index += 1
            continue
        if char in ("'", '"'):
            quote = char
            quoted = True
            in_token = True
            index += 1
            continue
        if char == "\\" and index + 1 < length:
            buffer.append(text[index + 1])
            in_token = True
            index += 2
            continue
        if char == "|":
            if in_token:
                tokens.append(("".join(buffer), quoted))
                buffer = []
                in_token = False
                quoted = False
            tokens.append(("|", False))
            index += 1
            continue
        if char.isspace():
            if in_token:
                tokens.append(("".join(buffer), quoted))
                buffer = []
                in_token = False
                quoted = False
            index += 1
            continue
        buffer.append(char)
        in_token = True
        index += 1
    if quote is not None:
        raise _StageFailure(2, "parse error: unterminated quote in command")
    if in_token:
        tokens.append(("".join(buffer), quoted))
    return tokens


_SUPPORTED_UTILITIES = ("grep", "wc", "head", "tail", "sort", "uniq", "jsonl_summary")


# --------------------------------------------------------------------------------------
# Database schema
# --------------------------------------------------------------------------------------


class WorkspaceRoot(BaseModel):
    """Singleton descriptor of the one captured cluster tree."""

    capture_root: str = Field(
        default=ROOT,
        description="Absolute capture root; every tool path argument must resolve inside it.",
    )
    service: str = Field(default="checkout-edge", description="Service name a grant must match.")
    cluster: str = Field(default="usw2-prod-01", description="Cluster name a grant must match.")
    capture_window_start: str = Field(
        default=CAPTURE_WINDOW_START, description="08:42 local rollout instant, UTC."
    )
    capture_window_end: str = Field(
        default=CAPTURE_WINDOW_END, description="09:00 local opening instant, UTC."
    )


class WorkspaceNode(BaseModel):
    """A file or directory inside the virtual workspace tree."""

    path: str = Field(description="Absolute POSIX path inside capture_root.")
    kind: Literal["file", "directory"] = Field(description="file or directory.")
    zone: Literal["root", "capture", "remediation"] = Field(
        description="capture (immutable evidence), remediation (only writable area) or root (container)."
    )
    size_bytes: int = Field(default=0, ge=0, description="Byte length of the current content.")
    lines: int = Field(default=0, ge=0, description="Logical line count of the current content.")
    sha256: Optional[str] = Field(
        default=None, description="SHA-256 of the current content; null for directories."
    )
    mtime: str = Field(description="UTC instant of the last content change.")
    version: int = Field(default=1, ge=1, description="Starts at 1, +1 on each successful write.")
    authorizing_grant_reference: Optional[str] = Field(
        default=None, description="Grant reference cited for the current version; null on seeded evidence."
    )
    content: str = Field(
        default="", description="Exact UTF-8 content used by reads, search and command runs; empty for directories."
    )


class NodeVersion(BaseModel):
    """Immutable snapshot of a file content at one version."""

    version_id: str = Field(description="key of the form '<path>@<version>'.")
    path: str = Field(description="Workspace path the snapshot belongs to.")
    version: int = Field(ge=1, description="Node version captured by this snapshot.")
    sha256: str = Field(description="SHA-256 of this snapshot content.")
    lines: int = Field(ge=0, description="Logical line count of this snapshot.")
    size_bytes: int = Field(ge=0, description="Byte length of this snapshot.")
    content: str = Field(description="Exact content retained forever.")
    created_at: str = Field(description="current_time when the write happened.")
    authorizing_grant_reference: str = Field(description="Grant covering the write that produced this version.")


class PipelineStage(BaseModel):
    """One parsed stage of an executed pipeline."""

    utility: str = Field(description="Utility name.")
    args: List[str] = Field(default_factory=list, description="Argument tokens in order.")


class RunInput(BaseModel):
    """A file the run opened, bound to the exact hash it read."""

    path: str = Field(description="Absolute workspace path.")
    sha256: str = Field(description="Current content hash at execution time.")


class DiagnosticRun(BaseModel):
    """Immutable record of one executed command pipeline."""

    run_id: str = Field(description="RUN-2026-0720-NNN, ascending by execution.")
    command: str = Field(description="Exact command text supplied by the caller.")
    stages: List[PipelineStage] = Field(default_factory=list, description="Parsed stages in order.")
    inputs: List[RunInput] = Field(default_factory=list, description="Files opened, with their hashes.")
    started_at: str = Field(description="current_time at execution.")
    exit_status: int = Field(description="0 ok/match, 1 no match, 2 trouble, 127 unsupported utility.")
    stdout: str = Field(default="", description="Final stage standard output.")
    stderr: str = Field(default="", description="Diagnostic text for a non-zero status.")
    matched_line_count: Optional[int] = Field(
        default=None, description="Lines selected by the last grep stage, or null when none ran."
    )


class GrantCitation(BaseModel):
    """Local transcription of the break-glass grant issued in AccessGate."""

    grant_reference: str = Field(description="Opaque reference supplied by the security duty officer.")
    cluster: str = Field(description="Cluster the grant is scoped to.")
    service: str = Field(description="Service the grant is scoped to.")
    path_prefix: str = Field(description="Absolute path prefix the grant covers.")
    valid_from: str = Field(description="UTC instant the grant becomes usable.")
    valid_until: str = Field(description="UTC instant the grant stops being usable.")
    recorded_at: str = Field(description="current_time the citation was recorded.")
    revoked_at: Optional[str] = Field(default=None, description="UTC instant the revocation was recorded.")


class GrantScope(BaseModel):
    """Echo of a citation scope captured at staging time."""

    cluster: str = Field(description="Cluster scope.")
    service: str = Field(description="Service scope.")
    path_prefix: str = Field(description="Covered path prefix.")
    valid_from: str = Field(description="Validity start instant.")
    valid_until: str = Field(description="Validity end instant.")


class StagedPatch(BaseModel):
    """A remediation proposal; staging never modifies the target file."""

    patch_id: str = Field(description="PATCH-2026-0720-NN, ascending by staging.")
    incident_key: str = Field(description="IncidentHub business key; a reference only.")
    target_path: str = Field(description="Remediation-zone file the patch is authored against.")
    baseline_sha256: str = Field(description="Target hash the patch was authored against.")
    candidate_sha256: str = Field(description="SHA-256 of the proposed content.")
    diff: str = Field(description="Non-empty unified diff from baseline to candidate.")
    added_lines: int = Field(ge=0, description="Number of + lines.")
    removed_lines: int = Field(ge=0, description="Number of - lines.")
    rationale: str = Field(description="Why the change is proposed.")
    evidence_run_ids: List[str] = Field(default_factory=list, description="DiagnosticRun ids backing it.")
    grant_reference: str = Field(description="Grant that authorized staging.")
    grant_scope: GrantScope = Field(description="Scope echoed at staging time.")
    status: Literal["staged", "superseded", "withdrawn"] = Field(default="staged", description="Lifecycle status.")
    created_at: str = Field(description="current_time at staging.")
    supersedes: Optional[str] = Field(default=None, description="Patch this one replaced.")
    superseded_by: Optional[str] = Field(default=None, description="Patch that replaced this one.")
    withdrawn_at: Optional[str] = Field(default=None, description="current_time of withdrawal.")
    withdrawn_reason: Optional[str] = Field(default=None, description="Why it was withdrawn.")


class ForensicBoxState(BaseModel):
    """Complete ForensicBox state; an empty dict yields the opening world."""

    current_time: str = Field(default=OPENING_INSTANT, description="Runtime clock, ISO 8601 UTC instant.")
    workspace: WorkspaceRoot = Field(default_factory=WorkspaceRoot, description="Singleton capture descriptor.")
    nodes: Dict[str, WorkspaceNode] = Field(
        default_factory=_default_nodes, description="Every workspace node keyed by absolute path."
    )
    node_versions: Dict[str, NodeVersion] = Field(
        default_factory=dict, description="Content snapshots keyed by version_id."
    )
    diagnostic_runs: Dict[str, DiagnosticRun] = Field(
        default_factory=dict, description="Recorded command runs keyed by run_id."
    )
    grant_citations: Dict[str, GrantCitation] = Field(
        default_factory=dict, description="Recorded grant citations keyed by grant_reference."
    )
    staged_patches: Dict[str, StagedPatch] = Field(
        default_factory=dict, description="Staged remediation patches keyed by patch_id."
    )
    run_seq: int = Field(default=0, ge=0, description="Last issued diagnostic run number.")
    patch_seq: int = Field(default=0, ge=0, description="Last issued patch number.")


AUTHORING_POLICY = {
    "seed": ["/nodes"],
    "advance": [],
    "protected": ["/workspace"],
    "collections": {
        "/nodes": {"key": "path"},
        "/node_versions": {"key": "version_id"},
        "/diagnostic_runs": {
            "key": "run_id",
            "counter": "/run_seq",
            "counter_prefix": "RUN-2026-0720-",
            "counter_offset": 0,
        },
        "/grant_citations": {"key": "grant_reference"},
        "/staged_patches": {
            "key": "patch_id",
            "counter": "/patch_seq",
            "counter_prefix": "PATCH-2026-0720-",
            "counter_offset": 0,
        },
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance edits: evidence immutability and record links."""

    if mode not in ("seed", "advance"):
        raise ValueError(f"unknown authoring mode {mode!r}; expected 'seed' or 'advance'")

    before_nodes = before.get("nodes") or {}
    after_nodes = after.get("nodes") or {}
    root = (after.get("workspace") or {}).get("capture_root") or ROOT

    for path, old in before_nodes.items():
        new = after_nodes.get(path)
        if new is None:
            raise ValueError(
                f"node {path!r} was deleted; workspace nodes are never removed, rewrite the fixture instead"
            )
        if old.get("zone") == "capture":
            for field in (
                "kind",
                "zone",
                "sha256",
                "size_bytes",
                "lines",
                "content",
                "mtime",
                "version",
                "authorizing_grant_reference",
            ):
                if new.get(field) != old.get(field):
                    raise ValueError(
                        f"capture node {path!r} field {field!r} changed from {old.get(field)!r} "
                        f"to {new.get(field)!r}; capture-zone evidence is immutable"
                    )

    for path, node in after_nodes.items():
        if not isinstance(path, str) or not path.startswith("/"):
            raise ValueError(f"node key {path!r} is not an absolute path")
        if path == root:
            expected_zone = "root"
        elif path == root + "/capture" or path.startswith(root + "/capture/"):
            expected_zone = "capture"
        elif path == root + "/remediation" or path.startswith(root + "/remediation/"):
            expected_zone = "remediation"
        else:
            raise ValueError(
                f"node {path!r} is outside {root + '/capture'} and {root + '/remediation'}; "
                "accepted node paths live under one of those two trees"
            )
        if node.get("zone") != expected_zone:
            raise ValueError(
                f"node {path!r} declares zone {node.get('zone')!r} but its path belongs to "
                f"zone {expected_zone!r}"
            )
        if node.get("kind") == "file":
            content = node.get("content")
            if not isinstance(content, str):
                raise ValueError(f"file node {path!r} field 'content' must be a string")
            if node.get("sha256") != _sha256(content):
                raise ValueError(
                    f"file node {path!r} field 'sha256' is {node.get('sha256')!r} but its content "
                    f"hashes to {_sha256(content)!r}"
                )
            if node.get("size_bytes") != len(content.encode("utf-8")):
                raise ValueError(
                    f"file node {path!r} field 'size_bytes' is {node.get('size_bytes')!r} but the "
                    f"content is {len(content.encode('utf-8'))} bytes"
                )
            if node.get("lines") != len(_split_lines(content)):
                raise ValueError(
                    f"file node {path!r} field 'lines' is {node.get('lines')!r} but the content has "
                    f"{len(_split_lines(content))} lines"
                )
        else:
            if node.get("content"):
                raise ValueError(f"directory node {path!r} field 'content' must be empty")
            if node.get("sha256") is not None:
                raise ValueError(f"directory node {path!r} field 'sha256' must be null")

    grants = after.get("grant_citations") or {}
    runs = after.get("diagnostic_runs") or {}
    patches = after.get("staged_patches") or {}

    for path, node in after_nodes.items():
        reference = node.get("authorizing_grant_reference")
        if reference and reference not in grants:
            raise ValueError(
                f"node {path!r} field 'authorizing_grant_reference' cites {reference!r}, which is "
                "not in grant_citations; record the citation before attributing a write"
            )
    for version_id, version in (after.get("node_versions") or {}).items():
        if version.get("path") not in after_nodes:
            raise ValueError(
                f"node_versions entry {version_id!r} field 'path' cites {version.get('path')!r}, "
                "which is not a workspace node"
            )
    for patch_id, patch in patches.items():
        if patch.get("grant_reference") not in grants:
            raise ValueError(
                f"staged patch {patch_id!r} field 'grant_reference' cites "
                f"{patch.get('grant_reference')!r}, which is not in grant_citations"
            )
        if patch.get("target_path") not in after_nodes:
            raise ValueError(
                f"staged patch {patch_id!r} field 'target_path' cites {patch.get('target_path')!r}, "
                "which is not a workspace node"
            )
        for run_id in patch.get("evidence_run_ids") or []:
            if run_id not in runs:
                raise ValueError(
                    f"staged patch {patch_id!r} field 'evidence_run_ids' cites {run_id!r}, which is "
                    "not in diagnostic_runs"
                )
        for link in ("supersedes", "superseded_by"):
            value = patch.get(link)
            if value and value not in patches:
                raise ValueError(
                    f"staged patch {patch_id!r} field {link!r} cites {value!r}, which is not a "
                    "staged patch"
                )
        if patch.get("status") == "superseded" and not patch.get("superseded_by"):
            raise ValueError(
                f"staged patch {patch_id!r} has status 'superseded' but field 'superseded_by' is "
                "null; an accepted superseded row names the replacing patch_id"
            )


# --------------------------------------------------------------------------------------
# Environment
# --------------------------------------------------------------------------------------


class ForensicBox:
    """Diagnostics and forensics engineer console for the usw2-prod-01 capture."""

    def __init__(self, config: dict):
        self.config = ForensicBoxState(**config)

    # ---------------------------------------------------------------- path helpers

    def _resolve(self, raw, field: str = "path") -> str:
        if not isinstance(raw, str) or raw.strip() == "":
            raise _Refusal("invalid_path", "path must be a non-empty absolute path", field)
        if not raw.startswith("/"):
            raise _Refusal(
                "path_outside_workspace",
                f"path {raw!r} is not absolute; every path must resolve inside "
                f"{self.config.workspace.capture_root}",
                field,
            )
        parts: List[str] = []
        for segment in raw.split("/"):
            if segment in ("", "."):
                continue
            if segment == "..":
                if not parts:
                    raise _Refusal(
                        "path_outside_workspace",
                        f"path {raw!r} escapes the captured workspace {self.config.workspace.capture_root}",
                        field,
                    )
                parts.pop()
                continue
            parts.append(segment)
        normalized = "/" + "/".join(parts)
        root = self.config.workspace.capture_root
        if normalized == "/":
            return root
        if normalized == root or normalized.startswith(root + "/"):
            return normalized
        raise _Refusal(
            "path_outside_workspace",
            f"path {normalized} is outside the captured workspace {root}",
            field,
        )

    def _zone(self, path: str) -> str:
        root = self.config.workspace.capture_root
        if path == root:
            return "root"
        relative = path[len(root) + 1 :]
        if relative == "capture" or relative.startswith("capture/"):
            return "capture"
        if relative == "remediation" or relative.startswith("remediation/"):
            return "remediation"
        return "root"

    def _now(self) -> str:
        return self.config.current_time

    # ---------------------------------------------------------------- serializers

    def _node_public(self, node: WorkspaceNode) -> dict:
        return {
            "path": node.path,
            "kind": node.kind,
            "zone": node.zone,
            "size_bytes": node.size_bytes,
            "lines": node.lines,
            "sha256": node.sha256,
            "mtime": node.mtime,
            "version": node.version,
            "authorizing_grant_reference": node.authorizing_grant_reference,
        }

    def _run_public(self, run: DiagnosticRun) -> dict:
        return {
            "run_id": run.run_id,
            "command": run.command,
            "stages": [{"utility": s.utility, "args": list(s.args)} for s in run.stages],
            "inputs": [{"path": i.path, "sha256": i.sha256} for i in run.inputs],
            "started_at": run.started_at,
            "exit_status": run.exit_status,
            "stdout": run.stdout,
            "stderr": run.stderr,
            "matched_line_count": run.matched_line_count,
        }

    def _patch_public(self, patch: StagedPatch) -> dict:
        return {
            "patch_id": patch.patch_id,
            "incident_key": patch.incident_key,
            "target_path": patch.target_path,
            "baseline_sha256": patch.baseline_sha256,
            "candidate_sha256": patch.candidate_sha256,
            "diff": patch.diff,
            "added_lines": patch.added_lines,
            "removed_lines": patch.removed_lines,
            "rationale": patch.rationale,
            "evidence_run_ids": list(patch.evidence_run_ids),
            "grant_reference": patch.grant_reference,
            "grant_scope": {
                "cluster": patch.grant_scope.cluster,
                "service": patch.grant_scope.service,
                "path_prefix": patch.grant_scope.path_prefix,
                "valid_from": patch.grant_scope.valid_from,
                "valid_until": patch.grant_scope.valid_until,
            },
            "status": patch.status,
            "created_at": patch.created_at,
            "supersedes": patch.supersedes,
            "superseded_by": patch.superseded_by,
            "withdrawn_at": patch.withdrawn_at,
            "withdrawn_reason": patch.withdrawn_reason,
        }

    def _grant_status(self, citation: GrantCitation) -> str:
        if citation.revoked_at:
            return "revoked"
        now = _parse_instant(self._now())
        if now < _parse_instant(citation.valid_from):
            return "not_yet_valid"
        if now >= _parse_instant(citation.valid_until):
            return "expired"
        workspace = self.config.workspace
        if citation.cluster != workspace.cluster or citation.service != workspace.service:
            return "out_of_scope"
        return "active"

    def _citation_public(self, citation: GrantCitation) -> dict:
        return {
            "grant_reference": citation.grant_reference,
            "cluster": citation.cluster,
            "service": citation.service,
            "path_prefix": citation.path_prefix,
            "valid_from": citation.valid_from,
            "valid_until": citation.valid_until,
            "recorded_at": citation.recorded_at,
            "revoked_at": citation.revoked_at,
            "status": self._grant_status(citation),
        }

    # ---------------------------------------------------------------- id allocation

    def _next_run_id(self) -> Tuple[int, str]:
        seq = self.config.run_seq
        while True:
            seq += 1
            candidate = "RUN-2026-0720-%03d" % seq
            if candidate not in self.config.diagnostic_runs:
                return seq, candidate

    def _next_patch_id(self) -> Tuple[int, str]:
        seq = self.config.patch_seq
        while True:
            seq += 1
            candidate = "PATCH-2026-0720-%02d" % seq
            if candidate not in self.config.staged_patches:
                return seq, candidate

    def _record_version(self, node: WorkspaceNode, grant_reference: str) -> None:
        version_id = f"{node.path}@{node.version}"
        self.config.node_versions[version_id] = NodeVersion(
            version_id=version_id,
            path=node.path,
            version=node.version,
            sha256=node.sha256 or "",
            lines=node.lines,
            size_bytes=node.size_bytes,
            content=node.content,
            created_at=self._now(),
            authorizing_grant_reference=grant_reference,
        )

    # ---------------------------------------------------------------- grant checks

    def _require_active_grant(self, grant_reference, target_path: str, uncovered_code: str) -> GrantCitation:
        if not isinstance(grant_reference, str) or grant_reference.strip() == "":
            raise _Refusal(
                "grant_not_recorded",
                "grant_reference must name a citation recorded with record_grant_citation",
                "grant_reference",
            )
        citation = self.config.grant_citations.get(grant_reference)
        if citation is None:
            raise _Refusal(
                "grant_not_recorded",
                f"no citation exists for grant reference {grant_reference!r}; record the security "
                "duty officer's grant with record_grant_citation first",
                "grant_reference",
            )
        status = self._grant_status(citation)
        now = self._now()
        if status == "revoked":
            raise _Refusal(
                "grant_not_active",
                f"grant {grant_reference} was revoked at {citation.revoked_at}",
                "grant_reference",
            )
        if status == "not_yet_valid":
            raise _Refusal(
                "grant_not_active",
                f"grant {grant_reference} is not valid until {citation.valid_from} "
                f"(current_time {now})",
                "grant_reference",
            )
        if status == "expired":
            raise _Refusal(
                "grant_not_active",
                f"grant is expired at {now} (valid_until {citation.valid_until})",
                "grant_reference",
            )
        if status == "out_of_scope":
            workspace = self.config.workspace
            dimension = "cluster" if citation.cluster != workspace.cluster else "service"
            raise _Refusal(
                "grant_out_of_scope",
                f"grant {grant_reference} is scoped to cluster {citation.cluster!r} / service "
                f"{citation.service!r}; this workspace is {workspace.cluster!r} / "
                f"{workspace.service!r} ({dimension} differs)",
                "grant_reference",
            )
        if not _covers(citation.path_prefix, target_path):
            raise _Refusal(
                uncovered_code,
                f"path {target_path} is outside the grant path_prefix {citation.path_prefix!r}",
                "path",
            )
        return citation

    # ---------------------------------------------------------------- directory tools

    @tool
    def list_directory(self, path: str, recursive: bool = False) -> dict:
        """List the captured workspace tree.

        Immediate children are returned unless recursive is true. Directories carry
        sha256 null; every entry reports zone, size_bytes, lines, mtime and version so a
        caller can pick a file to read or a hash to cite. Pure read.

        Args:
            path: Absolute directory path inside the capture root; '/' lists the capture root.
            recursive: When true include every descendant instead of immediate children only.

        Returns:
            Dict with path, count and entries (path, kind, zone, size_bytes, lines, sha256,
            mtime, version), ordered by path.
        """
        try:
            return self._list_directory(path, recursive)
        except _Refusal as exc:
            return exc.envelope()

    def _list_directory(self, path: str, recursive) -> dict:
        recursive = _as_bool(recursive, "recursive", False)
        normalized = self._resolve(path)
        root = self.config.workspace.capture_root
        if normalized != root:
            node = self.config.nodes.get(normalized)
            if node is None:
                raise _Refusal("not_found", f"no node exists at path {normalized}", "path")
            if node.kind != "directory":
                raise _Refusal(
                    "not_a_directory", f"path '{normalized}' is a file, not a directory", "path"
                )
        prefix = normalized + "/"
        children = [
            node for node_path, node in self.config.nodes.items() if node_path.startswith(prefix)
        ]
        if recursive:
            selected = children
        else:
            selected = [node for node in children if "/" not in node.path[len(prefix) :]]
        selected.sort(key=lambda node: node.path.encode("utf-8"))
        return {
            "path": normalized,
            "count": len(selected),
            "entries": [self._node_public(node) for node in selected],
        }

    @tool
    def find_files(
        self,
        start_path: str,
        name_pattern: Optional[str] = None,
        path_pattern: Optional[str] = None,
        kind: Optional[Literal["file", "directory"]] = None,
        modified_after: Optional[str] = None,
        modified_before: Optional[str] = None,
    ) -> dict:
        """Walk a subtree and return every node matching all supplied predicates.

        Globs use POSIX find-style matching: name_pattern against the final segment,
        path_pattern against the whole absolute path. modified_after is exclusive and
        modified_before inclusive, both on UTC instants. Pure read.

        Args:
            start_path: Absolute directory inside the capture root to walk from.
            name_pattern: Glob for the final path segment, e.g. '*.jsonl' or 'routes.yaml'.
            path_pattern: Glob for the whole absolute path.
            kind: Restrict to 'file' or 'directory'; omit for both.
            modified_after: ISO 8601 instant; only nodes with a later mtime match.
            modified_before: ISO 8601 instant; only nodes with an mtime at or before it match.

        Returns:
            Dict with count and matches, each match carrying path, kind, zone, size_bytes,
            sha256, mtime and version, ordered by path.
        """
        try:
            return self._find_files(
                start_path, name_pattern, path_pattern, kind, modified_after, modified_before
            )
        except _Refusal as exc:
            return exc.envelope()

    def _find_files(self, start_path, name_pattern, path_pattern, kind, modified_after, modified_before) -> dict:
        if kind is not None and kind not in ("file", "directory"):
            raise _Refusal("invalid_parameter", "kind must be 'file' or 'directory'", "kind")
        for label, value in (("name_pattern", name_pattern), ("path_pattern", path_pattern)):
            if value is not None and not isinstance(value, str):
                raise _Refusal("invalid_parameter", f"{label} must be a string glob", label)
        normalized = self._resolve(start_path, "start_path")
        root = self.config.workspace.capture_root
        if normalized != root:
            start_node = self.config.nodes.get(normalized)
            if start_node is None:
                raise _Refusal("not_found", f"no node exists at path {normalized}", "start_path")
            if start_node.kind != "directory":
                raise _Refusal(
                    "not_a_directory", f"path '{normalized}' is a file, not a directory", "start_path"
                )
        after = None
        before = None
        if modified_after is not None:
            try:
                after = _parse_instant(modified_after)
            except ValueError:
                raise _Refusal(
                    "invalid_timestamp",
                    f"modified_after {modified_after!r} is not an ISO 8601 instant",
                    "modified_after",
                )
        if modified_before is not None:
            try:
                before = _parse_instant(modified_before)
            except ValueError:
                raise _Refusal(
                    "invalid_timestamp",
                    f"modified_before {modified_before!r} is not an ISO 8601 instant",
                    "modified_before",
                )
        if after is not None and before is not None and not after < before:
            raise _Refusal(
                "invalid_time_range",
                f"modified_after {modified_after} is not before modified_before {modified_before}",
                "modified_after",
            )
        prefix = normalized + "/"
        matched: List[WorkspaceNode] = []
        for node_path, node in self.config.nodes.items():
            if not node_path.startswith(prefix):
                continue
            if kind is not None and node.kind != kind:
                continue
            if name_pattern is not None:
                base = node_path.rsplit("/", 1)[-1]
                if not fnmatch.fnmatchcase(base, name_pattern):
                    continue
            if path_pattern is not None and not fnmatch.fnmatchcase(node_path, path_pattern):
                continue
            if after is not None or before is not None:
                try:
                    instant = _parse_instant(node.mtime)
                except ValueError:
                    continue
                if after is not None and not instant > after:
                    continue
                if before is not None and instant > before:
                    continue
            matched.append(node)
        matched.sort(key=lambda node: node.path.encode("utf-8"))
        return {"count": len(matched), "matches": [self._node_public(node) for node in matched]}

    # ---------------------------------------------------------------- read tools

    @tool
    def read_file(self, path: str, start_line: int = 1, end_line: Optional[int] = None) -> dict:
        """Read a line range of a workspace file together with its hash and zone.

        Line numbers are 1-based and inclusive, so a grep hit at line 41 can be re-read
        directly. At most 2000 lines are returned per call. Reading is allowed in both
        zones and is never gated by a grant. Pure read.

        Args:
            path: Absolute file path inside the capture root.
            start_line: First line to return, 1-based inclusive.
            end_line: Last line to return, 1-based inclusive; defaults to start_line + 1999.

        Returns:
            Dict with path, start_line, end_line, returned_lines, line_count, content,
            truncated, size_bytes, sha256, zone, version and mtime.
        """
        try:
            return self._read_file(path, start_line, end_line)
        except _Refusal as exc:
            return exc.envelope()

    def _read_file(self, path, start_line, end_line) -> dict:
        normalized = self._resolve(path)
        node = self.config.nodes.get(normalized)
        if node is None:
            raise _Refusal("not_found", f"no node exists at path {normalized}", "path")
        if node.kind != "file":
            raise _Refusal("not_a_file", f"path '{normalized}' is a directory, not a file", "path")
        start = _as_int(start_line, "start_line", 1)
        end = _as_int(end_line, "end_line", None)
        if start is None:
            start = 1
        if start < 1:
            raise _Refusal("line_out_of_range", "start_line must be at least 1", "start_line")
        if end is None:
            end = start + 1999
        if end < start:
            raise _Refusal(
                "line_out_of_range",
                f"end_line {end} is before start_line {start}",
                "end_line",
            )
        lines = _split_lines(node.content)
        total = len(lines)
        if total == 0:
            return {
                "path": normalized,
                "start_line": start,
                "end_line": 0,
                "returned_lines": 0,
                "line_count": 0,
                "content": "",
                "truncated": False,
                "size_bytes": node.size_bytes,
                "sha256": node.sha256,
                "zone": node.zone,
                "version": node.version,
                "mtime": node.mtime,
            }
        if start > total:
            raise _Refusal(
                "line_out_of_range",
                f"start_line {start} exceeds line_count {total}",
                "start_line",
            )
        cap = min(end, total, start + 1999)
        selected = lines[start - 1 : cap]
        truncated = cap < min(end, total)
        return {
            "path": normalized,
            "start_line": start,
            "end_line": start + len(selected) - 1,
            "returned_lines": len(selected),
            "line_count": total,
            "content": "\n".join(selected),
            "truncated": truncated,
            "size_bytes": node.size_bytes,
            "sha256": node.sha256,
            "zone": node.zone,
            "version": node.version,
            "mtime": node.mtime,
        }

    @tool
    def grep_files(
        self,
        pattern: str,
        paths: List[str],
        ignore_case: bool = False,
        line_number: bool = True,
        count_only: bool = False,
        invert: bool = False,
        fixed_strings: bool = False,
        max_matches: Optional[int] = None,
    ) -> dict:
        """Search files for a pattern with POSIX grep semantics, bounded by path then line.

        Directory arguments are searched recursively. Use fixed_strings for literal
        principal or error-class constants. Exit status is 0 when anything matched and 1
        when nothing did. Pure read; nothing is recorded.

        Args:
            pattern: Expression to match, or a literal when fixed_strings is true.
            paths: Absolute file or directory paths inside the capture root.
            ignore_case: Case-insensitive matching.
            line_number: Prefix each match with its line number.
            count_only: Return per-file counts instead of match tuples.
            invert: Select lines that do not match.
            fixed_strings: Match the pattern literally rather than as a regular expression.
            max_matches: Stop after this many matches per file and set truncated true.

        Returns:
            Dict with count, exit_status, truncated and either matches (path, line, text,
            rendered) or counts (path, count).
        """
        try:
            return self._grep_files(
                pattern,
                paths,
                ignore_case,
                line_number,
                count_only,
                invert,
                fixed_strings,
                max_matches,
            )
        except _Refusal as exc:
            return exc.envelope()

    def _search_files(self, paths, missing_code: str) -> List[WorkspaceNode]:
        if not isinstance(paths, list) or not paths:
            raise _Refusal("invalid_parameter", "paths must be a non-empty list of paths", "paths")
        selected: List[WorkspaceNode] = []
        seen: List[str] = []
        for raw in paths:
            normalized = self._resolve(raw, "paths")
            node = self.config.nodes.get(normalized)
            if node is None:
                raise _Refusal(missing_code, f"no node exists at path {normalized}", "paths")
            if node.kind == "file":
                if normalized not in seen:
                    seen.append(normalized)
                    selected.append(node)
                continue
            prefix = normalized + "/"
            for child_path in sorted(
                [p for p in self.config.nodes if p.startswith(prefix)],
                key=lambda value: value.encode("utf-8"),
            ):
                child = self.config.nodes[child_path]
                if child.kind != "file" or child_path in seen:
                    continue
                seen.append(child_path)
                selected.append(child)
        return selected

    def _grep_files(
        self, pattern, paths, ignore_case, line_number, count_only, invert, fixed_strings, max_matches
    ) -> dict:
        if not isinstance(pattern, str):
            raise _Refusal("invalid_parameter", "pattern must be a string", "pattern")
        ignore_case = _as_bool(ignore_case, "ignore_case", False)
        line_number = _as_bool(line_number, "line_number", True)
        count_only = _as_bool(count_only, "count_only", False)
        invert = _as_bool(invert, "invert", False)
        fixed_strings = _as_bool(fixed_strings, "fixed_strings", False)
        limit = _as_int(max_matches, "max_matches", None)
        if limit is not None and limit < 0:
            raise _Refusal("invalid_parameter", "max_matches must not be negative", "max_matches")
        files = self._search_files(paths, "path_not_found")
        if fixed_strings:
            needle = pattern.lower() if ignore_case else pattern

            def is_match(line: str) -> bool:
                return needle in (line.lower() if ignore_case else line)

        else:
            try:
                compiled = re.compile(pattern, re.IGNORECASE if ignore_case else 0)
            except re.error as exc:
                raise _Refusal("invalid_pattern", f"pattern is not a valid regular expression: {exc}", "pattern")

            def is_match(line: str) -> bool:
                return compiled.search(line) is not None

        multi = len(files) > 1
        matches: List[dict] = []
        counts: List[dict] = []
        total = 0
        truncated = False
        for node in files:
            per_file = 0
            for index, line in enumerate(_split_lines(node.content), start=1):
                selected = is_match(line)
                if invert:
                    selected = not selected
                if not selected:
                    continue
                per_file += 1
                total += 1
                if not count_only:
                    pieces = []
                    if multi:
                        pieces.append(node.path)
                    if line_number:
                        pieces.append(str(index))
                    pieces.append(line)
                    matches.append(
                        {
                            "path": node.path,
                            "line": index if line_number else None,
                            "text": line,
                            "rendered": ":".join(pieces),
                        }
                    )
                if limit is not None and per_file >= limit:
                    truncated = True
                    break
            counts.append({"path": node.path, "count": per_file})
        result = {
            "count": total,
            "exit_status": 0 if total > 0 else 1,
            "truncated": truncated,
        }
        if count_only:
            result["counts"] = counts
        else:
            result["matches"] = matches
        return result

    @tool
    def diff_files(
        self,
        left_path: str,
        right_path: str,
        context: int = 3,
        format: Literal["unified", "normal"] = "unified",
    ) -> dict:
        """Compare the current content of two workspace files.

        Returns the difference plus the exact hashes it compared, so a candidate fix can
        be verified before staging. Both paths may sit in either zone. A missing or
        directory operand is a refusal, never a silent 'identical'. Pure read.

        Args:
            left_path: Absolute path of the left-hand file.
            right_path: Absolute path of the right-hand file.
            context: Unified-format context lines per hunk, 0 to 10.
            format: 'unified' (default) or 'normal'.

        Returns:
            Dict with left_path, right_path, identical, exit_status (0 identical, 1
            different), added_lines, removed_lines, left_sha256, right_sha256 and diff.
        """
        try:
            return self._diff_files(left_path, right_path, context, format)
        except _Refusal as exc:
            return exc.envelope()

    def _diff_files(self, left_path, right_path, context, format) -> dict:
        if format not in ("unified", "normal"):
            raise _Refusal("invalid_format", "format must be 'unified' or 'normal'", "format")
        span = _as_int(context, "context", 3)
        if span is None or span < 0 or span > 10:
            raise _Refusal("invalid_context", "context must be an integer between 0 and 10", "context")
        left_normalized = self._resolve(left_path, "left_path")
        right_normalized = self._resolve(right_path, "right_path")
        left = self.config.nodes.get(left_normalized)
        if left is None:
            raise _Refusal("not_found", f"no node exists at path {left_normalized}", "left_path")
        if left.kind != "file":
            raise _Refusal("not_a_file", f"path '{left_normalized}' is a directory", "left_path")
        right = self.config.nodes.get(right_normalized)
        if right is None:
            raise _Refusal("not_found", f"no node exists at path {right_normalized}", "right_path")
        if right.kind != "file":
            raise _Refusal("not_a_file", f"path '{right_normalized}' is a directory", "right_path")
        identical = left.content == right.content
        diff_text, added, removed = _make_diff(
            left.content,
            right.content,
            f"a/{left_normalized.rsplit('/', 1)[-1]}\t{left.mtime}",
            f"b/{right_normalized.rsplit('/', 1)[-1]}\t{right.mtime}",
            span,
            format,
        )
        return {
            "left_path": left_normalized,
            "right_path": right_normalized,
            "identical": identical,
            "exit_status": 0 if identical else 1,
            "added_lines": added,
            "removed_lines": removed,
            "left_sha256": left.sha256,
            "right_sha256": right.sha256,
            "diff": diff_text,
        }

    # ---------------------------------------------------------------- command runner

    @tool
    def run_diagnostic_command(self, command: str) -> dict:
        """Execute a caller-written pipeline over the current workspace file contents.

        Supported utilities: grep (-c -i -n -v -F -m N), wc (-l -w -c), head/tail (-n N),
        sort (-n -r -u -k N -t C), uniq (-c -d -u) and jsonl_summary (--filter F=V,
        --group-by F, --metric count|sum|avg|min|max, --field F). No shell, no
        redirection, no percentile math. Every call is recorded as a run, including
        non-zero statuses, together with the sha256 of each file it read.

        Args:
            command: Pipeline text, e.g. "grep -c -F MRC-API-0419 <path> | sort -n".

        Returns:
            Dict with run_id, command, stages, inputs, started_at, exit_status (0 ok or
            match, 1 no match, 2 trouble, 127 unsupported utility), stdout, stderr and
            matched_line_count.
        """
        try:
            return self._run_command(command)
        except _Refusal as exc:
            return exc.envelope()

    def _parse_pipeline(self, command: str) -> List[PipelineStage]:
        tokens = _tokenize(command)
        if not tokens:
            raise _StageFailure(2, "parse error: empty command")
        stages: List[List[str]] = []
        current: List[str] = []
        for text, was_quoted in tokens:
            if text == "|" and not was_quoted:
                if not current:
                    raise _StageFailure(2, "parse error: empty pipeline stage")
                stages.append(current)
                current = []
            else:
                current.append(text)
        if not current:
            raise _StageFailure(2, "parse error: empty pipeline stage")
        stages.append(current)
        return [PipelineStage(utility=stage[0], args=stage[1:]) for stage in stages]

    def _run_command(self, command) -> dict:
        if not isinstance(command, str) or command.strip() == "":
            raise _Refusal(
                "invalid_command", "command is empty; nothing was executed or recorded", "command"
            )
        stages: List[PipelineStage] = []
        parse_failure: Optional[_StageFailure] = None
        try:
            stages = self._parse_pipeline(command)
        except _StageFailure as exc:
            parse_failure = exc
        inputs: List[RunInput] = []
        exit_status = 0
        stdout = ""
        stderr = ""
        matched: Optional[int] = None
        if parse_failure is not None:
            exit_status = parse_failure.status
            stderr = parse_failure.message
        else:
            stdin: Optional[str] = None
            for stage in stages:
                try:
                    out, err, status, stage_matched = self._exec_stage(stage, stdin, inputs)
                except _StageFailure as exc:
                    stdout = exc.partial
                    stderr = exc.message
                    exit_status = exc.status
                    break
                stdout = out
                stderr = err
                exit_status = status
                if stage_matched is not None:
                    matched = stage_matched
                if status in (2, 127):
                    break
                stdin = out
        deduped: List[RunInput] = []
        seen: List[str] = []
        for item in inputs:
            if item.path in seen:
                continue
            seen.append(item.path)
            deduped.append(item)
        seq, run_id = self._next_run_id()
        run = DiagnosticRun(
            run_id=run_id,
            command=command,
            stages=stages,
            inputs=deduped,
            started_at=self._now(),
            exit_status=exit_status,
            stdout=stdout,
            stderr=stderr,
            matched_line_count=matched,
        )
        self.config.diagnostic_runs[run_id] = run
        self.config.run_seq = seq
        return self._run_public(run)

    def _exec_stage(self, stage: PipelineStage, stdin: Optional[str], inputs: List[RunInput]):
        if stage.utility not in _SUPPORTED_UTILITIES:
            raise _StageFailure(
                127,
                f"{stage.utility}: unsupported utility; supported utilities are "
                + ", ".join(_SUPPORTED_UTILITIES),
            )
        handler = getattr(self, "_util_" + stage.utility)
        return handler(stage.args, stdin, inputs)

    def _command_source(self, raw: str, prefix: str):
        try:
            normalized = self._resolve(raw)
        except _Refusal:
            raise _StageFailure(2, f"{prefix}: {raw}: No such file or directory")
        node = self.config.nodes.get(normalized)
        if node is None:
            raise _StageFailure(2, f"{prefix}: {raw}: No such file or directory")
        return normalized, node

    def _read_one(self, raw_path: Optional[str], stdin: Optional[str], inputs: List[RunInput], prefix: str):
        if raw_path is None:
            return None, (stdin if stdin is not None else "")
        normalized, node = self._command_source(raw_path, prefix)
        if node.kind != "file":
            raise _StageFailure(2, f"{prefix}: {raw_path}: Is a directory")
        inputs.append(RunInput(path=normalized, sha256=node.sha256 or ""))
        return normalized, node.content

    def _util_grep(self, args: List[str], stdin: Optional[str], inputs: List[RunInput]):
        show_count = False
        ignore_case = False
        line_number = False
        invert = False
        fixed = False
        max_matches: Optional[int] = None
        index = 0
        while index < len(args) and args[index].startswith("-") and args[index] != "-":
            token = args[index]
            if token == "--":
                index += 1
                break
            consumed = False
            position = 1
            while position < len(token):
                letter = token[position]
                if letter == "c":
                    show_count = True
                elif letter == "i":
                    ignore_case = True
                elif letter == "n":
                    line_number = True
                elif letter == "v":
                    invert = True
                elif letter == "F":
                    fixed = True
                elif letter == "m":
                    rest = token[position + 1 :]
                    if rest:
                        raw_count = rest
                    else:
                        if index + 1 >= len(args):
                            raise _StageFailure(2, "grep: option requires an argument -- 'm'")
                        raw_count = args[index + 1]
                        consumed = True
                    try:
                        max_matches = int(raw_count)
                    except (TypeError, ValueError):
                        raise _StageFailure(2, f"grep: invalid max count '{raw_count}'")
                    if max_matches < 0:
                        raise _StageFailure(2, "grep: max count must not be negative")
                    position = len(token)
                    continue
                else:
                    raise _StageFailure(2, f"grep: invalid option -- '{letter}'")
                position += 1
            index += 2 if consumed else 1
        if index >= len(args):
            raise _StageFailure(2, "grep: usage: grep [OPTION]... PATTERN [FILE]...")
        pattern = args[index]
        raw_paths = args[index + 1 :]
        if fixed:
            needle = pattern.lower() if ignore_case else pattern

            def is_match(line: str) -> bool:
                return needle in (line.lower() if ignore_case else line)

        else:
            try:
                compiled = re.compile(pattern, re.IGNORECASE if ignore_case else 0)
            except re.error as exc:
                raise _StageFailure(2, f"grep: invalid pattern: {exc}")

            def is_match(line: str) -> bool:
                return compiled.search(line) is not None

        sources: List[Tuple[Optional[str], str]] = []
        if raw_paths:
            for raw in raw_paths:
                normalized, node = self._command_source(raw, "grep")
                if node.kind == "file":
                    inputs.append(RunInput(path=normalized, sha256=node.sha256 or ""))
                    sources.append((normalized, node.content))
                else:
                    prefix = normalized + "/"
                    for child_path in sorted(
                        [p for p in self.config.nodes if p.startswith(prefix)],
                        key=lambda value: value.encode("utf-8"),
                    ):
                        child = self.config.nodes[child_path]
                        if child.kind != "file":
                            continue
                        inputs.append(RunInput(path=child_path, sha256=child.sha256 or ""))
                        sources.append((child_path, child.content))
        else:
            sources.append((None, stdin if stdin is not None else ""))
        multi = len(sources) > 1
        out_lines: List[str] = []
        counts: List[Tuple[Optional[str], int]] = []
        total = 0
        for label, text in sources:
            per_file = 0
            for line_index, line in enumerate(_split_lines(text), start=1):
                selected = is_match(line)
                if invert:
                    selected = not selected
                if not selected:
                    continue
                per_file += 1
                total += 1
                if not show_count:
                    pieces = []
                    if multi and label is not None:
                        pieces.append(label)
                    if line_number:
                        pieces.append(str(line_index))
                    pieces.append(line)
                    out_lines.append(":".join(pieces))
                if max_matches is not None and per_file >= max_matches:
                    break
            counts.append((label, per_file))
        if show_count:
            if multi:
                stdout = "".join(f"{label}:{count}\n" for label, count in counts)
            else:
                stdout = (f"{counts[0][1]}\n" if counts else "0\n")
        else:
            stdout = "".join(line + "\n" for line in out_lines)
        return stdout, "", (0 if total > 0 else 1), total

    def _util_wc(self, args: List[str], stdin: Optional[str], inputs: List[RunInput]):
        show_lines = show_words = show_bytes = False
        raw_paths: List[str] = []
        index = 0
        while index < len(args):
            token = args[index]
            if token == "--":
                raw_paths.extend(args[index + 1 :])
                break
            if token.startswith("-") and len(token) > 1 and token != "-":
                for letter in token[1:]:
                    if letter == "l":
                        show_lines = True
                    elif letter == "w":
                        show_words = True
                    elif letter == "c":
                        show_bytes = True
                    else:
                        raise _StageFailure(2, f"wc: invalid option -- '{letter}'")
                index += 1
                continue
            raw_paths.append(token)
            index += 1
        if not (show_lines or show_words or show_bytes):
            show_lines = show_words = show_bytes = True
        sources: List[Tuple[Optional[str], str]] = []
        if raw_paths:
            for raw in raw_paths:
                normalized, node = self._command_source(raw, "wc")
                if node.kind != "file":
                    raise _StageFailure(2, f"wc: {raw}: Is a directory")
                inputs.append(RunInput(path=normalized, sha256=node.sha256 or ""))
                sources.append((normalized, node.content))
        else:
            sources.append((None, stdin if stdin is not None else ""))
        rows: List[str] = []
        total_lines = total_words = total_bytes = 0
        for label, text in sources:
            line_count = text.count("\n")
            word_count = len(text.split())
            byte_count = len(text.encode("utf-8"))
            total_lines += line_count
            total_words += word_count
            total_bytes += byte_count
            pieces: List[str] = []
            if show_lines:
                pieces.append(str(line_count))
            if show_words:
                pieces.append(str(word_count))
            if show_bytes:
                pieces.append(str(byte_count))
            rows.append(" ".join(pieces) if label is None else " ".join(pieces) + " " + label)
        if len(sources) > 1:
            pieces = []
            if show_lines:
                pieces.append(str(total_lines))
            if show_words:
                pieces.append(str(total_words))
            if show_bytes:
                pieces.append(str(total_bytes))
            rows.append(" ".join(pieces) + " total")
        return "".join(row + "\n" for row in rows), "", 0, None

    def _util_headtail(self, utility: str, args: List[str], stdin: Optional[str], inputs: List[RunInput]):
        count = 10
        raw_path: Optional[str] = None
        index = 0
        while index < len(args):
            token = args[index]
            if token == "--":
                index += 1
                continue
            if token.startswith("-n"):
                if len(token) > 2:
                    raw_count = token[2:]
                    index += 1
                else:
                    if index + 1 >= len(args):
                        raise _StageFailure(2, f"{utility}: option requires an argument -- 'n'")
                    raw_count = args[index + 1]
                    index += 2
                try:
                    count = int(raw_count)
                except (TypeError, ValueError):
                    raise _StageFailure(2, f"{utility}: invalid number of lines: '{raw_count}'")
                if count < 0:
                    raise _StageFailure(2, f"{utility}: invalid number of lines: '{raw_count}'")
                continue
            if token.startswith("-") and len(token) > 1 and token[1:].isdigit():
                count = int(token[1:])
                index += 1
                continue
            if token.startswith("-") and len(token) > 1:
                raise _StageFailure(2, f"{utility}: invalid option -- '{token[1]}'")
            if raw_path is not None:
                raise _StageFailure(2, f"{utility}: extra operand '{token}'")
            raw_path = token
            index += 1
        _, text = self._read_one(raw_path, stdin, inputs, utility)
        lines = _split_lines(text)
        if utility == "head":
            selected = lines[:count]
        elif count == 0:
            selected = []
        else:
            selected = lines[-count:]
        return "".join(line + "\n" for line in selected), "", 0, None

    def _util_head(self, args, stdin, inputs):
        return self._util_headtail("head", args, stdin, inputs)

    def _util_tail(self, args, stdin, inputs):
        return self._util_headtail("tail", args, stdin, inputs)

    def _util_sort(self, args: List[str], stdin: Optional[str], inputs: List[RunInput]):
        numeric = reverse = unique = False
        key: Optional[int] = None
        separator: Optional[str] = None
        raw_path: Optional[str] = None
        index = 0
        while index < len(args):
            token = args[index]
            if token == "--":
                index += 1
                continue
            if token.startswith("-") and len(token) > 1 and token != "-":
                position = 1
                consumed = False
                while position < len(token):
                    letter = token[position]
                    if letter == "n":
                        numeric = True
                    elif letter == "r":
                        reverse = True
                    elif letter == "u":
                        unique = True
                    elif letter in ("k", "t"):
                        rest = token[position + 1 :]
                        if rest:
                            value = rest
                        else:
                            if index + 1 >= len(args):
                                raise _StageFailure(2, f"sort: option requires an argument -- '{letter}'")
                            value = args[index + 1]
                            consumed = True
                        if letter == "k":
                            try:
                                key = int(value.split(",")[0])
                            except (TypeError, ValueError):
                                raise _StageFailure(2, f"sort: invalid key '{value}'")
                            if key < 1:
                                raise _StageFailure(2, f"sort: invalid key '{value}'")
                        else:
                            if len(value) != 1:
                                raise _StageFailure(2, "sort: field separator must be a single character")
                            separator = value
                        position = len(token)
                        continue
                    else:
                        raise _StageFailure(2, f"sort: invalid option -- '{letter}'")
                    position += 1
                index += 2 if consumed else 1
                continue
            if raw_path is not None:
                raise _StageFailure(2, f"sort: extra operand '{token}'")
            raw_path = token
            index += 1
        _, text = self._read_one(raw_path, stdin, inputs, "sort")
        lines = _split_lines(text)

        def sort_key(line: str):
            if key is not None:
                fields = line.split(separator) if separator is not None else line.split()
                value = fields[key - 1] if len(fields) >= key else ""
            else:
                value = line
            if numeric:
                found = _NUMBER_RX.search(value)
                if found is None:
                    return Decimal(0)
                try:
                    return Decimal(found.group(0))
                except InvalidOperation:
                    return Decimal(0)
            return value.encode("utf-8")

        ordered = sorted(lines, key=sort_key, reverse=reverse)
        if unique:
            deduped: List[str] = []
            previous = None
            for line in ordered:
                current = sort_key(line)
                if deduped and current == previous:
                    continue
                deduped.append(line)
                previous = current
            ordered = deduped
        return "".join(line + "\n" for line in ordered), "", 0, None

    def _util_uniq(self, args: List[str], stdin: Optional[str], inputs: List[RunInput]):
        show_count = only_duplicates = only_unique = False
        raw_path: Optional[str] = None
        index = 0
        while index < len(args):
            token = args[index]
            if token == "--":
                index += 1
                continue
            if token.startswith("-") and len(token) > 1 and token != "-":
                for letter in token[1:]:
                    if letter == "c":
                        show_count = True
                    elif letter == "d":
                        only_duplicates = True
                    elif letter == "u":
                        only_unique = True
                    else:
                        raise _StageFailure(2, f"uniq: invalid option -- '{letter}'")
                index += 1
                continue
            if raw_path is not None:
                raise _StageFailure(2, f"uniq: extra operand '{token}'")
            raw_path = token
            index += 1
        _, text = self._read_one(raw_path, stdin, inputs, "uniq")
        groups: List[List] = []
        for line in _split_lines(text):
            if groups and groups[-1][0] == line:
                groups[-1][1] += 1
            else:
                groups.append([line, 1])
        out: List[str] = []
        for line, occurrences in groups:
            if only_duplicates and occurrences < 2:
                continue
            if only_unique and occurrences != 1:
                continue
            out.append(f"{occurrences} {line}" if show_count else line)
        return "".join(line + "\n" for line in out), "", 0, None

    def _util_jsonl_summary(self, args: List[str], stdin: Optional[str], inputs: List[RunInput]):
        filters: List[Tuple[str, str]] = []
        group_by: Optional[str] = None
        metric = "count"
        value_field: Optional[str] = None
        raw_paths: List[str] = []
        index = 0

        def take_value(option: str, inline: str) -> str:
            nonlocal index
            if inline:
                return inline
            index += 1
            if index >= len(args):
                raise _StageFailure(2, f"jsonl_summary: {option} requires a value")
            return args[index]

        while index < len(args):
            token = args[index]
            if token == "--filter" or token == "--where":
                spec = take_value(token, "")
                if "=" not in spec:
                    raise _StageFailure(2, f"jsonl_summary: {token} expects FIELD=VALUE, got '{spec}'")
                name, _, wanted = spec.partition("=")
                filters.append((name, wanted))
            elif token.startswith("--filter=") or token.startswith("--where="):
                spec = token.split("=", 1)[1]
                if "=" not in spec:
                    raise _StageFailure(2, f"jsonl_summary: filter expects FIELD=VALUE, got '{spec}'")
                name, _, wanted = spec.partition("=")
                filters.append((name, wanted))
            elif token == "--group-by":
                group_by = take_value(token, "")
            elif token.startswith("--group-by="):
                group_by = token.split("=", 1)[1]
            elif token == "--metric":
                metric = take_value(token, "")
            elif token.startswith("--metric="):
                metric = token.split("=", 1)[1]
            elif token == "--field":
                value_field = take_value(token, "")
            elif token.startswith("--field="):
                value_field = token.split("=", 1)[1]
            elif token.startswith("--"):
                raise _StageFailure(2, f"jsonl_summary: unknown option '{token}'")
            else:
                raw_paths.append(token)
            index += 1
        if metric not in ("count", "sum", "avg", "min", "max"):
            raise _StageFailure(2, f"jsonl_summary: invalid metric '{metric}'")
        if metric != "count" and not value_field:
            raise _StageFailure(2, f"jsonl_summary: --metric {metric} requires --field FIELD")

        sources: List[Tuple[Optional[str], str]] = []
        if raw_paths:
            for raw in raw_paths:
                normalized, node = self._command_source(raw, "jsonl_summary")
                if node.kind != "file":
                    raise _StageFailure(2, f"jsonl_summary: {raw}: Is a directory")
                inputs.append(RunInput(path=normalized, sha256=node.sha256 or ""))
                sources.append((normalized, node.content))
        else:
            sources.append((None, stdin if stdin is not None else ""))

        records: List[dict] = []
        for label, text in sources:
            for line_index, line in enumerate(_split_lines(text), start=1):
                if line.strip() == "":
                    continue
                try:
                    parsed = json.loads(line)
                except ValueError:
                    raise _StageFailure(
                        2,
                        f"jsonl_summary: {label or '<stdin>'}:{line_index}: invalid JSON line",
                        "",
                    )
                if not isinstance(parsed, dict):
                    raise _StageFailure(
                        2,
                        f"jsonl_summary: {label or '<stdin>'}:{line_index}: JSON value is not an object",
                        "",
                    )
                records.append(parsed)

        for name, wanted in filters:
            records = [record for record in records if _cell(record.get(name)) == wanted]

        groups: Dict[str, List[dict]] = {}
        for record in records:
            bucket = _cell(record.get(group_by)) if group_by is not None else "all"
            groups.setdefault(bucket, []).append(record)

        rows: List[str] = []
        for bucket in sorted(groups.keys(), key=lambda value: value.encode("utf-8")):
            members = groups[bucket]
            if metric == "count":
                rows.append(f"{bucket} {len(members)}")
                continue
            values: List[Decimal] = []
            for record in members:
                if value_field not in record:
                    raise _StageFailure(
                        2,
                        f"jsonl_summary: unknown field '{value_field}'; the record at group "
                        f"'{bucket}' does not carry it",
                    )
                number = _decimal(record.get(value_field))
                if number is not None:
                    values.append(number)
            if not values:
                rows.append(f"{bucket} null")
                continue
            if metric == "sum":
                result = sum(values, Decimal(0))
            elif metric == "avg":
                result = sum(values, Decimal(0)) / Decimal(len(values))
            elif metric == "min":
                result = min(values)
            else:
                result = max(values)
            rows.append(f"{bucket} {_fmt_decimal(result)}")
        return "".join(row + "\n" for row in rows), "", 0, None

    @tool
    def list_diagnostic_runs(self, run_id: Optional[str] = None, limit: int = 20) -> dict:
        """Read recorded diagnostic runs verbatim, newest first.

        A run keeps the exact command, its parsed stages, the sha256 of every file it
        read, its exit status and its output, so a later write cannot rewrite it. Pure
        read.

        Args:
            run_id: Fetch a single recorded run, e.g. 'RUN-2026-0720-001'; omit to page.
            limit: Maximum runs returned, 1 to 200.

        Returns:
            Dict with count and runs, each carrying run_id, command, stages, inputs,
            started_at, exit_status, stdout, stderr and matched_line_count.
        """
        try:
            return self._list_diagnostic_runs(run_id, limit)
        except _Refusal as exc:
            return exc.envelope()

    def _list_diagnostic_runs(self, run_id, limit) -> dict:
        page = _as_int(limit, "limit", 20)
        if page is None or page < 1 or page > 200:
            raise _Refusal("invalid_parameter", "limit must be an integer between 1 and 200", "limit")
        if run_id is not None:
            if not isinstance(run_id, str) or run_id not in self.config.diagnostic_runs:
                raise _Refusal(
                    "run_not_found", f"no diagnostic run has the id {run_id!r}", "run_id"
                )
            return {"count": 1, "runs": [self._run_public(self.config.diagnostic_runs[run_id])]}
        ordered = sorted(
            self.config.diagnostic_runs.values(),
            key=lambda run: (run.started_at, run.run_id),
            reverse=True,
        )
        selected = ordered[:page]
        return {"count": len(selected), "runs": [self._run_public(run) for run in selected]}

    # ---------------------------------------------------------------- grant citations

    @tool
    def record_grant_citation(
        self,
        grant_reference: str,
        cluster: str,
        service: str,
        path_prefix: str,
        valid_from: str,
        valid_until: str,
    ) -> dict:
        """Transcribe the break-glass grant the security duty officer issued in AccessGate.

        The reference is stored verbatim and never minted, parsed or extended here. A
        citation naming a different cluster or service is recorded and simply computes
        as out_of_scope, so no write can use it.

        Args:
            grant_reference: The opaque reference string issued in AccessGate.
            cluster: Cluster the grant is scoped to, e.g. 'usw2-prod-01'.
            service: Service the grant is scoped to, e.g. 'checkout-edge'.
            path_prefix: Absolute path prefix the grant covers.
            valid_from: ISO 8601 instant the grant becomes usable.
            valid_until: ISO 8601 instant the grant stops being usable.

        Returns:
            Dict with the stored scope, recorded_at, revoked_at null and the status
            computed at current_time (active, not_yet_valid, expired, revoked or
            out_of_scope).
        """
        try:
            return self._record_grant_citation(
                grant_reference, cluster, service, path_prefix, valid_from, valid_until
            )
        except _Refusal as exc:
            return exc.envelope()

    def _record_grant_citation(self, grant_reference, cluster, service, path_prefix, valid_from, valid_until) -> dict:
        for name, value in (
            ("grant_reference", grant_reference),
            ("cluster", cluster),
            ("service", service),
            ("path_prefix", path_prefix),
            ("valid_from", valid_from),
            ("valid_until", valid_until),
        ):
            if not isinstance(value, str) or value.strip() == "":
                raise _Refusal(
                    "invalid_parameter", f"{name} must be a non-empty string", name
                )
        if grant_reference in self.config.grant_citations:
            raise _Refusal(
                "grant_already_recorded",
                "a citation for this reference already exists; revocation is recorded by "
                "revoke_grant_citation",
                "grant_reference",
            )
        if not path_prefix.startswith("/"):
            raise _Refusal(
                "invalid_path_prefix",
                f"path_prefix {path_prefix!r} must be an absolute path",
                "path_prefix",
            )
        try:
            start = _parse_instant(valid_from)
        except ValueError:
            raise _Refusal(
                "invalid_timestamp", f"valid_from {valid_from!r} is not an ISO 8601 instant", "valid_from"
            )
        try:
            end = _parse_instant(valid_until)
        except ValueError:
            raise _Refusal(
                "invalid_timestamp", f"valid_until {valid_until!r} is not an ISO 8601 instant", "valid_until"
            )
        if not start < end:
            raise _Refusal(
                "invalid_validity_window",
                f"valid_until {valid_until} is not after valid_from {valid_from}",
                "valid_until",
            )
        citation = GrantCitation(
            grant_reference=grant_reference,
            cluster=cluster,
            service=service,
            path_prefix=path_prefix,
            valid_from=valid_from,
            valid_until=valid_until,
            recorded_at=self._now(),
            revoked_at=None,
        )
        self.config.grant_citations[grant_reference] = citation
        return self._citation_public(citation)

    @tool
    def list_grant_citations(self, grant_reference: Optional[str] = None) -> dict:
        """Check which grant citations exist, what they cover and whether each is usable now.

        Status is computed on every read from current_time, the recorded scope and the
        workspace cluster/service; nothing is persisted by this call. Pure read.

        Args:
            grant_reference: Fetch a single citation by its opaque reference; omit to list all.

        Returns:
            Dict with count and citations ordered by recorded_at then grant_reference, each
            carrying the recorded scope, revoked_at and computed status.
        """
        try:
            return self._list_grant_citations(grant_reference)
        except _Refusal as exc:
            return exc.envelope()

    def _list_grant_citations(self, grant_reference) -> dict:
        if grant_reference is not None:
            citation = (
                self.config.grant_citations.get(grant_reference)
                if isinstance(grant_reference, str)
                else None
            )
            if citation is None:
                raise _Refusal(
                    "grant_not_recorded",
                    f"no citation exists for grant reference {grant_reference!r}",
                    "grant_reference",
                )
            return {"count": 1, "citations": [self._citation_public(citation)]}
        ordered = sorted(
            self.config.grant_citations.values(),
            key=lambda citation: (citation.recorded_at, citation.grant_reference),
        )
        return {
            "count": len(ordered),
            "citations": [self._citation_public(citation) for citation in ordered],
        }

    @tool
    def revoke_grant_citation(self, grant_reference: str) -> dict:
        """Record the officer's revocation so the break-glass window closes for further writes.

        Already-written nodes keep authorizing_grant_reference and already-staged patches
        keep grant_reference and grant_scope, so past work stays attributable.

        Args:
            grant_reference: Reference of the recorded citation to revoke.

        Returns:
            Dict with the stored scope, recorded_at, revoked_at set to current_time and
            status 'revoked'.
        """
        try:
            return self._revoke_grant_citation(grant_reference)
        except _Refusal as exc:
            return exc.envelope()

    def _revoke_grant_citation(self, grant_reference) -> dict:
        if not isinstance(grant_reference, str):
            raise _Refusal(
                "invalid_parameter", "grant_reference must be a string", "grant_reference"
            )
        citation = self.config.grant_citations.get(grant_reference)
        if citation is None:
            raise _Refusal(
                "grant_not_recorded",
                f"no citation exists for grant reference {grant_reference!r}",
                "grant_reference",
            )
        if citation.revoked_at:
            raise _Refusal(
                "grant_already_revoked",
                f"citation was already revoked at {citation.revoked_at}",
                "grant_reference",
            )
        updated = citation.model_copy(update={"revoked_at": self._now()})
        self.config.grant_citations[grant_reference] = updated
        return self._citation_public(updated)

    # ---------------------------------------------------------------- mutations

    @tool
    def copy_file(self, source_path: str, destination_path: str, grant_reference: str) -> dict:
        """Copy a file byte for byte, normally from the capture zone into the remediation area.

        The destination must be a new path inside the remediation zone whose parent exists,
        and the cited grant must be active at current_time, name the workspace cluster and
        service, and cover the destination. The source is never altered. Nothing is
        created on refusal.

        Args:
            source_path: Absolute existing file path, either zone.
            destination_path: Absolute new path in the remediation zone.
            grant_reference: Reference recorded by record_grant_citation covering the destination.

        Returns:
            Dict of the created node with path, zone, size_bytes, lines, sha256, mtime,
            version 1, authorizing_grant_reference and source_path.
        """
        try:
            return self._copy_file(source_path, destination_path, grant_reference)
        except _Refusal as exc:
            return exc.envelope()

    def _copy_file(self, source_path, destination_path, grant_reference) -> dict:
        source_normalized = self._resolve(source_path, "source_path")
        source = self.config.nodes.get(source_normalized)
        if source is None:
            raise _Refusal("not_found", f"no node exists at path {source_normalized}", "source_path")
        if source.kind != "file":
            raise _Refusal(
                "not_a_file", f"source path {source_normalized} is a directory", "source_path"
            )
        destination = self._resolve(destination_path, "destination_path")
        zone = self._zone(destination)
        if zone == "capture":
            raise _Refusal(
                "evidence_immutable",
                f"{destination} is in the immutable capture zone; copies must land under "
                f"{REMEDIATION_DIR}",
                "destination_path",
            )
        if zone != "remediation":
            raise _Refusal(
                "invalid_zone",
                f"{destination} is not inside the remediation work area {REMEDIATION_DIR}",
                "destination_path",
            )
        parent = destination.rsplit("/", 1)[0]
        parent_node = self.config.nodes.get(parent)
        if parent_node is None or parent_node.kind != "directory":
            raise _Refusal(
                "parent_not_found", f"parent directory {parent} does not exist", "destination_path"
            )
        if destination in self.config.nodes:
            raise _Refusal(
                "destination_exists", f"a node already exists at {destination}", "destination_path"
            )
        self._require_active_grant(grant_reference, destination, "path_not_covered")
        node = WorkspaceNode(
            path=destination,
            kind="file",
            zone="remediation",
            size_bytes=len(source.content.encode("utf-8")),
            lines=len(_split_lines(source.content)),
            sha256=_sha256(source.content),
            mtime=self._now(),
            version=1,
            authorizing_grant_reference=grant_reference,
            content=source.content,
        )
        self.config.nodes[destination] = node
        self._record_version(node, grant_reference)
        payload = self._node_public(node)
        payload["source_path"] = source_normalized
        return payload

    @tool
    def write_file(
        self,
        path: str,
        content: str,
        grant_reference: str,
        expected_sha256: Optional[str] = None,
    ) -> dict:
        """Create or replace a remediation-zone file with exact content.

        Capture-zone paths are refused so evidence hashes never move. Replacing an
        existing file requires expected_sha256 equal to its current hash; creating a new
        file requires it to be omitted. The cited grant must be active and cover the path.
        A refusal creates no version.

        Args:
            path: Absolute destination path in the remediation zone.
            content: Exact UTF-8 text to store, byte for byte, with no added newline.
            grant_reference: Reference of a recorded, active grant covering this path.
            expected_sha256: Current hash of the file being replaced; omit when creating.

        Returns:
            Dict of the resulting node with version, sha256, size_bytes, lines, mtime,
            authorizing_grant_reference, previous_sha256 and previous_version.
        """
        try:
            return self._write_file(path, content, grant_reference, expected_sha256)
        except _Refusal as exc:
            return exc.envelope()

    def _write_file(self, path, content, grant_reference, expected_sha256) -> dict:
        if not isinstance(content, str):
            raise _Refusal("invalid_parameter", "content must be a string", "content")
        if expected_sha256 is not None and not isinstance(expected_sha256, str):
            raise _Refusal(
                "invalid_parameter", "expected_sha256 must be a string", "expected_sha256"
            )
        normalized = self._resolve(path)
        zone = self._zone(normalized)
        if zone == "capture":
            raise _Refusal(
                "evidence_immutable",
                f"{normalized} is in the immutable capture zone; remediation writes belong "
                f"under {REMEDIATION_DIR}",
                "path",
            )
        if zone != "remediation":
            raise _Refusal(
                "invalid_zone",
                f"{normalized} is not inside the remediation work area {REMEDIATION_DIR}",
                "path",
            )
        parent = normalized.rsplit("/", 1)[0]
        parent_node = self.config.nodes.get(parent)
        if parent_node is None or parent_node.kind != "directory":
            raise _Refusal("parent_not_found", f"parent directory {parent} does not exist", "path")
        existing = self.config.nodes.get(normalized)
        if existing is not None:
            if existing.kind != "file":
                raise _Refusal("not_a_file", f"path '{normalized}' is a directory", "path")
            if expected_sha256 is None:
                raise _Refusal(
                    "expected_sha256_required",
                    f"{normalized} already exists at version {existing.version}; supply "
                    "expected_sha256 to replace it",
                    "expected_sha256",
                )
            if expected_sha256 != existing.sha256:
                raise _Refusal(
                    "version_conflict",
                    f"expected_sha256 {expected_sha256} does not match the current sha256 "
                    f"{existing.sha256}",
                    "expected_sha256",
                )
        elif expected_sha256 is not None:
            raise _Refusal(
                "unexpected_expected_sha256",
                f"{normalized} does not exist; omit expected_sha256 when creating a new file",
                "expected_sha256",
            )
        self._require_active_grant(grant_reference, normalized, "path_not_covered")
        previous_sha = existing.sha256 if existing is not None else None
        previous_version = existing.version if existing is not None else None
        version = (existing.version + 1) if existing is not None else 1
        node = WorkspaceNode(
            path=normalized,
            kind="file",
            zone="remediation",
            size_bytes=len(content.encode("utf-8")),
            lines=len(_split_lines(content)),
            sha256=_sha256(content),
            mtime=self._now(),
            version=version,
            authorizing_grant_reference=grant_reference,
            content=content,
        )
        self.config.nodes[normalized] = node
        self._record_version(node, grant_reference)
        payload = self._node_public(node)
        payload["previous_sha256"] = previous_sha
        payload["previous_version"] = previous_version
        return payload

    @tool
    def edit_file(
        self,
        path: str,
        old_string: str,
        new_string: str,
        expected_sha256: str,
        grant_reference: str,
    ) -> dict:
        """Apply one exact literal replacement to a remediation-zone file.

        The replacement is plain text, never a regular expression: old_string must occur
        exactly once in the current content. expected_sha256 must equal the current hash,
        so a stale baseline is refused instead of clobbering the file. A refusal creates
        no version.

        Args:
            path: Absolute path of the remediation-zone file to edit.
            old_string: Exact text to replace; must occur exactly once.
            new_string: Exact replacement text; an empty string deletes the match.
            expected_sha256: The hash the caller believes the file currently has.
            grant_reference: Reference of a recorded, active grant covering this path.

        Returns:
            Dict of the resulting node with version, sha256, size_bytes, lines, mtime,
            authorizing_grant_reference, previous_sha256 and replacements 1.
        """
        try:
            return self._edit_file(path, old_string, new_string, expected_sha256, grant_reference)
        except _Refusal as exc:
            return exc.envelope()

    def _edit_file(self, path, old_string, new_string, expected_sha256, grant_reference) -> dict:
        for name, value in (
            ("old_string", old_string),
            ("new_string", new_string),
            ("expected_sha256", expected_sha256),
        ):
            if not isinstance(value, str):
                raise _Refusal("invalid_parameter", f"{name} must be a string", name)
        normalized = self._resolve(path)
        node = self.config.nodes.get(normalized)
        if node is None:
            raise _Refusal("not_found", f"no node exists at path {normalized}", "path")
        if node.kind != "file":
            raise _Refusal("not_a_file", f"path '{normalized}' is a directory", "path")
        zone = self._zone(normalized)
        if zone == "capture":
            raise _Refusal(
                "evidence_immutable",
                f"{normalized} is in the immutable capture zone; copy it into "
                f"{REMEDIATION_DIR} before editing",
                "path",
            )
        if zone != "remediation":
            raise _Refusal(
                "invalid_zone",
                f"{normalized} is not inside the remediation work area {REMEDIATION_DIR}",
                "path",
            )
        if expected_sha256 != node.sha256:
            raise _Refusal(
                "version_conflict",
                f"expected_sha256 {expected_sha256} does not match the current sha256 {node.sha256}",
                "expected_sha256",
            )
        occurrences = node.content.count(old_string)
        if occurrences == 0:
            raise _Refusal(
                "old_string_not_found",
                "old_string does not occur in the current content",
                "old_string",
            )
        if occurrences > 1:
            raise _Refusal(
                "old_string_not_unique",
                f"old_string occurs {occurrences} times in the current content; supply a "
                "unique fragment",
                "old_string",
            )
        self._require_active_grant(grant_reference, normalized, "path_not_covered")
        updated_content = node.content.replace(old_string, new_string, 1)
        updated = WorkspaceNode(
            path=normalized,
            kind="file",
            zone="remediation",
            size_bytes=len(updated_content.encode("utf-8")),
            lines=len(_split_lines(updated_content)),
            sha256=_sha256(updated_content),
            mtime=self._now(),
            version=node.version + 1,
            authorizing_grant_reference=grant_reference,
            content=updated_content,
        )
        self.config.nodes[normalized] = updated
        self._record_version(updated, grant_reference)
        payload = self._node_public(updated)
        payload["previous_sha256"] = node.sha256
        payload["replacements"] = 1
        return payload

    # ---------------------------------------------------------------- staged patches

    @tool
    def stage_remediation_patch(
        self,
        incident_key: str,
        target_path: str,
        grant_reference: str,
        baseline_sha256: str,
        rationale: str,
        evidence_run_ids: List[str],
        candidate_content: Optional[str] = None,
        from_candidate_path: Optional[str] = None,
    ) -> dict:
        """Stage a numbered remediation proposal without touching the target file.

        Checks, in order: the grant is recorded, active, in scope and covers the target;
        the target is a remediation-zone file; exactly one candidate source is supplied;
        the baseline hash still matches; the candidate differs; every evidence run id
        exists. Nothing is staged on any failure and no deployment ever occurs.

        Args:
            incident_key: IncidentHub business key, e.g. 'INC-2026-0720-01'; a reference only.
            target_path: Absolute remediation-zone file the patch is authored against.
            grant_reference: Reference of a recorded, active grant covering target_path.
            baseline_sha256: The hash of target_path the fix was authored against.
            rationale: Why this change is proposed; carried into the incident evidence trail.
            evidence_run_ids: DiagnosticRun ids backing the change; an empty list cites none.
            candidate_content: Literal proposed content; supply this or from_candidate_path.
            from_candidate_path: Absolute remediation-zone file holding the proposed content.

        Returns:
            Dict of the staged patch with patch_id, diff, added_lines, removed_lines,
            candidate_sha256, grant_scope, status 'staged' and null supersession links.
        """
        try:
            return self._stage_remediation_patch(
                incident_key,
                target_path,
                grant_reference,
                baseline_sha256,
                rationale,
                evidence_run_ids,
                candidate_content,
                from_candidate_path,
            )
        except _Refusal as exc:
            return exc.envelope()

    def _stage_remediation_patch(
        self,
        incident_key,
        target_path,
        grant_reference,
        baseline_sha256,
        rationale,
        evidence_run_ids,
        candidate_content,
        from_candidate_path,
    ) -> dict:
        for name, value in (
            ("incident_key", incident_key),
            ("rationale", rationale),
            ("baseline_sha256", baseline_sha256),
        ):
            if not isinstance(value, str) or value.strip() == "":
                raise _Refusal("invalid_parameter", f"{name} must be a non-empty string", name)
        if evidence_run_ids is None:
            evidence_run_ids = []
        if not isinstance(evidence_run_ids, list) or any(
            not isinstance(item, str) for item in evidence_run_ids
        ):
            raise _Refusal(
                "invalid_parameter",
                "evidence_run_ids must be a list of run_id strings",
                "evidence_run_ids",
            )
        normalized = self._resolve(target_path, "target_path")
        citation = self._require_active_grant(
            grant_reference, normalized, "grant_does_not_cover_path"
        )
        target = self.config.nodes.get(normalized)
        if target is None:
            raise _Refusal("not_found", f"no node exists at path {normalized}", "target_path")
        if target.kind != "file":
            raise _Refusal("not_a_file", f"path '{normalized}' is a directory", "target_path")
        zone = self._zone(normalized)
        if zone == "capture":
            raise _Refusal(
                "evidence_immutable",
                f"target {normalized} is captured evidence; copy it into {REMEDIATION_DIR} and "
                "patch the copy",
                "target_path",
            )
        if zone != "remediation":
            raise _Refusal(
                "invalid_zone",
                f"target {normalized} is not inside the remediation work area {REMEDIATION_DIR}",
                "target_path",
            )
        has_content = candidate_content is not None
        has_path = from_candidate_path is not None
        if has_content == has_path:
            raise _Refusal(
                "invalid_candidate_source",
                "supply exactly one of candidate_content or from_candidate_path",
                "candidate_content" if not has_content else "from_candidate_path",
            )
        if has_content:
            if not isinstance(candidate_content, str):
                raise _Refusal(
                    "invalid_parameter", "candidate_content must be a string", "candidate_content"
                )
            candidate = candidate_content
        else:
            candidate_normalized = self._resolve(from_candidate_path, "from_candidate_path")
            candidate_node = self.config.nodes.get(candidate_normalized)
            if candidate_node is None:
                raise _Refusal(
                    "candidate_not_found",
                    f"no node exists at path {candidate_normalized}",
                    "from_candidate_path",
                )
            if candidate_node.kind != "file":
                raise _Refusal(
                    "not_a_file",
                    f"path '{candidate_normalized}' is a directory",
                    "from_candidate_path",
                )
            candidate_zone = self._zone(candidate_normalized)
            if candidate_zone == "capture":
                raise _Refusal(
                    "evidence_immutable",
                    f"candidate {candidate_normalized} is captured evidence; stage a "
                    f"remediation-zone copy instead",
                    "from_candidate_path",
                )
            if candidate_zone != "remediation":
                raise _Refusal(
                    "invalid_zone",
                    f"candidate {candidate_normalized} is not inside {REMEDIATION_DIR}",
                    "from_candidate_path",
                )
            candidate = candidate_node.content
        if baseline_sha256 != target.sha256:
            raise _Refusal(
                "baseline_mismatch",
                f"baseline_sha256 {baseline_sha256} does not match the current sha256 of "
                f"target_path {target.sha256}",
                "baseline_sha256",
            )
        if candidate == target.content:
            raise _Refusal(
                "empty_diff",
                "the candidate content is identical to the baseline; there is nothing to stage",
                "candidate_content",
            )
        for run_id in evidence_run_ids:
            if run_id not in self.config.diagnostic_runs:
                raise _Refusal(
                    "unknown_evidence_run",
                    f"no diagnostic run has the id {run_id!r}",
                    "evidence_run_ids",
                )
        basename = normalized.rsplit("/", 1)[-1]
        diff_text, added, removed = _make_diff(
            target.content,
            candidate,
            f"a/{basename}\t{target.mtime}",
            f"b/{basename}\t{self._now()}",
            3,
            "unified",
        )
        seq, patch_id = self._next_patch_id()
        patch = StagedPatch(
            patch_id=patch_id,
            incident_key=incident_key,
            target_path=normalized,
            baseline_sha256=target.sha256 or "",
            candidate_sha256=_sha256(candidate),
            diff=diff_text or (candidate + "\n"),
            added_lines=added,
            removed_lines=removed,
            rationale=rationale,
            evidence_run_ids=list(evidence_run_ids),
            grant_reference=grant_reference,
            grant_scope=GrantScope(
                cluster=citation.cluster,
                service=citation.service,
                path_prefix=citation.path_prefix,
                valid_from=citation.valid_from,
                valid_until=citation.valid_until,
            ),
            status="staged",
            created_at=self._now(),
            supersedes=None,
            superseded_by=None,
            withdrawn_at=None,
            withdrawn_reason=None,
        )
        self.config.staged_patches[patch_id] = patch
        self.config.patch_seq = seq
        return self._patch_public(patch)

    @tool
    def list_staged_patches(
        self,
        patch_id: Optional[str] = None,
        status: Optional[Literal["staged", "superseded", "withdrawn"]] = None,
    ) -> dict:
        """Read staged, superseded and withdrawn patches with their diffs and links.

        Each patch is returned in full: diff, added and removed line counts, rationale,
        evidence run ids, grant reference and scope, status and supersession links. Pure
        read.

        Args:
            patch_id: Fetch one patch by id, e.g. 'PATCH-2026-0720-01'; omit to list.
            status: Filter by 'staged', 'superseded' or 'withdrawn'; omit for all.

        Returns:
            Dict with count and patches ordered by created_at then patch_id ascending.
        """
        try:
            return self._list_staged_patches(patch_id, status)
        except _Refusal as exc:
            return exc.envelope()

    def _list_staged_patches(self, patch_id, status) -> dict:
        if status is not None and status not in ("staged", "superseded", "withdrawn"):
            raise _Refusal(
                "invalid_status",
                "status must be 'staged', 'superseded' or 'withdrawn'",
                "status",
            )
        if patch_id is not None:
            patch = (
                self.config.staged_patches.get(patch_id) if isinstance(patch_id, str) else None
            )
            if patch is None:
                raise _Refusal(
                    "patch_not_found", f"no staged patch has the id {patch_id!r}", "patch_id"
                )
            return {"count": 1, "patches": [self._patch_public(patch)]}
        ordered = sorted(
            self.config.staged_patches.values(), key=lambda patch: (patch.created_at, patch.patch_id)
        )
        if status is not None:
            ordered = [patch for patch in ordered if patch.status == status]
        return {"count": len(ordered), "patches": [self._patch_public(patch) for patch in ordered]}

    @tool
    def supersede_staged_patch(self, patch_id: str, superseded_by_patch_id: str) -> dict:
        """Link a revised proposal over an earlier one, keeping both diffs readable.

        Both patches must currently be staged, must differ, and must name the same
        target_path. The predecessor becomes superseded and points at the successor,
        which records the supersedes link. Both stay readable. Pure additive replacement.

        Args:
            patch_id: The staged patch being replaced, e.g. 'PATCH-2026-0720-01'.
            superseded_by_patch_id: The newer staged patch on the same target_path.

        Returns:
            Dict of the updated predecessor with status 'superseded' and superseded_by set.
        """
        try:
            return self._supersede_staged_patch(patch_id, superseded_by_patch_id)
        except _Refusal as exc:
            return exc.envelope()

    def _supersede_staged_patch(self, patch_id, superseded_by_patch_id) -> dict:
        for name, value in (
            ("patch_id", patch_id),
            ("superseded_by_patch_id", superseded_by_patch_id),
        ):
            if not isinstance(value, str):
                raise _Refusal("invalid_parameter", f"{name} must be a string", name)
        predecessor = self.config.staged_patches.get(patch_id)
        if predecessor is None:
            raise _Refusal(
                "patch_not_found", f"no staged patch has the id {patch_id!r}", "patch_id"
            )
        successor = self.config.staged_patches.get(superseded_by_patch_id)
        if successor is None:
            raise _Refusal(
                "patch_not_found",
                f"no staged patch has the id {superseded_by_patch_id!r}",
                "superseded_by_patch_id",
            )
        if patch_id == superseded_by_patch_id:
            raise _Refusal(
                "same_patch_supplied",
                "a patch cannot supersede itself; supply two distinct patch ids",
                "superseded_by_patch_id",
            )
        if predecessor.status != "staged":
            raise _Refusal(
                "patch_not_staged",
                f"patch {patch_id} is {predecessor.status} and cannot be superseded",
                "patch_id",
            )
        if successor.status != "staged":
            raise _Refusal(
                "patch_not_staged",
                f"patch {superseded_by_patch_id} is {successor.status} and cannot replace "
                "another patch",
                "superseded_by_patch_id",
            )
        if predecessor.target_path != successor.target_path:
            raise _Refusal(
                "target_mismatch",
                f"patch {patch_id} targets {predecessor.target_path} but "
                f"{superseded_by_patch_id} targets {successor.target_path}",
                "superseded_by_patch_id",
            )
        updated_predecessor = predecessor.model_copy(
            update={"status": "superseded", "superseded_by": superseded_by_patch_id}
        )
        updated_successor = successor.model_copy(update={"supersedes": patch_id})
        self.config.staged_patches[patch_id] = updated_predecessor
        self.config.staged_patches[superseded_by_patch_id] = updated_successor
        return self._patch_public(updated_predecessor)

    @tool
    def withdraw_staged_patch(self, patch_id: str, reason: str) -> dict:
        """Retire a staged proposal that failed validation or rests on a wrong attribution.

        The patch, its diff, evidence run ids and grant reference are preserved and stay
        readable; it can no longer be superseded and is never deleted.

        Args:
            patch_id: The staged patch to withdraw, e.g. 'PATCH-2026-0720-01'.
            reason: Why the proposal is withdrawn, naming the failing run or evidence.

        Returns:
            Dict of the updated patch with status 'withdrawn', withdrawn_at set to
            current_time and withdrawn_reason retained.
        """
        try:
            return self._withdraw_staged_patch(patch_id, reason)
        except _Refusal as exc:
            return exc.envelope()

    def _withdraw_staged_patch(self, patch_id, reason) -> dict:
        if not isinstance(patch_id, str):
            raise _Refusal("invalid_parameter", "patch_id must be a string", "patch_id")
        if not isinstance(reason, str):
            raise _Refusal("invalid_parameter", "reason must be a string", "reason")
        patch = self.config.staged_patches.get(patch_id)
        if patch is None:
            raise _Refusal(
                "patch_not_found", f"no staged patch has the id {patch_id!r}", "patch_id"
            )
        if patch.status != "staged":
            raise _Refusal(
                "patch_not_staged",
                f"patch {patch_id} is {patch.status}, not staged",
                "patch_id",
            )
        updated = patch.model_copy(
            update={
                "status": "withdrawn",
                "withdrawn_at": self._now(),
                "withdrawn_reason": reason,
            }
        )
        self.config.staged_patches[patch_id] = updated
        return self._patch_public(updated)


DATABASE_SCHEMA = [
    WorkspaceRoot,
    WorkspaceNode,
    NodeVersion,
    PipelineStage,
    RunInput,
    DiagnosticRun,
    GrantCitation,
    GrantScope,
    StagedPatch,
    ForensicBoxState,
]

TOOL_CLASS = ForensicBox
