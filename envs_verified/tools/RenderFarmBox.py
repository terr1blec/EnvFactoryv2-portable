"""RenderFarmBox: the pipeline TD's virtual post-production filesystem console.

Virtual post tree rooted at /post/2026-08-10/PROD-2026-NOCTURNE for feature
PROD-2026-NOCTURNE (Nocturne Harbor), Reel 4. Deterministic, single operator.
"""

import difflib
import json
import math
import re
from decimal import Decimal, InvalidOperation
from typing import Dict, List, Literal, Optional, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool


POST_ROOT = "/post/2026-08-10/PROD-2026-NOCTURNE"
REEL_ID = "REEL-04"
CUT_V1 = "CUT-R04-V1"
CUT_V2 = "CUT-R04-V2"
FRAME_RATE = 24.0
TARGET_LUFS = -24.0
TOLERANCE_LU = 1.0
MEASURED_LUFS = -21.4
LICENSE_REF = "SYNC-LIC-2026-091"
CUE_ID = "CUE-MUS-774"
EU_RIDER = "RDR-EU-19"
PASS_FIRST = 1001
PASS_LAST = 2024
CORRUPT_FIRST = 1042
CORRUPT_LAST = 1049
CORRUPT_NODE = "RNODE-07"
KNOWN_NODES = ("RNODE-01", "RNODE-04", "RNODE-07")
TERRITORIES = ("NorthAmerica", "EU")
SCOPE_STATUSES = ("ACTIVE", "AMENDED", "REVOKED", "ON_HOLD")
PIPELINE_OPS = ("grep", "wc", "head", "tail", "sort", "uniq", "frame_gap_check")
MAX_FILE_BYTES = 2 * 1024 * 1024
MAX_OUTPUT_LINES = 500

MANIFEST_REL = "renders/reel04/frame_manifest.csv"
CONFIG_REL = "config/loudness_reel04.json"
LOG_REL = "logs/render_reel04.log"
REQUEUE_LOG_REL = "logs/render_reel04.requeue.log"
EDL_V1_REL = "edl/EDL-R04-V1.edl"
EDL_V2_REL = "edl/EDL-R04-V2.edl"
CUE_SHEET_REL = "cue_sheets/cue_mus_774.csv"
NOTE_REL = "notes/pipeline_td_day19.txt"

IMMUTABLE_RELS = (EDL_V1_REL, EDL_V2_REL, CUE_SHEET_REL, MANIFEST_REL, LOG_REL, REQUEUE_LOG_REL)


# --------------------------------------------------------------------------- #
# small pure helpers
# --------------------------------------------------------------------------- #
def _err(code: str, message: str, field: Optional[str] = None) -> dict:
    payload: Dict[str, object] = {"code": code, "message": message}
    if field is not None:
        payload["field"] = field
    return {"error": payload}


def _is_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_number(value: object) -> bool:
    if isinstance(value, bool):
        return False
    if isinstance(value, int):
        return True
    return isinstance(value, float) and math.isfinite(value)


def _fmt_tc(frames: int) -> str:
    """Non-drop SMPTE timecode at 24 fps from a frame count."""
    frames = int(frames)
    ff = frames % 24
    total_s = frames // 24
    ss = total_s % 60
    mm = (total_s // 60) % 60
    hh = (total_s // 3600) % 24
    return "{:02d}:{:02d}:{:02d}:{:02d}".format(hh, mm, ss, ff)


def _md5_for(frame_number: int) -> str:
    values = [(frame_number * 2654435761 + k * 40503 + 7) & 0xFFFFFFFF for k in range(4)]
    return "".join("{:08x}".format(v) for v in values)


def _node_for_frame(frame_number: int) -> str:
    if CORRUPT_FIRST <= frame_number <= CORRUPT_LAST:
        return CORRUPT_NODE
    if frame_number <= 1500:
        return "RNODE-01"
    return "RNODE-04"


def _status_for_frame(frame_number: int) -> str:
    if CORRUPT_FIRST <= frame_number <= CORRUPT_LAST:
        return "CORRUPT"
    return "COMPLETE"


def _parent_of(path: str) -> str:
    if path == POST_ROOT:
        return ""
    idx = path.rfind("/")
    return path[:idx] if idx > 0 else "/"


def _basename(path: str) -> str:
    idx = path.rfind("/")
    return path[idx + 1:] if idx >= 0 else path


def _split_lines(text: str) -> List[str]:
    if text == "":
        return []
    lines = text.split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    return lines


def _glob_to_regex(pattern: str) -> str:
    parts: List[str] = []
    for ch in pattern:
        if ch == "*":
            parts.append("[^/]*")
        elif ch == "?":
            parts.append("[^/]")
        else:
            parts.append(re.escape(ch))
    return "".join(parts)


def _glob_match(text: str, pattern: str) -> bool:
    return re.fullmatch(_glob_to_regex(pattern), text) is not None


def _log_ts(seconds_from_start: int) -> str:
    total = 5 * 3600 + int(seconds_from_start)
    return "2026-08-10T{:02d}:{:02d}:{:02d}Z".format((total // 3600) % 24, (total // 60) % 60, total % 60)


def _edl_row(num: int, reel: str, track: str, src_in: str, src_out: str, rec_in: str, rec_out: str) -> str:
    return "{:03d}  {}  {}  C        {} {} {} {}".format(num, reel, track, src_in, src_out, rec_in, rec_out)


def _edl_text(with_cue: bool) -> str:
    lines: List[str] = [
        "TITLE: NOCTURNE HARBOR - REEL 04",
        "FCM: NON-DROP FRAME",
        "",
    ]
    reels = ["NOCT_A", "NOCT_B", "NOCT_C"]
    src = {"NOCT_A": 86400, "NOCT_B": 172800, "NOCT_C": 259200}
    dur_cycle = [168, 144, 156, 132, 180, 150, 160]
    durations = [dur_cycle[i % 7] for i in range(37)]
    durations[-1] += 5760 - sum(durations)
    rec = 0
    for i, dur in enumerate(durations):
        reel = reels[i % 3]
        lines.append(_edl_row(i + 1, reel, "V", _fmt_tc(src[reel]), _fmt_tc(src[reel] + dur), _fmt_tc(rec), _fmt_tc(rec + dur)))
        src[reel] += dur
        rec += dur
    lines.append(_edl_row(38, "NOCT_A", "V", "01:00:00:00", "01:00:12:00", "00:04:00:00", "00:04:12:00"))
    if with_cue:
        lines.append(_edl_row(39, "CUE774", "A", "00:00:00:00", "00:00:45:00", "00:04:12:00", "00:04:57:00"))
        lines.append(_edl_row(39, "CUE774", "A2", "00:00:00:00", "00:00:45:00", "00:04:12:00", "00:04:57:00"))
    lines.append(_edl_row(39, "NOCT_D", "V", "04:00:00:00", "04:00:45:00", "00:04:12:00", "00:04:57:00"))
    lines.append(_edl_row(40, "NOCT_A", "V", "01:00:57:00", "01:01:20:00", "00:04:57:00", "00:05:20:00"))
    lines.append(_edl_row(41, "NOCT_C", "V", "03:04:00:00", "03:04:23:00", "00:05:20:00", "00:05:43:00"))
    return "\n".join(lines) + "\n"


def _cue_sheet_text() -> str:
    return (
        "cue_id,license_ref,record_in,record_out,cue_frames,cue_seconds,frame_rate,fee_usd,territories,uses,rider_required\n"
        "CUE-MUS-774,SYNC-LIC-2026-091,00:04:12:00,00:04:57:00,1080,45.0,24.0,18500.00,"
        "NorthAmerica,theatrical|streaming,RDR-EU-19\n"
    )


def _note_text() -> str:
    return (
        "PIPELINE TD DAY 19 NOTES - REEL-04 / CUT-R04-V2\n"
        "Post root: /post/2026-08-10/PROD-2026-NOCTURNE\n"
        "Status: awaiting render log review\n"
        "Loudness measured on the dialogue stem: -21.4 LUFS (FrameProbe reading; re-key before applying trim)\n"
        "Render pass frames 1001-2024; EXR pass frame numbers are not reel record timecode.\n"
        "Do not edit EDL evidence in place; a revised cut arrives as a new EDL file.\n"
        "Escalation: SUP-POST-08\n"
    )


def _log_text() -> str:
    lines: List[str] = []
    lines.append(
        _log_ts(0)
        + " JOB PASS REEL-04 CUT-R04-V2 FRAMES 1001-2024 NODES RNODE-01 RNODE-04 RNODE-07 START"
    )
    for n in range(PASS_FIRST, CORRUPT_FIRST):
        lines.append(
            _log_ts(1 + (n - PASS_FIRST))
            + " {} FRAME {} COMPLETE exr_ok md5 {}".format(_node_for_frame(n), n, _md5_for(n))
        )
    k = 0
    while len(lines) < 96:
        node = "RNODE-01" if k % 2 == 0 else "RNODE-04"
        lines.append(_log_ts(100 + k) + " {} HEARTBEAT queue_depth {} pass 1001-2024".format(node, 1 + (k % 5)))
        k += 1
    for n in range(CORRUPT_FIRST, CORRUPT_LAST + 1):
        lines.append(
            _log_ts(400 + (n - CORRUPT_FIRST))
            + " {} FRAME {} CORRUPT exr_read_failed".format(CORRUPT_NODE, n)
        )
    post = [
        _log_ts(420) + " JOB PASS REEL-04 CUT-R04-V2 STATUS PAUSED CORRUPT_FRAMES 8",
        _log_ts(421) + " VALIDATE PASS 1001-2024 COMPLETE 1016 CORRUPT 8 MISSING_RANGES [[1042,1049]]",
        _log_ts(422) + " NOTIFY SUP-POST-08 corrupt_range 1042-1049 node " + CORRUPT_NODE,
        _log_ts(423) + " EXR_VERIFY NOCT_HBR_R04_1042.exr read_failed bytes_truncated",
        _log_ts(424) + " EXR_VERIFY NOCT_HBR_R04_1043.exr read_failed bytes_truncated",
        _log_ts(425) + " EXR_VERIFY NOCT_HBR_R04_1044.exr read_failed bytes_truncated",
        _log_ts(426) + " EXR_VERIFY NOCT_HBR_R04_1045.exr read_failed bytes_truncated",
        _log_ts(427) + " EXR_VERIFY NOCT_HBR_R04_1046.exr read_failed bytes_truncated",
        _log_ts(428) + " EXR_VERIFY NOCT_HBR_R04_1047.exr read_failed bytes_truncated",
        _log_ts(429) + " EXR_VERIFY NOCT_HBR_R04_1048.exr read_failed bytes_truncated",
        _log_ts(430) + " EXR_VERIFY NOCT_HBR_R04_1049.exr read_failed bytes_truncated",
        _log_ts(431) + " RETRY_POLICY RNODE-07 frame_retry 2 max_attempts 3 not_started",
        _log_ts(432) + " QC_HOLD REEL-04 awaiting pipeline TD requeue and loudness trim",
    ]
    m = 0
    while len(lines) < 128:
        if m < len(post):
            lines.append(post[m])
        else:
            lines.append(_log_ts(500 + m) + " DISPATCH RNODE-01 verify pass 1001-2024 chunk {} ok".format(m % 4))
        m += 1
    return "\n".join(lines) + "\n"


# --------------------------------------------------------------------------- #
# Pydantic v2 state models
# --------------------------------------------------------------------------- #
class PostFile(BaseModel):
    path: str = Field(description="Absolute POSIX path under the post root.")
    entry_type: Literal["file", "directory"] = Field(description="file or directory")
    size_bytes: int = Field(default=0, ge=0, description="UTF-8 byte size for files, 0 for directories.")
    modified_at: str = Field(description="ISO date-time; fixture instants or the environment current_time.")
    read_only: bool = Field(default=False, description="True for immutable evidence, generated logs and DCP package files.")
    content: str = Field(default="", description="UTF-8 text body; empty for directories.")


class RenderFrame(BaseModel):
    frame_number: int = Field(ge=1001, le=2024, description="EXR render-pass frame index.")
    file: str = Field(description="EXR filename for the frame.")
    node_id: Literal["RNODE-01", "RNODE-04", "RNODE-07"] = Field(description="Render node that produced the frame.")
    status: Literal["COMPLETE", "CORRUPT", "QUEUED"] = Field(description="Frame state; QUEUED is terminal here.")
    md5: str = Field(description="Fixed literal integrity hash recorded in the manifest.")
    manifest_path: str = Field(description="Absolute path of the manifest CSV holding the row.")


class LoudnessConfig(BaseModel):
    reel_id: str = Field(default=REEL_ID)
    cut_id: str = Field(default=CUT_V2)
    target_lufs: float = Field(default=TARGET_LUFS)
    tolerance_lu: float = Field(default=TOLERANCE_LU, ge=0)
    measured_lufs: float = Field(default=MEASURED_LUFS)
    applied_gain_db: Optional[float] = Field(default=None)
    predicted_lufs: Optional[float] = Field(default=None)
    source_qc_report_ref: Optional[str] = Field(default=None)
    revision: int = Field(default=1, ge=1)
    config_path: str = Field(default=POST_ROOT + "/" + CONFIG_REL)


class RequeuedRange(BaseModel):
    first_frame: int = Field(ge=1001, le=2024)
    last_frame: int = Field(ge=1001, le=2024)
    frame_count: int = Field(ge=1)
    node_id: Literal["RNODE-01", "RNODE-04", "RNODE-07"]
    reason: str
    requeued_at: str


class LoudnessTrim(BaseModel):
    gain_db: float
    measured_lufs: float
    predicted_lufs: float
    config_revision: int = Field(ge=1)
    source_qc_report_ref: str


class RenderStatus(BaseModel):
    reel_id: str
    cut_id: str
    version: int = Field(ge=1)
    requeued_ranges: List[RequeuedRange] = Field(default_factory=list)
    loudness_trim: Optional[LoudnessTrim] = None
    issued_at: str
    compliance_declared: bool = Field(default=False)


class CertificateScope(BaseModel):
    cut_id: str
    covered_territories: List[Literal["NorthAmerica", "EU"]]
    status: Literal["ACTIVE", "AMENDED", "REVOKED", "ON_HOLD"]
    rider_ref: Optional[str] = None


class DcpStagingJob(BaseModel):
    job_id: str
    reel_id: str
    cut_id: str
    territory: Literal["NorthAmerica", "EU"]
    package_name: str
    clearance_certificate_ref: str
    certificate_scope: CertificateScope
    license_ref: str
    patched_frames: str
    loudness_trim_applied: bool
    loudness_gain_db: float
    status: Literal["STAGED"]
    created_at: str
    output_dir: str


# --------------------------------------------------------------------------- #
# seed builders (deterministic; the opening world at 2026-08-10T16:00:00+00:00)
# --------------------------------------------------------------------------- #
def _manifest_text_from_rows(rows: List[dict]) -> str:
    ordered = sorted(rows, key=lambda r: int(r["frame_number"]))
    lines = ["frame_number,file,node_id,status,md5"]
    for row in ordered:
        lines.append(
            "{},{},{},{},{}".format(
                row["frame_number"], row["file"], row["node_id"], row["status"], row["md5"]
            )
        )
    return "\n".join(lines) + "\n"


def _manifest_text(frames: Dict[str, RenderFrame]) -> str:
    return _manifest_text_from_rows([frame.model_dump() for frame in frames.values()])


def _loudness_text(cfg: LoudnessConfig) -> str:
    payload = {
        "reel_id": cfg.reel_id,
        "cut_id": cfg.cut_id,
        "target_lufs": cfg.target_lufs,
        "tolerance_lu": cfg.tolerance_lu,
        "measured_lufs": cfg.measured_lufs,
        "applied_gain_db": cfg.applied_gain_db,
        "predicted_lufs": cfg.predicted_lufs,
        "source_qc_report_ref": cfg.source_qc_report_ref,
        "revision": cfg.revision,
    }
    return json.dumps(payload, indent=2) + "\n"


def _seed_frames() -> Dict[str, RenderFrame]:
    manifest_path = POST_ROOT + "/" + MANIFEST_REL
    frames: Dict[str, RenderFrame] = {}
    for n in range(PASS_FIRST, PASS_LAST + 1):
        frames[str(n)] = RenderFrame(
            frame_number=n,
            file="NOCT_HBR_R04_{}.exr".format(n),
            node_id=_node_for_frame(n),
            status=_status_for_frame(n),
            md5=_md5_for(n),
            manifest_path=manifest_path,
        )
    return frames


def _seed_files() -> Dict[str, PostFile]:
    cfg = LoudnessConfig()
    files: Dict[str, PostFile] = {}

    def add(rel: str, entry_type: str, content: str, modified_at: str, read_only: bool) -> None:
        path = POST_ROOT if rel == "" else POST_ROOT + "/" + rel
        size = len(content.encode("utf-8")) if entry_type == "file" else 0
        files[path] = PostFile(
            path=path,
            entry_type=entry_type,
            size_bytes=size,
            modified_at=modified_at,
            read_only=read_only,
            content=content if entry_type == "file" else "",
        )

    add("", "directory", "", "2026-08-10T08:00:00Z", False)
    add("edl", "directory", "", "2026-08-10T08:00:00Z", False)
    add(EDL_V1_REL, "file", _edl_text(False), "2026-08-10T09:30:00Z", True)
    add(EDL_V2_REL, "file", _edl_text(True), "2026-08-10T12:15:00Z", True)
    add("cue_sheets", "directory", "", "2026-08-10T08:00:00Z", False)
    add(CUE_SHEET_REL, "file", _cue_sheet_text(), "2026-08-10T11:40:00Z", True)
    add("renders", "directory", "", "2026-08-10T08:00:00Z", False)
    add("renders/reel04", "directory", "", "2026-08-10T08:05:00Z", False)
    add(MANIFEST_REL, "file", _manifest_text(_seed_frames()), "2026-08-10T13:20:00Z", True)
    add("config", "directory", "", "2026-08-10T08:00:00Z", False)
    add(CONFIG_REL, "file", _loudness_text(cfg), "2026-08-10T13:45:00Z", True)
    add("logs", "directory", "", "2026-08-10T08:00:00Z", False)
    add(LOG_REL, "file", _log_text(), "2026-08-10T14:41:12Z", True)
    add("dcp", "directory", "", "2026-08-10T08:00:00Z", False)
    add("notes", "directory", "", "2026-08-10T08:10:00Z", False)
    add(NOTE_REL, "file", _note_text(), "2026-08-10T14:05:00Z", False)
    return files


class RenderFarmBoxState(BaseModel):
    current_time: str = Field(default="2026-08-10T16:00:00+00:00", description="Environment clock, ISO-8601 UTC.")
    files: Dict[str, PostFile] = Field(default_factory=_seed_files, description="Virtual post tree keyed by absolute path.")
    frames: Dict[str, RenderFrame] = Field(default_factory=_seed_frames, description="EXR pass frames keyed by frame number.")
    loudness_config: LoudnessConfig = Field(default_factory=LoudnessConfig, description="Current Reel 4 loudness config revision.")
    render_statuses: Dict[str, RenderStatus] = Field(default_factory=dict, description="Issued RenderStatus versions keyed by reel|cut|vN.")
    dcp_jobs: Dict[str, DcpStagingJob] = Field(default_factory=dict, description="Staged DCP jobs keyed by job_id.")
    dcp_seq: int = Field(default=0, ge=0, description="DCP job id counter.")


# --------------------------------------------------------------------------- #
# authoring policy
# --------------------------------------------------------------------------- #
AUTHORING_POLICY = {
    "seed": ["/files", "/frames", "/loudness_config"],
    "advance": [],
    "protected": ["/current_time"],
    "collections": {
        "/files": {"key": "path"},
        "/frames": {"key": "frame_number"},
        "/dcp_jobs": {"key": "job_id", "counter": "/dcp_seq"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Validate domain invariants a Seed or Advance edit could break."""
    before_files = before.get("files") or {}
    after_files = after.get("files") or {}

    for path, row in after_files.items():
        if row.get("path") != path:
            raise ValueError("file row keyed {!r} declares path {!r}; the key must equal the path".format(path, row.get("path")))
        content = row.get("content") or ""
        if row.get("entry_type") == "file":
            expected = len(content.encode("utf-8"))
            if row.get("size_bytes") != expected:
                raise ValueError(
                    "file {} declares size_bytes {} but its content is {} UTF-8 bytes".format(path, row.get("size_bytes"), expected)
                )
        else:
            if row.get("size_bytes") not in (0, None):
                raise ValueError("directory {} must declare size_bytes 0, got {}".format(path, row.get("size_bytes")))
            if content:
                raise ValueError("directory {} must not carry file content".format(path))

    for rel in (EDL_V1_REL, EDL_V2_REL, CUE_SHEET_REL, LOG_REL):
        path = POST_ROOT + "/" + rel
        if path in before_files and path in after_files:
            if (after_files[path].get("content") or "") != (before_files[path].get("content") or ""):
                raise ValueError(
                    "immutable evidence {} is fixed by the opening facts and cannot be rewritten in {}".format(rel, mode)
                )

    after_frames = after.get("frames") or {}
    manifest_path = POST_ROOT + "/" + MANIFEST_REL
    if after_frames and manifest_path in after_files:
        for key, row in after_frames.items():
            if str(row.get("frame_number")) != key:
                raise ValueError("frame row keyed {!r} declares frame_number {!r}; the key must equal the frame number".format(key, row.get("frame_number")))
        expected_manifest = _manifest_text_from_rows(list(after_frames.values()))
        if (after_files[manifest_path].get("content") or "") != expected_manifest:
            raise ValueError(
                "renders/reel04/frame_manifest.csv rows must match the frames collection statuses exactly; "
                "author the manifest from the same statuses (for example frame 1042 status {!r})".format(
                    (after_frames.get("1042") or {}).get("status")
                )
            )

    cfg = after.get("loudness_config") or {}
    gain = cfg.get("applied_gain_db")
    if gain is not None:
        predicted = cfg.get("predicted_lufs")
        if predicted is None:
            raise ValueError("loudness_config.predicted_lufs is required once applied_gain_db is set")
        try:
            consistent = Decimal(str(cfg.get("measured_lufs"))) + Decimal(str(gain)) == Decimal(str(predicted))
        except (InvalidOperation, TypeError, ValueError):
            consistent = False
        if not consistent:
            raise ValueError(
                "loudness_config.predicted_lufs must equal measured_lufs + applied_gain_db ({} + {}), got {}".format(
                    cfg.get("measured_lufs"), gain, predicted
                )
            )
        if not cfg.get("source_qc_report_ref"):
            raise ValueError("loudness_config.source_qc_report_ref is required once applied_gain_db is set")
        low = Decimal(str(cfg.get("target_lufs"))) - Decimal(str(cfg.get("tolerance_lu")))
        high = Decimal(str(cfg.get("target_lufs"))) + Decimal(str(cfg.get("tolerance_lu")))
        if not (low <= Decimal(str(predicted)) <= high):
            raise ValueError(
                "loudness_config.predicted_lufs {} is outside the inclusive band {} to {}".format(predicted, low, high)
            )

    by_key: Dict[str, List[dict]] = {}
    for status in (after.get("render_statuses") or {}).values():
        if status.get("compliance_declared") is not False:
            raise ValueError(
                "render_status version {} for {}/{} must declare compliance_declared false; FrameProbe owns loudness compliance".format(
                    status.get("version"), status.get("reel_id"), status.get("cut_id")
                )
            )
        key = "{}|{}".format(status.get("reel_id"), status.get("cut_id"))
        by_key.setdefault(key, []).append(status)
    for key, versions in by_key.items():
        versions.sort(key=lambda s: int(s.get("version", 0)))
        seen: List[int] = []
        carried: List[tuple] = []
        for status in versions:
            version = int(status.get("version", 0))
            if version in seen:
                raise ValueError("render_status {} has duplicate version {}".format(key, version))
            seen.append(version)
            if seen != list(range(1, len(seen) + 1)):
                raise ValueError("render_status {} versions must start at 1 and increase by one, got {}".format(key, seen))
            ranges = [(r.get("first_frame"), r.get("last_frame")) for r in (status.get("requeued_ranges") or [])]
            if ranges[: len(carried)] != carried:
                raise ValueError(
                    "render_status {} v{} must carry forward every earlier requeued range in order, expected {} got {}".format(
                        key, version, carried, ranges
                    )
                )
            carried = ranges

    seen_jobs: Dict[tuple, str] = {}
    for job_id, job in (after.get("dcp_jobs") or {}).items():
        if job.get("job_id") != job_id:
            raise ValueError("dcp job keyed {!r} declares job_id {!r}".format(job_id, job.get("job_id")))
        key = (job.get("cut_id"), job.get("territory"))
        if key in seen_jobs:
            raise ValueError(
                "one DCP staging job per cut and territory: {} and {} both stage {}/{}".format(
                    seen_jobs[key], job_id, key[0], key[1]
                )
            )
        seen_jobs[key] = job_id
        if not str(job.get("output_dir", "")).startswith(POST_ROOT + "/dcp/"):
            raise ValueError("dcp job {} output_dir must live under {}/dcp/".format(job_id, POST_ROOT))


# --------------------------------------------------------------------------- #
# environment
# --------------------------------------------------------------------------- #
class RenderFarmBox:
    """Pipeline TD console over the PROD-2026-NOCTURNE post tree."""

    def __init__(self, config: dict):
        self.config = RenderFarmBoxState(**config)

    # -- helpers ---------------------------------------------------------- #
    def _rel(self, path: str) -> str:
        if path == POST_ROOT:
            return ""
        return path[len(POST_ROOT) + 1:]

    def _abs(self, rel: str) -> str:
        return POST_ROOT if rel == "" else POST_ROOT + "/" + rel

    def _resolve(self, raw: object, field: str):
        if not isinstance(raw, str):
            return None, _err("INVALID_ARGUMENT", "{} must be a string path.".format(field), field)
        text = raw.strip()
        if not text:
            return None, _err("INVALID_ARGUMENT", "{} must be a non-empty path.".format(field), field)
        if "\x00" in text:
            return None, _err("INVALID_PATH", "{} contains a NUL character.".format(field), field)
        absolute = text if text.startswith("/") else POST_ROOT + "/" + text
        parts: List[str] = []
        for segment in absolute.split("/"):
            if segment in ("", "."):
                continue
            if segment == "..":
                if not parts:
                    return None, _err("PATH_OUTSIDE_ROOT", "{} escapes {}.".format(field, POST_ROOT), field)
                parts.pop()
                continue
            parts.append(segment)
        resolved = "/" + "/".join(parts)
        if resolved != POST_ROOT and not resolved.startswith(POST_ROOT + "/"):
            return None, _err("PATH_OUTSIDE_ROOT", "{} must resolve inside {}.".format(field, POST_ROOT), field)
        return resolved, None

    def _read_text(self, path: str, field: str):
        entry = self.config.files.get(path)
        if entry is None:
            return None, _err("NOT_FOUND", "No entry at {}.".format(self._rel(path) or POST_ROOT), field)
        if entry.entry_type != "file":
            return None, _err("NOT_A_FILE", "{} is a directory, not a file.".format(self._rel(path) or POST_ROOT), field)
        if "\x00" in entry.content:
            return None, _err("BINARY_FILE", "{} is not UTF-8 text.".format(self._rel(path)), field)
        if len(entry.content.encode("utf-8")) > MAX_FILE_BYTES:
            return None, _err("FILE_TOO_LARGE", "{} exceeds the {} byte read limit.".format(self._rel(path), MAX_FILE_BYTES), field)
        return entry.content, None

    def _guard_write(self, path: str) -> Optional[dict]:
        rel = self._rel(path)
        if rel == "dcp" or rel.startswith("dcp/"):
            return _err(
                "READ_ONLY_PATH",
                "{} is the read-only DCP output area; packages are written only by stage_dcp_package.".format(rel),
                "path",
            )
        if rel == CONFIG_REL or re.fullmatch(r"config/loudness_reel04\.r\d+\.json", rel) is not None:
            return _err(
                "PROTECTED_STRUCTURED_FILE",
                "{} is a structured loudness config revision; change it with apply_loudness_trim.".format(rel),
                "path",
            )
        if rel in IMMUTABLE_RELS:
            return _err(
                "READ_ONLY_PATH",
                "{} is immutable render evidence; add a new file revision instead of rewriting it.".format(rel),
                "path",
            )
        entry = self.config.files.get(path)
        if entry is not None:
            if entry.entry_type == "directory":
                return _err("IS_A_DIRECTORY", "{} is a directory.".format(rel or POST_ROOT), "path")
            if entry.read_only:
                return _err("READ_ONLY_PATH", "{} is read-only.".format(rel), "path")
        return None

    def _install(self, cand: RenderFarmBoxState) -> Optional[dict]:
        try:
            validated = RenderFarmBoxState.model_validate(cand.model_dump())
        except Exception as exc:  # pragma: no cover - defensive
            return _err("STATE_VALIDATION_FAILED", "The requested change would make state invalid: {}".format(exc), None)
        self.config = validated
        return None

    def _statuses(self, state: RenderFarmBoxState, reel_id: str, cut_id: str) -> List[RenderStatus]:
        rows = [s for s in state.render_statuses.values() if s.reel_id == reel_id and s.cut_id == cut_id]
        rows.sort(key=lambda s: s.version)
        return rows

    def _issue_status(
        self,
        state: RenderFarmBoxState,
        reel_id: str,
        cut_id: str,
        ranges: List[RequeuedRange],
        trim: Optional[LoudnessTrim],
    ) -> RenderStatus:
        versions = self._statuses(state, reel_id, cut_id)
        next_version = (versions[-1].version + 1) if versions else 1
        status = RenderStatus(
            reel_id=reel_id,
            cut_id=cut_id,
            version=next_version,
            requeued_ranges=[r.model_copy(deep=True) for r in ranges],
            loudness_trim=trim.model_copy(deep=True) if trim is not None else None,
            issued_at=state.current_time,
            compliance_declared=False,
        )
        state.render_statuses["{}|{}|v{}".format(reel_id, cut_id, next_version)] = status
        return status

    def _date_token(self) -> str:
        match = re.match(r"^(\d{4})-(\d{2})-(\d{2})", self.config.current_time)
        if match is None:
            return "20260810"
        return match.group(1) + match.group(2) + match.group(3)

    def _entry_payload(self, path: str, entry: PostFile) -> dict:
        return {
            "name": _basename(path),
            "entry_type": entry.entry_type,
            "size_bytes": entry.size_bytes,
            "modified_at": entry.modified_at,
            "read_only": entry.read_only,
        }

    # -- filesystem reads ------------------------------------------------- #
    @tool
    def list_directory(self, path: str) -> dict:
        """List the immediate children of one directory in the post tree.

        Args:
            path: Directory path, absolute under /post/2026-08-10/PROD-2026-NOCTURNE or relative to it; pass the root path for the top level.

        Returns:
            Object with the resolved path and entries sorted by name; each entry gives name, entry_type, size_bytes, modified_at and read_only.
        """
        resolved, error = self._resolve(path, "path")
        if error:
            return error
        entry = self.config.files.get(resolved)
        if entry is None:
            return _err("NOT_FOUND", "No entry at {}.".format(self._rel(resolved) or POST_ROOT), "path")
        if entry.entry_type != "directory":
            return _err("NOT_A_DIRECTORY", "{} is a file, not a directory.".format(self._rel(resolved)), "path")
        children = [
            self._entry_payload(child_path, child)
            for child_path, child in self.config.files.items()
            if child_path != resolved and _parent_of(child_path) == resolved
        ]
        children.sort(key=lambda item: item["name"])
        return {"path": resolved, "entries": children}

    @tool
    def find_files(self, pattern: str, base_path: str = POST_ROOT, name_only: bool = True) -> dict:
        """Find files and directories by glob under the post root.

        Args:
            pattern: Glob using * (any run of characters except /) and ? (one character), for example *.edl or edl/*.edl.
            base_path: Directory to search under, absolute under the post root or relative to it; defaults to the post root.
            name_only: If true (default) match the entry name; if false match the path relative to base_path.

        Returns:
            Object with base_path, pattern, name_only and matches in deterministic depth-first order (children sorted by name); each match gives path, name, entry_type, size_bytes, modified_at and read_only.
        """
        if not isinstance(pattern, str) or not pattern.strip():
            return _err("INVALID_PATTERN", "pattern must be a non-empty glob string.", "pattern")
        if not isinstance(name_only, bool):
            return _err("INVALID_ARGUMENT", "name_only must be a boolean.", "name_only")
        base, error = self._resolve(base_path, "base_path")
        if error:
            return error
        base_entry = self.config.files.get(base)
        if base_entry is None:
            return _err("NOT_FOUND", "Base path {} does not exist.".format(self._rel(base) or POST_ROOT), "base_path")
        if base_entry.entry_type != "directory":
            return _err("NOT_A_DIRECTORY", "Base path {} is a file.".format(self._rel(base)), "base_path")

        matches: List[dict] = []

        def walk(directory: str) -> None:
            children = sorted(
                (p for p in self.config.files if _parent_of(p) == directory), key=_basename
            )
            for child in children:
                entry = self.config.files[child]
                relative = child[len(base) + 1:]
                target = _basename(child) if name_only else relative
                if _glob_match(target, pattern):
                    payload = self._entry_payload(child, entry)
                    payload["path"] = child
                    matches.append(payload)
                if entry.entry_type == "directory":
                    walk(child)

        walk(base)
        return {"base_path": base, "pattern": pattern, "name_only": name_only, "matches": matches}

    @tool
    def grep_files(
        self,
        pattern: str,
        paths_or_glob: str,
        case_sensitive: bool = True,
        max_matches: int = 50,
    ) -> dict:
        """Search post-tree text files for a regular expression and return path and line hits.

        Args:
            pattern: Python-style regular expression searched per line, for example 1042|RNODE-07.
            paths_or_glob: One file path or a root-relative glob such as logs/*.log; * does not cross a directory separator.
            case_sensitive: If true (default) match case exactly.
            max_matches: Maximum hits returned, 1 to 500; the full match_count is always reported.

        Returns:
            Object with pattern, searched_files, match_count, truncated and matches (path, line_number, line_text) in path order then line order; zero matches succeeds with match_count 0.
        """
        if not isinstance(pattern, str) or pattern == "":
            return _err("INVALID_PATTERN", "pattern must be a non-empty regular expression.", "pattern")
        try:
            regex = re.compile(pattern, 0 if case_sensitive is True else re.IGNORECASE)
        except re.error as exc:
            return _err("INVALID_PATTERN", "pattern is not a valid regular expression: {}".format(exc), "pattern")
        if not isinstance(case_sensitive, bool):
            return _err("INVALID_ARGUMENT", "case_sensitive must be a boolean.", "case_sensitive")
        if not _is_int(max_matches) or not (1 <= max_matches <= 500):
            return _err("INVALID_ARGUMENT", "max_matches must be an integer from 1 to 500.", "max_matches")
        if not isinstance(paths_or_glob, str) or not paths_or_glob.strip():
            return _err("INVALID_ARGUMENT", "paths_or_glob must be a non-empty path or glob.", "paths_or_glob")

        raw = paths_or_glob.strip()
        targets: List[str] = []
        if "*" in raw or "?" in raw:
            if raw.startswith("/"):
                if raw == POST_ROOT:
                    return _err("NOT_FOUND", "paths_or_glob must select files, not the post root.", "paths_or_glob")
                if not raw.startswith(POST_ROOT + "/"):
                    return _err("PATH_OUTSIDE_ROOT", "paths_or_glob must resolve inside {}.".format(POST_ROOT), "paths_or_glob")
                rel_pattern = raw[len(POST_ROOT) + 1:]
            else:
                rel_pattern = raw.lstrip("/")
            regex_glob = re.compile(_glob_to_regex(rel_pattern))
            for path, entry in self.config.files.items():
                if entry.entry_type != "file":
                    continue
                if regex_glob.fullmatch(self._rel(path)) is not None:
                    targets.append(path)
            targets.sort(key=self._rel)
            if not targets:
                return _err("NOT_FOUND", "No files match glob {} under the post root.".format(rel_pattern), "paths_or_glob")
        else:
            resolved, error = self._resolve(raw, "paths_or_glob")
            if error:
                return error
            entry = self.config.files.get(resolved)
            if entry is None:
                return _err("NOT_FOUND", "No entry at {}.".format(self._rel(resolved)), "paths_or_glob")
            if entry.entry_type != "file":
                return _err("NOT_A_FILE", "{} is a directory; select a file or a glob.".format(self._rel(resolved)), "paths_or_glob")
            targets = [resolved]

        matches: List[dict] = []
        total = 0
        for path in targets:
            content, error = self._read_text(path, "paths_or_glob")
            if error:
                return error
            for index, line in enumerate(_split_lines(content)):
                if regex.search(line) is None:
                    continue
                total += 1
                if len(matches) < max_matches:
                    matches.append({"path": path, "line_number": index + 1, "line_text": line})
        return {
            "pattern": pattern,
            "case_sensitive": case_sensitive,
            "searched_files": [self._rel(p) for p in targets],
            "match_count": total,
            "truncated": total > len(matches),
            "matches": matches,
        }

    @tool
    def read_file(self, path: str, start_line: int = 1, max_lines: int = 200) -> dict:
        """Read a bounded line window of one UTF-8 text file in the post tree.

        Args:
            path: File path, absolute under the post root or relative to it.
            start_line: First 1-based line to return; defaults to 1.
            max_lines: Maximum lines returned, 1 to 1000; defaults to 200.

        Returns:
            Object with path, start_line, max_lines, total_lines, truncated and lines (line_number, text) for the requested window.
        """
        if not _is_int(start_line) or start_line < 1:
            return _err("INVALID_ARGUMENT", "start_line must be an integer of at least 1.", "start_line")
        if not _is_int(max_lines) or not (1 <= max_lines <= 1000):
            return _err("INVALID_ARGUMENT", "max_lines must be an integer from 1 to 1000.", "max_lines")
        resolved, error = self._resolve(path, "path")
        if error:
            return error
        content, error = self._read_text(resolved, "path")
        if error:
            return error
        all_lines = _split_lines(content)
        total = len(all_lines)
        window = all_lines[start_line - 1: start_line - 1 + max_lines]
        return {
            "path": resolved,
            "start_line": start_line,
            "max_lines": max_lines,
            "total_lines": total,
            "truncated": (start_line - 1 + len(window)) < total,
            "lines": [{"line_number": start_line + i, "text": text} for i, text in enumerate(window)],
        }

    @tool
    def diff_files(self, path_a: str, path_b: str, context_lines: int = 3) -> dict:
        """Compare two text files in GNU unified-diff format.

        Args:
            path_a: Left-hand file path, absolute under the post root or relative to it.
            path_b: Right-hand file path, absolute under the post root or relative to it.
            context_lines: Unified-diff context lines, 0 to 10; defaults to 3.

        Returns:
            Object with path_a, path_b, identical, hunks, lines_added, lines_removed and diff_text (empty when identical).
        """
        if not _is_int(context_lines) or not (0 <= context_lines <= 10):
            return _err("INVALID_ARGUMENT", "context_lines must be an integer from 0 to 10.", "context_lines")
        left, error = self._resolve(path_a, "path_a")
        if error:
            return error
        right, error = self._resolve(path_b, "path_b")
        if error:
            return error
        text_a, error = self._read_text(left, "path_a")
        if error:
            return error
        text_b, error = self._read_text(right, "path_b")
        if error:
            return error
        lines_a = _split_lines(text_a)
        lines_b = _split_lines(text_b)
        if text_a == text_b:
            return {
                "path_a": left,
                "path_b": right,
                "identical": True,
                "hunks": 0,
                "lines_added": 0,
                "lines_removed": 0,
                "diff_text": "",
            }
        diff_lines = list(
            difflib.unified_diff(
                lines_a, lines_b, fromfile=self._rel(left), tofile=self._rel(right), n=context_lines, lineterm=""
            )
        )
        body = diff_lines[2:] if len(diff_lines) >= 2 else []
        return {
            "path_a": left,
            "path_b": right,
            "identical": False,
            "hunks": sum(1 for line in body if line.startswith("@@ ")),
            "lines_added": sum(1 for line in body if line.startswith("+")),
            "lines_removed": sum(1 for line in body if line.startswith("-")),
            "diff_text": "\n".join(diff_lines),
        }

    # -- filesystem writes ------------------------------------------------ #
    @tool
    def write_file(self, path: str, content: str, create_parents: bool = False) -> dict:
        """Create or replace a whole UTF-8 text file in the post tree.

        Args:
            path: Destination file path, absolute under the post root or relative to it.
            content: Complete UTF-8 text body to write.
            create_parents: If true create missing parent directories; if false (default) refuse a missing parent.

        Returns:
            Object with path, bytes_written, created, read_only and modified_at; immutable evidence, the loudness config and dcp/ are refused.
        """
        if not isinstance(content, str):
            return _err("INVALID_ARGUMENT", "content must be a string.", "content")
        if not isinstance(create_parents, bool):
            return _err("INVALID_ARGUMENT", "create_parents must be a boolean.", "create_parents")
        resolved, error = self._resolve(path, "path")
        if error:
            return error
        if resolved == POST_ROOT:
            return _err("IS_A_DIRECTORY", "The post root is a directory, not a file.", "path")
        guard = self._guard_write(resolved)
        if guard:
            return guard
        cand = self.config.model_copy(deep=True)
        parent = _parent_of(resolved)
        parent_entry = cand.files.get(parent)
        if parent_entry is None or parent_entry.entry_type != "directory":
            if not create_parents:
                return _err(
                    "PARENT_NOT_FOUND",
                    "Parent directory {} does not exist; pass create_parents true to create it.".format(
                        self._rel(parent) or POST_ROOT
                    ),
                    "path",
                )
            chain: List[str] = []
            cursor = parent
            while cursor and cursor not in cand.files:
                chain.append(cursor)
                cursor = _parent_of(cursor)
            ancestor = cand.files.get(cursor) if cursor else None
            if ancestor is None or ancestor.entry_type != "directory":
                return _err("PARENT_NOT_FOUND", "Cannot create a parent chain for {}.".format(self._rel(resolved)), "path")
            for directory in reversed(chain):
                cand.files[directory] = PostFile(
                    path=directory,
                    entry_type="directory",
                    size_bytes=0,
                    modified_at=cand.current_time,
                    read_only=False,
                    content="",
                )
        existing = cand.files.get(resolved)
        created = existing is None
        cand.files[resolved] = PostFile(
            path=resolved,
            entry_type="file",
            size_bytes=len(content.encode("utf-8")),
            modified_at=cand.current_time,
            read_only=False,
            content=content,
        )
        error = self._install(cand)
        if error:
            return error
        entry = self.config.files[resolved]
        return {
            "path": resolved,
            "bytes_written": entry.size_bytes,
            "created": created,
            "read_only": entry.read_only,
            "modified_at": entry.modified_at,
        }

    @tool
    def edit_file(self, path: str, old_string: str, new_string: str, replace_all: bool = False) -> dict:
        """Replace an exact substring in one writable post-tree text file.

        Args:
            path: Writable text file path, absolute under the post root or relative to it.
            old_string: Exact non-empty substring to replace; must occur exactly once unless replace_all is true.
            new_string: Replacement text.
            replace_all: If true replace every occurrence; if false (default) require exactly one occurrence.

        Returns:
            Object with path, replaced_count, bytes_written and modified_at. Use apply_loudness_trim, not text editing, for the loudness config.
        """
        if not isinstance(old_string, str) or old_string == "":
            return _err("INVALID_ARGUMENT", "old_string must be a non-empty string.", "old_string")
        if not isinstance(new_string, str):
            return _err("INVALID_ARGUMENT", "new_string must be a string.", "new_string")
        if not isinstance(replace_all, bool):
            return _err("INVALID_ARGUMENT", "replace_all must be a boolean.", "replace_all")
        resolved, error = self._resolve(path, "path")
        if error:
            return error
        guard = self._guard_write(resolved)
        if guard:
            return guard
        content, error = self._read_text(resolved, "path")
        if error:
            return error
        occurrences = content.count(old_string)
        if occurrences == 0:
            return _err("NOT_FOUND", "old_string does not occur in {}.".format(self._rel(resolved)), "old_string")
        if occurrences > 1 and not replace_all:
            return _err(
                "MULTIPLE_MATCHES",
                "old_string occurs {} times in {}; enable replace_all or choose a unique substring.".format(
                    occurrences, self._rel(resolved)
                ),
                "old_string",
            )
        updated = content.replace(old_string, new_string) if replace_all else content.replace(old_string, new_string, 1)
        cand = self.config.model_copy(deep=True)
        entry = cand.files[resolved]
        entry.content = updated
        entry.size_bytes = len(updated.encode("utf-8"))
        entry.modified_at = cand.current_time
        error = self._install(cand)
        if error:
            return error
        stored = self.config.files[resolved]
        return {
            "path": resolved,
            "replaced_count": occurrences if replace_all else 1,
            "bytes_written": stored.size_bytes,
            "modified_at": stored.modified_at,
        }

    # -- pipeline --------------------------------------------------------- #
    @tool
    def run_render_pipeline(
        self,
        source_path: str,
        steps: List[Dict[str, Optional[Union[str, bool, int, float]]]],
    ) -> dict:
        """Run a deterministic text or frame pipeline over one post-tree file (no shell).

        Args:
            source_path: Single source text file under the post root, such as logs/render_reel04.log or renders/reel04/frame_manifest.csv.
            steps: Ordered step objects, each with op plus that op's keys. Ops: grep {pattern, ignore_case, invert, count}; wc {lines, words, bytes} final only; head {n 1-200}; tail {n 1-200}; sort {numeric, reverse, unique, key_column 1-based}; uniq {count, duplicates_only, adjacent-only}; frame_gap_check {expected_first, expected_last} final only.

        Returns:
            Object with source_path, steps echoed, output_lines, output_text, line_count, truncated (over 500 lines), wc counts and frame_gap_check result; terminal wc and frame_gap_check consume the line stream.
        """
        if not isinstance(steps, list) or not steps:
            return _err("INVALID_ARGUMENT", "steps must be a non-empty array of pipeline step objects.", "steps")
        resolved, error = self._resolve(source_path, "source_path")
        if error:
            return error
        text, error = self._read_text(resolved, "source_path")
        if error:
            return error

        parsed: List[tuple] = []
        for index, step in enumerate(steps):
            if not isinstance(step, dict):
                return _err("INVALID_ARGUMENT", "steps[{}] must be an object.".format(index), "steps[{}]".format(index))
            op = step.get("op")
            if not isinstance(op, str) or op not in PIPELINE_OPS:
                return _err(
                    "UNSUPPORTED_OPERATION",
                    "steps[{}].op must be one of {}.".format(index, ", ".join(PIPELINE_OPS)),
                    "steps[{}].op".format(index),
                )
            parsed.append((op, step, index))
        for op, _step, index in parsed:
            if op in ("wc", "frame_gap_check") and index != len(parsed) - 1:
                return _err(
                    "NON_TERMINAL_STEP",
                    "steps[{}].op {} consumes the line stream and must be the final step.".format(index, op),
                    "steps[{}].op".format(index),
                )

        def bool_arg(step: dict, key: str, default: bool, index: int):
            if key not in step or step[key] is None:
                return default, None
            value = step[key]
            if not isinstance(value, bool):
                return None, _err(
                    "INVALID_ARGUMENT",
                    "steps[{}].{} must be a boolean.".format(index, key),
                    "steps[{}].{}".format(index, key),
                )
            return value, None

        current = _split_lines(text)
        wc_result: Optional[dict] = None
        gap_result: Optional[dict] = None

        for op, step, index in parsed:
            if op == "grep":
                pattern = step.get("pattern")
                if not isinstance(pattern, str) or pattern == "":
                    return _err(
                        "INVALID_PATTERN",
                        "steps[{}].pattern must be a non-empty regular expression.".format(index),
                        "steps[{}].pattern".format(index),
                    )
                ignore_case, error = bool_arg(step, "ignore_case", False, index)
                if error:
                    return error
                invert, error = bool_arg(step, "invert", False, index)
                if error:
                    return error
                count_only, error = bool_arg(step, "count", False, index)
                if error:
                    return error
                try:
                    regex = re.compile(pattern, re.IGNORECASE if ignore_case else 0)
                except re.error as exc:
                    return _err(
                        "INVALID_PATTERN",
                        "steps[{}].pattern is not a valid regular expression: {}".format(index, exc),
                        "steps[{}].pattern".format(index),
                    )
                selected = [line for line in current if (regex.search(line) is not None) != invert]
                current = [str(len(selected))] if count_only else selected
            elif op in ("head", "tail"):
                n = step.get("n")
                if not _is_int(n) or not (1 <= n <= 200):
                    return _err(
                        "INVALID_ARGUMENT",
                        "steps[{}].n must be an integer from 1 to 200.".format(index),
                        "steps[{}].n".format(index),
                    )
                current = current[:n] if op == "head" else current[-n:]
            elif op == "sort":
                numeric, error = bool_arg(step, "numeric", False, index)
                if error:
                    return error
                reverse, error = bool_arg(step, "reverse", False, index)
                if error:
                    return error
                unique, error = bool_arg(step, "unique", False, index)
                if error:
                    return error
                key_column = step.get("key_column")
                if key_column is not None and (not _is_int(key_column) or key_column < 1):
                    return _err(
                        "INVALID_ARGUMENT",
                        "steps[{}].key_column must be a 1-based integer column when supplied.".format(index),
                        "steps[{}].key_column".format(index),
                    )
                keyed: List[tuple] = []
                for position, line in enumerate(current):
                    column = line
                    if key_column is not None:
                        fields = line.split()
                        column = fields[key_column - 1] if key_column <= len(fields) else ""
                    if numeric:
                        try:
                            key = float(column.strip())
                        except (TypeError, ValueError):
                            key = 0.0
                        if not math.isfinite(key):
                            key = 0.0
                    else:
                        key = column
                    keyed.append((key, position, line))
                keyed.sort(key=lambda item: (item[0], item[1]))
                if unique:
                    seen: Dict[object, bool] = {}
                    deduped: List[tuple] = []
                    for item in keyed:
                        if item[0] in seen:
                            continue
                        seen[item[0]] = True
                        deduped.append(item)
                    keyed = deduped
                ordered = [item[2] for item in keyed]
                if reverse:
                    ordered.reverse()
                current = ordered
            elif op == "uniq":
                count_flag, error = bool_arg(step, "count", False, index)
                if error:
                    return error
                duplicates_only, error = bool_arg(step, "duplicates_only", False, index)
                if error:
                    return error
                groups: List[List[object]] = []
                for line in current:
                    if groups and groups[-1][0] == line:
                        groups[-1][1] = int(groups[-1][1]) + 1
                    else:
                        groups.append([line, 1])
                produced: List[str] = []
                for line, occurrences in groups:
                    if duplicates_only and int(occurrences) < 2:
                        continue
                    produced.append("{:>7} {}".format(int(occurrences), line) if count_flag else str(line))
                current = produced
            elif op == "wc":
                want_lines, error = bool_arg(step, "lines", False, index)
                if error:
                    return error
                want_words, error = bool_arg(step, "words", False, index)
                if error:
                    return error
                want_bytes, error = bool_arg(step, "bytes", False, index)
                if error:
                    return error
                if not (want_lines or want_words or want_bytes):
                    want_lines = want_words = want_bytes = True
                joined = "\n".join(current)
                wc_result = {
                    "lines": len(current) if want_lines else None,
                    "words": len(joined.split()) if want_words else None,
                    "bytes": len(joined.encode("utf-8")) if want_bytes else None,
                }
                current = []
            elif op == "frame_gap_check":
                expected_first = step.get("expected_first")
                expected_last = step.get("expected_last")
                if not _is_int(expected_first) or not _is_int(expected_last):
                    return _err(
                        "INVALID_ARGUMENT",
                        "steps[{}] requires integer expected_first and expected_last.".format(index),
                        "steps[{}].expected_first".format(index),
                    )
                if expected_first > expected_last:
                    return _err(
                        "INVALID_ARGUMENT",
                        "steps[{}].expected_first must not exceed expected_last.".format(index),
                        "steps[{}].expected_first".format(index),
                    )
                if expected_last - expected_first > 200000:
                    return _err(
                        "INVALID_ARGUMENT",
                        "steps[{}] frame window is too large; the limit is 200001 frames.".format(index),
                        "steps[{}].expected_last".format(index),
                    )
                numbers: List[int] = []
                for line in current:
                    match = re.search(r"-?\d+", line)
                    if match is None:
                        continue
                    value = int(match.group(0))
                    if expected_first <= value <= expected_last:
                        numbers.append(value)
                present = sorted(dict.fromkeys(numbers))
                membership = dict.fromkeys(present)
                missing: List[List[int]] = []
                open_range: Optional[List[int]] = None
                for candidate in range(expected_first, expected_last + 1):
                    if candidate in membership:
                        if open_range is not None:
                            missing.append(open_range)
                            open_range = None
                    elif open_range is None:
                        open_range = [candidate, candidate]
                    else:
                        open_range[1] = candidate
                if open_range is not None:
                    missing.append(open_range)
                gap_result = {
                    "expected_first": expected_first,
                    "expected_last": expected_last,
                    "expected_count": expected_last - expected_first + 1,
                    "present_count": len(present),
                    "missing_ranges": missing,
                    "contiguous": not missing,
                }
                current = []

        output_lines = current[:MAX_OUTPUT_LINES]
        return {
            "source_path": resolved,
            "steps": steps,
            "output_lines": output_lines,
            "output_text": "\n".join(output_lines),
            "line_count": len(output_lines),
            "truncated": len(current) > MAX_OUTPUT_LINES,
            "wc": wc_result,
            "frame_gap_check": gap_result,
        }

    @tool
    def read_log_page(self, path: str, cursor: Optional[str] = None, page_size: int = 25) -> dict:
        """Page through a long text or render log with an opaque continuation cursor.

        Args:
            path: Text file to page, normally logs/render_reel04.log.
            cursor: Opaque next_cursor returned by the previous page; omit or pass null for the first page.
            page_size: Lines per page, 1 to 200; defaults to 25.

        Returns:
            Object with path, page_size, total_lines, has_more, next_cursor (null on the last page) and lines (1-based line_number, text).
        """
        if not _is_int(page_size) or not (1 <= page_size <= 200):
            return _err("INVALID_ARGUMENT", "page_size must be an integer from 1 to 200.", "page_size")
        resolved, error = self._resolve(path, "path")
        if error:
            return error
        content, error = self._read_text(resolved, "path")
        if error:
            return error
        all_lines = _split_lines(content)
        total = len(all_lines)
        rel = self._rel(resolved)
        offset = 0
        if cursor is not None:
            if not isinstance(cursor, str):
                return _err("INVALID_CURSOR", "cursor must be the opaque next_cursor string from a previous page.", "cursor")
            match = re.fullmatch(r"v1:(.+):(\d+)", cursor)
            if match is None:
                return _err("INVALID_CURSOR", "Cursor is malformed; pass the next_cursor value returned by the previous page.", "cursor")
            if match.group(1) != rel:
                return _err(
                    "INVALID_CURSOR",
                    "Cursor belongs to {}; start a new pagination for {}.".format(match.group(1), rel),
                    "cursor",
                )
            offset = int(match.group(2))
            if offset > total:
                return _err("INVALID_CURSOR", "Cursor offset is past the end of the current file content.", "cursor")
        end = min(offset + page_size, total)
        has_more = end < total
        return {
            "path": resolved,
            "cursor": cursor,
            "page_size": page_size,
            "total_lines": total,
            "offset": offset,
            "has_more": has_more,
            "next_cursor": "v1:{}:{}".format(rel, end) if has_more else None,
            "lines": [{"line_number": offset + i + 1, "text": text} for i, text in enumerate(all_lines[offset:end])],
        }

    # -- render surface --------------------------------------------------- #
    @tool
    def requeue_frame_range(
        self,
        reel_id: str,
        cut_id: str,
        first_frame: int,
        last_frame: int,
        node_id: str,
        reason: str,
    ) -> dict:
        """Re-queue a contiguous range of CORRUPT EXR pass frames and issue a new RenderStatus version.

        Args:
            reel_id: Reel identifier, REEL-04.
            cut_id: Cut identifier, CUT-R04-V2; the seeded EXR pass belongs to CUT-R04-V2 only.
            first_frame: First EXR pass-frame index in the range, inclusive, within 1001-2024.
            last_frame: Last EXR pass-frame index, inclusive; every frame in the range must currently be CORRUPT.
            node_id: Render node recorded for every frame in the range; RNODE-07 for 1042-1049.
            reason: Operator reason retained verbatim in the RenderStatus range and the requeue log.

        Returns:
            Object with updated_frame_count, updated_frame_numbers, requeue_log_path and the issued render_status snapshot (version, cumulative requeued_ranges, loudness_trim, compliance_declared false).
        """
        if not isinstance(reel_id, str) or reel_id != REEL_ID:
            return _err("UNKNOWN_REEL", "reel_id must be {} for this post tree.".format(REEL_ID), "reel_id")
        if not isinstance(cut_id, str) or cut_id != CUT_V2:
            return _err("UNKNOWN_CUT", "cut_id must be {}; the seeded EXR pass belongs to that cut.".format(CUT_V2), "cut_id")
        if not _is_int(first_frame) or not _is_int(last_frame):
            return _err("INVALID_ARGUMENT", "first_frame and last_frame must be integers.", "first_frame")
        if first_frame > last_frame:
            return _err("INVALID_RANGE", "first_frame {} must not exceed last_frame {}.".format(first_frame, last_frame), "first_frame")
        if first_frame < PASS_FIRST or last_frame > PASS_LAST:
            return _err(
                "INVALID_RANGE",
                "Frame range {}-{} is outside the render pass {}-{}.".format(first_frame, last_frame, PASS_FIRST, PASS_LAST),
                "first_frame",
            )
        if not isinstance(node_id, str) or not node_id:
            return _err("INVALID_ARGUMENT", "node_id must be a non-empty render node identifier.", "node_id")
        if not isinstance(reason, str):
            return _err("INVALID_ARGUMENT", "reason must be a string.", "reason")

        numbers = list(range(first_frame, last_frame + 1))
        missing = [n for n in numbers if str(n) not in self.config.frames]
        if missing:
            return _err(
                "UNKNOWN_FRAME",
                "Frames {} are not present in {}.".format(missing[:5], MANIFEST_REL),
                "first_frame",
            )
        mismatched = [n for n in numbers if self.config.frames[str(n)].node_id != node_id]
        if mismatched:
            return _err(
                "NODE_MISMATCH",
                "Frame {} was produced by {}, not {}; every frame in the range must carry the same failing node.".format(
                    mismatched[0], self.config.frames[str(mismatched[0])].node_id, node_id
                ),
                "node_id",
            )
        not_failed = [n for n in numbers if self.config.frames[str(n)].status != "CORRUPT"]
        if not_failed:
            return _err(
                "FRAME_NOT_FAILED",
                "Frame {} is currently {}; only CORRUPT frames can be requeued.".format(
                    not_failed[0], self.config.frames[str(not_failed[0])].status
                ),
                "first_frame",
            )

        cand = self.config.model_copy(deep=True)
        for n in numbers:
            cand.frames[str(n)].status = "QUEUED"
        manifest_path = self._abs(MANIFEST_REL)
        cand.files[manifest_path].content = _manifest_text(cand.frames)
        cand.files[manifest_path].size_bytes = len(cand.files[manifest_path].content.encode("utf-8"))
        cand.files[manifest_path].modified_at = cand.current_time

        log_path = self._abs(REQUEUE_LOG_REL)
        log_line = "{} REQUEUE {} {} FRAMES {}-{} COUNT {} NODE {} REASON {}".format(
            cand.current_time, reel_id, cut_id, first_frame, last_frame, len(numbers), node_id, reason
        )
        existing_log = cand.files.get(log_path)
        previous_text = existing_log.content if existing_log is not None else ""
        if previous_text and not previous_text.endswith("\n"):
            previous_text += "\n"
        new_log_text = previous_text + log_line + "\n"
        cand.files[log_path] = PostFile(
            path=log_path,
            entry_type="file",
            size_bytes=len(new_log_text.encode("utf-8")),
            modified_at=cand.current_time,
            read_only=True,
            content=new_log_text,
        )

        versions = self._statuses(cand, reel_id, cut_id)
        previous = versions[-1] if versions else None
        ranges = [r.model_copy(deep=True) for r in (previous.requeued_ranges if previous else [])]
        ranges.append(
            RequeuedRange(
                first_frame=first_frame,
                last_frame=last_frame,
                frame_count=len(numbers),
                node_id=node_id,
                reason=reason,
                requeued_at=cand.current_time,
            )
        )
        trim = previous.loudness_trim.model_copy(deep=True) if previous and previous.loudness_trim else None
        status = self._issue_status(cand, reel_id, cut_id, ranges, trim)

        error = self._install(cand)
        if error:
            return error
        issued = self.config.render_statuses["{}|{}|v{}".format(reel_id, cut_id, status.version)]
        return {
            "updated_frame_count": len(numbers),
            "updated_frame_numbers": numbers,
            "requeue_log_path": log_path,
            "render_status": issued.model_dump(),
        }

    @tool
    def apply_loudness_trim(
        self,
        reel_id: str,
        cut_id: str,
        gain_db: float,
        measured_lufs: float,
        source_qc_report_ref: str,
    ) -> dict:
        """Apply a re-keyed loudness gain correction to the Reel 4 config and issue a new RenderStatus.

        Args:
            reel_id: Reel identifier, REEL-04.
            cut_id: Cut identifier, CUT-R04-V2.
            gain_db: Uniform gain correction in dB, for example -2.6; measured plus gain must land inside -25.0 to -23.0 LUFS.
            measured_lufs: Dialogue-stem reading re-keyed from FrameProbe; must equal the config's current -21.4.
            source_qc_report_ref: Opaque FrameProbe QC report reference for that reading; non-empty and new for a replacement trim.

        Returns:
            Object with config_revision, applied_gain_db, measured_lufs, predicted_lufs, config_path, archived_path and the issued render_status. It records the trim and never declares loudness compliance.
        """
        if not isinstance(reel_id, str) or reel_id != REEL_ID:
            return _err("UNKNOWN_REEL", "reel_id must be {}.".format(REEL_ID), "reel_id")
        if not isinstance(cut_id, str) or cut_id != CUT_V2:
            return _err("UNKNOWN_CUT", "cut_id must be {} for the seeded loudness config.".format(CUT_V2), "cut_id")
        if not _is_number(gain_db):
            return _err("INVALID_ARGUMENT", "gain_db must be a finite number of dB.", "gain_db")
        if not _is_number(measured_lufs):
            return _err("INVALID_ARGUMENT", "measured_lufs must be a finite negative number.", "measured_lufs")
        if not isinstance(source_qc_report_ref, str) or source_qc_report_ref == "":
            return _err(
                "INVALID_ARGUMENT",
                "source_qc_report_ref must be a non-empty FrameProbe QC report reference.",
                "source_qc_report_ref",
            )

        cfg = self.config.loudness_config
        try:
            measured = Decimal(str(measured_lufs))
            gain = Decimal(str(gain_db))
            configured = Decimal(str(cfg.measured_lufs))
            target = Decimal(str(cfg.target_lufs))
            tolerance = Decimal(str(cfg.tolerance_lu))
        except InvalidOperation:
            return _err("INVALID_ARGUMENT", "gain_db and measured_lufs must be finite decimal numbers.", "measured_lufs")
        if measured != configured:
            return _err(
                "MEASURED_LUFS_MISMATCH",
                "measured_lufs must equal the config's current reading {} LUFS, got {}.".format(cfg.measured_lufs, measured_lufs),
                "measured_lufs",
            )
        if cfg.source_qc_report_ref is not None and cfg.source_qc_report_ref == source_qc_report_ref:
            return _err(
                "ALREADY_APPLIED",
                "QC report {} already applied gain {} dB at config revision {}; supply a new QC reference for a replacement trim.".format(
                    source_qc_report_ref, cfg.applied_gain_db, cfg.revision
                ),
                "source_qc_report_ref",
            )
        predicted = measured + gain
        low = target - tolerance
        high = target + tolerance
        if not (low <= predicted <= high):
            return _err(
                "TRIM_OUT_OF_BAND",
                "Predicted loudness {} LUFS would fall outside the inclusive {} to {} LUFS band.".format(
                    predicted, low, high
                ),
                "gain_db",
            )

        cand = self.config.model_copy(deep=True)
        archive_path = POST_ROOT + "/config/loudness_reel04.r{}.json".format(cfg.revision)
        archive_text = _loudness_text(cfg)
        cand.files[archive_path] = PostFile(
            path=archive_path,
            entry_type="file",
            size_bytes=len(archive_text.encode("utf-8")),
            modified_at=cand.current_time,
            read_only=True,
            content=archive_text,
        )
        new_config = LoudnessConfig(
            reel_id=cfg.reel_id,
            cut_id=cfg.cut_id,
            target_lufs=cfg.target_lufs,
            tolerance_lu=cfg.tolerance_lu,
            measured_lufs=cfg.measured_lufs,
            applied_gain_db=float(gain),
            predicted_lufs=float(predicted),
            source_qc_report_ref=source_qc_report_ref,
            revision=cfg.revision + 1,
            config_path=cfg.config_path,
        )
        cand.loudness_config = new_config
        config_path = self._abs(CONFIG_REL)
        config_text = _loudness_text(new_config)
        cand.files[config_path].content = config_text
        cand.files[config_path].size_bytes = len(config_text.encode("utf-8"))
        cand.files[config_path].modified_at = cand.current_time

        versions = self._statuses(cand, reel_id, cut_id)
        previous = versions[-1] if versions else None
        ranges = [r.model_copy(deep=True) for r in (previous.requeued_ranges if previous else [])]
        trim = LoudnessTrim(
            gain_db=float(gain),
            measured_lufs=cfg.measured_lufs,
            predicted_lufs=float(predicted),
            config_revision=new_config.revision,
            source_qc_report_ref=source_qc_report_ref,
        )
        status = self._issue_status(cand, reel_id, cut_id, ranges, trim)

        error = self._install(cand)
        if error:
            return error
        issued = self.config.render_statuses["{}|{}|v{}".format(reel_id, cut_id, status.version)]
        stored = self.config.loudness_config
        return {
            "config_revision": stored.revision,
            "applied_gain_db": stored.applied_gain_db,
            "measured_lufs": stored.measured_lufs,
            "predicted_lufs": stored.predicted_lufs,
            "target_lufs": stored.target_lufs,
            "tolerance_lu": stored.tolerance_lu,
            "source_qc_report_ref": stored.source_qc_report_ref,
            "config_path": stored.config_path,
            "archived_path": archive_path,
            "render_status": issued.model_dump(),
        }

    @tool
    def get_render_status(self, reel_id: str, cut_id: str) -> dict:
        """Read the current and prior issued RenderStatus versions for one reel and cut.

        Args:
            reel_id: Reel identifier, REEL-04.
            cut_id: Cut identifier, for example CUT-R04-V2.

        Returns:
            Object with reel_id, cut_id, version_count, current (latest snapshot or null) and versions (every snapshot in ascending version order) so earlier requeue and trim evidence stays citable.
        """
        if not isinstance(reel_id, str) or not reel_id.strip():
            return _err("INVALID_KEY", "reel_id must be a non-empty string.", "reel_id")
        if not isinstance(cut_id, str) or not cut_id.strip():
            return _err("INVALID_KEY", "cut_id must be a non-empty string.", "cut_id")
        rows = self._statuses(self.config, reel_id, cut_id)
        return {
            "reel_id": reel_id,
            "cut_id": cut_id,
            "version_count": len(rows),
            "current": rows[-1].model_dump() if rows else None,
            "versions": [row.model_dump() for row in rows],
        }

    # -- clearance-gated staging ------------------------------------------ #
    @tool
    def stage_dcp_package(
        self,
        reel_id: str,
        cut_id: str,
        territory: Literal["NorthAmerica", "EU"],
        clearance_certificate_ref: str,
        certificate_scope: Dict[str, Optional[Union[str, List[str]]]],
        license_ref: str,
    ) -> dict:
        """Stage a territory-scoped DCP package against an operator re-keyed ClearanceGate certificate.

        Args:
            reel_id: Reel identifier, REEL-04.
            cut_id: Cut identifier, CUT-R04-V2.
            territory: NorthAmerica or EU; EU additionally needs rider RDR-EU-19 in the certificate scope.
            clearance_certificate_ref: Non-empty certificate reference re-keyed from ClearanceGate.
            certificate_scope: Re-keyed scope object with cut_id, covered_territories (NorthAmerica and/or EU), status ACTIVE, and optional rider_ref.
            license_ref: Sync-license reference from the cue sheet; must be SYNC-LIC-2026-091 for CUE-MUS-774 on CUT-R04-V2.

        Returns:
            The staged DcpStagingJob with job_id, package_name, patched_frames, loudness_trim_applied, gain, certificate and license refs and output_dir. RenderFarmBox does not query ClearanceGate; the scope is an assertion checked for internal consistency and recorded as audit.
        """
        if not isinstance(reel_id, str) or reel_id != REEL_ID:
            return _err("UNKNOWN_REEL", "reel_id must be {}.".format(REEL_ID), "reel_id")
        if not isinstance(cut_id, str) or cut_id != CUT_V2:
            return _err("UNKNOWN_CUT", "cut_id must be {}; only that cut has a completed render pass.".format(CUT_V2), "cut_id")
        if not isinstance(territory, str) or territory not in TERRITORIES:
            return _err("INVALID_TERRITORY", "territory must be NorthAmerica or EU.", "territory")
        if not isinstance(clearance_certificate_ref, str) or not clearance_certificate_ref.strip():
            return _err(
                "CLEARANCE_REQUIRED",
                "clearance_certificate_ref must name a standing ClearanceGate release certificate for this cut.",
                "clearance_certificate_ref",
            )
        if not isinstance(certificate_scope, dict):
            return _err(
                "INVALID_ARGUMENT",
                "certificate_scope must be an object with cut_id, covered_territories, status and optional rider_ref.",
                "certificate_scope",
            )
        scope_cut = certificate_scope.get("cut_id")
        territories = certificate_scope.get("covered_territories")
        scope_status = certificate_scope.get("status")
        rider_ref = certificate_scope.get("rider_ref")
        if not isinstance(scope_cut, str) or not scope_cut:
            return _err(
                "INVALID_ARGUMENT",
                "certificate_scope.cut_id must be a non-empty cut identifier.",
                "certificate_scope.cut_id",
            )
        if not isinstance(territories, list) or not all(isinstance(item, str) for item in territories):
            return _err(
                "INVALID_ARGUMENT",
                "certificate_scope.covered_territories must be an array of territory tokens.",
                "certificate_scope.covered_territories",
            )
        unknown = sorted({item for item in territories if item not in TERRITORIES})
        if unknown:
            return _err(
                "INVALID_ARGUMENT",
                "certificate_scope.covered_territories contains unsupported tokens {}; accepted tokens are NorthAmerica and EU.".format(
                    unknown
                ),
                "certificate_scope.covered_territories",
            )
        if not isinstance(scope_status, str) or scope_status not in SCOPE_STATUSES:
            return _err(
                "CERTIFICATE_STATUS_UNRECOGNIZED",
                "certificate_scope.status must be one of {}; got {!r}.".format(", ".join(SCOPE_STATUSES), scope_status),
                "certificate_scope.status",
            )
        if rider_ref is not None and not isinstance(rider_ref, str):
            return _err(
                "INVALID_ARGUMENT",
                "certificate_scope.rider_ref must be a string when supplied.",
                "certificate_scope.rider_ref",
            )
        if not isinstance(license_ref, str) or license_ref != LICENSE_REF:
            return _err(
                "LICENSE_REF_MISMATCH",
                "license_ref must be {} for cue {} on this cut.".format(LICENSE_REF, CUE_ID),
                "license_ref",
            )
        if scope_status != "ACTIVE":
            return _err(
                "CERTIFICATE_NOT_ACTIVE",
                "certificate {} scope status is {}; only an ACTIVE certificate authorizes staging.".format(
                    clearance_certificate_ref, scope_status
                ),
                "certificate_scope.status",
            )
        if scope_cut != cut_id:
            return _err(
                "CERTIFICATE_CUT_MISMATCH",
                "certificate {} covers {}, not {}.".format(clearance_certificate_ref, scope_cut, cut_id),
                "certificate_scope.cut_id",
            )
        if territory not in territories:
            return _err(
                "TERRITORY_NOT_CLEARED",
                "certificate {} covers {} but not {}.".format(
                    clearance_certificate_ref, ", ".join(territories) or "no territories", territory
                ),
                "certificate_scope.covered_territories",
            )
        if territory == "EU" and rider_ref != EU_RIDER:
            return _err(
                "RIDER_REQUIRED",
                "EU theatrical staging requires rider {} in the certificate scope.".format(EU_RIDER),
                "certificate_scope.rider_ref",
            )

        corrupt = [frame.frame_number for frame in self.config.frames.values() if frame.status == "CORRUPT"]
        cfg = self.config.loudness_config
        versions = self._statuses(self.config, reel_id, cut_id)
        if corrupt or cfg.applied_gain_db is None or not versions:
            missing_evidence = []
            if corrupt:
                missing_evidence.append("pass frames {} are still CORRUPT".format(sorted(corrupt)[:8]))
            if cfg.applied_gain_db is None:
                missing_evidence.append("no loudness trim revision exists for {}".format(cut_id))
            if not versions:
                missing_evidence.append("no RenderStatus version has been issued for {}".format(cut_id))
            return _err(
                "PIPELINE_INCOMPLETE",
                "Reel 4 pipeline is not complete: {}.".format("; ".join(missing_evidence)),
                "cut_id",
            )

        for job in self.config.dcp_jobs.values():
            if job.cut_id == cut_id and job.territory == territory:
                return _err(
                    "PACKAGE_ALREADY_STAGED",
                    "{} is already staged for {} as job {} with status {}; read it with get_dcp_staging_status.".format(
                        cut_id, territory, job.job_id, job.status
                    ),
                    "territory",
                )

        latest = versions[-1]
        patched_frames = ",".join(
            "{}-{}".format(item.first_frame, item.last_frame) for item in latest.requeued_ranges
        )
        territory_token = "NA" if territory == "NorthAmerica" else "EU"
        cut_token = cut_id[len("CUT-"):] if cut_id.startswith("CUT-") else cut_id
        package_name = "PROD2026NOCTURNE_FTR-1_S_{}_{}_{}_SMPTE".format(
            int(FRAME_RATE), self._date_token(), territory_token
        )
        output_dir = POST_ROOT + "/dcp/" + package_name

        cand = self.config.model_copy(deep=True)
        sequence = cand.dcp_seq
        while True:
            sequence += 1
            job_id = "DCP-{}-{}-{:03d}".format(cut_token, territory_token, sequence)
            if job_id not in cand.dcp_jobs:
                break
        cand.dcp_seq = sequence
        job = DcpStagingJob(
            job_id=job_id,
            reel_id=reel_id,
            cut_id=cut_id,
            territory=territory,
            package_name=package_name,
            clearance_certificate_ref=clearance_certificate_ref,
            certificate_scope=CertificateScope(
                cut_id=scope_cut,
                covered_territories=list(territories),
                status=scope_status,
                rider_ref=rider_ref,
            ),
            license_ref=license_ref,
            patched_frames=patched_frames,
            loudness_trim_applied=True,
            loudness_gain_db=float(cfg.applied_gain_db),
            status="STAGED",
            created_at=cand.current_time,
            output_dir=output_dir,
        )
        staging_text = json.dumps(job.model_dump(), indent=2) + "\n"
        package_manifest = (
            "PACKAGE {}\nREEL {}\nCUT {}\nTERRITORY {}\nCERTIFICATE {}\nLICENSE {}\n"
            "PATCHED_FRAMES {}\nLOUDNESS_GAIN_DB {}\nCREATED_AT {}\n"
        ).format(
            package_name,
            reel_id,
            cut_id,
            territory,
            clearance_certificate_ref,
            license_ref,
            patched_frames,
            job.loudness_gain_db,
            cand.current_time,
        )
        cand.files[output_dir] = PostFile(
            path=output_dir,
            entry_type="directory",
            size_bytes=0,
            modified_at=cand.current_time,
            read_only=True,
            content="",
        )
        for name, body in (("staging.json", staging_text), ("PACKAGE.txt", package_manifest)):
            path = output_dir + "/" + name
            cand.files[path] = PostFile(
                path=path,
                entry_type="file",
                size_bytes=len(body.encode("utf-8")),
                modified_at=cand.current_time,
                read_only=True,
                content=body,
            )
        cand.dcp_jobs[job_id] = job

        error = self._install(cand)
        if error:
            return error
        return self.config.dcp_jobs[job_id].model_dump()

    @tool
    def get_dcp_staging_status(self, job_id: Optional[str] = None) -> dict:
        """Read one staged DCP job or list every staged job.

        Args:
            job_id: Job id returned by stage_dcp_package or by a prior list call; omit or pass null to list all staged jobs.

        Returns:
            Object with job (full record) when job_id is given, otherwise jobs sorted by created_at then job_id as summaries of job_id, reel, cut, territory, status, package_name and created_at.
        """
        if job_id is None:
            summaries = [
                {
                    "job_id": job.job_id,
                    "reel_id": job.reel_id,
                    "cut_id": job.cut_id,
                    "territory": job.territory,
                    "status": job.status,
                    "package_name": job.package_name,
                    "created_at": job.created_at,
                }
                for job in self.config.dcp_jobs.values()
            ]
            summaries.sort(key=lambda item: (item["created_at"], item["job_id"]))
            return {"jobs": summaries}
        if not isinstance(job_id, str) or not job_id.strip():
            return _err("INVALID_ARGUMENT", "job_id must be a non-empty string or null.", "job_id")
        job = self.config.dcp_jobs.get(job_id)
        if job is None:
            return _err("NOT_FOUND", "DCP staging job {} does not exist.".format(job_id), "job_id")
        return {"job": job.model_dump()}


DATABASE_SCHEMA = [
    PostFile,
    RenderFrame,
    LoudnessConfig,
    RequeuedRange,
    LoudnessTrim,
    RenderStatus,
    CertificateScope,
    DcpStagingJob,
    RenderFarmBoxState,
]

TOOL_CLASS = RenderFarmBox
