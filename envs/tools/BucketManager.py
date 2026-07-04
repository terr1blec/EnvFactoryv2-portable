import json
import hashlib
import uuid
from typing import Dict, List, Optional, Any
from pydantic import BaseModel, Field
from datetime import datetime, timedelta

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Database Schema
# ---------------------------------------------------------------------------

class Bucket(BaseModel):
    """An S3 bucket container."""
    bucket_id: str = Field(default="", description="Auto-generated unique identifier with prefix 'bucket-'.")
    name: str = Field(default="", description="Globally unique DNS-compliant bucket name, 3-63 lowercase chars, alphanumeric/hyphen/period.")
    region: str = Field(default="us-east-1", description="AWS region code, e.g., us-east-1, eu-west-1.")
    created_at: str = Field(default="2024-01-01T00:00:00Z", description="ISO 8601 creation timestamp.")
    arn: str = Field(default="", description="Amazon Resource Name, e.g., arn:aws:s3:::name.")
    object_lock_enabled: bool = Field(default=False, description="Immutable flag set at creation; enables Object Lock and forces versioning.")
    owner_id: str = Field(default="account-001", description="Account identifier that owns the bucket.")
    versioning_status: str = Field(default="Unversioned", description="Current versioning state: Unversioned, Enabled, or Suspended.")
    mfa_delete_enabled: bool = Field(default=False, description="MFA delete protection, only meaningful when versioning is Enabled.")
    block_public_acls: bool = Field(default=False, description="Block public ACLs setting.")
    block_public_policy: bool = Field(default=False, description="Block public bucket policies setting.")
    ignore_public_acls: bool = Field(default=False, description="Ignore public ACLs setting.")
    restrict_public_buckets: bool = Field(default=False, description="Restrict public buckets setting.")
    tags: Dict[str, str] = Field(default={}, description="Key-value tags for cost allocation, max 10 pairs.")

    def update_arn(self):
        self.arn = f"arn:aws:s3:::{self.name}"


class S3Object(BaseModel):
    """An S3 object stored in a bucket."""
    object_id: str = Field(default="", description="Auto-generated unique identifier.")
    bucket_id: str = Field(default="", description="Foreign key to parent Bucket.")
    key: str = Field(default="", description="Object key (filename/path), 1-1024 bytes UTF-8, case-sensitive.")
    size_bytes: int = Field(default=0, ge=0, description="Object size in bytes, min 0, max 50 TB.")
    etag: str = Field(default="", description="Auto-generated MD5 hash for concurrency control.")
    storage_class: str = Field(default="STANDARD", description="Storage class: STANDARD, INTELLIGENT_TIERING, STANDARD_IA, ONEZONE_IA, GLACIER, or DEEP_ARCHIVE.")
    content_type: str = Field(default="binary/octet-stream", description="MIME type, default 'binary/octet-stream'.")
    content_encoding: str = Field(default="", description="Standard HTTP Content-Encoding.")
    content_disposition: str = Field(default="", description="Standard HTTP Content-Disposition.")
    cache_control: str = Field(default="", description="Standard HTTP Cache-Control.")
    expires: str = Field(default="", description="ISO 8601 Expires header.")
    server_side_encryption: Optional[str] = Field(default=None, description="SSE algorithm: AES256, aws:kms, or null.")
    ssekms_key_id: Optional[str] = Field(default=None, description="KMS key ARN, required if encryption is aws:kms.")
    sse_customer_algorithm: Optional[str] = Field(default=None, description="SSE-C algorithm, e.g., AES256.")
    metadata: Dict[str, str] = Field(default={}, description="User-defined key-value metadata, max 2000 bytes total.")
    is_encrypted: bool = Field(default=False, description="Auto-derived flag indicating if the object is encrypted.")
    last_modified: str = Field(default="2024-01-01T00:00:00Z", description="ISO 8601 timestamp of last modification.")
    created_at: str = Field(default="2024-01-01T00:00:00Z", description="ISO 8601 creation timestamp.")
    tags: Dict[str, str] = Field(default={}, description="Object tag key-value pairs, max 10.")
    restore_status: Optional[dict] = Field(default=None, description="Restore status info if restored from archive.")


class ObjectVersion(BaseModel):
    """A version of an S3 object."""
    version_id: str = Field(default="", description="UUID for this version, or 'null' for suspended buckets.")
    object_id: str = Field(default="", description="Foreign key to parent S3Object.")
    bucket_id: str = Field(default="", description="Foreign key to parent Bucket.")
    key: str = Field(default="", description="Object key.")
    size_bytes: int = Field(default=0, ge=0, description="Size of this specific version.")
    etag: str = Field(default="", description="MD5 hash of this version.")
    storage_class: str = Field(default="STANDARD", description="Storage class of this version.")
    is_latest: bool = Field(default=True, description="Whether this is the current version.")
    is_delete_marker: bool = Field(default=False, description="Whether this version is a delete marker.")
    last_modified: str = Field(default="2024-01-01T00:00:00Z", description="ISO 8601 timestamp when this version was created.")
    legal_hold_status: str = Field(default="OFF", description="Legal hold status: ON or OFF.")
    retention_mode: Optional[str] = Field(default=None, description="Retention mode: GOVERNANCE or COMPLIANCE.")
    retain_until_date: Optional[str] = Field(default=None, description="ISO 8601 date when retention expires.")
    tags: Dict[str, str] = Field(default={}, description="Object version tags.")
    content_type: str = Field(default="binary/octet-stream", description="MIME type.")
    metadata: Dict[str, str] = Field(default={}, description="User-defined metadata.")
    server_side_encryption: Optional[str] = Field(default=None, description="SSE algorithm.")
    ssekms_key_id: Optional[str] = Field(default=None, description="KMS key ARN.")
    restore_status: Optional[dict] = Field(default=None, description="Restore status.")


class MultipartUpload(BaseModel):
    """A multipart upload session."""
    upload_id: str = Field(default="", description="UUID for this upload session.")
    bucket_id: str = Field(default="", description="Foreign key to target Bucket.")
    key: str = Field(default="", description="Object key being uploaded.")
    initiated_at: str = Field(default="2024-01-01T00:00:00Z", description="ISO 8601 creation timestamp.")
    storage_class: str = Field(default="STANDARD", description="Target storage class.")
    initiated_by: str = Field(default="account-001", description="Account identifier.")
    is_aborted: bool = Field(default=False, description="Whether the upload was aborted.")
    is_completed: bool = Field(default=False, description="Whether the upload was completed.")
    server_side_encryption: Optional[str] = Field(default=None, description="SSE algorithm for the final object.")
    metadata: Dict[str, str] = Field(default={}, description="User-defined metadata for the final object.")


class UploadPart(BaseModel):
    """A part in a multipart upload."""
    upload_id: str = Field(default="", description="Foreign key to parent MultipartUpload.")
    part_number: int = Field(default=0, ge=1, le=10000, description="Part number, 1-indexed (1 to 10000).")
    size_bytes: int = Field(default=0, ge=0, description="Part size in bytes.")
    etag: str = Field(default="", description="Auto-generated MD5 ETag.")
    last_modified: str = Field(default="2024-01-01T00:00:00Z", description="ISO 8601 upload timestamp.")


class LifecycleRule(BaseModel):
    """A lifecycle rule for a bucket."""
    rule_id: str = Field(default="", description="Unique rule identifier (1-255 chars) per bucket.")
    bucket_id: str = Field(default="", description="Foreign key to parent Bucket.")
    status: str = Field(default="Enabled", description="Rule status: Enabled or Disabled.")
    filter_prefix: str = Field(default="", description="Object key prefix filter, max 1024 chars.")
    filter_tags: List[Dict[str, str]] = Field(default=[], description="Tag-based filter, max 10 {Key, Value} pairs.")
    filter_object_size_greater_than: Optional[int] = Field(default=None, description="Minimum object size filter in bytes.")
    filter_object_size_less_than: Optional[int] = Field(default=None, description="Maximum object size filter in bytes.")
    transition_days: Optional[int] = Field(default=None, description="Days from creation to transition.")
    transition_storage_class: Optional[str] = Field(default=None, description="Target storage class for transition.")
    expiration_days: Optional[int] = Field(default=None, description="Days from creation to delete.")
    expiration_date: Optional[str] = Field(default=None, description="ISO 8601 specific date to expire objects.")
    expired_object_delete_marker: bool = Field(default=False, description="Auto-expire delete markers in versioned buckets.")
    noncurrent_transition_days: Optional[int] = Field(default=None, description="Days noncurrent to transition.")
    noncurrent_transition_storage_class: Optional[str] = Field(default=None, description="Target storage class for noncurrent versions.")
    noncurrent_expiration_days: Optional[int] = Field(default=None, description="Days noncurrent to delete.")
    newer_noncurrent_versions: Optional[int] = Field(default=None, description="Number of latest noncurrent versions to retain.")
    abort_incomplete_upload_days: Optional[int] = Field(default=None, description="Days after initiation to abort incomplete multipart uploads.")


class BucketPolicy(BaseModel):
    """Bucket policy document."""
    bucket_id: str = Field(default="", description="Foreign key to parent Bucket (one-to-one).")
    policy_document: str = Field(default="", description="JSON IAM policy document string, max 20 KB.")
    version: str = Field(default="2012-10-17", description="Policy language version, default '2012-10-17'.")


class WebsiteConfig(BaseModel):
    """Static website hosting configuration."""
    bucket_id: str = Field(default="", description="Foreign key to parent Bucket (one-to-one).")
    index_document: Optional[str] = Field(default=None, description="Index document filename, e.g., 'index.html'.")
    error_document: Optional[str] = Field(default=None, description="Custom error document filename.")
    redirect_all_requests_to_hostname: Optional[str] = Field(default=None, description="Hostname to redirect all requests.")
    redirect_all_requests_to_protocol: Optional[str] = Field(default=None, description="Protocol for redirect: http or https.")
    routing_rules: List[dict] = Field(default=[], description="Advanced redirect rules, max 50.")


class CORSConfig(BaseModel):
    """CORS configuration."""
    bucket_id: str = Field(default="", description="Foreign key to parent Bucket (one-to-one).")
    cors_rules: List[dict] = Field(default=[], description="Array of CORS rule objects, max 100.")


class ObjectLockConfig(BaseModel):
    """Object Lock configuration."""
    bucket_id: str = Field(default="", description="Foreign key to parent Bucket (must have object_lock_enabled=true).")
    default_retention_mode: str = Field(default="GOVERNANCE", description="Default retention mode: GOVERNANCE or COMPLIANCE.")
    default_retention_days: int = Field(default=1, ge=1, le=36500, description="Default retention period in days (1-36500).")


# ---------------------------------------------------------------------------
# Input models for tool parameters (concrete types, no Any)
# ---------------------------------------------------------------------------

class ObjectIdentifier(BaseModel):
    """Identifies an object (Key and optional VersionId) for batch operations."""
    Key: str = Field(..., description="Object key.")
    VersionId: Optional[str] = Field(default=None, description="Specific version ID to delete.")


class PartIdentifier(BaseModel):
    """Identifies a part for multipart upload completion."""
    PartNumber: int = Field(..., ge=1, le=10000, description="Part number (1 to 10000).")
    ETag: str = Field(..., description="ETag returned by upload_part.")


class LifecycleRuleInput(BaseModel):
    """Input definition for a lifecycle rule."""
    rule_id: str = Field(..., description="Unique rule identifier (1-255 chars) per bucket.")
    status: str = Field(default="Enabled", description="Rule status: Enabled or Disabled.")
    filter_prefix: str = Field(default="", description="Object key prefix filter, max 1024 chars.")
    filter_tags: List[Dict[str, str]] = Field(default=[], description="Tag-based filter, max 10 {Key, Value} pairs.")
    filter_object_size_greater_than: Optional[int] = Field(default=None, description="Minimum object size filter in bytes.")
    filter_object_size_less_than: Optional[int] = Field(default=None, description="Maximum object size filter in bytes.")
    transition_days: Optional[int] = Field(default=None, description="Days from creation to transition.")
    transition_storage_class: Optional[str] = Field(default=None, description="Target storage class for transition.")
    expiration_days: Optional[int] = Field(default=None, description="Days from creation to delete.")
    expiration_date: Optional[str] = Field(default=None, description="ISO 8601 specific date to expire objects.")
    expired_object_delete_marker: bool = Field(default=False, description="Auto-expire delete markers in versioned buckets.")
    noncurrent_transition_days: Optional[int] = Field(default=None, description="Days noncurrent to transition.")
    noncurrent_transition_storage_class: Optional[str] = Field(default=None, description="Target storage class for noncurrent versions.")
    noncurrent_expiration_days: Optional[int] = Field(default=None, description="Days noncurrent to delete.")
    newer_noncurrent_versions: Optional[int] = Field(default=None, description="Number of latest noncurrent versions to retain.")
    abort_incomplete_upload_days: Optional[int] = Field(default=None, description="Days after initiation to abort incomplete multipart uploads.")


class RedirectAllRequestsTo(BaseModel):
    """Redirect configuration for website hosting."""
    host_name: str = Field(..., description="Hostname to redirect all requests to.")
    protocol: str = Field(default="http", description="Protocol for redirect: http or https.")


class RoutingRule(BaseModel):
    """A single routing rule for website hosting."""
    Condition: Optional[Dict[str, str]] = Field(default=None, description="Routing condition.")
    Redirect: Dict[str, str] = Field(default={}, description="Redirect instructions.")


# ---------------------------------------------------------------------------
# Main scenario model
# ---------------------------------------------------------------------------

class BucketManagerScenario(BaseModel):
    """Top-level scenario model holding the full S3 environment state."""
    current_time: str = Field(default="2024-01-01T00:00:00Z", description="Current simulation time as ISO 8601 string.")
    account_id: str = Field(default="account-001", description="Current AWS account identifier.")
    buckets: Dict[str, Bucket] = Field(default={}, description="Buckets keyed by bucket_id.")
    bucket_names_to_ids: Dict[str, str] = Field(default={}, description="Mapping from bucket name to bucket_id.")
    objects: Dict[str, S3Object] = Field(default={}, description="S3Objects keyed by object_id.")
    object_versions: Dict[str, ObjectVersion] = Field(default={}, description="ObjectVersions keyed by compound key {bucket_id}:{key}:{version_id}.")
    multipart_uploads: Dict[str, MultipartUpload] = Field(default={}, description="MultipartUploads keyed by upload_id.")
    upload_parts: Dict[str, Dict[int, UploadPart]] = Field(default={}, description="UploadParts keyed by upload_id -> part_number -> Part.")
    lifecycle_rules: Dict[str, LifecycleRule] = Field(default={}, description="LifecycleRules keyed by rule_id.")
    bucket_policies: Dict[str, BucketPolicy] = Field(default={}, description="BucketPolicies keyed by bucket_id.")
    website_configs: Dict[str, WebsiteConfig] = Field(default={}, description="WebsiteConfigs keyed by bucket_id.")
    cors_configs: Dict[str, CORSConfig] = Field(default={}, description="CORSConfigs keyed by bucket_id.")
    object_lock_configs: Dict[str, ObjectLockConfig] = Field(default={}, description="ObjectLockConfigs keyed by bucket_id.")
    versioning_enabled_at: Dict[str, str] = Field(default={}, description="When versioning was first enabled on a bucket (ISO 8601).")
    next_bucket_num: int = Field(default=1, ge=1, description="Counter for generating bucket IDs.")
    next_object_num: int = Field(default=1, ge=1, description="Counter for generating object IDs.")
    next_version_num: int = Field(default=1, ge=1, description="Counter for generating version IDs.")


DATABASE_SCHEMA = [
    Bucket, S3Object, ObjectVersion, MultipartUpload, UploadPart,
    LifecycleRule, BucketPolicy, WebsiteConfig, CORSConfig, ObjectLockConfig,
    ObjectIdentifier, PartIdentifier, LifecycleRuleInput, RedirectAllRequestsTo, RoutingRule,
    BucketManagerScenario,
]


# ---------------------------------------------------------------------------
# Environment Class
# ---------------------------------------------------------------------------

class BucketManager:
    """Simulates core AWS S3 object storage API."""

    VALID_STORAGE_CLASSES = {"STANDARD", "INTELLIGENT_TIERING", "STANDARD_IA", "ONEZONE_IA", "GLACIER", "DEEP_ARCHIVE"}
    TRANSITION_WATERFALL = {
        "STANDARD": {"INTELLIGENT_TIERING", "STANDARD_IA", "ONEZONE_IA", "GLACIER", "DEEP_ARCHIVE"},
        "INTELLIGENT_TIERING": {"GLACIER", "DEEP_ARCHIVE"},
        "STANDARD_IA": {"GLACIER", "DEEP_ARCHIVE"},
        "ONEZONE_IA": {"GLACIER", "DEEP_ARCHIVE"},
        "GLACIER": {"DEEP_ARCHIVE"},
        "DEEP_ARCHIVE": set(),
    }
    MIN_TRANSITION_DAYS = {
        "STANDARD_IA": 30,
        "ONEZONE_IA": 30,
        "INTELLIGENT_TIERING": 0,
        "GLACIER": 90,
        "DEEP_ARCHIVE": 180,
    }

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = BucketManagerScenario(**config)

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _generate_bucket_id(self) -> str:
        n = self.config.next_bucket_num
        self.config.next_bucket_num += 1
        return f"bucket-{n:04d}"

    def _generate_object_id(self) -> str:
        n = self.config.next_object_num
        self.config.next_object_num += 1
        return f"obj-{n:04d}"

    def _generate_version_id(self) -> str:
        n = self.config.next_version_num
        self.config.next_version_num += 1
        return f"version-{n:04d}"

    def _generate_upload_id(self) -> str:
        return str(uuid.uuid4())

    def _generate_etag(self) -> str:
        return hashlib.md5(str(uuid.uuid4()).encode()).hexdigest()

    @staticmethod
    def _version_key(bucket_id: str, key: str, version_id: str) -> str:
        """Return a unique compound key for the object_versions dict."""
        return f"{bucket_id}:{key}:{version_id}"

    def _get_bucket_by_name(self, bucket_name: str) -> Optional[Bucket]:
        bid = self.config.bucket_names_to_ids.get(bucket_name)
        if bid is None or bid not in self.config.buckets:
            return None
        return self.config.buckets[bid]

    def _get_bucket_by_name_or_raise(self, bucket_name: str) -> Bucket:
        b = self._get_bucket_by_name(bucket_name)
        if b is None:
            raise ValueError("NoSuchBucket")
        return b

    def _is_valid_bucket_name(self, name: str) -> bool:
        if len(name) < 3 or len(name) > 63:
            return False
        if not name[0].isalnum() or not name[-1].isalnum():
            return False
        import re
        return bool(re.match(r'^[a-z0-9][a-z0-9\-.]*[a-z0-9]$', name))

    def _validate_storage_class(self, sc: str):
        if sc not in self.VALID_STORAGE_CLASSES:
            raise ValueError(f"InvalidStorageClass: {sc}")

    def _check_bucket_quota(self):
        if len(self.config.buckets) >= 100:
            raise ValueError("TooManyBuckets")

    def _metadata_size(self, metadata: Dict[str, str]) -> int:
        total = 0
        for k, v in metadata.items():
            total += len(k.encode("utf-8")) + len(v.encode("utf-8"))
        return total

    def _check_lifecycle_filter(self, rule: LifecycleRuleInput):
        """Ensure at least one filter criterion is set."""
        has_prefix = bool(rule.filter_prefix)
        has_tags = bool(rule.filter_tags)
        has_size_gt = rule.filter_object_size_greater_than is not None
        has_size_lt = rule.filter_object_size_less_than is not None
        if not (has_prefix or has_tags or has_size_gt or has_size_lt):
            raise ValueError("InvalidLifecycleConfiguration: At least one filter must be specified.")

    def _is_versioning_propagation_complete(self, bucket: Bucket) -> bool:
        """Check if the 15-min propagation delay has passed after first enabling versioning."""
        if bucket.versioning_status != "Enabled":
            return True
        enabled_at = self.config.versioning_enabled_at.get(bucket.bucket_id)
        if enabled_at is None:
            return True
        try:
            enabled_dt = datetime.fromisoformat(enabled_at.replace("Z", "+00:00"))
            current_dt = datetime.fromisoformat(self.config.current_time.replace("Z", "+00:00"))
            return (current_dt - enabled_dt) >= timedelta(minutes=15)
        except Exception:
            return True

    def _find_latest_version(self, bucket_id: str, key: str) -> Optional[ObjectVersion]:
        """Find the latest version (is_latest=True) for a given key in a bucket."""
        for v in self.config.object_versions.values():
            if v.bucket_id == bucket_id and v.key == key and v.is_latest:
                return v
        return None

    def _get_all_versions(self, bucket_id: str, key: str) -> List[ObjectVersion]:
        return [v for v in self.config.object_versions.values()
                if v.bucket_id == bucket_id and v.key == key]

    def _get_object_versions_for_bucket(self, bucket_id: str) -> List[ObjectVersion]:
        return [v for v in self.config.object_versions.values() if v.bucket_id == bucket_id]

    def _get_objects_for_bucket(self, bucket_id: str) -> List[S3Object]:
        return [o for o in self.config.objects.values() if o.bucket_id == bucket_id]

    def _bucket_is_empty(self, bucket: Bucket) -> bool:
        objs = self._get_objects_for_bucket(bucket.bucket_id)
        if objs:
            return False
        versions = self._get_object_versions_for_bucket(bucket.bucket_id)
        if versions:
            return False
        uploads = [u for u in self.config.multipart_uploads.values()
                   if u.bucket_id == bucket.bucket_id and not u.is_completed and not u.is_aborted]
        if uploads:
            return False
        return True

    def _check_object_lock_compliance_delete(self, version: ObjectVersion) -> bool:
        if version.legal_hold_status == "ON":
            return False
        if version.retention_mode == "COMPLIANCE":
            try:
                retain_dt = datetime.fromisoformat(version.retain_until_date.replace("Z", "+00:00"))
                current_dt = datetime.fromisoformat(self.config.current_time.replace("Z", "+00:00"))
                if current_dt < retain_dt:
                    return False
            except Exception:
                return False
        return True

    def _apply_default_retention(self, bucket: Bucket, version: ObjectVersion):
        olc = self.config.object_lock_configs.get(bucket.bucket_id)
        if olc and bucket.object_lock_enabled:
            current_dt = datetime.fromisoformat(self.config.current_time.replace("Z", "+00:00"))
            retain_dt = current_dt + timedelta(days=olc.default_retention_days)
            version.retention_mode = olc.default_retention_mode
            version.retain_until_date = retain_dt.strftime("%Y-%m-%dT%H:%M:%SZ")

    def _make_version_from_object(self, obj: S3Object, bucket: Bucket, is_delete_marker: bool = False) -> ObjectVersion:
        if bucket.versioning_status == "Enabled":
            version_id = self._generate_version_id()
        else:
            version_id = "null"

        return ObjectVersion(
            version_id=version_id,
            object_id=obj.object_id,
            bucket_id=obj.bucket_id,
            key=obj.key,
            size_bytes=obj.size_bytes,
            etag=obj.etag,
            storage_class=obj.storage_class,
            is_latest=True,
            is_delete_marker=is_delete_marker,
            last_modified=self.config.current_time,
            legal_hold_status="OFF",
            retention_mode=None,
            retain_until_date=None,
            tags=dict(obj.tags),
            content_type=obj.content_type,
            metadata=dict(obj.metadata),
            server_side_encryption=obj.server_side_encryption,
            ssekms_key_id=obj.ssekms_key_id,
            restore_status=None if not is_delete_marker else None,
        )

    def _mark_other_versions_not_latest(self, bucket_id: str, key: str, exclude_version_id: str = None):
        for v in self.config.object_versions.values():
            if v.bucket_id == bucket_id and v.key == key:
                if exclude_version_id is None or v.version_id != exclude_version_id:
                    v.is_latest = False

    def _find_version_by_id(self, version_id: str) -> Optional[ObjectVersion]:
        for v in self.config.object_versions.values():
            if v.version_id == version_id:
                return v
        return None

    def _get_active_multipart_upload(self, bucket_id: str, key: str, upload_id: str) -> MultipartUpload:
        mu = self.config.multipart_uploads.get(upload_id)
        if mu is None or mu.bucket_id != bucket_id or mu.key != key or mu.is_aborted or mu.is_completed:
            raise ValueError("NoSuchUpload")
        return mu

    def _is_archived(self, storage_class: str) -> bool:
        return storage_class in ("GLACIER", "DEEP_ARCHIVE")

    def _check_restored(self, version: ObjectVersion) -> bool:
        if version.restore_status is None:
            return False
        ongoing = version.restore_status.get("ongoing_request", False)
        if ongoing:
            return True
        expiry = version.restore_status.get("expiry_date")
        if expiry:
            try:
                expiry_dt = datetime.fromisoformat(expiry.replace("Z", "+00:00"))
                current_dt = datetime.fromisoformat(self.config.current_time.replace("Z", "+00:00"))
                return current_dt < expiry_dt
            except Exception:
                pass
        return False

    def _enforce_propagation(self, bucket: Bucket):
        """Raise ServiceUnavailable if versioning propagation is still in progress."""
        if not self._is_versioning_propagation_complete(bucket):
            raise ValueError("ServiceUnavailable: Versioning propagation in progress (15-min delay).")

    def _check_public_block_policy(self, bucket: Bucket, policy_document: str):
        """If block_public_policy or restrict_public_buckets is set, reject policies that grant public access."""
        if not (bucket.block_public_policy or bucket.restrict_public_buckets):
            return
        try:
            parsed = json.loads(policy_document)
        except json.JSONDecodeError:
            return
        statements = parsed.get("Statement", [])
        for stmt in statements:
            effect = stmt.get("Effect")
            if effect != "Allow":
                continue
            principal = stmt.get("Principal", {})
            if principal == "*":
                pass  # public principal
            elif isinstance(principal, dict):
                aws_principal = principal.get("AWS", "")
                if aws_principal == "*":
                    pass  # public principal
                else:
                    continue
            else:
                continue
            action = stmt.get("Action", "")
            actions = action if isinstance(action, list) else [action]
            resource = stmt.get("Resource", "")
            resources = resource if isinstance(resource, list) else [resource]
            # Check if any action is s3:GetObject or wildcard, and resource matches bucket
            has_public_read = any(
                a in ("*", "s3:*", "s3:GetObject", "s3:GetObjectVersion")
                for a in actions
            )
            if has_public_read:
                bucket_arn = bucket.arn
                for r in resources:
                    if r == "*" or r == bucket_arn or r.startswith(bucket_arn + "/"):
                        raise ValueError(
                            "AccessDenied: Public access is blocked by the Block Public Access settings."
                        )

    # ------------------------------------------------------------------
    # Tools
    # ------------------------------------------------------------------

    @tool
    def create_bucket(self, name: str, region: str = "us-east-1",
                      object_lock_enabled: bool = False,
                      tags: Optional[Dict[str, str]] = None) -> dict:
        """Creates a new bucket with globally unique name.

        Args:
            name: Globally unique bucket name, 3-63 lowercase alphanumeric/hyphen/period.
            region: AWS region, e.g., us-east-1.
            object_lock_enabled: Enable Object Lock (immutable after creation).
            tags: Key-value tags, max 10 pairs.

        Returns:
            Created Bucket object details.
        """
        if tags is None:
            tags = {}

        if not self._is_valid_bucket_name(name):
            raise ValueError("InvalidBucketName")

        if name in self.config.bucket_names_to_ids:
            raise ValueError("BucketAlreadyExists")

        self._check_bucket_quota()

        if len(tags) > 10:
            raise ValueError("TooManyTags")

        bid = self._generate_bucket_id()
        bucket = Bucket(
            bucket_id=bid,
            name=name,
            region=region,
            created_at=self.config.current_time,
            owner_id=self.config.account_id,
            object_lock_enabled=object_lock_enabled,
            tags=dict(tags),
        )
        bucket.update_arn()

        if object_lock_enabled:
            bucket.versioning_status = "Enabled"
            self.config.versioning_enabled_at[bid] = self.config.current_time

        self.config.buckets[bid] = bucket
        self.config.bucket_names_to_ids[name] = bid

        return bucket.model_dump()

    @tool
    def list_buckets(self) -> dict:
        """Returns all buckets owned by the current account.

        Args:
            None.

        Returns:
            Dictionary with list of buckets.
        """
        buckets_list = []
        for b in self.config.buckets.values():
            if b.owner_id == self.config.account_id:
                buckets_list.append(b.model_dump())
        return {"buckets": buckets_list}

    @tool
    def get_bucket(self, bucket_name: str) -> dict:
        """Fetches bucket details by name.

        Args:
            bucket_name: Name of the bucket to retrieve.

        Returns:
            Bucket object details.
        """
        b = self._get_bucket_by_name_or_raise(bucket_name)
        return b.model_dump()

    @tool
    def delete_bucket(self, bucket_name: str) -> dict:
        """Deletes a bucket only if it is completely empty.

        Args:
            bucket_name: Name of the bucket to delete.

        Returns:
            Confirmation of deletion.
        """
        b = self._get_bucket_by_name_or_raise(bucket_name)
        if not self._bucket_is_empty(b):
            raise ValueError("BucketNotEmpty")
        bid = b.bucket_id
        del self.config.buckets[bid]
        del self.config.bucket_names_to_ids[bucket_name]
        # Clean up associated configs
        self.config.lifecycle_rules = {k: v for k, v in self.config.lifecycle_rules.items() if v.bucket_id != bid}
        self.config.bucket_policies = {k: v for k, v in self.config.bucket_policies.items() if k != bid}
        self.config.website_configs = {k: v for k, v in self.config.website_configs.items() if k != bid}
        self.config.cors_configs = {k: v for k, v in self.config.cors_configs.items() if k != bid}
        self.config.object_lock_configs = {k: v for k, v in self.config.object_lock_configs.items() if k != bid}
        if bid in self.config.versioning_enabled_at:
            del self.config.versioning_enabled_at[bid]
        return {"message": f"Bucket {bucket_name} deleted successfully."}

    @tool
    def put_bucket_versioning(self, bucket_name: str, status: str) -> dict:
        """Sets the versioning state for a bucket.

        Args:
            bucket_name: Name of the bucket.
            status: Versioning status: Enabled or Suspended.

        Returns:
            Updated versioning status.
        """
        b = self._get_bucket_by_name_or_raise(bucket_name)
        if status not in ("Enabled", "Suspended"):
            raise ValueError("InvalidVersioningState")

        if b.object_lock_enabled and status == "Suspended":
            raise ValueError("InvalidVersioningState: Cannot suspend versioning when Object Lock is enabled.")

        current = b.versioning_status
        if current == status:
            return {"versioning_status": status}

        if current == "Unversioned" and status == "Suspended":
            raise ValueError("InvalidVersioningState: Cannot move directly to Suspended from Unversioned.")

        if current == "Unversioned" and status == "Enabled":
            b.versioning_status = "Enabled"
            self.config.versioning_enabled_at[b.bucket_id] = self.config.current_time
        elif current == "Enabled" and status == "Suspended":
            b.versioning_status = "Suspended"
        elif current == "Suspended" and status == "Enabled":
            b.versioning_status = "Enabled"
        else:
            raise ValueError("InvalidVersioningState")

        return {"versioning_status": b.versioning_status}

    @tool
    def get_bucket_versioning(self, bucket_name: str) -> dict:
        """Returns the versioning status and MFA delete status for a bucket.

        Args:
            bucket_name: Name of the bucket.

        Returns:
            Versioning configuration.
        """
        b = self._get_bucket_by_name_or_raise(bucket_name)
        return {"versioning_status": b.versioning_status, "mfa_delete_enabled": b.mfa_delete_enabled}

    @tool
    def put_bucket_policy(self, bucket_name: str, policy_document: str,
                          confirm_remove_self_bucket_access: bool = False) -> dict:
        """Attaches or replaces a JSON policy document on a bucket.

        Args:
            bucket_name: Name of the bucket.
            policy_document: JSON string of the IAM policy document.
            confirm_remove_self_bucket_access: Acknowledge potential removal of owner access.

        Returns:
            Confirmation message.
        """
        b = self._get_bucket_by_name_or_raise(bucket_name)

        try:
            parsed = json.loads(policy_document)
        except json.JSONDecodeError:
            raise ValueError("MalformedPolicy")

        if len(policy_document.encode("utf-8")) > 20 * 1024:
            raise ValueError("MalformedPolicy: Policy document exceeds 20 KB.")

        # Block Public Access enforcement
        self._check_public_block_policy(b, policy_document)

        # Check if policy would revoke owner access
        if not confirm_remove_self_bucket_access:
            statements = parsed.get("Statement", [])
            for stmt in statements:
                if stmt.get("Effect") == "Deny":
                    principal = stmt.get("Principal", {})
                    if principal == "*" or (isinstance(principal, dict) and "AWS" in principal):
                        action = stmt.get("Action")
                        if action == "*" or "s3:*" in (action if isinstance(action, list) else [action]):
                            resource = stmt.get("Resource")
                            resources = resource if isinstance(resource, list) else [resource]
                            matched = any(
                                r == "*" or r == b.arn or r.startswith(b.arn + "/")
                                for r in resources
                            )
                            if matched:
                                raise ValueError("MalformedPolicy: Policy would revoke owner access. Set confirm_remove_self_bucket_access=true to proceed.")

        self.config.bucket_policies[b.bucket_id] = BucketPolicy(
            bucket_id=b.bucket_id,
            policy_document=policy_document,
            version="2012-10-17",
        )
        return {"message": "Bucket policy set successfully."}

    @tool
    def get_bucket_policy(self, bucket_name: str) -> dict:
        """Retrieves the bucket policy document.

        Args:
            bucket_name: Name of the bucket.

        Returns:
            Bucket policy object.
        """
        b = self._get_bucket_by_name_or_raise(bucket_name)
        policy = self.config.bucket_policies.get(b.bucket_id)
        if policy is None:
            raise ValueError("NoSuchBucketPolicy")
        return policy.model_dump()

    @tool
    def delete_bucket_policy(self, bucket_name: str) -> dict:
        """Removes the policy from the specified bucket.

        Args:
            bucket_name: Name of the bucket.

        Returns:
            Confirmation message.
        """
        b = self._get_bucket_by_name_or_raise(bucket_name)
        self.config.bucket_policies.pop(b.bucket_id, None)
        return {"message": "Bucket policy deleted."}

    @tool
    def put_bucket_lifecycle_configuration(self, bucket_name: str, rules: List[LifecycleRuleInput]) -> dict:
        """Replaces all existing lifecycle rules with a new set.

        Args:
            bucket_name: Name of the bucket.
            rules: Array of lifecycle rule input objects.

        Returns:
            Confirmation message.
        """
        b = self._get_bucket_by_name_or_raise(bucket_name)

        if len(rules) > 1000:
            raise ValueError("InvalidLifecycleConfiguration: Maximum 1000 rules allowed.")

        rule_ids = set()
        for rule_data in rules:
            if not isinstance(rule_data, LifecycleRuleInput):
                rule_data = LifecycleRuleInput(**rule_data)
            rid = rule_data.rule_id
            if not rid or len(rid) > 255:
                raise ValueError("InvalidLifecycleConfiguration: rule_id must be 1-255 characters.")
            if rid in rule_ids:
                raise ValueError("InvalidLifecycleConfiguration: Duplicate rule_id.")
            rule_ids.add(rid)

            self._check_lifecycle_filter(rule_data)

            tsc = rule_data.transition_storage_class
            if tsc is not None:
                self._validate_storage_class(tsc)
                # Check waterfall: target must be reachable from STANDARD
                if tsc not in self.TRANSITION_WATERFALL.get("STANDARD", set()):
                    raise ValueError(
                        f"InvalidLifecycleConfiguration: Cannot transition to {tsc} (not a valid downstream class)."
                    )
                tdays = rule_data.transition_days
                if tdays is not None:
                    min_days = self.MIN_TRANSITION_DAYS.get(tsc, 0)
                    if tdays < min_days:
                        raise ValueError(
                            f"InvalidLifecycleConfiguration: {tsc} requires at least {min_days} days."
                        )

            ntsc = rule_data.noncurrent_transition_storage_class
            if ntsc is not None:
                self._validate_storage_class(ntsc)
                # Check waterfall for noncurrent transitions too
                if ntsc not in self.TRANSITION_WATERFALL.get("STANDARD", set()):
                    raise ValueError(
                        f"InvalidLifecycleConfiguration: Cannot transition noncurrent to {ntsc} (not a valid downstream class)."
                    )
                ntdays = rule_data.noncurrent_transition_days
                if ntdays is not None:
                    min_days = self.MIN_TRANSITION_DAYS.get(ntsc, 0)
                    if ntdays < min_days:
                        raise ValueError(
                            f"InvalidLifecycleConfiguration: {ntsc} noncurrent requires at least {min_days} days."
                        )

        # Remove existing rules for this bucket
        self.config.lifecycle_rules = {
            k: v for k, v in self.config.lifecycle_rules.items() if v.bucket_id != b.bucket_id
        }

        for rule_data in rules:
            if not isinstance(rule_data, LifecycleRuleInput):
                rule_data = LifecycleRuleInput(**rule_data)
            lr = LifecycleRule(bucket_id=b.bucket_id, **rule_data.model_dump())
            self.config.lifecycle_rules[lr.rule_id] = lr

        return {"message": "Lifecycle configuration set successfully."}

    @tool
    def get_bucket_lifecycle_configuration(self, bucket_name: str) -> dict:
        """Returns all lifecycle rules for a bucket.

        Args:
            bucket_name: Name of the bucket.

        Returns:
            List of lifecycle rules.
        """
        b = self._get_bucket_by_name_or_raise(bucket_name)
        bucket_rules = [lr.model_dump() for lr in self.config.lifecycle_rules.values()
                        if lr.bucket_id == b.bucket_id]
        if not bucket_rules:
            raise ValueError("NoSuchLifecycleConfiguration")
        return {"rules": bucket_rules}

    @tool
    def delete_bucket_lifecycle(self, bucket_name: str) -> dict:
        """Removes all lifecycle rules from the bucket.

        Args:
            bucket_name: Name of the bucket.

        Returns:
            Confirmation message.
        """
        b = self._get_bucket_by_name_or_raise(bucket_name)
        self.config.lifecycle_rules = {
            k: v for k, v in self.config.lifecycle_rules.items() if v.bucket_id != b.bucket_id
        }
        return {"message": "Lifecycle configuration deleted."}

    @tool
    def put_bucket_website(self, bucket_name: str,
                           index_document: Optional[str] = None,
                           error_document: Optional[str] = None,
                           redirect_all_requests_to: Optional[RedirectAllRequestsTo] = None,
                           routing_rules: Optional[List[RoutingRule]] = None) -> dict:
        """Configures static website hosting for a bucket.

        Args:
            bucket_name: Name of the bucket.
            index_document: Index document filename.
            error_document: Error document filename.
            redirect_all_requests_to: Hostname and protocol for global redirect.
            routing_rules: Advanced routing rules.

        Returns:
            Confirmation message.
        """
        b = self._get_bucket_by_name_or_raise(bucket_name)

        if redirect_all_requests_to:
            hostname = redirect_all_requests_to.host_name
            protocol = redirect_all_requests_to.protocol
        else:
            if not index_document:
                raise ValueError("InvalidWebsiteConfig: index_document required when not using redirect_all.")
            hostname = None
            protocol = None

        if routing_rules is None:
            routing_rules = []
        if len(routing_rules) > 50:
            raise ValueError("InvalidWebsiteConfig: Maximum 50 routing rules.")

        wc = WebsiteConfig(
            bucket_id=b.bucket_id,
            index_document=index_document,
            error_document=error_document,
            redirect_all_requests_to_hostname=hostname,
            redirect_all_requests_to_protocol=protocol,
            routing_rules=[r.model_dump() if isinstance(r, RoutingRule) else r for r in routing_rules],
        )
        self.config.website_configs[b.bucket_id] = wc
        return {"message": "Website configuration set."}

    @tool
    def get_bucket_website(self, bucket_name: str) -> dict:
        """Retrieves the website hosting configuration.

        Args:
            bucket_name: Name of the bucket.

        Returns:
            Website configuration.
        """
        b = self._get_bucket_by_name_or_raise(bucket_name)
        wc = self.config.website_configs.get(b.bucket_id)
        if wc is None:
            raise ValueError("NotFound")
        return wc.model_dump()

    @tool
    def delete_bucket_website(self, bucket_name: str) -> dict:
        """Removes the website hosting configuration.

        Args:
            bucket_name: Name of the bucket.

        Returns:
            Confirmation message.
        """
        b = self._get_bucket_by_name_or_raise(bucket_name)
        self.config.website_configs.pop(b.bucket_id, None)
        return {"message": "Website configuration deleted."}

    @tool
    def put_bucket_cors(self, bucket_name: str, cors_rules: List[dict]) -> dict:
        """Sets the Cross-Origin Resource Sharing configuration.

        Args:
            bucket_name: Name of the bucket.
            cors_rules: Array of CORS rule objects.

        Returns:
            Confirmation message.
        """
        b = self._get_bucket_by_name_or_raise(bucket_name)
        if len(cors_rules) > 100:
            raise ValueError("InvalidCORSConfig: Maximum 100 CORS rules.")
        self.config.cors_configs[b.bucket_id] = CORSConfig(
            bucket_id=b.bucket_id,
            cors_rules=cors_rules,
        )
        return {"message": "CORS configuration set."}

    @tool
    def get_bucket_cors(self, bucket_name: str) -> dict:
        """Retrieves the CORS configuration.

        Args:
            bucket_name: Name of the bucket.

        Returns:
            CORS configuration.
        """
        b = self._get_bucket_by_name_or_raise(bucket_name)
        cc = self.config.cors_configs.get(b.bucket_id)
        if cc is None:
            raise ValueError("NotFound")
        return cc.model_dump()

    @tool
    def delete_bucket_cors(self, bucket_name: str) -> dict:
        """Removes the CORS configuration.

        Args:
            bucket_name: Name of the bucket.

        Returns:
            Confirmation message.
        """
        b = self._get_bucket_by_name_or_raise(bucket_name)
        self.config.cors_configs.pop(b.bucket_id, None)
        return {"message": "CORS configuration deleted."}

    @tool
    def put_public_access_block(self, bucket_name: str,
                                block_public_acls: bool = True,
                                block_public_policy: bool = True,
                                ignore_public_acls: bool = True,
                                restrict_public_buckets: bool = True) -> dict:
        """Sets the Block Public Access settings at the bucket level.

        Args:
            bucket_name: Name of the bucket.
            block_public_acls: Block public ACLs.
            block_public_policy: Block public bucket policies.
            ignore_public_acls: Ignore public ACLs.
            restrict_public_buckets: Restrict public buckets.

        Returns:
            Confirmation message.
        """
        b = self._get_bucket_by_name_or_raise(bucket_name)
        b.block_public_acls = block_public_acls
        b.block_public_policy = block_public_policy
        b.ignore_public_acls = ignore_public_acls
        b.restrict_public_buckets = restrict_public_buckets
        return {"message": "Public access block configuration set."}

    @tool
    def get_public_access_block(self, bucket_name: str) -> dict:
        """Retrieves the Block Public Access configuration for the bucket.

        Args:
            bucket_name: Name of the bucket.

        Returns:
            Public access block configuration.
        """
        b = self._get_bucket_by_name_or_raise(bucket_name)
        return {
            "block_public_acls": b.block_public_acls,
            "block_public_policy": b.block_public_policy,
            "ignore_public_acls": b.ignore_public_acls,
            "restrict_public_buckets": b.restrict_public_buckets,
        }

    @tool
    def put_object(self, bucket_name: str, key: str, size_bytes: int,
                   content_type: str = "binary/octet-stream",
                   metadata: Optional[Dict[str, str]] = None,
                   storage_class: str = "STANDARD",
                   server_side_encryption: Optional[str] = None,
                   ssekms_key_id: Optional[str] = None,
                   tagging: Optional[Dict[str, str]] = None,
                   object_lock_mode: Optional[str] = None,
                   object_lock_retain_until_date: Optional[str] = None,
                   object_lock_legal_hold_status: Optional[str] = None,
                   if_none_match: bool = False) -> dict:
        """Stores an object in a bucket.

        Args:
            bucket_name: Target bucket name.
            key: Object key (1-1024 bytes UTF-8).
            size_bytes: Simulated object body size in bytes.
            content_type: MIME type.
            metadata: User-defined metadata key-value pairs.
            storage_class: Storage class for the object.
            server_side_encryption: SSE algorithm: AES256 or aws:kms.
            ssekms_key_id: Required KMS key ARN if encryption is aws:kms.
            tagging: Object tags, max 10 pairs.
            object_lock_mode: Lock mode: GOVERNANCE or COMPLIANCE.
            object_lock_retain_until_date: ISO 8601 retention expiry date.
            object_lock_legal_hold_status: Legal hold: ON or OFF.
            if_none_match: Fail if the object already exists at the key.

        Returns:
            Created object metadata.
        """
        b = self._get_bucket_by_name_or_raise(bucket_name)

        if metadata is None:
            metadata = {}
        if tagging is None:
            tagging = {}

        if len(key.encode("utf-8")) > 1024:
            raise ValueError("InvalidKey: Key must be 1-1024 bytes.")
        if not key:
            raise ValueError("InvalidKey: Key cannot be empty.")

        if size_bytes < 0:
            raise ValueError("InvalidSize")
        if size_bytes > 5 * 1024 * 1024 * 1024:
            raise ValueError("EntityTooLarge")

        self._validate_storage_class(storage_class)

        if server_side_encryption == "aws:kms" and not ssekms_key_id:
            raise ValueError("InvalidEncryption: ssekms_key_id required for aws:kms.")
        if server_side_encryption and server_side_encryption not in ("AES256", "aws:kms"):
            raise ValueError("InvalidEncryption")

        if len(tagging) > 10:
            raise ValueError("TooManyTags")

        if self._metadata_size(metadata) > 2000:
            raise ValueError("InvalidMetadata: Total metadata size exceeds 2000 bytes.")

        if if_none_match:
            existing = self._find_latest_version(b.bucket_id, key)
            if existing is not None and not existing.is_delete_marker:
                raise ValueError("PreconditionFailed")

        if object_lock_mode or object_lock_retain_until_date or object_lock_legal_hold_status:
            if not b.object_lock_enabled:
                raise ValueError("InvalidRequest: Bucket must have Object Lock enabled.")
            if object_lock_mode and object_lock_mode not in ("GOVERNANCE", "COMPLIANCE"):
                raise ValueError("InvalidRequest: Invalid retention mode.")
            if object_lock_legal_hold_status and object_lock_legal_hold_status not in ("ON", "OFF"):
                raise ValueError("InvalidRequest: Invalid legal hold status.")

        oid = self._generate_object_id()
        etag = self._generate_etag()
        is_encrypted = server_side_encryption is not None

        obj = S3Object(
            object_id=oid,
            bucket_id=b.bucket_id,
            key=key,
            size_bytes=size_bytes,
            etag=etag,
            storage_class=storage_class,
            content_type=content_type,
            metadata=dict(metadata),
            is_encrypted=is_encrypted,
            server_side_encryption=server_side_encryption,
            ssekms_key_id=ssekms_key_id,
            last_modified=self.config.current_time,
            created_at=self.config.current_time,
            tags=dict(tagging),
        )
        self.config.objects[oid] = obj

        version = self._make_version_from_object(obj, b)
        if object_lock_mode and object_lock_retain_until_date:
            version.retention_mode = object_lock_mode
            version.retain_until_date = object_lock_retain_until_date
        if object_lock_legal_hold_status:
            version.legal_hold_status = object_lock_legal_hold_status
        elif b.object_lock_enabled:
            self._apply_default_retention(b, version)

        self._mark_other_versions_not_latest(b.bucket_id, key, exclude_version_id=version.version_id)
        self.config.object_versions[self._version_key(b.bucket_id, key, version.version_id)] = version

        return {
            "object_id": oid,
            "version_id": version.version_id,
            "etag": etag,
            "key": key,
            "storage_class": storage_class,
        }

    @tool
    def get_object(self, bucket_name: str, key: str,
                   version_id: Optional[str] = None,
                   if_match: Optional[str] = None,
                   if_none_match: Optional[str] = None,
                   if_modified_since: Optional[str] = None,
                   if_unmodified_since: Optional[str] = None) -> dict:
        """Retrieves object metadata.

        Args:
            bucket_name: Name of the bucket.
            key: Object key.
            version_id: Specific version ID to retrieve.
            if_match: Conditional ETag match.
            if_none_match: Conditional ETag non-match.
            if_modified_since: ISO 8601 date.
            if_unmodified_since: ISO 8601 date.

        Returns:
            Object metadata.
        """
        b = self._get_bucket_by_name_or_raise(bucket_name)

        # Enforce versioning propagation delay
        self._enforce_propagation(b)

        target_version = None
        if version_id:
            target_version = self._find_version_by_id(version_id)
            if target_version is None or target_version.bucket_id != b.bucket_id or target_version.key != key:
                raise ValueError("NoSuchKey")
        else:
            target_version = self._find_latest_version(b.bucket_id, key)
            if target_version is None or target_version.is_delete_marker:
                raise ValueError("NoSuchKey")

        if self._is_archived(target_version.storage_class) and not self._check_restored(target_version):
            raise ValueError("InvalidObjectState")

        if if_match and target_version.etag != if_match:
            raise ValueError("PreconditionFailed")
        if if_none_match and target_version.etag == if_none_match:
            raise ValueError("NotModified")
        if if_modified_since:
            try:
                mod_dt = datetime.fromisoformat(if_modified_since.replace("Z", "+00:00"))
                last_dt = datetime.fromisoformat(target_version.last_modified.replace("Z", "+00:00"))
            except Exception:
                pass
            else:
                if not (last_dt > mod_dt):
                    raise ValueError("NotModified")
        if if_unmodified_since:
            try:
                unmod_dt = datetime.fromisoformat(if_unmodified_since.replace("Z", "+00:00"))
                last_dt = datetime.fromisoformat(target_version.last_modified.replace("Z", "+00:00"))
            except Exception:
                pass
            else:
                if not (last_dt <= unmod_dt):
                    raise ValueError("PreconditionFailed")

        return {
            "key": target_version.key,
            "version_id": target_version.version_id,
            "size_bytes": target_version.size_bytes,
            "etag": target_version.etag,
            "storage_class": target_version.storage_class,
            "content_type": target_version.content_type,
            "metadata": dict(target_version.metadata),
            "last_modified": target_version.last_modified,
            "tags": dict(target_version.tags),
            "legal_hold_status": target_version.legal_hold_status,
            "retention_mode": target_version.retention_mode,
            "retain_until_date": target_version.retain_until_date,
            "server_side_encryption": target_version.server_side_encryption,
        }

    @tool
    def head_object(self, bucket_name: str, key: str,
                    version_id: Optional[str] = None) -> dict:
        """Returns object metadata without the body.

        Args:
            bucket_name: Name of the bucket.
            key: Object key.
            version_id: Specific version ID.

        Returns:
            Object metadata.
        """
        b = self._get_bucket_by_name_or_raise(bucket_name)
        self._enforce_propagation(b)
        return self.get_object(bucket_name, key, version_id=version_id)

    @tool
    def delete_object(self, bucket_name: str, key: str,
                      version_id: Optional[str] = None,
                      bypass_governance_retention: bool = False) -> dict:
        """Deletes an object.

        Args:
            bucket_name: Name of the bucket.
            key: Object key.
            version_id: Specific version ID to permanently delete.
            bypass_governance_retention: Override GOVERNANCE mode retention lock.

        Returns:
            Deletion result.
        """
        b = self._get_bucket_by_name_or_raise(bucket_name)

        if version_id:
            target = self._find_version_by_id(version_id)
            if target is None or target.bucket_id != b.bucket_id or target.key != key:
                raise ValueError("NoSuchKey")

            if target.legal_hold_status == "ON":
                raise ValueError("AccessDenied: Object has legal hold.")
            if target.retention_mode == "COMPLIANCE":
                try:
                    retain_dt = datetime.fromisoformat(target.retain_until_date.replace("Z", "+00:00"))
                    current_dt = datetime.fromisoformat(self.config.current_time.replace("Z", "+00:00"))
                    if current_dt < retain_dt:
                        raise ValueError("AccessDenied: Object is protected by COMPLIANCE retention.")
                except Exception:
                    raise ValueError("AccessDenied: Object is protected by COMPLIANCE retention.")
            if target.retention_mode == "GOVERNANCE" and not bypass_governance_retention:
                try:
                    retain_dt = datetime.fromisoformat(target.retain_until_date.replace("Z", "+00:00"))
                    current_dt = datetime.fromisoformat(self.config.current_time.replace("Z", "+00:00"))
                    if current_dt < retain_dt:
                        raise ValueError("AccessDenied: Object is protected by GOVERNANCE retention. Use bypass_governance_retention.")
                except Exception:
                    pass

            oid = target.object_id
            del_key = self._version_key(b.bucket_id, key, version_id)
            self.config.object_versions.pop(del_key, None)

            remaining = [v for v in self.config.object_versions.values() if v.object_id == oid]
            if not remaining:
                self.config.objects.pop(oid, None)

            return {
                "delete_marker": False,
                "version_id": version_id,
                "key": key,
            }
        else:
            latest = self._find_latest_version(b.bucket_id, key)
            if latest is None:
                raise ValueError("NoSuchKey")

            if latest.legal_hold_status == "ON":
                raise ValueError("AccessDenied: Object has legal hold.")
            if latest.retention_mode == "COMPLIANCE":
                try:
                    retain_dt = datetime.fromisoformat(latest.retain_until_date.replace("Z", "+00:00"))
                    current_dt = datetime.fromisoformat(self.config.current_time.replace("Z", "+00:00"))
                    if current_dt < retain_dt:
                        raise ValueError("AccessDenied: Object is protected by COMPLIANCE retention.")
                except Exception:
                    raise ValueError("AccessDenied: Object is protected by COMPLIANCE retention.")
            if latest.retention_mode == "GOVERNANCE" and not bypass_governance_retention:
                try:
                    retain_dt = datetime.fromisoformat(latest.retain_until_date.replace("Z", "+00:00"))
                    current_dt = datetime.fromisoformat(self.config.current_time.replace("Z", "+00:00"))
                    if current_dt < retain_dt:
                        raise ValueError("AccessDenied: Object is protected by GOVERNANCE retention. Use bypass_governance_retention.")
                except Exception:
                    pass

            if b.versioning_status in ("Enabled", "Suspended"):
                dm_version_id = self._generate_version_id() if b.versioning_status == "Enabled" else "null"
                dm = ObjectVersion(
                    version_id=dm_version_id,
                    object_id=latest.object_id,
                    bucket_id=b.bucket_id,
                    key=key,
                    size_bytes=0,
                    etag=self._generate_etag(),
                    storage_class=latest.storage_class,
                    is_latest=True,
                    is_delete_marker=True,
                    last_modified=self.config.current_time,
                    legal_hold_status="OFF",
                    tags={},
                )
                self._mark_other_versions_not_latest(b.bucket_id, key, exclude_version_id=dm_version_id)
                self.config.object_versions[self._version_key(b.bucket_id, key, dm_version_id)] = dm
                return {
                    "delete_marker": True,
                    "version_id": dm_version_id,
                    "key": key,
                }
            else:
                oid = latest.object_id
                del_key = self._version_key(b.bucket_id, key, latest.version_id)
                self.config.object_versions.pop(del_key, None)
                self.config.objects.pop(oid, None)
                return {
                    "delete_marker": False,
                    "version_id": "null",
                    "key": key,
                }

    @tool
    def delete_objects(self, bucket_name: str, objects: List[ObjectIdentifier],
                       quiet: bool = False,
                       bypass_governance_retention: bool = False) -> dict:
        """Deletes up to 1000 objects in a batch.

        Args:
            bucket_name: Name of the bucket.
            objects: List of ObjectIdentifier (Key, optional VersionId).
            quiet: Return only errors if true.
            bypass_governance_retention: Override GOVERNANCE mode retention lock.

        Returns:
            Deletion results.
        """
        b = self._get_bucket_by_name_or_raise(bucket_name)

        if len(objects) > 1000:
            raise ValueError("TooManyObjects")

        deleted = []
        errors = []

        for obj in objects:
            obj_key = obj.Key
            obj_vid = obj.VersionId
            if not obj_key:
                errors.append({"Key": obj_key, "Error": "InvalidArgument"})
                continue
            try:
                result = self.delete_object(
                    bucket_name,
                    obj_key,
                    version_id=obj_vid,
                    bypass_governance_retention=bypass_governance_retention,
                )
                if not quiet:
                    deleted.append(result)
            except ValueError as e:
                err_code = str(e)
                errors.append({"Key": obj_key, "VersionId": obj_vid, "Error": err_code})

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
                    tagging: Optional[Dict[str, str]] = None) -> dict:
        """Copies an object up to 5 GB to a new location atomically.

        Args:
            source_bucket: Source bucket name.
            source_key: Source object key.
            destination_bucket: Target bucket name.
            destination_key: Target object key.
            source_version_id: Source object version ID.
            metadata_directive: COPY or REPLACE source metadata.
            storage_class: Storage class for the copy.
            server_side_encryption: SSE algorithm.
            tagging_directive: COPY or REPLACE source tags.
            metadata: New metadata if directive is REPLACE.
            tagging: New tags if directive is REPLACE.

        Returns:
            Copy result with object metadata.
        """
        src_b = self._get_bucket_by_name_or_raise(source_bucket)
        dst_b = self._get_bucket_by_name_or_raise(destination_bucket)

        src_version = None
        if source_version_id:
            src_version = self._find_version_by_id(source_version_id)
            if src_version is None or src_version.bucket_id != src_b.bucket_id or src_version.key != source_key:
                raise ValueError("NoSuchKey")
        else:
            src_version = self._find_latest_version(src_b.bucket_id, source_key)
            if src_version is None or src_version.is_delete_marker:
                raise ValueError("NoSuchKey")

        if self._is_archived(src_version.storage_class) and not self._check_restored(src_version):
            raise ValueError("InvalidObjectState")

        if src_version.size_bytes > 5 * 1024 * 1024 * 1024:
            raise ValueError("EntityTooLarge")

        if metadata_directive == "COPY":
            dest_metadata = dict(src_version.metadata)
        else:
            dest_metadata = dict(metadata) if metadata else {}
            if self._metadata_size(dest_metadata) > 2000:
                raise ValueError("InvalidMetadata: Total metadata size exceeds 2000 bytes.")

        if tagging_directive == "COPY":
            dest_tags = dict(src_version.tags)
        else:
            dest_tags = dict(tagging) if tagging else {}

        dest_storage_class = storage_class if storage_class else src_version.storage_class
        self._validate_storage_class(dest_storage_class)

        if server_side_encryption == "aws:kms":
            raise ValueError("InvalidEncryption: KMS key info needed, simplified.")
        if server_side_encryption and server_side_encryption not in ("AES256", "aws:kms"):
            raise ValueError("InvalidEncryption")

        dst_oid = self._generate_object_id()
        etag = self._generate_etag()
        is_encrypted = server_side_encryption is not None

        dst_obj = S3Object(
            object_id=dst_oid,
            bucket_id=dst_b.bucket_id,
            key=destination_key,
            size_bytes=src_version.size_bytes,
            etag=etag,
            storage_class=dest_storage_class,
            content_type=src_version.content_type,
            metadata=dest_metadata,
            is_encrypted=is_encrypted,
            server_side_encryption=server_side_encryption,
            last_modified=self.config.current_time,
            created_at=self.config.current_time,
            tags=dest_tags,
        )
        self.config.objects[dst_oid] = dst_obj

        dst_version = self._make_version_from_object(dst_obj, dst_b)
        self._mark_other_versions_not_latest(dst_b.bucket_id, destination_key, exclude_version_id=dst_version.version_id)
        self.config.object_versions[self._version_key(dst_b.bucket_id, destination_key, dst_version.version_id)] = dst_version

        return {
            "object_id": dst_oid,
            "version_id": dst_version.version_id,
            "etag": etag,
            "key": destination_key,
            "copy_source": f"{source_bucket}/{source_key}",
        }

    @tool
    def create_multipart_upload(self, bucket_name: str, key: str,
                                storage_class: str = "STANDARD",
                                server_side_encryption: Optional[str] = None,
                                metadata: Optional[Dict[str, str]] = None) -> dict:
        """Initiates a multipart upload session.

        Args:
            bucket_name: Target bucket.
            key: Object key.
            storage_class: Target storage class.
            server_side_encryption: SSE algorithm.
            metadata: User-defined metadata.

        Returns:
            Upload session details.
        """
        b = self._get_bucket_by_name_or_raise(bucket_name)

        if metadata is None:
            metadata = {}

        self._validate_storage_class(storage_class)

        active_uploads = [u for u in self.config.multipart_uploads.values()
                          if u.bucket_id == b.bucket_id and not u.is_aborted and not u.is_completed]
        if len(active_uploads) >= 1000:
            raise ValueError("TooManyMultipartUploads")

        if server_side_encryption == "aws:kms":
            raise ValueError("InvalidEncryption: KMS key info needed, simplified.")
        if server_side_encryption and server_side_encryption not in ("AES256", "aws:kms"):
            raise ValueError("InvalidEncryption")

        upload_id = self._generate_upload_id()
        mu = MultipartUpload(
            upload_id=upload_id,
            bucket_id=b.bucket_id,
            key=key,
            initiated_at=self.config.current_time,
            storage_class=storage_class,
            initiated_by=self.config.account_id,
            server_side_encryption=server_side_encryption,
            metadata=dict(metadata),
        )
        self.config.multipart_uploads[upload_id] = mu
        self.config.upload_parts[upload_id] = {}

        return {
            "upload_id": upload_id,
            "bucket": bucket_name,
            "key": key,
            "storage_class": storage_class,
        }

    @tool
    def upload_part(self, bucket_name: str, key: str, upload_id: str,
                    part_number: int, content_length: int) -> dict:
        """Uploads a part for the given multipart upload session.

        Args:
            bucket_name: Target bucket.
            key: Object key.
            upload_id: Unique upload session ID.
            part_number: Part number (1 to 10000).
            content_length: Size of this part in bytes.

        Returns:
            Uploaded part metadata.
        """
        b = self._get_bucket_by_name_or_raise(bucket_name)
        mu = self._get_active_multipart_upload(b.bucket_id, key, upload_id)

        if part_number < 1 or part_number > 10000:
            raise ValueError("InvalidPartNumber")

        etag = self._generate_etag()
        up = UploadPart(
            upload_id=upload_id,
            part_number=part_number,
            size_bytes=content_length,
            etag=etag,
            last_modified=self.config.current_time,
        )
        self.config.upload_parts[upload_id][part_number] = up

        return {
            "part_number": part_number,
            "etag": etag,
        }

    @tool
    def complete_multipart_upload(self, bucket_name: str, key: str,
                                  upload_id: str,
                                  parts: List[PartIdentifier]) -> dict:
        """Assembles all uploaded parts into the final object.

        Args:
            bucket_name: Target bucket.
            key: Object key.
            upload_id: Unique upload session ID.
            parts: List of PartIdentifier (PartNumber, ETag) objects to assemble.

        Returns:
            Created object metadata.
        """
        b = self._get_bucket_by_name_or_raise(bucket_name)
        mu = self._get_active_multipart_upload(b.bucket_id, key, upload_id)
        stored_parts = self.config.upload_parts.get(upload_id, {})

        if not parts:
            raise ValueError("InvalidPart: No parts provided.")

        sorted_parts = sorted(parts, key=lambda p: p.PartNumber)

        expected_num = 1
        total_size = 0
        for p in sorted_parts:
            pn = p.PartNumber
            petag = p.ETag
            if pn != expected_num:
                raise ValueError("InvalidPartOrder")
            stored = stored_parts.get(pn)
            if stored is None:
                raise ValueError(f"InvalidPart: Part {pn} not uploaded.")
            if stored.etag != petag:
                raise ValueError(f"InvalidPart: ETag mismatch for part {pn}.")
            if pn != sorted_parts[-1].PartNumber and stored.size_bytes < 5 * 1024 * 1024:
                raise ValueError("EntityTooSmall")
            total_size += stored.size_bytes
            expected_num += 1

        oid = self._generate_object_id()
        etag = self._generate_etag()
        is_encrypted = mu.server_side_encryption is not None

        obj = S3Object(
            object_id=oid,
            bucket_id=b.bucket_id,
            key=key,
            size_bytes=total_size,
            etag=etag,
            storage_class=mu.storage_class,
            content_type="binary/octet-stream",
            metadata=dict(mu.metadata),
            is_encrypted=is_encrypted,
            server_side_encryption=mu.server_side_encryption,
            last_modified=self.config.current_time,
            created_at=self.config.current_time,
        )
        self.config.objects[oid] = obj

        version = self._make_version_from_object(obj, b)
        self._mark_other_versions_not_latest(b.bucket_id, key, exclude_version_id=version.version_id)
        self.config.object_versions[self._version_key(b.bucket_id, key, version.version_id)] = version

        mu.is_completed = True

        return {
            "object_id": oid,
            "version_id": version.version_id,
            "etag": etag,
            "key": key,
            "bucket": bucket_name,
            "storage_class": mu.storage_class,
        }

    @tool
    def abort_multipart_upload(self, bucket_name: str, key: str, upload_id: str) -> dict:
        """Cancels an in-progress multipart upload and cleans up all uploaded parts.

        Args:
            bucket_name: Target bucket.
            key: Object key.
            upload_id: Upload session ID.

        Returns:
            Confirmation message.
        """
        b = self._get_bucket_by_name_or_raise(bucket_name)
        mu = self._get_active_multipart_upload(b.bucket_id, key, upload_id)

        mu.is_aborted = True
        self.config.upload_parts.pop(upload_id, None)

        return {"message": "Multipart upload aborted."}

    @tool
    def list_multipart_uploads(self, bucket_name: str, max_uploads: int = 1000) -> dict:
        """Lists in-progress multipart uploads in a bucket.

        Args:
            bucket_name: Bucket name.
            max_uploads: Maximum number of uploads to return (1-1000).

        Returns:
            List of in-progress uploads.
        """
        b = self._get_bucket_by_name_or_raise(bucket_name)
        max_uploads = max(1, min(max_uploads, 1000))

        uploads = [
            u.model_dump() for u in self.config.multipart_uploads.values()
            if u.bucket_id == b.bucket_id and not u.is_aborted and not u.is_completed
        ]
        uploads.sort(key=lambda u: u.get("initiated_at", ""))
        truncated = len(uploads) > max_uploads
        uploads = uploads[:max_uploads]

        return {"uploads": uploads, "is_truncated": truncated}

    @tool
    def list_parts(self, bucket_name: str, key: str, upload_id: str) -> dict:
        """Lists uploaded parts for a specific multipart upload.

        Args:
            bucket_name: Bucket name.
            key: Object key.
            upload_id: Upload session ID.

        Returns:
            List of parts.
        """
        b = self._get_bucket_by_name_or_raise(bucket_name)
        mu = self._get_active_multipart_upload(b.bucket_id, key, upload_id)

        parts_dict = self.config.upload_parts.get(upload_id, {})
        parts_list = [p.model_dump() for p in sorted(parts_dict.values(), key=lambda p: p.part_number)]

        return {"parts": parts_list, "upload_id": upload_id}

    @tool
    def put_object_tagging(self, bucket_name: str, key: str,
                           version_id: Optional[str] = None,
                           tagging: Optional[Dict[str, str]] = None) -> dict:
        """Replaces all tags on an object or specific version.

        Args:
            bucket_name: Bucket name.
            key: Object key.
            version_id: Specific version ID.
            tagging: Tags to set.

        Returns:
            Confirmation message.
        """
        b = self._get_bucket_by_name_or_raise(bucket_name)

        if tagging is None:
            tagging = {}
        if len(tagging) > 10:
            raise ValueError("TooManyTags")

        if version_id:
            v = self._find_version_by_id(version_id)
            if v is None or v.bucket_id != b.bucket_id or v.key != key:
                raise ValueError("NoSuchKey")
            v.tags = dict(tagging)
        else:
            latest = self._find_latest_version(b.bucket_id, key)
            if latest is None or latest.is_delete_marker:
                raise ValueError("NoSuchKey")
            latest.tags = dict(tagging)

        return {"message": "Tagging set successfully."}

    @tool
    def get_object_tagging(self, bucket_name: str, key: str,
                           version_id: Optional[str] = None) -> dict:
        """Retrieves tags for an object or version.

        Args:
            bucket_name: Bucket name.
            key: Object key.
            version_id: Specific version ID.

        Returns:
            Object tags.
        """
        b = self._get_bucket_by_name_or_raise(bucket_name)

        if version_id:
            v = self._find_version_by_id(version_id)
            if v is None or v.bucket_id != b.bucket_id or v.key != key:
                raise ValueError("NoSuchKey")
            return {"tags": dict(v.tags)}
        else:
            latest = self._find_latest_version(b.bucket_id, key)
            if latest is None or latest.is_delete_marker:
                raise ValueError("NoSuchKey")
            return {"tags": dict(latest.tags)}

    @tool
    def delete_object_tagging(self, bucket_name: str, key: str,
                              version_id: Optional[str] = None) -> dict:
        """Removes all tags from an object or version.

        Args:
            bucket_name: Bucket name.
            key: Object key.
            version_id: Specific version ID.

        Returns:
            Confirmation message.
        """
        b = self._get_bucket_by_name_or_raise(bucket_name)

        if version_id:
            v = self._find_version_by_id(version_id)
            if v is None or v.bucket_id != b.bucket_id or v.key != key:
                raise ValueError("NoSuchKey")
            v.tags = {}
        else:
            latest = self._find_latest_version(b.bucket_id, key)
            if latest is None or latest.is_delete_marker:
                raise ValueError("NoSuchKey")
            latest.tags = {}

        return {"message": "Tags deleted."}

    @tool
    def put_object_legal_hold(self, bucket_name: str, key: str,
                              version_id: Optional[str] = None,
                              status: Optional[str] = None) -> dict:
        """Sets or removes a legal hold on an object version.

        Args:
            bucket_name: Bucket name.
            key: Object key.
            version_id: Specific version ID.
            status: Legal hold status: ON or OFF.

        Returns:
            Confirmation message.
        """
        b = self._get_bucket_by_name_or_raise(bucket_name)

        if not b.object_lock_enabled:
            raise ValueError("InvalidRequest: Bucket must have Object Lock enabled.")

        if status not in ("ON", "OFF"):
            raise ValueError("InvalidRequest: Status must be ON or OFF.")

        if version_id:
            v = self._find_version_by_id(version_id)
            if v is None or v.bucket_id != b.bucket_id or v.key != key:
                raise ValueError("NoSuchKey")
        else:
            v = self._find_latest_version(b.bucket_id, key)
            if v is None or v.is_delete_marker:
                raise ValueError("NoSuchKey")

        v.legal_hold_status = status
        return {"message": f"Legal hold set to {status}."}

    @tool
    def put_object_retention(self, bucket_name: str, key: str,
                             version_id: Optional[str] = None,
                             retention_mode: Optional[str] = None,
                             retain_until_date: Optional[str] = None,
                             bypass_governance_retention: bool = False) -> dict:
        """Sets a retention period on an object version.

        Args:
            bucket_name: Bucket name.
            key: Object key.
            version_id: Specific version ID.
            retention_mode: Retention mode: GOVERNANCE or COMPLIANCE.
            retain_until_date: ISO 8601 retention expiry date.
            bypass_governance_retention: Required to override GOVERNANCE mode later.

        Returns:
            Confirmation message.
        """
        b = self._get_bucket_by_name_or_raise(bucket_name)

        if not b.object_lock_enabled:
            raise ValueError("InvalidRequest: Bucket must have Object Lock enabled.")

        if retention_mode not in ("GOVERNANCE", "COMPLIANCE"):
            raise ValueError("InvalidRequest: Retention mode must be GOVERNANCE or COMPLIANCE.")

        if version_id:
            v = self._find_version_by_id(version_id)
            if v is None or v.bucket_id != b.bucket_id or v.key != key:
                raise ValueError("NoSuchKey")
        else:
            v = self._find_latest_version(b.bucket_id, key)
            if v is None or v.is_delete_marker:
                raise ValueError("NoSuchKey")

        if v.retention_mode == "COMPLIANCE":
            raise ValueError("AccessDenied: Cannot modify COMPLIANCE retention.")

        v.retention_mode = retention_mode
        v.retain_until_date = retain_until_date

        return {"message": f"Retention set to {retention_mode} until {retain_until_date}."}

    @tool
    def restore_object(self, bucket_name: str, key: str,
                       version_id: Optional[str] = None,
                       days: int = 1,
                       tier: str = "Standard") -> dict:
        """Initiates restoration of an archived object.

        Args:
            bucket_name: Bucket name.
            key: Object key.
            version_id: Specific version ID.
            days: Number of days the restored copy is available (1-365).
            tier: Retrieval tier: Expedited, Standard, or Bulk.

        Returns:
            Confirmation message.
        """
        b = self._get_bucket_by_name_or_raise(bucket_name)

        if days < 1 or days > 365:
            raise ValueError("InvalidDays: Days must be between 1 and 365.")

        if tier not in ("Expedited", "Standard", "Bulk"):
            raise ValueError("InvalidTier")

        if version_id:
            v = self._find_version_by_id(version_id)
            if v is None or v.bucket_id != b.bucket_id or v.key != key:
                raise ValueError("NoSuchKey")
        else:
            v = self._find_latest_version(b.bucket_id, key)
            if v is None or v.is_delete_marker:
                raise ValueError("NoSuchKey")

        if not self._is_archived(v.storage_class):
            raise ValueError("InvalidObjectState: Object is not archived.")

        if v.restore_status and v.restore_status.get("ongoing_request", False):
            raise ValueError("RestoreAlreadyInProgress")

        if tier == "Expedited" and v.storage_class != "GLACIER":
            raise ValueError("InvalidTier: Expedited only available for GLACIER.")

        current_dt = datetime.fromisoformat(self.config.current_time.replace("Z", "+00:00"))
        expiry_date = current_dt + timedelta(days=days)

        v.restore_status = {
            "ongoing_request": True,
            "expiry_date": expiry_date.strftime("%Y-%m-%dT%H:%M:%SZ"),
        }

        return {
            "message": "Restore initiated.",
            "storage_class": v.storage_class,
            "restore_status": v.restore_status,
        }

    @tool
    def list_objects(self, bucket_name: str,
                     prefix: Optional[str] = None,
                     delimiter: Optional[str] = None,
                     max_keys: int = 1000,
                     start_after: Optional[str] = None) -> dict:
        """Lists objects in a bucket with support for prefix, delimiter, and pagination.

        Args:
            bucket_name: Bucket name.
            prefix: Key prefix filter.
            delimiter: Character to use for grouping keys (e.g., '/').
            max_keys: Maximum keys to return (1-1000).
            start_after: Key to start listing after.

        Returns:
            List of object metadata and common prefixes.
        """
        b = self._get_bucket_by_name_or_raise(bucket_name)

        # Enforce versioning propagation delay
        self._enforce_propagation(b)

        max_keys = max(1, min(max_keys, 1000))

        all_keys = set()
        for v in self.config.object_versions.values():
            if v.bucket_id == b.bucket_id and v.is_latest and not v.is_delete_marker:
                all_keys.add(v.key)

        if prefix:
            filtered = {k for k in all_keys if k.startswith(prefix)}
        else:
            filtered = set(all_keys)

        sorted_keys = sorted(filtered)

        if start_after:
            sorted_keys = [k for k in sorted_keys if k > start_after]

        common_prefixes = set()
        if delimiter:
            result_keys = []
            for k in sorted_keys:
                rest = k[len(prefix):] if prefix else k
                if delimiter in rest:
                    idx = rest.index(delimiter)
                    common_prefix = (prefix or "") + rest[:idx+1]
                    common_prefixes.add(common_prefix)
                else:
                    result_keys.append(k)
            sorted_keys = result_keys

        is_truncated = len(sorted_keys) > max_keys
        keys_shown = sorted_keys[:max_keys]

        contents = []
        for k in keys_shown:
            v = self._find_latest_version(b.bucket_id, k)
            if v:
                contents.append({
                    "key": k,
                    "version_id": v.version_id,
                    "size_bytes": v.size_bytes,
                    "etag": v.etag,
                    "storage_class": v.storage_class,
                    "last_modified": v.last_modified,
                })

        next_marker = keys_shown[-1] if keys_shown and is_truncated else None

        return {
            "contents": contents,
            "common_prefixes": sorted(common_prefixes),
            "is_truncated": is_truncated,
            "next_marker": next_marker,
            "max_keys": max_keys,
        }

    @tool
    def list_object_versions(self, bucket_name: str,
                             prefix: Optional[str] = None,
                             delimiter: Optional[str] = None,
                             max_keys: int = 1000,
                             key_marker: Optional[str] = None,
                             version_id_marker: Optional[str] = None) -> dict:
        """Lists all versions of all objects in a bucket.

        Args:
            bucket_name: Bucket name.
            prefix: Key prefix filter.
            delimiter: Delimiter for grouping.
            max_keys: Maximum keys to return (1-1000).
            key_marker: Pagination key marker.
            version_id_marker: Pagination version ID marker.

        Returns:
            List of versions and delete markers.
        """
        b = self._get_bucket_by_name_or_raise(bucket_name)

        # Enforce versioning propagation delay
        self._enforce_propagation(b)

        max_keys = max(1, min(max_keys, 1000))

        all_versions = [v for v in self.config.object_versions.values()
                        if v.bucket_id == b.bucket_id]

        if prefix:
            all_versions = [v for v in all_versions if v.key.startswith(prefix)]

        all_versions.sort(key=lambda v: (v.key, v.last_modified))

        if key_marker:
            all_versions = [v for v in all_versions if v.key > key_marker or
                            (v.key == key_marker and v.version_id > (version_id_marker or ""))]

        common_prefixes = set()
        if delimiter:
            grouped = {}
            for v in all_versions:
                rest = v.key[len(prefix):] if prefix else v.key
                if delimiter in rest:
                    idx = rest.index(delimiter)
                    common_prefix = (prefix or "") + rest[:idx+1]
                    common_prefixes.add(common_prefix)
                else:
                    key_group = grouped.setdefault(v.key, [])
                    key_group.append(v)
            all_versions = []
            for v in grouped.values():
                all_versions.extend(v)

        is_truncated = len(all_versions) > max_keys
        versions_shown = all_versions[:max_keys]

        versions_list = []
        delete_markers_list = []
        for v in versions_shown:
            entry = {
                "key": v.key,
                "version_id": v.version_id,
                "is_latest": v.is_latest,
                "size_bytes": v.size_bytes,
                "etag": v.etag,
                "storage_class": v.storage_class,
                "last_modified": v.last_modified,
            }
            if v.is_delete_marker:
                delete_markers_list.append(entry)
            else:
                versions_list.append(entry)

        next_key_marker = versions_shown[-1].key if versions_shown and is_truncated else None
        next_version_marker = versions_shown[-1].version_id if versions_shown and is_truncated else None

        return {
            "versions": versions_list,
            "delete_markers": delete_markers_list,
            "common_prefixes": sorted(common_prefixes),
            "is_truncated": is_truncated,
            "next_key_marker": next_key_marker,
            "next_version_id_marker": next_version_marker,
            "max_keys": max_keys,
        }

    @tool
    def simulate_lifecycle(self, bucket_name: str, current_time: str) -> dict:
        """Simulates the asynchronous lifecycle engine by evaluating all enabled rules.

        Args:
            bucket_name: Bucket to evaluate lifecycle rules for.
            current_time: ISO 8601 timestamp to evaluate rules as of.

        Returns:
            Report of actions that would be taken.
        """
        b = self._get_bucket_by_name_or_raise(bucket_name)

        try:
            eval_dt = datetime.fromisoformat(current_time.replace("Z", "+00:00"))
        except Exception:
            raise ValueError("InvalidTimestamp")

        rules = [lr for lr in self.config.lifecycle_rules.values()
                 if lr.bucket_id == b.bucket_id and lr.status == "Enabled"]

        actions = []
        bucket_versions = [v for v in self.config.object_versions.values()
                           if v.bucket_id == b.bucket_id]
        bucket_uploads = [u for u in self.config.multipart_uploads.values()
                          if u.bucket_id == b.bucket_id and not u.is_aborted and not u.is_completed]

        for rule in rules:
            for version in bucket_versions:
                if rule.filter_prefix and not version.key.startswith(rule.filter_prefix):
                    continue
                if rule.filter_tags:
                    version_tags = version.tags or {}
                    match = all(
                        version_tags.get(t["Key"]) == t["Value"]
                        for t in rule.filter_tags
                    )
                    if not match:
                        continue
                if rule.filter_object_size_greater_than is not None:
                    if version.size_bytes <= rule.filter_object_size_greater_than:
                        continue
                if rule.filter_object_size_less_than is not None:
                    if version.size_bytes >= rule.filter_object_size_less_than:
                        continue

                try:
                    created_dt = datetime.fromisoformat(version.last_modified.replace("Z", "+00:00"))
                except Exception:
                    continue
                age_days = (eval_dt - created_dt).days

                if not version.is_delete_marker and not version.is_latest:
                    if rule.noncurrent_transition_days is not None and rule.noncurrent_transition_storage_class is not None:
                        if age_days >= rule.noncurrent_transition_days:
                            actions.append({
                                "action": "Transition",
                                "key": version.key,
                                "version_id": version.version_id,
                                "from_class": version.storage_class,
                                "to_class": rule.noncurrent_transition_storage_class,
                                "rule_id": rule.rule_id,
                            })
                    if rule.noncurrent_expiration_days is not None:
                        if age_days >= rule.noncurrent_expiration_days:
                            actions.append({
                                "action": "Expiration",
                                "key": version.key,
                                "version_id": version.version_id,
                                "rule_id": rule.rule_id,
                            })
                    if rule.newer_noncurrent_versions is not None:
                        noncurrent = [v for v in bucket_versions if v.key == version.key and not v.is_latest and not v.is_delete_marker]
                        noncurrent.sort(key=lambda v: v.last_modified, reverse=True)
                        if noncurrent.index(version) >= rule.newer_noncurrent_versions:
                            actions.append({
                                "action": "Expiration (newer_noncurrent_versions)",
                                "key": version.key,
                                "version_id": version.version_id,
                                "rule_id": rule.rule_id,
                            })

                if version.is_latest and not version.is_delete_marker:
                    if rule.transition_days is not None and rule.transition_storage_class is not None:
                        if age_days >= rule.transition_days:
                            actions.append({
                                "action": "Transition",
                                "key": version.key,
                                "version_id": version.version_id,
                                "from_class": version.storage_class,
                                "to_class": rule.transition_storage_class,
                                "rule_id": rule.rule_id,
                            })
                    if rule.expiration_days is not None:
                        if age_days >= rule.expiration_days:
                            actions.append({
                                "action": "Expiration",
                                "key": version.key,
                                "version_id": version.version_id,
                                "rule_id": rule.rule_id,
                            })
                    if rule.expiration_date:
                        try:
                            exp_dt = datetime.fromisoformat(rule.expiration_date.replace("Z", "+00:00"))
                            if eval_dt >= exp_dt:
                                actions.append({
                                    "action": "Expiration (date)",
                                    "key": version.key,
                                    "version_id": version.version_id,
                                    "rule_id": rule.rule_id,
                                })
                        except Exception:
                            pass

                if rule.expired_object_delete_marker and version.is_delete_marker:
                    non_deletes = [v for v in bucket_versions if v.key == version.key and not v.is_delete_marker]
                    if not non_deletes:
                        actions.append({
                            "action": "ExpiredObjectDeleteMarker",
                            "key": version.key,
                            "version_id": version.version_id,
                            "rule_id": rule.rule_id,
                        })

            if rule.abort_incomplete_upload_days is not None:
                for upload in bucket_uploads:
                    try:
                        init_dt = datetime.fromisoformat(upload.initiated_at.replace("Z", "+00:00"))
                    except Exception:
                        continue
                    upload_age = (eval_dt - init_dt).days
                    if upload_age >= rule.abort_incomplete_upload_days:
                        actions.append({
                            "action": "AbortMultipartUpload",
                            "upload_id": upload.upload_id,
                            "key": upload.key,
                            "rule_id": rule.rule_id,
                        })

        return {"actions": actions, "evaluated_at": current_time}

    @tool
    def put_bucket_tagging(self, bucket_name: str, tags: Dict[str, str]) -> dict:
        """Replaces all tags on a bucket.

        Args:
            bucket_name: Bucket name.
            tags: Tags to set.

        Returns:
            Confirmation message.
        """
        b = self._get_bucket_by_name_or_raise(bucket_name)
        if len(tags) > 10:
            raise ValueError("TooManyTags")
        b.tags = dict(tags)
        return {"message": "Bucket tags set."}

    @tool
    def get_bucket_tagging(self, bucket_name: str) -> dict:
        """Retrieves all tags on a bucket.

        Args:
            bucket_name: Bucket name.

        Returns:
            Bucket tags.
        """
        b = self._get_bucket_by_name_or_raise(bucket_name)
        return {"tags": dict(b.tags)}

    @tool
    def delete_bucket_tagging(self, bucket_name: str) -> dict:
        """Removes all tags from a bucket.

        Args:
            bucket_name: Bucket name.

        Returns:
            Confirmation message.
        """
        b = self._get_bucket_by_name_or_raise(bucket_name)
        b.tags = {}
        return {"message": "Bucket tags deleted."}


TOOL_CLASS = BucketManager
