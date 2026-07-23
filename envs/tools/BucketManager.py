from pydantic import BaseModel, Field
from typing import Dict, List, Optional, Union
import hashlib
import json
import re

from src.utils.decorator import tool

# =============================================================================
# Database Schema — Pydantic v2 models
# =============================================================================

class Bucket(BaseModel):
    """Root-level container for objects."""
    bucket_id: str = Field(default="", description="Auto-generated unique identifier (prefix 'bucket-')")
    name: str = Field(default="", description="Globally unique bucket name, 3-63 chars immutable")
    region: str = Field(default="us-east-1", description="AWS region code")
    created_at: str = Field(default="", description="ISO 8601 creation timestamp")
    arn: str = Field(default="", description="Amazon Resource Name (arn:aws:s3:::name)")
    object_lock_enabled: bool = Field(default=False, description="Whether Object Lock is enabled; immutable after creation")
    owner_id: str = Field(default="account-001", description="Account ID that owns the bucket")
    versioning_status: str = Field(default="Unversioned", description="Unversioned|Enabled|Suspended")
    mfa_delete_enabled: bool = Field(default=False, description="MFA delete protection")
    block_public_acls: bool = Field(default=True, description="Block public ACLs")
    block_public_policy: bool = Field(default=True, description="Block public bucket policies")
    ignore_public_acls: bool = Field(default=True, description="Ignore public ACLs")
    restrict_public_buckets: bool = Field(default=True, description="Restrict public buckets")
    tags: Dict[str, str] = Field(default={}, description="Key-value tags, max 10 pairs")


class S3Object(BaseModel):
    """Logical object (key within a bucket). Serves as grouping for versions."""
    object_id: str = Field(default="", description="Auto-generated unique identifier")
    bucket_id: str = Field(default="", description="Foreign key to Bucket")
    key: str = Field(default="", description="Object key, 1-1024 bytes UTF-8, case-sensitive")
    created_at: str = Field(default="", description="ISO 8601 creation timestamp of the first version")


class ObjectVersion(BaseModel):
    """A specific version of an object."""
    version_id: str = Field(default="", description="Unique version identifier")
    object_id: str = Field(default="", description="Foreign key to S3Object")
    bucket_id: str = Field(default="", description="Foreign key to Bucket")
    key: str = Field(default="", description="Object key")
    size_bytes: int = Field(default=0, ge=0, description="Size of this version in bytes")
    etag: str = Field(default="", description="MD5 hash hex string")
    storage_class: str = Field(default="STANDARD", description="STANDARD|STANDARD_IA|ONEZONE_IA|INTELLIGENT_TIERING|GLACIER|DEEP_ARCHIVE")
    content_type: str = Field(default="binary/octet-stream", description="MIME type")
    content_encoding: Optional[str] = Field(default=None, description="HTTP Content-Encoding")
    content_disposition: Optional[str] = Field(default=None, description="HTTP Content-Disposition")
    cache_control: Optional[str] = Field(default=None, description="HTTP Cache-Control")
    expires: Optional[str] = Field(default=None, description="ISO 8601 HTTP Expires")
    server_side_encryption: Optional[str] = Field(default=None, description="AES256|aws:kms")
    ssekms_key_id: Optional[str] = Field(default=None, description="KMS key ARN required if encryption=aws:kms")
    sse_customer_algorithm: Optional[str] = Field(default=None, description="AES256 for SSE-C")
    metadata: Dict[str, str] = Field(default={}, description="User-defined metadata (<2000 bytes total)")
    is_encrypted: bool = Field(default=False, description="Auto-derived encryption flag")
    is_latest: bool = Field(default=True, description="Whether this is the current version")
    is_delete_marker: bool = Field(default=False, description="Whether this version is a delete marker")
    last_modified: str = Field(default="", description="ISO 8601 timestamp when version was created")
    legal_hold_status: str = Field(default="OFF", description="ON or OFF")
    retention_mode: Optional[str] = Field(default=None, description="GOVERNANCE or COMPLIANCE")
    retain_until_date: Optional[str] = Field(default=None, description="ISO 8601 retention expiration")


class MultipartUpload(BaseModel):
    """Tracks an in-progress multipart upload session."""
    upload_id: str = Field(default="", description="UUID identifying the upload session")
    bucket_id: str = Field(default="", description="Target bucket")
    key: str = Field(default="", description="Object key being uploaded")
    initiated_at: str = Field(default="", description="ISO 8601 initiation timestamp")
    storage_class: str = Field(default="STANDARD", description="Storage class for the final object")
    initiated_by: str = Field(default="account-001", description="Account ID that initiated")
    is_aborted: bool = Field(default=False, description="Whether upload was aborted")
    is_completed: bool = Field(default=False, description="Whether upload was completed")
    server_side_encryption: Optional[str] = Field(default=None, description="Encryption algorithm")
    metadata: Dict[str, str] = Field(default={}, description="User-defined metadata")
    tagging: Dict[str, str] = Field(default={}, description="Object tags")
    object_lock_mode: Optional[str] = Field(default=None, description="GOVERNANCE or COMPLIANCE")
    object_lock_retain_until_date: Optional[str] = Field(default=None, description="Retention date")
    object_lock_legal_hold_status: Optional[str] = Field(default=None, description="ON or OFF")


class UploadPart(BaseModel):
    """A single part of a multipart upload."""
    upload_id: str = Field(default="", description="Parent upload session ID")
    part_number: int = Field(default=0, ge=1, le=10000, description="Part number 1-10000")
    size_bytes: int = Field(default=0, ge=0, description="Part size in bytes")
    etag: str = Field(default="", description="MD5 hash of the part")
    last_modified: str = Field(default="", description="ISO 8601 upload timestamp")


class LifecycleRule(BaseModel):
    """Defines a rule for transitioning or expiring objects."""
    rule_id: str = Field(default="", description="Rule identifier, 1-255 chars, unique per bucket")
    bucket_id: str = Field(default="", description="Parent bucket ID")
    status: str = Field(default="Enabled", description="Enabled or Disabled")
    filter_prefix: Optional[str] = Field(default=None, description="Object key prefix filter")
    filter_tags: List[Dict[str, str]] = Field(default=[], description="List of {Key, Value} dicts, max 10")
    filter_object_size_greater_than: Optional[int] = Field(default=None, ge=0, description="Minimum object size in bytes")
    filter_object_size_less_than: Optional[int] = Field(default=None, ge=0, description="Maximum object size in bytes")
    transition_days: Optional[int] = Field(default=None, ge=0, description="Days from creation to transition")
    transition_storage_class: Optional[str] = Field(default=None, description="Target storage class for transition")
    expiration_days: Optional[int] = Field(default=None, ge=0, description="Days from creation to expire")
    expiration_date: Optional[str] = Field(default=None, description="Specific ISO 8601 date to expire")
    expired_object_delete_marker: Optional[bool] = Field(default=None, description="Expire delete markers (versioned)")
    noncurrent_transition_days: Optional[int] = Field(default=None, ge=0, description="Days noncurrent to transition")
    noncurrent_transition_storage_class: Optional[str] = Field(default=None, description="Target for noncurrent")
    noncurrent_expiration_days: Optional[int] = Field(default=None, ge=0, description="Days noncurrent to delete")
    newer_noncurrent_versions: Optional[int] = Field(default=None, ge=1, description="Keep N latest noncurrent")
    abort_incomplete_upload_days: Optional[int] = Field(default=None, ge=1, description="Days after initiation to abort")


class BucketPolicy(BaseModel):
    """JSON-based access policy attached to a bucket."""
    bucket_id: str = Field(default="", description="Bucket ID (1:1 relationship)")
    policy_document: str = Field(default="", description="JSON string of IAM policy, max 20KB")
    version: str = Field(default="2012-10-17", description="Policy language version")


class WebsiteConfig(BaseModel):
    """Static website hosting configuration for a bucket."""
    bucket_id: str = Field(default="", description="Bucket ID (1:1 relationship)")
    index_document: Optional[str] = Field(default=None, description="Index document filename")
    error_document: Optional[str] = Field(default=None, description="Custom error document")
    redirect_all_requests_to_hostname: Optional[str] = Field(default=None, description="Hostname for redirect")
    redirect_all_requests_to_protocol: Optional[str] = Field(default=None, description="http or https")
    routing_rules: List[dict] = Field(default=[], description="List of routing rule dicts, max 50")


class CORSConfig(BaseModel):
    """Cross-Origin Resource Sharing configuration for a bucket."""
    bucket_id: str = Field(default="", description="Bucket ID (1:1 relationship)")
    cors_rules: List[dict] = Field(default=[], description="List of CORS rule dicts, max 100")


class ObjectLockConfig(BaseModel):
    """Default Object Lock settings on a bucket."""
    bucket_id: str = Field(default="", description="Bucket ID (requires object_lock_enabled=true)")
    default_retention_mode: Optional[str] = Field(default=None, description="GOVERNANCE or COMPLIANCE")
    default_retention_days: Optional[int] = Field(default=None, ge=1, le=36500, description="Default retention days")


class RestoreRequest(BaseModel):
    """Tracks restoration of an archived (GLACIER/DEEP_ARCHIVE) object."""
    object_version_id: str = Field(default="", description="The version ID being restored")
    days: int = Field(default=1, ge=1, le=365, description="Duration the restored copy is available")
    tier: str = Field(default="Standard", description="Expedited|Standard|Bulk")
    status: str = Field(default="in_progress", description="in_progress or completed")
    expiry_date: str = Field(default="", description="ISO 8601 when the temp copy expires")
    requested_at: str = Field(default="", description="ISO 8601 initiation timestamp")


class BucketManagerScenario(BaseModel):
    """Top-level scenario model holding the complete S3 simulation state."""
    current_time: str = Field(default="2024-01-01T00:00:00Z", description="Current simulation time")
    owner_id: str = Field(default="account-001", description="Simulated AWS account ID")

    # Deterministic ID counters
    next_bucket_num: int = Field(default=1, ge=1, description="Counter for bucket IDs")
    next_object_num: int = Field(default=1, ge=1, description="Counter for object IDs")
    next_version_num: int = Field(default=1, ge=1, description="Counter for version IDs")
    next_upload_num: int = Field(default=1, ge=1, description="Counter for upload IDs")

    # Buckets keyed by bucket name (the globally unique name is the lookup key)
    buckets: Dict[str, Bucket] = Field(default={}, description="Buckets keyed by name")

    # All objects keyed by object_id
    objects: Dict[str, S3Object] = Field(default={}, description="Objects keyed by object_id")

    # All versions keyed by version_id
    object_versions: Dict[str, ObjectVersion] = Field(default={}, description="Versions keyed by version_id")

    # Mapping from "bucket_name/key" -> object_id
    bucket_key_to_object: Dict[str, str] = Field(default={}, description="bucket_name/key -> object_id")

    # Current (latest) version for each "bucket_name/key" -> version_id
    current_versions: Dict[str, str] = Field(default={}, description="bucket_name/key -> latest version_id")

    # List of all version_ids for each "bucket_name/key" (oldest first)
    version_list: Dict[str, List[str]] = Field(default={}, description="bucket_name/key -> [version_ids]")

    # Multipart uploads: upload_id -> MultipartUpload
    multipart_uploads: Dict[str, MultipartUpload] = Field(default={}, description="Uploads keyed by upload_id")

    # Upload parts: upload_id -> Dict[part_number, UploadPart]
    upload_parts: Dict[str, Dict[int, UploadPart]] = Field(default={}, description="Parts by upload_id/part_number")

    # Lifecycle rules: bucket_id -> list of LifecycleRule
    lifecycle_rules: Dict[str, List[LifecycleRule]] = Field(default={}, description="Lifecycle rules by bucket_id")

    # Bucket policies: bucket_id -> BucketPolicy
    bucket_policies: Dict[str, BucketPolicy] = Field(default={}, description="Bucket policies by bucket_id")

    # Website configs: bucket_id -> WebsiteConfig
    website_configs: Dict[str, WebsiteConfig] = Field(default={}, description="Website configs by bucket_id")

    # CORS configs: bucket_id -> CORSConfig
    cors_configs: Dict[str, CORSConfig] = Field(default={}, description="CORS configs by bucket_id")

    # Encryption configs: bucket_id -> dict ({"SSEAlgorithm": ..., "KMSMasterKeyID": ...})
    encryption_configs: Dict[str, dict] = Field(default={}, description="Encryption configs by bucket_id")

    # Object lock configs: bucket_id -> ObjectLockConfig
    object_lock_configs: Dict[str, ObjectLockConfig] = Field(default={}, description="Object lock configs by bucket_id")

    # Restore requests: version_id -> RestoreRequest
    restore_requests: Dict[str, RestoreRequest] = Field(default={}, description="Restore requests by version_id")

    # Versioning propagation tracking: bucket_name -> time when versioning was first enabled
    versioning_propagation: Dict[str, str] = Field(default={}, description="When versioning was first enabled per bucket")

    # Object tags: version_id -> Dict[str, str] (key:value)
    object_tags: Dict[str, Dict[str, str]] = Field(default={}, description="Tags by version_id")


DATABASE_SCHEMA = [
    Bucket, S3Object, ObjectVersion, MultipartUpload, UploadPart,
    LifecycleRule, BucketPolicy, WebsiteConfig, CORSConfig,
    ObjectLockConfig, RestoreRequest, BucketManagerScenario
]


# =============================================================================
# Environment Class — BucketManager
# =============================================================================

STORAGE_CLASSES = ["STANDARD", "INTELLIGENT_TIERING", "STANDARD_IA", "ONEZONE_IA", "GLACIER", "DEEP_ARCHIVE"]
VALID_STORAGE_CLASSES = set(STORAGE_CLASSES)
TRANSITION_TARGETS = {"STANDARD_IA", "ONEZONE_IA", "INTELLIGENT_TIERING", "GLACIER", "DEEP_ARCHIVE"}

# Minimum days from creation for transitions (source -> target min days)
TRANSITION_MIN_DAYS = {
    "STANDARD_IA": 30,
    "ONEZONE_IA": 30,
    "INTELLIGENT_TIERING": 0,
    "GLACIER": 90,
    "DEEP_ARCHIVE": 180,
}

SUPPORTED_REGIONS = {
    "us-east-1", "us-east-2", "us-west-1", "us-west-2",
    "eu-west-1", "eu-west-2", "eu-central-1",
    "ap-southeast-1", "ap-southeast-2", "ap-northeast-1", "ap-northeast-2",
    "sa-east-1",
}


def _make_etag(size_bytes: int, part_num: int = 0) -> str:
    """Deterministic ETag from size and optional part number."""
    raw = f"etag-{size_bytes}-{part_num}".encode()
    return hashlib.md5(raw).hexdigest()


def _days_between(iso_from: str, iso_to: str) -> int:
    """Approximate whole-day difference between two ISO-8601 date strings (date portion only)."""
    d1 = iso_from[:10]
    d2 = iso_to[:10]
    # Simple day number approximation for YYYY-MM-DD
    def _daynum(s: str):
        parts = s.split("-")
        y, m, d = int(parts[0]), int(parts[1]), int(parts[2])
        return y * 365 + m * 30 + d
    return _daynum(d2) - _daynum(d1)


class BucketManager:
    """Simulates AWS S3 object storage: buckets, objects, versioning, multipart uploads,
    lifecycle rules, bucket policies, encryption, object lock, static website hosting,
    CORS, tagging, and block public access."""

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = BucketManagerScenario(**config)
        # Populate initial data if the state is empty (fresh start)
        if not self.config.buckets:
            self._initialize_prepopulated_data()

    # ------------------------------------------------------------------ #
    #  Private helpers
    # ------------------------------------------------------------------ #

    def _new_bucket_id(self) -> str:
        n = self.config.next_bucket_num
        self.config.next_bucket_num = n + 1
        return f"bucket-{n}"

    def _new_object_id(self) -> str:
        n = self.config.next_object_num
        self.config.next_object_num = n + 1
        return f"object-{n}"

    def _new_version_id(self) -> str:
        n = self.config.next_version_num
        self.config.next_version_num = n + 1
        return f"version-{n}"

    def _new_upload_id(self) -> str:
        n = self.config.next_upload_num
        self.config.next_upload_num = n + 1
        return f"upload-{n}"

    def _get_bucket(self, bucket_name: str) -> Bucket:
        """Get bucket by name; raise error if not found."""
        bucket = self.config.buckets.get(bucket_name)
        if bucket is None:
            raise ValueError(f"NoSuchBucket: bucket '{bucket_name}' does not exist")
        return bucket

    def _resolve_version(self, bucket: Bucket, key: str, version_id: Optional[str] = None) -> str:
        """Resolve a version_id (possibly 'null') to the internal version_id for a bucket/key."""
        lookup = f"{bucket.name}/{key}"
        if version_id is None:
            vid = self.config.current_versions.get(lookup)
            if vid is None:
                raise ValueError("NoSuchKey: the specified key does not exist")
            return vid
        if version_id == "null":
            # Resolve to internal version ID for suspended buckets
            vid = self.config.current_versions.get(lookup)
            if vid is None:
                raise ValueError("NoSuchKey: the specified key does not exist")
            return vid
        return version_id

    def _get_version(self, version_id: str) -> ObjectVersion:
        v = self.config.object_versions.get(version_id)
        if v is None:
            raise ValueError(f"NoSuchVersion: version '{version_id}' does not exist")
        return v

    def _get_current_version(self, bucket_name: str, key: str) -> Optional[ObjectVersion]:
        """Get the current (latest) version for a bucket/key pair, or None."""
        lookup = f"{bucket_name}/{key}"
        vid = self.config.current_versions.get(lookup)
        if vid is None:
            return None
        return self.config.object_versions.get(vid)

    def _get_or_create_object(self, bucket: Bucket, key: str, current_time: str) -> str:
        """Get existing object_id for a bucket/key or create a new S3Object."""
        lookup = f"{bucket.name}/{key}"
        oid = self.config.bucket_key_to_object.get(lookup)
        if oid is None:
            oid = self._new_object_id()
            obj = S3Object(
                object_id=oid,
                bucket_id=bucket.bucket_id,
                key=key,
                created_at=current_time,
            )
            self.config.objects[oid] = obj
            self.config.bucket_key_to_object[lookup] = oid
            self.config.version_list[lookup] = []
        return oid

    def _create_version(self, bucket: Bucket, key: str,
                        size_bytes: int, storage_class: str,
                        content_type: str = "binary/octet-stream",
                        content_encoding: Optional[str] = None,
                        content_disposition: Optional[str] = None,
                        cache_control: Optional[str] = None,
                        expires: Optional[str] = None,
                        server_side_encryption: Optional[str] = None,
                        ssekms_key_id: Optional[str] = None,
                        sse_customer_algorithm: Optional[str] = None,
                        metadata: Optional[Dict[str, str]] = None,
                        current_time: str = "",
                        legal_hold_status: str = "OFF",
                        retention_mode: Optional[str] = None,
                        retain_until_date: Optional[str] = None,
                        is_delete_marker: bool = False,
                        tags: Optional[Dict[str, str]] = None) -> str:
        """Create a new version for an object, managing versioning state."""
        lookup = f"{bucket.name}/{key}"
        oid = self._get_or_create_object(bucket, key, current_time)

        # Always generate a unique internal version_id
        internal_version_id = self._new_version_id()

        if bucket.versioning_status == "Suspended":
            # In suspended mode, mark existing latest as non-latest
            current_vid = self.config.current_versions.get(lookup)
            if current_vid:
                cv = self.config.object_versions.get(current_vid)
                if cv:
                    cv.is_latest = False
            # Use a deterministic 'null' version for this key for external consistency
            # but store internally with a unique key (lookup + "//null")
            version_id = f"null-{lookup.replace('/', '--')}"
        else:
            version_id = internal_version_id

        # Mark existing latest as non-latest (for Enabled buckets before creation)
        if bucket.versioning_status == "Enabled":
            current_vid = self.config.current_versions.get(lookup)
            if current_vid:
                cv = self.config.object_versions.get(current_vid)
                if cv:
                    cv.is_latest = False

        etag = _make_etag(size_bytes)
        ver = ObjectVersion(
            version_id=version_id,
            object_id=oid,
            bucket_id=bucket.bucket_id,
            key=key,
            size_bytes=size_bytes,
            etag=etag,
            storage_class=storage_class,
            content_type=content_type,
            content_encoding=content_encoding,
            content_disposition=content_disposition,
            cache_control=cache_control,
            expires=expires,
            server_side_encryption=server_side_encryption,
            ssekms_key_id=ssekms_key_id,
            sse_customer_algorithm=sse_customer_algorithm,
            metadata=metadata or {},
            is_encrypted=server_side_encryption is not None,
            is_latest=True,
            is_delete_marker=is_delete_marker,
            last_modified=current_time,
            legal_hold_status=legal_hold_status,
            retention_mode=retention_mode,
            retain_until_date=retain_until_date,
        )
        self.config.object_versions[version_id] = ver
        self.config.current_versions[lookup] = version_id
        if bucket.versioning_status == "Enabled":
            if lookup not in self.config.version_list:
                self.config.version_list[lookup] = []
            self.config.version_list[lookup].append(version_id)

        if tags:
            self.config.object_tags[version_id] = dict(tags)

        # Return external-facing version_id: 'null' for suspended, internal ID otherwise
        if bucket.versioning_status == "Suspended":
            return "null"
        return version_id

    def _validate_bucket_name(self, name: str) -> None:
        """Validate bucket naming rules (C1, C2)."""
        if len(name) < 3 or len(name) > 63:
            raise ValueError("InvalidBucketName: bucket name must be 3-63 characters")
        if not re.match(r'^[a-z0-9][a-z0-9.-]*[a-z0-9]$', name):
            raise ValueError("InvalidBucketName: bucket name must start/end with letter or number, "
                             "and contain only lowercase letters, numbers, hyphens, and periods")
        if '..' in name:
            raise ValueError("InvalidBucketName: bucket name must not contain adjacent periods")
        # Check IP address format
        parts = name.split('.')
        if len(parts) == 4:
            try:
                if all(0 <= int(p) <= 255 for p in parts):
                    raise ValueError("InvalidBucketName: bucket name must not be formatted as an IP address")
            except ValueError:
                pass
        # Check reserved prefixes
        reserved_prefixes = ("xn--", "sthree-", "amzn-s3-demo-")
        for pfx in reserved_prefixes:
            if name.startswith(pfx):
                raise ValueError(f"InvalidBucketName: bucket name starts with reserved prefix '{pfx}'")
        # Check reserved suffixes
        reserved_suffixes = ("-s3alias", "--ol-s3", ".mrap", "--x-s3", "--table-s3")
        for sfx in reserved_suffixes:
            if name.endswith(sfx):
                raise ValueError(f"InvalidBucketName: bucket name ends with reserved suffix '{sfx}'")

    def _check_propagation(self, bucket_name: str) -> None:
        """Check if we are within the 15-minute versioning propagation window (G6)."""
        enabled_time = self.config.versioning_propagation.get(bucket_name)
        if enabled_time is None:
            return
        # Simulate: within the first 15 minutes, operations may fail
        # We check if current_time is within 15 minutes of enabled_time
        # Simple check using minute portion approximation
        def _minutes(iso_str: str) -> int:
            # Parse HH:MM from ISO string "2024-01-01T12:30:00Z"
            if 'T' not in iso_str:
                return 0
            time_part = iso_str.split('T')[1]
            if 'Z' in time_part:
                time_part = time_part.replace('Z', '')
            if '+' in time_part:
                time_part = time_part.split('+')[0]
            parts = time_part.split(':')
            h = int(parts[0]) if len(parts) > 0 else 0
            m = int(parts[1]) if len(parts) > 1 else 0
            return h * 60 + m
        enabled_mins = _minutes(enabled_time)
        current_mins = _minutes(self.config.current_time)
        if current_mins - enabled_mins < 15 and current_mins >= enabled_mins:
            # Within propagation window — may cause issues
            # We raise an error to simulate the propagation delay
            raise ValueError("NoSuchKey: operation failed due to versioning propagation delay (retry later)")

    def _validate_storage_class(self, sc: str) -> None:
        if sc not in VALID_STORAGE_CLASSES:
            raise ValueError(f"InvalidStorageClass: '{sc}' is not a valid storage class")

    def _check_object_lock_delete(self, version: ObjectVersion, bypass_governance: bool = False) -> None:
        """Check if an object version can be deleted (R10, R11, D8)."""
        # Legal hold check (R11)
        if version.legal_hold_status == "ON":
            raise ValueError("AccessDenied: object has legal hold enabled, cannot be deleted")
        # Retention check (R10, D8)
        if version.retention_mode == "COMPLIANCE":
            if version.retain_until_date and version.retain_until_date > self.config.current_time:
                raise ValueError("AccessDenied: object is locked with COMPLIANCE retention, cannot be deleted")
        if version.retention_mode == "GOVERNANCE":
            if version.retain_until_date and version.retain_until_date > self.config.current_time:
                if not bypass_governance:
                    raise ValueError("AccessDenied: object is locked with GOVERNANCE retention; set bypass_governance_retention=true")

    def _is_archived(self, storage_class: str) -> bool:
        return storage_class in ("GLACIER", "DEEP_ARCHIVE")

    def _validate_lifecycle_rules(self, rules: List[dict], bucket_id: str) -> List[LifecycleRule]:
        """Validate lifecycle rules (R8, C7, D10, C13)."""
        if len(rules) > 1000:
            raise ValueError("InvalidLifecycleConfiguration: max 1000 rules per bucket")
        ids = set()
        result = []
        for i, r in enumerate(rules):
            # Convert dict to LifecycleRule if needed
            if isinstance(r, dict):
                rule = LifecycleRule(**r)
            else:
                rule = r
            rule.bucket_id = bucket_id
            if not rule.rule_id:
                rule.rule_id = f"rule-{i+1}"
            if rule.rule_id in ids:
                raise ValueError(f"InvalidLifecycleConfiguration: duplicate rule_id '{rule.rule_id}'")
            ids.add(rule.rule_id)
            # D10: at least one filter criterion
            has_filter = (
                rule.filter_prefix is not None
                or len(rule.filter_tags) > 0
                or rule.filter_object_size_greater_than is not None
                or rule.filter_object_size_less_than is not None
            )
            if not has_filter:
                raise ValueError("MalformedXML: lifecycle rule must have at least one filter criterion")
            # Validate transition
            if rule.transition_days is not None and rule.transition_storage_class:
                if rule.transition_storage_class not in TRANSITION_TARGETS:
                    raise ValueError(f"InvalidLifecycleConfiguration: invalid transition storage class '{rule.transition_storage_class}'")
                min_days = TRANSITION_MIN_DAYS.get(rule.transition_storage_class, 0)
                if rule.transition_days < min_days:
                    raise ValueError(
                        f"InvalidLifecycleConfiguration: transition to {rule.transition_storage_class} "
                        f"requires at least {min_days} days, got {rule.transition_days}"
                    )
            if rule.noncurrent_transition_days is not None and rule.noncurrent_transition_storage_class:
                if rule.noncurrent_transition_storage_class not in TRANSITION_TARGETS:
                    raise ValueError(f"InvalidLifecycleConfiguration: invalid noncurrent storage class")
            result.append(rule)
        return result

    def _check_bucket_empty(self, bucket: Bucket) -> None:
        """Check if bucket has any objects or incomplete multipart uploads (R13, G10)."""
        # Check objects
        for lookup in list(self.config.bucket_key_to_object.keys()):
            if lookup.startswith(f"{bucket.name}/"):
                raise ValueError("BucketNotEmpty: bucket contains objects")
        # Check multipart uploads
        for uid, upload in list(self.config.multipart_uploads.items()):
            if upload.bucket_id == bucket.bucket_id and not upload.is_completed and not upload.is_aborted:
                raise ValueError("BucketNotEmpty: bucket contains incomplete multipart uploads")

    def _validate_encryption(self, server_side_encryption: Optional[str], ssekms_key_id: Optional[str]) -> None:
        """Validate encryption parameters (D5)."""
        if server_side_encryption == "aws:kms" and not ssekms_key_id:
            raise ValueError("InvalidEncryption: ssekms_key_id is required when server_side_encryption='aws:kms'")
        if server_side_encryption not in (None, "AES256", "aws:kms"):
            raise ValueError(f"InvalidEncryption: invalid encryption algorithm '{server_side_encryption}'")

    def _initialize_prepopulated_data(self) -> None:
        """Set up initial buckets and objects for a fresh simulation."""
        now = "2024-01-01T00:00:00Z"
        self.config.current_time = now

        # --- logs-bucket-001 (us-east-1, versioning=Enabled) ---
        b1 = Bucket(
            bucket_id=self._new_bucket_id(),
            name="logs-bucket-001",
            region="us-east-1",
            created_at="2024-01-01T00:00:00Z",
            arn="arn:aws:s3:::logs-bucket-001",
            owner_id=self.config.owner_id,
            versioning_status="Enabled",
        )
        self.config.buckets["logs-bucket-001"] = b1
        self.config.versioning_propagation["logs-bucket-001"] = "2023-12-01T00:00:00Z"  # Long ago, no delay

        # system/2024/01/01/app.log - 3 versions
        oid1 = self._get_or_create_object(b1, "system/2024/01/01/app.log", "2023-12-01T00:00:00Z")
        lookup = "logs-bucket-001/system/2024/01/01/app.log"

        # v1 (noncurrent)
        v1 = ObjectVersion(
            version_id=self._new_version_id(),
            object_id=oid1, bucket_id=b1.bucket_id, key="system/2024/01/01/app.log",
            size_bytes=4_000_000, etag=_make_etag(4_000_000, 1),
            storage_class="STANDARD", is_latest=False,
            last_modified="2023-12-01T00:00:00Z",
        )
        self.config.object_versions[v1.version_id] = v1
        self.config.version_list[lookup] = [v1.version_id]

        # v2 (noncurrent)
        v2 = ObjectVersion(
            version_id=self._new_version_id(),
            object_id=oid1, bucket_id=b1.bucket_id, key="system/2024/01/01/app.log",
            size_bytes=4_500_000, etag=_make_etag(4_500_000, 2),
            storage_class="STANDARD", is_latest=False,
            last_modified="2023-12-15T00:00:00Z",
        )
        self.config.object_versions[v2.version_id] = v2
        self.config.version_list[lookup].append(v2.version_id)

        # v3 (current)
        v3 = ObjectVersion(
            version_id=self._new_version_id(),
            object_id=oid1, bucket_id=b1.bucket_id, key="system/2024/01/01/app.log",
            size_bytes=5_000_000, etag=_make_etag(5_000_000, 3),
            storage_class="STANDARD", is_latest=True,
            last_modified="2024-01-01T00:00:00Z",
        )
        self.config.object_versions[v3.version_id] = v3
        self.config.version_list[lookup].append(v3.version_id)
        self.config.current_versions[lookup] = v3.version_id

        # system/2024/01/01/web.log - 2 versions
        oid2 = self._get_or_create_object(b1, "system/2024/01/01/web.log", "2023-12-01T00:00:00Z")
        lookup2 = "logs-bucket-001/system/2024/01/01/web.log"
        vw1 = ObjectVersion(
            version_id=self._new_version_id(),
            object_id=oid2, bucket_id=b1.bucket_id, key="system/2024/01/01/web.log",
            size_bytes=2_000_000, etag=_make_etag(2_000_000, 1),
            storage_class="STANDARD", is_latest=False,
            last_modified="2023-12-10T00:00:00Z",
        )
        self.config.object_versions[vw1.version_id] = vw1
        vw2 = ObjectVersion(
            version_id=self._new_version_id(),
            object_id=oid2, bucket_id=b1.bucket_id, key="system/2024/01/01/web.log",
            size_bytes=2_000_000, etag=_make_etag(2_000_000, 2),
            storage_class="STANDARD_IA", is_latest=True,
            last_modified="2024-01-01T00:00:00Z",
        )
        self.config.object_versions[vw2.version_id] = vw2
        self.config.version_list[lookup2] = [vw1.version_id, vw2.version_id]
        self.config.current_versions[lookup2] = vw2.version_id

        # system/2024/01/02/app.log - 1 version
        oid3 = self._get_or_create_object(b1, "system/2024/01/02/app.log", "2024-01-02T00:00:00Z")
        lookup3 = "logs-bucket-001/system/2024/01/02/app.log"
        v3a = ObjectVersion(
            version_id=self._new_version_id(),
            object_id=oid3, bucket_id=b1.bucket_id, key="system/2024/01/02/app.log",
            size_bytes=3_000_000, etag=_make_etag(3_000_000),
            storage_class="STANDARD", is_latest=True,
            last_modified="2024-01-02T00:00:00Z",
        )
        self.config.object_versions[v3a.version_id] = v3a
        self.config.version_list[lookup3] = [v3a.version_id]
        self.config.current_versions[lookup3] = v3a.version_id

        # metrics/monthly.csv - 1 version, GLACIER
        oid4 = self._get_or_create_object(b1, "metrics/monthly.csv", "2023-12-01T00:00:00Z")
        lookup4 = "logs-bucket-001/metrics/monthly.csv"
        v4 = ObjectVersion(
            version_id=self._new_version_id(),
            object_id=oid4, bucket_id=b1.bucket_id, key="metrics/monthly.csv",
            size_bytes=10_000_000, etag=_make_etag(10_000_000),
            storage_class="GLACIER", is_latest=True,
            last_modified="2023-12-01T00:00:00Z",
        )
        self.config.object_versions[v4.version_id] = v4
        self.config.version_list[lookup4] = [v4.version_id]
        self.config.current_versions[lookup4] = v4.version_id

        # backups/daily.2024-01-01.sql - 1 version, DEEP_ARCHIVE
        oid5 = self._get_or_create_object(b1, "backups/daily.2024-01-01.sql", "2024-01-01T00:00:00Z")
        lookup5 = "logs-bucket-001/backups/daily.2024-01-01.sql"
        v5 = ObjectVersion(
            version_id=self._new_version_id(),
            object_id=oid5, bucket_id=b1.bucket_id, key="backups/daily.2024-01-01.sql",
            size_bytes=50_000_000, etag=_make_etag(50_000_000),
            storage_class="DEEP_ARCHIVE", is_latest=True,
            last_modified="2024-01-01T00:00:00Z",
        )
        self.config.object_versions[v5.version_id] = v5
        self.config.version_list[lookup5] = [v5.version_id]
        self.config.current_versions[lookup5] = v5.version_id

        # --- static-assets (us-west-2, versioning=Suspended) ---
        b2 = Bucket(
            bucket_id=self._new_bucket_id(),
            name="static-assets",
            region="us-west-2",
            created_at="2023-06-01T00:00:00Z",
            arn="arn:aws:s3:::static-assets",
            owner_id=self.config.owner_id,
            versioning_status="Suspended",
            block_public_acls=False,
            block_public_policy=False,
            ignore_public_acls=False,
            restrict_public_buckets=False,
        )
        self.config.buckets["static-assets"] = b2

        # index.html
        self._create_version(b2, "index.html", 2048, "STANDARD", content_type="text/html",
                             current_time="2023-06-01T00:00:00Z")
        # error.html
        self._create_version(b2, "error.html", 1024, "STANDARD", content_type="text/html",
                             current_time="2023-06-01T00:00:00Z")
        # images/logo.png
        self._create_version(b2, "images/logo.png", 153600, "STANDARD", content_type="image/png",
                             current_time="2023-06-01T00:00:00Z")
        # scripts/app.js
        self._create_version(b2, "scripts/app.js", 51200, "STANDARD", content_type="application/javascript",
                             current_time="2023-06-15T00:00:00Z")

        # --- data-archive (eu-west-1, unversioned) ---
        b3 = Bucket(
            bucket_id=self._new_bucket_id(),
            name="data-archive",
            region="eu-west-1",
            created_at="2023-01-01T00:00:00Z",
            arn="arn:aws:s3:::data-archive",
            owner_id=self.config.owner_id,
            versioning_status="Unversioned",
        )
        self.config.buckets["data-archive"] = b3

        # reports/2023/Q4/summary.pdf - GLACIER
        self._create_version(b3, "reports/2023/Q4/summary.pdf", 2_000_000, "GLACIER",
                             content_type="application/pdf", current_time="2023-10-01T00:00:00Z")
        # reports/2023/Q3/summary.pdf - GLACIER
        self._create_version(b3, "reports/2023/Q3/summary.pdf", 2_000_000, "GLACIER",
                             content_type="application/pdf", current_time="2023-07-01T00:00:00Z")
        # reports/2023/Q2/summary.pdf - DEEP_ARCHIVE
        self._create_version(b3, "reports/2023/Q2/summary.pdf", 2_000_000, "DEEP_ARCHIVE",
                             content_type="application/pdf", current_time="2023-04-01T00:00:00Z")
        # backups/full-2023-12-31.tar.gz - STANDARD_IA
        self._create_version(b3, "backups/full-2023-12-31.tar.gz", 500_000_000, "STANDARD_IA",
                             content_type="application/gzip", current_time="2023-12-31T00:00:00Z")

        # --- temp-staging (us-east-1, unversioned, empty) ---
        b4 = Bucket(
            bucket_id=self._new_bucket_id(),
            name="temp-staging",
            region="us-east-1",
            created_at="2024-01-01T00:00:00Z",
            arn="arn:aws:s3:::temp-staging",
            owner_id=self.config.owner_id,
            versioning_status="Unversioned",
        )
        self.config.buckets["temp-staging"] = b4

    # ================================================================== #
    #  BUCKET OPERATIONS
    # ================================================================== #

    @tool
    def create_bucket(self, name: str, region: str = "us-east-1",
                      object_lock_enabled: bool = False,
                      tags: Optional[Dict[str, str]] = None) -> dict:
        """Creates a new S3 bucket.

        Validates global name uniqueness, naming rules, and account bucket quota (max 100).
        Default Block Public Access settings are all true.
        If object_lock_enabled=True, versioning is automatically enabled.
        Returns created Bucket details.

        Args:
            name: Globally unique bucket name, 3-63 chars, lowercase letters/numbers/hyphens/periods.
            region: AWS region code (default: us-east-1).
            object_lock_enabled: Whether to enable Object Lock (immutable after creation).
            tags: Initial tags key-value pairs, max 10.

        Returns:
            Dictionary with the created bucket details.
        """
        if tags is None:
            tags = {}
        # Validate name
        self._validate_bucket_name(name)
        # Check region
        if region not in SUPPORTED_REGIONS:
            raise ValueError(f"InvalidRegion: '{region}' is not a supported region")
        # Check global uniqueness (R1)
        if name in self.config.buckets:
            raise ValueError(f"BucketAlreadyExists: bucket name '{name}' already exists")
        # Check quota (C14, G2)
        if len(self.config.buckets) >= 100:
            raise ValueError("TooManyBuckets: account already has 100 buckets")
        # Check tags (G14)
        if len(tags) > 10:
            raise ValueError("ValidationError: max 10 tags per bucket")

        now = self.config.current_time
        bid = self._new_bucket_id()
        bucket = Bucket(
            bucket_id=bid,
            name=name,
            region=region,
            created_at=now,
            arn=f"arn:aws:s3:::{name}",
            object_lock_enabled=object_lock_enabled,
            owner_id=self.config.owner_id,
            versioning_status="Enabled" if object_lock_enabled else "Unversioned",
            tags=dict(tags),
        )
        self.config.buckets[name] = bucket
        if object_lock_enabled:
            # G18: Object Lock forces versioning Enabled
            self.config.versioning_propagation[name] = now

        return {
            "bucket_id": bid,
            "name": name,
            "region": region,
            "arn": bucket.arn,
            "object_lock_enabled": object_lock_enabled,
        }

    @tool
    def list_buckets(self) -> dict:
        """Returns all buckets owned by the account.

        Returns:
            Dictionary with a 'buckets' list.
        """
        buckets_list = []
        for name in sorted(self.config.buckets.keys()):
            b = self.config.buckets[name]
            buckets_list.append({
                "name": b.name,
                "region": b.region,
                "created_at": b.created_at,
                "arn": b.arn,
            })
        return {"buckets": buckets_list}

    @tool
    def get_bucket(self, bucket_name: str) -> dict:
        """Fetches bucket details by name.

        Args:
            bucket_name: Name of the bucket.

        Returns:
            Dictionary with bucket details.
        """
        b = self._get_bucket(bucket_name)
        return {
            "bucket_id": b.bucket_id,
            "name": b.name,
            "region": b.region,
            "created_at": b.created_at,
            "arn": b.arn,
            "object_lock_enabled": b.object_lock_enabled,
            "owner_id": b.owner_id,
            "versioning_status": b.versioning_status,
            "mfa_delete_enabled": b.mfa_delete_enabled,
            "block_public_acls": b.block_public_acls,
            "block_public_policy": b.block_public_policy,
            "ignore_public_acls": b.ignore_public_acls,
            "restrict_public_buckets": b.restrict_public_buckets,
            "tags": dict(b.tags),
        }

    @tool
    def delete_bucket(self, bucket_name: str) -> dict:
        """Deletes an empty bucket.

        The bucket must contain no objects (across all versions) and no incomplete multipart uploads.

        Args:
            bucket_name: Name of bucket to delete.

        Returns:
            Dictionary confirming deletion.
        """
        b = self._get_bucket(bucket_name)
        self._check_bucket_empty(b)
        # Clean up all associated data
        del self.config.buckets[bucket_name]
        # Remove versioning propagation tracking
        self.config.versioning_propagation.pop(bucket_name, None)
        # Clean up lifecycle rules
        self.config.lifecycle_rules.pop(b.bucket_id, None)
        # Clean up bucket policy
        self.config.bucket_policies.pop(b.bucket_id, None)
        # Clean up website
        self.config.website_configs.pop(b.bucket_id, None)
        # Clean up CORS
        self.config.cors_configs.pop(b.bucket_id, None)
        # Clean up encryption
        self.config.encryption_configs.pop(b.bucket_id, None)
        # Clean up object lock config
        self.config.object_lock_configs.pop(b.bucket_id, None)
        return {"message": f"Bucket '{bucket_name}' deleted successfully"}

    # ================================================================== #
    #  VERSIONING
    # ================================================================== #

    @tool
    def put_bucket_versioning(self, bucket_name: str, status: str) -> dict:
        """Sets versioning state: 'Enabled' or 'Suspended'.

        Once Enabled, cannot return to 'Unversioned' (only toggle between Enabled/Suspended).
        If bucket has object_lock_enabled=True, versioning is already enabled and cannot be changed.
        Simulates 15-minute propagation delay on first enable.

        Args:
            bucket_name: Bucket name.
            status: 'Enabled' or 'Suspended'.

        Returns:
            Dictionary confirming the versioning change.
        """
        if status not in ("Enabled", "Suspended"):
            raise ValueError("InvalidArgument: status must be 'Enabled' or 'Suspended'")
        b = self._get_bucket(bucket_name)
        if b.object_lock_enabled:
            raise ValueError("InvalidBucketState: Object Lock enabled buckets cannot change versioning")
        if b.versioning_status == "Unversioned" and status == "Enabled":
            b.versioning_status = "Enabled"
            self.config.versioning_propagation[bucket_name] = self.config.current_time
        elif b.versioning_status == "Enabled" and status == "Suspended":
            b.versioning_status = "Suspended"
        elif b.versioning_status == "Suspended" and status == "Enabled":
            b.versioning_status = "Enabled"
        elif b.versioning_status == "Unversioned" and status == "Suspended":
            raise ValueError("InvalidArgument: cannot set Suspended on an Unversioned bucket; enable versioning first")
        return {"bucket_name": bucket_name, "versioning_status": b.versioning_status}

    @tool
    def get_bucket_versioning(self, bucket_name: str) -> dict:
        """Returns versioning status and MFA delete status.

        Args:
            bucket_name: Bucket name.

        Returns:
            Dictionary with versioning details.
        """
        b = self._get_bucket(bucket_name)
        return {
            "bucket_name": bucket_name,
            "versioning_status": b.versioning_status,
            "mfa_delete_enabled": b.mfa_delete_enabled,
        }

    # ================================================================== #
    #  BUCKET POLICY
    # ================================================================== #

    @tool
    def put_bucket_policy(self, bucket_name: str, policy_document: str,
                          confirm_remove_self_bucket_access: bool = False) -> dict:
        """Attaches a JSON policy document to the bucket.

        Validates JSON syntax and checks for self-access removal.

        Args:
            bucket_name: Bucket name.
            policy_document: IAM policy in JSON format, max 20KB.
            confirm_remove_self_bucket_access: Confirm if policy might remove owner access.

        Returns:
            Dictionary confirming policy application.
        """
        b = self._get_bucket(bucket_name)
        # Validate JSON
        try:
            parsed = json.loads(policy_document)
        except json.JSONDecodeError:
            raise ValueError("MalformedPolicy: policy document is not valid JSON")
        # Check size (C8)
        if len(policy_document) > 20_480:
            raise ValueError("MalformedPolicy: policy document must not exceed 20 KB")
        # Check for self-access removal (G19)
        # Simple heuristic: check if there's a Deny on the owner
        statements = parsed.get("Statement", [])
        for stmt in statements:
            if stmt.get("Effect") == "Deny":
                principal = stmt.get("Principal", {})
                if principal == "*" or (isinstance(principal, dict) and "AWS" in principal):
                    resource = stmt.get("Resource", [])
                    if isinstance(resource, str):
                        resource = [resource]
                    for r in resource:
                        if b.arn in r or f"{b.arn}/*" in r:
                            if not confirm_remove_self_bucket_access:
                                raise ValueError(
                                    "MalformedPolicy: policy may remove owner access; "
                                    "set confirm_remove_self_bucket_access=true to proceed"
                                )
        # Apply policy
        bp = BucketPolicy(
            bucket_id=b.bucket_id,
            policy_document=policy_document,
        )
        self.config.bucket_policies[b.bucket_id] = bp
        return {"bucket_name": bucket_name, "message": "Policy applied"}

    @tool
    def get_bucket_policy(self, bucket_name: str) -> dict:
        """Returns the BucketPolicy attached to the bucket.

        Args:
            bucket_name: Bucket name.

        Returns:
            Dictionary with policy document.
        """
        b = self._get_bucket(bucket_name)
        bp = self.config.bucket_policies.get(b.bucket_id)
        if bp is None:
            raise ValueError("NoSuchBucketPolicy: no policy exists for this bucket")
        return {"bucket_name": bucket_name, "policy_document": bp.policy_document}

    @tool
    def delete_bucket_policy(self, bucket_name: str) -> dict:
        """Removes the policy from the bucket. Idempotent.

        Args:
            bucket_name: Bucket name.

        Returns:
            Dictionary confirming deletion.
        """
        b = self._get_bucket(bucket_name)
        self.config.bucket_policies.pop(b.bucket_id, None)
        return {"bucket_name": bucket_name, "message": "Policy deleted"}

    # ================================================================== #
    #  LIFECYCLE
    # ================================================================== #

    @tool
    def put_bucket_lifecycle_configuration(self, bucket_name: str, rules: list) -> dict:
        """Replaces all lifecycle rules on a bucket.

        Validates rules: max 1000, ID uniqueness, transition ordering, minimum days.

        Args:
            bucket_name: Bucket name.
            rules: Array of LifecycleRule objects.

        Returns:
            Dictionary confirming the configuration.
        """
        b = self._get_bucket(bucket_name)
        validated = self._validate_lifecycle_rules(rules, b.bucket_id)
        self.config.lifecycle_rules[b.bucket_id] = validated
        return {"bucket_name": bucket_name, "rules_count": len(validated)}

    @tool
    def get_bucket_lifecycle_configuration(self, bucket_name: str) -> dict:
        """Returns the lifecycle rules for a bucket.

        Args:
            bucket_name: Bucket name.

        Returns:
            Dictionary with lifecycle rules.
        """
        b = self._get_bucket(bucket_name)
        rules = self.config.lifecycle_rules.get(b.bucket_id)
        if rules is None or len(rules) == 0:
            raise ValueError("NoSuchLifecycleConfiguration: no lifecycle configuration exists")
        return {
            "bucket_name": bucket_name,
            "rules": [r.model_dump() for r in rules],
        }

    @tool
    def delete_bucket_lifecycle(self, bucket_name: str) -> dict:
        """Removes all lifecycle rules. Idempotent.

        Args:
            bucket_name: Bucket name.

        Returns:
            Dictionary confirming deletion.
        """
        b = self._get_bucket(bucket_name)
        self.config.lifecycle_rules.pop(b.bucket_id, None)
        return {"bucket_name": bucket_name, "message": "Lifecycle configuration deleted"}

    # ================================================================== #
    #  STATIC WEBSITE
    # ================================================================== #

    @tool
    def put_bucket_website(self, bucket_name: str, index_document: Optional[str] = None,
                           error_document: Optional[str] = None,
                           redirect_all_requests_to_hostname: Optional[str] = None,
                           redirect_all_requests_to_protocol: Optional[str] = None,
                           routing_rules: Optional[list] = None) -> dict:
        """Configures static website hosting on the bucket.

        Requires index_document or redirect_all_requests_to_hostname.

        Args:
            bucket_name: Bucket name.
            index_document: Index document filename (e.g. index.html).
            error_document: Custom error document filename.
            redirect_all_requests_to_hostname: Hostname for redirecting all requests.
            redirect_all_requests_to_protocol: 'http' or 'https'.
            routing_rules: List of routing rule dicts (max 50).

        Returns:
            Dictionary confirming the configuration.
        """
        b = self._get_bucket(bucket_name)
        if not index_document and not redirect_all_requests_to_hostname:
            raise ValueError("MalformedXML: either index_document or redirect_all_requests_to_hostname is required")
        if routing_rules is None:
            routing_rules = []
        if len(routing_rules) > 50:
            raise ValueError("MalformedXML: max 50 routing rules")
        wc = WebsiteConfig(
            bucket_id=b.bucket_id,
            index_document=index_document,
            error_document=error_document,
            redirect_all_requests_to_hostname=redirect_all_requests_to_hostname,
            redirect_all_requests_to_protocol=redirect_all_requests_to_protocol,
            routing_rules=list(routing_rules),
        )
        self.config.website_configs[b.bucket_id] = wc
        endpoint = f"http://{bucket_name}.s3-website-{b.region}.amazonaws.com"
        return {"bucket_name": bucket_name, "website_endpoint": endpoint}

    @tool
    def get_bucket_website(self, bucket_name: str) -> dict:
        """Returns the website configuration.

        Args:
            bucket_name: Bucket name.

        Returns:
            Dictionary with website configuration.
        """
        b = self._get_bucket(bucket_name)
        wc = self.config.website_configs.get(b.bucket_id)
        if wc is None:
            raise ValueError("NoSuchWebsiteConfiguration: no website configuration exists")
        return {
            "bucket_name": bucket_name,
            "index_document": wc.index_document,
            "error_document": wc.error_document,
            "redirect_all_requests_to_hostname": wc.redirect_all_requests_to_hostname,
            "redirect_all_requests_to_protocol": wc.redirect_all_requests_to_protocol,
            "routing_rules": wc.routing_rules,
        }

    @tool
    def delete_bucket_website(self, bucket_name: str) -> dict:
        """Removes website configuration. Idempotent.

        Args:
            bucket_name: Bucket name.

        Returns:
            Dictionary confirming deletion.
        """
        b = self._get_bucket(bucket_name)
        self.config.website_configs.pop(b.bucket_id, None)
        return {"bucket_name": bucket_name, "message": "Website configuration deleted"}

    # ================================================================== #
    #  CORS
    # ================================================================== #

    @tool
    def put_bucket_cors(self, bucket_name: str, cors_rules: list) -> dict:
        """Sets CORS configuration with up to 100 rules. Replaces existing rules.

        Args:
            bucket_name: Bucket name.
            cors_rules: Array of CORS rule objects (max 100).

        Returns:
            Dictionary confirming configuration.
        """
        b = self._get_bucket(bucket_name)
        if len(cors_rules) > 100:
            raise ValueError("MalformedXML: max 100 CORS rules")
        cc = CORSConfig(bucket_id=b.bucket_id, cors_rules=list(cors_rules))
        self.config.cors_configs[b.bucket_id] = cc
        return {"bucket_name": bucket_name, "rules_count": len(cors_rules)}

    @tool
    def get_bucket_cors(self, bucket_name: str) -> dict:
        """Returns CORS rules for a bucket.

        Args:
            bucket_name: Bucket name.

        Returns:
            Dictionary with CORS rules.
        """
        b = self._get_bucket(bucket_name)
        cc = self.config.cors_configs.get(b.bucket_id)
        if cc is None:
            raise ValueError("NoSuchCorsConfiguration: no CORS configuration exists")
        return {"bucket_name": bucket_name, "cors_rules": cc.cors_rules}

    @tool
    def delete_bucket_cors(self, bucket_name: str) -> dict:
        """Removes CORS configuration. Idempotent.

        Args:
            bucket_name: Bucket name.

        Returns:
            Dictionary confirming deletion.
        """
        b = self._get_bucket(bucket_name)
        self.config.cors_configs.pop(b.bucket_id, None)
        return {"bucket_name": bucket_name, "message": "CORS configuration deleted"}

    # ================================================================== #
    #  ENCRYPTION
    # ================================================================== #

    @tool
    def put_bucket_encryption(self, bucket_name: str, encryption_rule: dict) -> dict:
        """Sets default encryption on the bucket.

        Args:
            bucket_name: Bucket name.
            encryption_rule: Dict with 'ApplyServerSideEncryptionByDefault' containing
                             'SSEAlgorithm' and optional 'KMSMasterKeyID'.

        Returns:
            Dictionary confirming configuration.
        """
        b = self._get_bucket(bucket_name)
        if not isinstance(encryption_rule, dict):
            raise ValueError("MalformedXML: encryption_rule must be a dict")
        default_enc = encryption_rule.get("ApplyServerSideEncryptionByDefault", {})
        if not isinstance(default_enc, dict) or "SSEAlgorithm" not in default_enc:
            raise ValueError("MalformedXML: ApplyServerSideEncryptionByDefault with SSEAlgorithm required")
        self.config.encryption_configs[b.bucket_id] = dict(encryption_rule)
        return {"bucket_name": bucket_name, "message": "Encryption configuration applied"}

    @tool
    def get_bucket_encryption(self, bucket_name: str) -> dict:
        """Returns the default encryption configuration.

        Args:
            bucket_name: Bucket name.

        Returns:
            Dictionary with encryption configuration.
        """
        b = self._get_bucket(bucket_name)
        enc = self.config.encryption_configs.get(b.bucket_id)
        if enc is None:
            raise ValueError("NoSuchEncryptionConfiguration: no encryption configuration exists")
        return {"bucket_name": bucket_name, "encryption_rule": enc}

    @tool
    def delete_bucket_encryption(self, bucket_name: str) -> dict:
        """Removes default encryption. Idempotent.

        Args:
            bucket_name: Bucket name.

        Returns:
            Dictionary confirming deletion.
        """
        b = self._get_bucket(bucket_name)
        self.config.encryption_configs.pop(b.bucket_id, None)
        return {"bucket_name": bucket_name, "message": "Encryption configuration deleted"}

    # ================================================================== #
    #  PUBLIC ACCESS BLOCK
    # ================================================================== #

    @tool
    def put_public_access_block(self, bucket_name: str,
                                block_public_acls: bool = True,
                                block_public_policy: bool = True,
                                ignore_public_acls: bool = True,
                                restrict_public_buckets: bool = True) -> dict:
        """Sets Block Public Access settings at bucket level.

        Args:
            bucket_name: Bucket name.
            block_public_acls: Block public ACLs.
            block_public_policy: Block public bucket policies.
            ignore_public_acls: Ignore public ACLs.
            restrict_public_buckets: Restrict public buckets.

        Returns:
            Dictionary confirming configuration.
        """
        b = self._get_bucket(bucket_name)
        b.block_public_acls = block_public_acls
        b.block_public_policy = block_public_policy
        b.ignore_public_acls = ignore_public_acls
        b.restrict_public_buckets = restrict_public_buckets
        return {
            "bucket_name": bucket_name,
            "block_public_acls": block_public_acls,
            "block_public_policy": block_public_policy,
            "ignore_public_acls": ignore_public_acls,
            "restrict_public_buckets": restrict_public_buckets,
        }

    @tool
    def get_public_access_block(self, bucket_name: str) -> dict:
        """Returns Block Public Access settings for the bucket.

        Args:
            bucket_name: Bucket name.

        Returns:
            Dictionary with Block Public Access settings.
        """
        b = self._get_bucket(bucket_name)
        return {
            "bucket_name": bucket_name,
            "block_public_acls": b.block_public_acls,
            "block_public_policy": b.block_public_policy,
            "ignore_public_acls": b.ignore_public_acls,
            "restrict_public_buckets": b.restrict_public_buckets,
        }

    # ================================================================== #
    #  BUCKET TAGGING
    # ================================================================== #

    @tool
    def put_bucket_tagging(self, bucket_name: str, tags: Dict[str, str]) -> dict:
        """Replaces all existing tags on the bucket.

        Args:
            bucket_name: Bucket name.
            tags: Tags key-value pairs, max 10.

        Returns:
            Dictionary confirming update.
        """
        b = self._get_bucket(bucket_name)
        if len(tags) > 10:
            raise ValueError("ValidationError: max 10 tags per bucket")
        b.tags = dict(tags)
        return {"bucket_name": bucket_name, "tags": dict(tags)}

    @tool
    def get_bucket_tagging(self, bucket_name: str) -> dict:
        """Returns tags for the bucket.

        Args:
            bucket_name: Bucket name.

        Returns:
            Dictionary with tags.
        """
        b = self._get_bucket(bucket_name)
        if not b.tags:
            raise ValueError("NoSuchTagSet: no tags exist")
        return {"bucket_name": bucket_name, "tags": dict(b.tags)}

    @tool
    def delete_bucket_tagging(self, bucket_name: str) -> dict:
        """Deletes all tags from the bucket. Idempotent.

        Args:
            bucket_name: Bucket name.

        Returns:
            Dictionary confirming deletion.
        """
        b = self._get_bucket(bucket_name)
        b.tags = {}
        return {"bucket_name": bucket_name, "message": "Tags deleted"}

    # ================================================================== #
    #  OBJECT OPERATIONS
    # ================================================================== #

    @tool
    def put_object(self, bucket_name: str, key: str, body: int,
                   content_type: str = "binary/octet-stream",
                   content_encoding: Optional[str] = None,
                   content_disposition: Optional[str] = None,
                   cache_control: Optional[str] = None,
                   expires: Optional[str] = None,
                   metadata: Optional[Dict[str, str]] = None,
                   storage_class: str = "STANDARD",
                   server_side_encryption: Optional[str] = None,
                   ssekms_key_id: Optional[str] = None,
                   sse_customer_algorithm: Optional[str] = None,
                   tagging: Optional[Dict[str, str]] = None,
                   object_lock_mode: Optional[str] = None,
                   object_lock_retain_until_date: Optional[str] = None,
                   object_lock_legal_hold_status: Optional[str] = None,
                   if_none_match: bool = False) -> dict:
        """Stores an object in a bucket.

        Max 5 GB for single PUT (body > 5GB returns EntityTooLarge).
        If bucket versioning is Enabled, creates a new version.
        If Suspended, replaces the 'null' version.
        If unversioned, overwrites permanently.

        Args:
            bucket_name: Bucket name.
            key: Object key, 1-1024 bytes.
            body: Simulated body size in bytes (0 to 5GB).
            content_type: MIME type.
            content_encoding: HTTP Content-Encoding.
            content_disposition: HTTP Content-Disposition.
            cache_control: HTTP Cache-Control.
            expires: ISO 8601 Expires.
            metadata: User-defined metadata dict.
            storage_class: Storage class.
            server_side_encryption: AES256 or aws:kms.
            ssekms_key_id: KMS key ARN.
            sse_customer_algorithm: AES256 for SSE-C.
            tagging: Object tags, max 10 pairs.
            object_lock_mode: GOVERNANCE or COMPLIANCE.
            object_lock_retain_until_date: ISO 8601 retention date.
            object_lock_legal_hold_status: ON or OFF.
            if_none_match: If True and key exists, return 412 PreconditionFailed.

        Returns:
            Dictionary with object metadata.
        """
        b = self._get_bucket(bucket_name)
        if metadata is None:
            metadata = {}
        if tagging is None:
            tagging = {}
        now = self.config.current_time

        # Check body size (G4, C4)
        if body > 5_368_709_120:
            raise ValueError("EntityTooLarge: single PUT max 5 GB, use multipart upload for larger objects")

        # Validate storage class
        self._validate_storage_class(storage_class)

        # Validate encryption
        self._validate_encryption(server_side_encryption, ssekms_key_id)

        # Check tags
        if len(tagging) > 10:
            raise ValueError("ValidationError: max 10 tags per object")

        # Check propagation delay (G6)
        if b.versioning_status == "Enabled":
            self._check_propagation(bucket_name)

        # Check if_none_match (G15)
        lookup = f"{bucket_name}/{key}"
        current_vid = self.config.current_versions.get(lookup)
        if if_none_match and current_vid is not None:
            raise ValueError("PreconditionFailed: object already exists (if_none_match=true)")

        # Object Lock checks
        if object_lock_mode or object_lock_retain_until_date or object_lock_legal_hold_status:
            if not b.object_lock_enabled:
                raise ValueError("InvalidRequest: Object Lock is not enabled on this bucket")

        legal_hold = object_lock_legal_hold_status or "OFF"
        retention_mode = object_lock_mode
        retain_until = object_lock_retain_until_date

        # Create the version
        vid = self._create_version(
            bucket=b, key=key, size_bytes=body, storage_class=storage_class,
            content_type=content_type, content_encoding=content_encoding,
            content_disposition=content_disposition, cache_control=cache_control,
            expires=expires, metadata=metadata,
            server_side_encryption=server_side_encryption,
            ssekms_key_id=ssekms_key_id,
            sse_customer_algorithm=sse_customer_algorithm,
            current_time=now,
            legal_hold_status=legal_hold,
            retention_mode=retention_mode,
            retain_until_date=retain_until,
            tags=tagging,
        )
        ver = self.config.object_versions[vid]

        return {
            "bucket_name": bucket_name,
            "key": key,
            "version_id": vid,
            "etag": ver.etag,
            "storage_class": storage_class,
            "size_bytes": body,
        }

    @tool
    def get_object(self, bucket_name: str, key: str,
                   version_id: Optional[str] = None,
                   if_match: Optional[str] = None,
                   if_none_match: Optional[str] = None,
                   if_modified_since: Optional[str] = None,
                   if_unmodified_since: Optional[str] = None) -> dict:
        """Retrieves object metadata.

        If version_id omitted, returns the latest version.
        If object is GLACIER/DEEP_ARCHIVE and not restored, returns InvalidObjectState.
        Supports conditional headers (if_match, if_none_match, if_modified_since, if_unmodified_since).

        Args:
            bucket_name: Bucket name.
            key: Object key.
            version_id: Specific version ID.
            if_match: ETag to match.
            if_none_match: ETag to not match.
            if_modified_since: ISO 8601 date.
            if_unmodified_since: ISO 8601 date.

        Returns:
            Dictionary with object metadata.
        """
        b = self._get_bucket(bucket_name)
        lookup = f"{bucket_name}/{key}"

        # Resolve version
        internal_vid = self._resolve_version(b, key, version_id)
        ver = self.config.object_versions.get(internal_vid)
        if ver is None:
            raise ValueError("NoSuchKey: the specified key does not exist")
        if ver.bucket_id != b.bucket_id or ver.key != key:
            raise ValueError("NoSuchKey: the specified key does not exist")

        # Check delete marker
        if ver.is_delete_marker:
            raise ValueError("NoSuchKey: the specified key was deleted (delete marker)")

        # Check archived state (R16, G11)
        if self._is_archived(ver.storage_class):
            restore = self.config.restore_requests.get(ver.version_id)
            if restore is None or restore.status != "completed":
                raise ValueError("InvalidObjectState: object is in GLACIER/DEEP_ARCHIVE and must be restored first")

        # Conditional headers
        if if_match and ver.etag != if_match:
            raise ValueError("PreconditionFailed: ETag does not match")
        if if_none_match and ver.etag == if_none_match:
            raise ValueError("NotModified: ETag matches if_none_match")
        if if_modified_since and ver.last_modified <= if_modified_since:
            raise ValueError("NotModified: object not modified since specified date")
        if if_unmodified_since and ver.last_modified > if_unmodified_since:
            raise ValueError("PreconditionFailed: object was modified since specified date")

        return {
            "bucket_name": bucket_name,
            "key": key,
            "version_id": ver.version_id,
            "size_bytes": ver.size_bytes,
            "etag": ver.etag,
            "storage_class": ver.storage_class,
            "content_type": ver.content_type,
            "content_encoding": ver.content_encoding,
            "content_disposition": ver.content_disposition,
            "cache_control": ver.cache_control,
            "expires": ver.expires,
            "metadata": dict(ver.metadata),
            "is_encrypted": ver.is_encrypted,
            "last_modified": ver.last_modified,
            "legal_hold_status": ver.legal_hold_status,
            "retention_mode": ver.retention_mode,
            "retain_until_date": ver.retain_until_date,
            "is_delete_marker": ver.is_delete_marker,
            "is_latest": ver.is_latest,
        }

    @tool
    def delete_object(self, bucket_name: str, key: str,
                      version_id: Optional[str] = None,
                      bypass_governance_retention: bool = False) -> dict:
        """Deletes an object.

        If versioning Enabled and no version_id specified, creates a delete marker.
        If version_id specified, permanently deletes that version.
        If versioning Suspended and no version_id, marks 'null' version as delete marker.
        If unversioned, permanently deletes.

        Args:
            bucket_name: Bucket name.
            key: Object key.
            version_id: Specific version to delete.
            bypass_governance_retention: Bypass GOVERNANCE retention.

        Returns:
            Dictionary confirming deletion.
        """
        b = self._get_bucket(bucket_name)
        lookup = f"{bucket_name}/{key}"
        now = self.config.current_time

        # Check propagation delay (G6)
        if b.versioning_status == "Enabled":
            self._check_propagation(bucket_name)

        if b.versioning_status == "Enabled":
            if version_id:
                # Permanent delete of a specific version
                ver = self._get_version(version_id)
                if ver.bucket_id != b.bucket_id or ver.key != key:
                    raise ValueError("NoSuchKey: the specified version does not match")
                self._check_object_lock_delete(ver, bypass_governance_retention)
                # Remove the version
                del self.config.object_versions[version_id]
                self.config.object_tags.pop(version_id, None)
                # Update version list
                vlist = self.config.version_list.get(lookup, [])
                if version_id in vlist:
                    vlist.remove(version_id)
                # If this was the current version, update current
                if self.config.current_versions.get(lookup) == version_id:
                    if vlist:
                        # Make the previous version latest
                        last_vid = vlist[-1]
                        last_ver = self.config.object_versions.get(last_vid)
                        if last_ver:
                            last_ver.is_latest = True
                            self.config.current_versions[lookup] = last_vid
                    else:
                        self.config.current_versions.pop(lookup, None)
                return {"bucket_name": bucket_name, "key": key, "version_id": version_id, "delete_marker": False}
            else:
                # Create a delete marker
                self._create_version(
                    bucket=b, key=key, size_bytes=0, storage_class="STANDARD",
                    current_time=now, is_delete_marker=True,
                )
                # The current version is now the delete marker
                return {"bucket_name": bucket_name, "key": key, "version_id": self.config.current_versions[lookup], "delete_marker": True}

        elif b.versioning_status == "Suspended":
            current_vid = self.config.current_versions.get(lookup)
            # Handle "null" version_id for suspended buckets
            if version_id:
                # If user passed 'null', resolve to the actual internal version_id
                if version_id == "null":
                    if current_vid is None:
                        raise ValueError("NoSuchKey: the specified key does not exist")
                    ver = self.config.object_versions.get(current_vid)
                    if ver is None:
                        raise ValueError("NoSuchKey: the specified key does not exist")
                    version_id = current_vid
                else:
                    ver = self._get_version(version_id)
                self._check_object_lock_delete(ver, bypass_governance_retention)
                del self.config.object_versions[version_id]
                self.config.object_tags.pop(version_id, None)
                if self.config.current_versions.get(lookup) == version_id:
                    self.config.current_versions.pop(lookup, None)
                return {"bucket_name": bucket_name, "key": key, "version_id": "null", "delete_marker": False}
            elif current_vid:
                ver = self.config.object_versions.get(current_vid)
                if ver:
                    self._check_object_lock_delete(ver, bypass_governance_retention)
                    # Mark as delete marker
                    ver.is_delete_marker = True
                    return {"bucket_name": bucket_name, "key": key, "version_id": "null", "delete_marker": True}
            raise ValueError("NoSuchKey: the specified key does not exist")

        else:
            # Unversioned — permanent delete
            current_vid = self.config.current_versions.get(lookup)
            if current_vid:
                ver = self.config.object_versions.get(current_vid)
                if ver:
                    self._check_object_lock_delete(ver, bypass_governance_retention)
                    del self.config.object_versions[current_vid]
                    self.config.object_tags.pop(current_vid, None)
                self.config.current_versions.pop(lookup, None)
                self.config.version_list.pop(lookup, None)
                # Clean up object mapping
                oid = self.config.bucket_key_to_object.get(lookup)
                if oid:
                    self.config.objects.pop(oid, None)
                    self.config.bucket_key_to_object.pop(lookup, None)
                return {"bucket_name": bucket_name, "key": key, "version_id": current_vid, "delete_marker": False}
            raise ValueError("NoSuchKey: the specified key does not exist")

    @tool
    def delete_objects(self, bucket_name: str, objects: list,
                       quiet: bool = False,
                       bypass_governance_retention: bool = False) -> dict:
        """Batch delete up to 1000 keys.

        Args:
            bucket_name: Bucket name.
            objects: List of {Key, VersionId?} dicts, max 1000.
            quiet: If True, only return errors.
            bypass_governance_retention: Bypass GOVERNANCE retention for all objects.

        Returns:
            Dictionary with deleted/error results.
        """
        b = self._get_bucket(bucket_name)
        if len(objects) > 1000:
            raise ValueError("MalformedXML: max 1000 objects per request")
        deleted = []
        errors = []
        for obj in objects:
            obj_key = obj.get("Key", "") if isinstance(obj, dict) else ""
            obj_vid = obj.get("VersionId") if isinstance(obj, dict) else None
            if not obj_key:
                continue
            try:
                result = self.delete_object(
                    bucket_name=bucket_name,
                    key=obj_key,
                    version_id=obj_vid,
                    bypass_governance_retention=bypass_governance_retention,
                )
                if not quiet:
                    deleted.append({"Key": obj_key, "VersionId": result.get("version_id")})
            except ValueError as e:
                err_msg = str(e).split(":", 1)[0] if ":" in str(e) else str(e)
                errors.append({"Key": obj_key, "Code": err_msg, "Message": str(e)})
        if quiet:
            return {"errors": errors}
        return {"deleted": deleted, "errors": errors}

    @tool
    def copy_object(self, source_bucket: str, source_key: str,
                    destination_bucket: str, destination_key: str,
                    source_version_id: Optional[str] = None,
                    metadata_directive: str = "COPY",
                    storage_class: Optional[str] = None,
                    server_side_encryption: Optional[str] = None,
                    tagging_directive: str = "COPY",
                    metadata: Optional[Dict[str, str]] = None,
                    tagging: Optional[Dict[str, str]] = None,
                    object_lock_mode: Optional[str] = None,
                    object_lock_retain_until_date: Optional[str] = None,
                    object_lock_legal_hold_status: Optional[str] = None) -> dict:
        """Copies an object up to 5 GB.

        Metadata and tags are copied from source unless directive is 'REPLACE'.
        Source object in GLACIER/DEEP_ARCHIVE and not restored fails.

        Args:
            source_bucket: Source bucket name.
            source_key: Source object key.
            destination_bucket: Destination bucket name.
            destination_key: Destination object key.
            source_version_id: Optional source version.
            metadata_directive: 'COPY' or 'REPLACE'.
            storage_class: Storage class for destination.
            server_side_encryption: Encryption for destination.
            tagging_directive: 'COPY' or 'REPLACE'.
            metadata: New metadata if REPLACE.
            tagging: New tags if REPLACE.
            object_lock_mode: Lock mode for destination.
            object_lock_retain_until_date: Retention date.
            object_lock_legal_hold_status: Legal hold status.

        Returns:
            Dictionary with copy result.
        """
        src_b = self._get_bucket(source_bucket)
        dst_b = self._get_bucket(destination_bucket)
        src_lookup = f"{source_bucket}/{source_key}"
        now = self.config.current_time

        # Resolve source version
        if source_version_id:
            src_ver = self._get_version(source_version_id)
            if src_ver.bucket_id != src_b.bucket_id or src_ver.key != source_key:
                raise ValueError("NoSuchKey: source version not found")
        else:
            src_vid = self.config.current_versions.get(src_lookup)
            if src_vid is None:
                raise ValueError("NoSuchKey: source key not found")
            src_ver = self.config.object_versions.get(src_vid)
            if src_ver is None:
                raise ValueError("NoSuchKey: source key not found")

        if src_ver.is_delete_marker:
            raise ValueError("NoSuchKey: source is a delete marker")

        # Check archived (D7)
        if self._is_archived(src_ver.storage_class):
            restore = self.config.restore_requests.get(src_ver.version_id)
            if restore is None or restore.status != "completed":
                raise ValueError("InvalidObjectState: source is in GLACIER/DEEP_ARCHIVE and not restored")

        # Check size (R15, G16)
        if src_ver.size_bytes > 5_368_709_120:
            raise ValueError("EntityTooLarge: copy max 5 GB, use multipart upload copy for larger objects")

        # Determine metadata and tags
        if metadata_directive == "REPLACE":
            dst_metadata = metadata or {}
        else:
            dst_metadata = dict(src_ver.metadata)

        if tagging_directive == "REPLACE":
            dst_tagging = tagging or {}
        else:
            dst_tagging = dict(self.config.object_tags.get(src_ver.version_id, {}))

        dst_storage_class = storage_class or src_ver.storage_class
        dst_encryption = server_side_encryption or src_ver.server_side_encryption

        # Validate
        self._validate_storage_class(dst_storage_class)
        self._validate_encryption(dst_encryption, None)

        # Object lock for destination
        if object_lock_mode or object_lock_retain_until_date or object_lock_legal_hold_status:
            if not dst_b.object_lock_enabled:
                raise ValueError("InvalidRequest: Object Lock not enabled on destination bucket")

        legal_hold = object_lock_legal_hold_status or "OFF"
        ret_mode = object_lock_mode
        ret_until = object_lock_retain_until_date

        # Create destination version
        vid = self._create_version(
            bucket=dst_b, key=destination_key, size_bytes=src_ver.size_bytes,
            storage_class=dst_storage_class,
            content_type=src_ver.content_type,
            content_encoding=src_ver.content_encoding,
            content_disposition=src_ver.content_disposition,
            cache_control=src_ver.cache_control,
            expires=src_ver.expires,
            metadata=dst_metadata,
            server_side_encryption=dst_encryption,
            current_time=now,
            legal_hold_status=legal_hold,
            retention_mode=ret_mode,
            retain_until_date=ret_until,
            tags=dst_tagging,
        )
        ver = self.config.object_versions[vid]

        return {
            "source_bucket": source_bucket,
            "source_key": source_key,
            "destination_bucket": destination_bucket,
            "destination_key": destination_key,
            "version_id": vid,
            "etag": ver.etag,
            "size_bytes": ver.size_bytes,
        }

    @tool
    def head_object(self, bucket_name: str, key: str,
                    version_id: Optional[str] = None) -> dict:
        """Returns object metadata without the body.

        Args:
            bucket_name: Bucket name.
            key: Object key.
            version_id: Version ID.

        Returns:
            Dictionary with object metadata.
        """
        return self.get_object(bucket_name, key, version_id=version_id)

    # ================================================================== #
    #  OBJECT TAGGING
    # ================================================================== #

    @tool
    def put_object_tagging(self, bucket_name: str, key: str,
                           version_id: Optional[str] = None,
                           tagging: Optional[Dict[str, str]] = None) -> dict:
        """Replaces all tags on an object/version. Max 10 tags.

        Args:
            bucket_name: Bucket name.
            key: Object key.
            version_id: Version ID.
            tagging: Tags key-value pairs, max 10.

        Returns:
            Dictionary confirming update.
        """
        b = self._get_bucket(bucket_name)
        if tagging is None:
            tagging = {}
        if len(tagging) > 10:
            raise ValueError("ValidationError: max 10 tags per object")
        lookup = f"{bucket_name}/{key}"
        if version_id:
            ver = self._get_version(version_id)
            if ver.bucket_id != b.bucket_id or ver.key != key:
                raise ValueError("NoSuchKey: version not found")
        else:
            vid = self.config.current_versions.get(lookup)
            if vid is None:
                raise ValueError("NoSuchKey: key not found")
            version_id = vid
        self.config.object_tags[version_id] = dict(tagging)
        return {"bucket_name": bucket_name, "key": key, "version_id": version_id, "tags": dict(tagging)}

    @tool
    def get_object_tagging(self, bucket_name: str, key: str,
                           version_id: Optional[str] = None) -> dict:
        """Returns tags on an object/version.

        Args:
            bucket_name: Bucket name.
            key: Object key.
            version_id: Version ID.

        Returns:
            Dictionary with tags.
        """
        b = self._get_bucket(bucket_name)
        lookup = f"{bucket_name}/{key}"
        if version_id:
            ver = self._get_version(version_id)
            if ver.bucket_id != b.bucket_id or ver.key != key:
                raise ValueError("NoSuchKey: version not found")
        else:
            vid = self.config.current_versions.get(lookup)
            if vid is None:
                raise ValueError("NoSuchKey: key not found")
            version_id = vid
        tags = self.config.object_tags.get(version_id, {})
        return {"bucket_name": bucket_name, "key": key, "version_id": version_id, "tags": dict(tags)}

    @tool
    def delete_object_tagging(self, bucket_name: str, key: str,
                              version_id: Optional[str] = None) -> dict:
        """Removes all tags from an object/version. Idempotent.

        Args:
            bucket_name: Bucket name.
            key: Object key.
            version_id: Version ID.

        Returns:
            Dictionary confirming deletion.
        """
        b = self._get_bucket(bucket_name)
        lookup = f"{bucket_name}/{key}"
        if version_id:
            ver = self._get_version(version_id)
            if ver.bucket_id != b.bucket_id or ver.key != key:
                raise ValueError("NoSuchKey: version not found")
        else:
            vid = self.config.current_versions.get(lookup)
            if vid is None:
                raise ValueError("NoSuchKey: key not found")
            version_id = vid
        self.config.object_tags.pop(version_id, None)
        return {"bucket_name": bucket_name, "key": key, "version_id": version_id, "message": "Tags deleted"}

    # ================================================================== #
    #  LEGAL HOLD & RETENTION
    # ================================================================== #

    @tool
    def put_object_legal_hold(self, bucket_name: str, key: str,
                              version_id: Optional[str] = None,
                              status: str = "ON") -> dict:
        """Sets or removes legal hold on an object version.

        Requires bucket with object_lock_enabled=true.

        Args:
            bucket_name: Bucket name.
            key: Object key.
            version_id: Version ID.
            status: 'ON' or 'OFF'.

        Returns:
            Dictionary confirming update.
        """
        b = self._get_bucket(bucket_name)
        if not b.object_lock_enabled:
            raise ValueError("InvalidRequest: Object Lock is not enabled on this bucket")
        if status not in ("ON", "OFF"):
            raise ValueError("InvalidArgument: status must be 'ON' or 'OFF'")
        lookup = f"{bucket_name}/{key}"
        if version_id:
            ver = self._get_version(version_id)
            if ver.bucket_id != b.bucket_id or ver.key != key:
                raise ValueError("NoSuchKey: version not found")
        else:
            vid = self.config.current_versions.get(lookup)
            if vid is None:
                raise ValueError("NoSuchKey: key not found")
            ver = self.config.object_versions.get(vid)
            version_id = vid
        ver.legal_hold_status = status
        return {"bucket_name": bucket_name, "key": key, "version_id": version_id, "legal_hold_status": status}

    @tool
    def put_object_retention(self, bucket_name: str, key: str,
                             version_id: Optional[str] = None,
                             retention_mode: str = "GOVERNANCE",
                             retain_until_date: str = "",
                             bypass_governance_retention: bool = False) -> dict:
        """Sets retention period on an object version.

        GOVERNANCE mode can be bypassed; COMPLIANCE cannot.

        Args:
            bucket_name: Bucket name.
            key: Object key.
            version_id: Version ID.
            retention_mode: 'GOVERNANCE' or 'COMPLIANCE'.
            retain_until_date: ISO 8601 retention expiration.
            bypass_governance_retention: Bypass for GOVERNANCE.

        Returns:
            Dictionary confirming update.
        """
        b = self._get_bucket(bucket_name)
        if not b.object_lock_enabled:
            raise ValueError("InvalidRequest: Object Lock is not enabled on this bucket")
        if retention_mode not in ("GOVERNANCE", "COMPLIANCE"):
            raise ValueError("InvalidArgument: retention_mode must be 'GOVERNANCE' or 'COMPLIANCE'")
        if not retain_until_date:
            raise ValueError("InvalidArgument: retain_until_date is required")
        lookup = f"{bucket_name}/{key}"
        if version_id:
            ver = self._get_version(version_id)
            if ver.bucket_id != b.bucket_id or ver.key != key:
                raise ValueError("NoSuchKey: version not found")
        else:
            vid = self.config.current_versions.get(lookup)
            if vid is None:
                raise ValueError("NoSuchKey: key not found")
            ver = self.config.object_versions.get(vid)
            version_id = vid
        # COMPLIANCE cannot be overridden (R10, G13)
        if ver.retention_mode == "COMPLIANCE" and ver.retain_until_date and ver.retain_until_date > self.config.current_time:
            raise ValueError("AccessDenied: cannot modify COMPLIANCE retention")
        ver.retention_mode = retention_mode
        ver.retain_until_date = retain_until_date
        return {
            "bucket_name": bucket_name, "key": key, "version_id": version_id,
            "retention_mode": retention_mode, "retain_until_date": retain_until_date,
        }

    # ================================================================== #
    #  RESTORE
    # ================================================================== #

    @tool
    def restore_object(self, bucket_name: str, key: str,
                       version_id: Optional[str] = None,
                       days: int = 1, tier: str = "Standard") -> dict:
        """Initiates restoration of an archived (GLACIER/DEEP_ARCHIVE) object.

        Args:
            bucket_name: Bucket name.
            key: Object key.
            version_id: Version ID.
            days: Duration in days the copy is available, 1-365.
            tier: 'Expedited', 'Standard', or 'Bulk'.

        Returns:
            Dictionary confirming restoration.
        """
        b = self._get_bucket(bucket_name)
        if days < 1 or days > 365:
            raise ValueError("InvalidArgument: days must be 1-365")
        if tier not in ("Expedited", "Standard", "Bulk"):
            raise ValueError(f"InvalidArgument: invalid tier '{tier}'")
        lookup = f"{bucket_name}/{key}"
        if version_id:
            ver = self._get_version(version_id)
            if ver.bucket_id != b.bucket_id or ver.key != key:
                raise ValueError("NoSuchKey: version not found")
        else:
            vid = self.config.current_versions.get(lookup)
            if vid is None:
                raise ValueError("NoSuchKey: key not found")
            ver = self.config.object_versions.get(vid)
            version_id = vid

        if not self._is_archived(ver.storage_class):
            raise ValueError("InvalidObjectState: object is not in GLACIER or DEEP_ARCHIVE")
        if ver.storage_class == "DEEP_ARCHIVE" and tier == "Expedited":
            raise ValueError("InvalidObjectState: Expedited retrieval is not available for DEEP_ARCHIVE")

        # Check existing restore (R17, G12)
        existing = self.config.restore_requests.get(version_id)
        if existing and existing.status == "in_progress":
            raise ValueError("RestoreAlreadyInProgress: a restore is already in progress for this version")

        now = self.config.current_time
        # Simulate completion (immediate for simplicity; "in_progress" then immediately "completed")
        # In a real simulation, we'd have async, but for this env we complete it immediately
        from datetime import datetime, timedelta
        try:
            dt = datetime.strptime(now[:19], "%Y-%m-%dT%H:%M:%S")
        except ValueError:
            dt = datetime(2024, 1, 1)
        expiry = dt + timedelta(days=days)
        expiry_str = expiry.strftime("%Y-%m-%dT%H:%M:%SZ")

        rr = RestoreRequest(
            object_version_id=version_id,
            days=days,
            tier=tier,
            status="completed",  # Simulate immediate completion
            expiry_date=expiry_str,
            requested_at=now,
        )
        self.config.restore_requests[version_id] = rr

        return {
            "bucket_name": bucket_name, "key": key, "version_id": version_id,
            "days": days, "tier": tier, "status": "completed",
            "expiry_date": expiry_str,
        }

    # ================================================================== #
    #  MULTIPART UPLOAD
    # ================================================================== #

    @tool
    def create_multipart_upload(self, bucket_name: str, key: str,
                                storage_class: str = "STANDARD",
                                server_side_encryption: Optional[str] = None,
                                metadata: Optional[Dict[str, str]] = None,
                                tagging: Optional[Dict[str, str]] = None,
                                object_lock_mode: Optional[str] = None,
                                object_lock_retain_until_date: Optional[str] = None,
                                object_lock_legal_hold_status: Optional[str] = None) -> dict:
        """Initiates a multipart upload session.

        Args:
            bucket_name: Bucket name.
            key: Object key.
            storage_class: Storage class for final object.
            server_side_encryption: Encryption algorithm.
            metadata: User-defined metadata.
            tagging: Object tags.
            object_lock_mode: Lock mode.
            object_lock_retain_until_date: Retention date.
            object_lock_legal_hold_status: Legal hold status.

        Returns:
            Dictionary with upload_id.
        """
        b = self._get_bucket(bucket_name)
        if metadata is None:
            metadata = {}
        if tagging is None:
            tagging = {}
        self._validate_storage_class(storage_class)

        # Check concurrent upload quota (C15)
        active_count = sum(
            1 for u in self.config.multipart_uploads.values()
            if u.bucket_id == b.bucket_id and not u.is_aborted and not u.is_completed
        )
        if active_count >= 1000:
            raise ValueError("TooManyMultipartUploads: max 1000 concurrent uploads per bucket")

        upload_id = self._new_upload_id()
        upload = MultipartUpload(
            upload_id=upload_id,
            bucket_id=b.bucket_id,
            key=key,
            initiated_at=self.config.current_time,
            storage_class=storage_class,
            initiated_by=self.config.owner_id,
            server_side_encryption=server_side_encryption,
            metadata=dict(metadata),
            tagging=dict(tagging),
            object_lock_mode=object_lock_mode,
            object_lock_retain_until_date=object_lock_retain_until_date,
            object_lock_legal_hold_status=object_lock_legal_hold_status,
        )
        self.config.multipart_uploads[upload_id] = upload
        self.config.upload_parts[upload_id] = {}

        return {"bucket_name": bucket_name, "key": key, "upload_id": upload_id}

    @tool
    def upload_part(self, bucket_name: str, key: str, upload_id: str,
                    part_number: int, content_length: int) -> dict:
        """Uploads a part for a multipart upload.

        Each part must be >=5 MB (except the last part). Max 10,000 parts.

        Args:
            bucket_name: Bucket name.
            key: Object key.
            upload_id: Upload session ID.
            part_number: Part number 1-10000.
            content_length: Size of this part in bytes.

        Returns:
            Dictionary with part ETag.
        """
        b = self._get_bucket(bucket_name)
        upload = self.config.multipart_uploads.get(upload_id)
        if upload is None or upload.is_aborted or upload.is_completed:
            raise ValueError("NoSuchUpload: the specified upload does not exist")
        if upload.bucket_id != b.bucket_id or upload.key != key:
            raise ValueError("NoSuchUpload: upload does not match bucket/key")
        if part_number < 1 or part_number > 10000:
            raise ValueError("InvalidArgument: part_number must be 1-10000")

        # Check part size (R6, G8). We can't know if this is the last part,
        # so we check >= 5MB for all parts (the last part check happens at complete)
        if content_length < 5_242_880:
            raise ValueError("EntityTooSmall: each part must be at least 5 MB (except possibly the last)")

        etag = _make_etag(content_length, part_number)
        part = UploadPart(
            upload_id=upload_id,
            part_number=part_number,
            size_bytes=content_length,
            etag=etag,
            last_modified=self.config.current_time,
        )
        self.config.upload_parts[upload_id][part_number] = part

        return {"upload_id": upload_id, "part_number": part_number, "etag": etag}

    @tool
    def complete_multipart_upload(self, bucket_name: str, key: str,
                                  upload_id: str, parts: list) -> dict:
        """Completes a multipart upload, assembling parts into final object.

        Parts list must include every part number from 1 to N (no gaps).

        Args:
            bucket_name: Bucket name.
            key: Object key.
            upload_id: Upload session ID.
            parts: List of {PartNumber, ETag} dicts in order.

        Returns:
            Dictionary with the created object metadata.
        """
        b = self._get_bucket(bucket_name)
        upload = self.config.multipart_uploads.get(upload_id)
        if upload is None or upload.is_aborted:
            raise ValueError("NoSuchUpload: the specified upload does not exist")
        if upload.is_completed:
            raise ValueError("NoSuchUpload: upload already completed")
        if upload.bucket_id != b.bucket_id or upload.key != key:
            raise ValueError("NoSuchUpload: upload does not match bucket/key")

        if not parts:
            raise ValueError("InvalidPart: parts list is empty")

        # Sort parts by part_number
        sorted_parts = sorted(parts, key=lambda p: p["PartNumber"] if isinstance(p, dict) else p["part_number"])

        # Check for gaps (G7)
        expected_parts = self.config.upload_parts.get(upload_id, {})
        if not expected_parts:
            raise ValueError("InvalidPart: no parts have been uploaded")

        max_part = max(p["PartNumber"] if isinstance(p, dict) else p["part_number"] for p in sorted_parts)
        for i in range(1, max_part + 1):
            if i not in expected_parts:
                raise ValueError(f"InvalidPart: missing part {i}")
            # Check ETag matches
            stored = expected_parts[i]
            part_entry = next(
                (p for p in sorted_parts if (p["PartNumber"] if isinstance(p, dict) else p["part_number"]) == i),
                None
            )
            if part_entry:
                expected_etag = part_entry.get("ETag") or part_entry.get("etag", "")
                if stored.etag != expected_etag:
                    raise ValueError(f"InvalidPart: ETag mismatch for part {i}")

        # Calculate total size
        total_size = sum(expected_parts[pn].size_bytes for pn in range(1, max_part + 1) if pn in expected_parts)

        # Create the final object version
        vid = self._create_version(
            bucket=b, key=key, size_bytes=total_size,
            storage_class=upload.storage_class,
            metadata=upload.metadata,
            server_side_encryption=upload.server_side_encryption,
            current_time=self.config.current_time,
            legal_hold_status=upload.object_lock_legal_hold_status or "OFF",
            retention_mode=upload.object_lock_mode,
            retain_until_date=upload.object_lock_retain_until_date,
            tags=upload.tagging,
        )
        ver = self.config.object_versions[vid]
        upload.is_completed = True

        # Clean up parts
        self.config.upload_parts.pop(upload_id, None)

        return {
            "bucket_name": bucket_name,
            "key": key,
            "version_id": vid,
            "etag": ver.etag,
            "size_bytes": total_size,
        }

    @tool
    def abort_multipart_upload(self, bucket_name: str, key: str, upload_id: str) -> dict:
        """Cancels the upload and removes all uploaded parts.

        Args:
            bucket_name: Bucket name.
            key: Object key.
            upload_id: Upload session ID.

        Returns:
            Dictionary confirming abort.
        """
        b = self._get_bucket(bucket_name)
        upload = self.config.multipart_uploads.get(upload_id)
        if upload is None:
            raise ValueError("NoSuchUpload: the specified upload does not exist")
        if upload.bucket_id != b.bucket_id or upload.key != key:
            raise ValueError("NoSuchUpload: upload does not match bucket/key")
        upload.is_aborted = True
        self.config.upload_parts.pop(upload_id, None)
        return {"upload_id": upload_id, "message": "Upload aborted"}

    @tool
    def list_parts(self, bucket_name: str, key: str, upload_id: str,
                   max_parts: int = 1000,
                   part_number_marker: Optional[int] = None) -> dict:
        """Lists uploaded parts for a multipart upload.

        Args:
            bucket_name: Bucket name.
            key: Object key.
            upload_id: Upload session ID.
            max_parts: Max parts to return, 1-1000.
            part_number_marker: Start listing after this part number.

        Returns:
            Dictionary with parts list.
        """
        b = self._get_bucket(bucket_name)
        upload = self.config.multipart_uploads.get(upload_id)
        if upload is None or upload.is_aborted:
            raise ValueError("NoSuchUpload: the specified upload does not exist")
        if upload.bucket_id != b.bucket_id or upload.key != key:
            raise ValueError("NoSuchUpload: upload does not match bucket/key")

        parts_dict = self.config.upload_parts.get(upload_id, {})
        sorted_parts = sorted(parts_dict.values(), key=lambda p: p.part_number)
        if part_number_marker is not None:
            sorted_parts = [p for p in sorted_parts if p.part_number > part_number_marker]
        sorted_parts = sorted_parts[:max_parts]

        return {
            "upload_id": upload_id,
            "parts": [
                {"part_number": p.part_number, "size_bytes": p.size_bytes, "etag": p.etag, "last_modified": p.last_modified}
                for p in sorted_parts
            ],
            "is_truncated": len(sorted_parts) == max_parts and len(parts_dict) > max_parts,
        }

    @tool
    def list_multipart_uploads(self, bucket_name: str,
                               prefix: Optional[str] = None,
                               max_uploads: int = 1000,
                               key_marker: Optional[str] = None,
                               upload_id_marker: Optional[str] = None) -> dict:
        """Lists in-progress multipart uploads in a bucket.

        Args:
            bucket_name: Bucket name.
            prefix: Filter by key prefix.
            max_uploads: Max uploads to return, 1-1000.
            key_marker: Key marker for pagination.
            upload_id_marker: Upload ID marker for pagination.

        Returns:
            Dictionary with uploads list.
        """
        b = self._get_bucket(bucket_name)
        uploads = []
        for uid, upload in self.config.multipart_uploads.items():
            if upload.bucket_id != b.bucket_id:
                continue
            if upload.is_aborted or upload.is_completed:
                continue
            if prefix and not upload.key.startswith(prefix):
                continue
            if key_marker:
                if upload.key < key_marker:
                    continue
                if upload.key == key_marker and upload_id_marker and upload.upload_id <= upload_id_marker:
                    continue
            uploads.append({
                "upload_id": uid,
                "key": upload.key,
                "initiated_at": upload.initiated_at,
                "storage_class": upload.storage_class,
            })
        # Sort deterministically
        uploads.sort(key=lambda u: (u["key"], u["upload_id"]))
        uploads = uploads[:max_uploads]
        return {
            "bucket_name": bucket_name,
            "uploads": uploads,
            "is_truncated": len(uploads) == max_uploads,
        }

    # ================================================================== #
    #  LIST OPERATIONS
    # ================================================================== #

    @tool
    def list_objects(self, bucket_name: str,
                     prefix: Optional[str] = None,
                     delimiter: Optional[str] = None,
                     max_keys: int = 1000,
                     start_after: Optional[str] = None) -> dict:
        """Lists objects in a bucket. Supports prefix and delimiter.

        Args:
            bucket_name: Bucket name.
            prefix: Prefix filter.
            delimiter: Delimiter character (e.g., '/').
            max_keys: Max keys to return, 1-1000.
            start_after: Start listing after this key.

        Returns:
            Dictionary with objects list and common prefixes.
        """
        b = self._get_bucket(bucket_name)
        if max_keys < 1 or max_keys > 1000:
            raise ValueError("InvalidArgument: max_keys must be 1-1000")

        # Collect all keys for this bucket
        keys = []
        for lookup, oid in self.config.bucket_key_to_object.items():
            if not lookup.startswith(f"{bucket_name}/"):
                continue
            key = lookup[len(bucket_name) + 1:]
            if prefix and not key.startswith(prefix):
                continue
            if start_after and key <= start_after:
                continue
            keys.append(key)

        keys.sort()

        if delimiter:
            # Group by common prefixes
            common_prefixes = set()
            filtered = []
            for k in keys:
                if prefix and not k.startswith(prefix):
                    continue
                remaining = k[len(prefix):] if prefix else k
                if delimiter in remaining:
                    common = prefix + remaining.split(delimiter)[0] + delimiter if prefix else remaining.split(delimiter)[0] + delimiter
                    common_prefixes.add(common)
                else:
                    filtered.append(k)
            keys = filtered
            common_prefixes = sorted(common_prefixes)
        else:
            common_prefixes = []

        # Apply max_keys
        truncated = len(keys) > max_keys
        keys = keys[:max_keys]
        if delimiter:
            # Also limit common prefixes
            cp_total = len(common_prefixes)
            if len(keys) + len(common_prefixes) > max_keys:
                # Simplified: truncate
                pass

        # Build result
        contents = []
        for k in keys:
            lookup = f"{bucket_name}/{k}"
            vid = self.config.current_versions.get(lookup)
            if vid:
                ver = self.config.object_versions.get(vid)
                if ver and not ver.is_delete_marker:
                    contents.append({
                        "key": k,
                        "size_bytes": ver.size_bytes,
                        "etag": ver.etag,
                        "storage_class": ver.storage_class,
                        "last_modified": ver.last_modified,
                    })

        result = {
            "bucket_name": bucket_name,
            "contents": contents,
            "common_prefixes": list(common_prefixes) if delimiter else [],
            "is_truncated": truncated,
        }
        if truncated and keys:
            result["next_marker"] = keys[-1]
        return result

    @tool
    def list_object_versions(self, bucket_name: str,
                             prefix: Optional[str] = None,
                             delimiter: Optional[str] = None,
                             max_keys: int = 1000,
                             key_marker: Optional[str] = None,
                             version_id_marker: Optional[str] = None) -> dict:
        """Lists all versions (including delete markers) for objects in a bucket.

        Args:
            bucket_name: Bucket name.
            prefix: Prefix filter.
            delimiter: Delimiter character.
            max_keys: Max keys to return, 1-1000.
            key_marker: Key marker for pagination.
            version_id_marker: Version ID marker for pagination.

        Returns:
            Dictionary with versions and delete markers.
        """
        b = self._get_bucket(bucket_name)
        if max_keys < 1 or max_keys > 1000:
            raise ValueError("InvalidArgument: max_keys must be 1-1000")

        versions = []
        for lookup, vids in self.config.version_list.items():
            if not lookup.startswith(f"{bucket_name}/"):
                continue
            key = lookup[len(bucket_name) + 1:]
            if prefix and not key.startswith(prefix):
                continue
            if key_marker:
                if key < key_marker:
                    continue
                if key == key_marker and version_id_marker:
                    pass  # Will filter below
            for vid in vids:
                ver = self.config.object_versions.get(vid)
                if ver is None:
                    continue
                if version_id_marker and key == key_marker and vid <= version_id_marker:
                    continue
                versions.append({
                    "key": key,
                    "version_id": vid,
                    "is_latest": ver.is_latest,
                    "is_delete_marker": ver.is_delete_marker,
                    "size_bytes": ver.size_bytes,
                    "etag": ver.etag,
                    "storage_class": ver.storage_class,
                    "last_modified": ver.last_modified,
                })

        # Sort by key ascending, then last_modified descending (newest first)
        versions.sort(key=lambda v: (v["key"], -_days_between("2000-01-01", v["last_modified"][:10])))

        truncated = len(versions) > max_keys
        versions = versions[:max_keys]

        return {
            "bucket_name": bucket_name,
            "versions": versions,
            "is_truncated": truncated,
        }

    # ================================================================== #
    #  LIFECYCLE SIMULATION
    # ================================================================== #

    @tool
    def simulate_lifecycle(self, bucket_name: str, current_time: str) -> dict:
        """Evaluates all enabled lifecycle rules against objects in the bucket.

        Reports what transitions and expirations would occur without modifying state.

        Args:
            bucket_name: Bucket name.
            current_time: ISO 8601 timestamp for simulation.

        Returns:
            Dictionary with simulated actions.
        """
        b = self._get_bucket(bucket_name)
        rules = self.config.lifecycle_rules.get(b.bucket_id, [])
        if not rules:
            return {"bucket_name": bucket_name, "actions": [], "message": "No lifecycle rules configured"}

        actions = []
        # Collect all versions for this bucket
        for lookup, vids in self.config.version_list.items():
            if not lookup.startswith(f"{bucket_name}/"):
                continue
            key = lookup[len(bucket_name) + 1:]

            for vid in vids:
                ver = self.config.object_versions.get(vid)
                if ver is None:
                    continue

                for rule in rules:
                    if rule.status != "Enabled":
                        continue

                    # Check prefix filter
                    if rule.filter_prefix is not None:
                        if not key.startswith(rule.filter_prefix):
                            continue

                    # Check tag filter
                    if rule.filter_tags:
                        ver_tags = self.config.object_tags.get(vid, {})
                        matches_all = True
                        for ft in rule.filter_tags:
                            tk = ft.get("Key", "")
                            tv = ft.get("Value", "")
                            if ver_tags.get(tk) != tv:
                                matches_all = False
                                break
                        if not matches_all:
                            continue

                    # Check size filters
                    if rule.filter_object_size_greater_than is not None:
                        if ver.size_bytes <= rule.filter_object_size_greater_than:
                            continue
                    if rule.filter_object_size_less_than is not None:
                        if ver.size_bytes >= rule.filter_object_size_less_than:
                            continue

                    # Check transitions
                    days_since_creation = _days_between(ver.last_modified[:10], current_time[:10])
                    if rule.transition_days is not None and rule.transition_storage_class:
                        if days_since_creation >= rule.transition_days:
                            if not self._is_archived(ver.storage_class) or True:  # Allow transition from any
                                actions.append({
                                    "type": "transition",
                                    "key": key,
                                    "version_id": vid,
                                    "from_class": ver.storage_class,
                                    "to_class": rule.transition_storage_class,
                                    "days_since_creation": days_since_creation,
                                    "rule_id": rule.rule_id,
                                })

                    # Check expiration
                    if rule.expiration_days is not None:
                        if days_since_creation >= rule.expiration_days:
                            actions.append({
                                "type": "expiration",
                                "key": key,
                                "version_id": vid,
                                "days_since_creation": days_since_creation,
                                "rule_id": rule.rule_id,
                            })

                    # Noncurrent transitions
                    if not ver.is_latest and rule.noncurrent_transition_days is not None and rule.noncurrent_transition_storage_class:
                        days_noncurrent = _days_between(ver.last_modified[:10], current_time[:10])
                        if days_noncurrent >= rule.noncurrent_transition_days:
                            actions.append({
                                "type": "noncurrent_transition",
                                "key": key,
                                "version_id": vid,
                                "from_class": ver.storage_class,
                                "to_class": rule.noncurrent_transition_storage_class,
                                "days_noncurrent": days_noncurrent,
                                "rule_id": rule.rule_id,
                            })

                    # Noncurrent expiration
                    if not ver.is_latest and rule.noncurrent_expiration_days is not None:
                        days_noncurrent = _days_between(ver.last_modified[:10], current_time[:10])
                        if days_noncurrent >= rule.noncurrent_expiration_days:
                            actions.append({
                                "type": "noncurrent_expiration",
                                "key": key,
                                "version_id": vid,
                                "days_noncurrent": days_noncurrent,
                                "rule_id": rule.rule_id,
                            })

        return {
            "bucket_name": bucket_name,
            "actions": actions,
            "evaluated_at": current_time,
        }


TOOL_CLASS = BucketManager