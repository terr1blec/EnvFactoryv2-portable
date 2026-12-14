"""AssetBox — Harborlight digital-media forensics workspace for campaign CMP-2026-Q3-LUMEN.

A staff-side virtual evidence filesystem with POSIX-like file tools, a closed deterministic
forensic command pipeline executor over real file contents, and clearance-backed evidence
bundle staging. AssetBox packages evidence only: containment, legal filing and royalty
decisions belong to TrustGate, RightsVault and ReachCalc.
"""

from __future__ import annotations

import difflib
import hashlib
import json
import posixpath
import re
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from typing import Annotated, Any, Dict, List, Literal, Optional

from pydantic import BaseModel, Field, model_validator

from src.utils.decorator import tool

# --------------------------------------------------------------------------------------
# Fixed shared facts
# --------------------------------------------------------------------------------------

ROOT = "/campaigns/2026-07-20/CMP-2026-Q3-LUMEN"
CAMPAIGN_ID = "CMP-2026-Q3-LUMEN"
INITIAL_TIME = "2026-07-20T13:00:00+00:00"

HERO_ASSET_ID = "ASSET-VID-0304"
HERO_HASH_PREFIX = "9f86d081884c"
IMPOSTOR_IDS = ("IMP-ACC-901", "IMP-ACC-902")
PHISH_DOMAIN = "lumen-claim-drop.example"

_PROTECTED_ZONES = ("assets", "manifest", "captures", "logs")

_MAX_READ_LINES = 2000
_MAX_READ_BYTES = 262144
_MAX_OUTPUT_LINES = 2000
_MAX_OUTPUT_BYTES = 262144

_SUPPORTED_COMMANDS = ("grep", "wc", "head", "tail", "sort", "uniq", "jsonl_summary")

# 64 lowercase hex characters; the first 12 are the official master prefix 9f86d081884c.
HERO_MASTER_SHA = (
    "9f86d081884c"
    + "7a3f0b91c2d4e5f60718293a4b5c6d7e8f90a1b2c3d4e5f6a7b8"
)


# --------------------------------------------------------------------------------------
# Small pure helpers
# --------------------------------------------------------------------------------------


class _Refusal(Exception):
    def __init__(self, code: str, message: str, field: str = "", errors: Optional[List[str]] = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field
        self.errors = errors or []

    def envelope(self) -> Dict[str, Any]:
        body: Dict[str, Any] = {"code": self.code, "message": self.message}
        if self.field:
            body["field"] = self.field
        if self.errors:
            body["errors"] = self.errors
        return {"error": body}


class _RuntimeError(Exception):
    """A data-level error raised while a parsed foreground pipeline stage runs."""


def _digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _count_lines(text: str) -> int:
    if not text:
        return 0
    count = text.count("\n")
    if not text.endswith("\n"):
        count += 1
    return count


def _split_lines(text: str) -> List[str]:
    if not text:
        return []
    rows = text.split("\n")
    if rows and rows[-1] == "":
        rows.pop()
    return rows


def _parse_instant(value: str) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise ValueError("empty instant")
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    parsed = datetime.fromisoformat(text)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _is_text(value: Any) -> bool:
    return isinstance(value, str) and value.strip() != ""


def _rel_path(path: str) -> Optional[str]:
    if path == ROOT:
        return ""
    if path.startswith(ROOT + "/"):
        return path[len(ROOT) + 1:]
    return None


def _is_protected_path(path: str) -> bool:
    rel = _rel_path(path)
    if not rel:
        return False
    return rel.split("/")[0] in _PROTECTED_ZONES


def _is_bundle_path(path: str) -> bool:
    rel = _rel_path(path)
    if not rel:
        return False
    return rel.split("/")[0] == "bundles"


def _resolve(raw: Any, field: str = "path", outside_code: str = "PATH_OUTSIDE_ROOT") -> str:
    if not isinstance(raw, str) or raw.strip() == "":
        raise _Refusal("INVALID_ARGUMENT", f"{field} must be a non-empty path string.", field)
    candidate = raw if raw.startswith("/") else ROOT + "/" + raw
    normalized = posixpath.normpath(candidate)
    if normalized == ROOT:
        return ROOT
    if not normalized.startswith(ROOT + "/"):
        raise _Refusal(
            outside_code,
            f"Path '{raw}' resolves outside the workspace root {ROOT}.",
            field,
        )
    return normalized


def _require_int(value: Any, field: str, minimum: Optional[int] = None, maximum: Optional[int] = None) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise _Refusal("INVALID_ARGUMENT", f"{field} must be an integer.", field)
    if minimum is not None and value < minimum:
        raise _Refusal("INVALID_ARGUMENT", f"{field} must be at least {minimum}.", field)
    if maximum is not None and value > maximum:
        raise _Refusal("INVALID_ARGUMENT", f"{field} must be at most {maximum}.", field)
    return value


def _require_str(value: Any, field: str, allow_blank: bool = False) -> str:
    if not isinstance(value, str):
        raise _Refusal("INVALID_ARGUMENT", f"{field} must be a string.", field)
    if not allow_blank and value.strip() == "":
        raise _Refusal("INVALID_ARGUMENT", f"{field} must not be blank.", field)
    return value


def _glob_to_regex(pattern: str) -> str:
    out: List[str] = []
    index = 0
    while index < len(pattern):
        char = pattern[index]
        if char == "*":
            if index + 1 < len(pattern) and pattern[index + 1] == "*":
                out.append(".*")
                index += 2
                continue
            out.append("[^/]*")
        elif char == "?":
            out.append("[^/]")
        else:
            out.append(re.escape(char))
        index += 1
    return "^" + "".join(out) + "$"


def _fmt_number(value: Decimal) -> str:
    if value == value.to_integral_value():
        return str(int(value))
    return format(value.normalize(), "f")


def _csv_cell(value: str) -> str:
    if any(ch in value for ch in [",", '"', "\n"]):
        return '"' + value.replace('"', '""') + '"'
    return value


def _cap_output(lines: List[str]) -> "tuple[str, int, bool]":
    total = len(lines)
    kept: List[str] = []
    size = 0
    truncated = False
    for line in lines:
        width = len(line.encode("utf-8")) + 1
        if len(kept) >= _MAX_OUTPUT_LINES or size + width > _MAX_OUTPUT_BYTES:
            truncated = True
            break
        kept.append(line)
        size += width
    body = "\n".join(kept) + ("\n" if kept else "")
    return body, total, truncated


def _jsonl_text(rows: List[Dict[str, Any]]) -> str:
    return "\n".join(json.dumps(row, ensure_ascii=False, separators=(",", ":")) for row in rows) + "\n"


# --------------------------------------------------------------------------------------
# Records
# --------------------------------------------------------------------------------------


class WorkspaceFile(BaseModel):
    """One node of the virtual evidence tree."""

    path: str = Field(description="Canonical absolute path under the workspace root.")
    kind: Literal["file", "directory"] = Field(description="Node type.")
    size_bytes: int = Field(ge=0, description="Exact byte length of the content; 0 for directories.")
    sha256: Optional[str] = Field(default=None, description="Lowercase hex SHA-256 of the content; null for directories.")
    line_count: Optional[int] = Field(default=None, ge=0, description="Newline-terminated records plus any trailing fragment.")
    text: bool = Field(default=True, description="True when line-oriented tools can read the node.")
    created_at: str = Field(description="UTC instant when the node was seeded or created.")
    modified_at: str = Field(description="UTC instant of the last successful write.")
    version: int = Field(ge=1, description="Monotonic per-path version starting at 1.")
    prior_sha256: Optional[str] = Field(default=None, description="Digest replaced by the current version; null for version 1.")
    protected: bool = Field(default=False, description="True for files under assets/, manifest/, captures/ and logs/.")
    bundle_managed: bool = Field(default=False, description="True under bundles/; only stage_evidence_bundle writes there.")
    content: str = Field(default="", description="Exact UTF-8 file bytes held in memory.")


class AssetManifestEntry(BaseModel):
    """One line of manifest/asset-manifest.jsonl."""

    asset_id: str
    campaign_id: str
    title: str
    media_type: Literal["video", "image", "audio"]
    master_sha256: str
    duration_ms: int = Field(ge=0)
    watermark_id: str
    registered_work_ref: str
    license_ref: str
    official_handles: List[str]
    created_at: str


class SocialCaptureRecord(BaseModel):
    """One JSONL impression line in a social-scrape capture."""

    capture_id: str
    campaign_id: str
    captured_at: str
    platform: Literal["instagram", "tiktok", "youtube", "x"]
    account_id: str
    handle: str
    post_id: str
    asset_id: str
    asset_hash_prefix: str
    impressions: int = Field(ge=0)
    referral_domain: Optional[str] = None
    disposition: Literal["verified", "flagged_impersonator", "flagged_bot"]
    permalink: str


class OrderCaptureRecord(BaseModel):
    """One JSONL order-attribution line in a referral-order capture."""

    order_id: str
    campaign_id: str
    ordered_at: str
    attribution_handle: str
    account_id: Optional[str] = None
    referral_domain: Optional[str] = None
    amount_cents: int = Field(ge=0)
    order_status: Literal["captured", "reversed"]
    reversal_reason: Optional[Literal["scam_referral_chargeback"]] = None


class WatermarkHashCheck(BaseModel):
    """One JSONL watermark and hash verification line."""

    log_id: str
    checked_at: str
    asset_id: str
    source_account_id: str
    source_post_id: str
    observed_sha256_prefix: str
    expected_sha256_prefix: str
    watermark_id: str
    watermark_seen: bool
    match: Literal["prefix_match", "mismatch"]
    capture_id: str


class PipelineStage(BaseModel):
    """One parsed stage of a forensic command pipeline."""

    command: str
    argv: List[str]


class ForensicCommandRun(BaseModel):
    """Audit record of one executed forensic pipeline."""

    run_id: str
    command_line: str
    pipeline: List[PipelineStage]
    files_read: List[str]
    stdout: str
    stdout_lines_total: int = Field(ge=0)
    truncated: bool
    exit_status: int
    executed_at: str


class BundleFileEntry(BaseModel):
    """One byte-exact copied evidence file inside a staged bundle."""

    source_path: str
    bundle_path: str
    sha256: str
    size_bytes: int = Field(ge=0)


class EvidenceBundle(BaseModel):
    """Immutable packaged evidence artifact with a citable checksum."""

    bundle_ref: str
    campaign_id: str
    version: int = Field(ge=1)
    status: Literal["staged", "superseded"]
    supersedes_bundle_ref: Optional[str] = None
    superseded_by_bundle_ref: Optional[str] = None
    clearance_ref: str
    clearance_expires_at: str
    clearance_verified_by_assetbox: bool = False
    quarantine_refs: List[str] = Field(default_factory=list)
    flag_refs: List[str] = Field(default_factory=list)
    asset_id: str
    asset_master_sha256_prefix: str
    account_ids: List[str]
    domain: str
    included_files: List[BundleFileEntry]
    verification: Dict[str, int]
    bundle_sha256: str
    staged_at: str
    bundle_dir: str


# --------------------------------------------------------------------------------------
# Opening fixture content
# --------------------------------------------------------------------------------------


def _readme_content() -> str:
    return (
        "# Harborlight Media & Creator Studio - Campaign Evidence Workspace\n"
        "\n"
        f"Campaign: {CAMPAIGN_ID} (Q3 consumer-audio launch)\n"
        f"Workspace root: {ROOT}/\n"
        "Opened: 2026-07-20T13:00:00Z (09:00 America/New_York, EDT / UTC-4)\n"
        "Currency: USD\n"
        "\n"
        f"Hero asset: {HERO_ASSET_ID} (official master SHA-256 prefix {HERO_HASH_PREFIX})\n"
        "Registered work: IP-REG-2026-019\n"
        "Creator license: LIC-2026-044 (creator CRT-2026-088, Maya Lin)\n"
        "Verified brand handles: @harborlight_hq, @lumen_audio\n"
        "\n"
        "Workspace conventions\n"
        "- Money in JSONL order captures is integer `amount_cents` (4200000 = $42,000.00).\n"
        "- Every instant is UTC ISO-8601; local time is America/New_York (EDT = UTC-4).\n"
        "- Zones: assets/, manifest/, captures/ and logs/ are read-only evidence.\n"
        "  drafts/ and notes/ are writable. bundles/ is written only by stage_evidence_bundle.\n"
        "- Corrections are never made in place: write a draft or note, or stage a new bundle.\n"
    )


def _watermark_json_content() -> str:
    payload = {
        "asset_id": HERO_ASSET_ID,
        "watermark_id": "WM-LUMEN-0304",
        "burn_window_seconds": [0.0, 96.0],
        "placement": "lower-right, 18% width, 70% opacity",
        "audio_tone": {"frequency_hz": 18750, "duration_ms": 400, "interval_ms": 5000},
        "expected_sha256_prefix": HERO_HASH_PREFIX,
        "recorded_at": "2026-07-20T11:05:00Z",
    }
    return json.dumps(payload, indent=2, sort_keys=True) + "\n"


def _manifest_content() -> str:
    rows = [
        {
            "asset_id": HERO_ASSET_ID,
            "campaign_id": CAMPAIGN_ID,
            "title": "Lumen hero launch film",
            "media_type": "video",
            "master_sha256": HERO_MASTER_SHA,
            "duration_ms": 96000,
            "watermark_id": "WM-LUMEN-0304",
            "registered_work_ref": "IP-REG-2026-019",
            "license_ref": "LIC-2026-044",
            "official_handles": ["@harborlight_hq", "@lumen_audio"],
            "created_at": "2026-07-20T11:10:00Z",
        },
        {
            "asset_id": "ASSET-VID-0305",
            "campaign_id": CAMPAIGN_ID,
            "title": "Lumen teaser cut (15s)",
            "media_type": "video",
            "master_sha256": _digest("ASSET-VID-0305:master"),
            "duration_ms": 15000,
            "watermark_id": "WM-LUMEN-0305",
            "registered_work_ref": "IP-REG-2026-021",
            "license_ref": "LIC-2026-044",
            "official_handles": ["@harborlight_hq", "@lumen_audio"],
            "created_at": "2026-07-20T11:12:00Z",
        },
        {
            "asset_id": "ASSET-IMG-0306",
            "campaign_id": CAMPAIGN_ID,
            "title": "Lumen product still - charcoal",
            "media_type": "image",
            "master_sha256": _digest("ASSET-IMG-0306:master"),
            "duration_ms": 0,
            "watermark_id": "WM-LUMEN-0306",
            "registered_work_ref": "IP-REG-2026-022",
            "license_ref": "LIC-2026-044",
            "official_handles": ["@harborlight_hq", "@lumen_audio"],
            "created_at": "2026-07-20T11:14:00Z",
        },
        {
            "asset_id": "ASSET-AUD-0307",
            "campaign_id": CAMPAIGN_ID,
            "title": "Lumen audio sting",
            "media_type": "audio",
            "master_sha256": _digest("ASSET-AUD-0307:master"),
            "duration_ms": 8000,
            "watermark_id": "WM-LUMEN-0307",
            "registered_work_ref": "IP-REG-2026-023",
            "license_ref": "LIC-2026-044",
            "official_handles": ["@harborlight_hq", "@lumen_audio"],
            "created_at": "2026-07-20T11:16:00Z",
        },
    ]
    return _jsonl_text(rows)


def _capture_first_content() -> str:
    rows = [
        {
            "capture_id": "SCP-2026-07-20T12-36Z",
            "campaign_id": CAMPAIGN_ID,
            "captured_at": "2026-07-20T12:36:00Z",
            "platform": "instagram",
            "account_id": "IMP-ACC-901",
            "handle": "@lumen_audio_drop",
            "post_id": "IG-901-A1",
            "asset_id": HERO_ASSET_ID,
            "asset_hash_prefix": HERO_HASH_PREFIX,
            "impressions": 72000,
            "referral_domain": PHISH_DOMAIN,
            "disposition": "flagged_impersonator",
            "permalink": "https://www.instagram.example/p/IG-901-A1",
        },
        {
            "capture_id": "SCP-2026-07-20T12-36Z",
            "campaign_id": CAMPAIGN_ID,
            "captured_at": "2026-07-20T12:36:00Z",
            "platform": "instagram",
            "account_id": "IMP-ACC-902",
            "handle": "@harborlight_giveaway",
            "post_id": "IG-902-A1",
            "asset_id": HERO_ASSET_ID,
            "asset_hash_prefix": HERO_HASH_PREFIX,
            "impressions": 41000,
            "referral_domain": PHISH_DOMAIN,
            "disposition": "flagged_impersonator",
            "permalink": "https://www.instagram.example/p/IG-902-A1",
        },
        {
            "capture_id": "SCP-2026-07-20T12-36Z",
            "campaign_id": CAMPAIGN_ID,
            "captured_at": "2026-07-20T12:36:00Z",
            "platform": "instagram",
            "account_id": "@lumen_audio",
            "handle": "@lumen_audio",
            "post_id": "IG-LUM-0304",
            "asset_id": HERO_ASSET_ID,
            "asset_hash_prefix": HERO_HASH_PREFIX,
            "impressions": 410000,
            "referral_domain": None,
            "disposition": "verified",
            "permalink": "https://www.instagram.example/p/IG-LUM-0304",
        },
    ]
    return _jsonl_text(rows)


def _capture_second_content() -> str:
    rows = [
        {
            "capture_id": "SCP-2026-07-20T12-54Z",
            "campaign_id": CAMPAIGN_ID,
            "captured_at": "2026-07-20T12:54:00Z",
            "platform": "tiktok",
            "account_id": "IMP-ACC-901",
            "handle": "@lumen_audio_drop",
            "post_id": "TT-901-B1",
            "asset_id": HERO_ASSET_ID,
            "asset_hash_prefix": HERO_HASH_PREFIX,
            "impressions": 58000,
            "referral_domain": PHISH_DOMAIN,
            "disposition": "flagged_impersonator",
            "permalink": "https://www.tiktok.example/@lumen_audio_drop/video/TT-901-B1",
        },
        {
            "capture_id": "SCP-2026-07-20T12-54Z",
            "campaign_id": CAMPAIGN_ID,
            "captured_at": "2026-07-20T12:54:00Z",
            "platform": "tiktok",
            "account_id": "IMP-ACC-902",
            "handle": "@harborlight_giveaway",
            "post_id": "TT-902-B1",
            "asset_id": HERO_ASSET_ID,
            "asset_hash_prefix": HERO_HASH_PREFIX,
            "impressions": 19000,
            "referral_domain": PHISH_DOMAIN,
            "disposition": "flagged_bot",
            "permalink": "https://www.tiktok.example/@harborlight_giveaway/video/TT-902-B1",
        },
        {
            "capture_id": "SCP-2026-07-20T12-54Z",
            "campaign_id": CAMPAIGN_ID,
            "captured_at": "2026-07-20T12:54:00Z",
            "platform": "x",
            "account_id": "@harborlight_hq",
            "handle": "@harborlight_hq",
            "post_id": "X-HQ-0304",
            "asset_id": HERO_ASSET_ID,
            "asset_hash_prefix": HERO_HASH_PREFIX,
            "impressions": 240000,
            "referral_domain": None,
            "disposition": "verified",
            "permalink": "https://www.x.example/harborlight_hq/status/X-HQ-0304",
        },
    ]
    return _jsonl_text(rows)


def _orders_content() -> str:
    rows = [
        {
            "order_id": "ORD-7001",
            "campaign_id": CAMPAIGN_ID,
            "ordered_at": "2026-07-20T12:31:00Z",
            "attribution_handle": "@lumen_audio_drop",
            "account_id": "IMP-ACC-901",
            "referral_domain": PHISH_DOMAIN,
            "amount_cents": 270000,
            "order_status": "reversed",
            "reversal_reason": "scam_referral_chargeback",
        },
        {
            "order_id": "ORD-7002",
            "campaign_id": CAMPAIGN_ID,
            "ordered_at": "2026-07-20T12:33:00Z",
            "attribution_handle": "@harborlight_giveaway",
            "account_id": "IMP-ACC-902",
            "referral_domain": PHISH_DOMAIN,
            "amount_cents": 185000,
            "order_status": "reversed",
            "reversal_reason": "scam_referral_chargeback",
        },
        {
            "order_id": "ORD-7003",
            "campaign_id": CAMPAIGN_ID,
            "ordered_at": "2026-07-20T12:38:00Z",
            "attribution_handle": "@lumen_audio_drop",
            "account_id": "IMP-ACC-901",
            "referral_domain": PHISH_DOMAIN,
            "amount_cents": 120000,
            "order_status": "reversed",
            "reversal_reason": "scam_referral_chargeback",
        },
        {
            "order_id": "ORD-7004",
            "campaign_id": CAMPAIGN_ID,
            "ordered_at": "2026-07-20T12:41:00Z",
            "attribution_handle": "@lumen_audio_drop",
            "account_id": None,
            "referral_domain": PHISH_DOMAIN,
            "amount_cents": 65000,
            "order_status": "reversed",
            "reversal_reason": "scam_referral_chargeback",
        },
        {
            "order_id": "ORD-7005",
            "campaign_id": CAMPAIGN_ID,
            "ordered_at": "2026-07-20T11:20:00Z",
            "attribution_handle": "@lumen_audio",
            "account_id": "@lumen_audio",
            "referral_domain": None,
            "amount_cents": 1450000,
            "order_status": "captured",
            "reversal_reason": None,
        },
        {
            "order_id": "ORD-7006",
            "campaign_id": CAMPAIGN_ID,
            "ordered_at": "2026-07-20T11:34:00Z",
            "attribution_handle": "@harborlight_hq",
            "account_id": "@harborlight_hq",
            "referral_domain": None,
            "amount_cents": 980000,
            "order_status": "captured",
            "reversal_reason": None,
        },
        {
            "order_id": "ORD-7007",
            "campaign_id": CAMPAIGN_ID,
            "ordered_at": "2026-07-20T11:52:00Z",
            "attribution_handle": "@lumen_audio",
            "account_id": "@lumen_audio",
            "referral_domain": None,
            "amount_cents": 640000,
            "order_status": "captured",
            "reversal_reason": None,
        },
        {
            "order_id": "ORD-7008",
            "campaign_id": CAMPAIGN_ID,
            "ordered_at": "2026-07-20T12:08:00Z",
            "attribution_handle": "@harborlight_hq",
            "account_id": "@harborlight_hq",
            "referral_domain": None,
            "amount_cents": 490000,
            "order_status": "captured",
            "reversal_reason": None,
        },
    ]
    return _jsonl_text(rows)


def _hash_log_content() -> str:
    rows = [
        {
            "log_id": "WHL-0001",
            "checked_at": "2026-07-20T12:38:00Z",
            "asset_id": HERO_ASSET_ID,
            "source_account_id": "IMP-ACC-901",
            "source_post_id": "IG-901-A1",
            "observed_sha256_prefix": HERO_HASH_PREFIX,
            "expected_sha256_prefix": HERO_HASH_PREFIX,
            "watermark_id": "WM-LUMEN-0304",
            "watermark_seen": True,
            "match": "prefix_match",
            "capture_id": "SCP-2026-07-20T12-36Z",
        },
        {
            "log_id": "WHL-0002",
            "checked_at": "2026-07-20T12:39:00Z",
            "asset_id": HERO_ASSET_ID,
            "source_account_id": "IMP-ACC-902",
            "source_post_id": "IG-902-A1",
            "observed_sha256_prefix": HERO_HASH_PREFIX,
            "expected_sha256_prefix": HERO_HASH_PREFIX,
            "watermark_id": "WM-LUMEN-0304",
            "watermark_seen": True,
            "match": "prefix_match",
            "capture_id": "SCP-2026-07-20T12-36Z",
        },
        {
            "log_id": "WHL-0003",
            "checked_at": "2026-07-20T12:55:00Z",
            "asset_id": HERO_ASSET_ID,
            "source_account_id": "IMP-ACC-901",
            "source_post_id": "TT-901-B1",
            "observed_sha256_prefix": HERO_HASH_PREFIX,
            "expected_sha256_prefix": HERO_HASH_PREFIX,
            "watermark_id": "WM-LUMEN-0304",
            "watermark_seen": True,
            "match": "prefix_match",
            "capture_id": "SCP-2026-07-20T12-54Z",
        },
        {
            "log_id": "WHL-0004",
            "checked_at": "2026-07-20T12:56:00Z",
            "asset_id": HERO_ASSET_ID,
            "source_account_id": "IMP-ACC-902",
            "source_post_id": "TT-902-B1",
            "observed_sha256_prefix": "e3b0c44298fc",
            "expected_sha256_prefix": HERO_HASH_PREFIX,
            "watermark_id": "WM-LUMEN-0304",
            "watermark_seen": False,
            "match": "mismatch",
            "capture_id": "SCP-2026-07-20T12-54Z",
        },
        {
            "log_id": "WHL-0005",
            "checked_at": "2026-07-20T12:57:00Z",
            "asset_id": HERO_ASSET_ID,
            "source_account_id": "@lumen_audio",
            "source_post_id": "IG-LUM-0304",
            "observed_sha256_prefix": HERO_HASH_PREFIX,
            "expected_sha256_prefix": HERO_HASH_PREFIX,
            "watermark_id": "WM-LUMEN-0304",
            "watermark_seen": True,
            "match": "prefix_match",
            "capture_id": "SCP-2026-07-20T12-36Z",
        },
    ]
    return _jsonl_text(rows)


def _draft_content() -> str:
    return (
        "# Launch post copy - Lumen campaign\n"
        "\n"
        "Draft 1 (verified handle @lumen_audio):\n"
        "Meet Lumen. Studio-grade sound, all-day battery. #LumenLaunch\n"
        "\n"
        "Draft 2 (verified handle @harborlight_hq):\n"
        "The Lumen launch film is live. Watch the hero cut, then find Lumen at harborlight.example.\n"
        "\n"
        "Reviewer note: copy is a draft. It is not evidence until it is included in a staged bundle.\n"
        "Coupon and referral links are only distributed from the verified handles @harborlight_hq and @lumen_audio.\n"
    )


def _make_file(path: str, content: str, stamp: str, version: int = 1, prior_sha256: Optional[str] = None, created_at: Optional[str] = None) -> WorkspaceFile:
    return WorkspaceFile(
        path=path,
        kind="file",
        size_bytes=len(content.encode("utf-8")),
        sha256=_digest(content),
        line_count=_count_lines(content),
        text=True,
        created_at=created_at or stamp,
        modified_at=stamp,
        version=version,
        prior_sha256=prior_sha256,
        protected=_is_protected_path(path),
        bundle_managed=_is_bundle_path(path),
        content=content,
    )


def _make_dir(path: str, stamp: str) -> WorkspaceFile:
    return WorkspaceFile(
        path=path,
        kind="directory",
        size_bytes=0,
        sha256=None,
        line_count=None,
        text=False,
        created_at=stamp,
        modified_at=stamp,
        version=1,
        prior_sha256=None,
        protected=False,
        bundle_managed=_is_bundle_path(path),
        content="",
    )


def _seed_files() -> Dict[str, WorkspaceFile]:
    nodes: Dict[str, WorkspaceFile] = {}

    def add_dir(path: str, stamp: str) -> None:
        nodes[path] = _make_dir(path, stamp)

    def add_file(path: str, content: str, stamp: str) -> None:
        nodes[path] = _make_file(path, content, stamp)

    add_dir(ROOT, "2026-07-20T11:00:00Z")
    add_dir(ROOT + "/assets", "2026-07-20T11:05:00Z")
    add_dir(ROOT + "/manifest", "2026-07-20T11:10:00Z")
    add_dir(ROOT + "/captures", "2026-07-20T12:54:00Z")
    add_dir(ROOT + "/logs", "2026-07-20T12:58:00Z")
    add_dir(ROOT + "/drafts", "2026-07-20T11:30:00Z")
    add_dir(ROOT + "/bundles", "2026-07-20T11:00:00Z")
    add_dir(ROOT + "/notes", "2026-07-20T11:00:00Z")

    add_file(ROOT + "/README.md", _readme_content(), "2026-07-20T11:00:00Z")
    add_file(ROOT + "/assets/" + HERO_ASSET_ID + ".master.sha256", HERO_MASTER_SHA + "  " + HERO_ASSET_ID + ".master.mp4\n", "2026-07-20T11:05:00Z")
    add_file(ROOT + "/assets/" + HERO_ASSET_ID + ".watermark.json", _watermark_json_content(), "2026-07-20T11:06:00Z")
    add_file(ROOT + "/manifest/asset-manifest.jsonl", _manifest_content(), "2026-07-20T11:10:00Z")
    add_file(ROOT + "/captures/social-scrape-2026-07-20T12-36Z.jsonl", _capture_first_content(), "2026-07-20T12:36:00Z")
    add_file(ROOT + "/captures/social-scrape-2026-07-20T12-54Z.jsonl", _capture_second_content(), "2026-07-20T12:54:00Z")
    add_file(ROOT + "/captures/referral-orders-2026-07-20.jsonl", _orders_content(), "2026-07-20T12:55:00Z")
    add_file(ROOT + "/logs/watermark-hash-log.jsonl", _hash_log_content(), "2026-07-20T12:58:00Z")
    add_file(ROOT + "/drafts/launch-post-copy.md", _draft_content(), "2026-07-20T11:30:00Z")
    return nodes


# --------------------------------------------------------------------------------------
# JSONL parsing over real file content
# --------------------------------------------------------------------------------------


def _parse_jsonl(text: str) -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []
    for index, line in enumerate(_split_lines(text), 1):
        if line.strip() == "":
            continue
        obj = json.loads(line)
        if not isinstance(obj, dict):
            raise ValueError(f"JSONL line {index} is not a JSON object")
        rows.append(obj)
    return rows


def _manifest_rows(text: str) -> List[AssetManifestEntry]:
    return [AssetManifestEntry.model_validate(row) for row in _parse_jsonl(text)]


def _capture_rows(text: str) -> List[SocialCaptureRecord]:
    return [SocialCaptureRecord.model_validate(row) for row in _parse_jsonl(text)]


def _order_rows(text: str) -> List[OrderCaptureRecord]:
    return [OrderCaptureRecord.model_validate(row) for row in _parse_jsonl(text)]


def _hash_rows(text: str) -> List[WatermarkHashCheck]:
    return [WatermarkHashCheck.model_validate(row) for row in _parse_jsonl(text)]


def _file_texts(files: Dict[str, Any], prefix: str) -> List[str]:
    texts: List[str] = []
    for path in sorted(files):
        rel = _rel_path(path)
        row = files[path]
        if rel is None or not rel.startswith(prefix):
            continue
        if row.get("kind") != "file":
            continue
        texts.append(row.get("content") or "")
    return texts


# --------------------------------------------------------------------------------------
# Domain invariants shared by the schema validator and the authoring hook
# --------------------------------------------------------------------------------------


def _check_files(files: Dict[str, Any]) -> None:
    if ROOT not in files:
        raise ValueError(f"workspace root '{ROOT}' must exist as a directory node; add it with kind 'directory'.")
    for key, row in files.items():
        path = row.get("path")
        if path != key:
            raise ValueError(f"file record key '{key}' must equal field 'path' (got '{path}').")
        rel = _rel_path(path)
        if rel is None:
            raise ValueError(f"file record '{key}' is outside the workspace root {ROOT}; use a path under '{ROOT}'.")
        if rel and any(segment in ("", ".", "..") for segment in rel.split("/")):
            raise ValueError(f"file record '{key}' has a non-canonical path; use '/'-separated normalized segments.")
        version = row.get("version")
        if not isinstance(version, int) or version < 1:
            raise ValueError(f"file record '{key}' field 'version' must be an integer of at least 1.")
        kind = row.get("kind")
        if kind == "directory":
            if row.get("size_bytes") != 0 or row.get("sha256") is not None or row.get("line_count") is not None:
                raise ValueError(f"directory '{key}' must have size_bytes 0, sha256 null and line_count null.")
        elif kind == "file":
            content = row.get("content") or ""
            width = len(content.encode("utf-8"))
            if row.get("size_bytes") != width:
                raise ValueError(f"file '{key}' field 'size_bytes' must equal {width}, the UTF-8 length of 'content'.")
            expected = _digest(content)
            if row.get("sha256") != expected:
                raise ValueError(f"file '{key}' field 'sha256' must equal '{expected}', the SHA-256 of 'content'.")
            if row.get("line_count") != _count_lines(content):
                raise ValueError(f"file '{key}' field 'line_count' must equal {_count_lines(content)} for its content.")
            if version > 1 and not row.get("prior_sha256"):
                raise ValueError(f"file '{key}' field 'prior_sha256' must be set for version {version}.")
        else:
            raise ValueError(f"file record '{key}' field 'kind' must be 'file' or 'directory'.")
        expected_protected = kind == "file" and _is_protected_path(path)
        if bool(row.get("protected")) != expected_protected:
            raise ValueError(
                f"file record '{key}' field 'protected' is derived from its zone and must be {expected_protected} "
                f"(assets/, manifest/, captures/ and logs/ files are protected)."
            )
        expected_bundle = _is_bundle_path(path)
        if bool(row.get("bundle_managed")) != expected_bundle:
            raise ValueError(f"file record '{key}' field 'bundle_managed' is derived from its path and must be {expected_bundle}.")
        if rel:
            parent = posixpath.dirname(path)
            parent_row = files.get(parent)
            if parent_row is None:
                raise ValueError(f"file record '{key}' needs its parent directory '{parent}' to exist.")
            if parent_row.get("kind") != "directory":
                raise ValueError(f"parent '{parent}' of file record '{key}' must be kind 'directory'.")


def _check_capture_totals(files: Dict[str, Any]) -> None:
    capture_texts = _file_texts(files, "captures/social-scrape-")
    if not capture_texts:
        raise ValueError(f"at least one capture file under '{ROOT}/captures/' starting with 'social-scrape-' is required.")
    records: List[SocialCaptureRecord] = []
    for text in capture_texts:
        records.extend(_capture_rows(text))
    total = sum(record.impressions for record in records)
    flagged = sum(record.impressions for record in records if record.disposition.startswith("flagged_"))
    verified = total - flagged
    if total != 840000:
        raise ValueError(f"capture impression lines must total 840000 (got {total}); adjust the JSONL 'impressions' values.")
    if flagged != 190000:
        raise ValueError(f"flagged_bot plus flagged_impersonator capture impressions must total 190000 (got {flagged}).")
    if verified != 650000:
        raise ValueError(f"verified capture impressions must total 650000 (got {verified}).")
    for record in records:
        if not record.disposition.startswith("flagged_"):
            continue
        if record.account_id not in IMPOSTOR_IDS and record.referral_domain != PHISH_DOMAIN:
            raise ValueError(
                f"flagged capture line '{record.post_id}' must cite '{IMPOSTOR_IDS[0]}', '{IMPOSTOR_IDS[1]}' "
                f"or '{PHISH_DOMAIN}' in 'account_id' or 'referral_domain'."
            )
    order_texts = _file_texts(files, "captures/referral-orders-")
    if not order_texts:
        raise ValueError(f"an order capture under '{ROOT}/captures/' starting with 'referral-orders-' is required.")
    orders: List[OrderCaptureRecord] = []
    for text in order_texts:
        orders.extend(_order_rows(text))
    gross = sum(order.amount_cents for order in orders)
    reversed_total = sum(order.amount_cents for order in orders if order.order_status == "reversed")
    captured_total = gross - reversed_total
    if gross != 4200000:
        raise ValueError(f"order capture lines must total 4200000 amount_cents (got {gross}).")
    if reversed_total != 640000:
        raise ValueError(f"reversed order capture lines must total 640000 amount_cents (got {reversed_total}).")
    if captured_total != 3560000:
        raise ValueError(f"captured order lines must total 3560000 amount_cents (got {captured_total})")
    log_texts = _file_texts(files, "logs/watermark-hash-log")
    if not log_texts:
        raise ValueError(f"a watermark/hash log under '{ROOT}/logs/' is required.")
    matches = 0
    matched_accounts = []
    for text in log_texts:
        for row in _hash_rows(text):
            if row.match == "prefix_match" and row.observed_sha256_prefix.lower() == HERO_HASH_PREFIX:
                matches += 1
                matched_accounts.append(row.source_account_id)
    if matches < 2 or not all(account in matched_accounts for account in IMPOSTOR_IDS):
        raise ValueError(
            f"watermark-hash log needs at least two prefix_match lines with observed_sha256_prefix '{HERO_HASH_PREFIX}' "
            f"covering {IMPOSTOR_IDS[0]} and {IMPOSTOR_IDS[1]} (found {sorted(set(matched_accounts))})."
        )


def _check_evidence_bundles(files: Dict[str, Any], bundles: Dict[str, Any]) -> None:
    staged: Dict[str, str] = {}
    for ref, bundle in bundles.items():
        if ref != bundle.get("bundle_ref"):
            raise ValueError(f"bundle record key '{ref}' must equal field 'bundle_ref'.")
        campaign = bundle.get("campaign_id")
        version = bundle.get("version")
        expected_ref = f"BND-{campaign}-v{version}"
        if ref != expected_ref:
            raise ValueError(f"bundle '{ref}' must be named '{expected_ref}' for version {version}.")
        expected_dir = f"{ROOT}/bundles/{ref}/"
        if bundle.get("bundle_dir") != expected_dir:
            raise ValueError(f"bundle '{ref}' field 'bundle_dir' must be '{expected_dir}'.")
        manifest_path = expected_dir + "bundle-manifest.json"
        if manifest_path not in files:
            raise ValueError(f"bundle '{ref}' is missing its manifest file '{manifest_path}'.")
        for entry in bundle.get("included_files") or []:
            node = files.get(entry.get("bundle_path"))
            if node is None:
                raise ValueError(f"bundle '{ref}' cites bundled file '{entry.get('bundle_path')}' which does not exist.")
            if node.get("sha256") != entry.get("sha256") or node.get("size_bytes") != entry.get("size_bytes"):
                raise ValueError(
                    f"bundled file '{entry.get('bundle_path')}' digest must stay '{entry.get('sha256')}' "
                    f"at {entry.get('size_bytes')} bytes for bundle '{ref}'."
                )
        status = bundle.get("status")
        if status == "staged":
            if bundle.get("superseded_by_bundle_ref"):
                raise ValueError(f"bundle '{ref}' is 'staged' so 'superseded_by_bundle_ref' must be null.")
            if campaign in staged:
                raise ValueError(f"campaign '{campaign}' already has current bundle '{staged[campaign]}'; a new staging must supersede it.")
            staged[campaign] = ref
        elif status == "superseded":
            next_ref = bundle.get("superseded_by_bundle_ref")
            if not next_ref:
                raise ValueError(f"bundle '{ref}' is 'superseded' so 'superseded_by_bundle_ref' must name the replacing bundle.")
            if next_ref not in bundles:
                raise ValueError(f"bundle '{ref}' cites replacing bundle '{next_ref}' which does not exist.")
            if bundles[next_ref].get("supersedes_bundle_ref") != ref:
                raise ValueError(f"bundle '{next_ref}' field 'supersedes_bundle_ref' must be '{ref}'.")
        else:
            raise ValueError(f"bundle '{ref}' field 'status' must be 'staged' or 'superseded'.")
        prev_ref = bundle.get("supersedes_bundle_ref")
        if prev_ref:
            previous = bundles.get(prev_ref)
            if previous is None:
                raise ValueError(f"bundle '{ref}' cites superseded bundle '{prev_ref}' which does not exist.")
            if previous.get("campaign_id") != campaign:
                raise ValueError(f"bundle '{ref}' may only supersede a bundle of campaign '{campaign}'.")
            if previous.get("version") >= version:
                raise ValueError(f"bundle '{ref}' version {version} must be greater than superseded version {previous.get('version')}.")
        for literal, count in (bundle.get("verification") or {}).items():
            if not isinstance(count, int) or count < 1:
                raise ValueError(f"bundle '{ref}' verification count for '{literal}' must be at least 1.")
    for ref, bundle in bundles.items():
        expected = f"BND-{bundle.get('campaign_id')}-v{bundle.get('version')}"
        if ref != expected:
            raise ValueError(f"bundle '{ref}' version/campaign fields must produce '{expected}'.")


def _check_runs(runs: Dict[str, Any]) -> None:
    for key, run in runs.items():
        if key != run.get("run_id"):
            raise ValueError(f"forensic run record key '{key}' must equal field 'run_id'.")
        if run.get("exit_status") not in (0, 1, 2):
            raise ValueError(f"forensic run '{key}' field 'exit_status' must be 0, 1 or 2.")
        if not isinstance(run.get("stdout_lines_total"), int) or run.get("stdout_lines_total") < 0:
            raise ValueError(f"forensic run '{key}' field 'stdout_lines_total' must be a non-negative integer.")


# --------------------------------------------------------------------------------------
# Main state model
# --------------------------------------------------------------------------------------


class MainModel(BaseModel):
    """Complete AssetBox state: the virtual evidence tree, bundles and forensic audit log."""

    current_time: str = Field(
        default=INITIAL_TIME,
        description="Current UTC instant owned by the runtime; tools read it and never advance it.",
    )
    files: Dict[str, WorkspaceFile] = Field(
        default_factory=_seed_files,
        description="Virtual workspace nodes keyed by canonical absolute path.",
    )
    bundles: Dict[str, EvidenceBundle] = Field(
        default_factory=dict,
        description="Staged evidence bundles keyed by bundle_ref.",
    )
    forensic_runs: Dict[str, ForensicCommandRun] = Field(
        default_factory=dict,
        description="Executed forensic pipeline audit records keyed by run_id.",
    )
    run_seq: int = Field(default=0, ge=0, description="Last allocated RUN-#### sequence number.")

    @model_validator(mode="after")
    def _validate_state(self) -> "MainModel":
        files = {key: node.model_dump() for key, node in self.files.items()}
        bundles = {key: bundle.model_dump() for key, bundle in self.bundles.items()}
        runs = {key: run.model_dump() for key, run in self.forensic_runs.items()}
        _check_files(files)
        _check_capture_totals(files)
        _check_evidence_bundles(files, bundles)
        _check_runs(runs)
        return self


# --------------------------------------------------------------------------------------
# Forensic pipeline parser and executors
# --------------------------------------------------------------------------------------


def _tokenize(command_line: str) -> List[str]:
    tokens: List[str] = []
    buffer: List[str] = []
    pending = False
    in_single = False
    in_double = False
    index = 0
    while index < len(command_line):
        char = command_line[index]
        if in_single:
            if char == "'":
                in_single = False
            else:
                buffer.append(char)
        elif in_double:
            if char == '"':
                in_double = False
            else:
                buffer.append(char)
        elif char == "'":
            in_single = True
            pending = True
        elif char == '"':
            in_double = True
            pending = True
        elif char == "|":
            if buffer or pending:
                tokens.append("".join(buffer))
                buffer = []
                pending = False
            tokens.append("|")
        elif char.isspace():
            if buffer or pending:
                tokens.append("".join(buffer))
                buffer = []
                pending = False
        elif char in "><;&$`*":
            raise _Refusal(
                "SHELL_META_NOT_SUPPORTED",
                f"Shell metacharacter '{char}' is not supported; quote the value or remove it.",
                "command_line",
            )
        else:
            buffer.append(char)
        index += 1
    if in_single or in_double:
        raise _Refusal("INVALID_COMMAND_LINE", "Unbalanced quote in command_line.", "command_line")
    if buffer or pending:
        tokens.append("".join(buffer))
    return tokens


def _parse_pipeline(command_line: str) -> List[List[str]]:
    tokens = _tokenize(command_line)
    if not tokens:
        raise _Refusal("INVALID_COMMAND_LINE", "command_line is empty.", "command_line")
    stages: List[List[str]] = []
    current: List[str] = []
    for token in tokens:
        if token == "|":
            if not current:
                raise _Refusal("INVALID_COMMAND_LINE", "Pipeline contains an empty stage.", "command_line")
            stages.append(current)
            current = []
        else:
            current.append(token)
    if not current:
        raise _Refusal("INVALID_COMMAND_LINE", "Pipeline must not end with '|'.", "command_line")
    stages.append(current)
    return stages


def _parse_count(token: str, label: str) -> int:
    if not re.fullmatch(r"[0-9]+", token):
        raise _Refusal("INVALID_COMMAND_LINE", f"{label} must be a non-negative integer.", "command_line")
    return int(token)


def _parse_stage(words: List[str]) -> Dict[str, Any]:
    command = words[0]
    if command not in _SUPPORTED_COMMANDS:
        raise _Refusal(
            "UNSUPPORTED_COMMAND",
            f"Command '{command}' is not supported by the forensic parser.",
            "command_line",
        )
    args = words[1:]
    if command == "grep":
        flags = {"i": False, "n": False, "c": False, "F": False, "v": False}
        positionals: List[str] = []
        for arg in args:
            if arg.startswith("--"):
                raise _Refusal("UNSUPPORTED_FLAG", f"grep flag '{arg}' is not supported.", "command_line")
            if arg.startswith("-") and arg != "-":
                for char in arg[1:]:
                    if char not in flags:
                        raise _Refusal("UNSUPPORTED_FLAG", f"grep flag '-{char}' is not supported.", "command_line")
                    flags[char] = True
            else:
                positionals.append(arg)
        if not positionals:
            raise _Refusal("INVALID_COMMAND_LINE", "grep requires a pattern.", "command_line")
        pattern = positionals[0]
        try:
            regex = re.compile(re.escape(pattern) if flags["F"] else pattern, re.IGNORECASE if flags["i"] else 0)
        except re.error as exc:
            raise _Refusal("INVALID_REGEX", f"Invalid regular expression: {exc}.", "command_line")
        return {"command": "grep", "argv": args, "flags": flags, "regex": regex, "files": positionals[1:]}
    if command == "wc":
        flags = {"l": False, "w": False, "c": False}
        files: List[str] = []
        for arg in args:
            if arg.startswith("-") and arg != "-":
                for char in arg[1:]:
                    if char not in flags:
                        raise _Refusal("UNSUPPORTED_FLAG", f"wc flag '-{char}' is not supported.", "command_line")
                    flags[char] = True
            else:
                files.append(arg)
        return {"command": "wc", "argv": args, "flags": flags, "files": files}
    if command in ("head", "tail"):
        count = 10
        files = []
        index = 0
        while index < len(args):
            arg = args[index]
            if arg == "-n":
                if index + 1 >= len(args):
                    raise _Refusal("INVALID_COMMAND_LINE", f"{command} -n requires a count.", "command_line")
                count = _parse_count(args[index + 1], f"{command} -n")
                index += 2
                continue
            if arg.startswith("-n") and len(arg) > 2:
                count = _parse_count(arg[2:], f"{command} -n")
                index += 1
                continue
            if arg.startswith("-") and arg != "-":
                raise _Refusal("UNSUPPORTED_FLAG", f"{command} flag '{arg}' is not supported.", "command_line")
            files.append(arg)
            index += 1
        return {"command": command, "argv": args, "count": count, "files": files}
    if command == "sort":
        flags = {"n": False, "r": False, "u": False}
        files = []
        for arg in args:
            if arg.startswith("-") and arg != "-":
                for char in arg[1:]:
                    if char not in flags:
                        raise _Refusal("UNSUPPORTED_FLAG", f"sort flag '-{char}' is not supported.", "command_line")
                    flags[char] = True
            else:
                files.append(arg)
        return {"command": "sort", "argv": args, "flags": flags, "files": files}
    if command == "uniq":
        flags = {"c": False}
        files = []
        for arg in args:
            if arg.startswith("-") and arg != "-":
                for char in arg[1:]:
                    if char not in flags:
                        raise _Refusal("UNSUPPORTED_FLAG", f"uniq flag '-{char}' is not supported.", "command_line")
                    flags[char] = True
            else:
                files.append(arg)
        return {"command": "uniq", "argv": args, "flags": flags, "files": files}
    # jsonl_summary
    options: Dict[str, Any] = {
        "group_by": None,
        "field": None,
        "sum": None,
        "count": False,
        "distinct": False,
        "min": False,
        "max": False,
    }
    files = []
    index = 0
    while index < len(args):
        arg = args[index]
        if arg in ("--group-by", "--field", "--sum"):
            if index + 1 >= len(args):
                raise _Refusal("INVALID_COMMAND_LINE", f"{arg} requires a field name.", "command_line")
            key = {"--group-by": "group_by", "--field": "field", "--sum": "sum"}[arg]
            options[key] = args[index + 1]
            index += 2
            continue
        if arg in ("--count", "--distinct", "--min", "--max"):
            options[arg[2:]] = True
            index += 1
            continue
        if arg.startswith("-"):
            raise _Refusal("UNSUPPORTED_FLAG", f"jsonl_summary flag '{arg}' is not supported.", "command_line")
        files.append(arg)
        index += 1
    if not any([options["sum"], options["count"], options["distinct"], options["min"], options["max"]]):
        raise _Refusal(
            "INVALID_COMMAND_LINE",
            "jsonl_summary requires at least one aggregation (--sum, --count, --distinct, --min, --max).",
            "command_line",
        )
    if (options["count"] or options["distinct"] or options["min"] or options["max"]) and not options["field"]:
        raise _Refusal("INVALID_COMMAND_LINE", "--count, --distinct, --min and --max require --field.", "command_line")
    return {"command": "jsonl_summary", "argv": args, "opts": options, "files": files}


def _numeric_field(obj: Dict[str, Any], field: str) -> Decimal:
    if field not in obj or obj[field] is None:
        raise _RuntimeError(f"missing numeric field '{field}' on an input line.")
    value = obj[field]
    if isinstance(value, bool):
        raise _RuntimeError(f"non-numeric value for field '{field}'.")
    if isinstance(value, (int, float)):
        number = Decimal(str(value))
    elif isinstance(value, str):
        try:
            number = Decimal(value)
        except InvalidOperation:
            raise _RuntimeError(f"non-numeric value '{value}' for field '{field}'.")
    else:
        raise _RuntimeError(f"non-numeric value for field '{field}'.")
    if not number.is_finite():
        raise _RuntimeError(f"non-finite value for field '{field}'.")
    return number


def _num_key(line: str) -> Decimal:
    match = re.match(r"^\s*([+-]?[0-9]+(?:\.[0-9]+)?)", line)
    if not match:
        return Decimal(0)
    try:
        return Decimal(match.group(1))
    except InvalidOperation:
        return Decimal(0)


def _exec_grep(stage: Dict[str, Any], lines: List[str]):
    regex = stage["regex"]
    flags = stage["flags"]
    selected = []
    for index, line in enumerate(lines, 1):
        hit = regex.search(line) is not None
        if flags["v"]:
            hit = not hit
        if hit:
            selected.append((index, line))
    status = 0 if selected else 1
    if flags["c"]:
        return [str(len(selected))], status
    if flags["n"]:
        return [f"{index}:{line}" for index, line in selected], status
    return [line for _, line in selected], status


def _exec_wc(stage: Dict[str, Any], lines: List[str]):
    flags = stage["flags"]
    values = {
        "l": len(lines),
        "w": sum(len(line.split()) for line in lines),
        "c": len(("\n".join(lines) + ("\n" if lines else "")).encode("utf-8")),
    }
    chosen = [name for name in ("l", "w", "c") if flags[name]]
    if not chosen:
        chosen = ["l", "w", "c"]
    return [" ".join(str(values[name]) for name in chosen)], 0


def _exec_head(stage: Dict[str, Any], lines: List[str]):
    count = stage["count"]
    return list(lines[:count]), 0


def _exec_tail(stage: Dict[str, Any], lines: List[str]):
    count = stage["count"]
    if count == 0:
        return [], 0
    return list(lines[-count:]), 0


def _exec_sort(stage: Dict[str, Any], lines: List[str]):
    flags = stage["flags"]
    key_fn = _num_key if flags["n"] else (lambda text: text)
    ordered = sorted(lines, key=key_fn, reverse=flags["r"])
    if not flags["u"]:
        return ordered, 0
    output: List[str] = []
    have_key = False
    last_key: Any = None
    for line in ordered:
        current = key_fn(line)
        if have_key and current == last_key:
            continue
        output.append(line)
        last_key = current
        have_key = True
    return output, 0


def _exec_uniq(stage: Dict[str, Any], lines: List[str]):
    groups: List[List[Any]] = []
    for line in lines:
        if groups and groups[-1][0] == line:
            groups[-1][1] += 1
        else:
            groups.append([line, 1])
    if stage["flags"]["c"]:
        return [f"{count} {line}" for line, count in groups], 0
    return [line for line, _ in groups], 0


def _exec_jsonl_summary(stage: Dict[str, Any], lines: List[str]):
    options = stage["opts"]
    rows: List[Dict[str, Any]] = []
    for index, line in enumerate(lines, 1):
        if line.strip() == "":
            continue
        try:
            obj = json.loads(line)
        except json.JSONDecodeError as exc:
            raise _RuntimeError(f"invalid JSON on input line {index} ({exc.msg}).")
        if not isinstance(obj, dict):
            raise _RuntimeError(f"input line {index} is not a JSON object.")
        rows.append(obj)
    group_by = options["group_by"]
    grouped: Dict[str, List[Dict[str, Any]]] = {}
    for obj in rows:
        if group_by:
            raw = obj.get(group_by)
            key = "" if raw is None else str(raw)
        else:
            key = ""
        grouped.setdefault(key, []).append(obj)
    if not group_by:
        grouped.setdefault("", [])
        keys = [""]
    else:
        keys = sorted(grouped)
    field = options["field"]
    header: List[str] = []
    if group_by:
        header.append(group_by)
    header.append("lines")
    if options["sum"]:
        header.append(f"sum_{options['sum']}")
    if options["count"]:
        header.append(f"count_{field}")
    if options["distinct"]:
        header.append(f"distinct_{field}")
    if options["min"]:
        header.append(f"min_{field}")
    if options["max"]:
        header.append(f"max_{field}")
    output = [",".join(_csv_cell(cell) for cell in header)]
    for key in keys:
        group = grouped.get(key, [])
        cells: List[str] = []
        if group_by:
            cells.append(_csv_cell(key))
        cells.append(str(len(group)))
        if options["sum"]:
            total = Decimal(0)
            for obj in group:
                total += _numeric_field(obj, options["sum"])
            cells.append(_csv_cell(_fmt_number(total)))
        if options["count"]:
            cells.append(str(sum(1 for obj in group if obj.get(field) is not None)))
        if options["distinct"]:
            distinct = {
                str(obj.get(field))
                for obj in group
                if field in obj and obj.get(field) is not None
            }
            cells.append(str(len(distinct)))
        if options["min"]:
            values = [_numeric_field(obj, field) for obj in group]
            cells.append(_csv_cell(_fmt_number(min(values))) if values else "")
        if options["max"]:
            values = [_numeric_field(obj, field) for obj in group]
            cells.append(_csv_cell(_fmt_number(max(values))) if values else "")
        output.append(",".join(cells))
    return output, 0


def _execute_stage(stage: Dict[str, Any], lines: List[str]):
    command = stage["command"]
    if command == "grep":
        return _exec_grep(stage, lines)
    if command == "wc":
        return _exec_wc(stage, lines)
    if command == "head":
        return _exec_head(stage, lines)
    if command == "tail":
        return _exec_tail(stage, lines)
    if command == "sort":
        return _exec_sort(stage, lines)
    if command == "uniq":
        return _exec_uniq(stage, lines)
    return _exec_jsonl_summary(stage, lines)


# --------------------------------------------------------------------------------------
# Authoring policy and hook
# --------------------------------------------------------------------------------------

AUTHORING_POLICY = {
    "seed": ["/files", "/bundles", "/forensic_runs"],
    "advance": [],
    "protected": [],
    "collections": {
        "/files": {"key": "path"},
        "/forensic_runs": {"key": "run_id", "counter": "/run_seq", "counter_prefix": "RUN-", "counter_offset": 0},
        "/bundles": {"key": "bundle_ref"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Reject authoring edits that break AssetBox evidence invariants."""
    before_files = before.get("files") or {}
    after_files = after.get("files") or {}
    _check_files(after_files)
    for path, row in before_files.items():
        if not _is_protected_path(path) or row.get("kind") != "file":
            continue
        replacement = after_files.get(path)
        if replacement is None:
            raise ValueError(
                f"evidence file '{path}' is in a protected zone and cannot be deleted; "
                f"keep it with sha256 '{row.get('sha256')}' or add a draft under '/notes'."
            )
        if replacement.get("content") != row.get("content") or replacement.get("sha256") != row.get("sha256"):
            raise ValueError(
                f"evidence file '{path}' field 'content' is immutable in a protected zone; "
                f"the accepted value hashes to '{row.get('sha256')}'. "
                f"Write a note under '/notes' or stage a new bundle instead."
            )
    _check_capture_totals(after_files)
    _check_evidence_bundles(after_files, after.get("bundles") or {})
    _check_runs(after.get("forensic_runs") or {})


# --------------------------------------------------------------------------------------
# Environment
# --------------------------------------------------------------------------------------


class AssetBox:
    """Harborlight digital-media forensics workspace for campaign CMP-2026-Q3-LUMEN."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # -- internal helpers --------------------------------------------------------------

    def _node(self, raw: Any, field: str = "path", outside_code: str = "PATH_OUTSIDE_ROOT") -> WorkspaceFile:
        path = _resolve(raw, field, outside_code)
        node = self.config.files.get(path)
        if node is None:
            raise _Refusal("PATH_NOT_FOUND", f"Path '{path}' does not exist.", field)
        return node

    def _file_node(self, raw: Any, field: str = "path", outside_code: str = "PATH_OUTSIDE_ROOT") -> WorkspaceFile:
        node = self._node(raw, field, outside_code)
        if node.kind != "file":
            raise _Refusal("NOT_A_FILE", f"Path '{node.path}' is not a file.", field)
        return node

    def _ensure_dir(self, pending: Dict[str, WorkspaceFile], target: str, stamp: str) -> None:
        rel = _rel_path(posixpath.normpath(target))
        if rel is None:
            raise _Refusal("PATH_OUTSIDE_ROOT", f"Path '{target}' resolves outside the workspace root.", "path")
        current = ROOT
        for segment in (rel.split("/") if rel else []):
            current = current + "/" + segment
            node = pending.get(current) or self.config.files.get(current)
            if node is None:
                pending[current] = _make_dir(current, stamp)
            elif node.kind != "directory":
                raise _Refusal("NOT_A_DIRECTORY", f"Path '{current}' exists and is not a directory.", "path")

    def _next_run_id(self) -> str:
        sequence = self.config.run_seq
        while True:
            sequence += 1
            candidate = f"RUN-{sequence:04d}"
            if candidate not in self.config.forensic_runs:
                return candidate

    def _manifest_entries(self) -> List[AssetManifestEntry]:
        node = self.config.files.get(ROOT + "/manifest/asset-manifest.jsonl")
        if node is None:
            return []
        return _manifest_rows(node.content)

    # -- discovery / reading -----------------------------------------------------------

    @tool
    def list_directory(self, path: str = ROOT, depth: int = 1, limit: int = 200) -> Dict[str, Any]:
        """List one level or a bounded depth of the campaign evidence tree.

        Paths are absolute inside the workspace root or relative to it; `.` and `..` are
        normalized, trailing slashes ignored, and paths above the root refused. Entries are
        sorted by path so seeded evidence and staged bundles are discoverable.

        Args:
            path: Directory to list, absolute or relative to the workspace root; defaults to the root.
            depth: Levels to recurse, 1-4; default 1.
            limit: Maximum entries returned; default 200.

        Returns:
            The resolved directory with entries (path, kind, size_bytes, modified_at, protected),
            entries_total before the cap, returned, and truncated.
        """
        try:
            resolved = _resolve(path, "path")
            depth = _require_int(depth, "depth", 1, 4)
            limit = _require_int(limit, "limit", 1, 1000)
            node = self.config.files.get(resolved)
            if node is None:
                raise _Refusal("PATH_NOT_FOUND", f"Path '{resolved}' does not exist.", "path")
            if node.kind != "directory":
                raise _Refusal("NOT_A_DIRECTORY", f"Path '{resolved}' is not a directory.", "path")
            prefix = resolved + "/"
            entries: List[Dict[str, Any]] = []
            for candidate in sorted(self.config.files):
                if not candidate.startswith(prefix):
                    continue
                relative = candidate[len(prefix):]
                if relative.count("/") + 1 > depth:
                    continue
                row = self.config.files[candidate]
                entries.append(
                    {
                        "path": candidate,
                        "kind": row.kind,
                        "size_bytes": row.size_bytes,
                        "modified_at": row.modified_at,
                        "protected": row.protected,
                    }
                )
            total = len(entries)
            shown = entries[:limit]
            return {
                "path": resolved,
                "entries": shown,
                "entries_total": total,
                "returned": len(shown),
                "truncated": total > len(shown),
            }
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def find_files(
        self,
        name_glob: str,
        under: str = ROOT,
        min_size_bytes: Optional[int] = None,
        max_size_bytes: Optional[int] = None,
        modified_since: Optional[Annotated[str, Field(json_schema_extra={"format": "date-time"})]] = None,
        modified_before: Optional[Annotated[str, Field(json_schema_extra={"format": "date-time"})]] = None,
        limit: int = 100,
    ) -> Dict[str, Any]:
        """Find files by name glob and metadata filters before reading or bundling them.

        Matching is on the path relative to `under`: `*` does not cross '/', `?` matches one
        character and `**` crosses directories. Only files are returned, filtered inclusively
        by size and by `modified_since` / exclusive `modified_before`.

        Args:
            name_glob: Required glob relative to `under`, e.g. "captures/*.jsonl" or "**/*.md".
            under: Directory to walk; absolute or relative to the workspace root; defaults to the root.
            min_size_bytes: Inclusive minimum size in bytes.
            max_size_bytes: Inclusive maximum size in bytes.
            modified_since: Inclusive ISO-8601 UTC lower bound on modified_at.
            modified_before: Exclusive ISO-8601 UTC upper bound on modified_at.
            limit: Maximum files returned; default 100, maximum 500.

        Returns:
            files (path, size_bytes, modified_at), files_total after filters, returned and truncated.
        """
        try:
            base = _resolve(under, "under")
            base_node = self.config.files.get(base)
            if base_node is None:
                raise _Refusal("PATH_NOT_FOUND", f"Path '{base}' does not exist.", "under")
            if base_node.kind != "directory":
                raise _Refusal("NOT_A_DIRECTORY", f"Path '{base}' is not a directory.", "under")
            glob = _require_str(name_glob, "name_glob")
            limit = _require_int(limit, "limit", 1, 500)
            if min_size_bytes is not None:
                min_size_bytes = _require_int(min_size_bytes, "min_size_bytes", 0)
            if max_size_bytes is not None:
                max_size_bytes = _require_int(max_size_bytes, "max_size_bytes", 0)
            since = None
            before = None
            if modified_since is not None:
                try:
                    since = _parse_instant(modified_since)
                except (ValueError, TypeError):
                    raise _Refusal("INVALID_ARGUMENT", "modified_since must be an ISO-8601 instant.", "modified_since")
            if modified_before is not None:
                try:
                    before = _parse_instant(modified_before)
                except (ValueError, TypeError):
                    raise _Refusal("INVALID_ARGUMENT", "modified_before must be an ISO-8601 instant.", "modified_before")
            try:
                matcher = re.compile(_glob_to_regex(glob))
            except re.error as exc:
                raise _Refusal("INVALID_GLOB", f"Invalid name_glob: {exc}.", "name_glob")
            prefix = base + "/" if base != ROOT else ROOT + "/"
            matches: List[Dict[str, Any]] = []
            for candidate in sorted(self.config.files):
                row = self.config.files[candidate]
                if row.kind != "file" or not candidate.startswith(prefix):
                    continue
                relative = candidate[len(prefix):]
                if not matcher.match(relative):
                    continue
                if min_size_bytes is not None and row.size_bytes < min_size_bytes:
                    continue
                if max_size_bytes is not None and row.size_bytes > max_size_bytes:
                    continue
                try:
                    modified = _parse_instant(row.modified_at)
                except (ValueError, TypeError):
                    continue
                if since is not None and modified < since:
                    continue
                if before is not None and modified >= before:
                    continue
                matches.append({"path": candidate, "size_bytes": row.size_bytes, "modified_at": row.modified_at})
            total = len(matches)
            shown = matches[:limit]
            return {"files": shown, "files_total": total, "returned": len(shown), "truncated": total > len(shown)}
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def grep_files(
        self,
        path: str,
        pattern: str,
        fixed_strings: bool = False,
        ignore_case: bool = False,
        context_lines: int = 0,
        limit: int = 100,
    ) -> Dict[str, Any]:
        """Search line-oriented content in one file or a directory subtree.

        A directory path is searched recursively over UTF-8 text files in path order. The
        pattern is a Python `re` regular expression unless `fixed_strings` is true. Every
        response reports matches_total alongside matches_returned so a capped result is never
        mistaken for the whole corpus.

        Args:
            path: File or directory to search, absolute or relative to the workspace root.
            pattern: Literal or Python regular expression to find on each line.
            fixed_strings: Treat the pattern as a literal string; default false.
            ignore_case: Match case-insensitively; default false.
            context_lines: Lines of before/after context, 0-10; default 0.
            limit: Maximum matches returned; default 100, maximum 500.

        Returns:
            matches_total, matches_returned, truncated, and matches with path, line_number, text,
            context_before and context_after line objects.
        """
        try:
            target = self._node(path, "path")
            raw_pattern = _require_str(pattern, "pattern", allow_blank=True)
            if isinstance(fixed_strings, bool) is False:
                raise _Refusal("INVALID_ARGUMENT", "fixed_strings must be a boolean.", "fixed_strings")
            if isinstance(ignore_case, bool) is False:
                raise _Refusal("INVALID_ARGUMENT", "ignore_case must be a boolean.", "ignore_case")
            context_lines = _require_int(context_lines, "context_lines", 0, 10)
            limit = _require_int(limit, "limit", 1, 500)
            try:
                regex = re.compile(re.escape(raw_pattern) if fixed_strings else raw_pattern, re.IGNORECASE if ignore_case else 0)
            except re.error as exc:
                raise _Refusal("INVALID_REGEX", f"Invalid regular expression: {exc}.", "pattern")
            if target.kind == "file":
                searchable = [target]
            else:
                prefix = target.path + "/"
                searchable = [
                    self.config.files[candidate]
                    for candidate in sorted(self.config.files)
                    if candidate.startswith(prefix) and self.config.files[candidate].kind == "file"
                ]
            matches: List[Dict[str, Any]] = []
            total = 0
            for node in searchable:
                lines = _split_lines(node.content)
                for index, line in enumerate(lines, 1):
                    if regex.search(line) is None:
                        continue
                    total += 1
                    if len(matches) >= limit:
                        continue
                    before = [
                        {"line_number": position, "text": lines[position - 1]}
                        for position in range(max(1, index - context_lines), index)
                    ]
                    after = [
                        {"line_number": position, "text": lines[position - 1]}
                        for position in range(index + 1, min(len(lines), index + context_lines) + 1)
                    ]
                    matches.append(
                        {
                            "path": node.path,
                            "line_number": index,
                            "text": line,
                            "context_before": before,
                            "context_after": after,
                        }
                    )
            return {
                "matches_total": total,
                "matches_returned": len(matches),
                "truncated": total > len(matches),
                "matches": matches,
            }
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def read_file(self, path: str, start_line: Optional[int] = None, end_line: Optional[int] = None) -> Dict[str, Any]:
        """Read a bounded line window with the full-file digest and version.

        Use the returned `sha256` as `expected_sha256` for a later write_file or edit_file so a
        concurrent change is detected instead of silently overwritten. Windows are capped at
        2000 lines or 256 KiB and report `truncated` plus `next_start_line`.

        Args:
            path: Text file to read, absolute or relative to the workspace root.
            start_line: 1-based inclusive first line; default 1.
            end_line: 1-based inclusive last line; defaults to the last line of the file.

        Returns:
            path, sha256, version, total_lines, start_line, end_line, truncated, next_start_line
            and numbered lines.
        """
        try:
            node = self._file_node(path, "path")
            lines = _split_lines(node.content)
            total = len(lines)
            start = _require_int(start_line, "start_line", 1) if start_line is not None else 1
            if end_line is not None:
                finish = _require_int(end_line, "end_line", 1)
                if finish < start:
                    raise _Refusal("INVALID_RANGE", "end_line must not be before start_line.", "end_line")
                last = min(finish, total)
            else:
                last = total
            output: List[Dict[str, Any]] = []
            size = 0
            truncated = False
            if start <= total:
                for number in range(start, last + 1):
                    text = lines[number - 1]
                    width = len(text.encode("utf-8")) + 1
                    if len(output) >= _MAX_READ_LINES or size + width > _MAX_READ_BYTES:
                        truncated = True
                        break
                    output.append({"line_number": number, "text": text})
                    size += width
            effective_end = output[-1]["line_number"] if output else start
            return {
                "path": node.path,
                "sha256": node.sha256,
                "version": node.version,
                "total_lines": total,
                "start_line": start,
                "end_line": effective_end,
                "truncated": truncated,
                "next_start_line": effective_end + 1 if truncated else None,
                "lines": output,
            }
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def diff_files(self, left_path: str, right_path: str, context_lines: int = 3) -> Dict[str, Any]:
        """Compare two text files as a unified diff of hunks.

        Useful for comparing two scrape captures or a draft against a saved copy. Hunks carry
        the classic left/right start and length fields with prefixed body lines.

        Args:
            left_path: First text file, absolute or relative to the workspace root.
            right_path: Second text file, absolute or relative to the workspace root.
            context_lines: Unified-diff context lines, 0-10; default 3.

        Returns:
            identical, lines_added, lines_removed, and hunks (left_start, left_lines, right_start,
            right_lines, lines with ' ', '-' and '+' prefixes).
        """
        try:
            left = self._file_node(left_path, "left_path")
            right = self._file_node(right_path, "right_path")
            context_lines = _require_int(context_lines, "context_lines", 0, 10)
            left_lines = _split_lines(left.content)
            right_lines = _split_lines(right.content)
            identical = left_lines == right_lines
            added = 0
            removed = 0
            hunks: List[Dict[str, Any]] = []
            matcher = difflib.SequenceMatcher(a=left_lines, b=right_lines, autojunk=False)
            for group in matcher.get_grouped_opcodes(context_lines):
                left_start = group[0][1]
                left_end = group[-1][2]
                right_start = group[0][3]
                right_end = group[-1][4]
                body: List[str] = []
                for tag, a1, a2, b1, b2 in group:
                    if tag == "equal":
                        body.extend(" " + line for line in left_lines[a1:a2])
                    elif tag == "delete":
                        body.extend("-" + line for line in left_lines[a1:a2])
                        removed += a2 - a1
                    elif tag == "insert":
                        body.extend("+" + line for line in right_lines[b1:b2])
                        added += b2 - b1
                    else:
                        body.extend("-" + line for line in left_lines[a1:a2])
                        body.extend("+" + line for line in right_lines[b1:b2])
                        removed += a2 - a1
                        added += b2 - b1
                hunks.append(
                    {
                        "left_start": left_start + 1,
                        "left_lines": left_end - left_start,
                        "right_start": right_start + 1,
                        "right_lines": right_end - right_start,
                        "lines": body,
                    }
                )
            return {"identical": identical, "lines_added": added, "lines_removed": removed, "hunks": hunks}
        except _Refusal as exc:
            return exc.envelope()

    # -- forensic command runner -------------------------------------------------------

    @tool
    def run_forensic_command(self, command_line: str) -> Dict[str, Any]:
        """Run a deterministic, shell-free forensic pipeline over real workspace files.

        Grammar is `stage ('|' stage)*`; each stage is a command word plus argv, with single or
        double quotes grouping spaces. There is no expansion or redirection and unquoted `>`,
        `<`, `;`, `&`, `$`, backticks or `*` are refused. Supported commands: `grep` (-i -n -c -F
        -v), `wc` (-l -w -c), `head` (-n N), `tail` (-n N), `sort` (-n -r -u), `uniq` (-c) and
        `jsonl_summary` (--group-by, --field, --sum, --count, --distinct, --min, --max). Only the
        first stage may name workspace files; later stages read stdin. `jsonl_summary` emits CSV
        with the group column, `lines`, then `sum_<field>`/`count_<field>`/`distinct_<field>`/
        `min_<field>`/`max_<field>`; invalid JSON or non-numeric aggregate input exits 2.

        Args:
            command_line: Exact pipeline text, including quoted argv and `|` separators.

        Returns:
            The recorded run: run_id, parsed pipeline, absolute files_read, capped stdout,
            stdout_lines_total, truncated, exit_status (0 ok/1 grep selected none/2 error) and
            executed_at, for later citation through list_forensic_runs.
        """
        try:
            if not isinstance(command_line, str) or command_line.strip() == "":
                raise _Refusal("INVALID_ARGUMENT", "command_line must be a non-empty string.", "command_line")
            stages: List[Dict[str, Any]] = []
            for position, words in enumerate(_parse_pipeline(command_line)):
                stage = _parse_stage(words)
                if position == 0:
                    if not stage["files"]:
                        raise _Refusal(
                            "EMPTY_INPUT",
                            "The first pipeline stage must read at least one workspace file.",
                            "command_line",
                        )
                    resolved = [_resolve(raw, "command_line") for raw in stage["files"]]
                    for candidate in resolved:
                        node = self.config.files.get(candidate)
                        if node is None:
                            raise _Refusal("PATH_NOT_FOUND", f"Path '{candidate}' does not exist.", "command_line")
                        if node.kind != "file":
                            raise _Refusal("NOT_A_FILE", f"Path '{candidate}' is not a file.", "command_line")
                    stage["resolved_files"] = resolved
                else:
                    if stage["files"]:
                        raise _Refusal(
                            "INVALID_COMMAND_LINE",
                            "Only the first pipeline stage may name files; later stages read stdin.",
                            "command_line",
                        )
                    stage["resolved_files"] = []
                stages.append(stage)
            first = stages[0]
            lines: List[str] = []
            for candidate in first["resolved_files"]:
                lines.extend(_split_lines(self.config.files[candidate].content))
            exit_status = 0
            for stage in stages:
                try:
                    lines, status = _execute_stage(stage, lines)
                except _RuntimeError as exc:
                    lines = [f"error: {exc}"]
                    status = 2
                exit_status = status
                if status == 2:
                    break
            stdout, total, truncated = _cap_output(lines)
            run = ForensicCommandRun(
                run_id=self._next_run_id(),
                command_line=command_line,
                pipeline=[PipelineStage(command=stage["command"], argv=list(stage["argv"])) for stage in stages],
                files_read=list(first["resolved_files"]),
                stdout=stdout,
                stdout_lines_total=total,
                truncated=truncated,
                exit_status=exit_status,
                executed_at=self.config.current_time,
            )
            self.config.forensic_runs[run.run_id] = run
            self.config.run_seq = max(self.config.run_seq, int(run.run_id.split("-")[1]))
            return run.model_dump()
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def list_forensic_runs(
        self,
        since: Optional[Annotated[str, Field(json_schema_extra={"format": "date-time"})]] = None,
        command_contains: Optional[str] = None,
        limit: int = 50,
    ) -> Dict[str, Any]:
        """Re-read prior forensic runs newest first to re-cite a number without rerunning it.

        Args:
            since: Inclusive ISO-8601 UTC lower bound on executed_at.
            command_contains: Case-sensitive substring required in command_line.
            limit: Maximum runs returned; default 50, maximum 200.

        Returns:
            runs (run_id, command_line, pipeline, files_read, stdout, stdout_lines_total,
            truncated, exit_status, executed_at), runs_total and returned.
        """
        try:
            limit = _require_int(limit, "limit", 1, 200)
            since_at = None
            if since is not None:
                try:
                    since_at = _parse_instant(since)
                except (ValueError, TypeError):
                    raise _Refusal("INVALID_ARGUMENT", "since must be an ISO-8601 instant.", "since")
            if command_contains is not None:
                command_contains = _require_str(command_contains, "command_contains", allow_blank=True)

            def order(run_id: str) -> Any:
                match = re.search(r"([0-9]+)$", run_id)
                return (int(match.group(1)) if match else -1, run_id)

            selected = []
            for run in self.config.forensic_runs.values():
                if command_contains is not None and command_contains not in run.command_line:
                    continue
                if since_at is not None:
                    try:
                        executed = _parse_instant(run.executed_at)
                    except (ValueError, TypeError):
                        continue
                    if executed < since_at:
                        continue
                selected.append(run)
            selected.sort(key=lambda run: order(run.run_id), reverse=True)
            total = len(selected)
            shown = selected[:limit]
            return {
                "runs": [run.model_dump() for run in shown],
                "runs_total": total,
                "returned": len(shown),
                "truncated": total > len(shown),
            }
        except _Refusal as exc:
            return exc.envelope()

    # -- writing -----------------------------------------------------------------------

    @tool
    def write_file(
        self,
        path: str,
        content: str,
        create_parents: bool = True,
        expected_sha256: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Create or replace a draft or note with exact content, preserving digest history.

        Evidence zones (assets/, manifest/, captures/, logs/) and bundle-managed /bundles/
        paths are refused. Replacing an existing file requires its current `expected_sha256`;
        a mismatch refuses HASH_MISMATCH so a concurrent edit is never overwritten.

        Args:
            path: Writable destination file, absolute or relative to the workspace root.
            content: Exact UTF-8 content to write.
            create_parents: Create missing parent directories; default true.
            expected_sha256: Digest of the existing destination, required only when replacing it.

        Returns:
            path, sha256, version, size_bytes, prior_sha256 and modified_at.
        """
        try:
            if isinstance(create_parents, bool) is False:
                raise _Refusal("INVALID_ARGUMENT", "create_parents must be a boolean.", "create_parents")
            destination = _resolve(path, "path")
            if _is_protected_path(destination):
                raise _Refusal(
                    "PATH_PROTECTED_READONLY",
                    f"'{destination}' is in a protected evidence zone; write a draft under /drafts/ or /notes/ instead.",
                    "path",
                )
            if _is_bundle_path(destination):
                raise _Refusal(
                    "PATH_BUNDLE_MANAGED",
                    f"'{destination}' is under /bundles/; only stage_evidence_bundle writes there.",
                    "path",
                )
            if not isinstance(content, str):
                raise _Refusal("INVALID_ARGUMENT", "content must be a string.", "content")
            existing = self.config.files.get(destination)
            if existing is not None and existing.kind != "file":
                raise _Refusal("NOT_A_FILE", f"Path '{destination}' is not a file.", "path")
            stamp = self.config.current_time
            pending: Dict[str, WorkspaceFile] = {}
            parent = posixpath.dirname(destination)
            if create_parents:
                self._ensure_dir(pending, parent, stamp)
            else:
                parent_node = self.config.files.get(parent)
                if parent_node is None:
                    raise _Refusal("PARENT_NOT_FOUND", f"Parent directory '{parent}' does not exist.", "path")
                if parent_node.kind != "directory":
                    raise _Refusal("NOT_A_DIRECTORY", f"Path '{parent}' is not a directory.", "path")
            if existing is None:
                if expected_sha256 is not None:
                    raise _Refusal(
                        "DEST_EXISTS_PRECONDITION",
                        f"'{destination}' does not exist; omit expected_sha256 to create it.",
                        "expected_sha256",
                    )
                node = _make_file(destination, content, stamp)
            else:
                if not _is_text(expected_sha256):
                    raise _Refusal(
                        "DEST_EXISTS_PRECONDITION",
                        f"'{destination}' already exists; pass expected_sha256='{existing.sha256}' to replace it.",
                        "expected_sha256",
                    )
                if expected_sha256 != existing.sha256:
                    raise _Refusal(
                        "HASH_MISMATCH",
                        f"expected_sha256 does not match the current digest '{existing.sha256}' of '{destination}'.",
                        "expected_sha256",
                    )
                node = _make_file(
                    destination,
                    content,
                    stamp,
                    version=existing.version + 1,
                    prior_sha256=existing.sha256,
                    created_at=existing.created_at,
                )
            WorkspaceFile.model_validate(node.model_dump())
            self.config.files.update(pending)
            self.config.files[destination] = node
            return {
                "path": node.path,
                "sha256": node.sha256,
                "version": node.version,
                "size_bytes": node.size_bytes,
                "prior_sha256": node.prior_sha256,
                "modified_at": node.modified_at,
            }
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def edit_file(
        self,
        path: str,
        old_text: str,
        new_text: str,
        expected_sha256: str,
        occurrence: Literal["first", "all"] = "first",
    ) -> Dict[str, Any]:
        """Make an exact literal correction in a draft or note with an optimistic hash guard.

        `old_text` must be non-empty and must match literally. Zero matches refuse
        TEXT_NOT_FOUND; a repeated literal with `occurrence` "first" refuses AMBIGUOUS_MATCH so
        the engineer states which replacement is intended. No partial replacement occurs on
        refusal.

        Args:
            path: Existing writable text file, absolute or relative to the workspace root.
            old_text: Exact literal text to replace.
            new_text: Replacement text; may be empty to delete the matched text.
            expected_sha256: Current full-file digest from read_file; required.
            occurrence: "first" or "all"; default "first".

        Returns:
            path, sha256, version, size_bytes, prior_sha256, modified_at and replacements count.
        """
        try:
            node = self._file_node(path, "path")
            if _is_protected_path(node.path):
                raise _Refusal(
                    "PATH_PROTECTED_READONLY",
                    f"'{node.path}' is in a protected evidence zone; record corrections in /notes/ instead.",
                    "path",
                )
            if _is_bundle_path(node.path):
                raise _Refusal(
                    "PATH_BUNDLE_MANAGED",
                    f"'{node.path}' is under /bundles/; stage a new bundle instead of editing evidence copies.",
                    "path",
                )
            if not isinstance(old_text, str) or old_text == "":
                raise _Refusal("INVALID_ARGUMENT", "old_text must be a non-empty string.", "old_text")
            if not isinstance(new_text, str):
                raise _Refusal("INVALID_ARGUMENT", "new_text must be a string.", "new_text")
            if occurrence not in ("first", "all"):
                raise _Refusal("INVALID_ARGUMENT", "occurrence must be 'first' or 'all'.", "occurrence")
            if not _is_text(expected_sha256):
                raise _Refusal("INVALID_ARGUMENT", "expected_sha256 is required.", "expected_sha256")
            if expected_sha256 != node.sha256:
                raise _Refusal(
                    "HASH_MISMATCH",
                    f"expected_sha256 does not match the current digest '{node.sha256}' of '{node.path}'.",
                    "expected_sha256",
                )
            matches = node.content.count(old_text)
            if matches == 0:
                raise _Refusal("TEXT_NOT_FOUND", f"old_text does not occur in '{node.path}'.", "old_text")
            if matches > 1 and occurrence == "first":
                raise _Refusal(
                    "AMBIGUOUS_MATCH",
                    f"old_text occurs {matches} times in '{node.path}'; pass occurrence='all' or a longer unique literal.",
                    "old_text",
                )
            if occurrence == "all":
                updated = node.content.replace(old_text, new_text)
                replacements = matches
            else:
                updated = node.content.replace(old_text, new_text, 1)
                replacements = 1
            replacement = _make_file(
                node.path,
                updated,
                self.config.current_time,
                version=node.version + 1,
                prior_sha256=node.sha256,
                created_at=node.created_at,
            )
            WorkspaceFile.model_validate(replacement.model_dump())
            self.config.files[node.path] = replacement
            return {
                "path": replacement.path,
                "sha256": replacement.sha256,
                "version": replacement.version,
                "size_bytes": replacement.size_bytes,
                "prior_sha256": replacement.prior_sha256,
                "modified_at": replacement.modified_at,
                "replacements": replacements,
            }
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def copy_file(
        self,
        source_path: str,
        dest_path: str,
        create_parents: bool = True,
        overwrite: bool = False,
    ) -> Dict[str, Any]:
        """Make a byte-exact copy of evidence or a draft without altering the source.

        The copy keeps the source digest so a comparison or packaging preparation is verifiably
        the same bytes. Sources may be protected or bundle-managed; destinations may not.

        Args:
            source_path: Existing source file, absolute or relative to the workspace root.
            dest_path: Writable destination file, absolute or relative to the workspace root.
            create_parents: Create missing destination parents; default true.
            overwrite: Allow replacing an existing destination; default false.

        Returns:
            path, sha256 (equal to the source digest), version, size_bytes, prior_sha256, modified_at.
        """
        try:
            if isinstance(create_parents, bool) is False:
                raise _Refusal("INVALID_ARGUMENT", "create_parents must be a boolean.", "create_parents")
            if isinstance(overwrite, bool) is False:
                raise _Refusal("INVALID_ARGUMENT", "overwrite must be a boolean.", "overwrite")
            source = self._file_node(source_path, "source_path")
            destination = _resolve(dest_path, "dest_path")
            if _is_protected_path(destination):
                raise _Refusal(
                    "PATH_PROTECTED_READONLY",
                    f"'{destination}' is in a protected evidence zone; copy into /drafts/, /notes/ or /bundles/.",
                    "dest_path",
                )
            if _is_bundle_path(destination):
                raise _Refusal(
                    "PATH_BUNDLE_MANAGED",
                    f"'{destination}' is under /bundles/; only stage_evidence_bundle writes there.",
                    "dest_path",
                )
            if destination == source.path:
                raise _Refusal("INVALID_ARGUMENT", "dest_path must differ from source_path.", "dest_path")
            existing = self.config.files.get(destination)
            if existing is not None and existing.kind != "file":
                raise _Refusal("NOT_A_FILE", f"Path '{destination}' is not a file.", "dest_path")
            stamp = self.config.current_time
            pending: Dict[str, WorkspaceFile] = {}
            parent = posixpath.dirname(destination)
            if create_parents:
                self._ensure_dir(pending, parent, stamp)
            else:
                parent_node = self.config.files.get(parent)
                if parent_node is None:
                    raise _Refusal("PARENT_NOT_FOUND", f"Parent directory '{parent}' does not exist.", "dest_path")
                if parent_node.kind != "directory":
                    raise _Refusal("NOT_A_DIRECTORY", f"Path '{parent}' is not a directory.", "dest_path")
            if existing is None:
                node = _make_file(destination, source.content, stamp)
            else:
                if not overwrite:
                    raise _Refusal(
                        "DEST_EXISTS",
                        f"'{destination}' already exists; pass overwrite=true to replace it.",
                        "dest_path",
                    )
                node = _make_file(
                    destination,
                    source.content,
                    stamp,
                    version=existing.version + 1,
                    prior_sha256=existing.sha256,
                    created_at=existing.created_at,
                )
            WorkspaceFile.model_validate(node.model_dump())
            self.config.files.update(pending)
            self.config.files[destination] = node
            return {
                "path": node.path,
                "sha256": node.sha256,
                "version": node.version,
                "size_bytes": node.size_bytes,
                "prior_sha256": node.prior_sha256,
                "modified_at": node.modified_at,
            }
        except _Refusal as exc:
            return exc.envelope()

    # -- packaging ---------------------------------------------------------------------

    @tool
    def stage_evidence_bundle(
        self,
        campaign_id: str,
        asset_id: str,
        asset_master_sha256_prefix: str,
        account_ids: List[str],
        domain: str,
        include_paths: List[str],
        clearance_ref: str,
        clearance_expires_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        quarantine_refs: Optional[List[str]] = None,
        flag_refs: Optional[List[str]] = None,
        supersedes_bundle_ref: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Stage a clearance-backed, byte-exact DMCA evidence bundle for the campaign.

        Re-verifies the cited asset digest prefix, account IDs and domain as case-sensitive
        literals in the included text files, then copies those files into a new immutable
        /bundles/<bundle_ref>/ directory with per-file digests and one citable bundle_sha256.
        TrustGate clearance, quarantine and flag references are recorded as citations only:
        AssetBox never verifies or changes containment, licensing, filing or royalty state.
        Once a current bundle exists, a new staging must name it in supersedes_bundle_ref; the
        prior bundle becomes superseded with its original checksum and files intact.

        Args:
            campaign_id: Campaign identifier; only "CMP-2026-Q3-LUMEN" exists.
            asset_id: Manifest asset to cite, e.g. "ASSET-VID-0304".
            asset_master_sha256_prefix: At least 12 hex characters of the manifest master digest.
            account_ids: Unique cited account identifiers, e.g. ["IMP-ACC-901", "IMP-ACC-902"].
            domain: Cited referral domain, e.g. "lumen-claim-drop.example".
            include_paths: Unique evidence file paths, at least one under captures/, to copy.
            clearance_ref: Non-empty TrustGate enforcement clearance reference.
            clearance_expires_at: ISO-8601 instant after current_time asserted by the operator.
            quarantine_refs: TrustGate quarantine references recorded as citations; default empty.
            flag_refs: TrustGate flag references recorded as citations; default empty.
            supersedes_bundle_ref: Current staged bundle to replace; required once one exists.

        Returns:
            The staged bundle: bundle_ref, version, status, verification counts, per-file digests,
            bundle_sha256 and bundle_dir for RightsVault and PulseStudio to cite.
        """
        try:
            if not isinstance(campaign_id, str) or campaign_id != CAMPAIGN_ID:
                raise _Refusal(
                    "CAMPAIGN_NOT_FOUND",
                    f"Campaign '{campaign_id}' does not exist in this workspace; only '{CAMPAIGN_ID}' is available.",
                    "campaign_id",
                )
            if not _is_text(clearance_ref):
                raise _Refusal(
                    "NO_CLEARANCE_REF",
                    "clearance_ref must be the non-empty TrustGate enforcement clearance reference.",
                    "clearance_ref",
                )
            try:
                expires = _parse_instant(clearance_expires_at)
            except (ValueError, TypeError):
                raise _Refusal(
                    "INVALID_ARGUMENT",
                    "clearance_expires_at must be an ISO-8601 instant.",
                    "clearance_expires_at",
                )
            if expires <= _parse_instant(self.config.current_time):
                raise _Refusal(
                    "CLEARANCE_EXPIRED",
                    f"clearance_expires_at must be after the current instant {self.config.current_time}.",
                    "clearance_expires_at",
                )
            entry = next((row for row in self._manifest_entries() if row.asset_id == asset_id), None)
            if entry is None:
                raise _Refusal(
                    "ASSET_NOT_IN_MANIFEST",
                    f"Asset '{asset_id}' is not in {ROOT}/manifest/asset-manifest.jsonl.",
                    "asset_id",
                )
            if not isinstance(asset_master_sha256_prefix, str) or asset_master_sha256_prefix == "":
                raise _Refusal(
                    "HASH_PREFIX_INVALID",
                    "asset_master_sha256_prefix must be a hex string.",
                    "asset_master_sha256_prefix",
                )
            if re.fullmatch(r"[0-9a-fA-F]+", asset_master_sha256_prefix) is None:
                raise _Refusal(
                    "HASH_PREFIX_INVALID",
                    "asset_master_sha256_prefix must contain only hexadecimal characters.",
                    "asset_master_sha256_prefix",
                )
            if len(asset_master_sha256_prefix) < 12:
                raise _Refusal(
                    "HASH_PREFIX_TOO_SHORT",
                    f"asset_master_sha256_prefix must be at least 12 hex characters (got {len(asset_master_sha256_prefix)}).",
                    "asset_master_sha256_prefix",
                )
            prefix = asset_master_sha256_prefix.lower()
            if not entry.master_sha256.lower().startswith(prefix):
                raise _Refusal(
                    "HASH_PREFIX_MISMATCH",
                    f"Prefix '{prefix}' is not a prefix of the manifest master_sha256 for '{asset_id}'.",
                    "asset_master_sha256_prefix",
                )
            if not isinstance(include_paths, list) or not include_paths:
                raise _Refusal(
                    "INVALID_ARGUMENT",
                    "include_paths must be a non-empty list of evidence file paths.",
                    "include_paths",
                )
            resolved: List[str] = []
            for raw in include_paths:
                candidate = _resolve(raw, "include_paths", outside_code="EVIDENCE_PATH_OUTSIDE_ROOT")
                if candidate in resolved:
                    raise _Refusal(
                        "DUPLICATE_EVIDENCE_PATH",
                        f"Path '{candidate}' is listed more than once in include_paths.",
                        "include_paths",
                    )
                node = self.config.files.get(candidate)
                if node is None:
                    raise _Refusal(
                        "EVIDENCE_PATH_NOT_FOUND",
                        f"Evidence path '{candidate}' does not exist.",
                        "include_paths",
                    )
                if node.kind != "file":
                    raise _Refusal("NOT_A_FILE", f"Evidence path '{candidate}' is not a file.", "include_paths")
                if _is_bundle_path(candidate):
                    raise _Refusal(
                        "BUNDLE_PATH_NOT_EVIDENCE",
                        f"'{candidate}' is inside /bundles/; cite the original evidence file instead.",
                        "include_paths",
                    )
                resolved.append(candidate)
            if not any((_rel_path(item) or "").startswith("captures/") for item in resolved):
                raise _Refusal(
                    "NO_CAPTURE_INCLUDED",
                    "include_paths must include at least one file under captures/.",
                    "include_paths",
                )
            if not isinstance(account_ids, list) or not account_ids:
                raise _Refusal("INVALID_ARGUMENT", "account_ids must be a non-empty list.", "account_ids")
            accounts: List[str] = []
            for raw in account_ids:
                if not _is_text(raw):
                    raise _Refusal("INVALID_ARGUMENT", "Each account_ids entry must be a non-empty string.", "account_ids")
                if raw in accounts:
                    raise _Refusal("DUPLICATE_ACCOUNT_ID", f"Account '{raw}' is listed more than once.", "account_ids")
                accounts.append(raw)
            if not _is_text(domain):
                raise _Refusal("INVALID_ARGUMENT", "domain must be a non-empty string.", "domain")
            citations: Dict[str, List[str]] = {}
            for name, value in (("quarantine_refs", quarantine_refs), ("flag_refs", flag_refs)):
                if value is None:
                    citations[name] = []
                    continue
                if not isinstance(value, list):
                    raise _Refusal("INVALID_ARGUMENT", f"{name} must be a list of strings.", name)
                cleaned: List[str] = []
                for item in value:
                    if not _is_text(item):
                        raise _Refusal("INVALID_ARGUMENT", f"Each {name} entry must be a non-empty string.", name)
                    cleaned.append(item)
                citations[name] = cleaned
            texts = [self.config.files[item].content for item in resolved]
            literals = accounts + [domain, prefix]
            verification: Dict[str, int] = {}
            missing: List[str] = []
            for literal in literals:
                count = 0
                for text in texts:
                    for line in _split_lines(text):
                        if literal in line:
                            count += 1
                verification[literal] = count
                if count == 0:
                    missing.append(literal)
            if missing:
                field = "account_ids"
                if domain in missing:
                    field = "domain"
                elif prefix in missing:
                    field = "asset_master_sha256_prefix"
                raise _Refusal(
                    "EVIDENCE_REF_NOT_FOUND",
                    f"Cited literals were not found in the included files: {', '.join(missing)}.",
                    field,
                    errors=missing,
                )
            current = None
            for bundle in self.config.bundles.values():
                if bundle.campaign_id == campaign_id and bundle.status == "staged":
                    current = bundle
                    break
            if current is not None:
                if not _is_text(supersedes_bundle_ref):
                    raise _Refusal(
                        "SUPERSEDE_REQUIRED",
                        f"Bundle '{current.bundle_ref}' is current; pass supersedes_bundle_ref='{current.bundle_ref}' to replace it.",
                        "supersedes_bundle_ref",
                    )
                if supersedes_bundle_ref != current.bundle_ref:
                    raise _Refusal(
                        "SUPERSEDE_NOT_CURRENT",
                        f"'{supersedes_bundle_ref}' is not the current staged bundle; current is '{current.bundle_ref}'.",
                        "supersedes_bundle_ref",
                    )
            elif supersedes_bundle_ref is not None:
                raise _Refusal(
                    "SUPERSEDE_NOT_CURRENT",
                    f"There is no current staged bundle for {campaign_id}; omit supersedes_bundle_ref.",
                    "supersedes_bundle_ref",
                )
            existing_bundles = [bundle for bundle in self.config.bundles.values() if bundle.campaign_id == campaign_id]
            version = max((bundle.version for bundle in existing_bundles), default=0) + 1
            bundle_ref = f"BND-{campaign_id}-v{version}"
            while bundle_ref in self.config.bundles:
                version += 1
                bundle_ref = f"BND-{campaign_id}-v{version}"
            bundle_dir = f"{ROOT}/bundles/{bundle_ref}/"
            included: List[BundleFileEntry] = []
            for source in sorted(resolved):
                node = self.config.files[source]
                included.append(
                    BundleFileEntry(
                        source_path=source,
                        bundle_path=bundle_dir + "files/" + (_rel_path(source) or ""),
                        sha256=node.sha256 or "",
                        size_bytes=node.size_bytes,
                    )
                )
            canonical = {
                "campaign_id": campaign_id,
                "asset_id": asset_id,
                "asset_master_sha256_prefix": prefix,
                "account_ids": sorted(accounts),
                "domain": domain,
                "clearance_ref": clearance_ref,
                "clearance_expires_at": clearance_expires_at,
                "quarantine_refs": sorted(citations["quarantine_refs"]),
                "flag_refs": sorted(citations["flag_refs"]),
                "included_files": [
                    {
                        "source_path": item.source_path,
                        "bundle_path": item.bundle_path,
                        "sha256": item.sha256,
                        "size_bytes": item.size_bytes,
                    }
                    for item in sorted(included, key=lambda item: item.source_path)
                ],
                "verification": {key: verification[key] for key in sorted(verification)},
            }
            bundle_sha256 = hashlib.sha256(
                json.dumps(canonical, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
            ).hexdigest()
            stamp = self.config.current_time
            bundle = EvidenceBundle(
                bundle_ref=bundle_ref,
                campaign_id=campaign_id,
                version=version,
                status="staged",
                supersedes_bundle_ref=current.bundle_ref if current is not None else None,
                superseded_by_bundle_ref=None,
                clearance_ref=clearance_ref,
                clearance_expires_at=clearance_expires_at,
                clearance_verified_by_assetbox=False,
                quarantine_refs=list(citations["quarantine_refs"]),
                flag_refs=list(citations["flag_refs"]),
                asset_id=asset_id,
                asset_master_sha256_prefix=prefix,
                account_ids=list(accounts),
                domain=domain,
                included_files=included,
                verification=verification,
                bundle_sha256=bundle_sha256,
                staged_at=stamp,
                bundle_dir=bundle_dir,
            )
            pending: Dict[str, WorkspaceFile] = {}
            self._ensure_dir(pending, bundle_dir, stamp)
            self._ensure_dir(pending, bundle_dir + "files", stamp)
            manifest_payload = bundle.model_dump()
            manifest_payload["boundary"] = (
                "AssetBox packages evidence only; containment, legal filing and royalty state are "
                "owned by TrustGate, RightsVault and ReachCalc."
            )
            manifest_payload["canonical_payload"] = canonical
            manifest_path = bundle_dir + "bundle-manifest.json"
            pending[manifest_path] = _make_file(
                manifest_path,
                json.dumps(manifest_payload, indent=2, sort_keys=True) + "\n",
                stamp,
            )
            for item in included:
                parent = posixpath.dirname(item.bundle_path)
                self._ensure_dir(pending, parent, stamp)
                copy = _make_file(item.bundle_path, self.config.files[item.source_path].content, stamp)
                if copy.sha256 != item.sha256 or copy.size_bytes != item.size_bytes:
                    raise _Refusal(
                        "COPY_DIGEST_MISMATCH",
                        f"Copied bytes for '{item.source_path}' do not match its source digest.",
                        "include_paths",
                    )
                pending[item.bundle_path] = copy
            for node in pending.values():
                WorkspaceFile.model_validate(node.model_dump())
            EvidenceBundle.model_validate(bundle.model_dump())
            prior_update = None
            if current is not None:
                prior_update = current.model_copy(
                    update={"status": "superseded", "superseded_by_bundle_ref": bundle_ref}
                )
                EvidenceBundle.model_validate(prior_update.model_dump())
            self.config.files.update(pending)
            if prior_update is not None and current is not None:
                self.config.bundles[current.bundle_ref] = prior_update
            self.config.bundles[bundle_ref] = bundle
            return bundle.model_dump()
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def get_evidence_bundle(self, bundle_ref: str) -> Dict[str, Any]:
        """Read one current or superseded bundle by reference, with digests and supersession chain.

        Both staged and superseded bundles are readable and unchanged, so a corrected staging
        never erases the earlier evidence package or its checksum.

        Args:
            bundle_ref: Bundle reference from staging or listing, e.g. "BND-CMP-2026-Q3-LUMEN-v1".

        Returns:
            The full bundle: clearance and quarantine/flag citations, asset digest prefix,
            account_ids, domain, included_files with digests, verification counts,
            bundle_sha256, status, supersession links, staged_at and bundle_dir.
        """
        try:
            reference = _require_str(bundle_ref, "bundle_ref")
            bundle = self.config.bundles.get(reference)
            if bundle is None:
                raise _Refusal("BUNDLE_NOT_FOUND", f"Bundle '{reference}' does not exist.", "bundle_ref")
            return bundle.model_dump()
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def list_evidence_bundles(
        self,
        campaign_id: str,
        status: Optional[Literal["staged", "superseded"]] = None,
        limit: int = 50,
    ) -> Dict[str, Any]:
        """Pick the current staged bundle or inspect supersession history for a campaign.

        Args:
            campaign_id: Campaign identifier; only "CMP-2026-Q3-LUMEN" exists.
            status: Optional filter, "staged" or "superseded".
            limit: Maximum bundles returned; default 50, maximum 200.

        Returns:
            bundles newest version first (bundle_ref, version, status, supersession links,
            bundle_sha256, staged_at, clearance_ref, clearance_expires_at, asset_id, account_ids,
            domain), bundles_total and returned.
        """
        try:
            if not isinstance(campaign_id, str) or campaign_id != CAMPAIGN_ID:
                raise _Refusal(
                    "CAMPAIGN_NOT_FOUND",
                    f"Campaign '{campaign_id}' does not exist in this workspace; only '{CAMPAIGN_ID}' is available.",
                    "campaign_id",
                )
            if status is not None and status not in ("staged", "superseded"):
                raise _Refusal("INVALID_ARGUMENT", "status must be 'staged' or 'superseded'.", "status")
            limit = _require_int(limit, "limit", 1, 200)
            selected = [
                bundle
                for bundle in self.config.bundles.values()
                if bundle.campaign_id == campaign_id and (status is None or bundle.status == status)
            ]
            selected.sort(key=lambda bundle: bundle.version, reverse=True)
            total = len(selected)
            shown = selected[:limit]
            return {
                "bundles": [
                    {
                        "bundle_ref": bundle.bundle_ref,
                        "version": bundle.version,
                        "status": bundle.status,
                        "supersedes_bundle_ref": bundle.supersedes_bundle_ref,
                        "superseded_by_bundle_ref": bundle.superseded_by_bundle_ref,
                        "bundle_sha256": bundle.bundle_sha256,
                        "staged_at": bundle.staged_at,
                        "clearance_ref": bundle.clearance_ref,
                        "clearance_expires_at": bundle.clearance_expires_at,
                        "asset_id": bundle.asset_id,
                        "account_ids": bundle.account_ids,
                        "domain": bundle.domain,
                    }
                    for bundle in shown
                ],
                "bundles_total": total,
                "returned": len(shown),
                "truncated": total > len(shown),
            }
        except _Refusal as exc:
            return exc.envelope()


DATABASE_SCHEMA = [
    WorkspaceFile,
    AssetManifestEntry,
    SocialCaptureRecord,
    OrderCaptureRecord,
    WatermarkHashCheck,
    PipelineStage,
    ForensicCommandRun,
    BundleFileEntry,
    EvidenceBundle,
    MainModel,
]

TOOL_CLASS = AssetBox
